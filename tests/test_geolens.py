import base64
import io
from unittest.mock import Mock

import pytest
from PIL import Image

from geolens import server


def tiny_png():
    image = Image.new("RGB", (4, 3), "white")
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def test_image_rejects_oversized_base64_before_decode(monkeypatch):
    monkeypatch.setattr(server, "MAX_IMAGE_BYTES", 12)
    payload = base64.b64encode(b"x" * 13).decode()
    with pytest.raises(ValueError, match="exceeds"):
        server._decode_image(payload)


def test_hosted_image_limit_cannot_be_raised(monkeypatch):
    monkeypatch.setenv("MAX_IMAGE_BYTES", str(50 * 1024 * 1024))
    # The deployment cap is applied when the module is loaded; assert source-level
    # invariant to guard against accidentally making this configurable upward.
    import inspect
    source = inspect.getsource(server)
    assert "min(int(os.getenv(\"MAX_IMAGE_BYTES\"" in source


def test_valid_image_decodes():
    data, image = server._decode_image(base64.b64encode(tiny_png()).decode())
    assert data.startswith(b"\x89PNG")
    assert image.size == (4, 3)


def test_gps_decimal_conversion_south_west():
    assert server._dms_to_decimal((6, 30, 0), "S") == -6.5
    assert server._dms_to_decimal((3, 27, 0), "W") == -3.45


def test_place_variants_cover_hyphen_and_known_alias():
    variants = server._place_query_variants("Lekki-Ikoyi Link Bridge, Lagos, Nigeria")
    assert any("Lekki Ikoyi Link Bridge" in q for q in variants)
    assert any("Lekki - Ikoyi Bridge, Lagos, Nigeria" in q for q in variants)


def test_commons_results_include_license_attribution(monkeypatch):
    payload = {"query": {"pages": {"1": {
        "title": "File:Bridge.jpg",
        "imageinfo": [{
            "mime": "image/jpeg", "width": 1200, "height": 800,
            "url": "https://example.test/full.jpg", "thumburl": "https://example.test/thumb.jpg",
            "extmetadata": {
                "Artist": {"value": "Jane Creator"},
                "LicenseShortName": {"value": "CC BY-SA 4.0"},
                "LicenseUrl": {"value": "https://creativecommons.org/licenses/by-sa/4.0/"},
                "Credit": {"value": "Jane Creator / Wikimedia Commons"},
                "Attribution": {"value": "Jane Creator"},
                "UsageTerms": {"value": "Attribution required"},
            },
        }],
    }}}}
    monkeypatch.setattr(server.requests, "get", lambda *a, **k: Mock(raise_for_status=lambda: None, json=lambda: payload))
    result = server._commons_search("bridge", 2)
    assert result[0]["creator"] == "Jane Creator"
    assert result[0]["license"] == "CC BY-SA 4.0"
    assert result[0]["license_url"].startswith("https://")
    assert result[0]["credit"]


def test_oauth_quota_and_usage_are_wired():
    from pathlib import Path
    source = Path("api/mcp.py").read_text()
    assert "geolens_check_oauth_user_limits" in source
    assert "geolens_record_oauth_usage" in source
    assert 'oauth_user_id = oauth_user["id"]' in source


def test_metadata_extracts_embedded_gps(monkeypatch):
    class FakeExif(dict):
        def __init__(self):
            super().__init__({server.ExifTags.IFD.GPSInfo: 1})

        def get_ifd(self, _tag):
            return {
                1: "N",
                2: (6, 30, 0),
                3: "E",
                4: (3, 27, 0),
            }

    class FakeImage:
        format = "JPEG"
        width = 640
        height = 480
        def getexif(self):
            return FakeExif()

    monkeypatch.setattr(server.Image, "open", lambda *_args, **_kwargs: FakeImage())
    result = server._metadata(b"not-decoded-by-the-mock")
    assert result["gps"] == {"latitude": 6.5, "longitude": 3.45}
    assert result["gps_metadata_present"] is True

"""GeoLens MCP: photo metadata, visual clue extraction and open-data place search."""
from __future__ import annotations

import base64
import io
import json
import os
import re
import threading
import time
from functools import lru_cache
from typing import Any

import requests
from PIL import Image, ExifTags
from mcp.server.fastmcp import FastMCP

APP_NAME = "GeoLens MCP"
USER_AGENT = os.getenv(
    "GEOLENS_USER_AGENT",
    "GeoLensMCP/0.1 (photo geolocation research tool; configure a real contact address)",
)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
NOMINATIM_URL = os.getenv("NOMINATIM_URL", "https://nominatim.openstreetmap.org")
WIKIMEDIA_ENDPOINT = "https://commons.wikimedia.org/w/api.php"
MAX_IMAGE_BYTES = int(os.getenv("MAX_IMAGE_BYTES", str(12 * 1024 * 1024)))
mcp = FastMCP(
    APP_NAME,
    host="0.0.0.0",
    port=int(os.getenv("PORT", "8000")),
    stateless_http=True,
    json_response=True,
)
_NOMINATIM_LOCK = threading.Lock()
_NOMINATIM_LAST_REQUEST = 0.0
NOMINATIM_MIN_INTERVAL = max(1.0, float(os.getenv("NOMINATIM_MIN_INTERVAL", "1.1")))
GEMINI_IMAGE_MAX_DIMENSION = max(512, int(os.getenv("GEMINI_IMAGE_MAX_DIMENSION", "1280")))


def _decode_image(image_base64: str) -> tuple[bytes, Image.Image]:
    raw = image_base64.split(",", 1)[-1]
    data = base64.b64decode(raw, validate=True)
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError(f"Image exceeds {MAX_IMAGE_BYTES // (1024 * 1024)} MB limit")
    image = Image.open(io.BytesIO(data))
    image.verify()
    image = Image.open(io.BytesIO(data))
    if image.width * image.height > 40_000_000:
        raise ValueError("Image dimensions exceed 40 megapixels")
    image = image.convert("RGB")
    return data, image


def _gemini_ready_image(image: Image.Image) -> Image.Image:
    """Downscale large photos before sending them to Gemini to reduce latency and payload."""
    optimized = image.copy()
    optimized.thumbnail(
        (GEMINI_IMAGE_MAX_DIMENSION, GEMINI_IMAGE_MAX_DIMENSION),
        Image.Resampling.LANCZOS,
    )
    return optimized


def _rational(value: Any) -> float:
    try:
        return float(value)
    except Exception:
        return float(value.numerator) / float(value.denominator)


def _dms_to_decimal(value: Any, ref: str) -> float:
    deg, minute, sec = [_rational(x) for x in value]
    result = deg + minute / 60 + sec / 3600
    return -result if ref in ("S", "W") else result


def _metadata(data: bytes) -> dict[str, Any]:
    im = Image.open(io.BytesIO(data))
    exif = im.getexif()
    tags = {ExifTags.TAGS.get(k, str(k)): v for k, v in exif.items()}
    gps = exif.get_ifd(ExifTags.IFD.GPSInfo) if exif else {}
    gps_tags = {ExifTags.GPSTAGS.get(k, str(k)): v for k, v in gps.items()}
    coords = None
    try:
        if all(k in gps_tags for k in ("GPSLatitude", "GPSLatitudeRef", "GPSLongitude", "GPSLongitudeRef")):
            coords = {
                "latitude": _dms_to_decimal(gps_tags["GPSLatitude"], str(gps_tags["GPSLatitudeRef"])),
                "longitude": _dms_to_decimal(gps_tags["GPSLongitude"], str(gps_tags["GPSLongitudeRef"])),
            }
    except Exception:
        pass
    safe = {}
    for key in ("Make", "Model", "DateTime", "DateTimeOriginal", "Software", "Orientation"):
        if key in tags:
            safe[key] = str(tags[key])
    return {
        "format": im.format,
        "width": im.width,
        "height": im.height,
        "camera_metadata": safe,
        "gps": coords,
        "gps_metadata_present": coords is not None,
        "note": "EXIF timestamps may be wrong or have no timezone. Metadata can be stripped or edited.",
    }


def _gemini_vision(image: Image.Image, prompt: str) -> dict[str, Any]:
    if not GEMINI_API_KEY:
        return {
            "available": False,
            "reason": "GEMINI_API_KEY is not configured. Set a Gemini API key to enable server-side visual analysis.",
            "visual_clues": [],
        }
    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=GEMINI_API_KEY)
        image = _gemini_ready_image(image)
        instruction = (
            "You are a cautious photo-geolocation analyst. Analyse only visible evidence. "
            "Do not guess an exact address. Return JSON with keys: scene_type, visible_text, landmarks, "
            "architecture, terrain_vegetation, climate_clues, transport_clues, distinctive_features, "
            "candidate_regions (array of broad regions/countries with reasons), and uncertainty. "
            "Never infer a person's identity or sensitive traits. " + prompt
        )
        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=[instruction, image],
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.1,
            ),
        )
        return {"available": True, "model": GEMINI_MODEL, "analysis": json.loads(response.text)}
    except Exception as exc:
        return {"available": False, "reason": f"Gemini analysis failed: {type(exc).__name__}: {exc}", "visual_clues": []}


@lru_cache(maxsize=256)
def _nominatim_search_cached(q: str, limit: int) -> tuple[dict[str, Any], ...]:
    global _NOMINATIM_LAST_REQUEST
    with _NOMINATIM_LOCK:
        wait = NOMINATIM_MIN_INTERVAL - (time.monotonic() - _NOMINATIM_LAST_REQUEST)
        if wait > 0:
            time.sleep(wait)
        _NOMINATIM_LAST_REQUEST = time.monotonic()
    response = requests.get(
        f"{NOMINATIM_URL}/search",
        params={"q": q, "format": "jsonv2", "addressdetails": 1, "limit": min(limit, 10)},
        headers={"User-Agent": USER_AGENT},
        timeout=20,
    )
    response.raise_for_status()
    return tuple(
        {
            "name": item.get("name"),
            "display_name": item.get("display_name"),
            "latitude": float(item["lat"]),
            "longitude": float(item["lon"]),
            "category": item.get("category"),
            "type": item.get("type"),
            "osm_type": item.get("osm_type"),
            "osm_id": item.get("osm_id"),
            "map_url": f"https://www.openstreetmap.org/?mlat={item['lat']}&mlon={item['lon']}#map=16/{item['lat']}/{item['lon']}",
        }
        for item in response.json()
    )


def _nominatim_search(q: str, limit: int = 5) -> list[dict[str, Any]]:
    query = " ".join(q.split())[:240]
    if len(query) < 2:
        return []
    return [dict(item) for item in _nominatim_search_cached(query, max(1, min(int(limit), 10)))]


def _commons_search(q: str, limit: int = 6) -> list[dict[str, Any]]:
    response = requests.get(
        WIKIMEDIA_ENDPOINT,
        params={
            "action": "query",
            "generator": "search",
            "gsrsearch": q,
            "gsrnamespace": 6,
            "gsrlimit": min(limit, 10),
            "prop": "imageinfo",
            "iiprop": "url|extmetadata",
            "iiurlwidth": 480,
            "format": "json",
        },
        headers={"User-Agent": USER_AGENT},
        timeout=20,
    )
    response.raise_for_status()
    pages = response.json().get("query", {}).get("pages", {})
    results = []
    for page in pages.values():
        info = (page.get("imageinfo") or [{}])[0]
        title = page.get("title", "")
        results.append({
            "title": title,
            "thumbnail": info.get("thumburl"),
            "file_url": info.get("url"),
            "description_url": "https://commons.wikimedia.org/wiki/" + title.replace(" ", "_"),
        })
    return results


@mcp.tool()
def extract_image_metadata(image_base64: str) -> dict[str, Any]:
    """Extract image dimensions, basic camera metadata and embedded GPS coordinates. Pass base64 image bytes (data URL prefix optional)."""
    data, _ = _decode_image(image_base64)
    return _metadata(data)


@mcp.tool()
def identify_landmarks(image_base64: str, additional_context: str = "") -> dict[str, Any]:
    """Use Gemini vision to describe visible location clues, landmarks, text and plausible broad regions. No exact-location guarantee."""
    _, image = _decode_image(image_base64)
    return _gemini_vision(image, additional_context)


@mcp.tool()
def search_visual_matches(query: str, limit: int = 6) -> dict[str, Any]:
    """Search Wikimedia Commons for text-described visual matches. This is not pixel-based reverse-image search."""
    query = re.sub(r"[\r\n]+", " ", query).strip()[:240]
    return {
        "query": query,
        "matches": _commons_search(query, limit),
        "limitation": "Searches image titles/descriptions using text; it does not upload an image for reverse-image matching.",
    }


@mcp.tool()
def search_places(query: str, limit: int = 5) -> dict[str, Any]:
    """Search worldwide OpenStreetMap place data by landmark, street, business or location description."""
    return {
        "query": query,
        "results": _nominatim_search(query, limit),
        "attribution": "© OpenStreetMap contributors",
        "policy": "https://operations.osmfoundation.org/policies/nominatim/",
    }


@mcp.tool()
def verify_location(candidate_name_or_address: str) -> dict[str, Any]:
    """Check whether a named candidate location exists in OpenStreetMap and return coordinates and a map link."""
    results = _nominatim_search(candidate_name_or_address, 5)
    return {
        "candidate": candidate_name_or_address,
        "verified_candidates": results,
        "warning": "A geocoder match verifies that a place record exists, not that the uploaded photo was taken there.",
    }


@mcp.tool()
def get_location_details(latitude: float, longitude: float) -> dict[str, Any]:
    """Reverse-geocode coordinates into the nearest mapped address or place."""
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        raise ValueError("Coordinates out of range")
    response = requests.get(
        f"{NOMINATIM_URL}/reverse",
        params={"lat": latitude, "lon": longitude, "format": "jsonv2", "zoom": 18, "addressdetails": 1},
        headers={"User-Agent": USER_AGENT},
        timeout=20,
    )
    response.raise_for_status()
    data = response.json()
    return {
        "latitude": latitude,
        "longitude": longitude,
        "display_name": data.get("display_name"),
        "address": data.get("address", {}),
        "map_url": f"https://www.openstreetmap.org/?mlat={latitude}&mlon={longitude}#map=18/{latitude}/{longitude}",
        "attribution": "© OpenStreetMap contributors",
    }


@mcp.tool()
def locate_image(image_base64: str, context: str = "", max_candidates: int = 5) -> dict[str, Any]:
    """End-to-end photo geolocation: inspect EXIF, analyse visual clues, search place candidates and return evidence with calibrated qualitative confidence."""
    data, image = _decode_image(image_base64)
    max_candidates = max(1, min(int(max_candidates), 10))
    metadata = _metadata(data)
    if metadata.get("gps"):
        gps = metadata["gps"]
        details = get_location_details(gps["latitude"], gps["longitude"])
        return {
            "status": "gps_metadata_found",
            "location": details,
            "confidence": "High for embedded coordinates; verify image provenance because EXIF can be edited.",
            "metadata": metadata,
        }

    vision = _gemini_vision(image, context)
    if not vision.get("available"):
        return {
            "status": "needs_visual_analysis",
            "metadata": metadata,
            "visual_analysis": vision,
            "next_step": "Configure GEMINI_API_KEY, then retry. Alternatively call identify_landmarks and search_places separately.",
        }

    analysis = vision.get("analysis", {})
    terms = []
    for key in ("visible_text", "landmarks", "distinctive_features", "candidate_regions"):
        value = analysis.get(key, [])
        if isinstance(value, str):
            terms.append(value)
        elif isinstance(value, list):
            for item in value:
                terms.append(item if isinstance(item, str) else json.dumps(item, ensure_ascii=False))

    candidates = []
    seen = set()
    for term in terms[:8]:
        try:
            for item in _nominatim_search(term, max_candidates):
                key = (round(item["latitude"], 4), round(item["longitude"], 4), item.get("display_name"))
                if key not in seen:
                    seen.add(key)
                    candidates.append(item)
        except requests.RequestException:
            continue

    return {
        "status": "candidates_found" if candidates else "insufficient_location_evidence",
        "metadata": metadata,
        "visual_analysis": analysis,
        "candidates": candidates[:max_candidates],
        "confidence": "Unscored candidates: visual resemblance and geocoder results are not proof. Confirm against independent image/map evidence.",
        "limitations": [
            "No free global pixel-level reverse-image-search API is included.",
            "Indoor, generic and rural photos may not be uniquely locatable.",
            "Do not treat model-generated confidence as a statistical probability.",
        ],
        "attribution": "© OpenStreetMap contributors",
    }


if __name__ == "__main__":
    transport = os.getenv("MCP_TRANSPORT", "streamable-http")
    mcp.run(transport=transport)

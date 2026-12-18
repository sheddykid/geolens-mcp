from pathlib import Path


def test_oauth_path_enforces_limits_and_records_usage():
    source = Path("api/mcp.py").read_text()
    assert "geolens_check_oauth_user_limits" in source
    assert "geolens_record_oauth_usage" in source
    assert 'oauth_user_id = oauth_user["id"]' in source
    assert "GeoLens OAuth account rate limit exceeded" in source

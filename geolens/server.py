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
MAX_IMAGE_BYTES = min(int(os.getenv("MAX_IMAGE_BYTES", str(3 * 1024 * 1024))), 3 * 1024 * 1024)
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
    raw = image_base64.split(",", 1)[-1].strip()
    max_encoded_length = 4 * ((MAX_IMAGE_BYTES + 2) // 3)
    if len(raw) > max_encoded_length:
        raise ValueError(f"Image exceeds {MAX_IMAGE_BYTES // (1024 * 1024)} MB limit")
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
            "candidate_regions (array of broad regions/countries with reasons), candidate_sites "
            "(array of 2-5 named plausible archaeological sites or landmarks, each with a short visual reason), "
            "and uncertainty. Give candidate_sites only when supported by distinctive visible evidence; "
            "otherwise return an empty array. Never infer a person's identity or sensitive traits. " + prompt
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


def _place_query_variants(query: str) -> list[str]:
    """Generate conservative spelling variants for landmark names used by OSM."""
    original = " ".join(query.split()).strip()
    if not original:
        return []
    variants = [original]
    # OSM records frequently differ only in hyphenation and spacing.
    variants.append(re.sub(r"\\s*[-–—]\\s*", " ", original))
    variants.append(re.sub(r"\\s+", " ", re.sub(r"[-–—]", " ", original)))
    normalized = re.sub(r"[^a-z0-9 ]+", " ", original.lower())
    normalized = " ".join(normalized.split())
    alias_groups = {
        "lekki ikoyi link bridge": [
            "Lekki - Ikoyi Bridge, Lagos, Nigeria",
            "Lekki Ikoyi Bridge, Lagos, Nigeria",
            "Lekki-Ikoyi Bridge, Lagos, Nigeria",
            "Lekki - Ikoyi Link Bridge, Lagos, Nigeria",
        ],
    }
    for key, aliases in alias_groups.items():
        if key in normalized:
            variants.extend(aliases)
    # Keep original context while removing punctuation-only differences.
    return list(dict.fromkeys(" ".join(item.split())[:240] for item in variants if item.strip()))[:6]


def _search_place_variants(query: str, limit: int = 5) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Search exact and common name variants, merging duplicate OSM records."""
    attempts = []
    results = []
    seen = set()
    for variant in _place_query_variants(query):
        found = _nominatim_search(variant, limit)
        attempts.append({"query": variant, "result_count": len(found)})
        for item in found:
            key = (item.get("osm_type"), item.get("osm_id")) if item.get("osm_id") else (
                round(item["latitude"], 5), round(item["longitude"], 5), item.get("display_name")
            )
            if key not in seen:
                seen.add(key)
                results.append(item)
        if results:
            break
    return results[:max(1, min(int(limit), 10))], attempts


def _commons_search(q: str, limit: int = 6) -> list[dict[str, Any]]:
    """Search Commons for usable photographic references; exclude PDFs and non-image files."""
    response = requests.get(
        WIKIMEDIA_ENDPOINT,
        params={
            "action": "query",
            "generator": "search",
            "gsrsearch": q,
            "gsrnamespace": 6,
            "gsrlimit": min(max(limit * 3, 10), 30),
            "prop": "imageinfo",
            "iiprop": "url|mime|size|extmetadata",
            "iiurlwidth": 640,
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
        mime = str(info.get("mime", "")).lower()
        title = page.get("title", "")
        # Book scans and other document thumbnails are not useful visual references.
        if not mime.startswith("image/") or mime in ("image/svg+xml", "image/vnd.djvu"):
            continue
        if title.lower().endswith((".pdf", ".djvu", ".svg")):
            continue
        width, height = int(info.get("width") or 0), int(info.get("height") or 0)
        if width < 500 or height < 300:
            continue
        ext = info.get("extmetadata") or {}
        def ext_value(key: str) -> str | None:
            entry = ext.get(key) or {}
            value = entry.get("value") if isinstance(entry, dict) else entry
            return re.sub(r"<[^>]*>", "", str(value)).strip()[:1000] if value else None
        results.append({
            "title": title,
            "creator": ext_value("Artist"),
            "license": ext_value("LicenseShortName"),
            "license_url": ext_value("LicenseUrl"),
            "credit": ext_value("Credit"),
            "attribution": ext_value("Attribution"),
            "usage_terms": ext_value("UsageTerms"),
            "thumbnail": info.get("thumburl"),
            "file_url": info.get("url"),
            "mime": mime,
            "width": width,
            "height": height,
            "description_url": "https://commons.wikimedia.org/wiki/" + title.replace(" ", "_"),
        })
    # Prefer ground-level street/architecture photographs over aerial overviews.
    def relevance(item: dict[str, Any]) -> int:
        title = item["title"].lower()
        score = sum(term in title for term in ("street", "road", "via ", "arch", "forum", "house", "ruins", "building"))
        score -= sum(term in title for term in ("aerial", "satellite", "panorama", "map", "book", "cover"))
        return score
    results.sort(key=relevance, reverse=True)
    return results[:max(1, min(limit, 10))]


def _compare_commons_images(uploaded: Image.Image, matches: list[dict[str, Any]], limit: int = 3) -> dict[str, Any]:
    """Compare the uploaded photo with retrieved Commons thumbnails using Gemini Vision."""
    if not GEMINI_API_KEY:
        return {"available": False, "reason": "GEMINI_API_KEY is not configured.", "comparisons": []}

    references = []
    retrieval_errors = []
    for match in matches[:max(1, min(int(limit), 3))]:
        url = match.get("thumbnail")
        if not url:
            retrieval_errors.append({"title": match.get("title"), "error": "Missing thumbnail URL"})
            continue
        try:
            response = requests.get(
                url, headers={"User-Agent": USER_AGENT}, timeout=15, stream=True
            )
            response.raise_for_status()
            content = response.raw.read(1_500_001)
            if len(content) > 1_500_000:
                retrieval_errors.append({"title": match.get("title"), "error": "Thumbnail exceeds 1.5 MB"})
                continue
            reference = Image.open(io.BytesIO(content)).convert("RGB")
            reference.thumbnail((768, 768), Image.Resampling.LANCZOS)
            references.append((match.get("title", "Untitled Commons image"), reference))
        except (requests.RequestException, OSError, ValueError) as exc:
            retrieval_errors.append({
                "title": match.get("title"),
                "error": f"{type(exc).__name__}: {str(exc)[:200]}",
            })

    if not references:
        return {
            "available": True,
            "comparisons": [],
            "note": "Commons search returned files, but no usable reference thumbnails could be downloaded.",
            "thumbnail_errors": retrieval_errors,
        }

    try:
        from google import genai
        from google.genai import types

        prompt = (
            "Compare the first image (user photograph) with each following reference image. "
            "Return JSON with key comparisons, an array containing reference_title, visual_similarity "
            "(one of strong, moderate, weak, none), shared_visual_evidence, conflicting_evidence, "
            "and limitations. Compare only visible architecture, geometry, object arrangement, signs, "
            "and scene details. Do not infer that images show the same place from a shared broad theme. "
            "Do not provide coordinates or claim identity without distinctive matching details."
        )
        contents: list[Any] = [prompt, _gemini_ready_image(uploaded)]
        for title, reference in references:
            contents.extend([f"REFERENCE IMAGE: {title}", reference])
        client = genai.Client(api_key=GEMINI_API_KEY)
        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=contents,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.1,
            ),
        )
        result = json.loads(response.text)
        if not isinstance(result, dict):
            raise ValueError("Gemini returned a non-object comparison payload")
        result.update({
            "available": True,
            "model": GEMINI_MODEL,
            "references_compared": len(references),
        })
        if retrieval_errors:
            result["thumbnail_errors"] = retrieval_errors
        return result
    except Exception as exc:
        return {
            "available": False,
            "reason": f"Visual comparison failed: {type(exc).__name__}: {str(exc)[:300]}",
            "comparisons": [],
            "references_retrieved": len(references),
            "thumbnail_errors": retrieval_errors,
        }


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
    results, search_attempts = _search_place_variants(query, limit)
    return {
        "query": query,
        "search_attempts": search_attempts,
        "results": results,
        "attribution": "© OpenStreetMap contributors",
        "policy": "https://operations.osmfoundation.org/policies/nominatim/",
    }


@mcp.tool()
def verify_location(candidate_name_or_address: str) -> dict[str, Any]:
    """Check whether a named candidate location exists in OpenStreetMap and return coordinates and a map link."""
    results, search_attempts = _search_place_variants(candidate_name_or_address, 5)
    return {
        "candidate": candidate_name_or_address,
        "search_attempts": search_attempts,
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

    def _strings(value: Any) -> list[str]:
        if isinstance(value, str):
            return [value.strip()] if value.strip() else []
        if isinstance(value, list):
            output = []
            for entry in value:
                if isinstance(entry, str) and entry.strip():
                    output.append(entry.strip())
                elif isinstance(entry, dict):
                    # Accept Gemini's alternate structured field names, especially site_name.
                    name = (
                        entry.get("site_name") or entry.get("name") or entry.get("site")
                        or entry.get("landmark") or entry.get("region")
                    )
                    if name:
                        output.append(str(name).strip())
            return output
        if isinstance(value, dict):
            name = (
                value.get("site_name") or value.get("name") or value.get("region")
                or value.get("site") or value.get("landmark")
            )
            return [str(name).strip()] if name else []
        return []

    regions = _strings(analysis.get("candidate_regions"))
    sites = _strings(analysis.get("candidate_sites"))
    visible_text = _strings(analysis.get("visible_text"))
    landmarks = _strings(analysis.get("landmarks"))
    distinctive = _strings(analysis.get("distinctive_features"))
    scene = _strings(analysis.get("scene_type"))

    # Remove explanatory text if a model returns "place: reason".
    def _clean_place_name(value: str) -> str:
        value = re.split(r"\s*[:—–]\s*", value, maxsplit=1)[0]
        value = re.sub(r"\s*\([^)]*\)\s*$", "", value)
        return " ".join(value.split()).strip(" ,.;")

    site_names = list(dict.fromkeys(_clean_place_name(x) for x in sites if _clean_place_name(x)))
    region_names = list(dict.fromkeys(_clean_place_name(x) for x in regions if _clean_place_name(x)))

    # Named site lookups first. Do not depend on generic scene descriptions to find known sites.
    search_queries = []
    for site in site_names[:5]:
        for region in region_names[:2]:
            search_queries.append(f"{site}, {region}")
        search_queries.append(site)
        if "pompeii" in site.lower():
            search_queries.extend([
                "Pompeii, Italy",
                "Pompei, Campania, Italy",
                "Archaeological Park of Pompeii, Pompei, Italy",
            ])
        elif "herculaneum" in site.lower():
            search_queries.extend([
                "Herculaneum, Italy",
                "Ercolano, Campania, Italy",
                "Archaeological Park of Herculaneum, Ercolano, Italy",
            ])
    # Visible text is often a watermark, logo, or unrelated overlay. Only use
    # text that resembles a geographic address/sign; never geocode a domain watermark.
    for text in visible_text[:4]:
        clean_text = _clean_place_name(text)
        lower_text = clean_text.lower()
        is_watermark = (
            "." in lower_text
            or any(term in lower_text for term in ("watermark", "copyright", "©", "3d render"))
        )
        has_geo_context = any(term in lower_text for term in (
            "street", "st.", "road", " avenue", " square", "bridge", "station",
            "museum", "airport", "hotel", "church", "temple", "castle"
        ))
        if clean_text and not is_watermark and has_geo_context:
            search_queries.append(clean_text)
    for region in region_names[:2]:
        if scene:
            search_queries.append(f"{_clean_place_name(scene[0])}, {region}")
        if landmarks:
            search_queries.append(f"{_clean_place_name(landmarks[0])}, {region}")

    search_queries = list(dict.fromkeys(" ".join(q.split())[:180] for q in search_queries if q.strip()))[:12]
    candidates = []
    seen = set()
    search_errors = []
    query_results = []
    for query in search_queries:
        try:
            found, attempts = _search_place_variants(query, max_candidates)
            query_results.append({
                "query": query,
                "result_count": len(found),
                "search_attempts": attempts,
            })
            for item in found:
                key = (round(item["latitude"], 4), round(item["longitude"], 4), item.get("display_name"))
                if key not in seen:
                    seen.add(key)
                    candidates.append(item)
        except requests.RequestException as exc:
            search_errors.append(f"{query}: {type(exc).__name__}")

    visual_matches = []
    # Retrieve references only from the actual named site/landmark candidates.
    # Do not invent architecture-era or scene-type queries (e.g. Roman ruins)
    # when the image analysis identified a different landmark.
    commons_entities = list(dict.fromkeys(
        name for name in (site_names[:3] + landmarks[:3])
        if name and len(name) >= 3
    ))
    commons_queries = []
    for entity in commons_entities:
        commons_queries.append(entity)
        if region_names:
            commons_queries.append(f"{entity} {region_names[0]}")
    commons_queries = list(dict.fromkeys(
        " ".join(q.split())[:160] for q in commons_queries if q.strip()
    ))[:6]

    seen_commons = set()
    commons_query_results = []
    commons_search_errors = []
    for commons_query in commons_queries:
        try:
            found = _commons_search(commons_query, 6)
            commons_query_results.append({
                "query": commons_query,
                "result_count": len(found),
            })
            for match in found:
                key = match.get("file_url") or match.get("title")
                if key and key not in seen_commons:
                    seen_commons.add(key)
                    visual_matches.append(match)
            if len(visual_matches) >= 5:
                break
        except requests.RequestException as exc:
            commons_search_errors.append({
                "query": commons_query,
                "error": f"{type(exc).__name__}: {str(exc)[:240]}",
            })
    visual_matches = visual_matches[:5]

    image_comparison = _compare_commons_images(image, visual_matches, limit=3) if visual_matches else {
        "available": True, "comparisons": [], "note": "No Commons reference images were found."
    }

    return {
        "status": "candidates_found" if candidates else "insufficient_location_evidence",
        "metadata": metadata,
        "visual_analysis": analysis,
        "candidate_search_queries": search_queries,
        "candidate_query_results": query_results,
        "candidates": candidates[:max_candidates],
        "textual_visual_matches": visual_matches,
        "commons_query_results": commons_query_results,
        "commons_search_errors": commons_search_errors,
        "visual_image_comparison": image_comparison,
        "search_errors": search_errors,
        "evidence_assessment": {
            "visual_identification": {
                "status": "model_identified_candidates" if site_names else "no_named_site_identified",
                "basis": "Gemini visual analysis of the uploaded image",
                "note": "A plausible visual identification is not proof of the image's capture location."
            },
            "geographic_verification": {
                "status": "mapped_records_found" if candidates else "no_mapped_records_found",
                "basis": "OpenStreetMap geocoder records",
                "note": "Multiple nearby OSM elements may describe the same physical landmark and are not independent confirmations."
            },
            "reference_image_verification": {
                "status": (
                    "visual_references_compared"
                    if image_comparison.get("available") and image_comparison.get("references_compared", 0) > 0
                    else "not_independently_verified"
                ),
                "references_retrieved": image_comparison.get("references_compared", 0),
                "note": "Text search results alone do not count as visual verification."
            },
            "capture_location": {
                "status": "exif_gps_available" if metadata.get("gps") else "not_established",
                "note": "A landmark match does not establish the photographer's position or camera direction."
            }
        },
        "confidence": "Unscored candidates: visual resemblance, text-search matches and geocoder results are not proof. Confirm against independent image/map evidence.",
        "limitations": [
            "Wikimedia matches use text titles/descriptions, not pixel-level reverse-image search.",
            "OpenStreetMap matches confirm mapped records, not that the photo was taken there.",
            "Indoor, generic and rural photos may not be uniquely locatable.",
            "Do not treat model-generated confidence as a statistical probability.",
        ],
        "attribution": "© OpenStreetMap contributors",
    }


if __name__ == "__main__":
    transport = os.getenv("MCP_TRANSPORT", "streamable-http")
    mcp.run(transport=transport)


@mcp.tool()
def locate_uploaded_image(signed_image_url: str, context: str = "", max_candidates: int = 5) -> dict[str, Any]:
    """Analyse an image uploaded to the private GeoLens upload page. Pass its temporary signed image URL; URLs expire after 15 minutes."""
    from urllib.parse import urlparse
    parsed = urlparse(signed_image_url)
    expected_host = urlparse(os.getenv("SUPABASE_URL", "https://vlripavmzyrfrsnqkyzg.supabase.co")).netloc
    if parsed.scheme != "https" or parsed.netloc != expected_host:
        raise ValueError("Only temporary GeoLens private-storage image URLs are accepted")
    if not parsed.path.startswith("/storage/v1/object/sign/geolens-uploads/") or not parsed.query:
        raise ValueError("URL is not a signed image from the GeoLens private upload bucket")
    response = requests.get(signed_image_url, timeout=20, stream=True)
    response.raise_for_status()
    content_type = response.headers.get("Content-Type", "").split(";", 1)[0].lower()
    if content_type not in ("image/jpeg", "image/png", "image/webp", "image/heic", "image/heif"):
        raise ValueError("Uploaded file must be a supported image")
    chunks = []
    total = 0
    for chunk in response.iter_content(65536):
        if not chunk:
            continue
        total += len(chunk)
        if total > min(MAX_IMAGE_BYTES, 3 * 1024 * 1024):
            raise ValueError("Uploaded image exceeds the 3 MB limit")
        chunks.append(chunk)
    data = b"".join(chunks)
    if not data:
        raise ValueError("Uploaded image is empty")
    return locate_image(base64.b64encode(data).decode("ascii"), context, max_candidates)

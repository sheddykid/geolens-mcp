# GeoLens MCP

GeoLens is a photo-geolocation research MCP server. It combines embedded image metadata, Gemini vision analysis, and open map/image-description data to identify plausible locations from photographs.

## Features

- `locate_image`: end-to-end photo analysis and candidate location search.
- `extract_image_metadata`: extract image dimensions, camera metadata, and EXIF GPS coordinates.
- `identify_landmarks`: use Gemini vision to describe visible location clues.
- `search_visual_matches`: search Wikimedia Commons using text clues (not pixel-level reverse-image search).
- `search_places`: search OpenStreetMap place data.
- `verify_location`: check whether a candidate place exists in OpenStreetMap.
- `get_location_details`: reverse-geocode coordinates.

## Deploy to Vercel

This repository is configured for Vercel's Python runtime and exposes the MCP server over Streamable HTTP. Render is not required.

1. Push this repository to GitHub and import it into [Vercel](https://vercel.com/new).
2. Keep the project root set to the repository root. Vercel should detect the Python runtime from `api/index.py`.
3. In **Project → Settings → Environment Variables**, add:

   | Variable | Required | Description |
   | --- | --- | --- |
   | `GEMINI_API_KEY` | Yes for visual analysis | API key from Google AI Studio. |
   | `GEMINI_MODEL` | No | Defaults to `gemini-3.5-flash-lite`. Set this to a model enabled for your AI Studio project. |
   | `GEOLENS_USER_AGENT` | Yes for responsible OSM use | Set a descriptive user agent with a real contact address. |
   | `GEOLENS_API_TOKEN` | Strongly recommended | Long random bearer token protecting the public MCP endpoint. |
   | `MAX_IMAGE_BYTES` | No | Defaults to 3 MiB for hosted image payloads. |
   | `GEMINI_IMAGE_MAX_DIMENSION` | No | Maximum image dimension sent to Gemini; defaults to 1280 pixels. |
   | `NOMINATIM_MIN_INTERVAL` | No | Minimum seconds between public Nominatim requests in one running instance; defaults to 1.1 seconds. |
4. Deploy the project.
5. The MCP Streamable HTTP endpoint is expected at:

   ```
   https://YOUR-PROJECT.vercel.app/api/mcp
   ```

6. Configure an MCP client to connect to that URL. If token protection is enabled, configure the client to send `Authorization: Bearer YOUR_TOKEN`.

After changing environment variables, redeploy so the function receives the updated values.

## Gemini CLI

Gemini CLI supports MCP servers. Configure its MCP server settings with the deployed Streamable HTTP URL and, when enabled, the bearer token. The exact configuration format can vary by Gemini CLI version; follow the current [Gemini CLI MCP documentation](https://github.com/google-gemini/gemini-cli/blob/main/docs/tools/mcp-server.md).

This does **not** automatically add arbitrary MCP servers to the standard Gemini consumer web/mobile app. A separate Gemini API-powered app or supported MCP host is needed for those environments.

## Local development

Install Python 3.11+ and dependencies:

```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS/Linux:
source .venv/bin/activate
pip install -r requirements.txt
```

Set `GEMINI_API_KEY` and `GEOLENS_USER_AGENT` in your environment. Run locally:

```bash
python -m geolens.server
```

The local server uses Streamable HTTP by default. For a stdio MCP client, set `MCP_TRANSPORT=stdio` and run the module as a subprocess.

## Production validation checklist

Before sharing the endpoint with other users, verify all of the following against the deployed URL:

1. An MCP client can initialize and list all seven tools.
2. Requests without the bearer token receive HTTP 401; requests with the token succeed.
3. A photo with retained EXIF GPS returns coordinates and reverse-geocoded details.
4. A photo without GPS returns visual clues and clearly labelled candidate locations.
5. Invalid base64, oversized images, and out-of-range coordinates fail safely.
6. Gemini quota/rate-limit errors and OpenStreetMap timeouts return useful errors without exposing secrets.
7. The Vercel deployment logs contain no API keys, bearer tokens, or image payloads.

## Important limitations

- EXIF GPS is useful only when the original photo retains its GPS metadata. Metadata can be stripped or edited.
- Gemini identifies visual clues; it cannot guarantee an exact location.
- Wikimedia Commons search is text-based. This project does not provide pixel-level reverse-image search.
- Indoor, generic, and rural scenes may not contain enough distinctive evidence for unique geolocation.
- OpenStreetMap's public Nominatim service has a strict usage policy (including a maximum of one request per second). GeoLens caches repeated searches and throttles requests within each running instance, but serverless instances do not share a global rate limiter. Do not use the public endpoint for high-volume production traffic; use a hosted geocoder or your own Nominatim instance and comply with the [Nominatim usage policy](https://operations.osmfoundation.org/policies/nominatim/).
- Public API quotas and Vercel plan limits apply. Free tiers are not unlimited or guaranteed permanently.

## Privacy and security

- Do not submit sensitive images or images of people without appropriate permission.
- Set `GEOLENS_API_TOKEN` before exposing the endpoint publicly.
- Keep API keys in Vercel environment variables. Never commit real secrets.
- The service processes submitted images in memory; avoid logging image contents or retaining uploads unnecessarily.

## Attribution

Place search and reverse-geocoding results are based on OpenStreetMap data and should be attributed to © OpenStreetMap contributors. Wikimedia Commons results remain subject to their individual file licenses.

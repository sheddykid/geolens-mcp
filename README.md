# GeoLens MCP

GeoLens is a photo-geolocation research MCP server. It combines image metadata, Gemini visual analysis, OpenStreetMap place data, and Wikimedia Commons reference photographs to identify plausible locations from photographs.

It returns evidence-backed candidates and uncertainty—not guaranteed exact camera coordinates.

## Capabilities

- `locate_image`: end-to-end photo analysis, candidate discovery, and visual comparison with retrieved Commons photographs.
- `extract_image_metadata`: image dimensions, selected camera metadata, and EXIF GPS coordinates.
- `identify_landmarks`: Gemini analysis of visible location clues.
- `search_visual_matches`: text-based Wikimedia Commons image search (not pixel-level reverse-image search).
- `search_places`: OpenStreetMap place search.
- `verify_location`: check a candidate place against OpenStreetMap.
- `get_location_details`: reverse-geocode coordinates.

## Hosted service

The production MCP endpoint is:

```
https://geolens-mcp.vercel.app/api/mcp
```

The hosted endpoint requires a customer-specific GeoLens API key in the HTTP header:

```
Authorization: Bearer YOUR_GEOLENS_API_KEY
```

API keys are authenticated and rate-limited through the private Supabase backend. The server stores a SHA-256 hash of each key rather than the raw key. Never commit or share API keys, the Supabase service-role key, or Gemini credentials.

### API key management

Customers can create an account at `https://geolens-mcp.vercel.app/dashboard/` to create, list, and revoke their own free-plan API keys and review usage. A newly created raw key is shown once; store it securely. Paid plans and billing are not enabled.

The separate administrator-only endpoint is:

```
https://geolens-mcp.vercel.app/api/admin
```

It supports listing key metadata, issuing a customer key (returned once), and revoking a customer key. It requires an active `admin`-plan GeoLens key; ordinary customer keys are denied. This is an operator API and must never be called from public browser code. The customer dashboard uses a separate authenticated Supabase Edge Function.

See [API access and client setup](docs/API_ACCESS.md) for request examples, defaults, and onboarding instructions. See [launch readiness](docs/LAUNCH_READINESS.md) for remaining external-release work.

## Deploy to Vercel

Import this repository into [Vercel](https://vercel.com/new), keep the project root at the repository root, and configure the following server-side environment variables.

| Variable | Required | Purpose |
| --- | --- | --- |
| `GEMINI_API_KEY` | Yes for visual analysis | Google AI Studio API key. |
| `GEMINI_MODEL` | No | Gemini model identifier; defaults to `gemini-3.5-flash-lite`. |
| `GEOLENS_USER_AGENT` | Yes | Descriptive User-Agent for OpenStreetMap and Wikimedia requests, including a real contact address. |
| `SUPABASE_URL` | Yes | Supabase project URL used by API-key authentication and usage metering. |
| `SUPABASE_SERVICE_ROLE_KEY` | Yes | Supabase server-side service-role credential. Keep private; never expose it to a browser or client. |
| `MAX_IMAGE_BYTES` | No | Hosted image limit; defaults to 3 MiB. |
| `GEMINI_IMAGE_MAX_DIMENSION` | No | Maximum image dimension sent to Gemini; defaults to 1280 pixels. |
| `NOMINATIM_MIN_INTERVAL` | No | Minimum interval between public Nominatim requests in one running instance; defaults to 1.1 seconds. |

The current hosted authentication middleware requires Supabase credentials and fails closed with HTTP 503 if they are missing or unavailable. It does not accept the legacy shared `GEOLENS_API_TOKEN` as a substitute for customer API keys.

After changing environment variables, redeploy the project.

## Connect an MCP client

Configure the client to use the hosted URL above and send the `Authorization: Bearer` header with the API key issued to you. The exact configuration shape depends on the MCP host and client version.

For Antigravity/Gemini CLI, use the current MCP documentation for the installed client version. Do not place credentials in prompts, source files, screenshots, or public configuration repositories.

Vercel does not support the optional long-lived GET-based SSE stream for this deployment. Use Streamable HTTP request/response via POST. The GET endpoint intentionally returns HTTP 405.

## Local development

Install Python 3.11+ and dependencies:

```bash
python -m venv .venv
# Windows:
.venv\\Scripts\\activate
# macOS/Linux:
source .venv/bin/activate
pip install -r requirements.txt
```

Set `GEMINI_API_KEY` and `GEOLENS_USER_AGENT` in your environment. Run the MCP server:

```bash
python -m geolens.server
```

The local server uses Streamable HTTP by default. For a stdio MCP client, set `MCP_TRANSPORT=stdio` and run the module as a subprocess.

The deployed `api/mcp.py` entrypoint additionally enforces customer API keys through Supabase; local direct-server development does not reproduce that hosted authentication middleware.

## Responsible use and limitations

- EXIF GPS is available only when the original image retains valid GPS metadata. Metadata can be stripped or edited.
- Gemini visual analysis can identify clues and plausible sites, but it cannot guarantee an exact location.
- Commons retrieval is text-based. Gemini can compare retrieved reference photographs, but this is not a global pixel-level reverse-image search.
- A visual similarity result is evidence to inspect, not proof that two images depict the same camera position.
- Indoor, generic, rural, or poorly documented scenes may not contain enough distinctive evidence for a unique location.
- Do not use public Nominatim for high-volume production traffic. Its public service has a strict usage policy, including a maximum of one request per second. GeoLens throttles and caches within each running instance, but Vercel serverless instances do not share a global limiter. Use a hosted geocoder or your own Nominatim deployment for sustained traffic and comply with the [Nominatim usage policy](https://operations.osmfoundation.org/policies/nominatim/).
- Wikimedia Commons files have individual licenses and attribution requirements. Check the source file page before redistributing an image.
- Vercel, Gemini, Supabase, and geocoding provider quotas and costs apply. Free tiers are not unlimited or guaranteed.

## Privacy and security

- Do not submit sensitive images or images of people without appropriate permission.
- Treat uploaded photographs as potentially sensitive location data.
- Keep Gemini and Supabase credentials in server-side environment variables only.
- API keys are stored as hashes in the authentication database. Raw customer keys should be shown only at issuance and delivered through a secure channel.
- Avoid logging authorization headers, API keys, image payloads, or unnecessary personal metadata.
- Review data retention and provider terms before offering the service to customers.

## Attribution

Place search and reverse-geocoding results use OpenStreetMap data; provide attribution to © OpenStreetMap contributors. Wikimedia Commons results remain subject to their individual file licenses.

# GeoLens MCP

GeoLens is an evidence-led photo geolocation service exposed through the Model Context Protocol (MCP). It helps an AI assistant investigate where a photograph may have been taken by combining image metadata, visual landmark analysis, geographic search, and reference-image comparison.

The project began as a location-analysis MCP server and was developed into a hosted service with a customer dashboard, API-key authentication, OAuth for Gemini, an image-upload bridge, usage controls, documentation, and automated tests.

**Important:** GeoLens returns evidence-backed location candidates and uncertainty. It does not guarantee an exact camera position. A recognized landmark is not, by itself, proof of where the photographer stood.

## Live service

| Resource | URL |
| --- | --- |
| Website | https://geolens-mcp.vercel.app/ |
| MCP endpoint (Streamable HTTP) | https://geolens-mcp.vercel.app/api/mcp |
| Customer dashboard | https://geolens-mcp.vercel.app/dashboard/ |
| Image upload bridge | https://geolens-mcp.vercel.app/upload/ |
| User documentation | https://geolens-mcp.vercel.app/docs/ |
| Privacy policy | https://geolens-mcp.vercel.app/privacy/ |
| Terms | https://geolens-mcp.vercel.app/terms/ |
| Support | https://geolens-mcp.vercel.app/support/ |
| Admin interface | https://geolens-mcp.vercel.app/admin/ |

The production MCP endpoint uses **Streamable HTTP over POST**. The GET-based SSE stream is not supported by this Vercel deployment and intentionally returns HTTP 405.

## What GeoLens can do

The MCP server exposes these tools:

| Tool | Purpose |
| --- | --- |
| `extract_image_metadata` | Reads image dimensions, supported camera metadata, and available EXIF GPS coordinates. |
| `identify_landmarks` | Uses Gemini vision to interpret visible landmarks, signs, architecture, terrain, and other geographic clues. |
| `search_visual_matches` | Searches Wikimedia Commons for relevant reference photographs using text queries. Gemini can compare retrieved references with the submitted image. This is not a global pixel-level reverse-image search. |
| `search_places` | Searches OpenStreetMap place data for candidate locations. |
| `verify_location` | Checks a proposed place or location against geographic map data. |
| `get_location_details` | Reverse-geocodes coordinates into available place and address details. |
| `locate_image` | Runs the end-to-end image investigation workflow and returns candidate locations with supporting evidence and uncertainty. |
| `locate_uploaded_image` | Retrieves an image from an eligible, temporary GeoLens Supabase Storage signed URL and runs the location workflow. |

### How the investigation works

1. **Inspect the image.** GeoLens checks dimensions and available metadata. If valid EXIF GPS data exists, it can provide a direct coordinate clue.
2. **Interpret visible clues.** Gemini analyzes recognizable landmarks, signs, buildings, roads, coastlines, vegetation, and other visual context.
3. **Generate geographic candidates.** Place and geographic searches are used to find plausible sites.
4. **Retrieve reference imagery.** Wikimedia Commons searches find geographically relevant photographs for comparison.
5. **Check candidates.** OpenStreetMap place data and reverse geocoding help verify names and geographic context.
6. **Report evidence and uncertainty.** The result distinguishes visual identification, geographic verification, reference-image comparison, and the possible camera location. It should not present a nearby map record or a text-search result as independent visual confirmation.

A useful result explains what is supported, what is only plausible, and what evidence is missing. For example, identifying a bridge does not establish the exact spot from which the photograph was taken.

## Connect an MCP client

Use this server URL in an MCP client that supports Streamable HTTP:

```text
https://geolens-mcp.vercel.app/api/mcp
```

For API-key authentication, send:

```http
Authorization: Bearer YOUR_GEOLENS_API_KEY
```

Create an account through the [GeoLens dashboard](https://geolens-mcp.vercel.app/dashboard/), then create an API key. The raw key is displayed once; copy it and store it securely. Do not paste it into public prompts, screenshots, source code, or public configuration files.

Client configuration varies by host and version. Follow the current MCP setup instructions for the client you are using.

## Gemini OAuth connector

GeoLens also supports an OAuth authorization flow for Gemini custom MCP connections. This allows Gemini to authorize against the user's existing GeoLens account rather than requiring the user to manually create and paste an API key.

General connection details:

- MCP server: `https://geolens-mcp.vercel.app/api/mcp`
- Authorization uses the GeoLens OAuth flow and the existing GeoLens dashboard account.
- The consent page is hosted at `/oauth/consent`.
- The configured Gemini redirect URI is:

```text
https://oauth-redirect.googleusercontent.com/r/user_bound_custom-mcp-0abbf9c1d00c8d3591fb30cb
```

- The OAuth token endpoint is configured for `client_secret_post` authentication.

In Gemini, add GeoLens as a custom MCP server and complete the Google redirect, GeoLens sign-in, and authorization-consent steps. The OAuth flow grants the connector access under the signed-in GeoLens account. Never publish the OAuth client secret or access tokens.

### Gemini image input limitation and upload bridge

A Gemini host does not necessarily expose the bytes of an image attached to a chat directly to an external MCP server. This is a host/platform limitation, not something the MCP server can bypass.

GeoLens therefore includes an upload bridge:

1. Open [GeoLens Upload](https://geolens-mcp.vercel.app/upload/).
2. Sign in with the GeoLens account.
3. Upload a supported image.
4. Copy the temporary signed image URL and the generated instruction.
5. Provide that instruction to Gemini so it can call `locate_uploaded_image`.

The upload bridge uses a private Supabase Storage bucket. Supported formats are JPEG, PNG, and WebP; the upload limit is 3 MiB. Signed URLs are temporary (15 minutes). Treat them as private credentials and do not share them publicly. The bridge is a deliberate workaround: it does not mean Gemini automatically forwards every private chat attachment to GeoLens.

## Accounts, API keys, and usage controls

### Customer dashboard

The dashboard lets an authenticated customer:

- Create their own GeoLens account through the supported sign-in flow.
- Create API keys for their own account.
- List and revoke their own keys.
- Review recent activity and usage information exposed by the dashboard.

A newly issued raw API key is shown once. GeoLens stores a SHA-256 hash for API-key verification rather than storing the raw customer key. Lost raw keys cannot be retrieved; revoke the old key and create a new one.

### API-key authentication

Hosted API-key requests use the bearer token header shown above. Customer keys are authenticated against the private Supabase backend and subject to per-key limits and usage metering. Missing or unavailable required Supabase authentication configuration fails closed rather than silently accepting a shared legacy token.

### OAuth authentication and quotas

OAuth requests are associated with the authenticated GeoLens account and metered separately from API-key requests. The current OAuth account limits are:

- 10 requests per minute
- 500 requests per day

Requests that exceed the applicable limit receive HTTP 429. These are service-side limits, not a promise of unlimited free usage.

### Administrator API

The separate operator endpoint is:

```text
https://geolens-mcp.vercel.app/api/admin
```

It supports administrative key metadata operations, customer key issuance, and revocation. It requires an active administrator-plan GeoLens key. Ordinary customer keys are not authorized. This endpoint is for trusted server-side operations only and must never be called from public browser code or embedded in the customer dashboard.

Detailed request examples, authentication behavior, response codes, and onboarding paths are documented in [docs/API_ACCESS.md](docs/API_ACCESS.md).

## Architecture and services

The deployed application combines the following components:

- **Python MCP server** — tool definitions and image-location workflows in `geolens/server.py`.
- **Vercel API entrypoints** — hosted MCP and administrator routes under `api/`.
- **Gemini** — visual interpretation of image content and comparison of retrieved reference photographs.
- **OpenStreetMap / Nominatim** — place search and reverse geocoding.
- **Wikimedia Commons** — searchable reference photographs and source-file attribution metadata.
- **Supabase** — account-backed authentication, private database tables, usage events, quota buckets, and private image storage.
- **Static web application** — public site, dashboard, admin page, OAuth consent, upload bridge, docs, privacy, terms, and support pages under `public/`.
- **Vercel** — production hosting and deployment.
- **GitHub Actions** — automated Python test execution.

### Supabase data and security

The service uses a private Supabase schema named `geolens_private` for API keys, usage events, and rate-limit data. OAuth account usage is recorded independently of API-key usage. Database functions used for privileged quota and metering operations are restricted to the service role.

The `geolens-uploads` Storage bucket is private. Uploads are constrained by file type and size, and the bridge relies on temporary signed URLs rather than making uploaded photographs publicly accessible.

## Project development: from initial MCP to hosted connector

The repository history and implementation evolved through these major stages:

1. **Core photo-geolocation MCP.** Built the Python MCP server and the first image-analysis workflow, with image metadata, visual interpretation, geographic search, and location detail tools.
2. **Evidence gathering.** Added Gemini landmark analysis, OpenStreetMap place search and verification, reverse geocoding, and Wikimedia Commons reference-image retrieval.
3. **End-to-end location workflow.** Added `locate_image` to coordinate the tools and return candidate locations rather than forcing a user to manually chain every analysis step.
4. **Evidence-quality improvements.** Tightened landmark-name normalization and reference-search behavior; reduced irrelevant Commons queries; separated text search, visual similarity, map verification, landmark identification, and camera-position claims. Added explicit uncertainty so a nearby map feature is not mistaken for proof of the camera location.
5. **Hosted application.** Added Vercel deployment configuration and public MCP API routing, then connected the service to Supabase-backed customer authentication and usage tracking.
6. **Customer-facing website.** Built the GeoLens website, dashboard, documentation, support, privacy and terms pages, favicon, and customer key-management flow.
7. **Administrator operations.** Added a protected admin API and interface for issuing, listing, and revoking customer API keys without exposing privileged credentials in browser code.
8. **Gemini connector authorization.** Implemented OAuth discovery/protected-resource metadata, the GeoLens consent page, and account-based authorization for Gemini's custom MCP connection.
9. **Image upload bridge.** Added private image uploads and `locate_uploaded_image` to work around the limitation that a Gemini chat attachment is not automatically passed to an external MCP server.
10. **Quotas and security hardening.** Added separate OAuth account quotas and metering, image payload limits, hosted 3 MiB image caps, private storage constraints, and Wikimedia attribution/license metadata. Removed reliance on the legacy shared `GEOLENS_API_TOKEN` authentication path.
11. **Testing and documentation.** Added regression tests for image handling, EXIF GPS, Commons attribution, OAuth wiring, and related behavior. Fixed Python package imports in GitHub Actions, corrected the EXIF GPS test fixture, and reconciled the onboarding and API-access documentation.

This is a summary of the delivered repository and deployment work, not a claim that every possible MCP host or every image can be geolocated successfully.

## Deploy to Vercel

Import this repository into Vercel with the repository root as the project root. Configure the required server-side environment variables:

| Variable | Required | Purpose |
| --- | --- | --- |
| `GEMINI_API_KEY` | Yes for visual analysis | Google AI Studio API key. |
| `GEMINI_MODEL` | No | Gemini model identifier; defaults to `gemini-3.5-flash-lite`. |
| `GEOLENS_USER_AGENT` | Yes | Descriptive User-Agent for OpenStreetMap and Wikimedia requests, including a real contact address. |
| `SUPABASE_URL` | Yes | Supabase project URL. |
| `SUPABASE_SERVICE_ROLE_KEY` | Yes | Server-side Supabase service-role credential. Never expose it to a browser or client. |
| `MAX_IMAGE_BYTES` | No | Hosted image limit; capped at 3 MiB. |
| `GEMINI_IMAGE_MAX_DIMENSION` | No | Maximum image dimension sent to Gemini; defaults to 1280 pixels. |
| `NOMINATIM_MIN_INTERVAL` | No | Minimum interval between public Nominatim requests in one running instance; defaults to 1.1 seconds. |

The hosted authentication middleware requires Supabase credentials and returns HTTP 503 if the required authentication backend is unavailable. The legacy shared `GEOLENS_API_TOKEN` is not a substitute for customer API keys.

After changing environment variables, redeploy the Vercel project. Keep all secrets in server-side environment variables.

## Local development

Requirements: Python 3.11 or newer.

```bash
python -m venv .venv

# Windows PowerShell
.venv\\Scripts\\Activate.ps1

# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
```

Set `GEMINI_API_KEY` and `GEOLENS_USER_AGENT` in your local environment. Run the MCP server:

```bash
python -m geolens.server
```

The local server uses Streamable HTTP by default. For a stdio MCP client, set `MCP_TRANSPORT=stdio` and run the module as a subprocess.

The deployed `api/mcp.py` entrypoint additionally enforces hosted customer authentication and quota checks through Supabase. Running the Python server directly does not reproduce all hosted authentication, OAuth, and metering middleware.

## Tests and continuous integration

The repository includes a GitHub Actions workflow at `.github/workflows/tests.yml`. It installs the Python requirements and pytest, then runs:

```bash
python -m pytest -q
```

The workflow sets the repository root on `PYTHONPATH`, and `tests/conftest.py` ensures the package is importable in pytest invocation modes. The test suite includes regression coverage for core image/geolocation behavior, EXIF GPS parsing, attribution metadata, and OAuth authentication wiring.

## Known limitations and responsible use

- EXIF GPS is available only if the original image retains valid GPS metadata. Metadata may be stripped, altered, or inaccurate.
- Gemini can interpret visual clues, but model output can be wrong. Verify important conclusions independently.
- Wikimedia Commons retrieval is text-based. It is not a comprehensive reverse-image index or pixel-level global image search.
- A reference photograph that looks similar is not proof that it depicts the same scene, date, or camera position.
- OpenStreetMap records can establish that a mapped feature exists; they do not independently prove that the submitted image depicts it.
- A landmark's coordinates are not the photographer's coordinates. Exact camera position requires additional scene geometry or other independent evidence.
- Indoor, generic, rural, low-resolution, or poorly documented scenes may not contain enough distinctive clues to identify a unique location.
- Public Nominatim is not intended for high-volume production traffic. GeoLens throttles requests within each running instance, but Vercel serverless instances do not share a global limiter. Use a suitable hosted geocoder or your own Nominatim deployment for sustained traffic and follow the [Nominatim usage policy](https://operations.osmfoundation.org/policies/nominatim/).
- Wikimedia Commons files have individual licenses and attribution requirements. Check the original file page before redistributing any image.
- Gemini, Supabase, Vercel, and geocoding provider quotas and costs apply. Free tiers are not unlimited or guaranteed.

## Privacy and security

Photographs can contain sensitive location, personal, and device information.

- Do not upload sensitive images or images of people unless you have appropriate permission and a lawful reason.
- Treat uploaded photographs and signed upload URLs as private data.
- Keep Gemini credentials, Supabase service-role credentials, OAuth client secrets, and API keys out of source control and browser code.
- API keys are stored as hashes; raw customer keys are shown only when issued.
- Do not log authorization headers, tokens, image payloads, or unnecessary personal metadata.
- Review the live [privacy policy](https://geolens-mcp.vercel.app/privacy/) and [terms](https://geolens-mcp.vercel.app/terms/) before using the service with real user data.

## Attribution

GeoLens uses OpenStreetMap data for place search and reverse geocoding. Provide attribution to © OpenStreetMap contributors. Wikimedia Commons reference files remain subject to their individual licenses and attribution requirements; consult each source file's page.

## Project documentation

- [API access, authentication, and onboarding](docs/API_ACCESS.md)
- [Launch readiness and remaining release considerations](docs/LAUNCH_READINESS.md)
- [Hosted MCP documentation](https://geolens-mcp.vercel.app/docs/)
- [GeoLens website](https://geolens-mcp.vercel.app/)

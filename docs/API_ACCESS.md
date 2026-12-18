# GeoLens API access and client setup

## Hosted endpoint

MCP Streamable HTTP endpoint:

`https://geolens-mcp.vercel.app/api/mcp`

The Vercel deployment intentionally rejects long-lived GET-based SSE streams with HTTP 405; MCP clients should use POST request/response transport.

## Customer authentication

Every hosted MCP HTTP request must include:

```http
Authorization: Bearer YOUR_GEOLENS_API_KEY
```

The gateway accepts issued GeoLens API keys or valid Supabase OAuth access tokens. API keys receive shared per-key minute/day limits. OAuth accounts receive shared account-level limits of 10 requests/minute and 500/day, with usage recorded against the authenticated Supabase user. Authentication and quota checks fail closed if Supabase is unavailable.

| HTTP status | Meaning |
| --- | --- |
| 401 | Missing, invalid, expired, or revoked API key. |
| 429 | API-key or OAuth-account request limit exceeded. |
| 503 | Authentication backend is not configured or temporarily unavailable. |
| 405 | GET-based SSE is not supported; use POST transport. |

Do not paste keys into prompts, commit them to source control, expose them in browser code, or include them in logs.

## Administrator API-key management

The administrator-only management endpoint is:

`https://geolens-mcp.vercel.app/api/admin`

All requests require an active API key whose plan is `admin`. Customer keys receive HTTP 403. This endpoint is intended for trusted server-side operator use; never call it directly from browser code or expose the administrator key in a website.

### List issued keys

```http
GET /api/admin
Authorization: Bearer YOUR_ADMIN_API_KEY
```

Returns key metadata and 30-day request/error counts. It never returns stored hashes or raw customer keys.

### Create a customer key

```http
POST /api/admin
Authorization: Bearer YOUR_ADMIN_API_KEY
Content-Type: application/json

{
  "owner_label": "Example customer",
  "plan": "free"
}
```

Optional fields:

- `requests_per_minute`
- `requests_per_day`
- `expires_at` — ISO-8601 timestamp including timezone, e.g. `2027-01-01T00:00:00Z`

Defaults are 10 requests/minute and 500/day for `free`, and 60/minute and 10,000/day for `pro`. Limits must be positive and cannot exceed 600/minute or 100,000/day. Customer keys cannot be created with the `admin` plan.

The response contains the raw key exactly once. Copy it immediately into a secure password manager or the customer's secret store. The database stores only its SHA-256 hash; the raw key cannot be retrieved later. If it is lost, revoke it and create a replacement.

### Revoke a customer key

```http
DELETE /api/admin
Authorization: Bearer YOUR_ADMIN_API_KEY
Content-Type: application/json

{
  "key_id": "UUID_FROM_LIST_KEYS"
}
```

Revocation takes effect on subsequent authenticated requests. Administrator-plan keys cannot be revoked through this endpoint, preventing accidental lockout.

### Example operator request (PowerShell)

Set the admin key in a protected environment variable first; do not hard-code it in a script committed to Git:

```powershell
$headers = @{ Authorization = "Bearer $env:GEOLENS_API_KEY" }
Invoke-RestMethod -Method Get -Uri "https://geolens-mcp.vercel.app/api/admin" -Headers $headers
```

To create a key:

```powershell
$body = @{ owner_label = "Example customer"; plan = "free" } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "https://geolens-mcp.vercel.app/api/admin" -Headers $headers -ContentType "application/json" -Body $body
```

Treat the returned `key` field as a secret. Do not paste the response into chat or save it in a public file.

## Customer onboarding: current process

GeoLens now supports administrator-issued customer keys, listing key metadata, and revoking keys. The customer dashboard supports Supabase Auth sign-in, usage summaries, API-key creation, listing, and revocation. Billing is not implemented; customer key management is available through the dashboard rather than public administrator endpoints.

Recommended operator workflow:

1. Confirm the customer's intended use and expected request volume.
2. Use the administrator API to issue a unique key and choose the appropriate plan/limits.
3. Deliver the raw key once through a secure channel.
4. Ask the customer to store it in their MCP client's secret/header configuration.
5. Verify a successful MCP initialize/list-tools exchange using that customer's key.
6. Monitor request/error counts and last-used time through the administrator API.
7. Revoke and replace compromised or lost keys.

## Client configuration

In the MCP host's server configuration, set:

- URL: `https://geolens-mcp.vercel.app/api/mcp`
- Transport: Streamable HTTP
- Header: `Authorization: Bearer <issued key>`

Configuration syntax varies by host and version. Follow the host's current documentation and use its supported secret store.

## Operator environment

The Vercel deployment needs these server-side environment variables:

- `SUPABASE_URL`
- `SUPABASE_SERVICE_ROLE_KEY` (server-side only)
- `GEMINI_API_KEY`
- `GEMINI_MODEL` (optional)
- `GEOLENS_USER_AGENT`
- Optional image/geocoder tuning: `MAX_IMAGE_BYTES` (may lower, never raise, the hosted 3 MB cap), `GEMINI_IMAGE_MAX_DIMENSION`, `NOMINATIM_MIN_INTERVAL`

The legacy `GEOLENS_API_TOKEN` is not used and must not be configured.

Supabase has announced deprecation of legacy `service_role` API keys in early 2027. Plan a controlled migration to the newer secret-key model, updating the backend's Supabase request headers and testing before disabling the legacy key. Never expose either credential to customers.

## Pre-customer release checklist

- [ ] Confirm production deployment is Ready and both endpoints are reachable.
- [ ] Test missing, malformed, revoked, expired, and rate-limited keys.
- [ ] Test administrator list/create/revoke with the owner key.
- [ ] Verify a non-admin customer key receives 403 from the admin endpoint.
- [ ] Verify API-key and OAuth-account minute/day quotas are enforced across concurrent serverless instances.
- [ ] Verify API-key and OAuth usage telemetry contains no raw credentials or image contents.
- [ ] Configure provider usage/cost alerts and operational error monitoring.
- [ ] Publish privacy, retention, acceptable-use, and support/revocation policies.
- [ ] Replace public Nominatim before sustained high-volume traffic.
- [ ] Document commercial terms before advertising paid plans.

## Product gaps before self-service launch

1. Customer identity/account model and verified contact channel.
2. Customer dashboard for usage and key management.
3. Self-service key rotation/revocation with appropriate authentication.
4. Billing/payment integration if paid plans are offered.
5. Published privacy policy, retention schedule, and acceptable-use policy.
6. Operational monitoring, alerting, support, and incident-response procedures.

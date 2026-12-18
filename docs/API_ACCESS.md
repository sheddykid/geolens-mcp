# GeoLens API access and client setup

## Hosted MCP endpoint

Use the Streamable HTTP endpoint:

`https://geolens-mcp.vercel.app/api/mcp`

The hosted service supports POST-based MCP Streamable HTTP requests. GET-based SSE streams are not supported and return HTTP 405.

## Choose an authentication method

GeoLens supports two separate authentication paths:

1. **GeoLens API key** — use this for MCP clients where you manually configure an Authorization header.
2. **Supabase OAuth** — use this for clients, including the Gemini custom MCP connector, that support the OAuth authorization flow. Sign in with your existing GeoLens dashboard account and approve access when prompted.

Both credential types are accepted as bearer tokens:

```http
Authorization: Bearer YOUR_API_KEY_OR_OAUTH_ACCESS_TOKEN
```

API keys are checked against their individual limits. OAuth requests are checked against account-level limits of 10 requests per minute and 500 per day. Usage is recorded against the API key or authenticated Supabase account, respectively. Quota checks and authentication fail closed if Supabase is unavailable.

| HTTP status | Meaning |
| --- | --- |
| 401 | Missing, invalid, expired, or revoked API key/OAuth access token. |
| 403 | Authenticated customer key attempted an administrator-only action. |
| 429 | API-key or OAuth-account request limit exceeded. |
| 503 | Authentication backend is not configured or temporarily unavailable. |
| 405 | Unsupported GET-based SSE request; use POST Streamable HTTP. |

Never paste credentials into prompts, commit them to source control, expose them in browser code, or include them in logs.

## Customer dashboard

The customer dashboard is available at:

`https://geolens-mcp.vercel.app/dashboard/`

Sign in with the GeoLens account you use for OAuth authorization. The dashboard supports:

- Viewing account usage.
- Creating customer API keys.
- Listing your own keys.
- Revoking your own keys.

A newly created API key is shown once. Copy it immediately into a secure password manager or your MCP client's secret store. The raw key cannot be retrieved later; revoke a lost key and create a replacement.

The dashboard is the normal self-service path for customers. You do not need an administrator API key to manage your own customer keys there.

## Administrator-only API

The administrator management endpoint is:

`https://geolens-mcp.vercel.app/api/admin`

This endpoint is for trusted server-side operators only. It requires an active API key whose plan is `admin`. Customer keys receive HTTP 403. Never call this endpoint from browser code or expose an administrator key in a website.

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

The response contains the raw key exactly once. Deliver it through a secure channel and ask the customer to store it securely.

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

## Onboarding workflows

### Self-service customer

1. Open the customer dashboard and sign in.
2. Create an API key and copy it immediately.
3. In the MCP host, add the GeoLens Streamable HTTP endpoint.
4. Configure the header as `Authorization: Bearer <your key>`, using the host's secret store.
5. Initialize the MCP connection and confirm that the GeoLens tools are listed.
6. Return to the dashboard to review usage or revoke the key when necessary.

### Gemini OAuth connector

1. In Gemini, add GeoLens as a custom MCP server using the hosted endpoint.
2. Complete the OAuth sign-in using your existing GeoLens dashboard account.
3. Review and approve the requested access.
4. Gemini should then use the OAuth connection; do not manually paste an API key into the OAuth flow.

### Operator-provisioned customer

Use the administrator API only when an operator needs to issue a key on a customer's behalf:

1. Confirm the customer's intended use and expected request volume.
2. Issue a unique key and choose the appropriate plan/limits.
3. Deliver the raw key once through a secure channel.
4. Have the customer configure it in their MCP client's secret/header settings.
5. Verify a successful MCP initialize/list-tools exchange.
6. Monitor request/error counts and last-used time through the administrator API.
7. Revoke and replace compromised or lost keys.

## Client configuration

For an API-key-based MCP client, configure:

- **URL:** `https://geolens-mcp.vercel.app/api/mcp`
- **Transport:** Streamable HTTP
- **Header:** `Authorization: Bearer <issued key>`

For OAuth-capable clients, select the OAuth sign-in flow instead of manually supplying a bearer token. Configuration screens vary by host and version; use the host's supported secret store and current client instructions.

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
- [ ] Test missing, malformed, revoked, expired, and rate-limited API keys and OAuth tokens.
- [ ] Test dashboard key creation, listing, and revocation using a normal customer account.
- [ ] Test administrator list/create/revoke with the owner key.
- [ ] Verify a non-admin customer key receives 403 from the admin endpoint.
- [ ] Verify API-key and OAuth-account minute/day quotas are enforced across concurrent serverless instances.
- [ ] Verify API-key and OAuth usage telemetry contains no raw credentials or image contents.
- [ ] Configure provider usage/cost alerts and operational error monitoring.
- [ ] Publish privacy, retention, acceptable-use, and support/revocation policies.
- [ ] Replace public Nominatim before sustained high-volume traffic.
- [ ] Document commercial terms before advertising paid plans.

## Remaining product gaps

1. Billing/payment integration if paid plans are offered.
2. Published privacy policy, retention schedule, and acceptable-use policy review.
3. Operational monitoring, alerting, support, and incident-response procedures.
4. Customer-facing documentation for limits, support, and service availability.

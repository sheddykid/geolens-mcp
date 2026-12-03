# GeoLens API access and client setup

## Hosted endpoint

`https://geolens-mcp.vercel.app/api/mcp`

Transport: MCP Streamable HTTP. The Vercel deployment intentionally rejects long-lived GET-based SSE streams with HTTP 405; clients should use POST request/response transport.

## Authentication

Every hosted MCP HTTP request must include:

```http
Authorization: Bearer YOUR_GEOLENS_API_KEY
```

The key is customer-specific. The API gateway hashes the presented key with SHA-256, authenticates the hash against the private Supabase schema, checks per-key request limits, and records usage telemetry. Authentication is fail-closed.

Expected gateway responses:

| HTTP status | Meaning |
| --- | --- |
| 401 | Missing, invalid, expired, or revoked API key. |
| 429 | Per-key request limit exceeded. A `Retry-After` header is returned. |
| 503 | Authentication backend is not configured or temporarily unavailable. |
| 405 | GET-based SSE is not supported by the Vercel deployment; use POST transport. |

Do not paste keys into chat prompts, commit them to source control, expose them in browser code, or include them in logs.

## Customer onboarding: current process

The repository currently has no public signup endpoint, customer dashboard, billing flow, or self-service key rotation UI. Customer access is operator-provisioned.

Recommended operator workflow:

1. Confirm the customer's intended use and expected request volume.
2. Create a customer-specific random API key using a trusted, secure provisioning process.
3. Store only its SHA-256 hash and required metadata in the private Supabase API-key table.
4. Assign the appropriate plan and request-per-minute/request-per-day limits.
5. Deliver the raw key once through a secure channel. Do not put it in a GitHub issue, repository, or ordinary application log.
6. Ask the customer to store it in their MCP client's secret/header configuration.
7. Verify a successful MCP initialize/list-tools exchange and confirm usage telemetry.
8. Record the owner, issue date, plan, limits, and revocation contact in the operator's secure records.

The raw key must not be recoverable from the stored hash. If a customer loses a key, revoke it and issue a replacement rather than trying to retrieve the original.

Do not run ad hoc SQL copied from this document: use the project's reviewed Supabase schema and provisioning process. Never expose `SUPABASE_SERVICE_ROLE_KEY` to customers.

## Client configuration

In the MCP host's server configuration, set:

- URL: `https://geolens-mcp.vercel.app/api/mcp`
- Transport: Streamable HTTP
- Header: `Authorization: Bearer <issued key>`

Configuration syntax varies by host and version. Follow the host's current documentation and store the key in its supported secret store or environment-variable mechanism.

## Operator environment

The Vercel deployment needs these server-side environment variables:

- `SUPABASE_URL`
- `SUPABASE_SERVICE_ROLE_KEY`
- `GEMINI_API_KEY`
- `GEMINI_MODEL` (optional)
- `GEOLENS_USER_AGENT`
- Optional image/geocoder tuning: `MAX_IMAGE_BYTES`, `GEMINI_IMAGE_MAX_DIMENSION`, `NOMINATIM_MIN_INTERVAL`

The legacy `GEOLENS_API_TOKEN` is not a substitute for the current Supabase-backed customer-key authentication middleware.

## Pre-customer release checklist

- [ ] Issue separate keys for separate customers and environments.
- [ ] Confirm invalid, revoked, and expired keys receive 401.
- [ ] Confirm minute/day limits are enforced across serverless instances by Supabase.
- [ ] Confirm usage telemetry does not include raw keys or image contents.
- [ ] Confirm service-role and Gemini secrets are not exposed in client bundles or logs.
- [ ] Define support contact, key revocation, and replacement procedure.
- [ ] Publish acceptable-use, privacy, and retention terms.
- [ ] Set cost/usage alerts for Gemini, Vercel, Supabase, and geocoding.
- [ ] Replace public Nominatim with a suitable hosted/self-managed geocoder before sustained high-volume use.
- [ ] Validate MCP initialization and all tools using a non-owner customer key.
- [ ] Document the actual plan limits and any commercial terms before advertising plans.

## Product gaps before self-service launch

1. Secure key issuance and rotation interface.
2. Customer identity/account model and verified contact channel.
3. Customer usage dashboard and quota visibility.
4. Billing/payment integration if paid plans are offered.
5. Published privacy policy, retention schedule, and acceptable-use policy.
6. Operational monitoring, alerting, support, and incident-response procedures.

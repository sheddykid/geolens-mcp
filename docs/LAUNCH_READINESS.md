# GeoLens launch readiness

This checklist separates implemented capabilities from external-release requirements that still need live validation.

## Implemented

- [x] README documents the hosted MCP endpoint, customer authentication, and administrator API.
- [x] Private Supabase API-key, usage, and rate-limit tables have RLS enabled.
- [x] Customer keys are stored as SHA-256 hashes, not raw values.
- [x] Shared per-key minute/day rate limits are enforced through Supabase.
- [x] Administrator-only database RPCs issue, list, and revoke customer keys.
- [x] RPC execute privileges are limited to `service_role`; `anon` and `authenticated` cannot execute them.
- [x] Administrator API endpoint supports list, create-once, and revoke operations.
- [x] Customer keys cannot create admin keys or revoke administrator keys.
- [x] Legacy optional-token MCP route has been replaced with the same mandatory customer-key auth app.
- [x] SQL create/revoke flow was exercised using a temporary test key, which was immediately revoked.

## Implemented hardening

- [x] OAuth tokens are validated with Supabase Auth, receive shared account-level minute/day quotas, and are metered against the authenticated user.
- [x] Image Base64 size is checked before decoding; the hosted limit cannot exceed 3 MB.
- [x] Wikimedia Commons results include creator, license, license URL, credit, attribution, and usage terms when supplied.
- [x] Automated regression tests and GitHub Actions CI cover image parsing, GPS extraction, landmark variants, Commons metadata, and OAuth quota/metering wiring.

## Required live validation before inviting customers

- [x] Confirm latest Vercel production deployment is Ready.
- [x] Verify unauthenticated requests to `/api/admin` return 401; also verified `/api` and `/api/mcp` reject unauthenticated requests.
- [ ] Verify owner/admin key can list keys and see only metadata, not hashes.
- [ ] Create one temporary customer key through the HTTP API, verify it authenticates to MCP, then revoke it and verify it receives 401.
- [ ] Verify a non-admin customer key receives 403 from `/api/admin`.
- [ ] Verify invalid, expired, revoked, and rate-limited keys receive expected responses.
- [ ] Confirm minute/day quotas remain shared across concurrent serverless instances.
- [ ] Confirm logs never include raw keys, OAuth tokens, authorization headers, or uploaded image bytes.
- [ ] Configure provider usage/cost alerts and operational error monitoring.
- [ ] Publish privacy, retention, acceptable-use, and support/revocation policies.
- [ ] Set up a support contact and incident/key-compromise response.
- [ ] Replace public Nominatim before sustained high-volume traffic; current throttling is per serverless instance, not global.

## Scale and commercial readiness

- [x] Customer identity and self-service signup implemented through Supabase Auth with email confirmation controlled by project settings.
- [x] Customer dashboard supports usage summaries, key creation, key listing and revocation.
- [x] Customer-owned key revocation is scoped to the authenticated account.
- [ ] Establish plan limits from measured Gemini, Vercel, Supabase, and geocoding costs.
- [ ] Add billing only after pricing, taxes, refunds, support, and terms are defined.
- [ ] Migrate the backend from the legacy Supabase `service_role` key to the newer secret-key model before Supabase's announced early-2027 deprecation.

## Release rule

Do not advertise unrestricted general availability until the required live validation and privacy/support work above has passed. A successful owner-key test validates one access path; it does not establish tenant-scale reliability, cost controls, or production support readiness.

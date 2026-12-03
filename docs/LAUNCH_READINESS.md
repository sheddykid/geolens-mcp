# GeoLens launch readiness

This checklist separates documentation/deployment work from controls that still need operational validation.

## Completed in repository

- [x] README describes the current hosted endpoint and customer-specific Bearer authentication.
- [x] README lists the current Supabase and Gemini server-side environment variables.
- [x] README explains the Vercel POST-only Streamable HTTP constraint.
- [x] API access guide documents authentication responses and the current operator-provisioned onboarding model.
- [x] API access guide documents key replacement, client configuration, and operator responsibilities.

## Required before inviting external customers

- [ ] Confirm the production Vercel deployment is Ready and serves the updated documentation.
- [ ] Test initialize and tools/list with a non-owner customer key.
- [ ] Test missing, malformed, revoked, expired, and rate-limited keys.
- [ ] Verify minute/day quotas are shared across concurrent serverless instances.
- [ ] Verify usage events contain no raw key, image bytes, or unnecessary image metadata.
- [ ] Review Supabase backups, access policies, service-role exposure, and key issuance permissions.
- [ ] Configure provider usage/cost alerts and operational error monitoring.
- [ ] Publish privacy, retention, acceptable-use, and support/revocation policies.
- [ ] Set up a support contact and a documented incident/key-compromise response.
- [ ] Decide whether external access is invitation-only or open signup; do not advertise self-service signup until it exists.

## Scale and commercial readiness

- [ ] Replace public Nominatim with a provider/deployment suitable for expected traffic; per-instance throttling is not a global limit.
- [ ] Set actual free/pro quotas from measured Gemini, Vercel, Supabase, and geocoding costs.
- [ ] Implement customer usage visibility and quota notifications.
- [ ] Implement secure self-service key rotation/revocation if customer volume justifies it.
- [ ] Add billing only after plan limits, costs, refund/support handling, and terms are defined.

## Release rule

Do not describe GeoLens as generally available or production-ready for unrestricted traffic until the required external-customer checks above have passed. A successful owner-key test confirms that one authenticated path works; it does not validate onboarding, tenant isolation, cost controls, or scale.

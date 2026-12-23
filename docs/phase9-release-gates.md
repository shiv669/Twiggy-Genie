# Phase 9 release gates

Checked 2026-12-23. This records release blockers, not a readiness claim.

## Competition date check

The current [AccioJob rules](https://testingauth.acciojob.com/aiopen/rules.html) and [sample brief schedule](https://testingauth.acciojob.com/aiopen/sample-brief.html) say the Round 2 brief unlocks on Dec 21, submissions close Dec 26 at 11:59 PM IST, and the live link stays available through Jan 31. The working instructions in this project state Dec 27 as the submission deadline. Use the official AccioJob date unless the organizer confirms a different deadline. GitHub's public repository metadata records creation on Dec 22, 2026 at 17:43 UTC, after the published Dec 21 unlock; repository visibility and main branch were verified publicly.

## Database credential exposure

The read-only AWS preflight returned database connection credentials in Lightsail deployment-history responses for Twiggy deployment versions 1 and 4. The values are not reproduced here or retained in project evidence. Treat both the historical bootstrap/master credential and application-role credential as exposed. Do not create another deployment until both are rotated, the currently active API is updated with the new application credential, the application connection is verified, and old credential access is rejected. Restrict access to the Lightsail deployment history and review AWS audit records for access outside the expected operator session. Historical deployment records may retain their old environment values.

The local deployment script now requests only container image metadata, version and public-endpoint fields from deployment history. This limits future local reads but does not clear values already held in Lightsail history.

The preflight did not mutate AWS. It verified the intended account and region, the existing Twiggy-only Lightsail service and private PostgreSQL resource, and public `/health`, `/ready` and unauthenticated `/mcp` behavior. Pursuit was not queried or changed. Do not copy database environment values into diagnostics, issue trackers or Git.

## Inference entitlement

No checked provider is cleared for public consumer inference. Groq's terms contain a consumer-use restriction; Gemini's current free-tier terms restrict consumer use and allow unpaid prompts to be used for product improvement/human review; OpenRouter's free model request failed with 429 and candidate-provider end-user terms remain unverified. NVIDIA's configured credential is developer access. Cloudflare's authenticated catalog is available, but account quota/subscription reads fail and no inference request was made because overflow can be billable. Keep public Genie inference disabled until an eligible provider and zero-unapproved-billing configuration are established.

## Deployment migration path

The current Lightsail release script only runs its bootstrap container before the first API deployment. Existing API releases do not automatically execute later schema migrations. Migration `007_inference_budget.sql` is additive and applies locally through the locked migration runner, but the production execution path must be updated and authorized before any release that depends on it. The intended application role needs DML access to the new budget table. Do not run migrations with the long-lived application role or assume uploading an image applies them.

## Operator actions to unblock release

1. Rotate the Lightsail PostgreSQL master and application-role credentials, update the active Twiggy deployment, and verify old credentials fail. Supply no secret values to chat or Git.
2. Confirm an existing provider contract/entitlement permits serving public consumer inference through 2027-01-31 with a known no-billing limit, or authorize a suitable paid plan. Do not activate unverified fallback routes.
3. Provide an approved commercial-capable frontend hosting account or approve another existing hosting arrangement supporting the authenticated proxy and SSE. Vercel Hobby is not eligible for this consumer service.
4. Confirm access to the public GitHub repository/account if the existing remote cannot publish the verified release branch.

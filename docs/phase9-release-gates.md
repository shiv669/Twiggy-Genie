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

## Phase 9C update (2026-12-23)

The owner confirmed the Cloudflare account is on Workers Free and authorized direct Workers AI calls within that allowance. GPT-OSS 120B and 20B were exercised against the local authenticated MCP agent. The measured six-case results were 4/6 and 2/6, and both failed a read-only comparison with invalid structured intent while preserving the empty cart. This is a functional release blocker, not a successful acceptance. No Cloudflare paid service or AI Gateway was used. The configured application cap is 8,000 estimated neurons/day, below the published 10,000 free allowance; exact current account remainder and monetary usage are unknown.

The master-password update for the existing private Twiggy database completed as a Lightsail operation on 2026-12-23. The operation was confirmed terminal-successful, the database returned to `available`, and the new value was stored in the local DPAPI-protected secret file. Historical deployment records may still contain the revoked master value. Direct old-password rejection and database authentication with the new value were not independently exercised from this workstation. The restricted application-role password has not yet been rotated. No production migration or application deployment has run; the current public URL remains the previous commerce/MCP service.

The latest local full regression after adding the Cloudflare neuron column/grant passed 114 tests with one skip, 200 independent catalogue comparisons with zero mismatch, 86 MCP acceptance checks, and the existing MCP security checks. Both local API and web Docker images built; Next.js typecheck, lint, production build, and the same-origin MCP proxy contract passed. These checks do not constitute public acceptance.

## Operator actions to unblock release

1. Rotate the Lightsail PostgreSQL master and application-role credentials, update the active Twiggy deployment, and verify old credentials fail. Supply no secret values to chat or Git.
2. Confirm an existing provider contract/entitlement permits serving public consumer inference through 2027-01-31 with a known no-billing limit, or authorize a suitable paid plan. Do not activate unverified fallback routes.
3. Provide an approved commercial-capable frontend hosting account or approve another existing hosting arrangement supporting the authenticated proxy and SSE. Vercel Hobby is not eligible for this consumer service.
4. Confirm access to the public GitHub repository/account if the existing remote cannot publish the verified release branch.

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

The release-container acceptance then exercised the new API entrypoint and Next.js proxy with disposable PostgreSQL. It migrated and seeded the database, rotated the runtime role, verified new login, rejected the old password, and terminated the old role sessions. Through the web container, `/ready` succeeded, the evaluation-token path returned a bearer, and the official MCP client discovered all eight tools and completed authenticated search over Streamable HTTP.

A read-only public probe on 2026-12-23 returned HTTP 200 from `/health` and `/ready`, HTTP 401 for unauthenticated `/mcp`, and no consumer page at `/`. This confirms the old API-only service remains active and still rejects unauthenticated MCP traffic; it is not acceptance of the new web release.

The latest read-only AWS deployment inspection still showed API-only version 4 active, with no web container. The existing service remains Small, scale 1; the AWS power catalog reports 0.5 vCPU, 1 GiB RAM and USD 15/month for the container service. Local release images are 273 MB (API) and 412 MB (web). The two-container release passed functional local acceptance, but peak memory and CPU under concurrent real inference have not been measured, so capacity fit at the existing configuration is not yet established.

This test exposed a real integration defect: the Next.js `/mcp` proxy dropped `Mcp-Method` and `Mcp-Name`, which the selected MCP 2026 protocol checks against the JSON-RPC body. The proxy now preserves both and allows them in exact-origin preflight. The release runbook also replaces container-local `localhost` with Lightsail's documented private service DNS form. This was verified with a matching local Docker network alias; actual AWS private-service DNS remains unverified until deployment.

## Operator actions to unblock release

1. Rotate the exposed provider credentials in their consoles and update only the ignored root `.env`. Do not share values. The Lightsail master-password rotation is complete; production application-role rotation and migrations will run during the approved release deployment.
2. Cloudflare Workers Free usage is authorized for this service, but the exposed credential must be rotated before further use. The tested model configuration also has unresolved agent failures, so public inference remains disabled pending corrected focused regressions.
3. The existing Lightsail container can package the API and Next.js proxy together without new infrastructure. Actual AWS private service routing and full deployment remain unverified.
4. The public repository is accessible. Push the release branch after credential and inference gates pass.

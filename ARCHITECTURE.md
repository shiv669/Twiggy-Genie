# Architecture

`src/db.py` opens Psycopg connections. `src/api.py` retains Phase 1 catalogue search. `src/domain.py` holds deterministic eligibility rules. `src/commerce.py` owns authentication, carts, previews, placement and lifecycle operations. `src/server.py` validates HTTP inputs and mounts the official SDK Streamable HTTP app. `src/mcp_server.py` only adapts validated tool arguments to the same domain operations. The official source stays in `twiggy_genie_v1`; `scripts/audit.py`, `scripts/seed.py`, and `scripts/oracle.py` preserve its audit and differential tests.

## Ownership and transactions

The bearer token selects a user through a stored token hash. Browser or model supplied user IDs are ignored. Every cart and order belongs to one user. Cart edits, profile updates, previews, high value confirmations, placement, tracking transitions and cancellation each use one Psycopg connection and PostgreSQL transaction. They lock the user row first, serializing competing actions for that user. Placement also locks the preview row. The consumed flag and unique order constraints prevent duplicate placement. A failed operation rolls back all writes.

Cart mutations fetch current catalogue facts and check city, `is_open`, diet, Jain status, allergens, quantity and total budget before writing. Rejected replacements preserve the original cart. Successful edits increment its revision. One cart contains one restaurant.

## Confirmation

The selected design stores a complete authoritative JSON snapshot and canonical SHA256 fingerprint. The random confirmation token is returned once; only its hash is stored. It binds user, cart, revisions, restaurant, dish IDs, quantities, prices, total, restrictions, address and expiry. Placement recalculates from PostgreSQL and compares the fingerprint under locks. Immutable order items and a snapshot preserve history. A fingerprint without supporting data would be harder to audit; a signed self contained token would still need database state for single use and concurrency and adds key management.

Above Rs 2,000, a separate endpoint records exact total acknowledgment and issues a second random token. Placement requires both and atomically consumes them. A future Genie UI must obtain the second acknowledgment from a separate user action. The protocol cannot prove human presence behind an external client.

## Delivery simulation and limits

The evaluation reference point is the arithmetic mean of restaurant coordinates for its city. ETA is `prep_minutes + ceil(haversine_km × 3) + 5`. Order statuses derive from persisted placement time when tracked, then enter status history. Cancellation is allowed through `ACCEPTED` only.

Input bodies are capped at 16 KiB. Account and evaluation endpoints have per process rate limits; a shared limiter would be needed across replicas. Connections are opened per operation; pooling is a later throughput improvement. Source allergen labels are the available authority. The Genie browser interface is implemented locally; it has not been deployed to AWS.

## MCP trust boundary

The FastAPI mount authenticates every `/mcp` HTTP request before SDK routing. Each tool reads the bearer from its own MCP request context and authenticates again. The SDK's legacy session key cannot substitute for a bearer or select a user. Modern requests have no transport session. Search and menu use authenticated profile restrictions and existing deterministic eligibility; order mutations call the existing transactional commerce functions. Tool outputs never include restaurant descriptions. Status tracking may persist elapsed lifecycle transitions, so it is marked as a mutation in MCP annotations.

The pinned SDK generates argument models that otherwise ignore unknown fields. The MCP adapter sets those generated models to `extra=forbid` and regenerates their schemas. This is a version-specific SDK integration point and must be rechecked on SDK upgrades.

The tool contract separates discovery, candidate selection, authoritative cart, reviewed checkout, high value acknowledgment, and final receipt. The preview fingerprint and PostgreSQL locks remain the authorization boundary. This follows the useful separation of discovery, checkout and authorization in UCP and AP2 without implementing either protocol or payments. A recommendation is never an order authorization. A client supplied approval protocol cannot attest that a human was present.

JSON trace records contain request ID, tool, outcome code, duration, cart revision and an estimated mutation count. They do not contain bearer tokens, confirmation IDs or delivery addresses. The installed OpenTelemetry API has no SDK/exporter, so no distributed spans are claimed. The SDK includes MCP Apps, but no available rendered client was verified; no UI resource is part of the required confirmation path. Multi round trip requests are unnecessary for the mandatory tools.

## Deployment boundary

The Linux image contains only source, synthetic catalogue, migrations, dependencies and the public Sydney RDS CA bundle. It runs as a nonroot user with one Uvicorn worker. `TWIGGY_ENV=production` requires an explicit database URL and forces PostgreSQL `sslmode=verify-full`; a missing database produces bounded 503 responses on health and readiness. A dedicated bootstrap deployment holds the master credential temporarily, applies checksum-locked migrations under an advisory lock, seeds the source catalogue, and grants table DML to a restricted application role. The app deployment replaces bootstrap and receives only the restricted credential. No migration runs on ordinary app startup.

Lightsail's HTTPS service at `https://twiggy-genie-api.ahrd9t8xc4ys6.ap-southeast-2.cs.amazonlightsail.com` routes `/api/eval/token` and `/mcp` to the same application. The private Sydney Lightsail PostgreSQL 16 database stores durable application state. Bootstrap deployment 1 applied migrations and loaded 120 restaurants and 3,000 dishes with zero users and orders. API deployment 2 uses the restricted `twiggy_app` role. Legacy MCP transport sessions remain process local; scaling beyond one replica would require sticky routing. AWS environment variables expose database credentials to authorized Lightsail control-plane operators. Public SDK tests passed modern and legacy protocol checks and cross-user session isolation. MCP Inspector CLI 2.20.0 completed a public ordering and cancellation journey. There is no OAuth server, payment processing or real restaurant dispatch.

## Local agent execution experiment

`twiggy/agent.py` contains three experimental controllers over the same authenticated MCP client. `autonomous` exposes all discovered MCP tools through native model tool calls. `structured` asks the model for a validated intent, applies deterministic constraint transitions, then selects and executes MCP operations. `adaptive` extracts the same intent but makes bounded planner decisions using live observations, including independent search, menu comparison, cart inspection, add and clarification. The agent never imports commerce functions.

`ConstraintLedger` separates authenticated profile facts from conversation facts. Each fact carries source, scope and strength. Diet and profile allergens remain hard; request allergens merge with profile allergens. Temporary spending limits live in the conversation overlay. Omitted updates leave prior constraints intact. Model proposals pass schema normalization and a deterministic transition before execution. Existing cart state and revisions are re-read before a mutation.

The agent keeps preview and high-value confirmation IDs in executor memory and strips them from tool results returned to the planner. Placement is blocked unless a later call to the session API carries a simulated consent event bound to a pending preview. A second event is required above Rs 2,000. The local Next.js interface binds authenticated button and conversational decisions to this server-side boundary; test events remain labeled as simulated consent. External protocol completion alone cannot prove human presence.

## Corrected local agent checkpoint

The later experiment adds a `selective` route that reuses structured execution for direct operations and ordinary choices, uses the existing bounded basket selector for requested multi-item baskets, and invokes adaptive recovery only after search exhaustion or a read transport failure. On 12 development cases, structured and selective both completed 12/12; selective made no adaptive recovery call and had no measured quality gain. Structured is therefore the current default recommendation. Autonomous remains a capable reference, and adaptive remains experimental.

`scripts/run_local_regressions.ps1` creates and removes a disposable PostgreSQL container on local port 55432, starts API port 3001, seeds the official catalogue and runs the commerce, oracle and MCP suites. It never targets the public deployment. `scripts/agent_eval.py` uses local port 3014 by default, with `--base` for another local service. Local model results and checkout evidence are recorded in `docs/agent-experiments.md`.

`Session.prepare_preview` exposes the reviewed snapshot but holds the confirmation secret in executor memory. `Session.confirm_preview(revision, total)` is a separate simulated user action that checks the current cart. `Session.confirm_high_value(revision, total)` requires another separate action above Rs 2,000. Every placement still passes the backend's atomic MCP confirmation checks. This seam is not a human consent interface and must be bound to authenticated browser events before Genie checkout ships.

Read-only exploration uses actual MCP search and menu tools. `explore_baskets` enumerates bounded combinations sharing one restaurant, applies quantity-adjusted budget and ETA constraints, and returns a Pareto front over requested dimensions. It reports `SEARCH_EXHAUSTED` separately from `NO_FEASIBLE_BASKET`. A separate exhaustive test oracle checks basket feasibility and IDs. The deterministic rank baseline prefers exact dish matches, then uses stated dimensions and rating for tie-breaking. Adaptive routing remains experimental; measured results and failures are in `docs/agent-experiments.md`.

Structured execution events record model requests, reported token usage, tool outcomes, branch decisions, parse failures and simulated consent. They omit credentials, confirmation IDs, addresses and chain-of-thought. These JSON traces are not OpenTelemetry spans. A later evaluation harness can adapt them to Promptfoo or span records without changing commerce authorization.

## Local Genie application layer

`src/genie.py` adds authenticated FastAPI routes without changing commerce ownership. Migration `003_genie.sql` stores conversations, short messages, structured constraint facts, turn status, event records, last order receipt and distinct ordinary/high-value consent events. A conversation row has a revision and one leased active turn. Request IDs deduplicate retries. No database transaction remains open during model inference. A background worker continues after a browser stream disconnect, while SSE reads durable event rows using sequence IDs. An interrupted process leaves a leased turn that becomes `interrupted` when a later request reclaims it.

The application passes the actual caller bearer to the official MCP HTTP client. This is the only route used for discovery, cart edits, preview, placement and tracking. The authenticated profile is re-read each turn, and persistent temporary constraints are reloaded into a fresh ledger. Tool events reflect actual MCP calls. The final response text is deterministic from observed outcomes; structured cart, recommendations, review and receipt accompany it. The service sends no provider token or confirmation secret to model context or browser events.

Preview secrets remain in process memory for at most ten minutes. PostgreSQL stores a public review ID and reviewed snapshot, never the raw confirmation token. A process restart marks the public review as requiring a fresh preview; the old review cannot place an order. A distinct authenticated POST or strict subsequent user message is required for ordinary consent, and a further decision is required above Rs 2,000. Consent records capture user, conversation, review, level, cart revision and exact total. Backend confirmation and cart/profile revalidation still decide placement. The last order receipt makes a lost approval response safely retryable without another order. The local Next.js consumer interface calls this service through a same-origin, HttpOnly-cookie proxy. It has not been deployed to the public AWS release.

`docs/genie-api.md` defines the local frontend contract. The inference key remains local. NVIDIA's current public documentation describes developer hosted endpoints as prototyping access and does not establish this account's remaining quota or a production entitlement. The AWS deployment remains the prior commerce/MCP release.

## Local Next.js consumer application

`web/` is a Next.js App Router, React and TypeScript client with a warm ivory/forest-green identity. Its server-side catch-all route stores the application bearer in a `HttpOnly`, `SameSite=Strict` cookie and proxies authenticated Genie requests. The browser never receives the bearer, checkout confirmation ID, inference key or a user-selected identity. Mutation requests must present the same Origin as the app host (or the configured `WEB_ORIGIN`).

Conversation streaming consumes durable SSE events and checks the turn record after disconnection. A reload during an active turn resumes observation of that existing turn; it does not submit a second message. The cart is fetched from `view_cart`. Quantity controls invoke `add_to_cart` through the authenticated MCP service with an expected revision. Order reads and cancellation use `track_order` and `cancel_order`. Preview, consent and placement stay in the existing application authorization endpoints and MCP transaction path. Stale review actions trigger a fresh review; a changed cart cannot retain prior consent.

The user-facing flow is locally verified in Chromium against disposable PostgreSQL and live NVIDIA inference. A separate run uses an unavailable model ID to verify the visible provider error and unchanged cart. Receipt recovery was tested by terminating the app after MCP placement and before the conversation receipt write, restarting it, and reconciling the same order through its durable operation reference. Screenshots are written under ignored `results/genie-browser/`. The public AWS backend and database remain unchanged and do not serve this web interface.

## Phase 8B consumer capabilities

Migration `004_consumer_features.sql` adds a user-scoped preference-memory setting. `src/preferences.py` computes a bounded summary from non-cancelled order history on demand; reset stores a cutoff and disables memory, then re-enable only sees later orders. Summaries contain no safety rules. Mixed-language input uses a deterministic normalizer as an extraction aid while retaining original text, after which the same ledger and MCP checks apply. `src/context.py` adds city-local time and optional Open-Meteo data as soft context. The authenticated order SSE endpoint observes `track_order` history through MCP, uses bounded connections, and never estimates progress in the browser.

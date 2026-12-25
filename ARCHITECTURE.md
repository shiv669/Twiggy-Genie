# Architecture
## Deployed system

The public Lightsail service routes the Next.js server and FastAPI API through one HTTPS entry point. Next.js uses a server-side same-origin proxy for authenticated browser requests. FastAPI authenticates requests, runs deterministic commerce-domain operations against private PostgreSQL, and serves the official Streamable HTTP MCP SDK. Genie calls the same authenticated MCP tools; only intent extraction and bounded planning use the configured server-side Vercel AI Gateway route. PostgreSQL reservations bound model use across users. The current API is v36; the web image is reused from v26.

```mermaid
flowchart LR
    U[Reviewer or user browser] -->|HTTPS, session cookie| EDGE[Lightsail public HTTPS entry]
    MCPCLIENT[External MCP client] -->|Streamable HTTP, bearer per request| EDGE
    EDGE --> WEB[Next.js consumer server and same-origin proxy]
    WEB -->|private service URL, authenticated API request| API[FastAPI application]
    EDGE --> API
    API --> AUTH[Session or bearer authentication]
    AUTH --> DOMAIN[Commerce domain and deterministic eligibility]
    API --> GENIE[Genie conversation and SSE service]
    GENIE --> MCPCLIENTLOCAL[Official Python MCP client]
    MCPCLIENTLOCAL --> MCP[MCP SDK, bearer-authenticated tools]
    MCP --> DOMAIN
    DOMAIN --> DB[(Private PostgreSQL, TLS verify-full)]
    GENIE --> BUDGET[Atomic inference budget reservation]
    BUDGET --> DB
    GENIE --> ADAPTER[Python inference adapter]
    ADAPTER -->|server credential, explicit provider route| GATEWAY[Vercel AI Gateway]
    GATEWAY --> MODEL[Nemotron via configured Baseten route]
    API -->|health and readiness| EDGE
```

## Database entities from migrations 001-009

The diagram summarizes tables and foreign-key ownership created or altered by all nine checked-in migrations. Revisions and confirmation records bind reviewed state to authenticated owners; migration 008 and 009 extend the daily budget row with neuron and Gateway-cost counters.

```mermaid
erDiagram
    users ||--|| user_profiles : owns
    users ||--o{ auth_sessions : authenticates
    users ||--o{ carts : owns
    carts ||--o{ cart_items : contains
    restaurants ||--o{ dishes : offers
    dishes ||--o{ cart_items : selected
    carts ||--o{ order_previews : reviewed
    users ||--o{ order_previews : requests
    order_previews ||--o| high_value_confirmations : requires
    users ||--o{ high_value_confirmations : acknowledges
    users ||--o{ orders : owns
    carts ||--o| orders : places
    order_previews ||--o| orders : authorizes
    orders ||--o{ order_items : snapshots
    dishes ||--o{ order_items : referenced_by
    orders ||--o{ order_status_history : records
    users ||--o{ genie_conversations : owns
    genie_conversations ||--o{ genie_turns : contains
    genie_conversations ||--o{ genie_messages : stores
    genie_turns ||--o{ genie_messages : associates
    genie_turns ||--o{ genie_events : emits
    genie_conversations ||--o{ genie_events : records
    genie_conversations ||--o{ genie_consents : binds
    users ||--o{ genie_consents : authorizes
    users ||--o| genie_preference_settings : configures
    users ||--o{ order_groups : owns
    order_groups ||--o{ order_group_members : includes
    users ||--o{ order_group_members : joins
    order_groups ||--o{ order_group_invites : invites
    users ||--o{ order_group_invites : creates
    order_groups ||--o{ order_group_items : collects
    order_group_members ||--o{ order_group_items : contributes
    dishes ||--o{ order_group_items : selects
    order_groups ||--o{ group_order_previews : reviews
    users ||--o{ group_order_previews : owns_review
    group_order_previews ||--o| group_high_value_confirmations : requires
    users ||--o{ group_high_value_confirmations : acknowledges
    order_groups ||--o{ orders : group_places
    group_order_previews ||--o| orders : group_authorizes
    genie_inference_daily_budget {
        date usage_day PK
        int request_count
        bigint estimated_tokens
        bigint estimated_neurons
        bigint estimated_gateway_microdollars
        json provider_counts
        timestamptz updated_at
    }
```

`users` is the ownership root. `order_group_members` is keyed by `(group_id,user_id)` and `order_group_items` references that membership, so a group contribution is tied to a member. `orders` has a checked personal-or-group source: personal rows reference a cart and preview, group rows reference a group and group preview. The budget table is global per UTC day, not user-owned; per-user and per-turn limits are enforced by application logic. `restaurants` and `dishes` are shared catalogue records, not user-owned.

`src/db.py` opens Psycopg connections. `src/api.py` retains Phase 1 catalogue search. `src/domain.py` holds deterministic eligibility rules. `src/commerce.py` owns authentication, carts, previews, placement and lifecycle operations. `src/server.py` validates HTTP inputs and mounts the official SDK Streamable HTTP app. `src/mcp_server.py` only adapts validated tool arguments to the same domain operations. The official source stays in `twiggy_genie_v1`; `scripts/audit.py`, `scripts/seed.py`, and `scripts/oracle.py` preserve its audit and differential tests.

## Ownership and transactions

The bearer token selects a user through a stored token hash. Browser or model supplied user IDs are ignored. Every cart and order belongs to one user. Cart edits, profile updates, previews, high value confirmations, placement, tracking transitions and cancellation each use one Psycopg connection and PostgreSQL transaction. They lock the user row first, serializing competing actions for that user. Placement also locks the preview row. The consumed flag and unique order constraints prevent duplicate placement. A failed operation rolls back all writes.

Cart mutations fetch current catalogue facts and check city, `is_open`, diet, Jain status, allergens, quantity and total budget before writing. Rejected replacements preserve the original cart. Successful edits increment its revision. One cart contains one restaurant.

## Confirmation

The selected design stores a complete authoritative JSON snapshot and canonical SHA256 fingerprint. The random confirmation token is returned once; only its hash is stored. It binds user, cart, revisions, restaurant, dish IDs, quantities, prices, total, restrictions, address and expiry. Placement recalculates from PostgreSQL and compares the fingerprint under locks. Immutable order items and a snapshot preserve history. A fingerprint without supporting data would be harder to audit; a signed self contained token would still need database state for single use and concurrency and adds key management.

Above Rs 2,000, a separate endpoint records exact total acknowledgment and issues a second random token. Placement requires both and atomically consumes them. The browser obtains this acknowledgment through a separate user action. The protocol cannot prove human presence behind an external client.

## Delivery simulation and limits

The evaluation reference point is the arithmetic mean of restaurant coordinates for its city. ETA is `prep_minutes + ceil(haversine_km × 3) + 5`. Order statuses derive from persisted placement time when tracked, then enter status history. Cancellation is allowed through `ACCEPTED` only.

Input bodies are capped at 16 KiB. Account and evaluation endpoints have per-process rate limits; a shared limiter would be needed across replicas. Connections are opened per operation. Source allergen labels are the available authority. The Next.js Genie interface and FastAPI backend are packaged behind the public Lightsail HTTPS endpoint. Public Gateway inference uses a server-only Vercel credential and the configured Nemotron route. Atomic admission enforces global request, estimated-token and estimated-spend budgets before any provider call; MCP commerce remains available when inference admission fails.

## MCP trust boundary

The FastAPI mount authenticates every `/mcp` HTTP request before SDK routing. Each tool reads the bearer from its own MCP request context and authenticates again. The SDK's legacy session key cannot substitute for a bearer or select a user. Modern requests have no transport session. Search and menu use authenticated profile restrictions and existing deterministic eligibility; order mutations call the existing transactional commerce functions. Tool outputs never include restaurant descriptions. Status tracking may persist elapsed lifecycle transitions, so it is marked as a mutation in MCP annotations.

The pinned SDK generates argument models that otherwise ignore unknown fields. The MCP adapter sets those generated models to `extra=forbid` and regenerates their schemas. This is a version-specific SDK integration point and must be rechecked on SDK upgrades.

The tool contract separates discovery, candidate selection, authoritative cart, reviewed checkout, high value acknowledgment, and final receipt. The preview fingerprint and PostgreSQL locks remain the authorization boundary. This follows the useful separation of discovery, checkout and authorization in UCP and AP2 without implementing either protocol or payments. A recommendation is never an order authorization. A client supplied approval protocol cannot attest that a human was present.

JSON trace records contain request ID, tool, outcome code, duration, cart revision and an estimated mutation count. They do not contain bearer tokens, confirmation IDs or delivery addresses. The installed OpenTelemetry API has no SDK/exporter, so no distributed spans are claimed. `view_cart` has an optional MCP Apps resource and retains its normal typed result for clients without UI support. The official ext-apps example `basic-host` rendered the cart and successfully changed quantity through the authenticated MCP tool; a production assistant host is not verified. Group carts persist in PostgreSQL with hashed invitations, member-owned selections and an independent revision. The public browser flow verified invitations, member-owned items and owner-reviewed checkout for two users; public high-value group checkout and group concurrency have not been separately exercised. Multi round trip requests are unnecessary for the mandatory tools.

## Deployment boundary

The Linux API image contains application source, dependencies and the public Sydney RDS CA bundle. It runs as a nonroot user with one Uvicorn worker. `TWIGGY_ENV=production` requires an explicit database URL and forces PostgreSQL `sslmode=verify-full`; a missing database produces bounded 503 responses on health and readiness. Release evidence records checksum-locked migrations 001–009, restricted `twiggy_app` runtime authentication, successful app-password replacement and rejection of the previous app password. Version 26 is a clean promotion reusing the active API and web images and removing migration and rotation credentials from the API runtime. The retired master password was not directly tested; a later Lightsail rotation succeeded, and deletion of historical deployment-record values is not claimed.

The Lightsail HTTPS endpoint routes the Next.js server and FastAPI service through one container service; the Next.js proxy uses private service DNS to reach FastAPI. The private Sydney Lightsail PostgreSQL 16 database stores durable application state. The active release is Lightsail version 36, API source `2f26986c450a...`, with the v26 web image reused. The v35 full evaluation is separate; v36 targeted Case 6 and Dec 25 public checkout acceptance are recorded in `docs/official-evaluation.md`. Inference uses Vercel AI Gateway with `nvidia/nemotron-3.5-super-vl`, an explicit Baseten filter, reasoning disabled and no automatic fallback. The temporary Dec 24 evaluation window expired at 2026-12-25T00:00:00Z. Post-expiry code evaluation and a real public journey verified ordinary global atomic limits: 500 requests, 300,000 estimated token units, 8,000 neuron units and 100,000 Gateway microdollars per UTC day. Estimates are admission controls, not provider billing reconciliation. The latest credit lookup returned $4.94941281. Legacy MCP transport sessions remain process local, so operation stays at one worker and one replica. Authorized Lightsail control-plane operators can inspect configured environment variables. There is no OAuth server, payment processing or real restaurant dispatch.

## Local agent execution experiment

`twiggy/agent.py` contains three experimental controllers over the same authenticated MCP client. `autonomous` exposes all discovered MCP tools through native model tool calls. `structured` asks the model for a validated intent, applies deterministic constraint transitions, then selects and executes MCP operations. `adaptive` extracts the same intent but makes bounded planner decisions using live observations, including independent search, menu comparison, cart inspection, add and clarification. The agent never imports commerce functions.

`ConstraintLedger` separates authenticated profile facts from conversation facts. Each fact carries source, scope and strength. Diet and profile allergens remain hard; request allergens merge with profile allergens. Temporary spending limits live in the conversation overlay. Omitted updates leave prior constraints intact. Model proposals pass schema normalization and a deterministic transition before execution. Existing cart state and revisions are re-read before a mutation.

The agent keeps preview and high-value confirmation IDs in executor memory and strips them from tool results returned to the planner. Placement is blocked unless a later call to the session API carries a simulated consent event bound to a pending preview. A second event is required above Rs 2,000. The Next.js interface binds authenticated button and conversational decisions to this server-side boundary; test events remain labeled as simulated consent. External protocol completion alone cannot prove human presence.

## Corrected local agent checkpoint

The later experiment adds a `selective` route that reuses structured execution for direct operations and ordinary choices, uses the existing bounded basket selector for requested multi-item baskets, and invokes adaptive recovery only after search exhaustion or a read transport failure. On 12 development cases, structured and selective both completed 12/12; selective made no adaptive recovery call and had no measured quality gain. Structured is therefore the current default recommendation. Autonomous remains a capable reference, and adaptive remains experimental.

`scripts/run_local_regressions.ps1` creates and removes a disposable PostgreSQL container on local port 55432, starts API port 3001, seeds the official catalogue and runs the commerce, oracle and MCP suites. It never targets the public deployment. `scripts/agent_eval.py` uses local port 3014 by default, with `--base` for another local service. Local model results and checkout evidence are recorded in `docs/agent-experiments.md`.

`Session.prepare_preview` exposes the reviewed snapshot but holds the confirmation secret in executor memory. `Session.confirm_preview(revision, total)` is a separate simulated user action that checks the current cart. `Session.confirm_high_value(revision, total)` requires another separate action above Rs 2,000. The deployed browser binds these decisions to authenticated user events, while every placement still passes atomic backend checks through MCP.

Read-only exploration uses actual MCP search and menu tools. `explore_baskets` enumerates bounded combinations sharing one restaurant, applies quantity-adjusted budget and ETA constraints, and returns a Pareto front over requested dimensions. It reports `SEARCH_EXHAUSTED` separately from `NO_FEASIBLE_BASKET`. A separate exhaustive test oracle checks basket feasibility and IDs. The deterministic rank baseline prefers exact dish matches, then uses stated dimensions and rating for tie-breaking. Adaptive routing remains experimental; measured results and failures are in `docs/agent-experiments.md`.

Structured execution events record model requests, reported token usage, tool outcomes, branch decisions, parse failures and simulated consent. They omit credentials, confirmation IDs, addresses and chain-of-thought. These JSON traces are not OpenTelemetry spans. A later evaluation harness can adapt them to Promptfoo or span records without changing commerce authorization.

## Local Genie application layer

`src/genie.py` adds authenticated FastAPI routes without changing commerce ownership. Migration `003_genie.sql` stores conversations, short messages, structured constraint facts, turn status, event records, last order receipt and distinct ordinary/high-value consent events. A conversation row has a revision and one leased active turn. Request IDs deduplicate retries. No database transaction remains open during model inference. A background worker continues after a browser stream disconnect, while SSE reads durable event rows using sequence IDs. An interrupted process leaves a leased turn that becomes `interrupted` when a later request reclaims it.

The application passes the actual caller bearer to the official MCP HTTP client. This is the only route used for discovery, cart edits, preview, placement and tracking. The authenticated profile is re-read each turn, and persistent temporary constraints are reloaded into a fresh ledger. Tool events reflect actual MCP calls. The final response text is deterministic from observed outcomes; structured cart, recommendations, review and receipt accompany it. The service sends no provider token or confirmation secret to model context or browser events.

Preview secrets remain in process memory for at most ten minutes. PostgreSQL stores a public review ID and reviewed snapshot, never the raw confirmation token. A process restart marks the public review as requiring a fresh preview; the old review cannot place an order. A distinct authenticated POST or strict subsequent user message is required for ordinary consent, and a further decision is required above Rs 2,000. Consent records capture user, conversation, review, level, cart revision and exact total. Backend confirmation and cart/profile revalidation still decide placement. The last order receipt makes a lost approval response safely retryable without another order. The public Next.js consumer interface calls this service through a same-origin, HttpOnly-cookie proxy.

`docs/genie-api.md` defines the frontend contract. The Gateway key remains server side in the API runtime. The v35 public Gateway evaluation completed all 40 intents; 39 published criteria and 40 independent decisions passed. V36 contains only a safe-result text formatting correction, checked with a public case 6 run. Evaluation results, the Case 5 contradiction, and the distinction among provider-reported tokens, conservative token reservations, and account credit balance are in `docs/official-evaluation.md`.

Inference routes share `twiggy/inference.py`, which isolates provider request conversion and only tries explicitly configured fallbacks after bounded transient failures. `src/inference_budget.py` reserves an atomic UTC-day request and approximate token allowance in PostgreSQL before each outbound POST, including retries. Defaults are 500 requests and 300,000 estimated tokens across all users and providers. Reservations are conservative and not refunded after failure. The existing per-user turn-rate limit and per-turn model-call cap also apply. Direct MCP calls are independent of inference capacity. A credential or successful model listing does not establish production eligibility.

## Next.js consumer application

`web/` is a Next.js App Router, React and TypeScript client with a warm ivory/forest-green identity. Its server-side catch-all route stores the application bearer in a `HttpOnly`, `SameSite=Strict` cookie and proxies authenticated Genie requests. The browser never receives the bearer, checkout confirmation ID, inference key or a user-selected identity. Mutation requests must present the same Origin as the app host (or the configured `WEB_ORIGIN`).

Conversation streaming consumes durable SSE events and checks the turn record after disconnection. A reload during an active turn resumes observation of that existing turn; it does not submit a second message. The cart is fetched from `view_cart`. Quantity controls invoke `add_to_cart` through the authenticated MCP service with an expected revision. Order reads and cancellation use `track_order` and `cancel_order`. Preview, consent and placement stay in the existing application authorization endpoints and MCP transaction path. Stale review actions trigger a fresh review; a changed cart cannot retain prior consent.

The user-facing flow has local Chromium acceptance against disposable PostgreSQL and live inference, plus a Dec 25 public browser acceptance on v36. Local fault tests cover an unavailable model and receipt reconciliation after process restart. Public acceptance evidence is in `evals/phase10g-day5-public-journey.json`; local screenshots are written under ignored `results/genie-browser/`. The deployed Lightsail service serves this consumer interface and FastAPI API through the same public HTTPS entry point.

## Phase 8B consumer capabilities

Migration `004_consumer_features.sql` adds a user-scoped preference-memory setting. `src/preferences.py` computes a bounded summary from non-cancelled order history on demand; reset stores a cutoff and disables memory, then re-enable only sees later orders. Summaries contain no safety rules. Mixed-language input uses a deterministic normalizer as an extraction aid while retaining original text, after which the same ledger and MCP checks apply. `src/context.py` adds city-local time and optional Open-Meteo data as soft context. The authenticated order SSE endpoint observes `track_order` history through MCP, uses bounded connections, and never estimates progress in the browser.\n\n
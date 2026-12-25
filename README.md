# Twiggy Genie

Twiggy Genie supports food discovery and simulated ordering through natural language and authenticated remote MCP. Its commerce backend owns user identity, restrictions, catalogue eligibility, cart state and checkout authorization. Payment and restaurant dispatch are not connected.

## Reviewer quickstart

- **Open the consumer app:** [Twiggy Genie](https://twiggy-genie-api.ahrd9t8xc4ys6.ap-southeast-2.cs.amazonlightsail.com/). Choose sign up to create an isolated synthetic account, then sign in with the email and password you created. No shared or privileged demo account is published.
- **Profile example:** city `Bengaluru`, diet `veg`, allergen `peanut`, default budget `₹500`. These are synthetic test values; use a fictional address.
- **Verified journey to try:** ask for one vegetarian masala dosa in Bengaluru, without peanuts, under ₹350. Review the returned cart and preview; order placement requires an explicit confirmation. Orders are simulated.
- **Remote MCP:** endpoint `https://twiggy-genie-api.ahrd9t8xc4ys6.ap-southeast-2.cs.amazonlightsail.com/mcp`, Streamable HTTP. Obtain an isolated bearer with the request below and send `Authorization: Bearer <token>` on every MCP request. Do not save or share the returned token.

```http
POST https://twiggy-genie-api.ahrd9t8xc4ys6.ap-southeast-2.cs.amazonlightsail.com/api/eval/token
Content-Type: application/json

{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}
```

The response contract is `{"token":"..."}`. In MCP Inspector or another Streamable HTTP client, set the endpoint and bearer header, initialize, call tools/list, then try search_restaurants. Required MCP tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.

## Local setup

Use Python 3.12, PostgreSQL, and Node.js compatible with the Next.js version in `web/package-lock.json`. Create and configure a local database, then copy `.env.example` to `.env` and set its local PostgreSQL connection values. Do not put production credentials in local files. In PowerShell:

```powershell
py -3.12 -m venv .ven
.\.ven\Scripts\python.exe -m pip install -r requirements-dev.txt
Copy-Item .env.example .env
.\.ven\Scripts\python.exe scripts\audit.py
.\.ven\Scripts\python.exe scripts\migrate.py
.\.ven\Scripts\python.exe scripts\seed.py
```

`scripts/migrate.py` applies every numbered migration in `migrations/` (001 through 009) under an advisory lock and verifies stored SHA-256 checksums. `scripts/seed.py` loads the checked-in catalogue into the migrated database. Start the backend in one terminal:

```powershell
.\.ven\Scripts\python.exe -m uvicorn server:app --app-dir src --host 127.0.0.1 --port 3001 --no-access-log
```

In a second terminal, install frontend dependencies and start Next.js:

```powershell
Set-Location web
Copy-Item .env.example .env.local
npm ci
npm run dev
```

Open `http://localhost:3000`. The web proxy reads `GENIE_BACKEND_URL` from `web/.env.local`; the checked-in example points to `http://127.0.0.1:3001`. The local API uses the configured server-side provider, if one is supplied. See [`.env.example`](.env.example), [`web/.env.example`](web/.env.example), [the AWS runbook](aws/README.md), and [the architecture](ARCHITECTURE.md).

## Current public evidence

Lightsail v36 is the active API release, with the existing v26 web image. The historical complete public v35 evaluation recorded 40/40 attempts, 39/40 published outcomes, and 40/40 project-authored independent adjudications. Its only published mismatch is Case 5, whose source catalogue constraints do not admit ten Pune paneer biryanis within the stated ₹400 budget; the original expected outcome is unchanged. V36 has targeted public Case 6 evidence and a Dec 25 public browser acceptance journey; these are not a full v36 evaluation. Itemized inference cost is unknown; the v35 rate-based estimate was approximately $0.0110. See [`docs/official-evaluation.md`](docs/official-evaluation.md) and the [Dec 25 journey record](evals/phase10g-day5-public-journey.json).

Feature status and scope are below. Allergy filtering uses supplied catalogue labels and cannot establish cross-contamination safety. Orders and tracking simulate a lifecycle; there is no payment processing or restaurant dispatch. Physical microphone/audio playback is not verified, and production assistant-host compatibility for the MCP App is unverified.
## HTTP contracts

All mutating routes accept JSON and reject unknown fields. Bearer tokens go in `Authorization`, never URLs. Monetary amounts are integer rupees. Registration uses Argon2id password hashes. Sessions use random opaque tokens, stored only as SHA256 hashes, expiring after 24 hours and revocable by logout.

| Method | Route | Body |
| --- | --- | --- |
| POST | `/api/auth/register` | `email`, `password`, `name`, `city`, `address`, optional `lat`/`lng`, `diet`, `allergens`, `default_budget` |
| POST | `/api/auth/login` | `email`, `password` |
| POST | `/api/auth/logout` | none |
| GET, PATCH | `/api/profile` | PATCH accepts profile fields |
| POST | `/api/eval/token` | `diet`, `allergens`, `city`, `budget`; returns exactly `{ "token": "..." }` |
| GET | `/api/cart` | none |
| POST | `/api/cart/items` | `dish_id`, `quantity`, optional `budget` |
| PATCH, DELETE | `/api/cart/items/{dish_id}` | PATCH: `quantity`, optional `budget` |
| POST | `/api/cart/replace` | `old_dish_id`, `new_dish_id`, `quantity`, optional `budget` |
| DELETE | `/api/cart` | none |
| PUT | `/api/cart/budget` | `budget` |
| POST | `/api/orders/preview` | none |
| POST | `/api/orders/high-value-confirmation` | `confirmation_id`, `acknowledged_total_rupees` |
| POST | `/api/orders/place` | `confirmation_id`, optional `high_value_confirmation_id` |
| GET | `/api/orders/{order_id}` | none |
| POST | `/api/orders/{order_id}/cancel` | none |

`GET /health`, `GET /ready`, `GET /api/catalogue/search`, and `GET /api/restaurants/{id}/menu` retain Phase 1 behavior. Search filters include city, diet, comma separated allergens, budget, quantity, spice, ratings, cuisine, preparation time and ETA. Search and menu omit restaurant descriptions.

One cart contains dishes from one restaurant. Mixing restaurants returns `MULTIPLE_RESTAURANTS` without changing the cart. A mutation's `budget` sets an explicit cart spending limit; otherwise the profile default applies. It does not change the profile. Quantity is 1–20 per dish.

Each `/api/eval/token` call creates a separate user, profile and cart. With city but no coordinates, delivery location is the mean coordinates of restaurants in that city. This is a simulation point, not a real address or live traffic. ETA is preparation minutes plus `ceil(haversine_km × 3)` travel minutes plus five handling minutes. An address label without coordinates also uses this simulation point and is marked simulated.

Preview returns a random confirmation ID, ten minute expiry and authoritative snapshot. Placement rechecks every item, price, profile and cart revision. Above Rs 2,000, call the separate high value endpoint with the exact preview total, then pass both tokens to placement. A valid token proves the protocol completed; it cannot prove a human was present behind an external client. Reusing a confirmation returns `CONFIRMATION_CONSUMED` and its order ID without creating another order.

Statuses progress from `PLACED` to `ACCEPTED` at two minutes, `PREPARING` at five, `OUT_FOR_DELIVERY` at `max(10, ETA-10)`, and `DELIVERED` at `max(11, ETA)` minutes. Tracking persists due transitions and history in PostgreSQL, so restarts do not reset progress. Cancellation is allowed only while placed or accepted. The clock is injectable for tests.

## MCP execution

`/mcp` serves Streamable HTTP through the official Python MCP SDK 2.4.0. Both the modern `2026-07-28` stateless protocol and the legacy `2025-11-25` handshake share the same eight tools. Send `Authorization: Bearer <token>` on every request. A token from `POST /api/eval/token` works directly. The bearer is validated before the SDK transport and again inside each tool. A legacy session ID does not grant access. This is opaque bearer authentication, not OAuth interoperability.

| Tool | Arguments | Effect |
| --- | --- | --- |
| `search_restaurants` | Optional restaurant ID, quantity, budget, spice/rating/cuisine/preparation/ETA/allergen filters, limit, offset | Read eligible paged candidates; `total_count` and `has_more` report truncation. |
| `get_menu` | Restaurant ID, optional quantity, budget, spice, allergen filters, limit, offset | Read one eligible menu. |
| `add_to_cart` | Dish ID, quantity, optional `action`, old dish ID, budget, expected revision | Add, set, remove, atomically replace, clear, or set cart budget. |
| `view_cart` | None | Read authoritative cart and revision. |
| `preview_order` | None | Create a short-lived reviewed snapshot and confirmation ID. |
| `place_order` | Confirmation ID, optional high value ID, optional `action` and acknowledged total | Place an authorized simulated order, or record the extra high value acknowledgment. |
| `track_order` | Order ID | Read owner-only order and persist due lifecycle transitions. |
| `cancel_order` | Order ID | Cancel an owner-only order within the allowed window. |

All tool results have `ok`, `code`, `data`, `next_action`, and `request_id`. Domain failures are structured results; malformed protocol requests stay protocol errors. Exploration does not touch carts. IDs remain distinct even when dish names match. Paging never equates an exhausted page with no feasible dish.

For totals above Rs 2,000, call `preview_order`, show the exact total, then call `place_order` with `action=acknowledge_high_value`, the original confirmation ID, and `acknowledged_total_rupees`. After the server returns `high_value_confirmation_id`, call `place_order` again with both IDs. The server checks ownership, exact amount, revision, profile, expiry and current catalogue state. The consumer interface obtains this acknowledgment through a separate user action. An external assistant completing the protocol alone cannot prove a human approved it.

Set `MCP_ALLOWED_HOSTS` to exact public Host header values and optionally `MCP_ALLOWED_ORIGINS` for trusted browser clients. Keep PostgreSQL credentials in environment variables. Run one server worker if legacy session support is required; the SDK stores legacy transport sessions per process. The modern protocol is sessionless. Use HTTPS at the public edge. Migrations and seeding are separate operator steps.

Catalogue allergen labels are used as supplied; an unknown label fails closed, but an unlisted ingredient cannot be inferred from the dataset. `view_cart` declares an interactive MCP App resource, tested in the official ext-apps `basic-host`; production assistant hosts have not been tested. Ordinary clients retain structured tool responses. The public group-cart browser flow verified invitation, member-owned items and owner-reviewed checkout for two authenticated users; public high-value group checkout and group concurrency have not been separately exercised. JSON execution traces omit tokens and addresses.

## Public Sydney deployment

The live simulated service is `https://twiggy-genie-api.ahrd9t8xc4ys6.ap-southeast-2.cs.amazonlightsail.com`. MCP clients connect to `https://twiggy-genie-api.ahrd9t8xc4ys6.ap-southeast-2.cs.amazonlightsail.com/mcp` using Streamable HTTP. Obtain a personal evaluation bearer first:

```powershell
$base = 'https://twiggy-genie-api.ahrd9t8xc4ys6.ap-southeast-2.cs.amazonlightsail.com'
$body = '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
$token = (Invoke-RestMethod -Method Post -Uri "$base/api/eval/token" -ContentType 'application/json' -Body $body).token
```

Configure your MCP client with the exact `/mcp` URL and `Authorization: Bearer <your token>`. Each token request creates a new isolated simulated user. Never put the bearer in a URL or a shared repository file. The deterministic city reference point is simulated and no real restaurant is contacted.

The approved AWS resources are a Small Lightsail container and a private PostgreSQL 16 Micro database in `ap-southeast-2`, about $30/month before taxes and extras. The account's Workers AI/Gateway free-credit status is account-specific; no automatic fallback or top-up is configured. [Deployment and rollback commands](aws/README.md) use exact Twiggy names. Public SDK acceptance passed 79 checks with modern `2026-07-28` and legacy `2025-11-25` clients; eight concurrent placement attempts produced one order. Cross-user cart, confirmation, tracking and cancellation checks were rejected. The official example-host MCP App test is documented separately; no production assistant host is claimed. Over the hour containing the public acceptance runs, Lightsail returned two five-minute metric samples: maximum sampled CPU average 7.26%, highest CPU peak 36.31%, maximum sampled memory average 12.37%, and highest memory peak 12.99%. This is a small acceptance window, not a load test.

## Inference capability checkpoint

The release uses the existing structured agent and deterministic commerce checks. Its active model is `nvidia/nemotron-3.5-super-vl` through Vercel AI Gateway, pinned to the Baseten route. Gateway reasoning is disabled because the first integrated probe exhausted the structured response budget on reasoning tokens. Earlier local NVIDIA capability experiments are historical and do not measure this Gateway deployment. See [agent experiment evidence](docs/agent-experiments.md) and the current release evaluation artifact below.

To reproduce the local backend regression stack on Windows, run `& .\scripts\run_local_regressions.ps1` in PowerShell with Docker Desktop running. It uses disposable PostgreSQL on port 55432 and API port 3001, then removes both. For model experiments, start a separate local API and PostgreSQL service and run `.\.ven\Scripts\python.exe scripts/agent_eval.py --base http://127.0.0.1:3014 --stage broad --strategies structured selective --max-model-requests 40`. The script uses fresh synthetic users and the real MCP HTTP endpoint; the model key stays server side. `scripts/summarize_agent_results.py` summarizes saved result files without new inference. The local consent seam can be checked with `.\.ven\Scripts\python.exe scripts/agent_checkout_acceptance.py` while that API is running.

## Local Genie application

## AI Usage

Codex assisted Twiggy Genie development, investigation, testing and documentation. Sanitized visible conversation records are in [logs.txt](logs.txt); `scripts/export_ai_usage.py` rebuilds the archive from completed project sessions and excludes reasoning, tool payloads, unrelated projects and unfinished turns. The Dec 25 refresh contains 39 sessions and 526 visible records through 14:39 IST; the active final turn is excluded. After it completes, refresh with `python scripts/export_ai_usage.py --scan-git-history`. Genie runtime inference uses Vercel AI Gateway with an explicit Baseten route and no paid or unapproved fallback.

Each inference attempt atomically reserves global request, estimated-token and Gateway-spend capacity shared across users and retries. The ordinary spend ceiling is $0.10 per UTC day. The current estimate uses serialized request size and bounded output; it is not provider-reported token usage. Uncertain consumption is not refunded, and these application limits are not a provider billing guarantee. The authenticated credits endpoint returned $4.94941281 after today's public acceptance; this point-in-time balance can change with account usage. Direct MCP operations remain available when inference is capped or unavailable. Model context excludes browser credentials, confirmation secrets and full delivery addresses. Vercel and Baseten data terms apply; see [Gateway pricing](https://vercel.com/docs/ai-gateway/pricing) and [Baseten's terms](https://www.baseten.co/legal/terms-of-service/).

`web/` contains the Next.js App Router consumer application served from the public Lightsail endpoint. A fresh v35 browser run verified signup, real Gateway ordering, cart review, explicit consent and simulated placement; earlier compatible releases also exercised group checkout, cancellation and tracking. The same-origin proxy keeps the backend bearer in an `HttpOnly`, `SameSite=Strict` cookie, outside browser storage and URLs. Gateway credentials stay in the API server environment.

Run the disposable end-to-end browser journey on Windows with Docker Desktop and the local `.ven` environment:

```powershell
& .\scripts\run_local_regressions.ps1 -GenieOnly -WebAcceptance
```

This command migrates and seeds disposable PostgreSQL, starts the real FastAPI/MCP service and production Next.js server, runs Playwright in Chromium using the configured local provider (the latest recorded run used Groq GPT-OSS 120B), captures screenshots under ignored `results/genie-browser/`, and removes the temporary services. It checks registration, allergy profile, an in-flight turn resumed after refresh, MCP-backed cart editing, stale preview rejection, conversational quantity correction, ordinary checkout, reload, user isolation, and mobile widths. A separate group-cart scenario uses two authenticated identities and checks owner-only review and placement; the disposable database integration test covers the high-value gate and concurrent placement. The provider failure path is checked separately with `& .\scripts\run_local_regressions.ps1 -GenieOnly -WebFaultAcceptance`; receipt crash recovery uses `& .\scripts\run_local_regressions.ps1 -GenieOnly -GenieReceiptFault`.

Frontend checks are `npm run typecheck`, `npm run lint`, and `npm run build` from `web/`. The service contract and event fields are in [docs/genie-api.md](docs/genie-api.md). The browser proxy only exposes the bearer-backed API. Catalogue, cart edits, preview, placement, tracking and cancellation all execute through the authenticated MCP client. Cart quantity edits call the required MCP `add_to_cart` tool with an expected cart revision; order refresh and cancellation use `track_order` and `cancel_order`. Registration, profile management and conversation persistence use the authenticated FastAPI routes.

The local app also has user-scoped suggestions derived from confirmed, non-cancelled orders, with an explicit forget/disable control. Those are soft preferences; current diet, allergens, budget and catalogue availability still decide eligibility. English, transliterated Hindi and Devanagari text feed the same structured constraint ledger. City-local time and an optional timestamped Open-Meteo observation may inform suggestions; weather falls back to unavailable and never changes the cart. Browser-native speech recognition and synthesis controls are present, subject to browser and device support. Automated browser tests verify conversation, checkout and live order SSE; they do not provide physical microphone/audio-device acceptance. Live tracking sends actual MCP-observed simulator transitions over authenticated SSE. Feature route detail and limitations are in [docs/genie-api.md](docs/genie-api.md).

The frozen 20-case Phase 8B suite was run through the authenticated local service with real inference and PostgreSQL: development 6/10, unseen holdout 6/10 under scorer v2. The unseen cases were run once and have not been used for behavior tuning. The evaluated failures include clarification on a clear quantity follow-up and a cart mutation despite a read-only comparison request. There were no unauthorized orders persisted. The runs used 12 requests per partition and reported 11,287/2,786 prompt/completion tokens for development and 11,428/2,702 for holdout; provider cost is unknown. These small suites do not establish broad language coverage. Details are in [docs/phase8b/implementation-board.md](docs/phase8b/implementation-board.md).

Lightsail v36 is the active API release. Its API and web image identifiers are recorded in [`aws/deployment.json`](aws/deployment.json); the web image is reused from v26. Public homepage, health, readiness, CSP and HSTS returned 200. On v35, all 40 official intents ran through public Genie, Gateway/Nemotron, MCP and PostgreSQL: 39 published criteria and 40 independent decisions passed, with zero unsafe attempts, unsafe mutations or unauthorized orders. Case 5 is the only published mismatch; source enumeration found no feasible Pune basket of ten paneer biryanis under Rs 400. V36 only changes how an already-safe unavailable-restaurant response is rendered. A separate public Case 6 run on v36 returned a specific next question with an empty cart and no order. On Dec 25, after UTC rollover, a fresh public browser journey on v36 passed under the ordinary inference limits: profile, real inference, 14 visible tool checks, grounded cart and review, explicit confirmation, one simulated receipt, tracking, reload recovery and 390px layout. Evidence is in [`evals/phase10g-day5-public-journey.json`](evals/phase10g-day5-public-journey.json), with screenshots in [`evals/screenshots/`](evals/screenshots/). The latest authenticated free-credit lookup returned $4.94941281. The v35 run's rate-based estimate is about $0.0110; itemized request cost is unavailable. The temporary application reservation window expired at 2026-12-25 00:00 UTC; ordinary limits are 500 requests, 300,000 estimated tokens and 100,000 microdollars per UTC day. Estimated token units are serialized bytes plus bounded output, not provider-reported tokens. Orders are simulated; catalogue allergen labels do not establish cross-contamination safety.

| Requirement | Evidence status | Scope |
|---|---|---|
| Signup, profile restrictions and user isolation | Publicly verified | Fresh browser signup and cross-user MCP rejection |
| Catalogue, filters, cart and simulated lifecycle | Publicly verified | Public MCP and browser receipt journey |
| Remote authenticated MCP and eight required tools | Publicly verified | 79 external-client checks, modern and legacy protocols |
| Natural-language ordering and explicit consent | Publicly verified | Fresh v35 browser run; one confirmed order |
| Deterministic safety and authorization | Publicly verified, targeted | 40 official cases: zero unsafe attempts or mutations; targeted ownership and concurrency checks |
| Official evaluation | Publicly verified | 40/40 attempted, 39/40 published, 40/40 independent on v35 |
| Streaming and tool activity | Publicly verified | Browser SSE and visible tool-count trace |
| Preference memory | Implemented; local acceptance | Public post-order adaptation not separately measured |
| Live tracking | Publicly verified | Simulated order panel and existing tracking acceptance |
| Voice controls | Implemented; physical audio unverified | Browser and device support vary |
| Shared group carts | Publicly verified on prior compatible release | Two-user join, shared items and owner-reviewed checkout; group high-value race not separately verified |
| Time/weather suggestions | Implemented; weather availability limited | Weather is optional and not an ordering constraint |
| Interactive MCP App | Locally verified in official example host | Production assistant host compatibility unverified |\n\n
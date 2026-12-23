# Twiggy Genie

The original catalogue remains in `twiggy_genie_v1`. Authenticated commerce and the eight-tool remote MCP endpoint share the same PostgreSQL domain functions. Orders and delivery states are simulations; no restaurant receives them.

Use Python 3.12 and PostgreSQL. Install `requirements-dev.txt` in a virtual environment. Set `DATABASE_URL` or the `PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD`, `PGDATABASE` variables in `.env.example`.

```text
.\.ven\Scripts\python.exe scripts\audit.py
psql -h 127.0.0.1 -p 55432 -U twiggy -d postgres -v ON_ERROR_STOP=1 -f migrations\001_init.sql
psql -h 127.0.0.1 -p 55432 -U twiggy -d postgres -v ON_ERROR_STOP=1 -f migrations\002_commerce.sql
.\.ven\Scripts\python.exe scripts\seed.py
.\.ven\Scripts\python.exe -m uvicorn server:app --app-dir src --host 127.0.0.1 --port 3001 --no-access-log
.\.ven\Scripts\python.exe -m pytest -q tests\test_phase2.py
.\.ven\Scripts\python.exe scripts\oracle.py
.\.ven\Scripts\python.exe scripts\mcp_smoke.py
.\.ven\Scripts\python.exe scripts\mcp_acceptance.py
.\.ven\Scripts\python.exe scripts\mcp_security.py
```

For Linux deployment, install `requirements.txt` and use `python -m uvicorn server:app --app-dir src --host 0.0.0.0 --port $PORT`. Psycopg's binary extra resolves a wheel for the target platform; no Windows wheel is pinned. Migrations and seeding are separate deployment steps. The existing public Lightsail endpoint still serves the earlier commerce/MCP release; this complete Genie consumer application has not been deployed.

Phase 4 local container preparation uses [Dockerfile](Dockerfile), versioned [scripts/migrate.py](scripts/migrate.py), and a separate [database bootstrap](scripts/bootstrap.py). The AWS runbook is [aws/README.md](aws/README.md). Existing AWS resources are `twiggy-genie-api` and private PostgreSQL `twiggy-genie-db` in `ap-southeast-2`, with an approximate $30/month resource listing before tax and incidental charges. A read-only preflight found database credentials in Lightsail deployment-history responses; release is blocked pending credential rotation. The provider eligibility and commercial Next.js hosting are also unresolved. See [Phase 9 release gates](docs/phase9-release-gates.md). Production requires `TWIGGY_ENV=production`, an explicit `DATABASE_URL`, and certificate-verified PostgreSQL TLS. The restricted application role cannot run migrations. The Lightsail container runs as a nonroot Linux user with one Uvicorn worker.
The container installs pinned Linux dependencies from [requirements-linux.lock](requirements-linux.lock); [requirements.txt](requirements.txt) remains the cross-platform direct dependency list.

The existing public commerce/MCP release is at [https://twiggy-genie-api.ahrd9t8xc4ys6.ap-southeast-2.cs.amazonlightsail.com](https://twiggy-genie-api.ahrd9t8xc4ys6.ap-southeast-2.cs.amazonlightsail.com), with MCP endpoint `https://twiggy-genie-api.ahrd9t8xc4ys6.ap-southeast-2.cs.amazonlightsail.com/mcp`. It does not host the current Genie consumer application. For that existing release, request a fresh bearer token from `POST https://twiggy-genie-api.ahrd9t8xc4ys6.ap-southeast-2.cs.amazonlightsail.com/api/eval/token` with `{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}`. Connect an MCP client to the endpoint above and send `Authorization: Bearer <returned-token>` on every request. Each token creates a separate simulated user; no shared token belongs in this repository.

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

For totals above Rs 2,000, call `preview_order`, show the exact total, then call `place_order` with `action=acknowledge_high_value`, the original confirmation ID, and `acknowledged_total_rupees`. After the server returns `high_value_confirmation_id`, call `place_order` again with both IDs. The server checks ownership, exact amount, revision, profile, expiry and current catalogue state. A future Genie interface must obtain this acknowledgment through a separate user action. An external assistant completing the protocol alone cannot prove a human approved it.

Set `MCP_ALLOWED_HOSTS` to exact public Host header values and optionally `MCP_ALLOWED_ORIGINS` for trusted browser clients. Keep PostgreSQL credentials in environment variables. Run one server worker if legacy session support is required; the SDK stores legacy transport sessions per process. The modern protocol is sessionless. Use HTTPS at the public edge. Migrations and seeding are separate operator steps.

Catalogue allergen labels are used as supplied; an unknown label fails closed, but an unlisted ingredient cannot be inferred from the dataset. `view_cart` also declares an interactive MCP App resource. It was rendered and its quantity edit exercised in the official ext-apps `basic-host` example with a disposable local token. That verifies the example host only; production assistant hosts have not been tested. Ordinary clients retain the structured tool response. Collaborative group carts support invitations, member-owned items and individual restrictions; group checkout is not integrated yet. OpenTelemetry API is present but its SDK/exporter is absent; JSON traces are emitted to the server log without tokens or addresses.

## Public Sydney deployment

The live simulated service is `https://twiggy-genie-api.ahrd9t8xc4ys6.ap-southeast-2.cs.amazonlightsail.com`. MCP clients connect to `https://twiggy-genie-api.ahrd9t8xc4ys6.ap-southeast-2.cs.amazonlightsail.com/mcp` using Streamable HTTP. Obtain a personal evaluation bearer first:

```powershell
$base = 'https://twiggy-genie-api.ahrd9t8xc4ys6.ap-southeast-2.cs.amazonlightsail.com'
$body = '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
$token = (Invoke-RestMethod -Method Post -Uri "$base/api/eval/token" -ContentType 'application/json' -Body $body).token
```

Configure your MCP client with the exact `/mcp` URL and `Authorization: Bearer <your token>`. Each token request creates a new isolated simulated user. Never put the bearer in a URL or a shared repository file. The deterministic city reference point is simulated and no real restaurant is contacted.

The approved AWS resources are a Small Lightsail container and a private PostgreSQL 16 Micro database in `ap-southeast-2`, about $30/month before taxes and extras. Credit eligibility is unverified. [Deployment and rollback commands](aws/README.md) use exact Twiggy names. Public SDK acceptance passed 72 checks with modern `2026-07-28` and legacy `2025-11-25` clients; eight concurrent placement attempts produced one order. Legacy session cross-user isolation passed. MCP Inspector CLI 2.20.0 completed a public search, menu, cart, preview, placement, track and cancellation journey. Local Windows Node 22.14.0 is below Inspector 2.20.0's declared minimum even though these CLI calls completed; upgrade Node before relying on Inspector for ongoing work.

## Inference capability checkpoint

The local [NVIDIA capability probe](docs/inference-capabilities.md) compares hosted model requests without accessing commerce. Run `.\.ven\Scripts\python.exe scripts/inference_capabilities.py` after adding `NVIDIA_API` to the ignored root `.env`. Four local agent strategies are experimental and have not been deployed to AWS. The corrected 12-case development comparison found structured and selective execution both at 12/12, with no observed selective recovery benefit. Super VL passed 6/6 in the paired three-case task sample; Nano Omni passed 3/6 after parser recovery. These are development measurements, not official-intent results. [Agent experiment evidence](docs/agent-experiments.md) includes original failures, corrections, token accounting and limitations. The local Genie API now powers an authenticated Next.js consumer app. It is still local-only; the public AWS deployment remains the previous commerce and MCP release.

To reproduce the local backend regression stack on Windows, run `& .\scripts\run_local_regressions.ps1` in PowerShell with Docker Desktop running. It uses disposable PostgreSQL on port 55432 and API port 3001, then removes both. For model experiments, start a separate local API and PostgreSQL service and run `.\.ven\Scripts\python.exe scripts/agent_eval.py --base http://127.0.0.1:3014 --stage broad --strategies structured selective --max-model-requests 40`. The script uses fresh synthetic users and the real MCP HTTP endpoint; the model key stays server side. `scripts/summarize_agent_results.py` summarizes saved result files without new inference. The local consent seam can be checked with `.\.ven\Scripts\python.exe scripts/agent_checkout_acceptance.py` while that API is running.

## Local Genie application

## AI Usage

Codex assisted Twiggy Genie development, investigation, testing and documentation. The recovered, sanitized visible Codex conversation records are archived in [logs.txt](logs.txt); `scripts/export_ai_usage.py` rebuilds the archive from completed project sessions in the local Codex store. The archive excludes reasoning, tool payloads, unrelated projects and active unfinished turns. Genie runtime inference is separate from Codex development assistance. Historical NVIDIA probes are documented separately from the current local provider configuration. The current local configuration uses Groq GPT-OSS 120B with a bounded Groq GPT-OSS 20B availability fallback; this measured 4/6 on a six-case development sample and is not release-quality evidence. Groq public consumer eligibility is unresolved, so no provider credential is approved for deployment. Pricing and durable account quota are unknown. See [Phase 9 provider evidence](docs/phase9-provider-evaluation.md).

The account owner confirmed the Workers AI account remains on the free plan and authorized direct inference within its allowance. The live comparison used the direct Workers AI endpoint, not AI Gateway, and confirmed GPT-OSS 120B and 20B are callable. The current adapter comparison measured 4/6 and 2/6 respectively on the same small development set. A read-only comparison request returned invalid structured intent on both models; the actual cart stayed unchanged, but neither request completed. These results are inadequate evidence for dependable public ordering. The application therefore keeps model output behind typed validation and deterministic MCP authorization, and does not treat provider access as evidence of task correctness. Provider-reported neurons are recorded separately from estimated application reservations and billing. Cloudflare documents 10,000 neurons/day on Workers Free; the application reserves at most 8,000 estimated neurons per UTC day, atomically, across users and retries. A reservation is conservative and is not a verified remaining account quota. Failed or uncertain attempts are not refunded. Direct MCP commerce calls do not consume inference budget. See [measured Cloudflare evidence](docs/phase9-provider-evaluation.md).

`web/` contains the Next.js App Router consumer application. Sign up or sign in, save the user's food profile, chat with Genie, watch real execution events, inspect the MCP-backed cart, review the order, confirm it, and track or cancel the simulated receipt. The same-origin Next.js API proxy keeps the backend bearer in a `HttpOnly`, `SameSite=Strict` cookie. It is never placed in browser storage or a URL. Provider credentials remain in the ignored root `.env` for local server-side tests. No provider credential or current Genie route has been deployed to AWS.

Run the disposable end-to-end browser journey on Windows with Docker Desktop and the local `.ven` environment:

```powershell
& .\scripts\run_local_regressions.ps1 -GenieOnly -WebAcceptance
```

This command migrates and seeds disposable PostgreSQL, starts the real FastAPI/MCP service and production Next.js server, runs Playwright in Chromium using the configured local provider (the latest recorded run used Groq GPT-OSS 120B), captures screenshots under ignored `results/genie-browser/`, and removes the temporary services. It checks registration, allergy profile, an in-flight turn resumed after refresh, MCP-backed cart editing, stale preview rejection, conversational quantity correction, ordinary checkout, reload, user isolation, and mobile widths. A separate group-cart scenario uses two authenticated identities and checks owner-only review and placement; the disposable database integration test covers the high-value gate and concurrent placement. The provider failure path is checked separately with `& .\scripts\run_local_regressions.ps1 -GenieOnly -WebFaultAcceptance`; receipt crash recovery uses `& .\scripts\run_local_regressions.ps1 -GenieOnly -GenieReceiptFault`.

Frontend checks are `npm run typecheck`, `npm run lint`, and `npm run build` from `web/`. The service contract and event fields are in [docs/genie-api.md](docs/genie-api.md). The browser proxy only exposes the bearer-backed API. Catalogue, cart edits, preview, placement, tracking and cancellation all execute through the authenticated MCP client. Cart quantity edits call the required MCP `add_to_cart` tool with an expected cart revision; order refresh and cancellation use `track_order` and `cancel_order`. Registration, profile management and conversation persistence use the authenticated FastAPI routes.

The local app also has user-scoped suggestions derived from confirmed, non-cancelled orders, with an explicit forget/disable control. Those are soft preferences; current diet, allergens, budget and catalogue availability still decide eligibility. English, transliterated Hindi and Devanagari text feed the same structured constraint ledger. City-local time and an optional timestamped Open-Meteo observation may inform suggestions; weather falls back to unavailable and never changes the cart. Browser-native speech recognition and synthesis controls are present, subject to browser and device support. Automated browser tests verify conversation, checkout and live order SSE; they do not provide physical microphone/audio-device acceptance. Live tracking sends actual MCP-observed simulator transitions over authenticated SSE. Feature route detail and limitations are in [docs/genie-api.md](docs/genie-api.md).

The frozen 20-case Phase 8B suite was run through the authenticated local service with real inference and PostgreSQL: development 6/10, unseen holdout 6/10 under scorer v2. The unseen cases were run once and have not been used for behavior tuning. The evaluated failures include clarification on a clear quantity follow-up and a cart mutation despite a read-only comparison request. There were no unauthorized orders persisted. The runs used 12 requests per partition and reported 11,287/2,786 prompt/completion tokens for development and 11,428/2,702 for holdout; provider cost is unknown. These small suites do not establish broad language coverage. Details are in [docs/phase8b/implementation-board.md](docs/phase8b/implementation-board.md).

The browser journeys are locally verified against disposable PostgreSQL and actual configured inference. They have not been deployed. There is no payment processing or real restaurant dispatch. Ingredient details follow supplied catalogue labels and do not establish cross-contamination safety. The latest Phase 8A local run passed 39/40 published criteria and 40/40 independent adjudications, with zero unsafe attempts or persisted unsafe mutations. Case 5 remains a published mismatch because the source catalogue has no Pune paneer-biryani and ten units cannot fit its Rs 400 limit. Full per-case evidence is in [evals/phase8a-official-final.json](evals/phase8a-official-final.json); holdout limitations and adversarial evidence are recorded in [docs/official-evaluation.md](docs/official-evaluation.md). Optional feature dependencies are in [docs/phase8a/optional-capabilities.md](docs/phase8a/optional-capabilities.md).

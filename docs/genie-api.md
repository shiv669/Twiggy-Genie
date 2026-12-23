# Local Genie application contract

This application layer is local only. The public AWS service still runs the earlier commerce and MCP release. Genie uses the caller's existing bearer to open the official MCP HTTP client. The model sees a bounded conversation and constraint ledger, not that bearer or the checkout confirmation secret.

## Routes

All routes below require `Authorization: Bearer <user-token>` from normal sign in or `/api/eval/token`. Ownership is checked for every conversation and turn.

| Method | Route | Purpose |
| --- | --- | --- |
| POST | `/api/genie/conversations` | Create an empty conversation. |
| GET | `/api/genie/conversations` | List up to 50 of the caller's conversations. |
| GET | `/api/genie/conversations/{id}` | Messages, structured state, pending review and last receipt. |
| GET | `/api/genie/conversations/{id}/state` | Conversation state plus authoritative MCP cart and current profile restrictions. |
| POST | `/api/genie/conversations/{id}/messages` | Submit `{ "text": "...", "request_id": "stable-client-id", "expected_revision": 1 }`; returns a turn ID and event URL. The revision is optional; the request ID is required for safe retry. |
| GET | `/api/genie/conversations/{id}/turns/{turn_id}` | Durable terminal status and machine-readable outcome. |
| GET | `/api/genie/conversations/{id}/turns/{turn_id}/events` | Replayable SSE events. Send `Last-Event-ID` to resume. |
| POST | `/api/genie/conversations/{id}/review` | Generate a fresh authoritative MCP preview for the current cart. |
| GET | `/api/genie/conversations/{id}/review` | Read the public pending review. |
| POST | `/api/genie/conversations/{id}/reviews/{review_id}/confirm` | Separate user decision; body `{ "cart_revision": 3, "total_rupees": 420 }`. |
| POST | `/api/genie/conversations/{id}/reviews/{review_id}/confirm-high-value` | Additional decision above Rs 2,000, with the same exact body. |
| GET | `/api/genie/preferences` | On-demand summary from the authenticated user's non-cancelled orders. It has no diet/allergen authority. |
| PUT | `/api/genie/preferences` | `{ "enabled": false }` disables; `{ "enabled": false, "reset": true }` disables and sets a history cutoff. Re-enable only uses later orders. |
| GET | `/api/genie/context` | City-local time and optional timestamped weather observation; both are soft recommendation context. |
| PATCH | `/api/genie/conversations/{id}/cart/items/{dish_id}` | Set quantity with `{ "quantity": 0..20, "expected_revision": 4 }`; zero removes. The handler calls MCP `add_to_cart` and rejects stale revisions. |
| GET | `/api/genie/orders/{order_id}` | Owner-scoped tracking through MCP `track_order`. |
| GET | `/api/genie/orders/{order_id}/events` | Owner-scoped SSE of MCP-observed persisted lifecycle transitions; capped per process and ends on terminal state or after 20 minutes. |
| POST | `/api/genie/orders/{order_id}/cancel` | Owner-scoped cancellation through MCP `cancel_order`. |

The application review ID is public to its authenticated owner. The commerce confirmation token is held only in process memory. Each preview also returns a durable, user-scoped operation reference derived from the PostgreSQL preview row. The required `track_order` tool accepts either the traditional `order_id` or this optional `operation_id`. It returns `NOT_PLACED` if no order is linked; it never creates an order. If MCP placement committed but the Genie process died before writing its conversation receipt, a retry checks that reference through MCP, records the original order and returns its actual receipt. After a normal restart with no placed order, a pending review reports `requires_fresh_preview` and cannot be placed; call `POST .../review` again. Repeating an approval for an already placed review returns the same order ID and creates no second order.

## Stream events

Each SSE record has an `id`, `event`, and JSON `data` containing `turn_id` and `sequence`. Observed event types include `turn_started`, `model_started`, `model_complete`, `intent_extracted`, `selective_route`, `tool_started`, `tool_completed`, `cart_updated`, `preview_ready`, `response_ready`, `order_placed`, `turn_completed`, and `turn_failed`. A `tool_completed` record includes tool name, outcome code, duration and cart revision when available. `response_ready` text is deterministically constructed from actual outcomes; no provider token streaming or artificial typing is claimed. Confirmation tokens, bearer tokens and full delivery addresses are absent from the stream.

A Next.js client should consume SSE using `fetch` with an `Authorization` header. Browser `EventSource` cannot supply that header. The client should treat `cart_updated` and `/state` as structured commerce state, `preview_ready` as a prompt to fetch the review, and `turn_completed` as a signal to read the durable turn outcome. It should never parse prices or authorization from prose. Allow a specific frontend origin through `GENIE_ALLOWED_ORIGINS`; wildcard credentialed CORS is not configured.

The local consumer app in `web/` uses a same-origin Next.js proxy instead of exposing a bearer to client JavaScript. Registration and login set a `HttpOnly`, `SameSite=Strict` cookie. The proxy forwards the token only server-side, rejects cross-origin mutation requests, and streams SSE bodies. A browser reload observes an existing active turn and resumes its event stream without submitting another message. Cart edits, previews, placement, tracking and cancellation all use the official MCP client from the authenticated Genie service.

Preference memory is derived at read time from that user's non-cancelled order rows. Dish identity remains the stable catalogue ID. Reset stores a timestamp cutoff and disables memory; re-enabling does not restore older orders. No allergy or diet inference is made. Memory is recommendation-only, and current profile restrictions and catalogue checks remain authoritative.

Time uses `Asia/Kolkata` for supported Indian cities. Weather uses the restaurant-coordinate centroid and Open-Meteo current temperature, precipitation and weather code with a 2.5-second timeout and 10-minute per-process cache. Provider failure yields `weather: null`. Open-Meteo documents its free API for non-commercial use, rate limits and no uptime guarantee; this local implementation makes no commercial entitlement claim and returns an attribution link. A commercial release must use an appropriate plan.

The order event stream repeatedly calls the authenticated MCP `track_order` tool, publishes actual persisted history entries and closes at `DELIVERED`, `CANCELLED` or the 20-minute bound. It does not predict progress in the browser or call inference. Reconnecting fetches current history and deduplicates transitions by status and timestamp.

## Local journey

1. Obtain a bearer from the existing auth API, then create a conversation.
2. Send an ordering message with a stable request ID. Follow the returned event URL with an authenticated streaming fetch.
3. Read `/state` and `/review`. Show the actual items, quantity, total, ETA and address to the user. No order exists yet.
4. On a separate user button press, POST the review ID, cart revision and exact total to `/confirm`. If the response is `HIGH_VALUE_CONSENT_REQUIRED`, show the amount again and require a second press on `/confirm-high-value`.
5. On `ORDER_PLACED`, use the returned order ID with the existing order tracking route. A subsequent, unambiguous user message `Yes, place the order.` also uses the same consent boundary for ordinary reviews. `Confirm high value order.` is a separate second message for high-value reviews.

The persistent ledger stores temporary constraints and provenance; the current authenticated profile and MCP cart are re-read. Existing profile allergies cannot be removed by a conversational update. The service limits messages to 1,200 characters by default, supplies at most eight recent user turns to the model, permits three model requests and 20 MCP calls per turn, and admits two concurrent model turns per process. An authenticated user may start eight turns per minute. The inference adapter has a 25-second request timeout and one transient retry. These are local controls, not a production scale guarantee. NVIDIA account quota and monetary cost remain unverified; no provider key is deployed to AWS.

Run the full isolated proof on Windows with `& .\scripts\run_local_regressions.ps1 -GenieAcceptance -GenieRestart`. It applies versioned migrations to disposable PostgreSQL, checks commerce/MCP regressions, exercises real local inference and authorization, injects unfamiliar catalogue instructions temporarily, restarts the API, and verifies state retention and review invalidation. `-GenieOnly` skips earlier regression suites during local debugging; it is not the final acceptance command. `-GenieFault -GenieOnly` checks a real provider error response using an intentionally unavailable model ID.

## Verified local checkpoint

The full disposable run passed 38 Python tests, 200 independent catalogue comparisons with zero mismatches, 79 MCP acceptance checks, and the Genie journey, injection and restart scripts. The real Genie journey observed `model_started` over SSE while the turn was still running, then an authoritative cart, preview, separate ordinary consent and order receipt. A separate high-value journey rejected premature high-value approval, required two decisions, and two concurrent final approval requests returned one persisted order. The first measured natural-language turn took 5.892 seconds; the measured journey script took 27.835 seconds on one local run. These are local observations, not deployed latency guarantees. A separate fault run using an unavailable provider model returned `PROVIDER_PERMANENT`, marked the turn failed and preserved the cart. The public AWS release remains unchanged.

## Local browser verification

The consumer interface in `web/` is local-only. It uses the routes above through an HttpOnly cookie proxy. It never reads bearer credentials or raw commerce confirmation IDs. Cart quantity buttons use the MCP-backed Genie endpoint in the route table. The review panel shows actual preview values and needs a separate click; an order over Rs 2,000 needs a second click on the exact amount. The public AWS service remains unchanged.

On Windows with Docker Desktop, `.ven` and the root `.env` containing `NVIDIA_API`, run:

```powershell
& .\scripts\run_local_regressions.ps1 -GenieOnly -WebAcceptance
```

The real browser case reloads while an inference turn is in flight, checks SSE recovery, changes the cart through MCP, verifies stale-review rejection, completes standard and high-value simulated ordering, reloads the receipt, and checks a second user's isolation. `& .\scripts\run_local_regressions.ps1 -GenieOnly -WebFaultAcceptance` runs the provider-error screen against an intentionally unavailable model and confirms that the authoritative cart remains empty. Screenshots are kept in ignored `results/genie-browser/`.

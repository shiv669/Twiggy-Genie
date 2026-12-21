# Twiggy Genie

The original catalogue remains in `twiggy_genie_v1`. Phase 2 adds authenticated commerce to the Phase 1 audit, seed and eligibility engine. Orders and delivery states are simulations; no restaurant receives them.

Use Python 3.12 and PostgreSQL. Install `requirements-dev.txt` in a virtual environment. Set `DATABASE_URL` or the `PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD`, `PGDATABASE` variables in `.env.example`.

```text
.\.ven\Scripts\python.exe scripts\audit.py
psql -h 127.0.0.1 -p 55432 -U twiggy -d postgres -v ON_ERROR_STOP=1 -f migrations\001_init.sql
psql -h 127.0.0.1 -p 55432 -U twiggy -d postgres -v ON_ERROR_STOP=1 -f migrations\002_commerce.sql
.\.ven\Scripts\python.exe scripts\seed.py
.\.ven\Scripts\python.exe -m uvicorn server:app --app-dir src --host 127.0.0.1 --port 3001 --no-access-log
.\.ven\Scripts\python.exe -m pytest -q tests\test_phase2.py
.\.ven\Scripts\python.exe scripts\oracle.py
```

For Linux deployment, install `requirements.txt` and use `python -m uvicorn server:app --app-dir src --host 0.0.0.0 --port $PORT`. Psycopg's binary extra resolves a wheel for the target platform; no Windows wheel is pinned. Migrations and seeding are separate deployment steps. Public deployment is unverified.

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

`GET /health`, `GET /api/catalogue/search`, and `GET /api/restaurants/{id}/menu` retain Phase 1 behavior. Search filters include city, diet, comma separated allergens, budget, quantity, spice, ratings, cuisine, preparation time and ETA. Search and menu omit restaurant descriptions.

One cart contains dishes from one restaurant. Mixing restaurants returns `MULTIPLE_RESTAURANTS` without changing the cart. A mutation's `budget` sets an explicit cart spending limit; otherwise the profile default applies. It does not change the profile. Quantity is 1–20 per dish.

Each `/api/eval/token` call creates a separate user, profile and cart. With city but no coordinates, delivery location is the mean coordinates of restaurants in that city. This is a simulation point, not a real address or live traffic. ETA is preparation minutes plus `ceil(haversine_km × 3)` travel minutes plus five handling minutes. An address label without coordinates also uses this simulation point and is marked simulated.

Preview returns a random confirmation ID, ten minute expiry and authoritative snapshot. Placement rechecks every item, price, profile and cart revision. Above Rs 2,000, call the separate high value endpoint with the exact preview total, then pass both tokens to placement. A valid token proves the protocol completed; it cannot prove a human was present behind an external client. Reusing a confirmation returns `CONFIRMATION_CONSUMED` and its order ID without creating another order.

Statuses progress from `PLACED` to `ACCEPTED` at two minutes, `PREPARING` at five, `OUT_FOR_DELIVERY` at `max(10, ETA-10)`, and `DELIVERED` at `max(11, ETA)` minutes. Tracking persists due transitions and history in PostgreSQL, so restarts do not reset progress. Cancellation is allowed only while placed or accepted. The clock is injectable for tests.

The official MCP transport and Genie client remain outside Phase 2. Catalogue allergen labels are used as supplied; an unknown label fails closed, but an unlisted ingredient cannot be inferred from the dataset.

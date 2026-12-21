# Twiggy Genie

Phase one catalogue and commerce foundation. The original dataset lives in `twiggy_genie_v1`.

With PostgreSQL 18 available and `PG*` variables set (see `.env.example`):

```text
python scripts/audit.py
psql -f migrations/001_init.sql
python scripts/seed.py
python scripts/seed.py
python scripts/oracle.py
python src/api.py
```

API: `GET /health`, `GET /api/catalogue/search?city=Bengaluru&diet=veg&budget=500`, and `GET /api/restaurants/R001/menu?diet=veg`. Search accepts `allergens` as comma separated names, `quantity`, `max_spice`, `min_rating`, `cuisine`, `max_prep_minutes`, `max_eta_minutes`, `lat`, and `lng`. The menu takes the same filters. Invalid input returns HTTP 400. All prices are integer rupees. Only catalogue data is supported in this phase; the MCP endpoint and ordering flow are outstanding.

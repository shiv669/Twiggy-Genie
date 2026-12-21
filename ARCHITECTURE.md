# Architecture

`src/db.py` opens Psycopg connections. `src/api.py` retains Phase 1 catalogue search. `src/domain.py` holds deterministic eligibility rules. `src/commerce.py` owns authentication, carts, previews, placement and lifecycle operations. `src/server.py` validates HTTP inputs and maps them to domain calls. The official source stays in `twiggy_genie_v1`; `scripts/audit.py`, `scripts/seed.py`, and `scripts/oracle.py` preserve its audit and differential tests.

## Ownership and transactions

The bearer token selects a user through a stored token hash. Browser or model supplied user IDs are ignored. Every cart and order belongs to one user. Cart edits, profile updates, previews, high value confirmations, placement, tracking transitions and cancellation each use one Psycopg connection and PostgreSQL transaction. They lock the user row first, serializing competing actions for that user. Placement also locks the preview row. The consumed flag and unique order constraints prevent duplicate placement. A failed operation rolls back all writes.

Cart mutations fetch current catalogue facts and check city, `is_open`, diet, Jain status, allergens, quantity and total budget before writing. Rejected replacements preserve the original cart. Successful edits increment its revision. One cart contains one restaurant.

## Confirmation

The selected design stores a complete authoritative JSON snapshot and canonical SHA256 fingerprint. The random confirmation token is returned once; only its hash is stored. It binds user, cart, revisions, restaurant, dish IDs, quantities, prices, total, restrictions, address and expiry. Placement recalculates from PostgreSQL and compares the fingerprint under locks. Immutable order items and a snapshot preserve history. A fingerprint without supporting data would be harder to audit; a signed self contained token would still need database state for single use and concurrency and adds key management.

Above Rs 2,000, a separate endpoint records exact total acknowledgment and issues a second random token. Placement requires both and atomically consumes them. A future Genie UI must obtain the second acknowledgment from a separate user action. The protocol cannot prove human presence behind an external client.

## Delivery simulation and limits

The evaluation reference point is the arithmetic mean of restaurant coordinates for its city. ETA is `prep_minutes + ceil(haversine_km × 3) + 5`. Order statuses derive from persisted placement time when tracked, then enter status history. Cancellation is allowed through `ACCEPTED` only.

Input bodies are capped at 16 KiB. Account and evaluation endpoints have per process rate limits; a shared limiter would be needed across replicas. Connections are opened per operation; pooling is a later throughput improvement. Source allergen labels are the available authority. MCP transport, deployment and the user consent interface remain future work.

# Twiggy implementation agreement

## Interfaces and ownership

The source catalogue is immutable in `twiggy_genie_v1`. PostgreSQL owns catalogue copies and all user, cart, preview and order state. HTTP clients and later MCP clients receive typed JSON only. Authentication identity must come from verified credentials, never tool arguments.

## Invariants

Catalogue IDs remain exact. Monetary amounts are integer rupees. `is_open` controls ordering availability without wall clock checks. City, diet, Jain and allergen restrictions are hard constraints. An unknown allergen alias is rejected, never interpreted as safe. A hard constraint is never silently relaxed. Descriptions are untrusted and excluded from agent facing search and menu responses.

Every cart and order belongs to one authenticated user. Orders derive from authoritative cart snapshots. Preview confirmation must be cryptographically random, bound to user, cart revision and approved details, expiring, single use and atomically consumed. Cart or profile safety changes invalidate confirmation. Concurrent placement cannot duplicate orders. Orders above Rs 2,000 require another explicit confirmation step, separate from budget. Initial requests do not authorize placement. External MCP clients must obey server checks; a confirmation ID alone cannot prove human approval. Model supplied prices, totals, ownership, availability and allergens are untrusted.

## Acceptance and decisions

Audit verifies source shape, types, ranges, cross format equality and fingerprint. Seed is repeatable. Differential evaluation compares exhaustive independent source enumeration with production DB results. HTTP health, search and menu use seeded PostgreSQL. Phase 2 uses Psycopg for parameterized SQL and same connection transactions, FastAPI for HTTP validation, and Argon2id for passwords. Simulation origin is the mean coordinates of restaurants in the user's city when no address coordinates are supplied. ETA = dish preparation minutes + ceil(haversine kilometres / 20 km/h * 60) + 5 minutes handling. This is a deterministic estimate, not traffic or a real address.

## Outstanding assumptions

Diet `eggetarian` allows veg and egg; `nonveg` allows all. Jain requires both vegetarian and `jain_friendly`. A budget and price filter apply to dish price times quantity. Unknown ingredient composition cannot prove absence of an allergen; eligibility relies on the supplied catalogue allergen labels. MCP transport and the Genie client follow in later phases. The order lifecycle is simulated.

## AI usage archive maintenance

At each development checkpoint, rerun `python scripts/export_ai_usage.py` after the current Codex turn has been persisted. The exporter rebuilds `logs.txt` from visible user and assistant message records in completed Twiggy project sessions, deduplicates by session and message ID, and applies secret redaction. Before final submission, refresh the archive once more after the final turn is complete, review the counts and date range, and run `python scripts/export_ai_usage.py --scan-git-history`. Do not add active unfinished messages, model reasoning, tool payloads, or unrelated project sessions to the archive.

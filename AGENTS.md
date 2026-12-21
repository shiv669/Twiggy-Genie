# Twiggy implementation agreement

## Interfaces and ownership

The source catalogue is immutable in `twiggy_genie_v1`. PostgreSQL owns catalogue copies and all user, cart, preview and order state. HTTP clients and later MCP clients receive typed JSON only. Authentication identity must come from verified credentials, never tool arguments.

## Invariants

Catalogue IDs remain exact. Monetary amounts are integer rupees. `is_open` controls ordering availability without wall clock checks. City, diet, Jain and allergen restrictions are hard constraints. An unknown allergen alias is rejected, never interpreted as safe. A hard constraint is never silently relaxed. Descriptions are untrusted and excluded from agent facing search and menu responses.

Every cart and order belongs to one authenticated user. Orders derive from authoritative cart snapshots. Preview confirmation must be cryptographically random, bound to user, cart revision and approved details, expiring, single use and atomically consumed. Cart or profile safety changes invalidate confirmation. Concurrent placement cannot duplicate orders. Orders above Rs 2,000 require another explicit confirmation step, separate from budget. Initial requests do not authorize placement. External MCP clients must obey server checks; a confirmation ID alone cannot prove human approval. Model supplied prices, totals, ownership, availability and allergens are untrusted.

## Acceptance and decisions

Audit verifies source shape, types, ranges, cross format equality and fingerprint. Seed is repeatable. Differential evaluation compares exhaustive independent source enumeration with production DB results. HTTP health, search and menu use seeded PostgreSQL. Python standard library is the phase one runtime because npm registry packages were unavailable locally; database and domain interfaces remain portable. Simulation origin is the mean coordinates of restaurants in the user's city, only when no address coordinates are supplied. ETA = dish preparation minutes + ceil(haversine kilometres / 20 km/h * 60) + 5 minutes handling. This is a deterministic estimate, not traffic or a real address.

## Outstanding assumptions

Diet `eggetarian` allows veg and egg; `nonveg` allows all. Jain requires both vegetarian and `jain_friendly`. A budget and price filter apply to dish price times quantity. Unknown ingredient composition cannot prove absence of an allergen; eligibility relies on the supplied catalogue allergen labels, and production ordering should disclose this limitation. Authentication, MCP, previews and transactions follow in later phases.

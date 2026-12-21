# Architecture

`scripts/audit.py` validates the original source. `scripts/seed.py` copies it into PostgreSQL. `src/domain.py` applies deterministic constraints to database rows. `src/api.py` exposes catalogue reads. `scripts/oracle.py` enumerates original JSON independently and compares candidate IDs. The later MCP transport and conversational agent should call the commerce domain through the same authenticated service boundary.

The catalogue has 3,000 dishes, so exhaustive filtered reads are acceptable for the first checkpoint. The API loads rows from PostgreSQL on each request, then applies one pure domain predicate. Future transactions must move ownership and confirmation enforcement into database transactions, not agent prompts.

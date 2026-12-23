# Phase 8C implementation board

| Workstream | Status | Acceptance evidence | Commit |
|---|---|---|---|
| Agent reliability | Verified targeted correction | Read-only write gate and quantity follow-up regressions, 30 tests | `0fe9c58` |
| Group cart domain | Verified foundation | PostgreSQL migration 005 and per-member item/ownership checks, 3 tests | `380a3f8` |
| Group HTTP surface | Verified local | Three isolated evaluation identities; 12 API assertions | `530155f` |
| MCP Apps cart | SDK/resource integration verified; compatible rendering host pending | Modern/legacy discovery, authenticated HTML resource read, 86 MCP acceptance checks | `2f67623` |
| Consumer group controls | In progress | Same-origin group actions, real API data, no unsupported checkout claim | pending |
| Release candidate | Not deployed | Existing AWS resources unchanged; NVIDIA entitlement and full service deployment unresolved | pending |

Group checkout intentionally remains unavailable because the order schema and existing atomic confirmation protocol have not yet been extended to group-owned snapshots.

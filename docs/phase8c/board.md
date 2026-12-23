# Phase 8C implementation board

| Workstream | Status | Acceptance evidence | Commit |
|---|---|---|---|
| Agent reliability | Verified targeted correction | Read-only write gate and quantity follow-up regressions, 30 tests | `0fe9c58` |
| Group cart domain | Verified foundation | PostgreSQL migration 005 and per-member item/ownership checks, 3 tests | `380a3f8` |
| Group HTTP surface | Verified local | Three isolated evaluation identities; 12 API assertions | `530155f` |
| MCP Apps cart | Verified in the official ext-apps example host | Authenticated discovery/resource/tool call, browser-rendered cart, quantity edit persisted; ordinary MCP fallback retained | `c501219` |
| Consumer group controls | Verified local | Production browser suite: two tests passed; group journey created/invited/joined, added an eligible item, reloaded as owner, and retained shared state. One provider-fault test was skipped. Screenshot: `results/genie-browser/group-cart-mobile-390.png` | `aed8862` |
| Release candidate | Not deployed | Existing AWS resources unchanged; NVIDIA entitlement and full service deployment unresolved. The local full browser acceptance run passed consumer and group flows (2 passed, 1 skipped). | pending |

Group checkout intentionally remains unavailable because the order schema and existing atomic confirmation protocol have not yet been extended to group-owned snapshots.

MCP Apps host verification used the official `examples/basic-host` from `modelcontextprotocol/ext-apps`, not a production assistant host. The temporary local host was adapted to prompt for a short-lived test bearer and pass it through the SDK auth provider. A real authenticated cart resource rendered, and its quantity button called `add_to_cart`; independent HTTP readback observed quantity 2. The MCP server's explicit CORS allowlist now accepts and exposes the MCP protocol/session headers needed by browser transport. No bearer is embedded in the resource.

The generated UI bundle initially failed in a browser because `String.replace` interpreted `$` patterns in the bundled JavaScript replacement argument. The builder now uses a callback replacement, and the generated artifact contains one document shell. The regression command is `scripts/run_local_regressions.ps1 -ApiPort <free-port> -DbPort <free-port> -GenieOnly -McpAppsAcceptance`; it requires the official example host on port 8080 and the local Playwright dependency.

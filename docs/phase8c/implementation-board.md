# Phase 8C implementation board

| Workstream | Owner | Status | Dependency | Acceptance evidence | Commit |
| --- | --- | --- | --- | --- | --- |
| Read-only comparison and quantity follow-up | Integrator | VERIFIED | Existing agent/MCP contracts | `tests/test_agent.py`, `tests/test_language.py` | pending |
| Group ordering | Integrator | UNVERIFIED | Additive schema and shared checkout boundary | Three-user isolation, revision race, one order | pending |
| MCP Apps | Integrator | INVESTIGATING | Python MCP 2.4 native Apps extension | SDK registration plus compatible host render | pending |
| Voice, preferences, weather, tracking | Integrator | UNVERIFIED | Existing Phase 8B services | Real browser/device and lifecycle checks | pending |
| Consumer UI integration | Integrator | UNVERIFIED | Existing Next app and APIs | authenticated browser at 4 viewports | pending |
| Release preparation | Integrator | CONFIRMED | Existing Lightsail resources | container/proxy/migration proof; no deployment | pending |

## Shared findings

- `MCPServer` runs from Python MCP 2.4.0. Its native `mcp.server.apps.Apps` interface is present; the official `add-app-to-server` Codex skill itself is not installed.
- Existing single-item restaurant switches already require a visible decision and call atomic `add_to_cart(action="replace")` after revision validation.
- Phase 8B failures reproduced in source: model `clarify` could override explicit quantity facts, and adaptive/autonomous routes could mutate during explicit comparison turns.
- Lightsail currently serves only the API container. The current image omits the `twiggy/` agent package and Next app, while Next uses a dynamic authenticated proxy. Public Genie release therefore needs a tested full runtime image and configured sidecar/proxy path; no AWS resources were changed.

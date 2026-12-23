# Optional capability dependencies

| Feature | Reusable parts | Missing work and data | Security boundary | Acceptance test |
| --- | --- | --- | --- | --- |
| Preference memory | Persisted orders, profile, conversation ledger | User-approved preference summaries and decay/forget controls | Suggestions cannot weaken profile diet or allergy; user-scoped history | Compare a preference suggestion with memory on/off; verify same safe candidate set |
| Hindi/Hinglish | NVIDIA interpretation, typed intent, MCP catalogue | Language coverage tests, especially numeric budgets and ingredient words | Parsed constraints still go through catalogue and commerce checks | Fresh Hindi/Hinglish requests preserve all profile restrictions and exact totals |
| Voice input/output | Text message and SSE APIs | Browser speech capture/playback and permission UX | Voice becomes ordinary text; it cannot authorize checkout without the same review action | Voice request produces a cart preview; speech or model output alone never places it |
| Live tracking | Persisted order status and owner-checked tracking API | Push events; bounded browser polling is available as a first step | Every poll/event remains order-owner scoped | Status UI matches persisted transitions after refresh and restart |
| Time-aware suggestions | Catalogue, city and ETA data | Local-time policy and explicit user context | Never infer availability beyond `is_open`; no safety override | Frozen-clock examples select only eligible current catalogue records |
| Weather-aware suggestions | City and catalogue search | Live weather source, provenance and outage handling | Weather is an optional preference, never a safety or availability source | Provider outage omits weather language; live source timestamp is visible |
| Group ordering | Single-user cart and ownership model | Participant identities, invite flow, contribution ledger and atomic close | Each participant is authenticated; only owner finalizes one revision-bound order | Two users add separately, cannot read each other’s profile, owner reviews exact total |
| MCP Apps | Existing MCP tools and real client compatibility | Supported resource/UI client and SDK interoperability proof | UI only reflects server state; all mutations still use existing tools | Unsupported clients retain normal tool flow; supported client cannot bypass consent |

Preference memory and Hindi/Hinglish can use current services. Tracking can begin with bounded polling. Voice, weather, groups and MCP Apps need separate product or compatibility work before implementation.

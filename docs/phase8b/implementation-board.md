# Phase 8B implementation board

| Workstream | Owner | Files | Minimum deliverable | Acceptance | Status |
| --- | --- | --- | --- | --- | --- |
| Order preference memory | preference_memory | `src/preferences.py`, preference tests; root owns route/migration | User-scoped on-demand summary; cancelled orders excluded; disable/reset cutoff | Real persisted order, restriction precedence, cold-start, isolation, reset | In progress |
| Hinglish interpretation | language_normalizer | New `twiggy/language.py` and tests; root owns integration | Generic mixed-language quantity and constraint normalization | Hindi/transliteration/English corrections preserve unrelated ledger fields | In progress |
| Time/weather context | root | `src/context.py`, Genie integration/tests | City-local time and optional cached real weather as soft context | Live lookup with timestamp; bounded failure fallback; no mutations | In progress |
| Voice/tracking UI | consumer_ui | `web/app/genie.tsx`, `web/app/styles.css`, frontend tests | Editable native transcript; response speech; live order stream UI | Actual browser UI and responsive checks | In progress |
| Tracking stream | root | `src/genie.py`, tests and API docs | Owner-authorized SSE of MCP-observed persisted lifecycle | Initial/current state, reconnect, cancel and cross-user rejection | In progress |
| Fresh generalization | root | new eval cases/results | Freeze 20 authored cases, separate dev/holdout | Bounded real inference and independent persisted-state assertions | Queued |
| Deployment preparation | root | existing deployment docs/config | Exact local release prerequisites, no AWS changes | Migration/build/runtime checks; provider entitlement called out | Queued |

Weather source decision: Open-Meteo's public docs specify `/v1/forecast` current fields, no key, and CC BY 4.0 attribution. Its free service is limited to non-commercial use and does not promise uptime; no production/commercial entitlement is assumed. [Terms](https://open-meteo.com/en/terms) · [API docs](https://open-meteo.com/en/docs) · [Licence](https://open-meteo.com/en/license)

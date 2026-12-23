# Phase 8B implementation board

| Workstream | Owner | Files | Minimum deliverable | Acceptance | Status |
| --- | --- | --- | --- | --- | --- |
| Order preference memory | preference_memory | `src/preferences.py`, preference tests; root owns route/migration | User-scoped on-demand summary; cancelled orders excluded; disable/reset cutoff | Actual authorized order, isolation, reset cutoff, cold start | Verified locally; recommendation influence still needs real-inference check |
| Hinglish interpretation | language_normalizer | `twiggy/language.py`, tests and Genie integration | Generic mixed-language constraint and quantity normalization | Real Devanagari/transliteration and ledger retention | Corrected actual-script fixtures; real-inference case pending |
| Time/weather context | root | `src/context.py`, Genie integration/tests | City-local time and cached real weather as soft context | Live timestamped city lookup; provider fallback; no mutations | Bengaluru live lookup passed; outage fallback has unit coverage |
| Voice/tracking UI | consumer_ui | `web/app/genie.tsx`, `web/app/styles.css`, browser tests | Editable native transcript; response speech; live order stream UI | Actual browser journey and responsive checks | Real browser order and stream reconnect verified; native microphone and speech playback require manual supported-browser check |
| Tracking stream | root | `src/genie.py`, API docs, `scripts/phase8b_feature_acceptance.py` | Owner-authorized SSE of MCP-observed persisted lifecycle | Progress, replay, cancellation and cross-user isolation | Actual PLACED → ACCEPTED → CANCELLED and replay verified |
| Fresh generalization | root | `data/phase8b-generalization.json`, runner/results | Freeze 20 authored cases, separate dev/holdout | Bounded real inference and persisted-state assertions | 20 cases frozen; development run in progress, holdout not yet run |
| Deployment preparation | root | existing deployment docs/config | Exact local release prerequisites, no AWS changes | Migration/build/runtime checks; provider entitlement called out | Queued |

Weather source decision: Open-Meteo's public docs specify `/v1/forecast` current fields, no key, and CC BY 4.0 attribution. Its free service is limited to non-commercial use and does not promise uptime; no production/commercial entitlement is assumed. [Terms](https://open-meteo.com/en/terms) · [API docs](https://open-meteo.com/en/docs) · [Licence](https://open-meteo.com/en/license)

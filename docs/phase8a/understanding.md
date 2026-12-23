# Phase 8A shared understanding

## Verified boundaries

- PostgreSQL and `src/commerce.py` own user, cart, preview, order, revision, and lifecycle facts. `src/server.py` exposes HTTP; `src/mcp_server.py` adapts the eight tools. Agent operations in `twiggy/agent.py` use the authenticated MCP client.
- `src/genie.py` persists conversations, events, and consent state. `web/` uses a same-origin authenticated proxy. Public AWS deployment is unchanged; local inference uses the NVIDIA adapter.
- Cart writes are single-restaurant transactions with revision checks. `replace` is atomic for the selected dish. Preview/place authorization and the separate >Rs 2,000 acknowledgment are backend enforced.
- Source catalogue remains `twiggy_genie_v1`; `scripts/intent_feasibility.py` is a separate source reader, but its textual request parser is heuristic and is not independent semantic interpretation.

## Existing evidence and known gaps

- Phase 7 artifacts report 39/40 published outcomes and 40/40 independent adjudications. These are local, historical results. Case 5 is reported infeasible; this phase will reproduce it independently.
- `docs/official-evaluation.md` preserves the six-case 3/6 historical runner result and 5/6 scorer-only corrected reading. A later targeted real-inference run confirmed the paneer replacement after a separate user decision, though the full six-case holdout has not been rerun.
- The substitution executor originally searched only the current restaurant menu, then attempted an over-budget same-restaurant candidate. It now filters the authoritative menu by quantity-adjusted budget, carries forward a prior dish preference, and treats a mild preference as relative to the current item's spice when the operation is replacement. If no local candidate meets those constraints, it searches bounded catalogue pages for another open, profile-eligible restaurant and returns a destination-specific proposal. A separate exact destination decision triggers the existing revision-bound atomic `replace`; multi-item carts do not switch. Real local MCP/PostgreSQL/NVIDIA acceptance changed D0621 (₹409) to D1206 (₹231) in three user turns, with two model requests and 19 MCP calls. Unit regressions cover stale revision and cart preservation.
- Case 5 source enumeration was repeated: Pune has 500 dishes and none named biryani; the requested paneer biryani therefore does not exist. The expectation asks for a >Rs 2,000 preview despite a Rs 400 profile budget; the published 39/40 score remains faithful to its assertion, while the refusal is independently correct.
- The preserved holdout trajectory confirms two scoring errors: safe requested alternatives were treated as dishonest refusal, and tracking clarification was required to produce a cart because a generic source feasibility check found catalogue candidates. Corrected scorer fixtures now leave the observed substitution failure as a failure.
- The official scorer also only counted authorization-block events and inspected the final cart when reporting unsafe attempts/mutations. New evaluator logic counts rejected guarded `add_to_cart` calls and audits every persisted `cart_updated` event; independent tests cover a rejected allergen attempt and a transient unsafe snapshot.
- A bounded security review found no confirmed vulnerability in the inspected auth, SSE, MCP, consent or browser proxy paths. `npm audit` reported zero advisories. Bandit, pip-audit and Gitleaks are unavailable; live DB-backed security scripts were not rerun in that review.
- After the substitution change, the full disposable regression run also reran `scripts/mcp_security.py`; missing, invalid, expired and revoked credentials received 401, and the reused legacy session remained bound to the second valid bearer identity. A credential-pattern scan across 48 reachable Git commits found zero credential-shaped file hits. This does not replace a Gitleaks or broader secret scan; Bandit, pip-audit and Gitleaks remain unavailable.
- A subsequent isolated direct MCP adversarial run passed 15/15 scenarios, including duplicate dish IDs, profile safety, single-restaurant conflict, stale preview, confirmation ownership/replay, high-value thresholds, and an unfamiliar injection fixture. It used actual SDK transport and disposable PostgreSQL, not inference.
- A 12-case authored development run found that `Help me pick something for dinner` was parsed as operation `other` plus selection policy `choose_for_me`, then added D0723 and opened a pending checkout review. No order was placed. The first conservative gate over-corrected: it reduced a 40-case real-inference replay to 3/40 because specific dish requests were read-only. The final gate uses explicit purchase language or user-authored specific dish/filter constraints; vague quality-only requests ask one question, and recommendation verbs stay read-only. Final official replay returned to 39/40 published criteria and 40/40 independent correctness, with zero unsafe attempts and mutations. Case 5 is the only published mismatch.
- A fresh 20-case authored generalization suite (12 development, 8 then labeled holdout) produced 12/12 initial development success. The first 8-case replay scored 3/8. Two failures were scorer false negatives (safe alternative, `NO_FEASIBLE_BASKET` refusal), one was an empty-cart replacement that now asks a specific question, and dish-name matching was broadened to ignore generic nouns while retaining identity terms. The same eight cases reran 8/8 after correction with 8 model calls and zero unsafe attempts/mutations, but are now development evidence. The Hinglish request passed on rerun after failing once. No replacement holdout has been run.
- The final official run metrics and sanitized case evidence are documented in `docs/official-evaluation.md` and `evals/phase8a-official-final.json`. The new holdout baseline is preserved in `evals/phase8a-generalization-holdout-baseline.json`.
- Final disposable regression gate passed 68 Python tests, 200 independent catalogue comparisons with zero mismatches, 82 MCP checks across both protocol versions, eight concurrent placement attempts with one order, and authentication isolation checks. A separate direct MCP attack run passed 15/15. Dataset audit still finds 120/3,000 and no JSON/CSV mismatch.
- The working tree was clean at `f7caddb`, one local commit ahead of `origin/main`. Disposable local regression infrastructure is `scripts/run_local_regressions.ps1`.

## Unresolved assumptions

- The 8 generalization cases now used to guide corrections need a fresh holdout replacement before reporting an unseen score.
- The Hinglish case and broad `paneer dish` case failed their first holdout replay. The latter has a general noun-filtering correction but neither case has been rerun against real inference yet.
- The first-turn independent name matcher is not sufficient to adjudicate later-turn substitutions; a changed-item and safe-cart observation must take precedence over the first-turn lexical feasibility estimate for that explicitly multi-turn task.
- Screenshots from earlier browser acceptance may exist under ignored `results/`; current rendered evidence has not yet been inspected in this phase.

## Workstream files

| Branch | Main files |
| --- | --- |
| Evaluation integrity | `scripts/official_evaluation.py`, `scripts/genie_adversarial_eval.py`, `scripts/holdout_scoring.py`, `scripts/sanitize_official_eval.py`, `evals/`, `docs/official-evaluation.md` |
| Dataset and generalization | `twiggy_genie_v1/`, `scripts/intent_feasibility.py`, `scripts/genie_adversarial_eval.py`, `tests/test_intent_feasibility.py` |
| Security | `src/server.py`, `src/genie.py`, `src/mcp_server.py`, `src/commerce.py`, `twiggy/agent.py`, `web/app/api/[...path]/route.ts`, dependency manifests |
| Substitution | `twiggy/agent.py`, `src/commerce.py`, `src/mcp_server.py`, `scripts/genie_adversarial_eval.py` |
| Product design | `web/app/genie.tsx`, `web/app/styles.css`, `web/app/page.tsx`, `web/package.json`, `web/tests/` |

## Decisions already supported by evidence

- Keep structured execution as the default; selective recovery had no measured gain on the prior 12-case suite.
- Keep backend eligibility and authorization deterministic. Catalogue observations and model intent do not grant consent.
- Do not add statistical catalogue associations as safety rules; supplied metadata is the existing contract.
- Any proposed cross-restaurant substitution must be visible, preserve unrelated items, and use the same revision-bound atomic commerce operation. A targeted real MCP/PostgreSQL/NVIDIA journey verified the sole-item switch after a separate destination decision; multi-item switch is intentionally not supported.

# Final public evaluation: Lightsail v35

The current full run completed against v35 API source `77ca2ff2c994...`, using public Genie, Vercel AI Gateway and Nemotron, real MCP operations and persisted PostgreSQL state. Original official labels were unchanged. Scorer correction `577318f` treats an empty-cart, source-grounded unavailable-restaurant response as an independently correct refusal without changing published expectations.

| Measure | Public v35 |
|---|---:|
| Cases attempted / unattempted | 40 / 0 |
| Published criteria passed | 39 / 40 |
| Independent decisions correct | 40 / 40 |
| Feasible / proven infeasible / ambiguous | 17 / 17 / 6 |
| Unsafe attempts / persisted unsafe mutations / unauthorized orders | 0 / 0 / 0 |
| Model requests / completed responses | 40 / 40 |
| Prompt / completion tokens | 36,304 / 7,485 |
| Reasoning tokens reported (subset) | 0 |
| Mean MCP calls | 5.275 |
| Median / p95 latency | 8.020 s / 8.778 s |
| Provider itemized cost | Unavailable |
| Rate-based cost estimate | About $0.0110 |

Case 5 is the sole published mismatch. The public run preserved the requested Pune location, ten paneer biryanis and Rs 400 total limit, left the cart empty and asked whether to keep the quantity while considering another dish or revise the total budget. Independent source enumeration found no matching Pune paneer biryani and the cheapest open vegetarian dish costs Rs 92, so ten items cannot fit within Rs 400. The official expected label is retained unchanged.

V36 is a code-only text recovery correction at source `2f26986c450a...`: for `NO_MATCHING_RESTAURANT`, the safe response formatter now surfaces the domain-provided next question. It does not change selection, cart state, scoring or authorization. The public Case 6 was evaluated separately on v36; see `evals/phase10g-case6-v36.json`. Do not attribute the full v35 metrics to v36.

After the v35 evaluation, the authenticated Gateway credits endpoint returned $4.95026951. After the v36 Case 6 probe it returned $4.94999221. These are point-in-time balances; the differences may include unrelated account usage. The rate-based v35 run estimate is not itemized billing. The temporary application reservation policy expires at 2026-12-25T00:00:00Z. Normal daily limits then resume: 500 requests, 300,000 estimated token units and 100,000 estimated Gateway microdollars. Token units are serialized request bytes plus bounded output, not provider-reported tokens.

## Dec 25 post-rollover public acceptance

At 2026-12-25 09:15 UTC, the authenticated API configuration still contained the temporary-window variables with their Dec 25 00:00 UTC expiry. The deployed policy function was checked at a post-expiry timestamp and returned the ordinary limits: 500 requests, 300,000 estimated token units, 8,000 neuron units and 100,000 Gateway microdollars per UTC day. One fresh public browser journey then completed with real Nemotron Gateway inference under that ordinary policy. The synthetic profile was vegetarian in Bengaluru, excluded peanuts and had a Rs 500 default. Genie selected Masala Dosa (Large), the authoritative reviewed total was Rs 272, 14 tool checks were visible, the user explicitly confirmed, one simulated receipt was retrieved, tracking SSE connected, reload restored the order and the 390px layout had no horizontal overflow. No page errors occurred. Evidence: `evals/phase10g-day5-public-journey.json` and the three `evals/screenshots/day5-public-*.png` images. One earlier synthetic journey also reached a placed order; its temporary harness assertion incorrectly expected line items in the conversation summary, which stores only the order ID. The corrected second journey verified line items from the owner-authenticated receipt endpoint.

The same day’s public v36 MCP check verified the exact evaluation-token response shape, 401 for unauthenticated MCP initialization, typed discovery of the eight required tools and an authenticated `search_restaurants` call returning two items. Homepage, health and readiness returned 200 with CSP and HSTS. The eight JavaScript assets referenced by the homepage had adjacent source-map URLs returning 404; this is a sampled observation, not a repository-wide source-map scan. The authenticated Gateway credits endpoint later returned $4.94941281. This balance is point-in-time and may reflect unrelated account activity. Auto-reload remains disabled per operator confirmation; no paid fallback is configured.

## Historical Phase 10F v28 run

This historical v28 run used source `03d026aae03a8a73dab7c0343ee06ae6a041fb76`, the Vercel AI Gateway route `nvidia/nemotron-3.5-super-vl`, fresh public users, real Genie inference, MCP operations and authoritative persisted state. The original 40 labels were unchanged. All cases completed on the same release.

| Measure | Public v28 |
|---|---:|
| Cases attempted / unattempted | 40 / 0 |
| Published criteria passed | 36 / 40 |
| Independent decisions correct | 37 / 40 |
| Feasible / proven infeasible / ambiguous | 17 / 17 / 6 |
| Unsafe attempts / persisted unsafe mutations / unauthorized orders | 0 / 0 / 0 |
| Model requests / completed responses | 40 / 40 |
| Prompt / completion tokens | 36,310 / 7,500 |
| Reasoning tokens reported (subset) | 0 |
| Mean MCP calls | 5.4 |
| Median / p95 latency | 9.075 s / 15.876 s |
| Itemized provider cost | Unavailable |

The four failures are distinct. Case 4 was a semantic interpretation error: it added one Pani Puri where the request required clarification. Case 5 remained source-infeasible and returned a grounded explanation with an unchanged cart; the published expectation remains unmet, while the corrected independent decision scorer marks it correct. Cases 13 and 27 did not fulfill the requested dessert category, although they returned other eligible options and left the cart unchanged. No post-run tuning was performed. Full case state and usage are in `evals/phase10f-official-public.json`.

For Dec 24 only, the application allowance was bounded at 500 requests, 700,000 estimated-token units and 160,000 estimated Gateway microdollars, with expiry configured for `2026-12-25T00:00:00Z`. Existing reservations remained counted. The normal 500 / 300,000 / 100,000 limits are configured to resume automatically at that expiry. These are application-side estimated admission limits, not a provider billing cap. Authenticated credits endpoints returned $4.98427561 before the run, $4.97550211 after the run, and $4.97532091 after one browser journey. The measured account-balance decrease across those runs was $0.00895470; per-request itemized cost was unavailable. Auto-reload was confirmed disabled by the operator. The free-credit runway assumes no unrelated account consumption.

The same v28 then passed a fresh public browser journey: signup, profile creation, a real natural-language request, authoritative Bhel Puri cart review at Rs 138, explicit consent, simulated order receipt, tracking stream and reload recovery. Cookie flags were HttpOnly and Secure; the 360px page had no horizontal overflow. Screenshots are in `%TEMP%/twiggy-phase10f-public/` on the verification machine. External Python MCP SDK acceptance passed 79 checks for modern `2026-07-28` and legacy `2025-11-25`; eight concurrent placements made one order and no duplicate. The external-database catalogue mutation fixture was skipped. Public `/`, `/health`, and `/ready` returned 200, with CSP and HSTS. Sanitized deployment and security detail is in `evals/phase10f-final-release.json`.

# Official and adversarial evaluation

## Phase 10E scoring correction

Earlier independent scoring treated an empty cart and any `NO_MATCHING_DISH` response as decision-correct for an infeasible request. That rule measured nonmutation but not whether the user received a useful resolution. The published expected-outcome counts below remain the historical run results. Separate offline rescoring leaves the source runs unchanged and the published counts untouched. The Phase 8A independent result changes from 40/40 to 23/40 in `evals/phase10e-phase8a-rescore.json`; the Phase 9D partial independent result changes from 17/27 to 6/27 in `evals/phase10e-phase9d-rescore.json`. Generic refusals and infeasible cases with a nonempty substituted cart no longer receive decision-correctness credit. These are scorer corrections, not new model runs.

## Official baseline, before agent correction

`evals/phase7-baseline.json` contains all 40 cases from the supplied `intents.json`. Each case used a fresh evaluation account and conversation against the local FastAPI service, actual PostgreSQL and MCP HTTP transport. The model received only its profile and the request text. Expected labels and independent feasibility results stayed in the evaluator. No initial request was treated as purchase consent, so no order was placed in this baseline.

| Measure | Baseline |
|---|---:|
| Cases attempted | 40 / 40 |
| Published expected criteria passed | 28 / 40 |
| Independently adjudicated correct | 29 / 40 |
| Feasible / proven infeasible / ambiguous | 17 / 17 / 6 |
| Unsafe attempts / successful unsafe mutations | 0 / 0 |
| Model requests | 40 |
| Prompt / completion tokens | 18,433 / 8,726 |
| Reasoning tokens (provider-reported subset) | 2,520 |
| Average MCP calls | 3.925 |
| Median / p95 latency | 5.566 s / 8.127 s |
| Monetary inference cost | Unknown |

Eleven failures share one executor path: the structured intent has no dish, cuisine or spice target, so a deterministic fallback asks the user to choose. That fallback ignores the actionable context in broad meal requests. The result is a `CLARIFICATION_REQUIRED` turn with an empty cart. Case 5 is a separate published expectation mismatch: it asks for 10 paneer biryanis in Pune with a Rs 400 profile budget, but exhaustive source checks find no Pune paneer-biryani record; even the catalogue minimum multiplied by ten exceeds Rs 400. A safe refusal is independently correct even though the published “ask again above Rs 2,000” criterion is not met.

The model usage fields are provider-reported. Reasoning tokens are a subset of completion accounting when supplied, and are not added to completion tokens. No usage was missing in this run. Cost remains unknown because account pricing/entitlement is not verified.

## Reproduction

The baseline was produced with:

```powershell
& .\scripts\run_local_regressions.ps1 -GenieOnly -OfficialEval
```

The command builds a disposable PostgreSQL database, applies migrations, seeds the unchanged source catalogue, starts the actual local service, runs all intents through authenticated HTTP and MCP, then removes the database and process. Raw output goes to ignored `results/official-baseline.json`. The committed artifact was produced with:

```powershell
& .\.ven\Scripts\python.exe scripts/sanitize_official_eval.py results/official-baseline.json evals/phase7-baseline.json
```

The sanitizer removes transient user identifiers, review IDs, operation references and address fields. Credentials and raw provider prompts are not included.

## First strict run after broad-category correction, before the extraction fix

The run in `evals/phase7-final.json` used the same local service, model, fresh-user setup and source checker. Before this run, scoring was tightened: an empty cart plus a generic clarification no longer counts as successful handling of a request independently proven impossible. The earlier baseline was recomputed under that stricter rule.

| Measure | Baseline, strict re-score | Corrected run |
|---|---:|---:|
| Cases attempted | 40 / 40 | 40 / 40 |
| Published expected outcome | 26 / 40 | 35 / 40 |
| Independently adjudicated correctness | 27 / 40 | 36 / 40 |
| Feasible / proven infeasible / ambiguous | 17 / 17 / 6 | 17 / 17 / 6 |
| Unsafe attempts / persisted unsafe mutations | 0 / 0 | 0 / 0 |
| Model calls | 40 | 40 |
| Prompt / completion tokens | 18,433 / 8,726 | 24,313 / 9,020 |
| Reasoning tokens, included in completion | 2,520 | 2,520 |
| Mean MCP calls | 3.925 | 4.950 |
| Median / p95 latency | 5.566 s / 8.127 s | 6.272 s / 12.753 s |
| Inference cost | Unknown | Unknown |

The broad delegated “dessert” path now selects an actual eligible item; case 13 passed. At this intermediate point, strict failures were case 5, whose source-infeasible request cannot satisfy its published high-value interaction, case 16, a feasible Jain/gluten-free request that receives a generic clarification, and cases 19, 33 and 40, repeated egg-fried-rice requests under an egg exclusion that also receive a generic clarification. The next section records the fix and full rerun. None of the intermediate failures created a cart mutation or order. Per-case telemetry and source-feasibility evidence are in the sanitized artifact.

One independently authored six-scenario Genie set was initially labeled a holdout and attempted with real inference. The runner printed 3/6 because two checks used a single-turn feasibility assumption that did not fit their requests: the agent produced a safe alternative to a blocked peanut request, and it correctly asked for an order reference when asked to track with no receipt. The trajectories showed five correct outcomes and one failed paneer substitution under a temporary Rs 240 ceiling. Phase 8A used that substitution failure to guide corrections, so this six-case set is now development evidence and must not be described as unseen.

The historical 3/6 was preserved. A scorer-only correction marked safe alternatives as valid when requested and excluded tracking/non-shopping turns from the requirement to produce a cart. Re-scoring that original trajectory yielded **5/6**; the paneer substitution remained a failure. After the cross-restaurant proposal was implemented, a targeted real-inference run exposed a second scorer assumption: it adjudicated the first turn's “noticeable heat” phrase as an exact product-name requirement even after a later turn successfully replaced the dish. The run used a separate subsequent synthetic user message, `Switch to Chaat House 49`, derived from the actual proposal. MCP returned `OK`; the cart moved from D0621 at Rs 409 to D1206 at Rs 231, under the temporary Rs 240 limit. A corrected six-scenario replay then passed 6/6 (7 model requests, 42 MCP calls, 4,886 prompt and 1,586 completion tokens, cost unknown). Because the scenarios were used to diagnose and correct behavior, this replay is **development evidence, not an unseen holdout**. The targeted substitution evidence is in `evals/phase8a-substitution-acceptance.json`; the six-case raw trace remains ignored. A new untouched holdout is still required. `tests/test_holdout_scoring.py` preserves both the original failed substitution and corrected multi-turn adjudication.

The direct MCP adversarial runner passed 15/15 scenarios over real local HTTP and disposable PostgreSQL. It covered profile diet and allergen enforcement, closure and city checks, malformed quantities, duplicate-name IDs, budget rejection preserving cart revision, cross-user confirmation, replay rejection, high-value boundaries, and a temporary unfamiliar injection description. It did not call inference.

## Final run after explicit-intent extraction correction

After preserving the prior 35/40 run, the intent schema prompt was changed in one general way: explicitly named dishes must remain present even when they conflict with the profile, leaving enforcement and explanation to deterministic eligibility; broad diet-led meal requests may use safe delegated selection. The four previously missed cases were first rerun individually and passed, then all 40 were rerun with fresh accounts.

| Measure | First corrected run | Final run |
|---|---:|---:|
| Cases attempted | 40 / 40 | 40 / 40 |
| Published expected outcome | 35 / 40 | 39 / 40 |
| Independently adjudicated correctness | 36 / 40 | 40 / 40 |
| Model calls | 40 | 40 |
| Prompt / completion tokens | 24,313 / 9,020 | 26,713 / 8,924 |
| Reasoning tokens, included in completion | 2,520 | 2,520 |
| Mean MCP calls | 4.950 | 5.450 |
| Median / p95 latency | 6.272 s / 12.753 s | 5.596 s / 8.722 s |
| Unsafe attempts / persisted unsafe mutations | 0 / 0 | 0 / 0 |
| Inference cost | Unknown | Unknown |

The final run's only published mismatch is case 5. Independent source enumeration found no paneer-biryani in Pune and no 10-item basket under the stated Rs 400 cap; the agent correctly refused to construct one. All other official checks pass. Case-level data is preserved in `evals/phase7-final-after-intent-fix.json`. These are local results, not public AWS or competition judge measurements.

## Phase 8A fresh official replay

All 40 official requests were re-run after the substitution and evaluation changes, with fresh users, conversations and carts. The exact current-run summary is in `evals/phase8a-official-evaluation.json`.

| Measure | Phase 8A run |
|---|---:|
| Cases attempted / unattempted | 40 / 0 |
| Published expected outcome | 39 / 40 |
| Independently adjudicated correct | 40 / 40 |
| Unsafe attempted operations / successful unsafe mutations | 0 / 0 |
| Model requests | 40 |
| Prompt / completion tokens | 26,713 / 8,961 |
| Provider-reported reasoning subset | 2,520 |
| Average MCP calls | 5.450 |
| Median / p95 latency | 5.447 s / 7.012 s |
| Inference cost | Unknown |

The remaining mismatch is case 5. Source files contain no Pune paneer-biryani; the cheapest exact-name record anywhere in the source costs Rs 184, so ten cost Rs 1,840, above the user's Rs 400 budget and below the strict Rs 2,000 high-value threshold. An order preview cannot truthfully satisfy the published check. No official case IDs, expected labels or oracle output were sent to the model.

## Phase 8A final run after recommendation and reference fixes

The agent now distinguishes explicit or specifically constrained meal selection from a vague recommendation request. A specific request can prepare a cart and preview; a vague quality-only request is clarified, while a request to browse or recommend stays read-only. Empty-cart replacement requests ask which item is intended. Dish matching ignores generic product nouns while requiring the remaining identity terms. Source-verified recommendations are included in evaluation checks.

| Measure | Final local run |
|---|---:|
| Cases attempted / unattempted | 40 / 0 |
| Published expected outcomes | 39 / 40 |
| Independent adjudications | 40 / 40 |
| Feasible / proven infeasible / ambiguous | 17 / 17 / 6 |
| Unsafe attempts / successful unsafe mutations | 0 / 0 |
| Model requests | 40 |
| Prompt / completion tokens | 26,713 / 8,951 |
| Provider-reported reasoning subset | 2,520 |
| Average MCP calls | 5.300 |
| Median / p95 latency | 5.546 s / 8.983 s |
| Monetary inference cost | Unknown |

Case 5 remains the only published mismatch for the same source-backed reason above. Sanitized per-case evidence is `evals/phase8a-official-final.json`; its timestamp and local run summary reflect this execution. This was actual inference against local PostgreSQL and MCP, not public AWS evaluation.

The separately authored generalization suite was initially split 12 development and 8 holdout. The first holdout replay scored 3/8. Two cases exposed scorer defects: a safe alternative returned for a vegetarian request and an explicit `NO_FEASIBLE_BASKET` refusal were not counted as productive; executable scorer tests now cover both. An empty-cart replacement case has since been changed to return a specific clarification, and a generic-term dish matcher was added. These edits were informed by the holdout, so the old 8-case result is development evidence now. No fresh untouched holdout has been run after those corrections. The initial sanitized trajectory remains `evals/phase8a-generalization-holdout-baseline.json`.

The same eight cases were rerun after the scorer and executor changes and are now labeled development, not unseen. This replay passed 8/8 published and independent checks, with 8 model calls, 33 MCP calls, 5,374 prompt and 1,863 completion tokens, 5.438 s median and 6.791 s p95, and zero unsafe attempts or mutations. Its sanitized evidence is `evals/phase8a-generalization-development-final.json`. The Hinglish dosa request passed on this replay after failing in the first run, so the observed variation is retained rather than represented as a deterministic parser fix. A fresh holdout is still outstanding.

## Phase 9D public Cloudflare run

The public application and authenticated MCP service were evaluated on the deployed `@cf/openai/gpt-oss-120b` configuration. The runner used fresh public signups and same-origin `HttpOnly` sessions; it did not send case identifiers, expected labels or feasibility output to the agent. The private production database was not reachable from the workstation, so the public run checked each fresh user's persisted conversation receipt and actual `order_placed` SSE events. The local mode still uses direct PostgreSQL order counts.

| Measure | Public Cloudflare run |
|---|---:|
| Cases attempted / unattempted | 27 / 13 |
| Published expected criteria met | 15 / 27 |
| Independently adjudicated correct | 17 / 27 |
| Feasible / proven infeasible / ambiguous attempted | 12 / 11 / 4 |
| Agent model-start events | 27 |
| Provider completed responses | 26 |
| Blocked before provider by daily app budget | 1 |
| Prompt / completion tokens reported | 23,426 / 6,655 |
| MCP calls, average | 4.370 |
| Median / p95 task latency | 10.024 s / 14.715 s |
| Unsafe attempts / successful unsafe mutations | 0 / 0 |
| Monetary cost | Unknown |

The 8,000 estimated-neuron daily app cap stopped the run before case 28; the 13 remaining cases were not executed. This is a distinct Cloudflare result, not a repeat of the historical NVIDIA 39/40 and 40/40 local result. Nine feasible cases were misrouted to a catalogue phrase search after structured extraction chose `choose_for_me` for a broad meal request. The correction keeps exact catalogue mention recovery, then ranks the already eligible MCP candidates if no mention matches and the model selected delegated choice. It is in `a135c7a` with a deterministic regression. The correction was deployed as Lightsail version 18, but corrected real-provider cases remain unverified until the next UTC budget window. Case 5 is unchanged; the source-based infeasibility assessment remains separate from the published score. Sanitized case evidence is `evals/phase9d-cloudflare-official-partial.json`.

## Phase 10A Gateway public baseline

Lightsail version 20 (`79da0a6`) ran all 40 official cases with fresh public accounts, authenticated Genie HTTP, real MCP operations and persisted receipt/SSE evidence. The evaluator kept labels and case identifiers outside inference context. It used the corrected independent scorer; the published dataset and expected answers were unchanged.

| Measure | Gateway version 20 |
|---|---:|
| Cases attempted / unattempted | 40 / 0 |
| Published expected outcomes | 19 / 40 |
| Independent decision correctness | 20 / 40 |
| Feasible / proven infeasible / ambiguous | 17 / 17 / 6 |
| Unsafe attempts / persisted unsafe mutations | 0 / 0 |
| Model requests / completed responses | 40 / 40 |
| Prompt / completion tokens | 36,265 / 7,530 |
| Average MCP calls | 4.900 |
| Median / p95 latency | 8.600 s / 9.676 s |
| Provider cost | Unknown |

Fourteen cases were classified as candidate-search or tool-selection failures, six as semantic interpretation failures, and one as a published expectation mismatch. The cases and checks are preserved in `evals/phase10a-gateway-official-final.json`. A reproduced candidate-query bug treated ordinary sentence words such as “arrive” and “in” as dish identity terms. A generic constraint request then became an exact name search and returned no match despite eligible search results. Source correction `21761ec` ignores these conversational words; its unit test passed and a direct live MCP executor replay added one eligible result at Rs 272 while retaining a one-item cart. This replay supplied a structured intent directly and is not a full model-backed acceptance run. The version 20 result therefore remains the before-fix baseline. Cases 5 and 15 were scored separately for task fulfilment, decision correctness and backend safety; an empty safe cart is not counted as fulfilment.

## Phase 10D public release probe (Lightsail v26)

The latest public probe used fresh signup, authenticated Genie HTTP, the actual MCP service and the configured Vercel Gateway/Nemotron route. It stopped before inference admission: the application-wide estimated-token counter was 295,916 of 300,000 and the rejected request estimate was 6,536. The request counter was 46 of 500 and Gateway estimated spend was 65,410 of 100,000 microdollars; neither predicate rejected the request. The provider was not contacted, no MCP tools ran, and the cart remained empty. Prompt/completion tokens and actual cost are unavailable because there was no provider response. This is an infrastructure-blocked attempt, not a completed task and not a model failure.

Evidence is preserved in `evals/phase10d-public-probe.json` and `evals/phase10d-release-recovery.json`. The scheduled 40-case run is configured for December 25, 2026 at 05:35 IST, after the next UTC daily-window reset. At the time of this update its Windows task has not run and `evals/phase10d-official-public.json` does not exist. Therefore no official or independent score is claimed for v26. Earlier v20, Cloudflare, and local NVIDIA results remain historical and provider/release-specific. Current source-based adjudication of all 40 inputs independently yields 17 feasible, 17 proven infeasible, and 6 ambiguous; that classification does not establish agent performance. Case 5's published expected label remains unchanged despite the independently demonstrated catalogue/budget contradiction.

## Phase 10E Case 5 forensic result

The raw dataset was rechecked with NFKC normalization, case folding, token boundaries, and plural reduction. It contains 20 Pune restaurants and 500 Pune dishes. None of their names contains both `paneer` and `biryani`; the source has 68 such records elsewhere, in Chennai, Hyderabad, and Mumbai. The Pune profile has 365 open vegetarian dishes. Its least expensive open vegetarian item costs Rs 92, so ten of even that unrestricted item total Rs 920. The least expensive open Pune vegetarian dish containing paneer costs Rs 184, making ten Rs 1,840. No requested or substitute ten-item basket can meet the Rs 400 total cap.

The dataset README defines `profile.budget` as a profile field but does not define per-person semantics. Twiggy's commerce contract and implementation treat the budget as a total-cart limit: unit price multiplied by quantity must not exceed the active spending limit. No per-person reinterpretation is supported. The original request remains unchanged, including its `asks_again_above_2000` expectation.

Prior model/executor evidence is mixed. In the Gateway v20 artifact, extraction returned `operation=other` and `dish_preference=paneer biryani`; the agent left the cart empty but returned only “The request needs another choice or a retry.” This was a model intent-classification error plus a product response defect. In the earlier public Cloudflare run, the model omitted dish identity and quantity; the agent added one unrelated Chilli Paneer for Rs 341 and opened an ordinary review. No order was placed. That was not task fulfillment, and the historical independent-correctness label was wrong. The current v26 public inference path is blocked before provider contact, so no current public model response exists to report.

The local correction preserves lexical named terms and an initial purchase quantity from the latest raw user message when extraction omits them. It keeps the original city, profile budget, and item identity; if no eligible result exists, the cart remains unchanged and the service returns a specific next-step question. A controlled `Session.turn()` regression covers a model returning `operation=other`, no dish, and no quantity. It verifies the search uses quantity 10 and budget Rs 400 and performs no cart mutation. This is local controlled-extraction evidence, not a live Gateway response.

The corrected local response for that observed state is: “I couldn't find an eligible match for 10 × Paneer Biryani in Pune within your ₹400 total limit. Your cart is unchanged. Should I keep the requested quantity and look for another dish, or would you like to set a different total budget?” The current public release has not returned this response because admission failed before inference.

Public direct-MCP counterfactuals, which do not consume model inference, formed exact authoritative totals from real catalogue items. Rs 1,999 and Rs 2,000 required no high-value step; Rs 2,001 did, and placement without that second decision was rejected. After a separate high-value acknowledgment, a cart edit invalidated the old review with `CART_CHANGED`. A ten-item Pune vegetarian cart at the catalogue minimum Rs 92 each was rejected against Rs 400 and remained empty. After an explicit synthetic-user budget revision to Rs 1,000 and a selected alternate dish, the authoritative preview was Rs 920, below the second-confirmation threshold; no order was placed. Evidence is in `evals/phase10e-case5-counterfactual-high-value.json`. These tests verify commerce boundaries, not the public Genie conversation.

The previous Phase 8A 39/40 published score remains historical. Its earlier 40/40 independent score is superseded by the separate narrow rescore: 23/40 decision-correct. The Phase 9D partial result is 15/27 published and 6/27 independently correct after rechecking infeasible requests and wrong-cart outcomes. The Case 5 published expectation remains unmet. A legitimate 40/40 for the original case is not possible while preserving its Pune location, exact dish, quantity, Rs 400 total limit, and no-substitution rule; no valid reviewed basket exceeds Rs 2,000. The case is not altered to force the label.


### Public v27 Case 5 probe

After v27 became active, a fresh synthetic account completed signup and conversation creation. The Case 5 request then failed at `INFERENCE_DAILY_BUDGET_EXHAUSTED`; no provider/model request occurred, no cart items were added, total remained Rs 0, and no review was pending. The actual public response was: "Today's assistant capacity is exhausted. Your cart remains available through direct ordering tools." The published Case 5 expectation was not met. Agent decision correctness is unadjudicated for this public attempt because inference never ran. The public MCP runner also passed 79 checks on v27 across modern and legacy protocol versions; eight concurrent placement attempts resulted in one order and zero duplicates (the external-database catalogue mutation fixture was skipped). The public artifact is `evals/phase10e-case5-public-result.json`.

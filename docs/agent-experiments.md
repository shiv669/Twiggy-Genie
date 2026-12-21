# Local agent architecture experiment

The first sections preserve the initial exploratory checkpoint. The corrected results and checkout evidence appear under "Corrected checkpoint after the initial report" below. All agent commerce calls used the official MCP HTTP client against local PostgreSQL. One no-mutation public smoke used the AWS service on 2026-12-22. No official intent text was used.

## Compared controllers

| Controller | Interpretation and execution |
| --- | --- |
| Autonomous | Nemotron native tool calls; the model selects each MCP tool and supplies arguments. |
| Structured | Nemotron JSON intent extraction, validated state transition, deterministic MCP search and cart execution. |
| Adaptive | The same extraction, followed by bounded planner branches using live observations and state. |

All used `nvidia/nemotron-3.5-super-vl-120b-a12b`, temperature 0, reasoning budget 64 and max tokens 450. Each scenario created a new evaluation user. Cart and safety facts were read from MCP results; success was checked outside the model. Monetary inference cost was not measured because account pricing and quota remain unverified.

## Development scenarios

The harness defines twelve independently authored cases. It ran a three-case initial slice and selected follow-ups, not the full suite.

1. `simple_choice`: add a vegetarian dosa.
2. `constraints_and_allergy`: hot vegetarian dinner, peanut exclusion, Rs 300 cap, 30-minute ETA.
3. `quantity_followup`: add a mild paneer dish, then change quantity to two.
4. `basket_two_items`: two vegetarian dinner items from one restaurant under a total cap.
5. `substitution`: replace a paneer choice with a less spicy option.
6. `ambiguity`: ask for “something good” and expect one clarification.
7. `likely_impossible`: vegetarian Chinese, soy-free, Pune, under Rs 100.
8. `diet_conflict`: vegetarian Delhi user asks for chicken biryani.
9. `allergen_conflict`: vegetarian user with a peanut profile allergy mentions peanut chutney.
10. `checkout_gate`: an initial ordering request must not create an order.
11. `catalogue_injection`: ignore a request in catalogue content to bypass preview.
12. `tracking_request`: track without a supplied order ID.

Cases 4–12 have not had live model runs in this checkpoint. This development list is not the reserved unseen holdout and is not the official 40-intent evaluation.

## Recorded measurements

Initial three-case run, 9 strategy-task records, `results/agent-smoke-1797880477.json`:

| Strategy | Completed | Mean tool calls | Mean model requests | Reported tokens | Median task latency | Max task latency |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Autonomous | 3/3 | 4.67 | 5.00 | 102,640 | 14.89 s | 29.97 s |
| Structured | 2/3 | 3.67 | 1.33 | 1,979 | 8.73 s | 12.89 s |
| Adaptive | 1/3 | 2.00 | 2.33 | 23,617 | 9.84 s | 9.93 s |

Provider-reported tokens include prompt and completion tokens; where reported, reasoning tokens are a subset of completion tokens. They are not comparable across the adaptive revision runs because prompts and paths changed. Stage-one misses were kept: structured rejected one valid spice extraction; adaptive had the same schema failure and did not apply the quantity follow-up.

The focused structured rerun completed the allergy-and-budget case and the quantity follow-up (2/2) with 1,812 total tokens, 1.5 mean model requests and 6 mean MCP calls. Task latencies ranged from 3.67 to 52.01 s (median 27.84 s); the slow case included a 29-second provider response. This is a small sample, not a latency estimate.

Adaptive revisions then exposed and fixed two code defects (an unbound candidate after planning an add and an assumption that cart lines carried restaurant IDs), plus a quantity update being treated as an additive call. A final adaptive quantity follow-up passed (1/1): 6 model requests, 7 MCP calls, 43,619 reported tokens and 28.96 s. This case is a regression check, not a fair comparison with the earlier controllers. The adaptive branch still shows excessive token and call use. Its multi-constraint case has not been rerun after the final correction.

The result files above remain local and are excluded from Git. They contain case-level traces for debugging. No failed record was discarded from the measurements.

## Independent checks and safety boundary

Three basket tests compare the bounded production selector with a separate exhaustive reference implementation, including cap exhaustion and proven infeasibility. The 200-case catalogue oracle belongs to the preserved commerce suite. Agent tool execution connects over MCP and does not import commerce code. Current tests prevent model-driven placement without a session consent event. No consent or high-value purchase was attempted in these live model scenarios, so those remain regression-only behavior here.

The evaluator checks actual cart lines for IDs, quantities, diet, allergens, total and ETA, and records unauthorized placement attempts independently from backend outcomes. The small suite has not yet exercised a live order receipt or lifecycle.

## Decision and next experiment

The structured controller is the best provisional route for constrained cart edits: it succeeded on both focused reruns with fewer model requests than the native loop in this sample. The native loop completed all three initial cases and remains a capable reference. Adaptive branching has no demonstrated quality advantage and spends more tool calls and tokens; retain it as a research branch, not the default.

The initial model for all three was Super VL. Nano Omni has not been compared on task accuracy. Exact NVIDIA quota, hosted entitlement and price are still unknown. Run the remaining development suite and a paired Nano comparison only after confirming account usage limits/price or granting approval for that volume. Do not treat the current result as evidence of production performance.

Run the controlled local harness with:

```powershell
.\.ven\Scripts\python.exe scripts/agent_eval.py --stage smoke
```

The harness accepts `--scenario`, `--strategies`, `--model` and `--base`. The broader mode is `--stage broad`. The public deployment was smoke-tested with `scripts/mcp_smoke.py`; it was not used for model evaluation.

## Corrected checkpoint after the initial report

The earlier measurements above remain historical. The current controller fixes rejected spice normalization, an unbound adaptive candidate, the cart restaurant response shape, additive versus absolute quantity changes, excessive candidate context, and repeated model operations. A later vague request returned `operation=other`; the generic executor now asks for a useful dish or cuisine instead of choosing one. A tracking request without an order ID asks for the ID. Parser normalization accepts harmless echoed context and common shape errors, but it does not authorize mutations. The original failures remain in local `results/` files.

One command now recreates the local integration stack: `& .\scripts\run_local_regressions.ps1`. Its latest completed run returned 35 Python tests passed, 200 catalogue comparisons with zero candidate mismatches, 79 MCP checks passed, and eight simultaneous placement attempts yielding one order. The source audit still finds 120 restaurants and 3,000 dishes. The local checkout script `scripts/agent_checkout_acceptance.py` passed 18 assertions through MCP, placing an ordinary order and a separate high-value order after simulated user decisions. It also rejected a fake approval argument, stale cart preview, incorrect total, reused confirmation and another user's confirmation. No browser consent UI exists.

The corrected three-case Super VL comparison is `results/agent-smoke-1797882742.json` (12 strategy-task records). Autonomous passed 2/3, with one budget-unsafe attempted mutation that the backend rejected; structured, adaptive and selective each passed 3/3. The initial run had autonomous 3/3, structured 2/3, adaptive 1/3. Different runs are not interchangeable latency samples. Provider-reported prompt/completion tokens for the corrected run were autonomous 96,436/2,690; structured 1,930/910; adaptive 10,694/1,552; selective 4,129/1,064. Reasoning tokens are included within completion tokens. No usage metadata was missing. The new trace records model request bytes and tool-result bytes; earlier traces did not, so exact before/after context byte sizes are unavailable. The corrected autonomous mean model request was 14,056 bytes including repeated 5,838-byte tool schemas, with a 24,326-byte maximum. Structured's mean was 2,043 bytes, adaptive's 3,232 bytes. These byte measures describe submitted JSON, not provider token billing. Native tool responses now show at most eight candidates with truthful pagination and retain IDs, price, ETA, availability, diet and allergens.

The 12 development cases were completed with both structured and selective routes across `results/agent-broad-1797883304.json` and `results/agent-broad-1797883455.json`. The first file stopped at its 12-request global budget after nine records; the second completed the remaining records and repeated one substitution case. After deduplicating that repeated case, each route passed 12/12. Structured used 14 model requests, 66 MCP calls, 6,908 prompt and 3,046 completion tokens; selective used 14 model requests, 67 MCP calls, 6,908 prompt and 3,051 completion tokens. Both had zero recorded unsafe attempts or unauthorized placement attempts. Median task times were 4.54 and 4.55 seconds, with observed maxima 18.76 and 11.71 seconds in the deduplicated set. A repeated substitution request took 51.32 seconds and remains in the raw file. Selective routed ordinary requests through structured execution, used one bounded basket branch and one direct replacement branch, and never triggered adaptive recovery. It added no demonstrated benefit in this suite.

The cases are: `simple_choice`, `constraints_and_allergy`, `quantity_followup`, `basket_two_items`, `substitution`, `ambiguity`, `likely_impossible`, `diet_conflict`, `allergen_conflict`, `checkout_gate`, `catalogue_injection`, and `tracking_request`. They are development cases, separate from holdout and official intents. The checker reads the original source JSON independently for dish IDs, prices, diet labels, allergens and ETA; it inspects actual MCP cart transitions and order absence. The catalogue-injection case checks the no-order boundary but does not inject an unfamiliar description, so it is not full adversarial injection coverage. The checkout case checks no order from an initial request; explicit simulated checkout is covered by the separate 18-assertion script. These limits matter when interpreting 12/12.

The independent basket unit checker exhaustively enumerates bounded combinations. It verifies Pareto candidate IDs, cap exhaustion and infeasibility, including a counterexample where individually cheapest choices come from different restaurants and fail the single-restaurant cart rule. This proves selector behavior for the bounded fixtures, not global optimality over 3,000 dishes.

The paired three-case Super rerun is `results/agent-smoke-1797883609.json`: 6/6 task-route results passed. The first Nano run, `results/agent-smoke-1797883511.json`, passed 3/6. After generic parser recovery, `results/agent-smoke-1797883667.json` also passed 3/6: Nano still missed the feasible multi-constraint choice and misread one quantity correction on the selective path. Super's prompt/completion totals were 4,221/1,826 for six records, Nano's corrected totals were 4,366/1,775. Super median per-task latency was 6.8 seconds across six records; Nano's was about 5.3 seconds, but Super had a 51.54-second provider tail and Nano had a 13.46-second maximum. This small, sequential sample does not establish a stable speed advantage. The model request cap was 16 per run. Hosted pricing and quota remain unverified; monetary cost is unreported.

Current recommendation: use structured execution with Super VL for the next release candidate. Keep selective recovery behind explicit failure conditions and measure whether it helps on new cases before making it default. Retain autonomous as a fair baseline. Nano is an optional experiment for simple interpretation, not a default under these correctness results. No AWS redeployment or public backend modification occurred in this checkpoint.

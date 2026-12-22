# Official and adversarial evaluation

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

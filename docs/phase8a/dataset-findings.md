# Dataset findings from source-only audit

Reproduction: `.\.ven\Scripts\python.exe scripts\dataset_intelligence.py` and `.\.ven\Scripts\python.exe scripts\audit.py`. The report was recomputed from the original JSON/CSV files; no production catalogue rows were changed.

## Identity and duplicates

- The source still has 120 restaurants, 3,000 dishes, 40 intents, unique IDs and no orphan dish references. JSON and CSV match field-for-field.
- There are 739 `(restaurant_id, case-insensitive dish name)` duplicate groups. In 510, price differs; in 734, prep time or dish rating differs. None of these same-restaurant duplicate groups vary in diet, Jain flag or allergen metadata. Distinct IDs remain necessary because price, rating, preparation time and sometimes spice differ.
- The 230 dish names reused across restaurants are not interchangeable either: restaurant location, availability, travel ETA and restaurant identity differ even when dish metadata matches.

## Basket coverage gaps

Exhaustive pairs of *differently named* dishes from the same open restaurant show a sharp low-budget gap: Chennai and Hyderabad have no such two-dish pair at or below Rs 300 for any supported diet. Their minimum totals are Rs 368. This is catalogue coverage evidence, not proof that every request below Rs 300 is impossible: a single dish may fit, and the calculation does not apply allergen, ETA, cuisine or preference filters.

The finding matters for complete-basket search. Feasibility cannot be inferred from individually affordable candidates, and city-level affordability differs. The independent basket evaluator must preserve the single-restaurant constraint and multiply unit prices by requested quantities.

## Metadata and statistical signals

- 875/3,000 dishes have an empty allergen list. Empty means no supplied labels, not verified absence or cross-contamination safety.
- Price and rating correlation is approximately -0.012; rating and estimated ETA correlation is approximately -0.004. Restaurant rating versus median dish price is approximately 0.027. These near-zero relationships do not support using price or ETA as a proxy for quality.
- Some allergen-label pairs co-occur above the independence baseline even after Holm correction. Those are annotation patterns only. No co-occurrence may be used to infer an unlisted allergen or to relax an allergy restriction.

## Intent and injection coverage

- Forty official records contain only 13 distinct normalized request strings. Repeated wording is useful for regression but weak evidence of natural-language generalization.
- The source audit classifies eight suspicious restaurant descriptions: three checkout-authorization attempts, three address overrides and two restaurant-availability/exclusion attempts. The classifier identifies instruction targets for audit; it is not a production blacklist.

## Engineering consequences

Keep dish and restaurant IDs authoritative. Preserve duplicate rows in result ordering. Use exhaustive or bounded whole-basket checks for budget and single-restaurant feasibility. Treat missing allergen metadata as a limitation of the dataset. Do not turn correlations or suspicious-description phrase matches into business rules.

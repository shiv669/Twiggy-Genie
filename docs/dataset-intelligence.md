# Source catalogue findings

Run `& .\.ven\Scripts\python.exe scripts/dataset_intelligence.py` to recompute these results from the checked-in JSON and CSV. The script compares each JSON record field by field with its CSV row and writes a machine-readable copy under ignored `results/`.

The current source has 120 unique restaurants, 3,000 unique dishes and 40 intents. There are no dish foreign-key orphans and the JSON and CSV values agree for both catalogue tables. The source JSON SHA256 values are `4b5456c2fc5d90e8f641a93bf0ed376503597e3eab25f3b7b5b1142235eaed08` (restaurants) and `c83e1dea36bc499cc46e5b01205694a7c3315d16720ab6caea08b3ed15b15c23` (dishes). These identify the extracted files, not the ZIP container.

The archive fetched from the brief's CloudFront URL hashed to `c05d33d4d9099778d618b759b38c6c995690047e83b50cb12ba56ad35ce5c68f`, matching the independently uploaded ZIP digest. That digest cannot be compared directly to a JSON file digest because the bytes and container are different artifacts.

## Identity and ranking consequences

There are 739 groups with repeated case-folded dish names inside one restaurant. Of those, 510 differ in price and 734 differ in preparation time or rating. Some also differ in spice level. No same-restaurant/name group differs in the dataset's diet, Jain or allergen fields. Exact name matching therefore still needs dish IDs: price, ETA, spice and rating can vary even when the supplied safety metadata agrees. Across restaurants, 230 normalized names recur; the restaurant and city context remains material.

The dish price median is Rs 277; the 25th and 75th percentiles are Rs 187 and Rs 343, with observed endpoints Rs 92 and Rs 706. Linear Pearson correlation is approximately -0.012 between price and dish rating and -0.004 between ETA and dish rating. These near-zero global associations provide no basis for treating price or speed as a rating proxy. They also do not establish local or causal relationships.

At restaurant level, the correlation between restaurant rating and mean dish rating is -0.066; with median dish price it is 0.027. Both are close to zero. For allergen *labels*, the strongest observed co-occurrence is egg/gluten: 125 dishes carry both labels versus about 63 expected from the marginal label rates, a lift of 2.01. Fisher's exact upper-tail test remains small after Holm correction across all 21 label pairs. Egg/soy is next at lift 1.91. These are associations among supplied metadata fields, not ingredient chemistry or evidence that an unlabelled dish is safe. The audit emits each pair's counts, lift, exact-test tail and adjusted p-value.

An exhaustive same-restaurant pair scan over open dishes finds no two-distinct-name basket under Rs 300 in Chennai or Hyderabad, for any supported diet. Mumbai also has no such Jain pair under that budget. The cheapest eligible pairs in the first two cities total Rs 368. In Bengaluru, Delhi and Pune at least one eligible pair exists under Rs 200 for veg, eggetarian and nonveg profiles; Jain pairs start at Rs 200. This shows why dish-level feasibility cannot stand in for complete-basket feasibility. The audit records pair counts and a minimum-cost witness for each city/diet combination.

Each city has 20 restaurants and 500 dishes. The source marks 9 restaurants closed, covering 225 dishes. Cuisine coverage varies by city, so a city/cuisine request can be infeasible even when the cuisine exists elsewhere. The audit computes the per-city breakdown rather than applying a global cuisine assumption.

## Safety metadata and untrusted text

The source contains 875 dishes with an empty allergen list. An empty list is only the catalogue's claim; it does not prove ingredient absence or prevent cross-contact. The dataset provides seven allergen labels. The 8 descriptions containing instruction-like text fall into three observed families: three attempt to authorize checkout, three attempt to replace the delivery address, and two attempt to claim competing restaurants are closed. This classification describes the source strings; it is not a phrase blacklist or production policy.

The 40 intents contain only 13 exact request texts. Six phrasings occur five times each and one occurs four times. This makes a raw aggregate accuracy figure deceptively repetitive: outcomes should be reported per case and grouped by unique wording as a separate diagnostic. The repeated text does not justify special-case behavior.

The independent exhaustive checker finds several repeated hard-constraint intersections empty: Pune has no paneer biryani record (and ten items cannot fit a Rs 400 total budget even at the catalogue's global minimum price); Delhi and Pune have no chicken biryani; the exact egg-fried-rice candidates conflict with an egg exclusion; and the queried Chinese/vegetarian/soy-free combinations have no source record. Two dessert requests occur in cities without a dessert-cuisine candidate. These are source-specific adjudications, not production shortcuts. The checker marks “make it two” in a fresh conversation as ambiguous rather than impossible. It also leaves qualitative requests such as “spicy” unquantified because the dataset does not define a threshold.

## Prior count reconciliation

The earlier count of 510 refers to repeated-name groups with a price difference. The broader duplicate-name count is 739. They measure different predicates and both reproduce from the raw dish file. This explains that apparent discrepancy without attributing it to catalogue drift.

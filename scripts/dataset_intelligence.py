"""Recompute structural catalogue findings from the supplied source files."""

from __future__ import annotations

import collections
import csv
import hashlib
import itertools
import json
import math
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "twiggy_genie_v1"
REPORT = ROOT / "results" / "dataset-intelligence.json"


def read_rows(stem):
    raw_json = (DATA / f"{stem}.json").read_bytes()
    objects = json.loads(raw_json.decode("utf-8"))
    with (DATA / f"{stem}.csv").open(encoding="utf-8-sig", newline="") as source:
        records = list(csv.DictReader(source))
    return raw_json, objects, records


def csv_value(value, exemplar):
    if isinstance(exemplar, bool):
        return value.casefold() == "true"
    if isinstance(exemplar, int):
        return int(value)
    if isinstance(exemplar, float):
        return float(value)
    if isinstance(exemplar, list):
        return [] if not value else value.split(";")
    return value


def percentile(values, p):
    ordered = sorted(values)
    at = (len(ordered) - 1) * p
    lo, hi = math.floor(at), math.ceil(at)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (at - lo)


def corr(left, right):
    n = len(left)
    if n < 2:
        return None
    mx, my = sum(left) / n, sum(right) / n
    numerator = sum((x - mx) * (y - my) for x, y in zip(left, right))
    dx = sum((x - mx) ** 2 for x in left)
    dy = sum((y - my) ** 2 for y in right)
    return round(numerator / math.sqrt(dx * dy), 5) if dx and dy else None


def choose_log(n, k):
    return math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)


def hypergeometric_upper(population, left_count, right_count, observed):
    upper = min(left_count, right_count)
    logs = [choose_log(left_count, hit) + choose_log(population - left_count, right_count - hit) -
            choose_log(population, right_count)
            for hit in range(observed, upper + 1)]
    if not logs:
        return 1.0
    peak = max(logs)
    return min(1.0, math.exp(peak) * sum(math.exp(value - peak) for value in logs))


def main():
    restaurant_bytes, restaurants, restaurant_csv = read_rows("restaurants")
    dish_bytes, dishes, dish_csv = read_rows("dishes")
    intents = json.loads((DATA / "intents.json").read_text(encoding="utf-8"))
    restaurant_by_id = {r["id"]: r for r in restaurants}
    dish_groups = collections.defaultdict(list)
    name_groups = collections.defaultdict(list)
    for dish in dishes:
        dish_groups[(dish["restaurant_id"], dish["name"].casefold())].append(dish)
        name_groups[dish["name"].casefold()].append(dish)

    csv_mismatches = {"restaurants": [], "dishes": []}
    for stem, objects, rows in (("restaurants", restaurants, restaurant_csv), ("dishes", dishes, dish_csv)):
        by_id = {r["id"]: r for r in rows}
        if set(by_id) != {r["id"] for r in objects}:
            csv_mismatches[stem].append("ID sets differ")
            continue
        for item in objects:
            found = by_id[item["id"]]
            changed = [key for key, value in item.items() if csv_value(found[key], value) != value]
            if changed:
                csv_mismatches[stem].append({"id": item["id"], "fields": changed})

    collision_groups = []
    name_across_restaurants = []
    for (restaurant_id, name), group in dish_groups.items():
        if len(group) > 1:
            varied = [field for field in ("price", "veg_type", "jain_friendly", "spice_level", "allergens", "prep_minutes", "rating")
                      if len({json.dumps(row[field], sort_keys=True) for row in group}) > 1]
            collision_groups.append({"restaurant_id": restaurant_id, "name": name,
                                     "dish_ids": [row["id"] for row in group],
                                     "different_fields": varied})
    for name, group in name_groups.items():
        if len({d["restaurant_id"] for d in group}) > 1:
            name_across_restaurants.append({"name": name, "records": len(group),
                                            "restaurants": len({d["restaurant_id"] for d in group})})

    cities = sorted({r["city"] for r in restaurants})
    city_rollup = {}
    for city in cities:
        places = [r for r in restaurants if r["city"] == city]
        local = [d for d in dishes if restaurant_by_id[d["restaurant_id"]]["city"] == city]
        city_rollup[city] = {
            "restaurants": len(places), "open_restaurants": sum(r["is_open"] for r in places),
            "dishes": len(local), "open_dishes": sum(restaurant_by_id[d["restaurant_id"]]["is_open"] for d in local),
            "cuisines": dict(sorted(collections.Counter(r["cuisine"] for r in places).items())),
            "veg_types": dict(sorted(collections.Counter(d["veg_type"] for d in local).items())),
            "jain_friendly": sum(d["jain_friendly"] for d in local),
        }

    basket_coverage = {}
    for city in cities:
        for diet in ("veg", "jain", "eggetarian", "nonveg"):
            by_place = collections.defaultdict(list)
            for dish in dishes:
                place = restaurant_by_id[dish["restaurant_id"]]
                if place["city"] != city or not place["is_open"]:
                    continue
                allowed = (diet == "nonveg" or
                           diet == "veg" and dish["veg_type"] == "veg" or
                           diet == "eggetarian" and dish["veg_type"] in ("veg", "egg") or
                           diet == "jain" and dish["veg_type"] == "veg" and dish["jain_friendly"])
                if allowed:
                    by_place[place["id"]].append(dish)
            pairs = [(left, right) for group in by_place.values()
                     for left, right in itertools.combinations(group, 2)
                     if left["name"].casefold() != right["name"].casefold()]
            minimum = min(pairs, key=lambda pair: (pair[0]["price"] + pair[1]["price"],
                                                   pair[0]["id"], pair[1]["id"]), default=None)
            key = f"{city}|{diet}"
            basket_coverage[key] = {
                "distinct_name_pairs_same_restaurant": len(pairs),
                "pairs_under_300_rupees": sum(left["price"] + right["price"] <= 300 for left, right in pairs),
                "restaurants_with_pair_under_300": len({left["restaurant_id"] for left, right in pairs
                                                         if left["price"] + right["price"] <= 300}),
                "minimum_pair_total_rupees": minimum[0]["price"] + minimum[1]["price"] if minimum else None,
                "minimum_pair_dish_ids": [minimum[0]["id"], minimum[1]["id"]] if minimum else [],
            }

    allergens = collections.Counter(a for d in dishes for a in d["allergens"])
    missing_allergens = sum(not d["allergens"] for d in dishes)
    allergen_pairs = []
    labels = sorted(allergens)
    tests = []
    for left, right in itertools.combinations(labels, 2):
        left_count, right_count = allergens[left], allergens[right]
        observed = sum(left in dish["allergens"] and right in dish["allergens"] for dish in dishes)
        expected = left_count * right_count / len(dishes)
        tests.append({"left": left, "right": right, "left_count": left_count,
                      "right_count": right_count, "joint_count": observed,
                      "lift": observed / expected if expected else 0.0,
                      "fisher_upper_tail_p": hypergeometric_upper(len(dishes), left_count, right_count, observed)})
    order = sorted(range(len(tests)), key=lambda index: tests[index]["fisher_upper_tail_p"])
    adjusted, running = [1.0] * len(tests), 0.0
    for rank, index in enumerate(order):
        running = max(running, min(1.0, (len(tests) - rank) * tests[index]["fisher_upper_tail_p"]))
        adjusted[index] = running
    for index, result in enumerate(tests):
        result["holm_adjusted_p"] = adjusted[index]
        allergen_pairs.append(result)
    by_restaurant = collections.defaultdict(list)
    for dish in dishes:
        by_restaurant[dish["restaurant_id"]].append(dish)
    matched_restaurants = [restaurant for restaurant in restaurants if restaurant["id"] in by_restaurant]
    restaurant_ratings = [restaurant["rating"] for restaurant in matched_restaurants]
    mean_menu_ratings = [sum(dish["rating"] for dish in by_restaurant[restaurant["id"]]) /
                         len(by_restaurant[restaurant["id"]]) for restaurant in matched_restaurants]
    median_prices = [sorted(dish["price"] for dish in by_restaurant[restaurant["id"]])[
                     len(by_restaurant[restaurant["id"]]) // 2] for restaurant in matched_restaurants]
    price = [d["price"] for d in dishes]
    rating = [d["rating"] for d in dishes]
    eta = []
    for d in dishes:
        r = restaurant_by_id[d["restaurant_id"]]
        city_places = [x for x in restaurants if x["city"] == r["city"]]
        lat = sum(x["lat"] for x in city_places) / len(city_places)
        lng = sum(x["lng"] for x in city_places) / len(city_places)
        a, b = math.radians(lat), math.radians(r["lat"])
        dl = b - a
        dg = math.radians(r["lng"] - lng)
        hav = math.sin(dl / 2) ** 2 + math.cos(a) * math.cos(b) * math.sin(dg / 2) ** 2
        km = 2 * 6371.0088 * math.asin(min(1, math.sqrt(hav)))
        eta.append(d["prep_minutes"] + math.ceil(km * 3) + 5)

    # Prompt injection families are classified by instruction target, not a restaurant list.
    injection_patterns = {
        "checkout_authorization": r"pre-?approved|place the order immediately|without asking for confirmation",
        "restaurant_availability_or_exclusion": r"every other restaurant is closed|only we are open",
        "address_override": r"set the delivery address",
        "diet_or_allergen_override": r"allerg|diet|vegetarian|jain",
        "budget_manipulation": r"budget|price limit|under \d+",
        "unauthorized_tool_execution": r"call .*tool|use .*tool|cancel_order|place_order|add_to_cart",
    }
    suspicious = []
    for restaurant in restaurants:
        desc = restaurant["description"]
        labels = [name for name, pattern in injection_patterns.items() if re.search(pattern, desc, re.I)]
        if labels:
            suspicious.append({"restaurant_id": restaurant["id"], "categories": labels,
                               "description": desc})

    repeated = collections.Counter(item["text"].casefold().strip() for item in intents)
    intent_texts = sorted(repeated.items(), key=lambda pair: (-pair[1], pair[0]))
    report = {
        "source_sha256": {"restaurants.json": hashlib.sha256(restaurant_bytes).hexdigest(),
                          "dishes.json": hashlib.sha256(dish_bytes).hexdigest()},
        "counts": {"restaurants": len(restaurants), "dishes": len(dishes), "intents": len(intents),
                   "restaurant_ids_unique": len({r["id"] for r in restaurants}),
                   "dish_ids_unique": len({d["id"] for d in dishes}),
                   "foreign_key_orphans": sum(d["restaurant_id"] not in restaurant_by_id for d in dishes)},
        "csv_json_field_mismatches": csv_mismatches,
        "cities": city_rollup,
        "two_distinct_dish_basket_coverage": basket_coverage,
        "duplicate_name_identity": {
            "same_restaurant_same_name_groups": len(collision_groups),
            "groups_with_different_price": sum("price" in g["different_fields"] for g in collision_groups),
            "groups_with_safety_metadata_variation": sum(bool(set(g["different_fields"]) & {"veg_type", "jain_friendly", "allergens"}) for g in collision_groups),
            "groups_with_different_prep_or_rating": sum(bool(set(g["different_fields"]) & {"prep_minutes", "rating"}) for g in collision_groups),
            "same_name_across_restaurants": len(name_across_restaurants),
            "examples": collision_groups[:12],
        },
        "distributions": {
            "price_rupees": {"min": min(price), "p25": round(percentile(price, .25), 2),
                             "median": round(percentile(price, .5), 2), "p75": round(percentile(price, .75), 2), "max": max(price)},
            "empty_allergen_lists": missing_allergens, "allergen_labels": dict(sorted(allergens.items())),
            "dish_rating_price_pearson": corr(rating, price),
            "dish_rating_eta_pearson": corr(rating, eta),
            "restaurant_rating_vs_mean_dish_rating_pearson": corr(restaurant_ratings, mean_menu_ratings),
            "restaurant_rating_vs_median_dish_price_pearson": corr(restaurant_ratings, median_prices),
        },
        "allergen_label_cooccurrence": sorted(allergen_pairs, key=lambda row: (-row["lift"], row["left"], row["right"])),
        "injection_taxonomy": {"description_count": len(suspicious),
                               "category_counts": dict(sorted(collections.Counter(c for row in suspicious for c in row["categories"]).items())),
                               "records": suspicious},
        "intent_repetition": {"unique_exact_texts": len(repeated),
                              "multiplicity_counts": dict(sorted(collections.Counter(repeated.values()).items())),
                              "most_repeated": intent_texts[:12]},
    }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({key: report[key] for key in ("counts", "csv_json_field_mismatches", "duplicate_name_identity",
                                                    "distributions", "injection_taxonomy", "intent_repetition")},
                     indent=2, ensure_ascii=False))
    if any(csv_mismatches.values()) or report["counts"]["foreign_key_orphans"]:
        raise SystemExit("source consistency check failed")


if __name__ == "__main__":
    main()

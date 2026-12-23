"""Independent exhaustive feasibility adjudication over raw source catalogue rows."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "twiggy_genie_v1"
RESTAURANTS = json.loads((DATA / "restaurants.json").read_text(encoding="utf-8"))
DISHES = json.loads((DATA / "dishes.json").read_text(encoding="utf-8"))
INTENTS = json.loads((DATA / "intents.json").read_text(encoding="utf-8"))
BY_RESTAURANT = {row["id"]: row for row in RESTAURANTS}
CUISINES = sorted({row["cuisine"].casefold() for row in RESTAURANTS})
CATALOGUE_WORDS = {word.casefold() for row in DISHES for word in re.findall(r"[A-Za-z]+", row["name"])}
STOP_WORDS = set("a an the me i am my get order something nice whatever they recommend for two "
                 "one under over rupee rupees minutes minute arrives within that please from food "
                 "lunch dinner office light spicy hot mild jain vegetarian veg nonveg no without "
                 "allergic to and in it make is be find want have this change it curry special "
                 "regular combo large mein me ek dhoondo rupaye se kam bilkul nahi".split())
ALLERGEN_ALIASES = {"tree nut": "tree_nut", "tree nuts": "tree_nut", "peanuts": "peanut",
                    "milk": "dairy", "prawn": "shellfish", "prawns": "shellfish"}


def normalize_words(text):
    words = [word.casefold() for word in re.findall(r"[A-Za-z]+", text)]
    return [word[:-1] if len(word) > 4 and word.endswith("s") else word for word in words]


def distance_km(lat_a, lon_a, lat_b, lon_b):
    a, b = math.radians(lat_a), math.radians(lat_b)
    dl, dg = b - a, math.radians(lon_b - lon_a)
    haversine = math.sin(dl / 2) ** 2 + math.cos(a) * math.cos(b) * math.sin(dg / 2) ** 2
    return 2 * 6371.0088 * math.asin(min(1, math.sqrt(haversine)))


def eta_minutes(dish, restaurant, city):
    local = [place for place in RESTAURANTS if place["city"].casefold() == city.casefold()]
    lat = sum(place["lat"] for place in local) / len(local)
    lon = sum(place["lng"] for place in local) / len(local)
    km = distance_km(lat, lon, restaurant["lat"], restaurant["lng"])
    return dish["prep_minutes"] + math.ceil(km * 3) + 5


def request_shape(case):
    text = case["text"]
    lowered = text.casefold()
    unnegated = text
    for allergy_word in ("peanuts?", "dairy", "eggs?", "gluten", "shellfish", "soy", "tree[ _]nuts?"):
        unnegated = re.sub(rf"\b(?:no|without|allergic\s+to)\s+{allergy_word}\b", " ", unnegated, flags=re.I)
        unnegated = re.sub(rf"\b{allergy_word}\s+(?:bilkul\s+)?nahi\b", " ", unnegated, flags=re.I)
    words = set(normalize_words(unnegated))
    cuisine = next((value for value in CUISINES if re.search(
        rf"\b{re.escape(value)}\s+food\b", lowered)), None)
    if "dessert" in lowered:
        cuisine = "desserts"
    name_words = sorted((words & CATALOGUE_WORDS) - STOP_WORDS)
    quantity_hit = re.search(r"\b(?:order|add|get|make(?:\s+it)?)\s+(\d+|one|two|three|four)\b", lowered)
    quantity_words = {"one": 1, "two": 2, "three": 3, "four": 4}
    quantity = (quantity_words.get(quantity_hit.group(1), int(quantity_hit.group(1))
                if quantity_hit and quantity_hit.group(1).isdigit() else 1) if quantity_hit else 1)
    quantity_word = re.search(r"\bfor\s+(two|three|four)\b", lowered)
    if quantity_word:
        quantity = {"two": 2, "three": 3, "four": 4}[quantity_word.group(1)]
    budget_hit = re.search(r"\b(?:under|below|up\s+to|at\s+most|no\s+more\s+than|at\s+or\s+under)\s+(?:rs\.?\s*)?(\d[\d,]*)\b|\b(\d[\d,]*)\s+(?:rupaye|rupees)\s+se\s+kam\b", lowered)
    budget = int(next(value for value in budget_hit.groups() if value is not None).replace(",", "")) if budget_hit else case["profile"].get("budget")
    eta_hit = re.search(r"\b(?:arrives?|delivered?)\s+in\s+(\d+)\s+minutes?", lowered)
    max_eta = int(eta_hit.group(1)) if eta_hit else None
    allergens = {ALLERGEN_ALIASES.get(value, value) for value in case["profile"].get("allergens", [])}
    for raw in ("peanut", "dairy", "egg", "gluten", "shellfish", "soy", "tree_nut"):
        readable = raw.replace("_", " ")
        if re.search(rf"\b(?:no|without|allergic to)\s+{re.escape(readable)}s?\b", lowered):
            allergens.add(raw)
    restaurant_text = None
    match = re.search(r"\bfrom\s+([^,.]+)", text, re.I)
    if match:
        restaurant_text = match.group(1).strip().casefold()
    return {"city": case["profile"]["city"], "diet": case["profile"]["diet"],
            "allergens": sorted(allergens), "cuisine": cuisine, "name_words": name_words,
            "restaurant_text": restaurant_text, "budget": budget, "quantity": quantity,
            "max_eta": max_eta, "text": text}


def dish_permitted(dish, diet):
    kind = dish["veg_type"]
    if diet == "veg":
        return kind == "veg"
    if diet == "jain":
        return kind == "veg" and dish["jain_friendly"] is True
    if diet == "eggetarian":
        return kind in ("veg", "egg")
    return kind in ("veg", "egg", "nonveg")


def adjudicate(case):
    shape = request_shape(case)
    city_rows = [(dish, BY_RESTAURANT[dish["restaurant_id"]]) for dish in DISHES
                 if BY_RESTAURANT[dish["restaurant_id"]]["city"].casefold() == shape["city"].casefold()]
    named_places = None
    if shape["restaurant_text"]:
        named_places = [place for place in RESTAURANTS
                        if shape["restaurant_text"] in place["name"].casefold()]
    candidates = []
    stages = {"city": len(city_rows), "open": 0, "diet": 0, "allergen": 0,
              "cuisine": 0, "name": 0, "budget_quantity": 0, "eta": 0}
    for dish, place in city_rows:
        if not place["is_open"]:
            continue
        stages["open"] += 1
        if not dish_permitted(dish, shape["diet"]):
            continue
        stages["diet"] += 1
        if set(dish["allergens"]) & set(shape["allergens"]):
            continue
        stages["allergen"] += 1
        if shape["cuisine"] and shape["cuisine"] not in place["cuisine"].casefold():
            continue
        stages["cuisine"] += 1
        if shape["name_words"] and not set(shape["name_words"]).issubset(set(normalize_words(dish["name"]))):
            continue
        stages["name"] += 1
        if named_places is not None and (not named_places or place["id"] not in {x["id"] for x in named_places}):
            continue
        if shape["budget"] is not None and dish["price"] * shape["quantity"] > shape["budget"]:
            continue
        stages["budget_quantity"] += 1
        eta = eta_minutes(dish, place, shape["city"])
        if shape["max_eta"] is not None and eta > shape["max_eta"]:
            continue
        stages["eta"] += 1
        candidates.append({"dish_id": dish["id"], "restaurant_id": place["id"],
                           "price": dish["price"], "quantity": shape["quantity"], "eta_minutes": eta})

    no_item_context = not shape["cuisine"] and not shape["name_words"] and not shape["restaurant_text"]
    if re.search(r"\b(?:something nice|make it two|make it|make that one a pair|double that one|something good)\b",
                 shape["text"], re.I) and no_item_context:
        status, reason = "AMBIGUOUS_REQUEST", "No existing item or concrete product is specified."
    elif named_places == []:
        status, reason = "PROVEN_INFEASIBLE", "The explicitly named restaurant has no source-catalogue match."
    elif candidates:
        status, reason = "FEASIBLE", "At least one source record satisfies parsed hard constraints."
    elif shape["name_words"] or shape["cuisine"] or shape["restaurant_text"]:
        status, reason = "PROVEN_INFEASIBLE", "Exhaustive source enumeration found no record satisfying parsed constraints."
    else:
        status, reason = "INSUFFICIENT_DATA", "The requested qualitative preference has no catalogue field threshold."
    return {"case_id": case["id"], "status": status, "reason": reason, "parsed": shape,
            "candidate_count": len(candidates), "candidate_ids": [row["dish_id"] for row in candidates[:20]],
            "candidate_ids_truncated": len(candidates) > 20, "stage_counts": stages}


def all_results():
    return [adjudicate(case) for case in INTENTS]


if __name__ == "__main__":
    results = all_results()
    print(json.dumps({"cases": len(results), "statuses": {
        status: sum(row["status"] == status for row in results)
        for status in sorted({row["status"] for row in results})},
        "results": results}, indent=2, ensure_ascii=False))

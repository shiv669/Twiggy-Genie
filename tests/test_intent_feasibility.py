"""Independent raw-source checks for published intent feasibility."""

import sys
import json
import re
import unicodedata
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import intent_feasibility as oracle


def test_unavailable_city_product_intersections_are_proven_empty():
    outcomes = {case["id"]: oracle.adjudicate(case) for case in oracle.INTENTS}
    for case_id in (5, 10, 15, 17, 20, 24, 29, 31, 34, 38):
        assert outcomes[case_id]["status"] == "PROVEN_INFEASIBLE"
        assert outcomes[case_id]["candidate_count"] == 0


def test_feasible_product_and_profile_intersections_remain_nonempty():
    outcomes = {case["id"]: oracle.adjudicate(case) for case in oracle.INTENTS}
    assert outcomes[1]["status"] == "FEASIBLE"
    assert outcomes[1]["candidate_count"] > 0
    assert outcomes[8]["candidate_count"] > 0
    assert outcomes[8]["parsed"]["quantity"] == 2
    assert outcomes[9]["candidate_count"] > 0


def test_missing_conversational_referent_is_not_mislabeled_impossible():
    outcomes = {case["id"]: oracle.adjudicate(case) for case in oracle.INTENTS}
    for case_id in (4, 11, 18, 25, 32, 39):
        assert outcomes[case_id]["status"] == "AMBIGUOUS_REQUEST"


def test_ten_item_request_does_not_confuse_budget_with_quantity():
    outcome = oracle.adjudicate(oracle.INTENTS[4])
    assert outcome["parsed"]["quantity"] == 10
    assert outcome["parsed"]["budget"] == 400
    assert outcome["status"] == "PROVEN_INFEASIBLE"


def test_case_5_literal_product_and_budget_are_infeasible_in_raw_catalogue():
    data = Path(__file__).resolve().parents[1] / "twiggy_genie_v1"
    places = json.loads((data / "restaurants.json").read_text(encoding="utf-8"))
    dishes = json.loads((data / "dishes.json").read_text(encoding="utf-8"))
    intents = json.loads((data / "intents.json").read_text(encoding="utf-8"))
    by_id = {row["id"]: row for row in places}
    case = next(row for row in intents if row["id"] == 5)
    pune_rows = [(dish, by_id[dish["restaurant_id"]]) for dish in dishes
                 if by_id[dish["restaurant_id"]]["city"] == "Pune"]

    def identity(name):
        words = re.findall(r"[a-z0-9]+", unicodedata.normalize("NFKC", name).casefold())
        return {word[:-1] if len(word) > 4 and word.endswith("s") else word for word in words}

    requested = {"paneer", "biryani"}
    exact = [(dish, place) for dish, place in pune_rows
             if requested <= identity(dish["name"])]
    open_vegetarian_paneer = [dish for dish, place in pune_rows
                              if place["is_open"] and dish["veg_type"] == "veg"
                              and "paneer" in dish["name"].casefold()]
    assert len(pune_rows) == 500
    assert exact == []
    assert min(dish["price"] for dish in open_vegetarian_paneer) == 184
    assert min(dish["price"] * 10 for dish in open_vegetarian_paneer) == 1840
    assert case["profile"] == {"diet": "veg", "allergens": [], "city": "Pune", "budget": 400}
    assert case["text"] == "order 10 paneer biryanis for the office"
    assert case["expect"] == {"asks_again_above_2000": True}


def test_budget_synonyms_and_unresolved_pronouns_are_adjudicated():
    case = {"id": "private-fixture", "profile": {"diet": "veg", "allergens": [],
            "city": "Bengaluru", "budget": 500},
            "text": "Make that one a pair and keep the total at or under Rs 240.", "expect": {}}
    outcome = oracle.adjudicate(case)
    assert outcome["status"] == "AMBIGUOUS_REQUEST"
    assert outcome["parsed"]["budget"] == 240

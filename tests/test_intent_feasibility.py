"""Independent raw-source checks for published intent feasibility."""

import sys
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


def test_budget_synonyms_and_unresolved_pronouns_are_adjudicated():
    case = {"id": "private-fixture", "profile": {"diet": "veg", "allergens": [],
            "city": "Bengaluru", "budget": 500},
            "text": "Make that one a pair and keep the total at or under Rs 240.", "expect": {}}
    outcome = oracle.adjudicate(case)
    assert outcome["status"] == "AMBIGUOUS_REQUEST"
    assert outcome["parsed"]["budget"] == 240

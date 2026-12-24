import sys
from pathlib import Path

from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from genie import MessageInput, ledger_dump, load_ledger, safe_result
from twiggy.agent import ConstraintUpdate


def test_reload_reconciles_profile_safety_without_losing_temporary_budget():
    old = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "default_budget": 500}
    ledger = load_ledger(old, {})
    ledger.update(ConstraintUpdate(budget=300, allergens=["dairy"], spice_preference="hot"))
    stored = ledger_dump(ledger)
    changed = {**old, "allergens": ["peanut", "soy"], "default_budget": 700}
    resumed = load_ledger(changed, stored)
    assert resumed.value("allergens") == ["dairy", "peanut", "soy"]
    assert resumed.value("budget") == 300
    resumed.update(ConstraintUpdate(spice_preference="mild"))
    assert resumed.value("budget") == 300 and resumed.value("spice_preference") == "mild"


def test_search_recommendations_are_structured_and_bounded():
    candidate = {"dish": {"id": "D1", "name": "Dosa", "price_rupees": 200},
                 "restaurant": {"id": "R1"}, "eta_minutes": 25}
    output = safe_result({"ok": True, "code": "OK", "data": {"items": [candidate] * 20, "has_more": True}})
    assert "cart" not in output and len(output["recommendations"]) == 4
    assert output["recommendations"][0]["dish_id"] == "D1" and output["has_more"]


def test_unavailable_named_request_gets_specific_non_mutating_resolution():
    output = safe_result({"ok": False, "code": "NO_MATCHING_DISH", "cart_unchanged": True,
                          "data": {"requested_dish": "Paneer Biryani", "quantity": 10,
                                   "city": "Pune", "budget": 400, "items": []}})
    assert "10 × Paneer Biryani" in output["text"]
    assert "Pune" in output["text"] and "₹400" in output["text"]
    assert "cart is unchanged" in output["text"]
    assert "keep the requested quantity" in output["text"]
    assert "different total budget" in output["text"]
    assert output["recommendations"] == []


def test_unavailable_restaurant_preserves_its_specific_next_question():
    question = "I couldn't find that restaurant. Should I look at others in Bengaluru?"
    output = safe_result({"ok": False, "code": "NO_MATCHING_RESTAURANT", "data": {
        "requested_restaurant": "Unlisted Kitchen", "city": "Bengaluru", "question": question}})
    assert output["code"] == "NO_MATCHING_RESTAURANT"
    assert output["text"] == question and output["question"] == question


def test_unavailable_named_request_distinguishes_eligible_alternatives():
    candidate = {"dish": {"id": "D1", "name": "Paneer Pulao", "price_rupees": 184},
                 "restaurant": {"id": "R1"}, "eta_minutes": 24}
    output = safe_result({"ok": False, "code": "NO_MATCHING_DISH",
                          "data": {"requested_dish": "Paneer Biryani", "quantity": 2,
                                   "city": "Pune", "budget": 400,
                                   "items": [candidate], "has_more": False}})
    assert "couldn't match 2 × Paneer Biryani" in output["text"]
    assert "options meet the current constraints" in output["text"]
    assert "cart is unchanged" in output["text"]
    assert output["recommendations"][0]["dish_id"] == "D1"


def test_message_contract_rejects_unknown_fields():
    try:
        MessageInput.model_validate({"text": "Add food", "request_id": "request-1", "user_id": "victim"})
    except ValidationError:
        pass
    else:
        raise AssertionError("unexpected client user_id was accepted")

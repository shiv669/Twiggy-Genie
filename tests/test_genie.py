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


def test_message_contract_rejects_unknown_fields():
    try:
        MessageInput.model_validate({"text": "Add food", "request_id": "request-1", "user_id": "victim"})
    except ValidationError:
        pass
    else:
        raise AssertionError("unexpected client user_id was accepted")

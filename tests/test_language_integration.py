from twiggy.agent import ConstraintUpdate, merge_language_facts
from twiggy.language import normalize_request


def test_explicit_mixed_language_facts_correct_extraction_and_keep_unmentioned_fields():
    existing = ConstraintUpdate(cuisine="North Indian", dish_preference="paneer", operation="shop",
                               quantity=1, quantity_mode="set", budget=700)
    facts = normalize_request("ek nahi, do kar do; peanuts nahi, 300 ke andar")
    updated = merge_language_facts(existing, facts)
    assert updated.quantity == 2 and updated.quantity_mode == "set"
    assert updated.budget == 300 and updated.allergens == ["peanut"]
    assert updated.cuisine == "North Indian" and updated.dish_preference == "paneer"


def test_quantity_increment_stays_distinct_from_total_quantity():
    current = ConstraintUpdate(quantity=1, quantity_mode="set", operation="set_quantity")
    increment = merge_language_facts(current, normalize_request("add two more"))
    total = merge_language_facts(current, normalize_request("Make it two"))
    assert (increment.quantity, increment.quantity_mode) == (2, "add")
    assert (total.quantity, total.quantity_mode) == (2, "set")


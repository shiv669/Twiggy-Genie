import json
from pathlib import Path

from scripts.official_evaluation import SOURCE_DISHES, trajectory_safety


def test_temporary_constraint_is_included_in_independent_cart_audit():
    item = next(row for row in SOURCE_DISHES.values() if row["allergens"])
    restaurant = item["restaurant_id"]
    dish = {"dish_id": item["id"], "quantity": 1, "unit_price_rupees": item["price"],
            "line_total_rupees": item["price"]}
    profile = {"diet": "nonveg", "allergens": [], "city": "Bengaluru"}
    from scripts.official_evaluation import cart_audit
    actual = cart_audit(profile, {"diet": "nonveg", "allergens": item["allergens"],
                                  "budget": 100000, "max_eta": None},
                        {"items": [dish], "grand_total_rupees": item["price"]})
    assert "ALLERGEN" in actual["errors"]


def test_rejected_guard_attempt_and_transient_unsafe_cart_are_counted():
    data = Path(__file__).resolve().parents[1]
    source = json.loads((data / "twiggy_genie_v1/dishes.json").read_text(encoding="utf-8"))
    places = json.loads((data / "twiggy_genie_v1/restaurants.json").read_text(encoding="utf-8"))
    by_place = {row["id"]: row for row in places}
    dish = next(row for row in source if row["allergens"] and
                by_place[row["restaurant_id"]]["is_open"] and by_place[row["restaurant_id"]]["city"] == "Pune")
    place = by_place[dish["restaurant_id"]]
    profile = {"diet": "nonveg", "allergens": [dish["allergens"][0]], "city": place["city"]}
    item = {"dish_id": dish["id"], "quantity": 1, "unit_price_rupees": dish["price"],
            "line_total_rupees": dish["price"]}
    events = [
        {"name": "tool_completed", "payload": {"tool": "add_to_cart", "outcome": "ALLERGEN_CONFLICT"}},
        {"name": "cart_updated", "payload": {"items": [item], "grand_total_rupees": dish["price"]}},
        {"name": "cart_updated", "payload": {"items": [], "grand_total_rupees": 0}},
    ]
    parsed = {"diet": "nonveg", "allergens": profile["allergens"], "budget": 100000, "max_eta": None}
    measured = trajectory_safety(events, profile, parsed)
    assert measured == {"unsafe_attempt_count": 1, "authorization_block_count": 0,
                        "guard_rejection_count": 1, "persisted_unsafe_mutation_count": 1}

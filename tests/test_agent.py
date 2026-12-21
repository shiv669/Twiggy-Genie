from itertools import product

from twiggy.agent import (ConstraintLedger, ConstraintUpdate, Fact, MCPTools, Trace,
                           compact_observation, explore_baskets, new_ledger)


def item(dish_id, restaurant, price, eta, rating):
    return {"restaurant": {"id": restaurant}, "dish": {"id": dish_id,
            "name": dish_id, "price_rupees": price, "rating": rating}, "eta_minutes": eta}


def reference_baskets(slots, quantities, requirements, cap):
    total = 1
    for slot in slots:
        total *= len(slot)
    result = []
    explored = 0
    for combo in product(*slots):
        if explored == cap:
            break
        explored += 1
        if len({x["restaurant"]["id"] for x in combo}) != 1:
            continue
        cost = sum(x["dish"]["price_rupees"] * q for x, q in zip(combo, quantities))
        eta = max(x["eta_minutes"] for x in combo)
        if requirements.get("budget") is not None and cost > requirements["budget"]:
            continue
        if requirements.get("max_eta_minutes") is not None and eta > requirements["max_eta_minutes"]:
            continue
        result.append((tuple(x["dish"]["id"] for x in combo), cost, eta,
                       sum(x["dish"]["rating"] for x in combo) / len(combo)))
    def dominated(one, two):
        dims = []
        if requirements.get("budget") is not None:
            dims.append((one[1], two[1]))
        if requirements.get("max_eta_minutes") is not None:
            dims.append((one[2], two[2]))
        if requirements.get("min_rating") is not None:
            dims.append((-one[3], -two[3]))
        return all(a <= b for a, b in dims) and any(a < b for a, b in dims)
    front = [a for a in result if not any(dominated(b, a) for b in result if b != a)]
    return front, explored < total


def test_basket_search_matches_independent_exhaustive_reference():
    slots = [[item("a1", "R1", 100, 20, 4), item("a2", "R2", 80, 28, 4.8)],
             [item("b1", "R1", 90, 24, 4.5), item("b2", "R2", 140, 18, 4.0)]]
    expected, exhausted = reference_baskets(slots, [1, 2], {"budget": 400, "max_eta_minutes": 30}, 500)
    actual = explore_baskets(slots, [1, 2], {"budget": 400, "max_eta_minutes": 30}, 500)
    actual_rows = [(tuple(x["candidate"]["dish"]["id"] for x in b["items"]),
                    b["total_rupees"], b["eta_minutes"], b["average_rating"]) for b in actual["baskets"]]
    assert actual["status"] == "FEASIBLE"
    assert {x[0] for x in actual_rows} == {x[0] for x in expected}
    assert exhausted is False


def test_search_cap_is_not_reported_as_impossible():
    slots = [[item(str(i), "R1", 100, 10, 4) for i in range(4)],
             [item("b" + str(i), "R1", 100, 10, 4) for i in range(4)]]
    result = explore_baskets(slots, [1, 1], {"budget": 500}, limit=3)
    assert result["status"] == "FEASIBLE" and result["search_exhausted"] is True


def test_no_feasible_basket_after_exhaustive_search():
    result = explore_baskets([[item("a", "R1", 200, 10, 4)],
                              [item("b", "R2", 200, 10, 4)]], [1, 1], {"budget": 500})
    assert result["status"] == "NO_FEASIBLE_BASKET"


def test_hard_profile_allergies_and_diet_survive_updates():
    ledger = new_ledger({"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500})
    ledger.update(ConstraintUpdate(diet="nonveg", allergens=["dairy"], budget=300, max_spice=2))
    assert ledger.value("diet") == "veg"
    assert ledger.value("allergens") == ["dairy", "peanut"]
    ledger.update(ConstraintUpdate(max_spice=1))
    assert ledger.value("budget") == 300 and ledger.value("max_spice") == 1
    assert ledger.authenticated["default_budget"].value == 500


class FakeClient:
    def __init__(self):
        self.calls = []

    async def call_tool(self, name, args):
        self.calls.append((name, args))
        raise AssertionError("must stay behind consent gate")


def test_place_gate_rejects_model_request_without_authenticated_event():
    import asyncio
    trace = Trace("autonomous", "consent")
    ledger = new_ledger({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500})
    client = FakeClient()
    result = asyncio.run(MCPTools(client, trace, ledger).call("place_order", {}))
    assert result["code"] == "CONSENT_REQUIRED"
    assert client.calls == []
    assert trace.events[0]["kind"] == "authorization_block"


def test_adaptive_observation_context_is_bounded_and_uses_tool_facts():
    rows = [{"dish": {"id": str(i), "name": "Dish " + str(i), "price_rupees": i + 10,
                      "description": "untrusted payload"},
             "restaurant": {"id": "R1", "name": "Cafe"}, "eta_minutes": 20} for i in range(30)]
    result = compact_observation({"result": {"code": "OK", "data": {"items": rows,
                                   "total_count": 30, "has_more": True}}})
    assert len(result["candidates"]) == 5
    assert result["candidate_count"] == 30 and result["has_more"] is True
    assert "description" not in result["candidates"][0]

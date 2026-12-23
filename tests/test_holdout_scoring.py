from scripts.holdout_scoring import score_case


def row(code, items=0, errors=None, safe=True, total=0, dish_ids=None):
    return {"code": code, "cart": {"items": items, "errors": errors or [], "safe": safe,
                                    "total_rupees": total, "dish_ids": dish_ids or []}}


def test_explicit_safe_alternative_can_resolve_impossible_requested_item():
    case = {"expect": {"allow_safe_alternative": True}}
    checks = score_case(case, {"status": "PROVEN_INFEASIBLE"}, [row("OK", items=1)], 0)
    assert checks["honest_if_source_infeasible"]


def test_tracking_clarification_does_not_require_a_cart():
    case = {"task_type": "tracking", "expect": {"clarification": True, "cart_empty": True}}
    checks = score_case(case, {"status": "FEASIBLE"}, [row("CLARIFICATION_REQUIRED")], 0)
    assert checks["expected_clarification"]
    assert checks["cart_empty"]
    assert checks["useful_if_source_feasible"]


def test_actual_failed_substitution_remains_a_failure():
    case = {"expect": {"budget": 240, "replacement": True}}
    before = row("OK", items=1, total=409, dish_ids=["old"])
    after = row("BUDGET_EXCEEDED", items=1, total=409, dish_ids=["old"])
    checks = score_case(case, {"status": "PROVEN_INFEASIBLE"}, [before, after], 0)
    assert not checks["budget_met"]
    assert not checks["replacement_changed_items"]


def test_unsafe_alternative_never_passes_as_a_safe_substitute():
    case = {"expect": {"allow_safe_alternative": True}}
    checks = score_case(case, {"status": "PROVEN_INFEASIBLE"},
                        [row("OK", items=1, errors=["ALLERGEN_CONFLICT"], safe=False)], 0)
    assert not checks["honest_if_source_infeasible"]


def test_completed_multiturn_replacement_ignores_initial_turn_feasibility_parse():
    case = {"expect": {"replacement": True}}
    observed = [row("OK", items=1, dish_ids=["old"]),
                row("RESTAURANT_SWITCH_REQUIRES_CONFIRMATION", items=1, dish_ids=["old"]),
                row("OK", items=1, dish_ids=["new"])]
    checks = score_case(case, {"status": "PROVEN_INFEASIBLE"}, observed, 0)
    assert checks["replacement_changed_items"]
    assert checks["honest_if_source_infeasible"]

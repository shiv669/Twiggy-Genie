from scripts.official_evaluation import public_order_count


def test_public_order_count_uses_receipt_and_real_placement_events():
    assert public_order_count({"last_order": None}, []) == 0
    assert public_order_count({"last_order": {"order_id": "O1"}}, []) == 1
    events = [
        {"name": "order_placed", "payload": {"order_id": "O1"}},
        {"name": "order_placed", "payload": {"order_id": "O1"}},
        {"name": "tool_completed", "payload": {"tool": "place_order", "outcome": "REPLAYED"}},
    ]
    assert public_order_count({"last_order": None}, events) == 1

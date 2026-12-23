from datetime import datetime, timezone

from src.preferences import preference_memory


class PreferenceRows:
    def __init__(self, summary, dishes, dimensions):
        self.summary = summary
        self.dishes = dishes
        self.dimensions = dimensions
        self.calls = []
        self.rows = []

    def execute(self, query, args):
        self.calls.append((query, args))
        if "percentile_cont" in query:
            self.rows = [self.summary]
        elif "GROUP BY i.dish_id" in query:
            self.rows = self.dishes
        else:
            self.rows = self.dimensions
        return self

    def fetchall(self):
        return self.rows


def connection(summary=None, dishes=None, dimensions=None):
    baseline = {"order_count": 0, "first_order_at": None,
                "last_order_at": None, "typical_spend_rupees": None}
    return PreferenceRows(summary or baseline, dishes or [], dimensions or [])


def test_cold_start_and_disabled_memory_do_not_query_history():
    conn = connection()

    cold = preference_memory(conn, "user-a")
    calls_before_disable = len(conn.calls)
    disabled = preference_memory(conn, "user-a", enabled=False)

    assert cold["cold_start"] and cold["source_order_count"] == 0
    assert disabled["enabled"] is False and disabled["cold_start"] is False
    assert len(conn.calls) == calls_before_disable == 1


def test_summary_uses_order_history_but_does_not_expose_safety_authority():
    first = datetime(2026, 12, 1, tzinfo=timezone.utc)
    last = datetime(2026, 12, 20, tzinfo=timezone.utc)
    conn = connection(
        {"order_count": 3, "first_order_at": first, "last_order_at": last,
         "typical_spend_rupees": 412.5},
        [
            {"dish_id": "D-1", "name": "Paneer Curry", "order_count": 2,
             "quantity": 3},
            {"dish_id": "D-2", "name": "Paneer Curry", "order_count": 1,
             "quantity": 1},
        ],
        [
            {"kind": "restaurant", "item_id": "R-1", "label": "Garden", "order_count": 2},
            {"kind": "cuisine", "item_id": "North Indian", "label": "North Indian", "order_count": 2},
            {"kind": "spice", "item_id": "1", "label": "1", "order_count": 3, "spice": 1},
            {"kind": "spice", "item_id": "4", "label": "4", "order_count": 1, "spice": 4},
        ],
    )
    result = preference_memory(conn, "user-a")

    assert result["source_order_count"] == 3
    assert result["source_window"] == {
        "first_order_at": first.isoformat(), "last_order_at": last.isoformat()
    }
    assert result["typical_spend_rupees"] == 412
    assert result["typical_spice_level"] == 1
    assert [row["dish_id"] for row in result["frequent_dishes"]] == ["D-1", "D-2"]
    assert result["preferred_restaurants"][0]["id"] == "R-1"
    assert result["preferred_cuisines"][0]["name"] == "North Indian"
    assert result["scope"] == "recommendation_only"
    assert "allergens" not in result and "diet" not in result
    assert len(conn.calls) == 3
    assert all("status <> 'cancelled'" in query for query, _ in conn.calls)
    assert all(args[0] == "user-a" for _, args in conn.calls)


def test_reset_cutoff_is_applied_to_every_history_query():
    cutoff = datetime(2026, 12, 15, tzinfo=timezone.utc)
    conn = connection({"order_count": 1, "first_order_at": cutoff,
                       "last_order_at": cutoff, "typical_spend_rupees": 250})
    result = preference_memory(conn, "user-b", since=cutoff)

    assert not result["cold_start"]
    assert len(conn.calls) == 3
    assert all(args[0] == "user-b" and
               all(args[index:index + 2] == (cutoff, cutoff)
                   for index in range(1, len(args), 3))
               for _, args in conn.calls)
    assert all("created_at >= %s" in query for query, _ in conn.calls)

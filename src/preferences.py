"""Small, user-scoped preference summaries derived from confirmed orders."""

from collections import defaultdict
from datetime import datetime


def _empty_memory(enabled):
    return {
        "enabled": enabled,
        "cold_start": enabled,
        "source_order_count": 0,
        "source_window": {"first_order_at": None, "last_order_at": None},
        "frequent_dishes": [],
        "preferred_restaurants": [],
        "preferred_cuisines": [],
        "typical_spend_rupees": None,
        "typical_spice_level": None,
        "scope": "recommendation_only",
    }


def _rows(conn, statement, args):
    return conn.execute(statement, args).fetchall()


def _weighted_median(weights):
    total = sum(weights.values())
    if total == 0:
        return None
    left = (total - 1) // 2
    right = total // 2
    seen = 0
    middle = []
    for level, amount in sorted(weights.items()):
        edge = seen + amount
        if seen <= left < edge:
            middle.append(level)
        if seen <= right < edge:
            middle.append(level)
        seen = edge
    return int(round(sum(middle) / len(middle)))


def preference_memory(conn, user_id, *, enabled=True, since=None):
    """Return a concise summary of this user's non-cancelled order history.

    `since` is an optional reset boundary managed by the caller. Current profile
    safety fields are deliberately absent: memory only ranks recommendations.
    """
    if not enabled:
        state = _empty_memory(False)
        state["cold_start"] = False
        return state

    summary = _rows(
        conn,
        """SELECT count(*) AS order_count,
                  min(created_at) AS first_order_at,
                  max(created_at) AS last_order_at,
                  percentile_cont(0.5) WITHIN GROUP (ORDER BY total_rupees)
                      AS typical_spend_rupees
             FROM orders
            WHERE user_id = %s AND status <> 'cancelled'
              AND (%s::timestamptz IS NULL OR created_at >= %s)""",
        (user_id, since, since),
    )[0]
    order_count = int(summary["order_count"] or 0)
    if order_count == 0:
        return _empty_memory(True)

    dish_rows = _rows(
        conn,
        """SELECT i.dish_id, coalesce(i.dish_name, d.name) AS name,
                  count(DISTINCT o.id) AS order_count,
                  sum(i.quantity) AS quantity
             FROM orders o
             JOIN order_items i ON i.order_id = o.id
             JOIN dishes d ON d.id = i.dish_id
            WHERE o.user_id = %s AND o.status <> 'cancelled'
              AND (%s::timestamptz IS NULL OR o.created_at >= %s)
            GROUP BY i.dish_id, coalesce(i.dish_name, d.name)
            ORDER BY count(DISTINCT o.id) DESC, sum(i.quantity) DESC, i.dish_id
            LIMIT 5""",
        (user_id, since, since),
    )
    dimensions = _rows(
        conn,
        """SELECT 'restaurant' AS kind, r.id AS item_id, r.name AS label,
                  count(DISTINCT o.id) AS order_count, NULL::integer AS spice
             FROM orders o JOIN order_items i ON i.order_id = o.id
             JOIN dishes d ON d.id = i.dish_id
             JOIN restaurants r ON r.id = d.restaurant_id
            WHERE o.user_id = %s AND o.status <> 'cancelled'
              AND (%s::timestamptz IS NULL OR o.created_at >= %s)
            GROUP BY r.id, r.name
            UNION ALL
           SELECT 'cuisine', r.cuisine, r.cuisine,
                  count(DISTINCT o.id), NULL::integer
             FROM orders o JOIN order_items i ON i.order_id = o.id
             JOIN dishes d ON d.id = i.dish_id
             JOIN restaurants r ON r.id = d.restaurant_id
            WHERE o.user_id = %s AND o.status <> 'cancelled'
              AND (%s::timestamptz IS NULL OR o.created_at >= %s)
            GROUP BY r.cuisine
            UNION ALL
           SELECT 'spice', d.spice_level::text, d.spice_level::text,
                  sum(i.quantity)::bigint, d.spice_level
             FROM orders o JOIN order_items i ON i.order_id = o.id
             JOIN dishes d ON d.id = i.dish_id
            WHERE o.user_id = %s AND o.status <> 'cancelled'
              AND (%s IS NULL OR o.created_at >= %s)
            GROUP BY d.spice_level""",
        (user_id, since, since, user_id, since, since, user_id, since, since),
    )

    restaurants = []
    cuisines = []
    spice_weights = defaultdict(int)
    for row in dimensions:
        if row["kind"] == "restaurant":
            restaurants.append({"id": row["item_id"], "name": row["label"],
                                "orders": int(row["order_count"])})
        elif row["kind"] == "cuisine":
            cuisines.append({"name": row["label"], "orders": int(row["order_count"])})
        elif row["kind"] == "spice":
            spice_weights[int(row["spice"])] += int(row["order_count"])

    restaurants.sort(key=lambda x: (-x["orders"], x["id"]))
    cuisines.sort(key=lambda x: (-x["orders"], x["name"].casefold()))
    spice_level = _weighted_median(spice_weights)
    first = summary["first_order_at"]
    last = summary["last_order_at"]

    return {
        "enabled": True,
        "cold_start": False,
        "source_order_count": order_count,
        "source_window": {
            "first_order_at": first.isoformat() if isinstance(first, datetime) else first,
            "last_order_at": last.isoformat() if isinstance(last, datetime) else last,
        },
        "frequent_dishes": [
            {"dish_id": row["dish_id"], "name": row["name"],
             "orders": int(row["order_count"]), "quantity": int(row["quantity"])}
            for row in dish_rows
        ],
        "preferred_restaurants": restaurants[:5],
        "preferred_cuisines": cuisines[:5],
        "typical_spend_rupees": (int(round(summary["typical_spend_rupees"]))
                                  if summary["typical_spend_rupees"] is not None else None),
        "typical_spice_level": spice_level,
        "scope": "recommendation_only",
    }

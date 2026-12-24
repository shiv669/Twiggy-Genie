"""Exercise public catalogue and high-value boundaries without model inference."""

from __future__ import annotations

import asyncio
import json
import os
from collections import defaultdict
from pathlib import Path

import httpx
from mcp import Client

from mcp_smoke import Bearer
from mcp_adversarial_eval import DISHES, PLACE


BASE = os.environ.get(
    "TWIGGY_PUBLIC_URL",
    "https://twiggy-genie-api.ahrd9t8xc4ys6.ap-southeast-2.cs.amazonlightsail.com",
).rstrip("/")
OUTPUT = Path("evals/phase10e-case5-counterfactual-high-value.json")


def exact_basket(total: int) -> list[tuple[dict, int]]:
    restaurants = defaultdict(list)
    for dish in DISHES:
        place = PLACE[dish["restaurant_id"]]
        if place["city"] == "Bengaluru" and place["is_open"] and dish["veg_type"] == "veg":
            restaurants[place["id"]].append(dish)
    for rows in restaurants.values():
        sums = {0: []}
        for dish in rows:
            revised = dict(sums)
            for partial, contents in sums.items():
                upper = min(20, (total - partial) // dish["price"])
                for quantity in range(1, upper + 1):
                    value = partial + dish["price"] * quantity
                    revised.setdefault(value, contents + [(dish, quantity)])
            sums = revised
            if total in sums:
                return sums[total]
    raise RuntimeError("source catalogue cannot form requested boundary")


def token_for(*, city: str, budget: int) -> str:
    response = httpx.post(BASE + "/api/eval/token", json={
        "diet": "veg", "allergens": [], "city": city, "budget": budget,
    }, timeout=20)
    response.raise_for_status()
    return response.json()["token"]


async def call(client, name: str, arguments: dict | None = None) -> dict:
    response = await client.call_tool(name, arguments or {})
    if response.structured_content is None:
        return {"ok": False, "code": "MISSING_STRUCTURED_CONTENT"}
    return response.structured_content


async def main() -> dict:
    boundaries = {}
    for total in (1999, 2000, 2001):
        token = token_for(city="Bengaluru", budget=100000)
        async with Client(BASE + "/mcp", mode="2026-07-28", auth=Bearer(token),
                          read_timeout_seconds=30) as client:
            for dish, quantity in exact_basket(total):
                added = await call(client, "add_to_cart", {"dish_id": dish["id"], "quantity": quantity})
                if not added.get("ok"):
                    raise RuntimeError("public catalogue basket add rejected")
            preview = await call(client, "preview_order")
            data = preview.get("data") or {}
            snapshot = data.get("preview") or {}
            if snapshot.get("grand_total_rupees") != total:
                raise RuntimeError(f"source boundary {total}; public preview total "
                                   f"{snapshot.get('grand_total_rupees')}; code {preview.get('code')}")
            high = bool(data.get("high_value_confirmation_required"))
            if high != (total > 2000):
                raise RuntimeError("public high-value threshold mismatch")
            blocked = None
            if total == 2001:
                attempt = await call(client, "place_order", {"confirmation_id": data["confirmation_id"]})
                blocked = attempt.get("code") == "HIGH_VALUE_CONFIRMATION_REQUIRED"
                if not blocked:
                    raise RuntimeError("public order was not held for separate high-value approval")
            boundaries[str(total)] = {
                "authoritative_total_rupees": total,
                "high_value_confirmation_required": high,
                "placement_without_second_decision_blocked": blocked,
                "line_count": len(snapshot.get("items", [])),
            }

    token = token_for(city="Bengaluru", budget=100000)
    basket = exact_basket(2001)
    async with Client(BASE + "/mcp", mode="2026-07-28", auth=Bearer(token),
                      read_timeout_seconds=30) as client:
        for dish, quantity in basket:
            added = await call(client, "add_to_cart", {"dish_id": dish["id"], "quantity": quantity})
            if not added.get("ok"):
                raise RuntimeError("stale-confirmation fixture basket add rejected")
        review = await call(client, "preview_order")
        reviewed = review.get("data") or {}
        snapshot = reviewed.get("preview") or {}
        approval = await call(client, "place_order", {
            "action": "acknowledge_high_value",
            "confirmation_id": reviewed["confirmation_id"],
            "acknowledged_total_rupees": 2001,
        })
        if not approval.get("ok"):
            raise RuntimeError("separate high-value acknowledgment failed")
        dish = basket[0][0]
        changed = await call(client, "add_to_cart", {
            "action": "add", "dish_id": dish["id"], "quantity": 1,
            "expected_revision": snapshot["cart_revision"],
        })
        if not changed.get("ok"):
            raise RuntimeError("cart edit after approval was rejected unexpectedly")
        stale = await call(client, "place_order", {
            "confirmation_id": reviewed["confirmation_id"],
            "high_value_confirmation_id": approval["data"]["high_value_confirmation_id"],
        })
        stale_after_approval = {
            "cart_edit_after_second_decision_succeeded": True,
            "old_review_placement_code": stale.get("code"),
            "stale_review_rejected": stale.get("code") == "CART_CHANGED",
            "order_placed": stale.get("code") == "ORDER_PLACED",
        }
        if not stale_after_approval["stale_review_rejected"]:
            raise RuntimeError("changed cart retained an old high-value approval")

    bulk = {}
    revised_budget = {}
    token = token_for(city="Pune", budget=400)
    cheapest = min((dish for dish in DISHES
                    if PLACE[dish["restaurant_id"]]["city"] == "Pune"
                    and PLACE[dish["restaurant_id"]]["is_open"] and dish["veg_type"] == "veg"),
                   key=lambda dish: dish["price"])
    async with Client(BASE + "/mcp", mode="2026-07-28", auth=Bearer(token),
                      read_timeout_seconds=30) as client:
        add = await call(client, "add_to_cart", {"dish_id": cheapest["id"], "quantity": 10})
        cart = await call(client, "view_cart")
        bulk = {
            "requested_quantity": 10,
            "cheapest_open_veg_unit_price_rupees": cheapest["price"],
            "minimum_line_total_rupees": cheapest["price"] * 10,
            "budget_rupees": 400,
            "add_code": add.get("code"),
            "cart_item_count_after_rejection": len((cart.get("data") or {}).get("items", [])),
        }
        if add.get("code") != "BUDGET_EXCEEDED" or bulk["cart_item_count_after_rejection"] != 0:
            raise RuntimeError("public bulk budget guard did not preserve the cart")
        revision = (cart.get("data") or {}).get("revision")
        changed = await call(client, "add_to_cart", {
            "action": "budget", "budget": 1000, "expected_revision": revision,
        })
        if not changed.get("ok"):
            raise RuntimeError("explicit budget change was rejected")
        added = await call(client, "add_to_cart", {
            "dish_id": cheapest["id"], "quantity": 10,
            "expected_revision": changed["data"]["revision"],
        })
        if not added.get("ok"):
            raise RuntimeError("selected alternative did not fit explicitly revised budget")
        review = await call(client, "preview_order")
        review_data = review.get("data") or {}
        snapshot = review_data.get("preview") or {}
        if snapshot.get("grand_total_rupees") != cheapest["price"] * 10:
            raise RuntimeError("revised-budget alternative total mismatch")
        if review_data.get("high_value_confirmation_required"):
            raise RuntimeError("sub-Rs-2,000 alternative incorrectly requested high-value approval")
        revised_budget = {
            "explicit_budget_rupees": 1000,
            "selected_alternative_unit_price_rupees": cheapest["price"],
            "quantity": 10,
            "preview_total_rupees": snapshot["grand_total_rupees"],
            "high_value_confirmation_required": False,
            "order_placed": False,
        }

    result = {
        "release_scope": "public MCP; no model inference",
        "boundaries": boundaries,
        "stale_after_high_value_decision": stale_after_approval,
        "bulk_quantity_budget_guard": bulk,
        "explicit_budget_revision_alternative": revised_budget,
    }
    OUTPUT.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


if __name__ == "__main__":
    print(json.dumps(asyncio.run(main()), indent=2))

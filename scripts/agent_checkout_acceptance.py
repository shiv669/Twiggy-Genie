"""Local MCP checkout acceptance with explicit simulated user events."""
import asyncio
import json
import sys

import httpx
from mcp import Client

from agent_eval import Bearer
from twiggy.agent import Session, unwrap


BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:3014"
PROFILE = {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 100000}


def bearer():
    reply = httpx.post(BASE + "/api/eval/token", json=PROFILE, timeout=15)
    reply.raise_for_status()
    return reply.json()["token"]


async def main():
    first, second = bearer(), bearer()
    checks = 0
    async with Client(BASE + "/mcp", mode="2026-07-28", auth=Bearer(first)) as client_a:
        async with Client(BASE + "/mcp", mode="2026-07-28", auth=Bearer(second)) as client_b:
            session = Session.create(client_a, None, "", "structured", PROFILE, "checkout_acceptance")
            search = await session.tools.call("search_restaurants", {"limit": 100})
            candidates = (unwrap(search) or {}).get("items", [])
            assert candidates
            low = candidates[0]["dish"]["id"]
            assert (await session.tools.call("add_to_cart", {"dish_id": low, "quantity": 1}))["ok"]
            assert (await session.tools.call("place_order"))["code"] == "CONSENT_REQUIRED"
            assert (await session.tools.call("place_order", {"user_approved": True}))["code"] == "CONSENT_REQUIRED"
            checks += 3
            preview = await session.prepare_preview()
            assert preview["ok"] and "confirmation_id" not in json.dumps(preview)
            snapshot = preview["data"]["preview"]
            assert (await session.confirm_preview(snapshot["cart_revision"], snapshot["grand_total_rupees"] + 1))["code"] == "REVIEWED_SNAPSHOT_MISMATCH"
            assert (await session.tools.call("add_to_cart", {"action": "set", "dish_id": low, "quantity": 2}))["ok"]
            assert (await session.confirm_preview(snapshot["cart_revision"], snapshot["grand_total_rupees"]))["code"] == "CONFIRMATION_REQUIRED"
            assert (await session.tools.call("add_to_cart", {"action": "set", "dish_id": low, "quantity": 1}))["ok"]
            preview = await session.prepare_preview()
            snapshot = preview["data"]["preview"]
            foreign = (await client_b.call_tool("place_order", {"confirmation_id": session.tools.confirmation})).structured_content
            assert not foreign["ok"]
            checks += 6
            placed = await session.confirm_preview(snapshot["cart_revision"], snapshot["grand_total_rupees"])
            assert placed["code"] == "ORDER_PLACED", placed
            order_id = placed["data"]["order_id"]
            tracked = await session.tools.call("track_order", {"order_id": order_id})
            assert tracked["ok"] and tracked["data"]["order_id"] == order_id
            assert (await session.confirm_preview(snapshot["cart_revision"], snapshot["grand_total_rupees"]))["code"] == "CONFIRMATION_REQUIRED"
            checks += 3
            expensive = next(row for row in candidates if row["dish"]["price_rupees"] >= 400)
            assert (await session.tools.call("add_to_cart", {"dish_id": expensive["dish"]["id"], "quantity": 6}))["ok"]
            expensive_preview = await session.prepare_preview()
            high = expensive_preview["data"]["preview"]
            assert high["grand_total_rupees"] > 2000 and expensive_preview["data"]["high_value_confirmation_required"]
            first_decision = await session.confirm_preview(high["cart_revision"], high["grand_total_rupees"])
            assert first_decision["code"] == "HIGH_VALUE_CONSENT_REQUIRED"
            assert (await session.tools.call("place_order"))["code"] == "HIGH_VALUE_CONSENT_REQUIRED"
            checks += 4
            high_order = await session.confirm_high_value(high["cart_revision"], high["grand_total_rupees"])
            assert high_order["code"] == "ORDER_PLACED", high_order
            assert (await session.tools.call("track_order", {"order_id": high_order["data"]["order_id"]}))["ok"]
            checks += 2
            print(json.dumps({"checks_passed": checks, "low_order": True,
                              "high_order": True, "cross_user_rejected": True,
                              "simulated_user_events": 3,
                              "mcp_calls": session.trace.report()["tool_calls"]}))


if __name__ == "__main__":
    asyncio.run(main())

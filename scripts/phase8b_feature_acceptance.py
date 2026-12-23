"""Exercise preference, context and order SSE against the running local stack."""
import asyncio
import json
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

import httpx
from mcp import Client

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1] / "scripts"))
from mcp_smoke import Bearer
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1] / "src"))
from db import connect

BASE = os.getenv("TWIGGY_TEST_URL", "http://127.0.0.1:3001")


async def main():
    async with httpx.AsyncClient(base_url=BASE, timeout=15) as web:
        async def new_token():
            response = await web.post("/api/eval/token", json={"diet": "veg", "allergens": [],
                "city": "Bengaluru", "budget": 500})
            response.raise_for_status()
            return response.json()["token"]

        first, second = await new_token(), await new_token()
        a, b = {"Authorization": "Bearer " + first}, {"Authorization": "Bearer " + second}
        cold_response = await web.get("/api/genie/preferences", headers=a)
        cold_response.raise_for_status()
        cold = cold_response.json()
        assert cold["cold_start"] and cold["source_order_count"] == 0
        other_response = await web.get("/api/genie/preferences", headers=b)
        other_response.raise_for_status()
        other = other_response.json()
        assert other["cold_start"] and not other["frequent_dishes"]

        context_response = await web.get("/api/genie/context", headers=a)
        context_response.raise_for_status()
        context = context_response.json()
        assert context["time_of_day"] and context["soft_only"] is True
        weather_live = bool(context.get("weather"))
        if context.get("weather"):
            assert context["weather"]["city"] == "Bengaluru"
            assert context["weather"]["observed_at"]

        async with Client(BASE + "/mcp", mode="2026-07-28", auth=Bearer(first)) as mcp:
            found = (await mcp.call_tool("search_restaurants", {"budget": 500, "limit": 100})).structured_content
            candidates = found["data"]["items"]
            dish = next(row["dish"]["id"] for row in candidates if row["dish"]["price_rupees"] <= 500)
            assert (await mcp.call_tool("add_to_cart", {"dish_id": dish, "quantity": 1})).structured_content["ok"]
            created = (await web.post("/api/genie/conversations", headers=a, json={})).json()
            conversation_id = created["id"]
            review_response = await web.post(f"/api/genie/conversations/{conversation_id}/review", headers=a)
            review_response.raise_for_status()
            review = review_response.json()
            assert review["preview"]["grand_total_rupees"] <= 500
            placed = await web.post(f"/api/genie/conversations/{conversation_id}/reviews/"
                f"{review['review_id']}/confirm", headers=a, json={
                    "cart_revision": review["preview"]["cart_revision"],
                    "total_rupees": review["preview"]["grand_total_rupees"]})
            placed.raise_for_status()
            order_id = placed.json()["order"]["order_id"]
            memory_response = await web.get("/api/genie/preferences", headers=a)
            memory_response.raise_for_status()
            memory = memory_response.json()
            assert memory["source_order_count"] == 1
            assert any(item["dish_id"] == dish for item in memory["frequent_dishes"])
            assert "allergens" not in memory and "diet" not in memory
            other_memory = await web.get("/api/genie/preferences", headers=b)
            other_memory.raise_for_status()
            assert other_memory.json()["source_order_count"] == 0

            # The SSE is held open while a separate authenticated MCP cancellation
            # changes persisted state. Move the isolated simulator clock fixture
            # forward past its real two-minute acceptance milestone.
            with connect() as conn:
                owner = conn.execute("SELECT user_id FROM orders WHERE id=%s", (order_id,)).fetchone()["user_id"]
                accelerated = datetime.now(timezone.utc) - timedelta(minutes=3)
                conn.execute("UPDATE orders SET created_at=%s WHERE id=%s AND user_id=%s",
                             (accelerated, order_id, owner))
                conn.execute("UPDATE order_status_history SET changed_at=%s WHERE order_id=%s AND status='placed'",
                             (accelerated, order_id))
            private_stream = await web.get(f"/api/genie/orders/{order_id}/events", headers=b)
            assert private_stream.status_code == 200
            assert "ORDER_NOT_FOUND" in private_stream.text
            assert "PLACED" not in private_stream.text and order_id not in private_stream.text
            seen = []
            async with web.stream("GET", f"/api/genie/orders/{order_id}/events", headers=a) as stream:
                stream.raise_for_status()
                event_name = None
                async for line in stream.aiter_lines():
                    if line.startswith("event: "):
                        event_name = line[7:]
                    if line.startswith("data: ") and event_name == "order_status":
                        event = json.loads(line[6:])
                        seen.append(event["status"])
                        if event["status"] == "ACCEPTED":
                            cancelled = (await mcp.call_tool("cancel_order", {"order_id": order_id})).structured_content
                            assert cancelled["ok"]
                        elif event["status"] == "CANCELLED":
                            break
                        event_name = None
            assert seen == ["PLACED", "ACCEPTED", "CANCELLED"], seen
            replayed = []
            async with web.stream("GET", f"/api/genie/orders/{order_id}/events", headers=a) as stream:
                stream.raise_for_status()
                event_name = None
                async for line in stream.aiter_lines():
                    if line.startswith("event: "):
                        event_name = line[7:]
                    if line.startswith("data: ") and event_name == "order_status":
                        replayed.append(json.loads(line[6:])["status"])
                        event_name = None
            assert replayed == seen, replayed

        reset = await web.put("/api/genie/preferences", headers=a,
                              json={"enabled": False, "reset": True})
        reset.raise_for_status()
        assert reset.json()["enabled"] is False and reset.json()["reset_at"]
        restored = await web.put("/api/genie/preferences", headers=a, json={"enabled": True})
        restored.raise_for_status()
        assert restored.json()["source_order_count"] == 0
        print(json.dumps({"preference_order_source": "actual placed order through MCP and consent API",
            "cross_user_isolation": "passed", "reset_cutoff": "passed",
            "order_status_events": seen, "reconnect_replay": replayed,
            "cross_user_stream": "rejected", "weather_live": weather_live,
            "weather_fallback_valid": context.get("weather") is None,
            "context_city": "Bengaluru", "order": "simulated and cancelled"}))


if __name__ == "__main__":
    asyncio.run(main())

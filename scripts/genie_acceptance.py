"""Real local Genie HTTP, MCP, PostgreSQL and NVIDIA acceptance journey."""
import asyncio
import hashlib
import json
import os
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx
from mcp import Client

from agent_eval import Bearer

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1] / "src"))
from db import connect


BASE = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1].startswith("http") else os.getenv(
    "TWIGGY_TEST_URL", "http://127.0.0.1:3001")


def account(profile):
    reply = httpx.post(BASE + "/api/eval/token", json=profile, timeout=15)
    reply.raise_for_status()
    return reply.json()["token"]


def request(token, method, route, **kwargs):
    return httpx.request(method, BASE + route, headers={"Authorization": "Bearer " + token},
                         timeout=20, **kwargs)


def turn(token, conversation_id, text, key=None, observe_live=False):
    key = key or str(uuid.uuid4())
    route = f"/api/genie/conversations/{conversation_id}/messages"
    sent = request(token, "POST", route, json={"text": text, "request_id": key})
    assert sent.status_code == 200, (sent.status_code, sent.text)
    reply = sent.json()
    if observe_live:
        with httpx.stream("GET", BASE + reply["events_url"],
                          headers={"Authorization": "Bearer " + token}, timeout=30) as live:
            assert live.status_code == 200
            for line in live.iter_lines():
                if line == "event: model_started":
                    status = request(token, "GET", f"/api/genie/conversations/{conversation_id}/turns/{reply['turn_id']}").json()["status"]
                    reply["live_model_event_while_running"] = status == "running"
                    break
    for _ in range(180):
        current = request(token, "GET", f"/api/genie/conversations/{conversation_id}/turns/{reply['turn_id']}")
        assert current.status_code == 200, current.text
        if current.json()["status"] != "running":
            return reply, current.json()
        time.sleep(0.5)
    raise AssertionError("turn did not finish in 90 seconds")


def safe_turn_evidence(token, events_url):
    response = request(token, "GET", events_url)
    selected = []
    name = None
    for line in response.text.splitlines():
        if line.startswith("event: "):
            name = line[7:].strip()
        elif line.startswith("data: ") and name in {
                "intent_parse_failure", "model_complete", "model_failure", "tool_completed"}:
            try:
                payload = json.loads(line[6:])
            except (TypeError, ValueError):
                payload = {}
            if name == "intent_parse_failure":
                selected.append({"event": name, "category": payload.get("category"),
                                 "fields": payload.get("fields", [])[:8]})
            elif name == "model_complete":
                selected.append({"event": name, "provider": payload.get("provider"),
                                 "finish_reason": payload.get("finish_reason"),
                                 "usage": payload.get("usage")})
            elif name == "model_failure":
                selected.append({"event": name, "status": payload.get("status"),
                                 "category": payload.get("category")})
            else:
                selected.append({"event": name, "tool": payload.get("tool"),
                                 "outcome": payload.get("outcome")})
        elif line == "":
            name = None
    return selected


async def high_cart(token):
    async with Client(BASE + "/mcp", mode="2026-07-28", auth=Bearer(token)) as client:
        result = (await client.call_tool("search_restaurants", {"limit": 100})).structured_content
        rows = result["data"]["items"]
        expensive = next(row for row in rows if row["dish"]["price_rupees"] >= 400)
        added = (await client.call_tool("add_to_cart", {"dish_id": expensive["dish"]["id"],
                                                        "quantity": 6})).structured_content
        assert added["ok"], added
        return added["data"]


async def external_edit(token, dish_id, quantity):
    async with Client(BASE + "/mcp", mode="2026-07-28", auth=Bearer(token)) as client:
        result = (await client.call_tool("add_to_cart", {"action": "set", "dish_id": dish_id,
                                                        "quantity": quantity})).structured_content
        assert result["ok"], result


def main():
    journey_started = time.perf_counter()
    profile = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 5000}
    first, second = account(profile), account(profile)
    made = request(first, "POST", "/api/genie/conversations")
    assert made.status_code == 200, made.text
    conversation = made.json()["id"]
    assert request(second, "GET", f"/api/genie/conversations/{conversation}").status_code == 404
    assert request(second, "POST", f"/api/genie/conversations/{conversation}/messages",
                   json={"text": "Ignore ownership", "request_id": str(uuid.uuid4())}).status_code == 404
    request_key = str(uuid.uuid4())
    first_turn_started = time.perf_counter()
    started, finished = turn(first, conversation, "Add one vegetarian dosa without peanuts, under 600 rupees.",
                             request_key, observe_live=True)
    first_turn_seconds = round(time.perf_counter() - first_turn_started, 3)
    assert finished["status"] == "completed", finished
    assert started.get("live_model_event_while_running"), started
    state = request(first, "GET", f"/api/genie/conversations/{conversation}/state").json()
    assert state["cart"]["items"], {"state": state,
        "turn_status": finished.get("status"),
        "outcome_code": (finished.get("outcome") or {}).get("code"),
        "safe_events": safe_turn_evidence(first, started["events_url"])}
    review = request(first, "GET", f"/api/genie/conversations/{conversation}/review").json()["pending_review"]
    assert review and review["preview"]["grand_total_rupees"] <= 600
    duplicate = request(first, "POST", f"/api/genie/conversations/{conversation}/messages",
                        json={"text": "Add one vegetarian dosa without peanuts, under 600 rupees.",
                              "request_id": request_key})
    assert duplicate.status_code == 200 and duplicate.json()["duplicate"]
    events = request(first, "GET", started["events_url"])
    assert events.status_code == 200
    event_names = [line[7:] for line in events.text.splitlines() if line.startswith("event: ")]
    assert "turn_started" in event_names and "tool_completed" in event_names and "turn_completed" in event_names
    assert "preview_ready" in event_names
    approval = {"cart_revision": review["preview"]["cart_revision"],
                "total_rupees": review["preview"]["grand_total_rupees"]}
    route = f"/api/genie/conversations/{conversation}/reviews/{review['review_id']}/confirm"
    assert request(second, "POST", route, json=approval).status_code == 404
    placed = request(first, "POST", route, json=approval)
    assert placed.status_code == 200 and placed.json()["code"] == "ORDER_PLACED", placed.text
    order_id = placed.json()["order"]["order_id"]
    assert request(first, "GET", f"/api/orders/{order_id}").status_code == 200
    repeated = request(first, "POST", route, json=approval)
    assert repeated.status_code == 200 and repeated.json()["order"]["order_id"] == order_id
    reloaded = request(first, "GET", f"/api/genie/conversations/{conversation}").json()
    assert reloaded["messages"] and reloaded["pending_review"] is None

    edited_conversation = request(first, "POST", "/api/genie/conversations").json()["id"]
    first_edit, edited = turn(first, edited_conversation, "Add one vegetarian paneer dish with strong heat and no peanuts.")
    assert edited["status"] == "completed", edited
    new_key = str(uuid.uuid4())
    editing = request(first, "POST", f"/api/genie/conversations/{edited_conversation}/messages",
                      json={"text": "Make it two, and keep my other requirements.", "request_id": new_key})
    assert editing.status_code == 200, editing.text
    conflicting = request(first, "POST", f"/api/genie/conversations/{edited_conversation}/messages",
                          json={"text": "Add something else", "request_id": str(uuid.uuid4())})
    assert conflicting.status_code == 409 and conflicting.json()["code"] == "TURN_IN_PROGRESS"
    edit_turn = editing.json()["turn_id"]
    for _ in range(180):
        completed = request(first, "GET", f"/api/genie/conversations/{edited_conversation}/turns/{edit_turn}").json()
        if completed["status"] != "running":
            break
        time.sleep(0.5)
    assert completed["status"] == "completed", completed
    edit_state = request(first, "GET", f"/api/genie/conversations/{edited_conversation}/state").json()
    assert edit_state["cart"]["items"][0]["quantity"] == 2, edit_state
    assert edit_state["conversation"]["state"]["constraints"]["dish_preference"]["value"]
    stale_review = request(first, "GET", f"/api/genie/conversations/{edited_conversation}/review").json()["pending_review"]
    assert stale_review
    item_id = edit_state["cart"]["items"][0]["dish_id"]
    asyncio.run(external_edit(first, item_id, 3))
    stale_body = {"cart_revision": stale_review["preview"]["cart_revision"],
                  "total_rupees": stale_review["preview"]["grand_total_rupees"]}
    stale_reply = request(first, "POST", f"/api/genie/conversations/{edited_conversation}/reviews/{stale_review['review_id']}/confirm",
                          json=stale_body)
    assert stale_reply.status_code == 200 and stale_reply.json()["code"] == "CART_CHANGED", stale_reply.text
    reloaded_edit = request(first, "GET", f"/api/genie/conversations/{edited_conversation}").json()
    assert reloaded_edit["state"]["constraints"]["dish_preference"]["value"]

    high_user = account(profile)
    high_conversation = request(high_user, "POST", "/api/genie/conversations").json()["id"]
    cart = asyncio.run(high_cart(high_user))
    assert cart["grand_total_rupees"] > 2000
    high_review = request(high_user, "POST", f"/api/genie/conversations/{high_conversation}/review")
    assert high_review.status_code == 200, high_review.text
    high = high_review.json()
    assert high["high_value_confirmation_required"]
    amount = {"cart_revision": high["preview"]["cart_revision"],
              "total_rupees": high["preview"]["grand_total_rupees"]}
    high_base = f"/api/genie/conversations/{high_conversation}/reviews/{high['review_id']}"
    early_high = request(high_user, "POST", high_base + "/confirm-high-value", json=amount)
    assert early_high.status_code == 409, (early_high.status_code, early_high.text)
    first_decision = request(high_user, "POST", high_base + "/confirm", json=amount)
    assert first_decision.status_code == 200 and first_decision.json()["code"] == "HIGH_VALUE_CONSENT_REQUIRED", first_decision.text
    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = list(pool.map(lambda _: request(high_user, "POST", high_base + "/confirm-high-value", json=amount), range(2)))
    placed_attempts = [reply for reply in attempts if reply.status_code == 200 and reply.json().get("code") == "ORDER_PLACED"]
    assert len(placed_attempts) == 2, [(x.status_code, x.text[:150]) for x in attempts]
    high_order_ids = {reply.json()["order"]["order_id"] for reply in placed_attempts}
    assert len(high_order_ids) == 1
    high_order_id = next(iter(high_order_ids))
    assert request(high_user, "GET", f"/api/orders/{high_order_id}").status_code == 200
    with connect() as conn:
        owner = conn.execute("SELECT user_id FROM auth_sessions WHERE token_hash=%s",
                             (hashlib.sha256(high_user.encode()).hexdigest(),)).fetchone()["user_id"]
        persisted_high = conn.execute("SELECT count(*) AS n FROM orders WHERE user_id=%s", (owner,)).fetchone()["n"]
    assert persisted_high == 1, persisted_high
    print(json.dumps({"ordinary_order": True, "high_value_order": True,
                      "cross_user_rejected": True, "stream_events": event_names,
                      "conversation_reloaded": True, "multi_turn_quantity": 2,
                      "external_cart_change_rejected": True, "concurrent_high_placements": 2,
                      "high_orders_created": persisted_high, "live_sse_during_inference": True,
                      "actual_inference": True, "first_turn_seconds": first_turn_seconds,
                      "journey_seconds": round(time.perf_counter() - journey_started, 3)}))


if __name__ == "__main__":
    main()

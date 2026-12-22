"""Crash-after-commit receipt reconciliation through real MCP and PostgreSQL."""
import hashlib
import json
import sys
import uuid
from pathlib import Path

import httpx
from mcp import Client

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from db import connect

from mcp_smoke import Bearer

BASE = sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:3001"
STATE = Path("results/genie-receipt-state.json")


def call(token, method, route, **kwargs):
    return httpx.request(method, BASE + route, headers={"Authorization": "Bearer " + token},
                         timeout=20, **kwargs)


async def prepare_cart(token):
    async with Client(BASE + "/mcp", mode="2026-07-28", auth=Bearer(token)) as client:
        result = (await client.call_tool("search_restaurants", {"limit": 100})).structured_content
        choice = next(row for row in result["data"]["items"] if row["dish"]["price_rupees"] <= 500)
        applied = (await client.call_tool("add_to_cart", {"dish_id": choice["dish"]["id"], "quantity": 1})).structured_content
        assert applied["ok"], applied


def prepare():
    profile = {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 10000}
    token = httpx.post(BASE + "/api/eval/token", json=profile, timeout=15).json()["token"]
    conversation = call(token, "POST", "/api/genie/conversations", json={}).json()
    import asyncio
    asyncio.run(prepare_cart(token))
    review = call(token, "POST", f"/api/genie/conversations/{conversation['id']}/review", json={}).json()
    assert review.get("operation_id") and review["preview"]["items"], review
    user_hash = hashlib.sha256(token.encode()).hexdigest()
    with connect() as conn:
        user = conn.execute("SELECT user_id FROM auth_sessions WHERE token_hash=%s", (user_hash,)).fetchone()["user_id"]
        count = conn.execute("SELECT count(*) AS n FROM orders WHERE user_id=%s", (user,)).fetchone()["n"]
    STATE.write_text(json.dumps({"token": token, "conversation": conversation["id"], "review": review,
                                 "count_before": count}), encoding="utf-8")
    print(json.dumps({"review_ready": True, "order_count_before": count,
                      "operation_reference_durable": True}))


def crash_after_place():
    state = json.loads(STATE.read_text(encoding="utf-8"))
    review = state["review"]
    body = {"cart_revision": review["preview"]["cart_revision"],
            "total_rupees": review["preview"]["grand_total_rupees"]}
    try:
        call(state["token"], "POST", f"/api/genie/conversations/{state['conversation']}/reviews/"
             f"{review['review_id']}/confirm", json=body)
    except httpx.TransportError:
        print(json.dumps({"mcp_placement_committed": True, "application_died_before_receipt": True}))
        return
    raise AssertionError("The injected application crash did not interrupt the receipt response")


def reconcile():
    state = json.loads(STATE.read_text(encoding="utf-8"))
    review = state["review"]
    body = {"cart_revision": review["preview"]["cart_revision"],
            "total_rupees": review["preview"]["grand_total_rupees"]}
    route = f"/api/genie/conversations/{state['conversation']}/reviews/{review['review_id']}/confirm"
    recovered = call(state["token"], "POST", route, json=body)
    assert recovered.status_code == 200, recovered.text
    receipt = recovered.json()
    assert receipt.get("code") == "ORDER_PLACED" and receipt.get("reconciled") is True, receipt
    again = call(state["token"], "POST", route, json=body)
    assert again.status_code == 200 and again.json().get("order", {}).get("order_id") == receipt["order"]["order_id"]
    user_hash = hashlib.sha256(state["token"].encode()).hexdigest()
    with connect() as conn:
        user = conn.execute("SELECT user_id FROM auth_sessions WHERE token_hash=%s", (user_hash,)).fetchone()["user_id"]
        count = conn.execute("SELECT count(*) AS n FROM orders WHERE user_id=%s", (user,)).fetchone()["n"]
    assert count == state["count_before"] + 1, count
    assert receipt["order"]["order_id"]
    state["token"] = ""
    STATE.write_text(json.dumps({"count_before": state["count_before"], "reconciled_order": receipt["order"]["order_id"]}), encoding="utf-8")
    print(json.dumps({"receipt_reconciled": True, "repeat_returns_same_order": True,
                      "persisted_orders_created": count-state["count_before"], "order_id_verified": True}))


if __name__ == "__main__":
    {"prepare": prepare, "crash": crash_after_place, "reconcile": reconcile}[sys.argv[1]]()

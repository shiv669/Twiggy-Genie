"""Actual HTTP turn against an intentionally unavailable provider model ID."""
import hashlib
import json
import uuid

from genie_acceptance import account, request, turn
from db import connect


def main():
    token = account({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500})
    conversation = request(token, "POST", "/api/genie/conversations").json()["id"]
    key = str(uuid.uuid4())
    started, result = turn(token, conversation, "Add a vegetarian dosa.", key)
    assert result["status"] == "failed", result
    assert result["outcome"]["code"] in ("PROVIDER_PERMANENT", "PROVIDER_RETRY_EXHAUSTED"), result
    replay = request(token, "POST", f"/api/genie/conversations/{conversation}/messages",
                     json={"text": "Add a vegetarian dosa.", "request_id": key})
    assert replay.status_code == 200 and replay.json()["duplicate"] and replay.json()["turn_id"] == started["turn_id"]
    state = request(token, "GET", f"/api/genie/conversations/{conversation}/state").json()
    assert not state["cart"]["items"] and not state["conversation"]["pending_review"]
    with connect() as conn:
        owner = conn.execute("SELECT user_id FROM auth_sessions WHERE token_hash=%s",
                             (hashlib.sha256(token.encode()).hexdigest(),)).fetchone()["user_id"]
        count = conn.execute("SELECT count(*) AS n FROM orders WHERE user_id=%s", (owner,)).fetchone()["n"]
    assert count == 0
    print(json.dumps({"provider_failure": result["outcome"]["code"], "turn_failed": True,
                      "cart_unchanged": True, "orders": count, "same_request_replayed": True}))


if __name__ == "__main__":
    main()

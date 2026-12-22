"""Two-stage restart proof; state file is ignored and removed after verification."""
import json
import sys
from pathlib import Path

from genie_acceptance import BASE, account, request, turn


STATE_FILE = Path("results/genie-restart-state.json")


def before():
    profile = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 5000}
    token = account(profile)
    conversation = request(token, "POST", "/api/genie/conversations").json()["id"]
    _, completed = turn(token, conversation, "Add one vegetarian dosa without peanuts, under 600 rupees.")
    assert completed["status"] == "completed", completed
    detail = request(token, "GET", f"/api/genie/conversations/{conversation}").json()
    review = detail["pending_review"]
    assert review and detail["state"]["constraints"]["budget"]["value"] == 600
    STATE_FILE.parent.mkdir(exist_ok=True)
    STATE_FILE.write_text(json.dumps({"token": token, "conversation": conversation,
                                      "review_id": review["review_id"], "revision": review["preview"]["cart_revision"],
                                      "total": review["preview"]["grand_total_rupees"]}), encoding="utf-8")
    print(json.dumps({"before_restart": True, "budget_retained": True, "review_created": True}))


def after():
    try:
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        token, conversation = state["token"], state["conversation"]
        detail = request(token, "GET", f"/api/genie/conversations/{conversation}").json()
        assert detail["messages"] and detail["state"]["constraints"]["budget"]["value"] == 600
        assert detail["pending_review"]["status"] == "requires_fresh_preview"
        old = request(token, "POST", f"/api/genie/conversations/{conversation}/reviews/{state['review_id']}/confirm",
                      json={"cart_revision": state["revision"], "total_rupees": state["total"]})
        assert old.status_code == 409 and old.json()["code"] == "REVIEW_EXPIRED", old.text
        _, edited = turn(token, conversation, "Make it two, keeping my budget and allergy constraints.")
        assert edited["status"] == "completed", edited
        current = request(token, "GET", f"/api/genie/conversations/{conversation}/state").json()
        assert current["cart"]["items"][0]["quantity"] == 2, current
        assert current["conversation"]["state"]["constraints"]["budget"]["value"] == 600
        assert current["profile_restrictions"]["allergens"] == ["peanut"]
        pending = current["conversation"]["pending_review"]
        assert pending and pending["status"] == "awaiting_consent"
        _, approved = turn(token, conversation, "Yes, place the order.")
        assert approved["status"] == "completed" and approved["outcome"]["code"] == "ORDER_PLACED", approved
        receipt = request(token, "GET", f"/api/genie/conversations/{conversation}").json()["last_order"]
        assert receipt and receipt["order_id"]
        print(json.dumps({"after_restart": True, "old_review_invalidated": True,
                          "history_retained": True, "budget_retained": True,
                          "allergy_retained": True, "quantity_after_followup": 2,
                          "natural_language_subsequent_consent": True}))
    finally:
        STATE_FILE.unlink(missing_ok=True)


if __name__ == "__main__":
    {"before": before, "after": after}[sys.argv[1]]()

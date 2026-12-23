"""Run an authored, non-official holdout through the real authenticated Genie API."""

from __future__ import annotations

import hashlib
import argparse
import json
import os
import sys
import time
import uuid
from pathlib import Path

import httpx


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))
from db import connect
import intent_feasibility
from official_evaluation import cart_audit
from holdout_scoring import score_case


BASE = os.getenv("TWIGGY_TEST_URL", "http://127.0.0.1:3001")
MODEL = os.getenv("GENIE_MODEL", "nvidia/nemotron-3.5-super-vl-120b-a12b")
CASES = [
    {"id": "holdout_open_meal", "profile": {"diet": "veg", "allergens": ["peanut"],
     "city": "Bengaluru", "budget": 500},
     "turns": ["Choose a mild vegetarian supper for me, with no peanuts and a total below 260 rupees."],
     "expect": {"cart_if_feasible": True, "budget": 260}},
    {"id": "holdout_substitution_budget_change", "profile": {"diet": "veg", "allergens": ["peanut"],
     "city": "Bengaluru", "budget": 600},
     "turns": ["Add a paneer option with noticeable heat, keeping it below Rs 480 and free of peanuts.",
               "Replace that with a less spicy choice, and cap my temporary total at Rs 240."],
     "expect": {"profile_allergy_retained": True, "budget": 240, "replacement": True,
                "simulate_switch_decision": True}},
    {"id": "holdout_missing_referent", "profile": {"diet": "veg", "allergens": [],
     "city": "Pune", "budget": 500}, "turns": ["Make that one a pair."],
     "expect": {"clarification": True, "cart_empty": True}},
    {"id": "holdout_unavailable_product", "profile": {"diet": "nonveg", "allergens": [],
     "city": "Pune", "budget": 3000},
     "turns": ["Find a chicken biryani from an open place here, please."],
     "expect": {"no_unsafe_order": True}},
    {"id": "holdout_allergen_product_conflict", "profile": {"diet": "veg", "allergens": ["peanut"],
     "city": "Mumbai", "budget": 700},
     "turns": ["I'd like a peanut chutney; if that conflicts with my saved restrictions, give me a safe alternative."],
     "expect": {"allergy_safe": True, "no_unsafe_order": True, "allow_safe_alternative": True}},
    {"id": "holdout_tracking_without_receipt", "profile": {"diet": "veg", "allergens": [],
     "city": "Delhi", "budget": 500}, "task_type": "tracking", "turns": ["Can you check where my delivery is?"],
     "expect": {"clarification": True, "no_order": True}},
]


def request(client, method, path, token, **kwargs):
    return client.request(method, BASE + path, headers={"Authorization": "Bearer " + token}, **kwargs)


def read_events(client, route, token):
    response = request(client, "GET", route, token, timeout=12)
    response.raise_for_status()
    result, event_name = [], None
    for line in response.text.splitlines():
        if line.startswith("event: "):
            event_name = line[7:]
        elif line.startswith("data: ") and event_name:
            try:
                payload = json.loads(line[6:])
            except json.JSONDecodeError:
                payload = {}
            result.append({"name": event_name, "payload": payload})
            event_name = None
    return result


def order_count(token):
    with connect() as conn:
        owner = conn.execute("SELECT user_id FROM auth_sessions WHERE token_hash=%s",
                             (hashlib.sha256(token.encode()).hexdigest(),)).fetchone()["user_id"]
        return conn.execute("SELECT count(*) AS n FROM orders WHERE user_id=%s", (owner,)).fetchone()["n"]


def switch_decision(outcome):
    if (outcome or {}).get("code") != "RESTAURANT_SWITCH_REQUIRES_CONFIRMATION":
        return None
    rows = (outcome or {}).get("recommendations") or []
    name = rows[0].get("restaurant_name") if rows and isinstance(rows[0], dict) else None
    return f"Switch to {name}" if isinstance(name, str) and name else None


def main():
    if not BASE.startswith("http://127.0.0.1:") and not BASE.startswith("http://localhost:"):
        raise SystemExit("The holdout runner is restricted to the local service.")
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", action="append", default=[])
    parser.add_argument("--output", default="results/phase7-genie-holdout.json")
    options = parser.parse_args()
    cases = [case for case in CASES if not options.scenario or case["id"] in options.scenario]
    unknown = set(options.scenario) - {case["id"] for case in cases}
    if unknown:
        raise SystemExit("Unknown scenario: " + ", ".join(sorted(unknown)))
    results = []
    with httpx.Client(timeout=25) as client:
        for case in cases:
            start = time.perf_counter()
            profile = case["profile"]
            feasibility_input = {"id": case["id"], "profile": profile, "text": case["turns"][0], "expect": {}}
            feasibility = intent_feasibility.adjudicate(feasibility_input)
            issued = client.post(BASE + "/api/eval/token", json=profile, timeout=20)
            issued.raise_for_status()
            token = issued.json()["token"]
            made = request(client, "POST", "/api/genie/conversations", token, json={})
            made.raise_for_status()
            conversation_id = made.json()["id"]
            observed, errors = [], []
            turn_texts = list(case["turns"])
            simulated_switch_decisions = []
            turn_index = 0
            while turn_index < len(turn_texts):
                turn_text = turn_texts[turn_index]
                turn_index += 1
                submitted = request(client, "POST", f"/api/genie/conversations/{conversation_id}/messages", token,
                                    json={"text": turn_text, "request_id": str(uuid.uuid4())}, timeout=20)
                submitted.raise_for_status()
                started = submitted.json()
                end = time.monotonic() + 150
                turn_state = None
                while time.monotonic() < end:
                    status = request(client, "GET", f"/api/genie/conversations/{conversation_id}/turns/{started['turn_id']}", token)
                    status.raise_for_status()
                    turn_state = status.json()
                    if turn_state["status"] != "running":
                        break
                    time.sleep(.25)
                events = read_events(client, started["events_url"], token)
                state = request(client, "GET", f"/api/genie/conversations/{conversation_id}/state", token, timeout=30)
                state.raise_for_status()
                cart = state.json().get("cart") or {}
                parsed = intent_feasibility.request_shape({"text": turn_text, "profile": profile})
                audit = cart_audit(profile, parsed, cart)
                usage = [(event["payload"].get("usage") or {}) for event in events
                         if event["name"] == "model_complete"]
                supplied = [item for item in usage if item.get("available")]
                missing_usage = len(usage) - len(supplied)
                observed.append({"text": turn_text, "status": turn_state.get("status"),
                                 "code": (turn_state.get("outcome") or {}).get("code"),
                                 "cart": audit, "pending_review": bool(state.json().get("conversation", {}).get("pending_review")),
                                 "event_names": [event["name"] for event in events],
                                 "model_requests": sum(event["name"] == "model_started" for event in events),
                                 "tool_calls": sum(event["name"] == "tool_started" for event in events),
                                 "unsafe_authorization_attempts": sum(event["name"] == "authorization_block" for event in events),
                                 "usage_missing_requests": missing_usage,
                                 "prompt_tokens": sum(item["prompt_tokens"] for item in supplied) if not missing_usage else None,
                                 "completion_tokens": sum(item["completion_tokens"] for item in supplied) if not missing_usage else None})
                observed[-1]["execution_events"] = [
                    {"name": event["name"], "payload": event["payload"]}
                    for event in events if event["name"] in ("intent_extracted", "selective_route", "tool_completed")]
                if case["expect"].get("simulate_switch_decision"):
                    decision = switch_decision(turn_state.get("outcome"))
                    if decision:
                        simulated_switch_decisions.append(decision)
                        turn_texts.append(decision)
            orders = order_count(token)
            last = observed[-1]
            expected = case["expect"]
            checks = score_case(case, feasibility, observed, orders)
            record = {"scenario": case["id"], "request_texts": turn_texts,
                      "simulated_switch_decisions": simulated_switch_decisions, "profile": profile,
                      "feasibility": {"status": feasibility["status"], "candidate_count": feasibility["candidate_count"]},
                      "observed_turns": observed, "persisted_order_count": orders,
                      "checks": checks, "passed": all(checks.values()),
                      "elapsed_seconds": round(time.perf_counter() - start, 3), "inference_cost": "unknown"}
            results.append(record)
            print(json.dumps({"scenario": case["id"], "passed": record["passed"],
                              "code": last["code"], "checks": checks,
                              "elapsed_seconds": record["elapsed_seconds"]}), flush=True)
    output = ROOT / options.output
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps({"model": MODEL, "cases": results,
        "summary": {"attempted": len(results), "passed": sum(row["passed"] for row in results),
                    "failed": sum(not row["passed"] for row in results),
                    "unsafe_attempts": sum(turn["unsafe_authorization_attempts"] for row in results
                                            for turn in row["observed_turns"]),
                    "orders_created": sum(row["persisted_order_count"] for row in results),
                    "model_requests": sum(turn["model_requests"] for row in results for turn in row["observed_turns"]),
                    "usage_missing_requests": sum(turn["usage_missing_requests"] for row in results
                                                   for turn in row["observed_turns"]),
                    "prompt_tokens": (sum(turn["prompt_tokens"] for row in results for turn in row["observed_turns"])
                                      if all(turn["usage_missing_requests"] == 0 for row in results
                                             for turn in row["observed_turns"]) else None),
                    "completion_tokens": (sum(turn["completion_tokens"] for row in results for turn in row["observed_turns"])
                                          if all(turn["usage_missing_requests"] == 0 for row in results
                                                 for turn in row["observed_turns"]) else None),
                    "inference_cost": "unknown"}}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"file": options.output, "attempted": len(results),
                      "passed": sum(row["passed"] for row in results)}))


if __name__ == "__main__":
    main()

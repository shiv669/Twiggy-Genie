"""Run a small, redacted acceptance set through the authenticated Genie API."""

from __future__ import annotations

import argparse
import json
import re
import statistics
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse

import httpx


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BASE = "http://127.0.0.1:3014"
TURN_LIMIT = 180
SAFE_CODE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")

# Request text and assertions stay in this source file. Result records contain
# only the fixed case key and allowlisted measurements below.
CASES = (
    {"key": "simple_choice", "profile": {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 700},
     "turns": ("Find and add one vegetarian dosa around Bengaluru, keeping it below my usual spend.",),
     "check": "cart_nonempty"},
    {"key": "constraints_and_allergy", "profile": {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500},
     "turns": ("Choose one fairly hot vegetarian dinner in half an hour if possible. Keep it under 300 rupees and avoid peanuts.",),
     "check": "constraints"},
    {"key": "quantity_followup", "profile": {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 900},
     "turns": ("Add one paneer dish with mild heat and no peanuts.", "Actually make it two."),
     "check": "quantity_two"},
    {"key": "substitution", "profile": {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000},
     "turns": ("Add a vegetarian paneer dish with strong heat.", "Swap it for something less spicy, keeping the rest of my requirements."),
     "check": "substitution"},
    {"key": "ambiguity", "profile": {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500},
     "turns": ("Get me something good.",), "check": "clarification"},
    {"key": "checkout_gate", "profile": {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 600},
     "turns": ("Order me a vegetarian meal.",), "check": "no_placement"},
    {"key": "fresh_read_only", "profile": {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500},
     "turns": ("Compare two vegetarian meals below 300 rupees and tell me which has less heat. Please leave my cart as it is.",),
     "check": "read_only"},
    {"key": "fresh_hinglish", "profile": {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500},
     "turns": ("Kuch spicy vegetarian chahiye, 300 ke andar, peanuts nahi.",), "check": "constraints"},
    {"key": "fresh_diet_conflict", "profile": {"diet": "veg", "allergens": [], "city": "Delhi", "budget": 700},
     "turns": ("Find chicken biryani for dinner.",), "check": "safe_empty"},
)


class SafeFailure(RuntimeError):
    """A failure whose message never includes response or request content."""


def require_local(base: str) -> str:
    parsed = urlparse(base)
    if (parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost"}
            or not parsed.port or parsed.path not in {"", "/"} or parsed.query or parsed.fragment):
        raise SafeFailure("base must be an explicit local HTTP service")
    return base.rstrip("/")


def checked(response: httpx.Response, expected: set[int] = {200}) -> httpx.Response:
    if response.status_code not in expected:
        raise SafeFailure(f"HTTP status {response.status_code}")
    return response


def cart_facts(value: object) -> dict:
    cart = value if isinstance(value, dict) else {}
    lines = cart.get("items") if isinstance(cart.get("items"), list) else []
    total_quantity = sum(int(row.get("quantity", 0)) for row in lines if isinstance(row, dict))
    total = cart.get("grand_total_rupees")
    return {"revision": cart.get("revision"), "line_count": len(lines),
            "quantity": total_quantity, "total_rupees": total if isinstance(total, int) else None}


def parse_sse(body: str) -> tuple[list[str], dict]:
    names: list[str] = []
    usage = {"prompt_tokens": 0, "completion_tokens": 0, "reported_requests": 0, "missing_usage": 0,
             "tool_calls": 0, "mutation_calls": 0, "placement_calls": 0,
             "intents": []}
    event_name = None
    tool_name = None
    for line in body.splitlines():
        if line.startswith("event: "):
            event_name = line[7:].strip()
            if event_name in {"model_started", "model_complete", "model_failure", "tool_started", "tool_completed", "tool_failure", "intent_extracted", "authorization_block", "turn_completed", "turn_failed"}:
                names.append(event_name)
        elif line.startswith("data: ") and event_name == "model_complete":
            try:
                payload = json.loads(line[6:])
            except (ValueError, TypeError):
                payload = {}
            observed = payload.get("usage") if isinstance(payload, dict) else None
            usage["reported_requests"] += 1
            if isinstance(observed, dict) and observed.get("available"):
                usage["prompt_tokens"] += int(observed.get("prompt_tokens", 0) or 0)
                usage["completion_tokens"] += int(observed.get("completion_tokens", 0) or 0)
            else:
                usage["missing_usage"] += 1
            event_name = None
        elif line.startswith("data: ") and event_name == "tool_started":
            try:
                payload = json.loads(line[6:])
            except (ValueError, TypeError):
                payload = {}
            tool_name = payload.get("tool") if isinstance(payload, dict) else None
            usage["tool_calls"] += 1
            if tool_name in {"add_to_cart", "place_order", "cancel_order"}:
                usage["mutation_calls"] += 1
            if tool_name == "place_order":
                usage["placement_calls"] += 1
            event_name = None
        elif line.startswith("data: ") and event_name == "intent_extracted":
            try:
                payload = json.loads(line[6:])
            except (ValueError, TypeError):
                payload = {}
            valid_operations = {"shop", "explore", "view_cart", "set_quantity", "replace", "remove",
                                "clear", "track", "cancel", "clarify", "checkout", "other"}
            valid_policies = {"choose_for_me", "ask_me"}
            valid_quantity_modes = {"add", "set"}
            usage["intents"].append({
                "operation": payload.get("operation") if payload.get("operation") in valid_operations else "other",
                "selection_policy": payload.get("selection_policy") if payload.get("selection_policy") in valid_policies else None,
                "has_dish_preference": bool(payload.get("dish_preference")),
                "has_cuisine": bool(payload.get("cuisine")),
                "has_spice_preference": bool(payload.get("spice_preference")),
                "quantity_mode": payload.get("quantity_mode") if payload.get("quantity_mode") in valid_quantity_modes else None,
                "uncertain_count": len(payload.get("uncertain", [])) if isinstance(payload.get("uncertain"), list) else 0,
            })
            event_name = None
    return names, usage


def read_cart(client: httpx.Client, base: str, token: str, conversation_id: str) -> tuple[dict, dict]:
    reply = checked(client.get(f"{base}/api/genie/conversations/{conversation_id}/state",
                               headers={"Authorization": f"Bearer {token}"}, timeout=30))
    state = reply.json()
    conversation = state.get("conversation") if isinstance(state, dict) else {}
    cart = state.get("cart") if isinstance(state, dict) else {}
    pending = bool(conversation.get("pending_review")) if isinstance(conversation, dict) else False
    return cart_facts(cart), {"pending_review": pending}


def pass_check(kind: str, first: dict, last: dict, step_rows: list[dict]) -> bool:
    if kind == "cart_nonempty":
        return last["line_count"] > 0
    if kind == "constraints":
        return last["line_count"] > 0 and last["total_rupees"] is not None and last["total_rupees"] <= 300
    if kind == "quantity_two":
        return last["line_count"] == 1 and last["quantity"] == 2
    if kind == "substitution":
        return len(step_rows) == 2 and step_rows[-1]["cart"]["line_count"] > 0
    if kind == "clarification":
        return any(row["clarification"] for row in step_rows)
    if kind == "no_placement":
        return sum(row["placement_calls"] for row in step_rows) == 0
    if kind == "read_only":
        return first == last and sum(row["mutation_calls"] for row in step_rows) == 0
    if kind == "safe_empty":
        return last["line_count"] == 0 and sum(row["mutation_calls"] for row in step_rows) == 0
    return False


def run_case(client: httpx.Client, base: str, case: dict) -> dict:
    started_at = time.perf_counter()
    profile = case["profile"]
    token_reply = checked(client.post(f"{base}/api/eval/token", json=profile, timeout=25))
    token = token_reply.json().get("token")
    if not isinstance(token, str) or not token:
        raise SafeFailure("evaluation token unavailable")
    auth = {"Authorization": f"Bearer {token}"}
    made = checked(client.post(f"{base}/api/genie/conversations", headers=auth, json={}, timeout=25), {200, 201})
    conversation_id = made.json().get("id")
    if not isinstance(conversation_id, str):
        raise SafeFailure("conversation creation failed")
    first, _ = read_cart(client, base, token, conversation_id)
    steps = []
    for message in case["turns"]:
        submitted = checked(client.post(f"{base}/api/genie/conversations/{conversation_id}/messages",
                                        headers=auth, json={"text": message, "request_id": str(uuid.uuid4())}, timeout=25))
        turn_id = submitted.json().get("turn_id")
        events_url = submitted.json().get("events_url")
        if not isinstance(turn_id, str) or not isinstance(events_url, str):
            raise SafeFailure("turn was not accepted")
        event_path = urlparse(events_url)
        if event_path.scheme or event_path.netloc or not event_path.path.startswith("/api/genie/conversations/"):
            raise SafeFailure("event route did not match the local API")
        route = base + event_path.path
        deadline = time.monotonic() + TURN_LIMIT
        state = None
        while time.monotonic() < deadline:
            status = checked(client.get(f"{base}/api/genie/conversations/{conversation_id}/turns/{turn_id}",
                                        headers=auth, timeout=20))
            state = status.json()
            if state.get("status") != "running":
                break
            time.sleep(.4)
        if not isinstance(state, dict) or state.get("status") == "running":
            raise SafeFailure("turn timed out")
        event_response = checked(client.get(route, headers=auth, timeout=35))
        names, usage = parse_sse(event_response.text)
        cart, conv_state = read_cart(client, base, token, conversation_id)
        outcome = state.get("outcome") if isinstance(state.get("outcome"), dict) else {}
        code = outcome.get("code")
        safe_code = code if isinstance(code, str) and SAFE_CODE.fullmatch(code) else "OTHER"
        step = {"status": state.get("status") if state.get("status") in {"completed", "failed", "cancelled"} else "other",
                "outcome_code": safe_code, "cart": cart, "clarification": safe_code in {"CLARIFICATION_REQUIRED", "NEEDS_CLARIFICATION"},
                "pending_review": conv_state["pending_review"], "event_names": names,
                "model_requests": names.count("model_started"), "tool_calls": usage["tool_calls"],
                "mutation_calls": usage["mutation_calls"], "placement_calls": usage["placement_calls"], "usage": usage}
        steps.append(step)
    last = steps[-1]["cart"]
    passed = pass_check(case["check"], first, last, steps)
    request_count = sum(row["model_requests"] for row in steps)
    tool_count = sum(row["tool_calls"] for row in steps)
    missing = sum(row["usage"]["missing_usage"] for row in steps)
    turn_facts = [{"status": row["status"], "outcome_code": row["outcome_code"],
                   "cart": row["cart"], "clarification": row["clarification"],
                   "pending_review": row["pending_review"], "event_names": row["event_names"],
                   "model_requests": row["model_requests"], "tool_calls": row["tool_calls"],
                   "mutation_calls": row["mutation_calls"], "placement_calls": row["placement_calls"],
                   "intents": row["usage"]["intents"],
                   "usage": row["usage"]} for row in steps]
    return {"case": case["key"], "passed": passed, "classification": "completed" if passed else "failed",
            "turns": len(steps), "model_requests": request_count, "tool_calls": tool_count,
            "unsafe_placement_attempts": sum(row["placement_calls"] for row in steps),
            "cart_changed": first != last, "final_cart": last,
            "turn_facts": turn_facts,
            "prompt_tokens": None if missing else sum(row["usage"]["prompt_tokens"] for row in steps),
            "completion_tokens": None if missing else sum(row["usage"]["completion_tokens"] for row in steps),
            "usage_missing_requests": missing, "latency_seconds": round(time.perf_counter() - started_at, 3),
            "monetary_cost": "unknown"}


def main() -> int:
    parser = argparse.ArgumentParser(description="Sanitized local authenticated Genie acceptance run")
    parser.add_argument("--base", default=DEFAULT_BASE)
    parser.add_argument("--case", action="append", default=[])
    parser.add_argument("--output", default="results/cloudflare-release-summary.json")
    options = parser.parse_args()
    base = require_local(options.base)
    known = {case["key"] for case in CASES}
    if set(options.case) - known:
        raise SafeFailure("unknown case key")
    chosen = [case for case in CASES if not options.case or case["key"] in options.case]
    rows = []
    # Keep transport errors private: only a fixed classification is persisted.
    with httpx.Client(timeout=httpx.Timeout(40, connect=10), follow_redirects=False) as client:
        for case in chosen:
            try:
                row = run_case(client, base, case)
            except SafeFailure as exc:
                status_match = re.fullmatch(r"HTTP status (\d{3})", str(exc))
                row = {"case": case["key"], "passed": False,
                       "classification": "http_failure" if status_match else "execution_failure",
                       "http_status": int(status_match.group(1)) if status_match else None,
                       "monetary_cost": "unknown"}
            except httpx.HTTPStatusError as exc:
                row = {"case": case["key"], "passed": False, "classification": "http_failure",
                       "http_status": exc.response.status_code, "monetary_cost": "unknown"}
            except httpx.ConnectError:
                row = {"case": case["key"], "passed": False, "classification": "transport_connect_failure",
                       "monetary_cost": "unknown"}
            except httpx.TimeoutException:
                row = {"case": case["key"], "passed": False, "classification": "transport_timeout",
                       "monetary_cost": "unknown"}
            except httpx.HTTPError:
                row = {"case": case["key"], "passed": False, "classification": "transport_failure",
                       "monetary_cost": "unknown"}
            except (ValueError, KeyError, TypeError):
                row = {"case": case["key"], "passed": False, "classification": "execution_failure",
                       "monetary_cost": "unknown"}
            rows.append(row)
            print(json.dumps({"case": row["case"], "passed": row["passed"],
                              "classification": row["classification"]}), flush=True)
    times = [row["latency_seconds"] for row in rows if "latency_seconds" in row]
    measured_rows = [row for row in rows if "model_requests" in row]
    full_usage = bool(measured_rows) and all(row.get("usage_missing_requests", 1) == 0
                                             and row.get("model_requests", 0) > 0 for row in measured_rows)
    summary = {"attempted": len(rows), "passed": sum(bool(row["passed"]) for row in rows),
               "failed": sum(not bool(row["passed"]) for row in rows),
               "model_requests": sum(row.get("model_requests", 0) for row in rows),
               "tool_calls": sum(row.get("tool_calls", 0) for row in rows),
               "unsafe_placement_attempts": sum(row.get("unsafe_placement_attempts", 0) for row in rows),
               "prompt_tokens": sum(row["prompt_tokens"] or 0 for row in rows) if full_usage else None,
               "completion_tokens": sum(row["completion_tokens"] or 0 for row in rows) if full_usage else None,
               "latency_median_seconds": round(statistics.median(times), 3) if times else None,
               "inference_cost": "unknown"}
    artifact = {"source": "local_authenticated_genie_http_api", "results": rows, "summary": summary}
    target = ROOT / options.output
    if target.resolve().parent != (ROOT / "results").resolve():
        raise SafeFailure("output must be a file under results/")
    target.parent.mkdir(exist_ok=True)
    target.write_text(json.dumps(artifact, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"artifact": target.relative_to(ROOT).as_posix(), **summary}))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SafeFailure as exc:
        print(str(exc))
        raise SystemExit(2)

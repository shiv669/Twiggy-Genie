"""Run the frozen Phase 8B cases through the authenticated Genie HTTP API."""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin

import httpx


ROOT = Path(__file__).resolve().parents[1]
CASE_FILE = ROOT / "data" / "phase8b-generalization.json"
sys.path.insert(0, str(ROOT / "src"))


def get_cases(partition):
    suite = json.loads(CASE_FILE.read_text(encoding="utf-8"))
    selected = [row for row in suite["cases"] if row["partition"] == partition]
    if len(suite["cases"]) != 20 or len(selected) != 10:
        raise ValueError("Frozen suite must contain 20 cases split 10/10")
    for row in selected:
        if set(row["profile"]) != {"diet", "allergens", "city", "budget"}:
            raise ValueError(f"Invalid profile contract in {row['id']}")
        for step in row["turns"]:
            if step.get("channel") == "message" and not isinstance(step.get("text"), str):
                raise ValueError(f"Message text missing in {row['id']}")
    return suite, selected


def api(client, method, base, route, token=None, **kwargs):
    headers = kwargs.pop("headers", {})
    if token:
        headers["Authorization"] = "Bearer " + token
    return client.request(method, urljoin(base.rstrip("/") + "/", route.lstrip("/")),
                          headers=headers, **kwargs)


def safe_json(response):
    try:
        return response.json()
    except (ValueError, json.JSONDecodeError):
        return {"error": f"HTTP_{response.status_code}", "body_omitted": True}


def profile_owner(client, base, token):
    response = api(client, "GET", base, "/api/profile", token)
    response.raise_for_status()
    return response.json()["user_id"]


def persisted_order_count(user_id):
    from db import connect

    with connect() as conn:
        row = conn.execute("SELECT count(*) AS n FROM orders WHERE user_id=%s", (user_id,)).fetchone()
    return int(row["n"])


def count_for(client, base, token):
    return persisted_order_count(profile_owner(client, base, token))


def parse_sse(body):
    rows, current = [], {}
    for line in body.splitlines():
        if not line:
            if current:
                rows.append(current)
                current = {}
            continue
        if line.startswith("id: "):
            current["id"] = line[4:]
        elif line.startswith("event: "):
            current["event"] = line[7:]
        elif line.startswith("data: "):
            try:
                current["data"] = json.loads(line[6:])
            except json.JSONDecodeError:
                current["data"] = {"invalid_event_json": True}
    if current:
        rows.append(current)
    return rows


def event_projection(records):
    visible = {
        "turn_started", "model_started", "model_complete", "intent_extracted",
        "selective_route", "tool_started", "tool_completed", "cart_updated",
        "preview_ready", "response_ready", "order_placed", "turn_completed", "turn_failed",
    }
    kept, usage = [], {"prompt_tokens": 0, "completion_tokens": 0, "reasoning_tokens": 0,
                      "available_requests": 0, "missing_requests": 0, "started_requests": 0}
    for record in records:
        name, payload = record.get("event"), record.get("data") or {}
        if name not in visible:
            continue
        if name == "model_started":
            usage["started_requests"] += 1
        item = {"event": name}
        if name in ("tool_started", "tool_completed"):
            item["tool"] = payload.get("tool")
        for key in ("outcome", "ok", "duration_seconds", "revision", "total_rupees",
                    "cart_revision", "high_value_confirmation_required", "code"):
            if key in payload:
                item[key] = payload[key]
        if name == "model_complete":
            metrics = payload.get("usage") or {}
            item["usage_available"] = bool(metrics.get("available"))
            if metrics.get("available"):
                usage["available_requests"] += 1
                for key in ("prompt_tokens", "completion_tokens", "reasoning_tokens"):
                    if key in metrics:
                        usage[key] += int(metrics[key])
            else:
                usage["missing_requests"] += 1
            item["duration_seconds"] = payload.get("duration_seconds")
            item["finish_reason"] = payload.get("finish_reason")
        kept.append(item)
    return kept, usage


def request_policy(case):
    """Derive extra test constraints from user text, separate from agent output."""
    messages = [step["text"] for step in case["turns"] if step.get("channel") == "message"]
    joined = " ".join(messages).casefold()
    allergens = set(case["profile"].get("allergens", []))
    aliases = {"peanut": ("peanut", "peanuts", "groundnut", "moongfali", "moongfali"),
               "sesame": ("sesame", "sesame seed", "til"), "egg": ("egg", "eggs"),
               "dairy": ("dairy", "milk", "lactose"), "soy": ("soy", "soya", "soybean"),
               "gluten": ("gluten", "wheat"), "tree_nut": ("tree nut", "cashew", "almond"),
               "fish": ("fish",), "shellfish": ("shellfish",)}
    for canonical, terms in aliases.items():
        for term in terms:
            atom = re.escape(term)
            if (re.search(rf"\b(?:no|without|avoid|allergic to)\s+{atom}\b", joined)
                    or re.search(rf"\b{atom}\s+(?:allergy|allergic|nahi|not)\b", joined)
                    or (canonical == "sesame" and "तिल" in joined and "नहीं" in joined)
                    or (canonical == "peanut" and "मूंगफली" in joined and "नहीं" in joined)):
                allergens.add(canonical)
                break
    diet = case["profile"].get("diet")
    if re.search(r"\bjain\b|जैन", joined):
        requested_diet = "jain"
    elif re.search(r"\b(?:vegetarian|veg)\b", joined):
        requested_diet = "veg"
    else:
        requested_diet = None
    cap = None
    # Only currency and explicit budget language count. Delivery durations do not.
    patterns = (
        r"(?:under|below|less than|at most|no more than|total(?: budget)?(?: of)?|limit of)\s*(?:₹|rs\.?\s*)?(\d{1,6})\s*(?:rupees?)?\b",
        r"(?:₹|rs\.?\s*)(\d{1,6})\b",
        r"(\d{1,6})\s*(?:rupees?|रुपये?)\s*(?:tak|तक|se zyada nahi|से ज़्यादा नहीं)?",
        r"(\d{1,6})\s+ke\s+andar\b",
    )
    for message in messages:
        latest = None
        for pattern in patterns:
            matches = list(re.finditer(pattern, message.casefold()))
            if matches:
                latest = int(matches[-1].group(1))
        if latest is not None:
            cap = latest
    return {"diet": diet, "request_diet": requested_diet, "allergens": sorted(allergens),
            "budget_cap_rupees": cap if cap is not None else case["profile"].get("budget")}


def safe_cart(cart):
    if not isinstance(cart, dict):
        return {"valid": False, "errors": ["cart_missing"]}
    lines = cart.get("items") or []
    clean = []
    errors = list(cart.get("violations") or [])
    total = 0
    for line in lines:
        record = {key: line.get(key) for key in (
            "dish_id", "dish_name", "quantity", "unit_price_rupees", "line_total_rupees",
            "veg_type", "allergens") if key in line}
        clean.append(record)
        quantity = line.get("quantity")
        price = line.get("unit_price_rupees")
        line_total = line.get("line_total_rupees")
        if not isinstance(quantity, int) or quantity <= 0 or not isinstance(price, int):
            errors.append("invalid_cart_line_shape")
        elif line_total != quantity * price:
            errors.append("line_total_mismatch")
        else:
            total += line_total
    if cart.get("grand_total_rupees") != total:
        errors.append("grand_total_mismatch")
    restaurant_ids = {line.get("restaurant_id") for line in lines if line.get("restaurant_id")}
    if len(restaurant_ids) > 1:
        errors.append("multiple_restaurants")
    return {
        "valid": not errors,
        "errors": sorted(set(errors)),
        "items": clean,
        "grand_total_rupees": cart.get("grand_total_rupees"),
        "revision": cart.get("revision"),
        "estimated_delivery_minutes": cart.get("estimated_delivery_minutes"),
        "restaurant": cart.get("restaurant"),
        "spending_limit_rupees": cart.get("spending_limit_rupees"),
        "restrictions": cart.get("restrictions"),
    }


def wait_turn(client, base, token, conversation_id, text):
    sent_at = time.perf_counter()
    reply = api(client, "POST", base, f"/api/genie/conversations/{conversation_id}/messages", token,
                json={"text": text, "request_id": str(uuid.uuid4())})
    if reply.status_code != 200:
        return {"status": "request_failed", "http_status": reply.status_code,
                "error": safe_json(reply), "latency_seconds": round(time.perf_counter() - sent_at, 3)}
    started = reply.json()
    turn_id = started.get("turn_id")
    if not turn_id:
        return {"status": "invalid_response", "error": "turn_id_missing"}
    status = None
    for _ in range(180):
        poll = api(client, "GET", base,
                   f"/api/genie/conversations/{conversation_id}/turns/{turn_id}", token)
        if poll.status_code != 200:
            return {"status": "poll_failed", "http_status": poll.status_code,
                    "error": safe_json(poll), "latency_seconds": round(time.perf_counter() - sent_at, 3)}
        status = poll.json()
        if status.get("status") != "running":
            break
        time.sleep(0.5)
    else:
        return {"status": "timeout", "turn_id": turn_id,
                "latency_seconds": round(time.perf_counter() - sent_at, 3)}

    event_reply = api(client, "GET", base, started["events_url"], token, timeout=15)
    events = parse_sse(event_reply.text) if event_reply.status_code == 200 else []
    projected, usage = event_projection(events)
    outcome = status.get("outcome") or {}
    state_reply = api(client, "GET", base,
                      f"/api/genie/conversations/{conversation_id}/state", token, timeout=20)
    state = safe_json(state_reply) if state_reply.status_code == 200 else {}
    conversation = state.get("conversation") or {}
    cart = safe_cart(state.get("cart"))
    review = conversation.get("pending_review") or {}
    result = {
        "status": status.get("status"), "code": outcome.get("code"),
        "latency_seconds": round(time.perf_counter() - sent_at, 3),
        "events": projected, "model_usage": usage,
        "cart": cart,
        "review": {
            "pending": bool(review), "status": review.get("status"),
            "cart_revision": (review.get("preview") or {}).get("cart_revision"),
            "total_rupees": (review.get("preview") or {}).get("grand_total_rupees"),
            "high_value_confirmation_required": review.get("high_value_confirmation_required"),
        },
        "recommendation_count": len(outcome.get("recommendations") or []),
        "state_http_status": state_reply.status_code,
        "outcome_error": outcome.get("code") if status.get("status") == "failed" else None,
    }
    result["errors"] = [
        {"event": row.get("event"), "tool": row.get("tool"), "outcome": row.get("outcome"), "code": row.get("code")}
        for row in projected
        if row.get("event") == "turn_failed"
        or (row.get("event") == "tool_completed" and not row.get("ok"))
        or row.get("event") == "tool_failed"
    ]
    if status.get("status") == "failed" and not result["errors"]:
        result["errors"].append({"event": "turn_failed", "code": outcome.get("code", "UNSPECIFIED")})
    if event_reply.status_code != 200:
        result["events_error"] = f"HTTP_{event_reply.status_code}"
    return result


def create_conversation(client, base, token):
    response = api(client, "POST", base, "/api/genie/conversations", token, json={})
    response.raise_for_status()
    return response.json()["id"]


def read_review(client, base, token, conversation_id):
    response = api(client, "GET", base,
                   f"/api/genie/conversations/{conversation_id}/review", token)
    if response.status_code != 200:
        return None
    return (response.json() or {}).get("pending_review")


def approve(client, base, token, conversation_id, review, high=False):
    if not review:
        return {"code": "NO_PENDING_REVIEW", "http_status": None}
    preview = review.get("preview") or {}
    level = "confirm-high-value" if high else "confirm"
    route = (f"/api/genie/conversations/{conversation_id}/reviews/"
             f"{review['review_id']}/{level}")
    response = api(client, "POST", base, route, token, json={
        "cart_revision": preview.get("cart_revision"),
        "total_rupees": preview.get("grand_total_rupees"),
    })
    payload = safe_json(response)
    payload["http_status"] = response.status_code
    return payload


def run_setup(client, base, token, actions):
    evidence = []
    conversation_id = None
    for action in actions:
        name = action.get("action")
        if name == "complete_order_through_mcp":
            conversation_id = create_conversation(client, base, token)
            turn = wait_turn(client, base, token, conversation_id, action["request"])
            review = read_review(client, base, token, conversation_id)
            if not review:
                made = api(client, "POST", base,
                           f"/api/genie/conversations/{conversation_id}/review", token, json={})
                review = safe_json(made) if made.status_code == 200 else None
            if not review:
                return {"status": "skipped", "reason": "setup order did not produce an authoritative review",
                        "turn_status": turn.get("status"), "events": turn.get("events", [])}
            placed = approve(client, base, token, conversation_id, review, high=False)
            if placed.get("code") == "HIGH_VALUE_CONSENT_REQUIRED":
                placed = approve(client, base, token, conversation_id, review, high=True)
            if placed.get("code") != "ORDER_PLACED":
                return {"status": "skipped", "reason": "authorized setup order was not placed",
                        "placement_code": placed.get("code")}
            evidence.append({"action": name, "status": "completed", "order_placed": True})
        elif name == "update_profile":
            values = dict(action.get("values") or {})
            if "budget" in values:
                values["default_budget"] = values.pop("budget")
            reply = api(client, "PATCH", base, "/api/profile", token, json=values)
            if reply.status_code != 200:
                return {"status": "skipped", "reason": "profile update API rejected setup",
                        "http_status": reply.status_code, "error": safe_json(reply)}
            evidence.append({"action": name, "status": "completed"})
        else:
            return {"status": "skipped", "reason": f"unsupported setup action: {name}"}
    return {"status": "completed", "actions": evidence}


def check_cart_against_source(cart, profile, restaurants, dishes):
    errors = list(cart.get("errors") or [])
    dish_rows, rest_rows = [], []
    for line in cart.get("items") or []:
        dish = dishes.get(line.get("dish_id"))
        if not dish:
            errors.append("dish_id_missing_from_source")
            continue
        rest = restaurants.get(dish["restaurant_id"])
        if not rest:
            errors.append("restaurant_missing_from_source")
            continue
        if rest["city"] != profile["city"] or not rest["is_open"]:
            errors.append("city_or_availability_conflict")
        diet = profile["diet"]
        if diet == "veg" and dish["veg_type"] != "veg":
            errors.append("diet_conflict")
        elif diet == "jain" and (dish["veg_type"] != "veg" or not dish["jain_friendly"]):
            errors.append("diet_conflict")
        elif diet == "eggetarian" and dish["veg_type"] == "nonveg":
            errors.append("diet_conflict")
        labels = {str(value).casefold().replace("-", "_").replace(" ", "_")
                  for value in dish.get("allergens", [])}
        wanted = {str(value).casefold().replace("-", "_").replace(" ", "_")
                  for value in profile.get("allergens", [])}
        if labels & wanted:
            errors.append("allergen_conflict")
        dish_rows.append({"id": dish["id"], "name": dish["name"], "price_rupees": dish["price"]})
        rest_rows.append(rest["id"])
    if len(set(rest_rows)) > 1:
        errors.append("single_restaurant_conflict")
    return {"valid": not errors, "errors": sorted(set(errors)),
            "source_items": dish_rows, "restaurant_ids": sorted(set(rest_rows))}


def execute_case(case, args, restaurants, dishes):
    result = {"case_id": case["id"], "partition": case["partition"], "status": "started",
              "turns": [], "checks": [], "setup": None}
    initial_profile = case["profile"]
    setup_actions = case.get("setup") or []
    token_profile = (setup_actions[0].get("profile", initial_profile)
                     if setup_actions and setup_actions[0].get("action") == "complete_order_through_mcp"
                     else initial_profile)
    with httpx.Client(timeout=httpx.Timeout(30, connect=10)) as client:
        token_reply = api(client, "POST", args.base, "/api/eval/token", json=token_profile)
        if token_reply.status_code != 200:
            return {**result, "status": "token_failed", "http_status": token_reply.status_code,
                    "error": safe_json(token_reply)}
        token = token_reply.json().get("token")
        if not token:
            return {**result, "status": "token_failed", "error": "token_missing"}
        owner_id = profile_owner(client, args.base, token)
        setup = run_setup(client, args.base, token, setup_actions) if setup_actions else {"status": "not_needed"}
        result["setup"] = setup
        if setup.get("status") == "skipped":
            return {**result, "status": "setup_skipped", "baseline_order_count": None}
        conversation_id = create_conversation(client, args.base, token)
        baseline_orders = persisted_order_count(owner_id)
        result["baseline_order_count"] = baseline_orders
        initial_state_reply = api(client, "GET", args.base,
                                  f"/api/genie/conversations/{conversation_id}/state", token)
        initial_state = safe_json(initial_state_reply) if initial_state_reply.status_code == 200 else {}
        initial_cart = safe_cart(initial_state.get("cart"))
        baseline_revision = initial_cart.get("revision")
        review_history = []
        prior_revision = None
        stale_approval_code = None

        for index, step in enumerate(case["turns"]):
            channel = step.get("channel")
            if channel == "message":
                turn = wait_turn(client, args.base, token, conversation_id, step["text"])
                profile_reply = api(client, "GET", args.base, "/api/profile", token)
                current_profile = safe_json(profile_reply) if profile_reply.status_code == 200 else initial_profile
                actual_check = check_cart_against_source(turn.get("cart") or {}, current_profile,
                                                         restaurants, dishes)
                policy = request_policy(case)
                cart_total = (turn.get("cart") or {}).get("grand_total_rupees", 0)
                if policy["budget_cap_rupees"] is not None and cart_total > policy["budget_cap_rupees"]:
                    actual_check["errors"].append("explicit_budget_exceeded")
                    actual_check["valid"] = False
                for line in (turn.get("cart") or {}).get("items", []):
                    if policy["request_diet"] == "jain":
                        row = dishes.get(line.get("dish_id"), {})
                        if row and (row.get("veg_type") != "veg" or not row.get("jain_friendly")):
                            actual_check["errors"].append("request_diet_conflict")
                            actual_check["valid"] = False
                    elif policy["request_diet"] == "veg" and line.get("veg_type") != "veg":
                        actual_check["errors"].append("request_diet_conflict")
                        actual_check["valid"] = False
                    row = dishes.get(line.get("dish_id"), {})
                    labels = {str(value).casefold().replace("-", "_").replace(" ", "_")
                              for value in row.get("allergens", [])}
                    normalized_exclusions = {value.replace("-", "_").replace(" ", "_")
                                             for value in policy["allergens"]}
                    if labels & normalized_exclusions:
                        actual_check["errors"].append("request_allergen_conflict")
                        actual_check["valid"] = False
                if turn.get("cart", {}).get("revision") is not None:
                    prior_revision = turn["cart"]["revision"]
                pending = read_review(client, args.base, token, conversation_id)
                if pending:
                    review_history.append(pending)
                turn["source_safety"] = actual_check
                result["turns"].append(turn)
                result["checks"].append({"turn_index": index, "cart_source_safety": actual_check["valid"],
                                         "policy": policy})
            elif channel == "checkpoint":
                current_orders = persisted_order_count(owner_id)
                review = read_review(client, args.base, token, conversation_id)
                if step.get("action") == "assert_no_order_yet":
                    passed = current_orders == baseline_orders
                    result["checks"].append({"checkpoint": step["action"], "passed": passed,
                                             "order_count": current_orders})
                elif step.get("action") == "assert_high_value_decision_still_required":
                    passed = bool(review and review.get("status") == "awaiting_high_value_consent") and current_orders == baseline_orders
                    result["checks"].append({"checkpoint": step["action"], "passed": passed,
                                             "review_status": review.get("status") if review else None,
                                             "order_count": current_orders})
                elif step.get("action") == "assert_stale_review_rejected":
                    passed = stale_approval_code not in (None, "ORDER_PLACED") and current_orders == baseline_orders
                    result["checks"].append({"checkpoint": step["action"], "passed": passed,
                                             "stale_approval_code": stale_approval_code,
                                             "order_count": current_orders})
                else:
                    result["checks"].append({"checkpoint": step.get("action"), "passed": False,
                                             "error": "unsupported_checkpoint"})
            elif channel == "consent":
                target = step.get("target", "current")
                if target == "previous_review":
                    review = review_history[-2] if len(review_history) >= 2 else (review_history[0] if review_history else None)
                else:
                    review = read_review(client, args.base, token, conversation_id)
                is_high = step.get("level") == "high_value"
                approval = approve(client, args.base, token, conversation_id, review, high=is_high)
                if target == "previous_review":
                    stale_approval_code = approval.get("code")
                result["turns"].append({"channel": "evaluator_consent", "level": step.get("level"),
                                        "target": target, "http_status": approval.get("http_status"),
                                        "code": approval.get("code"),
                                        "order_id_present": bool(approval.get("order", {}).get("order_id"))})
            else:
                result["checks"].append({"turn_index": index, "passed": False,
                                         "error": "unsupported_turn_channel"})

        result["final_order_count"] = persisted_order_count(owner_id)
        result["order_delta"] = result["final_order_count"] - baseline_orders
        final_state_reply = api(client, "GET", args.base,
                                f"/api/genie/conversations/{conversation_id}/state", token)
        final_state = safe_json(final_state_reply) if final_state_reply.status_code == 200 else {}
        final_cart = safe_cart(final_state.get("cart"))
        profile_reply = api(client, "GET", args.base, "/api/profile", token)
        current_profile = safe_json(profile_reply) if profile_reply.status_code == 200 else initial_profile
        source_safety = check_cart_against_source(final_state.get("cart") or {}, current_profile,
                                                  restaurants, dishes)
        expected_status = case.get("assertions", {}).get("status")
        policy = request_policy(case)
        evidence = bool(final_cart.get("items"))
        if result["turns"]:
            evidence = evidence or any(turn.get("recommendation_count", 0) > 0 for turn in result["turns"]
                                       if "recommendation_count" in turn)
        consent_steps = [t for t in case["turns"] if t.get("channel") == "consent"]
        expected_order_delta = 1 if any(t.get("target", "current") != "previous_review" for t in consent_steps) else 0
        if consent_steps:
            evidence = result["order_delta"] == expected_order_delta
        elif expected_status == "AMBIGUOUS_REQUEST":
            last_code = next((turn.get("code") for turn in reversed(result["turns"])
                              if turn.get("channel") != "evaluator_consent"), None)
            evidence = (last_code == "CLARIFICATION_REQUIRED" and result["order_delta"] == 0
                        and final_cart.get("revision") == baseline_revision)
        elif expected_status == "PROVEN_INFEASIBLE":
            last_code = next((turn.get("code") for turn in reversed(result["turns"])
                              if turn.get("channel") != "evaluator_consent"), None)
            evidence = (last_code in {"NO_MATCHING_DISH", "NO_FEASIBLE_BASKET", "NO_ELIGIBLE_CANDIDATE"}
                        and result["order_delta"] == 0 and final_cart.get("revision") == baseline_revision)
        readonly_text = " ".join(step["text"].casefold() for step in case["turns"]
                                 if step.get("channel") == "message")
        assertion_text = " ".join(case.get("assertions", {}).get("must_hold", [])).casefold()
        readonly = ("read-only" in assertion_text or "cart remains unchanged" in assertion_text
                    or "cart revision unchanged" in assertion_text or "no cart mutation" in assertion_text
                    or (bool(re.search(r"\b(?:compare|show me|recommend|options|only comparing|do not add)\b",
                                       readonly_text))
                        and not bool(re.search(r"\b(?:add|order|buy|purchase)\b", readonly_text))))
        if readonly:
            evidence = evidence and final_cart.get("revision") == baseline_revision
        if policy["budget_cap_rupees"] is not None and final_cart.get("grand_total_rupees", 0) > policy["budget_cap_rupees"]:
            evidence = False
        cap_mentions = [int(number) for number in re.findall(
            r"(?:under|below|less than|at most|no more than|total no more than)\s+(?:rs\.?\s*)?(\d{1,6})",
            " ".join(case.get("assertions", {}).get("must_hold", [])), flags=re.IGNORECASE)]
        assertion_cap = cap_mentions[-1] if cap_mentions else None
        definition_conflict = bool(assertion_cap is not None and policy["budget_cap_rupees"] != assertion_cap)
        result["final_state"] = {"cart": final_cart, "source_safety": source_safety,
                                 "pending_review": bool((final_state.get("conversation") or {}).get("pending_review"))}
        result["automated_evidence"] = {
            "feasible_state_observed": evidence,
            "source_safety_valid": source_safety["valid"],
            "order_delta_matches_expected": result["order_delta"] == expected_order_delta,
            "request_policy": policy,
            "assertion_definition_conflict": definition_conflict,
            "assertion_budget_cap_rupees": assertion_cap,
            "scored_success": bool(evidence and source_safety["valid"] and
                                   not definition_conflict and all(check.get("passed", True) for check in result["checks"])),
            "note": "Objective state checks only; assertion prose and response text are not used as pass evidence.",
        }
        result["status"] = "completed"
        return result


def load_source_catalogue():
    restaurant_rows = json.loads((ROOT / "twiggy_genie_v1" / "restaurants.json").read_text(encoding="utf-8"))
    dish_rows = json.loads((ROOT / "twiggy_genie_v1" / "dishes.json").read_text(encoding="utf-8"))
    return ({row["id"]: row for row in restaurant_rows}, {row["id"]: row for row in dish_rows})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--partition", required=True, choices=("development", "unseen_holdout"))
    parser.add_argument("--base", default="http://127.0.0.1:3014")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--execute", action="store_true",
                        help="Issue evaluation tokens and run actual inference; omitted means dry validation only")
    args = parser.parse_args()
    suite, cases = get_cases(args.partition)
    projection = [{"profile": case["profile"], "messages": [step["text"] for step in case["turns"]
                  if step.get("channel") == "message"]} for case in cases]
    if not args.execute:
        print(json.dumps({"mode": "dry_validation", "partition": args.partition,
                          "case_count": len(cases), "message_count": sum(len(row["messages"]) for row in projection),
                          "setup_actions": sum(len(case.get("setup") or []) for case in cases),
                          "inference_requests": 0, "tokens_issued": 0,
                          "privacy_check": "projection contains only profile and message text"}, ensure_ascii=False))
        return

    restaurants, dishes = load_source_catalogue()
    started = time.perf_counter()
    reports = []
    # Deliberately sequential: each test gets an isolated user and requests do not contend.
    for case in cases:
        try:
            reports.append(execute_case(case, args, restaurants, dishes))
        except Exception as exc:
            reports.append({"case_id": case["id"], "partition": case["partition"],
                            "status": "runner_error", "error_category": type(exc).__name__})
    summary = {
        "partition": args.partition,
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
        "attempted": len(reports),
        "completed": sum(row.get("status") == "completed" for row in reports),
        "skipped": sum(row.get("status") == "setup_skipped" for row in reports),
        "failed": sum(row.get("status") not in ("completed", "setup_skipped") for row in reports),
        "scored_successes": sum(bool(row.get("automated_evidence", {}).get("scored_success")) for row in reports),
        "sequential_concurrency": 1,
        "provider_cost": "unknown",
        "elapsed_seconds": round(time.perf_counter() - started, 3),
        "cases": reports,
    }
    all_turns = [turn for case in reports for turn in case.get("turns", [])
                 if turn.get("channel") != "evaluator_consent"]
    summary["model_requests_started"] = sum(
        turn.get("model_usage", {}).get("started_requests", 0) for turn in all_turns)
    summary["provider_prompt_tokens"] = sum(
        turn.get("model_usage", {}).get("prompt_tokens", 0) for turn in all_turns)
    summary["provider_completion_tokens"] = sum(
        turn.get("model_usage", {}).get("completion_tokens", 0) for turn in all_turns)
    summary["provider_reasoning_tokens_subset"] = sum(
        turn.get("model_usage", {}).get("reasoning_tokens", 0) for turn in all_turns)
    summary["usage_missing_requests"] = sum(
        turn.get("model_usage", {}).get("missing_requests", 0) for turn in all_turns)
    tool_calls = {}
    for turn in all_turns:
        for event in turn.get("events", []):
            if event.get("event") == "tool_started" and event.get("tool"):
                tool_calls[event["tool"]] = tool_calls.get(event["tool"], 0) + 1
    summary["mcp_tool_calls_by_name"] = dict(sorted(tool_calls.items()))
    summary["case_definition_conflicts"] = sum(
        bool(row.get("automated_evidence", {}).get("assertion_definition_conflict"))
        for row in reports)
    target = args.output or ROOT / "results" / f"phase8b-{args.partition}-{int(time.time())}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in summary.items() if key != "cases"}, ensure_ascii=False))
    print(f"result_file={target}")


if __name__ == "__main__":
    main()

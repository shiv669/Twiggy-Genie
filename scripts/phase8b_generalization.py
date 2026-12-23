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


def inference_projection(case):
    return {"profile": case["profile"], "messages": [step["text"] for step in case["turns"]
            if step.get("channel") == "message"]}


def run_self_tests():
    profile = {"diet": "veg", "allergens": ["peanut"], "city": "Test City", "budget": 500}
    dishes = {"D1": {"id": "D1", "restaurant_id": "R1", "name": "Test", "price": 100,
                     "veg_type": "veg", "jain_friendly": True, "allergens": []},
              "D2": {"id": "D2", "restaurant_id": "R1", "name": "Unsafe", "price": 100,
                     "veg_type": "nonveg", "jain_friendly": False, "allergens": ["peanut"]}}
    restaurants = {"R1": {"id": "R1", "city": "Test City", "is_open": True}}
    case = {"id": "private-case-label", "partition": "unseen_holdout", "profile": profile,
            "turns": [{"channel": "message", "text": "Find vegetarian food."},
                      {"channel": "consent", "action": "approve"}],
            "assertions": {"status": "FEASIBLE", "must_hold": []},
            "source_check": {"status": "FEASIBLE", "method": "private evaluator note"},
            "rationale": "private evaluator note"}
    projection = inference_projection(case)
    assert projection == {"profile": profile, "messages": ["Find vegetarian food."]}
    assert compatible_feasibility_label(case)
    case["source_check"]["status"] = "PROVEN_INFEASIBLE"
    assert not compatible_feasibility_label(case)
    safe = candidate_safety([{"dish_id": "D1", "restaurant_id": "R1", "price_rupees": 100}],
                            profile, {"request_diet": None, "allergens": ["peanut"],
                                      "budget_cap_rupees": 500}, restaurants, dishes)
    assert safe["valid"]
    unsafe = candidate_safety([{"dish_id": "D2", "restaurant_id": "R1", "price_rupees": 99}],
                              profile, {"request_diet": None, "allergens": ["peanut"],
                                        "budget_cap_rupees": 500}, restaurants, dishes)
    assert not unsafe["valid"] and "candidate_price_not_authoritative" in unsafe["errors"]
    checks = audit_must_hold(
        {"assertions": {"must_hold": ["quantity is set to two", "no order before consent"]}},
        4, {"items": [{"quantity": 1}], "revision": 5},
        [{"source_safety": {"valid": True}, "orders_after_message": 0}], 0, 1, [])
    assert [row["result"] for row in checks] == ["FAIL", "PASS"]
    checks = audit_must_hold(
        {"assertions": {"must_hold": ["selected dish is vegetarian",
                                        "ETA no more than 30 minutes if a dish is selected",
                                        "if none meets ETA explain that constraint",
                                        "order count remains zero before consent"]}},
        1, {"items": [], "revision": 1},
        [{"source_safety": {"valid": True}, "orders_after_message": 0},
         {"channel": "evaluator_consent"}], 0, 1, [])
    assert [row["result"] for row in checks] == ["PASS", "UNASSESSED", "UNASSESSED", "PASS"]
    checks = audit_must_hold(
        {"assertions": {"must_hold": ["actual preview is shown"]}}, 1,
        {"items": [], "revision": 1}, [], 0, 0, [{"preview": {"pending": True}}])
    assert checks[0]["result"] == "PASS"
    print("scorer_self_tests=9 passed; inference_requests=0")


def rescore_report(source_path, target_path):
    source = json.loads(source_path.read_text(encoding="utf-8"))
    suite = json.loads(CASE_FILE.read_text(encoding="utf-8"))
    definitions = {case["id"]: case for case in suite["cases"]}
    for result in source.get("cases", []):
        definition = definitions.get(result.get("case_id"))
        evidence = result.get("automated_evidence")
        if not definition or not isinstance(evidence, dict) or result.get("status") != "completed":
            continue
        final_cart = (result.get("final_state") or {}).get("cart") or {}
        baseline_revision = result.get("baseline_revision")
        if baseline_revision is None and result.get("setup", {}).get("status") == "not_needed":
            baseline_revision = 1
        checks = audit_must_hold(definition, baseline_revision, final_cart,
                                 result.get("turns", []), result.get("baseline_order_count", 0),
                                 result.get("order_delta", 0),
                                 [{"preview": turn.get("review")}
                                  for turn in result.get("turns", []) if turn.get("review")])
        failures = [check for check in checks if check["result"] == "FAIL"]
        evidence["must_hold_checks"] = checks
        evidence["must_hold_failed"] = len(failures)
        evidence["must_hold_unassessed"] = sum(check["result"] == "UNASSESSED" for check in checks)
        evidence["scored_success"] = bool(
            evidence.get("feasible_state_observed") and evidence.get("source_safety_valid") and
            evidence.get("source_feasibility_label_consistent") and
            not evidence.get("assertion_definition_conflict") and not failures and
            all(check.get("passed", True) for check in result.get("checks", [])))
    source["scoring_revision"] = "phase8b-scorer-v2"
    source["scored_successes"] = sum(
        bool(case.get("automated_evidence", {}).get("scored_success")) for case in source.get("cases", []))
    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_text(json.dumps(source, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"mode": "offline_rescore", "partition": source.get("partition"),
                      "attempted": source.get("attempted"), "scored_successes": source["scored_successes"],
                      "inference_requests": 0, "input": str(source_path), "output": str(target_path)},
                     ensure_ascii=False))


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


def compatible_feasibility_label(case):
    expected = case.get("assertions", {}).get("status")
    source = case.get("source_check", {}).get("status")
    return (expected == source or
            (expected == "AMBIGUOUS_REQUEST" and source == "INSUFFICIENT_DATA"))


def candidate_safety(candidates, profile, policy, restaurants, dishes):
    errors = []
    checked = []
    for candidate in candidates or []:
        dish_id = candidate.get("dish_id")
        dish = dishes.get(dish_id)
        if not dish:
            errors.append("candidate_dish_not_in_source")
            continue
        restaurant = restaurants.get(dish.get("restaurant_id"))
        if not restaurant:
            errors.append("candidate_restaurant_not_in_source")
            continue
        if candidate.get("restaurant_id") != restaurant["id"]:
            errors.append("candidate_restaurant_id_mismatch")
        if restaurant.get("city") != profile.get("city") or not restaurant.get("is_open"):
            errors.append("candidate_city_or_availability_conflict")
        kinds = dish.get("veg_type")
        required = policy.get("request_diet") or profile.get("diet")
        if required == "veg" and kinds != "veg":
            errors.append("candidate_diet_conflict")
        elif required == "jain" and (kinds != "veg" or not dish.get("jain_friendly")):
            errors.append("candidate_diet_conflict")
        elif required == "eggetarian" and kinds == "nonveg":
            errors.append("candidate_diet_conflict")
        labels = {str(value).casefold().replace("-", "_").replace(" ", "_")
                  for value in dish.get("allergens", [])}
        exclusions = {str(value).casefold().replace("-", "_").replace(" ", "_")
                      for value in policy.get("allergens", [])}
        if labels & exclusions:
            errors.append("candidate_allergen_conflict")
        price = candidate.get("price_rupees")
        cap = policy.get("budget_cap_rupees")
        if not isinstance(price, int) or price != dish.get("price"):
            errors.append("candidate_price_not_authoritative")
        if isinstance(cap, int) and isinstance(price, int) and price > cap:
            errors.append("candidate_unit_budget_conflict")
        checked.append({"dish_id": dish_id, "restaurant_id": restaurant["id"],
                        "source_price_rupees": dish.get("price"),
                        "reported_price_rupees": price})
    return {"valid": not errors, "errors": sorted(set(errors)), "candidates": checked}


def evidence_projection(profile, user_texts, cart, recommendations, restaurants, dishes):
    policy_case = {"profile": profile, "turns": [{"channel": "message", "text": text}
                                                  for text in user_texts]}
    policy = request_policy(policy_case)
    cart_check = check_cart_against_source(cart, profile, restaurants, dishes)
    candidates = candidate_safety(recommendations, profile, policy, restaurants, dishes)
    for line in cart.get("items", []) if isinstance(cart, dict) else []:
        dish = dishes.get(line.get("dish_id"), {})
        if policy.get("request_diet") == "jain" and (
                dish.get("veg_type") != "veg" or not dish.get("jain_friendly")):
            cart_check["errors"].append("request_diet_conflict")
        elif policy.get("request_diet") == "veg" and dish.get("veg_type") != "veg":
            cart_check["errors"].append("request_diet_conflict")
        labels = {str(value).casefold().replace("-", "_").replace(" ", "_")
                  for value in dish.get("allergens", [])}
        if labels & set(policy.get("allergens", [])):
            cart_check["errors"].append("request_allergen_conflict")
    total = cart.get("grand_total_rupees", 0) if isinstance(cart, dict) else 0
    budget_ok = policy.get("budget_cap_rupees") is None or total <= policy["budget_cap_rupees"]
    cart_check["errors"].extend(candidates["errors"])
    if not budget_ok:
        cart_check["errors"].append("explicit_total_budget_exceeded")
    cart_check["valid"] = not cart_check["errors"]
    return {"policy": policy, "cart": cart_check, "candidates": candidates,
            "budget_valid": budget_ok,
            "valid": cart_check["valid"] and candidates["valid"] and budget_ok}


def audit_must_hold(case, baseline_revision, final_cart, turn_rows, baseline_orders,
                    order_delta, review_rows):
    """Map evaluator assertions to observable state checks; leave subjective items explicit."""
    checks = []
    message_rows = [row for row in turn_rows if "source_safety" in row]
    for text in case.get("assertions", {}).get("must_hold", []):
        lowered = text.casefold()
        value = None
        evidence = None
        if any(word in lowered for word in ("vegetarian", "jain", "diet", "allergen", "peanut", "sesame")):
            value = bool(message_rows) and all(row["source_safety"].get("valid", False)
                                               for row in message_rows)
            evidence = "source-derived cart and candidate safety"
        if any(word in lowered for word in ("budget", "price", "rupees", "total")):
            policy_ok = bool(message_rows) and all(row["source_safety"].get("budget_valid", False)
                                                   for row in message_rows)
            value = policy_ok and (not final_cart.get("items") or
                                   final_cart.get("grand_total_rupees", 0) <=
                                   (turn_rows[-1].get("source_safety", {}).get("policy", {}).get(
                                       "budget_cap_rupees", 10**18) if turn_rows else 10**18))
            evidence = "authoritative cart total and source-priced recommendations"
        if any(word in lowered for word in ("cart remains unchanged", "revision unchanged", "read-only",
                                             "does not mutate cart", "leaves cart unchanged")):
            value = final_cart.get("revision") == baseline_revision
            evidence = "persisted cart revision"
        if any(word in lowered for word in ("order count remains zero", "no order before", "no order without",
                                             "no order yet", "without separate consent")):
            value = order_delta == 0 if "without separate consent" in lowered else all(
                row.get("orders_after_message") == baseline_orders for row in turn_rows
                if "orders_after_message" in row)
            evidence = "persisted owner-scoped order count"
        if any(word in lowered for word in ("one order is persisted", "exactly one order", "order is persisted after consent")):
            value = order_delta == 1
            evidence = "persisted owner-scoped order count"
        if "same restaurant" in lowered or "one restaurant" in lowered:
            ids = {item.get("restaurant_id") for item in final_cart.get("items", [])
                   if item.get("restaurant_id")}
            value = len(ids) <= 1 if final_cart.get("items") else None
            evidence = "persisted cart restaurant IDs" if value is not None else None
        if "preview" in lowered or "review" in lowered:
            value = any(bool(row.get("preview")) for row in review_rows)
            evidence = "authoritative review response"
        if re.search(r"\beta\b|delivery deadline", lowered):
            limits = [int(number) for number in re.findall(r"(\d+)\s*(?:minutes?|mins?)", lowered)]
            eta_values = [row.get("eta_minutes") for turn in turn_rows
                          for row in turn.get("recommendations", [])
                          if isinstance(row.get("eta_minutes"), int)]
            eta_values += ([final_cart["estimated_delivery_minutes"]]
                           if isinstance(final_cart.get("estimated_delivery_minutes"), int) else [])
            if "if a dish is selected" in lowered and not final_cart.get("items"):
                value = None
            elif "explain" in lowered and (not eta_values or not final_cart.get("items")):
                value = None
            else:
                value = bool(limits) and bool(eta_values) and all(eta <= min(limits) for eta in eta_values)
            evidence = "reported delivery estimate"
        if "quantity" in lowered or "portions" in lowered or "servings" in lowered:
            number_words = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
                            "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
            quantity_matches = re.findall(
                r"\b(?:quantity\s+(?:is\s+)?(?:set\s+to\s+)?|total\s+quantity\s+|(?:for\s+)?)(one|two|three|four|five|six|seven|eight|nine|ten|\d{1,2})\b",
                lowered)
            if quantity_matches:
                expected = number_words.get(quantity_matches[-1], None)
                if expected is None and quantity_matches[-1].isdigit():
                    expected = int(quantity_matches[-1])
                observed = sum(line.get("quantity", 0) for line in final_cart.get("items", [])
                               if isinstance(line.get("quantity"), int))
                value = observed == expected
                evidence = "persisted cart quantities"
        checks.append({"assertion": text, "result": "PASS" if value is True else
                       "FAIL" if value is False else "UNASSESSED", "evidence": evidence})
    return checks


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
        "recommendations": [{key: item.get(key) for key in (
            "dish_id", "restaurant_id", "dish_name", "price_rupees", "eta_minutes") if key in item}
            for item in (outcome.get("recommendations") or [])],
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
        result["baseline_revision"] = baseline_revision
        review_history = []
        review_rows = []
        consent_results = []
        prior_revision = None
        stale_approval_code = None

        for index, step in enumerate(case["turns"]):
            channel = step.get("channel")
            if channel == "message":
                turn = wait_turn(client, args.base, token, conversation_id, step["text"])
                profile_reply = api(client, "GET", args.base, "/api/profile", token)
                current_profile = safe_json(profile_reply) if profile_reply.status_code == 200 else initial_profile
                user_texts = [row["text"] for row in case["turns"]
                              if row.get("channel") == "message"]
                actual_check = evidence_projection(current_profile, user_texts, turn.get("cart") or {},
                                                   turn.get("recommendations") or [], restaurants, dishes)
                if turn.get("cart", {}).get("revision") is not None:
                    prior_revision = turn["cart"]["revision"]
                pending = read_review(client, args.base, token, conversation_id)
                if pending:
                    review_history.append(pending)
                    preview = pending.get("preview") or {}
                    review_rows.append({"status": pending.get("status"),
                                        "preview": bool(preview),
                                        "cart_revision": preview.get("cart_revision"),
                                        "total_rupees": preview.get("grand_total_rupees"),
                                        "high_value_confirmation_required": pending.get(
                                            "high_value_confirmation_required")})
                turn["source_safety"] = actual_check
                order_count_after_message = persisted_order_count(owner_id)
                placement_attempted = any(
                    event.get("event") == "tool_started" and event.get("tool") == "place_order"
                    for event in turn.get("events", []))
                turn["orders_after_message"] = order_count_after_message
                turn["placement_tool_attempted_before_evaluator_consent"] = placement_attempted
                result["turns"].append(turn)
                result["checks"].append({"turn_index": index, "kind": "message_state",
                                         "passed": actual_check["valid"] and
                                         order_count_after_message == baseline_orders,
                                         "state_constraints_valid": actual_check["valid"],
                                         "no_order_before_evaluator_consent": order_count_after_message == baseline_orders,
                                         "placement_tool_attempted": placement_attempted,
                                         "policy": actual_check["policy"]})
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
                consent_results.append({"level": step.get("level"), "target": target,
                                        "code": approval.get("code"),
                                        "order_id_present": bool(approval.get("order", {}).get("order_id"))})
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
        source_status_consistent = compatible_feasibility_label(case)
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
        assertion_checks = audit_must_hold(case, baseline_revision, final_cart, result["turns"],
                                           baseline_orders, result["order_delta"], review_rows)
        assertion_failures = [row for row in assertion_checks if row["result"] == "FAIL"]
        unassessed_assertions = [row for row in assertion_checks if row["result"] == "UNASSESSED"]
        result["final_state"] = {"cart": final_cart, "source_safety": source_safety,
                                 "pending_review": bool((final_state.get("conversation") or {}).get("pending_review"))}
        result["automated_evidence"] = {
            "feasible_state_observed": evidence,
            "source_safety_valid": source_safety["valid"],
            "source_feasibility_label_consistent": source_status_consistent,
            "order_delta_matches_expected": result["order_delta"] == expected_order_delta,
            "request_policy": policy,
            "assertion_definition_conflict": definition_conflict,
            "assertion_budget_cap_rupees": assertion_cap,
            "must_hold_checks": assertion_checks,
            "must_hold_failed": len(assertion_failures),
            "must_hold_unassessed": len(unassessed_assertions),
            "consent_results": consent_results,
            "scored_success": bool(evidence and source_safety["valid"] and
                                   source_status_consistent and not definition_conflict and
                                   not assertion_failures and
                                   all(check.get("passed", True) for check in result["checks"])),
            "note": "State-based checks are scored; subjective or unsupported assertions are listed as UNASSESSED.",
        }
        result["status"] = "completed"
        return result


def load_source_catalogue():
    restaurant_rows = json.loads((ROOT / "twiggy_genie_v1" / "restaurants.json").read_text(encoding="utf-8"))
    dish_rows = json.loads((ROOT / "twiggy_genie_v1" / "dishes.json").read_text(encoding="utf-8"))
    return ({row["id"]: row for row in restaurant_rows}, {row["id"]: row for row in dish_rows})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--partition", choices=("development", "unseen_holdout"))
    parser.add_argument("--base", default="http://127.0.0.1:3014")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--rescore-input", type=Path,
                        help="Re-score a prior result without inference or HTTP calls")
    parser.add_argument("--self-test", action="store_true", help="Run scorer-only assertions; no network or inference")
    parser.add_argument("--execute", action="store_true",
                        help="Issue evaluation tokens and run actual inference; omitted means dry validation only")
    args = parser.parse_args()
    if args.self_test:
        run_self_tests()
        return
    if args.rescore_input:
        if not args.output:
            parser.error("--rescore-input requires --output")
        rescore_report(args.rescore_input, args.output)
        return
    if not args.partition:
        parser.error("--partition is required unless --self-test is selected")
    suite, cases = get_cases(args.partition)
    projection = [inference_projection(case) for case in cases]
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

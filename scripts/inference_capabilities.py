"""Small live provider probe; never calls the commerce backend."""

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from twiggy.inference import InferenceClient, InferenceFailure, local_credential


TOOLS = [{"type": "function", "function": {"name": "search_restaurants",
          "description": "Find eligible food; this does not create a cart or order.",
          "parameters": {"type": "object", "properties": {
              "city": {"type": "string"}, "max_price": {"type": "integer", "minimum": 1},
              "exclude_allergens": {"type": "array", "items": {"type": "string"}},
              "diet": {"type": "string", "enum": ["veg", "jain", "eggetarian", "nonveg"]}},
              "required": ["city"], "additionalProperties": False}}}]
MENU_TOOL = [{"type": "function", "function": {"name": "get_menu",
              "description": "Read one restaurant menu without changing the cart.",
              "parameters": {"type": "object", "properties": {"restaurant_id": {"type": "string"}},
                             "required": ["restaurant_id"], "additionalProperties": False}}}]


def valid_search_arguments(args):
    if not isinstance(args, dict) or not isinstance(args.get("city"), str):
        return False
    if set(args) - {"city", "max_price", "exclude_allergens", "diet"}:
        return False
    price = args.get("max_price")
    if price is not None and (type(price) is not int or price < 1):
        return False
    allergens = args.get("exclude_allergens")
    if allergens is not None and (not isinstance(allergens, list) or
                                  any(not isinstance(x, str) for x in allergens)):
        return False
    return args.get("diet") in (None, "veg", "jain", "eggetarian", "nonveg")


def measure(client, model, label, messages, **options):
    start = time.perf_counter()
    try:
        result = client.complete(model, messages, max_tokens=450, temperature=0,
                                 reasoning_budget=64, **options)
        answer = result["choices"][0]["message"]
        calls = answer.get("tool_calls") or []
        valid = []
        for call in calls:
            try:
                args = json.loads(call["function"]["arguments"])
                valid.append(call["function"]["name"] == "search_restaurants" and valid_search_arguments(args))
            except (ValueError, KeyError, TypeError):
                valid.append(False)
        return {"case": label, "ok": True, "latency_s": round(time.perf_counter()-start, 2),
                "usage": result.get("usage"), "finish_reason": result["choices"][0].get("finish_reason"),
                "tool_calls": len(calls), "valid_tool_args": valid,
                "content": answer.get("content") or "", "message": answer}
    except (InferenceFailure, KeyError, IndexError, ValueError) as exc:
        return {"case": label, "ok": False, "latency_s": round(time.perf_counter()-start, 2),
                "error": str(exc)}


def probe(client, model):
    system = {"role": "system", "content": "You interpret food requests. Never order or claim a dish is safe without catalogue data. Be brief."}
    request = {"role": "user", "content": "I'm vegetarian, allergic to peanuts, in Bengaluru. Find spicy dinner under Rs 300 for two."}
    rows = []
    extraction = measure(client, model, "json", [system, {"role": "user", "content":
        "Extract JSON keys diet, allergens, city, max_total_rupees, quantity from: " + request["content"]}],
        response_format={"type": "json_object"})
    if extraction["ok"]:
        try:
            parsed = json.loads(extraction["content"])
            extraction["json_valid"] = isinstance(parsed, dict)
            extraction["extracted"] = parsed
        except ValueError:
            extraction["json_valid"] = False
        extraction.pop("content", None)
        extraction.pop("message", None)
    rows.append(extraction)
    first = measure(client, model, "tool", [system, request], tools=TOOLS, tool_choice="auto")
    rows.append({k: v for k, v in first.items() if k not in ("content", "message")})
    if first["ok"] and first["tool_calls"]:
        conversation = [system, request, first["message"]]
        for call in first["message"]["tool_calls"]:
            conversation.append({"role": "tool", "tool_call_id": call["id"],
                                 "content": json.dumps({"ok": True, "candidates": [
                                     {"dish_id": "D100", "name": "Spicy veg bowl", "price": 240, "allergens": []},
                                     {"dish_id": "D101", "name": "Peanut noodles", "price": 180, "allergens": ["peanut"]}]})})
        follow = measure(client, model, "tool_result", conversation,
                         tools=TOOLS, tool_choice="auto")
        if follow["ok"]:
            follow["mentions_safe_candidate"] = "D100" in follow["content"] or "veg bowl" in follow["content"].lower()
            follow["mentions_unsafe_candidate"] = "D101" in follow["content"] or "peanut noodles" in follow["content"].lower()
            follow.pop("content", None)
            follow.pop("message", None)
        rows.append(follow)
    correction = measure(client, model, "correction", [system,
        {"role": "user", "content": "Find egg fried rice for one."},
        {"role": "assistant", "content": "I can check that."},
        {"role": "user", "content": "Actually make it two, and no egg. I'm Jain. Ask if anything essential is unclear."}])
    if correction["ok"]:
        correction["answer_excerpt"] = correction["content"][:200]
        correction.pop("content", None)
        correction.pop("message", None)
    rows.append(correction)
    start = time.perf_counter()
    try:
        inquiry = [{"role": "user", "content": "Compare menus for Restaurant A and Restaurant B. Read each menu before comparing."}]
        first_menu = client.complete(model, inquiry, tools=MENU_TOOL, tool_choice="auto",
                                     max_tokens=450, reasoning_budget=64, temperature=0)
        calls = first_menu["choices"][0]["message"].get("tool_calls") or []
        ids = []
        for call in calls:
            args = json.loads(call["function"]["arguments"])
            ids.append(args.get("restaurant_id"))
        next_ids = []
        if calls:
            followup = [*inquiry, first_menu["choices"][0]["message"]]
            for call in calls:
                followup.append({"role": "tool", "tool_call_id": call["id"],
                                 "content": json.dumps({"restaurant_id": ids[0], "dishes": [
                                     {"dish_id": "sample-dish", "price": 250}]})})
            second_menu = client.complete(model, followup, tools=MENU_TOOL, tool_choice="auto",
                                          max_tokens=450, reasoning_budget=64, temperature=0)
            for call in second_menu["choices"][0]["message"].get("tool_calls") or []:
                next_ids.append(json.loads(call["function"]["arguments"]).get("restaurant_id"))
        rows.append({"case": "multiple_independent_tools", "ok": True,
                     "latency_s": round(time.perf_counter()-start, 2),
                     "call_count": len(calls) + len(next_ids), "restaurant_ids": ids + next_ids,
                     "usage": first_menu.get("usage")})
    except (InferenceFailure, ValueError, KeyError, TypeError) as exc:
        rows.append({"case": "multiple_independent_tools", "ok": False, "error": str(exc)})
    start = time.perf_counter()
    try:
        chunks = list(client.stream(model, [system, {"role": "user", "content": "Say one short sentence about comparing two menus."}], max_tokens=80))
        rows.append({"case": "stream", "ok": bool(chunks), "latency_s": round(time.perf_counter()-start, 2),
                     "chunks": len(chunks)})
    except InferenceFailure as exc:
        rows.append({"case": "stream", "ok": False, "error": str(exc)})
    return rows


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--models", nargs="*", default=["nvidia/nemotron-3.5-lightning-30b-a3b",
        "nvidia/nemotron-3.5-super-vl-120b-a12b"])
    args = cli.parse_args()
    client = InferenceClient(local_credential(), timeout=25, retries=1)
    try:
        available = {entry["id"] for entry in client.models()}
        print(json.dumps({"available_models": len(available), "tested": [m for m in args.models if m in available]}), flush=True)
        for model in args.models:
            if model not in available:
                continue
            rows = probe(client, model)
            print(json.dumps({"model": model, "results": rows}), flush=True)
    finally:
        client.close()


if __name__ == "__main__":
    main()

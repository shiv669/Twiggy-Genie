"""Local authenticated Genie conversation API; commerce always uses MCP."""
from __future__ import annotations

import asyncio
import json
import os
import threading
import time
import traceback
import uuid
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx2
from fastapi import APIRouter, Depends, Header
from fastapi.responses import StreamingResponse
from mcp import Client
from pydantic import BaseModel, ConfigDict, Field
from psycopg.types.json import Jsonb

from commerce import CommerceError, authenticate, get_profile
from db import connect
from twiggy.agent import Fact, Session, new_ledger, unwrap
from twiggy.inference import InferenceClient, InferenceFailure, configured_client
from context import recommendation_context
from preferences import preference_memory
from inference_budget import InferenceBudgetExhausted, reserve_daily_capacity


router = APIRouter(prefix="/api/genie", tags=["genie"])
MCP_URL = os.getenv("GENIE_MCP_URL", "http://127.0.0.1:3001/mcp")
MODEL = os.getenv("GENIE_MODEL", {
    "nvidia": "nvidia/nemotron-3.5-super-vl-120b-a12b",
    "vercel_gateway": "nvidia/nemotron-3.5-super-vl",
    "groq": "openai/gpt-oss-120b",
    "gemini": "models/gemini-3.5-flash-lite",
    "openrouter": "prime-intellect/intellect-4:free",
}.get(os.getenv("GENIE_PROVIDER", "groq").strip().lower(), "openai/gpt-oss-120b"))
MAX_MESSAGE = min(2000, max(100, int(os.getenv("GENIE_MAX_MESSAGE", "1200"))))
MAX_HISTORY = min(12, max(2, int(os.getenv("GENIE_HISTORY_TURNS", "8"))))
MAX_MODEL_REQUESTS = min(8, max(1, int(os.getenv("GENIE_MODEL_REQUESTS", "3"))))
MAX_TOOL_CALLS = min(40, max(4, int(os.getenv("GENIE_TOOL_CALLS", "20"))))
TURNS_PER_MINUTE = min(30, max(2, int(os.getenv("GENIE_TURNS_PER_MINUTE", "8"))))
TURN_LEASE_SECONDS = 180
inference_slots = threading.BoundedSemaphore(value=2)
review_lock = threading.Lock()
review_secrets: dict[str, dict] = {}
active_tasks: set[asyncio.Task] = set()


class Bearer(httpx2.Auth):
    def __init__(self, token):
        self.token = token

    def auth_flow(self, request):
        request.headers["Authorization"] = "Bearer " + self.token
        yield request


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class MessageInput(Strict):
    text: str = Field(min_length=1, max_length=2000)
    request_id: str = Field(min_length=8, max_length=100)
    expected_revision: int | None = Field(default=None, ge=1)


class ApprovalInput(Strict):
    cart_revision: int = Field(ge=1)
    total_rupees: int = Field(ge=0, le=100000)


class CartQuantityInput(Strict):
    quantity: int = Field(ge=0, le=20)
    expected_revision: int = Field(ge=0)


class PreferenceSettingInput(Strict):
    enabled: bool
    reset: bool = False


def user_auth(authorization: str | None = Header(default=None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise CommerceError("UNAUTHORIZED", 401)
    token = authorization[7:]
    return authenticate(token), token


def conversation_row(conn, user_id, conversation_id, lock=False):
    suffix = " FOR UPDATE" if lock else ""
    row = conn.execute("SELECT * FROM genie_conversations WHERE id=%s AND user_id=%s" + suffix,
                       (conversation_id, user_id)).fetchone()
    if not row:
        raise CommerceError("CONVERSATION_NOT_FOUND", 404)
    return row


def public_conversation(row):
    review = row["pending_review"]
    if review:
        review = dict(review)
        with review_lock:
            secret = review_secrets.get(review["review_id"])
        if not secret or time.monotonic() > secret["expires_at"]:
            review["status"] = "requires_fresh_preview"
    return {"id": str(row["id"]), "title": row["title"], "revision": row["revision"],
            "state": row["ledger"], "pending_review": review, "last_order": row["last_order"],
            "active_turn_id": str(row["busy_turn_id"]) if row["busy_turn_id"] else None,
            "updated_at": row["updated_at"].isoformat()}


def append_event(conversation_id, turn_id, kind, payload=None):
    safe = payload or {}
    with connect() as conn:
        conn.execute("INSERT INTO genie_events(conversation_id,turn_id,event_type,payload) VALUES (%s,%s,%s,%s)",
                     (conversation_id, turn_id, kind, Jsonb(safe)))


def ledger_dump(ledger):
    return {"constraints": {key: asdict(fact) for key, fact in ledger.current.items()},
            "pending_clarification": ledger.pending_clarification,
            "cart_revision": ledger.cart_revision, "uncertain": ledger.uncertain}


def load_ledger(profile, stored):
    ledger = new_ledger({"diet": profile["diet"], "allergens": profile["allergens"],
                         "city": profile["city"], "budget": profile["default_budget"]})
    for key, item in (stored or {}).get("constraints", {}).items():
        if key in ("diet", "city", "default_budget"):
            continue
        if isinstance(item, dict) and "value" in item:
            ledger.current[key] = Fact(item["value"], item.get("source", "prior_turn"),
                                       item.get("scope", "conversation"), item.get("strength", "preference"))
    ledger.pending_clarification = (stored or {}).get("pending_clarification")
    ledger.cart_revision = (stored or {}).get("cart_revision")
    ledger.uncertain = (stored or {}).get("uncertain", [])
    return ledger


def start_turn(user_id, conversation_id, request: MessageInput):
    content = request.text.strip()
    if not content or len(content) > MAX_MESSAGE:
        raise CommerceError("INVALID_MESSAGE", 400)
    now = datetime.now(timezone.utc)
    with connect() as conn:
        row = conversation_row(conn, user_id, conversation_id, True)
        prior = conn.execute("SELECT id,user_message,status FROM genie_turns WHERE conversation_id=%s AND request_key=%s",
                             (conversation_id, request.request_id)).fetchone()
        if prior:
            if prior["user_message"] != content:
                raise CommerceError("REQUEST_ID_CONFLICT", 409)
            return prior["id"], True
        if request.expected_revision is not None and request.expected_revision != row["revision"]:
            raise CommerceError("CONVERSATION_CHANGED", 409)
        recent = conn.execute("SELECT count(*) AS n FROM genie_turns WHERE user_id=%s AND started_at>%s",
                              (user_id, now - timedelta(minutes=1))).fetchone()["n"]
        if recent >= TURNS_PER_MINUTE:
            raise CommerceError("GENIE_RATE_LIMITED", 429)
        if row["busy_turn_id"] and row["lease_until"] and row["lease_until"] > now:
            raise CommerceError("TURN_IN_PROGRESS", 409)
        if row["busy_turn_id"]:
            conn.execute("UPDATE genie_turns SET status='interrupted',finished_at=now() WHERE id=%s AND status='running'",
                         (row["busy_turn_id"],))
        turn_id = uuid.uuid4()
        conn.execute("INSERT INTO genie_turns(id,conversation_id,user_id,request_key,status,user_message) "
                     "VALUES (%s,%s,%s,%s,'running',%s)",
                     (turn_id, conversation_id, user_id, request.request_id, content))
        conn.execute("INSERT INTO genie_messages(conversation_id,turn_id,role,content) VALUES (%s,%s,'user',%s)",
                     (conversation_id, turn_id, content))
        conn.execute("UPDATE genie_conversations SET busy_turn_id=%s,lease_until=%s,revision=revision+1,"
                     "updated_at=now() WHERE id=%s", (turn_id, now + timedelta(seconds=TURN_LEASE_SECONDS), conversation_id))
        conn.execute("INSERT INTO genie_events(conversation_id,turn_id,event_type,payload) "
                     "VALUES (%s,%s,'turn_started','{}'::jsonb)", (conversation_id, turn_id))
        return turn_id, False


def terminal_turn(user_id, conversation_id, turn_id, status, result, state=None, review=None):
    with connect() as conn:
        row = conversation_row(conn, user_id, conversation_id, True)
        if row["busy_turn_id"] != turn_id:
            return False
        conn.execute("UPDATE genie_turns SET status=%s,outcome=%s,finished_at=now() WHERE id=%s",
                     (status, Jsonb(result), turn_id))
        conn.execute("INSERT INTO genie_messages(conversation_id,turn_id,role,content) VALUES (%s,%s,'assistant',%s)",
                     (conversation_id, turn_id, result.get("text", result.get("code", "Completed"))[:4000]))
        conn.execute("UPDATE genie_conversations SET ledger=%s,profile_revision=%s,pending_review=%s,"
                     "busy_turn_id=NULL,lease_until=NULL,revision=revision+1,updated_at=now() WHERE id=%s",
                     (Jsonb(state or row["ledger"]), result.get("profile_revision", row["profile_revision"]),
                      Jsonb(review) if review else None, conversation_id))
        conn.execute("INSERT INTO genie_events(conversation_id,turn_id,event_type,payload) VALUES (%s,%s,%s,%s)",
                     (conversation_id, turn_id, "turn_completed" if status == "completed" else "turn_failed",
                      Jsonb({"code": result.get("code")})))
    return True


def safe_result(outcome):
    code = outcome.get("code", "UNKNOWN")
    data = outcome.get("data") or {}
    if code == "CLARIFICATION_REQUIRED":
        return {"code": code, "question": data.get("question", "What would you prefer?"),
                "text": data.get("question", "What would you prefer?")}
    if code == "NO_MATCHING_RESTAURANT":
        question = data.get("question", "Should I look at other restaurants in your city?")
        return {"code": code, "question": question, "text": question}
    if code == "NO_MATCHING_DISH":
        requested = data.get("requested_dish")
        quantity = data.get("quantity")
        city = data.get("city")
        budget = data.get("budget")
        subject = f"{quantity} × {requested}" if requested and isinstance(quantity, int) else requested
        subject = subject or "that request"
        location = f" in {city}" if isinstance(city, str) and city else ""
        limit = f" within your ₹{budget:,} total limit" if isinstance(budget, int) else " under your current constraints"
        candidates = [row for row in data.get("items", []) if "dish" in row and "restaurant" in row]
        recommendations = [{"dish_id": row["dish"]["id"],
                            "restaurant_id": row["restaurant"]["id"],
                            "dish_name": row["dish"]["name"],
                            "price_rupees": row["dish"]["price_rupees"],
                            "eta_minutes": row.get("eta_minutes")}
                           for row in candidates[:4]]
        if recommendations:
            text = (f"I couldn't match {subject}{location}{limit}. These options meet the current "
                    "constraints. Your cart is unchanged. Tell me which one you want.")
        else:
            text = (f"I couldn't find an eligible match for {subject}{location}{limit}. "
                    "Your cart is unchanged. Should I keep the requested quantity and look for another dish, "
                    "or would you like to set a different total budget?")
        return {"code": code, "text": text, "recommendations": recommendations,
                "cart_unchanged": True, "has_more": data.get("has_more", False)}
    if code == "RESTAURANT_SWITCH_REQUIRES_CONFIRMATION":
        candidate = data.get("candidate", {})
        dish = candidate.get("dish", {})
        restaurant = candidate.get("restaurant", {})
        name = restaurant.get("name", "the other restaurant")
        dish_name = dish.get("name", "that dish")
        price = dish.get("price_rupees")
        amount = f" for ₹{price}" if isinstance(price, int) else ""
        question = f"I found {dish_name} at {name}{amount}. Should I switch this single-item cart? Reply 'switch to {name}' to approve, or keep the current cart."
        return {"code": code, "recommendations": [{"dish_name": dish_name,
                "restaurant_name": name, "price_rupees": price,
                "eta_minutes": candidate.get("eta_minutes")}], "text": question}
    if (code in ("OK", "PREVIEW_READY") and isinstance(data, dict) and "items" in data and
            (not data["items"] or "dish_id" in data["items"][0])):
        return {"code": code, "cart": data, "text": "I updated your cart. Please review the order details."}
    if isinstance(data, dict) and "items" in data:
        candidates = [{"dish_id": x["dish"]["id"], "restaurant_id": x["restaurant"]["id"],
                       "dish_name": x["dish"]["name"], "price_rupees": x["dish"]["price_rupees"],
                       "eta_minutes": x.get("eta_minutes")}
                      for x in data["items"][:4] if "dish" in x and "restaurant" in x]
        return {"code": code, "recommendations": candidates, "has_more": data.get("has_more", False),
                "text": "I found these available options." if candidates else "I could not find a matching dish."}
    return {"code": code, "text": "The request needs another choice or a retry." if not outcome.get("ok") else "Done."}


def trace_sink(conversation_id, turn_id):
    allowed = {"tool_started", "tool_completed", "tool_failure", "model_started", "model_complete",
               "model_failure", "intent_extracted", "selective_route", "candidate_branch", "basket_exploration",
               "authorization_block", "intent_parse_failure", "other_action_gate"}
    def emit(kind, fields):
        if kind in allowed:
            append_event(conversation_id, turn_id, kind, fields)
    return emit


async def execute_message(user_id, token, conversation_id, turn_id, content):
    with connect() as conn:
        row = conversation_row(conn, user_id, conversation_id)
        past = conn.execute("SELECT content FROM genie_messages WHERE conversation_id=%s AND role='user' "
                            "AND turn_id<>%s ORDER BY id DESC LIMIT %s",
                            (conversation_id, turn_id, MAX_HISTORY - 1)).fetchall()
    profile = get_profile(user_id)
    with connect() as conn:
        settings = conn.execute("SELECT enabled,reset_at FROM genie_preference_settings WHERE user_id=%s",
                                (user_id,)).fetchone()
        preference = preference_memory(conn, user_id,
            enabled=settings["enabled"] if settings else True,
            since=settings["reset_at"] if settings else None)
    model_profile = {"diet": profile["diet"], "allergens": profile["allergens"],
                     "city": profile["city"], "budget": profile["default_budget"],
                     "optional_recommendation_context": {
                         "preferences": preference if preference["enabled"] and not preference["cold_start"] else None,
                         "time_and_weather": recommendation_context(profile["city"])}}
    ledger = load_ledger(profile, row["ledger"])
    approval = content.casefold().strip(" .!") in ("yes", "yes, place the order", "confirm order", "place this order")
    high_approval = content.casefold().strip(" .!") == "confirm high value order"
    if approval or high_approval:
        return await execute_approval_message(user_id, token, conversation_id, turn_id, row, profile,
                                              ledger, high_approval)
    if not inference_slots.acquire(blocking=False):
        raise RuntimeError("INFERENCE_BUSY")
    try:
        inference = configured_client(path=Path(__file__).resolve().parents[1] / ".env",
                                      timeout=25, retries=1, max_requests=MAX_MODEL_REQUESTS,
                                      request_gate=reserve_daily_capacity)
        try:
            async with Client(MCP_URL, mode="2026-07-28", auth=Bearer(token), read_timeout_seconds=45) as client:
                session = Session.create(client, inference, MODEL, "selective", model_profile, str(turn_id))
                session.ledger = ledger
                session.tools.ledger = ledger
                session.tools.max_calls = MAX_TOOL_CALLS
                session.conversation = list(reversed([x["content"] for x in past]))
                session.trace.sink = trace_sink(conversation_id, turn_id)
                outcome = await session.turn(content)
                cart_reply = await session.tools.call("view_cart")
                cart = unwrap(cart_reply) or {}
                result = safe_result(outcome)
                result["cart"] = cart
                review = row["pending_review"]
                mutated = any(call["tool"] == "add_to_cart" and call["ok"] for call in session.trace.calls)
                if mutated:
                    append_event(conversation_id, turn_id, "cart_updated", {"revision": cart.get("revision"),
                                 "items": cart.get("items", []), "grand_total_rupees": cart.get("grand_total_rupees"),
                                 "restaurant": cart.get("restaurant")})
                if mutated and review:
                    with review_lock:
                        review_secrets.pop(review["review_id"], None)
                    review = None
                if mutated and cart.get("items"):
                    prepared = await session.prepare_preview()
                    if prepared.get("ok") and session.tools.confirmation:
                        review_id = str(uuid.uuid4())
                        review = {"review_id": review_id, **prepared["data"], "status": "awaiting_consent"}
                        with review_lock:
                            review_secrets[review_id] = {"user_id": user_id, "conversation_id": conversation_id,
                                "confirmation": session.tools.confirmation, "pending_preview": session.ledger.pending_preview,
                                "expires_at": time.monotonic() + 600, "normal_approved": False}
                        append_event(conversation_id, turn_id, "preview_ready", {"review_id": review_id,
                                     "total_rupees": review["preview"]["grand_total_rupees"],
                                     "cart_revision": review["preview"]["cart_revision"],
                                     "high_value_confirmation_required": review["high_value_confirmation_required"]})
                        result["review"] = review
                result["profile_revision"] = profile["revision"]
                append_event(conversation_id, turn_id, "response_ready", {"code": result["code"],
                             "text": result["text"], "question": result.get("question"),
                             "recommendations": result.get("recommendations", [])})
                terminal_turn(user_id, conversation_id, turn_id, "completed", result, ledger_dump(ledger), review)
        finally:
            inference.close()
    finally:
        inference_slots.release()


async def execute_approval_message(user_id, token, conversation_id, turn_id, row, profile, ledger, high):
    review = row["pending_review"]
    if not review:
        result = {"code": "CONFIRMATION_REQUIRED", "text": "There is no pending order to approve."}
    else:
        result = await approve_review(user_id, token, conversation_id, review["review_id"],
                                      review["preview"]["cart_revision"],
                                      review["preview"]["grand_total_rupees"], high, turn_id)
    result["profile_revision"] = profile["revision"]
    if result.get("code") == "ORDER_PLACED":
        append_event(conversation_id, turn_id, "order_placed", {"order_id": result.get("order", {}).get("order_id")})
    append_event(conversation_id, turn_id, "response_ready", {"code": result.get("code"), "text": result.get("text")})
    with connect() as conn:
        current = conversation_row(conn, user_id, conversation_id)
        pending = current["pending_review"]
    terminal_turn(user_id, conversation_id, turn_id, "completed", result, ledger_dump(ledger), pending)


async def approve_review(user_id, token, conversation_id, review_id, revision, total, high, turn_id=None):
    with review_lock:
        with connect() as conn:
            row = conversation_row(conn, user_id, conversation_id, True)
            review = row["pending_review"]
            if not review or review["review_id"] != review_id:
                prior_order = row["last_order"]
                if prior_order and prior_order.get("review_id") == review_id:
                    return {"code": "ORDER_PLACED", "order": prior_order,
                            "text": "Your simulated order was already placed."}
                raise CommerceError("REVIEW_NOT_FOUND", 404)
            if row["busy_turn_id"] and row["busy_turn_id"] != turn_id:
                raise CommerceError("TURN_IN_PROGRESS", 409)
            if review["preview"]["cart_revision"] != revision or review["preview"]["grand_total_rupees"] != total:
                raise CommerceError("REVIEWED_SNAPSHOT_MISMATCH", 409)
            secret = review_secrets.get(review_id)
            if not secret or secret["user_id"] != user_id or secret["conversation_id"] != conversation_id or time.monotonic() > secret["expires_at"]:
                operation_id = review.get("operation_id")
                if operation_id:
                    async with Client(MCP_URL, mode="2026-07-28", auth=Bearer(token), read_timeout_seconds=45) as client:
                        observed = await client.call_tool("track_order", {"operation_id": operation_id})
                    receipt = unwrap(observed.structured_content or {})
                    if receipt and receipt.get("status") != "NOT_PLACED" and receipt.get("order_id"):
                        saved = {"review_id": review_id, "order_id": receipt["order_id"],
                                 "total_rupees": receipt["total_rupees"]}
                        conn.execute("UPDATE genie_conversations SET pending_review=NULL,last_order=%s,"
                                     "revision=revision+1,updated_at=now() WHERE id=%s", (Jsonb(saved), conversation_id))
                        review_secrets.pop(review_id, None)
                        return {"code": "ORDER_PLACED", "order": receipt,
                                "reconciled": True, "text": "Your confirmed order was placed and recovered from its receipt."}
                conn.execute("UPDATE genie_conversations SET pending_review=NULL,revision=revision+1 WHERE id=%s", (conversation_id,))
                conn.commit()
                raise CommerceError("REVIEW_EXPIRED", 409)
            profile = get_profile(user_id)
            model_profile = {"diet": profile["diet"], "allergens": profile["allergens"],
                             "city": profile["city"], "budget": profile["default_budget"]}
            if high and not secret["normal_approved"]:
                raise CommerceError("NORMAL_CONFIRMATION_REQUIRED", 409)
            if not high and secret["normal_approved"]:
                raise CommerceError("HIGH_VALUE_CONFIRMATION_REQUIRED", 409)
            conn.execute("INSERT INTO genie_consents(conversation_id,user_id,review_id,level,cart_revision,total_rupees) "
                         "VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                         (conversation_id, user_id, review_id, "high_value" if high else "ordinary", revision, total))
            async with Client(MCP_URL, mode="2026-07-28", auth=Bearer(token), read_timeout_seconds=45) as client:
                session = Session.create(client, None, MODEL, "structured", model_profile, "approval")
                session.tools.confirmation = secret["confirmation"]
                session.ledger.pending_preview = secret["pending_preview"]
                session.ledger.user_consent = secret["normal_approved"]
                if high:
                    outcome = await session.confirm_high_value(revision, total)
                else:
                    outcome = await session.confirm_preview(revision, total)
            code = outcome.get("code", "UNKNOWN")
            if code == "ORDER_PLACED" and os.getenv("GENIE_TEST_MODE") == "1" and os.getenv("GENIE_TEST_CRASH_AFTER_MCP_PLACEMENT") == "1":
                os._exit(78)
            if code == "HIGH_VALUE_CONSENT_REQUIRED":
                secret["normal_approved"] = True
                review["status"] = "awaiting_high_value_consent"
                conn.execute("UPDATE genie_conversations SET pending_review=%s,revision=revision+1,updated_at=now() WHERE id=%s",
                             (Jsonb(review), conversation_id))
                return {"code": code, "review": review,
                        "text": "Please confirm the additional high-value approval for the exact reviewed total."}
            if code == "ORDER_PLACED":
                review_secrets.pop(review_id, None)
                receipt = {"review_id": review_id, "order_id": outcome.get("data", {}).get("order_id"),
                           "total_rupees": total}
                conn.execute("UPDATE genie_conversations SET pending_review=NULL,last_order=%s,"
                             "revision=revision+1,updated_at=now() WHERE id=%s",
                             (Jsonb(receipt), conversation_id))
                return {"code": code, "order": outcome.get("data"), "text": "Your simulated order was placed."}
            if code in ("CART_CHANGED", "PROFILE_CHANGED", "CONFIRMATION_EXPIRED", "CONFIRMATION_REQUIRED"):
                review_secrets.pop(review_id, None)
                conn.execute("UPDATE genie_conversations SET pending_review=NULL,revision=revision+1 WHERE id=%s",
                             (conversation_id,))
            return {"code": code, "text": "The reviewed order changed or could not be authorized. Please review it again."}


def process_turn(user_id, token, conversation_id, turn_id, content):
    try:
        asyncio.run(execute_message(user_id, token, conversation_id, turn_id, content))
    except Exception as exc:
        def underlying(error):
            if isinstance(error, ExceptionGroup):
                for nested in error.exceptions:
                    found = underlying(nested)
                    if isinstance(found, (InferenceFailure, CommerceError, InferenceBudgetExhausted)):
                        return found
            return error
        cause = underlying(exc)
        if os.getenv("GENIE_LOCAL_DEBUG") == "1":
            Path("results").mkdir(exist_ok=True)
            with Path("results/genie-error.log").open("a", encoding="utf-8") as target:
                def record(error):
                    frames = traceback.extract_tb(error.__traceback__)
                    target.write(f"{type(error).__name__} " + " > ".join(
                        f"{frame.name}:{frame.lineno}" for frame in frames) + "\n")
                    if isinstance(error, ExceptionGroup):
                        for nested in error.exceptions:
                            record(nested)
                record(exc)
        code = cause.code if isinstance(cause, CommerceError) else (
            "INFERENCE_DAILY_BUDGET_EXHAUSTED" if isinstance(cause, InferenceBudgetExhausted) else
            "PROVIDER_" + cause.category.upper() if isinstance(cause, InferenceFailure) else
            "INFERENCE_BUSY" if str(cause) == "INFERENCE_BUSY" else "TURN_EXECUTION_FAILED")
        terminal_turn(user_id, conversation_id, turn_id, "failed",
                      {"code": code, "text": (
                          "Today's assistant capacity is exhausted. Your cart remains available through direct ordering tools."
                          if code == "INFERENCE_DAILY_BUDGET_EXHAUSTED" else
                          "This turn did not complete. Your cart was not assumed to change.")})


@router.post("/conversations")
def create_conversation(auth=Depends(user_auth)):
    user_id, _ = auth
    profile = get_profile(user_id)
    conversation_id = uuid.uuid4()
    with connect() as conn:
        conn.execute("INSERT INTO genie_conversations(id,user_id,profile_revision) VALUES (%s,%s,%s)",
                     (conversation_id, user_id, profile["revision"]))
        row = conversation_row(conn, user_id, conversation_id)
    return public_conversation(row)


@router.get("/conversations")
def list_conversations(auth=Depends(user_auth)):
    with connect() as conn:
        rows = conn.execute("SELECT * FROM genie_conversations WHERE user_id=%s ORDER BY updated_at DESC LIMIT 50",
                            (auth[0],)).fetchall()
    return {"items": [public_conversation(row) for row in rows]}


@router.get("/preferences")
def read_preferences(auth=Depends(user_auth)):
    with connect() as conn:
        settings = conn.execute("SELECT enabled,reset_at FROM genie_preference_settings WHERE user_id=%s",
                                (auth[0],)).fetchone()
        result = preference_memory(conn, auth[0], enabled=settings["enabled"] if settings else True,
                                   since=settings["reset_at"] if settings else None)
    result["reset_at"] = settings["reset_at"].isoformat() if settings and settings["reset_at"] else None
    return result


@router.put("/preferences")
def update_preferences(body: PreferenceSettingInput, auth=Depends(user_auth)):
    with connect() as conn:
        conn.execute("INSERT INTO genie_preference_settings(user_id,enabled,reset_at,updated_at) "
                     "VALUES (%s,%s,CASE WHEN %s THEN now() ELSE NULL END,now()) "
                     "ON CONFLICT(user_id) DO UPDATE SET enabled=EXCLUDED.enabled, "
                     "reset_at=CASE WHEN %s THEN now() ELSE genie_preference_settings.reset_at END, "
                     "updated_at=now()", (auth[0], False if body.reset else body.enabled,
                                           body.reset, body.reset))
    return read_preferences(auth)


@router.get("/context")
async def read_recommendation_context(auth=Depends(user_auth)):
    profile = get_profile(auth[0])
    value = await asyncio.to_thread(recommendation_context, profile["city"])
    return value


@router.get("/conversations/{conversation_id}")
def read_conversation(conversation_id: uuid.UUID, auth=Depends(user_auth)):
    with connect() as conn:
        row = conversation_row(conn, auth[0], conversation_id)
        messages = conn.execute("SELECT id,role,content,created_at FROM genie_messages WHERE conversation_id=%s "
                                "ORDER BY id DESC LIMIT 100", (conversation_id,)).fetchall()
    result = public_conversation(row)
    profile = get_profile(auth[0])
    result["profile_restrictions"] = {"diet": profile["diet"], "allergens": profile["allergens"],
                                      "city": profile["city"], "default_budget": profile["default_budget"],
                                      "revision": profile["revision"]}
    result["messages"] = [{**item, "created_at": item["created_at"].isoformat()} for item in reversed(messages)]
    return result


@router.get("/conversations/{conversation_id}/state")
async def read_state(conversation_id: uuid.UUID, auth=Depends(user_auth)):
    with connect() as conn:
        row = conversation_row(conn, auth[0], conversation_id)
    async with Client(MCP_URL, mode="2026-07-28", auth=Bearer(auth[1])) as client:
        cart = (await client.call_tool("view_cart", {})).structured_content
    profile = get_profile(auth[0])
    return {"conversation": public_conversation(row), "cart": cart.get("data") if cart else None,
            "profile_restrictions": {"diet": profile["diet"], "allergens": profile["allergens"],
                                     "city": profile["city"], "default_budget": profile["default_budget"],
                                     "revision": profile["revision"]}}


@router.post("/conversations/{conversation_id}/messages")
async def submit_message(conversation_id: uuid.UUID, body: MessageInput, auth=Depends(user_auth)):
    turn_id, duplicate = start_turn(auth[0], conversation_id, body)
    if not duplicate:
        task = asyncio.create_task(asyncio.to_thread(process_turn, auth[0], auth[1], conversation_id, turn_id, body.text.strip()))
        active_tasks.add(task)
        task.add_done_callback(active_tasks.discard)
    return {"turn_id": str(turn_id), "duplicate": duplicate,
            "events_url": f"/api/genie/conversations/{conversation_id}/turns/{turn_id}/events"}


@router.get("/conversations/{conversation_id}/turns/{turn_id}/events")
async def stream_events(conversation_id: uuid.UUID, turn_id: uuid.UUID,
                        last_event_id: int = Header(default=0, alias="Last-Event-ID"), auth=Depends(user_auth)):
    with connect() as conn:
        conversation_row(conn, auth[0], conversation_id)
        turn = conn.execute("SELECT 1 FROM genie_turns WHERE id=%s AND conversation_id=%s AND user_id=%s",
                            (turn_id, conversation_id, auth[0])).fetchone()
    if not turn:
        raise CommerceError("TURN_NOT_FOUND", 404)
    async def events():
        cursor = max(0, last_event_id)
        deadline = time.monotonic() + TURN_LEASE_SECONDS + 10
        while time.monotonic() < deadline:
            with connect() as conn:
                rows = conn.execute("SELECT id,event_type,payload FROM genie_events WHERE turn_id=%s AND id>%s "
                                    "ORDER BY id LIMIT 100", (turn_id, cursor)).fetchall()
                state = conn.execute("SELECT status FROM genie_turns WHERE id=%s", (turn_id,)).fetchone()
            for row in rows:
                cursor = row["id"]
                payload = {"turn_id": str(turn_id), "sequence": cursor, **row["payload"]}
                yield f"id: {cursor}\nevent: {row['event_type']}\ndata: {json.dumps(payload)}\n\n"
            if state and state["status"] != "running":
                break
            await asyncio.sleep(0.35)
    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@router.get("/conversations/{conversation_id}/turns/{turn_id}")
def read_turn(conversation_id: uuid.UUID, turn_id: uuid.UUID, auth=Depends(user_auth)):
    with connect() as conn:
        conversation_row(conn, auth[0], conversation_id)
        row = conn.execute("SELECT status,outcome,started_at,finished_at FROM genie_turns "
                           "WHERE id=%s AND conversation_id=%s AND user_id=%s", (turn_id, conversation_id, auth[0])).fetchone()
    if not row:
        raise CommerceError("TURN_NOT_FOUND", 404)
    return {"turn_id": str(turn_id), "status": row["status"], "outcome": row["outcome"]}


@router.post("/conversations/{conversation_id}/review")
async def prepare_review(conversation_id: uuid.UUID, auth=Depends(user_auth)):
    with connect() as conn:
        row = conversation_row(conn, auth[0], conversation_id)
        if row["busy_turn_id"]:
            raise CommerceError("TURN_IN_PROGRESS", 409)
    async with Client(MCP_URL, mode="2026-07-28", auth=Bearer(auth[1])) as client:
        profile = get_profile(auth[0])
        session = Session.create(client, None, MODEL, "structured", {"diet": profile["diet"],
            "allergens": profile["allergens"], "city": profile["city"], "budget": profile["default_budget"]}, "review")
        result = await session.prepare_preview()
    if not result.get("ok"):
        return result
    review_id = str(uuid.uuid4())
    review = {"review_id": review_id, **result["data"], "status": "awaiting_consent"}
    with review_lock:
        review_secrets[review_id] = {"user_id": auth[0], "conversation_id": conversation_id,
            "confirmation": session.tools.confirmation, "pending_preview": session.ledger.pending_preview,
            "expires_at": time.monotonic() + 600, "normal_approved": False}
        with connect() as conn:
            conversation_row(conn, auth[0], conversation_id, True)
            conn.execute("UPDATE genie_conversations SET pending_review=%s,revision=revision+1,updated_at=now() WHERE id=%s",
                         (Jsonb(review), conversation_id))
    return review


@router.get("/conversations/{conversation_id}/review")
def read_review(conversation_id: uuid.UUID, auth=Depends(user_auth)):
    with connect() as conn:
        row = conversation_row(conn, auth[0], conversation_id)
    return {"pending_review": public_conversation(row)["pending_review"]}


@router.patch("/conversations/{conversation_id}/cart/items/{dish_id}")
async def edit_cart_quantity(conversation_id: uuid.UUID, dish_id: str, body: CartQuantityInput,
                             auth=Depends(user_auth)):
    with connect() as conn:
        conversation_row(conn, auth[0], conversation_id)
    action = "remove" if body.quantity == 0 else "set"
    async with Client(MCP_URL, mode="2026-07-28", auth=Bearer(auth[1])) as client:
        result = await client.call_tool("add_to_cart", {"action": action, "dish_id": dish_id,
            **({"quantity": body.quantity} if body.quantity else {}),
            "expected_revision": body.expected_revision})
    outcome = result.structured_content or {}
    if not isinstance(outcome, dict) or not outcome.get("ok"):
        code = outcome.get("code", "CART_EDIT_FAILED") if isinstance(outcome, dict) else "CART_EDIT_FAILED"
        raise CommerceError(code, 409 if code in ("CART_CHANGED", "CART_REVISION_CONFLICT") else 400)
    cart = outcome.get("data") or {}
    with connect() as conn:
        conversation_row(conn, auth[0], conversation_id, True)
        conn.execute("UPDATE genie_conversations SET revision=revision+1,updated_at=now() WHERE id=%s AND user_id=%s",
                     (conversation_id, auth[0]))
    return {"code": outcome.get("code", "OK"), "cart": cart}


@router.get("/orders/{order_id}")
async def read_order(order_id: str, auth=Depends(user_auth)):
    async with Client(MCP_URL, mode="2026-07-28", auth=Bearer(auth[1])) as client:
        result = await client.call_tool("track_order", {"order_id": order_id})
    outcome = result.structured_content or {}
    if not isinstance(outcome, dict) or not outcome.get("ok"):
        code = outcome.get("code", "ORDER_NOT_FOUND") if isinstance(outcome, dict) else "ORDER_NOT_FOUND"
        raise CommerceError(code, 404 if code in ("ORDER_NOT_FOUND", "ORDER_NOT_OWNED") else 409)
    return outcome.get("data") or {}


tracking_stream_slots = asyncio.Semaphore(32)


@router.get("/orders/{order_id}/events")
async def stream_order(order_id: str, auth=Depends(user_auth)):
    if tracking_stream_slots.locked():
        raise CommerceError("TRACKING_STREAM_CAPACITY", 503)

    async def events():
        async with tracking_stream_slots:
            async with Client(MCP_URL, mode="2026-07-28", auth=Bearer(auth[1]),
                              read_timeout_seconds=15) as client:
                sent: set[tuple[str, str]] = set()
                sequence = 0
                deadline = time.monotonic() + 1200
                while time.monotonic() < deadline:
                    reply = await client.call_tool("track_order", {"order_id": order_id})
                    outcome = reply.structured_content or {}
                    if not outcome.get("ok"):
                        code = outcome.get("code", "ORDER_NOT_FOUND")
                        yield f"event: tracking_error\ndata: {json.dumps({'code': code})}\n\n"
                        return
                    record = outcome.get("data") or {}
                    history = record.get("history") or []
                    for entry in history:
                        status = entry.get("status")
                        changed = entry.get("at") or ""
                        identity = (str(status), str(changed))
                        if identity in sent:
                            continue
                        sent.add(identity)
                        sequence += 1
                        payload = {"order_id": record.get("order_id"), "status": status,
                                   "created_at": changed, "cancelled": status == "CANCELLED",
                                   "simulation": True, "sequence": sequence}
                        yield f"id: {sequence}\nevent: order_status\ndata: {json.dumps(payload)}\n\n"
                    if record.get("status") in {"DELIVERED", "CANCELLED"}:
                        return
                    yield ": keep-alive\n\n"
                    await asyncio.sleep(2.5)

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@router.post("/orders/{order_id}/cancel")
async def cancel_order(order_id: str, auth=Depends(user_auth)):
    async with Client(MCP_URL, mode="2026-07-28", auth=Bearer(auth[1])) as client:
        result = await client.call_tool("cancel_order", {"order_id": order_id})
    outcome = result.structured_content or {}
    if not isinstance(outcome, dict) or not outcome.get("ok"):
        code = outcome.get("code", "CANCEL_REJECTED") if isinstance(outcome, dict) else "CANCEL_REJECTED"
        raise CommerceError(code, 404 if code in ("ORDER_NOT_FOUND", "ORDER_NOT_OWNED") else 409)
    return outcome.get("data") or {}


@router.post("/conversations/{conversation_id}/reviews/{review_id}/confirm")
async def confirm_review(conversation_id: uuid.UUID, review_id: uuid.UUID, body: ApprovalInput,
                         auth=Depends(user_auth)):
    return await asyncio.to_thread(lambda: asyncio.run(approve_review(
        auth[0], auth[1], conversation_id, str(review_id), body.cart_revision,
        body.total_rupees, False)))


@router.post("/conversations/{conversation_id}/reviews/{review_id}/confirm-high-value")
async def confirm_high_review(conversation_id: uuid.UUID, review_id: uuid.UUID, body: ApprovalInput,
                              auth=Depends(user_auth)):
    return await asyncio.to_thread(lambda: asyncio.run(approve_review(
        auth[0], auth[1], conversation_id, str(review_id), body.cart_revision,
        body.total_rupees, True)))

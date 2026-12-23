"""Atomic conservative daily capacity reservations for hosted inference."""

import json
import os
from datetime import datetime, timezone

from db import connect


class InferenceBudgetExhausted(Exception):
    pass


def _bounded_setting(name, default, ceiling):
    try:
        requested = int(os.getenv(name, default))
    except (TypeError, ValueError):
        requested = int(default)
    return max(1, min(requested, ceiling))


def estimate_request_tokens(messages, options):
    """Conservative rough reservation; provider usage remains the measured record."""
    prompt_text = json.dumps({"messages": messages, "tools": options.get("tools", []),
                              "response_format": options.get("response_format")},
                             ensure_ascii=False, separators=(",", ":"))
    prompt = (len(prompt_text) + 2) // 4
    completion = options.get("max_tokens", options.get("max_completion_tokens", 450))
    try:
        completion = max(1, min(int(completion), 4096))
    except (TypeError, ValueError):
        completion = 450
    return prompt + completion


def reserve_daily_capacity(provider, estimated_tokens, *, now=None):
    """Reserve before each outbound model POST; reservations are never refunded."""
    day = (now or datetime.now(timezone.utc)).date()
    request_limit = _bounded_setting("GENIE_DAILY_REQUEST_BUDGET", "500", 100000)
    token_limit = _bounded_setting("GENIE_DAILY_TOKEN_BUDGET", "300000", 100000000)
    estimate = max(1, min(int(estimated_tokens), 100000))
    with connect() as conn:
        row = conn.execute(
            "INSERT INTO genie_inference_daily_budget(usage_day,request_count,estimated_tokens,provider_counts) "
            "SELECT %s,1,%s,jsonb_build_object(%s::text,1) "
            "WHERE 1 <= %s AND %s <= %s "
            "ON CONFLICT (usage_day) DO UPDATE SET "
            "request_count=genie_inference_daily_budget.request_count+1, "
            "estimated_tokens=genie_inference_daily_budget.estimated_tokens+EXCLUDED.estimated_tokens, "
            "provider_counts=jsonb_set(genie_inference_daily_budget.provider_counts, "
            "ARRAY[%s], to_jsonb(COALESCE((genie_inference_daily_budget.provider_counts->>%s)::integer,0)+1)), "
            "updated_at=now() "
            "WHERE genie_inference_daily_budget.request_count < %s "
            "AND genie_inference_daily_budget.estimated_tokens + EXCLUDED.estimated_tokens <= %s "
            "RETURNING request_count",
            (day, estimate, provider, request_limit, estimate, token_limit,
             provider, provider, request_limit, token_limit),
        ).fetchone()
        if not row:
            raise InferenceBudgetExhausted("daily inference capacity exhausted")
        conn.commit()
        return row["request_count"]

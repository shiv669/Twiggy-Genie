"""Atomic conservative daily capacity reservations for hosted inference."""

import json
import math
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
    # UTF-8 byte length bounds token count conservatively, including mixed scripts.
    prompt = len(prompt_text.encode("utf-8"))
    completion = options.get("max_tokens", options.get("max_completion_tokens", 450))
    try:
        completion = max(1, min(int(completion), 4096))
    except (TypeError, ValueError):
        completion = 450
    return prompt + completion


_CLOUDFLARE_RATES = {
    "@cf/openai/gpt-oss-120b": (31818, 68182),
    "@cf/openai/gpt-oss-20b": (18182, 27273),
}


def estimate_cloudflare_neurons(model, messages, options):
    """Reserve with published per-model rates and a conservative prompt estimate."""
    rates = _CLOUDFLARE_RATES.get(model)
    if rates is None:
        raise InferenceBudgetExhausted("no neuron rate is configured for this model")
    prompt = estimate_request_tokens(messages, {**options, "max_tokens": 1}) - 1
    try:
        output = int(options.get("max_tokens", options.get("max_completion_tokens", 450)))
    except (TypeError, ValueError):
        output = 450
    output = max(1, min(output, 4096))
    return math.ceil((prompt * rates[0] + output * rates[1]) / 1_000_000)


def reserve_daily_capacity(provider, estimated_tokens, *, model=None,
                            estimated_neurons=0, now=None):
    """Reserve before each outbound model POST; reservations are never refunded."""
    day = (now or datetime.now(timezone.utc)).date()
    request_limit = _bounded_setting("GENIE_DAILY_REQUEST_BUDGET", "500", 100000)
    token_limit = _bounded_setting("GENIE_DAILY_TOKEN_BUDGET", "300000", 100000000)
    neuron_limit = _bounded_setting("GENIE_DAILY_NEURON_BUDGET", "8000", 8000)
    estimate = max(1, min(int(estimated_tokens), 100000))
    neurons = max(0, min(int(estimated_neurons), neuron_limit)) if provider == "cloudflare" else 0
    with connect() as conn:
        row = conn.execute(
            "INSERT INTO genie_inference_daily_budget(usage_day,request_count,estimated_tokens,estimated_neurons,provider_counts) "
            "SELECT %s,1,%s,%s,jsonb_build_object(%s::text,1) "
            "WHERE 1 <= %s AND %s <= %s AND %s <= %s "
            "ON CONFLICT (usage_day) DO UPDATE SET "
            "request_count=genie_inference_daily_budget.request_count+1, "
            "estimated_tokens=genie_inference_daily_budget.estimated_tokens+EXCLUDED.estimated_tokens, "
            "estimated_neurons=genie_inference_daily_budget.estimated_neurons+EXCLUDED.estimated_neurons, "
            "provider_counts=jsonb_set(genie_inference_daily_budget.provider_counts, "
            "ARRAY[%s], to_jsonb(COALESCE((genie_inference_daily_budget.provider_counts->>%s)::integer,0)+1)), "
            "updated_at=now() "
            "WHERE genie_inference_daily_budget.request_count < %s "
            "AND genie_inference_daily_budget.estimated_tokens + EXCLUDED.estimated_tokens <= %s "
            "AND genie_inference_daily_budget.estimated_neurons + EXCLUDED.estimated_neurons <= %s "
            "RETURNING request_count",
            (day, estimate, neurons, provider, request_limit, estimate, token_limit,
             neurons, neuron_limit, provider, provider, request_limit, token_limit,
             neuron_limit),
        ).fetchone()
        if not row:
            raise InferenceBudgetExhausted("daily inference capacity exhausted")
        conn.commit()
        return row["request_count"]

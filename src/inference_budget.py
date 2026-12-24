"""Atomic conservative daily capacity reservations for hosted inference."""

import json
import logging
import math
import os
from datetime import datetime, timezone

from db import connect

_logger = logging.getLogger(__name__)


class InferenceBudgetExhausted(Exception):
    pass


def _bounded_setting(name, default, ceiling):
    try:
        requested = int(os.getenv(name, default))
    except (TypeError, ValueError):
        requested = int(default)
    return max(1, min(requested, ceiling))


def _temporary_window_active(now):
    value = os.getenv("GENIE_TEMPORARY_EVALUATION_BUDGET_UNTIL_UTC", "")
    if not value:
        return False
    try:
        expiry = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        moment = now or datetime.now(timezone.utc)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment.astimezone(timezone.utc) < expiry.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return False


def effective_daily_limits(now=None):
    requests = _bounded_setting("GENIE_DAILY_REQUEST_BUDGET", "500", 100000)
    tokens = _bounded_setting("GENIE_DAILY_TOKEN_BUDGET", "300000", 100000000)
    neurons = _bounded_setting("GENIE_DAILY_NEURON_BUDGET", "8000", 8000)
    gateway_microdollars = _bounded_setting(
        "GENIE_DAILY_GATEWAY_MICRODOLLAR_BUDGET", "100000", 100000)
    if _temporary_window_active(now):
        tokens = _bounded_setting(
            "GENIE_TEMPORARY_EVALUATION_TOKEN_BUDGET", str(tokens), 1000000)
        gateway_microdollars = _bounded_setting(
            "GENIE_TEMPORARY_EVALUATION_GATEWAY_MICRODOLLAR_BUDGET",
            str(gateway_microdollars), 240000)
    return requests, tokens, neurons, gateway_microdollars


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

# Vercel AI Gateway forced route: Baseten. Rates are microdollars per
# million tokens; the estimator uses serialized input bytes as an upper proxy.
_GATEWAY_RATES_MICRODOLLARS = {
    "nvidia/nemotron-3.5-super-vl": (200_000, 500_000),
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


def estimate_gateway_cost_microdollars(provider, model, messages, options):
    if provider != "vercel_gateway":
        return 0
    rates = _GATEWAY_RATES_MICRODOLLARS.get(model)
    if rates is None:
        raise InferenceBudgetExhausted("no Gateway price is configured for this model")
    prompt_bytes = estimate_request_tokens(messages, {**options, "max_tokens": 1}) - 1
    try:
        output = int(options.get("max_tokens", options.get("max_completion_tokens", 450)))
    except (TypeError, ValueError):
        output = 450
    output = max(1, min(output, 4096))
    return math.ceil((prompt_bytes * rates[0] + output * rates[1]) / 1_000_000)


def reserve_daily_capacity(provider, estimated_tokens, *, model=None,
                            estimated_neurons=0,
                            estimated_cost_microdollars=None, now=None):
    """Reserve before each outbound model POST; reservations are never refunded."""
    day = (now or datetime.now(timezone.utc)).date()
    request_limit, token_limit, neuron_limit, gateway_cost_limit = effective_daily_limits(
        now or datetime.now(timezone.utc))
    estimate = max(1, min(int(estimated_tokens), 100000))
    neurons = max(0, min(int(estimated_neurons), neuron_limit)) if provider == "cloudflare" else 0
    if provider == "vercel_gateway":
        if estimated_cost_microdollars is None:
            raise InferenceBudgetExhausted("Gateway cost estimate is required")
        gateway_cost = max(1, min(int(estimated_cost_microdollars), 1000000))
    else:
        gateway_cost = 0
    with connect() as conn:
        row = conn.execute(
            "INSERT INTO genie_inference_daily_budget(usage_day,request_count,estimated_tokens,estimated_neurons,estimated_gateway_microdollars,provider_counts) "
            "SELECT %s,1,%s,%s,%s,jsonb_build_object(%s::text,1) "
            "WHERE 1 <= %s AND %s <= %s AND %s <= %s AND %s <= %s "
            "ON CONFLICT (usage_day) DO UPDATE SET "
            "request_count=genie_inference_daily_budget.request_count+1, "
            "estimated_tokens=genie_inference_daily_budget.estimated_tokens+EXCLUDED.estimated_tokens, "
            "estimated_neurons=genie_inference_daily_budget.estimated_neurons+EXCLUDED.estimated_neurons, "
            "estimated_gateway_microdollars=genie_inference_daily_budget.estimated_gateway_microdollars+EXCLUDED.estimated_gateway_microdollars, "
            "provider_counts=jsonb_set(genie_inference_daily_budget.provider_counts, "
            "ARRAY[%s], to_jsonb(COALESCE((genie_inference_daily_budget.provider_counts->>%s)::integer,0)+1)), "
            "updated_at=now() "
            "WHERE genie_inference_daily_budget.request_count < %s "
            "AND genie_inference_daily_budget.estimated_tokens + EXCLUDED.estimated_tokens <= %s "
            "AND genie_inference_daily_budget.estimated_neurons + EXCLUDED.estimated_neurons <= %s "
            "AND genie_inference_daily_budget.estimated_gateway_microdollars + EXCLUDED.estimated_gateway_microdollars <= %s "
            "RETURNING request_count",
            (day, estimate, neurons, gateway_cost, provider, request_limit, estimate, token_limit,
             neurons, neuron_limit, gateway_cost, gateway_cost_limit,
             provider, provider, request_limit, token_limit,
             neuron_limit, gateway_cost_limit),
        ).fetchone()
        if not row:
            observed = conn.execute(
                "SELECT request_count,estimated_tokens,estimated_neurons,"
                "estimated_gateway_microdollars FROM genie_inference_daily_budget "
                "WHERE usage_day=%s", (day,),
            ).fetchone()
            used = observed or {"request_count": 0, "estimated_tokens": 0,
                                "estimated_neurons": 0,
                                "estimated_gateway_microdollars": 0}
            blocked = []
            if int(used["request_count"]) + 1 > request_limit:
                blocked.append("requests")
            if int(used["estimated_tokens"]) + estimate > token_limit:
                blocked.append("estimated_tokens")
            if int(used["estimated_neurons"]) + neurons > neuron_limit:
                blocked.append("neurons")
            if int(used["estimated_gateway_microdollars"]) + gateway_cost > gateway_cost_limit:
                blocked.append("gateway_microdollars")
            safe_provider = provider if provider in {"cloudflare", "vercel_gateway", "groq", "gemini", "openrouter"} else "other"
            _logger.warning(
                "INFERENCE_BUDGET_REJECTED provider=%s day=%s blocked=%s "
                "requests=%s/%s tokens=%s+%s/%s neurons=%s+%s/%s "
                "gateway_microdollars=%s+%s/%s",
                safe_provider, day.isoformat(), ",".join(blocked) or "concurrent_change",
                used["request_count"], request_limit, used["estimated_tokens"], estimate,
                token_limit, used["estimated_neurons"], neurons, neuron_limit,
                used["estimated_gateway_microdollars"], gateway_cost, gateway_cost_limit,
            )
            raise InferenceBudgetExhausted("daily inference capacity exhausted")
        conn.commit()
        return row["request_count"]

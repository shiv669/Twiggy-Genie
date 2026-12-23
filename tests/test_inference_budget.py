import json
from datetime import datetime, timezone

import pytest
import httpx

import inference_budget
from twiggy.inference import InferenceClient


class BudgetConnection:
    def __init__(self, row):
        self.row = row
        self.parameters = None
        self.committed = False

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, statement, parameters):
        assert "ON CONFLICT (usage_day) DO UPDATE" in statement
        assert "request_count < %s" in statement
        self.parameters = parameters
        return self

    def fetchone(self):
        return self.row

    def commit(self):
        self.committed = True


def test_estimator_counts_prompt_and_bounded_output():
    msgs = [{"role": "user", "content": "hi"}]
    payload = {"messages": msgs, "tools": [], "response_format": None}
    assert inference_budget.estimate_request_tokens(msgs, {"max_tokens": 20}) == (
        len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) + 20)
    assert inference_budget.estimate_request_tokens(msgs, {"max_tokens": 9000}) <= 4096 + 100


@pytest.mark.parametrize(("model", "expected"), [
    ("@cf/openai/gpt-oss-120b", 34),
    ("@cf/openai/gpt-oss-20b", 14),
])
def test_cloudflare_neuron_estimate_uses_model_input_and_output_rates(model, expected):
    msgs = [{"role": "user", "content": "hi"}]
    assert inference_budget.estimate_cloudflare_neurons(model, msgs, {"max_tokens": 450}) == expected


def test_unknown_cloudflare_model_has_no_unbudgeted_path():
    with pytest.raises(inference_budget.InferenceBudgetExhausted):
        inference_budget.estimate_cloudflare_neurons("unlisted-model", [], {})


def test_daily_reservation_commits_provider_scoped_atomic_upsert(monkeypatch):
    connection = BudgetConnection({"request_count": 7})
    monkeypatch.setattr(inference_budget, "connect", lambda: connection)
    monkeypatch.setenv("GENIE_DAILY_REQUEST_BUDGET", "40")
    monkeypatch.setenv("GENIE_DAILY_TOKEN_BUDGET", "10000")
    day = datetime(2026, 12, 23, tzinfo=timezone.utc)
    assert inference_budget.reserve_daily_capacity("cloudflare", 120, now=day) == 7
    assert connection.parameters[0] == day.date()
    assert connection.parameters[3] == "cloudflare"
    assert connection.parameters[4:7] == (40, 120, 10000)
    assert connection.parameters[-3:] == (40, 10000, 8000)
    assert connection.committed


def test_budget_exhaustion_fails_closed(monkeypatch):
    connection = BudgetConnection(None)
    monkeypatch.setattr(inference_budget, "connect", lambda: connection)
    with pytest.raises(inference_budget.InferenceBudgetExhausted):
        inference_budget.reserve_daily_capacity("provider", 9)


def test_provider_retries_reserve_each_actual_post_before_sending():
    attempts = []
    reservations = []

    def respond(request):
        attempts.append(request)
        if len(attempts) == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    client = InferenceClient("test-only", provider="groq", retries=1,
                             request_gate=lambda provider, estimate, **kw: reservations.append((provider, estimate, kw)))
    client.client.close()
    client.client = httpx.Client(base_url="https://example.invalid/v1", transport=httpx.MockTransport(respond))
    try:
        client.complete("test-model", [{"role": "user", "content": "short"}], max_tokens=30)
    finally:
        client.close()
    assert len(attempts) == len(reservations) == 2
    assert all(provider == "groq" and estimate >= 30 for provider, estimate, _ in reservations)


def test_rejected_reservation_prevents_http_post():
    seen = []
    client = InferenceClient("test-only", provider="cloudflare", account_id="test-account",
                             request_gate=lambda *_: (_ for _ in ()).throw(
                                 inference_budget.InferenceBudgetExhausted()))
    client.client.close()
    client.client = httpx.Client(base_url="https://example.invalid/v1",
                                 transport=httpx.MockTransport(lambda request: seen.append(request)))
    try:
        with pytest.raises(inference_budget.InferenceBudgetExhausted):
            client.complete("test-model", [{"role": "user", "content": "hello"}])
    finally:
        client.close()
    assert not seen

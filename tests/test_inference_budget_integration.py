"""Disposable PostgreSQL verification for atomic daily inference reservations."""
from concurrent.futures import ThreadPoolExecutor
import os
from datetime import datetime, timezone
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import inference_budget
from db import connect

pytestmark = pytest.mark.skipif(
    os.getenv("TWIGGY_INFERENCE_BUDGET_DB_TEST") != "1",
    reason="requires the disposable PostgreSQL regression stack")


def test_atomic_daily_budget_caps_concurrent_provider_requests(monkeypatch):
    day = datetime.now(timezone.utc).date()
    with connect() as conn:
        conn.execute("DELETE FROM genie_inference_daily_budget WHERE usage_day=%s", (day,))
    monkeypatch.setenv("GENIE_DAILY_REQUEST_BUDGET", "5")
    monkeypatch.setenv("GENIE_DAILY_TOKEN_BUDGET", "10000")

    def reserve(_):
        try:
            return inference_budget.reserve_daily_capacity("test-provider", 100)
        except inference_budget.InferenceBudgetExhausted:
            return None

    with ThreadPoolExecutor(max_workers=10) as pool:
        outcomes = list(pool.map(reserve, range(20)))
    assert sum(value is not None for value in outcomes) == 5
    with connect() as conn:
        row = conn.execute("SELECT request_count,estimated_tokens,provider_counts "
                           "FROM genie_inference_daily_budget WHERE usage_day=%s", (day,)).fetchone()
        assert row["request_count"] == 5
        assert row["estimated_tokens"] == 500
        assert row["provider_counts"]["test-provider"] == 5
        conn.execute("DELETE FROM genie_inference_daily_budget WHERE usage_day=%s", (day,))


def test_atomic_cloudflare_neuron_budget_caps_concurrent_reservations(monkeypatch):
    day = datetime.now(timezone.utc).date()
    with connect() as conn:
        conn.execute("DELETE FROM genie_inference_daily_budget WHERE usage_day=%s", (day,))
    monkeypatch.setenv("GENIE_DAILY_REQUEST_BUDGET", "500")
    monkeypatch.setenv("GENIE_DAILY_TOKEN_BUDGET", "300000")
    monkeypatch.setenv("GENIE_DAILY_NEURON_BUDGET", "8000")

    def reserve(_):
        try:
            return inference_budget.reserve_daily_capacity(
                "cloudflare", 100, model="@cf/openai/gpt-oss-120b", estimated_neurons=900)
        except inference_budget.InferenceBudgetExhausted:
            return None

    with ThreadPoolExecutor(max_workers=12) as pool:
        outcomes = list(pool.map(reserve, range(20)))
    assert sum(value is not None for value in outcomes) == 8
    with connect() as conn:
        row = conn.execute("SELECT request_count,estimated_neurons FROM genie_inference_daily_budget "
                           "WHERE usage_day=%s", (day,)).fetchone()
        assert row["request_count"] == 8
        assert row["estimated_neurons"] == 7200
        conn.execute("DELETE FROM genie_inference_daily_budget WHERE usage_day=%s", (day,))

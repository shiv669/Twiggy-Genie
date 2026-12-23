from datetime import datetime, timezone

from src.context import recommendation_context
from src.context import weather_for_city


def test_weather_fetch_is_disabled_by_default(monkeypatch):
    monkeypatch.delenv("WEATHER_ENABLED", raising=False)
    assert weather_for_city("city-without-database-lookup") is None


def test_local_time_is_explicit_and_weather_is_only_context():
    moment = datetime(2026, 12, 23, 4, 30, tzinfo=timezone.utc)
    value = recommendation_context("Delhi", moment,
        lambda city: {"city": city, "condition": "rain", "observed_at": "2026-12-23T10:00"})
    assert value["time_of_day"] == "morning"
    assert value["local_time"].startswith("2026-12-23T10:00+05:30")
    assert value["weather"]["city"] == "Delhi"
    assert value["soft_only"] is True


def test_provider_outage_omits_weather_without_fabrication():
    value = recommendation_context("Delhi", datetime(2026, 12, 23, 21, tzinfo=timezone.utc),
                                   lambda _: None)
    assert value["weather"] is None
    assert value["time_of_day"] == "late_night"

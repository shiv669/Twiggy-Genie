"""Optional city context for recommendation ranking; never an eligibility source."""
from __future__ import annotations

import json
import os
import time
from datetime import datetime
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

try:
    from db import connect
except ModuleNotFoundError:
    from src.db import connect

_CACHE_SECONDS = 600
_weather_cache: dict[str, tuple[float, dict | None]] = {}
_INDIA = ZoneInfo("Asia/Kolkata")


def _city_point(city: str) -> tuple[float, float] | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT avg(lat) AS lat, avg(lng) AS lng FROM restaurants WHERE lower(city)=lower(%s)",
            (city.strip(),),
        ).fetchone()
    if not row or row["lat"] is None:
        return None
    return float(row["lat"]), float(row["lng"])


def _fetch_weather(city: str, point: tuple[float, float], timeout: float) -> dict | None:
    lat, lng = point
    query = urlencode({"latitude": f"{lat:.5f}", "longitude": f"{lng:.5f}",
                       "current": "temperature_2m,precipitation,weather_code",
                       "timezone": "Asia/Kolkata"})
    request = Request("https://api.open-meteo.com/v1/forecast?" + query,
                      headers={"User-Agent": "TwiggyGenie/1.0 (consumer recommendation context)"})
    try:
        with urlopen(request, timeout=timeout) as response:
            if response.status != 200:
                return None
            payload = json.loads(response.read(8192))
        current = payload.get("current") or {}
        temp, code, stamp = current.get("temperature_2m"), current.get("weather_code"), current.get("time")
        if not isinstance(temp, (int, float)) or isinstance(code, bool) or not isinstance(code, int) or not isinstance(stamp, str):
            return None
        description = "rain" if code in {51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 99} else (
            "cold" if temp < 18 else "warm" if temp >= 29 else "mild")
        return {"city": city, "temperature_c": round(float(temp), 1), "weather_code": code,
                "precipitation_mm": current.get("precipitation"), "condition": description,
                "observed_at": stamp, "source": "Open-Meteo", "attribution_url": "https://open-meteo.com/"}
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return None


def weather_for_city(city: str, timeout: float = 2.5, now: float | None = None) -> dict | None:
    enabled = os.getenv("WEATHER_ENABLED", "false").strip().casefold() in {"1", "true", "yes"}
    if not enabled:
        return None
    key = city.strip().casefold()
    moment = time.monotonic() if now is None else now
    cached = _weather_cache.get(key)
    if cached and moment - cached[0] < _CACHE_SECONDS:
        return cached[1]
    result = None
    point = _city_point(city)
    if point:
        result = _fetch_weather(city, point, timeout)
    _weather_cache[key] = (moment, result)
    return result


def recommendation_context(city: str, now: datetime | None = None,
                           weather_loader=weather_for_city) -> dict:
    local = (now or datetime.now(_INDIA)).astimezone(_INDIA)
    value = weather_loader(city)
    return {"local_time": local.isoformat(timespec="minutes"),
            "time_of_day": ("late_night" if local.hour < 5 or local.hour >= 21 else
                            "morning" if local.hour < 11 else "afternoon" if local.hour < 16 else "evening"),
            "weather": value, "soft_only": True}

"""QWeather Weather API v1 parsing and dedicated-host validation (no network)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import math
import re
import time
from urllib.parse import urlsplit

_HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+qweatherapi\.com\Z")


def api_base(value) -> str:
    host = str(value or "").strip().lower()
    if not host:
        raise ValueError("请填写和风天气控制台“设置”中的 API Host")
    try:
        if any(not 33 <= ord(char) <= 126 for char in host):
            raise ValueError
        parsed = urlsplit(host if "://" in host else "https://" + host)
        if (parsed.scheme != "https" or parsed.username or parsed.password
                or parsed.port not in (None, 443) or parsed.path not in ("", "/")
                or parsed.query or parsed.fragment or not _HOST.fullmatch(parsed.hostname or "")):
            raise ValueError
    except ValueError:
        raise ValueError("和风天气 API Host 应为控制台提供的 qweatherapi.com 专属域名") from None
    return "https://" + parsed.hostname


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return value


def _measure(value):
    return _number(_dict(value).get("value"))


def _percent(value):
    value = _number(value)
    return round(value * 100) if value is not None and 0 <= value <= 1 else None


def _date_time(value):
    if not isinstance(value, str):
        return None
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return result if result.tzinfo is not None else None
    except (ValueError, OverflowError):
        return None


def _stamp(value):
    parsed = _date_time(value)
    return parsed.timestamp() if parsed is not None else None


def icon_code(value) -> str:
    """Map QWeather phenomenon codes to the island's existing icon vocabulary."""
    code = str(value or "")
    night = code in {"150", "151", "152", "153", "350", "351", "456", "457"}
    suffix = "n" if night else "d"
    if code in {"100", "150"}:
        base = "01"
    elif code in {"101", "102", "103", "151", "152", "153"}:
        base = "02"
    elif code == "104":
        base = "04"
    elif code in {"302", "303", "304"}:
        base = "11"
    elif code.startswith("3"):
        base = "09" if code in {"300", "301", "350", "351"} else "10"
    elif code.startswith("4"):
        base = "13"
    elif code.startswith("5"):
        base = "50"
    else:
        base = "03"
    return base + suffix


def _attributions(*payloads) -> list[str]:
    values = []
    for payload in payloads:
        rows = _dict(_dict(payload).get("metadata")).get("attributions")
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, str) and row.strip() and row not in values:
                    values.append(row)
    return values


def parse_qweather(current: dict, hourly: dict | None = None, daily: dict | None = None) -> dict:
    """Normalize v1 metrics, timezone-aware forecasts and attribution for the UI."""
    current = _dict(current)
    temperature = _measure(current.get("temperature"))
    if temperature is None or _dict(current.get("metadata")).get("zeroResult") is True:
        raise ValueError("和风天气未返回有效的实况温度")
    fetched = time.time()
    observed = _date_time(current.get("validTime"))
    offset = int(observed.utcoffset().total_seconds()) if observed is not None else 0
    tz = timezone(timedelta(seconds=offset))
    condition, wind = _dict(current.get("condition")), _dict(current.get("wind"))
    output = {
        "ok": True, "error": "", "provider": "qweather", "source": "和风天气", "city": "",
        "temp": temperature, "feels_like": _measure(current.get("feelsLike")),
        "desc": str(condition.get("text") or ""), "icon": icon_code(condition.get("code")),
        "humidity": _percent(current.get("humidity")), "wind": _measure(wind.get("speed")),
        "wind_deg": _number(_dict(wind.get("direction")).get("degree")),
        "pressure": _measure(current.get("pressure")), "visibility": _measure(current.get("visibility")),
        "clouds": _percent(current.get("cloudCover")), "sunrise": None, "sunset": None,
        "temp_min": None, "temp_max": None, "tz_offset": offset, "hourly": [], "daily": [],
        "time": fetched, "observation_time": observed.timestamp() if observed is not None else None,
        "attributions": _attributions(current, hourly, daily),
    }
    hours = _dict(hourly).get("hours")
    if isinstance(hours, list):
        upcoming = []
        for row in hours:
            row = _dict(row)
            stamp = _stamp(row.get("forecastTime"))
            temp = _measure(row.get("temperature"))
            if stamp is None or stamp < fetched - 1800 or temp is None:
                continue
            probability = _number(_dict(row.get("precipitation")).get("probability"))
            upcoming.append({"time": stamp, "temp": temp,
                             "icon": icon_code(_dict(row.get("condition")).get("code")),
                             "pop": max(0.0, min(1.0, probability)) if probability is not None else None})
        output["hourly"] = sorted(upcoming, key=lambda row: row["time"])[::3][:8]
    days = _dict(daily).get("days")
    if isinstance(days, list):
        today = datetime.fromtimestamp(fetched, tz).date()
        for row in days:
            row = _dict(row)
            start = _date_time(row.get("forecastStartTime"))
            low, high = _measure(row.get("temperatureMin")), _measure(row.get("temperatureMax"))
            if start is None or low is None or high is None:
                continue
            day = start.astimezone(tz).date()
            if day < today:
                continue
            output["daily"].append({"date": day.isoformat(), "min": low, "max": high,
                                    "icon": icon_code(_dict(_dict(row.get("daytime")).get("condition")).get("code"))})
            if day == today:
                astro = _dict(row.get("astro"))
                output.update(temp_min=low, temp_max=high,
                              sunrise=_stamp(astro.get("sunrise")), sunset=_stamp(astro.get("sunset")))
        output["daily"] = sorted(output["daily"], key=lambda row: row["date"])[:5]
    return output

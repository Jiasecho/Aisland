# -*- coding: utf-8 -*-
"""将彩云天气 v2.6 综合天气响应转换成 Aisland 的天气数据。"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone


# 复用现有界面识别的天气图标代码。
_SKY = {
    "CLEAR_DAY": ("晴", "01d"),
    "CLEAR_NIGHT": ("晴", "01n"),
    "PARTLY_CLOUDY_DAY": ("多云", "02d"),
    "PARTLY_CLOUDY_NIGHT": ("多云", "02n"),
    "CLOUDY": ("阴", "04d"),
    "LIGHT_HAZE": ("轻度霾", "50d"),
    "MODERATE_HAZE": ("中度霾", "50d"),
    "HEAVY_HAZE": ("重度霾", "50d"),
    "LIGHT_RAIN": ("小雨", "09d"),
    "MODERATE_RAIN": ("中雨", "09d"),
    "HEAVY_RAIN": ("大雨", "09d"),
    "STORM_RAIN": ("暴雨", "09d"),
    "FOG": ("雾", "50d"),
    "LIGHT_SNOW": ("小雪", "13d"),
    "MODERATE_SNOW": ("中雪", "13d"),
    "HEAVY_SNOW": ("大雪", "13d"),
    "STORM_SNOW": ("暴雪", "13d"),
    "DUST": ("浮尘", "50d"),
    "SAND": ("沙尘", "50d"),
    "WIND": ("大风", "03d"),
}


def _sky(value) -> tuple[str, str]:
    return _SKY.get(str(value), ("", "03d"))


def _mapping(value) -> dict:
    return value if isinstance(value, dict) else {}


def _number(value) -> int | float | None:
    if type(value) is int or (type(value) is float and math.isfinite(value)):
        return value
    return None


def _scaled(value, multiplier: float, decimals: int | None = None) -> int | float | None:
    value = _number(value)
    if value is None:
        return None
    return round(value * multiplier, decimals)


def _series(section: dict, field: str, time_field: str) -> dict:
    rows = section.get(field)
    if not isinstance(rows, list):
        return {}
    items = {}
    for row in rows:
        item = _mapping(row)
        when = item.get(time_field)
        if isinstance(when, str):
            items[when[:10] if time_field == "date" else when] = item
    return items


def _timestamp(value: str, tz: timezone) -> float | None:
    try:
        point = datetime.fromisoformat(value)
        return (point if point.tzinfo else point.replace(tzinfo=tz)).timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def parse_caiyun(payload: dict) -> dict:
    """解析 unit=metric 的综合天气。逐小时与逐日数据可能受套餐限制。"""
    if not isinstance(payload, dict) or payload.get("status") != "ok":
        raise ValueError("彩云天气查询失败，请检查凭据和套餐权限")
    result = _mapping(payload.get("result"))
    current = _mapping(result.get("realtime"))
    temp = _number(current.get("temperature"))
    if temp is None:
        raise ValueError("彩云天气未返回实况温度")

    now = datetime.now(timezone.utc).timestamp()
    reference = _number(payload.get("server_time")) or now
    tz_offset = _number(payload.get("tzshift")) or 0
    tz_offset = int(tz_offset) if -86400 < tz_offset < 86400 else 0
    tz = timezone(timedelta(seconds=tz_offset))
    try:
        today = datetime.fromtimestamp(reference, tz).date().isoformat()
    except (ValueError, OverflowError, OSError):
        reference = now
        today = datetime.fromtimestamp(now, tz).date().isoformat()

    hourly = _mapping(result.get("hourly"))
    hourly_sky = _series(hourly, "skycon", "datetime")
    hourly_rain = _series(hourly, "precipitation", "datetime")
    forecast = []
    for when, row in _series(hourly, "temperature", "datetime").items():
        point = _timestamp(when, tz)
        value = _number(row.get("value"))
        if point is None or point <= reference or value is None:
            continue
        _, icon = _sky(hourly_sky.get(when, {}).get("value"))
        pop = _scaled(hourly_rain.get(when, {}).get("probability"), 0.01, 4)
        forecast.append({"time": point, "temp": value, "icon": icon, "pop": pop})
    forecast.sort(key=lambda item: item["time"])

    daily = _mapping(result.get("daily"))
    daily_temp = _series(daily, "temperature", "date")
    daily_sky = _series(daily, "skycon", "date")
    days = []
    for day, row in sorted(daily_temp.items()):
        try:
            date.fromisoformat(day)
        except ValueError:
            continue
        low, high = _number(row.get("min")), _number(row.get("max"))
        if low is None or high is None or low > high:
            continue
        _, icon = _sky(daily_sky.get(day, {}).get("value"))
        days.append({"date": day, "min": low, "max": high, "icon": icon})

    astro = _series(daily, "astro", "date").get(today, {})
    solar = {}
    for key in ("sunrise", "sunset"):
        clock = _mapping(astro.get(key)).get("time")
        solar[key] = _timestamp(f"{today}T{clock}", tz) if isinstance(clock, str) else None
    today_temp = daily_temp.get(today, {})
    desc, icon = _sky(current.get("skycon"))
    wind = _mapping(current.get("wind"))
    return {
        "ok": True, "error": "", "city": "", "temp": temp,
        "feels_like": _number(current.get("apparent_temperature")), "desc": desc, "icon": icon,
        "humidity": _scaled(current.get("humidity"), 100),
        "wind": _scaled(wind.get("speed"), 1 / 3.6, 1), "wind_deg": _number(wind.get("direction")),
        "pressure": _scaled(current.get("pressure"), 0.01, 1),
        "visibility": _scaled(current.get("visibility"), 1000),
        "clouds": _scaled(current.get("cloudrate"), 100),
        "sunrise": solar["sunrise"], "sunset": solar["sunset"],
        "temp_min": _number(today_temp.get("min")), "temp_max": _number(today_temp.get("max")),
        "tz_offset": tz_offset, "hourly": forecast[::3][:8], "daily": days[:5], "time": now,
    }

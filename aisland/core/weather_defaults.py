"""Allowlisted domestic weather connections for explicitly requested private builds."""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path

RESOURCE_NAME = "private_weather_defaults.json"
PROVIDER_FIELDS = {
    "caiyun": ("caiyun_app_key", "caiyun_app_secret", "caiyun_token"),
    "qweather": ("qweather_api_host", "qweather_api_key"),
}
CREDENTIAL_FIELDS = tuple(field for fields in PROVIDER_FIELDS.values() for field in fields)


def connection_fields(provider) -> tuple:
    return PROVIDER_FIELDS.get(provider, ()) if isinstance(provider, str) else ()


def validate_weather_defaults(value) -> dict:
    if not isinstance(value, dict) or set(value) != {"weather"}:
        return {}
    weather = value["weather"]
    if not isinstance(weather, dict):
        return {}
    provider = weather.get("provider")
    fields = connection_fields(provider)
    allowed = {"provider", *fields, "cities", "allow_foreign_supplement"}
    migrate_from = weather.get("migrate_from")
    if "migrate_from" in weather:
        if provider != "qweather" or migrate_from not in ("caiyun", "open-meteo", "openweather"):
            return {}
        allowed.add("migrate_from")
    if not fields or set(weather) != allowed or weather.get("allow_foreign_supplement") is not False:
        return {}
    credentials = {}
    for key in fields:
        text = weather.get(key)
        if not isinstance(text, str) or any(not 33 <= ord(char) <= 126 for char in text.strip()):
            return {}
        credentials[key] = text.strip()
    if provider == "caiyun":
        if not ((credentials["caiyun_app_key"] and credentials["caiyun_app_secret"]) or credentials["caiyun_token"]):
            return {}
    else:
        from aisland.services.qweather import api_base
        try:
            credentials["qweather_api_host"] = api_base(credentials["qweather_api_host"]).removeprefix("https://")
        except ValueError:
            return {}
        if not credentials["qweather_api_key"] or len(credentials["qweather_api_key"]) > 256:
            return {}
    cities = weather.get("cities")
    if not isinstance(cities, list) or len(cities) > 20:
        return {}
    cleaned = []
    for city in cities:
        if not isinstance(city, dict) or set(city) != {"name", "lat", "lon", "country"}:
            return {}
        name, country = city["name"], city["country"]
        if (not isinstance(name, str) or not name.strip() or len(name) > 80
                or any(ord(char) < 32 for char in name) or not isinstance(country, str)
                or len(country) > 80 or any(ord(char) < 32 for char in country)):
            return {}
        if provider == "caiyun" and (len(country) != 2 or not country.isascii() or not country.isalpha()):
            return {}
        try:
            lat, lon = float(city["lat"]), float(city["lon"])
        except (ValueError, TypeError, OverflowError):
            return {}
        if not (math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
            return {}
        cleaned.append({"name": name.strip(), "lat": lat, "lon": lon, "country": country.upper()})
    return {"weather": {"provider": provider, **credentials, "cities": cleaned,
                        "allow_foreign_supplement": False,
                        **({"migrate_from": migrate_from} if migrate_from is not None else {})}}


def load_weather_defaults(resource_root: Path, *, frozen: bool) -> dict:
    if not frozen:
        return {}
    try:
        root = Path(resource_root).resolve()
        candidate = root / RESOURCE_NAME
        if candidate.is_symlink() or candidate.resolve().parent != root:
            return {}
        return validate_weather_defaults(json.loads(candidate.read_text(encoding="utf-8")))
    except (OSError, ValueError, UnicodeError):
        return {}


def apply_weather_defaults(config: dict, user: dict, personal: dict) -> dict:
    """Fill only a matching missing connection; never merge users' partial keys."""
    output = copy.deepcopy(config)
    private = validate_weather_defaults(personal)
    selected = user.get("weather", {})
    weather = output.get("weather")
    if not private or not isinstance(selected, dict) or not isinstance(weather, dict):
        return output
    if selected.get("use_bundled_defaults", True) is False:
        return output
    bundled = private["weather"]
    provider = bundled["provider"]
    fields = connection_fields(provider)
    migration = bundled.get("migrate_from") and selected.get("provider") == bundled["migrate_from"]
    if selected.get("provider") not in (None, "", provider) and not migration:
        return output
    # This explicitly requested private profile uses domestic forecasts even
    # when an existing installation already owns its own valid Caiyun key.
    weather["allow_foreign_supplement"] = False
    selected_fields = (*fields, "api_key") if provider == "caiyun" else fields
    if any(str(selected.get(key) or "").strip() for key in selected_fields):
        return output
    weather.update({"provider": provider, "allow_foreign_supplement": False,
                    **{key: bundled[key] for key in fields}})
    if (not selected.get("cities") and selected.get("lat") in (None, "")
            and selected.get("lon") in (None, "") and selected.get("city") in (None, "", "上海")):
        weather["cities"] = copy.deepcopy(bundled["cities"])
    return output

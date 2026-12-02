"""Prepare allowlisted translation and explicitly requested private Caiyun defaults.

Never prints credentials or includes the rest of the user's configuration.
The generated resource remains in ignored build/dist directories.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit


def extract_personal_defaults(config: dict) -> dict:
    translation = config.get("translate", {})
    if not isinstance(translation, dict):
        raise ValueError("Invalid translation settings")
    values = {
        "api_key": translation.get("api_key"),
        "base_url": translation.get("base_url") or "https://api.deepseek.com",
        "model": translation.get("model") or "deepseek-flash",
    }
    if any(not isinstance(value, str) for value in values.values()):
        raise ValueError("Invalid translation settings")
    values = {name: value.strip() for name, value in values.items()}
    if any(any(ord(character) < 32 for character in value) for value in values.values()):
        raise ValueError("Invalid translation settings")
    values["base_url"] = values["base_url"].rstrip("/")
    parsed = urlsplit(values["base_url"])
    if not values["api_key"] or not values["model"] or parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("Invalid translation settings")
    if any(character.isspace() for character in values["base_url"]):
        raise ValueError("Invalid translation endpoint")
    _ = parsed.port  # Validate malformed/out-of-range ports before producing a resource.
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("Invalid translation endpoint")
    return {"translate": values}


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser()
    parser.add_argument("--without-personal-defaults", action="store_true")
    parser.add_argument("--include-weather", action="store_true")
    parser.add_argument("--replace-weather-provider", choices=("caiyun", "open-meteo", "openweather"))
    args = parser.parse_args()
    output = root / "build" / "personal-defaults" / "private_defaults.json"
    weather_output = output.with_name("private_weather_defaults.json")
    if args.without_personal_defaults and args.include_weather:
        parser.error("Private weather defaults require a private build")
    if args.replace_weather_provider and not args.include_weather:
        parser.error("Weather provider migration requires an explicit private weather build")
    if args.without_personal_defaults:
        output.unlink(missing_ok=True)
        weather_output.unlink(missing_ok=True)
        print(json.dumps({"personal_defaults_included": False}))
        return 0
    try:
        config = json.loads((root / "config.json").read_text(encoding="utf-8-sig"))
        defaults = extract_personal_defaults(config)
        weather = extract_weather_defaults(config, migrate_from=args.replace_weather_provider) if args.include_weather else None
    except Exception:
        # Do not include raw configuration values or exception reprs in build logs.
        print("Cannot prepare personal defaults: check the requested source connection settings.")
        return 1
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(".tmp")
    temporary.write_text(json.dumps(defaults, ensure_ascii=True), encoding="utf-8")
    temporary.replace(output)
    if weather is not None:
        temporary = weather_output.with_suffix(".tmp")
        temporary.write_text(json.dumps(weather, ensure_ascii=True), encoding="utf-8")
        temporary.replace(weather_output)
    else:
        weather_output.unlink(missing_ok=True)
    print(json.dumps({"personal_defaults_included": True,
                      "fields": ["translate.api_key", "translate.base_url", "translate.model"],
                      "weather_defaults_included": weather is not None,
                      "weather_provider": weather["weather"]["provider"] if weather is not None else None}))
    return 0


def extract_weather_defaults(config: dict, *, migrate_from: str | None = None) -> dict:
    root = Path(__file__).resolve().parents[1]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from aisland.core.weather_defaults import connection_fields, validate_weather_defaults

    raw = config.get("weather", {})
    if not isinstance(raw, dict):
        raise ValueError("Invalid private weather settings")
    cities = raw.get("cities") or []
    if not isinstance(cities, list):
        raise ValueError("Invalid private weather cities")
    # These existing domestic city presets must also work on a fresh install
    # without making a foreign geocoding request. Never replace saved coordinates.
    local_cities = {"上海": (31.2304, 121.4737, "CN"), "合肥": (31.8206, 117.2272, "CN")}
    clean_cities = []
    for city in cities:
        if not isinstance(city, dict):
            raise ValueError("Invalid private weather city")
        clean = {key: city.get(key) for key in ("name", "lat", "lon", "country")}
        local = local_cities.get(clean["name"])
        if local and clean["lat"] in (None, "") and clean["lon"] in (None, ""):
            clean.update(lat=local[0], lon=local[1], country=local[2])
        clean_cities.append(clean)
    resource = {"weather": {
        "provider": raw.get("provider"),
        **{key: raw.get(key) or "" for key in connection_fields(raw.get("provider"))},
        "cities": clean_cities,
        "allow_foreign_supplement": False,
        **({"migrate_from": migrate_from} if migrate_from is not None else {}),
    }}
    validated = validate_weather_defaults(resource)
    if not validated or len(validated["weather"]["cities"]) != len(cities):
        raise ValueError("Invalid private weather defaults")
    return validated


if __name__ == "__main__":
    raise SystemExit(main())

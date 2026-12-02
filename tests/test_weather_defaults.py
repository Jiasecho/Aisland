"""Explicit private Caiyun defaults; fictional credentials, no network."""
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from aisland.core.weather_defaults import apply_weather_defaults, load_weather_defaults, validate_weather_defaults

PROJECT = Path(__file__).resolve().parents[1]
PRIVATE = {"weather": {"provider": "caiyun", "caiyun_app_key": "FICTIONAL-APP",
                       "caiyun_app_secret": "FICTIONAL-SECRET", "caiyun_token": "",
                       "allow_foreign_supplement": False,
                       "cities": [{"name": "上海", "lat": 31.23, "lon": 121.47, "country": "CN"}]}}
DEFAULT = {"weather": {"provider": "caiyun", "caiyun_app_key": "", "caiyun_app_secret": "",
                       "caiyun_token": "", "api_key": "", "city": "上海", "lat": None, "lon": None,
                       "cities": [], "allow_foreign_supplement": True, "use_bundled_defaults": True}}


class WeatherDefaultsTests(unittest.TestCase):
    def effective(self, selected=None):
        config = copy.deepcopy(DEFAULT)
        config["weather"].update(selected or {})
        return apply_weather_defaults(config, {"weather": selected or {}}, PRIVATE)["weather"]

    def test_resource_only_allows_the_domestic_provider_and_exact_fields(self):
        self.assertEqual(validate_weather_defaults(PRIVATE), PRIVATE)
        for path, value in (("provider", "https://unapproved.invalid"),
                            ("allow_foreign_supplement", True), ("caiyun_app_key", {})):
            raw = copy.deepcopy(PRIVATE)
            raw["weather"][path] = value
            self.assertEqual(validate_weather_defaults(raw), {})
        raw = copy.deepcopy(PRIVATE)
        raw["mail"] = {"password": "FICTIONAL-NOT-ALLOWED"}
        self.assertEqual(validate_weather_defaults(raw), {})

    def test_absent_connection_uses_caiyun_and_city_defaults_without_mutating_inputs(self):
        original = copy.deepcopy(DEFAULT)
        effective = self.effective()
        self.assertEqual(effective["caiyun_app_key"], "FICTIONAL-APP")
        self.assertEqual(effective["cities"], PRIVATE["weather"]["cities"])
        self.assertFalse(effective["allow_foreign_supplement"])
        self.assertEqual(DEFAULT, original)

    def test_user_keys_and_partial_keys_are_not_replaced_or_mixed(self):
        for selected in ({"caiyun_app_key": "USER-KEY", "caiyun_app_secret": "USER-SECRET"},
                         {"caiyun_app_key": "PARTIAL-USER-KEY"}, {"caiyun_token": "USER-TOKEN"}):
            effective = self.effective(selected)
            for field, value in selected.items():
                self.assertEqual(effective[field], value)
            self.assertNotEqual(effective["caiyun_app_secret"], "FICTIONAL-SECRET")
            self.assertFalse(effective["allow_foreign_supplement"])

    def test_explicit_other_providers_and_opt_out_are_respected(self):
        for selected in ({"provider": "open-meteo"}, {"provider": "openweather"},
                         {"use_bundled_defaults": False}):
            effective = self.effective(selected)
            self.assertEqual(effective["caiyun_app_key"], "")
            self.assertTrue(effective["allow_foreign_supplement"])

    def test_user_locations_are_preserved(self):
        custom = [{"name": "fixture city", "lat": 40, "lon": 100, "country": "CN"}]
        self.assertEqual(self.effective({"cities": custom})["cities"], custom)
        self.assertEqual(self.effective({"city": "fixture", "lat": 40, "lon": 100})["cities"], [])

    def test_source_mode_and_invalid_resources_do_not_load_credentials(self):
        with tempfile.TemporaryDirectory(dir=PROJECT / "build") as folder:
            root = Path(folder)
            path = root / "private_weather_defaults.json"
            path.write_text(json.dumps(PRIVATE), encoding="utf-8")
            self.assertEqual(load_weather_defaults(root, frozen=True), PRIVATE)
            with patch.object(Path, "read_text", side_effect=AssertionError("source must not read private weather")):
                self.assertEqual(load_weather_defaults(root, frozen=False), {})
            path.write_text("invalid", encoding="utf-8")
            self.assertEqual(load_weather_defaults(root, frozen=True), {})

    def test_extractor_excludes_unrelated_credentials(self):
        spec = importlib.util.spec_from_file_location("weather_prepare_fixture", PROJECT / "scripts/prepare_personal_defaults.py")
        prepare = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(prepare)
        config = {**copy.deepcopy(PRIVATE), "mail": {"password": "FICTIONAL-EXCLUDED"}}
        config["weather"]["api_key"] = "FICTIONAL-OTHER-WEATHER"
        config["weather"]["extra"] = "FICTIONAL-EXCLUDED"
        config["weather"]["cities"][0]["private_path"] = "FICTIONAL-EXCLUDED"
        self.assertEqual(prepare.extract_weather_defaults(config), PRIVATE)


class QWeatherDefaultsTests(unittest.TestCase):
    def profile(self):
        return {"weather": {"provider": "qweather", "qweather_api_host": "fixture.qweatherapi.com",
                            "qweather_api_key": "FICTIONAL-QWEATHER-KEY", "allow_foreign_supplement": False,
                            "cities": [{"name": "上海", "lat": 31.23, "lon": 121.47, "country": "CN"}]}}

    def test_allowlist_accepts_only_the_dedicated_connection_and_city_data(self):
        profile = self.profile()
        self.assertEqual(validate_weather_defaults(profile), profile)
        for field, value in (("qweather_api_host", "other.invalid"), ("qweather_api_key", ""),
                             ("caiyun_token", "FICTIONAL-UNRELATED"), ("password", "FICTIONAL-EXCLUDED")):
            bad = copy.deepcopy(profile)
            bad["weather"][field] = value
            self.assertEqual(validate_weather_defaults(bad), {})

    def test_existing_partial_connection_and_other_providers_are_not_overwritten(self):
        base = {"weather": {"provider": "qweather", "qweather_api_host": "", "qweather_api_key": ""}}
        result = apply_weather_defaults(base, {}, self.profile())
        self.assertEqual(result["weather"]["qweather_api_key"], "FICTIONAL-QWEATHER-KEY")
        for selected in ({"qweather_api_host": "own.qweatherapi.com"}, {"qweather_api_key": "OWN-KEY"},
                         {"provider": "caiyun"}, {"use_bundled_defaults": False}):
            actual = copy.deepcopy(base)
            actual["weather"].update(selected)
            output = apply_weather_defaults(actual, {"weather": selected}, self.profile())
            self.assertEqual(output["weather"]["qweather_api_key"], selected.get("qweather_api_key", ""))

    def test_extractor_never_copies_the_other_providers_credentials(self):
        spec = importlib.util.spec_from_file_location("qweather_prepare_fixture", PROJECT / "scripts/prepare_personal_defaults.py")
        prepare = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(prepare)
        config = self.profile()
        config["weather"].update(caiyun_app_secret="FICTIONAL-OLD-SECRET", api_key="FICTIONAL-OTHER-PROVIDER")
        self.assertEqual(prepare.extract_weather_defaults(config), self.profile())

    def test_provider_migration_requires_an_explicit_profile_and_respects_opt_out(self):
        profile = self.profile()
        profile["weather"]["migrate_from"] = "caiyun"
        self.assertEqual(validate_weather_defaults(profile), profile)
        selected = {"provider": "caiyun", "caiyun_app_key": "OWN-CAIYUN-KEY"}
        base = {"weather": {**selected, "qweather_api_key": "", "qweather_api_host": ""}}
        changed = apply_weather_defaults(base, {"weather": selected}, profile)["weather"]
        self.assertEqual(changed["provider"], "qweather")
        self.assertEqual(changed["qweather_api_key"], "FICTIONAL-QWEATHER-KEY")
        self.assertEqual(changed["caiyun_app_key"], "OWN-CAIYUN-KEY")
        selected["use_bundled_defaults"] = False
        self.assertEqual(apply_weather_defaults(base, {"weather": selected}, profile)["weather"]["provider"], "caiyun")

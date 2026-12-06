"""Only in-memory HTTP transport and synthetic weather; never contacts an API."""
import copy
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import httpx
from PySide6 import QtWidgets, QtCore
from aisland.core.config import cfg
from aisland.services import weather
from aisland.ui.pages.info import WeatherPage
from test_qweather import CURRENT, DAILY, NOW

app = QtWidgets.QApplication([])
OPTIONS = {"provider": "qweather", "qweather_api_host": "fixture.qweatherapi.com",
           "qweather_api_key": "FICTIONAL-QWEATHER-KEY"}
CITY = {"name": "合肥", "lat": 31.82, "lon": 117.23, "country": "CN"}


class QWeatherIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.service = weather.WeatherService()
        self.service._client.close()
        self.requests = []
        self.handler = self.default_handler
        self.service._client = httpx.Client(transport=httpx.MockTransport(self.route))
        self.addCleanup(self.service._client.close)
        self.addCleanup(self.service.stop)
        patcher = patch("aisland.services.qweather.time.time", return_value=NOW)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.service._geocode = Mock(side_effect=AssertionError("Foreign geocoding was used"))
        self.service._fill_daily = Mock(side_effect=AssertionError("Foreign forecast supplement was used"))

    def route(self, request):
        self.requests.append(request)
        return self.handler(request)

    def default_handler(self, request):
        if "/current/" in request.url.path:
            return httpx.Response(200, json=CURRENT)
        if "/hourly/" in request.url.path:
            return httpx.Response(200, json={"hours": []})
        if "/daily/" in request.url.path:
            return httpx.Response(200, json=DAILY)
        if request.url.path == "/geo/v2/city/lookup":
            return httpx.Response(200, json={"code": "200", "location": [
                {"lat": "31.82", "lon": "117.23", "country": "中国"}]})
        raise AssertionError("Unexpected request")

    def test_credentials_stay_in_headers_and_only_the_dedicated_host_is_used(self):
        result = self.service._fetch_one(OPTIONS, CITY)
        self.assertTrue(result["ok"])
        self.assertEqual(len(self.requests), 3)
        self.assertTrue(self.requests[0].url.path.endswith("/current/31.82/117.23"))
        for request in self.requests:
            self.assertEqual(request.url.host, "fixture.qweatherapi.com")
            self.assertEqual(request.headers["X-QW-Api-Key"], OPTIONS["qweather_api_key"])
            self.assertNotIn(OPTIONS["qweather_api_key"], str(request.url))
            self.assertEqual(request.url.params["localTime"], "true")
        self.service._fill_daily.assert_not_called()
        self.service._geocode.assert_not_called()

    def test_five_days_are_requested_and_all_five_reach_the_weather_page(self):
        days = []
        for index in range(5):
            row = copy.deepcopy(DAILY["days"][0])
            row["forecastStartTime"] = (datetime.fromtimestamp(NOW, timezone.utc) +
                                         timedelta(days=index)).isoformat()
            row["temperatureMax"]["value"] = 8 + index
            days.append(row)

        def handler(request):
            if "/daily/" in request.url.path:
                self.assertEqual(request.url.params["days"], "5")
                return httpx.Response(200, json={"days": days})
            return self.default_handler(request)

        self.handler = handler
        result = self.service._fetch_one(OPTIONS, CITY)
        self.assertEqual(len(result["daily"]), 5)
        self.assertEqual(result["daily"][-1]["date"], "2026-12-06")
        page = WeatherPage(SimpleNamespace(weather=self.service))
        page.set_cities([result])
        self.assertEqual(len(page.daily.items), 5)
        page.deleteLater()

    def test_city_lookup_uses_qweather_and_successful_coordinates_are_cached(self):
        city = {"name": "合肥"}
        for _ in range(2):
            self.assertTrue(self.service._fetch_one(OPTIONS, city)["ok"])
        geocodes = [request for request in self.requests if request.url.path.startswith("/geo/")]
        self.assertEqual(len(geocodes), 1)
        self.assertEqual(geocodes[0].url.params["location"], "合肥")

    def test_auth_failure_does_not_retry_or_echo_the_response(self):
        self.handler = lambda request: httpx.Response(401, json={"detail": OPTIONS["qweather_api_key"]})
        with self.assertRaises(ValueError) as caught:
            self.service._fetch_one(OPTIONS, CITY)
        self.assertEqual(len(self.requests), 1)
        self.assertNotIn(OPTIONS["qweather_api_key"], str(caught.exception))

    def test_redirect_cannot_forward_a_credential_to_another_host(self):
        self.handler = lambda request: httpx.Response(302, headers={"Location": "https://other.invalid/"})
        with self.assertRaises(ValueError):
            self.service._fetch_one(OPTIONS, CITY)
        self.assertEqual(len(self.requests), 1)

    def test_forecast_permission_failure_keeps_the_valid_current_weather(self):
        def handler(request):
            if "/hourly/" in request.url.path:
                return httpx.Response(403, json={"detail": "PRIVATE-RESPONSE"})
            return self.default_handler(request)
        self.handler = handler
        result = self.service._fetch_one(OPTIONS, CITY)
        self.assertTrue(result["ok"])
        self.assertEqual(result["temp"], 0)
        self.assertEqual(len(result["daily"]), 1)
        self.assertIn("预报暂不可用", result["error"])
        self.assertNotIn("PRIVATE-RESPONSE", result["error"])

    def test_forecast_network_failure_uses_the_bounded_city_recovery_budget(self):
        def handler(request):
            if "/hourly/" in request.url.path:
                raise httpx.ReadTimeout("SECRET RESPONSE")
            return self.default_handler(request)
        self.handler = handler
        result = self.service._fetch_one(OPTIONS, CITY)
        self.assertTrue(result["ok"] and result["_retryable"])
        self.assertNotIn("SECRET RESPONSE", result["error"])
        self.service._done([{**result, "index": 0}])
        self.assertTrue(self.service._retry_timer.isActive())
        self.assertEqual(self.service._retry_targets, frozenset({"合肥"}))

    def test_missing_host_never_contacts_a_legacy_or_foreign_fallback(self):
        with self.assertRaises(ValueError):
            self.service._fetch_one({**OPTIONS, "qweather_api_host": ""}, CITY)
        self.assertEqual(self.requests, [])

    def test_add_city_uses_the_selected_provider_and_preserves_existing_cities(self):
        cfg.set("weather", {**OPTIONS, "cities": [CITY]}, save=False)
        self.service.refresh = Mock()
        def background(fn, *args, on_done, on_error):
            on_done(fn(*args))
        with patch.object(weather, "run_bg", side_effect=background):
            self.service.add_city("新城市")
        self.assertEqual(len(cfg.get("weather.cities")), 2)
        self.assertEqual(cfg.get("weather.cities")[0], CITY)
        self.assertEqual(self.requests[0].url.path, "/geo/v2/city/lookup")

    def test_weather_page_displays_provider_and_all_attributions_as_plain_text(self):
        result = self.service._fetch_one(OPTIONS, CITY)
        page = WeatherPage(SimpleNamespace(weather=self.service))
        page.set_cities([result])
        self.assertIn("和风天气", page.source.text())
        for value in result["attributions"]:
            self.assertIn(value, page.source.text())
        self.assertEqual(page.source.textFormat(), QtCore.Qt.TextFormat.PlainText)
        page.deleteLater()


if __name__ == "__main__":
    unittest.main(verbosity=2)

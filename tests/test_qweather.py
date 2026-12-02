"""Weather API v1 normalization; original synthetic data and no network."""
from datetime import datetime, timezone
import copy
import unittest
from unittest.mock import patch

from aisland.services.qweather import api_base, icon_code, parse_qweather

NOW = datetime(2026, 12, 2, 0, 0, tzinfo=timezone.utc).timestamp()
CURRENT = {"validTime": "2026-12-02T08:00+08:00", "condition": {"text": "晴", "code": "100"},
           "temperature": {"value": 0, "unit": "°C"}, "feelsLike": {"value": -2, "unit": "°C"},
           "humidity": 0.65, "wind": {"speed": {"value": 3.2, "unit": "m/s"},
                                      "direction": {"degree": 90}},
           "pressure": {"value": 1012, "unit": "hPa"}, "visibility": {"value": 12000, "unit": "m"},
           "cloudCover": 0.1, "metadata": {"attributions": ["QWeather", "https://www.qweather.com/"]}}
DAILY = {"days": [{"forecastStartTime": "2026-12-01T16:00Z",
                   "temperatureMin": {"value": -3}, "temperatureMax": {"value": 8},
                   "daytime": {"condition": {"code": "101"}},
                   "astro": {"sunrise": "2026-12-02T06:40+08:00", "sunset": "2026-12-02T17:10+08:00"}}],
         "metadata": {"attributions": ["QWeather", "Synthetic station"]}}


class QWeatherParsingTests(unittest.TestCase):
    def parse(self, current=None, hourly=None, daily=None):
        with patch("aisland.services.qweather.time.time", return_value=NOW):
            return parse_qweather(CURRENT if current is None else current, hourly, daily)

    def test_v1_units_fractions_zero_temperature_and_attribution(self):
        result = self.parse(daily=DAILY)
        self.assertEqual((result["temp"], result["feels_like"], result["humidity"]), (0, -2, 65))
        self.assertEqual((result["wind"], result["visibility"], result["clouds"]), (3.2, 12000, 10))
        self.assertEqual((result["tz_offset"], result["temp_min"], result["temp_max"]), (28800, -3, 8))
        self.assertEqual(result["daily"][0]["date"], "2026-12-02")
        self.assertIsNotNone(result["sunrise"])
        self.assertEqual(result["attributions"], ["QWeather", "https://www.qweather.com/", "Synthetic station"])
        self.assertEqual(result["source"], "和风天气")

    def test_twenty_four_hours_become_eight_three_hour_slots(self):
        rows = []
        for index in range(1, 25):
            rows.append({"forecastTime": datetime.fromtimestamp(NOW + index * 3600, timezone.utc).isoformat(),
                         "temperature": {"value": index}, "condition": {"code": "305"},
                         "precipitation": {"probability": 0.3}})
        result = self.parse(hourly={"hours": rows})
        self.assertEqual([row["temp"] for row in result["hourly"]], list(range(1, 25, 3)))
        self.assertTrue(all(row["pop"] == 0.3 for row in result["hourly"]))

    def test_absent_fields_stay_unknown_instead_of_inventing_values(self):
        current = {"temperature": {"value": 0}, "condition": {"code": "unfamiliar"}}
        result = self.parse(current)
        self.assertIsNone(result["humidity"])
        self.assertIsNone(result["wind"])
        self.assertEqual(result["daily"], [])
        self.assertEqual(result["icon"], "03d")
        for value in (None, "20", True, float("nan"), float("inf")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.parse({"temperature": {"value": value}})

    def test_day_night_rain_snow_thunder_and_fog_icons(self):
        cases = {"100": "01d", "150": "01n", "101": "02d", "104": "04d", "302": "11d",
                 "305": "10d", "350": "09n", "400": "13d", "456": "13n", "501": "50d"}
        for code, expected in cases.items():
            self.assertEqual(icon_code(code), expected)

    def test_only_a_dedicated_https_host_can_receive_the_key(self):
        self.assertEqual(api_base("Example.XY.qweatherapi.com"), "https://example.xy.qweatherapi.com")
        self.assertEqual(api_base("https://example.qweatherapi.com/"), "https://example.qweatherapi.com")
        invalid = ("", "qweatherapi.com", "devapi.qweather.com", "http://example.qweatherapi.com",
                   "https://example.qweatherapi.com.evil.invalid", "example.qweatherapi.com/path",
                   "https://fixture-secret@example.qweatherapi.com", "example.qweatherapi.com:80",
                   "example.qweatherapi.com?key=fixture-secret", "ex\nample.qweatherapi.com")
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(ValueError) as caught:
                api_base(value)
            self.assertNotIn("fixture-secret", str(caught.exception))

    def test_rejects_zero_result_even_if_a_temperature_was_present(self):
        current = copy.deepcopy(CURRENT)
        current["metadata"]["zeroResult"] = True
        with self.assertRaises(ValueError):
            self.parse(current)

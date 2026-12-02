"""收起态宽度检查跑在子进程里。

test_maintenance 断言主测试进程没有导入 PySide6，所以任何会 import Qt 的模块
都必须在子进程里加载。这里只计算排版，不绘制窗口。
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from PySide6 import QtCore, QtGui, QtWidgets      # noqa: E402

_app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

# Exercise real font metrics even when Qt's offscreen platform starts without
# the system font database. These are the application's existing fallbacks.
for filename in ("SegUIVar.ttf", "segoeui.ttf", "seguisb.ttf", "seguisym.ttf", "segmdl2.ttf"):
    font_path = Path(os.environ.get("SystemRoot", "C:/Windows")) / "Fonts" / filename
    if font_path.is_file():
        QtGui.QFontDatabase.addApplicationFont(str(font_path))

from aisland.ui import compact                    # noqa: E402

WEATHER = ("\ue9b9", "11°", None)


def view(kind: str, badges: int, weather=None):
    cv = compact.CompactView()
    cv.view = kind
    cv.weather = weather
    cv.badges = tuple("#f1bf27" for _ in range(badges))
    return cv


class CompactWidthTests(unittest.TestCase):
    def widths(self, badges: int):
        return {
            "pet": view("pet", badges).size_hint(),
            "clock": view("clock", badges).size_hint(),
            "clock_weather": view("clock", badges, WEATHER).size_hint(),
        }

    def test_clock_and_pet_share_one_width(self):
        self.assertEqual(compact.W_IDLE, 150, "keep the original compact width")
        for badges in range(0, 5):
            got = self.widths(badges)
            self.assertEqual(got["clock"], (150 + 14 * badges, compact.H_IDLE))
            self.assertEqual(got["pet"], got["clock"], f"badges={badges}")
            self.assertEqual(got["pet"], got["clock_weather"], f"weather must not widen the pill; badges={badges}")

    def test_weather_never_overlaps_clock(self):
        for badges in range(0, 5):
            cv = view("clock", badges, WEATHER)
            lay = cv.idle_layout()
            self.assertEqual(lay["width"], cv.size_hint()[0])
            w = lay["weather"]
            if w is None:                      # 字体偏宽时允许不画，但绝不能重叠
                continue
            self.assertGreaterEqual(w["left"], lay["clock_x"] + lay["clock_w"] + 6, f"badges={badges}")
            self.assertLessEqual(w["right"], lay["width"] - 12, f"badges={badges}")

    def test_weather_is_drawn_when_there_is_room(self):
        with mock.patch.object(compact, "W_IDLE", 320):
            lay = view("clock", 1, WEATHER).idle_layout()
        w = lay["weather"]
        self.assertIsNotNone(w)
        self.assertGreaterEqual(w["left"], lay["clock_x"] + lay["clock_w"] + 6)
        self.assertLessEqual(w["right"], lay["width"] - 12)

    def test_weather_is_dropped_when_there_is_no_room(self):
        with mock.patch.object(compact, "W_IDLE", 80):
            lay = view("clock", 4, WEATHER).idle_layout()
        self.assertIsNone(lay["weather"])          # 宁可不画，也不压到时间上
        self.assertIsNone(view("clock", 0, None).idle_layout()["weather"])

    def test_activity_with_status_and_task_stays_within_cap(self):
        for sub in ("任务中断，请重试 · 审查文件夹中的代码",
                    "查看 Aisland 最新进度 · 你的助手想问你一个问题"):
            cv = compact.CompactView()
            cv.show_activity({"title": "WorkBuddy", "sub": sub}, 4.0)
            w, h = cv.size_hint()
            self.assertLessEqual(w, 460)
            self.assertGreater(w, 220)
            self.assertEqual(h, compact.H_ACT)

    def test_network_rate_units_and_unavailable_values(self):
        examples = ((None, "—"), (float("nan"), "—"),
                    (float("inf"), "—"), (-50, "0B"), (0, "0B"),
                    (128, "128B"), (1023, "1023B"), (1024, "1.0K"),
                    (1024 ** 2, "1.0M"), (1024 ** 3, "1.0G"),
                    (1024 ** 4, "1.0T"), (1023.6 * 1024, "1.0M"),
                    (99.99 * 1024 ** 2, "100M"))
        for value, expected in examples:
            with self.subTest(value=value):
                self.assertEqual(compact.format_network_rate(value), expected)

    def test_network_rates_fit_between_clock_weather_and_badges(self):
        rates = (None, {"upload": 0, "download": 0},
                 {"upload": 1023, "download": 99.9 * 1024 ** 2},
                 {"upload": 999 * 1024 ** 3, "download": 99.9 * 1024 ** 4},
                 {"upload": 1023 * 1024 ** 2, "download": 99.99 * 1024 ** 2})
        for badges in range(6):
            for temperature in ("18°", "-18°", "-100°"):
                cv = view("clock", badges, (WEATHER[0], temperature, None))
                expected_size = cv.size_hint()
                expected_bounds = None
                for rate in rates:
                    cv.network = rate
                    with self.subTest(badges=badges, temperature=temperature, rate=rate), \
                         mock.patch.object(compact.time, "strftime", return_value="23:59"):
                        lay = cv.idle_layout()
                        n, w = lay["network"], lay["weather"]
                        self.assertIsNotNone(n, "normal compact width must show both network rows")
                        self.assertIsNotNone(w, "network must retain the weather")
                        self.assertGreaterEqual(n["left"], lay["clock_x"] + lay["clock_w"] + 5)
                        self.assertLessEqual(n["right"] + 5, w["left"])
                        self.assertLessEqual(w["right"], lay["width"] - 12 - 13 * badges)
                        self.assertEqual(w["right"], 134, "badges must not move the weather")
                        self.assertLessEqual(2 * n["line_h"], compact.H_IDLE)
                        self.assertTrue(n["rows"][0].startswith("↑"))
                        self.assertTrue(n["rows"][1].startswith("↓"))
                        self.assertEqual((n["left"] + n["right"]) / 2, 75)
                        self.assertEqual(n["width"], 34)
                        fm = QtGui.QFontMetrics(n["font"])
                        self.assertTrue(all(fm.horizontalAdvance(row) <= n["width"] for row in n["rows"]))
                        self.assertEqual(cv.size_hint(), expected_size, "traffic must not resize the pill")
                        bounds = (n["left"], n["right"])
                        if expected_bounds is None:
                            expected_bounds = bounds
                        self.assertEqual(bounds, expected_bounds, "traffic must not move the network column")
                        painter = mock.Mock()
                        rect = QtCore.QRectF(13, 7, lay["width"], compact.H_IDLE)
                        cv._paint_idle(painter, rect, 1)
                        drawn = [call.args for call in painter.drawText.call_args_list
                                 if call.args[-1] in n["rows"]]
                        self.assertEqual(len(drawn), 2)
                        for text_rect, flags, text in drawn:
                            self.assertEqual(text_rect.center().x(), rect.x() + 75,
                                             "each drawn row must share the original body center")
                            self.assertTrue(flags & QtCore.Qt.AlignmentFlag.AlignHCenter)
                            self.assertFalse(flags & QtCore.Qt.AlignmentFlag.AlignLeft)
                            self.assertEqual(text_rect.width(), 34)

    def test_network_without_weather_and_during_narrow_animation(self):
        for weather in (None, WEATHER, (WEATHER[0], "-100°", None)):
            cv = view("clock", 5, weather)
            cv.set_network({"upload": 99.9 * 1024 ** 2, "download": 1023})
            for width in range(80, int(cv.size_hint()[0]) + 1):
                lay = cv.idle_layout(width)
                n = lay["network"]
                if n is None:
                    continue
                with self.subTest(weather=weather, width=width):
                    self.assertGreaterEqual(n["left"], lay["clock_x"] + lay["clock_w"] + 5)
                    if lay["weather"] is not None:
                        self.assertLessEqual(n["right"] + 5, lay["weather"]["left"])
                    self.assertLessEqual(n["right"], width - 12 - 13 * len(cv.badges))
                    self.assertEqual((n["left"] + n["right"]) / 2,
                                     (width - 14 * len(cv.badges)) / 2)
            self.assertIsNotNone(cv.idle_layout()["network"])
            self.assertEqual((cv.idle_layout()["network"]["left"] +
                              cv.idle_layout()["network"]["right"]) / 2, 75)
            self.assertIsNone(cv.idle_layout(80)["network"])


if __name__ == "__main__":
    unittest.main()

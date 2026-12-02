"""Exercise OLED behavior through the real app, using two synthetic Qt displays."""
from pathlib import Path
import os
import sys
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6 import QtCore, QtGui, QtTest, QtWidgets

from aisland import app as application
from aisland.core.config import cfg
from aisland.ui.displays import DisplayIslands
from aisland.ui.island import Island
from aisland.ui.theme import G


def settle(island):
    island.timer.stop()
    for _ in range(110):
        island._last = time.perf_counter() - 1 / 60
        island._tick()
    island.timer.stop()


class OledChecks(unittest.TestCase):
    displays = None

    def setUp(self):
        self.main, self.side = list(self.displays.views.values())
        cfg.set("island.expand_mode", "never", save=False)
        cfg.set("island.oled.screens", {}, save=False)
        self.cursor = patch.object(QtGui.QCursor, "pos", return_value=QtCore.QPoint(700, 800))
        self.cursor.start()
        self.addCleanup(self.cursor.stop)
        for view in (self.main, self.side):
            island = view.island
            island.locks.clear()
            island.compact.activity = None
            island.compact.set_sub_running(False)
            island.set_fullscreen_hidden(False)
            island.wake_oled()
            island.collapse()
            island.edge = "top"
            island.pos_frac = .5
            island.oled.offset_px = 0
            settle(island)

    def expire(self, island, seconds=700):
        island.oled.last_interaction = time.monotonic() - seconds
        island.oled.next_shift = time.monotonic() + 1000
        island.update_oled()

    def test_per_screen_controls_persist_and_other_display_is_unchanged(self):
        main, side = self.main, self.side
        for view in (main, side):
            view.pages["set"].on_show()
        main.pages["set"]._rows["oled_enabled"].btn.clicked.emit()
        self.assertFalse(main.island.oled.options.enabled)
        self.assertTrue(side.island.oled.options.enabled)
        self.assertFalse(main.pages["set"]._rows["oled_pixel_shift"].isEnabled())
        self.assertTrue(side.pages["set"]._rows["oled_pixel_shift"].isEnabled())
        main.pages["set"]._rows["oled_enabled"].btn.clicked.emit()
        main.pages["set"]._rows["oled_auto_hide"].btn.clicked.emit()
        self.assertTrue(main.island.oled.options.auto_hide)
        self.assertFalse(side.island.oled.options.auto_hide)
        cfg.load()
        self.assertTrue(main.island.oled.options.auto_hide)
        self.assertFalse(side.island.oled.options.auto_hide)
        # The real context/menu actions use the same per-screen setter.
        self.displays.ctx.settings.oled_pixel_shift(side.island, False)
        self.assertFalse(side.island.oled.options.pixel_shift)
        self.assertTrue(main.island.oled.options.pixel_shift)
        for view in (main, side):
            view.pages["set"].on_hide()

    def test_shift_is_physical_and_never_writes_the_docking_position(self):
        for view in (self.main, self.side):
            island = view.island
            before = island.body.center() + QtCore.QPointF(island._win_origin)
            saved = cfg.get("island.screen_positions", {}).copy()
            island.oled.next_shift = time.monotonic() - 1
            island.update_oled()
            after = island.body.center() + QtCore.QPointF(island._win_origin)
            self.assertAlmostEqual((after.x() - before.x()) * island.scr.devicePixelRatio(), 2, places=4)
            self.assertAlmostEqual(after.y(), before.y(), places=4)
            self.assertEqual(island.pos_frac, .5)
            self.assertEqual(cfg.get("island.screen_positions", {}), saved)
            with patch.object(island.backdrop, "request") as capture:
                island._request_backdrop()
            region = capture.call_args.args[1]
            self.assertTrue(region.contains(island.body.toAlignedRect().translated(island._win_origin)))

    def test_dim_darkens_rendered_pixels_and_pointer_restores_immediately(self):
        island = self.main.island
        island._bd_prev = None
        for expanded in (False, True):
            if expanded:
                island.expand("set")
                self.main.pages["set"].on_show()
                settle(island)
            # A deterministic white backing verifies that dimming does not reveal
            # a brighter desktop, and that child widgets are dimmed as well.
            with patch.object(island, "_paint_glass", side_effect=lambda p, path: p.fillPath(path, QtGui.QColor("white"))):
                before = island.grab().toImage()
                self.expire(island, 100)
                settle(island)
                self.assertGreater(island._oled_shade.amount, .4)
                after = island.grab().toImage()
            common = island.body.adjusted(6, 6, -6, -6)
            dpr = island.devicePixelRatioF()

            def brightness(image):
                return sum(sum(image.pixelColor(round((common.left() + common.width() * x / 10) * dpr),
                                                round((common.top() + common.height() * y / 6) * dpr)).getRgb()[:3])
                           for x in range(1, 10) for y in range(1, 6))

            self.assertLess(brightness(after), brightness(before) * .8)
            near = island._oled_wake_rect().center().toPoint()
            with patch.object(QtGui.QCursor, "pos", return_value=near):
                island.update_oled()
            self.assertEqual(island._oled_shade.amount, 0)

    def test_hide_pauses_capture_and_notifications_and_hotkeys_wake_it(self):
        island = self.main.island
        island.set_oled_option("auto_hide", True)
        self.expire(island)
        self.assertTrue(island._oled_hidden)
        self.assertFalse(island.isVisible())
        self.assertFalse(island.timer.isActive())
        self.assertFalse(island.poll.isActive())
        self.assertTrue(island.backdrop._paused)
        with patch.object(self.displays.app, "screenAt", return_value=island.scr):
            self.assertIs(self.displays.active_view(), self.main)
            self.displays.ctx.notify.notified.emit({"kind": "other", "name": "测试", "body": "fixture"})
            self.assertTrue(island.isVisible())
            self.assertFalse(island._oled_hidden)
            island.compact.activity = None
            self.expire(island)
            self.assertTrue(island._oled_hidden)
            island.hotkey.emit("toggle")
            self.assertTrue(island.isVisible())
            self.assertTrue(island.expanded)

    def test_hover_zone_wakes_without_stealing_focus(self):
        island = self.main.island
        island.set_oled_option("auto_hide", True)
        self.expire(island)
        with patch.object(QtGui.QCursor, "pos", return_value=island._oled_wake_rect().center().toPoint()), \
                patch.object(island, "request_focus") as focus:
            island.update_oled()
        self.assertTrue(island.isVisible())
        self.assertTrue(island.poll.isActive())
        self.assertFalse(island.backdrop._paused)
        focus.assert_not_called()

    def test_fullscreen_and_oled_hiding_remain_independent(self):
        island = self.main.island
        island.set_oled_option("auto_hide", True)
        self.expire(island)
        island.set_fullscreen_hidden(True)
        island.set_fullscreen_hidden(False)
        self.assertFalse(island.isVisible())
        self.assertTrue(island._oled_hidden)
        island.set_fullscreen_hidden(True)
        island.activity({"glyph": G.BELL, "title": "fixture"})
        self.assertFalse(island.isVisible())
        self.assertFalse(island.timer.isActive())
        island.set_fullscreen_hidden(False)
        self.assertTrue(island.isVisible())

    def test_expanded_dragging_and_subtitles_are_not_hidden(self):
        island = self.main.island
        island.set_oled_option("auto_hide", True)
        island.expand("set")
        settle(island)
        self.expire(island)
        self.assertFalse(island._oled_hidden)
        self.assertTrue(island.oled.dimmed)
        island.collapse()
        settle(island)
        island.compact.set_sub_running(True)
        self.expire(island)
        self.assertFalse(island._oled_hidden)
        self.assertFalse(island.oled.dimmed)
        island.compact.set_sub_running(False)
        island.mode = "drag"
        self.expire(island)
        self.assertFalse(island._oled_hidden)
        self.assertFalse(island.oled.dimmed)
        island.mode = "anchored"

    def test_stale_keyboard_focus_can_dim_and_a_real_key_event_restores_it(self):
        island = self.main.island
        island.expand("set")
        settle(island)
        island.locks.add("focus")
        self.expire(island, 100)
        settle(island)
        self.assertGreater(island._oled_shade.amount, .4)
        QtTest.QTest.keyClick(island, QtCore.Qt.Key.Key_A)
        self.assertEqual(island._oled_shade.amount, 0)
        island.locks.discard("focus")

    def test_shared_display_timer_drives_protection_and_settings_disable_restores(self):
        island = self.main.island
        island.set_oled_option("auto_hide", True)
        island.oled.last_interaction = time.monotonic() - 700
        with patch.object(self.displays.ctx.windows, "foreground_fullscreen_video_monitor", return_value=None):
            self.displays.timer.timeout.emit()
        self.assertTrue(island._oled_hidden)
        island.set_oled_option("enabled", False)
        self.assertTrue(island.isVisible())
        self.assertFalse(island._oled_hidden)
        self.assertEqual(island._oled_shade.amount, 0)

    def test_drag_does_not_add_the_previous_protection_offset_to_new_dock(self):
        island = self.main.island
        island.oled.offset_px = 6
        island._update_geometry()
        center = island.body.center() + QtCore.QPointF(island._win_origin)
        island.begin_drag(center.toPoint())
        self.assertEqual(island.oled.offset_px, 0)
        island._end_drag()
        settle(island)
        self.assertEqual(island.mode, "anchored")
        restored = island.body.center() + QtCore.QPointF(island._win_origin)
        self.assertAlmostEqual(restored.x(), center.x(), delta=.15)


original_open = DisplayIslands.open
def exercise(displays):
    # The offscreen Qt platform has no Windows font database of its own.
    for name in ("SegUIVar.ttf", "segoeui.ttf", "segmdl2.ttf", "msyh.ttc", "msyhbd.ttc"):
        font = Path(os.environ.get("SystemRoot", "C:/Windows")) / "Fonts" / name
        if font.is_file():
            QtGui.QFontDatabase.addApplicationFont(str(font))
    cfg.set("island.expand_mode", "never", save=False)
    original_open(displays)
    OledChecks.displays = displays
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(OledChecks))
    if not result.wasSuccessful():
        raise AssertionError("OLED integration checks failed")
    output = Path(os.environ["AISLAND_OLED_PREVIEW_DIR"])
    output.mkdir(parents=True, exist_ok=True)
    island = list(displays.views.values())[0].island
    page = list(displays.views.values())[0].pages["set"]
    for mode in ("dark", "light"):
        displays.ctx.settings.theme(island, mode)
        island.wake_oled()
        island.expand("set")
        settle(island)
        page.on_show()
        scroll = page.findChild(QtWidgets.QScrollArea)
        scroll.ensureWidgetVisible(page.oled_group)
        QtWidgets.QApplication.processEvents()
        image = island.grab().toImage()
        rect = island.path.boundingRect().adjusted(-10, -4, 10, 12)
        dpr = image.devicePixelRatio()
        crop = QtCore.QRect(round(rect.x()*dpr), round(rect.y()*dpr),
                           round(rect.width()*dpr), round(rect.height()*dpr)).intersected(image.rect())
        image.copy(crop).save(str(output / ("oled-settings-" + mode + ".png")))


report = Path(os.environ["AISLAND_USER_HOME"]) / "ui.json"
sys.argv = ["aisland", "--verify-ui", str(report)]
with patch.object(DisplayIslands, "open", exercise), patch.object(Island, "register_hotkeys"):
    result = application.main()
assert result == 0

"""Real dual-screen UI policy with synthetic covering apps and pointer positions."""
from pathlib import Path
import os
import sys
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6 import QtCore, QtGui
from aisland import app as application
from aisland.core.config import cfg
from aisland.ui.displays import DisplayIslands
from aisland.ui.island import Island


def settle(island):
    island.timer.stop()
    for _ in range(110):
        island._last = time.perf_counter() - 1 / 60
        island._tick()
    island.timer.stop()


class AppHoverChecks(unittest.TestCase):
    displays = None

    def setUp(self):
        self.main, self.side = self.displays.views.values()
        self.position = QtCore.QPoint(10000, 10000)
        self.covered = frozenset()
        for patcher in (
            patch.object(QtGui.QCursor, "pos", side_effect=lambda: self.position),
            patch.object(self.displays.ctx.windows, "covering_app_monitors", side_effect=lambda: self.covered),
            patch("aisland.ui.island.user32.GetAsyncKeyState", return_value=0),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        cfg.set("island.expand_mode", "hover", save=False)
        cfg.set("island.passthrough", False, save=False)
        cfg.set("island.oled.screens", {}, save=False)
        for view in (self.main, self.side):
            island = view.island
            island.locks.clear()
            island.compact.activity = None
            island.compact.set_sub_running(False)
            island.mode = "anchored"
            island.set_app_hover_only(False)
            island.set_fullscreen_hidden(False)
            island.wake_oled()
            island.collapse()
            settle(island)

    def cover_main(self):
        self.covered = frozenset({self.main.island.scr.geometry().topLeft().toTuple()})
        self.displays.update_layer()

    def expand_both_always(self):
        cfg.set("island.expand_mode", "always", save=False)
        for view in (self.main, self.side):
            view.island.apply_expand_mode()
            settle(view.island)
            self.assertTrue(view.island.expanded)

    def hover(self, island):
        self.position = (island.body.center() + QtCore.QPointF(island._win_origin)).toPoint()
        island._hover_since = time.monotonic() - 1
        island._poll_hover()
        settle(island)

    def leave(self, island):
        self.position = QtCore.QPoint(10000, 10000)
        island._out_since = time.monotonic() - 1
        island._poll_hover()
        settle(island)

    def test_maximized_screen_collapses_without_changing_other_screen_or_saved_mode(self):
        self.expand_both_always()
        self.cover_main()
        self.assertFalse(self.main.island.expanded)
        self.assertTrue(self.side.island.expanded)
        self.assertTrue(self.main.island.isVisible())
        self.assertFalse(self.main.island._fs_hidden)
        self.assertEqual(cfg.get("island.expand_mode"), "always")

    def test_hover_opens_and_leaving_collapses_even_with_a_transient_pin(self):
        self.expand_both_always()
        self.cover_main()
        island = self.main.island
        settle(island)
        island.apply_expand_mode()
        self.assertFalse(island.expanded)
        self.hover(island)
        self.assertTrue(island.expanded)
        island.locks.add("pin")
        self.leave(island)
        self.assertFalse(island.expanded)

    def test_restoring_the_app_restores_always_mode(self):
        self.expand_both_always()
        self.cover_main()
        self.covered = frozenset()
        self.displays.update_layer()
        self.assertTrue(self.main.island.expanded)
        self.assertTrue(self.main.island.pinned())
        self.assertEqual(cfg.get("island.expand_mode"), "always")

    def test_explicit_never_mode_is_respected_and_replaces_the_previous_preference(self):
        self.expand_both_always()
        self.cover_main()
        island = self.main.island
        island.set_expand_mode("never")
        settle(island)
        self.hover(island)
        self.assertFalse(island.expanded)
        self.covered = frozenset()
        self.displays.update_layer()
        self.assertFalse(island.expanded)
        self.assertEqual(cfg.get("island.expand_mode"), "never")

    def test_popup_interaction_and_dragging_are_not_interrupted(self):
        self.expand_both_always()
        island = self.main.island
        island.locks.add("lookup")
        self.cover_main()
        self.assertTrue(island.expanded)
        self.leave(island)
        self.assertTrue(island.expanded)
        island.locks.clear()
        self.leave(island)
        self.assertFalse(island.expanded)
        island.mode = "drag"
        self.covered = frozenset()
        self.displays.update_layer()
        self.cover_main()
        self.assertEqual(island.mode, "drag")
        island.mode = "anchored"

    def test_oled_hidden_island_can_still_be_woken_and_expanded_with_the_pointer(self):
        island = self.main.island
        self.cover_main()
        island.set_oled_option("auto_hide", True)
        island.oled.last_interaction = time.monotonic() - 700
        self.displays.update_layer()
        self.assertTrue(island._oled_hidden)
        self.position = island._oled_wake_rect().center().toPoint()
        self.displays.update_layer()
        self.assertFalse(island._oled_hidden)
        self.assertTrue(island.isVisible())
        self.hover(island)
        self.assertTrue(island.expanded)


original_open = DisplayIslands.open


def exercise(displays):
    original_open(displays)
    AppHoverChecks.displays = displays
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(AppHoverChecks))
    if not result.wasSuccessful():
        raise AssertionError("Covering-app hover policy checks failed")


sys.argv = ["aisland", "--verify-ui", str(Path(os.environ["AISLAND_USER_HOME"]) / "ui.json")]
with patch.object(DisplayIslands, "open", exercise), patch.object(Island, "register_hotkeys"):
    assert application.main() == 0

"""Clock-driven policy and real dual-display integration without user state."""
from dataclasses import replace
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from aisland.core.oled import OledOptions, OledProtection, options_for


class OledPolicyTests(unittest.TestCase):
    def test_screen_names_are_literal_and_bad_preferences_are_bounded(self):
        screen = r"\\.\DISPLAY1"
        settings = {"enabled": True, "screens": {screen: {"enabled": False, "auto_hide": True}}}
        self.assertFalse(options_for(settings, screen).enabled)
        self.assertTrue(options_for(settings, "other").enabled)
        self.assertTrue(options_for(settings, screen).auto_hide)
        bad = options_for({"enabled": "false", "dim_after_s": float("nan"), "hide_after_s": -100,
                           "shift_range_px": 100000, "dim_amount": float("inf")}, screen)
        self.assertTrue(bad.enabled)
        self.assertEqual(bad.dim_after_s, 90)
        self.assertEqual(bad.hide_after_s, 60)
        self.assertEqual(bad.shift_range_px, 32)
        self.assertEqual(bad.dim_amount, 0.45)
        self.assertEqual(options_for([], screen), OledOptions())

    def test_small_shift_reverses_and_never_catches_up_in_a_burst(self):
        protection = OledProtection(OledOptions(), 0)
        seen = []
        for step in range(1, 50):
            protection.step(step * 180)
            seen.append(protection.offset_px)
        self.assertEqual(seen[:5], [2, 4, 6, 8, 6])
        self.assertIn(-8, seen)
        self.assertTrue(all(-8 <= value <= 8 for value in seen))
        old = protection.offset_px
        protection.step(1_000_000)
        self.assertLessEqual(abs(protection.offset_px - old), 2)

    def test_idle_dim_hide_and_interaction_restore(self):
        protection = OledProtection(replace(OledOptions(), auto_hide=True), 0)
        protection.step(89)
        self.assertFalse(protection.dimmed)
        protection.step(90)
        self.assertTrue(protection.dimmed)
        protection.step(600)
        self.assertTrue(protection.hidden)
        protection.step(601, interacting=True, suspend_shift=True)
        self.assertFalse(protection.hidden)
        self.assertFalse(protection.dimmed)
        self.assertEqual(protection.last_interaction, 601)

    def test_expanded_content_can_dim_but_is_not_hidden_or_shifted(self):
        protection = OledProtection(replace(OledOptions(), auto_hide=True), 0)
        protection.step(700, keep_visible=True, suspend_shift=True)
        self.assertTrue(protection.dimmed)
        self.assertFalse(protection.hidden)
        self.assertEqual(protection.offset_px, 0)
        protection.step(701)
        self.assertEqual(protection.offset_px, 0)

    def test_unrelated_config_refresh_does_not_restart_idle_deadline(self):
        protection = OledProtection(OledOptions(), 0)
        self.assertFalse(protection.configure(OledOptions(), 80))
        protection.step(91)
        self.assertTrue(protection.dimmed)

    def test_switches_are_independent_and_disabling_restores_normal_state(self):
        options = replace(OledOptions(), auto_hide=True)
        protection = OledProtection(options, 0)
        protection.step(180)
        self.assertEqual(protection.offset_px, 2)
        protection.configure(replace(options, pixel_shift=False, idle_dim=False), 181)
        protection.step(900)
        self.assertEqual(protection.offset_px, 0)
        self.assertFalse(protection.dimmed)
        self.assertTrue(protection.hidden)
        protection.configure(replace(options, enabled=False), 901)
        protection.step(2000)
        self.assertFalse(protection.hidden)
        self.assertFalse(protection.dimmed)


class OledUiTests(unittest.TestCase):
    def test_real_dual_display_controls_and_wake_routes(self):
        project = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory(prefix="aisland-oled-", dir=project / "build") as state:
            state = Path(state)
            screens = state / "screens.json"
            screens.write_text(json.dumps({"screens": [
                {"name": "Main", "x": 0, "y": 0, "width": 1920, "height": 1280, "dpr": 1.5},
                {"name": "Side", "x": -2560, "y": 0, "width": 2048, "height": 1280, "dpr": 1.25},
            ]}), encoding="utf-8")
            env = dict(os.environ, AISLAND_USER_HOME=str(state),
                       QT_QPA_PLATFORM="offscreen:configfile=" + screens.relative_to(project).as_posix(),
                       AISLAND_OLED_PREVIEW_DIR=str(project / "build" / "oled-validation"))
            result = subprocess.run([sys.executable, "-B", str(Path(__file__).with_name("_oled_child.py"))],
                                    cwd=project, env=env, capture_output=True, encoding="utf-8",
                                    errors="replace", timeout=45)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

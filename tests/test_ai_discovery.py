"""Discover either WorkBuddy edition without reading account database data."""
from pathlib import Path
import os
import tempfile
import unittest
from unittest.mock import patch

from aisland.services import ai_usage


class WorkBuddyDiscoveryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="aisland-ai-discovery-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.local = self.root / "local"
        self.programs = self.root / "Program Files"
        self.home = self.root / "home"
        for item in (patch.dict(os.environ, {"LOCALAPPDATA": str(self.local),
                                             "ProgramFiles": str(self.programs)}),
                     patch.object(ai_usage.Path, "home", return_value=self.home),
                     patch.object(ai_usage, "find_codex_cli", return_value=None)):
            item.start()
            self.addCleanup(item.stop)

    @staticmethod
    def installed(path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture-only")

    def test_international_program_files_install_needs_no_domestic_profile(self):
        self.installed(self.programs / "WorkBuddyAI/WorkBuddyAI.exe")
        self.assertFalse((self.home / ".workbuddy").exists())
        self.assertEqual(ai_usage.installed_ai(), ("workbuddy",))

    def test_international_per_user_install_is_discovered(self):
        self.installed(self.local / "Programs/WorkBuddyAI/WorkBuddyAI.exe")
        self.assertEqual(ai_usage.installed_ai(), ("workbuddy",))

    def test_domestic_legacy_discovery_checks_metadata_without_opening_database(self):
        self.installed(self.home / ".workbuddy/workbuddy.db")
        with patch.object(Path, "open", side_effect=AssertionError("Do not read account data")):
            self.assertEqual(ai_usage.installed_ai(), ("workbuddy",))

    def test_two_editions_are_one_provider_and_similar_directory_is_not_an_install(self):
        self.installed(self.programs / "OtherWorkBuddyAI/WorkBuddyAI.exe")
        self.assertEqual(ai_usage.installed_ai(), ())
        self.installed(self.programs / "WorkBuddyAI/WorkBuddyAI.exe")
        self.installed(self.local / "Programs/WorkBuddy/WorkBuddy.exe")
        self.assertEqual(ai_usage.installed_ai(), ("workbuddy",))


if __name__ == "__main__":
    unittest.main()

"""Keep network/Qt imports out of the regression runner's maintenance checks."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class NetworkTests(unittest.TestCase):
    def _run(self, group):
        with tempfile.TemporaryDirectory(prefix="aisland-network-") as state:
            result = subprocess.run(
                [sys.executable, "-B", str(Path(__file__).with_name("_network_child.py")), group],
                env=dict(os.environ, AISLAND_USER_HOME=state, QT_QPA_PLATFORM="offscreen"),
                capture_output=True, encoding="utf-8", errors="replace", timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_counter_rates_and_physical_interface_selection(self):
        self._run("NetworkCounterTests")

    def test_lifecycle_and_stale_callback_isolation(self):
        self._run("NetworkLifecycleTests")

    def test_real_background_delivery(self):
        self._run("NetworkBackgroundTests")


if __name__ == "__main__":
    unittest.main()

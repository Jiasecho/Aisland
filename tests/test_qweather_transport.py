"""QWeather HTTP/Qt integration runs separately from the Qt-free test process."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class QWeatherTransportTests(unittest.TestCase):
    def test_transport_and_weather_page(self):
        project = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory(dir=project / "build") as state:
            result = subprocess.run([sys.executable, "-B", str(Path(__file__).with_name("_qweather_child.py"))],
                                    cwd=project, env=dict(os.environ, AISLAND_USER_HOME=state, QT_QPA_PLATFORM="offscreen"),
                                    capture_output=True, encoding="utf-8", errors="replace", timeout=45)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

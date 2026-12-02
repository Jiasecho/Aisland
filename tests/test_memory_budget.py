"""Exercise audio/image memory ownership without touching personal state."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class MemoryBudgetTests(unittest.TestCase):
    def test_audio_spooling_and_clipboard_images(self):
        project = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory(prefix="aisland-memory-tests-") as state:
            result = subprocess.run(
                [sys.executable, "-B", str(Path(__file__).with_name("_memory_child.py"))],
                cwd=project, env=dict(os.environ, AISLAND_USER_HOME=state,
                                      QT_QPA_PLATFORM="offscreen", OPENBLAS_NUM_THREADS="1"),
                capture_output=True, encoding="utf-8", errors="replace", timeout=45)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

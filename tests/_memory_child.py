"""Real NumPy/Qt checks, isolated from the suite's import stubs and user data."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import numpy as np
from PySide6 import QtGui

from aisland.live.segment import ClipHistory, MAX_RECENT_SEGMENTS
from aisland.services import clipboard, netease


class AudioMemoryTests(unittest.TestCase):
    def test_spilled_audio_round_trips_exactly_and_obeys_budget(self):
        samples = np.random.default_rng(7).uniform(-1, 1, 16000).astype(np.float32)
        clips = ClipHistory(memory_limit_bytes=samples.nbytes * 2)
        self.addCleanup(clips.clear)
        for index in range(MAX_RECENT_SEGMENTS):
            clips.add(str(index), samples.copy())
        self.assertLessEqual(clips._memory_bytes, samples.nbytes * 2)
        for index in (0, 39, 79):
            actual = clips.get(str(index))
            self.assertEqual(actual.dtype, samples.dtype)
            np.testing.assert_array_equal(actual, samples)
        self.assertIsNone(clips.get("missing"))

    def test_eviction_replacement_and_clear_close_files(self):
        clips = ClipHistory(memory_limit_bytes=0)
        self.addCleanup(clips.clear)
        for index in range(MAX_RECENT_SEGMENTS):
            clips.add(str(index), np.arange(16, dtype=np.float32))
        oldest = clips._clips["0"].file
        clips.add("last", np.ones(16, dtype=np.float32))
        self.assertTrue(oldest.closed)
        self.assertIsNone(clips.get("0"))
        previous = clips._clips["last"].file
        clips.add("last", np.zeros(16, dtype=np.float32))
        self.assertTrue(previous.closed)
        np.testing.assert_array_equal(clips.get("last"), np.zeros(16, dtype=np.float32))
        files = [clip.file for clip in clips._clips.values()]
        clips.clear()
        self.assertTrue(all(file.closed for file in files))
        self.assertEqual(clips._memory_bytes, 0)

    def test_small_view_does_not_retain_large_recording(self):
        original = np.ones(16000 * 40, dtype=np.float32)
        view = original[100:200]
        clips = ClipHistory()
        self.addCleanup(clips.clear)
        clips.add("view", view)
        saved = clips.get("view")
        self.assertIsNone(saved.base)
        np.testing.assert_array_equal(saved, view)
        self.assertEqual(clips._memory_bytes, saved.nbytes)

    def test_spool_failure_preserves_audio_and_cleans_partial_file(self):
        samples = np.ones(16000, dtype=np.float32)
        clips = ClipHistory(memory_limit_bytes=0)
        self.addCleanup(clips.clear)
        files = []

        def fail(file, *_args, **_kwargs):
            files.append(file)
            raise OSError("fixture disk full")

        with patch("numpy.save", side_effect=fail), \
                self.assertLogs("aisland.live.segment", level="WARNING"):
            clips.add("still-available", samples)
        self.assertTrue(files[0].closed)
        self.assertIs(clips.get("still-available"), samples)
        self.assertEqual(clips._memory_bytes, samples.nbytes)

    def test_concurrent_lookups_and_additions(self):
        clips = ClipHistory(memory_limit_bytes=16000)
        self.addCleanup(clips.clear)

        def cycle(index):
            values = np.full(1000, index, dtype=np.float32)
            clips.add(str(index), values)
            actual = clips.get(str(index))
            if actual is not None:  # Another caller may already have evicted this row.
                np.testing.assert_array_equal(actual, values)

        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(cycle, range(120)))
        self.assertEqual(len(clips._clips), MAX_RECENT_SEGMENTS)
        self.assertLessEqual(clips._memory_bytes, 16000)


class ClipboardMemoryTests(unittest.TestCase):
    def test_image_identity_and_full_resolution_are_preserved(self):
        image = QtGui.QImage(3840, 2160, QtGui.QImage.Format.Format_ARGB32)
        image.fill(QtGui.QColor("#3366aa"))
        legacy = hashlib.sha1()
        legacy.update(b"3840x2160")
        legacy.update(bytes(image.constBits()))
        path, thumb = clipboard._save_image(image)
        self.assertEqual(Path(path).stem, legacy.hexdigest()[:20])
        self.assertEqual(QtGui.QImage(path).size(), image.size())
        self.assertLessEqual(thumb.width(), clipboard.THUMB_W)
        self.assertLessEqual(thumb.height(), clipboard.THUMB_H)
        # A 2x card's image area is about 220x124 for this aspect ratio.
        self.assertGreaterEqual(thumb.width(), 220)
        self.assertGreaterEqual(thumb.height(), 124)


class LogMemoryTests(unittest.TestCase):
    def test_bounded_reads_preserve_utf8_lines_and_partial_suffix(self):
        from io import BytesIO

        lines = ["original 日语の曲目", "fixture-track", "最后一行"]
        plain = ("\n".join(lines) + "\nunfinished").encode("utf-8")
        encoded = plain.translate(bytes(netease._INV))
        log = netease.NeteaseLog("fixture-only")
        seen = []
        log._line = seen.append

        class SmallReader(BytesIO):
            def read(self, size=-1):
                self.assert_valid(size)
                return super().read(size)

            @staticmethod
            def assert_valid(size):
                if not 0 < size <= 7:
                    raise AssertionError("Unbounded log read")

        with patch.object(netease, "READ_BYTES", 7), \
                patch("builtins.open", return_value=SmallReader(encoded)):
            log._read(0, len(encoded))
        self.assertEqual([line for line in seen if line], lines)
        self.assertEqual(log._carry.translate(netease._TABLE), b"unfinished")
        log._consume("-done\n".encode().translate(bytes(netease._INV)))
        self.assertIn("unfinished-done", seen)

    def test_skip_first_partial_line_spans_multiple_blocks(self):
        from io import BytesIO

        encoded = b"discard-this-long-partial-line\nkeep\n".translate(bytes(netease._INV))
        log = netease.NeteaseLog("fixture-only")
        seen = []
        log._line = seen.append
        with patch.object(netease, "READ_BYTES", 4), \
                patch("builtins.open", return_value=BytesIO(encoded)):
            log._read(0, len(encoded), skip_partial=True)
        self.assertEqual([line for line in seen if line], ["keep"])


if __name__ == "__main__":
    unittest.main()

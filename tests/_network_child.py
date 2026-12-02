"""Synthetic counters only; never capture connections or query remote hosts."""
from concurrent.futures import Future
import ctypes
from pathlib import Path
import sys
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6 import QtCore
from aisland.core import bg
from aisland.services import network


def sample(now, counters, wall=None):
    return network.NetworkSample(now, now if wall is None else wall, counters)


class NetworkCounterTests(unittest.TestCase):
    def test_first_sample_idle_and_elapsed_time(self):
        old = sample(10, {"wifi": (100, 200)})
        self.assertEqual(network.network_rates(None, old), {"upload": 0, "download": 0})
        self.assertEqual(network.network_rates(old, sample(12, {"wifi": (300, 800)})),
                         {"upload": 100, "download": 300})
        self.assertEqual(network.network_rates(old, sample(11, {"wifi": (100, 200)})),
                         {"upload": 0, "download": 0})

    def test_new_removed_and_reset_interfaces_do_not_spike(self):
        old = sample(10, {"wifi": (100, 200), "ethernet": (400, 500), "removed": (1000, 2000)})
        current = sample(11, {"wifi": (150, 400), "ethernet": (20, 50), "new": (9999999, 8888888)})
        self.assertEqual(network.network_rates(old, current), {"upload": 50, "download": 200})
        next_ = sample(12, {"wifi": (150, 400), "ethernet": (30, 80), "new": (10000009, 8888908)})
        self.assertEqual(network.network_rates(current, next_), {"upload": 20, "download": 50})

    def test_sleep_nonpositive_and_invalid_intervals_rebaseline(self):
        old = sample(10, {"wifi": (100, 200)})
        for now, wall in [(25, 25), (11, 25), (10, 10), (9, 9), (float("nan"), 11), (float("inf"), 11)]:
            with self.subTest(now=now, wall=wall):
                self.assertEqual(network.network_rates(old, sample(now, {"wifi": (9999999, 8888888)}, wall)),
                                 {"upload": 0, "download": 0})

    def test_multiple_physical_adapters_are_summed(self):
        old = sample(1, {"wifi": (100, 200), "ethernet": (300, 400)})
        self.assertEqual(network.network_rates(old, sample(2, {"wifi": (200, 400), "ethernet": (600, 900)})),
                         {"upload": 400, "download": 700})

    def test_sample_uses_raw_per_interface_counters_and_physical_filter(self):
        value = lambda sent, recv: SimpleNamespace(bytes_sent=sent, bytes_recv=recv)
        with patch.object(network.sys, "platform", "win32"), \
             patch.object(network.psutil, "net_io_counters", return_value={
                 "wifi": value(10, 20), "vpn": value(10, 20), "loopback": value(30, 30)}) as read, \
             patch.object(network, "_windows_physical_names", return_value={"wifi"}):
            current = network.read_network_sample()
        read.assert_called_once_with(pernic=True, nowrap=False)
        self.assertEqual(current.counters, {"wifi": (10, 20)})

    @unittest.skipUnless(sys.platform == "win32", "Windows structure layout")
    def test_windows_table_alignment_flags_and_memory_release(self):
        self.assertEqual(ctypes.sizeof(network._IfRow), 1352)
        self.assertEqual(network._IfTable.rows.offset, 8)
        class Table(ctypes.Structure):
            _fields_ = [("count", ctypes.c_uint32), ("rows", network._IfRow * 6)]
        table = Table()
        table.count = 6
        for i, (name, flags, status, kind) in enumerate([
            ("wifi", 1, 1, 71), ("vpn", 0, 1, 6), ("down", 1, 2, 6),
            ("loopback", 1, 1, 24), ("filter", 3, 1, 6), ("endpoint", 129, 1, 6)]):
            row = table.rows[i]
            row.alias, row.flags, row.oper_status, row.kind = name, flags, status, kind
        def get_table(out):
            ctypes.cast(out, ctypes.POINTER(ctypes.POINTER(network._IfTable)))[0] = \
                ctypes.cast(ctypes.pointer(table), ctypes.POINTER(network._IfTable))
            return 0
        freed = []
        def free_table(pointer):
            freed.append(bool(pointer))
        api = SimpleNamespace(GetIfTable2=get_table, FreeMibTable=free_table)
        with patch.object(network.ctypes, "WinDLL", return_value=api):
            self.assertEqual(network._windows_physical_names(), {"wifi"})
        self.assertEqual(freed, [True])


class NetworkLifecycleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtCore.QCoreApplication.instance() or QtCore.QCoreApplication([])

    def setUp(self):
        self.jobs = []
        def schedule(fn, **callbacks):
            future = Future()
            self.jobs.append((fn, callbacks, future))
            return future
        self.patch = patch.object(network, "run_bg", side_effect=schedule)
        self.patch.start()
        self.service = network.NetworkService()
        self.received = []
        self.service.changed.connect(self.received.append)

    def tearDown(self):
        self.service.stop()
        self.patch.stop()

    def done(self, index, value):
        self.jobs[index][1]["on_done"](value)

    def test_one_shared_timer_and_no_overlapping_sampling(self):
        self.service.start()
        self.service.start()
        self.service._poll()
        self.assertEqual(self.service.timer.interval(), 1000)
        self.assertTrue(self.service.timer.isActive())
        self.assertEqual(len(self.jobs), 1)
        self.assertIs(self.jobs[0][0], network.read_network_sample)
        self.done(0, sample(10, {"wifi": (100, 200)}))
        self.service._poll()
        self.done(1, sample(12, {"wifi": (300, 800)}))
        self.assertEqual(self.service.state, {"upload": 100, "download": 300})
        self.assertEqual(self.received[-1], self.service.state)

    def test_stop_cancels_and_stale_callbacks_cannot_clear_new_job(self):
        self.service.start()
        self.service.stop()
        self.assertFalse(self.service.timer.isActive())
        self.assertTrue(self.jobs[0][2].cancelled())
        self.done(0, sample(10, {"wifi": (999999, 888888)}))
        self.assertEqual(self.received, [])
        self.service.start()
        self.done(0, sample(11, {"wifi": (999999, 888888)}))
        self.jobs[0][1]["on_error"](OSError())
        self.assertTrue(self.service._busy)
        self.assertIs(self.service._future, self.jobs[1][2])
        self.done(1, sample(12, {"wifi": (100, 200)}))
        self.assertEqual(self.service.state, {"upload": 0, "download": 0})

    def test_failure_discards_baseline_and_retry_still_works(self):
        self.service.start()
        self.done(0, sample(10, {"wifi": (100, 200)}))
        self.service._poll()
        self.jobs[1][1]["on_error"](OSError())
        self.assertFalse(self.service._busy)
        self.service._poll()
        self.done(2, sample(12, {"wifi": (999999, 888888)}))
        self.assertEqual(self.service.state, {"upload": 0, "download": 0})
        self.service._poll()
        self.done(3, sample(13, {"wifi": (1000009, 888908)}))
        self.assertEqual(self.service.state, {"upload": 10, "download": 20})

    def test_rejected_submission_releases_busy_marker(self):
        with patch.object(network, "run_bg", return_value=None):
            self.service.start()
        self.assertFalse(self.service._busy)
        self.service._poll()
        self.assertEqual(len(self.jobs), 1)


class NetworkBackgroundTests(unittest.TestCase):
    def test_real_worker_delivery_is_on_qt_thread(self):
        app = QtCore.QCoreApplication.instance() or QtCore.QCoreApplication([])
        bg.init()
        main_thread = threading.get_ident()
        workers, callbacks = [], []
        def read():
            workers.append(threading.get_ident())
            return sample(1, {"wifi": (100, 200)})
        service = network.NetworkService()
        service.changed.connect(lambda state: callbacks.append(threading.get_ident()))
        try:
            with patch.object(network, "read_network_sample", side_effect=read):
                service.start()
                deadline = time.monotonic() + 3
                while not callbacks and time.monotonic() < deadline:
                    app.processEvents()
                    time.sleep(.005)
            self.assertTrue(workers)
            self.assertNotEqual(workers[0], main_thread)
            self.assertEqual(callbacks, [main_thread])
        finally:
            service.stop()
            bg.shutdown_pool()


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0], *sys.argv[1:]])

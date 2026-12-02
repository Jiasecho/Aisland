"""Shared, local-only network throughput sampling in bytes per second."""
from __future__ import annotations

import ctypes
import math
import sys
import time
from dataclasses import dataclass

import psutil
from PySide6 import QtCore

from ..core.bg import run_bg


def _zero():
    return {"upload": 0.0, "download": 0.0}


class _IfRow(ctypes.Structure):
    """MIB_IF_ROW2, using Windows-sized scalars and native structure alignment.

    https://learn.microsoft.com/windows/win32/api/netioapi/ns-netioapi-mib_if_row2
    """
    _fields_ = [
        ("luid", ctypes.c_uint64), ("index", ctypes.c_uint32),
        ("guid", ctypes.c_ubyte * 16),
        ("alias", ctypes.c_wchar * 257), ("description", ctypes.c_wchar * 257),
        ("address_length", ctypes.c_uint32),
        ("address", ctypes.c_ubyte * 32), ("permanent_address", ctypes.c_ubyte * 32),
        *[(name, ctypes.c_uint32) for name in (
            "mtu", "kind", "tunnel", "medium", "physical_medium", "access", "direction")],
        ("flags", ctypes.c_ubyte),
        *[(name, ctypes.c_uint32) for name in ("oper_status", "admin_status", "media_status")],
        ("network_guid", ctypes.c_ubyte * 16), ("connection", ctypes.c_uint32),
        *[(name, ctypes.c_uint64) for name in (
            "tx_link", "rx_link", "in_octets", "in_ucast", "in_nucast", "in_discards",
            "in_errors", "in_unknown", "in_ucast_octets", "in_multicast_octets", "in_broadcast_octets",
            "out_octets", "out_ucast", "out_nucast", "out_discards", "out_errors",
            "out_ucast_octets", "out_multicast_octets", "out_broadcast_octets", "out_queue")],
    ]


class _IfTable(ctypes.Structure):
    _fields_ = [("count", ctypes.c_uint32), ("rows", _IfRow * 1)]


def _windows_physical_names() -> set[str]:
    """Active physical adapters, excluding logical VPN, filter and loopback rows."""
    api = ctypes.WinDLL("iphlpapi")
    get_table = api.GetIfTable2
    get_table.argtypes = [ctypes.POINTER(ctypes.POINTER(_IfTable))]
    get_table.restype = ctypes.c_uint32
    free_table = api.FreeMibTable
    free_table.argtypes = [ctypes.c_void_p]
    free_table.restype = None
    table = ctypes.POINTER(_IfTable)()
    error = get_table(ctypes.byref(table))
    if error:
        raise OSError(error, "Unable to read network adapter table")
    try:
        # The flexible array starts after native alignment padding, not at +4.
        count = table.contents.count
        if count > 65536:
            raise OSError("Invalid network adapter count")
        rows = ctypes.cast(ctypes.addressof(table.contents) + _IfTable.rows.offset,
                           ctypes.POINTER(_IfRow))
        return {rows[i].alias for i in range(count)
                if rows[i].flags & 1 and not rows[i].flags & (2 | 128)
                and rows[i].oper_status == 1 and rows[i].kind != 24}
    finally:
        free_table(table)


@dataclass(frozen=True)
class NetworkSample:
    monotonic: float
    wall: float
    counters: dict[str, tuple[int, int]]


def read_network_sample() -> NetworkSample:
    """Read counters only; no socket probes, DNS requests or connection content."""
    # Raw values expose device resets. psutil's nowrap correction would treat a
    # reset as another wrap and can turn the replacement's entire count into traffic.
    counters = psutil.net_io_counters(pernic=True, nowrap=False)
    if sys.platform == "win32":
        eligible = _windows_physical_names()
    else:
        eligible = {name for name, stats in psutil.net_if_stats().items()
                    if stats.isup and "loopback" not in getattr(stats, "flags", "")
                    and name not in {"lo", "lo0"}}
    selected = {name: (int(value.bytes_sent), int(value.bytes_recv))
                for name, value in counters.items() if name in eligible}
    return NetworkSample(time.monotonic(), time.time(), selected)


def network_rates(previous: NetworkSample | None, current: NetworkSample) -> dict[str, float]:
    """Compare only adapters present in both samples; reset/suspend rebuild baselines."""
    result = _zero()
    if previous is None:
        return result
    elapsed = current.monotonic - previous.monotonic
    wall_elapsed = current.wall - previous.wall
    if not math.isfinite(elapsed) or not 0 < elapsed <= 10.0 or wall_elapsed > 10.0:
        return result
    for name, (sent, received) in current.counters.items():
        old = previous.counters.get(name)
        if old is None or sent < old[0] or received < old[1]:
            continue
        result["upload"] += (sent - old[0]) / elapsed
        result["download"] += (received - old[1]) / elapsed
    return result


class NetworkService(QtCore.QObject):
    changed = QtCore.Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.state = _zero()
        self.timer = QtCore.QTimer(self, interval=1000, timeout=self._poll)
        self._running = False
        self._generation = 0
        self._busy = False
        self._future = None
        self._previous = None

    def start(self):
        if self._running:
            return
        self._generation += 1
        self._running = True
        self._previous = None
        self.timer.start()
        self._poll()

    def stop(self):
        self.timer.stop()
        self._running = False
        self._generation += 1
        self._previous = None
        self._busy = False
        future, self._future = self._future, None
        if future is not None:
            future.cancel()
        self.state = _zero()

    def _poll(self):
        if not self._running or self._busy:
            return
        generation = self._generation
        self._busy = True
        future = run_bg(read_network_sample,
                        on_done=lambda sample: self._done(generation, sample),
                        on_error=lambda error: self._failed(generation))
        self._future = future
        if future is None:
            self._failed(generation)

    def _done(self, generation, sample):
        if not self._running or generation != self._generation:
            return
        self._busy = False
        self._future = None
        self.state = network_rates(self._previous, sample)
        self._previous = sample
        self.changed.emit(dict(self.state))

    def _failed(self, generation):
        if not self._running or generation != self._generation:
            return
        self._busy = False
        self._future = None
        self._previous = None
        self.state = _zero()
        self.changed.emit(dict(self.state))

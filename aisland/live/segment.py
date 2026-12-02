# -*- coding: utf-8 -*-
"""字幕句（Segment）。

单独放在这里，是为了让界面模块（transcript/window）不必为了一个数据类去导入
识别、翻译那些重型依赖——那样会让软件启动慢好几秒。
"""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import logging
import tempfile
from threading import Lock

MAX_RECENT_SEGMENTS = 80
CLIP_MEMORY_BYTES = 8 * 1024 * 1024
_log = logging.getLogger(__name__)


class _DiskClip:
    """An unnamed, delete-on-close file; preserve the original samples exactly."""

    def __init__(self, audio):
        import numpy as np

        self.file = tempfile.TemporaryFile(prefix="aisland-clip-")
        try:
            np.save(self.file, audio, allow_pickle=False)
            self.file.flush()
        except BaseException:
            self.file.close()
            raise

    def read(self):
        import numpy as np

        self.file.seek(0)
        return np.load(self.file, allow_pickle=False)

    def close(self):
        self.file.close()


class ClipHistory:
    """Keep 80 rows' audio, spilling older samples above a shared RAM budget.

    Only actual audio arrays load NumPy. A lookup reads just the requested clip;
    stopping recognition retains both recent audio and the on-disk clips.
    """

    def __init__(self, memory_limit_bytes: int = CLIP_MEMORY_BYTES):
        self._clips = OrderedDict()
        self._lock = Lock()
        self._memory_limit = max(0, memory_limit_bytes)
        self._memory_bytes = 0
        self._spill_warned = False

    @staticmethod
    def _size(audio):
        size = getattr(audio, "nbytes", 0)
        return size if isinstance(size, int) else 0

    def _remove(self, sid):
        audio = self._clips.pop(sid)
        self._memory_bytes -= self._size(audio)
        if isinstance(audio, _DiskClip):
            audio.close()

    def add(self, sid: str, audio):
        # A small view must not keep an entire recording buffer alive.
        if self._size(audio) and getattr(audio, "base", None) is not None:
            audio = audio.copy()
        with self._lock:
            if sid in self._clips:
                self._remove(sid)
            self._clips[sid] = audio
            self._memory_bytes += self._size(audio)
            if len(self._clips) > MAX_RECENT_SEGMENTS:
                self._remove(next(iter(self._clips)))
            for key, clip in self._clips.items():
                if self._memory_bytes <= self._memory_limit:
                    break
                size = self._size(clip)
                if not size:
                    continue
                try:
                    stored = _DiskClip(clip)
                except (OSError, ValueError):
                    # A full/unavailable temp drive must not discard example audio.
                    if not self._spill_warned:
                        _log.warning("Example audio could not be spooled; retaining samples in memory")
                        self._spill_warned = True
                    break
                self._clips[key] = stored
                self._memory_bytes -= size

    def get(self, sid: str):
        with self._lock:
            audio = self._clips.get(sid)
            return audio.read() if isinstance(audio, _DiskClip) else audio

    def clear(self):
        with self._lock:
            while self._clips:
                self._remove(next(iter(self._clips)))
            self._spill_warned = False


@dataclass
class Segment:
    sid: str
    jp: str
    zh: str = ""
    t0: float = 0.0          # 相对会话开始的秒数
    t1: float = 0.0
    rtf: float = 0.0
    asr_seconds: float = 0.0
    provider: str = ""
    lang: str = ""           # 识别出的语种：ja / en / ko / zh / yue（自动模式用）
    live_jp: str = ""        # 流式引擎当时的草稿（用于对比）
    live_zh: str = ""        # 收句前已经显示的草稿译文（草稿与整句文本相同时直接当最终译文）
    done: bool = False

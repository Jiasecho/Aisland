"""Render real compact islands against synthetic backdrops for visual review.

Run this helper in isolated state with QT_QPA_PLATFORM=offscreen and set
QT_SCALE_FACTOR to 1.25 or 1.5. No desktop capture or network requests occur.
"""
from pathlib import Path
import os
import sys
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from PySide6 import QtCore, QtGui, QtWidgets
from aisland.core.config import cfg
from aisland.ui import compact
from aisland.ui.glass import Backdrop
from aisland.ui.island import Island
from aisland.ui.pages.base import Page
from aisland.ui.theme import G, theme


class BlankPage(Page):
    key, glyph, title = "home", G.HOME, "Home"


def main():
    mode = sys.argv[1]
    output = Path(sys.argv[2])
    output.mkdir(parents=True, exist_ok=True)
    app = QtWidgets.QApplication([])
    for filename in ("SegUIVar.ttf", "segoeui.ttf", "seguisb.ttf", "seguisym.ttf", "segmdl2.ttf", "SegoeIcons.ttf"):
        font_path = Path(os.environ.get("SystemRoot", "C:/Windows")) / "Fonts" / filename
        if font_path.is_file():
            QtGui.QFontDatabase.addApplicationFont(str(font_path))
    cfg.set("island.expand_mode", "never", save=False)
    cfg.set("island.passthrough", False, save=False)
    cfg.set("island.edge", "top", save=False)
    cfg.set("hotkeys", {}, save=False)
    theme.set_mode(mode)
    background = QtGui.QColor("#eef1f7" if mode == "light" else "#20232b")
    states = [
        ("Upload / download", "18°", {"upload": 120.5 * 1024, "download": 8.4 * 1024 ** 2}, ()),
        ("Idle", "18°", {"upload": 0, "download": 0}, ()),
        ("High rates / cold weather / unread", "-18°",
         {"upload": 999 * 1024 ** 3, "download": 99.9 * 1024 ** 4},
         ("#3177e8", "#f1bf27", "#12b7f5")),
        ("Waiting for first sample", "18°", None, ()),
    ]
    samples = []
    with patch.object(Backdrop, "start"), patch.object(Backdrop, "request"), \
         patch.object(compact.time, "strftime", return_value="17:06"):
        for title, temperature, network, badges in states:
            island = Island([BlankPage()], screen=app.primaryScreen(), native_listener=False)
            island.compact.weather = (G.CLOUD, temperature, None)
            island.compact.network = network
            island.compact.badges = badges
            width, height = island.compact.size_hint()
            island.sw.snap(width)
            island.sh.snap(height)
            island.compact_a.snap(1)
            tiny = QtGui.QImage(4, 4, QtGui.QImage.Format.Format_RGB32)
            tiny.fill(background)
            island.backdrop._snapshot = (tiny, app.primaryScreen().geometry(), 0.9 if mode == "light" else 0.1,
                                          (background.red(), background.green(), background.blue()))
            island.show()
            island.timer.stop()
            island.poll.stop()
            island._update_geometry()
            app.processEvents()
            island.timer.stop()
            island.poll.stop()
            frame = island.grab().toImage()
            dpr = frame.devicePixelRatio()
            crop = island.body.adjusted(-24, -2, 24, 18)
            physical = QtCore.QRect(round(crop.x() * dpr), round(crop.y() * dpr),
                                   round(crop.width() * dpr), round(crop.height() * dpr))
            image = frame.copy(physical)
            image.setDevicePixelRatio(1)
            samples.append((title, image))
            island.dispose()
            app.processEvents()
    scale = float(os.environ.get("QT_SCALE_FACTOR", "1"))
    single_target = output / f"network-single-{mode}-{round(scale * 100)}.png"
    single = QtGui.QImage(samples[0][1].size(), QtGui.QImage.Format.Format_RGB32)
    single.fill(background)
    single_painter = QtGui.QPainter(single)
    single_painter.drawImage(0, 0, samples[0][1])
    single_painter.end()
    if not single.save(str(single_target)):
        raise RuntimeError(f"Could not save {single_target}")
    row_h = round(94 * scale)
    canvas = QtGui.QImage(round(330 * scale), row_h * len(samples) + round(30 * scale),
                         QtGui.QImage.Format.Format_ARGB32_Premultiplied)
    canvas.fill(background)
    painter = QtGui.QPainter(canvas)
    font = QtGui.QFont("Segoe UI")
    font.setPixelSize(round(10 * scale))
    painter.setFont(font)
    painter.setPen(QtGui.QColor("#485060" if mode == "light" else "#bfc7d6"))
    for index, (title, image) in enumerate(samples):
        y = row_h * index
        painter.drawText(QtCore.QPointF(18 * scale, y + 19 * scale), title)
        painter.drawImage(QtCore.QPointF((canvas.width() - image.width()) / 2, y + 28 * scale), image)
    painter.drawText(QtCore.QPointF(18 * scale, canvas.height() - 10 * scale),
                     f"{mode.title()} · {round(scale * 100)}% · original 150px body · sample data")
    painter.end()
    target = output / f"network-compact-{mode}-{round(scale * 100)}.png"
    if not canvas.save(str(target)):
        raise RuntimeError(f"Could not save {target}")
    print(target)
    print(single_target)
    return 0


if __name__ == "__main__":
    sys.exit(main())

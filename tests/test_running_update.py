"""Exercise Restart Manager against only a child and DLL created by this test.

The Qt child uses the same background-app lifetime as Aisland 2.0.3: closing its
last window is not enough to quit. No real installation or user profile is used.
"""
from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

PROJECT = Path(__file__).resolve().parents[1]
COMPILER = PROJECT / ".build-tools/InnoSetup/ISCC.exe"
QT_CHILD = '''import ctypes, sys
from pathlib import Path
from PySide6 import QtCore, QtWidgets
root = Path(sys.argv[1])
app = QtWidgets.QApplication([])
app.setQuitOnLastWindowClosed(False)
window = QtWidgets.QWidget()
window.setWindowTitle("Aisland isolated upgrade fixture")
window.resize(10, 10)
window.move(-30000, -30000)
window.show()
library = ctypes.WinDLL(str(root / "installed/_internal/fixture.dll"))
app.aboutToQuit.connect(lambda: (root / "graceful-exit").write_text("saved", encoding="ascii"))
QtCore.QTimer.singleShot(90000, app.quit)
(root / "window").write_text(str(int(window.winId())), encoding="ascii")
(root / "ready").write_text("ready", encoding="ascii")
sys.exit(app.exec())
'''


@unittest.skipUnless(os.name == "nt" and COMPILER.is_file(), "Windows installer compiler required")
class RunningUpdateTests(unittest.TestCase):
    def test_qt_background_app_saves_and_exits_on_installer_session_shutdown(self):
        with tempfile.TemporaryDirectory(prefix="session-update-", dir=PROJECT / "build") as folder:
            root = Path(folder)
            dll = root / "installed/_internal/fixture.dll"
            dll.parent.mkdir(parents=True)
            shutil.copyfile(Path(os.environ["SystemRoot"]) / "System32/version.dll", dll)
            script = root / "child.py"
            script.write_text(QT_CHILD, encoding="utf-8")
            with (root / "child.log").open("wb") as log:
                child = subprocess.Popen([sys.executable, "-S", str(script), str(root)], stdout=log, stderr=log,
                                         creationflags=subprocess.CREATE_NO_WINDOW)
                try:
                    deadline = time.monotonic() + 15
                    while not (root / "ready").exists() and child.poll() is None and time.monotonic() < deadline:
                        time.sleep(0.05)
                    self.assertTrue((root / "ready").exists())
                    hwnd = int((root / "window").read_text(encoding="ascii"))
                    user = ctypes.WinDLL("user32", use_last_error=True)
                    pid = wintypes.DWORD()
                    user.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
                    user.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
                    self.assertEqual(pid.value, child.pid)  # Send only to this exact test child.
                    send = user.SendMessageTimeoutW
                    send.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
                                     wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t))
                    send.restype = wintypes.LPARAM
                    answer = ctypes.c_size_t()
                    self.assertTrue(send(hwnd, 0x11, 0, 1, 2, 3000, ctypes.byref(answer)))
                    self.assertEqual(answer.value, 1)
                    self.assertTrue(send(hwnd, 0x16, 1, 1, 2, 3000, ctypes.byref(answer)))
                    self.assertEqual(child.wait(timeout=10), 0)
                    self.assertEqual((root / "graceful-exit").read_text(encoding="ascii"), "saved")
                finally:
                    if child.poll() is None:
                        child.terminate()
                        child.wait(timeout=10)

    def test_running_qt_app_exits_cleanly_before_its_locked_dll_is_replaced(self):
        manager = ctypes.WinDLL("rstrtmgr")
        manager.RmStartSession.argtypes = (ctypes.POINTER(wintypes.DWORD), wintypes.DWORD, wintypes.LPWSTR)
        manager.RmStartSession.restype = wintypes.DWORD
        session, key = wintypes.DWORD(), ctypes.create_unicode_buffer(33)
        status = manager.RmStartSession(ctypes.byref(session), 0, key)
        if status in (5, 29):
            self.skipTest(f"Windows sandbox denies Restart Manager session creation (error {status})")
        self.assertEqual(status, 0)
        manager.RmEndSession(session)
        spec = importlib.util.spec_from_file_location("running_update_plan", PROJECT / "scripts/prepare_update.py")
        update = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(update)
        with tempfile.TemporaryDirectory(prefix="running-update-", dir=PROJECT / "build") as folder:
            root = Path(folder)
            installed, target, plan, native = (root / name for name in ("installed", "target", "plan", "native"))
            (installed / "_internal").mkdir(parents=True)
            (installed / "Aisland.exe").write_bytes(b"isolated-old-program")
            dll = installed / "_internal/fixture.dll"
            shutil.copyfile(Path(os.environ["SystemRoot"]) / "System32/version.dll", dll)
            shutil.copytree(installed, target)
            (target / "Aisland.exe").write_bytes(b"isolated-new-program")
            with (target / "_internal/fixture.dll").open("ab") as stream:
                stream.write(b"isolated-new-overlay")
            update.prepare_plan(update.snapshot(installed, "2.0.3"), update.snapshot(target, "2.0.4"), target, plan)
            shutil.copyfile(PROJECT / "installer/aisland-install.marker", installed / "aisland-install.marker")
            (installed / "translation-install.id").write_text("fixture-install", encoding="ascii")
            (installed / "config.json").write_text("keep-user-config", encoding="ascii")
            native.mkdir()
            cleanup = base64.b64encode((PROJECT / "installer/clear_translation_key.ps1").read_text(
                encoding="utf-8").encode("utf-16-le")).decode("ascii")
            command = [str(COMPILER), "/Qp", "/DAppVersion=2.0.4", "/DInstallerTestMode=1",
                       "/DIncrementalUpdate=1", "/DUpdateBaseVersion=2.0.3", "/DProjectRoot=" + str(PROJECT),
                       "/DTranslationCleanupCommand=" + cleanup, "/DUpdateFiles=" + str(plan / "files.iss"),
                       "/DUpdateDeletes=" + str(plan / "delete.iss"),
                       "/DUpdateChecks=" + str(plan / "update-checks.txt"),
                       "/O" + str(native), str(PROJECT / "installer/Aisland.iss")]
            compiled = subprocess.run(command, capture_output=True, timeout=60)
            self.assertEqual(compiled.returncode, 0, (compiled.stdout + compiled.stderr).decode("utf-8", "replace"))
            child_source = root / "child.py"
            child_source.write_text(QT_CHILD, encoding="utf-8")
            env = dict(os.environ, AISLAND_USER_HOME=str(root / "profile"), PYTHONIOENCODING="utf-8")
            with (root / "child.log").open("wb") as log:
                child = subprocess.Popen([sys.executable, "-S", str(child_source), str(root)], env=env,
                                         stdout=log, stderr=log, creationflags=subprocess.CREATE_NO_WINDOW)
                try:
                    deadline = time.monotonic() + 15
                    while not (root / "ready").exists() and child.poll() is None and time.monotonic() < deadline:
                        time.sleep(0.05)
                    self.assertTrue((root / "ready").exists(), "Isolated Qt child did not start")
                    installer = native / "Aisland-Update-2.0.3-to-2.0.4-x64-test.exe"
                    result = subprocess.run([str(installer), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
                                             "/NORUN=1", "/DIR=" + str(installed), "/LOG=" + str(root / "install.log")],
                                            env=env, capture_output=True, timeout=60,
                                            creationflags=subprocess.CREATE_NO_WINDOW)
                    self.assertEqual(result.returncode, 0, (root / "install.log").read_text(encoding="utf-8-sig"))
                    self.assertEqual(child.wait(timeout=10), 0)
                    self.assertEqual((root / "graceful-exit").read_text(encoding="ascii"), "saved")
                    self.assertEqual((installed / "_internal/fixture.dll").read_bytes(),
                                     (target / "_internal/fixture.dll").read_bytes())
                    self.assertEqual((installed / "config.json").read_text(encoding="ascii"), "keep-user-config")
                finally:
                    if child.poll() is None:
                        child.terminate()  # This test owns this exact child, never a process-name search.
                        child.wait(timeout=10)

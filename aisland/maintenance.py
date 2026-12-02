"""Best-effort maintenance logging; no application or Qt initialization."""
from __future__ import annotations

import tempfile
import traceback
import sys
from pathlib import Path


def log_import_failure(data_dir: Path, error_text: str | None = None) -> Path | None:
    """Log an import failure without turning a permissions error into a crash.

    The original traceback is captured before attempting filesystem operations.
    A blocked user-data directory must not prevent the installer receiving exit 1.
    """
    detail = traceback.format_exc() if error_text is None else error_text
    candidates = [Path(data_dir) / "import-error.log"]
    try:
        candidates.append(Path(tempfile.gettempdir()) / "aisland-import-error.log")
    except Exception:
        pass
    for path in candidates:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as stream:
                stream.write(detail)
                if not detail.endswith("\n"):
                    stream.write("\n")
            return path
        except Exception:
            continue
    return None


def report_startup_failure(data_dir: Path) -> Path | None:
    """Explain a blocked startup before Qt or the normal log can initialize."""
    destination = log_import_failure(data_dir)
    message = ("本次启动无法访问 Aisland 的用户数据目录。\n\n"
               "如果刚完成安装，请关闭此提示，从 Windows 开始菜单或桌面快捷方式启动 Aisland。\n"
               "如果从开始菜单启动仍然失败，请检查该目录是否允许当前 Windows 用户读写。\n\n"
               "用户数据目录：" + str(Path(data_dir).parent))
    if destination is not None:
        message += "\n诊断日志：" + str(destination)
    try:
        import ctypes
        ctypes.WinDLL("user32").MessageBoxW(None, message, "Aisland 启动未完成", 0x10)
    except Exception:
        try:
            if sys.stderr is not None:
                sys.stderr.write(message + "\n")
        except Exception:
            pass
    return destination

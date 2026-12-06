"""Transport installer bytes without the build folder's NTFS integrity label."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import time
import zipfile


def build_archive(installer: Path, output: Path) -> dict:
    installer, output = Path(installer).resolve(strict=True), Path(output).resolve()
    if not installer.is_file() or installer.suffix.lower() != ".exe" or output.suffix.lower() != ".zip":
        raise ValueError("Expected an installer executable and a ZIP output")
    with installer.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest().upper()
    readme = ("Aisland 安装说明\r\n\r\n"
              "1. 将本压缩包完整解压到桌面、下载目录或其他普通用户文件夹。\r\n"
              "2. 从文件资源管理器打开解压后的文件夹，运行安装程序。\r\n"
              "3. 安装后从 Windows 开始菜单或桌面快捷方式启动 Aisland。\r\n\r\n"
              "2.0.4 起可保持旧版运行并打开安装器，在向导中选择自动关闭应用后安装。\r\n"
              "安装期间程序会短暂退出；升级前正在运行时，完成页默认勾选重新启动。\r\n"
              "若安装器由受限环境启动，安装后请从开始菜单或桌面重新打开程序。\r\n"
              "增量升级包仅适用于文件校验匹配的指定旧版本，其他版本请使用完整安装包。\r\n"
              "已安装相同版本且能正常启动时，无需重复安装。\r\n\r\n"
              f"安装程序：{installer.name}\r\nSHA-256：{checksum}\r\n")
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(".zip.tmp")
    timestamp = time.localtime(installer.stat().st_mtime)[:6]

    def entry(name):
        item = zipfile.ZipInfo(name, timestamp)
        item.create_system = 0  # DOS attributes only; no NTFS security descriptors.
        item.external_attr = 0x20
        return item

    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
            with installer.open("rb") as source, archive.open(entry(installer.name), "w") as target:
                shutil.copyfileobj(source, target, 1024 * 1024)
            archive.writestr(entry("安装说明.txt"), readme.encode("utf-8-sig"))
        with zipfile.ZipFile(temporary) as archive:
            if archive.testzip() is not None:
                raise ValueError("Release archive checksum validation failed")
        os.replace(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)
    with output.open("rb") as stream:
        archive_hash = hashlib.file_digest(stream, "sha256").hexdigest().upper()
    return {"archive": str(output), "bytes": output.stat().st_size,
            "sha256": archive_hash, "installer_sha256": checksum}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--installer", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build_archive(args.installer, args.output)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

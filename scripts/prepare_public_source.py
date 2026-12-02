"""Export an audited current-source snapshot without local data or Git history."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil

ROOT_FILES = {
    ".gitattributes", ".gitignore", "Aisland.spec", "LICENSE", "README.md",
    "CHANGELOG.md", "CONTRIBUTING.md", "aisland.vbs", "build.ps1",
    "config.example.json", "requirements.txt", "requirements-build.txt",
    "run.pyw", "setup.bat",
}
ASSETS = {"assets/aisland.ico", "assets/aisland.png", "assets/aisland.svg"}
FIXTURE = "tests/fixtures/imap_self_signed.pem"
# Static localhost-only test certificate/key; changing it requires explicit review.
FIXTURE_HASH = "eb2a57034ccfc155260a32e08f6004b6a348c1f7ec12366813c3dda677abae3f"
SECRET_FIELDS = {"api_key", "api_secret", "password", "token", "access_token", "refresh_token",
                 "secret", "client_secret", "caiyun_app_key", "caiyun_app_secret", "caiyun_token"}
SECRET_FIELDS.update(("qweather_api_key", "qweather_api_host"))
TOKEN = re.compile(rb"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|"
                   rb"sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})\b")
PRIVATE_KEY = re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----[\r\n]+"
                         rb"[A-Za-z0-9+/=\r\n]{48,}-----END (?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----")
TEXT_TYPES = {".py", ".pyw", ".spec", ".json", ".md", ".txt", ".cs", ".ps1", ".iss",
              ".isl", ".manifest", ".marker", ".svg", ".bat"}


def collect_files(root: Path) -> list[Path]:
    root = root.resolve()
    selected = [root / name for name in ROOT_FILES | ASSETS if (root / name).is_file()]
    for directory in ("aisland", "tests", "scripts", "installer", "docs"):
        base = root / directory
        if not base.is_dir():
            continue
        for path in base.rglob("*"):
            if "__pycache__" in path.parts or not path.is_file():
                continue
            relative = path.relative_to(root).as_posix()
            if (path.suffix in TEXT_TYPES or relative == FIXTURE):
                selected.append(path)
    selected = sorted(set(selected), key=lambda path: path.relative_to(root).as_posix())
    for path in selected:
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise ValueError("Source path escapes the project: " + path.relative_to(root).as_posix())
    return selected


def known_secrets(root: Path) -> set[bytes]:
    values = set()

    def visit(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if str(key).lower() in SECRET_FIELDS and isinstance(item, str) and len(item.strip()) >= 8:
                    values.add(item.strip().encode("utf-8"))
                visit(item)
        elif isinstance(value, list):
            for item in value:
                visit(item)

    for relative in ("config.json", "build/personal-defaults/private_defaults.json",
                     "build/personal-defaults/private_weather_defaults.json"):
        path = root / relative
        if path.is_file():
            # Fail closed on an unreadable/malformed local profile. Never print its contents.
            try:
                visit(json.loads(path.read_text(encoding="utf-8-sig")))
            except (OSError, ValueError, UnicodeError) as error:
                raise ValueError("Cannot audit local credential source: " + relative) from error
    return values


def audit_files(root: Path, files: list[Path], secrets: set[bytes]) -> list[dict]:
    findings = []
    home = str(Path.home())
    personal_paths = {home.encode("utf-8"), home.replace("\\", "/").encode("utf-8")}
    for path in files:
        relative = path.relative_to(root).as_posix()
        data = path.read_bytes()
        searchable = data
        if data.startswith((b"\xff\xfe", b"\xfe\xff")):
            searchable = data.decode("utf-16").encode("utf-8")
        if any(value in searchable for value in secrets):
            findings.append({"path": relative, "reason": "known local credential"})
        if TOKEN.search(searchable):
            findings.append({"path": relative, "reason": "credential token pattern"})
        if PRIVATE_KEY.search(data):
            approved_fixture = relative == FIXTURE and hashlib.sha256(data).hexdigest() == FIXTURE_HASH
            if not approved_fixture:
                findings.append({"path": relative, "reason": "unapproved private key"})
        if path.suffix in TEXT_TYPES:
            if any(value in searchable for value in personal_paths):
                findings.append({"path": relative, "reason": "personal profile path"})
    return findings


def export_source(root: Path, destination: Path | None = None, *, check_only: bool = False) -> dict:
    root = root.resolve()
    files = collect_files(root)
    findings = audit_files(root, files, known_secrets(root))
    if findings:
        return {"ok": False, "findings": findings}
    manifest = [{"path": path.relative_to(root).as_posix(), "bytes": path.stat().st_size,
                 "sha256": hashlib.sha256(path.read_bytes()).hexdigest()} for path in files]
    report = {"ok": True, "files": len(files), "bytes": sum(item["bytes"] for item in manifest),
              "findings": [], "test_key_fixture": FIXTURE if (root / FIXTURE).is_file() else None,
              "manifest": manifest}
    if check_only:
        return report
    destination = (destination or root / "build/github-public/Aisland").resolve()
    if not destination.is_relative_to(root / "build") or destination == root / "build":
        raise ValueError("Export must stay inside this project's build directory")
    if destination.exists():
        raise ValueError("Export destination already exists; use a new output directory")
    destination.mkdir(parents=True)
    for path in files:
        target = destination / path.relative_to(root)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
    # Re-read the exact exported bytes before handing the tree to Git.
    for item in manifest:
        if hashlib.sha256((destination / item["path"]).read_bytes()).hexdigest() != item["sha256"]:
            raise ValueError("Export checksum mismatch: " + item["path"])
    report["output"] = str(destination)
    report_path = destination.parent / (destination.name + "-publication-report.json")
    report_path.write_text(json.dumps(report, ensure_ascii=True, indent=2), encoding="utf-8")
    report["report"] = str(report_path)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    try:
        report = export_source(Path(__file__).resolve().parents[1], args.output, check_only=args.check)
    except (OSError, ValueError):
        # Error chains from profile parsing can contain credential text.
        print(json.dumps({"ok": False, "error": "Public source preparation failed; inspect paths and local JSON profiles"}))
        return 1
    print(json.dumps({key: value for key, value in report.items() if key != "manifest"}, ensure_ascii=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

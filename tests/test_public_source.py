"""Public exports must exclude private state and reject credential-bearing files."""
import importlib.util
import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

PROJECT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("public_source_test", PROJECT / "scripts/prepare_public_source.py")
public = importlib.util.module_from_spec(spec)
spec.loader.exec_module(public)


class PublicSourceTests(unittest.TestCase):
    def setUp(self):
        self.area = tempfile.TemporaryDirectory(dir=PROJECT / "build")
        self.addCleanup(self.area.cleanup)
        self.root = Path(self.area.name)

    def write(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def test_exports_current_source_without_personal_files_history_or_large_assets(self):
        self.write("README.md", "fixture documentation")
        self.write("aisland/app.py", "print('fixture')")
        for path in ("config.json", "data/clipboard.json", "private_defaults.json", "models/voice.onnx",
                     "dist/installer.exe", "build/private_defaults.json", ".git/config", "开发进度.md"):
            self.write(path, "{}")
        result = public.export_source(self.root)
        self.assertTrue(result["ok"])
        output = Path(result["output"])
        actual = {path.relative_to(output).as_posix() for path in output.rglob("*") if path.is_file()}
        self.assertEqual(actual, {"README.md", "aisland/app.py"})
        self.assertEqual((output / "aisland/app.py").read_text(encoding="utf-8"), "print('fixture')")
        self.assertTrue((self.root / "config.json").exists())

    def test_known_secret_in_source_rejects_export_without_printing_the_value(self):
        value = "fixture-local-credential-0123456789"
        self.write("config.json", json.dumps({"weather": {"caiyun_app_secret": value}}))
        self.write("aisland/app.py", "CREDENTIAL = " + repr(value))
        result = public.export_source(self.root)
        self.assertFalse(result["ok"])
        self.assertEqual(result["findings"][0]["path"], "aisland/app.py")
        self.assertNotIn(value, json.dumps(result))
        self.assertFalse((self.root / "build/github-public/Aisland").exists())

    def test_private_key_cannot_use_the_fixture_filename_to_bypass_the_audit(self):
        self.write(public.FIXTURE, "-----BEGIN PRIVATE KEY-----\n" + "A" * 128 + "\n-----END PRIVATE KEY-----")
        result = public.export_source(self.root, check_only=True)
        self.assertFalse(result["ok"])
        self.assertEqual(result["findings"][0]["reason"], "unapproved private key")

    def test_output_cannot_escape_build_or_overwrite_an_existing_snapshot(self):
        self.write("README.md", "fixture")
        with self.assertRaises(ValueError):
            public.export_source(self.root, self.root / "outside")
        public.export_source(self.root)
        with self.assertRaises(ValueError):
            public.export_source(self.root)

    def test_malformed_profile_does_not_silently_skip_known_secret_checks(self):
        self.write("config.json", "{ invalid JSON")
        with self.assertRaises(ValueError):
            public.export_source(self.root, check_only=True)

    def test_personal_profile_paths_are_not_copied_into_public_documentation(self):
        self.write("README.md", str(Path.home() / "Documents"))
        result = public.export_source(self.root, check_only=True)
        self.assertFalse(result["ok"])
        self.assertEqual(result["findings"][0]["reason"], "personal profile path")


@unittest.skipUnless(os.name == "nt" and shutil.which("powershell.exe"), "Windows build parameter checks")
class PublicBuildDefaultsTests(unittest.TestCase):
    def test_private_defaults_require_explicit_opt_in(self):
        header = (PROJECT / "build.ps1").read_text(encoding="utf-8").split("Set-Location -LiteralPath", 1)[0]
        header += "\n@{public=[bool]$WithoutPersonalDefaults;weather=[bool]$IncludeWeatherDefaults} | ConvertTo-Json -Compress\n"
        def invoke(arguments):
            # Exercise only parameter logic, with no profile/config reads or script-file execution.
            source = "& {\n" + header + "\n} -Compiler fixture.exe " + " ".join(arguments)
            encoded = base64.b64encode(source.encode("utf-16-le")).decode("ascii")
            return subprocess.run([shutil.which("powershell.exe"), "-NoProfile", "-NonInteractive",
                                   "-EncodedCommand", encoded], capture_output=True, timeout=20)
        cases = [((), True, False), (("-WithoutPersonalDefaults",), True, False),
                 (("-IncludePersonalDefaults",), False, False), (("-IncludeWeatherDefaults",), False, True)]
        for arguments, expected_public, expected_weather in cases:
            with self.subTest(arguments=arguments):
                process = invoke(arguments)
                self.assertEqual(process.returncode, 0, process.stderr.decode("utf-8", errors="replace"))
                result = json.loads(process.stdout)
                self.assertEqual(result, {"public": expected_public, "weather": expected_weather})
        self.assertNotEqual(invoke(("-WithoutPersonalDefaults", "-IncludeWeatherDefaults")).returncode, 0)

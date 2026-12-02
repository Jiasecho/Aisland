"""Release transport and effective-label checks; no installer execution or ACL edits."""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

PROJECT = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location("release_test_" + name, PROJECT / "scripts" / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ReleaseDeliveryTests(unittest.TestCase):
    def test_inherited_low_label_rejects_direct_delivery_even_when_an_acl_command_succeeded(self):
        tool = load("check_release_integrity")
        low = {"file": "fixture.exe", "integrity_rid": 4096, "inherited": True,
               "direct_launch_supported": False}
        for delivery, expected in (("direct", 1), ("archive", 0)):
            output = io.StringIO()
            with patch.object(tool, "inspect_label", return_value=low.copy()), \
                    patch.object(sys, "argv", ["check", "--file", "fixture.exe", "--delivery", delivery]), \
                    contextlib.redirect_stdout(output):
                self.assertEqual(tool.main(), expected)
            self.assertFalse(json.loads(output.getvalue())["direct_launch_supported"])

    @unittest.skipUnless(os.name == "nt", "Windows label reader")
    def test_label_reader_matches_the_current_workspace_fixture(self):
        tool = load("check_release_integrity")
        with tempfile.TemporaryDirectory(dir=PROJECT / "build") as folder:
            path = Path(folder) / "fixture.exe"
            path.write_bytes(b"MZ-fixture-never-execute")
            before = path.read_bytes()
            result = tool.inspect_label(path)
            self.assertIn(result["integrity_rid"], (0, 4096, 8192, 12288, 16384))
            self.assertEqual(result["direct_launch_supported"], result["integrity_rid"] >= 8192)
            self.assertEqual(path.read_bytes(), before)

    def test_archive_preserves_bytes_and_does_not_include_ntfs_security_metadata(self):
        tool = load("prepare_release_archive")
        with tempfile.TemporaryDirectory(dir=PROJECT / "build") as folder:
            folder = Path(folder)
            source, output = folder / "Aisland-Setup-fixture.exe", folder / "release.zip"
            content = b"MZ-not-a-program\0" * 2048
            source.write_bytes(content)
            result = tool.build_archive(source, output)
            expected = hashlib.sha256(content).hexdigest().upper()
            self.assertEqual(result["installer_sha256"], expected)
            with zipfile.ZipFile(output) as archive:
                self.assertEqual(archive.read(source.name), content)
                self.assertIsNone(archive.testzip())
                instructions = archive.read("安装说明.txt").decode("utf-8-sig")
                self.assertIn("开始菜单", instructions)
                self.assertIn(expected, instructions)
                for item in archive.infolist():
                    self.assertEqual(item.create_system, 0)
                    self.assertEqual(item.extra, b"")
            self.assertEqual(source.read_bytes(), content)

    def test_archive_rejects_a_non_executable_source(self):
        tool = load("prepare_release_archive")
        with tempfile.TemporaryDirectory(dir=PROJECT / "build") as folder:
            path = Path(folder) / "fixture.txt"
            path.write_text("fixture", encoding="utf-8")
            with self.assertRaises(ValueError):
                tool.build_archive(path, path.with_suffix(".zip"))

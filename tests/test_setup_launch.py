"""Exercise installer argument policy without running an installer or launching the app."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

PROJECT = Path(__file__).resolve().parents[1]
COMPILER = Path(os.environ.get("SystemRoot", "C:/Windows")) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"


@unittest.skipUnless(os.name == "nt" and COMPILER.is_file(), "Windows .NET Framework compiler")
class SetupLaunchTests(unittest.TestCase):
    def test_low_original_context_cannot_override_the_no_autorun_policy(self):
        with tempfile.TemporaryDirectory(dir=PROJECT / "build") as folder:
            folder = Path(folder)
            source = (PROJECT / "installer/SetupBootstrap.cs").read_text(encoding="utf-8")
            source = source.replace("__VERSION__", "0.0.0").replace("__PAYLOAD_SHA256__", "0" * 64)
            source = source.replace("__PAYLOAD_LENGTH__", "0")
            source += r'''
internal static class PolicyTest
{
    private static System.Collections.Generic.List<string> Arguments(bool restricted, string flag)
    {
        var method = typeof(SetupBootstrap).GetMethod("ForwardArguments",
            System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Static);
        return (System.Collections.Generic.List<string>)method.Invoke(null,
            new object[] { new string[] { flag, "/USERDATA=fixture" }, restricted });
    }
    public static int Main()
    {
        var restricted = Arguments(true, "/RESTRICTEDSTART=0");
        var normal = Arguments(false, "/RESTRICTEDSTART=1");
        if (!restricted.Contains("/RESTRICTEDSTART=1") || restricted.Contains("/RESTRICTEDSTART=0") ||
            !restricted.Contains("/USERDATA=fixture") || !normal.Contains("/RESTRICTEDSTART=0") ||
            normal.Contains("/RESTRICTEDSTART=1")) return 2;
        var inspect = typeof(SetupBootstrap).GetMethod("IsRestrictedStart",
            System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Static);
        Console.WriteLine("restricted-ok");
        Console.WriteLine("normal-ok");
        Console.WriteLine("inspection=" + ((bool)inspect.Invoke(null, null)).ToString());
        return 0;
    }
}
'''
            path, output = folder / "Policy.cs", folder / "Policy.exe"
            path.write_text(source, encoding="utf-8-sig")
            result = subprocess.run([str(COMPILER), "/nologo", "/target:exe", "/main:PolicyTest", "/platform:x64",
                "/reference:System.Windows.Forms.dll", "/reference:System.Drawing.dll",
                "/out:" + str(output), str(path)], capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout.decode("utf-8", errors="replace"))
            # The harness is in the same assembly. It never executes installer Main,
            # opens UI, loads a remote dependency or changes any Windows policy.
            result = subprocess.run([str(output)], capture_output=True, timeout=30,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", errors="replace"))
            lines = result.stdout.decode("ascii").splitlines()
            self.assertEqual(lines[:2], ["restricted-ok", "normal-ok"])
            self.assertIn(lines[2], ("inspection=True", "inspection=False"))

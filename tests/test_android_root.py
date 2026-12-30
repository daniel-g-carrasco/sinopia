"""Check the AYH3 laptop launcher with synthetic firmware paths and a fake bwrap."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "modem" / "android-root.sh"


class AndroidRootTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="sinopia-android-test-")
        self.addCleanup(directory.cleanup)
        work = Path(directory.name)
        self.calls = work / "calls.jsonl"
        self.trees = []
        for name, marker in (
            ("stock system", "bin/servicemanager"),
            ("vendor", "bin/cbd"),
            ("runtime", "bin/linker64"),
            ("i18n", "lib64/libandroidicu.so"),
        ):
            tree = work / name
            self.trees.append(tree)
            (tree / marker).parent.mkdir(parents=True)
            (tree / marker).touch()

        tools = work / "tools"
        tools.mkdir()
        for tool, output in (("id", "1000"), ("uname", "x86_64")):
            path = tools / tool
            path.write_text(f"#!/bin/sh\nprintf '%s\\n' {output}\n", encoding="ascii")
            path.chmod(0o755)
        fake = tools / "bwrap"
        fake.write_text(
            "#!/bin/sh\n"
            f'exec "{sys.executable}" -I "{work / "record.py"}" "$@"\n',
            encoding="utf-8",
        )
        fake.chmod(0o755)
        (work / "record.py").write_text(
            """import json, os, sys
from pathlib import Path

args = sys.argv[1:]
dest = args.index('/linkerconfig/ld.config.txt')
config = Path(args[dest - 1]).read_text()
with open(os.environ['ANDROID_TEST_CALLS'], 'a') as calls:
    calls.write(json.dumps([args, config]) + '\\n')
if args[-1] == os.environ.get('ANDROID_TEST_MISSING'):
    sys.exit('library "libmissing.so" not found')
print('libc.so => /system/lib64/libc.so')
""",
            encoding="ascii",
        )
        self.env = dict(os.environ, PATH=f"{tools}:{os.defpath}", ANDROID_TEST_CALLS=str(self.calls))

    def run_script(self, mode, *trees):
        return subprocess.run(
            ["sh", SCRIPT, mode, *trees], env=self.env, capture_output=True, text=True, timeout=15
        )

    def recorded(self):
        return [json.loads(line) for line in self.calls.read_text().splitlines()]

    def test_library_checks_share_the_same_device_free_root(self):
        result = self.run_script("link", *self.trees)
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.recorded()
        self.assertEqual([args[-1] for args, _ in calls], [
            "/vendor/bin/cbd",
            "/vendor/bin/hw/rild",
            "/vendor/bin/secril_config_svc",
            "/vendor/lib64/libsec-ril.so",
            "/system/bin/servicemanager",
            "/system/bin/service",
        ])
        for args, config in calls:
            with self.subTest(target=args[-1]):
                self.assertEqual(args[-4:-1], ["--", "/system/bin/linker64", "--list"])
                self.assertIn("--unshare-all", args)
                self.assertIn("--disable-userns", args)
                self.assertNotIn("--dev-bind", args)
                self.assertNotIn("--bind", args)
                self.assertEqual(args[args.index("/system") - 1], str(self.trees[0]))
                self.assertIn("namespace.default.search.paths = /vendor/lib64:/system/lib64:", config)
                self.assertIn("/apex/com.android.i18n/lib64", config)

    def test_missing_tree_or_unknown_mode_is_refused_before_bwrap(self):
        for mode, trees in (("link", self.trees[:3]), ("run", self.trees),
                            ("link", [*self.trees[:3], self.trees[3] / "absent"])):
            with self.subTest(mode=mode, trees=trees):
                result = self.run_script(mode, *trees)
                self.assertEqual(result.returncode, 1)
                self.assertIn("android-root:", result.stderr)
                self.assertFalse(self.calls.exists())

    def test_linker_error_stops_the_check(self):
        self.env["ANDROID_TEST_MISSING"] = "/vendor/bin/hw/rild"
        result = self.run_script("link", *self.trees)
        self.assertEqual(result.returncode, 1)
        self.assertIn('library "libmissing.so" not found', result.stderr)
        self.assertEqual(len(self.recorded()), 2)


if __name__ == "__main__":
    unittest.main()

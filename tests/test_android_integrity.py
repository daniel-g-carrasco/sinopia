"""Exercise the actual FIVE parser on synthetic proc entries without a device."""

from pathlib import Path
import subprocess
import tempfile
import unittest

MODEM = Path(__file__).resolve().parents[1] / "modem"

# The shipped executable has no fixture mode or argument for a different PID.
FIXTURE = r"""
#define REQUIRED_LIBS "/fixture.so"
#define main observer_main
#include "android-integrity.c"
#undef main
int main(void)
{
    char category[64];
    if (!sample(AT_FDCWD, category, sizeof(category)))
        return 1;
    puts(category);
    return 0;
}
"""


class IntegrityReader(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        cls.reader = cls.root / "sample"
        subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-I", MODEM, "-x", "c",
                        "-", "-o", cls.reader], input=FIXTURE, text=True, check=True)

    def category(self, value, cause="", path="", label="-1\n"):
        for name, data in zip(("value", "reset_cause", "reset_file", "label"),
                              (value, cause, path, label)):
            (self.root / name).write_text(data)
        result = subprocess.run([self.reader], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.returncode, 0 if result.stdout else 1)
        return result.stdout.strip()

    def test_no_certificate_on_executable_or_dependency(self):
        for path, suffix in (("/vendor/bin/vaultkeeperd", "executable"), ("/private.so", "other")):
            self.assertEqual(self.category("0\n", "no-cert\n", path + "\n"),
                             "none-no-cert-" + suffix + " label-absent")

    def test_reset_file_and_tracing_are_distinct(self):
        for cause in ("tampered", "bad-fs"):
            for name, origin in (("/vendor/bin/vaultkeeperd", "executable"),
                                 ("/test/tracer", "other"), ("/test/" + "x" * 150, "other")):
                self.assertEqual(self.category("0\n", cause + "\n", name + "\n"),
                                 f"none-{cause}-{origin} label-absent")
            self.assertEqual(self.category("0\n", cause + "\n"), "")
        for cause in ("ptrace", "vmrw", "exec", "mismatch-label", "unknown"):
            self.assertEqual(self.category("0\n", cause + "\n"), f"none-{cause} label-absent")
        self.assertEqual(self.category("0\n", "unrecognised\n"), "none-other-reset label-absent")

    def test_level_and_label_are_independent(self):
        self.assertEqual(self.category("aaaaaaaa\n"), "verity label-absent")
        self.assertEqual(self.category("55555555\n", label="8\nfeedface"), "mixed label-present")
        self.assertEqual(self.category("0\n"), "none label-absent")

    def test_no_guess_during_processing_or_on_inconsistent_evidence(self):
        for text in ("", "ffffffff\n", "unrecognised\n", "0", "0\nextra"):
            self.assertEqual(self.category(text), "")
        self.assertEqual(self.category("aaaaaaaa\n", "no-cert\n"), "")
        self.assertEqual(self.category("0\n", "no-cert\n"), "")
        self.assertEqual(self.category("0\n", label=""), "")

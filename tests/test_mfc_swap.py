"""Exercise MFC module swaps with fake kmod commands and a private device tree."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest


SWAP = Path(__file__).resolve().parents[1] / "video" / "mfc-swap.sh"


class ModuleSwap(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        root = str(self.root)
        self.sys = self.root / "sys/module/exynos_mfc"
        self.sys.mkdir(parents=True)
        self.tree = self.root / "sys/firmware/devicetree/base"
        self.tree.mkdir(parents=True)
        (self.sys / "refcnt").write_text("0\n")
        (self.root / "dev").mkdir()
        for number, name in [(6, "s5p-mfc-dec"), (7, "s5p-mfc-enc")]:
            node = self.root / f"sys/class/video4linux/video{number}"
            node.mkdir(parents=True)
            (node / "name").write_text(name + "\n")
            (self.root / "dev" / f"video{number}").touch()
        (self.root / "boot.ko").write_text("boot")
        (self.root / "candidate.ko").write_text("candidate")
        self.script = self.root / "mfc-swap.sh"
        self.script.write_text(SWAP.read_text().replace("/sys/", root + "/sys/")
                               .replace("/dev/", root + "/dev/")
                               .replace("/run/mfc-swap", root + "/state")
                               .replace("[ -c ", "[ -f "))
        fake = self.root / "fake"
        fake.write_text("""#!/bin/sh
set -eu
sys=$TEST_ROOT/sys/module/exynos_mfc
case ${0##*/} in
    id) echo 0 ;;
    uname) echo test-release ;;
    modinfo) case "$2" in name) echo exynos_mfc ;; *) echo 'test-release arm64' ;; esac ;;
    rmmod) echo remove >> "$TEST_ROOT/calls"; rm -r "$sys" ;;
    insmod)
        echo "insert $(cat "$1")" >> "$TEST_ROOT/calls"
        if [ "${FAIL:-}" = insert ] && [ "$(cat "$1")" = candidate ]; then exit 1; fi
        mkdir "$sys"
        echo 0 > "$sys/refcnt" ;;
    dmesg)
        cat "$TEST_ROOT/dev/kmsg"
        if [ "${FAIL:-}" = warning ]; then echo '<4>[123] decoder warning'; fi ;;
esac
""")
        fake.chmod(0o755)
        for command in ("id", "uname", "modinfo", "rmmod", "insmod", "dmesg"):
            (self.root / command).symlink_to(fake)

    def invoke(self, *args, failure=""):
        return subprocess.run(
            ["sh", self.script, *args], cwd=self.root, text=True, capture_output=True, timeout=5,
            env=dict(os.environ, PATH=f"{self.root}:{os.environ['PATH']}", TEST_ROOT=str(self.root),
                     MFC_ORIGINAL=str(self.root / "boot.ko"), FAIL=failure),
        )

    def test_busy_refused_then_load_and_restore(self):
        self.assertIn("video6 s5p-mfc-dec", self.invoke("status").stdout)
        (self.sys / "refcnt").write_text("1\n")
        self.assertIn("busy", self.invoke("load", "candidate.ko").stderr)
        self.assertFalse((self.root / "calls").exists())
        (self.sys / "refcnt").write_text("0\n")
        loaded = self.invoke("load", "candidate.ko")
        self.assertEqual(loaded.returncode, 0, loaded.stderr)
        self.assertIn("Saved original", self.invoke("status").stdout)
        self.assertIn("Restore the saved module first", self.invoke("load", "candidate.ko").stderr)
        restored = self.invoke("restore")
        self.assertEqual(restored.returncode, 0, restored.stderr)
        self.assertEqual((self.root / "calls").read_text().splitlines(),
                         ["remove", "insert candidate", "remove", "insert boot"])
        self.assertFalse((self.root / "state/original.ko").exists())

    def test_candidate_errors_roll_back(self):
        for failure, detail in [("insert", "Could not insert"), ("warning", "new warnings")]:
            with self.subTest(failure=failure):
                result = self.invoke("load", "candidate.ko", failure=failure)
                self.assertEqual(result.returncode, 1)
                self.assertIn(detail, result.stderr)
                self.assertIn("Original module restored", result.stderr)
                self.assertTrue(self.sys.is_dir())
                self.assertFalse((self.root / "state/original.ko").exists())

    def test_ayh3_drm_register_reservation_blocks_reload(self):
        (self.tree / "drm_regs").write_bytes(b"\0\0\0\1")
        status = self.invoke("status")
        self.assertIn("Live reload blocked", status.stdout)
        result = self.invoke("load", "candidate.ko")
        self.assertEqual(result.returncode, 1)
        self.assertIn("DRM register reservation", result.stderr)
        self.assertFalse((self.root / "calls").exists())

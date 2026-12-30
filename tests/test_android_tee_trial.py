"""Run the on-tablet wrapper with synthetic stages, real hashes and flock."""

import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

MODEM = Path(__file__).resolve().parents[1] / "modem"

# Keep the real library and tablet_setup, but replace all stage bodies.
STAGES = r"""
tablet_setup
echo "$1" >> calls
echo unfiltered >&2
case "$1" in
    prepare) mkdir "$work" ;;
    init) [ "${SIGNAL:-}" != yes ] || kill -TERM "$PPID" ;;
    tee*)
        mkdir "$work/tee"
        echo unfiltered > "$work/tee/strace"
        mkfifo "$work/tee/kmsg"
        mkdir "$work/tee/media"
        ;;
    diagnostics)
        destination=$(mktemp -d /run/sinopia-radio-diag.XXXXXXXX)
        echo filtered > "$destination/tee.txt"
        echo unfiltered > "$destination/other"
        echo "Filtered diagnostics in $destination"
        ;;
    stop|clean) ;;
    *) exit 99 ;;
esac
[ "${FAIL:-}" != "$1" ] || exit 7
"""


class Trial(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.run_dir = self.root / "run"
        self.run_dir.mkdir()
        self.out = self.root / "result"
        self.kit = self.root / "kit"
        self.runner = self.kit / "modem/android-tee-trial.sh"
        self.runner.parent.mkdir(parents=True)
        (self.kit / "sonda").mkdir()
        self.tools = self.root / "bin"
        self.tools.mkdir()
        for name, body in {
            "uname": "echo aarch64",
            "id": "echo 0",
            "readlink": 'if [ "$1" = /proc/1/ns/mnt ]; then echo "${PID1-$1}"; else echo "$1"; fi',
            "findmnt": 'case "$*" in *PROPAGATION) echo "${PROP:-private}";; *FSTYPE) echo tmpfs;; *) exit 1;; esac',
            "strace": "exit 99",
            "bwrap": "exit 99",
            "dmsetup": "exit 99",
            "dumpe2fs": "exit 99",
            "blockdev": "exit 99",
        }.items():
            tool = self.tools / name
            tool.write_text("#!/bin/sh\n" + body + "\n")
            tool.chmod(0o700)
        (self.root / "swaps").write_text("header\n")
        vendor = self.root / "vendor/bin"
        vendor.mkdir(parents=True)
        for daemon in ("tzdaemon", "tzts_daemon", "vaultkeeperd"):
            (vendor / daemon).touch()
        for name in ("android-selinux.so", "modem/android-radio-bionic", "modem/android-radio-exec",
                     "modem/android-tee-exec", "modem/android-tee-init.so", "sonda/super.sh",
                     "modem/android-tee-guest.sh", "modem/android-radio-guest.sh", "modem/android-radio-report.py"):
            (self.kit / name).touch()
        for name in ("android-tee-trial.sh", "android-root.sh", "android-radio-host.sh", "android-tee-host.sh"):
            text = (MODEM / name).read_text()
            if name == "android-root.sh":
                text = text[:text.index("    --library)")] + "    --library) return 0 ;;\nesac\n" + STAGES
                text = text.replace("vendor=/vendor", f"vendor={vendor.parent}")
            if name == "android-radio-host.sh":
                text += r"""
efs_readonly() { [ "${RO:-1}" = 1 ] || fail 'EFS'; }
cp_status() { echo "${CP:-OFFLINE}"; }
report_stage_logs() {
    echo "$*" >> scans
    [ "${BUSY:-0}" = 0 ] || return 1
    [ "${LATE:-0}" = 0 ] || [ ! -e calls ]
}
"""
            if name == "android-tee-host.sh":
                for source in ("cmdline", "bootconfig"):
                    text = text.replace("/proc/" + source, str(self.root / source))
                text = re.sub("[a-f0-9]{64}", hashlib.sha256(b"").hexdigest(), text)
            (self.kit / "modem" / name).write_text(
                text.replace("/run/sinopia-", f"{self.run_dir}/sinopia-")
                .replace("/proc/swaps", str(self.root / "swaps")))
        self.files = [p for p in self.kit.rglob("*") if p.is_file()]
        self.sums = self.kit / "SHA256SUMS"
        self.sums.write_text("".join(
            f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(self.kit)}\n" for p in self.files))

    def trial(self, level="tee", **settings):
        env = dict(PATH=f"{self.tools}:{os.environ['PATH']}", **settings)
        result = subprocess.run(["sh", self.runner, level, self.out], cwd=self.root, env=env,
                                text=True, capture_output=True, timeout=10)
        self.assertNotIn("unfiltered", result.stdout + result.stderr)
        self.assertTrue(result.stdout.splitlines()[-1].startswith("END "), result)
        fields = dict(item.split("=") for item in result.stdout.splitlines()[-1].split()[1:])
        self.assertEqual(int(fields["rc"]), result.returncode, result)
        return fields

    def calls(self):
        path = self.root / "calls"
        return path.read_text().splitlines() if path.exists() else []

    def audit(self, cmdline, config="", approval="boot-audit", extra=()):
        (self.root / "cmdline").write_text(cmdline + "\n")
        if config:
            (self.root / "bootconfig").write_text(config)
        result = subprocess.run(
            ["sh", self.kit / "modem/android-root.sh", "boot-audit", *extra],
            cwd=self.root, text=True, capture_output=True, timeout=8,
            env=dict(PATH=f"{self.tools}:{os.environ['PATH']}", SINOPIA_TEE_APPROVED=approval))
        self.assertNotIn("PRIVATE", result.stdout + result.stderr)
        self.assertEqual(self.calls(), [])
        self.assertFalse((self.root / "scans").exists())
        self.assertFalse(list(self.run_dir.iterdir()))
        return result

    boot = ("androidboot.verifiedbootstate=orange androidboot.vbmeta.device_state=unlocked "
            "androidboot.flash.locked=0 androidboot.warranty_bit=1 androidboot.em.status=0x1ABC")

    def test_boot_inventory_filters_both_sources(self):
        for size in (12, 16):
            fixture = "PRIVATE".ljust(size, "X")
            out = self.audit('note="androidboot.em.did=PRIVATE other" ' + self.boot,
                             f'androidboot.em.did = "{fixture}"\n')
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertIn("em.did bootconfig length-ok", out.stdout)
            self.assertIn("em.status cmdline prefix-match", out.stdout)
            self.assertNotIn("0x1ABC", out.stdout + out.stderr)
            self.assertEqual(out.stdout.count("boot-audit complete"), 1)

    def test_only_the_two_em_inputs_are_required(self):
        did = 'androidboot.em.did = "PRIVATEABCDE"'
        status = 'androidboot.em.status = "0x0"'
        out = self.audit("", did + "\n" + status)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("em.status bootconfig zero", out.stdout)
        for key in ("flash.locked", "verifiedbootstate", "vbmeta.device_state", "warranty_bit"):
            self.assertIn(f"{key} - missing", out.stdout)
        for config in (did, status, did + "\n" + status * 2, did + "\n" + status + "\n" + status,
                       did + "\n" + status.replace("0x0", "0xPRIVATE")):
            self.assertNotEqual(self.audit("", config).returncode, 0)
        self.assertEqual(self.audit("", did + "\n" + status.replace("0x0", "0x2")).returncode, 0)

    def test_boot_inventory_limits_optional_information(self):
        valid = self.boot + " androidboot.em.did=PRIVATEABCDE"
        for value, label in (("NONE", "no-entry"), ("PRIVATE&000|X&200", "cpm-bit-clear"),
                             ("PRIVATE&011|Y&300", "cpm-bit-set"), ("PRIVATE&000,100", "review"),
                             ("PRIVATE", "review")):
            out = self.audit(valid, f'androidboot.hdm_status = "{value}"\n'
                             'androidboot.kg.ap = "PRIVATE"\nandroidboot.wb.hs = "PRIVATE"\n'
                             'androidboot.hmac_mismatch = "0"\nandroidboot.rp = "ARP"\n')
            self.assertEqual(out.returncode, 0, out.stderr)
            for row in (f"hdm_status bootconfig {label}", "kg.ap bootconfig present",
                        "wb.hs bootconfig present", "hmac_mismatch bootconfig zero", "rp bootconfig not-comparable"):
                self.assertIn(row, out.stdout)

    def test_bootloader_categories(self):
        valid = self.boot + " androidboot.em.did=PRIVATEABCDE"
        names = "Prenormal Checking Active Locked Completed Error Broken All_zero"
        for index, name in enumerate(names.split()):
            out = self.audit(valid, f'androidboot.kg = "0x{index}"')
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertIn(f"kg bootconfig {index}-{name}", out.stdout.splitlines())
        for value in ("0xffffffff", "2", "0x8", "0x01", "PRIVATE", ""):
            out = self.audit(valid, f'androidboot.kg = "{value}"')
            self.assertIn("kg bootconfig unknown", out.stdout.splitlines())
        for value, label in (("4", "equal"), ("3", "lower"), ("0", "lower"), ("10", "higher"),
                             ("0x4", "not-comparable"), ("-1", "not-comparable"),
                             ("2147483648", "not-comparable"), ("04", "not-comparable")):
            out = self.audit(valid, f'androidboot.rp = "{value}"\nandroidboot.svb.ver = "{value}"')
            self.assertIn(f"rp bootconfig {label}", out.stdout.splitlines())
            self.assertIn("svb.ver bootconfig not-comparable", out.stdout.splitlines())
        out = self.audit(valid + " androidboot.rp=4", "androidboot.rp = 4")
        self.assertIn("rp - duplicate", out.stdout.splitlines())

    def test_boot_inventory_rejects_missing_invalid_or_duplicate_inputs(self):
        valid = self.boot + " androidboot.em.did=PRIVATEABCDE"
        self.assertEqual(self.audit(valid).returncode, 0)
        for line in (self.boot, valid[:-1], valid.replace("orange", "green"),
                     self.boot + ' -- androidboot.em.did=PRIVATEABCDE', valid + ' extra="'):
            self.assertNotEqual(self.audit(line).returncode, 0)
        result = self.audit(valid, "androidboot.em.did = PRIVATEABCDE")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("em.did - duplicate", result.stdout)

    def test_boot_inventory_authorization_and_swap(self):
        for approval in ("", "tee-vault"):
            self.assertNotEqual(self.audit(self.boot, approval=approval).returncode, 0)
        self.assertNotEqual(self.audit(self.boot, extra=("tee-vault",)).returncode, 0)
        (self.root / "swaps").write_text("header\nswap\n")
        self.assertIn("swap must be off", self.audit(self.boot).stderr)

    def test_one_level_and_only_filtered_report(self):
        fields = self.trial("tee-base")
        self.assertEqual(fields["rc"], "0", fields)
        self.assertEqual(self.calls(), ["prepare", "init", "tee-base", "stop", "diagnostics", "clean"])
        self.assertEqual(list(self.out.iterdir()), [self.out / "tee.txt"])
        self.assertEqual((self.out / "tee.txt").read_text(), "filtered\n")
        self.assertEqual(fields["raw"], "SKIP")
        self.assertFalse(list(self.run_dir.glob("sinopia-tee-raw.*")))
        self.assertEqual(len((self.root / "scans").read_text().splitlines()), 3)

    def test_level_specific_consent_and_local_raw_copy(self):
        for level, approval in (("tee-driver", ""), ("tee-vault", "tee-driver"), ("radio", "radio")):
            self.assertEqual(self.trial(level, SINOPIA_TEE_APPROVED=approval)["checks"], "1")
        self.assertEqual(self.calls(), [])
        fields = self.trial("tee-driver", SINOPIA_TEE_APPROVED="tee-driver", SINOPIA_KEEP_RAW="1")
        self.assertEqual(fields["rc"], "0", fields)
        self.assertIn("/dev/tziwshmem", (self.root / "scans").read_text())
        saved, = self.run_dir.glob("sinopia-tee-raw.*")
        self.assertEqual(saved.stat().st_mode & 0o777, 0o700)
        self.assertEqual(list(saved.iterdir()), [saved / "strace"])
        self.assertEqual((saved / "strace").stat().st_mode & 0o777, 0o600)
        self.assertEqual(list(self.out.iterdir()), [self.out / "tee.txt"])

    def test_refusals_do_not_clean_someone_elses_trial(self):
        for setting in (dict(PROP="shared"), dict(PID1="/proc/self/ns/mnt"), dict(PID1=""),
                        dict(RO="0"), dict(CP="ONLINE"), dict(BUSY="1")):
            self.assertEqual(self.trial(**setting)["checks"], "1")
        (self.root / "swaps").write_text("header\nswap\n")
        self.assertEqual(self.trial()["checks"], "1")
        (self.root / "swaps").write_text("header\n")
        self.out.mkdir()
        (self.out / "tee.txt").write_text("existing")
        self.assertEqual(self.trial()["checks"], "1")
        self.assertEqual((self.out / "tee.txt").read_text(), "existing")
        self.assertEqual(self.calls(), [])

    def test_same_boot_reservation(self):
        (self.run_dir / "sinopia-tee-attempt").mkdir()
        self.assertEqual(self.trial()["checks"], "1")
        self.assertEqual(self.calls(), [])

    def test_truncated_manifest_and_modified_kit(self):
        original = self.sums.read_text()
        self.sums.write_text(original.splitlines()[0] + "\n")
        self.assertEqual(self.trial()["checks"], "1")
        self.sums.write_text(original)
        (self.kit / "android-selinux.so").write_text("changed")
        self.assertEqual(self.trial()["checks"], "1")
        self.assertEqual(self.calls(), [])

    def test_hash_failure_after_prepare(self):
        (self.root / "vendor/bin/vaultkeeperd").write_text("changed")
        fields = self.trial("tee-vault", SINOPIA_TEE_APPROVED="tee-vault")
        self.assertEqual(fields["hashes"], "1")
        self.assertEqual(self.calls(), ["prepare", "clean"])

    def test_recheck_before_daemons(self):
        self.assertEqual(self.trial(LATE="1")["recheck"], "1")
        self.assertEqual(self.calls(), ["prepare", "init", "clean"])

    def test_interrupt_still_cleans(self):
        self.assertEqual(self.trial(SIGNAL="yes")["rc"], "143")
        self.assertEqual(self.calls(), ["prepare", "init", "clean"])

    def check_failure(self, step):
        fields = self.trial(FAIL=step)
        self.assertEqual(fields["rc"], "7", fields)
        self.assertEqual(fields["level" if step == "tee" else step], "7")
        self.assertEqual(self.calls()[-1], "clean")
        if step not in ("prepare", "init"):
            self.assertEqual(self.calls()[-3:], ["stop", "diagnostics", "clean"])
            self.assertEqual(fields["copy"], "SKIP" if step == "diagnostics" else "0")

    def test_prepare_failure(self):
        self.check_failure("prepare")

    def test_init_failure(self):
        self.check_failure("init")

    def test_tee_failure(self):
        self.check_failure("tee")

    def test_stop_failure(self):
        self.check_failure("stop")

    def test_diagnostics_failure(self):
        self.check_failure("diagnostics")

    def test_clean_failure(self):
        self.check_failure("clean")

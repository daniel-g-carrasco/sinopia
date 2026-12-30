"""Check the device-free services criterion, the NV gate and the bounded hold."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
GUEST = ROOT / "modem/android-radio-guest.sh"
HOST = ROOT / "modem/android-radio-host.sh"
SCRIPT = ROOT / "modem/android-root.sh"

# The rild lines the coordinator reported for R07 on the tablet, with the
# stock signatures the study lists for the absent CPIF paths.
R07_LINES = [
    'Unable to set property "ro.ril.svlte1x" to "false": error code: 0xb',
    'Unable to set property "ro.ril.svdo" to "false": error code: 0xb',
    'CreateDataCallList: Interface initialize failed, list size : 0',
    'GetStringFromFile: Error(/efs/imei/mps_code.dat)',
    'RIL_Init[0]: phy intf: rmnet_mhi0, gsm net prefix: rmnet',
    '[E] device open fails. fd is -1',
    '[E] device open fails. fd is -1',
    '[E] device open fails. fd is -1',
    '[E] device open fails. fd is -1',
    'Boot up process timeout(err:-1, waiting ONLINE)',
    'Modem boot failure',
]


class ServicesCheckpointTest(unittest.TestCase):
    def checkpoint(self, lines, exit_code=255, sim=0, network=0):
        with tempfile.TemporaryDirectory() as temp:
            log = Path(temp) / "rild.log"
            log.write_text("\n".join(lines) + "\n", encoding="utf-8")
            script = (
                '. "$1"\n'
                'radio_awk=awk\n'
                f'sim_config_code={sim}\n'
                f'network_config_code={network}\n'
                'services_checkpoint "$2" "$3"\n'
            )
            return subprocess.run(
                ["sh", "-ec", script, "sh", GUEST, str(exit_code), log],
                capture_output=True, text=True, timeout=15,
            )

    def test_the_reported_r07_log_passes(self):
        result = self.checkpoint(R07_LINES)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_rild_argc_marker_alone_is_too_early(self):
        lines = ['RIL_Init argc = 0 simSlotCount = 2', *R07_LINES[5:]]
        self.assertNotEqual(self.checkpoint(lines).returncode, 0)

    def test_the_other_stock_missing_node_signatures_qualify(self):
        for signature in (
            'rfsIfName[umts_rfs0] does not exist',
            "Can't open modem boot (umts_boot0) with -1",
            'IoChannel: failed to open /dev/umts_ipc0 - No such file.',
        ):
            with self.subTest(signature=signature):
                lines = [*R07_LINES[:5], signature, R07_LINES[-1]]
                self.assertEqual(self.checkpoint(lines).returncode, 0, signature)

    def test_a_closure_before_ril_init_does_not_qualify(self):
        lines = [line for line in R07_LINES if not line.startswith('RIL_Init')]
        self.assertNotEqual(self.checkpoint(lines).returncode, 0)

    def test_a_boot_failure_before_ril_init_does_not_qualify(self):
        lines = ['Modem boot failure', *R07_LINES[4:-1]]
        self.assertNotEqual(self.checkpoint(lines).returncode, 0)

    def test_tun_errors_alone_do_not_establish_missing_cpif(self):
        self.assertNotEqual(self.checkpoint(R07_LINES[:-2] + R07_LINES[-1:]).returncode, 0)

    def test_a_missing_boot_failure_does_not_qualify(self):
        self.assertNotEqual(self.checkpoint(R07_LINES[:-1]).returncode, 0)

    def test_another_exit_code_or_a_failed_helper_does_not_qualify(self):
        for kwargs in ({"exit_code": 0}, {"exit_code": 139}, {"sim": 1}, {"network": 1}):
            with self.subTest(**kwargs):
                self.assertNotEqual(self.checkpoint(R07_LINES, **kwargs).returncode, 0)

    def test_an_empty_log_does_not_qualify(self):
        self.assertNotEqual(self.checkpoint([]).returncode, 0)


class HoldTest(unittest.TestCase):
    def run_stage(self, hold):
        return subprocess.run(
            ["sh", SCRIPT, "services"], capture_output=True, text=True, timeout=15,
            env=dict(os.environ, SINOPIA_HOLD=hold),
        )

    def test_hold_applies_only_to_radio_binder_and_services(self):
        source = SCRIPT.read_text()
        start = source.index("        hold=0")
        validate = source[start:source.index("        tablet_setup", start)]
        cases = (("radio", "binder", "08", "8"), ("radio", "services", "010", "10"),
                 ("radio", "binder", "000", "0"), ("radio", "radio", "bad", "0"),
                 ("camera", "binder", "08", "0"))
        for profile, mode, value, expected in cases:
            result = shell(HOST, "trial_name=$1 mode=$2 SINOPIA_HOLD=$3\n" + validate + 'echo "$hold"',
                           profile, mode, value)
            self.assertEqual(result.stdout.strip(), expected, result.stderr)

    def test_a_bad_hold_is_refused_before_any_mount(self):
        for hold in ("abc", "-1", "121", "1.5"):
            with self.subTest(hold=hold):
                result = self.run_stage(hold)
                self.assertEqual(result.returncode, 1)
                self.assertIn("SINOPIA_HOLD", result.stderr)

    def test_a_bounded_hold_reaches_the_tablet_precondition(self):
        for hold in ("", "0", "08", "00120", "120"):
            with self.subTest(hold=hold):
                result = self.run_stage(hold)
                self.assertEqual(result.returncode, 1)
                self.assertNotIn("SINOPIA_HOLD", result.stderr)
                self.assertIn("tablet stages require native arm64 and root", result.stderr)


# The two TOC rows, the parser's OFFSET branch and the first empty row.
TOC = """D RILD: Nv::InitNvOffset: index(4) : NV \t 0x0 \t 0x100000
D RILD: Nv::InitNvOffset: index(5) : OFFSET \t 0x80000 \t 0x80000
D RILD: Nv::InitNvOffset: OFFSET
D RILD: End Of TOC(15)
"""


def shell(source, body, *args, data=None, cwd=None):
    return subprocess.run(
        ["sh", "-euc", '. "$1"; shift\n' + body, "sh", source, *args],
        cwd=cwd, input=data, capture_output=True, text=True, timeout=8,
    )


class NvGateTest(unittest.TestCase):
    def test_veto_partial_contradictory_or_fallback_logs(self):
        for log in (TOC, "", *[TOC.replace(line, "") for line in TOC.splitlines()],
                    TOC.replace("0x80000", "0x0"), TOC + TOC,
                    TOC + "Nv::InitNvOffset: error. read 0 byte from /dev/mbin0",
                    "can't open a phone image\n" + TOC, TOC + "make default core info list",
                    TOC + "Nv::MakeDefaultCoreInfoList: Make default core..."):
            result = shell(GUEST, '''
guest_run() { shift 4; "$@"; }
remaining=1
radio_awk=awk
check_nv_log -
''', data=log)
            self.assertEqual(result.returncode, int(log not in (TOC, "")), (log, result.stderr))

    def test_gate_requires_a_timely_successful_read_and_live_rild(self):
        script = '''
finish=$3 flag=$1 read_status=$2
radio_seconds() { echo "$clock"; }
guest_run() {
    case "$1" in
        */timeout) echo "$flag"; return "$read_status" ;;
        */sleep) clock=130 ;;
    esac
}
clock=100
check_nv_log() { clock=$finish; }
ril_pid=$$
wait_for_nv_ready
'''
        for args in (("1", "0", "129"), ("1", "7", "110"), ("1", "0", "130"),
                     ("0", "0", "100"), ("", "0", "100")):
            with tempfile.TemporaryDirectory() as temp:
                # The native harness has no private /trial mount.
                source = Path(temp) / "guest"
                source.write_text(GUEST.read_text().replace("/trial/", "./"))
                (Path(temp) / "clients").mkdir()
                (Path(temp) / "clients/rild.log").write_text("RIL_Init")
                (Path(temp) / "report").mkdir()
                (Path(temp) / "control").mkdir()
                (Path(temp) / "control/nv-verified").touch()
                result = shell(source, script, *args, cwd=temp)
                self.assertEqual(result.returncode, int(args != ("1", "0", "129")), result.stderr)

    def test_both_slot_properties_and_mode_must_come_from_the_helper(self):
        script = '''
cp=$1 vendor=$2 old=$3 mode=$4
guest_run() { [ "$1" = /system/bin/cat ] && echo "$cp"; }
radio_client() {
    case "$2" in
        ro.vendor.multisim.simslotcount) echo "$vendor" ;;
        ro.multisim.simslotcount) echo "$old" ;;
        persist.radio.multisim.config) echo "$mode" ;;
    esac
}
radio_properties() { :; }
check_sim_config
'''
        good = ("2", "2", "2", "dsds")
        for args in (good, ("1", "2", "2", "dsds"), ("2", "", "2", "dsds"),
                     ("2", "2", "1", "dsds"), ("2", "2", "2", "ss")):
            result = shell(GUEST, script, *args)
            self.assertEqual(result.returncode, int(args != good), result.stderr)


class RadioHostTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.radio = self.work / "radio"
        (self.radio / "control").mkdir(parents=True)
        (self.radio / "report").mkdir()

    def host(self, body, *args):
        return shell(HOST, 'work=$PWD; watch_pid=$$; supervisor_pid=$$\n' + body, *args, cwd=self.work)

    def test_stop_propagates_the_supervisor_exit_and_still_checks_efs(self):
        (self.radio / "supervisor").touch()
        for code in ("0", "1", "124", "bad", ""):
            result = self.host('''
finish_radio "$1"
efs_readonly() { echo checked; }
report_radio() { :; }
radio_messages() { :; }
cp_status() { echo OFFLINE; }
radio_stop
''', code)
            self.assertEqual(result.returncode, int(code != "0"), result.stderr)
            self.assertIn("checked", result.stdout)
            self.assertIn("CP after stop: OFFLINE", result.stdout)
            self.assertTrue((self.radio / "control/stop").exists())
            self.assertFalse((self.radio / ".finished").exists())

    def start_with_stubs(self, overrides):
        (self.work / "services-ok").touch()
        return self.host("""
fail() { echo "$1"; exit 1; }
cp_status() { echo OFFLINE; }
radio_config() { config=$work/radio; }
stage_radio_efs() { :; }
prepare_radio_cert() { echo cert; }
prepare_factory_dir() { echo factory; }
load_custos() { echo custos; }
copy_radio_image() { :; }
make_cp_nodes() { :; }
make_trial_binder() { :; }
start_cp_events() { : > "$config/events-ready"; }
run_radio_guest() { touch "$config/guest-ran"; return 7; }
""" + overrides + "\nradio_start")

    def test_early_guest_failure_is_published_without_starting_the_cp(self):
        result = self.start_with_stubs("")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("cert\nfactory\ncustos\n", result.stdout)
        self.assertIn("did not reach CP startup", result.stdout)
        self.assertEqual((self.radio / "finished").read_text(), "7\n")

    def test_reader_refusal_prevents_guest_launch(self):
        result = self.start_with_stubs("start_cp_events() { return 1; }")
        self.assertEqual(result.returncode, 1)
        self.assertIn("passive CASS reader unavailable", result.stdout)
        self.assertFalse((self.radio / "guest-ran").exists())
        self.assertEqual((self.radio / "finished").read_text().strip(), "1")

    def test_supervisor_waits_for_kernel_reader_before_publishing_result(self):
        for rc in (0, 7):
            result = self.host('''
config=$work/radio
(while [ ! -f "$config/events-end" ]; do sleep 0.02; done; exit "$1") &
events_pid=$!
finish_observed_radio 0
''', str(rc))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((self.radio / "finished").read_text().strip(), str(int(rc != 0)))
            (self.radio / "events-end").unlink()

    def test_custos_failure_stops_before_supervision(self):
        result = self.start_with_stubs("load_custos() { exit 8; }")
        self.assertEqual(result.returncode, 8)
        self.assertFalse((self.radio / "supervisor").exists())

    def test_only_the_synthetic_cmdline_is_made_readable(self):
        result = subprocess.run(
            ["sh", "-ec", 'set -- --library; . "$0"; work=$PWD; vendor=$work/vendor; write_config', SCRIPT],
            cwd=self.work, capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        cmdline = self.work / "cmdline"
        self.assertEqual(cmdline.read_text(), "androidboot.init_rc=/trial/init.rc\n")
        self.assertEqual(cmdline.stat().st_mode & 0o777, 0o444)
        self.assertIn('--ro-bind "$work/$trial_cmdline" /proc/cmdline', SCRIPT.read_text())

    def test_factory_parent_refuses_existing_paths(self):
        for kind in ("directory", "link", "file"):
            tree = self.radio / kind
            tree.mkdir()
            path = tree / "FactoryApp"
            if kind == "link":
                path.symlink_to(tree / "missing")
            elif kind == "directory":
                path.mkdir()
            else:
                path.touch()
            result = self.host("""
fail() { echo "$1"; exit 1; }
radio_uid=1001
prepare_factory_dir "$work/radio/$1"
""", kind)
            self.assertEqual(result.returncode, 1)
            self.assertIn("unexpected FactoryApp", result.stdout)

    def test_refuse_missing_empty_or_linked_certificates(self):
        tree = self.radio / "efs"
        tree.mkdir()
        (tree / "other").write_text("test")
        directory = tree / "DAK"
        cert = directory / "sakeccert0.der"

        def refused():
            result = self.host("""
fail() { echo "$1"; exit 1; }
radio_uid=1001
chown() { exit 8; }
prepare_radio_cert "$work/radio/efs"
""")
            self.assertEqual(result.returncode, 1)
            self.assertIn("DAK/sakeccert0.der", result.stdout)

        refused()
        directory.mkdir()
        cert.touch()
        refused()
        cert.unlink()
        cert.symlink_to(tree / "other")
        refused()
        cert.unlink()
        os.link(tree / "other", cert)
        refused()
        cert.unlink()
        cert.write_text("test")
        directory.rename(tree / "other-dir")
        directory.symlink_to(tree / "other-dir")
        refused()

    def test_refuse_nv_metadata_links_in_the_copy(self):
        tree = self.radio / "efs"
        tree.mkdir()
        (tree / "nv_data.bin").write_bytes(bytes(1048576))
        for hard in (True, False):
            file = tree / ".nv_state"
            if hard:
                os.link(tree / "nv_data.bin", file)
            else:
                file.symlink_to(tree / "nv_data.bin")
            result = self.host('''
fail() { echo "$1"; exit 1; }
chown() { :; }
radio_uid=1001
prepare_radio_efs "$work/radio/efs"
''')
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("EFS copy", result.stdout + result.stderr)
            file.unlink()

    def test_watcher_stops_at_its_own_deadline(self):
        result = self.host("radio_limit=0; watch_cp")
        self.assertEqual(result.returncode, 1)
        self.assertIn("deadline", result.stdout)
        self.assertTrue((self.radio / "control/stop").exists())

    def test_stability_needs_both_elapsed_time_and_second_snapshot(self):
        (self.radio / "report/started").touch()
        result = self.host('''
tick=0
cp_status() { echo ONLINE; }
watch_time() { now=$tick; }
sleep() {
    case $tick in
        0) tick=29 ;;
        29) tick=30 ;;
        30) : > radio/report/at60; tick=31 ;;
        31) [ -f radio/stable ] || exit 2; : > radio/control/stop; return ;;
    esac
    [ ! -f radio/stable ] || exit 3
}
watch_cp
''')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.radio / "stable").exists())

    def test_watcher_requests_stop_after_loss_of_online(self):
        (self.radio / "report/started").touch()
        result = self.host('''
cp_status() { echo "$current"; }
sleep() { current=OFFLINE; }
current=ONLINE
watch_cp
''')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertTrue((self.radio / "watch-failed").exists())
        self.assertTrue((self.radio / "control/stop").exists())

    def test_require_stability_boot_and_the_named_services_at_both_samples(self):
        lines = [name + ": alive" for name in ("init", "servicemanager", "rild", "cbd")]
        lines += ["vendor.cbd.boot_done: 1", "radio services: 7",
                  "android.hardware.radio.config.IRadioConfig/default"]
        lines += [f"android.hardware.radio.{name.lower()}.IRadio{name}/slot1"
                  for name in ("Data", "Messaging", "Modem", "Network", "Sim", "Voice")]
        sample = "\n".join(lines) + "\n"
        check = 'cp_status() { echo ONLINE; }; check_radio_result'
        for point in (30, 60):
            (self.radio / f"report/at{point}").write_text(sample)
        self.assertNotEqual(self.host(check).returncode, 0)
        (self.radio / "stable").touch()
        self.assertEqual(self.host(check).returncode, 0)
        self.assertNotEqual(self.host(check.replace("ONLINE", "OFFLINE")).returncode, 0)
        for point in (30, 60):
            path = self.radio / f"report/at{point}"
            for partial, reason in ((sample.replace("done: 1", "done: 0"), "boot not confirmed"),
                                    ("\n".join(lines[:5] + ["radio services: 0"]), "no radio services"),
                                    (sample.replace("Voice/slot1", "Voice/slot2"), "missing voice"),
                                    (sample.replace("rild: alive", "rild: exit=255"), "rild not alive")):
                path.write_text(partial)
                result = self.host(check)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(reason, result.stdout)
            path.write_text(sample)
        (self.radio / "control/stop").touch()
        self.assertNotEqual(self.host(check).returncode, 0)


class AndroidShellTest(unittest.TestCase):
    """Run the actual Android shell, timeout, grep, mv and awk on test data."""

    def setUp(self):
        base = Path(os.environ.get("S10FE_ANDROID_DIR", Path.home() / "scratch/work/s10fe-radio-android"))
        system = base / "system-a/system"
        if not (system / "bin/awk").is_file() or not shutil.which("bwrap"):
            self.skipTest("extracted Android system or bubblewrap unavailable")
        if os.uname().machine != "aarch64" and not Path("/proc/sys/fs/binfmt_misc/qemu-aarch64").exists():
            self.skipTest("AArch64 binfmt unavailable")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.trial = Path(tmp.name)
        for name in ("control", "report", "clients"):
            (self.trial / name).mkdir()
        self.command = [
            "bwrap", "--unshare-all", "--die-with-parent", "--clearenv", "--ro-bind", system, "/system",
            "--ro-bind", base / "runtime", "/apex/com.android.runtime",
            "--ro-bind", base / "i18n", "/apex/com.android.i18n",
            "--ro-bind", GUEST, "/guest.sh", "--bind", self.trial, "/trial",
            "--dev", "/dev", "--proc", "/proc", "--remount-ro", "/proc",
            "--setenv", "LD_LIBRARY_PATH", "/apex/com.android.runtime/lib64/bionic:/system/lib64:/apex/com.android.i18n/lib64",
            "--setenv", "PATH", "/system/bin", "--", "/system/bin/sh", "-euc",
        ]

    def guest(self, body, *args, timeout=12):
        return subprocess.run(
            [*self.command, '. /guest.sh; radio_awk=/system/bin/awk\n' + body, "sh", *args],
            capture_output=True, text=True, timeout=timeout,
        )

    def test_tee_uses_real_ready_transitions_and_reverse_stop(self):
        # Synthetic processes and property store. No stock TEE executable
        # or hardware device is present inside this Android shell.
        script = (ROOT / "modem/android-tee-guest.sh").read_text()
        script = script.replace("/system/bin/timeout 2 /system/bin/getprop", "fake_getprop")
        script = script.replace("/system/bin/timeout 2 /system/bin/setprop", "fake_setprop")
        script = script.replace("/system/bin/sleep 1", "/system/bin/sleep 0.1")
        script = script.replace('"/proc/$ts_pid/status"', '/trial/ts-status')
        script = script.replace("tee_listener /proc/net/unix", "tee_listener /trial/unix")
        (self.trial / "tee.sh").write_text(script)
        (self.trial / "ts-status").write_text("Threads: 3\n")
        (self.trial / "control/driver-read").touch()
        # The watchdog covers a whole level, including QEMU startup and
        # reverse shutdown. Keep the guest's own readiness deadlines intact.
        limit = shell(ROOT / "modem/android-tee-host.sh", 'echo "$tee_limit"')
        limit.check_returncode()
        # A private FIFO keeps the workers alive until TERM without spawning
        # a new emulated sleep every 100 ms or expiring during a slow run.
        os.mkfifo(self.trial / "wait")
        launcher = self.trial / "tee-exec"
        launcher.write_text("""#!/system/bin/sh
exec 3<>/trial/wait
if [ "$1" = /vendor/bin/tzdaemon ]; then trap 'exit 1' TERM; fi
echo "$1" >> /trial/launch
: > "/trial/vendor.${1##*/}"
if [ "$1" = /vendor/bin/tzdaemon ]; then
    read -r unused <&3
    exit 2
fi
exec /system/bin/cat <&3
""")
        launcher.chmod(0o755)
        for level in ("tee-base", "tee", "tee-driver", "tee-vault"):
            result = self.guest('''
. /trial/tee.sh
init_pid=$$ SYSTEM_ID=$(id -u) TEE_LEVEL=$1
guest_run() { "$@"; }
fake_getprop() {
    if [ "$1" = vendor.security.vaultkeeper.native ]; then
        if [ -f /trial/vendor.vaultkeeperd ]; then
            echo 1
            echo "0: 2 0 00010000 0001 01 345 /dev/socket/vaultkeeper/vaultkeeper" > /trial/unix
        fi
    elif [ -f "/trial/$1" ]; then echo Ready; fi
}
: > /trial/unix
fake_setprop() { test -f /trial/vendor.tzdaemon && test "$*" = "vendor.TEEGRIS.loaded true"; }
trap stop_tee EXIT
run_tee
''', level, timeout=int(limit.stdout))
            self.assertEqual(result.returncode, 0, result.stderr)
            names = ["tzdaemon"] + (["tzts_daemon"] if level != "tee-base" else [])
            if level == "tee-vault":
                names.append("vaultkeeperd")
            self.assertEqual((self.trial / "launch").read_text().splitlines(),
                             ["/vendor/bin/" + name for name in names])
            stops = (self.trial / "report/stop").read_text().splitlines()
            self.assertEqual([row.split()[0] for row in stops], names[::-1])
            self.assertEqual(stops[-1], "tzdaemon stopped: exit=1 TERM=sent")
            self.assertTrue(all(row.endswith(" TERM=sent") for row in stops))
            status = (self.trial / "report/status").read_text().splitlines()
            self.assertEqual(status[-1], "stable")
            for name in names:
                ready = "1" if name == "vaultkeeperd" else "Ready"
                self.assertLess(status.index(f"{name} absent unset"), status.index(f"{name} alive {ready}"))
                self.assertGreaterEqual(status.count(f"{name} alive {ready}"), 6)
            for file in ("launch", "report/status", "report/stop", *("vendor." + name for name in names)):
                (self.trial / file).unlink()

    def test_tee_listener_requires_the_exact_listening_stream_socket(self):
        shutil.copyfile(ROOT / "modem/android-tee-guest.sh", self.trial / "tee.sh")
        good = "0: 2 0 00010000 0001 01 345 /dev/socket/vaultkeeper/vaultkeeper\n"
        for line in (good, good.replace("00010000", "00000000"), good.replace("0001 ", "0002 "),
                     good.replace("/vaultkeeper/", "/other/"), good * 2, ""):
            (self.trial / "unix").write_text(line)
            result = self.guest(". /trial/tee.sh; tee_listener /trial/unix")
            self.assertEqual(result.returncode == 0, line == good, result.stderr)

    def test_tee_aborts_on_stale_ready_stop_and_failed_getprop(self):
        script = (ROOT / "modem/android-tee-guest.sh").read_text()
        (self.trial / "tee.sh").write_text(script.replace("/system/bin/timeout 2 /system/bin/getprop", "fake_getprop"))
        for body in ("echo Ready", "return 1", "touch /trial/control/stop"):
            result = self.guest(". /trial/tee.sh; init_pid=$$ tz_pid= ts_pid=; fake_getprop() { "
                                + body + "; }; tee_check")
            self.assertNotEqual(result.returncode, 0, result.stderr)

    def test_guest_requires_one_writable_ram_mount(self):
        mounts = self.trial / "mounts"
        expected = "tmpfs /mnt/vendor/efs tmpfs rw,nosuid,nodev 0 0\n"
        for line in (expected, "", expected * 2, expected.replace("rw", "ro"),
                     expected.replace("tmpfs", "ext4"), expected.replace("efs", "cpefs")):
            mounts.write_text(line)
            result = self.guest("check_nv_mount /trial/mounts")
            self.assertEqual(result.returncode, int(line != expected), result.stderr)

    def test_rild_thread_sample_uses_guest_proc_without_task_names(self):
        result = self.guest("ril_pid=$$; sample_rild_threads 16")
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = (self.trial / "report/threads").read_text().splitlines()
        self.assertTrue(rows)
        for row in rows:
            self.assertRegex(row, r"^16 \d+ [RSDTtXZPI] (unknown|poll|trace|binder|sleep|futex) \d+$")

    def test_early_observations_do_not_replace_the_30_and_60_second_samples(self):
        result = self.guest('''
action=radio init_pid=$$ manager_pid=$$ tick=0
guest_run() {
    case $1 in
        */android-radio-exec) echo guard ;;
        */sleep)
            tick=$((tick+1))
            if [ "$tick" -gt 4 ]; then : > /trial/control/stop; fi ;;
        *) "$@" ;;
    esac
}
check_radio_runtime() { :; }
configure_radio() { :; }
admit_radio() { ril_pid=$$ cbd_pid=$$; }
radio_snapshot() { echo "sample $1"; : > "/trial/report/at$1"; }
radio_seconds() {
    case $tick in
        0) echo 0 ;;
        1) echo 7 ;;
        2) echo 12 ;;
        3) echo 30 ;;
        4) echo 60 ;;
    esac
}
run_radio_clients
''')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["sample startup", "sample 7", "sample 12",
                                                       "sample 30", "sample 60"])

    def test_nv_gate_and_stop_during_or_after_property_read(self):
        log = self.trial / "clients/rild.log"
        log.write_text(TOC)
        script = '''
scenario=$1
guest_run() {
    if [ "$1" = /system/bin/sleep ]; then
        [ -f /trial/report/nv-request ] || return 5
        case $scenario in
            denied) : > /trial/control/nv-denied ;;
            interrupted) : > /trial/control/stop ;;
            *) : > /trial/control/nv-verified ;;
        esac
    elif [ "$5" = /system/bin/getprop ]; then
        case $scenario in
            changed) if [ -f /trial/control/nv-verified ]; then echo 0; return; fi ;;
            reread) if [ -f /trial/control/nv-verified ]; then echo 1; return 7; fi ;;
            stop) : > /trial/control/stop ;;
            death) sleep 0.3 ;;
            error) echo 1; return 7 ;;
        esac
        echo 1
    else
        "$@"
    fi
}
ril_pid=$$
if [ "$scenario" = death ]; then (sleep 0.1; exit 255) & ril_pid=$!; fi
wait_for_nv_ready
if [ "$scenario" = late ]; then
    : > /trial/control/stop
    start_cbd
fi
'''
        for scenario in ("pass", "error", "death", "stop", "late", "denied", "interrupted",
                         "changed", "reread", "fallback"):
            self.clear_gate()
            if scenario == "fallback":
                log.write_text(TOC + "Nv::MakeDefaultCoreInfoList: Make default core...\n")
            result = self.guest(script, scenario)
            self.assertEqual(result.returncode, int(scenario != "pass"), (scenario, result.stderr))
            self.assertFalse((self.trial / "clients/cbd.log").exists())

    def clear_gate(self):
        for marker in ("control/stop", "report/nv-request", "control/nv-verified", "control/nv-denied"):
            (self.trial / marker).unlink(missing_ok=True)

    def test_radio_clients_run_once_and_reject_a_preexisting_flag_or_fallback(self):
        for scenario in ("stale", "old-proof", "fallback", "denied", "valid"):
            self.clear_gate()
            if scenario == "old-proof":
                (self.trial / "control/nv-verified").touch()
            log = self.trial / "clients/rild.log"
            log.write_text("Make default core..." if scenario == "fallback" else "RIL_Init[0]: ready")
            result = self.guest('''
scenario=$1
action=radio manager_pid=$$ init_pid=$$
guest_run() {
    case $1 in
        */android-radio-exec) echo guard ;;
        */sleep)
            [ -f /trial/report/nv-request ] || return 5
            if [ "$scenario" = denied ]; then : > /trial/control/nv-denied
            else : > /trial/control/nv-verified; fi ;;
        */timeout)
            if [ "$5" = /system/bin/getprop ]; then
                if [ "$scenario" = stale ] || [ -n "$ril_pid" ]; then echo 1; else echo 0; fi
            else
                "$@"
            fi ;;
        *) "$@" ;;
    esac
}
check_radio_runtime() { :; }
configure_radio() { :; }
start_rild() { echo RIL; ril_pid=$$; }
start_cbd() { echo CBD; cbd_pid=$$; : > /trial/control/stop; }
radio_snapshot() { echo "sample $1"; }
run_radio_clients
''', scenario)
            self.assertEqual(result.returncode, int(scenario != "valid"), result.stderr + result.stdout)
            self.assertEqual(result.stdout.splitlines().count("RIL"), int(scenario not in ("stale", "old-proof")))
            self.assertIn("sample startup" if scenario == "valid" else "sample failure", result.stdout)
            self.assertEqual(result.stdout.splitlines().count("CBD"), int(scenario == "valid"))
            self.assertEqual((self.trial / "report/started").exists(), scenario == "valid")

    def test_denial_still_reports_all_23_radio_services_and_manager(self):
        names = ["manager", "android.hardware.radio.config.IRadioConfig/default"]
        for slot in (1, 2):
            for name in ("Data", "Messaging", "Modem", "Network", "Sim", "Voice"):
                names.append(f"android.hardware.radio.{name.lower()}.IRadio{name}/slot{slot}")
            names.append(f"android.hardware.radio.sap.ISap/slot{slot}")
            for name in ("Data", "Messaging", "Network", "Sim"):
                names.append(f"vendor.samsung.hardware.radio.{name.lower()}.ISehRadio{name}/slot{slot}")
        text = "Found 24 services:\n" + "".join(f"{i}\t{name}: []\n" for i, name in enumerate(names))
        for complete in (True, False):
            self.clear_gate()
            (self.trial / "list").write_text(text if complete else text.splitlines()[0] + "\n")
            result = self.guest("""
action=radio init_pid=$$ manager_pid=$$
guest_run() {
    case $1 in
        */android-radio-exec) echo guard ;;
        */sleep)
            [ -f /trial/report/nv-request ] || return 5
            : > /trial/control/nv-denied ;;
        */timeout)
            if [ "$5" = /system/bin/getprop ]; then
                if [ -n "$ril_pid" ]; then echo 1; else echo 0; fi
            elif [ "$5" = /system/bin/service ]; then
                cat /trial/list
            else
                echo 0
            fi ;;
        *) "$@" ;;
    esac
}
check_radio_runtime() { :; }
configure_radio() { :; }
start_rild() { ril_pid=$$; }
run_radio_clients
""")
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("NV trace rejected", result.stdout)
            self.assertIn("NV gate closed, cbd was not started", result.stdout)
            report = subprocess.check_output(
                ["python3", "-IB", ROOT / "modem/android-radio-report.py", "--radio", self.trial, "failure"],
                text=True, timeout=5,
            )
            if complete:
                self.assertIn("binder services: 24", report)
                self.assertIn("radio services: 23", report)
                for name in names:
                    self.assertIn("  " + name + "\n", report)
            else:
                self.assertIn("radio services: unknown", report)

    def test_services_exit_255_is_reaped_once(self):
        (self.trial / "clients/rild.log").write_text("\n".join(R07_LINES) + "\n")
        result = self.guest('''
action=services
manager_pid=$$ init_pid=$$
guest_run() {
    case $1 in
        */android-radio-exec) echo guard ;;
        */getprop) echo 0 ;;
        */timeout)
            echo "Found 3 services:"
            echo "0 manager: []"
            echo "1 vendor.samsung.hardware.radio.channel.ISehRadioChannel/imsd2: []"
            echo "2 android.hardware.radio.config.IRadioConfig/default: []" ;;
        */sleep) sleep 0.2 ;;
        *) "$@" ;;
    esac
}
check_radio_runtime() { :; }
configure_radio() { sim_config_code=0; network_config_code=0; }
radio_properties() { :; }
start_rild() { (exit 255) & ril_pid=$!; }
run_radio_clients
stop_radio_clients
''')
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertIn("rild: exit=255", (self.trial / "report/atservices").read_text())
        self.assertFalse((self.trial / "report/stop").exists())
        (self.trial / "clients/rild.log").write_text("MPS_CODE error SECRET\n")
        report = subprocess.check_output(
            ["python3", "-IB", ROOT / "modem/android-radio-report.py", "--radio", self.trial, "services"],
            text=True, timeout=5,
        )
        self.assertIn("binder services: 3", report)
        self.assertIn("  manager\n", report)
        self.assertIn("radio services: 2", report)
        self.assertIn("IRadioConfig/default", report)
        self.assertIn("ISehRadioChannel/imsd2", report)
        self.assertNotIn("SECRET", report)

    def test_live_hold_marker_is_visible_during_sleep_only(self):
        hold = SCRIPT.read_text().split("# A bounded hold", 1)[1]
        hold = hold[hold.index("hold="):hold.index("\nGUEST")]
        for action in ("binder", "services", "radio"):
            result = self.guest('''
manager_pid=$$ action=$1 SINOPIA_HOLD=60
guest_run() {
    if [ "$1" = /system/bin/sleep ]; then
        [ -f /trial/report/holding ] && echo "live $2"
    else
        "$@"
    fi
}
''' + hold, action)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), "" if action == "radio" else "live 60")
            self.assertFalse((self.trial / "report/holding").exists())


if __name__ == "__main__":
    unittest.main()

"""TEE trial boundaries, selective copy and content-free observation."""

import contextlib
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

MODEM = Path(__file__).resolve().parents[1] / "modem"
SPEC = importlib.util.spec_from_file_location("report", MODEM / "android-radio-report.py")
report = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(report)


def observed_writes(records, expected_response):
    """Serial synthetic replay only. Never infer TA success from a driver response."""
    pending = None
    periods = []
    for stamp, event in records:
        if stamp is None or (periods and stamp <= periods[-1][1]):
            return None
        if pending is None and event == "RPMB WRITE REQUEST":
            pending = stamp
        elif (pending is not None and stamp > pending and
              event == f"RPMB WRITE FINISH status=baba response={expected_response:x} result=0"):
            periods.append((pending, stamp))
            pending = None
        else:
            return None
    return periods if pending is None and periods else None


class TeeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.area = Path(temp.name)
        (self.area / "control").mkdir()

    def host(self, script, *args):
        return subprocess.run(
            ["sh", "-euc", '. "$1"; shift; fail() { exit 1; }\n' + script, "sh",
             MODEM / "android-tee-host.sh", *args], cwd=self.area, text=True, capture_output=True, timeout=5)

    def test_selective_copy_rejects_links_and_special_files(self):
        source = self.area / "source"
        self.assertEqual(self.host("copy_tee_tree source blank").returncode, 0)
        self.assertEqual(list((self.area / "blank").iterdir()), [])
        source.mkdir()
        (source / "srt").write_text("test")
        self.assertEqual(self.host("copy_tee_tree source copy").returncode, 0)
        (self.area / "copy/srt").write_text("changed")
        self.assertEqual((source / "srt").read_text(), "test")
        (source / "link").symlink_to("srt")
        self.assertNotEqual(self.host("copy_tee_tree source unsafe").returncode, 0)
        (source / "link").unlink()
        os.mkfifo(source / "fifo")
        self.assertNotEqual(self.host("copy_tee_tree source special").returncode, 0)

    def test_exact_node_and_vendor_projection(self):
        for level in ("tee-base", "tee", "tee-driver", "tee-vault"):
            result = self.host('''
repo=repo work=work config=cfg vendor=/vendor system_id=1000 tee_level=$1
init_check() { printf '%s\\n' "$@"; }
tee_guest
''', level)
            self.assertEqual(result.returncode, 0, result.stderr)
            args = result.stdout.splitlines()
            self.assertEqual([args[i+2] for i, a in enumerate(args) if a == "--dev-bind"],
                             ["/dev/tzdev", "/dev/tziwsock"] + (["/dev/tziwshmem"]
                             if level in ("tee-driver", "tee-vault") else []))
            self.assertEqual(args[args.index("/vendor/tee")-1], "cfg/empty-tee")
            self.assertEqual(args[args.index("/vendor/bin")-1], "--tmpfs")
            self.assertIn("/vendor/bin/tzdaemon", args)
            self.assertEqual("/vendor/bin/tzts_daemon" in args, level != "tee-base")
            self.assertEqual("/vendor/bin/vaultkeeperd" in args, level == "tee-vault")
            self.assertEqual("564c544b4456" in result.stdout, level in ("tee-driver", "tee-vault"))
            self.assertEqual("564c544b5052" in result.stdout, level == "tee-vault")
            for name in ("cass", "vaultkeeper-service", "binder", "steady", "radio_a", "umts"):
                self.assertNotIn(name, result.stdout)

    def test_stop_reports_failure(self):
        (self.area / "tee").mkdir()
        for code in (1, 0):
            (self.area / "tee/finished").write_text(str(code))
            result = self.host('work=.; efs_readonly() { echo checked; }; tee_stop')
            self.assertEqual(result.returncode, code)
            self.assertIn("checked", result.stdout)

    def test_preflight_checks_other_threads_and_aliases(self):
        proc = self.area / "proc"
        worker = proc / "20/task/21/fd"
        worker.mkdir(parents=True)
        (proc / "20/task/20/fd").mkdir(parents=True)
        (worker / "4").symlink_to("/dev/zero")
        (worker / "5").symlink_to(self.area / "gone")
        nodes = [Path("/dev/null")]
        report.check_tee_nodes(nodes, proc)
        (worker / "6").symlink_to("/dev/null")
        with self.assertRaisesRegex(ValueError, "in use"):
            report.check_tee_nodes(nodes, proc)
        with self.assertRaisesRegex(ValueError, "invalid"):
            report.check_tee_nodes([worker / "6"], proc)
        with self.assertRaises(PermissionError), patch.object(report.os, "scandir", side_effect=PermissionError):
            report.check_tee_nodes(nodes, proc)

    def test_preflight_requires_a_complete_snapshot(self):
        with patch.object(report, "fresh_kernel", return_value=contextlib.nullcontext()), \
                patch.object(report, "storage_object", return_value=self.area / "missing"), \
                patch.object(report, "check_tee_nodes"), self.assertRaisesRegex(SystemExit, "SRPMB"):
            report.tee_preflight([Path("/dev/null")])

    def test_observer_interlocks(self):
        path = self.area / "device/object_information/ufs-rpmb-/log-mem"
        path.parent.mkdir(parents=True)
        path.touch()
        settings = self.area / "device/memlog-tree/ufs-rpmb-/0"
        settings.mkdir(parents=True)
        (settings / "name").write_text("log-mem\n")
        (settings / "enable").write_text("0\n")
        with self.assertRaises(ValueError):
            report.storage_object(self.area)
        (settings / "enable").write_text("1\n")
        self.assertEqual(report.storage_object(self.area), path)
        with self.assertRaises(ValueError):
            report.storage_snapshot(path)
        path.write_text("ufs-rpmb-, log-mem start\n[    8.130000][0] [START] ReqType: 2, StatusFlag: 0x0\n"
                        "[    8.135000][0] [FINISH] ReqType: 2, CMD: 0x1, sector: 87654, StatusFlag: 0xBABA, "
                        "REQ/RES: 0x0300, RESULT = 0007\nufs-rpmb-, log-mem end\n\n")
        self.assertEqual(report.storage_snapshot(path), [
            (8130000, "RPMB WRITE REQUEST"), (8135000, "RPMB WRITE FINISH status=baba response=300 result=7")])

    def test_storage_write_intervals_require_complete_serial_evidence(self):
        # The response is a fixture, not a calibration of the tablet.
        start = report.storage_event("[START] ReqType: 2, StatusFlag: 0x0")
        finish = "[FINISH] ReqType: 2, StatusFlag: 0xBABA, REQ/RES: 0x0300, RESULT = 0000"
        end = report.storage_event(finish)
        pair = [(1, start), (2, end)]
        good = pair + [(3, start), (4, end)]
        self.assertEqual(observed_writes(good, 0x300), [(1, 2), (3, 4)])
        self.assertIsNone(observed_writes(good, 0x200))
        for events in ([], pair[:1], pair[1:], pair * 2, good[:-1], good[1:],
                       [(1, start), (2, start), (3, end)], pair + [(3, "gap")]):
            self.assertIsNone(observed_writes(events, 0x300))
        for bad in (finish[:-1] + "7", finish.replace("BABA", "0000"),
                    finish.split("REQ/RES")[0], "ioctl write data error"):
            self.assertIsNone(observed_writes([(1, start), (2, report.storage_event(bad))], 0x300))

    def test_observer_ignores_old_write_and_stops_on_new_one(self):
        old = [(1, "RPMB WRITE REQUEST")]
        (self.area / "events-end").touch()
        with patch.object(report, "fresh_kernel", return_value=contextlib.nullcontext(8)), \
                patch.object(report, "storage_object"), patch.object(report.time, "sleep"), \
                patch.object(report.os, "read", side_effect=BlockingIOError), \
                patch.object(report.time, "monotonic_ns", return_value=1000000000), \
                patch.object(report, "storage_snapshot", side_effect=[old, old, old + [(1234000, "RPMB WRITE REQUEST")]]):
            self.assertEqual(report.observe_tee(self.area), 1)
        self.assertTrue((self.area / "control/stop").exists())
        events = (self.area / "events").read_text()
        self.assertEqual(events.count("REQUEST"), 1)
        self.assertIn("+234.000ms RPMB WRITE REQUEST", events)

    def test_filter(self):
        self.assertEqual(report.tee_kernel(b"4,1,123,-;TZDEV ERR iwsock(): hidden"),
                         (123, "TZDEV error sock"))
        self.assertEqual(report.tee_kernel(b"3,1,125,-;ufs-srpmb ioctl write data error: hidden"),
                         (125, "RPMB WRITE ERROR"))
        self.assertIsNone(report.tee_kernel(b"3,2,127,-;other hidden"))
        (self.area / "wall-us").write_text("1000000")
        (self.area / "strace").write_text(
            '1 1.100000 openat(AT_FDCWD, "/mnt/vendor/efs/tee/srt/test", O_RDWR) = 4 <0.001>\n'
            '1 1.200000 write(4</mnt/vendor/efs/tee/srt/test>, "hidden", 6) = 6 <0.001>\n'
            '1 1.300000 openat(AT_FDCWD, "/data/vendor/tee/log/123456789", O_RDONLY) = -1 EACCES <0.001>\n'
            '1 1.400000 bind(6, {sa_family=AF_UNIX, sun_path=@"local.socket.tzdaemon"}, 25) = 0 <0.001>\n'
            '1 1.500000 ioctl(4</dev/tzdev>, hidden, 99999) = -1 EPERM <0.001>\n')
        (self.area / "report").mkdir()
        (self.area / "report/status").write_text("tzdaemon alive Ready\nhidden\n")
        with contextlib.redirect_stdout(io.StringIO()) as capture:
            report.tee_report(self.area)
        result = capture.getvalue()
        self.assertNotRegex(result, "hidden|123456789|99999")
        for item in ("+200.000ms efs/srt/test write size=6 result 6", "data/log/object-1", "EACCES",
                     "socket bind local.socket.tzdaemon ok", "vendor.tzdaemon alive Ready", "ioctl EPERM"):
            self.assertIn(item, result)

    def test_owner_gate_requires_the_selected_level(self):
        for level in ("tee-driver", "tee-vault"):
            for flag in ("", "1", "tee-driver", "tee-vault"):
                result = self.host('tee_level=$1 SINOPIA_TEE_APPROVED=$2; tee_authorize', level, flag)
                self.assertEqual(result.returncode == 0, flag == level)

    def test_only_stable_tzdaemon_accepts_term_exit_one(self):
        directory = self.area / "report"
        directory.mkdir()
        (self.area / "level").write_text("tee")
        status = directory / "status"
        stop = directory / "stop"
        rows = "tzts_daemon stopped: exit=0 TERM=sent\ntzdaemon stopped: exit=1 TERM=sent\n"
        stop.write_text(rows)
        status.write_text("setup\n")
        self.assertFalse(report.tee_result(self.area))
        status.write_text("setup\nstable\n")
        self.assertTrue(report.tee_result(self.area))
        for bad in (rows.replace("exit=0", "exit=1"), rows.replace("exit=1", "exit=137"),
                    rows.replace("sent", "missed"), rows.replace("sent", "forced"),
                    rows + rows, "\n".join(rows.splitlines()[::-1])):
            stop.write_text(bad)
            self.assertFalse(report.tee_result(self.area))
        stop.write_text(rows)
        (self.area / "control/stop").touch()
        self.assertFalse(report.tee_result(self.area))

    def test_driver_requires_a_full_read_not_a_directory_open(self):
        (self.area / "driver-size").write_text("48")
        trace = self.area / "strace"
        trace.write_text('1 1.100000 openat(AT_FDCWD, "//vendor/tee/driver/", O_RDONLY) = 5 <0.001>\n')
        self.assertFalse(report.driver_read(self.area))
        for count in (12, 48):
            trace.write_text(f'2 1.120000 read(6<//vendor/tee/driver/test>, ""..., 48) = {count} <0.001>\n')
            self.assertEqual(report.driver_read(self.area), count == 48)

    def test_vault_requires_driver_property_and_listen(self):
        (self.area / "level").write_text("tee-vault")
        (self.area / "report").mkdir()
        stop = self.area / "report/stop"
        rows = ("vaultkeeperd stopped: exit=143 TERM=sent\ntzts_daemon stopped: exit=0 TERM=sent\n"
                "tzdaemon stopped: exit=1 TERM=sent\n")
        stop.write_text(rows)
        status = self.area / "report/status"
        normal = "driver-evidence\nvaultkeeperd alive 1\nvault-socket listening\nstable\n"
        status.write_text(normal)
        self.assertFalse(report.tee_result(self.area))
        (self.area / "control/driver-read").touch()
        self.assertTrue(report.tee_result(self.area))
        stop.write_text(rows.replace("exit=143", "exit=1"))
        self.assertFalse(report.tee_result(self.area))
        stop.write_text(rows)
        for missing in normal.splitlines():
            status.write_text(normal.replace(missing + "\n", ""))
            self.assertFalse(report.tee_result(self.area))

    def test_vault_error_categories_and_listen_are_filtered(self):
        (self.area / "strace").write_text(
            '1 1.100000 openat(AT_FDCWD, "/dev/block/steady", O_RDWR) = -1 ENOENT <0.001>\n'
            '1 1.200000 bind(6<socket:[1]>, {sa_family=AF_UNIX, sun_path="/dev/socket/vaultkeeper/vaultkeeper"}, 110) = 0 <0.001>\n'
            '2 1.210000 listen(6<socket:[1]>, 1) = 0 <0.001>\n'
            '1 1.220000 listen(6<socket:[1]>, 1) = 0 <0.001>\n')
        (self.area / "kmsg").write_text("vaultkeeper: Failed to load data from steady(hidden)\n"
                                       "vaultkeeper: TEEC_OpenSession returned hidden\n")
        with contextlib.redirect_stdout(io.StringIO()) as capture:
            report.tee_report(self.area)
        result = capture.getvalue()
        self.assertNotIn("hidden", result)
        self.assertIn("steady open|O_RDWR result ENOENT", result)
        self.assertIn("steady load failed", result)
        self.assertIn("secure session failed", result)
        self.assertEqual(result.count("listen vaultkeeper ok"), 1)
        self.assertIn("listen other ok", result)

    def test_driver_marker_follows_trace_and_does_not_override_write_stop(self):
        (self.area / "report").mkdir()
        (self.area / "report/check-driver").touch()
        (self.area / "driver-size").write_text("48")
        (self.area / "strace").write_text('2 1.120000 read(6</vendor/tee/driver/test>, ""..., 48) = 48 <0.001>\n')
        (self.area / "events-end").touch()
        for write in (True, False):
            with patch.object(report, "fresh_kernel", return_value=contextlib.nullcontext(8)), \
                    patch.object(report, "storage_object"), patch.object(report.time, "sleep"), \
                    patch.object(report.os, "read", side_effect=BlockingIOError), \
                    patch.object(report, "storage_snapshot",
                                 side_effect=[[], [(1, "RPMB WRITE REQUEST")], [(1, "RPMB WRITE REQUEST")]]
                                 if write else [[], [], []]):
                self.assertEqual(report.observe_tee(self.area), int(write))
            self.assertEqual((self.area / "control/driver-read").exists(), not write)
            if write:
                for name in ("events", "events-ready", "control/stop"):
                    (self.area / name).unlink()

    def test_storage_requests_are_distinct(self):
        for number, name in enumerate(("COUNTER", "WRITE", "READ"), 1):
            self.assertEqual(report.storage_event(f"[START] ReqType: {number}, StatusFlag: 0x0"),
                             f"RPMB {name} REQUEST")

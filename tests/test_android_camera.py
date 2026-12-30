"""Exercise the camera profile and reports without stock files or hardware."""

import os
from pathlib import Path
import runpy
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HOST = ROOT / "camera/android-camera-host.sh"
REPORT = ROOT / "camera/android-camera-report.py"


class CameraNodesTest(unittest.TestCase):
    def nodes(self, stage, extra=""):
        return subprocess.run(
            ["sh", "-ec", 'repo=$1; . "$2"; camera_nodes "$3" "$4"',
             "sh", ROOT, HOST, stage, extra],
            capture_output=True, text=True, timeout=5,
        )

    def test_device_free_stage_ignores_hardware_requests(self):
        result = self.nodes("camera-services", "video100")
        self.assertEqual((result.returncode, result.stdout), (0, ""))

    def test_exact_unprotected_device_list(self):
        result = self.nodes("camera-list")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.splitlines(), [
            "dma_heap/system 1000 heap",
            "video100 1047 COMMON",
        ])

    def test_no_sensor_leader_or_extra_node_can_be_requested(self):
        for entry in ("video100", "video101", "video102", "media0", "video*", "video110", "caminfo", "dma_heap/camera-secure",
                      "../video100", "/dev/video101", "ion", "block/system_a"):
            with self.subTest(entry=entry):
                result = self.nodes("camera-list", entry)
                self.assertEqual(result.returncode, 2)


class CameraReportTest(unittest.TestCase):
    def report(self, output, cameras, provider=""):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "clients").mkdir()
            (directory / "output").write_text(output)
            (directory / "clients/cameras").write_text(cameras)
            (directory / "clients/provider.log").write_text(provider)
            return subprocess.check_output(
                [sys.executable, "-I", REPORT, directory,
                 "android.hardware.graphics.allocator.IAllocator/default",
                 "android.hardware.camera.provider.ICameraProvider/internal/0"],
                text=True, timeout=5,
            ).splitlines()

    def test_only_known_services_and_camera_metadata_are_printed(self):
        lines = self.report(
            "registered: android.hardware.camera.provider.ICameraProvider/internal/0\n"
            "registered: unexpected.service/identifier\n",
            "cameras: 2\nfront: 4000x3000\nrear: 4128x3096\n",
            "could not open /dev/caminfo; synthetic detail\n",
        )
        self.assertEqual(lines, [
            "registered: android.hardware.camera.provider.ICameraProvider/internal/0",
            "provider: caminfo mentioned",
            "cameras: 2",
            "front: 4000x3000",
            "rear: 4128x3096",
        ])

    def test_corrupt_or_partial_camera_report_is_rejected(self):
        for cameras in ("cameras: 2\nfront: 10x20\n",
                        "cameras: 1\nreport: private field\n",
                        "cameras: 1\nfront: 1x2\nextra\n",
                        "cameras: 1\nrear: 0x10\n"):
            with self.subTest(cameras=cameras):
                self.assertEqual(self.report("", cameras), [])


class CameraDiagnosticTest(unittest.TestCase):
    output = """camera root isolation: OK
registered: allocator
mapper: exit=0
provider: exit=139
camera services: check device-free result
"""
    provider = """[CommonDeviceNode:/dev/video100:ptr] failed to open. fd = -1 errno(2 No such file or directory)
[getSensorId:139] failed to communicate kernel
sensorPosition (0) -> sensorId (-1)
sensorPosition (1) -> sensorId (-1)
[onCreateBaseSensorAttribute:278] Undefined sensor -1
DEBUG signal 11 (SIGSEGV), code 1 (SEGV_MAPERR), fault addr --------
DEBUG /vendor/lib64/libcamera_metadata.so (add_camera_metadata_entry+436)
DEBUG /vendor/lib64/hw/camera.s5e8855.so (MetadataConstructor::construct(...)
"""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.stage = self.root / "camera-services"
        (self.stage / "clients").mkdir(parents=True)
        (self.stage / "output").write_text(self.output)
        self.log = self.stage / "clients/provider.log"
        self.log.write_text(self.provider)
        self.env = dict(os.environ, CAMERA_PROVIDER="/vendor/bin/hw/test-provider")

    def invoke(self, status=1):
        return subprocess.run(
            [sys.executable, "-I", REPORT, self.stage, "allocator", "provider", str(status)],
            env=self.env, capture_output=True, text=True, timeout=5,
        )

    def test_only_the_device_free_stage_can_accept_the_known_stop(self):
        result = self.invoke()
        self.assertEqual(result.returncode, 0)
        self.assertIn("provider not registered", result.stdout)
        self.assertNotIn("registered: provider", result.stdout)
        self.assertEqual(self.invoke(124).returncode, 124)
        self.stage = self.stage.rename(self.root / "camera-list")
        self.assertEqual(self.invoke().returncode, 1)

    def test_unrelated_signal_partial_evidence_or_failed_mapper_still_fails(self):
        for value in ("0x2f99", "0x00002f98"):
            self.log.write_text(self.provider.replace("--------", value))
            self.assertEqual(self.invoke().returncode, int(value == "0x2f99"))
        for line in self.provider.splitlines():
            with self.subTest(missing=line):
                self.log.write_text(self.provider.replace(line, ""))
                self.assertEqual(self.invoke().returncode, 1)
        self.log.write_text(self.provider)
        (self.stage / "output").write_text(self.output.replace("mapper: exit=0", "mapper: exit=1"))
        self.assertEqual(self.invoke().returncode, 1)

    def test_requested_stop_still_fails(self):
        (self.stage / "control").mkdir()
        (self.stage / "control/stop").touch()
        self.assertEqual(self.invoke().returncode, 1)

    fault = "71 --- SIGSEGV {si_signo=SIGSEGV, si_code=SEGV_MAPERR, si_addr=0x2f98} ---"
    trace = (
        '71 execve("/vendor/bin/hw/test-provider", [], 0x0) = 0',
        '71 openat(AT_FDCWD, "/vendor/lib64/hw/camera.s5e8855.so", O_RDONLY) = 3',
        '73 openat(AT_FDCWD, "/dev/video100", O_RDWR) = -1 ENOENT',
        '73 openat(AT_FDCWD, "/dev/video101", O_RDWR) = -1 ENOENT',
        fault,
        '71 connect(4, {sa_family=AF_UNIX, sun_path="/dev/socket/tombstoned_crash"}, 110) = -1 ENOENT',
        fault,
        '68 --- SIGTERM {si_signo=SIGTERM} ---',
    )
    short_log = """Failed to find BOTH DMA-HEAP and ION
[CommonDeviceNode:/dev/video100:ptr] failed to open
[getSensorId:139] failed to communicate kernel
Undefined sensor -1
Failed to do cal map conversion
Unable to update metadata entry
Fatal signal 11 (SIGSEGV)
failed to connect to tombstoned
"""

    def tablet_log(self, revision):
        # Reproduce the observed gaps without storing any raw provider text.
        log = self.provider + self.short_log.replace("Fatal signal 11 (SIGSEGV)\n", "")
        omitted = {
            "R06": ("MetadataConstructor",),
            "R07": ("DEBUG",),
            "R08": (),
            "R09/attempt1": ("libcamera_metadata", "MetadataConstructor", "cal map conversion"),
            "R09/attempt2": ("DEBUG signal",),
        }
        log += "m_getSupportedCameraIds got failed\n"
        return "".join(line for line in log.splitlines(True)
                       if not any(marker in line for marker in omitted[revision]))

    def test_tablet_service_reports(self):
        report = runpy.run_path(str(REPORT))
        for revision in ("R06", "R07", "R08", "R09/attempt1", "R09/attempt2"):
            with self.subTest(revision=revision):
                self.log.write_text(self.tablet_log(revision))
                (self.stage / "strace").write_text("\n".join(self.trace))
                target = self.root / revision
                target.mkdir(parents=True)
                subprocess.run([sys.executable, "-I", REPORT, "--diag", self.stage, target,
                                "allocator", "provider", "1"], env=self.env, check=True, timeout=5)
                gates = (target / "device-free.txt").read_text().strip()
                labels = (target / "client-provider.log").read_text().strip()
                trace = (target / "trace-filtered.txt").read_text()
                expected = gates
                if revision in ("R06", "R07"):
                    fixture = ROOT / "tests/data" / f"camera-services-{revision}.txt"
                    expected, expected_labels, trace = fixture.read_text().split("\n\n")
                    self.assertTrue(set(expected.splitlines()) <= set(gates.splitlines()))
                    self.assertEqual(labels, expected_labels)
                else:
                    missing = {
                        "R08": set(),
                        "R09/attempt1": {"log-metadata-entry", "log-metadata-constructor",
                                         "hint-calibration conversion failed"},
                        "R09/attempt2": {"log-signal", "hint-process terminated with SIGSEGV"},
                    }
                    self.assertEqual({row[:-3] for row in gates.splitlines() if row.endswith(": 0")},
                                     missing[revision])
                if base := os.environ.get("S10FE_CAMERA_REPORTS"):
                    kit, _, attempt = revision.partition("/")
                    source = Path(base) / f"tablet-{kit}-2026-12-30" / attempt / "services"
                    self.assertEqual(expected, (source / "device-free.txt").read_text().strip())
                    self.assertEqual(labels, (source / "client-provider.log").read_text().strip())
                    trace = (source / "trace-filtered.txt").read_text()
                checks = {name: bool(int(value)) for name, value in
                          (row.rsplit(": ", 1) for row in gates.splitlines())}
                events = []
                for row in trace.splitlines():
                    _, task, event = row.split(" ", 2)
                    events.append((task, event.removeprefix("provider ")))
                derived = report["trace_checks"](events, labels.splitlines())
                for key, value in derived.items():
                    if key in checks:
                        self.assertEqual(value, checks[key], key)
                self.assertEqual(self.invoke().returncode, 0)
                checks.update(derived)
                accept = report["device_free_stop"]
                self.assertTrue(accept(checks))
                for key in checks:
                    if key == "trace-present" or key.startswith(("log-", "hint-")):
                        continue
                    with self.subTest(disabled=key):
                        self.assertFalse(accept({**checks, key: False}), key)

    def test_incomplete_trace_with_partial_log_fails(self):
        self.log.write_text(self.tablet_log("R07"))
        self.assertEqual(self.invoke().returncode, 1)
        trace = self.stage / "strace"
        trace.write_text("\n".join(self.trace))
        self.assertEqual(self.invoke().returncode, 0)
        for old, new in (("2f98", "2f99"), ("71 ---", "72 ---"), ("ENOENT", "EACCES")):
            trace.write_text("\n".join(self.trace).replace(old, new, 1))
            self.assertEqual(self.invoke().returncode, 1)

    def test_traced_stop_without_android_stack_or_address(self):
        self.log.write_text(self.short_log)
        self.assertEqual(self.invoke().returncode, 1)
        (self.stage / "strace").write_text("\n".join(self.trace))
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("provider not registered", result.stdout)
        self.assertEqual(self.invoke(124).returncode, 124)
        (self.stage / "output").write_text(self.output + "registered: provider\n")
        self.assertEqual(self.invoke().returncode, 1)
        for line in self.output.splitlines():
            with self.subTest(missing=line):
                (self.stage / "output").write_text(self.output.replace(line, ""))
                self.assertEqual(self.invoke().returncode, 1)
        (self.stage / "output").write_text(self.output)
        self.stage = self.stage.rename(self.root / "camera-list")
        self.assertEqual(self.invoke().returncode, 1)

    def test_complete_trace_survives_provider_log_truncation(self):
        (self.stage / "strace").write_text("\n".join(self.trace))
        lines = self.tablet_log("R08").splitlines()
        for count in range(len(lines) + 1):
            with self.subTest(lines=count):
                self.log.write_text("\n".join(lines[:count]))
                self.assertEqual(self.invoke().returncode, 0)

    def test_truncated_log_does_not_override_trace_or_conflicts(self):
        trace = self.stage / "strace"
        original = "\n".join(self.trace)
        self.log.write_text(self.tablet_log("R09/attempt1"))
        for old, new in (("2f98", "2f99"), ("SIGSEGV", "SIGABRT"), ("71 ---", "72 ---")):
            with self.subTest(change=new):
                trace.write_text(original.replace(old, new, 1))
                self.assertEqual(self.invoke().returncode, 1)
        trace.write_text(original)
        for conflict in ("sensorPosition (0) -> sensorId (1)", "signal 11 (SIGSEGV), fault addr 0x2f99",
                         "[CommonDeviceNode:/dev/video100:ptr] failed to open errno(1 denied)",
                         "Fatal signal 6 (SIGABRT)"):
            with self.subTest(conflict=conflict):
                self.log.write_text(self.tablet_log("R09/attempt2") + conflict)
                self.assertEqual(self.invoke().returncode, 1)

    def test_incomplete_or_conflicting_trace_even_with_a_full_stack(self):
        self.log.write_text(self.provider + self.short_log)
        trace = self.stage / "strace"
        original = "\n".join(self.trace)
        trace.write_text(original)
        self.assertEqual(self.invoke().returncode, 0)
        for line in self.trace[:-1]:
            with self.subTest(missing=line):
                trace.write_text(original.replace(line, "", 1))
                self.assertEqual(self.invoke().returncode, 1)
        for old, new in (("2f98", "2f99"), ("MAPERR", "ACCERR"), ("SIGSEGV", "SIGBUS"),
                         ("71 ---", "72 ---"), ("71 connect", "72 connect"), ("73 openat", "71 openat"),
                         ("ENOENT", "EACCES"), ("video101", "video102"), ("68 ---", "71 ---")):
            with self.subTest(change=new):
                trace.write_text(original.replace(old, new, 1))
                self.assertEqual(self.invoke().returncode, 1)
        for first, second in ((2, 3), (3, 4), (4, 5), (5, 6)):
            lines = list(self.trace)
            lines[first], lines[second] = lines[second], lines[first]
            trace.write_text("\n".join(lines))
            self.assertEqual(self.invoke().returncode, 1)

    def test_diagnostic_reports_each_gate_without_the_raw_evidence(self):
        self.log.write_text(self.short_log + "hidden m_getSupportedCameraIds got failed\n")
        (self.stage / "strace").write_text("\n".join(self.trace) +
            '\n73 openat(AT_FDCWD, "/vendor/lib64/libsec2lsi_conversion.so", O_RDONLY) = 4\n'
            '73 openat(AT_FDCWD, "/efs/FactoryApp/hidden", O_RDONLY) = -1 ENOENT\n')
        target = self.root / "diag"
        target.mkdir()
        subprocess.run([sys.executable, "-I", REPORT, "--diag", self.stage, target,
                        "allocator", "provider", "1"], env=self.env, check=True, timeout=5)
        checks = (target / "device-free.txt").read_text().splitlines()
        for line in ("log-signal: 0", "log-metadata-constructor: 0", "workers-alive: 1",
                     "provider-fault: 1", "dump-after-fault: 1", "missing-nodes: 1"):
            self.assertIn(line, checks)
        self.assertTrue(all(line.endswith((": 0", ": 1")) for line in checks))
        self.assertIn("supported camera query failed", (target / "client-provider.log").read_text())
        self.assertIn("libsec2lsi_conversion.so OK", (target / "trace-filtered.txt").read_text())
        for file in target.iterdir():
            self.assertNotRegex(file.read_text(), "hidden|test-provider|ptr")

    def test_one_pass_diagnostic_has_no_unreviewed_text_or_payloads(self):
        (self.stage / "strace").write_text(
            '512 openat(AT_FDCWD, "/dev/video100", O_RDWR <unfinished ...>\n'
            '513 read(1, "hidden", 6) = 6\n'
            '513 writev(2, "hidden", 6) = 6\n'
            '512 <... openat resumed>) = -1 ENOENT (No such file or directory)\n'
            '513 openat(AT_FDCWD, "/dev/hidden", O_RDONLY) = 4\n'
            '512 connect(1, {sun_path="/dev/socket/logdw"}, 110) = 0\n'
            '512 ioctl(3, VIDIOC_G_EXT_CTRLS, {hidden}) = -1 EPERM (hidden)\n'
            '512 ioctl(0x3, 0xc0205647, 0xabcdef) = 0\n'
            '512 --- SIGSEGV {si_code=SEGV_MAPERR, si_addr=0x2f98} ---\n'
            '513 openat(AT_FDCWD, "/dev/ion", O_RDONLY) = 5\n'
        )
        for name in ("kmsg", "output", "services", "clients/allocator.log"):
            (self.stage / name).write_text("hidden\nFound 1 services:\n")
        target = self.root / "diag"
        target.mkdir()
        subprocess.run([sys.executable, "-I", REPORT, "--diag", self.stage, target,
                        "allocator", "provider", "1"], check=True, timeout=5)
        for file in target.iterdir():
            self.assertNotRegex(file.read_text(), "hidden|abcdef|512|513|read\\(|writev|ptr")
        trace = (target / "trace-filtered.txt").read_text()
        self.assertIn("openat /dev/video100 ENOENT", trace)
        self.assertIn("connect /dev/socket/logdw OK", trace)
        self.assertIn("ioctl VIDIOC_G_EXT_CTRLS EPERM", trace)
        self.assertIn("ioctl 0xc0205647 OK", trace)
        before = (target / "trace-before-signal.txt").read_text()
        self.assertIn("SIGSEGV SEGV_MAPERR at 0x2f98", before)
        self.assertNotIn("/dev/ion", before)
        self.assertIn("sensor query failed", (target / "client-provider.log").read_text())
        self.assertEqual((target / "services.txt").read_text(), "Found 1 services:\n")


@unittest.skipUnless(shutil.which("cc") and sys.platform == "linux", "needs Linux credentials and cc")
class CameraLoggerTest(unittest.TestCase):
    def test_logdw_uses_peer_uid_and_rejects_non_text_and_short_messages(self):
        # A local socket pair supplies real kernel credentials without a guest or root.
        source = r"""
#define main launcher
#define CAMERA_PROVIDER_UID provider_uid
#define CAMERA_ALLOCATOR_UID allocator_uid
#define CAMERA_LIST_UID 0
#define CAMERA_JPEG_GID 4
#define CAMERA_PROVIDER ""
#define CAMERA_ALLOCATOR ""
static unsigned provider_uid, allocator_uid;
#include "android-camera-exec.c"
#undef main
int main(int argc, char **argv)
{
    provider_uid = getuid() + (argc != 2);
    allocator_uid = getuid() + (argc != 3);
    receive_logs(atoi(argv[1]));
}
"""
        with tempfile.TemporaryDirectory() as temp:
            helper = Path(temp) / "logger"
            subprocess.run(["cc", "-I", ROOT / "camera", "-x", "c", "-", "-o", helper],
                           input=source, text=True, timeout=15, check=True)
            for args, expected in (([], (b"tag message\n", b"")), (["allocator"], (b"", b"tag message\n"))):
                with self.subTest(role=args):
                    sender, receiver = socket.socketpair(type=socket.SOCK_DGRAM)
                    with sender, receiver:
                        receiver.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
                        for record in (b"short", bytes(12) + b"bad", b"\x02" + bytes(11) + b"tag\0binary\0",
                                       bytes(12) + b"tag\0message\0"):
                            sender.send(record)
                        receiver.setblocking(False)
                        fd = receiver.fileno()
                        result = subprocess.run([helper, str(fd), *args], pass_fds=(fd,),
                                                capture_output=True, timeout=5)
                        self.assertEqual(result.returncode, 1)
                        self.assertIn(b"receive logdw:", result.stderr)
                        self.assertEqual((result.stdout, result.stderr.split(b"receive logdw:")[0]), expected)

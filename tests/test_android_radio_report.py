"""Exercise the radio crash record and the optional strace report."""

from contextlib import nullcontext
import errno
import fcntl
import socket
import time
import hashlib
import os
from pathlib import Path
import re
import runpy
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "modem/android-radio-report.py"


class AndroidRadioReportTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("cc"), "cc is not installed")
    def test_native_fault_keeps_signal_and_resolves_program_counter(self):
        with tempfile.TemporaryDirectory() as temp:
            temp = Path(temp)
            program, shim, raw = (temp / name for name in ("crash-test", "shim.so", "raw.log"))
            source = """
#include <sys/mman.h>
#include <sys/resource.h>
int main(void)
{
    struct rlimit zero = {0, 0};
    setrlimit(RLIMIT_CORE, &zero);
    volatile char *page = mmap(0, 4096, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    *page = 1;
    return 0;
}
"""
            subprocess.run(["cc", "-x", "c", "-", "-o", program],
                           input=source, text=True, check=True, timeout=15)
            subprocess.run(["cc", "-O2", "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared",
                            ROOT / "modem/android-radio-crash.c", "-o", shim],
                           check=True, timeout=15)
            with raw.open("wb") as error_log:
                status = subprocess.run(
                    [program], stderr=error_log,
                    env=dict(os.environ, LD_PRELOAD=str(shim), SINOPIA_RADIO_CRASH="1"),
                    timeout=5,
                )
            self.assertEqual(status.returncode, -signal.SIGSEGV)
            report = subprocess.check_output(
                [sys.executable, "-I", REPORT, temp / "missing", raw], text=True, timeout=5,
            )
            self.assertRegex(report, r"crash SIGSEGV fault=0x[0-9a-f]+ PC=0x[0-9a-f]+ \(crash-test\+0x")
            self.assertNotIn("SINOPIA_MAPS", report)
            self.assertNotIn(str(temp), report)

    def test_strace_reports_distinct_errors_and_last_calls_for_each_crash(self):
        with tempfile.TemporaryDirectory() as temp:
            temp = Path(temp)
            trace = temp / "strace"
            lines = ['401 execve("/vendor/bin/hw/rild", [""...], 0x0) = 0']
            lines.extend(f'401 openat(AT_FDCWD, "/number/{i}", O_RDONLY) = 8' for i in range(35))
            fake_identifier = "12345" * 3
            for error in ("EACCES", "ENOENT", "EPERM", "EACCES"):
                lines.append(f'401 openat(AT_FDCWD, "/efs/imei={fake_identifier}", O_RDONLY) = -1 {error}')
            lines.extend([
                '401 openat(AT_FDCWD, "/efs/last", O_RDONLY <unfinished ...>',
                '402 execve("/vendor/bin/secril_config_svc", [""...], 0x0) = 0',
                '401 <... openat resumed>) = 8',
                '401 --- SIGSEGV {si_signo=SIGSEGV, si_code=SEGV_MAPERR, si_addr=0x3fcb0e} ---',
                '401 --- SIGSEGV {si_signo=SIGSEGV, si_code=SI_TKILL, si_pid=401} ---',
                '401 +++ killed by SIGSEGV +++',
                '402 +++ killed by SIGABRT +++',
            ])
            trace.write_text("\n".join(lines) + "\n")
            report = subprocess.check_output(
                [sys.executable, "-I", REPORT, temp / "missing", temp / "empty", trace],
                text=True, timeout=5,
            )
            self.assertIn("strace rild pid=401 SIGSEGV fault=0x3fcb0e", report)
            self.assertIn("strace secril_config_svc pid=402 SIGABRT", report)
            calls, errors = report.split("last 30 non-trivial calls:\n", 1)[1].split(
                "  distinct ENOENT/EACCES/EPERM:\n", 1
            )
            self.assertEqual(len(calls.splitlines()), 30)
            self.assertNotIn('"/number/0"', calls)
            self.assertIn('"/efs/last"', calls)
            self.assertNotIn(fake_identifier, report)
            for error in ("EACCES", "ENOENT", "EPERM"):
                self.assertEqual(len(re.findall(rf"openat {error} .*\[redacted\]", errors)), 1)


# All PIDs, file descriptors, file contents and properties are synthetic.
NV_TRACE = """100 execve("/vendor/bin/hw/rild", [...], 0x0) = 0
111 writev(2</trial/clients/rild.log>, [...], 1) = 20
111 openat(AT_FDCWD</>, "/dev/mbin0", O_RDONLY) = 16</dev/mbin0>
111 read(16</dev/mbin0>, ""..., 4096) = 4096
111 close(16</dev/mbin0>) = 0
111 openat(AT_FDCWD, "/mnt/vendor/efs/.nv_state", O_RDONLY) = 16</mnt/vendor/efs/.nv_state>
111 +++ exited with 0 +++
88 openat(AT_FDCWD, "/trial/report/nv-request", O_WRONLY|O_CREAT|O_TRUNC, 0666) = 3</trial/report/nv-request>
"""


class RadioEvidenceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.radio = self.work / "radio"
        for folder in ("report", "clients", "control", "media"):
            (self.radio / folder).mkdir(parents=True)
        self.trace = self.radio / "strace"
        self.trace.write_text(NV_TRACE)
        self.image = self.radio / "media/radio.bin"
        table = bytearray(4096)
        struct.pack_into("<12sI4xI", table, 128, b"NV", 0, 0x100000)
        struct.pack_into("<12sI4xI", table, 160, b"OFFSET", 0x80000, 0x80000)
        self.image.write_bytes(table)
        self.digest = hashlib.sha256(table).hexdigest()
        self.module = runpy.run_path(str(REPORT))

    def test_interleaved_and_split_syscalls_and_fd_reuse(self):
        for trace in (NV_TRACE, NV_TRACE.replace(
                'O_RDONLY) = 16</dev/mbin0>', 'O_RDONLY <unfinished ...>\n111 <... openat resumed>) = 16</dev/mbin0>'
        ).replace(', ""..., 4096)', ',  <unfinished ...>\n112 close(6</etc/hosts>) = 0\n'
                                  '111 <... read resumed>""..., 4096)'
        ).replace('mbin0>) = 0', 'mbin0> <unfinished ...>\n111 <... close resumed>) = 0')):
            self.trace.write_text(trace)
            self.assertEqual(self.module["verify_nv"](self.radio, self.digest), self.module["verified"])

    def test_reject_ambiguous_failed_short_missing_or_unrelated_read(self):
        rows = NV_TRACE.splitlines(keepends=True)
        for trace in (*[NV_TRACE.replace(row, "") for row in rows if "exited" not in row],
                       NV_TRACE.replace("O_RDONLY", "O_RDWR"),
                       NV_TRACE.replace("16</dev/mbin0>", "-1 ENOENT", 1),
                       NV_TRACE.replace("111 read", "112 read"),
                       NV_TRACE.replace("read(16", "read(17"),
                       NV_TRACE.replace("16</dev/mbin0>", "16</other>"),
                       NV_TRACE.replace("4096)", "8192)"),
                       NV_TRACE.replace("= 4096", "= 4095"),
                       NV_TRACE.replace("= 4096", "= -1 EIO"),
                       NV_TRACE.replace("close(16", "close(17"),
                       NV_TRACE.replace(">) = 0", ">) = -1 EINTR"),
                       NV_TRACE.replace(rows[3], "111 lseek(16</dev/mbin0>, 1, SEEK_SET) = 1\n" + rows[3]),
                       NV_TRACE.replace(rows[3], "120 read(16</dev/mbin0>, <unfinished ...>\n" + rows[3]),
                       NV_TRACE.replace(rows[4], "120 close(16</dev/mbin0>) = 0\n" + rows[4]),
                       NV_TRACE.replace(rows[2], rows[2] * 2),
                       NV_TRACE.replace(rows[3], rows[3] * 2),
                       NV_TRACE.replace("111 writev", "100 writev"),
                       NV_TRACE.replace("exited with 0", "killed by SIGTERM"),
                       NV_TRACE.rstrip()):
            self.trace.write_text(trace)
            self.assertNotEqual(self.module["nv_trace"](self.trace), self.module["verified"], trace)

    def test_recheck_the_ram_image_and_its_table_even_after_successful_read(self):
        verify = self.module["verify_nv"]
        self.assertIn("image mismatch", verify(self.radio, "0" * 64))
        original = self.image.read_bytes()
        for index in (128, 148, 160, 172, 180, 480):
            data = bytearray(original)
            data[index] ^= 1
            self.image.write_bytes(data)
            self.assertIn("table mismatch", verify(self.radio, hashlib.sha256(data).hexdigest()))

    def test_host_only_answers_a_live_request_once(self):
        script = """
. "$1"
repo=$2 work=$PWD config=$PWD/radio radio_sha256=$3
watch_pid=$$ supervisor_pid=$$
answer_nv_request
"""
        def answer():
            return subprocess.check_output(
                ["sh", "-euc", script, "sh", ROOT / "modem/android-radio-host.sh", ROOT, self.digest],
                cwd=self.work, text=True, timeout=10,
            )

        self.assertEqual(answer(), "")
        (self.radio / "report/nv-request").touch()
        self.assertIn("verified", answer())
        self.assertTrue((self.radio / "control/nv-verified").exists())
        self.trace.write_text(NV_TRACE.replace("= 4096", "= 2"))
        self.assertEqual(answer(), "")
        (self.radio / "control/nv-verified").unlink()
        self.assertIn("denied", answer())
        self.assertTrue((self.radio / "control/nv-denied").exists())
        (self.radio / "control/nv-denied").unlink()
        (self.radio / "control/stop").touch()
        self.trace.write_text(NV_TRACE)
        answer()
        self.assertFalse((self.radio / "control/nv-verified").exists())

    def test_diagnostics_and_gate_failure_keep_only_known_fields(self):
        out = self.work / "out"
        out.mkdir()
        (self.radio / "output").write_text("NV gate closed, cbd was not started\nSECRET\n")
        (self.radio / "report/atfailure").write_text(
            "manager\nbinder services: 2\nradio services: 1\nandroid.hardware.radio.sim.IRadioSim/slot1\nSECRET\n"
        )
        (self.radio / "clients/rild.log").write_text("SECRET device open fails. fd is -1\n")
        with self.trace.open("a") as stream:
            stream.write('121 openat(AT_FDCWD, "/dev/tun", O_RDWR) = -1 ENOENT (SECRET)\n')
            stream.write('121 ioctl(38</dev/umts_boot0>, 0x6f27, SECRET) = 0\n')
            stream.write('121 connect(9<socket:[1]>, {sun_path="/dev/socket/property_service"}, 31) = 0\n')
            stream.write('121 +++ killed by SIGTERM +++\n')
        subprocess.run([sys.executable, "-IB", REPORT, "--diagnostics", self.work, out], check=True, timeout=5)
        self.assertEqual(len(list(out.iterdir())), 7)
        summary = "\n".join(f.read_text() for f in out.iterdir())
        for part in ("NV gate closed", "radio services: 1", "IRadioSim/slot1", "device open fails",
                     "requested=4096 returned=4096", "/dev/tun ENOENT",
                     "ioctl /dev/umts_boot0 ok", "connect property_service ok", "killed by SIGTERM"):
            self.assertIn(part, summary)
        self.assertNotIn("SECRET", summary)
        for point in ("failure", "stop"):
            report = subprocess.check_output([sys.executable, "-IB", REPORT, "--radio", self.radio, point],
                                             text=True, timeout=5)
            self.assertIn("binder services: 2", report)
            self.assertIn("IRadioSim/slot1", report)
        (self.radio / "report/atfailure").write_text("service list: failed\n")
        report = subprocess.check_output([sys.executable, "-IB", REPORT, "--radio", self.radio, "failure"],
                                         text=True, timeout=5)
        self.assertIn("radio services: unknown", report)

    def test_timing_does_not_change_the_nv_proof(self):
        def stamp(line):
            pid, call = line.split(" ", 1)
            return f"{pid} 1798600000.123456 {call} <0.001234>\n"
        text = "".join(map(stamp, NV_TRACE.splitlines()))
        text = text.replace('""..., 4096)', '<unfinished ...>\n111 1798600000.124690 <... read resumed>""..., 4096)')
        self.trace.write_text(text)
        self.assertEqual(self.module["verify_nv"](self.radio, self.digest), self.module["verified"])
        self.trace.write_text(text.replace("= 4096", "= 100"))
        self.assertNotEqual(self.module["verify_nv"](self.radio, self.digest), self.module["verified"])

    def test_channel_times_sizes_errors_efs_and_aliases(self):
        self.trace.write_text("""51 1234567890.010000 openat(AT_FDCWD, "/dev/umts_rfs0", O_RDWR) = 5</dev/umts_rfs0> <0.000100>
52 1234567890.010200 read(5</dev/umts_rfs0>,  <unfinished ...>
53 1234567890.010300 write(3</dev/umts_ipc0>, ""..., 70) = -1 EAGAIN (not ready) <0.000100>
52 1234567890.011123 <... read resumed>"SECRET"..., 1024) = 66 <0.000923>
52 1234567890.011500 writev(5</dev/umts_rfs0>, [{iov_base=""..., iov_len=8}, {iov_base=""..., iov_len=80}], 2) = 42 <0.000010>
52 1234567890.011600 read(5</dev/umts_rfs0>, "", 128) = 0 <0.000006>
52 1234567890.011700 openat(AT_FDCWD, "/efs/imei/mps_code.dat", O_RDONLY) = 16</mnt/vendor/efs/imei/mps_code.dat> <0.000020>
52 1234567890.011800 pwrite64(16</mnt/vendor/efs/nv_data.bin>, ""..., 30, 0) = 20 <0.000002>
52 1234567890.011900 openat(6</mnt/vendor/efs>, ".nv_state", O_RDWR|O_CREAT, 0600) = -1 EACCES (SECRET) <0.000010>
52 1234567890.012000 openat(AT_FDCWD, "/mnt/vendor/efs/SECRET", O_WRONLY) = 7</mnt/vendor/efs/SECRET> <0.000030>
52 1234567890.012200 write(7</mnt/vendor/efs/SECRET>, ""..., 32) = -1 EROFS (SECRET) <0.000050>
52 1234567890.012300 renameat(AT_FDCWD, "/mnt/vendor/efs/SECRET", AT_FDCWD, "/mnt/vendor/efs/nv_data.bin") = 0 <0.000002>
52 1234567890.012350 ppoll([{fd=5</dev/umts_rfs0>, events=POLLIN}], 1, NULL, NULL, 0) = 1 ([{fd=5</dev/umts_rfs0>, revents=POLLIN|POLLHUP}]) <0.000001>
52 1234567890.012400 write(7</dev/umts_boot0>, ""..., 4) = 4 <0.000002>
52 1234567890.012500 read(8</dev/umts_ipc1>, <unfinished ...>
""")
        (self.radio / "events").write_text("123000000 INIT_END\n123000100 iodev_open umts_rfs0\n"
                                           "gap\n136867965 CP_CRASH_EXIT\n")
        (self.radio / "reason").write_text("type=0 CP_ACT_CRASH text=empty\n")
        self.module["exchange_report"](self.radio, self.work)
        io = (self.work / "radio-io.txt").read_text()
        kernel = (self.work / "kernel-cpif.txt").read_text()
        for part in ("+0.200ms..+1.123ms umts_rfs0 read requested=1024 result=66",
                     "writev requested=88 result=42", "umts_ipc0 write requested=70 result=EAGAIN",
                     "umts_rfs0 read calls=2 positive=1 zero=1 bytes=66",
                     "umts_ipc1 read calls=1 positive=0 zero=0 bytes=0 errors=0 incomplete=1",
                     "umts_boot0 write calls=1 positive=1 zero=0 bytes=4",
                     "EFS/imei/mps_code.dat open|O_RDONLY result=ok",
                     "EFS/.nv_state open|O_RDWR|O_CREAT result=EACCES",
                     "EFS/nv_data.bin pwrite64 requested=30 result=20",
                     "EFS/other-1 write requested=32 result=EROFS",
                     "EFS/other-1 -> EFS/nv_data.bin renameat result=0"):
            self.assertIn(part, io)
        self.assertIn("last_positive_end=+1.123ms", io)
        self.assertIn("last_positive_end=none", io)
        self.assertNotIn("SECRET", io + kernel)
        self.assertIn("+13867.965ms CP_CRASH_EXIT", kernel)
        self.assertIn("CP_ACT_CRASH", kernel)
        self.assertIn("Ring gaps: 1", kernel)
        summary = list(self.module["trace_summary"](self.trace))
        self.assertIn("ppoll umts_rfs0 POLLIN x1", summary)
        self.assertIn("ppoll umts_rfs0 POLLHUP x1", summary)

    def test_kernel_allowlist_drops_hex_addresses_and_non_kernel_records(self):
        event = self.module["kernel_event"]
        prefix = b"6,211,9283877601,-,caller=T123;cpif: "
        self.assertEqual(event(prefix + b"shmem_init_comm: shmem: umts_rfs0 -> INIT_END -> s5338ap"),
                         (9283877601, "INIT_END"))
        self.assertEqual(event(prefix + b"iodev_open: umts_rfs0 (opened 1) by SECRET"),
                         (9283877601, "iodev_open umts_rfs0"))
        self.assertEqual(event(prefix + b"shmem_pr_sbdcplog: dump cp logs: size: 0x800000 base: 0x123"),
                         (9283877601, "boot log timer"))
        self.assertEqual(event(prefix + b"change_modem_state: s5338ap->state changed (ONLINE -> CRASH_EXIT)"),
                         (9283877601, "ONLINE -> CRASH_EXIT"))
        for raw in (prefix + b"shmem_pr_sbdcplog: 123abc: 0a 0b 0c 01 02 03",
                    prefix + b"unrelated: 0x1234", b"14,1,1,-;cpif: shmem_init_comm: INIT_END -> test",
                    b"6,1,1,-;other driver: INIT_END -> test"):
            self.assertIsNone(event(raw))

    def test_arm64_cass_allowlist_on_the_laptop(self):
        # Exercise the actual generated classic BPF for arm64, without
        # asking the laptop kernel to install a foreign architecture filter.
        import ctypes
        from types import SimpleNamespace
        instructions = []

        def inspect(option, value, arg, *rest):
            if option == 22:
                program = arg._obj
                data = ctypes.string_at(program.instructions, program.length * 8)
                instructions.extend(struct.iter_unpack("HBBI", data))
            return 0

        with patch("ctypes.CDLL", return_value=SimpleNamespace(prctl=inspect)), \
                patch("os.uname", return_value=SimpleNamespace(machine="aarch64")):
            self.module["cass_filter"](57)

        def allowed(nr, fd=57, arch=0xC00000B7):
            pc = 0
            while pc < len(instructions):
                op, yes, no, k = instructions[pc]
                pc += 1
                if op == 0x20:
                    accumulator = {0: nr, 4: arch, 16: fd}[k]
                elif op == 0x15:
                    pc += yes if accumulator == k else no
                else:
                    self.assertEqual(op, 0x06)
                    return k == 0x7fff0000
            self.fail("unterminated filter")

        self.assertEqual({nr for nr in range(512) if allowed(nr)}, {63, 73, 93, 94, 113, 139})
        self.assertFalse(allowed(63, 58))
        self.assertFalse(allowed(63, arch=0x40000028))

    def test_reader_filter_denies_writes_even_on_a_writable_test_descriptor(self):
        reader, peer = socket.socketpair()
        with reader, peer:
            fd = reader.fileno()
            peer.sendall(b"x")
            pid = os.fork()
            if pid == 0:
                try:
                    self.module["cass_filter"](fd)
                    if os.read(fd, 1) != b"x":
                        os._exit(2)
                    for operation in (lambda: os.write(fd, b"x"), lambda: os.writev(fd, [b"x"]),
                                      lambda: os.dup(fd), lambda: os.read(peer.fileno(), 0),
                                      lambda: os.open("/dev/null", os.O_RDWR),
                                      lambda: fcntl.ioctl(fd, 0x541B, bytearray(4))):
                        try:
                            operation()
                        except OSError as error:
                            if error.errno == errno.EPERM:
                                continue
                        os._exit(3)
                    os._exit(0)
                except BaseException:
                    os._exit(4)
            self.assertEqual(os.waitpid(pid, 0)[1], 0)

    def test_r14_metadata_does_not_determine_a_reply(self):
        # Both hypothetical streams match every published observation.
        # Neither is a recovered request. Never construct or send a reply.
        stamps = (1999875, 7001338, 12000673)
        header = self.module["cass_header"]
        record = self.module["cass_record"]
        path = self.radio / "media/cass.raw"

        def report(headers):
            data = bytearray(self.module["cass_size"])
            header.pack_into(data, 0, self.module["cass_done"], 1, 1)
            for i, words in enumerate(headers):
                packet = struct.pack("<5I", *words, 4) + bytes(4)
                start = header.size + i * self.module["cass_stride"]
                record.pack_into(data, start, stamps[i] + 2, len(packet))
                data[start + record.size:start + record.size + len(packet)] = packet
            path.write_bytes(data)
            return list(self.module["cass_report"](self.radio, [(1, "iodev_open umts_cass")], 2))

        numbered = report([(n, 0, 0, 0) for n in range(3)])
        different_commands = report([(0, 0, n, 0) for n in range(3)])
        self.assertEqual(numbered, different_commands)
        self.assertEqual(numbered, [
            "+1999.875ms umts_cass bytes=24 first binary",
            "+7001.338ms umts_cass bytes=24 different binary",
            "+12000.673ms umts_cass bytes=24 different binary",
        ])

    def test_cass_packets_stay_in_private_mapping(self):
        reader = self.module["cass_reader"]
        path = self.radio / "media/cass.raw"
        rx, tx = socket.socketpair(type=socket.SOCK_DGRAM)
        packets = (b"SECRET", b"SECRET", b"\0" * 2048)
        with rx, tx, patch.dict(reader.__wrapped__.__globals__, cp_reader_fd=lambda *_: rx.fileno()):
            rx.setblocking(False)
            with reader(self.radio) as result:
                for packet in packets:
                    tx.send(packet)
                deadline = time.monotonic() + 2
                while time.monotonic() < deadline:
                    data = path.read_bytes()
                    offset = self.module["cass_header"].size + 2 * self.module["cass_stride"]
                    if self.module["cass_record"].unpack_from(data, offset)[1]:
                        break
                    time.sleep(0.01)
            self.assertEqual(result, [self.module["cass_done"]])
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(path.read_bytes().count(b"SECRET"), 2)
        (self.radio / "events").write_text("1000 iodev_open umts_cass\n2000 INIT_END\n")
        out = self.work / "filtered"
        out.mkdir()
        self.module["diagnostics"](self.work, out)
        self.assertEqual(len(list(out.iterdir())), 7)
        lines = [row for row in (out / "radio-io.txt").read_text().splitlines() if "umts_cass" in row]
        self.assertEqual(len(lines), 3)
        for line, label in zip(lines, ("6 first text", "6 same text", "2048 different binary")):
            self.assertRegex(line, r"^[+-][\d.]+ms umts_cass bytes=" + label + "$")
        for file in out.iterdir():
            data = file.read_bytes()
            self.assertNotIn(b"SECRET", data)
            self.assertNotIn(hashlib.sha256(packets[0]).hexdigest().encode(), data)
        self.assertIn("anchor unavailable", "\n".join(self.module["cass_report"](self.radio, [], None)))

    def test_cass_reader_fails_closed_before_guest_and_rejects_regular_file(self):
        reader = self.module["cass_reader"]
        with self.assertRaises(OSError):
            self.module["cp_reader_fd"](self.image, self.image)
        with patch.dict(reader.__wrapped__.__globals__, cp_reader_fd=lambda *_: -1):
            with self.assertRaisesRegex(RuntimeError, "reader unavailable"):
                with reader(self.radio):
                    self.fail("reader was not ready")

    def test_cass_idle_shutdown_and_failure_never_start_an_active_peer(self):
        reader = self.module["cass_reader"]
        rx, tx = socket.socketpair(type=socket.SOCK_DGRAM)
        with rx, tx, patch.dict(reader.__wrapped__.__globals__, cp_reader_fd=lambda *_: rx.fileno()):
            with reader(self.radio) as result:
                pass
            self.assertEqual(result, [self.module["cass_done"]])
        rows = list(self.module["cass_report"](self.radio, [(1, "iodev_open umts_cass")], 2))
        self.assertEqual(rows, ["CASS no packets observed"])
        host = (ROOT / "modem/android-radio-host.sh").read_text()
        self.assertNotIn("cass", re.search(r"^cp_nodes=.*", host, re.M)[0])
        self.assertNotIn("cass.raw", host)
        self.assertNotIn("umts_cass", (ROOT / "modem/android-radio-guest.sh").read_text())

    def test_cass_open_flags_and_incomplete_capture(self):
        with patch("os.open", return_value=56) as call, patch("os.stat"), patch("os.fstat") as info, \
                patch("os.close"):
            info.return_value.st_mode = 0
            with self.assertRaises(OSError):
                self.module["cp_reader_fd"]("/dev/umts_cass", "/dev/umts_cass")
            self.assertEqual(call.call_args.args[1], os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC | os.O_NOFOLLOW)
        path = self.radio / "media/cass.raw"
        path.write_bytes(b"SECRET")
        report = self.module["cass_report"]
        self.assertEqual(list(report(self.radio, [], None)), ["CASS capture incomplete"])
        raw = bytearray(self.module["cass_size"])
        self.module["cass_header"].pack_into(raw, 0, self.module["cass_full"], 1, 20000)
        self.module["cass_record"].pack_into(raw, self.module["cass_header"].size, 24000, 5)
        path.write_bytes(raw)
        rows = list(report(self.radio, [(1000, "iodev_open umts_cass")], 3000))
        self.assertEqual(rows, ["CASS capture limit reached", "+2.000ms umts_cass bytes=5 first binary"])

    def test_closed_cass_notices_and_security_events_are_passive_and_filtered(self):
        event = self.module["kernel_event"]
        cases = {
            "cpif: cp_wdt_handler: s5338ap: CP_WDT occurred": "CP_WDT",
            "cpif: rx_demux: shmem: ERR! umts_cass is not opened": "umts_cass closed on RX",
            "cpif: io_dev_recv_skb_single_from_link_dev: umts_cass<-shmem: ERR! rx_demux fail (err -19)":
                "umts_cass demux failed",
            "cpif: pass_skb_to_demux: shmem: x<-cp: ERR! umts_cass->recv_skb fail (-19)":
                "umts_cass delivery failed",
            "cpif: iodev_open: umts_cass (opened 1) by SECRET": "iodev_open umts_cass",
            "[custos] data_path.c:custos_dispatch_data_msg:83: SECRET": "custos_dispatch_data_msg error",
            "[EXYNOS][PSP][ERROR] SECRET": "PSP error",
            "[CUSTOS] SECRET": "Custos firmware log",
        }
        for message, label in cases.items():
            self.assertEqual(event(b"3,1,42,-;" + message.encode()), (42, label))
            self.assertIsNone(event(b"14,1,42,-;" + message.encode()))
        (self.radio / "events").write_text("1 INIT_END\n10 umts_cass closed on RX\n11 umts_cass demux failed\n")
        (self.radio / "custos-ready").touch()
        (self.radio / "cass-present").touch()
        self.module["exchange_report"](self.radio, self.work)
        kernel = (self.work / "kernel-cpif.txt").read_text()
        self.assertIn("Host umts_cass node: present", kernel)
        self.assertIn("closed RX notices (rate limited): 1", kernel)
        self.assertNotIn("umts_cass", self.module["channels"])

    def test_oes_timeline_and_later_state_do_not_copy_private_text(self):
        (self.radio / "clients/rild.log").write_text(
            "12-30 04:42:36.998   135   135 D RILD2 : [TX] OES_CMD OES_DRK_CP_INFO EVENT SECRET\n"
            "04:42:36.999 RILD RX OES_CMD OES_CASS NOTI SECRET\n"
            "WriteEidFile(): error SECRET\n"
        )
        (self.radio / "after-stop").write_text("CRASH_EXIT\n")
        self.module["diagnostics"](self.work, self.work, "WDT_RESET")
        clients = (self.work / "clients.txt").read_text()
        self.assertIn("04:42:36.998 RILD2 TX OES_DRK_CP_INFO EVENT", clients)
        self.assertIn("04:42:36.999 RILD RX OES_CASS NOTI", clients)
        stages = (self.work / "stages.txt").read_text()
        self.assertIn("CP after stop CRASH_EXIT\nCP at diagnostics WDT_RESET", stages)
        report = subprocess.check_output(
            [sys.executable, "-IB", REPORT, "--radio", self.radio, "failure"], text=True, timeout=5,
        )
        self.assertNotIn("SECRET", report + clients)

    def test_thread_delta_and_eid_results_without_identifiers(self):
        (self.radio / "report/threads").write_text(
            "12 8921 S poll 4567\n16 8921 S poll 4567\n20 8921 t trace 4572\n"
            "16 1234 T SECRET 2\n16 9999 S binder 8\n"
        )
        self.trace.write_text(
            '51 openat(AT_FDCWD, "/efs/FactoryApp/eID", O_RDWR|O_CREAT|O_TRUNC, 0664) = 4\n'
            '51 write(4</mnt/vendor/efs/FactoryApp/eID>, "SECRET", 6) = 6\n'
            '51 fchownat(AT_FDCWD, "/efs/FactoryApp/eID", 1000, 1001, AT_SYMLINK_NOFOLLOW) = -1 EPERM\n'
        )
        self.module["diagnostics"](self.work, self.work)
        io = (self.work / "radio-io.txt").read_text()
        clients = (self.work / "clients.txt").read_text()
        self.assertIn("FactoryApp/eID write requested=6 result=6", io)
        self.assertIn("FactoryApp/eID fchownat result=EPERM", io)
        self.assertIn("thread-1 state=S wait=poll switch_delta=0", clients)
        self.assertIn("thread-1 state=t wait=trace switch_delta=5", clients)
        self.assertIn("thread-2 state=S wait=binder switch_delta=unknown", clients)
        self.assertNotRegex(io + clients, "SECRET|8921|4567|9999")

    def test_efs_relative_names_and_private_files(self):
        self.trace.write_text("""51 openat(AT_FDCWD, "/mnt/vendor/efs/DAK/sakeccert0.der", O_RDONLY) = 4
51 read(4</mnt/vendor/efs/DAK/sakeccert0.der>, "SECRET", 700) = 6
51 openat(3</efs/FactoryApp>, "eID", O_RDWR|O_CREAT) = -1 ENOENT
51 openat(AT_FDCWD, "/efs/DAK/extra.der", O_RDONLY) = -1 EACCES
51 openat(AT_FDCWD, "/efs/DAK/other12345678", O_RDONLY) = -1 EACCES
51 openat(AT_FDCWD, "/efs/DAK/../SECRET", O_RDONLY) = -1 EACCES
51 openat(AT_FDCWD, "/efs/DAK/SECRET", O_RDONLY) = 5
""")
        self.module["exchange_report"](self.radio, self.work)
        io = (self.work / "radio-io.txt").read_text()
        for item in ("DAK/sakeccert0.der read requested=700 result=6",
                     "FactoryApp/eID open|O_RDWR|O_CREAT result=ENOENT",
                     "DAK/extra.der open|O_RDONLY result=EACCES", "DAK/other[redacted]"):
            self.assertIn(item, io)
        self.assertNotIn("SECRET", io)
        self.assertNotIn("12345678", io)

    launch = b"6,1,1,-;[custos] main.c:custos_load_cp_app:730: custos_launch_msg size is 44"
    reply = b"6,2,2,-;[custos] mailbox.c:custos_mailbox_receive:221: Receive message, len = (8), status = (0)"
    done = b"6,3,3,-;[custos] main.c:custos_load_cp_app:755: launch message send & receive done"

    def test_custos_requires_ordered_kernel_evidence_and_checks_errors_after_done(self):
        error = b"3,4,4,-;[custos] main.c:custos_download_image_store:704: fail(-11) in imgloader_boot"
        for seq in ([self.done], [self.launch, self.done], [self.launch, self.reply, self.done, error],
                    [self.launch, self.reply.replace(b"(0)", b"(1)"), self.done],
                    [self.launch, self.reply.replace(b"(8)", b"(0)"), self.done],
                    [self.launch, self.reply.replace(b"6,", b"14,"), self.done],
                    [self.launch, self.reply, self.done, OSError(errno.EPIPE, "lost")]):
            with patch("os.read", side_effect=[*seq, BlockingIOError()]), self.assertRaises((RuntimeError, OSError)):
                self.module["verify_custos"](9)
        with patch("time.monotonic", side_effect=[0, 3]), self.assertRaises(RuntimeError):
            self.module["verify_custos"](9)

    def test_custos_once_per_boot_even_after_failed_confirmation(self):
        launch = self.module["load_custos"]
        for success in (True, False):
            root = self.work / str(success)
            (root / "run").mkdir(parents=True)
            loader = root / "sys/devices/virtual/misc/custos_iwc/loader"
            path = root / "sys/module/firmware_class/parameters/path"
            image = root / "vendor/firmware/cp_security_app.cpk"
            for file in (loader, image, path):
                file.parent.mkdir(parents=True)
            with self.assertRaisesRegex(RuntimeError, "loader"):
                launch(root)
            loader.touch()
            with self.assertRaisesRegex(RuntimeError, "cp_security_app"):
                launch(root)
            image.write_bytes(bytes(84832))
            path.write_text("/vendor/firmware\n")
            with self.assertRaisesRegex(RuntimeError, "AYH3"):
                launch(root)
            records = [self.launch, self.reply, self.done, BlockingIOError()] if success else [self.done]
            real_open = os.open

            def fake_kmsg(name, flags, *args):
                return real_open("/dev/null" if name == "/dev/kmsg" else name, flags, *args)

            with patch("hashlib.sha256") as sha, patch("os.open", new=fake_kmsg), \
                    patch("os.lseek") as seek, patch("os.read", side_effect=records):
                sha.return_value.hexdigest.return_value = "bb0a72647ecf91d62da6e9705187000543bc01dba6a4efd7f50f809252db34aa"
                if success:
                    launch(root)
                else:
                    with self.assertRaises(RuntimeError):
                        launch(root)
                seek.assert_called_once()
                self.assertEqual(seek.call_args.args[1:], (0, os.SEEK_END))
                self.assertEqual(loader.read_bytes(), b"1")
                loader.write_bytes(b"untouched")
                if success:
                    launch(root)
                else:
                    with self.assertRaisesRegex(RuntimeError, "cold boot"):
                        launch(root)
                self.assertEqual(loader.read_bytes(), b"untouched")

    def test_concurrent_shmem_drain_and_filtered_tail_on_watchdog(self):
        import queue
        import stat
        device = os.stat_result((stat.S_IFCHR, 0, 0, 0, 0, 0, 0, 0, 0, 0))
        state = self.work / "state"
        state.write_text("WDT_RESET")
        packets = queue.Queue(maxsize=2048)
        tail = (b"Device is rooted\r\n>>> IM SECRET\n  >>> IM SECRET\r"
                b"szError : SecuCh:TimeOut-R:03,C0000004,No:0xD9460003\n"
                b"12345678 name234567890\nbad\xffSECRET\n##").ljust(4096, b"\x00")
        def receive(fd, size):
            self.assertEqual((fd, size), (77, 0xE00))
            try:
                return packets.get(timeout=0.01)
            except queue.Empty:
                return b""
        def query(fd, request, buf, mutable):
            if request == 0x82046F55:
                return 0
            self.assertEqual((fd, request, mutable), (77, 0xC0286F52, True))
            self.assertEqual(buf, struct.pack("<32sII", b"SHMEM", 0, 0))
            size = 8 * 1024 * 1024
            struct.pack_into("<I", buf, 36, size)
            body = b"\x00" * (size - 4103) + b"SECRET\n" + tail
            for pos in range(0, size, 0xE00):
                packets.put(body[pos:pos + 0xE00], timeout=1)
            return 0
        with patch("os.open", return_value=77), patch("os.close"), patch("os.fstat", return_value=device), \
                patch("os.stat", return_value=device), patch("os.read", new=receive), \
                patch("fcntl.ioctl", side_effect=query) as ioctl:
            self.module["after_crash"](self.radio, state)
            self.assertEqual(ioctl.call_count, 2)
        self.module["diagnostics"](self.work, self.work)
        text = (self.work / "cp-log.txt").read_text()
        self.assertIn("Device is rooted", text)
        self.assertIn("szError : SecuCh:TimeOut-R:03,C0000004,No:0xD9460003", text)
        self.assertNotRegex(text, r"SECRET|[0-9]{8}|>>> IM")
        self.assertTrue(packets.empty())

    def test_shmem_short_read_never_exports_an_intermediate_packet(self):
        def query(fd, request, buf, mutable):
            struct.pack_into("<I", buf, 36, 8192)
            return 0
        packets = iter([b"SECRET"])
        with patch("os.read", new=lambda *_: next(packets, b"")), patch("fcntl.ioctl", side_effect=query):
            self.assertEqual(self.module["cp_log"](77), "Incomplete SHMEM read, tail discarded")

    def test_reason_uses_only_readonly_ioctl_and_discards_the_message(self):
        import stat
        device = os.stat_result((stat.S_IFCHR, 0, 0, 0, 0, 0, 0, 0, 0, 0))
        def query(fd, request, buf, mutable):
            self.assertEqual((fd, request, len(buf), mutable), (77, 0x82046f55, 516, True))
            struct.pack_into("<I", buf, 0, 11)
            buf[4:10] = b"SECRET"
            return 0
        with patch("os.open", return_value=77) as opened, patch("os.close") as closed, \
                patch("os.fstat", return_value=device), patch("os.stat", return_value=device), \
                patch("fcntl.ioctl", side_effect=query) as ioctl:
            with self.module["boot_device"]("mock") as fd:
                reason = self.module["crash_reason"](fd)
        self.assertEqual(reason, "type=11 CP_WDOG_CRASH text=present")
        self.assertEqual(opened.call_args.args[1] & os.O_ACCMODE, os.O_RDONLY)
        ioctl.assert_called_once()
        closed.assert_called_once_with(77)

    def test_observer_uses_new_records_only_and_only_queries_a_crash(self):
        state = self.work / "state"
        state.write_text("ONLINE\n")
        (self.radio / "events-end").touch()
        with patch("os.open", return_value=90), patch("os.close"), patch("os.lseek") as seek, \
                patch("os.read", side_effect=[OSError(errno.EPIPE, "gap"),
                      b"6,1,2,-;cpif: cmd_phone_start_handler: PHONE_START <- device",
                      BlockingIOError()]), patch("fcntl.ioctl") as ioctl:
            observe = self.module["observe_cp"]
            with patch.dict(observe.__globals__, cass_reader=lambda _: nullcontext([self.module["cass_done"]])):
                observe(self.radio, state)
        seek.assert_called_once_with(90, 0, os.SEEK_END)
        ioctl.assert_not_called()
        self.assertEqual((self.radio / "events").read_text(), "gap\n2 PHONE_START\n")
        self.assertIn("not queried", (self.radio / "reason").read_text())

    def test_missing_anchor_and_incomplete_capture_are_visible(self):
        (self.radio / "trace-limit").touch()
        self.module["exchange_report"](self.radio, self.work)
        io = (self.work / "radio-io.txt").read_text()
        self.assertIn("prefix counts only", io)
        self.assertIn("No clock match", io)
        self.assertIn("INIT_END not observed", (self.work / "kernel-cpif.txt").read_text())

    def test_post_boot_services_appear_even_when_thirty_seconds_is_not_reached(self):
        name = "vendor.samsung.hardware.radio.bridge.ISehRadioBridge/slot1"
        for point in (7, 12):
            (self.radio / f"report/at{point}").write_text(
                "vendor.cbd.boot_done: 1\nradio services: 1\n" + name + "\n"
            )
        report = subprocess.check_output(
            [sys.executable, "-IB", REPORT, "--radio", self.radio, "failure"], text=True, timeout=5,
        )
        self.assertIn("at7:", report)
        self.assertIn("at12:", report)
        self.assertEqual(report.count(name), 2)
        self.assertNotIn("at30:", report)

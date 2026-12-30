"""Exercise the Sinopia loader without a CP device or any real NV data."""

import errno
import hashlib
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "modem" / "sinopia-cpboot.c"
FAKE = ROOT / "tests" / "data" / "cpboot-fake.c"
CHUNK = 62 * 1024
ENTRY = struct.Struct("<12s5I")

# Offsets, lengths, ioctl words and exit codes here are expectations independent of cpif.h.
SYNTHETIC = (
    ("TOC", 0, 0x8000, 0x210),
    ("BOOT", 0x220, 0, 17),
    ("MAIN", 0x400, 0x10000, 2 * CHUNK + 7),
    ("VSS", 0x20420, 0xCA00000, CHUNK),
    ("NV", 0, 0x9300000, 11),
)
AYH3 = (
    ("TOC", 0, 0x8000, 0x410),
    ("BOOT", 0x420, 0, 0x6030),
    ("MAIN", 0x6460, 0x10000, 0x41DB890),
    ("VSS", 0x41E1D00, 0xCA00000, 0x4C10D4),
    ("NV", 0, 0x9300000, 0x100000),
)
AYH3_BYTES = 74_068_432
AYH3_SHA256 = "a96c57444e15017dec7a4214f171e09407fcc6c948dcfa16dccf1c3e6c6175fd"


def plan_lines(stages):
    return ["stage source offset destination length"] + [
        f"{name} {'nv' if name == 'NV' else 'radio'} {source:#010x} {dest:#010x} {size:#010x}"
        for name, source, dest, size in stages
    ]


def trace(result):
    return [line for line in result.stdout.splitlines() if line.startswith("driver ")]


def synthetic_inputs():
    radio = bytearray(SYNTHETIC[3][1] + SYNTHETIC[3][3])
    nv = bytearray(SYNTHETIC[4][3])
    for i, (name, source, dest, size) in enumerate(SYNTHETIC):
        ENTRY.pack_into(radio, i * ENTRY.size, name.encode(), source, dest | 0x40000000,
                        size, 0, len(SYNTHETIC) + 1 if i == 0 else i)
        if i == 0:
            continue
        data = nv if name == "NV" else radio
        for chunk, sent in enumerate(range(0, size, CHUNK)):
            data[source + sent] = 10 * i + chunk
            data[source + min(sent + CHUNK, size) - 1] = 100 + 10 * i + chunk
    ENTRY.pack_into(radio, len(SYNTHETIC) * ENTRY.size, b"OFFSET", 0, 0, 0, 0, 5)
    return radio, nv


def expected_boot(radio, nv):
    expected = [
        ("ioctl 00006f27 0", 5),
        ("ioctl 00006f19 0", 6),
        ("ioctl 40106f53 16 2 0 0 0", 7),
    ]
    for i, (name, source, dest, size) in enumerate(SYNTHETIC):
        data = nv if name == "NV" else radio
        for sent in range(0, size, CHUNK):
            length = min(CHUNK, size - sent)
            first = data[source + sent]
            last = data[source + sent + length - 1]
            expected.append((
                f"ioctl 401c6f40 28 {size} {dest + sent} {source} 0 {length} {first} {last}",
                8 + i,
            ))
    expected += [
        ("ioctl 40106f53 16 7 32768 528 0", 13),
        ("ioctl 40106f53 16 12 211812352 63488 0", 14),
        ("ioctl 40106f53 16 0 17 126983 0", 15),
        ("ioctl 40046f22 4 0", 16),
        ("write 4 900d", 17), ("poll 1 1 30000", 18), ("read 4", 19),
        ("write 4 9f00", 20), ("poll 1 1 30000", 21), ("read 4", 22),
        ("ioctl 00006f23 0", 23),
    ]
    return [f"driver {line}" for line, _ in expected], [code for _, code in expected]


@unittest.skipUnless(shutil.which("cc"), "cc is not installed")
class CpbootTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory(prefix="s10fe-cpboot-build-")
        cls.addClassCleanup(directory.cleanup)
        root = Path(directory.name)
        cls.loader = root / "sinopia-cpboot"
        cls.fake_loader = root / "fake-cpboot"
        cc = ["cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", str(SOURCE)]
        subprocess.run([*cc, "-o", cls.loader], check=True, timeout=30)
        subprocess.run([*cc, str(FAKE), "-Wl,--wrap=ioctl,--wrap=write,--wrap=poll,--wrap=read",
                        "-o", cls.fake_loader], check=True, timeout=30)

    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="s10fe-cpboot-test-")
        self.addCleanup(directory.cleanup)
        self.dir = Path(directory.name)
        self.radio = self.dir / "radio.bin"
        self.nv = self.dir / "nv.bin"
        self.radio_data, self.nv_data = synthetic_inputs()
        self.radio.write_bytes(self.radio_data)
        self.nv.write_bytes(self.nv_data)

    def run_loader(self, *args, fake=False, **settings):
        env = os.environ.copy()
        for key in ("CPBOOT_FAIL_AT", "CPBOOT_FAULT", "CPBOOT_STATE"):
            env.pop(key, None)
        env.update(settings)
        binary = self.fake_loader if fake else self.loader
        return subprocess.run([binary, *args], env=env, text=True, capture_output=True, timeout=10)

    def boot(self, **settings):
        return self.run_loader("boot", "/dev/null", self.radio, self.nv, fake=True, **settings)

    def test_check_and_dry_run_without_a_device(self):
        check = self.run_loader("check", self.radio, self.nv)
        self.assertEqual(check.returncode, 0, check.stderr)
        self.assertEqual(check.stdout.splitlines(), plan_lines(SYNTHETIC))
        dry = self.run_loader("boot", "-n", self.dir / "absent-device", self.radio, self.nv,
                              fake=True)
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertEqual(trace(dry), [])
        self.assertEqual(dry.stdout.splitlines()[6:], [
            "GET_CP_STATUS: require OFFLINE ioctl=0x6f27",
            "POWER_ON ioctl=0x6f19",
            "REQ_SECURITY REINIT ioctl=0x40106f53 mode=2 args=0x0,0x0,0",
            "LOAD_CP_IMAGE TOC ioctl=0x401c6f40 chunk=63488 last=528",
            "LOAD_CP_IMAGE BOOT ioctl=0x401c6f40 chunk=63488 last=17",
            "LOAD_CP_IMAGE MAIN ioctl=0x401c6f40 chunk=63488 last=7",
            "LOAD_CP_IMAGE VSS ioctl=0x401c6f40 chunk=63488 last=63488",
            "LOAD_CP_IMAGE NV ioctl=0x401c6f40 chunk=63488 last=11",
            "REQ_SECURITY TOC ioctl=0x40106f53 mode=7 args=0x8000,0x210,0",
            "REQ_SECURITY VSS ioctl=0x40106f53 mode=12 args=0xca00000,0xf800,0",
            "REQ_SECURITY BOOT ioctl=0x40106f53 mode=0 args=0x11,0x1f007,0",
            "START_CP_BOOTLOADER (normal) ioctl=0x40046f22",
            "BOOT_DONE write=0x900d poll=30000ms read=0xa00d",
            "FIN write=0x9f00 poll=30000ms read=0xaf00",
            "COMPLETE_NORMAL_BOOTUP ioctl=0x6f23",
        ])

    def test_rejects_bad_inputs_before_opening_the_device(self):
        mutations = (
            ("TOC entry count", 0, dict(count=5)),
            ("TOC entry count", 0, dict(count=17)),
            ("does not contain", 0, dict(size=511)),
            ("entry name or order", 1, dict(name=b"MAIN")),
            ("radio range outside", 1, dict(source=len(self.radio_data))),
            ("radio range outside", 1, dict(source=0xFFFFFFFE)),
            ("range outside CP", 2, dict(destination=0xCA00000 - CHUNK)),
            ("outside VSS", 3, dict(destination=0xD100000)),
            ("overlapping destinations", 1, dict(destination=0x8000)),
            ("overlapping radio ranges", 1, dict(source=0x200)),
            ("missing OFFSET", 5, dict(name=b"OTHER")),
            ("declared length", 4, dict(source=1)),
            ("unexpected data", 6, dict(name=b"EXTRA")),
            ("INFO range outside", 6, dict(name=b"INFO", source=len(self.radio_data), size=1)),
            ("INFO overlaps", 6, dict(name=b"INFO", source=0, size=1)),
        )
        for reason, index, change in mutations:
            with self.subTest(reason=reason, change=change):
                data = self.radio_data.copy()
                row = dict(zip(("name", "source", "destination", "size", "crc", "count"),
                               ENTRY.unpack_from(data, index * ENTRY.size)))
                row.update(change)
                ENTRY.pack_into(data, index * ENTRY.size, *row.values())
                self.radio.write_bytes(data)
                self.assert_rejected(reason, self.radio, self.nv)

        self.radio.write_bytes(self.radio_data[:511])
        self.assert_rejected("incomplete TOC", self.radio, self.nv)
        self.radio.write_bytes(self.radio_data[:-1])
        self.assert_rejected("radio range outside", self.radio, self.nv)
        self.radio.write_bytes(self.radio_data)
        missing = self.dir / "absent-nv"
        self.assert_rejected("cannot open a regular NV", self.radio, missing)
        self.assertFalse(missing.exists())
        for length in (0, len(self.nv_data) - 1, len(self.nv_data) + 1):
            with self.subTest(nv_length=length):
                self.nv.write_bytes(bytes(length))
                self.assert_rejected("declared length", self.radio, self.nv)

    def assert_rejected(self, reason, radio, nv):
        result = self.run_loader("boot", self.dir / "absent-device", radio, nv, fake=True)
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertIn(reason, result.stderr)
        self.assertNotIn("OPEN_BOOT_DEVICE", result.stderr)
        self.assertEqual(trace(result), [])

    def test_device_open_error(self):
        for path, error in ((self.dir / "absent-device", errno.ENOENT), (self.radio, errno.EINVAL)):
            with self.subTest(path=path):
                result = self.run_loader("boot", path, self.radio, self.nv, fake=True)
                self.assertEqual(result.returncode, 4)
                self.assertIn(f"OPEN_BOOT_DEVICE: failed errno={error}", result.stderr)
                self.assertEqual(trace(result), [])

    def test_status_matches_cpif_power(self):
        result = self.run_loader("status", "/dev/null", fake=True, CPBOOT_STATE="4")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["driver ioctl 00006f27 0", "status: 4"])

    def test_boot_call_sequence(self):
        result = self.boot()
        self.assertEqual(result.returncode, 0, result.stderr)
        expected, _ = expected_boot(self.radio_data, self.nv_data)
        self.assertEqual(trace(result), expected)
        self.assertIn("COMPLETE_NORMAL_BOOTUP: ok errno=0", result.stderr)
        self.assertEqual(self.radio.read_bytes(), self.radio_data)
        self.assertEqual(self.nv.read_bytes(), self.nv_data)

    def test_stops_on_every_driver_error(self):
        expected, codes = expected_boot(self.radio_data, self.nv_data)
        for index, code in enumerate(codes, 1):
            with self.subTest(call=index, exit_code=code):
                result = self.boot(CPBOOT_FAIL_AT=str(index))
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertEqual(trace(result), expected[:index])
                self.assertIn(f"failed errno={errno.EIO}", result.stderr)
                self.assertIn("The loader leaves the modem as it is", result.stderr)

    def test_reinit_may_answer_as_on_a_first_boot(self):
        expected, codes = expected_boot(self.radio_data, self.nv_data)
        result = self.boot(CPBOOT_FAIL_AT=str(codes.index(7) + 1), CPBOOT_FAULT="positive")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(trace(result), expected)
        self.assertIn("REQ_SECURITY REINIT: ok errno=0 result=11", result.stderr)

    def test_rejects_positive_security_status_and_bad_exchanges(self):
        expected, codes = expected_boot(self.radio_data, self.nv_data)
        errors = {
            7: [("other", 0)],
            13: [("positive", 0), ("other", 0)],
            14: [("positive", 0), ("other", 0)],
            15: [("positive", 0), ("other", 0)],
            17: [("short", errno.EIO)],
            18: [("timeout", errno.ETIMEDOUT), ("hangup", errno.EIO)],
            19: [("short", errno.EIO), ("wrong-ack", errno.EPROTO)],
            20: [("short", errno.EIO)],
            21: [("timeout", errno.ETIMEDOUT), ("hangup", errno.EIO)],
            22: [("short", errno.EIO), ("wrong-ack", errno.EPROTO)],
        }
        for index, code in enumerate(codes, 1):
            for fault, error in errors.get(code, []):
                with self.subTest(call=index, fault=fault):
                    result = self.boot(CPBOOT_FAIL_AT=str(index), CPBOOT_FAULT=fault)
                    self.assertEqual(result.returncode, code, result.stderr)
                    self.assertIn(f"failed errno={error} ", result.stderr)
                    self.assertEqual(trace(result), expected[:index])

    def test_nonoffline_status_stops_before_power_on(self):
        for state in ("3", "4", "5"):
            with self.subTest(state=state):
                result = self.boot(CPBOOT_STATE=state)
                self.assertEqual(result.returncode, 5, result.stderr)
                self.assertEqual(trace(result), ["driver ioctl 00006f27 0"])
                self.assertIn(f"failed errno={errno.EBUSY} result={state}", result.stderr)

    def test_ayh3_plan(self):
        package = Path(os.environ.get(
            "S10FE_CP_FIRMWARE_DIR", Path.home() / "scratch" / "work" / "s10fe-firmware-AYH3"
        ))
        image = next(package.rglob("modem.bin"), None)
        if image is None:
            compressed = next(package.rglob("modem.bin.lz4"), None)
            if compressed is None:
                archive = next(package.rglob("CP_*AYH3*.tar.md5"), None)
                if archive is None:
                    self.skipTest("AYH3 radio package is not available")
                if not shutil.which("lz4"):
                    self.skipTest("lz4 is not installed")
                compressed = self.dir / "modem.bin.lz4"
                with tarfile.open(archive, "r:") as bundle, compressed.open("wb") as target:
                    with bundle.extractfile("modem.bin.lz4") as source:
                        shutil.copyfileobj(source, target)
            if not shutil.which("lz4"):
                self.skipTest("lz4 is not installed")
            image = self.radio
            with image.open("wb") as target:
                subprocess.run(["lz4", "-dc", compressed], stdout=target, check=True, timeout=30)

        self.assertEqual(image.stat().st_size, AYH3_BYTES)
        with image.open("rb") as source:
            self.assertEqual(hashlib.file_digest(source, "sha256").hexdigest(), AYH3_SHA256)
        self.nv.write_bytes(bytes(AYH3[-1][-1]))
        result = self.run_loader("check", image, self.nv)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), plan_lines(AYH3))


if __name__ == "__main__":
    unittest.main()

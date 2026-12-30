"""Tests for tools/s10fe_img.py.

Tests that read the stock firmware look for it in $S10FE_FIRMWARE_DIR and are
skipped when the variable is not set.
"""

import contextlib
import hashlib
import io
import os
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import s10fe_img as tool  # noqa: E402

SPEC = ROOT / "tests" / "data" / "ramdisk.spec"
FIRMWARE_DIR = os.environ.get("S10FE_FIRMWARE_DIR")
STOCK_RAMDISK_SIZE = 2_889_647
LZ4_LEGACY_MAGIC = bytes.fromhex("02214c18")

needs_firmware = unittest.skipUnless(FIRMWARE_DIR, "S10FE_FIRMWARE_DIR is not set")


def needs_command(name):
    return unittest.skipUnless(shutil.which(name), f"{name} is not installed")


def run_tool(*args):
    """Run the command line in-process: (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = tool.main([str(arg) for arg in args])
        except SystemExit as exc:  # argparse
            code = exc.code
    return code, out.getvalue(), err.getvalue()


def fake_template(size=tool.INIT_BOOT_PARTITION_SIZE, **changes):
    """A synthetic init_boot image, with junk where the signatures live."""
    fields = {
        "kernel_size": 0, "ramdisk_size": 8, "os_version": 0x1E000198,
        "header_size": tool.BOOT_HEADER.size, "reserved": (0, 0, 0, 0),
        "header_version": 4, "cmdline": bytes(1536), "signature_size": 0,
    } | changes
    page = tool.BootHeader(**fields).pack().ljust(tool.PAGE_SIZE, b"\0")
    return (page + b"old data").ljust(size, b"\xaa")


def fake_vbmeta(flags=0):
    data = bytearray(b"AVB0" + bytes(range(200)) * 3)
    data[120:124] = flags.to_bytes(4, "big")
    return bytes(data)


class ToolTestCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="s10fe-img-test-")
        self.addCleanup(directory.cleanup)
        self.dir = Path(directory.name)

    def write(self, name, data):
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def assertSucceeds(self, *args):
        code, out, err = run_tool(*args)
        self.assertEqual((code, err), (0, ""))
        return out

    def assertRefuses(self, output, message, *args):
        """The command fails with `message` and leaves no new file behind."""
        before = sorted(self.dir.rglob("*"))
        code, _, err = run_tool(*args, "-o", output)
        self.assertNotEqual(code, 0)
        self.assertIn(message, err)
        self.assertEqual(sorted(self.dir.rglob("*")), before)

    def assertReportsDigest(self, out, path):
        data = path.read_bytes()
        self.assertIn(str(len(data)), out)
        self.assertIn(hashlib.sha256(data).hexdigest(), out)


class RamdiskTest(ToolTestCase):
    def build(self, name="ramdisk.lz4", *options):
        path = self.dir / name
        out = self.assertSucceeds("ramdisk", "--spec", SPEC, "-o", path, *options)
        self.assertReportsDigest(out, path)
        return path.read_bytes()

    def test_entries(self):
        entries = tool.read_cpio(self.build("ramdisk.cpio", "--compress", "none"))
        self.assertEqual(
            [(e.name, e.mode, e.uid, e.gid, e.rdev_major, e.rdev_minor) for e in entries],
            [
                ("dev", stat.S_IFDIR | 0o755, 0, 0, 0, 0),
                ("dev/null", stat.S_IFCHR | 0o666, 0, 0, 1, 3),
                ("dev/console", stat.S_IFCHR | 0o600, 0, 5, 5, 1),
                ("bin", stat.S_IFDIR | 0o755, 0, 0, 0, 0),
                ("bin/init", stat.S_IFLNK | 0o777, 0, 0, 0, 0),
                ("init", stat.S_IFREG | 0o750, 0, 2000, 0, 0),
            ],
        )
        self.assertEqual(entries[4].data, b"../init")
        self.assertEqual(entries[5].data, (SPEC.parent / "init").read_bytes())

    def test_default_is_legacy_lz4(self):
        packed = self.build()
        self.assertEqual(packed[:4], LZ4_LEGACY_MAGIC)
        unpacked = subprocess.run(
            ["lz4", "-dc"], input=packed, capture_output=True, check=True
        ).stdout
        self.assertEqual(unpacked, self.build("ramdisk.cpio", "--compress", "none"))

    @needs_command("cpio")
    def test_gnu_cpio_lists_it(self):
        listing = subprocess.run(
            ["cpio", "-itv", "--numeric-uid-gid"],
            input=self.build("ramdisk.cpio", "--compress", "none"),
            capture_output=True, check=True, env=os.environ | {"LC_ALL": "C", "TZ": "UTC"},
        ).stdout.decode()
        size = (SPEC.parent / "init").stat().st_size
        self.assertEqual(
            [" ".join(line.split()) for line in listing.splitlines()],
            [
                "drwxr-xr-x 2 0 0 0 Jan 1 1970 dev",
                "crw-rw-rw- 1 0 0 1, 3 Jan 1 1970 dev/null",
                "crw------- 1 0 5 5, 1 Jan 1 1970 dev/console",
                "drwxr-xr-x 2 0 0 0 Jan 1 1970 bin",
                "lrwxrwxrwx 1 0 0 7 Jan 1 1970 bin/init -> ../init",
                f"-rwxr-x--- 1 0 2000 {size} Jan 1 1970 init",
            ],
        )

    def test_reproducible(self):
        self.assertEqual(self.build("one.lz4"), self.build("two.lz4"))

    def test_build_files_can_be_reused_with_new_scripts_and_extra_entries(self):
        asset = tool.CpioEntry("app", stat.S_IFREG | 0o755, 0, 0, data=b"saved program")
        donor = self.write("old.img", tool.build_init_boot(
            fake_template(), tool.lz4_compress(tool.write_cpio([asset])),
        ))
        script = self.write("script", b"new script")
        spec = self.write("base.spec", b"file app build/app 0755 0 0\n")
        extra = self.write("extra.spec", f"file script {script} 0644 0 0\n".encode())
        output = self.dir / "new.cpio"
        self.assertSucceeds("ramdisk", "--spec", spec, "--extra-spec", extra,
                            "--reuse-build-from", donor, "--compress", "none", "-o", output)
        self.assertEqual([(entry.name, entry.data) for entry in tool.read_cpio(output.read_bytes())],
                         [("app", b"saved program"), ("script", b"new script")])

    def test_refuses_bad_descriptions(self):
        cases = {
            "unknown keyword": ("pipe fifo 0644 0 0", "line 2: unrecognised"),
            "missing field": ("dir a 0755 0", "line 2: unrecognised"),
            "extra field": ("dir a 0755 0 0 0", "line 2: unrecognised"),
            "bad mode": ("dir a 0799 0 0", "line 2: invalid mode"),
            "mode too large": ("dir a 100755 0 0", "line 2: invalid mode"),
            "bad uid": ("dir a 0755 -1 0", "line 2: invalid uid"),
            "bad device type": ("nod a 0600 0 0 x 1 3", "line 2: invalid device type"),
            "duplicate": ("dir a 0755 0 0\ndir a 0755 0 0", "line 3: duplicate name"),
            "missing parent": ("dir a/b 0755 0 0", "line 2: parent directory"),
            "late parent": ("dir a/b 0755 0 0\ndir a 0755 0 0", "line 2: parent directory"),
            "parent not a directory": (
                "slink a b 0777 0 0\ndir a/b 0755 0 0", "line 3: parent directory"),
            "missing source": ("file a nowhere 0644 0 0", "line 2: source file"),
            "absolute name": ("dir /a 0755 0 0", "line 2: invalid name"),
            "dot-dot name": ("dir a 0755 0 0\ndir a/../b 0755 0 0", "line 3: invalid name"),
            "unnormalised name": ("dir a/ 0755 0 0", "line 2: invalid name"),
            "reserved name": ("dir TRAILER!!! 0755 0 0", "line 2: invalid name"),
        }
        for title, (text, message) in cases.items():
            with self.subTest(title):
                spec = self.write("bad.spec", b"# comment\n" + text.encode())
                self.assertRefuses(self.dir / "out", message, "ramdisk", "--spec", spec)

    def test_reader_refuses_broken_archives(self):
        archive = self.build("ramdisk.cpio", "--compress", "none")
        for title, data in {
            "bad magic": b"070702" + archive[6:],
            "no trailer": archive[:tool.CPIO_HEADER.size],
            "trailing data": archive + b"junk",
        }.items():
            with self.subTest(title), self.assertRaises(tool.ImageError):
                tool.read_cpio(data)


class InitBootTest(ToolTestCase):
    def setUp(self):
        super().setUp()
        self.template = self.write("template.img", fake_template())
        self.output = self.dir / "init_boot.img"

    def test_from_spec(self):
        out = self.assertSucceeds(
            "init-boot", "--template", self.template, "--spec", SPEC, "-o", self.output)
        self.assertReportsDigest(out, self.output)
        ramdisk = self.dir / "ramdisk.lz4"
        self.assertSucceeds("ramdisk", "--spec", SPEC, "-o", ramdisk)
        packed = ramdisk.read_bytes()
        image = self.output.read_bytes()
        end = tool.PAGE_SIZE + len(packed)
        self.assertEqual(len(image), tool.INIT_BOOT_PARTITION_SIZE)
        self.assertEqual(image[tool.PAGE_SIZE:end], packed)
        self.assertFalse(any(image[end:]))
        header = tool.BootHeader.parse(image)
        self.assertEqual((header.os_version, header.ramdisk_size), (0x1E000198, len(packed)))

        again = self.dir / "again.img"
        self.assertSucceeds("init-boot", "--template", self.template,
                            "--ramdisk", ramdisk, "-o", again)
        self.assertEqual(again.read_bytes(), image)

    def test_refuses_bad_templates(self):
        for title, (data, message) in {
            "not a boot image": (fake_vbmeta(), "not an Android boot image"),
            "header version 3": (fake_template(header_version=3), "header version 3"),
            "with a kernel": (fake_template(kernel_size=1), "contains a kernel"),
            "partial image": (fake_template(size=8192), "partition size"),
        }.items():
            with self.subTest(title):
                template = self.write("bad.img", data)
                self.assertRefuses(self.output, message, "init-boot",
                                   "--template", template, "--spec", SPEC)

    def test_refuses_bad_ramdisks(self):
        room = tool.INIT_BOOT_PARTITION_SIZE - tool.PAGE_SIZE
        for title, (data, message) in {
            "unknown magic": (b"whatever", "legacy LZ4"),
            "lz4 frame format": (bytes.fromhex("04224d18") + bytes(16), "legacy LZ4"),
            "too large": (LZ4_LEGACY_MAGIC + bytes(room), "does not fit"),
            "corrupt": (LZ4_LEGACY_MAGIC + b"\x10\0\0\0" + b"\xff" * 16, "lz4"),
        }.items():
            with self.subTest(title):
                ramdisk = self.write("bad.lz4", data)
                self.assertRefuses(self.output, message, "init-boot",
                                   "--template", self.template, "--ramdisk", ramdisk)

    def test_needs_exactly_one_ramdisk_source(self):
        self.assertRefuses(self.output, "required", "init-boot", "--template", self.template)
        self.assertRefuses(self.output, "not allowed", "init-boot", "--template",
                           self.template, "--spec", SPEC, "--ramdisk", SPEC)


def fake_kernel(size=3 * tool.PAGE_SIZE + 5):
    """A synthetic arm64 Image: the magic in its place, junk elsewhere."""
    data = bytearray(index % 251 + 1 for index in range(size))
    offset = tool.ARM64_IMAGE_MAGIC_OFFSET
    data[offset:offset + len(tool.ARM64_IMAGE_MAGIC)] = tool.ARM64_IMAGE_MAGIC
    return bytes(data)


def fake_boot_template(**changes):
    return fake_template(tool.BOOT_PARTITION_SIZE,
                         **{"kernel_size": 8, "ramdisk_size": 0, "os_version": 0} | changes)


class BootTest(ToolTestCase):
    def test_kernel_behind_the_stock_header(self):
        template = self.write("stock/boot.img", fake_boot_template())
        kernel = fake_kernel()
        output = self.dir / "boot.img"
        code, out, _ = run_tool("boot", "--template", template,
                                "--kernel", self.write("Image", kernel), "-o", output)
        self.assertEqual(code, 0)
        image = output.read_bytes()
        header = tool.BootHeader.parse(image)
        self.assertEqual(len(image), tool.BOOT_PARTITION_SIZE)
        self.assertEqual((header.kernel_size, header.ramdisk_size), (len(kernel), 0))
        self.assertEqual(image[tool.PAGE_SIZE:tool.PAGE_SIZE + len(kernel)], kernel)
        self.assertFalse(any(image[tool.PAGE_SIZE + len(kernel):]))
        self.assertIn(hashlib.sha256(image).hexdigest(), out)
        extracted = subprocess.check_output(
            [sys.executable, "-IB", str(ROOT / "tools/s10fe_img.py"), "kernel", str(output)]
        )
        self.assertEqual(extracted, kernel)

    def test_refusals(self):
        kernel = self.write("Image", fake_kernel())
        cases = {
            "an init_boot image": (fake_template(), kernel),
            "a ramdisk in the template": (fake_boot_template(ramdisk_size=8), kernel),
            "a truncated template": (fake_boot_template()[:-1], kernel),
            "a compressed kernel": (fake_boot_template(),
                                    self.write("Image.gz", bytes.fromhex("1f8b") + bytes(100))),
            "a kernel too large": (fake_boot_template(),
                                   self.write("big", fake_kernel(tool.BOOT_PARTITION_SIZE))),
        }
        for index, (name, (template, image)) in enumerate(cases.items()):
            with self.subTest(name):
                output = self.dir / f"out{index}.img"
                code, _, err = run_tool("boot", "--template",
                                        self.write(f"t{index}/boot.img", template),
                                        "--kernel", image, "-o", output)
                self.assertEqual(code, 1)
                self.assertTrue(err.startswith("error: "))
                self.assertFalse(output.exists())


class VbmetaTest(ToolTestCase):
    def test_changes_one_byte_and_is_idempotent(self):
        stock = self.write("stock.img", fake_vbmeta())
        first, second = self.dir / "first.img", self.dir / "second.img"
        out = self.assertSucceeds("vbmeta-disable", stock, "-o", first)
        self.assertReportsDigest(out, first)
        self.assertEqual(first.read_bytes(), fake_vbmeta(flags=3))
        self.assertSucceeds("vbmeta-disable", first, "-o", second)
        self.assertEqual(second.read_bytes(), first.read_bytes())

    def test_refusals(self):
        for title, (data, message) in {
            "no magic": (b"\0" * 512, "not a vbmeta image"),
            "truncated": (b"AVB0" + bytes(100), "not a vbmeta image"),
            "flags 1": (fake_vbmeta(flags=1), "unexpected flags"),
            "flags 2": (fake_vbmeta(flags=2), "unexpected flags"),
            "high flags": (fake_vbmeta(flags=1 << 24), "unexpected flags"),
        }.items():
            with self.subTest(title):
                source = self.write("bad.img", data)
                self.assertRefuses(self.dir / "out.img", message, "vbmeta-disable", source)


class TarTest(ToolTestCase):
    def setUp(self):
        super().setUp()
        self.init_boot = self.write("in/init_boot.img", b"init_boot" * 1000)
        self.vbmeta = self.write("in/vbmeta.img", b"vbmeta" * 100)
        self.output = self.dir / "out.tar"

    def test_contents_and_reproducibility(self):
        out = self.assertSucceeds("tar", "-o", self.output, self.vbmeta, self.init_boot)
        self.assertReportsDigest(out, self.output)
        with tarfile.open(self.output, "r:") as archive:
            members = archive.getmembers()
            self.assertEqual([m.name for m in members], ["vbmeta.img", "init_boot.img"])
            for member, source in zip(members, (self.vbmeta, self.init_boot)):
                self.assertEqual(archive.extractfile(member).read(), source.read_bytes())
                self.assertEqual(
                    (member.type, member.mtime, member.uid, member.gid, member.mode,
                     member.uname, member.gname),
                    (tarfile.REGTYPE, 0, 0, 0, 0o644, "", ""))
        self.assertEqual(self.output.read_bytes()[257:265], b"ustar\x0000")

        os.utime(self.vbmeta, (1, 1))
        self.vbmeta.chmod(0o600)
        again = self.dir / "again.tar"
        self.assertSucceeds("tar", "-o", again, self.vbmeta, self.init_boot)
        self.assertEqual(again.read_bytes(), self.output.read_bytes())

    def test_other_names_need_allow(self):
        boot = self.write("in/boot.img", b"boot")
        self.assertRefuses(self.output, "--allow", "tar", boot)
        self.assertRefuses(self.output, "--allow", "tar", "--allow", "dtbo.img", boot)
        dtbo = self.write("in/dtbo.img", b"dtbo")
        self.assertSucceeds("tar", "--allow", "boot.img", "--allow", "dtbo.img",
                            "-o", self.output, boot, dtbo)

    def test_forbidden_names(self):
        for name in ("sboot.bin", "bootloader.img", "bl.img", "cm.bin", "modem.bin",
                     "param.bin", "up_param.bin", "efs.img", "sec_efs.img",
                     "GTS10FE_EUR_OPEN.pit", "my-pit.img", "SBOOT.BIN"):
            with self.subTest(name):
                image = self.write(f"in/{name}", b"data")
                self.assertRefuses(self.output, "must never be written",
                                   "tar", "--allow", name, image)

    def test_refuses_duplicates_and_empty_files(self):
        twin = self.write("other/vbmeta.img", b"other")
        self.assertRefuses(self.output, "duplicate", "tar", self.vbmeta, twin)
        empty = self.write("empty/vbmeta.img", b"")
        self.assertRefuses(self.output, "is empty", "tar", empty)


class CommonRulesTest(ToolTestCase):
    def commands(self):
        """Every writing command with valid arguments and one of its inputs."""
        template = self.write("template.img", fake_template())
        spec = self.write("copy.spec", b"dir dev 0755 0 0\n")
        vbmeta = self.write("vbmeta.img", fake_vbmeta())
        ramdisk = self.dir / "ramdisk.lz4"
        self.assertSucceeds("ramdisk", "--spec", spec, "-o", ramdisk)
        return [
            (("ramdisk", "--spec", spec), spec),
            (("init-boot", "--template", template, "--spec", spec), template),
            (("init-boot", "--template", template, "--ramdisk", ramdisk), ramdisk),
            (("vbmeta-disable", vbmeta), vbmeta),
            (("tar", vbmeta), vbmeta),
        ]

    def test_never_overwrites(self):
        commands = self.commands()
        existing = self.write("existing", b"keep me")
        dangling = self.dir / "dangling"
        dangling.symlink_to(self.dir / "nowhere")
        for args, source in commands:
            with self.subTest(args[0]):
                content = source.read_bytes()
                self.assertRefuses(existing, "already exists", *args)
                self.assertRefuses(dangling, "already exists", *args)
                self.assertRefuses(source, "is also an input", *args)
                self.assertEqual(existing.read_bytes(), b"keep me")
                self.assertEqual(source.read_bytes(), content)

    def test_failed_check_leaves_nothing(self):
        def reject(_):
            raise tool.ImageError("rejected")

        with self.assertRaisesRegex(tool.ImageError, "rejected"):
            tool.write_output(self.dir / "out", b"data", [], reject)
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_exit_status_of_the_program(self):
        result = subprocess.run(
            [sys.executable, "-B", tool.__file__, "info", self.dir / "missing"],
            capture_output=True, text=True)
        self.assertEqual((result.returncode, result.stdout), (1, ""))
        self.assertIn("missing", result.stderr)


class InfoTest(ToolTestCase):
    def test_vbmeta(self):
        self.assertIn("flags: 0 (verification enabled)",
                      self.assertSucceeds("info", self.write("a", fake_vbmeta())))
        self.assertIn("flags: 3 (HASHTREE_DISABLED + VERIFICATION_DISABLED)",
                      self.assertSucceeds("info", self.write("b", fake_vbmeta(flags=3))))

    def test_other(self):
        path = self.write("a", b"something else")
        out = self.assertSucceeds("info", path)
        self.assertIn("type: other", out)
        self.assertReportsDigest(out, path)
        self.assertIn("type: other", self.assertSucceeds(
            "info", self.write("b", fake_template(header_version=2))))

    def test_our_image_has_no_signatures(self):
        output = self.dir / "init_boot.img"
        template = self.write("template.img", fake_template())
        self.assertSucceeds("init-boot", "--template", template, "--spec", SPEC, "-o", output)
        out = self.assertSucceeds("info", output)
        for line in ("ramdisk compression: lz4-legacy", "Samsung signature: absent",
                     "AVB block: absent", "AVB footer: absent"):
            self.assertIn(line, out)


@needs_firmware
class StockFirmwareTest(ToolTestCase):
    def setUp(self):
        super().setUp()
        self.stock_init_boot = Path(FIRMWARE_DIR) / "init_boot.img"
        self.stock_vbmeta = Path(FIRMWARE_DIR) / "vbmeta.img"
        self.stock = self.stock_init_boot.read_bytes()
        self.ramdisk_end = tool.PAGE_SIZE + STOCK_RAMDISK_SIZE
        self.ramdisk = self.write(
            "stock.lz4", self.stock[tool.PAGE_SIZE:self.ramdisk_end])

    def rebuild(self):
        output = self.dir / "init_boot.img"
        self.assertSucceeds("init-boot", "--template", self.stock_init_boot,
                            "--ramdisk", self.ramdisk, "-o", output)
        return output

    def test_rebuild_matches_stock(self):
        image = self.rebuild().read_bytes()
        self.assertEqual(len(image), len(self.stock))
        self.assertEqual(len(image), 16_777_216)
        self.assertTrue(image[:self.ramdisk_end] == self.stock[:self.ramdisk_end])
        self.assertFalse(any(image[self.ramdisk_end:]))

    def test_refuses_damaged_ramdisks(self):
        stock = self.ramdisk.read_bytes()
        for title, data in {"truncated": stock[:-1], "trailing data": stock + b"junk"}.items():
            with self.subTest(title):
                damaged = self.write("damaged.lz4", data)
                self.assertRefuses(self.dir / "init_boot.img", "lz4 failed with status",
                                   "init-boot", "--template", self.stock_init_boot,
                                   "--ramdisk", damaged)

    @needs_command("mkbootimg")
    def test_rebuild_matches_mkbootimg(self):
        reference = self.dir / "ref.img"
        subprocess.run(
            ["mkbootimg", "--header_version", "4", "--os_version", "15.0.0",
             "--os_patch_level", "2025-08", "--ramdisk", self.ramdisk, "-o", reference],
            capture_output=True, check=True)
        expected = reference.read_bytes()
        self.assertEqual(len(expected), 2_895_872)
        self.assertTrue(self.rebuild().read_bytes()[:len(expected)] == expected)

    @needs_command("unpack_bootimg")
    def test_unpack_bootimg_reads_it(self):
        out = subprocess.run(
            ["unpack_bootimg", "--boot_img", self.rebuild(), "--out", self.dir / "unpacked"],
            capture_output=True, check=True, text=True).stdout
        self.assertIn("boot image header version: 4", out)
        self.assertIn(f"ramdisk size: {STOCK_RAMDISK_SIZE}", out)
        self.assertEqual((self.dir / "unpacked" / "ramdisk").read_bytes(),
                         self.ramdisk.read_bytes())

    def test_cpio_round_trip(self):
        entries = tool.read_cpio(tool.lz4_decompress(self.ramdisk.read_bytes()))
        self.assertEqual(tool.read_cpio(tool.write_cpio(entries)), entries)
        devices = {e.name: (e.rdev_major, e.rdev_minor)
                   for e in entries if stat.S_ISCHR(e.mode)}
        self.assertEqual(
            devices, {"dev/null": (1, 3), "dev/console": (5, 1), "dev/urandom": (1, 9)})
        init = next(e for e in entries if e.name == "init")
        self.assertEqual((init.mode, len(init.data)), (stat.S_IFREG | 0o750, 4_120_048))

    def test_info(self):
        out = self.assertSucceeds("info", self.stock_init_boot)
        for line in ("type: Android boot image, header version 4",
                     "os version: 15.0.0", "os patch level: 2025-08",
                     f"ramdisk size: {STOCK_RAMDISK_SIZE}",
                     "ramdisk compression: lz4-legacy",
                     "Samsung signature: SignerVer03 at offset 2895872",
                     "AVB block: at offset 2899968",
                     "AVB footer: at offset 16777152"):
            self.assertIn(line, out)
        self.assertReportsDigest(out, self.stock_init_boot)

    @needs_command("avbtool")
    def test_vbmeta(self):
        output = self.dir / "vbmeta.img"
        self.assertSucceeds("vbmeta-disable", self.stock_vbmeta, "-o", output)
        before, after = self.stock_vbmeta.read_bytes(), output.read_bytes()
        self.assertEqual(len(before), len(after))
        self.assertEqual(
            [(i, a, b) for i, (a, b) in enumerate(zip(before, after)) if a != b],
            [(123, 0, 3)])
        info = subprocess.run(["avbtool", "info_image", "--image", output],
                              capture_output=True, check=True, text=True).stdout
        self.assertRegex(info, r"(?m)^Flags:\s+3$")
        again = self.dir / "again.img"
        self.assertSucceeds("vbmeta-disable", output, "-o", again)
        self.assertEqual(again.read_bytes(), after)


if __name__ == "__main__":
    unittest.main()

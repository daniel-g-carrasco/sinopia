"""Known translations, static noise and a moving patch in private I420."""
import contextlib
import functools
import io
import os
from pathlib import Path
import random
import runpy
import shutil
import statistics
import subprocess
import tempfile
import unittest
from unittest.mock import patch

CAMERA = Path(__file__).resolve().parents[1] / "camera"
MODULE = runpy.run_path(str(CAMERA / "android-camera-merge.py"))
PNG = MODULE["PNG"]
W, H = 192, 128


def sample(i):
    rng = random.Random(100+i)
    dx, dy = [(0, 0), (7, -5), (-9, 8), (6, 3), (0, 2), (-4, -2), (10, 4), (3, 5)][i]
    luma = bytearray()
    for y in range(-dy, H-dy):
        for x in range(-dx, W-dx):
            value = 96 if x < 96 else 60 + ((x*13 ^ y*19) % 128)
            if 24+i*12 <= x < 36+i*12 and 24 <= y < 36:
                value = 220
            luma.append(value + rng.randint(-12, 12))
    return luma + bytes([110])*(W*H//4) + bytes([160])*(W*H//4)


def flat(data):
    return statistics.pstdev(data[y*W+x] for y in range(60, 110) for x in range(24, 80))


@unittest.skipUnless(shutil.which("cc"), "needs a C compiler")
class MergeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.binary = self.root / "merge"
        subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-O2", CAMERA/"android-camera-merge.c",
                        "-o", self.binary], timeout=15, check=True)
        self.merge = functools.partial(MODULE["merge"], binary=self.binary)
        self.first = self.image(0)
        self.image(1)

    def image(self, i):
        path = self.root / f"frame-{i+1:02}.i420"
        with path.open("xb") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(sample(i))
        return path

    def merged(self):
        with self.first.open("rb") as f, self.merge(f, W, H, os.getuid(), os.getgid()) as result:
            return result.read()

    def test_alignment_noise_motion(self):
        ref = self.first.read_bytes()
        for i in range(1, 8):
            if i > 1:
                self.image(i)
            if i+1 not in (2, 4, 8):
                continue
            data = self.merged()
            self.assertEqual(len(data), len(ref))
            self.assertEqual(data[W*H:], ref[W*H:])
            self.assertLess(flat(data), flat(ref)*1.1/(i+1)**0.5)
            # Known high-frequency background. Without registration, surviving
            # edges or a reference-only fallback both exceed this error bound.
            mse = statistics.mean((data[y*W+x] - 60 - ((x*13 ^ y*19) % 128))**2
                                  for y in range(48, 96) for x in range(110, 169))
            self.assertLess(mse, 65/(i+1))
            self.assertEqual(data[30*W+30], ref[30*W+30])
            self.assertLess(data[30*W+42], 110)

    def test_resident_merge_only_selected_range(self):
        self.image(2)
        (self.root/"ready").touch()
        second = self.root / "frame-02.i420"
        with second.open("rb") as f, self.merge(f, W, H, os.getuid(), os.getgid(), batch=(2, 2)) as result:
            data = result.read()
        self.assertLess(data[30*W+30], 110)
        self.assertEqual(data[30*W+42], sample(1)[30*W+42])
        with self.first.open("rb") as f, self.assertRaises(ValueError):
            with self.merge(f, W, H, os.getuid(), os.getgid(), batch=(2, 2)):
                pass

    @unittest.skipUnless(Path("/usr/bin/gst-launch-1.0").is_file(), "needs GStreamer")
    def test_session_burst_after_one_photo_prints_merged_path_and_durations(self):
        session = runpy.run_path(str(CAMERA / "android-camera-session.py"))
        # The real CLI requires root, disabled swap and /run. Substitute only
        # the local directories, synthetic client replies and native compiler.
        root = self.root / "trial"
        commands = root / "commands"
        commands.mkdir(parents=True)
        (commands/"shot-01").touch()
        (root/"output").symlink_to(self.root)
        (self.root/"ready").touch()
        info = self.root / "frame.info"
        info.write_text(f"rear 90 {W}x{H}\n")
        info.chmod(0o600)
        self.image(2)
        for i in range(1,4):
            path = self.root / f"result-{i:02}"
            path.write_text(f"capture result: frame={i} exposure_ns=5000000 ISO=320 duration_ns=40000000 "
                            f"AE=2 AF=5 AWB=2 NR=1 edge=2 timestamp_ns={100000000*i} EV_steps=-10\n")
            path.chmod(0o600)

        def publish(args, transform):
            uid, source, angle, name = args
            self.assertEqual(Path(source).name, "frame-02.i420")
            directory = os.open(self.root, os.O_DIRECTORY)
            self.addCleanup(os.close, directory)
            with open(source, "rb") as f:
                PNG["publish"](directory, int(uid), name, f, angle, transform=transform)
            print(self.root/name)

        with patch.dict(session["PNG"], runtime_directory=lambda uid: self.root, main=publish), \
             patch.dict(session["MERGE"], check_merge=lambda angle: None, merge=self.merge), \
             contextlib.redirect_stdout(io.StringIO()) as reply:
            session["burst"](root, root, 8, 2, str(os.getuid()), "270", "group.png")
            with self.assertRaises(FileExistsError):
                session["burst"](root, root, 8, 2, str(os.getuid()), "270", "group.png")
        self.assertTrue((commands/"burst-02-2").exists())
        self.assertFalse((commands/"burst-04-2").exists())
        self.assertEqual((self.root/"group.png").stat().st_mode & 0o777, 0o600)
        for key in ("request_ms=", "merge_png_ms=", "total_ms=", "group.png"):
            self.assertIn(key, reply.getvalue())

    def test_require_complete_private_burst(self):
        extra = self.image(3)
        with self.assertRaises(ValueError):
            self.merged()
        self.image(2)
        extra.chmod(0o644)
        with self.assertRaises(ValueError):
            self.merged()
        extra.chmod(0o600)
        (self.root/"ready").touch()
        with self.assertRaises(ValueError):
            self.merged()

    @unittest.skipUnless(Path("/usr/bin/gst-launch-1.0").is_file(), "needs GStreamer")
    def test_merged_png_uses_orientation_and_exclusive_creation(self):
        info = self.root/"frame.info"
        info.write_text(f"rear 90 {W}x{H}\n")
        info.chmod(0o600)
        directory = os.open(self.root, os.O_DIRECTORY)
        self.addCleanup(os.close, directory)
        with self.first.open("rb") as f:
            args = (directory, os.getuid(), "output.png", f, "0", False, self.merge)
            PNG["publish"](*args)
            with self.assertRaises(FileExistsError):
                PNG["publish"](*args)
        path = self.root/"output.png"
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(path.read_bytes()[16:24], H.to_bytes(4,"big") + W.to_bytes(4,"big"))

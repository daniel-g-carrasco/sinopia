"""Private PNG conversion, with synthetic samples and no display."""
import io
import os
import struct
from pathlib import Path
import runpy
import stat
import subprocess
import tempfile
import unittest

PNG = runpy.run_path(str(Path(__file__).resolve().parents[1] / "camera/android-camera-png.py"))


class CameraPngTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.directory = os.open(self.root, os.O_DIRECTORY)
        self.addCleanup(os.close, self.directory)
        self.source = (self.root / "source").open("w+b")
        self.addCleanup(self.source.close)
        os.fchmod(self.source.fileno(), 0o600)
        self.source.write(bytes(range(18)))
        self.source.seek(0)

    def publish(self, name="local.png", size="6x2"):
        self.source.seek(0)
        PNG["publish"](self.directory, os.getuid(), name, self.source, size)

    def write_info(self, value):
        info = self.root / "frame.info"
        info.write_text(value + "\n")
        info.chmod(0o600)
        return info

    def test_clockwise_device_angles_and_front_mirror_validation(self):
        source = Path(self.source.name)
        for metadata, rotations in (("rear 90", [90, 180, 270, 0]),
                                    ("front 270", [270, 180, 90, 0]),
                                    ("front 90", [90, 0, 270, 180])):
            self.write_info(metadata + " 6x2")
            for device, rotation in zip(("0", "90", "180", "270"), rotations):
                self.assertEqual(PNG["layout"](source, device, False), (6, 2, rotation))
        self.write_info("rear 90 6x2")
        for angle, mirror in (("0", True), ("6x2", True), ("45", False), ("360", False)):
            with self.assertRaises(ValueError):
                PNG["layout"](source, angle, mirror)
        for bad in ("front 99 6x2", "front 270 3x4", "front 90 6x2 extra", "side 90 6x2"):
            self.write_info(bad)
            with self.assertRaises(ValueError):
                PNG["layout"](source, "0", False)
        self.write_info("front 270 6x2").chmod(0o644)
        with self.assertRaises(ValueError):
            PNG["layout"](source, "90", True)

    @unittest.skipUnless(Path("/usr/bin/gst-launch-1.0").is_file(), "needs GStreamer")
    def test_png_corner_order_after_rotation_then_mirror(self):
        # Four constant grey quadrants. RGB rows are aligned in both orientations.
        self.source.seek(0)
        self.source.write(bytes([32]*4 + [96]*4)*2 + bytes([160]*4 + [224]*4)*2 + bytes([128]*16))
        for index, (camera, device, mirror, order) in enumerate((
                ("rear 90", "0", False, [2, 0, 3, 1]),
                ("front 270", "0", False, [1, 3, 0, 2]),
                ("front 270", "0", True, [3, 1, 2, 0]),
                ("front 270", "90", False, [3, 2, 1, 0]),
                ("rear 90", "270", False, [0, 1, 2, 3]))):
            self.write_info(camera + " 8x4")
            self.source.seek(0)
            name = f"case{index}.png"
            PNG["publish"](self.directory, os.getuid(), name, self.source, device, mirror)
            png = (self.root / name).read_bytes()
            width = int.from_bytes(png[16:20], "big")
            self.assertEqual(width, 4 if index < 3 else 8)
            rgb = subprocess.run(["/usr/bin/gst-launch-1.0", "-q", "fdsrc", "!", "pngdec", "!",
                                  "videoconvert", "!", "video/x-raw,format=RGB", "!", "fdsink"],
                                 input=png, capture_output=True, timeout=10, check=True).stdout
            corners = [rgb[x*3] for x in (0, width-1, -width, -1)]
            self.assertEqual([sorted(corners).index(value) for value in corners], order)

    @unittest.skipUnless(Path("/usr/bin/gst-launch-1.0").is_file(), "needs GStreamer")
    def test_private_jpeg_decoded_once_and_uniform_luma_rejected(self):
        report = Path(__file__).resolve().parents[1] / "camera/android-camera-report.py"
        modules = runpy.run_path(str(report))
        for mode, rc in (("uniform", 42), ("contrast", 0)):
            stage = self.root / mode
            clients = stage / "clients"
            clients.mkdir(parents=True)
            private = stage / "output"
            private.mkdir(mode=0o700)
            source = self.root / "source"
            with source.open("wb") as file:
                file.write(bytes([32]*8 + [32 if rc else 160]*8)*16 + bytes([128]*128))
            with source.open("rb") as file:
                command = ["/usr/bin/gst-launch-1.0", "-q", PNG["plugins"]("jpeg", "rawparse"),
                           "fdsrc", "!", "rawvideoparse", "format=i420", "width=16", "height=16",
                           "!", "jpegenc", "!", "fdsink"]
                image = PNG["pipeline"](file, os.getuid(), os.getgid(), command)
            frame = private / "frame.jpg"
            frame.write_bytes(image)
            frame.chmod(0o600)
            log = clients / "frame.log"
            (stage / "selection").write_text("13/jpeg/still/full/rear")
            log.write_text("JPEG rotation requested=0\n"
                           "capture result: frame=7 exposure_ns=50000000 ISO=765 duration_ns=50056000 "
                           "AE=2 AF=4 AWB=2 NR=2 edge=2 timestamp_ns=17018165110032\n"
                           f"JPEG 16x16 bytes={len(image)}\n")
            result = subprocess.run(["python3", "-I", report, "--frame", log, private],
                                    text=True, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, rc, result.stderr)
            if rc:
                self.assertIn("zero JPEG luma variance", result.stdout)
            else:
                self.assertIn("variance=", result.stdout)
                self.assertEqual(modules["frame_metrics"](log, private), result.stdout.strip())
                # Resident sessions number every JPEG, even when the device angle is nonzero.
                live = stage / "live"
                (live / "clients").mkdir(parents=True)
                (live / "selection").write_text("13/live/jpeg/still/full/rear")
                session_log = live / "clients/frame.log"
                rows = log.read_text().splitlines()
                session_log.write_text("\n".join([*rows, rows[1].replace("frame=7", "frame=8").replace(
                    "17018165110032", "17019165110032"), rows[2], "session complete count=2"]))
                for i in (1, 2):
                    dest = private / f"frame-{i:02}.jpg"
                    dest.write_bytes(image)
                    dest.chmod(0o600)
                saved = modules["frame_metrics"](session_log, private, decode=True)
                self.assertEqual(saved, result.stdout.strip() + "\n" + result.stdout.strip())
                self.assertEqual(modules["frame_metrics"](session_log, private), saved)
            self.assertEqual(frame.read_bytes(), image)

    def test_jpeg_failure_class_only_and_duplicate_summary_rejected(self):
        report = runpy.run_path(str(Path(__file__).resolve().parents[1] / "camera/android-camera-report.py"))
        stage = self.root / "camera-frame"
        clients = stage / "clients"
        clients.mkdir(parents=True)
        frame = self.root / "frame.jpg"
        frame.write_bytes(b"hidden")
        frame.chmod(0o600)
        log = clients / "frame.log"
        row = "JPEG 16x16 bytes=6\n"
        log.write_text("JPEG rotation requested=0\n" + row*2)
        self.assertIsNone(report["frame_metrics"](log, self.root))
        log.write_text("JPEG rotation requested=0\n" + row)
        with self.assertRaises(SystemExit):
            report["frame_metrics"](log, self.root, decode=True)
        dest = self.root / "reports"
        dest.mkdir()
        report["diagnostics"](stage, dest, [], 1)
        self.assertEqual((dest/"client-frame.log").read_text().splitlines(),
                         ["JPEG rotation requested=0", "JPEG payload saved", "JPEG layout or decoded size rejected"])

    def test_hal_jpeg_orientation_in_pixels_or_exif_once(self):
        def layout(width, height, rotation, tag=None, late=False):
            data = b"\xff\xd8"
            if tag is not None:
                exif = b"Exif\0\0II" + struct.pack("<HIHHHIH", 42, 8, 1, 0x112, 3, 1, tag) + bytes(6)
                data += b"\xff\xe1" + struct.pack(">H", len(exif) + 2) + exif
            sof = b"\xff\xc0" + struct.pack(">HBHH", 7, 8, height, width)
            data = (data[:2] + sof + data[2:] if late else data + sof) + b"\xff\xda"
            return PNG["jpeg_layout"](io.BytesIO(data), 4128, 3096, rotation)
        for degrees, tag in ((0, 1), (90, 6), (180, 3), (270, 8)):
            self.assertEqual(layout(4128, 3096, degrees, tag), (4128, 3096))
        self.assertEqual(layout(3096, 4128, 90), (3096, 4128))
        self.assertEqual(layout(4128, 3096, 90, 6, True), (4128, 3096))
        for args in ((3096, 4128, 90, 6, True), (3096, 4128, 90, 6), (4128, 3096, 90), (4128, 3096, 0, 8), (1, 2, 180)):
            with self.assertRaises(ValueError):
                layout(*args)

    def test_require_private_input_and_destination(self):
        for size in ("3x4", "4x4", "6x2x", "9998x9998"):
            with self.assertRaises(ValueError):
                self.publish(size=size)
        for name in ("/bad.png", "../bad.png", "hidden.jpg", ".hidden.png", "a.png\n"):
            with self.assertRaises(ValueError):
                self.publish(name=name)
        self.root.chmod(0o755)
        with self.assertRaises(ValueError):
            self.publish()
        self.root.chmod(0o700)
        os.fchmod(self.source.fileno(), 0o644)
        with self.assertRaises(ValueError):
            self.publish()
        with self.assertRaises(ValueError):
            PNG["main"](["1000", self.source.name, "6x2", "local.png"])
        self.assertEqual(list(self.root.iterdir()), [Path(self.source.name)])

    @unittest.skipUnless(Path("/usr/bin/gst-launch-1.0").is_file(), "needs GStreamer")
    def test_tightly_packed_rows_private_png_and_no_overwrite(self):
        self.publish()
        output = self.root / "local.png"
        png = output.read_bytes()
        self.assertEqual(png[16:24], b"\0\0\0\6\0\0\0\2")
        self.assertEqual(stat.S_IMODE(output.stat().st_mode), 0o600)
        self.assertEqual(output.stat().st_uid, os.getuid())
        link = self.root / "link.png"
        link.symlink_to(output)
        for target in (output, link):
            with self.assertRaises(FileExistsError):
                self.publish(name=target.name)
        self.assertEqual(output.read_bytes(), png)

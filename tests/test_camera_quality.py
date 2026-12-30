"""Reproducible highlight, photo and stream checks with synthetic data only."""
from functools import partial
import io
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import tempfile
import threading
import unittest

TESTS = Path(__file__).resolve().parent
CAMERA = TESTS.parent / "camera"
SERVICE = runpy.run_path(str(CAMERA / "android-camera-service.py"))
MERGE = SERVICE["MERGE"]
PNG = SERVICE["PNG"]
REPORT = SERVICE["CONTROL"]["REPORT"]
LIMITS = SERVICE["PROFILE"]


def compile_c(path, source, flags=()):
    subprocess.run(["cc", "-O3", "-Wall", "-Wextra", "-Werror", "-I", CAMERA, *flags, "-x", "c",
                    "-", "-lm", "-o", path], input=source, text=True, check=True, timeout=20)


def private(path, data):
    path.write_bytes(data)
    path.chmod(0o600)


def video_trial(root, delay, depth=6, buffers=8, fps="auto", sink=None):
    output = root / "output"
    output.mkdir()
    flags = [f"-D{k.upper()}={v}" for k, v in LIMITS.items()]
    compile_c(root / "client", (TESTS / "camera-video-bench.c").read_text(), flags)
    (root / "commands").mkdir()
    with subprocess.Popen([root / "client", str(delay), str(depth), str(buffers),
                           f"{LIMITS['session_video_seconds']}/{fps}/"], cwd=root, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True) as proc:
        try:
            report = SERVICE["read_stream"](root, threading.Event(), sink=sink,
                                            controls=("FAST", "FAST", fps), pose=SERVICE["VideoPose"]("rear", 90, "270"))
            stdout, stderr = proc.communicate(timeout=10)
        finally:
            if proc.poll() is None:
                proc.kill()
    assert proc.returncode == 0, stderr
    return stdout, stderr, report


@unittest.skipUnless(shutil.which("cc"), "requires a C compiler")
class QualityTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_clipping_boundaries_and_padded_luma(self):
        compile_c(self.root / "meter", r"""
#include <assert.h>
#include "camera-image.h"
#include "camera-highlights.h"
int main(void) {
    (void)pack_image; (void)consider_yuv;
    unsigned char y[408*400];
    memset(y,255,sizeof(y));
    struct plane p={y,1,408};
    for(int row=0;row<400;++row) memset(y+row*408,249,400);
    for(int i=0;i<100;++i) y[(2+(i/10)*4)*408+2+(i%10)*4]=250;
    assert(clipped_ppm((struct image_size){400,400},p)==10000);
    p.row=399;
    assert(clipped_ppm((struct image_size){400,400},p)==-1);
    int edges[]={2000,5000,12000,30000};
    for(int i=0;i<4;i++){
        assert(protect_highlights(edges[i]-1)==-5*i);
        assert(protect_highlights(edges[i])==-5*(i+1));
    }
    assert(protect_highlights(6800)==-10 && protect_highlights(1000000)==-20);
}
""", [f"-DSESSION_CLIP_LEVEL={LIMITS['session_clip_level']}"])
        subprocess.run([self.root / "meter"], check=True, timeout=5)

    def test_filtered_choice_is_bounded_and_distinct_from_result(self):
        prefix = ("capture result: frame=5 exposure_ns=40000000 ISO=470 duration_ns=45000000 AE=2 AF=5 "
                  "AWB=2 NR=2 edge=2 timestamp_ns=11 EV_steps=-9 meter_AE=2 meter_AF=5 ")
        for extra in ("clip_ppm=1000001 chosen_steps=0", "clip_ppm=220 chosen_steps=-21", "private=1"):
            self.assertFalse(list(REPORT["capture_results"](prefix+extra)))
        row, = REPORT["capture_results"](prefix+"clip_ppm=6800 chosen_steps=-10")
        self.assertIn("EV_steps=-9", row)
        self.assertIn("chosen_steps=-10", row)

    def test_filter_gate(self):
        for iso, ms, active in ((-1,-1,False), (200,100,False), (400,31,False), (470,40,True),
                                (640,1,True), (639,1,False)):
            self.assertEqual(MERGE["needs_filter"]({"ISO": iso, "exposure_ns": ms*1000000}), active)

    def test_noise_and_detail_on_twelve_megapixel_target(self):
        app = self.root / "measure"
        compile_c(app, (TESTS / "camera-noise-bench.c").read_text())
        lines = subprocess.check_output([app], text=True, timeout=25).splitlines()
        self.assertEqual(len(lines), 4)
        metrics = [[float(v) for v in re.findall(r"(?:sigma|edge|detail)=([0-9.]+)", line)] for line in lines]
        before, smooth, bilateral, adaptive = metrics
        self.assertLess(adaptive[0], before[0]*.78)
        self.assertLess(adaptive[3], before[3]*.60)
        self.assertGreater(adaptive[1], before[1]*.99)
        self.assertGreater(adaptive[2], before[2]*.95)
        self.assertGreater(adaptive[2], max(smooth[2], bilateral[2]))

    @unittest.skipUnless(Path("/usr/bin/gst-launch-1.0").exists(), "requires GStreamer")
    def test_filtered_and_plain_i420_to_upright_jpeg(self):
        app = self.root / "denoise"
        compile_c(app, (CAMERA / "android-camera-denoise.c").read_text())
        w,h = 192,128
        frame = self.root / "frame-01.i420"
        private(frame, bytes(range(256))*(w*h//256)+bytes([128])*(w*h//2))
        private(self.root/"frame.info", b"rear 90 192x128\n")
        for angle in ("0","90","180","270"):
            for fn in (None, partial(MERGE["denoise"], binary=app)):
                with frame.open("rb") as source:
                    data = PNG["render"](source, angle, os.getuid(), os.getgid(), jpeg=True, transform=fn)
                expected = (h,w) if angle in ("0","180") else (w,h)
                self.assertEqual(PNG["jpeg_layout"](io.BytesIO(data), *expected, 0), expected)
                self.assertTrue(data.endswith(b"\xff\xd9"))

    def test_video_client_to_service(self):
        _, status, report = video_trial(self.root, 0)
        rows = report.splitlines()
        count = sum(r.startswith("frame=") for r in rows)
        self.assertTrue(2 <= count <= LIMITS["session_video_seconds"]*LIMITS["session_video_fps"])
        self.assertIn(f"video complete frames={count}", status)
        self.assertIn(f"frames={count} ", rows[-1])
        self.assertIn("service_cpu_pct=", rows[-1])
        self.assertIn("provider_cpu_pct=-1.00", rows[-1])
        self.assertIn("max_sensor_gap_ms=", rows[-1])
        self.assertIn("max_service_gap_ms=", rows[-1])
        self.assertIn(f"requested={count} delivered={count} lost=0", rows[-1])
        self.assertIn("pipeline_max=6 max_buffers=8 depth=6 target_fps=8..30", rows[-1])
        self.assertTrue((self.root/"commands/video").is_fifo())
        samples = sorted(self.root.glob("*.i420"))
        self.assertEqual(len(samples), 3)
        for sample in samples:
            self.assertEqual(sample.stat().st_size, 1280*720*3//2)
            self.assertEqual(sample.stat().st_mode & 0o777, 0o600)
            number = int(re.search(rf"sample={sample.stem} frame=(\d+)", report)[1])
            self.assertEqual(sample.read_bytes()[0], number)
        self.assertIn("sample=start frame=1 mean=127.500 variance=5461.250 stddev=73.900 clip_ppm=23437", rows)
        self.assertIn(f"sample=end frame={count} ", report)
        clients = self.root/"clients"
        clients.mkdir()
        (clients/"frame.log").write_text(status)
        (self.root/"selection").write_text("10/live/video/4/auto/front:1,11x")
        (self.root/"output").chmod(0o700)
        labels = list(REPORT["client_hints"]("frame", status))
        self.assertIn("video pipeline_max=6 max_buffers=8 depth=6", labels)
        self.assertEqual(REPORT["frame_metrics"](clients/"frame.log", self.root/"output"),
                         f"video complete frames={count} size=1280x720")

    def test_smaller_stream_limit_and_disconnect_drain(self):
        class Sink:
            sent = 0

            def write(self, pixels):
                if self.sent == 4:
                    raise BrokenPipeError
                self.sent += 1
        status, _, report = video_trial(self.root, 0, depth=9, buffers=3, fps="15..30", sink=Sink())
        self.assertIn("peak=3", status)
        self.assertIn("depth=3 target_fps=15..30", report)
        # On the fifth write the consumer sees disconnection. The producer
        # refills before writing. It can refill once more while the service
        # creates the stop marker, then blocks on the unread sixth frame.
        sent = int(re.search(r"sent=(\d+)", status)[1])
        self.assertIn(sent, (8, 9))
        self.assertIn(f"frames={sent} requested={sent} delivered=4 lost={sent-4} ", report)
        self.assertTrue((self.root/"commands/stop").exists())
        self.assertEqual(list(self.root.rglob("*.i420")), [])

    def test_invalid_video_commit_not_exported(self):
        (self.root / "commands").mkdir()
        stream = io.BytesIO(b"1280 720 6 8 6 8 30\n1 1000 100 80 1 private 8\n")
        with self.assertRaisesRegex(ValueError, "invalid video row"):
            SERVICE["consume_video"](stream, self.root, threading.Event(), 4, None,
                                     ("FAST", "FAST", "auto"), None, SERVICE["VideoPose"]("rear", 90, "270"))
        self.assertEqual(list(self.root.rglob("*.i420")), [])


if __name__ == "__main__":
    for delay in (0, 33333, 66667):
        with tempfile.TemporaryDirectory() as work:
            client, _, report = video_trial(Path(work), delay)
            print(client.strip(), report.splitlines()[-1])

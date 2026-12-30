"""Offline checks for the frame study. All clocks and processes are local fixtures."""
from io import StringIO
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

VIDEO = Path(__file__).resolve().parents[1] / "video"
study = runpy.run_path(VIDEO / "frame-study.py")
redact = runpy.run_path(VIDEO.parent / "tools/filter-tablet-report.py")["redact"]


def sample(second, position, frames, lost, seeks=0, hidden=0):
    return (f"{second + 100}.0 page_ms={second * 1000} pos_ms={position} seeks={seeks} "
            f"shown={frames} dropped={lost} hidden={hidden} paused=false\n")


class FrameStudy(unittest.TestCase):
    def timeline(self, lines, start, end):
        log = StringIO()
        result = study["timeline"](lines, start, end, log)
        return result, log.getvalue()

    def test_baseline_loop_and_endpoints(self):
        lines = [sample(i, i * 1000, i * 30, 2) for i in range(1, 6)]
        lines += [sample(i, (i - 6) * 1000, i * 30, 5, 1) for i in range(6, 11)]
        summary, log = self.timeline(lines, 102.5, 109.9)
        self.assertEqual(summary, "177 3 7 6.0")
        self.assertIn("sum area=before phase=startup total=60 lost=2", log)
        self.assertIn("sum area=baseline phase=startup total=30 lost=0", log)
        self.assertIn("sum area=window phase=restart total=90 lost=3", log)
        self.assertIn("sum area=window phase=steady total=90 lost=0", log)
        self.assertNotIn("page_ms=10000", log)

    def test_invalid_or_incomplete_windows(self):
        lines = [sample(1, 500, 20, 1), sample(2, 0, 3, 0)]
        self.assertTrue(self.timeline(lines, 101, 102)[0].endswith("counter-reset"))
        lines[1] = sample(2, 900, 30, 1, hidden=1)
        self.assertTrue(self.timeline(lines, 101, 102)[0].endswith("hidden"))
        lines[1] = sample(4, 1200, 60, 1)
        summary, log = self.timeline(lines, 101, 110)
        self.assertIn("phase=gap", log)
        self.assertTrue(summary.endswith("short-window"))

    def test_log_counters_survive_the_two_filters(self):
        log = StringIO()
        lines = ["DMABufSurfaceYUV::UpdateYUVData() UID 66 copy 1",
                 "DMABufSurfaceYUV::UpdateYUVData() UID 77 copy 0",
                 "Plane 1: zero-copy EGLImageTargetTexture2D succeeded",
                 "Plane 0: successfully created texture via copy",
                 "Surface pool size 20 used copied 0 used ffmpeg 7 (max 20)",
                 "Skipping succeeded, skipped 5 frames", "V4L2 Got one frame output",
                 "2 video frame previously discarded by compositor",
                 "discarding video frame mTime=320 clock_time=700",
                 "Num Capture buffers (20) + extra_hw_frames (5) = 25"]
        study["diagnostics"]([f"100.1 {redact(s, [])}\n" for s in lines], 100, 103, log)
        result = redact(log.getvalue(), [])
        for token in ("direct_request=1", "copy_request=1", "egl_plane=1", "gl_copy_plane=1",
                      "peak_used=7", "skipped=5", "outputs=1", "sink=1", "compositor=2", "(5) = 25"):
            self.assertIn(token, result)

    def test_process_tree_and_cpu(self):
        with tempfile.TemporaryDirectory() as work:
            proc = Path(work)
            for pid, parent, comm in [(1, 0, "root"), (2, 1, "wrapper)"), (3, 2, "RDD Process"), (4, 1, "outside")]:
                folder = proc / str(pid)
                folder.mkdir()
                fields = ["S", str(parent)] + ["0"] * 9 + ["20", "3"] + ["0"] * 6 + ["99"]
                (folder / "stat").write_text(f"{pid} ({comm}) " + " ".join(fields))
            tree = study["snapshot"](2, proc)
            self.assertEqual(tree, {(2, 99): (23, "wrapper)"), (3, 99): (23, "RDD Process")})
            second = {(2, 99): (24, "wrapper)"), (3, 100): (10, "RDD Process")}
            with patch.dict(study["measure"].__globals__, snapshot=lambda _: next(snaps)), \
                    patch("time.sleep"), patch("os.sysconf", return_value=100):
                snaps = iter([tree, second])
                study["measure"](proc, 2, 1)
            log = (proc / "cpu.log").read_text()
            self.assertIn("state=gone", log)
            self.assertIn("sum process=3 role=RDD cpu_ms=100.0", log)
            self.assertIn("sum process=1 role=other cpu_ms=10.0", log)
            self.assertNotIn("wrapper", log)

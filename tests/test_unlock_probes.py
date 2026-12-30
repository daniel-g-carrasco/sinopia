"""Synthetic trials for reversible controls and filtered DRM timing."""
from contextlib import ExitStack
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "tools"), *sys.path]):
    from unlock_probes import DrmTrace, drm_events, drm_gap_summary, exclusive_trial, experiment, task_setting, temporary_value


class UnlockProbes(unittest.TestCase):
    def test_unlock_trials_exclude_overlapping_writers(self):
        with tempfile.TemporaryDirectory() as work:
            lock = Path(work) / "lock"
            with exclusive_trial(lock):
                with self.assertRaisesRegex(RuntimeError, "already running"):
                    with exclusive_trial(lock):
                        self.fail("A second trial acquired the lock")
            with exclusive_trial(lock):
                pass

    def test_cpu_floor_restores_policies_after_interruption(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            policies = [root / name for name in ("policy0", "policy4", "policy7")]
            for index, policy in enumerate(policies):
                policy.mkdir()
                (policy / "user_min_freq").write_text(str((index + 1) * 100))
                (policy / "scaling_min_freq").write_text("930")
                (policy / "scaling_max_freq").write_text("1000")
                (policy / "scaling_available_frequencies").write_text("100 200 300 550 630 1000")
            report = []
            with self.assertRaises(KeyboardInterrupt):
                with ExitStack() as stack:
                    experiment(stack, "cpu-floor", report, root, None, policies, set())
                    self.assertEqual([int((p / "user_min_freq").read_text()) for p in policies], [630] * 3)
                    (policies[0] / "scaling_min_freq").write_text("870")
                    raise KeyboardInterrupt
            self.assertEqual([entry["restored"] for entry in report], [100, 200, 300])
            self.assertEqual([int((p / "user_min_freq").read_text()) for p in policies], [100, 200, 300])
            self.assertEqual(int((policies[0] / "scaling_min_freq").read_text()), 870)

    def test_cpu_floor_does_not_fall_back_to_the_effective_minimum(self):
        with tempfile.TemporaryDirectory() as work:
            policy = Path(work) / "policy0"
            policy.mkdir()
            (policy / "scaling_min_freq").write_text("533000")
            with ExitStack() as stack, self.assertRaisesRegex(RuntimeError, "PM QoS is unavailable"):
                experiment(stack, "cpu-floor", [], Path(work), None, [policy], set())
            self.assertEqual((policy / "scaling_min_freq").read_text(), "533000")

    def test_rollback_covers_mismatch_on_second_write(self):
        values = [5, 6]
        report = []

        def write_second(value):
            values[1] = min(value, 7)

        with self.assertRaisesRegex(RuntimeError, "requested value"):
            with ExitStack() as stack:
                temporary_value(stack, report, "first", lambda: values[0],
                                lambda value: values.__setitem__(0, value), 8)
                temporary_value(stack, report, "second", lambda: values[1], write_second, 9)
        self.assertEqual(values, [5, 6])
        self.assertEqual([entry["restored"] for entry in report], [5, 6])

    def test_gpu_delay_validates_mode_and_restores_a_supported_timer(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            power = root / "power"
            power.mkdir()
            delay = power / "autosuspend_delay_ms"
            delay.write_text("15")
            control = power / "control"
            control.write_text("on")
            with self.assertRaisesRegex(RuntimeError, "timed runtime"):
                with ExitStack() as stack:
                    experiment(stack, "gpu-delay", [], root, None, [], {root})
            self.assertEqual(int(delay.read_text()), 15)
            control.write_text("auto")
            with ExitStack() as stack:
                report = []
                experiment(stack, "gpu-delay", report, root, None, [], {root})
                self.assertEqual(int(delay.read_text()), 250)
            self.assertEqual(int(delay.read_text()), 15)
            self.assertEqual(report[0]["restored"], 15)
            with ExitStack() as stack:
                experiment(stack, "gpu-awake", [], root, None, [], {root})
                self.assertEqual(control.read_text().strip(), "on")
            self.assertEqual(control.read_text().strip(), "auto")

    def test_task_setting_does_not_write_to_reused_pid(self):
        with tempfile.TemporaryDirectory() as work:
            task = Path(work) / "123"
            task.mkdir()
            path = task / "stat"
            path.write_text("123 (shell) " + " ".join(["0"] * 19 + ["1"]))
            writes = []
            _, put = task_setting(task, lambda pid: 0, lambda pid, value: writes.append((pid, value)))
            path.write_text("123 (shell) " + " ".join(["0"] * 19 + ["2"]))
            with self.assertRaisesRegex(RuntimeError, "changed identity"):
                put(16)
            self.assertEqual(writes, [])

    def test_trace_exposes_only_timing_and_separates_crtcs(self):
        lines = [
            f"private-task [007] ... {time}: drm_vblank_event_delivered: file=deadbeef, crtc={crtc}, seq={seq}"
            for time, crtc, seq in [(10.5, 1, 21), (11.01, 0, 40), (11.025, 1, 22), (11.03, 0, 41),
                                    (11.05, 0, 42), (11.10, 0, 50), (22, 0, 51)]
        ]
        rows = drm_events(lines, 11, 12)
        self.assertEqual(len(rows), 5)
        self.assertEqual(set(rows[0]), {"mono_s", "crtc", "sequence"})
        self.assertEqual(drm_gap_summary(rows, [(0, .051), (.09, .2)]), [
            {"unlock": 1, "crtc": 0, "gaps": 2, "p90_ms": 20.0, "max_ms": 20.0},
            {"unlock": 1, "crtc": 1, "gaps": 0, "p90_ms": None, "max_ms": None},
            {"unlock": 2, "crtc": 0, "gaps": 0, "p90_ms": None, "max_ms": None},
        ])

    def test_trace_unavailable_leaves_no_instance(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            trace = DrmTrace(root)
            report = {}
            with trace.capture(report):
                self.assertEqual(report["status"], "unavailable")
                self.assertEqual(trace.finish(report, 0), [])
                # In tracefs these files are virtual and rmdir removes them automatically.
                next(root.iterdir()).joinpath("tracing_on").unlink()
            self.assertEqual(list(root.iterdir()), [])

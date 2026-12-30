"""Check the read-only trial reducers against synthetic sensor and unlock data."""
from contextlib import ExitStack, redirect_stdout
import io
import json
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

TOOLS = Path(__file__).resolve().parents[1] / "tools"
with patch.object(sys, "path", [str(TOOLS), *sys.path]):
    TRIAL = runpy.run_path(TOOLS / "desktop-feel.py")


class DesktopFeel(unittest.TestCase):
    def test_cues_follow_shared_schedule_and_hide_during_unlock(self):
        cue = TRIAL["cue_text"]
        self.assertIn("6 s", cue("brightness", 60, 9.5))
        self.assertIn("Copri ORA", cue("brightness", 60, 15))
        self.assertIn("Tieni coperti entrambi", cue("brightness", 60, 18))
        self.assertIn("Scopri ORA", cue("brightness", 60, 30))
        self.assertIn("5 s", cue("unlock", 60, 0))
        self.assertIn("Spegni ora", cue("unlock", 60, 5))
        self.assertIsNone(cue("unlock", 60, 7))
        self.assertIn("cinque secondi alla richiesta della password", cue("unlock", 90, 5, "auth-pause"))
        self.assertIn("quattro cicli", cue("unlock", 90, 5))
        self.assertIsNone(cue("unlock", 90, 7, "auth-pause"))

    def test_measurement_records_elapsed_cue_in_the_report(self):
        try:
            from gi.repository import GLib
        except ImportError:
            self.skipTest("PyGObject is needed to exercise the trial entry point")
        trial = TRIAL["measure"]
        observer = Mock()
        observer.start_time.return_value = 100.0
        observer.process.poll.return_value = None
        observer.snapshot.return_value = {}
        context = Mock()
        context.pending.return_value = False
        with tempfile.TemporaryDirectory() as work, ExitStack() as stack, redirect_stdout(io.StringIO()):
            with patch.dict(trial.__globals__, active_session=Mock(return_value=(None, None)), proxy=Mock(return_value=None),
                            Desktop=Mock(return_value=observer), boot_clock=Mock(return_value=116),
                            read_panel=Mock(return_value={}), poll_clock=Mock(return_value=iter([None])),
                            journal_events=Mock(return_value=([], True))):
                with patch.object(GLib, "MainContext", Mock(default=Mock(return_value=context))):
                    trial("brightness", 60, "baseline", False, Path(work), stack, {"drm_trace": {}})
            event = json.loads((Path(work) / "brightness-events.jsonl").read_text())
        self.assertEqual(event, {"t_s": 16.0, "event": "cover"})

    def test_r04_compares_cover_zero_uncover_and_idle_wake_with_same_schedule(self):
        cue, schedule = TRIAL["cue_text"], TRIAL["cues_for"]
        self.assertEqual(schedule("brightness", 60, "brightness-comparison"),
                         [(12, "cover"), (30, "slider-zero"), (42, "uncover")])
        self.assertIn("levetta a zero", cue("brightness", 60, 30, "brightness-comparison"))
        self.assertIn("Tocca una volta", cue("idle-dim-control", 200, 170, "idle-comparison"))
        summary = TRIAL["brightness_summary"](
            [{"t_s": 0, "slider_live": .1, "brightness": 40, "actual_brightness": 40},
             {"t_s": 1, "slider_live": 0, "brightness": 1, "actual_brightness": 1}], [], [], 2)
        self.assertEqual(summary["slider_zero"], {"samples": 1, "lowest_requested": 1, "lowest_actual": 1})

    def test_idle_dim_settings_restore_even_after_interruption(self):
        temporary = TRIAL["temporary_idle_dim"]
        for original in (None, object()):
            with self.subTest(explicit=original is not None):
                settings = Mock()
                settings.get_boolean.return_value = True
                settings.get_user_value.return_value = original
                with self.assertRaises(KeyboardInterrupt):
                    with temporary(settings, True):
                        settings.set_boolean.assert_called_once_with("idle-dim", False)
                        raise KeyboardInterrupt
                if original is None:
                    settings.reset.assert_called_once_with("idle-dim")
                    settings.set_value.assert_not_called()
                else:
                    settings.set_value.assert_called_once_with("idle-dim", original)
                    settings.reset.assert_not_called()
        control = Mock()
        with temporary(control, False):
            pass
        self.assertEqual(control.mock_calls, [])

    def test_raw_kernel_lux_is_not_substituted_by_filtered_lux(self):
        message = TRIAL["classify_message"]
        kernel = {"_TRANSPORT": "kernel"}
        event = message(kernel, "[SHUB] light_sensor(5) : 14(123000000000) (200ms, 0ms)", 5.2, "brightness")
        self.assertEqual(event, {"event": "raw_lux", "value": 14, "sensor_event_clock_s": 123.0,
                                 "t_s": 5.2, "source": "shub_periodic"})
        self.assertIsNone(message(kernel, "light_sensor(5) : 11(0) (200ms, 0ms)", 3, "brightness"))
        self.assertEqual(message(kernel, "Light Sensor : lux=0 brightness=300", 3, "brightness")["value"], 0)
        self.assertIsNone(message({"_TRANSPORT": "journal"}, "Light Sensor : lux=1", 1, "brightness"))

    def test_steps_and_settling_use_only_observed_values(self):
        summary = TRIAL["brightness_summary"]
        rows = [{"t_s": i * .2, "brightness": 52 if i < 10 else 16,
                 "offered_lux": 30 if i < 8 else 9, "actual_brightness": None, "slider_saved": 0.0}
                for i in range(35)]
        result = summary(rows, [{"t_s": 4.8, "value": 8}], [{"t_s": 1.0, "event": "cover"}], 7)
        self.assertEqual(result["brightness"]["largest_step"], 36)
        self.assertEqual(result["slider_saved"]["changes"], 0)
        self.assertEqual(result["raw_lux"]["samples"], 1)
        self.assertEqual(result["phases"]["cover"]["brightness"]["from_cue_s"], 1.0)
        self.assertEqual(result["phases"]["cover"]["actual_brightness"]["status"], "missing")
        self.assertEqual(result["phases"]["cover"]["slider_saved"]["status"], "no-observed-change")

    def test_unlock_uses_real_evidence_and_does_not_infer_drops(self):
        summary = TRIAL["unlock_summary"]
        rows = [
            {"t_s": 1, "mono_s": 1, "power_save_mode": 3, "locked": True},
            {"t_s": 5, "mono_s": 1.2, "power_save_mode": 0, "locked": True},
            {"t_s": 5.2, "mono_s": 1.4, "power_save_mode": 0, "locked": True,
             "cpu_pct_one_core": {"gnome-shell_1": 80}},
            {"t_s": 7, "mono_s": 3.2, "power_save_mode": 0, "locked": False},
        ]
        events = [{"t_s": 4.5, "event": "suspend_exit"}]
        observed = summary(rows, events)
        self.assertEqual(observed["panel_on"], [{"t_s": 5, "source": "mutter"}])
        self.assertEqual(observed["resume_indications_s"], [4.5])
        self.assertIsNone(observed["frame_events"])
        self.assertEqual(observed["slowest_intervals"][0]["window"], "display-on-to-unlocked-includes-owner")
        self.assertEqual(observed["busiest_samples_not_frame_times"][0]["cpu_pct_one_core"]["gnome-shell_1"], 80)
        observed = summary(rows, events + [{"t_s": 5.2, "event": "presented"}, {"t_s": 5.5, "event": "presented"}])
        self.assertEqual(observed["frame_events"], {"presented": 2})
        single = summary(rows, events + [{"t_s": 5.2, "event": "presented"}])
        self.assertIn("display-on-to-first-logged-presentation",
                      [entry["window"] for entry in single["slowest_intervals"]])

    def test_reports_never_return_log_payloads(self):
        message = TRIAL["classify_message"]
        secret = " host 192.0.2.9 ssid test-network serial 123456789012"
        cases = [
            ({"_TRANSPORT": "kernel"}, "amdgpu resume" + secret, "gpu_resume"),
            ({"_COMM": "gnome-shell"}, "Frame 7 for HDMI-0 presented" + secret, "presented"),
            ({"_COMM": "gnome-keyring-d"}, "unlocked" + secret, "keyring_unlock"),
            ({"_COMM": "gdm-session-wor"}, "authentication succeeded" + secret, "authentication_succeeded"),
            ({"_TRANSPORT": "kernel"}, "himax_chip_common_late_resume: END" + secret, "touch_resume_end"),
            ({"_COMM": "python3", "_SYSTEMD_UNIT": "sinopia-sensors.service"}, "resume" + secret, "service_resume"),
        ]
        for journal, text, expected in cases:
            with self.subTest(expected=expected):
                row = message(journal, text, 4, "unlock")
                self.assertEqual(row["event"], expected)
                self.assertNotIn("192.0.2.9", repr(row))
                self.assertNotIn("test-network", repr(row))
        self.assertIsNone(message({"_COMM": "wpa_supplicant"}, secret, 4, "unlock"))

    def test_cpu_uses_ticks_and_process_generation(self):
        namespace = TRIAL["ProcessCPU"].sample.__globals__
        with tempfile.TemporaryDirectory() as work:
            proc = Path(work)
            p = proc / "123"
            p.mkdir()
            (p / "comm").write_text("python3\n")
            (p / "cgroup").write_text("0::/system.slice/sinopia-sensors.service\n")

            def state(ticks, generation):
                fields = ["0"] * 20
                fields[0], fields[11], fields[19] = "S", str(ticks), str(generation)
                (p / "stat").write_text("123 (test (one)) " + " ".join(fields))

            with patch.dict(namespace, PROC=proc):
                counter = TRIAL["ProcessCPU"]()
                counter.ticks = 100
                state(20, 1)
                self.assertEqual(counter.sample(1.0), {})
                state(30, 1)
                self.assertEqual(counter.sample(1.2), {"sinopia-sensors_1": 50.0})
                state(40, 2)
                self.assertEqual(counter.sample(1.4), {})

    def test_shell_leader_maps_last_cpu_and_scheduler_deltas(self):
        namespace = TRIAL["ProcessCPU"].sample.__globals__
        with tempfile.TemporaryDirectory() as work:
            proc = Path(work)
            p = proc / "123"
            p.mkdir()
            (p / "comm").write_text("gnome-shell\n")
            fields = ["0"] * 37
            fields[19], fields[36] = "1", "5"
            (p / "stat").write_text("123 (gnome-shell) " + " ".join(fields))
            (p / "sched").write_text("effective uclamp.min : 512\n")
            (p / "schedstat").write_text("1000000000 9000000000 20\n")
            toggle = proc / "sys/kernel/sched_schedstats"
            toggle.parent.mkdir(parents=True)
            toggle.write_text("1")
            policy = proc / "policy4"
            policy.mkdir()
            (policy / "related_cpus").write_text("4 5 6")
            with patch.dict(namespace, PROC=proc):
                counter = TRIAL["ProcessCPU"]([policy], p.stat().st_uid)
                counter.sample(1.0)
                (p / "schedstat").write_text("1001000000 9002000000 23\n")
                counter.sample(1.2)
            self.assertEqual(counter.leaders["gnome-shell_1"], {
                "policy": "policy4", "last_cpu": 5, "active_session": True, "effective_uclamp_min": 512,
                "runtime_ms": 1.0, "runnable_wait_ms": 2.0})

    def test_workload_selects_active_shell_and_counts_policy_caps(self):
        rows = [
            {"cpu_pct_one_core": {"gnome-shell_1": 100, "gnome-shell_2": 1},
             "shell_leader": {"gnome-shell_1": {"active_session": True}},
             "cpufreq": {"policy4": {"khz": 990, "max_khz": 1000}},
             "gpu": {"gpu0": {"runtime_status": "active"}}},
            {"cpu_pct_one_core": {"gnome-shell_1": 20, "gnome-shell_2": 5},
             "shell_leader": {"gnome-shell_1": {"active_session": True}},
             "cpufreq": {"policy4": {"khz": 480, "max_khz": 1000}},
             "gpu": {"gpu0": {"runtime_status": "suspended"}}},
        ]
        workload = TRIAL["unlock_workload"](rows)
        self.assertEqual(workload["shell_p90_pct_one_core"], 92)
        self.assertEqual(workload["shell_at_least_90_pct_one_core"], 1)
        self.assertEqual(workload["cpu_policies"]["policy4"],
                         {"samples": 2, "median_khz": 735, "at_least_99_pct_of_cap": 1})
        self.assertEqual(workload["gpu_runtime_states"]["gpu0"], {"active": 1, "suspended": 1})

    def test_drm_timing_does_not_span_a_second_screen_off(self):
        def row(at, on, locked):
            return {"t_s": at, "mono_s": at, "power_save_mode": 0 if on else 3, "locked": locked}

        rows = [row(0, False, True), row(1, True, True), row(2, False, True),
                row(3, True, True), row(4, True, False)]
        events = [{"mono_s": t, "crtc": 0, "sequence": s}
                  for s, t in enumerate([1.2, 1.5, 3.2, 3.3])]
        measured = TRIAL["unlock_summary"](rows, [], events)
        self.assertEqual(measured["drm_delivery_gaps"], [
            {"unlock": 1, "crtc": 0, "gaps": 1, "p90_ms": 100.0, "max_ms": 100.0}])

    def test_single_monitor_variant_keeps_only_slider_value(self):
        try:
            from gi.repository import GLib
        except ImportError:
            self.skipTest("PyGObject is needed to exercise a Shell GVariant")
        with tempfile.TemporaryDirectory() as work:
            file = Path(work) / "brightnesses"
            item = ("vendor", "product", "private-serial", "sdr", "panel", 0.25)
            for items, expected in (([item], .25), ([item, item], None)):
                payload = GLib.Variant("a(sssssd)", items).get_data_as_bytes().get_data()
                file.write_bytes(payload)
                self.assertEqual(TRIAL["slider_state"](GLib, file), expected)

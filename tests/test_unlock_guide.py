"""Simulate guide presentation and compositor feedback without a graphical session."""
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1] / "tools"
with patch.object(sys, "path", [str(TOOLS), *sys.path]):
    from unlock_guide import UnlockGuide, compositor_metrics, read_compositor_frames
    TRIAL = runpy.run_path(TOOLS / "desktop-feel.py")


class Guide(unittest.TestCase):
    def test_shell_must_present_its_mapped_guide_before_starting(self):
        with tempfile.TemporaryDirectory() as work, patch("unlock_guide.boot_clock", return_value=100) as clock:
            path = Path(work)
            guide = UnlockGuide(path, 90, "baseline")
            self.assertIn("Spegni", guide.update(0, False, False, True, []))
            self.assertIsNone(guide.origin)
            self.assertFalse((path / "state.json").exists())
            clock.return_value = 101
            guide.update(0, False, True, True, [])
            self.assertEqual(guide.origin, 106)
            report = json.loads((path / "state.json").read_text())
            self.assertTrue(report["guide_mapped"])
            self.assertTrue(report["guide_presented"])
            clock.return_value = 110
            self.assertEqual(guide.update(3, True, False, True, []), "")
            clock.return_value = 120
            self.assertIn("Scorri verso l’alto", guide.update(0, True, False, True, []))
            self.assertEqual(guide.update(0, False, True, True, []), "")

    def test_unmapped_or_unpainted_guide_hits_startup_deadline(self):
        with tempfile.TemporaryDirectory() as work, patch("unlock_guide.boot_clock", return_value=100) as clock:
            path = Path(work)
            guide = UnlockGuide(path, 90, "baseline")
            guide.update(0, False, True, False, [])
            self.assertFalse(guide.lost())
            clock.return_value = 104
            self.assertTrue(guide.lost())
            self.assertFalse((path / "state.json").exists())

    def test_sampler_rejects_stale_unpresented_or_unmapped_state(self):
        klass = TRIAL["ShellDesktop"]
        with tempfile.TemporaryDirectory() as work, patch.dict(klass.start_time.__globals__, boot_clock=lambda: 100):
            path = Path(work) / "state.json"
            desktop = klass(path)
            report = {"boottime": 100, "guide_origin": 104, "guide_mapped": True, "guide_presented": True,
                      "power_save_mode": 0}
            for override in ({"guide_mapped": False}, {"guide_presented": False}, {"boottime": 98}):
                path.write_text(json.dumps(report | override))
                with self.assertRaisesRegex(RuntimeError, "No samples were taken"):
                    desktop.start_time()
            path.write_text(json.dumps(report))
            self.assertEqual(desktop.start_time(), 104)

    def test_compositor_reports_actual_gaps_with_a_consistent_clock(self):
        def event(feedback, hardware):
            return {"feedback_s": feedback, "hardware_s": hardware, "hz": 90}

        result = compositor_metrics(
            [event(1.010, 1.005), event(1.021, 1.016), event(1.052, 1.044), event(1.103, 1.094),
             event(3.008, 3.005), event(3.038, None), event(3.088, 3.082)], [(1, 2), (3, 4), (5, 6)])
        expected = {"unlock": 1, "presented": 4, "timing": "hardware", "refresh_hz_observed": [90],
                    "intervals": 3, "longest_interval_ms": 50.0, "over_2_periods_at_90_hz": 2,
                    "over_4_periods_at_90_hz": 1}
        self.assertEqual({key: result[0][key] for key in expected}, expected)
        self.assertEqual(result[0]["gap_classes"], {"fluid": 1, "skipped": 1, "stutter": 1, "pause": 0})
        self.assertEqual(result[0]["feedback_until_s"], 3)
        self.assertEqual(result[0]["phases"]["panel_on_to_first_frame"]["wake_to_first_frame_ms"], 5)
        self.assertIsNone(result[0]["phases"]["typing"])
        self.assertEqual(result[1]["timing"], "cogl-feedback")
        self.assertEqual(result[1]["longest_interval_ms"], 50)
        self.assertEqual(result[1]["over_4_periods_at_90_hz"], 1)
        self.assertEqual(result[2]["timing"], "no-feedback")
        self.assertIsNone(result[2]["presented"])
        self.assertIsNone(result[2]["longest_interval_ms"])

    def test_phase_metrics_use_observed_markers_and_nearest_cpu_without_key_values(self):
        feedback = [.01, .11, .13, .19, .45, .56, .61, .71, .76, .87, .92, 1.05]
        frames = [{"feedback_s": point, "hardware_s": None, "hz": 90} for point in feedback]
        names = [(.0, "panel-on"), (.1, "lift-start"), (.50, "lift-end"), (.4, "prompt"),
                 (.55, "typing-start"), (.72, "submitted"), (.74, "auth-success"),
                 (.75, "desktop-start"), (1., "unlock-end")]
        markers = [{"mono_s": instant, "marker": name} for instant, name in sorted(names)]
        sample = {"mono_s": .87, "cpu_pct_one_core": {"gnome-shell_2": 91.0},
                  "shell_leader": {"gnome-shell_2": {"active_session": True, "last_cpu": 5, "policy": "policy4"}},
                  "cpufreq": {"policy4": {"khz": 1536000}}}
        cycle, = compositor_metrics(frames, [(.04, 1.03)], markers=markers, samples=[sample])
        self.assertEqual(cycle["presented"], len(feedback))
        self.assertEqual(cycle["phases"]["lift"]["presented"], 4)
        self.assertEqual(cycle["phases"]["typing"]["presented"], 3)
        self.assertEqual(cycle["phases"]["desktop_transition"]["presented"], 3)
        self.assertEqual(cycle["phases"]["desktop_transition"]["gap_classes"]["stutter"], 2)
        slow, = cycle["phases"]["desktop_transition"]["slow_intervals"]
        self.assertEqual(slow["interval_ms"], 110)
        self.assertEqual(slow["nearest_cpu_sample"], {
            "sample_delta_ms": 55, "shell_cpu_pct_one_core": 91.0, "last_cpu": 5, "policy": "policy4",
            "khz": 1536000, "runnable_wait_ms": None,
        })
        archived, = compositor_metrics(frames, [(.04, 1.03)])
        self.assertIsNone(archived["phases"]["desktop_transition"])
        self.assertIsNone(archived["phases"]["typing"])

    @unittest.skipUnless(shutil.which("gjs"), "GJS is needed to exercise the Shell guide adapter")
    def test_shell_adapter_batches_only_presentations_and_removes_hooks(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work)
            module = (TOOLS / "unlock-guide.js").read_text()
            for name in ("Cogl", "St", "Clutter"):
                module = module.replace(f"import {name} from 'gi://{name}';",
                                        f"import {{ {name} }} from './fake.mjs';")
            (path / "guide.mjs").write_text(module)
            (path / "fake.mjs").write_text("""
export const Cogl = {FrameEvent: {COMPLETE: 2}, Onscreen: class {
    add_frame_callback(cb) { this.cb = cb; return 3; }
    remove_frame_callback(closure) { if (closure === 3) this.cb = null; }
}};
class Actor {
    constructor(props) { Object.assign(this, props); this.clutter_text = {}; this.mapped = false; }
    set_position() {}
    set_size() {}
    show() { this.mapped = true; }
    hide() { this.mapped = false; }
    destroy() { this.destroyed = true; }
}
export const St = {Label: Actor, Bin: Actor};
export const Clutter = {ActorAlign: {CENTER: 1}, EventType: {KEY_PRESS: 1}, EVENT_PROPAGATE: false};
""")
            (path / "check.mjs").write_text("""
import GLib from 'gi://GLib';
import {Cogl} from './fake.mjs';
import {collectUnlock} from './guide.mjs';
let paint, disconnected = false, actor, observed = 0;
class Emitter {
    callbacks = new Map();
    connectObject(...args) {
        args.pop();
        for (let i = 0; i < args.length; i += 2)
            this.callbacks.set(args[i], args[i + 1]);
    }
    emit(signal, ...args) { return this.callbacks.get(signal)?.(this, ...args); }
}
const onscreen = new Cogl.Onscreen();
globalThis.global = {stage: {
    connect(name, cb) { if (name === 'after-paint') paint = cb; return 1; },
    disconnect(id) { disconnected = id === 1; },
}};
const Main = {
    sessionMode: Object.assign(new Emitter(), {isLocked: false}),
    screenShield: Object.assign(new Emitter(), {locked: false}),
    layoutManager: {
        primaryMonitor: {x: 0, y: 0, width: 800, height: 1280},
        monitors: [1],
        // GNOME Shell 51.2 layout.js:183–186 and Params.parse in _trackActor.
        addTopChrome(guide, params = {}) {
            for (const key of Object.keys(params)) {
                if (!['trackFullscreen', 'affectsStruts'].includes(key))
                    throw new Error('Unrecognized parameter "' + key + '"');
            }
            if (guide.reactive || guide.can_focus || guide.child.reactive || guide.child.can_focus)
                throw new Error('The guide or its label can intercept input');
            actor = guide;
        },
    },
};
const display = Object.assign(new Emitter(), {get_cached_property() { return new GLib.Variant('i', 0); }});
const adjustment = Object.assign(new Emitter(), {value: 0});
const entry = {reactive: true, clutter_text: new Emitter()};
Object.defineProperty(entry, 'text', {get() { throw new Error('Password content must not be read'); }});
const prompt = Object.assign(new Emitter(), {_entryArea: {visible: false}, _entry: entry});
const dialog = {_adjustment: adjustment, _promptBox: {visible: false}, _authPrompt: prompt};
const valid = {
    get_is_discarded: () => false,
    is_vsync: () => true,
    is_hw_clock: () => true,
    get_presentation_time_us: () => GLib.get_monotonic_time() - 1500,
    get_refresh_rate: () => 90,
};
await collectUnlock(Main, display, async params => {
    const [mode, locked, mapped, presented, frames, markers] = params.deepUnpack();
    if (mode !== 0)
        throw new Error('Wrong display state');
    observed++;
    if (observed === 1 && !mapped && !presented && frames.length === 0)
        return [true, 'Spegni lo schermo'];
    if (observed === 2 && locked && mapped && presented && frames.length === 1 && frames[0][2] === 90)
        return [true, 'Scorri verso l’alto'];
    if (observed === 3 && !locked && mapped && presented && frames.length === 0 &&
        actor.child.text === 'Scorri verso l’alto') {
        const observedMarkers = markers.map(([, kind]) => kind).join(',');
        if (observedMarkers !== 'lift-start,prompt,lift-end,typing-start,submitted,auth-success,desktop-start,unlock-end')
            throw new Error('Unexpected lock markers ' + observedMarkers);
        return [false, ''];
    }
    throw new Error('Unexpected guide state or Cogl event');
}, async () => {
    if (observed === 1) {
        paint(null, {get_onscreen: () => onscreen, get_refresh_rate: () => 90});
        onscreen.cb(onscreen, 1, valid);
        onscreen.cb(onscreen, 2, {...valid, get_is_discarded: () => true});
        onscreen.cb(onscreen, 2, {...valid, is_vsync: () => false});
        onscreen.cb(onscreen, 2, valid);
        Main.screenShield._dialog = dialog;
        Main.sessionMode.isLocked = true;
        Main.screenShield.locked = true;
        Main.sessionMode.emit('updated');
        Main.screenShield.emit('locked-changed');
    } else if (observed === 2) {
        dialog._promptBox.visible = true;
        prompt._entryArea.visible = true;
        adjustment.value = .25;
        adjustment.emit('notify::value');
        adjustment.value = 1;
        adjustment.emit('notify::value');
        const event = {type: () => 1, get_key_symbol() { throw new Error('Key value must not be read'); }};
        if (prompt.emit('captured-event', event) !== false)
            throw new Error('The phase observer intercepted a key');
        entry.clutter_text.emit('insert-text');
        entry.clutter_text.emit('insert-text');
        prompt.emit('next');
        prompt.emit('verification-complete');
        Main.sessionMode.isLocked = false;
        Main.sessionMode.emit('updated');
        Main.screenShield.locked = false;
        Main.screenShield.emit('locked-changed');
    }
}, 50);
if (!disconnected || !actor.destroyed || onscreen.cb)
    throw new Error('Leaked guide or frame handler');
""")
            result = subprocess.run(["gjs", "-m", str(path / "check.mjs")],
                                    capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_feedback_spool_reports_relative_timestamps_only(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "frames.jsonl"
            path.write_text("[999000, 998000, 90]\n[1010000, 1009000, 89.99]\n[1030000, 0, 90]\n[")
            self.assertEqual(read_compositor_frames(path, 1.0), [
                {"feedback_s": .01, "hardware_s": .009, "hz": 89.99},
                {"feedback_s": .03, "hardware_s": None, "hz": 90},
            ])

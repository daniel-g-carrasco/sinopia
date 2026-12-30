"""Measure the reversible brightness policy without opening the real panel or session."""
from dataclasses import replace
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

TOOLS = Path(__file__).resolve().parents[1] / "tools"
with patch.object(sys, "path", [str(TOOLS), *sys.path]):
    from brightness_policy import Curve, Policy

try:
    from gi.repository import Gio, GLib
except ImportError:
    Gio = GLib = None

if Gio:
    with patch.object(sys, "path", [str(TOOLS), *sys.path]):
        SERVER = runpy.run_path(TOOLS / "brightness-preview.py")

CURVE = Curve(**json.loads((TOOLS / "brightness-curve.json").read_text()))


def make_shell_peer(root, main):
    (root / "config.mjs").write_text("export const PACKAGE_VERSION = '51.2';\n")
    (root / "main.mjs").write_text(main)
    source = (TOOLS / "brightness-shell.js").read_text()
    source = source.replace("resource:///org/gnome/shell/misc/config.js", "./config.mjs")
    source = source.replace("resource:///org/gnome/shell/ui/main.js", "./main.mjs")
    source = source.replace("/run/sinopia-brightness/", f"{root}/")
    source = source.replace("await displayConfig()", "Main.testDisplay")
    (root / "shell.js").write_text(source)


class BrightnessPolicy(unittest.TestCase):
    def test_curve_bounds_and_dark_minimum_with_zero_correction(self):
        self.assertEqual(CURVE.ambient(0.1), 0)
        self.assertEqual(CURVE.ambient(20000), 1)
        self.assertEqual(CURVE.raw(CURVE.ambient(30)), 82)
        policy = Policy(CURVE, 210)
        self.assertEqual(policy.step(0, .6, 0, False, .3)["raw_target"], 210)
        settled = policy.step(3, .6, None, False, .3)
        self.assertEqual(settled["raw_target"], 1)
        self.assertLess(settled["manual_offset"], 0)

    def test_user_offset_is_held_across_changes_in_lux(self):
        policy = Policy(CURVE, 82)
        policy.step(0, 30, None, False, .3)
        manual = policy.step(3, 30, .42, False, .3)
        brighter = policy.step(4, 100, None, False, .3)
        self.assertEqual(manual["manual_offset"], brighter["manual_offset"])
        self.assertEqual(manual["manual_offset"], .15)
        self.assertEqual(brighter["raw_target"], CURVE.raw(.63))

    def test_both_idle_edges_ramp_and_reversing_keeps_the_current_level(self):
        policy = Policy(CURVE, 300)
        policy.step(0, 10000, None, False, .3)
        initial = policy.step(3, 10000, None, True, .3)
        mid = policy.step(4, 10000, None, True, .3)
        reverse = policy.step(4, 10000, None, False, .3)
        awake = policy.step(6, 10000, None, False, .3)
        self.assertEqual(initial["raw_target"], 300)
        self.assertEqual(mid["raw_target"], reverse["raw_target"])
        self.assertGreater(mid["raw_target"], CURVE.raw(.3))
        self.assertLess(mid["raw_target"], 300)
        self.assertEqual(awake["raw_target"], 300)
        policy.step(8, 10000, None, True, .3)
        self.assertEqual(policy.step(10, 10000, None, True, .3)["raw_target"], CURVE.raw(.3))

    def test_invalid_curve_fails_instead_of_guessing(self):
        with self.assertRaises(ValueError):
            replace(CURVE, points=[[10, 0], [1, 1]])


@unittest.skipUnless(Gio, "PyGObject is needed for the brightness preview")
class BrightnessPreview(unittest.TestCase):
    def make_panel(self, path):
        path.mkdir()
        (path / "max_brightness").write_text(str(CURVE.panel_max))
        (path / "brightness").write_text("90\n")

    def test_panel_refuses_crossed_writes_and_restores_original(self):
        with tempfile.TemporaryDirectory() as parent:
            path = Path(parent) / "panel"
            self.make_panel(path)
            panel = SERVER["Panel"](path, CURVE)
            panel.write(1)
            self.assertEqual(panel.read(), 1)
            (path / "brightness").write_text("42\n")
            with self.assertRaisesRegex(RuntimeError, "Another process"):
                panel.write(20)
            self.assertEqual(panel.read(), 42)
            self.assertTrue(panel.restore())
            self.assertEqual(panel.read(), 90)

    def test_brightness_diagnostics_keep_counts_and_discard_messages(self):
        count = SERVER["shell_brightness_diagnostics"]
        messages = [
            "Object MetaBacklightSysfs x has been already disposed",
            "Argument string may not be null\n_setState@" "brightnessManager.js:209",
            "Argument string may not be null elsewhere",
            "Unrelated private journal message",
        ]
        output = "\n".join(json.dumps({"MESSAGE": message}) for message in messages)
        runner = Mock(run=Mock(return_value=Mock(stdout=output)))
        with patch.dict(count.__globals__, subprocess=runner):
            self.assertEqual(count(1000, 1000), {"disposed_backlight": 1, "null_brightness_state": 1})
        self.assertIn("_COMM=gnome-shell", runner.run.call_args.args[0])

    def test_confirmed_adapter_releases_guide_only_after_helper_has_closed(self):
        trial_type = SERVER["Trial"]
        trial = trial_type.__new__(trial_type)
        trial.ending = trial.adaptive = False
        trial.original_settings = [-1, -1]
        trial.handoff_until = 0
        trial.state = {}
        trial.idle_at = 150
        trial.child = None
        trial.session = Mock()
        trial.session.get_cached_property.side_effect = {
            "Active": GLib.Variant("b", True), "LockedHint": GLib.Variant("b", False)}.get
        trial.attach_helper = Mock()
        trial.attach_helper.poll.side_effect = [None, 0]
        trial.attach_helper.stdin.closed = False
        trial.mode, trial.seconds = "brightness", 60
        namespace = trial_type.exchange.__globals__
        with tempfile.TemporaryDirectory() as work, patch.dict(
                namespace, RUNTIME=Path(work), subprocess=Mock()) as fixtures:
            with self.assertRaises(RuntimeError):
                trial.exchange(False, 1, .5, -1)
            trial.attach_helper.stdin.write.assert_not_called()
            self.assertEqual(trial.exchange(True, 1, .5, -1), (True, -1))
            trial.attach_helper.stdin.write.assert_called_once_with(namespace["BRIGHTNESS_ATTACH_ACK"])
            trial.attach_helper.stdin.close.assert_called_once()
            fixtures["subprocess"].Popen.assert_not_called()
            trial.attach_helper.stdin.closed = True
            trial.exchange(True, 2, .5, -1)
            fixtures["subprocess"].Popen.assert_called_once()

    @unittest.skipUnless(shutil.which("gjs"), "GJS is needed to exercise the Shell adapter transport")
    def test_peer_gjs_takes_and_returns_the_fake_panel(self):
        schema = Gio.SettingsSchemaSource.get_default()
        if not schema or not all(schema.lookup(name, True) for name in
                                 ("org.gnome.settings-daemon.plugins.power", "org.gnome.desktop.session")):
            self.skipTest("GNOME settings schemas are needed for the memory-only peer")
        with tempfile.TemporaryDirectory() as parent:
            root = Path(parent)
            panel = root / "panel"
            self.make_panel(panel)
            make_shell_peer(root, """
import GLib from 'gi://GLib';
export let writes = 0;
class Scale {
    setBacklight() { writes++; }
    syncWithBacklight() { return true; }
}
const scale = new Scale();
scale.value = .3;
scale.monitor = {get_monitors() { throw new Error('Test detected a direct monitor read'); }};
export const brightnessManager = {
    globalScale: {value: .3},
    scales: [scale],
    autoBrightnessTarget: .7,
    dimming: false,
    connect: () => 1,
    disconnect: () => {},
    _sync: () => scale.setBacklight(),
    _saveBrightnesses: () => {},
};
export const sessionMode = {isLocked: false};
export const testDisplay = {
    get_cached_property(name) {
        if (name === 'Backlight')
            return new GLib.Variant('(uaa{sv})', [1, [{
                connector: new GLib.Variant('s', 'DSI-1'),
                active: new GLib.Variant('b', true), max: new GLib.Variant('i', 300),
            }]]);
        return new GLib.Variant('i', 0);
    },
};
globalThis.global = {backend: {get_core_idle_monitor: () => ({get_idletime: () => 20})}};
""")
            (root / "peer.mjs").write_text("""
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import {attach} from './shell.js';
import {brightnessManager as manager, writes} from './main.mjs';
const settings = new Gio.Settings({schema_id: 'org.gnome.settings-daemon.plugins.power'});
settings.set_boolean('ambient-enabled', true);
settings.set_boolean('idle-dim', true);
await attach();
let tookOver = false;
let restored = false;
await new Promise(resolve => {
    GLib.timeout_add(GLib.PRIORITY_DEFAULT, 20, () => {
        const off = !settings.get_boolean('ambient-enabled') && !settings.get_boolean('idle-dim');
        if (off) {
            tookOver = true;
            manager.scales[0].setBacklight();
            if (writes !== 0 || manager.scales[0].syncWithBacklight())
                throw new Error('Shell write path was not suspended');
        } else if (tookOver && manager.globalScale.value === .3 && writes === 0) {
            // No private _sync() was forced at release, and the native hook is back.
            manager.scales[0].setBacklight();
            restored = writes === 1 && manager.scales[0].syncWithBacklight();
            resolve();
            return GLib.SOURCE_REMOVE;
        }
        return GLib.SOURCE_CONTINUE;
    });
    GLib.timeout_add(GLib.PRIORITY_DEFAULT, 3500, () => {
        resolve();
        return GLib.SOURCE_REMOVE;
    });
});
if (!restored)
    throw new Error('Shell did not restore. takeover=' + tookOver + ' scale=' + manager.globalScale.value + ' writes=' + writes);
""")
            login = Mock()
            login.call_sync.return_value = GLib.Variant("(o)", ("/session",))
            properties = {"Active": GLib.Variant("b", True), "LockedHint": GLib.Variant("b", False),
                          "HasAmbientLight": GLib.Variant("b", True), "LightLevelUnit": GLib.Variant("s", "lux"),
                          "LightLevel": GLib.Variant("d", .4)}
            session, sensor = Mock(), Mock()
            for item in (session, sensor):
                item.get_cached_property.side_effect = properties.get
                item.get_name_owner.return_value = ":1.1"
            namespace = SERVER["Trial"].run.__globals__
            fake_probe = Mock()
            seen = set()

            def poll():
                raw = int((panel / "brightness").read_text())
                seen.add(raw)
                return 0 if raw == 1 else None

            fake_probe.poll.side_effect = poll
            clock = time.monotonic
            launched = []
            try:
                def start_peer():
                    launched.append(subprocess.Popen(
                        ["gjs", "-m", str(root / "peer.mjs")],
                        env=dict(os.environ, GSETTINGS_BACKEND="memory"), stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE, text=True))
                    return GLib.SOURCE_REMOVE

                with patch.dict(namespace, RUNTIME=root, PANEL=panel), \
                     patch.dict(SERVER["Trial"].__init__.__globals__, system_proxy=Mock(side_effect=[login, session, sensor])):
                    trial = SERVER["Trial"](replace(CURVE, takeover_s=.2), "brightness", 60, True,
                                            "fake", os.getuid(), root, socket_path=root / "shell.sock")
                    trial.start_deadline = clock() + 4
                    GLib.idle_add(start_peer)
                    def launch_probe(_argv, env=None):
                        return fake_probe
                    launcher = Mock(Popen=launch_probe)
                    with patch.dict(namespace, subprocess=launcher):
                        # GLib runs the real EXTERNAL-authenticated private D-Bus service.
                        trial.run()
                    trial.child = None
                child = launched[0]
                out, err = child.communicate(timeout=5)
                self.assertEqual(child.returncode, 0, (out, err, trial.report, trial.error, seen))
                self.assertIsNone(trial.error)
                self.assertTrue(trial.restored)
                self.assertTrue(trial.report["panel_restored"])
                self.assertEqual(int((panel / "brightness").read_text()), 90)
                self.assertIn(1, seen)
                self.assertEqual([call.args[0] for call in sensor.call_sync.call_args_list],
                                 ["ClaimLight", "ReleaseLight"])
            finally:
                for child in launched:
                    if child.poll() is None:
                        child.kill()
                        child.communicate()

    @unittest.skipUnless(shutil.which("gjs"), "GJS is required to exercise the Shell failure")
    def test_unlock_guide_error_reaches_report_without_touching_brightness_manager(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            make_shell_peer(root, """
import GLib from 'gi://GLib';
export const brightnessManager = new Proxy({}, {
    get() { throw new Error('Unlock attempted to access the brightness manager'); },
});
export const sessionMode = {isLocked: false};
export const testDisplay = {get_cached_property: () => new GLib.Variant('i', 0)};
globalThis.global = {};
""")
            guide = root / "guide.mjs"
            diagnostic = 'Unrecognized parameter "affectsInputRegion"'
            guide.write_text(f"export async function collectUnlock() {{ throw new Error({diagnostic!r}); }}\n")
            (root / "peer.mjs").write_text("""
import GLib from 'gi://GLib';
import {attach} from './shell.js';
await attach();
await new Promise(resolve => {
    GLib.timeout_add(GLib.PRIORITY_DEFAULT, 250, () => {
        resolve();
        return GLib.SOURCE_REMOVE;
    });
});
""")
            login = Mock()
            login.call_sync.return_value = GLib.Variant("(o)", ("/session",))
            session = Mock()
            namespace = SERVER["Trial"].run.__globals__
            launched = []

            def start_peer():
                launched.append(subprocess.Popen(
                    ["gjs", "-m", str(root / "peer.mjs")], stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, text=True))
                return GLib.SOURCE_REMOVE

            try:
                with patch.dict(namespace, RUNTIME=root, system_proxy=Mock(side_effect=[login, session])):
                    trial = SERVER["Trial"](CURVE, "unlock", 90, False, "fake", os.getuid(), root,
                                            unlock_module_uri=guide.as_uri(), socket_path=root / "shell.sock")
                    trial.start_deadline = time.monotonic() + 3
                    GLib.idle_add(start_peer)
                    trial.run()
                    trial.cleanup()
                out, err = launched[0].communicate(timeout=5)
                self.assertEqual(launched[0].returncode, 0, out + err)
                report = json.loads((root / "unlock-guide-result.json").read_text())
                self.assertEqual(report["shell_error"], diagnostic)
                self.assertEqual(report["error"], f"GNOME Shell: {diagnostic}")
                self.assertIsNone(trial.child)
                self.assertFalse(report["guide_mapped"])
            finally:
                for child in launched:
                    if child.poll() is None:
                        child.kill()
                        child.communicate()

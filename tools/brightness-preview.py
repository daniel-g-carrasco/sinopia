#!/usr/bin/python3 -B
# SPDX-License-Identifier: GPL-3.0-or-later
"""Run the reversible Sinopia brightness preview around the existing guided probe."""
import argparse
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from gi.repository import Gio, GLib

from brightness_policy import Curve, Policy
from desktop_session import (
    BRIGHTNESS_ATTACH_ACK, BRIGHTNESS_ATTACH_FAILED, POWER_SCHEMA, active_session, shell_module_links, user_command,
)
from unlock_guide import UnlockGuide
from unlock_probes import EXPERIMENTS

KIT = Path(__file__).resolve().parent
RUNTIME = Path("/run/sinopia-brightness")
PANEL = Path("/sys/class/backlight/panel")
KEYS = ("ambient-enabled", "idle-dim")
PATH = "/org/sinopia/BrightnessTrial"
IFACE = "org.sinopia.BrightnessTrial"
PROTOCOL = """
<node><interface name="org.sinopia.BrightnessTrial">
<method name="GetTrial">
  <arg direction="out" type="b"/><arg direction="out" type="u"/>
  <arg direction="out" type="s"/><arg direction="out" type="u"/>
  <arg direction="out" type="s"/><arg direction="out" type="as"/>
</method>
<method name="Begin">
  <arg name="old_settings" direction="in" type="ai"/>
  <arg name="blanking_seconds" direction="in" type="u"/>
  <arg name="idle_cap" direction="in" type="d"/>
</method>
<method name="Exchange">
  <arg name="live" direction="in" type="b"/><arg name="idle_seconds" direction="in" type="d"/>
  <arg name="slider" direction="in" type="d"/><arg name="manual" direction="in" type="d"/>
  <arg name="continue_trial" direction="out" type="b"/><arg name="level" direction="out" type="d"/>
</method>
<method name="GetUnlock"><arg direction="out" type="b"/><arg direction="out" type="s"/></method>
<method name="Guide">
  <arg name="power_mode" direction="in" type="i"/><arg name="locked" direction="in" type="b"/>
  <arg name="mapped" direction="in" type="b"/><arg name="presented" direction="in" type="b"/>
  <arg name="frames" direction="in" type="a(ttd)"/><arg name="markers" direction="in" type="a(ts)"/>
  <arg name="continue_trial" direction="out" type="b"/><arg name="message" direction="out" type="s"/>
</method>
<method name="Failed"><arg name="message" direction="in" type="s"/></method>
<method name="Restored"><arg direction="in" type="b"/></method>
</interface></node>
"""


def restore_settings(values):
    settings = Gio.Settings.new(POWER_SCHEMA)
    for key, value in zip(KEYS, values):
        if value == -1:
            settings.reset(key)
        else:
            settings.set_boolean(key, bool(value))
    Gio.Settings.sync()
    for key, value in zip(KEYS, values):
        restored = settings.get_user_value(key)
        if (-1 if restored is None else int(restored.get_boolean())) != value:
            return False
    return True


def system_proxy(name, path, interface):
    return Gio.DBusProxy.new_for_bus_sync(Gio.BusType.SYSTEM, Gio.DBusProxyFlags.DO_NOT_AUTO_START,
                                          None, name, path, interface, None)


def property_value(proxy, name):
    value = proxy.get_cached_property(name)
    return value.unpack() if value is not None else None


def shell_brightness_diagnostics(uid, started):
    """Count the two native warnings without copying arbitrary journal messages."""
    args = ["journalctl", "--boot", "--no-pager", "--output=json", "--output-fields=MESSAGE",
            "--since", f"@{started:.6f}", f"_UID={uid}", "_COMM=gnome-shell"]
    try:
        journal = subprocess.run(args, text=True, capture_output=True, timeout=1.5, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    counts = {"disposed_backlight": 0, "null_brightness_state": 0}
    for line in journal.stdout.splitlines():
        try:
            message = json.loads(line).get("MESSAGE", "")
        except ValueError:
            continue
        if not isinstance(message, str):
            continue
        counts["disposed_backlight"] += "Object MetaBacklightSysfs" in message and "has been already disposed" in message
        counts["null_brightness_state"] += ("Argument string may not be null" in message and "_setState" in message
                                             and "brightnessManager.js" in message)
    return counts


class Panel:
    def __init__(self, path, curve):
        self.file = path / "brightness"
        if int((path / "max_brightness").read_text()) != curve.panel_max:
            raise RuntimeError("Unexpected backlight range")
        self.initial = self.read()
        if not curve.panel_min <= self.initial <= curve.panel_max:
            raise RuntimeError("Panel must be on at the start of the preview")
        self.expected = self.initial
        self.touched = False

    def read(self):
        return int(self.file.read_text())

    def write(self, value):
        if self.read() != self.expected:
            raise RuntimeError("Another process changed the panel brightness during the preview")
        if value != self.expected:
            self.touched = True
            self.file.write_text(f"{value}\n")
            self.expected = value
        if self.read() != value:
            raise RuntimeError("Panel brightness did not match the requested value")

    def restore(self):
        if self.touched:
            self.file.write_text(f"{self.initial}\n")
        return self.read() == self.initial


class Trial:
    def __init__(self, curve, mode, seconds, adaptive, session, uid, report_dir, attach_command=None,
                 experiment="baseline", drm_trace=False, unlock_module_uri="", socket_path=None):
        self.curve, self.mode, self.seconds = curve, mode, seconds
        self.adaptive, self.uid, self.report_dir = adaptive, uid, report_dir
        self.attach_command = attach_command
        self.attach_helper = None
        self.started_wall = time.time()
        self.experiment = experiment
        self.drm_trace = drm_trace
        self.unlock_module_uri = unlock_module_uri
        self.socket_path = socket_path or RUNTIME / "control"
        self.guide = UnlockGuide(RUNTIME, seconds, experiment) if mode == "unlock" else None
        self.loop = GLib.MainLoop()
        self.node = Gio.DBusNodeInfo.new_for_xml(PROTOCOL)
        self.child = self.connection = self.panel = self.policy = self.original_settings = None
        self.claimed = self.ending = self.restored = False
        self.last_contact = time.monotonic()
        self.start_deadline = self.last_contact + 30
        self.handoff_until = 0.0
        self.done_deadline = math.inf
        self.error = None
        self.state = {}
        self.report = {"case": mode, "adaptive": adaptive, "panel_restored": None, "settings_restored": None}

        login = system_proxy("org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager")
        seat_path, = login.call_sync("GetSession", GLib.Variant("(s)", (session,)),
                                     Gio.DBusCallFlags.NONE, 1500, None).unpack()
        self.session = system_proxy("org.freedesktop.login1", seat_path, "org.freedesktop.login1.Session")
        self.sensor = None
        if adaptive:
            self.sensor = system_proxy("net.hadess.SensorProxy", "/net/hadess/SensorProxy", "net.hadess.SensorProxy")
            if (not self.sensor.get_name_owner() or not property_value(self.sensor, "HasAmbientLight")
                    or property_value(self.sensor, "LightLevelUnit") != "lux"):
                raise RuntimeError("The Sinopia light sensor is unavailable")

    def accept(self, _server, connection):
        if self.connection is not None:
            return False
        register = getattr(connection, "register_object_with_closures2", connection.register_object)
        register(PATH, self.node.interfaces[0], self.on_call, None, None)
        self.connection = connection
        return True

    def on_call(self, _bus, _name, _path, _interface, method, parameters, call):
        try:
            if method == "GetTrial":
                result = GLib.Variant("(bususas)", (self.adaptive, self.curve.panel_tick_ms,
                                                   self.curve.panel_connector, self.curve.panel_max,
                                                   POWER_SCHEMA, KEYS))
            elif method == "GetUnlock":
                result = GLib.Variant("(bs)", (self.guide is not None, self.unlock_module_uri))
            elif method == "Guide":
                result = GLib.Variant("(bs)", self.guide_exchange(*parameters.unpack()))
            elif method == "Begin":
                if self.guide is not None:
                    raise RuntimeError("The Shell used the brightness interface for an unlock trial")
                keys, delay, cap = parameters.unpack()
                self.begin(keys, delay, cap)
                result = None
            elif method == "Exchange":
                result = GLib.Variant("(bd)", self.exchange(*parameters.unpack()))
            elif method == "Failed":
                message, = parameters.unpack()
                self.shell_failed(message)
                result = None
            else:
                acknowledged, = parameters.unpack()
                if not self.ending:
                    self.finish("The Shell adapter exited before the measurement finished")
                self.restored = acknowledged
                result = None
            call.return_value(result)
        except (OSError, RuntimeError, GLib.Error, ValueError) as error:
            reason = str(error) if type(error) is RuntimeError else type(error).__name__
            self.finish(f"Brightness lease stopped during {method}. {reason}")
            if method == "Exchange":
                call.return_value(GLib.Variant("(bd)", (False, -1.0)))
            elif method == "Guide":
                call.return_value(GLib.Variant("(bs)", (False, "")))
            else:
                call.return_dbus_error(IFACE + ".Failed", "Brightness preview stopped")

    def begin(self, keys, blanking_seconds, cap):
        if (self.ending or self.original_settings is not None or len(keys) != len(KEYS)
                or any(x not in (-1, 0, 1) for x in keys) or not 0 <= cap <= 1):
            raise RuntimeError("Invalid trial settings")
        self.original_settings = keys
        if self.adaptive:
            with (self.report_dir / "brightness-settings-before.json").open("x") as out:
                json.dump(dict(zip(KEYS, keys)), out)
                out.write("\n")
        self.idle_cap = cap
        self.idle_at = (blanking_seconds * self.curve.idle_delay_fraction if blanking_seconds
                        else self.curve.idle_delay_if_blanking_disabled_s)
        self.report["idle_threshold_s"] = self.idle_at
        self.last_contact = time.monotonic()
        self.handoff_until = self.last_contact + 0.5
        if self.adaptive:
            self.sensor.call_sync("ClaimLight", None, Gio.DBusCallFlags.NONE, 1000, None)
            self.claimed = True

    def shell_failed(self, message):
        if "shell_error" not in self.report:
            error = " ".join(message.split())[:300] or "Unknown adapter error"
            self.report["shell_error"] = error
            diagnostic = f"GNOME Shell: {error}"
            self.finish(diagnostic)
            self.error = diagnostic
            if self.attach_helper is not None and self.attach_helper.poll() is None:
                self.notify_attachment(BRIGHTNESS_ATTACH_FAILED)

    def notify_attachment(self, marker):
        channel = self.attach_helper.stdin
        if not channel.closed:
            try:
                channel.write(marker)
                channel.close()
            except BrokenPipeError:
                # The helper already stopped listening. Keep the error from the Shell.
                pass

    def attachment_ready(self):
        if self.attach_helper is None:
            return True
        confirmation = self.attach_helper.stdin
        status = self.attach_helper.poll()
        if status is None:
            self.notify_attachment(BRIGHTNESS_ATTACH_ACK)
            # Wait until Looking Glass has closed and the virtual keyboard is gone.
            return False
        if status != 0 or not confirmation.closed:
            raise RuntimeError("The Shell attachment helper did not finish successfully")
        return True

    def start_probe(self, environment):
        args = [sys.executable, "-B", str(KIT / "desktop-feel.py"), self.mode, str(self.seconds)]
        if self.mode == "unlock":
            args.extend(["--experiment", self.experiment])
            if self.drm_trace:
                args.append("--drm-trace")
        self.child = subprocess.Popen(args, env=dict(os.environ, **environment))

    def guide_exchange(self, mode, locked, mapped, presented, frames, markers):
        if self.ending:
            return False, ""
        if self.guide is None or property_value(self.session, "Active") is not True:
            raise RuntimeError("The unlock guide needs the active GNOME session")
        self.last_contact = time.monotonic()
        if not self.attachment_ready():
            return True, ""
        message = self.guide.update(mode, locked, mapped, presented, frames, markers)
        if self.guide.origin is not None and self.child is None:
            self.start_probe({"SINOPIA_UNLOCK_STATE": str(RUNTIME / "state.json")})
        return True, message

    def exchange(self, live, idle, slider, manual):
        if self.ending:
            return False, -1.0
        if (self.original_settings is None or property_value(self.session, "Active") is not True
                or property_value(self.session, "LockedHint") is True
                or not live or not math.isfinite(idle) or idle < 0
                or not 0 <= slider <= 1 or not -1 <= manual <= 1):
            raise RuntimeError("The tablet must stay in the active, unlocked session with its panel on")
        now = self.last_contact = time.monotonic()
        if not self.attachment_ready():
            return True, -1.0
        if now < self.handoff_until:
            return True, -1.0
        state = {"slider_live": round(slider, 5), "idle_seconds": round(idle, 3),
                 "idle_threshold_s": self.idle_at}
        output = -1.0
        if self.adaptive:
            lux = property_value(self.sensor, "LightLevel")
            if not self.sensor.get_name_owner() or lux is None or not math.isfinite(lux) or lux < 0:
                raise RuntimeError("The settled light level is unavailable")
            if self.panel is None:
                self.panel = Panel(PANEL, self.curve)
                self.policy = Policy(self.curve, self.panel.initial)
            state.update(self.policy.step(now, lux, manual if manual >= 0 else None,
                                          idle >= self.idle_at, self.idle_cap))
            self.panel.write(state["raw_target"])
            output = ((state["raw_target"] - self.curve.panel_min) /
                      (self.curve.panel_max - self.curve.panel_min))
        if state != self.state:
            temporary = RUNTIME / "state.new"
            temporary.write_text(json.dumps(state), encoding="utf-8")
            temporary.replace(RUNTIME / "state.json")
            self.state = state
        if self.child is None:
            self.start_probe({"SINOPIA_BRIGHTNESS_STATE": str(RUNTIME / "state.json")})
        return True, output

    def finish(self, error=None):
        if self.ending:
            return
        self.error = error
        self.ending = True
        self.done_deadline = time.monotonic() + 1.0
        if self.panel is not None:
            try:
                self.report["panel_initial"] = self.panel.initial
                self.report["panel_restored"] = self.panel.restore()
            except (OSError, ValueError):
                self.report["panel_restored"] = False
        if error and self.child is not None and self.child.poll() is None:
            self.child.terminate()

    def tick(self):
        now = time.monotonic()
        if self.ending:
            helper_done = self.attach_helper is None or self.attach_helper.poll() is not None
            if (self.restored and helper_done) or now >= self.done_deadline:
                self.loop.quit()
                return GLib.SOURCE_REMOVE
        elif self.attach_helper is not None and self.attach_helper.poll() not in (None, 0):
            self.finish("Automatic Shell attachment failed. See the trial standard error")
        elif self.child is not None:
            status = self.child.poll()
            if status is not None:
                self.finish("Guided measurement failed" if status else None)
            elif now - self.last_contact > 1:
                self.finish("Lost the Shell adapter")
        elif self.guide is not None and self.guide.lost():
            self.finish("The unlock guide was not mapped and presented by GNOME Shell. No samples were taken")
        elif now >= self.start_deadline and (self.guide is None or self.guide.deadline is None):
            self.finish("The Shell adapter did not start within 30 seconds")
        elif self.original_settings is not None and now - self.last_contact > 2:
            self.finish("The Shell adapter did not complete setup")
        return GLib.SOURCE_CONTINUE

    def run(self):
        auth = Gio.DBusAuthObserver()
        auth.connect("allow-mechanism", lambda _auth, mechanism: mechanism == "EXTERNAL")
        auth.connect("authorize-authenticated-peer",
                     lambda _auth, _stream, creds: creds is not None and creds.get_unix_user() == self.uid)
        server = Gio.DBusServer.new_sync(f"unix:path={self.socket_path}", Gio.DBusServerFlags.NONE,
                                         Gio.dbus_generate_guid(), auth, None)
        self.socket_path.chmod(0o666)
        server.connect("new-connection", self.accept)
        server.start()
        sources = [GLib.timeout_add(100, self.tick)]
        for sig in (signal.SIGINT, signal.SIGTERM):
            sources.append(GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig,
                                                lambda: self.finish("Preview interrupted") or GLib.SOURCE_REMOVE))
        try:
            if self.attach_command:
                self.attach_helper = subprocess.Popen(self.attach_command, stdin=subprocess.PIPE)
                print("Attaching the Shell adapter. Leave the tablet untouched until the guided window opens.", flush=True)
            self.loop.run()
        finally:
            self.finish()
            if self.attach_helper is not None:
                if not self.attach_helper.stdin.closed:
                    self.attach_helper.stdin.close()
                if self.attach_helper.poll() is None:
                    self.attach_helper.terminate()
                    try:
                        self.attach_helper.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        self.attach_helper.kill()
                        self.attach_helper.wait()
                self.report["shell_attach_exit"] = self.attach_helper.returncode
            for source_id in sources:
                source = GLib.MainContext.default().find_source_by_id(source_id)
                if source is not None:
                    source.destroy()
            server.stop()
            self.socket_path.unlink(missing_ok=True)
            if self.claimed and self.sensor.get_name_owner():
                try:
                    self.sensor.call_sync("ReleaseLight", None, Gio.DBusCallFlags.NONE, 300, None)
                except GLib.Error:
                    pass

    def cleanup(self):
        if self.adaptive and self.original_settings is not None:
            if not self.restored:
                restore = user_command(self.uid, sys.executable, "-B", str(KIT / "brightness-preview.py"),
                                       "_restore", *map(str, self.original_settings))
                try:
                    self.restored = subprocess.run(restore, timeout=1.2, check=False).returncode == 0
                except (OSError, subprocess.SubprocessError):
                    self.restored = False
            self.report["settings_restored"] = self.restored
        if self.child is not None and self.child.poll() is None:
            try:
                self.child.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.child.kill()
                self.child.wait()
        if self.attach_command:
            self.report["shell_brightness_diagnostics"] = shell_brightness_diagnostics(self.uid, self.started_wall)
        self.report["error"] = self.error
        name = "brightness-preview-result.json"
        if self.guide is not None:
            name = "unlock-guide-result.json"
            self.report.update(guide_mapped=self.guide.mapped, guide_presented=self.guide.presented,
                               experiment=self.experiment)
        with (self.report_dir / name).open("x") as out:
            json.dump(self.report, out, indent=2)
            out.write("\n")


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "_restore":
        values = [int(x) for x in sys.argv[2:]]
        return 0 if all(x in (-1, 0, 1) for x in values) and restore_settings(values) else 1
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=("light-control", "light-adaptive", "idle-control", "idle-adaptive", "unlock"))
    parser.add_argument("seconds", type=int)
    parser.add_argument("--experiment", choices=EXPERIMENTS, default="baseline")
    parser.add_argument("--drm-trace", action="store_true")
    args = parser.parse_args()
    if not (12 if args.case == "unlock" else 30) <= args.seconds <= 300:
        parser.error("invalid duration for this case")
    if args.case != "unlock" and (args.experiment != "baseline" or args.drm_trace):
        parser.error("experiments and DRM tracing require unlock mode")
    reports = os.environ.get("TABLET_REPORT_DIR")
    if os.geteuid() != 0 or not reports or os.environ.get("TABLET_JOURNAL_POLICY") != "trial":
        parser.error("run through tablet-run.sh run --filtered-journal")
    session, uid = active_session()
    if not session or not uid:
        parser.error("start with the GNOME desktop unlocked")
    curve = Curve(**json.loads((KIT / "brightness-curve.json").read_text()))
    mode = "unlock" if args.case == "unlock" else (
        "brightness" if args.case.startswith("light-") else "idle-dim-control")
    RUNTIME.mkdir(mode=0o755)
    try:
        with shell_module_links(KIT) as (adapter, guide):
            attach_command = [sys.executable, "-B", str(KIT / "shell-attach.py"), session, str(uid), str(adapter)]
            trial = Trial(curve, mode, args.seconds, args.case.endswith("-adaptive"), session, uid, Path(reports),
                          attach_command=attach_command, experiment=args.experiment, drm_trace=args.drm_trace,
                          unlock_module_uri=guide.as_uri() if mode == "unlock" else "",
                          socket_path=RUNTIME / f"{adapter.stem}.sock")
            try:
                trial.run()
            finally:
                trial.cleanup()
        if trial.error:
            print(trial.error, file=sys.stderr)
        return int(bool(trial.error) or False in (trial.report["settings_restored"], trial.report["panel_restored"]))
    finally:
        for name in ("state.json", "state.new", "unlock-frames.jsonl", "unlock-markers.jsonl"):
            (RUNTIME / name).unlink(missing_ok=True)
        RUNTIME.rmdir()


if __name__ == "__main__":
    sys.exit(main())

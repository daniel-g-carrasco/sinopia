#!/usr/bin/python3 -B
# SPDX-License-Identifier: GPL-3.0-or-later
"""Guided Sinopia brightness and unlock measurements with reversible comparisons."""
import argparse
from contextlib import contextmanager, ExitStack
from collections import Counter
import json
import math
import os
from pathlib import Path
import re
import signal
from statistics import median, quantiles
import subprocess
import sys
import time

from desktop_guidance import boot_clock, cues_for, cue_text
from desktop_session import POWER_SCHEMA, active_session, command, user_command
from unlock_guide import compositor_metrics, read_compositor_frames, read_unlock_markers
from unlock_probes import DrmTrace, EXPERIMENTS, drm_gap_summary, exclusive_trial, experiment, task_state

PERIOD = 0.2
SYS = Path("/sys")
PROC = Path("/proc")
PANEL = SYS / "class/backlight/panel"
SENSOR = "net.hadess.SensorProxy"
DISPLAY = "org.gnome.Mutter.DisplayConfig"
LOGIN = "org.freedesktop.login1"
# Only these numbers, and no arbitrary kernel log text, go into the raw report.
RAW_PERIODIC = re.compile(r"\blight_sensor\(5\)\s*:\s*(\d+)\((\d+)\)")
RAW_FIRST = re.compile(r"\bLight Sensor\s*:\s*lux=(\d+)\b")
LABEL = re.compile(r"[A-Za-z0-9_-]{1,48}\Z")
SERVICE = re.compile(r"(sinopia-[A-Za-z0-9_-]+)\.service$")
PRESENT = re.compile(r"\bFrame ([0-9]+) for [^\r\n]+ presented\b")
DISCARD = re.compile(r"\bFrame for [^\r\n]+ discarded\b")
EVENTS = (
    ("kernel", "panel_power_on", r"\bpanel_power_on:.*\btook \d+ ms"),
    ("kernel", "panel_sleep_out", r"\bpanel_sleep_out:.*\btook \d+ ms"),
    ("kernel", "touch_resume_start", r"\bhimax_chip_common_late_resume: START\b"),
    ("kernel", "touch_resume_end", r"\bhimax_chip_common_late_resume: END\b"),
    ("kernel", "suspend_entry", r"\bPM: suspend entry"),
    ("kernel", "suspend_exit", r"\bPM: suspend exit"),
    ("kernel", "gpu_resume", r"\b(?:sgpu|amdgpu)\b.*\b(?:resume|resuming)\b"),
    ("kernel", "gpu_fault", r"\b(?:sgpu|amdgpu|drm)\b.*\b(?:timeout|fault|reset|error)\b"),
    ("kernel", "panel_transition", r"\b(?:panel|decon|dsim)\b.*\b(?:unblank|blank|enable|disable|resume|suspend)\b"),
    ("shell", "shader", r"\bshader\b.*\b(?:cache|compile|compiling|compilation|linking)\b|\bcompil\w*\b.*\bshader\b"),
    ("shell", "discarded_flip", r"\bPage flip discarded\b"),
    ("gdm", "authentication_started", r"\b(?:starting|started|beginning) authentication\b"),
    ("gdm", "authentication_succeeded", r"\bauthentication (?:succeeded|successful)\b"),
    ("gdm", "session_started", r"\bsession opened\b|\bsession started\b"),
    ("gdm", "authentication_failure", r"\bauthentication fail\w*\b"),
    ("keyring", "keyring_unlock", r"\bunlock"),
    ("service", "service_resume", r"\b(?:resume|resumed|resuming|wake|woke|unblank)\b"),
)
EVENTS = tuple((scope, kind, re.compile(pattern, re.I)) for scope, kind, pattern in EVENTS)


def finite(value):
    return value if isinstance(value, (float, int)) and math.isfinite(value) else None


def read_value(path, convert=str):
    try:
        return convert(path.read_text().strip())
    except (OSError, ValueError):
        return None


def proxy(bus, name, path, interface):
    from gi.repository import Gio, GLib

    try:
        return Gio.DBusProxy.new_for_bus_sync(
            bus, Gio.DBusProxyFlags.DO_NOT_AUTO_START, None, name, path, interface, None)
    except GLib.Error:
        return None


def prop(obj, key):
    value = obj.get_cached_property(key) if obj and obj.get_name_owner() else None
    return value.unpack() if value is not None else None


def poll_clock(duration, interval=PERIOD):
    start = boot_clock()
    next_tick = start
    while next_tick < start + duration:
        now = boot_clock()
        if now >= start + duration:
            break
        if next_tick > now:
            time.sleep(next_tick - now)
            if boot_clock() >= start + duration:
                break
        yield
        next_tick = max(next_tick + interval, boot_clock())


def slider_state(GLib, state):
    try:
        raw = state.read_bytes()
        value = GLib.Variant.new_from_bytes(GLib.VariantType.new("a(sssssd)"), GLib.Bytes.new(raw), False)
        # With one saved monitor Shell's global slider equals this monitor scale.
        # Avoid guessing which of several stored identifiers is active.
        if value.is_normal_form() and value.n_children() == 1:
            level = value.get_child_value(0).get_child_value(5).get_double()
            if 0 <= level <= 1:
                return level
    except (OSError, ValueError):
        pass
    return None


@contextmanager
def temporary_idle_dim(settings, enabled):
    if enabled and settings is None:
        raise RuntimeError("GNOME power settings are unavailable")
    if not enabled or not settings.get_boolean("idle-dim"):
        yield None
        return
    original = settings.get_user_value("idle-dim")
    if not settings.set_boolean("idle-dim", False):
        raise RuntimeError("Could not temporarily disable idle dimming")
    try:
        yield original
    finally:
        if original is None:
            settings.reset("idle-dim")
        elif not settings.set_value("idle-dim", original):
            raise RuntimeError("Could not restore idle dimming")


def desktop_observer(mode, duration, trial):
    import gi
    from gi.repository import Gio, GLib

    # Ask the user's manager for the session socket, without publishing its environment.
    for line in (command("systemctl", "--user", "show-environment") or "").splitlines():
        if line.startswith("WAYLAND_DISPLAY="):
            value = line.partition("=")[2]
            if re.fullmatch(r"wayland-\d+", value):
                os.environ["WAYLAND_DISPLAY"] = value
    gi.require_version("Gtk", "4.0")
    from gi.repository import Gtk

    context = GLib.MainContext.default()
    display = proxy(Gio.BusType.SESSION, DISPLAY, "/org/gnome/Mutter/DisplayConfig", DISPLAY)
    if prop(display, "PowerSaveMode") != 0 or not Gtk.init_check():
        sys.exit("Start with the panel on and the GNOME desktop unlocked")
    saved = Path(GLib.get_user_data_dir()) / "gnome-shell/brightnesses"
    schema_source = Gio.SettingsSchemaSource.get_default()
    settings = Gio.Settings.new(POWER_SCHEMA) if schema_source and schema_source.lookup(POWER_SCHEMA, True) else None

    window = Gtk.Window(title="Prova Sinopia")
    window.set_default_size(360, 100)
    label = Gtk.Label(wrap=True)
    label.set_margin_top(12)
    label.set_margin_bottom(12)
    label.set_margin_start(16)
    label.set_margin_end(16)
    window.set_child(label)
    origin = boot_clock() + 5
    label.set_label(cue_text(mode, duration, -5, trial))
    window.present()

    stop = False

    def stop_observer(*_):
        nonlocal stop
        stop = True
        return True

    window.connect("close-request", stop_observer)
    signal.signal(signal.SIGTERM, stop_observer)
    signal.signal(signal.SIGINT, stop_observer)
    current_message = label.get_label()
    preview = mode == "idle-dim-preview"
    original_dim = settings.get_boolean("idle-dim") if settings else None
    with temporary_idle_dim(settings, preview) as previous_user_dim:
        if preview:
            Gio.Settings.sync()
        try:
            # Include the five-second lead-in and leave time for the sampler to finish.
            for _ in poll_clock(duration + 8):
                while context.pending():
                    context.iteration(False)
                if stop:
                    break
                now = boot_clock()
                elapsed = now - origin
                message = cue_text(mode, duration, elapsed, trial)
                if message != current_message:
                    if message is None:
                        # During wake and unlock our surface produces no redraws.
                        window.set_visible(False)
                    else:
                        label.set_label(message)
                    current_message = message
                report = {"boottime": now, "power_save_mode": prop(display, "PowerSaveMode")}
                if window.get_mapped() and elapsed < 0:
                    report["origin"] = origin
                if mode != "unlock":
                    report["slider_saved"] = slider_state(GLib, saved)
                    report["ambient_enabled"] = settings.get_boolean("ambient-enabled") if settings else None
                    report["idle_dim"] = settings.get_boolean("idle-dim") if settings else None
                    report["idle_dim_original"] = original_dim
                print(json.dumps(report), flush=True)
        finally:
            window.destroy()
    if preview:
        Gio.Settings.sync()
        restored = settings.get_boolean("idle-dim") == original_dim
        if original_dim:
            restored = restored and settings.get_user_value("idle-dim") == previous_user_dim
        print(json.dumps({"boottime": boot_clock(), "idle_dim_restored": restored}), flush=True)


class Desktop:
    """Only numeric/boolean GNOME values cross from the user's session."""
    def __init__(self, mode, duration, uid, trial):
        self.process = None
        self.last = {}
        self.pending = b""
        if uid is not None:
            try:
                self.process = subprocess.Popen(
                    user_command(uid, "env", "GDK_BACKEND=wayland", sys.executable, "-B",
                                 str(Path(__file__).resolve()), "_desktop", mode, str(duration), trial),
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                )
                os.set_blocking(self.process.stdout.fileno(), False)
            except (OSError, KeyError):
                self.process = None

    def snapshot(self):
        if self.process is not None:
            try:
                data = os.read(self.process.stdout.fileno(), 8192)
            except BlockingIOError:
                data = b""
            self.pending += data
            lines = self.pending.split(b"\n")
            self.pending = lines.pop()
            if lines:
                self.last = json.loads(lines[-1])
        if boot_clock() - self.last.get("boottime", -math.inf) <= 3 * PERIOD:
            return {key: self.last.get(key) for key in ("power_save_mode", "slider_saved", "ambient_enabled", "idle_dim", "idle_dim_original")}
        return {}

    def start_time(self):
        for _ in poll_clock(8):
            self.snapshot()
            origin = self.last.get("origin")
            if origin is not None and boot_clock() < origin:
                return origin
            if self.process is None or self.process.poll() is not None:
                break
        raise RuntimeError("Could not show the trial window in the active GNOME session")

    def close(self, wait_for_restore=False):
        if self.process is None:
            return False
        try:
            if not wait_for_restore:
                self.process.terminate()
            self.process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.process.terminate()
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        finally:
            self.snapshot()
            self.process.stdout.close()
        return self.last.get("idle_dim_restored") is True


class ShellDesktop:
    """The privileged sampler consumes the state reported by the Shell guide."""
    process = None

    def __init__(self, path):
        self.path = path
        self.last = {}

    def snapshot(self):
        self.last = read_value(self.path, json.loads) or {}
        fresh = boot_clock() - self.last.get("boottime", -math.inf) <= 3 * PERIOD
        return {"power_save_mode": self.last.get("power_save_mode") if fresh else None, "shell_guide": True}

    def start_time(self):
        state = self.snapshot()
        origin = self.last.get("guide_origin", 0)
        if (self.last.get("guide_mapped") is not True or self.last.get("guide_presented") is not True
                or state["power_save_mode"] != 0 or origin <= boot_clock()):
            raise RuntimeError("GNOME Shell did not confirm presentation of the unlock guide. No samples were taken")
        return origin

    def close(self, wait_for_restore=False):
        return False


def read_panel():
    return {name: read_value(PANEL / name, int)
            for name in ("brightness", "actual_brightness", "max_brightness", "bl_power")}


def frequency_sources():
    cpus = sorted((SYS / "devices/system/cpu/cpufreq").glob("policy*"))
    cpus = [p for p in cpus if re.fullmatch(r"policy\d+", p.name)]
    candidates = {}
    for path in (SYS / "class/devfreq").glob("*"):
        if re.search(r"gpu|mali", path.name, re.I):
            real = path.resolve()
            candidates[real] = real.parent.parent
    dpm = set()
    for card in (SYS / "class/drm").glob("card[0-9]*"):
        if not re.fullmatch(r"card\d+", card.name):
            continue
        device = (card / "device").resolve()
        clocks = list((device / "devfreq").glob("*"))
        for path in clocks:
            candidates[path.resolve()] = device
        if not clocks and (device / "pp_dpm_sclk").is_file():
            dpm.add(device)
    return cpus, sorted(candidates.items()), sorted(dpm)


def freq_data(cpus, gpus, dpm):
    output = {"cpufreq": {}, "gpu": {}}
    for path in cpus:
        actual = read_value(path / "cpuinfo_cur_freq", int)
        governor = read_value(path / "scaling_governor")
        output["cpufreq"][path.name] = {
            "khz": actual if actual is not None else read_value(path / "scaling_cur_freq", int),
            "source": "cpuinfo_cur_freq" if actual is not None else "scaling_cur_freq",
            "max_khz": read_value(path / "scaling_max_freq", int),
            "effective_min_khz": read_value(path / "scaling_min_freq", int),
            "user_min_khz": read_value(path / "user_min_freq", int),
            "governor": governor if governor and LABEL.fullmatch(governor) else None,
        }
    for index, (path, device) in enumerate(gpus):
        governor = read_value(path / "governor")
        runtime = read_value(device / "power/runtime_status")
        output["gpu"][f"gpu{index}"] = {
            "source": "devfreq", "runtime_status": runtime if runtime and LABEL.fullmatch(runtime) else None,
            "hz": read_value(path / "cur_freq", int) if runtime != "suspended" else None,
            "max_hz": read_value(path / "max_freq", int),
            "governor": governor if governor and LABEL.fullmatch(governor) else None,
        }
    for index, device in enumerate(dpm, start=len(gpus)):
        runtime = read_value(device / "power/runtime_status")
        levels = read_value(device / "pp_dpm_sclk") if runtime != "suspended" else None
        active = re.search(r"^\s*\d+:\s+(\d+)Mhz\s+\*", levels or "", re.I | re.M)
        output["gpu"][f"gpu{index}"] = {
            "source": "pp_dpm_sclk", "runtime_status": runtime if runtime and LABEL.fullmatch(runtime) else None,
            "hz": int(active[1]) * 1000000 if active else None, "governor": None,
        }

    return output


def proc_label(name, cgroup):
    for line in (cgroup or "").splitlines():
        for segment in line.split("/"):
            service = SERVICE.fullmatch(segment)
            if service:
                return service[1]
    if name == "gnome-shell" or re.fullmatch(r"gdm(?:-[A-Za-z0-9_-]+)?", name):
        return name
    return name if name.startswith("sinopia-") and LABEL.fullmatch(name) else None


class ProcessCPU:
    def __init__(self, policies=(), uid=None):
        self.uid = uid
        self.cpu_policy = {int(cpu): path.name for path in policies
                           for cpu in (read_value(path / "related_cpus") or "").split() if cpu.isdecimal()}
        self.schedstats = read_value(PROC / "sys/kernel/sched_schedstats", int) == 1
        self.leaders = {}
        self.previous_clocks = {}
        self.ticks = os.sysconf("SC_CLK_TCK")
        self.last_scan = -math.inf
        self.proc_names = {}
        self.previous = {}
        self.previous_time = None
        self.aliases = {}

    def sample(self, now):
        if now - self.last_scan >= 1:
            self.proc_names = {}
            for path in PROC.iterdir():
                if path.name.isdecimal():
                    name = read_value(path / "comm")
                    if name:
                        label = proc_label(name, read_value(path / "cgroup"))
                        if label:
                            self.proc_names[path.name] = label
            self.last_scan = now
        current = {}
        current_clocks = {}
        output = {}
        self.leaders = {}
        for pid, label in self.proc_names.items():
            path = PROC / pid
            try:
                _, generation, fields = task_state(path / "stat")
                ticks = int(fields[11]) + int(fields[12])
            except (OSError, ValueError, IndexError):
                continue
            key = (pid, generation)
            alias = self.aliases.setdefault(key, f"{label}_{len(self.aliases) + 1}")
            current[key] = ticks
            if label == "gnome-shell" and len(fields) > 36 and fields[36].isdecimal():
                cpu = int(fields[36])
                leader = {"last_cpu": cpu, "policy": self.cpu_policy.get(cpu)}
                try:
                    leader["active_session"] = path.stat().st_uid == self.uid if self.uid is not None else None
                except OSError:
                    leader["active_session"] = None
                clamp_values = re.findall(r"^\s*(effective uclamp\.(?:min|max))\s*:\s*(\d+)\s*$",
                                          read_value(path / "sched") or "", re.M)
                leader.update({field.replace(" ", "_").replace(".", "_"): int(value)
                               for field, value in clamp_values})
                if self.schedstats:
                    clocks = (read_value(path / "schedstat") or "").split()
                    if len(clocks) >= 2 and all(value.isdecimal() for value in clocks[:2]):
                        current_clocks[key] = tuple(map(int, clocks[:2]))
                        previous = self.previous_clocks.get(key)
                        if previous is not None and all(now >= before for now, before in zip(current_clocks[key], previous)):
                            runtime, wait = (round((now - before) / 1e6, 3)
                                             for now, before in zip(current_clocks[key], previous))
                            leader.update(runtime_ms=runtime, runnable_wait_ms=wait)
                self.leaders[alias] = leader
            before = self.previous.get(key)
            if before is not None and before <= ticks and now > self.previous_time:
                output[alias] = round(100 * (ticks - before) / self.ticks / (now - self.previous_time), 1)
        self.previous = current
        self.previous_clocks = current_clocks
        self.previous_time = now
        return output


def journal_events(origin_wall, end_wall, mode):
    args = ["journalctl", "--boot", "--no-pager", "--output=json", "--output-fields=MESSAGE,_TRANSPORT,_COMM,_SYSTEMD_UNIT,_SYSTEMD_USER_UNIT",
            "--since", f"@{origin_wall:.6f}", "--until", f"@{end_wall:.6f}"]
    if mode == "brightness":
        args += ["--dmesg"]
    events = []
    last_sensor_sample = None
    try:
        journal = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    except OSError:
        return events, False
    with journal:
        for line in journal.stdout:
            try:
                item = json.loads(line)
                elapsed = round(int(item["__REALTIME_TIMESTAMP"]) / 1e6 - origin_wall, 3)
                message = item["MESSAGE"]
                if not isinstance(message, str):
                    continue
            except (KeyError, ValueError, TypeError):
                continue
            event = classify_message(item, message, elapsed, mode)
            if event:
                sample_clock = event.get("sensor_event_clock_s")
                if sample_clock is not None:
                    if sample_clock == last_sensor_sample:
                        continue
                    last_sensor_sample = sample_clock
                events.append(event)
    return events, journal.returncode == 0


def classify_message(item, message, elapsed, mode):
    transport = item.get("_TRANSPORT")
    if mode == "brightness":
        if transport != "kernel":
            return None
        raw = RAW_PERIODIC.search(message)
        if raw and int(raw[2]):
            return {"t_s": elapsed, "event": "raw_lux", "value": int(raw[1]), "source": "shub_periodic",
                    "sensor_event_clock_s": round(int(raw[2]) / 1e9, 6)}
        raw = RAW_FIRST.search(message)
        if raw:
            return {"t_s": elapsed, "event": "raw_lux", "value": int(raw[1]), "source": "shub_enable"}
        return None
    comm = item.get("_COMM", "")
    unit = item.get("_SYSTEMD_USER_UNIT", item.get("_SYSTEMD_UNIT", ""))
    label = proc_label(comm, "/" + unit) if isinstance(comm, str) and isinstance(unit, str) else None
    if transport == "kernel":
        scope = "kernel"
    elif comm == "gnome-shell":
        scope = "shell"
        if PRESENT.search(message) or DISCARD.search(message):
            return {"t_s": elapsed, "event": "presented" if PRESENT.search(message) else "discarded"}
    elif comm in ("gnome-keyring-d", "gnome-keyring-daemon"):
        scope = "keyring"
    elif label and label.startswith("gdm"):
        scope = "gdm"
    elif label and label.startswith("sinopia-"):
        scope = "service"
    else:
        return None
    for category, kind, pattern in EVENTS:
        if category == scope and pattern.search(message):
            result = {"t_s": elapsed, "event": kind}
            if kind == "suspend_entry":
                depth = re.search(r"\bPM: suspend entry \((s2idle|shallow|deep)\)", message)
                if depth:
                    result["mode"] = depth[1]
            if kind in ("panel_power_on", "panel_sleep_out"):
                result["driver_ms"] = int(re.search(r"\btook (\d+) ms", message)[1])
            if scope == "service":
                result["service"] = label
            return result
    return None


def steps(rows, field):
    points = [(row["t_s"], row[field]) for row in rows if row.get(field) is not None]
    changes = [abs(b[1] - a[1]) for a, b in zip(points, points[1:]) if b[1] != a[1]]
    return {"samples": len(points), "changes": len(changes),
            "median_step": round(median(changes), 3) if changes else None,
            "largest_step": round(max(changes), 3) if changes else None}


def phase_settling(rows, field, start, end):
    """Time from the cue to the last change before a two-second stable tail."""
    points = [row for row in rows if start <= row["t_s"] <= end and row.get(field) is not None]
    if not points or end - points[-1]["t_s"] > 2 * PERIOD:
        return {"status": "missing"}
    changed = [b["t_s"] for a, b in zip(points, points[1:]) if b[field] != a[field]]
    if not changed:
        return {"status": "no-observed-change"}
    if points[-1]["t_s"] - changed[-1] < 2:
        return {"status": "not-settled"}
    return {"status": "settled", "from_cue_s": round(changed[-1] - start, 3),
            "from_first_observed_change_s": round(changed[-1] - changed[0], 3)}


def brightness_summary(rows, raw, cues, end):
    fields = ("offered_lux", "brightness", "actual_brightness", "slider_saved")
    comparison = any("slider_live" in row for row in rows)
    if comparison:
        fields += ("slider_live", "raw_target", "idle_weight")
    result = {field: steps(rows, field) for field in fields}
    if comparison:
        zero = [row for row in rows if row.get("slider_live") == 0]
        result["slider_zero"] = {"samples": len(zero),
                                 "lowest_requested": min((row["brightness"] for row in zero
                                                          if row.get("brightness") is not None), default=None),
                                 "lowest_actual": min((row["actual_brightness"] for row in zero
                                                       if row.get("actual_brightness") is not None), default=None)}
    result["raw_lux"] = steps(raw, "value")
    result["phases"] = {}
    for a, b in zip(cues, cues[1:] + [{"t_s": end}]):
        start, stop = a["t_s"], b["t_s"]
        phase = {field: phase_settling(rows, field, start, stop) for field in fields}
        if comparison:
            window = [row for row in rows if start - PERIOD <= row["t_s"] <= stop]
            phase["panel_steps"] = steps(window, "brightness")
        result["phases"][a["event"]] = phase
    return result


def panel_state(row):
    mode = row.get("power_save_mode")
    if mode in (0, 1, 2, 3):
        return "mutter", mode == 0
    blank = row.get("bl_power")
    return ("bl_power", blank == 0) if blank is not None and not row.get("shell_guide") else (None, None)


def unlock_workload(rows):
    shell = []
    policies = {}
    gpus = {}
    for row in rows:
        cpu = row.get("cpu_pct_one_core", {})
        owners = [label for label, leader in row.get("shell_leader", {}).items() if leader.get("active_session")]
        candidates = owners or [label for label in cpu if label.startswith("gnome-shell_")]
        if len(candidates) == 1 and candidates[0] in cpu:
            shell.append(cpu[candidates[0]])
        for name, sample in row.get("cpufreq", {}).items():
            khz, cap = sample.get("khz"), sample.get("max_khz")
            if khz is not None:
                policies.setdefault(name, []).append((khz, cap))
        for name, sample in row.get("gpu", {}).items():
            states = gpus.setdefault(name, Counter())
            states[sample.get("runtime_status") or "unknown"] += 1
    return {
        "samples": len(rows),
        "shell_cpu_samples": len(shell),
        "shell_at_least_90_pct_one_core": sum(value >= 90 for value in shell),
        "shell_p90_pct_one_core": round(quantiles(shell, n=10, method="inclusive")[-1], 2) if len(shell) >= 2 else None,
        "cpu_policies": {name: {"samples": len(values), "median_khz": median(khz for khz, _ in values),
                                "at_least_99_pct_of_cap": sum(khz >= .99 * cap for khz, cap in values if cap)}
                         for name, values in policies.items()},
        "gpu_runtime_states": gpus,
    }


def unlock_summary(rows, events, drm=(), compositor=(), phase_markers=()):
    active = [row for row in rows if panel_state(row)[1] is True]
    transitions = []
    for before, after in zip(rows, rows[1:]):
        source, on = panel_state(after)
        if on is True and panel_state(before) == (source, False):
            transitions.append({"t_s": after["t_s"], "source": source})
    panel_on = [item["t_s"] for item in transitions]
    panel_off = [after["t_s"] for before, after in zip(rows, rows[1:])
                 if panel_state(before)[1] is True and panel_state(after)[1] is False]
    boot_to_mono = {row["t_s"]: row["mono_s"] for row in rows}
    unlocked = [after["t_s"] for before, after in zip(rows, rows[1:])
                if before.get("locked") is True and after.get("locked") is False]
    frame_counts = Counter(ev["event"] for ev in events if ev["event"] in ("presented", "discarded"))
    intervals = []

    def interval(name, start, end):
        intervals.append({"window": name, "from_s": start, "to_s": end, "elapsed_s": round(end - start, 3)})

    resume = sorted({event["t_s"] for event in events
                     if event["event"] in ("suspend_exit", "logind_resumed")})
    unlock_windows = []
    compositor_windows = []
    presented = [event["t_s"] for event in events if event["event"] == "presented"]
    for on in panel_on:
        prior = [t for t in resume if on - 5 <= t <= on]
        if prior:
            interval("kernel-resume-to-display-on", prior[-1], on)
        off = next((t for t in panel_off if t > on), math.inf)
        after = [t for t in unlocked if on <= t < off]
        if after:
            unlock_windows.append((on, after[0]))
            compositor_windows.append((boot_to_mono[on], boot_to_mono[after[0]], boot_to_mono.get(off, math.inf)))
            interval("display-on-to-unlocked-includes-owner", on, after[0])
            first_frame = next((t for t in presented if on <= t <= after[0]), None)
            if first_frame is not None:
                interval("display-on-to-first-logged-presentation", on, first_frame)
    # Passive frame-clock logs, if already available. A gap can also mean no redraw.
    for start, end in zip(presented, presented[1:]):
        if any(on <= start < end <= off for on, off in unlock_windows):
            interval("presented-frame-gap-during-unlock", start, end)
    sleep_gaps = []
    for before, after in zip(rows, rows[1:]):
        sleep_gap = after["t_s"] - before["t_s"] - (after["mono_s"] - before["mono_s"])
        if sleep_gap >= 2 * PERIOD:
            sleep_gaps.append({"to_s": after["t_s"], "suspended_s": round(sleep_gap, 3)})
        if (panel_state(before)[1] is True and panel_state(after)[1] is True and
                2 * PERIOD <= after["t_s"] - before["t_s"] and
                after["mono_s"] - before["mono_s"] >= 2 * PERIOD):
            interval("sampler-gap-not-frame-time", before["t_s"], after["t_s"])
    busiest = sorted(active, key=lambda row: sum(row.get("cpu_pct_one_core", {}).values()), reverse=True)[:4]
    locked_windows = [row for row in rows if any(on <= row["t_s"] <= off for on, off in unlock_windows)]
    on_unlocked = [row for row in active if row.get("locked") is False]
    return {"panel_on": transitions, "unlocked_s": unlocked, "resume_indications_s": resume,
            "unlock_workload": unlock_workload(locked_windows),
            "display_on_unlocked_workload": unlock_workload(on_unlocked),
            "suspend_gaps": sleep_gaps, "frame_events": dict(frame_counts) if frame_counts else None,
            "drm_delivery_gaps": drm_gap_summary(drm, [(boot_to_mono[on], boot_to_mono[off])
                                                       for on, off in unlock_windows]),
            "compositor_frames": compositor_metrics(compositor, compositor_windows, markers=phase_markers, samples=rows),
            "slowest_intervals": sorted(intervals, key=lambda item: item["elapsed_s"], reverse=True)[:4],
            "busiest_samples_not_frame_times": [
                {"t_s": row["t_s"], "cpu_pct_one_core": row.get("cpu_pct_one_core", {})}
                for row in busiest if row.get("cpu_pct_one_core")]}


def main(mode, duration, trial, trace_requested):
    target = os.environ.get("TABLET_REPORT_DIR")
    if not target or os.environ.get("TABLET_JOURNAL_POLICY") != "trial":
        sys.exit("Run this trial through tablet-run.sh run --filtered-journal")
    report_dir = Path(target)
    result = {"experiment": trial, "settings": [], "drm_trace": {"status": "disabled"}, "completed": False}

    def stop(_signal, _frame):
        raise SystemExit("Trial interrupted")

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        with ExitStack() as session_scope, ExitStack() as stack:
            if mode == "unlock":
                session_scope.enter_context(exclusive_trial(Path("/run/sinopia-unlock.lock")))
            measure(mode, duration, trial, trace_requested, report_dir, stack, result)
        result["completed"] = True
    finally:
        if mode == "unlock":
            with (report_dir / "unlock-experiment.json").open("x") as out:
                json.dump(result, out, indent=2)
                out.write("\n")


def measure(mode, duration, trial, trace_requested, report_dir, stack, result):
    from gi.repository import Gio, GLib

    context = GLib.MainContext.default()
    session, uid = active_session()
    preview_state = os.environ.get("SINOPIA_BRIGHTNESS_STATE")
    unlock_state = os.environ.get("SINOPIA_UNLOCK_STATE") if mode == "unlock" else None
    if mode == "unlock" and not unlock_state:
        raise RuntimeError("Run unlock through the GNOME Shell guide")
    sensor = login_session = None
    signals = []
    last_light_signal = None
    origin = None
    light_trial = mode != "unlock"
    if light_trial:
        sensor = proxy(Gio.BusType.SYSTEM, SENSOR, "/net/hadess/SensorProxy", SENSOR)
        if sensor:
            def light_changed(_proxy, changed, _invalidated):
                nonlocal last_light_signal
                if changed.lookup_value("LightLevel") is not None:
                    last_light_signal = boot_clock()
            sensor.connect("g-properties-changed", light_changed)
        print("Follow the countdown in the trial window.", flush=True)
    else:
        login = proxy(Gio.BusType.SYSTEM, LOGIN, "/org/freedesktop/login1", LOGIN + ".Manager")
        if login:
            def prepare_sleep(_proxy, _sender, name, parameters):
                if name == "PrepareForSleep" and origin is not None and boot_clock() >= origin:
                    signals.append({"t_s": round(boot_clock() - origin, 3),
                                    "event": "logind_prepare_sleep" if parameters.unpack()[0] else "logind_resumed"})
            login.connect("g-signal", prepare_sleep)
            if session:
                try:
                    path = login.call_sync("GetSession", GLib.Variant("(s)", (session,)), Gio.DBusCallFlags.NONE, 500, None).unpack()[0]
                    login_session = proxy(Gio.BusType.SYSTEM, LOGIN, path, LOGIN + ".Session")
                except GLib.Error:
                    pass
        cpus, gpus, dpm = frequency_sources()
        process_cpu = ProcessCPU(cpus, uid)
        if trial not in ("baseline", "auth-pause"):
            experiment(stack, trial, result["settings"], PROC, uid, cpus,
                       {device for _, device in gpus}.union(dpm))
        if result["settings"] and all(item["before"] == item["applied"] for item in result["settings"]):
            result["no_change"] = True
        print("Follow the screen-off and unlock instructions in the trial window.", flush=True)
    cues = []
    schedule = cues_for(mode, duration, trial)
    idle_seen = activity_seen = False
    rows = []
    trace_roots = (SYS / "kernel/tracing/instances", SYS / "kernel/debug/tracing/instances")
    trace = DrmTrace(next((root for root in trace_roots if root.is_dir()), None) if trace_requested else None)
    if trace_requested:
        stack.enter_context(trace.capture(result["drm_trace"]))
    observer = ShellDesktop(Path(unlock_state)) if unlock_state else Desktop(mode, duration, uid, trial)
    preview = mode == "idle-dim-preview"
    completed = False
    try:
        origin = observer.start_time()
        if unlock_state:
            result.update(guide_mapped=observer.last["guide_mapped"], guide_presented=observer.last["guide_presented"])
            print("Unlock guide mapped and presented by GNOME Shell.", flush=True)
        remaining = origin - boot_clock()
        if remaining > 0:
            time.sleep(remaining)
        wall = time.time()
        monotonic = time.monotonic()
        trace.start(result["drm_trace"])
        with (report_dir / f"{mode}-samples.jsonl").open("x", buffering=1) as samples:
            for _ in poll_clock(max(0, duration - (boot_clock() - origin))):
                while context.pending():
                    context.iteration(False)
                now = boot_clock()
                elapsed = round(now - origin, 3)
                while schedule and elapsed >= schedule[0][0]:
                    _, label = schedule.pop(0)
                    cues.append({"t_s": elapsed, "event": label})
                row = {"t_s": elapsed, "mono_s": round(time.monotonic() - monotonic, 3),
                       **read_panel(), **observer.snapshot()}
                if observer.process is not None and observer.process.poll() is not None and elapsed < duration - PERIOD:
                    raise RuntimeError("The trial window closed before the measurement finished")
                if light_trial:
                    row["offered_lux"] = finite(prop(sensor, "LightLevel")) if prop(sensor, "LightLevelUnit") == "lux" else None
                    row["offered_last_change_age_s"] = round(now - last_light_signal, 3) if last_light_signal is not None else None
                    if preview_state:
                        row.update(read_value(Path(preview_state), json.loads) or {})
                    idle = row.get("idle_seconds")
                    if trial == "idle-comparison" and idle is not None:
                        if not idle_seen and idle >= row["idle_threshold_s"]:
                            cues.append({"t_s": elapsed, "event": "idle-threshold"})
                            idle_seen = True
                        elif idle_seen and not activity_seen and idle < 1:
                            cues.append({"t_s": elapsed, "event": "user-active"})
                            activity_seen = True
                else:
                    row["locked"] = prop(login_session, "LockedHint")
                    row.update(freq_data(cpus, gpus, dpm))
                    row["cpu_pct_one_core"] = process_cpu.sample(time.monotonic())
                    if process_cpu.leaders:
                        row["shell_leader"] = process_cpu.leaders
                rows.append(row)
                print(json.dumps(row), file=samples)
        drm = trace.finish(result["drm_trace"], monotonic)
        completed = True
    finally:
        try:
            stack.close()
        finally:
            restored = observer.close(wait_for_restore=preview and completed)
    wall_end = time.time()
    compositor = []
    phase_markers = []
    if unlock_state:
        # Give the already-presented final frames one batch interval to reach the supervisor.
        time.sleep(2 * PERIOD)
        compositor = read_compositor_frames(Path(unlock_state).with_name("unlock-frames.jsonl"), monotonic)
        phase_markers = read_unlock_markers(Path(unlock_state).with_name("unlock-markers.jsonl"), monotonic)
    events, journal_ok = journal_events(wall, wall_end, "brightness" if light_trial else mode)
    events = sorted(events + signals, key=lambda event: event["t_s"])
    if light_trial:
        summary = brightness_summary(rows, events, cues, duration)
    else:
        summary = unlock_summary(rows, events, drm, compositor, phase_markers)
        if unlock_state:
            summary.update(guide_mapped=result["guide_mapped"], guide_presented=result["guide_presented"])
            summaries = summary["compositor_frames"]
            summary["compositor_feedback"] = ("recorded" if any(item["presented"] for item in summaries)
                                               else "no-feedback" if summaries else "no-unlock-windows")
            if compositor:
                with (report_dir / "unlock-presented.jsonl").open("x") as out:
                    for row in compositor:
                        print(json.dumps(row), file=out)
            if phase_markers:
                with (report_dir / "unlock-phases.jsonl").open("x") as out:
                    for row in phase_markers:
                        print(json.dumps(row), file=out)
        if drm:
            with (report_dir / "unlock-drm.jsonl").open("x") as out:
                for row in drm:
                    print(json.dumps(row), file=out)
    summary.update({"mode": mode, "duration_s": duration, "sample_period_s": PERIOD,
                    "journal_read": journal_ok, "wall_started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(wall))})
    if preview:
        summary["idle_dim_restored"] = restored
    with (report_dir / f"{mode}-events.jsonl").open("x") as out:
        for row in sorted(events + cues, key=lambda event: event["t_s"]):
            print(json.dumps(row), file=out)
    with (report_dir / f"{mode}-summary.json").open("x") as out:
        json.dump(summary, out, indent=2)
        out.write("\n")
    print(json.dumps(summary), flush=True)
    if preview and not restored:
        sys.exit("Could not verify restoration of idle dimming. Check the original value in the sample report.")


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "_desktop":
        desktop_observer(sys.argv[2], float(sys.argv[3]), sys.argv[4])
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("mode", choices=("brightness", "unlock", "idle-dim-control", "idle-dim-preview"))
        parser.add_argument("seconds", type=int)
        parser.add_argument("--experiment", choices=EXPERIMENTS, default="baseline")
        parser.add_argument("--drm-trace", action="store_true", help="collect event delivery in a private tracefs instance")
        args = parser.parse_args()
        if not 12 <= args.seconds <= 300:
            parser.error("duration must be 12–300 seconds")
        if args.mode != "unlock" and (args.drm_trace or args.experiment != "baseline"):
            parser.error("experiments and DRM tracing require unlock mode")
        if args.mode == "unlock" and not os.environ.get("SINOPIA_UNLOCK_STATE"):
            launcher = str(Path(__file__).with_name("brightness-preview.py"))
            command_line = [sys.executable, "-B", launcher, "unlock", str(args.seconds),
                            "--experiment", args.experiment]
            if args.drm_trace:
                command_line.append("--drm-trace")
            os.execv(sys.executable, command_line)
        trial = args.experiment
        if os.environ.get("SINOPIA_BRIGHTNESS_STATE"):
            trial = {"brightness": "brightness-comparison", "idle-dim-control": "idle-comparison"}.get(args.mode, trial)
        main(args.mode, args.seconds, trial, args.drm_trace)

# SPDX-License-Identifier: GPL-3.0-or-later
"""Temporary unlock comparisons and an optional isolated DRM timing capture."""
from collections import defaultdict
from contextlib import contextmanager, ExitStack
import fcntl
from functools import partial
from pathlib import Path
import os
import re
import subprocess
import time

EXPERIMENTS = ("baseline", "shell-uclamp", "cpu-floor", "cpu-governor", "gpu-delay",
               "gpu-awake", "input-priority", "auth-pause")
VBLANK = re.compile(r"(\d+\.\d+):\s+drm_vblank_event_delivered:\s+file=\S+,\s*crtc=(\d+),\s*seq=(\d+)")


@contextmanager
def exclusive_trial(path):
    fd = os.open(path, os.O_CREAT | os.O_NOFOLLOW | os.O_RDONLY, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("An unlock trial is already running") from None
        yield
    finally:
        os.close(fd)


def read_setting(path, convert):
    return convert(path.read_text().strip())


def write_setting(path, value):
    path.write_text(f"{value}\n")


def temporary_value(stack, report, label, read, write, desired):
    original = read()
    item = {"knob": label, "before": original, "applied": original}
    report.append(item)
    if original == desired:
        item["restored"] = original
        return

    def restore():
        try:
            if read() != original:
                write(original)
            item["restored"] = read()
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            item["restored"] = None
        if item["restored"] != original:
            raise RuntimeError(f"Could not verify restoration of {label}")

    stack.callback(restore)
    write(desired)
    item["applied"] = read()
    if item["applied"] != desired:
        raise RuntimeError(f"Could not verify requested value of {label}")


def task_state(path):
    head, sep, tail = path.read_text().rpartition(")")
    if not sep or "(" not in head:
        raise ValueError("Malformed task stat")
    fields = tail.split()
    return head.partition("(")[2], int(fields[19]), fields


def task_setting(task, read, write):
    path = task / "stat"
    identity = task_state(path)[:2]

    def check():
        try:
            same_task = task_state(path)[:2] == identity
        except FileNotFoundError:
            same_task = False
        if not same_task:
            raise RuntimeError("The selected task exited or changed identity")

    def get():
        check()
        value = read(int(task.name))
        check()
        return value

    def put(value):
        check()
        write(int(task.name), value)
        check()

    return get, put


def clamp(pid, value=None):
    command = ["uclampset", "-p", str(pid)]
    if value is not None:
        command.extend(["-m", str(value[0]), "-M", str(value[1])])
    output = subprocess.run(command, capture_output=True, text=True, timeout=1, check=True).stdout
    if value is None:
        match = re.search(r"min:\s*(\d+)\s+max:\s*(\d+)", output)
        if not match:
            raise RuntimeError("Task utilization clamp is unavailable")
        return tuple(map(int, match.groups()))


def set_priority(pid, value):
    os.setpriority(os.PRIO_PROCESS, pid, value)


def experiment(stack, name, report, proc, uid, policies, gpu_devices):
    """Apply one comparison before showing the window. Restoration is in the caller's scope."""
    if name in ("baseline", "auth-pause"):
        return
    if name in ("shell-uclamp", "input-priority"):
        if name == "shell-uclamp" and uid is None:
            raise RuntimeError("Could not identify the active GNOME session")
        candidates = []
        for task in proc.iterdir():
            if not task.name.isdecimal():
                continue
            try:
                matches = ((task / "comm").read_text().strip() == "gnome-shell" and task.stat().st_uid == uid
                           if name == "shell-uclamp" else
                           any("sinopia-screen-input.service" in line.split("/")
                               for line in (task / "cgroup").read_text().splitlines()))
            except OSError:
                continue
            if matches:
                candidates.append(task)
        if len(candidates) != 1:
            raise RuntimeError(f"{name} requires exactly one matching task")
        task = candidates[0]
        if name == "shell-uclamp":
            read, write = task_setting(task, clamp, clamp)
            low, high = read()
            desired = (min(max(low, 768), high), high)
        else:
            read, write = task_setting(task, lambda pid: os.getpriority(os.PRIO_PROCESS, pid), set_priority)
            desired = min(read() + 5, 19)
        temporary_value(stack, report, name, read, write, desired)
        return
    settings = []
    if name in ("cpu-floor", "cpu-governor"):
        for policy in policies:
            if name == "cpu-governor":
                if "performance" not in (policy / "scaling_available_governors").read_text().split():
                    raise RuntimeError("The performance governor is unavailable on a CPU policy")
                settings.append((policy / "scaling_governor", "performance"))
            else:
                request = policy / "user_min_freq"
                if not request.is_file():
                    raise RuntimeError("Exynos user_min_freq PM QoS is unavailable. CPU floor was not applied")
                floor = int(request.read_text())
                cap = int((policy / "scaling_max_freq").read_text())
                levels = sorted(int(level) for level in (policy / "scaling_available_frequencies").read_text().split()
                                if floor <= int(level) <= cap)
                if not levels:
                    raise RuntimeError("Discrete CPU frequencies are unavailable within the active range")
                target = min(levels, key=lambda khz: abs(khz - 0.6 * cap))
                settings.append((request, max(floor, target)))
    elif name in ("gpu-delay", "gpu-awake"):
        if len(gpu_devices) != 1:
            raise RuntimeError("The GPU runtime-PM device is ambiguous or unavailable")
        power = next(iter(gpu_devices)) / "power"
        control = power / "control"
        mode = control.read_text().strip()
        if mode not in ("auto", "on"):
            raise RuntimeError("The GPU does not expose a recognized runtime-PM mode")
        if name == "gpu-awake":
            settings.append((control, "on"))
        else:
            delay = power / "autosuspend_delay_ms"
            if mode != "auto" or int(delay.read_text()) < 0:
                raise RuntimeError("The GPU does not currently use timed runtime autosuspend")
            settings.append((delay, max(250, int(delay.read_text()))))
    if not settings:
        raise RuntimeError(f"No supported settings found for {name}")
    for path, desired in settings:
        label = f"{path.parent.name}/{path.name}" if path.parent in policies else f"gpu/{path.name}"
        temporary_value(stack, report, label, partial(read_setting, path, type(desired)),
                        partial(write_setting, path), desired)


def drm_events(lines, start, end):
    rows = []
    for line in lines:
        match = VBLANK.search(line)
        if match and start <= float(match[1]) <= end:
            rows.append({"mono_s": round(float(match[1]) - start, 6), "crtc": int(match[2]),
                         "sequence": int(match[3])})
    return sorted(rows, key=lambda row: row["mono_s"])


def drm_gap_summary(events, windows):
    by_crtc = defaultdict(list)
    for window, (start, end) in enumerate(windows, 1):
        previous = {}
        for event in events:
            at, crtc = event["mono_s"], event["crtc"]
            if not start <= at <= end:
                continue
            gaps = by_crtc[(window, crtc)]
            if crtc in previous and previous[crtc] < at:
                gaps.append(round((at - previous[crtc]) * 1000, 3))
            previous[crtc] = at
    return [{"unlock": window, "crtc": crtc, "gaps": len(gaps),
             "p90_ms": sorted(gaps)[(len(gaps) * 9 + 9) // 10 - 1] if gaps else None,
             "max_ms": max(gaps, default=None)}
            for (window, crtc), gaps in sorted(by_crtc.items())]


class DrmTrace:
    def __init__(self, instances):
        self.instances = instances
        self.path = None

    @contextmanager
    def capture(self, report):
        report["status"] = "unavailable"
        if self.instances is None:
            yield
            return
        path = self.instances / f"sinopia-unlock-{os.getpid()}"
        with ExitStack() as stack:
            try:
                path.mkdir()
                stack.callback(path.rmdir)
                write_setting(path / "tracing_on", 0)
                if "mono" in (path / "trace_clock").read_text().replace("[", "").replace("]", "").split():
                    write_setting(path / "trace_clock", "mono")
                    write_setting(path / "buffer_size_kb", 128)
                    write_setting(path / "events/drm/drm_vblank_event_delivered/enable", 1)
                    self.path = path
                    report["status"] = "enabled"
            except OSError:
                pass
            yield

    def start(self, report):
        if self.path is not None:
            try:
                write_setting(self.path / "tracing_on", 1)
            except OSError:
                self.path = None
                report["status"] = "unavailable"

    def finish(self, report, start):
        if self.path is None:
            return []
        end = time.monotonic()
        totals = {"overrun": 0, "dropped events": 0}
        try:
            write_setting(self.path / "tracing_on", 0)
            stats = list(self.path.glob("per_cpu/cpu*/stats"))
            for path in stats:
                for label, count in re.findall(r"^\s*(overrun|dropped events):\s*(\d+)\s*$",
                                              path.read_text(), re.M):
                    totals[label] += int(count)
            with (self.path / "trace").open() as trace:
                events = drm_events(trace, start, end)
        except OSError:
            report["status"] = "unavailable"
            return []
        report["ring_loss"] = totals if stats else None
        report.update(status="recorded" if events else "no-events", events=len(events))
        return events

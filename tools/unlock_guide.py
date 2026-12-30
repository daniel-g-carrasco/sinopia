# SPDX-License-Identifier: GPL-3.0-or-later
"""State of the Shell guide and reduction of Cogl presentation feedback."""
import json
import math
import time

from desktop_guidance import boot_clock, cue_text

MARKERS = frozenset(("panel-on", "panel-off", "lift-start", "lift-end", "lift-cancel", "prompt",
                     "typing-start", "submitted", "auth-success", "desktop-start", "unlock-end"))


class UnlockGuide:
    def __init__(self, path, seconds, experiment):
        self.path = path
        self.seconds = seconds
        self.experiment = experiment
        self.deadline = None
        self.origin = None
        self.mapped = False
        self.presented = False
        self.frames_path = path / "unlock-frames.jsonl"
        self.markers_path = path / "unlock-markers.jsonl"

    def update(self, mode, locked, mapped, presented, frames, markers=()):
        now = boot_clock()
        self.mapped |= mapped
        self.presented |= mapped and presented
        if self.deadline is None:
            self.deadline = now + 4
        if self.origin is None:
            if mode != 0 or locked:
                raise RuntimeError("Unlock the active GNOME desktop with the display on before the trial")
            if self.presented:
                self.origin = now + 5
        if self.origin is not None:
            snapshot = {"guide_origin": self.origin, "guide_mapped": self.mapped,
                        "guide_presented": self.presented, "power_save_mode": mode, "boottime": now}
            temporary = self.path / "state.new"
            temporary.write_text(json.dumps(snapshot))
            temporary.replace(self.path / "state.json")
            if frames:
                if len(frames) > 1024:
                    raise RuntimeError("The compositor feedback batch is too large")
                mono_now = time.monotonic_ns() // 1000
                with self.frames_path.open("a") as out:
                    for seen, hardware, hz in frames:
                        if 0 < seen <= mono_now and math.isfinite(hz) and hz > 0:
                            print(json.dumps([seen, hardware, hz]), file=out)
            if markers:
                if len(markers) > 1024:
                    raise RuntimeError("The unlock marker batch is too large")
                mono_now = time.monotonic_ns() // 1000
                with self.markers_path.open("a") as out:
                    for seen, kind in markers:
                        if 0 < seen <= mono_now and kind in MARKERS:
                            print(json.dumps([seen, kind]), file=out)
        if mode != 0:
            return ""
        elapsed = now - self.origin if self.origin is not None else -5
        return cue_text("unlock", self.seconds, elapsed, self.experiment, locked=locked) or ""

    def lost(self):
        return self.deadline is not None and self.origin is None and boot_clock() >= self.deadline


PANEL_PERIOD = 1 / 90
FLUID_LIMIT = 1.5 * PANEL_PERIOD
STUTTER_LIMIT = 4.5 * PANEL_PERIOD
PAUSE_LIMIT = .250
POST_UNLOCK = 1.0
EDGE_MATCH = .35


def gap_seconds(start, end):
    return round(end - start, 6)


def gap_stats(gaps):
    counts = dict.fromkeys(("fluid", "skipped", "stutter", "pause"), 0)
    for gap in gaps:
        if gap <= FLUID_LIMIT:
            counts["fluid"] += 1
        elif gap < STUTTER_LIMIT:
            counts["skipped"] += 1
        elif gap <= PAUSE_LIMIT:
            counts["stutter"] += 1
        else:
            counts["pause"] += 1
    measured = len(gaps) - counts["pause"]
    percentages = {name: round(100 * counts[name] / measured, 2) if measured else None
                   for name in ("fluid", "skipped", "stutter")}
    return {"intervals": len(gaps), "longest_interval_ms": round(max(gaps) * 1000, 3) if gaps else None,
            "over_2_periods_at_90_hz": sum(gap > 2 * PANEL_PERIOD for gap in gaps) if gaps else None,
            "over_4_periods_at_90_hz": sum(gap > 4 * PANEL_PERIOD for gap in gaps) if gaps else None,
            "gap_classes": counts, "percent_excluding_pauses": percentages}


def closest_cpu(samples, at):
    if not samples:
        return None
    row = min(samples, key=lambda sample: abs(sample["mono_s"] - at))
    delta = row["mono_s"] - at
    if abs(delta) > EDGE_MATCH:
        return None
    leaders = [(alias, leader) for alias, leader in row.get("shell_leader", {}).items() if leader.get("active_session")]
    if len(leaders) != 1:
        return None
    alias, leader = leaders[0]
    policy = leader.get("policy")
    return {"sample_delta_ms": round(1000 * delta, 2), "shell_cpu_pct_one_core": row.get("cpu_pct_one_core", {}).get(alias),
            "last_cpu": leader.get("last_cpu"), "policy": policy, "khz": row.get("cpufreq", {}).get(policy, {}).get("khz"),
            "runnable_wait_ms": leader.get("runnable_wait_ms")}


def paired_ranges(markers, opened, closed):
    ranges = []
    start = None
    for marker in markers:
        at, name = marker["mono_s"], marker["marker"]
        if name == opened:
            start = at
        elif name in closed and start is not None:
            if at > start:
                ranges.append((start, at))
            start = None
    return ranges


def phase_stats(times, ranges, samples=(), *, animated=False):
    if not ranges:
        return None
    groups = [[at for at in times if start <= at <= end] for start, end in ranges]
    intervals = [(a, b) for group in groups for a, b in zip(group, group[1:])]
    result = {"presented": sum(map(len, groups)), "ranges_s": ranges, **gap_stats([gap_seconds(a, b) for a, b in intervals])}
    if animated:
        result["slow_intervals"] = [
            {"from_s": round(a, 6), "to_s": round(b, 6), "interval_ms": round((b - a) * 1000, 3),
             "nearest_cpu_sample": closest_cpu(samples, (a + b) / 2)}
            for a, b in intervals if gap_seconds(a, b) > STUTTER_LIMIT]
    return result


def phases(times, markers, start, unlock, samples):
    lift = paired_ranges(markers, "lift-start", {"lift-end", "lift-cancel"})
    typing = paired_ranges(markers, "typing-start", {"submitted"})
    # A preemptive key can overlap the lift. The two measured phases stay disjoint.
    typing = [(max([a, *(end for begin, end in lift if begin < b and end > a)]), b) for a, b in typing]
    typing = [(a, b) for a, b in typing if a < b]
    desktop_start = next((marker["mono_s"] for marker in reversed(markers)
                          if marker["marker"] == "desktop-start" and marker["mono_s"] < unlock), None)
    wake = phase_stats(times, [(start, times[0])]) if times else None
    if wake is not None:
        wake["wake_to_first_frame_ms"] = round((times[0] - start) * 1000, 3)
    desktop = phase_stats(times, [(desktop_start, unlock)] if desktop_start is not None else [],
                          samples, animated=True)
    if desktop is not None:
        auth = next((marker["mono_s"] for marker in reversed(markers)
                     if marker["marker"] == "auth-success" and marker["mono_s"] <= desktop_start), None)
        desktop["auth_to_desktop_start_ms"] = None if auth is None else round((desktop_start - auth) * 1000, 3)
    return {
        "panel_on_to_first_frame": wake,
        "lift": phase_stats(times, lift, samples, animated=True),
        "typing": phase_stats(times, typing),
        "desktop_transition": desktop,
    }


def matching_edge(markers, name, estimate):
    candidates = [m["mono_s"] for m in markers if m["marker"] == name and abs(m["mono_s"] - estimate) <= EDGE_MATCH]
    return min(candidates, key=lambda at: abs(at - estimate)) if candidates else estimate


def compositor_metrics(events, windows, *, markers=(), samples=(), tail=POST_UNLOCK):
    """Report one consistent presentation clock per unlock, and only observed phase boundaries."""
    result = []
    for index, limits in enumerate(windows, 1):
        estimate_on, estimate_unlock, *next_off = limits
        start = matching_edge(markers, "panel-on", estimate_on)
        unlock = matching_edge(markers, "unlock-end", estimate_unlock)
        end = min(unlock + tail, *next_off) if next_off else unlock + tail
        window = sorted((evt for evt in events if start <= evt["feedback_s"] <= end),
                        key=lambda evt: evt["feedback_s"])
        hardware = [evt["hardware_s"] for evt in window]
        exact = bool(window) and all(t is not None and start <= t <= end for t in hardware) and all(
            a < b for a, b in zip(hardware, hardware[1:]))
        times = hardware if exact else [evt["feedback_s"] for evt in window]
        markers_here = [m for m in markers if start <= m["mono_s"] <= unlock]
        result.append({
            "unlock": index,
            "panel_on_s": start,
            "unlocked_s": unlock,
            "feedback_until_s": end,
            "presented": len(window) if window else None,
            "timing": ("hardware" if exact else "cogl-feedback") if window else "no-feedback",
            "refresh_hz_observed": sorted({evt["hz"] for evt in window}),
            **gap_stats([gap_seconds(a, b) for a, b in zip(times, times[1:])]),
            "phases": phases(times, markers_here, start, unlock, samples),
        })
    return result


def read_compositor_frames(path, monotonic):
    start_us = round(monotonic * 1000000)
    if not path.is_file():
        return []
    with path.open() as trace:
        events = []
        for line in trace:
            try:
                seen, hardware, hz = json.loads(line)
            except ValueError:
                # The last line can be in flight while the sampler finishes.
                continue
            if seen < start_us:
                continue
            events.append({"feedback_s": (seen - start_us) / 1000000,
                           "hardware_s": (hardware - start_us) / 1000000
                           if 0 < hardware <= seen and seen - hardware < 2000000 else None,
                           "hz": round(hz, 2)})
    return events


def read_unlock_markers(path, monotonic):
    start_us = round(monotonic * 1000000)
    if not path.is_file():
        return []
    with path.open() as stream:
        return sorted(
            ({"mono_s": (seen - start_us) / 1000000, "marker": kind}
             for line in stream if line.endswith("\n") for seen, kind in [json.loads(line)]
             if seen >= start_us and kind in MARKERS),
            key=lambda row: row["mono_s"])

#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Measure a browser process tree and align page and decoder reports."""
from collections import Counter, defaultdict
import math
import os
from pathlib import Path
import re
import sys
import time


def role(directory, comm):
    # Never output arbitrary process names, command lines or system identifiers.
    try:
        args = (directory / "cmdline").read_bytes().split(b"\0")
    except OSError:
        args = []
    for kind in ("renderer", "gpu-process", "utility", "zygote"):
        if f"--type={kind}".encode() in args:
            return kind
    if comm.startswith(("Web Content", "Isolated Web Co", "Privileged Cont")):
        return "content"
    return {"RDD Process": "RDD", "GPU Process": "GPU", "Socket Process": "socket",
            "firefox": "firefox", "firefox-bin": "firefox", "chrome": "chrome",
            "chromium": "chromium", "flatpak": "flatpak"}.get(comm, "other")


def snapshot(root, proc=Path("/proc")):
    """Follow actual parents across Flatpak scopes. Key processes by start tick too."""
    children = defaultdict(list)
    stats = {}
    for directory in proc.glob("[0-9]*"):
        try:
            prefix, fields = (directory / "stat").read_bytes().rsplit(b") ", 1)
            parts = fields.split()
            pid = int(directory.name)
            children[int(parts[1])].append(pid)
            stats[pid] = (int(parts[19]), int(parts[11]) + int(parts[12]),
                          prefix.partition(b"(")[2].decode(errors="replace"))
        except (OSError, ValueError, IndexError):
            continue
    tree = {}
    pending = [root]
    seen = set()
    while pending:
        pid = pending.pop()
        if pid in seen or pid not in stats:
            continue
        seen.add(pid)
        start, ticks, comm = stats[pid]
        tree[pid, start] = (ticks, comm)
        pending.extend(children[pid])
    return tree


def measure(out, root, seconds):
    hz = os.sysconf("SC_CLK_TCK")
    previous = {}
    ids = {}
    totals = Counter()
    origin = time.monotonic()
    start = time.time()
    with (out / "cpu.log").open("w") as log:
        for index in range(seconds + 1):
            time.sleep(max(0, origin + index - time.monotonic()))
            elapsed = time.monotonic() - origin
            tree = snapshot(root)
            if not any(pid == root for pid, _ in tree):
                sys.exit("browser service exited during measurement")
            for key, (ticks, comm) in tree.items():
                if key not in ids:
                    ids[key] = (len(ids) + 1, role(Path("/proc") / str(key[0]), comm))
                number, kind = ids[key]
                state = "initial" if not index else "new" if key not in previous else "delta"
                delta = ticks - previous.get(key, (0,))[0]
                if index:
                    totals[key] += delta
                print(f"end_ms={round(elapsed * 1000)} process={number} role={kind} "
                      f"state={state} cpu_ms={delta * 1000 / hz:.1f}", file=log)
            for key in previous.keys() - tree.keys():
                print(f"end_ms={round(elapsed * 1000)} process={ids[key][0]} state=gone", file=log)
            previous = tree
        finish = time.time()
        for key, ticks in totals.most_common():
            number, kind = ids[key]
            print(f"sum process={number} role={kind} cpu_ms={ticks * 1000 / hz:.1f}", file=log)
    if abs(finish - start - (time.monotonic() - origin)) > 0.25:
        sys.exit("clock changed during measurement")
    (out / "window").write_text(f"{start} {finish}\n")


def samples(lines):
    for line in lines:
        if "page_ms=" not in line:
            continue
        stamp, *fields = line.split()
        row = dict(item.split("=", 1) for item in fields if "=" in item)
        yield (float(stamp), *(int(row[k]) for k in
               ("page_ms", "pos_ms", "seeks", "shown", "dropped", "hidden")), row.get("error"))


def timeline(lines, start, finish, log):
    previous = (0, 0, 0, 0, 0, 0, 0, None)
    first_play = restart = None
    phases = defaultdict(Counter)
    count = total = lost = 0
    first = last = 0
    error = ""
    for row in samples(lines):
        stamp, page, pos, seeks, frames, drops, hidden, failure = row
        old_stamp, old_page, old_pos, old_seeks, old_frames, old_drops, old_hidden, _ = previous
        if stamp > finish:
            break
        if failure:
            error = f"error={failure}"
        if first_play is None and (frames or pos):
            first_play = page
        if pos < old_pos or seeks > old_seeks:
            restart = page
        delta, missed = frames - old_frames, drops - old_drops
        if page <= old_page or stamp < old_stamp or min(delta, missed) < 0:
            phase = "reset"
            error = "counter-reset"
        elif hidden or old_hidden:
            phase = "hidden"
            error = "hidden"
        elif page - old_page > 1500:
            phase = "gap"
        elif restart is not None and page - restart <= 2000:
            phase = "restart"
        elif first_play is None or page - first_play < 3000:
            phase = "startup"
        else:
            phase = "steady"
        inside = old_stamp >= start
        area = "window" if inside else "before" if stamp < start else "baseline"
        if stamp >= start:
            if not count:
                first = stamp
            last = stamp
            count += 1
        if phase != "reset":
            phases[area, phase].update(total=delta, lost=missed, ms=page - old_page, intervals=1)
            if inside:
                total += delta
                lost += missed
        print(f"end_ms={round((stamp-start)*1000)} page_ms={page} pos_ms={pos} seeks={seeks} "
              f"area={area} phase={phase} total={delta} lost={missed}", file=log)
        previous = row
    for (area, phase), stats in phases.items():
        print(f"sum area={area} phase={phase}", *(f"{k}={v}" for k, v in stats.items()), file=log)
    if last - first < finish - start - 3:
        error = "short-window"
    return f"{total - lost} {lost} {count} {last - first:.1f} {error}".strip()


def diagnostics(lines, start, finish, log):
    """Count diagnostic messages and retain selected filtered buffer reports."""
    counts = defaultdict(Counter)
    for line in lines:
        if not line.endswith("\n"):
            break
        stamp, _, text = line.partition(" ")
        when = float(stamp)
        if when > finish:
            break
        second = math.floor(when - start)
        bucket = counts[second]
        bucket["lines"] += 1
        if "V4L2 Got one frame output" in text:
            bucket["outputs"] += 1
        elif match := re.search(r"Skipping (succeeded|failed), skipped (\d+) frames", text):
            bucket["skipped" if match[1] == "succeeded" else "skip_failed_frames"] += int(match[2])
        elif "discarding video frame mTime=" in text:
            bucket["sink"] += 1
        elif match := re.search(r"(\d+) video frame previously discarded by compositor", text):
            bucket["compositor"] += int(match[1])
        elif "UpdateYUVData()" in text and " copy " in text:
            bucket["copy_request" if " copy 1" in text else "direct_request"] += 1
        elif "zero-copy EGLImageTargetTexture2D succeeded" in text:
            bucket["egl_plane"] += 1
        elif "successfully created texture via copy" in text:
            bucket["gl_copy_plane"] += 1
        elif "DMABuf texture copy is broken" in text:
            bucket["copy_failed"] += 1
        elif "Surface pool size" in text and (match := re.search(r"used ffmpeg (\d+)", text)):
            bucket["peak_used"] = max(bucket["peak_used"], int(match[1]))
        elif any(key in text for key in ("buffers initialized:", "Num Capture buffers", "Chosen |CAPTURE_queue_|",
                                          "No ImageProcessor needed", "ImageProcessor is created",
                                          "Video decode HWAccel=", "Driver wants:")):
            print(f"buffer second={second}", text.strip()[:400], file=log)
    for second, bucket in sorted(counts.items()):
        print(f"second={second}", *(f"{k}={v}" for k, v in bucket.items()), file=log)


if __name__ == "__main__":
    action, folder, *args = sys.argv[1:]
    out = Path(folder)
    if action == "measure":
        measure(out, *map(int, args))
    elif action == "report":
        start, finish = map(float, (out / "window").read_text().split())
        with (out / "page.log").open() as lines, (out / "timeline.log").open("w") as log:
            print(timeline(lines, start, finish, log))
        with (out / "player.log").open(errors="replace") as lines, (out / "events.log").open("w") as log:
            diagnostics(lines, start, finish, log)
    else:
        sys.exit("expected measure or report")

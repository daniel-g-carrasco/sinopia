#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Local root-only control for one bounded full-size still session."""

from contextlib import contextmanager
import fcntl
from functools import partial
import subprocess
import os
from pathlib import Path
import re
import runpy
import stat
import sys
import time

HERE = Path(__file__).parent
REPORT = runpy.run_path(str(HERE / "android-camera-report.py"))
MERGE = runpy.run_path(str(HERE / "android-camera-merge.py"))
PNG = MERGE["PNG"]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def private_directory(path):
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid()
            and stat.S_IMODE(info.st_mode) == 0o700, "expected private session directory")


def ended(out):
    return any(s.startswith("END ") for s in REPORT["read_log"](out / "run.txt").splitlines())


def wait_for(predicate, out, seconds, commands=None):
    until = time.monotonic() + seconds
    while not predicate():
        require(not ended(out) and not (commands and (commands / "closed").exists()), "session ended")
        require(time.monotonic() < until, "session timeout, check END before retrying")
        time.sleep(0.025)


def request(root, out, limit, count=1, *, jpeg=False, result=None):
    commands, output = root / "commands", root / "output"
    wait_for((output / "ready").exists, out, 75, commands)
    require(not any((commands / name).exists() for name in ("closed", "stop")), "session stopping")
    # Each marker reserves its whole range, including after an interrupted CLI.
    first = 1
    while first <= limit:
        if (commands / f"shot-{first:02}").exists():
            first += 1
        elif prior := next((n for n in (2, 4, 8) if (commands / f"burst-{first:02}-{n}").exists()), None):
            first += prior
        else:
            break
    last = first + count - 1
    require(last <= limit, "not enough shots remaining in session")
    if first > 1:
        require((output / f"result-{first-1:02}").exists(), "previous request incomplete")
    marker = f"shot-{first:02}" if count == 1 else f"burst-{first:02}-{count}"
    start = time.monotonic_ns()
    (commands / marker).touch(mode=0o600, exist_ok=False)
    reply = output / f"result-{last:02}"

    def read_reply(path):
        with open(path, "rb", opener=PNG["private_open"]) as f:
            require(PNG["private_file"](f) < 320, "invalid result length")
            return f.read(320).decode("ascii")

    def received():
        return reply.exists() and read_reply(reply).endswith("\n")

    wait_for(received, out, 20, commands)
    rows = [read_reply(output / f"result-{i:02}") for i in range(1, last + 1)]
    filtered = list(REPORT["capture_results"]("".join(rows)))
    require(len(filtered) == last, "invalid result sequence")
    if result is not None:
        result.update(dict(field.split("=") for field in filtered[-1].split()))
    ext = "jpg" if jpeg else "i420"
    for index in range(first, last + 1):
        frame = output / f"frame-{index:02}.{ext}"
        with open(frame, "rb", opener=PNG["private_open"]) as f:
            size = PNG["private_file"](f)
            if jpeg:
                require(4 <= size <= 64 * 1024**2, "invalid JPEG size")
            else:
                w, h, _ = PNG["layout"](frame, "0", False)
                require(size == w*h*3//2, "invalid private image")
        print(f"private frame: {frame}")
        print(filtered[index-1])
    print(f"request_ms={(time.monotonic_ns()-start)//1_000_000}")
    return first, output / f"frame-{first:02}.{ext}", start


def burst(root, out, limit, count, uid, angle, name):
    MERGE["check_merge"](angle)
    directory = os.open(PNG["runtime_directory"](uid), os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        PNG["destination"](directory, int(uid), name)
    finally:
        os.close(directory)
    first, source, start = request(root, out, limit, count)
    acquired = time.monotonic_ns()
    PNG["main"]([uid, str(source), angle, name], partial(MERGE["merge"], batch=(first, count)))
    end = time.monotonic_ns()
    print(f"merge_png_ms={(end-acquired)//1_000_000} total_ms={(end-start)//1_000_000}")


def start_command(side, out, env, fmt="yuv"):
    env.update(SINOPIA_CAMERA_SESSION="1", SINOPIA_CAMERA_SIZE="full",
               SINOPIA_CAMERA_TEMPLATE="still", SINOPIA_CAMERA_FORMAT=fmt, SINOPIA_CAMERA_BURST="1")
    if fmt == "video":
        env.update(SINOPIA_CAMERA_STREAM="1", SINOPIA_CAMERA_FORMAT="yuv",
                   SINOPIA_CAMERA_SIZE="preview", SINOPIA_CAMERA_TEMPLATE="preview")
    return ["unshare", "--mount", "--propagation", "private",
            "sh", str(HERE / "android-camera-trial.sh"), side, str(out)]


@contextmanager
def session(out, *, lock=True):
    private_directory(out)
    link = out / "session"
    with open(link, "rb", opener=PNG["private_open"]) as f:
        require(PNG["private_file"](f) < 100 and not os.fstat(f.fileno()).st_uid, "invalid session")
        match = re.fullmatch(rb"(/run/sinopia-frame(?:\.[A-Za-z0-9]{8}|-[a-z0-9_]{8})) ([1-9])\n", f.read(100))
        require(match, "invalid session")
        root = Path(match[1].decode("ascii"))
        private_directory(root)
        if lock:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield root, int(match[2])


def main(args):
    require(os.geteuid() == 0, "root required")
    if len(args) == 3 and args[0] == "start":
        command = start_command(*args[1:], os.environ)
        os.execvp(command[0], command)
    group = len(args) == 6 and args[0] == "burst" and args[1] in ("2", "4", "8")
    require(group or (len(args) == 2 and args[0] in ("shoot", "stop")),
            "usage: start SIDE DIR | shoot DIR | burst N DIR UID ANGLE NAME.png | stop DIR")
    out = Path(args[2] if group else args[1])
    require(out.parent == Path("/run") and out.name not in (".", ".."), "invalid result directory")
    private_directory(out)
    require((out / "consent").is_file() and not ended(out), "no active consent")
    link = out / "session"
    wait_for(lambda: link.exists() and link.stat().st_size, out, 15)
    with session(out, lock=args[0] != "stop") as (root, limit):
        if args[0] == "stop":
            (root / "commands/stop").touch(mode=0o600, exist_ok=False)
            print("stop requested, wait for END in the start terminal")
        else:
            if group:
                burst(root, out, limit, int(args[1]), *args[3:])
            else:
                request(root, out, limit)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(str(error))

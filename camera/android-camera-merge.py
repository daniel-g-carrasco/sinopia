#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Align a complete private burst and publish a single local PNG."""

from contextlib import contextmanager, ExitStack
import os
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).parent
PNG = runpy.run_path(str(HERE / "android-camera-png.py"))


@contextmanager
def merge(source, width, height, uid, gid, binary=HERE / "android-camera-merge", *, batch=None):
    first = Path(source.name)
    if batch is None:
        files = sorted(first.parent.glob("frame-*.i420"))
        if (first.parent / "ready").exists():
            raise ValueError("use the resident burst command")
        start = 1
    else:
        start, count = batch
        files = [first.with_name(f"frame-{i:02}.i420") for i in range(start, start+count)]
    if (len(files) not in (2, 4, 8) or first != files[0]
            or any(p.name != f"frame-{i:02}.i420" for i, p in enumerate(files, start))):
        raise ValueError("expected a complete burst")
    # Open the helper before dropping privileges. The kit directory is root-only.
    with ExitStack() as stack:
        frames = [source] + [stack.enter_context(open(p, "rb", opener=PNG["private_open"])) for p in files[1:]]
        if any(PNG["private_file"](f) != width*height*3//2 for f in frames):
            raise ValueError("invalid burst size")
        with process(binary, frames, width, height, uid, gid) as result:
            yield result


@contextmanager
def process(binary, frames, width, height, uid, gid):
    with open(binary, "rb", opener=PNG["private_open"]) as helper, os.fdopen(os.memfd_create("image"), "w+b") as result:
        exe = helper.fileno()
        denoise = len(frames) == 1
        fds = [] if denoise else [f.fileno() for f in frames]
        subprocess.run([f"/proc/self/fd/{exe}", str(width), str(height), *map(str, fds)],
                       stdin=frames[0] if denoise else subprocess.DEVNULL, stdout=result, pass_fds=(exe, *fds),
                       env={}, cwd="/", timeout=60, check=True, **PNG["privileges"](uid, gid))
        result.seek(0)
        yield result


def needs_filter(result):
    iso, exposure = int(result["ISO"]), int(result["exposure_ns"])
    return iso >= 640 or (iso >= 400 and exposure >= 32_000_000)


def denoise(source, width, height, uid, gid, binary=HERE / "android-camera-denoise"):
    return process(binary, [source], width, height, uid, gid)


def check_merge(angle):
    if len(Path("/proc/swaps").read_text().splitlines()) > 1:
        raise ValueError("disable swap before merging")
    if angle not in ("0", "90", "180", "270"):
        raise ValueError("use a device angle for a burst")


if __name__ == "__main__":
    try:
        if len(sys.argv) > 3:
            check_merge(sys.argv[3])
        PNG["main"](sys.argv[1:], merge)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        sys.exit(str(error))

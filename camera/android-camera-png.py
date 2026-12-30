#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Private GStreamer pipelines for I420 previews and JPEG validation."""

from collections import Counter
from contextlib import nullcontext

import io
import os
from pathlib import Path
import re
import resource
import stat
import struct
import subprocess
import sys


SAMPLES = ("start", "middle", "end")


def dimensions(size):
    if not re.fullmatch(r"[1-9][0-9]{0,3}x[1-9][0-9]{0,3}", size):
        raise ValueError("expected WIDTHxHEIGHT from the I420 summary")
    width, height = map(int, size.split("x"))
    if (width | height) & 1 or width * height > 16 * 1024 * 1024:
        raise ValueError("invalid I420 dimensions")
    return width, height


def private_open(path, flags):
    return os.open(path, flags | os.O_NONBLOCK | os.O_NOFOLLOW)


def private_file(file):
    info = os.fstat(file.fileno())
    if (not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600 or
            info.st_nlink != 1):
        raise ValueError("expected a private regular file")
    return info.st_size


def rotation(side, sensor, device):
    """Clockwise pixel rotation before any horizontal selfie reflection."""
    if side not in ("front", "rear") or sensor not in (0, 90, 180, 270) or device not in ("0", "90", "180", "270"):
        raise ValueError("invalid camera pose")
    return (sensor + (-1 if side == "front" else 1) * int(device)) % 360


def layout(source, device, mirror):
    # The original WIDTHxHEIGHT command explicitly requests unrotated pixels.
    if "x" in device and not mirror:
        return (*dimensions(device), 0)
    if device not in ("0", "90", "180", "270"):
        raise ValueError("expected clockwise device rotation in quarter turns, in degrees")
    info = source.with_name("frame.info")
    with open(info, "rb", opener=private_open) as file:
        if private_file(file) >= 64:
            raise ValueError("invalid camera information")
        data = file.read(64).decode("ascii")
    match = re.fullmatch(r"(front|rear) (0|90|180|270) (\S+)\n", data)
    if not match:
        raise ValueError("invalid camera information")
    front = match[1] == "front"
    if mirror and not front:
        raise ValueError("mirroring is for front captures only")
    return (*dimensions(match[3]), rotation(match[1], int(match[2]), device))


def plugins(*extra):
    # Avoid registry discovery. Loading the V4L2 plugin can probe every
    # camera node even when this pipeline reads just one ordinary file.
    names = ["coreelements", "videoconvertscale", *extra]
    for base in ("/usr/lib/aarch64-linux-gnu", "/usr/lib64", "/usr/lib"):
        files = [Path(base, "gstreamer-1.0", f"libgst{name}.so") for name in names]
        if all(path.is_file() for path in files):
            return "--gst-plugin-load=" + ",".join(map(str, files))
    raise ValueError("required GStreamer plugins unavailable")


def privileges(uid, gid):
    return dict(user=uid, group=gid, extra_groups=[]) if os.geteuid() == 0 else {}


def pipeline(source, uid, gid, command):
    drop = privileges(uid, gid)
    inputs = {"input": source} if isinstance(source, bytes) else {"stdin": source}
    result = subprocess.run(command, **inputs, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            timeout=30, check=True, cwd="/", **drop,
                            env={"PATH": "/usr/bin", "HOME": "/nonexistent", "GST_REGISTRY": "/dev/null",
                                 "GST_PLUGIN_SYSTEM_PATH_1_0": ""})
    return result.stdout


def exif_orientation(payload):
    # Read just IFD0 Orientation. Never export EXIF text, GPS or thumbnails.
    endian = {b"II": "<", b"MM": ">"}.get(payload[:2])
    if not endian or len(payload) < 8:
        raise ValueError("invalid EXIF")
    magic, start = struct.unpack_from(endian + "HI", payload, 2)
    if magic != 42 or start < 8 or start + 2 > len(payload):
        raise ValueError("invalid EXIF directory")
    entries, = struct.unpack_from(endian + "H", payload, start)
    if start + 2 + 12 * entries > len(payload):
        raise ValueError("truncated EXIF")
    orientation = None
    for i in range(entries):
        tag, kind, count, value = struct.unpack_from(endian + "HHIH", payload, start + 2 + 12 * i)
        if tag == 0x112:
            if kind != 3 or count != 1 or orientation is not None:
                raise ValueError("invalid orientation")
            orientation = value
    return orientation


def jpeg_layout(source, width, height, rotation):
    # Camera2 permits rotating the pixels or setting the EXIF tag. Do neither
    # a second time. Validate the main frame, never a nested thumbnail.
    if source.read(2) != b"\xff\xd8":
        raise ValueError("missing SOI")
    orientation = dimensions = None
    for _ in range(256):
        marker = source.read(2)
        while marker == b"\xff\xff":
            marker = b"\xff" + source.read(1)
        if marker == b"\xff\xda" and dimensions:
            # APP1 can follow SOF. Decide only at the start of the scan.
            w, h = dimensions
            if (w, h) == (width, height):
                if orientation == {0: 1, 90: 6, 180: 3, 270: 8}[rotation]:
                    return w, h
                if rotation in (0, 180) and orientation in (None, 1):
                    return w, h
            elif (w, h) == (height, width) and rotation in (90, 270) and orientation in (None, 1):
                return w, h
            raise ValueError("JPEG orientation mismatch")
        if len(marker) != 2 or marker[0] != 255 or marker[1] in (0xDA, 0xD9):
            break
        size = int.from_bytes(source.read(2), "big")
        if size < 2:
            break
        payload = source.read(size - 2)
        if len(payload) != size - 2:
            break
        if marker[1] == 0xE1 and payload.startswith(b"Exif\0\0"):
            if orientation is not None:
                raise ValueError("duplicate orientation")
            orientation = exif_orientation(payload[6:])
        if marker[1] in (0xC0, 0xC1, 0xC2) and len(payload) >= 5:
            if dimensions:
                raise ValueError("duplicate main JPEG frame")
            h, w = struct.unpack_from(">HH", payload, 1)
            dimensions = w, h
    raise ValueError("missing main JPEG frame")


def jpeg_metrics(path, width, height, size, *, rotation=0):
    with open(path, "rb", buffering=0, opener=private_open) as source:
        if private_file(source) != size or width % 4 or width * height > 16 * 1024 * 1024:
            raise ValueError("invalid private JPEG")
        width, height = jpeg_layout(source, width, height, rotation)
        source.seek(0)
        info = os.fstat(source.fileno())
        if not info.st_uid:
            raise ValueError("expected an unprivileged JPEG owner")
        command = ["/usr/bin/gst-launch-1.0", "-q", plugins("jpeg"),
                   "fdsrc", "fd=0", "!", "jpegdec", "!", "videoconvert", "!",
                   f"video/x-raw,format=GRAY8,width={width},height={height}", "!", "fdsink", "fd=1"]
        luma = pipeline(source, info.st_uid, info.st_gid, command)
    n = len(luma)
    if n != width * height:
        raise ValueError("invalid decoded size")
    return luma_metrics(luma)[:2]


def luma_metrics(luma):
    n = len(luma)
    bins = Counter(luma)
    total = sum(v * count for v, count in bins.items())
    squares = sum(v * v * count for v, count in bins.items())
    return total / n, (squares * n - total * total) / (n * n), bins


def image_transform(width, height, rotation, mirror):
    command = []
    if rotation:
        direction = {90: "90r", 180: "180", 270: "90l"}[rotation]
        command.extend(["!", "videoflip", f"video-direction={direction}"])
        if rotation != 180:
            width, height = height, width
    if mirror:
        command.extend(["!", "videoflip", "video-direction=horiz"])
    return width, height, command


def orient_sample(data, width, height, transform):
    if not transform:
        return data
    command = ["/usr/bin/gst-launch-1.0", "-q", plugins("rawparse", "videofilter"),
               "fdsrc", "fd=0", "!", "rawvideoparse", "format=i420",
               f"width={width}", f"height={height}", *transform, "!", "fdsink", "fd=1"]
    # One packed preview, no filesystem access to the private sample directory.
    result = pipeline(data, 65534, 65534, command)
    if len(result) != len(data):
        raise ValueError("incomplete oriented sample")
    return result


def convert(source, width, height, uid, gid, rotation, mirror, jpeg=False):
    pixels = width * height
    if os.fstat(source.fileno()).st_size != pixels * 3 // 2:
        raise ValueError("expected one private I420 frame of the given size")
    # Keep both images off the command line and out of the media registry.
    # GStreamer only receives the open input and a pipe, with user privileges.
    filters = ["videofilter"] if rotation or mirror else []
    command = ["/usr/bin/gst-launch-1.0", "-q", plugins("rawparse", "jpeg" if jpeg else "png", *filters),
               "fdsrc", "fd=0", "!", "rawvideoparse",
               "format=i420", f"width={width}", f"height={height}",
               f"plane-strides=<{width},{width // 2},{width // 2}>",
               f"plane-offsets=<0,{pixels},{pixels + pixels // 4}>"]
    if not jpeg:
        command.extend(["!", "videoconvert", "!", "video/x-raw,format=RGB"])
    width, height, transform = image_transform(width, height, rotation, mirror)
    command.extend(transform)
    if jpeg:
        # Keep the Y samples in their original code range. No RGB round trip.
        command.extend(["!", "jpegenc", "quality=96", "!", "fdsink", "fd=1"])
        data = pipeline(source, uid, gid, command)
        if not data.endswith(b"\xff\xd9"):
            raise ValueError("invalid JPEG output")
        jpeg_layout(io.BytesIO(data), width, height, 0)
        return data
    command.extend(["!", "pngenc", "snapshot=true", "!", "fdsink", "fd=1"])
    png = pipeline(source, uid, gid, command)
    if (not png.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + struct.pack(">II", width, height)) or
            not png.endswith(b"\0\0\0\0IEND\xaeB\x60\x82")):
        raise ValueError("invalid PNG output")
    return png


def destination(directory, uid, name):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}\.png", name):
        raise ValueError("expected a new simple NAME.png")
    runtime = os.fstat(directory)
    if runtime.st_uid != uid or stat.S_IMODE(runtime.st_mode) != 0o700:
        raise ValueError("private runtime directory required")
    try:
        os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        pass
    else:
        raise FileExistsError("output already exists")
    return runtime


def render(source, device, uid, gid, mirror=False, transform=None, jpeg=False):
    width, height, rotation = layout(Path(source.name), device, mirror)
    private_file(source)
    raw = transform(source, width, height, uid, gid) if transform else nullcontext(source)
    with raw as frame:
        return convert(frame, width, height, uid, gid, rotation, mirror, jpeg)


def publish(directory, uid, name, source, device, mirror=False, transform=None):
    runtime = destination(directory, uid, name)
    png = render(source, device, uid, runtime.st_gid, mirror, transform)
    fd = os.open(name, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=directory)
    with os.fdopen(fd, "wb") as file:
        file.write(png)
        file.flush()
        os.fchmod(fd, 0o600)
        if os.geteuid() == 0:
            os.fchown(fd, uid, runtime.st_gid)


def runtime_directory(uid):
    if not re.fullmatch(r"[1-9][0-9]{0,8}", uid):
        raise ValueError("invalid viewer UID")
    runtime = Path("/run/user") / uid
    if runtime.resolve(strict=True) != runtime:
        raise ValueError("unexpected path indirection")
    check_tmpfs(runtime)
    return runtime


def check_tmpfs(path):
    if subprocess.check_output(["/usr/bin/findmnt", "-rn", "-o", "FSTYPE", "-T", path], text=True).strip() != "tmpfs":
        raise ValueError("input and output must be on tmpfs")


def main(args, transform=None):
    mirror = args[4:] == ["--mirror"]
    if len(args) != 4 and not mirror:
        raise ValueError("usage: android-camera-png.py UID FRAME DEVICE_DEGREES NAME.png [--mirror]")
    uid, source, device, name = args[:4]
    sample = (not transform and not mirror and device in ("1280x720", "720x1280") and
              re.fullmatch(r"/run/sinopia-video-[a-z0-9_]{8}", str(Path(source).parent)) and
              Path(source).name in {name + ".i420" for name in SAMPLES})
    if not sample and not re.fullmatch(r"/run/sinopia-frame\.[A-Za-z0-9]{8}/output/frame(?:-0[1-8])?\.i420", source):
        raise ValueError("expected the private frame path printed by camera-frame")
    runtime = runtime_directory(uid)
    if Path(source).resolve(strict=True) != Path(source):
        raise ValueError("unexpected path indirection")
    if stat.S_IMODE(Path(source).parent.stat().st_mode) != 0o700:
        raise ValueError("private frame directory required")
    check_tmpfs(source)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    directory = os.open(runtime, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        with open(source, "rb", opener=private_open) as file:
            publish(directory, int(uid), name, file, device, mirror, transform)
    finally:
        os.close(directory)
    print(runtime / name)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        sys.exit(str(error))

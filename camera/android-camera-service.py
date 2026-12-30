#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""One foreground launcher, one pinned Wayland client, one bounded trial at a time."""
from concurrent.futures import ThreadPoolExecutor
import fcntl
from functools import partial
import json
import os
from pathlib import Path
import pwd
import re
import resource
import runpy
import secrets
import select
import signal
import socket
import stat
import struct
import subprocess
import sys
import threading
import tempfile
import time

HERE = Path(__file__).resolve().parent
CONTROL = runpy.run_path(str(HERE / "android-camera-session.py"))
PNG, MERGE, require = (CONTROL[k] for k in ("PNG", "MERGE", "require"))
CONFIG = (HERE / "profile.sh").read_text().splitlines()
PROVIDER = next(line.split("=")[1].encode() for line in CONFIG if line.startswith("provider="))
PW = runpy.run_path(str(HERE / "android-camera-pipewire.py"))
PROFILE = {k: int(v) for line in CONFIG
           if line.startswith("session_") for k, v in [line.split("=")]}
MODES = tuple(CONTROL["REPORT"]["PROCESSING"].split())
CREDENTIAL = struct.Struct("iII")
STARTUP = 25


def clock():
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def login(*args):
    return subprocess.check_output(["/usr/bin/loginctl", *args], text=True, timeout=2).strip()


def active_session():
    sid = login("show-seat", "seat0", "-p", "ActiveSession", "--value")
    require(re.fullmatch(r"[a-zA-Z0-9_]+", sid), "no foreground login on seat0")
    expected = dict(Active="yes", State="active", Class="user", Seat="seat0",
                    Remote="no", Type="wayland", LockedHint="no")
    props = dict(line.split("=", 1) for line in login("show-session", sid, "--all").splitlines() if "=" in line)
    require(expected.items() <= props.items(), "local unlocked Wayland login required")
    uid = int(props.get("User", "0"))
    require(uid > 0, "graphical user required")
    return sid, uid


def settings(args):
    require(len(args) == 6, "settings")
    side, steps, nr, edge, mode, angle = args
    require(side in ("rear", "front", "front:2") and (steps is None or type(steps) is int and -20 <= steps <= 20)
            and nr in MODES and edge in MODES and mode in ("jpeg", "yuv", "auto", "plain", "video")
            and angle in ("auto", "0", "90", "180", "270"), "invalid settings")
    return args


def peer(sock, pid, uid):
    creds = CREDENTIAL.unpack(sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, CREDENTIAL.size))
    require(creds[:2] == (pid, uid), "unexpected application credentials")
    return creds


def receive(sock, creds):
    data, control, flags, _ = sock.recvmsg(512, socket.CMSG_SPACE(CREDENTIAL.size), socket.MSG_CMSG_CLOEXEC)
    if not data:
        raise EOFError
    require(not flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC)
            and control == [(socket.SOL_SOCKET, socket.SCM_CREDENTIALS, CREDENTIAL.pack(*creds))],
            "invalid sender")
    msg = json.loads(data)
    require(type(msg) is list and msg and type(msg[0]) is str, "invalid packet")
    return msg


def send(sock, event, *args, photo=None):
    data = json.dumps([event, *args]).encode()
    if photo is None:
        sock.sendall(data)
        return
    with os.fdopen(os.memfd_create("sinopia", os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING), "w+b") as file:
        file.write(photo)
        file.seek(0)
        fcntl.fcntl(file, fcntl.F_ADD_SEALS, fcntl.F_SEAL_WRITE | fcntl.F_SEAL_GROW |
                    fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_SEAL)
        require(sock.sendmsg([data], [(socket.SOL_SOCKET, socket.SCM_RIGHTS,
                                      struct.pack("i", file.fileno()))]) == len(data), "short reply")


def cpu_sample():
    # Aggregate CPU counters only. Ignore guest times already included in user/nice.
    with open("/proc/stat", "rb") as file:
        ticks = list(map(int, file.readline().split()[1:9]))
    return sum(ticks), sum(ticks[3:5])


def provider_process(pid):
    # PROC_CHILDREN is optional on mobile kernels. Follow the parent chain
    # instead and only read argv[0] for this unshare launcher's descendants.
    children = {}
    for stat_file in Path("/proc").glob("[0-9]*/stat"):
        try:
            ppid = int(stat_file.read_bytes().rsplit(b") ", 1)[1].split()[1])
            children.setdefault(ppid, []).append(stat_file)
        except (OSError, ValueError, IndexError):
            continue
    pending = [pid]
    while pending:
        for path in children.pop(pending.pop(), ()):
            pending.append(int(path.parent.name))
            try:
                with path.with_name("cmdline").open("rb") as f:
                    if f.read(len(PROVIDER)+1) == PROVIDER + b"\0":
                        return path
            except OSError:
                continue


def process_ticks(path):
    if path:
        try:
            fields = path.read_bytes().rsplit(b") ", 1)[1].split()
            return fields[19], int(fields[11]) + int(fields[12])
        except (OSError, ValueError, IndexError):
            pass


SAMPLES = PNG["SAMPLES"]
CLIENT_UID = int(next(line.split("=")[1] for line in CONFIG if line.startswith("list_uid=")))


def video_options():
    nr, edge = (os.environ.get("SINOPIA_CAMERA_" + key, "FAST") for key in ("NR", "EDGE"))
    fps = os.environ.get("SINOPIA_CAMERA_FPS", "auto")
    require(nr in MODES and edge in MODES, "invalid video processing")
    if fps != "auto":
        require(re.fullmatch(r"[1-9][0-9]?\.\.[1-9][0-9]?", fps), "expected MIN..MAX fps")
        low, high = map(int, fps.split(".."))
        require(low <= high <= PROFILE["session_video_fps"], "invalid fps range")
    return nr, edge, fps


DEVICE_ANGLES = {"normal": "0", "left-up": "90", "bottom-up": "180", "right-up": "270"}


def settled_angle(call):
    call("ClaimAccelerometer")
    try:
        # A first claim can restart sampling with a stale cached orientation.
        # Allow the system proxy's 700 ms settling interval before reading it.
        time.sleep(1)
        for _ in range(10):
            angle = DEVICE_ANGLES.get(call("AccelerometerOrientation"))
            if angle is not None:
                return angle
            time.sleep(.1)
        raise ValueError("hold the tablet upright or select a manual angle")
    finally:
        call("ReleaseAccelerometer")


def device_angle():
    try:
        from gi.repository import Gio, GLib
    except ImportError as exc:
        raise ValueError("SensorProxy needs PyGObject or a manual angle") from exc
    name = "net.hadess.SensorProxy"
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)

        def call(method):
            interface, params = name, None
            if method == "AccelerometerOrientation":
                interface, params = "org.freedesktop.DBus.Properties", GLib.Variant("(ss)", (name, method))
                method = "Get"
            result = bus.call_sync(name, "/net/hadess/SensorProxy", interface, method, params,
                                   None, Gio.DBusCallFlags.NONE, 1000, None)
            if method == "Get":
                return result.unpack()[0]

        return settled_angle(call)
    except GLib.Error as exc:
        raise ValueError("SensorProxy unavailable, select a manual angle") from exc


class VideoPose:
    def __init__(self, side, sensor, device):
        angle = PNG["rotation"](side, sensor, device)
        mirror = side == "front"
        self.width, self.height, self.filters = PNG["image_transform"](
            PW["WIDTH"], PW["HEIGHT"], angle, mirror)
        self.description = (f"sensor_angle={sensor} device_angle={device} rotation={angle} "
                            f"mirror={int(mirror)} output={self.width}x{self.height}")


def sample_metrics(luma):
    mean, variance, bins = PNG["luma_metrics"](luma)
    clipped = sum(n for code, n in bins.items() if code >= PROFILE["session_clip_level"])
    return (f"mean={mean:.3f} variance={variance:.3f} stddev={variance**.5:.3f} "
            f"clip_ppm={clipped*1_000_000//len(luma)}")


def read_stream(root, stopped, seconds=PROFILE["session_video_seconds"], provider=None, sink=None,
                controls=("FAST", "FAST", "auto"), *, pose):
    """One bounded pipe, held open before shot-01. Only header fields reach video.txt."""
    commands = root / "commands"
    pipe = commands / "video"
    os.mkfifo(pipe, 0o600)
    with os.fdopen(os.open(pipe, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as stream:
        if os.geteuid() == 0:
            os.fchown(stream.fileno(), CLIENT_UID, CLIENT_UID)
        return consume_video(stream, root, stopped, seconds, sink, controls, provider, pose)


def consume_video(stream, root, stopped, seconds, sink, controls, provider, pose):
    initial = process_ticks(provider)
    sampled = time.monotonic_ns()
    cpu_start = time.process_time_ns()
    total, idle = cpu_sample()
    (root / "commands/shot-01").touch(mode=0o600, exist_ok=False)
    until = clock() + seconds + 10
    last_ticks, last_sample = initial, sampled
    deadline = clock() + 6

    def pause():
        require(clock() < min(until, deadline) and not (root/"commands/closed").exists(),
                "video interrupted")
        select.select([stream], [], [], .1)

    def row():
        data = b""
        while len(data) < 224:
            data += stream.readline(224 - len(data))
            if data.endswith(b"\n"):
                return data[:-1]
            pause()
        raise ValueError("invalid video row")

    shape = row()
    require(re.fullmatch(rb"(?:[1-9][0-9]{0,8} ){6}[1-9][0-9]?", shape), "invalid preview header")
    w, h, declared, buffers, depth, low, high = map(int, shape.split())
    nr, edge, fps = controls
    require((w, h) == (PW["WIDTH"], PW["HEIGHT"]) and depth == min(declared, buffers)
            and declared <= 255 and low <= high <= PROFILE["session_video_fps"]
            and fps in ("auto", f"{low}..{high}"), "invalid preview profile")
    report, delays = [], []
    count = delivered = previous = client_cpu = max_gap = delivery_gap = 0
    samples = {}
    while True:
        deadline = clock() + 6
        data = row()
        end = re.fullmatch(rb"END ([0-9]{1,5}) ([0-9]{1,5}) ([0-9]{1,14})", data)
        if end:
            requested, completed, cpu = map(int, end.groups())
            require(completed == count and count <= requested <= seconds*high
                    and client_cpu <= cpu <= 10**13, "invalid video counts")
            break
        require(count < seconds*high and clock() < until, "video limit")
        require(re.fullmatch(rb"(?:-?[0-9]{1,19} ){8}-?[0-9]{1,3}", data), "invalid video row")
        i, sensor, exposure, iso, start, ready, client_ticks, noise, sharp = map(int, data.split())
        require(i == count+1 and previous < sensor < 2**63 and -1 <= iso <= 1_000_000 and
                -1 <= exposure <= 10**10 and client_cpu <= client_ticks <= 10**13 and
                -1 <= noise <= 255 and -1 <= sharp <= 255 and
                0 < start <= ready <= time.monotonic_ns(), "invalid video timing")
        pixels = bytearray(PW["SIZE"])
        remaining = memoryview(pixels)
        while remaining:
            n = stream.readinto(remaining)
            if n is None:
                pause()
            else:
                require(n > 0, "short video frame")
                remaining = remaining[n:]
        received = time.monotonic_ns()
        require(received - start <= 12_000_000_000, "stale frame")
        if count:
            max_gap = max(max_gap, sensor - previous)
            delivery_gap = max(delivery_gap, received - last_received)
        else:
            first, origin, first_received = sensor, start, received
        if initial and (ticks := process_ticks(provider)):
            last_ticks, last_sample = ticks, received
        if sink:
            if not stopped.is_set():
                try:
                    sink.write(pixels)
                    delivered += 1
                except (BrokenPipeError, ConnectionResetError, TimeoutError):
                    # Stop refilling. Drain the outstanding HAL requests so
                    # the producer can release every leased buffer normally.
                    (root/"commands/stop").touch(mode=0o600)
                    stopped.set()
        else:
            delivered += 1
            if i == 1:
                samples["start"] = (i, pixels)
            if i > 2:
                distance = abs((previous-first)*2 - seconds*10**9)
                if "middle" not in samples or distance < nearest:
                    nearest = distance
                    samples["middle"] = samples["end"]
            samples["end"] = (i, pixels)
        count, previous, client_cpu, last_received = i, sensor, client_ticks, received
        delays.append((received-start)/1e6)
        report.append(f"frame={i} timestamp_ns={sensor} exposure_ns={exposure} ISO={iso} "
                      f"NR={noise} edge={sharp} client_ms={(ready-start)/1e6:.3f} service_ms={delays[-1]:.3f}")
    require(count >= 3 or sink, "fewer than three video samples")
    duration = max(1, received-origin) if count else 1
    provider_pct = -1
    if initial and last_ticks[0] == initial[0] and last_sample > sampled:
        provider_pct = (last_ticks[1]-initial[1])*1e11/os.sysconf("SC_CLK_TCK")/(last_sample-sampled)
    service_cpu = time.process_time_ns() - cpu_start
    now, sleeping = cpu_sample()
    system = 100*(1-(sleeping-idle)/(now-total)) if now > total else -1
    sensor_fps = (count-1)*1e9/(previous-first) if count > 1 else 0
    steady = (count-1)*1e9/(received-first_received) if count > 1 else 0
    if samples:
        for name in SAMPLES:
            number, pixels = samples[name]
            with (root / f"{name}.i420").open("xb") as file:
                os.fchmod(file.fileno(), 0o600)
                file.write(PNG["orient_sample"](bytes(pixels), w, h, pose.filters))
            metrics = sample_metrics(memoryview(pixels)[:w*h])
            report.append(f"sample={name} frame={number} {metrics}")
    report.append(f"I420 {w}x{h} frames={count} requested={requested} delivered={delivered} "
                  f"lost={requested-delivered} pipeline_max={declared} max_buffers={buffers} depth={depth} "
                  f"target_fps={low}..{high} NR={nr} edge={edge} elapsed_ms={duration/1e6:.3f} "
                  f"fps={delivered*1e9/duration:.3f} steady_fps={steady:.3f} sensor_fps={sensor_fps:.3f} "
                  f"latency_ms={sum(delays)/max(1,count):.3f} max_ms={max(delays, default=0):.3f} "
                  f"client_cpu_pct={cpu*100/duration:.2f} service_cpu_pct={service_cpu*100/duration:.2f} "
                  f"provider_cpu_pct={provider_pct:.2f} max_sensor_gap_ms={max_gap/1e6:.3f} "
                  f"max_service_gap_ms={delivery_gap/1e6:.3f} system_busy_pct={system:.2f} {pose.description}")
    return "\n".join(report) + "\n"


def user_process(args, user, **kwargs):
    with open(HERE / "android-camera-pipewire.py", "rb") as script:
        return subprocess.Popen(["/usr/bin/python3", "-I", "-B", "-", *args],
                                stdin=script, **user, **kwargs)


class Publisher:
    def __init__(self, user, fmt, pose):
        plugins = PNG["plugins"]("rawparse", "videofilter", "pipewire")
        self.socket, child = socket.socketpair()
        self.socket.settimeout(1)
        self.linked = False
        with child:
            self.proc = user_process(["publish", plugins, str(child.fileno()),
                                      str(PROFILE["session_video_fps"]), fmt, *pose.filters],
                                     user, pass_fds=(child.fileno(),))

    def status(self):
        if self.proc.poll() is not None:
            return "gone"
        if select.select([self.socket], [], [], 0)[0]:
            event = self.socket.recv(1)
            if event == b"R" and not self.linked:
                print("Sinopia Video/Source ready, waiting for consumer", flush=True)
            elif event == b"L":
                self.linked = True
            else:
                return "gone"
        return "linked" if self.linked else "waiting"

    def write(self, pixels):
        self.socket.sendall(pixels)

    def stop(self):
        try:
            self.socket.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def close(self):
        self.socket.close()
        try:
            self.proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()


class Trial:
    def __init__(self, account, options, *, measure=None, calls=None):
        self.uid, self.gid = account.pw_uid, account.pw_gid
        side, steps, nr, edge, mode, self.angle = options
        if self.angle == "auto":
            self.angle = device_angle()
        self.side = side.partition(":")[0]
        self.mode = mode
        self.video = mode == "video"
        self.calls = calls
        self.publisher = self.recorded = None
        self.seconds = PROFILE["session_video_seconds"]
        if calls:
            require(self.video, "call profile required")
            self.seconds = PROFILE["session_call_seconds"]
        if mode not in ("jpeg", "video"):
            MERGE["check_merge"](self.angle)
        self.out = Path("/run") / ("sinopia-shot-" + secrets.token_hex(8))
        env = dict(PATH=os.environ["PATH"], LC_ALL="C", SINOPIA_CAMERA_CONSENT="pipe",
                   SINOPIA_CAMERA_NR=nr, SINOPIA_CAMERA_EDGE=edge)
        if measure:
            self.out, self.seconds = measure
            del env["SINOPIA_CAMERA_CONSENT"]
        if self.video:
            env["SINOPIA_VIDEO_SECONDS"] = str(self.seconds)
            self.controls = video_options()
            env["SINOPIA_CAMERA_NR"], env["SINOPIA_CAMERA_EDGE"], env["SINOPIA_CAMERA_FPS"] = self.controls
            space = os.statvfs("/run")
            require(space.f_bavail * space.f_frsize >= PROFILE["session_video_reserve_mib"] * 1024**2,
                    "insufficient space in /run")
        if "SINOPIA_CAMERA_EV" in os.environ:
            env["SINOPIA_CAMERA_EV"] = os.environ["SINOPIA_CAMERA_EV"]
        elif steps is not None:
            env["SINOPIA_CAMERA_EV"] = str(steps)
        if mode == "jpeg":
            env["SINOPIA_CAMERA_ANGLE"] = self.angle
        # Only this trial owns the volatile directory. Release it after the last reader.
        self.storage = tempfile.TemporaryDirectory(dir="/run", prefix="sinopia-frame-")
        self.root = Path(self.storage.name)
        env["SINOPIA_CAMERA_VOLATILE"] = str(self.root)
        (self.root / "commands").mkdir()
        self.stopped = threading.Event()
        command = CONTROL["start_command"](side, self.out, env, mode if mode in ("video", "jpeg") else "yuv")
        print("Trial reports", self.out, flush=True)
        self.approved = False
        self.proc = subprocess.Popen(command, env=env, stdin=subprocess.PIPE, start_new_session=True)

    def video_pose(self):
        mount = (self.out / "sensor").read_text()
        require(re.fullmatch(r"(0|90|180|270)\n", mount), "missing camera-list sensor angle")
        return VideoPose(self.side, int(mount), self.angle)

    def publish(self):
        self.pose = self.video_pose()
        self.publisher = Publisher(*self.calls, self.pose)

    def approve(self):
        self.approved = True
        self.proc.stdin.write(b"approve\n")
        self.proc.stdin.close()

    def poll(self):
        if self.proc.poll() is not None:
            return "ended"
        if (self.root / "commands/closed").exists():
            return "closing"
        if (self.root / "output/ready").exists():
            return "active"
        if (self.out / "ready").exists():
            return "ready"
        return "preparing"

    def stop(self):
        if not self.proc.stdin.closed:
            self.proc.stdin.close()
        if self.publisher:
            self.publisher.stop()
        if not self.stopped.is_set():
            self.stopped.set()
            (self.root / "commands/stop").touch(mode=0o600)

    def finish(self):
        self.stop()
        self.proc.wait()
        try:
            return self.check_end()
        finally:
            self.storage.cleanup()
            if self.publisher:
                self.publisher.close()

    def check_end(self):
        log = CONTROL["REPORT"]["read_log"](self.out / "run.txt").splitlines()
        end = log[-1] if log else ""
        require(end.startswith("END ") and " stop=0 reports=0 clean=0 efs=0 " in end,
                "cleanup not confirmed, inspect END before retrying")
        if self.proc.returncode == 0 and self.recorded:
            if not self.calls:
                private = Path(tempfile.mkdtemp(prefix="sinopia-video-", dir="/run"))
                for name in SAMPLES:
                    os.link(self.root / f"{name}.i420", private / f"{name}.i420")
                print("Private samples", private, flush=True)
            with (self.out / "video.txt").open("x") as report:
                report.write(self.recorded)
            print(self.recorded.splitlines()[-1], flush=True)
        return self.proc.returncode == 0 or (not self.approved and " consent=1 camera-frame=skip " in end)

    def capture(self, n):
        with CONTROL["session"](self.out) as (root, limit):
            require(root == self.root and not self.stopped.is_set(), "session changed")
            if self.video:
                provider = provider_process(self.proc.pid)
                self.recorded = read_stream(root, self.stopped, self.seconds, provider,
                                            self.publisher, self.controls,
                                            pose=self.pose if self.publisher else self.video_pose())
                return self.recorded
            result = {}
            first, path, _ = CONTROL["request"](root, self.out, limit, n, jpeg=self.mode == "jpeg", result=result)
            with open(path, "rb", opener=PNG["private_open"]) as source:
                if self.mode == "jpeg":
                    data = source.read(PNG["private_file"](source))
                    require(data.startswith(b"\xff\xd8") and data.endswith(b"\xff\xd9"), "invalid JPEG")
                    return data
                if self.mode in ("auto", "plain"):
                    enabled = self.mode == "auto" and MERGE["needs_filter"](result)
                    started = clock()
                    data = PNG["render"](source, self.angle, self.uid, self.gid, jpeg=True,
                                         transform=MERGE["denoise"] if enabled else None)
                    elapsed = round((clock()-started)*1000)
                    with (self.out / "processing.txt").open("a") as log:
                        print(f"frame={result['frame']} denoise={int(enabled)} jpeg_ms={elapsed}", file=log)
                    return data
                return PNG["render"](source, self.angle, self.uid, self.gid,
                                     transform=partial(MERGE["merge"], batch=(first, n)))


class Broker:
    def __init__(self, factory, reply, pool):
        self.factory, self.reply, self.pool = factory, reply, pool
        self.state = "mapping"
        self.trial = self.pending = self.challenge = None
        self.deadline = clock() + STARTUP

    def transition(self, state, *args):
        self.state = state
        self.reply(state, *args)

    def close(self):
        self.challenge = None
        self.next_options = None
        if self.trial:
            self.trial.stop()
            self.transition("closing")

    def command(self, packet):
        op, *args = packet
        if self.state == "mapping":
            require(clock() < self.deadline, "window mapping expired")
            require(packet == ["mapped"], "expected mapped window")
            print("WINDOW MAPPED • first frame painted, window active", flush=True)
            self.transition("idle", PROFILE, MODES)
        elif op == "close" and not args:
            self.close()
        elif (op == "open" and self.state == "idle") or (op == "switch" and self.state == "active"):
            options = settings(args)
            if self.trial:
                self.close()
                self.next_options = options
            else:
                self.start(options)
        elif self.state == "ready" and packet == ["approve", self.challenge]:
            require(clock() < self.deadline, "approval expired")
            self.challenge = None
            if getattr(self.trial, "calls", None):
                self.trial.publish()
                self.transition("listening")
            else:
                self.trial.approve()
                self.transition("opening")
        elif self.state == "active":
            single = self.single
            require((single and packet == (["record"] if self.video else ["shoot"])) or
                    (not single and op == "burst" and len(args) == 1 and
                     type(args[0]) is int and args[0] in (2, 4, 8)), "invalid capture")
            n = 1 if single else args[0]
            require(n <= self.remaining, "session limit")
            self.remaining -= n
            self.pending = self.pool.submit(self.trial.capture, n)
            self.transition("capturing")
        else:
            raise ValueError("unexpected command")

    def start(self, options):
        self.remaining = 1 if options[4] == "video" else PROFILE["session_max_shots"]
        self.video = options[4] == "video"
        self.single = options[4] != "yuv"
        self.next_options = None
        self.trial = self.factory(options)
        self.transition("preparing")

    def tick(self):
        if self.state == "mapping":
            require(clock() < self.deadline, "window not mapped and active within startup budget")
        if not self.trial:
            return
        phase = self.trial.poll()
        publisher = getattr(self.trial, "publisher", None)
        if publisher and self.state != "closing":
            status = publisher.status()
            if status == "gone" or (self.state == "listening" and clock() >= self.deadline):
                self.close()
                return
            if self.state == "listening" and status == "linked" and phase == "ready":
                self.trial.approve()
                self.transition("opening")
        if self.state == "closing":
            self.trial.stop()
            if phase == "ended" and (not self.pending or self.pending.done()):
                self.pending = None
                saved_video = self.video and not publisher and bool(self.trial.recorded)
                success = self.trial.finish()
                self.trial = None
                if not success:
                    self.reply("failed")
                elif saved_video:
                    self.reply("recorded")
                if self.next_options and success:
                    self.start(self.next_options)
                else:
                    self.transition("idle", PROFILE, MODES)
        elif self.pending:
            if self.pending.done():
                try:
                    data = self.pending.result()
                except (BrokenPipeError, ConnectionResetError):
                    if not publisher:
                        raise
                    self.close()
                    return
                self.pending = None
                if self.video:
                    self.trial.recorded = data
                else:
                    self.reply("photo", "jpg" if self.single else "png", self.remaining, photo=data)
                if self.remaining and phase == "active":
                    self.transition("active", self.remaining)
                else:
                    self.close()
        elif phase in ("ended", "closing"):
            self.close()
        elif self.state == "preparing" and phase == "ready":
            self.deadline = clock() + 110
            self.challenge = secrets.token_hex(16)
            self.transition("ready", self.challenge)
        elif self.state == "ready" and clock() >= self.deadline:
            self.close()
        elif self.state == "opening" and phase == "active":
            if publisher:
                self.remaining = 0
                self.pending = self.pool.submit(self.trial.capture, 1)
                self.transition("capturing")
            else:
                self.transition("active", self.remaining)


def serve(conn, identity, app, factory, check=active_session):
    creds = peer(conn, app.pid, identity[1])
    conn.settimeout(2)
    with ThreadPoolExecutor(max_workers=1) as pool:
        broker = Broker(factory, partial(send, conn), pool)
        next_check = 0
        try:
            while True:
                ready = select.select([conn], [], [], .08)[0]
                if app.poll() is not None:
                    require(broker.state != "mapping", "application exited before mapping")
                    return
                if ready or clock() >= next_check or (broker.pending and broker.pending.done()):
                    require(check() == identity, "graphical session changed")
                    next_check = clock() + .35
                if ready:
                    broker.command(receive(conn, creds))
                broker.tick()
        except (EOFError, ConnectionResetError, BrokenPipeError):
            require(broker.state != "mapping", "application disconnected before mapping")
        finally:
            if broker.trial:
                broker.trial.stop()
                pool.shutdown(wait=True, cancel_futures=True)
                broker.trial.finish()


def measurement(args):
    limit = PROFILE["session_video_max_seconds"]
    require(len(args) in (2, 3) and re.fullmatch(r"/run/[A-Za-z0-9_-]+", args[0])
            and re.fullmatch(r"[1-9][0-9]{0,2}", args[1]) and int(args[1]) <= limit,
            f"expected --measure /run/NEW_NAME 1..{limit} [front|front:2|rear]")
    side = args[2] if len(args) == 3 else "front"
    nr, edge, _ = video_options()
    options = settings([side, None, nr, edge, "video", os.environ.get("SINOPIA_CAMERA_ANGLE", "auto")])
    return options, (Path(args[0]), int(args[1]))


def measure(args):
    options, spec = measurement(args)
    require(not spec[0].exists() and not spec[0].is_symlink(), "new result directory required")
    trial = Trial(pwd.getpwuid(0), options, measure=spec)
    try:
        # The trial shell validates its own consent file and deadline.
        while trial.poll() in ("preparing", "ready"):
            time.sleep(.1)
        require(trial.poll() == "active", "video trial ended before recording")
        trial.recorded = trial.capture(1)
    finally:
        ok = trial.finish()
    require(ok and trial.proc.returncode == 0, "video measurement failed")


def call_profile(args):
    fmt = args[0] if args else PW["FORMATS"][0]
    seconds = args[1] if len(args) == 2 else str(PROFILE["session_call_seconds"])
    require(len(args) <= 2 and fmt in PW["FORMATS"] and re.fullmatch(r"[1-9][0-9]{0,2}", seconds)
            and int(seconds) <= PROFILE["session_video_max_seconds"], "invalid call format or duration")
    return fmt, int(seconds)


def launch():
    args = sys.argv[1:]
    require(os.geteuid() == 0, "run as root")
    require(HERE.parent.parent == Path("/run"), "extract the kit directly under /run")
    PNG["check_tmpfs"](HERE)
    os.environ["PATH"] = "/usr/sbin:/usr/bin:/sbin:/bin"
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    subprocess.run(["sha256sum", "--quiet", "-c", "SHA256SUMS"], cwd=HERE.parent, check=True)
    if args[:1] == ["--measure"]:
        return measure(args[1:])
    calls = args[:1] == ["--calls"]
    check = args[:1] == ["--check"]
    if calls:
        fmt, PROFILE["session_call_seconds"] = call_profile(args[1:])
    require(args in ([], ["--video"]) or calls
            or check and len(args) == 2 and args[1] in ("list", "sample", *PW["BROWSERS"]),
            "expected --video, --calls [I420|NV12|YUY2 [SECONDS]] or --check list|sample|firefox|chromium")
    identity = active_session()
    owner = pwd.getpwuid(identity[1])
    uid, gid = owner.pw_uid, owner.pw_gid
    runtime = PNG["runtime_directory"](str(uid))
    for name in ("wayland-0", "bus"):
        info = (runtime / name).lstat()
        require(stat.S_ISSOCK(info.st_mode) and info.st_uid == uid, "missing user socket " + name)
    env = dict(PATH="/usr/bin:/bin", USER=owner.pw_name, LOGNAME=owner.pw_name, HOME=owner.pw_dir,
               XDG_RUNTIME_DIR=str(runtime), XDG_SESSION_TYPE="wayland", WAYLAND_DISPLAY="wayland-0",
               DBUS_SESSION_BUS_ADDRESS="unix:path=" + str(runtime / "bus"), GDK_BACKEND="wayland",
               LANG="C.UTF-8", GSETTINGS_BACKEND="memory", XDG_CACHE_HOME=str(runtime / "sinopia-cache"))
    if "SINOPIA_CAMERA_EV" in os.environ:
        steps = os.environ["SINOPIA_CAMERA_EV"]
        require(steps in {str(n) for n in range(-20, 21)}, "invalid forced compensation")
        env["SINOPIA_CAMERA_EV"] = steps
    user = dict(user=uid, group=gid, extra_groups=[], cwd="/", env=env, start_new_session=True)
    if check:
        plugins = PNG["plugins"]("pipewire") if args[1] == "sample" else ""
        with user_process([args[1], plugins], user) as child:
            try:
                require(child.wait(timeout=45) == 0, "user-session check failed")
            finally:
                if child.poll() is None:
                    child.terminate()
        return
    factory = partial(Trial, owner, calls=(user, fmt) if calls else None)
    with open(HERE / "android-camera-app.py", "rb") as source, tempfile.TemporaryDirectory(
            dir="/run", prefix="sinopia-ui-") as directory, socket.socket(
                socket.AF_UNIX, socket.SOCK_SEQPACKET) as listener:
        fcntl.flock(source, fcntl.LOCK_EX | fcntl.LOCK_NB)
        os.chmod(directory, 0o711)
        path = directory + "/camera"
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
        listener.bind(path)
        os.chown(path, uid, gid)
        os.chmod(path, 0o600)
        listener.listen(1)
        # Direct child, no runuser wrapper PID and no inherited root groups.
        app = subprocess.Popen(["/usr/bin/python3", "-I", "-B", "-", path, *sys.argv[1:]], stdin=source,
                               **user)
        try:
            deadline = clock() + STARTUP
            while clock() < deadline:
                require(app.poll() is None, "GTK exited before mapping, check GTK 4 and Wayland")
                if select.select([listener], [], [], .2)[0]:
                    conn, _ = listener.accept()
                    with conn:
                        try:
                            peer(conn, app.pid, uid)
                        except ValueError:
                            continue
                        listener.close()
                        serve(conn, identity, app, factory)
                        return
            raise ValueError("no GTK connection, window not mapped")
        finally:
            if app.poll() is None:
                app.terminate()
            app.wait(timeout=5)


def interrupt(signum, frame):
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(sig, signal.SIG_IGN)
    raise KeyboardInterrupt


if __name__ == "__main__":
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(sig, interrupt)
    try:
        launch()
    except (OSError, ValueError, subprocess.SubprocessError, KeyboardInterrupt) as error:
        sys.exit("Sinopia camera stopped: " + (str(error) or "interrupted"))

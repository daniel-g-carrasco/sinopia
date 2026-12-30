"""Private camera source test. No host multimedia sockets or hardware."""
import io
import os
from pathlib import Path
import runpy
import select
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve()
CAMERA = HERE.parents[1] / "camera"
S = runpy.run_path(str(CAMERA / "android-camera-service.py"))
PW = S["PW"]


# Expected corner indices TL, TR, BL, BR after clockwise rotation and
# front-only mirror. Keep this independent of the production arithmetic.
POSES = [
    ("normal",    "0",   270, "3120", 90,  "2031"),
    ("left-up",   "90",  180, "2301", 180, "3210"),
    ("bottom-up", "180", 90,  "0213", 270, "1302"),
    ("right-up",  "270", 0,   "1032", 0,   "0123"),
]


def quadrants(i):
    half = PW["WIDTH"] // 2
    a, b, c, d = (bytes([v+i]) * half for v in (40, 60, 70, 90))
    return ((a+b)*(PW["HEIGHT"]//2) + (c+d)*(PW["HEIGHT"]//2)
            + bytes([128]) * (PW["SIZE"]//3))


def corners(data, width):
    y = PW["WIDTH"] * PW["HEIGHT"]
    return tuple(data[k] for k in (0, width-1, y-width, y-1))


def expected(order, i):
    return tuple((40,60,70,90)[int(k)]+i for k in order)


class CallTests(unittest.TestCase):
    def test_selected_sensor_and_jpeg_use_list(self):
        rows = ("cameras: 3\nrear: 4x4 id=0 orientation=90 logical=no\n"
                "front: 4x4 id=1 orientation=270 logical=no\nfront: 4x4 id=2 orientation=180 logical=no\n")
        sensor = S["CONTROL"]["REPORT"]["sensor_angle"]
        self.assertEqual(sensor(rows, "front:2"), 180)
        for selection in ("front", "rear:1", "front:3"):
            with self.assertRaises(ValueError):
                sensor(rows, selection)
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)/"camera-list/clients"
            folder.mkdir(parents=True)
            (folder/"cameras").write_text(rows)
            cmd = '. "$repo/camera/android-camera-host.sh"; camera_angle; camera_angle 90'
            for camera, result in (("front","270\n180\n"), ("rear","90\n180\n"), ("front:2","180\n90\n")):
                out = subprocess.check_output(["sh", "-ec", cmd], text=True,
                    env=dict(os.environ, repo=str(CAMERA.parent), work=work, SINOPIA_CAMERA=camera))
                self.assertEqual(out, result)

    def test_unknown_pose_releases_accelerometer(self):
        called = []
        with patch.object(time, "sleep"), self.assertRaises(ValueError):
            S["settled_angle"](called.append)
        self.assertEqual((called[0], called[-1]), ("ClaimAccelerometer", "ReleaseAccelerometer"))

    def test_sample_orientation_and_mirror(self):
        try:
            S["PNG"]["plugins"]("rawparse", "videofilter")
        except ValueError as exc:
            self.skipTest(str(exc))
        for name, angle, front, selfie, rear, normal in POSES:
            with patch.object(time, "sleep"):
                device = S["settled_angle"](lambda key: name if key == "AccelerometerOrientation" else None)
            self.assertEqual(device, angle)
            for side, sensor, rotation, order in (("front",270,front,selfie), ("rear",90,rear,normal)):
                pose = S["VideoPose"](side, sensor, angle)
                self.assertIn(f"rotation={rotation} ", pose.description)
                self.assertEqual((pose.width, pose.height), (720,1280) if rotation in (90,270) else (1280,720))
                t = time.monotonic_ns()
                stream = io.BytesIO(b"1280 720 6 8 6 8 30\n" + b"".join(
                    f"{i} {i} 1000 100 {t} {t} 0 1 1\n".encode() + quadrants(i)
                    for i in range(1,4)) + b"END 3 3 0\n")
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    (root/"commands").mkdir()
                    report = S["consume_video"](stream, root, threading.Event(), 1, None,
                                                ("FAST", "FAST", "auto"), None, pose)
                    self.assertIn(pose.description, report)
                    self.assertIn("sample=middle frame=2 mean=67.000 variance=325.000", report)
                    data = (root/"middle.i420").read_bytes()
                    self.assertEqual(corners(data, pose.width), expected(order, 2), (name,side))

    def test_clip_includes_exact_boundary(self):
        self.assertEqual(S["sample_metrics"](bytes([249,250])),
                         "mean=249.500 variance=0.250 stddev=0.500 clip_ppm=500000")

    def test_video_duration_and_front_default(self):
        opts, spec = S["measurement"](["/run/test", "5"])
        self.assertEqual((opts[0], opts[4], spec), ("front", "video", (Path("/run/test"), 5)))
        limit = S["PROFILE"]["session_video_max_seconds"]
        self.assertEqual(S["measurement"](["/run/a", str(limit), "front:2"])[0][0], "front:2")
        for args in (["/run/a/b", "5"], ["/run/a", "0"], ["/run/a", "5", "front:3"],
                     ["/run/a", str(limit+1)], ["/run/a", "-1"]):
            with self.assertRaises(ValueError):
                S["measurement"](args)

    def test_video_processing_and_advertised_rate_selection(self):
        with patch.dict(os.environ, {"SINOPIA_CAMERA_NR": "HIGH_QUALITY",
                                     "SINOPIA_CAMERA_EDGE": "OFF", "SINOPIA_CAMERA_FPS": "15..30"}):
            self.assertEqual(S["video_options"](), ("HIGH_QUALITY", "OFF", "15..30"))
            for value in ("0..30", "1..31", "30..15", "15.30", "15..30/"):
                os.environ["SINOPIA_CAMERA_FPS"] = value
                with self.assertRaises(ValueError):
                    S["video_options"]()
            os.environ["SINOPIA_CAMERA_FPS"] = "auto"
            os.environ["SINOPIA_CAMERA_EDGE"] = "UNKNOWN"
            with self.assertRaises(ValueError):
                S["video_options"]()
        rows = list(S["CONTROL"]["REPORT"]["quality_report"](
            "quality camera 1 front\nquality fps 8 30\nquality fps 30 30\nquality fps hidden\n"
            "quality pipeline_depth 7\n"))
        self.assertIn("pipeline_depth=7", rows)
        self.assertIn("fps=8..30 30..30", rows)

    def test_call_budget(self):
        self.assertEqual(S["call_profile"](["NV12", "300"]), ("NV12", 300))
        self.assertEqual(S["call_profile"]([]), ("I420", 15))
        for args in (["YUY2", "301"], ["I420", "0"], ["private", "10"]):
            with self.assertRaises(ValueError):
                S["call_profile"](args)

    def test_count_active_links_only_for_our_output(self):
        node = dict(id=33, type="PipeWire:Interface:Node",
                    info=dict(props={"node.name": PW["NAME"], "media.class": "Video/Source"}))
        def link(output, state="active"):
            return dict(type="PipeWire:Interface:Link", info={"output-node-id": output, "state": state})
        self.assertIsNone(PW["lookup"]([link(1)]))
        self.assertEqual(PW["lookup"]([node, link(33, "paused"), link(3)]), 0)
        self.assertEqual(PW["lookup"]([node, link(33), link(33)]), 2)
        with self.assertRaises(ValueError):
            PW["lookup"]([node, node])

    def test_cpu_uses_only_provider_child(self):
        path = Path("/proc/self/stat")
        self.assertIsNotNone(S["process_ticks"](path))
        with subprocess.Popen([S["PROVIDER"], "5"], executable="/usr/bin/sleep") as child:
            try:
                self.assertEqual(S["provider_process"](os.getpid()), Path("/proc")/str(child.pid)/"stat")
            finally:
                child.terminate()

    @unittest.skipUnless(os.getuid() and all(shutil.which(x) for x in
                         ("bwrap", "dbus-run-session", "pipewire", "wireplumber", "pw-dump", "gst-launch-1.0")),
                         "needs unprivileged user, PipeWire, Bubblewrap and GStreamer")
    def test_real_private_graph_and_separate_consumer(self):
        try:
            S["PNG"]["plugins"]("rawparse", "pipewire", "videofilter")
        except ValueError as exc:
            self.skipTest(str(exc))
        cmd = ["bwrap", "--unshare-all", "--die-with-parent", "--ro-bind", "/usr", "/usr",
               "--ro-bind", "/etc", "/etc", "--symlink", "usr/bin", "/bin", "--symlink", "usr/lib", "/lib",
               "--symlink", "usr/lib64", "/lib64", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
               "--tmpfs", "/run", "--dir", "/run/pw", "--ro-bind", CAMERA, "/test/camera",
               "--ro-bind", HERE, "/test/tests/test_camera_pipewire.py", "--clearenv",
               "--setenv", "XDG_RUNTIME_DIR", "/run/pw", "--setenv", "PIPEWIRE_RUNTIME_DIR", "/run/pw",
               "--setenv", "HOME", "/run/pw", "--setenv", "PATH", "/usr/bin:/bin",
               "--setenv", "GIO_USE_VFS", "local", "--", "/usr/bin/dbus-run-session", "--", "sh", "-ec",
               """chmod 700 /run/pw
                  pipewire & sleep .4
                  wireplumber & sleep .6
                  python3 -I -B /test/tests/test_camera_pipewire.py private"""]
        result = subprocess.run(cmd, capture_output=True, timeout=45, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("lock revoked", result.stdout)
        self.assertEqual(result.stdout.count("consumer OK"), len(POSES))


def wait_for(predicate):
    until = time.monotonic() + 6
    while not predicate():
        assert time.monotonic() < until, "graph timeout"
        time.sleep(.04)


def revoke_while_linked(user, plugins):
    """Simulate a lock via serve's login check with a live PipeWire reader."""
    from concurrent.futures import ThreadPoolExecutor
    from types import SimpleNamespace
    import json
    import socket

    locked = threading.Event()
    entered = threading.Event()
    identity = ("isolated", os.getuid())
    root = Path("/run/pw")
    (root/"commands").mkdir()
    (root/"sensor").write_text("270\n")

    class Trial(S["Trial"]):
        def __init__(self, options):
            self.root = self.out = root
            self.calls = (user, "I420")
            self.angle, self.side = options[-1], options[0]
            self.proc = SimpleNamespace(stdin=SimpleNamespace(closed=True))
            self.stopped = threading.Event()
            self.approved = False
            self.publisher = None

        def poll(self):
            return "active" if self.approved else "ready"

        def approve(self):
            self.approved = True

        def capture(self, n):
            self.publisher.write(quadrants(0))
            entered.set()
            assert self.stopped.wait(5)

        def finish(self):
            if self.publisher:
                self.publisher.close()

    app = SimpleNamespace(pid=os.getpid(), poll=lambda: None)
    a, b = socket.socketpair(type=socket.SOCK_SEQPACKET)
    a.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
    b.settimeout(6)
    with ThreadPoolExecutor(max_workers=1) as pool, a, b:
        task = pool.submit(S["serve"], a, identity, app, Trial, lambda: None if locked.is_set() else identity)
        for command, state in ((["mapped"], "idle"), (["open","front",None,"FAST","FAST","video","0"], "preparing")):
            b.send(json.dumps(command).encode())
            assert json.loads(b.recv(4096))[0] == state
        _, challenge = json.loads(b.recv(4096))
        b.send(json.dumps(["approve",challenge]).encode())
        assert json.loads(b.recv(4096))[0] == "listening"
        wait_for(lambda: PW["links"]() == 0)
        cmd = PW["pipeline"](plugins) + ["pipewiresrc", "target-object=" + PW["NAME"],
                                    "!", "videoconvert", "!", "video/x-raw,format=I420", "!", "fakesink"]
        env = dict(os.environ, GST_PLUGIN_SYSTEM_PATH_1_0="", GST_REGISTRY="/dev/null")
        with subprocess.Popen(cmd, env=env) as consumer:
            try:
                assert entered.wait(5) and PW["links"]() == 1
                locked.set()
                assert str(task.exception(timeout=5)) == "graphical session changed"
                assert (root/"commands/stop").exists()
                wait_for(lambda: PW["links"]() is None)
                print("lock revoked", flush=True)
            finally:
                consumer.terminate()


def graph():
    assert os.environ["PIPEWIRE_RUNTIME_DIR"] == "/run/pw"
    user = dict(cwd="/", env=os.environ.copy())
    plugins = S["PNG"]["plugins"]("pipewire")
    revoke_while_linked(user, plugins)
    for fmt, (_, angle, _, order, _, _) in zip((*PW["FORMATS"], "I420"), POSES):
        pose = S["VideoPose"]("front", 270, angle)
        publisher = S["Publisher"](user, fmt, pose)
        try:
            wait_for(lambda: PW["links"]() == 0)
            assert publisher.status() == "waiting"
            with S["user_process"](["list", plugins], user) as child:
                assert child.wait(timeout=4) == 0
            cmd = PW["pipeline"](plugins) + [
                "pipewiresrc", "target-object=" + PW["NAME"], "num-buffers=7", "!", "videoconvert",
                "!", f"video/x-raw,format=I420,width={pose.width},height={pose.height}", "!", "fdsink", "fd=1"]
            env = dict(os.environ, GST_PLUGIN_SYSTEM_PATH_1_0="", GST_REGISTRY="/dev/null")
            with subprocess.Popen(cmd, stdout=subprocess.PIPE, env=env) as consumer:
                try:
                    wait_for(lambda: publisher.status() == "linked")
                    # Discard one possible neutral negotiation buffer. Check
                    # four corners for rotation and exactly one selfie mirror.
                    size = PW["SIZE"]
                    data = bytearray()
                    for i in range(20):
                        if consumer.poll() is not None:
                            break
                        block = quadrants(i)
                        try:
                            publisher.write(block)
                        except BrokenPipeError:
                            break
                        until = time.monotonic() + .04
                        while time.monotonic() < until and select.select([consumer.stdout], [], [], .01)[0]:
                            chunk = os.read(consumer.stdout.fileno(), size)
                            if not chunk:
                                break
                            data.extend(chunk)
                    assert consumer.wait(timeout=4) == 0
                    data.extend(consumer.stdout.read())
                    assert len(data) == size*7
                    frames = [corners(memoryview(data)[i:], pose.width) for i in range(size, len(data), size)]
                    assert set(frames) <= {expected(order, i) for i in range(20)}, frames
                    assert len(set(frames)) >= 3, frames
                finally:
                    consumer.terminate()
            wait_for(lambda: publisher.status() == "gone")
            print("consumer OK", fmt, flush=True)
        finally:
            publisher.stop()
            publisher.close()
        wait_for(lambda: PW["links"]() is None)


if __name__ == "__main__" and sys.argv[1:] == ["private"]:
    graph()

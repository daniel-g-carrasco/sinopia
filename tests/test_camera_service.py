"""Public session protocol, private review and active-seat gate. No hardware."""
from concurrent.futures import ThreadPoolExecutor
import contextlib
import io
import json
import os
from pathlib import Path
import runpy
import socket
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

CAMERA = Path(__file__).resolve().parents[1] / "camera"
S = runpy.run_path(str(CAMERA / "android-camera-service.py"))
APP = runpy.run_path(str(CAMERA / "android-camera-app.py"), run_name="camera_app")
OPTIONS = ["rear", -10, "FAST", "HIGH_QUALITY", "jpeg", "270"]
IDENTITY = ("2", os.getuid())
ACTIVE = "Active=yes\nState=active\nClass=user\nSeat=seat0\nRemote=no\nType=wayland\nLockedHint=no\nUser=1000"


class Fake:
    def __init__(self, options):
        self.jpeg = options[4] != "yuv"
        self.recorded = None
        self.phase = "ready"
        self.events = []
        self.finished = threading.Event()

    def poll(self):
        return self.phase

    def approve(self):
        self.events.append("approve")
        self.phase = "active"

    def capture(self, n):
        self.events.append(n)
        return b"synthetic"

    def stop(self):
        self.phase = "ended"

    def finish(self):
        self.finished.set()
        return True


class Protocol(unittest.TestCase):
    def setUp(self):
        self.runs = []
        self.messages = []
        pool = ThreadPoolExecutor(max_workers=1)
        self.addCleanup(pool.shutdown)
        self.broker = S["Broker"](self.factory, self.reply, pool)
        self.command = self.broker.command

    def factory(self, options):
        if self.runs:
            self.assertTrue(self.runs[-1].finished.is_set())
        self.runs.append(Fake(options))
        return self.runs[-1]

    def reply(self, *args, **kw):
        self.messages.append((args, kw))

    def ready(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.command(["mapped"])
        self.command(["open", *OPTIONS])
        self.broker.tick()
        self.assertEqual(self.broker.state, "ready")
        self.assertFalse(self.runs[0].events)
        return ["approve", self.broker.challenge]

    def test_refuse_before_mapping_stale_consent_and_capture_before_approval(self):
        with self.assertRaises(ValueError):
            self.command(["open", *OPTIONS])
        self.broker.deadline = 0
        with self.assertRaisesRegex(ValueError, "not mapped"):
            self.broker.tick()
        self.broker.deadline = float("inf")
        challenge = self.ready()
        for packet in (["approve", "invalid"], ["shoot"], ["burst", 2]):
            with self.assertRaises(ValueError):
                self.command(packet)
        self.broker.deadline = 0
        with self.assertRaises(ValueError):
            self.command(challenge)
        self.broker.tick()
        self.broker.tick()
        self.assertTrue(self.runs[0].finished.is_set())
        self.assertFalse(self.runs[0].events)

    def test_sharing_requires_demand_and_last_unlink_interrupts_capture(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.command(["mapped"])
        self.command(["open", "front", None, "FAST", "FAST", "video", "270"])
        trial = self.runs[0]
        trial.calls = True
        trial.publish = lambda: setattr(trial, "publisher", trial)
        status = "waiting"
        trial.status = lambda: status
        stop = threading.Event()
        trial.capture = lambda n: stop.wait(3)
        trial.stop = lambda: (stop.set(), Fake.stop(trial))
        self.broker.tick()
        self.command(["approve", self.broker.challenge])
        self.broker.tick()
        self.assertEqual(self.broker.state, "listening")
        self.assertFalse(trial.events)
        status = "linked"
        self.broker.tick()
        self.assertEqual(trial.events, ["approve"])
        self.broker.tick()
        self.assertEqual(self.broker.state, "capturing")
        status = "gone"
        self.broker.tick()
        self.assertTrue(stop.is_set())
        self.broker.pending.result(timeout=1)
        self.broker.tick()
        self.assertEqual(self.broker.state, "idle")
        self.assertTrue(trial.finished.is_set())
        self.assertFalse(any(msg[0][0] in ("photo", "recorded") for msg in self.messages))

    def test_repeat_change_needs_new_consent_burst_and_limit(self):
        approve = self.ready()
        self.command(approve)
        self.broker.tick()
        for i in range(2):
            self.command(["shoot"])
            self.broker.pending.result(timeout=1)
            self.broker.tick()
        self.assertEqual(self.runs[0].events, ["approve", 1, 1])
        self.command(["switch", "front:2", 0, "OFF", "FAST", "yuv", "90"])
        self.broker.tick()
        self.broker.tick()
        with self.assertRaises(ValueError):
            self.command(approve)
        self.command(["approve", self.broker.challenge])
        self.broker.tick()
        for packet in (["shoot"], ["burst", 3], ["burst", True]):
            with self.assertRaises(ValueError):
                self.command(packet)
        self.command(["burst", 8])
        self.broker.pending.result(timeout=1)
        self.broker.tick()
        self.broker.tick()
        self.assertEqual(self.runs[1].events, ["approve", 8])
        self.assertEqual(self.broker.state, "idle")
        self.assertEqual([msg[0][1] for msg in self.messages if msg[0][0]=="photo"], ["jpg", "jpg", "png"])

    def test_cancel_switch_and_idle_expiry(self):
        self.command(self.ready())
        self.broker.tick()
        self.command(["switch", *OPTIONS])
        self.command(["close"])
        self.broker.tick()
        self.assertEqual(len(self.runs), 1)
        self.command(["open", *OPTIONS])
        self.broker.tick()
        self.command(["approve", self.broker.challenge])
        self.broker.tick()
        self.runs[-1].phase = "closing"
        self.broker.tick()
        self.broker.tick()
        self.assertEqual(self.broker.state, "idle")

    def test_no_paths_commands_extra_arguments_or_private_camera(self):
        for i, bad in enumerate(("front:3", 21, "fast", "off", "/run/other", "45")):
            options = OPTIONS.copy()
            options[i] = bad
            with self.assertRaises(ValueError):
                S["settings"](options)
        with self.assertRaises(ValueError):
            S["settings"]([*OPTIONS, "extra"])

    def test_active_unlocked_local_wayland_only(self):
        query = S["active_session"]
        for value in (None, "Active=yes", "State=active", "Remote=no", "LockedHint=no", "Type=wayland",
                      "Class=user", "Seat=seat0", "User=1000"):
            with patch.dict(query.__globals__, login=lambda *a: "2" if a[0] == "show-seat"
                            else ACTIVE.replace(value or "absent", "")):
                if value:
                    with self.assertRaises(ValueError):
                        query()
                else:
                    self.assertEqual(query(), ("2", 1000))

    def test_peer_pid_uid_packet_credentials_and_sealed_photo(self):
        with contextlib.ExitStack() as stack:
            a, b = [stack.enter_context(x) for x in socket.socketpair(type=socket.SOCK_SEQPACKET)]
            for pid, uid in ((os.getpid()+1, os.getuid()), (os.getpid(), os.getuid()+1)):
                with self.assertRaises(ValueError):
                    S["peer"](a, pid, uid)
            creds = S["peer"](a, os.getpid(), os.getuid())
            a.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
            b.send(b'["mapped"]')
            self.assertEqual(S["receive"](a, creds), ["mapped"])
            b.send(b"x"*513)
            with self.assertRaises(ValueError):
                S["receive"](a, creds)
            subprocess.run([sys.executable, "-I", "-c", 'import os,sys; os.write(int(sys.argv[1]), b"[1]")',
                            str(b.fileno())], pass_fds=(b.fileno(),), check=True)
            with self.assertRaises(ValueError):
                S["receive"](a, creds)
            S["send"](a, "photo", "jpg", 7, photo=b"bytes")
            data, fds, *_ = socket.recv_fds(b, 512, 1)
            self.assertEqual(json.loads(data), ["photo", "jpg", 7])
            with os.fdopen(fds[0], "rb") as file:
                self.assertEqual(file.read(), b"bytes")
                with self.assertRaises(OSError):
                    os.write(file.fileno(), b"!")

    def test_lock_disconnect_and_process_death_stop_session(self):
        for event in ("lock", "disconnect", "dead"):
            with contextlib.ExitStack() as stack:
                a, b = [stack.enter_context(x) for x in socket.socketpair(type=socket.SOCK_SEQPACKET)]
                a.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
                b.settimeout(3)
                current = SimpleNamespace(locked=False, dead=False)
                app = SimpleNamespace(pid=os.getpid(), poll=lambda: 1 if current.dead else None)
                check = lambda: ("3", os.getuid()) if current.locked else IDENTITY
                runner = stack.enter_context(ThreadPoolExecutor(max_workers=1))
                stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
                worker = runner.submit(S["serve"], a, IDENTITY, app, self.factory, check)
                try:
                    for command, result in ((["mapped"], "idle"), (["open", *OPTIONS], "preparing")):
                        b.send(json.dumps(command).encode())
                        self.assertEqual(json.loads(b.recv(512))[0], result)
                    challenge = json.loads(b.recv(512))[1]
                    b.send(json.dumps(["approve", challenge]).encode())
                    self.assertEqual(json.loads(b.recv(512))[0], "opening")
                    self.assertEqual(json.loads(b.recv(512))[0], "active")
                    if event == "disconnect":
                        b.close()
                    elif event == "dead":
                        current.dead = True
                    else:
                        current.locked = True
                    self.assertTrue(self.runs[-1].finished.wait(2))
                    if event == "lock":
                        with self.assertRaisesRegex(ValueError, "session changed"):
                            worker.result(timeout=1)
                    else:
                        worker.result(timeout=1)
                finally:
                    b.close()

    def test_real_client_death_after_approval_aborts_pending_capture(self):
        # Both sockets are private to the test. Exercise inherited SO_PASSCRED
        # on a real listener and a separate child PID.
        child = """
import json, socket, sys
c = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
c.connect(sys.argv[1])
def send(*args):
    c.send(json.dumps(args).encode())
def expect(state):
    row = json.loads(c.recv(1024))
    assert row[0] == state
    return row
send("mapped")
expect("idle")
send("open", *json.loads(sys.argv[2]))
expect("preparing")
send("approve", expect("ready")[1])
expect("opening")
expect("active")
send("shoot")
expect("capturing")
sys.stdin.readline()
"""
        started, stopped = threading.Event(), threading.Event()

        class Pending(Fake):
            def capture(self, n):
                started.set()
                if not stopped.wait(4):
                    raise AssertionError("stop must precede waiting for capture")
                return b"discard"

            def stop(self):
                stopped.set()
                super().stop()

        with tempfile.TemporaryDirectory() as work, socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as listener:
            path = work + "/socket"
            listener.bind(path)
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
            listener.settimeout(4)
            listener.listen(1)
            with subprocess.Popen([sys.executable, "-I", "-c", child, path, json.dumps(OPTIONS)],
                                  stdin=subprocess.PIPE) as app:
                conn, _ = listener.accept()
                trial = Pending(OPTIONS)
                with conn, ThreadPoolExecutor(max_workers=1) as pool, contextlib.redirect_stdout(io.StringIO()):
                    task = pool.submit(S["serve"], conn, IDENTITY, app, lambda _: trial, lambda: IDENTITY)
                    try:
                        self.assertTrue(started.wait(3))
                    finally:
                        app.kill()
                    app.wait(timeout=2)
                    task.result(timeout=3)
                self.assertTrue(stopped.is_set() and trial.finished.is_set())

    def test_save_only_explicitly_in_private_folder_no_replacement(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work) / "Pictures"
            with patch.object(subprocess, "check_output", return_value=str(folder)):
                target = APP["save"](("jpg", b"test"))
                self.assertEqual(target.parent, folder / "Sinopia")
                self.assertEqual(target.stat().st_mode & 0o777, 0o600)
                self.assertEqual(target.parent.stat().st_mode & 0o777, 0o700)
                second = APP["save"](("jpg", b"test2"))
                self.assertNotEqual(second, target)
                self.assertEqual(target.read_bytes(), b"test")
                target.parent.chmod(0o755)
                with self.assertRaises(ValueError):
                    APP["save"](("png", b"test"))
            with patch.object(subprocess, "check_output", return_value=str(Path.home())):
                with self.assertRaises(ValueError):
                    APP["save"](("jpg", b"test"))

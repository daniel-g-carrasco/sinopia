"""Drive real GTK widgets on a disposable Broadway display and private D-Bus."""
import os
from pathlib import Path
import runpy
import socket
import subprocess
import sys
import tempfile
import unittest

TOOLS = ["/usr/bin/" + name for name in ("gtk4-broadwayd", "dbus-run-session", "python3", "xdg-user-dir")]


class Headless(unittest.TestCase):
    @unittest.skipUnless(all(Path(tool).exists() for tool in TOOLS), "requires GTK Broadway and D-Bus")
    def test_isolated_window_consent_review_switch_save_and_stop(self):
        with tempfile.TemporaryDirectory() as work:
            env = dict(PATH="/usr/bin:/bin", HOME=work, TMPDIR=work, XDG_RUNTIME_DIR=work,
                       GDK_BACKEND="broadway", BROADWAY_DISPLAY=":17", GSK_RENDERER="cairo",
                       GTK_A11Y="none", GSETTINGS_BACKEND="memory", GIO_USE_VFS="local")
            if subprocess.run([TOOLS[2], "-I", "-c", "import gi; gi.require_version('Gtk','4.0')"],
                              env=env, capture_output=True).returncode:
                self.skipTest("requires system GTK introspection")
            config = Path(work) / ".config"
            config.mkdir()
            (config / "user-dirs.dirs").write_text('XDG_PICTURES_DIR="$HOME/Pictures"\n')
            script = """
                gtk4-broadwayd -u "$HOME/http" :17 &
                b=$!
                trap 'kill "$b"' EXIT
                sleep .3
                python3 -I -B "$1" isolated
                python3 -I -B "$1" video
                python3 -I -B "$1" calls
            """
            result = subprocess.run([TOOLS[1], "--", "sh", "-ec", script, "sh", Path(__file__).resolve()],
                                    env=env, capture_output=True, timeout=22, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("WINDOW MAPPED", result.stdout)
            self.assertNotIn("Traceback", result.stderr)
            photos = list((Path(work) / "Pictures/Sinopia").iterdir())
            self.assertEqual(sorted(p.suffix for p in photos), [".jpg", ".png"])
            for p in photos:
                self.assertEqual(p.stat().st_mode & 0o777, 0o600)


def drive():
    assert os.environ["GDK_BACKEND"] == "broadway" and "DISPLAY" not in os.environ
    import threading
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf, Gio, GLib
    from concurrent.futures import ThreadPoolExecutor
    from types import SimpleNamespace
    test = runpy.run_path(str(Path(__file__).with_name("test_camera_service.py")))
    image = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 320, 240)
    image.fill(0x664422ff)
    samples = [image.save_to_bufferv(codec, [], [])[1] for codec in ("jpeg", "png")]

    call = sys.argv[1] == "calls"
    video = sys.argv[1] == "video"
    connected = False
    release = threading.Event()
    events = []

    class Trial(test["Fake"]):
        calls = call

        def publish(self):
            self.publisher = self
            events.append("published")

        def status(self):
            return "linked" if connected else "waiting"

        def approve(self):
            if call:
                assert events == ["published"] and connected
                events.append("opened")
            super().approve()

        def capture(self, n):
            if call:
                events.append("stream")
                assert release.wait(5)
                return "video measurements"
            if video:
                assert n == 1
                return "video measurements"
            assert n == (1 if self.jpeg else 4)
            return samples[0 if self.jpeg else 1]

    steps = iter(("idle", "ready", "active", "idle") if video else ("idle", "ready", "active", "active", "ready", "active", "active", "idle"))
    if call:
        test["S"]["PROFILE"]["session_call_seconds"] = 300
        steps = iter(("idle", "ready", "listening", "capturing") * 2 + ("idle",))
    expected = next(steps)
    index = 0

    def tap():
        nonlocal expected, index, connected
        app = Gio.Application.get_default()
        w = app and app.get_active_window()
        if not w or w.state != expected:
            return True
        if call and index in (2, 6):
            assert events == ["published"] and w.options()[0] == "front"
            assert w.stop.get_sensitive() and not w.keep.get_visible()
            connected = True
            index += 1
            expected = next(steps)
            return True
        if call and index in (3, 7):
            assert w.video_seconds == 300
            assert w.status.get_mapped() and w.status.has_css_class("live")
            assert "condivisione" in w.status.get_text() and w.stop.get_mapped() and w.stop.get_sensitive()
            release.set()
            index += 1
            expected = next(steps)
            return True
        if call and index in (4, 8):
            assert events == ["published", "opened", "stream"] and not w.status.has_css_class("live")
            if index == 8:
                w.close()
                index += 1
                return False
            events.clear()
            connected = False
            release.clear()
        if video and index == 3:
            assert not w.keep.get_visible() and "Tre campioni" in w.note.get_text()
            w.close()
            index += 1
            return False
        if index in (3, 6):
            assert w.photo[1] == samples[0 if index == 3 else 1]
            assert w.picture.get_paintable() and w.keep.get_sensitive()
            w.keep.emit("clicked")
            assert w.saved
            if index == 3:
                w.dark.set_active(True)
                w.side.set_selected(2)
                w.ev.set_selected(2)
        if index == 7:
            w.close()
            index += 1
            return False
        target = w.stop if index == 6 else w.action
        assert target.get_sensitive() and w.is_active()
        target.emit("clicked")
        index += 1
        expected = next(steps)
        return True

    GLib.timeout_add(75, tap)
    identity = ("test", os.getuid())
    user = SimpleNamespace(pid=os.getpid(), poll=lambda: None)
    a, b = socket.socketpair(type=socket.SOCK_SEQPACKET)
    a.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
    with ThreadPoolExecutor(max_workers=1) as pool, a, b:
        task = pool.submit(test["S"]["serve"], a, identity, user, Trial, lambda: identity)
        test["APP"]["run"](b, video, call)
        b.close()
        task.result(timeout=3)
    assert index == (9 if call else 4 if video else 8)


if __name__ == "__main__" and sys.argv[1:] in (["isolated"], ["video"], ["calls"]):
    drive()

"""Exercise the matrix with a fake Wayland session and recorded counter shapes."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import urllib.request

MATRIX = Path(__file__).resolve().parents[1] / "video" / "browser-matrix.sh"


class BrowserMatrix(unittest.TestCase):
    def invoke(self, *args, **env):
        return subprocess.run([MATRIX, *args], env=dict(os.environ, **env),
                              text=True, capture_output=True, timeout=15, check=True).stdout

    def test_plan(self):
        plan = self.invoke("plan", "web", "gst").splitlines()
        self.assertEqual(len(set(plan)), 32)
        self.assertIn("web hevc-2160.mp4", plan)
        self.assertIn("gst av1-1440.webm", plan)
        with self.assertRaises(subprocess.CalledProcessError):
            self.invoke("plan", "web", SINOPIA_CODECS="bad")

    def test_ephemeral_servers(self):
        with tempfile.TemporaryDirectory() as work:
            processes = []
            ports = set()
            try:
                for _ in range(2):
                    server = subprocess.Popen([MATRIX.parent / "web-video-test", work, "0"],
                                              text=True, stdout=subprocess.PIPE)
                    processes.append(server)
                    port = int(server.stdout.readline().removeprefix("listening="))
                    ports.add(port)
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=3) as response:
                        self.assertIn(b"getVideoPlaybackQuality", response.read())
                self.assertEqual(len(ports), 2)
            finally:
                for server in processes:
                    server.terminate()
                    server.communicate(timeout=3)

    def test_units_and_reports(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            (folder / "vp9-720.webm").touch()
            fake = folder / "fake"
            fake.write_text(r"""#!/bin/sh
case ${0##*/} in
    loginctl)
        case "$*" in
            *ActiveSession*) echo 9 ;;
            *Type*) echo wayland ;;
            *Class*) echo user ;;
            *User*) id -u ;;
        esac ;;
    runuser) shift 3; exec "$@" ;;
    mktemp)
        case "$*" in
            *out/*) exec /usr/bin/mktemp "$@" ;;
            *sinopia-instance*) exec /usr/bin/mktemp "$SINOPIA_FILMS/instance.XXXXXXXX" ;;
            *) exec /usr/bin/mktemp -d "$SINOPIA_FILMS/tmp.XXXXXXXX" ;;
        esac ;;
    flatpak)
        case "$1" in
            list) printf 'org.gnome.Epiphany\tstable\tsystem\norg.gnome.Epiphany\tstable\tuser\n' ;;
            ps) if [ -e "$SINOPIA_FILMS/instance" ]; then echo 1234; fi ;;
            kill) [ "$2" = 1234 ] || exit 1
                echo kill >> "$SINOPIA_FILMS/stops"
                rm "$SINOPIA_FILMS/instance" ;;
        esac ;;
    systemd-run)
        echo "$*" >>"$SINOPIA_FILMS/launches"
        case "$*" in
            *bench-films*)
                echo listening=32456; echo 'GET page'; echo 'event=playing'
                echo 'position=0.0 shown=0 dropped=0 paused=true'
                [ -z "$FAIL" ] || exit 0
                echo 'position=0.7 shown=22 dropped=0 paused=false'
                while [ ! -e "$SINOPIA_FILMS/finish-page" ]; do /bin/sleep 0.01; done
                rm "$SINOPIA_FILMS/finish-page"
                printf 'shown=42 dropped=3\nshown=12 dropped=0\n' ;;
            *gst-launch*)
                echo 'fps rendered: 50, dropped: 2,'
                while [ ! -e "$SINOPIA_FILMS/finish-gst" ]; do /bin/sleep 0.01; done
                rm "$SINOPIA_FILMS/finish-gst"
                echo 'fps rendered: 80, dropped: 4, v4l2vp9dec' ;;
            *)
                case "$*" in
                    *--instance-id-fd=3*)
                        for f in "$SINOPIA_FILMS"/instance.*; do echo 1234 > "$f"; done
                        touch "$SINOPIA_FILMS/instance" ;;
                esac
                echo 'VK_ERROR_INCOMPATIBLE_DRIVER v4l2vp9dec' >&2
                echo 'ERROR url=https://example.invalid/do-not-share user=example' >&2 ;;
        esac ;;
    sleep)
        if [ "$1" = 12 ]; then
            if tail -1 "$SINOPIA_FILMS/launches" | grep -q gst-launch; then kind=gst; else kind=page; fi
            touch "$SINOPIA_FILMS/finish-$kind"
            /bin/sleep 0.12
        else /bin/sleep 0.01; fi ;;
    systemctl)
        case "$*" in
            *MainPID*) if [ "$FAIL" = launch ]; then echo 0; else echo 99999999; fi ;;
            *ActiveState*) echo inactive ;;
            *stop*browser*) echo browser >> "$SINOPIA_FILMS/stops" ;;
            *stop*films*) echo films >> "$SINOPIA_FILMS/stops" ;;
        esac ;;
    busctl) case "$*" in *get-property*) echo 'i 0' ;; esac ;;
    journalctl) echo journal ;;
esac
""")
            fake.chmod(0o755)
            for name in ("loginctl", "runuser", "flatpak", "systemd-run", "systemctl",
                         "mktemp", "journalctl", "busctl", "gst-launch-1.0", "epiphany", "sleep", "kill", "pgrep"):
                (folder / name).symlink_to(fake)
            result = self.invoke("run", "gst", "web", PATH=work + ":" + os.environ["PATH"],
                                 SINOPIA_FILMS=work, SINOPIA_HEIGHTS="720 1080", SINOPIA_CODECS="vp9")
            self.assertIn("30 2 - no n=2", result)
            self.assertEqual(result.count("29 3 - no n=3"), 3, result)
            self.assertEqual(result.count("missing clip"), 4)
            self.assertIn("v4l2vp9dec", result)
            self.assertNotIn("private", result)
            launched = (folder / "launches").read_text()
            self.assertIn("--system --branch=stable", launched)
            self.assertIn("--user --branch=stable", launched)
            self.assertEqual(launched.count("web-video-test"), 3)
            self.assertIn("playbin3", launched)
            self.assertIn("127.0.0.1:32456/", launched)
            self.assertIn("KillMode=control-group", launched)
            self.assertIn("RuntimeMaxSec=", launched)
            self.assertNotIn("ERROR", result)
            self.assertEqual((folder / "stops").read_text().split(),
                             "browser browser films browser kill films browser kill films".split())
            for fail in ("launch", "timeout"):
                failed = self.invoke("run", "web", PATH=work + ":" + os.environ["PATH"], FAIL=fail,
                                     SINOPIA_SCOPE="rpm", SINOPIA_FILMS=work, SINOPIA_HEIGHTS="720",
                                     SINOPIA_CODECS="vp9")
                self.assertIn("bench failed" if fail == "launch" else "startup-timeout", failed)
                self.assertEqual((folder / "stops").read_text().split()[-2:], ["browser", "films"])
            self.assertNotIn("--device=all", launched)

            for script in ("web-video-bench", "browser-matrix.sh", "web-video-test"):
                shutil.copy(MATRIX.parent / script, folder)
            diag = subprocess.run(
                [folder / MATRIX.name, "run", "web"], check=True, capture_output=True,
                text=True, timeout=15, env=dict(os.environ, PATH=work + ":" + os.environ["PATH"],
                    SINOPIA_GL="xclipse", SINOPIA_DIAG="1", SINOPIA_FILMS=work, SINOPIA_HEIGHTS="720", SINOPIA_CODECS="vp9"))
            trials = (folder / "launches").read_text()[len(launched):]
            self.assertEqual(trials.count("--setenv=FLATPAK_GL_DRIVERS=xclipse:default"), 2)
            self.assertEqual(trials.count("GL/xclipse/vulkan/icd.d/xclipse.json"), 2)
            self.assertEqual(diag.stdout.count("event=playing"), 3)
            self.assertEqual(diag.stdout.count("29 3 - no n=3 window=12s"), 3)
            self.assertIn("ERROR url=<hidden>", diag.stdout)
            self.assertNotIn("do-not-share", diag.stdout)
            for log in ("journal", "page", "player"):
                paths = list((folder / "out").glob(f"*/{log}.log"))
                self.assertEqual(len(paths), 3)
                for path in paths:
                    self.assertNotIn("do-not-share", path.read_text())

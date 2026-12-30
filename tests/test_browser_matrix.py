"""Exercise the matrix with a fake Wayland session and recorded counter shapes."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import urllib.error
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

    def test_single_file_alias_does_not_expose_its_directory(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            film = folder / "An arbitrary film name + spaces.mp4"
            film.write_bytes(b"0123456789")
            (folder / "other-file.txt").write_text("private fixture")
            server = subprocess.Popen([MATRIX.parent / "web-video-test", "--single-file", film, "0"],
                                      text=True, stdout=subprocess.PIPE)
            try:
                port = int(server.stdout.readline().removeprefix("listening="))
                base = f"http://127.0.0.1:{port}"
                request = urllib.request.Request(base + "/film", headers={"Range": "bytes=3-5"})
                with urllib.request.urlopen(request, timeout=3) as response:
                    self.assertEqual(response.status, 206)
                    self.assertEqual(response.headers["Content-Type"], "video/mp4")
                    self.assertEqual(response.read(), b"345")
                with self.assertRaises(urllib.error.HTTPError) as denied:
                    urllib.request.urlopen(base + "/other-file.txt", timeout=3)
                try:
                    self.assertEqual(denied.exception.code, 404)
                finally:
                    denied.exception.close()
            finally:
                server.terminate()
                server.communicate(timeout=3)

    def test_units_and_reports(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            for script in ("web-video-bench", "browser-matrix.sh", "web-video-test"):
                shutil.copy(MATRIX.parent / script, folder)
            shutil.copytree(MATRIX.parent / "config", folder / "config")
            (folder / "tools").mkdir()
            shutil.copy(MATRIX.parents[1] / "tools/filter-tablet-report.py", folder / "tools")
            probe = folder / "mfc-decode-test"
            probe.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$SINOPIA_FILMS/probes"\n'
                             'test -z "$REJECT_NODE"\n')
            probe.chmod(0o755)
            matrix = folder / MATRIX.name

            def run(*players, **env):
                return subprocess.run([matrix, "run", *players], check=True, capture_output=True,
                                      text=True, timeout=15, env=dict(os.environ, **env)).stdout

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
            list)
                printf 'org.gnome.Epiphany\tstable\tsystem\norg.gnome.Epiphany\tstable\tuser\norg.mozilla.firefox\tstable\tsystem\n'
                if [ -n "$SINOPIA_V4L2" ]; then
                    printf 'io.github.ungoogled_software.ungoogled_chromium\tstable\tsystem\n'
                fi ;;
            info) case "$*" in
                *ungoogled_chromium*) echo 'devices=all;' ;;
                *) echo 'devices=dri;' ;;
                esac ;;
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
                for word do
                    [ "${profile_next:-}" != yes ] || { cp "$word/user.js" "$word.saved"; break; }
                    [ "$word" != --profile ] || profile_next=yes
                done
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
                         "mktemp", "journalctl", "busctl", "gst-launch-1.0", "epiphany",
                         "firefox", "sleep", "kill", "pgrep"):
                (folder / name).symlink_to(fake)
            result = run("gst", "web", PATH=work + ":" + os.environ["PATH"],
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
                failed = run("web", PATH=work + ":" + os.environ["PATH"], FAIL=fail,
                                     SINOPIA_SCOPE="rpm", SINOPIA_FILMS=work, SINOPIA_HEIGHTS="720",
                                     SINOPIA_CODECS="vp9")
                self.assertIn("bench failed" if fail == "launch" else "startup-timeout", failed)
                self.assertEqual((folder / "stops").read_text().split()[-2:], ["browser", "films"])
            self.assertNotIn("--device=all", launched)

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

            for scope in ("rpm", "system"):
                private = folder / ("prime-" + scope)
                private.mkdir()
                (private / ("libavcodec.so.63" if scope == "rpm" else "libavcodec.so.61")).touch()
                run("firefox", PATH=work + ":" + os.environ["PATH"],
                            SINOPIA_SCOPE=scope, SINOPIA_FILMS=work, SINOPIA_HEIGHTS="720",
                            SINOPIA_CODECS="vp9", SINOPIA_V4L2="1", SINOPIA_FFMPEG=private.name,
                            SINOPIA_ALL_DEVICES="1")
            profiles = sorted(folder.glob("tmp.*.saved"))
            self.assertEqual(len(profiles), 2)
            for profile in profiles:
                self.assertIn('user_pref("media.hardware-video-decoding.force-enabled", true);',
                              profile.read_text())
            launched = (folder / "launches").read_text()
            self.assertIn("MOZ_LOG=PlatformDecoderModule:5,FFmpegVideo:5,FFmpegLib:5", launched)
            self.assertIn(f"env LD_LIBRARY_PATH={folder}/prime-rpm SINOPIA_V4L2_DEVICE=/dev/video5 firefox", launched)
            self.assertIn(f"--filesystem=xdg-run/prime-system:ro --env=LD_LIBRARY_PATH={folder}/prime-system", launched)
            self.assertIn("org.mozilla.firefox --no-remote --profile", launched)
            self.assertEqual(launched.count("--device=all"), 1)

            run("ungoogled", PATH=work + ":" + os.environ["PATH"],
                        SINOPIA_SCOPE="system", SINOPIA_FILMS=work, SINOPIA_HEIGHTS="720",
                        SINOPIA_CODECS="vp9", SINOPIA_V4L2="1", SINOPIA_ALL_DEVICES="1")
            chromium = (folder / "launches").read_text()[len(launched):]
            self.assertIn("io.github.ungoogled_software.ungoogled_chromium", chromium)
            self.assertIn("--ozone-platform=wayland", chromium)
            self.assertIn("--password-store=basic --use-gl=angle --use-angle=gl", chromium)
            self.assertIn("--enable-features=AcceleratedVideoDecoder,PreferV4L2VideoAcceleration,"
                          "AcceleratedVideoDecodeLinuxGL,AcceleratedVideoDecodeLinuxZeroCopyGL", chromium)
            self.assertNotIn("--device=all", chromium)
            self.assertIn("--probe-node legacy --device /dev/video6", (folder / "probes").read_text())
            self.assertIn("--probe-node stateful --device /dev/video5", (folder / "probes").read_text())
            with self.assertRaises(subprocess.CalledProcessError) as failed:
                run("ungoogled", PATH=work + ":" + os.environ["PATH"], SINOPIA_SCOPE="system",
                    SINOPIA_FILMS=work, SINOPIA_HEIGHTS="720", SINOPIA_CODECS="vp9",
                    SINOPIA_V4L2="1", REJECT_NODE="1")
            self.assertEqual(failed.exception.returncode, 2)
            self.assertEqual((folder / "launches").read_text(), launched + chromium)

            # The fake server waits for the measurement and the fake player saves user.js.
            (folder / "frame-study.py").write_text("""
import sys
from pathlib import Path
if sys.argv[1] == "measure":
    Path(__file__).with_name("finish-page").touch()
else:
    print("95 5 10 9.0")
""")
            for variant, value in (("direct", 1), ("copy", 0), ("queue", 6), ("light", None)):
                old = set(folder.glob("tmp.*.saved"))
                result = run("firefox", PATH=work + ":" + os.environ["PATH"], SINOPIA_SCOPE="system",
                             SINOPIA_FILMS=work, SINOPIA_HEIGHTS="720", SINOPIA_CODECS="vp9",
                             SINOPIA_V4L2="1", SINOPIA_FFMPEG="prime-system", SINOPIA_DIAG="1",
                             SINOPIA_FRAME_STUDY=variant, SINOPIA_QUERY="study=1")
                self.assertIn("95 5 - no n=10", result)
                profile, = set(folder.glob("tmp.*.saved")) - old
                pref = "media.ffmpeg.vaapi.force-surface-zero-copy"
                if variant == "queue":
                    pref = "media.video-queue.hw-accel-size"
                if value is None:
                    self.assertNotIn(pref, profile.read_text())
                else:
                    self.assertIn(f'user_pref("{pref}", {value});', profile.read_text())
            launches = (folder / "launches").read_text()
            self.assertIn("MediaDecoder:5,MediaFormatReader:5,Dmabuf:4", launches)
            self.assertIn("MOZ_LOG=FFmpegVideo:4 ", launches)
            self.assertIn("&study=1&diag=1", launches)

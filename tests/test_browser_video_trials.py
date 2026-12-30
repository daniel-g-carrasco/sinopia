"""Exercise the ordered video trial suite and image configuration offline."""
import os
import re
import runpy
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

VIDEO = Path(__file__).resolve().parents[1] / "video"
TRIALS = VIDEO / "browser-video-trials"


class BrowserVideoTrials(unittest.TestCase):
    def test_kernel_fault_stops_further_steps_and_restores_session(self):
        names = subprocess.check_output([TRIALS, "--list"], text=True).splitlines()
        self.assertEqual(len(names), 11)
        fault = "firefox-hevc-1080p"
        later = "ungoogled-pause"
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            script = folder / TRIALS.name
            # Keep the test unprivileged and put runtime state in the fixture.
            runtime = folder / "runtime"
            runtime.mkdir()
            script.write_text(TRIALS.read_text().replace("/run/sinopia-", f"{runtime}/sinopia-")
                              .replace("[[ $EUID == 0 ]]", "true"))
            shutil.copytree(VIDEO / "config", folder / "config")
            (folder / "ffmpeg/61").mkdir(parents=True)
            (folder / "ffmpeg/61/libavcodec.so.61").touch()

            def fake(name, code):
                target = folder / name
                target.write_text("#!/bin/sh\nset -eu\n" + code)
                target.chmod(0o755)

            fake("loginctl", 'printf "%s\\n" "$*" >> "$TEST/calls"\n')
            fake("web-video-bench", '''
case "$1" in
    --session-id) echo 9 ;;
    --session)
        shift
        export XDG_RUNTIME_DIR="$TEST/runtime"
        case "$1 $2" in
            "gsettings get")
                case "$3" in *screensaver) echo true ;; *) echo 'uint32 300' ;; esac ;;
            "gsettings set") echo "$*" >> "$TEST/calls" ;;
            "busctl --user") echo 'b false' ;;
            *) exec "$@" ;;
        esac ;;
esac
''')
            fake("browser-matrix.sh", '''
echo "$2-${SINOPIA_CODECS}-${SINOPIA_HEIGHTS}" >> "$TEST/calls"
if [ -n "$SINOPIA_FRAME_STUDY" ]; then
    echo "$2 $SINOPIA_FRAME_STUDY $SINOPIA_SECONDS $SINOPIA_QUERY $SINOPIA_FILM_FILE" >> "$TEST/study"
    mkdir -p "$SINOPIA_TRACE_ROOT/run"
    echo metrics > "$SINOPIA_TRACE_ROOT/run/timeline.log"
    case "$2" in firefox) dec=h264_v4l2m2m ;; *) dec=V4L2StatefulVideoDecoder ;; esac
    echo "$2-system film 420 0 42 decoder@video5 n=15 $dec"
    exit
fi
case "$SINOPIA_CODECS" in
    h264) echo 'firefox-system h264-720.mp4 420 0 42 RDD@video5 n=15 h264_v4l2m2m' ;;
    hevc) touch "$TEST/fault"; echo 'firefox-system hevc-1080.mp4 0 0 42 no' ;;
esac
''')
            fake("journalctl", '''
printf 'journal %s\\n' "$*" >> "$TEST/calls"
case "$*" in *--since*) ;; *--sync*) exit 0 ;; *) exit 99 ;; esac
if [ -e "$TEST/fault" ]; then echo 'kernel: exynos-mfc: SYSMMU page fault'; fi
''')
            reports = folder / "reports"
            reports.mkdir()
            study = subprocess.run(
                ["bash", script, "--frame-study", "/run/a film.mp4"], text=True, capture_output=True,
                timeout=10, env=dict(os.environ, PATH=f"{work}:{os.environ['PATH']}", TEST=work,
                                     TABLET_REPORT_DIR=str(reports)))
            self.assertEqual(study.returncode, 0, study.stderr + study.stdout)
            self.assertEqual(study.stdout.count("PASS kernel=clean"), 11)
            self.assertEqual(len(list(reports.glob("*.timeline.log"))), 11)
            self.assertEqual((folder / "study").read_text().splitlines(), [
                "firefox control 60 study=1 ", "firefox control 120 study=1 /run/a film.mp4",
                "ungoogled control 60 study=1 ", "ungoogled control 120 study=1 /run/a film.mp4",
                "firefox light 60 study=1 ", "firefox light 120 study=1 /run/a film.mp4",
                "firefox detail 60 study=1 ", "firefox detail 120 study=1 /run/a film.mp4",
                *(f"firefox {variant} 60 study=1 " for variant in ("queue", "copy", "direct"))])
            keep = {"firefox-h264-720p", fault, later}
            result = subprocess.run(
                ["bash", script], text=True, capture_output=True, timeout=5,
                env=dict(os.environ, PATH=f"{work}:{os.environ['PATH']}", TEST=work,
                         SINOPIA_SKIP=" ".join(name for name in names if name not in keep)),
            )
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn("firefox-h264-720p PASS kernel=clean", result.stdout)
            self.assertIn(f"{fault} STOP kernel=decoder-error", result.stdout)
            self.assertNotIn(later, result.stdout)
            calls = (folder / "calls").read_text()
            self.assertIn("unlock-session 9", calls)
            self.assertIn("idle-delay 0", calls)
            self.assertIn("idle-delay uint32 300", calls)
            self.assertIn("lock-enabled false", calls)
            self.assertIn("lock-enabled true", calls)
            self.assertIn("--since ", calls)
            self.assertNotIn("--lines", calls)
            self.assertFalse(list(runtime.glob("sinopia-ffmpeg-61.*")))

    @unittest.skipUnless(shutil.which("node"), "Node.js is needed for the page simulation")
    def test_page_checks_frames_after_seek_and_pause(self):
        page = runpy.run_path(VIDEO / "web-video-test")["PAGE"].decode()
        scripts = re.findall(r"<script>(.*?)</script>", page, re.S)
        native = r"""
{
const query = process.argv[1];
const realTimeout = setTimeout, realInterval = setInterval, start = Date.now();
globalThis.setTimeout = (cb, ms) => realTimeout(cb, ms / 10);
globalThis.setInterval = (cb, ms) => realInterval(cb, ms / 10);
globalThis.performance = { now: () => (Date.now() - start) * 10 };
const marks = [];
const v = {
  addEventListener(event, cb) { if (event === 'seeking') cb(); },
  _time: 0, frames: 0, paused: false, seeking: false, duration: 20,
  get currentTime() { return this._time; },
  set currentTime(value) {
    this.seeking = true;
    realTimeout(() => { this._time = value; this.seeking = false; }, 25);
  },
  pause() { this.paused = true; },
  play() { this.paused = false; return Promise.resolve(); },
  getVideoPlaybackQuality() { return { totalVideoFrames: this.frames, droppedVideoFrames: 0 }; },
};
realInterval(() => {
  if (!v.paused && !v.seeking) {
    v._time += 0.05;
    v.frames++;
  }
}, 5);
globalThis.location = { search: query };
globalThis.document = { hidden: false, getElementById: id => id === 'v' ? v : { getContext: () => ({}) } };
globalThis.fetch = url => {
  const event = new URLSearchParams(url.split('?')[1]);
  if (event.has('page_ms')) {
    if (event.get('seeks') !== '1' || event.get('hidden') !== '0' ||
        event.get('duration_ms') !== '20000' || !(Number(event.get('pos_ms')) > 0)) process.exit(1);
    console.log("sample");
    process.exit(0);
  }
  if (event.has('action')) {
    if (event.get('status') !== 'ok') { console.error(url); process.exit(1); }
    marks.push(event.get('action'));
    if (event.get('action') === 'pause' && Number(event.get('elapsed')) < 10) process.exit(1);
    if (marks.length === 2) { console.log(marks.join(',')); process.exit(0); }
  }
  return Promise.resolve();
};
realTimeout(() => process.exit(2), 4000);
}
"""
        for query, marks in (("?f=demo&seek=12,3", "seek-forward,seek-back"),
                             ("?f=demo&pause=10", "pause,resume"),
                             ("?f=demo&study=1", "sample")):
            with self.subTest(query=query):
                result = subprocess.run(["node", "-e", native + "\n".join(scripts), query],
                                        capture_output=True, text=True, timeout=6)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), marks)

    def test_image_overlay_writes_only_per_app_overrides(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            root = folder / "root"
            root.mkdir()
            libs = folder / "libs"
            libs.mkdir()
            for name in ("libavcodec.so.61", "libavutil.so.59", "libswresample.so.5"):
                (libs / (name + ".1")).write_bytes(b"fixture")
                (libs / name).symlink_to(name + ".1")
            config = VIDEO / "config/mfc-stateful"
            command = [config / "install-image.sh", root, libs]
            subprocess.run(command, check=True, timeout=5)
            subprocess.run(command, check=True, timeout=5)
            packages = dict((kind, app) for kind, _, app in
                            map(str.split, (config / "browser-packages.tsv").read_text().splitlines()))
            overrides = root / "var/lib/flatpak/overrides"
            self.assertEqual({p.name for p in overrides.iterdir()},
                             {packages["firefox"], packages["ungoogled"]})
            firefox = (overrides / packages["firefox"]).read_text()
            self.assertIn("VK_DRIVER_FILES=", firefox)
            self.assertIn("DRIRC_CONFIGDIR=", firefox)
            self.assertIn("LD_LIBRARY_PATH=/var/lib/sinopia/ffmpeg/61", firefox)
            self.assertIn("filesystems=/var/lib/sinopia/ffmpeg/61:ro;", firefox)
            self.assertNotIn("devices=", firefox)
            self.assertTrue((root / "var/lib/sinopia/ffmpeg/61/libavcodec.so.61").is_file())
            self.assertTrue((root / "usr/lib/environment.d/70-sinopia-flatpak-gl.conf").is_file())

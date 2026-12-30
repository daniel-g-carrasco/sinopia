"""Reproduce the R04 mount order and exercise the tablet runner without hardware."""
import hashlib
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CAMERA = ROOT / "camera"


class CheckFailureTest(unittest.TestCase):
    def test_denied_exec_is_not_a_registration_timeout(self):
        report = runpy.run_path(str(CAMERA / "android-camera-report.py"))
        path = "/trial/vendor/android-camera-list"
        self.assertIn("client execution denied", report["hints"](path + ": Permission denied"))
        for executable, role in ((path, "client"), ("/trial/android-camera-exec", "launcher")):
            event = report["trace_event"](f'execve("{executable}", ["hidden"], 0) = -1 EACCES')
            self.assertEqual(event, f"execve {role} EACCES")
        self.assertEqual(list(report["stage_lines"]("allocator: check execution failed", [])),
                         ["allocator: check execution failed"])


@unittest.skipUnless(shutil.which("bwrap") and os.path.exists("/usr/bin/sh"), "needs Bubblewrap")
class TrialTest(unittest.TestCase):
    sandbox = ["bwrap", "--unshare-all", "--uid", "0", "--gid", "0", "--die-with-parent",
               "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin",
               "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64", "--dev", "/dev"]

    @classmethod
    def setUpClass(cls):
        test = subprocess.run([*cls.sandbox, "--", "/bin/sh", "-c", "true"],
                              capture_output=True, timeout=5)
        if test.returncode:
            raise unittest.SkipTest("local user namespaces unavailable")

    def test_real_bubblewrap_parent_creation_under_private_umask(self):
        # /dev/null stands in for a device. No actual heap or video node.
        script = """
        umask 077
        repo=$1
        . "$repo/camera/android-camera-host.sh"
        mode=camera-frame
        init_check() {
            shift
            bwrap --unshare-all --ro-bind /usr /usr --symlink usr/lib /lib --symlink usr/lib64 /lib64 \
                --dev /dev --dir /trial "$@" -- /usr/bin/stat -c %a /trial/vendor /dev/dma_heap
        }
        set -- --ro-bind /usr/bin/true /trial/vendor/libnativewindow.so \
               --dev-bind /dev/null /dev/dma_heap/system
        init_check "$mode" "$@" --dir /trial/vendor
        camera_init_check "$@"
        """
        lines = subprocess.check_output(["sh", "-ec", script, "sh", ROOT], text=True, timeout=10)
        self.assertEqual(lines.splitlines(), ["700", "700", "711", "711"])

    def test_denied_check_execution_stops_after_first_attempt(self):
        script = """
        . /guest
        camera_query() {
            echo '/trial/vendor/android-camera-list: Permission denied' >&2
            return 1
        }
        camera_wait_service allocator mock "$$"
        """
        result = subprocess.run(
            [*self.sandbox, "--ro-bind", CAMERA / "android-camera-guest.sh", "/guest",
             "--dir", "/trial/clients", "--symlink", "/usr/bin", "/system/bin",
             "--", "/bin/sh", "-ec", script], text=True, capture_output=True, timeout=4)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout.strip(), "allocator: check execution failed", result.stderr)

    def trial(self, scenario, approval=None):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        kit = base / "kit"
        camera = kit / "camera"
        camera.mkdir(parents=True)
        ram = base / "ram"
        ram.mkdir()
        (ram / "clock").write_text("1 0\n")
        for name in ("android-camera-trial.sh", "profile.sh", "android-camera-host.sh", "android-camera-report.py"):
            shutil.copyfile(CAMERA / name, camera / name)
        # Keep the actual runner, selection parser, checksums and consent logic.
        # Supply only simulated commands, timestamps and stage results in this namespace.
        with (camera / "android-camera-host.sh").open("a") as out:
            out.write("""
blockdev() { echo 1; }
findmnt() { return 1; }
strace() { return 1; }
bwrap() { return 1; }
make_camera_nodes() { [ "$scenario" != nodes ] || [ "$mode" != camera-frame ]; }
sleep() {
    case $scenario in
        timeout) echo '122 0' > /run/clock ;;
        interrupt) kill -TERM "$$" ;;
        link) ln -s /dev/null /run/result/consent ;;
        *) test -f /run/result/ready && touch /run/result/consent ;;
    esac
}
""")
        (camera / "android-root.sh").write_text("""set -eu
work=/run/sinopia-camera
echo "$1" >> /run/actions
case $1 in
    camera-preflight) [ "$scenario" != namespace ] || exit 9 ;;
    prepare) mkdir "$work"; [ "$scenario" != prepare ] || exit 3 ;;
    camera-*)
        test "$SINOPIA_DIAG:$SINOPIA_KEEP:$SINOPIA_CAMERA_BATCH:$SINOPIA_CAMERA" = 1:1:1:rear
        mkdir -p "$work/$1/filtered"
        echo filtered > "$work/$1/filtered/stage.txt"
        if [ "$1" = camera-list ]; then echo hardware=LIMITED > "$work/$1/filtered/quality.txt"; fi
        if [ "$1" = camera-frame ]; then echo frame=1 > "$work/$1/filtered/result.txt"; fi
        echo private > "$work/$1/raw.log"
        echo private > /run/frame.i420
        if [ "$scenario:$1" = early:camera-list ]; then touch /run/result/consent; fi
        if [ "$scenario:$1" = copy:camera-list ]; then ln -s ../raw.log "$work/$1/filtered/output.txt"; fi
        if [ "$scenario:$1" = uniform:camera-frame ]; then
            echo 'frame rejected: zero luma variance, all planes zero=yes' > "$work/$1/filtered/client-frame.log"
            exit 42
        fi
        if [ "$scenario:$1" = failed:camera-frame ]; then
            echo 'trace window: before first SIGABRT' > "$work/$1/filtered/stream.txt"
            echo 'task 3 SIGABRT' > "$work/$1/filtered/abort.txt"
            echo 'open session exception=-8' > "$work/$1/filtered/client-frame.log"
            echo 'open session service=7' >> "$work/$1/filtered/client-frame.log"
            echo 'configure streams transport=-32' >> "$work/$1/filtered/client-frame.log"
            echo 'session close exception=-8' >> "$work/$1/filtered/client-frame.log"
            echo 'session close service=8' >> "$work/$1/filtered/client-frame.log"
            exit 7
        fi
        touch "$work/$1-ok" ;;
    stop) [ "$scenario" != stop ] || exit 6 ;;
    clean) [ "$scenario" != clean ] || exit 8 ;;
esac
""")
        digest = hashlib.sha256((camera / "android-camera-trial.sh").read_bytes()).hexdigest()
        (kit / "SHA256SUMS").write_text(f"{digest}  ./camera/android-camera-trial.sh\n")
        env = []
        if approval is not None:
            for k, v in (("CONSENT", "pipe"), ("SESSION", "1"), ("TEMPLATE", "still"), ("SIZE", "full")):
                env.extend(["--setenv", "SINOPIA_CAMERA_" + k, v])
        result = subprocess.run(
            [*self.sandbox, *env, "--ro-bind", kit, "/kit", "--bind", ram, "/run",
             "--dir", "/proc", "--ro-bind", ram / "clock", "/proc/uptime",
             "--setenv", "scenario", scenario, "--", "/bin/sh", "/kit/camera/android-camera-trial.sh",
             "rear", "/run/result"], text=True, input=approval, capture_output=True, timeout=5,
        )
        self.assertIn("END requirements=", result.stdout, result.stderr)
        end = result.stdout.splitlines()[-1]
        actions = (ram / "actions").read_text().splitlines()
        self.assertIn(f"rc={result.returncode}", end)
        if scenario != "namespace":
            self.assertEqual(actions[-2:], ["stop", "clean"])
            self.assertEqual((ram / "result/run.txt").read_text().splitlines()[-1], end)
            for path in (ram / "result").rglob("*"):
                if path.is_file() and not path.is_symlink():
                    self.assertNotIn("private", path.read_text())
        return result.returncode, end, actions, ram / "result"

    def test_service_owns_and_releases_volatile_jpegs(self):
        # Real temporary directory, command and reply files inside an isolated /run.
        code = r"""
import os, runpy, time
from types import SimpleNamespace
s = runpy.run_path("/camera/android-camera-service.py")
control = s["CONTROL"]
original = control["start_command"]
def synthetic(side, out, env, fmt):
    original(side, out, env, fmt)
    return ["python3", "-I", "-c", worker, str(out)]
worker = r'''
from pathlib import Path
import os, sys, time
os.umask(0o077)
out = Path(sys.argv[1])
root = Path(os.environ["SINOPIA_CAMERA_VOLATILE"])
assert os.environ["SINOPIA_CAMERA_FORMAT"] == "jpeg"
out.mkdir()
(out / "ready").touch()
assert input() == "approve"
(out / "session").write_text(f"{root} 8\n")
images = root / "output"
images.mkdir()
(images / "ready").touch()
for i in [1,2]:
    while not (root / f"commands/shot-{i:02}").exists():
        time.sleep(.01)
    (images / f"frame-{i:02}.jpg").write_bytes(b"\xff\xd8data\xff\xd9")
    (images / f"result-{i:02}").write_text(f"capture result: frame={i} exposure_ns=1 ISO=50 duration_ns=3 AE=2 AF=5 AWB=2 NR=1 edge=2 timestamp_ns={100*i}\n")
while not (root / "commands/stop").exists():
    time.sleep(.01)
(out / "run.txt").write_text("END stop=0 reports=0 clean=0 efs=0 rc=0\n")
'''
control["start_command"] = synthetic
os.umask(0o077)
trial = s["Trial"](SimpleNamespace(pw_uid=1000,pw_gid=1000), ["front:2",-10,"FAST","FAST","jpeg","270"])
for phase in ("ready", "active"):
    while trial.poll() != phase:
        assert trial.proc.poll() is None
        time.sleep(.01)
    if phase == "ready":
        trial.approve()
for _ in range(2):
    assert trial.capture(1) == b"\xff\xd8data\xff\xd9"
assert trial.finish() and not trial.root.exists()
"""
        result = subprocess.run([*self.sandbox, "--tmpfs", "/run", "--ro-bind", CAMERA, "/camera",
                                 "--", "/usr/bin/python3", "-I", "-c", code],
                                capture_output=True, text=True, timeout=8)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_measurement_collects_only_committed_frames_after_consent(self):
        code = r"""
from pathlib import Path
import os, runpy, time
s = runpy.run_path("/camera/android-camera-service.py")
control = s["CONTROL"]
original = control["start_command"]
def synthetic(side, out, env, fmt):
    original(side, out, env, fmt)
    assert side == "front" and fmt == "video" and env["SINOPIA_VIDEO_SECONDS"] == "1"
    assert "SINOPIA_CAMERA_CONSENT" not in env
    return ["python3", "-I", "-c", worker, str(out)]
worker = r'''
from pathlib import Path
import os, sys, time
out = Path(sys.argv[1])
root = Path(os.environ["SINOPIA_CAMERA_VOLATILE"])
out.mkdir()
(out / "sensor").write_text("270\n")
(out / "ready").touch()
(out / "consent").touch()
(out / "session").write_text(f"{root} 8\n")
images = root / "output"
images.mkdir()
(images / "ready").touch()
while not (root / "commands/shot-01").exists():
    time.sleep(.01)
with (root/"commands/video").open("wb") as stream:
    stream.write(b"1280 720 6 8 6 8 30\n")
    for i in range(1,4):
        t = time.monotonic_ns()
        stream.write(f"{i} {40000000*i} 555 100 {t} {t} 0 1 0\n".encode())
        stream.write(b"X"*1382400)
    stream.write(b"END 3 3 0\n")
while not (root / "commands/stop").exists():
    time.sleep(.01)
(out / "run.txt").write_text("END stop=0 reports=0 clean=0 efs=0 rc=0\n")
'''
control["start_command"] = synthetic
os.umask(0o077)
# Only UID 0 is mapped inside this synthetic namespace.
s["read_stream"].__globals__["CLIENT_UID"] = 0
os.environ["SINOPIA_CAMERA_ANGLE"] = "0"
s["PNG"]["privileges"].__globals__["privileges"] = lambda *_: {}
s["measure"](["/run/test", "1"])
report = Path("/run/test/video.txt").read_text()
assert "max_sensor_gap_ms=40.000" in report and "ISO=100" in report and "XXX" not in report
assert "rotation=270 mirror=1 output=720x1280" in report
assert report.count("mean=88.000 variance=0.000 stddev=0.000 clip_ppm=0") == 3
clips = list(Path("/run").glob("sinopia-video-*/*.i420"))
assert sorted(c.stem for c in clips) == ["end","middle","start"]
assert all(c.stat().st_mode & 0o777 == 0o600 and c.stat().st_size == 1382400 for c in clips)
assert not list(Path("/run").glob("sinopia-frame-*"))
"""
        result = subprocess.run([*self.sandbox, "--tmpfs", "/run", "--ro-bind", CAMERA, "/camera",
                                 "--proc", "/proc", "--ro-bind", "/etc/passwd", "/etc/passwd",
                                 "--", "/usr/bin/python3", "-I", "-c", code],
                                capture_output=True, text=True, timeout=8)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_application_approval_pipe_and_eof(self):
        for approval in ("approve\n", "yes\n", ""):
            rc, end, actions, out = self.trial("service", approval)
            self.assertFalse((out / "consent").exists())
            self.assertEqual("camera-frame" in actions, approval == "approve\n", end)
            self.assertEqual(rc == 0, approval == "approve\n", end)

    def test_one_frame_only_after_consent_and_only_filtered_results(self):
        rc, end, actions, out = self.trial("success")
        self.assertEqual(rc, 0, end)
        self.assertEqual(actions, ["camera-preflight", "prepare", "init", "binder", "camera-services",
                                   "camera-list", "camera-frame", "stop", "clean"])
        self.assertIn("consent=0 camera-frame=0", end)
        self.assertEqual((out / "frame/result.txt").read_text(), "frame=1\n")
        self.assertEqual((out / "list/quality.txt").read_text(), "hardware=LIMITED\n")
        self.assertEqual(out.stat().st_mode & 0o777, 0o700)
        for name in ("services", "list", "frame"):
            self.assertEqual((out / name / "stage.txt").read_text(), "filtered\n")

    def test_no_capture_without_valid_consent_and_prerequisites(self):
        for scenario, status in (("namespace", "requirements=9"), ("prepare", "prepare=3"),
                                 ("nodes", "frame-nodes=1"), ("early", "consent=2"),
                                 ("link", "consent=2"), ("timeout", "consent=124"),
                                 ("interrupt", "rc=143")):
            with self.subTest(scenario=scenario):
                rc, end, actions, _ = self.trial(scenario)
                self.assertNotEqual(rc, 0)
                self.assertIn(status, end)
                self.assertNotIn("camera-frame", actions)
                if scenario == "namespace":
                    self.assertEqual(actions, ["camera-preflight"])

    def test_uniform_is_distinct_and_still_cleans(self):
        rc, end, actions, out = self.trial("uniform")
        self.assertEqual(rc, 42)
        self.assertIn("camera-frame=42 stop=0 reports=0 clean=0 efs=0 rc=42", end)
        self.assertEqual(actions.count("clean"), 1)
        self.assertIn("frame rejected: zero luma variance", (out / "run.txt").read_text())

    def test_cleanup_after_capture_stop_or_report_error(self):
        for scenario, status in (("failed", "camera-frame=7"), ("stop", "stop=6"),
                                 ("copy", "reports=1"), ("clean", "clean=8")):
            with self.subTest(scenario=scenario):
                rc, end, actions, out = self.trial(scenario)
                if scenario == "failed":
                    self.assertEqual((out / "frame/stream.txt").read_text(), "trace window: before first SIGABRT\n")
                    self.assertEqual((out / "frame/abort.txt").read_text(), "task 3 SIGABRT\n")
                    self.assertIn("frame: configure streams transport=-32\nframe: session close exception=-8\n"
                                  "frame: session close service=8\n", (out / "run.txt").read_text())
                    self.assertIn("frame: open session exception=-8\nframe: open session service=7\n",
                                  (out / "run.txt").read_text())
                self.assertNotEqual(rc, 0)
                self.assertIn(status, end)
                self.assertEqual(actions.count("clean"), 1)

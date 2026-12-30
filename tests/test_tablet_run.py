"""Run the host CLI and tablet worker behind a fake SSH and systemd."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1] / "tools"


class TabletRunner(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.runtime = self.root / "run"
        self.runtime.mkdir()
        self.config = self.root / "config"
        self.config.mkdir()
        self.reports = self.root / "reports"
        self.tools = self.root / "tools"
        shutil.copytree(TOOLS, self.tools)
        self.runner = self.tools / "tablet-run.sh"
        self.runner.write_text(self.runner.read_text().replace("$HOME/scratch/work/s10fe-tablet", str(self.reports)))
        (self.config / "tablet-host").write_text("192.0.2.9\n")
        (self.config / "sonda_ed25519").touch()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.env = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}", TEST=str(self.root),
                        S10FE_TABLET_CONFIG=str(self.config), S10FE_SSH_KEY=str(self.config / "sonda_ed25519"))
        self.fake("ssh", r'''
#!/usr/bin/env python3
import os, shlex, sys
from pathlib import Path
root = Path(os.environ["TEST"])
assert sys.argv[-2] == "root@192.0.2.9"
command = shlex.split(sys.argv[-1])
if command[:6] == ["nsenter", "--target", "1", "--mount", "--", "bash"]:
    args = command[5:]
    # A real SSH client can read ahead even when the remote command uses no input.
    if args[4] == "get" and args[6].startswith("reports/"):
        sys.stdin.buffer.read()
    args[2] = args[2].replace("/run/", str(root / "run") + "/")
    for n in range(4, len(args)):
        if args[n].startswith("/run/"):
            args[n] = str(root / args[n].lstrip("/"))
    os.execvp("bash", args)
else:
    command = sys.argv[-1].replace("/usr/local/bin/desktop", str(root / "legacy"))
    os.execvp("sh", ["sh", "-c", command])
''')
        self.fake("blockdev", '''
#!/bin/sh
set -eu
[ "$2" = /dev/by-name/efs ]
case "$1" in --setro) touch "$TEST/ro" ;; --getro) test -f "$TEST/ro"; echo 1 ;; *) exit 1 ;; esac
''')
        self.fake("systemctl", '''
#!/bin/sh
set -eu
case "$*" in
    is-system-running) echo running ;;
    reboot|'reboot --reboot-argument=download') echo "$*" >> "$TEST/reboots" ;;
    *) exit 1 ;;
esac
''')
        self.fake("systemd-run", '''
#!/usr/bin/env python3
import subprocess, sys
args = sys.argv[1:]
assert "PrivateMounts=yes" in args
assert "--expand-environment=no" in args
assert "KillMode=control-group" in args
assert any(a.startswith("RuntimeMaxSec=") for a in args)
subprocess.Popen(args[args.index("--") + 1:], start_new_session=True,
                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
''')
        self.fake("journalctl", '''
#!/bin/sh
set -eu
case " $* " in *" --since "*) ;; *) exit 1 ;; esac
printf '%s\n' "$*" >> "$TEST/journal-requests"
printf 'kernel example 192.0.2.9, peer 2001:db8::1, frame 42\n'
''')

    def fake(self, name, text):
        f = self.bin / name
        f.write_text(text.lstrip())
        f.chmod(0o755)

    def invoke(self, *args):
        return subprocess.run([self.runner, *map(str, args)], capture_output=True, text=True,
                              env=self.env, stdin=subprocess.DEVNULL, timeout=20)

    def test_prepare_and_reboot_transports(self):
        result = self.invoke("prepare")
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "running; EFS read-only"))
        self.assertEqual(self.invoke("reboot").returncode, 0)
        self.assertEqual(self.invoke("download").returncode, 0)
        self.assertEqual((self.root / "reboots").read_text().splitlines(),
                         ["reboot", "reboot --reboot-argument=download"])

    def test_copy_verifies_manifest_and_refuses_existing_destination(self):
        delivery = self.root / "delivery"
        delivery.mkdir()
        payload = b"example package"
        (delivery / "program").write_bytes(payload)
        manifest = delivery / "SHA256SUMS"
        manifest.write_text(hashlib.sha256(payload).hexdigest() + "  program\n")
        result = self.invoke("copy", delivery, "test-kit")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.runtime / "test-kit/program").read_bytes(), payload)
        self.assertNotEqual(self.invoke("copy", delivery, "test-kit").returncode, 0)
        manifest.write_text("0" * 64 + "  program\n")
        self.assertNotEqual(self.invoke("copy", delivery, "corrupt-kit").returncode, 0)
        self.assertFalse((self.runtime / "corrupt-kit").exists())
        film = self.root / "Some real film.mp4"
        film.write_bytes(b"synthetic film data")
        transfer = self.invoke("copy", film, "my-film.mp4")
        self.assertEqual(transfer.returncode, 0, transfer.stderr)
        self.assertEqual((self.runtime / "my-film.mp4").read_bytes(), film.read_bytes())

    def test_generic_job_preserves_args_and_collects_only_filtered_reports(self):
        trial = self.runtime / "trial"
        trial.write_text('''#!/bin/sh
set -eu
printf '%s\n' "$@"
printf '%s %s\n' 'serial number:' 'sensitive' > "$TABLET_REPORT_DIR/player.log"
printf '%s\n' 'frames=42' 'counter 123456789012' >> "$TABLET_REPORT_DIR/player.log"
printf '{"serial":"%s","counter":123456789012,"frames":42}\n' sensitive > "$TABLET_REPORT_DIR/layout.jsonl"
ln -s /etc/passwd "$TABLET_REPORT_DIR/link.txt"
echo 'serial:' other > "$TABLET_REPORT_DIR/serial-123456789012.txt"
echo 'link-local fe80::42' >&2
exit 7
''')
        trial.chmod(0o755)
        result = self.invoke("run", 5, "/run/trial", "one two", "semi; dollar$ quoted'", "192.0.2.9")
        self.assertEqual(result.returncode, 7, result.stderr)
        folder, = self.reports.iterdir()
        self.assertEqual((folder / "status").read_text().strip(), "7")
        self.assertEqual((folder / "stdout.txt").read_text().splitlines(),
                         ["one two", "semi; dollar$ quoted'", "<hidden>"])
        self.assertEqual((folder / "stderr.txt").read_text().strip(), "link-local <hidden>")
        self.assertEqual((folder / "kernel.txt").read_text().strip(), "kernel example <hidden>, peer <hidden>, frame 42")
        self.assertEqual({p.name for p in (folder / "reports").iterdir()}, {"player.log", "layout.jsonl"})
        self.assertEqual(json.loads((folder / "reports/layout.jsonl").read_text()),
                         {"serial": "<hidden>", "counter": "<hidden>", "frames": 42})
        self.assertEqual((folder / "reports/player.log").read_text().splitlines(), ["<hidden>", "frames=42", "counter <hidden>"])
        job = result.stdout.splitlines()[0].split()[-1]
        self.assertEqual(self.invoke("collect", job).returncode, 7)
        self.assertEqual(len(list(self.reports.iterdir())), 2)
        self.assertIn("--since ", (self.root / "journal-requests").read_text())
        kernel = self.invoke("kernel", "2026-12-30 12:00:00")
        self.assertIn("frame 42", kernel.stdout)
        self.assertNotIn("192.0.2.9", kernel.stdout)

    def test_recover_frame_study_reports_after_completion(self):
        job = self.runtime / "sinopia-job.Test0123"
        reports = job / "reports"
        reports.mkdir(parents=True)
        (job / "result").write_text("0\n")
        (job / "since").write_text("2026-12-30 12:00:00\n")
        (job / "stderr").write_text("Logs: /run/" + job.name + "/reports\n")
        steps = ["firefox-control", "firefox-film-control", "ungoogled-control",
                 "ungoogled-film-control", "firefox-light", "firefox-film-light",
                 "firefox-detail", "firefox-film-detail", "firefox-queue", "firefox-copy",
                 "firefox-direct"]
        (job / "stdout").write_text("".join(
            f"{step} PASS kernel=clean browser film 120 2 550 RDD@video5 n=60 reports=59.0s\n"
            for step in steps))
        (reports / "firefox-direct.kernel-errors.log").touch()
        expected = set()
        for step in steps:
            trace = reports / (step + ".trace")
            trace.mkdir()
            for metric in ("cpu", "timeline", "events"):
                path = trace / (metric + ".log")
                path.write_text(f"{step} {metric} frames=42 peer 192.0.2.9\n")
                name = f"{step}.{metric}.log"
                (reports / name).hardlink_to(path)
                expected.add(name)
        result = self.invoke("collect", job.name)
        self.assertEqual(result.returncode, 0, result.stderr)
        first, = self.reports.iterdir()
        saved = first / "reports"
        self.assertEqual({p.name for p in saved.iterdir()}, expected | {"firefox-direct.kernel-errors.log"})
        for name in expected:
            self.assertIn("frames=42 peer <hidden>", (saved / name).read_text())
        self.assertIn("Frame reports collected 33, missing or empty 0", result.stdout)

    def test_missing_frame_study_data_fails_collection(self):
        trial = self.runtime / "trial"
        trial.write_text("#!/bin/sh\necho 'firefox-control PASS kernel=clean browser film 42 0 1 no n=60 reports=59.0s'\n"
                         'touch "$TABLET_REPORT_DIR/firefox-control.timeline.log"\n')
        trial.chmod(0o755)
        result = self.invoke("run", 5, "/run/trial")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("Exit status: 2", result.stdout)
        self.assertIn("firefox-control.cpu.log", result.stderr)
        self.assertIn("firefox-control.timeline.log", result.stderr)
        self.assertIn("firefox-control.events.log", result.stderr)

    def test_show_forwards_arbitrary_film_name_and_default_duration(self):
        delivery = self.runtime / "delivery_R11"
        delivery.mkdir()
        script = delivery / "video-case.sh"
        script.write_text("#!/bin/sh\nprintf '%s\\n' \"$@\"\n")
        script.chmod(0o755)
        personal_dir = "/home" + "/test/"
        result = self.invoke("show", "firefox", personal_dir + "An arbitrary film.mp4")
        self.assertEqual(result.returncode, 0, result.stderr)
        report, = self.reports.iterdir()
        stdout = (report / "stdout.txt").read_text().splitlines()
        self.assertEqual(stdout[:2], ["show", "firefox"])
        self.assertEqual(stdout[-1], "60")
        self.assertNotIn(personal_dir, (report / "stdout.txt").read_text())

    def test_study_selects_new_kit_and_forwards_one_optional_file(self):
        delivery = self.runtime / "delivery_R13"
        delivery.mkdir()
        shutil.copy(TOOLS.parent / "video/video-case.sh", delivery)
        suite = delivery / "browser-video-trials"
        suite.write_text("#!/bin/sh\nprintf '%s\\n' \"$@\"\n")
        suite.chmod(0o755)
        result = self.invoke("video", "frame-study")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--frame-study\n", result.stdout)
        result = self.invoke("video", "frame-study", "/run/delivery_R13", "/tmp/a film.mp4")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--frame-study\n/tmp/a film.mp4\n", result.stdout)
        self.assertEqual(self.invoke("video", "frame-study", "/run/kit", "relative").returncode, 2)

    def test_filtered_journal_policy_persists_on_collect(self):
        trial = self.runtime / "privacy-trial"
        trial.write_text('#!/bin/sh\ntest "$TABLET_JOURNAL_POLICY" = trial\n')
        trial.chmod(0o755)
        result = self.invoke("run", "--filtered-journal", 4, "/run/privacy-trial")
        self.assertEqual(result.returncode, 0, result.stderr)
        job = result.stdout.splitlines()[0].split()[-1]
        self.assertEqual(self.invoke("collect", job).returncode, 0)
        self.assertFalse((self.root / "journal-requests").exists())
        for report in self.reports.iterdir():
            self.assertIn("trial-specific", (report / "kernel.txt").read_text())

    def test_timeout_returns_the_worker_status(self):
        trial = self.runtime / "slow"
        trial.write_text("#!/bin/sh\nsleep 8\n")
        trial.chmod(0o755)
        result = self.invoke("run", 1, "/run/slow")
        self.assertEqual(result.returncode, 124, result.stderr)
        self.assertIn("Exit status: 124", result.stdout)

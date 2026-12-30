"""C2 stage policy and image handling using only synthetic inputs."""

import os
from pathlib import Path
import runpy
import shutil
import stat
import platform
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
CAMERA = ROOT / "camera"
REPORT = runpy.run_path(str(CAMERA / "android-camera-report.py"))


class FrameNodesTest(unittest.TestCase):
    def nodes(self, *args):
        return subprocess.run(
            ["sh", "-ec", 'repo=$1; . "$repo/camera/android-camera-host.sh"; shift; camera_nodes "$@"',
             "sh", ROOT, "camera-frame", *args], capture_output=True, text=True, timeout=5,
        )

    def test_private_frame_boot_argument_requires_matching_vendor(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            frame = work / "camera-frame"
            frame.mkdir()
            base = "androidboot.init_rc=/trial/init.rc\n"
            (work / "cmdline").write_text(base)
            for model in ("", "s5e8855.extra", "s5e8855"):
                with self.subTest(model=model):
                    (work / "build.prop").write_text(f"ro.soc.model={model}\n")
                    result = subprocess.run(
                        ["sh", "-ec", 'repo=$1; . "$repo/camera/android-camera-host.sh"; '
                         'fail() { exit 1; }; mode=camera-frame; work=$2; vendor=$2; camera_frame_cmdline',
                         "sh", ROOT, work], capture_output=True, text=True, timeout=5)
                    self.assertEqual((work / "cmdline").read_text(), base)
                    if model != "s5e8855":
                        self.assertEqual(result.returncode, 1)
                        self.assertFalse((frame / "cmdline").exists())
                    else:
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual((frame / "cmdline").read_text(),
                                         base.rstrip() + " androidboot.hardware=s5e8855\n")

    def test_only_frame_shares_private_hwbinder_with_allocator(self):
        # Record the private binderfs setup without changing any device.
        script = """
            repo=$1
            . "$repo/camera/android-camera-host.sh"
            mode=$2 SINOPIA_CAMERA_FORMAT=$4
            chown() { echo "owner $*"; }
            chmod() { echo "mode $*"; }
            prepare_camera_binder "$3"
        """
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "hwbinder").symlink_to("/dev/null")
            for mode, fmt, group in (("camera-services", "jpeg", 1047), ("camera-list", "jpeg", 1047),
                                     ("camera-frame", "yuv", 1000), ("camera-frame", "jpeg", 2901)):
                with self.subTest(stage=mode):
                    output = subprocess.check_output(["sh", "-eu", "-c", script, "sh", ROOT, mode, root, fmt],
                                                     text=True, timeout=5)
                    self.assertEqual(output.splitlines(), [
                        f"mode 0666 {root}/binder", f"owner 0:{group} {root}/hwbinder",
                        f"mode 0660 {root}/hwbinder"])

    def test_full_size_uses_the_same_nodes_for_each_side(self):
        normal = self.nodes("", "rear:0")
        with patch.dict(os.environ, SINOPIA_CAMERA_SIZE="full"):
            self.assertEqual(self.nodes("", "rear:0").stdout, normal.stdout)
            self.assertEqual(self.nodes("", "rear").returncode, 0)
            self.assertEqual(self.nodes("", "front:1").returncode, 0)
            self.assertEqual(self.nodes("", "front:3").returncode, 2)
        for size in ("preview:any", "max", "4128x3096"):
            with patch.dict(os.environ, SINOPIA_CAMERA_SIZE=size):
                self.assertEqual(self.nodes("", "rear").returncode, 2)

    def test_explicit_jpeg_on_public_full_still_cameras(self):
        normal = self.nodes("", "rear")
        with patch.dict(os.environ, SINOPIA_CAMERA_TEMPLATE="still"):
            self.assertEqual(self.nodes("", "rear").stdout, normal.stdout)
            self.assertEqual(self.nodes("", "front:2").returncode, 0)
            with patch.dict(os.environ, SINOPIA_CAMERA_FORMAT="jpeg"):
                self.assertEqual(self.nodes("", "rear").returncode, 2)
                with patch.dict(os.environ, SINOPIA_CAMERA_SIZE="full"):
                    self.assertCountEqual(self.nodes("", "rear").stdout.splitlines(),
                                     ["video12 1047 exynos-jpeg.0", *normal.stdout.splitlines()])
                    for facing in ("front", "front:1", "front:2"):
                        self.assertIn("video12 1047 exynos-jpeg.0", self.nodes("", facing).stdout)
                    self.assertEqual(self.nodes("", "front:3").returncode, 2)
                    for angle in ("0", "90", "180", "270", "-90", "91", ""):
                        with patch.dict(os.environ, SINOPIA_CAMERA_ANGLE=angle):
                            self.assertEqual(self.nodes("", "rear").returncode, 0 if angle in
                                             ("0", "90", "180", "270") else 2)
                    with patch.dict(os.environ, SINOPIA_CAMERA_BURST="2"):
                        self.assertEqual(self.nodes("", "rear").returncode, 2)
        for settings in (dict(SINOPIA_CAMERA_TEMPLATE="x"), dict(SINOPIA_CAMERA_FORMAT="jpg"),
                         dict(SINOPIA_CAMERA_FORMAT="jpeg", SINOPIA_CAMERA_SIZE="full")):
            with patch.dict(os.environ, **settings):
                self.assertEqual(self.nodes("", "rear").returncode, 2)

    def test_bounded_bursts_on_public_cameras_only(self):
        for count in ("1", "2", "4", "8", "0", "16", "03", "3", "", "2/"):
            with patch.dict(os.environ, SINOPIA_CAMERA_BURST=count,
                            SINOPIA_CAMERA_SIZE="full", SINOPIA_CAMERA_TEMPLATE="still"):
                for side in ("front", "front:1", "front:2", "front:3", "rear", "rear:0"):
                    allowed = count in ("1", "2", "4", "8") and side != "front:3"
                    self.assertEqual(self.nodes("", side).returncode, 0 if allowed else 2)

    def test_provider_preloads_and_selection_only_for_capture(self):
        script = r"""
            repo=$1
            . "$repo/camera/android-camera-host.sh"
            repo=$2 work=$2 mode=$3 SINOPIA_CAMERA=$4 system=/system
            SINOPIA_DIAG=0 SINOPIA_TRACE=0
            if [ "$4" = rear:0 ]; then SINOPIA_CAMERA_SIZE=full SINOPIA_CAMERA_TEMPLATE=still SINOPIA_CAMERA_FORMAT=jpeg; fi
            if [ "$4" = front:2 ]; then SINOPIA_CAMERA_STREAM=1 SINOPIA_CAMERA_SESSION=1 SINOPIA_CAMERA_SESSION_OUT=$work video_seconds=5; fi
            install() { :; }
            make_camera_nodes() { :; }
            camera_frame_cmdline() { :; }
            mktemp() { echo "$work"; }
            camera_init_check() { printf '%s\n' "$@"; exit 0; }
            run_camera_guest
        """
        for mode, camera in (("camera-services", "rear"), ("camera-list", "rear"),
                             ("camera-frame", "rear"), ("camera-frame", "rear:0"), ("camera-frame", "front"),
                             ("camera-frame", "front:2"), ("camera-frame", "front:3")):
            with self.subTest(stage=mode, camera=camera), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / mode).mkdir()
                (root / "camera").mkdir()
                if mode == "camera-frame":
                    for tool in ("android-camera-report.py", "android-camera-png.py"):
                        (root/"camera"/tool).symlink_to(ROOT/"camera"/tool)
                    clients = root/"camera-list"/"clients"
                    clients.mkdir(parents=True)
                    (clients/"cameras").write_text("cameras: 2\nrear: 4x4 id=0 orientation=90 logical=no\n"
                                                   "front: 4x4 id=2 orientation=270 logical=no\n")
                for binary in ("android-camera-exec", "android-camera-list"):
                    (root / "camera" / binary).touch(mode=0o700)
                mounts = subprocess.check_output(
                    ["sh", "-eu", "-c", script, "sh", ROOT, root, mode, camera], text=True, timeout=5).splitlines()
                for lib in ("hyper", "gyro"):
                    name = f"android-camera-{lib}.so"
                    path = "/trial/" + name
                    if mode == "camera-frame":
                        idx = mounts.index(path)
                        self.assertEqual(mounts[idx - 2:idx], ["--ro-bind", str(root / "camera" / name)])
                    else:
                        self.assertNotIn(path, mounts)
                if mode == "camera-frame":
                    expected = {"rear:0": "11/jpeg/still/full/rear:0", "front": "10/front:1",
                                "front:2": "13/live/video/5/auto/front:2"}.get(camera, "10/" + camera)
                    self.assertEqual((root / mode / "selection").read_text(), expected)

    def test_explicit_controls(self):
        for value, expected in (({}, ""), ({"NR":"HIGH_QUALITY","EDGE":"FAST","EV":"-6"}, ",21-6"),
                                ({"NR":"OFF","EV":"0"}, ",0x0"), ({"EV":"1.0"}, None),
                                ({"EDGE":"FAST/other"}, None), ({"EV":"-"}, None), ({"EV":"00"}, None)):
            cmd = ["sh", "-eu", "-c", 'repo=$1; . "$repo/camera/android-camera-host.sh"; camera_controls',
                   "sh", ROOT]
            run = subprocess.run(cmd, text=True, timeout=5, capture_output=True,
                                 env={"SINOPIA_CAMERA_"+k: v for k,v in value.items()})
            self.assertEqual(run.returncode, 2 if expected is None else 0)
            self.assertEqual(run.stdout, expected or "")

    def test_only_one_sensor_leader_and_checked_pipeline(self):
        for args, selected in (([], 0), (["", "rear:0"], 0), (["", "front"], 1), (["", "front:1"], 1),
                               (["", "front:2"], 1)):
            with self.subTest(args=args):
                result = self.nodes(*args)
                self.assertEqual(result.returncode, 0)
                rows = result.stdout.splitlines()
                self.assertEqual(len(set(rows)), len(rows))
                self.assertIn(f"video{101 + selected} 1047 exynos-is-ss{selected}", rows)
                expected = {f"video{i}" for i in (100, 101 + selected, 110, 111, 112, 120,
                                                   130, 140, 150, 156, 160, 170, 240, 241, 242)}
                if selected:
                    expected.add("video155")
                    self.assertIn("video155 1047 pablo-gdc:m2m", rows)
                self.assertIn("video156 1047 pablo-gdc:m2m", rows)
                self.assertEqual({row.split()[0] for row in rows if row.startswith("video")}, expected)
                self.assertFalse(any("secure" in row or "media" in row for row in rows))

    def test_reject_device_overrides_and_free_form_ids(self):
        for args in (["video101"], ["", "camera"], ["", "rear:"], ["", "front:0/1"],
                     ["", "rear:123456"], ["", "rear:0\n"], ["", "front:*"], ["", ""]):
            with self.subTest(args=args):
                self.assertEqual(self.nodes(*args).returncode, 2)


class FrameReportTest(unittest.TestCase):
    def test_result_allowlist_and_sensor_intervals(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp) / "camera-frame"
            clients = stage / "clients"
            clients.mkdir(parents=True)
            out = Path(tmp) / "result"
            out.mkdir()
            line = ("capture result: frame=6 exposure_ns=5000000 ISO=320 duration_ns=40000000 "
                    "AE=2 AF=4 AWB=2 NR=2 edge=2 timestamp_ns=5500000000")
            next_frame = line.replace("frame=6", "frame=7").replace("5500", "5550").replace("AF=4", "AF=-1")
            (clients / "frame.log").write_text("\n".join([
                "timestamp_ns=98765", line + " note=hidden", line.replace("ISO=320", "ISO=12345678"),
                line.replace("NR=2", "NR=56"), line, line, next_frame]))
            (clients / "provider.log").write_text(line.replace("frame=6", "frame=8"))
            REPORT["diagnostics"](stage, out, [], 0)
            self.assertEqual((out / "result.txt").read_text().splitlines(),
                             [line[16:], next_frame[16:] + " delta_ns=50000000 fps=20.000"])
            self.assertNotIn("timestamp_ns", (out / "client-frame.log").read_text())

    def test_burst_summary_requires_the_whole_private_set(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stage = root / "camera-frame"
            clients = stage / "clients"
            clients.mkdir(parents=True)
            (stage / "selection").write_text("40/still/full/front:2")
            (stage / "output").write_text("camera workers stopped: yes\n")
            frame_dir = root / "data"
            frame_dir.mkdir(mode=0o700)
            log = clients / "frame.log"
            lines = [f"I420 2x2 stride=2 bytes=6 mean={n}.000 variance=0.250" for n in range(4)]
            results = [f"capture result: frame={n} exposure_ns=5000000 ISO=320 duration_ns=40000000 "
                       f"AE=2 AF=4 AWB=2 NR=2 edge=2 timestamp_ns={50000000*n}" for n in range(1, 5)]
            log.write_text("\n".join(results + lines))
            for n in range(1, 5):
                self.assertIsNone(REPORT["frame_metrics"](log, frame_dir))
                frame = frame_dir / f"frame-{n:02}.i420"
                frame.write_bytes(bytes(range(6)))
                frame.chmod(0o600)
            out = root / "result"
            out.mkdir()
            REPORT["diagnostics"](stage, out, [], 0, frame_dir)
            self.assertEqual((out / "client-frame.log").read_text().splitlines(), lines)
            frame.chmod(0o644)
            self.assertIsNone(REPORT["frame_metrics"](log, frame_dir))

    def test_missing_secondary_jpeg_path_does_not_hide_primary_compressor(self):
        text = ("[trial phase metering]\nexynos-libhwjpeg CHWJpegV4L2Compressor Created: secret, FD 333\n"
                "exynos-libhwjpeg failed to open /dev/video50 [No such file or directory]\n"
                "HwJpegEncoder [create:147] HWJpegEncoder node open fail: /dev/video13\n")
        events = list(REPORT["provider_window"](text))
        self.assertIn("during metering: JPEG compressor opened", events)
        self.assertIn("during metering: secondary JPEG encoder absent", events)
        self.assertIn("during metering: JPEG thumbnail scaler absent", events)
        self.assertNotRegex(str(events), "secret|333|primary JPEG encoder unavailable")

    def test_ev_and_hdr_profiles_are_public_and_per_camera(self):
        rows = list(REPORT["quality_report"](
            "quality camera 0 rear\nquality EV_steps -12 12\nquality EV_step 1 6\n"
            "quality tonemap 1 2\nquality dynamic_range 2\nquality dynamic_range 4\n"
            "quality dynamic_range 17\nquality scene 18\nquality camera 1 front\n"
            "quality EV_step 1 0\nquality EV_steps -2147483649 0\n"))
        for expected in ("EV_steps=-12..12", "EV_step=1/6", "tonemap=FAST HIGH_QUALITY",
                         "scene=HDR", "dynamic_range=HLG10 HDR10", "dynamic_range=unavailable",
                         "EV_steps=unavailable", "EV_step=unavailable"):
            self.assertIn(expected, rows)
        row = ("frame=6 exposure_ns=5000000 ISO=320 duration_ns=40000000 "
               "AE=2 AF=5 AWB=2 NR=2 edge=2 timestamp_ns=5500000000 EV_steps=-1 meter_AE=2 meter_AF=5")
        self.assertEqual(list(REPORT["capture_results"]("capture result: " + row)), [row])
        self.assertFalse(list(REPORT["capture_results"]("capture result: " + row + " hidden")))

    def test_quality_schema_separates_profiles_and_excludes_vendor_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp) / "camera-list"
            (stage / "clients").mkdir(parents=True)
            out = Path(tmp) / "result"
            out.mkdir()
            (stage / "clients/list.log").write_text(
                "quality camera 0 rear\nquality hardware 0\nquality capabilities 0 1 3 6 7\n"
                "quality noise 0 1 2\nquality ISO 32 2000\nquality exposure_ns 41570 100000000\n"
                "quality output default 32 4128 3096\nquality output maximum 37 4128 3096\n"
                "quality output default 33 4128 3096\nquality output default 33 640 480\n"
                "quality color1 yes\nquality black_level yes\nquality vendor_static 52\n"
                "quality camera 1 front\nquality AF 0\nquality scene secret\nquality capabilities 13\n"
                "quality camera secret rear\nquality output default 35 123 123\n"
                "quality section samsung.android.sensor\nquality section samsung.android.secret\n"
                "quality tag secret\nquality serial 12345678\nquality vendor_total 326\n")
            REPORT["diagnostics"](stage, out, [], 0)
            report = (out / "quality.txt").read_text()
            rear, front = report.split("camera id=1 front")
            for item in ("hardware=LIMITED", "MANUAL_SENSOR RAW BURST_CAPTURE YUV_REPROCESSING",
                         "noise=OFF FAST HIGH_QUALITY", "ISO=32..2000", "exposure_ns=41570..100000000",
                         "color1=yes", "black_level=yes", "vendor_static=52", "RAW_SENSOR 4128x3096",
                         "maximum 37 RAW10 4128x3096", "BLOB/JPEG 4128x3096 640x480"):
                self.assertIn(item, rear)
            for item in ("AF=OFF", "capabilities=SECURE_IMAGE_DATA", "ISO=unavailable",
                         "section samsung.android.sensor", "provider vendor_total=326"):
                self.assertIn(item, front)
            self.assertNotRegex(report, "secret|serial|12345678|123x123")

    def test_gdc_and_metering_filters(self):
        provider = ("[trial phase metering]\nlibgdc155 [Open:145] video fd(536) is opened.\n"
                    "Starting Thread [GdcProcessor]\nHwJpegEncoder [create:147] node open fail: /dev/video12\n")
        labels = list(REPORT["provider_window"](provider))
        for category in ("GDC0 opened", "GDC processor started", "primary JPEG encoder unavailable"):
            self.assertIn("during metering: " + category, labels)
        keep = ["request template: STILL_CAPTURE", "request noise reduction=2", "request edge=2",
                "result queue: ready", "metering frame=12 AE=2 AF=4", "metering: converged",
                "frame rejected: zero luma variance, all planes zero=no"]
        logs = "\n".join(keep + ["request intent=999", "metering frame=2 AE=2 AF=4 extra"])
        self.assertEqual(list(REPORT["client_hints"]("frame", logs)), keep)

    def test_local_camera_ids_and_sensor_angles_only(self):
        rows = ["cameras: 2", "rear: 1280x720 id=0 orientation=90 logical=no",
                "front: 640x480 id=11 orientation=270 logical=yes"]
        self.assertEqual(REPORT["camera_output"]("\n".join(rows)), rows)
        for value in ("id=private orientation=90", "id=0 orientation=1800", "id=123456 orientation=0"):
            self.assertFalse(REPORT["camera_output"]("cameras: 1\nfront: 10x20 " + value + " logical=no"))

    def test_selected_camera_angle_only_from_frame_client(self):
        good = ["selected camera: front id=1 orientation=270", "selected camera: rear id=0 orientation=90"]
        raw = "\n".join([*good, good[0] + " private", good[0].replace("270", "45"),
                         good[1].replace("id=0", "id=123456")])
        self.assertEqual(list(REPORT["client_hints"]("frame", raw)), good)
        self.assertEqual(list(REPORT["client_hints"]("provider", raw)), [])

    def test_sensor_completion_order_and_export_boundary(self):
        records = [
            b"6,1,7,-;[G:SS0][F1][ERR] NDONE(1, E3)",
            b"6,2,11,-;hidden [G:SS0][F7][ERR] NDONE(1, E3) hidden",
            b"6,3,12,-;[G:SS0][F7][ERR] NDONE(1, E3)",
            b"6,4,15,-;[G:SS0][F8][ERR] CANCEL(i2)(R1, P2, C0)",
            b"6,5,16,-;[G:SS0][F8][ERR] NDONE(2, EF)",
            b"6,6,17,-;[G:hidden][F9][ERR] NDONE(2, E3)",
        ]
        client = "phase clock waiting 10\nphase clock shutdown 14\nphase clock hidden 15\n"
        labels = REPORT["driver_categories"](records, 8, client)
        self.assertIn("driver count: NDONE=3", labels)
        self.assertIn("driver count: CANCEL=1", labels)
        self.assertEqual(labels[-6:], [
            "client phase: waiting", "driver event: [G:SS0][F7][ERR] NDONE(1, E3)",
            "driver event: [G:SS0][F7][ERR] NDONE(1, E3)", "client phase: shutdown",
            "driver event: [G:SS0][F8][ERR] CANCEL(i2)(R1, P2, C0)",
            "driver event: [G:SS0][F8][ERR] NDONE(2, EF)"])
        self.assertNotIn("hidden", " ".join(labels))
        for line in labels:
            self.assertTrue(REPORT["driver_label"](line), line)
            self.assertFalse(REPORT["driver_label"](line + " hidden"), line)
        for line in ("driver count: NDONE=9999999", "driver event: [G:SS0][F123456][ERR] NDONE(0, E19)",
                     "driver count: hidden=1", "driver event: [G:hidden][F2][ERR] NDONE(1, E3)"):
            self.assertFalse(REPORT["driver_label"](line))

    def test_csi_channels_and_firmware_shutdown(self):
        rows = [b"[WRN]csi_hw_s_config_dma:373:[VC2] invalid data format (00)",
                b"[WRN]csi_hw_s_config_dma:[VC0] invalid data format (2B)",
                b"[LINK][VC0][F9] Occurred the CSIS_ERR_CRC(ID 5)",
                b"[WDMA1][VC1][F9] Occurred the CSIS_ERR_DMA_FRAME_DROP_VC(ID 2)",
                b"is_vidioc_dqbuf: failure in dqbuf video op: -22",
                b"pablo_video_dqbuf: queue(0xdeadbeef) is not streaming",
                b"pablo_crta_bufmgr_close: crta_bufmgr_LAF is not open",
                b"[HW:PDP0][WRN] iq_set is NOT configured",
                b"is_hw_pdp_close: flush remaining notifiers", b"[ICPU] Firmware ready",
                b"[ICPU-HW] __wait_wfi_state_timeout: wait ICPU_CPU_WFI_STATUS for 10 ms"]
        records = [b"6,1,1,-;" + row for row in rows]
        labels = REPORT["driver_categories"](records, 1)
        self.assertTrue(all(map(REPORT["driver_label"], labels)))
        self.assertNotRegex(" ".join(labels), "deadbeef|timeout|CRTA open failure")
        for key in ("CSI invalid VC0", "CSI invalid auxiliary", "CSI link error", "CSI DMA error",
                    "DQBUF failure", "queue stopped", "CRTA LAF inactive at close", "PDP default IQ",
                    "PDP notifier cleanup", "ICPU ready", "ICPU WFI reached"):
            self.assertIn("driver count: " + key + "=1", labels)
        self.assertNotIn("driver: warning or failure", REPORT["driver_categories"](records[-1:], 1))
        failure = REPORT["driver_categories"]([b"6,2,2,-;wait ICPU_CPU_WFI_STATUS timeout!!"], 1)
        self.assertIn("driver count: ICPU WFI timeout=1", failure)
        self.assertIn("driver warning: timeout", failure)

    def test_stage_cycles_and_private_markers(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp) / "camera-frame"
            clients = stage / "clients"
            clients.mkdir(parents=True)
            out = Path(tmp) / "filtered"
            out.mkdir()
            (stage / "driver").write_text("driver count: NDONE=2\ndriver count: CANCEL=1 hidden\n")
            (clients / "frame.log").write_text("phase clock submitting 918273\nbuffer route: direct\n"
                                              "callback: HAL request error\ncallback: output accepted hidden\n")
            (clients / "provider.log").write_text(
                "[trial phase waiting]\nfailed to dequeueImage hidden V4L2_BUF_FLAG_ERROR error(3)\n"
                "isSkipPreview(1) hidden\nrunFastAeStable hidden\n")
            on = "1 ioctl(1, 0x40045612, 0) = 0\n"
            off = "1 ioctl(1, 0x40045613, 0) = 0\n"
            error = "2 ioctl(1, 0xc0585611, 0) = -1 EINVAL\n"
            (stage / "strace").write_text(on * 2 + off + error * 4 + off + on + error + off + error * 2)
            REPORT["diagnostics"](stage, out, [], 1)
            summary = (out / "stream.txt").read_text()
            self.assertRegex(summary, "cycle 1 OK: STREAMON=2 .*first STREAMOFF=0/4")
            self.assertRegex(summary, "cycle 2 OK: STREAMON=1 .*first STREAMOFF=1/2")
            self.assertIn("stage driver: NDONE: seen", summary)
            self.assertIn("stage driver: CANCEL: not observed", summary)
            self.assertIn("stage log: V4L2 buffer flagged error: seen", summary)
            self.assertIn("stage log: preview marked for skip: seen", summary)
            self.assertIn("stage log: fast AE mentioned: seen", summary)
            self.assertEqual((out / "client-frame.log").read_text().splitlines(),
                             ["client phase: submitting", "buffer route: direct", "callback: HAL request error"])
            for file in out.iterdir():
                self.assertNotRegex(file.read_text(), "hidden|918273")

    def test_driver_window_and_fixed_categories(self):
        events = [b"3,1,1,-;is_sensor_close earlier", b"6,2,2,-;unrelated system message",
                  b"6,3,3,-;fimc-is is_sensor_open hidden", b"3,4,4,-;Pablo CSIS DMA timeout hidden"]
        self.assertEqual(set(REPORT["driver_categories"](events, 2)),
                         {"driver: sensor open", "driver: warning or failure", "driver: buffer",
                          "driver warning: kernel severity", "driver warning: message match",
                          "driver warning: timeout", "driver warning: buffer"})
        self.assertEqual(REPORT["driver_categories"](events, 5), ["driver: no matching event"])

    def test_driver_warning_is_classified_on_the_same_record(self):
        events = [b"6,1,1,-;is_sensor_open default DMA hidden",
                  b"6,2,2,-;[IS] failed to read cal data hidden",
                  b"4,3,3,-;is_module module(2) is not found hidden",
                  b"6,4,4,-;is_sensor_close sudden group close hidden",
                  b"3,5,5,-;is_resource hidden"]
        labels = REPORT["driver_categories"](events, 1)
        self.assertNotIn("driver: warning or failure", REPORT["driver_categories"](events[:1], 1))
        self.assertEqual({line for line in labels if line.startswith("driver warning: ")},
                         {"driver warning: module missing", "driver warning: calibration read",
                          "driver warning: stream stop", "driver warning: unclassified",
                          "driver warning: kernel severity", "driver warning: message match"})
        self.assertNotIn("hidden", " ".join(labels))

    def test_early_sensor_abort_and_callback_are_independent(self):
        text = ("[trial phase configuring]\nSensorListener ASensorManager is NULL\n"
                "SEN_IF failed to get instance from ASensorManager hidden\n"
                "[trial phase waiting]\nDEBUG Abort message: 'assertion [CreateGyro] "
                "g_gyroLibHandle->Enable() failed hidden'\n"
                "DEBUG libIRTA.so (CreateGyro+1092) hidden\n"
                "DEBUG SensorStreamController::runFastAeStable(hidden)\n"
                "DEBUG VendorCameraScenario::runEarlySensorStartUp()\n")
        labels = list(REPORT["provider_window"](text))
        self.assertIn("during configuring: IRTA sensor manager unavailable", labels)
        self.assertIn("during waiting: abort class: IRTA gyro enable failed", labels)
        for name in ("early sensor start", "IRTA gyro", "fast AE"):
            self.assertIn("during waiting: " + name + " in backtrace", labels)
        self.assertNotIn("hidden", " ".join(labels))
        self.assertIsNone(REPORT["abort_class"]("SEN_IF [CreateGyro] g_gyroLibHandle->Enable() failed"))
        for raw, hint in (("result timeout", "capture result timed out"),
                          ("callback error", "client detected callback failure")):
            self.assertEqual(list(REPORT["client_hints"]("frame", "camera query failed: " + raw)),
                             ["capture callback failed", hint])

    def test_stream_counts_before_first_abort_and_calibration_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp) / "camera-frame"
            stage.mkdir()
            out = Path(tmp) / "filtered"
            out.mkdir()
            (stage / "clients").mkdir()
            (stage / "clients/provider.log").write_text(
                "[trial phase waiting]\ntrial gyro: empty queue registered\n"
                "IRTA [DICO] CreateGyro[1580]: Done (valid: 1, hidden)\n"
                "[RequestManager] shutter(unDone),hidden,allResult(unDone)\n")
            (stage / "strace").write_text(
                '801 ioctl(5, 0x40045612, 0x8888) = 0\n'
                '801 openat(AT_FDCWD, "/data/vendor/camera/cal_data_rear4.bin", O_RDONLY) = -1 ENOENT\n'
                '801 openat(AT_FDCWD, "/data/vendor/camera/cal_data_rear45.bin", O_RDONLY) = -1 ENOENT\n'
                '802 ioctl(5, 0xc058560f, 0x8888) = 0\n'
                '802 ioctl(5, 0xc0585611, 0x8888) = -1 EAGAIN\n'
                '801 --- SIGABRT {si_code=SI_QUEUE, hidden} ---\n'
                '802 ioctl(5, 0xc0585611, 0x8888) = 0\n')
            REPORT["diagnostics"](stage, out, [], 1)
            self.assertEqual((out / "abort.txt").read_text().splitlines()[0], "task 1 SIGABRT SI_QUEUE")
            summary = (out / "stream.txt").read_text().splitlines()
            self.assertIn("stage log: capture result timed out: not observed", summary)
            self.assertIn("stage log: IRTA gyro creation completed: seen", summary)
            self.assertIn("stage log: request manager missing shutter and result: seen", summary)
            self.assertNotIn("hidden", " ".join(summary))
            self.assertEqual(summary[:7], [
                "trace window: before first SIGABRT", "missing calibration opens: 1",
                "other missing camera data opens: 1", "STREAMON: OK=1 error=0 unknown=0",
                "QBUF: OK=1 error=0 unknown=0", "DQBUF: OK=0 error=1 unknown=0",
                "STREAMOFF: OK=0 error=0 unknown=0"])
            trace = (out / "trace-filtered.txt").read_text()
            self.assertIn("cal_data_rear4.bin", trace)
            self.assertNotRegex(trace, "8888|rear45|hidden")

    def test_diagnostics_do_not_export_images_ids_or_statistics(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp) / "camera-frame"
            clients = stage / "clients"
            clients.mkdir(parents=True)
            out = Path(tmp) / "report"
            out.mkdir()
            (stage / "driver").write_text("driver: sensor close\nhidden\n")
            (stage / "strace").write_text('999 openat(AT_FDCWD, "/trial/frame/frame.i420", O_WRONLY) = 4\n'
                                          '999 write(4, "hidden", 6) = 6\n')
            (clients / "frame.log").write_text("frame step: opening\nframe step: submitting\n"
                                               "frame step: hidden\ncamera query failed: capture request hidden\n")
            (clients / "cameras").write_text("cameras: 1\nrear: 2x2 id=0 orientation=90 logical=no\n")
            with (clients / "frame.log").open("a") as log:
                log.write("I420 2x2 stride=2 bytes=6 mean=1.000 variance=0.000\n")
            (clients / "frame.i420").write_bytes(b"hidden")
            REPORT["diagnostics"](stage, out, ["allocator", "provider"], 1)
            self.assertEqual((out / "driver.txt").read_text(), "driver: sensor close\n")
            self.assertEqual((out / "client-frame.log").read_text().splitlines(),
                             ["capture request failed", "last step submitting"])
            for file in out.iterdir():
                self.assertNotRegex(file.read_text(), "hidden|orientation|id=|I420|mean=|variance=|999|frame.i420")

    def test_session_status_is_numeric_and_from_the_frame_client_only(self):
        text = ("binder failure: open session exception=-8\nbinder failure: open session service=7\n"
                "binder failure: open session header=-22\nbinder failure: open session transport=-32\n"
                "binder failure: open session service=2147483648\nbinder failure: open session service=7 hidden\n"
                "binder failure: configure streams service=5\nbinder failure: open session hidden=8\n"
                "binder failure: session close transport=-32\nbinder failure: flush prepare=-1\n"
                "binder failure: stream support exception=-7\nbinder failure: unknown exception=-7\n")
        self.assertEqual(list(REPORT["client_hints"]("frame", text)), [
            "open session exception=-8", "open session service=7",
            "open session header=-22", "open session transport=-32", "configure streams service=5",
            "session close transport=-32", "flush prepare=-1", "stream support exception=-7"])
        self.assertFalse(list(REPORT["client_hints"]("provider", text)))

    def test_phase_boundaries_and_provider_redaction(self):
        raw = ("failed to open video device hidden\n[trial phase opening]\n"
               "hidden\n[trial phase configuring]\nlibgdc: Failed to exynos_v4l2_open hidden\n"
               "libgdc: failed to exynos_v4l2_open hidden\nFatal signal 6 SIGABRT\n"
               "[trial phase shutdown]\nfailed to connect to tombstoned hidden\n")
        events = list(REPORT["provider_window"](raw))
        self.assertIn("during opening: no matching log event", events)
        self.assertIn("during configuring: video open failed", events)
        self.assertIn("during configuring: abort", events)
        self.assertEqual(events.count("during configuring: GDC"), 1)
        self.assertIn("during shutdown: no system dump service", events)
        self.assertNotIn("hidden", " ".join(events))

    def test_elapsed_ms_without_absolute_clocks_and_hyper_absence(self):
        raw = ("phase clock configuring 1100000000\nphase clock allocating 1100319296\n"
               "phase clock submitting 1\nphase clock reading 88888888888888\n")
        events = list(REPORT["client_hints"]("frame", raw))
        self.assertEqual([x for x in events if x.startswith("elapsed")], ["elapsed configuring: 319 ms"])
        self.assertNotIn("1100", " ".join(events))
        self.assertEqual(list(REPORT["provider_window"]("[trial phase configuring]\ntrial HyPer: absent\n")),
                         ["during configuring: HyPer absent without wait"])

    def test_exact_stream_and_close_result_filter(self):
        good = ["full size default mode: YUV=yes BLOB=no", "advertised YUV_420_888 output: 1280x720", "stream combination: yes",
                "stream method: configureStreamsV2", "session peer: dead", "session command: session close OK"]
        lines = ["frame step: configuring", "frame step: shutdown", *good, *(x + " hidden" for x in good)]
        self.assertEqual(list(REPORT["client_hints"]("frame", "\n".join(lines))),
                         ["last step configuring", *good])

    def test_camera_wait_evidence_is_required_before_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp) / "camera-frame"
            stage.mkdir()
            for message, expected in (("", 1), ("camera workers stopped: no", 1),
                                     ("camera workers stopped: yes", 0)):
                (stage / "output").write_text(message + "\n")
                result = subprocess.run(["python3", "-I", CAMERA / "android-camera-report.py",
                                         stage, "a", "p", "0"], text=True, capture_output=True, timeout=5)
                self.assertEqual(result.returncode, expected, result.stderr)
                self.assertIn(message or "shutdown unconfirmed", result.stdout)

    def test_raw_arm64_clone_resumed_after_worker_abort(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, CAMERA_PROVIDER="/vendor/test"):
            stage = Path(tmp) / "camera-frame"
            stage.mkdir()
            (stage / "strace").write_text(
                '801 execve("/vendor/test", [], 0) = 0\n'
                '801 clone(0x10f00, 0xabcdef, 0, 0, 0 <unfinished ...>\n'
                '802 openat(AT_FDCWD, "/dev/video156", O_RDWR) = -1 ENOENT\n'
                '802 --- SIGABRT {hidden} ---\n'
                '801 <... clone resumed>) = 0x322\n'
                '801 clone(0x11, 0, 0, 0, 0) = 0x323\n')
            providers = set()
            events = list(REPORT["trace_events"](stage, providers))
            self.assertEqual(providers, {"801", "802"})
            self.assertEqual(events[-2:], [("802", "openat /dev/video156 ENOENT"), ("802", "SIGABRT")])

    def test_abort_history_stops_at_first_signal_on_one_worker(self):
        for failure, expected in (("", "none observed"),
                                  ("902 ioctl(5, 0xc0184800, 0x1234) = -1 ENOMEM\n",
                                   "ioctl 0xc0184800 ENOMEM")):
            with self.subTest(expected=expected), tempfile.TemporaryDirectory() as tmp:
                stage = Path(tmp) / "camera-frame"
                stage.mkdir()
                out = Path(tmp) / "filtered"
                out.mkdir()
                (stage / "strace").write_text(
                    '901 openat(AT_FDCWD, "/dev/video156", O_RDWR) = 4\n'
                    '902 openat(AT_FDCWD, "/dev/__properties__/u:object_r:soc_prop:s0", O_RDONLY) = 7\n'
                    '901 ioctl(5, 0xc0184800, 0x1234) = 0\n' + failure +
                    '903 openat(AT_FDCWD, "/sys/hidden", O_RDONLY) = -1 ENOENT\n'
                    '902 openat(AT_FDCWD, "/vendor/etc/enn/custom_mode_config.json", O_RDONLY) = 9\n'
                    '902 connect(7, {sun_path="/dev/socket/logdw"}, 21) = 0\n'
                    '902 --- SIGABRT {hidden} ---\n'
                    '902 connect(8, {sun_path="/dev/socket/tombstoned_crash"}, 40) = -1 ENOENT\n'
                    '902 --- SIGABRT {hidden} ---\n')
                REPORT["diagnostics"](stage, out, [], 1)
                self.assertEqual((out / "abort.txt").read_text().splitlines(), [
                    "task 2 SIGABRT", "last call: connect /dev/socket/logdw OK", "last failure: " + expected])
                trace = (out / "trace-filtered.txt").read_text()
                self.assertIn("/dev/__properties__/[soc] OK", trace)
                self.assertIn("/vendor/etc/enn/custom_mode_config.json OK", trace)
                self.assertNotRegex(trace, "hidden|902|soc_prop|1234")

    def test_allocator_and_provider_reports_stay_separate(self):
        lines = ["provider: signalled before wait, status=143", "allocator: gone before wait, status=134",
                 "camera workers stopped: yes"]
        raw = "\n".join(lines + ["allocator: gone before wait, status=134 hidden",
                                "client: gone before wait, status=134"])
        self.assertEqual(list(REPORT["stage_lines"](raw, [])), lines)
        log = ("hw-ProcessState Opening '/dev/hwbinder' failed: Permission denied hidden\n"
               "Binder driver could not be opened. Terminating.\n")
        self.assertEqual(list(REPORT["client_hints"]("allocator", log)), [
            "private HIDL Binder access denied", "Binder unavailable", "permission denied in trial"])

    def test_allocator_abort_after_provider_signal_is_not_masked(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp) / "camera-frame"
            stage.mkdir()
            out = Path(tmp) / "filtered"
            out.mkdir()
            (stage / "strace").write_text(
                '124 openat(AT_FDCWD, "/data/vendor/camera/hidden", O_RDONLY) = -1 ENOENT\n'
                '124 connect(7, {sun_path="/dev/socket/logdw"}, 21) = 0\n'
                '124 --- SIGABRT {hidden} ---\n'
                '115 openat(AT_FDCWD, "/dev/dma_heap/system", O_RDONLY) = -1 EACCES\n'
                '91 ioctl(5, 0xc0184800, 0x1234) = 0\n'
                '91 ioctl(5, 0xc0184800, 0x1234) = 0\n'
                '91 openat(AT_FDCWD, "/dev/hwbinder", O_RDWR) = -1 EACCES\n'
                '91 --- SIGABRT {hidden} ---\n'
                '91 connect(8, {sun_path="/dev/socket/tombstoned_crash"}, 40) = -1 ENOENT\n'
                '91 --- SIGABRT {hidden} ---\n')
            REPORT["diagnostics"](stage, out, [], 1)
            self.assertEqual((out / "abort.txt").read_text().splitlines(), [
                "task 1 SIGABRT", "last call: connect /dev/socket/logdw OK",
                "last failure: openat /data/vendor/camera/[other] ENOENT",
                "task 3 SIGABRT", "last call: openat /dev/hwbinder EACCES",
                "last failure: openat /dev/hwbinder EACCES"])

    def test_abort_class_needs_a_runtime_message_and_hides_its_text(self):
        reason = "terminating due to uncaught exception of type St13runtime_error: Wrong flow"
        raw = ("[trial phase configuring]\nlibgdc gralloc error hidden\n"
               "ENN_FRAMEWORK Fail to get device model number from hw property\n"
               "Fail to find hidden in pre-defined SOC list with ro.soc.model property\n"
               "Fail to initialize SOC info\nDEBUG libenn_engine_lib.so (enn::runtime::NpuUserDriverProxy)\n"
               f"libc++abi: {reason}\nDEBUG Abort message: '{reason}'\n"
               "[trial phase shutdown]\nAbort message: hidden\n")
        events = list(REPORT["provider_window"](raw))
        self.assertIn("during configuring: ENN hardware number missing", events)
        self.assertIn("during configuring: ENN model lookup failed", events)
        self.assertIn("during configuring: ENN SoC initialization failed", events)
        self.assertIn("during configuring: ENN NPU proxy in backtrace", events)
        self.assertEqual([e for e in events if "abort class" in e], [
            "during configuring: abort class: C++ runtime error (Wrong flow)",
            "during shutdown: abort class: unclassified"])
        self.assertNotIn("hidden", " ".join(events))

    def test_optional_services_and_assertions_do_not_prove_an_abort(self):
        events = list(REPORT["provider_window"](
            "[trial phase configuring]\nAssertion failed\nInterfaceTracer detected no response\n"
            "Waiting for service 'vendor.samsung.hardware.hyper.ISehHyPer/default'\n"
            "NPU_UD_PROXY Fail to get version\nVPL_ND_Lib Open Model Failed: hidden\n"))
        for label in ("assertion reported", "HAL response delayed", "waiting for HyPer",
                      "NPU version unavailable", "VPL model unavailable"):
            self.assertIn("during configuring: " + label, events)
        self.assertNotRegex(" ".join(events), "abort|hidden")
        good = ["camera property ro.hardware: matched", "camera property ro.soc.model: empty"]
        self.assertEqual(list(REPORT["stage_lines"]("\n".join(good + [
            "camera property ro.hardware: hidden", "camera property hidden: matched"]), [])), good)

    def test_gdc_is_separate_from_sensor_control(self):
        records = [b"6,1,1,-;pablo-gdc gdc open refcnt = 0", b"6,2,2,-;pablo-gdc gdc close refcnt = 1",
                   b"3,3,3,-;pablo-gdc gdc is still running"]
        result = REPORT["driver_categories"](records, 1)
        self.assertEqual(result[-3:], ["driver: GDC open requested", "driver: GDC last close requested",
                                      "driver: GDC still running"])
        self.assertNotIn("driver: sensor close", result)

    def test_provider_queue_trace_without_names_values_or_process_ids(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, CAMERA_PROVIDER="/vendor/test"):
            stage = Path(tmp) / "camera-frame"
            out = Path(tmp) / "report"
            stage.mkdir()
            out.mkdir()
            (stage / "strace").write_text(
                '801 execve("/vendor/test", ["hidden"], 0) = 0\n'
                '801 clone(flags=CLONE_THREAD|CLONE_VM <unfinished ...>\n'
                '801 <... clone resumed>) = 802\n'
                '802 openat(AT_FDCWD, "/proc/sys/kernel/random/boot_id", O_RDONLY) = -1 EACCES\n'
                '802 ioctl(0xffffffff, 0x40087705, 0x3) = -1 EPERM (hidden)\n'
                '802 clone3({flags=CLONE_THREAD|CLONE_VM}, 88) = 803\n'
                '803 memfd_create("hidden", MFD_ALLOW_SEALING) = 3\n'
                '803 fcntl(3, F_ADD_SEALS, F_SEAL_SHRINK|F_SEAL_GROW) = 0\n'
                '803 fcntl(3, F_GET_SEALS) = 0x6 (seals F_SEAL_SHRINK|F_SEAL_GROW)\n'
                '803 fcntl(3, F_GETFL) = 0\n'
                '803 openat(AT_FDCWD, "/data/vendor/camera/hidden", O_RDONLY) = -1 ENOSPC\n'
                '804 openat(AT_FDCWD, "/mnt/hidden", O_RDONLY) = -1 EACCES\n')
            REPORT["diagnostics"](stage, out, ["allocator", "provider"], 1)
            self.assertEqual((out / "trace-filtered.txt").read_text().splitlines(), [
                "task 1 provider execve provider OK", "task 2 provider openat [boot-id-file] EACCES",
                "task 2 provider ioctl 0x40087705 [invalid fd] EPERM",
                "task 3 provider memfd_create [anonymous] OK", "task 3 provider fcntl F_ADD_SEALS OK",
                "task 3 provider fcntl F_GET_SEALS OK",
                "task 3 provider openat /data/vendor/camera/[other] ENOSPC", "task 4 openat /mnt/[other] EACCES"])

    def test_driver_rom_and_sensor_steps_are_distinct_and_ordered(self):
        messages = ["is_sec_rom_power_off: Sensor position = 1.", "[P1:S4:GS1]: pin_ctrl end",
                    "[SS0:D] is_sensor_open():0", "[P0:S0:GS1]: pin_ctrl start (auto_share_rsc)",
                    "[P0:S0:GS1]: pin_ctrl end", "is_sensor_gpio_off is fail(-5)",
                    "[SS0:D] is_sensor_runtime_suspend():0", "[SS0:D] is_sensor_close():-1"]
        records = [b"6,1,1,-;fimc-is " + text.encode() for text in messages]
        result = REPORT["driver_categories"](records, 1)
        self.assertEqual([x for x in result if x in REPORT["DRIVER_STEPS"]], [
            "driver: ROM power off requested", "driver: P1 ROM pins off completed",
            "driver: SS0 open returned zero", "driver: P0 normal pins off completed",
            "driver: sensor power down error", "driver: SS0 runtime_suspend returned zero"])

    def test_only_confirmed_success_exports_aggregate_metrics(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stage = root / "camera-frame"
            clients = stage / "clients"
            clients.mkdir(parents=True)
            private = root / "private"
            private.mkdir(mode=0o700)
            frame = private / "frame.i420"
            frame.write_bytes(b"secret")
            frame.chmod(0o600)
            row = "I420 2x2 stride=2 bytes=6 mean=17.500 variance=2.250"
            (clients / "frame.log").write_text("callback: output accepted\n" + row + "\n")
            for case in ("success", "failed", "running", "missing", "insecure"):
                (stage / "output").write_text("camera workers stopped: " + ("no" if case == "running" else "yes"))
                target = root / case
                target.mkdir()
                if case == "insecure":
                    frame.chmod(0o644)
                args = [str(private)] if case != "missing" else []
                subprocess.run(["python3", "-I", CAMERA / "android-camera-report.py", "--diag",
                                stage, target, "allocator", "provider", str(int(case == "failed")), *args],
                               check=True, timeout=5)
                lines = (target / "client-frame.log").read_text().splitlines()
                self.assertEqual(lines, ["callback: output accepted"] + ([row] if case == "success" else []))
                for file in target.iterdir():
                    self.assertNotRegex(file.read_text(), "secret|frame.i420|private")

    def test_callback_fields_are_typed_and_local(self):
        rows = ["callback data: error frame=1 stream=-1 code=2",
                "callback data: output frame=1 stream=0 expected=1 received=0 status=0 handle=empty",
                "callback data: return frame=-1 stream=0 expected=1 received=1 status=1 handle=empty",
                "callback data: shutter frame=1", "callback data: metadata frame=1",
                "callback data: request stream=0 count=1 expected=1"]
        text = "\n".join(rows + [row + " hidden" for row in rows] + [
            rows[1].replace("received=0", "received=0xaabbcc"),
            rows[1].replace("empty", "abc"), rows[2].replace("status=1", "status=99999999999"),
            rows[3].replace("frame=1", "timestamp=12345678")])
        self.assertEqual(list(REPORT["client_hints"]("frame", text)), rows)
        self.assertFalse(list(REPORT["client_hints"]("provider", text)))

    def test_verify_private_output_size_mode_and_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            frame = root / "frame.i420"
            summary = root / "summary"
            line = "I420 2x2 stride=4 bytes=6 mean=1.500 variance=1.250"
            frame.write_bytes(bytes(range(6)))
            frame.chmod(stat.S_IRUSR | stat.S_IWUSR)

            def verify(text):
                summary.write_text(text)
                return subprocess.run(["python3", "-I", CAMERA / "android-camera-report.py",
                                       "--frame", summary, root], capture_output=True, text=True, timeout=5)

            self.assertEqual(verify(line).stdout, line + "\n")
            self.assertEqual(verify("frame step: reading\n" + line).stdout, line + "\n")
            self.assertNotEqual(verify(line + "\n" + line).returncode, 0)
            for bad in (line + " hidden", line.replace("bytes=6", "bytes=4"), line.replace("2x2", "1x4"),
                        line.replace("stride=4", "stride=1"), line.replace("1.500", "256.000")):
                self.assertNotEqual(verify(bad).returncode, 0)
            frame.chmod(0o644)
            self.assertNotEqual(verify(line).returncode, 0)
            frame.chmod(0o600)
            frame.write_bytes(b"")
            self.assertNotEqual(verify(line).returncode, 0)
            with frame.open("wb") as file:
                file.truncate(4128 * 3096 * 3 // 2)
            large = "I420 4128x3096 stride=4160 bytes=19170432 mean=0.000 variance=0.000"
            self.assertEqual(verify(large).stdout, large + "\n")


def compile_fixture(test, source):
    subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-I", CAMERA, "-x", "c",
                    "-", "-o", test], input=source, text=True, timeout=15, check=True)


@unittest.skipUnless(shutil.which("cc"), "needs a C compiler")
class FramePackingTest(unittest.TestCase):
    def test_uniform_luma_before_rounding_and_private_jpeg_trailer(self):
        code = (CAMERA / "camera-frame.h").read_text()
        source = r"""
#include <assert.h>
#include <stdio.h>
#include <unistd.h>
#include <fcntl.h>
#include "camera-image.h"
#define READ_OFTEN 3
#define check_stop() ((void)0)
#define require(cond, msg) do { if (!(cond)) _exit(1); } while (0)
static void (*on_error)(void);
struct camera_size { struct image_size yuv; const char *facing; int orientation, burst; struct image_size native; int jpeg_max; bool resident, jpeg; };
static struct { void *buffer; } shot, *current=&shot;
static unsigned char y[1280*720], uv[1280*720/4], blob[32]={255,216,255,217};
static int locked(void *b, int usage, int fd, void *rect, struct planes *p) {
    assert(!b && usage==READ_OFTEN && fd==-1 && !rect);
    *p=(struct planes){3,{{y,1,1280},{uv,1,640},{uv,1,640}}};
    return 0;
}
static int blob_lock(void *b, int usage, int fd, void *rect, void **p) {
    assert(!b && usage==READ_OFTEN && fd==-1 && !rect);
    *p=blob;
    return 0;
}
static int unlock(void *b, int *fd) { assert(!b && !fd); return 0; }
static void release(void *b) { assert(!b); }
static struct {
    __typeof__(&locked) lock;
    __typeof__(&blob_lock) lock_blob;
    __typeof__(&unlock) unlock;
    __typeof__(&release) release;
} window={locked,blob_lock,unlock,release};
"""
        source += code[code.index("static void write_all"):code.index('#include "camera-session.h"')]
        source += code[code.index("static void save_jpeg"):code.index('#include "camera-video.h"')]
        source = source.replace("/trial/frame/", "")
        source += r"""
int main(int argc, char **argv) {
    (void)argc;
    struct image_size size={0};
    consider_yuv(&size,1280,720);
    char mode=argv[1][0];
    if (mode=='j' || mode=='b') {
        int32_t header[2]={255,mode=='j' ? 4 : 32};
        memcpy(blob+24,header,8);
        save_output((struct camera_size){.jpeg=true,.native={4000,3000},.jpeg_max=32,.resident=argv[1][1]=='2'}, 0);
    } else {
        if (mode=='d') y[1]=1;
        if (mode=='u') memset(y,23,sizeof(y));
        save_output((struct camera_size){.yuv=size,.facing="front",.orientation=270,.burst=1}, 0);
    }
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "save"
            compile_fixture(binary, source)
            for mode, rc in (("zero", 42), ("uniform", 42), ("dark", 0), ("bad", 1), ("jpeg", 0), ("j2", 0)):
                result = subprocess.run([binary, mode], cwd=tmp, capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode, rc, result.stderr)
                if rc == 42:
                    self.assertIn("all planes zero=" + ("yes" if mode == "zero" else "no"), result.stderr)
                    self.assertFalse((Path(tmp) / "frame.i420").exists())
                if mode == "dark":
                    self.assertIn("variance=0.000", result.stderr)
                    self.assertEqual((Path(tmp) / "frame.i420").stat().st_size, 1382400)
            for name in ("frame.jpg", "frame-01.jpg"):
                self.assertEqual((Path(tmp) / name).read_bytes(), bytes([255, 216, 255, 217]))

    def test_burst_uses_unique_buffers_and_checks_timestamps_before_saving(self):
        code = (CAMERA / "camera-frame.h").read_text()
        source = r"""
#include <stdint.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <assert.h>
#include <stdlib.h>
#include "camera-image.h"
#define check_stop() ((void)0)
#define phase(name) ((void)0)
#define require(cond,msg) do { if (!(cond)) exit(1); } while (0)
#define wait_result(deadline) ((void)0)
#define wait_fence(deadline) ((void)0)
#define report_result() ((void)0)
enum { STREAM_ID };
#include <stdio.h>
#define SESSION_MAX_SHOTS 8
#define SESSION_MAX_SECONDS 40
#define session_clock() 0
static int live_count, batch;
static char result_row[1];
#define session_active(until,idle) ((void)(until), true)
#define session_request(i,until) ((void)(until), batch ? (live_count-(i)) : ((i)<live_count))
#define session_publish(i,row) assert(saved==(i)+1 && *(row)==(i)+1)
struct camera_size { struct image_size yuv; int burst; bool jpeg, resident; };
static struct { void *buffer; int buffer_id, stream; atomic_bool failed; long long timestamp; } shot, *current=&shot;
static int objects[8], pending, sent, closed, saved, repeat;
static void unused(void *p) { (void)p; abort(); }
static struct { void (*release)(void *); } window = {unused};
static void allocate_output(struct image_size size, int usage) {
    assert(!closed && size.width==1280 && usage==5);
    shot.buffer=&objects[sent];
}
static void submit_request(bool cached) {
    assert(!pending && !cached && !closed && shot.buffer_id==sent+1);
    assert(shot.buffer==&objects[sent]);
    ++sent;
    result_row[0]=sent;
    pending=1;
    shot.timestamp = repeat ? 100 : sent*100;
}
#define submit(settings,cached) submit_request(cached)
static void next_request(void) { assert(pending); pending=0; }
static void stop_session(void) { assert(!saved || saved==live_count); closed=1; }
static void save_output(struct camera_size camera,int index) {
    if (camera.resident) assert(!closed && sent==(batch ? live_count : index+1));
    else assert(closed && sent==camera.burst);
    assert(index==saved && shot.buffer==&objects[index]);
    ++saved;
}
static void capture_frame(struct camera_size camera) {
    struct image_size final_size=camera.yuv;
    int usage[]={5};
    struct { void *bytes; } settings={NULL};
    shot.buffer=&objects[0];
    shot.buffer_id=1;
"""
        source += code[code.index("void *frames[SESSION_MAX_SHOTS];"):]
        source += r"""
int main(int argc,char **argv) {
    struct image_size size={0};
    consider_yuv(&size,1280,720);
    int n=atoi(argv[1]);
    (void)pack_image;
    repeat=argc==3 && !strcmp(argv[2],"repeat");
    live_count=argc==3 && !repeat ? n : 0;
    batch=argc==3 && !strcmp(argv[2],"batch");
    capture_frame((struct camera_size){size,live_count ? 8 : n,false,live_count>0});
    assert(saved==n && closed);
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            test = Path(tmp) / "burst"
            compile_fixture(test, source)
            for n in (1, 2, 4, 8):
                subprocess.run([test, str(n)], check=True, timeout=5)
            for n in (2, 4, 8):
                subprocess.run([test, str(n), "batch"], check=True, timeout=5, capture_output=True)
            for n in (1, 3, 8):
                subprocess.run([test, str(n), "live"], check=True, timeout=5, capture_output=True)
            self.assertEqual(subprocess.run([test, "2", "repeat"], timeout=5).returncode, 1)

    def test_control_selection_checks_static_limits(self):
        code = (CAMERA / "camera-quality.h").read_text()
        source = """
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <stdlib.h>
#include <assert.h>
#define require(ok, label) do { if (!(ok)) exit(1); } while (0)
struct camera_size { int noise,edge,ev_min,ev_max,compensation; unsigned noise_modes,edge_modes;
                     bool ev_range, ev_override; };
"""
        source += code[code.index("static int selected_mode"):code.index("static void control_limits")]
        source += """
int main(int argc, char **argv) {
    struct camera_size camera={.ev_min=-6,.ev_max=6,.ev_range=true,.noise_modes=7,.edge_modes=3};
    select_controls(&camera, argc==1 ? NULL : argv[1]);
    if (argc==1) assert(camera.noise==-1 && camera.edge==-1 && !camera.ev_override);
    else assert(camera.noise==2 && camera.edge==1 && camera.ev_override && camera.compensation==-6);
}
"""
        with tempfile.TemporaryDirectory() as work:
            app = Path(work)/"settings"
            compile_fixture(app, source)
            for args in ([], ["21-6"], ["22-6"], ["21-7"], ["217"], ["21-1234567890"]):
                ret = subprocess.run([app, *args], timeout=5).returncode
                self.assertEqual(ret, int(bool(args and args != ["21-6"])))

    def test_metadata_queue_wrap_and_metering_convergence(self):
        queue = (CAMERA / "camera-focus.h").read_text()
        frame = (CAMERA / "camera-frame.h").read_text()
        source = r"""
#include <stdint.h>
#include <assert.h>
#include <stdbool.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define require(cond,msg) do { if (!(cond)) exit(1); } while (0)
#define check_stop() ((void)0)
#define wait_fence(deadline) assert((deadline)>0)
#define wait_result(deadline) assert((deadline)>0)
static char metering_states[48];
static int elapsed;
#define monotonic_ms() elapsed
enum { FOCUS_SECONDS=1, FOCUS_MAX_FRAMES=4, ANDROID_CONTROL_AE_STATE_CONVERGED=2,
       ANDROID_CONTROL_AE_STATE_LOCKED=3, ANDROID_CONTROL_AF_STATE_FOCUSED_LOCKED=4, ANDROID_CONTROL_AF_STATE_NOT_FOCUSED_LOCKED=5 };
static struct { bool autofocus,complete,shutter; int ae,af,fence,frame; } shot={.frame=1}, *current=&shot;
static void reset_result(void) { shot.ae=shot.af=-1; }
struct metadata_bytes { char *bytes; };
static void focus_settings(struct metadata_bytes *raw, bool start) { *raw->bytes=start; }
struct camera_size { bool ev_override, ev_range, tenth_ev; int compensation; };
static int choices, requests;
static int highlight_meter(struct camera_size camera) { assert(!camera.ev_override); ++choices; return -10; }
static void apply_controls(struct metadata_bytes *raw, struct camera_size camera) {
    assert(raw && camera.ev_override && camera.compensation==-10); ++requests;
}
static bool timeout, missed, timed;
static void submit(struct metadata_bytes preview, bool cached) {
    assert(cached==(shot.frame!=1) && *preview.bytes==!cached);
    shot.ae=shot.frame==2 ? 1 : 2;
    shot.af=shot.frame==1 || timeout || timed ? 3 : (missed ? 5 : 4);
    if (timed) elapsed+=400;
}
"""
        source += queue[queue.index("static struct"):queue.index("static void open_result_queue")]
        source += queue[queue.index("static bool queue_read"):queue.index("static void result_state")]
        source += frame[frame.index("static void next_request"):frame.index("static void save_jpeg")]
        source += r"""
int main(int argc, char **argv) {
    _Atomic uint64_t r=5, w=10;
    uint8_t bytes[]={3,4,0,0,0,0,1,2};
    results.read=&r; results.write=&w; results.capacity=8; results.bytes=bytes;
    int8_t out[5];
    assert(!queue_read(out,6) && r==5);
    assert(queue_read(out,5) && r==10 && !memcmp(out,"\0\1\2\3\4",5));
    w=20;
    assert(!queue_read(out,5));
    shot.autofocus=argc==1 || strcmp(argv[1],"fixed");
    timeout=argc>1 && !strcmp(argv[1],"timeout");
    missed=argc>1 && !strcmp(argv[1],"missed");
    timed=argc>1 && !strcmp(argv[1],"timed");
    bool automatic = argc>1 && !strcmp(argv[1],"automatic");
    struct metadata_bytes still={0};
    converge((struct metadata_bytes){malloc(1)}, &still, (struct camera_size){!automatic,true,true,0});
    assert(choices==automatic && requests==2*automatic);
    assert(shot.frame==(timeout || automatic ? 5 : shot.autofocus ? 4 : 2));
    if (missed) assert(!strcmp(metering_states," meter_AE=2 meter_AF=5"));
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "meter"
            compile_fixture(binary, source)
            for args, label in (([], "converged"), (["fixed"], "converged"), (["automatic"], "converged"),
                                (["missed"], "focus missed, capturing"), (["timed"], "limit reached, capturing"),
                                (["timeout"], "limit reached, capturing")):
                result = subprocess.run([binary, *args], capture_output=True, timeout=5, check=True, text=True)
                self.assertIn("metering: " + label, result.stderr)
                if label.startswith("focus"):
                    self.assertIn("metering frame=3 AE=2 AF=5", result.stderr)

    def test_callback_wire_status_and_client_rejections(self):
        # Minimal word reader. The size of an AIDL sized parcelable includes
        # its length word and excludes the preceding presence word.
        source = r"""
#include <assert.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <unistd.h>
enum { STATUS_OK = 0, STREAM_ID = 0, FRAME_NUMBER = 1, BUFFER_ID = 1 };
#include "camera-slots.h"
static struct { atomic_bool managed, submitted; int partials; } shot = {.partials=2};
typedef struct { int32_t words[32]; } AParcel;
static int pos;
static int AParcel_getDataPosition(const AParcel *p) { (void)p; return pos; }
static int AParcel_getDataSize(const AParcel *p) { return sizeof(p->words); }
static int AParcel_setDataPosition(const AParcel *p, int end) {
    if (end < 0 || end > AParcel_getDataSize(p)) return -1;
    pos=end;
    return 0;
}
static int AParcel_readInt32(const AParcel *p, int32_t *n) {
    if (pos >= AParcel_getDataSize(p)) return -1;
    *n=p->words[pos / 4];
    pos+=4;
    return 0;
}
static int AParcel_readInt64(const AParcel *p, int64_t *n) {
    int32_t low, high;
    if (AParcel_readInt32(p, &low) || AParcel_readInt32(p, &high) || high) return -1;
    *n=low;
    return 0;
}
static int AParcel_readParcelFileDescriptor(const AParcel *p, int *fd) {
    (void)p; (void)fd; return -1;
}
static bool read_states(struct request_slot *slot, const AParcel *p, int64_t n, int32_t end) {
    slot->iso = slot->frame * 100;
    (void)n; (void)end;
    int32_t present,size;
    return !AParcel_readInt32(p,&present) && present==1 &&
           !AParcel_readInt32(p,&size) && size==4;
}
#include "camera-callback.h"
static bool deliver(const AParcel *p, bool notify) { pos=0; return read_events(p, notify); }
int main(void) {
    (void)video_requested; (void)video_emitted;
    current->supplied = true;
    AParcel msg={{1, 1, 0, 1,16,1,0,1}};
    for (int i=1; i<=5; ++i) {
        msg.words[7]=i;
        assert(!deliver(&msg,true));
    }
    msg.words[4]=8;
    assert(!deliver(&msg,true));
    AParcel shutter={{1, 1,1, 1,16,1,98765,0}};
    assert(deliver(&shutter,true) && current->shutter);
    assert(!deliver(&shutter,true));
    /* NativeHandle fields each contain two empty arrays. */
    AParcel out={{1, 1,116,1,0,0,1,4,1, 1,68,0,0,0,1,12,0,0,1,1,12,0,0,1,12,0,0, 1,4,0,0}};
    assert(!deliver(&out,false) && current->fence==-2);
    out.words[18]=0;
    out.words[25]=1;
    assert(!deliver(&out,false) && current->fence==-2);
    out.words[25]=0;
    assert(deliver(&out,false) && current->fence==-1);
    assert(!deliver(&out,false));
    current->fence=-2;
    out.words[3]=2;
    assert(!deliver(&out,false));
    out.words[3]=1;
    out.words[11]=9;
    assert(!deliver(&out,false));
    out.words[11]=0;
    out.words[12]=2;
    assert(!deliver(&out,false));
    out.words[12]=1;
    out.words[16]=1;
    assert(!deliver(&out,false) && current->fence==-2);
    out.words[16]=0;
    assert(deliver(&out,false));
    current->fence=-2;
    current->supplied=false;
    shot.submitted=true;
    AParcel request={{1,1,12,0,1,0}};
    pos=0;
    assert(!buffer_request(&request));
    shot.managed=true;
    assert(!deliver(&out,false));
    pos=0;
    assert(buffer_request(&request));
    pos=0;
    assert(!buffer_request(&request));
    out.words[12]=0;
    assert(!deliver(&out,false) && current->fence==-2);
    out.words[12]=1;
    pos=9*4;
    assert(!receive_buffer(&out,sizeof(out),-1,true) && current->fence==-2);
    assert(deliver(&out,false));
    AParcel empty={{1,1,44,1,0,0,1,4,0,1,4,0,0}};
    assert(deliver(&empty,false));
    AParcel batch={{2, 1,0,1,16,1,-1,2, 1,0,1,16,1,0,4}};
    assert(!deliver(&batch,true));
    current->frame=3; current->stream=1; current->buffer_id=2; current->fence=-2; shot.managed=false;
    out.words[3]=3; out.words[8]=1; out.words[11]=1;
    assert(!deliver(&out,false)); /* old preview ID */
    out.words[12]=2;
    assert(deliver(&out,false));
    AParcel partial={{1,1,44,3,0,0,1,4,0,1,4,1,0}};
    assert(deliver(&partial,false) && !current->complete);
    partial.words[11]=2;
    assert(deliver(&partial,false) && current->complete);
    partial.words[11]=3;
    assert(!deliver(&partial,false));
    /* Two simultaneous results, in reverse order. A zero ID still
     * resolves by frame, and the final partial can arrive separately. */
    acquire_decoder();
    struct request_slot slots[2] = {{.frame=1,.buffer_id=1,.supplied=true,.fence=-2},
                                    {.frame=2,.buffer_id=2,.supplied=true,.fence=-2}};
    pipeline=slots; depth=2; streaming=true;
    release_decoder();
    out.words[11]=0; out.words[12]=0; out.words[3]=2;
    assert(deliver(&out,false) && slots[1].fence==-1 && slots[0].fence==-2);
    partial.words[11]=2; partial.words[3]=1;
    assert(deliver(&partial,false) && slots[0].complete && !slots[1].complete);
    assert(slots[1].iso==200 && slots[0].iso==100);
    AParcel pair={{2, 1,1,1,16,2,100,0, 1,1,1,16,1,200,0}};
    assert(deliver(&pair,true) && slots[0].shutter && slots[1].shutter);
    slots[1].frame=4;
    assert(lookup_frame(2)==NULL && lookup_frame(4)==&slots[1]);
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            test = Path(tmp) / "callback"
            compile_fixture(test, source)
            result = subprocess.run([test], text=True, capture_output=True, timeout=5, check=True)
        expected = ["HAL device error", "HAL request error", "HAL result error", "HAL output error",
                    "unknown HAL error", "error parcel rejected", "shutter accepted", "shutter rejected",
                    "HAL buffer error", "release fence rejected", "output accepted",
                    "output trailer or duplicate rejected", "result frame rejected", "output stream rejected",
                    "output buffer ID rejected", "output handle rejected", "output accepted",
                    "output not supplied", "output buffer ID rejected", "unused buffer returned",
                    "output accepted", "result without output", "HAL request error", "HAL output error",
                    "output buffer ID rejected", "output accepted", "result without output",
                    "result without output", "result trailer rejected"]
        lines = result.stderr.splitlines()
        self.assertEqual([line for line in lines if line.startswith("callback: ")],
                         ["callback: " + name for name in expected])
        self.assertEqual(list(REPORT["client_hints"]("frame", result.stderr)), lines)
        self.assertEqual(list(REPORT["client_hints"]("provider", result.stderr)), [])
        self.assertIn("callback data: error frame=1 stream=-1 code=2", lines)
        self.assertIn("callback data: output frame=1 stream=0 expected=1 received=0 status=1 handle=empty", lines)
        self.assertNotIn("98765", result.stderr)

    def test_hyper_probes_report_only_absence(self):
        with tempfile.TemporaryDirectory() as tmp:
            test = Path(tmp) / "hyper"
            compile_fixture(test, """
#include "android-camera-hyper.c"
int main(void)
{
    for (int i = 0; i < 10; ++i)
        if (camera_hyper_available()) return 1;
    return 0;
}
""")
            result = subprocess.run([test], capture_output=True, timeout=5, check=True)
            self.assertEqual(result.stderr, b"trial HyPer: absent\n" * 10)

    def test_gyro_is_one_empty_queue_without_samples(self):
        source = r"""
#include <assert.h>
#include <stdlib.h>
#include "android-camera-gyro.c"
static int unexpected(int fd, int events, void *data)
{
    (void)fd; (void)events; (void)data;
    abort();
}
int main(void)
{
    char loop, data, sample = 42;
    void *m = ASensorManager_getInstanceForPackage("ExynosSensorInterface");
    assert(m && !ASensorManager_getInstanceForPackage("other"));
    assert(!ASensorManager_getInstanceForPackage(NULL));
    assert(!ASensorManager_getDefaultSensor(m, 1));
    assert(!ASensorManager_createEventQueue(m, &loop, 1, unexpected, &data));
    const void *s = ASensorManager_getDefaultSensor(m, 4);
    void *q = ASensorManager_createEventQueue(m, &loop, 4, unexpected, &data);
    assert(q && s && !ASensorManager_createEventQueue(m, &loop, 4, unexpected, &data));
    assert(ASensorEventQueue_getEvents(q, &sample, 1) < 0);
    assert(ASensorEventQueue_registerSensor(q, NULL, 1000, 0) < 0);
    assert(ASensorEventQueue_registerSensor(q, s, 1000, 1) < 0);
    assert(ASensorEventQueue_registerSensor(q, s, 1000, 0) == 0);
    assert(ASensorEventQueue_registerSensor(q, s, 1000, 0) < 0);
    assert(ASensorEventQueue_getEvents(q, &sample, 1) == 0 && sample == 42);
    assert(ASensorManager_destroyEventQueue(NULL, q) < 0);
    assert(ASensorManager_destroyEventQueue(m, q) == 0);
    assert(ASensorEventQueue_getEvents(q, &sample, 1) < 0);
    assert(ASensorManager_destroyEventQueue(m, q) < 0);
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            test = Path(tmp) / "gyro"
            compile_fixture(test, source)
            run = subprocess.run([test], timeout=5, capture_output=True, text=True, check=True)
            events = list(REPORT["provider_window"]("[trial phase waiting]\n" + run.stderr))
            self.assertEqual(events, ["during waiting: empty gyro queue registered",
                                      "during waiting: empty gyro queue released"])

    def test_yuv_choice_padded_rows_interleaved_chroma_and_luma(self):
        source = r"""
#include <assert.h>
#include "camera-image.h"
int main(void)
{
    struct image_size size = {0};
    assert(full_size(2368, 1776) && full_size(4000, 3000));
    assert(full_size(4128, 3096) && !full_size(4128, 3094));
    consider_yuv(&size, 4128, 3096);
    consider_yuv(&size, 4000, 3000);
    consider_yuv(&size, 11, 12);
    assert(!size.width);
    struct image_size full = {FULL_WIDTH, FULL_HEIGHT};
    size_t pixels = FULL_WIDTH * FULL_HEIGHT;
    uint8_t *white = malloc(pixels);
    memset(white, 255, pixels);
    struct planes large = {3, {{white, 1, FULL_WIDTH}, {white, 1, FULL_WIDTH/2}, {white, 1, FULL_WIDTH/2}}};
    struct image packed = pack_image(full, &large);
    assert(packed.bytes && packed.size == 19170432 && packed.mean == 255 && !packed.variance);
    free(packed.bytes);
    free(white);
    consider_yuv(&size, 640, 480);
    consider_yuv(&size, 320, 240);
    assert(size.width == 320);
    consider_yuv(&size, 1280, 720);
    consider_yuv(&size, 176, 144);
    assert(size.width == 1280);
    uint8_t y[] = {0, 1, 2, 3, 255, 255, 4, 5, 6, 7};
    uint8_t vu[] = {11, 8, 12, 9};
    uint8_t expected[] = {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12};
    size = (struct image_size){4, 2};
    struct planes planes = {3, {{y, 1, 6}, {vu+1, 2, 4}, {vu, 2, 4}}};
    struct image image = pack_image(size, &planes);
    assert(image.size == sizeof(expected) && !memcmp(image.bytes, expected, image.size));
    assert(image.mean == 3.5 && image.variance == 5.25);
    free(image.bytes);
    memset(y, 0, sizeof(y));
    image = pack_image(size, &planes);
    assert(image.mean == 0 && image.variance == 0);
    free(image.bytes);
    planes.plane[0].row = 3;
    assert(!pack_image(size, &planes).bytes);
    planes.plane[0].row = 6;
    planes.plane[1].pixel = 0;
    assert(!pack_image(size, &planes).bytes);
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            test = Path(tmp) / "image"
            compile_fixture(test, source)
            subprocess.run([test], timeout=5, check=True)


@unittest.skipUnless(shutil.which("cc") and platform.system() == "Linux", "needs a native Linux C compiler")
class FramePolicyTest(unittest.TestCase):
    def test_seccomp_distinguishes_provider_stage_and_other_roles(self):
        # Bad descriptors reach EBADF only for requests admitted by seccomp.
        # No device is opened. Use the host audit architecture just for this test.
        source = r"""
#define _GNU_SOURCE
#include <linux/audit.h>
#if defined(__x86_64__)
#undef AUDIT_ARCH_AARCH64
#define AUDIT_ARCH_AARCH64 AUDIT_ARCH_X86_64
#endif
#define main launcher
#define CAMERA_PROVIDER_UID 1
#define CAMERA_ALLOCATOR_UID 2
#define CAMERA_LIST_UID 3
#define CAMERA_JPEG_GID 4
#define CAMERA_PROVIDER ""
#define CAMERA_ALLOCATOR ""
#include "android-camera-exec.c"
#undef main
#include <assert.h>
static void decision(unsigned long nr, int allowed)
{
    assert(ioctl(-1, nr, NULL) == -1);
    assert(errno == (allowed ? EBADF : EPERM));
}
int main(int argc, char **argv)
{
    gid_t groups[2];
    assert(worker_groups(groups, CAMERA_LIST_UID, 1, 0)==0);
    assert(worker_groups(groups, CAMERA_LIST_UID, 0, 1)==0);
    assert(worker_groups(groups, CAMERA_LIST_UID, 1, 1)==1 && groups[0]==CAMERA_JPEG_GID);
    assert(worker_groups(groups, CAMERA_ALLOCATOR_UID, 1, 0)==1 && groups[0]==CAMERA_JPEG_GID);
    assert(worker_groups(groups, CAMERA_PROVIDER_UID, 1, 0)==2 &&
           groups[0]==CAMERA_ALLOCATOR_UID && groups[1]==CAMERA_JPEG_GID);
    int provider = argc == 2, frame = argv[1][0] != '0', jpeg = argv[1][0] == '2';
    assert(!prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0));
    install_guard(provider ? CAMERA_PROVIDER_UID : CAMERA_LIST_UID, frame, jpeg);
    decision(BINDER_WRITE_READ, 1);
    decision(DMA_BUF_IOCTL_SYNC, 1);
    decision(VIDIOC_G_EXT_CTRLS, provider);
    decision(VIDIOC_S_EXT_CTRLS, provider && frame);
    decision(VIDIOC_STREAMON, provider && frame);
    decision(VIDIOC_STREAMOFF, provider && frame);
    decision(VIDIOC_S_INPUT, provider && frame);
    decision(VIDIOC_QBUF, provider && frame);
    decision(0x40087705, 0); /* ASHMEM_SET_PROT_MASK stays blocked. */
    decision(VIDIOC_QUERYCAP, provider && jpeg);
    decision(VIDIOC_TRY_FMT, provider && jpeg);
    decision(VIDIOC_LOG_STATUS, 0);
    decision(BINDER_SET_CONTEXT_MGR, 0);
    decision(_IO('H', 99), 0);
}
"""
        if platform.machine() not in ("x86_64", "aarch64"):
            self.skipTest("unsupported test architecture")
        with tempfile.TemporaryDirectory() as tmp:
            test = Path(tmp) / "policy"
            compile_fixture(test, source)
            for args in (["0"], ["1"], ["2"], ["2", "client"], ["1", "client"], ["0", "client"]):
                with self.subTest(args=args):
                    subprocess.run([test, *args], cwd=tmp, timeout=5, check=True)

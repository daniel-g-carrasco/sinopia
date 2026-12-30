"""Check the decoder probe's event IOCTL contract without a decoder device."""

from contextlib import redirect_stdout
import errno
import io
import json
import os
from pathlib import Path
import runpy
import struct
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, patch


PROBE = Path(__file__).resolve().parents[1] / "video" / "mfc-decode-test"


class DecodeProbe(unittest.TestCase):
    def setUp(self):
        self.probe = runpy.run_path(PROBE)

    def test_wrong_device_fails_before_any_ioctl(self):
        verify = self.probe["verify_node"]
        with open(os.devnull, "rb") as device, patch("fcntl.ioctl") as ioctl:
            with self.assertRaisesRegex(SystemExit, "expected /dev/video5"):
                verify(device.fileno(), "stateful")
            ioctl.assert_not_called()

    def test_node_format_is_checked_before_configuring(self):
        verify = self.probe["verify_node"]
        path = MagicMock()
        path.resolve.return_value.name = "video5"
        (path / "name").is_file.return_value = True
        (path / "name").read_text.return_value = "s5p-mfc-dec-stateful\n"
        cap = self.probe["CAP_STREAMING"] | self.probe["CAP_VIDEO_M2M_MPLANE"]

        def query(_fd, _name, _code, argument):
            argument.device_caps = cap

        with (open(os.devnull, "rb") as device, redirect_stdout(io.StringIO()),
              patch.dict(verify.__globals__, Path=Mock(side_effect=lambda item: SimpleNamespace(name="video5") if item == "/dev/video5" else path), ask=query,
                         decoder_nodes=lambda: {"stateful": ("/dev/video5", "s5p-mfc-dec-stateful")},
                         capture_formats=lambda _fd: [self.probe["NV12M"]])):
            with self.assertRaisesRegex(SystemExit, "unexpected CAPTURE formats"):
                verify(device.fileno(), "stateful")

    def test_layout_reports_dma_buf_size_and_offset_separately_from_mmap_cookie(self):
        report = self.probe["report_layout"]
        payload = [self.probe["Plane"](length=32, bytesused=26, data_offset=2)]

        def ioctl(_fd, _name, code, arg):
            if code == self.probe["G_FMT"]:
                arg.fmt.pix_mp = self.picture()
                arg.fmt.pix_mp.plane_fmt[0].sizeimage = 24
            else:
                arg.m.planes[0].m.mem_offset = 0x40000000

        with tempfile.TemporaryFile() as descriptor, patch.dict(report.__globals__, ask=ioctl):
            descriptor.truncate(32)
            decoded = []
            for memory in ("mmap", "dmabuf"):
                log = io.StringIO()
                report(log, SimpleNamespace(device=17, memory=memory),
                       self.probe["Rectangle"](width=4, height=4), 0, payload,
                       [(descriptor.fileno(),)])
                decoded.append(json.loads(log.getvalue()))
        self.assertEqual(decoded[0]["dmabuf"], decoded[1]["dmabuf"])
        self.assertEqual(decoded[0]["dmabuf"]["size"], 32)
        self.assertEqual(decoded[0]["mmap_cookie"], 0x40000000)
        self.assertIsNone(decoded[1]["mmap_cookie"])
        self.assertEqual(decoded[1]["linear_offsets_from_v4l2"], [2, 18])

    def test_reads_source_change_then_stops_on_empty_v4l2_event_queue(self):
        def ioctl(_fd, _request, event):
            if event.type != 0:
                raise AssertionError("each dequeue must start with an empty event")
            if ioctl.dequeued:
                raise OSError(errno.ENOENT, "empty event queue")
            event.type = self.probe["SOURCE_CHANGE"]
            event.data.changes = self.probe["SOURCE_CHANGE_RESOLUTION"]
            ioctl.dequeued = True

        ioctl.dequeued = False
        with patch("fcntl.ioctl", side_effect=ioctl) as call, redirect_stdout(io.StringIO()):
            self.assertEqual(list(self.probe["events"](17)), [self.probe["SOURCE_CHANGE"]])
        self.assertEqual(call.call_count, 2)
        self.assertEqual(call.call_args.args[1], self.probe["DQEVENT"])

    def test_propagates_device_error(self):
        with patch("fcntl.ioctl", side_effect=OSError(errno.EIO, "decoder error")):
            with self.assertRaises(OSError) as caught:
                list(self.probe["events"](17))
        self.assertEqual(caught.exception.errno, errno.EIO)

    def picture(self, contiguous=True):
        layout = "NV12" if contiguous else "NV12M"
        pic = self.probe["PixFormat"](width=4, height=4, pixelformat=self.probe[layout],
                                      num_planes=1 if contiguous else 2)
        pic.plane_fmt[0].bytesperline = 4
        pic.plane_fmt[1].bytesperline = 4
        return pic

    def test_extracts_luma_and_chroma_and_rejects_luma_only_payload(self):
        inside = self.probe["Rectangle"](left=2, top=2, width=2, height=2)
        plane = self.probe["Plane"]
        rows = [bytes(range(16)), bytes(range(16, 24))]
        expected = (bytes([10, 11, 14, 15]), bytes([22, 23]))
        visible = self.probe["visible_planes"]
        for contiguous in (True, False):
            with self.subTest(contiguous=contiguous):
                maps = [b"XX" + b"".join(rows)] if contiguous else [b"XX" + rows[0], rows[1]]
                used = [plane(bytesused=len(maps[0]), data_offset=2)]
                if not contiguous:
                    used.append(plane(bytesused=len(maps[1])))
                self.assertEqual(visible(self.picture(contiguous), inside, maps, used), expected)
                used[-1].bytesused -= 2
                with self.assertRaisesRegex(SystemExit, "payload is too short"):
                    visible(self.picture(contiguous), inside, maps, used)

    def test_reference_checks_chroma_even_if_luma_matches(self):
        with self.assertRaisesRegex(SystemExit, "frame 7: chroma differs"):
            self.probe["check_reference"](io.BytesIO(b"Ychroma"), b"Y", b"CHROMA", 7)

    def test_requires_exact_set_of_timestamps_in_any_order(self):
        check = self.probe["check_timestamps"]
        check([2, 0, 1], 3)
        for stamps in ([0, 0, 2], [0, 2], [0, 1, 3], [0, 1, 2, 2]):
            with self.subTest(stamps=stamps), self.assertRaisesRegex(SystemExit, "Expected 3"):
                check(stamps, 3)

    def test_rejects_truncated_ivf(self):
        header = struct.pack("<4sHH4sHHIIII", b"DKIF", 0, 32, b"VP90", 4, 4, 25, 1, 1, 0)
        frame = struct.pack("<IQ", 3, 0) + b"abc"
        self.assertEqual(self.probe["ivf_packets"](header + frame), [b"abc"])
        with self.assertRaisesRegex(SystemExit, "invalid IVF packet length"):
            self.probe["ivf_packets"](header + frame[:-1])

    def test_case_deadline_and_one_line_result(self):
        run = self.probe["run_case"]
        options = SimpleNamespace(case="two-instances", stream="dummy.h264", memory="mmap",
                                  frames_memory=None, device="/dev/unused", capture="nv12",
                                  codec="h264", reference=None, restart=None, sizes=None, deadline=3)
        with tempfile.TemporaryDirectory() as work:
            child = Path(work) / "child.py"
            options.report = str(Path(work) / "two.log")
            child.write_text(
                "import pathlib, sys, time\n"
                "pathlib.Path(sys.argv[sys.argv.index('--ready') + 1]).touch()\n"
                "peer = pathlib.Path(sys.argv[sys.argv.index('--peer') + 1])\n"
                "while not peer.exists(): time.sleep(0.01)\n"
                "print('peer opened')\n"
            )
            with patch.dict(run.__globals__, __file__=str(child)), redirect_stdout(io.StringIO()) as log:
                self.assertEqual(run(options), 0)
            self.assertEqual(log.getvalue().splitlines(),
                             [f"two-instances: PASS ([0, 0]) peer opened | peer opened; report {options.report}"])
            self.assertEqual(Path(options.report).read_text().count("peer opened"), 2)
            options.report = str(Path(work) / "timeout.log")
            child.write_text("import time\ntime.sleep(30)\n")
            options.deadline = 0.1
            with patch.dict(run.__globals__, __file__=str(child)), redirect_stdout(io.StringIO()) as log:
                self.assertEqual(run(options), 1)
            self.assertEqual(len(log.getvalue().splitlines()), 1)
            self.assertIn("timeout", log.getvalue())

    def test_mixed_node_cases_probe_and_close_in_requested_order(self):
        run = self.probe["run_case"]
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            child = folder / "child.py"
            child.write_text(
                "from pathlib import Path\nimport sys, time\n"
                "def arg(flag): return Path(sys.argv[sys.argv.index(flag) + 1])\n"
                "if '--probe-node' in sys.argv:\n"
                "    print('probe complete')\n"
                "else:\n"
                "    arg('--ready').touch()\n"
                "    while not arg('--peer').exists(): time.sleep(0.01)\n"
                "    print(time.monotonic_ns(), 'closed')\n"
                "    arg('--closed').touch()\n"
            )
            for which in ("probe", "close-first", "close-last"):
                options = SimpleNamespace(case=f"legacy-with-stateful-{which}", stream="dummy.h264",
                                          memory="mmap", frames_memory=None, device="/dev/video5",
                                          capture="nv12", codec="h264", reference=None, restart=None,
                                          sizes=None, deadline=3, report=str(folder / which))
                with (patch.dict(run.__globals__, __file__=str(child)), redirect_stdout(io.StringIO()) as log):
                    self.assertEqual(run(options), 0)
                    self.assertEqual(len(log.getvalue().splitlines()), 1)
                report = Path(options.report).read_text()
                if which == "probe":
                    self.assertIn("probe complete", report)
                else:
                    legacy, stateful = [int(line.split()[0]) for line in report.splitlines()
                                        if line.endswith(" closed")]
                    self.assertEqual(legacy > stateful, which == "close-first")

    def test_early_stop_and_second_stream_on_same_queues(self):
        source, capture = Mock(), Mock()
        source.allocate.return_value = 1
        source.maps = [[bytearray(16)]]
        source.dequeue.side_effect = [(self.probe["Buffer"](index=0), [])] * 2 + [None]
        capture.queue.return_value = 0
        capture.maps = [[bytes(range(24))]]
        last = self.probe["BUF_FLAG_LAST"]

        def result(stamp, flags=last):
            buffer = self.probe["Buffer"](index=0, flags=flags)
            buffer.timestamp.sec = stamp
            return buffer, [self.probe["Plane"](bytesused=24)]

        epipe = OSError(errno.EPIPE, "LAST consumed")
        capture.dequeue.side_effect = [result(0, 0), result(1), epipe, result(2), epipe]
        event = self.probe["SOURCE_CHANGE"]
        device_events = Mock(side_effect=[[event], [], [], []])
        initial = self.picture(), self.probe["Rectangle"](width=4, height=4)
        ask = Mock(side_effect=lambda *args: args[4][0] if len(args) == 5 else 0)
        configure = Mock(return_value=initial)
        ordered = Mock()
        ordered.attach_mock(ask, "ioctl")
        ordered.attach_mock(configure, "configure")
        ordered.attach_mock(source.queue, "feed")

        with tempfile.TemporaryDirectory() as work:
            stream = Path(work) / "stream.h264"
            stream.write_bytes(b"synthetic access unit")
            restart = Path(work) / "restart.h264"
            restart.write_bytes(b"second stream")
            args = [str(PROBE), str(stream), "--stateful", "--capture", "nv12",
                    "--early-stop", "--restart", str(restart)]
            main = self.probe["main"]
            with (patch.dict(main.__globals__, verify_node=Mock(), Queue=Mock(side_effect=[source, capture]),
                             events=device_events, ask=ask, configure_frames=configure,
                             access_units=lambda data: [data, data] if data == b"synthetic access unit"
                             else [data]),
                  patch("sys.argv", args), patch("os.open", return_value=17),
                  patch("os.close"), patch("select.poll") as poll, redirect_stdout(io.StringIO())):
                poll.return_value.poll.return_value = [(17, 1)]
                self.assertEqual(main(), 0)

        commands = [call.args[1] for call in ask.call_args_list if call.args[2] == self.probe["DECODER_CMD"]]
        self.assertEqual(commands, ["DECODER_CMD STOP before subscription", "DECODER_CMD STOP before CAPTURE", "DECODER_CMD STOP",
                                    "DECODER_CMD START after LAST",
                                    "DECODER_CMD STOP"])
        self.assertEqual(source.queue.call_args_list[1].kwargs["stamp"], 1)
        steps = [call.args[1] if call[0] == "ioctl" else call[0] for call in ordered.mock_calls]
        self.assertLess(steps.index(commands[0]), steps.index("configure"))
        self.assertLess(steps.index(commands[3]), len(steps) - 1 - steps[::-1].index("feed"))
        capture.release.assert_not_called()

    def test_chromium_reinitializes_output_before_releasing_old_capture(self):
        for mode, short in (("reinitialize", False), ("reinitialize", True), ("reset", False)):
            with self.subTest(mode=mode, short=short), tempfile.TemporaryDirectory() as work:
                source, capture, new_source, new_capture = [Mock(device=17) for _ in range(4)]
                capture.memory = new_capture.memory = "mmap"
                capture.export.return_value = new_capture.export.return_value = 24
                for output in (source, new_source):
                    output.allocate.return_value = 16
                    output.dequeue.return_value = None
                    output.maps = [[bytearray(16)] for _ in range(16)]
                for stamp, frames in enumerate((capture, new_capture)):
                    buffer = self.probe["Buffer"](index=0, flags=self.probe["BUF_FLAG_LAST"])
                    buffer.timestamp.sec = stamp
                    frames.maps = [[bytes(range(24))]]
                    frames.dequeue.side_effect = [(buffer, [self.probe["Plane"](bytesused=24)]),
                                                  OSError(errno.EPIPE, "LAST")]
                event = self.probe["SOURCE_CHANGE"]
                device_events = Mock(side_effect=[[event], [], [event], []])
                configure = Mock(return_value=(self.picture(), self.probe["Rectangle"](width=4, height=4)))
                ask = Mock(return_value=0)
                close = Mock()
                calls = Mock()
                for name, mock in (("output", source), ("capture", capture), ("new_output", new_source),
                                   ("new_capture", new_capture), ("ioctl", ask), ("close", close)):
                    calls.attach_mock(mock, name)

                stream = Path(work) / "stream.h264"
                stream.write_bytes(b"synthetic access unit")
                args = [str(PROBE), str(stream), "--stateful", "--capture", "nv12",
                        "--memory", "mmap", "--restart", str(stream), "--chromium", mode]
                if short:
                    args.append("--short-restart")
                main = self.probe["main"]
                with (patch.dict(main.__globals__, verify_node=Mock(), Queue=Mock(side_effect=[source, capture,
                                                                          new_source, new_capture]),
                                 events=device_events, ask=ask, configure_frames=configure,
                                 access_units=lambda data: [data]),
                      patch("sys.argv", args), patch("os.open", return_value=17), patch("os.close", close),
                      patch("select.poll") as poll, redirect_stdout(io.StringIO())):
                    poll.return_value.poll.return_value = [(17, 1)]
                    self.assertEqual(main(), 0)
                steps = [call.args[1] if call[0] == "ioctl" else call[0] for call in calls.mock_calls]
                if mode == "reinitialize":
                    early = ["DECODER_CMD STOP with stopped old CAPTURE"] if short else []
                    sequence = ["output.stream", "capture.stream", "new_output.probe", "output.release",
                                "S_FMT input h264", "G_FMT OUTPUT before REQBUFS", "new_output.allocate", "new_output.stream",
                                "SUBSCRIBE_EVENT after Chromium restart", "new_output.queue",
                                *early, "new_capture.probe", "capture.release"]
                    steps = steps[steps.index("capture.census") + 1:]
                else:
                    sequence = ["output.destroy", "capture.destroy", "close",
                                "new_output.probe", "S_FMT input h264", "G_FMT OUTPUT before REQBUFS", "new_output.allocate",
                                "new_output.stream", "SUBSCRIBE_EVENT after Chromium restart",
                                "new_output.queue", "new_capture.probe"]
                    steps = steps[steps.index("capture.census") + 1:]
                self.assertEqual(steps[:len(sequence)], sequence)
                self.assertEqual(steps.count("DECODER_CMD STOP"), 0 if short else 1)
                self.assertIn("DECODER_CMD START after Chromium LAST", steps)
                self.assertEqual(new_source.queue.call_args.kwargs["stamp"], 1)

    def test_change_rejects_old_capture_and_reallocates(self):
        source, capture = Mock(), Mock()
        source.allocate.return_value = 2
        source.maps = [[bytearray(16)] for _ in range(2)]
        source.dequeue.return_value = None
        capture.memory = "mmap"
        capture.maps = [[bytes(range(24))]]
        capture.queue.return_value = 0
        last = self.probe["BUF_FLAG_LAST"]
        old = self.probe["Buffer"]()
        final = self.probe["Buffer"](flags=last)
        final.timestamp.sec = 1
        plane = self.probe["Plane"](bytesused=24)
        capture.dequeue.side_effect = [(old, [plane]), None, (final, [plane]),
                                       OSError(errno.EPIPE, "LAST")]
        event = self.probe["SOURCE_CHANGE"]
        events = Mock(side_effect=[[event], [], [event], []])
        configure = Mock(side_effect=[
            (self.picture(), self.probe["Rectangle"](width=4, height=4)),
            (self.picture(), self.probe["Rectangle"](width=2, height=4)),
        ])
        ordered = Mock()
        ask = Mock(side_effect=lambda *args: args[4][0] if len(args) == 5 else 0)
        ordered.attach_mock(ask, "ioctl")
        ordered.attach_mock(configure, "configure")
        ordered.attach_mock(capture.stream, "stream")
        ordered.attach_mock(capture.release, "release")

        with tempfile.TemporaryDirectory() as work:
            stream = Path(work) / "stream.h264"
            stream.write_bytes(b"synthetic concatenated H.264")
            args = [str(PROBE), str(stream), "--stateful", "--capture", "nv12",
                    "--changes", "1", "--check-change-order", "--sizes", "4x4", "2x4"]
            main = self.probe["main"]
            with (patch.dict(main.__globals__, verify_node=Mock(), Queue=Mock(side_effect=[source, capture]),
                             events=events, ask=ask, configure_frames=configure,
                             access_units=lambda _: [b"one", b"two"]),
                  patch("sys.argv", args), patch("os.open", return_value=17),
                  patch("os.close"), patch("select.poll") as poll, redirect_stdout(io.StringIO())):
                poll.return_value.poll.return_value = [(17, 1)]
                self.assertEqual(main(), 0)

        steps = [call.args[1] if call[0] == "ioctl" else call[0] for call in ordered.mock_calls]
        self.assertEqual(steps[steps.index("G_FMT with old CAPTURE"):], [
            "G_FMT with old CAPTURE", "G_SELECTION with old CAPTURE",
            "START with old CAPTURE",
            "stream", "S_FMT with old CAPTURE allocated", "release",
            "REQBUFS before confirming new format", "G_FMT after releasing CAPTURE",
            "configure", "DECODER_CMD STOP", "stream",
        ])

    def test_reports_matching_capture_minima_and_rejects_a_mismatch(self):
        def ioctl(_fd, code, ctrl):
            if code == self.probe["G_CTRL"]:
                ctrl.value = 6
            else:
                self.assertEqual(code, self.probe["G_EXT_CTRLS"])
                self.assertEqual(ctrl.which, 0)
                self.assertEqual(ctrl.count, 1)
                self.assertEqual(ctrl.controls[0].id, self.probe["MIN_BUFFERS_FOR_CAPTURE"])
                ctrl.controls[0].data.value = ioctl.minimum

        ioctl.minimum = 6
        with patch("fcntl.ioctl", side_effect=ioctl), redirect_stdout(io.StringIO()):
            self.assertEqual(self.probe["capture_minimum"](17, extended=True), 6)
            ioctl.minimum = 7
            with self.assertRaisesRegex(SystemExit, "CAPTURE minima differ"):
                self.probe["capture_minimum"](17, extended=True)

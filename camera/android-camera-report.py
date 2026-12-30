#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Summarise camera trial logs without forwarding vendor text."""

from collections import Counter, deque
import errno
import os
import re
import runpy
import sys
import subprocess
import time
from pathlib import Path


ROLES = ("servicemanager", "allocator", "mapper", "provider", "check", "list", "frame")


SENSOR_DENIED = "sensor service lookup denied"
MANAGER_UNAVAILABLE = "IRTA sensor manager unavailable"
GYRO_REGISTERED = "empty gyro queue registered"
GYRO_CREATED = "IRTA gyro creation completed"
GYRO_ABORT = "IRTA gyro enable failed"
HAL_DELAY = "HAL response delayed"
PENDING_REQUEST = "request manager missing shutter and result"
RESULT_TIMEOUT = "capture result timed out"
CALLBACK_ERROR = "client detected callback failure"
QUERY_HINT = "supported camera query failed"

# All of these categories were present together on the device in R02.
TABLET_HINTS = (
    (r"Failed to find BOTH DMA-HEAP and ION", "no DMA heap or ION"),
    (r"CommonDeviceNode:/dev/video100:.*failed to open", "COMMON open failed"),
    (r"getSensorId:\d+\] failed to communicate kernel", "sensor query failed"),
    (r"Undefined sensor -1\b", "sensor model unavailable"),
    (r"failed to connect to tombstoned", "no system dump service"),
    (r"Failed to do cal map conversion", "calibration conversion failed"),
    (r"Unable to update metadata entry", "metadata update failed"),
    (r"Segmentation fault|SIGSEGV", "process terminated with SIGSEGV"),
)
HINTS = TABLET_HINTS + (
    (r"Opening '/dev/hwbinder' failed: Permission denied", "private HIDL Binder access denied"),
    (r"binder.*(?:No such file|could not be opened)|Unable to open driver", "Binder unavailable"),
    (r"cannot link executable|CANNOT LINK EXECUTABLE|dlopen mapper", "linker or mapper dependency failed"),
    (r"/trial/vendor/android-camera-list: Permission denied", "client execution denied"),
    (r"Failed to read /proc/sys/kernel/random/boot_id: Permission denied", "ashmem boot lookup denied"),
    (r"memfd_create.*failed|F_ADD_SEALS.*failed|no memfd support", "memfd setup failed"),
    (r"permission denied|operation not permitted", "permission denied in trial"),
    (r"caminfo", "caminfo mentioned"),
    (r"mapper V5: loaded", "mapper V5 loaded"),
    (r"camera query failed: (?:camera ID list|read camera IDs)", "camera list query failed"),
    (r"camera query failed: (?:metadata parcel|lens metadata|characteristics)", "camera metadata query failed"),
    (r"camera query failed: service unavailable", "service unavailable"),
    (r"fwk_sensor_service:s0,service_manager,find,.*\)-1", SENSOR_DENIED),
    (r"MetadataConstructor::construct\(", "static metadata in backtrace"),
    (r"m_getSupportedCameraIds got failed", QUERY_HINT),
    (r"getSec2LsiModuleInfo.*got failed", "calibration module query failed"),
    (r"getSec2LsiBuffer.*got failed", "calibration buffer query failed"),
    (r"camera query failed: (?:camera selection|camera ID|sensor orientation)", "camera selection failed"),
    (r"camera query failed: (?:open session|session binder)", "session open failed"),
    (r"camera query failed: (?:default request|flash|auto exposure)", "request settings failed"),
    (r"camera query failed: (?:configure|stream response|YUV)", "stream configuration failed"),
    (r"camera query failed: (?:allocate|native window|buffer handle)", "buffer allocation failed"),
    (r"camera query failed: (?:capture|request count)", "capture request failed"),
    (r"camera query failed: (?:result|callback|shutter)", "capture callback failed"),
    (r"camera query failed: (?:fence|lock|planes|unlock)", "buffer access failed"),
    (r"camera query failed: (?:flush|session close)", "session shutdown failed"),
    (r"camera query failed: (?:save|frame directory)", "private output failed"),
    (r"camera query failed: stop requested", "camera stop requested"),
    (r"setSec2LsiBuffer.*got failed", "calibration buffer submission failed"),
)


FRAME_STEPS = "checking|opening|settings|configuring|allocating|metering|idle|submitting|waiting|closing|reading"
PHASE_CLOCK = re.compile(rf"^phase clock ({FRAME_STEPS}|shutdown) ([0-9]{{1,18}})$", re.MULTILINE)
PHASES = re.compile(rf"^\[trial phase ({FRAME_STEPS}|shutdown)\]$", re.MULTILINE)


def hints(text):
    """Report only fixed strings from known failure classes."""
    labels = [label for pattern, label in HINTS if re.search(pattern, text, re.IGNORECASE)]
    steps = re.findall(rf"^frame step: ({FRAME_STEPS})$", text, re.MULTILINE)
    if steps:
        labels.append("last step " + steps[-1])
    return labels


FLAG_ERROR = "V4L2 buffer flagged error"
FAST_AE = "fast AE mentioned"
SKIP_PREVIEW = "preview marked for skip"
CAL_OVERRIDE = "calibration test override loaded"
PROVIDER_EVENTS = (
    (r"failed to dequeueImage.*V4L2_BUF_FLAG_ERROR", FLAG_ERROR),
    (r"failed to dequeueImage.*errno", "dequeue syscall failed"),
    (r"\b(?:sendNotifyError|NOTIFY_ERROR)\b", "error notification mentioned"),
    (r"FAILED_PARTIAL & REQ_OK -> SEND_ERROR_REQUEST", "partial failure became request error"),
    (r"GBM: Cached: .*Timeout Errors!!", "buffer manager timeout"),
    (r"GBM: Cached: .*Request Errors!!", "buffer manager request error"),
    (r"\brunFastAeStable\b(?!\+)", FAST_AE),
    (r"isSkipPreview\(1\)|skipPreview is true", SKIP_PREVIEW),
    (r"calibration dump file.*loaded for test mode", CAL_OVERRIDE),
    (r"SIGABRT|Fatal signal 6\b|abort message:", "abort"),
    (r"assertion failed", "assertion reported"),
    (r"Waiting for service 'android\.hardware\.thermal\.IThermal/default'", "waiting for thermal service"),
    (r"waitForService for android\.frameworks\.sensorservice\.ISensorManager/default: .*EX_SECURITY",
     "sensor manager access denied"),
    (r"^trial HyPer: absent$", "HyPer absent without wait"),
    (r"^trial gyro: empty queue registered$", GYRO_REGISTERED),
    (r"^trial gyro: empty queue released$", "empty gyro queue released"),
    (r"SensorListener ASensorManager is NULL", "sensor listener unavailable"),
    (r"SEN_IF failed to get instance from ASensorManager", MANAGER_UNAVAILABLE),
    (r"IRTA .*CreateGyro\[\d+\]: Done \(valid: 1,", GYRO_CREATED),
    (r"DEBUG .*name: @EarlySensorSta\s+>>>", "early sensor thread in crash report"),
    (r"libIRTA\.so .*\bCreateGyro\+", "IRTA gyro in backtrace"),
    (r"::runFastAeStable\(", "fast AE in backtrace"),
    (r"::runEarlySensorStartUp\(", "early sensor start in backtrace"),
    (r"Waiting for service 'vendor\.samsung\.hardware\.hyper\.ISehHyPer/default'", "waiting for HyPer"),
    (r"\[RequestManager\].*shutter\(unDone\).*allResult\(unDone\)", PENDING_REQUEST),
    (r"InterfaceTracer.*detected no response", HAL_DELAY),
    (r"NPU_UD_PROXY.*Fail to get version", "NPU version unavailable"),
    (r"Fail to get device model number from hw property", "ENN hardware number missing"),
    (r"Fail to find .* in pre-defined SOC list with ro\.soc\.model property", "ENN model lookup failed"),
    (r"Fail to initialize SOC info", "ENN SoC initialization failed"),
    (r"libenn_engine_lib\.so .*NpuUserDriverProxy", "ENN NPU proxy in backtrace"),
    (r"VPL_ND_Lib.*(?:open model failed|enn init failure|failed to create ENN_ENGINE)", "VPL model unavailable"),
    (r"failed to (?:get|set)Input\b|fail to .*s_input\b", "video input failed"),
    (r"fail(?:ed)? to open (?:the |video )?(?:node|device)|failed to exynos_v4l2_open", "video open failed"),
    (r"libgdc|ExynosGDC|GdcProcessor|GdcController|/dev/video15[56]", "GDC"),
    (r"CHWJpegV4L2Compressor Created: .*FD [0-9]+\b", "JPEG compressor opened"),
    (r"HwJpegEncoder .*node open: /dev/video12\b", "primary JPEG encoder opened"),
    (r"HwJpegEncoder .*node open fail: /dev/video13\b", "secondary JPEG encoder absent"),
    (r"exynos-libhwjpeg .*ailed to open /dev/video50\b", "JPEG thumbnail scaler absent"),
    (r"sw jpeg encoder process time", "JPEG software encode observed"),
    (r"mJpegEncoder->create.*fail|encoder.setJpegFormat.*fail", "JPEG encoder failed"),
    (r"(?:HwJpegEncoder .*node open fail|exynos-libhwjpeg .*ailed to open)[^/]*"
     r"/dev/video12\b", "primary JPEG encoder unavailable"),
    (r"libgdc155 .*Failed to exynos_v4l2_open", "GDC0 open failed"),
    (r"libgdc155 .*video fd\([0-9]+\) is opened", "GDC0 opened"),
    (r"GdcProcessor .*mLibGdc create failed", "GDC processor creation failed"),
    (r"Starting Thread \[GdcProcessor\]", "GDC processor started"),
    (r"InternalMcscCALLBACK[0-9]+ owner", "internal MCSC callback buffer"),
    (r"ServiceCALLBACK[0-9]+ owner", "service callback buffer"),
    (r"exynos_v4l2_|VIDIOC_|v4l2 ioctl", "V4L2"),
    (r"configure.?streams?|stream.?configuration", "stream configuration"),
    (r"not supported|unsupported|invalid (?:argument|stream|format|size)", "invalid or unsupported setting"),
    (r"failed to (?:allocate|map)|out of memory|gralloc|dma.?heap", "buffer or heap"),
    (r"failed to (?:create|init)|init\(\) is failed", "initialization failed"),
    (r"error|failed|failure", "error"),
)


# Match only the reason given by the runtime. An unrelated heap or GDC
# message nearby must never determine the abort class.
ABORT_MESSAGE = re.compile(r"(?:Abort message:\s*|libc\+\+abi:?\s+(?=terminating\b))(.*)", re.I)
ABORT_CLASSES = (
    (r"runtime_error:\s*Wrong flow\b", "C++ runtime error (Wrong flow)"),
    (r"bad_alloc|out of memory", "out of memory"),
    (r"uncaught exception|terminating with uncaught", "uncaught exception"),
    (r"FORTIFY|Scudo ERROR|stack corruption", "runtime memory check"),
    (r"\[CreateGyro\] g_gyroLibHandle->Enable\(\) failed", GYRO_ABORT),
    (r"assert(?:ion)?\b", "assertion"),
    (r"gralloc|dma.?heap|GraphicBuffer", "graphics allocation"),
    (r"ExynosGDC|GdcProcessor|GdcController", "GDC"),
    (r"exynos_v4l2_|VIDIOC_", "V4L2"),
)


def abort_class(line):
    if match := ABORT_MESSAGE.search(line):
        reason = match[1]
        for pattern, label in ABORT_CLASSES:
            if re.search(pattern, reason, re.I):
                return label
        return "unclassified"
    return None


def provider_window(text):
    # Boundaries are appended by the client to the existing logdw output.
    # Preserve the order of the first observation of each class per phase.
    chunks = PHASES.split(text)
    patterns = [(re.compile(pattern, re.I), label) for pattern, label in PROVIDER_EVENTS + HINTS]
    for phase, body in zip(chunks[1::2], chunks[2::2]):
        seen = set()
        for line in body.splitlines():
            if reason := abort_class(line):
                label = "abort class: " + reason
                if label not in seen:
                    seen.add(label)
                    yield f"during {phase}: {label}"
            for pattern, label in patterns:
                if label not in seen and pattern.search(line):
                    seen.add(label)
                    yield f"during {phase}: {label}"
        if not seen and phase in ("opening", "configuring", "shutdown"):
            yield f"during {phase}: no matching log event"


def binder_code(line):
    match = re.fullmatch(r"(open session|stream support|result queue|capture request|configure streams|flush|session close) "
                         r"(prepare|transport|header|exception|service)=(-?[0-9]{1,10})", line)
    if match and -(1 << 31) <= int(match[3]) < 1 << 31:
        return f"{match[1]} {match[2]}={int(match[3])}"
    return None


# Strict boundary between private client stderr and exported reports.
CALLBACK_EVENTS = {
    "HAL device error", "HAL request error", "HAL result error", "HAL output error",
    "unknown HAL error", "HAL buffer error", "unknown buffer status",
    "shutter accepted", "output accepted", "result without output", "managed buffer supplied",
    "notification parcel rejected", "error parcel rejected", "shutter rejected",
    "event count rejected", "result parcel rejected", "result trailer rejected",
    "output not supplied", "output frame rejected", "output stream rejected", "output buffer ID rejected",
    "output handle rejected", "output parcel rejected", "result frame rejected", "return count rejected",
    "release fence rejected", "output trailer or duplicate rejected", "buffer request rejected",
    "buffer reply failed", "unused buffer returned",
}


# Only transaction-local numbers from the one-shot client. No Binder
# handles, native handle values, shutter timestamps or arbitrary suffixes.
CALLBACK_DATA = re.compile(
    r"callback data: (?:(?:shutter|metadata) frame=-?[0-9]{1,10}|"
    r"error frame=-?[0-9]{1,10} stream=-?[0-9]{1,10} code=-?[0-9]{1,10}|"
    r"request stream=-?[0-9]{1,10} count=-?[0-9]{1,10} expected=[0-9]{1,19}|"
    r"(?:output|return) frame=-?[0-9]{1,10} stream=-?[0-9]{1,10} expected=[0-9]{1,19} "
    r"received=-?[0-9]{1,19} status=-?[0-9]{1,10} handle=(?:empty|present))")


JPEG_UNIFORM = "frame rejected: zero JPEG luma variance"
JPEG_FAILURES = {ValueError: "JPEG layout or decoded size rejected",
                 OSError: "JPEG file or decoder unavailable",
                 subprocess.SubprocessError: "JPEG decoder failed"}


# Only these client labels and the validated summary are copied to run.txt.
JPEG_ROTATION = re.compile(r"JPEG rotation requested=(0|90|180|270)")
CAPTURE_LABEL = re.compile(
    rf"{JPEG_ROTATION.pattern}|"
    r"video (?:target fps=[1-9][0-9]?\.\.[1-9][0-9]?|complete frames=[0-9]{1,4} size=[0-9]{1,4}x[0-9]{1,4})|"
    r"video pipeline_max=[0-9]{1,3} max_buffers=[0-9]{1,9} depth=[0-9]{1,3}|"
    r"video requested=[0-9]{1,4} emitted=[0-9]{1,4} missing=[0-9]{1,4}|"
    r"camera query failed: video (?:command|clock|profile|fps|row|depth|pipe)|"
    r"session complete count=[0-9]|session end (?:stop|idle|deadline)|"
    r"camera query failed: (?:lock JPEG|unlock JPEG|frame directory|save frame)|"
    r"metering: (?:focus missed|limit reached), capturing|"
    r"result queue: ready|metering: converged|metering frame=[1-9][0-9]? AE=(?:-1|[0-6]) AF=(?:-1|[0-6])|"
    r"camera query failed: (?:preview (?:callback|fence) timeout|fence timeout or error|session command interrupted|"
    r"result queue|focus (?:unsupported|control|settings|requires direct buffers)|"
    r"JPEG (?:unsupported|payload|rotation|thumbnail)|stream combination unsupported|burst timestamp|result count)|"
    rf"{JPEG_UNIFORM}|" + "|".join(JPEG_FAILURES.values()) + "|"
    r"JPEG payload saved|"
    r"camera query failed: (?:lock metering|metering layout)|request EV steps=-?[0-9]{1,10}|"
    r"camera query failed: (?:EV steps unavailable|processing mode unavailable|EV setting|camera controls)|"
    r"request template: (?:PREVIEW|STILL_CAPTURE)|"
    r"request (?:noise reduction|edge|intent)=(?:[0-9]|[1-9][0-9]|1[0-9]{2}|2[0-4][0-9]|25[0-5])|"
    r"frame rejected: zero luma variance, all planes zero=(?:yes|no)")


def client_hints(role, text):
    yield from hints(text)
    if role == "provider":
        yield from provider_window(text)
    if role == "frame":
        previous = None
        # Only the local client emits these lines. Never include a Binder message.
        for line in text.splitlines():
            if marker := PHASE_CLOCK.fullmatch(line):
                now = int(marker[2])
                if previous and 0 <= now - previous[1] < 1_000_000_000:
                    yield f"elapsed {previous[0]}: {(now - previous[1]) // 1000} ms"
                previous = marker[1], now
                yield "client phase: " + marker[1]
            elif line == "camera query failed: result timeout":
                yield RESULT_TIMEOUT
            elif line in ("camera query failed: callback error", "camera query failed: callback shutdown error"):
                yield CALLBACK_ERROR
            elif JPEG_SIZE.fullmatch(line):
                yield "JPEG payload saved"
            elif CAPTURE_LABEL.fullmatch(line) or CALLBACK_DATA.fullmatch(line):
                yield line
            elif line.startswith("callback: ") and line.removeprefix("callback: ") in CALLBACK_EVENTS:
                yield line
            elif line.startswith("binder failure: "):
                if code := binder_code(line.removeprefix("binder failure: ")):
                    yield code
            elif re.fullmatch(r"selected camera: (?:front|rear) id=[0-9]{1,5} orientation=(?:0|90|180|270)|"
                              r"full size default mode: YUV=(?:yes|no) BLOB=(?:yes|no)|"
                              r"buffer route: (?:direct|managed)|stream combination: (?:yes|no|unknown)|stream method: configureStreams(?:V2)?|"
                              r"session peer: (?:dead|not known dead)|session command: (?:configure streams|flush|session close) OK|"
                              r"advertised YUV_420_888 output: [1-9][0-9]{0,3}x[1-9][0-9]{0,3}", line):
                yield line


def camera_output(text):
    """Accept only local numeric camera IDs, fixed metadata and dimensions."""
    rows = text.splitlines()
    if not rows or not re.fullmatch(r"cameras: (?:[0-9]|[12][0-9]|3[012])", rows[0]):
        return []
    count = int(rows[0].split()[-1])
    if len(rows) != count + 1:
        return []
    if any(not re.fullmatch(r"(front|rear|external): [1-9][0-9]{0,9}x[1-9][0-9]{0,9}"
                            r"(?: id=[0-9]{1,5} orientation=(?:0|90|180|270) logical=(?:yes|no))?", line)
           for line in rows[1:]):
        return []
    return rows


def sensor_angle(text, selection):
    side, _, wanted = selection.partition(":")
    matches = []
    for row in camera_output(text)[1:]:
        fields = row.split()
        if len(fields) == 5 and fields[0] == side + ":" and (not wanted or fields[2] == "id=" + wanted):
            matches.append(int(fields[3].partition("=")[2]))
    if len(matches) != 1 or side not in ("front", "rear"):
        raise ValueError("missing or ambiguous camera orientation")
    return matches[0]


def read_log(path):
    if not path.is_file():
        return ""
    # No followed symlinks or special files are needed for this report.
    if path.is_symlink():
        return ""
    with path.open(encoding="utf-8", errors="replace") as log:
        return log.read(2 * 1024 * 1024)


def stage_lines(output, services):
    registrations = {f"registered: {service}" for service in services}
    for line in output.splitlines():
        if line in registrations or re.fullmatch(
            r"(?:allocator|provider|mapper): exit=[0-9]{1,3}|"
            r"camera property ro\.(?:hardware|soc\.model): (?:matched|empty|mismatch)|"
            r"(?:allocator|provider): (?:gone|signalled) before wait, status=[0-9]{1,3}|camera workers stopped: (?:yes|no)|"
            r"(?:allocator|provider): (?:registration timed out|check execution failed)|camera stop requested", line
        ):
            yield line


OFFSET = "2f98"
FAULT_SIGNAL = "signal 11 (SIGSEGV)"
FAULT = f"SIGSEGV SEGV_MAPERR at 0x{OFFSET}"
STACK = {
    "common-enoent": r"CommonDeviceNode:/dev/video100:.*failed to open.*errno\(2 ",
    "sensor-query": r"getSensorId:139\] failed to communicate kernel",
    "rear-missing": r"sensorPosition \(0\) -> sensorId \(-1\)",
    "front-missing": r"sensorPosition \(1\) -> sensorId \(-1\)",
    "undefined-model": r"onCreateBaseSensorAttribute:278\] Undefined sensor -1\b",
    "signal": rf"{re.escape(FAULT_SIGNAL)}, code 1 \(SEGV_MAPERR\), fault addr (?:-+|0x0*{OFFSET})(?:\s|$)",
    "metadata-entry": r"libcamera_metadata\.so \(add_camera_metadata_entry\+",
    "metadata-constructor": r"camera\.s5e8855\.so \(MetadataConstructor::construct\(",
}


def trace_checks(events, observed):
    """Match the ordered R02 observations. The opens are on a worker thread."""
    starts, loads, opens, signals, dumps = [], [], [], [], []
    for index, (task, event) in enumerate(events):
        if event == "execve provider OK":
            starts.append((index, task))
        elif event == "openat /vendor/lib64/hw/camera.s5e8855.so OK":
            loads.append((index, task))
        elif event.startswith("openat /dev/video"):
            opens.append((index, task, event))
        elif event.startswith("SIG") and (event != "SIGTERM" or (starts and task == starts[0][1])):
            signals.append((index, task, event))
        elif event.startswith("connect /dev/socket/tombstoned_crash "):
            dumps.append((index, task, event))

    start, main = starts[0] if starts else (-1, None)
    fault = signals[0][0] if signals else -1
    return {
        **{"hint-" + label: label in observed for _, label in TABLET_HINTS},
        "log-supported-query": QUERY_HINT in observed,
        "provider-exec": len(starts) == 1,
        "provider-hal": any(task == main and opens and start < index < opens[0][0]
                            for index, task in loads),
        "missing-nodes": (len(opens) == 2 and opens[0][1] == opens[1][1] != main
                          and start < opens[0][0] < opens[1][0] < fault
                          and opens[0][2] == "openat /dev/video100 ENOENT"
                          and opens[1][2] == "openat /dev/video101 ENOENT"),
        # The tablet delivered the same signal again after the dump attempt.
        "provider-fault": (len(signals) == 2 and
                           all(task == main and event == FAULT for _, task, event in signals)),
        "dump-after-fault": (len(dumps) == 1 and len(signals) == 2
                             and dumps[0][1:] == (main, "connect /dev/socket/tombstoned_crash ENOENT")
                             and fault < dumps[0][0] < signals[-1][0]),
    }


def device_free_checks(directory, output, provider, services, status):
    """Keep the supervisor gates common to both sources of fault evidence."""
    lines = output.splitlines()
    checks = {
        "stage": directory.name == "camera-services" and status == 1,
        "isolation": "camera root isolation: OK" in lines,
        "workers-alive": "camera services: check device-free result" in lines,
        "no-stop": not (directory / "control/stop").exists(),
        "sequence": list(stage_lines(output, services)) == [
            f"registered: {services[0]}", "mapper: exit=0", "provider: exit=139"],
    }
    checks.update({f"log-{name}": bool(re.search(pattern, provider)) for name, pattern in STACK.items()})
    checks["no-conflicting-log"] = not re.search(
        r"sensorPosition \([01]\) -> sensorId \((?!-1\))|"
        r"CommonDeviceNode:/dev/video100:.*failed to open.*errno\((?!2 )", provider
    ) and all(re.search(STACK["signal"], line) for line in provider.splitlines()
              if "fault addr " in line and "signal " in line)
    traced = (directory / "strace").exists()
    checks["trace-present"] = traced
    # A recorded trace is authoritative. Never ignore a different address,
    # task or signal just because some earlier log text looks familiar.
    if traced:
        # Even a short fatal-signal line can contradict the trace before
        # the crash reporter prints the full address and stack.
        checks["no-conflicting-log"] &= all(
            signal == FAULT_SIGNAL for signal in re.findall(r"\bsignal \d+ \(SIG[A-Z]+\)", provider)
        )
        checks.update(trace_checks(trace_events(directory), hints(provider)))
    return checks


def device_free_stop(checks):
    if not checks["trace-present"]:
        return all(value for name, value in checks.items() if name != "trace-present")

    # The asynchronous log can lose any positive observation. Keep all
    # supervisor and trace gates, including the independent conflict veto.
    return all(value for name, value in checks.items() if not name.startswith(("log-", "hint-")))


def workers_stopped(output):
    return "camera workers stopped: yes" in output.splitlines()


def report(directory, services, status):
    output = read_log(directory / "output")
    for line in stage_lines(output, services):
        print(line)
    clients = directory / "clients"
    for role in ROLES:
        text = read_log(clients / f"{role}.log")
        for hint in client_hints(role, text):
            print(f"{role}: {hint}")
        if (role == "provider" and status == 1 and directory.name == "camera-services"
                and device_free_stop(device_free_checks(directory, output, text, services, status))):
            print("camera-services: expected stop without COMMON, provider not registered")
            status = 0
    if directory.name == "camera-frame" and not workers_stopped(output):
        print("camera workers: shutdown unconfirmed")
        status = status or 1
    rows = camera_output(read_log(clients / "cameras"))
    if directory.name == "camera-list" and status == 0:
        if (not rows or not all(" id=" in line for line in rows[1:]) or
                not {"front", "rear"}.issubset(line.partition(":")[0] for line in rows[1:])):
            print("camera list incomplete")
            return 1
    if rows:
        print(*rows, sep="\n")
    return status


# Only fixed path names and syscall outcomes may leave the private logs.
PATHS = re.compile(
    r"/dev/(?:__properties__|binder|vndbinder|hwbinder|ion|dma_heap/(?:system|camera|camerapool)(?:-uncached)?|dmabuf_container|"
    r"caminfo(?:_sec2lsi)?|video[0-9]{1,3}|socket/(?:logdw|property_service|tombstoned_crash))|"
    r"/dev/(?:vertex1[01]|jsqz|g2d|m2m1shot_scaler0|m2m1shot_jpeg)|"
    r"/vendor/etc/enn/custom_mode_config\.json|"
    r"/sys/(?:kernel/sec_mm/mem_boost_mode|class/camera/(?:rear/ssrm_camera_info|ois/ois_gain_rear[34]?)|"
    r"module/gdc/parameters/driver_version|class/power_supply/battery/capacity)|"
    r"/vendor/(?:lib64/libsec2lsi_conversion\.so|firmware/icc_profile\.bin)|"
    r"/efs/FactoryApp/camera_ois_gyro_cal|/data/vendor/camera/(?:test_cal|cal_data_(?:front|rear)[1-4])\.bin|"
    r"/(?:odm|vendor)/lib64/hw/|/vendor/lib64/libIRTA\.so|"
    r"/bootstrap-apex/apex-info-list\.xml|/trial/camera-control/stop|"
    r"/sys/(?:class/udc|kernel/mm/transparent_hugepage/enabled)|"
    r"/vendor/lib64/(?:hw/camera\.(?:unihal\.default|s5e8855)|unihal_(?:main|scenario))\.so|"
    r"/system/bin/(?:init|servicemanager|service|sh|awk|find|readlink|ls|printf|getprop|setprop)"
)
SIGNAL = re.compile(r"--- (SIG(?:SEGV|ABRT|BUS|ILL|SYS|FPE|KILL|TERM|TRAP))\b")


# Unknown names stay private even when the directory class is useful.
PATH_CLASSES = ("/data/vendor/camera", "/data/vendor", "/data", "/mnt", "/dev/dma_heap",
                "/dev/socket", "/dev", "/sys", "/proc", "/vendor", "/efs", "/apex",
                "/odm", "/trial/vendor-libs")


def trace_event(line):
    if match := SIGNAL.match(line):
        if match[1] == "SIGSEGV" and ("si_code=SEGV_MAPERR, si_addr=0x" + OFFSET + "}") in line:
            return FAULT
        if match[1] == "SIGABRT" and (code := re.search(r"\bsi_code=(SI_QUEUE|SI_TKILL)\b", line)):
            return f"SIGABRT {code[1]}"
        return match[1]
    if not (call := re.match(r"(execve|openat|newfstatat|faccessat|connect|ioctl|memfd_create|fcntl)\(", line)):
        return None
    if call[1] == "ioctl":
        # With raw=ioctl strace prints the request number without the pointed-to data.
        request = re.match(r"ioctl\([^,]+,\s*(0x[0-9a-f]{1,8}|VIDIOC_G_(?:EXT_CTRLS|CTRL))\b", line)
        detail = request[1] if request else "[other]"
        if re.match(r"ioctl\((?:-1|0x(?:ffffffff){1,2}),", line):
            detail += " [invalid fd]"
    elif call[1] == "memfd_create":
        detail = "[anonymous]"
    elif call[1] == "fcntl":
        seal = re.match(r"fcntl\([^,]+,\s*(F_(?:ADD|GET)_SEALS)\b", line)
        if not seal:
            return None
        detail = seal[1]
    elif (path := re.search(r'"([^"]+)"', line)):
        if path[1] == os.environ.get("CAMERA_PROVIDER"):
            detail = "provider"
        elif path[1] == os.environ.get("CAMERA_ALLOCATOR"):
            detail = "allocator"
        elif path[1] == "/trial/android-camera-exec":
            detail = "launcher"
        elif path[1] == "/trial/vendor/android-camera-list":
            detail = "client"
        elif PATHS.fullmatch(path[1]):
            detail = path[1]
        elif path[1] == "/dev/__properties__/u:object_r:soc_prop:s0":
            detail = "/dev/__properties__/[soc]"
        elif path[1].startswith("/dev/__properties__/"):
            detail = "/dev/__properties__/[area]"
        elif path[1] == "/proc/sys/kernel/random/boot_id":
            detail = "[boot-id-file]"
        elif path[1].startswith("/dev/ashmem"):
            detail = "[ashmem]"
        else:
            detail = next((base + "/[other]" for base in PATH_CLASSES if path[1].startswith(base + "/")),
                          "[other]")
    else:
        detail = "[other]"
    error = re.search(r"= -1 (E[A-Z0-9]+)\b", line)
    if error and error[1] in errno.errorcode.values():
        result = error[1]
    elif call[1] == "fcntl" and re.search(r"\)\s+= (?:0x)?[0-9a-f]+\b", line):
        # strace may annotate F_GET_SEALS after the numeric return value.
        result = "OK"
    else:
        result = "OK" if re.search(r"= (?:0x)?[0-9a-f]+$", line) else "unknown"
    return f"{call[1]} {detail} {result}"


def thread_links(lines):
    # A worker can run before strace prints its parent's resumed clone.
    # Native arm64 clone takes flags first. Keep only CLONE_THREAD edges.
    children = {}
    for pid, line in lines:
        if not line.startswith(("clone(", "clone3(")):
            continue
        flags = re.match(r"clone\((0x[0-9a-f]+),", line)
        if "CLONE_THREAD" not in line and not (flags and int(flags[1], 16) & 0x10000):
            continue
        if child := re.search(r"= (0x[0-9a-f]+|[1-9][0-9]*)$", line):
            children.setdefault(pid, set()).add(str(int(child[1], 0)))
    return children


def trace_events(directory, providers=None):
    shared = Path(__file__).resolve().parents[1] / "modem/android-radio-report.py"
    trace_calls = runpy.run_path(str(shared))["trace_calls"]
    path = directory / "strace"
    children = thread_links(trace_calls(path, live=False)) if providers is not None else {}
    for pid, line in trace_calls(path, live=False):
        if event := trace_event(line):
            if providers is not None and event.startswith("execve ") and event.endswith(" OK"):
                providers.discard(pid)
                if event == "execve provider OK":
                    todo = [pid]
                    while todo:
                        parent = todo.pop()
                        providers.add(parent)
                        todo.extend(children.get(parent, set()) - providers)
            yield pid, event


# arm64 V4L2 requests. STREAMON alone cannot establish delivery.
STREAM_CALLS = {"0x40045612": "STREAMON", "0xc058560f": "QBUF",
                "0xc0585611": "DQBUF", "0x40045613": "STREAMOFF"}


def count_stream(counts, call, result):
    counts[call, result if result in ("OK", "unknown") else "error"] += 1
    # Trace order across all queues. Raw ioctl arguments do not identify
    # which queue owns a DQBUF, or whether the driver flagged its buffer.
    if call == "STREAMON" and result == "OK":
        if not counts["active"]:
            counts["cycle"] += 1
        counts["active"] += 1
    cycle = counts["cycle"]
    if call == "STREAMOFF" and result == "OK":
        counts["active"] = max(0, counts["active"] - 1)
    if result == "OK":
        counts[cycle, call] += 1
    elif call == "DQBUF" and result == "EINVAL":
        counts[cycle, "after" if counts[cycle, "STREAMOFF"] else "before"] += 1


def stream_summary(counts, window, reports):
    yield "trace window: " + window
    yield f"missing calibration opens: {counts['calibration']}"
    yield f"other missing camera data opens: {counts['other']}"
    for call in STREAM_CALLS.values():
        yield (f"{call}: OK={counts[call, 'OK']} error={counts[call, 'error']} "
               f"unknown={counts[call, 'unknown']}")
    for cycle in range(counts["cycle"] + 1):
        if cycle or any(counts[cycle, key] for key in (*STREAM_CALLS.values(), "before", "after")):
            totals = " ".join(f"{key}={counts[cycle, key]}" for key in STREAM_CALLS.values())
            yield (f"cycle {cycle} OK: {totals} DQBUF EINVAL before/after first STREAMOFF="
                   f"{counts[cycle, 'before']}/{counts[cycle, 'after']}")
    # Asynchronous logs use the entire stage, independently of syscall order.
    for label in (SENSOR_DENIED, MANAGER_UNAVAILABLE, GYRO_REGISTERED, GYRO_CREATED,
                  "abort class: " + GYRO_ABORT, HAL_DELAY, PENDING_REQUEST, RESULT_TIMEOUT, CALLBACK_ERROR,
                  "calibration conversion failed", CAL_OVERRIDE, "stream combination: yes",
                  "session command: configure streams OK", FLAG_ERROR, FAST_AE, SKIP_PREVIEW):
        yield f"stage log: {label}: " + ("seen" if label in reports else "not observed")

    for key in DRIVER_PATTERNS:
        yield f"stage driver: {key}: " + ("seen" if key in reports else "not observed")


# Android 15 camera_metadata_tags.h. Keep unrecognized public enum numbers.
PROCESSING = "OFF FAST HIGH_QUALITY"
MODES = {
    "tonemap": "CONTRAST_CURVE FAST HIGH_QUALITY GAMMA_VALUE PRESET_CURVE",
    "hardware": "LIMITED FULL LEGACY LEVEL_3 EXTERNAL",
    "capabilities": ("BACKWARD_COMPATIBLE MANUAL_SENSOR MANUAL_POST_PROCESSING RAW PRIVATE_REPROCESSING "
                     "READ_SENSOR_SETTINGS BURST_CAPTURE YUV_REPROCESSING DEPTH_OUTPUT "
                     "CONSTRAINED_HIGH_SPEED_VIDEO MOTION_TRACKING LOGICAL_MULTI_CAMERA MONOCHROME "
                     "SECURE_IMAGE_DATA SYSTEM_CAMERA OFFLINE_PROCESSING ULTRA_HIGH_RESOLUTION_SENSOR "
                     "REMOSAIC_REPROCESSING DYNAMIC_RANGE_TEN_BIT STREAM_USE_CASE COLOR_SPACE_PROFILES"),
    "noise": PROCESSING + " MINIMAL ZERO_SHUTTER_LAG",
    "edge": PROCESSING + " ZERO_SHUTTER_LAG",
    "hot_pixel": PROCESSING,
    "shading": PROCESSING,
    "AE": ("OFF ON ON_AUTO_FLASH ON_ALWAYS_FLASH ON_AUTO_FLASH_REDEYE ON_EXTERNAL_FLASH "
           "ON_LOW_LIGHT_BOOST_BRIGHTNESS_PRIORITY"),
    "AF": "OFF AUTO MACRO CONTINUOUS_VIDEO CONTINUOUS_PICTURE EDOF",
    "AWB": "OFF AUTO INCANDESCENT FLUORESCENT WARM_FLUORESCENT DAYLIGHT CLOUDY_DAYLIGHT TWILIGHT SHADE",
    "scene": ("DISABLED FACE_PRIORITY ACTION PORTRAIT LANDSCAPE NIGHT NIGHT_PORTRAIT THEATRE BEACH "
              "SNOW SUNSET STEADYPHOTO FIREWORKS SPORTS PARTY CANDLELIGHT BARCODE HIGH_SPEED_VIDEO HDR "
              "FACE_PRIORITY_LOW_LIGHT"),
}
DYNAMIC_RANGE = {1 << i: name for i, name in enumerate((
    "STANDARD HLG10 HDR10 HDR10_PLUS DOLBY_VISION_10B_HDR_REF DOLBY_VISION_10B_HDR_REF_PO "
    "DOLBY_VISION_10B_HDR_OEM DOLBY_VISION_10B_HDR_OEM_PO DOLBY_VISION_8B_HDR_REF "
    "DOLBY_VISION_8B_HDR_REF_PO DOLBY_VISION_8B_HDR_OEM DOLBY_VISION_8B_HDR_OEM_PO").split())}
FORMATS = {32: "RAW_SENSOR", 33: "BLOB/JPEG", 34: "IMPLEMENTATION_DEFINED", 35: "YUV_420_888",
           36: "RAW_OPAQUE", 37: "RAW10", 38: "RAW12", 54: "YCBCR_P010", 17: "NV21",
           0x32315659: "YV12", 0x20203859: "Y8"}
# Exact section names returned by AYH3 getVendorTags. Never forward a tag name or value.
VENDOR_SECTIONS = {"samsung.android." + name for name in (
    "colorCorrection control depth edge internal.control jpeg lens lens.info logicalMultiCamera "
    "request scaler sensor sensor.info statistics statistics.info unihal uniplugin.mask").split()}


def quality_report(text):
    """Only numeric static properties of local cameras and the provider schema."""
    cameras, sections = {}, set()
    vendor = "unavailable"
    camera = None
    dng = "color1 color2 forward1 forward2 calibration1 calibration2 black_level white_level".split()
    for line in text.splitlines():
        if not line.startswith("quality "):
            continue
        key, _, value = line[8:].partition(" ")
        if key == "camera":
            camera = None
            if re.fullmatch(r"[0-9]{1,5} (?:front|rear|external)", value):
                camera = cameras.setdefault(value, {"outputs": {}})
        elif key == "section" and value in VENDOR_SECTIONS:
            sections.add(value)
        elif key == "vendor_total" and re.fullmatch(r"[0-9]{1,5}", value):
            vendor = int(value)
        elif camera is None:
            continue
        elif key in MODES and re.fullmatch(r"[0-9]{1,3}(?: [0-9]{1,3}){0,255}", value):
            labels = MODES[key].split()
            modes = [int(x) for x in value.split()]
            if max(modes) <= 255:
                camera[key] = " ".join(labels[x] if x < len(labels) else str(x) for x in modes)
        elif key == "pipeline_depth" and re.fullmatch(r"[1-9][0-9]{0,2}", value) and int(value) <= 255:
            camera[key] = int(value)
        elif key == "fps" and re.fullmatch(r"[1-9][0-9]{0,2} [1-9][0-9]{0,2}", value):
            low, high = map(int, value.split())
            if low <= high:
                camera.setdefault("fps", []).append(f"{low}..{high}")
        elif key == "EV_steps" and re.fullmatch(r"-?[0-9]{1,10} [0-9]{1,10}", value):
            low, high = map(int, value.split())
            if -(2**31) <= low <= 0 <= high < 2**31:
                camera[key] = f"{low}..{high}"
        elif key == "EV_step" and re.fullmatch(r"[1-9][0-9]{0,9} [1-9][0-9]{0,9}", value):
            numerator, denominator = map(int, value.split())
            if max(numerator, denominator) < 2**31:
                camera[key] = f"{numerator}/{denominator}"
        elif key == "dynamic_range" and re.fullmatch(r"[0-9]{1,4}", value) and int(value) in DYNAMIC_RANGE:
            camera.setdefault(key, set()).add(int(value))
        elif key in dng and value in ("yes", "no"):
            camera[key] = value
        elif key == "vendor_static" and re.fullmatch(r"[0-9]{1,5}", value):
            camera[key] = int(value)
        elif key in ("ISO", "exposure_ns") and re.fullmatch(r"[0-9]{1,19} [0-9]{1,19}", value):
            lo, hi = map(int, value.split())
            if 0 < lo <= hi <= (2**31 - 1 if key == "ISO" else 2**63 - 1):
                camera[key] = f"{lo}..{hi}"
        elif key == "output" and re.fullmatch(r"(?:default|maximum) [0-9]{1,10}(?: [1-9][0-9]{0,4}){2}", value):
            mode, code, width, height = value.split()
            camera["outputs"].setdefault((mode, int(code)), []).append(f"{width}x{height}")
    for name, camera in cameras.items():
        yield f"camera id={name}"
        yield "fps=" + (" ".join(camera.get("fps", ())) or "unavailable")
        profiles = sorted(camera.get("dynamic_range", ()))
        yield "dynamic_range=" + (" ".join(DYNAMIC_RANGE[x] for x in profiles) or "unavailable")
        for key in (*MODES, "pipeline_depth", "EV_steps", "EV_step", "ISO", "exposure_ns", *dng, "vendor_static"):
            yield f"{key}={camera.get(key, 'unavailable')}"
        for (mode, code), sizes in sorted(camera["outputs"].items()):
            yield f"output {mode} {code} {FORMATS.get(code, 'OTHER')} " + " ".join(sizes)
    yield f"provider vendor_total={vendor}"
    for section in sorted(sections):
        yield "section " + section


# Only final capture records from the private client. A missing value is -1.
RESULT_LIMITS = {
    "frame": 99, "exposure_ns": 10**10, "ISO": 1_000_000, "duration_ns": 10**10,
    "AE": 6, "AF": 6, "AWB": 3, "NR": 4, "edge": 3, "timestamp_ns": 2**63 - 1,
}
RESULT_ROW = re.compile("capture result: " + " ".join(
    rf"{key}=(-1|[0-9]{{1,19}})" for key in RESULT_LIMITS)
    + r"(?: EV_steps=(?P<EV_steps>-?[0-9]{1,10}))?(?: meter_AE=(?P<meter_AE>-1|[0-6]) meter_AF=(?P<meter_AF>-1|[0-6]))?"
    + r"(?: clip_ppm=(?P<clip_ppm>[0-9]{1,7}) chosen_steps=(?P<chosen_steps>-?[0-9]{1,2}))?")


def capture_results(text):
    previous = None
    for line in text.splitlines():
        match = RESULT_ROW.fullmatch(line)
        if not match:
            continue
        row = dict(zip(RESULT_LIMITS, map(int, match.groups()[:len(RESULT_LIMITS)])))
        if (row["frame"] <= 0 or any(value > RESULT_LIMITS[key] for key, value in row.items())
                or previous and row["frame"] != previous["frame"] + 1):
            continue
        extras = {key: int(value) for key, value in match.groupdict().items() if value is not None}
        if not -(2**31) <= extras.get("EV_steps", 0) < 2**31:
            continue
        if extras.get("clip_ppm", 0) > 1000000 or not -20 <= extras.get("chosen_steps", 0) <= 0:
            continue
        row.update(extras)
        if previous and previous["timestamp_ns"] > 0:
            interval = row["timestamp_ns"] - previous["timestamp_ns"]
            if interval > 0:
                row["delta_ns"] = interval
                row["fps"] = f"{1_000_000_000 / interval:.3f}"
        yield " ".join(f"{key}={value}" for key, value in row.items())
        previous = row


def diagnostics(directory, destination, services, status, frame_dir=None):
    def save(name, lines):
        with (destination / name).open("x", encoding="utf-8") as file:
            for line in lines:
                print(line, file=file)

    output = read_log(directory / "output")
    save("stage.txt", [f"{directory.name} guest exit={status}", *stage_lines(output, services)])
    save("output.txt", (line for line in output.splitlines() if line in {
        "camera root isolation: OK", "properties: round trip OK", "Found 1 services:",
        "persistent property: private tmpfs write OK", "init ready: late-init, runtime, i18n, linkerconfig",
        "init exited before ready", "init timed out before ready", "manager missing from service list",
    }))
    save("services.txt", (line for line in read_log(directory / "services").splitlines()
                          if re.fullmatch(r"Found [0-9]{1,3} services:", line)))
    kernel = hints(read_log(directory / "kmsg"))
    save("kmsg.txt", kernel)
    reports = set(kernel)
    if directory.name == "camera-frame":
        save("result.txt", capture_results(read_log(directory / "clients/frame.log")))
    if directory.name == "camera-list":
        save("quality.txt", quality_report(read_log(directory / "clients/list.log")))
    if directory.name in ("camera-list", "camera-frame"):
        driver = [line for line in read_log(directory / "driver").splitlines() if driver_label(line)]
        save("driver.txt", driver)
        reports.update(line.split(": ", 1)[1].split("=")[0] for line in driver if line.startswith("driver count: "))
    for role in ROLES:
        log = directory / "clients" / f"{role}.log"
        if log.is_file():
            labels = list(client_hints(role, read_log(log)))
            if (role == "frame" and directory.name == "camera-frame" and status == 0 and frame_dir
                    and workers_stopped(output)):
                if metrics := frame_metrics(log, frame_dir):
                    labels.extend(metrics.splitlines())
            if role == "frame" and status:
                failure = read_log(directory / "jpeg-measurement").strip()
                if failure in JPEG_FAILURES.values() or (status == 42 and failure == JPEG_UNIFORM):
                    labels.append(failure)
            save(f"client-{role}.log", labels)
            if role in ("provider", "frame"):
                reports.update(line.partition(": ")[2] if line.startswith("during ") else line for line in labels)

    if directory.name == "camera-services":
        checks = device_free_checks(directory, output, read_log(directory / "clients/provider.log"),
                                    services, status)
        save("device-free.txt", (f"{name}: {int(value)}" for name, value in checks.items()))

    recent = deque(maxlen=50)
    before = []
    workers = {}
    providers = set()
    last_failed = {}
    last_call = {}
    # A provider thread may signal before a separate allocator crash.
    # Keep the first signal per task, excluding crash reporter retries.
    aborts = {}
    stream = Counter()
    with (destination / "trace-filtered.txt").open("x", encoding="utf-8") as filtered:
        for pid, event in trace_events(directory, providers):
            worker = workers.setdefault(pid, len(workers) + 1)
            role = " provider" if pid in providers else ""
            entry = f"task {worker}{role} {event}"
            print(entry, file=filtered)
            recent.append(entry)
            if directory.name == "camera-frame" and pid not in aborts:
                if not aborts and event.startswith("ioctl "):
                    parts = event.split()
                    if call := STREAM_CALLS.get(parts[1]):
                        count_stream(stream, call, parts[-1])
                if not aborts and event.startswith("openat /data/vendor/camera/") and event.endswith(" ENOENT"):
                    stream["other" if "[other]" in event else "calibration"] += 1
                if event.startswith("SIGABRT"):
                    aborts[pid] = (entry, "last call: " + last_call.get(pid, "none observed"),
                                   "last failure: " + last_failed.get(pid, "none observed"))
                elif not event.startswith("SIG"):
                    if event.startswith("execve ") and event.endswith(" OK"):
                        last_failed.pop(pid, None)
                    last_call[pid] = event
                    if event.rsplit(" ", 1)[-1] in errno.errorcode.values():
                        last_failed[pid] = event
            if event.startswith("SIG") and event not in {"SIGTERM", "SIGKILL"} and not before:
                before = list(recent)
    save("trace-before-signal.txt", before or recent)
    if directory.name == "camera-frame":
        window = "before first SIGABRT" if aborts else "whole trace" if workers else "no events"
        save("stream.txt", stream_summary(stream, window, reports))
    if aborts:
        save("abort.txt", (line for block in aborts.values() for line in block))


# Guest /dev/kmsg is a private FIFO. Read host driver events separately.
DRIVER = re.compile(r"fimc[-_ ]?is|pablo|exynos-is|is_sensor|is_module|is_resource|"
                    r"\[is[ :\]]|ov13a10|hi1337|dw9808|csis|cstat|mcsc|byrp|rgbp|"
                    r"mcfp|yuvp|icpu|is_vendor|is_sec_|camif|camera|sensor_(?:cis|gpio)", re.I)
WARNING = "driver: warning or failure"
DRIVER_EVENTS = {
    WARNING: r"\[(?:ERR|WRN)\]|warn|fail|error|timeout|timed out|panic|sudden|fstop|(?<!de)fault|invalid",
    "driver: calibration": r"cal.data|crc|sec2lsi|rom|eeprom|otp",
    "driver: firmware": r"firmware|setfile|icpu",
    "driver: power": r"runtime_|power|gpio|mclk|regulator",
    "driver: sensor open": r"sensor.open|open.sensor",
    "driver: sensor close": r"sensor.close|close.sensor",
    "driver: stream start": r"stream.?on|front.start|back.start",
    "driver: stream stop": r"stream.?off|front.stop|back.stop",
    "driver: buffer": r"dma|qbuf|buffer|iommu",
}
# Keep the driver's order for power transitions. A ROM request alone
# does not imply a successful GPIO sequence or an active sensor stream.
DRIVER_STEPS = {
    "driver: ROM power on requested": r"\bis_sec_rom_power_on: Sensor position",
    "driver: ROM power off requested": r"\bis_sec_rom_power_off: Sensor position",
    "driver: GDC open requested": r"\bgdc open refcnt =",
    "driver: GDC last close requested": r"\bgdc close refcnt = 1\b",
    "driver: GDC still running": r"\bgdc is still running\b",
    "driver: sensor power down error": r"is_sensor_(?:gpio|iclk|mclk)_off is fail",
}
for leader in ("0", "1"):
    for operation in ("open", "close", "runtime_suspend", "runtime_resume"):
        DRIVER_STEPS[f"driver: SS{leader} {operation} returned zero"] = (
            rf"\[SS{leader}:D\] is_sensor_{operation}\(\):0\b")
    for scenario, kind in (("4", "ROM"), ("0", "normal")):
        for gpio, action in (("0", "on"), ("1", "off")):
            DRIVER_STEPS[f"driver: P{leader} {kind} pins {action} completed"] = (
                rf"\[P{leader}:S{scenario}:GS{gpio}\]: pin_ctrl end\b")

# Attribute warnings only from the same kernel record, never adjacent lines.
WARNING_REASONS = {
    "sensor completion": r"\b(?:NDONE|CANCEL)\(",
    "module missing": r"module.*(?:is not found|not found)|could not find sensor id",
    "calibration read": r"failed to read cal data|cal.data.*fail|crc.*fail",
    "stream stop": DRIVER_EVENTS["driver: stream stop"] + r"|sudden|fstop|__is_sensor_stop",
    "stream start": DRIVER_EVENTS["driver: stream start"] + r"|waiting first pixel",
    "timeout": r"timeout|timed out",
    "buffer": DRIVER_EVENTS["driver: buffer"],
    "memory fault": r"sysmmu|iommu.*fault|page fault",
    "panic": r"panic",
    "firmware": DRIVER_EVENTS["driver: firmware"],
    "power": DRIVER_EVENTS["driver: power"],
}
SEVERITY = "driver warning: kernel severity"
KEYWORD = "driver warning: message match"
UNKNOWN_WARNING = "driver warning: unclassified"
DRIVER_LABELS = set(DRIVER_EVENTS) | set(DRIVER_STEPS) | {
    "driver warning: " + key for key in WARNING_REASONS
} | {
    SEVERITY, KEYWORD, UNKNOWN_WARNING,
    "driver: unavailable", "driver: no matching event", "driver: other camera event", "driver: incomplete window",
}


# Keep only short, bounded camera fields, never a kernel prefix, clock,
# address or free-form reason. Reuse these schemas at the copy boundary.
GROUP = r"\[G:(?:SS[0-8]|PDP[0-3]|CSTAT[0-3]|BYRP|RGBP|YUVP|MCS|MCFP|LME)\]\[F[0-9]{1,5}\]"
CSI_FRAME = r"\[VC[0-3]\]\[F[0-9]{1,5}\]"
CSI_ERROR = (r" Occurred the CSIS_ERR_(?:ID|CRC|ECC|WRONG_CFG|OVERFLOW_VC|LOST_FE_VC|LOST_FS_VC|SOT_VC|"
             r"INVALID_CODE_HS|SOT_SYNC_HS|DESKEW_OVER|SKEW|MAL_CRC|[VH]RESOL_MISMATCH|CRC_CPHY|"
             r"DMA_(?:OTF_OVERLAP_VC|DMAFIFO_FULL|ABORT_DONE|FRAME_DROP_VC|LASTDATA_ERROR|LASTADDR_ERROR|"
             r"FSTART_IN_FLUSH_VC|C2COM_LOST_FLUSH_VC))\b")
DRIVER_DETAILS = {
    "NDONE": GROUP + r"\[ERR\] NDONE\([0-9]{1,2}, E[0-9A-F]{1,2}\)",
    "CANCEL": GROUP + r"\[ERR\] CANCEL\(i[0-9]{1,2}\)\(R[0-9]{1,2}, P[0-9]{1,2}, C[0-9]{1,2}\)",
    "CSI invalid VC0": r"\[VC0\] invalid data format \([0-9A-F]{2,4}\)",
    "CSI invalid auxiliary": r"\[VC[1-3]\] invalid data format \([0-9A-F]{2,4}\)",
    "CSI link error": r"\[LINK\]" + CSI_FRAME + CSI_ERROR,
    "CSI DMA error": r"\[WDMA[0-9]\]" + CSI_FRAME + CSI_ERROR,
    "DQBUF failure": r"failure in dqbuf video op: -[0-9]{1,3}\b",
}
DRIVER_COUNTS = {
    "CSI unclassified error": r"Occurred the CSIS_ERR_",
    "waiting first pixel": r"waiting first pixel",
    "group stop": r"cancel by (?:group standby|[fg]stop[123])",
    "shot rejected": r"(?:shot_callback|is_itf_grp_shot|asyncshot) (?:is )?fail",
    "queue stopped": r"pablo_video_dqbuf.*queue\([^)]*\) is not streaming",
    "buffers at stop": r"streamoff: queued buffer is not empty",
    "module absent": r"module\([0-9]+\) is not found, position",
    "calibration read failed": r"failed to read cal data",
    "ICPU ready": r"ICPU.*Firmware ready",
    "ICPU boot failure": r"ICPU.*(?:Core|Firmware) boot fail|failed to (?:is_hw_icpu_open|open icpu_adt)",
    "ICPU message failure": r"failed to send_msg_|ICPU.*Fail to send message",
    "ICPU WFI reached": r"wait ICPU_CPU_WFI_STATUS for [0-9]+ ms",
    "ICPU WFI timeout": r"wait ICPU_CPU_WFI_STATUS timeout",
    "CRTA open failure": r"failed to open (?:sc|laf)_bufmgr|failed to is_hw_crta_buf_put",
    "CRTA LAF inactive at close": r"crta_bufmgr_LAF is not open",
    "CRTA CSC inactive at close": r"crta_bufmgr_CSC is not open",
    "PDP default IQ": r"PDP[0-3].*iq_set is NOT configured",
    "PDP notifier cleanup": r"is_hw_pdp_close.*flush remaining notifiers",
    "MCSC interrupt clear": r"hw_mcsc_clear_interrupt",
    "MCFP interrupt clear": r"MCFP.*clear interrupt",
}
DRIVER_PATTERNS = {key: re.compile(pattern) for key, pattern in (DRIVER_DETAILS | DRIVER_COUNTS).items()}
DRIVER_LABELS.update("driver event: " + key for key in DRIVER_COUNTS)
DRIVER_LABELS.update("client phase: " + key for key in FRAME_STEPS.split("|") + ["shutdown"])


def driver_label(line):
    if line in DRIVER_LABELS:
        return True
    if line.startswith("driver count: "):
        key, _, value = line.removeprefix("driver count: ").partition("=")
        return key in DRIVER_PATTERNS and re.fullmatch(r"[1-9][0-9]{0,5}", value) is not None
    if line.startswith("driver event: "):
        return any(DRIVER_PATTERNS[key].fullmatch(line.removeprefix("driver event: ")) for key in DRIVER_DETAILS)
    return False


def driver_categories(records, start, client=""):
    # kmsg and the client use the boot's monotonic clock. Phase boundaries
    # are approximate, especially for messages queued on another CPU.
    phases = deque(sorted((int(t), name) for name, t in PHASE_CLOCK.findall(client) if int(t) >= start))
    counts = Counter()
    labels = set()
    steps = []
    for record in records:
        header, _, message = record.partition(b";")
        fields = header.split(b",")
        if len(fields) < 3 or not fields[2].isdigit() or int(fields[2]) < start:
            continue
        while phases and phases[0][0] <= int(fields[2]):
            steps.append("client phase: " + phases.popleft()[1])
        line = message.decode(errors="replace").split("\n", 1)[0]
        if any(key in line for key in ("is_sec_rom_power_", "is_sensor_", "pin_ctrl end", "gdc ")):
            steps.extend(label for label, pattern in DRIVER_STEPS.items() if re.search(pattern, line))
        event = False
        for key, pattern in DRIVER_PATTERNS.items():
            if match := pattern.search(line):
                counts[key] += 1
                steps.append("driver event: " + (match[0] if key in DRIVER_DETAILS else key))
                event = True
                break
        if event or DRIVER.search(line):
            # The function name contains "timeout" even on a successful WFI.
            line = line.replace("__wait_wfi_state_timeout", "")
            matches = {label for label, pattern in DRIVER_EVENTS.items() if re.search(pattern, line, re.I)}
            if WARNING in matches:
                labels.add(KEYWORD)
            if fields[0].isdigit() and int(fields[0]) % 8 <= 4:
                labels.add(SEVERITY)
                matches.add(WARNING)
            if WARNING in matches:
                reasons = {"driver warning: " + name for name, pattern in WARNING_REASONS.items()
                           if re.search(pattern, line, re.I)}
                labels.update(reasons or {UNKNOWN_WARNING})
            labels.update(matches or {"driver: other camera event"})
    if not labels and not any(step.startswith("driver") for step in steps):
        labels.add("driver: no matching event")
    steps.extend("client phase: " + name for _, name in phases)
    return sorted(labels) + [f"driver count: {key}={counts[key]}" for key in sorted(counts)] + steps


def kernel_events(start, client):
    def records(fd):
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            try:
                line = os.read(fd, 16384)
            except BlockingIOError:
                return
            if not line:
                return
            yield line
        raise TimeoutError

    try:
        fd = os.open("/dev/kmsg", os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            yield from driver_categories(records(fd), start, client)
        finally:
            os.close(fd)
    except TimeoutError:
        yield "driver: incomplete window"
    except OSError:
        yield "driver: unavailable"


I420_SUMMARY = re.compile(
    r"I420 ([1-9][0-9]{0,3})x([1-9][0-9]{0,3}) stride=([1-9][0-9]{0,4}) "
    r"bytes=([1-9][0-9]{0,7}) mean=([0-9]{1,3}\.[0-9]{3}) "
    r"variance=([0-9]{1,5}\.[0-9]{3})")


JPEG_SIZE = re.compile(r"JPEG ([1-9][0-9]{0,3})x([1-9][0-9]{0,3}) bytes=([1-9][0-9]{0,7})")
JPEG_SUMMARY = re.compile(JPEG_SIZE.pattern + r" mean=[0-9]{1,3}\.[0-9]{3} variance=[0-9]{1,5}\.[0-9]{3}")


def frame_metrics(summary, directory, *, decode=False):
    lines = read_log(summary).splitlines()
    summaries = [row for row in lines if row.startswith(("I420 ", "JPEG "))
                 and not JPEG_ROTATION.fullmatch(row)]
    selection = read_log(summary.parent.parent / "selection") if summary.parent.name == "clients" else ""
    count = int(selection[0]) if re.match(r"[1248][0-3]/", selection) else 1
    live = bool(re.match(r"1[0-3]/live/", selection))
    if live and "/live/video/" in selection:
        completed = [match for row in lines if (match := re.fullmatch(
            r"video complete frames=(\d{1,4}) size=(\d{1,4})x(\d{1,4})", row))]
        if len(completed) != 1 or summaries:
            return None
        # Video goes to the supervisor through a FIFO. It validates the
        # exact size of every packet and the final counts independently.
        return completed[0][0]
    if live:
        completed = [int(m[1]) for row in lines if (m := re.fullmatch(r"session complete count=([0-9])", row))]
        if len(completed) != 1:
            return None
        count = completed[0]
    if len(summaries) != count or (selection and len(list(capture_results("\n".join(lines)))) != count):
        return None
    if directory.is_symlink() or directory.stat().st_mode & 0o777 != 0o700:
        return None
    if not count:
        return "session complete count=0"
    line = summaries[0]
    if JPEG_SIZE.fullmatch(line):
        if not live and count != 1:
            return None
        rotation = [int(m[1]) for row in lines if (m := JPEG_ROTATION.fullmatch(row))]
        if selection and len(rotation) != 1:
            return None
        measurement = summary.parent.parent / "jpeg-measurement"
        saved = []
        for index, row in enumerate(summaries, 1):
            jpeg = JPEG_SIZE.fullmatch(row)
            if not jpeg:
                return None
            if decode:
                helper = runpy.run_path(str(Path(__file__).with_name("android-camera-png.py")))
                path = directory / (f"frame-{index:02}.jpg" if live else "frame.jpg")
                try:
                    mean, variance = helper["jpeg_metrics"](path, *map(int, jpeg.groups()),
                                                           rotation=rotation[0] if rotation else 0)
                    result = f"{row} mean={mean:.3f} variance={variance:.3f}" if variance else JPEG_UNIFORM
                except tuple(JPEG_FAILURES) as error:
                    result = next(label for cls, label in JPEG_FAILURES.items() if isinstance(error, cls))
                if result in JPEG_FAILURES.values() or result == JPEG_UNIFORM:
                    with measurement.open("x") as file:
                        print(result, file=file)
                    if result == JPEG_UNIFORM:
                        print(result)
                        sys.exit(42)
                    sys.exit(result)
                saved.append(result)
        if decode:
            with measurement.open("x") as file:
                print(*saved, sep="\n", file=file)
        saved = read_log(measurement).splitlines()
        if len(saved) != count or any(not JPEG_SUMMARY.fullmatch(metric) or not metric.startswith(row + " ")
                                      for metric, row in zip(saved, summaries)):
            return None
        return "\n".join(saved)
    for index, row in enumerate(summaries, 1):
        name = "frame.i420" if count == 1 and not live else f"frame-{index:02}.i420"
        if not valid_yuv(row, directory / name):
            return None
    return "\n".join(summaries)


def valid_yuv(line, frame):
    match = I420_SUMMARY.fullmatch(line)
    if not match:
        return False
    width, height, stride, size = map(int, match.groups()[:4])
    if (width % 2 or height % 2 or stride < width or size != width * height * 3 // 2 or
            float(match[5]) > 255 or float(match[6]) > 16256.25 or
            frame.is_symlink() or not frame.is_file() or frame.stat().st_mode & 0o777 != 0o600 or
            frame.stat().st_size != size):
        return False
    return True


if __name__ == "__main__":
    if sys.argv[1:] == ["--kernel-start"]:
        print(time.monotonic_ns() // 1000)
    elif len(sys.argv) in (4, 5) and sys.argv[1] == "--angle":
        selection = sys.argv[3]
        angle = sensor_angle(read_log(Path(sys.argv[2])), selection)
        if len(sys.argv) == 5:
            helper = runpy.run_path(str(Path(__file__).with_name("android-camera-png.py")))
            angle = helper["rotation"](selection.partition(":")[0], angle, sys.argv[4])
        print(angle)
    elif len(sys.argv) == 3 and sys.argv[1] == "--kernel":
        stamp = Path(sys.argv[2])
        for category in kernel_events(int(read_log(stamp)), read_log(stamp.parent / "clients/frame.log")):
            print(category)
    elif len(sys.argv) == 4 and sys.argv[1] == "--frame":
        metrics = frame_metrics(Path(sys.argv[2]), Path(sys.argv[3]), decode=True)
        if not metrics:
            sys.exit(1)
        print(metrics)
    elif len(sys.argv) == 3 and sys.argv[1] == "--codes":
        for line in read_log(Path(sys.argv[2])).splitlines():
            if code := binder_code(line):
                print(f"frame: {code}")
            elif CAPTURE_LABEL.fullmatch(line) or I420_SUMMARY.fullmatch(line) or JPEG_SUMMARY.fullmatch(line):
                print(f"frame: {line}")
    elif len(sys.argv) == 4 and sys.argv[1] == "--log" and sys.argv[2] in ROLES:
        for hint in client_hints(sys.argv[2], read_log(Path(sys.argv[3]))):
            print(f"{sys.argv[2]}: {hint}")
    elif len(sys.argv) in (7, 8) and sys.argv[1] == "--diag":
        frame_dir = Path(sys.argv[7]) if len(sys.argv) == 8 else None
        diagnostics(Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4:6], int(sys.argv[6]), frame_dir)
    elif len(sys.argv) in (4, 5):
        sys.exit(report(Path(sys.argv[1]), sys.argv[2:4], int(sys.argv[4]) if len(sys.argv) == 5 else 0))
    else:
        sys.exit("expected DIRECTORY ALLOCATOR PROVIDER [STATUS], --diag, --codes or --log")

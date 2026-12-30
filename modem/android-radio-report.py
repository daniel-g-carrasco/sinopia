# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify the NV image read and report private Android trial results."""

from collections import Counter, OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
import errno
import fcntl
import hashlib
import mmap
import select
import os
import re
import signal
import stat
import struct
import sys
import threading
import time

# Keep the original text, including Android's priority and component prefix.
# A labelled identifier can be alphanumeric, quoted or shorter than an IMEI.
identity_key = (
    r"(?<![\w.-])(?:[\w.-]+[._-])?"
    r"(?:serial(?:[._ -]?(?:no|num(?:ber)?|id))?|imei(?:[._ -]?[12])?|meid|imsi|iccid|eid|"
    r"(?:android|device)[._ -]?id|ssid|mac(?:[._ -]?(?:addr(?:ess)?))?|bd[._ -]?addr|"
    r"(?:wifi|bluetooth)[._ -]?(?:mac|addr(?:ess)?))\b"
)
value = r"""(?P<value>'[^']*'|"[^"]*"|[^\s,;)\]}>]+)"""
labelled = re.compile(r"(?P<label>" + identity_key + r"""['"]?\s*(?:[:=]|\bto\b|\bis\b)\s*)""" + value,
                      re.IGNORECASE)
new_value = re.compile(r"(?P<label>\bwith new value\s+)" + value, re.IGNORECASE)
numeric = re.compile(r"(?<!\d)[0-9]{14,16}(?!\d)")
mac = re.compile(
    r"(?<![0-9a-f])(?:(?:[0-9a-f]{2}:){5}[0-9a-f]{2}|"
    r"(?:[0-9a-f]{2}-){5}[0-9a-f]{2}|(?:[0-9a-f]{4}\.){2}[0-9a-f]{4})(?![0-9a-f])",
    re.IGNORECASE,
)
uuid = re.compile(r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b", re.IGNORECASE)
control = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")

def hide_value(match):
    original = match["value"]
    quote = original[0] if original.startswith(("'", '"')) else ""
    return f"{match['label']}{quote}[redacted]{quote}"

def redact(line):
    line = control.sub("", line.rstrip("\r\n"))
    line, count = labelled.subn(hide_value, line)
    if count and "with new value" in line:
        line = new_value.sub(hide_value, line)
    for pattern in (numeric, mac, uuid):
        line = pattern.sub("[redacted]", line)
    return line

fault_record = re.compile(
    r"SINOPIA_FAULT sig=(0x[0-9a-f]+) address=(0x[0-9a-f]+|unavailable) pc=(0x[0-9a-f]+) lr=(0x[0-9a-f]+)"
)
map_record = re.compile(
    r"([0-9a-f]+)-([0-9a-f]+)\s+\S+\s+([0-9a-f]+)\s+\S+\s+\d+\s*(.*)"
)


def signal_name(number):
    try:
        return signal.Signals(number).name
    except ValueError:
        return f"signal {number}"


def format_address(address, mappings):
    if not address:
        return "unavailable"
    # AArch64 link registers can include address tags or authentication bits.
    for candidate in (address, address & ((1 << 56) - 1), address & ((1 << 48) - 1)):
        for start, end, offset, name in mappings:
            if start <= candidate < end:
                module = redact(Path(name).name or "[anonymous]")
                return f"{address:#x} ({module}+{candidate - start + offset:#x})"
    return f"{address:#x} (no module)"


def format_fault(record, mappings):
    number, address, pc, lr = record
    fault_address = f"{address:#x}" if address is not None else "unavailable"
    return (f"crash {signal_name(number)} fault={fault_address} "
            f"PC={format_address(pc, mappings)} LR={format_address(lr, mappings)}")


def read_log(path):
    record = None
    mappings = []
    try:
        with path.open(encoding="utf-8", errors="replace") as stream:
            for raw in stream:
                line = raw.rstrip("\r\n")
                if match := fault_record.fullmatch(line):
                    if record:
                        yield True, format_fault(record, mappings)
                    record = tuple(int(field, 16) if field != "unavailable" else None for field in match.groups())
                    mappings = []
                elif record:
                    if line == "SINOPIA_MAPS_END":
                        yield True, format_fault(record, mappings)
                        record = None
                    elif match := map_record.fullmatch(line):
                        start, end, offset, name = match.groups()
                        mappings.append((int(start, 16), int(end, 16), int(offset, 16), name))
                else:
                    yield False, redact(line)
    except FileNotFoundError:
        return
    if record:
        yield True, format_fault(record, mappings)


def trace_calls(path, *, strict=False, live=True):
    for pid, line, _, _ in trace_records(path, strict=strict, live=live):
        yield pid, line


def micros(stamp):
    seconds, fraction = stamp.split(".")
    return int(seconds) * 1_000_000 + int(fraction.ljust(6, "0"))


def trace_records(path, *, strict=False, live=True):
    pending = {}
    prefix = re.compile(r"(?:\[pid\s+(\d+)\]|(\d+))\s+(.*)")
    timestamp = re.compile(r"(\d+\.\d{1,6})\s+")
    duration = re.compile(r"\s+<(\d+\.\d{1,6})>$")
    resumed = re.compile(r"<\.\.\. (\w+) resumed>\s*(.*)")
    try:
        stream = path.open("rb")
    except FileNotFoundError:
        return
    with stream:
        # A kept radio trial can still be writing this file. Read a snapshot.
        remaining = stream.seek(0, 2)
        stream.seek(0)
        while remaining:
            raw = stream.readline(remaining)
            if not raw:
                break
            remaining -= len(raw)
            # A live trace may be in the middle of its last line.
            if live and not raw.endswith(b"\n"):
                break
            parsed = prefix.fullmatch(raw.decode(errors="replace").rstrip())
            if not parsed:
                if strict:
                    yield "", "invalid trace line", None, None
                continue
            pid, line = parsed[1] or parsed[2], parsed[3]
            start = elapsed = None
            if match := timestamp.match(line):
                start = micros(match[1])
                line = line[match.end():]
            if match := duration.search(line):
                elapsed = micros(match[1])
                line = line[:match.start()]
            if strict and pid in pending and not resumed.match(line):
                yield "", "missing syscall completion", None, None
            if line.endswith("<unfinished ...>"):
                pending[pid] = line.removesuffix("<unfinished ...>").rstrip(), start
                continue
            if match := resumed.match(line):
                initial, start = pending.pop(pid, ("", None))
                if not initial.startswith(f"{match[1]}("):
                    if strict:
                        yield "", "missing syscall entry", None, None
                    continue
                line = initial + match[2]
            if not live and line.startswith("+++"):
                pending.pop(pid, None)
            if strict and requested.match(line) and any("/dev/mbin0" in part for part, _ in pending.values()):
                yield "", "pending mbin0 operation", None, None
            end = start + elapsed if start is not None and elapsed is not None else None
            yield pid, line, start, end
        if not strict and live:
            for pid, (line, start) in pending.items():
                yield pid, line + " <incomplete>", start, None


def trace_report(path):
    call_name = re.compile(r"(\w+)\(")
    executed = re.compile(r'^execve\("(/(?:system|vendor|trial|apex)/[^"]+)".*\)\s+=\s+0$')
    child_pid = re.compile(r"\)\s+=\s+([1-9]\d*)$")
    killed = re.compile(r"\+\+\+ killed by (SIG\w+)")
    delivered = re.compile(r"--- (SIG\w+) .*si_addr=(0x[0-9a-f]+|NULL)")
    rejected = re.compile(r"= -1 (ENOENT|EACCES|EPERM)\b")
    quoted = re.compile(r'"([^"]+)"')
    trivial = {
        "read", "write", "readv", "writev", "pread64", "pwrite64", "close",
        "mmap", "mprotect", "munmap", "madvise", "brk", "futex", "clock_gettime",
        "nanosleep", "clock_nanosleep", "getpid", "gettid", "rt_sigreturn",
        "rt_sigprocmask", "rt_sigaction", "sched_yield",
    }

    workers, history, failures, addresses = {}, {}, {}, {}
    for pid, line in trace_calls(path):
        if match := executed.match(line):
            workers[pid] = Path(match[1]).name
        if pid in workers:
            if match := delivered.match(line):
                addresses.setdefault(pid, {})[match[1]] = match[2]
            if match := killed.match(line):
                address = addresses.get(pid, {}).get(match[1])
                title = f"strace {redact(workers[pid])} pid={pid} {match[1]}"
                print(title + (f" fault={address}" if address else ""))
                print("  last 30 non-trivial calls:")
                for entry in history.get(pid, []):
                    print(f"    {entry}")
                print("  distinct ENOENT/EACCES/EPERM:")
                for entry in failures.get(pid, {}):
                    print(f"    {entry}")
            if match := call_name.match(line):
                name = match[1]
                error = rejected.search(line)
                if error or name not in trivial:
                    history.setdefault(pid, deque(maxlen=30)).append(redact(line)[:1000])
                if error:
                    path_arg = quoted.search(line)
                    detail = f'{name} {error[1]}' + (f' "{path_arg[1]}"' if path_arg else "")
                    failures.setdefault(pid, {})[redact(detail)[:1000]] = None
                if name in {"clone", "clone3", "fork", "vfork"} and (child := child_pid.search(line)):
                    workers.setdefault(child[1], workers[pid])
        if line.startswith("+++"):
            for tracked in (workers, history, failures, addresses):
                tracked.pop(pid, None)


# With strace -y, the descriptor path is resolved from the tracee's
# mount namespace. Numeric thread ids here are from the tracer's namespace.
image_fd = r"\d+</dev/mbin0>"
opened_image = re.compile(
    r'openat\(AT_FDCWD(?:</>)?,\s*"/dev/mbin0",\s*O_RDONLY\)\s*=\s*(' + image_fd + r')'
)
read_image = re.compile(r'read\((' + image_fd + r'),\s*""(?:\.\.\.)?,\s*(\d+)\)\s*=\s*(-?\d+)')
closed_image = re.compile(r'close\((' + image_fd + r')\)\s*=\s*0')
ril_write = re.compile(r'writev?\(2</trial/clients/rild\.log>,.*\)\s*=\s*[1-9]\d*$')
ril_exec = re.compile(r'execve\("/vendor/bin/hw/rild",.*\)\s*=\s*0$')
requested = re.compile(r'openat\([^,]+,\s*"/trial/report/nv-request",.*O_CREAT.*\)\s*=\s*\d+')
verified = "AYH3 NV read verified"
incomplete = "request missing from trace"


def nv_trace(path):
    # The IPM thread can exit before the property is sampled. Identify it
    # from its own logged write after exec, not from a live /proc entry or
    # the return value of clone (a PID inside the guest).
    leader = reader = descriptor = None
    writers = set()
    phase = 0
    state_opened = False
    reader_exited = False
    for tid, line in trace_calls(path, strict=True):
        if not tid:
            return line
        if reader_exited and tid == reader:
            return "reader id reused"
        if requested.match(line):
            if not leader or not reader:
                return "missing rild exec or mbin0 open"
            if phase != 3:
                return "incomplete mbin0 sequence"
            if not state_opened:
                return "missing subsequent NV state open"
            return verified
        if ril_exec.fullmatch(line):
            if leader or reader:
                return "ambiguous rild exec"
            leader = tid
        elif leader and tid != reader and ril_write.fullmatch(line):
            writers.add(tid)
        elif line.startswith(("+++", "execve(")):
            writers.discard(tid)
            if tid == leader:
                return "rild exited or changed"
            if tid == reader:
                if phase != 3 or line != "+++ exited with 0 +++":
                    return "unexpected reader exit"
                reader_exited = True
        elif line.startswith("openat(") and '"/dev/mbin0"' in line:
            if reader or not leader:
                return "unexpected or repeated mbin0 open"
            if tid not in writers:
                return "reader not identified as rild"
            match = opened_image.fullmatch(line)
            if not match:
                return "failed or unconfirmed read-only mbin0 open"
            reader, descriptor = tid, match[1]
            phase = 1
        elif tid == reader and phase in (1, 2):
            if phase == 1:
                match = read_image.fullmatch(line)
                if not match or match.groups() != (descriptor, "4096", "4096"):
                    return "expected one complete 4096-byte read"
            else:
                match = closed_image.fullmatch(line)
                if not match or match[1] != descriptor:
                    return "expected successful close after read"
            phase += 1
        elif tid == reader and phase == 3 and re.fullmatch(
                r'openat\([^,]+,\s*"/mnt/vendor/efs/\.nv_state",\s*O_RDONLY\)\s*=\s*\d+</mnt/vendor/efs/\.nv_state>', line):
            state_opened = True
        elif "</dev/mbin0>" in line:
            return "other operation on mbin0"
    return incomplete


def verify_nv(path, digest):
    # The trace sink can still be flushing the request. Never accept a
    # prefix without the marker following the successful property query.
    deadline = time.monotonic() + 3
    trace = path / "strace"
    while True:
        result = nv_trace(trace)
        if result != incomplete or time.monotonic() >= deadline:
            break
        time.sleep(0.1)
    if result != verified:
        return result
    with (path / "media/radio.bin").open("rb") as binary:
        table = binary.read(4096)
        checksum = hashlib.sha256(table)
        for block in iter(lambda: binary.read(1024 * 1024), b""):
            checksum.update(block)
    if checksum.hexdigest() != digest or len(table) != 4096:
        return "RAM image mismatch"
    # Same 32-byte records and fields used by Nv::InitNvOffset in AYH3.
    entry = struct.Struct("<12sI4xI8x")
    if (entry.unpack_from(table, 4 * entry.size) != (b"NV".ljust(12, b"\0"), 0, 0x100000)
            or entry.unpack_from(table, 5 * entry.size) != (b"OFFSET".ljust(12, b"\0"), 0x80000, 0x80000)
            or any(table[15 * entry.size:16 * entry.size])):
        return "AYH3 NV table mismatch"
    return verified


def file_lines(path):
    try:
        with path.open(encoding="utf-8", errors="replace") as stream:
            for line in stream:
                yield line.rstrip("\r\n")
    except FileNotFoundError:
        return


def radio_messages(path):
    allowed = re.compile(
        r"radio supervisor capabilities confined; seccomp active|"
        r"user namespace caps: CHOWN SYS_ADMIN SYS_CHROOT; seccomp active|"
        r"camera root isolation: OK|camera supervisor capabilities confined; seccomp active|"
        r"init ready: late-init, runtime, i18n, linkerconfig|properties: round trip OK|"
        r"persistent property: private tmpfs write OK|Found [1-9][0-9]{0,2} services:|"
        r"radio identity, sockets, Bionic properties and logging: OK|"
        r"radio Bionic socket and library mappings: OK|"
        r"services: RIL_Init reached the expected missing-CPIF checkpoint|"
        r"unexpected NV property before rild|NV gate closed, cbd was not started|"
        r"NV property read failed|inconsistent AYH3 TOC log|NV trace rejected|"
        r"NV verification interrupted or expired|NV property changed|unexpected NV control state|"
        r"NV trace verified|radio lease finished|radio service list failed|"
        r"EFS RAM mount check failed|NV RAM file access check failed|EFS RAM mount rw and NV radio ownership confirmed|"
        r"radio properties (before-config|after-sim|after-config|after-rild):"
        r"(?: (?:svlte1x|svdo|simslotcount|legacy_slots|multisim|vendor_network|telephony_network|manager_ready)"
        r"=(?:true|false|unset|empty|set|other|[0-9]{1,3}(?:,[0-9]{1,3})?))+"
    )
    for line in file_lines(path):
        if allowed.fullmatch(line):
            yield line


# Host only. Keep driver events separate from the filtered post-crash text.
# Never export raw printk records, memory packets or the crash reason string.
channels = ("umts_ipc0", "umts_ipc1", "umts_rfs0", "umts_boot0")
crash_types = (
    "CP_ACT_CRASH", "RIL_MNR", "RIL_REQ_FULL", "RIL_PHONE_DIE", "RIL_RSV_MAX",
    "USER", "MIF_TX_ERR", "MIF_RIL_BAD_CH", "MIF_RX_BAD_DATA",
    "RIL_TRIGGER_CP_CRASH", "MIF_FORCED", "CP_WDOG_CRASH", "MIF_RSV_MAX",
    "CP_SRST", "CP_RSV_0", "CP_RSV_MAX", "CLD",
)


def cp_reader_fd(node, expected):
    fd = os.open(node, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC | os.O_NOFOLLOW)
    try:
        device = os.fstat(fd)
        if not stat.S_ISCHR(device.st_mode) or device.st_rdev != os.stat(expected, follow_symlinks=False).st_rdev:
            raise OSError(errno.ENODEV, "unexpected device")
        return fd
    except BaseException:
        os.close(fd)
        raise


@contextmanager
def boot_device(node):
    fd = cp_reader_fd(node, "/dev/umts_boot0")
    try:
        yield fd
    finally:
        os.close(fd)


def crash_reason(fd):
    # Samsung modem_prj.h: _IOR('o', 0x55, packed { u32 type; char string[512]; }).
    # No CP status ioctl (it can change NV_REBUILDING).
    data = bytearray(516)
    if fcntl.ioctl(fd, 0x82046F55, data, True) != 0:
        return "query failed"
    kind = struct.unpack_from("<I", data)[0]
    if kind == 65535:
        name = "NONE"
    else:
        name = crash_types[kind] if kind < len(crash_types) else "unknown"
    return f"type={kind} {name} text={'present' if data[4] else 'empty'}"


def mask_numbers(text):
    return re.sub(r"[0-9]{8,}", "[redacted]", text)


def log_text(tail):
    lines = []
    for raw in re.split(rb"[\r\n\x00]+", tail):
        if not re.fullmatch(rb"[\t -~]+", raw):
            continue
        line = raw.decode("ascii").strip()
        if line and not line.startswith(">>> IM"):
            lines.append(mask_numbers(redact(line)))
    return "\n".join(lines) or "No printable CP log lines"


def cp_log(fd):
    # _IOWR('o', 0x52, struct cp_log_dump), LOG_IDX_SHMEM only.
    # save_log_dump queues the whole region before the ioctl returns.
    # Drain concurrently. The boot queue cannot hold all the packets.
    request = bytearray(struct.pack("<32sII", b"SHMEM", 0, 0))
    ready = threading.Event()
    done = threading.Event()
    tail = bytearray()
    count = 0

    def drain():
        nonlocal count
        ready.set()
        while True:
            last = done.is_set()
            try:
                packet = os.read(fd, 0xE00)
            except BlockingIOError:
                packet = b""
            if packet:
                count += len(packet)
                tail.extend(packet)
                del tail[:-4096]
            elif last:
                return
            else:
                time.sleep(0.001)

    with ThreadPoolExecutor(max_workers=1) as pool:
        reader = pool.submit(drain)
        try:
            if not ready.wait(1):
                return "SHMEM reader not ready"
            status = fcntl.ioctl(fd, 0xC0286F52, request, True)
        finally:
            done.set()
        reader.result()
    size = struct.unpack_from("<I", request, 36)[0]
    if status or size < 4096 or count != size:
        return "Incomplete SHMEM read, tail discarded"
    return log_text(tail)


def after_crash(radio, state):
    def query(operation):
        try:
            return operation(fd)
        except OSError as error:
            return "unavailable " + errno.errorcode.get(error.errno, "error")

    reason = radio / "reason"
    log = "not queried (no crash state)"
    try:
        if state.read_text().strip() in {"CRASH_EXIT", "CRASH_RESET", "WDT_RESET", "WATCHDOG"}:
            # Bound even a stalled ioctl within the supervisor's stop wait.
            signal.alarm(6)
            try:
                with boot_device(radio.parent / "radio-dev/umts_boot0") as fd:
                    reason.write_text(query(crash_reason) + "\n")
                    log = query(cp_log)
            finally:
                signal.alarm(0)
    except OSError as error:
        log = "unavailable " + errno.errorcode.get(error.errno, "error")
    if not reason.exists():
        reason.write_text(log + "\n")
    (radio / "cp-log").write_text(log + "\n")


@contextmanager
def fresh_kernel():
    # A private cursor does not consume other readers' events.
    fd = os.open("/dev/kmsg", os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        os.lseek(fd, 0, os.SEEK_END)
        yield fd
    finally:
        os.close(fd)


def kernel_line(raw):
    header, sep, body = raw.partition(b";")
    fields = header.split(b",")
    if not sep or len(fields) < 4 or not re.fullmatch(rb"[0-7]", fields[0]) or not fields[2].isdigit():
        return None
    text = body.split(b"\n", 1)[0].decode(errors="replace")
    return int(fields[0]), int(fields[2]), re.sub(r"^\[\s*[CT]\d+\]\s+", "", text)


def verify_custos(fd):
    # The sysfs store returns count even on failure. The driver also prints
    # "done" for short sends. Require a fresh, successful mailbox reply.
    started = received = done = False
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        try:
            raw = os.read(fd, 65536)
        except BlockingIOError:
            if done:
                return
            time.sleep(0.02)
            continue
        if not raw:
            break
        record = kernel_line(raw)
        if not record:
            continue
        priority, _, text = record
        match = re.match(r"\[custos\] [^:]+:(\w+):\d+: (.*)", text)
        if not match:
            continue
        source, message = match.groups()
        if source not in {"custos_download_image_store", "cpapp_imgloader", "custos_app_memcpy",
                          "custos_load_cp_app", "custos_send_launch_msg", "custos_mailbox_receive"}:
            continue
        if priority <= 3:
            raise RuntimeError("custos driver error in " + source)
        if source == "custos_load_cp_app":
            if message.startswith("custos_launch_msg size is "):
                if started:
                    raise RuntimeError("multiple custos launches")
                started = True
            elif message.startswith("launch message send & receive done"):
                if not received:
                    raise RuntimeError("no successful custos reply before completion")
                done = True
        if started and source == "custos_mailbox_receive" and message.startswith("Receive message"):
            if not re.fullmatch(r"Receive message, len = \([1-9]\d*\), status = \(0\)", message.strip()):
                raise RuntimeError("custos reply empty or status not zero")
            received = True
    raise RuntimeError("incomplete custos launch evidence in kernel log")


def load_custos(root=Path("/")):
    loader = root / "sys/devices/virtual/misc/custos_iwc/loader"
    image = root / "vendor/firmware/cp_security_app.cpk"
    marker = root / "run/sinopia-custos"
    for required in (loader, image):
        if not required.is_file():
            raise RuntimeError(f"missing {required}")
    if (root / "sys/module/firmware_class/parameters/path").read_text().strip() != "/vendor/firmware":
        raise RuntimeError("expected firmware_class.path=/vendor/firmware")
    if image.stat().st_size != 84832 or hashlib.sha256(image.read_bytes()).hexdigest() != (
            "bb0a72647ecf91d62da6e9705187000543bc01dba6a4efd7f50f809252db34aa"):
        raise RuntimeError("cp_security_app.cpk does not match AYH3")
    if (marker / "ready").is_file() and not marker.is_symlink():
        print("custos: already confirmed this boot")
        return
    with fresh_kernel() as fd:
        # Reserve before touching sysfs. Even an interrupted launch must
        # not be repeated after cleaning the separate trial mount.
        try:
            marker.mkdir(mode=0o700)
        except FileExistsError:
            raise RuntimeError("custos attempt unconfirmed, cold boot required") from None
        if loader.write_bytes(b"1") != 1:
            raise RuntimeError("short write to custos loader")
        verify_custos(fd)
        (marker / "ready").touch(exist_ok=False)
    print("custos: AYH3 launch confirmed, mailbox status 0")


def kernel_event(raw):
    record = kernel_line(raw)
    if not record:
        return None
    priority, stamp, text = record
    # Observe the existing log stream. Neither read debug attributes nor
    # enable payload logging. Uppercase CUSTOS carries free-form firmware text.
    if text.startswith("[CUSTOS]"):
        return stamp, "Custos firmware log"
    if "[EXYNOS][PSP]" in text:
        return stamp, "PSP error" if "[ERROR]" in text or priority <= 3 else "PSP event"
    if text.startswith("[custos]"):
        for function in ("custos_mailbox_receive", "custos_dispatch_data_msg", "custos_iwc_work",
                         "custos_send_launch_msg", "custos_send_data_msg", "custos_load_cp_app"):
            if f":{function}:" in text:
                return stamp, function + (" error" if priority <= 3 else " event")
        return stamp, "custos error" if priority <= 3 else "custos event"
    if not text.startswith("cpif: "):
        return None
    source, _, message = text.removeprefix("cpif: ").partition(": ")
    label = None
    if source == "rx_demux" and "ERR! umts_cass is not opened" in message:
        label = "umts_cass closed on RX"
    elif source == "io_dev_recv_skb_single_from_link_dev" and message.startswith("umts_cass<-"):
        if "rx_demux fail" in message:
            label = "umts_cass demux failed"
    elif source == "pass_skb_to_demux" and "umts_cass->recv_skb fail" in message:
        label = "umts_cass delivery failed"
    elif source == "cp_wdt_handler" and "CP_WDT occurred" in message:
        label = "CP_WDT"
    elif source == "shmem_pr_sbdcplog":
        if message.startswith("dump cp logs:"):
            label = "boot log timer"
    elif source in ("iodev_open", "iodev_release", "iodev_poll", "iodev_write", "iodev_read"):
        channel = message.split(":", 1)[0].split(" ", 1)[0]
        if channel in channels or channel == "umts_cass":
            label = source + " " + channel
            for event in ("wait for INIT_END done", "INIT_END is not done", "NO data in RXQ",
                          "CRASH_EXIT", "CRASH_RESET", "WDT_RESET"):
                if event in message:
                    label += " " + event
                    break
    elif source == "change_modem_state":
        if match := re.search(r"\(([A-Z_]{1,20}) -> ([A-Z_]{1,20})\)", message):
            label = f"{match[1]} -> {match[2]}"
    elif source == "request_smc_call":
        if match := re.search(r"return_value=(-?\d{1,5})\b", message):
            label = "security result " + match[1]
    elif source in ("shmem_init_comm", "cmd_phone_start_handler") and "INIT_END ->" in message:
        label = "INIT_END"
    elif source == "write_clk_table_to_shmem" and message.startswith("PARSER_VERSION"):
        label = "clock table"
    else:
        for event in ("IOCTL_POWER_ON", "IOCTL_REQ_SECURITY", "IOCTL_START_CP_BOOTLOADER",
                      "IOCTL_COMPLETE_NORMAL_BOOTUP", "INIT_START", "PIF_INIT_DONE", "PHONE_START",
                      "CP_CRASH_ACK", "CP_CRASH_EXIT", "CP_CRASH_RESET", "NV_REBUILDING",
                      "watchdog", "T-I-M-E-O-U-T", "Dual SIM detect = 2", "offset data is ok",
                      "umts_rfs0 is not opened yet", "umts_ipc0.opened=0, umts_rfs0.opened=0"):
            if event in message:
                label = event
                break
    return (stamp, label) if label else None


# Channel 35 is a separate IPC_RAW SBD ring (2048-byte slots). Only the
# host reader sees it. Its sole output is a pre-mapped, private noswap file.
cass_ready, cass_done, cass_full, cass_failed = range(1, 5)
cass_limit = 256
cass_slot = 2048
cass_record = struct.Struct("<QH")
cass_header = struct.Struct("<BB6xQ")  # reader state, stop flag, open time
cass_stride = cass_record.size + cass_slot
cass_size = cass_header.size + cass_limit * cass_stride


def cass_filter(fd):
    # Classic BPF over seccomp_data. No write of any kind, ioctl, new
    # mapping, descriptor replacement or exec. Only read this one fd.
    import ctypes as ct

    machines = {
        # audit arch, read, poll/ppoll, clock_gettime, exit, exit_group, rt_sigreturn
        "aarch64": (0xC00000B7, 63, (73, 113, 93, 94, 139)),
        "x86_64": (0xC000003E, 0, (7, 271, 228, 60, 231, 15)),
    }
    arch, read, allowed = machines[os.uname().machine]
    load, equal, ret = 0x20, 0x15, 0x06
    allow = (ret, 0, 0, 0x7fff0000)
    deny = (ret, 0, 0, 0x50000 | errno.EPERM)
    ops = [(load, 0, 0, 4), (equal, 1, 0, arch), deny, (load, 0, 0, 0)]
    for nr in allowed:
        ops.extend(((equal, 0, 1, nr), allow))
    ops.extend(((equal, 0, 2, read), (load, 0, 0, 16), (equal, 1, 0, fd), deny, allow))
    code = ct.create_string_buffer(b"".join(struct.pack("HBBI", *op) for op in ops))

    class Program(ct.Structure):
        _fields_ = [("length", ct.c_ushort), ("instructions", ct.c_void_p)]

    program = Program(len(ops), ct.addressof(code))
    prctl = ct.CDLL(None, use_errno=True).prctl
    # PR_SET_NO_NEW_PRIVS, PR_SET_SECCOMP / SECCOMP_MODE_FILTER
    if prctl(38, 1, 0, 0, 0) or prctl(22, 2, ct.byref(program), 0, 0):
        raise OSError(ct.get_errno(), "cannot confine CASS reader")


def cass_capture(fd, area, opened):
    watch = select.poll()
    watch.register(fd, select.POLLIN)
    offset = cass_header.size
    cass_filter(fd)
    cass_header.pack_into(area, 0, cass_ready, 0, opened)
    while not area[1]:
        for _, flags in watch.poll(200):
            if not flags & select.POLLIN:
                return cass_failed
            # iodev_read waits up to 100 ms on an empty queue even with
            # O_NONBLOCK. Read only on POLLIN, one complete skb at a time.
            data = os.read(fd, cass_slot + 1)
            stamp = time.monotonic_ns() // 1000
            if not data:
                continue
            if len(data) > cass_slot or offset >= cass_size:
                return cass_full
            start = offset + cass_record.size
            area[start:start + len(data)] = data
            cass_record.pack_into(area, offset, stamp, len(data))
            offset += cass_stride
    return cass_done


@contextmanager
def cass_reader(radio):
    # Only the child opens the node. PR_SET_PDEATHSIG also covers a
    # supervisor timeout. The child never runs Python cleanup after filtering.
    import ctypes as ct
    name = "/dev/umts_cass"
    path = radio / "media/cass.raw"
    parent = os.getpid()
    prctl = ct.CDLL(None).prctl
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600), "r+b") as output:
        output.truncate(cass_size)
        with mmap.mmap(output.fileno(), cass_size) as area:
            pid = os.fork()
            if pid == 0:
                try:
                    if prctl(1, signal.SIGKILL, 0, 0, 0) or os.getppid() != parent:
                        os._exit(1)
                    fd = cp_reader_fd(name, name)
                    area[0] = cass_capture(fd, area, time.monotonic_ns() // 1000)
                    os._exit(0 if area[0] == cass_done else 1)
                except BaseException:
                    area[0] = cass_failed
                    os._exit(1)
            result = [0]
            try:
                until = time.monotonic() + 2
                while not area[0] and time.monotonic() < until:
                    time.sleep(0.01)
                if area[0] != cass_ready:
                    raise RuntimeError("passive CASS reader unavailable")
                yield result
            finally:
                area[1] = 1
                until = time.monotonic() + 1
                while True:
                    ended, status = os.waitpid(pid, os.WNOHANG)
                    if ended:
                        break
                    if time.monotonic() >= until:
                        os.kill(pid, signal.SIGKILL)
                        _, status = os.waitpid(pid, 0)
                        break
                    time.sleep(0.01)
                if status and area[0] != cass_full:
                    area[0] = cass_failed
                result[0] = area[0]


def cass_report(radio, events, zero):
    path = radio / "media/cass.raw"
    if not path.is_file():
        return
    with path.open("rb") as source:
        raw = source.read(cass_size + 1)
    if len(raw) != cass_size:
        yield "CASS capture incomplete"
        return
    state, _, opened = cass_header.unpack_from(raw)
    if state != cass_done:
        yield "CASS capture limit reached" if state == cass_full else "CASS capture incomplete"
    # Match the child monotonic clock to the driver's own open timestamp.
    anchors = [stamp for stamp, name in events if name == "iodev_open umts_cass"]
    origin = opened + zero - anchors[0] if zero is not None and len(anchors) == 1 else None
    if origin is None:
        yield "CASS time anchor unavailable"
    previous = None
    for offset in range(cass_header.size, cass_size, cass_stride):
        stamp, length = cass_record.unpack_from(raw, offset)
        if not length:
            break
        if length > cass_slot or stamp < opened:
            yield "CASS capture incomplete"
            return
        start = offset + cass_record.size
        packet = raw[start:start + length]
        digest = hashlib.sha256(packet).digest()
        change = "first" if previous is None else "same" if previous == digest else "different"
        kind = "text" if all(32 <= x <= 126 or x in (9, 10, 13) for x in packet) else "binary"
        yield f"{relative(stamp, origin)} umts_cass bytes={length} {change} {kind}"
        previous = digest
    if previous is None and state == cass_done:
        yield "CASS no packets observed"


def observe_cp(radio, state):
    # Start before the sandbox and drain again after the guest has exited.
    with fresh_kernel() as fd:
        with (radio / "events").open("x", buffering=1) as out, cass_reader(radio) as capture:
            (radio / "events-ready").touch(exist_ok=False)
            while True:
                try:
                    record = os.read(fd, 65536)
                except BlockingIOError:
                    if (radio / "events-end").exists():
                        break
                    time.sleep(0.05)
                    continue
                except OSError as error:
                    if error.errno != errno.EPIPE:
                        raise
                    print("gap", file=out)
                    continue
                if not record:
                    raise OSError("kernel reader closed")
                if event := kernel_event(record):
                    print(*event, file=out)
    # This runs only after rild, cbd and its broker have released their FDs.
    after_crash(radio, state)
    if capture[0] != cass_done:
        raise RuntimeError("passive CASS capture incomplete")


efs_files = {
    "DAK/sakeccert0.der", "FactoryApp/eID", "factory.prop", "telephony.prop", "mps_code.dat", "imei/mps_code.dat",
    "nv_data.bin", "nv_data.bin.md5", "nv_data_temp.bin", ".nv_state",
    ".nv_data.bak", ".nv_core.bak", ".nv_data.bak.md5", ".nv_core.bak.md5",
}


def io_target(path, aliases, failed):
    if path.startswith("/dev/") and path[5:] in channels:
        return path[5:]
    for root in ("/mnt/vendor/efs", "/efs"):
        if path == root or path.startswith(root + "/"):
            name = path[len(root):].lstrip("/").removesuffix(" (deleted)")
            if failed and name.startswith(("DAK/", "FactoryApp/")) and all(
                    part not in {".", ".."} and re.fullmatch(r"[\w.-]+", part, re.ASCII)
                    for part in name.split("/")):
                return "EFS/" + mask_numbers(name)
            if name and name not in efs_files:
                name = aliases.setdefault(name, f"other-{len(aliases) + 1}")
            return "EFS/" + name
    return None


def io_records(trace, resolve=io_target):
    # Keep a time, filtered names, sizes and results only. -y follows descriptor
    # reuse and distinguishes the four channels from files in the RAM copy.
    aliases = {}
    opened = re.compile(r'openat2?\([^,]*?(?:<([^>]+)>)?,\s*"([^"]+)",\s*([^,)]+)')
    fd_call = re.compile(
        r"(read|write|readv|writev|pread64|pwrite64|preadv|pwritev|fsync|fdatasync|ftruncate)"
        r"\(\d+<([^>]+)>(.*)"
    )
    result = re.compile(r"\)\s*=\s*(-?\d+|\?)(?:<[^>]+>)?(?:\s+([A-Z][A-Z0-9_]+))?")
    for _, line, start, end in trace_records(trace):
        status = result.search(line)
        failed = status is not None and status[1] == "-1"
        requested_size = None
        if match := opened.match(line):
            parent, name, flags = match.groups()
            if parent and not name.startswith("/"):
                name = parent.rstrip("/") + "/" + name
            op = "open"
            for flag in ("O_RDONLY", "O_WRONLY", "O_RDWR", "O_CREAT", "O_TRUNC", "O_APPEND"):
                if flag in flags:
                    op += "|" + flag
        elif match := fd_call.match(line):
            op, name, args = match.groups()
            if op.endswith("v"):
                sizes = re.findall(r"iov_len=(\d+)", args)
                if sizes and "}, ..." not in args and "[..." not in args:
                    requested_size = sum(map(int, sizes))
            elif size := re.match(r",\s*[^,]+,\s*(\d+)[,)]", args):
                requested_size = int(size[1])
        elif match := re.match(r'(mkdirat|unlinkat|renameat2?|fchownat)\(', line):
            op = match[1]
            paths = re.findall(r'(?:AT_FDCWD|\d+)(?:<([^>]+)>)?,\s*"([^"]+)"', line)
            targets = []
            for parent, path in paths:
                if parent and not path.startswith("/"):
                    path = parent.rstrip("/") + "/" + path
                targets.append(resolve(path, aliases, failed))
            name = None
        else:
            continue
        if name is not None:
            targets = [resolve(name, aliases, failed)]
        if not any(targets):
            continue
        target = " -> ".join(item or "other" for item in targets)
        if not status or status[1] == "?":
            outcome = "incomplete"
        elif status[1] == "-1":
            outcome = status[2] if status[2] in errno.errorcode.values() else "error"
        elif op.startswith("open"):
            outcome = "ok"
        else:
            outcome = int(status[1])
        yield start, end, target, op, requested_size, outcome


def relative(stamp, zero):
    if stamp is None or zero is None:
        return "unknown"
    return f"{(stamp-zero)/1000:+.3f}ms"


def storage_event(line):
    # RPMB_PASSED alone is not device success. The driver also sets it
    # after a nonzero device result. Never retain addresses or packet data.
    match = re.search(r"\[(START|FINISH)\]\s+ReqType:\s*([123]),", line)
    if not match:
        if re.search(r"WRITE_DATA|ioctl write data error", line, re.I):
            return "RPMB WRITE ERROR"
        return "RPMB other"
    kind = {"1": "COUNTER", "2": "WRITE", "3": "READ"}[match[2]]
    if match[1] == "START":
        return f"RPMB {kind} REQUEST"
    flags = re.search(r"StatusFlag:\s*0x([0-9a-f]+),\s*REQ/RES:\s*0x([0-9a-f]+),\s*RESULT = ([0-9a-f]+)", line, re.I)
    if not flags:
        return f"RPMB {kind} FINISH unknown"
    status, response, result = (int(field, 16) for field in flags.groups())
    return (f"RPMB {kind} FINISH status={status:x} response={response:x} result={result:x}")


def storage_snapshot(path):
    # Read this single printf object to EOF so memlogger releases the copy.
    raw = path.read_bytes()
    prefix = b"ufs-rpmb-, log-mem "
    if not raw.startswith(prefix + b"start\n") or not raw.endswith(prefix + b"end\n\n"):
        raise ValueError("unavailable SRPMB object")
    records = []
    for line in raw.splitlines()[1:-2]:
        if not line.strip(b"\0 "):
            continue
        if stamp := re.search(rb"\[\s*(\d+\.\d{6})\]\[\d+\]", line):
            records.append((micros(stamp[1].decode()), storage_event(line.decode(errors="replace"))))
        elif b"ReqType:" in line:
            raise ValueError("partial SRPMB record")
    return records


def tee_kernel(raw):
    record = kernel_line(raw)
    if record:
        level, stamp, body = record
        text = body.lower()
        if "rpmb" in text:
            return stamp, storage_event(body)
        if "tzdev" in text or "teegris" in text:
            category = next((name for name in ("panic", "shmem", "sock", "cred", "open", "smc", "session")
                             if name in text), "other")
            severity = "error" if level <= 3 or "tzdev err" in text else "event"
            return stamp, f"TZDEV {severity} {category}"
    return None


MEMLOGGER = Path("/sys/bus/platform/drivers/Memlogger")


def check_tee_nodes(nodes, proc=Path("/proc")):
    # Private mknod aliases have different paths and inodes. Check device
    # numbers and include tasks that have unshared their descriptor table.
    devices = set()
    for node in nodes:
        info = node.lstat()
        if not stat.S_ISCHR(info.st_mode):
            raise ValueError("invalid TEE node")
        devices.add(info.st_rdev)
    if not devices:
        raise ValueError("missing TEE nodes")
    for process in proc.iterdir():
        if not process.name.isdecimal():
            continue
        try:
            tasks = list((process / "task").iterdir())
        except (FileNotFoundError, ProcessLookupError):
            continue
        for task in tasks:
            try:
                with os.scandir(task / "fd") as files:
                    for entry in files:
                        try:
                            info = entry.stat()
                        except (FileNotFoundError, ProcessLookupError):
                            continue
                        if stat.S_ISCHR(info.st_mode) and info.st_rdev in devices:
                            raise ValueError("TEE device in use")
            except (FileNotFoundError, ProcessLookupError):
                continue


def tee_preflight(nodes):
    try:
        check_tee_nodes(nodes)
    except OSError:
        sys.exit("TEE nodes or open descriptors unavailable")
    except ValueError as error:
        sys.exit(str(error))
    try:
        with fresh_kernel():
            storage_snapshot(storage_object(MEMLOGGER))
    except (OSError, ValueError):
        sys.exit("kernel events or enabled SRPMB log unavailable")


def storage_object(root):
    objects = list(root.glob("*/object_information/ufs-rpmb-/log-mem"))
    if len(objects) != 1:
        raise ValueError("SRPMB memlog missing or ambiguous")
    path = objects[0]
    tree = path.parents[2] / "memlog-tree/ufs-rpmb-"
    for name in tree.glob("*/name"):
        if name.read_text().strip() == "log-mem" and name.with_name("enable").read_text().strip() == "1":
            return path
    raise ValueError("SRPMB logging not enabled")


def driver_read(area):
    size = int((area / "driver-size").read_text())
    return size > 0 and any(
        name == "TEE/driver" and op == "read" and result == size
        for _, _, name, op, _, result in io_records(area / "strace", tee_target)
    )


def observe_tee(area):
    stop = area / "control/stop"
    zero = time.monotonic_ns() // 1000
    with (area / "events").open("x", buffering=1) as out, fresh_kernel() as fd:
        def emit(stamp, event):
            print(relative(stamp, zero), event, file=out)
            if event.startswith("RPMB WRITE") or "panic" in event or event == "gap":
                stop.touch()

        path = storage_object(MEMLOGGER)
        baseline = storage_snapshot(path)
        wall = time.time_ns() // 1000 - (time.monotonic_ns() // 1000 - zero)
        (area / "wall-us").write_text(str(wall))
        (area / "events-ready").touch(exist_ok=False)
        closing = False
        checked = 0
        marker = area / "control/driver-read"
        while True:
            for _ in range(512):
                try:
                    record = os.read(fd, 65536)
                except BlockingIOError:
                    break
                except OSError as error:
                    if error.errno != errno.EPIPE:
                        raise
                    emit(None, "gap")
                    continue
                if not record:
                    raise OSError("kernel reader closed")
                if event := tee_kernel(record):
                    emit(*event)
            else:
                emit(None, "gap")
            current = storage_snapshot(path)
            first = 0
            if baseline:
                try:
                    first = current.index(baseline[-1]) + 1
                except ValueError:
                    emit(None, "gap")
            for stamp, event in current[first:]:
                emit(stamp, event)
            baseline = current
            if not stop.exists() and not marker.exists() and (area / "report/check-driver").exists():
                length = (area / "strace").stat().st_size
                if length > checked:
                    checked = length
                    if driver_read(area):
                        marker.touch(exist_ok=False)
            if closing:
                break
            closing = (area / "events-end").exists()
            time.sleep(0.2)
        storage_object(MEMLOGGER)
        print("SRPMB monitoring complete", file=out)
    return int(stop.exists())


def tee_target(path, aliases, failed):
    path = re.sub(r"/+", "/", path).rstrip("/")
    if path in ("/dev/block/steady", "/dev/block/by-name/steady", "/dev/by-name/steady"):
        return "steady"
    if path.startswith("/vendor/tee/driver/"):
        return "TEE/driver"
    if path.startswith("/vendor/tee/") and path != "/vendor/tee/driver":
        return "TEE/application"
    if path in ("/vendor/bin/vaultkeeperd", "/dev/pa_driver", "/dev/vk_driver"):
        return path
    if path in ("/dev/tzdev", "/dev/tziwsock", "/dev/tziwshmem", "/dev/tuihw",
                "/vendor/bin/tzdaemon", "/vendor/bin/tzts_daemon", "/vendor/tee/driver"):
        return path
    for root, name in (("/mnt/vendor/efs/tee", "efs"), ("/data/vendor/tee", "data")):
        if path == root or path.startswith(root + "/"):
            parts = []
            for part in path[len(root):].split("/"):
                if not part:
                    continue
                if (re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", part) and part not in (".", "..")
                        and not re.search(r"[0-9a-fA-F]{16}|[0-9]{8}", part) and not uuid.search(part)
                        and not identity_key_re.search(part)):
                    parts.append(part)
                else:
                    parts.append(aliases.setdefault(part, f"object-{len(aliases) + 1}"))
            return "/".join([name, *parts])
    return None


identity_key_re = re.compile(identity_key, re.I)


tee_stop_row = re.compile(r"(tzdaemon|tzts_daemon|vaultkeeperd) stopped: exit=(\d{1,3}) TERM=(sent|missed|forced)")


def tee_result(area):
    level = (area / "level").read_text().strip()
    status = list(file_lines(area / "report/status"))
    if level not in ("tee-base", "tee", "tee-driver", "tee-vault") or status[-1:] != ["stable"]:
        return False
    if (area / "control/stop").exists():
        return False
    expected = ["tzdaemon"]
    if level != "tee-base":
        expected.insert(0, "tzts_daemon")
    if level in ("tee-driver", "tee-vault"):
        if "driver-evidence" not in status or not (area / "control/driver-read").is_file():
            return False
    if level == "tee-vault":
        if "vaultkeeperd alive 1" not in status or "vault-socket listening" not in status:
            return False
        expected.insert(0, "vaultkeeperd")
    stops = list(file_lines(area / "report/stop"))
    if len(stops) != len(expected):
        return False
    for worker, line in zip(expected, stops):
        match = tee_stop_row.fullmatch(line)
        if not match or match[1] != worker or match[3] != "sent":
            return False
        if match[2] not in ("0", "143") and not (worker == "tzdaemon" and match[2] == "1"):
            return False
    return True


def tee_errors(area):
    # Only emit fixed categories. Never forward a driver or service log.
    categories = {
        "Failed to get AP S/N": "AP property unavailable",
        "VaultKeeper service preparation is failed": "native preparation failed",
        "Failed to load data from steady": "steady load failed",
        "Failed to read vault from steady": "steady read failed",
        "Failed read_from_steady": "steady read failed",
        "Failed write_to_steady": "steady write failed",
        "TEEC_OpenSession returned": "secure session failed",
        "TEEC_InvokeCommand returned": "secure command failed",
        "InitializeContext failed": "TEE context failed",
        "bind error(": "socket bind failed",
        "listen error(": "socket listen failed",
        "Failed to start driver waiter thread": "driver waiter failed",
        "OpenSession returned": "session open error",
        "Driver open error": "driver open failed",
        "Error in driver loader": "driver loader failed",
        "session was closed": "driver session closed",
    }
    emitted = set()
    for path in ("kmsg", "output"):
        for line in file_lines(area / path):
            for pattern, category in categories.items():
                if pattern in line:
                    if category not in emitted:
                        emitted.add(category)
                        yield category
                    break


def tee_report(area):
    def single(name, pattern):
        line = next(file_lines(area / name), "")
        return line if re.fullmatch(pattern, line) else "unknown"

    print("stage", single("level", "tee(-base|-driver|-vault)?"), "exit", single("finished", r"\d{1,3}"))
    for line in file_lines(area / "copy"):
        if line in (
            "TEE storage copied", "TEE storage absent, starting with empty RAM directory",
            "EFS: block read-only before and after copy; original unmounted",
        ):
            print(line)
    print("RPMB write counter unavailable; observation is system-wide")
    if not (area / "events-ready").exists():
        print("observer not ready")
    # Only the host observer can write events. It emits categories and
    # numeric status fields, never kernel log bodies.
    for event in file_lines(area / "events"):
        print(event)
    seen = {}
    for status in file_lines(area / "report/status"):
        if re.fullmatch(r"(?:tzdaemon|tzts_daemon) (?:absent|alive|exited) (?:Ready|unset|other)", status):
            name = status.split()[0]
            if seen.get(name) != status:
                print("vendor." + status)
                seen[name] = status
        elif re.fullmatch(r"vaultkeeperd (?:absent|alive|exited) (?:1|unset|other)", status):
            if seen.get("vaultkeeperd") != status:
                print("vendor.security.vaultkeeper.native", status)
                seen["vaultkeeperd"] = status
        elif status in ("setup", "stable", "cancelled", "property-error", "ready-timeout", "init-exited",
                        "directory-error", "driver-read-pending", "driver-evidence", "driver-waiter-missing",
                        "vault-socket absent", "vault-socket listening"):
            key = status.split()[0].split("-")[0]
            if seen.get(key) != status:
                print(status)
                seen[key] = status
    for category in tee_errors(area):
        print("private log:", category)
    sockets = set(file_lines(area / "report/sockets"))
    for name in sorted(sockets & {"local.socket.tzdaemon", "iwt", "tz", "dlm", "unavailable"}):
        print("guest socket", name)
    for line in file_lines(area / "report/stop"):
        if tee_stop_row.fullmatch(line):
            print(line)
            if line == "tzdaemon stopped: exit=1 TERM=sent" and single("finished", "0") == "0":
                print("AYH3 tzdaemon exit 1 accepted after stable and SIGTERM")
    zero = single("wall-us", r"\d{1,19}")
    zero = int(zero) if zero != "unknown" else None
    trace = area / "strace"
    if not trace.exists() or (area / "trace-limit").exists():
        print("incomplete trace")
    for start, _, target, op, size, result in io_records(trace, tee_target):
        requested = f" size={size}" if size is not None else ""
        print(relative(start, zero), target, op + requested, "result", result)
    errors = Counter()
    bound = set()
    for pid, line, start, _ in trace_records(trace):
        failure = re.search(r"\)\s+= -1 ([A-Z0-9_]+)", line)
        operation = line.partition("(")[0]
        if failure and failure[1] in errno.errorcode.values() and operation in (
                "openat", "ioctl", "execve", "bind", "listen", "connect", "write", "setgroups", "setresuid"):
            errors[operation, failure[1]] += 1
        descriptor = re.match(r"(?:close|bind|listen)\((\d+)", line)
        fd = (pid, descriptor[1]) if descriptor else None
        if operation == "close":
            bound.discard(fd)
        if operation in ("bind", "listen", "connect") and "AF_INET" not in line:
            name = next((s for s in ("local.socket.tzdaemon", "/dev/socket/iwt/ca", "/dev/socket/tz",
                                     "/dev/socket/dlm", "/dev/socket/property_service") if s in line), "other")
            outcome = "ok" if re.search(r"\)\s+= 0$", line) else "failed/incomplete"
            if fd and operation == "bind" and 'sun_path="/dev/socket/vaultkeeper/vaultkeeper"' in line:
                name = "vaultkeeper"
                if outcome == "ok":
                    bound.add(fd)
            if operation == "listen" and fd in bound:
                name = "vaultkeeper"
            print(relative(start, zero), "socket", operation, name, outcome)
    for (operation, error), count in sorted(errors.items()):
        print("trial errors", operation, error, count)



def exchange_report(radio, destination):
    # The kernel uses its local clock, strace uses wall time. Match the same
    # open in both logs. iodev_open prints just before returning, after the
    # INIT_END send. Only differences within one clock are subtracted.
    events = []
    gaps = 0
    for raw in file_lines(radio / "events"):
        if raw == "gap":
            gaps += 1
        elif match := re.fullmatch(r"(\d+) (.+)", raw):
            events.append((int(match[1]), match[2]))
    zero = next((stamp for stamp, name in events if name == "INIT_END"), None)
    with (destination / "kernel-cpif.txt").open("x") as out:
        print("Kernel times relative to first INIT_END. Ring gaps:", gaps, file=out)
        if (radio / "custos-ready").is_file():
            present = (radio / "cass-present").is_file()
            print("Host umts_cass node:", "present" if present else "not found", file=out)
            drops = sum(name == "umts_cass closed on RX" for _, name in events)
            print("umts_cass closed RX notices (rate limited):", drops, file=out)
        if zero is None:
            print("INIT_END not observed", file=out)
        for stamp, name in events:
            print(relative(stamp, zero), name, file=out)
        print("Crash reason:", next(file_lines(radio / "reason"), "unavailable"), file=out)

    trace = radio / "strace"
    operations = list(io_records(trace))
    offsets = {}
    if zero is not None:
        for channel in ("umts_rfs0", "umts_ipc0", "umts_ipc1"):
            kernel = next((t for t, name in events if name == "iodev_open " + channel), None)
            user = next((end for _, end, name, op, _, code in operations
                         if name == channel and op.startswith("open") and code == "ok" and end is not None), None)
            if kernel is not None and user is not None:
                offsets[channel] = user - (kernel - zero)
    origin = next(iter(offsets.values()), None)
    with (destination / "radio-io.txt").open("x") as out:
        for row in cass_report(radio, events, zero):
            print(row, file=out)
        if not trace.exists() or not trace.stat().st_size:
            print("Trace unavailable, counts unknown", file=out)
            return
        if (radio / "trace-limit").exists():
            print("Trace limit reached, prefix counts only", file=out)
        for channel in channels:
            if (any(event == "iodev_open " + channel for _, event in events)
                    and not any(name == channel and op.startswith("open") and result == "ok"
                                for _, _, name, op, _, result in operations)):
                print(channel, "kernel open missing from trace, counts incomplete", file=out)
        if origin is None:
            print("No clock match for INIT_END", file=out)
        else:
            print("Estimated times from INIT_END via", next(iter(offsets)),
                  "open. Anchor spread (us):", max(offsets.values()) - min(offsets.values()), file=out)
        totals = Counter()
        last = {}
        for start, end, target, op, size, outcome in sorted(operations, key=lambda row: row[0] or 0):
            if target in channels and ("read" in op or "write" in op):
                direction = "read" if "read" in op else "write"
                totals[target, direction, "calls"] += 1
                if isinstance(outcome, int):
                    if outcome and end is not None:
                        key = target, direction
                        last[key] = max(last.get(key, end), end)
                    totals[target, direction, "bytes"] += outcome
                    totals[target, direction, "positive" if outcome else "zero"] += 1
                else:
                    totals[target, direction, "incomplete" if outcome == "incomplete" else "errors"] += 1
            asked = f" requested={size}" if size is not None else ""
            print(f"{relative(start, origin)}..{relative(end, origin)} {target} {op}{asked} result={outcome}", file=out)
        for target in channels:
            for direction in ("read", "write"):
                fields = ("calls", "positive", "zero", "bytes", "errors", "incomplete")
                stamp = last.get((target, direction))
                when = relative(stamp, origin) if totals[target, direction, "positive"] else "none"
                print(target, direction, *(f"{key}={totals[target, direction, key]}" for key in fields),
                      "last_positive_end=" + when, file=out)


def trace_summary(trace):
    # No raw buffers, descriptor paths outside the allowlist, or PID values.
    targets = {"/dev/mbin0", "/dev/tun", "/dev/drb", "/proc/cmdline", *("/dev/" + name for name in channels),
               "/efs/imei/mps_code.dat",
               "/mnt/vendor/efs/mps_code.dat", "/mnt/vendor/efs/.nv_state",
               "/mnt/vendor/efs/nv_data.bin", "/mnt/vendor/efs/nv_data.bin.md5"}
    yield "NV trace: " + nv_trace(trace)
    counts = Counter()
    for _, line in trace_calls(trace):
        if match := re.match(r'openat\([^,]+,\s*"([^"]+)",.*\)\s*=\s*(-?\d+)', line):
            if match[1] in targets:
                error = re.search(r'= -1 (ENOENT|EACCES|EPERM|EROFS|ENODEV|EIO)\b', line)
                status = "ok" if not match[2].startswith("-") else (error[1] if error else "failed")
                counts[f"open {match[1]} {status}"] += 1
        elif line.startswith("ppoll("):
            for channel, flags in re.findall(r"fd=\d+</dev/(umts_\w+)>,\s*revents=([A-Z|]+)", line):
                if channel in channels:
                    for flag in flags.split("|"):
                        if flag in {"POLLIN", "POLLHUP", "POLLERR", "POLLNVAL", "POLLPRI"}:
                            counts[f"ppoll {channel} {flag}"] += 1
        elif match := re.match(r"ioctl\(\d+<(/dev/umts_\w+)>,.*\)\s*=\s*(-?\d+)", line):
            if match[1] in targets:
                counts[f"ioctl {match[1]} " + ("failed" if match[2].startswith("-") else "ok")] += 1
        elif match := re.match(r'connect\(.*sun_path="/dev/socket/(property_service|logdw)".*\)\s*=\s*(-?\d+)', line):
            counts[f"connect {match[1]} " + ("ok" if match[2] == "0" else "failed")] += 1
        elif match := re.match(r"\+\+\+ killed by (SIG[A-Z]{2,8})\b", line):
            counts[f"killed by {match[1]}"] += 1
        elif match := read_image.fullmatch(line):
            if len(match[2]) <= 6 and len(match[3]) <= 6:
                counts[f"read /dev/mbin0 requested={match[2]} returned={match[3]}"] += 1
        elif closed_image.fullmatch(line):
            counts["close /dev/mbin0 ok"] += 1
        elif ril_exec.fullmatch(line):
            counts["rild exec ok"] += 1
        elif ril_write.fullmatch(line):
            counts["rild stderr write"] += 1
        elif requested.match(line):
            counts["NV request"] += 1
    for event, total in counts.items():
        yield f"{event} x{total}"


def thread_report(path):
    # Guest thread numbers are private. Compare consecutive observations
    # without publishing task identifiers, names, registers or raw wait sites.
    previous = {}
    aliases = {}
    sample = re.compile(r"(\d{1,3}) (\d{1,7}) ([RSDTtXZPI]) (unknown|futex|poll|binder|sleep|trace) (\d{1,12})")
    for line in file_lines(path):
        match = sample.fullmatch(line)
        if not match:
            continue
        elapsed, task, state, wait, count = match.groups()
        label = aliases.setdefault(task, len(aliases) + 1)
        before = previous.get(task)
        previous[task] = int(count)
        delta = "unknown" if before is None or int(count) < before else str(int(count) - before)
        yield f"rild +{elapsed}s from cbd thread-{label} state={state} wait={wait} switch_delta={delta}"
    if not previous:
        yield "rild thread samples unavailable"


def oes_message(line):
    # Keep only time, instance, direction and fixed OES labels. Some builds
    # omit the initial packets from Android logging, so compare syscall times.
    header = re.match(r"(?:\d\d-\d\d )?(\d\d:\d\d:\d\d\.\d{3})\s+(?:\d+\s+\d+\s+[A-Z]\s+)?(RILD2?)\b", line)
    if not header:
        return None
    packet = re.search(r"\b(RX|TX)\b.{0,80}?\b(OES_DRK_CP_INFO|OES_CASS)\b", line)
    if not packet:
        return None
    kind = re.search(r"\b(CFRM|CONFIRM|GET|SET|RESP|EVENT|NOTI|IND)\b", line[packet.end():])
    return " ".join((*header.groups(), *packet.groups(), kind[1] if kind else "unknown"))


def diagnostics(work, destination, current_cp=None):
    # Only export fixed events and validated sample fields. In particular
    # never copy kmsg, properties, EFS files or arbitrary vendor messages.
    radio = work / "radio"
    exchange_report(radio, destination)
    # This file is written only by the host after filtering the 4 KiB tail.
    with (destination / "cp-log.txt").open("x") as out:
        lines = list(file_lines(radio / "cp-log"))
        print("\n".join(lines) or "CP log unavailable", file=out)
    with (destination / "stages.txt").open("x") as out:
        for stage in ("prepare", "init", "binder", "services", "radio"):
            folder = work / stage
            print(f"[{stage}]", file=out)
            if (work / ("prepared" if stage == "prepare" else stage + "-ok")).is_file():
                print("passed", file=out)
            for event in radio_messages(folder / "output"):
                print(event, file=out)
            if (folder / "report/held").is_file():
                print("manager hold completed", file=out)
        for marker in ("custos-ready", "report/nv-request", "control/nv-verified", "control/nv-denied",
                       "report/started", "stable", "watch-failed", "control/stop"):
            if (radio / marker).is_file():
                print(marker, file=out)
        for line in file_lines(radio / "finished"):
            if re.fullmatch(r"[0-9]{1,3}", line):
                print("supervisor exit", line, file=out)
        states = r"OFFLINE|BOOTING|ONLINE|CRASH_RESET|CRASH_EXIT|NV_REBUILDING|LOADER_DONE|RESET|SIM_ATTACH|SIM_DETACH|WATCHDOG|WDT_RESET|UNKNOWN"
        for line in file_lines(radio / "cp-watch"):
            if re.fullmatch(r"CP (?:state|watch stopped): (?:clock|deadline|sleep|" + states + ")", line):
                print(line, file=out)
        for line in file_lines(radio / "after-stop"):
            if re.fullmatch(states, line):
                print("CP after stop", line, file=out)
        if current_cp and re.fullmatch(states, current_cp):
            print("CP at diagnostics", current_cp, file=out)
    with (destination / "services.txt").open("x") as out:
        print("[services]", file=out)
        report_samples(work / "services", ["services"], out)
        print("[radio]", file=out)
        report_samples(radio, ["stop"], out)
    with (destination / "trace.txt").open("x") as out:
        # The verifier writes only fixed reasons to this host-only file.
        if (radio / "nv-result").is_file():
            verdict = next(file_lines(radio / "nv-result"), "verifier unavailable or timed out")
            print("Host verdict:", verdict, file=out)
        for line in trace_summary(radio / "strace"):
            print(line, file=out)
    with (destination / "clients.txt").open("x") as out:
        for row in thread_report(radio / "report/threads"):
            print(row, file=out)
        for name in ("rild", "cbd", "kmsg"):
            events = Counter()
            source = radio / "kmsg" if name == "kmsg" else radio / "clients" / (name + ".log")
            for line in file_lines(source):
                if name == "rild" and (message := oes_message(line)):
                    print(message, file=out)
                for event in ("RIL_Init[", "RIL_Init RIL_register completed", "AIDL service success",
                              "device open fails. fd is -1", "InitNvOffset", "End Of TOC",
                              "MakeDefaultCoreInfoList", "make default core", "can't open a phone image",
                              "Modem boot failure", "NV validation", "Prepare arguments", "Power on CP",
                              "Send CP image", "SINOPIA_FAULT", "avc: denied", "Failed to set property",
                              "Could not set property", "property_service", "Boot up process done",
                              "IO channel write error", "ProcessTimeout", "completed IPC received",
                              "MODEM not Online", "DoHandleModemReset", "OpenSystemInfoNode",
                              "SendDrkCpInfo", "IpcTxEventDrkCpInfo", "IpcTxCfrmOesDrkCpInfo",
                              "IpcRxOesDrkCpInfo", "OES_DRK_CP_INFO", "OES_CASS", "IpcTxEventCass",
                              "IpcRxOesCass", "OemOesEventCass", "WriteEidFile", "SetTextToFile Error",
                              "ProcessNvWrite", "SendRfsMessage",
                              "RFS frame", "OnPhonePowerUp", "RadioStateChangedHandler"):
                    if event in line:
                        events[event] += 1
            for event, total in events.items():
                print(f"{name} {event} x{total}", file=out)


def report_samples(path, points, out):
    safe = re.compile(
        r"(?:(?:init|servicemanager|SimConfig|NetworkConfig|rild|cbd): (?:alive|not started|exit=[0-9]{1,3})|"
        r"(?:rild|cbd) stopped: exit=[0-9]{1,3}|"
        r"vendor\.cbd\.boot_done: (?:0|1|unset|failed)|manager|(?:radio|binder) services: [0-9]{1,3}|"
        r"CPIF guard: boot admitted once; dump, power off and retry refused|"
        r"service list: failed|(?:android|vendor\.samsung)\.hardware\.radio\."
        r"(?:config|data|messaging|modem|network|sap|sim|voice|bridge|channel|phonebook|ims|satellite|simlock|diags)"
        r"\.I(?:Sap|(?:Seh)?Radio[A-Za-z]{1,24})/(?:slot[1-9]|default|epdgd2?|imsd2?))"
    )
    exit_code = re.compile(r"exit=([0-9]+)$")
    samples = ["guard", "config"]
    if "stop" in points or "failure" in points:
        samples.extend(("atstartup", "at7", "at12", "at30", "at60", "atfailure", "stop"))
    else:
        samples.extend("at" + point for point in points)
    counted = False
    for item in samples:
        sample = path / "report" / item
        if not sample.is_file():
            continue
        print(f"{item}:", file=out)
        for raw in file_lines(sample):
            if safe.fullmatch(raw):
                counted |= raw.startswith("radio services:")
                status = exit_code.search(raw)
                if status and 128 < int(status[1]) <= 192:
                    raw += f" ({signal_name(int(status[1]) - 128)})"
                print(f"  {raw}", file=out)
    if not counted:
        print("radio services: unknown (no complete sample)", file=out)


def radio_report(path, points):
    report_samples(path, points, sys.stdout)
    if (path / "reason").is_file():
        print("CP crash reason:", next(file_lines(path / "reason"), "unavailable"))
    errors = re.compile(r"error|fail|denied|fatal|not found|no such|cannot|can't|abort|crash|timeout", re.IGNORECASE)
    for name in ("guard", "logger", "servicemanager", "SimConfig", "NetworkConfig", "rild", "cbd"):
        logfile = path / "clients" / f"{name}.log"
        if not logfile.is_file():
            continue
        lines, crashes = [], []
        for is_crash, line in read_log(logfile):
            if re.search(r"\beid\b|WriteEidFile|SetTextToFile", line, re.IGNORECASE):
                if errors.search(line):
                    line = "Private file operation failed"
                else:
                    continue
            if re.search(r"mps[_ ]?code", line, re.IGNORECASE):
                if errors.search(line):
                    line = "MPS file operation failed"
                else:
                    continue
            if is_crash:
                crashes.append(line)
            elif len(lines) < 5 and errors.search(line) and line not in lines:
                lines.append(line)
        if points != ["stop"]:
            print(f"{name} errors (first distinct lines):")
            print("\n".join(lines or ["[no matching errors]"]))
        for crash in crashes:
            print(f"{name}: {crash}")
    if path.name != "radio":
        trace_report(path / "strace")


def stage_report(label, path):
    latest = OrderedDict()
    for is_crash, line in read_log(path):
        if is_crash:
            print(f"{label}: {line}")
        elif line.strip():
            latest[line] = None
            latest.move_to_end(line)
            if len(latest) > 25:
                latest.popitem(last=False)
    print(f"{label} (last 25 distinct lines, identifiers redacted):")
    for line in latest or ("[no lines]",):
        print(line)


if __name__ == "__main__":
    if sys.argv[1] == "--load-custos":
        try:
            load_custos()
        except (OSError, RuntimeError) as error:
            sys.exit(f"custos: {error}")
    elif sys.argv[1] == "--tee-preflight":
        tee_preflight([Path(name) for name in sys.argv[2:]])
    elif sys.argv[1] == "--observe-tee":
        directory = Path(sys.argv[2])
        try:
            sys.exit(observe_tee(directory))
        except (OSError, ValueError):
            (directory / "control/stop").touch()
            sys.exit("TEE kernel or SRPMB observation incomplete")
    elif sys.argv[1] == "--tee-result":
        sys.exit(int(not tee_result(Path(sys.argv[2]))))
    elif sys.argv[1] == "--tee":
        tee_report(Path(sys.argv[2]))
    elif sys.argv[1] == "--observe-cp":
        observe_cp(Path(sys.argv[2]), Path(sys.argv[3]))
    elif sys.argv[1] == "--verify-nv":
        result = verify_nv(Path(sys.argv[2]), sys.argv[3])
        print(result)
        sys.exit(int(result != verified))
    elif sys.argv[1] == "--messages":
        for message in radio_messages(Path(sys.argv[2])):
            print(message)
    elif sys.argv[1] == "--diagnostics":
        diagnostics(Path(sys.argv[2]), Path(sys.argv[3]), *sys.argv[4:])
    elif sys.argv[1] == "--radio":
        radio_report(Path(sys.argv[2]), sys.argv[3:])
    else:
        stage_report("init kmsg", Path(sys.argv[1]))
        stage_report("stage log", Path(sys.argv[2]))
        if len(sys.argv) > 3:
            trace_report(Path(sys.argv[3]))

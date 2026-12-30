#!/usr/bin/python3 -B
# SPDX-License-Identifier: GPL-3.0-or-later
"""Attach the Sinopia trial to an unlocked GNOME session with a temporary keyboard."""
import contextlib
import fcntl
import json
import os
from pathlib import Path
import selectors
import signal
import struct
import subprocess
import sys
import time

from desktop_session import (
    BRIGHTNESS_ATTACH_ACK, BRIGHTNESS_ATTACH_FAILED, active_session, command, shell_attach_expression, user_command,
)

ESC, ENTER, LEFT_SHIFT, LEFT_ALT, CAPSLOCK, F2 = 1, 28, 42, 56, 58, 60

# Linux input-event-codes.h positions. The letter and digit rows are shared by both layouts.
SHARED = {letter: (start + index,) for row, start in
          (("qwertyuiop", 16), ("asdfghjkl", 30), ("zxcvbnm", 44), ("1234567890", 2))
          for index, letter in enumerate(row)}
SHARED.update({" ": (57,), ".": (52,)})
SYMBOLS = {
    "us": {"/": (53,), "'": (40,), ":": (LEFT_SHIFT, 39),
           "(": (LEFT_SHIFT, 10), ")": (LEFT_SHIFT, 11)},
    "it": {"/": (LEFT_SHIFT, 8), "'": (12,), ":": (LEFT_SHIFT, 52),
           "(": (LEFT_SHIFT, 9), ")": (LEFT_SHIFT, 10)},
}

EV_SYN, EV_KEY, EV_LED, LED_CAPSL = 0, 1, 17, 1
INPUT_EVENT = struct.Struct("@llHHi")
SETUP = struct.Struct("@HHHH80sI")


def request(number, size=0, direction=0):
    # _IOC from asm-generic/ioctl.h, used by arm64 and the laptop's x86_64 ABI.
    return (direction << 30) | (size << 16) | (ord("U") << 8) | number


def key_sequence(text, layout):
    mapping = SHARED | SYMBOLS[layout]
    return [mapping[character] for character in text]


def layout_for(sources, recent, per_window, options):
    sources = [tuple(source) for source in sources]
    if options:
        raise RuntimeError("Custom XKB options are unsupported by the automatic Shell attachment")
    if len(sources) > 1:
        if per_window:
            raise RuntimeError("The input source varies by window. Select one standard US or Italian layout")
        source = tuple(recent[0]) if recent else None
        if source not in sources:
            raise RuntimeError("Could not establish the active GNOME input source")
    else:
        # GNOME Shell 51 uses KeyboardManager.DEFAULT_LAYOUT (us) for an empty source list.
        source = sources[0] if sources else ("xkb", "us")
    if source[0] != "xkb" or source[1] not in SYMBOLS:
        raise RuntimeError("Only standard GNOME XKB input sources us and it are supported")
    return source[1]


def session_probe(layout_required):
    from gi.repository import Gio, GLib

    def call(name, path, interface, method, parameters=None):
        bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        return bus.call_sync(name, path, interface, method, parameters, None,
                             Gio.DBusCallFlags.NO_AUTO_START, 900, None)

    display = "org.gnome.Mutter.DisplayConfig"
    mode, = call(display, "/org/gnome/Mutter/DisplayConfig", "org.freedesktop.DBus.Properties",
                 "Get", GLib.Variant("(ss)", (display, "PowerSaveMode"))).unpack()
    saver = "org.gnome.ScreenSaver"
    shielded, = call(saver, "/org/gnome/ScreenSaver", saver, "GetActive").unpack()
    if mode != 0 or shielded:
        raise RuntimeError("The GNOME session must be unlocked with the display on")
    if not layout_required:
        return "ready"

    def settings(schema, key):
        return Gio.Settings.new(schema).get_value(key).unpack()

    if (not settings("org.gnome.shell", "development-tools")
            or settings("org.gnome.desktop.lockdown", "disable-command-line")
            or "<Alt>F2" not in settings("org.gnome.desktop.wm.keybindings", "panel-run-dialog")):
        raise RuntimeError("GNOME Looking Glass and the default Alt+F2 binding must be available")
    schema = "org.gnome.desktop.input-sources"
    return layout_for(*(settings(schema, key) for key in ("sources", "mru-sources", "per-window", "xkb-options")))


def require_desktop(session, uid, layout_required=True):
    if active_session() != (session, uid):
        raise RuntimeError("The active tablet session changed")
    details = command("loginctl", "show-session", session, "-p", "LockedHint", "-p", "Active", "-p", "Type")
    if not {"LockedHint=no", "Active=yes", "Type=wayland"}.issubset((details or "").splitlines()):
        raise RuntimeError("The active Wayland session must be unlocked")
    probe = subprocess.run(user_command(uid, sys.executable, "-B", str(Path(__file__).resolve()),
                                        "_probe" if layout_required else "_guard"),
                           text=True, capture_output=True, timeout=3, check=False)
    try:
        result = json.loads(probe.stdout)
    except ValueError:
        raise RuntimeError("Could not verify the GNOME display and input source") from None
    if probe.returncode:
        raise RuntimeError(result["error"])
    layout = result["layout"]
    if layout not in (SYMBOLS if layout_required else ("ready",)):
        raise RuntimeError("Could not verify the GNOME input source")
    return layout


@contextlib.contextmanager
def keyboard():
    device = Path("/dev/uinput")
    if not device.exists():
        device = Path("/dev/input/uinput")
    try:
        fd = os.open(device, os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError as error:
        raise RuntimeError("Cannot open uinput on the tablet") from error
    created = False
    try:
        for event_type in (EV_KEY, EV_LED):
            fcntl.ioctl(fd, request(100, 4, 1), event_type)
        # Declare a normal alphanumeric keyboard so udev classifies it as one.
        for code in (*range(ESC, CAPSLOCK + 1), F2):
            fcntl.ioctl(fd, request(101, 4, 1), code)
        fcntl.ioctl(fd, request(105, 4, 1), LED_CAPSL)
        fcntl.ioctl(fd, request(3, SETUP.size, 1), SETUP.pack(0x03, 0, 0, 1, b"Sinopia Shell attachment", 0))
        fcntl.ioctl(fd, request(1))
        created = True
        yield fd
    finally:
        try:
            if created:
                fcntl.ioctl(fd, request(2))
        finally:
            os.close(fd)


def caps_lock(fd):
    caps = False
    # Read only LED responses routed to this device by uinput. Never read a physical input node.
    while True:
        try:
            events = os.read(fd, INPUT_EVENT.size * 16)
        except BlockingIOError:
            return caps
        if not events:
            return caps
        for _, _, event, code, value in INPUT_EVENT.iter_unpack(events):
            if event == EV_LED and code == LED_CAPSL:
                caps = bool(value)


def chord(fd, keys):
    events = []
    for value, codes in ((1, keys), (0, reversed(keys))):
        for code in codes:
            events.append(INPUT_EVENT.pack(0, 0, EV_KEY, code, value))
        events.append(INPUT_EVENT.pack(0, 0, EV_SYN, 0, 0))
    buffer = b"".join(events)
    if os.write(fd, buffer) != len(buffer):
        raise RuntimeError("Incomplete virtual keyboard event")
    time.sleep(0.018)


def confirmed(fd, seconds=6):
    with selectors.DefaultSelector() as selector:
        selector.register(fd, selectors.EVENT_READ)
        if not selector.select(seconds):
            return False
        marker = os.read(fd, 1)
        if marker == BRIGHTNESS_ATTACH_FAILED:
            raise RuntimeError("GNOME Shell reported an error. Read shell_error in the trial report")
        return marker == BRIGHTNESS_ATTACH_ACK


def attach(check, guard, confirmation, expression, open_keyboard=keyboard, send=chord,
           delay=time.sleep, locked_caps=caps_lock):
    layout = check()
    line = key_sequence(expression, layout)
    with open_keyboard() as fd:
        delay(1)  # Allow udev, logind and the compositor to pick up the keyboard.

        def verify():
            if check() != layout:
                raise RuntimeError("The active input source changed during Shell attachment")

        verify()
        if locked_caps(fd):
            raise RuntimeError("Caps Lock is on. The Shell attachment sent no keys")
        ready = False
        try:
            send(fd, (LEFT_ALT, F2))
            delay(.3)
            verify()
            for keys in key_sequence("lg", layout):
                send(fd, keys)
            send(fd, (ENTER,))
            delay(.6)
            verify()
            for keys in line:
                send(fd, keys)
            send(fd, (ENTER,))
            ready = confirmed(confirmation)
            if not ready:
                raise RuntimeError("GNOME Shell did not confirm the brightness adapter within six seconds")
        finally:
            # Close only while the same unlocked session is exposed to keyboard input.
            # The layout is irrelevant to Escape.
            try:
                guard()
            except (OSError, RuntimeError, subprocess.SubprocessError):
                if ready:
                    raise
            else:
                send(fd, (ESC,))
                delay(.2)


def main():
    if sys.argv[1:] in (["_probe"], ["_guard"]):
        try:
            print(json.dumps({"layout": session_probe(sys.argv[1] == "_probe")}))
            return 0
        except RuntimeError as error:
            print(json.dumps({"error": str(error)}))
        except Exception:
            print(json.dumps({"error": "Could not read the GNOME session state"}))
        return 1
    if len(sys.argv) != 4 or os.geteuid() != 0 or os.environ.get("TABLET_JOURNAL_POLICY") != "trial":
        sys.exit("Run the named brightness trial through tablet-run.sh run --filtered-journal")
    session, uid = sys.argv[1], int(sys.argv[2])

    def stop(_signal, _frame):
        raise RuntimeError("Automatic Shell attachment was interrupted")

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        attach(lambda: require_desktop(session, uid), lambda: require_desktop(session, uid, False),
               sys.stdin.fileno(), shell_attach_expression(sys.argv[3]))
        return 0
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        print(f"Automatic Shell attachment failed. {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

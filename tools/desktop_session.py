# SPDX-License-Identifier: GPL-3.0-or-later
"""Run the tablet's desktop probes in the user session."""
from contextlib import contextmanager, ExitStack
from pathlib import Path
import pwd
import re
import secrets
import subprocess


def command(*args):
    try:
        done = subprocess.run(args, text=True, capture_output=True, timeout=2, check=True)
        return done.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def active_session():
    session = command("loginctl", "show-seat", "seat0", "-p", "ActiveSession", "--value")
    uid = command("loginctl", "show-session", session, "-p", "User", "--value") if session else None
    return session, int(uid) if uid and uid.isdecimal() else None


def user_command(uid, *argv):
    return ["runuser", "-u", pwd.getpwuid(uid).pw_name, "--", "env",
            "-u", "XDG_DATA_HOME", "-u", "XDG_ACTIVATION_TOKEN", "-u", "DESKTOP_STARTUP_ID",
            f"XDG_RUNTIME_DIR=/run/user/{uid}",
            f"DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/{uid}/bus", *argv]


POWER_SCHEMA = "org.gnome.settings-daemon.plugins.power"

BRIGHTNESS_ATTACH_ACK = b"\x01"
BRIGHTNESS_ATTACH_FAILED = b"\x02"


def shell_attach_expression(path):
    if not re.fullmatch(r"/run/sinopia[0-9a-f]{12}a\.js", str(path)):
        raise ValueError("Invalid temporary Shell adapter path")
    return f"await (await import('{Path(path).as_uri()}')).attach()"


@contextmanager
def shell_module_links(kit, directory=Path("/run")):
    nonce = secrets.token_hex(6)
    with ExitStack() as stack:
        links = []
        for suffix, name in (("a", "brightness-shell.js"), ("g", "unlock-guide.js")):
            link = directory / f"sinopia{nonce}{suffix}.js"
            link.symlink_to(kit / name)
            stack.callback(link.unlink, missing_ok=True)
            links.append(link)
        yield tuple(links)

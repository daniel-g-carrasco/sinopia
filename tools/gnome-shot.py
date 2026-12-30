#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Save a picture of the GNOME session on the tablet. Usage: gnome-shot.py <file.png>

Run it inside the tablet's system, as the session's user, and give a path that user can write.
GNOME Shell takes the picture itself, and only for the program that owns the D-Bus name
org.gnome.Screenshot, so this takes that name for the length of the call.

The picture is what the compositor drew, not what the panel shows, and it holds whatever is on
the screen: keep it out of the repository.
"""
import os
import sys

from gi.repository import Gio, GLib

SHELL = ("org.gnome.Shell.Screenshot", "/org/gnome/Shell/Screenshot", "org.gnome.Shell.Screenshot")
SECONDS = 12


def main():
    if len(sys.argv) != 2 or sys.argv[1].startswith("-"):
        sys.exit(__doc__.strip())
    target = os.path.abspath(sys.argv[1])
    if os.path.exists(target):
        sys.exit(f"{target} exists already: nothing is overwritten")
    runtime = os.environ.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    os.environ.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path={runtime}/bus")

    loop = GLib.MainLoop()
    outcome = []

    def acquired(bus, _name):
        arguments = GLib.Variant("(bbs)", (False, False, target))  # no pointer, no flash
        try:
            taken, written = bus.call_sync(*SHELL, "Screenshot", arguments, None, 0, SECONDS * 1000, None).unpack()
            outcome.append(None if taken else "GNOME Shell did not take the picture")
            if taken:
                print(written)
        except GLib.Error as error:
            outcome.append(error.message)
        loop.quit()

    def refused(_bus, _name):
        outcome.append("the name org.gnome.Screenshot is taken or the session bus is not there")
        loop.quit()

    Gio.bus_own_name(Gio.BusType.SESSION, "org.gnome.Screenshot", Gio.BusNameOwnerFlags.NONE, None, acquired, refused)
    GLib.timeout_add_seconds(SECONDS + 2, loop.quit)
    loop.run()
    sys.exit(outcome[0] if outcome else "no answer")


if __name__ == "__main__":
    main()

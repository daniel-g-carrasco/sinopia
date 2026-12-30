#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Put into a system what the GNOME session needs from this tablet: the scheduler's hint for the
# compositor and the display scale every user and the login screen start with.
# Usage: install.sh [root of the system, default /]
# Needs uclampset (util-linux). It takes effect when GNOME Shell next starts, for every user,
# the login screen included. The hint goes to every instance of the unit: GNOME 48 names the
# session's "wayland", GNOME 51 "user".
set -e
here=$(dirname "$0")
root=${1:-/}
install -D -m 644 "$here/50-sinopia-cpu.conf" \
    "$root/usr/lib/systemd/user/org.gnome.Shell@.service.d/50-sinopia-cpu.conf"
install -D -m 644 "$here/monitors.xml" "$root/etc/xdg/monitors.xml"

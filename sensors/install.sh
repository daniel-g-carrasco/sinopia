#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Put sinopia-sensors into a system. Usage: install.sh [root of the system, default /]
# Needs python3 with PyGObject (python3-gobject) in that system. The service is enabled, not
# started: restart, or systemctl daemon-reload && systemctl reload dbus && systemctl start sinopia-sensors
set -e
here=$(dirname "$0")
root=${1:-/}
install -D -m 755 "$here/sinopia-sensors" "$root/usr/libexec/sinopia-sensors"
install -D -m 644 "$here/sinopia-sensors.service" "$root/usr/lib/systemd/system/sinopia-sensors.service"
install -D -m 644 "$here/sinopia-sensors.conf" "$root/usr/share/dbus-1/system.d/sinopia-sensors.conf"
systemctl --root="$root" enable sinopia-sensors

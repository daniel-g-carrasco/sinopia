#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Put the support for touch, pen and power key into a system.
# Usage: install.sh [root of the system, default /]
# Needs in that system: python3 with PyGObject, GNOME. Here: systemd-hwdb and
# glib-compile-schemas. The services are enabled, not started: restart afterwards.
set -e
here=$(dirname "$0")
root=${1:-/}
install -D -m 644 "$here/60-sinopia-panel.hwdb" "$root/etc/udev/hwdb.d/60-sinopia-panel.hwdb"
for rules in 70-sinopia-power-key.rules 81-sinopia-panel.rules; do
    install -D -m 644 "$here/$rules" "$root/etc/udev/rules.d/$rules"
done
install -D -m 755 "$here/sinopia-screen-input" "$root/usr/libexec/sinopia-screen-input"
install -D -m 644 "$here/sinopia-screen-input.service" \
    "$root/usr/lib/systemd/system/sinopia-screen-input.service"
install -D -m 755 "$here/sinopia-power-key" "$root/usr/libexec/sinopia-power-key"
install -D -m 644 "$here/sinopia-power-key.service" \
    "$root/usr/lib/systemd/user/sinopia-power-key.service"
install -D -m 644 "$here/50-sinopia-power-key.conf" \
    "$root/usr/lib/systemd/logind.conf.d/50-sinopia-power-key.conf"
install -D -m 644 "$here/50-sinopia-power.gschema.override" \
    "$root/usr/share/glib-2.0/schemas/50-sinopia-power.gschema.override"
systemd-hwdb --root="$root" update
glib-compile-schemas "$root/usr/share/glib-2.0/schemas"
systemctl --root="$root" enable sinopia-screen-input
systemctl --root="$root" --global enable sinopia-power-key

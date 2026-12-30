#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Put sinopia-wifi into a system. Usage: install.sh [root of the system, default /]
# Needs python3 and the time zone data in that system. The country is taken from the
# time zone; to say it outright, write its two letters into /etc/sinopia/wifi-country. The service
# is enabled, not started: restart, or systemctl daemon-reload && systemctl start sinopia-wifi
set -e
here=$(dirname "$0")
root=${1:-/}
install -D -m 755 "$here/sinopia-wifi" "$root/usr/libexec/sinopia-wifi"
install -D -m 644 "$here/sinopia-wifi.service" "$root/usr/lib/systemd/system/sinopia-wifi.service"
install -D -m 644 "$here/61-sinopia-wifi.rules" "$root/usr/lib/udev/rules.d/61-sinopia-wifi.rules"
systemctl --root="$root" enable sinopia-wifi

#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Put sinopia-bluetooth into a system. Usage: install.sh [root of the system, default /]
# Needs python3 in that system (and BlueZ to use the controller afterwards). If the patched driver scsc_bt.ko lies next to this
# script, it is installed too; it is built by "kernel/modules.sh video" with
# kernel/patch/bluetooth-public-address.patch and is never part of this repository. The service is
# enabled, not started: restart, or systemctl daemon-reload && systemctl start sinopia-bluetooth
set -e
here=$(dirname "$0")
root=${1:-/}
install -D -m 755 "$here/sinopia-bluetooth" "$root/usr/libexec/sinopia-bluetooth"
install -D -m 644 "$here/sinopia-bluetooth.service" "$root/usr/lib/systemd/system/sinopia-bluetooth.service"
[ ! -f "$here/scsc_bt.ko" ] || install -D -m 644 "$here/scsc_bt.ko" "$root/usr/lib/sinopia/scsc_bt.ko"
systemctl --root="$root" enable sinopia-bluetooth

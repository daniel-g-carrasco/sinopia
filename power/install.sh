#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Put the charge limit into a system. Usage: install.sh [root of the system, default /]
# Needs UPower, and the battery driver built with
# kernel/patch/battery-charge-control-end-threshold.patch (the probe loads it). The limit is
# switched on in GNOME's Settings, Power, "Preserve Battery Health", or with
#   busctl call org.freedesktop.UPower /org/freedesktop/UPower/devices/battery_battery \
#       org.freedesktop.UPower.Device EnableChargeThreshold b true
# and UPower remembers it across restarts. It takes effect when udev next reads its rules:
# restart the tablet.
set -e
here=$(dirname "$0")
root=${1:-/}
install -D -m 644 "$here/60-sinopia-battery.rules" "$root/usr/lib/udev/rules.d/60-sinopia-battery.rules"

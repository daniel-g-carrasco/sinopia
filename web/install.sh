#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Put into a system what lets WebKitGTK (GNOME Web, and every program that shows a page with
# it) run on this tablet's processor: see sinopia-webkit-bti; and what keeps GNOME Web from
# ending a page over a warning of the video decoder: see 60-sinopia-web.conf.
# Usage: install.sh [root of the system, default /]
# Needs python3 and a /usr that can be written. The first part is only for a distribution
# whose WebKitGTK is marked for BTI (openSUSE Leap 16.1 is): "sinopia-webkit-bti --check"
# says. The service is enabled, not started: restart, or run /usr/libexec/sinopia-webkit-bti
# once. The second takes effect at the next login.
# DEFER_WEBKIT_BTI=1 leaves the write to /usr for a future package build.
set -eu
here=$(dirname "$0")
root=${1:-/}
install -D -m 755 "$here/sinopia-webkit-bti" "$root/usr/libexec/sinopia-webkit-bti"
install -D -m 644 "$here/sinopia-webkit-bti.service" "$root/usr/lib/systemd/system/sinopia-webkit-bti.service"
install -D -m 644 "$here/60-sinopia-web.conf" "$root/usr/lib/environment.d/60-sinopia-web.conf"
if [ "${DEFER_WEBKIT_BTI:-0}" != 1 ]; then
    systemctl --root="$root" enable sinopia-webkit-bti
fi

#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Put the cap on the journal's size into a system. Usage: install.sh [root of the system, default /]
# It takes effect at the next start of systemd-journald, which then deletes the oldest
# entries beyond the cap.
set -e
here=$(dirname "$0")
root=${1:-/}
install -D -m 644 "$here/50-sinopia.conf" "$root/usr/lib/systemd/journald.conf.d/50-sinopia.conf"

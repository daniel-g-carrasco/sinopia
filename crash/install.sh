#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Put into a system what keeps the traces of a crash: a line in the kernel log and a core
# file. Usage: install.sh [root of the system, default /]
# It takes effect at the next start, or with
#   systemd-tmpfiles --create sinopia-cores.conf && sysctl --system
# To read a core: sinopia-backtrace (needs gdb).
set -e
here=$(dirname "$0")
root=${1:-/}
install -D -m 644 "$here/50-sinopia-crash.conf" "$root/usr/lib/sysctl.d/50-sinopia-crash.conf"
install -D -m 644 "$here/sinopia-cores.conf" "$root/usr/lib/tmpfiles.d/sinopia-cores.conf"
install -D -m 755 "$here/sinopia-backtrace" "$root/usr/bin/sinopia-backtrace"

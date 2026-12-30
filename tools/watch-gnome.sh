#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Watch the GNOME session on the tablet for stalls. Run it inside the tablet's system, as the
# session's user, from a folder that user can read.
#
#   watch-gnome.sh watch [seconds]            every second: response time of gnome-shell and of
#                                             Settings, disk and CPU pressure, busiest process.
#                                             Leave it running while the tablet is in use.
#   watch-gnome.sh panels [pause] [rounds]    opens Settings and switches panel every "pause"
#                                             seconds, measuring the same responses.
#
# The response time is that of an empty D-Bus call: it tells whether the program's main loop is
# stuck, not whether drawing is smooth. "X<n>" means no answer within 8 seconds.
U=$(id -u)
export XDG_CURRENT_DESKTOP=GNOME XDG_SESSION_TYPE=wayland WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-wayland-0}
export XDG_RUNTIME_DIR=/run/user/$U DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$U/bus

ms() { echo $(( $(date +%s%N) / 1000000 )); }

# response <D-Bus name> <object>: milliseconds, or X and the exit code.
response() {
    t=$(ms)
    timeout 8 gdbus call --session --dest "$1" --object-path "$2" \
        --method org.freedesktop.DBus.Peer.Ping > /dev/null 2>&1
    r=$?
    [ $r = 0 ] && echo $(( $(ms) - t )) || echo "X$r"
}
shell() { response org.gnome.Shell /org/gnome/Shell; }
app() { pgrep -x gnome-control-c > /dev/null && response org.gnome.Settings /org/gnome/Settings || echo -; }
disk() { awk '/^full/{print $2}' /proc/pressure/io; }

case "$1" in
watch)
    n=${2:-1800}
    while [ "$n" -gt 0 ]; do
        cpu=$(awk '/^some/{print $2}' /proc/pressure/cpu)
        top=$(ps -eo pcpu,comm --sort=-pcpu --no-headers | head -1 | tr -s ' ')
        echo "$(date +%T) shell=$(shell) app=$(app) disk_$(disk) cpu_$cpu top=$top"
        sleep 1; n=$((n - 1))
    done
    ;;
panels)
    pause=${2:-0.3}; rounds=${3:-2}
    echo "disk before: $(disk)"
    gnome-control-center wifi > /dev/null 2>&1 &
    sleep 6
    echo "start: app $(app) shell $(shell)"
    while [ "$rounds" -gt 0 ]; do
        for p in network bluetooth display sound power multitasking appearance applications \
                 notifications search sharing mouse keyboard universal-access privacy system wifi; do
            t=$(ms); timeout 10 gnome-control-center $p > /dev/null 2>&1; rc=$?
            echo "$p: command $(( $(ms) - t )) rc$rc app $(app) shell $(shell)"
            sleep "$pause"
        done
        rounds=$((rounds - 1))
    done
    echo "end: app $(app) shell $(shell), disk $(disk)"
    ;;
*)
    sed -n '3,14p' "$0"; exit 2
    ;;
esac

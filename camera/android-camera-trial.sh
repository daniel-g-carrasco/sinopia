#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# One local tablet trial. Usage: sh camera/android-camera-trial.sh rear /run/NEW_NAME
# Wait for READY, then have the owner create the empty file NEW_NAME/consent.
set -eu
umask 077
ulimit -c 0
repo=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
# shellcheck source=camera/android-camera-host.sh
. "$repo/camera/android-camera-host.sh"
work=/run/sinopia-$trial_name
out=${2:-}
armed=0
logging=0
steps='requirements prepare init binder camera-services list-nodes camera-list frame-nodes consent camera-frame stop reports clean efs'
codes=
active=

fail() {
    printf 'camera trial: %s\n' "$1" >&2
    exit 1
}

record() {
    printf '%s\n' "$1"
    if [ "$logging" = 1 ]; then printf '%s\n' "$1" >> "$out/run.txt"; fi
}

step() {
    active=$1
    shift
    printf '== %s\n' "$active"
    code=0
    "$@" || code=$?
    codes="$codes $active=$code"
    record "$active=$code"
    active=
    return "$code"
}

stage() {
    sh "$repo/camera/android-root.sh" "$@"
}

efs_read_only() {
    [ "$(blockdev --getro /dev/by-name/efs)" = 1 ]
}

requirements() (
    [ "$#" -eq 2 ] || fail 'expected SIDE /run/NEW_NAME'
    case $out in /run/*) ;; *) fail 'use a new directory directly under /run' ;; esac
    case ${out#/run/} in ''|*[!A-Za-z0-9._-]*|.|..) fail 'invalid result name' ;; esac
    [ "$out" != "$work" ] && [ ! -e "$out" ] && [ ! -L "$out" ] || fail 'result path unavailable'
    (cd "$repo" && sha256sum -c SHA256SUMS) || return 1
    stage camera-preflight || return $?
    for tool in strace bwrap timeout install python3; do
        command -v "$tool" >/dev/null || fail "missing $tool"
    done
    camera_nodes camera-frame "" "$SINOPIA_CAMERA" >/dev/null || fail 'invalid camera selection'
    if [ "${SINOPIA_CAMERA_FORMAT:-yuv}" = jpeg ]; then
        [ -x /usr/bin/gst-launch-1.0 ] || fail 'missing GStreamer'
        python3 -I -c 'import runpy,sys; runpy.run_path(sys.argv[1])["plugins"]("jpeg")' \
            "$repo/camera/android-camera-png.py" || return 1
    fi
    efs_read_only || fail 'EFS is not read-only'
    for point in /efs /mnt/vendor/efs; do
        status=0
        findmnt -rn -M "$point" >/dev/null || status=$?
        [ "$status" = 1 ] || fail 'expected an unmounted EFS path'
    done
    mkdir -m 0700 "$out"
)

nodes() (
    mode=$1
    [ -f "$work/$2-ok" ] || fail 'previous stage not confirmed'
    make_camera_nodes
)

consent() {
    [ ! -e "$out/consent" ] && [ ! -L "$out/consent" ] || return 2
    read -r start _ < /proc/uptime || return 1
    limit=120
    deadline=$((${start%.*} + limit))
    if [ "${SINOPIA_CAMERA_STREAM-0}" = 1 ]; then
        (set -C; camera_angle > "$out/sensor") || return 1
    fi
    (set -C; : > "$out/ready") || return 1
    outputs=${SINOPIA_CAMERA_BURST-1}
    if [ "${SINOPIA_CAMERA_SESSION-0}" = 1 ]; then
        outputs="0..$session_max_shots"
        if [ "${SINOPIA_CAMERA_STREAM-0}" = 1 ]; then
            outputs="video up to $((video_seconds * session_video_fps)) frames in $video_seconds s, fps=${SINOPIA_CAMERA_FPS:-auto}"
        fi
        printf 'Resident session, sensor active after approval. Idle %ss, request window %ss.\n' \
            "$session_idle_seconds" "${video_seconds:-$session_max_seconds}"
    fi
    printf 'Outputs=%s format=%s camera=%s size=%s template=%s\n' "$outputs" "${SINOPIA_CAMERA_FORMAT:-yuv}" "$(camera_selection)" \
        "${SINOPIA_CAMERA_SIZE:-preview}" "${SINOPIA_CAMERA_TEMPLATE:-preview}"
    printf 'EV steps=%s NR=%s edge=%s\n' "${SINOPIA_CAMERA_EV-default}" "${SINOPIA_CAMERA_NR:-default}" "${SINOPIA_CAMERA_EDGE:-default}"
    if [ "${SINOPIA_CAMERA_FORMAT:-yuv}" = jpeg ]; then
        printf 'Clockwise device angle: %s degrees\n' "${SINOPIA_CAMERA_ANGLE-0}"
    fi
    if [ "${SINOPIA_CAMERA_TEMPLATE:-preview}" = still ]; then
        printf 'Metering previews before capture: up to %s frames in %s s\n' "$focus_max_frames" "$focus_seconds"
    fi
    if [ "${SINOPIA_CAMERA_CONSENT-}" = pipe ]; then
        [ "${SINOPIA_CAMERA_SESSION-0}" = 1 ] || return 2
        printf 'READY for application approval (%s s)\n' "$limit"
        # Only the supervising process holds the write end. EOF means cancellation.
        timeout "$limit" sh -c 'IFS= read -r answer && [ "$answer" = approve ]' || return 1
        [ ! -e "$work/camera-list/control/stop" ] || return 1
        return 0
    fi
    printf 'READY %s/consent (%s s)\n' "$out" "$limit"
    while read -r now _ < /proc/uptime && [ "${now%.*}" -lt "$deadline" ]; do
        [ -z "${SINOPIA_CAMERA_VOLATILE-}" ] || [ ! -e "$SINOPIA_CAMERA_VOLATILE/commands/stop" ] || return 1
        if [ -e "$out/consent" ] || [ -L "$out/consent" ]; then
            [ ! -L "$out/consent" ] && [ -f "$out/consent" ] && [ ! -s "$out/consent" ] &&
                [ "$(stat -c '%u:%h' "$out/consent")" = 0:1 ] || return 2
            [ ! -e "$work/camera-list/control/stop" ] || return 1
            return 0
        fi
        [ ! -e "$work/camera-list/control/stop" ] || return 1
        sleep 1 || return 1
    done
    return 124
}

collect_reports() {
    # Only the host filter creates these directories. Never walk clients or /run.
    copied=0
    for name in services list frame; do
        src=$work/camera-$name/filtered
        [ -d "$src" ] || continue
        if [ "${SINOPIA_CAMERA_STREAM-0}" = 1 ]; then
            blocks=$(du -sk "$src") || return 1
            copied=$((copied + ${blocks%%[!0-9]*}))
            [ "$copied" -le "$((session_video_reports_mib * 1024))" ] || return 1
        fi
        [ ! -L "$src" ] && mkdir -m 0700 "$out/$name" || return 1
        for file in "$src"/*; do
            [ -f "$file" ] && [ ! -L "$file" ] || return 1
            case ${file##*/} in
                result.txt) [ "$name" = frame ] || return 1 ;;
                quality.txt) [ "$name" = list ] || return 1 ;;
                stage.txt|output.txt|services.txt|kmsg.txt|driver.txt|device-free.txt) ;;
                trace-filtered.txt|trace-before-signal.txt|stream.txt|abort.txt) ;;
                client-allocator.log|client-mapper.log|client-provider.log|client-servicemanager.log) ;;
                client-check.log|client-list.log|client-frame.log) ;;
                *) return 1 ;;
            esac
            (set -C; cat "$file" > "$out/$name/${file##*/}") || return 1
            if [ "$name/${file##*/}" = frame/client-frame.log ]; then
                camera_report --codes "$out/frame/client-frame.log" >> "$out/run.txt" || return 1
            fi
        done
    done
}

# shellcheck disable=SC2329 # Invoked by EXIT.
finish_trial() {
    result=$?
    trap - EXIT
    trap '' HUP INT TERM
    set +e
    if [ -n "$active" ]; then codes="$codes $active=$result"; fi
    if [ "$armed" = 1 ]; then
        step stop stage stop || result=1
        step reports collect_reports || result=1
        step clean stage clean || result=1
        step efs efs_read_only || result=1
    fi
    line=END
    for name in $steps; do
        value=skip
        for pair in $codes; do
            if [ "${pair%%=*}" = "$name" ]; then value=${pair#*=}; fi
        done
        line="$line $name=$value"
    done
    record "$line rc=$result"
    exit "$result"
}

trap finish_trial EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
trap '' PIPE
unset SINOPIA_CAMERA_VIDEO SINOPIA_TRACE SINOPIA_DIAG
SINOPIA_CAMERA=${1:-}
export SINOPIA_CAMERA SINOPIA_KEEP=1 SINOPIA_CAMERA_BATCH=1
step requirements requirements "$@"
logging=1
(set -C; : > "$out/run.txt")
armed=1
step prepare stage prepare "$repo/android-selinux.so"
step init stage init
step binder stage binder
export SINOPIA_DIAG=1
step camera-services stage camera-services
step list-nodes nodes camera-list camera-services
step camera-list stage camera-list
step frame-nodes nodes camera-frame camera-list
step consent consent
export SINOPIA_CAMERA_SESSION_OUT="$out"
step camera-frame stage camera-frame

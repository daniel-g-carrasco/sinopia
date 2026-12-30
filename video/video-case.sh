#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Named, single-player tablet video checks. Run through tools/tablet-run.sh.
set -euo pipefail
here=$(dirname "$(readlink -f "$0")")
suite=$here/browser-video-trials
probe=$here/mfc-decode-test
bench=$here/web-video-bench
fixture=$here/fixtures/320x240.h264
reference=$here/fixtures/320x240.nv12
choice=${1:?name of video trial}
shift
if [[ $choice != @(show|frame-study) && $# != 0 ]]; then exit 2; fi

case "$choice" in
    boot)
        systemctl is-system-running
        while read -r role node name; do
            test "$(cat "/sys/class/video4linux/${node##*/}/name")" = "$name"
            printf '%s %s %s\n' "$role" "$node" "$name"
        done < "$here/config/mfc-stateful/decoder-nodes.tsv"
        for name in /sys/class/video4linux/video*/name; do
            printf '%s %s\n' "${name%/name}" "$(cat "$name")"
        done ;;
    identity)
        "$bench" --session "$probe" --probe-node legacy
        "$bench" --session "$probe" --probe-node stateful
        decoder=$(awk '$1 == "stateful" { print $2 }' "$here/config/mfc-stateful/decoder-nodes.tsv")
        "$bench" --session python3 -I -B - "$decoder" <<'PY'
import errno
import os
import sys
try:
    fd = os.open(sys.argv[1], os.O_RDWR | os.O_CLOEXEC)
except OSError as error:
    if error.errno != errno.EOPNOTSUPP:
        raise
    print("blocking open rejected with ENOTSUP")
else:
    os.close(fd)
    sys.exit("blocking open was unexpectedly accepted")
PY
        ;;
    gst-elements)
        "$bench" --session gst-inspect-1.0 | awk '
            $2 ~ /^v4l2(h264|h265|vp8|vp9)dec:$/ { print; found[$2] = 1 }
            END { exit !(length(found) == 4) }' ;;
    gst-seek-h264|gst-seek-hevc|gst-seek-vp9)
        case "$choice" in
            gst-seek-h264) decode='qtdemux ! h264parse ! v4l2h264dec'; film=h264-720.mp4 ;;
            gst-seek-hevc) decode='qtdemux ! h265parse ! v4l2h265dec'; film=hevc-1080.mp4 ;;
            gst-seek-vp9) decode='matroskademux ! vp9parse ! v4l2vp9dec'; film=vp9-1080.webm ;;
        esac
        "$bench" --session timeout -k 3 90 "$here/gst-seek-test" --decode "$decode" "$here/films/$film" ;;
    web-h264-720p) exec "$suite" --legacy-web ;;
    firefox-h264-software) exec "$suite" --firefox-software ;;
    probe-fixed-nm12|probe-fixed-nv12)
        exec "$probe" "$fixture" --case fixed --capture "${choice##*-}" --memory mmap --reference "$reference" ;;
    probe-event-lifecycle|probe-seek-before-event)
        exec "$probe" "$fixture" --case "${choice#probe-}" --memory mmap --capture nv12 --reference "$reference" ;;
    probe-restart|probe-restart-capture|probe-chromium-reset|probe-chromium-reinitialize|probe-chromium-short-reinitialize)
        combined=$(mktemp)
        trap 'rm -f -- "$combined"' EXIT
        cat "$reference" > "$combined"
        if [[ $choice == probe-chromium-short-reinitialize ]]; then
            # 320×240 luma plus half as many interleaved chroma bytes.
            dd if="$reference" bs=$((320 * 240 * 3 / 2)) count=1 status=none >> "$combined"
        else
            cat "$reference" >> "$combined"
        fi
        "$probe" "$fixture" --case "${choice#probe-}" --memory mmap --capture nv12 --reference "$combined" ;;
    probe-chromium-destroy-output-first|probe-chromium-destroy-capture-first)
        exec "$probe" "$fixture" --case "${choice#probe-}" --memory mmap --capture nv12 --reference "$reference" ;;
    probe-change-reallocate)
        exec "$probe" "$here/fixtures/change.h264" --case change-reallocate --memory mmap --capture nv12 \
            --reference "$here/fixtures/change.nv12" --sizes 320x240 640x360 ;;
    suite) exec "$suite" ;;
    frame-study) exec "$suite" --frame-study "$@" ;;
    show) exec "$suite" --show "$@" ;;
    *)
        if "$suite" --list | grep -Fx "$choice" >/dev/null; then exec "$suite" --case "$choice"; fi
        echo 'Unknown video trial' >&2
        exit 2 ;;
esac

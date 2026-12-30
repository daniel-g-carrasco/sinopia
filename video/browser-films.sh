#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Make the matrix clips on the encoder host. Usage: browser-films.sh [directory]
# Use SINOPIA_CODECS and SINOPIA_HEIGHTS as for browser-matrix.sh.
set -eu
here=$(dirname "$(readlink -f "$0")")
dir=${1:-/run/films}
plan=$("$here/browser-matrix.sh" plan web)
mkdir -p "$dir"
printf '%s\n' "$plan" | while read -r _ clip; do
    height=${clip#*-}
    height=${height%.*}
    size=$((height * 16 / 9))x$height
    case "$clip" in
        h264-*) set -- libx264 -preset veryfast -c:a aac ;;
        hevc-*) set -- libx265 -preset ultrafast -x265-params pools=2:frame-threads=1 -tag:v hvc1 -c:a aac ;;
        vp9-*) set -- libvpx-vp9 -deadline realtime -cpu-used 8 -row-mt 1 -c:a libopus ;;
        av1-*) set -- libsvtav1 -preset 12 -svtav1-params lp=3 -c:a libopus ;;
    esac
    nice -n 19 ionice -c3 ffmpeg -nostdin -n -hide_banner -loglevel error -filter_threads 1 \
        -f lavfi -i "testsrc2=size=$size:rate=30" -f lavfi -i anullsrc=r=48000:cl=stereo \
        -t 20 -pix_fmt yuv420p -threads:v 3 -c:v "$@" -b:v 4M -b:a 96k "$dir/$clip"
    printf '%s\n' "$clip"
done

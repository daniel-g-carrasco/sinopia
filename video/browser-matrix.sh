#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Compare local films in the active Wayland session. Run as its user or root.
# Usage: browser-matrix.sh check | plan | run [gst|web|firefox|chromium|brave|vivaldi|ungoogled ...]
# See docs/browser-video-study.md for clips, limits and the meaning of the columns.
set -eu
here=$(dirname "$(readlink -f "$0")")
bench=$here/web-video-bench
films=${SINOPIA_FILMS:-/run/films}
seconds=${SINOPIA_SECONDS:-12}
mode=${1:-}
case "$mode" in
    check|plan|run) shift ;;
    *) echo "Use check, plan or run" >&2; exit 2 ;;
esac
case "$seconds" in ''|*[!0-9]*|0*) exit 2 ;; esac
[ "$seconds" -ge 10 ] || { echo 'Minimum window is 10 seconds' >&2; exit 2; }
[ "$#" -gt 0 ] || set -- gst web firefox chromium brave vivaldi ungoogled

session() { "$bench" --session "$@"; }
installed() {
    printf '%s\n' "$apps" | awk -v app="$1" '$1 == app && $2 == "stable" {print $3}'
}
if [ "$mode" != plan ]; then
    apps=$(session flatpak list --app --columns=application,branch,installation)
fi
if [ "$mode" = check ]; then
    uname -rm
    rpm -qa --qf '%{NAME} %{VERSION}-%{RELEASE}\n' |
        grep -Ei '^(epiphany |MozillaFirefox|chromium |Mesa |libwebkit|libjavascriptcore|gstreamer|libgstgl|libavcodec|ffmpeg)' || :
    if [ -x /usr/libexec/sinopia-webkit-bti ]; then
        /usr/libexec/sinopia-webkit-bti --check || :
    else
        echo 'BTI checker missing'
    fi
    session flatpak list --runtime --columns=application,branch,installation |
        grep -Ei 'Platform(\.GL\.|\.ffmpeg|\.codecs|[[:space:]])' || :
    session flatpak --gl-drivers
    session ffmpeg -hide_banner -decoders 2>/dev/null | grep v4l2m2m || :
    for name in /sys/class/video4linux/video*/name; do
        [ -r "$name" ] || continue
        node=/dev/$(basename "$(dirname "$name")")
        printf '%s %s\n' "$node" "$(cat "$name")"
        if [ "$(cat "$name")" = s5p-mfc-dec ]; then
            session test -r "$node" && session test -w "$node" && echo 'session: rw' || echo 'session: no rw'
            if command -v v4l2-ctl >/dev/null; then
                session v4l2-ctl -d "$node" -D --list-formats-out --list-formats || :
            else
                echo 'v4l2-ctl missing'
            fi
        fi
    done
fi

run_one() {
    label=$1
    shift
    if [ "$mode" = plan ]; then
        printf '%s %s\n' "$label" "$clip"
        return
    fi
    printf '%-18s %-14s ' "$label" "$clip"
    if ! session test -r "$films/$clip"; then
        echo 'missing clip'
        return
    fi
    if [ "$kind" != gst ] && [ "$kind" != web ]; then
        profile=$(session sh -ec 'mktemp -d "$XDG_RUNTIME_DIR/sinopia-profile.XXXXXXXX"')
    fi
    if [ "$scope" != rpm ]; then
        set -- flatpak run "--$scope" --branch=stable
        if [ "$kind" != web ]; then set -- "$@" "--filesystem=xdg-run/${profile##*/}"; fi
        if [ "${SINOPIA_ALL_DEVICES:-0}" = 1 ]; then set -- "$@" --device=all; fi
        case "${SINOPIA_GL:-}" in
            xclipse|host)
                gl=/usr/lib/aarch64-linux-gnu/GL/$SINOPIA_GL
                set -- "$@" "--env=VK_DRIVER_FILES=$gl/vulkan/icd.d/xclipse.json" \
                    "--env=DRIRC_CONFIGDIR=$gl/drirc.d" --env=LIBGL_DEBUG=verbose ;;
            '') ;;
            *) exit 2 ;;
        esac
        set -- "$@" "$app"
    fi
    if [ "$kind" = gst ]; then
        set -- "$@" -v playbin3 "uri=file://$films/$clip" \
            'video-sink=fpsdisplaysink text-overlay=false video-sink=glimagesink' audio-sink=fakesink
    elif [ "$kind" = web ]; then
        set -- "$@" --private-instance
    else
        if [ "$kind" = firefox ]; then
            set -- "$@" --no-remote --profile "$profile"
        else
            set -- "$@" --user-data-dir="$profile" --no-first-run --no-default-browser-check \
                --ozone-platform=wayland --autoplay-policy=no-user-gesture-required --enable-logging=stderr
            if [ "${SINOPIA_V4L2:-0}" = 1 ]; then
                set -- "$@" --use-gl=angle --use-angle=gl '--vmodule=v4l2*=3,video_decoder_pipeline*=3' \
                    --enable-features=AcceleratedVideoDecoder,PreferV4L2VideoAcceleration,AcceleratedVideoDecodeLinuxGL,AcceleratedVideoDecodeLinuxZeroCopyGL
            fi
        fi
    fi
    if [ "${SINOPIA_DIAG:-0}" = 1 ]; then
        umask 077
        mkdir -p "$here/out"
        SINOPIA_TRACE_DIR=$(mktemp -d "$here/out/$label-$clip.XXXXXXXX")
        export SINOPIA_TRACE_DIR
        printf '%s\n' "$SINOPIA_TRACE_DIR" >&2
    fi
    rc=0
    SINOPIA_MATRIX=$kind SINOPIA_FILMS=$films "$bench" "$seconds" "f=$clip" "$@" || rc=$?
    if [ "${SINOPIA_DIAG:-0}" = 1 ]; then
        # Reserve space for the first page events even if GStreamer is noisy.
        (
            grep -Ei 'GET |event=|exception|rejected|console=|error=|paused=' "$SINOPIA_TRACE_DIR/page.log" 2>/dev/null | head -10
            grep -hiE 'error|fail|warning|critical|denied|abort|killed|signal|segfault|core dump|SIG[A-Z]+|not.negotiated|missing|v4l2.*dec|autoplay|mutabl|recursion' \
                "$SINOPIA_TRACE_DIR/player.log" "$SINOPIA_TRACE_DIR/journal.log" 2>/dev/null | tail -20
        ) | cut -c1-400
    fi
    case "$rc" in
        0) ;;
        1) echo 'bench failed' ;;
        *) exit "$rc" ;;
    esac
}

[ "$mode" != run ] || printf '%-18s %-14s %s\n' player clip 'shown lost cpu-ms holder notes'
for kind do
    case "$kind" in
        gst) exe=gst-launch-1.0 app= ;;
        web) exe=epiphany app=org.gnome.Epiphany ;;
        firefox) exe=firefox app=org.mozilla.firefox ;;
        chromium) exe=chromium app=org.chromium.Chromium ;;
        brave) exe=brave-browser app=com.brave.Browser ;;
        vivaldi) exe=vivaldi app=com.vivaldi.Vivaldi ;;
        ungoogled) exe=ungoogled-chromium app=io.github.ungoogled_software.ungoogled_chromium ;;
        *) echo "Unknown player" >&2; exit 2 ;;
    esac
    scopes=
    if [ "$mode" = plan ]; then
        scopes=plan
    else
        if session sh -c 'command -v "$1" >/dev/null' sh "$exe"; then scopes=rpm; fi
        if [ -n "$app" ]; then scopes="$scopes $(installed "$app")"; fi
    fi
    if [ -z "${scopes# }" ]; then echo "$kind unavailable"; continue; fi
    for scope in $scopes; do
        if [ "$mode" = run ] && [ "${SINOPIA_SCOPE:-$scope}" != "$scope" ]; then continue; fi
        case "$scope" in rpm|user|system|plan) ;; *) continue ;; esac
        if [ "$mode" = check ]; then
            if [ "$scope" != rpm ]; then
                echo "$scope $app"
                session flatpak info "--$scope" --show-runtime --show-commit "$app//stable"
                session flatpak info "--$scope" --show-permissions "$app//stable" | grep '^devices=' || :
            fi
            continue
        fi
        for codec in ${SINOPIA_CODECS:-h264 hevc vp9 av1}; do
            case "$codec" in h264|hevc) ext=mp4 ;; vp9|av1) ext=webm ;; *) exit 2 ;; esac
            for height in ${SINOPIA_HEIGHTS:-720 1080 1440 2160}; do
                case "$height" in 720|1080|1440|2160) ;; *) exit 2 ;; esac
                clip=$codec-$height.$ext
                case "$scope" in
                    plan) run_one "$kind" ;;
                    *) run_one "$kind-$scope" "$exe" ;;
                esac
            done
        done
    done
done

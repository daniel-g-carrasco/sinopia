#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Compare local films in the active Wayland session. Run as its user or root.
# Usage: browser-matrix.sh check | plan | run [gst|web|firefox|chromium|brave|vivaldi|ungoogled ...]
# SINOPIA_V4L2=1 tries hardware decoding in Firefox and the Chromium family.
# SINOPIA_FFMPEG names a Firefox library directory in the session's XDG_RUNTIME_DIR.
# See docs/browser-video-study.md for clips, limits and the meaning of the columns.
set -eu
here=$(dirname "$(readlink -f "$0")")
bench=$here/web-video-bench
config=$here/config/mfc-stateful
films=${SINOPIA_FILMS:-/run/films}
seconds=${SINOPIA_SECONDS:-12}
mode=${1:-}
case "$mode" in
    check|plan|run) shift ;;
    *) echo "Use check, plan or run" >&2; exit 2 ;;
esac
case "$seconds" in ''|*[!0-9]*|0*) exit 2 ;; esac
[ "${SINOPIA_VIEW:-0}" = 1 ] || [ "$seconds" -ge 10 ] ||
    { echo 'Minimum measurement window is 10 seconds' >&2; exit 2; }
[ "$#" -gt 0 ] || set -- gst web firefox chromium brave vivaldi ungoogled

session() { "$bench" --session "$@"; }
installed() {
    printf '%s\n' "$apps" | awk -v app="$1" '$1 == app && $2 == "stable" {print $3}'
}
flatpak_devices() {
    session flatpak info "--$scope" --show-permissions "$app//stable" |
        awk '/^devices=/ { sub(/^devices=/, ""); print }'
}
node_path() { awk -v role="$1" '$1 == role { print $2 }' "$config/decoder-nodes.tsv"; }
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
    while read -r role node name; do
        printf '%s %s %s\n' "$role" "$node" "$name"
        session "$here/mfc-decode-test" --probe-node "$role" || :
    done < "$config/decoder-nodes.tsv"
fi

run_one() (
    label=$1
    shift
    if [ "$mode" = plan ]; then
        printf '%s %s\n' "$label" "$clip"
        return
    fi
    printf '%-18s %-14s ' "$label" "$clip"
    if ! session test -r "${SINOPIA_FILM_FILE:-$films/$clip}"; then
        echo 'missing clip'
        return
    fi
    role=
    expected_device=
    case "$kind:${SINOPIA_V4L2:-0}" in
        gst:*|web:*) role=legacy ;;
        *:1) role=stateful ;;
    esac
    if [ -n "$role" ]; then
        expected_device=$(node_path "$role")
        if [ "$kind" = firefox ] && [ -n "${SINOPIA_FFMPEG:-}" ]; then
            expected_device=${SINOPIA_V4L2_DEVICE:-$expected_device}
        fi
        if ! session "$here/mfc-decode-test" --probe-node "$role" --device "$expected_device" >/dev/null; then
            echo "wrong or unavailable decoder node ($role $expected_device)"
            return 2
        fi
    fi
    if [ "$kind" != gst ] && [ "$kind" != web ]; then
        profile=$(session sh -ec 'mktemp -d "$XDG_RUNTIME_DIR/sinopia-profile.XXXXXXXX"')
        keep_profile=no
        trap 'if [ "$keep_profile" = no ]; then session rm -rf -- "$profile"; fi' EXIT
    fi
    ffmpeg=
    if [ "$kind" = firefox ] && [ -n "${SINOPIA_FFMPEG:-}" ]; then
        case "$SINOPIA_FFMPEG" in .*|*[!A-Za-z0-9._-]*) echo 'invalid SINOPIA_FFMPEG' >&2; exit 2 ;; esac
        ffmpeg=${profile%/*}/$SINOPIA_FFMPEG
        case "$scope" in rpm) abi=63 ;; *) abi=61 ;; esac
        if ! session test -r "$ffmpeg/libavcodec.so.$abi"; then
            echo "missing private Firefox FFmpeg ABI $abi" >&2
            exit 2
        fi
    fi
    if [ "$scope" != rpm ]; then
        set -- flatpak run "--$scope" --branch=stable
        if [ "$kind" != web ]; then set -- "$@" "--filesystem=xdg-run/${profile##*/}"; fi
        if [ "${SINOPIA_ALL_DEVICES:-0}" = 1 ]; then
            case ";$(flatpak_devices);" in
                *';all;'*) ;;
                *) set -- "$@" --device=all ;;
            esac
        fi
        case "${SINOPIA_GL:-}" in
            xclipse|host)
                while IFS= read -r setting; do
                    case "$setting" in
                        *=*) setting=$(printf '%s\n' "$setting" | sed "s@/GL/xclipse/@/GL/$SINOPIA_GL/@")
                             set -- "$@" "--env=$setting" ;;
                    esac
                done < "$config/flatpak-gl.ini"
                set -- "$@" --env=LIBGL_DEBUG=verbose ;;
            '') ;;
            *) exit 2 ;;
        esac
        if [ -n "$ffmpeg" ]; then
            set -- "$@" "--filesystem=xdg-run/$SINOPIA_FFMPEG:ro" "--env=LD_LIBRARY_PATH=$ffmpeg"
            if [ -n "$expected_device" ]; then
                set -- "$@" "--env=SINOPIA_V4L2_DEVICE=$expected_device"
            fi
        fi
        set -- "$@" "$app"
    elif [ -n "$ffmpeg" ]; then
        if [ -n "$expected_device" ]; then
            set -- env "LD_LIBRARY_PATH=$ffmpeg" "SINOPIA_V4L2_DEVICE=$expected_device" "$@"
        else
            set -- env "LD_LIBRARY_PATH=$ffmpeg" "$@"
        fi
    fi
    if [ "$kind" = gst ]; then
        set -- "$@" -v playbin3 "uri=file://$films/$clip" \
            'video-sink=fpsdisplaysink text-overlay=false video-sink=glimagesink' audio-sink=fakesink
    elif [ "$kind" = web ]; then
        set -- "$@" --private-instance
    else
        if [ "$kind" = firefox ]; then
            if [ "${SINOPIA_V4L2:-0}" = 1 ]; then
                pref='' value=''
                case ${SINOPIA_FRAME_STUDY:-} in
                    copy|direct)
                        pref=media.ffmpeg.vaapi.force-surface-zero-copy
                        value=0
                        if [ "$SINOPIA_FRAME_STUDY" = direct ]; then value=1; fi ;;
                    queue) pref=media.video-queue.hw-accel-size; value=6 ;;
                esac
                session sh -ec '
                    cat > "$1/user.js"
                    if [ -n "$2" ]; then
                        printf "user_pref(\"%s\", %s);\n" "$2" "$3" >> "$1/user.js"
                    fi' sh "$profile" "$pref" "$value" < "$config/firefox-user.js"
            fi
            set -- "$@" --no-remote --profile "$profile"
        else
            set -- "$@" --user-data-dir="$profile" --no-first-run --no-default-browser-check \
                --ozone-platform=wayland --autoplay-policy=no-user-gesture-required --enable-logging=stderr
            if [ "${SINOPIA_V4L2:-0}" = 1 ]; then
                while IFS= read -r flag; do
                    set -- "$@" "$flag"
                done < "$config/chromium-v4l2.flags"
            fi
        fi
    fi
    if [ "${SINOPIA_DIAG:-0}" = 1 ]; then
        umask 077
        trace_root=${SINOPIA_TRACE_ROOT:-$here/out}
        mkdir -p "$trace_root"
        SINOPIA_TRACE_DIR=$(mktemp -d "$trace_root/$label-$clip.XXXXXXXX")
        export SINOPIA_TRACE_DIR
        printf '%s\n' "$SINOPIA_TRACE_DIR" >&2
    fi
    rc=0
    SINOPIA_MATRIX=$kind SINOPIA_FILMS=$films "$bench" "$seconds" "f=$clip${SINOPIA_QUERY:+&$SINOPIA_QUERY}" "$@" || rc=$?
    if [ "$rc" -eq 3 ]; then keep_profile=yes; fi
    if [ "${SINOPIA_DIAG:-0}" = 1 ] && [ "${SINOPIA_SUMMARY_ONLY:-0}" != 1 ]; then
        # Reserve space for the first page events even if GStreamer is noisy.
        (
            grep -Ei 'GET |event=|exception|rejected|console=|error=|paused=' "$SINOPIA_TRACE_DIR/page.log" 2>/dev/null | head -10
            grep -hiE 'error|fail|warning|critical|denied|abort|killed|signal|segfault|core dump|SIG[A-Z]+|not.negotiated|missing|v4l2.*dec|autoplay|mutabl|recursion' \
                "$SINOPIA_TRACE_DIR/player.log" "$SINOPIA_TRACE_DIR/journal.log" 2>/dev/null | tail -20
        ) | cut -c1-400
    fi
    case "$rc" in
        0) ;;
        1) echo 'bench failed'
           if [ "${SINOPIA_SUMMARY_ONLY:-0}" = 1 ]; then exit 1; fi ;;
        *) exit "$rc" ;;
    esac
)

[ "$mode" != run ] || [ "${SINOPIA_SUMMARY_ONLY:-0}" = 1 ] || printf '%-18s %-14s %s\n' player clip 'shown lost cpu-ms holder notes'
for kind do
    player=$(awk -v player="$kind" '$1 == player { print $2, $3 }' "$config/browser-packages.tsv")
    [ -n "$player" ] || { echo "Unknown player" >&2; exit 2; }
    exe=${player%% *}
    app=${player#* }
    [ "$app" != - ] || app=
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
                printf 'devices=%s\n' "$(flatpak_devices)"
            fi
            continue
        fi
        for codec in ${SINOPIA_CODECS:-h264 hevc vp9 av1}; do
            case "$codec" in h264|hevc) ext=mp4 ;; vp9|av1) ext=webm ;; *) exit 2 ;; esac
            for height in ${SINOPIA_HEIGHTS:-720 1080 1440 2160}; do
                case "$height" in 720|1080|1440|2160) ;; *) exit 2 ;; esac
                clip=$codec-$height.$ext
                if [ -n "${SINOPIA_FILM_FILE:-}" ]; then clip=film; fi
                case "$scope" in
                    plan) run_one "$kind" ;;
                    *) run_one "$kind-$scope" "$exe" ;;
                esac
            done
        done
    done
done

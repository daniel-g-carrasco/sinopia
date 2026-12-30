# SPDX-License-Identifier: GPL-3.0-or-later
# Camera profile for android-root.sh. Only the chosen character nodes enter.
# shellcheck shell=sh
# shellcheck disable=SC2034,SC2154 # Shared variables come from and return to android-root.sh.

# shellcheck source=camera/profile.sh
. "$repo/camera/profile.sh"

trial_name=camera
trial_vendor_paths=:/vendor/lib64/hw
trial_vendor_exports="namespace.default.visible = true"
trial_link_targets="$allocator $provider $mapper_library
/vendor/lib64/hw/camera.unihal.default.so /vendor/lib64/hw/camera.$camera_hardware.so"

# AYH3 presents three interfaces for the same front module. Never
# switch IDs on a failed request or if the selected interface is absent.
camera_selection() {
    case ${SINOPIA_CAMERA-rear} in
        front) printf '%s' front:1 ;;
        *) printf '%s' "${SINOPIA_CAMERA-rear}" ;;
    esac
}

# Before opening the device, use only the selected entry of the successful list.
camera_angle() {
    camera_report --angle "$work/camera-list/clients/cameras" "$(camera_selection)" "$@"
}

# Encode explicit overrides only. The client checks the selected ID's
# static characteristics before opening the device.
camera_controls() (
    case ${SINOPIA_CAMERA_EV-x} in
        x) [ -z "${SINOPIA_CAMERA_EV+x}" ] || return 2 ;;
        0) ;;
        *)
            digits=${SINOPIA_CAMERA_EV#-}
            case $digits in ''|0*|*[!0-9]*|???????????*) return 2 ;; esac ;;
    esac
    [ "${SINOPIA_CAMERA_NR-unset}" ] && [ "${SINOPIA_CAMERA_EDGE-unset}" ] || return 2
    codes=''
    for value in "${SINOPIA_CAMERA_NR-}" "${SINOPIA_CAMERA_EDGE-}"; do
        case $value in
            '') codes=${codes}x ;;
            OFF) codes=${codes}0 ;;
            FAST) codes=${codes}1 ;;
            HIGH_QUALITY) codes=${codes}2 ;;
            *) return 2 ;;
        esac
    done
    if [ "$codes" != xx ] || [ -n "${SINOPIA_CAMERA_EV+x}" ]; then
        printf ',%s%s' "$codes" "${SINOPIA_CAMERA_EV-x}"
    fi
)

# This list is the only source of hardware nodes and their guest owners.
# The list stage has no leader. The frame stage gets exactly one sensor.
camera_nodes() {
    case $1 in
        camera-services) ;;
        camera-list|camera-frame)
            [ -z "${2:-}" ] || return 2
            printf '%s\n' "dma_heap/system $allocator_uid heap" "video100 $camera_uid COMMON"
            [ "$1" = camera-frame ] || return 0
            selection=${3-rear}
            case $selection in
                rear|front) ;;
                rear:*|front:*)
                    case ${selection#*:} in ''|*[!0-9]*|??????*) return 2 ;; esac ;;
                *) return 2 ;;
            esac
            camera_controls >/dev/null || return 2
            size=${SINOPIA_CAMERA_SIZE:-preview}
            template=${SINOPIA_CAMERA_TEMPLATE:-preview}
            count=${SINOPIA_CAMERA_BURST-1}
            case $count in 1|2|4|8) ;; *) return 2 ;; esac
            case ${SINOPIA_CAMERA_SESSION-0} in
                0) ;;
                1) case "${SINOPIA_CAMERA_STREAM-0}:$template:$size:$count" in
                    0:still:full:1) ;;
                    1:preview:preview:1)
                        case $selection in rear|front|front:2) ;; *) return 2 ;; esac ;;
                    *) return 2 ;;
                esac ;;
                *) return 2 ;;
            esac
            case $size in full|preview) ;; *) return 2 ;; esac
            case $template in still|preview) ;; *) return 2 ;; esac
            if [ "$size:$template:$count" != preview:preview:1 ]; then
                case $selection in rear|rear:0|front|front:1|front:2) ;; *) return 2 ;; esac
            fi
            case ${SINOPIA_CAMERA_FORMAT:-yuv} in
                yuv) [ -z "${SINOPIA_CAMERA_ANGLE+x}" ] || return 2 ;;
                jpeg)
                    [ "$template:$size:$count" = still:full:1 ] || return 2
                    case ${SINOPIA_CAMERA_ANGLE-0} in 0|90|180|270) ;; *) return 2 ;; esac
                    printf 'video12 %s exynos-jpeg.0\n' "$camera_uid" ;;
                *) return 2 ;;
            esac
            # Both paths configure GDC1. Front output also needs GDC0.
            case ${selection%%:*} in
                rear) sensor=0; set -- 156 ;;
                front) sensor=1; set -- 156 155 ;;
            esac
            for number do
                printf 'video%s %s pablo-gdc:m2m\n' "$number" "$camera_uid"
            done
            printf 'video%s %s exynos-is-ss%s\n' "$((101 + sensor))" "$camera_uid" "$sensor"
            for index in 0 1 2; do
                printf 'video11%s %s CSTAT%s\nvideo24%s %s PDP%s\n' "$index" "$camera_uid" "$index" "$index" "$camera_uid" "$index"
            done
            index=12
            for engine in BYRP RGBP MCFP YUVP MCSC LME; do
                printf 'video%s0 %s %s\n' "$index" "$camera_uid" "$engine"
                index=$((index + 1))
            done
            for heap in system-uncached camera camera-uncached camerapool camerapool-uncached; do
                printf 'dma_heap/%s %s optional-heap\n' "$heap" "$allocator_uid"
            done
            ;;
        *) return 2 ;;
    esac
}

# Without a destination, validate the entire list before asking for consent.
make_camera_nodes() (
    config=${1:-}
    list=$(camera_nodes "$mode" "${SINOPIA_CAMERA_VIDEO:-}" "${SINOPIA_CAMERA-rear}") ||
        fail 'invalid camera selection or node override'
    if [ -n "$config" ]; then
        mkdir "$config/dev"
        mount -t tmpfs -o size=1M,mode=0700,noswap,nosuid,noexec tmpfs "$config/dev"
    fi
    printf '%s\n' "$list" | while read -r node group expected; do
        [ -n "$node" ] || continue
        path=/dev/$node
        if [ "$expected" = optional-heap ] && [ ! -e "$path" ] && [ ! -L "$path" ]; then continue; fi
        [ -c "$path" ] && [ ! -L "$path" ] || fail "required $node is absent"
        case $expected in
            heap|optional-heap) class=dma_heap ;;
            *) class=video4linux ;;
        esac
        sys=/sys/class/$class/${node##*/}
        numbers=$(stat -Lc '%t:%T' "$path")
        device=$((0x${numbers%:*})):$((0x${numbers#*:}))
        [ "$(cat "$sys/dev")" = "$device" ] || fail "device number mismatch for $node"
        case $class in
            video4linux) [ "$(cat "$sys/name")" = "$expected" ] || fail "unexpected video identity for $node" ;;
        esac
        [ -n "$config" ] || continue
        case $node in */*) mkdir -p "$config/dev/${node%/*}" ;; esac
        [ ! -e "$config/dev/$node" ] || fail "duplicate camera node: $node"
        mknod -m 0660 "$config/dev/$node" c "${device%:*}" "${device#*:}"
        chown "0:$group" "$config/dev/$node"
        printf '%s\n' "$node" >> "$config/nodes"
        printf 'camera node admitted: /dev/%s\n' "$node"
    done
)

verify_camera_vendor_tree() {
    [ "$(findmnt -rn -R "$vendor" -o TARGET)" = "$vendor" ] ||
        fail 'unexpected nested mount in vendor'
    special=$(find "$vendor" -xdev \( -type b -o -type c \) -print -quit)
    [ -z "$special" ] || fail 'unexpected device node in vendor'
}

camera_jpeg_capture() {
    [ "$mode" = camera-frame ] && [ "${SINOPIA_CAMERA_FORMAT:-yuv}" = jpeg ]
}

prepare_camera_binder() {
    [ -c "$1/hwbinder" ] || fail 'private HIDL Binder node is missing'
    chmod 0666 "$1/binder"
    # The BLOB client needs this private bus, never the DMA heap group.
    hidl_group=$camera_uid
    if camera_jpeg_capture; then
        hidl_group=$jpeg_gid
    elif [ "$mode" = camera-frame ]; then
        hidl_group=$allocator_uid
    fi
    chown "0:$hidl_group" "$1/hwbinder"
    chmod 0660 "$1/hwbinder"
}

# With umask 077 an implicit bwrap parent is 0700. A later --dir does
# not change it. Create searchable parents before every child mount.
camera_init_check() {
    if [ "$mode" != camera-services ]; then
        set -- --perms 0711 --dir /dev/dma_heap "$@"
    fi
    init_check "$mode" --perms 0711 --dir /trial/vendor "$@"
}

# ENN selects its SoC from the digits of ro.hardware. Match the stock
# camera HAL to the vendor model before passing that single init argument.
# run_camera_guest runs in a subshell, so the shared cmdline stays intact.
camera_frame_cmdline() {
    grep -Fxq "ro.soc.model=$camera_hardware" "$vendor/build.prop" ||
        fail 'camera hardware does not match vendor'
    trial_cmdline=$mode/cmdline
    base=$(cat "$work/cmdline") || return 1
    printf '%s androidboot.hardware=%s\n' "$base" "$camera_hardware" > "$work/$trial_cmdline"
}

run_camera_guest() (
    config=$work/$mode
    [ -x "$repo/camera/android-camera-exec" ] && [ -x "$repo/camera/android-camera-list" ] ||
        fail 'camera launcher or client missing'
    install -d -m 0755 "$config/data" "$config/data/vendor"
    install -d -m 0770 -o "$camera_uid" -g "$allocator_uid" "$config/data/vendor/camera"
    install -d -m 0700 -o "$camera_uid" -g "$camera_uid" \
        "$config/data/vendor/postprocess" "$config/data/vendor/postprocess/eraw" \
        "$config/data/vendor/postprocess/native"
    mkdir "$config/clients" "$config/empty" "$config/control"
    chmod 0555 "$config/empty"
    : > "$config/nodes"
    if [ "$mode" != camera-services ]; then
        make_camera_nodes "$config"
    fi
    # The stock provider also opens the vendor path. Both names reach
    # the same private bus and policy; there is no second manager.
    set -- --dev-bind "$work/binderfs/binder" /dev/binder \
        --symlink binder /dev/vndbinder \
        --dev-bind "$work/binderfs/hwbinder" /dev/hwbinder \
        --ro-bind "$repo/camera/profile.sh" /trial/camera-profile.sh \
        --ro-bind "$repo/camera/android-camera-exec" /trial/android-camera-exec \
        --ro-bind "$repo/camera/android-camera-list" /trial/vendor/android-camera-list \
        --bind "$config/clients" /trial/clients \
        --ro-bind "$config/control" /trial/camera-control \
        --ro-bind "$config/empty" /efs --dir /mnt/vendor --ro-bind "$config/empty" /mnt/vendor/efs \
        --ro-bind "$config/empty" /sys --ro-bind "$config/nodes" /trial/camera-nodes
    if [ "$mode" != camera-services ]; then
        while read -r node; do
            set -- "$@" --dev-bind "$config/dev/$node" "/dev/$node"
        done < "$config/nodes"
    fi
    if [ "$mode" = camera-frame ]; then
        [ "${SINOPIA_TRACE:-0}" = 0 ] || fail 'use SINOPIA_DIAG for the camera frame'
        camera_frame_cmdline || return 1
        selection=$(camera_selection)$(camera_controls) || return 2
        for library in "$gyro_library" "$hyper_library"; do
            set -- --ro-bind "$repo/camera/$library" "/trial/$library" "$@"
        done
        if [ "${SINOPIA_CAMERA_SIZE:-preview}" = full ]; then selection=full/$selection; fi
        if [ "${SINOPIA_CAMERA_TEMPLATE:-preview}" = still ]; then selection=still/$selection; fi
        if camera_jpeg_capture; then selection=jpeg/$selection; fi
        if [ "${SINOPIA_CAMERA_STREAM-0}" = 1 ]; then
            selection=video/$video_seconds/${SINOPIA_CAMERA_FPS:-auto}/$selection
            set -- --setenv SINOPIA_CAMERA_STREAM 1 --setenv SINOPIA_VIDEO_SECONDS "$video_seconds" "$@"
        fi
        if [ "${SINOPIA_CAMERA_SESSION-0}" = 1 ]; then selection=live/$selection; fi
        angle=0
        if camera_jpeg_capture; then
            angle=$(camera_angle "${SINOPIA_CAMERA_ANGLE-0}") || return 1
        elif [ "${SINOPIA_CAMERA_STREAM-0}" = 1 ]; then
            angle=$(camera_angle) || return 1
        fi
        selection="${SINOPIA_CAMERA_BURST-1}$((angle / 90))/$selection"
        printf '%s' "$selection" > "$config/selection"
        chmod 0444 "$config/selection"
        chmod 0711 "$config/control"
        if [ "${SINOPIA_CAMERA_CONSENT-}" = pipe ] || [ -n "${SINOPIA_CAMERA_VOLATILE-}" ]; then
            frame_dir=${SINOPIA_CAMERA_VOLATILE:?}
            [ "${SINOPIA_CAMERA_SESSION-0}" = 1 ] &&
                printf '%s\n' "$frame_dir" | grep -Eq '^/run/sinopia-frame-[a-z0-9_]{8}$' &&
                [ "$(stat -c '%u:%a:%F' "$frame_dir")" = '0:700:directory' ] &&
                [ ! -e "$frame_dir/commands/stop" ] || return 1
        else
            frame_dir=$(mktemp -d /run/sinopia-frame.XXXXXXXX) || return 1
        fi
        install -d -m 0700 -o "$list_uid" -g "$list_uid" "$frame_dir/output"
        if [ "${SINOPIA_CAMERA_SESSION-0}" = 1 ]; then
            # Only root may add requests. The guest sees empty markers read-only.
            install -d -m 0711 "$frame_dir/commands"
            set -- --ro-bind "$frame_dir/commands" /trial/requests "$@"
            (set -C; printf '%s %s\n' "$frame_dir" "$session_max_shots" > "${SINOPIA_CAMERA_SESSION_OUT:?}/session") || return 1
        fi
        set -- --ro-bind "$config/selection" /trial/camera-selection \
            --bind "$frame_dir/output" /trial/frame \
            --ro-bind "$system/lib64/libnativewindow.so" /trial/vendor/libnativewindow.so "$@"
    fi
    if [ "$mode" != camera-services ] && [ "${SINOPIA_DIAG:-0}" = 1 ]; then
        camera_report --kernel-start > "$config/kernel-start" || return 1
    fi
    rc=0
    camera_init_check "$@" || rc=$?
    if [ "$mode" = camera-frame ] && [ "${SINOPIA_CAMERA_SESSION-0}" = 1 ]; then
        : > "$frame_dir/commands/closed"
    fi
    if [ -f "$config/kernel-start" ]; then
        camera_report --kernel "$config/kernel-start" > "$config/driver" || return 1
        cat "$config/driver"
    fi
    set -- "$rc"
    if [ "$mode" = camera-frame ] && [ "$rc" = 0 ]; then
        camera_report --frame "$config/clients/frame.log" "$frame_dir/output" || return $?
        set -- "$rc" "$frame_dir/output"
        suffix=i420
        if camera_jpeg_capture; then suffix=jpg; fi
        if [ "${SINOPIA_CAMERA_SESSION-0}" = 1 ]; then
            printf 'private session closed: %s/output\n' "$frame_dir"
        elif [ "${SINOPIA_CAMERA_BURST-1}" != 1 ]; then
            printf 'private burst: %s/output/frame-01.i420 through frame-%02d.i420\n' "$frame_dir" "$SINOPIA_CAMERA_BURST"
        else
            printf 'private frame: %s/output/frame.%s\n' "$frame_dir" "$suffix"
        fi
    fi
    camera_report "$config" "$allocator_service" "$provider_service" "$rc" || return $?
    # Also preserve evidence when the expected device-free stop was recognised.
    if [ "$rc" -ne 0 ] || [ "$mode" != camera-services ] || [ "${SINOPIA_CAMERA_BATCH:-0}" = 1 ]; then
        camera_diagnostics "$@"
    fi
)

request_camera_stop() {
    mounted "$work" || return 0
    for stage in camera-services camera-list camera-frame; do
        control=$work/$stage/control
        if [ -d "$control" ]; then : > "$control/stop"; fi
    done
}

camera_report() {
    CAMERA_PROVIDER="$provider" CAMERA_ALLOCATOR="$allocator" \
        python3 -I "$repo/camera/android-camera-report.py" "$@"
}

camera_diagnostics() (
    [ "${SINOPIA_DIAG:-0}" = 1 ] || return 0
    if [ "${SINOPIA_CAMERA_BATCH:-0}" = 1 ]; then
        destination=$work/$mode/filtered
        mkdir -m 0700 "$destination" || return 1
    else
        destination=$(mktemp -d "/run/sinopia-$mode-diag.XXXXXXXX") || return 1
    fi
    camera_report --diag "$work/$mode" "$destination" \
        "$allocator_service" "$provider_service" "$@" || return 1
    printf 'filtered diagnostics: %s\n' "$destination"
)

camera_probe_services() {
    config=$work/camera-services
    mkdir "$config"
    [ -x "$repo/camera/android-camera-list" ] || fail 'build the camera client first'
    # qemu-user cannot forward Binder ioctls. Run the same stock programs in
    # order, in the shared linker sandbox, with no Binder or camera devices.
    mapper_status=0
    for role in mapper allocator provider; do
        case $role in
            mapper) set -- /trial/vendor/android-camera-list probe-mapper "$mapper_library" ;;
            allocator) set -- "$allocator" ;;
            provider) set -- "$provider" ;;
        esac
        code=0
        sandbox probe --dir /trial/vendor \
            --ro-bind "$system/lib64/libnativewindow.so" /trial/vendor/libnativewindow.so \
            --ro-bind "$repo/camera/android-camera-list" /trial/vendor/android-camera-list \
            --ro-bind "$work/android-selinux.so" /trial/android-selinux.so \
            --setenv LD_PRELOAD /trial/android-selinux.so --setenv SINOPIA_RADIO_STDERR 1 \
            -- "$@" > "$config/$role.log" 2>&1 || code=$?
        printf '%s: exit=%s\n' "$role" "$code"
        camera_report --log "$role" "$config/$role.log"
        if [ "$role" = mapper ]; then mapper_status=$code; fi
    done
    return "$mapper_status"
}

# SPDX-License-Identifier: GPL-3.0-or-later
# Sourced by the shared Android supervisor inside the private root.
# shellcheck shell=sh
# shellcheck disable=SC2154 # Inputs come from android-root.sh.

check_camera_root() {
    for pair in "pid:$SINOPIA_OUTER_PIDNS" "net:$SINOPIA_OUTER_NETNS" \
        "ipc:$SINOPIA_OUTER_IPCNS" "mnt:$SINOPIA_OUTER_MNTNS"; do
        current=$(/system/bin/readlink "/proc/self/ns/${pair%%:*}")
        [ -n "$current" ] && [ "$current" != "${pair#*:}" ] ||
            { echo 'camera root shares a host namespace'; return 1; }
    done
    [ ! -e /dev/block ] && [ ! -e /dev/mapper ] &&
        [ ! -e /sys/devices ] && [ ! -e /storage ] &&
        [ ! -e /userdata ] && [ ! -e /dev/binder-control ] ||
        { echo 'unexpected host path in camera root'; return 1; }
    case $action in
        camera-services|camera-list|camera-frame)
            [ "$(/system/bin/readlink /dev/vndbinder)" = binder ] && [ -c /dev/vndbinder ] &&
                [ -c /dev/hwbinder ] && [ ! -L /dev/hwbinder ] ||
                { echo 'vendor or HIDL Binder path is missing or invalid'; return 1; }
            ;;
        *) [ ! -e /dev/vndbinder ] && [ ! -L /dev/vndbinder ] && [ ! -e /dev/hwbinder ] || return 1 ;;
    esac
    block_nodes=$(/system/bin/find /dev -type b -print) || return 1
    [ -z "$block_nodes" ] || { echo 'block device in camera root'; return 1; }
    for path in /efs /mnt/vendor/efs; do
        if [ -e "$path" ]; then
            if ! { [ -d "$path" ] && [ -z "$(/system/bin/ls -A "$path")" ] &&
                /system/bin/awk -v path="$path" '$5 == path && $6 ~ /(^|,)ro(,|$)/ { ok=1 } END { exit !ok }' \
                    /proc/self/mountinfo; }; then
                echo 'unexpected EFS mount in camera root'
                return 1
            fi
        fi
    done
    character_nodes=$(/system/bin/find /dev -type c -print) || return 1
    printf '%s\n' "$character_nodes" | while IFS= read -r path; do
        [ -n "$path" ] || continue
        case $path in
            /dev/null|/dev/zero|/dev/full|/dev/random|/dev/urandom|/dev/tty|/dev/ptmx|/dev/pts/ptmx) ;;
            /dev/binder) [ "$action" != init ] || return 1 ;;
            /dev/hwbinder) case $action in camera-services|camera-list|camera-frame) ;; *) return 1 ;; esac ;;
            *)
                if ! { [ -f /trial/camera-nodes ] &&
                    /system/bin/grep -Fxq "${path#/dev/}" /trial/camera-nodes; }; then
                    echo 'unexpected character device in camera root'
                    return 1
                fi
                ;;
        esac
    done
    echo 'camera root isolation: OK'
}

stop_camera_clients() {
    stopped=yes
    for worker in "${camera_client_pid:-}" "${provider_pid:-}" "${allocator_pid:-}" "${logger_pid:-}"; do
        [ -n "$worker" ] || continue
        state=gone
        if kill -TERM "$worker" 2>/dev/null; then state=signalled; fi
        for _second in 1 2; do
            kill -0 "$worker" 2>/dev/null || break
            /system/bin/sleep 1
        done
        kill -KILL "$worker" 2>/dev/null || :
        worker_rc=0
        wait "$worker" 2>/dev/null || worker_rc=$?
        if kill -0 "$worker" 2>/dev/null; then stopped=no; fi
        if [ "$action" = camera-frame ]; then
            case $worker in
                "${provider_pid:-}") role=provider ;;
                "${allocator_pid:-}") role=allocator ;;
                *) continue ;;
            esac
            printf '%s: %s before wait, status=%s\n' "$role" "$state" "$worker_rc"
        fi
    done
    if [ "$action" = camera-frame ]; then
        printf 'camera workers stopped: %s\n' "$stopped"
    fi
}

camera_pending_stop() {
    [ ! -e /trial/camera-control/stop ] || { echo 'camera stop requested'; return 1; }
}

camera_query() {
    camera_pending_stop || return 1
    grace=1
    [ "$2" != frame ] || grace=4
    /system/bin/timeout -k "$grace" "$1" /trial/android-camera-exec client "$2" "$3" &
    camera_client_pid=$!
    rc=0
    wait "$camera_client_pid" || rc=$?
    camera_client_pid=
    return "$rc"
}

camera_wait_service() {
    # The provider also loads both HALs and assembles static metadata.
    # Check for an exit once more after the last sleep under strace.
    attempts=5
    [ "$1" != provider ] || attempts=9
    while :; do
        camera_pending_stop || return 1
        if ! kill -0 "$3" 2>/dev/null; then
            rc=0
            wait "$3" || rc=$?
            printf '%s: exit=%s\n' "$1" "$rc"
            return 1
        fi
        [ "$attempts" -gt 0 ] || break
        attempts=$((attempts - 1))
        if camera_query 2 check "$2" > /trial/clients/check.log 2>&1; then
            printf 'registered: %s\n' "$2"
            return 0
        fi
        if /system/bin/grep -q '^/trial/vendor/android-camera-list:' /trial/clients/check.log; then
            printf '%s: check execution failed\n' "$1"
            return 1
        fi
        /system/bin/sleep 1
    done
    printf '%s: registration timed out\n' "$1"
    return 1
}

run_camera_clients() {
    # shellcheck source=camera/profile.sh
    . /trial/camera-profile.sh
    if [ "$action" = camera-frame ]; then
        for key in ro.hardware ro.soc.model; do
            value=$(guest_run /system/bin/getprop "$key") || return 1
            case $value in
                "$camera_hardware") result=matched ;;
                '') result=empty ;;
                *) result=mismatch ;;
            esac
            printf 'camera property %s: %s\n' "$key" "$result"
            [ "$result" = matched ] || return 1
        done
    fi
    guest_run /system/bin/setprop vendor.camera.unihal.enable true
    for property in erawtid nativetid erawstart nativestart; do
        guest_run /system/bin/setprop "vendor.camera.ppp.$property" 0
    done

    provider_log=/trial/clients/provider.log
    allocator_log=/trial/clients/allocator.log
    if [ "${SINOPIA_CAMERA_STREAM-0}" = 1 ]; then
        # Drain logdw without retaining unbounded per-request HAL logs.
        provider_log=/dev/null
        allocator_log=/dev/null
    fi
    /trial/android-camera-exec logger >> "$provider_log" 2>> "$allocator_log" &
    logger_pid=$!
    for _second in 1 2 3; do
        [ ! -S /dev/socket/logdw ] || break
        /system/bin/sleep 1
    done
    [ -S /dev/socket/logdw ] && kill -0 "$logger_pid" || return 1
    /trial/android-camera-exec allocator >> "$allocator_log" 2>&1 &
    allocator_pid=$!
    camera_wait_service allocator "$allocator_service" "$allocator_pid" || return 1

    # Ask the registered allocator about its stable mapper. No allocation.
    mapper_status=0
    camera_query 5 mapper "$allocator_service" > /trial/clients/mapper.log 2>&1 || mapper_status=$?
    printf 'mapper: exit=%s\n' "$mapper_status"

    [ "$mapper_status" -eq 0 ] || return 1
    provider_preload=''
    camera_pending_stop || return 1
    if [ "$action" = camera-frame ]; then
        provider_preload=/trial/$hyper_library:/trial/$gyro_library
        # The provider creates its metadata queues through libcutils. Use
        # anonymous sealed memory without exposing ashmem or the host boot ID.
        guest_run /system/bin/setprop sys.use_memfd true || return 1
        [ "$(guest_run /system/bin/getprop sys.use_memfd)" = true ] || return 1
    fi
    LD_PRELOAD="$provider_preload" /trial/android-camera-exec provider >> "$provider_log" 2>&1 &
    provider_pid=$!
    provider_status=0
    camera_wait_service provider "$provider_service" "$provider_pid" || provider_status=$?
    kill -0 "$allocator_pid" && kill -0 "$logger_pid" || return 1
    if [ "$provider_status" -ne 0 ]; then
        [ "$action" != camera-services ] || echo 'camera services: check device-free result'
        return 1
    fi
    [ "$action" != camera-services ] || return 0
    if [ "$action" = camera-frame ]; then
        # stdout appends only phase boundaries to the same log as logdw.
        # Keep client status and the private frame summary on a separate fd.
        camera_query "$frame_client_seconds" frame "$provider_service" >> "$provider_log" 2> /trial/clients/frame.log
        return $?
    fi
    camera_query 10 list "$provider_service" > /trial/clients/cameras 2> /trial/clients/list.log
}

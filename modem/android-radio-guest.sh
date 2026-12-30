# SPDX-License-Identifier: GPL-3.0-or-later
# Sourced by the private Android supervisor after init and Binder are ready.
# shellcheck shell=sh
# shellcheck disable=SC2154 # Inputs come from the guest supervisor.

radio_seconds() {
    read -r uptime _ < /proc/uptime || return 1
    printf '%s\n' "${uptime%%.*}"
}

client_status() {
    name=$1
    worker=$2
    status=${3:-}
    if [ -n "$status" ]; then
        printf '%s: exit=%s\n' "$name" "$status"
    elif [ -z "$worker" ]; then
        printf '%s: not started\n' "$name"
    elif kill -0 "$worker" 2>/dev/null; then
        printf '%s: alive\n' "$name"
    else
        code=0
        wait "$worker" || code=$?
        case $name in
            rild) ril_pid= ;;
            cbd) cbd_pid= ;;
        esac
        printf '%s: exit=%s\n' "$name" "$code"
    fi
}

stop_client() {
    name=$1
    worker=$2
    [ -n "$worker" ] || return 0
    term=missed
    if kill -TERM "$worker" 2>/dev/null; then term=sent; fi
    for _delay in 1 2; do
        kill -0 "$worker" 2>/dev/null || break
        guest_run /system/bin/sleep 1
    done
    if kill -KILL "$worker" 2>/dev/null; then term=forced; fi
    code=0
    wait "$worker" || code=$?
    suffix=
    if [ "${3:-}" = tee ]; then suffix=" TERM=$term"; fi
    printf '%s stopped: exit=%s%s\n' "$name" "$code" "$suffix" >> /trial/report/stop
}

stop_radio_clients() {
    stop_client rild "$ril_pid"
    ril_pid=
    stop_client cbd "$cbd_pid"
    cbd_pid=
}

run_config() {
    config_code=0
    LD_PRELOAD=/trial/android-selinux.so SINOPIA_RADIO_STDERR=1 \
        guest_run /system/bin/timeout -k 1 6 /trial/android-radio-exec client \
        /vendor/bin/secril_config_svc "$1" > "/trial/clients/$1.log" 2>&1 || config_code=$?
    printf '%s: exit=%s\n' "$1" "$config_code" >> /trial/report/config
    [ "$1" != SimConfig ] || sim_config_code=$config_code
    [ "$1" != NetworkConfig ] || network_config_code=$config_code
}

configure_radio() {
    guest_run /system/bin/setprop vendor.cbd.partition radio_a
    guest_run /system/bin/setprop persist.vendor.cbd.btl_size 64
    slot_suffix=$(guest_run /system/bin/getprop ro.boot.slot_suffix)
    if [ -z "$slot_suffix" ]; then
        guest_run /system/bin/setprop ro.boot.slot_suffix _a
        slot_suffix=$(guest_run /system/bin/getprop ro.boot.slot_suffix)
    fi
    [ "$slot_suffix" = _a ] || { echo 'getprop ro.boot.slot_suffix did not return _a'; return 1; }
    radio_properties before-config
    run_config SimConfig
    [ "$sim_config_code" = 0 ] || { echo 'SimConfig failed'; return 1; }
    check_sim_config
    run_config NetworkConfig
    [ "$network_config_code" = 0 ] || { echo 'NetworkConfig failed'; return 1; }
    radio_properties after-config
    network=$(guest_run /system/bin/getprop ro.vendor.radio.default_network)
    default_network=$(guest_run /system/bin/getprop ro.telephony.default_network)
    case $network in
        ''|*[!0-9,]*) ;;
        *)
            if [ -z "$default_network" ]; then
                guest_run /system/bin/setprop ro.telephony.default_network "$network"
            fi
            ;;
    esac
}

# Read back the original helper results as UID 1001 before filling any defaults.
check_sim_config() {
    slots=$(guest_run /system/bin/cat /sys/devices/platform/cpif/sim/ds_detect) || return 1
    reported=$(radio_client /system/bin/getprop ro.vendor.multisim.simslotcount) || return 1
    legacy=$(radio_client /system/bin/getprop ro.multisim.simslotcount) || return 1
    multisim=$(radio_client /system/bin/getprop persist.radio.multisim.config) || return 1
    if [ "$slots" != 2 ] || [ "$reported" != "$slots" ] ||
        [ "$legacy" != "$slots" ] || [ "$multisim" != dsds ]; then
        radio_properties after-sim
        echo 'SimConfig must report two slots in both properties and dsds'
        return 1
    fi
}

# Read the typed radio keys as the radio user, not as the supervisor.
# Only states and counts are printed, never a property value.
radio_properties() {
    phase=$1
    printf 'radio properties %s:' "$phase"
    for key in ro.ril.svlte1x ro.ril.svdo; do
        value=$(radio_client /system/bin/getprop "$key" __sinopia_unset)
        case $value in
            __sinopia_unset) state='unset' ;;
            false) state=false ;;
            true) state=true ;;
            *) state='set' ;;
        esac
        printf ' %s=%s' "${key##*.}" "$state"
    done
    for pair in simslotcount:ro.vendor.multisim.simslotcount \
        legacy_slots:ro.multisim.simslotcount \
        multisim:persist.radio.multisim.config \
        vendor_network:ro.vendor.radio.default_network \
        telephony_network:ro.telephony.default_network; do
        label=${pair%%:*}
        value=$(radio_client /system/bin/getprop "${pair#*:}" __sinopia_unset)
        case $value in
            __sinopia_unset) state='unset' ;;
            '') state=empty ;;
            *[!0-9,]*) state='set' ;;
            *) state=$value ;;
        esac
        printf ' %s=%s' "$label" "$state"
    done
    ready=$(radio_client /system/bin/getprop servicemanager.ready __sinopia_unset)
    case $ready in
        true) state=true ;;
        __sinopia_unset) state='unset' ;;
        *) state=other ;;
    esac
    printf ' manager_ready=%s\n' "$state"
}

radio_snapshot() {
    timing=$1
    {
        client_status init "$init_pid"
        client_status servicemanager "$manager_pid"
        client_status rild "$ril_pid" "${2:-}"
        if [ -n "$cbd_pid" ]; then client_status cbd "$cbd_pid"; fi
        boot_done=$(guest_run /system/bin/timeout -k 1 2 /system/bin/getprop vendor.cbd.boot_done) || boot_done=failed
        case "$boot_done" in
            1) printf '%s\n' 'vendor.cbd.boot_done: 1' ;;
            0) printf '%s\n' 'vendor.cbd.boot_done: 0' ;;
            failed) printf '%s\n' 'vendor.cbd.boot_done: failed' ;;
            *) printf '%s\n' 'vendor.cbd.boot_done: unset' ;;
        esac
        if guest_run /system/bin/timeout -k 1 3 /system/bin/service list > /trial/clients/service-list; then
            # shellcheck disable=SC2016 # The field references belong to awk.
            guest_run /system/bin/awk '
                $1 == "Found" && $2 ~ /^[0-9]+$/ { expected = $2; header = 1 }
                $1 ~ /^[0-9]+$/ { total++ }
                $2 == "manager:" { manager = 1 }
                $2 ~ /^(android|vendor[.]samsung)[.]hardware[.]radio[.][A-Za-z.0-9_]+\/(default|slot[1-9][0-9]*|epdgd2?|imsd2?):$/ {
                    sub(/:$/, "", $2); names[$2] = 1
                }
                END {
                    if (!header || total+0 != expected+0) { print "service list: failed"; exit }
                    printf "binder services: %d\n", total+0
                    if (manager) print "manager"
                    for (name in names) { print name; n++ }
                    printf "radio services: %d\n", n+0
                }
            ' /trial/clients/service-list
        else
            printf '%s\n' 'service list: failed'
        fi
    } > "/trial/report/.at$timing"
    guest_run /system/bin/mv "/trial/report/.at$timing" "/trial/report/at$timing"
    if /system/bin/grep -Fxq 'service list: failed' "/trial/report/at$timing"; then
        echo 'radio service list failed'
        return 1
    fi
}

radio_client() {
    LD_PRELOAD=/trial/android-selinux.so guest_run /trial/android-radio-exec client "$@"
}

# Match the guest mount path inspected by Nv::CheckEfsMountMode. Do not
# write a test pattern to NV or create a missing checksum.
check_nv_mount() {
    # shellcheck disable=SC2016 # awk fields
    "$radio_awk" '
        $2 == "/mnt/vendor/efs" {
            mounts++
            if ($3 == "tmpfs" && $4 ~ /(^|,)rw(,|$)/) writable++
        }
        END { exit !(mounts == 1 && writable == 1) }
    ' "$1"
}

check_radio_runtime() {
    set -- /trial/android-selinux.so /linkerconfig/ld.config.txt /sys/devices/platform/cpif/sim/ds_detect \
        /dev/__properties__/property_info /dev/__properties__/properties_serial /mnt/vendor/efs/nv_data.bin
    if [ "$action" = radio ]; then
        set -- "$@" /dev/block/by-name/radio_a /dev/mbin0 /mnt/vendor/efs/DAK/sakeccert0.der
    fi
    if [ -f /trial/control/mps-present ]; then
        set -- "$@" /efs/imei/mps_code.dat
    fi
    guest_run /trial/android-radio-exec check "$@"
    check_nv_mount /proc/mounts || { echo 'EFS RAM mount check failed'; return 1; }
    owner=$(guest_run /trial/android-radio-exec id)
    access=$(guest_run /system/bin/stat -c '%u:%a' /mnt/vendor/efs/nv_data.bin)
    [ "$access" = "$owner:600" ] || { echo 'NV RAM file access check failed'; return 1; }
    echo 'EFS RAM mount rw and NV radio ownership confirmed'
    value=$(radio_client /system/bin/getprop "$property_probe_key")
    [ "$value" = 1 ] || { echo 'radio getprop could not read the trial property'; return 1; }
    radio_client /system/bin/setprop "$property_probe_key" 2
    value=$(radio_client /system/bin/getprop "$property_probe_key")
    [ "$value" = 2 ] || { echo 'radio property round trip failed'; return 1; }

    [ ! -e /dev/socket/logdw ] && [ ! -L /dev/socket/logdw ] ||
        { echo 'unexpected logd socket in the trial'; return 1; }
    tag='Sinopia radio logger probe'
    SINOPIA_RADIO_STDERR=0 radio_client /system/bin/log -p e -t Sinopia "$tag"
    SINOPIA_RADIO_STDERR=1 radio_client /system/bin/log -p e -t Sinopia "$tag" > /trial/clients/logger.log 2>&1 ||
        { echo 'radio stderr logger probe failed (see logger log)'; return 1; }
    guest_run /system/bin/grep -Fq "$tag" /trial/clients/logger.log
    radio_client /trial/vendor/radio-bionic-probe
    echo 'radio identity, sockets, Bionic properties and logging: OK'
}

missing_cp_devices() {
    for node in /dev/umts_*; do
        if [ -e "$node" ] || [ -L "$node" ]; then
            echo 'unexpected CPIF device in services'
            return 1
        fi
    done
}

# The expected end of the device-free stage: rild reached RIL_Init, reported
# the absent CPIF paths and then gave up on the modem boot. A closure before
# RIL_Init, a stall or a different exit does not qualify.
services_checkpoint() {
    [ "$1" = 255 ] && [ "$sim_config_code" = 0 ] && [ "$network_config_code" = 0 ] ||
        return 1
    "$radio_awk" '
        /RIL_Init\[[0-9]+\]:/ { started = 1 }
        started && (/Boot up process timeout\(err:-1, waiting ONLINE\)/ ||
                    /rfsIfName\[[^]]*\] does not exist/ ||
                    /Can.t open modem boot \(/ ||
                    /failed to open \/dev\/umts_/) { missing = 1 }
        missing && /Modem boot failure([.]|[[:space:]]|$)/ { failed = 1 }
        END { exit !failed }
    ' "$2"
}

start_rild() {
    LD_PRELOAD=/trial/android-selinux.so SINOPIA_RADIO_STDERR=1 \
        /trial/android-radio-exec client /vendor/bin/hw/rild > /trial/clients/rild.log 2>&1 &
    ril_pid=$!
}

start_cbd() {
    # Last possible check before the asynchronous launch.
    nv_window_open || return 1
    LD_PRELOAD=/trial/android-selinux.so SINOPIA_RADIO_STDERR=1 \
        /trial/android-radio-exec cbd /vendor/bin/cbd \
        -d -t ss310 -P by-name/radio_a -bm -mm -B umts_boot0 -D umts_ramdump0 \
        -n /mnt/vendor/efs -o s -o v -o m > /trial/clients/cbd.log 2>&1 &
    cbd_pid=$!
}

# The host verifies the actual read even on builds that omit all TOC
# messages. A partial sequence or a fallback still vetoes admission.
check_nv_log() {
    guest_run /system/bin/timeout -s KILL "$remaining" "$radio_awk" '
        /MakeDefaultCoreInfoList|[Mm]ake default core|can.t open a phone image/ { bad = 1 }
        /InitNvOffset|End Of TOC/ { seen = 1 }
        /InitNvOffset: (error[.] read|Nv size is too big)/ { bad = 1 }
        /::InitNvOffset: index\(4\) : NV[[:space:]]+0x0[[:space:]]+0x100000[[:space:]]*$/ {
            if (phase != 0) bad = 1
            phase = 1; next
        }
        /::InitNvOffset: index\(5\) : OFFSET[[:space:]]+0x80000[[:space:]]+0x80000[[:space:]]*$/ {
            if (phase != 1) bad = 1
            phase = 2; next
        }
        /::InitNvOffset: OFFSET[[:space:]]*$/ {
            if (phase != 2) bad = 1
            phase = 3; next
        }
        /End Of TOC\(15\)[[:space:]]*$/ {
            if (phase != 3) bad = 1
            phase = 4; next
        }
        /InitNvOffset: (index\([45]\)|OFFSET)|End Of TOC/ { bad = 1 }
        END { exit (bad || (seen && phase != 4)) }
    ' "$1"
}

read_nv_flag() {
    guest_run /system/bin/timeout -s KILL "$1" /system/bin/getprop vendor.cbd.rfs_check_done
}

nv_window_open() {
    now=$(radio_seconds) || return 1
    remaining=$((nv_deadline - now))
    [ "$remaining" -gt 0 ] && [ ! -e /trial/control/stop ] &&
        kill -0 "$ril_pid" 2>/dev/null
}

wait_for_nv_ready() {
    now=$(radio_seconds) || return 1
    nv_deadline=$((now + 30))
    while nv_window_open; do
        flag=$(read_nv_flag "$remaining") ||
            { echo 'NV property read failed'; return 1; }
        case $flag in
            ''|0) guest_run /system/bin/sleep 0.2 || return 1; continue ;;
            1) ;;
            *) return 1 ;;
        esac
        nv_window_open || return 1
        : > /trial/report/nv-request || return 1
        while nv_window_open; do
            if [ -e /trial/control/nv-denied ]; then
                echo 'NV trace rejected'
                return 1
            fi
            if [ -f /trial/control/nv-verified ]; then
                if [ ! -s /trial/clients/rild.log ] || ! check_nv_log /trial/clients/rild.log; then
                    echo 'inconsistent AYH3 TOC log'
                    return 1
                fi
                nv_window_open || return 1
                flag=$(read_nv_flag "$remaining") ||
                    { echo 'NV property read failed'; return 1; }
                [ "$flag" = 1 ] || { echo 'NV property changed'; return 1; }
                echo 'NV trace verified'
                nv_window_open || return 1
                return 0
            fi
            guest_run /system/bin/sleep 0.2 || return 1
        done
        break
    done
    echo 'NV verification interrupted or expired'
    return 1
}

admit_radio() {
    if [ -e /trial/control/nv-verified ] || [ -e /trial/control/nv-denied ] ||
        [ -e /trial/report/nv-request ]; then
        echo 'unexpected NV control state'
        return 1
    fi
    initial_flag=$(read_nv_flag 2) || { echo 'NV property read failed'; return 1; }
    case $initial_flag in
        ''|0) ;;
        *) echo 'unexpected NV property before rild'; return 1 ;;
    esac
    start_rild || return 1
    wait_for_nv_ready && start_cbd
}

# Observe only our child in this PID namespace. A disappearing task or a
# hidden wait channel must not change the radio result. No stacks or names.
sample_rild_threads() {
    # shellcheck disable=SC2016 # awk expressions
    /system/bin/timeout -s KILL 1 "$radio_awk" -v elapsed="$1" '
        BEGIN {
            for (i = 1; i < ARGC && i <= 256; i++) {
                dir = ARGV[i]
                if (dir !~ /^\/proc\/[0-9]+\/task\/[0-9]+$/) continue
                path = dir "/status"
                state = ""
                switches = 0
                while ((getline < path) > 0) {
                    if ($1 == "State:") state = $2
                    if ($1 ~ /^(non)?voluntary_ctxt_switches:$/) switches += $2
                }
                close(path)
                if (state !~ /^[RSDTtXZPI]$/) continue
                path = dir "/wchan"
                wait = "unknown"
                if ((getline < path) > 0) {
                    if ($1 ~ /futex/) wait = "futex"
                    else if ($1 ~ /poll|select/) wait = "poll"
                    else if ($1 ~ /binder/) wait = "binder"
                    else if ($1 ~ /sleep/) wait = "sleep"
                    else if ($1 ~ /ptrace/) wait = "trace"
                }
                close(path)
                sub(/^.*\//, "", dir)
                printf "%d %s %s %s %d\n", elapsed, dir, state, wait, switches
            }
            exit
        }
    ' /proc/"$ril_pid"/task/[0-9]* >> /trial/report/threads 2>/dev/null || :
}

run_radio_clients() {
    ril_pid=
    cbd_pid=
    radio_awk=/system/bin/awk
    if [ "$action" = services ]; then
        missing_cp_devices
    fi
    if guest_run /trial/android-radio-exec probe > /trial/clients/guard.log 2>&1; then
        guest_run /system/bin/cp /trial/clients/guard.log /trial/report/guard
    else
        echo 'CPIF guard dry run failed'
        return 1
    fi
    check_radio_runtime
    configure_radio
    if [ "$action" = services ]; then
        start_rild
        for _delay in 1 2 3 4 5; do
            kill -0 "$ril_pid" 2>/dev/null || break
            guest_run /system/bin/sleep 1
        done
        rild_exit=
        if ! kill -0 "$ril_pid" 2>/dev/null; then
            rild_exit=0
            wait "$ril_pid" || rild_exit=$?
            ril_pid=
        fi
        radio_snapshot services "$rild_exit"
        radio_properties after-rild
        if missing_cp_devices && services_checkpoint "$rild_exit" /trial/clients/rild.log; then
            echo 'services: RIL_Init reached the expected missing-CPIF checkpoint'
            return 0
        fi
        if [ -z "$rild_exit" ]; then
            echo 'guest process /vendor/bin/hw/rild was still running at the end of the bounded wait'
        else
            echo 'guest process /vendor/bin/hw/rild exited before the expected missing-node checkpoint'
        fi
        return 1
    fi

    if ! admit_radio; then
        echo 'NV gate closed, cbd was not started'
        radio_snapshot failure
        return 1
    fi
    began=$(radio_seconds)
    thread_sample=12
    : > /trial/report/started
    radio_snapshot startup
    while [ ! -e /trial/control/stop ]; do
        if ! { kill -0 "$ril_pid" && kill -0 "$cbd_pid" &&
               kill -0 "$init_pid" && kill -0 "$manager_pid"; } 2>/dev/null; then
            radio_snapshot failure
            echo 'a guest process exited (see process status and client log)'
            return 1
        fi
        now=$(radio_seconds)
        elapsed=$((now - began))
        # Sample after the expected boot, while the CP was still ONLINE in
        # the previous trial. These observations cannot satisfy the 30/60 s checks.
        for early in 7 12; do
            if [ "$elapsed" -ge "$early" ] && [ ! -e "/trial/report/at$early" ] &&
                [ ! -e /trial/control/stop ]; then
                radio_snapshot "$early" || :
            fi
        done
        if [ "$elapsed" -ge "$thread_sample" ] && [ "$elapsed" -le 22 ]; then
            sample_rild_threads "$elapsed"
            thread_sample=$((elapsed + 4))
        fi
        if [ "$elapsed" -ge 30 ] && [ ! -f /trial/report/at30 ]; then radio_snapshot 30; fi
        if [ "$elapsed" -ge 60 ] && [ ! -f /trial/report/at60 ]; then radio_snapshot 60; fi
        if [ "$elapsed" -ge 180 ]; then
            echo 'radio lease finished'
            break
        fi
        guest_run /system/bin/sleep 1
    done
}

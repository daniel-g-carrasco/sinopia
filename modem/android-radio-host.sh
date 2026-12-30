# SPDX-License-Identifier: GPL-3.0-or-later
# Host-side helpers for android-root.sh. The child sees only the staged inputs.
# shellcheck disable=SC2154 # Inputs come from android-root.sh.
# shellcheck shell=sh

radio_limit=240
cp_state=/sys/devices/platform/cpif/modem_state
cp_slots=/sys/devices/platform/cpif/sim/ds_detect
efs_device=/dev/by-name/efs
radio_device=/dev/by-name/radio_a
radio_bytes=74068432
radio_sha256=a96c57444e15017dec7a4214f171e09407fcc6c948dcfa16dccf1c3e6c6175fd
cp_nodes='umts_boot0 umts_ipc0 umts_ipc1 umts_rfs0'

check_efs_nv() {
    [ -f "$1" ] && [ ! -L "$1" ] && [ "$(stat -c %s "$1")" = 1048576 ] ||
        fail 'EFS NV file is missing or has the wrong size'
}

efs_readonly() {
    [ -b "$efs_device" ] && [ "$(blockdev --getro "$efs_device")" = 1 ] ||
        fail 'EFS block device must already be read-only'
}

copy_efs() (
    copy_mode=$1
    destination=$2
    source=$destination/source
    efs_readonly
    efs_id=$(lsblk -dnro MAJ:MIN "$efs_device")
    [ -n "$efs_id" ] || fail 'EFS device number is missing'
    mounts=$(findmnt -rn -o MAJ:MIN)
    if printf '%s\n' "$mounts" | grep -Fxq "$efs_id"; then
        fail 'EFS is already mounted'
    fi
    meta=$(LC_ALL=C dumpe2fs -h "$efs_device")
    printf '%s\n' "$meta" | grep -Eq '^Filesystem state:[[:space:]]+clean$' ||
        fail 'EFS is not clean'
    if printf '%s\n' "$meta" | grep -qw needs_recovery; then
        fail 'EFS needs journal recovery'
    fi

    mkdir "$source"
    trap 'if mounted "$source"; then umount "$source"; fi' EXIT
    mount -t ext4 -o ro,noload,nodev,nosuid,noexec "$efs_device" "$source"
    [ "$(findmnt -rn -M "$source" -o FSTYPE)" = ext4 ]
    options=$(findmnt -rn -M "$source" -o OPTIONS)
    printf '%s\n' "$options" | grep -Eq '(^|,)ro(,|$)'
    printf '%s\n' "$options" | grep -Eq '(^|,)(noload|norecovery)(,|$)'
    if [ "$copy_mode" = nv ]; then
        nv=$source/nv_data.bin
        check_efs_nv "$nv"
        install -m 0400 "$nv" "$destination/nv.bin"
    elif [ "$copy_mode" = tee ]; then
        copy_tee_tree "$source/tee" "$destination/tee"
    else
        special=$(find "$source" -xdev ! -type d ! -type f ! -type l -printf x -quit)
        [ -z "$special" ] || fail 'unexpected special file in EFS'
        mkdir "$destination/efs"
        cp -a -- "$source/." "$destination/efs/"
    fi
    umount "$source"
    efs_readonly
    printf '%s\n' 'EFS: block read-only before and after copy; original unmounted'
)

# The stock radio group list includes system. Grant only the public OES
# certificate to the private radio group, without exposing other DAK files.
prepare_radio_cert() {
    cert=$1/DAK/sakeccert0.der
    [ -d "$1/DAK" ] && [ ! -L "$1/DAK" ] &&
        [ -f "$cert" ] && [ ! -L "$cert" ] &&
        [ "$(stat -c %h "$cert")" = 1 ] && [ -s "$cert" ] ||
        fail 'expected a single nonempty DAK/sakeccert0.der in the EFS copy'
    chown "0:$radio_uid" "$cert"
    chmod 0440 "$cert"
}

# Stock /efs is separate. Supply only the missing parent in the RAM
# mirror. The RIL itself decides whether and what to write.
prepare_factory_dir() {
    factory=$1/FactoryApp
    [ ! -e "$factory" ] && [ ! -L "$factory" ] ||
        fail 'unexpected FactoryApp in vendor EFS copy'
    install -d -m 0700 -o "$radio_uid" -g "$radio_uid" "$factory"
}

prepare_radio_efs() {
    efs_copy=$1
    check_efs_nv "$efs_copy/nv_data.bin"
    # CBD can replace the RAM copy of NV via a temporary file at the top level.
    # Preserve ownership and access on the rest of the copied tree.
    chmod u+rwx "$efs_copy"
    chown "$radio_uid:$radio_uid" "$efs_copy"
    if [ -L "$efs_copy/imei" ] || { [ -e "$efs_copy/imei" ] && [ ! -d "$efs_copy/imei" ]; }; then
        fail 'expected a real imei directory in the EFS copy'
    fi
    # Nv::UpdateChecksumFile and the RFS handler also update sidecars.
    # Only adjust known, existing regular files in the disposable tree.
    for file in factory.prop telephony.prop nv_data.bin nv_data_temp.bin nv_data.bin.md5 \
        .nv_state .nv_data.bak .nv_core.bak .nv_data.bak.md5 .nv_core.bak.md5 \
        mps_code.dat imei/mps_code.dat; do
        if [ -e "$efs_copy/$file" ] || [ -L "$efs_copy/$file" ]; then
            [ -f "$efs_copy/$file" ] && [ ! -L "$efs_copy/$file" ] &&
                [ "$(stat -c %h "$efs_copy/$file")" = 1 ] ||
                fail "expected a single regular $file in the EFS copy"
            chmod 0600 "$efs_copy/$file"
            chown "$radio_uid:$radio_uid" "$efs_copy/$file"
        fi
    done

    # ImeiManager reads the legacy path and writes the vendor mirror. Only
    # reuse a complete three-byte mirror, as a separate file in RAM.
    mps=$efs_copy/imei/mps_code.dat
    if [ -f "$mps" ]; then
        echo 'MPS: legacy file present in the EFS copy'
    elif [ -f "$efs_copy/mps_code.dat" ] && [ "$(stat -c %s "$efs_copy/mps_code.dat")" = 3 ]; then
        [ -d "$efs_copy/imei" ] || mkdir -m 0700 "$efs_copy/imei"
        install -m 0600 -o "$radio_uid" -g "$radio_uid" "$efs_copy/mps_code.dat" "$mps"
        echo 'MPS: legacy file missing, using the vendor mirror in RAM'
    else
        echo 'MPS: legacy file missing, no complete vendor mirror'
        return 0
    fi
    chown ":$radio_uid" "$efs_copy/imei"
    chmod u+x,g+x "$efs_copy/imei"
    : > "$config/control/mps-present"
}

stage_radio_efs() {
    swap_off || fail 'disable swap before staging EFS'
    mkdir "$config/media"
    mount -t tmpfs -o size=192M,mode=0700,noswap,nosuid,nodev,noexec tmpfs "$config/media"
    copy_efs tree "$config/media"
    prepare_radio_efs "$config/media/efs"
}

copy_radio_image() {
    [ -b "$radio_device" ] || fail 'radio_a block device is missing'
    (set -C; head -c "$radio_bytes" "$radio_device" > "$1")
    printf '%s  %s\n' "$radio_sha256" "$1" | sha256sum --status -c - ||
        fail 'radio_a prefix does not match AYH3'
    chmod 0444 "$1"
}

cp_status() {
    state=$(timeout -k 1 2 cat "$cp_state") || return 1
    case $state in
        OFFLINE|BOOTING|ONLINE|CRASH_RESET|CRASH_EXIT|NV_REBUILDING|LOADER_DONE|RESET|SIM_ATTACH|SIM_DETACH|WATCHDOG|WDT_RESET)
            printf '%s\n' "$state" ;;
        *) printf '%s\n' UNKNOWN ;;
    esac
}

make_cp_nodes() {
    # Host only. Never expose the passive reader or its capture to Android.
    [ -c /dev/umts_cass ] || fail "passive CASS node missing"
    : > "$config/cass-present"
    trial_nodes "$work/radio-dev" "0:$radio_uid" "$cp_nodes"
}

trial_nodes() {
    mkdir "$1"
    mount -t tmpfs -o size=1M,mode=0700,noswap,nosuid,noexec tmpfs "$1"
    for node in $3; do
        [ -c "/dev/$node" ] && [ ! -L "/dev/$node" ] || fail "$node is missing"
        numbers=$(stat -Lc '%t:%T' "/dev/$node")
        mknod -m 0660 "$1/$node" c "$((0x${numbers%:*}))" "$((0x${numbers#*:}))"
        chown "$2" "$1/$node"
    done
}

radio_slots() {
    slots=$(cat "$cp_slots")
    case $slots in
        2) printf '%s\n' "$slots" ;;
        *) fail 'expected the AYH3 two-slot CP configuration' ;;
    esac
}

prepare_radio_data() {
    # These are host-side directories in the trial tmpfs. Set both mode and
    # ownership here, before the capability-limited guest enters /data.
    install -d -m 0755 "$1" "$1/vendor"
    install -d -m 0770 -o "$radio_uid" -g "$radio_uid" \
        "$1/vendor/secradio" "$1/vendor/radio"
}

prepare_radio_binder() {
    # binderfs creates its device as 0600 root:root. Share only this node
    # with the radio worker group; binder-control stays in the host stage.
    chown "0:$radio_uid" "$1"
    chmod 0660 "$1"
}

radio_config() {
    config=$work/$mode
    mkdir "$config/clients" "$config/control" "$config/no-dumps"
    mkdir "$config/no-dumps/cbd"
    chmod 0755 "$config/no-dumps" "$config/no-dumps/cbd"
    slots=$(radio_slots)
    install -d -m 0755 "$config${cp_slots%/*}"
    printf '%s\n' "$slots" > "$config$cp_slots"
    chmod 0444 "$config$cp_slots"
    radio_exec=$work/android-radio-exec
    [ -x "$radio_exec" ] || fail 'the radio launcher is missing from the kit'
    radio_uid=$("$radio_exec" id)
    case $radio_uid in ''|*[!0-9]*) fail 'unexpected radio UID' ;; esac
    prepare_radio_data "$config/data"
}

# Each application stage gets a fresh binderfs, properties and logs.
run_radio_guest() {
    radio_action=$1
    config=$work/$radio_action
    [ -x "$work/android-radio-bionic" ] || fail 'the Bionic probe is missing from the kit'
    set -- --dev-bind "$work/binderfs/binder" /dev/binder \
        --ro-bind "$radio_exec" /trial/android-radio-exec \
        --dir /trial/vendor --ro-bind "$work/android-radio-bionic" /trial/vendor/radio-bionic-probe \
        --ro-bind "$repo/modem/android-radio-guest.sh" /trial/radio-guest.sh \
        --ro-bind "$config/sys" /sys \
        --bind "$config/clients" /trial/clients \
        --ro-bind "$config/control" /trial/control \
        --ro-bind "$config/no-dumps" /data/log \
        --ro-bind "$config/no-dumps" /data/vendor/log \
        --ro-bind "$config/no-dumps" /data/vendor/ramdump \
        --dir /mnt/vendor --bind "$config/media/efs" /mnt/vendor/efs \
        --symlink /mnt/vendor/efs /efs
    if [ "$radio_action" = radio ]; then
        for node in $cp_nodes; do
            set -- "$@" --dev-bind "$work/radio-dev/$node" "/dev/$node"
        done
        # Stock init.baseband.rc links /dev/mbin0 to the radio partition.
        # Both names show the same verified read-only RAM file, nothing else.
        set -- "$@" --dir /dev/block --dir /dev/block/by-name \
            --ro-bind "$config/media/radio.bin" /dev/block/by-name/radio_a \
            --ro-bind "$config/media/radio.bin" /dev/mbin0
    fi
    init_check "$radio_action" "$@"
}

watch_fault() {
    printf 'CP watch stopped: %s\n' "$1"
    : > "$work/radio/watch-failed"
    : > "$work/radio/control/stop"
}

watch_time() {
    read -r uptime _ < /proc/uptime || return 1
    now=${uptime%%.*}
}

watch_cp() {
    watch_time || { watch_fault clock; return 1; }
    until_time=$((now + radio_limit))
    online_since=
    previous=
    while [ -d "$work/radio/control" ] && [ ! -f "$work/radio/finished" ] &&
        [ ! -f "$work/radio/control/stop" ]; do
        watch_time || { watch_fault clock; return 1; }
        if [ "$now" -ge "$until_time" ]; then
            watch_fault deadline
            return 1
        fi
        if [ -f "$work/radio/report/started" ]; then
            state=$(cp_status) || state=UNKNOWN
            if [ "$previous" != "$state" ]; then
                printf 'CP state: %s\n' "$state"
                previous=$state
            fi
            case $state in
                ONLINE)
                    if [ -z "$online_since" ]; then online_since=$now; fi
                    # Publish only after a fresh sample following the guest's
                    # second report and at least 30 seconds without a loss.
                    if [ -f "$work/radio/report/at60" ] && [ "$((now - online_since))" -ge 30 ] &&
                        [ ! -f "$work/radio/stable" ]; then
                        : > "$work/radio/stable"
                    fi
                    ;;
                OFFLINE|BOOTING|LOADER_DONE)
                    if [ -n "$online_since" ]; then watch_fault "$state"; return 1; fi
                    ;;
                *) watch_fault "$state"; return 1 ;;
            esac
        fi
        sleep 0.2 || { watch_fault sleep; return 1; }
    done
}

# One writer publishes the exit code by rename, including on early failures.
finish_radio() {
    printf '%s\n' "$1" > "$work/radio/.finished" &&
        mv "$work/radio/.finished" "$work/radio/finished"
}

radio_active() {
    [ ! -e "$work/radio/control/stop" ] && [ ! -e "$work/radio/finished" ] &&
        [ ! -e "$work/radio/watch-failed" ] && kill -0 "$watch_pid" "$supervisor_pid" 2>/dev/null
}

check_radio_result() {
    radio_active && [ -f "$work/radio/stable" ] && [ "$(cp_status)" = ONLINE ] ||
        { echo 'CP did not stay ONLINE or supervision ended'; return 1; }
    for point in 30 60; do
        sample=$work/radio/report/at$point
        grep -Fxq 'vendor.cbd.boot_done: 1' "$sample" ||
            { echo "CP ONLINE but boot not confirmed at ${point}s"; return 1; }
        for worker in init servicemanager rild cbd; do
            grep -Fxq "$worker: alive" "$sample" ||
                { echo "$worker not alive at ${point}s"; return 1; }
        done
        if grep -Fxq 'radio services: 0' "$sample"; then
            echo "CP booted but no radio services at ${point}s"
            return 1
        fi
        for service in config.IRadioConfig/default data.IRadioData/slot1 messaging.IRadioMessaging/slot1 \
            modem.IRadioModem/slot1 network.IRadioNetwork/slot1 sim.IRadioSim/slot1 voice.IRadioVoice/slot1; do
            grep -Fxq "android.hardware.radio.$service" "$sample" ||
                { echo "CP booted but missing $service at ${point}s"; return 1; }
        done
    done
    [ "$(cp_status)" = ONLINE ] && radio_active
}

# Only this host owns control. A fresh request follows getprop=1 and
# serves as the end marker for the prefix checked by the verifier.
answer_nv_request() {
    [ -f "$config/report/nv-request" ] || return 0
    [ ! -e "$config/control/nv-verified" ] && [ ! -e "$config/control/nv-denied" ] || return 0
    decision=denied
    if timeout -k 1 8 python3 -I "$repo/modem/android-radio-report.py" \
        --verify-nv "$config" "$radio_sha256" > "$config/nv-result"; then
        decision=verified
    fi
    printf 'NV trace %s: ' "$decision"
    if [ -s "$config/nv-result" ]; then cat "$config/nv-result"; else echo 'verifier unavailable or timed out'; fi
    radio_active || return 0
    : > "$config/control/nv-$decision"
}

# Keep the kernel reader outside the guest. It starts at the end of the
# kernel ring and closes before finished is published, including on failure.
start_cp_events() {
    timeout -k 1 "$((radio_limit + 5))" python3 -I "$repo/modem/android-radio-report.py" \
        --observe-cp "$config" "$cp_state" &
    events_pid=$!
    wait_events || { echo 'CPIF kernel or passive CASS reader unavailable'; return 1; }
}

wait_events() {
    for _tick in $(seq 1 50); do
        kill -0 "$events_pid" 2>/dev/null || break
        [ ! -f "$config/events-ready" ] || return 0
        sleep 0.1
    done
    return 1
}

# shellcheck disable=SC2329 # Invoked by the supervisor EXIT trap.
finish_observed_radio() {
    guest_code=$1
    if [ -n "$events_pid" ]; then
        : > "$config/events-end"
        if ! wait "$events_pid"; then
            echo 'CPIF kernel or passive CASS reader failed'
            [ "$guest_code" -ne 0 ] || guest_code=1
        fi
    fi
    finish_radio "$guest_code"
}

# The loader is host-only. A timeout leaves the per-boot reservation in place.
load_custos() {
    timeout -k 1 10 python3 -I "$repo/modem/android-radio-report.py" --load-custos ||
        fail 'custos launch not confirmed, radio guest was not started'
    : > "$config/custos-ready"
}

radio_start() {
    [ -f "$work/services-ok" ] || fail 'run the device-free services stage successfully first'
    [ "$(cp_status)" = OFFLINE ] || fail 'radio requires a cold OFFLINE CP'
    radio_config
    stage_radio_efs
    prepare_radio_cert "$config/media/efs"
    prepare_factory_dir "$config/media/efs"
    copy_radio_image "$config/media/radio.bin"
    make_cp_nodes
    make_trial_binder
    load_custos
    [ "$(cp_status)" = OFFLINE ] || fail 'CP no longer OFFLINE after custos'
    printf '%s\n' 'radio: verified read-only radio image; private EFS copy; four CPIF nodes'
    : > "$work/radio/supervisor"
    (
        events_pid=
        trap 'finish_observed_radio "$?"' EXIT
        start_cp_events
        run_radio_guest radio
    ) 9>&- >> "$work/radio/supervisor" 2>&1 &
    supervisor_pid=$!
    watch_cp 9>&- > "$work/radio/cp-watch" 2>&1 &
    watch_pid=$!

    # The RIL goes first and may take up to 30 s to report NV validation.
    for second in $(seq 0 75); do
        radio_active || break
        [ ! -f "$work/radio/report/started" ] || break
        answer_nv_request
        sleep 1
    done
    if [ ! -f "$work/radio/report/started" ]; then
        if grep -Fxq 'NV gate closed, cbd was not started' "$config/output" 2>/dev/null; then
            fail 'NV gate closed, cbd was not started'
        fi
        [ -f "$config/events-ready" ] || fail 'CPIF kernel or passive CASS reader unavailable before radio startup'
        fail 'the radio supervisor did not reach CP startup'
    fi
    echo 'RIL ready and AYH3 TOC confirmed, cbd launched'
    for second in $(seq 0 106); do
        if [ "$((second % 5))" -eq 0 ]; then
            printf 'CP +%ss: %s\n' "$second" "$(cp_status)"
        fi
        radio_active || break
        if [ -f "$work/radio/report/at60" ]; then
            [ ! -f "$work/radio/stable" ] && [ "$(cp_status)" = ONLINE ] || break
        fi
        sleep 1
    done
    report_radio "$work/radio" startup 7 12 30 60
    check_radio_result || fail 'radio observations did not pass'
    if [ "${SINOPIA_KEEP:-0}" = 1 ]; then
        printf '%s\n' 'radio remains active for the Wi-Fi scans; run stop when done'
    else
        radio_stop
    fi
}

radio_halt() {
    [ -d "$work/radio/control" ] || return 0
    : > "$work/radio/control/stop"
    if [ -f "$work/radio/supervisor" ]; then
        for second in $(seq 1 20); do
            [ ! -f "$work/radio/finished" ] || break
            sleep 1
        done
        [ -f "$work/radio/finished" ] || {
            printf '%s\n' 'radio stop timed out; trial still mounted' >&2
            return 1
        }
        result=$(cat "$work/radio/finished") || return 1
        case $result in
            0) ;;
            ''|*[!0-9]*) echo 'invalid radio supervisor result' >&2; return 1 ;;
            *) echo "radio supervisor exited with $result" >&2; return 1 ;;
        esac
        if [ -f "$work/radio/watch-failed" ]; then
            grep -E '^CP watch stopped: [A-Za-z_]+$' "$work/radio/cp-watch" >&2 || echo 'CP watch failed' >&2
            return 1
        fi
    fi
}

radio_stop() {
    [ -d "$work/radio/control" ] || fail 'no radio stage to stop'
    stop_status=0
    radio_halt || stop_status=$?
    efs_readonly
    if [ -f "$work/radio/output" ]; then radio_messages "$work/radio/output"; fi
    report_radio "$work/radio" stop
    state=$(cp_status) || state=UNKNOWN
    printf '%s\n' "$state" > "$work/radio/after-stop"
    printf 'CP after stop: %s; EFS block read-only\n' "$state"
    [ "$state" != UNKNOWN ] || fail 'could not determine the CP state after stop'
    return "$stop_status"
}

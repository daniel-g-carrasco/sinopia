# SPDX-License-Identifier: GPL-3.0-or-later
# shellcheck shell=sh
# shellcheck disable=SC2154 # The private init supervisor supplies the environment.

tee_note() {
    printf '%s\n' "$1" >> /trial/report/status
}

tee_directories() {
    # Finish each subtree before handing over its parent. No DAC override.
    set -- /dev/socket/iwt/ca /dev/socket/iwt
    if [ "$TEE_LEVEL" = tee-vault ]; then set -- "$@" /dev/socket/vaultkeeper; fi
    /system/bin/mkdir -p "$@" || return 1
    /system/bin/chmod 0770 "$@" || return 1
    /system/bin/chown "$SYSTEM_ID:$SYSTEM_ID" "$@"
}

stop_tee() {
    stop_client vaultkeeperd "${vk_pid:-}" tee || :
    vk_pid=
    stop_client tzts_daemon "${ts_pid:-}" tee || :
    ts_pid=
    stop_client tzdaemon "$tz_pid" tee || :
    tz_pid=
}

tee_listener() {
    # Inspect the private network namespace, without walking a directory
    # owned by system and without connecting to a protected service.
    /system/bin/awk '
        $4 == "00010000" && $5 == "0001" && $6 == "01" &&
        $8 == "/dev/socket/vaultkeeper/vaultkeeper" {found++}
        END {exit !(found == 1)}
    ' "$1"
}

tee_check() {
    [ ! -e /trial/control/stop ] || { tee_note cancelled; return 1; }
    kill -0 "$init_pid" || { tee_note init-exited; return 1; }
    for worker in tzdaemon tzts_daemon vaultkeeperd; do
        property=vendor.$worker
        expected=Ready
        case $worker in
            tzdaemon) pid=$tz_pid ;;
            tzts_daemon) pid=$ts_pid ;;
            vaultkeeperd)
                [ "${TEE_LEVEL:-}" = tee-vault ] || continue
                pid=$vk_pid
                property=vendor.security.vaultkeeper.native
                expected=1
                ;;
        esac
        state=absent
        if [ -n "$pid" ]; then
            state=alive
            kill -0 "$pid" 2>/dev/null || state=exited
        fi
        value=$(/system/bin/timeout 2 /system/bin/getprop "$property") ||
            { tee_note property-error; return 1; }
        case $value in
            '') value='unset' ;;
            "$expected") ;;
            *) value=other ;;
        esac
        tee_note "$worker $state $value"
        [ "$state" != exited ] || return 1
        if [ "$state" = absent ] && [ "$value" != unset ]; then return 1; fi
        case $worker in
            tzdaemon) a_ready=$value ;;
            tzts_daemon) b_ready=$value ;;
            vaultkeeperd)
                listener=absent
                if tee_listener /proc/net/unix; then listener=listening; fi
                tee_note "vault-socket $listener"
                [ -n "$pid" ] || [ "$listener" = absent ] || return 1
                vk_ready=no
                if [ "$value" = 1 ] && [ "$listener" = listening ]; then vk_ready=yes; fi
                ;;
        esac
    done
    /system/bin/awk '
        $8 ~ /^@local\.socket\.tzdaemon@*$/ {print "local.socket.tzdaemon"}
        $8 ~ /^\/dev\/socket\/iwt\// {print "iwt"}
        $8 == "/dev/socket/dlm" {print "dlm"}
        $8 == "/dev/socket/tz" {print "tz"}
    ' /proc/net/unix >> /trial/report/sockets || echo unavailable >> /trial/report/sockets
    [ ! -e /trial/control/stop ]
}

tee_driver_ready() {
    case $TEE_LEVEL in tee-driver|tee-vault) ;; *) return 0 ;; esac
    # With one driver, AYH3 has main, the loader and a session waiter.
    # Ready alone is also published for an empty directory.
    threads=$(/system/bin/awk '$1 == "Threads:" {print $2}' "/proc/$ts_pid/status") || return 1
    if [ "$threads" != 3 ]; then tee_note driver-waiter-missing; return 1; fi
    if [ ! -f /trial/control/driver-read ]; then
        : > /trial/report/check-driver
        tee_note driver-read-pending
        return 1
    fi
    tee_note driver-evidence
}

tee_wait() {
    deadline=$(($(radio_seconds) + 10))
    while [ "$(radio_seconds)" -lt "$deadline" ]; do
        tee_check || return 1
        case $1 in
            tzdaemon) [ "$a_ready" != Ready ] || return 0 ;;
            tzts_daemon)
                [ "$a_ready" = Ready ] || return 1
                if [ "$b_ready" = Ready ] && tee_driver_ready; then return 0; fi
                ;;
            vaultkeeperd)
                [ "$a_ready" = Ready ] && [ "$b_ready" = Ready ] && tee_driver_ready || return 1
                [ "$vk_ready" != yes ] || return 0
                ;;
        esac
        /system/bin/sleep 1
    done
    tee_note ready-timeout
    return 1
}

run_tee() {
    case $TEE_LEVEL in tee-base|tee|tee-driver|tee-vault) ;; *) return 1 ;; esac
    tz_pid=
    ts_pid=
    vk_pid=
    tee_note setup
    [ ! -e /dev/block ] && [ ! -e /dev/binder ] && [ ! -e /dev/umts_cass ] &&
        [ ! -e /dev/tzirs ] && [ ! -e /vendor/bin/cass ] || return 1
    tee_directories || { tee_note directory-error; return 1; }
    tee_check || return 1
    /trial/tee-exec /vendor/bin/tzdaemon &
    tz_pid=$!
    tee_wait tzdaemon || return 1
    if [ "$TEE_LEVEL" != tee-base ]; then
        /system/bin/timeout 2 /system/bin/setprop vendor.TEEGRIS.loaded true
        tee_check && [ "$a_ready" = Ready ] || return 1
        /trial/tee-exec /vendor/bin/tzts_daemon &
        ts_pid=$!
        tee_wait tzts_daemon || return 1
    fi
    if [ "$TEE_LEVEL" = tee-vault ]; then
        /system/bin/sleep 1
        tee_check && [ "$a_ready" = Ready ] && [ "$b_ready" = Ready ] && tee_driver_ready || return 1
        [ ! -e /trial/control/stop ] || return 1
        /trial/tee-exec /vendor/bin/vaultkeeperd &
        vk_pid=$!
        tee_wait vaultkeeperd || return 1
    fi
    for _sample in 1 2 3 4 5; do
        /system/bin/sleep 1
        tee_check && [ "$a_ready" = Ready ] || return 1
        [ -z "$ts_pid" ] || [ "$b_ready" = Ready ] || return 1
        tee_driver_ready || return 1
        [ -z "$vk_pid" ] || [ "$vk_ready" = yes ] || return 1
    done
    tee_note stable
}

#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Try a decoder module for this boot and keep the original for rollback.
# Usage (as root): mfc-swap.sh status | load MODULE.ko | restore
# MFC_ORIGINAL may name the exact file loaded at boot if /sonda is not visible.
# AYH3 with DRM registers must use a boot test. Its remove callback leaks
# the register reservation and the second probe has caused a kernel panic.
set -eu

module=exynos_mfc
sys=/sys/module/$module
state=/run/mfc-swap
original=$state/original.ko
phase=idle

fail() { printf '%s\n' "$*" >&2; exit 1; }

nodes() {
    [ -c /dev/video6 ] && [ -c /dev/video7 ] &&
        [ "$(cat /sys/class/video4linux/video6/name 2>/dev/null)" = s5p-mfc-dec ] &&
        [ "$(cat /sys/class/video4linux/video7/name 2>/dev/null)" = s5p-mfc-enc ]
}

wait_for_nodes() {
    for _ in 1 2 3 4 5; do
        if nodes; then return 0; fi
        sleep 1
    done
    nodes
}

module_file() {
    [ -f "$1" ] && [ "$(modinfo -F name "$1")" = "$module" ]
}

idle_module() {
    [ "$(cat "$sys/refcnt" 2>/dev/null)" = 0 ] || fail "$module is busy or missing"
}

reload_blocked() {
    tree=/sys/firmware/devicetree/base
    [ -d "$tree" ] || return 0
    property=$(find -H "$tree" -type f -name drm_regs -print -quit) || return 0
    [ -n "$property" ] || return 1
    # Device tree encodes the flag as a big-endian cell. Any nonzero byte means enabled.
    bytes=$(od -An -tx1 "$property") || return 0
    case "$bytes" in *[1-9a-fA-F]*) return 0 ;; *) return 1 ;; esac
}

check_reload() {
    if reload_blocked; then
        fail 'Live reload is blocked: the MFC DRM register reservation cannot be safely reused. Load at boot.'
    fi
}

put_back() {
    if [ -d "$sys" ]; then
        rmmod "$module" || return 1
    fi
    insmod "$original" && wait_for_nodes
}

rollback() {
    rc=$?
    trap - EXIT
    trap '' HUP INT TERM
    case "$phase" in
        removing)
            # If rmmod was interrupted before the removal, the original is still loaded.
            if [ -d "$sys" ] && nodes; then phase=restored; fi ;;
    esac
    case "$phase" in
        removing|installing)
            if put_back; then
                echo 'Original module restored' >&2
                phase=restored
            else
                echo "Rollback failed. Saved original: $original" >&2
                rc=1
            fi ;;
    esac
    if [ "$phase" = restored ]; then rm -f -- "$original"; fi
    exit "$rc"
}

case "${1:-}:$#" in
    status:1|load:2|restore:1) ;;
    *) fail "Use status, load MODULE.ko or restore" ;;
esac
[ "$(id -u)" = 0 ] || fail 'Run as root'
umask 077
mkdir -p "$state"
exec 9>"$state/lock"
flock -n 9 || fail 'Another MFC swap is running'

case "$1" in
    status)
        if [ -d "$sys" ]; then
            printf '%s loaded, references: %s\n' "$module" "$(cat "$sys/refcnt")"
        else
            printf '%s is absent\n' "$module"
        fi
        if [ -f "$original" ]; then printf 'Saved original: %s\n' "$original"; fi
        if nodes; then
            printf '%s\n' '/dev/video6 s5p-mfc-dec' '/dev/video7 s5p-mfc-enc'
        else
            fail 'Video nodes do not match the test setup'
        fi
        if reload_blocked; then echo 'Live reload blocked. Use the boot test.'; fi ;;
    load)
        idle_module
        check_reload
        nodes || fail 'Video nodes do not match the test setup'
        [ ! -e "$original" ] || fail 'Restore the saved module first'
        case "$2" in /*) candidate=$2 ;; *) candidate=$PWD/$2 ;; esac
        boot_module=${MFC_ORIGINAL:-/sonda/modules/$module.ko}
        case "$boot_module" in /*) ;; *) fail 'MFC_ORIGINAL must be an absolute path' ;; esac
        module_file "$candidate" || fail 'Expected an exynos_mfc module file'
        module_file "$boot_module" || fail 'Set MFC_ORIGINAL to the exact exynos_mfc.ko loaded at boot'
        vermagic=$(modinfo -F vermagic "$candidate")
        boot_magic=$(modinfo -F vermagic "$boot_module")
        [ "${vermagic%% *}" = "$(uname -r)" ] &&
            [ "${vermagic#* }" = "${boot_magic#* }" ] || fail 'Module version magic does not match the running kernel'
        cmp -s "$candidate" "$boot_module" && fail 'Candidate and original have the same contents'
        marker="mfc-swap[$$]-$(date +%s)"
        printf '<6>%s\n' "$marker" > /dev/kmsg || fail 'Cannot mark the kernel log'
        install -m 0600 -- "$boot_module" "$original"
        phase=removing
        trap rollback EXIT
        trap 'exit 1' HUP INT TERM
        rmmod "$module" || fail 'Could not remove the original module'
        phase=installing
        insmod "$candidate" || fail 'Could not insert the candidate'
        wait_for_nodes || fail 'Candidate did not restore the expected video nodes'
        # Check the whole interval at kernel severity warning or higher.
        # Only the result travels outside dmesg, since unrelated messages can contain device details.
        if ! dmesg --raw --color=never | awk -v marker="$marker" '
            index($0, marker) { found = 1 }
            found && /^<[0-4]>/ { warned = 1 }
            END { exit (!found || warned) }
        '; then
            fail 'Kernel log has new warnings or the start marker is missing'
        fi
        phase=idle
        echo 'Candidate loaded. Use restore to return to the original module.' ;;
    restore)
        [ -f "$original" ] || fail 'There is no saved module for this boot'
        if [ -d "$sys" ]; then
            idle_module
            check_reload
        fi
        put_back || fail "Could not restore the original. Saved copy: $original"
        rm -f -- "$original"
        echo 'Original module restored' ;;
esac

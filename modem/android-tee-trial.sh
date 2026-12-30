#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# On the tablet, inside a private mount namespace: LEVEL RESULT_DIRECTORY.
# Run one foreground TEE trial. Keep all unfiltered output on local tmpfs.
# android-root.sh returns in library mode. ShellCheck follows its exit instead.
# shellcheck disable=SC2317
set -eu
umask 077
ulimit -c 0

owned=0
checks=1 prepare=SKIP hashes=SKIP init=SKIP recheck=SKIP level=SKIP
stop=SKIP diagnostics=SKIP copy=SKIP raw=SKIP clean=SKIP final=SKIP

trial_error() {
    printf 'tee-trial: %s\n' "$1" >&2
    exit 1
}

trial_kit() (
    cd -- "$kit" || exit 1
    # A truncated manifest can still pass sha256sum -c.
    set -- android-selinux.so modem/android-root.sh modem/android-radio-host.sh \
        modem/android-radio-guest.sh modem/android-radio-report.py modem/android-radio-exec \
        modem/android-radio-bionic modem/android-tee-exec modem/android-tee-guest.sh \
        modem/android-tee-host.sh modem/android-tee-init.so modem/android-tee-trial.sh sonda/super.sh
    for file do
        [ -f "$file" ] && [ ! -L "$file" ] &&
            awk -v file="$file" '$2 == file {n++} END {exit n != 1}' SHA256SUMS || exit 1
    done
    [ "$(wc -l < SHA256SUMS)" -eq "$#" ] && sha256sum --strict -c --status SHA256SUMS
)

trial_checks() (
    swap_off || fail 'swap must be off'
    efs_readonly
    [ "$(cp_status)" = OFFLINE ] || fail 'expected an OFFLINE modem'
    required=$(tee_nodes)
    set --
    for node in $(tee_nodes all); do
        case " $required " in
            *" $node "*) ;;
            *) [ -e "/dev/$node" ] || continue ;;
        esac
        set -- "$@" "/dev/$node"
    done
    report_stage_logs --tee-preflight "$@"
)

trial_stage() {
    sh "$cmd" "$@" >/dev/null 2>&1
}

trial_copy() (
    # Only the TEE branch of diagnostics is eligible for export.
    directory=${1#Filtered diagnostics in }
    case "$directory" in
        /run/sinopia-radio-diag.????????) ;;
        *) exit 1 ;;
    esac
    [ -s "$directory/tee.txt" ] && [ ! -L "$directory/tee.txt" ] || exit 1
    set -C
    cat "$directory/tee.txt" > "$out/tee.txt"
)

trial_raw() (
    swap_off || exit 1
    saved=$(mktemp -d /run/sinopia-tee-raw.XXXXXXXX) || exit 1
    printf 'Private local logs in %s\n' "$saved"
    for file in strace kmsg output events; do
        source=$work/tee/$file
        [ -f "$source" ] && [ ! -L "$source" ] || continue
        install -m 0600 "$source" "$saved/$file" || exit 1
    done
    exit 0
)

# shellcheck disable=SC2329 # EXIT trap.
trial_finish() {
    result=$1
    trap - EXIT
    trap '' HUP INT TERM
    set +e
    if [ "$owned" = 1 ]; then
        if [ "$level" != SKIP ] && [ -d "$work/tee" ]; then
            trial_stage stop
            stop=$?
            message=$(sh "$cmd" diagnostics 2>/dev/null)
            diagnostics=$?
            if [ "$diagnostics" = 0 ]; then
                trial_copy "$message"
                copy=$?
            fi
            if [ "$keep_raw" = 1 ]; then
                trial_raw
                raw=$?
            fi
        elif [ "$result" = 0 ]; then
            result=1
        fi
        trial_stage clean
        clean=$?
        (tablet_fresh && trial_checks)
        final=$?
    fi
    for status in "$checks" "$prepare" "$hashes" "$init" "$recheck" "$level" \
        "$stop" "$diagnostics" "$copy" "$raw" "$clean" "$final"; do
        case $status in 0|SKIP) ;; *) [ "$result" != 0 ] || result=$status ;; esac
    done
    printf 'END checks=%s prepare=%s hashes=%s init=%s recheck=%s level=%s stop=%s diagnostics=%s copy=%s raw=%s clean=%s final=%s rc=%s\n' \
        "$checks" "$prepare" "$hashes" "$init" "$recheck" "$level" "$stop" "$diagnostics" "$copy" "$raw" "$clean" "$final" "$result"
    exit "$result"
}

trap 'trial_finish $?' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP
[ "$#" = 2 ] || trial_error 'expected LEVEL RESULT_DIRECTORY'
chosen=$1
out=$2
keep_raw=${SINOPIA_KEEP_RAW:-0}
case $keep_raw in 0|1) ;; *) trial_error 'SINOPIA_KEEP_RAW must be 0 or 1' ;; esac
for tool in awk blockdev bwrap cat chgrp chmod chown cp dd dirname dmsetup dumpe2fs find \
    findmnt flock grep head id install ionice ln lsblk mkdir mkfifo mknod mktemp mount mv \
    nice od python3 readlink realpath rm seq sh sha256sum sleep stat strace timeout tr \
    umount uname unshare wc; do
    command -v "$tool" >/dev/null || trial_error "missing tool $tool"
done
kit=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
trial_kit || trial_error 'incomplete kit or SHA256SUMS mismatch'
cmd=$kit/modem/android-root.sh
set -- --library
# shellcheck source=modem/android-root.sh
. "$cmd"
# shellcheck source=modem/android-radio-host.sh
. "$repo/modem/android-radio-host.sh"
# shellcheck source=modem/android-tee-host.sh
. "$repo/modem/android-tee-host.sh"
tee_level=$chosen
tee_authorize
[ "$(findmnt -rn -T / -o PROPAGATION)" = private ] || fail 'private mount namespace required'
tablet_setup
tablet_fresh
[ ! -e "$tee_reservation" ] || fail 'a TEE attempt already ran this boot'
trial_checks
[ -n "$out" ] && [ ! -L "$out" ] || fail 'invalid result directory'
out=$(realpath -m -- "$out")
case "$out/" in "$work/"*|"$tee_reservation/"*) fail 'result directory overlaps trial' ;; esac
if [ ! -e "$out" ]; then mkdir -m 0700 -- "$out"; fi
[ -d "$out" ] && [ -w "$out" ] && [ -z "$(find "$out" -mindepth 1 -printf x -quit)" ] ||
    fail 'expected an empty writable result directory'
checks=0
export SINOPIA_KEEP=1 SINOPIA_TRACE=0
owned=1
prepare=0
trial_stage prepare "$kit/android-selinux.so" || prepare=$?
[ "$prepare" = 0 ] || exit "$prepare"
hashes=0
tee_stock || hashes=$?
[ "$hashes" = 0 ] || trial_error 'unexpected stock daemon hash'
init=0
trial_stage init || init=$?
[ "$init" = 0 ] || exit "$init"
recheck=0
trial_checks || recheck=$?
[ "$recheck" = 0 ] || exit "$recheck"
level=0
trial_stage "$tee_level" || level=$?
exit "$level"

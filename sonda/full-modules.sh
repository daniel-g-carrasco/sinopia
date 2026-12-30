#!/system/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Load the matching rebuilt drivers for the full kernel.
# Usage: full-modules.sh watchdog | early | late [rescue] | retry
set -eu
export PATH=/system/bin
# shellcheck source=sonda/common.sh
. /sonda/common.sh
# shellcheck source=sonda/userdata-layout.sh
. /sonda/userdata-layout.sh

load_list() (
    cd "$1" || exit 1
    list=${2:-modules.load}
    watchdog=${3:-}
    [ -s "$list" ] || exit 1
    failed=0
    while IFS= read -r file; do
        name=$(printf '%s' "${file%.ko}" | tr '-' '_')
        # A driver may be present already, even if its probe has deferred.
        [ -d "$MODULE_SYSFS/$name" ] && continue
        set -- "./$file"
        if [ "$file" = "$watchdog" ]; then
            # insmod does not read the kernel command line like toolbox modprobe.
            set -f
            # shellcheck disable=SC2013 # The command line is one line of words.
            for entry in $(cat /proc/cmdline); do
                case $entry in
                    "$name".tmr_atboot=[01]) set -- "./$file" "${entry#*.}" ;;
                esac
            done
            set +f
        fi
        run insmod "$@" || failed=1
    done < "$list"
    return "$failed"
)

protected_modules_loaded() {
    [ -s "$FULL_MODULES_BOOT/modules.pkvm" ] || return 1
    result=0
    while IFS= read -r file; do
        name=$(printf '%s' "${file%.ko}" | tr '-' '_')
        if [ ! -d "$MODULE_SYSFS/$name" ]; then
            log "modules: $file did not load before pKVM finalization"
            result=1
        fi
    done < "$FULL_MODULES_BOOT/modules.pkvm"
    return "$result"
}

unpack_bundle() (
    cd "$1" || exit 1
    [ -f "$FULL_MODULES_ARCHIVE" ] || return 1
    if ! matches_sha256 "$FULL_MODULES_ARCHIVE" "$FULL_MODULES_BOOT/bundle.sha256"; then
        log "modules: archive checksum differs on $2"
        return 1
    fi
    mkdir -p "$FULL_MODULES_TREE" && mount -t tmpfs -o mode=0755 tmpfs "$FULL_MODULES_TREE" || return 1
    if tar -xzf "$FULL_MODULES_ARCHIVE" -C "$FULL_MODULES_TREE" && [ -s "$tree/modules.load" ]; then
        log "modules: archive verified on $2"
        return 0
    fi
    umount "$FULL_MODULES_TREE"
    return 1
)

from_media() (
    case $1 in
        userdata)
            sh "$USERDATA_SCRIPT" mount-top-ro "$FULL_MODULES_MEDIA" || return 1
            location=$FULL_MODULES_MEDIA/$SUBVOLUMES ;;
        card)
            sh "$ALPINE_SCRIPT" mount-card-ro "$FULL_MODULES_MEDIA" || return 1
            location=$FULL_MODULES_MEDIA ;;
    esac
    result=0
    unpack_bundle "$location/$FULL_MODULES_DIR/$release" "$1" || result=1
    if ! umount "$FULL_MODULES_MEDIA"; then
        [ "$result" -ne 0 ] || umount "$FULL_MODULES_TREE"
        return 2
    fi
    return "$result"
)

release=$(uname -r)
[ "$(module_mode "$release")" = full ] || exit 1
tree=$FULL_MODULES_TREE$KERNEL_MODULES_DIR/$release
case ${1:-} in
    watchdog)
        read -r watchdog < "$FULL_MODULES_BOOT/watchdog"
        load_list "$FULL_MODULES_BOOT" modules.watchdog "$watchdog"
        ;;
    early)
        load_list "$FULL_MODULES_BOOT" modules.early
        protected_modules_loaded
        ;;
    late)
        [ ! -e "$FULL_MODULES_READY" ] || exit 0
        full_boot_guard arm || { log "modules: stopping before the full archive"; exit 1; }
        if [ "${2:-}" = rescue ]; then
            set -- card userdata
        else
            set -- userdata card
        fi
        for medium do
            result=0
            from_media "$medium" || result=$?
            case $result in 0) break ;; 2) exit 1 ;; esac
        done
        [ "$result" -eq 0 ] || exit 1
        if ! load_list "$tree"; then
            umount "$FULL_MODULES_TREE"
            exit 1
        fi
        touch "$FULL_MODULES_READY"
        ;;
    retry) full_boot_guard clear ;;
    *) exit 2 ;;
esac

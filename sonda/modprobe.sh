#!/system/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Select the matching ramdisk index for the kernel's early pKVM requests.
# All other invocations keep Samsung's toolbox and its original arguments.
set -eu
export PATH=/system/bin
# shellcheck source=sonda/common.sh
. /sonda/common.sh

if [ "$#" -eq 3 ] && [ "$1" = -q ] && [ "$2" = -- ] &&
        [ "$(uname -r)" = "$(cat "$FULL_MODULES_BOOT/release")" ]; then
    # finalize_pkvm runs after ksysfs_init, but before /init mounts sysfs.
    if [ ! -r "$FULL_KERNEL_NOTES" ]; then
        mount -t sysfs sysfs /sys
        trap 'umount /sys || :' EXIT
    fi
    if ! matches_sha256 "$FULL_KERNEL_NOTES" "$FULL_MODULES_BOOT/$FULL_NOTES_HASH"; then
        log "pKVM: the probe does not match the running kernel" || :
        exit 1
    fi
    log "pKVM: loading $3 from the full ramdisk" || :
    /system/bin/toolbox modprobe -d "$FULL_MODULES_BOOT" "$@"
    exit
fi

exec /system/bin/toolbox modprobe "$@"

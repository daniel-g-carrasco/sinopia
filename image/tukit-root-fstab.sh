#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Supply the root entry required by tukit while it finalizes a snapshot.
set -eu

# shellcheck source=sonda/userdata-layout.sh
. /usr/libexec/sinopia-userdata-layout.sh

mountpoint -q "$BOOT_STATE_PATH" || exit 0
options=ro,noauto,x-sinopia-root-fstab

remove_entry() {
    # Remove only our temporary line. Leave any operator entry in place.
    tab=$1
    pattern="^UUID=[-[:xdigit:]]+ / btrfs $options 0 0$"
    if grep -Eq "$pattern" "$tab"; then
        sed -Ei "\|$pattern|d" "$tab"
    fi
}

case ${1:-} in
    finalize-pre)
        is_subvol_id "$3"
        tab=/$SNAPSHOT_DIR/$3/snapshot/etc/fstab
        if ! awk '$1 !~ /^#/ && $2 == "/" {found=1} END {exit !found}' "$tab"; then
            uuid=$(findmnt -rn -o UUID --mountpoint /)
            [ -n "$uuid" ]
            sed -i "\$a UUID=$uuid / btrfs $options 0 0" "$tab"
        fi
        ;;
    finalize-post)
        [ "${3:-}" != discarded ] || exit 0
        is_subvol_id "$2"
        snapshot=/$SNAPSHOT_DIR/$2/snapshot
        # A transaction works on a writable copy. The probe expects a
        # read-only snapshot, independently of how tukit handles the flag.
        [ -d "$snapshot" ] || exit 0
        btrfs property set -ts "$snapshot" ro true
        remove_entry "$snapshot/etc/fstab"
        ;;
    boot)
        # Recover an interrupted finalize-post. The noauto line leaves
        # the root chosen by the probe in place until we remove it here.
        remove_entry /etc/fstab
        ;;
esac

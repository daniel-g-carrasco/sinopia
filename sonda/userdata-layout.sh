#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Shared Btrfs layout and boot record for provisioning, the probe and systemd.
# shellcheck disable=SC2034 # Layout paths are used by the sourcing scripts.

SINOPIA_LABEL=sinopia
SUBVOLUMES=@
SNAPSHOT_DIR=.snapshots
SNAPSHOTS=$SUBVOLUMES/$SNAPSHOT_DIR
FIRST_SNAPSHOT_NUMBER=1
FIRST_SNAPSHOT=$SNAPSHOTS/$FIRST_SNAPSHOT_NUMBER/snapshot
SHARED_DIRS="$SNAPSHOT_DIR var home root opt srv usr/local"
BOOT_STATE_SUBVOL=$SUBVOLUMES/boot-state
BOOT_STATE_PATH=/var/lib/sinopia/boot
TUKIT_ROOT_FSTAB=/etc/tukit/plugins/50-sinopia-root-fstab
LAYOUT_VERSION=1
ATTEMPT_LIMIT=2

is_subvol_id() {
    case $1 in
        ''|0*|*[!0-9]*) return 1 ;;
        *) return 0 ;;
    esac
}

is_sinopia_signature() {
    newline='
'
    case "$newline$1$newline" in *"${newline}TYPE=btrfs$newline"*) ;; *) return 1 ;; esac
    case "$newline$1$newline" in *"${newline}LABEL=$SINOPIA_LABEL$newline"*) ;; *) return 1 ;; esac
}

# One line: last good subvolume ID, pending ID, attempts spent on that ID.
read_boot_state() {
    IFS=' ' read -r good pending attempts extra < "$1/boot" || return 1
    [ -z "$extra" ] || return 1
    [ "$good" = 0 ] || is_subvol_id "$good" || return 1
    case "$pending:$attempts" in
        0:0) return 0 ;;
        0:*|*:0|*:0*|*:) return 1 ;;
    esac
    is_subvol_id "$pending" && is_subvol_id "$attempts" &&
        [ "$attempts" -le "$ATTEMPT_LIMIT" ]
}

write_boot_state() (
    umask 077
    record=$(mktemp "$1/.boot.XXXXXXXX") || exit 1
    trap 'rm -f "$record"' EXIT
    printf '%s %s %s\n' "$2" "$3" "$4" > "$record" &&
        sync &&
        mv -f "$record" "$1/boot" &&
        sync
)

boot_choice() {
    # Invalid or exhausted candidates are handled just like a failed mount.
    if boot_allowed "$1"; then
        printf '%s\n' "$1"
    elif boot_allowed "$good"; then
        printf '%s\n' "$good"
    fi
}

boot_allowed() {
    is_subvol_id "$1" && { [ "$1" != "$pending" ] || [ "$attempts" -lt "$ATTEMPT_LIMIT" ]; }
}

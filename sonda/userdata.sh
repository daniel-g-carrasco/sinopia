#!/system/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Find and mount the next Sinopia snapshot, or leave PID 1 with Alpine.
# Usage: userdata.sh rescue-key | prepare | cancel | mount-top-ro <directory>
set -eu
export PATH=/system/bin
export LC_ALL=C

# shellcheck source=sonda/common.sh
. /sonda/common.sh
# shellcheck source=sonda/userdata-layout.sh
. /sonda/userdata-layout.sh

TOP=/mnt/sinopia
BTRFS=/sonda/bin/btrfs
BLKID=/sonda/bin/blkid
EVTEST=/sonda/bin/evtest

mount_top_ro() {
    # Exit 2 means absent or a different file system. No mount was attempted.
    [ -b "$USERDATA_DEVICE" ] || return 2
    signature=$("$BLKID" -p -s TYPE -s LABEL -o export "$USERDATA_DEVICE") || return 2
    is_sinopia_signature "$signature" || return 2
    mkdir -p "$1" && mount -t btrfs -o ro,rescue=nologreplay,subvolid=5 "$USERDATA_DEVICE" "$1"
}

key_down() {
    # Query the current state: an event reader misses a key pressed earlier.
    for event in /sys/class/input/event*; do
        [ -r "$event/device/name" ] || continue
        read -r name < "$event/device/name"
        case "$1:$name" in
            "$1:$1"|gpio_keys:gpio-keys) ;;
            *) continue ;;
        esac
        status=0
        "$EVTEST" --query "/dev/input/${event##*/}" EV_KEY "$2" || status=$?
        [ "$status" -eq 10 ] && return 0
    done
    return 1
}

cancel() {
    # Detach the whole prepared tree, including /etc and any shared mounts.
    umount -l "$USERDATA_ROOT" 2>/dev/null || :
    umount "$TOP" 2>/dev/null || :
}

default_id() (
    result=$("$BTRFS" subvolume get-default "$TOP") || return 1
    set -f
    # shellcheck disable=SC2086 # The ID is the second field of the output.
    set -- $result
    [ "${1:-}" = ID ] && printf '%s\n' "${2:-}"
)

stage_snapshot() {
    is_subvol_id "$1" || return 1
    path=$("$BTRFS" inspect-internal subvolid-resolve "$1" "$TOP") || return 1
    case $path in
        "$SNAPSHOTS"/*/snapshot) ;;
        *) return 1 ;;
    esac
    snap=${path#"$SNAPSHOTS"/}
    snap=${snap%/snapshot}
    is_subvol_id "$snap" || return 1
    source=$TOP/$path
    grep -qF "<num>$snap</num>" "${source%/*}/info.xml" && [ -x "$source$HANDOVER_INIT" ] &&
        [ -d "$source/dev" ] && [ -d "$source/vendor" ] || return 1
    [ "$("$BTRFS" property get -ts "$source" ro)" = ro=true ] &&
        [ "$("$BTRFS" property get -ts "$source/etc" ro)" = ro=false ] || return 1

    mount -t btrfs -o "ro,subvolid=$1" "$USERDATA_DEVICE" "$USERDATA_ROOT" || return 1
    if mount -o bind "$source/etc" "$USERDATA_ROOT/etc"; then
        return 0
    fi
    umount -l "$USERDATA_ROOT"
    return 1
}

prepare() {
    # No tree-log replay even if Linux was interrupted.
    mount_top_ro "$TOP" || return "$?"
    trap cancel EXIT
    mkdir -p "$USERDATA_ROOT"
    # Only a volume with our completed provisioning marker is writable.
    state=$TOP/$BOOT_STATE_SUBVOL
    [ "$(cat "$state/layout")" = "$LAYOUT_VERSION" ] || return 1
    "$BTRFS" subvolume show "$state" > /dev/null
    for dir in $SHARED_DIRS; do
        "$BTRFS" subvolume show "$TOP/$SUBVOLUMES/$dir" > /dev/null
    done
    umount "$TOP"
    mount -t btrfs -o subvolid=5,compress=zstd "$USERDATA_DEVICE" "$TOP"
    read_boot_state "$state" || return 1
    candidate=$(default_id) || candidate=0
    is_subvol_id "$candidate" || candidate=0
    selected=$(boot_choice "$candidate")
    [ -n "$selected" ] || return 1
    if ! stage_snapshot "$selected"; then
        log "userdata: cannot mount subvolume $selected"
        # A failed mount should not retry the same root.
        [ "$selected" != "$good" ] && boot_allowed "$good" && stage_snapshot "$good" || return 1
        selected=$good
    fi
    if [ "$selected" != "$candidate" ]; then
        # The previous good root has been staged. Make the default reflect it
        # so transactional-update also sees the result of the rollback.
        "$BTRFS" subvolume set-default "$selected" "$TOP"
        log "userdata: rolled back to subvolume $selected"
    fi
    next=1
    [ "$selected" != "$pending" ] || next=$((attempts + 1))
    write_boot_state "$state" "$good" "$selected" "$next"
    printf '%s\n' "$state" > "$USERDATA_READY"
    log "userdata: subvolume $selected, attempt $next"
    trap - EXIT
}

case ${1:-} in
    rescue-key)
        key_down gpio_keys KEY_VOLUMEUP && key_down s2mpu15-power-keys KEY_VOLUMEDOWN
        ;;
    prepare) prepare ;;
    cancel) cancel ;;
    mount-top-ro) mount_top_ro "$2" ;;
    *) exit 2 ;;
esac

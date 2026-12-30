#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Put a Sinopia archive on an unmounted partition. Run as root from a live system.
# Usage: image/provision.sh --confirm-device /dev/PARTITION /dev/PARTITION ARCHIVE|-
set -eu
export LC_ALL=C

here=$(CDPATH='' cd "$(dirname "$0")" && pwd)
# shellcheck source=sonda/userdata-layout.sh
. "$here/../sonda/userdata-layout.sh"

die() {
    printf 'provision: %s\n' "$*" >&2
    exit 1
}

[ "$#" -eq 4 ] && [ "$1" = --confirm-device ] ||
    die "Usage: $0 --confirm-device /dev/PARTITION /dev/PARTITION ARCHIVE|-"
[ "$(id -u)" -eq 0 ] || die 'Run as root.'
device=$(realpath -e -- "$3")
confirmed=$(realpath -e -- "$2")
[ "$confirmed" = "$device" ] || die 'The partition and the confirmation differ.'
[ -b "$device" ] && [ "$(lsblk -dnro TYPE -- "$device")" = part ] ||
    die 'The target must be a block partition.'
archive=$4
[ "$archive" = - ] || { [ -f "$archive" ] && [ -r "$archive" ]; } ||
    die 'The archive is not a readable file.'

for tool in btrfs mkfs.btrfs blkid wipefs findmnt mountpoint flock tar zstd; do
    command -v "$tool" >/dev/null || die "Missing program: $tool"
done
for file in setup-boot.sh confirm-boot.sh sinopia-confirm-boot.service tukit-root-fstab.sh ../sonda/common.sh; do
    [ -r "$here/$file" ] || die "Missing deployment file: $file"
done

# Serialize provisioners, and refuse direct mounts, swap and devices held
# open by dm-crypt or similar layers before calling the formatter.
exec 9< "$device"
flock -n -x 9 || die 'The partition is locked.'
number=$(lsblk -dnro MAJ:MIN -- "$device")
[ -n "$number" ] && [ -d "/sys/dev/block/$number/holders" ] || die 'No sysfs entry for the partition.'
set -- "/sys/dev/block/$number/holders/"*
[ ! -e "$1" ] || die 'The partition has an active block device holder.'
mountpoints=$(lsblk -nr -o MOUNTPOINTS -- "$device")
[ -z "$mountpoints" ] || die 'The partition is mounted or in use as swap.'
if findmnt -rn --source "$device" >/dev/null; then
    die 'The partition is mounted.'
fi

top=$(mktemp -d)
root=$top/$FIRST_SNAPSHOT
cleanup() {
    if mountpoint -q "$top"; then
        umount -R "$top" || return
    fi
    rmdir "$top"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
printf 'Formatting %s as %s\n' "$device" "$SINOPIA_LABEL"
# mkfs.btrfs can leave an older signature at a different offset.
wipefs --all -- "$device"
mkfs.btrfs -f -L "$SINOPIA_LABEL" "$device"
mount -t btrfs -o subvolid=5,compress=zstd "$device" "$top"
btrfs subvolume create "$top/$SUBVOLUMES"
for dir in $SHARED_DIRS; do
    case $dir in */*) mkdir -p "$top/$SUBVOLUMES/${dir%/*}" ;; esac
    btrfs subvolume create "$top/$SUBVOLUMES/$dir"
done
btrfs subvolume create "$top/$BOOT_STATE_SUBVOL"
chmod 0700 "$top/$BOOT_STATE_SUBVOL"
mkdir -p "${root%/*}"
btrfs subvolume create "$root"
btrfs subvolume create "$root/etc"
for dir in $SHARED_DIRS; do
    mkdir -p "$root/$dir"
    # Start with these mounted so GNU tar restores their metadata in place.
    [ "$dir" = "$SNAPSHOT_DIR" ] || mount --bind "$top/$SUBVOLUMES/$dir" "$root/$dir"
done
tar --zstd --numeric-owner --xattrs --xattrs-include='*' --acls -xpf "$archive" -C "$root"
[ -x "$root/sbin/init" ] && [ -x "$root/usr/sbin/btrfs" ] ||
    die 'The archive lacks the Sinopia init or Btrfs tools.'

uuid=$(blkid -p -s UUID -o value "$device")
[ -n "$uuid" ] || die 'The new file system has no UUID.'
{
    printf '# The probe selects the root snapshot.\n'
    printf '/etc /etc none bind,x-initrd.mount 0 0\n'
    for dir in $SHARED_DIRS; do
        printf 'UUID=%s /%s btrfs subvol=%s/%s 0 0\n' "$uuid" "$dir" "$SUBVOLUMES" "$dir"
    done
    printf 'UUID=%s %s btrfs subvol=%s,nosuid,nodev,noexec 0 0\n' "$uuid" "$BOOT_STATE_PATH" "$BOOT_STATE_SUBVOL"
} > "$root/etc/fstab"

mkdir -p "$root/dev" "$root/vendor" "$root/proc" "$root/run" "$root/sys" "$root$BOOT_STATE_PATH"
# The image contains an empty file. Make a unique ID before the read-only boot.
# Linux's random UUID has the same on-disk form after removing the hyphens.
tr -d '-' < /proc/sys/kernel/random/uuid > "$root/etc/machine-id"
chmod 0444 "$root/etc/machine-id"
mkdir -p "$root/etc/snapper/configs" "$root/etc/sysconfig"
printf 'SNAPPER_CONFIGS="root"\n' > "$root/etc/sysconfig/snapper"
template=$root/usr/share/snapper/config-templates/default
[ -r "$template" ] || die 'The archive lacks the Snapper configuration template.'
sed -E 's/^(NUMBER_CLEANUP|TIMELINE_CREATE|TIMELINE_CLEANUP|EMPTY_PRE_POST_CLEANUP)="yes"/\1="no"/' \
    "$template" > "$root/etc/snapper/configs/root"
chmod 0600 "$root/etc/snapper/configs/root"
cat > "${root%/*}/info.xml" <<XML
<?xml version="1.0"?>
<snapshot>
  <type>single</type>
  <num>$FIRST_SNAPSHOT_NUMBER</num>
  <date>$(date -u '+%Y-%m-%d %H:%M:%S')</date>
  <description>Initial Sinopia installation</description>
</snapshot>
XML
sh "$here/setup-boot.sh" "$root"
for dir in $SHARED_DIRS; do
    [ "$dir" = "$SNAPSHOT_DIR" ] || umount "$root/$dir"
done
btrfs property set "$root" ro true
id=$(btrfs inspect-internal rootid "$root")
is_subvol_id "$id" || die 'Could not identify the initial snapshot.'
btrfs subvolume set-default "$id" "$top"
# The initial snapshot earns last-good status at its first successful boot.
write_boot_state "$top/$BOOT_STATE_SUBVOL" 0 0 0
printf '%s\n' "$LAYOUT_VERSION" > "$top/$BOOT_STATE_SUBVOL/layout"
sync -f "$top"

btrfs subvolume list "$top"
btrfs subvolume get-default "$top"
btrfs property get "$root" ro
btrfs filesystem usage "$top"

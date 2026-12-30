#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Confirm the currently booted snapshot when systemd has reached its target.
set -eu

# shellcheck source=sonda/userdata-layout.sh
. /usr/libexec/sinopia-userdata-layout.sh

# The same image also runs from tmpfs or in a container.
mountpoint -q "$BOOT_STATE_PATH" || exit 0
read_boot_state "$BOOT_STATE_PATH"
[ "$pending" != 0 ] || exit 0
id=$(btrfs inspect-internal rootid /)
[ "$id" = "$pending" ]
"$TUKIT_ROOT_FSTAB" boot
if systemctl is-active --quiet graphical.target; then
    # GDM can be started without a working session. Wait for logind to
    # report an active Wayland session on the tablet's seat.
    for _ in $(seq 1 60); do
        for session in $(loginctl list-sessions --no-legend --no-pager | awk '{print $1}'); do
            [ "$(loginctl show-session "$session" -p Type --value)" = wayland ] || continue
            [ "$(loginctl show-session "$session" -p Seat --value)" = seat0 ] || continue
            [ "$(loginctl show-session "$session" -p Active --value)" = yes ] || continue
            write_boot_state "$BOOT_STATE_PATH" "$id" 0 0
            exit 0
        done
        sleep 2
    done
    echo 'No active Wayland session on seat0.' >&2
    exit 1
fi
write_boot_state "$BOOT_STATE_PATH" "$id" 0 0

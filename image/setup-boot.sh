#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Install the files used by a provisioned system. Usage: setup-boot.sh TREE
set -eu

here=$(CDPATH='' cd "$(dirname "$0")" && pwd)
root=${1:?pass the system tree}
# shellcheck source=sonda/common.sh
. "$here/../sonda/common.sh"
# shellcheck source=sonda/userdata-layout.sh
. "$here/../sonda/userdata-layout.sh"

install -D -m 755 "$here/confirm-boot.sh" "$root/usr/libexec/sinopia-confirm-boot"
install -D -m 644 "$here/../sonda/userdata-layout.sh" "$root/usr/libexec/sinopia-userdata-layout.sh"
install -D -m 755 "$here/tukit-root-fstab.sh" "$root$TUKIT_ROOT_FSTAB"
units=$root/usr/lib/systemd/system
install -D -m 644 "$here/sinopia-confirm-boot.service" "$units/sinopia-confirm-boot.service"
mkdir -p "$units/multi-user.target.wants"
ln -sf ../sinopia-confirm-boot.service "$units/multi-user.target.wants/sinopia-confirm-boot.service"

# The tablet sensor service owns the same D-Bus name as the stock service.
# Avoid unattended updates and cleanup while the probe's rollback is tried.
overrides=$root/etc/systemd/system
mkdir -p "$overrides"
for unit in iio-sensor-proxy.service transactional-update.timer transactional-update-cleanup.timer health-checker.service; do
    ln -sf /dev/null "$overrides/$unit"
done

# Do not let NetworkManager replace the rescue link configured by the probe.
install -d "$root/etc/NetworkManager/conf.d"
printf '[keyfile]\nunmanaged-devices=interface-name:%s\n' "$USB_INTERFACE" \
    > "$root/etc/NetworkManager/conf.d/90-sinopia-rescue.conf"
install -d "$root/usr/etc/transactional-update.conf.d" "$root/etc/tukit.conf.d"
printf 'REBOOT_METHOD=systemd\n' > "$root/usr/etc/transactional-update.conf.d/50-sinopia.conf"
cat > "$root/etc/tukit.conf.d/50-sinopia.conf" <<'CONF'
REBOOT_ALLOW_SOFT_REBOOT=false
REBOOT_ALLOW_KEXEC=false
CONF

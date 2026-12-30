#!/bin/sh
# Builds build/rootfs.tar.gz, the system the probe unpacks into memory:
# the official Alpine Linux mini root filesystem for aarch64 plus the
# packages of $PACKAGES, installed by Alpine's own apk (which checks their
# signatures) inside a rootless Podman container. Run it on a machine where
# Podman can execute aarch64 programs (qemu-user-static with binfmt_misc).
#
# SONDA_AUTHORIZED_KEYS names the file with the public keys that may log in
# as root over the USB network; without it nobody can.
set -eu
cd "$(dirname "$0")"
# shellcheck source=sonda/fetch.sh
. ./fetch.sh
# shellcheck source=sonda/common.sh
. ./common.sh

RELEASE_URL=https://dl-cdn.alpinelinux.org/alpine/v3.25/releases/aarch64
MINIROOTFS=alpine-minirootfs-3.25.1-aarch64.tar.gz
MINIROOTFS_SUM=ec3045bc27d4fdb0a6f4405f7f8a71058477832225c03f853f062e949d442964
PACKAGES="alpine-base busybox-extras dropbear iw wpa_supplicant libdrm-tests device-mapper evtest"
SYSTEM_NAME=s10fe
# shellcheck source=sonda/usb-network.sh
. ./usb-network.sh

mkdir -p build/packages
fetch "$RELEASE_URL/$MINIROOTFS" $MINIROOTFS_SUM "build/packages/$MINIROOTFS"

root=$PWD/build/rootfs
[ ! -e "$root" ] || podman unshare rm -rf "$root"
mkdir "$root"
podman unshare tar -xzf "build/packages/$MINIROOTFS" -C "$root"

podman run --rm --security-opt label=disable --rootfs "$root" /bin/sh -euc "
    apk add --no-cache $PACKAGES
    mkdir -p /etc/dropbear /root/.ssh
    chmod 700 /root/.ssh
    cat > /etc/udhcpd.conf <<END
interface $USB_INTERFACE
start $USB_PEER
end $USB_PEER
option subnet $USB_NETMASK
option lease 86400
END
    cat > /etc/sonda-usb <<END
USB_INTERFACE=$USB_INTERFACE
USB_ADDRESS=$USB_ADDRESS
USB_NETMASK=$USB_NETMASK
END
"
if [ -n "${SONDA_AUTHORIZED_KEYS:-}" ]; then
    podman unshare sh -c 'cat "$1" > "$2/root/.ssh/authorized_keys" && chmod 600 "$2/root/.ssh/authorized_keys"' \
        sh "$SONDA_AUTHORIZED_KEYS" "$root"
fi
# Podman puts its own files over these two while the container runs.
podman unshare sh -c ': > "$1/etc/resolv.conf"; echo "$2" > "$1/etc/hostname"' sh "$root" $SYSTEM_NAME

podman unshare tar -czf build/rootfs.tar.gz -C "$root" .
podman unshare rm -rf "$root"
ls -l build/rootfs.tar.gz

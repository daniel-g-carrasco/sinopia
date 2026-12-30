#!/bin/sh
# Prepares in build/ the programs of the probe ramdisk. Run rootfs.sh first
# or supply the rescue archive as build/rootfs.tar.gz.
# - reboot-to, compiled here with an AArch64 cross compiler (Fedora:
#   gcc-aarch64-linux-gnu); no C library is used;
# - the vendor modules with our fixes (display driver, video decoder,
#   Bluetooth), from the kernel work directory;
# - modetest (libdrm), dmsetup, iw and btrfs with the libraries they need, taken from
#   the Alpine Linux packages for aarch64. They are downloaded once into
#   build/packages and checked against the sums below. Alpine removes a
#   package file when it publishes a newer revision: update name and sum
#   together.
set -eu
cd "$(dirname "$0")"
# shellcheck source=sonda/fetch.sh
. ./fetch.sh
mkdir -p build/packages

# The vendor modules with our fixes (kernel/patch/), built by
# "kernel/modules.sh video" with those patches. In the ramdisk the display
# and the battery drivers take the place of the stock modules that the
# vendor_boot ramdisk puts in /lib/modules; the others belong to vendor_dlkm,
# where super.sh puts them over the stock ones (ramdisk.spec says which goes
# where).
# shellcheck source=kernel/env.sh
. ../kernel/env.sh
SOC=soc-series/s-android15/drivers
for module in $SOC/dpu/exynos-drm.ko $SOC/mfc/exynos_mfc.ko $SOC/misc/samsung/scsc_bt/scsc_bt.ko \
    device/mx/mx8855/drivers/battery/common/sec-battery.ko; do
    "$CLANG/bin/llvm-strip" --strip-debug -o "build/${module##*/}" "$WORK/out/video.exynos/$module"
done

if [ -n "${CC:-}" ] || command -v aarch64-linux-gnu-gcc >/dev/null; then
    set -- "${CC:-aarch64-linux-gnu-gcc}"
else
    set -- "$CLANG/bin/clang" --target=aarch64-linux-gnu "--ld-path=$CLANG/bin/ld.lld"
fi
"$@" -O2 -Wall -Wextra -static -nostdlib -ffreestanding \
    -fno-stack-protector -Wl,--build-id=none -o build/reboot-to reboot-to.c

ALPINE_URL=https://dl-cdn.alpinelinux.org/alpine/v3.25/main/aarch64

# take <package file> <sha256> <path inside the package> <name in build/>
take() {
    package=build/packages/$1
    fetch "$ALPINE_URL/$1" "$2" "$package"
    tar --warning=no-unknown-keyword -xzOf "$package" "$3" > "build/$4"
    [ -s "build/$4" ]
}

take musl-1.2.6-r7.apk 1940044c6e276d36caa76b930eed6b091509c0e016c8bad63ca7f39937bc25ec \
    lib/ld-musl-aarch64.so.1 ld-musl-aarch64.so.1
take libdrm-2.4.134-r0.apk 5cfa74d5b42d638af91242bb1197fcd0552aa8e82e386fe489456dae339cf24f \
    usr/lib/libdrm.so.2.134.0 libdrm.so.2
take libdrm-tests-2.4.134-r0.apk a9a5074a00ec677346eef559eab9d37725668c883cd21b6fe8d5f128fc7dd55a \
    usr/bin/modetest modetest
take device-mapper-libs-2.03.44-r1.apk f22ed416621e855832f6ed8e44459cc57913d624f36cef8f6e4cab688b20c580 \
    usr/lib/libdevmapper.so.1.02 libdevmapper.so.1.02
take device-mapper-2.03.44-r1.apk bbdbc1b7825b445ae43cddf91e97421225b270fe37f8c12f27ab3f92547c82aa \
    sbin/dmsetup dmsetup
LIBNL=libnl3-3.12.0-r0.apk
LIBNL_SUM=fc38892ec1ceaf4838e6a814f60a4ea217d5267e67a94fca0c6617f00b9d19ad
take $LIBNL $LIBNL_SUM usr/lib/libnl-3.so.200.26.0 libnl-3.so.200
take $LIBNL $LIBNL_SUM usr/lib/libnl-genl-3.so.200.26.0 libnl-genl-3.so.200
take iw-6.17-r0.apk 50d8455e83a2abe2f8fc993054717038180e214cf0ee9db0bd7cd9694df7404f \
    usr/sbin/iw iw
take btrfs-progs-7.3-r0.apk 65d37b35ad4d33902247838df47b7af11b066071ce7ab63aef65dd966f097b2d \
    sbin/btrfs btrfs
take libuuid-2.42.4-r3.apk 178ff521fb3bce904d3d4f3d6147dc5295379f9938fa82639c98a4605aa936dc \
    usr/lib/libuuid.so.1.3.0 libuuid.so.1
take libblkid-2.42.4-r3.apk 6533b671a5eaa5c2ff6403c3ebaf4ee58edfda3ac2dff2273aa201103b89be14 \
    usr/lib/libblkid.so.1.1.0 libblkid.so.1
take blkid-2.42.4-r3.apk 44ea5467d0153f32ce4dbf2ab39f14c1149a805302e15fd4dde195e0b6d9d9b4 \
    sbin/blkid blkid
take libeconf-0.8.8-r0.apk 9fc6f6a163a84104a09cea3bf2b482ccf011dd891ee181d5dba3d0288de50360 \
    usr/lib/libeconf.so.0.8.8 libeconf.so.0
take eudev-libs-3.2.15-r1.apk db268daadcd30475e68d51360d1a77be58148eecbcf40fd698cbc2eac385061c \
    usr/lib/libudev.so.1.6.4 libudev.so.1
take zlib-1.4-r0.apk dd5fd78f4a41e92bb11a06c8895dd1f751ed77b12b17a8e9df4a7920520f8bb0 \
    usr/lib/libz.so.1.4 libz.so.1
take lzo-2.10-r5.apk 2bf5cc478a4f60e191a071c15e67e46c7a814772ced21317e09b904ece3139a6 \
    usr/lib/liblzo2.so.2.0.0 liblzo2.so.2
take zstd-libs-1.6.0-r1.apk 550368c84713ae0b199e2acdeb2151310b97688f2c8cc89f71ffa8870dc03d30 \
    usr/lib/libzstd.so.1.6.0 libzstd.so.1
# Rescue keys must work before either Alpine system has been mounted.
tar -xzOf build/rootfs.tar.gz ./usr/bin/evtest > build/evtest
[ -s build/evtest ]

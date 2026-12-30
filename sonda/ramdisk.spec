# Contents of the probe ramdisk, in the syntax of the Linux kernel's
# usr/gen_init_cpio. The bootloader loads the stock vendor_boot ramdisks
# first, so /system/bin/sh and the other tools are already there: this
# ramdisk only adds the first program, a few device nodes, the tools for
# the screen and for Android's logical partitions, and the Alpine system
# that is unpacked into memory. Run build.sh and rootfs.sh first: they fill
# build/. The directory /lib already exists (the vendor_boot ramdisks put
# the kernel modules there, with the same mode); the dynamic loader of the
# Alpine programs looks for their libraries in it.

dir dev 0755 0 0
nod dev/null 0666 0 0 c 1 3
nod dev/zero 0666 0 0 c 1 5
nod dev/urandom 0666 0 0 c 1 9
nod dev/kmsg 0600 0 0 c 1 11
nod dev/console 0600 0 0 c 5 1
dir sonda 0755 0 0
file sonda/common.sh common.sh 0644 0 0
file sonda/main.sh main.sh 0755 0 0
file sonda/reboot-to build/reboot-to 0755 0 0
file sonda/screen.sh screen.sh 0755 0 0
file sonda/super.sh super.sh 0755 0 0
file sonda/alpine.sh alpine.sh 0755 0 0
file sonda/handover.sh handover.sh 0755 0 0
file sonda/full-modules.sh full-modules.sh 0755 0 0
file sonda/userdata.sh userdata.sh 0755 0 0
file sonda/userdata-layout.sh userdata-layout.sh 0644 0 0
file sonda/desktop.sh desktop.sh 0755 0 0
dir sonda/desktop 0755 0 0
file sonda/desktop/sway.conf desktop/sway.conf 0644 0 0
file sonda/desktop/waybar.json desktop/waybar.json 0644 0 0
file sonda/desktop/waybar.css desktop/waybar.css 0644 0 0
file sonda/desktop/power.json desktop/power.json 0644 0 0
file sonda/desktop/screen-off.svg desktop/screen-off.svg 0644 0 0
file sonda/desktop/restart.svg desktop/restart.svg 0644 0 0
file sonda/desktop/power-off.svg desktop/power-off.svg 0644 0 0
file sonda/desktop/download.svg desktop/download.svg 0644 0 0
file sonda/wifi.sh wifi.sh 0755 0 0
file sonda/rootfs.tar.gz build/rootfs.tar.gz 0644 0 0
dir sonda/bin 0755 0 0
file sonda/bin/modetest build/modetest 0755 0 0
file sonda/bin/dmsetup build/dmsetup 0755 0 0
file sonda/bin/iw build/iw 0755 0 0
file sonda/bin/btrfs build/btrfs 0755 0 0
file sonda/bin/blkid build/blkid 0755 0 0
file sonda/bin/evtest build/evtest 0755 0 0
dir lib 0755 0 0
file lib/ld-musl-aarch64.so.1 build/ld-musl-aarch64.so.1 0755 0 0
file lib/libdrm.so.2 build/libdrm.so.2 0755 0 0
file lib/libdevmapper.so.1.02 build/libdevmapper.so.1.02 0755 0 0
file lib/libnl-3.so.200 build/libnl-3.so.200 0755 0 0
file lib/libnl-genl-3.so.200 build/libnl-genl-3.so.200 0755 0 0
file lib/libuuid.so.1 build/libuuid.so.1 0644 0 0
file lib/libblkid.so.1 build/libblkid.so.1 0644 0 0
file lib/libeconf.so.0 build/libeconf.so.0 0644 0 0
file lib/libudev.so.1 build/libudev.so.1 0644 0 0
file lib/libz.so.1 build/libz.so.1 0644 0 0
file lib/liblzo2.so.2 build/liblzo2.so.2 0644 0 0
file lib/libzstd.so.1 build/libzstd.so.1 0644 0 0
# Replace the stock display and battery drivers: see build.sh.
dir lib/modules 0755 0 0
file lib/modules/exynos-drm.ko build/exynos-drm.ko 0644 0 0
file lib/modules/sec-battery.ko build/sec-battery.ko 0644 0 0
# Replace the stock modules of the same name in vendor_dlkm: see super.sh.
dir sonda/modules 0755 0 0
file sonda/modules/exynos_mfc.ko build/exynos_mfc.ko 0644 0 0
file sonda/modules/scsc_bt.ko build/scsc_bt.ko 0644 0 0
file init init 0755 0 0

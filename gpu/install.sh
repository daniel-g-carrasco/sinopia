#!/bin/sh
# Puts into a Linux system what it needs to use the tablet's GPU: the Vulkan driver
# built by radv.sh, the configuration that sends OpenGL through Zink, and the rule that tells
# GNOME which of the two graphics cards draws.
# The system must have glibc 2.38 or newer and a Mesa with Zink.
# With a directory "symbols" beside the driver's files (radv.sh makes one), the names of the
# driver's functions go to /usr/lib/debug, where gdb finds them when it reads a core.
# Usage: gpu/install.sh <directory of the unpacked driver> [root of the system, if not /]
set -eu

here=$(dirname "$0")
driver=$1
root=${2:-}

mkdir -p "$root/usr/lib/xclipse" "$root/etc/vulkan/icd.d" "$root/usr/share/drirc.d"
# Copy, then swap: rewriting in place a library that a graphical session is using
# brings the session down (seen on 2026-12-28 with gnome-shell).
cp "$driver/libvulkan_radeon.so" "$root/usr/lib/xclipse/libvulkan_radeon.so.new"
mv "$root/usr/lib/xclipse/libvulkan_radeon.so.new" "$root/usr/lib/xclipse/libvulkan_radeon.so"
cp "$driver/radeon_xclipse_icd.aarch64.json" "$root/etc/vulkan/icd.d/"
cp "$here/10-xclipse.conf" "$root/usr/share/drirc.d/"
mkdir -p "$root/usr/lib/udev/rules.d"
cp "$here/61-sinopia-gpu.rules" "$root/usr/lib/udev/rules.d/"
if [ -d "$driver/symbols" ]; then
    mkdir -p "$root/usr/lib/debug"
    cp -R "$driver/symbols/." "$root/usr/lib/debug/"
fi

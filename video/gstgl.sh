#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Rebuilds for arm64 the distribution's gstreamer-plugins-base package with our patch to its OpenGL
# library (patch/gstgl-yuv-dmabuf-external-only.patch), the way the distribution builds it: same
# source package, same recipe, inside openSUSE Leap 16.1 for arm64 in a Podman container (through
# qemu-user on an amd64 laptop: slow, about half an hour). Only the package of the library is kept:
# $WORK/out/libgstgl-1_0-0-<version>-<release>.sinopia1.aarch64.rpm, for gstgl-install.sh.
# Usage: video/gstgl.sh
set -eu

HERE=$(cd "$(dirname "$0")" && pwd)
WORK=${S10FE_GPU_WORK:-$HOME/scratch/work/s10fe-gpu}/gstgl-build
IMAGE=localhost/s10fe-leap-gst-build
# rpmbuild on its own compiles with -O2 -g: the rest is what the distribution's build service adds,
# as its own build of the library tells in its debug information (DW_AT_producer).
OPTFLAGS='-O2 -g -mbranch-protection=standard -fstack-protector-strong -funwind-tables -fasynchronous-unwind-tables -fstack-clash-protection -flto=auto'

podman image exists $IMAGE || podman build --arch arm64 -t $IMAGE -f "$HERE/gstgl.Containerfile" "$HERE"
mkdir -p "$WORK/out"
podman run --rm --arch arm64 --security-opt label=disable -v "$HERE/patch:/patch:ro" -v "$WORK/out:/out" \
    -e OPTFLAGS="$OPTFLAGS" $IMAGE sh -euc '
        cd /usr/src/packages
        cp /patch/gstgl-yuv-dmabuf-external-only.patch SOURCES/
        sed -i -e "s/^Release:.*/&.sinopia1/" \
            -e "/^Patch2:/a Patch3:         gstgl-yuv-dmabuf-external-only.patch" SPECS/gstreamer-plugins-base.spec
        grep -q "^Patch3:" SPECS/gstreamer-plugins-base.spec
        rpmbuild -bb --nocheck --define "optflags $OPTFLAGS" SPECS/gstreamer-plugins-base.spec
        cp RPMS/aarch64/libgstgl-1_0-0-[0-9]*.rpm /out/'
ls -l "$WORK/out"

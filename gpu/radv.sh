#!/bin/sh
# Builds for arm64 the RADV Vulkan driver adapted to the Xclipse GPUs (JimVulkan/radv-xclipse), from
# the sources at a pinned commit, inside a Podman container. The result is in $WORK/radv-xclipse/dist:
# the package with the stripped driver and, in symbols/, the names of its functions as a separate
# file that gdb finds by build id once it is in /usr/lib/debug (gpu/install.sh puts it there).
# Usage: gpu/radv.sh
set -eu

HERE=$(cd "$(dirname "$0")" && pwd)
WORK=${S10FE_GPU_WORK:-$HOME/scratch/work/s10fe-gpu}
IMAGE=localhost/s10fe-gpu-build
REPO=https://github.com/JimVulkan/radv-xclipse.git
COMMIT=1fb017b                  # version v1.9.5, Mesa 27.0.0-devel
SRC=$WORK/radv-xclipse

podman image exists $IMAGE || podman build -t $IMAGE -f "$HERE/Containerfile" "$HERE"
mkdir -p "$WORK"
[ -d "$SRC/.git" ] || git clone "$REPO" "$SRC"
git -C "$SRC" checkout --quiet --detach $COMMIT
podman run --rm --security-opt label=disable -v "$SRC:/work" -v "$HERE/aarch64-debian.ini:/cross.ini:ro" \
    -w /work "$IMAGE" sh -euc '
        ./build-glibc.sh /cross.ini
        lib=build-glibc/src/amd/vulkan/libvulkan_radeon.so
        id=$(aarch64-linux-gnu-readelf -n $lib | sed -n "s/.*Build ID: //p")
        dir=dist/symbols/.build-id/$(echo "$id" | cut -c1-2)
        rm -rf dist/symbols && mkdir -p "$dir"
        aarch64-linux-gnu-objcopy --only-keep-debug $lib "$dir/$(echo "$id" | cut -c3-).debug"'
ls -lR "$SRC/dist"

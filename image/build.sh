#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Assemble a new MicroOS arm64 root in Podman and write its archive and manifests.
# Usage: image/build.sh [directory of the unpacked GPU driver, as gpu/install.sh takes it]
# S10FE_IMAGE_WORK selects the output directory. Podman needs arm64 binfmt on amd64.
set -eu

here=$(CDPATH='' cd "$(dirname "$0")" && pwd)
repo=$(dirname "$here")
work=${S10FE_IMAGE_WORK:-$HOME/scratch/work/s10fe-image}
recipe=$(sha256sum "$here/Containerfile")
image=localhost/s10fe-image-builder:${recipe%% *}
if [ "$#" -gt 1 ]; then
    echo "Usage: $0 [directory of the unpacked GPU driver]" >&2
    exit 2
fi
if [ "$#" -eq 1 ]; then
    gpu=$(realpath "$1")
    [ -f "$gpu/libvulkan_radeon.so" ] || exit 2
    set -- -v "$gpu:/gpu-driver:ro"
fi

mkdir -p "$work"
work=$(CDPATH='' cd "$work" && pwd)
output=$(mktemp -d "$work/build.XXXXXXXX")
printf 'Build output: %s\n' "$output"

if ! podman image exists "$image"; then
    nice -n 19 ionice -c3 podman build --jobs 1 --arch arm64 -t "$image" \
        -f "$here/Containerfile" "$here"
fi
nice -n 19 ionice -c3 podman run --rm --arch arm64 --cap-add SYS_ADMIN --security-opt label=disable \
    -v "$repo:/src:ro" -v "$output:/out" "$@" "$image" sh /src/image/assemble.sh
(
    cd "$output"
    sha256sum rootfs.tar.zst packages.tsv sizes.txt > SHA256SUMS
)
printf 'Output: %s\n' "$output"

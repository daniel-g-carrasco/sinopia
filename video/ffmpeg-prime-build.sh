#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Build the Firefox libraries for aarch64. Run from an amd64 host with Podman.
set -eu

if [ "$#" != 2 ]; then
    echo "Usage: $0 61|63 absolute-work-directory" >&2
    exit 2
fi

abi=$1
case "$abi" in
    61)
        commit=26846f882a4996031a03f66b275d1d19b61c3b84
        sha=646c6449fbc43768d8f669682cab0cb43938d5ad11949b1f0077039fcf28e052 ;;
    63)
        commit=3d2e4f437aa9b4895de92d1175e3bd2a525d1df1
        sha=2da6c368207f6c22ebe3c73bc352089ca6811d7d2eb43d04dd286fa69a168e62 ;;
    *) exit 2 ;;
esac
case "$2" in
    /*) work=$2 ;;
    *) echo "Use an absolute work directory" >&2; exit 2 ;;
esac

here=$(cd -- "$(dirname -- "$0")" && pwd)
image=localhost/s10fe-ffmpeg-prime-r02
archive=rpi-ffmpeg-$abi.tar.gz
mkdir -p "$work"
cd "$work"
if [ ! -f "$archive" ]; then
    curl --fail --location --output "$archive" \
        "https://codeload.github.com/jc-kynesim/rpi-ffmpeg/tar.gz/$commit"
fi
printf '%s  %s\n' "$sha" "$archive" | sha256sum -c
run=$(mktemp -d "$work/abi-$abi.XXXXXXXX")
mkdir "$run/src" "$run/build"
tar -xf "$archive" -C "$run/src" --strip-components=1
patch --directory="$run/src" -p1 --fuzz=0 < "$here/patch/ffmpeg-rpi-mfc-prime.patch"

podman image exists "$image" ||
    nice -n 19 ionice -c3 podman build -t "$image" -f "$here/ffmpeg-prime.Containerfile" "$here"
nice -n 19 ionice -c3 podman run --rm --network=none --security-opt label=disable \
    -v "$run:/work" "$image" sh -euc '
    cd /work/build
    /work/src/configure --arch=aarch64 --target-os=linux --enable-cross-compile \
        --pkg-config=pkg-config --cross-prefix=aarch64-linux-gnu- --prefix=/work/install \
        --disable-autodetect --disable-doc --disable-debug --disable-stripping \
        --disable-programs --disable-avformat --disable-avdevice --disable-avfilter \
        --disable-swscale --disable-everything \
        --enable-shared --disable-static --enable-libdrm --enable-v4l2-m2m \
        --enable-decoder=aac,aac_latm,ac3,eac3,alac,flac,mp3,opus,vorbis,h264,hevc,vp8,vp9,av1,h264_v4l2m2m,hevc_v4l2m2m,vp8_v4l2m2m,vp9_v4l2m2m \
        --enable-parser=aac,aac_latm,ac3,flac,mpegaudio,opus,vorbis,h264,hevc,vp8,vp9,av1
    make -j4
    make -j4 install-libs
'
printf '%s\n' "$run/install/lib"

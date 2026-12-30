#!/bin/sh
# Build inside the kernel container. Use build.sh from the host.
set -eu
cd /work/src
export ARCH=arm64 LLVM=1 KBUILD_BUILD_USER=sinopia KBUILD_BUILD_HOST=build-host
export KBUILD_BUILD_VERSION=1 KBUILD_BUILD_TIMESTAMP='2026-12-30 00:00:00 UTC'
build() {
    make -s -j4 O=/work/out "$@"
}

git apply /project/board.patch
cp /project/gts10fe.dts /project/board.h /work/trial.h arch/arm64/boot/dts/exynos/
build KCONFIG_ALLCONFIG=/project/probe.config allnoconfig
while read -r setting; do
    grep -Fxq "$setting" /work/out/.config || {
        echo "Missing kernel setting: $setting" >&2
        exit 1
    }
done < /project/probe.config

build headers_install INSTALL_HDR_PATH=/work/headers
clang --target=aarch64-linux-gnu -fuse-ld=lld -Os -static -ffreestanding -nostdlib -nostdinc \
    -isystem tools/include/nolibc -isystem /work/headers/include -fno-stack-protector \
    -I /work -I /tools -o /work/init /project/init.c
python3 -I /tools/s10fe_img.py ramdisk --compress none --spec /project/init.spec -o /work/init.cpio
build exynos/gts10fe.dtb
cp /work/out/arch/arm64/boot/dts/exynos/gts10fe.dtb /work/
build Image
cp /work/out/arch/arm64/boot/Image /work/
cd /work
python3 -I /project/check.py

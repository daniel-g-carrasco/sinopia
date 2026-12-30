#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# Build and package the full AYH3 kernel and the probe's matching module archive.
# Usage: full.sh build | package <probe init_boot.img> <rollback kernel.release> <new directory>
#        full.sh reprobe <full delivery with bootstrap> <probe init_boot.img> <new directory>
set -eu

here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
S10FE_KERNEL_WORK=${S10FE_KERNEL_WORK:-$HOME/scratch/work/s10fe-kernel-full}
S10FE_KERNEL_JOBS=${S10FE_KERNEL_JOBS:-4}
export S10FE_KERNEL_WORK S10FE_KERNEL_JOBS
# shellcheck source=kernel/env.sh
. "$here/env.sh"

case $(kernel_jobs) in
    1 | 2 | 3 | 4) ;;
    *) echo 'The full build uses one to four jobs.' >&2; exit 2 ;;
esac

variant=full
out=$WORK/out/$variant
firmware=${S10FE_KERNEL_FIRMWARE:-$HOME/scratch/work/s10fe-firmware-AYH3}
# shellcheck source=sonda/common.sh
. "$here/../sonda/common.sh"
imgs=$here/../tools/s10fe_img.py
kmi=$here/kmi.py
module_tree=$here/module-tree.py

new_delivery() {
    mkdir "$1" && (CDPATH='' cd -- "$1" && pwd)
}

pack_probe() {
    path=${FULL_MODULES_BOOT#/}
    python3 -I "$module_tree" boot-plan --bootstrap "$bootstrap" --module-path "${KERNEL_MODULES_DIR#/}" \
        --archive "$dest/$FULL_MODULES_ARCHIVE" --ramdisk-path "$path" \
        --protected "$here/protected.modules" --watchdog "$here/watchdog.modules"
    python3 -I "$kmi" order "$dest/exports.tsv" \
        --phase pkvm "$bootstrap/modules.pkvm" "$bootstrap" \
        --phase watchdog "$bootstrap/modules.watchdog" "$bootstrap" \
        --phase early "$bootstrap/modules.early" "$bootstrap" > "$dest/early-load.log"
    {
        printf 'dir %s 0755 0 0\n' "$path"
        for file in "$bootstrap"/*; do
            [ "${file##*/}" != modules.load ] || continue
            printf 'file %s/%s %s 0644 0 0\n' "$path" "${file##*/}" "$file"
        done
        # Match the directory modes and owners in the AYH3 vendor ramdisk.
        printf 'dir system 0755 0 0\ndir system/bin 0751 0 0\n'
        printf 'file system/bin/modprobe %s 0755 0 0\n' "$here/../sonda/modprobe.sh"
    } > "$dest/bootstrap.spec"
    python3 -I "$imgs" ramdisk --spec "$here/../sonda/ramdisk.spec" --extra-spec "$dest/bootstrap.spec" \
        --reuse-build-from "$donor" -o "$dest/ramdisk.lz4"
    python3 -I "$imgs" init-boot --template "$firmware/ap/init_boot.img" --ramdisk "$dest/ramdisk.lz4" \
        -o "$dest/init_boot.img"
    (cd "$dest" && sha256sum boot.img "$FULL_MODULES_ARCHIVE" ramdisk.lz4 init_boot.img > SHA256SUMS)
}

package() {
    release=$(cat "$out/include/config/kernel.release")
    payload=$out/arch/arm64/boot/Image
    vermagic=$(strings "$out/kernel/module/main.o" | awk -v release="$release" '$1 == release && !seen++')
    test -n "$vermagic"
    grep -qx 'CONFIG_MODPROBE_PATH="/system/bin/modprobe"' "$out/.config"
    grep -qx 'CONFIG_PKVM_MODULE_PATH=""' "$out/.config"
    donor=$1
    previous=$2
    dest=$(new_delivery "$3")
    bootstrap=$dest/bootstrap
    "$SOURCE/$KERNEL/scripts/extract-ikconfig" "$payload" | cmp "$out/.config" -

    # Check the modules against the exports in the image itself. The build's
    # symvers tables identify the remaining providers in the matching tree.
    python3 -I "$kmi" image "$payload" > "$dest/exports.tsv"
    python3 -I "$kmi" modules --verify-vermagic "$vermagic" "$out" "$out.exynos" > "$dest/rebuilt.tsv"
    python3 -I "$kmi" providers "$dest/rebuilt.tsv" "$out/Module.symvers" "$out.exynos" > "$dest/providers.tsv"
    python3 -I "$kmi" compare "$dest/exports.tsv" "$dest/rebuilt.tsv" --require-all \
        --providers "$dest/providers.tsv" --details "$dest/kmi.tsv" > "$dest/kmi.log"
    cat "$dest/kmi.log"

    python3 -I "$module_tree" stage --output "$dest" --kernel "$out" --external "$out.exynos" \
        --module-path "${KERNEL_MODULES_DIR#/}" \
        --strip "$CLANG/bin/llvm-strip" --bootstrap "$here/bootstrap.modules" --other-release scsc_bt_16k.ko \
        --protected "$here/protected.modules" --watchdog "$here/watchdog.modules" \
        --loaded "$STOCK_WORK/tablet/proc-modules.txt" \
        "$firmware/unpack/vendor_boot_vendor_ramdisk01.d/lib/modules" \
        "$STOCK_WORK/tablet/system_dlkm/lib/modules" "$firmware/super/vendor_dlkm/lib/modules"

    # Stripping must have kept each module's imports and their versions.
    python3 -I "$kmi" modules --verify-vermagic "$vermagic" "$dest/tree" > "$dest/packed.tsv"
    sort "$dest/rebuilt.tsv" > "$dest/rebuilt-sorted.tsv"
    sort "$dest/packed.tsv" > "$dest/packed-sorted.tsv"
    cmp "$dest/rebuilt-sorted.tsv" "$dest/packed-sorted.tsv"

    tar -C "$dest/tree" --sort=name --owner=0 --group=0 --mtime=@0 -czf "$dest/$FULL_MODULES_ARCHIVE" \
        "${KERNEL_MODULES_DIR#/}"
    printf '%s\n' "$release" > "$bootstrap/release"
    cp "$previous" "$bootstrap/stock-release"
    sha256sum "$dest/$FULL_MODULES_ARCHIVE" | cut -d ' ' -f 1 > "$bootstrap/bundle.sha256"
    "$CLANG/bin/llvm-objcopy" -O binary --only-section=.notes "$out/vmlinux" "$dest/kernel.notes"
    test -s "$dest/kernel.notes"
    sha256sum "$dest/kernel.notes" | cut -d ' ' -f 1 > "$bootstrap/$FULL_NOTES_HASH"
    python3 -I "$imgs" boot --template "$firmware/ap/boot.img" --kernel "$payload" -o "$dest/boot.img"
    pack_probe
}

reprobe() {
    baseline=$1
    donor=$2
    (cd "$baseline" && sha256sum -c SHA256SUMS)
    matches_sha256 "$baseline/$FULL_MODULES_ARCHIVE" "$baseline/bootstrap/bundle.sha256"
    matches_sha256 "$baseline/kernel.notes" "$baseline/bootstrap/$FULL_NOTES_HASH"
    dest=$(new_delivery "$3")
    bootstrap=$dest/bootstrap
    mkdir "$bootstrap"
    cp "$baseline/boot.img" "$baseline/$FULL_MODULES_ARCHIVE" "$baseline/kernel.notes" "$dest/"
    cp "$baseline/bootstrap/"*.ko "$baseline/bootstrap/modules.load" "$baseline/bootstrap/release" \
        "$baseline/bootstrap/stock-release" "$baseline/bootstrap/bundle.sha256" \
        "$baseline/bootstrap/$FULL_NOTES_HASH" "$bootstrap/"
    python3 -I "$imgs" kernel "$dest/boot.img" | python3 -I "$kmi" image - > "$dest/exports.tsv"
    pack_probe
}

case ${1:-} in
    build)
        S10FE_KERNEL_CONFIG=${S10FE_KERNEL_CONFIG:-$STOCK_WORK/out/video/.config}
        export S10FE_KERNEL_CONFIG
        exec "$here/modules.sh" --full "$variant"
        ;;
    package) [ "$#" -eq 4 ] && package "$2" "$3" "$4" ;;
    reprobe) [ "$#" -eq 4 ] && reprobe "$2" "$3" "$4" ;;
    *)
        echo "usage: $0 build | package <probe init_boot.img> <rollback kernel.release> <new directory>" >&2
        echo "       $0 reprobe <full delivery with bootstrap> <probe init_boot.img> <new directory>" >&2
        exit 2 ;;
esac

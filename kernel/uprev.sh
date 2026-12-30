#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# Port the AYH3 sources to Android's 6.6 branch, build, and check the boot candidate offline.
# Usage: nice -n 19 ionice -c3 kernel/uprev.sh [all | prepare | build | check]
# S10FE_KERNEL_WORK selects a fresh work directory for each candidate.
# S10FE_KERNEL_STOCK_WORK supplies the Samsung sources, btrfs and video builds, and GKI modules.
# S10FE_KERNEL_FIRMWARE supplies the unpacked AYH3 vendor modules.
set -eu

here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
S10FE_KERNEL_WORK=${S10FE_KERNEL_WORK:-$HOME/scratch/work/s10fe-kernel-uprev-r01}
S10FE_KERNEL_JOBS=4
export S10FE_KERNEL_WORK S10FE_KERNEL_JOBS
. "$here/env.sh"

stock=${S10FE_KERNEL_STOCK_WORK:-$STOCK_WORK}
firmware=${S10FE_KERNEL_FIRMWARE:-$HOME/scratch/work/s10fe-firmware-AYH3}
origin=https://android.googlesource.com/kernel/common
branch=android15-6.6
base=f4053f5bc534b4ff693d46dfd40fe67ad8548a1d
target=1092b628660d0cd8e07be46d474e6a9e0fd7bc16
resolution=$here/uprev/6.6.165
boot_variant=uprev-btrfs
device_variant=uprev-video
out=$WORK/out/$boot_variant
device_out=$WORK/out/$device_variant

prepare() {
    test -d "$stock/src/$KERNEL"
    if [ -e "$WORK/src" ] || [ -e "$WORK/merge" ] || [ -e "$WORK/upstream" ]; then
        printf 'Use a fresh work directory: %s\n' "$WORK" >&2
        return 1
    fi
    mkdir -p "$WORK"
    repository=$WORK/google.git
    if [ ! -d "$repository" ]; then
        GIT_TERMINAL_PROMPT=0 git -c pack.threads=2 clone --bare --single-branch --no-tags \
            --filter=blob:none --shallow-since=2024-08-01 --branch "$branch" "$origin" "$repository"
    fi
    git --git-dir="$repository" merge-base --is-ancestor "$base" "$target"
    git --git-dir="$repository" merge-base --is-ancestor "$target" "refs/heads/$branch"
    # Populate the blobs in two batches before the merge invokes rename detection.
    GIT_TERMINAL_PROMPT=0 git --git-dir="$repository" -c pack.threads=2 worktree add --detach "$WORK/upstream" "$target"
    GIT_TERMINAL_PROMPT=0 git --git-dir="$repository" -c pack.threads=2 worktree add --detach "$WORK/merge" "$base"
    merge=$WORK/merge
    # Samsung's archive omits Git metadata, and its executable flags do not distinguish scripts from data.
    rsync -rcl --delete --exclude='.git*' "$stock/src/$KERNEL/" "$merge/"
    git -C "$merge" -c core.fileMode=false add -f -A
    git -C "$merge" -c user.name='Local kernel build' -c user.email='kernel-build@localhost' \
        -c commit.gpgsign=false -c core.hooksPath=/dev/null commit -qm 'Import the Samsung kernel source snapshot'
    if GIT_NO_LAZY_FETCH=1 git -C "$merge" -c merge.conflictStyle=merge merge --no-commit --no-ff "$target"; then
        printf '%s\n' 'The recorded merge conflicts did not occur.' >&2
        return 1
    fi
    test "$(git -C "$merge" rev-parse --verify MERGE_HEAD)" = "$target"
    python3 -I "$here/uprev-resolve.py" "$merge" "$resolution.conflicts"
    git -C "$merge" apply "$resolution.patch"
    git -C "$merge" -c core.fileMode=false add -u
    mkdir -p "$WORK/src/$KERNEL"
    rsync -rl --exclude="/$KERNEL" "$stock/src/" "$WORK/src/"
    rsync -rlp --exclude='/.git' "$merge/" "$WORK/src/$KERNEL/"
}

build() {
    S10FE_KERNEL_EXT=0 S10FE_KERNEL_MODULE='' S10FE_KERNEL_CONFIG=$here/config-AYH3 \
        "$here/variant.sh" --btrfs "$boot_variant" "$here/uprev/sysvipc-kabi-6.6.165.patch"
    python3 -I "$WORK/src/$KERNEL/scripts/diffconfig" "$stock/out/btrfs/.config" "$out/.config" > "$out/config.diff"
    S10FE_KERNEL_EXT=1 S10FE_KERNEL_MODULE='' S10FE_KERNEL_CONFIG=$stock/out/video/.config \
        "$here/variant.sh" --patched-drivers "$device_variant"
    python3 -I "$WORK/src/$KERNEL/scripts/diffconfig" "$stock/out/video/.config" "$device_out/.config" > "$device_out/config.diff"
    "$here/modules.sh" --patched "$device_variant" "$stock/out/video.exynos"
}

check() {
    image=$out/arch/arm64/boot/Image
    boot=$WORK/boot-uprev_R02.img
    kmi=$here/kmi.py
    "$WORK/src/$KERNEL/scripts/extract-ikconfig" "$image" | cmp "$out/.config" -
    python3 -I "$kmi" image "$stock/out/btrfs/arch/arm64/boot/Image" > "$out/reference-exports.tsv"
    python3 -I "$kmi" image "$image" > "$out/exports.tsv"
    python3 -I "$kmi" modules --release-suffix=-4k \
        "$firmware/unpack/vendor_boot_vendor_ramdisk01.d/lib/modules" "$firmware/super/vendor_dlkm/lib/modules" \
        "$stock/tablet/system_dlkm/lib/modules" > "$out/stock-modules.tsv"
    if [ "$(awk -F '\t' '$1 == "M" { n++ } END { print n+0 }' "$out/stock-modules.tsv")" != 376 ]; then
        printf '%s\n' 'Expected 376 stock modules with the 4 KiB kernel release.' >&2
        return 1
    fi
    rc=0
    python3 -I "$kmi" compare "$out/exports.tsv" "$out/stock-modules.tsv" \
        --reference "$out/reference-exports.tsv" --details "$out/kmi.tsv" --list "$out/rejected.txt" > "$out/kmi.log" || rc=$?
    cat "$out/kmi.log"
    if [ "$rc" -gt 1 ]; then
        return "$rc"
    fi
    test -f "$out/kmi.tsv" || return 1
    python3 -I "$kmi" modules "$device_out.exynos" > "$out/patched-modules.tsv"
    if [ "$(awk -F '\t' '$1 == "M" { n++ } END { print n+0 }' "$out/patched-modules.tsv")" != 4 ]; then
        printf '%s\n' 'Expected the four rebuilt Exynos driver modules.' >&2
        return 1
    fi
    python3 -I "$kmi" providers "$out/stock-modules.tsv" "$stock/out/video/Module.symvers" \
        "$stock/out/video.exynos" --exclude "$out/patched-modules.tsv" > "$out/stock-providers.tsv"
    python3 -I "$kmi" providers "$out/patched-modules.tsv" "$device_out.exynos" > "$out/patched-providers.tsv"
    patched_rc=0
    python3 -I "$kmi" compare "$out/exports.tsv" "$out/patched-modules.tsv" --require-all \
        --providers "$out/stock-providers.tsv" --providers "$out/patched-providers.tsv" \
        --details "$out/patched-kmi.tsv" > "$out/patched-kmi.log" || patched_rc=$?
    cat "$out/patched-kmi.log"
    if [ "$patched_rc" -gt 1 ]; then
        return "$patched_rc"
    fi
    test -f "$out/patched-kmi.tsv" || return 1
    python3 -I "$here/../tools/s10fe_img.py" boot --template "$stock/boot/2026-12-28-btrfs/boot.img" \
        --kernel "$image" -o "$boot"
    sha256sum "$boot" "$image" "$out/kmi.tsv" "$out/patched-kmi.tsv" > "$WORK/SHA256SUMS"
    find "$device_out.exynos" -type f -name '*.ko' -exec sha256sum '{}' + >> "$WORK/SHA256SUMS"
    test "$rc" -eq 0 && test "$patched_rc" -eq 0
}

case ${1:-all} in
    all) prepare; build; check ;;
    prepare) prepare ;;
    build) build ;;
    check) check ;;
    *) printf '%s\n' 'usage: kernel/uprev.sh [all | prepare | build | check]' >&2; exit 2 ;;
esac

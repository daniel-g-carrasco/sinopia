#!/bin/sh
# Builds a variant of the kernel: the stock configuration plus fragments and patches.
# Usage: kernel/variant.sh <name> [file.fragment | file.patch]...
#        kernel/variant.sh --btrfs <name> [sysvipc patch]
#        kernel/variant.sh --full <name>
#        kernel/variant.sh --patched-drivers <name>
# S10FE_KERNEL_CONFIG can supply a previously prepared configuration.
# S10FE_KERNEL_JOBS bounds the number of make jobs.
# Fails if an option that was asked for is not in the final configuration.
set -eu

here=$(dirname "$0")
. "$here/env.sh"

full=no
drivers=no
case $1 in
    --btrfs | --full)
        preset=$1
        sysvipc_patch=${3:-$here/patch/sysvipc-kabi.patch}
        set -- "$2" "$here/fragments/safe.fragment" "$here/fragments/sysvipc.fragment" \
            "$here/fragments/android.fragment" "$here/fragments/btrfs.fragment"
        if [ "$preset" = --full ]; then
            full=yes
            drivers=yes
            set -- "$@" "$here/fragments/device.fragment" "$here/fragments/cgroup.fragment" \
                "$here/fragments/cfs.fragment" "$here/fragments/nft.fragment" "$here/fragments/vt.fragment" \
                "$here/fragments/full.fragment" "$here/uprev/exynos-6.6.165.patch" "$here/uprev/sgpu-6.6.165.patch" \
                "$here/uprev/camera-6.6.165.patch" "$here/uprev/device-6.6.165.patch"
        else
            set -- "$@" "$sysvipc_patch" "$here/patch/btrfs-without-punt-bio.patch"
        fi
        ;;
    --patched-drivers) drivers=yes; shift ;;
esac
if [ "$drivers" = yes ]; then
    set -- "$@" "$here"/patch/video-*.patch "$here"/patch/mfc-*.patch \
        "$here/patch/battery-charge-control-end-threshold.patch" "$here/patch/bluetooth-public-address.patch"
fi

name=$1
shift
out=$WORK/out/$name
mkdir -p "$out"
cp "${S10FE_KERNEL_CONFIG:-$here/config-AYH3}" "$out/.config"
for file in "$@"; do
    case $file in
    *.fragment | *_defconfig) cat "$file" >> "$out/.config" ;;
    *.patch)
        # once only: the variant's layer over the sources stays from one run to the next
        stamp=$out.src/$(basename "$file").applied
        if [ ! -e "$stamp" ]; then
            in_container "$name" patch -d /work/src -p1 < "$file"
            touch "$stamp"
        fi
        ;;
    *) echo "neither a fragment nor a patch: $file" >&2; exit 2 ;;
    esac
done
"$here/make.sh" "$name" olddefconfig > "$out.config.log" 2>&1

for file in "$@"; do
    case $file in
        *.fragment | *_defconfig)
            while IFS= read -r line || [ -n "$line" ]; do
                case $line in
                    CONFIG_*=*) ;;
                    '# CONFIG_'*' is not set') [ "$full" = yes ] || continue ;;
                    *) continue ;;
                esac
                grep -qFx "$line" "$out/.config" || echo "not applied: $line"
            done < "$file"
            ;;
    esac
done > "$out.missing"

[ "$full" = no ] || [ ! -s "$out.missing" ] || { cat "$out.missing" >&2; exit 1; }
"$here/make.sh" "$name" "-j$(kernel_jobs)" Image modules > "$out.build.log" 2>&1
if [ -s "$out.missing" ]; then
    cat "$out.missing" >&2
    exit 1
fi

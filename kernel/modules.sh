#!/bin/sh
# Builds the kernel with the device configuration and then the external Exynos modules,
# in the order in which they depend on one another.
# Usage: kernel/modules.sh <name> [file.fragment | file.patch]...
#        kernel/modules.sh --full <name>
#        kernel/modules.sh --patched <name> <stock device build's external output>
# The latter builds just the four driver modules we patch, after the kernel build.
set -u

here=$(dirname "$0")
. "$here/env.sh"
TREES="$SOC_DIR $MODULES_DIR/sgpu $MODULES_DIR/camera $DEVICE_DIR"

if [ "$1" = --patched ]; then
    set -e
    name=$2
    reference=$3
    out=$WORK/out/$name
    # Modpost needs the exports of the other vendor modules, which stay on the tablet.
    # Keep the new kernel as the provider for symbols moved into the kernel itself.
    awk -F '\t' 'NR == FNR { kernel[$2]; next }
        !($2 in kernel) && $3 !~ /\/(exynos-drm|scsc_bt|exynos_mfc|sec-battery)$/ && !seen[$2]++' \
        "$out/Module.symvers" \
        "$reference/${SOC_DIR#exynos/}/Module.symvers" \
        "$reference/${MODULES_DIR#exynos/}/sgpu/Module.symvers" \
        "$reference/${MODULES_DIR#exynos/}/camera/Module.symvers" \
        "$reference/${DEVICE_DIR#exynos/}/Module.symvers" > "$out/vendor.symvers"
    vendor_exports=/work/out/$name/vendor.symvers
    S10FE_KERNEL_DIRECT=1 S10FE_KERNEL_MODULE=$SOC_DIR "$here/make.sh" "$name" "-j$(kernel_jobs)" \
        "KBUILD_EXTRA_SYMBOLS=$vendor_exports" drivers/dpu/exynos-drm.ko \
        drivers/mfc/exynos_mfc.ko drivers/misc/samsung/scsc_bt/scsc_bt.ko > "$out.patched-soc.log" 2>&1
    S10FE_KERNEL_DIRECT=1 S10FE_KERNEL_MODULE=$DEVICE_DIR "$here/make.sh" "$name" "-j$(kernel_jobs)" \
        "KBUILD_EXTRA_SYMBOLS=$vendor_exports /work/out/$name/../$SOC_DIR/Module.symvers" \
        drivers/battery/common/sec-battery.ko > "$out.patched-device.log" 2>&1
    exit 0
fi

if [ "$1" = --full ]; then
    set -e
    name=$2
    S10FE_KERNEL_EXT=1 "$here/variant.sh" --full "$name"
else
    name=$1
    shift
    configs=$SOURCE/$DEVICE_DIR/arch/arm64/configs
    S10FE_KERNEL_EXT=1 "$here/variant.sh" "$name" \
        "$SOURCE/$SOC_DIR/arch/arm64/configs/s5e8855_base.fragment" \
        "$configs/s5e8855-bazel_defconfig" "$configs/lego_defconfig" \
        "$configs/gts10fexx_00_defconfig" "$configs/user.fragment" \
        "$here/fragments/device.fragment" "$@"
    echo "kernel: rc=$?"
fi

for tree in $TREES; do
    log=$WORK/out/$name.$(basename "$tree").log
    S10FE_KERNEL_MODULE=$tree "$here/make.sh" "$name" "-j$(kernel_jobs)" -k > "$log" 2>&1
    echo "$tree: rc=$? modules=$(find "$WORK/out/$name.exynos" -path "*${tree#exynos}*" -name '*.ko' | wc -l)"
done

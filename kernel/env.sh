# shellcheck shell=sh
# shellcheck disable=SC2034 # Paths are used by the scripts that source this file.
# Paths and container shared by the kernel scripts. Source it with ".", do not run it.
STOCK_WORK=$HOME/scratch/work/s10fe-kernel
WORK=${S10FE_KERNEL_WORK:-$STOCK_WORK}
SOURCE=${S10FE_KERNEL_SOURCE:-$WORK/src}
CLANG=${S10FE_KERNEL_CLANG:-$HOME/scratch/tools/aosp-clang-r510928/clang-r510928}
IMAGE=localhost/s10fe-kernel-build
KERNEL=kernel-6.6
SOC_DIR=exynos/soc-series/s-android15
DEVICE_DIR=exynos/device/mx/mx8855
MODULES_DIR=exynos/external-modules

kernel_jobs() {
    printf '%s\n' "${S10FE_KERNEL_JOBS:-$(nproc)}"
}

# in_container <variant> <command...>
# The downloaded sources stay untouched: each variant sees them under a writable layer
# of its own (our patches, and the files that Samsung's DEFEX module generates in its
# own directory). The external modules are built in out/<variant>.exynos.
# The "common" link is the one Samsung's instructions ask for: the Exynos drivers
# include internal kernel files through it.
in_container() {
    variant=$1
    shift
    layer=$WORK/out/$variant.src
    mkdir -p "$WORK/out/$variant" "$WORK/out/$variant.exynos" "$layer/upper" "$layer/work"
    podman run --rm -i --security-opt label=disable \
        -v "$SOURCE:/work/src:O,upperdir=$layer/upper,workdir=$layer/work" \
        -v "$WORK/out:/work/out" -v "$WORK/out/$variant.exynos:/work/out/exynos" \
        -v "$CLANG:/clang:ro" -e PATH=/clang/bin:/usr/bin:/usr/sbin \
        "$IMAGE" sh -c 'ln -sfn "$1" /work/src/common && shift && exec "$@"' sh "$KERNEL" "$@"
}

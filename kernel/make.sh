#!/bin/sh
# Runs make on Samsung's kernel inside the container, with AOSP's clang.
# Usage: kernel/make.sh <variant> [make arguments...]
#        S10FE_KERNEL_EXT=1 ...               the kernel also sees the options of the Exynos modules
#        S10FE_KERNEL_MODULE=<directory> ...  builds a tree of external modules (under src/)
#        S10FE_KERNEL_DIRECT=1 ...          passes individual external module targets to Kbuild
set -eu

. "$(dirname "$0")/env.sh"
RELEASE_SUFFIX=-android15-8-abX526BXXS4AYH3

variant=$1
shift
mkdir -p "$WORK/out/$variant"
# kleaf puts here the part of the version that comes from the build number
printf '%s\n' "$RELEASE_SUFFIX" > "$WORK/out/$variant/localversion"
# the list of symbols to export (CONFIG_UNUSED_KSYMS_WHITELIST), put together as kleaf does
symbols=$WORK/out/$variant/abi_symbollist.raw
# (awk 1 and not cat: one of the lists does not end with a newline)
[ -e "$symbols" ] || awk 1 "$SOURCE/$KERNEL"/android/abi_gki_aarch64 \
    "$SOURCE/$KERNEL"/android/abi_gki_aarch64_[a-z]* |
    sed 's/^[[:space:]]*//; s/[[:space:]]*$//' | grep -v -e '^#' -e '^\[' -e '^$' |
    sort -u > "$symbols"

# the variables that Samsung's build system (kleaf) passes to the Exynos Makefiles
ext=
if [ "${S10FE_KERNEL_EXT:-}" = 1 ] || [ -n "${S10FE_KERNEL_MODULE:-}" ]; then
    ext="KCONFIG_EXT_PREFIX=../$DEVICE_DIR/ KCONFIG_EXT_SOC_PREFIX=../$SOC_DIR/ \
        KCONFIG_EXT_MODULES_PREFIX=../$MODULES_DIR/ ROOT_DIR=/work/src KERNEL_DIR=$KERNEL \
        EXYNOS_SOC_DIR=$SOC_DIR EXYNOS_SOC=s5e8855 TARGET_BUILD_VARIANT=user"
fi
dir=$KERNEL
if [ -n "${S10FE_KERNEL_MODULE:-}" ]; then
    ext="$ext KERNEL_SRC=/work/src/$KERNEL M=../$S10FE_KERNEL_MODULE"
    if [ "${S10FE_KERNEL_DIRECT:-0}" != 1 ]; then
        dir=$S10FE_KERNEL_MODULE
    fi
fi

# shellcheck disable=SC2086  # $ext is several arguments
# KCFLAGS from the environment and not from the command line: the Exynos Makefiles add their paths to it
in_container "$variant" env KCFLAGS=-D__ANDROID_COMMON_KERNEL__ \
    make -C "/work/src/$dir" "O=/work/out/$variant" ARCH=arm64 LLVM=1 LLVM_IAS=1 \
    KBUILD_BUILD_USER=kleaf KBUILD_BUILD_HOST=build-host $ext "$@"

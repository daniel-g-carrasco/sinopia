#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Check the stock radio dependencies in a device-free AYH3 root on the laptop.
# Usage: android-root.sh link|probe-init|probe-binder SYSTEM VENDOR RUNTIME I18N
# Pass the extracted system/ and vendor/ trees, and the two unpacked APEX payloads.
set -eu

fail() {
    printf 'android-root: %s\n' "$1" >&2
    exit 1
}

[ "$#" -eq 5 ] || fail 'expected a mode and four extracted directories'
mode=$1
case $mode in
    link|probe-init|probe-binder) ;;
    *) fail 'expected link, probe-init or probe-binder' ;;
esac
[ "$(uname -m)" = x86_64 ] && [ "$(id -u)" -ne 0 ] || fail 'run as an ordinary user on the x86-64 laptop'

for tree in "$2" "$3" "$4" "$5"; do
    [ -d "$tree" ] || fail 'an extracted directory is missing'
done
system=$(realpath -e -- "$2")
vendor=$(realpath -e -- "$3")
runtime=$(realpath -e -- "$4")
i18n=$(realpath -e -- "$5")
[ -f "$system/bin/servicemanager" ] && [ -f "$vendor/bin/cbd" ] &&
    [ -f "$runtime/bin/linker64" ] && [ -f "$i18n/lib64/libandroidicu.so" ] ||
    fail 'expected AYH3 files are missing'

umask 077
ulimit -c 0
work=$(mktemp -d /tmp/sinopia-radio.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
trap 'exit 1' HUP INT TERM
runtime_mount=/apex/com.android.runtime
i18n_mount=/apex/com.android.i18n
libraries=/system/lib64:$runtime_mount/lib64/bionic:$i18n_mount/lib64

# AOSP linkerconfig generates this format. Keep each default namespace
# isolated and choose the search order from the executable's path.
cat > "$work/ld.config.txt" <<CONFIG
dir.vendor = /vendor/bin
dir.vendor = /vendor/lib64
dir.system = /system/bin

[vendor]
namespace.default.isolated = true
namespace.default.search.paths = /vendor/lib64:$libraries

[system]
namespace.default.isolated = true
namespace.default.search.paths = $libraries
CONFIG

# Keep boot properties from the laptop out of init. Even if property setup
# succeeds, init sees only the empty trial script and no stock boot actions.
: > "$work/empty"
printf '%s\n' androidboot.init_rc=/trial.rc > "$work/cmdline"

sandbox() {
    set -- --remount-ro /proc --ro-bind "$work/empty" /trial.rc \
        --ro-bind "$work/empty" "$runtime_mount/bin/crash_dump64" "$@"
    if [ -e /proc/bootconfig ]; then
        set -- --ro-bind "$work/empty" /proc/bootconfig "$@"
    fi
    set -- bwrap --unshare-all --unshare-user --disable-userns --uid 0 --gid 0 \
        --new-session --die-with-parent --clearenv --cap-drop ALL --chdir / \
        --ro-bind "$system" /system --ro-bind "$vendor" /vendor \
        --ro-bind "$runtime" "$runtime_mount" --ro-bind "$i18n" "$i18n_mount" \
        --ro-bind "$work/ld.config.txt" /linkerconfig/ld.config.txt \
        --symlink /system/etc /etc --dev /dev --proc /proc \
        --ro-bind "$work/cmdline" /proc/cmdline "$@"
    if [ "$mode" = probe-binder ]; then
        set -- unshare --user --map-root-user --mount --ipc --propagation private \
            sh -ec 'mount -t binder binder "$1"; shift; exec "$@"' sh "$work/binderfs" "$@"
    fi
    nice -n 19 ionice -c3 timeout -k 2s 10s "$@" </dev/null
}

if [ "$mode" = link ]; then
    for target in /vendor/bin/cbd /vendor/bin/hw/rild /vendor/bin/secril_config_svc \
        /vendor/lib64/libsec-ril.so /system/bin/servicemanager /system/bin/service; do
        if sandbox -- /system/bin/linker64 --list "$target" > "$work/output" 2>&1; then
            count=$(awk '$2=="=>" {n++} END {print n+0}' "$work/output")
            [ "$count" -gt 0 ] || fail "$target: no resolved libraries"
            printf '%s: %s resolved libraries\n' "$target" "$count"
        else
            rc=$?
            grep -Eo 'library "[[:alnum:]_+.-]+\.so" not found' "$work/output" >&2 || :
            fail "$target: linker or sandbox exited with $rc"
        fi
    done
    exit 0
fi

qemu=$(command -v qemu-aarch64-static) || fail 'qemu-aarch64-static is missing'
: > "$work/trace"
: > "$work/kmsg"
if [ "$mode" = probe-init ]; then
    rc=0
    sandbox --ro-bind "$qemu" /qemu --bind "$work/trace" /trace --bind "$work/kmsg" /dev/kmsg \
        -- /system/bin/sh -c '
        /qemu -d strace -D /trace /system/bin/init second_stage &
        pid=$!
        for i in 1 2 3; do
            [ ! -S /dev/socket/property_service ] && kill -0 "$pid" 2>/dev/null || break
            /system/bin/sleep 1
        done
        key=vendor.sinopia.trial
        result=0
        /system/bin/setprop "$key" 1 >/dev/null 2>&1 || result=$?
        value=$(/system/bin/getprop "$key")
        if [ "$value" = 1 ]; then value=match; else value=missing; fi
        printf "setprop exit=%s; getprop=%s\n" "$result" "$value"
        kill "$pid" 2>/dev/null || :
        wait "$pid" || printf "init exit=%s\n" "$?"
        [ "$result" -eq 0 ] && [ "$value" = match ]
    ' > "$work/output" 2>&1 || rc=$?
    grep -Ex '(setprop exit=[0-9]+; getprop=(match|missing)|init exit=[0-9]+)' "$work/output" || :
    grep -Eo 'init second stage started|Failed to initialize property area' "$work/kmsg" || :
    awk '/fsetxattr\(.*errno=/ {n++} END {print "Failed label writes:", n+0}' "$work/trace"
    exit "$rc"
fi

mkdir "$work/binderfs"
rc=0
sandbox --dev-bind "$work/binderfs/binder" /dev/binder \
    --ro-bind "$qemu" /qemu --bind "$work/trace" /trace --bind "$work/kmsg" /dev/kmsg \
    -- /system/bin/sh -c '
    /qemu -d strace -D /trace /system/bin/servicemanager &
    pid=$!
    /system/bin/sleep 1
    /system/bin/timeout 3 /system/bin/service list > /dev/services 2>/dev/null
    result=$?
    printf "service list exit=%s\n" "$result"
    if [ "$result" -eq 0 ]; then
        /system/bin/grep -Eo "^Found [1-9][0-9]* services:" /dev/services || result=1
    fi
    kill "$pid" 2>/dev/null || :
    wait "$pid" 2>/dev/null || :
    exit "$result"
' > "$work/output" 2>&1 || rc=$?
grep -Ex 'service list exit=[0-9]+|Found [0-9]+ services:' "$work/output" || :
grep -Fo "Binder driver '/dev/binder' could not be opened" "$work/kmsg" || :
if grep -Eq 'ioctl\([^,]+,0xc0046209,.*errno=25' "$work/trace"; then
    printf '%s\n' 'BINDER_VERSION: ENOTTY'
fi
printf 'Binder probe exit=%s\n' "$rc"
exit "$rc"

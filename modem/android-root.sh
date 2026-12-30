#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Run the AYH3 checks in a private Android root.
# Laptop: android-root.sh link|probe-init|probe-binder SYSTEM VENDOR RUNTIME I18N
# Laptop: android-root.sh probe-private-init SYSTEM VENDOR RUNTIME I18N SHIM
# Laptop: android-root.sh probe-apex SYSTEM
# Read-only boot inventory: SINOPIA_TEE_APPROVED=boot-audit android-root.sh boot-audit
# Tablet, as root in a private mount namespace: prepare SHIM | init | binder
#   | services | radio | tee-base | tee | tee-driver | tee-vault | stop | diagnostics | clean | inputs DIRECTORY
# Camera profile and additional stages: see camera/android-root.sh.
# SINOPIA_KEEP=1 retains the trial mounts and logs after a tablet stage fails.
# radio always traces the NV read. SINOPIA_TRACE=1 adds poll, connection and ioctl
# events in radio, and enables a full private trace for the other stages.
# SINOPIA_HOLD=<seconds> keeps the manager alive after binder or services
#   checks, up to 120, so the host can list the services meanwhile. Default 0.
set -eu

fail() {
    printf 'android-root: %s\n' "$1" >&2
    exit 1
}

mode=${1:-}
init_shim=
tee_level=$mode
case $mode in
    tee-base|tee-driver|tee-vault) mode='tee' ;;
esac
repo=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
runtime_mount=/apex/com.android.runtime
i18n_mount=/apex/com.android.i18n
vendor_search=/trial/vendor-libs
trial_name=radio
trial_vendor_paths=
trial_cmdline=cmdline
trial_vendor_exports=
trial_link_targets='/vendor/bin/cbd /vendor/bin/hw/rild /vendor/bin/secril_config_svc
/vendor/lib64/libsec-ril.so'
case ${SINOPIA_ANDROID_PROFILE:-radio} in
    radio) ;;
    camera)
        # shellcheck source=camera/android-camera-host.sh
        . "$repo/camera/android-camera-host.sh"
        ;;
    *) fail 'unknown Android root profile' ;;
esac
case "$trial_name:$mode" in
    radio:camera-*|radio:probe-camera-*|camera:radio|camera:services|camera:inputs|camera:tee|camera:boot-audit|camera:identity-audit|camera:diagnostics)
        fail 'stage does not belong to this Android root profile' ;;
esac
umask 077
ulimit -c 0

write_runtime_namespace() {
    cat <<CONFIG
namespace.runtime.isolated = true
namespace.runtime.search.paths = $runtime_mount/lib64/bionic
namespace.runtime.links = $1
namespace.runtime.link.$1.shared_libs = libnetd_client.so
CONFIG
}

write_config() {
    bionic_shared=libc.so:libm.so:libdl.so:libdl_android.so
    platform_shared=libc++.so:libbase.so:libcutils.so:libutils.so:libprocessgroup.so
    libraries=/system/lib64:$i18n_mount/lib64
    # Keep one search entry for each shared library. Leave the vendor Binder
    # ABI in default and give system libbinder_ndk its own Binder on platform.
    install -d -m 0755 "$work/vendor-libs"
    for lib in "$vendor"/lib64/*.so; do
        [ -f "$lib" ] || [ -L "$lib" ] || continue
        name=${lib##*/}
        case ":$bionic_shared:$platform_shared:" in
            *":$name:"*) continue ;;
        esac
        ln -s "/vendor/lib64/$name" "$work/vendor-libs/$name"
    done
    {
        cat <<CONFIG
dir.vendor = /vendor/bin
dir.vendor = /vendor/lib64
dir.vendor = /trial/vendor
dir.system = /system/bin

[vendor]
additional.namespaces = runtime,platform
namespace.default.isolated = true
namespace.default.search.paths = $vendor_search$trial_vendor_paths
${trial_vendor_exports:+$trial_vendor_exports
}namespace.default.permitted.paths = /vendor/lib64:/trial
namespace.default.links = runtime,platform
namespace.default.link.runtime.shared_libs = $bionic_shared
namespace.default.link.platform.allow_all_shared_libs = true
namespace.platform.isolated = true
namespace.platform.search.paths = $libraries
namespace.platform.links = runtime
namespace.platform.link.runtime.shared_libs = $bionic_shared
CONFIG
        write_runtime_namespace platform
        cat <<CONFIG

[system]
additional.namespaces = runtime
namespace.default.isolated = true
namespace.default.search.paths = $libraries
namespace.default.permitted.paths = /trial
namespace.default.links = runtime
namespace.default.link.runtime.shared_libs = $bionic_shared
CONFIG
        write_runtime_namespace default
    } > "$work/ld.config.txt"
    : > "$work/empty"
    printf '%s\n' androidboot.init_rc=/trial/init.rc > "$work/cmdline"
    chmod 0444 "$work/cmdline"
    : > "$work/init.rc"
}

# This is also used for the laptop checks. The privileged option runs bwrap
# inside an already confined user namespace so that it owns its mount namespace.
sandbox() {
    profile=$1
    shift
    set -- --remount-ro /proc \
        --ro-bind "$work/empty" "$runtime_mount/bin/crash_dump64" "$@"
    if [ -e /proc/bootconfig ]; then
        set -- --ro-bind "$work/empty" /proc/bootconfig "$@"
    fi
    if [ "$profile" = init ]; then
        set -- --cap-add CAP_SYS_ADMIN --cap-add CAP_SYS_CHROOT --cap-add CAP_CHOWN --seccomp 3 \
            --setenv SINOPIA_OUTER_USERNS "$(readlink /proc/self/ns/user)" \
            --setenv SINOPIA_HOLD "${hold:-0}" \
            --dir /dev/socket --dir /bootstrap-apex --dir /mnt \
            --tmpfs /system/etc/init --tmpfs /vendor/etc/init \
            --ro-bind "$work/vendor-compat" /vendor/etc/selinux/plat_sepolicy_vers.txt \
            --ro-bind "$runtime" /trial/runtime --ro-bind "$i18n" /trial/i18n \
            --ro-bind "$work/ld.config.txt" /trial/ld.config.txt \
            --ro-bind "$work/empty" /trial/no-dump \
            --ro-bind "${init_shim:-$work/android-selinux.so}" /trial/android-selinux.so \
            --ro-bind "$work/guest.sh" /trial/guest.sh "$@"
        case $mode in
            services|radio|tee|camera-services|camera-list|camera-frame)
                set -- --cap-add CAP_SETUID --cap-add CAP_SETGID --cap-add CAP_KILL "$@"
                ;;
        esac
    else
        set -- --unshare-user --disable-userns --uid 0 --gid 0 "$@"
    fi
    if [ "$trial_name" = camera ]; then
        set -- --setenv SINOPIA_CAMERA_TRIAL 1 \
            --setenv SINOPIA_OUTER_PIDNS "$(readlink /proc/self/ns/pid)" \
            --setenv SINOPIA_OUTER_NETNS "$(readlink /proc/self/ns/net)" \
            --setenv SINOPIA_OUTER_IPCNS "$(readlink /proc/self/ns/ipc)" \
            --setenv SINOPIA_OUTER_MNTNS "$(readlink /proc/self/ns/mnt)" "$@"
        if [ "$profile" = init ]; then
            set -- --ro-bind "$repo/camera/android-camera-guest.sh" /trial/camera-guest.sh "$@"
        fi
    fi
    set -- bwrap --unshare-ipc --unshare-pid --unshare-net --unshare-uts --unshare-cgroup-try \
        --new-session --die-with-parent --clearenv --cap-drop ALL --chdir / \
        --dir /trial --dir /apex --dir /linkerconfig \
        --ro-bind "$system" /system --ro-bind "$vendor" /vendor \
        --ro-bind "$work/vendor-libs" "$vendor_search" \
        --ro-bind "$runtime" "$runtime_mount" --ro-bind "$i18n" "$i18n_mount" \
        --ro-bind "$work/ld.config.txt" /linkerconfig/ld.config.txt \
        --ro-bind "$work/init.rc" /trial/init.rc --symlink /system/etc /etc \
        --dev /dev --proc /proc --ro-bind "$work/$trial_cmdline" /proc/cmdline "$@"

    if [ "$profile" = init ]; then
        case $mode in
            probe-private-init) set -- unshare --map-root-user "$@" ;;
            tee)
                set -- unshare --user --setgroups allow --map-users=0:0:1 --map-users="$system_id:$system_id:1" \
                    --map-groups=0:0:1 --map-groups="$system_id:$system_id:1" --map-groups="$readproc:$readproc:1" "$@"
                ;;
            camera-services|camera-list|camera-frame)
                if camera_jpeg_capture; then
                    set -- --map-groups="$jpeg_gid:$jpeg_gid:1" "$@"
                fi
                set -- unshare --user --setgroups allow --map-users=0:0:1 \
                    --map-users="$allocator_uid:$allocator_uid:1" --map-users="$camera_uid:$camera_uid:1" \
                    --map-users="$list_uid:$list_uid:1" --map-groups=0:0:1 \
                    --map-groups="$allocator_uid:$allocator_uid:1" --map-groups="$camera_uid:$camera_uid:1" \
                    --map-groups="$list_uid:$list_uid:1" "$@"
                ;;
            services|radio)
                set -- unshare --user --setgroups allow --map-users=0:0:1 --map-users="$radio_uid:$radio_uid:1" \
                    --map-groups=0:0:1 --map-groups=1000:1000:1 --map-groups="$radio_uid:$radio_uid:1" "$@"
                ;;
            *)
                # Android's second property socket uses GID 1000.
                set -- unshare --user --map-users=0:0:1 \
                    --map-groups=0:0:1 --map-groups=1000:1000:1 "$@"
                ;;
        esac
        case $mode in
            services) limit=$((60 + ${hold:-0}))s ;;
            camera-services|camera-list) limit=60s ;;
            camera-frame) limit=${frame_guest_seconds}s ;;
            tee) limit=${tee_limit}s ;;
            radio) limit=${radio_limit}s ;;
            binder) limit=$((25 + ${hold:-0}))s ;;
            *) limit=25s ;;
        esac
        if [ "$mode" = camera-frame ] && [ "${SINOPIA_CAMERA_STREAM-0}" = 1 ]; then
            # Keep full tracing of registration and enumeration. Per-call
            # tracing over several minutes would fill the private tmpfs.
            :
        elif [ "$trial_name" = camera ] && [ "${SINOPIA_DIAG:-0}" = 1 ]; then
            # Do not decode ioctl payloads or record read/write buffers.
            tracer=$(command -v strace) || { echo 'SINOPIA_DIAG requires strace' >&2; return 1; }
            calls=execve,openat,newfstatat,faccessat,connect,ioctl,clone,clone3
            raw=ioctl
            if [ "$mode" = camera-frame ]; then
                calls=$calls,memfd_create,fcntl
                raw=$raw,clone
            fi
            set -- "$tracer" -f -q -s 0 -o "$log_dir/strace" -e "raw=$raw" -e "trace=$calls" "$@"
        elif [ "$mode" = radio ] || [ "$mode" = tee ] || [ "${SINOPIA_TRACE:-0}" = 1 ]; then
            tracer=$(command -v strace) || {
                printf '%s\n' 'radio, tee or SINOPIA_TRACE=1 requires host strace' >&2
                return 1
            }
            if [ "$mode" = radio ] || [ "$mode" = tee ]; then
                # -y ties the read to the image and the worker's stderr to
                # rild. Keep the prefix only and drain until strace exits.
                calls=execve,openat,close,lseek,dup,dup3,fcntl,read,readv,pread64,preadv,write,writev,pwrite64,pwritev
                calls=$calls,fsync,fdatasync,ftruncate,renameat,renameat2,unlinkat,mkdirat,fchownat
                if [ "$mode" = tee ]; then
                    calls=$calls,bind,listen,connect,ioctl,openat2
                elif [ "${SINOPIA_TRACE:-0}" = 1 ]; then
                    calls=$calls,connect,ioctl,ppoll
                fi
                sink="|head -c 16777216 > '$log_dir/strace'; if IFS= read -r extra; then : > '$log_dir/trace-limit'; fi; cat >/dev/null"
                set -- "$tracer" -f -q -s 0 -y -ttt -T -e "trace=$calls" -o "$sink" "$@"
            else
                set -- "$tracer" -f -q -s 0 -o "$log_dir/strace" "$@"
            fi
        fi
        nice -n 19 ionice -c3 timeout -k 2s "$limit" "$@" 3< "$work/guard.bpf" </dev/null
    elif [ "$mode" = probe-binder ]; then
        nice -n 19 ionice -c3 timeout -k 2s 10s \
            unshare --map-root-user --mount --ipc --propagation private \
            sh -ec 'mount -t binder binder "$1"; shift; exec "$@"' sh "$work/binderfs" "$@" </dev/null
    else
        nice -n 19 ionice -c3 timeout -k 2s 10s "$@" </dev/null
    fi
}

check_trees() {
    [ -f "$system/bin/servicemanager" ] &&
        { [ "$trial_name" = camera ] || [ -f "$vendor/bin/cbd" ]; } &&
        [ -f "$runtime/bin/linker64" ] && [ -f "$i18n/lib64/libandroidicu.so" ] ||
        fail 'expected AYH3 files are missing'
}

check_link_list() {
    awk -v target="$1" -v profile="$trial_name" -v runtime="$runtime_mount/lib64/bionic" '
        $2 == "=>" {
            count++
            seen[$1]++
            paths[$1] = paths[$1] " " $3
            if ($1 ~ /^(libc|libm|libdl|libdl_android)\.so$/ && $3 != runtime "/" $1) {
                print target ": unexpected Bionic provider for " $1 ": " $3 > "/dev/stderr"
                failed = 1
            }
            if ($1 == "libc++.so" && $3 != "/system/lib64/libc++.so") {
                print target ": unexpected C++ runtime provider: " $3 > "/dev/stderr"
                failed = 1
            }
        }
        END {
            for (name in seen) {
                if (seen[name] < 2)
                    continue
                # The vendor Binder implementation and the system dependency
                # of libbinder_ndk have different ABIs and stay isolated.
                if ((profile == "camera" || target == "/vendor/lib64/libsec-ril.so") && name == "libbinder.so" &&
                    seen[name] == 2 &&
                    (paths[name] == " /vendor/lib64/libbinder.so /system/lib64/libbinder.so" ||
                     paths[name] == " /system/lib64/libbinder.so /vendor/lib64/libbinder.so"))
                    continue
                print target ": duplicate " name ":" paths[name] > "/dev/stderr"
                failed = 1
            }
            if (failed || !count)
                exit 1
            print count
        }
    ' "$2"
}

link_check() {
    if [ "$#" -eq 0 ]; then
        # shellcheck disable=SC2086 # Fixed list of absolute paths.
        set -- $trial_link_targets /system/bin/servicemanager /system/bin/service
    fi
    for target do
        if sandbox link -- /system/bin/linker64 --list "$target" > "$work/linker.log" 2>&1; then
            count=$(check_link_list "$target" "$work/linker.log") ||
                fail "$target: linker library audit failed"
            printf '%s: %s resolved libraries\n' "$target" "$count"
        else
            rc=$?
            grep -Eo 'library "[[:alnum:]_+.-]+\.so" not found' "$work/linker.log" >&2 || :
            fail "$target: linker or sandbox exited with $rc"
        fi
        cat "$work/linker.log" >> "$work/linker-all.log"
    done
}

write_init_trial() {
    # No vendor rc is used. Report the last pre-subcontext version to init
    # so it does not start and retry vendor_init without a loaded policy.
    printf '%s\n' 27.0 > "$work/vendor-compat"
    cat > "$work/init.rc" <<CONFIG
on early-init
    mkdir $runtime_mount 0755 root root
    mkdir $i18n_mount 0755 root root
    mount none /trial/runtime $runtime_mount bind
    mount none /trial/no-dump $runtime_mount/bin/crash_dump64 bind
    mount none /trial/i18n $i18n_mount bind
    copy /trial/ld.config.txt /linkerconfig/ld.config.txt
    chmod 0644 /linkerconfig/ld.config.txt
    setprop ro.cold_boot_done true

on late-init
    load_persist_props
    wait_for_prop ro.persistent_properties.ready true
    write /dev/sinopia-ready 1
CONFIG
    # Install after bwrap has created its private namespaces. Deny reboot and
    # user namespace changes. Permit init's explicit setns call for mounts.
    python3 -I - "$(uname -m)" > "$work/guard.bpf" <<'PY'
import errno
import struct
import sys

arch, clone, unshare, setns, reboot, perf_event_open = {
    # The x86-64 filter applies to the host syscalls made by qemu-user.
    "x86_64": (0xC000003E, 56, 272, 308, 169, 298),
    "aarch64": (0xC00000B7, 220, 97, 268, 142, 241),
}[sys.argv[1]]
clone3 = 435
newmount = 0x00020000
# CLONE_NEWNS, NEWCGROUP, NEWUTS, NEWIPC, NEWUSER, NEWPID and NEWNET.
clone_namespaces = newmount | 0x7E000000
load, equal, bits, ret = 0x20, 0x15, 0x45, 0x06
deny = (ret, 0, 0, 0x00050000 | errno.EPERM)
allow = (ret, 0, 0, 0x7fff0000)
program = [
    (load, 0, 0, 4), (equal, 1, 0, arch), (ret, 0, 0, 0x80000000),
    (load, 0, 0, 0), (bits, 0, 1, 0x40000000), deny,
    (equal, 0, 1, reboot), deny,
    (equal, 0, 1, perf_event_open), deny,
    (equal, 0, 1, clone3), (ret, 0, 0, 0x00050000 | errno.ENOSYS),
]
# The syscall number remains loaded whenever a block is skipped.
program.extend([
    (equal, 0, 4, clone),
    (load, 0, 0, 16), (bits, 0, 1, clone_namespaces), deny, allow,
])
for call, argument in ((unshare, 16), (setns, 24)):
    program.extend([
        (equal, 0, 4, call),
        (load, 0, 0, argument), (equal, 1, 0, newmount), deny, allow,
    ])
program.append(allow)
sys.stdout.buffer.write(b"".join(struct.pack("<HBBI", *insn) for insn in program))
PY
    cat > "$work/guest.sh" <<'GUEST'
#!/system/bin/sh
set -eu
action=$1
shift
export SINOPIA_RADIO_CRASH=1

guest_run() {
    if "$@"; then
        return 0
    else
        guest_status=$?
        printf 'guest command failed (exit %s):' "$guest_status" >&2
        printf ' %s' "$@" >&2
        printf '\n' >&2
        return "$guest_status"
    fi
}

# Only the supervisor can change the worker identities and signal them.
# android-radio-exec clears capabilities before starting vendor code.
init_caps=$(printf '%016x' 0x240001)
caps=$init_caps
case $action in
    tee|services|radio|camera-services|camera-list|camera-frame)
        caps=$(printf '%016x' 0x2400e1)
        ;;
esac
case $action in
    services|radio) export SINOPIA_RADIO_TRIAL=1 ;;
esac
[ "$(/system/bin/readlink /proc/self/ns/user)" != "$SINOPIA_OUTER_USERNS" ] ||
    { echo 'user namespace not separated'; exit 1; }
# NoNewPrivs prevents later execve calls from gaining permitted capabilities.
for field in CapEff CapPrm; do
    value=$(/system/bin/awk -v field="$field:" '$1==field {print $2}' /proc/self/status)
    [ "$value" = "$caps" ] || { echo 'unexpected capability set'; exit 1; }
done
[ "$(/system/bin/awk '$1=="NoNewPrivs:" {print $2}' /proc/self/status)" = 1 ] &&
    [ "$(/system/bin/awk '$1=="Seccomp:" {print $2}' /proc/self/status)" = 2 ] ||
    { echo 'missing syscall or privilege guard'; exit 1; }
if [ "$caps" = "$init_caps" ]; then
    echo 'user namespace caps: CHOWN SYS_ADMIN SYS_CHROOT; seccomp active'
elif [ "${SINOPIA_CAMERA_TRIAL:-0}" = 1 ]; then
    echo 'camera supervisor capabilities confined; seccomp active'
else
    echo 'radio supervisor capabilities confined; seccomp active'
fi

if [ "${SINOPIA_CAMERA_TRIAL:-0}" = 1 ]; then
    . /trial/camera-guest.sh
    check_camera_root
fi

# Second-stage init inherits the mask from the stage shell. Bionic creates
# property directories with 0711 and property files with 0444.
(
    umask 022
    SINOPIA_SELINUX_ROLE=init LD_PRELOAD=/trial/android-selinux.so exec "$@" /system/bin/init second_stage
) &
init_pid=$!
manager_pid=
finish() {
    if [ "${SINOPIA_CAMERA_TRIAL:-0}" = 1 ]; then stop_camera_clients; fi
    if [ -n "${tz_pid:-}" ]; then stop_tee; fi
    if [ "$action" = radio ] && [ -n "${radio_awk:-}" ] &&
        [ ! -f /trial/report/atfailure ] && [ ! -f /trial/report/atstartup ]; then
        radio_snapshot failure || :
    fi
    if [ -n "${ril_pid:-}" ] || [ -n "${cbd_pid:-}" ]; then stop_radio_clients; fi
    [ -z "$manager_pid" ] || kill -KILL "$manager_pid" 2>/dev/null || :
    kill -KILL "$init_pid" 2>/dev/null || :
}
trap finish EXIT
trap 'exit 1' HUP INT TERM

# init temporarily covers /apex, so use the bootstrap linker for sleep.
for i in 1 2 3 4 5 6 7 8 9 10; do
    if [ -f /dev/sinopia-ready ] && [ -S /dev/socket/property_service ]; then break; fi
    kill -0 "$init_pid" 2>/dev/null || { wait "$init_pid" || :; echo 'init exited before ready'; exit 1; }
    guest_run /system/bin/bootstrap/linker64 /system/bin/toybox sleep 1
done
[ -f /dev/sinopia-ready ] && [ -S /dev/socket/property_service ] ||
    { echo 'init timed out before ready'; exit 1; }
[ -f /apex/com.android.runtime/bin/linker64 ] && [ -f /apex/com.android.i18n/lib64/libandroidicu.so ] &&
    [ -s /linkerconfig/ld.config.txt ] || { echo 'init mounts incomplete'; exit 1; }
echo 'init ready: late-init, runtime, i18n, linkerconfig'
[ "$(guest_run /system/bin/getprop ro.boot.init_rc)" = /trial/init.rc ] &&
    [ "$(guest_run /system/bin/getprop ro.property_service.version)" = 2 ] &&
    [ "$(guest_run /system/bin/getprop ro.cold_boot_done)" = true ] ||
    { echo 'init bootstrap properties missing'; exit 1; }

property_probe_key=vendor.sinopia.trial
guest_run /system/bin/setprop "$property_probe_key" 1
[ "$(guest_run /system/bin/getprop "$property_probe_key")" = 1 ] && kill -0 "$init_pid" ||
    { echo 'property round trip failed'; exit 1; }
echo 'properties: round trip OK'

key=persist.vendor.sinopia.trial
guest_run /system/bin/setprop "$key" 1
[ "$(guest_run /system/bin/getprop "$key")" = 1 ] &&
    guest_run /system/bin/grep -aFq "$key" /data/property/persistent_properties ||
    { echo 'persistent property missing from private store'; exit 1; }
echo 'persistent property: private tmpfs write OK'

if [ "$action" = tee ]; then
    . /trial/radio-guest.sh
    . /trial/tee-guest.sh
    run_tee
    exit 0
fi
if [ "$action" != init ]; then
    manager_log=/dev/stderr
    if [ -d /trial/clients ]; then
        manager_log=/trial/clients/servicemanager.log
        export SINOPIA_RADIO_STDERR=1
    fi
    SINOPIA_SELINUX_ROLE=binder LD_PRELOAD=/trial/android-selinux.so /system/bin/servicemanager \
        >> "$manager_log" 2>&1 &
    manager_pid=$!
    for i in 1 2 3 4 5; do
        ready=$(guest_run /system/bin/getprop servicemanager.ready)
        [ "$ready" != true ] || break
        if ! kill -0 "$manager_pid" 2>/dev/null; then
            manager_code=0
            wait "$manager_pid" || manager_code=$?
            echo "guest process /system/bin/servicemanager exited before ready (exit $manager_code)"
            exit 1
        fi
        guest_run /system/bin/sleep 1
    done
    guest_run /system/bin/timeout 4 /system/bin/service list > /trial/service-list
    guest_run /system/bin/grep -Eq '^[[:space:]]*[0-9]+[[:space:]]+manager:' /trial/service-list ||
        { echo 'manager missing from service list'; exit 1; }
    guest_run /system/bin/grep -Eo '^Found [1-9][0-9]* services:' /trial/service-list
fi
case $action in
    camera-services|camera-list|camera-frame) run_camera_clients ;;
    services|radio)
        . /trial/radio-guest.sh
        run_radio_clients
        ;;
esac
# A bounded hold keeps the manager alive so the host can list the services
# from the same mount namespace. It never extends the radio lease.
hold=${SINOPIA_HOLD:-0}
case $action in
    binder|services)
        if [ "$hold" -gt 0 ]; then
            kill -0 "$manager_pid"
            : > /trial/report/holding
            guest_run /system/bin/sleep "$hold"
            guest_run /system/bin/mv /trial/report/holding /trial/report/held
            kill -0 "$manager_pid"
        fi
        ;;
esac
GUEST
}

report_radio() {
    report_stage_logs --radio "$@"
}

report_stage_logs() {
    python3 -I "$repo/modem/android-radio-report.py" "$@"
}

extract_apex() {
    python3 -I - "$system/apex/com.android.$1.apex" "$2" <<'PY'
import shutil
import sys
import zipfile

archive, output = sys.argv[1:]
with zipfile.ZipFile(archive) as source:
    payload = source.getinfo("apex_payload.img")
    if not 0 < payload.file_size <= 64 * 1024 * 1024:
        raise ValueError("unexpected APEX payload size")
    with source.open(payload) as contents, open(output, "xb") as target:
        shutil.copyfileobj(contents, target)
PY
}

radio_messages() {
    report_stage_logs --messages "$1"
}

init_check() {
    action=$1
    shift
    log_dir=$work/$action
    if [ "$mode" = probe-private-init ]; then mkdir "$log_dir"; fi
    if [ "$action" != init ]; then
        : > "$log_dir/services"
        mkdir "$log_dir/report"
        set -- --bind "$log_dir/services" /trial/service-list --bind "$log_dir/report" /trial/report "$@"
    fi
    # Only these private ordinary files emulate Linux sysctls for init.
    # Their contents and the persistent-property store are on trial tmpfs.
    mkdir -p "$log_dir/sysctl/kernel" "$log_dir/sysctl/vm" "$log_dir/data/property"
    : > "$log_dir/sysctl/kernel/core_pattern"
    for knob in kernel/kptr_restrict vm/mmap_rnd_bits vm/mmap_rnd_compat_bits; do
        printf '0\n' > "$log_dir/sysctl/$knob"
    done
    set -- --bind "$log_dir/sysctl" /proc/sys --bind "$log_dir/data" /data "$@"
    # Use a FIFO so init and servicemanager can both write complete messages.
    mkfifo "$log_dir/kmsg.pipe"
    if [ "$action" = tee ]; then
        chgrp "$system_id" "$log_dir/kmsg.pipe"
        chmod 0620 "$log_dir/kmsg.pipe"
    fi
    exec 8<> "$log_dir/kmsg.pipe"
    exec 7< "$log_dir/kmsg.pipe"
    cat <&7 7<&- 8>&- > "$log_dir/kmsg" &
    reader=$!
    exec 7<&-
    rc=0
    sandbox init --bind "$log_dir/kmsg.pipe" /dev/kmsg "$@" -- /system/bin/sh /trial/guest.sh "$action" \
        8>&- >> "$log_dir/output" 2>&1 || rc=$?
    exec 8>&-
    wait "$reader"
    # A timeout may have killed the guest during the hold.
    if [ -f "$log_dir/report/holding" ]; then
        mv "$log_dir/report/holding" "$log_dir/report/interrupted"
        [ "$rc" -ne 0 ] || rc=1
    fi
    if [ "$action" != tee ]; then radio_messages "$log_dir/output"; fi
    if [ "$rc" -ne 0 ] && [ "$mode" = probe-private-init ]; then
        printf 'android-root: %s exited with %s\n' "$action" "$rc" >&2
        report_stage_logs "$log_dir/kmsg" "$log_dir/output"
    fi
    return "$rc"
}

tablet_setup() {
    [ "$(uname -m)" = aarch64 ] && [ "$(id -u)" -eq 0 ] ||
        fail 'tablet stages require native arm64 and root'
    self_mounts=$(readlink /proc/self/ns/mnt) && host_mounts=$(readlink /proc/1/ns/mnt) &&
        [ -n "$self_mounts" ] && [ -n "$host_mounts" ] && [ "$self_mounts" != "$host_mounts" ] &&
        [ "$(findmnt -rn -T /run -o PROPAGATION)" = private ] &&
        [ "$(findmnt -rn -T /run -o FSTYPE)" = tmpfs ] ||
        fail 'run in a private mount namespace with /run in tmpfs'
    case "$trial_name:$mode" in
        camera:camera-preflight|camera:prepare|camera:init|camera:binder|camera:camera-services|camera:camera-list|camera:camera-frame)
            swap_off || fail 'disable swap for the camera trial' ;;
    esac
    # Lock for the lifetime of each stage, including cleanup. The mount
    # namespace keeps the mounts private, while device mapper is kernel-wide.
    work=/run/sinopia-$trial_name
    # Retain the runner's open file description, and always take the lock.
    if ! [ /proc/self/fd/9 -ef "$work.lock" ]; then
        exec 9> "$work.lock"
    fi
    if [ "$trial_name:$mode" = camera:stop ]; then
        request_camera_stop
        flock -w "$((frame_guest_seconds + 5))" 9 || fail 'camera stage did not stop before its deadline'
    elif ! flock -n 9; then
        # A concurrent stop in the same private mount namespace can signal
        # the foreground supervisor. Only its owner performs teardown.
        if [ "$mode" = stop ] && mounted "$work" && [ -d "$work/tee/control" ]; then
            : > "$work/tee/control/stop"
            flock -w 80 9 || fail 'TEE stop not confirmed'
        else
            fail 'another tablet stage is active'
        fi
    fi
    mapper=sinopia-$trial_name-system-$(stat -Lc %i /proc/self/ns/mnt)
    system=$work/system_a/system
    vendor=/vendor
    runtime=$work/runtime
    i18n=$work/i18n
    data=$work/staging
}

mounted() {
    findmnt -rn -M "$1" >/dev/null
}

swap_off() {
    [ "$(wc -l < /proc/swaps)" -eq 1 ]
}

tablet_fresh() {
    [ ! -L "$work" ] && ! mounted "$work" && [ ! -e "/dev/mapper/$mapper" ] ||
        fail 'preparation already exists, use clean'
}

tablet_prepare() {
    [ -f "$1" ] && [ ! -L "$1" ] || fail 'expected a regular shim file'
    tablet_fresh
    [ "$(findmnt -rn -M "$vendor" -o FSTYPE)" = erofs ] ||
        fail 'vendor must be an erofs mount'
    findmnt -rn -M "$vendor" -o OPTIONS | grep -Eq '(^|,)ro(,|$)' ||
        fail 'vendor must be read-only'
    if [ "$trial_name" = camera ]; then verify_camera_vendor_tree; fi
    mkdir -p "$work"
    work_mib=96
    if [ "$trial_name" = camera ] && [ "${SINOPIA_CAMERA_STREAM-0}" = 1 ]; then
        work_mib=$session_video_work_mib
    fi
    mount -t tmpfs -o "size=${work_mib}M,mode=0700,noswap,nosuid,nodev" tmpfs "$work"
    cleanup_on_failure=1
    step=prepare
    tablet_mounts "$1" > "$stage_log" 2>&1
    printf '%s\n' 'prepare: system_a and two APEX payloads read-only; linker and library checks OK'
}

tablet_mounts() {
    step=metadata
    mkdir "$data" "$work/system_a" "$runtime" "$i18n"
    S10FE_SUPER_LIBRARY=1
    # shellcheck source=sonda/super.sh
    . "$repo/sonda/super.sh"
    [ -b "$SUPER" ]
    WORK=$data/super
    [ "$(tables "$SUPER" system_a)" = system_a ]
    step=system_a
    dmsetup create "$mapper" --readonly "$WORK/system_a.table"
    : > "$work/dm-created"
    [ "$(blockdev --getro "/dev/mapper/$mapper")" = 1 ]
    mount -t erofs -o ro,nodev,nosuid "/dev/mapper/$mapper" "$work/system_a"
    for apex in "$runtime" "$i18n"; do
        step=apex-${apex##*/}
        extract_apex "${apex##*/}" "$apex.img"
        mount -t ext4 -o loop,ro,noload,nodev,nosuid "$apex.img" "$apex"
        [ "$(blockdev --getro "$(findmnt -rn -M "$apex" -o SOURCE)")" = 1 ]
    done
    step=linker
    check_trees
    install -m 0444 "$1" "$work/android-selinux.so"
    if [ -f "$repo/modem/android-radio-exec" ]; then
        install -m 0500 "$repo/modem/android-radio-exec" "$work/android-radio-exec"
    fi
    if [ -f "$repo/modem/android-radio-bionic" ]; then
        install -m 0555 "$repo/modem/android-radio-bionic" "$work/android-radio-bionic"
    fi
    write_config
    link_check
    step=configuration
    write_init_trial
    : > "$work/prepared"
}

make_trial_binder() {
    if mounted "$work/binderfs"; then umount "$work/binderfs"; fi
    mkdir -p "$work/binderfs"
    mount -t binder -o nosuid,noexec binder "$work/binderfs" >> "$stage_log" 2>&1 ||
        fail 'could not mount private binderfs'
    [ -c "$work/binderfs/binder" ] || fail 'private Binder node is missing'
    case $mode in
        camera-services|camera-list|camera-frame) prepare_camera_binder "$work/binderfs" ;;
        services|radio) prepare_radio_binder "$work/binderfs/binder" ;;
    esac
}

tablet_clean() {
    if ! mounted "$work"; then
        printf '%s\n' 'clean: nothing mounted'
        return
    fi
    if [ "$trial_name" = radio ]; then
        # A failed supervisor has still exited. Only a missing completion
        # marker prevents cleanup of its mounts.
        radio_halt || [ -f "$work/radio/finished" ] || return 1
    fi
    for point in "$work/camera-frame/dev" "$work/camera-list/dev" "$work/tee-dev" "$work/tee/media/source" "$work/tee/media" \
        "$work/binderfs" "$work/radio-dev" "$work/radio/media/source" "$work/radio/media" \
        "$work/services/media/source" "$work/services/media" "$i18n" "$runtime" "$work/system_a"; do
        if mounted "$point"; then
            umount "$point" >> "$work/clean.log" 2>&1 || fail 'clean could not unmount the trial'
        fi
    done
    if [ -f "$work/dm-created" ]; then
        dmsetup remove "$mapper" >> "$work/clean.log" 2>&1 || fail 'clean could not remove the trial mapping'
        rm -- "$work/dm-created"
    fi
    umount "$work" 2>/dev/null || fail 'clean could not unmount the trial tmpfs'
    printf '%s\n' 'clean: trial mounts and mapping removed'
}

# shellcheck disable=SC2329 # Invoked by the tablet EXIT trap.
tablet_failure() {
    printf 'android-root: %s stopped at %s (exit %s)\n' "$mode" "$step" "$1" >&2
    if [ -d "$work/tee" ]; then
        echo 'TEE trial retained for filtered diagnostics and clean'
        return
    fi
    case $mode in
        services) report_radio "$work/services" services || : ;;
        radio)
            if [ -d "$work/radio/control" ]; then
                radio_halt || :
                (efs_readonly) || :
            fi
            if [ -f "$work/radio/output" ]; then radio_messages "$work/radio/output"; fi
            report_radio "$work/radio" failure || :
            ;;
    esac
    case $mode in
        camera-services|camera-list|camera-frame)
            printf 'camera trial ended at %s; see private stage logs\n' "$mode" ;;
        services|radio) report_stage_logs "$stage_kmsg" "$stage_log" || : ;;
        *) report_stage_logs "$stage_kmsg" "$stage_log" "$work/$mode/strace" || : ;;
    esac
    if [ "$cleanup_on_failure" -eq 1 ]; then
        if [ "$trial_name" = camera ]; then
            camera_diagnostics "$1" || printf '%s\n' 'filtered camera diagnostics failed' >&2
        fi
        if [ "${SINOPIA_KEEP:-0}" = 1 ]; then
            printf '%s\n' 'trial mounts and logs retained; run clean in this namespace'
        else
            tablet_clean
        fi
    fi
}

audit_checks() {
    [ "$#" = 1 ] && [ "$1" = "$mode" ] && [ "$(uname -m)" = aarch64 ] && [ "$(id -u)" = 0 ] ||
        fail "expected $mode alone on a native ARM64 system as root"
    tee_approval
    swap_off || fail 'swap must be off'
}

case $mode in
    boot-audit|identity-audit)
        # shellcheck source=modem/android-tee-host.sh
        . "$repo/modem/android-tee-host.sh"
        audit_checks "$@"
        tee_boot_audit
        exit
        ;;
    --library) return 0 ;;
    camera-preflight)
        [ "$#" -eq 1 ] || fail 'camera-preflight takes no arguments'
        tablet_setup
        tablet_fresh
        exit 0
        ;;
    prepare|init|binder|services|radio|tee|camera-services|camera-list|camera-frame|stop|diagnostics|clean|inputs)
        case "$mode:$#" in
            prepare:2|inputs:2|init:1|binder:1|services:1|radio:1|tee:1|camera-services:1|camera-list:1|camera-frame:1|stop:1|diagnostics:1|clean:1) ;;
            *) fail 'unexpected argument count for the selected tablet stage' ;;
        esac
        hold=0
        case "$trial_name:$mode" in
            radio:binder|radio:services)
                hold=${SINOPIA_HOLD:-0}
                case $hold in
                    ''|*[!0-9]*) fail 'SINOPIA_HOLD must be a whole number of seconds' ;;
                esac
                # Shell arithmetic reads a leading zero as octal.
                hold=${hold#"${hold%%[!0]*}"}
                hold=${hold:-0}
                [ "$hold" -le 120 ] || fail 'SINOPIA_HOLD must not exceed 120 seconds'
                ;;
        esac
        tablet_setup
        if [ "$trial_name" = radio ]; then
            # shellcheck source=modem/android-radio-host.sh
            . "$repo/modem/android-radio-host.sh"
            # shellcheck source=modem/android-tee-host.sh
            . "$repo/modem/android-tee-host.sh"
            if mounted "$work" && [ -d "$work/tee" ]; then
                case $mode in
                    clean|stop|diagnostics) ;;
                    *) fail 'TEE has its own trial, use clean' ;;
                esac
            fi
        fi
        cleanup_on_failure=0
        step=$mode
        stage_log=$work/$mode.log
        stage_kmsg=$work/init/kmsg
        case $mode in
            init|binder|services|radio|camera-services|camera-list|camera-frame)
                stage_log=$work/$mode/output
                stage_kmsg=$work/$mode/kmsg
                ;;
        esac
        trap 'rc=$?; trap - EXIT; if [ "$rc" -ne 0 ]; then tablet_failure "$rc"; fi; exit "$rc"' EXIT
        case $mode in
            prepare) tablet_prepare "$2" ;;
            clean) tablet_clean ;;
            inputs)
                [ "$(findmnt -rn -M "$2" -o FSTYPE)" = tmpfs ] || fail 'inputs needs its own tmpfs'
                [ ! -e "$2/nv.bin" ] && [ ! -e "$2/radio.bin" ] || fail 'inputs already staged'
                copy_efs nv "$2"
                copy_radio_image "$2/radio.bin"
                ;;
            tee) tee_stage ;;
            stop)
                if [ "$trial_name" = camera ]; then
                    printf '%s\n' 'stop: no camera stage running'
                elif [ -d "$work/tee" ]; then
                    tee_stop
                else
                    radio_stop
                fi
                ;;
            diagnostics)
                mounted "$work" && [ -f "$work/prepared" ] || fail 'run diagnostics before clean'
                [ ! -f "$work/radio/supervisor" ] || [ -f "$work/radio/finished" ] ||
                    fail 'stop radio before collecting diagnostics'
                destination=$(mktemp -d /run/sinopia-radio-diag.XXXXXXXX)
                if [ -d "$work/tee" ]; then
                    report_stage_logs --tee "$work/tee" > "$destination/tee.txt"
                else
                    current_cp=$(cp_status) || current_cp=UNKNOWN
                    report_stage_logs --diagnostics "$work" "$destination" "$current_cp"
                fi
                printf 'Filtered diagnostics in %s\n' "$destination"
                ;;
            init|binder|services|radio|camera-services|camera-list|camera-frame)
                mounted "$work" && [ -f "$work/prepared" ] || fail 'run prepare first'
                case $mode in
                    binder) [ -f "$work/init-ok" ] || fail 'run init successfully first' ;;
                    camera-frame) [ -f "$work/camera-list-ok" ] || fail 'run camera-list successfully first' ;;
                    camera-list) [ -f "$work/camera-services-ok" ] || fail 'run camera-services successfully first' ;;
                    services|camera-services) [ -f "$work/binder-ok" ] || fail 'run binder successfully first' ;;
                    radio) [ -f "$work/services-ok" ] || fail 'run services successfully first' ;;
                esac
                mkdir "$work/$mode" || fail 'stage already attempted, use clean before trying again'
                cleanup_on_failure=1
                case $mode in
                    init)
                        init_check init
                        : > "$work/init-ok"
                        ;;
                    binder)
                        make_trial_binder
                        init_check binder --dev-bind "$work/binderfs/binder" /dev/binder
                        : > "$work/binder-ok"
                        ;;
                    services)
                        radio_config
                        stage_radio_efs
                        make_trial_binder
                        run_radio_guest services
                        report_radio "$work/services" services
                        : > "$work/services-ok"
                        ;;
                    camera-services|camera-list|camera-frame)
                        make_trial_binder
                        run_camera_guest
                        : > "$work/$mode-ok"
                        ;;
                    radio) radio_start ;;
                esac
                ;;
        esac
        exit
        ;;
    link|probe-init|probe-binder) [ "$#" -eq 5 ] || fail 'expected a mode and four extracted directories' ;;
    probe-private-init|probe-camera-services) [ "$#" -eq 6 ] || fail 'expected four extracted directories and the shim' ;;
    probe-apex) [ "$#" -eq 2 ] || fail 'expected the extracted system directory' ;;
    *) fail 'unknown stage' ;;
esac
[ "$(uname -m)" = x86_64 ] && [ "$(id -u)" -ne 0 ] || fail 'run as an ordinary user on the x86-64 laptop'

work=$(mktemp -d "${TMPDIR:-/tmp}/sinopia-$trial_name.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
trap 'exit 1' HUP INT TERM
if [ "$mode" = probe-apex ]; then
    system=$(realpath -e -- "$2")
    for apex in runtime i18n; do
        extract_apex "$apex" "$work/$apex.img"
        printf '%s: %s bytes\n' "$apex" "$(stat -c %s -- "$work/$apex.img")"
    done
    exit
fi

for tree in "$2" "$3" "$4" "$5"; do
    [ -d "$tree" ] || fail 'an extracted directory is missing'
done
system=$(realpath -e -- "$2")
vendor=$(realpath -e -- "$3")
runtime=$(realpath -e -- "$4")
i18n=$(realpath -e -- "$5")
check_trees
write_config

if [ "$mode" = link ]; then
    link_check
    if [ "$trial_name" = radio ]; then
        link_check /vendor/bin/tzdaemon /vendor/bin/tzts_daemon /vendor/bin/vaultkeeperd
    fi
    exit
fi
if [ "$mode" = probe-camera-services ]; then
    install -m 0400 "$6" "$work/android-selinux.so"
    camera_probe_services
    exit
fi
if [ "$mode" = probe-private-init ]; then
    install -m 0400 "$6" "$work/android-selinux.so"
    write_init_trial
    init_check init
    exit
fi

qemu=$(command -v qemu-aarch64-static) || fail 'qemu-aarch64-static is missing'
: > "$work/trace"
: > "$work/kmsg"
if [ "$mode" = probe-init ]; then
    rc=0
    sandbox probe --ro-bind "$qemu" /qemu --bind "$work/trace" /trace --bind "$work/kmsg" /dev/kmsg \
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
sandbox probe --dev-bind "$work/binderfs/binder" /dev/binder \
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

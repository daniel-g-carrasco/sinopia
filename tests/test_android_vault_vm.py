"""Run ARM64 trials with RAM-only fixtures. No host devices or attached disks."""

import os
from pathlib import Path
import re
import shutil
import runpy
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
KIT = runpy.run_path(str(ROOT / "modem/android-identity-kit.py"))
WORK = KIT["WORK"]
ARM = WORK / "s10fe-boot-userdata/vm-arm64"
IMAGE = "localhost/s10fe-userdata-vm"
RUNTIME = WORK / "s10fe-radio-android/runtime"
SYSTEM = RUNTIME.parent / "system-a/system"

# Use Bionic's own property area on an empty tmpfs. Model the predecessor
# and the local RIL listener. No Android boot properties are set.
READY = r"""
extern int __system_property_area_init(void);
extern int __system_property_add(const char *, unsigned, const char *, unsigned);
extern void _exit(int);
extern int socket(int, int, int);
extern int bind(int, const void *, unsigned);
extern int listen(int, int);
extern unsigned sleep(unsigned);
extern long write(int, const void *, unsigned long);

void _start(void) {
    static const char name[] = "vendor.tzts_daemon";
    __system_property_area_init();
    if (__system_property_add(name, sizeof(name)-1, "Ready", 5))
        _exit(1);

    // Empty local listener for the stock client. No RIL data or replies.
    static const struct { unsigned short family; char path[108]; } addr =
        {1, "\0VND_Multiclient"};
    int fd = socket(1, 1, 0);
    if (fd < 0 || bind(fd, &addr, 2 + sizeof("VND_Multiclient")) || listen(fd, 1))
        _exit(2);
    write(1, "ready\n", 6);
    sleep(150);
    _exit(0);
}
"""

# This program exists only in the transient initramfs. Never run on the host.
VM_START = r"""#!/bin/sh
set -eu
export PATH=/bin
mount -t proc proc /proc
mount -t devtmpfs devtmpfs /dev
"""

ANDROID_START = VM_START + r"""echo 'system:x:1000:1000::/:/bin/sh' >/etc/passwd
echo 'system:x:1000:' >/etc/group
mkdir -p /dev/block /dev/socket/vaultkeeper
ulimit -c 0
test ! -e /dev/tzdev
test ! -e /dev/block/steady
"""

READY_START = r"""echo 'VM property'
mkdir -p /dev/__properties__
/bin/busybox cp /info /dev/__properties__/property_info
/system/bin/ready > /listener &
listener=$!
for i in 1 2 3 4 5; do
    if grep -q ready /listener 2>/dev/null; then break; fi
    sleep 1
done
grep -q ready /listener
"""

INIT = ANDROID_START + r"""echo 'VM audit'
if SINOPIA_TEE_APPROVED=boot-audit sh /modem/android-root.sh boot-audit; then exit 1; fi
run() {
    timeout 30 strace -u system -f -o /trace -yy -e trace=openat,ioctl,read,write,connect,listen \
        /vendor/bin/vaultkeeperd >/log 2>&1 || echo "exit=$?"
    grep -E '/dev/block/steady|/dev/tz|socket/vaultkeeper|listen\(' /trace || :
}
echo 'VM waiting'
run
""" + READY_START + r"""echo 'VM missing'
run
echo 'VM regular'
: >/dev/block/steady
run
test ! -s /dev/block/steady
echo 'VM cass'
timeout 50 strace -f -u system -yy -o /calls -e trace=openat,connect,clock_nanosleep,nanosleep \
    /vendor/bin/cass >/out 2>&1 || echo "cass exit=$?"
grep -E 'VND_Multiclient|umts_cass|vaultkeeper|exited|/dev/block|/dev/tz' /calls || :
echo "one-second sleeps=$(grep -c 'nanosleep.*tv_sec=1,' /calls)"
kill "$listener"
echo 'VM done'
poweroff -f
"""


def put(root, path, source):
    dest = root / path
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(source, dest)


def libraries(root, todo, paths, links=None):
    seen = set()
    while todo:
        target = root / todo.pop()
        dyn = subprocess.check_output(["readelf", "-d", target], text=True)
        for name in re.findall(r"NEEDED.*\[(.*?)\]", dyn):
            if name in ("ld-android.so", "ld-linux-aarch64.so.1"):
                continue
            for dest, lib in paths:
                if dest == "vendor/lib64" and (not (links / name).is_symlink() or
                                               target.parent == root / "system/lib64"):
                    continue
                if (lib / name).is_file():
                    if (dest, name) in seen:
                        break
                    seen.add((dest, name))
                    put(root, Path(dest) / name, lib / name)
                    todo.append(Path(dest) / name)
                    break
            else:
                raise FileNotFoundError(name)


def base(root, linux):
    for name in ("bin/busybox", "lib/ld-musl-aarch64.so.1"):
        put(root, name, ARM / "staging" / name)
    for name in "sh mount mkdir grep sleep timeout poweroff wc uname id dirname awk".split():
        (root / "bin" / name).symlink_to("busybox")
    for name in ("dev", "proc", "tmp", "etc"):
        (root / name).mkdir()
    put(root, "lib/ld-linux-aarch64.so.1", linux / "usr/lib/ld-linux-aarch64.so.1")


def linux_tools(root, linux, *names):
    for tool in names:
        put(root, "bin/" + tool, linux / "usr/bin" / tool)
        libraries(root, ["bin/" + tool], [("lib64", linux / "usr/lib64")])


def build(root, linux, vendor):
    base(root, linux)
    linux_tools(root, linux, "strace")
    for script in ("android-root.sh", "android-tee-host.sh"):
        put(root, "modem/" + script, ROOT / "modem" / script)
    put(root, "apex/com.android.runtime/bin/linker64", RUNTIME / "bin/linker64")
    (root / "system/bin").mkdir(parents=True)
    (root / "system/bin/linker64").symlink_to("/apex/com.android.runtime/bin/linker64")
    subprocess.run(["sh", "-ec", 'vendor=$2; work=$3; script=$1; '
                    'set -- --library; . "$script"; write_config',
                    "sh", ROOT / "modem/android-root.sh", vendor, root.parent], check=True)
    links = root.parent / "vendor-libs"
    for name in ("vaultkeeperd", "cass"):
        put(root, "vendor/bin/" + name, vendor / "bin" / name)
    libraries(root, ["vendor/bin/vaultkeeperd", "vendor/bin/cass"], [
        ("apex/com.android.runtime/lib64/bionic", RUNTIME / "lib64/bionic"),
        ("vendor/lib64", vendor / "lib64"), ("system/lib64", SYSTEM / "lib64")], links)
    put(root, "linkerconfig/ld.config.txt", root.parent / "ld.config.txt")
    (root / "trial").mkdir()
    (root / "linkerconfig/ld.config.txt").chmod(0o444)
    links.chmod(0o755)
    links.rename(root / "trial/vendor-libs")
    subprocess.run(["sh", "-ec", '. "$1"; vendor=$2; tee_vault_hash | sha256sum --status -c -',
                    "sh", ROOT / "modem/android-tee-host.sh", root / "vendor"], check=True)
    (root / "info").write_bytes(KIT["property_info"]())
    subprocess.run([KIT["ARM_CLANG"], "--target=aarch64-linux-android35", "-fuse-ld=lld",
                    "-nostdlib", "-fno-stack-protector", "-fPIE", "-pie", "-x", "c", "-",
                    "-x", "none", RUNTIME / "lib64/bionic/libc.so", "-o", root / "system/bin/ready"],
                   input=READY, text=True, check=True)
    (root / "init").write_text(INIT)
    (root / "init").chmod(0o755)


def trial_kit(root, variable, builder):
    kit = root / "kit"
    if source := os.environ.get(variable):
        shutil.copytree(source, kit)
    else:
        KIT[builder](kit)
    subprocess.run(["sha256sum", "--strict", "--status", "-c", "SHA256SUMS"], cwd=kit, check=True)


def single_script(root, linux, variable, builder):
    base(root, linux)
    trial_kit(root, variable, builder)
    files = {str(f.relative_to(root / "kit")) for f in (root / "kit").rglob("*") if f.is_file()}
    if files != {"SHA256SUMS", "modem/android-root.sh"}:
        raise ValueError("unexpected audit kit files")


def gps_only(root, linux, vendor):
    single_script(root, linux, "S10FE_GPS_KIT_DIR", "build_gps")
    (root / "bin/cat").symlink_to("busybox")
    linux_tools(root, linux, "strace", "stat", "findmnt", "sha256sum", "readlink")
    apex = "com.samsung.android.gnss.lsi.santa.signed.apex"
    put(root, "image/" + apex, vendor / "apex" / apex)
    # No real sysfs. The unmodified reader sees RAM files and dummy device metadata.
    (root / "init").write_text(VM_START + r"""
probe=/kit/modem/android-root.sh
if sh "$probe" radio; then exit 1; fi
if sh "$probe" gps-audit extra; then exit 1; fi
mkdir -p /vendor /sys/module/gnss_mbox /sys/module/gnssif /sys/module/exynos_s2mpu /sys/class/misc/gnss_ipc
mount -t tmpfs tmpfs /vendor
mkdir /vendor/apex
busybox cp /image/* /vendor/apex/
mount -o remount,ro /vendor
drivers=/sys/bus/platform/drivers
devices=/sys/devices/platform
bind_driver() {
    mkdir -p "$drivers/$1" "$devices/$2"
    busybox ln -s "$devices/$2" "$drivers/$1/$2"
    busybox ln -s "$drivers/$1" "$devices/$2/driver"
}
bind_driver gnss_interface renamed
bind_driver gnss_mailbox mailbox
mkdir "$devices/cpif"
gnss=$devices/renamed/gnss_status
cpstate=$devices/cpif/modem_state
echo OFFLINE >"$cpstate"
echo OFFLINE >"$gnss"
busybox mknod /dev/gnss_ipc c 10 238
echo 10:238 >/sys/class/misc/gnss_ipc/dev
strace -f -qq -o /calls -e trace=open,openat,openat2,execve,connect sh "$probe" gps-audit
if grep -E 'open(at|at2)?\(.*"/dev/(gnss|umts|block|tz)|execve\(.*gpsd_K45|connect\(' /calls; then exit 1; fi
echo 'VM passive'
reject() {
    rc=0
    sh "$probe" gps-audit || rc=$?
    test "$rc" = 1
}
echo ONLINE >"$cpstate"
echo FAULT >"$gnss"
reject
echo PRIVATE >"$gnss"
echo PRIVATE >"$cpstate"
echo 10:239 >/sys/class/misc/gnss_ipc/dev
reject
bind_driver gnss_interface second
busybox mv /sys/module/exynos_s2mpu /sys/absent
mount -o remount,rw /vendor
reject
echo 'VM done'
poweroff -f
""")
    (root / "init").chmod(0o755)


def boot_only(root, linux, vendor):
    single_script(root, linux, "S10FE_BOOT_KIT_DIR", "build_boot")
    (root / "init").write_text(VM_START + r"""
probe=/kit/modem/android-root.sh
if sh "$probe" boot-audit; then exit 1; fi
export SINOPIA_TEE_APPROVED=boot-audit
for other in identity-audit tee-vault radio; do
    if sh "$probe" "$other"; then exit 1; fi
done
sh "$probe" boot-audit
echo 'VM done'
poweroff -f
""")
    (root / "init").chmod(0o755)


def private_guest(root, linux, vendor, variable, builder, *tools):
    base(root, linux)
    trial_kit(root, variable, builder)
    put(root, "vendor/build.prop", vendor / "build.prop")
    linux_tools(root, linux, "unshare", "bwrap", *tools)


def integrity(root, linux, vendor):
    private_guest(root, linux, vendor, "S10FE_INTEGRITY_KIT_DIR", "build_integrity", "strace", "sha256sum")
    put(root, "vendor/bin/vaultkeeperd", vendor / "bin/vaultkeeperd")
    for line in (root / "kit/runtime/vendor.sha256").read_text().splitlines():
        name = line.split()[1]
        put(root, "vendor/lib64/" + name, vendor / "lib64" / name)
    (root / "init").write_text(VM_START + r"""
probe=/kit/modem/android-root.sh
if sh "$probe" integrity-audit; then exit 1; fi
export SINOPIA_TEE_APPROVED=integrity-audit
if sh "$probe" vault-dry-run; then exit 1; fi
# This VM has no FIVE. Missing evidence is a failure after successful mapping.
rc=0
strace -f -qq -o /calls -e trace=execve,openat,connect,clock_nanosleep,exit_group \
    sh "$probe" integrity-audit || rc=$?
echo "VM result $rc"
test "$(grep -c 'execve("/vendor/bin/vaultkeeperd"' /calls)" -eq 1
if grep -E 'openat.*"/dev/(block|tz|binder|umts)|openat.*"/vendor/tee/' /calls >/dev/null; then exit 1; fi
grep -q 'exit_group(-1)' /calls
if grep -E 'connect.*(AF_INET|vaultkeeper|tzdev)' /calls >/dev/null; then exit 1; fi
grep -q '"integrity".*ENOENT' /calls
echo "VM observed missing FIVE"
if sh "$probe" integrity-audit; then exit 1; fi
echo wrong >/vendor/lib64/libteecl.so
if sh "$probe" integrity-audit; then exit 1; fi
echo 'VM done'
poweroff -f
""")
    (root / "init").chmod(0o755)


def dry_run(root, linux, vendor):
    private_guest(root, linux, vendor, "S10FE_DRY_KIT_DIR", "build_dry_run", "strace", "sha256sum")
    put(root, "vendor/bin/vaultkeeperd", vendor / "bin/vaultkeeperd")
    (root / "init").write_text(VM_START + r"""
probe=/kit/modem/android-root.sh
export SINOPIA_TEE_APPROVED=vault-dry-run
if sh "$probe" tee-vault; then exit 1; fi
if SINOPIA_TEE_APPROVED=identity-audit sh "$probe" vault-dry-run; then exit 1; fi
rc=0
strace -f -qq -o /calls -e trace=execve,openat,exit_group \
    sh "$probe" vault-dry-run || rc=$?
echo "VM result $rc"
test "$(grep -c 'execve("/vendor/bin/vaultkeeperd"' /calls)" -eq 1
if grep -E 'openat.*"/dev/(block|tz|binder|umts)|openat.*"/vendor/tee/' /calls >/dev/null; then exit 1; fi
if [ "$rc" = 0 ]; then grep -q 'exit_group(27)' /calls; fi
echo 'VM negative checks'
echo wrong > /vendor/bin/vaultkeeperd
if sh "$probe" vault-dry-run; then exit 1; fi
echo wrong > /kit/runtime/version
if sh "$probe" vault-dry-run; then exit 1; fi
echo 'VM done'
poweroff -f
""")
    (root / "init").chmod(0o755)


def inventory(root, linux, vendor):
    private_guest(root, linux, vendor, "S10FE_IDENTITY_KIT_DIR", "build")
    (root / "init").write_text(VM_START + """export SINOPIA_TEE_APPROVED=identity-audit
probe=/kit/modem/android-root.sh
if [ -e /proc/bootconfig ]; then
    echo "VM config keys=$(grep -c '^androidboot[.]' /proc/bootconfig)"
fi
if grep -q 'androidboot[.]' /proc/cmdline; then echo 'VM cmdline keys'; fi
SINOPIA_TEE_APPROVED=boot-audit sh "$probe" boot-audit || echo 'VM audit failed'

if SINOPIA_TEE_APPROVED=boot-audit sh "$probe" identity-audit; then exit 1; fi
sh "$probe" identity-audit || echo failed
echo 'VM mismatch'
echo ro.vendor.build.version.incremental=other > /vendor/build.prop
if sh "$probe" identity-audit; then echo unexpected; fi
echo 'VM done'
poweroff -f
""")
    (root / "init").chmod(0o755)


def synthetic_disk(root, name, sectors):
    # Regular files in the transient initramfs only. No host loop devices.
    disk = root / name
    with disk.open("xb") as out:
        out.truncate(6 * 1024 * 1024)
    subprocess.run(["sfdisk", "--no-reread", "--no-tell-kernel", "--quiet", disk],
                   input=f"label: gpt\nstart=2048, size={sectors}, name=steady\n"
                         "start=8192, size=2048, name=standin\n", text=True, check=True)


def loop_fixture(root):
    module, = (ARM / "kernel/usr/lib/modules").glob("*/kernel/drivers/block/loop.ko.zst")
    with (root / "loop.ko").open("xb") as f:
        subprocess.run(["zstd", "-dc", module], stdout=f, check=True)
    (root / "sys").mkdir()
    synthetic_disk(root, "regular", 4096)


LOOPS = r"""
mount -t sysfs sysfs /sys
/bin/busybox insmod /loop.ko max_loop=2 max_part=4
/bin/busybox losetup -P /dev/loop0 /regular
test -b /dev/loop0p1
test -b /dev/loop0p2
mark_second() {
    printf Z | /bin/busybox dd of=/dev/loop0p1 bs=1 seek=921599 conv=notrunc 2>/dev/null
}
"""


def reader(root, linux, vendor):
    base(root, linux)
    loop_fixture(root)
    linux_tools(root, linux, "strace")
    synthetic_disk(root, "short", 1799)
    trial_kit(root, "S10FE_COMPARE_KIT_DIR", "build_compare")
    (root / "init").write_text(VM_START + LOOPS + r"""
/bin/busybox losetup -P /dev/loop1 /short
mkdir -p /dev/by-name
try_read() {
    /bin/busybox ln -sf "/dev/$1" /dev/by-name/steady
    rc=0
    out=$(SINOPIA_STEADY_APPROVED="$2" strace -f -qq -o /reads -e trace=pread64 \
        -e raw=pread64 /kit/vk-compare) || rc=$?
    echo "case $3 $rc $out"
    awk '/pread64[(]/ {print "range", $(NF-3), $(NF-2), $NF}' /reads
}
copy_before() {
    /bin/busybox dd if="/dev/$1" of=/before bs=4096 2>/dev/null
}
unchanged() {
    /bin/busybox cmp /before "/dev/$1"
}
copy_before loop0p1
try_read loop0p1 identity-audit refused
try_read loop0p2 vk-compare label
try_read loop0p1 vk-compare equal
unchanged loop0p1
# Only the last byte of the second 512-byte copy differs.
mark_second
copy_before loop0p1
try_read loop0p1 vk-compare mismatch
unchanged loop0p1
copy_before loop1p1
try_read loop1p1 vk-compare short
unchanged loop1p1
echo 'VM done'
poweroff -f
""")
    (root / "init").chmod(0o755)


def preparation(root, linux, vendor):
    build(root, linux, vendor)
    loop_fixture(root)
    put(root, "observer", ROOT / "tests/vault-observer.awk")
    KIT["compile_arm"](ROOT / "tests/vault-sequence.c", root / "sequence", "-static", "-s")
    (root / "init").write_text(ANDROID_START + LOOPS + READY_START + r"""
# The system user sees only a synthetic partition. Start with unequal copies.
# Keep the rest of the disk out of the service path.
test ! -e /dev/block/steady
/bin/busybox ln -s /dev/loop0p1 /dev/block/steady
/bin/busybox chown 1000:1000 /dev/loop0p1
mark_second
# Observe the parent queue after partition remapping. Never enable the
# events unfiltered. Reject an unknown layout or lost records.
mkdir /tracing
mount -t tracefs tracefs /tracing
echo 0 >/tracing/tracing_on
echo mono >/tracing/trace_clock
echo >/tracing/trace
read -r start </sys/class/block/loop0p1/start
read -r size </sys/class/block/loop0p1/size
IFS=: read -r major minor </sys/class/block/loop0/dev
dev=$((major * 1048576 + minor))
for event in block_rq_issue block_rq_complete; do
    dir=/tracing/events/block/$event
    echo "dev == $dev && sector >= $start && sector < $((start+size)) && nr_sector > 0 && rwbs ~ \"*W*\"" >"$dir/filter"
    echo 1 >"$dir/enable"
done
echo 1 >/tracing/tracing_on
echo 'VM stock'
rc=0
strace -u system -f -qq -ttt -T -o /trace -yy -e trace=openat,ioctl,lseek,read,write \
    -e raw=read,write /vendor/bin/vaultkeeperd >/log 2>&1 &
watch=$!
# Read the actual daemon, not the tracer. Sample while it retries.
for attempt in 1 2 3 4 5; do
    sleep 1
    for task in /proc/[0-9]*; do
        if grep -qx vaultkeeperd "$task/comm" 2>/dev/null; then
            awk '/^State:/ && $2 ~ /^[A-Z]$/ {print "daemon state", $2}' "$task/status" || :
        fi
    done
done
wait "$watch" || rc=$?
echo "exit=$rc"
# Show only offsets, sizes, return codes and directions on the test partition.
# No data buffers, pointer values, logs or unrelated paths leave RAM.
awk '
{
    duration = $NF
    sub(/ <[0-9.]+>$/, "")
}
/openat\(.*"\/dev\/block\/steady"/ {
    name = ($0 ~ /O_RDONLY/ ? "read" : "write")
    print "open", name, ($0 ~ /O_SYNC/ ? "sync" : "ordinary")
    next
}
/BLKGETSIZE64/ && /loop0p1/ { print "size", $NF; next }
/lseek\(/ && /loop0p1/ { print "offset", $NF; transfer[$1] = 1; next }
transfer[$1] && / (read|write)[(]/ {
    if (/ write[(]/ && duration ~ /^<[0-9.]+>$/ && $2 ~ /^[0-9.]+$/)
        print "write entry", $2, "duration", duration
    print "bytes", $NF
    delete transfer[$1]
    next
}
/openat\(.*"\/dev\/tz/ { print "tee unavailable" }
' /trace
/bin/busybox dd if=/dev/loop0p1 of=/first bs=512 count=1 skip=1798 2>/dev/null
/bin/busybox dd if=/dev/loop0p1 of=/second bs=512 count=1 skip=1799 2>/dev/null
/bin/busybox cmp /first /second
/bin/busybox dd if=/dev/zero of=/zero bs=512 count=1 2>/dev/null
if /bin/busybox cmp -s /first /zero; then exit 1; fi
echo 'VM repaired'
/sequence 3<>/dev/loop0p1 4<>/dev/loop0p2 5</dev/loop0p1 6>/proof
echo 0 >/tracing/tracing_on
# The one writer has exited, all its successful operations were
# synchronous and individually read back. Only now seal and drain.
for run in 1 2 3 4 5 6 7; do
    awk -v run="$run" '$1=="begin" {on=($2==run)} on {print}' /proof >/one
    echo "$run sealed" >>/one
    echo "$run drained" >>/one
    echo "observer $run $(awk -f /observer /one)"
    if [ "$run" = 5 ]; then /bin/busybox cp /one /normal; fi
done
# Delete each record in turn, including terminal and barrier evidence.
for n in $(/bin/busybox seq 1 "$(wc -l </normal)"); do
    awk -v n="$n" 'NR!=n' /normal >/missing
    test "$(awk -f /observer /missing)" = hold
done
grep -q '6 deadline' /proof
echo "observer omissions $n"
replay() {
    awk "$2" /normal >/changed
    echo "replay $1 $(awk -f /observer /changed)"
}
replay duplicate '1; NR==3 {print}'
replay cross-session 'NR==3 {$1=6} 1'
replay numeric-alias 'NR==3 {$1="5.0"} 1'
replay no-attribution 'NR==3 {$3="unknown"} 1'
replay gap '1; NR==8 {print "5 gap"}'
replay missing-terminal '$2!="success"'
replay late-attempt '1; END {print "5 5 model-reserve start"}'
replay wrong-copy 'NR==8 {$3="disk-reserve"} 1'
replay timeout '1; NR==3 {print "5 deadline"}'
replay timeout-partial 'NR<=3; NR==3 {print "5 deadline"}'
replay failed-return 'NR==3 {$4="error"} 1'
replay driver-only '$4!="ta-ok"'
replay retry 'NR==2 {print; print "5 1 model-reserve rejected"} NF==4 {$2=$2+1} 1'
replay unconfirmed-retry 'NR==2 {print} NF==4 {$2=$2+1} 1'
replay same-attempt 'NR==2 {print; print "5 1 model-reserve rejected"} 1'
replay no-drain '$2!="drained"'
replay second-sequence '1; END {while ((getline line <"/normal")>0) print line}'
# Keep only time, relative range and outcome. Verify the collection
# filter independently and reject all unexpected records.
awk -v dev="$major,$minor" -v start="$start" -v size="$size" '
/entries-in-buffer/ {
    split($3, counts, "/")
    if (counts[1] != counts[2]) exit 1
    total = counts[1]
}
/^#/ || !NF { next }
{
    split($0, parts, /: block_rq_/)
    n = split(parts[1], prefix, " ")
    stamp = prefix[n]
    split(parts[2], fields, " ")
    if (stamp !~ /^[0-9]+[.][0-9]+$/ || fields[2]!=dev || fields[3]!~/W/) exit 1
    if (fields[1]=="issue:") phase="issue"
    else if (fields[1]=="complete:" && $NF=="[0]") phase="complete"
    else exit 1
    for (i=1; i<=NF && $i!="+"; i++) {}
    sector = $(i-1)
    count = $(i+1)
    if (i>=NF || sector<start || count<=0 || sector+count>start+size) exit 1
    print "block", stamp, phase, sector-start, count
    seen++
}
END { if (!total || total!=seen) exit 1 }
' /tracing/trace
echo 'VM done'
poweroff -f
""")


def guest(linux, vendor, prepare=build, extra="", bootconfig=None):
    with tempfile.TemporaryDirectory(prefix="sinopia-vault-vm-") as temp:
        root = Path(temp) / "tree"
        prepare(root, linux, vendor)
        archive = root.parent / "initrd"
        with archive.open("xb") as out:
            subprocess.run(["cpio", "--quiet", "-o", "-H", "newc", "--owner=0:0"], cwd=root,
                           input="".join(str(p.relative_to(root)) + "\n" for p in root.rglob("*")),
                           text=True, stdout=out, check=True)
        if bootconfig is not None:
            config = root.parent / "config"
            config.write_text("".join(f'androidboot.{key} = "{value}"\n'
                                      for key, value in bootconfig.items()))
            subprocess.run(["bootconfig", "-a", config, archive], check=True, stdout=subprocess.PIPE)
            extra += " bootconfig"
        # No timer may kill the writer. The stock process exits on its own
        # after the failed TEE sessions. The VM owns only disposable RAM.
        writer = prepare is preparation
        watchdog = [] if writer else ["timeout", "210"]
        return subprocess.check_output([
            "podman", "run", "--rm", "--pull=never", "--network=none", "--read-only",
            "--security-opt", "label=disable", "-v", f"{archive}:/ram:ro",
            "-v", f"{ARM}/Image:/kernel:ro", IMAGE, *watchdog,
            "qemu-system-aarch64", "-nodefaults", "-display", "none", "-serial", "stdio",
            "-machine", "virt", "-cpu", "max", "-smp", "2", "-m", "768", "-no-reboot",
            "-kernel", "/kernel", "-initrd", "/ram",
            "-append", "console=ttyAMA0 rdinit=/init panic=1 quiet" + extra],
            text=True, timeout=None if writer else 240).replace("\r", "")


@unittest.skipUnless(os.environ.get("S10FE_VK_VM_SYSROOT"), "requires local ARM64 VM inputs")
class VaultVM(unittest.TestCase):
    def test_writable_preparation(self):
        log = guest(Path(os.environ["S10FE_VK_VM_SYSROOT"]),
                    WORK / "s10fe-firmware-AYH3/super/vendor", preparation)
        self.assertIn("VM done", log)
        stock, sequence = log.split("VM repaired")
        self.assertIn("exit=255", stock)
        self.assertRegex(stock, r"daemon state [A-Z]")
        self.assertRegex(stock, r"write entry [0-9.]+ duration <[0-9.]+>")
        # One stock repair and two Linux writes per successful model run.
        # Both copies share a 4 KiB page. No stand-in requests may appear.
        requests = [line.split()[1:] for line in sequence.splitlines() if line.startswith("block ")]
        self.assertEqual(len(requests), 2 * (1 + 6 * 2))
        for begin, end in zip(requests[::2], requests[1::2]):
            self.assertEqual(begin[1:], ["issue", "1792", "8"])
            self.assertEqual(end[1:], ["complete", *begin[2:]])
            self.assertLessEqual(float(begin[0]), float(end[0]))
        self.assertEqual(stock.count("open write"), 1)
        self.assertIn("open write sync", stock)
        self.assertEqual(stock.count("open read"), 40)
        self.assertEqual(stock.count("tee unavailable"), 10)
        self.assertEqual(stock.count("size 0"), 41)
        self.assertEqual(stock.count("offset 920576"), 21)
        self.assertEqual(stock.count("offset 921088"), 20)
        self.assertEqual(stock.count("bytes 0x200"), 21)
        self.assertEqual(stock.count("bytes 0x100"), 20)
        self.assertEqual(re.findall(r"^observer ([1-7]) (.*)$", sequence, re.M),
                         [(str(n), "close-success" if n < 7 else "close-failure")
                          for n in range(1, 8)])
        self.assertIn("observer omissions 16", sequence)
        results = dict(re.findall(r"^replay (\S+) (.*)$", sequence, re.M))
        self.assertEqual(len(results), 17)
        for scenario, result in results.items():
            expected = "close-success" if scenario in ("timeout", "retry") else "hold"
            self.assertEqual(result, expected, scenario)
        self.assertIn("before-start stopped 0", sequence)
        self.assertIn("incomplete 2 no-retry", sequence)
        self.assertEqual(sequence.count("complete 4 idle"), 6)
        trials = sequence.split("trial ")[1:]
        self.assertEqual(len(trials), 8)
        names = ["model-reserve", "model-primary", "disk-primary", "disk-reserve"]
        for stop, trial in enumerate(trials):
            count = 0 if not stop else 2 if stop == 7 else 4
            self.assertEqual([line for line in trial.splitlines() if " ack " in line], [
                f"{name} {i} ack pending={int(stop <= i or stop == 6)}"
                for i, name in enumerate(names[:count], 1)])

    def test_compare_on_gpt(self):
        log = guest(Path(os.environ["S10FE_VK_VM_SYSROOT"]), None, reader)
        self.assertIn("VM done", log)
        self.assertEqual([line for line in log.splitlines() if line.startswith("case ")], [
            "case refused 2 error", "case label 2 error", "case equal 0 agree",
            "case mismatch 1 differ", "case short 2 error"])
        for i, case in enumerate(log.split("case ")[1:]):
            expected = [] if i < 2 else ["range 0x200, 0xe0c00) 0x200",
                                          "range 0x200, 0xe0e00) " + ("0" if i == 4 else "0x200")]
            self.assertEqual([line for line in case.splitlines() if line.startswith("range ")], expected)

    def check_identity(self, log):
        self.assertNotIn("PRIVATE", log)
        self.assertNotIn("VM audit failed", log)
        self.assertIn("VM done", log)
        success, mismatch = log.split("VM mismatch")
        self.assertIn("boot-audit complete, review required", success)
        self.assertIn("select only this audit", success)
        self.assertIn("identity-audit system credentials verified, boot inputs and build match", success)
        self.assertNotIn("failed", success)
        self.assertIn("identity-audit: build mismatch", mismatch)
        self.assertNotIn("unexpected", mismatch)
        self.assertNotIn("system credentials verified", mismatch)
        return success

    def test_identity(self):
        fixture = runpy.run_path(str(ROOT / "tests/test_android_tee_trial.py"))["Trial"].boot
        log = guest(Path(os.environ["S10FE_VK_VM_SYSROOT"]),
                    WORK / "s10fe-firmware-AYH3/super/vendor", inventory,
                    " " + fixture + " androidboot.em.did=PRIVATEABCDE")
        self.check_identity(log)

    def test_gps_audit(self):
        log = guest(Path(os.environ["S10FE_VK_VM_SYSROOT"]),
                    WORK / "s10fe-firmware-AYH3/super/vendor", gps_only)
        self.assertIn("VM done", log)
        self.assertNotIn("PRIVATE", log)
        self.assertIn("gnss_ipc match\nsanta AYH3\nswap off\nGNSS OFFLINE\nCP OFFLINE\nVM passive", log)
        self.assertIn("GNSS FAULT\nCP ONLINE", log)
        self.assertIn("GNSS UNKNOWN\nCP UNKNOWN", log)
        self.assertIn("gnss_ipc mismatch-or-unreadable", log)
        self.assertIn("GNSS UNBOUND", log)
        self.assertIn("exynos_s2mpu missing", log)
        self.assertIn("santa unconfirmed", log)

    def test_integrity(self):
        log = guest(Path(os.environ["S10FE_VK_VM_SYSROOT"]),
                    WORK / "s10fe-firmware-AYH3/super/vendor", integrity)
        self.assertIn("VM done", log)
        self.assertIn("VM result 1", log)
        self.assertIn("VM observed missing FIVE", log)
        self.assertEqual(log.count("integrity-audit: unavailable"), 2)
        self.assertIn("integrity-audit: unavailable", log)

    def test_vault_dry_run(self):
        for did, status in (("PRIVATEABCDE", "0x0"), ("PRIVATEABCDEFGHI", "0x0"),
                            ("PRIVATEABCDE", "0x1")):
            config = self.ayh3_config()
            config.update({"em.did": did, "em.status": status})
            log = guest(Path(os.environ["S10FE_VK_VM_SYSROOT"]),
                        WORK / "s10fe-firmware-AYH3/super/vendor", dry_run, bootconfig=config)
            self.assertIn("VM done", log)
            self.assertNotIn("PRIVATE", log)
            run, failed = log.split("VM negative checks")
            self.assertIn("kit mismatch", failed)
            self.assertIn("system credentials or execution failed", failed)
            self.assertNotIn("first VK read requested", failed)
            if status == "0x0":
                self.assertIn("VM result 0", run)
                self.assertIn("EM and build verified in vaultkeeperd", run)
                self.assertEqual(run.count("first VK read requested"), 1)
            else:
                self.assertIn("VM result 1", run)
                self.assertIn("first read or input checks not confirmed", run)

    def test_boot_only(self):
        config = self.ayh3_config()
        config.update({"rp": "4", "svb.ver": "SVB1.0", "kg": "0x5", "kg.bit": "0"})
        log = guest(Path(os.environ["S10FE_VK_VM_SYSROOT"]), None, boot_only, bootconfig=config)
        self.assertIn("VM done", log)
        self.assertEqual(log.count("boot-audit complete"), 1)
        for line in ("kg bootconfig 5-Error", "kg.bit bootconfig zero", "rp bootconfig equal",
                     "svb.ver bootconfig not-comparable"):
            self.assertIn(line, log.splitlines())
        for private in ("PRIVATE", "SVB1.0", "0x5"):
            self.assertNotIn(private, log)

    @staticmethod
    def ayh3_config():
        # Only the reported layout is reproduced. All fields are synthetic.
        config = {
            "em.did": "PRIVATEABCDE", "em.status": "0x0", "verifiedbootstate": "orange",
            "warranty_bit": "1", "hdm_status": "PRIVATE&000", "kg": "0x2", "kg.ap": "PRIVATE",
            "kg.bit": "1", "rp": "1", "svb.ver": "PRIVATE", "ucs_mode": "0", "hmac_mismatch": "0",
            "wb.hs": "PRIVATE", "wb.snapQB": "PRIVATE", "slot_suffix": "_a",
        }
        config.update((key, "PRIVATE") for key in ("em.cid", "em.model", "em.rdx_dump",
                                                  "bootloader", "asb", "force_normal_boot"))
        config.update((f"unused{i}", "PRIVATE") for i in range(62 - len(config)))
        return config

    def test_identity_ayh3_bootconfig(self):
        config = self.ayh3_config()
        log = guest(Path(os.environ["S10FE_VK_VM_SYSROOT"]),
                    WORK / "s10fe-firmware-AYH3/super/vendor", inventory, bootconfig=config)
        success = self.check_identity(log)
        self.assertNotIn("0x0", log)
        self.assertNotIn("VM cmdline keys", log)
        self.assertIn("VM config keys=62", log)
        for row in ("em.did bootconfig length-ok", "em.status bootconfig zero",
                    "flash.locked - missing", "verifiedbootstate bootconfig orange",
                    "vbmeta.device_state - missing", "warranty_bit bootconfig one",
                    "hdm_status bootconfig cpm-bit-clear", "kg.ap bootconfig present",
                    "wb.snapQB bootconfig present"):
            self.assertIn(row, success.splitlines())

    def test_identity_missing_inputs(self):
        log = guest(Path(os.environ["S10FE_VK_VM_SYSROOT"]),
                    WORK / "s10fe-firmware-AYH3/super/vendor", inventory)
        self.assertIn("VM done", log)
        self.assertIn("identity-audit: incomplete or ambiguous input", log)
        self.assertNotIn("system credentials verified", log)

    def test_native_preparation(self):
        log = guest(Path(os.environ["S10FE_VK_VM_SYSROOT"]),
                    WORK / "s10fe-firmware-AYH3/super/vendor")
        self.assertIn("VM done", log)
        audit, tail = log.split("VM waiting\n")
        self.assertIn("em.did - missing", audit)
        self.assertIn("boot inputs incomplete", audit)
        waiting, tail = tail.split("VM missing\n")
        missing, tail = tail.split("VM regular\n")
        regular, cass = tail.split("VM cass\n")
        for stage in (waiting, missing, regular):
            self.assertIn("exit=255", stage)
            self.assertNotRegex(stage, r"/dev/tz|socket/vaultkeeper|listen\(")
        self.assertNotIn("/dev/block", waiting)
        opening = '"/dev/block/steady", O_RDONLY|O_SYNC) = '
        self.assertEqual(missing.count(opening + "-1 ENOENT"), 10)
        self.assertEqual(missing.count("/dev/block/steady"), 10)
        self.assertEqual(regular.count(opening), 10)
        self.assertEqual(len(re.findall(r"BLKGETSIZE64, .* = -1 ENOTTY", regular)), 10)
        self.assertNotRegex(regular, r"(?:read|write)\(.*</dev/block/steady>|O_RDWR|O_WRONLY")
        self.assertRegex(cass, r'connect\(.*"VND_Multiclient".*\) = 0')
        self.assertIn("one-second sleeps=30", cass)
        self.assertIn("exited with 0", cass)
        self.assertNotRegex(cass, "cass exit=|umts_cass|vaultkeeper|/dev/tz|/dev/block")

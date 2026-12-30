#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Repeat the native test in a disposable x86-64 VM if host Binder policy blocks it.
# Usage: telephony/test-vm.sh NATIVE-BUILD-OUTPUT
set -eu
umask 077
[ "$#" -eq 1 ] && [ "$(uname -m)" = x86_64 ]
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
output=$(CDPATH='' cd -- "$1" && pwd)
kernel=${S10FE_BINDER_TEST_KERNEL:-/usr/lib/modules/$(uname -r)/vmlinuz}
qemu_image=${S10FE_BINDER_TEST_VM_IMAGE:-localhost/s10fe-userdata-vm:latest}
busybox=docker.io/library/busybox@sha256:a46257e06c82ad85242d0d38077d0a52d9896389ca60a1a59d3463db586e5fa4
[ -r "$kernel" ]
scratch=$(mktemp -d /tmp/sinopia-binder-vm.XXXXXXXX)
trap 'rm -rf -- "$scratch"' EXIT
trap 'exit 1' HUP INT TERM
root=$scratch/root
mkdir -p "$root/bin" "$root/proc" "$root/dev" "$root/tmp" "$root/check"
cp -- "$output/binder-probe" "$output/binder-fixture" "$here/test.sh" "$root/check/"
nice -n 19 ionice -c3 podman run --rm --network none "$busybox" cat /bin/busybox > "$root/bin/busybox"
chmod +x "$root/bin/busybox"
for cmd in sh dirname id mount umount readlink unshare mktemp mkdir rm seq grep sleep cat poweroff; do
    ln -s busybox "$root/bin/$cmd"
done
# The test binaries and BusyBox run against the same libraries as on the host.
ldd "$root/bin/busybox" "$root/check/binder-probe" "$root/check/binder-fixture" |
    awk '$2 == "=>" && $3 ~ /^\// { print $3 } $1 ~ /^\// && $1 !~ /:$/ { print $1 }' |
    sort -u > "$scratch/libs"
while read -r lib; do
    install -D -m 0755 "$lib" "$root$lib"
done < "$scratch/libs"
cat > "$root/init" <<'INIT'
#!/bin/sh
export PATH=/bin
mount -t proc proc /proc
mount -t devtmpfs devtmpfs /dev
if sh /check/test.sh /check; then
    echo 'Binder VM checks passed'
else
    echo 'Binder VM checks failed'
fi
poweroff -f
INIT
chmod +x "$root/init"
(
    cd "$root"
    find . -print0 | cpio --quiet --null -o -H newc | gzip -n > "$scratch/initrd.gz"
)
set -- -accel tcg,thread=single -cpu max
if [ -r /dev/kvm ] && [ -w /dev/kvm ]; then
    set -- --device /dev/kvm "$qemu_image" qemu-system-x86_64 -accel kvm -cpu host
else
    set -- "$qemu_image" qemu-system-x86_64 "$@"
fi
nice -n 19 ionice -c3 timeout 180 podman run --rm --network none --security-opt label=disable \
    -v "$kernel:/vm-kernel:ro" -v "$scratch/initrd.gz:/initrd.gz:ro" "$@" \
    -kernel /vm-kernel -initrd /initrd.gz -m 512 -smp 1 -nodefaults -display none -serial stdio \
    -monitor none -nic none -no-reboot -append 'console=ttyS0 quiet rdinit=/init selinux=0 panic=-1' \
    > "$scratch/serial" 2>&1 || { cat "$scratch/serial"; exit 1; }
tr -d '\r' < "$scratch/serial" > "$scratch/result"
cat "$scratch/result"
grep -qx 'Binder VM checks passed' "$scratch/result"

#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Boot a disposable copy of the archive as systemd PID 1 on the host kernel.
# Usage: image/check-boot.sh /path/to/build.XXXXXXXX/rootfs.tar.zst
set -eu
export LC_ALL=C

if [ "$(id -u)" -eq 0 ]; then
    echo 'Run the boot check with rootless Podman.' >&2
    exit 2
fi
archive=$(realpath "${1:?pass the path to rootfs.tar.zst}")
[ -f "$archive" ]
run=$(mktemp -d "$(dirname "$archive")/boot.XXXXXXXX")
mkdir "$run/root"
printf 'Boot report: %s\n' "$run"
name=sinopia-${run##*.}
trap 'nice -n 19 ionice -c3 podman rm -f "$name" >/dev/null 2>&1 || :' EXIT
podman_low() {
    nice -n 19 ionice -c3 podman "$@"
}

podman_low unshare tar --zstd --numeric-owner --xattrs --xattrs-include='*' --acls \
    -xf "$archive" -C "$run/root"
# systemd starts its executor from an O_CLOEXEC file descriptor. On a
# non-native host, binfmt must pass the open executable to QEMU.
handler=/proc/sys/fs/binfmt_misc/qemu-aarch64
setup='exec "$@"'
set --
if [ "$(uname -m)" != aarch64 ] && [ -r "$handler" ] && ! grep -Eq '^flags: .*O' "$handler"; then
    emulator=$(sed -n 's/^interpreter //p' "$handler")
    offset=$(sed -n 's/^offset //p' "$handler")
    magic=$(sed -n 's/^magic //p' "$handler" | sed 's/../\\x&/g')
    mask=$(sed -n 's/^mask //p' "$handler" | sed 's/../\\x&/g')
    # awk reads the length in column three of each mapping.
    # shellcheck disable=SC2016
    uids=$(podman_low unshare awk '{ total += $3 } END { print total }' /proc/self/uid_map)
    # shellcheck disable=SC2016
    gids=$(podman_low unshare awk '{ total += $3 } END { print total }' /proc/self/gid_map)
    set -- --uidmap "0:0:$uids" --gidmap "0:0:$gids" \
        -v "$emulator:/mnt/sinopia-qemu-aarch64:ro" \
        -e "S10FE_BINFMT_RULE=:sinopia-arm64:M:$offset:$magic:$mask:/mnt/sinopia-qemu-aarch64:OF"
    # The explicit maps create a new user namespace. Use its initially empty
    # handler table so the host registration stays in the parent namespace.
    # Expansion belongs to the shell inside the container.
    # shellcheck disable=SC2016
    setup='
        handlers=/run/sinopia-binfmt
        mkdir "$handlers"
        mount -t binfmt_misc binfmt_misc "$handlers"
        [ -f "$handlers/register" ]
        [ -f "$handlers/status" ]
        for entry in "$handlers"/*; do
            case ${entry##*/} in register|status) ;; *) exit 1 ;; esac
        done
        printf "%s\n" "$S10FE_BINFMT_RULE" > "$handlers/register"
        unset S10FE_BINFMT_RULE
        exec "$@"
    '
fi

podman_low run --name "$name" --detach --tty --timeout 300 --arch arm64 --systemd=always \
    --network none --cap-add SYS_ADMIN --cap-add NET_ADMIN --ulimit core=0:0 \
    --hostname sinopia-check --env TERM=dumb --security-opt label=disable \
    --security-opt mask=/sys/bus/usb:/sys/class/bluetooth:/sys/class/ieee80211:/sys/class/drm:/sys/class/sensors:/sys/bus/iio:/sys/devices/virtual/sec \
    "$@" --rootfs "$run/root" /bin/sh -euc "$setup" sh /sbin/init --unit=multi-user.target

check() {
    timeout 10 nice -n 19 ionice -c3 podman exec "$name" "$@"
}

booted=no
for _ in $(seq 1 36); do
    if check systemctl is-active --quiet multi-user.target 2>/dev/null; then
        booted=yes
        break
    fi
    if [ "$(podman_low inspect --format '{{.State.Running}}' "$name")" != true ]; then
        break
    fi
    sleep 5
done
if [ "$booted" = yes ]; then
    timeout 55 nice -n 19 ionice -c3 podman exec "$name" systemctl is-system-running --wait > "$run/state.txt" || :
    podman_low logs "$name" > "$run/console.log" 2>&1
    {
        check uname -m -r
        check systemctl is-active multi-user.target
        cat "$run/state.txt"
        check rpm -q gnome-shell gdm systemd Mesa gstreamer flatpak transactional-update snapper
        check flatpak remotes --system
        check flatpak list --system
    } > "$run/status.txt"
    check systemctl --failed --plain --no-legend --no-pager > "$run/failed-units.txt"
    while read -r unit _; do
        [ -n "$unit" ] || continue
        check systemctl status --no-pager --full "$unit" || :
        check journalctl -b --no-pager -u "$unit" || :
    done < "$run/failed-units.txt" > "$run/failed-details.txt"
    check systemctl list-units --all --plain --no-legend --no-pager 'sinopia-*' > "$run/sinopia-units.txt"
    check journalctl -b --no-pager -u 'sinopia-*' > "$run/sinopia-details.txt" || :
    cat "$run/status.txt" "$run/failed-units.txt" "$run/sinopia-units.txt"
else
    podman_low logs "$name" > "$run/console.log" 2>&1
    check systemctl list-jobs --no-pager > "$run/jobs.txt" 2>&1 || :
    podman_low logs --tail 40 "$name" >&2
    exit 1
fi

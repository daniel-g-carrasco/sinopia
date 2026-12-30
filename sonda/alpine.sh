#!/system/bin/sh
# The Alpine Linux system of the probe. It lives on the memory card when
# "card-install" has put it there, else it is unpacked into memory from the
# archive made by rootfs.sh. The probe's own first program stays process 1,
# in the first mount namespace; the system runs in a second one, where it
# is the root. A program entered with chroot is refused user namespaces by
# the kernel, and with them Flatpak, Podman and every other sandbox.
#
#   alpine.sh start [card|memory]
#                          mounts the system (default: unpacked into memory),
#                          makes its namespace with /proc, /sys, /dev and
#                          Android's partitions, starts the USB network with its
#                          address service, the SSH server and, if asked
#                          for, the Wi-Fi ("wifi join") and the graphical
#                          session ("desktop enable")
#   alpine.sh run <cmd>    runs a command inside it
#   alpine.sh shell        a login shell inside it
#   alpine.sh card-install ERASES the memory card and copies the running
#                          system onto it: the next "start card" finds it
#   alpine.sh leave [mode] closes the system and restarts the tablet: into
#                          the probe again, or "download", "recovery",
#                          "poweroff" (see reboot-to.c)

export PATH=/system/bin
# shellcheck source=sonda/common.sh
. /sonda/common.sh

ALPINE=/alpine
NAMESPACE=/sonda/alpine.ns      # the mount namespace of the system, kept by a bind
NAMESPACE_HOLD_S=2              # life of the process that makes it
ARCHIVE=/sonda/rootfs.tar.gz
SHARED="proc sys dev vendor vendor_dlkm system_dlkm"
VOLATILE="run tmp"              # emptied at every start, also on the card
ALPINE_PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
# Scripts of the probe that run inside the system, each with the files of
# the directory of the same name, if there is one: copied in at every
# start, so that a system on the card follows the boot image.
TOOLS="desktop wifi"
TOOLS_DIR=usr/local/bin
TOOLS_DATA_DIR=usr/local/share
DESKTOP_REPORT=/sonda/desktop.txt
WIFI_LINK_REPORT=/sonda/wifi-link.txt
CARD=mmcblk0                    # the microSD slot
CARD_PART=${CARD}p1
CARD_LABEL=s10fe-root
CARD_FIRST_SECTOR=2048          # 1 MiB, the usual alignment
CARD_MARK=etc/sonda-card        # written when card-install has finished
CARD_WAIT_S=5
CARD_MNT=/mnt/sonda-card
COPY_MNT=/mnt/sonda-copy
KILL_WAIT_S=2

run_in() {
    # Entering the namespace also makes its root, the system, ours.
    nsenter --mount=$NAMESPACE -- /usr/bin/env -i PATH=$ALPINE_PATH HOME=/root TERM="${TERM:-vt100}" "$@"
}

mounted() {
    grep -q " $ALPINE " /proc/mounts
}

mount_memory() {
    mount -t tmpfs -o mode=0755 tmpfs $ALPINE || return
    if ! tar -xzf $ARCHIVE -C $ALPINE; then
        umount $ALPINE
        return 1
    fi
}

check_card() {
    waited=0
    while [ ! -e /sys/block/$CARD/$CARD_PART ] && [ $waited -lt $CARD_WAIT_S ]; do
        sleep 1
        waited=$((waited + 1))
    done
    [ -e /sys/block/$CARD/$CARD_PART ] || { echo "alpine: no card"; return 1; }
    make_nodes
    # The stock ramdisk has no link named blkid to toybox.
    signature=$(toybox blkid /dev/$CARD_PART)
    case $signature in
        *"LABEL=\"$CARD_LABEL\""*) ;;
        *) echo "alpine: the card is not ours"; return 1 ;;
    esac
}

check_card_root() {
    [ -e "$1/$CARD_MARK" ] && return 0
    umount "$1"
    echo "alpine: the system on the card is not complete"
    return 1
}

mount_card() {
    check_card || return
    # The tablet is often turned off without closing the system.
    e2fsck -p /dev/$CARD_PART
    echo "alpine: card check rc=$?"
    mount -t ext4 -o noatime /dev/$CARD_PART $ALPINE || return
    check_card_root "$ALPINE"
}

mount_card_ro() {
    check_card || return
    mkdir -p "$1" && mount -t ext4 -o ro,noload "/dev/$CARD_PART" "$1" || return
    check_card_root "$1"
}

start_tools() {
    # Each "boot" does nothing unless the user asked for it: "wifi join",
    # "desktop enable". With a session on the screen the tablet is in use:
    # no automatic return. Without one, the test pattern.
    run_in /$TOOLS_DIR/wifi boot > $WIFI_LINK_REPORT 2>&1 &
    if run_in /$TOOLS_DIR/desktop boot > $DESKTOP_REPORT 2>&1; then
        touch $STAY_FILE
    else
        test_pattern
    fi
}

new_namespace() {
    # A namespace lives as long as a process or a mount of its file: the
    # first process only tells its number and waits to be bound.
    : > $NAMESPACE
    unshare -m sh -c "echo \$\$; exec sleep $NAMESPACE_HOLD_S" | {
        read -r pid && mount -o bind /proc/"$pid"/ns/mnt $NAMESPACE
    } || return
    # Still with the probe's tree as root: see "inside".
    nsenter --mount=$NAMESPACE -- sh "$0" inside
}

inside() {
    # In the new namespace: what the system shares with the probe, then the
    # system moved over the root, the way an initramfs leaves its place.
    for dir in $SHARED; do
        mkdir -p $ALPINE/"$dir"
        mount -o bind /"$dir" $ALPINE/"$dir"
    done
    # A bind of /sys alone does not include its mounted pstore.
    if grep -q " $PSTORE_DIR pstore " /proc/mounts; then
        mount -o bind "$PSTORE_DIR" "$ALPINE$PSTORE_DIR" || echo "alpine: cannot share pstore"
    fi
    if [ -e "$FULL_MODULES_READY" ]; then
        mkdir -p "$ALPINE$KERNEL_MODULES_DIR" && bind_full_modules "$ALPINE" || return 1
    fi
    # Terminals and shared memory for the programs of the system.
    mkdir -p /dev/pts /dev/shm
    mount -t devpts -o mode=0620,gid=5,ptmxmode=0666 devpts $ALPINE/dev/pts
    mount -t tmpfs -o mode=1777 tmpfs $ALPINE/dev/shm
    for dir in $VOLATILE; do
        mount -t tmpfs -o mode=1777 tmpfs $ALPINE/"$dir"
    done
    # The one hierarchy of control groups: Podman refuses to work without.
    mount -t cgroup2 cgroup2 $ALPINE/sys/fs/cgroup
    mount -o move $ALPINE /
    rc=$?
    echo "alpine: namespace $(readlink /proc/self/ns/mnt), move rc=$rc"
    return $rc
}

start() {
    mounted && { echo "alpine: already there"; return; }
    mkdir -p $ALPINE
    case ${1:-memory} in
        card) mount_card || return ;;
        memory) mount_memory || return ;;
        *) echo "alpine: start card or memory"; return 2 ;;
    esac
    for tool in $TOOLS; do
        cp /sonda/"$tool".sh $ALPINE/$TOOLS_DIR/"$tool"
        chmod 755 $ALPINE/$TOOLS_DIR/"$tool"
        [ -d /sonda/"$tool" ] || continue
        mkdir -p $ALPINE/$TOOLS_DATA_DIR/"$tool"
        cp /sonda/"$tool"/* $ALPINE/$TOOLS_DATA_DIR/"$tool"/
    done
    if ! new_namespace; then
        echo "alpine: no namespace"
        umount -l "$NAMESPACE"
        umount "$ALPINE"
        return 1
    fi
    # What an init does for the sandboxes: their mounts follow the system's.
    run_in mount --make-rshared /

    hostname "$(cat $ALPINE/etc/hostname)"
    # Nobody else turns the loopback interface on.
    ifconfig lo 127.0.0.1 up
    # shellcheck source=/dev/null
    . $ALPINE/etc/sonda-usb
    usb_rc=0
    ifconfig $USB_INTERFACE "$USB_ADDRESS" netmask "$USB_NETMASK" up || usb_rc=$?
    echo "alpine: $USB_INTERFACE $USB_ADDRESS rc=$usb_rc"
    mkdir -p $ALPINE/var/lib/udhcpd
    touch $ALPINE/var/lib/udhcpd/udhcpd.leases
    run_in udhcpd /etc/udhcpd.conf
    echo "alpine: udhcpd rc=$?"
    # -R: host keys made at the first connection; -s: no password logins.
    ssh_rc=0
    run_in dropbear -R -s || ssh_rc=$?
    echo "alpine: dropbear rc=$ssh_rc"
    if [ "$usb_rc" -eq 0 ] && [ "$ssh_rc" -eq 0 ]; then
        touch "$ALPINE_SSH_READY"
    fi
    if [ "${2:-}" != headless ]; then
        start_tools &
    fi
}

card_install() {
    [ -e /sys/block/$CARD ] || { echo "alpine: no card"; return 1; }
    mounted || { echo "alpine: no running system to copy"; return 1; }
    grep -q "^/dev/$CARD" /proc/mounts && { echo "alpine: the card is in use"; return 1; }
    make_nodes
    # A new partition table with one partition as large as the card, made
    # by the fdisk of the running system (the probe has none): o new table,
    # u sectors as unit, n p 1 new primary partition, w write.
    printf 'o\nu\nn\np\n1\n%s\n\nw\n' $CARD_FIRST_SECTOR | run_in fdisk /dev/$CARD
    echo "alpine: partition table rc=$?"
    sleep 2
    make_nodes
    mke2fs -t ext4 -F -L $CARD_LABEL /dev/$CARD_PART || return
    mkdir -p $CARD_MNT $COPY_MNT
    mount -t ext4 -o noatime /dev/$CARD_PART $CARD_MNT || return
    # A plain bind shows the system without what is mounted inside it.
    mount -o bind $ALPINE $COPY_MNT || return
    set --
    for dir in $VOLATILE; do
        set -- "$@" --exclude "./$dir/*"
    done
    set -o pipefail
    tar -C $COPY_MNT "$@" -cf - . | tar -C $CARD_MNT -xf -
    rc=$?
    echo "alpine: copy rc=$rc"
    [ $rc = 0 ] && : > $CARD_MNT/$CARD_MARK
    umount $COPY_MNT
    sync
    umount $CARD_MNT
    return $rc
}

signal_all() {
    # signal_all <signal>: to every process outside the probe's namespace,
    # which is that of process 1: the system and the sandboxes it has made.
    probe=$(readlink /proc/1/ns/mnt)
    for dir in /proc/[0-9]*; do
        # No answer for a process that has just ended.
        namespace=$(readlink "$dir"/ns/mnt 2> /dev/null) || continue
        [ "$namespace" = "$probe" ] || kill -"$1" "${dir##*/}"
    done
}

leave() {
    # Whoever asked may be one of the processes about to be stopped.
    trap '' HUP PIPE
    exec >> "$LOG" 2>&1
    log "leave: ${1:-restart}"
    if mounted; then
        signal_all TERM
        sleep $KILL_WAIT_S
        signal_all KILL
        sleep 1
        sync
        mount -o remount,ro $ALPINE
        log "leave: read only rc=$?"
    fi
    /sonda/reboot-to "$@"
}

case ${1:-} in
    start) start "${2:-}" "${3:-}" ;;
    resume) mounted && start_tools ;;
    run) shift; run_in "$@" ;;
    shell) run_in /bin/sh -l ;;
    card-install) card_install ;;
    inside) inside ;;
    mount-card-ro) mount_card_ro "$2" ;;
    leave) shift; leave "$@" ;;
    *) echo "usage: $0 start [card|memory] [headless] | resume | run <command> | shell | card-install | leave [mode]"; exit 2 ;;
esac

# Shared by the scripts of the probe: source it with ". /sonda/common.sh".
# shellcheck shell=sh
# shellcheck disable=SC2034 # Paths and settings are used by the sourcing scripts.

LOG=/sonda/log.txt
STAY_FILE=/sonda/stay           # while it exists the probe does not leave by itself
RETURN_AFTER_S=300              # else it goes back to download mode after this long
SCREEN=/sonda/screen.sh
USB_INTERFACE=usb0
ALPINE_SCRIPT=/sonda/alpine.sh
ALPINE_SSH_READY=/sonda/alpine-ssh-ready
USERDATA_SCRIPT=/sonda/userdata.sh
USERDATA_READY=/sonda/userdata-ready
USERDATA_ROOT=/mnt/sinopia-root
USERDATA_DEVICE=/dev/by-name/userdata
KERNEL_MODULES_DIR=/lib/modules
MODULE_SYSFS=/sys/module
FULL_MODULES_SCRIPT=/sonda/full-modules.sh
FULL_MODULES_BOOT=/sonda/full-modules
FULL_MODULES_MEDIA=/mnt/sonda-boot-modules
FULL_MODULES_TREE=/sonda/module-tree
FULL_MODULES_READY=/sonda/module-tree-ready
FULL_MODULES_DIR=boot-modules
FULL_MODULES_ARCHIVE=modules.tar.gz
FULL_KERNEL_NOTES=/sys/kernel/notes
FULL_NOTES_HASH=kernel-notes.sha256
FULL_BOOT_GRACE_S=30           # keep the mark through delayed driver probes
CACHE_MNT=/mnt/sonda-cache
CACHE_DIR=sonda
PSTORE_DIR=/sys/fs/pstore
# Process 1 handed over to another system: see init and handover.sh.
HANDOVER_REQUEST=/sonda/handover
HANDOVER_ROOT=/handover
HANDOVER_INIT=/sbin/init
HANDOVER_RETURN_S=900          # then the tablet restarts, unless the next file exists
HANDOVER_STAY=/sonda/handover-stay
HANDOVER_DONE=/sonda/handover-done  # the display belongs to the new system from here on
HANDOVER_POLL_S=5

log() {
    read -r uptime _ < /proc/uptime
    echo "sonda: [$uptime] $*" >> "$LOG"
    if [ -c /dev/kmsg ]; then
        echo "sonda: $*" > /dev/kmsg || :
    fi
}

run() {
    # Runs a command, logs its exit status and its output.
    "$@" >> "$LOG" 2>&1
    rc=$?
    log "rc=$rc: $*"
    return $rc
}

test_pattern() {
    # Colour bars on the panel until the automatic return: the sign that the
    # probe is alive when nothing else draws on the screen. Not after a hand
    # over: whoever holds the display keeps the new system's session out.
    [ -e $HANDOVER_DONE ] && { log "no test pattern: handed over"; return; }
    sh $SCREEN on "" $RETURN_AFTER_S > /sonda/screen-on.txt 2>&1 &
    log "test pattern started, pid $!"
}

loaded_modules() {
    n=0
    while read -r _; do n=$((n + 1)); done < /proc/modules
    echo $n
}

matches_sha256() (
    expected=$(cat "$2") && actual=$(sha256sum "$1") && [ "${actual%% *}" = "$expected" ]
)

module_mode() {
    if [ ! -e "$FULL_MODULES_BOOT" ]; then
        echo stock
    elif [ "$(cat "$FULL_MODULES_BOOT/release")" = "$1" ]; then
        if matches_sha256 "$FULL_KERNEL_NOTES" "$FULL_MODULES_BOOT/$FULL_NOTES_HASH"; then
            echo full
        else
            echo incompatible
        fi
    elif [ "$(cat "$FULL_MODULES_BOOT/stock-release")" = "$1" ]; then
        echo stock
    else
        echo incompatible
    fi
}

cache_mount() (
    target=${1:-$CACHE_MNT}
    [ -b /dev/by-name/cache ] || { log "cache: no partition node"; exit 1; }
    if ! mkdir -p "$target" || ! mount -t ext4 -o noatime /dev/by-name/cache "$target" 2>> "$LOG"; then
        log "cache: mount failed"
        exit 1
    fi
    mkdir -p "$target/$CACHE_DIR" || { umount "$target"; exit 1; }
)

cache_umount() (
    synced=0
    sync || synced=$?
    umount "${1:-$CACHE_MNT}" && [ "$synced" -eq 0 ]
)

arm_full_boot() (
    notes=$FULL_MODULES_BOOT/$FULL_NOTES_HASH
    if [ -e "$1" ]; then
        read -r previous < "$1" || exit 1
        expected=$(cat "$notes") || exit 1
        if [ "$previous" = "$expected" ]; then
            log "modules: the previous full boot was not confirmed"
            exit 1
        fi
    fi
    # Replace an older build's mark without a window with no mark.
    record=$(mktemp "$1.XXXXXXXX") || exit 1
    trap 'rm -f "$record"' EXIT
    cp "$notes" "$record" && mv -f "$record" "$1"
)

full_boot_guard() (
    # Confirmation can run in the background while main saves logs.
    target=$(mktemp -d "${LOG%/*}/.cache.XXXXXXXX") || exit 1
    trap 'rmdir "$target"' EXIT
    cache_mount "$target" || exit 1
    mark=$target/$CACHE_DIR/full-boot
    result=0
    case $1 in
        arm) arm_full_boot "$mark" || result=$? ;;
        clear) rm -f "$mark" || result=$? ;;
    esac
    cache_umount "$target" || exit 1
    exit "$result"
)

confirm_full_boot() {
    if full_boot_guard clear; then
        log "modules: full boot confirmed by $1"
    else
        log "modules: could not clear the full boot mark after $1 confirmation"
    fi
}

bind_full_modules() {
    [ -e "$FULL_MODULES_READY" ] || return 0
    if [ ! -d "$1$KERNEL_MODULES_DIR" ]; then
        log "modules: $1 has no $KERNEL_MODULES_DIR mount point"
        return 0
    fi
    mount -o bind "$FULL_MODULES_TREE$KERNEL_MODULES_DIR" "$1$KERNEL_MODULES_DIR"
}

# Device nodes from sysfs, for a kernel without devtmpfs (the stock one), and
# in every case the names of the partitions in /dev/by-name.
make_nodes() {
    made=0
    for kind in char block; do
        [ $kind = char ] && type=c || type=b
        for dir in /sys/dev/"$kind"/*; do
            [ -r "$dir/uevent" ] || continue
            name=
            part=
            while IFS='=' read -r key value; do
                case $key in
                    DEVNAME) name=$value ;;
                    PARTNAME) part=$value ;;
                esac
            done < "$dir/uevent"
            [ -n "$name" ] || continue
            if [ ! -e "/dev/$name" ]; then
                numbers=${dir##*/}
                case $name in
                    */*) mkdir -p "/dev/${name%/*}" ;;
                esac
                mknod "/dev/$name" "$type" "${numbers%%:*}" "${numbers##*:}" 2>> "$LOG" && made=$((made + 1))
            fi
            if [ -n "$part" ] && [ ! -e "/dev/by-name/$part" ]; then
                mkdir -p /dev/by-name
                ln -s "/dev/$name" "/dev/by-name/$part"
            fi
        done
    done
    [ $made = 0 ] || log "make_nodes: $made new nodes"
}

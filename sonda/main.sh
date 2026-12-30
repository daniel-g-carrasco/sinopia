#!/system/bin/sh
# Probe boot for the Galaxy Tab S10 FE (SM-X526B).
#
# Goal: reach a root shell on a USB serial port, leaving a trace of every step.
# Every step tolerates failure: a missing file or a failed command is logged
# and the script goes on.

export PATH=/system/bin
# shellcheck source=sonda/common.sh
. /sonda/common.sh

MODULES_LIST=$KERNEL_MODULES_DIR/modules.load
MODULES_MIN=200                 # fewer loaded modules than this means modprobe failed
UDC_DEFAULT=13200000.dwc3       # from the stock recovery init script
UDC_WAIT_S=15
WATCHDOG_PERIOD_S=5             # stock watchdogd: timeout 30 s, ping every 10 s
GADGET=/config/usb_gadget/g1
USB_VID=0x1d6b                  # Linux Foundation
USB_PID=0x0104                  # Multifunction Composite Gadget
SERIAL_TTY=ttyGS0
# Fixed addresses for the USB network: the computer sees the same interface
# at every boot. Locally administered, not taken from anybody.
USB_NET_HOST_MAC=02:53:31:30:46:01
USB_NET_DEV_MAC=02:53:31:30:46:02
BOOT_COUNT_FILE=/sonda/boot-count
DISK_WAIT_S=15
DISK=/sys/block/sda             # the UFS unit that holds the cache partition
RETURN_MODE=download
SUPER=/sonda/super.sh
SUPER_REPORT=/sonda/super.txt
WIFI_REPORT=/sonda/wifi.txt
ALPINE_REPORT=/sonda/alpine.txt
NODES_PERIOD_S=5
SCREEN_REPORT=/sonda/screen.txt
SCREEN_REPORT_MAX_S=20

load_modules() {
    log "modules before: $(loaded_modules)"
    run modprobe -d "$KERNEL_MODULES_DIR" --all="$MODULES_LIST"
    count=$(loaded_modules)
    log "modules after modprobe: $count"
    [ "$count" -ge $MODULES_MIN ] && return

    # Fallback without dependency information: insmod everything, several
    # times, until a pass loads nothing new.
    pass=0
    while [ $pass -lt 10 ]; do
        progress=0
        while read -r file; do
            name=${file%.ko}
            name=$(printf '%s' "$name" | tr '-' '_')
            [ -d "$MODULE_SYSFS/$name" ] && continue
            insmod "$KERNEL_MODULES_DIR/$file" 2> /dev/null && progress=1
        done < $MODULES_LIST
        [ $progress = 1 ] || break
        pass=$((pass + 1))
    done
    log "modules after insmod passes ($pass): $(loaded_modules)"
}

wait_for_disk() {
    # The storage driver finds its disks a moment after the module is loaded.
    waited=0
    while [ ! -e $DISK ] && [ $waited -lt $DISK_WAIT_S ]; do
        sleep 1
        waited=$((waited + 1))
    done
    [ -e $DISK ] && sleep 1
    log "disk: waited ${waited}s, present: $([ -e $DISK ] && echo yes || echo no)"
}

return_later() {
    # Without a host on the serial port nobody can tell the tablet to leave
    # the probe: after a while it goes back to download mode by itself.
    (
        sleep $RETURN_AFTER_S
        [ -e $STAY_FILE ] && exit 0
        log "return: no $STAY_FILE after ${RETURN_AFTER_S}s, rebooting to $RETURN_MODE"
        save_log 9-return
        sh "$ALPINE_SCRIPT" leave $RETURN_MODE
    ) &
    log "return: timer started, pid $!"
}

start_watchdog() {
    if [ -n "${watchdog_pid:-}" ] && kill -0 "$watchdog_pid" 2>/dev/null; then return 0; fi
    [ -c /dev/watchdog ] || { log "watchdog: no /dev/watchdog"; return 1; }
    (
        exec 9> /dev/watchdog || exit 1
        log "watchdog: feeding /dev/watchdog"
        while :; do
            printf . >&9 || exit 1
            sleep $WATCHDOG_PERIOD_S
        done
    ) &
    watchdog_pid=$!
}

start_usb() {
    run mount -t configfs none /config || return
    waited=0
    udc=
    while [ $waited -lt $UDC_WAIT_S ]; do
        for entry in /sys/class/udc/*; do
            [ -e "$entry" ] && udc=${entry##*/}
        done
        [ -n "$udc" ] && break
        sleep 1
        waited=$((waited + 1))
    done
    log "udc: '${udc}' after ${waited}s"
    [ -n "$udc" ] || udc=$UDC_DEFAULT

    mkdir -p $GADGET/strings/0x409 $GADGET/configs/c.1/strings/0x409 $GADGET/functions/acm.usb0 2>> "$LOG"
    echo $USB_VID > $GADGET/idVendor
    echo $USB_PID > $GADGET/idProduct
    echo s10fe-linux > $GADGET/strings/0x409/manufacturer
    echo "S10 FE probe" > $GADGET/strings/0x409/product
    echo sonda > $GADGET/strings/0x409/serialnumber
    echo serial > $GADGET/configs/c.1/strings/0x409/configuration
    run ln -s $GADGET/functions/acm.usb0 $GADGET/configs/c.1/acm.usb0
    # Second function: a network link for the Alpine system.
    if mkdir "$GADGET/functions/ncm.$USB_INTERFACE" 2>> "$LOG"; then
        echo $USB_NET_HOST_MAC > "$GADGET/functions/ncm.$USB_INTERFACE/host_addr"
        echo $USB_NET_DEV_MAC > "$GADGET/functions/ncm.$USB_INTERFACE/dev_addr"
        run ln -s "$GADGET/functions/ncm.$USB_INTERFACE" "$GADGET/configs/c.1/ncm.$USB_INTERFACE"
    fi
    echo "$udc" > $GADGET/UDC 2>> "$LOG"
    log "gadget: UDC write rc=$?"
}

serial_shell() {
    # A root shell on the USB serial port, restarted when it ends.
    (
        while :; do
            if [ ! -c /dev/$SERIAL_TTY ] && [ -r /sys/class/tty/$SERIAL_TTY/dev ]; then
                IFS=: read -r major minor < /sys/class/tty/$SERIAL_TTY/dev
                mknod /dev/$SERIAL_TTY c "$major" "$minor"
            fi
            if [ -c /dev/$SERIAL_TTY ]; then
                setsid sh -c "exec sh -i < /dev/$SERIAL_TTY > /dev/$SERIAL_TTY 2>&1"
            fi
            sleep 2
        done
    ) &
    log "serial shell loop started, pid $!"
}

screen_report() {
    # Read only: what the display driver exposes. Turning the screen on is
    # done by hand from the serial shell, with "$SCREEN on".
    timeout $SCREEN_REPORT_MAX_S sh $SCREEN report > $SCREEN_REPORT 2>&1
    log "screen report: rc=$?, $(wc -l < $SCREEN_REPORT) lines"
}

super_mount() {
    # Read only: maps and mounts Android's vendor and module partitions.
    sh $SUPER mount > $SUPER_REPORT 2>&1
    log "super mount: rc=$?"
    cat $SUPER_REPORT >> "$LOG"
}

guarded() {
    # guarded <name> <command...>: runs a step that could stop the kernel.
    # A mark on the cache partition outlives the step only if the step did
    # not come back; the next boot then skips it once, so that a step that
    # fails at every boot still leaves every other boot reachable.
    name=$1
    shift
    mark=$CACHE_MNT/$CACHE_DIR/guard-$name
    cache_mount || { log "guard $name: skipped, no place for the mark"; return 1; }
    if [ -e "$mark" ]; then
        rm "$mark"
        cache_umount
        log "guard $name: skipped, it did not come back at the previous boot"
        return 1
    fi
    : > "$mark"
    cache_umount
    "$@" >> "$LOG" 2>&1
    rc=$?
    cache_mount && rm -f "$mark" && cache_umount
    log "guard $name: rc=$rc"
    return $rc
}

nodes_loop() {
    # Devices keep appearing after their module is loaded; without a
    # hotplug daemon their nodes and names are made by looking again.
    (
        while :; do
            sleep $NODES_PERIOD_S
            make_nodes
        done
    ) &
    log "nodes loop started, pid $!"
}

alpine_start() {
    # alpine_start <card|memory> [headless]
    sh "$ALPINE_SCRIPT" start "$@" > $ALPINE_REPORT 2>&1
    rc=$?
    log "alpine start $1: rc=$rc"
    cat $ALPINE_REPORT >> "$LOG"
    return $rc
}

start_systems() (
    mode=normal
    keep=no
    if [ "$rescue" = yes ]; then
        log "userdata: rescue keys held"
        keep=yes
    else
        sh "$USERDATA_SCRIPT" prepare >> "$LOG" 2>&1
        case $? in
            0) mode=headless ;;
            2) log "userdata: no Sinopia file system" ;;
            *) log "userdata: cannot prepare a snapshot, keeping Alpine"; keep=yes ;;
        esac
    fi
    if [ "$keep" = yes ] && [ "$1" = stock ]; then
        touch "$STAY_FILE"
    fi
    guarded card alpine_start card "$mode" || guarded alpine alpine_start memory "$mode" || test_pattern
    if [ "$keep" = yes ] && [ -e "$ALPINE_SSH_READY" ]; then
        touch "$STAY_FILE"
    fi
)

wifi_report() {
    sh $SUPER wifi > $WIFI_REPORT 2>&1
    log "wifi report: rc=$?, $(wc -l < $WIFI_REPORT) lines"
}

cache_snapshot() {
    cache=$1
    previous=0
    [ ! -r "$cache/count" ] || read -r previous < "$cache/count"
    case $previous in '' | 0[0-9]* | *[!0-9]*) previous=0 ;; esac
    if [ -r "$BOOT_COUNT_FILE" ]; then
        read -r boot_count < "$BOOT_COUNT_FILE" || return 1
    else
        boot_count=$((previous + 1))
        while [ -e "$cache/boot-$boot_count" ]; do
            boot_count=$((boot_count + 1))
        done
        mkdir "$cache/boot-$boot_count" && printf '%s\n' "$boot_count" > "$BOOT_COUNT_FILE" || return 1
    fi
    out=$cache/boot-$boot_count/$2
    mkdir -p "$out" && dmesg > "$out/dmesg.txt" 2>&1 || return 1
    cat /proc/modules > "$out/modules.txt" && cat /proc/cmdline > "$out/cmdline.txt" || return 1
    [ ! -r /proc/bootconfig ] || cat /proc/bootconfig > "$out/bootconfig.txt" || return 1
    for report in $SCREEN_REPORT $SUPER_REPORT $WIFI_REPORT $ALPINE_REPORT; do
        [ ! -r "$report" ] || cp "$report" "$out/" || return 1
    done
    cp "$LOG" "$out/log.txt" || return 1
    [ "$boot_count" -gt "$previous" ] || return 0
    # These are records from an earlier kernel. Save them once per boot.
    if [ -r /proc/last_kmsg ]; then
        cat /proc/last_kmsg > "$out/last_kmsg.txt" || log "cache: could not read last_kmsg"
    fi
    for record in "$PSTORE_DIR"/*; do
        [ -f "$record" ] || continue
        mkdir -p "$out/pstore" && cp "$record" "$out/pstore/" || return 1
    done
    next=$(mktemp "$cache/.count.XXXXXXXX") || return 1
    if ! printf '%s\n' "$boot_count" > "$next" || ! mv -f "$next" "$cache/count"; then
        rm -f "$next"
        return 1
    fi
}

save_log() (
    # Use a private mount and serialize main with the automatic return process.
    umask 077
    lock=$BOOT_COUNT_FILE.lock
    tries=0
    until mkdir "$lock" 2>> "$LOG"; do
        tries=$((tries + 1))
        [ "$tries" -lt "$WATCHDOG_PERIOD_S" ] || { log "save_log $1: log lock unavailable"; exit 1; }
        sleep 1
    done
    trap 'rmdir "$lock"' EXIT
    target=$(mktemp -d "${LOG%/*}/.cache.XXXXXXXX") || exit 1
    status=0
    if cache_mount "$target"; then
        cache_snapshot "$target/$CACHE_DIR" "$1" 2>> "$LOG" || status=1
        cache_umount "$target" || status=1
    else
        status=1
    fi
    rmdir "$target" || status=1
    if [ "$status" -eq 0 ]; then
        log "save_log $1: boot $boot_count saved"
    else
        log "save_log $1: could not persist the snapshot"
    fi
    exit "$status"
)

prepare_pstore() {
    mkdir -p "$PSTORE_DIR" && run mount -t pstore -o ro pstore "$PSTORE_DIR"
}

main() {
    mkdir -p /sonda
    : >> "$LOG"
    [ -r /proc/uptime ] || mount -t proc proc /proc
    mount -t sysfs sysfs /sys
    log "start: $(cat /proc/version)"
    # The kernel's own /dev, if it has one: else see make_nodes.
    run mount -t devtmpfs devtmpfs /dev
    prepare_pstore

    return_later
    mode=$(module_mode "$(uname -r)")
    log "modules: mode $mode"
    early=0
    case $mode in
        stock) load_modules ;;
        full)
            run sh "$FULL_MODULES_SCRIPT" watchdog || early=$?
            make_nodes
            start_watchdog
            run sh "$FULL_MODULES_SCRIPT" early || early=$?
            ;;
        *) early=1 ;;
    esac
    wait_for_disk
    make_nodes
    rescue=no
    sh "$USERDATA_SCRIPT" rescue-key && rescue=yes
    start_watchdog
    if [ "$mode" = stock ]; then
        full_boot_guard clear || log "modules: could not clear the full boot mark in stock mode"
    fi
    save_log 1-modules
    start_usb
    serial_shell
    make_nodes
    save_log 2-usb
    [ "$mode" != stock ] || screen_report
    super_mount
    save_log 3-screen
    if [ "$mode" = stock ]; then
        guarded modules sh $SUPER modules
    else
        preference=normal
        [ "$rescue" != yes ] || preference=rescue
        if [ "$early" -ne 0 ] || ! run sh "$FULL_MODULES_SCRIPT" late "$preference"; then
            log "modules: full boot stopped; restore the previous BOOT_A to use stock modules"
            nodes_loop
            alpine_start memory headless
            save_log 4-modules
            return 1
        fi
        make_nodes
        screen_report
    fi
    nodes_loop
    save_log 4-modules
    guarded wifi wifi_report
    save_log 5-wifi
    start_systems "$mode"
    save_log 6-alpine
    if [ "$mode" = full ] && [ ! -e "$USERDATA_READY" ] && [ -e "$ALPINE_SSH_READY" ]; then
        sleep "$FULL_BOOT_GRACE_S"
        confirm_full_boot Alpine
    fi
    log "main done"
}

main

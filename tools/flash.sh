#!/bin/sh
# Hands-free flashing loop: from the running system (the probe, or Android) to download mode,
# one partition written with Heimdall, reboot, and a wait until the system just written answers.
# Usage: tools/flash.sh <INIT_BOOT_A|BOOT_A> <image> <log> [probe|android|download]
# The last argument says who must answer after the reboot: the probe (SSH over the USB cable, when
# nothing else is given), Android (adb), or real download mode for the timed mainline trial.
# Android needs the serial number in S10FE_ADB_SERIAL:
# adb never talks to a device it picked by itself.
# The log is never overwritten. No other partition is allowed.
set -eu

KEY=${S10FE_SSH_KEY:-$HOME/.config/s10fe-linux/sonda_ed25519}
# shellcheck source=sonda/usb-network.sh
. "$(dirname "$0")/../sonda/usb-network.sh"
HOST=root@$USB_ADDRESS
BOX=s10fe-heimdall
DOWNLOAD_PRODUCT='SAMSUNG USB'
DOWNLOAD_WAIT_S=90
PROBE_WAIT_S=240
ANDROID_WAIT_S=300
RETURN_WAIT_S=150
POLL_S=3

[ $# -eq 3 ] || [ $# -eq 4 ] || { sed -n '2,9p' "$0" >&2; exit 2; }
partition=$1
image=$2
log=$3
after=${4:-probe}
case $partition in
INIT_BOOT_A | BOOT_A) ;;
*) echo "partition not allowed: $partition" >&2; exit 2 ;;
esac
case $after in
probe | download) ;;
android) [ -n "${S10FE_ADB_SERIAL:-}" ] || { echo "S10FE_ADB_SERIAL is not set" >&2; exit 2; } ;;
*) echo "unknown system to wait for after reboot: $after" >&2; exit 2 ;;
esac
[ -f "$image" ] || { echo "no such image: $image" >&2; exit 2; }
[ ! -e "$log" ] || { echo "the log already exists: $log" >&2; exit 2; }

probe() {
    timeout 20 ssh -i "$KEY" -o IdentitiesOnly=yes -o UserKnownHostsFile=/dev/null \
        -o StrictHostKeyChecking=no -o LogLevel=ERROR -o ConnectTimeout=5 "$HOST" "$@"
}

android() {
    [ -n "${S10FE_ADB_SERIAL:-}" ] && timeout 20 adb -s "$S10FE_ADB_SERIAL" "$@"
}

android_started() {
    [ "$(android shell getprop sys.boot_completed)" = 1 ]
}

heimdall() {
    distrobox enter "$BOX" -- heimdall "$@"
}

# SEC_UPLOAD can share the download-mode USB IDs and pass Heimdall detect.
download_instance() {
    instance=
    for product in /sys/bus/usb/devices/*/product; do
        [ -r "$product" ] || continue
        IFS= read -r name < "$product" || continue
        case $name in
            "$DOWNLOAD_PRODUCT")
                [ -z "$instance" ] || return 1
                port=${product%/product}
                IFS= read -r bus < "$port/busnum" || return 1
                IFS= read -r device < "$port/devnum" || return 1
                instance=$bus:$device
                ;;
            SEC_UPLOAD) return 1 ;;
        esac
    done
    [ -n "$instance" ] || return 1
    printf '%s\n' "$instance"
}

download_ready() {
    current=$(download_instance) || return 1
    [ "$current" != "${1:-}" ] && heimdall detect
}

# wait_for <seconds> <command...>: tries again until the command succeeds
wait_for() {
    end=$(($(date +%s) + $1))
    shift
    until "$@" > /dev/null 2>&1; do
        [ "$(date +%s)" -lt "$end" ] || return 1
        sleep $POLL_S
    done
}

if ! download_ready > /dev/null 2>&1; then
    probe /usr/local/bin/desktop leave download > /dev/null 2>&1 ||
        android reboot download > /dev/null 2>&1 || true
    wait_for $DOWNLOAD_WAIT_S download_ready ||
        { echo "the tablet did not enter download mode" >&2; exit 1; }
fi

before=$(download_instance) || { echo 'real download mode no longer present' >&2; exit 1; }
{
    sha256sum "$image"
    heimdall flash "--$partition" "$image"
} > "$log" 2>&1 || { tail -5 "$log" >&2; exit 1; }
grep 'upload successful' "$log"

if [ "$after" = download ]; then
    wait_for $RETURN_WAIT_S download_ready "$before" ||
        { echo "real download mode did not return after $RETURN_WAIT_S seconds" >&2; exit 1; }
    printf '%s: download mode returned\n' "$DOWNLOAD_PRODUCT"
elif [ "$after" = android ]; then
    wait_for $ANDROID_WAIT_S android_started ||
        { echo "Android does not answer after $ANDROID_WAIT_S seconds" >&2; exit 1; }
    android shell cat /proc/version
else
    wait_for $PROBE_WAIT_S probe true ||
        { echo "the probe does not answer after $PROBE_WAIT_S seconds" >&2; exit 1; }
    probe cat /proc/version
fi

# SPDX-License-Identifier: GPL-3.0-or-later
# shellcheck shell=sh
# Metadata only. The builder supplies cp_status and swap_off.

gps_platform_device() {
    # Use the binding, not a guessed platform device name or a register dump.
    driver=/sys/bus/platform/drivers/$1
    found=
    for link in "$driver"/*/driver; do
        [ -L "$link" ] || continue
        [ "$(readlink -f "$link")" = "$driver" ] || return 1
        [ -z "$found" ] || return 1
        found=${link%/driver}
    done
    [ -n "$found" ] || return 1
    printf '%s\n' "$found"
}

gps_node() {
    # GNU stat prints the decimal device numbers in the same format as sysfs.
    node=/dev/gnss_ipc
    if [ ! -c "$node" ] || [ -L "$node" ]; then
        echo missing-or-wrong-type
    elif pair=$(stat -c '%Hr:%Lr' "$node") &&
         expected=$(timeout -k 1 2 cat /sys/class/misc/gnss_ipc/dev) &&
         [ "$pair" = "$expected" ] && [ "${pair%%:*}" = 10 ]; then
        echo match
    else
        echo mismatch-or-unreadable
    fi
}

gps_state() {
    device=$(gps_platform_device gnss_interface) || { echo UNBOUND; return; }
    state=$(timeout -k 1 2 cat "$device/gnss_status") || { echo UNREADABLE; return; }
    case $state in
        OFFLINE|FIRMWARE_DL|ONLINE|HOLD_RESET|FAULT) printf '%s\n' "$state" ;;
        *) echo UNKNOWN ;;
    esac
}

gps_apex() {
    file=/vendor/apex/com.samsung.android.gnss.lsi.santa.signed.apex
    options=$(timeout -k 1 2 findmnt -rn -M /vendor -o VFS-OPTIONS) || return 1
    case ,$options, in *,ro,*) ;; *) return 1 ;; esac
    [ -f "$file" ] && [ ! -L "$file" ] || return 1
    printf '%s  %s\n' 1fd1e4a73a7352b53208dd3453e6eba01cf627269aaff5be2033dc7005a36efd "$file" |
        timeout -k 1 5 sha256sum --strict --status -c -
}

gps_audit() {
    result=0
    for module in gnss_mbox gnssif exynos_s2mpu; do
        if [ -d "/sys/module/$module" ]; then
            echo "$module present"
        else
            echo "$module missing"
            result=1
        fi
    done
    if gps_platform_device gnss_mailbox >/dev/null; then
        echo 'mailbox bound'
    else
        echo 'mailbox missing-or-ambiguous'
        result=1
    fi
    node_status=$(gps_node)
    echo "gnss_ipc $node_status"
    [ "$node_status" = match ] || result=1
    if gps_apex; then
        echo 'santa AYH3'
    else
        echo 'santa unconfirmed'
        result=1
    fi
    if swap_off; then
        echo 'swap off'
    else
        echo 'swap active-or-unknown'
        result=1
    fi
    receiver=$(gps_state)
    modem=$(cp_status) || modem=UNKNOWN
    printf 'GNSS %s\nCP %s\n' "$receiver" "$modem"
    [ "$receiver" = OFFLINE ] && [ "$modem" = OFFLINE ] || result=1
    return "$result"
}

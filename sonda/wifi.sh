#!/bin/sh
# Wi-Fi of the probe. It runs inside the Alpine system, where alpine.sh
# copies it at every start as /usr/local/bin/wifi.
#
#   wifi scan      the networks in range
#   wifi join      reads "ssid=<name>" and "password=<passphrase>" lines from
#                  its input and remembers the network; only the derived key
#                  is kept, not the passphrase
#   wifi start     connects to the remembered network and asks for an address
#   wifi stop      disconnects
#   wifi status    link, address, route
#   wifi boot      what alpine.sh calls at boot: "start", if a network is
#                  remembered

INTERFACE=wlan0
CONFIG=/etc/wpa_supplicant/wpa_supplicant.conf
CONTROL=/run/wpa_supplicant
SUPPLICANT_PID=/run/wpa_supplicant.pid
DHCP_PID=/run/udhcpc.$INTERFACE.pid
LINK_WAIT_S=20

scan() {
    ifconfig $INTERFACE up
    iw dev $INTERFACE scan | awk '
        /^BSS/ { if (ssid != "") print signal, freq, ssid; ssid = "" }
        /freq:/ { freq = $2 }
        /signal:/ { signal = $2 }
        /SSID:/ { sub(/^[ \t]*SSID: /, ""); ssid = $0 }
        END { if (ssid != "") print signal, freq, ssid }' | sort -n
}

join() {
    ssid=
    password=
    while IFS= read -r line; do
        case $line in
            ssid=*) ssid=${line#ssid=} ;;
            password=*) password=${line#password=} ;;
        esac
    done
    [ -n "$ssid" ] && [ -n "$password" ] || { echo "wifi: ssid= and password= lines expected"; return 1; }
    mkdir -p ${CONFIG%/*}
    umask 077
    # wpa_passphrase also prints the passphrase, as a comment: left out.
    {
        echo "ctrl_interface=$CONTROL"
        printf '%s\n' "$password" | wpa_passphrase "$ssid" | grep -v '#psk='
    } > $CONFIG.new
    grep -q '^[[:space:]]*psk=' $CONFIG.new || { echo "wifi: the passphrase was refused (8 to 63 characters)"; rm $CONFIG.new; return 1; }
    mv $CONFIG.new $CONFIG
    echo "wifi: network remembered"
}

stop() {
    for file in $DHCP_PID $SUPPLICANT_PID; do
        [ -r $file ] && kill "$(cat $file)" 2> /dev/null
    done
    ifconfig $INTERFACE 0.0.0.0 2> /dev/null
}

start() {
    [ -r $CONFIG ] || { echo "wifi: no network remembered, see \"wifi join\""; return 1; }
    stop
    ifconfig $INTERFACE up || return
    wpa_supplicant -B -i $INTERFACE -c $CONFIG -P $SUPPLICANT_PID || return
    waited=0
    until iw dev $INTERFACE link | grep -q '^Connected'; do
        [ $waited -lt $LINK_WAIT_S ] || { echo "wifi: no link after ${LINK_WAIT_S}s"; return 1; }
        sleep 1
        waited=$((waited + 1))
    done
    echo "wifi: link after ${waited}s"
    # -b: keeps asking in the background if no answer comes at once.
    udhcpc -i $INTERFACE -b -p $DHCP_PID
}

status() {
    iw dev $INTERFACE link
    ifconfig $INTERFACE | grep 'inet '
    route -n
}

case ${1:-} in
    scan) scan ;;
    join) join ;;
    start | boot) start ;;
    stop) stop ;;
    status) status ;;
    *) echo "usage: $0 scan | join < file | start | stop | status | boot"; exit 2 ;;
esac

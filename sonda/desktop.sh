#!/bin/sh
# Graphical session of the probe: a compositor (sway) with a bar, a grid of
# the installed programs, a keyboard on the screen and a menu to turn the
# tablet off. It runs inside the Alpine system, where alpine.sh copies it at
# every start as /usr/local/bin/desktop, with the files of desktop/ in
# /usr/local/share/desktop.
#
#   desktop install [packages]   adds the graphical packages (and any other)
#                                through the proxy on the USB cable: see
#                                tools/http_proxy.py
#   desktop start [program]      starts udev and the session, with that
#                                program already open if one is given
#   desktop enable [program]     from the next boot the session starts by
#                                itself, with that program if one is given
#   desktop disable              no session at boot
#   desktop boot                 what alpine.sh calls at boot: "start", if
#                                enabled
#   desktop screen on|off|toggle backlight, touch and pen sensors; the
#                                power key toggles
#   desktop light up|down        backlight, one step; the volume keys, until
#                                there is sound to regulate
#   desktop leave [mode]         closes the system and restarts the tablet,
#                                or turns it off: see "alpine.sh leave"
#   desktop shot <file.png>      saves what the compositor shows

PROXY=http://127.0.0.1:3128
PACKAGES="eudev dbus sway swayidle waybar nwg-launchers wvkbd foot grim font-dejavu font-awesome
    hicolor-icon-theme adwaita-icon-theme librsvg tzdata"
DATA=/usr/local/share/desktop
RUNTIME_DIR=/run/user/0
SCALE=2                         # 1440x2304 on 147x235 mm: about 250 dpi
SWAY_CONFIG=/root/.config/sway/config
SWAY_LOG=/tmp/sway.log
START_S=6
BOOT_PROGRAM=/etc/sonda-desktop # one line: the program of the session at boot
# Neither the pen driver nor the touch driver declares the resolution of its
# axes: libinput then ignores the pen, and cannot tell where a finger is in
# millimetres. The panel is 147x235 mm: 14680x23488 units for the pen (100
# per mm), 1440x2304 for the touch (9.8 per mm; only whole numbers allowed).
PANEL_HWDB=/etc/udev/hwdb.d/60-s10fe-panel.hwdb
PEN_NAME=sec_e-pen
PEN_UNITS_PER_MM=100
TOUCH_NAME=sec_touchscreen
TOUCH_UNITS_PER_MM=10
# Pen and touch are one panel: in the same device group libinput ignores
# the touch under the hand that holds the pen (a rectangle beside the tip,
# measured in millimetres). After libinput's own rule (80), which gives
# each device a group of its own.
PANEL_RULES=/etc/udev/rules.d/81-s10fe-panel.rules
PANEL_GROUP=s10fe-panel
BACKLIGHT=/sys/class/backlight/panel
LIGHT_STEPS=10
LIGHT_MIN=5                     # in the driver's units: never a black screen
SCREEN_OFF=$RUNTIME_DIR/screen-off
SCREEN_BUSY=$RUNTIME_DIR/screen-busy

export XDG_RUNTIME_DIR=$RUNTIME_DIR
# The session calls this script by name; a login over SSH has a shorter path.
export PATH=/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

probe() {
    # probe <script> <arguments>: one of the probe's scripts, in the mount
    # namespace of process 1, where the probe's own tree is the root.
    script=$1
    shift
    nsenter -t 1 -m /system/bin/sh /sonda/$script.sh "$@"
}

install() {
    http_proxy=$PROXY https_proxy=$PROXY apk add $PACKAGES "$@"
}

start_udev() {
    # With real udev the touch screen is tagged as such; libudev-zero takes
    # it for a touchpad.
    pidof udevd > /dev/null && return
    mkdir -p /run/udev ${PANEL_HWDB%/*} ${PANEL_RULES%/*}
    # Axes: 00 and 01 are X and Y, 35 and 36 the same for each finger. An
    # empty line ends a record.
    {
        printf 'evdev:name:%s:*\n EVDEV_ABS_00=::%s\n EVDEV_ABS_01=::%s\n\n' \
            $PEN_NAME $PEN_UNITS_PER_MM $PEN_UNITS_PER_MM
        printf 'evdev:name:%s:*\n EVDEV_ABS_00=::%s\n EVDEV_ABS_01=::%s\n EVDEV_ABS_35=::%s\n EVDEV_ABS_36=::%s\n' \
            $TOUCH_NAME $TOUCH_UNITS_PER_MM $TOUCH_UNITS_PER_MM $TOUCH_UNITS_PER_MM $TOUCH_UNITS_PER_MM
    } > $PANEL_HWDB
    for name in $PEN_NAME $TOUCH_NAME; do
        echo "KERNEL==\"event*\", ATTRS{name}==\"$name\", ENV{LIBINPUT_DEVICE_GROUP}=\"$PANEL_GROUP\""
    done > $PANEL_RULES
    udevadm hwdb --update
    udevd --daemon
    udevadm trigger --action=add
    udevadm settle --timeout=20
}

start() {
    start_udev
    mkdir -p $RUNTIME_DIR ${SWAY_CONFIG%/*}
    chmod 700 $RUNTIME_DIR
    {
        echo "include $DATA/sway.conf"
        echo "output * scale $SCALE"
        [ $# = 0 ] || echo "exec $*"
    } > $SWAY_CONFIG
    pkill -x sway
    # Only one program at a time can hold the display.
    probe screen stop
    # A session ended with the screen off left the backlight at zero.
    [ -e $SCREEN_OFF ] && cat $SCREEN_OFF > $BACKLIGHT/brightness
    rm -rf $SCREEN_OFF $SCREEN_BUSY
    # The bar wants a message bus for the session, and the bus an identity
    # for the machine.
    dbus-uuidgen --ensure=/etc/machine-id
    # No virtual terminals in this kernel: libseat opens the devices itself.
    # No usable graphics processor: the compositor draws in software.
    LIBSEAT_BACKEND=noop WLR_RENDERER=pixman WLR_RENDERER_ALLOW_SOFTWARE=1 \
        setsid dbus-run-session sway -d > $SWAY_LOG 2>&1 &
    sleep $START_S
    pidof sway > /dev/null || { echo "desktop: the compositor did not stay up, see $SWAY_LOG"; return 1; }
    # The mode set has reset the panel controller and with it the touch.
    probe screen input on
}

boot() {
    [ -r $BOOT_PROGRAM ] || { echo "desktop: not enabled"; return 1; }
    read -r program < $BOOT_PROGRAM
    start $program
}

screen() {
    # Off means backlight, touch and pen off. The panel itself stays powered:
    # the display driver turns it off when asked (DPMS), but then refuses to
    # turn it on again more often than not.
    # One change at a time: turning on takes a few seconds and the key may
    # be pressed again meanwhile.
    mkdir $SCREEN_BUSY 2> /dev/null || return
    want=$1
    if [ "$want" = toggle ]; then
        [ -e $SCREEN_OFF ] && want=on || want=off
    fi
    if [ $want = off ] && [ ! -e $SCREEN_OFF ]; then
        cat $BACKLIGHT/brightness > $SCREEN_OFF
        probe screen input off
        echo 0 > $BACKLIGHT/brightness
    elif [ $want = on ] && [ -e $SCREEN_OFF ]; then
        cat $SCREEN_OFF > $BACKLIGHT/brightness
        rm $SCREEN_OFF
        probe screen input on
    fi
    rmdir $SCREEN_BUSY
}

light() {
    [ -e $SCREEN_OFF ] && return
    read -r now < $BACKLIGHT/brightness
    read -r max < $BACKLIGHT/max_brightness
    step=$((max / LIGHT_STEPS))
    case $1 in
        up) now=$((now + step)) ;;
        down) now=$((now - step)) ;;
    esac
    [ $now -gt $max ] && now=$max
    [ $now -lt $LIGHT_MIN ] && now=$LIGHT_MIN
    echo $now > $BACKLIGHT/brightness
}

shot() {
    WAYLAND_DISPLAY=$(ls $RUNTIME_DIR | grep -m 1 '^wayland-[0-9]*$') grim "$1"
}

case ${1:-} in
    install) shift; install "$@" ;;
    start) shift; start "$@" ;;
    enable) shift; echo "$*" > $BOOT_PROGRAM ;;
    disable) rm -f $BOOT_PROGRAM ;;
    boot) boot ;;
    screen) screen "${2:-toggle}" ;;
    light) light "$2" ;;
    shot) shot "$2" ;;
    leave) shift; probe alpine leave "$@" ;;
    *) echo "usage: $0 install [packages] | start [program] | enable [program] | disable | boot | screen on|off|toggle | light up|down | leave [mode] | shot <file.png>"; exit 2 ;;
esac

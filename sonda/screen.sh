#!/system/bin/sh
# Screen tools of the probe, built on modetest (libdrm).
#
#   screen.sh report
#       what the display driver exposes: outputs, modes, planes (read only)
#   screen.sh on [mode] [seconds] [modetest options]
#       sets a mode on the connected output and shows modetest's test
#       pattern for that many seconds; e.g. "on '#0' 20". The mode is given
#       by its index in the report: the driver names its modes
#       "1440x2304@60hs", which modetest cannot find by name.
#       Only one at a time: a second modetest is refused ("Permission
#       denied") while the first still holds the display device.
#   screen.sh stop
#       ends the test pattern, so that another program can take the display
#   screen.sh input [on|off]
#       tells the input drivers that the display is on (to be called after
#       any mode set, whoever made it) or off (they stop listening)
#
# modetest finds the display device by itself: the first KMS device.

export PATH=/sonda/bin:/system/bin

MODE_DEFAULT='#1'               # 60 Hz; '#0' is 90 Hz, '#2' is 30 Hz
SHOW_DEFAULT_S=30
# The panel controller also reads the touch sensor, and a mode set resets it:
# the touch firmware is lost. Samsung's input drivers reload it when they are
# told that the display went off and on again, as Android does by writing
# "<state>,<event>" here: state 1 off, 2 on (android.view.Display), event 0
# early, 1 late. The pen digitizer too only listens after "display on".
INPUT_DISPLAY_STATES="/sys/class/sec/tsp/enabled /sys/class/sec/sec_epen/enabled"
INPUT_OFF_STEPS="1,0 1,1"
INPUT_ON_STEPS="$INPUT_OFF_STEPS 2,0 2,1"   # off and on again: the firmware is reloaded
INPUT_NOTIFY_AFTER_S=2          # after the mode set
INPUT_WAIT_S=20                 # the touch driver may still be starting

connected_output() {
    # Name of the first connected output as modetest wants it, e.g. DSI-1.
    for dir in /sys/class/drm/card*-*; do
        [ -r "$dir/status" ] || continue
        read -r status < "$dir/status"
        [ "$status" = connected ] || continue
        name=${dir##*/}
        echo "${name#card*-}"
        return
    done
}

report() {
    for dir in /sys/class/drm/card*-*; do
        [ -r "$dir/status" ] || continue
        echo "${dir##*/}: $(cat "$dir/status") $(cat "$dir/enabled")"
    done
    modetest
}

notify_input() {
    # notify_input <steps>
    for state in $INPUT_DISPLAY_STATES; do
        [ -w $state ] || continue
        for step in $1; do
            echo $step > $state
        done
    done
}

notify_input_on() {
    for state in $INPUT_DISPLAY_STATES; do
        waited=0
        while [ ! -w $state ] && [ $waited -lt $INPUT_WAIT_S ]; do
            sleep 1
            waited=$((waited + 1))
        done
    done
    sleep $INPUT_NOTIFY_AFTER_S
    notify_input "$INPUT_ON_STEPS"
}

on() {
    mode=${1:-$MODE_DEFAULT}
    seconds=${2:-$SHOW_DEFAULT_S}
    [ $# -gt 2 ] && shift 2 || shift $#
    output=$(connected_output)
    [ -n "$output" ] || { echo "screen: no connected output"; return 1; }
    echo "screen: $output:$mode for ${seconds}s"
    notify_input_on &
    # modetest keeps the picture until its input ends.
    sleep "$seconds" | modetest "$@" -s "$output:$mode"
}

case ${1:-} in
    report) report ;;
    on) shift; on "$@" ;;
    stop) pkill -x modetest ;;
    input)
        case ${2:-on} in
            on) notify_input_on ;;
            off) notify_input "$INPUT_OFF_STEPS" ;;
        esac ;;
    *) echo "usage: $0 report | on [mode] [seconds] [modetest options] | stop | input [on|off]"; exit 2 ;;
esac

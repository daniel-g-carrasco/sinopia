#!/system/bin/sh
# Prepares the hand over of process 1 to the init of another system, one that
# insists on being process 1: systemd. The probe's init calls this when
# somebody writes the directory of that system in /sonda/handover (see
# init); if this script succeeds, init moves /handover over the root and
# becomes its /sbin/init.
#
#   handover.sh <directory> [boot-state-directory]
#
# Everything the probe has started keeps running: the device nodes loop, the
# watchdog, the Alpine system with its SSH server, from which the new system
# can be watched ("nsenter -t 1 -m ..."). The kernel shares its root with
# process 1 and follows it: from then on it looks for its firmware in the
# /vendor of the new system.

export PATH=/system/bin
# shellcheck source=sonda/common.sh
. /sonda/common.sh
# shellcheck source=sonda/userdata-layout.sh
. /sonda/userdata-layout.sh

SHARED="dev vendor"             # what the new system gets from the probe

root=${1:-}
state=${2:-}
[ -n "$root" ] && [ -x "$root$HANDOVER_INIT" ] || { log "handover: no $HANDOVER_INIT in '$root'"; exit 1; }
snapshot=
if [ -n "$state" ] && [ -e "$FULL_MODULES_READY" ]; then
    if read_boot_state "$state" && is_subvol_id "$pending"; then
        snapshot=$pending
    else
        snapshot=0
        log "handover: no pending snapshot to confirm"
    fi
fi
mkdir -p $HANDOVER_ROOT
# Keep the writable /etc of a provisioned snapshot, and mounts in manually
# supplied trees too. PID 1 moves this whole mount tree over the old root.
mount -o rbind "$root" "$HANDOVER_ROOT" || exit 1
# The new init finds /dev already there and leaves it alone: with the
# stock kernel, which has no devtmpfs, only the probe can make the nodes.
# /vendor is for the kernel.
for dir in $SHARED; do
    if ! mkdir -p "$HANDOVER_ROOT/$dir" || ! mount -o bind "/$dir" "$HANDOVER_ROOT/$dir"; then
        umount -l "$HANDOVER_ROOT"
        exit 1
    fi
done
if ! bind_full_modules "$HANDOVER_ROOT"; then
    umount -l "$HANDOVER_ROOT"
    exit 1
fi

# From here on the tablet is in use by the new system: the probe's own return
# to download mode (main.sh) must not fire, whether or not the probe's
# session had started. The timer below takes its place.
touch $STAY_FILE
# The same for the display: a test pattern still on the panel would hold it,
# and one started later (a session of the probe stopped while it was coming
# up counts as failed) would take it.
printf '%s\n' "$$" > "$HANDOVER_DONE"
sh $SCREEN stop

# A new init that hangs would leave the tablet with nobody to turn to.
(
    remaining=$HANDOVER_RETURN_S
    delay=$HANDOVER_RETURN_S
    [ -z "$snapshot" ] || delay=$FULL_BOOT_GRACE_S
    while :; do
        [ "$delay" -le "$remaining" ] || delay=$remaining
        sleep "$delay"
        remaining=$((remaining - delay))
        read -r handover_pid < "$HANDOVER_DONE" && [ "$handover_pid" = "$$" ] || exit 0
        if [ -n "$state" ]; then
            if read_boot_state "$state" && [ "$good" != 0 ] && [ "$pending" = 0 ] &&
                { [ -z "$snapshot" ] || [ "$good" = "$snapshot" ]; }; then
                [ -z "$snapshot" ] || confirm_full_boot Sinopia
                exit 0
            fi
        elif [ -e "$HANDOVER_STAY" ]; then
            exit 0
        fi
        [ "$remaining" -gt 0 ] || break
        delay=$HANDOVER_POLL_S
    done
    log "handover: no confirmation after ${HANDOVER_RETURN_S}s, restarting"
    /sonda/reboot-to
) &
log "handover: ready in $HANDOVER_ROOT, return timer pid $!"

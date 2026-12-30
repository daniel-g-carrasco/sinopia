#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Shared by the tablet runner and the flash transport.
tablet_connected=no

tablet_connection() {
    tablet_config=${S10FE_TABLET_CONFIG:-$HOME/.config/s10fe-linux}
    TABLET_KEY=${S10FE_SSH_KEY:-$tablet_config/sonda_ed25519}
    if [ ! -e "$tablet_config/tablet-host" ] && [ -n "${TABLET_DEFAULT_ADDRESS:-}" ]; then
        TABLET_HOST=$TABLET_DEFAULT_ADDRESS
    elif ! IFS= read -r TABLET_HOST < "$tablet_config/tablet-host" || [ -z "$TABLET_HOST" ]; then
        echo 'Configure the cable address in tablet-host, with a final newline' >&2
        return 2
    fi
    case "$TABLET_HOST" in
        root@*) TABLET_ADDRESS=${TABLET_HOST#root@} ;;
        *) TABLET_ADDRESS=$TABLET_HOST; TABLET_HOST=root@$TABLET_HOST ;;
    esac
    case "$TABLET_ADDRESS" in
        ''|-*|*[!0-9A-Za-z.:%_-]*) echo 'Invalid cable address in tablet-host' >&2; return 2 ;;
    esac
    if [ ! -r "$TABLET_KEY" ]; then echo 'The tablet SSH key is not readable' >&2; return 2; fi
    tablet_connected=yes
}

tablet_ssh() {
    if [ "$tablet_connected" != yes ]; then tablet_connection || return; fi
    timeout "${TABLET_SSH_TIMEOUT:-20}" ssh -i "$TABLET_KEY" -o BatchMode=yes -o IdentitiesOnly=yes -o UserKnownHostsFile=/dev/null \
        -o StrictHostKeyChecking=no -o LogLevel=ERROR -o ConnectTimeout=5 "$TABLET_HOST" "$@"
}

tablet_download() {
    tablet_ssh 'if [ -x /usr/local/bin/desktop ]; then
        exec /usr/local/bin/desktop leave download
    else
        exec systemctl reboot --reboot-argument=download
    fi'
}

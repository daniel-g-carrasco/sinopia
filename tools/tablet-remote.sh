#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Body sent to bash in the tablet's PID 1 mount namespace.
set -euo pipefail

job_path() {
    [[ $1 =~ ^sinopia-job\.[A-Za-z0-9]{8}$ ]] || exit 2
    job=/run/$1
    [[ -d $job && ! -L $job ]] || exit 2
}

worker() {
    set -uo pipefail
    local job=$1 duration=$2 result=0
    shift 2
    export TABLET_REPORT_DIR=$job/reports TABLET_JOURNAL_POLICY=full
    if [[ -f $job/journal-by-trial ]]; then TABLET_JOURNAL_POLICY=trial; fi
    timeout -k 3 "$duration" "$@" > "$job/stdout" 2> "$job/stderr" || result=$?
    printf '%s\n' "$result" > "$job/result.new"
    mv -T -- "$job/result.new" "$job/result"
}

case "$1" in
    prepare)
        blockdev --setro /dev/by-name/efs
        test "$(blockdev --getro /dev/by-name/efs)" = 1
        test "$(systemctl is-system-running)" = running
        echo 'running; EFS read-only' ;;
    copy)
        digest=$2 member=$3 target=/run/$4
        if [[ -e $target || -L $target ]]; then echo 'Destination already exists' >&2; exit 2; fi
        transfer=$(mktemp -d /run/.sinopia-transfer.XXXXXXXX)
        trap 'rm -rf -- "$transfer"' EXIT
        cat > "$transfer/archive"
        printf '%s  %s\n' "$digest" "$transfer/archive" | sha256sum --status -c
        mkdir "$transfer/content"
        tar --no-same-owner -xf "$transfer/archive" -C "$transfer/content"
        received=$transfer/content/$member
        if [[ -d $received && -f $received/SHA256SUMS ]]; then
            (cd "$received"; sha256sum --quiet -c SHA256SUMS)
        fi
        mv -T --no-clobber -- "$received" "$target"
        test ! -e "$received"
        printf '%s copied and verified\n' "$target" ;;
    start)
        duration=$2
        journal_policy=$3
        shift 3
        [[ -f $1 && -x $1 ]] || { echo 'Trial script is missing or not executable' >&2; exit 2; }
        job=$(mktemp -d /run/sinopia-job.XXXXXXXX)
        mkdir -m 700 "$job/reports"
        if [[ $journal_policy == trial ]]; then touch "$job/journal-by-trial"; fi
        date '+%Y-%m-%d %H:%M:%S.%6N' > "$job/since"
        systemd-run --quiet --collect --expand-environment=no --unit="${job##*/}" \
            --working-directory="${1%/*}" -p Type=exec -p PrivateMounts=yes \
            -p KillMode=control-group -p "RuntimeMaxSec=$((duration + 15))" -p TimeoutStopSec=5 \
            -- bash -c "$(declare -f worker); worker \"\$@\"" -- "$job" "$duration" "$@"
        printf '%s\n' "${job##*/}" ;;
    state)
        job_path "$2"
        if [[ -f $job/result ]]; then cat "$job/result"; else echo WAIT; fi ;;
    list)
        job_path "$2"
        test -f "$job/result"
        # Only regular, flat text reports deliberately placed in TABLET_REPORT_DIR.
        find "$job/reports" -maxdepth 1 -type f -size -16M -printf '%f\0' |
            while IFS= read -r -d '' name; do
                if [[ $name =~ ^[A-Za-z][A-Za-z0-9_.-]*\.(txt|log|json|jsonl|tsv|csv|md)$ ]]; then
                    printf '%s\n' "$name"
                fi
            done ;;
    get)
        job_path "$2"
        case "$3" in
            stdout|stderr) report=$job/$3 ;;
            *) [[ $3 =~ ^reports/[A-Za-z][A-Za-z0-9_.-]*\.(txt|log|json|jsonl|tsv|csv|md)$ ]] || exit 2
               report=$job/$3 ;;
        esac
        [[ -f $report && ! -L $report ]]
        cat -- "$report" ;;
    kernel)
        since=$2
        if [[ $since == sinopia-job.* ]]; then
            job_path "$since"
            if [[ -f $job/journal-by-trial ]]; then
                echo 'Kernel events are in the trial-specific reports.'
                exit 0
            fi
            since=$(cat "$job/since")
        fi
        journalctl -k -b --no-pager --no-hostname -o short-precise --since "$since" ;;
    reboot) systemctl reboot ;;
    *) exit 2 ;;
esac

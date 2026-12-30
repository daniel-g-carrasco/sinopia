#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
here=$(dirname "$(readlink -f "$0")")
# shellcheck source=tools/tablet-ssh.sh
. "$here/tablet-ssh.sh"
remote_body=$here/tablet-remote.sh
filter=$here/filter-tablet-report.py

usage() {
    cat <<'HELP'
tablet-run.sh prepare
tablet-run.sh copy LOCAL_FILE_OR_DIRECTORY [NEW_NAME_IN_RUN]
tablet-run.sh run [--filtered-journal] SECONDS /run/PACKAGE/SCRIPT [ARGUMENT ...]
tablet-run.sh collect sinopia-job.ID
tablet-run.sh kernel 'SINCE'
tablet-run.sh reboot | download
tablet-run.sh video CASE [DELIVERY_DIRECTORY_IN_RUN]
tablet-run.sh video frame-study [DELIVERY_DIRECTORY_IN_RUN [ABSOLUTE_FILM_PATH]]
tablet-run.sh show firefox|ungoogled /absolute/tablet/film [SECONDS] [DELIVERY_DIRECTORY_IN_RUN]
HELP
}

quote() { python3 -I -B -c 'import shlex,sys; print(shlex.join(sys.argv[1:]))' "$@"; }
redact() { "$filter" "$@" -- "$TABLET_HOST" "$TABLET_ADDRESS"; }
remote() {
    local command
    command=$(quote nsenter --target 1 --mount -- bash -c "$(<"$remote_body")" -- "$@")
    tablet_ssh "$command" 2> >(redact >&2)
}
simple_name() { [[ $1 =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]]; }
duration_ok() { [[ $1 =~ ^[1-9][0-9]{0,3}$ ]] && (( $1 <= 3600 )); }

copy_package() (
    local input=$1 name=${2:-} parent archive digest
    input=$(realpath -e -- "$input")
    parent=${input%/*}
    if [[ -z $name ]]; then name=${input##*/}; fi
    if ! simple_name "$name"; then
        echo 'Give the destination a simple name in /run' >&2
        exit 2
    fi
    [[ -d $input || -f $input ]] || exit 2
    archive=$(mktemp)
    trap 'rm -f -- "$archive"' EXIT
    tar -C "${parent:-/}" -cf "$archive" -- "${input##*/}"
    digest=$(sha256sum "$archive")
    TABLET_SSH_TIMEOUT=600 remote copy "${digest%% *}" "${input##*/}" "$name" < "$archive" | redact
)

# R12 and later identify completed study steps in stdout, including on a later collect.
check_frame_reports() {
    local out=$1 step verdict rest metric file found=0 missing=0
    grep -Eq '^(firefox|ungoogled)-control (PASS|FAIL) kernel=clean ' "$out/stdout.txt" || return 0
    while read -r step verdict rest; do
        [[ $step =~ ^(firefox|ungoogled)-[a-z-]+$ && $verdict == PASS && $rest == kernel=clean* ]] || continue
        for metric in timeline cpu events; do
            file=$step.$metric.log
            if [[ -s $out/reports/$file ]]; then
                found=$((found + 1))
            else
                printf 'Missing or empty frame report %s\n' "$file" >&2
                missing=$((missing + 1))
            fi
        done
    done < "$out/stdout.txt"
    printf 'Frame reports collected %d, missing or empty %d\n' "$found" "$missing"
    (( missing == 0 ))
}

collect() {
    local -a reports
    local job=$1 parent=$HOME/scratch/work/s10fe-tablet out file status names format
    status=$(remote state "$job")
    [[ $status =~ ^[0-9]{1,3}$ ]] || { echo 'The tablet job has not produced a result' >&2; return 2; }
    mkdir -p "$parent"
    out=$(mktemp -d "$parent/trial.XXXXXXXX")
    umask 077
    printf '%s\n' "$status" > "$out/status"
    printf 'Reports: %s\n' "$out"
    for file in stdout stderr; do
        remote get "$job" "$file" | redact > "$out/$file.txt" || return 2
    done
    remote kernel "$job" | redact > "$out/kernel.txt" || return 2
    # In the optional report directory no filenames or contents are saved unfiltered.
    names=$(remote list "$job") || return 2
    # Keep names out of the transport's stdin. SSH can consume the rest of a read loop.
    mapfile -t reports <<< "$names"
    for file in "${reports[@]}"; do
        [[ $file =~ ^[A-Za-z][A-Za-z0-9_.-]*\.(txt|log|json|jsonl|tsv|csv|md)$ ]] || continue
        "$filter" --check-name "$file" || continue
        mkdir -p "$out/reports"
        case "$file" in *.json|*.jsonl) format=${file##*.} ;; *) format=text ;; esac
        remote get "$job" "reports/$file" | redact --format "$format" > "$out/reports/$file" || return 2
    done
    if [[ $action == video || $action == show ]]; then cat "$out/stdout.txt"; fi
    if ! check_frame_reports "$out" && (( status == 0 )); then status=2; fi
    printf 'Exit status: %s\n' "$status"
    return "$status"
} </dev/null

run_trial() {
    local duration=$1 job status deadline
    shift
    duration_ok "$duration" && [[ $1 == /run/* ]] || { echo 'Use a limit of 1–3600 s and a script under /run' >&2; return 2; }
    job=$(remote start "$duration" "${journal_policy:-full}" "$@")
    [[ $job =~ ^sinopia-job\.[A-Za-z0-9]{8}$ ]] || return 2
    printf 'Tablet job: %s\n' "$job"
    deadline=$((SECONDS + duration + 25))
    while (( SECONDS < deadline )); do
        status=$(remote state "$job") || return 2
        if [[ $status != WAIT ]]; then collect "$job"; return; fi
        sleep 1
    done
    echo 'No result before the deadline. The job ID can be used with collect.' >&2
    return 124
}

if [[ ${1:-} == @(-h|--help|help) || $# == 0 ]]; then usage; exit 0; fi
action=$1
shift
tablet_connection
case "$action" in
    prepare|reboot|download)
        (( $# == 0 )) || exit 2
        if [[ $action == download ]]; then tablet_download 2>&1 | redact; else remote "$action" | redact; fi ;;
    copy) (( $# == 1 || $# == 2 )) || exit 2; copy_package "$@" ;;
    kernel) (( $# == 1 )) || exit 2; remote kernel "$1" | redact ;;
    run)
        if [[ ${1:-} == --filtered-journal ]]; then journal_policy=trial; shift; fi
        (( $# >= 2 )) || exit 2
        run_trial "$@" ;;
    collect) (( $# == 1 )) || exit 2; collect "$1" ;;
    video)
        (( $# >= 1 && $# <= 3 )) || exit 2
        if [[ $1 == frame-study ]]; then
            [[ $# -lt 3 || $3 == /* ]] || exit 2
            delivery=${2:-/run/delivery_R13}
            duration=2400
        else
            delivery=${2:-/run/delivery_R11}
            (( $# <= 2 )) || exit 2
            case $1 in suite) duration=1200 ;; *) duration=150 ;; esac
        fi
        run_trial "$duration" "$delivery/video-case.sh" "$1" "${@:3}" ;;
    show)
        (( $# >= 2 && $# <= 4 )) || exit 2
        [[ $1 == @(firefox|ungoogled) && $2 == /* ]] || exit 2
        duration=${3:-60}
        duration_ok "$duration" && (( duration <= 3480 )) || exit 2
        delivery=${4:-/run/delivery_R11}
        run_trial "$((duration + 120))" "$delivery/video-case.sh" show "$1" "$2" "$duration" ;;
    *) usage >&2; exit 2 ;;
esac

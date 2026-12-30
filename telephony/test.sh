#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Exercise the compiled client and synthetic services through a fresh binderfs.
# Usage: telephony/test.sh NATIVE-BUILD-OUTPUT
set -eu
umask 077

if [ "$#" -eq 1 ]; then
    output=$(CDPATH='' cd -- "$1" && pwd)
    here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
    parent_ns=$(readlink /proc/self/ns/mnt)
    set --
    if [ "$(id -u)" -ne 0 ]; then set -- -r; fi
    exec unshare "$@" -m -i --propagation private \
        sh "$here/test.sh" "$output" "$parent_ns"
fi
if [ "$#" -ne 2 ] || [ "$(readlink /proc/self/ns/mnt)" = "$2" ]; then
    echo 'Binder test requires its own mount namespace' >&2
    exit 2
fi
output=$1
probe=$output/binder-probe
fixture=$output/binder-fixture
scratch=$(mktemp -d /tmp/sinopia-binder-test.XXXXXXXX)
pid=
mounted=no
cleanup() {
    if [ -n "$pid" ]; then
        kill "$pid" 2>/dev/null || :
        wait "$pid" 2>/dev/null || :
    fi
    if [ "$mounted" = yes ]; then umount "$scratch/binderfs"; fi
    rm -rf -- "$scratch"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
mkdir "$scratch/binderfs"
node=$scratch/binderfs/binder

start_fixture() {
    mount -t binder -o nosuid,noexec binder "$scratch/binderfs"
    mounted=yes
    if [ ! -c "$node" ]; then "$fixture" --allocate "$scratch/binderfs/binder-control"; fi
    "$fixture" "$node" "$@" > "$scratch/server" 2>&1 &
    pid=$!
    for _ in $(seq 1 50); do
        if grep -qx ready "$scratch/server"; then return; fi
        if ! kill -0 "$pid" 2>/dev/null; then break; fi
        sleep 0.1
    done
    cat "$scratch/server" >&2
    return 1
}

stop_fixture() {
    kill "$pid"
    wait "$pid" 2>/dev/null || :
    pid=
    umount "$scratch/binderfs"
    mounted=no
}

start_fixture
"$probe" "$node" > "$scratch/result"
grep -qx 'Services: 1' "$scratch/result"
grep -qx 'manager' "$scratch/result"
grep -qx 'No radio services' "$scratch/result"
stop_fixture
printf '%s\n' 'PASS: manager-only context (exit 0)'

start_fixture malformed
rc=0
"$probe" "$node" > "$scratch/result" 2>&1 || rc=$?
[ "$rc" -eq 1 ]
grep -q 'Could not list services' "$scratch/result"
stop_fixture
printf '%s\n' 'PASS: malformed list rejected (exit 1)'

start_fixture radio
"$probe" --list "$node" > "$scratch/result"
grep -qx '  descriptor=android.hardware.radio.modem.IRadioModem' "$scratch/result"
grep -qx '  version=3' "$scratch/result"
grep -Eq '^  hash=[a-f0-9]{40}$' "$scratch/result"
if grep -q '^slot1 baseband:' "$scratch/result"; then exit 1; fi
"$probe" "$node" > "$scratch/result" 2>&1 || {
    cat "$scratch/server" "$scratch/result" >&2
    exit 1
}
grep -qx 'slot1 baseband: present' "$scratch/result"
if grep -q 'fixture-private-payload' "$scratch/result"; then exit 1; fi
for _ in $(seq 1 20); do
    if grep -qx 'baseband read and acknowledgement verified' "$scratch/server"; then break; fi
    sleep 0.1
done
grep -qx 'baseband read and acknowledgement verified' "$scratch/server"
stop_fixture
printf '%s\n' 'PASS: metadata, two VINTF callbacks, exactly one baseband read, acknowledgement and redaction'

check_status() {
    "$probe" --status slot1 "$node" > "$scratch/result" 2>&1 || {
        cat "$scratch/server" "$scratch/result" >&2
        return 1
    }
    grep -qx "slot1 sim: $1" "$scratch/result"
    grep -qx "slot1 registration: $2" "$scratch/result"
    grep -qx "slot1 data-calls: total=$3 active=$3 dormant=0" "$scratch/result"
    if grep -q '817' "$scratch/result"; then return 1; fi
}

start_fixture status absent
check_status absent not-registered 0
stop_fixture
printf '%s\n' 'PASS: SIM absent, no registration or data calls'

start_fixture status
check_status present home 1
stop_fixture
printf '%s\n' 'PASS: SIM present, home registration and active data call without CID'

rc=0
"$probe" /dev/null > "$scratch/result" 2>&1 || rc=$?
[ "$rc" -eq 2 ]
printf '%s\n' 'PASS: non-binderfs character device rejected'

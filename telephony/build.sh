#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Build the arm64 delivery or a native Binder test in a Tumbleweed container.
# Usage: telephony/build.sh [--native OUTPUT-DIRECTORY]
set -eu
umask 077

here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
case $#:${1:-} in
    0:)
        arch=arm64
        output=$HOME/scratch/work/s10fe-telephony/delivery_R01
        mkdir -p "${output%/*}"
        ;;
    2:--native)
        case $(uname -m) in
            x86_64) arch=amd64 ;;
            aarch64) arch=arm64 ;;
            *) echo 'Unsupported native Binder ABI' >&2; exit 2 ;;
        esac
        output=$2
        ;;
    *) echo "Usage: $0 [--native OUTPUT-DIRECTORY]" >&2; exit 2 ;;
esac
mkdir -- "$output"
output=$(CDPATH='' cd -- "$output" && pwd)
cache=$(mktemp -d /tmp/sinopia-telephony.XXXXXXXX)
trap 'rm -rf -- "$cache"' EXIT
trap 'exit 1' HUP INT TERM
while read -r name url digest; do
    case $name in ''|\#*) continue ;; esac
    curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
        --max-time 120 --output "$cache/$name.tar.gz" "$url"
    printf '%s  %s\n' "$digest" "$cache/$name.tar.gz" | sha256sum -c --status
done < "$here/sources.tsv"

recipe=$(sha256sum "$here/Containerfile")
image=localhost/s10fe-telephony-builder:$arch-${recipe%% *}
if ! podman image exists "$image"; then
    nice -n 19 ionice -c3 podman build --jobs 1 --arch "$arch" -t "$image" \
        -f "$here/Containerfile" "$here"
fi
nice -n 19 ionice -c3 podman run --rm --arch "$arch" --network none \
    --security-opt label=disable --cap-drop ALL \
    -v "$here:/src:ro" -v "$cache:/archives:ro" -v "$output:/out" \
    "$image" sh /src/compile.sh "${1:-}"
(
    cd "$output"
    set -- binder-probe LICENSE.libgbinder LICENSE.libglibutil build-rpms.tsv sources.tsv
    if [ -f binder-fixture ]; then set -- "$@" binder-fixture; fi
    sha256sum "$@" > SHA256SUMS
    sha256sum -c SHA256SUMS
)

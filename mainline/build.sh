#!/bin/sh
# Build a timed boot candidate in a fresh directory. No device access.
# Usage: mainline/build.sh [stock-boot.img]
# Set S10FE_MAINLINE_WATCHDOG=1 for the watchdog trial and
# S10FE_MAINLINE_RETURN_S to override the return time in seconds.
set -eu
here=$(CDPATH='' cd "$(dirname "$0")" && pwd)
# shellcheck source=kernel/env.sh
. "$here/../kernel/env.sh"
# shellcheck source=sonda/fetch.sh
. "$here/../sonda/fetch.sh"
# shellcheck source=mainline/trial.conf
. "$here/trial.conf"
watchdog=${S10FE_MAINLINE_WATCHDOG:-0}
case "$watchdog" in
    0) default=$RETURN_SHORT_S; limit=$RETURN_SHORT_MAX_S ;;
    1) default=$RETURN_WATCHDOG_S; limit=$RETURN_WATCHDOG_MAX_S ;;
    *) echo 'S10FE_MAINLINE_WATCHDOG must be 0 or 1' >&2; exit 2 ;;
esac
seconds=${S10FE_MAINLINE_RETURN_S:-$default}
case "$seconds" in
    [1-9]|[1-9][0-9]|[1-9][0-9][0-9]) ;;
    *) echo 'S10FE_MAINLINE_RETURN_S must be a positive decimal integer' >&2; exit 2 ;;
esac
if [ "$seconds" -gt "$limit" ]; then
    echo "S10FE_MAINLINE_RETURN_S must be at most $limit with watchdog=$watchdog" >&2
    exit 2
fi
template=${1:-$HOME/scratch/work/s10fe-firmware-AYH3/ap/boot.img}
if [ ! -f "$template" ]; then
    echo "Missing stock boot image: $template" >&2
    exit 1
fi
command -v fdtget >/dev/null || { echo 'Missing fdtget from dtc' >&2; exit 1; }
if ! podman image exists "$IMAGE"; then
    nice -n 19 ionice -c3 podman build -t "$IMAGE" "$here/../kernel"
fi
base=$HOME/scratch/work/s10fe-mainline-2
mkdir -p "$base"
run=$(mktemp -d "$base/build.XXXXXXXX")
echo "Build directory: $run"
printf '#define TRIAL_WATCHDOG %s\n#define TRIAL_RETURN_S %s\n#define TRIAL_SHORT_MAX_S %s\n' \
    "$watchdog" "$seconds" "$RETURN_SHORT_MAX_S" > "$run/trial.h"
archive=linux-7.4.tar.xz
archive_digest=59e4a4492710120c2bbbb4308a230137d40e5c3addfda656ef443153f02c5db6
# Reuse the earlier study's archive, if present, with the same digest check.
archive_path=$HOME/scratch/work/s10fe-mainline/$archive
if [ -f "$archive_path" ]; then
    printf '%s  %s\n' "$archive_digest" "$archive_path" | sha256sum -c --quiet -
else
    archive_path=$run/$archive
    fetch "https://cdn.kernel.org/pub/linux/kernel/v7.x/$archive" "$archive_digest" "$archive_path"
fi
mkdir "$run/src"
nice -n 19 ionice -c3 tar -xf "$archive_path" -C "$run/src" --strip-components=1
python3 -I "$here/series.py" "$run"
podman run --rm --network=none --security-opt label=disable \
    -v "$run:/work" -v "$here:/project:ro" -v "$here/../tools:/tools:ro" \
    -v "$CLANG:/clang:ro" -e PATH=/clang/bin:/usr/bin:/usr/sbin \
    "$IMAGE" nice -n 19 ionice -c3 sh /project/compile.sh

python3 -I "$here/../tools/s10fe_img.py" boot --template "$template" \
    --kernel "$run/Image" -o "$run/boot.img"
python3 -B -I "$here/check.py" --boot "$run/boot.img" --template "$template"
cd "$run"
sha256sum Image gts10fe.dtb boot.img > SHA256SUMS
cat SHA256SUMS

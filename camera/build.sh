#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Build the arm64 camera kit with the repository's existing cross-tool container.
# Usage: build.sh OUTPUT_DIRECTORY EXTRACTED_SYSTEM EXTRACTED_RUNTIME
set -eu
umask 077
[ "$#" -eq 3 ] || { echo 'usage: build.sh OUTPUT_DIRECTORY SYSTEM RUNTIME' >&2; exit 2; }
repo=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
out=$(realpath -e "$1")
system=$(realpath -e "$2")
runtime=$(realpath -e "$3")
[ -d "$out" ] && [ -f "$system/lib64/libbinder_ndk.so" ] && [ -f "$runtime/lib64/bionic/libc.so" ]
name=sinopia-camera-kit_R25
archive=$out/$name.tar.gz
[ ! -e "$archive" ] && [ ! -L "$archive" ]
work=$(mktemp -d "${TMPDIR:-/tmp}/sinopia-camera-build.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
trap 'exit 1' HUP INT TERM
kit=$work/$name
mkdir "$kit" "$kit/camera" "$kit/modem" "$kit/sonda"
# shellcheck source=camera/profile.sh
. "$repo/camera/profile.sh"
cat > "$work/profile.h" <<CONFIG
#define SESSION_IDLE_SECONDS $session_idle_seconds
#define SESSION_MAX_SECONDS $session_max_seconds
#define SESSION_MAX_SHOTS $session_max_shots
#define SESSION_VIDEO_SECONDS $session_video_seconds
#define SESSION_VIDEO_MAX_SECONDS $session_video_max_seconds
#define SESSION_CLIP_LEVEL $session_clip_level
#define SESSION_VIDEO_FPS $session_video_fps
#define FOCUS_MAX_FRAMES $focus_max_frames
#define FOCUS_SECONDS $focus_seconds
#define CAMERA_ALLOCATOR_UID $allocator_uid
#define CAMERA_PROVIDER_UID $camera_uid
#define CAMERA_JPEG_GID $jpeg_gid
#define CAMERA_LIST_UID $list_uid
#define CAMERA_ALLOCATOR "$allocator"
#define CAMERA_PROVIDER "$provider"
#define CAMERA_ALLOCATOR_SERVICE "$allocator_service"
#define CAMERA_PROVIDER_SERVICE "$provider_service"
#define CAMERA_MAPPER "$mapper_library"
#define CAMERA_MAPPER_SUFFIX "$mapper_suffix"
CONFIG
python3 -I "$repo/camera/fetch-headers.py" "$work/include"
nice -n 19 ionice -c3 timeout -k 2s 120s podman run --rm --network none \
    --security-opt label=disable --workdir /build \
    -v "$repo:/src:ro" -v "$work:/build" -v "$system:/stock:ro" -v "$runtime:/runtime:ro" \
    localhost/s10fe-gpu-build sh -eu -c '
    export LC_ALL=C SOURCE_DATE_EPOCH=0
    kit=$1
    shift
    for library do
        aarch64-linux-gnu-gcc -O2 -Wall -Wextra -Werror -fPIC -ffreestanding -shared -nostdlib -s \
            -mno-outline-atomics "/src/camera/${library%.so}.c" -o "$kit/camera/$library"
    done
    aarch64-linux-gnu-gcc -O2 -Wall -Wextra -Werror -static -s \
        /src/camera/android-camera-merge.c -o "$kit/camera/android-camera-merge"
    aarch64-linux-gnu-gcc -O3 -Wall -Wextra -Werror -static -s \
        /src/camera/android-camera-denoise.c -o "$kit/camera/android-camera-denoise"
    chmod 0755 "$kit/camera/android-camera-merge" "$kit/camera/android-camera-denoise"
    aarch64-linux-gnu-gcc -O2 -Wall -Wextra -Werror -static -s -include profile.h \
        /src/camera/android-camera-exec.c -o "$kit/camera/android-camera-exec"
    aarch64-linux-gnu-gcc -O2 -Wall -Wextra -Werror -fPIC -ffreestanding -shared -nostdlib -s \
        -include profile.h -I/src/camera \
        -DSINOPIA_EXTRA_SERVICE_POLICY=\"android-camera-policy.h\" \
        -Wl,--version-script=/src/modem/android-selinux.map \
        /src/modem/android-selinux.c -o "$kit/android-selinux.so"
    aarch64-linux-gnu-gcc -std=gnu23 -mno-outline-atomics -O2 -Wall -Wextra -Werror -fPIE -fno-stack-protector \
        -isystem include -include profile.h -nostdlib -pie -s \
        -Wl,--dynamic-linker=/system/bin/linker64 -Wl,--no-as-needed \
        -Wl,--allow-shlib-undefined /src/camera/android-camera-list.c \
        -L/stock/lib64 -L/runtime/lib64/bionic \
        -l:libbinder_ndk.so -l:libcamera_metadata.so -l:libc.so -l:libdl.so \
        -o "$kit/camera/android-camera-list"
    ' sh "$name" "$gyro_library" "$hyper_library"
for file in camera/android-camera-trial.sh camera/android-root.sh camera/android-camera-host.sh camera/android-camera-guest.sh \
    camera/android-camera-service.py camera/android-camera-app.py camera/android-camera-pipewire.py \
    camera/android-camera-report.py camera/android-camera-png.py camera/android-camera-session.py camera/android-camera-merge.py camera/profile.sh modem/android-root.sh \
    modem/android-radio-report.py sonda/super.sh; do
    install -m 0644 "$repo/$file" "$kit/$file"
done
(
    cd "$kit"
    find . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum > "$work/SHA256SUMS"
    install -m 0644 "$work/SHA256SUMS" .
    sha256sum -c SHA256SUMS
)
tar --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner -C "$work" -cf "$work/$name.tar" "$name"
gzip -n "$work/$name.tar"
(set -C; cat "$work/$name.tar.gz" > "$archive")
sha256sum "$archive"

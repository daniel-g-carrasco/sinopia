#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Stage browser video configuration in an offline Sinopia root filesystem.
# Usage: install-image.sh <image-root> <arm64 FFmpeg ABI 61 directory>
set -eu
[ "$#" -eq 2 ] || { echo "Usage: $0 image-root ffmpeg-61-directory" >&2; exit 2; }
root=$(realpath -e -- "$1")
libs=$(realpath -e -- "$2")
[ "$root" != / ] && [ -d "$root" ] || exit 2
here=$(dirname "$(readlink -f "$0")")
lib_path=/var/lib/sinopia/ffmpeg/61
asset_path=/usr/share/sinopia/browser-video
overrides=/var/lib/flatpak/overrides
node=$(awk '$1 == "stateful" { print $2 }' "$here/decoder-nodes.tsv")
for soname in libavcodec.so.61 libavutil.so.59 libswresample.so.5; do
    test -f "$libs/$soname"
done

write_config() {
    if [ -e "$1" ] || [ -L "$1" ]; then
        cmp -s - "$1" || { echo "Conflicting image file: $1" >&2; return 1; }
    else
        (umask 022; set -C; cat > "$1")
    fi
}
install -d "$root$overrides" "$root$asset_path" "$root$lib_path" \
    "$root/usr/lib/udev/rules.d" "$root/usr/lib/environment.d"
for file in usr/lib/udev/rules.d/70-sinopia-mfc-stateful.rules \
            usr/lib/environment.d/70-sinopia-flatpak-gl.conf; do
    write_config "$root/$file" < "$here/$file"
done
for file in browser-packages.tsv firefox-user.js chromium-v4l2.flags; do
    write_config "$root$asset_path/$file" < "$here/$file"
done
for library in "$libs"/lib*.so.*; do
    dest=$root$lib_path/${library##*/}
    if [ -L "$library" ]; then
        target=$(readlink "$library")
        if [ -L "$dest" ]; then [ "$(readlink "$dest")" = "$target" ]; else ln -s -- "$target" "$dest"; fi
    else
        write_config "$dest" < "$library"
    fi
done
while read -r player _exe app; do
    case "$player" in
        firefox)
            {
                cat "$here/flatpak-gl.ini"
                printf 'LD_LIBRARY_PATH=%s\nSINOPIA_V4L2_DEVICE=%s\n' "$lib_path" "$node"
                printf '\n[Context]\nfilesystems=%s:ro;\n' "$lib_path"
            } | write_config "$root$overrides/$app" ;;
        ungoogled)
            write_config "$root$overrides/$app" < "$here/flatpak-gl.ini" ;;
    esac
done < "$here/browser-packages.tsv"

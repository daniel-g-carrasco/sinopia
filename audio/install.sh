#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Put the speakers' and microphones' support into a system. Usage: install.sh [root of the system, default /]
# Needs in that system: PipeWire with WirePlumber, python3, amixer (alsa-utils), the LV2 limiter
# of the microphones (openSUSE: lv2-swh-plugins), and the vendor partition at /vendor (the routes
# are read from its mixer_paths.xml).
# pcm-hold is built in a temporary directory if it does not lie next to this script. On the tablet
# that needs a C compiler; from another machine: CC=aarch64-linux-gnu-gcc CFLAGS="-O2 -static".
# The service is enabled for every user and starts with the next session.
set -eu
here=$(dirname "$0")
root=${1:-/}
pcm_hold=$here/pcm-hold
if [ ! -f "$pcm_hold" ]; then
    build=$(mktemp -d)
    trap 'rm -rf "$build"' EXIT
    pcm_hold=$build/pcm-hold
    # Allow a compiler wrapper and split the compiler flags.
    # shellcheck disable=SC2086
    ${CC:-cc} ${CFLAGS:--O2} -o "$pcm_hold" "$here/pcm-hold.c"
fi
install -D -m 755 "$here/sinopia-audio" "$root/usr/libexec/sinopia-audio"
install -D -m 755 "$here/mixer-paths.py" "$root/usr/libexec/sinopia-mixer-paths"
install -D -m 755 "$pcm_hold" "$root/usr/libexec/sinopia-pcm-hold"
install -D -m 644 "$here/sinopia-audio.service" "$root/usr/lib/systemd/user/sinopia-audio.service"
for conf in 50-sinopia-speaker.conf 50-sinopia-microphones.conf; do
    install -D -m 644 "$here/$conf" "$root/usr/share/pipewire/pipewire.conf.d/$conf"
done
for conf in 50-sinopia-alsa.conf 50-sinopia-bluez.conf 50-sinopia-video.conf; do
    install -D -m 644 "$here/$conf" "$root/usr/share/wireplumber/wireplumber.conf.d/$conf"
done
systemctl --root="$root" --global enable sinopia-audio

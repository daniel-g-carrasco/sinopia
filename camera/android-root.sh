#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# AYH3 camera trial in the shared, private Android root.
# Usage: android-root.sh prepare SHIM | init | binder | camera-services | camera-list | camera-frame | stop | clean
# SINOPIA_DIAG=1 saves a filtered report under /run on failure or the known device-free stop.
# SINOPIA_CAMERA defaults to rear. Use front:ID or rear:ID from camera-list.
# Laptop: link|probe-init|probe-binder SYSTEM VENDOR RUNTIME I18N
# Laptop: probe-private-init|probe-camera-services SYSTEM VENDOR RUNTIME I18N SHIM
set -eu
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
SINOPIA_ANDROID_PROFILE=camera exec sh "$here/../modem/android-root.sh" "$@"

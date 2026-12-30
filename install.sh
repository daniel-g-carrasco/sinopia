#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Put everything Sinopia adds to a distribution into a system and enable it.
# Usage: install.sh [root of the system, default /]
# Each part can also be installed alone with its own install.sh, which says what it needs
# in that system. Services are enabled, not started: restart the tablet afterwards.
# Not here: the GPU driver, which is built first (gpu/radv.sh, then gpu/install.sh).
set -e
here=$(dirname "$0")
root=${1:-/}
for part in sensors input audio bluetooth wifi power journal crash session web; do
    echo "install.sh: $part"
    sh "$here/$part/install.sh" "$root"
done

#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Puts on the tablet the package of GStreamer's OpenGL library rebuilt by gstgl.sh, in place of the
# distribution's. Run on the tablet, as root. It only takes a rebuild of the very package that is
# installed: same version and release, with ".sinopia1" added.
# Usage: gstgl-install.sh <libgstgl-1_0-0-...sinopia1.aarch64.rpm>
# Back to the distribution's: zypper install --oldpackage libgstgl-1_0-0=<version>-<its release>
set -eu

package=$1
ours=$(rpm -qp --queryformat '%{VERSION}-%{RELEASE}' "$package")
theirs=$(rpm -q --queryformat '%{VERSION}-%{RELEASE}' libgstgl-1_0-0)
case $theirs in
    "$ours") echo "already installed: $ours"; exit 0 ;;
    "${ours%.sinopia1}") ;;
    *) echo "installed is $theirs, this is a rebuild of ${ours%.sinopia1}: build it again (gstgl.sh)" >&2; exit 1 ;;
esac
rpm --upgrade "$package"
rpm --verify libgstgl-1_0-0
echo "installed: $(rpm -q libgstgl-1_0-0), in place of $theirs"

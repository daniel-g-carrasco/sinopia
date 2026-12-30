# SPDX-License-Identifier: GPL-3.0-or-later
# Environment to rebuild one library of the distribution with a patch of ours: openSUSE Leap 16.1 for
# arm64 itself (run through qemu-user on an amd64 laptop), with the build dependencies and the source
# package of gstreamer-plugins-base as the distribution's own repository gives them.
FROM registry.opensuse.org/opensuse/leap:16.1
RUN zypper -n modifyrepo --enable openSUSE:repo-oss-source \
    && zypper -n --gpg-auto-import-keys refresh \
    && zypper -n install --no-recommends rpm-build patch zstd \
    && zypper -n source-install gstreamer-plugins-base \
    && zypper -n clean --all

# SPDX-License-Identifier: GPL-3.0-or-later
FROM docker.io/library/debian:13
RUN dpkg --add-architecture arm64 && apt-get -qq update && \
    apt-get -qy install --no-install-recommends gcc-aarch64-linux-gnu libc6-dev-arm64-cross libdrm-dev:arm64 make pkgconf patch ca-certificates
ENV PKG_CONFIG_LIBDIR=/usr/lib/aarch64-linux-gnu/pkgconfig:/usr/share/pkgconfig

#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Build inside the Tumbleweed container using the verified source archives.
set -eu
export LC_ALL=C TZ=UTC SOURCE_DATE_EPOCH=0
export CFLAGS='-ffile-prefix-map=/tmp/build=.'
cd /tmp
mkdir build
cd build
for name in libglibutil libgbinder; do
    mkdir "$name"
    tar -xzf "/archives/$name.tar.gz" --strip-components=1 -C "$name"
    install -m 0644 "$name/LICENSE" "/out/LICENSE.$name"
done
patch -d libgbinder -p1 < /src/gbinder-list-errors.patch
make -C libgbinder -j4 release LIBGLIBUTIL_PATH=/tmp/build/libglibutil
for name in libglibutil libgbinder; do
    ar rcs "$name.a" "$name"/build/release/*.o
done
# pkg-config emits separate compiler and linker words.
# shellcheck disable=SC2046
cc -std=c11 -O2 -Wall -Wextra -Werror -Ilibgbinder/include \
    -Ilibglibutil/include $(pkg-config --cflags gobject-2.0) \
    -o /out/binder-probe /src/binder-probe.c libgbinder.a libglibutil.a \
    $(pkg-config --libs gobject-2.0) -pthread
if [ "$1" = --native ]; then
    cc -std=c11 -O2 -Wall -Wextra -Werror -I/src -o /out/binder-fixture /src/binder-fixture.c
fi
install -m 0644 /src/sources.tsv /out/sources.tsv
rpm -qa --qf '%{NAME}\t%{VERSION}-%{RELEASE}\t%{ARCH}\n' | sort > /out/build-rpms.tsv

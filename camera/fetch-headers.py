#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Fetch the pinned AOSP 15 build headers into an empty scratch directory."""

import base64
import hashlib
from pathlib import Path
import sys
import urllib.request

TAG = "android-15.0.0_r1"
BINDER = "frameworks/native"
NDK = "libs/binder/ndk/include_ndk/android"
PLATFORM = "libs/binder/ndk/include_platform/android"
MEDIA = "camera/include/system"
HEADERS = (
    (BINDER, f"{NDK}/binder_ibinder.h", "android/binder_ibinder.h",
     "b05970748a392ec1e93669d6fe77aee5a7cfa4c0f9729d70e1f320017a1d98a4"),
    (BINDER, f"{NDK}/binder_parcel.h", "android/binder_parcel.h",
     "8f456a94d31c4954e936bc7b2908a7227d721927a25342e7a689fdf367ff677e"),
    (BINDER, f"{NDK}/binder_status.h", "android/binder_status.h",
     "cd621a5006fd9c354e25a280856222eb39189549e0a9f9292007e52adccca2a3"),
    (BINDER, f"{PLATFORM}/binder_process.h", "android/binder_process.h",
     "6e05d78c2f6d8677bb96ca7d6656c6a1c9683d0a8b9eeb959e5bb090a0f119dc"),
    (BINDER, f"{PLATFORM}/binder_stability.h", "android/binder_stability.h",
     "087c181919621db0574140d95cdf5e2b04f6c1495a0c91698196db4e0bb87912"),
    ("system/media", f"{MEDIA}/camera_metadata.h", "system/camera_metadata.h",
     "542bd68b6c0d15964fa908ad11939e69baf247effdbb32591a11f6048d6169e0"),
    ("system/media", f"{MEDIA}/camera_metadata_tags.h", "system/camera_metadata_tags.h",
     "81dc0881a8be2d287572c5edd7b90f3714f21088d085107b33e1e0d2c7801f69"),
    ("system/core", "libcutils/include/cutils/compiler.h", "cutils/compiler.h",
     "b544a1f41e0ec7592773af661cd21ba53c3e1165dd4a67c32d6cd9d79cf2abd6"),
)


def fetch(destination):
    for project, path, local, digest in HEADERS:
        url = f"https://android.googlesource.com/platform/{project}/+/refs/tags/{TAG}/{path}?format=TEXT"
        with urllib.request.urlopen(url, timeout=15) as result:
            contents = base64.b64decode(result.read(512 * 1024), validate=True)
        if hashlib.sha256(contents).hexdigest() != digest:
            raise ValueError(f"unexpected contents for {local}")
        target = destination / local
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as file:
            file.write(contents)


if __name__ == "__main__":
    fetch(Path(sys.argv[1]))

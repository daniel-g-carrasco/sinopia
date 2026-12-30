#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Package the zip from gpu/radv.sh for the arm64 runtimes. Keep their Zink.
# Usage: gpu/flatpak-gl.sh <zip> <new directory> [xclipse|host]
# Makes local bundles and their trees. Does not install or activate them.
set -eu
here=$(dirname "$(readlink -f "$0")")
archive=${1:?pass the zip from gpu/radv.sh}
out=${2:?pass a new output directory}
name=${3:-xclipse}
case "$name" in xclipse|host) ;; *) exit 2 ;; esac
id=org.freedesktop.Platform.GL.$name
mkdir "$out"
tree=$out/tree
files=$tree/files
mkdir -p "$files/lib" "$files/vulkan/icd.d" "$files/drirc.d"
cp "$here/10-xclipse.conf" "$files/drirc.d/"
python3 -I -B - "$archive" "$files" "$name" <<'PY'
import json
from pathlib import Path
import sys
import zipfile

archive, files, name = sys.argv[1:]
dest = Path(files)
lib = "lib/libvulkan_xclipse.so"
with zipfile.ZipFile(archive) as package:
    def read(base):
        entry, = [e for e in package.infolist() if Path(e.filename).name == base]
        return package.read(entry)

    driver = read("libvulkan_radeon.so")
    if driver[:6] != b"\x7fELF\x02\x01" or driver[16:20] != b"\x03\x00\xb7\x00":
        sys.exit("Expected an AArch64 shared library")
    (dest / lib).write_bytes(driver)
    icd = json.loads(read("radeon_xclipse_icd.aarch64.json"))
    icd["ICD"]["library_path"] = f"/usr/lib/aarch64-linux-gnu/GL/{name}/{lib}"
    (dest / "vulkan/icd.d/xclipse.json").write_text(json.dumps(icd, indent=4) + "\n")
    (dest / "NOTICE.txt").write_bytes(read("NOTICE.txt"))
PY
for branch in 25.08 26.08; do
    cat > "$tree/metadata" <<META
[Runtime]
name=$id
runtime=org.freedesktop.Platform/aarch64/$branch
sdk=org.freedesktop.Sdk/aarch64/$branch

[ExtensionOf]
ref=runtime/org.freedesktop.Platform/aarch64/$branch
META
    flatpak build-export --arch=aarch64 --runtime --files=files "$out/repo" "$tree" "$branch"
    flatpak build-bundle --arch=aarch64 --runtime "$out/repo" "$out/$id-$branch.flatpak" "$id" "$branch"
done
sha256sum "$out"/*.flatpak

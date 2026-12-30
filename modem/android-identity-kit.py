# SPDX-License-Identifier: GPL-3.0-or-later
"""Build the separate read-only Android trial kits on the laptop."""

import argparse
import gzip
import hashlib
from pathlib import Path
import shutil
import struct
import subprocess
import tarfile
import tempfile

MODEM = Path(__file__).resolve().parent
WORK = Path.home() / "scratch/work"
ARM_CLANG = Path.home() / "scratch/tools/aosp-clang-r510928/clang-r510928/bin/clang"
ANDROID = WORK / "s10fe-radio-android"
VENDOR = WORK / "s10fe-firmware-AYH3/super/vendor"
SYSTEM = ANDROID / "system-a/system"
PLATFORM = ("liblog", "libc++", "libcutils")


def property_info():
    """Android property_info v1 tree, one default context, no subkeys."""
    context = b"u:object_r:default_prop:s0\0"
    tree = struct.pack("<6I", 1, 1, 96 + len(context), 24, 32, 36)
    tree += struct.pack("<3I", 1, 96, 0)
    tree += struct.pack("<7I", 64, 0, 0, 0, 0, 0, 0)
    tree += struct.pack("<4I", 80, 0, 0, 0xffffffff)
    return tree.ljust(96, b"\0") + context


def build(dest):
    dest.mkdir()
    scripts = dest / "modem"
    scripts.mkdir()
    for name in ("android-root.sh", "android-tee-host.sh"):
        shutil.copy(MODEM / name, scripts)
    build_runtime(dest / "runtime")
    manifest(dest, {"identity", "linker64"})


def build_runtime(libs, *flags):
    libs.mkdir()
    for path in ("bin/linker64", "lib64/bionic/libc.so", "lib64/bionic/libdl.so"):
        shutil.copy(ANDROID / "runtime" / path, libs)
    version, = (line for line in (ANDROID / "system-a/system/build.prop").read_bytes().splitlines()
                if line.startswith(b"ro.build.version.incremental="))
    (libs / "version").write_bytes(version + b"\n")
    (libs / "property_info").write_bytes(property_info())
    compile_arm(MODEM / "android-identity-probe.c", libs / "identity",
                "-nostdlib", "-fno-stack-protector", "-fPIE", "-pie",
                "-Wl,--allow-shlib-undefined,--build-id=none,--dynamic-linker=/system/bin/linker64",
                *flags, "/out/libc.so")


def compile_arm(source, target, *options):
    subprocess.run(["podman", "run", "--pull=never", "--rm", "--network=none",
                    "--security-opt", "label=disable", "--read-only", "--userns", "keep-id",
                    "-v", f"{MODEM}:/src:ro", "-v", f"{target.parent}:/out:rw",
                    "-v", f"{source}:/{source.name}:ro",
                    "localhost/s10fe-gpu-build", "aarch64-linux-gnu-gcc",
                    "-Wall", "-Wextra", "-Werror", "-O2", "-I/src", f"/{source.name}",
                    *options, "-o", f"/out/{target.name}"], timeout=45, check=True)


def functions(script, *names):
    """Select complete top-level shell functions, never an entire stage library."""
    lines = (MODEM / script).read_text().splitlines()
    for name in names:
        header = f"{name}() {{"
        if lines.count(header) != 1:
            raise ValueError(name)
        start = lines.index(header)
        yield "\n".join(lines[start:lines.index("}", start) + 1])


def build_boot(dest):
    audit_script(dest, "boot-audit")
    manifest(dest, set())


def stage_libraries(runtime, *sources):
    libs = runtime / "libs"
    libs.mkdir(parents=True)
    libs.chmod(0o755)  # Traversable after the guest drops to system.
    for tree, names in sources:
        for name in names:
            shutil.copy(tree / (name + ".so"), libs)
    return libs


def build_dry_run(dest):
    audit_script(dest, "vault-dry-run", "tee_identity_inputs", "tee_identity_guest", "tee_vault_hash")
    runtime = dest / "runtime"
    vendor, system = VENDOR, SYSTEM

    def public_number(tree, key):
        value, = (line.split("=", 1)[1] for line in (tree / "build.prop").read_text().splitlines()
                  if line.startswith(key + "="))
        if not value.isascii() or not value.isdecimal() or not 1 <= int(value) <= 64:
            raise ValueError(key)
        return int(value)

    if "ro.build.type=user" not in (system / "build.prop").read_text().splitlines():
        raise ValueError("unexpected build type")
    sdk = public_number(system, "ro.build.version.sdk")
    first = public_number(vendor, "ro.product.first_api_level")
    flags = [f"-DSDK={sdk}", f"-DFIRST_API={first}"]
    build_runtime(runtime, "-DTHRESHOLD", *flags)
    libs = stage_libraries(runtime, (ANDROID / "runtime/lib64/bionic", ("libm",)),
                           (vendor / "lib64", ("libvkservice", "libbase")),
                           (system / "lib64", PLATFORM))
    # Never package either real backend. Fail closed even without the sandbox.
    for name, options in [("libstork_shared.so", []), ("libteecl.so", ["-DTEE_DOUBLE"])]:
        compile_arm(MODEM / "vault-boundary.c", runtime / name, "-shared", "-fPIC",
                    "-nostdlib", "-fno-stack-protector", "-Wl,-soname," + name,
                    *flags, *options, "/out/libc.so")
        (runtime / name).rename(libs / name)
    manifest(dest, {"identity", "linker64"})


def build_integrity(dest):
    audit_script(dest, "integrity-audit", "tee_identity_guest", "tee_vault_hash")
    runtime = dest / "runtime"
    libs = stage_libraries(runtime, (ANDROID / "runtime/lib64/bionic", ("libc", "libm", "libdl")),
                           (SYSTEM / "lib64", (*PLATFORM, "libbase")))
    (runtime / "empty").touch()
    shutil.copy(ANDROID / "runtime/bin/linker64", runtime)
    # Keep the actual vendor files on their original filesystem.
    originals = ["libvkservice.so", "libstork_shared.so", "libteecl.so"]
    (runtime / "vendor.sha256").write_text("".join(
        f"{digest(VENDOR / 'lib64' / name)}  {name}\n" for name in originals))
    paths = ["/system/bin/linker64", *("/vendor/lib64/" + name for name in originals),
             *("/system/lib64/" + f.name for f in sorted(libs.iterdir()))]
    compile_arm(MODEM / "android-integrity.c", runtime / "identity", "-static", "-s",
                "-DREQUIRED_LIBS=" + ",".join(f'"{p}"' for p in paths))
    manifest(dest, {"identity", "linker64"})


def audit_script(dest, mode, *extra):
    scripts = dest / "modem"
    scripts.mkdir(parents=True)
    # Pin the mode before validating argv. Never ship the full stage dispatcher.
    script = scripts / "android-root.sh"
    integrity = mode == "integrity-audit"
    script.write_text("\n".join((
        "#!/bin/sh", "# SPDX-License-Identifier: GPL-3.0-or-later",
        "set -eu", "umask 077", "ulimit -c 0", f"mode={mode}", "tee_level=$mode",
        *(['repo=$(CDPATH="" cd -- "$(dirname -- "$0")/.." && pwd)'] if extra else []),
        *functions("android-root.sh", "fail", "swap_off", "audit_checks"),
        *functions("android-tee-host.sh", "tee_approval", *([] if integrity else ["tee_boot_audit"]), *extra),
        'audit_checks "$@"',
        *(['(cd "$repo" && sha256sum --strict --status -c SHA256SUMS) || fail "kit mismatch"']
          if extra else []),
        "tee_identity_guest </dev/null 2>/dev/null" if integrity else "tee_boot_audit", "",
    )))
    subprocess.run(["sh", "-n", script], check=True)


def build_gps(dest):
    """Ship a single passive command. No service or Android guest is included."""
    radio = "android-radio-host.sh"
    cp_state, = (line for line in (MODEM / radio).read_text().splitlines()
                 if line.startswith("cp_state=/sys/"))
    script = dest / "modem/android-root.sh"
    script.parent.mkdir(parents=True)
    script.write_text("\n".join((
        "#!/bin/sh", "set -eu", "export LC_ALL=C", "ulimit -c 0",
        '[ "$#" = 1 ] && [ "$1" = gps-audit ] || exit 2',
        cp_state, *functions(radio, "cp_status"),
        *functions("android-root.sh", "swap_off"),
        (MODEM / "android-gps-host.sh").read_text(),
        "gps_audit 2>/dev/null", "",
    )))
    subprocess.run(["sh", "-n", script], check=True)
    manifest(dest, set())


def build_compare(dest):
    dest.mkdir()
    compile_arm(MODEM / "vk-compare.c", dest / "vk-compare", "-static", "-s")
    manifest(dest, {"vk-compare"})


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def manifest(dest, executables):
    files = sorted(p for p in dest.rglob("*") if p.is_file())
    for p in files:
        p.chmod(0o555 if p.name in executables else 0o444)
    (dest / "SHA256SUMS").write_text("".join(
        f"{digest(p)}  {p.relative_to(dest)}\n" for p in files))


def normalize(info):
    info.uid = info.gid = info.mtime = 0
    info.uname = info.gname = ""
    return info


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--compare", dest="build", action="store_const", const=build_compare)
    mode.add_argument("--integrity", dest="build", action="store_const", const=build_integrity)
    mode.add_argument("--dry-run", dest="build", action="store_const", const=build_dry_run)
    mode.add_argument("--boot", dest="build", action="store_const", const=build_boot)
    mode.add_argument("--gps", dest="build", action="store_const", const=build_gps)
    parser.set_defaults(build=build)
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    target = args.target
    with tempfile.TemporaryDirectory() as temp:
        kit = Path(temp) / target.name.removesuffix(".tar.gz")
        args.build(kit)
        with target.open("xb") as output, gzip.GzipFile(
                filename="", fileobj=output, mode="wb", mtime=0) as compressed:
            with tarfile.open(fileobj=compressed, mode="w") as archive:
                archive.add(kit, arcname=kit.name, filter=normalize)

#!/usr/bin/env python3
"""Build the boot, init_boot and vbmeta images of the Galaxy Tab S10 FE boot probe.

The tool only reads and writes ordinary files; it never talks to a device.
See tools/README.md for usage.
"""

import argparse
import dataclasses
import hashlib
import io
import os
import re
import stat
import struct
import subprocess
import sys
import tarfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

# Android boot image, header version 4 (little endian).
BOOT_MAGIC = b"ANDROID!"
BOOT_HEADER_VERSION = 4
# magic, kernel_size, ramdisk_size, os_version, header_size, reserved[4],
# header_version, cmdline, signature_size
BOOT_HEADER = struct.Struct("<8s4I4II1536sI")
PAGE_SIZE = 4096
BOOT_PARTITION_SIZE = 64 * 1024 * 1024
INIT_BOOT_PARTITION_SIZE = 16 * 1024 * 1024
# Linux arm64 Image header: the magic and where it is.
ARM64_IMAGE_MAGIC = b"ARM\x64"
ARM64_IMAGE_MAGIC_OFFSET = 56
SAMSUNG_SIGNATURE_MAGIC = b"SignerVer"
SAMSUNG_SIGNATURE_NAME_SIZE = len(SAMSUNG_SIGNATURE_MAGIC) + 2  # two version digits

# Android Verified Boot (big endian).
AVB_MAGIC = b"AVB0"
AVB_HEADER_SIZE = 256
AVB_FLAGS = struct.Struct(">I")
AVB_FLAGS_OFFSET = 120
AVB_FLAG_NAMES = {1: "HASHTREE_DISABLED", 2: "VERIFICATION_DISABLED"}
AVB_ALL_DISABLED = sum(AVB_FLAG_NAMES)
AVB_FOOTER_MAGIC = b"AVBf"
AVB_FOOTER_SIZE = 64

# cpio "newc": the magic, then 13 fields of 8 hexadecimal digits: ino, mode, uid,
# gid, nlink, mtime, filesize, devmajor, devminor, rdevmajor, rdevminor, namesize,
# check.
CPIO_MAGIC = b"070701"
CPIO_HEADER = struct.Struct("6s" + "8s" * 13)
CPIO_ALIGNMENT = 4
CPIO_TRAILER = "TRAILER!!!"
UINT32_MAX = 0xFFFFFFFF

# Ramdisk compression formats, by magic.
LZ4_LEGACY_MAGIC = bytes.fromhex("02214c18")
COMPRESSION_MAGICS = {
    LZ4_LEGACY_MAGIC: "lz4-legacy",
    bytes.fromhex("04224d18"): "lz4-frame",
    bytes.fromhex("1f8b"): "gzip",
    bytes.fromhex("28b52ffd"): "zstd",
    CPIO_MAGIC: "none",
}
LZ4_COMPRESS = ("lz4", "-l", "-12", "--favor-decSpeed", "-c")
LZ4_DECOMPRESS = ("lz4", "-dc")

# Ramdisk description: the fields of each kind of line (gen_init_cpio syntax).
SPEC_FIELDS = {
    "dir": ("name", "mode", "uid", "gid"),
    "file": ("name", "source", "mode", "uid", "gid"),
    "nod": ("name", "mode", "uid", "gid", "type", "major", "minor"),
    "slink": ("name", "target", "mode", "uid", "gid"),
}
DEVICE_TYPES = {"b": stat.S_IFBLK, "c": stat.S_IFCHR}

# Names accepted in the archive for Odin.
TAR_ALLOWED_NAMES = ("init_boot.img", "vbmeta.img")
TAR_FORBIDDEN_PREFIXES = (
    "sboot", "bootloader", "bl", "cm", "modem", "param", "up_param", "efs", "sec_efs",
)
TAR_FORBIDDEN_SUBSTRING = "pit"


class ImageError(Exception):
    """An input that cannot be used, or an output that failed its check."""


def align(offset, alignment):
    return (offset + alignment - 1) // alignment * alignment


# --- Android boot image -----------------------------------------------------


@dataclass(frozen=True)
class BootHeader:
    kernel_size: int
    ramdisk_size: int
    os_version: int
    header_size: int
    reserved: tuple[int, int, int, int]
    header_version: int
    cmdline: bytes
    signature_size: int

    @classmethod
    def parse(cls, data):
        if len(data) < BOOT_HEADER.size or not data.startswith(BOOT_MAGIC):
            raise ImageError("not an Android boot image")
        (_, kernel_size, ramdisk_size, os_version, header_size, *reserved,
         header_version, cmdline, signature_size) = BOOT_HEADER.unpack_from(data)
        if header_version != BOOT_HEADER_VERSION:
            raise ImageError(f"Android boot image with header version {header_version}, "
                             f"only {BOOT_HEADER_VERSION} is supported")
        if header_size != BOOT_HEADER.size:
            raise ImageError(f"unexpected boot header size {header_size}")
        return cls(kernel_size, ramdisk_size, os_version, header_size, tuple(reserved),
                   header_version, cmdline, signature_size)

    def pack(self):
        return BOOT_HEADER.pack(
            BOOT_MAGIC, self.kernel_size, self.ramdisk_size, self.os_version,
            self.header_size, *self.reserved, self.header_version, self.cmdline,
            self.signature_size)

    @property
    def ramdisk_offset(self):
        return PAGE_SIZE + align(self.kernel_size, PAGE_SIZE)

    @property
    def ramdisk_end(self):
        return self.ramdisk_offset + self.ramdisk_size

    @property
    def os_release(self):
        version = self.os_version >> 11
        return f"{version >> 14}.{version >> 7 & 0x7F}.{version & 0x7F}"

    @property
    def os_patch_level(self):
        level = self.os_version & 0x7FF
        return f"{2000 + (level >> 4)}-{level & 0xF:02}"


def new_header(template, kernel, ramdisk):
    """The template's header, for a new kernel and ramdisk and without signatures."""
    return dataclasses.replace(BootHeader.parse(template), kernel_size=len(kernel),
                               ramdisk_size=len(ramdisk), signature_size=0)


def rebuild_boot_image(template, partition_size, kernel=b"", ramdisk=b""):
    """Put a kernel and a ramdisk behind the template's header and zero the rest."""
    if len(template) != partition_size:
        raise ImageError(f"the template is {len(template)} bytes long, not the partition "
                         f"size ({partition_size})")
    header = new_header(template, kernel, ramdisk)
    if header.ramdisk_end > len(template):
        raise ImageError(f"the payload ({len(kernel) + len(ramdisk)} bytes) does not fit in "
                         "the image")
    image = header.pack().ljust(PAGE_SIZE, b"\0") + kernel
    image = image.ljust(header.ramdisk_offset, b"\0") + ramdisk
    return image.ljust(len(template), b"\0")


def check_boot_image(image, template, kernel=b"", ramdisk=b""):
    """Check a written image against what went into it."""
    header = BootHeader.parse(image)
    if header != new_header(template, kernel, ramdisk) or len(image) != len(template):
        raise ImageError("check failed: wrong header or image size")
    kernel_end = PAGE_SIZE + len(kernel)
    if (image[PAGE_SIZE:kernel_end] != kernel
            or any(image[kernel_end:header.ramdisk_offset])
            or image[header.ramdisk_offset:header.ramdisk_end] != ramdisk
            or any(image[header.ramdisk_end:])):
        raise ImageError("check failed: wrong image contents")


def build_init_boot(template, ramdisk):
    """An init_boot image: the template's header and a ramdisk."""
    if BootHeader.parse(template).kernel_size:
        raise ImageError("the template contains a kernel: it is not an init_boot image")
    if compression_name(ramdisk) != COMPRESSION_MAGICS[LZ4_LEGACY_MAGIC]:
        raise ImageError("the ramdisk is not compressed in the legacy LZ4 format")
    return rebuild_boot_image(template, INIT_BOOT_PARTITION_SIZE, ramdisk=ramdisk)


def check_init_boot(image, template, ramdisk):
    """Check a written image; returns the entries of its ramdisk."""
    check_boot_image(image, template, ramdisk=ramdisk)
    return read_cpio(lz4_decompress(ramdisk))


def build_boot(template, kernel):
    """A boot image: the template's header and an uncompressed arm64 kernel."""
    header = BootHeader.parse(template)
    if not header.kernel_size or header.ramdisk_size:
        raise ImageError("the template is not a boot image with a kernel and no ramdisk")
    if not kernel.startswith(ARM64_IMAGE_MAGIC, ARM64_IMAGE_MAGIC_OFFSET):
        raise ImageError("the kernel is not an uncompressed arm64 Image")
    return rebuild_boot_image(template, BOOT_PARTITION_SIZE, kernel=kernel)


# --- vbmeta -----------------------------------------------------------------


def read_vbmeta_flags(data):
    if len(data) < AVB_HEADER_SIZE or not data.startswith(AVB_MAGIC):
        raise ImageError("not a vbmeta image")
    return AVB_FLAGS.unpack_from(data, AVB_FLAGS_OFFSET)[0]


def disable_vbmeta(data):
    flags = read_vbmeta_flags(data)
    if flags not in (0, AVB_ALL_DISABLED):
        raise ImageError(f"unexpected flags value {flags} in the vbmeta image")
    result = bytearray(data)
    AVB_FLAGS.pack_into(result, AVB_FLAGS_OFFSET, AVB_ALL_DISABLED)
    return bytes(result)


def check_vbmeta(image, source):
    """Only the lowest byte of the (big endian) flags may differ from the source."""
    flags_byte = AVB_FLAGS_OFFSET + AVB_FLAGS.size - 1
    same_rest = (image[:flags_byte] == source[:flags_byte]
                 and image[flags_byte + 1:] == source[flags_byte + 1:])
    if not same_rest or read_vbmeta_flags(image) != AVB_ALL_DISABLED:
        raise ImageError("check failed: more than the flags changed")


# --- cpio and compression ---------------------------------------------------


@dataclass(frozen=True)
class CpioEntry:
    name: str
    mode: int  # file type and permissions
    uid: int
    gid: int
    rdev_major: int = 0
    rdev_minor: int = 0
    data: bytes = b""  # file contents or symbolic link target


def pad_cpio(data):
    return data.ljust(align(len(data), CPIO_ALIGNMENT), b"\0")


def pack_cpio_entry(entry, inode):
    name = os.fsencode(entry.name) + b"\0"
    links = 2 if stat.S_ISDIR(entry.mode) else 1
    fields = (inode, entry.mode, entry.uid, entry.gid, links, 0, len(entry.data), 0, 0,
              entry.rdev_major, entry.rdev_minor, len(name), 0)
    if max(fields) > UINT32_MAX:
        raise ImageError(f"{entry.name}: too large for a cpio archive")
    header = CPIO_HEADER.pack(CPIO_MAGIC, *(b"%08X" % field for field in fields))
    return pad_cpio(header + name) + pad_cpio(entry.data)


def write_cpio(entries):
    trailer = CpioEntry(CPIO_TRAILER, 0, 0, 0)
    return b"".join(pack_cpio_entry(entry, inode)
                    for inode, entry in enumerate([*entries, trailer], start=1))


def read_cpio(data):
    entries = []
    offset = 0
    while True:
        if len(data) < offset + CPIO_HEADER.size:
            raise ImageError("truncated cpio archive")
        magic, *digits = CPIO_HEADER.unpack_from(data, offset)
        if magic != CPIO_MAGIC:
            raise ImageError(f"bad cpio magic at offset {offset}")
        try:
            (_, mode, uid, gid, _, _, size, _, _, rdev_major, rdev_minor, name_size,
             _) = (int(field, 16) for field in digits)
        except ValueError:
            raise ImageError(f"bad cpio header at offset {offset}") from None
        name_start = offset + CPIO_HEADER.size
        name_end = name_start + name_size
        data_start = align(name_end, CPIO_ALIGNMENT)
        data_end = data_start + size
        if data_end > len(data):
            raise ImageError("truncated cpio archive")
        name = os.fsdecode(data[name_start:name_end].rstrip(b"\0"))
        offset = align(data_end, CPIO_ALIGNMENT)
        if name == CPIO_TRAILER:
            if any(data[offset:]):
                raise ImageError("unexpected data after the end of the cpio archive")
            return entries
        entries.append(CpioEntry(name, mode, uid, gid, rdev_major, rdev_minor,
                                 data[data_start:data_end]))


def compression_name(data):
    for magic, name in COMPRESSION_MAGICS.items():
        if data.startswith(magic):
            return name
    return "unknown"


def run_lz4(command, data):
    try:
        return subprocess.run(command, input=data, capture_output=True, check=True).stdout
    except FileNotFoundError:
        raise ImageError("the lz4 command is not installed") from None
    except subprocess.CalledProcessError as exc:
        reason = exc.stderr.decode(errors="replace").strip() or "no reason given"
        raise ImageError(f"lz4 failed with status {exc.returncode}: {reason}") from None


def lz4_compress(data):
    return run_lz4(LZ4_COMPRESS, data)


def lz4_decompress(data):
    return run_lz4(LZ4_DECOMPRESS, data)


# --- ramdisk description ----------------------------------------------------


def parse_number(field, text, base=10, maximum=UINT32_MAX):
    digits = "[0-7]+" if base == 8 else "[0-9]+"
    if not re.fullmatch(digits, text) or int(text, base) > maximum:
        raise ImageError(f"invalid {field} '{text}'")
    return int(text, base)


def parse_spec_line(line, base_dir, build_files=None):
    kind, *values = line.split()
    names = SPEC_FIELDS.get(kind)
    if names is None or len(values) != len(names):
        raise ImageError(f"unrecognised line '{line.strip()}'")
    fields = dict(zip(names, values))

    name = fields["name"]
    if name == CPIO_TRAILER or any(part in ("", ".", "..") for part in name.split("/")):
        raise ImageError(f"invalid name '{name}': it must be relative, without '.', '..' "
                         "or empty components")
    permissions = parse_number("mode", fields["mode"], base=8, maximum=0o7777)
    uid = parse_number("uid", fields["uid"])
    gid = parse_number("gid", fields["gid"])

    if kind == "dir":
        return CpioEntry(name, stat.S_IFDIR | permissions, uid, gid)
    if kind == "slink":
        return CpioEntry(name, stat.S_IFLNK | permissions, uid, gid,
                         data=os.fsencode(fields["target"]))
    if kind == "file":
        source = Path(fields["source"])
        if build_files is not None and source.parts[:1] == ("build",):
            if name not in build_files:
                raise ImageError(f"missing build file '{name}' in the source ramdisk")
            return CpioEntry(name, stat.S_IFREG | permissions, uid, gid, data=build_files[name])
        source = base_dir / source
        if not source.is_file():
            raise ImageError(f"source file '{source}' does not exist")
        return CpioEntry(name, stat.S_IFREG | permissions, uid, gid,
                         data=source.read_bytes())
    if fields["type"] not in DEVICE_TYPES:
        raise ImageError(f"invalid device type '{fields['type']}'")
    return CpioEntry(name, DEVICE_TYPES[fields["type"]] | permissions, uid, gid,
                     parse_number("major", fields["major"]),
                     parse_number("minor", fields["minor"]))


def parse_spec(text, base_dir, build_files=None):
    """Turn a ramdisk description into cpio entries, in the same order."""
    entries = {}
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        try:
            entry = parse_spec_line(line, base_dir, build_files)
            if entry.name in entries:
                raise ImageError(f"duplicate name '{entry.name}'")
            parent = str(PurePosixPath(entry.name).parent)
            if parent != "." and not (
                    parent in entries and stat.S_ISDIR(entries[parent].mode)):
                raise ImageError(f"parent directory '{parent}' of '{entry.name}' is not "
                                 "declared on an earlier line")
        except ImageError as exc:
            raise ImageError(f"line {number}: {exc}") from None
        entries[entry.name] = entry
    return list(entries.values())


def load_spec(path, extra=None, reuse_build_from=None):
    text = os.fsdecode(read_input(path))
    if extra is not None:
        text += "\n" + os.fsdecode(read_input(extra))
    build_files = None
    if reuse_build_from is not None:
        image = read_input(reuse_build_from)
        header = BootHeader.parse(image)
        packed = image[header.ramdisk_offset:header.ramdisk_end]
        build_files = {entry.name: entry.data for entry in read_cpio(lz4_decompress(packed))
                       if stat.S_ISREG(entry.mode)}
    try:
        return parse_spec(text, path.parent, build_files)
    except ImageError as exc:
        raise ImageError(f"{path}: {exc}") from None


# --- archive for Odin -------------------------------------------------------


def check_tar_names(names, extra_allowed):
    for index, name in enumerate(names):
        folded = name.lower()
        if folded.startswith(TAR_FORBIDDEN_PREFIXES) or TAR_FORBIDDEN_SUBSTRING in folded:
            raise ImageError(f"'{name}' belongs to a partition that must never be written "
                             "with this tool")
        if name not in TAR_ALLOWED_NAMES and name not in extra_allowed:
            raise ImageError(f"'{name}' is not an expected image name "
                             f"(use --allow {name} if you are sure)")
        if name in names[:index]:
            raise ImageError(f"duplicate image name '{name}'")


def build_tar(images):
    """Reproducible ustar archive from (name, data) pairs."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for name, data in images:
            member = tarfile.TarInfo(name)  # date, owner and group default to zero
            member.mode = 0o644
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))
    return buffer.getvalue()


def read_tar(data):
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as archive:
        return [(member.name, archive.extractfile(member).read()) for member in archive]


# --- files ------------------------------------------------------------------


def read_input(path):
    if not path.is_file():
        raise ImageError(f"{path}: no such file")
    return path.read_bytes()


def digest_lines(data):
    return [f"size: {len(data)}", f"sha256: {hashlib.sha256(data).hexdigest()}"]


def write_output(output, data, inputs, check):
    """Write a new file, passing what was written to `check` before naming it."""
    if any(output.resolve() == path.resolve() for path in inputs):
        raise ImageError(f"{output}: the output is also an input")
    if os.path.lexists(output):
        raise ImageError(f"{output}: already exists, not overwriting it")
    temporary = output.with_name(f".{output.name}.{os.getpid()}.tmp")
    with open(temporary, "xb") as stream:
        try:
            stream.write(data)
            stream.close()
            written = temporary.read_bytes()
            check(written)
            temporary.rename(output)
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
    print("\n".join([f"written: {output}", *digest_lines(written)]))


# --- commands ---------------------------------------------------------------


def find_block(data, start, magic):
    """First page boundary from `start` on where `magic` is found, or None."""
    return next((offset for offset in range(align(start, PAGE_SIZE), len(data), PAGE_SIZE)
                 if data.startswith(magic, offset)), None)


def describe_boot(data):
    header = BootHeader.parse(data)
    ramdisk = data[header.ramdisk_offset:header.ramdisk_end]
    signature = find_block(data, header.ramdisk_end, SAMSUNG_SIGNATURE_MAGIC)
    if signature is None:
        samsung = "absent"
    else:
        name = data[signature:signature + SAMSUNG_SIGNATURE_NAME_SIZE]
        samsung = f"{name.decode(errors='replace')} at offset {signature}"
    avb = find_block(data, header.ramdisk_end, AVB_MAGIC)
    footer = len(data) - AVB_FOOTER_SIZE
    has_footer = data.startswith(AVB_FOOTER_MAGIC, footer)
    return [
        f"type: Android boot image, header version {header.header_version}",
        f"header size: {header.header_size}",
        f"kernel size: {header.kernel_size}",
        f"ramdisk size: {header.ramdisk_size}",
        f"ramdisk offset: {header.ramdisk_offset}",
        f"ramdisk compression: {compression_name(ramdisk) if ramdisk else 'no ramdisk'}",
        f"os version: {header.os_release}",
        f"os patch level: {header.os_patch_level}",
        f"command line: '{header.cmdline.rstrip(bytes(1)).decode(errors='replace')}'",
        f"signature size: {header.signature_size}",
        f"Samsung signature: {samsung}",
        f"AVB block: {'absent' if avb is None else f'at offset {avb}'}",
        f"AVB footer: {f'at offset {footer}' if has_footer else 'absent'}",
    ]


def describe_vbmeta(data):
    flags = read_vbmeta_flags(data)
    names = [name for bit, name in AVB_FLAG_NAMES.items() if flags & bit]
    if flags & ~AVB_ALL_DISABLED:
        names.append("unknown bits")
    return ["type: vbmeta", f"flags: {flags} ({' + '.join(names) or 'verification enabled'})"]


def describe(data):
    describers = {BOOT_MAGIC: describe_boot, AVB_MAGIC: describe_vbmeta}
    for magic, describer in describers.items():
        if data.startswith(magic):
            try:
                return describer(data)
            except ImageError as exc:
                return [f"type: other ({exc})"]
    return ["type: other"]


def command_info(args):
    data = read_input(args.image)
    print("\n".join([f"file: {args.image}", *digest_lines(data), *describe(data)]))


def command_ramdisk(args):
    entries = load_spec(args.spec, args.extra_spec, args.reuse_build_from)
    archive = write_cpio(entries)
    compressed = args.compress == "lz4"

    def check(written):
        if read_cpio(lz4_decompress(written) if compressed else written) != entries:
            raise ImageError("check failed: the ramdisk does not match its description")

    write_output(args.output, lz4_compress(archive) if compressed else archive,
                 [path for path in (args.spec, args.extra_spec, args.reuse_build_from) if path], check)


def command_init_boot(args):
    template = read_input(args.template)
    if args.spec:
        ramdisk = lz4_compress(write_cpio(load_spec(args.spec)))
    else:
        ramdisk = read_input(args.ramdisk)
    write_output(args.output, build_init_boot(template, ramdisk),
                 [args.template, args.spec or args.ramdisk],
                 lambda written: check_init_boot(written, template, ramdisk))


def command_boot(args):
    template = read_input(args.template)
    kernel = read_input(args.kernel)
    write_output(args.output, build_boot(template, kernel), [args.template, args.kernel],
                 lambda written: check_boot_image(written, template, kernel=kernel))


def command_kernel(args):
    image = read_input(args.image)
    header = BootHeader.parse(image)
    kernel = image[PAGE_SIZE:PAGE_SIZE + header.kernel_size]
    if len(kernel) != header.kernel_size or not kernel.startswith(ARM64_IMAGE_MAGIC, ARM64_IMAGE_MAGIC_OFFSET):
        raise ImageError("the boot payload is not a complete uncompressed arm64 Image")
    sys.stdout.buffer.write(kernel)


def command_vbmeta_disable(args):
    source = read_input(args.image)
    write_output(args.output, disable_vbmeta(source), [args.image],
                 lambda written: check_vbmeta(written, source))


def command_tar(args):
    check_tar_names([path.name for path in args.images], args.allow)
    images = [(path.name, read_input(path)) for path in args.images]
    for path, (_, data) in zip(args.images, images):
        if not data:
            raise ImageError(f"{path}: the file is empty")

    def check(written):
        if read_tar(written) != images:
            raise ImageError("check failed: the archive does not match the images")

    write_output(args.output, build_tar(images), args.images, check)


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(required=True, metavar="command")

    def add_command(name, function, summary, writes=True, **options):
        command = commands.add_parser(name, help=summary, description=summary, **options)
        command.set_defaults(function=function)
        if writes:
            command.add_argument("-o", "--output", type=Path, required=True,
                                 help="file to create; it must not exist")
        return command

    command = add_command("info", command_info, "describe an image", writes=False)
    command.add_argument("image", type=Path)

    command = add_command("ramdisk", command_ramdisk, "build a ramdisk from a description")
    command.add_argument("--spec", type=Path, required=True, help="ramdisk description")
    command.add_argument("--extra-spec", type=Path, help="entries appended to the main description")
    command.add_argument("--reuse-build-from", type=Path, help="take build/ files from a previous init_boot image")
    command.add_argument("--compress", choices=("lz4", "none"), default="lz4",
                         help="compression (default: %(default)s, legacy format)")

    command = add_command("init-boot", command_init_boot, "build an init_boot image")
    command.add_argument("--template", type=Path, required=True, help="stock init_boot image")
    source = command.add_mutually_exclusive_group(required=True)
    source.add_argument("--spec", type=Path, help="ramdisk description")
    source.add_argument("--ramdisk", type=Path, help="ramdisk, already in legacy LZ4 format")

    command = add_command("boot", command_boot, "build a boot image")
    command.add_argument("--template", type=Path, required=True, help="stock boot image")
    command.add_argument("--kernel", type=Path, required=True,
                         help="kernel, as an uncompressed arm64 Image")

    command = add_command("kernel", command_kernel, "write the uncompressed boot kernel to stdout", writes=False)
    command.add_argument("image", type=Path)

    command = add_command("vbmeta-disable", command_vbmeta_disable,
                          "copy a vbmeta image with verification disabled")
    command.add_argument("image", type=Path, help="stock vbmeta image")

    command = add_command(
        "tar", command_tar, "pack images into an archive for Odin",
        epilog=f"Accepted names: {', '.join(TAR_ALLOWED_NAMES)}. Never accepted, not even "
               f"with --allow: names starting with {', '.join(TAR_FORBIDDEN_PREFIXES)} or "
               f"containing '{TAR_FORBIDDEN_SUBSTRING}'.")
    command.add_argument("images", type=Path, nargs="+", metavar="image")
    command.add_argument("--allow", action="append", default=[], metavar="name",
                         help="accept one more image name (repeatable)")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        args.function(args)
    except (ImageError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

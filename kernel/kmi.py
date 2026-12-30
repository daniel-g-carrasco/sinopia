#!/usr/bin/env python3
"""Interface between kernel and modules (KMI) of the Tab S10 FE: exported symbols and their CRCs.

The kernel accepts a module only if, for every symbol the module uses, the CRC written
in the module equals the kernel's (CONFIG_MODVERSIONS). The CRC changes when the shape
of the types the symbol touches changes: so it tells whether a kernel rebuilt with
other options can still load the vendor modules.

    kmi.py modules <directory>...        symbols requested by the .ko files (section __versions)
    kmi.py image <Image>                 symbols exported by an uncompressed arm64 image
    kmi.py providers <modules> <symvers path>...  exports owned by the named modules
    kmi.py compare <kernel> <modules>... which requests of the modules the kernel does not meet
    kmi.py order <kernel> --phase <name> <list> <dir> ...  replay loads from the packed files
    kmi.py diff <kernel> <kernel>        exported symbols that change between two kernels

<kernel> is the output of "image" or a Module.symvers; <modules> the output of "modules".
"""
import argparse
import collections
import struct
import sys
from pathlib import Path

KSYMTAB_ENTRY = 12  # three 32-bit relative offsets: value, name, namespace
STRINGS_SPAN = 4 << 20  # the names come after the tables, within a few megabytes
VERSION_ENTRY = 64  # a 64-bit CRC plus 56 bytes of name
ELF_SYMBOL = struct.Struct("<IBBHQQ")
ARM64_MODULE = (1, 183)  # ET_REL, EM_AARCH64
PROBE = "kmalloc_trace"  # a symbol every kernel exports, used to find the table
NAME_BYTES = frozenset(b"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.")


def elf_sections(data):
    if data[:4] != b"\x7fELF" or data[4] != 2 or data[5] != 1:
        raise ValueError("not a 64-bit little-endian ELF")
    shoff, = struct.unpack_from("<Q", data, 0x28)
    shentsize, shnum, shstrndx = struct.unpack_from("<HHH", data, 0x3A)
    heads = [struct.unpack_from("<IIQQQQIIQQ", data, shoff + i * shentsize) for i in range(shnum)]
    names = heads[shstrndx][4]
    for head in heads:
        end = data.index(b"\0", names + head[0])
        yield data[names + head[0]:end].decode(), data[head[4]:head[4] + head[5]]


def module_info(path):
    return module_metadata(elf_sections(path.read_bytes()))


def module_metadata(sections):
    versions, modinfo = {}, {}
    for name, body in sections:
        if name == "__versions":
            for off in range(0, len(body), VERSION_ENTRY):
                crc, = struct.unpack_from("<Q", body, off)
                symbol = body[off + 8:off + VERSION_ENTRY].split(b"\0", 1)[0].decode()
                versions[symbol] = f"{crc:08x}"
        elif name == ".modinfo":
            for item in body.split(b"\0"):
                key, sep, value = item.decode(errors="replace").partition("=")
                if sep:
                    modinfo.setdefault(key, value)
    return versions, modinfo


def elf_symbols(sections):
    strings = sections[".strtab"]
    for name, info, _, index, value, _ in ELF_SYMBOL.iter_unpack(sections[".symtab"]):
        if name:
            yield strings[name:strings.index(b"\0", name)].decode(), info, index, value


def required_imports(sections):
    """The loader permits unresolved weak symbols. Other imports need versions."""
    for name, info, index, _ in elf_symbols(sections):
        if index == 0 and info >> 4 != 2:  # SHN_UNDEF, STB_WEAK
            yield name


def module_exports(sections):
    """Read the CRC at each __crc_* symbol in the packed module."""
    crc_tables = {index: body for index, (name, body) in enumerate(sections)
                  if name in ("__kcrctab", "__kcrctab_gpl")}
    exports, crcs = set(), {}
    for name, _, index, offset in elf_symbols(dict(sections)):
        if name.startswith("__ksymtab_") and index:
            exports.add(name.removeprefix("__ksymtab_"))
        elif name.startswith("__crc_") and index in crc_tables:
            crc, = struct.unpack_from("<I", crc_tables[index], offset)
            crcs[name.removeprefix("__crc_")] = f"{crc:08x}"
    if exports != crcs.keys():
        raise ValueError("export names differ from the CRC table")
    return crcs


def cmd_modules(args):
    seen = set()
    failed = False
    for directory in args.directories:
        for path in sorted(Path(directory).rglob("*.ko")):
            data = path.read_bytes()
            sections = dict(elf_sections(data))
            versions, modinfo = module_metadata(sections.items())
            vermagic = modinfo.get("vermagic", "?")
            release = vermagic.partition(" ")[0]
            if args.release_suffix and not release.endswith(args.release_suffix):
                continue
            if args.verify_vermagic:
                problems = []
                if vermagic != args.verify_vermagic:
                    problems.append(f"wrong vermagic: {vermagic}")
                if struct.unpack_from("<HH", data, 16) != ARM64_MODULE:
                    problems.append("not an arm64 relocatable module")
                if path.name in seen:
                    problems.append("duplicate module name")
                absent = ({"module_layout"} | set(required_imports(sections))) - versions.keys()
                if absent:
                    problems.append(f"imports without versions: {', '.join(sorted(absent))}")
                for problem in problems:
                    print(f"{path.name}: {problem}", file=sys.stderr)
                failed |= bool(problems)
                seen.add(path.name)
            print("M", path.name, vermagic.replace(" ", "_"),
                  modinfo.get("license", "-").replace(" ", "_"), len(versions), sep="\t")
            for symbol, crc in sorted(versions.items()):
                print("S", path.name, symbol, crc, sep="\t")
    if args.verify_vermagic and not seen:
        print("no modules to verify", file=sys.stderr)
        failed = True
    return int(failed)


def name_at(image, pos):
    # the linker merges string tails: the byte before the name is not necessarily zero
    end = image.find(b"\0", pos, pos + 128)
    name = image[pos:end]
    if end < 0 or not name or not NAME_BYTES.issuperset(name):
        return None
    return name.decode()


def entry_name(image, pos):
    if pos < 0 or pos + KSYMTAB_ENTRY > len(image):
        return None
    off, = struct.unpack_from("<i", image, pos + 4)
    return name_at(image, pos + 4 + off) if 0 < off < STRINGS_SPAN else None


def image_exports(image):
    """In the kernel the tables come in a row: __ksymtab, __ksymtab_gpl, __kcrctab, __kcrctab_gpl."""
    needle = PROBE.encode() + b"\0"
    target = image.find(needle)
    while target >= 0:
        for pos in range(0, len(image) - KSYMTAB_ENTRY, 4):
            off, = struct.unpack_from("<i", image, pos + 4)
            if pos + 4 + off != target:
                continue
            first = last = pos
            while entry_name(image, first - KSYMTAB_ENTRY):
                first -= KSYMTAB_ENTRY
            while entry_name(image, last + KSYMTAB_ENTRY):
                last += KSYMTAB_ENTRY
            end = last + KSYMTAB_ENTRY
            names = [entry_name(image, p) for p in range(first, end, KSYMTAB_ENTRY)]
            crcs = struct.unpack_from(f"<{len(names)}I", image, end)
            # each table is sorted by name: the first step backwards is where the GPL one starts
            gpl = next((i for i in range(1, len(names)) if names[i] < names[i - 1]), len(names))
            return [(name, f"{crc:08x}", "EXPORT_SYMBOL" if i < gpl else "EXPORT_SYMBOL_GPL")
                    for i, (name, crc) in enumerate(zip(names, crcs))]
        target = image.find(needle, target + 1)
    raise ValueError("table of exported symbols not found")


def cmd_image(args):
    image = sys.stdin.buffer.read() if args.image == "-" else Path(args.image).read_bytes()
    for row in image_exports(image):
        print(*row, sep="\t")


def read_kernel(path):
    table = {}
    for line in Path(path).read_text().splitlines():
        parts = line.split("\t")
        if parts[0].startswith("0x"):  # Module.symvers: CRC, name, module, type
            table[parts[1]] = parts[0][2:].zfill(8)
        else:
            table[parts[0]] = parts[1]
    return table


def read_modules(paths):
    modules = collections.defaultdict(dict)
    for path in paths:
        for line in Path(path).read_text().splitlines():
            parts = line.split("\t")
            if parts[0] == "M":
                modules[parts[1]]
            if parts[0] == "S":
                modules[parts[1]][parts[2]] = parts[3]
    return modules


def cmd_providers(args):
    modules = read_modules([args.modules]).keys() - read_modules(args.exclude).keys()
    exports = {}
    for path in map(Path, args.symvers):
        for table in sorted(path.rglob("Module.symvers")) if path.is_dir() else [path]:
            for line in table.read_text().splitlines():
                crc, symbol, owner, *_ = line.split("\t")
                module = Path(owner).name + ".ko"
                if module not in modules:
                    continue
                if symbol in exports and exports[symbol] != (crc, owner):
                    print(f"duplicate module export: {symbol}", file=sys.stderr)
                    return 2
                exports[symbol] = crc, owner
    for symbol, (crc, owner) in sorted(exports.items()):
        print(crc, symbol, owner, sep="\t")


def cmd_compare(args):
    kernel = read_kernel(args.kernel)
    providers = kernel.copy()
    for path in args.providers:
        extra = read_kernel(path)
        duplicates = providers.keys() & extra.keys()
        if duplicates:
            print(f"duplicate exports: {', '.join(sorted(duplicates))}", file=sys.stderr)
            return 2
        providers.update(extra)
    reference = read_kernel(args.reference) if args.reference else {}
    modules = read_modules(args.modules)
    broken = collections.defaultdict(set)
    missing = collections.defaultdict(set)
    details = []
    for module, symbols in sorted(modules.items()):
        for symbol, crc in sorted(symbols.items()):
            actual = providers.get(symbol)
            if actual is None:
                if not args.require_all and symbol not in reference:
                    continue
                missing[symbol].add(module)
            elif actual != crc:
                broken[symbol].add(module)
            else:
                continue
            details.append(f"{module}\t{symbol}\t{crc}\t{actual or 'missing'}\n")
    needed = {symbol for symbols in modules.values() for symbol in symbols}
    hit = set().union(*broken.values(), *missing.values())
    print(f"kernel: {len(kernel)} exported symbols")
    print(f"modules: {len(modules)}, symbols requested: {len(needed)}, "
          f"of which from the kernel: {len(needed & set(kernel))}")
    print(f"symbols with a different CRC: {len(broken)}, modules that do not load: {len(hit)}")
    if args.reference:
        print(f"missing kernel symbols: {len(missing)}")
    elif args.require_all:
        print(f"symbols without a provider: {len(missing)}")
    for problems, suffix in ((broken, ""), (missing, " (missing)")):
        for symbol in sorted(problems, key=lambda s: (-len(problems[s]), s))[:args.rows]:
            print(f"  {symbol}: {len(problems[symbol])} modules{suffix}")
    if args.list:
        Path(args.list).write_text("".join(f"{module}\n" for module in sorted(hit)))
    if args.details:
        Path(args.details).write_text("module\tsymbol\texpected_crc\tcandidate_crc\n" + "".join(details))
    return 1 if details else 0


def replay_loads(kernel, phases):
    """Only a successful load adds providers to the next load's symbol table."""
    providers = kernel.copy()
    loaded = set()
    for phase, entries in phases:
        for module, requests, exports in entries:
            if module in loaded:
                yield phase, module, "already loaded", []
                continue
            errors = []
            for name, expected in sorted(requests.items()):
                actual = providers.get(name)
                if actual != expected:
                    errors.append(f"{name}: expected {expected}, found {actual or 'missing'}")
            errors.extend(f"{name}: already exported" for name in sorted(providers.keys() & exports.keys()))
            if not errors:
                loaded.add(module)
                providers.update(exports)
            yield phase, module, "rejected" if errors else "accepted", errors


def packed_loads(list_path, directory):
    for line in Path(list_path).read_text().splitlines():
        # A load list can also pass parameters after the filename.
        module = line.split()[0]
        if Path(module).name != module or not module.endswith(".ko"):
            raise ValueError(f"{list_path}: invalid module name: {module}")
        data = (Path(directory) / module).read_bytes()
        if struct.unpack_from("<HH", data, 16) != ARM64_MODULE:
            raise ValueError(f"{module}: not an arm64 relocatable module")
        sections = list(elf_sections(data))
        versions, _ = module_metadata(sections)
        imports = {"module_layout"} | set(required_imports(dict(sections)))
        if absent := imports - versions.keys():
            raise ValueError(f"{module}: imports without versions: {', '.join(sorted(absent))}")
        yield module, versions, module_exports(sections)


def cmd_order(args):
    counts = collections.Counter()
    try:
        phases = [(name, packed_loads(path, directory)) for name, path, directory in args.phase]
        for phase, module, status, errors in replay_loads(read_kernel(args.kernel), phases):
            counts[status] += 1
            print(phase, module, status, sep="\t")
            for error in errors:
                print(f"  {error}")
    except (OSError, KeyError, ValueError, struct.error) as error:
        print(f"load order: {error}", file=sys.stderr)
        return 2
    for status in ("accepted", "already loaded", "rejected"):
        print(f"{status}: {counts[status]}")
    return int(bool(counts["rejected"]))


def cmd_diff(args):
    old, new = read_kernel(args.before), read_kernel(args.after)
    changed = sorted(s for s in old if s in new and old[s] != new[s])
    print(f"before: {len(old)} symbols, after: {len(new)}")
    print(f"gone: {len(set(old) - set(new))}, new: {len(set(new) - set(old))}, "
          f"CRC changed: {len(changed)}")
    for symbol in changed[:args.rows]:
        print(f"  {symbol}")
    return 1 if changed else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    modules = commands.add_parser("modules")
    modules.add_argument("directories", nargs="+")
    release = modules.add_mutually_exclusive_group()
    release.add_argument("--release-suffix", help="only include modules with this kernel release suffix")
    release.add_argument("--verify-vermagic", help="require this version magic and versioned strong imports")
    modules.set_defaults(run=cmd_modules)
    image = commands.add_parser("image")
    image.add_argument("image")
    image.set_defaults(run=cmd_image)
    providers = commands.add_parser("providers")
    providers.add_argument("modules", help="module inventory to select by name")
    providers.add_argument("symvers", nargs="+", help="Module.symvers files or trees containing them")
    providers.add_argument("--exclude", action="append", default=[], help="module inventory to leave out")
    providers.set_defaults(run=cmd_providers)
    compare = commands.add_parser("compare")
    compare.add_argument("kernel")
    compare.add_argument("modules", nargs="+")
    compare.add_argument("--rows", type=int, default=10)
    compare.add_argument("--list", help="file to write the modules that do not load to")
    compare.add_argument("--reference", help="stock kernel exports, to detect missing exports")
    compare.add_argument("--providers", action="append", default=[], help="additional module export table")
    compare.add_argument("--require-all", action="store_true", help="require a provider for every request")
    compare.add_argument("--details", help="TSV file of each failing module, symbol and CRC pair")
    compare.set_defaults(run=cmd_compare)
    order = commands.add_parser("order")
    order.add_argument("kernel")
    order.add_argument("--phase", action="append", nargs=3, metavar=("NAME", "LIST", "DIRECTORY"), required=True)
    order.set_defaults(run=cmd_order)
    diff = commands.add_parser("diff")
    diff.add_argument("before")
    diff.add_argument("after")
    diff.add_argument("--rows", type=int, default=10)
    diff.set_defaults(run=cmd_diff)
    args = parser.parse_args()
    sys.exit(args.run(args) or 0)


if __name__ == "__main__":
    main()

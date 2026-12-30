#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Stage the rebuilt modules and make boot lists from the saved Samsung lists."""

import argparse
import shutil
import subprocess
import tarfile
from collections import defaultdict
from pathlib import Path


def lines(path):
    return [line for raw in path.read_text().splitlines() if (line := raw.split("#", 1)[0].strip())]


def module_name(value):
    return Path(value).name.removesuffix(".ko").replace("-", "_")


def dependencies(rows):
    result = {}
    for line in rows:
        name, deps = line.split(":", 1)
        result[module_name(name)] = list(map(module_name, deps.split()))
    return result


def soft_dependencies(paths, modules):
    result = defaultdict(list)
    for path in paths:
        for line in lines(path):
            kind, owner, *words = line.split()
            if kind != "softdep":
                continue
            module = module_name(owner)
            mode = None
            for word in " ".join(words).replace(":", ": ").split():
                if word in ("pre:", "post:"):
                    mode = word
                elif mode:
                    other = module_name(word)
                    pair = mode, other
                    if other in modules and other != module and pair not in result[module]:
                        result[module].append(pair)
    return result


def load_order(requested, hard, soft, loaded=()):
    order, seen, visiting = [], set(loaded), set()

    def visit(name):
        if name in seen or name in visiting or name not in hard:
            return
        visiting.add(name)
        for dep in hard[name]:
            visit(dep)
        for when, dep in soft.get(name, ()):
            if when == "pre:":
                visit(dep)
        if set(hard[name]) - seen:
            raise ValueError(f"dependencies cannot be loaded before {name}")
        order.append(name)
        seen.add(name)
        visiting.remove(name)
        for when, dep in soft.get(name, ()):
            if when == "post:":
                visit(dep)

    for name in requested:
        visit(name)
    return order


def stage(args):
    output = args.output
    release = (args.kernel / "include/config/kernel.release").read_text().strip()
    tree = output / "tree" / args.module_path / release
    tree.mkdir(parents=True)
    settings = dict(line.split("=", 1) for line in lines(args.kernel / ".config") if "=" in line)
    sign = [args.kernel / "scripts/sign-file", settings["CONFIG_MODULE_SIG_HASH"].strip('"'),
            args.kernel / "certs/signing_key.pem", args.kernel / "certs/signing_key.x509"]
    modules = {}
    for root in (args.kernel, args.external):
        for path in sorted(root.rglob("*.ko")):
            name = module_name(path.name)
            if name in modules:
                raise ValueError(f"duplicate module: {path.name}")
            stripped = tree / path.name
            subprocess.run([args.strip, "--strip-debug", "-o", stripped, path], check=True)
            subprocess.run([*sign, stripped], check=True)
            modules[name] = stripped.name
    for name in ("modules.builtin", "modules.builtin.modinfo"):
        shutil.copyfile(args.kernel / name, tree / name)
    stock_order = [module_name(name) for directory in args.stock for name in lines(directory / "modules.load")]
    index_order = dict.fromkeys(stock_order + list(modules))
    (tree / "modules.order").write_text("".join(f"{modules[name]}\n" for name in index_order if name in modules))

    subprocess.run(["depmod", "-b", output / "tree", release], check=True)
    hard = dependencies(lines(tree / "modules.dep"))
    if hard.keys() != modules.keys():
        raise ValueError("depmod did not list all rebuilt modules")
    stock_deps = dependencies(line for directory in args.stock for line in lines(directory / "modules.dep"))
    soft = soft_dependencies([*(d / "modules.softdep" for d in args.stock), tree / "modules.softdep"], modules)
    stock_files = {module_name(path.name): path.name for directory in args.stock for path in directory.glob("*.ko")
                   if path.name not in args.other_release}
    active = {line.split()[0] for line in lines(args.loaded)}
    builtins = set(map(module_name, lines(tree / "modules.builtin")))
    missing = stock_files.keys() - modules.keys() - builtins
    with (output / "coverage.tsv").open("w") as report:
        print("module", "in_saved_proc_modules", "full_build", "stock_dependencies", "rebuilt_dependencies",
              sep="\t", file=report)
        for name in dict.fromkeys(stock_order + sorted(active | stock_files.keys() | modules.keys())):
            status = "module" if name in modules else "built-in" if name in builtins else "missing"
            print(stock_files.get(name, modules.get(name, name)), int(name in active), status,
                  " ".join(stock_deps.get(name, ())), " ".join(hard.get(name, ())), sep="\t", file=report)
    if missing or active - modules.keys() - builtins:
        absent = missing | (active - modules.keys() - builtins)
        raise ValueError(f"stock modules missing from the build: {', '.join(sorted(absent))}")

    roots = set(map(module_name, lines(args.bootstrap) + lines(args.protected) + lines(args.watchdog)))
    if roots - (set(stock_order) & modules.keys()):
        raise ValueError("a bootstrap module is absent from the stock load order or the rebuild")
    early = load_order((name for name in stock_order if name in roots), hard, soft)
    # Use the saved running set as the request list. In particular, loading
    # the unused GKI zram before vendor_zram would take the same sysfs class.
    requested = [name for name in stock_order if name in active] + sorted(active - set(stock_order))
    late = load_order(requested, hard, soft, early)
    stock_rank = {name: index for index, name in enumerate(stock_order, 1)}
    order = early + late
    with (output / "order.tsv").open("w") as report:
        print("load_position", "module", "phase", "stock_request_position", sep="\t", file=report)
        for index, name in enumerate(order, 1):
            print(index, modules[name], "early" if index <= len(early) else "late",
                  stock_rank.get(name, "-"), sep="\t", file=report)
    bootstrap = output / "bootstrap"
    bootstrap.mkdir()
    for name in early:
        shutil.copyfile(tree / modules[name], bootstrap / modules[name])
    for target, sequence in ((bootstrap / "modules.load", early), (tree / "modules.load", order)):
        target.write_text("".join(f"{modules[name]}\n" for name in sequence))
    print(f"{len(modules)} modules, {len(stock_files)} stock files, {len(active)} modules in the saved running system")
    print(f"{len(early)} early and {len(late)} late module loads")


def boot_plan(args):
    """Split the staged probe list without changing the existing module archive."""
    release, = lines(args.bootstrap / "release")
    dep_path = f"{args.module_path}/{release}/modules.dep"
    with tarfile.open(args.archive, "r:gz") as archive, archive.extractfile(dep_path) as source:
        hard = dependencies(source.read().decode().splitlines())
    order = lines(args.bootstrap / "modules.load")
    files = {module_name(file): file for file in order}
    protected = lines(args.protected)
    pkvm = set(map(module_name, protected))
    *prerequisites, watchdog = lines(args.watchdog)
    driver = module_name(watchdog)
    needed = set(map(module_name, prerequisites)) | set(hard[driver])
    if not (needed | pkvm | {driver}) <= files.keys():
        raise ValueError("the boot list is missing pKVM or watchdog prerequisites")
    # Keep the board's original ordering through the last watchdog prerequisite.
    # Move only the watchdog itself, and let the kernel request the EL2 modules.
    early = [file for file in order if module_name(file) not in pkvm | {driver}]
    boundary = max(i for i, file in enumerate(early, 1) if module_name(file) in needed)
    mounted_path = "/" + args.ramdisk_path
    with (args.bootstrap / "modules.dep").open("x") as output:
        loaded = set()
        for file in protected:
            name = module_name(file)
            if not set(hard[name]) <= loaded:
                raise ValueError(f"{file}: pKVM requests it before its dependencies")
            print(f"{mounted_path}/{file}:", *(f"{mounted_path}/{files[dep]}" for dep in hard[name]), file=output)
            loaded.add(name)
    (args.bootstrap / "modules.pkvm").write_text("".join(f"{file}\n" for file in protected))
    (args.bootstrap / "modules.watchdog").write_text("".join(f"{file}\n" for file in [*early[:boundary], watchdog]))
    (args.bootstrap / "modules.early").write_text("".join(f"{file}\n" for file in early[boundary:]))
    (args.bootstrap / "watchdog").write_text(f"{watchdog}\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("stage")
    plan = commands.add_parser("boot-plan")
    for command in (build, plan):
        for name in ("bootstrap", "protected", "watchdog", "module-path"):
            command.add_argument(f"--{name}", type=Path, required=True)
    for name in ("output", "kernel", "external", "strip", "loaded"):
        build.add_argument(f"--{name}", type=Path, required=True)
    build.add_argument("--other-release", action="append", default=[])
    build.add_argument("stock", nargs="+", type=Path)
    plan.add_argument("--archive", type=Path, required=True)
    plan.add_argument("--ramdisk-path", required=True)
    try:
        args = parser.parse_args()
        (stage if args.command == "stage" else boot_plan)(args)
    except (OSError, KeyError, ValueError, subprocess.CalledProcessError, tarfile.TarError) as error:
        parser.exit(1, f"module tree: {error}\n")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Apply the recorded conflict choices before the uprev fixup patches."""

import argparse
import re
import subprocess
import tempfile
from pathlib import Path


CONFLICT = re.compile(rb"^<<<<<<< [^\n]*\n(.*?)^=======\n(.*?)^>>>>>>> [^\n]*\n", re.M | re.S)


def resolve(directory, manifest):
    def git(*args):
        return subprocess.check_output(["git", "-C", directory, *args])

    choices = dict(line.split() for line in manifest.read_text().splitlines() if line and not line.startswith("#"))
    paths = git("diff", "--name-only", "--diff-filter=U", "-z").decode().split("\0")[:-1]
    if set(paths) != set(choices):
        raise ValueError(f"unexpected conflict paths: {sorted(set(paths) ^ choices.keys())}")

    for name in paths:
        path = Path(directory, name)
        choice = choices[name]
        if choice == "upstream":
            result = git("show", f":3:{name}")
        elif choice == "symbols":
            before, vendor, upstream = (git("show", f":{stage}:{name}") for stage in (1, 2, 3))
            added = set(vendor.splitlines()) - set(before.splitlines()) - set(upstream.splitlines())
            symbols = sorted(line for line in added if line.startswith(b"  ") and line.strip())
            result = upstream.rstrip() + b"\n\n# Samsung additions\n" + b"\n".join(symbols) + b"\n"
        elif choice == "line-endings":
            with tempfile.TemporaryDirectory(dir=directory) as tmp:
                inputs = []
                for stage in (2, 1, 3):
                    source = Path(tmp, str(stage))
                    source.write_bytes(git("show", f":{stage}:{name}").replace(b"\r\n", b"\n"))
                    inputs.append(source)
                result = git("merge-file", "-p", *inputs)
        else:
            original = path.read_bytes()
            count = sum(1 for _ in CONFLICT.finditer(original))
            if count != len(choice):
                raise ValueError(f"{name}: expected {len(choice)} conflict hunks, got {count}")
            hunk_choices = iter(choice)

            def select(match):
                return {"s": match[1], "g": match[2], "b": match[1] + match[2]}[next(hunk_choices)]

            result = CONFLICT.sub(select, original)
        if CONFLICT.search(result):
            raise ValueError(f"unresolved conflict in {name}")
        path.write_bytes(result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source")
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    resolve(args.source, args.manifest)


if __name__ == "__main__":
    main()

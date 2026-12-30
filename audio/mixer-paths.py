#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Read Android's mixer_paths.xml and print what it sets, as input for `amixer -s`.

    mixer-paths.py FILE init          the controls set once, outside any path
    mixer-paths.py FILE path NAME...  the controls of the named paths, nested paths included
    mixer-paths.py FILE list [TEXT]   the names of the paths (containing TEXT)

Android's audio code sets the sound card's mixer from this file; the card has no working
default. The file belongs to the tablet's firmware and is read from /vendor on the tablet.
"""

import sys
import xml.etree.ElementTree as ET


def controls(element, paths):
    """The (name, index, value) of every control under an element, in order."""
    for child in element:
        if child.tag == "path":
            yield from controls(paths[child.get("name")], paths)
        elif child.tag == "ctl":
            yield child.get("name"), child.get("id"), child.get("value")


def commands(settings):
    """One cset per control. A control set by index (id) gets its values joined in a list."""
    indexed = {}
    order = []
    for name, index, value in settings:
        if name not in indexed:
            order.append(name)
            indexed[name] = {}
        indexed[name][int(index) if index is not None else None] = value
    for name in order:
        values = indexed[name]
        if None in values:
            value = values[None]
        else:
            value = ",".join(values[i] for i in sorted(values))
        yield "cset name='%s' '%s'" % (name, value)


def main(argv):
    if len(argv) < 3 or argv[2] not in ("init", "path", "list"):
        sys.exit(__doc__)
    root = ET.parse(argv[1]).getroot()
    paths = {p.get("name"): p for p in root.findall("path")}
    if argv[2] == "list":
        for name in paths:
            if len(argv) < 4 or argv[3] in name:
                print(name)
        return
    if argv[2] == "init":
        settings = [(c.get("name"), c.get("id"), c.get("value")) for c in root if c.tag == "ctl"]
    else:
        settings = [s for name in argv[3:] for s in controls(paths[name], paths)]
    for line in commands(settings):
        print(line)


if __name__ == "__main__":
    main(sys.argv)

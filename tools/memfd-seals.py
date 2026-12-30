#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check read-only shared mappings after F_SEAL_WRITE. Run with python3 -I -B tools/memfd-seals.py."""

import errno
import fcntl
import mmap
import os
import sys


def check(fd):
    data = b"Sinopia"
    if os.write(fd, data) != len(data):
        raise RuntimeError("short memfd write")
    fcntl.fcntl(fd, fcntl.F_ADD_SEALS, fcntl.F_SEAL_WRITE)

    with mmap.mmap(fd, len(data), flags=mmap.MAP_PRIVATE, prot=mmap.PROT_READ) as private:
        if private[:] != data:
            raise RuntimeError("private read mismatch")
    try:
        with mmap.mmap(fd, len(data), flags=mmap.MAP_SHARED, prot=mmap.PROT_WRITE):
            raise RuntimeError("write seal allowed a writable shared mapping")
    except PermissionError as error:
        if error.errno != errno.EPERM:
            raise

    try:
        shared = mmap.mmap(fd, len(data), flags=mmap.MAP_SHARED, prot=mmap.PROT_READ)
    except PermissionError as error:
        if error.errno != errno.EPERM:
            raise
        print("MAP_SHARED PROT_READ: rifiutato (EPERM)")
        return 1
    with shared:
        if shared[:] != data:
            raise RuntimeError("shared read mismatch")
    print("MAP_SHARED PROT_READ: permesso")
    return 0


if __name__ == "__main__":
    try:
        descriptor = os.memfd_create("seal-test", os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
        try:
            sys.exit(check(descriptor))
        finally:
            os.close(descriptor)
    except (AttributeError, OSError, RuntimeError) as error:
        print(f"memfd test failed: {error}", file=sys.stderr)
        sys.exit(2)

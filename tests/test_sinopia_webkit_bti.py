"""Tests for web/sinopia-webkit-bti: finding and clearing the BTI bit of an ELF property note."""

import contextlib
import importlib.machinery
import importlib.util
import io
import struct
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOADER = importlib.machinery.SourceFileLoader("sinopia_webkit_bti", str(ROOT / "web" / "sinopia-webkit-bti"))
SPEC = importlib.util.spec_from_loader("sinopia_webkit_bti", LOADER)
tool = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(tool)


def library(features, machine=tool.EM_AARCH64, with_note=True):
    """A minimal ELF64 file: header, two program headers, a GNU property note with two properties."""
    other = struct.pack("<II", 0xC0008002, 8) + bytes(8)
    feature = struct.pack("<III", tool.GNU_PROPERTY_AARCH64_FEATURE_1_AND, 4, features) + bytes(4)
    desc = other + feature
    note = struct.pack("<III", 4, len(desc), tool.NT_GNU_PROPERTY_TYPE_0) + b"GNU\0" + desc
    note_offset = 64 + 2 * 56
    header = bytearray(64)
    header[:6] = b"\x7fELF\x02\x01"
    struct.pack_into("<H", header, 18, machine)
    struct.pack_into("<Q", header, 32, 64)
    struct.pack_into("<HH", header, 54, 56, 2)
    load = struct.pack("<IIQQQQQQ", 1, 5, 0, 0, 0, 4096, 4096, 4096)
    kind = tool.PT_GNU_PROPERTY if with_note else 4
    prop = struct.pack("<IIQQQQQQ", kind, 4, note_offset, note_offset, note_offset, len(note), len(note), 8)
    return bytes(header) + load + prop + note + b"code"


class UnmarkTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "libjavascriptcoregtk-6.0.so.1"

    def test_clears_only_the_bti_bit(self):
        before = library(3)
        self.path.write_bytes(before)
        self.assertTrue(tool.is_marked(self.path))
        self.assertTrue(tool.unmark(self.path))
        after = self.path.read_bytes()
        self.assertFalse(tool.is_marked(self.path))
        self.assertEqual(after, library(2))
        self.assertEqual(sum(a != b for a, b in zip(before, after)), 1)

    def test_a_second_run_changes_nothing(self):
        self.path.write_bytes(library(2))
        self.assertFalse(tool.unmark(self.path))
        self.assertEqual(self.path.read_bytes(), library(2))

    def test_leaves_other_files_alone(self):
        for content in (library(3, machine=62), library(3, with_note=False), b"not an ELF file", b""):
            self.path.write_bytes(content)
            self.assertFalse(tool.is_marked(self.path))
            self.assertFalse(tool.unmark(self.path))
            self.assertEqual(self.path.read_bytes(), content)

    def test_check_reports_without_writing(self):
        self.path.write_bytes(library(3))
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            self.assertEqual(tool.main(["--check", str(self.path)]), 1)
            self.assertEqual(self.path.read_bytes(), library(3))
            self.assertEqual(tool.main([str(self.path)]), 0)
            self.assertEqual(tool.main(["--check", str(self.path)]), 0)
        self.assertEqual([line.rsplit(": ", 1)[1] for line in said.getvalue().splitlines()],
                         ["marked for BTI", "BTI mark cleared", "not marked for BTI"])


if __name__ == "__main__":
    unittest.main()

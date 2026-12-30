"""Tests for wifi/sinopia-wifi: how the country is chosen and how a netlink attribute is packed.

Talking to the driver is not tested here: that needs the tablet.
"""

import importlib.machinery
import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOADER = importlib.machinery.SourceFileLoader("sinopia_wifi", str(ROOT / "wifi" / "sinopia-wifi"))
SPEC = importlib.util.spec_from_loader("sinopia_wifi", LOADER)
tool = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(tool)

ZONE_TAB = "# comment\nFR\t+4852+00220\tEurope/Paris\nIT\t+4154+01229\tEurope/Rome\tsome comment\n"


class CountryTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.country_file = root / "wifi-country"
        self.localtime = root / "localtime"
        self.zones = root / "zoneinfo"
        (self.zones / "Europe").mkdir(parents=True)
        (self.zones / "Europe" / "Rome").write_bytes(b"TZif")
        (self.zones / "UTC").write_bytes(b"TZif")
        (self.zones / "zone.tab").write_text(ZONE_TAB)
        saved = tool.COUNTRY_FILE, tool.LOCALTIME, tool.ZONES
        self.addCleanup(lambda: setattr(tool, "COUNTRY_FILE", saved[0]))
        self.addCleanup(lambda: setattr(tool, "LOCALTIME", saved[1]))
        self.addCleanup(lambda: setattr(tool, "ZONES", saved[2]))
        tool.COUNTRY_FILE, tool.LOCALTIME, tool.ZONES = self.country_file, self.localtime, self.zones

    def test_the_file_wins_over_the_time_zone(self):
        self.country_file.write_text("fr\n")
        self.localtime.symlink_to(self.zones / "Europe" / "Rome")
        self.assertEqual(tool.country(), "FR")

    def test_a_file_that_is_not_two_letters_gives_no_country(self):
        self.localtime.symlink_to(self.zones / "Europe" / "Rome")
        for text in ("ITA", "I", "1T", "it it"):
            self.country_file.write_text(text)
            self.assertIsNone(tool.country(), text)

    def test_without_the_file_the_time_zone_decides(self):
        self.localtime.symlink_to(self.zones / "Europe" / "Rome")
        self.assertEqual(tool.country(), "IT")
        self.country_file.write_text("  \n")
        self.assertEqual(tool.country(), "IT")

    def test_a_time_zone_without_a_country_gives_none(self):
        self.localtime.symlink_to(self.zones / "UTC")
        self.assertIsNone(tool.country())

    def test_neither_file_nor_time_zone_gives_none(self):
        self.assertIsNone(tool.country())


class AttributeTest(unittest.TestCase):
    def test_length_counts_the_header_and_padding_goes_to_four_bytes(self):
        self.assertEqual(tool.attribute(1, b"IT"), b"\x06\x00\x01\x00IT\x00\x00")
        self.assertEqual(tool.attribute(3, b"\x01\x02\x03\x04"), b"\x08\x00\x03\x00\x01\x02\x03\x04")


if __name__ == "__main__":
    unittest.main()

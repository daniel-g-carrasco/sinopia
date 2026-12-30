# SPDX-License-Identifier: GPL-3.0-or-later
"""Test the probe's storage signature, boot record and retry policy."""

import subprocess
import tempfile
import unittest
from pathlib import Path


LAYOUT = Path(__file__).resolve().parents[1] / "sonda" / "userdata-layout.sh"


def run_layout(script, *args):
    return subprocess.run(
        ["sh", "-eu", "-c", '. "$1"; shift; ' + script, "userdata", LAYOUT, *args],
        capture_output=True,
        text=True,
        check=False,
    )


class UserdataTests(unittest.TestCase):
    def test_only_the_expected_filesystem_and_label_are_accepted(self):
        for signature, status in (
            ("DEVNAME=/dev/vda1\nLABEL=sinopia\nTYPE=btrfs", 0),
            ("TYPE=btrfs\nLABEL=sinopia", 0),
            ("LABEL=sinopia\nTYPE=f2fs", 1),
            ("LABEL=sinopia\nTYPE=crypto_LUKS", 1),
            ("LABEL=sinopia-old\nTYPE=btrfs", 1),
            ("LABEL=sinopia\nTYPE=btrfs-old", 1),
            ("TYPE=btrfs\nNOTE=LABEL=sinopia", 1),
            ("", 1),
        ):
            with self.subTest(signature=signature):
                self.assertEqual(
                    run_layout('is_sinopia_signature "$1"', signature).returncode,
                    status,
                )

    def test_boot_choice(self):
        for record, default, expected in (
            ("0 0 0", "265", "265"),
            ("0 265 1", "265", "265"),
            ("0 265 2", "265", ""),
            ("265 268 1", "268", "268"),
            ("265 268 2", "268", "265"),
            ("265 265 2", "265", ""),
            ("265 268 2", "269", "269"),
            ("265 268 1", "0", "265"),
            ("265 265 2", "0", ""),
            ("265 0 0", "arbitrary", "265"),
        ):
            with self.subTest(record=record, default=default):
                with tempfile.TemporaryDirectory() as state:
                    Path(state, "boot").write_text(record + "\n")
                    result = run_layout(
                        'read_boot_state "$1"; boot_choice "$2"', state, default
                    )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), expected)

    def test_malformed_records_are_rejected(self):
        for record in (
            "", "265 268", "265 268 -1", "265 0 1",
            "265 268 0", "265 268 3", "265 268 1 extra",
        ):
            with self.subTest(record=record):
                with tempfile.TemporaryDirectory() as state:
                    Path(state, "boot").write_text(record + "\n")
                    result = run_layout('read_boot_state "$1"', state)
                self.assertNotEqual(result.returncode, 0)

    def test_the_pending_record_can_be_replaced_by_a_confirmation(self):
        with tempfile.TemporaryDirectory() as state:
            result = run_layout(
                'sync() { :; }; write_boot_state "$1" 265 268 1; '
                'write_boot_state "$1" 268 0 0; read_boot_state "$1"; '
                '[ "$good:$pending:$attempts" = 268:0:0 ]',
                state,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual([entry.name for entry in Path(state).iterdir()], ["boot"])
            self.assertEqual(Path(state, "boot").stat().st_mode & 0o777, 0o600)

"""Generate virtual keyboard input and test readiness without a tablet or an input device."""
from contextlib import contextmanager
import ctypes
import ctypes.util
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

TOOLS = Path(__file__).resolve().parents[1] / "tools"
with patch.object(sys, "path", [str(TOOLS), *sys.path]):
    from desktop_session import shell_module_links
    PROGRAM = runpy.run_path(TOOLS / "shell-attach.py")

EXPRESSION = PROGRAM["shell_attach_expression"]("/run/sinopia0123456789aba.js")


class ShellAttach(unittest.TestCase):
    def test_explicit_symbol_positions(self):
        keys = PROGRAM["key_sequence"]
        self.assertEqual(keys("lg", "us"), [(38,), (34,)])
        self.assertEqual(keys("lg", "it"), [(38,), (34,)])
        self.assertEqual(keys("()/:'", "us"), [(42, 10), (42, 11), (53,), (42, 39), (40,)])
        self.assertEqual(keys("()/:'", "it"), [(42, 9), (42, 10), (42, 8), (42, 52), (12,)])

    def test_full_line_decodes_under_standard_xkb_keymaps(self):
        library = ctypes.util.find_library("xkbcommon")
        if not library:
            self.skipTest("libxkbcommon is needed for a standalone XKB layout check")
        lib = ctypes.CDLL(library)
        pointer, integer, string = ctypes.c_void_p, ctypes.c_uint, ctypes.c_char_p

        class Rules(ctypes.Structure):
            _fields_ = [(name, string) for name in ("rules", "model", "layout", "variant", "options")]

        functions = {
            "xkb_context_new": (pointer, integer),
            "xkb_context_unref": (None, pointer),
            "xkb_keymap_new_from_names": (pointer, pointer, ctypes.POINTER(Rules), integer),
            "xkb_keymap_unref": (None, pointer),
            "xkb_state_new": (pointer, pointer),
            "xkb_state_unref": (None, pointer),
            "xkb_state_update_key": (integer, pointer, integer, integer),
            "xkb_state_key_get_one_sym": (integer, pointer, integer),
            "xkb_keysym_to_utf32": (integer, integer),
        }
        for name, (restype, *args) in functions.items():
            function = getattr(lib, name)
            function.restype = restype
            function.argtypes = args
        context = lib.xkb_context_new(0)
        self.assertTrue(context)
        try:
            for layout in ("us", "it"):
                with self.subTest(layout=layout):
                    rules = Rules(b"evdev", b"pc105", layout.encode(), None, None)
                    keymap = lib.xkb_keymap_new_from_names(context, ctypes.byref(rules), 0)
                    self.assertTrue(keymap)
                    state = lib.xkb_state_new(keymap)
                    try:
                        decoded = []
                        for *modifiers, key in PROGRAM["key_sequence"](EXPRESSION, layout):
                            for mod in modifiers:
                                lib.xkb_state_update_key(state, mod + 8, 1)
                            sym = lib.xkb_state_key_get_one_sym(state, key + 8)
                            decoded.append(chr(lib.xkb_keysym_to_utf32(sym)))
                            for mod in reversed(modifiers):
                                lib.xkb_state_update_key(state, mod + 8, 0)
                        self.assertEqual("".join(decoded), EXPRESSION)
                    finally:
                        lib.xkb_state_unref(state)
                        lib.xkb_keymap_unref(keymap)
        finally:
            lib.xkb_context_unref(context)

    def test_layout_selection_uses_mru_and_rejects_ambiguous_sources(self):
        layout_for = PROGRAM["layout_for"]
        sources = [["xkb", "us"], ["xkb", "it"]]
        self.assertEqual(layout_for(sources, [sources[1]], False, []), "it")
        self.assertEqual(layout_for([sources[0]], [], True, []), "us")
        self.assertEqual(layout_for([], [], False, []), "us")
        for args in ((sources, [], False, []), (sources, [sources[0]], True, []),
                     ([["xkb", "us+dvorak"]], [], False, []), ([["ibus", "us"]], [], False, []),
                     ([sources[0]], [], False, ["caps:escape"])):
            with self.subTest(args=args), self.assertRaises(RuntimeError):
                layout_for(*args)

    def test_rejects_a_locked_or_inactive_session_before_creating_a_keyboard(self):
        start = PROGRAM["attach"]
        factory = Mock()
        send = Mock()
        check = Mock(side_effect=RuntimeError("Panel is off or session is locked"))
        with self.assertRaisesRegex(RuntimeError, "locked"):
            start(check, Mock(), -1, EXPRESSION, open_keyboard=factory, send=send)
        factory.assert_not_called()
        send.assert_not_called()

    def test_fakes_adapter_readiness_after_the_evaluator_line(self):
        for layout in ("us", "it"):
            with self.subTest(layout=layout):
                keys = []
                lifetime = []
                read_fd, write_fd = os.pipe()
                count = 0

                @contextmanager
                def simulate_keyboard():
                    lifetime.append("opened")
                    yield 123
                    lifetime.append("closed")

                def send(_fd, chord):
                    nonlocal count
                    keys.append(chord)
                    if chord == (PROGRAM["ENTER"],):
                        count += 1
                        if count == 2:
                            os.write(write_fd, PROGRAM["BRIGHTNESS_ATTACH_ACK"])

                try:
                    PROGRAM["attach"](lambda: layout, lambda: "ready", read_fd, EXPRESSION, simulate_keyboard, send,
                                      delay=lambda _: None, locked_caps=lambda _: False)
                finally:
                    os.close(read_fd)
                    os.close(write_fd)
                sequences = PROGRAM["key_sequence"]
                self.assertEqual(keys, [(PROGRAM["LEFT_ALT"], PROGRAM["F2"]),
                                        *sequences("lg", layout), (PROGRAM["ENTER"],),
                                        *sequences(EXPRESSION, layout), (PROGRAM["ENTER"],),
                                        (PROGRAM["ESC"],)])
                self.assertEqual(lifetime, ["opened", "closed"])

    def test_silence_and_a_wrong_confirmation_fail(self):
        read_fd, write_fd = os.pipe()
        try:
            self.assertFalse(PROGRAM["confirmed"](read_fd, .01))
            os.write(write_fd, b"0")
            self.assertFalse(PROGRAM["confirmed"](read_fd, .01))
        finally:
            os.close(read_fd)
            os.close(write_fd)

    def test_shell_failure_on_the_pipe_is_distinct_from_silence(self):
        reader, writer = os.pipe()
        try:
            os.write(writer, PROGRAM["BRIGHTNESS_ATTACH_FAILED"])
            with self.assertRaisesRegex(RuntimeError, "GNOME Shell reported an error"):
                PROGRAM["confirmed"](reader, .01)
        finally:
            os.close(reader)
            os.close(writer)

    @unittest.skipUnless(shutil.which("gjs"), "GJS is required for the module cache regression")
    def test_each_run_imports_both_updated_files_from_new_uris(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            kit = root / "kit"
            kit.mkdir()
            names = ("brightness-shell.js", "unlock-guide.js")
            for name in names:
                (kit / name).write_text("export const revision = 'old';\n")
            with shell_module_links(kit, root) as first, shell_module_links(kit, root) as second:
                self.assertTrue(all(a != b for a, b in zip(first, second)))
                probe = root / "probe.mjs"
                probe.write_text(f"""
import Gio from 'gi://Gio';
const first = {[p.as_uri() for p in first]};
const second = {[p.as_uri() for p in second]};
for (let i = 0; i < first.length; i++) {{
    const before = await import(first[i]);
    if (before.revision !== 'old')
        throw new Error('Bad starting revision');
    Gio.File.new_for_path({str(kit)!r} + '/' + {list(names)}[i]).replace_contents(
        new TextEncoder().encode("export const revision = 'new';"), null, false,
        Gio.FileCreateFlags.NONE, null);
    if ((await import(first[i])).revision !== 'old' || (await import(second[i])).revision !== 'new')
        throw new Error('Alias did not invalidate the cache for both modules');
}}
""")
                result = subprocess.run(["gjs", "-m", str(probe)], capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode, 0, result.stderr)
            for alias in (*first, *second):
                self.assertFalse(alias.is_symlink())

    def test_no_confirmation_closes_the_dialog_and_keyboard(self):
        attach = PROGRAM["attach"]
        send = Mock()
        closed = Mock()

        @contextmanager
        def fake_keyboard():
            try:
                yield 123
            finally:
                closed()

        with patch.dict(attach.__globals__, confirmed=Mock(return_value=False)):
            with self.assertRaisesRegex(RuntimeError, "did not confirm"):
                attach(lambda: "us", lambda: "ready", -1, EXPRESSION, fake_keyboard, send,
                       delay=lambda _: None, locked_caps=lambda _: False)
        send.assert_called_with(123, (PROGRAM["ESC"],))
        closed.assert_called_once()

    def test_session_change_does_not_send_escape_to_a_locked_session(self):
        send = Mock()
        checks = Mock(side_effect=["us", "us", RuntimeError("Panel is off")])

        @contextmanager
        def fake_keyboard():
            yield 123

        with self.assertRaisesRegex(RuntimeError, "Panel is off"):
            PROGRAM["attach"](checks, Mock(side_effect=RuntimeError("Panel is off")), -1, EXPRESSION,
                              fake_keyboard, send, delay=lambda _: None, locked_caps=lambda _: False)
        send.assert_called_once_with(123, (PROGRAM["LEFT_ALT"], PROGRAM["F2"]))

"""Tests for kernel/kmi.py, on small files built here: no kernel and no module is needed."""

import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "kernel"))

import kmi  # noqa: E402

SECTION_HEADER = "<IIQQQQIIQQ"
ELF_HEADER_SIZE = 64


def elf(sections):
    """A 64-bit little-endian ELF file with these sections (name -> bytes) and nothing else."""
    names = b"\0"
    offsets = {}
    for name in [*sections, ".shstrtab"]:
        offsets[name] = len(names)
        names += name.encode() + b"\0"
    bodies = {**sections, ".shstrtab": names}
    data = bytearray(ELF_HEADER_SIZE)
    heads = [struct.pack(SECTION_HEADER, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)]
    for name, body in bodies.items():
        heads.append(struct.pack(SECTION_HEADER, offsets[name], 1, 0, 0, len(data), len(body), 0, 0, 1, 0))
        data += body
    data[:6] = b"\x7fELF\x02\x01"
    struct.pack_into("<Q", data, 0x28, len(data))
    struct.pack_into("<HHH", data, 0x3A, struct.calcsize(SECTION_HEADER), len(heads), len(heads) - 1)
    return bytes(data) + b"".join(heads)


def version_entry(symbol, crc):
    return struct.pack("<Q", crc) + symbol.encode().ljust(kmi.VERSION_ENTRY - 8, b"\0")


def order_module(imports, export=None):
    strings = bytearray(b"\0")
    symbols = bytearray()

    def symbol(name, section):
        symbols.extend(kmi.ELF_SYMBOL.pack(len(strings), 0x10, 0, section, 0, 0))
        strings.extend(name.encode() + b"\0")

    sections = {}
    if export:
        name, crc = export
        sections = {"__ksymtab": bytes(12), "__kcrctab": struct.pack("<I", crc)}
        symbol("__ksymtab_" + name, 1)
        symbol("__crc_" + name, 2)
    for name in imports:
        symbol(name, 0)
    sections.update({".symtab": symbols, ".strtab": strings,
                     "__versions": b"".join(version_entry(name, crc) for name, crc in imports.items())})
    data = bytearray(elf(sections))
    struct.pack_into("<HH", data, 16, *kmi.ARM64_MODULE)
    return data


def image(plain, gpl):
    """The export tables of a kernel image: the two symbol tables, the CRCs, and the names further on."""
    symbols = [*plain, *gpl]
    tables = 64  # zeros before the tables, as in a real image the tables do not start the file
    strings = tables + len(symbols) * (kmi.KSYMTAB_ENTRY + 4) + 256
    data = bytearray(strings)
    for index, (name, crc) in enumerate(symbols):
        entry = tables + index * kmi.KSYMTAB_ENTRY
        struct.pack_into("<i", data, entry + 4, len(data) - (entry + 4))
        struct.pack_into("<I", data, tables + len(symbols) * kmi.KSYMTAB_ENTRY + index * 4, crc)
        data += name.encode() + b"\0"
    return bytes(data)


PLAIN = [("I_BDEV", 0x0C364B4F), (kmi.PROBE, 0x9A1B2C3D), ("zlib_inflate", 0x7F00AA01)]
GPL = [("alpha_gpl", 0x81020304), ("beta_gpl", 0x00C0FFEE)]


class ModuleTest(unittest.TestCase):
    def test_only_undefined_nonweak_symbols_need_a_provider(self):
        strings = b"\0strong\0weak\0defined\0"
        symbols = b"".join(kmi.ELF_SYMBOL.pack(name, info, 0, section, 0, 0)
                           for name, info, section in ((0, 0, 0), (1, 0x10, 0), (8, 0x20, 0), (13, 0x10, 1)))
        self.assertEqual(list(kmi.required_imports({".strtab": strings, ".symtab": symbols})), ["strong"])

    def test_versions_and_modinfo_are_read(self):
        body = elf({
            ".modinfo": b"license=GPL v2\0vermagic=6.6.50 SMP preempt\0",
            "__versions": version_entry("kmalloc_trace", 0x9A1B2C3D) + version_entry("skb_put", 0x12),
        })
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "one.ko")
            path.write_bytes(body)
            versions, modinfo = kmi.module_info(path)
        self.assertEqual(versions, {"kmalloc_trace": "9a1b2c3d", "skb_put": "00000012"})
        self.assertEqual(modinfo, {"license": "GPL v2", "vermagic": "6.6.50 SMP preempt"})

    def test_a_file_that_is_not_an_elf_is_refused(self):
        with self.assertRaises(ValueError):
            list(kmi.elf_sections(b"not an ELF file at all"))


class ImageTest(unittest.TestCase):
    def test_exports_are_found_with_their_crc_and_kind(self):
        expected = [(name, f"{crc:08x}", "EXPORT_SYMBOL") for name, crc in PLAIN]
        expected += [(name, f"{crc:08x}", "EXPORT_SYMBOL_GPL") for name, crc in GPL]
        self.assertEqual(kmi.image_exports(image(PLAIN, GPL)), expected)

    def test_an_image_without_tables_is_refused(self):
        with self.assertRaises(ValueError):
            kmi.image_exports(bytes(4096))


class CommandTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)

    def write(self, name, text):
        path = Path(self.directory.name, name)
        path.write_text(text)
        return str(path)

    def run_tool(self, *arguments):
        return subprocess.run([sys.executable, "-B", str(ROOT / "kernel" / "kmi.py"), *arguments],
                              capture_output=True, text=True, check=False)

    def test_both_kernel_formats_are_read(self):
        ours = self.write("kernel.tsv", "kmalloc_trace\t9a1b2c3d\tEXPORT_SYMBOL\n")
        symvers = self.write("Module.symvers", "0x9a1b2c3d\tkmalloc_trace\tvmlinux\tEXPORT_SYMBOL\t\n"
                                               "0x00000012\tskb_put\tvmlinux\tEXPORT_SYMBOL\t\n")
        self.assertEqual(kmi.read_kernel(ours), {"kmalloc_trace": "9a1b2c3d"})
        self.assertEqual(kmi.read_kernel(symvers), {"kmalloc_trace": "9a1b2c3d", "skb_put": "00000012"})

    def test_compare_names_the_modules_that_do_not_load(self):
        kernel = self.write("kernel.tsv", "kmalloc_trace\t9a1b2c3d\tEXPORT_SYMBOL\n"
                                          "skb_put\t00000012\tEXPORT_SYMBOL\n")
        modules = self.write("modules.tsv", "M\tgood.ko\tv\tGPL\t2\n"
                                            "S\tgood.ko\tkmalloc_trace\t9a1b2c3d\n"
                                            "S\tgood.ko\tfrom_another_module\tdeadbeef\n"
                                            "M\tbad.ko\tv\tGPL\t1\n"
                                            "S\tbad.ko\tskb_put\t00000013\n")
        rejected = Path(self.directory.name, "rejected.txt")
        result = self.run_tool("compare", kernel, modules, "--list", str(rejected))
        self.assertEqual(result.returncode, 1)
        self.assertIn("symbols requested: 3, of which from the kernel: 2", result.stdout)
        self.assertIn("symbols with a different CRC: 1, modules that do not load: 1", result.stdout)
        self.assertEqual(rejected.read_text(), "bad.ko\n")

    def test_compare_succeeds_when_every_crc_matches(self):
        kernel = self.write("kernel.tsv", "kmalloc_trace\t9a1b2c3d\tEXPORT_SYMBOL\n")
        modules = self.write("modules.tsv", "S\tgood.ko\tkmalloc_trace\t9a1b2c3d\n")
        result = self.run_tool("compare", kernel, modules)
        self.assertEqual(result.returncode, 0)
        self.assertIn("modules that do not load: 0", result.stdout)

    def test_order_uses_only_loaded_exports_and_checks_the_packed_crcs(self):
        kernel = self.write("kernel.tsv", "module_layout\t00000001\tEXPORT_SYMBOL\n")
        root = Path(self.directory.name)
        (root / "provider.ko").write_bytes(order_module({"module_layout": 1}, ("device_call", 2)))
        (root / "consumer.ko").write_bytes(order_module({"module_layout": 1, "device_call": 2}))
        provider = self.write("providers.load", "provider.ko\n")
        consumer = self.write("consumers.load", "consumer.ko\n")
        first = ("--phase", "pkvm", provider, str(root))
        second = ("--phase", "early", consumer, str(root))
        good = self.run_tool("order", kernel, *first, *second)
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertIn("accepted: 2", good.stdout)
        reverse = self.run_tool("order", kernel, *second, *first)
        self.assertEqual(reverse.returncode, 1, reverse.stderr)
        self.assertIn("device_call: expected 00000002, found missing", reverse.stdout)
        (root / "provider.ko").write_bytes(order_module({"module_layout": 1}, ("device_call", 3)))
        mismatch = self.run_tool("order", kernel, *first, *second)
        self.assertEqual(mismatch.returncode, 1, mismatch.stderr)
        self.assertIn("device_call: expected 00000002, found 00000003", mismatch.stdout)

    def test_compare_detects_removed_exports_with_a_reference(self):
        stock = self.write("stock.tsv", "gone\t12345678\tEXPORT_SYMBOL\n")
        candidate = self.write("candidate.tsv", "")
        modules = self.write("modules.tsv", "S\tstock.ko\tgone\t12345678\n"
                                            "S\tstock.ko\tfrom_another_module\tdeadbeef\n")
        details = self.write("details.tsv", "")
        result = self.run_tool("compare", candidate, modules, "--reference", stock, "--details", details)
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing kernel symbols: 1", result.stdout)
        self.assertEqual(Path(details).read_text(), "module\tsymbol\texpected_crc\tcandidate_crc\n"
                                                   "stock.ko\tgone\t12345678\tmissing\n")

    def test_compare_requires_providers_from_the_actual_module_set(self):
        candidate = self.write("kernel.tsv", "builtin\t12345678\tEXPORT_SYMBOL\n")
        stock = self.write("stock.tsv", "M\tkeep.ko\tv\tGPL\t0\nM\treplace.ko\tv\tGPL\t0\n")
        replacement = self.write("replacement.tsv", "M\treplace.ko\tv\tGPL\t3\n"
                                                   "S\treplace.ko\tbuiltin\t12345678\n"
                                                   "S\treplace.ko\tfrom_keep\t00000001\n"
                                                   "S\treplace.ko\tfrom_old\t00000002\n")
        symvers = self.write("Module.symvers", "0x00000001\tfrom_keep\tpath/keep\tEXPORT_SYMBOL\n"
                                               "0x00000002\tfrom_old\tpath/replace\tEXPORT_SYMBOL\n")
        result = self.run_tool("providers", stock, symvers, "--exclude", replacement)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "0x00000001\tfrom_keep\tpath/keep\n")
        providers = self.write("providers.tsv", result.stdout)
        result = self.run_tool("compare", candidate, replacement, "--providers", providers, "--require-all")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("symbols without a provider: 1", result.stdout)
        self.assertIn("from_old: 1 modules (missing)", result.stdout)

    def test_diff_counts_gone_new_and_changed(self):
        before = self.write("before.tsv", "same\t00000001\tEXPORT_SYMBOL\n"
                                          "changed\t00000002\tEXPORT_SYMBOL\n"
                                          "gone\t00000003\tEXPORT_SYMBOL\n")
        after = self.write("after.tsv", "same\t00000001\tEXPORT_SYMBOL\n"
                                        "changed\t00000009\tEXPORT_SYMBOL\n"
                                        "new\t00000004\tEXPORT_SYMBOL\n")
        result = self.run_tool("diff", before, after)
        self.assertEqual(result.returncode, 1)
        self.assertIn("gone: 1, new: 1, CRC changed: 1", result.stdout)
        self.assertEqual(self.run_tool("diff", before, before).returncode, 0)

    def test_modules_and_image_feed_compare(self):
        Path(self.directory.name, "one.ko").write_bytes(elf({
            ".modinfo": b"vermagic=6.6.50 SMP\0license=GPL\0",
            "__versions": version_entry(kmi.PROBE, 0x9A1B2C3D) + version_entry("beta_gpl", 0x00C0FFEE),
        }))
        kernel_image = Path(self.directory.name, "Image")
        kernel_image.write_bytes(image(PLAIN, GPL))
        modules = self.run_tool("modules", self.directory.name)
        exports = self.run_tool("image", str(kernel_image))
        self.assertEqual(modules.returncode, 0, modules.stderr)
        self.assertEqual(exports.returncode, 0, exports.stderr)
        self.assertIn("M\tone.ko\t6.6.50_SMP\tGPL\t2\n", modules.stdout)
        result = self.run_tool("compare", self.write("kernel.tsv", exports.stdout),
                               self.write("modules.tsv", modules.stdout))
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("kernel: 5 exported symbols", result.stdout)


if __name__ == "__main__":
    unittest.main()

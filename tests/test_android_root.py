"""Check the AYH3 laptop launcher with synthetic firmware paths and a fake bwrap."""

import json
import os
import struct
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

SCRIPT = Path(__file__).resolve().parents[1] / "modem" / "android-root.sh"


class AndroidRootTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="sinopia-android-test-")
        self.addCleanup(directory.cleanup)
        work = Path(directory.name)
        self.calls = work / "calls.jsonl"
        self.filter = work / "filter"
        self.guest = work / "guest"
        self.vendor_projection = work / "vendor-projection"
        self.shim = work / "shim.so"
        self.shim.touch()
        self.trees = []
        for name, marker in (
            ("stock system", "bin/servicemanager"),
            ("vendor", "bin/cbd"),
            ("runtime", "bin/linker64"),
            ("i18n", "lib64/libandroidicu.so"),
        ):
            tree = work / name
            self.trees.append(tree)
            (tree / marker).parent.mkdir(parents=True)
            (tree / marker).touch()

        vendor_libs = self.trees[1] / "lib64"
        vendor_libs.mkdir()
        for name in ("libc.so", "libc++.so", "libbase.so", "libbinder.so", "libvendor-example.so"):
            (vendor_libs / name).touch()

        tools = work / "tools"
        tools.mkdir()
        for tool, output in (("id", "1000"), ("uname", "x86_64")):
            path = tools / tool
            path.write_text(f"#!/bin/sh\nprintf '%s\\n' {output}\n", encoding="ascii")
            path.chmod(0o755)
        unshare = tools / "unshare"
        unshare.write_text('#!/bin/sh\nwhile [ "$1" != bwrap ]; do shift; done\nexec "$@"\n')
        unshare.chmod(0o755)
        fake = tools / "bwrap"
        fake.write_text(
            "#!/bin/sh\n"
            f'exec "{sys.executable}" -I "{work / "record.py"}" "$@"\n',
            encoding="utf-8",
        )
        fake.chmod(0o755)
        (work / "record.py").write_text(
            """import json, os, sys
from pathlib import Path

args = sys.argv[1:]
dest = args.index('/linkerconfig/ld.config.txt')
config = Path(args[dest - 1]).read_text()
with open(os.environ['ANDROID_TEST_CALLS'], 'a') as calls:
    calls.write(json.dumps([args, config]) + '\\n')
projection = Path(args[args.index('/trial/vendor-libs') - 1])
Path(os.environ['ANDROID_TEST_VENDOR_PROJECTION']).write_text(
    '\\n'.join(sorted(str(path.readlink()) for path in projection.iterdir()))
)
if '--seccomp' in args:
    Path(os.environ['ANDROID_TEST_FILTER']).write_bytes(os.read(3, 4096))
    guest = args[args.index('/trial/guest.sh') - 1]
    Path(os.environ['ANDROID_TEST_GUEST']).write_bytes(Path(guest).read_bytes())
    if os.environ.get('ANDROID_TEST_LOGS'):
        with open(args[args.index('/dev/kmsg') - 1], 'w') as log:
            print("<3>init: rejection from uid:0 pid:91234 IMEI=" + "SYNTHETIC_IMEI", file=log)
            print("<2>init: SetupMountNamespaces failed: Operation not permitted", file=log)
            print("<3>init: SELinux is disabled, skipping restorecon MAC=SYNTHETIC_MAC", file=log)
            print("<2>init: SetupMountNamespaces failed: Operation not permitted", file=log)
        for index in range(26):
            print(f"init: processing action BootStep{index:02} from (<Builtin Action>:0)")
        print("init: Cannot open for writing: /proc/sys/kernel/kptr_restrict SERIAL=" + "SYNTHETIC_SERIAL")
        print("init: 'ro.boot.serialno' to 'DEVICE_SERIAL_123'")
        print("init: radio number=" + "12345" * 3 + " wifi MAC=12:34:56:78:9a:bc")
        print("init: 'ro.boot.serialno' to 'DEVICE_SERIAL_123'")
        sys.exit(1)
if args[-1] == os.environ.get('ANDROID_TEST_MISSING'):
    sys.exit('library "libmissing.so" not found')
print('libc.so => /apex/com.android.runtime/lib64/bionic/libc.so')
link_case = os.environ.get('ANDROID_TEST_LINK_CASE')
if link_case == 'same-file-double':
    print('libc.so => /apex/com.android.runtime/lib64/bionic/libc.so')
elif link_case == 'alternate-file-double':
    print('libbase.so => /vendor/lib64/libbase.so\\nlibbase.so => /system/lib64/libbase.so')
elif link_case == 'binder-wrong-closure' or (link_case == 'binder-pair' and args[-1] == '/vendor/lib64/libsec-ril.so'):
    print('libbinder.so => /vendor/lib64/libbinder.so\\nlibbinder.so => /system/lib64/libbinder.so')
""",
            encoding="ascii",
        )
        self.env = dict(os.environ, PATH=f"{tools}:{os.defpath}",
                        ANDROID_TEST_CALLS=str(self.calls), ANDROID_TEST_FILTER=str(self.filter),
                        ANDROID_TEST_GUEST=str(self.guest),
                        ANDROID_TEST_VENDOR_PROJECTION=str(self.vendor_projection))

    def run_script(self, mode, *trees):
        return subprocess.run(
            ["sh", SCRIPT, mode, *trees], env=self.env, capture_output=True, text=True, timeout=15
        )

    def recorded(self):
        return [json.loads(line) for line in self.calls.read_text().splitlines()]

    def test_camera_link_checks_use_only_camera_and_common_targets(self):
        launcher = SCRIPT.parents[1] / "camera/android-root.sh"
        result = subprocess.run(
            ["sh", launcher, "link", *self.trees], env=self.env, capture_output=True, text=True, timeout=15
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.recorded()
        self.assertEqual([args[-1] for args, _ in calls], [
            "/vendor/bin/hw/android.hardware.graphics.allocator-aidl-service-sgr",
            "/vendor/bin/hw/vendor.samsung.hardware.camera.provider-service_64",
            "/vendor/lib64/hw/mapper.stableC-impl-sgr.so",
            "/vendor/lib64/hw/camera.unihal.default.so",
            "/vendor/lib64/hw/camera.s5e8855.so",
            "/system/bin/servicemanager", "/system/bin/service",
        ])
        for args, config in calls:
            self.assertIn("SINOPIA_CAMERA_TRIAL", args)
            self.assertIn("namespace.default.visible = true", config)

    def test_camera_launcher_rejects_radio_and_tee_stages(self):
        launcher = SCRIPT.parents[1] / "camera/android-root.sh"
        for stage in ("radio", "tee-base", "tee-driver", "tee-vault", "boot-audit", "identity-audit", "diagnostics"):
            with self.subTest(stage=stage):
                result = subprocess.run(
                    ["sh", launcher, stage], env=self.env, capture_output=True, text=True, timeout=5
                )
                self.assertEqual(result.returncode, 1)
                self.assertIn("stage does not belong to this Android root profile", result.stderr)
        self.assertFalse(self.calls.exists())

    def test_library_checks_share_the_same_device_free_root(self):
        result = self.run_script("link", *self.trees)
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.recorded()
        self.assertEqual([args[-1] for args, _ in calls], [
            "/vendor/bin/cbd",
            "/vendor/bin/hw/rild",
            "/vendor/bin/secril_config_svc",
            "/vendor/lib64/libsec-ril.so",
            "/system/bin/servicemanager",
            "/system/bin/service",
            "/vendor/bin/tzdaemon",
            "/vendor/bin/tzts_daemon",
            "/vendor/bin/vaultkeeperd",
        ])
        for args, config in calls:
            with self.subTest(target=args[-1]):
                self.assertEqual(args[-4:-1], ["--", "/system/bin/linker64", "--list"])
                for namespace in ("ipc", "pid", "net", "uts", "user"):
                    self.assertIn(f"--unshare-{namespace}", args)
                self.assertIn("--disable-userns", args)
                self.assertNotIn("--dev-bind", args)
                self.assertNotIn("--bind", args)
                self.assertEqual(args[args.index("/system") - 1], str(self.trees[0]))
                self.assertIn("namespace.default.search.paths = /trial/vendor-libs", config)
                self.assertIn("namespace.default.links = runtime,platform", config)
                self.assertIn("namespace.platform.search.paths = /system/lib64:", config)
                self.assertIn("/apex/com.android.i18n/lib64", config)
                for namespace in ("default", "platform"):
                    self.assertIn(f"namespace.{namespace}.link.runtime.shared_libs = "
                                  "libc.so:libm.so:libdl.so:libdl_android.so", config)
                self.assertIn("namespace.runtime.link.platform.shared_libs = libnetd_client.so", config)
        self.assertEqual(self.vendor_projection.read_text().splitlines(),
                         ["/vendor/lib64/libbinder.so", "/vendor/lib64/libvendor-example.so"])

    def test_link_audit_rejects_repeated_mappings_and_other_duplicate_providers(self):
        for scenario, library in (("same-file-double", "libc.so"),
                                  ("alternate-file-double", "libbase.so"),
                                  ("binder-wrong-closure", "libbinder.so")):
            with self.subTest(scenario=scenario):
                self.env["ANDROID_TEST_LINK_CASE"] = scenario
                result = self.run_script("link", *self.trees)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(f"/vendor/bin/cbd: duplicate {library}:", result.stderr)

    def test_link_audit_accepts_the_separate_vendor_and_system_binder_abis_for_ril(self):
        self.env["ANDROID_TEST_LINK_CASE"] = "binder-pair"
        result = self.run_script("link", *self.trees)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("/vendor/lib64/libsec-ril.so: 3 resolved libraries", result.stdout)

    def test_missing_tree_or_unknown_mode_is_refused_before_bwrap(self):
        for mode, trees in (("link", self.trees[:3]), ("run", self.trees),
                            ("link", [*self.trees[:3], self.trees[3] / "absent"])):
            with self.subTest(mode=mode, trees=trees):
                result = self.run_script(mode, *trees)
                self.assertEqual(result.returncode, 1)
                self.assertIn("android-root:", result.stderr)
                self.assertFalse(self.calls.exists())

    def test_linker_error_stops_the_check(self):
        self.env["ANDROID_TEST_MISSING"] = "/vendor/bin/hw/rild"
        result = self.run_script("link", *self.trees)
        self.assertEqual(result.returncode, 1)
        self.assertIn('library "libmissing.so" not found', result.stderr)
        self.assertEqual(len(self.recorded()), 2)

    def test_apex_extraction_accepts_the_ayh3_i18n_size(self):
        system = self.trees[0]
        apex_dir = system / "apex"
        apex_dir.mkdir()
        for name, size in (("runtime", 16), ("i18n", 36_360_192)):
            with zipfile.ZipFile(apex_dir / f"com.android.{name}.apex", "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("apex_payload.img", bytes(size))
        result = self.run_script("probe-apex", system)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "runtime: 16 bytes\ni18n: 36360192 bytes\n")

    def test_failure_reports_only_the_last_distinct_safe_lines(self):
        self.env["ANDROID_TEST_LOGS"] = "1"
        result = self.run_script("probe-private-init", *self.trees, self.shim)
        self.assertEqual(result.returncode, 1, result.stderr)
        for identifier in ("SYNTHETIC_", "DEVICE_SERIAL_123", "12345" * 3, "12:34:56:78:9a:bc"):
            self.assertNotIn(identifier, result.stdout + result.stderr)
        kernel, stage = result.stdout.split("stage log (last 25 distinct lines, identifiers redacted):\n")
        self.assertIn("init kmsg (last 25 distinct lines, identifiers redacted):", kernel)
        self.assertEqual(kernel.count("SetupMountNamespaces failed"), 1)
        self.assertIn("<2>init: SetupMountNamespaces failed: Operation not permitted", kernel)
        self.assertIn("uid:0 pid:91234 IMEI=[redacted]", kernel)
        self.assertIn("init: Cannot open for writing: /proc/sys/kernel/kptr_restrict SERIAL=[redacted]", stage)
        self.assertIn("init: radio number=[redacted] wifi MAC=[redacted]", stage)
        self.assertEqual(len(stage.splitlines()), 25)
        self.assertNotIn("BootStep00", stage)
        self.assertTrue(stage.endswith("init: 'ro.boot.serialno' to '[redacted]'\n"))

    def test_init_creates_properties_readable_outside_root_with_a_private_host_mask(self):
        result = self.run_script("probe-private-init", *self.trees, self.shim)
        self.assertEqual(result.returncode, 0, result.stderr)
        guest = self.guest.read_text()
        start = guest.index("\n(", guest.index("# Second-stage init"))
        end = guest.index("\nmanager_pid=", start)
        launch = guest[start:end].replace('exec "$@" /system/bin/init second_stage', 'exec "$1"')
        launch = launch.replace("LD_PRELOAD=/trial/android-selinux.so", "LD_PRELOAD=")
        fake_init = self.guest.parent / "fake-init"
        fake_init.write_text(
            f"#!{sys.executable}\n"
            "import os\n"
            "os.mkdir('properties', 0o711)\n"
            "os.close(os.open('properties/properties_serial', os.O_WRONLY | os.O_CREAT, 0o444))\n"
        )
        fake_init.chmod(0o755)
        subprocess.run(["sh", "-ec", 'umask 077\n' + launch + '\nwait "$init_pid"', "sh", fake_init],
                       cwd=self.guest.parent, check=True, timeout=5)
        properties = self.guest.parent / "properties"
        self.assertEqual(properties.stat().st_mode & 0o777, 0o711)
        self.assertEqual((properties / "properties_serial").stat().st_mode & 0o777, 0o444)

    def test_namespace_guard_blocks_power_and_user_namespace_changes(self):
        result = self.run_script("probe-private-init", *self.trees, self.shim)
        self.assertEqual(result.returncode, 0, result.stderr)
        args, _ = self.recorded()[0]
        self.assertTrue(args[args.index("/proc/sys") - 1].endswith("/init/sysctl"))
        self.assertTrue(args[args.index("/data") - 1].endswith("/init/data"))
        instructions = list(struct.iter_unpack("<HBBI", self.filter.read_bytes()))

        def verdict(number, *args):
            data = struct.pack("<iI7Q", number, 0xC000003E, 0, *(list(args) + [0] * (6 - len(args))))
            pc, value = 0, 0
            while True:
                code, yes, no, word = instructions[pc]
                pc += 1
                if code == 0x20:
                    value = struct.unpack_from("<I", data, word)[0]
                elif code == 0x15:
                    pc += yes if value == word else no
                elif code == 0x45:
                    pc += yes if value & word else no
                elif code == 0x06:
                    return word
                else:
                    self.fail(f"unexpected guard instruction {code:#x}")

        allowed, denied = 0x7FFF0000, 0x00050001
        self.assertEqual(verdict(169), denied)              # reboot
        self.assertEqual(verdict(298), denied)              # perf_event_open
        self.assertEqual(verdict(272, 0x10000000), denied)  # unshare(CLONE_NEWUSER)
        self.assertEqual(verdict(56, 0x10000000), denied)   # clone(CLONE_NEWUSER)
        self.assertEqual(verdict(56, 0x20000), denied)      # clone(CLONE_NEWNS)
        self.assertEqual(verdict(56, 0, 0x10000000), allowed)
        self.assertEqual(verdict(435), 0x00050026)           # clone3 falls back to clone
        self.assertEqual(verdict(308, 3, 0), denied)         # setns, arbitrary type
        self.assertEqual(verdict(308, 3, 0x20000), allowed)  # setns, mount only
        self.assertEqual(verdict(272, 0x20000), allowed)     # unshare mount only
        self.assertEqual(verdict(272, 0x4000000), denied)    # unshare UTS
        self.assertEqual(verdict(272, 0x20200), denied)      # unshare combined flags
        self.assertEqual(verdict(165), allowed)              # mount


if __name__ == "__main__":
    unittest.main()

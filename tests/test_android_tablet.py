"""Check the read-only super table and the private Android trial policy."""

import ctypes
import os
from pathlib import Path
import pwd
import shutil
import socket
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


class SuperTableTest(unittest.TestCase):
    def make_super(self, other=b"vendor_a"):
        image = bytearray(16384)
        struct.pack_into("<II32xIII", image, 4096, 0x616C4467, 52, 4096, 2, 4096)
        start = 12288
        struct.pack_into("<IHHI", image, start, 0x414C5030, 10, 0, 128)
        struct.pack_into("<6I", image, start + 80, 0, 2, 52, 104, 3, 24)
        tables = start + 128
        struct.pack_into("<36s4I", image, tables, other, 0, 0, 1, 0)
        struct.pack_into("<36s4I", image, tables + 52, b"system_a", 0, 1, 2, 0)
        for i, extent in enumerate(((11, 0, 75, 0), (16, 0, 88, 0), (4, 1, 0, 0))):
            struct.pack_into("<QIQI", image, tables + 104 + 24 * i, *extent)
        return image

    def parse(self, directory, request, image):
        source = directory / "super.img"
        source.write_bytes(image)
        return subprocess.run(
            ["sh", "-ec", 'S10FE_SUPER_LIBRARY=1; . "$1"; WORK=$2; tables "$3" "$4"',
             "sh", ROOT / "sonda/super.sh", directory / "tables", source, request],
            capture_output=True, text=True, timeout=5,
        )

    def test_select_system_a_without_creating_other_tables(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            result = self.parse(directory, "system_a", self.make_super())
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "system_a\n")
            table = directory / "tables/system_a.table"
            self.assertEqual(table.read_text(), f"0 16 linear {directory / 'super.img'} 88\n16 4 zero\n")
            self.assertFalse((directory / "tables/vendor_a.table").exists())

    def test_legacy_all_tables_and_invalid_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            result = self.parse(directory, "", self.make_super())
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "vendor_a\nsystem_a\n")
            rejected = self.parse(directory, "", self.make_super(b"../refuse"))
            self.assertNotEqual(rejected.returncode, 0)
            self.assertFalse((directory / "refuse.table").exists())


class Credentials(ctypes.Structure):
    _fields_ = [("pid", ctypes.c_int), ("uid", ctypes.c_uint), ("gid", ctypes.c_uint)]


class PropertyAudit(ctypes.Structure):
    _fields_ = [("credentials", ctypes.POINTER(Credentials)), ("name", ctypes.c_char_p)]


@unittest.skipUnless(shutil.which("cc"), "cc is not installed")
class AndroidPolicyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        library = Path(temporary.name) / "policy.so"
        subprocess.run(
            ["cc", "-Wall", "-Wextra", "-Werror", "-fPIC", "-ffreestanding", "-shared", "-nostdlib",
             f"-Wl,--version-script={ROOT / 'modem/android-selinux.map'}",
             ROOT / "modem/android-selinux.c", "-o", library],
            check=True, timeout=15,
        )
        cls.policy = ctypes.CDLL(str(library))
        cls.policy.selinux_check_access.argtypes = [ctypes.c_char_p] * 4 + [ctypes.c_void_p]

    def test_tee_init_only_allows_system_ready_and_version_properties(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp) / "tee.so"
            subprocess.run(["cc", "-DTEE_INIT", "-Wall", "-Wextra", "-Werror", "-fPIC",
                            "-ffreestanding", "-shared", "-nostdlib", ROOT / "modem/android-selinux.c",
                            "-o", lib], check=True, timeout=15)
            check = ctypes.CDLL(str(lib)).selinux_check_access
            peer = Credentials(12, 1000, 1000)
            audit = PropertyAudit(ctypes.pointer(peer), None)
            with patch.dict(os.environ, SINOPIA_SELINUX_ROLE="init", SINOPIA_RADIO_TRIAL="1", TEE_LEVEL="tee-driver"):
                for name, result in ((b"vendor.tzdaemon", 0), (b"vendor.tzts_daemon", 0),
                                     (b"vendor.secureos.kernel.version", 0), (b"vendor.TEEGRIS.loaded", -1),
                                     (b"vendor.security.vaultkeeper.native", -1), (b"ctl.start", -1),
                                     (b"sys.powerctl", -1)):
                    audit.name = name
                    self.assertEqual(check(b"u:r:sinopia_trial:s0", b"target", b"property_service",
                                           b"set", ctypes.byref(audit)), result)
                with patch.dict(os.environ, TEE_LEVEL="tee-vault"):
                    for name, result in ((b"vendor.security.vaultkeeper.native", 0),
                                         (b"ro.vendor.security.vaultkeeper.id", -1)):
                        audit.name = name
                        self.assertEqual(check(b"u:r:sinopia_trial:s0", b"target", b"property_service",
                                               b"set", ctypes.byref(audit)), result)
                peer.uid = 1001
                audit.name = b"vendor.tzdaemon"
                self.assertEqual(check(b"u:r:sinopia_trial:s0", b"target", b"property_service",
                                       b"set", ctypes.byref(audit)), -1)

    def test_private_root_property_writes_deny_control_and_power(self):
        check = self.policy.selinux_check_access
        source, target = b"u:r:sinopia_trial:s0", b"u:object_r:default_prop:s0"
        peer = Credentials(12, 0, 0)
        audit = PropertyAudit(ctypes.pointer(peer), b"vendor.sinopia.trial")
        with patch.dict(os.environ, SINOPIA_SELINUX_ROLE="init"):
            for name, result in (
                (b"vendor.sinopia.trial", 0), (b"servicemanager.ready", 0),
                (b"sys.powerctl", -1), (b"ctl.start$apexd", -1), (b"persist.vendor.radio.test", 0),
            ):
                audit.name = name
                self.assertEqual(check(source, target, b"property_service", b"set", ctypes.byref(audit)), result)
            peer.uid, audit.name = 1001, b"vendor.sinopia.trial"
            self.assertEqual(check(source, target, b"property_service", b"set", ctypes.byref(audit)), -1)
            self.assertEqual(check(source, target, b"property_service", b"set", None), -1)

    def test_bootstrap_writes_are_limited_to_init_itself(self):
        check = self.policy.selinux_check_access
        source, target = b"u:r:init:s0", b"u:object_r:default_prop:s0"
        peer = Credentials(1, 0, 0)
        audit = PropertyAudit(ctypes.pointer(peer), b"ro.property_service.version")

        def write(context, name):
            audit.name = name
            return check(context, target, b"property_service", b"set", ctypes.byref(audit))

        with patch.dict(os.environ, SINOPIA_SELINUX_ROLE="init"):
            self.assertEqual(write(source, b"ro.property_service.version"), 0)
            self.assertEqual(write(source, b"ro.boot.init_rc"), 0)
            self.assertEqual(write(source, b"ro.cold_boot_done"), 0)
            self.assertEqual(write(source, b"security.securehw.available"), 0)
            self.assertEqual(write(source, b"persist.sys.usb.config"), 0)
            self.assertEqual(write(source, b"gsid.image_installed"), 0)
            self.assertEqual(write(source, b"sys.powerctl"), -1)
            self.assertEqual(write(source, b"ctl.start"), -1)
            peer.pid = os.getpid()
            self.assertEqual(write(source, b"ro.kernel.version"), 0)
            self.assertEqual(write(source, b"selinux.policy_version"), 0)
            self.assertEqual(write(b"u:r:sinopia_trial:s0", b"gsid.image_installed"), 0)
            peer.pid += 1
            self.assertEqual(write(source, b"ro.kernel.version"), -1)

    def test_guest_declares_no_delegated_cgroups(self):
        self.policy.CgroupsAvailable.restype = ctypes.c_bool
        self.assertFalse(self.policy.CgroupsAvailable())

    def test_binder_policy_is_limited_to_manager_and_listing(self):
        check = self.policy.selinux_check_access
        manager = b"u:object_r:service_manager_service:s0"
        trial = b"u:r:sinopia_trial:s0"
        with patch.dict(os.environ, SINOPIA_SELINUX_ROLE="binder"):
            self.assertEqual(self.policy.selinux_status_open(1), 0)
            self.assertEqual(check(trial, manager, b"service_manager", b"add", None), 0)
            self.assertEqual(check(b"kernel", manager, b"service_manager", b"find", None), 0)
            self.assertEqual(check(b"kernel", trial, b"service_manager", b"list", None), 0)
            self.assertEqual(check(trial, b"radio_service", b"service_manager", b"add", None), -1)
            self.assertEqual(check(trial, manager, b"service_manager", b"remove", None), -1)
        with patch.dict(os.environ, SINOPIA_SELINUX_ROLE="other"):
            self.assertEqual(self.policy.selinux_status_open(1), -1)
            self.assertEqual(check(trial, manager, b"service_manager", b"add", None), -1)


    def test_radio_peers_can_set_properties_but_not_control_init(self):
        check = self.policy.selinux_check_access
        source, target = b"u:r:sinopia_trial:s0", b"u:object_r:default_prop:s0"
        peer = Credentials(12, 1001, 1001)
        audit = PropertyAudit(ctypes.pointer(peer), b"vendor.cbd.boot_done")
        with patch.dict(os.environ, SINOPIA_SELINUX_ROLE="init", SINOPIA_RADIO_TRIAL="1"):
            self.assertEqual(check(source, target, b"property_service", b"set", ctypes.byref(audit)), 0)
            for name in (b"sys.powerctl", b"ctl.stop"):
                audit.name = name
                self.assertEqual(check(source, target, b"property_service", b"set", ctypes.byref(audit)), -1)
            peer.uid, audit.name = 1002, b"vendor.cbd.boot_done"
            self.assertEqual(check(source, target, b"property_service", b"set", ctypes.byref(audit)), -1)

    def test_radio_binder_registration_requires_the_radio_peer_and_profile(self):
        check = self.policy.selinux_check_access
        source, target = b"u:r:sinopia_trial:s0", b"u:object_r:hal_radio_service:s0"
        peer = Credentials(12, 1001, 1001)
        audit = ctypes.pointer(ctypes.pointer(peer))
        with patch.dict(os.environ, SINOPIA_SELINUX_ROLE="binder", SINOPIA_RADIO_TRIAL="1"):
            self.assertEqual(check(source, target, b"service_manager", b"add", audit), 0)
            self.assertEqual(check(source, target, b"service_manager", b"find", None), 0)
            peer.uid = 0
            self.assertEqual(check(source, target, b"service_manager", b"add", audit), -1)
            self.assertEqual(check(source, target, b"service_manager", b"add", None), -1)
        with patch.dict(os.environ, SINOPIA_SELINUX_ROLE="binder", SINOPIA_RADIO_TRIAL="0"):
            peer.uid = 1001
            self.assertEqual(check(source, target, b"service_manager", b"add", audit), -1)


@unittest.skipUnless(shutil.which("cc"), "cc is not installed")
class RadioCPIFTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.launcher = Path(temporary.name) / "android-radio-exec"
        subprocess.run(
            ["cc", "-O2", "-Wall", "-Wextra", "-Werror",
             ROOT / "modem/android-radio-exec.c", "-o", cls.launcher],
            check=True, timeout=15,
        )

    def test_broker_against_null_rejects_retries_and_dump(self):
        result = subprocess.run([self.launcher, "probe"], capture_output=True, text=True, timeout=5)
        if "CPIF listener: Function not implemented" in result.stderr:
            self.skipTest("seccomp notifications are unavailable")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout, "CPIF guard: boot admitted once; dump, power off and retry refused\n",
        )
        invalid = subprocess.run(
            [self.launcher, "client", "/bin/true"], capture_output=True, text=True, timeout=5,
        )
        self.assertEqual(invalid.returncode, 2)

    def subordinate_id(self, kind, current):
        try:
            entries = Path(f"/etc/sub{kind}").read_text().splitlines()
        except OSError:
            entries = []
        account = pwd.getpwuid(os.getuid()).pw_name
        for line in entries:
            name, _, ids = line.partition(":")
            if name in (account, str(os.getuid())):
                start, count = map(int, ids.split(":"))
                if count >= 2 and not start <= current <= start + 1:
                    return start
        self.skipTest(f"no two subordinate {kind}s for the native namespace test")

    @unittest.skipUnless(shutil.which("unshare") and shutil.which("bwrap"), "namespace tools missing")
    def test_tee_credentials_inside_namespace_with_synthetic_workers(self):
        uid, gid = os.getuid(), os.getgid()
        outer_uid = 1000 if uid == 0 else self.subordinate_id("uid", uid)
        outer_gid = 1000 if uid == 0 else self.subordinate_id("gid", gid)
        namespace = [
            "unshare", "--user", "--setgroups", "allow", "--mount", "--propagation", "private",
            f"--map-users=0:{uid}:1", f"--map-users=1000:{outer_uid}:1",
            f"--map-groups=0:{gid}:1", f"--map-groups=1000:{outer_gid}:1",
            f"--map-groups=3009:{outer_gid+1}:1",
        ]
        if subprocess.run([*namespace, "true"], capture_output=True, timeout=5).returncode:
            self.skipTest("cannot create mapped namespaces")
        work = self.launcher.parent
        launcher = work / "tee-exec"
        subprocess.run(["cc", "-O2", "-Wall", "-Wextra", "-Werror",
                        ROOT / "modem/android-tee-exec.c", "-o", launcher], check=True, timeout=15)
        self.assertEqual(subprocess.check_output([launcher, "ids"]), b"1000 3009\n")
        self.assertEqual(subprocess.run([launcher, "/bin/true"]).returncode, 2)
        worker = work / "worker"
        worker.write_text("#!/bin/sh\ngrep -E '^(Uid|Gid|Groups|CapEff|CapPrm|NoNewPrivs|Seccomp):' /proc/self/status\n")
        worker.chmod(0o755)
        guest = ROOT / "modem/android-tee-guest.sh"
        old = work / "wrong-order.sh"
        old.write_text(guest.read_text().replace("set -- /dev/socket/iwt/ca /dev/socket/iwt",
                                                 "set -- /dev/socket/iwt /dev/socket/iwt/ca"))
        script = r"""
work=$1
runtime_mount=/runtime i18n_mount=/i18n
sed -n '/^write_init_trial() {$/,/^GUEST$/p' "$2" > "$work/config"
echo '}' >> "$work/config"
. "$work/config"
write_init_trial
mkdir -p "$work/ram"
mount -t tmpfs -o mode=0700,uid=1000,gid=1000 tmpfs "$work/ram"
exec bwrap --unshare-ipc --unshare-pid --unshare-net --die-with-parent --clearenv \
    --cap-drop ALL --cap-add CAP_SETUID --cap-add CAP_SETGID --cap-add CAP_CHOWN \
    --cap-add CAP_KILL --cap-add CAP_SYS_ADMIN --cap-add CAP_SYS_CHROOT --seccomp 3 \
    --setenv TEE_LEVEL "$5" --setenv SYSTEM_ID 1000 --ro-bind "$4" /tee.sh \
    --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib64 /lib64 --symlink usr/lib /lib \
    --dev /dev --proc /proc --ro-bind "$work/tee-exec" /launcher \
    --dir /mnt --dir /mnt/vendor --dir /mnt/vendor/efs --bind "$work/ram" /mnt/vendor/efs/tee \
    --dir /data --dir /data/vendor --bind "$work/ram" /data/vendor/tee \
    --dir /dev/socket --dir /system --symlink /usr/bin /system/bin \
    --dir /vendor --tmpfs /vendor/bin --ro-bind "$work/worker" "/vendor/bin/$3" \
    --remount-ro /vendor/bin -- /bin/sh -euc '
        . /tee.sh
        grep -Eq "^CapEff:[[:space:]]+00000000002400e1$" /proc/self/status
        tee_directories
        test ! -x /dev/socket/iwt
        exec /launcher "/vendor/bin/$1"
    ' sh "$3" 3< "$work/guard.bpf"
"""
        def launch(worker_name, source, level):
            return subprocess.run([*namespace, "sh", "-ec", script, "sh", work,
                                   ROOT / "modem/android-root.sh", worker_name, source, level],
                                  capture_output=True, text=True, timeout=10, env=dict(os.environ, LC_ALL="C"))

        negative = launch("tzdaemon", old, "tee-base")
        self.assertNotEqual(negative.returncode, 0)
        self.assertIn("/dev/socket/iwt/ca", negative.stderr)
        self.assertEqual(launch("vaultkeeperd", guest, "tee-driver").returncode, 2)
        for worker_name, level in (("tzdaemon", "tee-base"), ("tzts_daemon", "tee-driver"),
                                   ("vaultkeeperd", "tee-vault")):
            result = launch(worker_name, guest, level)
            self.assertEqual(result.returncode, 0, result.stderr)
            fields = {line.split(":")[0]: line.split(":")[1].split() for line in result.stdout.splitlines()}
            for name in ("Uid", "Gid"):
                self.assertEqual(fields[name], ["1000"] * 4)
            self.assertEqual(fields["Groups"], ["3009"] if worker_name == "tzdaemon" else [])
            for name in ("CapEff", "CapPrm"):
                self.assertEqual(int(fields[name][0], 16), 0)
            self.assertEqual(fields["NoNewPrivs"], ["1"])
            self.assertEqual(fields["Seccomp"], ["2"])

    @unittest.skipUnless(all(shutil.which(x) for x in ("unshare", "bwrap", "setpriv")),
                         "namespace tools are not installed")
    def test_radio_permissions_in_the_native_user_namespace(self):
        radio = int(subprocess.check_output([self.launcher, "id"], text=True))
        uid, gid = os.getuid(), os.getgid()
        host_radio_uid = radio if uid == 0 else self.subordinate_id("uid", uid)
        host_radio_gid = radio if uid == 0 else self.subordinate_id("gid", gid)
        host_system_gid = 1000 if uid == 0 else host_radio_gid + 1
        namespace = [
            "unshare", "--user", "--setgroups", "allow", "--mount", "--propagation", "private",
            f"--map-users=0:{uid}:1", f"--map-users={radio}:{host_radio_uid}:1",
            f"--map-groups=0:{gid}:1", f"--map-groups=1000:{host_system_gid}:1",
            f"--map-groups={radio}:{host_radio_gid}:1",
        ]
        if subprocess.run([*namespace, "true"], capture_output=True, timeout=5).returncode:
            self.skipTest("cannot create the mapped user and mount namespaces")

        with tempfile.TemporaryDirectory() as tmp, socket.socket(socket.AF_UNIX) as endpoint:
            socket_path = Path(tmp) / "property_service"
            endpoint.bind(str(socket_path))
            socket_path.chmod(0o666)
            script = r"""
work=$1
launcher=$2
. "$3"
fail() { printf '%s\n' "$1" >&2; exit 1; }
radio_slots() { printf '%s\n' 2; }

mkdir "$work/volatile" "$work/binderfs"
mount -t tmpfs -o mode=0700 tmpfs "$work/volatile"
if ! mount -t binder binder "$work/binderfs" || [ ! -c "$work/binderfs/binder" ]; then
    exit 77
fi
binder=$work/binderfs/binder
test "$(stat -c '%u:%g %a' "$binder")" = '0:0 600'
sed -n '/^guest_run() {$/,/^}$/p' "$4" > "$work/guest-functions.sh"

work=$work/volatile
mode=services
install -m 0500 "$launcher" "$work/android-radio-exec"
mkdir "$work/$mode"
radio_config
prepare_radio_binder "$binder"

mkdir -m 0700 "$work/efs" "$work/legacy"
truncate -s 1048576 "$work/efs/nv_data.bin"
touch "$work/efs/factory.prop"
for file in .nv_state .nv_data.bak .nv_core.bak nv_data.bin.md5; do
    touch "$work/efs/$file"
    chmod 0400 "$work/efs/$file"
done
prepare_radio_efs "$work/efs"
test ! -e "$config/control/mps-present"
printf 'ab' > "$work/efs/mps_code.dat"
prepare_radio_efs "$work/efs"
test ! -e "$work/efs/imei/mps_code.dat"
printf 'abc' > "$work/efs/mps_code.dat"
prepare_radio_efs "$work/efs"
test -f "$config/control/mps-present"
cmp "$work/efs/mps_code.dat" "$work/efs/imei/mps_code.dat"
test ! "$work/efs/mps_code.dat" -ef "$work/efs/imei/mps_code.dat"
printf 'xyz' > "$work/efs/mps_code.dat"
chown "$radio_uid" "$work/efs/imei"
chmod 0600 "$work/efs/imei"
prepare_radio_efs "$work/efs"
printf 'abc' | cmp - "$work/efs/imei/mps_code.dat"
mkdir -m 0775 "$work/efs/DAK"
for file in sakeccert0.der other; do
    echo test > "$work/efs/DAK/$file"
    chown 0:1000 "$work/efs/DAK/$file"
    chmod 0640 "$work/efs/DAK/$file"
done
prepare_radio_cert "$work/efs"
prepare_factory_dir "$work/efs"
test ! -e "$work/efs/FactoryApp/eID"
test "$(stat -c "%u:%g %a" "$work/efs/FactoryApp")" = "$radio_uid:$radio_uid 700"
install -m 0444 /dev/null "$work/read-only"

bwrap --unshare-pid --die-with-parent --clearenv --setenv LC_ALL C \
    --cap-drop ALL --cap-add CAP_CHOWN --cap-add CAP_KILL --cap-add CAP_SETUID \
    --cap-add CAP_SETGID --cap-add CAP_SYS_CHROOT --cap-add CAP_SYS_ADMIN \
    --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib64 /lib64 \
    --proc /proc --dev /dev --dir /dev/socket --dir /trial --dev-bind "$binder" /dev/binder \
    --dir /linkerconfig --dir /mnt --dir /mnt/vendor --dir /dev/block --dir /dev/block/by-name \
    --ro-bind "$1/property_service" /dev/socket/property_service \
    --ro-bind "$1/guest-functions.sh" /trial/guest-functions.sh \
    --ro-bind "$radio_exec" /trial/android-radio-exec \
    --ro-bind "$work/read-only" /trial/android-selinux.so \
    --ro-bind "$work/read-only" /linkerconfig/ld.config.txt \
    --ro-bind "$work/read-only" /dev/block/by-name/radio_a \
    --ro-bind "$config/sys" /sys --bind "$config/data" /data \
    --bind "$work/efs" /mnt/vendor/efs --symlink /mnt/vendor/efs /efs --bind "$work/legacy" /legacy \
    -- /usr/bin/sh -ec '
        . /trial/guest-functions.sh
        radio_uid=$(/trial/android-radio-exec id)
        test "$(awk "/^CapEff:/ { print \$2 }" /proc/self/status)" = 00000000002400e1
        chown "$radio_uid:$radio_uid" /legacy
        if guest_run chmod 0770 /legacy; then exit 1; fi
        guest_run /trial/android-radio-exec check /trial/android-selinux.so \
            /linkerconfig/ld.config.txt /sys/devices/platform/cpif/sim/ds_detect \
            /mnt/vendor/efs/nv_data.bin /dev/block/by-name/radio_a /efs/imei/mps_code.dat /efs/DAK/sakeccert0.der
        test "$(stat -c "%u:%g %a" /dev/binder)" = "0:$radio_uid 660"
        for dir in /data/vendor/secradio /data/vendor/radio; do
            test "$(stat -c "%u:%g %a" "$dir")" = "$radio_uid:$radio_uid 770"
        done
        setpriv --reuid "$radio_uid" --regid "$radio_uid" --clear-groups /usr/bin/sh -ec "
            printf test > /efs/FactoryApp/eID
            test -s /mnt/vendor/efs/FactoryApp/eID
            test -r /efs/DAK/sakeccert0.der
            test ! -w /efs/DAK/sakeccert0.der
            test ! -r /efs/DAK/other
            test -r /efs/factory.prop
            test -w /efs/nv_data.bin
            test -w /efs/.nv_state
            test -w /efs/.nv_data.bak
            test -w /efs/.nv_core.bak
            test -w /efs/nv_data.bin.md5
            printf test > /efs/nv_data.bin.md5
            test ! -w /dev/block/by-name/radio_a
            test -r /efs/mps_code.dat
            test -r /mnt/vendor/efs/mps_code.dat
            test -r /efs/imei/mps_code.dat
            test \"\$(readlink /efs)\" = /mnt/vendor/efs
            touch /data/vendor/secradio/test /data/vendor/radio/test /mnt/vendor/efs/nv_data_temp.bin
            test -f /efs/nv_data_temp.bin
        "
    '
"""
            result = subprocess.run(
                [*namespace, "sh", "-ec", script, "sh", tmp, self.launcher,
                 ROOT / "modem/android-radio-host.sh", ROOT / "modem/android-root.sh"],
                capture_output=True, text=True, timeout=20,
            )
        if result.returncode == 77:
            self.skipTest("binderfs is not available in the private namespace")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("MPS: legacy file missing, using the vendor mirror in RAM", result.stdout)
        self.assertIn("MPS: legacy file present in the EFS copy", result.stdout)
        self.assertNotIn("abc", result.stdout)
        self.assertIn("Operation not permitted", result.stderr)
        self.assertIn("guest command failed (exit 1): chmod 0770 /legacy", result.stderr)

if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise module selection and recovery with local archives and fake mounts."""

import hashlib
import io
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

SONDA = Path(__file__).resolve().parents[1] / "sonda"
FULL_RELEASE = "6.6.165-full"
STOCK_RELEASE = "6.6.165-stock"
MODULE = "sinopia_test_full_module.ko"
PROTECTED = "sinopia_test_protected"

CACHE_STUBS = r'''
    LOG=$root/log.txt
    cache_fixture=$root/cache
    cache_mount() {
        [ "${failure:-}" != mount ] || return 1
        rmdir "$1" && ln -s "$cache_fixture" "$1"
    }
    unmount_cache() { unlink "$1" && mkdir "$1"; }
    sync() { echo "sync cache"; [ "${failure:-}" != sync ]; }
    log() { echo "$*"; }
'''


class FullModulesTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.work = Path(scratch.name)
        self.boot = self.work / "boot"
        self.boot.mkdir()
        (self.boot / "release").write_text(FULL_RELEASE + "\n")
        (self.boot / "stock-release").write_text(STOCK_RELEASE + "\n")
        (self.boot / "modules.pkvm").write_text(f"{PROTECTED}.ko\n")
        (self.work / "sys" / PROTECTED).mkdir(parents=True)
        self.notes = self.work / "notes"
        self.notes.write_bytes(b"full kernel notes including the build ID")
        self.note_hash = self.boot / "kernel-notes.sha256"
        self.update_note_hash()
        self.mark = self.work / "cache/sonda/full-boot"
        self.mark.parent.mkdir(parents=True)
        archive = self.work / "fixture.tar.gz"
        with tarfile.open(archive, "w:gz") as output:
            path = f"lib/modules/{FULL_RELEASE}"
            for name, data in (("modules.load", (MODULE + "\n").encode()), (MODULE, b"fixture")):
                info = tarfile.TarInfo(f"{path}/{name}")
                info.size = len(data)
                output.addfile(info, io.BytesIO(data))
        self.bundle = archive.read_bytes()
        (self.boot / "bundle.sha256").write_text(hashlib.sha256(self.bundle).hexdigest() + "\n")

    def update_note_hash(self):
        self.note_hash.write_text(hashlib.sha256(self.notes.read_bytes()).hexdigest() + "\n")

    def stage(self, source, data):
        base = self.work / source
        if source == "userdata":
            base /= "@"
        dest = base / "boot-modules" / FULL_RELEASE / "modules.tar.gz"
        dest.parent.mkdir(parents=True)
        dest.write_bytes(data)

    def run_probe(self, release=FULL_RELEASE, preference="normal", failure="", action="late"):
        entry = (SONDA / "full-modules.sh").read_text().split("\nload_list()", 1)[1]
        shell = r'''
            . "$1/common.sh"
            . "$1/userdata-layout.sh"
            root=$2
            running=$3
            failure=$4
            shift 4
            FULL_MODULES_BOOT=$root/boot
            FULL_MODULES_TREE=$root/tree
            FULL_MODULES_MEDIA=$root/media
            FULL_MODULES_READY=$root/ready
            FULL_KERNEL_NOTES=$root/notes
            MODULE_SYSFS=$root/sys
            uname() { echo "$running"; }
            sh() {
                if [ "$1" = "$USERDATA_SCRIPT" ]; then source=userdata; else source=card; fi
                [ -d "$root/$source" ] && ln -s "$root/$source" "$FULL_MODULES_MEDIA"
            }
            mount() { [ "$1" = -t ] && [ "$2" = tmpfs ]; }
            umount() {
                case "$1" in
                    "$FULL_MODULES_MEDIA") unlink "$1" ;;
                    "$root"/.cache.*) unmount_cache "$1" ;;
                esac
            }
            run() {
                [ "$1" = insmod ] && [ -f "$2" ] || return 1
                if [ "$action" = late ]; then
                    cmp "$root/cache/$CACHE_DIR/full-boot" "$FULL_MODULES_BOOT/$FULL_NOTES_HASH" || return 1
                fi
                echo "insmod $2"
                [ -z "$failure" ]
            }
            action=$1
        '''
        return subprocess.run(
            ["sh", "-eu", "-c", shell + CACHE_STUBS + "\nload_list()" + entry, "probe", SONDA, self.work,
             release, failure, action, preference],
            capture_output=True, text=True, check=False, timeout=5,
        )

    def test_guard_persists_before_loading_the_archive_and_blocks_the_next_boot(self):
        self.stage("userdata", self.bundle)
        first = self.run_probe()
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertLess(first.stdout.index("sync cache"), first.stdout.index("archive verified"))
        self.assertLess(first.stdout.index("archive verified"), first.stdout.index("insmod"))
        self.assertEqual(self.mark.read_bytes(), self.note_hash.read_bytes())
        (self.work / "ready").unlink()
        second = self.run_probe(preference="rescue")
        self.assertNotEqual(second.returncode, 0)
        self.assertIn("the previous full boot was not confirmed", second.stdout)
        self.assertNotIn("archive verified", second.stdout)
        self.assertNotIn("insmod", second.stdout)
        self.assertTrue(self.mark.is_file())

    def test_explicit_retry_clears_the_mark_and_allows_late_loading(self):
        self.stage("userdata", self.bundle)
        self.mark.write_bytes(self.note_hash.read_bytes())
        retry = self.run_probe(action="retry")
        self.assertEqual(retry.returncode, 0, retry.stderr)
        self.assertIn("sync cache", retry.stdout)
        self.assertFalse(self.mark.exists())
        self.assertEqual(self.run_probe().returncode, 0)

    def test_late_loading_stops_if_cache_cannot_be_mounted_or_synced(self):
        self.stage("userdata", self.bundle)
        for failure in ("mount", "sync"):
            with self.subTest(failure=failure):
                result = self.run_probe(failure=failure)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("archive verified", result.stdout)
                self.assertNotIn("insmod", result.stdout)

    def test_a_matching_probe_for_a_new_build_replaces_the_old_mark(self):
        self.stage("userdata", self.bundle)
        old_hash = self.note_hash.read_bytes()
        self.mark.write_bytes(old_hash)
        self.notes.write_bytes(b"new build ID, same release")
        self.update_note_hash()
        result = self.run_probe()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("insmod", result.stdout)
        self.assertNotEqual(self.mark.read_bytes(), old_hash)
        self.assertEqual(self.mark.read_bytes(), self.note_hash.read_bytes())

    def test_legacy_and_full_probes_select_the_matching_kernel(self):
        shell = '. "$1/common.sh"; FULL_MODULES_BOOT=$2; FULL_KERNEL_NOTES=$3; module_mode "$4"'
        for directory, release, expected in (
            (self.work / "absent", STOCK_RELEASE, "stock"),
            (self.boot, STOCK_RELEASE, "stock"),
            (self.boot, FULL_RELEASE, "full"),
            (self.boot, "some-other-release", "incompatible"),
        ):
            with self.subTest(release=release, expected=expected):
                result = subprocess.check_output(["sh", "-eu", "-c", shell, "probe", SONDA,
                                                  directory, self.notes, release], text=True)
                self.assertEqual(result.strip(), expected)

    def test_bad_userdata_archive_falls_back_to_card(self):
        self.stage("userdata", b"wrong archive")
        self.stage("card", self.bundle)
        result = self.run_probe()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("archive checksum differs on userdata", result.stdout)
        self.assertIn("archive verified on card", result.stdout)
        self.assertIn(f"insmod ./{MODULE}", result.stdout)
        self.assertTrue((self.work / "ready").is_file())
        self.assertFalse((self.work / "media").exists())

    def test_rescue_checks_the_card_first(self):
        self.stage("userdata", self.bundle)
        self.stage("card", self.bundle)
        result = self.run_probe(preference="rescue")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("archive verified on card", result.stdout)
        self.assertNotIn("userdata", result.stdout)

    def test_absent_or_corrupt_archive_never_loads_late_modules(self):
        self.stage("userdata", b"wrong archive")
        result = self.run_probe()
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("insmod", result.stdout)
        self.assertFalse((self.work / "ready").exists())

    def test_unexpected_release_never_loads_bootstrap_modules(self):
        (self.boot / "modules.early").write_text(MODULE + "\n")
        (self.boot / MODULE).touch()
        for release in (STOCK_RELEASE, "some-other-release"):
            with self.subTest(release=release):
                result = self.run_probe(release=release, action="early")
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("insmod", result.stdout)

    def test_matching_build_loads_the_bootstrap_without_any_media(self):
        (self.boot / "modules.early").write_text(MODULE + "\n")
        (self.boot / MODULE).touch()
        result = self.run_probe(action="early")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"insmod ./{MODULE}", result.stdout)
        self.assertFalse((self.work / "ready").exists())

    def test_missing_protected_module_fails_the_otherwise_loadable_early_phase(self):
        (self.boot / "modules.early").write_text(MODULE + "\n")
        (self.boot / MODULE).touch()
        (self.work / "sys" / PROTECTED).rmdir()
        result = self.run_probe(action="early")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(f"{PROTECTED}.ko did not load before pKVM finalization", result.stdout)

    def test_same_release_with_a_different_build_id_cannot_load_modules(self):
        self.notes.write_bytes(b"different build ID")
        self.stage("userdata", self.bundle)
        result = self.run_probe()
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("insmod", result.stdout)

    def test_required_module_failure_stops_handover(self):
        self.stage("userdata", self.bundle)
        result = self.run_probe(failure="insmod failure")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(f"insmod ./{MODULE}", result.stdout)
        self.assertFalse((self.work / "ready").exists())

    def run_main(self, release=FULL_RELEASE, ssh_ready="yes"):
        entry = (SONDA / "main.sh").read_text().split("\nMODULES_LIST=", 1)[1].rsplit("\nmain", 1)[0]
        setup = r'''
            . "$1/common.sh"
            root=$2
            running=$3
            ssh_ready=$4
            FULL_MODULES_BOOT=$root/boot
            FULL_KERNEL_NOTES=$root/notes
            STAY_FILE=$root/stay
            USERDATA_READY=$root/userdata-ready
            ALPINE_SSH_READY=$root/ssh-ready
        '''
        stubs = r'''
            uname() { echo "$running"; }
            mkdir() { [ "$*" = "-p /sonda" ] || command mkdir "$@"; }
            mount() { :; }
            umount() { unmount_cache "$1"; }
            run() { "$@"; }
            sleep() {
                if [ "$1" = "$RETURN_AFTER_S" ]; then
                    while [ ! -e "$root/check-return" ]; do command sleep 0.01; done
                else
                    echo "grace $1"
                    test -f "$root/cache/$CACHE_DIR/full-boot" || exit 99
                fi
            }
            sh() {
                case "$1:$2" in
                    "$USERDATA_SCRIPT:rescue-key") return 0 ;;
                    "$USERDATA_SCRIPT:prepare") echo "prepare Sinopia"; return 2 ;;
                    "$FULL_MODULES_SCRIPT:watchdog") echo "watchdog modules" ;;
                    "$FULL_MODULES_SCRIPT:early") echo "early modules" ;;
                    "$FULL_MODULES_SCRIPT:late") full_boot_guard arm && echo "late modules" ;;
                    "$ALPINE_SCRIPT:leave") echo "leave $3" ;;
                    *) return 1 ;;
                esac
            }
            load_modules() { echo "stock modules"; }
            wait_for_disk() { :; }
            make_nodes() { :; }
            start_watchdog() { echo "start watchdog"; }
            prepare_pstore() { :; }
            save_log() { echo "saved $1"; }
            start_usb() { echo "USB started"; }
            serial_shell() { echo "serial started"; }
            screen_report() { :; }
            super_mount() { :; }
            nodes_loop() { :; }
            guarded() {
                case "$1" in
                    card) shift; "$@" ;;
                esac
            }
            alpine_start() {
                echo "Alpine $*"
                if [ "$ssh_ready" = yes ]; then touch "$ALPINE_SSH_READY"; fi
            }
            main
            rc=$?
            touch "$root/check-return"
            wait
            exit "$rc"
        '''
        return subprocess.run(
            ["sh", "-c", setup + CACHE_STUBS + "\nMODULES_LIST=" + entry + stubs,
             "probe", SONDA, self.work, release, ssh_ready],
            capture_output=True, text=True, check=False, timeout=5,
        )

    def test_unconfirmed_boot_starts_headless_alpine_with_the_return_timer(self):
        self.mark.write_bytes(self.note_hash.read_bytes())
        result = self.run_main()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("early modules", result.stdout)
        self.assertLess(result.stdout.index("watchdog modules"), result.stdout.index("start watchdog"))
        self.assertLess(result.stdout.index("start watchdog"), result.stdout.index("early modules"))
        self.assertIn("serial started", result.stdout)
        self.assertIn("Alpine memory headless", result.stdout)
        self.assertIn("saved 4-modules", result.stdout)
        self.assertIn("leave download", result.stdout)
        self.assertNotIn("late modules", result.stdout)
        self.assertNotIn("prepare Sinopia", result.stdout)
        self.assertTrue(self.mark.is_file())

    def test_cache_snapshot_only_advances_count_after_writing_logs_and_pstore(self):
        entry = (SONDA / "main.sh").read_text().split("\ncache_snapshot()", 1)[1].split("\nprepare_pstore()", 1)[0]
        setup = r'''
            . "$1/common.sh"
            root=$2
            BOOT_COUNT_FILE=$root/boot-count
            PSTORE_DIR=$root/pstore
            mkdir "$PSTORE_DIR"
            echo previous-kernel > "$PSTORE_DIR/console-ramoops-0"
        '''
        stubs = r'''
            umount() { unmount_cache "$1"; }
            dmesg() { [ "$failure" != dmesg ] && echo current-kernel; }
            failure=dmesg
            save_log 1-modules && exit 97
            test ! -e "$cache_fixture/$CACHE_DIR/count" || exit 98
            failure=
            save_log 2-usb && save_log 3-screen
        '''
        (self.work / "log.txt").write_text("sonda\n")
        result = subprocess.run(
            ["sh", "-c", setup + CACHE_STUBS + "\ncache_snapshot()" + entry + stubs, "probe", SONDA, self.work],
            capture_output=True, text=True, check=False, timeout=5,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        cache = self.mark.parent
        self.assertEqual((cache / "count").read_text(), "1\n")
        self.assertEqual((cache / "boot-1/2-usb/pstore/console-ramoops-0").read_text(), "previous-kernel\n")
        self.assertTrue((cache / "boot-1/3-screen/dmesg.txt").is_file())
        self.assertFalse((cache / "boot-1/3-screen/pstore").exists())

    def test_stock_mode_runs_and_clears_the_mark(self):
        self.mark.write_bytes(self.note_hash.read_bytes())
        result = self.run_main(STOCK_RELEASE)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("stock modules", result.stdout)
        self.assertNotIn("late modules", result.stdout)
        self.assertFalse(self.mark.exists())

    def test_alpine_only_confirms_a_full_boot_after_ssh_setup_and_the_grace_period(self):
        failed = self.run_main(ssh_ready="no")
        self.assertEqual(failed.returncode, 0, failed.stderr)
        self.assertIn("late modules", failed.stdout)
        self.assertIn("leave download", failed.stdout)
        self.assertTrue(self.mark.is_file())
        self.mark.unlink()
        (self.work / "check-return").unlink()
        success = self.run_main()
        self.assertEqual(success.returncode, 0, success.stderr)
        self.assertIn("Alpine card normal", success.stdout)
        self.assertLess(success.stdout.index("grace 30"), success.stdout.index("confirmed by Alpine"))
        self.assertFalse(self.mark.exists())

    def test_sinopia_only_confirms_the_snapshot_prepared_for_this_boot(self):
        entry = (SONDA / "handover.sh").read_text().split("\nSHARED=", 1)[1]
        entry = entry.replace("/sonda/reboot-to", "echo reboot")
        target = self.work / "target/sbin/init"
        target.parent.mkdir(parents=True)
        target.touch(mode=0o755)
        (self.work / "ready").touch()
        state = self.work / "state"
        state.mkdir()
        setup = r'''
            . "$1/common.sh"
            . "$1/userdata-layout.sh"
            root=$2
            confirmed=$3
            FULL_MODULES_READY=$root/ready
            HANDOVER_ROOT=$root/handover
            HANDOVER_DONE=$root/handover-done
            STAY_FILE=$root/stay
            SCREEN=$root/screen
            HANDOVER_RETURN_S=40
            set -- "$root/target" "$root/state"
            mount() { :; }
            umount() { unmount_cache "$1"; }
            bind_full_modules() { :; }
            sh() { :; }
            sleep() {
                echo "wait $1"
                if [ "$1" = "$FULL_BOOT_GRACE_S" ]; then
                    test -f "$cache_fixture/$CACHE_DIR/full-boot" || exit 99
                    printf '%s 0 0\n' "$confirmed" > "$state/boot"
                fi
            }
        '''
        for confirmed in ("41", "42"):
            with self.subTest(confirmed=confirmed):
                (state / "boot").write_text("41 42 1\n")
                self.mark.write_bytes(self.note_hash.read_bytes())
                result = subprocess.run(
                    ["sh", "-eu", "-c", setup + CACHE_STUBS + "\nSHARED=" + entry + "\nwait",
                     "probe", SONDA, self.work, confirmed],
                    capture_output=True, text=True, check=False, timeout=5,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("wait 30", result.stdout)
                if confirmed == "42":
                    self.assertIn("confirmed by Sinopia", result.stdout)
                    self.assertNotIn("reboot", result.stdout)
                    self.assertFalse(self.mark.exists())
                else:
                    self.assertIn("no confirmation after 40s", result.stdout)
                    self.assertIn("reboot", result.stdout)
                    self.assertTrue(self.mark.is_file())

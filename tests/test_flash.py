"""Exercise the flash transport selection with a simulated USB port and tablet."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

FLASH = Path(__file__).resolve().parents[1] / "tools/flash.sh"


class FlashDownload(unittest.TestCase):
    def test_select_download_command_without_changing_flash_flow(self):
        cases = ((True, False, True, "legacy"),
                 (False, False, False, "systemctl"),
                 (True, True, True, "legacy\nandroid"))
        for available, error, configured, expected in cases:
            with self.subTest(legacy=available, error=error, configured=configured), tempfile.TemporaryDirectory() as work:
                tmp = Path(work)
                port = tmp / "usb" / "1-1"
                port.mkdir(parents=True)
                for name, value in (("product", "SAMSUNG USB"), ("busnum", "1"), ("devnum", "2")):
                    (port / name).write_text(value + "\n")

                def executable(name, code):
                    file = tmp / name
                    file.write_text("#!/bin/sh\nset -eu\n" + code)
                    file.chmod(0o755)

                if available:
                    executable("desktop", '''test "$*" = "leave download"
echo legacy >> "$MOCK/commands"
[ "$LEGACY_ERROR" = 0 ] && touch "$MOCK/ready"
''')
                executable("systemctl", '''test "$*" = "reboot --reboot-argument=download"
echo systemctl >> "$MOCK/commands"
touch "$MOCK/ready"
''')
                executable("adb", '''test "$*" = "-s fake reboot download"
echo android >> "$MOCK/commands"
touch "$MOCK/ready"
''')
                executable("ssh", '''found=no
for last do
    [ "$last" != "$EXPECTED_HOST" ] || found=yes
done
[ "$found" = yes ]
case "$last" in
    true) exit 0 ;;
    /proc/version) echo simulated-kernel ;;
    *) exec sh -c "$last" ;;
esac
''')
                executable("distrobox", '''case "$*" in
    *"heimdall detect") test -f "$MOCK/ready" ;;
    *"heimdall flash --INIT_BOOT_A "*) echo upload successful ;;
    *) exit 1 ;;
esac
''')
                if configured:
                    (tmp / "tablet-host").write_text("root@cable\n")
                tools = tmp / "tools"
                tools.mkdir()
                sonda = tmp / "sonda"
                sonda.mkdir()
                shutil.copyfile(FLASH.parents[1] / "sonda/usb-network.sh", sonda / "usb-network.sh")
                (tmp / "unused-key").touch()
                helper = FLASH.with_name("tablet-ssh.sh").read_text()
                (tools / "tablet-ssh.sh").write_text(helper.replace("/usr/local/bin/desktop", str(tmp / "desktop")))
                script = tools / "flash.sh"
                script.write_text(FLASH.read_text().replace("/sys/bus/usb/devices/", f"{tmp}/usb/")
                                  .replace("/usr/local/bin/desktop", str(tmp / "desktop")))
                image = tmp / "not-a-real-image"
                image.touch()
                result = subprocess.run(
                    ["sh", script, "INIT_BOOT_A", image, tmp / "flash.log"],
                    capture_output=True, text=True, timeout=5, check=True,
                    env=dict(os.environ, PATH=f"{tmp}:{os.environ['PATH']}", MOCK=work,
                             EXPECTED_HOST="root@cable" if configured else "root@" + subprocess.check_output(
                                 ["sh", "-c", '. "$1"; printf %s "$USB_ADDRESS"', "address", sonda / "usb-network.sh"],
                                 text=True),
                             LEGACY_ERROR=str(int(error)), S10FE_ADB_SERIAL="fake",
                             S10FE_SSH_KEY=str(tmp / "unused-key"), S10FE_TABLET_CONFIG=work),
                )
                self.assertEqual((tmp / "commands").read_text().strip(), expected)
                self.assertIn("upload successful", result.stdout)
                self.assertIn("simulated-kernel", result.stdout)

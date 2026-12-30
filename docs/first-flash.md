# First flash of the tablet: stock Android with root (Magisk)

Date: 2026-12-27, updated on 2026-12-28. Status: **flashed on 2026-12-28, stock Android with root
works**. The outcome is in section 7; sections 3-6 stay as they were before the flash.

Test plan (2026-12-27): first flash with Magisk and only then the probe; Heimdall as the flashing tool,
on the Linux laptop.

## 1. Why Magisk before the probe

See `docs/boot-probe.md`, section 6. In addition, a Magisk issue
([#9938](https://github.com/topjohnwu/Magisk/issues/9938)) shows an unlocked Samsung tablet (SM-T290) that refuses
a boot image without Samsung's signature block, with "Secure Check Fail". The `init_boot` of our firmware has
a similar block (`SignerVer03`, 784 bytes after the ramdisk); the image made by Magisk 31.1 and the one of our
probe do not. If Magisk's image boots, the block is not needed on this model; if it is refused, we will
find out with a proven tool and not with our own `init`.

## 2. What Magisk's documentation says about Samsung devices

Source: [Magisk, Installation](https://topjohnwu.github.io/Magisk/install.html), read on 2026-12-27.

- Installing trips Knox irreversibly.
- The first installation requires a full data wipe, on top of the one done by unlocking.
- Never restore the stock `boot`, `init_boot`, `recovery` or `vbmeta` on their own: the tablet may no longer
  boot, and the only way to recover is to write the whole firmware again with a data wipe.
- The image is patched on the same device it will be written to.
- After root, automatic system updates no longer work (an advantage for us: One UI 8 removes
  unlocking).

The official procedure patches the whole `AP` package and writes it with Odin together with `BL`, `CP` and `CSC`. We
write only the two partitions Magisk changes (`init_boot` and `vbmeta`), because the rest of the firmware on the tablet
is already the same stock version. This is our own inference, not the documented procedure.

## 3. What is ready

| What | Where | Check |
|---|---|---|
| Heimdall 2.2.2 (H. Grimler's branch, Fedora package) | Distrobox container `s10fe-heimdall`, Fedora 44 | `heimdall detect` and `download-pit` succeeded on the tablet: protocol, session and reading of the table |
| Partition table (73 entries) | Heimdall PIT dump, kept offline | `INIT_BOOT_A` 4,096 blocks of 4,096 bytes (16 MiB), `VBMETA_A` 16 blocks (64 KiB); active slot `_a` |
| Magisk v31.1 | the tablet's software archive, outside the repository | SHA-256 equal to the one published by GitHub: `89cefac0…c26ac6e7` |
| `init_boot.img` patched by Magisk | working folder outside the repository | SHA-256 `97924a75…51362f`, the same on the tablet and on the laptop; v4 header, LZ4 ramdisk in the old format |
| `vbmeta.img` with verification turned off | same folder | SHA-256 `946400db…309937`; `avbtool` reports `Flags: 3`; a single byte differs from stock |

The patching was done on the tablet, in the temporary folder `/data/local/tmp`, with the `boot_patch.sh` script and the
programs contained in Magisk's package, as the app does: `KEEPVERITY=true KEEPFORCEENCRYPT=true
PATCHVBMETAFLAG=false RECOVERYMODE=false`. In the ramdisk Magisk replaces `init` with its own, keeps the
original in `.backup/` and adds `overlay.d/sbin/`.

## 4. The flash

1. `adb reboot download` (the tablet enters download mode).
2. In the container: `heimdall flash --INIT_BOOT_A init_boot.img --VBMETA_A vbmeta.img`. When it ends the tablet
   reboots by itself.
3. At the first boot accept the data wipe if asked for it; if Android does not start, do it from the recovery
   menu (volume up + power).
4. During the initial setup **do not connect to the internet** until the two update packages have been removed
   (`com.wssyncmldm`, `com.sec.android.soagent`): the data wipe puts them back.
5. Turn on USB debugging, install the Magisk app, complete its setup, check `su`.

## 5. How to go back

| Situation | Remedy |
|---|---|
| The bootloader refuses the image, or the tablet does not boot right after the flash | Download mode (volume down + power for 7 s, then volume up + volume down with the cable plugged in) and write the stock `init_boot` and `vbmeta` again. Nothing has changed yet in the rest of the tablet |
| The tablet has already run with root and one wants to return to stock | Write the whole `AYH3` firmware again with a data wipe. With Odin from the Windows PC (a tool already used on this tablet); with Heimdall it is untested: the `super` partition is 18.9 GB |

Download mode is in the bootloader, which is never written.

## 6. Not tested

- That Heimdall can also write (so far it has only read).
- That the bootloader accepts an `init_boot` without the `SignerVer03` block.
- That writing the two partitions is enough, instead of the whole `AP`.
- That Magisk 31.1 works on this model: I found neither confirmations nor reports specific to the Exynos 1580.

## 7. Outcome (2026-12-28)

Flashed with `heimdall flash --INIT_BOOT_A init_boot.img --VBMETA_A vbmeta.img`: both partitions uploaded
without errors, automatic reboot.

| What was uncertain | Outcome |
|---|---|
| Heimdall can write | Yes |
| The bootloader accepts `init_boot` without the `SignerVer03` block | Yes. In its log: `check_signature (INIT_BOOT) invalid`, then `[AVB 2.0 ERR] authentication fail (orange)`, orange warning and normal boot |
| Writing the two partitions is enough, instead of the whole `AP` | Yes |
| Magisk 31.1 works on this model | Yes: `magiskd` running, `su` gives `uid=0`, SELinux stays `Enforcing` |
| Data wipe | Required at the first boot: Android stops in recovery with "Can't load Android system" (`fs_mgr_mount_all`); after "Factory data reset" it starts normally |
| Knox | `ro.boot.warranty_bit` went from 0 to 1 |

Things we did not expect, to know for next time:

- **Magisk 31.1 no longer shows the root request**: it denies it at once (`su: request rejected (2000)`) until the app
  is ticked in the list "Accesso root → + → Grant Superuser" ("Accesso root" is "Root access"). For `adb` the
  entry is "Shell".
- After the data wipe Samsung's component `com.samsung.android.cidmanager` shows a blocking window
  ("Aggiornamento servizi", "Services update": a restart for the phone carrier) whose "Riavvia" ("Restart") button
  does nothing; `persist.sys.csc_status` stays `normal` (it was `cscUpdated` before). Remedy used:
  `pm disable-user --user 0 com.samsung.android.cidmanager` (undone with `pm enable`). The cause has not been
  investigated.
- `knox.kg.state` is `Error` with the tablet offline (before: `Checking`).
- Samsung's `proca` service restarts every 5 seconds: noise in the log, no visible effect.
- The two update packages come back after the data wipe: removed again before any network connection.

What root allows, checked:

- **Copy of the partitions**: 66 partitions of up to 128 MiB (among them `efs`, `sec_efs`, `cpefs`, `param`, `up_param`,
  `keyrefuge`, bootloader, `radio`), 1.2 GB, checksums equal to those computed on the tablet. It is in the tablet's
  backup, outside the repository.
- **Log of the previous boot**: `/proc/last_kmsg` (2 MiB) holds the tail of the kernel log of the previous
  boot and **the whole bootloader log of the current boot**. It is the way to read what happened after
  a failed boot of the probe.
- `/dev/kvm` exists with `rw` permissions for everyone; only SELinux was denying it to the `shell` user.
- The backlight is controlled from `/sys/class/backlight/panel/brightness` (maximum 300).

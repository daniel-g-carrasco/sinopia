# Stock firmware X526BXXS4AYH3: how it is laid out

Analysis of 2026-12-27 on the package for SM-X526B, EUX market (Android 15, One UI 7, security patches of 2025-08).
It is the tablet's way back and the raw material for the port. Samsung's files do not go into the repository:
they cannot be redistributed.

## 1. Archive and checks

- Archive: `SAMFW.COM_SM-X526B_EUX_X526BXXS4AYH3_fac.zip`
  (10.8 GB), with the `.sha256` file next to it.
- SHA-256: `619d919b6b0cdfa1e8d2a5fe6bc118aa4b237048270c43122a61bce2b4b9ab69`.
- The zip extracts with no CRC errors; the five `.tar.md5` packages have the right internal MD5.
- It matches the tablet: same build read over adb, same kernel string
  (`6.6.50-android15-8-abX526BXXS4AYH3-4k`).
- Extracted working copy: `~/scratch/work/s10fe-firmware-AYH3/` (14 GB, can be regenerated from the zip).

## 2. The five packages

| Package | Contents | Notes |
|---|---|---|
| `AP` | `boot`, `init_boot`, `vendor_boot`, `dtbo`, `vbmeta`, `vbmeta_system`, `super`, `userdata`, `misc` | the system |
| `BL` | `sboot`, `up_param`, `harx`, `uh`, `ldfw`, `tzsw`, `tzar`, `fld`, `sld`, `svm`, `keystorage`, `dtp`, `vbmeta` | the bootloader: not to be touched |
| `CP` | `modem` | mobile network |
| `CSC` | partition table (`GTS10FE_EUR_OPEN.pit`), `prism`, `optics`, `cache`, `omr` | wipes the data |
| `HOME_CSC` | like `CSC`, without wiping | in February 2026 the restore with this one failed |

`up_param` is the partition with the images shown at boot, including the unlocked bootloader warning.

## 3. The boot chain

| Image | Format | Contents |
|---|---|---|
| `boot.img` | Android boot v4 | the kernel only (37 MB, uncompressed, 4 kB pages), no ramdisk |
| `init_boot.img` | Android boot v4 | the generic ramdisk: Android's `init` and little else (4 files) |
| `vendor_boot.img` | vendor boot v4 | three ramdisks, the device tree, the boot configuration |
| `dtbo.img` | table of 10 overlays | the board variants; the tablet surveyed uses number 5 |

Inside `vendor_boot`:

- **ramdisk 00** (252 files): Samsung's first stage and recovery mode. There is no separate `recovery`
  partition: recovery lives here.
- **ramdisk 01, "dlkm"** (231 modules): the first-stage modules with `modules.load`, that is, the loading
  order that could not be read from the tablet.
- **ramdisk 02, "16K"** (355 modules): the same set for a kernel with 16 kB pages.
- **Device tree** (272 kB): it describes the chip (`samsung,s5e8855`), not the board. The tablet's own
  parts (panels, touch, pen) are in the `dtbo` overlays.
- Vendor command line: `panic_on_warn=0 bootconfig loop.max_part=7`.
- Boot configuration: `androidboot.serialconsole=0`.

The kernel adds its own: `console=ttynull … kvm-arm.mode=protected bootconfig ioremap_guard`.

## 4. Verification at boot

- `vbmeta` is signed SHA256_RSA4096, rollback index 0.
- It holds the hashes of `boot`, `init_boot` and `vendor_boot`, and the hash trees of the partitions
  inside `super`. `dtbo`, `prism` and `optics` have a chain of their own.

So changing `init_boot` or `vendor_boot` also needs a `vbmeta` with verification turned off, which the
unlocked bootloader accepts. It is the same thing Magisk's procedure for Samsung devices does.

## 5. What follows for the Linux probe

- The cleanest entry point is `init_boot`: it holds only the first program started. If we replace it
  with ours, Samsung's kernel and modules stay identical.
- The modules and their order are already in the "dlkm" ramdisk, which the bootloader loads anyway.
- The images to write would be two, `init_boot` and `vbmeta`; the way back is to write the two originals again.
- No `ramoops` memory is declared in the base device tree: Samsung uses a mechanism of its own (`dss`). How to
  read the log after a failed boot is still to be studied in the overlays.

## 6. The partitions inside `super` and the board variants

`super` holds `system`, `system_ext`, `product`, `vendor`, `vendor_dlkm`, `system_dlkm` and `odm`, all in
EROFS format and only in copy A (B is empty). `vendor`, `vendor_dlkm` and `odm` were extracted.

| Part | What the firmware has | What it means for Linux |
|---|---|---|
| Modules | 231 in the boot ramdisk, another 52 in `vendor_dlkm` | our boot has to load the second group |
| Wi-Fi and Bluetooth | `mx140` firmware in `vendor/firmware/wifi` and the service `vendor/bin/wlbtd` | besides the module, a replacement for that service is needed |
| Touch | `nt36523_gts10fe_csot` firmware (Novatek, built into the CSOT panel) | it must be available when the module loads |
| Pen and keyboard | `wacom` and `stm32` nodes in the board variant | Wacom pen; the cover keyboard has a microcontroller of its own |
| Audio | ABOX firmware (`calliope_*`, `abox_tplg`), parameters of the TI amplifiers, `cs40l26` vibration | it is the most laborious part |
| GPU | only closed libraries for Android (`libEGL_samsung`, `vulkan.samsung.so`) | on Linux the only way is the free RADV driver on top of `sgpu` |
| Display | two panels, CSOT and BOE, 1440 x 2304 at 90 Hz with DSC compression | which panel is fitted is read from the tablet |

`dtbo` has ten variants in two sets of five, told apart by board revision. The tablet surveyed is
revision 6 and uses variant 5, valid for revisions 5 and up. There is no `ramoops` memory there
either: reading the log after a failed boot needs another way.

Tools installed on the laptop with Homebrew for this analysis: `dtc`, `erofs-utils`.

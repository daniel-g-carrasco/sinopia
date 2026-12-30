# Study of our own kernel (2026-12-28)

Question: can the Tab S10 FE have a kernel with what the stock one lacks (user and process namespaces,
`devtmpfs` and the rest) without losing the vendor's drivers? And what does it cost?

The study (sections 1 to 10) was done on the laptop, without writing anything to the tablet: from the tablet we only
read the description of the running kernel's structures (`/sys/kernel/btf/vmlinux`) and the 94 modules of
`system_dlkm`. Then the kernel was written and booted: **the outcome is in section 11**.

## 1. Short answer

Yes, and it costs little.

1. Samsung publishes the exact sources of the tablet's build (`X526BXXS4AYH3`). Rebuilt with the same compiler
   and with the configuration read from the tablet they give **the same kernel**: same version, same size to the byte,
   same exported symbols with the same checksums.
2. The options that systemd, Flatpak and containers need (**user, process and IPC namespaces, POSIX message
   queues, `devtmpfs`, `fhandle`, `autofs`, extended attributes and ACLs on `tmpfs`**) can be turned on **without
   changing a single checksum**: the 282 vendor modules and the 94 stock GKI modules load just as they are.
3. **System V IPC** on its own would break every module; with a ten-line patch that uses the reserved slots
   provided by Android it too can be turned on without changing anything.
4. The per-group process and device limits, the per-group CPU limit, nftables and the virtual console do change
   the interface: to have them the modules must be rebuilt too. It can be done: **all 282 vendor modules can be
   rebuilt from the published sources**. But then Android would need the new modules as well, and other
   partitions would have to be rewritten. Not worth it now.
5. A full build of the kernel takes six to seven minutes on the laptop; kernel plus vendor modules, ten.

**Booting was untested when this section was written**: to test it the `boot` partition had to be written, and
that required approval (section 9). It has been tested since: section 11.

## 2. The sources

Site: `https://opensource.samsung.com/uploadSearch?searchValue=SM-X526B`. There are three publications for the model;
two are for Android 16 and are of no use. The one for Android 15 (identifier 13239) contains the base and an
update for each build, including the tablet's. The download needs no registration: one accepts a
"no warranty" clause and optionally states the purpose. The site runs at about 180 KB/s (half an hour for 342 MB).

| File | Contents | SHA-256 |
|---|---|---|
| `SM-X520_15_Opensource.zip` (340 MB) | base, build `AYC5`: kernel, Exynos drivers, tools | `2e4e0c02…f039787` |
| `SM-X526B_15_Opensource_dts.zip` (1.1 MB) | hardware description of the 5G model | `b54c4466…bff144c` |
| `SM-X520_15_Opensource_…_X526BXXS4AYH3_….zip` (1.2 MB) | update to the tablet's build | `5bc0e3e1…1d26741` |

They are unpacked in this order, one on top of the other. The result (2.1 GB) contains:

- `kernel-6.6/`: the Android common kernel 6.6.50 with Samsung's additions (protections UH, RKP, KDP, DEFEX, FIVE,
  PROCA; `ntfs3`; `ksmbd`);
- `exynos/soc-series/s-android15/`: the SoC's drivers (display, SCSC Wi-Fi and Bluetooth, modem, audio, UFS,
  USB, sensors, EMS scheduler, thermal);
- `exynos/device/mx/mx8855/`: the device's drivers (panels, touch, Wacom pen, battery, charger, NFC,
  fingerprint, keys) and the hardware description of `gts10fe`;
- `exynos/external-modules/`: GPU (`sgpu`, derived from `amdgpu`), camera;
- `build/`, `tools/`, `external/`: Google's build tool (kleaf, on Bazel), without its prebuilt
  programs.

There is no prebuilt module in the package: everything is source.

## 3. How to build it

Samsung's instructions ask for Bazel and Google's tools (`repo sync`, several gigabytes). They are not needed: the
same Makefiles can be run with `make`, as long as one reproduces what kleaf passes to them. The scripts are in
`kernel/`:

| File | What it does |
|---|---|
| `kernel/Containerfile` | Podman container with the tools (Debian 13) |
| `kernel/env.sh` | paths and container start, in one place only |
| `kernel/make.sh` | `make` on the kernel or on a tree of Exynos modules, for one variant |
| `kernel/variant.sh` | stock configuration + fragments + patches, then kernel and kernel modules |
| `kernel/modules.sh` | kernel with the device configuration, then the four trees of vendor modules |
| `kernel/kmi.py` | reads symbols and checksums from modules and images and compares them |
| `kernel/config-AYH3` | the stock kernel's configuration, read from the tablet's `/proc/config.gz` |
| `kernel/fragments/` | the groups of options tried |
| `kernel/patch/sysvipc-kabi.patch` | System V IPC in the reserved slots |

The compiler is the one the stock kernel declares in `/proc/version`: AOSP's clang 18.0.0 "r510928", downloaded
from `android.googlesource.com` (branch `main-kernel-build-2024`, 906 MB). The downloaded sources are never touched:
each variant sees them under a writable layer of its own.

Things one has to know, found by running into them:

- **The version part `-android15-8-abX526BXXS4AYH3`** comes from the build number; kleaf puts it in a
  `localversion` file in the output folder. Without it, the stock modules refuse the kernel (different version).
- **The list of symbols to export** (`abi_symbollist.raw`) is the union of the `android/abi_gki_aarch64*` files. One of
  those files does not end with a newline: joining them with `cat` loses a symbol.
- **DEFEX**, Samsung's security module, writes generated files inside the source folder: with read-only
  sources the build stops.
- **The link `common` → `kernel-6.6`** is required by the instructions: the Exynos drivers include internal files
  of the kernel through it.
- **The "device" kernel**, the one the vendor modules are built against, also has the drivers' options
  and does not trim the exported symbols (`cfg80211`, used by Wi-Fi, is built by Samsung outside the GKI list).
- **The compiler options (`KCFLAGS`) go in the environment**, not on the `make` command line: the Exynos Makefiles
  add their own paths to them.
- **The container's distribution matters.** With Fedora 44 the auxiliary tools of kernel 6.6 do not
  build (glibc 2.43, OpenSSL without the "engine" headers); with Debian 12 `pahole` 1.24 cannot read the
  debug information of clang 18. Debian 13 is fine.

Times on the laptop (12 logical processors), from scratch: kernel and its 94 modules 374-409 seconds; kernel plus the
four trees of vendor modules 10 minutes and 9 seconds. Space: 2 GB per variant.

## 4. The rebuilt kernel is the stock one

Comparison between the image extracted from the firmware (`boot.img`) and the one built with `kernel/variant.sh serie`:

| What | Stock | Rebuilt |
|---|---|---|
| Version | `6.6.50-android15-8-abX526BXXS4AYH3-4k` | same |
| Declared compiler | clang 18.0.0 r510928, LLD 18 | same |
| Image size | 37 243 392 bytes | same |
| Configuration (2303 active options) | — | same, except four entries that depend on the build environment |
| Exported symbols | 8214 | 8214, the same ones |
| Checksums (CRC) of the common symbols | — | **0 different** |
| Kernel modules | 94 | 94, same version |
| Data structures (BTF of the running tablet) | 11 000 | 11 000, same sizes |

The image is not identical byte for byte (dates, paths, module signing key generated at every build):
it is the same program, not the same file.

The four configuration entries that differ: `CC_CAN_LINK`, `CC_CAN_LINK_STATIC` and `UAPI_HEADER_TEST` (my environment
does not have the arm64 libraries to link test programs) and `PAHOLE_VERSION`.

**How compatibility is measured.** The kernel accepts a module only if, for every symbol the module uses,
the checksum (CRC) written in the module equals the kernel's. The checksum changes when the shape of the types
the symbol touches changes. `kernel/kmi.py` reads the checksums from the modules (section `__versions`), from the
kernel image (tables `__ksymtab` and `__kcrctab`) and from the `Module.symvers` of a build. Calibration: the 282 vendor
modules used by the tablet (vendor_boot and vendor_dlkm) request 2374 symbols from the kernel, and against the stock
kernel they all match. A 283rd module, `scsc_bt_16k.ko`, is for the variant with 16 KB pages and does not load on the
tablet.

## 5. Which options can be turned on

Each row is a full build: stock configuration plus the fragment named (`kernel/fragments/`).
The rows from the third on also include the options of the second.

| Variant | Options | Checksums changed out of 8213 | Vendor modules rejected out of 282 |
|---|---|---|---|
| `serie` | none | 0 | 0 |
| `sicure` | `USER_NS` `PID_NS` `IPC_NS` `POSIX_MQUEUE` `DEVTMPFS` `FHANDLE` `AUTOFS_FS` `TMPFS_XATTR` `TMPFS_POSIX_ACL` | **0** | **0** |
| `sysvipc` | `SYSVIPC` | 5403 | 282 |
| `cgroup` | `CGROUP_PIDS` `CGROUP_DEVICE` | 2841 | 235 |
| `cfs` | `CFS_BANDWIDTH` | 146 | 29 |
| `nft` | `NF_TABLES` and family | 947 | 194 |
| `vt` | `VT` `FB` `DRM_FBDEV_EMULATION` `FRAMEBUFFER_CONSOLE` | 21 | 4 |
| **`nostro`** | `sicure` + `SYSVIPC` with the patch + stock modules accepted | **0** | **0** |

The stock kernel exports 8214 symbols (section 4). The first build environment gave 8213, without `hid_hw_close`,
and the counts in this table were most likely taken against that build: the difference of one is not a symbol
that changed.

Why the first ones change nothing: in the kernel headers those options turn on functions, not structure
fields. Why the others do:

- `SYSVIPC` adds two fields in the middle of the process structure (`task_struct`) and shifts all those after them;
- `CGROUP_PIDS` and `CGROUP_DEVICE` add two subsystems and lengthen the tables inside `cgroup` and `css_set`;
- `CFS_BANDWIDTH` adds fields to the scheduler's structures, which the Exynos drivers (EMS) use directly.
  The 29 modules hit include display, GPU, Wi-Fi and storage;
- `NF_TABLES` adds a part to the network structure (`net`);
- `FB` adds fields to the backlight and to DRM. The 4 modules hit are precisely those of the display.

### System V IPC without breaking anything

At the end of `task_struct` Android reserves eight 64-bit slots for additions made after freezing the interface.
The patch `kernel/patch/sysvipc-kabi.patch` takes the two System V IPC fields out of the middle and puts them in place
of reserves 1 (8 bytes) and 2-3 (16 bytes). Checks on the `nostro` kernel:

- the image exports 8220 symbols: the 8214 stock ones, all with the same checksum, plus 6 new; modules rejected:
  0 of 282 from the vendor and 0 of 94 GKI; the image is 36 854 272 bytes;
- comparison with the BTF read from the running tablet: all 11 000 structures have the same size and the same
  holes; `task_struct` is 4800 bytes long in both and differs only at the two addresses 3576 and 3584, where in place
  of the three reserves there are `sysvsem` and `sysvshm`; 73 structures are new (autofs, IPC, message queues).

Limit: the checksums say that the shape does not change, not that no vendor module writes into those reserves.
In the sources nobody uses the reserves of `task_struct` (Samsung uses the "vendor" and "OEM" slots, which are
other fields).

### The stock GKI modules and the signature

The 94 modules of `system_dlkm` are signed with a key that Samsung generates at every build. The rebuilt
kernel has a different key: it sees them as unsigned and, with GKI protection (`MODULE_SIG_PROTECT`), rejects
those that export "protected" symbols (zram, Bluetooth and others). To keep booting Android with our
kernel, the `nostro` variant turns that protection off (`kernel/fragments/android.fragment`): the stock modules
load as unsigned and the checksum check stays. The alternative, cleaner but more work, is to
put into our kernel Samsung's public certificate extracted from the stock image.

## 6. The vendor modules can all be rebuilt

`kernel/modules.sh dispositivo` builds the kernel with the device configuration (the stock one plus Samsung's
fragments: 661 more options, no checksum changed) and then the four trees.

| Tree | Modules produced |
|---|---|
| `exynos/soc-series/s-android15` | 159 |
| `exynos/external-modules/sgpu` | 1 |
| `exynos/external-modules/camera` | 12 |
| `exynos/device/mx/mx8855` | 104 |
| kernel modules beyond GKI (`cfg80211`, `drm_display_helper`, `gpu-sched`…) | 8 |

Comparison with the 282 vendor modules present in the firmware: **282 of 282 rebuilt**, all with the same
version and with **exactly the same symbol requests and checksums** as their stock twin. Two extra modules
(`pablo-init.ko`, `pablo-self-tests.ko`, camera tests) are not in the firmware.

With all the options together, including those that change the interface (`kernel/modules.sh tutto` with the six
fragments: System V IPC without the patch, cgroup, CPU limit, nftables, console): kernel and modules build without
errors, again 282 of 282 plus the two test ones, and the modules rebuilt this way match their kernel. The stock
ones, against that kernel, would all be rejected.

What the sources do not contain is the programs outside the kernel: the GPU's graphics libraries, Android's
services for camera, audio and sensors, the chips' firmware (which stays the tablet's own).

## 7. What changes for Linux and for Android

The kernel is in the `boot` partition and is the same for Android and for the probe's Linux: `init_boot` decides which
one starts, as today.

With the `nostro` kernel in `boot`:

- **Linux** has user and process namespaces: Flatpak, Podman and Distrobox without privileges, the protections of
  browsers and of systemd, GTK's image loader with its protection. It has `devtmpfs`, so `/dev` the way
  udev and systemd want it, without the nodes the probe creates by hand. It has System V IPC (PostgreSQL, `fakeroot`,
  X11's shared memory). It loads the stock vendor modules, as today.
- **Android** keeps booting with its stock modules, without touching `vendor_boot`, `vendor_dlkm` or `super`.
- **Left out** are the per-group limits on the number of processes and on CPU (systemd and Podman work all the same,
  without those limits), nftables (iptables remains, which the kernel already has) and the text console on the screen.
- **Unchanged** is the one-processor limit of virtual machines: it comes from Samsung's hypervisor, not from the kernel.

To have the left-out options too, the vendor modules would have to be rebuilt. For Linux it is easy (the
probe loads the modules from wherever it wants). For Android it is not: its modules are in `vendor_boot` and in
`vendor_dlkm` (inside `super`), which would have to be rewritten. It is a much bigger step for a small gain.

## 8. What is not tested, and the risks

- **Booting.** It was the main doubt: no rebuilt kernel had ever started on the tablet, and the stock image
  has the `SEANDROIDENFORCE` mark and the AVB footer at its end. Settled: it boots (section 11).
- **Samsung's protections** (UH, RKP, KDP) stay on as in the stock kernel and talk to the hypervisor.
  They did not keep our kernel from booting.
- **If the kernel does not start**, the probe does not start either (it is in `init_boot` but needs a kernel): the
  hands-free flashing loop is gone. One goes back to download mode with the keys and writes the stock `boot.img`
  again, which is already on the laptop (`~/scratch/work/s10fe-firmware-AYH3/ap/boot.img`). The bootloader is not
  touched.
- **The rebuilt modules** have been compared by version and symbols, not run. The recommended
  road does not need them.
- **`devtmpfs` and Android.** Android does not use it and should not notice (it does not mount it). Outcome in
  section 11.
- **Updates.** A kernel of ours is valid for this build. At every Samsung firmware update it must be redone with
  the sources of that build (the tablet stays on One UI 7 anyway).

## 9. Costs and decision

In assisted development sessions:

| Step | Sessions | Operator needed |
|---|---|---|
| `boot.img` from the `nostro` kernel (the tool `tools/s10fe_img.py` can already make `init_boot`: same format) and boot test, first with the rebuilt `serie` kernel, then with `nostro` | 1 | yes, at the tablet, for the first flash of `boot` and for the keys if we have to go back |
| Probe and system adapted (`devtmpfs`, no nodes by hand), test of Flatpak and Podman, Android booting again | 1 | for the tests on the screen |
| Later, only if needed: rebuilt modules for the left-out options | 1-2 | no |

**Recommendation.** Take the first step. The gain is large (Flatpak, containers, full systemd: the part that
was missing to use an ordinary distribution) and only one more partition is written, with the way back ready.

**Decision (2026-12-28):** go ahead. The `BOOT_A` partition was written: section 11.

## 10. How to redo it

```sh
podman build -t localhost/s10fe-kernel-build -f kernel/Containerfile kernel
# sources unpacked in ~/scratch/work/s10fe-kernel/src, clang in ~/scratch/tools/aosp-clang-r510928/clang-r510928
F=kernel/fragments
kernel/variant.sh serie
kernel/variant.sh sicure $F/safe.fragment
kernel/variant.sh nostro $F/safe.fragment $F/sysvipc.fragment $F/android.fragment kernel/patch/sysvipc-kabi.patch
kernel/modules.sh dispositivo

A=~/scratch/work/s10fe-kernel/analisi
python3 kernel/kmi.py image boot/kernel > $A/serie.kernel.tsv          # the kernel extracted from the firmware
python3 kernel/kmi.py modules vendor_boot/lib/modules vendor_dlkm/lib/modules > $A/serie.moduli.tsv
python3 kernel/kmi.py diff $A/serie.kernel.tsv ~/scratch/work/s10fe-kernel/out/nostro/Module.symvers
python3 kernel/kmi.py compare ~/scratch/work/s10fe-kernel/out/nostro/Module.symvers $A/serie.moduli.tsv
```

Material outside the repository: Samsung's sources and archives in `~/scratch/work/s10fe-kernel/{samsung,src}` (3.2 GB),
builds in `~/scratch/work/s10fe-kernel/out` (2 GB per variant), compiler in
`~/scratch/tools/aosp-clang-r510928` (3.8 GB). All of it can be downloaded or generated again.

## 11. Outcome on the tablet (2026-12-28)

The `BOOT_A` partition was written three times, always with Heimdall and without touching the
keys (`tools/flash.sh`). The images are built by `tools/s10fe_img.py boot`: header of the stock `boot.img`,
our kernel, no signature.

| Flash | Kernel | Outcome |
|---|---|---|
| 1 | the stock one, taken from the firmware, in an image with neither Samsung's signature nor the AVB footer | the probe is back in 82 s: **the bootloader accepts an unsigned `boot`** |
| 2 | `serie-android`: rebuilt from the sources, with only the GKI module protection turned off | boots; 356 modules as before, no module rejected, session and Wi-Fi as before |
| 3 | **`nostro`** (section 5) | boots; same 356 modules; it is the kernel that stays on the tablet |

With the `nostro` kernel, actually tested:

| What | Outcome |
|---|---|
| Vendor modules and stock GKI modules | all loaded (356), no "Unknown symbol", no signature rejected; the GKI modules show up as unsigned, as expected (section 5) |
| User, process and IPC namespaces | `unshare -U`, `-Ur`, `-fp --mount-proc`, `-i` work. **Not from a system started with `chroot`**: the kernel refuses them to anyone whose root is not that of their mount namespace. The probe was changed for this (`docs/boot-probe.md`, section 17) |
| `devtmpfs` | mounted by the probe on `/dev`: 443 entries, no node created by hand |
| System V IPC, POSIX queues, `autofs`, extended attributes on `tmpfs` | `ipcmk` and `ipcs`, `/dev/mqueue` and `autofs` mounted by systemd, `setfattr` on `/tmp`: they work |
| bubblewrap, Podman, Distrobox, Flatpak **as an unprivileged user** | they all work (details in `docs/boot-probe.md`, section 17) |
| Debian 13 with systemd as PID 1 | `running`, no failed unit; user namespaces there too |
| **Android** with the same kernel | boots in 52 s up to the initial screen: encrypted data readable, SELinux active, Magisk's root present, 356 modules, no loading errors. It does not mount `devtmpfs`. No other partitions were written |

The round trip Linux → Android → Linux is done from the laptop, without keys:
`tools/flash.sh INIT_BOOT_A <image> <log> [probe|android]` takes the tablet to download mode from the
running system, writes and waits for the system just written to answer (67 s to go back from Android to the probe).

The entries of section 8 that these tests did not touch stay as they were, and so does what the kernel lacks
(section 7): the per-group limits of containers (`--pids-limit`, `--cpus`) were not tested. Not tested with this
kernel: Android used for long (audio, camera, modem), virtual machines, Waydroid.

Return to the stock kernel, if it were needed: `tools/flash.sh BOOT_A <stock boot.img> <log>`. The stock
`boot.img` is the one of firmware `AYH3`, with its signatures.

## 12. `btrfs`, and a fixed vendor module (2026-12-28)

**`btrfs` goes into the kernel without changing the interface**, with a patch. openSUSE Leap 16.1, the system under
test, wants it for the system's snapshots in its immutable form (the choice of the distribution is still open:
`docs/todo.md`).

| Variant | Exported symbols with a checksum different from stock | Stock modules rejected |
|---|---|---|
| `nostro` + `CONFIG_BTRFS_FS=y` | 56 | 3 (`ssg.ko`, `vendor_zram.ko`, `scsc_bt_16k.ko`; the third was already out with `nostro`) |
| the same, with `kernel/patch/btrfs-without-punt-bio.patch` | 0 | 1, like `nostro` |

`BTRFS_FS` turns on `BLK_CGROUP_PUNT_BIO` by itself, which adds two fields to `struct blkcg_gq` and changes the
checksum of 56 symbols of the block layer. The patch removes that link: without the option, btrfs submits compressed
writes directly instead of from the control group that asked for them (it is what it already does with the disk
control groups turned off). Cost: those writes are not charged to the right group. There are no per-group I/O limits
here.

```sh
kernel/variant.sh btrfs kernel/fragments/safe.fragment kernel/fragments/sysvipc.fragment \
    kernel/fragments/android.fragment kernel/fragments/btrfs.fragment \
    kernel/patch/sysvipc-kabi.patch kernel/patch/btrfs-without-punt-bio.patch
```

Written to `BOOT_A` on 2026-12-28: 356 modules loaded, none rejected; `btrfs` is in `/proc/filesystems`; on a
test file, subvolume, `zstd` compression, read-only snapshot and `btrfs check` without errors. It is the kernel
that stays on the tablet (`~/scratch/work/s10fe-kernel/boot/2026-12-28-btrfs/boot.img`).

**A vendor module can be replaced with its fixed version.** Section 6 said that the 282 modules can be
rebuilt identical; here a modified one is used, the display driver `exynos-drm.ko`, for three defects that do not
show on Android, fixed by two patches (`docs/gpu-study.md`, section 8). Built with `kernel/modules.sh video <patches>`: same version
and same symbol requests as the stock one, same checksums for what it exports to the other modules. The probe loads
it, and carries it in its own boot archive in place of the one in `vendor_boot`; `vendor_boot` is not touched and
Android keeps using its own.

On the tablet since 2026-12-28: loaded (`/sys/module/exynos_drm/taint` says `OE`, that is, out of tree and unsigned;
the stock one gives `O`), 356 modules as before, the probe's graphical session unchanged.

## 13. Moving up to Android 6.6.165 (2026-12-29)

The AYH3 sources have no Git history. Comparing the contents of 485 nearby Android common trees gives
`f4053f5bc534b4ff693d46dfd40fe67ad8548a1d` as the closest base, with 81,687 identical files. On 29 December the
head of `android15-6.6` was `1092b628660d`, Linux 6.6.165, with `KMI_GENERATION=8`. The range from Linux 6.6.50
comprises 115 stable releases and 27,849 non-version commits in the Linux stable history. This count includes
all kinds of changes. [Android common commit](https://android.googlesource.com/kernel/common/+/1092b628660d0cd8e07be46d474e6a9e0fd7bc16)

The three-way merge had 50 conflicting paths. The choices and the follow-up fixes are in `kernel/uprev/`.
The build keeps UH, RKP, KDP, DEFEX, FIVE, PROCA, NTFS3 and ksmbd enabled. The larger overlaps concerned
Samsung's F2FS changes, RKP calls around executable memory and modules, and ksmbd's credential handling.
See the [conflict list](../kernel/uprev/6.6.165.conflicts) and [resolution script](../kernel/uprev-resolve.py).

`kernel/uprev.sh` builds two variants from this tree. `uprev-btrfs` follows the boot recipe in section 12,
starting from `kernel/config-AYH3`. The saved `video` device configuration is the input to `uprev-video`,
which builds the four patched Exynos modules. `boot-uprev_R02.img` contains the `Image` from `uprev-btrfs`.
Its template is the saved `btrfs` boot image identified as the one in `BOOT_A`. We checked that
its payload matches the saved 6.6.50 `btrfs` build and extracted the configuration from that payload.

The btrfs patch applies as it is. Android common uses the first two `task_struct` reserves for `dmabuf_info`
and `user_dumpable`. The updated System V IPC patch uses slots 3–5 and keeps their original declarations
visible to genksyms. The BTF shows a 4,800-byte `task_struct` in both boot builds. `sysvsem` and `sysvshm`
move to offsets 3592 and 3600, respectively. All settings present in both boot configurations have the
same values. `olddefconfig` adds 30 entries and omits six old ones. ARM64 SME is unavailable because
Android common now marks it as broken. The configuration diff is in `out/uprev-btrfs/config.diff`.

| Check | Result |
|---|---|
| Boot kernel | `6.6.165-android15-8-abX526BXXS4AYH3-4k`, built with clang r510928 |
| Stock modules | 282 Samsung and 94 GKI modules for 4 KiB pages |
| Stock requests supplied by the boot kernel | 3,126 distinct symbols. Zero missing and zero CRC differences |
| Boot kernel exports | 9,419, including 1,201 new ones. The old `btrfs` kernel exported 8,220. Two old names disappear, and all common names keep their CRC |
| Four patched modules | `exynos-drm.ko`, `exynos_mfc.ko`, `scsc_bt.ko` and `sec-battery.ko`. All 905 requests resolve against `uprev-btrfs` and the module providers, with zero missing and zero CRC differences |
| Candidate boot image | Android boot header v4, original partition size of 64 MiB, kernel payload checked by `tools/s10fe_img.py` |

The two absent names are the `__traceiter_` and `__tracepoint_` exports of
`android_vh_mutex_unlock_slowpath_before_wakeq`. Android common shortened the hook name to
`android_vh_mutex_unlock_slowpath_bf_wakeq`. The 376 stock modules have no requests for the old names.
[Android common hook rename](https://android.googlesource.com/kernel/common/+/e0a26bcd3a82e3a725901cb65605a1bfb2fcc683)

The candidate preserves the `btrfs` signature configuration. Signature verification is enabled, signature
enforcement and GKI symbol protection are off. With the default loader policy, a valid signature whose key is
unavailable follows the untrusted-module path from section 5. A bad signature remains a fatal error. The old
and new loader implement the same GKI import and export checks. The protected-export list grew from 433 to
512 names and the source of the unprotected import list changed. The 376 modules face no additional GKI
restrictions with the boot configuration. The report lists the seven modules whose imports or exports meet a
changed entry in the lists. Boot and loading on the tablet still need a test.
[Android module protection policy](https://source.android.com/docs/core/architecture/kernel/modules)

```sh
nice -n 19 ionice -c3 kernel/uprev.sh all
```

This uses the Samsung source snapshot, the saved `btrfs` boot image and build, the `video` configuration and
export tables, and the saved GKI modules in `~/scratch/work/s10fe-kernel/`. It uses the unpacked AYH3 firmware,
the container image and the compiler from section 3. Set `S10FE_KERNEL_WORK` to use a fresh directory for a
repeat. `SHA256SUMS` records the boot image, kernel payload, KMI reports and four modules.

**Started on the tablet (2026-12-29, 22:13).** `boot-uprev_R02.img` (SHA-256 `6a0bba27…f1add7`, kept as
`~/scratch/work/s10fe-kernel/boot/2026-12-29-uprev-6.6.165/boot.img`) was written to `BOOT_A` and is the kernel
in use since. Before writing, the comparison was redone with the `kmi.py` of before this work: against the
377 stock modules the new image gives the same answer as the 6.6.50 one, line for line (the one module that
does not load is the one built for the other kernel release), 1201 exports are new, 2 gone, no CRC changed, and
the four rebuilt modules load. On the tablet: the probe loads 356 modules, as before; Leap reaches `running`
with no failed unit; GNOME on the GPU, Wi-Fi, the speaker chain, Bluetooth and the four video decoders are
there; the kernel log has the same error lines as with 6.6.50 and no new one. **Android boots with it too**
(Magisk's `init_boot`, 356 modules, modem online, root). The probe still carries the four modules built for
6.6.50; the ones built here for 6.6.165 were not loaded. Not tried: suspend, a long session, films.
To go back: write `~/scratch/work/s10fe-kernel/boot/2026-12-28-btrfs/boot.img`.

## 14. Full 6.6.165 kernel and its own modules (2026-12-30)

Sinopia replaced Android in `userdata`. The `full` preset uses the AYH3 device configuration and the
merged sources from section 13. It has a separate release, `6.6.165-android15-8-abX526BXXS4AYH3-full-4k`.
It uses the regular System V IPC and Btrfs implementations. The reserving of old Android structure slots
and the change to how Btrfs accounts writes were needed for the previous release's module interface.

The requested settings are checked against the final `.config` after `olddefconfig`. The build also keeps
`CGROUP_BPF`, `BPF_SYSCALL`, `MEMCG`, `CPUSETS`, `BLK_CGROUP`, `PSI`, `BRIDGE` and `VETH` from the device
configuration, including `BLK_DEV_THROTTLING` and `BLK_CGROUP_IOCOST` for `io.max` and `io.weight`.
The table gives the source of each requirement. Tests on the tablet are described below.

| Options enabled | What uses them and what was checked offline |
|---|---|
| `CGROUP_PIDS`, `CFS_BANDWIDTH` | `TasksMax` writes `pids.max` and `CPUQuota` writes `cpu.max`. The 6.6 source puts these controllers behind the two options. [systemd resource control](https://www.freedesktop.org/software/systemd/man/latest/systemd.resource-control.html) |
| `CGROUP_DEVICE` | Provides the legacy device controller used by older container configurations. The unified hierarchy uses the existing `CGROUP_BPF` and `BPF_SYSCALL` for `DevicePolicy` and `DeviceAllow`. Verified the separate code paths in `kernel/cgroup` and `security/device_cgroup.c`. [systemd resource control](https://www.freedesktop.org/software/systemd/man/latest/systemd.resource-control.html) |
| `NF_TABLES`, `NF_TABLES_INET`, `NF_TABLES_IPV4`, `NF_TABLES_IPV6`, `NFT_CT`, `NFT_NAT`, `NFT_MASQ` | Both backends use an `inet` table with IPv4 and IPv6, connection tracking, masquerade and port forwarding. Kconfig selects the two address families for `inet`. [firewalld backend](https://github.com/firewalld/firewalld/blob/main/src/firewall/core/nftables.py), [netavark backend](https://github.com/containers/netavark/blob/main/src/firewall/nft.rs) |
| `NFT_FIB_IPV4`, `NFT_FIB_IPV6`, `NFT_FIB_INET`, `NFT_REJECT`, `NFT_REJECT_INET`, `NFT_LOG`, `NFT_LIMIT`, `NFT_REDIR` | firewalld uses FIB lookups for IPv6 reverse-path filtering, rejects with ICMP or TCP reset, limits logging, and redirects ports locally. Verified the expressions in the backend and the registration in `net/netfilter`. [firewalld backend](https://github.com/firewalld/firewalld/blob/main/src/firewall/core/nftables.py) |
| `NF_FLOW_TABLE`, `NF_FLOW_TABLE_INET`, `NFT_FLOW_OFFLOAD`, `NFT_COMPAT` | The three flow settings support firewalld's optional `NftablesFlowtable` setting. `NFT_COMPAT` supports the existing iptables extensions when used through `iptables-nft`. Verified the flow expression in firewalld and the xtables dependency in Kconfig. [firewalld backend](https://github.com/firewalld/firewalld/blob/main/src/firewall/core/nftables.py) |
| `NF_TABLES_ARP`, `NF_TABLES_BRIDGE`, `NF_TABLES_NETDEV`, `NFT_BRIDGE_META`, `NFT_BRIDGE_REJECT`, `NFT_FIB_NETDEV`, `NFT_REJECT_NETDEV`, `NF_CONNTRACK_BRIDGE`, `BRIDGE_NETFILTER`, `BRIDGE_VLAN_FILTERING` | Enables ARP, Ethernet bridge and per-interface rules alongside the backends' `inet` tables. Verified the family registrations, bridge expressions and VLAN support in `net/bridge` and `net/netfilter`. |
| `VT`, `FB`, `DRM_FBDEV_EMULATION`, `FRAMEBUFFER_CONSOLE` | `VT_CONSOLE` and `FRAMEBUFFER_CONSOLE_DETECT_PRIMARY` resolve to `y`. AYH3's `exynos_drm_drv.c` registers the display and calls `drm_fbdev_generic_setup()` with a 32-bit framebuffer. The Samsung panel and fbcon still have to be tried together. |

### Build and check on the laptop

Use the prepared AYH3 source tree from section 13 and the saved device configuration from section 6.
`kernel/uprev.sh prepare` can recreate the sources in a separate work directory. The kernel container, clang,
unpacked firmware, saved `system_dlkm`, and saved `/proc/modules` are the inputs from earlier sections.
The build below starts with an empty `out/full` in the selected work directory.

```sh
work=$HOME/scratch/work/s10fe-kernel-full
mkdir -p "$work"
S10FE_KERNEL_WORK=$(mktemp -d "$work/rebuild.XXXXXX")
export S10FE_KERNEL_WORK
export S10FE_KERNEL_SOURCE=$HOME/scratch/work/s10fe-kernel-uprev-r01/src
nice -n 19 ionice -c3 timeout 85m sh -ec '
        kernel/full.sh build
        kernel/full.sh package "$1" "$2" "$S10FE_KERNEL_WORK/delivery"
    ' sh "$HOME/scratch/work/s10fe-boot-userdata/probe-2026-12-29_R02/init_boot.img" \
    "$HOME/scratch/work/s10fe-kernel-uprev-r01/out/uprev-btrfs/include/config/kernel.release"
(cd "$S10FE_KERNEL_WORK/delivery" && sha256sum -c SHA256SUMS)
```

With a different work directory, set `S10FE_KERNEL_SOURCE` to the prepared source tree and use a new delivery
directory. `S10FE_KERNEL_CONFIG` can point at a freshly prepared device configuration. The default is
`~/scratch/work/s10fe-kernel/out/video/.config` (SHA-256 `77bb7259258655c432fd898e8d7f71b19516196b7115bd5d2d6ad227120e9757`).
The Exynos, SGPU, camera and device patches under `kernel/uprev/` adapt the external drivers to the newer
common interfaces. SGPU uses the scheduler arguments structure and the PCI resize API. The camera and
board drivers reuse the common `MIN` and `MAX`. The probe donor supplies its existing Alpine archive,
binaries, libraries and four legacy replacements. The source scripts come from this checkout.

`kmi.py` reads the CRCs from `Image`, checks the complete version magic and the versioned strong imports in
each rebuilt module, and resolves them against the image and the other modules' export tables. The packer strips debug
sections and signs the staged modules with SHA-256 and the key generated by this build. It checks the inventories again
after stripping. `coverage.tsv` records stock, saved running and rebuilt module names and their dependencies.
`order.tsv` shows the stock request positions and the resulting early and late load order.
There are 358 distinct entries in the three stock `modules.load` files. The probe follows their order for
the 356 modules in the saved running list, with the rebuilt hard dependencies moved ahead of their users.
`ptp_kvm.ko` and `zram.ko` are both in the archive and stay out of automatic loading. The GKI `zram` and the
loaded `vendor_zram` register the same `zram-control` class. The 16 KiB `scsc_bt_16k.ko` belongs to a different
kernel release.

A clean build and packaging took 15 minutes on the laptop with four jobs. The checks were run without the tablet.

| Check | Result |
|---|---|
| Kernel and external builds | 102 in-tree modules, 159 Exynos SoC, 1 SGPU, 12 camera and 104 device modules |
| Stock coverage | All 376 stock 4 KiB modules rebuilt. The two extras are `pablo-init.ko` and `pablo-self-tests.ko` |
| KMI | 17,066 kernel exports and 4,820 distinct requests from the rebuilt modules, of which 3,158 come from the kernel. Zero CRC differences and zero missing providers |
| Module archive and plan | 62,932,234 bytes of signed modules, 19,311,089 bytes as a gzip archive. The early list has 74 modules and its payload is 9,483,074 bytes. The late list has 282 modules. Together they match all 356 names in the saved running system |
| Boot and probe images | Kernel payload 41,355,776 bytes. The LZ4 ramdisk is 15,144,386 bytes and leaves 1,628,734 bytes in the 16 MiB `INIT_BOOT_A` image after the header. All 24 reused probe files match the donor byte for byte |
| Offline probe checks | The emulated Samsung shell accepts the new scripts and its `tar` reads the delivered load list. The local tests cover legacy selection, wrong build ID, archive mismatch, rescue media and a failed required module |

The checked files and `SHA256SUMS` are in `~/scratch/work/s10fe-kernel-full/delivery_R01/`.
`delivery_R02` keeps those exact bytes for `boot.img` and `modules.tar.gz`. It rebuilds `ramdisk.lz4` and
`init_boot.img` with the full boot guard. R02 booted with the previous kernel and reached Sinopia in
`stock` mode with 356 modules. With the full kernel it repeatedly reached `SEC_UPLOAD` after a watchdog
reset. There was no probe USB device and no new cache count. R03 keeps both files from R01 and changes
the probe. Build it from the saved deliveries without recompiling:

```sh
work=$HOME/scratch/work/s10fe-kernel-full
nice -n 19 ionice -c3 kernel/full.sh reprobe \
    "$work/delivery_R01" "$work/delivery_R02/init_boot.img" "$work/delivery_R03"
```

### Drivers needed before the probe starts

The AYH3 device tree supplies `kvm-arm.protected_modules`. In `arch/arm64/kvm/pkvm.c`,
`finalize_pkvm` is a synchronous device initcall. It waits for the initramfs and runs
`/system/bin/modprobe -q -- <module>` for each entry before dropping host privileges. The base vendor
ramdisk supplies the shell, linker and the `modprobe` link to Samsung's toolbox. The 4 KiB dlkm ramdisk
supplies 231 modules and their text indexes in `/lib/modules`. The 16 KiB files have a separate release
directory. R02's `init_boot` overlays two stock modules in `/lib/modules`, keeps two more replacements for
`vendor_dlkm` under `/sonda/modules`, and puts the rebuilt EL2 pair under `/sonda/full-modules` without an
index.

Samsung's toolbox resolves both early requests to the old 4 KiB files in R02. Both would be rejected by the
full kernel. For example, each asks for `module_layout` CRC `4e276f37`, while the full image exports
`0d094af1`. There are 13 distinct CRC differences across the pair. With versioned modules the loader
ignores the release word in the vermagic string. The first failure stops the pKVM request loop. The
finalizer clears the protected VM firmware and still attempts IOMMU setup and host finalization. The
EL2 loading API rejects new code after finalization. The missing EL2 setup may account for the observed
stall. The point at which the tablet stopped remains unknown.

R03 overlays the `modprobe` link in the probe ramdisk. For those kernel requests, with a matching full
release and kernel notes, it directs Samsung's toolbox to the isolated index with the two rebuilt modules.
The stock kernel and the normal stock userspace calls use the original toolbox arguments and stock indexes.
Once the probe starts, it loads the watchdog and its prerequisites, starts feeding the watchdog, and then
loads the other early drivers. The watchdog receives the DT boot argument `tmr_atboot` explicitly when
`insmod` runs. The probe checks for both protected modules before opening the full archive.

`kernel/full.sh package` and `reprobe` use `kmi.py order` to check the packed `.ko` files in sequence.
Each successful load supplies its own ELF export CRCs to the following loads. The same check on R02
accepts all 74 userspace loads in isolation and rejects both old protected files at the earlier point.
R03 accepts 2 EL2, 20 watchdog-phase and 52 other early loads. The shipped full configuration has
`TRIM_UNUSED_KSYMS` off. The order check covers strong symbol versions and provider order. Physical
driver probing, firmware calls and DMA still need the tablet.

### Module media and first boot

The probe starts its storage, watchdog, rescue keys and USB serial drivers from `init_boot`. The list includes
driver dependencies from `depmod`, stock soft dependencies, and board drivers required before storage appears.
The remaining drivers come from a gzip archive holding a regular `lib/modules/<release>` tree. The probe
matches the release and the SHA-256 values of the kernel notes and archive from `init_boot`. The notes include
the kernel build ID, so two builds with the same release still need their own probe image. It unpacks to a
temporary file system, then follows
the stock module requests with the new hard dependencies. It mounts the source read-only without journal
replay and releases it after copying. `@/boot-modules` is outside the root snapshots and can hold a bundle per
release. Alpine sees the staged tree. Leap can use it at `/lib/modules` if that mount point exists in its root.

### Full boot guard and retry

After the early drivers, the probe writes the kernel notes hash to `sonda/full-boot` on `cache`, the same
partition that holds the probe logs. It syncs and unmounts `cache` before opening the module archive. If there
is already a mark for this build, it logs `modules: the previous full boot was not confirmed`. An unreadable
or unwritable guard also stops the attempt. In either case the probe skips the archive and Sinopia, tries to
start headless Alpine in memory, and keeps the USB serial shell and the 300-second return to download mode.
The same recovery applies when neither medium yields the matching archive or a late driver fails to load.

The mark stays through late driver loading and for at least 30 more seconds. For an installed Sinopia boot,
the probe watches the existing snapshot record. It clears the mark when the snapshot selected for this boot
is recorded as good and no snapshot is pending. The 900-second handover timeout still restarts an unconfirmed
boot. For a boot that stays in Alpine, from the card or in memory, the probe waits 30 seconds after startup
with the USB interface configured and Dropbear started. Only an Alpine boot that got through late driver
loading can clear the mark this way. The Sinopia confirmation service in the installed image is sufficient.

The rescue keys still give the card priority when the guard allows a full attempt. A marked build goes to
the headless recovery path even with the keys held. A matching pair of kernel and probe with different kernel
notes can start a new attempt. The previous kernel still uses the stock lists and four replacements, ignores
the mark, and clears it when `cache` is available. If the kernel or an early driver stalls before the guard
can be read, use the hardware keys to enter download mode.

To retry the same build after dealing with the cause, connect to the memory Alpine over USB and run the
following as root before the return timer expires. The first command removes and syncs the mark. The second
runs only if that succeeds and restarts the tablet, closing the SSH session.

```sh
. ./sonda/usb-network.sh
ssh "root@$USB_ADDRESS"
nsenter -t 1 -m -r -w -- /system/bin/sh -c '
    /system/bin/sh /sonda/full-modules.sh retry &&
        /system/bin/sh /sonda/alpine.sh leave
'
```

### Logs before USB and after a reset

The probe saves its first snapshot as soon as the early drivers expose `cache`. It advances the persistent
count after writing the first snapshot and serializes that work with the automatic return process. Each
snapshot uses its own mount point. Existing `/proc/last_kmsg` and pstore records are copied into the first
saved snapshot. In Alpine, root can mount `/dev/by-name/cache` with `-t ext4 -o ro,noload` and read
`sonda/boot-N/1-modules` there. The captured pstore files, when present, are under its `pstore/` subdirectory.
Alpine also sees the live read-only pstore mount, if it was available to the probe.

Samsung's `dss.ko` owns the device tree's log regions and attaches its printk hook during its probe. It is
among the first drivers loaded by `/init`. Its previous ring can appear as `/proc/last_kmsg` after a reset,
provided the failing kernel reached DSS and the firmware preserved the ring. The recorded R02 recovery
had only the bootloader log there. No reserved, unused and reset-persistent area for ramoops was verified.
Neither the base DT nor the board overlays declares a ramoops node. The previous and full boot headers
have empty command lines. `loop.max_part=7` is in the vendor header and in the DT's `/chosen/bootargs`.
It provides no evidence about passing a nonempty `boot.img` header field. The checked Linux sources read
the DT boot arguments and extend them with the built-in command line. The bootloader source is unavailable.
R03 leaves RAM reservations and boot arguments as shipped. The probe can collect records from any
registered backend. There is still no verified persistent channel for a stall before DSS registers.

The Exynos watchdog can take over from the bootloader after its clock and board dependencies probe.
Letting the counter expire asserts a watchdog reset. The Exynos reboot handler for a live kernel is a
separate path. The probe uses its existing timed software return after it can run. If it stalls earlier,
the hardware watchdog may still send it to upload mode.

### First boot on the tablet

1. Verify R03's `SHA256SUMS` and have the previous boot image from section 13 ready. Verify the SHA-256 of
   the existing `@/boot-modules/<release>/modules.tar.gz` at the Btrfs top level. It already matches R03
   if it is the R01 or R02 archive. Have someone at the tablet before flashing the full kernel.
2. Flash R03's `init_boot.img` to `INIT_BOOT_A` with `tools/flash.sh` while the previous kernel is in `BOOT_A`.
   Verify `modules: mode stock`, the usual Sinopia session, 356 drivers and a fresh `1-modules` snapshot
   under the new counter on `cache`. If this fails, go back to the known previous probe.
3. Flash the matching `boot.img` to `BOOT_A`. Check `uname -r`, the early-module results, `archive verified`,
   both EL2 driver initialization messages, watchdog feeding, and absence of loader CRC, unknown-symbol and
   signature errors. Check UFS and the card. Reach Alpine and Leap, and check `systemctl is-system-running`.
   If the probe fails to appear, hold volume down and power for more than seven seconds. When the screen
   goes dark, hold both volume buttons with USB connected and confirm Download Mode on the tablet.
   Flash the previous `BOOT_A`, boot with the R03 probe in stock mode and read the first cache snapshot
   and `/proc/last_kmsg` before another boot. Restore the previous probe only if R03 also fails in stock mode.
4. In a separate network namespace, create an nftables table in each of `inet`, `ip`, `ip6`, `arp`, `bridge`
   and `netdev`. In the normal system check `firewall-cmd --state` and `nft list table inet firewalld`.
   Run rootful Podman with a bridge network and a forwarded port to check DNS, routing and port forwarding.
   Start a transient unit with `TasksMax`, `CPUQuota` and `DevicePolicy` and check its `pids.max`, `cpu.max`
   and device-access policy. For the panel, check `fb0` and fbcon in sysfs, switch to a text VT, and return to
   the graphical session. Recheck Wi-Fi, Bluetooth, speaker and microphone, GPU and video decoding, sensors,
   touch, pen and modem.
5. Test recovery by starting with the bundle available on the card and then with both bundle copies unavailable.
   With neither copy, check that the probe stays in headless Alpine. On the next boot check for the unconfirmed
   message and confirm that it stays in headless Alpine even if the archive is available again. Check the return
   timer, then use the retry command above. To revert, use download mode and write
   `~/scratch/work/s10fe-kernel/boot/2026-12-29-uprev-6.6.165/boot.img` to `BOOT_A`. If the probe cannot respond,
   enter download mode with the keys first. The new `INIT_BOOT_A` already supports that previous kernel.


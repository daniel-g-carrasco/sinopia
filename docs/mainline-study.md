# Mainline Linux on the Tab S10 FE 5G

30 December 2026 · SM-X526B (`gts10fe`), Exynos 1580 (`s5e8855`), AYH3

**Keep the rebuilt Samsung 6.6 kernel for the installed Sinopia system.** We built an alternative
`boot.img` for one question. Can Linux print a moving counter in the picture left by the
bootloader? **It can: on 2026-12-29 Linux 7.4 started on the tablet and counted on its screen**
(section 6, "The first trial"). The second build requests download mode after a fixed count.
Its longer profile also takes over the watchdog. The new hardware behavior awaits a trial.

Before a hardware trial, check the actual memory reservations passed by the bootloader
(section 3). The candidate deliberately discards its device tree. A successful build
cannot establish that firmware has left the proposed RAM free.

## 1. What is upstream

We chose [Linux 7.4](https://kernel.googlesource.com/pub/scm/linux/kernel/git/torvalds/linux/+/v7.4)
(20 December, `87b69755cfd3`). It is a released base with a
[fixed archive checksum](https://cdn.kernel.org/pub/linux/kernel/v7.x/sha256sums.asc).
The three driver series apply cleanly to it. Pinning a release also makes each addition
easy to remove on the next update. Follow new releases during bring-up, then consider a
long-term branch once the required drivers are in.

I compared the release sources with
[linux-next of 29 December](https://kernel.googlesource.com/pub/scm/linux/kernel/git/next/linux-next/+/7fb701e686ca2395cb196a473617499557d0e56c/)
and [Torvalds' tree of 28 December](https://kernel.googlesource.com/pub/scm/linux/kernel/git/torvalds/linux/+/ec4bfec84a86f7dc056c3d44d7bf27e394e2c2d7/).
The latter two have already moved beyond 7.4. Dates in the first column are posting dates.

| Series | 7.4 | Later trees and what we built |
|---|---|---|
| [Initial support v3, 27 June](https://lore-kernel.gnuweeb.org/linux-samsung-soc/20260627171228.2687857-1-alim.akhtar@samsung.com/T/) | [Board and SoC commit, 13 July](https://github.com/torvalds/linux/commit/f03058d3768c3ec4af0fab7a36d0631423cb3cf5). SMDK, CPUs, PSCI, GICv3, timer, pin banks and pin driver | The SoC include is byte-identical in 7.3, 7.4 and next. Only SMDK in next's Exynos Makefile. Reused the include. |
| [SYSREG binding, v3 resend 01/14, 13 November](https://lore-kernel.gnuweeb.org/linux-samsung-soc/20261113110612.3265841-2-raghav.s@samsung.com/) | Missing | [In Torvalds' tree](https://github.com/torvalds/linux/commit/8aed6f7adc456f20a4f9300c22ff1be64eaa2a88) and next. Applied just this schema from the old clock series. |
| [Clocks v5, 10 December](https://lore-kernel.gnuweeb.org/linux-samsung-soc/20261210065023.3056582-1-raghav.s@samsung.com/T/) | Missing | [Review discussion, 21 December](https://lore-kernel.gnuweeb.org/linux-samsung-soc/6c816362-6c4a-4acb-824f-34e560632dce@kernel.org/). Neither tree builds an 8855 clock driver or has its DT nodes. Applied all 14 patches for TOP, PERIC, PERIS, HSI and USB. |
| [USB DWC3 v5, 5 November](https://lore-kernel.gnuweeb.org/linux-samsung-soc/20261105121401.1661711-1-selvarasu.g@samsung.com/T/) | Missing 8855 match | [Generic platform driver](https://github.com/torvalds/linux/commit/09c2360182625d7f78cff6646fce053c438ea2c4) in both later trees. Applied both the binding and driver patch. No ready USB port in the SoC tree. |
| Watchdog v3, 6 October, [binding](https://lore-kernel.gnuweeb.org/linux-samsung-soc/360067785.01791340382096.JavaMail.epsvc@epcpadp2new/) and [driver](https://lore-kernel.gnuweeb.org/linux-samsung-soc/20261006161700.2185432-2-alim.akhtar@samsung.com/T/) | Missing 8855 match | [s3c2410_wdt](https://github.com/torvalds/linux/commit/0e5d11639be8bdfa0b7a5e5ba9104625219a388d) in both later trees. Applied both patches. No watchdog nodes in the SoC tree. |

An [acceptance message for four older clock DT patches](https://lore-kernel.gnuweeb.org/linux-samsung-soc/179482330541.39377.15409353994638408556.b4-ty@b4/)
does not establish what is in the snapshot. Compare the
[actual include](https://kernel.googlesource.com/pub/scm/linux/kernel/git/next/linux-next/+/7fb701e686ca2395cb196a473617499557d0e56c/arch/arm64/boot/dts/exynos/exynos8855.dtsi)
and [clock Makefile](https://kernel.googlesource.com/pub/scm/linux/kernel/git/next/linux-next/+/7fb701e686ca2395cb196a473617499557d0e56c/drivers/clk/samsung/Makefile).
The 19 patches are build inputs. The first display test left the new clock controllers and
their sysregs disabled. The second build uses TOP and PERIS only for the optional watchdog
profile. Both profiles leave USB untouched.

## 2. How to pass our device tree

AYH3 loads a raw arm64 Image out of Android boot v4. Its base device tree is in
`vendor_boot`. Board overlays live in `dtbo`. The loader also combines ramdisks from
`vendor_boot` and `init_boot` ([firmware layout](firmware-AYH3.md), sections 3 and 6).
The [arm64 boot protocol](https://docs.kernel.org/arch/arm64/booting.html) gives the kernel
the physical address of a flattened device tree in register x0. Appending another DTB
to an Image gives no instruction to select it.

* The [Note20 5G port](https://lists.infradead.org/pipermail/linux-arm-kernel/2024-October/970225.html)
  reaches an initramfs shell with simplefb. It recommends
  [uniLoader](https://github.com/ivoszbg/uniLoader), which bundles the Image, DTB and
  ramdisk, and can prepare hardware before entering Linux. On that phone a missing
  DECON trigger can leave a perfectly good framebuffer invisible. The
  [S22+ board](https://github.com/torvalds/linux/blob/v7.4/arch/arm64/boot/dts/exynos/exynos2200-g0s.dts)
  uses a reserved splash buffer linked from `/chosen`. Its panel dimensions differ.
* On the [Tab Active3](https://exynos-linux.github.io/), the
  [build script](https://github.com/exynos-linux/samsung-gtactive3/blob/main/bootchain/build.sh)
  copies each variant's DTB into uniLoader. It can start a small Linux directly or
  chain to U-Boot and EFI with Linux as fallback. The full disk installer is outside
  our two-partition limit.
* No `a56x` or `gts10fe` board was found in the trees above or the
  [uniLoader configurations](https://github.com/ivoszbg/uniLoader/tree/master/configs).
  The [Galaxy A56 Android port](https://github.com/angepacreu12/android_device_samsung_essi)
  uses a stock kernel and extracted DTB and overlays. It shares the chip, but offers
  no upstream board file we could use.

Here the only required job of an intermediate loader is selecting the DTB. For this
one test [board.patch](../mainline/board.patch) does it at raw Image entry. It links
our DTB into aligned read-only data, loads its address into x0 before Linux saves the
boot arguments and reuses the initial identity mapping for the embedded tree. Mapping
a fresh 2 MiB over an existing block in `arch/arm64/kernel/pi/map_range.c` could corrupt
the early mapping. The Image header and secondary entry points stay intact.

This also drops the loader's command line, random seeds, memory fixups and initrd
pointers. PID 1 comes from a small built-in archive. It prints the kernel release,
PID and a counter every second, then requests download mode. The test has no shell,
vendor modules or storage driver. Only `BOOT_A` would need a change.
The existing `INIT_BOOT_A` is ignored. A later loader could copy selected live memory
reservations and initrd bounds after validation. If a method requires writing
`dtbo`, `vendor_boot` or another partition, it is outside this project.

## 3. What the tablet files say

Sources for this section are the [AYH3 source set](kernel-study.md#2-the-sources),
under `exynos/device/mx/mx8855/arch/arm64/boot/dts/`, and the unpacked AYH3 base
DTB and overlay 5. Below, chip filenames are relative to `exynos-base-dts/`.
The board file is `samsung/gts10fe/s5e8855-gts10fe_common.dtsi`.

### Memory and the display

`s5e8855.dts` declares just 2 GiB starting at `0x80000000`. The static initrd values
are `0x84000000` and `0x85ffffff`. They cannot describe the complete runtime layout
of the 8 GB tablet. Samsung's driver saw 7.3 GB available on the earlier probe
([boot probe](boot-probe.md), section 7). The high reservations below are further
evidence of a different runtime map.

| Static evidence | Treatment in [gts10fe.dts](../mainline/gts10fe.dts) |
|---|---|
| `s5e8855-rmem.dtsi` puts ECT at `0x90000000` (size `0x9d000`). `s5e8855-dma-heap.dtsi` fixes the secure camera pool at `0x96000000` (64 MiB). | Reserve the first 512 MiB, keeping a linear mapping for the kernel. This also covers the static ramdisk area. |
| No fixed allocation found in `[0xa0000000, 0xb0000000)`. Some areas such as memlog and backtrace have allocation ranges instead of addresses. | This 256 MiB is the only initial allocation window. The corresponding vendor drivers are absent. **The window is an inference.** |
| Secure log at `0xc3000000`, Custos at `0xc4000000`, S2MPU at `0xc5000000`, guest firmware at `0xc8000000`, TEE at `0xed310000`, GNSS at `0xee000000`, debug buffers above the picture. | Mark everything from `0xb0000000` to 4 GiB `no-map`, in three separate reservations. Linux 7.4 uses only the first range of each static reserved node. |
| Modem at `0x880000000` and `0x88d100000`, CP translation tables at `0x89f900000`, platform and event logs from `0x8ad000000`, DNC firmware at `0x8bdc00000`. | Omit all high memory. Never infer a continuous 8 GB bank. |

Before a trial, compare a sanitized live memory map from Samsung Linux against the
candidate. Check all memory banks, the FDT reserve map, fixed and bootloader-added
`/reserved-memory` entries, the loaded kernel span, initrd bounds and secure holes.
Confirm the image is in mapped RAM and the proposed allocation window is free of
firmware users. If any of these are unknown or conflict, revise the tree or preserve
the live reservations first. The static files cannot settle that question.

The board declares `video-rmem` at `0xf6200000`, size `0xca8000`, DECON video mode,
identity IOMMU mapping, DSIM window 0. Overlay 5 agrees. The Samsung kernel released
this area at the first mode change ([boot probe](boot-probe.md), section 9).
1440 × 2304 × 4 equals exactly 13,271,040 bytes. We infer packed rows of 5,760 bytes.
The channel order and alpha are **unconfirmed**. We use `a8r8g8b8` as on the S22+
because simplefb sets opaque alpha. Text can look right even with red and blue
reversed. The [simple framebuffer binding](https://github.com/torvalds/linux/blob/v7.4/Documentation/devicetree/bindings/display/simple-framebuffer.yaml)
lets `/chosen/framebuffer` refer to the reservation by phandle. No display clock,
panel power, mode change or refresh trigger is programmed here.

### The live map, read on the tablet (2026-12-29)

Read from the running Samsung kernel after the candidate was built (`/proc/iomem`, the memory and
`/reserved-memory` nodes of the live device tree, the initrd bounds in `/chosen`); nothing was written.

- The low bank is `0x80000000` to `0xb7dfffff` (894 MiB), then banks at `0xc0400000`, `0xc2900000` and
  `0xe0100000`, and 6 GiB from `0x880000000`.
- The loader put the kernel at `0x80050000` and the ramdisk at `0x85100000` to `0x88ec9c34`, not at the
  static `0x84000000`: both inside the candidate's first 512 MiB.
- `[0xa0000000, 0xb0000000)`, the candidate's only allocation window, is ordinary RAM. The one reservation
  seen in it (`0xa0000000`, 492 KiB) matches no node with a fixed address: it is one of the areas Samsung's
  kernel places by itself, which a kernel without those drivers does not make.
- `video-rmem` is at `0xf6200000` to `0xf6ea7fff`, as the static files say.

So the memory window holds against the live map. Colours, refresh, timer, watchdog and whether the loader
takes the image are still untried.

### Boot essentials and logs

* `s5e8855-cpu.dtsi` and the upstream tree agree on PSCI over SMC. The upstream
  tree gives four A520 and four A720 cores. Use one at first. The GIC distributor
  at `0x10200000`, redistributors at `0x10240000` and timer PPIs 13, 14, 11, 10 agree.
  Samsung specifies 25.6 MHz and `use-clocksource-only` alongside its MCT.
  Upstream relies on the architectural timer for events too. Check timer progress on hardware.
* `s5e8855-usb.dtsi` gives DWC3 at `0x13200000`, size `0x10000`, SPI 436
  (`include/dt-bindings/interrupt-controller/s5e8855.h` in the SoC tree), OTG and
  a USB2 PHY with registers at `0x130d0000`, `0x130e0000`, `0x130f0000`. It needs
  PMU control, USB power, clocks and role switching. The new binding uses one flat
  controller node with ref and bus clocks. Do not copy Samsung's nested glue node.
* Samsung enables the watchdog at `0x10050000` and disables the second at
  `0x10060000`. The first has an 80 s timeout property. The bootloader's remaining
  interval is unknown. The optional profile in section 5 uses the upstream
  driver with the first cluster, PMU and its two clocks.
* `s5e8855-debug.dtsi` enables `last_kmsg`. Samsung's Debug Snapshot (DSS) header
  occupies 64 KiB at `0xfd000000` and the kernel ring 2 MiB at `0xfd010000`.
  [Earlier warm reboots](boot-probe.md) preserved logs. In
  `exynos/soc-series/s-android15/drivers/soc/samsung/exynos/debug/`,
  `debug-snapshot-local.h` sets the last kernel buffer pointer at header offset
  `0x200`. In `debug-snapshot.c`, `dbg_snapshot_fixmap` clears the ring if that
  pointer is invalid. The reader copies the two halves around the saved cursor.
  This is shared state with Samsung's next boot.
* **No demonstrated mainline log channel yet.** Samsung has `CONFIG_PSTORE_RAM=y`
  but neither the base nor the board provides a common `ramoops` region. A
  [ramoops](https://docs.kernel.org/admin-guide/ramoops.html) record in the DSS ring
  would have the wrong format and risk destroying useful evidence. Leave DSS alone.
  The live map makes `[0xa0000000, 0xb0000000)` Samsung allocator RAM with a
  dynamic allocation at its start. RAM hidden from 7.4 above that window is
  either available to Samsung, owned by a named reservation, or absent from the
  live map. The packet of boot-load reservations below the allocator window
  includes the loader's initrd, payload and the camera and ECT areas. A hole in
  either map alone gives no common ownership or evidence of retention across
  download mode and a second flash. The local Samsung build has `CONFIG_DEVMEM`
  off. There is no agreed RAM region and reader for a `ramoops` experiment, so
  film the framebuffer with the last lines and the host's USB product transitions.
  Treat `/proc/last_kmsg` as Samsung's or the loader's evidence until a distinct
  mainline marker is recovered.

## 4. What each component still needs

This is a source comparison with [the working Samsung system](hardware.md), not a
hardware test. "Vendor only" means that the tablet-specific path was found only in
Samsung's sources. I checked 7.4 driver matches, the next files in section 1 and
[the Samsung list](https://lore-kernel.gnuweeb.org/linux-samsung-soc/?q=s%3Aexynos8855).
A similar driver for another chip is only a starting point.

| Component | Available upstream or proposed | Missing on this board |
|---|---|---|
| Screen | `drivers/video/fbdev/simplefb.c` and fbcon, also simpledrm | Vendor only for DPU, DSIM, DSC, BOE HX83102J or CSOT panel, backlight and wake. A logo buffer cannot set modes. |
| GPU | DRM and amdgpu infrastructure | Xclipse 540 (ARIEL) uses Samsung's `sgpu`, firmware and power control. The [Mesa work](gpu-study.md) depends on that interface. |
| Internal storage | [Exynos UFS host](https://github.com/torvalds/linux/blob/v7.4/drivers/ufs/host/ufs-exynos.c) for other variants, HSI clocks proposed | No 8855 match. HCI at `0x17100000`, PHY, UniPro, power and protector setup remain vendor only. |
| USB | DWC3 core in 7.4, 8855 platform match in next, clocks proposed | PHY, repeater, USB power domain and Type-C role on this board. See below. |
| Wi-Fi and Bluetooth | cfg80211 and HCI frameworks | Vendor SCSC shared memory, firmware startup, `scsc_wlan` and `scsc_bt`. |
| Audio | ALSA and ASoC | ABOX firmware, routing, codec and TAS25xx speaker setup need the vendor stack. |
| Video decode | [s5p-mfc](https://github.com/torvalds/linux/blob/v7.4/drivers/media/platform/samsung/s5p-mfc/s5p_mfc.c) supports older IP | Samsung's `exynos-mfc` and core, firmware, buffers and clocks for 8855 are missing. |
| Touch and pen | Linux input, other Wacom devices | Overlay 5 lists `himax,hxcommon`, `nvt_ts_spi` and `wacom,wez01`. Vendor drivers handle panel variant, firmware and display sleep notifications. |
| Battery and charge | Power supply framework | SM5714 gauge and charger, SM5440 direct charge, temperature limits and `sec-battery` policy remain vendor only. |
| Sensors | IIO | Samsung CHUB (`exynos-nanohub`), mailbox, firmware and sensor protocol. |
| Modem | Networking and WWAN frameworks | CPIF, shared RAM, translation, firmware startup and userspace radio stack. Leave it off. |

### USB2 path to an ACM console

The DWC3 patch supports a flat controller node with `ref` and `bus` clocks and the
IRQ shown in section 3. The clock series supplies the USB CMU, with a 19.2 MHz link
reference option. The board limits the port to high speed and routes its eUSB2 PHY
through a TI TUSB2E11 repeater in overlay 5. The same overlay family uses NXP
PTN3222 on early variants. AYH3 describes the USB power domain, three rails and
the S2MF301 for connector state. Its eUSB driver sets PMU isolation, initializes
the separate link wrapper and PHY, and calls the board repeater path. See
`s5e8855-usb.dtsi:61–72,97–155`, the board include `:1041–1063`, overlay 5
`:1932–1973` and `drivers/phy/samsung/phy-exynos-usbdrd-eusb.c:1576–1606` in AYH3.

The closest upstream PHY start is Exynos2200's eUSB2 initialization in 7.4.
Confirm register layout, reference rate, reset/isolation order and which block
owns link setup before sharing it with 8855. Exynos850 has an ordinary USB2 DRD
PHY. GS101 and Exynos2200 also have separate SuperSpeed-capable DRD paths. Those
are references for splitting PHY, PMU, supplies and the controller. 7.4 has a
PTN3222 driver. I found no TUSB2E11 or S2MF301 Type-C match in 7.4. The overlay for
this unit therefore still needs the TI repeater and its GPIO, I²C and regulator
dependencies, plus a verified device role. Sources include the
[DWC3 match](https://github.com/torvalds/linux/commit/09c2360182625d7f78cff6646fce053c438ea2c4),
[Exynos2200 eUSB2 PHY](https://github.com/torvalds/linux/blob/v7.4/drivers/phy/phy-snps-eusb2.c),
[Exynos DRD PHYs](https://github.com/torvalds/linux/blob/v7.4/drivers/phy/samsung/phy-exynos5-usbdrd.c)
and [PTN3222 driver](https://github.com/torvalds/linux/blob/v7.4/drivers/phy/phy-nxp-ptn3222.c).

Allow **5–8 sessions** to reach high-speed enumeration and an ACM console. Spend
one or two on mapping the clock/power and register sequence, two or three on the
PHY and repeater and two or three on device role, gadget and repeated enumeration.
This estimate assumes timed recovery has passed and a fixed device role can be
tested with a known cable and host. Full role and charging integration is further work.

## 5. Build and evidence

Use an x86-64 Linux host with Podman, Git, curl, tar with xz, Python 3, coreutils,
ionice and `fdtget` from dtc. Supply the complete local AYH3 `boot.img` and AOSP clang r510928 as for the
[Samsung build](kernel-study.md#3-how-to-build-it). Set `S10FE_KERNEL_CLANG` to the
compiler directory containing `bin/` if needed. From the repository root run

```sh
nice -n 19 ionice -c3 mainline/build.sh "$HOME/scratch/work/s10fe-firmware-AYH3/ap/boot.img"
```

That builds the short profile with a return at tick 40. With the short profile
verified, build the longer profile with `S10FE_MAINLINE_WATCHDOG=1` before the
same command. It asks for return at tick 95. `S10FE_MAINLINE_RETURN_S` overrides
the count up to 55 or 120 respectively. A failed watchdog open or timeout check
in the longer profile caps its count at 55. A keepalive error requests return
as soon as it occurs. Tick zero is printed as soon as PID 1 starts, after time
already spent in firmware and kernel boot.

[build.sh](../mainline/build.sh) reuses the kernel container and builds it from
`kernel/Containerfile` if missing. It checks the kernel archive on every use.
[series.py](../mainline/series.py) fetches public mail threads, orders their diffs,
checks a fixed SHA-256 per set and stops on a mismatch or failed application.
[compile.sh](../mainline/compile.sh) runs offline in Podman with up to four jobs.
It checks each requested setting after `allnoconfig`, builds PID 1 with Linux's
nolibc, and uses [s10fe_img.py](../tools/README.md) for the cpio. It builds the
DTB before the Image. [check.py](../mainline/check.py) compares both embedded files
at the linked addresses and checks DTB placement, the DT register and clock
properties, the Image span against the observed initrd start, and the final BOOT_A
image through the shared image checker.

Each run prints a new directory under `~/scratch/work/s10fe-mainline-2/`. In it,
`sha256sum -c SHA256SUMS` checks the three outputs. The Android v4 image is 64 MiB
with an internal cpio, zero external ramdisk bytes and no signature or AVB footer.
The board compatible and the small DT extension for the normal boot field are
local. The build runs dtc and property checks. Schema validation remains open.

### Where the restart goes

The AYH3 chain is visible in the following source files.

| Step | Evidence |
|---|---|
| PMU base `0x11860000`. `INFORM2` is `+0xb8`, `INFORM3` is `+0xbc`. | `exynos/soc-series/s-android15/arch/arm64/boot/dts/exynos/s5e8855.dts:301–304`. Board overlay `gts10fe_eur_open_w00_r05.dtso:621–628`. |
| `sec_reboot` sets bits 23:16 of `INFORM2` to `0x4e` with a masked update and writes `0x12345601` to `INFORM3` for `download`. Its priority is 130. | `exynos/device/mx/mx8855/drivers/samsung/sec_reboot.c:76–93,231–241,295–323,428–430,447–449,458–473,491–495`. |
| PSCI at priority 129 calls `SYSTEM_RESET`, or `SYSTEM_RESET2` for supported warm/soft modes. The static DT uses SMC. | `kernel-6.6/drivers/firmware/psci/psci.c:320–341,640`, `s5e8855-cpu.dtsi:226–228`. `kernel-6.6/arch/arm64/kernel/process.c:128–148` enters the restart handlers. |
| If reached, Exynos at priority 128 asks ACPM to reboot when registered, clears the low three bits of the command register `+0x190` for `download` and writes `0x2` at `+0x3c00`. | `exynos/soc-series/s-android15/drivers/power/reset/exynos/exynos-reboot.c:171–177,179–215,226–229`, `s5e8855.dts:471–481`. |

7.4 uses `RESTART2` with the string `download` through the same syscall helper as
the Samsung probe. `syscon-reboot-mode` writes the
normal boot field and the download word through the PMU map during restart
preparation, then reports the download word read back. PSCI tries its normal
reset first. The standard `syscon-reboot` node uses priority 128 for the PMU
software trigger if PSCI returns. That fallback omits the vendor ACPM call and
the command-register update. Whether Samsung's running kernel ever reaches
that fallback or the firmware's internal reset sequence cannot be established
from these Linux sources.

An earlier marker could be written after mapping PMU device registers during
boot or by an intermediate loader before Linux. We found no evidence that the
bootloader preserves and honors `INFORM3` on a cluster watchdog reset. Writing
an unverified marker at raw Image entry could itself prevent boot and would
change the destination of every subsequent reset if retained. Neither profile
pre-arms it. A hang before PID 1 still calls for the hardware recovery route.

In the longer profile the watchdog matches cluster 0, SPI 766, PERIS WDT0 PCLK
and the 25.6 MHz source. The AYH3 timer uses that rate (`s5e8855.dts:444–455`,
`include/dt-bindings/interrupt-controller/s5e8855.h:501`,
`drivers/soc/samsung/exynos/cal-if/s5e8855/cmucal/cmucal-node.c:4281`). The upstream
driver starts the timer at probe and the watchdog core services it for up to 30 s
before userspace opens the device. PID 1 then feeds it each tick. The driver
stops it on orderly shutdown. These behaviors follow the source. Safe access
to the clocks and watchdog on the tablet remains to be demonstrated.

**Separate system test on the laptop.** In a temporary Debian container I ran QEMU
10.0.13 on a copy of the raw Image. I changed only GICD and GICR bases in its
embedded DTB to the virt machine's `0x08000000` and `0x080a0000`. Four bytes
differed in the whole file. The first run without virtualization stopped at the
PSCI SMC call. With EL2 enabled, the same test copy booted with this command

```sh
qemu-system-aarch64 -nodefaults -display none -monitor stdio \
    -machine virt,gic-version=3,virtualization=on -accel tcg -cpu cortex-a72 \
    -smp 1 -m 3072 -nic none \
    -device loader,file=Image.virt,addr=0x80000000,cpu-num=0,force-raw=on
```

The test loader enters the raw kernel directly. The guest log reported all four
reservations, 222,608 KiB available, fb0, a 90 × 72 console and execution of
`/init`. I read the emulated framebuffer with the monitor's
`pmemsave 0xf6200000 0xca8000 first.raw` and again three seconds later under a
different name. Comparing pixel cells with the kernel's 16 × 32 Terminus font
gave ticks 0–1 and 0–4 respectively. This tests early tree selection, Linux,
the built-in archive and writes to RAM. It cannot test Samsung's loader, real
memory ownership, timer wiring, watchdog or whether the panel scans those bytes.
The modified test copy is for QEMU only.

**Timed return test on the laptop.** Both profiles built from fresh Linux sources
and passed the packing and DT checks. In QEMU 11.1.4, test copies moved the GIC
to the virt addresses and used reserved guest RAM to model the PMU registers.
The longer test used guest RAM, a virtual IRQ and fixed clocks for the watchdog.
With accelerated guest time, the framebuffer showed the return request at tick
40 and tick 95. With the watchdog masked out of the longer test copy, it reported
the missing watchdog and returned at tick 55. Each run produced a `guest-reset`
event. A RAM read after the guest stopped showed the masked `INFORM2` update and
the value `0x12345601` in simulated `INFORM3`. These runs exercise the userspace
deadline, the Linux register handoff and PSCI. Real clock gates, watchdog expiry
and the Samsung firmware's handling of the reset remain to be tested on hardware.

## 6. Hardware trial and recovery

### Check the Samsung path first

Use the running Samsung Sinopia rescue link. As root in the existing tablet shell,
read only these live DT properties. The big-endian bytes should be `00 00 00 b8`,
`00 00 00 bc`, `00 00 3c 00`, `00 00 00 02` and `00 00 01 90` in order. Match
the two `samsung,syscon-phandle` values to the PMU phandle and check the PMU `reg`
starts with `00 00 00 00 11 86 00 00`.

```sh
dt=/sys/firmware/devicetree/base
for property in sec-reboot/magic-inform sec-reboot/panic-inform \
    exynos-reboot/reboot-offset exynos-reboot/reboot-trigger exynos-reboot/reboot-cmd-offset \
    sec-reboot/samsung,syscon-phandle exynos-reboot/samsung,syscon-phandle \
    system-controller@11860000/phandle system-controller@11860000/reg; do
    printf '%s\n' "$property"
    od -An -tx1 "$dt/$property" || break
done
```

After saving any work on the tablet, ask the existing rescue `desktop leave download`
to take it to download mode. With the Samsung BOOT_A still installed, require the
host product `SAMSUNG USB`. Reboot to the same kernel and look for the matching
`sec_reboot` line with `download` and `sec_set_reboot_magic` in `/proc/last_kmsg`.
The latter can show the `0x4e` byte if the previous log survives. Compare `INFORM3`
with the `download` branch and enum in the source table. Stock software gives
the observed end-to-end result and the register addresses, with no established
read-only interface that captures the `INFORM3` write itself at reset. An ordinary
register read after boot would not show what was consumed by the loader. No kernel
module is needed for this preflight.

### Run the short profile first

1. Compare the live memory reservations in section 3 and verify `SHA256SUMS` for the
   candidate. Keep a verified copy of the running Samsung `BOOT_A` ready for the
   same `INIT_BOOT_A`. Have an operator at the tablet for the first run, with the
   [physical recovery keys](boot-probe.md#4-how-to-go-back) available.
2. With separate approval for the hardware trial, run
   `tools/flash.sh BOOT_A "$candidate" "$trial_log" download` on the laptop, using
   a new log path. It requires the real download product before flashing and a new
   USB enumeration of that product after the test. Film the screen from boot.
3. Expect the increasing count, the configured return tick, the download request
   and, if the panel displays it in time, a PMU readback of `0x12345601`. A new
   `SAMSUNG USB` enumeration is the success condition for return. Restore with
   `tools/flash.sh BOOT_A "$known_good" "$restore_log" probe`. Confirm the Samsung
   kernel and the installed Sinopia system are back. This only changes `BOOT_A`.
4. The loader can expose `SEC_UPLOAD` during the initial boot. Stop on a memory
   mismatch, no advancing count, an error in the readback or a reset that brings
   back `SEC_UPLOAD` instead of `SAMSUNG USB`. Allow up to 150 s after flash for
   the script to report return. If the genuine product does not show up, use
   the physical route to enter it. Restore the known working BOOT_A. Do not retry a
   failed image unattended. Restoring `INIT_BOOT_A` alone cannot undo a test kernel.
5. After a successful short run and restoration, repeat under supervision with the
   longer profile. Require the watchdog open line and an increasing count past tick
   79 before expecting return at tick 95. A message using the short deadline,
   a failed ping, or an earlier reset fails the watchdog trial. Restore the working
   BOOT_A after the test.

| Observation | Conclusion |
|---|---|
| `Sinopia mainline \| Linux 7.4.0 \| PID 1 \| tick` with increasing numbers | Kernel, display handover, init and timer all progressed. A photograph of two successive values is useful evidence. |
| Kernel text or a panic, no advancing numbers | Capture the last lines. Kernel entry and at least one display write succeeded. |
| Original logo or black screen | Inconclusive. A working kernel with stopped scanout looks like a failed entry. |
| Repeated resets | Stop the trial and restore the working kernel. The interval is a clue only. Neither watchdog nor panic is proved by timing alone. |

### The first trial (2026-12-29)

With the operator at the tablet, the candidate (`boot.img`, SHA-256 `47ccd720…def4bc0`)
was written to `BOOT_A` with `tools/flash.sh`, and Samsung's kernel was written back 12 minutes later.

- **It starts.** A film of the screen shows the kernel's messages (`simple-framebuffer`: "framebuffer at
  0xf6200000", "format=a8r8g8b8, mode=1440x2304x32", "fb0: simplefb registered", a 90 × 72 console,
  "Run /init as init process") and then `Sinopia mainline | Linux 7.4.0 | PID 1 | tick` going from 9 to
  19 in eleven seconds. So the loader takes an unsigned Image with our device tree linked in, the panel
  shows what is written into the loader's picture with no trigger of ours, PID 1 runs from the built-in
  archive and the architectural timer delivers events. The text is light on dark and sharp; the order of
  red and blue is still not told apart by it.
- **It is reset every 79 seconds.** The laptop saw the tablet's USB device come back seven times, 79 s
  apart: the loader leaves its own USB function up at every start (product name `SEC_UPLOAD`, the same
  vendor and product numbers as download mode, which `heimdall detect` takes for download mode) and
  nothing in this kernel touches USB. The interval fits the 80 s of the watchdog that the loader starts
  and this kernel never feeds; the watchdog itself is not proved by timing alone.
- **The way back needs hands.** Volume down and power for over 7 seconds, then both volume keys with the
  cable in. Real download mode shows the product name `SAMSUNG USB`: a loop on the laptop waited for that
  name and then wrote the kernel back. Afterwards `BOOT_A` read back identical to the image in use before
  the trial, 356 modules loaded, battery 81%, 24.6 °C.

The second profile in section 5 is the first candidate that takes over that watchdog.

Estimates below count assisted work sessions for the next observable milestone in
each row. They assume a working recovery path and available firmware. Some drivers
may require information that is unavailable. These are engineering estimates,
not a forecast of feature parity.

| Order | Work | Evidence of success on the tablet | Sessions |
|---|---|---|---:|
| 1 | Verify live map, loader placement and display mode from Samsung Linux | Boot report accounts for every reserved area and confirms the free window | 1–2 |
| 2 | One short display trial and return to Samsung | Counter advances, then the usual probe returns after restoration | 1–3 |
| 3 | Establish retained diagnostics, especially if the logo is static | A unique marker from the last trial appears after a warm reboot | 2–5 |
| 4 | Validate the short return, then PMU, clock domains and watchdog | Counter passes the measured reset interval and the cable returns to download mode | 2–4 |
| 5 | USB2 PHY, board repeater, device role and ACM | High-speed USB enumeration and a terminal over the cable | 5–8 |
| 6 | Thermal readings, battery status and input buses, then microSD | Temperature and charge visible, key events and read-only card listing | 6–15 |
| 7 | Proper modesetting, backlight, touch and pen | Screen off and on, strokes follow the pen, software-rendered desktop | 10–25 |
| 8 | UFS read-only identification and separate Wi-Fi, Bluetooth, audio and sensor work | Correct disk capacity without writes, then radio, audio and motion tests | 5–15 per subsystem |
| 9 | GPU, video and modem feasibility separately | A rendered frame, a decoded frame or an identified modem endpoint | 5–10 each to decide whether to continue |

Keep all trials short until thermal and charge supervision work. The Samsung
track remains the way to use the tablet throughout.

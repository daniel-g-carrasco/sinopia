# Sinopia

Native Linux on the **Samsung Galaxy Tab S10 FE 5G** (SM-X526B, codename `gts10fe`, Exynos 1580): GNOME drawn by
the tablet's own GPU, touch and S Pen, containers and Flatpak, installed on the internal storage as an immutable system.

A *sinopia* is the reddish underdrawing a painter traces on the wall before the fresco. That is what this is: the
drawing underneath, on a tablet made for a pen.

> **Status: experimental.** This is ongoing research on a single tablet, not a system you can install. There are no
> ready-made images. Unlocking wiped the tablet. The [first unofficial flash](docs/first-flash.md#7-outcome-2026-12-28)
> tripped Knox permanently.
> If you repeat these steps, you do so at your own risk.

Feature table last updated on the evening of 2026-12-30.

## At a glance

| | |
|---|---|
| Tablet | Samsung Galaxy Tab S10 FE 5G, SM-X526B, 8 GB RAM, 128 GB |
| SoC | Exynos 1580 (`s5e8855`), 8 arm64 cores |
| GPU | Xclipse 540 (AMD architecture, codename "ARIEL") |
| Stock firmware | Android 15, One UI 7, build `X526BXXS4AYH3` |
| Kernel | Samsung's 6.6, rebuilt from the public sources with the missing options turned on and moved up to 6.6.165 |
| Modules | 282 vendor modules, four patched (`exynos-drm.ko`, `scsc_bt.ko`, `exynos_mfc.ko`, `sec-battery.ko`) |
| System | openSUSE MicroOS (Tumbleweed) with GNOME 51, built for the tablet (`docs/image.md`); before that, openSUSE Leap 16.1, Debian 13 and Alpine Linux |
| Where the system lives | internal storage since 2026-12-29: `userdata` as Btrfs with snapshots, in place of Android's data. A microSD card holds the rescue system |
| How it is flashed | Heimdall from Linux, `boot` and `init_boot` only |

Kernel, drivers and fixes do not depend on the distribution: they ran on three before this one.

## Where things are

![Front view with the four edges unfolded, back view, and the tablet turned the four ways, with cameras, light sensors, microphones, speakers, keys, ports and antennas marked](docs/images/device-map.svg)

The places come from the device layout in Samsung's user guide. The **two light sensors**, both in the bezel, are
drawn where the tablet's own driver says they are (`/sys/class/sensors/light_sensor/light_circle`): one 11 mm to the
right of the front camera, one on the short side, 3 mm from the screen. Accelerometer, gyroscope, compass, cover
and grip sensors are somewhere inside; nothing we have read says where
([details](docs/hardware.md#41-sensors-rotation-and-light-reach-gnome)).

## What works

Legend:

| Status | Meaning |
|---|---|
| ✅ Works | tested on the tablet |
| ⚠️ Partial | works with limits, described in the note |
| ❌ Broken | the kernel sees the component, but Linux cannot use it yet |
| ❔ Untested | what is needed is there, or seems to be, but nobody has tried it |
| ➖ Absent | the tablet does not have it |

"Tested" means actually tested, by a command or by the eyes of whoever was holding the tablet. Entries inferred
from logs or from the spec sheet say so in the note.

### Boot and system

| Feature | Status | Notes |
|---|---|---|
| Flashing from Linux (Heimdall) | ✅ | `tools/flash.sh`: download mode, write, reboot, without touching a key |
| Kernel rebuilt from Samsung's sources | ✅ | identical to stock as far as modules are concerned; adds namespaces, SysV IPC, `btrfs` |
| Stock modules | ✅ | 356 loaded (Android common ones and vendor ones), no errors |
| systemd as PID 1 | ✅ | Debian 13 and openSUSE Leap 16.1 |
| Android on the same kernel | ⚠️ | booted with it, up to the setup screen and for the Wi-Fi comparison, until `userdata` was given to Linux on 2026-12-29 |
| Switching between Linux and Android | ➖ | Android is no longer installed; getting it back is a full stock flash with a wipe |
| System on internal storage | ✅ | starts by itself, 32 s to the desktop (`docs/image.md`, section 7) |
| Immutable system | ✅ | MicroOS on Btrfs, with a read-only root and tested rollback ([installation notes](docs/image.md#7-installed-on-internal-storage-2026-12-29)) |
| Text console on the screen | ❌ | `VT` and `FB` are missing: turning them on gets 4 modules rejected |
| Mainline kernel | ⚠️ | a second track, not for use: Linux 7.4 with a device tree of ours starts, writes its messages on the screen and runs a counter, until the loader's watchdog resets it after 79 s. No USB, storage, touch or anything else yet (`docs/mainline-study.md`) |

### Display and graphics

| Feature | Status | Notes |
|---|---|---|
| 10.9" 1440×2304 panel | ✅ | at 60 and 90 Hz |
| GPU, Vulkan | ✅ | Vulkan 1.4 with [`radv-xclipse`](https://github.com/JimVulkan/radv-xclipse), built here |
| GPU, OpenGL | ✅ | OpenGL 4.6 and OpenGL ES 3.2 with Zink on top of Vulkan |
| GNOME on Wayland with the GPU | ✅ | needs the patched `exynos-drm.ko` (`docs/gpu-study.md`); 85 to 89 frames a second on the 90 Hz panel once the compositor is kept on the fast cores (`session/`) |
| Fractional scaling | ✅ | set to 1.5 |
| Brightness | ✅ | from GNOME too |
| Automatic brightness | ⚠️ | GNOME receives one reading from the two bezel sensors. Covering both dropped it to 0.4 lux. A 90 s recording captured a panel change from 92 to 300. Guided timing and tuning are open. [Measurements](docs/desktop-feel.md#what-the-four-readings-establish) |
| Screen off, on and unlock | ⚠️ | The power key locks and wakes GNOME. Touch and pen return about 0.3 s after the screen (`input/`). Four screen-on to unlock intervals took 6.6–8.4 s, including human input. Frame timing is still open. No long press or double tap to wake. [Trials](docs/desktop-feel.md#unlock-comparisons) |
| Rotation | ⚠️ | the screen follows the tablet, after it has been held the new way for 0.7 s; the turn itself is not animated (GNOME); the direction is right on all four sides (tested 2026-12-29) |
| wlroots compositors (sway) with the GPU | ❌ | they only start with software rendering |
| Video decoding (MFC) | ⚠️ | with seven patches to Samsung's driver GStreamer decodes H.264, HEVC and VP9 in hardware, up to 4K at 60 frames per second, with seeking, and a player (`playbin3`) picks the hardware by itself. The chip has no AV1. On the screen through OpenGL, as players do, 4K at 60 shows every frame; GNOME's video player uses the hardware too. The compositor itself does not take video frames yet. FFmpeg works with VP9 (Leap's build has no wrapper for H.264 and HEVC); 10 bit and the encoders are not tried |
| GNOME Web | ⚠️ | The legacy MFC node decoded H.264 720p on Sinopia. The earlier Leap trials also covered HEVC and VP9. The WebKitGTK workarounds and YouTube failures are tracked in the [browser study](docs/browser-video-study.md). |
| Firefox and ungoogled Chromium | ⚠️ | Both trial Flatpaks decoded H.264 in hardware on the tablet with the R09 stateful MFC module and xclipse graphics extensions. The owner checked the picture in both. The image still needs the tested configuration. Other codecs, seeking and adaptive streams remain open. [Trials](docs/video-trials.md) |
| Video out from the USB-C port | ➖ | USB 2.0 without video output, per Samsung's spec sheet |

### Input

| Feature | Status | Notes |
|---|---|---|
| Touch | ⚠️ | multi-touch. Under a paper-feel screen protector some touches are missed, three-finger gestures above all; the controller's high-sensitivity mode is being tried (`docs/todo.md`) |
| S Pen | ✅ | handwriting in Xournal++ |
| Palm rejection | ✅ | with two libinput rules (`input/`); tested under sway, not yet under GNOME |
| Power and volume keys | ✅ | |
| On-screen keyboard | ✅ | GNOME's own comes up on a text field and types well (tested 2026-12-29) |
| Book Cover Keyboard (pogo pins) | ❔ | the driver is there |
| Cover (hall) sensor | ❔ | the kernel reads it; nothing acts on it |

### Network and radios

| Feature | Status | Notes |
|---|---|---|
| Wi-Fi, 2.4 GHz | ✅ | with NetworkManager |
| Wi-Fi, 5 GHz | ❌ | under Android it depends on the modem having started ([tests](docs/hardware.md#410-wi-fi-the-country-and-a-5-ghz-band-that-hears-nothing)); starting the modem alone under Linux was not enough ([trials](docs/modem-study.md)) |
| Network over the USB cable | ✅ | the tablet shows up as a network card: SSH from the computer |
| Bluetooth | ⚠️ | powers on under BlueZ with a patched driver (`bluetooth/`); a headset pairs and connects |
| 5G/LTE modem, SIM, eSIM | ❌ | The modem reaches ONLINE briefly. Service, SIM and 5 GHz Wi-Fi remain unavailable. In the confined Android root, secure-world trial step 4a reached Ready. At step 4b, the VaultKeeper native service timed out. [Android trials](docs/android-trials.md) |
| GPS | ❌ | goes through the modem |
| NFC | ➖ | absent, per Samsung's spec sheet |

### Audio

| Feature | Status | Notes |
|---|---|---|
| Speakers | ⚠️ | one PipeWire sink, "Speakers" (`audio/`); the DSP's effects are set as on Android and an equaliser chosen by ear stands in for the rest of Android's tuning; full volume to be tried again |
| Microphones | ⚠️ | one PipeWire source, "Microphones" (`audio/`): both microphones record, with a gain and a limiter set on one recording of a voice; no noise suppression or echo cancelling |
| USB-C headphones | ❔ | the tablet has no 3.5 mm jack |
| Bluetooth audio | ⚠️ | music to a headset plays well (A2DP, AAC); a headset's microphone and calls (HFP) do not work: the voice link is refused |

### Cameras

| Feature | Status | Notes |
|---|---|---|
| Rear, 13 MP | ⚠️ | The confined stock service captured YUV at 1280×720 and at 4128×3096. A full-size R17 still followed exposure and focus convergence. About 60 s from cold, with heavy noise seen in dim light. The service JPEG trial failed. The HAL advertised no RAW, and camera apps have no integration. [Trials](docs/camera-trials.md) |
| Front, 12 MP | ⚠️ | The confined stock service produced a real 1280×720 YUV image in 63 s from cold with R17. Camera apps have no integration. [Trials](docs/camera-trials.md) |

### Sensors

| Feature | Status | Notes |
|---|---|---|
| Accelerometer | ✅ | read through `sensors/sinopia-sensors`, which offers it to GNOME |
| Ambient light | ✅ | Two bezel sensors provide one value to GNOME through `sensors/sinopia-sensors`. |
| Gyroscope | ❔ | detected by the sensor hub; nothing reads it |
| Compass | ❔ | same |
| Fingerprint reader | ❌ | Goodix, works through the secure world (TrustZone) |
| Barometer | ➖ | absent per the spec sheets |
| Vibration | ➖ | the kernel sees none |

### Power

| Feature | Status | Notes |
|---|---|---|
| Battery level and state | ✅ | read by the kernel and by UPower |
| Charging | ✅ | from the USB cable; fast charging untested. A charge limit of 80% is switched on and off through UPower, which GNOME's settings use (`power/` and a patch to Samsung's battery driver); the switch itself not yet seen on the screen |
| CPU frequency scaling | ✅ | handled by the kernel (`energy_aware`) |
| Temperatures | ✅ | 15 zones read |
| Suspend | ⚠️ | what refused it is fixed (the audio DSP stayed powered) and the kernel's suspend tests pass at every level; a real suspend and waking from it are not tried yet, and GNOME is still told not to suspend |

### Storage and USB

| Feature | Status | Notes |
|---|---|---|
| microSD card | ✅ | the rescue system boots from it |
| Internal storage | ⚠️ | Linux uses `userdata` for the system and reads firmware from `super` |
| USB device mode | ✅ | network and serial |
| USB host mode (drives, keyboards) | ❔ | the drivers are there |

### Software

| Feature | Status | Notes |
|---|---|---|
| Flatpak, as a user | ⚠️ | installs and runs; windowed applications untested |
| Podman and Distrobox, as a user | ✅ | |
| Podman as root | ⚠️ | only with `--cgroups=disabled` |
| Virtual machines (KVM) | ⚠️ | with one virtual CPU only; with two the tablet crashes |
| Android apps inside Linux | ❔ | binder is there; Waydroid untested |
| nftables, per-group process and CPU limits | ❌ | turning them on gets the vendor modules rejected |

## How it is put together

1. **Kernel.** Samsung's public sources for this build, recompiled, give back the stock kernel. A tool
   (`kernel/kmi.py`) compares symbols and tells which options can be turned on without the vendor modules being
   rejected. The initial test kept the stock modules and could still boot Android. `docs/kernel-study.md`.
2. **Probe.** A small `init` of our own in `init_boot` loads the modules, opens the partitions, brings up screen,
   touch and Wi-Fi, and hands over to the installed system or the rescue system on the card. The probe leaves the bootloader intact.
   Recovery relies on download mode and a known working `init_boot`. `docs/boot-probe.md`.
3. **GPU.** Samsung's kernel already has the GPU driver; user space needs a Vulkan driver that knows how to talk to
   it. OpenGL comes from Zink. Three defects in Samsung's display driver kept the picture from reaching the panel:
   two patches fix them (`kernel/patch/`). `docs/gpu-study.md`.
4. **System.** Any arm64 distribution, not rebuilt.

## What you need to repeat this

- An SM-X526B on One UI 7, build `X526BXXS4AYH3`. Other builds need the kernel redone; One UI 8 has not been
  studied.
- A Linux computer with Podman and Heimdall, and a USB cable.
- A microSD card. The 8 GB one used here is cramped and slow.
- The stock firmware kept aside, to go back.

The order of the steps is the order of the documents: `docs/first-flash.md`, `docs/boot-probe.md`,
`docs/kernel-study.md`, `docs/gpu-study.md`. Obtain the stock firmware and the [kernel sources](docs/kernel-study.md#2-the-sources) separately.

## Documents and folders

- `docs/hardware.md`: the tablet's components, what the kernel sees of each and what is missing to use them.
- `docs/todo.md`: the single list of open items.
- [Tablet trials](docs/tablet-trials.md) links to the Android, camera, video and desktop trial tables.
- `docs/image.md`: what the finished system is to carry, how its image is built (`image/`) and its first start on the tablet.
- `docs/survey-2026-12-27.md`: hardware and bootloader state before and after unlocking.
- `docs/firmware-AYH3.md`: how the stock firmware is laid out and where the probe hooks in.
- `docs/first-flash.md`: the first flash (stock Android with root), procedure and way back.
- `docs/boot-probe.md`: the first non-Android boot and everything after it, test by test.
- `docs/kernel-study.md`: the rebuilt kernel, which options can be turned on, costs, risks and outcome.
- [Mainline study](docs/mainline-study.md) and `mainline/`: a separate display test built on upstream Linux.
- [Modem study](docs/modem-study.md) covers CP startup for 5 GHz Wi-Fi and the radio service for mobile data.
- `docs/gpu-study.md`: the GPU under Linux, from the Vulkan driver to GNOME on the panel, and the display
  driver fixes.
- `kernel/`: container, scripts, configuration and patches to build the kernel and measure its compatibility with
  the modules.
- `gpu/`: building the Vulkan driver, what goes into the system to use it, and `dmabuf-formats`, which says
  which picture formats the graphics stack takes as dma-bufs.
- `video/`: tests for the hardware decoder: `mfc-decode-test` talks V4L2 to it one call at a time,
  `gst-seek-test` seeks through a film with GStreamer, `web-video-test` serves films to a browser and prints
  what the browser says it shows, `web-video-bench` runs a browser on one of its pages and measures the
  processor time and who holds the decoder. `gstgl.sh` rebuilds the distribution's GStreamer OpenGL library
  with the patch in `video/patch/`, `gstgl-install.sh` puts it on the tablet.
- `sonda/`: the probe's `init`, ramdisk manifest and build scripts.
- `tools/s10fe_img.py`: builds `boot`, `init_boot`, `vbmeta` and the archive for Odin (manual in
  `tools/README.md`, tests in `tests/`).
- `tools/flash.sh`: the hands-free flashing loop. It only writes `INIT_BOOT_A` and `BOOT_A`.
- `sensors/`: `sinopia-sensors`, which offers the tablet's sensor hub to the desktop (rotation, ambient light).
- `input/`: the udev rules and hardware database entries for touch and pen; `sinopia-screen-input`, which puts
  them to sleep while the screen is off; `sinopia-power-key`, which makes the power key turn the screen off and on.
- `audio/`: speakers and microphones for a PipeWire session (`sinopia-audio` with its configuration), and the tools used to
  compare with Android: `mixer-paths.py` reads Android's mixer routes, `ctl-dump.c` prints every mixer control,
  `pcm-hold.c` keeps a DSP stream open. `equaliser-trial.conf` is not installed: two equalisers to try by ear.
- `bluetooth/`: `sinopia-bluetooth`, which gives the Bluetooth controller its address at boot.
- `wifi/`: `sinopia-wifi`, which tells the Wi-Fi driver its country and stops its diagnostic dumps.
- `power/`: the charge limit, switched from GNOME's settings: a udev rule that tells UPower the battery has one
  (the kernel side is a patch to Samsung's battery driver).
- `journal/`: a cap on the size of the journal, which Samsung's talkative kernel would otherwise fill.
- `crash/`: what keeps the traces of a crash on this kernel (a line in the log, a core file), and
  `sinopia-backtrace`, which reads a core.
- `session/`: the compositor on the fast cores, which Samsung's scheduler would not give it by itself.
- `web/`: `sinopia-webkit-bti`, without which WebKitGTK, and so GNOME Web, crashes on this processor when the
  distribution marks it for branch target identification (openSUSE Leap 16.1 does). And a line of environment that
  keeps GNOME Web from ending a page over a warning of the video decoder. And one that keeps
  WebKit from drawing with multisampling, which on this graphics stack ends the page.
- `install.sh`: puts `sensors/`, `input/`, `audio/`, `bluetooth/`, `wifi/`, `power/`, `journal/`, `crash/`, `session/` and `web/` into a system
  and enables their services (each has its own `install.sh` too).
- `tools/watch-gnome.sh`: watches the GNOME session for stalls.
- `tools/gnome-shot.py`: saves a picture of the GNOME session, for checking by command what a person would see.

## Other people's work

- [`JimVulkan/radv-xclipse`](https://github.com/JimVulkan/radv-xclipse): the Vulkan driver for Xclipse GPUs, which
  the one used here comes from.
- Mesa, for RADV and Zink.
- [Heimdall](https://github.com/Benjamin-Dobell/Heimdall), to write partitions from Linux.
- [Magisk](https://github.com/topjohnwu/Magisk), for the first step: stock Android with root.
- The kernel sources published by Samsung.

The layout of the feature table follows the "Feature Support" pages of
[Asahi Linux](https://asahilinux.org/docs/platform/feature-support/overview/) and the device pages of postmarketOS.

## License

Copyright (C) 2026 Daniel Grasso Carrasco.

Sinopia is free software: you can redistribute it and/or modify it under the terms of the GNU General Public
License as published by the Free Software Foundation, either version 3 of the License, or (at your option) any
later version. It comes with no warranty. The full text is in `LICENSE`.

Individual SPDX notices take precedence for the files they cover. The [kernel patches and configuration](kernel/patch/README.md), the mainline board patch and the files marked
GPL-2.0-only or GPL-2.0-or-later use [GPL version 2](LICENSES/GPL-2.0-only.txt); `tools/reboot-call.h` is GPL-2.0-or-later so that both the GPL-2.0-only mainline trial and the GPL-3.0-or-later probe may include it. See the [GStreamer patch
notice](video/patch/README.md) for the video library change. The libgbinder patch retains
the [upstream BSD notice](LICENSES/libgbinder.txt).

Sinopia is not affiliated with Samsung.

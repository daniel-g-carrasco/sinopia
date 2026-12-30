# The probe: the first non-Android boot

Date: 2026-12-27, updated on 2026-12-28. Status: **booted on the tablet on 2026-12-28, succeeded at the first attempt**
(outcome in section 7). Sections 1-6 describe the probe as it was before that boot, except where stated.

The probe replaces the first program the kernel starts (`init`) and leaves everything else as it is: stock kernel,
modules and bootloader. It is there to answer one question: with Samsung's kernel, can we drive the tablet by
ourselves, that is, load the drivers, show a sign on the screen and open a terminal over the USB cable?

## 1. What our `init` finds when it starts

Checked on firmware `X526BXXS4AYH3` (see `docs/firmware-AYH3.md`):

- The bootloader loads the `vendor_boot` ramdisks and the `init_boot` one together. The first ramdisk of `vendor_boot`
  is **Samsung's entire recovery environment** (54 MB): `/system/bin/sh`, `toybox` 0.8.11 (`mount`, `mknod`,
  `insmod`, `getevent`, `stty`, `nc`), `toolbox` with `modprobe`, and then `adbd`, `watchdogd`, `e2fsck`, `mke2fs`,
  the `i2c*` and `gpio*` tools. The second brings the 231 kernel modules with `modules.load` and `modules.dep`.
- In `init_boot` there is only Android's `init` (plus three device nodes).

Consequence: for the first probe **nothing needs to be compiled**. Our `init` is a script for the shell that is
already there, and the ramdisk we write weighs less than 4 kB.

## 2. What it does

Files: `sonda/init` (never exits: if PID 1 ends the kernel panics and reboots), `sonda/main.sh` (the
work, run as a child), `sonda/ramdisk.spec` (contents of the ramdisk).

| Step | What it does | Why this way |
|---|---|---|
| 1 | Mounts `/proc` and `/sys` | |
| 2 | Loads the modules with `modprobe -d /lib/modules --all=modules.load` | It is the same library Android's `init` uses. The order of `modules.load` does not respect the dependencies (743 pairs out of order): `insmod` one after the other is not enough. If fewer than 200 modules are loaded, it falls back to repeated passes of `insmod` |
| 3 | Creates the nodes in `/dev` by reading `/sys/dev` | The kernel has no `devtmpfs`. It also creates `/dev/by-name/<partizione>` |
| 4 | Feeds the watchdog every 5 s | The hardware watchdog is there and Android feeds it both in the normal boot and in recovery (`watchdogd 10 20`) |
| 5 | Saves the log on the `cache` partition | The only trace if USB does not start. It is read back later with root permissions |
| 6 | Turns the backlight off and on 2 times | A visible sign that the script got this far |
| 7 | Sets up USB as a serial port (ACM) | Controller `13200000.dwc3`, the same one recovery uses. One function only: the rest is added by hand from the terminal |
| 8 | Opens a root shell on the USB serial port | `/dev/ttyACM0` appears on the laptop |
| 9 | Saves the log again and blinks 3 times | |

Every step tolerates failure: it writes the outcome in the log and goes on.

## 3. How to tell the outcome without a terminal

| What one sees | What it means |
|---|---|
| A USB device `1d6b:0104` "S10 FE probe" appears on the laptop | Success: get in with `picocom /dev/ttyACM0` or similar |
| The screen blinks 2 times, then no USB | Kernel, modules and script work; the problem is in USB |
| The screen stays on the logo, no reboot | The script runs but screen and USB do not respond, or the kernel is stuck |
| Continuous reboots a few seconds apart | PID 1 died (kernel panic): the shell did not start |
| Reboots about 30 s apart | The watchdog is not being fed |

## 4. How to go back

The bootloader and download mode are never touched. From any state: hold **volume down + power**
for more than 7 seconds (forced reboot), then **volume up + volume down** with the USB cable plugged in to enter
download mode.

From there, write back the `init_boot` that worked (Magisk's, once installed, leaving `vbmeta`
disabled). Writing the two stock images again is safe only if the tablet has not yet run with `vbmeta`
disabled; after that, the return to stock is writing the whole firmware again with a data wipe (see
`docs/first-flash.md`, section 5).

## 5. Tested and not tested

Tested on the laptop (2026-12-27):

- `tools/s10fe_img.py` builds from the file `sonda/ramdisk.spec` a ramdisk of 3,801 bytes and an `init_boot.img` of
  16,777,216 bytes, read back and checked; `cpio -itv` lists the expected nodes, modes and owners.
- The real shell and tools of Samsung's ramdisk, run with the emulation of `qemu-aarch64-static` inside a
  Podman container whose root is the copy of the ramdisk: the shell starts with no other configuration, accepts the
  syntax of `sonda/main.sh` and runs it up to "main done" even when every step fails (in the container one cannot
  load modules or create nodes). `modprobe` reads `modules.dep` and accepts `--all=FILE`.

Established on 2026-12-28 with stock Android and root (see `docs/first-flash.md`, section 7):

- the bootloader accepts an unsigned `init_boot` with the `vbmeta` that has verification turned off;
- the bootloader loads all three ramdisks of `vendor_boot` (53,675,887 bytes) and then the `init_boot` one; the modules
  of the variant with 16 kB pages are in a separate folder and do not overlap `/lib/modules`;
- `/proc/last_kmsg` exists and can be read as root;
- the backlight responds to `/sys/class/backlight/panel/brightness`;
- the stock USB gadget already has an `acm` function on the controller `13200000.dwc3`.

Not tested, and only the tablet will tell:

- that the kernel starts a script as PID 1 and that Samsung's shell starts without the rest of Android;
- that Samsung's protections in the kernel (DEFEX, PROCA, FIVE) let an unexpected root process work;
- that the modules load without Android's services, and that screen and USB respond in those conditions.

## 6. If the probe does not get as far as USB

We do not work blind. We go back to download mode with the keys, write Magisk's `init_boot` again (`vbmeta`
stays disabled, Android's data stay valid) and from Android with root we read:

- `/proc/last_kmsg`: the tail of the kernel log of the previous boot, that is, the probe's;
- `/cache/sonda/boot-N/`: the logs the probe saved after loading the modules and after USB.

This is why the first flash of the tablet was stock Android with root and not the probe.

## 7. Outcome (2026-12-28)

The first probe image was written with `heimdall flash --INIT_BOOT_A init_boot.img` (`vbmeta` was
already disabled by the first flash). Two boots, both successful.

| Time from kernel start | What happened |
|---|---|
| 0.4 s | The kernel starts `/init` as a script; Samsung's shell starts from the recovery ramdisk |
| 5.8 s | `modprobe` has loaded **231 modules out of 231**, without falling back to `insmod` |
| 6.8 s | Disk present; the panel `hx83102j_gts10fe_boe` is recognised |
| 10.3 s | 384 nodes created in `/dev`; watchdog fed by the script; first log saved in `cache` |
| 14.6 s | Backlight driven; USB gadget set up on the controller `13200000.dwc3` |
| about 16 s | `1d6b:0104` "S10 FE probe" appears on the laptop with `/dev/ttyACM0`: root shell |
| 300 s | Without the file `/sonda/stay`, automatic return to download mode (first boot) |

State read from the probe's shell: 8 processors active, 7.3 GB of memory of which 7.0 free, battery and charger
read by the drivers, temperatures between 25 and 26 °C. No kernel panic, no block by Samsung's
protections.

What is there and what is missing with the ramdisk modules alone:

- **Display**: `/dev/dri/card1` with the connector `DSI-1` "connected" but "disabled". The panel is recognised; to
  turn it on takes a program that sets the video mode (KMS). Done the same day: sections 8 and 9.
- **Input**: keys, pen (`sec_e-pen`), cover sensors. **Touch is not there**: its driver is not among the 231
  modules of the ramdisk, it is among those of the `vendor_dlkm` partition.
- **Wi-Fi, audio, cameras**: not tested; their modules are in `vendor_dlkm`.

The working loop is now entirely on the laptop, without touching the tablet's keys:

1. from Android with root, or from the probe: `reboot-to download` (from Android also `adb reboot download`);
2. `heimdall flash --INIT_BOOT_A <image>`: automatic reboot into the probe or into Android;
3. from the probe, a shell on the serial port; from Android, `adb` with `su`.

The logs the probe saves in `cache` and `/proc/last_kmsg` can be read back from Android with root, as expected: after
the return to Android there were `boot-1` (with `3-return`, the automatic return) and `boot-2`.

The laptop needs a `udev` rule to open the serial port without privileges (the node belongs to the group
`dialout`): `SUBSYSTEM=="tty", ATTRS{idVendor}=="1d6b", ATTRS{idProduct}=="0104", ATTRS{serial}=="sonda",
TAG+="uaccess"` in `/etc/udev/rules.d/70-s10fe-sonda.rules`.

Known limit: if a future version of the probe hangs before starting the automatic return, or the kernel
panics at every boot, going back to download mode takes the keys.

## 8. The screen: what is ready (2026-12-28)

To turn the screen on the probe now carries `modetest`, the test program of the official libdrm library,
with the two libraries it needs (musl's loader and `libdrm.so.2`). They are not compiled: `sonda/build.sh`
downloads them from the Alpine Linux 3.25 packages for arm64 (`musl-1.2.6-r7`, `libdrm-2.4.134-r0`,
`libdrm-tests-2.4.134-r0`) and checks their SHA-256 checksum, written in the script. The ramdisk goes from 3.8 kB to
567 kB compressed.

`sonda/screen.sh` has two commands:

- `report`: lists outputs, modes and planes (read only). The probe runs it by itself at the end of the boot and saves
  the result in `cache`, in the snapshot `3-screen` (file `screen.txt`). The snapshot of the automatic return is now
  called `9-return`.
- `on [mode] [seconds] [modetest options]`: sets a mode on the connected output and shows `modetest`'s test
  picture for that many seconds. It is run by hand from the shell on the serial port: it is the step that can hang
  the kernel, and by then the boot logs are already saved.

Read under Android with root, running the same `modetest` read only from `/data/local/tmp/kms`:

- the driver presents itself as `exynos-drmdpu` ("Samsung SoC DRM"), on `/dev/dri/card1`; `card0` is not a display
  device (it is the graphics processor);
- one output `DSI-1` (connector 131, 147×235 mm) with three modes: 1440×2304 at 90 Hz (preferred), 60 Hz and 30 Hz;
- two controllers: 126 for the panel, 128 for the virtual output;
- eight planes, all with the most common 32-bit formats (`XR24`, `AR24`); Android uses five of them on controller 126;
- the driver offers dumb buffers, those `modetest` uses: the symbols of the module
  `exynos-drm.ko` say so. It is not yet proven that it accepts them to turn the panel on.

Tested on the laptop: `modetest` starts in the copy of Samsung's ramdisk under emulation; `screen.sh` and `main.sh`
get to the end even without a screen.

## 9. Outcome of the screen (2026-12-28)

On the third boot the probe included the display test. The screen turns on and shows the `modetest`
picture: it is the first picture drawn by Linux on this tablet.

- When the probe starts the panel is already on and shows the logo left by the bootloader. The kernel inherits it: at
  the first mode change it frees the memory of that picture (13.3 MB at `0xf6200000`, that is, 1440×2304 at 32 bits).
- `screen.sh report` (automatic, 21 s after power-on): 1056 lines, same content as read under Android, with
  the output `DSI-1` "connected" and "disabled".
- `screen.sh on '#1' 30` (60 Hz) and `screen.sh on '#0' 25` (90 Hz): coloured bars, sharp and steady for the whole
  time, confirmed visually. The classic mode-setting call with a 32-bit dumb buffer on plane 64 is enough;
  Samsung's particular properties are not needed. When `modetest` ends the screen goes back to black.
- The kernel reports a `framestart timeout` only when `modetest` closes and takes the picture away; no errors while
  the picture is shown.

Two stumbles, fixed in `screen.sh`:

- the modes are called `1440x2304@60hs` and `modetest` does not find them by name: they are given by number (`#0`
  90 Hz, `#1` 60 Hz, `#2` 30 Hz);
- a `modetest` left open holds the display device: the next one gets "Permission denied". One at a time.

Established in the same session: the stock kernel has `device-mapper` and loop devices, and the file systems ext4,
f2fs, erofs, exFAT and overlay. It is what is needed to open the `super` partition (touch and Wi-Fi drivers in
`vendor_dlkm`) and to mount a real system.

Not tested: 30 Hz, touch and pen on the lit screen, a picture other than the test one, the text
console.

From the stock kernel's configuration (`/proc/config.gz`, read under Android, see [the configuration](../kernel/config-AYH3)), the entries that
decide how the real system will be made:

- **present**: `device-mapper` with dm-verity, loop, overlay, tmpfs, FUSE, cgroup with memcg and BPF, network,
  UTS and time namespaces, binder, KVM, WireGuard, evdev, uhid, USB gadget with NCM and FunctionFS;
- **missing**: `DEVTMPFS` (the nodes of `/dev` must be created by us, as the probe already does, or by `mdev`/`udev` on
  tmpfs), `VT` and `FB` (no kernel text console: the only way to write on the screen is through KMS), `USER_NS`
  (no containers without privileges: it affects Flatpak and rootless Podman), `PID_NS` (the process
  namespace, which containers in general count on, so also LXC and Waydroid for Android apps: to be checked
  whether they can do without; the alternative is a virtual machine, since KVM is there), `SYSVIPC`, `NF_TABLES`.

The kernel is Android's generic one (GKI) and cannot be changed without rebuilding it: the system must be chosen and
adapted to these gaps.

## 10. Android's partitions, touch and Wi-Fi (2026-12-28)

The missing drivers are in Android's logical partitions, inside `super`. The probe now opens them by itself.

**How it is done.** `sonda/super.sh` reads the metadata of `super` (AOSP's liblp format) with nothing but the `od` and
`dd` of Samsung's ramdisk, and for each partition writes the table for `dmsetup` (taken from Alpine, like `modetest`).
On the tablet every partition of slot A is a single contiguous extent; the computed tables are identical to those
Android uses (`dmctl table`, read with root). Everything is mapped and mounted read only, at the same points as
Android: `vendor_a` on `/vendor`, `vendor_dlkm_a` on `/vendor_dlkm`, `system_dlkm_a` on `/system_dlkm` (erofs). The
`modules.dep` files name the modules with the paths `/vendor/lib/modules` and `/system/lib/modules`: the first comes
with `vendor`, the second is created by the probe as a link.

**The modules.** Android loads them with `/vendor/bin/init.insmod.sh`: `modprobe -s -b -d <directory>
--all=<directory>/modules.load`, first `system_dlkm` then `vendor_dlkm`. The probe does the same and gets to 356 modules,
the same number as Android (231 from the ramdisk plus 125). The kernel holds up.

**The guard.** A step that hangs the kernel at every boot would leave only the keys as a way out. `guarded` in
`sonda/main.sh` puts a mark on the `cache` partition before the step and removes it afterwards: if at the next boot the
mark is still there, the step is skipped once. The loading of the modules and the start of Wi-Fi use it.

**What appears with the 125 extra modules:**

- **touch**: `sec_touchscreen` (driver `himax_ts_83xxx_spi`, firmware `tsp_himax/hx83102j_gts10fe.bin` from
  `/vendor/firmware`) and `sec_touchpad`;
- Samsung's **Wi-Fi and Bluetooth** (`scsc_wlan`, `scsc_bt`): interfaces `wlan0`, `p2p0`, `swlan0`, `wifi-aware0`,
  `hci0`;
- **audio**: a card with dozens of PCM devices; **modem**: `rmnet` interfaces.

**Touch and display are the same chip.** The panel's controller (HX83102J) also reads touch, and
its touch firmware lives in volatile memory. At every setting of the video mode the chip resets and the
driver logs "All Zero event" once a second. At that moment Android tells the input drivers by writing
to `/sys/class/sec/tsp/enabled` the pair "state,event" (state 1 off and 2 on, as in `android.view.Display`;
event 0 start and 1 end); the driver then reloads the firmware. `screen.sh on` gives the same notice (`1,0 1,1 2,0
2,1`) after setting the mode: the driver reloads the firmware and the errors stop. A real system will have to
do the same every time the screen turns on and off.

**Wi-Fi.** With `ifconfig wlan0 up` the driver loads the firmware `wifi/mx140.bin` and the configuration, and
`iw dev wlan0 scan` (from Alpine) lists the networks around: tested, six networks at 2.4 GHz. Some files the
driver looks for are missing (`wifi/wlbt_dcxo_caldata`, `wifi/mx140_localmib.hcf`); the MAC address is the driver's
default, because the real one is in the `efs` partition, not mounted.

From power-on to the Wi-Fi scan it takes 35 seconds, all automatic.

Not tested: that touch and pen give events under the finger (it takes someone at the screen), 5 GHz networks,
connecting to a network, Bluetooth, audio, the modem.

Limit of the probe: without `devtmpfs` and without a service that listens to the kernel, the nodes of devices that
appear late (touch arrives a few seconds after its module) are created by looking at `/sys` again every 5 seconds.

## 11. A real system in memory: Alpine Linux, USB network, graphical environment (2026-12-28)

**The system.** `sonda/rootfs.sh` builds `build/rootfs.tar.gz` (8.6 MB) on the laptop: the official mini root file
system of Alpine Linux 3.25 for arm64 (checksum in the script) plus some packages (`alpine-base`, `busybox-extras`,
`dropbear`, `iw`, `wpa_supplicant`, `libdrm-tests`, `device-mapper`, `evtest`), installed by `apk` inside a
Podman container without privileges. The archive travels in the ramdisk (9.6 MB compressed out of the 16 MiB of
`init_boot`). `sonda/alpine.sh start` unpacks it into a tmpfs on `/alpine`, gives it `/proc`, `/sys`, `/dev` and
Android's partitions, and uses it with `chroot`; PID 1 stays the probe's script. No other partition of the
tablet is written and nothing is left after a reboot.

**The network over the cable.** The USB gadget now has two functions: the serial port and a network (NCM) with fixed
addresses from [the USB network configuration](../sonda/usb-network.sh). On the tablet `usb0` uses
`USB_ADDRESS`. The laptop gets `USB_PEER` from `udhcpd` and configures the connection by
itself. The SSH server (`dropbear`) accepts only the public key given to `rootfs.sh` with `SONDA_AUTHORIZED_KEYS`. From
inside Alpine the probe's root is reached as `/proc/1/root` (for example `touch /proc/1/root/sonda/stay`).

**Internet for the tablet without Wi-Fi.** `tools/http_proxy.py` is a small proxy that listens only on the laptop's
`127.0.0.1`; a reverse SSH tunnel (`. ./sonda/usb-network.sh && ssh -R 3128:127.0.0.1:3128 "root@$USB_ADDRESS"`) brings it to the tablet, where
`http_proxy` and `https_proxy` point to `127.0.0.1:3128`. No port is opened on the laptop towards the network.
Tested: `apk update` and the installation of 350 MB of packages.

**The graphical environment.** `sway`, `foot` and `wvkbd` installed in memory, with `libudev-zero` in place of `udev`.
Start: `XDG_RUNTIME_DIR=/run/user/0 LIBSEAT_BACKEND=noop WLR_RENDERER=pixman sway`. The compositor takes the panel
at 1440×2304 and 90 Hz and draws in software (the graphics processor only has proprietary drivers for Android): on the
screen there are a terminal with its prompt and a keyboard. It recognises `sec_touchscreen`, the keys and the cover's
touchpad by itself.

Stumbles, with the remedy:

- the `lo` interface was down: SSH could not open the tunnel ("Network unreachable"). Now `alpine.sh` brings it up;
- without `devpts` and `/dev/shm` inside the system terminals do not start: now `alpine.sh` mounts them;
- Weston 16 does not enable the panel ("does not support color format"): the panel's identification data are
  almost empty. Compositors based on wlroots (sway) accept it;
- the pen (`sec_e-pen`) is discarded by libinput: the driver does not declare the resolution of the axes. To be fixed
  with a rule or a small program that sets it;
- on the laptop ModemManager keeps the probe's serial port busy in the first seconds (it takes it for a modem): the way
  around is to get in over SSH.

Not tested: that what the compositor draws really shows on the panel (the screenshot comes from the compositor;
the display controller turns out to be active), touch under the finger, rotation, perceived speed.

Repetition left in place: `modetest`, `dmsetup` and `iw` are in the ramdisk twice, as single programs taken by
`build.sh` (`screen.sh` and `super.sh` use them before Alpine starts) and inside the Alpine system. To be brought to a
single copy when the initial steps move inside Alpine.

## 12. Touch tested, pen, warning screen, where to put the system (2026-12-28)

**Touch works in the graphical environment.** The tester typed `uname -a` in the terminal with the on-screen keyboard.
Before, it did not work for a precise reason: with `libudev-zero` the touch screen was classified as a touchpad
(the library sees `BTN_TOOL_FINGER` and does not look at the "direct" property). With real `udev` (`eudev`: `udevd`,
`udevadm trigger`) it is classified `ID_INPUT_TOUCHSCREEN` and the compositor uses it. At kernel level touch
was already giving events before (15 presses logged by the driver with their coordinates).

**The pen.** Two things were missing, both solved in `sonda/desktop.sh` and `sonda/screen.sh`:

- the driver (`wacom,wez01`, device `sec_e-pen`) does not declare the resolution of the axes and libinput discards it.
  An entry in the `udev` hardware database (`/etc/udev/hwdb.d/60-s10fe-pen.hwdb`) sets it to 100 units per millimetre
  (axes 0–14679 and 0–23487 on a panel of 147×235 mm): libinput sees it as a tablet of 147×235 mm;
- like touch, the digitizer listens only after the "screen on" notice written to
  `/sys/class/sec/sec_epen/enabled`: before that it stays in sleep mode.

Xournal++ (handwritten notes) starts and shows. Not tested: that the pen really writes, with pressure and tilt.

**The warning screen at power-on does not require the key.** From the bootloader log (in
`/proc/last_kmsg`): it draws `svb_orange.jpg` at about 3.2 s and goes on by itself after 10 seconds (at 13.26 s in two
boots with no keys pressed); if the power key is pressed it goes on at once (lines `s2mpu15_check_current_key:
... pressing` in the boots where it was pressed). The key only saves those 10 seconds.

**Where a system that survives a reboot can live.** Today everything lives in memory: the 16 MiB of `init_boot` are
enough for basic Alpine, not for the graphical environment (415 MB installed). Surveyed on the tablet:

| Place | Size | Note |
|---|---|---|
| microSD card | any | none inserted today; does not touch Android |
| `prism_b` | 1.1 GB | slot B copy of a customisation partition; with slot A active it is not used (to be checked) |
| `dyndata`, inside `super` | 6.1 GB | Samsung's logical area, use to be established under Android |
| `userdata` | 98 GB | Android's data, encrypted with keys Linux does not have: using it means giving up Android's data |

Also surveyed from Alpine: battery readable (`/sys/class/power_supply/battery`), sensors present as IIO
devices, backlight adjustable. Kernel namespaces available: `cgroup`, `mnt`, `net`, `time`, `uts`;
`pid`, `user`, `ipc` are missing.

## 13. The system on the microSD card, the keys, the palm (2026-12-28)

**The system now survives a reboot.** With an 8 GB microSD card in the tablet, `sonda/alpine.sh card-install`:

1. writes a new partition table with a single partition, from 1 MiB to the end of the card (with Alpine's
   `fdisk`: the probe has no partitioning tool; the `u` command must be given, otherwise it counts in
   cylinders and the first partition starts at 510 MB);
2. formats it ext4 with label `s10fe-root` (`mke2fs` is already in the stock ramdisk, like `e2fsck`);
3. copies onto it the system running in memory, installed packages included, without `/run` and `/tmp`;
4. writes `etc/sonda-card`, which says that the copy got to the end.

Copy of 442 MB in about 3 minutes; checked by comparing the file list (9603 entries, equal) and the checksums of six
sample files.

At boot the probe tries the card first (`alpine.sh start card`: right label, check with `e2fsck -p`,
mount, presence of `etc/sonda-card`) and, if it is not there or not ours, unpacks the basic system in memory as
before (`start memory`). Both attempts go through `guarded`: if booting from the card does not come back, at the next
boot it is skipped once. **To go back to the system in memory just take the card out.** The probe's scripts that
run inside Alpine (`desktop.sh`) are no longer in the system's archive: they are in the ramdisk and `alpine.sh`
copies them in at every boot, so the system on the card follows the boot image.

Other news in `alpine.sh`: `/run` and `/tmp` are in memory in both cases; `leave [modo]` closes the system's
programs, remounts the root read only and reboots (`download`, `recovery`, nothing to go back to the
probe, `poweroff` to power off: added to `reboot-to.c`); the automatic return after 300 seconds goes through `leave`.

**The graphical environment starts by itself.** `desktop enable [programma]` writes `/etc/sonda-desktop`; at boot
`alpine.sh` calls `desktop boot`, which starts the session only if the file is there. If the compositor stays up, the
probe creates `/sonda/stay`: with a session on the screen the tablet no longer goes back to download mode by itself.
Tested: from writing the image to Xournal++ on the screen, without touching anything, in about 45 seconds of kernel
boot (system mounted at 35.6 s).

**The keys.** Volume up is in `gpio_keys`, volume down and power in `s2mpu15-power-keys`; sway sees them as
keyboards. In `desktop.sh`:

- power → `desktop screen toggle`: turns off backlight, touch and pen ("screen off" notice to the two
  drivers) and turns them on again;
- volume up and down → `desktop light up|down`, a tenth of the backlight at a time, until there is audio
  to adjust.

Tested with a finger on the keys: all three work. With the backlight off the panel is black and
looks completely off.

**Really powering the panel off is not usable.** With sway's `output * power off` the driver really powers the
panel off (`panel_power_off`, regulators included), but turning it back on is refused almost every time: the kernel
answers `exynos_panel_get_mode: fail to get panel mode matching w/ mode()` (empty mode name) and
`exynos-crtc-0: No windows available`, the graphical environment gets "No such file or directory", `modetest` "Function
not implemented". It worked 2 times out of ten or so, with no recognisable rule; not even a new compositor
turns it back on. The only way out is a reboot. This is why the power key does not cut power to the panel. How Android
turns it back on is still to be understood (properties of the driver's own).

**The palm.** libinput needs two things to ignore the touch of the hand holding the pen, both in
`desktop.sh`:

- pen and touch screen in the same group: `udev` rule `/etc/udev/rules.d/81-s10fe-panel.rules`
  (`LIBINPUT_DEVICE_GROUP=s10fe-panel`), after libinput's rule 80, which gives each device a group of its own;
- the resolution of the touch screen's axes, which the driver does not declare (axes 0–1439 and 0–2303): an entry
  in the `udev` hardware database `/etc/udev/hwdb.d/60-s10fe-panel.hwdb`, 10 units per millimetre, together with the
  pen's. With a pen that measures tilt libinput does not turn all touch off: it ignores a rectangle of
  200×200 mm next to the tip, on the side of the hand, and compares it with the finger's position in millimetres.
  Without a resolution the finger turned out to be at "1326 mm" from the edge, always outside the rectangle.

Recorded with `libinput debug-events` while writing: the palm touches about 0.2 s before the pen enters
the field, and that touch went on for the whole writing. After the fix `libinput list-devices` gives the touch
screen as 144×230 mm in the same group as the pen, and the tester confirms: with the hand resting on it, "now it works
as it should". The touch driver
also recognises the palm by itself and reports it with key 280 (Samsung's `BTN_PALM`), which libinput passes to
programs as an unknown pointer button: to be kept an eye on.

**The bootloader's warning screen** appears at every boot and goes on by itself after 10 seconds. Its images
are in the `up_param` partition, which this project does not write.

## 14. Wi-Fi connected, session with bar and menu (2026-12-28)

**Wi-Fi connects.** `sonda/wifi.sh` (inside Alpine it is `/usr/local/bin/wifi`): `scan`, `join`, `start`, `stop`,
`status`, `boot`.

- `wifi join` reads the lines `ssid=` and `password=` from its input and writes
  `/etc/wpa_supplicant/wpa_supplicant.conf` with the derived key only (`wpa_passphrase`, with the comment line that
  holds the plain password removed). The password goes through neither the command line nor the logs: from the laptop
  `ssh ... /usr/local/bin/wifi join < file`, with the file outside the repository and permissions 600.
- `wifi start`: `wpa_supplicant`, wait for the connection, `udhcpc`. Tested at 2.4 GHz (WPA2):
  connected in 5 seconds at −37 dBm, address and DNS from the router, direct download from the internet successful, SSH
  to the tablet over Wi-Fi too (same key; password login stays off).
- At boot `alpine.sh` calls `wifi boot`: it connects by itself to the stored network.

**The real MAC address.** Without its file the driver uses a fake address, the same on every tablet
(`00:00:0f:…`). The real one is in `wifi/.mac.info` in Android's `efs` partition. `super.sh wifi` now, before
bringing the interface up: locks `efs` read only (`blockdev --setro`), mounts it `ro,noload` (without replaying the
journal), reads the file, unmounts, writes the address to `/sys/wifi/mac_addr` (for the firmware) and on the interface
(`ifconfig wlan0 hw ether`). The address is not written in the probe's logs. `efs` is never written.

**5 GHz: not yet.** The 5 GHz channels show up as "no IR" (listen-only) and the scan finds no networks there; `iw reg
set IT` changes nothing because the driver manages the domain. `wifi/mx140_localmib.hcf` is missing too ("Error
reading 5Ghz Allowed Channels"). Android sets the country with a command of the driver's own: still to be found.

**The graphical session** is no longer a single program. Files in `sonda/desktop/`, copied by `alpine.sh` to
`/usr/local/share/desktop` at every boot:

- `sway.conf`: tabbed windows (one at a time, wide tabs), side keys, bar, on-screen keyboard
  hidden, screen off after 10 minutes without input (`swayidle`);
- `waybar.json`, `waybar.css`: bar at the top with application grid (`nwggrid`), keyboard (signal `RTMIN` to
  `wvkbd`), time, Wi-Fi network, battery, window close, power menu;
- `power.json` and four icons: menu (`nwgbar`) with "Spegni lo schermo" ("Turn off the screen"), "Riavvia" ("Restart"),
  "Spegni" ("Power off"), "Modalità download" ("Download mode"), which call `desktop screen off` and
  `desktop leave [poweroff|download]`.

Found along the way: the bar wants a session message bus (`dbus-run-session`) and `/etc/machine-id`;
waybar's battery module gives 0% because the kernel exposes `charge_now=0` (`capacity` is read instead); the names of
days and months stay in English with musl (date in digits); the coloured menu icons no longer exist in Adwaita (own
icons in SVG); `hicolor-icon-theme` is needed for the programs' icons to be found; the image loader
(glycin) warns that it runs without isolation because the kernel has no user namespaces.

Tested by command with screenshots (bar, grid, menu) and with a full boot after writing the image:
real address read from `efs`, Wi-Fi connected by itself, session with bar and Xournal++ on the screen, exit to
download mode with `desktop leave download`. Not tested: the buttons under the finger, power-off
(`leave poweroff`) and power-on again.

**Touch test (2026-12-28).** The bar's buttons work under the finger. This session remains a test tool.

**Power-off and a cleaner boot (2026-12-28).** "Spegni" from the menu tested by hand: the tablet powers off
(`androidboot.offsrc_s = "PWRHOLD"` at the next boot), powers on again with the key, and the system on the card starts
again without file system errors. The backlight blinks (section 3) have been removed: they were useful when the
probe had no other way to make itself seen and cost 10 seconds at every boot. The coloured test bars now
appear only if the graphical session does not start (no system, session not enabled, compositor crashed).

## 15. systemd starts with the stock kernel: Debian 13 as PID 1 (2026-12-28)

Question: is Alpine a forced choice? The stock kernel lacks `DEVTMPFS` and `FHANDLE`, which systemd lists among its
requirements, so distributions with systemd were in doubt. Actually tested.

**How.** `debootstrap` (Alpine package) built on the tablet, over Wi-Fi, a minimal Debian 13 "trixie" arm64
with `systemd-sysv`, `dbus`, `udev` in the folder `/srv/debian` of the card (312 MB, about 15 minutes: the card is
slow). systemd must be PID 1, which in the probe is our `init`: for this reason `init` now, once
`main.sh` is done, checks every 5 seconds whether `/sonda/handover` exists with a folder in it; if so, `handover.sh`
mounts that folder on `/handover` (a `bind`, so that the root is a mount point), mounts the probe's `/dev` over it
(systemd, finding it already mounted, does not look for `devtmpfs`) and `init` becomes `chroot /handover /sbin/init`.
Everything the probe has started stays up: the loop that creates the device nodes, the watchdog, Alpine with SSH, Wi-Fi
and graphical session. From Alpine the new system is driven with `chroot /proc/1/root ...`. A timer reboots after 15
minutes if nobody creates `/sonda/handover-stay`.

Since 2026-12-29 the handover also takes the tablet away from the probe's two automatisms. It creates
`/sonda/stay`, so that the probe's own return to download mode does not fire under the new system (it did once:
a handover made 25 seconds after boot, before the probe's session was up). And it stops the probe's test pattern
and keeps it from starting later (`/sonda/handover-done`): a session of the probe stopped while it was still
coming up counts as failed, the probe then draws its colour bars, and whoever draws holds the display. It
happened once: GNOME found the display busy and its login manager restarted the session every two seconds for
three minutes, until the bars were stopped by hand.

**Outcome.** systemd 257 started and reached `graphical.target` in 5.4 seconds; `systemctl is-system-running`
answers `running`, no failed unit. Active: `journald`, `udevd`, `logind`, `dbus`. Inside Debian `apt`
installed `systemd-timesyncd` and `systemd-resolved`, both started (time synchronised with an NTP server):
services with systemd's protections (mount namespace) work. `systemctl reboot` rebooted the
tablet, which came back to Alpine with the card free of errors. Warnings, none blocking: `autofs4` module missing,
no BPF LSM, one `uevent` refused by the battery driver.

**What remains impossible with this kernel**, whatever the distribution: `unshare -U` and `unshare -p` fail
("Invalid argument"), so no Flatpak, Podman, Distrobox, `systemd-nspawn`, nor Waydroid as it is. Mount and network
namespaces: they work.

**A road to try: virtual machines.** `/dev/kvm` exists and the kernel starts with `kvm-arm.mode=protected`
(pKVM, the base of Android's virtualization). A virtual machine with a kernel of its own would have all the
namespaces: it is the possible place for containers and Android apps without touching the tablet's kernel. Not tested.

**What this test does not say.** Debian started *next to* Alpine, not in its place: network, screen and touch were
still held by Alpine's programs. A system with systemd that does everything itself must redo by its own means what
`alpine.sh`, `wifi.sh` and `desktop.sh` do today. Fedora is untested: it loads a SELinux policy at boot, and
the kernel has SELinux active without a policy.

## 16. Virtual machines: one yes, with one processor only (2026-12-28)

**What is there.** `/dev/kvm` exists; the kernel starts with `kvm-arm.mode=protected` and the modules
`exynos-pkvm-module`, `exynos-pkvm-s2mpu-module`. Samsung uses pKVM to protect the kernel ("Protected KVM will
protect kernel" in the bootloader log), not for virtual machines: under Android the APEX
`com.android.virt` is a 328 KB stub, with neither `crosvm` nor the virtualization service, and the boot data do not
contain `androidboot.hypervisor.vm.supported`.

**Test.** In Alpine: `qemu-system-aarch64` 11.1 (Alpine package), guest kernel `vmlinuz-virt` 7.3.11 from the
package `linux-virt`, and as the guest system Alpine's mini root file system with an `init` that mounts `/proc`, `/dev`,
`/sys`, tries `unshare -U -p -f -m` and powers off. Command:

    taskset -c 4 qemu-system-aarch64 -machine virt,gic-version=host -cpu host -accel kvm -smp 1 -m 512 \
        -kernel vmlinuz-virt -initrd guest.cpio.gz -append "console=ttyAMA0 panic=-1" -nographic -no-reboot

| Test | Outcome |
|---|---|
| 1 virtual processor, on core 4 | the guest starts in 0.66 s; user and process namespaces present and working |
| 1 processor, performance counters off (`pmu=off`) | same |
| 2 processors, free on cores 4–6 | **the tablet crashes**: exception at EL2 ("EL2 EXCEPTION REPORT", `esr_el2 = 0x96000047`, in the thread "CPU 1/KVM"), then reboot by the watchdog (`rst_stat: CL0_WDTRESET`) |
| 2 processors, both on core 4 | the guest's two processors start, then the guest hangs at the first `unshare`; the tablet stays up |
| as above with the interrupt controller emulated (`kernel-irqchip=off`) or `gic-version=3` | same hang |

Speed with one processor: SHA-256 checksum of 300 MB in 1.62 s in the guest and 1.63 s on the tablet, same core.

**What it means.** A guest with a single processor works at full speed and has what the tablet's kernel
lacks: it is a possible place for containers. With more virtual processors Samsung's hypervisor does not hold (and
crashing the tablet takes no privileges beyond access to `/dev/kvm`, which has permissions 666: to be closed in a real
system). Not tested: several one-processor machines together, a guest with disk and network, the guest's graphics on
the screen, Android inside the guest. For Android apps a single core and no graphics acceleration are too little: the
road left for those is a kernel of our own.

## 17. Our kernel: Alpine in its own mount namespace, containers without privileges, return to Android (2026-12-28)

`boot` now has the kernel rebuilt with the options that were missing (`docs/kernel-study.md`, section 11). To
use them the probe has changed in three points.

**No more `chroot`.** With the new kernel `unshare -U` inside Alpine still answered "Operation not permitted".
It was not the kernel: Linux refuses user namespaces to a process whose root is not that of its mount
namespace, that is, to everything started with `chroot`. Now `alpine.sh start`:

1. mounts the system on `/alpine`, as before;
2. creates a second mount namespace (`unshare -m`) and keeps it alive with a `bind` of its file on
   `/sonda/alpine.ns`;
3. in there it mounts `/proc`, `/sys`, `/dev`, Android's partitions, `cgroup2`, and **moves `/alpine` over the
   root** (`mount -o move`), as an initramfs does when it gives way to the real system.

The probe stays in the first namespace, with its tree and PID 1. From there it enters Alpine with
`nsenter --mount=/sonda/alpine.ns` (`alpine.sh run`, `alpine.sh shell`); Alpine goes back to the probe with
`nsenter -t 1 -m` (`desktop.sh`). On closing, all processes outside the probe's namespace are stopped, so
the containers too. The tools of the stock ramdisk are enough (toybox's `unshare`, `nsenter`, `mount`): no
new program. With toybox `nsenter` wants `--` before the command, otherwise it reads the command's options as its own.

**The kernel's `/dev`.** `main.sh` mounts `devtmpfs` as soon as it starts. If the kernel does not have it (the stock
one) the nodes created from `/sys` remain; in both cases `make_nodes` adds the partition names in `/dev/by-name`.

**The handover of PID 1** (section 15) also moves the new system over the root, instead of entering it with
`chroot`. One thing I had written without testing it is corrected: the kernel does **not** keep the probe's tree as its
root. It shares the root with PID 1 and follows it: after the handover it looks for firmware in `/vendor/firmware`
of the new system. Tested by turning Wi-Fi on again: without `/vendor` in the new system, "Direct firmware load for
wifi/mx140.bin failed"; with `/vendor`, the firmware loads. `handover.sh` now brings `/dev` and `/vendor` into the
new system. From the new system one goes back with `systemctl reboot`, and to download mode with
`systemctl reboot --reboot-argument=download`.

**Tests, all from the user `prova` (not root), in Alpine on the card:**

| Test | Outcome |
|---|---|
| `unshare -U`, `unshare -Ur`, `unshare -Urfp --mount-proc` | user 65534 without a map, 0 with the map; PID 1 in the new namespace |
| bubblewrap 0.13: `bwrap --unshare-all --ro-bind / / --proc /proc --dev /dev --tmpfs /tmp` | starts; inside, process 2 and a minimal `/dev` |
| Podman 6.2: `podman run --rm docker.io/library/alpine:3.22` | image downloaded and run in 17 s; users from `/etc/subuid`, layers with `overlay`, network with `pasta`. It wants `cgroup2` mounted (without it: "Cgroups v1 not supported") and warns if `/` is not a shared mount: `alpine.sh` now prepares them |
| Distrobox 1.8: `distrobox create` and `distrobox enter` | container created; inside, same user, same home folder, host system in `/run/host` |
| Flatpak 1.18: `flatpak --user install flathub org.freedesktop.Platform//25.08`, then `flatpak run --command=sh` | installed from Flathub (2 GB, 16 minutes: the card is slow) and run in its sandbox (`/.flatpak-info` present) |
| Debian 13 with systemd as PID 1, on the new kernel | `running`, no failed unit, `/` as a real mount point, `unshare -Ur` works, `autofs` and `mqueue` mounted by systemd |
| After a reboot | session and Wi-Fi start again by themselves; Podman, Flatpak and Distrobox work at once. Only `/run/user/1000` is created by hand for the user, which in a complete system the login manager prepares |

**Android.** With Magisk's `init_boot` written in place of the probe, Android booted with our kernel; with the probe
written again, Linux came back. Details in `docs/kernel-study.md`, section 11.

Not tested: a Flatpak application with a window (the graphical session runs as root: a session of the user's own
is needed), the containers' resource limits, Podman with several networked containers, Waydroid. After the handover
of PID 1 Alpine's commands `desktop leave` and `desktop screen` no longer reach the probe (PID 1 is the
new system): it was like this before too. `alpine.sh card-install` was not run again after these changes (it wipes
the card).

The tests remain on the card: the user `prova` with its folder (2.6 GB: Flatpak runtime, Podman images),
the packages `bubblewrap`, `podman`, `distrobox`, `flatpak`, `attr`, `shadow-uidmap`.

## 18. OpenGL without the GPU: the compositors start, the panel does not (2026-12-28)

Question: can an environment that draws with OpenGL (GNOME, niri, so Umbriel too) run while waiting for the GPU,
with the processor doing the drawing (Mesa `llvmpipe`)?

**They start.** Left to itself Mesa picks the `exynos` driver for the display (meant for other boards, it wants a GPU
that is not there) and fails; with `MESA_LOADER_DRIVER_OVERRIDE=kms_swrast` sway (`WLR_RENDERER=gles2`) and niri 26.04
start with "OpenGL ES 3.2, llvmpipe". The screenshots taken by the compositor are correct: terminal, windows in columns.

**But on the panel there are only stripes** (confirmed by photograph). Cause measured in `/sys/kernel/debug/dri/1/framebuffer`:

| Compositor | Format | Row pitch (`pitch`) |
|---|---|---|
| sway without OpenGL (`pixman`), the one that works | XR24 | 5760 bytes = 1440 × 4 |
| sway with OpenGL on the processor | XR24 | 5888 bytes = 1472 × 4 |
| niri with OpenGL on the processor | XR24 | 5888 bytes |

Mesa rounds the width up to 1472 pixels. From the picture on the panel I infer that Samsung's display driver ignores
the declared pitch and reads rows of 1440 pixels: each row slips by 32 pixels. It is an inference consistent with the
photo, not yet checked in the driver's sources (which are published).

**And it would be slow anyway.** Frames granted to an animation (`es2gears_wayland`): 16 per second with sway, 7 with
niri, with one core at 55-90%.

The rule that comes out of it: **a screenshot from the compositor does not prove what is seen on the panel**. At every
change of compositor or of drawing method, check that the pitch is 5760, or ask whoever is looking at the screen.

Other things found in the same round:

- the GPU presents itself to Linux as `/dev/dri/card0` and `renderD128`, driver "amdgpu 3.49.0", device
  `samsung-sgpu`: Samsung's `sgpu` driver derives from AMD's and keeps its interface;
- Podman started by root does not start ("controller `pids` is not available"): the kernel lacks `CGROUP_PIDS`. It
  starts with `--cgroups=disabled`; as an unprivileged user the problem is not there;
- `desktop start` run with the screen off left the backlight at zero: fixed in `desktop.sh` (effective
  from the next probe image);
- the kernel lacks `btrfs` (it has `ext4`, `f2fs`, `erofs`, `overlay`, `fs-verity`, `dm-verity`).

## 19. openSUSE Leap 16.1 as PID 1, and a kernel panic when udev starts (2026-12-28)

Leap 16.1 exists for arm64, also in the immutable form (`appliances/Leap-16.1-Immutable.aarch64-*` on
`download.opensuse.org/distribution/leap/16.1/`). Here the base is tested: a minimal system built on the card
from the image `registry.opensuse.org/opensuse/leap:16.1` with Podman (as root, `--privileged --cgroups=disabled`:
without `--privileged` `rpm` cannot open its database in that container), plus `systemd`, `udev`, `dbus-broker`.
187 MB, 176 packages, in `/srv/leap`. Then the handover of PID 1, as for Debian (section 15).

**It starts.** `systemctl is-system-running`: `running`, no failed unit, `graphical.target` in 9.1 seconds; active
D-Bus, journald, logind, udevd; `unshare -Ur` gives 0; `zypper` downloads from Leap's repositories.

**But at the first attempt the tablet panicked and rebooted**, less than a second after the handover. The
log of the previous boot (`/proc/last_kmsg`) says who and where:

- process `udevadm` (udev's initial round, `udevadm trigger`, which announces every device again by writing to
  its `uevent` file);
- `Unable to handle kernel paging request` in `string()`, called by `add_uevent_var()` in `kobject_uevent_env()`;
- the memory printed by the kernel holds the message being built: `ACTION=add`,
  `DEVPATH=/devices/virtual/dqe/dqe`, `SUBSYSTEM=` and there it stops.

The cause is in the sources of Samsung's display driver (`drivers/dpu/exynos_drm_dqe.c`, `dqe_init_resources()`):

```c
char name[16] = "dqe";
...
dqe_cls = class_create(name);
```

`class_create()` does not copy the name: it keeps the pointer to it. Here the name is a local variable, so after the
function the class name points to a piece of stack that is no longer its own. Announcing that device means
reading that memory: if it has been reused in the meantime a wrong name comes out, if it has been freed the kernel
panics. That is why it does not always happen: repeated twice after a fresh boot (one device at a time, then with the
same `udevadm trigger`), it did not happen. Android does not run into it because its `ueventd` does the round at boot,
when that stack is still there.

Remedies:

- temporary, used for the test: turn the round off (`systemd-udev-trigger.service` to `/dev/null`). The
  system starts but udev does not know the devices, so no graphical session;
- real: one line in the driver (`kernel/patch/video-dqe-class-name.patch`), in the display module that the probe loads
  in place of the stock one (`docs/gpu-study.md`, section 8).

With the probe loading the fixed driver udev's round was turned back on: Leap starts (`running`), udev knows
the devices, `loginctl seat-status seat0` lists the two graphics cards, touch and pen, and GDM starts GNOME
(`docs/gpu-study.md`, section 9).

Measurements taken with Leap running: the pattern `gnome_basic` is 376 packages and 192 MB to download (GNOME 48.8, Mesa
26.0.7); the patterns `gnome` and `immutable_base` exist too. Installed on the card: 560 packages in all, about
an hour (the card is slow), card at 84%.

**A file left by Podman made systemd believe it was inside a container** (found on 2026-12-29). Building the
system with `podman run --rootfs` leaves an empty `/run/.containerenv` in it. Once the system runs, a `tmpfs`
covers `/run` and the file cannot be seen any more; but systemd looks for it at its very first step, before it
mounts anything, finds it on the card and remembers the answer: `systemctl show -p Virtualization` said `podman`,
while `systemd-detect-virt`, which looks later, said `none`. As a "container" systemd left out what a container
manager would have done for it. What showed:

- the mounts were not shared (systemd sets that only on a real machine), so a mount made by a service for the
  session did not show up: an encrypted home opened by `systemd-homed` stayed invisible;
- `securityfs`, `pstore` and the BPF file system were not mounted, and the units that do not run in containers
  were skipped (`systemd-random-seed`, `systemd-pstore`).

With the file out of the way (renamed on the card, from the probe's Alpine, since the running system cannot see
it): `Virtualization` is empty, all the mounts are shared, the same services run plus those above, no failed
unit, and the encrypted home shows up as soon as it is opened. SELinux stays as it was: the kernel has it, the
test system has no policy, nothing is enforced. Debian's root (section 15) did not have the file. Whoever builds a
root this way has to remove `/run/.containerenv` at the end.

## 20. Our builds of vendor modules, loaded by the probe (2026-12-29)

A module with a fix has to be the one loaded at boot: the Bluetooth driver could be swapped afterwards, the video
decoder driver cannot (`docs/hardware.md`, 4.11). The display driver was already replaced (section 19), but that
one comes from the `vendor_boot` ramdisk, where a file of the probe's ramdisk simply takes its place. The other
two live in `vendor_dlkm`, a read-only partition.

The probe's ramdisk now carries them in `/sonda/modules` (`sonda/build.sh` strips them, `sonda/ramdisk.spec`
lists them), and `sonda/super.sh`, before it runs `modprobe` on a directory of modules, mounts each of ours over
the stock file of the same name. Nothing is written; `modprobe` follows `modules.dep` as before, with the stock
dependencies and at the stock moment, and reads our file. The ramdisk grows to 10.9 MB, with 5.9 MB of the
partition to spare.

On the tablet: the log says `exynos_mfc.ko replaced` and `scsc_bt.ko replaced`, 356 modules load as before, the
Bluetooth controller comes up with the driver the service expects (`sinopia-bluetooth` no longer swaps it), and
the decoder announces the capabilities of the patched driver. Android is not touched: it has its own `init_boot`
and reads `vendor_dlkm` as it is.

The image is rebuilt from the same inputs to the same bytes: before changing anything, the probe then in use was
built again from the sources and came out identical to the image on the tablet.

**A third module** (same day). Samsung's battery driver, `sec-battery.ko`, with the standard charge limit
attribute (`docs/hardware.md`, 4.7), comes from the `vendor_boot` ramdisk like the display driver, so it goes
in `lib/modules/` of the probe's ramdisk. Image `2026-12-29-modules-11`, which also has the decoder driver
with two more patches (`mfc-poll-both-queues.patch`, `mfc-decoder-stop-command.patch`). On the tablet: 356 modules as before, the battery reads
as before, the attribute is there and works. Image `2026-12-29-modules-12` has the same module with
one more change of the same patch, no current told while the battery is held at the limit.

## 21. Booting from internal storage

The probe starts Alpine from the card or its own memory image as before. When a
provisioned Sinopia volume is present, it also mounts the selected read-only
snapshot and its writable `/etc`. In this case Alpine starts its USB network and
SSH without starting its Wi-Fi session or compositor. `handover.sh` then moves
the prepared mount tree over the old root for systemd to take PID 1. The probe
keeps its old tree. Alpine keeps its own mount namespace and the USB rescue link. The
running Sinopia system keeps that interface unmanaged in NetworkManager. See
[the storage layout and boot confirmation](image.md#internal-storage-layout).

For rescue, wait for the bootloader warning to clear, then hold **both volume
keys** during early Linux boot while the probe loads its modules and makes the
input devices. Release them once Alpine starts. The key check reads the current
state of the two buttons, so a press released before that check does not select
rescue. Holding both keys while the bootloader is still starting with a cable
connected can enter download mode instead (section 4). If there is no usable
snapshot, Alpine remains available until an operator restarts the tablet.

The manual request in `/sonda/handover` still works. A manual handover keeps
its `/sonda/handover-stay` marker. On an installed boot, the watchdog instead
reads the persistent boot record; systemd confirms in the writable state
subvolume. An unconfirmed attempt is counted across a reboot. To see the
current root and record from Alpine after the handover, enter PID 1's mount
namespace and root:

```sh
nsenter -t 1 -m -r -w -- /bin/sh -c '
    findmnt -no TARGET,FSROOT,VFS-OPTIONS -M /
    findmnt -no TARGET,FSROOT,VFS-OPTIONS -M /etc
    btrfs subvolume get-default /
    cat /var/lib/sinopia/boot/boot
    journalctl -b -u sinopia-confirm-boot.service --no-pager
'
```

On the tablet, check the volume-key timing with and without a microSD card,
the USB SSH link before and after PID 1 moves, the greeter and confirmation,
and automatic rollback after two deliberately unconfirmed boots. The VM can
check the mounts, boot records and snapshot selection, but has no Samsung
keys, USB gadget, watchdog or panel.

# To do

The single list of what is still open. Each entry says where the explanation lives. It is updated when an entry
closes or a new one opens.

## Direction (set on 2026-12-28)

- **Desktop: GNOME**, on an **immutable distribution**. **Base chosen on 2026-12-29: openSUSE
  MicroOS (Tumbleweed) with GNOME**, which is Aeon built by us for arm64 (`docs/image.md`); **started on the
  tablet from memory on 2026-12-29**, GNOME 51 on the GPU (`docs/image.md`, section 6). **Installed on the internal storage the same evening** (for speed), in place of
  Android's data: `docs/image.md`, section 7. What was checked on 2026-12-28, before the choice: openSUSE Leap 16.1 exists for arm64, also as an immutable image, and ships GNOME 48, which
  is getting old; Tumbleweed is not immutable, MicroOS is, Aeon does not exist for arm64; Fedora Silverblue exists
  for arm64.
- **The tablet's GPU must work under Linux.** Done on 2026-12-28 (`docs/gpu-study.md`).
- **Name: Sinopia.** See the [license terms](../README.md#license). **Language: English** from
  2026-12-28 on.
- **A complete system, as Bluefin is for Fedora** (2026-12-29): the drivers and codecs the base
  lacks, a careful choice of programs (libadwaita ones, GNOME's suggested ones, the ones that suit a
  tablet), Bazaar, updates by themselves. Proposal and open points in `docs/image.md`; it brings the
  choice of the base back, and the first thing to try is a Flatpak program with our GPU driver.

From here, in order:

1. **GPU: works** (`docs/gpu-study.md`). Vulkan with `radv-xclipse` built here, OpenGL with Zink, GNOME on the
   panel with no copies thanks to the patched display driver. The desktop reached 57 to 75 frames a second on
   the 90 Hz panel because Samsung's scheduler left the compositor on slow cores; with a floor on its
   utilisation (`session/`, `docs/hardware.md` 4.12) it reaches 85 to 89. Left: hands-on evaluation;
   the same favour for the program in front, as Android does; battery cost; single frame times; and a tidy way
   to ship driver and configuration (a package).
   **GNOME Shell crashes inside the driver now and then** (four times in three days; the one of 2026-12-29
   was the destruction of a Vulkan object through a bad handle, `vk_object_base_finish`, `docs/hardware.md`
   4.8). The next one leaves a core in `/var/lib/sinopia/cores` (`crash/`): read it with `sinopia-backtrace`
   and find which object and who destroyed it. A driver built with line numbers (`-g`, same commit) would
   also say where; build it when the stack is not enough.
2. **Distribution: chosen** (see above). The MicroOS tree booted from memory (see `docs/image.md`, section 6). The test system is still openSUSE Leap 16.1: it boots as PID 1 and runs
   GNOME 48 (`docs/boot-probe.md`, section 19); the kernel has `btrfs`; networking is NetworkManager's since
   2026-12-28. The MicroOS Btrfs layout is in `image/provision.sh`. Still to try on the tablet: SELinux,
   a real user and the first-boot settings.
3. **Room for the system.** Done on 2026-12-29: MicroOS on internal `userdata`, starting by itself, with a
   transactional update and a return to the previous snapshot tried (`docs/image.md`, section 7). Left: the
   rescue keys (both volume keys held), with and without the card, which need hands on the tablet; a first
   user; the timer that fetches the Flatpak programs; rebuilding the installed system with the fixes found
   that evening (or installing the same packages with `transactional-update`). **The slowness shows in use**: on 2026-12-28 GNOME Settings stalled when switching panels quickly while a
   package installation was writing to the card; in those minutes the system was waiting on the disk half of the
   time (`/proc/pressure/io`, "full" at 49%). With the card idle, 36 panel switches by command, 0.3 s apart:
   Settings and gnome-shell always answered in under 50 ms, no GPU errors; and a hands-on test confirmed that the
   stalls were gone, except a short one on the Printers panel (CUPS is not installed, so the panel waits for a
   service that is not there). The tool is `tools/watch-gnome.sh`.

## Kernel

- **How long this kernel lasts** (first step agreed on 2026-12-29). The tablet
  originally ran Samsung's 6.6.50, with the vendor drivers built against it. Three steps, in
  order of cost:
  1. *Move up inside 6.6*: build our kernel from a newer level of the same series (Android's
     `android15-6.6` branch, or Samsung's sources of a later firmware, which are sources and not firmware:
     nothing of One UI 8 or later is written to the tablet). **Done on 2026-12-29: 6.6.165 is in `BOOT_A` and in use**
     (`docs/kernel-study.md`, section 13). Left: put the four modules built for it into the probe, and repeat
     the move when the series moves (`kernel/uprev.sh`).
     Boot and module loading with the stock set were tested in section 13. Upstream keeps 6.6 until December 2027 as
     projected today (kernel.org, extended in February 2026); the end date of Android's branch was not found.
  2. *Bring back single changes* from later kernels where a program needs them. Check the stable and
     Android histories first. [Ladybird's mapping fix](ladybird-study.md) is already in our tree.
  3. *A mainline kernel* as a second track, not a switch: first find out what the official kernel has for
     the Exynos 1580 and whether it boots here to a console on the bootloader's framebuffer; then one
     driver at a time, with Samsung's kernel staying the one for daily use. What stays whatever the
     kernel: everything above it (session, sound tuning, sensors, browser, packages, tools, the probe and
     the flashing tools). What is tied to Samsung's drivers and would be redone: the patches in
     `kernel/patch/` and the parts of our services that speak their private interfaces.
     The [mainline study](mainline-study.md) tracks the upstream series, device tree, test and estimates.
     On 2026-12-29 we built a Linux 7.4 candidate with a built-in board description and a console counter.
     Its memory window was compared with the live map the same day and holds (study, section 3).
     **Tried on the tablet the same evening: Linux 7.4 starts, writes on the screen and counts** (study,
     section 6); the loader's watchdog resets it every 79 s, and the way back to download mode is the
     keys, since that kernel has no USB. Next: the watchdog, a log that survives a reset, USB. Keep
     Samsung's kernel for normal use and Android.
  What no kernel of ours updates: the bootloader, the secure world, the modem and the Wi-Fi and Bluetooth
  firmware, which stay at the firmware on the tablet (AYH3) by the decision not to go past One UI 7.

From the study in `docs/kernel-study.md`.

Our kernel has been in `boot` since 2026-12-28 (section 11 of the study).

**Full kernel candidate.** Since 2026-12-30 Sinopia occupies `userdata`. The `full` preset brings back the
options below with a matching module tree for Linux. It uses the two existing boot partitions and a module
archive on `userdata` or the Alpine card. For the laptop checks, first boot and return procedure see section 14
of the kernel study. The previous kernel still uses the stock interface. The counts below are from the separate
configuration trials in section 5.

R02 reached the watchdog reset with the full kernel. Offline replay found CRC mismatches in the old
protected modules before the probe starts. R03 routes those two requests to the rebuilt modules and
checks the packed load order. Check R03 with the previous kernel first, including its cache snapshot,
then try the full kernel with hardware recovery available. The archive is the same as before. A
persistent log for a stall before Samsung's DSS starts remains open.

| What is missing | Options | What it is for | Stock modules rejected |
|---|---|---|---|
| Process-count limit and per-group device access | `CGROUP_PIDS` `CGROUP_DEVICE` | systemd's `TasksMax`, container limits | 235 of 282 |
| nftables | `NF_TABLES` and family | recent firewalls, container networks (iptables is there today) | 194 |
| Per-group CPU limit | `CFS_BANDWIDTH` | systemd's `CPUQuota`, containers' `--cpus` | 29 |
| Text console on the screen | `VT` `FB` `DRM_FBDEV_EMULATION` | text screens without a graphical session | 4 |

Other kernel items:

- **Virtual machines with more than one CPU.** With two virtual CPUs the tablet crashes: the limit is in Samsung's
  hypervisor, not in the kernel (`docs/boot-probe.md`, section 16). To be studied separately, starting from the
  crash log.
- **Samsung's certificate in our kernel**, instead of turning off GKI module protection (`MODULE_SIG_PROTECT`):
  the stock modules would show up as signed again.
- **Kernel to be redone at every firmware**: it is valid for build `AYH3`. The tablet stays on One UI 7.
- **Full rebuilt module tree:** verify loading, the boot guard and the hardware checklist from section 14 on
  the tablet.
- **Browser playback on Sinopia** ([study and protocol](browser-video-study.md)).
  Keep native GNOME Web first. On Sinopia, in Web 51.3, two VP9 1080p30 trials showed
  422 frames without drops in about 14 seconds each, WebKit on video6.
  The Flatpak showed the same count without a decoder holder at 5.24 times
  the CPU cost. Test the two local GL branches from `gpu/flatpak-gl.sh`
  with the runtime's Zink, verify the renderer in portal children, then
  check MFC access separately. Repeat across the image's Flatpaks. Keep
  the BTI service off for Tumbleweed 2.54.5-2.1 (PAC only in the inspected
  RPMs). Check the image's missing web helpers and compare MSAA and
  G_DEBUG independently on affected pages. Repeat the browser matrix
  after updates and check sound, seek, canvas and adaptive streams.
- **Hardware video decoding works with GStreamer** (`docs/hardware.md`, 4.11): H.264, HEVC and VP9 up to 4K
  at 60, with seeking, through seven patches to the decoder driver that the probe loads in place of the stock
  one; `playbin3` picks the hardware by itself and through OpenGL 4K at 60 reaches the screen whole. Left, in
  order of use: a film with sound watched by a person in GNOME's video player (it uses the hardware, and at
  60 frames per second it shows nearly all of them since the compositor runs on the fast cores); GNOME Web (`web/`) plays H.264, HEVC and VP9 in hardware from a test page and an adaptive stream up to
  4K, but three things about real pages are open (`docs/hardware.md`, 4.11, "Three things found with real
  pages"): multisampled drawing sends Zink's blitter into itself (switched off for WebKit, cause not
  found, other programs may meet it); a page that copies the film's picture into a canvas no longer
  ends its process, with GStreamer's OpenGL library rebuilt with a patch of ours (`video/gstgl.sh`,
  package `libgstgl-1_0-0` release `.sinopia1`): an update of the distribution's package will take it
  away without a word, so the patch has to go upstream (report sent on 2026-12-29,
  <https://gitlab.freedesktop.org/gstreamer/gstreamer/-/work_items/5582>, text and patch in
  `docs/upstream/gstreamer-gl-yuv-dmabuf-as-2d-texture.md`: follow it; Mesa's half is written, not sent,
  `docs/upstream/mesa-zink-yuv-dmabuf-no-modifiers.md`, and Mesa's `main` seems to settle NV12 and P010
  since October 2026, not in a release yet) or the system needs a package source of its own;
  the Leap YouTube embed failed near 45 seconds in three engines.
  Separate it from the direct site's error after pause. Trace the next
  request, player and MSE state, quality changes and audio clock using the
  [two reproductions](browser-video-study.md#two-youtube-failures-to-reproduce-separately).
  The first Leap trials used software in Firefox and Chromium. Later Sinopia trials
  proved H.264 hardware decoding in Firefox and ungoogled Chromium on the R09
  stateful node. The owner checked the picture in both. The trial browsers stay
  installed on the tablet by the owner's decision. Use the [video trial table](video-trials.md)
  for HEVC, VP9, pause, seek and adaptive playback. [Repeat the Ladybird tests](ladybird-study.md#test-order-for-the-coordinator)
  on 6.6.165 before changing the kernel. FFmpeg works with VP9 (two more
  patches), but Leap's build has no wrapper for H.264 and HEVC: a player built on it (mpv) is to try with
  another build. Report GStreamer's IS_MUTABLE warning in the V4L2
  plugin (`docs/hardware.md`, 4.11). Check which
  colorspace the driver gives for the decoded frames (GStreamer logs "unknown
  colorspace 0" more than once). Test V4L2 source change events for Chromium
  and FFmpeg. Other open questions include the compositor taking the
  decoder's frames itself (Zink gives no modifiers for the YUV dma-buf formats: a patch to Zink, or a newer
  Mesa); 10 bit and HDR, interlaced streams, a change of size inside a stream, VP8; the encoders, minding that
  GStreamer's plain names (`v4l2h264enc`) fall on the "on the fly" node and that what that node does with a
  standard client is unknown. The driver restarts the tablet on any fault of the memory protection unit
  (`__mfc_dump_info_and_stop_hw`): the one known way in is closed, the handler is as Samsung wrote it. The hang in GStreamer's seek when a driver's planes are longer than stride times height is theirs
  to fix too (`gst_v4l2_buffer_pool_flush` holds the pool's lock while a discarded buffer is given back): the
  report was sent on 2026-12-29, <https://gitlab.freedesktop.org/gstreamer/gstreamer/-/work_items/5581>
  (text in `docs/upstream/gstreamer-v4l2-seek-deadlock.md`): follow it. Samsung's camera nodes answer `VIDIOC_QUERYCAP` with a kernel warning
  each, every time GStreamer lists its devices.
- **The kernel variant `video` now also carries the Bluetooth patch**: its name no longer says what it is;
  `kernel/modules.sh` and `sonda/build.sh` use it by that name.
- **Android on our kernel**: boots, plays sound and turns Bluetooth on; camera, modem and long use are left.
- **Podman as root on the previous kernel:** `CGROUP_PIDS` is missing and it needs `--cgroups=disabled`.
  Try normal cgroups and a bridge network with the full kernel.

## Video in the system image

The installed test setup proved the browser path. These pieces still need to go into a reproducible image.

- Include the R09 stateful `exynos_mfc.ko` in the boot probe's module set and retain the legacy decoder used by GStreamer and GNOME Web.
- Install the udev rule for the stateful MFC node from [the image configuration](../video/config/mfc-stateful/).
- Include the matching xclipse GL extensions in the Flatpak installation and apply the driver environment and per-application overrides.
- Install the FFmpeg ABI 61 libraries built with the V4L2 M2M path, expose them read-only to Firefox, and carry the tested Firefox preferences.
- Apply the stateful V4L2 options from `chromium-v4l2.flags` to ungoogled Chromium. Verify launch, rendering and decoder use with a normal profile after an image boot.

## Hardware not working yet, or untested

The status of each feature is in the table in `README.md`; what is missing, component by component, and the
proposed order are in `docs/hardware.md`. In short:

- Rotation: follows the tablet in the hand, 0.7 s after it is held the new way (`ROTATE_AFTER_S`); the
  direction is right on all four sides (2026-12-29). GNOME does not animate the turn.
- **Touches missed** (2026-12-29, with a paper-feel screen protector): better with the mode
  Android offers as "touch sensitivity" (`glove_mode,1`). `input/sinopia-screen-input`
  now sets it at start and each time the screen comes back: the controller logs "Glove mode change to 0"
  when its firmware is reloaded (seen), and takes the mode again 12 ms later. If it is not enough: watch the
  driver's per-touch lines during the gesture.
- **Sound after a pause** (2026-12-29): at full volume nothing distorts; a small crackle when a
  film is paused and resumed, and once the sound of the test film went away for some seconds and came
  back (the film has a beep every two seconds, no longer silence). The player logged "clock problem"
  14 s after its start. Not explained.
- Speakers: music plays through PipeWire with the DSP's effect parameters set as on Android and the "warm"
  equaliser chosen by ear. To do: full volume (the level is halved because it distorted before; is that
  enough?), more than one piece of music, and a measuring microphone to turn the guess into a correction; a
  limiter would allow more level than a fixed cut. Still different from Android's recording:
  `TAS25XX_ALGO_DIGITAL_GAIN` and the amplifiers' calibration. Then: what the speaker protection does at high
  volume, the `TDMError` 0.85 s after every start from closed, the other routes. **To be heard:** the start of
  a sound after silence, now that the speakers' route is set when the sink opens (`docs/hardware.md`, 4.9).
- **Automatic brightness and unlock.** Covering both bezel sensors brought the single GNOME reading to 0.4 lux. A
  90 s brightness run logged 450 panel samples and a 92→300 transition. Cover/uncover timing is still open.
  A separate 450-sample run measured four screen-on to unlock intervals of 6.6–8.4 s including user input.
  Record presentation timing and run the [reversible comparisons](desktop-feel.md#unlock-comparisons)
  before changing the compositor, sensor filter or dimming policy.
- Microphones: both record through PipeWire ("Microphones"), 40 dB of gain and a limiter. To do: judge a voice
  by ear with the limiter, find which microphone is where, and for calls what Android does besides the gain:
  noise suppression and echo cancelling (PipeWire's echo-cancel module with WebRTC is installed, not tried).
  The image needs `lv2-swh-plugins`, added by hand to the test system.
- Disk encryption: the tablet has no TPM, and with the bootloader unlocked Samsung's secure world refuses its
  keys, so there is nothing to bind an automatic unlock to. Choose with the distribution: LUKS for everything
  with the passphrase typed on screen before boot (as postmarketOS does with `unl0kr`), or only the home
  directory encrypted and opened by the login password (systemd-homed). A FIDO2 key over USB-C works with both.
  The preferred option is the second (2026-12-29): one password, typed at the login screen. Tried on the test system the
  same day: Leap 16.1 has the `systemd-homed` package, and on this kernel a LUKS home (AES-XTS, btrfs inside) is
  created in 37 s, opened in 2-3 s, closed, and refused with a wrong password. Writing was as fast as on the
  bare card (3.4 against 3.7 MB/s: the card is the limit). The home did not show up at first, because
  systemd took the test system for a container: fixed (`docs/boot-probe.md`, section 19). Not tried: logging
  in to it from the login screen (PAM), resizing, and a fingerprint or FIDO2 key. The kernel lacks the
  user-space crypto interface (`CRYPTO_USER_API_*`): cryptsetup worked without it.
- Bluetooth: a headset pairs and plays music. Its microphone needs the voice link
  through the audio DSP (`bt-sco` routes). Try a keyboard, check Wi-Fi alongside.
- The test system was installed without the desktop portal: dark style and accent colour were saved but no
  program followed them. Fixed by hand on 2026-12-29 (`xdg-desktop-portal`, `xdg-desktop-portal-gnome`); the
  image has to carry both (Flatpak needs them too). The test user had no password and could not
  get past its own lock screen; it has one now (a test password) and the power key locks it. The key locks at
  once, whatever `org.gnome.desktop.screensaver lock-delay` says; whether to honour a grace period remains
  open. Also added by hand for the tests: `decibels`, `vocalis`, `lv2-swh-plugins`, `gstreamer-utils`,
  `gstreamer-plugins-bad`, `strace`, `gdb`, `showtime` with `gstreamer-plugins-rs` and `python313-gst`, `ffmpeg-7`,
  `systemd-homed` (left stopped); test videos in `/root/video-test`, and one with sound for a person to watch,
  `Videos/sinopia-test-1080p60-sound.mkv` in the test user's home (FFmpeg's `testsrc2` and a beep every two
  seconds, 30 s, H.264 at 1080p and 60 with Opus).
- Screen off and on (`docs/hardware.md`, 4.8): confirmed in the hand, lock included. Left: a long press (power
  menu); double tap to wake, which the touch driver supports, as an option. The kernel logs several lines per
  touch and loses messages.
- Suspend (`docs/hardware.md`, 4.9): what refused it is found and removed (the audio DSP, kept powered by the
  speakers' route), and the kernel's suspend tests pass at every level. Left: a real suspend **on battery, with
  the cable out** (reach the tablet over Wi-Fi, `rtcwake -m mem -s 30`) and its wake-up sources; no suspend
  while a charger or a computer is plugged in, as on Android; then letting GNOME suspend again on battery, and
  deciding what the power key does. While the speakers or the microphones are in use the tablet now refuses to
  suspend, as Android does (a lock held by `sinopia-audio`).
- WirePlumber no longer looks for cameras (`audio/50-sinopia-video.conf`): its questions to Samsung's 25 video
  devices filled the kernel's log with warnings. Take the file away when a camera works.
- The load average sits near 14.6 with the tablet idle. It is not load: Samsung's secure-world driver keeps a
  dozen kernel threads (`tz_worker_thread/N`, `tz_iwsock`, `tz_iwlog_thread`, `tzdev_iw_events_thread`) in
  uninterruptible sleep, and those count. Do not read the load average on this tablet.
- GNOME Shell ended with a segmentation fault twice while being used (2026-12-28 19:54 and 23:24 UTC); the
  session closes and the login screen comes back, where the test user cannot log in (no password, restart the
  display manager). No core was kept either time; since 2026-12-29 they are, as files (item 1 above).
- **Modem: 5 GHz and the SIM.** The loader reached ONLINE, but the confined radio trial lost it after about 17 s.
  Passive reading saw three unanswered requests on channel 35. Mobile service and 5 GHz Wi-Fi remain open.
  The secure-world daemons reached Ready with the driver at step 4a. At step 4b, `vaultkeeperd` started
  but the native service timed out and `steady` was absent from the sandbox. R21 adds a read-only boot
  inventory and a diskless VM test. A further tablet trial needs a separate owner decision.
  [Android trials](android-trials.md) and [modem study](modem-study.md).
- Turning the panel back on after really powering it off: today the power key only turns off backlight, touch and
  pen (`docs/boot-probe.md`, section 13).
- To be tried with no further work: suspend, USB host mode, USB-C headphones, pen
  and palm rejection under GNOME (Xournal++ is installed on the test system for it). GNOME's on-screen
  keyboard works (2026-12-29).
- **Cameras.** The confined stock service produced rear 1280×720 and 4128×3096 I420 frames. R17 produced a
  rear 4128×3096 still in 59 s after exposure and focus settled, and a real front 1280×720 frame in 63 s.
  The rear frame judged in dim light had heavy noise. The service JPEG trial failed and the HAL advertised
  no RAW. Work remains on image quality, capture time and integration with camera applications.
  [Camera trials](camera-trials.md).
- GPS still needs Android services. The [fingerprint reader](fingerprint-camera-study.md) is still untested in the confined runtime.
- `install.sh` puts `sensors/`, `input/`, `audio/`, `bluetooth/` and `wifi/` into a system, builds
  `audio/pcm-hold.c` when needed and enables the services (tried on the test system, 2026-12-29). Left: the GPU
  driver, which has its own two steps (`gpu/radv.sh`, `gpu/install.sh`); a real package once
  the distribution is chosen; trying it on a system that has none of this yet.
- The kernel log grows by some 200 lines (20 kB) a minute with the tablet idle, nine in ten at "info" level:
  sensor hub (`[SHUB]`), watchdog and clock every 5 s, charger, Wi-Fi. It is 97% of the journal, which had reached
  235 MB on the test card. No clean switch was found: the journal cannot filter kernel messages by level
  (`MaxLevelKMsg` is about what it forwards, tried), and these are plain `pr_info` calls. Samsung's Wi-Fi dumps
  are off (`docs/hardware.md`, 4.10), which took a third away. Since 2026-12-29 the journal is capped at
  100 MB (`journal/50-sinopia.conf`), about three days; quietening the kernel itself is still open.
- Charge limit (`docs/hardware.md`, 4.7): 80%, switched through UPower and kept by the
  battery driver's standard attribute. The switch in GNOME's Settings is there and shows the choice
  ("Preserve Battery Health", seen in a screenshot on 2026-12-29). To do: check that the limit holds over
  days, and what the driver does at the limit with the tablet in use.
- `heimdall detect` also answers "Device detected" for the loader's `SEC_UPLOAD` USB function, which is
  up whenever a kernel without USB runs: `tools/flash.sh` should look at the product name (`SAMSUNG USB`)
  before it writes.
- The probe image on the tablet is `2026-12-29-modules-12`, built from the sources as they are
  (`docs/boot-probe.md`, sections 15 and 20).
- The charge limit lives in the test system: while the probe or download mode is up, as during a flashing
  round, the tablet charges without it (95% seen on 2026-12-29, back towards 80% afterwards).
- `audio/sinopia-audio` writes the speaker route with its own table of formats, taken from one recording of
  Android: an ALSA UCM profile generated from Android's files would be the standard way to say the same.
- The panel rules exist twice: `input/` (for any system) and generated by `sonda/desktop.sh` for the Alpine test
  session. Make the test session use `input/` the next time it is touched, or retire it.

## System

- **Password login at the greeter hangs (found 2026-12-30).** GDM 51 accepts the password and logind opens the
  user session, but the session program never starts and the greeter freezes. The kernel in use has no virtual
  terminals (`CanTTY=no`), so logind makes the new session the foreground one at once and the greeter loses the
  screen before it hands over (deduced from the journal, not proven in GDM's code). The full kernel adds
  `CONFIG_VT` and should be the real fix. Until then the tablet uses automatic login, set by hand in
  `/etc/sysconfig/displaymanager` (`DISPLAYMANAGER_AUTOLOGIN`, original kept beside it as
  `displaymanager.before-autologin`); openSUSE's GDM ignores `custom.conf` for this. Remove it when password
  login works, and do not ship it in the image.

- Android is no longer installed (2026-12-29). The reference for what Android does on this hardware is now
  the stock firmware unpacked on the computer and the logs taken before.
- **nftables.** Samsung's kernel has `CONFIG_NF_TABLES` off: `nft` fails, so does anything that wants it
  (firewalld, Podman's bridge networks with netavark's default). Rootless Podman and Distrobox do not need it.
  To do: see whether it can be turned on without changing the modules' interface, as was done for Btrfs.
- Restarting takes about 90 s, waiting for a user session to stop (`docs/image.md`, section 7).
- **Android apps inside Linux** (Waydroid or similar): to be tried. Checked on the running kernel on 2026-12-29:
  binder and binderfs are there (mounting binderfs gives `binder`, `hwbinder`, `vndbinder`), and so are
  namespaces, `veth`, bridge, NAT through iptables, loop devices, overlayfs, erofs, PSI and the BPF device
  control that cgroup v2 uses; nftables is not, so the container's network has to use iptables. Leap 16.1 has
  `lxc` 6.0 but no `waydroid` package in its main repository. Two open points before a first try: room (the
  Android images are larger than what is free on the test card) and graphics (the images bring Mesa drivers for
  the usual GPUs, none for this one: software rendering first, then see whether our Vulkan driver can be built
  for the container).
- Windowed Flatpak applications are untested, and are expected to draw in software until our GPU driver
  is offered to Flatpak's runtimes (`docs/image.md`, section 2).
- After PID 1 is handed over to another system, the Alpine commands that call the probe (`desktop leave`,
  `desktop screen`) no longer find it: a reference to the probe that is not PID 1 is needed
  (`docs/boot-probe.md`, section 17).
- The sway test session (bar and app grid) is superseded by GNOME; its Wi-Fi button is only an indicator.

## Cleanup

- `modetest`, `dmsetup` and `iw` are present twice (probe ramdisk and system): bring them to one place.
- `alpine.sh card-install` copies the system through a second mount that is no longer needed: simplify it the next
  time an installation on a card is tried.
- **Translate to English** what is still in Italian. Done on 2026-12-29: the documents in `docs/`, and the file
  names, comments and messages of `kernel/`, `gpu/` and `tools/`. Left: the name `sonda` (the directory, the
  paths `/sonda/…` inside the ramdisk, the prefix of its log lines, the SSH key and the work folders outside
  the repository), to be changed together with a probe that is built and flashed to try it; the names of the
  kernel variants in the study (`serie`, `sicure`, `nostro`, `dispositivo`, `tutto`), which are also the names of
  the build folders.
- **The new image, after its first start** (`docs/image.md`, section 6): try SELinux permissive, then
  enforcing; a Flatpak program with a window and where it draws; a film (the GStreamer change is to be
  rebuilt for Tumbleweed, if 1.28 still needs it); encrypted home; a transactional update and failed-boot
  recovery with the tablet's drivers; our own logo and background in place of openSUSE's;
  `tools/gnome-shot.py` through the portal for GNOME 51. With the new probe, check that the desktop confirmation matches a usable greeter,
  the rescue keys work and USB SSH survives handover. Keep automatic update and cleanup disabled until then.

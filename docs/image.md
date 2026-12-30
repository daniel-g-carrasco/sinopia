# What Sinopia's image is to carry

Date: 2026-12-29. Section 5 describes how to build the system tree and put it on internal storage.
Section 6 records the first boot from memory on the tablet. The goal is a complete system in the way Bluefin is for Fedora, which is to say a plain immutable
base with everything the base lacks already in it (drivers, codecs), a careful choice of programs, an app
store (Bazaar), and automatic updates. The selected base is openSUSE
MicroOS (Tumbleweed) with GNOME, on the internal storage.

## 1. The layers

| Layer | What is in it | How it is updated |
|---|---|---|
| Kernel and modules | our build of Samsung's 6.6, the vendor modules with our patches (`kernel/patch/`) | today from a computer, with Heimdall: **open**, see section 4 |
| Base system | MicroOS with GNOME | Tumbleweed RPMs in a new root snapshot |
| What the base lacks for this tablet | the Vulkan driver (`gpu/`), our services (`sensors/`, `input/`, `audio/`, `bluetooth/`, `wifi/`, `power/`, `session/`, `journal/`, `crash/`), the fixes to packages (`web/`, `video/patch/`), firmware files | built with the image, with firmware read separately from the tablet |
| What the base lacks for anybody | codecs the distribution leaves out, the desktop portal, fonts, `systemd-homed`, the echo-cancelling and LV2 plug-ins the audio needs | built with the image |
| Programs | Flatpak from Flathub, a first set installed, the rest through Bazaar | Flatpak's own timer |
| Development and command line | a container (Distrobox), Homebrew | by themselves |

## 2. What has to be true before programs come from Flathub

A Flatpak program does not use the system's graphics drivers or its GStreamer: it uses those of its
runtime. Here that touches three things done in the system, none tried inside a Flatpak yet:

- **GPU**: the runtime's Mesa has no driver for this GPU (ours is a fork of RADV outside Mesa), so a
  Flatpak program is expected to draw in software until our driver is offered to the runtimes as a
  graphics extension (`org.freedesktop.Platform.GL.*`), as proprietary drivers are;
- **video**: the hardware decoder is a V4L2 device, which a sandboxed program reaches only with access
  to all devices, and the runtime's GStreamer is the unpatched one (`docs/hardware.md`, 4.11);
- **GNOME Web**: whether the runtime's WebKitGTK has the fault of Leap's on this processor is not known.

Until these are tried, the browsers and players that matter stay packages of the system.

## 3. Programs: candidates

All are on Flathub for arm64 (asked to Flathub's API on 2026-12-29); Thunderbird is not. Chosen for a
tablet: GNOME's own programs and GNOME Circle first (GTK 4 and libadwaita, which fold to a narrow window
and work by touch), then the best program of its kind where GNOME has none. None was tried on the tablet
as a Flatpak. "First set" is what the image would install; the rest is a suggestion in Bazaar.

| Use | First set | Suggested |
|---|---|---|
| App store | Bazaar | Warehouse, Flatseal |
| Web | GNOME Web | Firefox, Chromium |
| Pen and notes | Rnote, Xournal++ | Saber, Iotas, Apostrophe |
| Drawing | Drawing | Krita, Inkscape |
| Reading | Papers (PDF), Foliate (books) | NewsFlash |
| Pictures, video, music | Loupe, Showtime, Decibels | Amberol, Gapless, Clapper, Shortwave, Podcasts, Video Trimmer |
| Office | Text Editor, Calculator, Calendar, Contacts, Clocks, Weather, Maps | LibreOffice, Planify |
| Mail and chat | Geary | Fractal (Matrix), Tuba (Mastodon) |
| Passwords | Secrets | Authenticator |
| System | Extension Manager, Mission Center, Refine, Disk Usage Analyser, Logs, Characters, Fonts | Resources, Pika Backup, Connections, Document Scanner, Impression |
| Terminal | Ptyxis | |
| Small things | | Dialect (translation), Solanum (timer), Blanket (sounds) |

Left out on purpose: Camera (Snapshot), while no camera works; Boxes, while virtual machines are not
tried.

## 4. Open points

- **The base.** Read on 2026-12-29, nothing of it tried on the tablet:
  - *openSUSE MicroOS with GNOME*, which is Aeon built by us: Tumbleweed for arm64 has GNOME 51.2,
    systemd 262, GStreamer 1.28.10 and Mesa 26.2.8, the MicroOS patterns and `patterns-aeon-base`;
    MicroOS images for arm64 are published, Aeon ones are not. Updates are `transactional-update` with
    snapshots; our packages would come from a project on openSUSE's build service, which builds for
    arm64. Rolling: an update can meet our old kernel or our GPU driver badly, so it needs a channel we
    try first.
  - *GNOME OS*: its "Preview" edition (October 2026) follows the stable GNOME 51 and has an arm64 image,
    but GNOME does not call it stable or promise updates for it, and there is no package manager: our
    driver would be built into the image or added as a system extension.
  - *Bluefin*: the Fedora one, "LTS" on CentOS (arm64 too), and "Dakota" on GNOME OS, in beta since
    December 2026 and for x86-64 only as far as found.
  - *Fedora Silverblue* or a bootc image of ours: the shortest way.
  - *Leap 16.1*, the test system: GNOME 48 for its whole life.
  The trial that decides: the first one booted on the tablet as Leap was, with our kernel and driver. It
  needs a card with room (the test card has 0.3 GB free; the two old test systems hold 0.5 GB).
- **Updating the kernel from the tablet.** Kernel and modules sit in the `boot` and `init_boot` partitions,
  written from a computer. An update that brings a new kernel has to write them from the running system,
  with a way back if it does not boot; the partition table has a second slot (`_b`), and whether it
  could serve for that is to be checked.
- **Where the system lives**: the internal storage (2026-12-29). The only place with room is
  `userdata`, 98 GB (`docs/boot-probe.md`, section 12): Android's data, encrypted with keys Linux does not
  have, so taking it means Android no longer starts until its data are erased again, which erases Linux.
  `super` stays as it is: the vendor's modules and firmware are read from it. The way back to a stock tablet
  is the whole AYH3 firmware. The first installation formats `userdata`. Measured on
  2026-12-29, reading only: `userdata` is 98.3 GiB and reads at 380 MB/s, the test card at 40 MB/s; the
  kernel has `btrfs`, `f2fs` and `dm-crypt`.
- **Rebuilt packages** (`libgstgl`, WebKitGTK): each needs its fix accepted upstream or our package source.
- **Android programs** (Waydroid): `docs/todo.md`, "System".
- First start: a real user, language, the 1.5 scale, the charge limit, the on-screen keyboard.

## 5. How it is built and updated

### Build the system tree

Run `image/build.sh` from the repository. It needs Podman and, on amd64, registered arm64
QEMU user emulation. Each run creates a new directory in `~/scratch/work/s10fe-image`
(`S10FE_IMAGE_WORK` overrides it). The outputs are `rootfs.tar.zst`, `packages.tsv`,
`sizes.txt` and `SHA256SUMS`. The archive contains numeric ownership, ACLs and extended
attributes. SELinux is disabled in this build while its policy is tested separately. Use
`image/check-boot.sh <path-to-rootfs.tar.zst>` to unpack a disposable copy and boot systemd
to `multi-user.target` in rootless Podman on the host kernel. The check records the failed
units and their logs. On amd64, if the existing QEMU binfmt handler lacks the open-binary
flag, the check needs a host kernel that supports private binfmt mounts in user namespaces.
It registers the flag in the test container's own namespace so systemd can start its executor
from an open file descriptor.

The build starts from the Aeon installer recipe and its base pattern. The installer targets
x86-64 and the pattern requires the distribution kernel, firmware and UEFI boot tools.
`image/packages` gives the arm64 selection with MicroOS, Aeon's GNOME session and services,
portals, PipeWire and GStreamer, and the additions for Sinopia.
[Aeon KIWI recipe, revision 14](https://api.opensuse.org/public/source/devel:microos:aeon:images/Aeon/Aeon.kiwi?rev=14)
and [Aeon base pattern, revision 27](https://api.opensuse.org/public/source/openSUSE:Factory/patterns-aeon/patterns-aeon.spec?rev=27).
The GNOME Shell package supplies the on-screen keyboard. Flathub is registered at build
time. A first-start timer installs the first set from `image/flatpaks` on the real system
when networking is available. That set can take several gigabytes including its runtimes.

The optional argument to `image/build.sh` is the directory of the unpacked GPU driver that
`gpu/radv.sh` builds: `gpu/install.sh` puts it into the tree, as it does on any system. The
probe still supplies the kernel, fixed vendor modules and `/vendor` firmware. The image
includes the native browser and players from Tumbleweed. Tumbleweed's WebKitGTK is not marked
for BTI, so the service that rewrites it on Leap has nothing to do here and stays disabled.
The GStreamer change for films (`video/`) has not been rebuilt for Tumbleweed yet.

### Internal storage layout

`image/provision.sh` creates a single Btrfs file system on the partition confirmed by the operator.
The file system label is `sinopia`. The paths follow Snapper and the transactional-update `50-etc` plug-in.

| Btrfs path | Where it is mounted | What happens when the root rolls back |
|---|---|---|
| `@/.snapshots/N/snapshot` | `/`, read-only | The selected root has its own `/usr` and RPM database |
| `@/.snapshots/N/snapshot/etc` | `/etc`, writable bind of a nested subvolume | Configuration goes with that root. The update plug-in carries forward changes to `/etc` during an update |
| `@/.snapshots` | `/.snapshots`, writable | Snapper can see and manage the snapshots from each root |
| `@/var` | `/var`, writable | Logs, caches, system Flatpaks and application data survive |
| `@/home` | `/home`, writable | User data and any homed image files survive |
| `@/root`, `@/opt`, `@/srv`, `@/usr/local` | Their usual paths, writable if used | The administrator's files and local software survive |
| `@/boot-state` | `/var/lib/sinopia/boot`, writable | Keeps the last good root and the candidate's boot-attempt record |

Aeon creates the nested `/etc` with `setup-etc-subvol` and sets up the Snapper `root`
configuration. The transactional-update plug-in makes a separate nested `/etc` for the
next snapshot. [Aeon disk script](https://api.opensuse.org/public/source/devel:microos:aeon:images/Aeon/disk.sh?rev=14),
[Aeon configuration](https://api.opensuse.org/public/source/devel:microos:aeon:images/Aeon/config.sh?rev=14),
[`setup-etc-subvol`](https://github.com/openSUSE/read-only-root-fs/blob/ea26e1b/usr/libexec/setup-etc-subvol)
and [Snapper plug-in](https://github.com/openSUSE/transactional-update/blob/v6.2.1/snapper/50-etc).

Run provisioning as root from the running system in RAM, with the deployment
files alongside the script. It accepts a file or `-` for a compressed archive on standard input.

```sh
image/provision.sh --confirm-device /dev/by-name/userdata /dev/by-name/userdata - < rootfs.tar.zst
```

The two device arguments must resolve to the same unmounted partition. The script clears old
file system signatures, formats it and unpacks the archive directly into the shared
subvolumes and the first snapshot. GNU tar restores numeric owners, ACLs and extended
attributes, including file capabilities. Provisioning writes the UUID-based mount table,
creates Snapper's `root` configuration and metadata for snapshot 1, fills in `machine-id`
and marks the default snapshot read-only. The probe mounts its `/etc` read-write before
handover. The recursive bind in `handover.sh` keeps that mount and any mounts already
prepared in a manually supplied tree. The old plain bind dropped those mounts. systemd
mounts the other subvolumes from `fstab`. The probe still supplies `/dev` and `/vendor`.
[Probe handover](boot-probe.md#21-booting-from-internal-storage).

### Select the next root and recover from a failed boot

transactional-update sets the new snapshot as the Btrfs default on success. Its `50-etc`
plug-in prepares a separate writable `/etc` for the new snapshot. The `/etc` entry
follows Aeon's self-bind convention, which the plug-in checks. Tukit 6.2.1 also
requires a root entry while it finalizes the transaction. Sinopia's tukit plug-in
adds a temporary `noauto` entry to that snapshot, sets the finalized snapshot
read-only and removes the entry. The boot service removes the temporary entry
if a reboot interrupted that cleanup. The probe still selects the root.
[Tukit plug-in hooks](https://github.com/openSUSE/transactional-update/blob/v6.2.1/doc/tukit-plugins.md).

1. The probe looks for both the Btrfs signature and the Sinopia label. It checks the
   completed layout on a read-only mount with log replay disabled before opening the
   file system for writes. With any other file system the probe starts Alpine as before.
2. The probe resolves the default's Btrfs ID and checks its path, Snapper metadata,
   read-only property and nested `/etc`. A single record in `@/boot-state` holds
   the last good ID, the pending ID and the number of attempts spent on it. Each handover
   consumes an attempt, recorded by a synced replacement of the record. The first snapshot
   becomes good after the first confirmation.
3. `sinopia-confirm-boot.service` checks the running root ID. It confirms once
   `multi-user.target` is up for a console boot, or once an active Wayland session on
   `seat0` appears when `graphical.target` is up. Checking the lit panel still takes
   a person. The probe restarts an unconfirmed boot after 900 seconds.
4. A candidate gets two attempts. If mounting fails or the attempts run out, the probe
   tries the last good snapshot and resets the Btrfs default to it. When there is no
   usable last good root it leaves Alpine running. Holding both volume keys during
   early kernel boot selects the same rescue system.

Manual transactions use a full systemd reboot via the probe. The image disables tukit
soft reboots and kexec and keeps distribution kernel and bootloader packages locked.
The stock health checker and automatic update and cleanup timers stay masked. The
Snapper root configuration disables automatic cleanup to preserve the running snapshot,
the candidate and the last good one during selection. Automatic updates, snapshot
retention and the compatibility of shared application data across rollbacks remain
open. Kernel updates still follow section 4.

**Virtual machine checks.** An x86-64 KVM guest provisioned a 12 GiB virtual
partition from the same arm64 archive used in section 6. It rejected a missing
or mismatched confirmation and a mounted target. The resulting default was
snapshot 1 with the read-only property. An arm64 Tumbleweed guest reached
`multi-user.target` with that snapshot read-only, `/etc` writable and the
boot record confirmed. An online transactional update installed `ed` in
snapshot 2, which the probe started and confirmed on reboot. Setting snapshot 1
as the default returned to it without `ed`. Two subsequent interrupted boots
of snapshot 2 made the probe restore snapshot 1 as the default. The hardware checks are listed in
[the probe notes](boot-probe.md#21-booting-from-internal-storage).

## 6. The first start on the tablet (2026-12-29)

The archive of that day (`rootfs.tar.zst`, SHA-256 `e57cb253…319ead`) was started on the tablet
without writing it anywhere: the probe was restarted, a `tmpfs` of 4 GB mounted in its namespace
on `/alpine/srv/ram`, the archive streamed into it over USB from the laptop
(`zstd -dc | ssh … tar --numeric-owner --xattrs --xattrs-include='*' --acls -xpf -`, five and a half
minutes, no error, set-user-ID bits and file capabilities kept), and that directory given to the
probe's handover. The tablet has 7.4 GB of memory: the tree takes 2 GB of it.

**It starts.** systemd 262 reaches `graphical.target` in 4.2 seconds, on Samsung's 6.6.50 kernel;
GDM 51 shows GNOME's first-start assistant, and with a user the session comes up. Working at the
first try: Wi-Fi with a saved profile, `zypper` from the tablet, PipeWire with the speaker chain,
the sensor service, Bluetooth powered, the four hardware video decoders listed by GStreamer,
image loading through glycin's sandbox (bubblewrap, as an unprivileged user). The only failed
units were `sshd` (the probe's Alpine holds port 22) and `soft-reboot-cleanup`.

What had to be changed, and is now in the repository:

| Found | Cause | Where it is fixed |
|---|---|---|
| The screen stayed dark, memory went from 0.4 to 6.3 GB in seconds | Mutter 51 draws with the card that has the built-in panel, here the display controller, which cannot draw. It fell back to buffers of the display until the display's address space (3.2 GB) was full. Mutter 48 chose the GPU by itself | `gpu/61-sinopia-gpu.rules` names the GPU with Mutter's udev tag |
| Then every frame was copied on the CPU (`XB24`, pitch 5760 on the panel's plane, one Zink error per frame) | Mesa 26.2 gives Zink to the display controller too, and Zink refuses the GPU's buffer when Mutter hands it over. Mesa 26.0 did not | `gpu/10-xclipse.conf` gives that card `kms_swrast`. After it: `AR30`, pitch 5888, the GPU's buffer shown without copies, as on Leap |
| GNOME's windows did not fit | GNOME picks scale 2; the key that turned fractional scaling on is gone in 51, so a system `monitors.xml` is enough | `session/monitors.xml`, scale 1.5 |
| The compositor's scheduler hint was not applied | GNOME 51 names the session's unit `org.gnome.Shell@user.service`, not `@wayland` | `session/install.sh` installs it for every instance |
| No logo in Settings, flat colour as background | The image installs without recommended packages | Two packages named in `image/packages` |
| SELinux `enforcing` in the image | Never tried on this kernel, and the tree comes without labels. The start above was with `SELINUX=disabled` | `image/assemble.sh` sets that, until the policy is tried (permissive first) |
| The SSH server enabled | MicroOS' preset | `image/50-sinopia.preset` |

For a start from memory the timer that fetches the first programs was masked: they are several
gigabytes. First impression of that session: it feels smoother than Leap from the card. Not
measured. The system was running from memory, which hides the card's slow reads, and GNOME is
three releases newer.

Not tried in this start: SELinux in any mode other than off, Flatpak programs with a window, a
film, the on-screen keyboard, rotation, suspend, an encrypted home, a transactional update. GNOME
Shell 51 no longer takes a screenshot for the owner of `org.gnome.Screenshot`: pictures of the
session now come from the desktop portal (`org.freedesktop.portal.Screenshot`, not interactive),
which `tools/gnome-shot.py` does not do yet.

## 7. Installed on internal storage (2026-12-29)

The same evening the system went onto `userdata`, the 98.3 GiB partition that held Android's
data. Android no longer starts: going back to it means a full stock flash with a wipe
(`docs/first-flash.md`, section 5).

How it was done, with the tablet on the probe from `sonda/` and kernel 6.6.165:

1. The image was started from memory once more, as in section 6, this time with the GPU driver
   and the fixes already inside. GNOME's first-run setup came up drawn by the GPU with nothing
   adjusted by hand.
2. The scripts of `image/` and `sonda/` that `image/provision.sh` needs were copied to `/run` of
   that system, and the archive was streamed from the computer over the USB network into
   `provision.sh --confirm-device /dev/by-name/userdata /dev/by-name/userdata -`. Formatting and
   unpacking took 1 min 46 s; 1.1 GiB used.
3. Restart. The probe found the Btrfs labelled `sinopia`, mounted the default snapshot and handed
   over without anybody touching the tablet.

What was measured or seen on the installed system:

| Test | Outcome |
|---|---|
| Cold start | 32.5 s to the graphical target: 27 s for bootloader, kernel, modules and probe, 5.5 s for systemd |
| Root | `@/.snapshots/1/snapshot`, read-only; `/etc` its nested subvolume, writable; `/var`, `/home` and the others from `fstab` by UUID |
| Boot confirmation | `sinopia-confirm-boot` wrote `265 0 0` (good snapshot, nothing pending) on the first start |
| Wi-Fi | connected on `wlan0` with a profile copied in before the restart |
| `transactional-update pkg install ed` | snapshot 2 created and made default; after a restart the root is snapshot 2, `ed` is there, state `268 0 0` |
| Going back | `snapper modify --default 1`, restart: root is snapshot 1 again, `ed` is gone, state `265 0 0` |
| A snapshot that never confirms | made with the confirmation unit masked. First start: state `265 271 1`; after 900 s without confirmation the probe restarted the tablet by itself; second start `265 271 2`; on the third the probe set the default back to 265 and started it, state `265 0 0` |
| The fixes above as an update | `transactional-update run` installed `e2fsprogs`, `exfatprogs`, `iw` and disabled the failing unit: snapshot 5, state `running`, no failed units |
| First programs | on the first start left alone, `sinopia-flatpaks` installed all 27 programs of the list and 8 runtimes from Flathub in about ten minutes over Wi-Fi; 5.1 GiB used in all |

Found on these starts, and fixed in the repository:

| Found | Cause | Where it is fixed |
|---|---|---|
| NetworkManager tried to connect through `p2p0` and `wlan2` | Samsung's driver creates five interfaces next to `wlan0` and they all look like Wi-Fi cards. The test system had a rule for it that was never written down | `wifi/61-sinopia-wifi.rules` marks them unmanaged |
| GNOME Shell could not start `ibus-daemon` and found no accessibility bus | `ibus` and `at-spi2-core` are only recommended packages | named in `image/packages` |
| `soft-reboot-cleanup.service` failed on every start | it flushes the nftables rules and this kernel has no nftables (`CONFIG_NF_TABLES` is not set) | disabled in `image/50-sinopia.preset`; the kernel option is in `docs/todo.md` |
| No `dumpe2fs`, `mkfs.ext4`, exFAT tools or `iw` | not pulled in by anything | named in `image/packages` |
| The first-run setup ended with "setup failed" | it creates the user with `useradd -G wheel` and there was no such group (`useradd: group 'wheel' does not exist`) | `system-group-wheel`, `fudo` and `fudo-policy-selfauth-wheel` named in `image/packages`; on the installed system the group was added by hand and the packages came as an update, after which the setup created the user |

The system installed that evening was built before the last two rows and got them as an update
(first table, above).

Restarting took about 90 s, most of it waiting for the first-run setup session to stop
(`gnome-session-manager@gnome-initial-setup.service: State 'stop-sigterm' timed out`). Not looked
into; it may be different once a user exists.

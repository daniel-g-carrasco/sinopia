# Starting the modem under Linux

29 December 2026 · Tab S10 FE 5G (SM-X526B), AYH3, rebuilt Samsung kernel

**Try one cold boot without a SIM or a radio service.** I would use a small Linux loader for
that test. There is a public implementation of the same family of boot protocol. It makes
the job much smaller than the name of the proprietary daemon suggests. Keep the original
EFS out of reach, even for Samsung's own programs. For mobile data I would then try
Samsung's radio service in a small Android system and an AIDL client on Linux.

[The three Android tests](hardware.md#410-wi-fi-the-country-and-a-5-ghz-band-that-hears-nothing)
are the evidence for doing this. Wi-Fi still received at 5 GHz after the modem was put back
in reset. It received nothing there when the modem had never started. We do not know which
part of startup matters, or whether starting it without the radio service will be enough.
This is a laptop study. No tests here ran on the tablet.

## 1. How the modem starts

The application processor (AP) runs Linux. The communications processor (CP) runs its own
firmware. Three sources tell us different parts of the story.

* **Driver** below means the [AYH3 sources](kernel-study.md#2-the-sources), under
  `exynos/soc-series/s-android15/drivers/soc/samsung/exynos/cpif/`. The board files below
  are relative to `exynos/device/mx/mx8855/arch/arm64/boot/dts/samsung/`.
  `gts10fe/s5e8855-gts10fe_common.dtsi:18` includes `s5e8855-cp-s5338-sipc.dtsi`.
  Its lines 40–49 select `s5338ap`, the S5000AP controller, shared memory and mailbox
  interrupts. AYH3 overlay 5 agrees at `/fragment@modemif/__overlay__/cpif`.
* **Stock** means the unpacked [AYH3 firmware](firmware-AYH3.md). I read the init files,
  manifests and policy, the ELF interpreter, dependencies, imports and strings, and the
  header of the CP image. Strings show what a program knows how to do. They cannot tell
  us which branches ran.
* **Reference** means the public [cpboot_v3 tree][cbd], commit `4ad6097665af`.
  Follow its [ModAP, SIPC, non-legacy build][bp]. [Version.h][version] says 20221018R1.
  The stock executable identifies itself as CBD v3 **20241202R1**. The steps below
  reconstruct a cold start from that source and the actual kernel interface. They are
  **not a trace of AYH3**. In particular the newer NV checks and minidump option differ.

### What is in radio

Stock `/vendor/etc/init/init.baseband.rc` selects `ss310` and memory for both transfers.
It sets `vendor.cbd.partition` from `radio` and the boot slot suffix. For slot A the
argument resolves to `by-name/radio_a`. [The argument parser][args] adds `/dev/block/`.
The probe makes the equivalent name under `/dev/by-name/` ([common.sh](../sonda/common.sh)).
This is separate from the logical partitions in `super`.

I streamed `modem.bin.lz4` from the AYH3 CP archive through `lz4 -dc` and inspected its
header with `od`. The uncompressed file is 74,068,432 bytes. Its SHA-256 is
`a96c57444e15017dec7a4214f171e09407fcc6c948dcfa16dccf1c3e6c6175fd`.
This identifies the package, without assuming the installed partition ends there.

[Protocol.h][ph] and [Type.h][type] describe a 512-byte directory of up to 16 packed
32-byte entries. Each has a 12-byte name and five little-endian 32-bit words for file
offset, CP destination, length, CRC and a final field giving the count in the first entry.
Here that count is six. These are **derived offsets**, in bytes, relative to the file
and to CP memory after the reference loader masks off the top two bits.

| Entry | Source offset | CP offset | Length | What the reference does |
|---|---:|---:|---:|---|
| TOC | 0 | 0x8000 | 0x410 | Load the full signed region, longer than the directory |
| BOOT | 0x420 | 0 | 0x6030 | Load the CP bootloader |
| MAIN | 0x6460 | 0x10000 | 0x41db890 | Load the main image |
| VSS | 0x41e1d00 | 0xca00000 | 0x4c10d4 | Load the separate VSS region |
| NV | 0 in the NV file | 0x9300000 | 0x100000 | Read the tablet's own nonvolatile data |
| OFFSET | — | — | — | Stop building the transfer list here |

There is an INFO record after those six. Neither it nor OFFSET is a sixth payload.
The VSS destination agrees with the board's CP and VSS regions (lines 609–632).
The [stage builder and transfer loop][modap] explain the mask, stop and source selection.
Check the slot, package match, lengths, bounds and absence of overlap before power-on.
Never substitute the start of the radio image, a blank file or another device's NV for NV.

### One cold start, in order

The ioctl definitions are in `modem_prj.h:45–104,147–153,214–228`. Numbers below are
the command indices with magic `'o'`. Use the header's direction **and** packed size.
`bootdump_io_device.c:240–408` dispatches the calls and falls through to `io_device.c`.
The userspace order comes from [main.cpp][main], [BootDump.cpp][boot] and
[BootDumpModap.cpp][modap], especially lines 36–250 and 434–680.

1. Android starts `cpboot-daemon` as root with supplementary groups including radio.
   The reference [changes to the radio user][util], then adjusts the CP log buffer via
   `/dev/ramdump_memshare` (board line 203). `persist.vendor.cbd.btl_size` starts
   at 64 MiB in the rc file. SET_BTL_SIZE (0x60) takes a pointer to a byte count,
   GET_BTL_SIZE (0x59) copies the count back even though declared with `_IO`.
   `cp_btl.c:btl_set_size` permits one resize and calls secure firmware. The reference
   writes back the property and can fail before boot if that write fails. Stock also
   names SET_MINIDUMP_MODE (0x29, boolean in `io_device.c:170`). Its exact timing is
   unknown. Keep dump collection out of the trial.
2. The reference waits up to 50 times 100 ms for `vendor.cbd.rfs_check_done` from
   the radio service, then **continues on timeout**. Stock cbd and libsec-ril name
   that property. A timeout does not validate the data. The reference writes
   `/sys/power/wake_lock` and later `/sys/power/wake_unlock`. For transfer, open
   `/dev/umts_boot0` read/write, radio read-only, parse the directory and open NV
   as below. The reference [saves and restores crash information][srinfo] through
   GET/SET_SRINFO (0x45/0x46) and files under the log directory. The kernel side
   is in `link_device.c:2806–2868`.
3. GET_CP_STATUS (0x27) returns a state as its result. For a state other than
   OFFLINE the reference first calls POWER_RESET (0x21, pointer to normal mode 0).
   **Stop instead on an unexpected initial state in the first trial.** POWER_ON
   (0x19) sets OFFLINE and does first-time CP initialization if needed.
   See `modem_ctrl_s5000ap.c:455–493,554–618`.
4. Request security with REINIT before transferring anything. Each REQ_SECURITY
   (0x53) takes four packed 32-bit words, mode, two arguments and zero. The sequence
   for the full verification build with the stock VSS options is below. The driver
   translates the offsets and calls secure firmware, including any continuation of
   signature verification (`link_device.c:2174–2212,2274–2355`). The reference
   accepts positive result 11 only for REINIT. Check any such exception against
   AYH3 before relying on it. Stop on failure. Never omit a verification step.

   | When | Mode | Second and third words |
   |---|---|---|
   | Before loading | CP_REINIT (2) | zero, zero |
   | After loading all five regions | CP_CHECK_TOC_SIGN (7) | TOC destination offset, TOC length |
   | Next | CP_VERIFY_VSS (12) | VSS destination offset, VSS length |
   | Last, before starting | CP_BOOT (0) | BOOT length, MAIN length |

5. Between the first and second rows, transfer TOC through NV in table order.
   Seek each source to its own offset. The reference reads up to 62 KiB at a time,
   with an exact final read. LOAD_CP_IMAGE (0x40) takes a packed 28-byte
   `cp_image` containing a 64-bit userspace buffer pointer, then five 32-bit values
   for total stage size, current destination offset, stage file offset, mode 0
   and chunk length. Advance the destination by the bytes sent. The driver checks
   against CP plus VSS space and copies from the pointer. It never seeks or reads a
   partition (`link_device.c:2019–2098,4065`). Complete the other three rows now.
6. The reference reads the SIM count from `/efs/factory.prop` and can write it to
   `/sys/devices/platform/cpif/sim/ds_detect`. Android also sets the module
   parameter from `ro.vendor.multisim.simslotcount`. Check agreement first.
   START_CP_BOOTLOADER (0x22, pointer to normal mode 0) prepares the link, enters
   BOOTING, checks shared offsets and signals the CP. It waits for CP status
   with at most 199 sleeps of 10–20 ms, then sets AP status and active. A timeout
   gives EACCES (`modem_ctrl_s5000ap.c:688–761`).
7. **Two writes on the boot descriptor.** [ProtocolSipc.cpp][sipc] lines 68–90
   and 164–200, [Protocol.cpp][protocol] lines 44–90 and [Protocol.h][ph] give
   the following exchange. Write a little-endian 32-bit BOOT_DONE (0x900d),
   poll for POLLIN for up to 30 seconds, read four bytes and require 0xa00d.
   Repeat for FIN (0x9f00), expecting 0xaf00. Stop on hangup, short I/O, wrong
   response or timeout. These are userspace values. `io_device.c:255–403` handles
   framing and exempts the boot device from the normal IPC ready check.
8. Immediately issue COMPLETE_NORMAL_BOOTUP (0x23). The driver reinitializes its
   completion and waits up to 15 seconds (`modem_ctrl.h:MIF_INIT_TIMEOUT`).
   INIT_START sets up queues and gets PIF_INIT_DONE. PHONE_START checks capabilities,
   starts IPC and signals completion. On success the controller enables the CP
   watchdog interrupt and sets ONLINE. Timeout returns EAGAIN
   (`link_device.c:552–721`, `modem_ctrl_s5000ap.c:763–800`).
9. The reference reads the boot log on a completion error (0x47) or clears it
   on success (0x48). Close the transfer files and release the wake lock. With
   `-d` the reference reopens the status device, sets `vendor.cbd.boot_done`
   and monitors POLLHUP. Without it, a successful boot skips this loop. Error paths
   can collect dumps and retry. A trial should run once. Monitor the read-only
   `modem_state` attribute (`modem_main.c:652`). OFFLINE, BOOTING and ONLINE are
   0, 3 and 4. Stop on reset, crash, watchdog or NV rebuild. GET_CP_STATUS maps
   internal RESET to OFFLINE and changes NV_REBUILDING to ONLINE after sampling it
   (`io_device.c:130–155`). Prefer sysfs to repeated [status calls](../tools/cpif-power.c).

**Why try without rild?** In `link_device.c:rild_ready` SIPC checks that both FMT0
and RFS0 are open. But `cmd_phone_start_handler` completes the wait even if it
withholds INIT_END. Opening the pair later can send INIT_END through `shmem_init_comm`.
So ONLINE without rild is plausible. That state proves neither that the CP has finished
radio setup nor that it will stay up. Do not open the pair just to fool this test.
It would announce a client ready to handle real requests.

### What can change on disk

**EFS holds identity and calibration data. Keep it read-only at the block level and
never give a daemon access to the original.** Separate three questions.

* In the reference, [getNvFd and create_empty_nv][util] open an existing
  `/mnt/vendor/efs/nv_data.bin` read-only. Missing file means an attempt to create
  it, fill it with 0xff and sync it. Failed creation leads to attempted removal and
  failed preparation. Other open errors also fail. A short read aborts transfer.
  An existing readable, complete file needs no write on this path.
* Stock has additional checksum and size diagnostics, a temporary
  `/mnt/vendor/efs/nv_data_temp.bin` path and imports for sync, rename and removal.
  `/vendor/etc/selinux/vendor_file_contexts` labels NV under both EFS paths.
  `vendor_sepolicy.cil:5102–5104,18957–18964` permits cbd to write NV and manage
  some EFS files. **Whether this build writes on a good cold boot, and how it treats
  a refused temporary write, remain unknown.** A read-only filesystem will refuse
  writes. Do not infer either success or safe recovery from the strings.
* Android init changes ownership and mode on `factory.prop`. The stock radio library
  knows the NV file, RFS device, SIM configuration and telephony property files.
  Policy lines 8956–8975 grant rild wider write access. Expect CP requests for
  persistent changes after INIT_END. Log only operation classes and results in a
  trial. If persistence is essential, that feature stops here. Never copy changes
  back. No result here establishes the CP's independent access to storage.

`init.s5e8855_gts10fe.rc` creates `/data/vendor/log/cbd` and `init.vendor.rilcommon.rc`
creates `/data/vendor/secradio` and runs SIM and network configuration. Use private
volatile directories. Stock `fstab.s5e8855` permits checking and formatting EFS.
**Do not run stock mount actions**, including inside a container. Block access to
real Android data, partition aliases, parent disks, device mapper, host logs and
host power control. Do not enable crash dumps, automatic restarts or host policy changes.

## 2. Two ways to get 5 GHz back

Estimates count assisted development sessions including failed trials and review, given
working recovery and intact matching firmware. Scores out of ten favour a short path to
the stated test, control over writes and failures, then reuse. They are judgements.

| Route to ONLINE and three scans | Sessions | Score | Main advantage and risk |
|---|---:|---:|---|
| Small native loader following the public ModAP path | 4–8 | 8 | Can reject missing NV, use only read-only inputs and stop after one attempt. A wrong offset, missed stock check or wrong handshake can reset the tablet. |
| Stock cbd in a private mount namespace with a changed root | 3–7 | 7 | Keeps Samsung's exact transfer and validation behaviour. Needs Bionic, properties, privilege changes and control over retry and dump paths. |
| Same binary in a minimal Halium-style Android container | 7–14 | 5 | Reusable for telephony, more services to isolate before the first measurement. |

**Start with the native loader.** It uses the public code as a specification and shares
the [ABI](../modem/cpif.h) with [cpif-power](../tools/cpif-power.c), the separate tool
for the reset comparison. Check the five transfers against the package offline, including refusal
of every incomplete input. If the stock-only NV check cannot be accounted for or the
exchange differs, stop and compare with isolated cbd. Do not iterate through guesses
on hardware. The [J7 replacement][j7] is precedent for separating boot from RIL on
another model. Its old ABI and hardware are different.

### What the unchanged binary actually needs

1. [The probe](boot-probe.md) sections 10 and 17 and
   [super.sh](../sonda/super.sh) show a missing piece. The probe maps vendor and
   the two module partitions. [handover.sh](../sonda/handover.sh) passes only
   `/dev` and `/vendor` to the new root. **It does not mount Android's system_a.**
   The ramdisk's `/system` is insufficient. Extend the existing read-only mapping
   for a private root, taking the `system/` subtree of system_a. Never overlay
   the host's root or pass its whole device tree through.
2. Stock `readelf -l -d` on `/vendor/bin/cbd` gives `/system/bin/linker64` and
   `liblog.so`, `libcutils.so`, `libc.so`, `libselinux.so`, `libc++.so`,
   `libm.so` and `libdl.so`. The two vendor libraries libcutils and libc++ are
   present. The former also needs libbase. `dump.erofs` on system_a shows liblog
   and libselinux there, and symlinks for the interpreter and libc, libm and libdl
   into `/apex/com.android.runtime`. Provide the matching mounted runtime APEX,
   [linker namespaces][linkerns] and all transitive libraries. Check with
   [linker64 --list][linker] before granting devices. No direct Binder dependency
   appears for cbd.
3. Stock imports property reads and writes and `selinux_android_restorecon`.
   [Bionic][props] uses a shared property area and a [service socket][propwrite]
   for writes. Environment variables cannot replace them. Supply isolated properties,
   including the slot, log buffer size and boot flags, with no route for
   `sys.powerctl` to affect the host. Never fabricate a successful RFS check.
   Keep the real slot count and stock verification settings. The reference parses
   `-o s` as VSS reinitialization and `-o v` as VSS verification. Stock also passes
   `-o m`, absent from this parser. Minidump support is a clue, not proof of its meaning.
4. Match device permissions (`/vendor/etc/ueventd.rc`), UID changes, file contexts,
   property labels and wake locks. A chroot alone neither isolates devices nor
   supplies Android init. Restrict mounts, capabilities, inherited descriptors and
   ioctls outside the changed root. A container still shares the kernel, including
   SELinux policy. If the binary requires host administration, writable storage or
   unrestricted dump and reset operations, reject that setup.

## 3. The SIM and mobile data

### The two ends of the radio service

**Towards the CP it is Samsung IPC over SIPC5 shared memory.** The alternative
`s5e8855-mx8855-cp-s5338ap-sit.dtsi` is not the board include. Overlay 5 gives
protocol and link type zero, decoded by `include/dt-bindings/soc/samsung/exynos-cpif.h`
in the SoC tree. The board's lines 405–428 and 478–490 declare two formatted channels
(`/dev/umts_ipc0` and `1`), `/dev/umts_rfs0` for file service and up to 30 raw
`rmnet` interfaces. Stock `libsec-ril.so` contains those control paths and
`IpcProtocol41` families for SIM, network, data, RFS, SMS, calls and IMS. Its RIL
version string is 5.0. Transport version, class names and RIL version are separate
facts. None proves the exact command dialect. A present network interface says
nothing about registration or an active data session.

**Towards Android it is split AIDL radio version 3.** In `/vendor/etc/init/`,
`vendor.samsung.rild.rc` runs `/vendor/bin/hw/rild` as radio and restarts cbd when
rild restarts. Suppress this coupling in the trial. Its requested capabilities include
SYS_ADMIN and SYS_TIME. Do not copy those grants to the host. The executable names
`libsec-ril.so` and links `libril_sem.so`. The latter links the NDK Binder library
and V3 radio libraries plus Samsung extensions. In `/vendor/etc/vintf/manifest/`,
`vendor.samsung.hardware.radio_manifest_2_202404.xml` advertises IRadioConfig/default
and slot1 and slot2 for data, messaging, modem, network, SIM and voice. The HIDL
override and IMS entry list no instances. The companion sehradio manifest covers
vendor services. Confirm actual registration before assuming two usable slots.
[AIDL HALs][aidl] use the system service manager on `/dev/binder`. A legacy RIL
socket or HIDL-only client would miss this interface.

### What can be reused

| Evidence read | What it buys us |
|---|---|
| [UBports documentation][ut] on Halium | The device kernel plus a minimal Android hardware layer is an established porting model. Run only the required native services in an isolated LXC-style environment. A generic Android apps image gives no assurance of a matching radio HAL. |
| [Sailfish oFono plugin][ofono], [configuration and service discovery][plugin], [client list][clients], [libgbinder-radio][gbinder] | The plugin has an explicit AIDL path. It expects six services per slot and makes IMS optional. Set `Device=/dev/binder` and `InterfaceType=aidl` in the Settings section of its private `/etc/ofono/binder.conf`. Set ExpectSlots to what actually registers. It defaults to hwbinder. Use the matching oFono fork and libraries. Test V3 parcel compatibility and callbacks. |
| [SIM][sim], [data][data], [SMS][sms] and [voice][voice] plugin code | Real AIDL calls exist for SIM I/O, setting up and clearing data, sending and acknowledging SMS and call control. This is stronger evidence than a package name. There is no test here of Samsung extensions, audio or IMS. |
| [Older oFono RIL transport][oldril], [Droidian plugin snapshot][droid], [development branch][droidnext] and [VoLTE testing report][droidtest] | The older adapter substitutes Binder for the RIL socket. The Droidian snapshot lists HIDL 1.0–1.5. The development branch handles split AIDL clients. The forum instructions distinguish Qualcomm and MediaTek extensions. They give no evidence of a Samsung IMS extension. Check the exact build. |
| [Replicant library device table in the Lineage mirror][ipc] and [Galaxy S7 port discussion][s7] | The table covers older devices including i9300. The S7 discussion describes boot and the FMT/RFS split. Useful for message families and NV service design. I found no tested S5338AP backend in these sources. |
| postmarketOS [library][pmipc] and [daemon][pmat] packages, [samsungipcd README][proxy], [ModemManager control ports][mm] | The packaged prototype translates AT to libsamsung-ipc. Its author reports data, SMS and calls and lists missing SIM unlocking. It still needs a working backend. I found no direct driver for this CPIF in ModemManager or oFono. An AT proxy is an option after the backend works. |
| Omamobile [Pixel 6 Pro trials][raven], [Pixel 7 Pro client][cheetah] and [later results][pixels] | The ports report working calls, SMS and data. Their approach includes RAM-only NV, separate boot and radio clients, and on the 7 Pro a stock cbd/rfsd environment and a SIT client. Reuse the order of tests and isolation ideas. The 6 Pro has PCIe, and SIT messages and a separate rfsd cannot be assumed here. |

### Kernel and cost

[config-AYH3](../kernel/config-AYH3) has ANDROID_BINDER_IPC, ANDROID_BINDERFS,
the binder, hwbinder and vndbinder names, ASHMEM, NET_NS, SECCOMP_FILTER, CGROUP_BPF,
EROFS, overlayfs, loop, veth and bridge. [safe.fragment](../kernel/fragments/safe.fragment)
adds USER_NS, PID_NS, IPC_NS and tmpfs attributes, [sysvipc.fragment](../kernel/fragments/sysvipc.fragment)
adds System V IPC. [uprev.sh](../kernel/uprev.sh) uses the [btrfs variant](../kernel/variant.sh)
for the boot kernel. I checked the earlier btrfs build configuration and the
[reported live checks](todo.md#system). Do not use the video module build as the boot config.
CPIF is external. `mx8855-sec_defconfig` selects EXYNOS_MODEM_IF, SEC_MODEM_S5000AP,
CP_BTL, REINIT_VSS, VERIFY_VSS and packet processing. CPIF Kconfig selects secure boot.

Use one private [binderfs][bfs] instance for Android and the oFono client. The Samsung
tree's `kernel-6.6/drivers/android/binderfs.c:721–735` also creates the configured
devices, as seen on this tablet. Check before allocating any. Two independent mounts
would isolate the clients from each other. Use cgroup v2 device filtering and verify it.
The optional [cgroup fragment](../kernel/fragments/cgroup.fragment) changes module
compatibility ([kernel study](kernel-study.md)). No kernel rebuild appears necessary.

| Route after boot | Data and SMS | Calls and eSIM | Sessions to first data | Score |
|---|---|---|---:|---:|
| Samsung rild plus Sailfish oFono over AIDL | Best chance with a physical SIM. Test SMS separately, including whether the operator requires IMS. | Call signalling plausible. Audio routing and operator IMS unresolved. Try an already enabled profile only later. | 8–16 | 8/10 |
| Same isolated rild with a small direct V3 client | Good fallback if service discovery works but the plugin cannot read a response. Must implement indications, registration, data and later SMS. | Same IMS and audio risks plus more client work. No profile manager. | 12–24 | 6/10 |
| Open SIPC backend plus oFono or ModemManager, directly or through an AT proxy | New FMT/RFS handling, SIM, packet context and SMS mappings. No Binder needed. | Voice, IMS and eSIM would be separate ports. | 25–50+, possibly blocked | 3/10 |

**Try the first row.** Keep one owner of IPC and RFS. Give Android only the device
nodes it needs and the same disposable NV view as the loader. Bring up its own property
service and servicemanager, SIM configuration and rild. Check for additional vendor
services, carrier files and permissions as they are requested. Give the Linux client
only the shared Binder endpoint. Keep a single owner of routing, DNS and MTU. If the
radio service must configure interfaces itself, isolate that network and export the
connection deliberately. Otherwise leave the reported rmnet link to the Linux host.
Use [oFono's context settings][context], including IPv6, instead of assuming DHCP.

Allow another 2–5 sessions for two-way SMS, 5–12 for basic voice and audio if supported,
and a separate feasibility review for IMS. An enabled eSIM might present as another
SIM. [Profile management][esim] needs eUICC access and a local profile assistant.
Do not download, change or remove profiles in these trials. No route is ready for
emergency use. Losing a required NV change on reboot would rule out daily use under
the current storage policy.

## 4. Trials for the coordinator

Run locally in Bash on the tablet under Samsung Linux with admin rights. Read the
expected result before each command and stop at the first discrepancy. Start cold
without a SIM or active profile. Treat the CP as a live radio even without a SIM.
No flashing is needed. The only internal partitions this project may ever change are
INIT_BOOT_A and BOOT_A. Never use Android's fstab, run repair or grant write access
to EFS, radio or userdata. Keep output local and report only states, counts and errors.

### The loader

[`sinopia-cpboot`](../modem/sinopia-cpboot.c) opens regular radio and NV files read-only.
It checks the AYH3 directory, the five ranges in the correct order, the CP and VSS
boundaries, overlaps and the exact NV length. It accepts a trailing INFO record as
metadata, checks its file extent and loads only TOC through NV. Check the package
digest separately in step 3. The loader does no offline signature or NV checksum
verification. The kernel checks the signed regions during the real boot.

```sh
aarch64-linux-gnu-gcc -O2 -Wall -Wextra -Werror -static \
    -o sinopia-cpboot modem/sinopia-cpboot.c
```

Stage that binary at `/run/sinopia-cpboot` on the tablet. `check RADIO NV` prints
the plan. `boot -n DEVICE RADIO NV` also reads the planned payloads and prints the
boot sequence without opening DEVICE. `boot DEVICE RADIO NV` checks again before
opening DEVICE, makes one attempt and logs one result per step. The loader closes
its descriptors on exit and leaves the modem as it is. `status DEVICE` prints the
same numeric state as `cpif-power DEVICE status`. Prefer sysfs for observation,
because the ioctl can mask RESET and change NV_REBUILDING.

| Exit code | Meaning |
|---|---|
| 0, 1, 2 | Success, status command failed, usage error |
| 3, 4, 5 | Input check failed, boot device open failed, status failed or was not OFFLINE |
| 6, 7 | POWER_ON, REINIT |
| 8–12 | Load TOC, BOOT, MAIN, VSS, NV, respectively |
| 13–16 | Verify TOC, VSS, BOOT, then start the bootloader |
| 17–19 | BOOT_DONE write, poll, read or validation, respectively |
| 20–22 | FIN write, poll, read or validation, respectively |
| 23 | COMPLETE_NORMAL_BOOTUP |

Every nonzero security result stops the attempt, with one exception: REINIT may answer 11.
Stock cbd gets that answer on this tablet, logs `IOCTL_CHECK_SECURITY fail (0xb)` and goes
on (Android's log, 2026-12-29), and the older reference accepts it too. A positive driver
result is logged with errno 0. The loader always uses the full VSS path. It leaves out stock's newer NV
checks and repair path, property and dump handling, and `-o m`, whose meaning
and relationship to minidump remain unknown. The caller must keep the system
awake during the attempt. The loader needs neither a user change nor the
absent `/dev/ramdump_memshare` node.

The laptop checks cover the actual packaged image with synthetic NV and the call
sequence against a fake driver. They do not establish that the real NV passes
stock's checks, that secure firmware accepts the sequence, that the modem replies,
reaches or stays ONLINE, or that Wi-Fi starts receiving at 5 GHz.

### 1. Check what survived handover

These checks need no new software from this project. Stop on a missing node, an
unexpected state or a writable EFS device. Do not open IPC or RFS.

```sh
cat /sys/devices/platform/cpif/modem_state
cat /sys/devices/platform/cpif/sim/ds_detect
stat -Lc '%n %F' /dev/umts_boot0 /dev/umts_ipc0 /dev/umts_rfs0
stat -Lc '%n %F' /dev/by-name/efs /dev/by-name/radio_a
blockdev --getro /dev/by-name/efs
findmnt -rn -M /vendor -o FSTYPE,OPTIONS
zgrep -E '^CONFIG_(ANDROID_BINDER.*|USER_NS|PID_NS|IPC_NS|CGROUP_BPF)=' /proc/config.gz
```

Expect OFFLINE, three character devices, two block devices, EFS read-only flag 1 and
read-only vendor. The coordinator observed these on 29 December 2026 with kernel 6.6.165,
along with `ds_detect=2` and no `/dev/ramdump_memshare`.
[super.sh](../sonda/super.sh) locks EFS in the Wi-Fi path only.
If the flag is zero, stop and fix the probe's precondition first. Do not clear the flag.

### 2. Establish the baseline

Wait for the usual [Wi-Fi setup](../wifi/sinopia-wifi) and have a second receiver
confirm a nearby 5 GHz signal. Run the scan command three times in the same position.
An error or no reception on either band is an inconclusive scan.

```sh
set -o pipefail
iw reg get | grep 'country '
iw dev wlan0 scan | awk '$1=="freq:" {a+=($2>=2400 && $2<2500); b+=($2>=5000 && $2<5900)} END {print "2.4 GHz",a+0,"5 GHz",b+0}'
```

### 3. Prepare the two read-only inputs

Stock AYH3 `/vendor/etc/fstab.s5e8855:30` and `fstab.s5e8855_16k:28` both name
ext4. Keep the block flag set and mount explicitly with `ro,noload` to prevent
journal replay, as described in the [ext4 documentation][ext4]. Stop if EFS is
mounted already, needs recovery, has errors or cannot be identified as clean.
The commands use Bash, e2fsprogs, util-linux and GNU coreutils.

```sh
S10FE_OUTER_MNT=$(readlink /proc/self/ns/mnt) \
    unshare --mount --propagation private bash --noprofile --norc
```

Run steps 3–5 in that new shell, using an unused `/mnt`. Its private mounts go away
on exit. Check that swap is inactive for the loader's working buffer as well as the
files in [noswap tmpfs][tmpfs]. Keep the staged NV on the tablet and in RAM only.

```sh
{
set -euo pipefail
umask 077
ulimit -c 0
test "$(readlink /proc/self/ns/mnt)" != "$S10FE_OUTER_MNT"
if findmnt -rn -M /mnt; then exit 1; fi
test "$(wc -l < /proc/swaps)" -eq 1
test ! -L /run/sinopia-cpboot
test -x /run/sinopia-cpboot
test "$(cat /sys/devices/platform/cpif/modem_state)" = OFFLINE
kit=/run/sinopia-radio-kit_R09
(cd "$kit" && sha256sum -c SHA256SUMS)
mount -t tmpfs -o noswap,nodev,nosuid,noexec,mode=0700,size=96M tmpfs /mnt
sh "$kit/modem/android-root.sh" inputs /mnt
}
```

The same helper stages EFS and the radio image in trial 6. Here it copies only NV
from EFS and checks its size. It checks the SHA-256 of the package-length prefix
of the potentially padded radio partition. A missing, damaged or unexpected input
ends the test.

### 4. Prove confinement before power-on

Use [bubblewrap][bwrap] to start from an empty root. This command gives the loader
its two inputs and the static executable, drops capabilities, and leaves sysfs,
procfs, host storage and host sockets outside. Keep stderr on the local console.
The same function supplies the 100-second deadline in step 5.

```sh
sandbox() {
    timeout -k 2s 100s bwrap --unshare-user --unshare-ipc --unshare-pid \
        --unshare-net --unshare-uts --die-with-parent --new-session --cap-drop ALL \
        --clearenv --chdir / --dev /dev \
        --ro-bind /run/sinopia-cpboot /cpboot \
        --ro-bind /mnt/radio.bin /radio --ro-bind /mnt/nv.bin /nv "$@" </dev/null
}
sandbox -- /cpboot check /radio /nv
sandbox -- /cpboot boot -n /dev/umts_boot0 /radio /nv > /mnt/plan
cat /mnt/plan

head -c 511 /mnt/radio.bin > /mnt/short-radio.bin
if sandbox -- /cpboot check /radio /absent; then exit 1; else test "$?" -eq 3; fi
if sandbox --ro-bind /mnt/short-radio.bin /short -- /cpboot check /short /nv; then
    exit 1
else
    test "$?" -eq 3
fi
```

Require the five regions and all security calls from section 1. The two negative
checks must fail before any device access. Only proceed on a confirmed AArch64
little-endian system. From the reviewed dry-run trace of this binary, build the
classic BPF allowlist for just its six ioctl request numbers. Bubblewrap applies
the policy to the worker in step 5. This uses Python only to prepare the filter.

```sh
test "$(uname -m)" = aarch64
python3 -I - <<'PY' > /mnt/cpboot.bpf
import errno
import re
import struct
import sys

requests = sorted({int(x, 16) for x in re.findall(
    r'\bioctl=(0x[0-9a-f]+)\b', open('/mnt/plan', encoding='ascii').read())})
if len(requests) != 6:
    raise SystemExit('unexpected ioctl list')

# Linux seccomp_data offsets for arch, syscall number and ioctl's request.
# AUDIT_ARCH_AARCH64 = 0xc00000b7, __NR_ioctl = 29.
program = [
    (0x20, 0, 0, 4), (0x15, 1, 0, 0xc00000b7), (0x06, 0, 0, 0x80000000),
    (0x20, 0, 0, 0), (0x15, 0, len(requests) + 2, 29), (0x20, 0, 0, 24),
]
for i, request in enumerate(requests):
    program.append((0x15, len(requests) - i, 0, request))
program += [(0x06, 0, 0, 0x00050000 | errno.EPERM), (0x06, 0, 0, 0x7fff0000)]
sys.stdout.buffer.write(b''.join(struct.pack('<HBBI', *insn) for insn in program))
PY
sandbox --seccomp 3 -- /cpboot check /radio /nv 3</mnt/cpboot.bpf
```

The separate checks for the stock Android binaries and their property service are
in [trial 6](#6-radio-services-still-without-a-sim).

### 5. One start, then the same scans

After reviewing the device-free runs and the ioctl list, put a second local console
on the kernel log and watch the state during boot and during scans. Stop the
foreground attempt if the log shows a crash, reset, watchdog or NV rebuild.
Use only the boot node. FMT, RFS and dump nodes stay outside the sandbox.

```sh
dmesg --follow-new | grep --line-buffered -Ei \
    'IOCTL_(GET_CP_STATUS|POWER_ON|REQ_SECURITY|LOAD_CP_IMAGE|START_CP_BOOTLOADER|COMPLETE_NORMAL_BOOTUP)|First init|power is down|return_value=|security_req\(\) error|Invalid args|BOOT copy_from_user fail|cp_status=|ap_status=|cp_status is not set|NO data in RXQ|INIT_START|PIF_INIT_DONE|PHONE_START|T-I-M-E-O-U-T|cpif.*(crash|reset|watchdog|NV_REBUILDING)'
```

Run this once in the preparation shell. On any failure the shell exits and discards
the private mounts. Record the last step and error. The loader issues no recovery
calls. After a failure return to a cold Linux boot before any further trial.

```sh
test "$(cat /sys/devices/platform/cpif/modem_state)" = OFFLINE
test "$(blockdev --getro /dev/by-name/efs)" = 1
test -c /dev/umts_boot0
sandbox --dev-bind /dev/umts_boot0 /dev/umts_boot0 --seccomp 3 -- \
    /cpboot boot /dev/umts_boot0 /radio /nv 3</mnt/cpboot.bpf
test "$(cat /sys/devices/platform/cpif/modem_state)" = ONLINE
exit
```

| Step | Look for in the AYH3 kernel log |
|---|---|
| Status and power | `IOCTL_GET_CP_STATUS` at debug level, then `IOCTL_POWER_ON` and `First init` on first initialization. Stop on `Not first time, but power is down` or `cal_cp_init error`. (`io_device.c:130–155`, `modem_ctrl_s5000ap.c:455–493`) |
| REINIT and each verification | `IOCTL_REQ_SECURITY` and `return_value=0`. Stop on `security_req() error`, or any other result. (`bootdump_io_device.c:307–319`, `link_device.c:2275–2353`) |
| Five transfers | `IOCTL_LOAD_CP_IMAGE` at debug level, with no `Invalid args` or `BOOT copy_from_user fail`. Use the loader's five results if debug is off. (`bootdump_io_device.c:321–329`, `link_device.c:2019–2098`) |
| Bootloader and two exchanges | `IOCTL_START_CP_BOOTLOADER`, nonzero `cp_status`, `ap_status=1`, sysfs BOOTING. Use the loader for both ACKs because the driver has no success marker for each reply. A failed read can log `NO data in RXQ`. (`modem_ctrl_s5000ap.c:688–761`, `io_device.c:440–482`) |
| Completion | `INIT_START`, `PIF_INIT_DONE`, `PHONE_START`, sysfs ONLINE. The first messages can arrive while the final handshake is finishing. Stop on `T-I-M-E-O-U-T`. `INIT_END` may be withheld with FMT and RFS closed. (`link_device.c:552–721`, `modem_ctrl_s5000ap.c:763–800`) |

With ONLINE confirmed, repeat step 2's scan three times under the same conditions.
If ONLINE but deaf, try a normal Wi-Fi restart from the local console and repeat.
Do not interrupt a session that depends on Wi-Fi.

```sh
nmcli radio wifi off
nmcli radio wifi on
iw reg get | grep 'country '
```

For the separate reset comparison after a successful boot and the scans, use
[`cpif-power`](../tools/cpif-power.c) once if staged at `/run/cpif-power`.
The loader has already exited. Keep other CP clients stopped.

```sh
/run/cpif-power /dev/umts_boot0 off
cat /sys/devices/platform/cpif/modem_state
blockdev --getro /dev/by-name/efs
```

Repeat the scans. `power_off_cp` asserts reset without directly assigning OFFLINE
(`modem_ctrl_s5000ap.c:496–516`). The state alone cannot confirm physical reset.
Record whether reception survives.

Use [trial 6](#6-radio-services-still-without-a-sim) for the comparison with the
stock services and real RFS handling.

### Outcome of trials 1 to 5 (2026-12-30)

Run on the system installed on internal storage (`image.md`, section 7), kernel 6.6.165, no SIM,
from a cold start each time.

| Trial | Outcome |
|---|---|
| 1 | as expected; no `/dev/ramdump_memshare`, which stock cbd does not find under Android either |
| 2 | 7 to 10 networks at 2.4 GHz, none at 5 GHz, three scans, country IT |
| 3 | EFS clean, mounted `ro,noload` with the block flag set, `nv_data.bin` of 1 MiB copied to memory, EFS unmounted; the first 74,068,432 bytes of `radio_a` have the package's digest |
| 4 | plan and dry run as in section 1; both refusals with exit code 3; the filter of six ioctls built and accepted |
| 5, first attempt | stopped at REINIT: secure firmware answered 11. Android's log from the same tablet shows stock cbd getting `IOCTL_CHECK_SECURITY fail (0xb)` at the same call and going on, with the same five transfers and the same three verifications. The loader now accepts 11 there |
| 5, second attempt, after a cold start | every step succeeded: the three verifications answered 0, both replies came (0xa00d, 0xaf00), `modem_state` went OFFLINE, BOOTING, ONLINE in 3 s and stayed ONLINE. EFS flag still 1 |
| Scans with the modem ONLINE | still none at 5 GHz, three scans; the same after turning Wi-Fi off and on |

**So loading and starting the modem is not what Wi-Fi needs.** While ONLINE with nobody on the
other side, the modem repeats PHONE_START and the driver withholds INIT_END (`init_end_cnt:0`).

One more test was made, against the advice in section 1 and knowing it: a program opened
`umts_ipc0` and `umts_rfs0`, answered nothing and noted what arrived. The driver sent INIT_END at
once. Nothing arrived on either device, and 14 s later the modem reported CP_CRASH_EXIT. The crash
reason was not read. 5 GHz did not come back in that state either. A restart cleared it.

Stock Android heard 5 GHz. The Linux tests so far establish that starting the CP
alone was insufficient. Trial 6 asks whether completing startup with the real radio
service changes reception.

### 6. Radio services, still without a SIM

On 30 December 2026 the coordinator verified `prepare`, `init` and
`binder` natively on Sinopia. R04 stopped on chmod after changing the
owner of the radio directories. R05 passed that step, but the property
area was inaccessible to the workers. R06 fixed the property mask and its
Bionic preflight passed. The two stock configuration helpers and rild then
crashed at the same CFI check in libdl. R07 corrects the linker configuration.
The R07 device-free run reached the expected absent-CPIF checkpoint on the
tablet: both helpers exited 0 and rild exited 255 after `Modem boot failure`.
The coordinator confirmed that R08 passed through `services` with the CP
OFFLINE. Its hold announcement reached the terminal after teardown. The
coordinator skipped the R08 cold start. R09 adds a live marker, checks the
image table before allowing CBD and checks registration at two points.
R09 has only been tested on the laptop.

1. On the laptop, take the `system/` subtree from the extracted `system_a` and use
   the existing extracted vendor. Unpack only the Bionic runtime and i18n APEX
   payloads. The paths below use a fresh directory. `debugfs` may report that it
   could not change file ownership as an ordinary user. Step 2 checks the result.
   Expect an executable linker in runtime and `libandroidicu.so` in i18n. Stop
   on a missing file or an unexpected payload format.

   ```sh
   set -eu
   fw=$HOME/scratch/work/s10fe-firmware-AYH3/super
   base=$HOME/scratch/work/s10fe-radio-android
   mkdir -p "$base"
   work=$(mktemp -d "$base/ayh3.XXXXXXXX")
   nice -n 19 ionice -c3 timeout 180s fsck.erofs --no-preserve \
       --extract="$work/system-a" "$fw/parts/system_a.img"
   for apex in runtime i18n; do
       mkdir "$work/$apex"
       unzip -p "$work/system-a/system/apex/com.android.$apex.apex" apex_payload.img \
           > "$work/$apex.img"
       debugfs -R "rdump / $work/$apex" "$work/$apex.img" > "$work/$apex.extract" 2>&1
   done
   test -x "$work/runtime/bin/linker64"
   test -f "$work/i18n/lib64/libandroidicu.so"
   ```

2. From the repository, run the three laptop checks. The root is a private tmpfs
   with read-only mounts and a separate network. It has no CP devices and no
   block devices. Each check exits and discards its mounts. `probe-init` uses an
   empty rc, a private boot command line and a temporary file as its kernel log
   sink. `probe-binder` supplies only a Binder node from its own binderfs.

   ```sh
   set -- "$work/system-a/system" "$fw/vendor" "$work/runtime" "$work/i18n"
   modem/android-root.sh link "$@"
   rc=0; modem/android-root.sh probe-init "$@" || rc=$?; printf 'init probe %s\n' "$rc"
   rc=0; modem/android-root.sh probe-binder "$@" || rc=$?; printf 'Binder probe %s\n' "$rc"
   ```

   | Check | Requirement before the tablet | Observed on the laptop |
   |---|---|---|
   | Bionic `linker64 --list` | All dependencies resolve; each shared library has one instance | R07 exit 0. CBD 11, rild 38, `secril_config_svc` 15, dynamically loaded `libsec-ril.so` 56, servicemanager 21 and `service` 15. The RIL library needs i18n via `libsqlite.so`. The audit permits the system and vendor Binder implementations in the `libsec-ril.so` closure because those are separate ABIs. |
   | `setprop` and `getprop` | A write is visible to a second process | Stock init entered second stage, failed to label the property area and exited with status 6. The test property write returned 1 and the read had no value. |
   | `service list` in the same binderfs | A running private servicemanager answers the client | Native Binder returned protocol 8. Under QEMU user emulation, stock servicemanager got `ENOTTY` from `BINDER_VERSION` and the client timed out (124). This test did not reach servicemanager's SELinux access checks. |

   Stock init uses the Android property service and Bionic's shared property
   area. It treats failed SELinux label writes for that area as fatal, even
   though libselinux reported SELinux disabled for restorecon inside this root.
   Init reads the rc after the failing step. The Android 15 manager
   separately expects a SELinux status channel and a process context during
   construction. Check its AYH3 behavior on native arm64 or on a full-system
   guest before choosing a service manager for the trial. [Android 15 init][secondstage],
   [Bionic property area][propinit] and [servicemanager access checks][smaccess].

#### Device-free native follow-up

In the native tablet probes on 30 December, init created the property area and 345 properties before failing to mount
`/apex` without capabilities. The stock manager reached its access check
with a writable selinuxfs view and no loaded policy. Its own registration
failed there. The native follow-up exercises those two gates inside a private
root with no CP devices. On the first native run of the kit, the i18n payload
exceeded the original size limit. After the coordinator raised that limit,
the read-only mapping and linker checks passed. Init created both property
sockets. Its in-process property updates were refused and its return to the
bootstrap mount namespace failed. R02 passed the namespace setup, parsed the
trial rc and reached `SetKptrRestrict`. It stopped when that action tried to
write into the read-only proc tree. With R03 the coordinator then observed
`six linker checks OK`, `late-init`, the property round trip, the persistent
file in tmpfs, `Found 1 services:` and complete cleanup.

1. With the SIM removed, copy `sinopia-radio-kit_R09.tar.gz` to `/run` on the
tablet, verify its SHA-256 against the R09 record, then run these lines as
root. Keep the same shell and namespace through cleanup. Stop at the first
failure. Before `services`, EFS must already be block-read-only and clean,
with swap inactive. `services` uses its own EFS copy and never supplies CPIF
nodes or the radio image.

```sh
test ! -e /run/sinopia-radio-kit_R09 && tar -xzf /run/sinopia-radio-kit_R09.tar.gz -C /run
unshare --mount --propagation private /bin/sh
kit=/run/sinopia-radio-kit_R09
(cd "$kit" && sha256sum -c SHA256SUMS)
export SINOPIA_KEEP=1
trap 'sh "$kit/modem/android-root.sh" clean' EXIT
sh "$kit/modem/android-root.sh" prepare "$kit/android-selinux.so"
sh "$kit/modem/android-root.sh" init
sh "$kit/modem/android-root.sh" binder
sh "$kit/modem/android-root.sh" services
```

For the bridge probe, replace each of the last two commands with a call
to the function below. Run the whole function in the setup shell. It keeps
the same mount namespace, waits for a new marker, bounds the probe and
checks both exit codes. A stage can only run once per preparation.
`SINOPIA_HOLD` accepts 0 to 120 decimal seconds, defaults to 0 and is
ignored by `radio`. The guest renames `holding` to `held` when the wait ends.

```sh
probe_stage() {
    stage=$1
    marker=/run/sinopia-radio/$stage/report/holding
    test ! -e "/run/sinopia-radio/$stage" || return 1
    SINOPIA_HOLD=60 sh "$kit/modem/android-root.sh" "$stage" &
    child=$!
    probe_status=1
    for tick in $(seq 1 400); do
        if test -f "$marker"; then
            if timeout -k 1 10 /run/s10fe-telephony/delivery_R01/binder-probe \
                --list /run/sinopia-radio/binderfs/binder; then probe_status=0; fi
            break
        fi
        kill -0 "$child" 2>/dev/null || break
        sleep 0.2
    done
    wait "$child" && test "$probe_status" = 0
}
probe_stage binder
probe_stage services
```

Run each stage only after the previous one succeeds. Stop and record the
printed lines on the first failure. The runtime keeps the following gates.

| Stage | Expected |
|---|---|
| `prepare` | Read-only `system_a` through the common super parser, two read-only ext4 APEX payloads and six successful linker and library checks. The payload limit is 64 MiB per archive. AYH3 uses 7,766,016 bytes for runtime and 36,360,192 bytes for i18n. |
| `init` | An isolated user namespace with effective and permitted `CAP_SYS_ADMIN`, `CAP_SYS_CHROOT` and `CAP_CHOWN`. Init's rc restores both APEX paths and linker configuration after its tmpfs mounts. The rc reaches `late-init`. A separate process writes and reads a normal property and verifies a persistent property in private tmpfs while init is alive. |
| `binder` | A fresh instance of the same init setup, plus one node from a private binderfs. Stock servicemanager registers `manager` and `service list` reports at least one service. |
| `services` | Manager still responds. Expect `radio Bionic socket and library mappings: OK` and `radio identity, sockets, Bionic properties and logging: OK`. Then both configuration helpers and rild start with zero CPIF nodes. Both helpers must succeed. After SimConfig, the CP, `ro.multisim.simslotcount` and `ro.vendor.multisim.simslotcount` must all report two slots. UID 1001 must also read `persist.radio.multisim.config=dsds` without any supervisor repair. The output shows worker states, the typed radio keys read as radio before and after the helpers, the radio service count and names, and error excerpts. rild exit 255 qualifies only when its log shows RIL_Init reached, then one of the stock absent-path signatures, then `Modem boot failure`. A closure before RIL_Init, a stall or another exit does not qualify. |
| `clean` | Trial mounts and the device-mapper target are removed. Exit the shell to invoke cleanup. Run `sh "$kit/modem/android-root.sh" clean` in the same shell to clean explicitly. |

The early rc restores the APEX mounts and linker configuration, then sets
`ro.cold_boot_done=true` for the private device tree. There is no ueventd.
The late rc loads persistent properties from the empty guest `/data`,
waits for Android's ready property and signals readiness. The parent
`/proc` is read-only. Its `/proc/sys` subtree is covered by ordinary
tmpfs files for `kptr_restrict`, both mmap entropy settings and
`core_pattern`. The kernel's sysctl files remain outside that view.
The vendor policy-version file in the
guest contains the last version before vendor init subcontexts. This keeps
the unused vendor subcontext and its retry loop out of the trial. The property
service's second socket uses Android GID 1000, which is mapped along with GID
0. Init switches between its own mount namespaces. `setns(CLONE_NEWNS)`
requires `CAP_SYS_CHROOT` and `CAP_SYS_ADMIN` in the caller's user namespace
and `CAP_SYS_ADMIN` in the user namespace that owns the target. A native
laptop test reproduced the refusal without `CAP_SYS_CHROOT` and succeeded
with it. The filter permits only `CLONE_NEWNS` in `setns` and `unshare`.
It rejects namespace flags passed to `clone` and denies `reboot` and
`perf_event_open`. Bubblewrap remains PID 1 and reaps children. Init sees
guest cgroups as unavailable and its perf probe handles denial without
stopping boot. Snapuserd has no first-stage handoff. Keychord init has no
service key combinations to register. [Android 15 security actions][securityactions],
[Android 15 builtins][initbuiltins] and [Bubblewrap process model][bwrapnative].
`CAP_SYS_BOOT` is outside the permitted capability set. No host property
socket, power device or selinuxfs is mounted. [Linux setns rules][setnssys],
[Linux user namespaces][userns] and [Linux reboot rules][rebootsys].

Init starts with umask `022`. Bionic creates its property directories
with mode `0711` and its mmap-backed files with mode `0444` under root
ownership. This lets UID 1001 traverse the directories and read the files.
The trial state and logs still use the host umask `077`. [Bionic property area implementation][proparea].

Stock AYH3 init imports `selinux_check_access` and `getpeercon` through
the dynamic linker. Its internal writes use the init context and synthetic
PID 1. Its own socket connection is identified from kernel peer credentials.
Internal init and verified root peers can write ordinary guest properties.
Both paths deny `sys.powerctl` and `ctl.*`. Android still checks property
types and its write-once rules. After the late rc loads persistent state,
a socket write to `persist.*` can update
`/data/property/persistent_properties`. The entire guest `/data` is backed
by the trial's noswap tmpfs. Servicemanager allows the stock `manager` label and listing. The radio profile
also admits the stock `hal_radio_service` label for AIDL lookup and permits only
Binder UID 1001 to register it. The init shim admits ordinary property writes
from that verified UID in the radio profile. The kernel's SELinux policy
stays untouched. [Android property service][propservice]
and [persistent store][persistentproperties].

Raw logs go under `/run/sinopia-radio` on noswap tmpfs. On failure each
stage prints the last 25 distinct lines from the init kernel-log sink and
the stage log, with identifiers redacted. Guest setup commands report the
failing command, exit code and its own error output. The preload records
the signal, fault address, PC, LR and mapped-file offsets for fatal signals
it catches. No core is needed. A signal such as SIGKILL cannot run the
handler. To collect an additional host syscall trace, prefix the chosen
stage with `SINOPIA_TRACE=1`, for example
`SINOPIA_TRACE=1 sh "$kit/modem/android-root.sh" services`. Use that
invocation in place of the ordinary one. The report lists each traced guest
process killed by a signal, up to 30 recent non-trivial calls and distinct
ENOENT, EACCES and EPERM events. The complete trace stays in tmpfs.
[Linux signal safety][signalsafety] and [strace manual][straceman].

With `SINOPIA_KEEP=1` the mounts
and logs stay available until `clean` while the shell remains open.
Without it a failed stage cleans up after printing its diagnostics. On the
laptop stock init under QEMU user emulation still fails at the property
area. A laptop-only fixture for the label, socket group and thread-count
differences reached `late-init` and wrote the persistent test property.
Native R03 provides the end-to-end property and Binder checks. On the laptop,
R04 starts the native vendor executables under QEMU user emulation and captures
their liblog output. Without a real property service or Binder in that probe,
rild stopped after its startup messages and `SimConfig` reported missing
`factory.prop`. `NetworkConfig` exited 0. The R06 laptop fixture reproduced
the SIGSEGV with the old umask and verified Bionic `getprop` at UID 1001
with the corrected mask. The stock logger completed with no logd, and
its stderr output was captured when redirected. A deliberate AArch64
fault reported PC and LR with offsets. The native laptop exercised the
seccomp notification guard on ordinary harmless devices. QEMU user does
not translate the required ARM64 seccomp operation.

#### Linker namespaces and the first socket

The coordinator's R06 fault was at `libdl.so+0x4144`, called from
`libnetd_client.so+0x5b54`. AYH3 disassembly identifies the shadow read
inside `__cfi_slowpath` and the return from the corresponding call.
On the laptop, an AArch64 Bionic program in the vendor section, as UID
1001, reproduced the same SIGSEGV on its first AF_UNIX datagram socket.
The four vendor dependency lists and the reproducer showed two mappings
each of `libc.so`, `libm.so` and `libdl.so` from the **same APEX files**.
The `/system/lib64` entries for these names are symlinks to the runtime
APEX. The old namespaces loaded the files independently, and only the
first libdl received the CFI shadow from the linker.
[Bionic linker initialization][linkercfi] and [Bionic CFI reader][libdlcfi].

The AYH3 `linkerconfig` binary generated a `[vendor]` section on the
partially reconstructed laptop root using the installed
`/system/etc/linker.config.pb` and the two APEXes. The vendor section
imports Bionic and `libbinder_ndk.so` through an explicit link to the
system namespace. The trial follows the same sharing rule with a runtime
namespace that owns the APEX copies and explicitly imports
`libnetd_client.so` from the system side. The vendor search view points to
the stock files and uses the system copy of the byte-identical
`libc++.so`, plus `libbase`, `libcutils`, `libutils` and
`libprocessgroup`. The ril library loaded with `RTLD_NOW` in that view
on the laptop. Both Binder implementations stay isolated; the system
`libbinder_ndk` uses the system Binder. The vendor Binder's dependencies
include `libapexsupport.so`, resolved via the platform link.
[Android linker namespaces][androidnamespaces] and [LinkerConfig inputs][linkerconfig].

The vendor-section Bionic preflight uses a local AF_UNIX socket and checks
the actual program's maps after creating it. It checks the three Bionic
libraries, the C++ runtime and `libnetd_client.so` under UID 1001. Under
QEMU, the socket succeeded with one mapping of each. The native tablet
remains the test for private Binder and the complete Samsung RIL sequence.

2. Review the `services` output and the radio scripts before the next step.
   Services start in this order: Android init, stock `servicemanager`,
   `secril_config_svc SimConfig`, `secril_config_svc NetworkConfig`, then
   `/vendor/bin/hw/rild` with its stock empty argument list. The stock vendor
   VINTF manifests and service labels are read-only and visible to the
   AIDL manager. AYH3 declares the radio AIDL services there. The first
   test supplies only `/dev/binder`. A failure that names a HIDL or vendor
   Binder dependency is evidence for a subsequent change. The two
   configuration helpers use the order in `init.vendor.rilcommon.rc`.
   They can read `factory.prop` and `telephony.prop` from the RAM copy.
   The radio stage creates a fresh copy from the original EFS.

   Workers run as radio (UID/GID 1001) with zero capabilities. Binderfs
   starts its node at `0600 root:root`. During the two application
   stages the host gives the fresh node mode `0660 root:radio` and creates
   both radio data directories as `0770 radio:radio` in the private tmpfs.
   Bubblewrap creates searchable parent directories for the shared
   runtime inputs. The launcher's access check runs after it drops to
   radio and verifies the property socket, Binder and input file access.
   Bionic `getprop` and `setprop` then round-trip a trial property as radio.
   The native laptop test reproduced the old chmod error with the
   production capability set and verified these permissions with binderfs.

   Stock `liblog` normally sends text to `/dev/socket/logdw`. This root has no logd
   process. The preflight tries Bionic logging with the default logger and
   then requires the test message on stderr with the preload enabled.
   The preload uses the Android logger setter. It writes to each worker's own file in the trial tmpfs, alongside
   stdout and linker errors. `ANDROID_LOG_TAGS` controls severity.
   [Android logging API][logapi].

3. If the device-free checkpoint passes and review is complete, run the
   following once with an OFFLINE modem, swap disabled and no other CP
   loader or client running. Take the baseline from trial 2 first.

   ```sh
   sh "$kit/modem/android-root.sh" radio
   ```

   The original EFS must already be block-read-only and clean. It is
   mounted `ro,noload` only to copy its entire directory tree with
   metadata and then unmounted. The block flag is checked again. Both
   guest EFS paths see the same writable noswap tmpfs copy: `/mnt/vendor/efs`
   is the bind and `/efs` is a symlink to it. Stock mounts a separate
   `sec_efs` at `/efs`; the trial deliberately does not read that partition
   and points both names at the one disposable copy. The top-level
   directory and the stock paths for `factory.prop`, `telephony.prop`, NV,
   the temporary NV file and `mps_code.dat` (top level and `imei/`) are
   prepared for UID 1001 in that copy. AYH3 ImeiManager reads up to three
   bytes from the legacy path and stores a mirror at the vendor root.
   If only a three-byte vendor mirror exists, R09 copies it to the missing
   legacy path in RAM. Its freshness is unknown. The host reports the source
   without printing contents. No file is invented when both are missing.
   The launcher checks that UID 1001 can read the legacy file when present,
   NV and both names of the image before starting CBD.
   CBD sees the verified 74,068,432-byte RAM file at
   `/dev/block/by-name/radio_a` and, as stock `init.baseband.rc` names it,
   at `/dev/mbin0`. Both are read-only binds of that same verified file. No
   disks, userdata, device-mapper control node, real partition aliases or
   host `/sys/power` enter the guest.

   The device list comes from `s5e8855-cp-s5338-sipc.dtsi`,
   `link_device.c:rild_ready` and device paths in `libsec-ril.so`.

   | Node | Purpose |
   |---|---|
   | `umts_boot0` | CBD cold start and status, also named in the RIL library. |
   | `umts_ipc0` | Primary formatted channel. The driver requires it open for `rild_ready`. |
   | `umts_ipc1` | Second formatted channel named by the RIL library. The kit verifies the two-slot board setting. |
   | `umts_rfs0` | RIL file-system channel. The driver also requires it for `rild_ready`. |

   Stock `init.baseband.rc` and `vendor.samsung.rild.rc` both declare
   `class main`, so stock init starts CBD and rild together. CBD then polls
   `vendor.cbd.rfs_check_done` about 50 times at 100 ms and boots with a
   fallback when the flag never arrives. The RIL writes that flag only after
   `Nv::Init` succeeds on the private NV copy. The trial keeps the same
   dependency. It rejects a pre-existing ready flag and allows 30 seconds
   on the uptime clock for a successful read of 1 and positive evidence
   in rild's private log. AYH3 `InitNvOffset` must show row 4 (NV), row 5
   (OFFSET), the OFFSET branch and `End Of TOC(15)` in order. A default
   list, short read, wrong values or missing debug lines stop the trial.
   Only the three private RIL log tags request debug priority during setup.
   The supervisor never writes the ready flag. It rechecks the deadline,
   stop marker and rild PID immediately before launching CBD.
   For slot A the command from `init.baseband.rc` is
   `cbd -d -t ss310 -P by-name/radio_a -bm -mm -B umts_boot0 -D umts_ramdump0 -n /mnt/vendor/efs -o s -o v -o m`.
   The dump argument names an absent node. Dump paths are read-only and
   the guest has no crash-dump helper. The supervisor starts each worker
   once and omits the stock restart actions.

   Seccomp admits read-only CPIF requests for all radio clients. Only
   CBD can request actions through the broker, which takes a separate
   descriptor for the verified boot node and requires OFFLINE at power-on.
   It snapshots user arguments and buffers, permits one normal boot
   sequence gated by stock security checks, and refuses retry, power-off,
   reset, watchdog, panic and dump ioctls. The broker replies to the
   notification with the exact driver result. The driver does the
   firmware verification. [Seccomp filter][seccompfilter] and
   [notification ABI][seccompnotify].

4. Read the host CP state every five seconds and the process, property and
   AIDL samples at 30 and 60 seconds. R09 requires at least 30 seconds
   of observed ONLINE, a fresh ONLINE check, and both samples showing all
   four workers alive, `vendor.cbd.boot_done=1`, IRadioConfig/default and
   the data, messaging, modem, network, SIM and voice services for slot1.
   A booted CP with zero services fails separately from an unconfirmed boot.
   The report includes Android and Samsung radio names. With `SINOPIA_KEEP=1` the guest can stay up through the scans,
   within 180 seconds of CBD startup and 240 seconds of sandbox launch.
   Compare the three scans with trial 2. On loss of ONLINE, a crash,
   NV rebuild, service failure or timeout, end the trial. A watcher
   asks the supervisor to stop on unexpected CP states. This kernel
   watch emits event names only.

   ```sh
   dmesg --follow-new | grep --line-buffered -Ei \
       'PHONE_START|PIF_INIT_DONE|INIT_END|CP_CRASH_EXIT|cpif.*(reset|watchdog|NV_REBUILDING)' \
       | grep --line-buffered -Eio 'PHONE_START|PIF_INIT_DONE|INIT_END|CP_CRASH_EXIT|reset|watchdog|NV_REBUILDING'
   ```

5. Stop rild first and CBD second, then read the CP state and verify that
   the EFS block device is still read-only. Clean in the same shell.
   The watcher has its own 240-second deadline. `stop` checks the supervisor
   exit code, watcher result and CP state. It does not power down the CP.
   If the supervisor has exited with an error, `clean` can still unmount
   the trial. A stop timeout leaves the mounts in place.
   Use a fresh cold boot for a further CP run.

   ```sh
   sh "$kit/modem/android-root.sh" stop
   sh "$kit/modem/android-root.sh" clean
   ```

### 7. Physical SIM and one data session

Only with the owner's agreement on radio use and charges, repeat on a fresh boot with
a test SIM and a known data plan. Use volatile oFono state. Expect presence this time.
Start with automatic data and roaming disabled. Stop on a PIN or PUK request,
roaming, unexpected slot selection or persistent write
requirement. Do not guess credentials. Use the matched oFono unit prepared with
the shared private Binder device. Verify the assigned path and filter the presence
result before going online.

```sh
systemctl start ofono.service
busctl --system tree org.ofono | grep -oE '/ril_[0-9]+' | sort -u
modem=/ril_0
busctl --system call org.ofono "$modem" org.ofono.Modem SetProperty sv Powered b true
gdbus call --system --dest org.ofono --object-path "$modem" --method org.ofono.SimManager.GetProperties | grep -oE "'Present': <true>"
```

Use the actual modem path if it differs. Require `Present` to be true and
`PinRequired` to be none.

```sh
gdbus call --system --dest org.ofono --object-path "$modem" --method org.ofono.SimManager.GetProperties | grep -oE "'PinRequired': <'none'>"
busctl --system call org.ofono "$modem" org.ofono.Modem SetProperty sv Online b true
gdbus call --system --dest org.ofono --object-path "$modem" --method org.ofono.NetworkRegistration.GetProperties | grep -oE "'Status': <'[a-z-]+'>"
```

Wait for home registration. Use a single test context with the operator's approved
APN, entered locally. These commands assume an empty test configuration and no other
connection manager controlling this modem. Check that the context count is zero
before adding a context. Never print the full property dictionaries.

```sh
busctl --system call org.ofono "$modem" org.ofono.ConnectionManager SetProperty sv RoamingAllowed b false
busctl --system call org.ofono "$modem" org.ofono.ConnectionManager GetContexts | cut -d ' ' -f2
busctl --system call org.ofono "$modem" org.ofono.ConnectionManager SetProperty sv Powered b true
context=$(busctl --system call org.ofono "$modem" org.ofono.ConnectionManager AddContext s internet | cut -d '"' -f2)
test -n "$context"
read -rs -p 'APN ' apn
busctl --system call org.ofono "$context" org.ofono.ConnectionContext SetProperty sv AccessPointName s "$apn"
unset apn
busctl --system call org.ofono "$context" org.ofono.ConnectionContext SetProperty sv Active b true
gdbus call --system --dest org.ofono --object-path "$context" --method org.ofono.ConnectionContext.GetProperties | grep -oE "'(Interface|Active)': <('rmnet[0-9]+'|true|false)>"
```

Require Active and the assigned interface. Once the network manager has applied the
returned settings in the right namespace, test with a small approved HTTPS resource.
Enter the returned interface and test URL locally. Require a successful HTTP status
and increasing receive and transmit counts on that interface, then disconnect.

```sh
read -r -p 'Interface ' link
read -r -p 'Test URL ' url
cat "/sys/class/net/$link/statistics/"{rx,tx}_packets
curl --interface 'if!'"$link" --proto '=https' --noproxy '*' --max-time 15 -fsS -o /dev/null -w '%{http_code}\n' -- "$url"
cat "/sys/class/net/$link/statistics/"{rx,tx}_packets
busctl --system call org.ofono "$context" org.ofono.ConnectionContext SetProperty sv Active b false
busctl --system call org.ofono "$modem" org.ofono.Modem SetProperty sv Online b false
busctl --system call org.ofono "$modem" org.ofono.Modem SetProperty sv Powered b false
systemctl stop ofono.service
```

Always disconnect on failure too. Stop the test environment and discard its RAM state.
The [modem][modemapi], [SIM][simapi], [registration][networkapi] and [context][context]
APIs document the calls. Registration, a working route, SMS, voice audio and eSIM
are separate milestones. Leave messages, calls and profile changes out of this test.

[cbd]: https://github.com/LineageOS/android_hardware_samsung_slsi-linaro_exynos/tree/4ad6097665af3796d9d6fd98cfe47d4d5d878e0d/cpboot_v3
[bp]: https://raw.githubusercontent.com/LineageOS/android_hardware_samsung_slsi-linaro_exynos/4ad6097665af3796d9d6fd98cfe47d4d5d878e0d/cpboot_v3/Android.bp
[version]: https://raw.githubusercontent.com/LineageOS/android_hardware_samsung_slsi-linaro_exynos/4ad6097665af3796d9d6fd98cfe47d4d5d878e0d/cpboot_v3/Version.h
[args]: https://raw.githubusercontent.com/LineageOS/android_hardware_samsung_slsi-linaro_exynos/4ad6097665af3796d9d6fd98cfe47d4d5d878e0d/cpboot_v3/Container.cpp
[ph]: https://raw.githubusercontent.com/LineageOS/android_hardware_samsung_slsi-linaro_exynos/4ad6097665af3796d9d6fd98cfe47d4d5d878e0d/cpboot_v3/Protocol.h
[type]: https://raw.githubusercontent.com/LineageOS/android_hardware_samsung_slsi-linaro_exynos/4ad6097665af3796d9d6fd98cfe47d4d5d878e0d/cpboot_v3/Type.h
[modap]: https://raw.githubusercontent.com/LineageOS/android_hardware_samsung_slsi-linaro_exynos/4ad6097665af3796d9d6fd98cfe47d4d5d878e0d/cpboot_v3/BootDumpModap.cpp
[main]: https://raw.githubusercontent.com/LineageOS/android_hardware_samsung_slsi-linaro_exynos/4ad6097665af3796d9d6fd98cfe47d4d5d878e0d/cpboot_v3/main.cpp
[boot]: https://raw.githubusercontent.com/LineageOS/android_hardware_samsung_slsi-linaro_exynos/4ad6097665af3796d9d6fd98cfe47d4d5d878e0d/cpboot_v3/BootDump.cpp
[util]: https://raw.githubusercontent.com/LineageOS/android_hardware_samsung_slsi-linaro_exynos/4ad6097665af3796d9d6fd98cfe47d4d5d878e0d/cpboot_v3/Util.cpp
[sipc]: https://raw.githubusercontent.com/LineageOS/android_hardware_samsung_slsi-linaro_exynos/4ad6097665af3796d9d6fd98cfe47d4d5d878e0d/cpboot_v3/ProtocolSipc.cpp
[protocol]: https://raw.githubusercontent.com/LineageOS/android_hardware_samsung_slsi-linaro_exynos/4ad6097665af3796d9d6fd98cfe47d4d5d878e0d/cpboot_v3/Protocol.cpp
[srinfo]: https://raw.githubusercontent.com/LineageOS/android_hardware_samsung_slsi-linaro_exynos/4ad6097665af3796d9d6fd98cfe47d4d5d878e0d/cpboot_v3/SrinfoSipc.cpp
[oldril]: https://github.com/mer-hybris/ofono-ril-binder-plugin
[j7]: https://github.com/rebehzat/samsung-s310-cbd-replacement/blob/88bbc3689a3b44b990b7a6400a8d7d63b8762930/README.md
[linkerns]: https://source.android.com/docs/core/architecture/partitions/linker-namespace
[linker]: https://github.com/aosp-mirror/platform_bionic/blob/android-15.0.0_r1/linker/linker_main.cpp
[props]: https://github.com/aosp-mirror/platform_bionic/blob/android-15.0.0_r1/libc/bionic/system_property_api.cpp
[propwrite]: https://github.com/aosp-mirror/platform_bionic/blob/android-15.0.0_r1/libc/bionic/system_property_set.cpp
[aidl]: https://source.android.com/docs/core/architecture/aidl/aidl-hals
[ut]: https://docs.ubports.com/en/latest/systemdev/kernel-hal.html
[ofono]: https://github.com/mer-hybris/ofono-binder-plugin/blob/89e78ff2faec474510c995301dd4e6b0717d6613/README
[plugin]: https://github.com/mer-hybris/ofono-binder-plugin/blob/89e78ff2faec474510c995301dd4e6b0717d6613/src/binder_plugin.c
[clients]: https://github.com/mer-hybris/ofono-binder-plugin/blob/89e78ff2faec474510c995301dd4e6b0717d6613/src/binder_types.h
[sim]: https://github.com/mer-hybris/ofono-binder-plugin/blob/89e78ff2faec474510c995301dd4e6b0717d6613/src/binder_sim.c
[data]: https://github.com/mer-hybris/ofono-binder-plugin/blob/89e78ff2faec474510c995301dd4e6b0717d6613/src/binder_data.c
[sms]: https://github.com/mer-hybris/ofono-binder-plugin/blob/89e78ff2faec474510c995301dd4e6b0717d6613/src/binder_sms.c
[voice]: https://github.com/mer-hybris/ofono-binder-plugin/blob/89e78ff2faec474510c995301dd4e6b0717d6613/src/binder_voicecall.c
[gbinder]: https://github.com/mer-hybris/libgbinder-radio/blob/4937906a3d5574333f285dd073a08ece028e9de1/src/radio_instance.c
[droid]: https://github.com/droidian/ofono-binder-plugin/blob/828e0a0300ef46ead1231917ab78d45aee154bd5/src/binder_plugin.c
[droidnext]: https://github.com/droidian/ofono-binder-plugin/blob/group/next/upgrade-gbinder/src/binder_plugin.c
[droidtest]: https://forum.droidian.org/t/volte-and-5g-testing/64
[ipc]: https://github.com/LineageOS/android_external_libsamsung-ipc/blob/6d244414f7c66b0d0f93ef4b34f5276023408016/samsung-ipc/ipc_devices.c
[s7]: https://lists.osuosl.org/pipermail/replicant/2020-September/003016.html
[pmipc]: https://pkgs.postmarketos.org/package/v25.06/postmarketos/x86_64/libsamsung-ipc
[pmat]: https://pkgs.postmarketos.org/package/v25.06/postmarketos/aarch64/samsungipcd
[proxy]: https://gitlab.com/sleirsgoevy/samsungipcd/-/raw/master/README.md
[mm]: https://modemmanager.org/docs/modemmanager/wwan-device-types/
[raven]: https://github.com/omamobile/omamobile/blob/076dd8cf4b34422b65f761f1c19601bff4c16c7d/device/raven/MODEM-PLAN.md
[cheetah]: https://github.com/omamobile/omamobile/blob/076dd8cf4b34422b65f761f1c19601bff4c16c7d/device/cheetah/MODEM-CLIENT.md
[pixels]: https://github.com/omamobile/omamobile/blob/076dd8cf4b34422b65f761f1c19601bff4c16c7d/docs/DEVICES.md
[bfs]: https://docs.kernel.org/admin-guide/binderfs.html
[context]: https://github.com/sailfishos/ofono/blob/4b07c0ce1ac69a5cb833ed69a2558bc56c317cf7/ofono/doc/connman-api.txt
[modemapi]: https://github.com/sailfishos/ofono/blob/4b07c0ce1ac69a5cb833ed69a2558bc56c317cf7/ofono/doc/modem-api.txt
[simapi]: https://github.com/sailfishos/ofono/blob/4b07c0ce1ac69a5cb833ed69a2558bc56c317cf7/ofono/doc/sim-api.txt
[networkapi]: https://github.com/sailfishos/ofono/blob/4b07c0ce1ac69a5cb833ed69a2558bc56c317cf7/ofono/doc/network-api.txt
[esim]: https://source.android.com/docs/core/connect/esim-overview
[ext4]: https://docs.kernel.org/admin-guide/ext4.html
[tmpfs]: https://www.kernel.org/doc/html/latest/filesystems/tmpfs.html
[bwrap]: https://manpages.debian.org/bookworm/bubblewrap/bwrap.1.en.html
[secondstage]: https://android.googlesource.com/platform/system/core/+/refs/tags/android-15.0.0_r1/init/init.cpp
[propinit]: https://android.googlesource.com/platform/bionic/+/refs/tags/android-15.0.0_r1/libc/bionic/system_property_api.cpp
[smaccess]: https://android.googlesource.com/platform/frameworks/native/+/refs/tags/android-15.0.0_r1/cmds/servicemanager/Access.cpp
[userns]: https://man7.org/linux/man-pages/man7/user_namespaces.7.html
[rebootsys]: https://man7.org/linux/man-pages/man2/reboot.2.html
[setnssys]: https://man7.org/linux/man-pages/man2/setns.2.html
[securityactions]: https://android.googlesource.com/platform/system/core/+/refs/tags/android-15.0.0_r1/init/security.cpp
[initbuiltins]: https://android.googlesource.com/platform/system/core/+/refs/tags/android-15.0.0_r1/init/builtins.cpp
[bwrapnative]: https://manpages.debian.org/unstable/bubblewrap/bwrap.1.en.html
[propservice]: https://android.googlesource.com/platform/system/core/+/refs/tags/android-15.0.0_r1/init/property_service.cpp
[persistentproperties]: https://android.googlesource.com/platform/system/core/+/refs/tags/android-15.0.0_r1/init/persistent_properties.cpp
[logapi]: https://developer.android.com/ndk/reference/group/logging
[seccompfilter]: https://docs.kernel.org/userspace-api/seccomp_filter.html
[seccompnotify]: https://man7.org/linux/man-pages/man2/seccomp_unotify.2.html
[proparea]: https://github.com/aosp-mirror/platform_bionic/blob/android-15.0.0_r1/libc/system_properties/prop_area.cpp
[signalsafety]: https://man7.org/linux/man-pages/man7/signal-safety.7.html
[straceman]: https://man7.org/linux/man-pages/man1/strace.1.html
[linkercfi]: https://github.com/aosp-mirror/platform_bionic/blob/android-15.0.0_r1/linker/linker_cfi.cpp
[libdlcfi]: https://github.com/aosp-mirror/platform_bionic/blob/android-15.0.0_r1/libdl/libdl_cfi.cpp
[androidnamespaces]: https://source.android.com/docs/core/architecture/partitions/linker-namespace
[linkerconfig]: https://android.googlesource.com/platform/system/linkerconfig/+/refs/tags/android-15.0.0_r1/

# Getting a satellite fix under Linux

30 December 2026 · Galaxy Tab S10 FE 5G (SM-X526B), AYH3, Sinopia, Samsung kernel 6.6.165

**Feasible with reservations. Try the Samsung GNSS stack with the modem cold and
no SIM first.** The two Android services and the signed receiver image are together
in one vendor APEX. There is a dedicated Exynos GNSS processor with its own boot
interface. The unresolved question is whether Samsung's software can bring it up
and track satellites without the cellular processor (CP), the radio service or
Android's sensor service. A fix with all three absent would settle that question.

The first obstacle I could reproduce on the laptop comes even earlier. The daemon
waited for the end of the Android boot animation. In a controlled test, reporting
that the animation had ended got it as far as reading its configuration. Both the
daemon and the HAL encountered faults in incomplete emulation. **There is no fix
or successful HAL startup to report on this tablet.** I did not contact it.

## 1. What Android starts

The stock paths below refer to the unpacked [AYH3 images](firmware-AYH3.md),
including overlay 5. The kernel paths refer to the [matching sources](kernel-study.md#2-the-sources).
For the board start in `exynos/device/mx/mx8855/arch/arm64/`, for the SoC in
`exynos/soc-series/s-android15/`. Driver file names below are relative to the
SoC's `drivers/soc/samsung/exynos/gnssif/`. The observations about executables
come from ELF headers, symbols and strings unless marked as a test. A string,
import or permission by itself cannot establish a runtime dependency.

### The receiver and the kernel

* Board `boot/dts/samsung/gts10fe/s5e8855-gts10fe_common.dtsi:18–19` includes
  separate CP and GNSS descriptions. Follow `boot/dts/samsung/s5e8855-mx8855-gnss.dtsi`
  and compare `dtbo5.dts:6208–6330`. The block is Samsung LSI **KEPLER**,
  `samsung,exynos-gnss`, with its own PMU controls, ACTIVE, WATCHDOG, WAKEUP and
  SW_INIT interrupts and AP mailbox at `0x11a50000`. The S5E8855 power sequences are
  in `drivers/soc/samsung/exynos/cal-if/s5e8855/pmucal/pmucal_gnss_s5e8855.h`.
  This points to an integrated Exynos subsystem. The evidence says nothing definite
  about the external RF front end. Santa is the software package name and K45 the
  daemon suffix. Neither identifies a separate serial receiver.
* SoC `arch/arm64/boot/dts/exynos/s5e8855-rmem.dtsi:153–180` reserves 6 MiB
  at `0xee000000` for `gnss_rmem`, separate from `cp_rmem` and `cp_rmem1`.
  The first `0x580000` bytes are available for code. The last `0x80000` hold
  RX, TX and registers. The board's BARAC windows also reach mailboxes for the CP,
  power controller, AP, sensor hub and wireless subsystem. A CP mailbox makes
  cooperation possible. There is no CP firmware staging area in that GNSS layout.
* Board `configs/mx8855-sec_defconfig:65–68` selects the external driver.
  In the 4 KiB installation, `/vendor_dlkm/lib/modules/modules.load:28–29`
  loads `gnss_mbox.ko` then `gnssif.ko` (see also `modules.dep:108`).
  The latter contains version GNSSIF-20240624R1, matching `gnssif_version.h`.
  The [probe](../sonda/super.sh) already loads these before handover.
  [Boot probe §§10 and 17](boot-probe.md) explain the mounts and devtmpfs.
  The extra 16 KiB ramdisk is a different set of modules.
* `gnss_main.c:476–566` creates **one** I/O device, channel 0, application SLL.
  `gnss_io_device.c:760–800` registers it as a misc character device.
  Expect `/dev/gnss_ipc`, `/sys/class/misc/gnss_ipc/dev` and the platform
  attribute `gnss_status`. The optional mailbox group includes `mbox/mbox_status`
  (`gnss_keplerctl_device.c:442–465,625`). Leave register dumps alone.
  `/vendor/etc/selinux/vendor_file_contexts:1222,1246–1247` also labels
  `/dev/gnss_boot` and `/dev/gnss_dump`. Neither is a second device created by
  this probe. There is no reason to invent either or to expect a serial `/dev/gnss0`.

### Where the code and settings are

Start at `super` → `vendor_a` →
`/vendor/apex/com.samsung.android.gnss.lsi.santa.signed.apex`.
Its `apex_manifest.pb` gives the mount name. Below, **A** means
`/apex/com.samsung.android.gnss.lsi.santa` inside the guest. The ZIP member
`apex_payload.img` is a 17,481,728-byte ext filesystem. I read it with
`debugfs`. These SHA-256 values identify the files checked on the laptop.

| File | SHA-256 |
|---|---|
| Entire signed APEX | `1fd1e4a73a7352b53208dd3453e6eba01cf627269aaff5be2033dc7005a36efd` |
| A/etc/firmware/firmware_signed_gts10fexx.bin, 936,000 bytes | `111c5c52d4766d5e82f5d8dc0d3572674d197c5d1ea060ab4ae8292b6f89a90d` |

1. `A/etc/init.gps.santa.apex.sh.rc` declares service `gpsd`, class main.
   `A/bin/gps.santa.sh` reads `ro.product.odm.name`. In `odm_a`,
   `/odm/etc/build.prop:9` says **gts10fexx**. The script selects the signed
   file above from 16 images and executes
   `$A/bin/gpsd_K45 -c $A/etc/cfg/gps.santa.cfg -b $A/etc/firmware/firmware_signed_gts10fexx.bin`.
   No separate GNSS partition, CP archive extraction or kernel lookup in
   `/vendor/firmware` is needed for this path. This is Samsung's daemon, unrelated
   to the Linux program called gpsd.
2. The daemon is the likely loader. Its diagnostics cover code loading, firmware
   version comparison and `GNSS_LOAD_FIRMWARE`. The HAL contains some of the same
   code. Confirm the issuing PID and actual order on hardware.
   `gnss_prj.h:41–81` and `gnss_io_device.c:225–361,406–540` define the
   'K' ioctls. LOAD_FIRMWARE takes a size, offset and userspace pointer, copies
   bytes into reserved memory and, with S2MPU, requests firmware verification
   and stage 2 access. The stock vendor_dlkm module imports both
   `exynos_s2mpu_verify_subsystem_fw` and `exynos_s2mpu_request_fw_stage2_ap`.
   LOAD_DATA is a distinct configuration transfer. Keep the exact signed image
   and every stock check. A matching digest alone cannot replace verification.
3. `A/etc/vendor.samsung.hardware.gnss.santa-service.rc` starts
   `sec_gnss_service` in class main, executable
   `A/bin/vendor.samsung.hardware.gnss.santa-service`. The HAL can connect to
   the daemon by Unix stream (`/vendor/etc/selinux/vendor_sepolicy.cil:5669`).
   Both binaries name `@GNSSND`. Expect an abstract socket in their common
   network namespace. Verify the listener before assuming the two are talking.
   Neither rc gives a readiness guarantee or requires rild first.
4. `/vendor/etc/vintf/manifest.xml:13–17,31–35` declares two [AIDL HALs][aidl],
   both version **4**, `android.hardware.gnss.IGnss/default` and
   `vendor.samsung.hardware.gnss.ISehGnss/default`. The service links both
   V4 NDK libraries and imports `AServiceManager_addService`.
   `A/lib64/vendor.samsung.hardware.gnss-V4-ndk.so` also names
   `ISehAGnssRil`, `ISehGnssConfiguration` and `ISehGnssExtra`.
   Start with the standard interface. VINTF does not declare those extensions
   as three more standalone services. Older HIDL libraries also ship in A.

| Stock source | Settings that matter |
|---|---|
| A/etc/cfg/gps.santa.cfg | Signed loading (`use_data_patch=2`), scheduling on, `NmeaBitmask=0x20003FFF`. The constellation bits of `0x602F` select GPS, GLONASS, Galileo, BeiDou and QZSS. No evidence of L5 enabled here. Accelerometer and gyro are configured. |
| A/bin/gps.santa.sh and both A/etc rc files | Silent logging markers under `/data/vendor/gps` select debug or issue-tracker variants. `dev.gnss.silentlogging` and `dev.gnss.silentloggingIssueTracker` trigger restarts. `dev.gnss.initializehal=ON` restarts the HAL. Leave all three unset. Even the normal file has `mem_dump_enable=1` and `soft_dog=9000`. Prevent dumps and automatic retries. |
| /vendor/etc/gnss/ | `gps.cfg` and `ca.pem` compare byte for byte with A/etc/cfg/gps.santa.cfg and A/etc/ca.pem respectively. `hardware_factors.conf` has an SM-X526B spur entry. Keep the directory readable. Do not execute `deleteLogCommands`. |
| /vendor/etc/permissions/android.hardware.location.gps.xml and /system/etc/gps_debug.conf | The XML declares features. The system file has only commented examples, including SUPL. I found no active `gps.conf` or Samsung receiver tuning XML in the extracted vendor, ODM, system and Santa trees. The daemon names `/data/vendor/gps/secgps.conf`. Do not import an old mutable copy. Carrier overlays may supply additional Android defaults. |

### Identities, writable state and properties

The [Android 15 IDs][ids] and the two APEX rc files give these credentials.
The [init parser][groups] takes the first group on each line as primary.

| Process | UID | Primary group | Supplementary groups and stock capability |
|---|---|---|---|
| gpsd_K45 | gps 1021 | system 1000 | inet 3003, net_raw 3004, wakelock 3010, radio 1001, BLOCK_SUSPEND |
| sec_gnss_service | system 1000 | system 1000 | gps 1021 |

`/vendor/etc/init/init.gps.rc:1–20` sets `0660 system:system` on the node and
creates `/data/vendor`, `/data/vendor/gps` and its `sgee` child as
`0771 system:system`. `init.s5e8855.rc:262–269` adds `/data/vendor/log/gps`.
Start with empty volatile directories, including the log parent. Both workers
need access. Expect a PID lock, settings backups, possible almanacs and assistance
cache. Keep the guest property store volatile too.

`/vendor/build.prop:8,46,54` supplies the model, board platform and SoC.
`/system/etc/init/init.gpscommon.rc` mirrors `gsm.sim.state`, `ril.sw_ver`,
`gsm.version.baseband` and `gsm.network.type` to corresponding `vendor.` keys.
Use only actual values if radio is added. `vendor.gnss.psds` appears in the daemon
and `/vendor/etc/selinux/vendor_property_contexts:275`. Lines 54–56 cover
`persist.vendor.gnsslog.` and `vendor.exynos.gnsslog`. No value for these
is established as a prerequisite. The boot animation property is different.

### What ran on the laptop

I used the R06 [sandbox and linker setup](../modem/android-root.sh) in a temporary
shell, with A mounted read-only and a separate linker section for A/bin and A/lib64.
Its search path was A/lib64 then runtime Bionic, linked to the existing platform
namespace. With `linker64 --list` under arm64 QEMU I counted rows containing
`=>`, including the vDSO and repeated names across namespaces.

| APEX target | Rows | Result |
|---|---:|---|
| bin/gpsd_K45 | 18 | system libandroid_net and libnetd_client resolved |
| bin/vendor.samsung.hardware.gnss.santa-service | 33 | system libbinder_ndk and Santa V4 libraries resolved |
| lib64/libwrappergps.so | 27 | includes libsecril-client |
| lib64/gnss_aidl_lib.so | 37 | library present, use at runtime unknown |

I also ran the two executables separately with `qemu-aarch64-static -strace`,
private networking, empty tmpfs data, no property service, Binder or real devices.
The daemon locked `/data/vendor/gps/gnssd.pid` but never opened the configuration
in 48 seconds. In two 10-second controls a temporary test library answered
`__system_property_get` with empty values. It saw **40** reads of
`service.bootanim.exit` in the first. Returning **1** for just that key in the
second gave one read, two opens of the selected config and creation of `gps.bak`,
then SIGSEGV. The HAL alone also hit SIGSEGV. The timeouts returned 124.
No trace established a GNSS device open, successful registration or the cause of
either fault. Use real private Bionic properties on arm64. The daemon's diagnostic
about `sys.boot_completed` is insufficient reason to guess which key it polls.

## 2. Can it work without a modem or SIM?

The shorthand in [the hardware table](hardware.md) and [README](../README.md)
says GPS goes through the modem. Treat that as a hypothesis about startup.

* **Kernel.** `gnss_keplerctl_device.c:246–314` checks the receiver's own OFFLINE
  state, powers it, can wait for SW_INIT, requests security and address remapping
  and sets GNSS ONLINE. See also `pmu-gnss.c:208,268–324`. I found no check for
  CP ONLINE, a SIM, rild or an open CP channel on this path. This does not tell
  us what the signed firmware will do after boot.
* **Daemon.** A/etc/cfg/gps.santa.cfg:35–37 sets `wait_cp_boot_complete=3`. Its comment
  ties the delay to watchdog handling, CP state via `/dev/umts_boot0` and the
  CP mailbox. The daemon contains a retry-limit diagnostic saying it will try
  loading anyway. Three seconds is a guard setting, not a proven total timeout.
  Its aiding mask `0x00020046` selects coarse time, local time and frequency
  aiding, with the CP-time bit clear. The Wi-Fi-only model has its own image in
  the same APEX. These are reasons to try without the CP, never to substitute
  the Wi-Fi firmware.
* **Radio service.** Both executables name `/dev/umts_boot0` and `/dev/umts_ipc0`.
  The daemon names `libwrappergps.so` and RILD entry points, with imports for
  dynamic loading. That library links `libsecril-client.so`, which names
  `VND_Multiclient` and `VND_Multiclient2`. The first also occurs in
  `/vendor/lib64/libsec-ril.so`. Policy permits radio device access and calls to
  rild (`vendor_sepolicy.cil:5415–5424,11739`). Look for a connection attempt
  and whether its failure stops positioning. The [modem tests](modem-study.md#outcome-of-trials-1-to-5-2026-12-30)
  reached CP ONLINE without rild or a SIM, but opening FMT and RFS without a
  handler ended in a CP crash. Do not repeat that experiment.

[Standalone mode][gnssdoc] requests positioning without assistance. Reception of
broadcast satellite data is the target without a SIM, subscription, network or
stored orbit data. SIM identity, serving cell information, operator assistance
and emergency services are outside that target. The CP may still be a hardware
prerequisite. A no-SIM test on a cold boot is the way to find out.

### What Wi-Fi can supply later

Keep network access disabled until the offline test passes. The Android
[location provider][provider] and [network handler][netprovider] illustrate
work normally done above the HAL. These are separate experiments.

| Aid | What to provide without Java |
|---|---|
| Time | Use a Linux clock synchronized over Wi-Fi before the trial. On `gnssRequestTimeCb` send `injectTime` with UTC epoch milliseconds, the matching elapsed time including suspend (`CLOCK_BOOTTIME`, ms) and a defensible uncertainty in ms. A reliable local estimate needs no current data session. If unknown, skip it. [Time contract][gnssdoc] |
| Coarse position | With permission, use a recent independent estimate, with real age and horizontal uncertainty. A network lookup needs data and may disclose local observations. A known local reference need not. Respect `independentFromGnss` on [location requests][cbdoc]. Use `injectLocation` for the independent network estimate, `injectBestLocation` for an eligible fused estimate. Never feed this receiver's GeoClue output back as independent evidence. |
| Predicted orbits | A/etc/cfg/gps.santa.cfg:59–67 sets `Sif_OperationMode=1` and `Sif_UseFwXtraInterface=0`, documented there as daemon-only SGEE downloads. The daemon contains an SGEE downloader, curl and both HTTP and HTTPS strings. A working Android PSDS feed cannot be inferred. If [IGnssPsds][psds] is returned, register the [callback][psdscb]. Only on a supported request with a known matching provider and format, have Linux fetch a bounded, fresh file over verified HTTPS via Wi-Fi and pass its bytes and requested type to `injectPsdsData`. No guessed XTRA files. If SGEE is internal only, it needs separately restricted daemon connectivity or stays off. |
| SUPL | Requires a data path and a compatible server. [IAGnss][agnss] provides `setServer`, callbacks and `dataConnOpen`, `dataConnClosed`, `dataConnFailed`. [IAGnssRil][ril] supplies network state, optional cell reference and subscriber ID requests. The daemon imports [android_setsocknetwork and android_getaddrinfofornetwork][net]. A Linux interface index is no Android network handle. First report data unavailable. A later test could give the private namespace filtered DNS and egress via the Linux Wi-Fi uplink and implement a mapping for the network selection calls. Verify routing, TLS, server policy and callback handling before switching to MS-based mode. If Android connectivity services or operator credentials are mandatory, leave SUPL disabled. |

## 3. Smallest trial in the private root

Extend [modem trial 6](modem-study.md#6-radio-services-still-without-a-sim).
These notes refer to the separate R06 trial kit, with private init and Binder tested on arm64.
The R06 radio application test is still pending. There is **no GNSS command**
in the kit. The following describes changes to make, in order.

1. Reuse `tablet_setup`, `tablet_mounts`, `extract_apex`, `write_config`,
   `write_init_trial` and `tablet_clean` in the R06 version of `android-root.sh`.
   Generalize extraction to accept the checked vendor archive. Mount its payload
   from noswap RAM with the same read-only loop and `ro,noload,nodev,nosuid`
   rules. Restore A along with runtime and i18n **after** init covers `/apex`.
   Use the linker section tested above. Include A in cleanup and check RAM space.
   Verify the model before launch. The kit lacks ODM. Read only the required
   property from a read-only `odm_a` mapping via [the common parser](../sonda/super.sh)
   or use the verified AYH3 selection above after checking package and board.
   Pass validated arguments directly, with no shell expansion of unchecked input.
2. Run second-stage init with the trial rc, private properties and umask 022.
   Once late-init and its property round trip succeed, have the supervisor set
   and read back `service.bootanim.exit=1` inside this guest without a boot animation.
   Start the stock service manager on a fresh private `/dev/binder`. Confirm
   `manager` with `service list`. Mask stock rc actions as in R06.
3. Extend the identity and node setup (`android-radio-host.sh`) and
   worker launcher (`android-radio-exec.c`). Map system and GPS IDs,
   allow the private Binder node to the participants and check both workers
   can read Bionic properties and traverse the RAM directories. Start with
   primary system group, HAL supplementary gps, zero capabilities and no radio
   or network groups. Hold a bounded suspend inhibitor on Linux. No host wake
   lock files, block devices, EFS, CPIF, sensor devices or host sockets.
   The first launch gets no GNSS device either. For the later live stage create
   a private node with the verified misc major/minor and stock mode, visible to
   the daemon alone. Never change host node ownership through a bind mount.
4. `android-selinux.c` currently handles manager
   and radio registrations. Add only GNSS lookup for the client and registration
   by the HAL identity in this profile. Both instances have `hal_gnss_service`
   labels in `/system/etc/selinux/plat_service_contexts:46` and
   `/vendor/etc/selinux/vendor_service_contexts:28`. Check the actual names,
   since the label is shared. Admit only observed necessary guest property
   writes. Keep power and service-control requests denied.
5. Launch gpsd_K45 once, then the HAL once, both in the same **private**
   network namespace. Check the socket and both Binder names with deadlines.
   The HAL imports `ISensorManager` and `AServiceManager_waitForService`.
   If it stalls, distinguish sensor lookup, suspend service, RIL, socket and
   registration waits before adding anything. A mandatory framework dependency
   is a reason to reassess. No zygote, system_server, LocationManager, cellular
   service, logd or automatic restart is in the initial set.
6. Start one native Bionic client in the guest with Binder and a private output
   pipe, no hardware access. Only the Linux reader serves GeoClue. Keep the
   client distinct from the UID allowed to register the HAL.

### The client that replaces LocationManager for this test

Use generated bindings for the frozen Android 15 [IGnss V4][ignss] and [IGnssCallback V4][cb]
interfaces with the NDK backend, `libbinder_ndk` and Santa's `android.hardware.gnss-V4-ndk.so`.
The system image also carries a V3 C++ library. Use a single compatible backend.
The [VTS fixture][vts] shows callback registration and start order. It uses
MS-based mode, so change the mode for the offline test.

1. Start the Binder thread pool, use [AServiceManager_checkService][manager]
   with a deadline for the standard default instance, convert with
   `IGnss::fromBinder`, check version and hash, link a death recipient.
   Keep the `BnGnssCallback` object alive through `close()`. Check each Binder
   and service-specific result. Queue work outside Binder callbacks.
2. Call `setCallback`. Collect capabilities, system and signal type reports.
   Set `PositionModeOptions` to `STANDALONE`, `RECURRENCE_PERIODIC`,
   `minIntervalMs=1000`, both preferences zero and `lowPowerMode=false`.
   Call `setPositionMode`, `startSvStatus`, `startNmea`, then `start`.
   Measure actual intervals. A requested rate is no guarantee of 1 Hz.
3. Count engine and session events with `gnssStatusCb`. From `gnssSvStatusCb`
   count tracked signals and unique satellites flagged `USED_IN_FIX`, grouped
   by constellation and SVID. In `gnssLocationCb` check [flags][location],
   finite in-range coordinates, fresh timestamps and positive horizontal
   accuracy when present. Require both position and accuracy for acceptance.
   In `gnssNmeaCb` validate and forward only live fix sentences as below.
   Handle time and location requests without inventing data. Balance wake
   callbacks and release the host inhibitor even on client death.
4. Stop NMEA and SV reporting, call `stop`, then `close`. Drop any queued
   position on disconnect or death. The supervisor must also bound calls
   that hang. No automatic reconnect during a hardware trial.

## 4. From the client to GNOME Maps

**Serve NMEA on a Unix stream socket.** [Maps 51.3][maps] requests exact
accuracy from GeoClue. [GeoClue 2.8.2][source] connects as the client.
Use [gnss-share][share] as a model for on-demand access. A small Linux
relay can take the guest pipe directly. No TCP listener or extra serial
emulation is needed.

For a private test, supply this fragment in the GeoClue service's temporary
view of `/etc/geoclue/conf.d/90-sinopia-gnss.conf`. The [configuration
reader][config] merges fragments. The [openSUSE spec][spec] installs that
directory, the service, demos and the `srvGeoClue` account dependency.
The [build option][meson] defaults to enabled and the spec requires Avahi.

```ini
[network-nmea]
enable=true
nmea-socket=/run/sinopia-gnss/nmea.sock
```

* Use a protected runtime directory, a socket writable only by the relay
  and GeoClue's account or private group, and verify peer credentials.
  Keep Binder, the daemon socket and the pipe inaccessible to desktop apps.
  Keep normal GNOME location permission checks. Start acquisition on demand
  and stop after the last authorized client leaves, with an idle deadline.
* Accept bounded ASCII lines, check the NMEA XOR checksum, split on CR/LF,
  require current UTC and plausible coordinates. Send CRLF-terminated GGA
  with nonzero fix quality or RMC with status A. [Type matching][type] accepts
  GP and GN prefixes. [The parser][parser] uses GGA HDOP for accuracy and gives
  RMC alone a default accuracy. Prefer GGA and matching RMC. Never invent
  HDOP or satellites from AIDL. Drop malformed, stale and invalid fixes,
  bound slow readers and discard buffered data when the session ends.
* For attribution isolate GeoClue from other network NMEA advertisers too.
  The same source browses Avahi even with a socket configured. Use an offline
  test with no competing advertisements. Disable `ip`, `wifi`, `3g`, `cdma`,
  `static-source` and `modem-gps` in the temporary view and keep Wi-Fi
  `submit-data=false` ([settings][defaults], [source selection][locator]).
  Do not publish a real track, raw callback, location-bearing log or screenshot.
  A cached marker after disconnect is no new fix.

I checked the Tumbleweed ARM OSS [aarch64][arm] and [noarch][noarch] package
indexes. These are repository observations, independent of which packages were
installed on Sinopia. [image/packages](../image/packages) explicitly selects
ModemManager. Check the installed set below.

| Route | Packages seen | Work and judgement |
|---|---|---|
| Direct NMEA | geoclue2 2.8.2-1.2, gnome-maps 51.3-1.1 | First choice. Write the client, relay, lifecycle and a GeoClue fragment. I found neither gnss-share nor gps-share under those names in the two indexes. |
| Linux gpsd | gpsd 3.28-1.1 | Useful for other [gpsd clients][gpsd]. Could read an isolated read-only NMEA feed. Its normal port 2947 uses a client protocol. GeoClue still needs an NMEA output adapter. Never point it at gnss_ipc. |
| ModemManager | ModemManager 1.24.2-3.1 | Requires a modem backend implementing [Location][mm] with GPS_NMEA. [GeoClue's MM code][mmclient] asks for that capability and looks for GPGGA. Installing the package does not translate Kepler or Samsung Binder messages. Revisit only if the radio project provides that backend. |

## 5. Without the Android services

The kernel transport is documented well enough to describe. A replacement for
the receiver software is a much larger job. In `gnss_keplerctl_device.c:380–438`,
BCMD carries command ID, flags and two arguments in mailbox registers. Most
requests wait up to 200 ms. Branch is a special case. For ordinary traffic
`include/exynos_ipc.h:22–45,131–155` and `gnss_io_device.c:68–79,612–751`
show a 12-byte Exynos header, start word `0xabcd`, sequences, fragmentation,
length, channel zero and four-byte alignment. The driver adds the header on
write and removes it on receive. Treat the userspace payload as binary.
Reading the device also competes for the daemon's queue.

The stock executables contain SLL, CHPP and BETP references. That is a lead for
the payload protocol. It does not specify the K45 boot commands, signed load
order, calibration, session messages, timing, power management or reporting.
I found no public native implementation that demonstrates all of this on S5E8855.
An independent implementation would still need the exact signed firmware and
kernel checks. I would not budget a direct driver for the first fix.

The strongest precedent I found is [Omamobile's Pixel 9a tests][tegu], especially
G2, G3 and the on-demand results. They report Kepler communication, satellite
fixes and GeoClue. Their link uses SPI and CP memory. They retain the vendor
daemon and HAL. Their [SLSI profile][profile] uses a vendor Binder instance
and their [client][client] hand-codes V3. Reuse the separation of processes
and the [NMEA relay idea][relay]. Use AYH3's actual default instance,
generated V4 bindings, private network and no position logging here.
This precedent supports the Android route and does not establish a CP
requirement on the tablet.

## 6. Checks on the tablet

For the coordinator only, on a fresh Sinopia boot before starting a radio
loader or location service. These commands inspect metadata, sysfs and package
state. They never open a GNSS or CP character device. Run locally in Bash.
Keep the results local. The last command checks installed packages.

```sh
uname -r
findmnt -rn -M /vendor -o FSTYPE,OPTIONS
blockdev --getro /dev/by-name/efs
awk 'END {print "swap entries", NR-1}' /proc/swaps
grep -E '^(gnss_mbox|gnssif) ' /proc/modules | cut -d' ' -f1
stat -Lc '%n %F %a %u:%g %t:%T' /dev/gnss_ipc
cat /sys/class/misc/gnss_ipc/dev
cat /sys/bus/platform/devices/gnssif/gnss_status
cat /sys/devices/platform/cpif/modem_state
sha256sum /vendor/apex/com.samsung.android.gnss.lsi.santa.signed.apex
grep -A2 -E '<name>(android|vendor[.]samsung)[.]hardware[.]gnss</name>' /vendor/etc/vintf/manifest.xml
rpm -q geoclue2 gnome-maps gpsd ModemManager gnss-share
```

Expect 6.6.165 with possible suffix, read-only erofs, EFS flag 1, zero swap
entries and both modules. Compare the character device's hexadecimal major
and minor to the decimal pair from sysfs. Linux owner and mode can differ
from Android's. Expect GNSS OFFLINE and CP OFFLINE for the first arm. If the
platform path differs, locate the attribute with
`find /sys/devices/platform -name gnss_status -print` and check its driver
before using it. Expect the APEX digest in §1 and both V4 default names.
A missing optional RPM gives the last command a nonzero status. Missing hardware, mismatched
firmware, unexpected state, active swap or writable EFS stops the live trial.

## 7. Trials and decision

These are proposed experiments. Only §6 is ready to run unchanged on the tablet.
Use one supervised attempt per cold boot, no SIM or active profile, no cellular
registration request, no data network. Treat any powered CP as a live radio.
Keep the system, vendor, ODM, APEX inputs, radio, EFS and original Android data
read-only or inaccessible throughout. Nothing here needs flashing, including
INIT_BOOT_A or BOOT_A. Use private noswap tmpfs under /run, no cores, strict
size limits and only counters, durations, state changes and errors in reports.

| Stage | What to run and what counts as success | Stop and return |
|---|---|---|
| 0. Inventory and Linux path | Run §6. Independently test the relay with a synthetic current fix in a disposable GeoClue environment. Include split lines, invalid checksum, GGA quality zero, RMC V, stale time and disconnect. Only a valid fixture should cause a fresh D-Bus update. | Stop the isolated test processes and discard the temporary settings. Keep fixtures separate from live data. |
| 1. Native, no devices | In one private mount namespace run the extended prepare, init and Binder checks, then §3 with neither GNSS nor CP nodes. Check the four linker listings, properties under both identities, PID lock, config opens, socket, registration and client version. | A controlled missing-node error identifies the next gate. If registration needs hardware, record the exact last step. A crash, indefinite wait, unexplained denial or linker error blocks stage 2. Stop workers and clean the namespace. |
| 2. Receiver only | Start cold with CP OFFLINE. Add only the private gnss_ipc node to the daemon. Admit only reviewed GNSS startup operations, checking arguments, signed input and bounds. Observe the issuing process, kernel verification, GNSS status, daemon socket and V4 callback registration. Request standalone fixes under open sky for up to 15 minutes. Keep CP OFFLINE throughout. | Expect GNSS ONLINE, live SV reports, then repeated valid positions and GGA or RMC. Stop at first verification error, FAULT, reset, watchdog or unexpected device request. Close the session, clean and cold boot. |
| 3. Isolate CP dependence | Only for a reproducible CP-related failure, repeat stage 2 on a fresh boot after the [single loader trial](modem-study.md#5-one-start-then-the-same-scans), CP stable ONLINE, still no rild. Keep the same guest node list. If the daemon specifically needs a CP status query, test that separately through a reviewed status-only broker. Note the side effects of GET_CP_STATUS in [modem §1](modem-study.md#1-how-the-modem-starts). | Compare the first changed event. Do not lend out the real boot descriptor. A fix here makes rild unnecessary for this test. Abort on any CP state change. Clean and cold boot. |
| 4. Radio service comparison | Only if indicated by RIL evidence and after modem trial 6 independently passes. Use its one cold-start radio stack, no second loader. Share only the required internal client endpoint with GNSS. For an abstract socket use the same private network namespace with separate mount views. Preserve one owner of FMT and RFS. Verify an actual RIL connection and compare with stage 3. | Preserve the radio trial deadlines. A short run can test startup but cannot rule out a slow fix. Stop GNSS first, then use the radio trial's stop and clean sequence. Cold boot. |
| 5. End to end | Repeat the least dependent successful case twice from cold. Connect the real relay and use an authorized GeoClue client, then Maps. Compare fresh update times and position locally with the AIDL fix and an independent known point. Turn location off and back on. | Require updates from the socket, cessation after the last reader, reacquisition and no restart loop. Stop the relay, discard the temporary GeoClue view and clean the guest. Only then consider time, PSDS or SUPL separately. |

**Stage 2 decides whether the radio project is on the critical path.** Watch
GNSS and CP sysfs states independently. ONLINE means controller readiness.
For a pass require at least three fresh, plausible, accuracy-bearing fixes,
satellites used and matching valid NMEA. Record time to first fix and intervals.
AIDL fixes without NMEA establish reception but leave the bridge open. Satellite
reports without a fix call for another controlled sky test. A timeout alone
cannot identify a modem dependency.

The current sandbox timeout is too short for a cold sky test. Give only the
new GNSS profile its own deadline. Extend the existing ioctl guard in `android-radio-exec.c`
with a separate reviewed GNSS policy before stage 2. The R06 filter at lines
55–89 restricts CPIF magic 'o' and would pass GNSS magic 'K' by default. In
stage 1 test the new filter with synthetic descriptors and rejected requests.
For an ambiguous startup request, stop at the broker before dispatch, review
the request against §1, and retry only after a cold boot. Reject dump, watchdog, register and
unreviewed reset operations. If a necessary operation cannot be bounded safely,
stop. No unrestricted fallback.

For a live attempt, sample the same two sysfs attributes as in §6 and count
events from the kernel locally. Relevant markers in `gnss_io_device.c` and
`gnss_keplerctl_device.c` include `GNSS_IOCTL_POWER_ON`, `GNSS_IOCTL_LOAD_FIRMWARE`,
`GNSS_IOCTL_REQ_BCMD` and the state change to ONLINE. Stop on
`Failed FW verification`, `Failed stage 2 access permission`, `bcmd TIMEOUT`
or `sw_init_cmpl TIMEOUT`. These are possible markers, not an observed order.

On every exit close the client, terminate HAL then daemon, release the inhibitor,
stop private services, unmount the added APEX and remove only trial mappings in
the original namespace. Recheck EFS flag 1. `gnss_io_device.c:151–161` purges
the queue on last close without powering down the receiver. A cold boot restores
the baseline. A requirement for persistent changes to another partition ends
this plan.

**Estimate in assisted development sessions.** Allow 2–4 for the APEX, identities
and device-free startup, 3–6 for V4 callbacks, guarded hardware access and the
first outdoor test, and 2–4 for the relay, GeoClue and repeatability. That is
**7–14 sessions** for offline Maps if stage 2 passes. Add 2–5 for CP and RIL
comparisons once the radio stack works, and 2–6 for assistance experiments.
A mandatory missing Android service or an unsupported signed boot sequence
would require a new estimate. The direct protocol route is open-ended.

[aidl]: https://source.android.com/docs/core/architecture/aidl/aidl-hals
[ids]: https://android.googlesource.com/platform/system/core/+/refs/tags/android-15.0.0_r1/libcutils/include/private/android_filesystem_config.h
[groups]: https://android.googlesource.com/platform/system/core/+/refs/tags/android-15.0.0_r1/init/service_parser.cpp
[gnssdoc]: https://android.googlesource.com/platform/hardware/interfaces/+/refs/tags/android-15.0.0_r1/gnss/aidl/android/hardware/gnss/IGnss.aidl
[cbdoc]: https://android.googlesource.com/platform/hardware/interfaces/+/refs/tags/android-15.0.0_r1/gnss/aidl/android/hardware/gnss/IGnssCallback.aidl
[provider]: https://android.googlesource.com/platform/frameworks/base/+/refs/tags/android-15.0.0_r1/services/core/java/com/android/server/location/gnss/GnssLocationProvider.java
[netprovider]: https://android.googlesource.com/platform/frameworks/base/+/refs/tags/android-15.0.0_r1/services/core/java/com/android/server/location/gnss/GnssNetworkConnectivityHandler.java
[psds]: https://android.googlesource.com/platform/hardware/interfaces/+/refs/tags/android-15.0.0_r1/gnss/aidl/aidl_api/android.hardware.gnss/4/android/hardware/gnss/IGnssPsds.aidl
[psdscb]: https://android.googlesource.com/platform/hardware/interfaces/+/refs/tags/android-15.0.0_r1/gnss/aidl/aidl_api/android.hardware.gnss/4/android/hardware/gnss/IGnssPsdsCallback.aidl
[agnss]: https://android.googlesource.com/platform/hardware/interfaces/+/refs/tags/android-15.0.0_r1/gnss/aidl/aidl_api/android.hardware.gnss/4/android/hardware/gnss/IAGnss.aidl
[ril]: https://android.googlesource.com/platform/hardware/interfaces/+/refs/tags/android-15.0.0_r1/gnss/aidl/aidl_api/android.hardware.gnss/4/android/hardware/gnss/IAGnssRil.aidl
[net]: https://developer.android.com/ndk/reference/group/networking
[ignss]: https://android.googlesource.com/platform/hardware/interfaces/+/refs/tags/android-15.0.0_r1/gnss/aidl/aidl_api/android.hardware.gnss/4/android/hardware/gnss/IGnss.aidl
[cb]: https://android.googlesource.com/platform/hardware/interfaces/+/refs/tags/android-15.0.0_r1/gnss/aidl/aidl_api/android.hardware.gnss/4/android/hardware/gnss/IGnssCallback.aidl
[location]: https://android.googlesource.com/platform/hardware/interfaces/+/refs/tags/android-15.0.0_r1/gnss/aidl/aidl_api/android.hardware.gnss/4/android/hardware/gnss/GnssLocation.aidl
[vts]: https://android.googlesource.com/platform/hardware/interfaces/+/refs/tags/android-15.0.0_r1/gnss/aidl/vts/gnss_hal_test.cpp
[manager]: https://android.googlesource.com/platform/frameworks/native/+/refs/tags/android-15.0.0_r1/libs/binder/ndk/include_platform/android/binder_manager.h
[maps]: https://gitlab.gnome.org/GNOME/gnome-maps/-/raw/51.3/src/geoclue.js
[source]: https://gitlab.freedesktop.org/geoclue/geoclue/-/raw/2.8.2/src/gclue-nmea-source.c
[share]: https://gitlab.com/postmarketOS/gnss-share/-/raw/master/README.md
[config]: https://gitlab.freedesktop.org/geoclue/geoclue/-/raw/2.8.2/src/gclue-config.c
[spec]: https://api.opensuse.org/public/source/openSUSE:Factory/geoclue2/geoclue2.spec
[meson]: https://gitlab.freedesktop.org/geoclue/geoclue/-/raw/2.8.2/meson_options.txt
[type]: https://gitlab.freedesktop.org/geoclue/geoclue/-/raw/2.8.2/src/gclue-nmea-utils.c
[parser]: https://gitlab.freedesktop.org/geoclue/geoclue/-/raw/2.8.2/src/gclue-location.c
[defaults]: https://gitlab.freedesktop.org/geoclue/geoclue/-/raw/2.8.2/data/geoclue.conf.in
[locator]: https://gitlab.freedesktop.org/geoclue/geoclue/-/raw/2.8.2/src/gclue-locator.c
[arm]: https://download.opensuse.org/ports/aarch64/tumbleweed/repo/oss/aarch64/
[noarch]: https://download.opensuse.org/ports/aarch64/tumbleweed/repo/oss/noarch/
[gpsd]: https://gpsd.gitlab.io/gpsd/gpsd.html
[mm]: https://gitlab.freedesktop.org/mobile-broadband/ModemManager/-/raw/1.24.2/introspection/org.freedesktop.ModemManager1.Modem.Location.xml
[mmclient]: https://gitlab.freedesktop.org/geoclue/geoclue/-/raw/2.8.2/src/gclue-modem-manager.c
[tegu]: https://github.com/omamobile/omamobile/blob/076dd8cf4b34422b65f761f1c19601bff4c16c7d/device/tegu/MODEM-PLAN.md
[profile]: https://github.com/omamobile/omamobile/blob/076dd8cf4b34422b65f761f1c19601bff4c16c7d/packages/omamobile-gnss/profiles/gnss-slsi.conf
[client]: https://github.com/omamobile/omamobile/blob/076dd8cf4b34422b65f761f1c19601bff4c16c7d/packages/omamobile-gnss/bionic/gnss-aidl/omamobile-gnss-client.c
[relay]: https://github.com/omamobile/omamobile/blob/076dd8cf4b34422b65f761f1c19601bff4c16c7d/packages/omamobile-gnss/lib/omamobile-gnss-nmea

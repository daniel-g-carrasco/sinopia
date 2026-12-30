# Fingerprint and cameras under Linux

30 December 2026 · Galaxy Tab S10 FE 5G (SM-X526B) · One UI 7, AYH3 · Sinopia, Samsung 6.6.165

**Try the cameras first.** A preview from each side looks feasible with reservations.
Start with Samsung's provider and allocator, and ask for the list of cameras before
opening one. The first hard test is a CPU-readable frame. I would budget **10–20
assisted development sessions** for both previews in PipeWire, with high uncertainty.

**Fingerprint matching looks feasible with stronger reservations.** The first decision
is whether the secure services can run within our storage rules. Then we need a real
credential verification, a completed enrolment and a working interrupt path. Allow
**12–26 sessions** to reach session unlock if those tests pass, with very high
uncertainty. A requirement for persistent changes outside our permitted storage ends
this route. Neither feature has been demonstrated under Sinopia yet.

These estimates include review, failed attempts and testing on the tablet. They assume
the modem work provides a working private property service and Binder manager. Allow
another 2–5 sessions **once** if we have to finish those first. They exclude Android
app support, Samsung photo modes and unlocking an encrypted home.

## 1. Evidence and limits

I worked on the laptop. The [hardware survey](hardware.md#45-fingerprint) records the
nodes and the absence of a media graph. [First flash, section 7](first-flash.md#7-outcome-2026-12-28)
records an orange boot, a working Android system and the warranty bit changing from
0 to 1. [The disk encryption entry](todo.md#hardware-not-working-yet-or-untested)
records the limitation on keys bound to trusted boot. These are earlier observations.
I did not contact the tablet.

* **Stock** means [AYH3](firmware-AYH3.md). Paths below are Android paths. Vendor and
  ODM come from `super/vendor` and `super/odm` in the firmware extraction, system
  from `system-a/system` in the radio extraction. Rc names without a directory
  are under `/vendor/etc/init/`, manifest fragments under `/vendor/etc/vintf/manifest/`,
  vendor libraries under `/vendor/lib64/`. I read rc, VINTF, policy, ELF dependencies,
  symbols and strings. A path or message in a binary shows a possibility. It cannot
  establish that the call ran, succeeded or was required.
* **Kernel** line numbers refer to the [Samsung tree](kernel-study.md#2-the-sources)
  under `s10fe-kernel/src/`. **Board** is `exynos/device/mx/mx8855/`,
  **SoC** is `exynos/soc-series/s-android15/` and **IS** is
  `exynos/external-modules/camera/camera/`. The boot kernel was updated separately.
  The device drivers examined here are stock modules.
* **Public reports** below concern Android ports. **Trials** are proposals. The only
  programs tested here were dependency checks without hardware.

### What the unlocked bootloader tells us

[Samsung's Knox FAQ][knox] ties the one-time warranty bit to loss of Knox services.
It gives no result for this reader or an ordinary camera preview. [AOSP authentication][auth]
separates authentication, token delivery and key use. Failure to attest a trusted
boot or use a protected key does not establish failure of a local match. Conversely,
the fingerprint implementation itself needs secure services even if Linux never
requests a key. The camera's ordinary stream has no credential argument in the
[device API][camdev]. Secure camera features are a separate question.

| Public evidence | What it establishes |
|---|---|
| [Galaxy A56 port][a56], Android 15, same Exynos 1580 | The port reports working cameras with Samsung's provider after a [missing sensor bridge symbol][acam] was supplied. The [fingerprint notes][afp] identify an optical Goodix (sysfs GW9588) and describe the move to a LineageOS HAL. The project explicitly leaves the full enrolment cycle unconfirmed. This is a different sensor. |
| [Galaxy A53 GSI table][a53] | The testers mark camera and fingerprint working and list a LineageOS 19.1 GSI. Older hardware, no identification of our reader or test of protected keys. |
| [A55 LineageOS discussion][a55] | A participant mentions the reader. The poster distinguishes the port from a GSI. Weak evidence without an enrolment log or sensor identification. |

I found no public demonstration of a GW39U enrolment followed by a match on an
unlocked SM-X526B with this build, and no controlled comparison of Knox states.
None of these reports establishes whether this tablet's trusted application will
accept the credential, or whether the cameras will run without Android's framework.

## 2. Fingerprint

### The path of a touch

1. **Board** `arch/arm64/boot/dts/samsung/fingerprint_gw3x.dtsi:106–148` names
   SPI 13 and GW39U. Under `arch/arm64/configs/`, `s5e8855-bazel_defconfig:194–199`
   selects secure GW3X. Under `drivers/fingerprint/`, `fingerprint.h:25–26`
   excludes factory builds from the secure branch. Stock `fingerprint.ko` in
   `unpack/vendor_boot_vendor_ramdisk01.d/lib/modules/` imports platform registration.
   I found no `spi_sync` import. This agrees with `gw3x_common.c:1284–1312`.
2. `gw3x_common.c:276–296,307–442` returns `-EFAULT` on read and write. The
   ioctls handle power, reset, clocks, orientation, sensor type and interrupts.
   Raw transfer is compiled out in the secure branch (`gw3x_spidev.c:4`).
   **A direct libfprint driver reading images from this node is infeasible on
   the shipped driver.** A button event cannot prove identity.
3. There is a second channel. `gw3x_common.c:22,181–255,288–295,326–339` gives
   the client Netlink protocol 25 and sends interrupt notifications through
   a socket in `init_net`. `libsfp_sensor.so` names Goodix Netlink receive routines.
   `kernel-6.6/net/netlink/af_netlink.c:510–536,1176` looks up peers in the
   sender's network namespace. A normal `--unshare-all` guest may register a
   HAL and then wait forever for a finger. Test namespace delivery with a
   synthetic peer first. If needed, design a narrowly scoped host broker for
   this one event channel, with one authorised reader and no general network
   access. If the stock library cannot use that arrangement, stop.
4. `init.fingerprint.rc` and `fingerprint_common.rc` give `/dev/goodix_fp`
   mode 0660 system:system and assign selected attributes under
   `/sys/class/fingerprint/fingerprint/` to system:radio.
   `vendor.samsung.hardware.biometrics.fingerprint-service.rc` starts
   `vendor.fingerprint-default` in late_start as system with groups system and
   input. Its executable is `/vendor/bin/hw/vendor.samsung.hardware.biometrics.fingerprint-service`.
   The manifest of the same stem with `.xml` declares **android.hardware.biometrics.fingerprint
   V3, IFingerprint/default** over [AIDL][aidl]. The executable imports
   `AIBinder_setExtension`. `libsfp_sensor.so` links the Android V3, common V3
   and Samsung fingerprint V1 NDK libraries and names `ISehFingerprint`.
   Start with the standard service. No separate Samsung instance is declared.
5. The executable names `libsfp_sensor.so` in the fingerprint APEX and in
   vendor. That library links `libsfp_teegw.so`, `libgf_in_system_lib.so` and
   several sensor test libraries. The gateway imports the TEEC session and
   command API from `libteecl.so`. It names
   `/vendor/tee/00000000-0000-0000-0000-46494e474502`. This file contains
   GW39U, Goodix calibration, Gatekeeper connection and authentication-token
   integrity diagnostics. This is the strongest identification of the
   fingerprint trusted application (TA). The file ending `42494f535542`
   (BIOSUB) has secure face camera strings. I could not tie it to fingerprint.
6. On Android the [framework provider][fw] in system_server schedules [sessions][fp]
   and delivers results through the biometric services to [BiometricPrompt][bio]
   or the lock screen. See `/system/etc/init/hw/init.zygote64.rc` and
   `/system/etc/selinux/plat_service_contexts:28,190,253`. The native client
   proposed here must take over scheduling, user selection, cancellation,
   timeouts, lockout reporting and callback handling.

Stock permissions support this reading. `/vendor/etc/selinux/vendor_sepolicy.cil:7965–7971,17972`
covers biometric storage, Goodix, TEE and Netlink. The sensor library names
`name`, `type_check`, battery temperature, `ro.hardware.chipname`, `ro.soc.model`,
`ro.product.vendor.name` and `ro.build.type`. The last three are `s5e8855`,
`gts10fexx` and `user` in `/vendor/build.prop:54,9` and `/system/build.prop:48`.
Only expose reviewed attributes. Even reading a sysfs test attribute can run code.

### Secure services and storage

| Stock source | Order, identity and state |
|---|---|
| `teegris.rc:1–27` | At post-fs create `/mnt/vendor/efs/tee` and `/dev/socket/iwt/ca` with its parent. Start `tz_service` (`/vendor/bin/tzdaemon`, system, groups system and readproc). Wait for `vendor.tzdaemon=Ready`, set `vendor.TEEGRIS.loaded=true`. Stock writes `/proc/iccc_ready`, starts `tzts_service` (`/vendor/bin/tzts_daemon`, system:system) and waits for `vendor.tzts_daemon=Ready`. Post-fs-data creates `/data/vendor/tee`. Omit the host proc write. If mandatory, stop. |
| `/vendor/etc/ueventd.rc:195–199`, **Board** `drivers/tee/tzdev/` | `core/tzdev.c:275` and `core/uiwsock.c:454` name `/dev/tzdev` and `/dev/tziwsock` (0666 on Android). `core/uiwshmem.c:147` and `extensions/irs.c:172` name `/dev/tziwshmem` and `/dev/tzirs` (0660 system:system). The daemon and client library name the first three. Keep IRS, TUI and the real kernel log out. |
| `pa_daemon_teegris.rc`, `teegris_tui.rc`, `/system/etc/init/insthk_teegris.rc` | Readiness also drives process authentication (`proca`) and `insthk` under their respective triggers. TUI sets `vendor.TEEGRIS.TUILL`. No evidence that this reader needs all three. Keep provisioning and factory actions out. |
| `android.hardware.gatekeeper-service.rc` and corresponding XML | `vendor.gatekeeper-default` runs `/vendor/bin/hw/android.hardware.gatekeeper-service` as system, groups system and 5678. AIDL `IGatekeeper/default`, version omitted in XML, V1 NDK linked. It imports `hw_get_module_by_class`. `hw/gatekeeper.s5e8855.so` links `libteecl.so`, names the second readiness property and the TA ending `474154454b45` under `/vendor/tee/`. |
| `android.hardware.security.keymint-service.rc` and KeyMint, sharedsecret and secureclock service XMLs | `vendor.keymint-default` runs the matching binary in `/vendor/bin/hw/` as system, groups system and drmrpc, class early_hal. KeyMint V3, remote provisioning V3, `ISharedSecret/default` and `ISecureClock/default` (both link V1 NDK libraries). `libskeymint_cli.so` names the TA ending `4b45594d5354`. The rc touches `/mnt/vendor/efs/DAK` and creates `/data/vendor/keymaster`. Do not replay those actions. |
| `/system/etc/init/gatekeeperd.rc`, `keystore2.rc` in that directory, `hermesd.rc` in vendor | Android's `gatekeeperd` uses `/data/misc/gatekeeper` and its rc creates `/efs/gatekeeper`. `keystore2` uses `/data/misc/keystore`. `hermesd` links Weaver V2 and HIDL 1.0, with AIDL V2 declared in `iweaver_aidl_v2_manifest.xml`. None is proven necessary to a client calling Gatekeeper directly. |

The two fingerprint rc files create `/data/vendor/biometrics`, `/data/vendor/fpSnrTest`
and `/efs/biometrics/meta` with its parent (0770 system:system). The library names
`fp/User_%d`, `meta`, `bk` and `ta/{bta,dta}` inside the biometric data tree.
The gateway also names the downloaded `dta`. Use the packaged TA only. I found
no separate GW39U calibration blob identified under `/vendor/firmware`. The
generic `qti_fp` directories in the rc do not identify Goodix calibration.
`tzdaemon` names `srt` under both TEE directories. Gatekeeper's rc creates
`/data/vendor/gatekeeper`. `init.s5e8855.rc:277–283` adds `gk` and `weaver`
under `/data/vendor` and `/mnt/vendor/persist`. No contents of live EFS or
Android personal data were examined.

**A private filesystem cannot guarantee a reversible TEE trial.** Stock ramdisk
01 contains `scsi_srpmb.ko`. **SoC** `drivers/scsi/scsi_srpmb.c:583–604,728–780,926–959,1017–1021`
handles interrupt-driven requests including writes to replay-protected storage
(RPMB). The Gatekeeper TA includes failure-counter file diagnostics. This does
not prove a specific TA uses RPMB here. It means hiding disks from the guest
cannot exclude changes. In addition, **Board** `arch/arm64/configs/gts10fexx_00_defconfig:24–34`
and `drivers/tee/tzdev/core/tzdev.c:388–399` indicate a secure panic can panic
Linux. Resolve both risks before any live TEE trial. Do not experiment with
disabling storage protections.

### A legitimate enrolment and a local match

The [Gatekeeper contract][gate], [secure credential flow][gk], [ISession][session]
and [callbacks][callback] give a way to test this without Java.

1. Query `getSensorProps()`, select the reported sensor and call
   `createSession(sensorId, userId, callback)` for one dedicated test user.
   Keep the Binder thread pool running. Establish a separate, owner-entered test
   credential through normal Gatekeeper enrolment only if storage isolation and
   ownership have been established. Never reuse the Linux password or an existing
   Android identity. Gatekeeper creates a handle. Its secure user ID is distinct
   from the Linux UID and Android user number.
2. Call `generateChallenge()`. Pass the value from `onChallengeGenerated` to
   `IGatekeeper.verify` with the same user, enrolled handle and credential.
   Only successful verification provides the challenge-bound HardwareAuthToken
   (HAT). Respect retry delays and re-enrol requests. The [response][gkr] uses
   the [KeyMint parcelable][hat] and fingerprint uses the [Keymaster parcelable][fhat].
   Use typed field conversion, preserving all values, timestamp and authentication
   tag. Test the conversion on synthetic data. Never log the handle, token or PIN.
3. Pass the genuine HAT to `enroll`, wait for `onEnrollmentProgress` with
   `remaining == 0`, revoke the challenge and check enumeration. There is no
   supported route here to mint a valid token in Linux without a trusted
   credential verifier. Omitting `gatekeeperd` may work. Omitting the secure
   Gatekeeper function has no evidence in its favour. The TA diagnostics reinforce
   this distinction. Test whether shared-secret initialisation is a prerequisite.
4. For a live session request `authenticate(0)` without a key operation. Accept
   only an in-progress request's success callback for that user's enrolled ID.
   A failed match, cancellation, timeout, lockout, HAL death or stale callback
   cannot unlock. Handle a possible subsequent callback after a failed attempt.
   Close and wait for `onSessionClosed` before switching users. A strong sensor
   can return a HAT for authorised key use. That is a separate Keystore path.
   A matched finger supplies no passphrase for a closed [encrypted home](todo.md#hardware-not-working-yet-or-untested).

## 3. Cameras

### From the two sockets to Android

**Board** `arch/arm64/boot/dts/samsung/gts10fe/s5e8855-gts10fe_common.dtsi:20`
includes the camera overlay. In **IS** `vendor/mcd/sty_v50/s5e8855-gts10fe-camera.dtsi:13–68,139–181,243–259,310–365`
the rear is SS0 on CSI2, OV13A10 with a DW9808 focus actuator. The front is
SS1 on CSI0, with OV13A10 front and HI1337 alternatives on sensor slot 1.
**Three driver names describe two positions.** Check the actual front module
without exposing its identifiers.

* In the same directory `module_ov13a10.dtsi:34,75`, `module_ov13a10_front.dtsi:34,70`
  and `module_hi1337.dtsi:34,78` specify `setfile_ov13a10.bin`,
  `setfile_ov13a10_12m.bin` and `setfile_hi1337.bin`. They describe RAW10 on
  virtual channel 0, including 4128 × 3096 rear and 4000 × 3000 front.
  All three files, `icc_profile.bin`, `is_mcu_fw.bin` and `pablo_icpufw.bin`
  exist under `/vendor/firmware/`. **IS** `icpu/firmware/pablo-icpu-imgloader.c:146`
  names the last. Presence alone says nothing about which optional firmware loads.
* The board overlay lines 174–305 describe rear and front EEPROM calibration,
  including white balance and shading. Lines 342–356 also describe a front OTP ROM.
  `vendor/mcd/is-vendor-device-info.c:267–312,469–565` accesses the
  calibration buffers and handles conversion. `hw/camera.s5e8855.so` links
  `libsec2lsi_conversion.so` and names `/dev/caminfo`, `/data/vendor/camera/test_cal.bin`
  and `/efs/FactoryApp/camera_ois_gyro_cal`. `libIRTA.so` names
  `/data/vendor/camera/cal_data_{front,rear}1.bin` among other slots.
  These strings do not prove an OIS unit, an EFS requirement or a need to
  manufacture calibration files. Keep EEPROM, EFS and tuning controls untouched.
* `/vendor_dlkm/lib/modules/` contains `is-cis-ov13a10.ko`, `is-cis-hi1337.ko`,
  `is-actuator-dw9808.ko`, `fimc-is.ko` and the Pablo ICPU, hardware, SMC and
  library modules. **IS** `Kconfig:551–576` selects Pablo 13.20.0 for S5E8855.
  `include/is-video.h:80` and `pablo-video.c:55–84,211–249` add 100 to the
  video number. I compared **SoC** `arch/arm64/boot/dts/exynos/s5e8855-camera.dtsi:24–175`
  with AYH3 `unpack/vendor_boot/dtb.dts:10288–10433`. The 13 entries agree.
  `is-video-sensor.c:43–58` and `include/v13_20_0/is-video-config.h:29–31`
  supply the two additional sensor nodes. These are requested numbers.
  Check the live names before assigning devices.

| `/dev/video` suffix | Function in the driver |
|---|---|
| 100 | COMMON, separate open path without a processing group (`v4l2/file.c:215–225`) |
| 101, 102 | SS0, SS1 sensor leaders, registered as M2M |
| 110–112, 240–242 | CSTAT statistics and PDP phase detection engines |
| 120, 130 | BYRP Bayer and RGBP colour processing |
| 140, 150, 160, 170 | MCFP multi-frame processing, YUVP, MCSC scaler, LME motion estimation |

The broad permission list in `/vendor/etc/ueventd.rc:93–175` includes many
numbers missing from the device tree. In particular logical VC0 numbers 200
and 220 in `include/v13_20_0/is-video-config.h:172–186` are **metadata IDs**.
`ischain/is-v13_20_0/is-config.h:145–146` enables logical sensor nodes, so
`is-device-sensor_v2.c:1632–1666` skips registering individual VC devices.
Stock `fimc-is.ko` has `is_ssx_video_probe` and no `is_ssxvc_video_probe`
in its symbol table.

### Why a V4L2 webcam application cannot drive this

In **IS** `v4l2/ioctl.c:101–119,237–256,540–579,1311` the leaders advertise
output, take a packed input (scenario, stream, position, input type and leader),
use multi-plane format setup and have a private stream control. In
`v4l2/vb2.c:254–332,439–486` buffers include a `camera2_shot_ext` metadata
plane with a checked magic number
and a node group with subordinate buffers. `ischain/is-v13_20_0/is-subdev-sensor.c:122–170`
walks that group, resolves DMA destinations and tags the selected virtual
channel. See also `is-device-sensor_v2.c:3706–3720`.

**A raw frame without Samsung's user library is plausible, still unproved.**
`is-device-sensor_v2.c:2257–2261` clears sensor-only mode for normal and
standby scenarios. The board does provide vision power sequences, for example
`module_ov13a10.dtsi:165–185`. In sensor-only mode `is-devicemgr.c:177–208`
binds a chain internally and `is-device-sensor_v2.c:734–795` skips the usual
ISP stream call but still requires a chain, clocks and a working module.
A research client would have to prove a supported mode, buffer layout and VC0
DMA completion with valid metadata before trying demosaicing, exposure, white
balance, focus and colour. A raw dump would settle only the first question.
No ordinary capture endpoint or media controller graph was demonstrated.
A [libcamera pipeline handler][libcamera] would need to implement those missing
steps. I would defer that route, at least 25–50 sessions for usable previews,
with no guarantee. Do not probe all nodes with `VIDIOC_QUERYCAP`. The
[existing WirePlumber workaround](../audio/50-sinopia-video.conf) records why.

### The stock provider and its clients

| Source | What must be accounted for |
|---|---|
| `vendor.samsung.hardware.camera.provider-service_64.rc`, `vendor.samsung.hardware.camera.provider-service.xml` | `sec-camera-provider` runs `/vendor/bin/hw/vendor.samsung.hardware.camera.provider-service_64`, class hal, user cameraserver. Groups audio, camera, input, drmrpc, system, media_rw, sdcard_rw, media, vendor_secdir and wakelock. Stock asks for SYS_NICE, BLOCK_SUSPEND and RT I/O. It publishes **android.hardware.camera.provider.ICameraProvider/internal/0**, AIDL V3. |
| Provider ELF and `libsamsungcamerahal.so` | Android provider/device V3, common V1, `libbinder_ndk`, `libfmq`, `libui`, `libcamera_metadata`, `libsamsungcamerahalutils`, HIDL mapper libraries 2.0/3.0/4.0. Samsung provider/device V1 libraries and Binder extension calls are present. Start with standard V3. There is no separate Samsung provider instance in the fragment. |
| `libsamsungcamerahwl_impl.so`, `camera.unihal.rc`, `hw/camera.unihal.default.so` | The first library names `camera` and `camera.unihal` and imports `hw_get_module`. Early boot sets `vendor.camera.unihal.enable=true`. The UniHAL module links `unihal_entry.so`, which names APEX and vendor variants of `unihal_main.so` and the scenario library. Confirm actual loading. |
| `hw/camera.s5e8855.so` | Sensor classes for all three names, `libIRTA.so`, `libexynosv4l2.so`, `libexynosgraphicbuffer.so`, `libion.so`, `libion_exynos.so`, `libsync.so`, `libcsc.so`, `libhwjpeg.so`, `libsensorlistener.so` and `libsensorndkbridge.so`. Thermal, radio and processing helpers may contact further services. |
| `/system/etc/init/cameraserver.rc`, `mediaserver.rc` and `virtual_camera.hal.rc` in that directory | `cameraserver` (groups audio, camera, input, drmrpc) owns the [framework provider manager][camservice] behind `media.camera` and [Camera2][camera]. `/system/etc/vintf/manifest/manifest_android.frameworks.cameraservice.service.xml` lists AIDL V2 and HIDL 2.2 (max-level 7) for the framework service. `mediaserver` runs as media. Neither it nor the virtual provider is the physical HAL. Omit all three from direct preview trials. |

The provider names `/dev/vndbinder` and imports `ProcessState::initWithDriver`.
[Binder driver selection][ps] is process-wide. The stock AIDL service is listed in
`/system/etc/selinux/plat_service_contexts:37`. Check where it actually registers
before writing a client that waits on the wrong manager. Start with private
`/dev/binder`. If a distinct vendor bus is used, add private `/dev/vndbinder`
and `vndservicemanager` per `vndservicemanager.rc` (system, groups system and
readproc). Check with a separate client on each bus. Only add private hwbinder
and hwservicemanager if a required HIDL lookup is observed. A linked mapper
library alone does not establish that requirement.

### Buffers, devices and dependencies

* `/vendor/etc/vintf/manifest.xml` declares AIDL graphics allocator V2
  `IAllocator/default`. `android.hardware.graphics.allocator-aidl-service-sgr.rc`
  starts the matching binary under `/vendor/bin/hw/` as system with graphics
  and drmrpc. It requests SYS_NICE and restarts SurfaceFlinger on restart.
  Leave both actions out. It links `hw/mapper.stableC-impl-sgr.so`.
  `hw/android.hardware.graphics.mapper@4.0-impl-sgr.so` and `hw/gralloc.default.so`
  also exist. Use the [allocator][alloc] and its reported [mapper][mapper]
  together. [Gralloc usage flags][buf] affect the actual layout.
* `libion_exynos.so` names `/dev/dma_heap/`, `/dev/dmabuf_container` and
  `/dev/ion`. Stock ramdisk 01 supplies `samsung_dma_heap.ko` and
  `dma-buf-container.ko`. The unpacked DT lists camera and camerapool heaps
  (lines 6838–6848) and system-uncached for IS (10503,10510).
  `/system/etc/ueventd.rc:54–55` specifies 0444 system:system for system
  heaps. Vendor `ueventd.rc:3,45–48,93–175,184,189–190` gives camera and
  camerapool heaps including uncached variants, the relevant IS nodes and
  dmabuf_container 0660 cameraserver:camera. Legacy ion is 0666 system:system.
  Video12/13 use group media. Check existence and actual opens. Start with
  non-secure heaps only. Neither ion nor codec devices are unconditional grants.
* `init.s5e8855_gts10fe.rc:67–154` assigns `/dev/caminfo` to cameraserver
  and covers camera sysfs. It specifies 0770 cameraserver:system for
  `/data/vendor/camera` where `init.s5e8855.rc:272` gives 0777 root:root.
  Use the narrower board setting in RAM. The provider rc creates
  `/data/vendor/postprocess/{eraw,native}` and parent (0770 camera:vendor_secdir),
  sets `vendor.camera.ppp.{erawtid,nativetid,erawstart,nativestart}` to zero
  and moves tasks on changes. Keep private properties, omit host cgroup writes.
* `vendor_sepolicy.cil:5469–5526,12044–12046` under `/vendor/etc/selinux/`
  allows vendor Binder, heaps, accelerators, GPU and camera info devices.
  `hw/camera.s5e8855.so` names `/vendor/lib64/libSGPUOpenCL.so`. Try without
  GPU access first. A required OpenCL stage would need a separate evaluation
  of Samsung's GPU stack alongside [Sinopia's driver](gpu-study.md).
  The A56's three camera looper symbols are undefined in AYH3 `unihal_android.so`
  but **all three are exported** by its dependency `libsensorndkbridge.so`
  (`readelf --dyn-syms -W`). Keep that pair. The bridge also references
  the framework sensor service. Resolving symbols cannot guarantee a working
  gyro stream. A missing mandatory service is a separate blocker.

## 4. One private root and two Linux clients

Reuse [modem trial 6](modem-study.md#6-radio-services-still-without-a-sim)
and [android-root.sh](../modem/android-root.sh). The original probe is laptop-only. Its recorded failures were property labelling and
QEMU Binder ioctls. The coordinator's later design adds a guest libselinux
adapter and seccomp. This study assumes no successful native run of that design.

1. Reuse [super.sh](../sonda/super.sh) for read-only mappings, including
   `system_a` for the guest and `odm_a` if needed. Keep vendor visible in
   PID 1's root for kernel firmware requests ([boot probe](boot-probe.md),
   sections 10 and 17). Mount stock system, vendor, ODM, VINTF, runtime and
   i18n APEX contents read-only. In `/vendor/apex/` I checked
   `com.samsung.android.biometrics.fingerprint.signed.apex` and
   `com.samsung.android.camera.unihal.signed.apex`. Both payloads contained
   only the manifest and lost+found at root, no `lib64`. Use the vendor
   libraries for this build.
2. Start a fresh namespace per trial, with private [binderfs][ipc], tmpfs
   devices, isolated properties, no network or inherited host descriptors.
   Use mapped identities, a process-specific device allowlist, seccomp and a
   supervising deadline. Keep host policy intact. No stock boot rc imports,
   restart actions, dumps, host power writes, debug nodes, block devices or
   modem services. Keep `/efs` and `/mnt/vendor/efs` absent or empty read-only.
   Never supply real userdata, persist or provisioning files. Use unswapped
   RAM for private data and sockets. No credentials in arguments or logs.
3. Start stock init with a trial rc for properties, then `servicemanager`
   (`/system/etc/init/servicemanager.rc`), then the branch in section 5.
   Check properties and Binder separately. Resolve [hardware module names][lookup]
   before claiming a missing HAL. `libhardware.so` names `ro.hardware.%s`,
   `ro.hardware`, `ro.product.board` and `ro.board.platform`. The last is
   `erd8855` in vendor while the camera and Gatekeeper files end in `s5e8855`.
   Check stock hardware selection and the actual loaded paths. Do not invent
   boot, warranty or security properties.
4. Keep a small Bionic NDK client with generated Android 15 bindings beside
   each HAL. It speaks Binder to the HAL. Give the glibc broker a versioned,
   length-checked local socket with peer checks and tightly scoped descriptor
   passing. Never export the Binder bus to desktop apps. Without system_server,
   the broker must enforce local user, active seat, camera consent, revocation,
   suspend and process death. Disable automatic starts on untrusted requests.

### What linked on the laptop

I ran `linker64 --list` in the device-free radio sandbox, substituting the
targets in memory. In its original vendor namespace **16 of 17** targets
resolved. The allocator failed on `mapper.stableC-impl-sgr.so`. Adding
`/vendor/lib64/hw` immediately after `/vendor/lib64` in the trial vendor
search path resolved **17 of 17**. Keep the system namespace unchanged.
Counts are lines with `=>`, including dependencies, per target.

| Target | Count after the change |
|---|---|
| tzdaemon, tzts_daemon, Gatekeeper service, Gatekeeper module, KeyMint service | 8, 8, 22, 7, 44 |
| Fingerprint service, libsfp_sensor, libsfp_teegw | 16, 28, 12 |
| Camera provider, libsamsungcamerahwl_impl, camera.unihal.default, camera.s5e8855 | 51, 48, 43, 91 |
| unihal_main, unihal_scenario, libIRTA, allocator, stable mapper | 45, 42, 28, 31, 30 |

This checks dependency discovery only. It does not exercise relocations in a
running service, dynamic module selection, TA startup, callbacks or DMA.

### Fingerprint to GNOME

Prefer a [libfprint device][driver] backed by the broker with the normal
fprintd service. Keep templates in the HAL's private store. Map each user
and finger to the opaque enrolment ID. Implement list, delete, enrol,
verify, cancellation and lockout first. Never send templates, tokens or
raw events as proof to an application. A replacement system service would
need the `net.reactivated.Fprint` [Manager][manager] and [Device][device]
interfaces, exclusive Claim/Release, polkit, EnrollStart/Stop, VerifyStart/Stop,
status signals and cleanup on disconnect. Run only one owner. A dedicated PAM
module would be smaller for one unlock screen but would need its own enrolment
UI and error handling. [PAM verification][pam] is serial within a stack.
Retain password fallback and require a password after boot. Verify the GNOME
unlock policy independently of the D-Bus tests.

### Camera to PipeWire

Use the [provider][provider], [device][camdev], [session][stream],
[callbacks][bc] and [AOSP camera tests][camvts] as the implementation references.

1. Install the provider callback, read vendor tags and `getCameraIdList()`.
   Use the returned names with `getCameraDeviceInterface`. Read characteristics
   and choose by facing and advertised stream configurations. Open one at a
   time with a live callback. Get default PREVIEW request settings.
2. Select a small supported flexible YUV 4:2:0 output with CPU read usage.
   Negotiate `configureStreams` or `configureStreamsV2` according to the
   advertised buffer management version. Honour the returned format, producer
   and consumer usage and maxBuffers. Allocate, import and track buffer IDs
   with the matched allocator and mapper. Support buffer request and return
   callbacks if negotiated. Do not assume PRIVATE or compressed buffers map.
3. Submit `processCaptureRequest`. Handle shutter, errors, partial results,
   inline metadata or fast message queues and out-of-order buffer returns.
   Wait for release fences before reading. Lock through the mapper, inspect
   plane offsets, row strides, chroma order and sample increments. Repack
   into a bounded shared-memory ring, initially I420 or NV12. Unlock and
   honour the resulting fence before reuse. Never reuse a slot while held.
4. Publish one [PipeWire Video/Source][pw] per facing through the glibc
   component. Preserve timestamps and orientation. Start with one copy into
   shared memory and one into a negotiated PipeWire buffer. At 1280 × 720,
   30 fps, packed 4:2:0, each copy moves 41.5 MB/s of payload. Measure CPU,
   drops and latency before attempting DMA-BUF sharing. That needs compatible
   formats, modifiers, fences and lifetime management across both ends.
   No GPU conversion is planned for the first preview.
5. Keep [automatic probing disabled](../audio/50-sinopia-video.conf).
   Verify the explicit source and portal access with the current
   [WirePlumber profile][wire]. On disconnect stop requests, flush, drain
   fences, release buffers, close the session and remove the source.

### What can cross the boundary

[Ubuntu Touch][ut] and [Droidian][droidian] use Halium as a way to retain
the device hardware layer. [libhybris][hybris], the [droidmedia glue][dmglue],
[droidmedia][dm] and [gst-droid][gst] illustrate service separation, buffer
ownership and a GStreamer source. The latter expects droidmedia and a camera
service. Its loader is unsuitable for our glibc process. A GStreamer source
could consume the same ring later. [Droidian fpd][fpd] and [biomd][biomd]
illustrate fingerprint brokers, the latter with direct Binder access.
Their documented HIDL backends do not cover our V3 fingerprint contract.

[Waydroid's setup][way] includes a V4L2 path for bringing a host camera into
Android. We need frames in the opposite direction. [DroidCam][droidcam]
shows a Linux webcam sink with a [loopback module][loop]. I checked the
embedded config of `boot/2026-12-29-uprev-6.6.165/boot.img` under the kernel
work directory. VIDEO_DEV, DMABUF_HEAPS and ANDROID_BINDERFS are enabled.
I found no v4l2loopback source, config entry or module in the Samsung tree,
unpacked ramdisks, vendor_dlkm or the system_dlkm_a module listing. This
out-of-tree module would need a separate matching build and [module
checks](kernel-study.md). A live check for a later installation follows.
PipeWire avoids that dependency. A USB camera or external fingerprint reader
would leave the two built-in devices unresolved.

## 5. Trials for the coordinator

### Checks on the tablet

Only the coordinator should run these commands, locally in Bash. They read
metadata without opening a camera, reader or TEE device. Keep output local.
Report counts, missing names and modes only. Do not print boot arguments,
calibration, user data or whole logs.

```sh
uname -r
findmnt -rn -M /vendor -o FSTYPE,VFS-OPTIONS
blockdev --getro /dev/by-name/efs
for path in /efs /mnt/vendor/efs; do
    findmnt -rn -M "$path" -o FSTYPE,VFS-OPTIONS
done
zgrep -E '^CONFIG_(ANDROID_BINDERFS|ANDROID_BINDER_IPC|USER_NS|NET_NS|SECCOMP_FILTER|VIDEO_DEV|DMABUF_HEAPS)=' /proc/config.gz
for name in fingerprint tzdev scsi_srpmb fimc_is pablo_icpu samsung_dma_heap v4l2loopback; do
    if test -d "/sys/module/$name"; then printf '%s present\n' "$name"; fi
done
if modinfo -F name v4l2loopback 2>/dev/null; then
    printf 'loopback installed\n'
else
    printf 'no indexed loopback module or modinfo unavailable\n'
fi
```

Expect 6.6.165, read-only EROFS vendor, EFS flag 1 and no EFS mount
(the two `findmnt` calls normally return 1). Expect the listed options
enabled and the stock modules present, with no loopback. Missing config or
module metadata is inconclusive. Stop on a storage discrepancy.

```sh
for path in /dev/goodix_fp /dev/tzdev /dev/tziwsock /dev/tziwshmem /dev/tzirs \
    /dev/caminfo /dev/caminfo_sec2lsi /dev/dmabuf_container /dev/ion \
    /dev/dma_heap/{system,camera,camerapool}{,-uncached} /dev/media*; do
    if test -c "$path"; then stat -Lc '%n %a %u:%g' "$path"; fi
done
for path in /sys/class/video4linux/video*/name; do
    test -r "$path" || continue
    node=${path%/name}
    printf '%s ' "${node##*/}"
    cat "$path"
done
for file in /vendor/firmware/{setfile_hi1337,setfile_ov13a10,setfile_ov13a10_12m,pablo_icpufw}.bin \
    /vendor/tee/00000000-0000-0000-0000-{46494e474502,474154454b45}; do
    test -s "$file" || printf 'missing or unreadable %s\n' "$file"
done
```

Expect Goodix, the first three TEE nodes, caminfo, ordinary DMA heaps,
the section 3 groups among other video devices, no media controller and
no missing files. IRS, a separate conversion node, legacy ion and individual
heap variants need confirmation. Linux modes may differ from Android.
Do not change them as a discovery step.

### Decisions and rollback

The commands above are the entire live checklist for this revision.
The following stages describe future implementations. **No flashing or
partition writes.** Only INIT_BOOT_A and BOOT_A could ever be changed under
project rules. Neither is needed here. Keep system, vendor, ODM, firmware,
all real storage and sysfs read-only or inaccessible at every stage.
No EFS writes, even through an alias. No permanent service installation.
Each trial starts with an empty private root and ends by stopping the client,
then services in reverse order, discarding RAM and checking the EFS flag again.
Keep password access and the known recovery path available. Stop on the first
timeout, unexpected write, driver warning or loss of isolation. Do not retry
automatically. A cold boot can reset devices but cannot undo secure storage.

| Stage | Run once and require | Stop or return |
|---|---|---|
| Shared | Repeat the dependency check, then a private property round trip and service lookup on native arm64 with no hardware. Confirm isolation from host Binder, processes and storage. | Discard the root. Resolve failures here before either branch. |
| C1 | Start the allocator, then provider with only the private bus, RAM directories and verified non-secure heaps. Check mapper load, registration and list. If enumeration requires hardware, admit only the identified caminfo, sensor and IS nodes and reviewed read-only attributes. | Close the client and stop both services. Require both facings. A missing dependency warrants a targeted check, never a blanket grant. |
| C2 | Open one facing. Negotiate one preview, queue buffers and validate one returned frame locally using dimensions, changing luminance with a covered and uncovered lens, and fence completion. Repeat separately for the other side. | Flush and close after each. **Decisive for preview.** If the only output requires protected buffers, unavailable services or forbidden writes, stop that route for that facing. |
| C3 | Publish to a private PipeWire test session, then a consented desktop client. Check orientation, 10 minutes per side, switching, pause, lock, suspend and client death. Require timely buffer return and no retained images. | Remove nodes, close streams and stop the supervisor. Leave automatic probing disabled. |
| F1 | On the laptop first, review the secure storage path and simulate event delivery across namespaces. Only if persistent side effects are excluded, start the two TEE daemons in section 2 order with the three reviewed TEE nodes. Require genuine Ready transitions. | **Storage gate.** Unresolved today. If RPMB effects cannot be excluded or real EFS or host control writes are required, stop before live startup. Discard the simulation or stop daemons. |
| F2 | After F1, start Gatekeeper then fingerprint with Goodix and the reviewed event path. Check V1 and V3 registration, sensor properties, a session and a challenge round trip. Investigate any explicit KeyMint dependency before adding services. | Revoke challenge, close session, stop the branch. A mandatory provisioning or persistent storage operation closes this route. |
| F3 | Only with the owner's explicit consent and a proven disposable identity, perform the credential, HAT and enrolment flow in section 2. Require one enrolled ID, a rejected different finger and an accepted enrolled finger. | **Decisive for matching.** Stop on secure policy refusal, missing valid HAT, lockout or missing events. Remove only the test enrolment through its API, confirm removal, retire the isolated test identity and close. No global reset. |
| F4 | Test the broker in a throwaway login session. Test cancellation, wrong user, stale responses, daemon loss and password fallback. Separately prove safe persistence and revocation across a cold boot within the storage rules before promising daily use. | Stop the test broker. Keep the system PAM stack unchanged. RAM-only templates cannot provide daily unlock across boots. |

[auth]: https://source.android.com/docs/security/features/authentication
[gk]: https://source.android.com/docs/security/features/authentication/gatekeeper
[bio]: https://source.android.com/docs/security/features/biometric
[camera]: https://source.android.com/docs/core/camera/camera3
[aidl]: https://source.android.com/docs/core/architecture/aidl/aidl-hals
[knox]: https://docs.samsungknox.com/admin/knox-platform-for-enterprise/faq/
[a56]: https://github.com/angepacreu12/android_device_samsung_essi
[afp]: https://github.com/angepacreu12/android_device_samsung_essi/blob/main/docs/FINGERPRINT_1001.md
[acam]: https://github.com/angepacreu12/android_device_samsung_essi/blob/main/docs/CAMERA_1001.md
[a53]: https://github.com/TadiT7/treble_experimentations_wiki/blob/master/Samsung-Galaxy-A53-5G.md
[a55]: https://www.reddit.com/r/GalaxyA55/comments/1ofw87g/
[ut]: https://docs.ubports.com/en/latest/systemdev/kernel-hal.html
[droidian]: https://docs.droidian.org/docs/faq/
[hybris]: https://github.com/libhybris/libhybris
[dm]: https://github.com/sailfishos/droidmedia
[gst]: https://github.com/sailfishos/gst-droid
[droidcam]: https://github.com/dev47apps/droidcam-linux-client
[way]: https://github.com/waydroid/waydroid/blob/main/tools/helpers/lxc.py
[pw]: https://docs.pipewire.org/video-src_8c-example.html
[device]: https://fprint.freedesktop.org/fprintd-dev/Device.html
[manager]: https://fprint.freedesktop.org/fprintd-dev/Manager.html
[driver]: https://fprint.freedesktop.org/libfprint-dev/FpDevice.html
[fp]: https://android.googlesource.com/platform/hardware/interfaces/+/refs/tags/android-15.0.0_r1/biometrics/fingerprint/aidl/android/hardware/biometrics/fingerprint/IFingerprint.aidl
[session]: https://android.googlesource.com/platform/hardware/interfaces/+/refs/tags/android-15.0.0_r1/biometrics/fingerprint/aidl/android/hardware/biometrics/fingerprint/ISession.aidl
[callback]: https://android.googlesource.com/platform/hardware/interfaces/+/refs/tags/android-15.0.0_r1/biometrics/fingerprint/aidl/android/hardware/biometrics/fingerprint/ISessionCallback.aidl
[gate]: https://android.googlesource.com/platform/hardware/interfaces/+/refs/tags/android-15.0.0_r1/gatekeeper/aidl/android/hardware/gatekeeper/IGatekeeper.aidl
[provider]: https://android.googlesource.com/platform/hardware/interfaces/+/refs/tags/android-15.0.0_r1/camera/provider/aidl/android/hardware/camera/provider/ICameraProvider.aidl
[camdev]: https://android.googlesource.com/platform/hardware/interfaces/+/refs/tags/android-15.0.0_r1/camera/device/aidl/android/hardware/camera/device/ICameraDevice.aidl
[stream]: https://android.googlesource.com/platform/hardware/interfaces/+/refs/tags/android-15.0.0_r1/camera/device/aidl/android/hardware/camera/device/ICameraDeviceSession.aidl
[alloc]: https://android.googlesource.com/platform/hardware/interfaces/+/refs/tags/android-15.0.0_r1/graphics/allocator/aidl/android/hardware/graphics/allocator/IAllocator.aidl
[mapper]: https://android.googlesource.com/platform/hardware/interfaces/+/refs/tags/android-15.0.0_r1/graphics/mapper/stable-c/include/android/hardware/graphics/mapper/IMapper.h
[dmglue]: https://layers.openembedded.org/layerindex/recipe/520983/
[camvts]: https://android.googlesource.com/platform/hardware/interfaces/+/refs/tags/android-15.0.0_r1/camera/provider/aidl/vts/
[libcamera]: https://docs.libcamera.org/master/guides/pipeline-handler.html
[loop]: https://github.com/v4l2loopback/v4l2loopback
[ipc]: https://docs.kernel.org/admin-guide/binderfs.html
[hat]: https://android.googlesource.com/platform/hardware/interfaces/+/refs/tags/android-15.0.0_r1/security/keymint/aidl/android/hardware/security/keymint/HardwareAuthToken.aidl
[pam]: https://manpages.debian.org/bookworm/libpam-fprintd/pam_fprintd.8.en.html
[gkr]: https://android.googlesource.com/platform/hardware/interfaces/+/refs/tags/android-15.0.0_r1/gatekeeper/aidl/android/hardware/gatekeeper/GatekeeperVerifyResponse.aidl
[fhat]: https://android.googlesource.com/platform/hardware/interfaces/+/refs/tags/android-15.0.0_r1/keymaster/aidl/android/hardware/keymaster/HardwareAuthToken.aidl
[bc]: https://android.googlesource.com/platform/hardware/interfaces/+/refs/tags/android-15.0.0_r1/camera/device/aidl/android/hardware/camera/device/ICameraDeviceCallback.aidl
[fw]: https://android.googlesource.com/platform/frameworks/base/+/refs/tags/android-15.0.0_r1/services/core/java/com/android/server/biometrics/sensors/fingerprint/aidl/FingerprintProvider.java
[buf]: https://source.android.com/docs/core/graphics/arch-bq-gralloc
[camservice]: https://android.googlesource.com/platform/frameworks/av/+/refs/tags/android-15.0.0_r1/services/camera/libcameraservice/common/CameraProviderManager.cpp
[fpd]: https://layers.openembedded.org/layerindex/recipe/520995/
[biomd]: https://layers.openembedded.org/layerindex/recipe/521541/
[lookup]: https://android.googlesource.com/platform/hardware/libhardware/+/refs/tags/android-15.0.0_r1/hardware.c
[ps]: https://android.googlesource.com/platform/frameworks/native/+/refs/tags/android-15.0.0_r1/libs/binder/ProcessState.cpp
[wire]: https://pipewire.pages.freedesktop.org/wireplumber/daemon/configuration/features.html

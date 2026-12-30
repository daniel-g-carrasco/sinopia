# What the AYH3 radio processes need

SM-X526B, Android 15, 64-bit, two slots. This is a static study of the
[stock files](firmware-AYH3.md) against the separate R06 trial kit.
The only Android code exercised for this comparison was the loader in
list mode on the laptop. The crash location was reported separately.
This study does not cover later kits or a live modem.

**Fix the loader first. Then separate three questions.** Can the radio UID
publish each service? Can the RIL validate its private NV copy? Can both ends
exchange messages and stay ONLINE? A positive answer to one leaves the others
open. In particular the device-free run skips the NV path that matters most
on the first hardware run.

## Reading the inventory

[radio-requirements.tsv](../modem/radio-requirements.tsv) is the lookup table.
It includes negative findings and optional code. Filter on columns 1 and 2
for an executable, an ELF object, a service or a resource class. Column 5
gives the provider or the stock input. The first group in an init group list
is the primary GID, the rest are supplementary. Unspecified capabilities
mean the rc has no such line. A root service may still have capabilities.
Modes come from init and ueventd where specified. An extracted file's laptop
owner says nothing about its Android owner.

* `provided` means the file, declaration or setup is in the kit. `different`
  marks a changed view, condition or producer. `missing` means no supply was
  found, including optional inputs. `blocked` marks an intentional restriction.
  A runtime writer still has to run. No status asserts a successful live call.
* R, H, G, B and E refer to the R06 versions of the root builder (`android-root.sh`),
  host (`android-radio-host.sh`), guest (`android-radio-guest.sh`),
  launcher and broker (`android-radio-exec.c`) and
  compatibility library (`android-selinux.c`). L is the list test
  below. K is the Samsung CPIF source tree identified in
  [the modem study](modem-study.md), including the matching board DTS.
* S, V, X and T mean system, vendor, system_ext and product. Bare rc names
  are under `etc/init`, except `ueventd.rc` under `etc`. Manifests are under
  `etc/vintf/manifest`. Property references P, V, X and T with line numbers
  refer to `etc/selinux/{plat,vendor,system_ext,product}_property_contexts`.
  “prop” references point at build.prop (also under etc on X and T), D at
  the first vendor ramdisk's default.prop and I at init_boot's ramdisk
  build.prop. The table prefers S/V image entries over duplicate defaults.
* `str` is a hexadecimal file offset from `strings -t x`. A plus sign marks a
  hexadecimal ELF virtual address in the named binary. R/W in the use field
  are inferred reads/writes from argument registers at calls or available
  getter/setter overloads. A bare literal has no reliable direction. Format
  strings, generated accessors, linked helpers, regional and recovery code
  are candidates. Their presence does not establish execution. The inventory
  cannot resolve all computed keys, indirect calls, runtime overrides or
  device-specific files. It contains no NV contents or live property dump.

## Order for the next kit

This ranks risks to reaching and **demonstrating** registration, then the
first CP-dependent gates. Only the mapping defect was reproduced. The last
three can fail even with a complete service list. These are proposed changes.

| Rank | Failure to distinguish | Smallest useful change or test |
| --- | --- | --- |
| 1 | CFI fault on a late load | Use the single Bionic provider below. Count distinct bases for each executable including the preload in a future real run. |
| 2 | UID 1001 can read the probe key but misses another area or cannot publish a result | Check the actual typed slot, network and ready keys as radio before and after each helper. Keep the 0711/0444 fix and check the property socket. |
| 3 | One slot, zero slots or an overwritten helper failure | Require two consistent counts and DSDS before G fills anything in. Check the first field of the private factory file without logging it. |
| 4 | Runtime load or proxy initialization fails before registration | Exercise the actual load path in the device-free stage. Check both proxies, XML/table visibility, command pipes, threads and writable private SQLite directory. |
| 5 | Registry works for root but rejects radio adds | Verify ready as radio, the private driver, mapped caller, manager SID, all VINTF fragments and each add result. Keep the narrow label rule. |
| 6 | A missing service causes a blocking lookup | Keep suspend lookup denied. Record the last lookup and elapsed time. Supply no empty Binder drivers or dummy ready flags. |
| 7 | Five-second snapshot accepts a stall or rejects an expected missing node | Classify phase, exit and per-slot names independently. Use a bounded poll and the exact missing-node signatures below. |
| 8 | Wrong NV offsets or backing tree | In radio only, expose the verified RAM image also as `/dev/mbin0`. Split the two EFS views and check RAM sidecars and mount flags. |
| 9 | CBD continues after its NV wait expires | Observe the RIL's real `vendor.cbd.rfs_check_done=1` before admitting CBD. Stop on timeout, fallback or failed validation. |
| 10 | Broker rejects the real child, or ONLINE precedes a dead IPC pair | Check copied arguments and descriptor identity, then require FMT0 and RFS0, INIT_END and two-way progress. Keep the one-attempt limit. |

## Why the loader matters

### Stock layout and the reduced guest

The extracted trees have inputs for linkerconfig. I did not find a runnable
`/system/bin/linkerconfig` there or a generated boot-time configuration.
I decoded repeated length-delimited fields 3 and 4 of each
`etc/linker.config.pb` using the [Soong schema][schema]. System provides
39 names and requires 21, including `libandroidicu.so`. Vendor provides 14
and requires 10. The nine public libraries in the test link are in the system
providers and `/system/etc/llndk.libraries.txt`. They do not have to appear in
vendor's ten explicit requirements. The [vendor builder][vdefault] also
requests the LLNDK set.

Android 15 [selects sections by executable path][base]. Vendor and ODM
executables use [vendor][vendor], with a visible isolated default namespace
searching ODM, vendor, hw and egl in that order. Permitted trees include
`/odm`, `/vendor` and `/system/vendor`. The rs link admits
`libRS_internal.so`. The [system namespace][systemns] searches system and
system_ext on a Treble device and is non-isolated there. Provider links
resolve LLNDK and other requirements including APEX libraries. A
[versioned VNDK][vndk] link for VNDK-SP and core depends on
[ro.vndk.version][environment]. That property was absent in the inspected
inputs. The vendor API level 202404 is a different setting. There is no
evidence for adding a versioned VNDK tree here. [sphal][sphal] is for
loading same-process HALs from the [system side][syssection]. The vendor
radio binaries already run on the vendor side.

R adds `/vendor/lib64` as a section selector for the standalone DSO test.
It puts the runtime Bionic directory in **both** search lists, then links
default to platform with all shared libraries allowed. I kept its separation
of vendor and platform C++ dependencies, removed Bionic from default and
restricted the link. This is the complete reduced 64-bit configuration I
tested for these six targets. The platform name, isolation, direct APEX
paths and permission for the trial preload are guest choices. Unused stock
namespaces are omitted. Use R's existing path variables when implementing it.

```ini
dir.vendor = /vendor/bin
dir.vendor = /vendor/lib64
dir.system = /system/bin

[vendor]
additional.namespaces = platform
namespace.default.isolated = true
namespace.default.search.paths = /odm/lib64:/vendor/lib64:/vendor/lib64/hw:/vendor/lib64/egl
namespace.default.permitted.paths = /trial
namespace.default.links = platform
namespace.default.link.platform.shared_libs = libc.so:libdl.so:libm.so:libbinder_ndk.so:libselinux.so:liblog.so:libvndksupport.so:libapexsupport.so:libcgrouprc.so
namespace.platform.isolated = true
namespace.platform.search.paths = /system/lib64:/apex/com.android.runtime/lib64/bionic:/apex/com.android.i18n/lib64

[system]
namespace.default.isolated = true
namespace.default.search.paths = /system/lib64:/apex/com.android.runtime/lib64/bionic:/apex/com.android.i18n/lib64
namespace.default.permitted.paths = /trial
```

### Reproduction and limits

I called R's `write_config`, `sandbox` and `link_check` functions in a temporary
harness with the extracted system, vendor, runtime and i18n trees. In the
second directory only the two lines described above changed. Each invocation
ran `/system/bin/linker64 --list TARGET` under QEMU user mode inside bwrap.
Counts include the vDSO. Within **each** list, group by SONAME and count
distinct load addresses, even if the resolved path is identical.

| Target | R06 entries | Reduced entries | Bases per libc, libm and libdl, before → after |
| --- | ---: | ---: | ---: |
| /vendor/bin/cbd | 15 | 12 | 2 → 1 |
| /vendor/bin/hw/rild | 45 | 42 | 2 → 1 |
| /vendor/bin/secril_config_svc | 19 | 16 | 2 → 1 |
| /vendor/lib64/libsec-ril.so | 64 | 61 | 2 → 1 |
| /system/bin/servicemanager | 21 | 21 | 1 → 1 |
| /system/bin/service | 15 | 15 | 1 → 1 |

All six resolved in both runs. Omitting the last two public names from the
reduced link failed at `libapexsupport.so`. The fourth list still has
separate vendor and system `libbinder.so`, as expected. Keep system
`libbinder_ndk.so` with its system dependencies. The vendor SQLite in the
fourth list has no direct ICU need. The system SQLite does. Keep i18n for
system paths. List mode alone cannot validate relocation, constructors,
preloads, nested loads or execution. In a real process count distinct ELF
load biases, since a single library normally has several mapping segments.

**The duplicate libdl is confirmed. Its role in the crash is highly likely.**
AYH3 `libnetd_client.so` has a relocation for `__cfi_slowpath@LIBC_OMR1`.
In the runtime `libdl.so` this starts at +412c. The load at +4140 fetches
the shadow base and the indexed halfword load at +4144 uses it. The
[AOSP CFI writer][cfi] finds the first libdl in the list (line 134),
calls its `__cfi_init` in `NotifyLibDl` (195) and tracks later loads in
`AfterLoad` (246). A second copy can therefore execute the
[slow path][libdl] without that base. This fits the reported PC. The
faulting copy and register contents were unavailable. Keep CFI enabled.
Check a single base and successful first network dispatch in each worker.

[Bionic's network dispatch][bionicnet] loads `libnetd_client.so` with
`RTLD_NOW` once. This explains a late load even during local work. For a
supported socket the [fwmark client][fwmark] returns success when it cannot
connect to fwmarkd (77–83). Socket creation and later messaging have their
own errors. Missing netd does not explain that CFI instruction. Routing
and DNS remain untested.

## What stock init supplies

S/hw/init.rc:669–671 starts the registries. V/init.vendor.rilcommon.rc
runs the two disabled oneshots synchronously at fs and post-fs-data.
V/init.baseband.rc supplies the image alias, partition, BTL setting and
slot actions. It starts CBD as root with radio as primary group. The
override in V/vendor.samsung.rild.rc starts rild as radio with supplementary
groups and six capabilities listed in the inventory. Both are class main.
The restart links to CBD, a 5G variant and diagnostics are unsafe in the
trial. R masks the two init directories and supplies a short private rc.
G launches each worker once through B with UID/GID 1001, no supplementary
groups or capabilities. A missing stock capability is a reason to identify
the failing operation first. Never grant the stock bundle.

The rc survey separates the following roles.

* `multiclient-daemon` starts only on matched slot count and
  `ril.halservice.registered.slot1` or `slot2=true` (S/multiclientd.rc).
  Its binary imports a service wait and names the Samsung bridge. It is
  downstream. The OEM server in libsec-ril uses local sockets. No socket
  directive supplies the historical rild or rild-debug socket here.
* SMD, DIAG, VC, DR, BCS, DM and the AT distributor belong to router,
  diagnostic or companion paths. DM references the diagnostic node.
  V/ueventd.rc:209–238 has overlapping entries. The [device handler][uevent]
  searches backwards, so the later umts wildcard matters. Do not start
  any of these services or expose DM, router, debug or dump nodes.
* Native imsd, eris, charonservice and pktrouter, the IMS and ePDG apps,
  logd and helpers, engineering, key and vault services are listed separately.
  The imsd and eris sockets are init-passed descriptors. The channel HAL names
  below are Binder instances. A declaration or executable alone proves
  neither startup nor a dependency. Some rc entries lack their executable
  in the inspected trees, including DIAG, VC, charonservice and pktrouter.
* S/init.rilcommon.rc imports two root rc paths for MPTCP and MCPSD that
  were absent in the inspected root. Its netd restart helper checks
  `ro.vendor.use_data_netmgrd`. I found no separate netmgrd, rfsd,
  cpboot-daemon5g or sehradiomanager service in these rc files. Check
  `ro.radio.noril=no` and keep `persist.sys.cpboot` unset. Stock can
  explicitly stop the daemons.

### Properties, permissions and the two helpers

Stock [property service][prop] creates the public stream socket 0666 and a
system socket 0660. [Bionic][pset] selects the appropriate endpoint. Reads
use the memory areas directly. Check traversal and read access to property_info,
properties_serial **and** the actual context files under the worker UID.
An init round trip or G's vendor probe alone cannot establish that the radio
keys have the intended values.

The table matches exact keys then longest prefixes, with a second lookup
using P/V alone where X/T are unavailable. For example X:128 gives
`ro.multisim.` radio_prop. Without X the fallback is default_prop.
V:230 gives `ro.vendor.multisim.` vendor_radio_prop. P:697 gives
`persist.radio.multisim.config` radio_control_prop of type string.
Contexts determine the target and type. Stock authorization additionally
requires file read/map or `property_service set` and access to init.

* V/vendor_sepolicy.cil:1368 includes rild and vendor_secril_config_svc
  in hal_telephony_server. S/plat_sepolicy.cil:19159–19171 grants sets
  for radio_control_prop, radio_prop and telephony_status_prop.
* V:18416/18422 in that CIL grants the helper vendor_radio_prop and
  multisim_prop_202404. V:5083/19677 grants CBD and rild vendor_rild_prop
  (including the CBD handshake). A setter in a generated library alone
  proves no authorization.
* R masks the vendor policy version as 27.0 for private init. E checks
  socket peer credentials, trial role and UID 0 or radio, and handles
  init's internal writes. It denies `ctl.*` and `sys.powerctl` even though
  stock CIL has powerctl rules. Keep this boundary. Init's type checks
  and write-once `ro.*` semantics still apply. Use a fresh private property
  store for each stage.

1. G requires slot suffix `_a`, sets `vendor.cbd.partition=radio_a` and
   initializes `persist.vendor.cbd.btl_size=64`. Keep the stock order for the
   helpers. Neither gets more than six seconds. Record timeouts separately.
2. SimConfig +4194/+41ac opens the private factory.prop and scans
   `ro.multisim.simslotcount=%d` at the start. Look for `setSimConfig` and
   `slot count`, or `can not open the file`. At +4460/+4470/+4480 it writes
   both counts and the persistent mode without checking every return.
   The stock alternatives are 1/ss and 2/dsds. Compare both counts to H's
   read-only two-slot snapshot. G fills a missing vendor count, forces
   dsds and rejects a mismatch only in radio. Record original results
   first. Never write the host CPIF parameter.
3. NetworkConfig checks carrier features (+4290), telephony.prop (+4350)
   and `persist.radio.def_network` (+4600). `ro.multisim.default_network`
   is a file key. Check `ro.vendor.radio.default_network`, its `_by`
   source, the persistent value and the copy to `ro.telephony.default_network`.
   Confirm the numeric fields per slot. `NetworkConfig: NetworkConfig Done`
   (+4e3c) is followed by capability logic, including voice and SMSCB.
   Watch for `Can't open`, invalid values or a feature exception. An image
   default of 9 in `ro.vendor.sec.radio.def_network` does not determine the
   selected list. Avoid fabricated CSC, carrier, factory or boot data.
4. R omits S/init.rilcommon.rc's mirrors. Copy verified image values
   `ro.product_ship=true` and `ro.build.characteristics=tablet` to
   `ro.vendor.product_ship` and `ro.vendor.build.characteristics` early.
   Libsec-ril reads them at +2c609c and +351728. Ship checks have different
   fallbacks (+25f348 and +2c609c). After validating network selection,
   mirror it once to `ro.ril.def_network_after_check_tdscdma` (+29ba54).
   Leave debug, force-upload, recovery and boot parameter offsets alone.
   R clears the environment. The stock exports and the optional getenv
   sites are in the table. No mandatory custom library path was found.

## From main to a working radio

Use the following short strings as phase markers in private logs. Formatting
arguments may contain private information. Export only a phase, boolean,
duration, count or errno. Some builds suppress individual messages. A missing
line alone cannot establish failure. The [AOSP rild][rild] and [libril][ril]
explain the entry points. The addresses below follow Samsung's implementation.

### Registration path

| Step | Evidence to look for | If it stops here |
| --- | --- | --- |
| rild main | `**RIL Daemon Started**`, `rilLibPath = %s`. With stock arguments +4250 reads the vendor count. +437c/+43bc reset halservice.registered and phone.connected per slot to false. | Missing first line suggests loader, preload or logging. Check the actual count and slot resets. |
| Load vendor RIL | +4414 loads libsec-ril.so, +4420 starts the event loop, +4430/+444c resolve RIL_Init and RIL_SAP_Init. `RIL_Init argc` precedes pool setup and the indirect call at +45d8. | `dlopen failed` or `RIL_Init not defined or exported` leads to exit +4704. Missing SAP has a separate warning. No further direct dlopen import in libsec-ril was found. |
| Build proxies | Libsec-ril +223bd0 initializes XML and checks `mdc.sys.enable_smff`, resets properties and reaches LazyRilInit. `create init proxy[%d] thread` precedes thread joins. SecRil::Init +228b7c sets up queues, factory, pipes and request threads. | `Modem factory init failure`, `Proxy[%d] init failure` or `Init proxy[%d] thread failure`. The latter paths can exit at +2238a4/+223adc. Inspect directory traversal, DB open, thread and pipe errors. |
| Return callbacks | `Succeeded to init SEC RIL.`, `SecRil proxy[%d] inited` and rild +45f4 `RIL_Init rilInit completed`. | Missing return may mean a blocked proxy join. Modem boot is asynchronous (+2295e4). Its logs can interleave with service adds. |
| Register | rild +4600 → libril_sem +3a180. Config first, then data, messaging, modem, network, SIM and voice per slot, plus Samsung network, data, SIM and messaging (+3a2d4 onward). Look for `register IRadioConfig AIDL service success` and equivalent successes with slot names. | Null, old (≤5) or duplicate callback registration can be ignored. `Error while register` has the status. Config +3e65c and data +46190 log add failure and return. No automatic retry is apparent. A partial set is possible. |
| Stay available | `RIL_Init RIL_register completed`, optional `RIL_register_socket completed` (+464c calls the SAP registration path), then +4670 enters the thread pool. Bridge +71460 and HalIoChannel::Open +3c0fb4 have separate add sites. | A completion line, the historical HIDL wording or a live PID cannot prove any particular registration. Check exact names twice and probe their versions. |

**Device-free acceptance.** G intentionally exposes no umts nodes in
`services`. At libsec-ril +241fdc a failed stat gives
`rfsIfName[%s] does not exist` and returns failure. The caller deletes
the NV configuration at +241f44 and can return success. There is no
reason to expect a genuine NV-ready signal here. The boot open can report
`Can't open modem boot (%s) with %d` (+3bf8a0). IoChannel +2207f4 uses
`failed to open %s - %s.`. G's regex misses the first two and can miss the
third, especially with a numeric errno. It also accepts a process still
alive after five seconds. Distinguish a confirmed ENOENT on the expected
path, a completed registration, a wait, and an unrelated exit or signal.
A missing-node checkpoint alone never qualifies as a working HAL.
Keep devices absent in this stage. G currently lists standard names including
SAP and omits Samsung names. Compare the exact set with the AIDL rows.

### Which service can block?

The NDK calls use system libbinder and **the same private /dev/binder**
as servicemanager. A successful root list tests only part of that path.
[ProcessState][process] selects the driver. [IServiceManager][ism] lines
145–166 wait on the platform Bionic path for `servicemanager.ready=true`
in one-second intervals, then retry the context object. A missing manager
can block indefinitely. The ordinary getService poll is normally bounded
around five seconds, while an authorized waitForService can wait indefinitely.
A denial can return early. R already polls ready as root. Verify it as
radio too and keep an external deadline.

[Access][access] uses the caller context, while [ServiceManager][manager]
checks add permission, the name and VINTF where stability requires it. E
accepts the kernel or synthetic trial source for its manager rules and limits
radio adds to UID 1001 and `hal_radio_service`. Confirm the actual SID,
audit layout and mapped UID on denial. Preserve the service-specific
add/find and list checks. All 29 inventory entries match stock labels.
Keep the complete vendor manifest and fragments and the framework manifest
readable. [libvintf][vintf] also consults [APEX metadata][apex]. An absent
bootstrap or active list is tolerated there. A parse error is different.

| Missing peer | Evidence and expected behavior |
| --- | --- |
| hwservicemanager | The three radio HIDL overrides have no instances. libhidlbase is transitive. [ServiceManagement][hidl] returns null for an inaccessible hwbinder, uses a local NoHwServiceManager on an unsupported system, or polls the context object on a supported one. No direct HIDL registration on this path was found. Keep hwbinder absent. |
| vndservicemanager | Vendor C++ Binder can fall back from an inaccessible vndbinder to binder. libengmode_client +4140 looks up EngineeringModeService. Despite a waiting message, the missing-server branch returns an error (+423c–424c). A libsec-ril use at +2b8e28 is in an OEM path. No mandatory startup call was established. An empty vndbinder could create an unbounded manager wait. |
| SystemSuspend | Both RIL libraries import wake-lock functions. Vendor libhardware_legacy +4ffc/+5014 matches [power.cpp][power]. It checks declaration before waiting. The stock framework declares android.system.suspend.ISystemSuspend/default but E denies find on hal_system_suspend_service. Expect `Failed to get SystemSuspend service` and a failed acquisition. Allowing find alone could turn this into an indefinite wait. Leave it denied and keep the host awake independently. |
| netd | No direct mandatory Binder lookup found. The [client library][netclient] and fwmark behavior above permit progress without the marking socket. No Android resolver or network policy is implied. |
| keystore2, vaultkeeper | No startup wait for IKeystoreService was identified. libvkmanager_vendor names a vaultkeeper socket. A feature-specific failure is possible. Leave keys, daemons and sockets out. |
| SehRadio or sehradiomanager | The radio process offers the Samsung interfaces. No standalone upstream service of that name was found. A missing bridge can affect multiclientd later. |
| ImsService | The app and native clients are absent from the running guest. No required lookup before registration was identified. Missing clients mean no demonstrated IMS registration or IMS calling. |

Negative findings are limited to the inspected call sites. On a stall,
record only the last service name from an allowlist, operation, status and
elapsed time, then stop. Avoid a global success stub or unbounded waits.

### NV, CBD and the CP

**Keep the two filesystems separate.** V/init.s5e8855.rc:379–391 mounts
sec_efs at `/efs`. S/hw/init.rc:986–987 selects system:radio 0771.
V/fstab.s5e8855 mounts efs at `/mnt/vendor/efs` and lists cpefs with
nofail. Both vendor mountpoints are radio:system 0771. H binds the same
RAM copy twice. Use an empty disposable view for `/efs` and the existing
controlled RAM copy at the vendor path. Test the effect on CBD's potential
`/efs/factory.prop` input. Do not fetch sec_efs or cpefs, or synthesize
identity files. The guest does not map system UID. A root-owned, radio-readable
empty view avoids pretending exact stock ownership.

Libsec-ril's ModemFactory::LoadModemConfiguration (+2428b0) uses a table
at +4e9018. It names ipc0 (+4e9020), rfs0 (+4e9040), the vendor EFS
directory, `nv`, **/dev/mbin0** (+4e9058) and ipc1 (+4e90c0).
V/init.baseband.rc:2 links mbin0 to the unsuffixed radio name. Only
`/dev/block/by-name/radio_a` exists in the radio guest. Add a second
read-only view or an in-guest symlink to **that verified RAM file only**.
Do not expose a by-name directory. Check reads against the staged length.
Nv::InitNvOffset +24a154 reads the image TOC. `can't open a phone image`,
a short read or `make default core info list` (+24a68c) means a fallback.
It can continue with different offsets. Require a valid TOC before trusting NV.

Nv::Init checks `/proc/mounts` (`found_rw_fs is %d`), constructs backup,
state and checksum paths, tests secure EFS and calls offset, checksum state,
checksum and validity routines (+2499dc–249a30). Confirm a writable RAM
mount and private `/data/vendor/secradio` 0770 radio:radio. H adjusts four
named files, leaving sidecar access unproven. Check only regular files in
the disposable tree and report access booleans. Keep original NV untouched.
For the ordinary `nv` entry a zero return at +25451c leads to writing
`vendor.cbd.rfs_check_done=1` at +254558. The alternative nv_5g key belongs
to another branch. This is a progress signal, insufficient by itself to
prove a correct image or successful exchange.

G starts CBD immediately after rild. The following checkpoints are in CBD
unless otherwise indicated. Keep the arguments and safety limits in
[the modem plan](modem-study.md) and B.

| Phase | Positive evidence | Failure or interpretation |
| --- | --- | --- |
| Worker setup | Main +165b0 attempts the stock credential transition. Check effective IDs and watch for continued progress to BTL or validation. | Keepcaps, setuid and capset (+10468–10494) can fail without the stock privileges. The error path logs and continues. The kmsg open (+16458) targets a guest FIFO. Wake lock open failure (+14c3c) need not stop boot. Never expose host kmsg or power controls. |
| Trace buffer | +166a0 tries ramdump_memshare. Even on open failure it can reach the property write at +168bc. | `Failed to set btl_size property` followed by `adjust btl ramsize fail` leaves the normal path. Verify the writer and final value. Keep the device absent. |
| NV coordination | `NV validation %s` at +144dc. The loop +14418 onward tests the RIL flag about 50 times at 100 ms. | TIMEOUT can lead straight to `Prepare arguments`. Prevent this race in G by waiting for genuine success before launching CBD, with a bounded deadline inside H's start budget. Never set the flag in the supervisor. |
| Load | `DEV(%s) opened`, `BIN(%s) opened`, `Power on CP`, non-secure reinitialization, `Send CP image`, then TOC, VSS and BOOT/MAIN security requests. | Open, TOC, transfer or verification failure ends the attempt. A log announcing a request precedes the result. Inspect the broker's operation, return code and errno without buffers. |
| Start | `Start CP bootloader`, `Handshake`, `Boot up process done!!!` (+16ca4), then verify `vendor.cbd.boot_done=1` (+16e1c) and host ONLINE independently. | `IOCTL_START_CP_BOOTLOADER fail` or `IOCTL_COMPLETE_NORMAL_BOOTUP fail` is terminal. A following log operation can be denied. Do not allow recovery. |
| RIL readiness in parallel | `Wait boot ready` opens umts_boot0. On the dual path `Check SIM1,2 init` and `RIL1,2 Init done!` use the ril.init_done slot vector (+3bf930–3bf9d8). +3bfa20 polls status. Look for `Modem is in %s state` with ONLINE. | `RIL init timeout`, `Modem boot timeout` or `waiting ONLINE`. The status loop has a 90-count budget and 200 ms sleeps. WaitForOnline has an outer retry path (+3bfd98–3bfe28). Do not rely on it for the host timeout. |
| Open channels | Factory +243214/+243220 reaches StartAllModems. IpcModem::Start opens FMT, optional debug, then RFS (+3c2aec/+3c2b5c) and starts a reader. Verify `opened [%d,%s]` for ipc0, rfs0 and the second configured channel, then `Modem is started now.` | Debug failure is separate. A failed required open can return −1. Check node identity, group, errno, reader creation and sustained state. |
| First exchange | `read IoChannel` (+220928) and `completed IPC received.` (+3c38b4) show receive progress. Require a successful write and matched response or independent TX/RX counters on FMT. Check RFS activity separately. | `IO channel write error.`, repeated partial reads or ProcessTimeout indicate stalled exchange. No fixed first opcode or ordering was proved. Never export payloads. |
| Radio and SIM | `SIM-MGR: OnPhonePowerUp` (+279fa8), `RadioStateChangedHandler - RadioState` (+33d714), and the CardState field (+386c24) are clues. Confirm radioStateChanged and getIccCardStatusResponse per slot. | UNAVAILABLE, OFF and ON are distinct. Separate ABSENT from PRESENT, ERROR and RESTRICTED. A PIN-locked card can be present. With no client, indications can be missed. Never copy a status dump. |

**Broker boundary.** CBD uses chunks up to 0xf800 (+15078), image request
0x401c6f40 (+151c0), security request 0x40106f53 (+14d74, reserved word
cleared at +14d18), start 0x40046f22 (+d468) and completion (+d52c).
B allows read-only status, version and time queries and mediates the five
normal operations. It requires OFFLINE at power-on and all four checks
before normal start. Only REINIT has a special first-boot result of 11.
Keep reset, power-off, panic, watchdog, dumps and retries denied. The probe
uses a dumpable child and a harmless descriptor. It cannot prove the
post-exec child permits descriptor inspection and process_vm_readv. Check
EBADF/EFAULT separately from driver errors. B opens its own boot descriptor.
K/io_device.c:12–68 has open counts and special release handling. Do not
infer a mandatory exclusive descriptor from the device name.

**Kernel boundary.** K/link_device.c:371,618–721,1944–1975 and
modem_ctrl_s5000ap.c:763–800 distinguish PHONE_START and completion from
the open pair. FMT0 and RFS0 allow INIT_END. ONLINE alone can precede them.
The [earlier bare-pair trial](modem-study.md) lost the CP after roughly
14 seconds. Keep the host state watcher, 30 and 60 second samples, 180
second lease and 240 second outer bound. Stop on lost ONLINE, process death,
reset attempt, NV rebuild, crash or watchdog. Never write real EFS, mount
super, add a writable block device, change another partition, restart the
CP or enable dumps. Leave the host and guest network namespaces separate.

## After rild

### A native Linux client

The two AYH3 `*_manifest_2_202404.xml` radio fragments and
`DT_NEEDED` agree. There are 13 standard V3 declarations (IRadioConfig
at default and six interfaces at slot1 and slot2), two V1 ISap instances
and 14 Samsung V1 declarations (bridge, data, messaging, network and SIM
per slot, plus channel instances imsd, imsd2, epdgd and epdgd2). There is
no declared standard IMS radio instance here. Use the exact names in the
inventory. Verify the live set and query interface version and hash before
relying on a version-specific transaction.

1. Give one authorized client access to the same binderfs **node** and
   registry. A second private binderfs has another context manager. A
   small Bionic process using generated stable [AIDL NDK bindings][aidl]
   can relay a narrow protocol to Linux. A direct Linux Binder client must
   implement the same descriptors, parcel layouts, stability, callbacks
   and object lifetimes. Avoid exporting the manager or the control node
   to unrelated processes.
2. Start the Binder thread pool first. Keep strong references, link to
   death, bound discovery and match asynchronous responses by slot,
   interface and serial. Register response and indication objects on
   IRadioConfig and **all six interfaces per active slot**. Handle
   [acknowledgements][response] on the issuing interface, including
   responseAcknowledgement when expected. Rebuild the whole set after
   a service death only in a separately authorized run.
3. In libril_sem, the six setResponseFunctions implementations call
   addServiceClient at +40514 (data), +49ad4 (messaging), +4f644 (modem),
   +56034 (network), +63d84 (SIM) and +6e644 (voice).
   IsAllServiceClientRegistered compares the per-slot size to six
   (+61dd0). The complete set leads to onNewCommandConnect (e.g. +4f6cc),
   two unsolicited calls (+39360/+39378) and `RIL Daemon version`.
   A modem-only test may miss this initial notification sequence.
4. Start with logical modem status, [card status][sim], [registration
   state][network] and the [data call list][data]. Distinguish CP ONLINE,
   logical modem enabled, RF power, SIM readiness and network registration.
   Keep the initial test observational. Any power change, attachment,
   message, call or paid traffic requires a separate decision.
5. The Samsung bridge registration path sets
   `ril.halservice.registered.slotN` (+71568). SehRadioNetwork's callback
   setter sets `ril.phone.connected.slotN` (+797bc). Neither is the six-way
   standard check. The standard [setRadioPower][modem] implementation calls
   dispatchInts at +4f38c. I found no necessary earlier ISeh call in that
   path. This leaves an indirect vendor condition possible. If an authorized
   test later stalls, compare callback coverage, state and error codes
   before adding a documented Samsung client. Never fake connected flags.

### Who brings up data

K/modem_io_device.c:765,795 and the board's
`s5e8855-cp-s5338-sipc.dtsi` around line 478 describe kernel network
devices. Use the returned interface name. A CID or slot number alone
does not identify the rmnet device. For an authorized later data session,
the client would supply the carrier profile and policy through IRadioData,
track setupDataCallResponse and dataCallListChanged and reconcile teardown.

* On this vendor path libsec-ril Interface::BringUp calls Up, SetMtu
  (+3b0074/+3b0088), IPv6 enable/autoconfiguration and DAD helpers, and
  ifc_add_address (+3b018c). BringDown calls ifc_clear_addresses (+3b080c).
  [libnetutils][ifc] uses RTM_NEWADDR. Watch for `Failed to ifc_add_address`.
  IoctlSetCidMapping (+3c5780/+3c5800) is conditional on the MBIM path.
  Keep it outside the boot allowlist. No necessary shell invocation of
  ip or ndc was identified.
* Android's [SetupDataCallResult][result] conveys the interface, addresses,
  gateways, DNS and MTU. [DataNetwork][dn] lines 2714–2848 build link
  properties. [ConnectivityService][cs] lines 9042–9061 update interface
  membership, routes and DNS using Android network services. This explains
  how vendor link setup and framework network policy coexist.
* The private network namespace has no host rmnet interfaces, no worker
  NET_ADMIN, a read-only proc view and a synthetic sys tree. Registration
  cannot validate data there. A future Linux controller needs an explicit
  isolated data design, one owner for each link/address operation and
  separate handling of routes, DNS, MTU, IPv6 and teardown. Check what
  the RIL already applied before adding an address. Never give these
  workers host network administration to get past a failed call.

## Rechecking the evidence

Read the service stanzas through their next section and check triggers,
overrides and executable presence separately. Compare the three radio
fragments with both service_contexts files, then use `readelf -W -l -d -s -r`,
`strings -t x` and `llvm-objdump -d --no-show-raw-insn` on the same AYH3
objects. Check the addresses above with the owning object, including
relocations for pointer tables. Use the two loader runs to check the library
rows. This study adds no launcher. The stock sources below are Android
15.0.0_r1 references for public behavior. Samsung-specific claims come
from the local images and kernel sources.

[schema]: https://android.googlesource.com/platform/build/soong/+/refs/tags/android-15.0.0_r1/linkerconfig/proto/linker_config.proto
[vdefault]: https://android.googlesource.com/platform/system/linkerconfig/+/refs/tags/android-15.0.0_r1/contents/namespace/vendordefault.cc
[base]: https://android.googlesource.com/platform/system/linkerconfig/+/refs/tags/android-15.0.0_r1/contents/configuration/baseconfig.cc
[vendor]: https://android.googlesource.com/platform/system/linkerconfig/+/refs/tags/android-15.0.0_r1/contents/section/vendor.cc
[systemns]: https://android.googlesource.com/platform/system/linkerconfig/+/refs/tags/android-15.0.0_r1/contents/namespace/system.cc
[environment]: https://android.googlesource.com/platform/system/linkerconfig/+/refs/tags/android-15.0.0_r1/modules/environment.cc
[sphal]: https://android.googlesource.com/platform/system/linkerconfig/+/refs/tags/android-15.0.0_r1/contents/namespace/sphal.cc
[syssection]: https://android.googlesource.com/platform/system/linkerconfig/+/refs/tags/android-15.0.0_r1/contents/section/system.cc
[cfi]: https://android.googlesource.com/platform/bionic/+/refs/tags/android-15.0.0_r1/linker/linker_cfi.cpp
[libdl]: https://android.googlesource.com/platform/bionic/+/refs/tags/android-15.0.0_r1/libdl/libdl.cpp
[bionicnet]: https://android.googlesource.com/platform/bionic/+/refs/tags/android-15.0.0_r1/libc/bionic/NetdClient.cpp
[fwmark]: https://android.googlesource.com/platform/system/netd/+/refs/tags/android-15.0.0_r1/client/FwmarkClient.cpp
[netclient]: https://android.googlesource.com/platform/system/netd/+/refs/tags/android-15.0.0_r1/client/NetdClient.cpp
[uevent]: https://android.googlesource.com/platform/system/core/+/refs/tags/android-15.0.0_r1/init/devices.cpp
[prop]: https://android.googlesource.com/platform/system/core/+/refs/tags/android-15.0.0_r1/init/property_service.cpp
[pset]: https://android.googlesource.com/platform/bionic/+/refs/tags/android-15.0.0_r1/libc/bionic/system_property_set.cpp
[rild]: https://android.googlesource.com/platform/hardware/ril/+/refs/tags/android-15.0.0_r1/rild/rild.c
[ril]: https://android.googlesource.com/platform/hardware/ril/+/refs/tags/android-15.0.0_r1/libril/ril.cpp
[process]: https://android.googlesource.com/platform/frameworks/native/+/refs/tags/android-15.0.0_r1/libs/binder/ProcessState.cpp
[ism]: https://android.googlesource.com/platform/frameworks/native/+/refs/tags/android-15.0.0_r1/libs/binder/IServiceManager.cpp
[access]: https://android.googlesource.com/platform/frameworks/native/+/refs/tags/android-15.0.0_r1/cmds/servicemanager/Access.cpp
[manager]: https://android.googlesource.com/platform/frameworks/native/+/refs/tags/android-15.0.0_r1/cmds/servicemanager/ServiceManager.cpp
[vintf]: https://android.googlesource.com/platform/system/libvintf/+/refs/tags/android-15.0.0_r1/VintfObject.cpp
[apex]: https://android.googlesource.com/platform/system/libvintf/+/refs/tags/android-15.0.0_r1/Apex.cpp
[hidl]: https://android.googlesource.com/platform/system/libhidl/+/refs/tags/android-15.0.0_r1/transport/ServiceManagement.cpp
[power]: https://android.googlesource.com/platform/hardware/libhardware_legacy/+/refs/tags/android-15.0.0_r1/power.cpp
[response]: https://android.googlesource.com/platform/hardware/interfaces/+/refs/tags/android-15.0.0_r1/radio/aidl/android/hardware/radio/RadioResponseType.aidl
[modem]: https://android.googlesource.com/platform/hardware/interfaces/+/refs/tags/android-15.0.0_r1/radio/aidl/android/hardware/radio/modem/IRadioModem.aidl
[sim]: https://android.googlesource.com/platform/hardware/interfaces/+/refs/tags/android-15.0.0_r1/radio/aidl/android/hardware/radio/sim/IRadioSim.aidl
[network]: https://android.googlesource.com/platform/hardware/interfaces/+/refs/tags/android-15.0.0_r1/radio/aidl/android/hardware/radio/network/IRadioNetwork.aidl
[data]: https://android.googlesource.com/platform/hardware/interfaces/+/refs/tags/android-15.0.0_r1/radio/aidl/android/hardware/radio/data/IRadioData.aidl
[result]: https://android.googlesource.com/platform/hardware/interfaces/+/refs/tags/android-15.0.0_r1/radio/aidl/android/hardware/radio/data/SetupDataCallResult.aidl
[ifc]: https://android.googlesource.com/platform/system/core/+/refs/tags/android-15.0.0_r1/libnetutils/ifc_utils.c
[dn]: https://android.googlesource.com/platform/frameworks/opt/telephony/+/refs/tags/android-15.0.0_r1/src/java/com/android/internal/telephony/data/DataNetwork.java
[cs]: https://android.googlesource.com/platform/packages/modules/Connectivity/+/refs/tags/android-15.0.0_r1/service/src/com/android/server/ConnectivityService.java
[aidl]: https://source.android.com/docs/core/architecture/aidl/aidl-hals
[vndk]: https://source.android.com/docs/core/architecture/vndk

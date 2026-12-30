# The Linux side of the radio trial

30 December 2026 · Sinopia · AYH3

Use `binder-probe` first. It is a glibc client for the private Android Binder.
It can inventory the live slot services, try one modem read and take a snapshot
of SIM presence, packet registration and existing data calls. Build the desktop
adapter for ModemManager after the live Binder and data-link checks. The current
client is a diagnostic step. A usable mobile data connection still needs bearer
activation and IP configuration, and the GNOME Mobile Network panel needs a
ModemManager backend.

## What the sources establish

The AYH3 vendor file `etc/vintf/manifest/vendor.samsung.hardware.radio_manifest_2_202404.xml`
advertises split stable AIDL V3 for config, data, messaging, modem, network, SIM
and voice. Config uses `default`, and the other families advertise `slot1` and
`slot2`. The SAP entries are separate and have no explicit version. The HIDL and
IMS overrides have no radio instances. The extracted AYH3 system matrix
`system/etc/vintf/compatibility_matrix.202404.xml` likewise expects V3 for the
main families. The matrix lists optional instances through `slot3`. The vendor
manifest is the device declaration. The kernel alone cannot tell us which
services the Samsung process will register.

The manager ABI also needs checking independently of the radio ABI. The
extracted `system/lib64/libbinder.so`'s AArch64 implementation of
`android::os::BpServiceManager::listServices` makes Binder transaction **4** with
one argument, the dump priority mask. That matches the
[Android 15 r1 manager interface][manager]. Some later Android 15 sources add
`getService2` and put `listServices` at transaction 5. The client uses the AYH3
ABI explicitly. An unrecognized reply is a failure, and it does not try a code
which could name a different manager method. The system Binder header and
VINTF stability word are provided by libgbinder's `aidl3` wire protocol.
[Later Android 15 manager interface][manager-late] · [Android 15 Binder Parcel][parcel]

| Route | Fit for this checkpoint | Fit for the shipped desktop | Main work left |
| --- | ---: | ---: | --- |
| Sailfish oFono, ofono-binder-plugin and libgbinder-radio | 3/10 | 4/10 | Real AIDL support and working abstractions for most radio functions. The current plugin requests radio power off during startup. Meeting the trial's allowlist requires reworking initialization, shutdown and privileged APIs, as well as integrating a desktop backend. |
| Android AIDL plugin in ModemManager | 5/10 | 9/10 | Model one verified Binder slot and its network port as one modem. Implement SIM, registration and a bearer, including IP settings. Build as part of the distribution's ModemManager source, whose plugin ABI and port probing are internal. |
| Small native AIDL client | 9/10 | 4/10 | Fastest way to establish the private transport and restrict the wire calls. A standalone connection manager would need to implement SIM, bearer lifecycle, IP and frontend integration. Those interfaces are already present in ModemManager. |

Scores are engineering judgements out of ten. For this checkpoint they weight
control over wire calls and the time to a verifiable result. For the shipped
desktop they weight native GNOME integration, control of a single bearer and
maintenance across Tumbleweed updates.

- Sailfish [ofono-binder-plugin 1.1.44][ofono] selects an AIDL branch with
  `InterfaceType=aidl` and a configured `Device`. [libgbinder-radio 1.6.7][gb-radio]
  attaches VINTF-stable response and indication objects to the split services.
  The [data implementation][ofono-data] encodes `setupDataCall` and decodes the
  AIDL result. These are real AIDL calls. The client library's table has an AIDL
  transaction baseline and no V3 hash negotiation. Compatibility of the operations
  it uses with the frozen V3 parcels and Samsung's extensions needs a live check.
  The startup power-off request is unconditional in `binder_radio_new`. The
  procedure in the older modem study that toggles `Powered` or `Online` is outside
  this trial's wire allowlist. [Power implementation][ofono-power]
- For Droidian or any other downstream, identify the installed plugin and
  libgbinder-radio versions. The [Droidian snapshot][droidian] in the modem study
  implements HIDL, and the [Droidian development source][droidian-next] contains
  split AIDL clients. On this firmware the selection has to be proved from the
  exact build. A compatible wire type also needs the right manager protocol and
  callback stability for the private node's path.
- The [ModemManager plugin interface][mm-plugin] creates a modem from port probes.
  A plugin here would use the private Binder endpoint for control and associate
  the data netdev only after observing which interface Samsung reports and where
  it lives. The generic QMI, MBIM and AT probing paths have no Samsung Binder
  control port to probe. Keep the Binder reader and request allowlist in one
  place for the diagnostic tool and a future adapter.

### Desktop integration

Factory NetworkManager uses Meson with no `-Dofono=true` override. NetworkManager
1.58.1 defaults `ofono` to false and `modem_manager` to true. I also unpacked the
arm64 Tumbleweed `NetworkManager-wwan-1.58.1-2.1` RPM. It requires `ModemManager`
and `libmm-glib.so.0`. Its `libnm-wwan.so` has the
`org.freedesktop.ModemManager1` string and no `org.ofono` string. The existing
Sinopia image recipe names NetworkManager and ModemManager. Check the installed
`NetworkManager-wwan` split package before a desktop integration trial.
[Factory recipe][nm-spec] · [NetworkManager 1.58.1 switches][nm-options] · [arm64 RPM][nm-rpm]

GNOME Settings' Mobile Network panel enumerates ModemManager objects and uses
libnm for connection profiles. Factory's GNOME Settings build requires
`mm-glib`. GNOME Calls defaults to the `mm` provider for cellular calls. Upstream
also lists an optional oFono provider and describes it as inactive development.
Chatty's mobile account uses `MMManager` and ModemManager's messaging interface
for SMS. A stock oFono service does not populate the openSUSE Mobile Network
panel or Chatty's mobile account. Audio routing, IMS, SMS and voice each need a
separate trial after data.
[Settings WWAN code][wwan] · [Factory Settings recipe][settings-spec] · [Calls providers][calls] · [Chatty mobile account][chatty]

## Build and laptop check

```sh
telephony/build.sh
check=$(mktemp -d)
telephony/build.sh --native "$check/native"
telephony/test.sh "$check/native"
```

The first command puts the arm64 delivery in
`~/scratch/work/s10fe-telephony/delivery_R01/`. Both builds require a fresh output
directory. Podman uses the pinned Tumbleweed base, the distribution's compiler,
Linux UAPI headers, GLib and glibc development RPMs. On an amd64 host, the arm64
builder runs through the registered binfmt handler. Factory offers `ofono`,
but this client does not depend on it. Factory had no `libgbinder` or
`libglibutil` package at the check. The build downloads their pinned source
archives, verifies their SHA-256 values and links them statically into the
client. The shipped executable uses the distribution's glibc, GLib and GObject
at runtime. The BSD license files travel with the executable and the RPM
manifest records the toolchain. Fresh builds against the rolling repositories
can pick newer RPMs. A repeat with the same builder image and sources uses the
same build inputs. [Factory oFono package][ofono-spec]

The laptop exposes binderfs, and the test creates its own instance. The host
SELinux policy returned `EACCES` on `BINDER_SET_CONTEXT_MGR`. To test the actual
Binder driver without changing that policy, run the disposable VM test with the
same native build. It boots a laptop kernel with Binder built in and supplies no
disk, network interface or physical USB device. It uses the project-local QEMU
image by default. `S10FE_BINDER_TEST_VM_IMAGE` selects a different Podman image
with `qemu-system-x86_64` and `S10FE_BINDER_TEST_KERNEL` selects an x86-64 kernel
with built-in Binder and initramfs support.

```sh
telephony/test-vm.sh "$check/native"
```

The fixture checks the manager-only case, rejection of a malformed list, the
radio descriptor and stable AIDL metadata, both VINTF callback handles, one
baseband request and its acknowledgement. It checks SIM absent and present,
registration and data-call counts through Binder transactions, with a synthetic
baseband string and context ID excluded from the output. It does not run the
Samsung binaries or test traffic over a modem.

## Run on the tablet

These commands are for the coordinator, as root on Sinopia. Start with the
owner's agreement, the SIM removed, a cold `OFFLINE` CP, swap inactive and the
original EFS clean and block-read-only. These historical steps require the separate
R06 trial kit. The laptop probe alone cannot perform them. Check the
[radio preconditions][radio-trial]. Keep the kit and the unpacked arm64 delivery
in `/run`. Verify the kit archive against its own record. Use the same private
mount namespace for preparation, the probe and cleanup. Stop at the first error.

```sh
unshare --mount --propagation private /bin/sh
kit=/run/sinopia-radio-kit_R06
bridge=/run/s10fe-telephony/delivery_R01
probe=$bridge/binder-probe
binder=/run/sinopia-radio/binderfs/binder
(cd "$kit" && sha256sum -c SHA256SUMS)
(cd "$bridge" && sha256sum -c SHA256SUMS)
test "$(wc -l < /proc/swaps)" -eq 1
test "$(blockdev --getro /dev/by-name/efs)" = 1
test "$(cat /sys/devices/platform/cpif/modem_state)" = OFFLINE
export SINOPIA_KEEP=1
trap 'sh "$kit/modem/android-root.sh" clean' EXIT
sh "$kit/modem/android-root.sh" prepare "$kit/android-selinux.so"
sh "$kit/modem/android-root.sh" init
```

### `binder` and `services`

The R06 function `make_trial_binder` mounts a new Binder context at
`/run/sinopia-radio/binderfs`. The sandbox binds that instance as its `/dev/binder`.
The host sees the original node within the private mount namespace. A second
root terminal can enter that mount namespace by running `nsenter` with the
PID printed by `printf '%s\n' "$$"` in the setup shell. It stays in the host root,
so the glibc loader is available.

```sh
# Second root terminal. Substitute the setup shell PID for SHELL_PID.
nsenter --target SHELL_PID --mount -- /run/s10fe-telephony/delivery_R01/binder-probe \
    --list /run/sinopia-radio/binderfs/binder
```

Run `sh "$kit/modem/android-root.sh" binder` in the setup shell. While the
manager is live, run `"$probe" --list "$binder"` from the same namespace. Expect
`Services: 1`, `manager`, `No radio services` and exit 0. An ordinary invocation
without `--list` also exits 0 if the manager is live and reports no radio services.
Then run `sh "$kit/modem/android-root.sh" services`. It mounts a *new* Binder
context and starts the manager and rild without CPIF devices. While this stage
is live, run `"$probe" --list "$binder"` again. Zero radio services there is a
valid observation. Report any registered services and metadata without running
the callback probe in this stage.

R06 stops the manager at the end of `binder` and at the end of `services`.
`SINOPIA_KEEP=1` preserves mounts after a failure, so an existing node says
nothing about a live manager. The two early commands above have a timing window
with the current kit. For repeatable checks in those stages, have the kit expose
a bounded host callback or a ready/continue handshake inside its mount namespace.
For `binder`, signal ready after Android's successful `service list`. For
`services`, signal ready after the rild snapshot and before teardown. Run the
host command `"$probe" --list "$binder"` there, keep the same node, bound the
wait and stop the trial if the probe fails. This avoids changing the guest root,
creating another Binder context or widening any mount permissions.

### `radio` without a SIM

After `services` passes and the coordinator's radio review is complete, run
these lines in the setup shell. R06 keeps a successful `radio` stage active with
`SINOPIA_KEEP=1`, within the existing lease. Give the callback probe sole use of
the slot. A successful registration installs a new callback pair on the HAL.

```sh
sh "$kit/modem/android-root.sh" radio
test ! -e /run/sinopia-radio/radio/finished
test "$(cat /sys/devices/platform/cpif/modem_state)" = ONLINE
"$probe" --list "$binder"
"$probe" "$binder"
"$probe" --status slot1 "$binder"
sh "$kit/modem/android-root.sh" stop
sh "$kit/modem/android-root.sh" clean
```

Compare the list with the VINTF declarations. Expect version 3 for the main radio
interfaces. The default probe chooses the compatible slot1 modem if present,
otherwise a compatible slot2. It tries `getBasebandVersion` once. The result
is just `present` or `empty`. The status command reads the named slot's SIM,
data registration and data-call list. With no SIM, expect `sim: absent`, a state
other than `home` or `roaming`, and typically zero data calls. Data-call count by
itself is neither a registration check nor a proof of traffic. Stop on a radio
error, loss of `ONLINE`, timeout or unexpected slot. Verify EFS remains block
read-only in the kit's stop result. A clean stage can be followed by exiting the
namespace shell.

### With a test SIM

After the no-SIM check, use a fresh cold boot with a physical test SIM and the
owner's agreement on network use and charges. Repeat `prepare`, `init`,
`binder`, `services` and `radio` in a new private namespace. Recheck `ONLINE`
and the listed services, then run `"$probe" --status slot1 "$binder"` for the
slot in use. For slot2 use `--status slot2` only if its services are confirmed.
Expect `sim: present`. Record whether packet registration reaches `home` and
whether the data call list is empty or has active or dormant entries. A present
SIM does not establish that its applications are unlocked. Leave the SIM alone
if a PIN or PUK is needed or the slot is unexpected. Stop and clean as above.

A data session is the next hardware gate. Once registration and V3 callbacks
are confirmed, a reviewed implementation can add explicit transient
`setupDataCall` and `deactivateDataCall` for one operator-approved APN and one
owned context. It needs to verify where the returned `rmnet` link lives, assign
one network manager to the link and apply the returned IPv4/IPv6 addresses,
gateways, DNS and MTU. The kit unshares the guest network namespace. A response
from `setupDataCall` alone will not make that link reachable on the host. A
ModemManager bearer can expose the verified configuration to NetworkManager.
If the link is confined to the guest, agree on a narrowly scoped attachment and
review that change to the kit before trying traffic. The current bridge does
not activate a bearer or install routes. This work has no demonstrated need for
writing any tablet partitions.

## Wire allowlist

| Destination | Requests allowed in this build |
| --- | --- |
| AYH3 system service manager | Binder ping for readiness, `listServices`, non-starting `checkService` on listed radio names |
| Listed radio object | Binder `INTERFACE_TRANSACTION`, stable AIDL `getInterfaceVersion`, `getInterfaceHash` |
| One `IRadioModem` | `setResponseFunctions`, `getBasebandVersion`, the matching `responseAcknowledgement` if requested |
| Named slot in `--status` | `setResponseFunctions` on SIM, network and data, then one each of `getIccCardStatus`, `getDataRegistrationState` and `getDataCallList`, with matching acknowledgements if requested |

Callback registration uses two VINTF objects per queried interface and changes
only the registered Binder endpoints. The client requires a matching frozen
V3 hash before installing them. It accepts a matching serial and response code,
trusts only the parcel's bounded status fields and is limited to 20 seconds.
Indication payloads are left unread. The code has no radio power, shutdown,
reset, NV, factory-mode, unlock, identity-query or packet activation call. It
opens the supplied binderfs node and does not open modem device nodes. Use one
client at a time since `setResponseFunctions` can replace another client's
callbacks. Treat an unexpected indication requiring an acknowledgement as a
reason to reconsider a persistent client. The probe acknowledges its matching
solicited responses and allows itself to exit instead of becoming a permanent
HAL client.

Names outside the known radio descriptors and `manager` are counted and withheld.
The only strings from the HAL shown directly are the well-formed interface
hashes, which identify a public contract. Baseband text, SIM identifiers, cell
identity, network names, context IDs, IP settings and vendor log text never
enter the probe's output. Core dumps and libgbinder diagnostics are disabled in
the probe. Use the kit's filtered reports for Android's own logs.
[Frozen Android 15 radio AIDL][radio-aidl]

[manager]: https://android.googlesource.com/platform/frameworks/native/+/refs/tags/android-15.0.0_r1/libs/binder/aidl/android/os/IServiceManager.aidl
[manager-late]: https://android.googlesource.com/platform/frameworks/native/+/refs/tags/android-15.0.0_r17/libs/binder/aidl/android/os/IServiceManager.aidl
[parcel]: https://android.googlesource.com/platform/frameworks/native/+/refs/tags/android-15.0.0_r17/libs/binder/Parcel.cpp
[radio-aidl]: https://android.googlesource.com/platform/hardware/interfaces/+/refs/tags/android-15.0.0_r17/radio/aidl/aidl_api/
[ofono]: https://github.com/mer-hybris/ofono-binder-plugin/blob/89e78ff2faec474510c995301dd4e6b0717d6613/src/binder_plugin.c
[ofono-data]: https://github.com/mer-hybris/ofono-binder-plugin/blob/89e78ff2faec474510c995301dd4e6b0717d6613/src/binder_data.c#L2293
[ofono-power]: https://github.com/mer-hybris/ofono-binder-plugin/blob/89e78ff2faec474510c995301dd4e6b0717d6613/src/binder_radio.c#L352-L382
[gb-radio]: https://github.com/mer-hybris/libgbinder-radio/blob/4937906a3d5574333f285dd073a08ece028e9de1/src/radio_instance.c
[droidian]: https://github.com/droidian/ofono-binder-plugin/blob/828e0a0300ef46ead1231917ab78d45aee154bd5/src/binder_plugin.c
[droidian-next]: https://github.com/droidian/ofono-binder-plugin/blob/group/next/upgrade-gbinder/src/binder_plugin.c
[ofono-spec]: https://api.opensuse.org/public/source/openSUSE:Factory/ofono/ofono.spec
[mm-plugin]: https://github.com/linux-mobile-broadband/ModemManager/blob/main/src/mm-plugin.h
[nm-spec]: https://api.opensuse.org/public/source/openSUSE:Factory/NetworkManager/NetworkManager.spec
[nm-options]: https://github.com/NetworkManager/NetworkManager/blob/1.58.1/meson_options.txt
[nm-rpm]: https://download.opensuse.org/ports/aarch64/tumbleweed/repo/oss/aarch64/NetworkManager-wwan-1.58.1-2.1.aarch64.rpm
[wwan]: https://github.com/GNOME/gnome-control-center/blob/main/panels/wwan/cc-wwan-panel.c
[settings-spec]: https://api.opensuse.org/public/source/openSUSE:Factory/gnome-control-center/gnome-control-center.spec
[calls]: https://github.com/GNOME/calls/blob/main/README.md
[chatty]: https://gitlab.gnome.org/World/Chatty/-/blob/main/src/mm/chatty-mm-account.c
[radio-trial]: modem-study.md#4-trials-for-the-coordinator

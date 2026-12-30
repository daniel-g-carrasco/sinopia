# Reproducing the Android trials · R21 through R27a

Use the matching kit for each section. Use a fresh
result directory for each run. Keep raw logs, EFS copies and images on the
tablet. A successful test grants no permission for another step.

## GPS R01 · Passive Kepler inventory

Use the GPS archive alone on the running Sinopia system. No cold boot or
Android root is needed. The script only reports categories. It requires
the normal platform and misc sysfs views, proc, GNU coreutils and findmnt.
Keep the archive and extraction in a fresh private RAM directory.

```sh
set -eu
umask 077
echo '685663ef7cb717c4aacd516f2b5bb51f20583b8a44cbd407ff10e5ce6703e256  sinopia-gps-kit_R01.tar.gz' | sha256sum --strict --status -c -
mkdir gps-r01
tar -C gps-r01 -xpf sinopia-gps-kit_R01.tar.gz
cd gps-r01/sinopia-gps-kit_R01
sha256sum --strict --status -c SHA256SUMS
```

| Trial | Command | Limit | Expected | Repeat restriction | Owner present |
|---|---|---|---|---|---|
| Kepler inventory | `timeout -k 1 20 sh modem/android-root.sh gps-audit` | Usually seconds, 20 s plus 1 s grace | Exit 0 for the complete idle baseline below | Repeatable on this boot | No, passive observation only |

```text
gnss_mbox present
gnssif present
exynos_s2mpu present
mailbox bound
gnss_ipc match
santa AYH3
swap off
GNSS OFFLINE
CP OFFLINE
```

The module checks report presence. The mailbox and GNSS controller each
need a unique platform binding. The script compares the character device
numbers with misc sysfs without opening the node. It checks the signed
APEX file digest only on a read-only vendor mount. It samples two driver
states in sequence. Neither firmware acceptance nor reception is tested.
Keep the lines and exit status only. Exit 1 indicates an incomplete or
different baseline, 2 a wrong selection. Treat any timeout, other failure
or incomplete output as inconclusive. Stop here even on success. There is
no cleanup command, radio start, GPS service or receiver operation.

## R27a · FIVE integrity while the stock daemon waits

Use only the private R27a extraction on the matching AYH3 device. Start as
root on native ARM64 with the original read-only vendor mount. Use a fresh
executable tmpfs directory, swap off, no shell tracing, debugger or strace.
The prerequisites are bwrap, user namespaces, unshare, timeout, GNU sha256sum
and the basic shell tools used for R26. Do not mix kit revisions.

```sh
set -eu
umask 077
echo 'da79663c8ac7a1fd55ccd318b5f987a6851390767da120ff2fe1ea6b1e5c2a3e  sinopia-radio-kit_R27a.tar.gz' | sha256sum --strict --status -c -
mkdir integrity-r27a
tar -C integrity-r27a -xpf sinopia-radio-kit_R27a.tar.gz
cd integrity-r27a/sinopia-radio-kit_R27a
sha256sum --strict --status -c SHA256SUMS
```

| Trial | Command | Limit | Expected | Repeat restriction | Owner present |
|---|---|---|---|---|---|
| FIVE integrity | `SINOPIA_TEE_APPROVED=integrity-audit sh modem/android-root.sh integrity-audit` | About 10 s, guest limit 24 s plus 1 s grace | One stable category, exit 0. Prediction below. | No boot reservation | No, isolated observation only |

The expected line is `integrity-audit: none-no-cert-executable label-absent`.
A zero exit confirms a measurement, regardless of category. The first field
reports the FIVE level and, for a reset, the class of cause. The last field
says whether FIVE has a separate label. Neither reports PROCA authentication.
For `none-no-cert`, `none-tampered` and `none-bad-fs` the suffix
`-executable` identifies the expected daemon path. The suffix `-other`
can also reflect a loader, another mapping or an inherited cause.
`tampered` alone does not establish a change to the file. `none-ptrace`
indicates a recorded tracing reset. Keep only the categories.
`unavailable`, silence, timeout or any nonzero exit means no measurement.

The reader checks the executable mappings in the waiting child, samples
its proc entries twice and waits for the stock exit. The guest has an empty
dev directory and no Android properties, so the predecessor never reports
Ready. No trial library runs in the daemon. The platform libraries are
original files in tmpfs. The vendor libraries are bound from vendor. Keep
only the one line and exit status. Stop here for every outcome. No prepare,
stop, diagnostics or clean commands are needed.


## R26 · VaultKeeper dry run before the first storage read

Use only the private R26 kit on the matching AYH3 device. The trial runs
the installed daemon inside a disposable guest. It needs no device nodes
for storage, radio or TEE. It neither starts the TEE services nor opens
steady. There is no live preparation option. Keep the kit private.

Start as root on native ARM64 in a fresh executable tmpfs directory with
swap and shell tracing off. Use the same user namespace support, bwrap,
unshare, awk, timeout and GNU checksum tools as for the identity trial.
Require the read-only stock vendor tree. Do not copy files into vendor.

```sh
set -eu
umask 077
echo 'b5883bad0ed76a5b1c3618f6860c161356acd49e991761c0340dfbeecd2aff4b  sinopia-radio-kit_R26.tar.gz' | sha256sum --strict -c -
mkdir dry-r26
tar -C dry-r26 -xpf sinopia-radio-kit_R26.tar.gz
cd dry-r26/sinopia-radio-kit_R26
sha256sum --strict -c SHA256SUMS
```

| Trial | Command | Limit | Expected | Repeat restriction | Owner present |
|---|---|---|---|---|---|
| VaultKeeper dry run | `SINOPIA_TEE_APPROVED=vault-dry-run sh modem/android-root.sh vault-dry-run` | 5 s input parser, 24 s guest plus 1 s grace | Two lines below and exit 0 | No boot reservation | No, isolated input check only |

```text
vault-dry-run: system credentials, EM and build verified in vaultkeeperd
first VK read requested, stopped before storage, no TEE
```

Stop after this command regardless of outcome. Keep only the categories
and exit code. No prepare, stop or clean command is needed. The child
exits at the storage library boundary. A timeout is a failed trial.
This does not test the original storage library, TA authorization or
persistence. The predecessor property is a local fixture. No service is
started by a property change. The installed daemon and stock service
library run with two test libraries that never return storage or TEE data.
Do not install these libraries or mix kit revisions.

## R25 · Boot categories only (completed)

Use the new standalone kit for the follow-up after the R24 comparison.
On native ARM64 as root, with swap off, verify the archive against the
R25 record before extraction. Stop on any failure. Start in the directory
containing the archive. Keep only the category lines and exit status.

```sh
set -eu
umask 077
sha256sum sinopia-radio-kit_R25.tar.gz
# Compare with the recorded digest before continuing.
mkdir boot-r25
tar -C boot-r25 -xpf sinopia-radio-kit_R25.tar.gz
cd boot-r25/sinopia-radio-kit_R25
sha256sum --strict -c SHA256SUMS
```

| Trial | Command | Limit | Expected | Repeat restriction | Owner present |
|---|---|---|---|---|---|
| Boot categories | `SINOPIA_TEE_APPROVED=boot-audit sh modem/android-root.sh boot-audit` | 5 s parser | Categories, review reminder, exit 0 | None | No |

The selector prevents an accidental run. This kit has no other trial.
KG is a local boot index and name, or `unknown`. RP compares the decimal
B field to the **fixed AYH3 reference**. SVB has a separate version scheme
and is `not-comparable`. Missing or duplicate optional keys are flagged.
Exit 0 only means the inventory passed the input checks. Stop and review
the categories regardless of the result. No access to partitions or TEE.

## R24 · Two-copy comparison only (completed)

Historical procedure for the completed comparison. The owner subsequently
waived repeated approvals for equivalent read-only checks. R25 does not
require another comparison and does not ship the reader.

Use a trusted ARM64 root shell with tracing and swap off. Use a fresh,
executable tmpfs directory. Keep other trials and storage users stopped.
Do not start Android, mount a partition or change block flags.

Check the archive against the SHA-256 in the R24 record. Stop on any
error. The kit contains a static reader and its checksum only.

```sh
umask 077
ulimit -c 0
cd /run
sha256sum sinopia-radio-kit_R24.tar.gz
# Continue only after verifying the hash.
mkdir -m 700 compare-r24
tar -C compare-r24 -xpf sinopia-radio-kit_R24.tar.gz
cd compare-r24/sinopia-radio-kit_R24
sha256sum --strict -c SHA256SUMS
```

| Tablet stage | Exact command from kit root | Time | Expected result | Same boot | Owner at controls |
|---|---|---|---|---|---|
| VK comparison | `SINOPIA_STEADY_APPROVED=vk-compare ./vk-compare` | 5 s reader alarm | One line and matching exit status | One approved invocation, no retry | Yes, separate decision |

Keep only the category and exit status. Stop after every outcome.
`agree` (0) means both complete copies matched. `differ` (1) means
both reads succeeded and a byte differed. `error` (2) includes a
missing approval, failed checks and short reads. Treat any other
outcome as unknown. Do not repair, export, trace or retry. The alarm
cannot bound an uninterruptible kernel wait. There is no prepare, stop,
cleanup or automatic follow-up stage. Matching copies cannot establish
the state of protected storage.

The writable experiment is confined to the laptop VM. No tablet command
exists for that step. Do not adapt the R21 supervisor to run it.


## R23 · Read-only boot inventory and guest identity

Use the R23 private kit for both checks. The owner has authorized these
two read-only checks. The coordinator can run them without further
approval. The existing per-command selector prevents a mix-up between
stages. It grants no access to the TEE, modem or storage partitions.
Start with a trusted ARM64 root shell, tracing off and swap off.
Use the normal read-only vendor mount. If its build file is missing,
stop. Do not mount any device or run the R21 stages for these checks.

Check the SHA-256 against the R23 record before extraction. Start in
`/run` with the archive there. Use a fresh directory on executable tmpfs.
Keep the directory private and preserve file modes with `tar -p`.
Restricting all files to their owner prevents the system reader from
executing. Stop on any error.

```sh
umask 077
ulimit -c 0
cd /run
sha256sum sinopia-radio-kit_R23.tar.gz
# Continue only after verifying the hash.
mkdir -m 700 identity-r23
tar -C identity-r23 -xpf sinopia-radio-kit_R23.tar.gz
cd identity-r23/sinopia-radio-kit_R23
sha256sum --strict -c SHA256SUMS
```

| Tablet stage | Exact command from kit root | Time | Pass criterion | Same boot | Owner at controls |
|---|---|---|---|---|---|
| Boot inventory | `SINOPIA_TEE_APPROVED=boot-audit sh modem/android-root.sh boot-audit` | 5 s parser limit | Category lines, `boot-audit complete, review required` and exit 0 | No reservation | No |
| Guest identity | `SINOPIA_TEE_APPROVED=identity-audit sh modem/android-root.sh identity-audit` | Input 5 s, guest 24 s in parallel, 1 s kill grace | Exit 0 and `identity-audit system credentials verified, boot inputs and build match` | No reservation | No |

Run the first row and check its exit status before the second. The two
required Android boot fields are `em.did` and `em.status`. Expect
`length-ok` and `zero` from bootconfig, an orange verified boot state
and warranty category `one`. Missing `flash.locked` and
`vbmeta.device_state` are expected here. An explicit contradiction
of the previously observed unlocked state still fails the check.
Keep only category lines, completion messages and exit codes.

Review `hdm_status` separately. The stock software mask can affect
whether Android stops cass. A simple mask gives `cpm-bit-set` or
`cpm-bit-clear`. Pairs and unknown formats give `review`. These
categories are observations only. Do not infer permission to run a
service from them. The second row sends only the two required boot
inputs and the build information to an isolated reader. Its private
property area disappears on exit. Neither row needs prepare, stop,
diagnostics or clean. Stop after the second row. Keep the kit private.

For a laptop replay, set `S10FE_VK_VM_SYSROOT` as for the R21 VM and
optionally point `S10FE_IDENTITY_KIT_DIR` at a verified extraction of
this kit. Without that variable the tests build from source. Run
`python3 -B -m unittest discover -s tests -p test_android_vault_vm.py -k test_identity`.
The identity VM uses synthetic boot inputs only. The laptop needs the
Linux `bootconfig` tool. It appends a 62-key test configuration to a
temporary initramfs. The guest checks the kernel exports directly.

## R21 · Tablet

Run as root. Start a private mount shell and stay in it until cleanup.
Check the archive against the hash in the R21 record before extracting it.
Run these commands one at a time and stop on error.

```sh
unshare --mount --propagation private /bin/sh
cd /run/sinopia-radio-kit_R21
umask 077
unset SINOPIA_TEE_APPROVED SINOPIA_KEEP_RAW SINOPIA_TRACE SINOPIA_HOLD
sha256sum --strict -c SHA256SUMS
```

Use R23 above for the boot checks. The R21 procedures below are
historical references. They require a separate owner decision.

**TEE**. Pick exactly one TEE row. Each command includes the checks,
prepare, daemon hashes, init, a second device check, the selected level,
stop, diagnostics, filtered copy, clean and final checks. Do not prepare
manually. Keep the owner at the controls and start from a cold boot.
For each step 4 row obtain separate written approval for that exact level.
Review 4a before deciding on 4b. The assignment on each command line
applies only to that invocation. R21 does not authorize either one.

**Radio**. Use a separate cold boot and the manual rows in order. Check
the radio prerequisites in the R14 record first, including swap off,
read-only EFS, CP OFFLINE and an unused custos loader. Set
`export SINOPIA_KEEP=1` before prepare. On failure skip further starts,
stop if the radio control directory exists, collect diagnostics when
prepared and always clean. Check the stage status independently of
cleanup. The passive CASS reader sends no replies. R14 observed a CP
crash before the first required sample. This table gives test criteria,
not a prediction of success. R21 does not request another radio attempt.

The owner column applies to the whole selected trial, including its
cleanup. Common steps alone require no owner. Times describe guest
limits or sampling windows. Host mounts, copies and teardown add time
and have no overall deadline. A guest timeout allows two more seconds
for forced shutdown.

| Tablet stage | Exact command from kit root | Time | Pass criterion | Same boot | Owner at controls |
|---|---|---|---|---|---|
| TEE 3a | `sh modem/android-tee-trial.sh tee-base /run/r21-base` | 55 s guest, 68 s observer including kill grace | tzdaemon Ready, stable, orderly stop | One reservation per boot for all TEE levels | Yes |
| TEE 3b | `sh modem/android-tee-trial.sh tee /run/r21-tee` | 55 s guest, 68 s observer | Both Ready, stable, empty driver directory | Cold boot after any TEE attempt | Yes |
| TEE 4a | `SINOPIA_TEE_APPROVED=tee-driver sh modem/android-tee-trial.sh tee-driver /run/r21-driver` | 55 s guest, 68 s observer | Both Ready, driver-evidence, stable | Cold boot, protected state may persist | Yes, separate approval |
| TEE 4b | `SINOPIA_TEE_APPROVED=tee-vault sh modem/android-tee-trial.sh tee-vault /run/r21-vault` | 55 s guest, 68 s observer | 4a checks, native property 1, exact socket listening, stable | Cold boot after review of 4a, protected state may persist | Yes, separate approval |
| Prepare | `sh modem/android-root.sh prepare ./android-selinux.so` | Six linker runs of up to 10 s each | Read-only system and APEX mounts, six checks pass | Clean before repeating | No |
| Init | `sh modem/android-root.sh init` | 25 s | Private init and property round trip, init-ok | Stage directory blocks reuse until clean and prepare | No |
| Binder | `SINOPIA_HOLD=60 sh modem/android-root.sh binder` | 25 + 60 s | Private manager listed, live throughout hold | Rebuild through init after clean | No |
| Services | `SINOPIA_HOLD=60 sh modem/android-root.sh services` | 60 + 60 s | Helpers exit 0, RIL_Init then missing CPIF, rild exits 255 | Rebuild through binder after clean | No |
| Radio | `SINOPIA_TRACE=1 sh modem/android-root.sh radio` | +30 and +60 s after CBD launch, 180 s lease, 240 s guest | ONLINE, boot_done 1, four live processes and required radio services at both samples | CP and custos state survive clean, cold boot required | Yes |
| Stop | `sh modem/android-root.sh stop` | Radio waits up to 20 s for completion, TEE normally already finished | Supervisor result 0, EFS still read-only | Needs trial state before clean, does not reset CP | As for trial |
| Diagnostics | `sh modem/android-root.sh diagnostics` | Local filtering, no fixed limit | Fresh filtered directory in /run | Repeat before clean, after supervisor termination | As for trial |
| Clean | `sh modem/android-root.sh clean` | Unmount and mapper removal, no fixed limit | Trial mounts and mapping gone | Repeatable, boot reservations remain | As for trial |
| Standalone inputs | `sh modem/android-root.sh inputs /run/r21-inputs` | Copy and image hash, no fixed limit | NV size and radio image hash verified on a dedicated empty tmpfs | New empty tmpfs needed, caller must unmount | No |

During either hold use the optional bridge only while
`/run/sinopia-radio/STAGE/report/holding` exists, replacing STAGE with
`binder` or `services`. The bridge is separate from the kit. A hold can
range from 0 to 120 seconds. For a successful live radio run perform
the bridge and Wi-Fi observations from R14 before stop. The standalone
inputs row is outside both sequences. With swap off and EFS read-only,
create `/run/r21-inputs` with mode 0700 and mount it with
`mount -t tmpfs -o size=96M,mode=0700,noswap,nosuid,nodev,noexec tmpfs /run/r21-inputs`.
Always run `umount /run/r21-inputs` afterwards. Never export its contents.

## TEE output and failure handling

Check the final `END` line. Each field is a command status or `SKIP`
for an inapplicable or unreached step. Require `rc=0` and review
`tee.txt`. The only normal skip is `raw=SKIP`. The runner takes the
stage lock before preparing anything. A preflight rejection leaves other
trials alone. After preparation starts it attempts clean even if the
level fails. If the TEE directory exists, stop and diagnostics run even
on a failed level. A failed stop does not suppress diagnostics.
If clean fails, stay in the same shell and inspect the failure before
retrying clean. An uncatchable kill or a kernel panic can interrupt cleanup.

A fresh or empty output directory receives only `tee.txt`. To preserve
private traces for a local investigation only, prefix the chosen command
with `SINOPIA_KEEP_RAW=1`. This copies only available regular files named
`strace`, `kmsg`, `output` and `events` into a separate random directory
under /run (0700, files 0600). Never export that directory.

Stop the series on any nonzero code, missing report, RPMB write request,
monitoring gap, panic, missing driver evidence when required, or unexpected
steady access. The observer can request a stop after a write request.
It cannot undo a write or certify unchanged protected state. Descriptor
checks are snapshots of visible tasks. Keep other TEE users stopped.
The reservation in /run cannot distinguish warm and cold boots.

## Repacking the R21 kit

R21 keeps the five compiled components from R18. Verify the input kit, take
the eight shipped script files from the R21 source tree and generate a
new sorted `SHA256SUMS` over the thirteen payload files. The delivered
archive uses sorted members with zero tar timestamps and numeric owner and
group zero. Its gzip header records the tar name and the original packaging
timestamp. A kit repacked from the merged tree includes the shared Android
root and report reader and has a new digest.

## Laptop reference

From the extracted R21 kit root on x86-64, as a regular user with
QEMU and bubblewrap, set the paths below. These probes are independent
of both tablet sequences. All are repeatable without the owner.

```sh
root=$HOME/scratch/work/s10fe-radio-android
system=$root/system-a/system
vendor=$HOME/scratch/work/s10fe-firmware-AYH3/super/vendor
set -- "$system" "$vendor" "$root/runtime" "$root/i18n"
probe() { nice -n 19 ionice -c3 sh modem/android-root.sh "$@"; }
```

| Laptop stage | Exact command | Time | Expected observation |
|---|---|---|---|
| APEX | `probe probe-apex "$system"` | Extraction, no fixed limit | Two payload sizes |
| Link | `probe link "$@"` | Nine runs of up to 10 s | All nine lists pass the library checks |
| Init probe | `probe probe-init "$@"` | 10 s | Property round trip or host label failure |
| Private init probe | `probe probe-private-init "$@" ./android-selinux.so` | 25 s | Namespace checks, known property area failure under QEMU |
| Binder probe | `probe probe-binder "$@"` | 10 s | Known BINDER_VERSION ENOTTY under QEMU |

A host limitation is an incomplete probe. Only native stages establish
tablet readiness.

## ARM64 tests on the laptop using RAM only

From the repository, export `S10FE_VK_VM_SYSROOT` to a local ARM64 Linux root
with strace, unshare, bwrap, their loader and libraries. The test uses the existing local
Podman image `localhost/s10fe-userdata-vm`, the ARM64 Image and BusyBox
under `~/scratch/work/s10fe-boot-userdata/vm-arm64`, the extracted AYH3
trees above and the local AOSP compiler named in `modem/android-identity-kit.py`.
The identity tests use the local `localhost/s10fe-gpu-build` image to compile
the ARM64 reader unless a verified kit directory is supplied.
The tests build a temporary initramfs under `TMPDIR`. Use a tmpfs such as
`/dev/shm` for `TMPDIR` to keep it in RAM. No network, host
disk, tablet, TEE or modem is attached to QEMU. The Android daemons and
generated disk images stay out of the kits and repository. The private R23, R26 and R27a kits include an Android runtime subset.
R26 and R27a bind the installed daemon read-only after checking its digest.
Use `S10FE_INTEGRITY_KIT_DIR` for the verified R27a extraction and `-k integrity`.
The generic VM must report FIVE unavailable. The host checks the category
reader separately with synthetic proc entries.
Use `S10FE_DRY_KIT_DIR` for the verified R26 extraction and `-k dry_run`
for the threshold tests. The writable VM test also checks a separate
serial event model with artificial protected completion markers.
The model is never shipped to the tablet.

`nice -n 19 ionice -c3 python3 -B -m unittest discover -s tests -p test_android_vault_vm.py`

A skipped test leaves the VM unverified. The VM checks rejection of missing boot
inputs, the prerequisite wait, missing and ordinary file errors, and
cass waiting after a local socket connection. Laptop tests can be repeated without the owner.

To test the extracted R25 kit, set `S10FE_BOOT_KIT_DIR` to its root
and select `-k boot_only`. The writable test also requires tracefs with
block request events in the guest. The R25 observers run on synthetic
inputs only and are excluded from the tablet kit.

The R24 tests need sfdisk, zstd and the matching compressed loop module
from the local VM kernel tree. They use GPT images in RAM. The reader
test checks both read ranges and compares the partition before and
after each case. To test a verified extraction instead of a fresh build,
set `S10FE_COMPARE_KIT_DIR` to the extracted kit root and select
`-k compare_on_gpt`. The writable test (`-k writable_preparation`) runs
the stock daemon without a TEE, followed by a separate ordering model.
It has no forced timeout. Other VM runs have a 210 s QEMU limit.

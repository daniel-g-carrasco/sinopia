# Bounded camera trials

Launch on the tablet as root. The touch UI runs as the graphical user. The kit handles local stages only. Connection and
collection belong to the separate `tools/tablet-run.sh`. Never start overlapping
trials. Use an unused result name immediately below `/run` for each run.

## Call trials

Use the verified kit under `/run`. In **each** root terminal run
`cam=/run/sinopia-camera-kit_R25/camera/android-camera-service.py`.
Keep swap off. Never overlap two trials. The second terminal is for
consent and checks only. The coordinator can run the headless measurements
with explicit file approval, without GTK, Wayland or taps. Frame only
the agreed test scene. The call session requires the owner at the tablet.

| Step | Command or touch | Time and expected observation | Owner at screen |
| --- | --- | --- | --- |
| Front, right edge up | `python3 -I "$cam" --measure /run/v25f 5 front` | FAST/FAST, auto fps. Expect device 270°, rotation 0°, mirrored. Check `list/quality.txt` for legal pairs | No |
| After READY, terminal B | `(umask 077; set -C; : > /run/v25f/consent)` | Within 120 s. Repeat with the matching directory for **each** measurement below | No |
| Front, top edge up | `python3 -I "$cam" --measure /run/v25top 5 front` | Device 0°, rotation 270°, portrait | No |
| Front, left edge up | `python3 -I "$cam" --measure /run/v25left 5 front` | Device 90°, rotation 180°, landscape | No |
| Front, bottom edge up | `python3 -I "$cam" --measure /run/v25bottom 5 front` | Device 180°, rotation 90°, portrait | No |
| Manual fallback, right edge up | `SINOPIA_CAMERA_ANGLE=270 python3 -I "$cam" --measure /run/v25manual 5 front` | Bypass SensorProxy only for a known fixed pose | No |
| Rear comparison | `python3 -I "$cam" --measure /run/v25r 5 rear` | Right edge up, rotation 0°, no mirror | No |
| Bright scene | `python3 -I "$cam" --measure /run/v25light 10 front` | Target ≥24 delivered fps. Compare steady and sensor rates | No |
| Disable sharpening | `SINOPIA_CAMERA_EDGE=OFF python3 -I "$cam" --measure /run/v25soft 10 front` | Same scene and AE range as v25light | No |
| No processing | `SINOPIA_CAMERA_NR=OFF SINOPIA_CAMERA_EDGE=OFF python3 -I "$cam" --measure /run/v25off 10 front` | Compare texture, halos and flat-area noise | No |
| Quality NR | `SINOPIA_CAMERA_NR=HIGH_QUALITY SINOPIA_CAMERA_EDGE=OFF python3 -I "$cam" --measure /run/v25nr 10 front` | Compare to v25soft | No |
| Quality NR and edge | `SINOPIA_CAMERA_NR=HIGH_QUALITY SINOPIA_CAMERA_EDGE=HIGH_QUALITY python3 -I "$cam" --measure /run/v25hq 10 front` | Compare to v25nr | No |
| Variable rate | `SINOPIA_CAMERA_FPS=15..30 python3 -I "$cam" --measure /run/v25var 10 front` | Only when 15..30 is listed for ID 1 | No |
| Fixed rate | `SINOPIA_CAMERA_FPS=30..30 python3 -I "$cam" --measure /run/v25fixed 10 front` | Only when 30..30 is listed for ID 1. Compare exposure, ISO and cadence | No |
| Read measurements | `grep -E '^(sample=|I420 )' /run/v25f/video.txt` | Check `output=` before viewing a sample. Use the matching directory | No |
| Portrait middle sample | `python3 -I "${cam%/*}/android-camera-png.py" "$viewer_uid" "$samples/middle.i420" 720x1280 v25top.png` | Use the printed sample path and numeric viewer UID. No additional mirror | For judgement |
| Landscape middle sample | `python3 -I "${cam%/*}/android-camera-png.py" "$viewer_uid" "$samples/middle.i420" 1280x720 v25soft.png` | Set `samples` to the printed private directory and `viewer_uid` to the graphical user's numeric UID. Choose a new PNG name per trial | For judgement |
| Still reference | `SINOPIA_CAMERA_SIZE=full SINOPIA_CAMERA_TEMPLATE=still unshare --mount --propagation private sh "${cam%/*}/android-camera-trial.sh" front /run/v25photo` | Same subject. Give fresh consent. Compare at the same display size, accounting for the different crop | Yes |
| Publish, terminal A | `python3 -I "$cam" --calls` | Keep running. Wait for WINDOW MAPPED | Yes |
| Extended call, separate launch | `python3 -I "$cam" --calls I420 300` | After short trial, close old launcher. Up to five minutes with a connected consumer | Yes |
| Approve | Hold the desired pose, select `Automatico` or the actual upper edge, `Prepara` then `Consenti condivisione` | Wait for `Sinopia Video/Source ready`. Start a client within 110 s of READY | Yes |
| Enumerate, terminal B | `python3 -I "$cam" --check list` | `sinopia.camera Video/Source active_links=0` before capture | Yes |
| Generic client | `python3 -I "$cam" --check sample` | Up to 40 s. Discard warmup and receive six I420 frames. Sensor then closes | Yes |
| After last disconnect | `python3 -I "$cam" --check list` | Expect nonzero and `no Sinopia Video/Source`. Repeat approval and sample in the same window | Yes |
| New approval, then Firefox | `python3 -I "$cam" --check firefox` | Allow 30 s to fetch the page. Tap `Prova Sinopia` and allow camera | Yes |
| New approval, then Chromium | `python3 -I "$cam" --check chromium` | Exit Chromium before launching. Use the same page test | Yes |
| Stop | `Arresta` in the page or GTK window | Check clean END and EFS. Lock screen during a separate trial to check revocation | Yes |
| Alternate format | `python3 -I "$cam" --calls NV12` or `python3 -I "$cam" --calls YUY2` | Close the previous launcher first. Repeat approval and sample | Yes |
| Isolated graph on laptop | `python3 -B -m unittest discover -s tests -p test_camera_pipewire.py` | Synthetic samples in three formats. No desktop access | No |

`--measure /run/NEW_NAME N [front|front:2|rear]` accepts 1–300 whole seconds.
After each run wait for `END` with `clean=0 efs=0 rc=0` and check the
launcher exit code and `video.txt`. Compare like-for-like under fixed
lighting. Recheck dim light with new directory names. Start with the
automatic range. Explicit ranges must match one advertised pair with
maximum ≤30. Read `fps=` and `pipeline_depth=` for the chosen ID before
trying overrides. Unsupported settings fail before the sensor opens.
`SINOPIA_CAMERA_NR` and `SINOPIA_CAMERA_EDGE` each accept `OFF`, `FAST`
or `HIGH_QUALITY`. All three selectors also apply to `--calls`.
Hold the pose from before launch until shutdown. Automatic mode claims the
system accelerometer briefly even for a locked-screen measurement. If it
cannot determine the pose, hold the tablet more upright or choose the
explicit angle for the edge that is actually uppermost. Keep all samples
and conversions on the tablet. Collect only filtered files.

Call mode defaults to 15 s. `--calls I420 300` extends that session's
request window. It still needs explicit GTK approval and a consumer.
The launcher checks 60 MiB of free space independently of duration.
Once the last consumer leaves, wait for `END` with clean shutdown and
the idle UI. Repeat **Prepara → Consenti condivisione** before each new
client. Stop and close the window when done. No call samples are saved. The private FIFO disappears on cleanup.
The browser page confirmation only means it loaded. Check actual video,
an asymmetric object, the indicator and shutdown with Daniel. Both the
remote front stream and local sample are already mirrored. Leave the extra
local reflection unchecked. Test lock with an active consumer, then unlock,
check absence with `--check list` and relaunch the service for a new approval.
See [browser requirements](camera-integration.md#browser-access).

## Touch camera

Use the verified kit in RAM and an unlocked local GNOME session on
`seat0`. Keep the root terminal connected. Start one instance and wait
for `WINDOW MAPPED`. The window must be mapped, active and have completed
a paint cycle. Confirm visibility with the owner. Missing display, missing
GTK bindings, startup timeout or a locked session must stop the launch.
The command never installs software. No separate consent file is needed.

| Step | Command or touch action | Budget or result | Owner |
| --- | --- | --- | --- |
| Start in a root terminal | `python3 -I /run/sinopia-camera-kit_R25/camera/android-camera-service.py` | Up to 25 s to connect and 25 s to confirm the window | Present |
| Force −1 EV | `SINOPIA_CAMERA_EV=-10 python3 -I /run/sinopia-camera-kit_R25/camera/android-camera-service.py` | Single fixed choice instead of automatic exposure compensation | Present |
| Check single-frame processing | Compare `Sinopia · automatica`, `Sinopia · senza filtro` and `JPEG Samsung`, same EV and scene | Check ISO, time, focus, detail and noise. Reapply settings and approve each time | Yes |
| Measure calls | `python3 -I /run/sinopia-camera-kit_R25/camera/android-camera-service.py --video` | Fresh launcher, three private I420 samples per approval | Present |
| Measure | Select side, `Prepara` → `Consenti e attiva` → `Misura` | Up to 4 s or 120 requests, then automatic shutdown | Yes |
| Synthetic stream on laptop | `python3 -B tests/test_camera_quality.py` | Three artificial producer delays, no devices | No |
| Prepare | Select camera, EV and upper edge, leave `Raffica · scena ferma` off, tap `Prepara` | Cold setup, roughly 38 s to READY on R20 | Yes |
| Approve | `Consenti e attiva` | Once per session, within 110 s. Keep the device still for metering | Yes |
| Shoot | `Scatta`, repeat once after review | Full-size JPEG, Sinopia by default | Yes |
| Review and save | `Salva in Immagini / Sinopia` | New 0600 file in the user's private Sinopia folder | Yes |
| Switch | Select `Frontale` or `Frontale ampia`, then `Cambia e prepara` while active | Wait for clean shutdown and a fresh approval. From idle tap `Prepara` | Yes |
| Merge | Select `Raffica · scena ferma`, prepare, approve, then `Scatta` | Four consecutive exposures, aligned PNG. Save separately | Yes |
| Stop | `Arresta` | Wait for END, clean, EFS and sensor shutdown | Yes |
| Expire | Approve a fresh session and leave idle | 20 s after metering, no final image | Yes |
| Revoke | Lock the screen or close the window | Service exits after stopping any trial. Relaunch after unlock | Yes |

The default reads SensorProxy when preparing. A manual upper edge overrides it. Hold that orientation until the session ends. The picture
area displays only the last capture. JPEG review applies embedded orientation
to a display copy, preserving original bytes on save. Merged PNG pixels
are rotated during conversion. Saving requires `xdg-user-dir PICTURES`,
a dedicated Pictures folder and a user-owned 0700 `Sinopia` subdirectory.
Nothing is saved there until requested. A new review replaces the previous
in-memory photo. Save before closing. In-flight images and source buffers
are temporary. Filtered reports remain in the printed `/run/sinopia-shot-*`
directory. Check `END`, P0/SS0 or P1/SS1 shutdown and JPEG validation
after each trial. Use only one trial at a time.

### Exposure and photo comparisons

For the photo application start with `Automatica` in the exposure menu
and `Sinopia · automatica` for the single photo. They are independent.
On AYH3 a still with no explicit compensation samples near-white luma
during metering, chooses a value once for that session and gives AE up to
three more previews within the original time and frame budgets. Reopen
when changing the scene. The rule and limitations are in the
[quality study](photo-quality-study.md#r22-single-frame-comparisons).
Read `clip_ppm` and `chosen_steps` in `frame/result.txt` alongside
`EV_steps` returned by the HAL. An explicit step count including zero
bypasses the decision. A terminal override takes precedence over the UI.

`processing.txt` gives the frame number, filter decision and elapsed
processing plus JPEG encoding time for Sinopia singles. Compare with and
without the extra filter on the same AF and exposure. Both use the HAL
still YUV and the same JPEG encoder. Samsung JPEG preserves the original
BLOB. Fusion remains optional for a stationary subject.

### Preview measurement

Close the photo application before starting `--video`. Use the same
front camera in bright light and in dim light, with fresh approval each
time. Include some motion to check smearing. The trial requests one
1280×720 PREVIEW stream. It prefers an advertised variable range ending
at 30 fps. Check `video target fps` for the requested range. Automatic
highlight compensation applies only to metered stills. No audio, no live
viewfinder, no network and no call client are involved.

After a clean measurement the printed `/run/sinopia-video-*` directory
(0700) contains only `start.i420`, `middle.i420` and `end.i420` (0600).
Each contains 1,382,400 bytes, rotated and mirrored exactly as sent to
PipeWire. `I420 1280x720` describes the incoming stream. `output=` gives
the actual stored and published dimensions. Do not rotate again. The middle sample
is the interior frame closest to half the requested duration from the
first sensor timestamp. Each `sample=` row gives the frame number,
full-plane Y `mean`, population `variance`, `stddev` and `clip_ppm`
(fraction of Y codes ≥250, in millionths rounded down). For a still
comparison hold lighting and subject fixed, match ISO and exposure and
allow for cropping. Standard deviation includes scene contrast. A flat
target makes noise easier to compare. Metered still `clip_ppm` uses a
subsampled preview before compensation. Its thresholds are unchanged.

`video.txt` retains per-frame exposure in ns, ISO, actual NR/edge codes,
sensor timestamp and submit-to-packed and submit-to-service latency in ms.
The summary adds the requested modes, applied target range, HAL pipeline
and buffer limits and selected depth. `requested` counts accepted requests,
`delivered` counts packets consumed for measurement or sent to the call
helper, and `lost` includes drained frames withheld on disconnection.
Delivery to the helper cannot prove browser display. Native counts in
`frame/client-frame.log` distinguish loss before transport. An aborted
trial may have only the native counters.

Compare `fps` (including startup and drain), `steady_fps` (first to last
complete packet), `sensor_fps` and maximum gaps in each clock domain.
Shallow hardware queues and low light can limit all three. Latency can
span several exposure periods even when throughput improves. Compare
client, service and provider CPU percentages between trials with matched
light, exposure and ISO. 100% is one CPU. Provider sampling checks process
start time. Missing samples give −1. System busy includes unrelated work.
The video stage omits syscall tracing and verbose HAL logs. Registration,
enumeration, numeric client status and driver summaries remain available.

### Local protocol

One Unix `SOCK_SEQPACKET` listener under a fresh root-owned 0711 directory in
`/run`, socket 0600 owned by the active user. The service starts the GTK
child directly with that UID, primary GID, no supplementary groups and
a minimal Wayland environment. It checks `SO_PEERCRED` against that live
child and verifies `SCM_CREDENTIALS` on each packet. A second process with
the same UID cannot act as the client. The launcher checks logind for
the same foreground local unlocked Wayland login at startup, on commands
and periodically (~350 ms plus scheduling and logind latency). Loss of
that identity, login query failure, disconnection or child exit revokes
the session. The UI also listens for GNOME screen locking. This trusts
the desktop and the launched process. A credential check alone cannot
prove a physical tap.

Each command is a JSON array, one per packet, up to 512 bytes. Unexpected
commands terminate the connection. No paths, caller-supplied UIDs or
shell commands are accepted.

1. `["mapped"]` receives `["idle",limits,modes]`. No sensor is active.
2. `["open","rear",-10,"HIGH_QUALITY","HIGH_QUALITY","jpeg","270"]`
   selects side (`rear`, `front`, `front:2`), integer compensation steps (null for automatic stills),
   noise reduction, edge, profile (`auto`, `plain`, `jpeg`, `yuv` or `video`) and clockwise angle (or `auto`).
   `["switch",…]` takes the same arguments during an active session. It
   waits for the previous clean END. Photos use high quality, video defaults to FAST.
3. After `preparing`, `["ready",challenge]` allows one
   `["approve",challenge]` from the active window. The root supervisor
   writes approval to the trial's private stdin pipe. EOF cancels. No
   public marker authorizes the application. `opening` precedes
   `["active",remaining]` after metering. For `--calls` approval enters
   `listening` and publishes the node. The first active PipeWire link
   releases the trial pipe and `opening` leads directly to `capturing`.
4. `["shoot"]` requests one JPEG. In YUV mode `["burst",4]` requests a
   merged PNG (protocol also accepts 2 or 8 within the remaining budget).
   After `capturing`, `["photo",extension,remaining]` carries one sealed
   memory file descriptor via `SCM_RIGHTS`. The receiver never opens a
   root photo path. The next event is `active` or `closing`.
   The dedicated video launcher sends `["record"]` once. It receives
   `recorded` after clean shutdown without any image descriptor.
5. `["close"]` cancels pending approval, switching or capture and requests
   orderly shutdown. `closing` precedes `idle`. A failed trial can emit
   `failed`. The native session limits below remain authoritative.
   Closing the window also disconnects the service.

## Diagnostic test matrix


Times are budgets or estimates. Guest deadlines exclude setup and reporting.
Run the command for **one** branch per session. The stage rows describe the
work done automatically by the same command.

| Test | Command or automatic step | Duration | Expected result | Owner at keyboard |
| --- | --- | --- | --- | --- |
| Laptop regression, no devices | `python3 -B -m unittest discover -s tests -p test_camera_trial.py` | A few seconds | Runner tests pass with Bubblewrap and user namespaces | No |
| Replay filtered device-free stops | `python3 -B -m unittest discover -s tests -p test_android_camera.py -k tablet_service_reports` | Under a second | Five recorded stops accepted (R06 through both R09 attempts), conflicting evidence rejected. Set `S10FE_CAMERA_REPORTS` to the parent of the original report directories for full trace replay | No |
| Namespace guard, outside a private mount namespace | `sh "$trial" rear /run/camera-guard-01` | Seconds | Nonzero requirements, all later steps skipped, no result directory | No |
| Enumeration only | `unshare --mount --propagation private sh "$trial" rear /run/camera-list-01` and leave consent absent | Allow 5 min | List visible, `consent=124 camera-frame=skip`, cleanup, nonzero exit | No |
| One rear frame | `unshare --mount --propagation private sh "$trial" rear /run/camera-rear-01` | Allow 7 min including consent | One request after approval, frame metrics, shutdown, `END` with `rc=0` on success | Yes |
| One front frame | `unshare --mount --propagation private sh "$trial" front /run/camera-front-01` | Same budgets as rear | One request on `front:1`, 1280x720 preferred, GDC and gyro ready, P1 off and SS1 closed on exit | Yes |
| One full-size rear frame, separate approval | `SINOPIA_CAMERA_SIZE=full unshare --mount --propagation private sh "$trial" rear /run/camera-full-01` | Same budgets | One 4128x3096 I420 frame (19,170,432 bytes) only if both YUV and the combination are supported. No fallback | Yes |
| Full rear still, YUV | `SINOPIA_CAMERA_TEMPLATE=still SINOPIA_CAMERA_SIZE=full unshare --mount --propagation private sh "$trial" rear /run/camera-still-01` | Same deadlines, up to 8 s metering | Meter AE and AF, then one 4128x3096 I420 still or explicit failure | Yes |
| Front 1 full preview | `SINOPIA_CAMERA_SIZE=full unshare --mount --propagation private sh "$trial" front /run/cam20p1` | Same budgets | 2368x1776 I420 | Yes |
| Front 2 full preview | `SINOPIA_CAMERA_SIZE=full unshare --mount --propagation private sh "$trial" front:2 /run/cam20p2` | Same budgets | 4000x3000 I420 | Yes |
| Front 1 full still | `SINOPIA_CAMERA_TEMPLATE=still SINOPIA_CAMERA_SIZE=full unshare --mount --propagation private sh "$trial" front /run/cam20f1` | Up to 8 s metering | Wait for AE only, 2368x1776 I420 | Yes |
| Front 2 full still | `SINOPIA_CAMERA_TEMPLATE=still SINOPIA_CAMERA_SIZE=full unshare --mount --propagation private sh "$trial" front:2 /run/cam20f2` | Up to 8 s metering | Wait for AE only, 4000x3000 I420 | Yes |
| Rear JPEG, right edge up | `SINOPIA_CAMERA_ANGLE=270 SINOPIA_CAMERA_FORMAT=jpeg SINOPIA_CAMERA_TEMPLATE=still SINOPIA_CAMERA_SIZE=full unshare --mount --propagation private sh "$trial" rear /run/cam20j` | Same plus 30 s decoder limit | One private full-size JPEG, requested rotation 0 | Yes |
| Rear JPEG, natural position | `SINOPIA_CAMERA_FORMAT=jpeg SINOPIA_CAMERA_TEMPLATE=still SINOPIA_CAMERA_SIZE=full unshare --mount --propagation private sh "$trial" rear /run/camera-jpeg-01` | Same plus 30 s decoder limit | One private full-size JPEG, requested rotation 90 | Yes |
| Rear full still burst of 2 | `SINOPIA_CAMERA_BURST=2 SINOPIA_CAMERA_TEMPLATE=still SINOPIA_CAMERA_SIZE=full unshare --mount --propagation private sh "$trial" rear /run/cam20b2` | Same 75 s client limit | 2 I420 files and 2 result rows | Yes |
| Rear full still burst of 4 | `SINOPIA_CAMERA_BURST=4 SINOPIA_CAMERA_TEMPLATE=still SINOPIA_CAMERA_SIZE=full unshare --mount --propagation private sh "$trial" rear /run/cam20b4` | Same 75 s client limit | 4 I420 files and 4 result rows | Yes |
| Rear full still burst of 8 | `SINOPIA_CAMERA_BURST=8 SINOPIA_CAMERA_TEMPLATE=still SINOPIA_CAMERA_SIZE=full unshare --mount --propagation private sh "$trial" rear /run/cam20b8` | Same 75 s client limit | 8 I420 files and 8 result rows | Yes |
| Rear EV baseline | `SINOPIA_CAMERA_EV=0 SINOPIA_CAMERA_TEMPLATE=still SINOPIA_CAMERA_SIZE=full unshare --mount --propagation private sh "$trial" rear /run/cam20ev0` | One trial | Compare actual settings at zero steps | Yes |
| Rear −1 EV | `SINOPIA_CAMERA_EV=-10 SINOPIA_CAMERA_TEMPLATE=still SINOPIA_CAMERA_SIZE=full unshare --mount --propagation private sh "$trial" rear /run/cam20ev1` | One trial | −10 steps if 0.1 EV per step | Yes |
| Rear −2 EV | `SINOPIA_CAMERA_EV=-20 SINOPIA_CAMERA_TEMPLATE=still SINOPIA_CAMERA_SIZE=full unshare --mount --propagation private sh "$trial" rear /run/cam20ev2` | One trial | −20 steps if 0.1 EV per step | Yes |
| Noise reduction off | `SINOPIA_CAMERA_EV=-10 SINOPIA_CAMERA_NR=OFF SINOPIA_CAMERA_EDGE=HIGH_QUALITY SINOPIA_CAMERA_TEMPLATE=still SINOPIA_CAMERA_SIZE=full unshare --mount --propagation private sh "$trial" rear /run/cam20nr0` | One trial | Compare NR 0 with edge 2 | Yes |
| Fast noise reduction | `SINOPIA_CAMERA_EV=-10 SINOPIA_CAMERA_NR=FAST SINOPIA_CAMERA_EDGE=HIGH_QUALITY SINOPIA_CAMERA_TEMPLATE=still SINOPIA_CAMERA_SIZE=full unshare --mount --propagation private sh "$trial" rear /run/cam20nr1` | One trial | Compare NR 1 with edge 2 | Yes |
| Edge off | `SINOPIA_CAMERA_EV=-10 SINOPIA_CAMERA_NR=HIGH_QUALITY SINOPIA_CAMERA_EDGE=OFF SINOPIA_CAMERA_TEMPLATE=still SINOPIA_CAMERA_SIZE=full unshare --mount --propagation private sh "$trial" rear /run/cam20edge0` | One trial | Compare edge 0 with NR 2 | Yes |
| Fast edge | `SINOPIA_CAMERA_EV=-10 SINOPIA_CAMERA_NR=HIGH_QUALITY SINOPIA_CAMERA_EDGE=FAST SINOPIA_CAMERA_TEMPLATE=still SINOPIA_CAMERA_SIZE=full unshare --mount --propagation private sh "$trial" rear /run/cam20edge1` | One trial | Compare edge 1 with NR 2 | Yes |
| Resident reference for detail and highlights | `SINOPIA_CAMERA_EV=-10 SINOPIA_CAMERA_NR=HIGH_QUALITY SINOPIA_CAMERA_EDGE=HIGH_QUALITY python3 -I "$session" start rear /run/cam20q` | One cold start | Requested −1 EV and both modes 2 after checking the step | Yes |
| Approve reference in B | `(set -C; : > /run/cam20q/consent)` | After READY only | One session, up to 8 exposures | Yes |
| Save the reference | `python3 -I "$session" shoot /run/cam20q` | First call waits for metering | Check actual values and focus states | Yes |
| Resident burst and merge | `python3 -I "$session" burst 4 /run/cam20q "$viewer_uid" 270 cam20q.png` | 20 s reply, 60 s merge, 30 s PNG limits | Frames 2–5 after one shoot, one private PNG and three timings | Yes |
| Stop the reference | `python3 -I "$session" stop /run/cam20q` | While active | Check END in A | Yes |
| Start resident rear, terminal A | `python3 -I "$session" start rear /run/cam20r` | One cold start, 120 s to approve | READY for one bounded full-size YUV session | Yes |
| Approve resident rear, terminal B | `(set -C; : > /run/cam20r/consent)` | After READY only | Metering starts, no final photo until requested | Yes |
| Take a picture, repeat as needed | `python3 -I "$session" shoot /run/cam20r` | First call waits for setup, 20 s reply limit once requested | One numbered private file, numeric result and request_ms | Yes |
| Stop the rear | `python3 -I "$session" stop /run/cam20r` | After any pending capture | Wait for terminal A to print END and verify shutdown | Yes |
| Change to front after rear END, terminal A | `python3 -I "$session" start front:2 /run/cam20f` | Fresh start and consent | Full front 2, no AF wait. Use `front` instead for ID 1 | Yes |
| Approve front in B | `(set -C; : > /run/cam20f/consent)` | After new READY | Front metering starts | Yes |
| Take a front picture in B | `python3 -I "$session" shoot /run/cam20f` | Same limits | One private front YUV | Yes |
| Stop the front in B | `python3 -I "$session" stop /run/cam20f` | Same limits | Wait for END and verify SS1 and P1 | Yes |
| Check idle expiry in a new session | `python3 -I "$session" start rear /run/cam20idle`, approve after READY and send no commands | 20 s idle after metering | `session end idle`, count 0, close and cleanup | Yes |
| Merge a successful 2, 4 or 8 frame burst locally | `python3 -I "$camera/android-camera-merge.py" "$viewer_uid" "$first" "$angle" cam20merge.png` | 60 s merge and 30 s encoder limits | Private aligned PNG under the viewer's runtime directory | Yes |
| Convert an accepted I420 frame locally | `python3 -I "${trial%/*}/android-camera-png.py" "$viewer_uid" "$frame" "$angle" cam20.png` | 30 s encoder limit | New private PNG in the viewer's runtime directory, no transfer | Yes |
| Check environment and mounts | `requirements`, `prepare` | Seconds to tens of seconds | Checksums, private RAM, no swap, EFS read-only and unmounted, read-only vendor and system, linker checks pass | No |
| Start Android | `init`, `binder` | 25 s per guest | Private properties and one service | No |
| Check services without camera nodes | `camera-services` | 60 s guest | Allocator and mapper ready, provider registered or recognized stop without COMMON | No |
| Enumerate | `list-nodes`, `camera-list` | Seconds plus 60 s guest | System heap and COMMON checked, provider registered, four entries on the R04 reference tablet | No |
| Check selected path | `frame-nodes` | Seconds | Required node identities match, including `video156` (`pablo-gdc:m2m`) for either side and `video155` for front, optional heaps checked when present, then `READY` | No |
| Approve the rear trial above, in another root shell | `(set -C; : > /run/camera-rear-01/consent)` | Within 120 s of `READY` | Empty, regular root-owned file with a single link, accepted once | Yes |
| Capture and close | `camera-frame` | 75 s client, 105 s guest plus requested duration for video | Check the callback frame and stream, output status, release fence, the approved number of private outputs, luminance metrics and clean shutdown | Yes, stay present |
| Finish after success, timeout or error | `stop`, `reports`, `clean`, `efs` | Usually seconds, lock wait up to 110 s plus requested video duration for stop | Four zero codes, final `END`, EFS still read-only | No |

## Operating procedure

Verify the archive against the release digest before extracting it into
`/run`. Use a fresh kit directory and set the shell variable below.

```sh
camera=/run/sinopia-camera-kit_R25/camera
trial=$camera/android-camera-trial.sh
session=$camera/android-camera-session.py
```

Run one command from the matrix. The script checks its internal manifest.
The rear selector requires a unique match. For a separately authorized
trial use `rear:ID` or `front:ID` from a verified enumeration. On AYH3
`front` selects `front:1` (cropped). ID 2 offers a wider view. ID 3 is
a secure-only profile on the tablet. Leave it unused for ordinary photos. Never try another ID automatically.
For the front example, the approval command is
`(set -C; : > /run/camera-front-01/consent)` after that run's READY.

Before approval, inspect the output count, camera, format, size, template,
list, isolation messages, driver events and
field of view. If anything is unexpected, withhold consent. Wait for the
current `READY` and the empty `ready` marker. Use the same result directory
in the second shell. Never pre-create the directory or the consent file.
A final `END` supersedes the marker. Never authorize a retry from an old run.

The terminal and `run.txt` end with a status for each step. `skip` means the
step was never started. A failed preflight prints the summary to the terminal
only. A cleanup error makes the run fail even after a successful frame.
Check for a clean sensor shutdown and plausible luminance statistics before
accepting the image. Report any missing `END` or failed cleanup before retrying.

After collection, share `list/quality.txt` for camera capability comparisons.
It comes from the list stage even if consent expires. Each local ID has
hardware level, capabilities, control modes, ranges (ISO and nanoseconds),
matrix and black/white level presence, vendor entry count and **all** output
sizes per format and pixel mode. `default` and `maximum` are separate
configuration tables. Missing mode lists are `unavailable`. Unknown public
enum values and formats keep their numeric codes. `vendor_total` counts tag
definitions across the provider. Only recognized section names are exported.
Neither an advertised format nor matrix presence guarantees usable RAW.

Inspect `frame/client-frame.log` for the selected advertised YUV size, the
combination query (yes, no or unknown) and the actual configuration method.
The maximum size in the list can belong to a different format. The query
uses the same fields as configuration and never triggers a retry. Check
`frame/client-provider.log` for categories recorded during opening,
settings, configuration and shutdown. Logging is asynchronous, so correlate
them with the filtered trace, especially the `/dev/video156` open.
For front IDs 1 and 2 also check `/dev/video155`, `GDC0 opened` and
`GDC processor started`. Check node identity through sysfs only.
Only the JPEG capture provider can use QUERYCAP and TRY_FMT for the
hardware encoder. GStreamer is restricted to the required plugins.
Verify `selected camera` in the filtered client log against the list.
The reference angles are 90 for rear and 270 for front.

The default one-shot trial is a single preview request, preferably 1280x720. For the
optional full-size test use the corresponding result directory for consent.
Check `full size default mode: YUV=yes`, `advertised YUV_420_888 output:
4128x3096` and `stream combination: yes`. BLOB support alone is insufficient.

Check both camera property matches in `frame/stage.txt`. Look for
`HyPer absent without wait` in `frame/client-provider.log` and compare
`elapsed configuring` in `frame/client-frame.log` with the former ~50 s
wait. The thermal service query is unchanged. Record the time to READY
and the time from consent to END separately. The deadlines are unchanged.
Do not start a second trial. A logged assertion alone can be recoverable.
For each task's first SIGABRT, `frame/abort.txt` gives its last recorded
call and failure. SI_QUEUE and SI_TKILL identify signal delivery when
available. Neither establishes the cause. An empty failure history only
covers traced operations.
Check both worker statuses in `frame/stage.txt` and both filtered logs.
An allocator crash can follow an earlier signal on another task. During
YUV capture the private `/dev/hwbinder` uses the heap group shared by the
allocator and provider. For JPEG a separate group grants the allocator,
provider and capture client access to that private bus. The client has
no heap group membership.
The filtered report contains neither the original message nor property values.

For capture on either side, a private library provides one empty gyroscope
queue to the provider. It supplies no motion samples. Keep the tablet
still. Check `frame/stream.txt` for queue registration and completion
of IRTA gyro creation. A denied sensor lookup elsewhere in the stage
can coexist with successful registration. The trace counts stop at
the first SIGABRT. The log flags cover the whole stage and can miss
dropped messages. Check `trace-filtered.txt` for the individual
calibration opens. STREAMON alone cannot confirm buffer delivery.
Compare QBUF and DQBUF with the client callback or timeout and verify
the actual frame. In `driver.txt`, warning details classify the kernel
record that triggered the warning. Unclassified records stay private.

## Compare full-size photos

Keep the framing, support and lighting fixed. Compare full-size PREVIEW
with full-size STILL_CAPTURE. Approve each run separately. The still
setting authorizes **up to 24 transient previews in an 8 s metering window**
and the selected number of saved exposures. No flash. Binder calls remain subject to the
outer deadlines. Each preview waits for shutter, buffer, release fence
and final partial metadata. `metering frame=N AE=A AF=B` records the
states. Missing is −1. With AE 2 or 3 the rear proceeds on AF 4 (focused)
or 5 (finished without focus). The latter prints `metering: focus missed,
capturing`. Front IDs 1 and 2 use fixed focus. At the time or frame limit
the client captures with the last completed settings even if still searching.
It allows up to 2 s beyond the metering window to finish a pending preview.
A missing result, broken fence or explicit HAL error still fails the trial.
`request template` and the following intent, noise and edge values
describe the constructed requests, final settings first, then metering.

The JPEG trial requires GStreamer `jpegdec` and `video12` (`exynos-jpeg.0`).
The HAL must accept preview YUV plus BLOB/JFIF. Set `SINOPIA_CAMERA_ANGLE`
only for JPEG, using the clockwise convention below (default 0, also
90, 180 or 270). Check the device angle before consent. The client asks
the HAL for the combined rotation once and disables the thumbnail. It
keeps the original JPEG, checking main dimensions and EXIF orientation.
For 180 degrees a pixel rotation cannot be verified from dimensions alone.
Inspect the image locally with an EXIF-aware viewer. Do not rotate again.
Look for `JPEG compressor opened` and `JPEG payload saved`.
The latter only confirms the client write. Accept the image only after
a decoded, nonuniform JPEG summary and a clean END. A missing secondary codec or thumbnail
scaler is expected. There is no automatic retry. Keep `frame.jpg` (0600)
and its EXIF private. Decoded grayscale may use a different luma range
than I420. The PNG command is for I420 only.

## Highlights and fine detail

First run the rear JPEG trial. Read `list/quality.txt` for that camera.
The AYH3 VM lists `EV_steps=-20..20` and `EV_step=10/100`. Confirm both
on the tablet before using the EV rows. Multiply the signed integer in
`SINOPIA_CAMERA_EV` by the rational step to get EV. Respect the advertised
limits. The client rejects unsupported steps or processing modes before
opening the camera. `tonemap`, `dynamic_range` and `scene` are separate
public lists. Missing entries read `unavailable`. A tone curve alone does
not indicate multi-exposure HDR.

Set `SINOPIA_CAMERA_NR` and `SINOPIA_CAMERA_EDGE` independently to `OFF`,
`FAST` or `HIGH_QUALITY` (0, 1, 2). Omitted NR and edge controls keep the HAL template.
The same overrides apply to metering and final requests, including JPEG.
For a resident session set them at `start`. To change them, close the
session and get new approval. Keep the light, support and framing fixed.
Compare highlight texture and shadow noise at 0, −1 and −2 EV. Then vary
one processing mode at a time. Compare fine detail at the same display
scale. Check focus separately before attributing softness to processing.

## Check the numeric results and bursts

`frame/result.txt` contains one numeric row per completed final request,
excluding metering. Compare `frame`, `exposure_ns`, `ISO`, `duration_ns`,
`AE`, `AF`, `AWB`, `NR`, `edge` and `timestamp_ns`. These are result values.
For stills, `meter_AE` and `meter_AF` are the final preview states.
`AE` and `AF` refer to the exposure actually delivered. Missing states read
−1. `EV_steps` is included only when returned, so −1 there means one
negative step. Check `request EV steps` in `frame/client-frame.log` for
the requested value. From the second row, `delta_ns` measures the gap
between sensor timestamps and `fps` gives its reciprocal in frames per
second. This includes client delays. Frame duration alone is not cadence.
A partial report on failure does not certify saved files.

`SINOPIA_CAMERA_BURST` defaults to 1. Values 2, 4 and 8 work with YUV
on IDs 0, 1 and 2, preview or still. Start with two. One approval covers
exactly that sequence. Meter once for still, then submit consecutive
requests with distinct buffers, one at a time. This does not guarantee
adjacent sensor exposures. No fusion or retry. A burst needs strictly
increasing sensor timestamps. The client holds all buffers through
session close. Allow 153,363,456 bytes in `/run` for eight full rear
outputs plus free RAM for the buffers, packing and the HAL.
For a burst use the printed private path and `frame-01.i420` through
`frame-0N.i420` in order. The PNG command accepts each path individually.
The single output remains `frame.i420`. Never collect either kind of file.

## Diagnostic resident CLI

Set the variables above in **both** root terminals. The start command
creates a private mount namespace and remains in the foreground. It uses
the same checks, consent marker, metering and cleanup as a still trial.
The sensor can be active from approval until close. Stay present.
The client starts with no final image requested. Run `shoot` in B right
after consent. It waits for readiness, creates one exclusive marker, then
prints the file path, the same numeric row as `frame/result.txt` and
elapsed time from marker creation. Repeat only after each successful
reply. The client keeps focus and exposure settings from the initial
metering. Keep the subject at the same distance. The HAL may change AE.

The first limit reached ends the session. The client accepts up to eight
shots in 40 seconds after metering, with 20 seconds of idle time from
readiness or completion of the last shot. The outer 75 s client and
105 s guest limits still apply. Stop lets any pending shot finish.
Check `session complete count=N`, flush, close, driver events, worker
shutdown and the final END before switching sides. An automatic stop needs
no additional stop command. If shoot fails, avoid retrying a request with
an unknown outcome. Request stop if still active and check the reports.

The local `session` pointer in the root-owned result directory is private.
Keep that pointer, all command markers and the private output tree on the
tablet. Only empty command files enter the guest through a read-only mount.
Each session uses a fresh directory. It supports YUV stills at full size.
Use a separate single-shot trial for JPEG. For an immediate merged PNG
choose `burst N DIR UID ANGLE NAME.png` with N equal to 2, 4 or 8. Obtain
the graphical UID before starting and use the clockwise angle at capture.
A group consumes N of the same eight slots. Start with an empty session
for eight. The client acquires the whole group before packing and writing.
A prior single or burst never enters this merge. The command prints each
private path and result row, `request_ms` through validation, the PNG path,
`merge_png_ms` and `total_ms`. These exclude readiness and process startup.
An interrupted group is never merged. Do not retry on an unknown outcome.
The idle timer continues during merging. After automatic closure check END
instead of requesting stop. Original burst-only trials still work.

## Merge a private burst

Use a complete, successful burst taken with steady framing. Set `first` to
the exact `frame-01.i420` path printed after the burst. Use the same
`viewer_uid`, device angle and optional front `--mirror` as below. Keep
swap disabled. The helper accepts contiguous sets of 2, 4 or 8 frames.
It estimates translations within ±16 pixels relative to the first image,
then averages consistent areas. Strong differences in brightness or colour
keep the reference pixels. Inspect moving edges locally. Parallax, rotation,
large motion and small low-contrast changes can still cause ghosting.
The intermediate I420 lives in anonymous RAM. The PNG is created once,
mode 0600. View it like the single PNG below, substituting its filename.

## Check the capture

Read `callback data` in `frame/client-frame.log` in order. Only
fields carried by each message are shown. On the direct route the client
matches the current frame and stream to one outstanding request. The
default uses frame 1, stream 0 and buffer 1. Metering reuses buffer 1.
The first still uses a fresh buffer 2 on stream 0 (YUV) or 1 (JPEG). The Samsung direct result can have
`received=0` and `handle=empty`. A managed buffer must carry the supplied
ID. A return without a frame uses `frame=-1` and cannot satisfy the capture.

`status=0` means OK and `status=1` means a buffer error. Notification
codes 1 through 4 mean device, request, result and buffer error respectively.
`client detected callback failure` summarizes an earlier failure in the
client. Count only explicit error notifications as HAL notifications.
Client rejections, unused buffers and timeouts have separate labels.
A result without output can precede the image. Look for an error before the shutdown marker. Flush can also cause
callbacks. Never retry automatically.

After a successful capture and verified shutdown the filtered client log
includes the validated I420 dimensions, luma stride, byte count, mean and
variance. Exactly uniform luma fails with `camera-frame=42`, even if
the HAL reports OK. A printed variance of 0.000 can reflect rounding.
The test uses the unrounded value. Nonzero variance alone
cannot establish that the scene was captured correctly. Keep the image
and all raw logs in private RAM on the tablet.

In `frame/driver.txt` compare ordered phase markers with CSI channels, group,
frame and NDONE status. Clock alignment is approximate. Repeated entries
can refer to the same hardware frame. Check for VC0 errors, CSI link or DMA
failures, ICPU boot or message failures and an explicit preview skip in the
provider log. `frame/stream.txt` counts successful calls per cycle across
all queues. A cycle begins at STREAMON when no streams are active. Cycle
zero covers earlier calls. EINVAL after the first STREAMOFF can reflect
teardown. A successful DQBUF can still carry an error flag.

The terminal, `run.txt` and `frame/client-frame.log` report numeric Binder
errors by operation. For example, `configure streams exception=-8` goes with
`configure streams service=N`. Preparation, transport and status header
errors have separate labels. A successful Binder call can still yield an
invalid stream response. After failed configuration the client attempts
`session close` directly. It only flushes after a capture attempt.

Before accepting the trial, check `frame/stage.txt` for `camera workers
stopped: yes` and `frame/driver.txt` for the ordered transitions. Look for
the last GDC close after an open and for SS0 close, normal pins off and
runtime suspend if the rear sensor powered up. For the front check SS1
and P1 instead, with no SS0 leader. A close request alone does
not prove completion. ROM power cycles are separate. Report missing evidence,
`GDC still running` or power errors even if cleanup returned zero.

Collect only `run.txt` and the filtered `services/`, `list/` and `frame/`
subdirectories that exist. The guest status in `services/stage.txt` can be
nonzero for the recognized stop without COMMON. Keep raw logs and any
`/run/sinopia-frame.*/output/` files on the tablet. Never collect a
recursive copy of `/run` or a console transcript.

## Show one I420 frame locally

After a successful run, use `id -u` in the owner's graphical session.
In a root shell set `viewer_uid` to that number and `frame` to the exact
`private frame` path from the terminal. Set `angle` in degrees clockwise
from the device's natural position **at capture**, as in Android
`OrientationEventListener`. Use 0 for natural, 90 for left edge up, 180 for
upside down and 270 for right edge up. A display rotation reported with
the opposite sign must first be negated modulo 360.

The conversion command in the matrix reads the actual side, sensor angle
and dimensions from the adjacent private `frame.info`. Only for a front
image, optionally append `--mirror` to reflect it horizontally after rotation.
Example for a front photo taken with the left edge up, in the root shell.

```sh
angle=90
python3 -I "${trial%/*}/android-camera-png.py" "$viewer_uid" "$frame" "$angle" cam20.png --mirror
```

Use a fresh name each time. This requires GStreamer with `rawvideoparse`,
`videoconvert`, `videoflip` and `pngenc`. Keep swap disabled. For older
captures without `frame.info`, passing `WIDTHxHEIGHT` in place of the angle
still converts the packed frame in raw sensor orientation without mirroring.

Back in the owner's graphical session, open the PNG through the local
document portal with Loupe installed as a Flatpak. Use the same filename as above.

```sh
flatpak run --file-forwarding org.gnome.Loupe @@ "$XDG_RUNTIME_DIR/cam20.png" @@
```

The PNG is created exclusively as mode 0600 under `/run/user/UID`.
Keep it out of the report and off the laptop. Both the original and the
PNG remain on the tablet. A viewer may retain recent-file history.

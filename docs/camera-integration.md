# Camera integration on the tablet

## Current prototype

One root launcher in `/run` starts a private local service and a GTK 4
client running as the foreground Wayland user. The client can select the
rear, front or wide front camera, adjust exposure, take repeated provider
JPEGs or merge four full-resolution YUVs, review the last photo and save
explicitly to Pictures. The sensor requires a fresh confirmation for each
session. See [trial procedure and protocol](camera-trials.md#touch-camera).

The coordinator measured ~38 s to READY, 530–532 ms per warm YUV request
and 3.5–3.6 s for four frames with fusion and PNG on the tablet with R20.
A full rear JPEG succeeded. On R21 the GTK window painted and screen lock stopped the service. Touch operation and repeated front JPEGs still need physical testing. There is no viewfinder yet.
Switching profiles closes the session and starts a fresh cold preparation.

`image/packages` selects `python3-gobject`, GNOME and `xdg-user-dirs-gtk`.
The local image build log `build-10_R01.log` also lists GTK 4, its typelib,
the Gdk overrides and `xdg-user-dirs`. Make these dependencies explicit
when packaging. The prototype installs no units or desktop entries.

## Next milestones

Scores run from 1 (weak) to 5 (strong). Each estimate counts additional
development and device-test rounds after its prerequisites. Routes overlap.

| Route | Photo quality potential | Application reach | Feasibility | Rounds | Main risk |
| --- | ---: | ---: | ---: | ---: | --- |
| Package on-demand system service and trusted consent UI | 5 | 2 | 4 | 2–3 | Orphaned sessions, races on lock and suspend |
| Validate review, switching and explicit Save to Pictures | 5 | 2 | 5 | 1 | Wrong owner or an unintentional persistent copy |
| Low-resolution live preview alongside full still capture | 5 | 3 | 3 | 2–4 | Unsupported stream combinations, latency, heat |
| PipeWire camera source and desktop camera portal | 3 | 5 | 3 | 3–5 | Permission revocation and format negotiation |
| Native libcamera pipeline and image processing | 2 | 4 | 1 | 15+ | Sensor controls, calibration, ISP algorithms and power sequencing |

First verify display mapping, lock, suspend, shutdown, switching, timing
and orientation on the tablet. For system integration add socket activation,
a desktop launcher, bounded RAM usage and a trusted session agent with
revocation on lock, suspend or caller death. The temporary launcher's
PID binding only works for its directly launched UI. Keep approval separate
from permissions granted to third-party clients. Test the portal's denial
and revocation paths before exposing a shared camera.

## Preview throughput and memory

In the coordinator's R23 evening measurements, the front delivered
18 frames at 3.6 fps (4.0 sensor fps, 40 ms, ISO 594). The rear delivered
16 at 3.1 fps (3.4 sensor fps, 50 ms, ISO 625). The first frame took
905–925 ms. Each subsequent timestamp was six exposure periods later.
The old client submitted the next request only after waiting for the
shutter, final metadata, output, fence, CPU copy and file write. The
Python reader had no way to fill those idle pipeline stages.

### R24 request ownership

Read `ANDROID_REQUEST_PIPELINE_MAX_DEPTH` from the selected device and
`maxBuffers` from the configured AIDL output. Use the smaller value.
Reserve that many independent direct buffers, with a stable nonzero ID
per slot. The first use sends its handle. Reuse refers to the same cache
entry. The callback validates stream and full frame number before touching
a slot, including when Samsung returns buffer ID zero. It checks any
nonzero ID against the slot. Binder callbacks serialize the FMQ reads
and handle batches and partial metadata for different frames.

Drain in request order. Each slot needs its own shutter, last partial,
buffer and signalled release fence. Detach the old frame number, copy
I420 and unlock before reuse. Refill before writing the private copy.
On stop, cease submissions, drain outstanding buffers, flush, close and
release. HAL errors or missing results still fail the stage. Streaming
uses the same callback decoder as still capture.

### Transport

The supervisor makes one FIFO in its private commands directory and
opens the reader before issuing the first command. Only the frame UID
can write. The guest sees the directory read-only. Each strictly numeric
row precedes exactly one packed 1280×720 I420 image. The single reader
checks the dimensions, sequence, timestamps, fields and final counters.
The kernel provides bounded backpressure and ordered bytes. This avoids
a growing file, shared-memory torn reads and polling for each new frame.
A slow reader can still reduce throughput. A blocked or disconnected call
helper ends submission. Drain frames are excluded from delivered counts.
A measurement keeps three oriented private samples after clean shutdown.
Calls do not retain samples.

`camera/profile.sh` sets a duration-independent 60 MiB free-space check.
The separate trial tmpfs is capped at 51 MiB including the two AYH3
APEX images (44,126,208 bytes total). The filtered report copy budget is
3 MiB. Three samples occupy 4,147,200 bytes. The numeric summary and rows
cover at most 9,000 frames. During the video stage skip per-syscall
tracing and discard verbose Android provider/allocator logs while retaining
the filtered client, kernel and timing evidence. Earlier stages still
use tracing, including the device-free stop check. These budgets concern
one trial's runtime files. GPU buffers and process memory are separate.
Prior samples, manually created PNGs and reports remain the owner's files.

### Tablet throughput before orientation correction

The coordinator measured R24 at depth 8 in evening light. No frames
were reported lost. Provider CPU is relative to one core.

| Camera and request | Delivered | Steady fps | Provider CPU |
| --- | ---: | ---: | ---: |
| Front, 8..30 | 102 | 21.1 | 72% |
| Rear, automatic | 98 | 20.6 | 69% |
| Front, edge OFF | 201 | 20.5 | 72% |
| Front, NR HIGH_QUALITY and edge OFF | 201 | 20.5 | 74% |
| Front, 30..30 | 295 | 30.3 | 86% |

Repeat the comparison with the same lighting. Fixed 30..30 can shorten
exposure. Validate noise, clipping and motion against a still of that
scene. The service measures the three samples only after stream timing
ends. Live conversion runs in the user process outside service CPU time.

### Synthetic throughput

The bench models a sensor with a six-period pipeline. Its inputs are
deliberate test values. The physical HAL selects its own limits. Each
five-second trial below used the native C scheduler and the service
reader. ARM64 ran under QEMU user emulation with the host reader.

| Producer | Period | In flight | Requested / delivered / lost | fps incl. startup and drain | Steady fps | Sensor fps |
| --- | ---: | ---: | --- | ---: | ---: | ---: |
| Laptop | 40 ms | 1 | 21 / 21 / 0 | 4.15 | 4.15 | 4.15 |
| Laptop | 40 ms | 6 | 125 / 125 / 0 | 23.94 | 24.90 | 24.90 |
| Laptop | 50 ms | 6 | 100 / 100 / 0 | 18.99 | 19.96 | 19.94 |
| Laptop | 33.33 ms | 6 | 150 / 150 / 0 | 28.93 | 29.91 | 29.90 |
| ARM64 | 33.33 ms | 6 | 148 / 148 / 0 | 28.54 | 29.52 | 29.51 |

An accelerated 9,000-frame test over a read-only Bubblewrap mount
retained three samples and 1,025,662 bytes of numeric output. A five-minute
physical run, heat, browser latency and the ≥24 fps bright-light goal
remain tablet tests. Overlap improves throughput. Each request still
traverses the pipeline. Comparing the physical R23 and R24 results must
account for the change in tracing overhead as well as concurrency.

## Calling prototype

Use the [call trials](camera-trials.md#call-trials) to test one consumer
at a time. `image/packages` selects PipeWire, `pipewire-modules-0_3`,
WirePlumber, the desktop portal with GNOME and GTK backends, GStreamer
utilities, `gstreamer-plugin-pipewire` and the base, good, bad, ugly, rs
and libav plugin sets. The local `build-10_R01.log` records arm64
`pipewire-tools`, `libpipewire-0_3-0` and `gstreamer-plugin-pipewire`
1.6.12, WirePlumber 0.5.21 and Gst introspection 1.28.10. This is build
evidence. The running image still needs the checks below. The browsers
are separate Flatpak installs reported by the coordinator. Neither comes
from `image/flatpaks`.

GStreamer provides caps negotiation, colour conversion and rotation
without a separate arm64 PipeWire build. Only core elements, rawparse,
videoconvertscale, videofilter and pipewire are explicitly loaded. The
session user runs both `gst-launch-1.0` and `pw-dump`. The root supervisor
sends packed I420 through a private socket pair. No desktop bus or
PipeWire socket enters the Android container.

1. The existing GTK challenge authorizes one sharing interval. Publish
   `sinopia.camera` with `media.class=Video/Source` and `media.role=Camera`.
   One synthetic neutral image establishes the format without a sensor.
   Each launch offers one raw format at 1280×720 or 720×1280, nominal 30 fps. Use
   I420 first. Relaunch with NV12 or YUY2 for clients needing those caps.
   The HAL may deliver fewer frames in dim light or with a shallow queue.
2. The helper samples the graph every 150 ms plus command time. Only an
   active link from that exact source releases the approval pipe. Browsing
   the node list leaves the sensor off. The indicator then shows activation
   and sharing. Each authorized local reader can receive the stream. This
   is session-wide approval, with no identity check on individual readers.
3. After the last active link disappears (including a pause), close the
   channel and signal the same stop marker as the UI. A lock, disconnect,
   timeout or helper exit also stops delivery. Allow for outstanding
   requests, flush, sensor shutdown and the normal trial cleanup. No automatic
   restart. A fresh consent is required for every subsequent interval.
4. The launcher samples `net.hadess.SensorProxy` at preparation via the
   system bus, with a matching release in a finally block. Both GTK
   and headless measurement allow a manual override. Keep the same pose
   for the session so the negotiated dimensions stay fixed. Restart to
   change orientation. No sensor bus enters the Android container.

### Shared orientation

`rotation()` in `camera/android-camera-png.py` combines the selected
sensor angle and clockwise device angle. Rear adds, front subtracts,
modulo 360. Provider JPEG receives this final rotation once. I420 stills
use `frame.info`. Video uses the chosen `camera-list` entry before
publication and the native client checks the sensor angle again at open.
The same GStreamer transform rotates pixels first and then mirrors the
front stream horizontally, including what the remote party receives.
The browser page leaves its additional local mirror off. Other clients
may independently reflect their self-view.

| SensorProxy | Device | Rear 90° | Front 270° before mirror | Output |
| --- | ---: | ---: | ---: | --- |
| normal | 0° | 90° | 270° | 720×1280 |
| left-up | 90° | 180° | 180° | 1280×720 |
| bottom-up | 180° | 270° | 90° | 720×1280 |
| right-up | 270° | 0° | 0° | 1280×720 |

On the laptop, `tests/test_camera_pipewire.py` starts a new D-Bus,
PipeWire and WirePlumber inside Bubblewrap with private runtime, device
and network namespaces. The real publisher appears with zero links.
A separate `pipewiresrc` negotiates each format and converts back to I420.
The test checks all four asymmetric corners in all four poses. It simulates
a loss of the unlocked session while a reader is linked, verifies node
removal and republishes. Each subsequent consumer exit also removes the
node. Socket hangup is checked independently of the GStreamer writer
so that a stalled sink cannot keep a revoked source alive. GTK tests on
a private Broadway display check the mapped sharing indicator and stop
button during capture. Physical screen lock, visibility beside a browser
and the actual accelerometer require a tablet test.

### Browser access

The [Camera portal](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.Camera.html)
authorizes the app via `AccessCamera` and supplies a filtered PipeWire
connection via `OpenPipeWireRemote`. See the [PipeWire portal rules](https://docs.pipewire.org/1.4/page_portal.html).
The browser also needs per-site camera consent. Check GNOME camera privacy
and the application permission store in the graphical session with
`flatpak permission-list devices camera`. Keep the desktop unlocked, bring
the browser to the foreground, and select **Sinopia**. A working native
sample alone cannot establish portal visibility. Do not expose host
devices or grant a blanket PipeWire socket override.

- Firefox needs a build with the WebRTC PipeWire camera backend enabled.
  Check `media.webrtc.camera.allow-pipewire` in `about:config` if present.
  [Mozilla tracks default enablement by channel](https://bugzilla.mozilla.org/show_bug.cgi?id=2100117).
  The launcher does not edit preferences.
- Chromium needs its [WebRTC PipeWire camera backend](https://chromium.googlesource.com/chromium/src/media/%2B/refs/heads/main/capture/video/linux/video_capture_device_factory_linux.cc).
  The test passes `--enable-features=WebRtcPipeWireCamera`. Exit the browser
  first so an existing process cannot ignore the launch flag. Check
  `chrome://version` for the invocation. A flag cannot add missing build support.

The test page is served once over a random loopback URL, then the server
exits. It requests video only, checks the selected track label, stops on
hide and has no upload or storage code. When the browser hides device
labels before permission, use its picker. An unexpected track is immediately
stopped. The test uses the installed profile, so normal browser history
and permission prompts apply. Browser visibility, first-frame timeout
during cold HAL startup and live orientation remain tablet tests.

### Beyond the trial

The call budget is 15 s by default, configurable up to 300 s. The GTK
status stays highlighted from activation through shutdown. Keep it visible
beside the browser. The test page also shows its request and active track.
GNOME may cover a normal Wayland window. A shell-wide indicator remains
a packaging task. Measure colour range, end-to-end delay, heat and
backpressure before longer calls. Consider a shared ring with frame drops
if copying limits performance. Keep the separate still path, add per-client
approval and test portal revocation and reconnection.
The public HAL offers no RAW stream. See the
[measured capabilities](photo-quality-study.md#measured-on-the-tablet).

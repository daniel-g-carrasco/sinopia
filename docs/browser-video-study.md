# Browser video on Sinopia, 30 December 2026

**Start with the system GNOME Web and GStreamer.** Keep Firefox as a second
browser. That choice is provisional. The [original playback results](hardware.md#411-video-decoding-the-hardware-decoder-works-with-gstreamer)
are from Leap. On MicroOS the [image tests](image.md) found the four decoder
elements and a working desktop. They did not play the films. The coordinator has since run the first test below.
All tablet observations here are theirs.

## First result on Sinopia and the next three tests

The coordinator reports a 20 s VP9 1080p30 test with Opus, 4 Mbit/s.
In the first version of the bench, GStreamer held video6
with v4l2vp9dec. It counted **249 rendered, 1 dropped** across 17 reports
and used 6282 ms of CPU. The measurement covered about eight seconds,
not all 600 frames. It included some time spent querying processes.
The first Web runs had no usable deltas.

**The follow-up test changes the interpretation.** In Web 51.3
on the host, WebKitWebProcess held video6, v4l2vp9dec and dma-buf appeared
in the trace, and the page reported playing, then 22 total frames with
zero drops at 0.7 s. This is strong evidence for hardware VP9. The 9124 ms
of CPU includes startup. The old timer began five seconds after launch
regardless of readiness. It needed two reports inside the next eight
seconds. There was only about 1.5 s of playback before shutdown. The
word ERROR came from a final grep, including unrelated VA and Vulkan
warnings. It never stopped the test.

The system-wide Flatpak delivered 211 shown, zero dropped, eight samples
and 46652 ms CPU without a decoder holder. This strongly suggests
software decoding. Its Mesa failed to query amdgpu and initialize
radeonsi VA. That raises a separate rendering concern across the image's
Flatpaks. A renderer check per runtime is still needed. The last connection
refusal after shutdown is poor evidence of a playback failure.
The old tool stopped both units together and could miss Flatpak's own
scope. The precise cause of the surviving server was not captured.

**Two repeats with the revised bench**, diagnostic mode, same clip and setup.
Both runs returned success and the coordinator found no leftover
processes. These are the useful baseline numbers.

| Web | Shown / lost per run | Reports | Report span | CPU ms per run | Holder |
|---|---|---:|---|---|---|
| RPM | 422 / 0 | 15 | 14.0 s twice | 13665, 13567 | WebKitWebProcess on video6, v4l2vp9dec |
| System Flatpak | 422 / 0 | 15 | 14.1, 14.0 s | 71718, 70955 | none seen |

Both delivered about 30 fps. The Flatpak used **5.24 times** as much
CPU on average for the same frame count. These times include process
sampling overhead around the nominal 12 s sleep. They cannot separate
decode from rendering or predict battery life directly. The host logged
failed G_SELECTION (compose) and G_PARM without frame loss. That matters
when testing Chromium's stricter queue setup. In the Flatpak EGL screen
creation also failed, despite ZINK appearing in the logs.

1. Check the session and the package. From Sinopia as root, only for the
   authorized test session, if the bench says session-locked, check the
   session number and unlock that session explicitly. The bench will
   never unlock it for you.

   ```sh
   cd /run/video
   sid=$(loginctl show-seat seat0 -p ActiveSession --value)
   loginctl show-session "$sid" -p Type -p Class -p LockedHint
   # Only for a locked test desktop verified above
   loginctl unlock-session "$sid"
   ./browser-matrix.sh check
   ```

   The coordinator found Epiphany 51.3, WebKitGTK 2.54.5-2.1, GStreamer
   1.28.10, video6 rw, no v4l2-ctl and no installed web helpers. The
   current [build](../image/assemble.sh) calls [install.sh](../install.sh)
   with DEFER_WEBKIT_BTI=1. [web/install.sh](../web/install.sh) should
   install the files and leave the service disabled. Check the environment
   file separately. **No BTI workaround** for this build. I read the GNU
   properties in both matching aarch64 RPMs below.

2. Run the short comparison twice to check teardown. Then run the
   12-clip host matrix. Stage the films as described below.

   ```sh
   SINOPIA_DIAG=1 SINOPIA_CODECS=vp9 SINOPIA_HEIGHTS=1080 ./browser-matrix.sh run web
   SINOPIA_SCOPE=rpm SINOPIA_CODECS='h264 hevc vp9' ./browser-matrix.sh run web
   ```

   To isolate an old Leap regression, stage
   [60-sinopia-web.conf](../web/60-sinopia-web.conf) beside the scripts.
   Compare the same clip with each assignment separately. This changes
   the environment for just the trial. A new run restores the baseline.

   ```sh
   grep -E '^(G_DEBUG|WEBKIT_SKIA_MSAA_SAMPLE_COUNT)=' ./60-sinopia-web.conf |
   while read -r setting; do
       SINOPIA_DIAG=1 SINOPIA_SCOPE=rpm SINOPIA_CODECS=vp9 SINOPIA_HEIGHTS=1080 \
           SINOPIA_BENCH_ENV="$setting" ./browser-matrix.sh run web </dev/null
   done
   ```

   Each diagnostic run makes a new private directory under `/run/video/out/`.
   `player.log` and `page.log` get merged stdout and stderr independently
   of journald, `journal.log` collects the unit messages. Times on the
   left are receipt times. The bench shows up to ten page lines and twenty
   selected player or journal lines. Read the files locally. The filter
   hides common identifiers, addresses, home paths, credentials and URLs
   before writing. Free text cannot be guaranteed anonymous. Use only the
   test clips and review before sharing. A missing GET page means check
   launch, server, proxy and loopback first. GET without script-start
   suggests a page process or JavaScript problem. Look for an exception,
   a missing quality API, a GET media response, media error codes, or an
   autoplay rejection (diagnostic mode retries play once at 2.5 s).
   Playing without counts points to instrumentation. A trap after
   IS_MUTABLE calls for the G_DEBUG comparison. A crash with blitter
   recursion calls for the MSAA comparison. A SIGILL needs a backtrace.
   A missing decoder needs the next check. Use ordinary mode for timing.

3. Try the [two GL bundles](#a-local-graphics-extension) first with
   ordinary device permissions. Change decoder visibility separately.
   The coordinator found system Epiphany on GNOME 51 with only dri and
   input. Flatpak 1.18.6 has no video-device-only option (see
   [device types](https://github.com/flatpak/flatpak/blob/1.18.6/common/flatpak-context.c#L70)).
   A filesystem grant under /dev does not substitute for device access.
   Compare the two sandboxes, using a fresh registry per run. In an
   image without gst-inspect the file check still works. I found
   `libgstvideo4linux2.so` in GNOME 51's arm64 tree. That alone does
   not prove the plugin registered decoders.

   ```sh
   for grant in --device=dri --device=all; do
       ./web-video-bench --session flatpak run --system "$grant" --command=sh org.gnome.Epiphany -c '
           ls -l /dev/video6
           ls /usr/lib/aarch64-linux-gnu/gstreamer-1.0/libgstvideo4linux2.so
           export GST_REGISTRY="$XDG_RUNTIME_DIR/registry-$$.bin"
           if command -v gst-inspect-1.0 >/dev/null; then
               gst-inspect-1.0 video4linux2 | grep -E "v4l2.*dec:"
           fi'
   done
   SINOPIA_SCOPE=system SINOPIA_CODECS=vp9 SINOPIA_HEIGHTS=1080 SINOPIA_ALL_DEVICES=1 \
       SINOPIA_BENCH_ENV="GST_REGISTRY=/run/user/$(loginctl show-session "$sid" -p User --value)/gst-$$.bin" ./browser-matrix.sh run web
   ```

   This uses the variables above. No persistent override. Recheck
   `/dev/video6` from the process holding it. An inner sandbox may
   further restrict access. VA-API failing to start radeonsi says
   nothing about the V4L2 path.

## Checks on the tablet

Use the installed system with the patched MFC loaded **at boot**, an unlocked
GNOME Wayland test session and no other players. Never reload the module.
The secure nodes must already be disabled by the kernel patch (hardware notes
4.11, watchdog reset). If the boot build is unknown, stop before probing.
Use the normal SSH route. In the probe's Alpine shell first enter Sinopia
with `nsenter -t 1 -m -r -w -- /bin/sh` as in [boot-probe](boot-probe.md).
In that root shell, with the three executable files from `video/`
(`browser-matrix.sh`, `web-video-bench`, `web-video-test`) staged together
in a new, session-readable `/run/video`, run the following inventory.
The same commands work directly as the desktop user inside Sinopia.
The bench finds the active user on seat0 and uses that user's existing bus.
It never starts a browser as root.

```sh
cd /run/video
./browser-matrix.sh check
./web-video-bench --session flatpak list --app --columns=application,version,branch,installation
./web-video-bench --session flatpak info --system --show-metadata org.gnome.Epiphany
./web-video-bench --session flatpak info --system --show-extensions org.gnome.Platform//51
if command -v v4l2-ctl >/dev/null; then
    v4l2-ctl --list-devices
    v4l2-ctl -d /dev/video6 -D --list-formats-out --list-formats
fi
```

These are queries only. Device enumeration can load the decoder firmware
and the camera drivers can warn. Check the name in sysfs before using the
number above. Expect `s5p-mfc-dec` on video6, session read/write access,
streaming multi-planar M2M, compressed OUTPUT H264, HEVC, VP80, VP90,
no AV1, raw CAPTURE including NM12. Record **all** the raw fourccs.
`v4l2-ctl` (v4l-utils) is optional and absent from the explicit image list.
If missing, use sysfs and the Firefox probe below, and include v4l-utils
in the next test image. Look for GStreamer 1.28.10, Mesa 26.2.8,
no BTI mark on JavaScriptCore, both system Epiphany and its system-wide
Flatpak, and GL.default. These are expectations from the build. Take the
versions and scope actually printed, substituting `--user` and the actual
runtime where necessary. `image/sinopia-flatpaks` installs system-wide.
An installed extension need not be mounted.

For the next checks, run as the session user. From root prefix each
command with `./web-video-bench --session`. These start tools in the
runtime and may populate caches. Keep only the relevant lines locally.

```sh
gst-inspect-1.0 video4linux2 | grep -E 'v4l2.*dec:'
for e in playbin3 glimagesink fpsdisplaysink; do gst-inspect-1.0 "$e" >/dev/null || echo "missing $e"; done
flatpak run --command=sh org.gnome.Epiphany -c '
    grep "^runtime-extensions=" /.flatpak-info
    ls /dev/video* /dev/dri/render* 2>/dev/null
    find /usr /app -name "libjavascriptcoregtk*.so.*" -o -name "libgstvideo4linux2.so"
    if command -v gst-inspect-1.0 >/dev/null; then
        gst-inspect-1.0 --version
        gst-inspect-1.0 video4linux2 | grep -E "v4l2.*dec:"
    fi'
```

Expect `v4l2h264dec`, `v4l2h265dec`, `v4l2vp8dec` and `v4l2vp9dec` on the
host. Having a render node without video6 inside the sandbox explains a
missing hardware decoder. A missing inspection tool says nothing about
the library. A decoder named for video8 is a reason to stop.

## Local playback protocol

Make the films once on a separate machine with full FFmpeg. Use an empty
directory. [browser-films.sh](../video/browser-films.sh) uses the matrix
plan, testsrc2, 20 s at 30 fps, 8-bit 4:2:0, target 4 Mbit/s, silent stereo
AAC in MP4 and Opus in WebM. A silent track exercises demux and audio
timing, though the HTML player is muted. The GStreamer control uses an
audio fakesink. For the Leap comparison make a separate 60 fps set.
No transcoding on the tablet.

```sh
work=$(mktemp -d)
SINOPIA_CODECS='h264 hevc vp9' video/browser-films.sh "$work/films"
SINOPIA_CODECS=av1 video/browser-films.sh "$work/films"
```

I generated all sixteen and checked codec, dimensions, yuv420p,
30/1 and 600 video packets each with `ffprobe -count_packets`. The AV1
control needs libsvtav1. The script defaults to /run/films and refuses
to overwrite clips. The script and browser-matrix.sh go together.

Stage only these public test clips in `/run/films` or use an absolute
`SINOPIA_FILMS` path without spaces in the test user's home. Check free
space first. The server exposes files in that directory on loopback.
Use one run at a time to keep CPU measurements comparable. In `/run/video`, as root for full
access to child descriptors, or as the session user, run

```sh
SINOPIA_CODECS=vp9 SINOPIA_HEIGHTS=1080 ./browser-matrix.sh run gst web
SINOPIA_CODECS=vp9 SINOPIA_HEIGHTS=1080 SINOPIA_ALL_DEVICES=1 ./browser-matrix.sh run web
./browser-matrix.sh run gst web firefox chromium brave vivaldi ungoogled
```

The middle line grants **all devices** only to that Flatpak invocation.
Use only with the local test and a trusted build. Skip it if the device
was visible already. Do not make this the shipping permission by default.
`plan` instead of `run` lists the 16 inputs per player off-device. `run`
looks for native commands and both stable Flatpak installations, reports
missing programs and clips, launches private instances or fresh profiles
(in `/run/user/UID` for Firefox and Chromium), wakes the panel and closes the
overview. It leaves the session locked if locked. Keep it awake and in the
foreground for the run. Profiles in the runtime directory last until logout.
Flatpak may maintain its usual data in the test user's home.

Select only one installation with `SINOPIA_SCOPE=rpm`, `user` or
`system`. A matrix trial binds loopback port zero, reads the kernel's
port from the running server and starts a second transient service for
the player. Each has a separate time limit and KillMode=control-group.
On exit, failure or signal, the bench stops the player, checks
[Flatpak's instance scope](https://github.com/flatpak/flatpak/blob/1.18.6/common/flatpak-run.c#L1014)
and instance ID, then stops the server. It aborts the matrix on
unconfirmed cleanup. A shell stays in the service as parent of Flatpak
with --die-with-parent. No kill by application name. To verify after
each of the two short runs, compare against the pre-run list.

```sh
./web-video-bench --session systemctl --user list-units 'bench-*' 'app-flatpak-*.scope'
./web-video-bench --session flatpak ps --columns=instance,application
```

The matrix waits up to 40 polling intervals of one second for a
nonzero counter pair, then measures `SINOPIA_SECONDS` (default 12,
minimum 10) plus sampling overhead. `shown lost` are differences from the last warm-up report
to the final report (`n` samples, `reports` seconds between receipts,
about one sample per second for HTML, two for GStreamer). Around 360
frames including drops in 12 s is the reference at 30 fps. Use actual
report span for a rate. Reject spans below 10 s for a sustained rate.
The HTML total includes drops, the [fpsdisplaysink rendered count](https://github.com/GStreamer/gstreamer/blob/1.28.5/subprojects/gst-plugins-bad/gst/debugutils/fpsdisplaysink.c#L399-L423)
already excludes them. Neither proves presentation at the panel. Discard
short runs, loops, exits, locked or dark screens, and rows with fewer than
two samples. `cpu-ms` is user plus kernel CPU across the player's cgroups,
excluding the compositor. A changed group set or missing reading gives
`-`. Short-lived workers and nested groups can skew it. `holder` gives a
process or PID and video node open near the end. Correlate with the decoder
name, sustained frames and a software control. `no` is one negative sample,
`unknown` means limited visibility. A probe alone is insufficient. Notes
are selected matches in the captured output. A temporary filtered
copy in /run is removed after an ordinary trial. Diagnostic runs also
read the unit journals, which can be empty on volatile storage.
No samples is different from zero frames.

For a control, after confirming the element names, try

```sh
SINOPIA_CODECS=vp9 SINOPIA_HEIGHTS=1080 SINOPIA_BENCH_ENV=GST_PLUGIN_FEATURE_RANK=v4l2vp9dec:NONE ./browser-matrix.sh run gst web
```

Check that the node and decoder really changed. A sandbox may filter
environment variables. Inspect the original journal only locally, as it
may contain personal information. Stop on hangs or repeated process deaths.
The score below is a forecast until this comparison is repeated.

## Firefox has three separate obstacles

Sources checked on 30 December. [Mozilla's release list](https://product-details.mozilla.org/1.0/firefox_versions.json)
gives 162.0.2 and 153.9.0esr for the current desktop lines.
[Factory release spec, rev 509, lines 31–35 and 778](https://api.opensuse.org/public/source/openSUSE:Factory/MozillaFirefox/MozillaFirefox.spec?rev=509)
has 162.0 and gfxtest. [Factory ESR, lines 43–45 and 798–802](https://api.opensuse.org/public/source/openSUSE:Factory/firefox-esr/firefox-esr.spec)
has 153.9.0 and separate helpers. The relevant GfxInfo, FFmpegVideoDecoder
and FFmpegVideoFramePool files compare equal in 162.0 and 162.0.2.
The Flathub stable build is the release line (table below). I found no
separate current Flathub ESR in the stable ref examined. Package recipes
describe builds, not the versions installed on Sinopia. The coordinator
found none of the Firefox or Chromium family installed.

### 1. The probe can succeed and the codec list can still be empty

* [Configure](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_162_0_2_RELEASE/toolkit/moz.configure#L762) sets MOZ_ENABLE_V4L2 for GTK on arm,
  aarch64 and riscv64 ([ESR](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_153_9_0esr_RELEASE/toolkit/moz.configure#L642)). The graphics helper
  probes EGL, driver, renderer, acceleration and render node. On Wayland
  `glx -w` also queries modifiers for XRGB, ARGB, NV12, P010 and YUV420
  and skips empty lists in [162](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_162_0_2_RELEASE/toolkit/xre/gfxtest/glxtest.cpp#L410).
* [GfxInfo](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_162_0_2_RELEASE/widget/gtk/GfxInfo.cpp#L1280) blocks e.g. Mesa below 21, Nvidia, non-Mesa
  AMD, R600 and AMD Mesa below 24.2. Check the detected vendor and the
  actual decision log, since the renderer here is unusual. The
  [platform check](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_162_0_2_RELEASE/widget/gtk/GfxInfo.cpp#L1635) requires an accelerated driver,
  hardware decoding enabled and either acceptable status or a forced
  probe. It scans `/dev/video*`, with a two-second helper timeout per
  device. Both VA-API and V4L2 failing gives
  `FEATURE_FAILURE_VIDEO_DECODING_TEST_FAILED`.
* [v4l2test](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_162_0_2_RELEASE/toolkit/xre/gfxtest/v4l2test.cpp#L56) opens nonblocking read/write, checks
  VIDIOC_QUERYCAP, DEVICE_CAPS, STREAMING and M2M or M2M_MPLANE, and
  calls VIDIOC_ENUM_FMT on both queues. It can say supported without
  decoding a byte. **The parent additionally requires literal YV12 or
  NV12 on CAPTURE**, then H264, VP80, VP90, HEVC or AV01 on OUTPUT.
  See [162 lines 970–1000](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_162_0_2_RELEASE/widget/gtk/GfxInfo.cpp#L970) and
  [ESR lines 965–995](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_153_9_0esr_RELEASE/widget/gtk/GfxInfo.cpp#L965).
* I read the AYH3 format table, `drivers/mfc/base/mfc_format.h:18–93`
  under `exynos/soc-series/s-android15`, and enumeration in
  `mfc_dec_v4l2.c:127ff` against
  [our changes](../kernel/patch/mfc-standard-clients.patch).
  YUV420M, YVU420M, NV12M and the vendor N layouts have different
  fourccs (YM12, YM21, NM12, YN12, NN12). There is no plain NV12 or
  YV12 entry. The [Linux format definitions](https://docs.kernel.org/userspace-api/media/v4l/pixfmt-yuv-planar.html)
  distinguish contiguous and separate planes. Expect rejection here
  even with the four compressed formats seen on Leap. Verify the raw
  list before changing anything. Never advertise NM12 as contiguous NV12.
* The [RDD broker](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_162_0_2_RELEASE/security/sandbox/linux/broker/SandboxBrokerPolicyFactory.cpp#L886) separately allows M2M nodes and
  listing /dev. The [GTK platform](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_162_0_2_RELEASE/gfx/thebes/gfxPlatformGtk.cpp#L201) requires EGL
  and enabled dma-bufs. The [decoder](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_162_0_2_RELEASE/dom/media/platforms/ffmpeg/FFmpegVideoDecoder.cpp#L948) checks codec
  permission, process and actual hardware WebRender
  ([ESR](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_153_9_0esr_RELEASE/dom/media/platforms/ffmpeg/FFmpegVideoDecoder.cpp#L837)). The [module](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_162_0_2_RELEASE/dom/media/platforms/ffmpeg/FFmpegDecoderModule.h#L60) builds a
  per-codec list. Open codecs can use ffvpx or system FFmpeg. H.264
  and HEVC need external libavcodec on GTK. The
  [runtime linker](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_162_0_2_RELEASE/dom/media/platforms/ffmpeg/FFmpegRuntimeLinker.cpp#L52) tries versioned sonames.
  [162](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_162_0_2_RELEASE/dom/media/platforms/ffmpeg/FFmpegVideoDecoder.cpp#L1084) tries the enabled Vulkan path, VA-API, then
  V4L2. [ESR](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_153_9_0esr_RELEASE/dom/media/platforms/ffmpeg/FFmpegVideoDecoder.cpp#L700) also checks its accelerated format cache.

Useful controls in a **fresh profile**, restart after each change.
[162 defaults](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_162_0_2_RELEASE/modules/libpref/init/StaticPrefList.yaml#L13300), [ESR defaults](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_153_9_0esr_RELEASE/modules/libpref/init/StaticPrefList.yaml#L12605),
[GTK zero-copy control](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_162_0_2_RELEASE/gfx/thebes/gfxPlatformGtk.cpp#L255) and
[dma-buf prefs](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_162_0_2_RELEASE/modules/libpref/init/StaticPrefList.yaml#L21627).

| Preference | Reading for this test |
|---|---|
| `media.hardware-video-decoding.enabled`, `.force-enabled` | true, false. Force can test a blocklist decision. It cannot provide missing formats or an accelerated renderer. |
| `media.ffmpeg.enabled`, `media.rdd-ffmpeg.enabled`, `media.ffvpx-hw.enabled` | Keep true. The latter concerns bundled open codecs. |
| `media.ffmpeg.disable-software-fallback`, `media.ffmpeg.allow-openh264` | false, true in release. A fallback can hide a hardware failure. Encoder preferences do not control playback. |
| `media.ffmpeg.vaapi.force-surface-zero-copy` | 2 automatic, 0 off, 1 on. A surface copy control after successful decode. |
| `media.hevc.enabled`, `media.hardware-video-decoding-vulkan.enabled` | true, false on these release builds. MFC is a separate device from RADV. |
| `gfx.webrender.software`, `widget.dmabuf.enabled`, `widget.dmabuf.force-enabled` | false, true, false. Software WebRender is a negative control. `widget.dmabuf-webgl.enabled` concerns WebGL. Feedback/export overrides in 162 are Nightly-only. |
| `media.v4l2*`, `media.ffmpeg.vaapi.enabled` | No such selector in the two static pref lists. Adding an arbitrary key will not select a decoder. |

In the session, use the helpers next to the executable
([new syntax](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_162_0_2_RELEASE/toolkit/xre/gfxtest/gfxtest.cpp#L34)). For GL tests use the desktop environment,
e.g. launch the shell via `systemd-run --user --pty --wait /bin/sh`.
Inspect the renderer and CAPTURE locally.

```sh
for d in /usr/lib64/firefox /usr/lib64/firefox-esr; do
    if test -x "$d/gfxtest"; then
        "$d/gfxtest" glx -w
        "$d/gfxtest" v4l2 -d /dev/video6
    elif test -x "$d/v4l2test"; then
        "$d/glxtest" -w
        "$d/v4l2test" -d /dev/video6
    fi
done
flatpak run --command=/app/lib/firefox/gfxtest org.mozilla.firefox v4l2 -d /dev/video6
```

### 2. FFmpeg decoding to memory is insufficient

[Firefox's lookup](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_162_0_2_RELEASE/dom/media/platforms/ffmpeg/FFmpegVideoDecoder.cpp#L3538) uses `h264_v4l2m2m`,
`hevc_v4l2m2m`, `vp8_v4l2m2m`, `vp9_v4l2m2m` and `av1_v4l2m2m`
([ESR](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_153_9_0esr_RELEASE/dom/media/platforms/ffmpeg/FFmpegVideoDecoder.cpp#L3255)). AV1 is absent on this chip and in
[FFmpeg's wrapper list](https://github.com/FFmpeg/FFmpeg/blob/n9.1/libavcodec/v4l2_m2m_dec.c#L260). On Tumbleweed the restricted
[8.1.3 recipe](https://api.opensuse.org/public/source/openSUSE:Factory/ffmpeg-8/ffmpeg-8.spec) and [9.1 recipe](https://api.opensuse.org/public/source/openSUSE:Factory/ffmpeg-9/ffmpeg-9.spec) select
[8's decoders](https://api.opensuse.org/public/source/openSUSE:Factory/ffmpeg-8/enable_decoders) and [9's decoders](https://api.opensuse.org/public/source/openSUSE:Factory/ffmpeg-9/enable_decoders). Of these
five they list only VP8 and VP9. Check `ffmpeg -decoders` and the
library the RDD process maps. The presence of libopenh264 or a browser
plugin cannot supply those missing wrapper names.

The normal stateful path in FFmpeg is as follows.

1. Enumerate video nodes and check QUERYCAP, compressed and raw
   ENUM_FMT, TRY_FMT and S_FMT. [Device setup](https://github.com/FFmpeg/FFmpeg/blob/n8.0/libavcodec/v4l2_m2m.c#L64),
   [context](https://github.com/FFmpeg/FFmpeg/blob/n8.0/libavcodec/v4l2_context.c#L480) and [format map](https://github.com/FFmpeg/FFmpeg/blob/n8.0/libavcodec/v4l2_fmt.c#L65) include
   NM12 to AV_PIX_FMT_NV12. Queue roles are reversed from the viewer's
   point of view. Defaults are [16 OUTPUT](https://github.com/FFmpeg/FFmpeg/blob/n8.0/libavcodec/v4l2_m2m.h#L40) and
   [20 CAPTURE](https://github.com/FFmpeg/FFmpeg/blob/n8.0/libavcodec/v4l2_m2m_dec.c#L228) buffers. REQBUFS returns the actual number.
2. QUERYBUF and mmap each plane, QBUF compressed input, STREAMON,
   G_FMT after parsing the header, try S_SELECTION then G_SELECTION
   on success. Queue capture buffers, STREAMON, poll for read, write
   and events, DQBUF and requeue when released. DECODER_CMD STOP,
   LAST or EOS, STREAMOFF. [Decoder setup](https://github.com/FFmpeg/FFmpeg/blob/n8.1/libavcodec/v4l2_m2m_dec.c#L47),
   [buffer handling](https://github.com/FFmpeg/FFmpeg/blob/n8.0/libavcodec/v4l2_buffers.c#L525) and [poll and drain](https://github.com/FFmpeg/FFmpeg/blob/n8.0/libavcodec/v4l2_context.c#L228).
   SOURCE_CHANGE subscription failure is fatal if the input dimensions
   are unknown. EOS subscription failure only warns. DQEVENT and G_FMT
   handle size changes where supported. The seven patches make one
   fixed-size VP9 null-output test pass on Leap. That says nothing
   about an in-stream change.
3. Stock wrappers pass **mapped pixel planes** in AVFrame. Checked
   [7.1](https://github.com/FFmpeg/FFmpeg/blob/n7.1/libavcodec/v4l2_buffers.c#L302), [8.1](https://github.com/FFmpeg/FFmpeg/blob/n8.1/libavcodec/v4l2_buffers.c#L325) and
   [9.1](https://github.com/FFmpeg/FFmpeg/blob/n9.1/libavcodec/v4l2_buffers.c#L326). This path does not export each plane via
   VIDIOC_EXPBUF. Firefox [chooses DRM PRIME](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_162_0_2_RELEASE/dom/media/platforms/ffmpeg/FFmpegVideoDecoder.cpp#L238), turns
   off automatic cropping, expects an AVDRMFrameDescriptor in data[0]
   and uses [20 as a pool estimate](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_162_0_2_RELEASE/dom/media/platforms/ffmpeg/FFmpegVideoDecoder.cpp#L2513).
   [The conversion rejects non-PRIME frames](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_162_0_2_RELEASE/dom/media/platforms/ffmpeg/FFmpegVideoFramePool.cpp#L408).
   Building stock FFmpeg with libdrm or adding codecs alone cannot fix it.

### 3. Two fds and EGL

A concrete starting point for a port is the [Pi FFmpeg branch at
f60aae17](https://github.com/jc-kynesim/rpi-ffmpeg/blob/f60aae17021abae85b1ba9759e8b2da33f723902/libavcodec/v4l2_buffers.c#L427), which sets object indices, pitch and
offset per plane, [exports fds](https://github.com/jc-kynesim/rpi-ffmpeg/blob/f60aae17021abae85b1ba9759e8b2da33f723902/libavcodec/v4l2_buffers.c#L601) and offers
[DRM PRIME](https://github.com/jc-kynesim/rpi-ffmpeg/blob/f60aae17021abae85b1ba9759e8b2da33f723902/libavcodec/v4l2_m2m_dec.c#L1170). It still needs testing on NM12.
Firefox's [162 converter](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_162_0_2_RELEASE/dom/media/platforms/ffmpeg/FFmpegVideoFramePool.cpp#L455) and
[ESR converter](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_153_9_0esr_RELEASE/dom/media/platforms/ffmpeg/FFmpegVideoFramePool.cpp#L483) assume one object for the contiguous
YUV420/NV12 case. Even the separate R8 and GR88 layer case explicitly
requires one object. P010 code exists but does not open the probe gate.
An NM12 frame with two objects needs each plane's real object index,
fd, offset, pitch, modifier, lifetime and visible rectangle preserved.
Check the additional rows, nonzero crop, B-frame timestamps, drain,
seek and reuse under load. A single-buffer CPU copy is a possible
correctness control with a cost. A working port therefore needs a
probe change, an exporting FFmpeg and a multi-object import change,
or a proven contiguous output alternative. Do not remove the checks.

[DMABufSurface](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_162_0_2_RELEASE/widget/gtk/DMABufSurface.cpp#L279) requires GL_OES_EGL_image and
EGL_EXT_image_dma_buf_import. [YUV texture creation](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_162_0_2_RELEASE/widget/gtk/DMABufSurface.cpp#L2111)
imports planes as EGLImages and binds GL_TEXTURE_2D. Explicit modifiers
use EGL_EXT_image_dma_buf_import_modifiers. The separate export path
also checks EGL_MESA_image_dma_buf_export. Expect R8 + GR88 for NV12,
three R8 textures for I420. The [Zink report](upstream/mesa-zink-yuv-dmabuf-no-modifiers.md)
found **zero modifiers for NV12 but five for R8** on Leap. RADV also
advertised R8G8 and NV12 with linear. Check GR88 in EGL and the actual
binds. A missing composite NV12 modifier list can affect other paths
without preventing this per-plane import. Run `gpu/dmabuf-formats` on
each stack. Mesa e0546fe5 on main is a candidate for NV12/P010, still
unverified here. It cannot solve the first two obstacles.

## What Flathub actually ships on arm64

I read the stable aarch64 ref, its OSTree commit metadata and selected
files, without installing or running those files. Versions in this table
are the first releases in [Flathub AppStream](https://flathub.org/api/v2/appstream/org.mozilla.firefox).
Use the commit to identify an exact deployment, as the listing can change
before every architecture is updated. Runtime means Freedesktop except
for GNOME Web.

| Application and ref | Listing | Commit prefix | Runtime | Devices |
|---|---|---|---|---|
| [org.mozilla.firefox](https://dl.flathub.org/repo/refs/heads/app/org.mozilla.firefox/aarch64/stable) | 162.0.2 | `ffd0d4d9059d` | 25.08 | all |
| [org.chromium.Chromium](https://dl.flathub.org/repo/refs/heads/app/org.chromium.Chromium/aarch64/stable) | 159.0.8154.112 | `7f589590e9a0` | 25.08 | all |
| [com.brave.Browser](https://dl.flathub.org/repo/refs/heads/app/com.brave.Browser/aarch64/stable) | 1.101.68 | `a90f88ec7bf3` | 26.08 | all |
| [com.vivaldi.Vivaldi](https://dl.flathub.org/repo/refs/heads/app/com.vivaldi.Vivaldi/aarch64/stable) | 8.3.4191.64 | `4d804fd8d75e` | 25.08 | all |
| [io.github.ungoogled_software.ungoogled_chromium](https://dl.flathub.org/repo/refs/heads/app/io.github.ungoogled_software.ungoogled_chromium/aarch64/stable) | 159.0.8154.112-1 | `6056442aa100` | 26.08 | all |
| [org.gnome.Epiphany](https://dl.flathub.org/repo/refs/heads/app/org.gnome.Epiphany/aarch64/stable) | 51.3 | `90ba936539c3` | 51 | dri, input |

To repeat the inspection, the [Flathub repository](https://dl.flathub.org/repo/config)
serves `refs/heads/{app or runtime}/{ID}/aarch64/{branch}`. Read
`objects/{first two hex digits}/{remaining digits}.commit` and its
`xa.metadata`. Follow the root dirtree and the `files` subtree to the
archive-z2 file objects. I used GLib GVariant, checked commit and tree
hashes, decompressed in memory and read strings or the ELF note.
This is binary inspection, not a signature check or proof of the active
library. The following SHA-256 prefixes are of decompressed files.

| Ref / commit prefix | File under files | SHA-256 prefix | V4L2 evidence |
|---|---|---|---|
| [Freedesktop 25.08](https://dl.flathub.org/repo/refs/heads/runtime/org.freedesktop.Platform/aarch64/25.08) a46f46f95abb | lib/aarch64-linux-gnu/libavcodec.so.61.19.101 | 986d30a3ba13 | VP8/9 in decoder allowlist |
| [codecs-extra 25.08-extra](https://dl.flathub.org/repo/refs/heads/runtime/org.freedesktop.Platform.codecs-extra/aarch64/25.08-extra) 6c40f2688da5 | lib/libavcodec.so.61.19.101 | 2667e23a60d5 | all four |
| [Freedesktop 26.08](https://dl.flathub.org/repo/refs/heads/runtime/org.freedesktop.Platform/aarch64/26.08) c7ee145b703a | lib/aarch64-linux-gnu/libavcodec.so.62.28.104 | 7199fdf895fa | VP8/9 in decoder allowlist |
| [codecs-extra 26.08-extra](https://dl.flathub.org/repo/refs/heads/runtime/org.freedesktop.Platform.codecs-extra/aarch64/26.08-extra) 9185f46975c9 | lib/libavcodec.so.62.28.104 | 9ce50faa209b | all four |
| [ffmpeg-full 24.08](https://dl.flathub.org/repo/refs/heads/runtime/org.freedesktop.Platform.ffmpeg-full/aarch64/24.08) 7c367d602d27 | libavcodec.so.61.3.100 | c6ed2d633f3a | all four, old extension point |
| Firefox above | lib/firefox/libxul.so | 05a220238ad8 | V4L2 init and dma-buf error messages, four wrappers |

“All four” means H.264, HEVC, VP8 and VP9. The extra libraries have
`--enable-decoders` after `--disable-decoders` and the corresponding
`*_v4l2m2m_decoder` strings. Even the reduced libraries contain some
unregistered names, so checking just `strings | grep h264` would mislead.
`--enable-libv4l2` by itself says nothing about PRIME. The base platform
list matches the six wrappers seen on Leap. No application-level FFmpeg
override in this Firefox launcher, `/app/lib/ffmpeg` contains a placeholder.
Expect the 25.08 runtime's libavcodec or its 25.08-extra replacement,
alongside bundled mozavcodec for open codecs. The runtime declares
`add-ld-path=lib` on codecs-extra. Verify the actual RDD mapping under
load from the host, substituting the RDD process number locally.

```sh
flatpak run --command=sh org.mozilla.firefox -c '
    grep "^runtime-extensions=" /.flatpak-info
    ls /dev/video6
    find /usr /app -name "libavcodec.so.*"'
awk '/lib(moz)?avcodec.*so/ {print $NF}' /proc/"$RDD_PID"/maps | sort -u
```

### A local graphics extension

The [Flatpak extension mechanism](https://docs.flatpak.org/en/latest/extension.html)
and the three runtime metadata files agree. GNOME 51
([84e184cec0a7](https://dl.flathub.org/repo/refs/heads/runtime/org.gnome.Platform/aarch64/51))
uses GL **26.08**. Firefox here uses **25.08**. Their extension points
also accept the corresponding -extra and 1.4 branches. Use the plain
matching branch per build. Both
[25.08](https://dl.flathub.org/repo/refs/heads/runtime/org.freedesktop.Platform.GL.default/aarch64/25.08)
and [26.08](https://dl.flathub.org/repo/refs/heads/runtime/org.freedesktop.Platform.GL.default/aarch64/26.08)
GL.default trees already contain `lib/dri/zink_dri.so` and kms_swrast.
Start by pairing **their Zink** with **our RADV**. This avoids replacing
EGL, GBM and Mesa in every runtime. The host ICD path and
[per-card policy](../gpu/10-xclipse.conf) do not automatically carry over.

#### Build and validate on the laptop

[gpu/flatpak-gl.sh](../gpu/flatpak-gl.sh) consumes the glibc zip from
[gpu/radv.sh](../gpu/radv.sh). Use a new directory. The pinned RADV
build is expensive. I reused its existing 1fb017b output. With no zip,
schedule the existing cross build separately before packaging.

```sh
work=$(mktemp -d)
src=${S10FE_GPU_WORK:-$HOME/scratch/work/s10fe-gpu}/radv-xclipse
nice -n 19 ionice -c3 gpu/flatpak-gl.sh "$src"/dist/radv-xclipse-glibc-*.zip "$work/gl"
ostree --repo="$work/check" init --mode=archive
for f in "$work"/gl/*.flatpak; do
    flatpak build-import-bundle "$work/check" "$f"
done
ostree --repo="$work/check" refs
```

I built and reimported both arm64 bundles in a temporary repository.
Each has the branch's Platform, Sdk and ExtensionOf ref, the unchanged
driver (SHA-256 prefix 4044cef8d49a, compared byte for byte), its notice,
a JSON file pointing to a private, renamed ICD and our two drirc rules.
There is no second Mesa build. The zip needs up to GLIBC_2.38 and
GLIBCXX_3.4.29. Against the 25.08, 26.08 and GNOME 51 arm64 trees above
I found all 14 DT_NEEDED libraries under lib/aarch64-linux-gnu. Comparing
`readelf -W --dyn-syms` global undefined imports to the union of exports
with symbol versions left zero missing in each tree. This is a static
check. Loader order, dlopen, the kernel interface and rendering need the
tablet. Bundle hashes vary with export time.

#### First installation and A/B test

Stage just the two bundles in /run/video. Run the following in the test
user's session. From a root shell prefix each flatpak command with
`./web-video-bench --session`. Confirm there is no previous local
extension under the same name before installing. The bundles are local,
unsigned and have no update feed.

```sh
cd /run/video
id=org.freedesktop.Platform.GL.xclipse
flatpak list --runtime --columns=application,branch,installation | grep -F "$id"
flatpak install --user --bundle "./$id-25.08.flatpak"
flatpak install --user --bundle "./$id-26.08.flatpak"
FLATPAK_GL_DRIVERS=xclipse:default flatpak --gl-drivers
FLATPAK_GL_DRIVERS=xclipse:default flatpak run --command=sh org.gnome.Epiphany -c '
    grep "^runtime-extensions=" /.flatpak-info
    cd /usr/lib/aarch64-linux-gnu/GL || exit
    ls xclipse/vulkan/icd.d/xclipse.json default/lib/dri/zink_dri.so
    ldd xclipse/lib/libvulkan_xclipse.so'
```

Flatpak matches the [extension suffix against active drivers](https://github.com/flatpak/flatpak/blob/1.18.6/common/flatpak-utils.c#L1685).
Set [FLATPAK_GL_DRIVERS](https://github.com/flatpak/flatpak/blob/1.18.6/common/flatpak-utils.c#L525)
**outside** Flatpak. The selector replaces the list. I verified the
two driver names on the laptop. Keep default for Mesa. If the mount is
missing, check architecture, branch, active drivers and deployment scope
before going further. The extension adds lib and merges vulkan/icd.d.
A unique library path and VK_DRIVER_FILES inside the sandbox select
only our Vulkan ICD for this test. [DRIRC_CONFIGDIR](https://github.com/chaotic-cx/mesa-mirror/blob/main/src/util/xmlconfig.c#L1541)
uses the packaged per-card file instead of the usual drirc.d, so check
for lost application quirks before making it permanent.

```sh
export SINOPIA_SCOPE=system SINOPIA_DIAG=1 SINOPIA_CODECS=vp9 SINOPIA_HEIGHTS=1080
./browser-matrix.sh run web
SINOPIA_GL=xclipse ./browser-matrix.sh run web
unset SINOPIA_SCOPE SINOPIA_DIAG SINOPIA_CODECS SINOPIA_HEIGHTS
```

For a renderer check without a window, stage [dmabuf-formats](../gpu/dmabuf-formats)
beside the scripts. Both Freedesktop deployments and the GNOME runtime
inspected include python3 and gst-inspect-1.0. As the desktop user,
compare surfaceless EGL before and after the change. From root prefix
each expression with `./web-video-bench --session env`. No filesystem grant
needed. The laptop control printed llvmpipe with software rendering forced.

```sh
gl=/usr/lib/aarch64-linux-gnu/GL/xclipse
flatpak run --command=python3 org.gnome.Epiphany -I -B - < ./dmabuf-formats
FLATPAK_GL_DRIVERS=xclipse:default flatpak run --command=python3 \
    --env=VK_DRIVER_FILES="$gl/vulkan/icd.d/xclipse.json" \
    --env=DRIRC_CONFIGDIR="$gl/drirc.d" org.gnome.Epiphany -I -B - < ./dmabuf-formats
```

The matrix sets both sides of that boundary and enables LIBGL_DEBUG.
Check for xclipse-mapped, the actual renderer (Zink on Xclipse, no
llvmpipe), imports, CPU and video6 independently. Mapping the ICD alone
only proves it was loaded. Check inside the Web process too. A portal
launch can select extensions again with a different environment. While
the trial runs, as root on the isolated desktop, inspect only its
processes. Check both WebKit's view of devices and its mapped ICD.

```sh
for pid in $(pgrep -x WebKitWebProces); do
    base=/proc/$pid
    grep '^runtime-extensions=' "$base/root/.flatpak-info" || continue
    ls "$base/root/dev/video6" "$base/root/usr/lib/aarch64-linux-gnu/GL/xclipse"
    grep -Eo 'libvulkan_(xclipse|radeon)\.so|libgallium[^ /]*\.so|libvulkan_lvp\.so' "$base/maps" | sort -u
done
```

Repeat on a 25.08 client and a 26.08 client, then check Showtime and
the remaining apps grouped by runtime. Inspect Wayland presentation
and suspend/resume before deploying. To reverse the user trial, close
the test programs, omit SINOPIA_GL and uninstall just the new refs.

```sh
flatpak uninstall --user --runtime "$id//25.08" "$id//26.08"
```

#### GL.host and maintenance

The default driver list already includes host. This selects an extension
named org.freedesktop.Platform.GL.host if present. It does not import
the host's /usr. To test that name, give the script a fresh directory
and `host` as its third argument (the JSON path must change), install
those bundles in place of the xclipse experiment and use SINOPIA_GL=host.
An alternative [unmaintained installation](https://docs.flatpak.org/en/latest/extension.html#unmaintained-flatpak-extensions)
puts the **contents** of that host build's tree/files under
`$XDG_DATA_HOME/flatpak/extension/org.freedesktop.Platform.GL.host/aarch64/26.08/`
(or ~/.local/share for the default data home), likewise 25.08, or under
/var/lib/flatpak/extension for the system. Flatpak will not update that
directory. Do not mix the two mechanisms.

For an image prefer managed, signed refs for both branches and a
tested host selector or explicit session policy. Keep the two loader
rules, including kms_swrast for exynos-drmdpu. Avoid forcing Zink on
both cards. Check that the selected policy reaches portal children,
that only one RADV sees the GPU and that branch updates preserve
selection. If an SDK ABI moves, rebuild RADV against that SDK's arm64
sysroot. If Zink itself needs changes, fork the matching
[Freedesktop SDK Mesa recipe](https://gitlab.com/freedesktop-sdk/freedesktop-sdk/-/tree/master/elements/components)
for each branch, retain Wayland, GBM, EGL and gallium zink,swrast,
package its DRI modules, libraries, EGL vendor JSON and GBM module
in GL.default's relative layout alongside our ICD, then test with
only that complete extension selected. This separate expensive fork
is unwarranted until the thin extension fails.

## Chromium on arm64

[Linux stable](https://chromiumdash.appspot.com/fetch_releases?channel=Stable&platform=Linux&num=1)
was 159.0.8154.112. [GN defaults](https://github.com/chromium/chromium/blob/159.0.8154.112/media/gpu/args.gni#L11) set use_v4l2_codec
false and normally use_vaapi true on arm64 Linux Ozone.
[Factory Chromium rev 565, lines 1258 and 1324](https://api.opensuse.org/public/source/openSUSE:Factory/chromium/chromium.spec?rev=565)
selects VA-API and Chrome codec branding, with no V4L2 switch.
Expect a rebuild for that package. FFmpeg replacement cannot add the
Chromium GPU process backend. Here is what I found in the four Flathub
aarch64 executables from the table above.

| Player | Binary under files, SHA-256 prefix | Native stateful implementation |
|---|---|---|
| Chromium | chromium/chrome 8de235c0ad55 | [recipe](https://github.com/flathub/org.chromium.Chromium/blob/0ea57518b5ce0f43397ec56126fc446ce88a44c0/build-aux/bootstrap.sh#L54) selects VA-API. VaapiWrapper present, no stateful source string |
| Brave | brave/brave 4cd1eda72ee7 | same binary evidence as Chromium, no positive V4L2 evidence |
| Vivaldi | vivaldi/vivaldi fa0fe3239bb1 | same as Brave |
| ungoogled Chromium | chromium/chrome c07b9f16da92 | **yes**. [arm64 build](https://github.com/flathub/io.github.ungoogled_software.ungoogled_chromium/blob/dec2ba6795a8a5283badf9f60274662498c98928/build-aux/bootstrap.sh#L55) sets V4L2 true and VA-API false. Binary includes V4L2StatefulVideoDecoder, v4l2_stateful_video_decoder.cc and V4L2Device |

All four contain the bare text V4L2VideoDecoder. Even the
[generic decoder name table](https://github.com/chromium/chromium/blob/159.0.8154.112/media/base/decoder.cc#L56) contains it.
Negative string searches are evidence, not proof of vendor build flags.
Start with ungoogled before considering a local Chromium build.
For a source trial use a matching Linux checkout with the distribution's
normal toolchain and add these GN choices. Verify their effective values
with `gn args out/Sinopia --list --short`. No browser was built here.

```gn
target_os = "linux"
target_cpu = "arm64"
is_debug = false
is_component_build = false
symbol_level = 0
ozone_platform_wayland = true
use_v4l2_codec = true
use_vaapi = false
proprietary_codecs = true
ffmpeg_branding = "Chrome"
```

Codec branding controls what is offered. [HEVC parser flags](https://github.com/chromium/chromium/blob/159.0.8154.112/media/media_options.gni#L127)
do not implement stateful HEVC playback. [The actual feature string](https://github.com/chromium/chromium/blob/159.0.8154.112/media/base/media_switches.cc#L1499)
is `AcceleratedVideoDecoder`. It defaults **off** in a V4L2-only build.
[Both compiled in](https://github.com/chromium/chromium/blob/159.0.8154.112/media/base/decoder.cc#L106) means VA-API wins unless
`PreferV4L2VideoAcceleration` is on. The GL gates are separate.
For a one-off test as the session user, in `/run/video`, run

```sh
SINOPIA_V4L2=1 SINOPIA_DIAG=1 SINOPIA_CODECS=vp9 SINOPIA_HEIGHTS=1080 \
    ./browser-matrix.sh run ungoogled chromium
```

The [switch list](../video/browser-matrix.sh) requests ANGLE GL,
AcceleratedVideoDecoder, PreferV4L2VideoAcceleration,
AcceleratedVideoDecodeLinuxGL and AcceleratedVideoDecodeLinuxZeroCopyGL
plus V4L2 and pipeline logging. Repeat without SINOPIA_V4L2 as a control.
Keep the sandbox on. Compare `chrome://version` flags, `chrome://gpu`
feature status, problems and decode profile/size ranges with
[media-internals](https://github.com/chromium/chromium/blob/159.0.8154.112/docs/gpu/vaapi.md#L115) for the actual stream. A GPU
compositor, generic GpuVideoDecoder label or enabled feature alone
is insufficient. Look for V4L2 initialization, video6 held and frames.

### Why even that build should fail today

1. [Linux config discovery](https://github.com/chromium/chromium/blob/159.0.8154.112/media/gpu/v4l2/v4l2_utils.cc#L583) scans video0–255 and
   OUTPUT_MPLANE, uses QUERYCTRL/QUERYMENU or
   [default profiles](https://github.com/chromium/chromium/blob/159.0.8154.112/media/gpu/v4l2/v4l2_utils.cc#L457), and ENUM_FRAMESIZES. Without
   stepwise or continuous sizes the [fallback](https://github.com/chromium/chromium/blob/159.0.8154.112/media/gpu/v4l2/v4l2_utils.cc#L526) is
   16×16 to **1920×1088**. The AYH3 decoder ioctl table
   (`mfc_dec_v4l2.c:1809ff`) lacks enum_framesizes. Expect no 1440p/4K
   advertisement until this is addressed. [Device selection](https://github.com/chromium/chromium/blob/159.0.8154.112/media/gpu/v4l2/v4l2_device.cc#L947)
   also needs a known raw output. [NM12 is mapped](https://github.com/chromium/chromium/blob/159.0.8154.112/media/gpu/chromeos/fourcc.cc#L368).
   The [GPU broker rules](https://github.com/chromium/chromium/blob/159.0.8154.112/content/common/gpu_pre_sandbox_hook_linux.cc#L118) name video-dec0–4 and
   media-dec0–4. Check for access failures on video6 in each downstream
   build before interpreting a missing device. A downstream fix should
   grant only the verified non-secure decoder.
2. [VideoDecoderPipeline](https://github.com/chromium/chromium/blob/159.0.8154.112/media/gpu/chromeos/video_decoder_pipeline.cc#L250) calls
   [IsV4L2DecoderStateful](https://github.com/chromium/chromium/blob/159.0.8154.112/media/gpu/v4l2/v4l2_utils.cc#L649) on the first decoder.
   H264, VP8 or VP9 (whole frames) select V4L2StatefulVideoDecoder.
   The other path uses V4L2VideoDecoder for slice/frame requests.
   [The stateful decode call explicitly rejects HEVC](https://github.com/chromium/chromium/blob/159.0.8154.112/media/gpu/v4l2/v4l2_stateful_video_decoder.cc#L519).
   MFC lacks AV1.
3. [Initialization](https://github.com/chromium/chromium/blob/159.0.8154.112/media/gpu/v4l2/v4l2_stateful_video_decoder.cc#L395) asks for MMAP input buffers
   (16 H.264, two otherwise, 2 MiB through 1080p and 4 above),
   starts OUTPUT and **requires VIDIOC_SUBSCRIBE_EVENT for
   V4L2_EVENT_SOURCE_CHANGE even to initialize CAPTURE**.
   Neither AYH3 nor the seven patches implement this. Merely returning
   success would leave the client waiting. Implement the initial and
   later resolution notifications, POLLPRI and DQEVENT, preserve drain
   and reconfiguration order, and test [the stateful API](https://docs.kernel.org/userspace-api/media/v4l/dev-decoder.html)
   against a small client first. This is the first driver project
   worth doing for other browsers. No module swapping.
4. CAPTURE needs [G_SELECTION COMPOSE](https://github.com/chromium/chromium/blob/159.0.8154.112/media/gpu/v4l2/v4l2_queue.cc#L1136),
   [format selection and allocation](https://github.com/chromium/chromium/blob/159.0.8154.112/media/gpu/v4l2/v4l2_stateful_video_decoder.cc#L716) and
   G_EXT_CTRLS MIN_BUFFERS_FOR_CAPTURE. On this class the reference
   estimate is at least eight, checked against 18. Driver allocation
   requests that count plus two and [EXPBUF](https://github.com/chromium/chromium/blob/159.0.8154.112/media/gpu/v4l2/v4l2_queue.cc#L139).
   Client allocation uses DMABUF and VIDEO_MAX_FRAME slots.
   Verify [LAST and START after drain](https://github.com/chromium/chromium/blob/159.0.8154.112/media/gpu/v4l2/v4l2_stateful_video_decoder.cc#L957) as well as STOP.
   The [local patch](../kernel/patch/mfc-decoder-stop-command.patch)
   does not establish that every START state works.
5. [Linux GL and Vulkan choices](https://github.com/chromium/chromium/blob/159.0.8154.112/media/mojo/services/gpu_mojo_media_client_linux.cc#L42) prefer NV12/P010 for
   Vulkan, or for GL with the zero-copy feature and native pixmap
   support. Otherwise AR24/BGR4 requires a working conversion path.
   [Ozone Wayland](https://github.com/chromium/chromium/blob/159.0.8154.112/ui/ozone/platform/wayland/gpu/wayland_surface_factory.cc#L91) checks EGL dma-buf import.
   [EGL binding](https://github.com/chromium/chromium/blob/159.0.8154.112/ui/ozone/common/native_pixmap_egl_binding.cc#L219) passes plane fds, offsets, pitches
   and valid modifiers when supported. Try ANGLE GL on Zink first,
   then disable AcceleratedVideoDecodeLinuxZeroCopyGL as a control.
   An ANGLE Vulkan context alone does not establish a Vulkan compositor
   or decoder. For a Vulkan comparison inspect external-memory dma-buf
   import, YCbCr sampling, matching DRM modifiers and plane layout.
   [VulkanImage on Linux](https://github.com/chromium/chromium/blob/159.0.8154.112/gpu/vulkan/vulkan_image_linux.cc#L50) imports the first fd with
   plane layouts. Verify multi-object support before expecting MFC's
   two fds to work there. A working RGB desktop proves none of this.

### What can be reused

| Distribution | Evidence and value for Sinopia |
|---|---|
| postmarketOS | [Their instructions](https://wiki.postmarketos.org/wiki/Chromium) use [Alpine Chromium](https://pkgs.alpinelinux.org/package/edge/community/aarch64/chromium). The [APKBUILD](https://github.com/alpinelinux/aports/blob/master/community/chromium/APKBUILD#L841) passes use_vaapi and no use_v4l2_codec. An arm64 musl package, no drop-in for MicroOS. |
| Mobian | [Debian base](https://wiki.debian.org/Mobian). [Debian's current rules](https://salsa.debian.org/chromium-team/chromium/-/raw/master/debian/rules#L93) enable **both** on arm64. [arm64 DEBs](https://packages.debian.org/sid/arm64/chromium/download) are a useful comparison in a matching userland. Check that release's own rules. No special Mobian MFC build verified. |
| Fedora Asahi | [Fedora's spec](https://src.fedoraproject.org/rpms/chromium/raw/rawhide/f/chromium.spec#_101) enables V4L2 and disables VA-API on aarch64. [Asahi's video driver](https://asahilinux.org/docs/platform/feature-support/m1/) is tied to linux-asahi. Fedora's [RPM](https://packages.fedoraproject.org/pkgs/chromium/chromium/) is a candidate with its own dependencies, not proof of Samsung playback. |
| Raspberry Pi OS | [Maintainer's 151 notes](https://forums.raspberrypi.com/viewtopic.php?p=2385322) describe moving to upstream stateful decode. [arm64 packages](https://archive.raspberrypi.com/debian/pool/main/c/chromium/) exist. Compare their patches and FFmpeg, not board-specific display assumptions. |
| Armbian | [Issue 9175](https://github.com/armbian/build/issues/9175) tracks a Rockchip image regression. Board builds and [Rockchip's MPP integration](https://blog.armsom.org/articles/205-rockchip-debian/) are not evidence of generic Samsung support. No reusable current MFC package established. |
| ChromeOS, Flex, LaCrOS | ChromeOS has different node naming and GPU integration. [Flex requires Intel/AMD x86-64](https://support.google.com/chromeosflex/answer/11552529?hl=en). [LaCrOS support ended](https://support.google.com/chromeos-beta/thread/284972520/ending-support-for-lacros-experimental-version-of-chrome-browser-for-chromeos?hl=en). Neither supplies a standalone arm64 browser for this system. |

These are sources of patches or controlled comparisons. Do not mix
distribution libraries into the root snapshot. The existing ungoogled
Flatpak is the cheapest way to separate browser build work from driver work.

## WebKitGTK and GStreamer on this image

### Which parts of web/ still apply

[WebKit 245697](https://bugs.webkit.org/show_bug.cgi?id=245697) remains
open. The problem observed on Leap was a branch into interpreter
assembly with no BTI landing pad in a BTI-marked library. The
[Factory spec, revision 18, lines 441–444](https://api.opensuse.org/public/source/openSUSE:Factory/webkitgtk/webkitgtk.spec?rev=18)
changes branch protection to pac-ret. I streamed the aarch64 RPMs
below, read the shared objects with bsdtar and used the read-only
feature_word parser from [the checker](../web/sinopia-webkit-bti).
No RPM installation or execution. The GNU AArch64 FEATURE_1_AND
word is **2** (PAC, BTI bit clear) in both.

| Tumbleweed package at inspection | ELF | RPM SHA-256 |
|---|---|---|
| [libjavascriptcoregtk 2.54.5-2.1](https://download.opensuse.org/ports/aarch64/tumbleweed/repo/oss/aarch64/libjavascriptcoregtk-6_0-1-2.54.5-2.1.aarch64.rpm) | libjavascriptcoregtk-6.0.so.1.8.12 | f4389d69c2fb7171b48877806b9bc16c1fb62c4c6fbff625a4aca0af074372a9 |
| [libwebkitgtk 2.54.5-2.1](https://download.opensuse.org/ports/aarch64/tumbleweed/repo/oss/aarch64/libwebkitgtk-6_0-4-2.54.5-2.1.aarch64.rpm) | libwebkitgtk-6.0.so.4.19.8 | 9c8c6230c3c428f29944633052b0b60ab8786547074a921b9f4a53097d4b4c55 |

The URLs rotate. To check the deployed files independently, stage just
the checker beside the scripts and run `python3 -I -B ./sinopia-webkit-bti --check`.
GNOME 51 at 84e184cec0a7 also has PAC alone on libjavascriptcoregtk-6.0.so.1.8.11
(SHA-256 prefix 0302c5a843b5cc53). Its [WebKitGTK 2.54.4 recipe](https://gitlab.gnome.org/GNOME/gnome-build-meta/-/raw/gnome-51/elements/sdk/webkitgtk.inc#L52)
uses pac-ret. Leave the BTI service disabled and check future builds in
image QA. No transactional change or overlay needed on this snapshot.

Both WebKit binaries contain WEBKIT_SKIA_MSAA_SAMPLE_COUNT and
[WEBKIT_GST_DISABLE_GL_SINK](https://github.com/WebKit/WebKit/blob/webkitgtk-2.54.5/Source/WebCore/platform/graphics/gstreamer/MediaPlayerPrivateGStreamer.cpp#L4470). Test the MSAA setting
from web/ on the same complex page that previously triggered blitter
recursion. A simple video element does not exercise that fault. If
reproduced, set sample count zero for WebKit clients. For diagnosis,
compare disabling the GL sink separately. It changes video rendering
and can be expensive. In Epiphany 51.3 the
[startup call](https://github.com/GNOME/epiphany/blob/51.3/src/ephy-main.c#L210) and
[fatal critical switch](https://github.com/GNOME/epiphany/blob/51.3/lib/ephy-debug.c#L214) still exist.
G_DEBUG=none leaves the default nonfatal handling of criticals there.
Use only for a reproducible trap with incomplete colorimetry. Avoid
changing diagnostics for the whole desktop based on one clip.
For a Flatpak compare one run with `flatpak run --env=G_DEBUG=none
--env=WEBKIT_SKIA_MSAA_SAMPLE_COUNT=0 org.gnome.Epiphany --private-instance`.
Verify propagation to the Web process. Closing that instance rolls back
the experiment. Neither setting grants device access.

### Two different sandboxes

The [native launcher](https://github.com/WebKit/WebKit/blob/webkitgtk-2.54.5/Source/WebKit/UIProcess/Launcher/glib/BubblewrapLauncher.cpp#L959) specifically allows
[V4L2 nodes](https://github.com/WebKit/WebKit/blob/webkitgtk-2.54.5/Source/WebKit/UIProcess/Launcher/glib/BubblewrapLauncher.cpp#L503) for decoding. WebKit recognizes the
[v4l2 element prefix](https://github.com/WebKit/WebKit/blob/webkitgtk-2.54.5/Source/WebCore/platform/graphics/gstreamer/MediaPlayerPrivateGStreamer.cpp#L3778). In the GNOME runtime
`libgstvideo4linux2.so` (SHA-256 prefix d019f7501d4fcfc0) contains
1.28.6, v4l2videodec and the decoder name template. The host plugin
and registry are separate.

There is a second gate after Epiphany's outer Flatpak permissions.
[WebKit's Flatpak launcher](https://github.com/WebKit/WebKit/blob/webkitgtk-2.54.4/Source/WebKit/UIProcess/Launcher/glib/FlatpakLauncher.cpp#L61) uses flatpak-spawn
with --sandbox, share-gpu and no share-devices for the Web process.
[Flatpak 1.18.6](https://github.com/flatpak/flatpak/blob/1.18.6/portal/flatpak-portal.c#L991) translates that to dri even if
the caller has all. [All devices](https://github.com/flatpak/flatpak/blob/1.18.6/portal/flatpak-portal.c#L1025) would require
the additional flag. Expect a positive outer gst-inspect with --device=all
to be insufficient. Check /proc as above. Prefer native Web if the
child cannot see video6. Broadening every Web page's device access
would be a poor trade. GL acceleration and access to MFC are independent.

### Where a version upgrade helps

| Source check | 1.26.11 | 1.28.6 | 1.28.10 |
|---|---|---|---|
| Pool locked across streamoff during flush | [2367](https://github.com/GStreamer/gstreamer/blob/1.26.11/subprojects/gst-plugins-good/sys/v4l2/gstv4l2bufferpool.c#L2367) | [2388](https://github.com/GStreamer/gstreamer/blob/1.28.6/subprojects/gst-plugins-good/sys/v4l2/gstv4l2bufferpool.c#L2388) | [2433](https://github.com/GStreamer/gstreamer/blob/1.28.10/subprojects/gst-plugins-good/sys/v4l2/gstv4l2bufferpool.c#L2433) |
| TRY_FMT removes colorimetry on failed interpretation | [4397](https://github.com/GStreamer/gstreamer/blob/1.26.11/subprojects/gst-plugins-good/sys/v4l2/gstv4l2object.c#L4397) | [4408](https://github.com/GStreamer/gstreamer/blob/1.28.6/subprojects/gst-plugins-good/sys/v4l2/gstv4l2object.c#L4408) | [4389](https://github.com/GStreamer/gstreamer/blob/1.28.10/subprojects/gst-plugins-good/sys/v4l2/gstv4l2object.c#L4389) |

The line numbers move. Both risky operations remain. For
[5581](https://gitlab.freedesktop.org/gstreamer/gstreamer/-/work_items/5581)
retain the patched plane lengths and repeat a flushing seek after
an upgrade. The [local account](upstream/gstreamer-v4l2-seek-deadlock.md)
explains the lock re-entry on returning discarded buffers. Do not infer
that every seek hangs. For [colorspace zero](https://github.com/GStreamer/gstreamer/blob/1.28.10/subprojects/gst-plugins-good/sys/v4l2/gstv4l2object.c#L2346)
the driver returns DEFAULT, which can fail conversion. With partial
colorimetry the second row can edit a non-writable structure and cause
IS_MUTABLE. Compare known BT.709 and unspecified streams. Preserve
range and fix writability in the plugin before forcing a driver default.
The driver cannot always echo range-only requests (hardware notes 4.11).

The separate [5582](https://gitlab.freedesktop.org/gstreamer/gstreamer/-/work_items/5582)
problem is GL readback. 1.28.10 still assumes
[linear](https://github.com/GStreamer/gstreamer/blob/1.28.10/subprojects/gst-plugins-base/gst-libs/gst/gl/egl/gstglcontext_egl.c#L1878) with
[external_only false](https://github.com/GStreamer/gstreamer/blob/1.28.10/subprojects/gst-plugins-base/gst-libs/gst/gl/egl/gstglcontext_egl.c#L1926) in the no-modifier case.
Both reports were open at inspection. Check modifiers and the
[conversion test](upstream/gstreamer-gl-yuv-dmabuf-as-2d-texture.md)
in an isolated test image before using canvas or site effects.
If still affected, rebase the patch on Tumbleweed's own plugins-base,
check ABI and package updates, or use the plain memory path for the
comparison. [gstgl.sh](../video/gstgl.sh) targets Leap. Its binary
does not belong in MicroOS or in a GNOME runtime.

## Two YouTube failures to reproduce separately

These are **Leap observations** ([hardware notes](hardware.md#411-video-decoding-the-hardware-decoder-works-with-gstreamer)
and [sound after pause](todo.md)). The same public embed ended at 45.8 s
in Firefox and 43.5 s in Chromium at hd720. WebKit could still have
20 s buffered when the page stopped requesting data and closed MSE.
A direct watch at 1440p VP9 lasted over a minute and failed after pause.
There was no MFC error. A steady 45 s transfer is a useful control for
throughput, weak evidence about the next request to a different CDN.
A separate player logged a clock problem at 14 s. There is no evidence
yet that the two failures, or that warning, share a cause.

### Baseline and evidence

Use an unrestricted, embeddable public video over three minutes long,
a clean profile and ordinary playback. No account or protected content
needed. For a minimal embed run the existing server as the test user,
in the active Wayland session. Open the printed loopback address with
`/?youtube=PUBLIC_VIDEO_ID`. Use the same ID on the direct watch page.
Close that browser first, then interrupt the foreground server.

```sh
cd /run/video
./web-video-test /run/films 0
```

Repeat at least twice with no interaction for 120 s. Then pause at 20 s
for 5, 30 and 90 s in separate runs. Record **wall time and media time**
at the last successful request, first error, pause, resume, quality
change and source closure. A fixed failure time from page load even
when paused points away from a particular compressed frame. A failure
at the same segment after seeking calls for a representation comparison.

* The [IFrame API](https://developers.google.com/youtube/iframe_api_reference#onError) distinguishes generic HTML5
  failure 5 from missing client identification 153 and blocked embeds
  101/150. Check state 3, autoplay-blocked, quality changes and the
  actual code. The parent cannot inspect a cross-origin player's
  internal video. Use the correct frame in developer tools. The
  [quality methods are unsupported](https://developers.google.com/youtube/iframe_api_revision_history).
  The helper now records the change event and reports unknown until then.
* Preserve Console and Network locally across navigation. Record
  response class, MIME, transport, timing, cancelled requests, media
  ranges, player requests and buffer health. Inspect fetch **and** XHR
  including POSTs. Keep no full URLs, headers, profiles or HARs in
  reports. Use player statistics for current/optimal dimensions, dropped
  frames, codec (av01, vp09, avc1), throughput and buffer health.
  Compare time ranges, readyState, networkState, error.code, stalled,
  waiting, playing, seeking, encrypted, waitingforkey and sourceclose.
  Source closure can be cleanup after the original error.
* Firefox 162 has [about:logging](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_162_0_2_RELEASE/docshell/base/nsAboutRedirector.cpp#L144) and about:support.
  Use the media logging preset, decision log, codec table and console.
  I found no about:media entry in that redirector. Chromium has
  chrome://media-internals, chrome://gpu and the DevTools Media panel.
  Record decoder name, buffering transitions, pipeline status and
  timestamp of the first error. Use Web Inspector for GNOME Web.
  In a desktop terminal try the following for native Web, without
  saving the unfiltered output. [WebCore channels](https://github.com/WebKit/WebKit/blob/webkitgtk-2.54.5/Source/WebCore/platform/Logging.h#L131)
  depend on the build. [The GStreamer category](https://github.com/WebKit/WebKit/blob/webkitgtk-2.54.5/Source/WebCore/platform/graphics/gstreamer/MediaPlayerPrivateGStreamer.cpp#L337)
  is a second source.

```sh
WEBKIT_DEBUG=Media,MediaSource,Network \
GST_DEBUG='2,webkitmediaplayer:5,webkitwebsrc:5,v4l2videodec:4,basesink:4' \
epiphany --private-instance
```

### Embed, ranked hypotheses

1. **A later media or player request fails, or the site stops issuing
   it.** Compare first failing response against the direct page, a
   second video and another computer using the same connection. For
   403/429 or a challenge, stop repeated retries, use the supported
   direct player and check site/network policy. With no request at all,
   look for script errors, blocked storage, consent or embed restrictions.
   Check the real referrer and origin. Compare a normal HTTPS embed by
   the publisher. A loopback origin alone does not explain an error 5.
2. **Network path to the next CDN.** For timeouts, resets, DNS or TLS
   errors compare an ordinary second network and IPv4 vs IPv6 on a
   controlled network. Inspect negotiated HTTP version and failed
   range responses, system clock and certificate validity. Check loss
   or MTU only if failures track that path. Fix the failing route or
   DNS. Avoid permanent protocol changes based on one run.
3. **MSE switch, codec or WebKit-specific site decision.** Match
   representation and init-segment changes to append/decode failures.
   A fixed rendition that survives where adaptive playback fails points
   to reconfiguration. See controls below. The historical WebKit
   [User-Agent 403](https://bugs.webkit.org/show_bug.cgi?id=289194)
   was [fixed upstream](https://commits.webkit.org/291817@main).
   Compare the normal updated Linux arm64 browser to a supported
   desktop client, recording response differences and selected codecs.
   A failure in three engines weakens a WebKit-only explanation.
4. **Audio, power or keys.** Move these up only if the corresponding
   pause tests below show a correlated clock jump, background transition
   or EME event. First compare clear content. A decoder trace without
   a client error or drop spike is weak evidence against MFC itself.

### Direct watch after pause, ranked hypotheses

1. **Resume request or player state.** Check whether a range request is
   issued and accepted after resuming and whether a JavaScript exception
   or policy event precedes the message. Compare short and long pauses,
   fixed and automatic quality, controls and fresh direct navigation.
   The same HTTP error in both experiments would unify them. Follow the
   request-specific remedies above.
2. **Clock or audio device resumes incorrectly.** Compare a local file
   with sound against a video-only copy, then a muted session. Muting
   may leave the audio clock active. Inspect `pw-top` errors and
   `journalctl --user -b -u pipewire -u wireplumber` locally. Correlate
   discontinuities, clock-lost, late buffers or sinks stuck in PAUSED
   with media time. Reproduce in GStreamer and fix route, clock
   selection or resynchronization there before changing browser policy.
3. **Flushing seek, quality switch or GPU effects.** Look for new
   decoder instances, reallocation, a stalled pool, source buffer errors,
   IS_MUTABLE or blitter recursion. Repeat with a fixed VP9 stream,
   software VP9, then MSAA off in separate runs. A dead Web process
   warrants a crash investigation. A live player waiting for data
   warrants the network trace. Apply the matching GStreamer remedy above.
4. **Session and power.** Compare foreground screen-on and an ordinary
   idle interval of the same length. Check visibilitychange, lock,
   suspend/resume and throttling against the event times. Repeat once
   with `systemd-inhibit --what=idle:sleep --mode=block sleep 180`
   in another terminal and the desktop kept awake. If that matters,
   investigate video inhibition and resume. Do not disable sleep globally.
5. **EME.** Only pursue CDM provisioning or licence refusal for an
   encrypted stream with a key-system error. Verify support through the
   service's own diagnostics. Use clear content to isolate it.

### Control the codec

Compare the site's manual quality menu with automatic quality and confirm
the actual **codec** after every change. Selecting 720p does not select
H.264. Test AV1 preference where offered. For a hard constraint use the
single-codec local files, then a controlled DASH manifest with only one
codec and representation, then two resolutions of that codec. Repeat
with a known switch time. The Leap DASH control already reached 4K.
AV1 is the software control. Probe actual MIME strings in the relevant
frame with [Media Capabilities](https://developer.mozilla.org/en-US/docs/Web/API/MediaCapabilities/decodingInfo).
Use the real profile, level, bitrate and dimensions. These answers
predict support and efficiency. Confirm with the measured decoder.

```js
for (const contentType of ['video/webm; codecs="vp09.00.40.08"',
                           'video/mp4; codecs="avc1.640028"',
                           'video/mp4; codecs="av01.0.08M.08"']) {
    const video = {contentType, width:1920, height:1080, bitrate:4000000, framerate:30};
    console.log(contentType, MediaSource.isTypeSupported(contentType),
        await navigator.mediaCapabilities.decodingInfo({type:'media-source', video}));
}
```

## Shipping decision

**Make the distribution's Epiphany the default for this image.** Keep
the host GStreamer stack, kernel fixes, firmware and GPU rules together.
[image/packages](../image/packages) already asks for epiphany, WebKit
via dependencies, GStreamer utilities and plugins. Confirm the four
registered elements and actual demuxers/parsers after each snapshot.
Do not promise H.264 and HEVC on the strength of the element names.
Avoid two indistinguishable Web launchers in the next image. Keep the
[Flatpak](../image/flatpaks) as a test option until the child can use
the decoder. This study changes neither image manifest.

Choose Firefox stable for sites that need another engine, as an RPM
while GL integration is pending or the regular Flathub build once
rendering works. Keep default sandbox and preference values. Offer
Chromium for compatibility, ungoogled as the first stateful experiment.
Do not force a software fallback to advertise 4K. On this display a
stable lower quality can cost less and look better than missed frames.

These are engineering estimates, **5 is better** in each column.
Video values sustained clear playback on this tablet. Efficiency uses
CPU evidence, with no wattmeter measurements. Maintenance assumes
normal vendor updates, site scores estimate reach and DRM rates a
verifiable delivery path for arm64, without promising service acceptance.

| Choice | Video | Efficiency | Maintenance | Sites | DRM |
|---|---:|---:|---:|---:|---:|
| Native Web | 5 | 5 | 4 | 3 | 1 |
| Flatpak Web as shipped | 2 | 1 | 5 | 3 | 1 |
| Firefox stable or ESR native | 2 | 2 | 5 | 5 | 1 |
| Firefox Flathub before GL repair | 2 | 1 | 5 | 5 | 1 |
| Chromium, Brave or Vivaldi Flathub as shipped | 2 | 1 | 5 | 5 | 2 |
| ungoogled Flathub on current kernel | 2 | 1 | 4 | 4 | 1 |
| Google Chrome arm64, separate vendor option | 2 | 2 | 3 | 5 | 4 |
| Local Firefox or Chromium fork before driver work | 2 | 2 | 1 | 4 | 1 |

### Widevine exists on Linux arm64

I checked [Google's arm64 index](https://dl.google.com/linux/chrome/deb/dists/stable/main/binary-arm64/Packages) and streamed the listed
[Chrome stable 159.0.8154.112-1 package](https://dl.google.com/linux/chrome/deb/pool/main/g/google-chrome-stable/google-chrome-stable_159.0.8154.112-1_arm64.deb).
SHA-256 was 532edb79c34742f2c1a474581ac519c0bcb9fa0a9428e69aa581334e52646d5b.
Both that archive and [Google's current arm64 RPM](https://dl.google.com/linux/direct/google-chrome-stable_current_aarch64.rpm)
(SHA-256 e31a4e838afc0c24fdfced53c3489c4e0e798b3e9e70235ae88cecfcf0daec18)
list `opt/google/chrome/WidevineCdm/_platform_specific/linux_arm64/libwidevinecdm.so`.
I did not install, execute or redistribute it. Check the vendor's
supported platforms and the actual service separately. Neither MFC
nor a secure video node proves a usable protected playback path.

[Firefox 162 configure](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_162_0_2_RELEASE/toolkit/moz.configure#L1033) does not select Linux
aarch64 EME by default and the [Widevine manifest](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_162_0_2_RELEASE/toolkit/content/gmp-sources/widevinecdm.json)
has Linux x86-64 entries. [Mozilla 1612995](https://bugzilla.mozilla.org/show_bug.cgi?id=1612995)
is open and includes positive downstream experiments. They do not
establish automatic provisioning on Sinopia. No working CDM verified
here for GNOME Web, Firefox or any of the four Chromium derivatives.
If required, test a supported vendor browser and licensed service
separately. Do not copy a CDM between applications or into the image.

### Maintenance order

1. **No browser build.** Repeat the matrix on every image and runtime
   change. Check one file with sound and seeking, two-minute adaptive
   playback, pause/resume and canvas before shipping. Keep the existing
   GL and GStreamer fixes where reproductions require them. Scope Web
   environment settings to demonstrated regressions and keep the BTI
   check read-only.
2. **Low cost.** Repackage RADV once per GPU update for both active
   branches. Repeat loader, renderer, process and display tests on
   each runtime and Mesa transition. A full Mesa fork adds two separate
   ABI and security tracks. A temporary gstgl patch needs a matching
   build on each distribution library update until upstream fixes it.
3. **Driver work first.** Test source changes, events, advertised sizes,
   compose, drain and plane lifetime in a small client. Then repeat
   ungoogled. Maintaining an in-tree driver patch through firmware
   changes is already necessary. Adding a local whole-browser security
   rebuild on every release before resolving those gates has little value.
4. **Highest cost.** A Firefox port combines probe and import changes
   with a separately maintained PRIME-capable FFmpeg. Carry regression
   tests for both queues and browser updates. Prefer upstream work.
   Neither a browser rebuild nor a new GPU driver alone supplies AV1
   decoding in MFC.

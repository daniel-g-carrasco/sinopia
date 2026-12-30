# Ladybird on Sinopia, 30 December 2026

**Repeat the test on the existing 6.6.165 kernel first.** Both the installed
kernel's source and the next full build already contain the Linux fix. Ladybird
also fixed the client after publishing 2026.52.1. These give us two independent
tests. Neither change adds support for the Samsung video decoder.

## Which kernel failed?

The [Leap observation](hardware.md#411-video-decoding-the-hardware-decoder-works-with-gstreamer)
includes a successful private read and a shared read refused with EPERM after
`F_SEAL_WRITE`. The README at the time of the report (29 December, 19:30 CET)
listed **6.6.50**. The update recipe (20:57) and the successful boot (22:25)
were recorded later that day.
The original Samsung tree checks every shared mapping for writability
before calling the file's mmap operation (`mm/mmap.c:2813`). That fits
the refusal. The report lacks a simultaneous `uname`, so 6.6.50 is an
inference. There is no confirmed failure on 6.6.165 in that record.

### What the kernel already does

Lorenzo Stoakes wrote the original three patches and the two-patch repair.
Isaac J. Manjarres carried the latter design to 6.6. The third patch from
6.7 would put the check in the wrong place for the later error handling.

| Change | Mainline | Linux 6.6.y | Android common, separate picks |
|---|---|---|---|
| Count shared mappings that may become writable, including across fork | [e8e17ee90eaf](https://github.com/torvalds/linux/commit/e8e17ee90eaf650c855adb0a3e5e965fd6692ff1) | [17c5d49beb](https://github.com/gregkh/linux/commit/17c5d49beb6cf9dc5b1e3e4bdde465a8683548f8) | [604d9de067](https://android.googlesource.com/kernel/common/+/604d9de067e87ce4b1a33140d82ff50a82197ac3) |
| Check both write seals in shmem and hugetlbfs | [28464bbb2ddc](https://github.com/torvalds/linux/commit/28464bbb2ddc199433383994bcb9600c8034afa1) | [87a75f68ea](https://github.com/gregkh/linux/commit/87a75f68eaba1a2edcd415e6a21acafe96487dcc) | [2425364f87](https://android.googlesource.com/kernel/common/+/2425364f87256f970e5387f51c90cc98d8d2f766) |
| Check after the file hook in [6.7](https://github.com/torvalds/linux/blob/v6.7/mm/mmap.c#L2854) | [158978945f31](https://github.com/torvalds/linux/commit/158978945f3173b8c1a88f8c5684a629736a57ac) | superseded | superseded |
| Error unwinding moves the check earlier in 6.12, regressing shared reads | [5de195060b2e](https://github.com/torvalds/linux/commit/5de195060b2e251a835f622759550e6202167641) | [bdc136e2b0](https://github.com/gregkh/linux/commit/bdc136e2b05fabcd780fe5f165d154eb779dfcb0) | via stable |
| Clear write permission early in [6.13](https://github.com/torvalds/linux/blob/v6.13/mm/mmap.c#L413) and [6.12.9](https://github.com/gregkh/linux/blob/v6.12.9/mm/mmap.c#L413) | [8ec396d05d1b](https://github.com/torvalds/linux/commit/8ec396d05d1b737c87311fb7311f753b02c2a6b1) | [2e4179698f](https://github.com/gregkh/linux/commit/2e4179698f84f9b20a392b53b1a940713c56d6f0) | [d8c216dcf6](https://android.googlesource.com/kernel/common/+/d8c216dcf64e74fc5326501d373c6abb48d90f4e) |
| Regression test | [ea0916e01d0b](https://github.com/torvalds/linux/commit/ea0916e01d0b0f2cce1369ac1494239a79827270) | [5dd481868e](https://github.com/gregkh/linux/commit/5dd481868eb1fc3c9882cf58fcefaa8605f81f11) | [4e5eb359f9](https://android.googlesource.com/kernel/common/+/4e5eb359f96d7ba855cd0b86fc495c191f2ddc2e) |

The four stable commits enter in **6.6.103**. I checked ancestry against
6.6.102, 6.6.103, 6.6.165 and the [android15-6.6 target](https://android.googlesource.com/kernel/common/+/1092b628660d0cd8e07be46d474e6a9e0fd7bc16)
in [uprev.sh](../kernel/uprev.sh). The target has both histories. On copies
of the merged AYH3 files I reversed and reapplied the stable series with
zero fuzz. One include hunk needed Android's adjacent headers as context.
All 11 files matched the inputs byte for byte. All six affected kernel
objects enabled in [full](kernel-study.md#14-full-66165-kernel-and-its-own-modules-2026-12-30)
rebuilt identically to that build. The seventh, hugetlbfs, compiled in
a separate configuration. No boot image was built here.

**No extra patch in the full preset.** Applying the backport again would
encounter an already applied diff. The build uses the merged tree under
the [variant overlay](../kernel/variant.sh). Keep that source selection
for the next full build. Do not mix the stock 6.6.50 source with this preset.

In [do_mmap](https://android.googlesource.com/kernel/common/+/1092b628660d0cd8e07be46d474e6a9e0fd7bc16/mm/mmap.c)
a read-only shared mapping under either write seal loses `VM_MAYWRITE`.
It can pass the writable-mapping check, but cannot later acquire write
access with `mprotect`. New writable shared maps still fail. Private
writes use copy-on-write. Existing writable maps can survive
`F_SEAL_FUTURE_WRITE`, while adding `F_SEAL_WRITE` requires getting rid
of them first. Size changes have separate seals. See [seal semantics](https://man7.org/linux/man-pages/man2/F_GET_SEALS.2const.html)
and the [kernel test](https://github.com/gregkh/linux/blob/v6.6.165/tools/testing/selftests/memfd/memfd_test.c#L1001).

This affects all users of sealed files. A program that used EPERM to
switch to copying may now share pages. A partial port risks unbalanced
writer counts, failures while sealing, or allowing a later write upgrade.
Retain the later checks for [implied write seals](https://github.com/gregkh/linux/commit/b3f4f82d1315f1439059a83d1c22c51a5b43d99e)
and [pinned pages](https://github.com/gregkh/linux/commit/d9e1a553552f95be9c0da732bf659293e7d0c733),
both present here. The latter improves detection for large folios and
describes residual limits. The small probe below covers neither races
nor all seal combinations.

## What failed in Ladybird

I compared [2026.52.1 at 20fa4e74](https://github.com/LadybirdBrowser/ladybird/releases/tag/2026.52.1)
with [master at 8dae1ad3](https://github.com/LadybirdBrowser/ladybird/tree/8dae1ad377b866ac4c5235e302e2914bad5ad19d).
The tag was still the latest published version at inspection.

* [FontService](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Libraries/LibWebView/FontService.cpp#L170)
  serializes the catalog, writes a [sealable memfd](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Libraries/LibCore/System.cpp#L248)
  through the descriptor and seals writing, shrinking, growing and further
  seals. [SharedFontProvider](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Libraries/LibGfx/Font/SharedFontProvider.cpp#L34)
  requests a [read-only shared map](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Libraries/LibCore/MappedFile.cpp#L78).
  On failure it logs the observed error and uses an empty catalog. No
  private retry. The alternate shm_open implementation is a build choice.
  [Content blocking](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Libraries/LibWebView/Application.cpp#L1687)
  also uses sealed data.
* Above [64 KiB](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Libraries/LibIPC/Rust/src/transport_socket.rs#L161)
  a socket message travels via a [filled and sealed file](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Libraries/LibIPC/Rust/src/socket.rs#L226).
  The [receiver](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Libraries/LibIPC/Rust/src/shared_memory.rs#L58)
  checks seals, size, filesystem and holes, then uses the same mapping
  flags. Any error becomes [a malformed payload](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Libraries/LibIPC/Rust/src/transport_socket.rs#L315)
  and [shuts down the socket](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Libraries/LibIPC/Rust/src/transport_socket.rs#L601).
  [MediaClient](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Libraries/LibMediaClient/Rust/src/client.rs#L466)
  can report the lost server when the connection is unavailable. The log
  fits this chain. It does not identify which IPC check failed, prove a
  MediaServer crash, or explain every tab failure.

[Issue 20645](https://github.com/LadybirdBrowser/ladybird/issues/20645) led to
[20693](https://github.com/LadybirdBrowser/ladybird/pull/20693) on master and
[20694](https://github.com/LadybirdBrowser/ladybird/pull/20694) on release/2026.52
on 28 December, about four hours after publication. The release fix
[01de097b](https://github.com/LadybirdBrowser/ladybird/commit/01de097b792497a11070fdfabe5df3104e87ff60)
passes `git apply --check` on the tag. I also checked the changes on
[release head 5f2f235b](https://github.com/LadybirdBrowser/ladybird/blob/5f2f235b9092f5962b2ddb2290d46fbd371f1e9e/Libraries/LibCore/MappedFile.cpp#L86).
Read-only write-sealed data uses MAP_PRIVATE from the start. Mutable data
stays shared. On master the [Rust font service](https://github.com/LadybirdBrowser/ladybird/blob/8dae1ad377b866ac4c5235e302e2914bad5ad19d/Libraries/LibGfx/Rust/src/system_fonts/service.rs#L84)
uses [AnonymousBuffer](https://github.com/LadybirdBrowser/ladybird/blob/8dae1ad377b866ac4c5235e302e2914bad5ad19d/Libraries/LibCore/Rust/src/anonymous_buffer.rs#L353)
and [IPC](https://github.com/LadybirdBrowser/ladybird/blob/8dae1ad377b866ac4c5235e302e2914bad5ad19d/Libraries/LibIPC/Rust/src/shared_memory.rs#L109)
also maps sealed payloads privately. I found no switch for this in the
released binary. To test on an older kernel use a build containing that
backport or a later verified release. Keep all seal and sandbox checks.

## Running on immutable MicroOS

I read the [download index](https://download.ladybird.org/releases.json)
and inspected the arm64 artifacts without running them. Keep the system
browser for normal use while testing this alpha.

| Form | arm64 evidence | Choice on Sinopia |
|---|---|---|
| [AppImage](https://download.ladybird.org/linux/2026.52.1/ladybird-2026.52.1-Linux-aarch64.AppImage) | 2026.52.1, 119187976 bytes. SHA-256 `6e8712d49a48769528fcfcbd40fcc5b464df0a9314f7b900b09116ef38dc70d6` matches the index. | First test. Extract once in a fresh executable directory, run AppRun as the desktop user. No FUSE mount or change to /usr. Keep versions separate and verify each update. |
| [Project Flatpak](https://flatpak.ladybird.org/ladybird.flatpakref) | [Stable aarch64 ref](https://flatpak.ladybird.org/repo/refs/heads/app/org.ladybird.Ladybird/aarch64/stable) `c51be94468be`, 2026.52.1, Freedesktop 26.08, Wayland, PulseAudio, DRI and input. The equivalent Flathub ref returned 404. | Best update path to try after graphics validation. Use the project's remote, check the installed commit and [26.08 graphics extension](browser-video-study.md#a-local-graphics-extension) inside the app. No video6 grant in this commit. |
| [Native packages](https://ladybird.org/download/) | Project lists Ubuntu 24.04, 26.04, 26.10, Fedora 44/45 and Arch Linux ARM. [Factory query](https://api.opensuse.org/public/source/openSUSE:Factory/ladybird) returned unknown_package for this name. | No verified MicroOS package. For a sustained local port build a matching RPM in isolation and include it in a test snapshot. A Fedora repository would introduce a second distribution's dependencies. |

* I used `unsquashfs` and `readelf` on the AppImage. It contains Qt
  6.11.3, the Wayland platform and shell plugins, libpulse and a Vulkan
  loader. The inspected executables, libraries and platform plugins need
  host symbols up to GLIBC_2.38 and GLIBCXX_3.4.32. Check the arm64
  loader, libgcc, libstdc++, Wayland client, DRM, EGL/GLX/OpenGL,
  X11/X11-xcb/xcb, PipeWire, zlib and libgpg-error. For a [source build](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Documentation/BuildInstructionsLadybird.md#L3)
  use Qt 6.10 or later with Wayland, C++23, Rust, CMake 3.30+, Ninja
  and the listed development packages. Never mix in the laptop's x86 build.
* Use the unlocked GNOME Wayland session, user bus and PipeWire with
  PulseAudio compatibility. Keep [our ICD](../gpu/install.sh) and the
  [per-device GL rules](../gpu/10-xclipse.conf). Zink serves GL on
  amdgpu. The display-only card uses kms_swrast. The [Compositor](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Libraries/LibPlatformFeatures/Build.h#L18)
  can use Vulkan directly. Check `about:support` for the chosen GPU,
  painting, YCbCr import, FFmpeg and reasons for disabled features.
  Loading RADV alone cannot establish acceleration. The other browser trials
  found lower CPU use with the Flatpak extension. Ladybird still needs
  its own test.
* The saved uprev and full configurations have seccomp filters enabled
  and Landlock off. [LibSandbox](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Libraries/LibSandbox/Sandbox.cpp#L1013)
  uses a file broker when the Landlock ABI probe fails. Keep no-new-privileges,
  the broker and seccomp. Check driver manifests, their library targets,
  [GPU paths](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Libraries/LibSandbox/GpuDriverPaths.cpp#L126)
  and the [certificate store](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Services/RequestServer/SandboxLinux.cpp#L79)
  if helpers fail. Flatpak adds another filesystem and device boundary.
* The [font scan](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Libraries/LibGfx/Font/PathFontProvider.cpp#L78)
  takes .ttf, .ttc (including individual faces), .otf and .woff from
  [font directories](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Libraries/LibGfx/Font/FontDatabase.cpp#L123)
  supplied by Fontconfig when enabled. [Web fonts](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Libraries/LibWeb/CSS/FontLoading.cpp#L38)
  also support WOFF2. Verify the [image's DejaVu, Noto and emoji fonts](../image/packages)
  and a downloaded font separately. Seeing text can mean fallback to
  the AppImage's own fonts.

## Decoding and the MFC port

The [MediaServer registry](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Services/MediaServer/Rust/src/decoder_registrations.rs#L32)
handles raw and alpha video, then delegates to VideoDecoderServer before
trying local software decoders. In both the [release](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Libraries/LibMediaCodecs/Rust/src/decoder_registrations.rs#L68)
and [master](https://github.com/LadybirdBrowser/ladybird/blob/8dae1ad377b866ac4c5235e302e2914bad5ad19d/Libraries/LibMediaCodecs/Rust/src/decoder_registrations.rs#L68)
the Linux hardware registrations are VA-API then Vulkan Video. The
software registrations are bundled then system FFmpeg. These are
candidate orders. Actual selection depends on the stream, the [probe and
feature decisions](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Libraries/LibWebView/PlatformFeatureDecisions.cpp#L159)
and successful decoder creation.

* The AppImage's `libavcodec-ladybird.so.63.24.100` configuration enables
  VP8, VP9, libdav1d, AV1, Theora and audio including Opus. It enables
  Vulkan and VA-API for VP9 and AV1. I found no H.264, HEVC, AAC or V4L2
  decoder in that allowlist. Check AAC separately for the MP4 test clips.
  [SystemFFmpeg](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Libraries/LibMediaCodecs/FFmpeg/SystemFFmpeg.cpp#L71)
  probes [libavcodec 63 down to 60](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Libraries/LibMediaCodecs/FFmpeg/FFmpegFunctions.h#L23)
  for a compatible library adding a decoder. `LADYBIRD_SYSTEM_FFMPEG_LIBAVCODEC`
  selects a specific library, still subject to ABI checks. Check the
  library loaded in the helper. In Flatpak the runtime supplies it.
* [VA-API](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Libraries/LibMediaCodecs/Rust/src/ffmpeg/ffmpeg_vaapi_video_decoder.rs#L19)
  and [Vulkan Video](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Libraries/LibMediaCodecs/Rust/src/ffmpeg/ffmpeg_vulkan_video_decoder.rs#L20)
  take VP9 and AV1 from the bundle, H.264 and HEVC from the system. The
  [hardware lookup](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Libraries/LibMediaCodecs/FFmpeg/FFmpegHardwareHelpers.cpp#L16)
  asks for `vp9`, `av1`, `h264` or `hevc` and a matching device context.
  This requires a VA driver for the selected render node or a [decode
  queue and supported profiles](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Services/SystemProbe/VulkanVideoDescription.cpp#L74).
  MFC is a separate stateful V4L2 device. Neither interface has been
  shown to expose it here. It has no AV1 decoder.
* The [software shim](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Libraries/LibMediaCodecs/FFmpeg/FFmpegDecoderShim.cpp#L201)
  uses [FFmpeg's default by codec ID](https://github.com/FFmpeg/FFmpeg/blob/n9.1/libavcodec/allcodecs.c#L972).
  A specially ordered library could return a wrapper. That still leaves
  device access and pixel formats unresolved. No V4L2 selection in either
  tree. `--force-video-decoder-server` only moves software work.
  Neither switching libraries nor tuning GStreamer selects MFC here.

### Proposed work after the driver tests

Budget **5–8 focused sessions** for a CPU-readable prototype with fallback,
assuming working wrappers and excluding driver fixes. This is an estimate.

1. **One session.** Use the [stateful checks](browser-video-study.md#2-ffmpeg-decoding-to-memory-is-insufficient)
   from the browser-hw work. Verify `h264_v4l2m2m`, `hevc_v4l2m2m` and
   `vp9_v4l2m2m` individually in the chosen arm64 library. Restricted
   Tumbleweed builds may only offer VP9 of these three. Test fixed-size
   VP9 first. Check known coded dimensions or SOURCE_CHANGE, compose
   crop, poll, drain, seek and a resolution change. [FFmpeg 9.1](https://github.com/FFmpeg/FFmpeg/blob/n9.1/libavcodec/v4l2_m2m_dec.c#L260)
   attaches the MP4-to-Annex-B filters for H.264 and HEVC.
2. **Two to three sessions.** Add a Linux registration in VideoDecoderServer
   with explicit by-name lookup in a compatible library, including for VP9.
   Carry dimensions, codec initialization data and timestamps. Advertise
   only tested profiles. [FFmpeg scans /dev](https://github.com/FFmpeg/FFmpeg/blob/n9.1/libavcodec/v4l2_m2m.c#L298)
   and reopens candidates read/write. Prefer a brokered, verified non-secure
   decoder descriptor and an adapter that accepts it. The [video helper](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Services/VideoDecoderServer/SandboxLinux.cpp#L14)
   knows GPU paths and its [GPU ioctl policy](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Libraries/LibSandbox/Seccomp.cpp#L2894)
   lacks V4L2 type V. Limit required decoder operations to the isolated
   helper. Leave [MediaServer](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Services/MediaServer/SandboxLinux.cpp#L28)
   and page processes unchanged. Fall back on missing device or failed
   setup, without granting access to all video nodes.
3. **Two to four sessions.** Start with [mapped AVFrame planes](https://github.com/FFmpeg/FFmpeg/blob/n9.1/libavcodec/v4l2_buffers.c#L326).
   NM12 is NV12 in two buffers. The [pixel format switch](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Libraries/LibMediaCodecs/FFmpeg/FFmpegDecoderShim.cpp#L297)
   and [Rust copy](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Libraries/LibMediaCodecs/Rust/src/ffmpeg/ffmpeg_video_decoder.rs#L401)
   lack NV12. Deinterleave UV to I420 in the existing frame pool or
   negotiate a verified planar output. Preserve strides, crop, range,
   PTS and buffer lifetime. Test exhaustion, restart at a keyframe on
   failure, software fallback, sound sync and sustained CPU cost.
4. **Another 3–6 sessions at least** for dma-buf export and Vulkan import.
   Preserve both objects, indices, offsets, pitches, modifiers, sync and
   decoder ownership until presentation ends. The [surface transport](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Libraries/LibMediaCodecs/FFmpeg/FFmpegHardwareDecoderSession.cpp#L249)
   carries object indices but the [VA export path](https://github.com/LadybirdBrowser/ladybird/blob/2026.52.1/Libraries/LibMediaCodecs/VAAPI/VAAPIDisplay.cpp#L267)
   rejects multiple objects. A VA translation driver would also have to
   bridge that gap. Establish the benefit of the copy path first.

## Test order for the coordinator

1. **Today**, in Sinopia as the session user, record `uname -r` with
   `python3 -I -B tools/memfd-seals.py` from the staged checkout.
   The [probe](../tools/memfd-seals.py) checks private reading and
   denial of shared writing first. Expect `permesso` (0) on 6.6.165.
   `rifiutato` (1) means EPERM on the shared read. Exit 2 means the
   setup or a control failed. If unexpected, check the actual boot build,
   policy denials and the syscall that failed before proposing kernel work.
2. Use the verified arm64 AppImage in a new directory, extracted with
   `--appimage-extract`. As the desktop user set `app=$PWD/squashfs-root/AppRun`
   there. Launch `QT_QPA_PLATFORM=wayland "$app" --temporary-profile about:support`.
   Inspect the feature report, installed fonts, settings, a long local page
   and the same Wikipedia page. Record the first helper error. Close all
   test helpers before changing builds. Repeat with the release backport
   on the same kernel, especially if step 1 returned 1. Compare
   `--force-cpu-painting` separately for a rendering crash.
3. Confirm the booted MFC patches and disabled secure nodes as in
   [tablet checks](browser-video-study.md#checks-on-the-tablet). Stop
   before probing video if uncertain. No module reload. Stage the
   [bench and clips](browser-video-study.md#local-playback-protocol)
   again after reboot. Use the real volatile film directory. For example,
   in the same shell with the confirmed VP9 file present, run

   ```sh
   app=$PWD/squashfs-root/AppRun
   cd /run/video || exit
   SINOPIA_MATRIX=ladybird SINOPIA_BENCH_ENV=QT_QPA_PLATFORM=wayland \
       SINOPIA_FILMS=/run/films-matrix ./web-video-bench 12 'f=vp9-1080.webm' \
       "$app" --temporary-profile --enable-autoplay
   ```

   Repeat twice, then compare `--disable-features=vaapi_video,vulkan_video`.
   Try H.264 and HEVC at 720p, then 1080p and higher if smooth. Use
   video-only controls if AAC fails, AV1 as a software control, then
   canvas, audible playback, pause, seek and stream changes. Record
   selected decoder, shown/lost deltas, report span, CPU and the actual
   owner of video6 together. A single open or a GPU-painted window is
   insufficient. Stop on repeated exits, hangs or unconfirmed cleanup.
4. **After the next full boot**, with the coordinator's normal boot checks
   complete and the operator present, repeat 1–3 with the very same binaries.
   Verify the matching build ID as well as the release. Check a second
   browser and desktop sharing for regressions. If the probe passes and
   IPC still fails, isolate the first failing helper and payload validation
   step before changing fonts, codecs or policy. No flash is needed solely
   for this investigation.

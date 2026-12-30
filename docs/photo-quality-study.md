# Better low-light photographs on Sinopia

**Rear camera study R01 · 30 December 2026 · Galaxy Tab S10 FE 5G (SM-X526B), Exynos 1580 · native Linux, GNOME 51, Samsung 6.6 kernel**

**Recommendation for the photographer.** Keep the full-size original. First compare a properly metered Samsung still with a gently denoised version of the *same* image in darktable. For a stationary scene, brace the tablet and try a longer exposure before adding software. For a moving subject, protect the shutter speed. The next investment depends on whether the provider will actually deliver calibrated raw frames. If it will, offer an editable DNG and develop burst fusion on those samples. Otherwise merge a short series of YUV frames, keeping the sharpest usable single frame wherever motion defeats alignment.

The quickest experiment needs no new capture at all. On the device holding the existing private PNG, compare the unmodified file with mild chroma reduction and, if available, darktable 5.8's RGB neural restore. Inspect fine text and fabric at 100% and the whole picture at equal display size. A cleaner wall with smeared lettering is a poor trade. This tests what can be recovered *after* Samsung's processing. It cannot judge the best possible capture.

**Reading the options.** The camera hardware abstraction layer (HAL) hands out images after the vendor's image signal processor (ISP) has done much of the work, unless the device offers a raw stream. In I420, each 2 × 2 group keeps four brightness samples and just one sample of each colour difference. In a Bayer raw frame each sensor site measures one colour. Demosaicing reconstructs the other colours. A DNG can preserve the original measurements and the calibration needed to interpret them. A burst can collect additional light across several exposures. A single-image filter can only estimate which variation belongs to the subject.

## Evidence and limits

**Observed in the project.** Source references below use the committed camera tree at `6876ee2` and the separate tablet log. The study involved source and document inspection only. No access to the tablet, photographs, private logs or new benchmarks. All upstream links and release or commit observations below were checked on 30 December 2026. A package for another Linux distribution demonstrates a port. Installation on MicroOS is a separate check. No entry implies measured performance on this SoC.

| Evidence | What it establishes |
|---|---|
| Camera tablet log, R04 addendum, 30 December 2026 (lines 202–241) | Rear ID 0 delivered one 4128 × 3096 I420 image, 19,170,432 bytes, in a roughly 60 s cold trial including service work. The observer saw correct orientation, acceptable colours and conspicuous noise in a dim room. Earlier black frames had a covered lens. The reported mean 49.624 and variance 2096.939 describe one scene. Spatial variation includes the subject and cannot measure temporal noise. |
| `camera/camera-frame.h`, lines 241–278, 313–318, 361–377, 418–432, 449–462 | One preview template, AE on, flash off, one CPU-readable standard-range YUV stream, one request, wait and close. The stream data space is read but does not follow the pixels into `frame.info`. That file carries facing, orientation and dimensions. No documented period for exposure, focus or white balance to settle. |
| `camera/android-camera-png.py`, lines 58–76 | I420 goes through GStreamer colour conversion to RGB and PNG with orientation handling. Colour matrix and range are not explicitly carried through. A PNG preserves the resulting RGB values, including any earlier processing errors. |
| Camera C2 reports, 30 December 2026, R15 (lines 104–119) and R16 (lines 90–113) | The VM advertised ordinary full-size YUV and BLOB. A sensor mode in the device tree uses RAW10 at 30 fps. Neither a public RAW stream nor 30 delivered stills per second follows. There is also a calibration conversion issue to investigate. Its effect on this image is unknown. |
| `docs/camera-trials.md`, lines 92–109, 141–153 | The gyro queue supplies **no samples**. A direct callback may return ID 0 and an empty handle. Matching works today because only one buffer is outstanding. A returned unused buffer is not a photograph. Worker exit and actual sensor power-down must still be checked. |

**Inference.** The one-frame trial cannot distinguish underexposure, high sensor gain, an unsettled first request, sharpening of grain, conversion errors or a limit of the sensor. Verify range, transfer, matrix (including 601 versus 709), stride, chroma order and crop with a grey ramp and colour patches before tuning a filter. A wrong range can reveal or crush shadow grain. Check the original luma alongside the rendered PNG. Never replace a measured noise estimate with the variance of a room.

## What the Samsung service can do

**Source facts.** The existing guest runs Samsung's proprietary ARM64 Android 15 camera stack from the stock firmware (AYH3) with AIDL `ICameraProvider/internal/0`, Binder, the vendor allocator and mapper, and Samsung's imaging hardware. The capture client is C with Android support libraries inside confinement. Implementation language, internal ISP algorithms, separate HAL release history and redistribution rights for the blobs are not published in the interface. The [AOSP provider interface](https://android.googlesource.com/platform/hardware/interfaces/+/refs/heads/main/camera/provider/aidl/android/hardware/camera/provider/ICameraProvider.aidl#88) is Apache-2.0. That licence covers the interface source. The existing still-template, JPEG and front-camera work belongs to the capture maintainer. Use its results as the baseline.

| Question | Documented controls and proposed check |
|---|---|
| Does a still improve the picture? | Compare the [default templates and capture intent](https://developer.android.com/media/camera/camera2/capture-sessions-requests) and actual results. Allow AE, AWB and AF (if present) to converge first. Compare preview YUV, still YUV and the ongoing still JPEG experiment under the same light. A [BLOB/JFIF stream](https://android.googlesource.com/platform/hardware/interfaces/+/refs/heads/main/camera/device/aidl/android/hardware/camera/device/Stream.aidl#159) needs the correct buffer size. JPEG quality controls compression. No template or quality value promises stacking. Save a good provider JPEG directly, with orientation applied exactly once. |
| Can we choose a better noise/detail trade? | Intersect [characteristics](https://developer.android.com/reference/android/hardware/camera2/CameraCharacteristics), available request keys and [request values](https://developer.android.com/reference/android/hardware/camera2/CaptureRequest). Compare defaults against `NOISE_REDUCTION_MODE_HIGH_QUALITY`, then vary `EDGE_MODE` independently, including OFF or FAST if offered. FAST has a throughput constraint, HIGH_QUALITY may cost frames and may look the same. MINIMAL has a different purpose, particularly for raw. Read back the [results](https://developer.android.com/reference/android/hardware/camera2/CaptureResult) and inspect edges. See the [metadata definitions](https://android.googlesource.com/platform/system/media/+/refs/heads/main/camera/docs/metadata_definitions.xml), edge and noiseReduction sections. |
| Is there a night switch? | If advertised, test `CONTROL_MODE_USE_SCENE_MODE` with `CONTROL_SCENE_MODE_NIGHT` separately. Scene mode can take over automatic controls. [Low-light boost AE](https://developer.android.com/media/camera/camera2/low-light-boost) targets live visibility. [OEM night extensions](https://source.android.com/docs/core/camera/camerax-vendor-extensions) can require framework orchestration and a vendor processing library outside this service. The provider's `getVendorTags` gives sections, IDs, names and types. It provides no validated value ranges or capture recipe. No working Samsung multi-frame tag has been established here. Only use a documented combination with a known contract. |
| Would collecting more light work better? | From the [sensor and control keys](https://developer.android.com/reference/android/hardware/camera2/CaptureRequest), try a supported stable exposure with lower gain and a longer integration on a support, or controlled continuous light. Preserve highlights and match brightness. For people, test a shorter exposure and more light. AE compensation alone does not select shutter time. Check actual time, ISO, focus and motion. No assumption of OIS, functional gyro assistance, variable aperture or manual control. |

**Decision.** If the ordinary still already wins at matched detail and size, make it the default and leave expensive modes optional. If a JPEG merely encodes the same noise, further JPEG quality changes cannot recover missing photons. In a static scene, compare one longer exposure against the burst at the same total integration. Repeated readout can favour the longer shot. A hand-held exposure may blur long before it collects enough light.

## The RAW decision

**Required at the boundary.** Check [RAW capability and stream configurations](https://developer.android.com/reference/android/hardware/camera2/CameraCharacteristics) and [combination support](https://android.googlesource.com/platform/hardware/interfaces/+/refs/heads/main/camera/device/aidl/android/hardware/camera/device/ICameraDevice.aidl#123) before designing a writer. Prefer `RAW_SENSOR` in a 16-bit container. Inspect the CFA and actual precision. Only unpack [RAW10 or RAW12](https://developer.android.com/reference/android/graphics/ImageFormat) when publicly exposed, readable and accompanied by adequate metadata. Packed rows have their own layout. A private or opaque stream and Bayer inside the sensor driver are insufficient. No DNG wrapper can restore Bayer samples from I420.

**Proposed acceptance contract for one real DNG.** Use Android's [DngCreator](https://developer.android.com/reference/android/hardware/camera2/DngCreator) and [Apache-2.0 C++ JNI writer](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/core/jni/android_hardware_camera2_DngCreator.cpp) as the reference for mapping the Java API to metadata (crop/CFA around lines 793–998, levels near 1423, colour and shading around 1728–1948). The guest does not provide the full Java camera framework. Do not start it just for this writer.

1. Match the shutter and full result to the **same** buffer. Preserve pixel array, pre-correction active rectangle, default crop, CFA order and origin, bit depth, row layout, sensor orientation and physical camera identity. Do not rotate a Bayer plane like RGB or shift it by an odd pixel without updating the CFA.
2. Use per-frame dynamic black levels and white level when valid, otherwise the correct static black pattern and white level. Carry exposure, ISO, focal length, aperture, neutral colour point, noise profile and green split where valid. Do not derive white balance by blindly inverting AWB gains.
3. Preserve the reference illuminant, colour transform, calibration transform and forward matrix with their correct directions and rational values. Carry the corresponding second set when supplied. Check for invalid placeholders using a neutral target and patches under daylight and warm light.
4. Check `SENSOR_INFO_LENS_SHADING_APPLIED` and request the result shading map where available. A map can describe **remaining** correction even when the flag is true. Represent the residual once, for example as a validated gain-map opcode. Record distortion and hot-pixel treatment where applicable. Check grey corners against the centre. See the [AOSP lens shading definition](https://android.googlesource.com/platform/system/media/+/refs/heads/main/camera/docs/metadata_definitions.xml#12076).
5. Reopen in two independent readers, compare decoded samples to the source before rendering, then check black clipping, highlights, neutral balance, crop, corners and orientation in both. A file that opens with a colour cast or incorrect shadows fails. Keep the unmodified original alongside derived work.

**Writer choice.** [libdng](https://gitlab.com/megapixels-org/libdng), 0.2.2 (2025-11-11), MIT, C and libtiff, CPU, [Alpine aarch64](https://pkgs.alpinelinux.org/package/edge/community/aarch64/libdng), targets DNG 1.4. Its [public header](https://gitlab.com/megapixels-org/libdng/-/blob/0.2.2/include/libdng.h) covers neutral and colour matrices. I found no general setters for a full black-level pattern and gain-map opcodes. Compare it with the actual metadata first. Extend one writer if needed or replace it if the missing fields are fundamental. Never silently flatten four unequal black levels or ship two writers.

## Software a photographer can use

These are upstream release snapshots or the last commits found for unversioned projects. Dependencies are the principal ones relevant to this decision. An ARM package link records architecture support separately from the upstream version. The last column gives my assessment for Sinopia.

| Project and licence | Implementation, Linux aarch64 and acceleration | Use here |
|---|---|---|
| [darktable 5.8.0](https://www.darktable.org/2026/12/darktable-5.8.0-released/), 2026-12-21, GPL-3.0-or-later | C/C++, GTK3, RawSpeed, Exiv2, Little CMS, CPU/OpenMP, optional OpenCL. Upstream Linux aarch64 AppImage. Neural restore is build-dependent. | First choice for one DNG. Start with a correctly exposed raw, neutral white balance, restrained chroma and luminance treatment, tone mapping and final-size sharpening. Save a reusable style after testing multiple light levels. |
| [RawTherapee 5.13](https://github.com/RawTherapee/RawTherapee/releases/tag/5.13), 2026-07-26, GPLv3 | C++, gtkmm, LCMS, FFTW, CPU/OpenMP, [arm64](https://packages.debian.org/sid/arm64/rawtherapee). | Independent visual check of demosaic, colour and shadow detail. Compare the same DNG with matched tone curves. No need for a second default editor. |
| [LibRaw 0.22.3](https://github.com/LibRaw/LibRaw/releases/tag/0.22.3), 2026-10-26, LGPL-2.1 or CDDL-1.0 | C++, optional JPEG and LCMS, CPU, [arm64 tools](https://packages.debian.org/sid/arm64/libraw-bin). | Inspect decoded raw values independently of RawSpeed. A decoder alone supplies neither calibration nor a DNG writer. |
| [dcraw 9.28](https://dechifro.org/dcraw/dcraw.c), 2018-06-01 | ANSI C, optional JPEG, Jasper and LCMS, CPU, [arm64](https://packages.debian.org/sid/arm64/dcraw). Custom terms include a GPL-2.0-or-later distribution option and special conditions for marked Foveon functions. | Historical diagnostic reader. Little reason to take on a second embedded raw decoder. |
| [vkdt 2.0.0](https://github.com/hanatos/vkdt/releases/tag/2.0.0), 2026-12-05, [BSD-2-Clause with GPLv3 and other exceptions](https://github.com/hanatos/vkdt/blob/2.0.0/readme.md) | C/GLSL, Vulkan, glslang, RawSpeed or rawler, JPEG, GLFW for GUI. No verified aarch64 Linux binary here. Check shader features including float atomic add and memory limits. | Attractive GPU raw developer if the GPU path proves stable. Validate colour and unsupported nodes before comparing speed. |
| [G’MIC 4.1.1](https://github.com/GreycLab/gmic/releases/tag/v.4.1.1), 2026-12-04, [CLI source](https://github.com/GreycLab/gmic/blob/v.4.1.1/src/gmic_cli.cpp) CeCILL-C or CeCILL 2.1 | C++/CImg, CPU, optional OpenMP and image codecs, [arm64](https://packages.debian.org/sid/arm64/gmic). Check separate plugin terms if embedding. | [Patch-based denoising](https://gmic.eu/reference/denoise.html) on one rendered PNG or TIFF. Useful reference against both plastic textures and coloured speckle. |
| [OpenCV 5.1.0](https://github.com/opencv/opencv/releases/tag/5.1.0), 2026-11-06, Apache-2.0 | C++/CMake, core, imgproc, video and photo, CPU SIMD, optional OpenCL, [arm64 photo package](https://packages.debian.org/sid/arm64/libopencv-photo-dev). | Useful if a host-side burst worker is needed. [Documented non-local means variants](https://github.com/opencv/opencv/blob/5.1.0/modules/photo/include/opencv2/photo.hpp#L225) include single and multi-image filters. Verify the installed API. The colour filter expects images in its own layout. It cannot register moving I420 planes for us. |

**Two features change the cost of the darktable option.** [Raw denoise](https://docs.darktable.org/usermanual/development/en/module-reference/processing-modules/raw-denoise/) works early on mosaic data. [Profiled denoise](https://docs.darktable.org/usermanual/development/en/module-reference/processing-modules/denoise-profiled/) uses a noise model with wavelet or non-local methods. I found no `X526` or `Tab S10` match in the [5.8 noise database](https://github.com/darktable-org/darktable/blob/release-5.8.0/data/noiseprofiles.json). Check the actual DNG make/model match before trusting an automatic profile. If necessary build one from flat fields at several signal levels and gains. Also try [Create HDR](https://docs.darktable.org/usermanual/development/en/module-reference/utility-modules/lighttable/selected-image/) with three bracketed raw exposures of a static scene, for example −2, 0, +2 EV within measured limits. The [5.8 alignment code](https://github.com/darktable-org/darktable/blob/release-5.8.0/src/common/hdr_alignment.cc) supports alignment. The result is a derived DNG. Test highlights and ghosting separately. Bracketing for range answers a different question from averaging equal exposures for noise.

### Single-frame neural options with identified weights

[darktable's 5.8 neural restore source](https://github.com/darktable-org/darktable/blob/release-5.8.0/src/libs/neural_restore.c#L19) describes an optional `USE_AI` module. Rendered denoise produces TIFF, raw denoise produces a derived DNG. Keep the camera original. Check the actual build and model availability before offering either control. The [darktable-ai 5.8.0 release](https://github.com/darktable-org/darktable-ai/releases/tag/release-5.8.0) (2026-12-21, GPLv3) provides ONNX model packages. Its [Python 3.11–3.12 and uv tools](https://github.com/darktable-org/darktable-ai/tree/release-5.8.0) are for export and packaging. Use prebuilt models for testing. Model files are architecture independent. Host runtime and operator support decide whether they work.

| Model card in that release | Model licence as reported by the card | Input and decision |
|---|---|---|
| [NAFNet SIDD width 32](https://github.com/darktable-org/darktable-ai/blob/release-5.8.0/models/denoise-nafnet/README.md) | MIT | One rendered smartphone RGB image, FP32 768 × 768 tiles in [0,1]. First neural comparison on the current PNG. Smartphone training makes it plausible, with no validation yet for this ISP. |
| [NIND UNet](https://github.com/darktable-org/darktable-ai/blob/release-5.8.0/models/denoise-nind/README.md) | GPL-3.0 | One normalised RGB image, 768 × 768 tiles. Alternative trained on real noisy photographs. Compare at the same brightness and check small textures. |
| [RawNIND UtNet2](https://github.com/darktable-org/darktable-ai/blob/release-5.8.0/models/rawdenoise-nind/README.md) | GPL-3.0 | Four packed Bayer channels to camera RGB with joint demosaic, or a separate linear Rec.2020 model. Requires gain matching and the appropriate colour transform. Never feed an ordinary gamma-encoded PNG into the linear model. |
| [Okeinla 1.0](https://github.com/darktable-org/darktable-ai/blob/release-5.8.0/models/rawdenoise-okeinla/README.md) | GPL-3.0-only with MIT notices for NAFNet components | Packed normalised Bayer 512 × 512 to 1024 × 1024 camera RGB, no input white balance. Open weights. The card documents a training provenance limitation. A second raw comparison if needed. |

These are the model authors' or packagers' declarations. Preserve the exact checkpoint, notices and corresponding licence for any distribution. The runtime licence alone says nothing about weights. For discovery, let the editor manage its models instead of bundling them with the camera.

[ONNX Runtime 1.32.0](https://github.com/microsoft/onnxruntime/releases/tag/v1.32.0) (2026-11-13, MIT, C++, Linux aarch64 CPU binaries) is the baseline. CUDA packages do not accelerate Xclipse. [ncnn 20261020](https://github.com/Tencent/ncnn/releases/tag/20261020) (BSD-3-Clause, C++/CMake, [Linux ARM toolchains](https://github.com/Tencent/ncnn/blob/master/docs/how-to-build/how-to-build.md), NEON CPU, optional Vulkan and shader compilation with glslang) is a possible **replacement inference backend** only if local automatic processing proves necessary. No denoising weights come from that choice. Verify conversion, operators, padding, precision, gain, seams and output against ONNX on the same crops. Do not maintain two production inference paths.

## What a burst can add

**Published result.** Google's [HDR+ paper](https://research.google/pubs/burst-photography-for-high-dynamic-range-and-low-light-imaging-on-mobile-cameras/) describes equal short Bayer exposures protecting highlights, tile alignment, robust merging and finishing. The paper reports around four seconds for a 12 MP result on its contemporary hardware. [Night Sight](https://research.google/blog/night-sight-seeing-in-the-dark-on-pixel-phones/) also adapts exposure and frame count to motion. Neither number nor image quality transfers automatically to this tablet.

**The actual Google app.** The [Pixel Camera store listing](https://play.google.com/store/apps/details?id=com.google.android.GoogleCamera) checked here shows an update on 2026-12-09 and requires a supported Pixel with Android 17 or newer for the latest version. Proprietary Android app, source language and full dependencies unpublished, no native aarch64 Linux build or supported Xclipse backend. Camera2 runs through Android framework services, permission handling and device-specific processing. The listing gives no generic minimum Camera2 hardware level that would qualify this tablet. Even FULL or LEVEL_3 and working RAW would not supply that environment. Unofficial APKs add unknown dependencies and distribution terms. Exclude this route. Use published algorithms as references.

| Source and maturity | Language, licence, dependencies and ARM evidence | Pixels, evidence and fit |
|---|---|---|
| [hdr-plus](https://github.com/timothybrooks/hdr-plus/tree/ef4dd2ca53), commit `ef4dd2ca53`, 2026-01-13, MIT | [C++20 and CMake](https://github.com/timothybrooks/hdr-plus/blob/ef4dd2ca53/CMakeLists.txt), Halide, LibRaw, TIFF/TIFFXX, JPEG, PNG, zlib. [Halide 22.1.0](https://github.com/halide/Halide/releases/tag/v22.1.0), 2026-10-31, MIT core, C++/LLVM, [ARM64 Linux target](https://halide-lang.org/). CPU parallel/vector schedules. No verified tablet build or ready Vulkan schedule. | Raw burst. Separate alignment/merge and finishing targets make this the first implementation to evaluate on four calibrated frames. Check the [input reader](https://github.com/timothybrooks/hdr-plus/blob/ef4dd2ca53/src/InputSource.cpp), CFA assumptions, edges and black levels on this DNG. Prefer the merge alone with existing colour development. The examples establish feasibility. Pixel parity is unproven. |
| [hdrplus-python](https://github.com/amonod/hdrplus-python/tree/98ebf17241), commit `98ebf17241`, 2022-06-27, AGPL-3.0 | Python 3.7, NumPy, SciPy, Numba/TBB, torch 1.8.1, OpenCV 4.1.2, rawpy 0.16 in the [pinned environment](https://github.com/amonod/hdrplus-python/blob/98ebf17241/hdrplus.yml). CPU reference. Exact aarch64 environment unverified. | DNG burst with reference-frame information. [IPOL paper and demo](https://www.ipol.im/pub/art/2021/336/) provide inspectable examples. Authors describe simplified finishing. Use offline on public samples only as an algorithm comparison. |
| [Burst Denoising with Kernel Prediction Networks](https://github.com/google/burst-denoising/tree/7ff07e0095), commit `7ff07e0095`, 2018-01-17, archived, Apache-2.0 code | Python, legacy TensorFlow 1/contrib, SciPy, NumPy, Matplotlib, synthetic training with Open Images. No verified current Linux ARM stack, Xclipse path or deployable licensed checkpoint in this repository. | [Training script](https://github.com/google/burst-denoising/blob/7ff07e0095/kpn_train.py) defaults to eight frames and colour off. Research evidence for learning to merge. Requires training and sensor-domain validation before use on real Bayer or processed images. |
| [Open Camera 1.57.1](https://opencamera.sourceforge.io/history.html), 2026-12-16, GPL-3.0-or-later | Android Java, Camera2 and Bitmap APIs. Android image processing, no native Linux aarch64 application. A port would require replacing platform APIs. | [ImageSaver](https://sourceforge.net/p/opencamera/code/ci/master/tree/app/src/main/java/net/sourceforge/opencamera/ImageSaver.java?format=raw), around lines 1398–1449, processes decoded JPEG bitmaps for averaging. [Help](https://opencamera.sourceforge.io/help.html) describes stronger low-light treatment including binning. Relevant for a processed-image burst. Check resolution loss. Avoid an intermediate JPEG in our worker. |

**Two concrete limits of the Halide example.** The [merge schedule](https://github.com/timothybrooks/hdr-plus/blob/ef4dd2ca53/src/merge.cpp#L98) uses parallel and vector operations. The [burst loader](https://github.com/timothybrooks/hdr-plus/blob/ef4dd2ca53/src/Burst.cpp#L3) builds a whole additional 16-bit stack from open raw inputs. The [DNG converter](https://github.com/timothybrooks/hdr-plus/blob/ef4dd2ca53/src/LibRaw2DngConverter.cpp#L38) writes `hdr-plus` as make and model and fixes the first illuminant to D65. That would lose camera identification for automatic profiles and can misrepresent calibration. Benchmark its merge separately, feed the result to the same validated writer as a clearly identified derivative and recompute or omit invalid per-shot noise metadata.

### Linux camera projects and the desktop boundary

| Project | Verified implementation | Consequence for Sinopia |
|---|---|---|
| [Megapixels 2.1.0](https://gitlab.com/megapixels-org/Megapixels), 2026-02-17, [Alpine aarch64, GPL-3.0-only](https://pkgs.alpinelinux.org/package/edge/community/aarch64/megapixels) | C, GTK4, epoxy/OpenGL preview debayer, libfeedback, libmegapixels and libdng. The [README](https://gitlab.com/megapixels-org/Megapixels/-/blob/master/README.md) describes five DNGs passed to an external processing script. The described simple script keeps the first. | Good separation of capture from development. Taking five frames does not establish that five contribute to a JPEG. Its camera backend expects a different interface. |
| [libmegapixels 0.2.3](https://gitlab.com/megapixels-org/libmegapixels), 2025-11-10, [Alpine aarch64, GPL-3.0-or-later](https://pkgs.alpinelinux.org/package/edge/community/aarch64/libmegapixels) | C, libconfig, Linux media controller and V4L2, CPU control of hardware. | Direct Linux sensor control needs a working media graph, sensor controls and tuning. A Samsung Android provider is not that graph. |
| [postprocessd 0.3.0](https://gitlab.com/megapixels-org/postprocessd), commit `7cc9a039`, 2025-08-01, GPLv3, [Alpine aarch64 lists GPL-3.0-only](https://pkgs.alpinelinux.org/package/edge/community/aarch64/postprocessd) | [C and C++](https://gitlab.com/megapixels-org/postprocessd/-/blob/master/meson.build), LibRaw, TIFF, JPEG, EXIF, Lensfun, libdng, OpenCV 4, CPU. [Single conversion and work-in-progress burst](https://gitlab.com/megapixels-org/postprocessd/-/blob/master/README.md). | [DNG decoding](https://gitlab.com/megapixels-org/postprocessd/-/blob/master/postprocess.c) precedes [ECC homography and averaging](https://gitlab.com/megapixels-org/postprocessd/-/blob/master/stackercpp.cpp). The stacker takes 8-bit three-channel pixels and accumulates in three doubles per pixel. One global warp cannot follow people at different depths. Candidate offline comparator only. |
| [libcamera 0.8.0](https://gitlab.freedesktop.org/camera/libcamera/-/tags/v0.8.0), 2026-11-01, core LGPL-2.1-or-later, [arm64](https://packages.debian.org/sid/arm64/libcamera-tools) | C++, Meson, YAML, media/V4L2 pipeline handlers, image processing algorithms (IPAs), CPU software ISP where supported, optional graphics paths. See the [simple pipeline and supported devices](https://github.com/libcamera-org/libcamera/blob/v0.8.0/src/libcamera/pipeline/simple/simple.cpp). | An IPA controls processing for a specific pipeline. A software ISP needs accessible raw frames, controls, statistics and calibration. No verified turnkey SM-X526B path here. A full native replacement would retire the Samsung capture service only after matching it for quality and power handling. |
| [PipeWire 1.6.12](https://gitlab.freedesktop.org/pipewire/pipewire/-/tags/1.6.12), 2026-11-26, MIT core, [arm64](https://packages.debian.org/sid/arm64/pipewire) | C, Meson, SPA plugins, optional libcamera. CPU routing and negotiated buffers. Hardware sharing depends on both ends. | Publish one authorised preview source. A preview stream alone conveys neither a still trigger nor a calibrated DNG. Start with a bounded copy if cross-container buffer sharing is unproven. |
| [GNOME Snapshot 51.0](https://download.gnome.org/sources/snapshot/51/), 2026-09-14, GPL-3.0-or-later, [arm64](https://packages.debian.org/sid/arm64/gnome-snapshot) | Rust, GTK4, GStreamer, PipeWire/WirePlumber, optional libcamera path. The [viewfinder](https://gitlab.gnome.org/GNOME/snapshot/-/blob/51.0/aperture/src/viewfinder.rs#L961) configures `jpegenc` and a JPEG profile. | Streaming the preview can enable ordinary pictures. That encoder has no implicit access to the provider's still template, night mode or RAW burst. For full quality, a future UI must request a still and accept the returned file through a permitted interface. |

**Centralisation and harmonisation.** Give the current confined capture client sole ownership of the session, exposure state, buffers, shutter timing and shutdown. Extend its existing path to deliver either the provider's JPEG or a private sequence of frame records to **one** Linux worker. Use one metadata mapping, colour conversion and orientation policy for the bench and future UI. Keep preview separate in resolution and purpose, under the same owner. Reuse desktop permission and camera-in-use indications. Recheck permissions for still capture and stop capture on revocation. A shared preview is no authority to save photos silently.

A good provider JPEG removes PNG conversion and host JPEG encoding from ordinary stills. Keep I420/PNG as a diagnostic and a fallback input. A sound raw merge would make a second production YUV stacker unnecessary for the same camera. A good editor model avoids a bespoke inference service. Choose one GNOME preview bridge. Avoid a second camera app, duplicate sensor access or embedding a development suite into the guest. No change belongs in a general application template.

## Cheapest burst when the only useful output is YUV

**Design proposal, untested.** Start with four consecutive full-size frames within one warm session. Repeating four cold invocations would measure startup overhead and risk different exposure and focus every time.

1. Establish stable AE/AWB and focus, then lock the supported controls or use a verified fixed setting. Select one frame as the reference for sharpness and exposure. Reject flicker, gain jumps and duplicates by checking results and timestamps. Do not rely on synthetic gyro samples.
2. Keep the existing single-outstanding-buffer rule for the first cadence test, copying a completed frame before reuse. Only increase depth if measured gaps demand it and every returned buffer is unambiguous. Track frame number, stream, buffer ownership and status. Merge [partial results and FMQ metadata](https://android.googlesource.com/platform/hardware/interfaces/+/refs/heads/main/camera/device/aidl/android/hardware/camera/device/CaptureResult.aidl#189), honour release fences, bound the queue, drain or cancel on failure and verify physical shutdown. An empty handle or ID 0 must never select an arbitrary outstanding buffer.
3. Derive a coarse displacement on a luma pyramid. Refine by tile, reject low-confidence, saturated, occluded or inconsistent regions and keep the reference where motion wins. Apply compatible subpixel transforms to chroma with the correct half resolution and siting. Reject invalid borders. Start on a support, then move the tablet and a subject separately.
4. For fixed tone and white balance, compare a weighted average on the planes against tile-wise linearised RGB where transfer and range are known. ISP tone mapping, clipping and chroma subsampling limit both. Use robust weights from local differences and the noise floor. Never blend misregistered text to improve a noise score. Sharpen gently once at final size and encode once. Retain the single-frame fallback.
5. For a raw burst, reuse the acquisition and motion tests. Estimate motion on a reduced guide and preserve Bayer phase when merging like colours. Subtract the correct black levels, account for noise and saturation, and keep a consistent gain and shading convention. Develop once after merging. Do not warp the mosaic as though adjacent red and green sites were interchangeable.

**Quantitative checks, calculated rather than measured.** For N equal, accurately aligned frames with the same noise variance and pairwise correlation ρ, the variance of the mean relative to one image is `[1 + (N−1)ρ] / N`. This follows by adding N variances and N(N−1) covariances and dividing by N². With independent noise, four frames halve the standard deviation (6.0 dB better SNR), eight reduce it to 35% (9.0 dB). At ρ = 0.25, four give 66% and eight 59%. Fixed patterns survive. Moving regions can have just one usable frame. This explains why measuring four before doubling the cost matters.

| 4128 × 3096, no padding | One frame | Four | Eight |
|---|---:|---:|---:|
| I420, 1.5 bytes/pixel | 18.3 MiB | 73.1 MiB | 146.3 MiB |
| RAW16, 2 bytes/pixel | 24.4 MiB | 97.5 MiB | 195.0 MiB |
| Three-channel float, 12 bytes/pixel | 146.3 MiB | 585.0 MiB | 1170.1 MiB |

One full double RGB accumulator alone takes about 293 MiB. Add HAL buffers, stride, preview, pyramids, alignment maps, decoder scratch and model activations. A single 768 × 768 × 32 FP32 feature map takes 72 MiB. A full-size RGB pass needs at least 6 × 5 such input tiles at 768 pixels before overlap. Stream frames and tile the working set. At a *hypothetical* 10 delivered frames/s, the first-to-last span is 300 ms for four and 700 ms for eight, before finishing. Measure that interval using sensor timestamps.

**Resource judgement.** The [Exynos 1580](https://semiconductor.samsung.com/processor/mobile-processor/exynos-1580/) has Xclipse 540 graphics. `docs/gpu-study.md` lines 179–194 records Zink over Vulkan 1.4 RADV ARIEL in an earlier system image. Start with AArch64 CPU SIMD and bounded parallelism. A plain mean streams tens of MiB. Searching displacements, many patch comparisons, floating-point demosaic and neural activations add substantial traffic. Prefer GPU tests for sustained tile or convolution work only after measuring copies, shader compilation, synchronisation and thermal slowdown. Test vkdt or ncnn Vulkan separately against CPU output. Zink does not establish usable OpenCL, ONNX GPU providers, NPU access or zero-copy camera import. No credible seconds-per-shot estimate follows from the chip name alone.

## A test that can decide between the routes

**Proposed protocol.** Use a fixed dim room with a matte grey card, neutral shadows, saturated colours, fine print or cloth, a point light and an object moving across an edge. Add a brighter reference from the same position. Clean the lens, keep framing, aspect, focus, lighting and output size constant and avoid changing mains flicker phase where possible. Repeat each capture condition at least three times, alternating order. Test one variable at a time. A private target suffices.

| Comparison | What would decide it |
|---|---|
| First preview versus settled preview versus settled still | Record actual exposure, focus, gain and colour gains. If the improvement disappears at matched settings, attribute the gain to metering or focus before crediting a filter. |
| Same settings, default versus high-quality noise reduction, then different edge settings | Check temporal noise in flat patches, coloured blotches, edge halos and legibility. Compare the provider JPEG to a rendered YUV at the same field of view. If simultaneous capture changes the pipeline, repeat separately and record the combination. |
| Same saved pixels, classical versus neural versus untouched | Match brightness, scale and output sharpening. Randomise the labels. Reject invented strokes, waxy textures, false colour and tile seams. Score visible grain and retained detail separately. |
| Single long exposure versus 1, 2, 4 and optionally 8 short frames | Reuse prefixes of one burst where possible, record total integration, gain and shutter span. Check both static improvement and moving-object doubling. A first engineering target is at least 25% lower temporal standard deviation in flat mid-shadows for four frames at equal brightness, no obvious ghosting and no lost readable detail. This is a proposed threshold. |
| Supported versus hand-held, stationary versus moving subject | Compare the reference alone, whole-frame registration and motion-aware fusion. If a global warp fails or a burst adds little, keep the reference and investigate cadence, correlation and local motion before adding frames. |

For a stationary uniform patch, use repeated matched captures. Subtract two equal-exposure frames, remove any mean drift and divide the standard deviation of the difference by √2 for an estimate of independent per-frame noise. Repeat across pairs and levels. Also compare fixed-pattern residuals against a flat reference because differencing hides them. Compare outputs at equal tone and sampling, recording Y, chroma and linear raw channels separately. Keep clipped-pixel counts and edge contrast alongside noise. A darker or downsampled result can otherwise win unfairly. Record median and slowest shutter delay, save time, peak resident memory, CPU time, temperature and failures over repeated warm shots. Keep cold service startup separate.

## Decision table

**My estimates, conditional on working inputs.** Dark-scene potential and practical fit are separate scores from 1 (poor) to 5 (strong). Potential assumes a mostly stationary subject. Fit includes maintenance, availability, photographer control and tablet cost. A round means one assisted implementation or configuration change, its checks and one evidence review. Ranges cover a first useful evaluation from the current boundary including required capture changes, excluding the existing still/JPEG assignment. They overlap and must not be added together. Risk includes uncertain inputs and artefacts. GNOME “file” means an editor can open a saved file, “still” needs the future explicit still request, and “stream” concerns preview.

| Route and minimum input | Dark /5 | Fit /5 | Rounds | Main risk | GNOME |
|---|---:|---:|---:|---|---|
| Settled Samsung still, 1 YUV or JPEG with actual settings | 3 | 5 | 1–2 | Low, ISP may be unchanged | Still |
| Support, more light or longer exposure, 1 frame with time and gain | 5 | 5 | 0–2 | Low for static, high for people | Still or ordinary file |
| Standard night scene or documented OEM mode, 1 request plus vendor requirements | 4 | 2 | 1–3 if exposed | High, unavailable or needs extra services | Still |
| Classical darktable or G’MIC, 1 colour-correct PNG/TIFF | 3 | 5 | 0–1 | Low, lost texture | File |
| RGB neural restore in darktable, 1 rendered image and model | 3 | 4 | 1–2 | Medium, artefacts and RAM | File |
| Dedicated ncnn Vulkan conversion, same input and verified weights | 3 | 2 | 4–8 | High, operator or driver mismatch | Optional still worker |
| Calibrated DNG and darktable, 1 raw plus complete result | 4 | 5 | 3–6 | Medium to high, metadata quality | Still + file |
| RawTherapee or LibRaw cross-check, same DNG | 4 | 4 | 0–1 extra | Low after validation, rendering differences | File |
| dcraw for inspection only, 1 DNG | 2 | 2 | 0–1 extra | Legacy compatibility | File |
| vkdt, 1 DNG and Vulkan | 4 | 3 | 2–4 extra | Medium to high, shader support | File |
| Raw neural restore, 1 calibrated raw and model | 4 | 4 | 1–2 extra | Medium, sensor mismatch | File |
| darktable HDR, 3 bracketed raws and exposure data | 4 | 4 | 4–7 | High with motion, strong for static highlights | Still + file |
| Motion-aware YUV mean, 4 matched frames and timing | 4 | 4 | 3–6 | Medium, ghosting and ISP correlation | Still |
| Halide HDR+ merge, 4–8 matched calibrated raws | 5 | 4 | 7–12 | High, cadence, motion and memory | Still + file |
| Python HDR+ reference, same raw burst | 4 | 2 | 2–4 after capture | High on tablet, old dependencies | Offline file |
| Learned burst model, 8 frames plus training and validation | 4 | 1 | 12+ | Very high, weights and domain gap | Research only |
| Megapixels/postprocessd, 1 or 5 DNGs | 3 | 2 | 2–5 after DNG | High for stacking, single warp and RAM | File worker only |
| Open Camera style averaging, several rendered frames | 3 | 2 | 4–7 to port | Duplicate logic and Android dependencies | Algorithm only |
| Native libcamera pipeline and software ISP, raw sensor plus controls and tuning | 3 | 1 | 15+ if accessible | Very high, replacement brings no automatic quality gain | Stream + still integration |
| Genuine Pixel Camera | 5 on supported Pixels | 1 | No supported route | Incompatible platform and device | None |

### Recommended two stages

1. **Get a useful photograph quickly.** Compare the existing PNG in darktable today. Accept the capture maintainer's settled full-size still and JPEG results, verify colour and exposure, then compare supported NR and edge modes. Prefer a single provider JPEG if it holds detail. Offer a supported or well-lit capture for static subjects. Stop here for everyday use if the photographer prefers the result. No new camera stack.
2. **Preserve editing latitude and improve dim scenes.** Gate the investment on one trustworthy DNG and a measured four-frame cadence. With valid raw, give the photographer the original DNG first. Try the editor's denoise and static bracket workflow before adapting the Halide merge. With YUV only, reuse the same capture records for a four-frame motion-aware mean. If the sequence is slow or highly correlated, stay with the best single still and optional offline denoise. Add a GPU path only after a measured bottleneck. The photographer decides whether the gain at normal size and at 100% justifies the wait.

### Exact evidence to collect on the next authorised tablet trial

Collect the **first two groups before committing to a burst implementation**. Record unsupported keys, missing results and rejected combinations explicitly. Keep provider dumps, unfiltered metadata, images, identifiers and private paths on the device. Share only allow-listed capability fields, numerical results and the observer's verdict.

1. **Static rear-camera inventory.** Record build and interface version, logical and physical camera mapping using local aliases, hardware level, capabilities (RAW, burst, manual sensor, manual post-processing, read-sensor-settings, reprocessing), available request, result and session keys, partial-result count, pipeline depth, buffer-management version, timestamp source and sync latency. List ordinary and maximum-resolution stream configurations separately, with input/output direction, format, dimensions, pixel mode, minimum frame and stall durations, JPEG maximum size, and peak output stream counts. Include YUV_420_888, BLOB/JFIF, RAW_SENSOR, RAW10, RAW12 and private formats. Record combination queries for each relevant single output, preview + still and preview + RAW. Distinguish query, actual configuration and successful delivery.
2. **Controls and template differences.** Return the allow-listed differences between preview, still and manual defaults where available. Include AE modes, target FPS, compensation range and step, AE/AWB locks, AF modes and minimum focus distance, exposure and sensitivity ranges, maximum frame duration and analogue gain limit, aperture, flash availability, anti-banding, stabilisation, scene overrides, noise reduction, edge, hot pixels, shading, shading-map output, distortion, colour correction and tone-map modes. Include public vendor section/name/type and key availability for night, HDR, multi-frame processing and denoising only. Mark which have a documented value contract.
3. **One settled result per supported baseline.** Record declared and returned format, dimensions, data space, range, transfer, actual plane strides and layout, crop, rotation, JPEG length, orientation and quality. Include first versus settled frame, frame and shutter identifiers, sensor timestamp, exposure time, frame duration, sensitivity, post-RAW boost, AE/AWB/AF state, gains, focus, active NR/edge/scene modes, dynamic black and white levels when present, result completeness and buffer status. Record unsupported or absent fields honestly.
4. **RAW gate, if exposed.** Capture locally one readable sample and its matched complete result. Check pixel and active rectangles, CFA, bit packing, black pattern, white level, illuminants, both available sets of colour, calibration and forward matrices, neutral point, noise profile, shading-applied flag, residual map dimensions and validity, optical black regions, defect and geometry corrections. Report checks and numerical summaries. Keep full device-specific maps private. Validate with flat fields, grey and colour patches in two lights.
5. **Warm burst and cost gate, only once buffer accounting is ready.** Record 1, 2, 4 and optionally 8 unique frames with timestamps, exposure consistency, skipped frames, outstanding-buffer limit, release-fence completion, stalls, peak memory, power-down evidence, worker exit and the quality tests above. Confirm whether real motion samples exist. Separate setup, shutter, acquisition, processing and save time. For GPU candidates report the actual Vulkan device and features, memory budget, compute/transfer timings, OpenCL availability and the inference provider actually selected. No image upload is required.

## Measured on the tablet

The three R17 trials returned identical `list/quality.txt` files. All four IDs
report LIMITED hardware. Rear 0 and front 1 and 2 advertise
`BACKWARD_COMPATIBLE BURST_CAPTURE STREAM_USE_CASE`. Front 3 advertises
only `SECURE_IMAGE_DATA`. Output formats are 33 (BLOB/JPEG), 34
(implementation-defined) and 35 (flexible YUV 4:2:0). Noise reduction,
edge enhancement, hot pixel correction and shading offer OFF, FAST and
HIGH_QUALITY. The only scene is FACE_PRIORITY. Exposure ranges from
41,570 ns to 100 ms. ISO spans 32 to 2000 on the rear and 50 to 2000
on the front. Only the rear lists autofocus modes beyond OFF.

There is no public RAW capability or RAW stream. The reported matrices
and black levels alone cannot support RAW/DNG capture. The coordinator confirmed rear 4128×3096 JPEG on R20 (5,016,336 bytes,
50 ms, ISO 699). At 0 EV, YUV took 50 ms at ISO 736. At −1 EV it took
40 ms at ISO 470. With the same high-quality noise and edge settings the
coordinator measured 0.68% of pixels at or above 250 at zero compensation
and 0.24–0.25% at −1 EV. Mean fell from about 79 to 50. Samsung JPEG
measured 0.37%. Fusion had little effect on clipping.

Daniel found −1 EV more natural when bright areas clipped. Fusion removed
noise but could smear moving subjects and did not reliably improve detail.
He prefers light, selective single-frame processing. Compare the Samsung
JPEG against a local encoder and evaluate actual motion in preview and
calls separately. These are his observations, not a blind test.

## R22 single-frame comparisons

`camera-highlights.h` samples Y ≥ 250 on a uniform 4×4 grid after the
first settled AE result (or the final available metering iteration).
Thresholds in parts per million are 2000, 5000, 12000 and 30000 for
−0.5, −1, −1.5 and −2 EV respectively. Below 2000 use zero. This heuristic
targets the measured scene at 0.68%. It assumes AYH3's 0.1 EV step.
Near-white preview Y is an imperfect proxy for clipped RGB channels.
Intentional white backgrounds, small specular highlights and limited-range
Y can mislead it. The actual metadata and manual control remain essential.

The optional local pass runs on one processed I420 still when ISO ≥ 640
or ISO ≥ 400 and exposure ≥ 32 ms. Unknown ISO leaves it off. This initial
gate includes both dim R20 examples. It has not been calibrated on a noise
chart. The JPEG encoder uses GStreamer quality 96 on the rotated YUV.
There is no intermediate RGB conversion before encoding. The alternative
Samsung profile uses the HAL JPEG and its orientation metadata directly.

Synthetic 4128×3096 I420, deterministic noise, no external image libraries.
Times are medians of three AArch64 Debian QEMU runs, two virtual CPUs,
one filtering thread, GCC `-O3`. Measurements cover the filter alone.
Contrast columns measure the adjacent luma samples across two steps.
Sigma is measured in a flat quarter of the image, in 8-bit codes.

| Method | Y sigma | U sigma | 96-code edge | 24-code detail | ARM64 VM ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| Input | 5.609 | 9.609 | 95.971 | 23.897 | — |
| Binomial 3×3 | 3.608 | 4.099 | 71.996 | 17.942 | 230.2 |
| Bilateral 3×3 | 4.304 | 5.720 | 95.620 | 22.485 | 397.1 |
| Local Wiener 3×3 | 4.028 | 5.149 | 95.971 | 23.076 | 312.5 |

The local Wiener variant scales the binomial blend inversely with local
variance, capped at half strength for Y and seven eighths for U/V.
It reduced Y sigma by 28.2% and U sigma by 46.4% while preserving 96.6%
of the weaker luma step. The unconditional smoother removed more noise
and noticeably reduced contrast. The bilateral variant kept less detail
and took longer here. Compare real textures, skin, fine lettering and low
light before tuning. CPU emulation cannot predict tablet time. Run
`tests/camera-noise-bench.c` against `camera/android-camera-denoise.c`
with the camera include directory and `-lm` to repeat. The kit needs no
extra Flatpak. Darktable is absent from `image/flatpaks`. A separate
installation would require its runtime, profile choices and a controlled
file exchange with the sandbox. It was not part of this benchmark.

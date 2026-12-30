# Report for Mesa: Zink lists the YUV dma-buf formats without modifiers

Status: **not sent**. Where: <https://gitlab.freedesktop.org/mesa/mesa/-/issues/new>, template "Bug Report"
(the text below follows its headings), label `zink`. The other half is GStreamer's,
`gstreamer-gl-yuv-dmabuf-as-2d-texture.md`, sent as 5582.

Checked on 2026-12-29, by reading the sources only; nothing newer than 26.0.7 was run:

- 26.3.3, the newest release, has the same `zink_get_format` and `zink_query_dmabuf_modifiers` as 26.0.7;
- `main` (27.0.0-devel) maps NV12 and P010 to their Vulkan formats since e0546fe5 of 2026-10-16 ("zink: map
  NV12 and P010 for video images", merge request 31517), which should give these two their modifiers as a
  side effect; the other YUV formats are as before;
- four searches of the tracker (`zink external_only`, `zink NV12 modifiers`, `zink dmabuf YUV`,
  `query_dmabuf_modifiers zink`) found no report of it.

Our Vulkan driver is a fork that is not in Mesa, which the report says. They may ask for a run with `main`
and with a driver that is in Mesa; the first means building Zink ourselves, the second we cannot do.

Everything below the line is the text of the report.

---

**Title:** zink: YUV dma-buf formats are listed by EGL with no modifiers, so a client cannot tell they are external-only

### System information

There is no `inxi` on this system; the same facts by hand:

- Mesa 26.0.7 as packaged by openSUSE Leap 16.1, aarch64; GNOME 48 on Wayland; Linux 6.6.50 (the vendor's
  Android kernel);
- Samsung Galaxy Tab S10 FE, Exynos 1580, GPU Xclipse 540;
- `GL_RENDERER`: `zink Vulkan 1.4(AMD Radeon Graphics (RADV ARIEL))`. **The Vulkan driver is not Mesa's**: it
  is a fork of RADV for the Xclipse GPUs (<https://github.com/JimVulkan/radv-xclipse>, on 27.0.0-devel), under
  the distribution's Zink. I report this here because the part about modifiers is in Zink and in the DRI
  frontend and, by reading, does not depend on the Vulkan driver. The crash I have only seen with this
  driver.

### Describe the issue

With Zink, `eglQueryDmaBufFormatsEXT` lists NV12 and the other YUV formats (they are imported by lowering
to their planes), but `eglQueryDmaBufModifiersEXT` returns zero modifiers for each: 41 of the 67 formats
listed here. `dri_query_dma_buf_modifiers` would mark them `external_only` ("To support it using YUV
lowering, we need it to be samplerExternalOES"), but it has nothing to mark: `zink_query_dmabuf_modifiers`
answers from the modifier properties of the format's Vulkan format, and `zink_get_format` has none for
`PIPE_FORMAT_NV12` and the like.

    eglQueryDmaBufModifiersEXT(dpy, DRM_FORMAT_NV12, 0, NULL, NULL, &n)    n = 0
    eglQueryDmaBufModifiersEXT(dpy, DRM_FORMAT_R8,   0, NULL, NULL, &n)    n = 5

The Vulkan driver reports five modifiers, linear among them, for `G8_B8R8_2PLANE_420_UNORM`, `R8_UNORM` and
`R8G8_UNORM`.

Two things follow, every time:

- a client that needs the flag has to guess. GStreamer took "no modifiers" as "linear, not external only"
  and bound an NV12 dma-buf to a `GL_TEXTURE_2D`
  (<https://gitlab.freedesktop.org/gstreamer/gstreamer/-/work_items/5582>). Sampling that texture works;
  reading it back (`glReadPixels`, through `gldownload`) writes outside the destination, and the program
  ends with `free(): invalid pointer`, a segmentation fault or a bus error. WebKitGTK does this for every
  `drawImage(video)` of a hardware-decoded film. With GStreamer 1.28 and a V4L2 decoder that gives NV12
  dma-bufs:

      gst-launch-1.0 filesrc location=film.mp4 ! qtdemux ! h264parse ! v4l2h264dec ! glupload ! \
          'video/x-raw(memory:GLMemory),format=RGBA,texture-target=2D' ! gldownload ! \
          video/x-raw,format=RGBA ! videoconvert ! video/x-raw,format=BGRA ! fakesink

- a Wayland compositor on Zink (mutter 48 here) does not seem to offer these formats to its clients in
  `linux-dmabuf`, so a video player cannot hand it the decoder's buffers.

### Newer versions

Not run: I have only read the sources. 26.3.3 has the same two functions as 26.0.7. In `main`, since
e0546fe5 ("zink: map NV12 and P010 for video images", !31517), `zink_get_format` returns the Vulkan format
for these two, so I expect `zink_query_dmabuf_modifiers` to find modifiers for them and the frontend to mark
them external only, `is_format_supported` still saying no. If that is right, NV12 and P010 are settled in
27.0 as a side effect of the video work; NV16, NV21, YUV420, YUYV and the other formats the frontend lowers
are as before.

### Regression

Not known: nothing older was tried.

### Suggestion

For a YUV format that is imported by lowering, answer `query_dmabuf_modifiers` with the modifiers common
to its planes' formats; the frontend then marks them external only. Separately, reading back a 2D texture
bound to such an image should fail rather than write past the buffer.

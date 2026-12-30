# Report for GStreamer: a YUV dma-buf listed by EGL without modifiers is taken as a plain 2D texture

Status: **sent** on 2026-12-29, <https://gitlab.freedesktop.org/gstreamer/gstreamer/-/work_items/5582>
(open, no answer yet when read the same day). Component `gst-plugins-base`, label `opengl`. Checked on 2026-12-29: the code is the
same in 1.28.5 and in `main`. A patch exists and is in use on the tablet:
`video/patch/gstgl-yuv-dmabuf-external-only.patch`, to attach or to turn into a merge request. The other half of the matter is Mesa's: `mesa-zink-yuv-dmabuf-no-modifiers.md`.

Everything below the line is the text of the report.

---

**Title:** gl: direct dma-buf upload offers `texture-target=2D` for YUV formats that EGL lists without modifiers; reading the texture back corrupts memory (Mesa, Zink)

### Summary

When `eglQueryDmaBufModifiersEXT` returns no modifiers for a format, GStreamer has no `external_only`
flag for it and assumes "linear, not external only" (`gst_gl_context_egl_format_supports_modifier`: "fourcc
found, but no modifier info; consider only linear is supported"; `gst_gl_context_egl_append_all_drm_formats`:
`linear_modifier = { 0, FALSE }`). The direct dma-buf uploader then accepts an NV12 dma-buf as an RGBA
texture with `texture-target=2D`. On a driver that samples YUV by lowering (Mesa's Zink here) such a texture
can be sampled, but reading it back writes outside the memory GStreamer allocated. WebKitGTK hits this
whenever a page draws a hardware-decoded video into a canvas: its process aborts.

### Versions

GStreamer 1.28.5 and Mesa 26.0.7 (openSUSE Leap 16.1 packages, aarch64), OpenGL through Zink on a Vulkan
driver that is not in Mesa (a RADV fork for Samsung's Xclipse 540). EGL lists 67 dma-buf formats; the 41 YUV
ones, NV12 included, have no modifiers. The decoder is a stateful V4L2 one giving
`video/x-raw(memory:DMABuf), format=DMA_DRM, drm-format=NV12`.

### How to reproduce

    gst-launch-1.0 filesrc location=film.mp4 ! qtdemux ! h264parse ! v4l2h264dec ! glupload ! \
        'video/x-raw(memory:GLMemory),format=RGBA,texture-target=2D' ! gldownload ! \
        video/x-raw,format=RGBA ! videoconvert ! video/x-raw,format=BGRA ! fakesink

It ends within a second, differently each time: `free(): invalid pointer` (in `_mem_free`,
`gstglbasememory.c:485`, called from `default_generate_output` when the buffer is released), a segmentation
fault, or a bus error. 1280x720 and 1920x1080 alike. Without `videoconvert` nothing maps the downloaded
memory and nothing happens.

### What works

- the same line with `texture-target=external-oes ! glcolorconvert ! 'video/x-raw(memory:GLMemory),format=RGBA,texture-target=2D'`
  before `gldownload`: 300 frames, the picture is right;
- `videotestsrc` in NV12 in place of the decoder, through `glupload ! glcolorconvert`;
- showing the frames (`glimagesink`, WebKit's own sink): sampling is fine.

### Suggestion

Mesa marks a YUV format it lowers as external only whenever it has modifiers to say so about; here it has
none. With no modifier information for a YUV format, treating it as external only would be the safe
reading: the 2D target is only right if the texture can also be rendered to and read back.

The library's own debug table (`_print_all_dma_formats`) already prints "external only" for a format
without modifiers, while the four places that use the list make up a modifier that is not. A patch that
records the implicit modifier once, where the list is built, external-only unless the format is known as
RGB or grey, is attached; with it the uploader picks the per-plane path for these buffers, the line above
with `glcolorconvert` after `glupload` gives the right picture, and WebKitGTK's canvas copy works.

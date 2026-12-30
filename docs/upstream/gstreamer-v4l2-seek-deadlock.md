# Report for GStreamer: v4l2 decoders hang in a flushing seek when the driver's planes are longer than stride × height

Status: **sent** on 2026-12-29, <https://gitlab.freedesktop.org/gstreamer/gstreamer/-/work_items/5581>
(open, no answer yet when read the same day). Component `gst-plugins-good`, label `v4l2`. Checked on 2026-12-29: the code is the same in 1.28.5 and in `main`; a web
search found no report of it (the tracker itself could not be searched from here).

Everything below the line is the text of the report.

---

**Title:** v4l2: stateful decoder deadlocks in a flushing seek when capture buffers are larger than the computed frame size

### Summary

With a stateful V4L2 decoder whose CAPTURE planes are longer than what `gst_video_info_align()` computes from
stride and height, every flushing seek hangs the thread that sends the flush, in
`gst_v4l2_buffer_pool_flush()`. It is a self-deadlock on the pool's object lock.

### Versions

GStreamer 1.28.5 (openSUSE Leap 16.1 package, aarch64). `gstv4l2bufferpool.c` in `main` has the same code today.

### What happens

1. The driver answers `G_FMT` with 1280x720, NV12M, `bytesperline` 1280, and `QUERYBUF` with plane lengths
   921856 and 461056: 256 bytes more than stride × height for each plane, which V4L2 allows. The pool is
   configured with the size GStreamer computes, 1382400; the buffers are 1382912 bytes.
2. A flushing seek reaches `gst_v4l2_video_dec_flush()`, which calls `gst_v4l2_buffer_pool_flush()` on the
   capture pool. That takes `GST_OBJECT_LOCK (pool)` and calls `gst_v4l2_buffer_pool_streamoff()` (the lock
   seems to come from !4465, "v4l2bufferpool: add lock as atomic operation for seek").
3. `streamoff` gives the queued capture buffers to the parent class, `pclass->release_buffer()`. The base
   pool does not keep them, because their size is not the pool's:
   `default_release_buffer: discarding buffer 0x7fb000a570: size 1382912 != 1382400`
4. Freeing the buffer frees its memories; the allocator emits `group-released`;
   `gst_v4l2_buffer_pool_group_released()` calls `gst_v4l2_buffer_pool_resurrect_buffer()`, which acquires
   a new buffer for the group and releases it; the release ends in `gst_v4l2_buffer_pool_qbuf()`, whose
   first statement is `GST_OBJECT_LOCK (pool)`: the lock this thread took in step 2.

The last lines of the log (`GST_DEBUG=v4l2*:7`):

```
v4l2bufferpool gstv4l2bufferpool.c:764:gst_v4l2_buffer_pool_streamoff:<v4l2h264dec0:pool0:src> Stopped streaming
v4l2allocator gstv4l2allocator.c:363:gst_v4l2_allocator_release:<v4l2h264dec0:pool0:src:allocator> plane 0 of buffer 0 released
v4l2allocator gstv4l2allocator.c:363:gst_v4l2_allocator_release:<v4l2h264dec0:pool0:src:allocator> plane 1 of buffer 0 released
v4l2allocator gstv4l2allocator.c:379:gst_v4l2_allocator_release:<v4l2h264dec0:pool0:src:allocator> buffer 0 released
v4l2bufferpool gstv4l2bufferpool.c:670:gst_v4l2_buffer_pool_resurrect_buffer:<v4l2h264dec0:pool0:src> A buffer was lost, reallocating it
v4l2bufferpool gstv4l2bufferpool.c:1499:gst_v4l2_buffer_pool_acquire_buffer:<v4l2h264dec0:pool0:src> acquire
v4l2bufferpool gstv4l2bufferpool.c:1571:gst_v4l2_buffer_pool_acquire_buffer:<v4l2h264dec0:pool0:src> mark buffer 0 outstanding
v4l2bufferpool gstv4l2bufferpool.c:1718:gst_v4l2_buffer_pool_release_buffer:<v4l2h264dec0:pool0:src> mark buffer 0 not outstanding
v4l2bufferpool gstv4l2bufferpool.c:1596:gst_v4l2_buffer_pool_complete_release_buffer:<v4l2h264dec0:pool0:src> complete release buffer 0x55b33bcd30 (queued = no)
```

The thread that sent the flush, from `gdb` (no debug symbols in the package; the names in brackets are my
reading of the frames against the source):

```
#1  ?? () from libglib-2.0.so.0                      [g_mutex_lock]
#2  ?? () from libgstvideo4linux2.so                 [gst_v4l2_buffer_pool_qbuf / complete_release_buffer]
#3  ?? () from libgstvideo4linux2.so                 [gst_v4l2_buffer_pool_release_buffer]
#4  gst_buffer_pool_release_buffer ()
#6  gst_mini_object_unref ()
#7  ?? () from libgstvideo4linux2.so                 [gst_v4l2_buffer_pool_group_released -> resurrect_buffer]
#12 g_signal_emit ()
#13 ?? () from libgstvideo4linux2.so                 [gst_v4l2_allocator_release]
#14 gst_mini_object_unref ()
#16-18 ?? () from libgstreamer-1.0.so.0              [default_release_buffer -> do_free_buffer]
#19 ?? () from libgstvideo4linux2.so                 [gst_v4l2_buffer_pool_streamoff]
#20 ?? () from libgstvideo4linux2.so                 [gst_v4l2_buffer_pool_flush]
#21 ?? () from libgstvideo4linux2.so                 [gst_v4l2_video_dec_flush]
#26 gst_pad_push_event ()
```

All other threads wait. It happens paused and playing, with `capture-io-mode` at its default (dmabuf) and
at `mmap`.

### How to reproduce

Any pipeline `… ! v4l2h264dec ! sink`, set to PAUSED, then
`gst_element_seek_simple (pipeline, GST_FORMAT_TIME, GST_SEEK_FLAG_FLUSH | GST_SEEK_FLAG_KEY_UNIT, 5 * GST_SECOND)`
on a decoder whose plane lengths differ from stride × height. Without a seek the same buffers are discarded
when the pool stops, with no harm.

The decoder here is Samsung's MFC on an Exynos 1580 (Galaxy Tab S10 FE), vendor driver from Samsung's
kernel sources with our patches for MMAP buffers. It is not a mainline driver, and I cannot offer a test on
one.

### Ideas, not tested

- `gst_v4l2_buffer_pool_flush()` could block the `group-released` handler around `streamoff`, as
  `gst_v4l2_buffer_pool_resurrect_buffer()` does for itself: `gst_v4l2_buffer_pool_streamon()`, called right
  after, already resurrects the buffers that are missing.
- Apart from the deadlock: the pool could take the driver's plane lengths as the size of its buffers, so that
  they are not discarded at every stop.

On our side the driver now reports the extra bytes as rows below the picture, and with that seeking works.

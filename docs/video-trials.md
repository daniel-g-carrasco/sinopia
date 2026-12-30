# Video and browser trials

Use the [tablet runner](tablet-trials.md) to prepare the tablet and copy
the delivery before starting a trial. See the [image integration tasks](todo.md#video-in-the-system-image).

## Named video trials

The commands use the default `/run/delivery_R11`. Keep one reader active at a
time. The Firefox and Chromium packages and their matching xclipse runtime
extensions must already be installed. The times below are playback windows or
trial limits. They exclude launch and cleanup. The browser cases keep one
resolution throughout. The only resolution change listed is in the H.264
probe.

| Exact laptop command | Time | Expected result and status | Owner at the controls |
|---|---:|---|---|
| `tools/tablet-run.sh video boot` | A few seconds | System running, video5 stateful, video6 legacy, video7 encoder, video8 secure decoder. Measured on 30 December. | No |
| `tools/tablet-run.sh video identity` | A few seconds | 30 formats on video6 and 31 on video5 including NV12. Blocking open of video5 returns ENOTSUP. Measured on 30 December. | No |
| `tools/tablet-run.sh video gst-elements` | A few seconds | Four GStreamer V4L2 decoder elements for H.264, HEVC, VP8 and VP9. The legacy seek and GNOME Web tests below exercise their existing path. Measured on 30 December. | No |
| `tools/tablet-run.sh video gst-seek-h264` | Up to 90 s | H.264 720p reaches each seek target and completes. Measured on 30 December. | No |
| `tools/tablet-run.sh video gst-seek-hevc` | Up to 90 s | HEVC 1080p reaches each seek target and completes. Measured on 30 December. | No |
| `tools/tablet-run.sh video gst-seek-vp9` | Up to 90 s | VP9 1080p reaches each seek target and completes. Measured on 30 December. | No |
| `tools/tablet-run.sh video web-h264-720p` | 30 s | GNOME Web advances with video6 open. The 30 December reference was 28 frames/s and no drops. | No |
| `tools/tablet-run.sh video probe-fixed-nm12` | Up to 20 s | Twelve H.264 frames, luma and chroma match the reference, timestamps and LAST verified. Measured on 30 December. | No |
| `tools/tablet-run.sh video probe-fixed-nv12` | Up to 20 s | Same checks with contiguous NV12. Measured on 30 December. | No |
| `tools/tablet-run.sh video probe-restart` | Up to 20 s | Two fixed streams, 12 + 12 frames, restart and LAST. Measured on 30 December. | No |
| `tools/tablet-run.sh video probe-event-lifecycle` | Up to 20 s | Duplicate subscribe, unsubscribe and resubscribe retain the expected SOURCE_CHANGE sequence. Measured on 30 December. | No |
| `tools/tablet-run.sh video probe-seek-before-event` | Up to 20 s | Restart clears the stale initial event and decodes the reference frames. Measured on 30 December. | No |
| `tools/tablet-run.sh video probe-restart-capture` | Up to 20 s | CAPTURE stops and restarts. Two complete streams. Measured on 30 December. | No |
| `tools/tablet-run.sh video probe-change-reallocate` | Up to 20 s | 24 frames, one complete change, visible sizes 320×240 and 640×360. The R09 coded sizes were 320×256 and 640×384. Measured on 30 December. | No |
| `tools/tablet-run.sh video probe-chromium-reset` | Up to 20 s | First picture after the Chromium reset sequence, two complete drains. Measured on 30 December with the probe. | No |
| `tools/tablet-run.sh video probe-chromium-destroy-output-first` | Up to 20 s | H.264 finishes and OUTPUT closes before CAPTURE. Measured on 30 December with the probe. | No |
| `tools/tablet-run.sh video probe-chromium-destroy-capture-first` | Up to 20 s | H.264 finishes and CAPTURE closes before OUTPUT. Measured on 30 December with the probe. | No |
| `tools/tablet-run.sh video probe-chromium-reinitialize` | Up to 20 s | Same-file reinitialization with 12 + 12 checked frames. Measured on 30 December with the probe. | No |
| `tools/tablet-run.sh video probe-chromium-short-reinitialize` | Up to 20 s | 12 + 1 frames, early STOP before new CAPTURE, LAST and START. Measured on 30 December with the probe. | No |
| `tools/tablet-run.sh video firefox-h264-software` | 20 s | Firefox software comparison, with no MFC descriptor. The 30 December software reference showed 962 frames and 29 lost. | No |
| `tools/tablet-run.sh video firefox-h264-720p` | 20 s | Firefox `h264_v4l2m2m` on video5. Measured on 30 December with 945 shown and 16 lost. Picture **judged by the owner** as good on 30 December. | No for measurement |
| `tools/tablet-run.sh video firefox-hevc-1080p` | 20 s | Firefox `hevc_v4l2m2m` on video5, with advancing frames. Pending on the tablet. | No |
| `tools/tablet-run.sh video firefox-vp9-1080p` | 20 s | Firefox `vp9_v4l2m2m` on video5, with advancing frames. Pending on the tablet. | No |
| `tools/tablet-run.sh video firefox-seek` | 16 s | H.264 jumps to 12 s and back to 3 s. New frames after each jump, video5 held in both samples. Pending on the tablet. | No |
| `tools/tablet-run.sh video firefox-pause` | 20 s | Position holds during a 10 s pause, then frames advance again with hardware evidence. Pending on the tablet. | No |
| `tools/tablet-run.sh video ungoogled-h264-720p` | 20 s | Chromium stateful V4L2 on video5. Measured on 30 December with 1006 shown and no drops. Picture **judged by the owner** as good on 30 December. | No for measurement |
| `tools/tablet-run.sh video ungoogled-hevc-1080p` | 20 s | Chromium stateful V4L2 on video5, with advancing frames. Pending on the tablet. | No |
| `tools/tablet-run.sh video ungoogled-vp9-1080p` | 20 s | Chromium stateful V4L2 on video5, with advancing frames. Pending on the tablet. | No |
| `tools/tablet-run.sh video ungoogled-seek` | 16 s | H.264 jumps to 12 s and back to 3 s. New frames after each jump, video5 held in both samples. Pending on the tablet. | No |
| `tools/tablet-run.sh video ungoogled-pause` | 20 s | Position holds during a 10 s pause, then frames advance again with hardware evidence. Pending on the tablet. | No |
| `tools/tablet-run.sh video dmabuf-layout` | Up to 30 s | MMAP export and DMABUF reimport, matching Y and UV, two layout reports. External GPU layout remains a separate measurement. Pending on the tablet. | No |
| `tools/tablet-run.sh video suite` | Up to 20 min total | Runs the ten fixed-format browser cases and the layout probe sequentially. Stops before the next case on a decoder error in the kernel journal. Pending on the tablet. | No |
| `tools/tablet-run.sh show firefox '/run/films/My film.mp4'` | 60 s | Firefox plays the specified local file for visual assessment. No frame-rate or hardware-evidence threshold. | Yes |
| `tools/tablet-run.sh show ungoogled '/run/films/My film.mp4' 45` | 45 s | Same viewing window in ungoogled Chromium. No frame-rate or hardware-evidence threshold. | Yes |

For `show`, use the absolute path of a file already on the tablet and readable
by the graphical user. The name can contain spaces and need not encode the
codec or size. The browser must support its container and codec. The local
HTTP server serves just that file and supports byte ranges. The timer starts
upon the page's playback event, and short clips loop in the viewing window.
For a laptop film with spaces in its name, run
`tools/tablet-run.sh copy '/path/My film.mp4' my-film.mp4`, then use
`/run/my-film.mp4` with `show`.

The measurements above describe the R09 session, using its original
commands and films. The R11 commands provide the reproducible path using
the synthetic delivery clips or a supplied viewing film. The owner
judgements are independent of the frame counts.

## Comparing Firefox and ungoogled Chromium with R13

For an existing R12 job with missing reports, use the **R13 laptop script**
before rebooting the tablet. In the original filtered `stderr.txt` on the laptop,
look for the job name in the path `/run/sinopia-job.ID/reports`. Run
`tools/tablet-run.sh collect sinopia-job.ID` with that name. This writes
a fresh filtered directory on the laptop. It requires neither a new kit
on the tablet nor a replay. The job must still exist in `/run`. The kernel
journal read by `collect` also covers the time since the job finished.

The collector checks for nonempty timeline, CPU and event logs for each
successful study step. Expect 33 compact reports for eleven passes, or
21 for seven passes. If any are missing or empty, the laptop command lists
them and returns 2 for an otherwise successful job. The saved `status`
file still records the original tablet exit code.

Use the running R09 driver. Close other players, keep the desktop visible
and leave the tablet alone during the series. Use the same Flatpak builds,
extensions and power conditions. The study has its own delivery default.
The older cases still default to R11.

```sh
tools/tablet-run.sh prepare
tools/tablet-run.sh copy /path/to/delivery_R13
tools/tablet-run.sh video frame-study
```

To include the longer film, replace the last command above with these two.
The film stays separate from the kit. Use a fresh name in `/run`.

```sh
tools/tablet-run.sh copy /path/to/films-real/tos-h264-720.mp4
tools/tablet-run.sh video frame-study /run/delivery_R13 /run/tos-h264-720.mp4
```

This is one job with the normal session, cleanup and kernel checks of
`browser-video-trials --frame-study [FILE]`. It temporarily unlocks the session
and disables the idle timeout and automatic lock. The settings are restored
by the suite on exit. Allow 7 minutes of playback plus launches and collection,
or 15 minutes plus overhead with the film. The job limit is 40 minutes.
All runs use a fresh profile and H.264 at a fixed size on video5.
`SINOPIA_FRAME_STUDY` selects these settings inside the existing matrix.

| Run | 60 s looping clip | Optional 120 s film | Compare with |
|---|---|---|---|
| control | Both browsers with the usual logs | Both | Each other, with different counter semantics |
| light | Firefox with FFmpegVideo at debug level only | Yes | Firefox control for the cost of logging |
| detail | Firefox with decoder, format reader, DMA buffer and FFmpeg logs | Yes | Light for the added cost of tracing |
| queue | Detail with `media.video-queue.hw-accel-size=6` | No | Detail for the effect of buffering ahead |
| copy | Detail with `media.ffmpeg.vaapi.force-surface-zero-copy=0` | No | Detail and direct for surface copy requests |
| direct | Detail with the same preference set to 1 | No | Detail and copy, checking the actual path in the logs |

Look under `reports/` in the new result directory. Start with `stdout.txt`
and the kernel checks. PASS confirms activity and the expected decoder
markers. It does not set a quality target. A reset of either counter, a hidden
sample, a short span or missing group CPU invalidates a comparison.

* `*.timeline.log` gives consecutive differences of the raw page counters.
  `total` includes `lost`. `end_ms` is receipt time relative to the CPU window,
  `page_ms` the page clock and `pos_ms` the movie position. Include `before`
  and `baseline` when studying startup. Only `window` intervals contribute to
  the printed frame totals. They have both endpoints inside the window.
  `reports` is their actual span. Startup includes the wait and approximately
  the first three samples of playback. Restart covers the seek or backward
  jump and the next two seconds. Gaps over 1.5 s are separate. Compare
  `lost / total` for each phase, including its duration and sample count.
* `*.cpu.log` gives CPU milliseconds per local process number per interval.
  `initial` is cumulative work before measurement. The `sum` lines exclude it.
  The first observation of a new process includes its earlier ticks. Exits
  between samples can lose ticks. Compare the sum with the stable group
  total in the result. The latter also covers the short sampling setup.
* `*.events.log` gives counts by second, including negative startup times.
  Match them to the timeline with a tolerance for pipes and reporting delays.
  Check `outputs`, `skipped`, `sink`, `compositor`, `peak_used`, `copy_request`,
  `direct_request`, `copy_failed`, `egl_plane` and `gl_copy_plane` where emitted.
  One copy can use a temporary direct surface. Plane and log counts are
  not frame counts. Missing markers may mean a logging module was silent.
  The compact reports are collected even when the filtered player log
  exceeds the transfer limit.

Repeat any promising pair in reversed order before changing defaults.
Do not use the software renderer as a native GPU baseline.

// SPDX-License-Identifier: GPL-3.0-or-later
/* One buffer and one result accumulator per concurrent request. Only the
 * submitter recycles slots, in frame order after the last partial and fence. */
static long long video_ns(clockid_t id)
{
	struct timespec t;
	require(!clock_gettime(id, &t), "video clock");
	return (long long)t.tv_sec * 1000000000 + t.tv_nsec;
}

static void queue_video(struct metadata_bytes settings, int frame)
{
	current = &pipeline[(frame - 1) % depth];
	require(!current->frame, "video depth");
	current->shutter = false;
	current->fence = -2;
	current->complete = false;
	reset_result();
	current->start = video_ns(CLOCK_MONOTONIC);
	current->frame = frame;
	submit(settings, frame > depth);
	video_requested = frame;
}

static void capture_stream(struct camera_size camera, struct metadata_bytes settings, uint64_t usage)
{
	struct image_size size = camera.yuv;
	require(!shot.managed && size.width == PREVIEW_WIDTH && size.height == PREVIEW_HEIGHT, "video profile");
	depth = camera.pipeline_depth < shot.max_buffers ? camera.pipeline_depth : shot.max_buffers;
	require(depth > 0, "video depth");
	fprintf(stderr, "video pipeline_max=%d max_buffers=%d depth=%d\n",
		camera.pipeline_depth, shot.max_buffers, depth);
	pipeline = calloc(depth, sizeof(*pipeline));
	require(pipeline != NULL, "allocate output");
	for (int i = 0; i < depth; ++i) {
		current = &pipeline[i];
		current->buffer_id = i + 1;
		allocate_output(size, usage);
	}
	streaming = true;
	int sent = 0, count = 0;
	int request_count = session_request(0, session_clock() + SESSION_MAX_SECONDS * 1000);
	if (request_count) {
		require(request_count == 1, "video command");
		phase("waiting");
		/* The service holds the read end before publishing shot-01.
		 * Never block opening an abandoned command directory. */
		int fd = open("/trial/requests/video", O_WRONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
		require(fd >= 0 && !fcntl(fd, F_SETFL, 0) && signal(SIGPIPE, SIG_IGN) != SIG_ERR, "video pipe");
		require(dprintf(fd, "%d %d %d %d %d %d %d\n", size.width, size.height,
			camera.pipeline_depth, shot.max_buffers, depth, camera.fps_min, camera.fps_max) > 0, "video row");
		int64_t end = session_clock() + video_seconds * 1000;
		long long cpu = video_ns(CLOCK_PROCESS_CPUTIME_ID);
		int limit = video_seconds * camera.fps_max;
		while (sent < depth && sent < limit && session_active(end, end))
			queue_video(settings, ++sent);
		while (count < sent) {
			current = &pipeline[count % depth];
			require(current->frame == count + 1, "video depth");
			wait_result(monotonic_ms() + 3000);
			wait_fence(0);
			/* Complete the entire Binder batch before detaching its result.
			 * Clearing the generation also rejects any late duplicate. */
			acquire_decoder();
			current->frame = 0;
			release_decoder();
			require(!shot.failed, "callback error");
			uint32_t stride;
			struct image image = read_yuv(size, &stride);
			long long ready = video_ns(CLOCK_MONOTONIC);
			char row[224];
			int length = snprintf(row, sizeof(row), "%d %lld %lld %d %lld %lld %lld %d %d\n",
				++count, current->timestamp, current->exposure, current->iso,
				(long long)current->start, ready, video_ns(CLOCK_PROCESS_CPUTIME_ID) - cpu,
				current->noise, current->edge);
			require(length > 0 && (size_t)length < sizeof(row), "video row");
			/* The packed copy no longer references the unlocked gralloc
			 * buffer. Refill before a slow pipe reader can stall us. */
			if (sent < limit && session_active(end, end))
				queue_video(settings, ++sent);
			write_all(fd, (const uint8_t *)row, length);
			write_all(fd, image.bytes, image.size);
			video_emitted = count;
			free(image.bytes);
		}
		require(dprintf(fd, "END %d %d %lld\n", sent, count,
			video_ns(CLOCK_PROCESS_CPUTIME_ID) - cpu) > 0 && close(fd) == 0, "video pipe");
	}
	free(settings.bytes);
	phase("closing");
	stop_session();
	for (int i = 0; i < depth; ++i)
		window.release(pipeline[i].buffer);
	require(!atomic_load(&shot.failed), "callback shutdown error");
	fprintf(stderr, "video complete frames=%d size=%dx%d\n", count, size.width, size.height);
}

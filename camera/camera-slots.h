// SPDX-License-Identifier: GPL-3.0-or-later
/* The submitter owns current. Binder threads resolve frame numbers themselves.
 * Slots have process lifetime so callbacks during flush cannot see freed data. */
struct request_slot {
	void *buffer;
	const struct handle *handle;
	uint32_t fds, ints;
	atomic_bool supplied, shutter, complete;
	atomic_int fence, frame, stream, buffer_id, ae, af;
	atomic_llong exposure, duration, timestamp;
	atomic_int iso, awb, noise, edge, compensation;
	atomic_bool has_compensation;
	int64_t start;
};

static struct request_slot single = {.fence = -2, .frame = 1, .buffer_id = 1};
static struct request_slot *current = &single, *pipeline;
static int depth, video_requested, video_emitted;
static atomic_bool streaming;
static atomic_flag decoding = ATOMIC_FLAG_INIT;

static void acquire_decoder(void)
{
	while (atomic_flag_test_and_set(&decoding))
		usleep(50);
}

static void release_decoder(void)
{
	atomic_flag_clear(&decoding);
}

static struct request_slot *lookup_frame(int frame)
{
	if (frame < 1)
		return NULL;
	struct request_slot *slot = streaming ? &pipeline[(frame - 1) % depth] : &single;
	return slot->frame == frame ? slot : NULL;
}

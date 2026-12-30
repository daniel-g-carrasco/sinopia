// SPDX-License-Identifier: GPL-3.0-or-later
/* AIDL V3 callback decoding for outstanding requests.
 * Only transaction-local numbers and fixed classes leave the reader.
 * Never print metadata, descriptors, timestamps or the original parcel.
 */
static bool get(const AParcel *p, int32_t *n)
{
	return AParcel_readInt32(p, n) == STATUS_OK;
}

static bool expect(const AParcel *p, int32_t n)
{
	int32_t value;
	return get(p, &value) && value == n;
}

static bool object(const AParcel *p, int32_t *end)
{
	if (!expect(p, 1))
		return false;
	int32_t start = AParcel_getDataPosition(p), length;
	if (!get(p, &length) || length < 4 || length > AParcel_getDataSize(p) - start)
		return false;
	*end = start + length;
	return true;
}

static bool skip_to(const AParcel *p, int32_t end)
{
	return AParcel_getDataPosition(p) <= end && AParcel_setDataPosition(p, end) == STATUS_OK;
}

static bool skip_object(const AParcel *p)
{
	int32_t end;
	return object(p, &end) && skip_to(p, end);
}

static bool callback_event(const char *event, bool accepted)
{
	if (!streaming || !accepted)
		fprintf(stderr, "callback: %s\n", event);
	return accepted;
}

/* NativeHandle is a sized parcelable with two arrays. A null graphics
 * handle is encoded as two empty arrays, not a null parcelable. */
static bool handle_empty(const AParcel *p, int32_t limit, bool *empty)
{
	int32_t end, fds;
	if (!object(p, &end) || end > limit || !get(p, &fds) || fds < 0)
		return false;
	*empty = !fds && expect(p, 0);
	return skip_to(p, end);
}

/* In direct mode the in-flight key is (frameNumber, streamId).
 * Samsung sends zero for the result ID. We also accept our own ID,
 * never an unrelated one. Managed returns must name the supplied ID. */
static bool receive_buffer(const AParcel *p, int32_t limit, int32_t frame, bool unused)
{
	int32_t end, stream, release, count, status;
	int64_t id;
	bool empty;
	int fd = -1;
	if (!object(p, &end) || end > limit || !get(p, &stream) ||
	    AParcel_readInt64(p, &id) != STATUS_OK || !handle_empty(p, end, &empty) ||
	    !get(p, &status) || AParcel_getDataPosition(p) > end)
		return callback_event("output parcel rejected", false);

	bool managed = atomic_load(&shot.managed);
	struct request_slot *slot = unused ? &single : lookup_frame(frame);
	if (!slot)
		return callback_event("output frame rejected", false);
	if (!streaming || status)
		fprintf(stderr, "callback data: %s frame=%d stream=%d expected=%d received=%lld status=%d handle=%s\n",
		unused ? "return" : "output", frame, stream, slot->buffer_id, (long long)id, status,
		empty ? "empty" : "present");
	if (status != 0)
		return callback_event(status == 1 ? "HAL buffer error" : "unknown buffer status", false);
	if (stream != slot->stream)
		return callback_event("output stream rejected", false);
	if (!atomic_load(&slot->supplied))
		return callback_event("output not supplied", false);
	if (id != slot->buffer_id && (id != 0 || managed || unused))
		return callback_event("output buffer ID rejected", false);
	if (unused)
		return callback_event("unused buffer returned", false);
	if (!empty || !handle_empty(p, end, &empty) || !empty)
		return callback_event("output handle rejected", false);
	if (!object(p, &release) || release > end || !get(p, &count) ||
	    (count != 0 && count != 1) ||
	    (count && (AParcel_readParcelFileDescriptor(p, &fd) != STATUS_OK || fd < 0)))
		return callback_event("release fence rejected", false);
	int pending = -2;
	if (!expect(p, 0) || !skip_to(p, release) || !skip_to(p, end) ||
	    !atomic_compare_exchange_strong(&slot->fence, &pending, fd)) {
		if (fd >= 0)
			close(fd);
		return callback_event("output trailer or duplicate rejected", false);
	}
	return callback_event("output accepted", true);
}

static bool buffer_request(const AParcel *p)
{
	struct request_slot *slot = &single;
	int32_t end, stream, count;
	if (!expect(p, 1) || !object(p, &end) || !get(p, &stream) || !get(p, &count) || !skip_to(p, end))
		return false;
	fprintf(stderr, "callback data: request stream=%d count=%d expected=%d\n", stream, count, slot->buffer_id);
	return stream == slot->stream && count == 1 && atomic_load(&shot.managed) &&
	       atomic_load(&shot.submitted) && !atomic_exchange(&slot->supplied, true);
}

static bool read_notification(const AParcel *p, bool *failed)
{
	int32_t tag, end, frame;
	if (!expect(p, 1) || !get(p, &tag) || !object(p, &end) || !get(p, &frame))
		return callback_event("notification parcel rejected", false);
	if (tag == 0) {
		/* ErrorMsg. Device errors may have no corresponding request. */
		int32_t stream, code;
		if (!get(p, &stream) || !get(p, &code) || !skip_to(p, end))
			return callback_event("error parcel rejected", false);
		fprintf(stderr, "callback data: error frame=%d stream=%d code=%d\n", frame, stream, code);
		*failed = true;
		const char *event;
		switch (code) {
		case 1: event = "HAL device error"; break;
		case 2: event = "HAL request error"; break;
		case 3: event = "HAL result error"; break;
		case 4: event = "HAL output error"; break;
		default: event = "unknown HAL error"; break;
		}
		callback_event(event, false);
		return true; /* Consume the remaining notifications in this batch. */
	}
	struct request_slot *slot = lookup_frame(frame);
	if (!streaming && tag == 1)
		fprintf(stderr, "callback data: shutter frame=%d\n", frame);
	int64_t timestamp;
	if (tag != 1 || !slot || AParcel_readInt64(p, &timestamp) != STATUS_OK ||
	    timestamp <= 0 || !skip_to(p, end) || atomic_exchange(&slot->shutter, true))
		return callback_event("shutter rejected", false);
	return callback_event("shutter accepted", true);
}

static bool read_events(const AParcel *p, bool notify)
{
	bool failed = false;
	int32_t count;
	if (!get(p, &count) || count < 1 || count > 64)
		return callback_event("event count rejected", false);
	for (int32_t i = 0; i < count; ++i) {
		if (notify) {
			if (!read_notification(p, &failed))
				return false;
			continue;
		}
		int64_t fmq;
		int32_t end, frame, outputs;
		if (!object(p, &end) || !get(p, &frame))
			return callback_event("result parcel rejected", false);
		struct request_slot *slot = lookup_frame(frame);
		if (!slot)
			return callback_event("result frame rejected", false);
		if (AParcel_readInt64(p, &fmq) != STATUS_OK || fmq < 0 ||
		    !read_states(slot, p, fmq, end) ||
		    !get(p, &outputs) || (outputs != 0 && outputs != 1))
			return callback_event("result parcel rejected", false);
		if (outputs) {
			if (!receive_buffer(p, end, frame, false))
				return false;
		} else if (!streaming) {
			fprintf(stderr, "callback data: metadata frame=%d\n", frame);
		}
		int32_t partial = 0;
		if (!skip_object(p) || !get(p, &partial) || partial < 0 ||
		    partial > shot.partials || !expect(p, 0) || !skip_to(p, end))
			return callback_event("result trailer rejected", false);
		if (partial == shot.partials && atomic_exchange(&slot->complete, true))
			return callback_event("result trailer rejected", false);
		if (!outputs)
			callback_event("result without output", true);
	}
	return !failed;
}

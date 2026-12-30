// SPDX-License-Identifier: GPL-3.0-or-later
/* Camera device V3 result metadata. Per-frame partials, synchronous
 * byte queue, no physical camera streams. Allow-listed numeric results only. */
#include <sys/mman.h>

static struct {
	_Atomic uint64_t *read, *write;
	uint8_t *bytes;
	size_t capacity;
} results;

static void open_result_queue(void)
{
	const char *step = "result queue";
	AParcel *p = call(shot.session, SESSION_RESULTS, request(shot.session), step);
	int32_t end, n, limit, offset[4], fd, quantum, flags;
	int64_t length[4];
	require(object(p, &end) && get(p, &n) && (n == 3 || n == 4), step);
	for (int i = 0; i < n; ++i) {
		require(object(p, &limit) && limit <= end && expect(p, 0) && get(p, &offset[i]) &&
			offset[i] >= 0 && AParcel_readInt64(p, &length[i]) == STATUS_OK &&
			length[i] > 0 && length[i] <= 16 * MAX_METADATA && skip_to(p, limit), step);
	}
	require(object(p, &limit) && limit <= end && expect(p, 1) &&
		AParcel_readParcelFileDescriptor(p, &fd) == STATUS_OK && fd >= 0 &&
		expect(p, 0) && skip_to(p, limit) && get(p, &quantum) && quantum == 1 &&
		get(p, &flags) && skip_to(p, end), step);
	AParcel_delete(p);
	/* AYH3 uses a single memfd. Do not reset counters owned by the producer. */
	off_t bytes = lseek(fd, 0, SEEK_END);
	require(bytes > 0 && bytes <= 32 * MAX_METADATA && length[0] == 8 && length[1] == 8, step);
	for (int i = 0; i < n; ++i)
		require(!(offset[i] % 8) && offset[i] + length[i] <= bytes &&
			(!i || offset[i] >= offset[i-1] + length[i-1]), step);
	uint8_t *base = mmap(NULL, bytes, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
	close(fd);
	require(base != MAP_FAILED, step);
	results.read = (void *)(base + offset[0]);
	results.write = (void *)(base + offset[1]);
	results.bytes = base + offset[2];
	results.capacity = length[2];
	fputs("result queue: ready\n", stderr);
}

static bool queue_read(int8_t *out, size_t count)
{
	if (!results.capacity || count > results.capacity)
		return false;
	uint64_t read = atomic_load(results.read), written = atomic_load(results.write);
	if (written - read > results.capacity || written - read < count)
		return false;
	size_t start = read % results.capacity;
	size_t first = results.capacity - start;
	if (first > count)
		first = count;
	memcpy(out, results.bytes + start, first);
	memcpy(out + first, results.bytes, count - first);
	atomic_store(results.read, read + count);
	return true;
}

static void result_state(const camera_metadata_t *metadata, uint32_t tag, atomic_int *state)
{
	camera_metadata_ro_entry_t entry;
	if (find_camera_metadata_ro_entry(metadata, tag, &entry) == 0 &&
	    entry.type == TYPE_BYTE && entry.count == 1)
		atomic_store(state, entry.data.u8[0]);
}

/* Result keys can arrive in different partials of the same request.
 * Missing values stay -1 and are never carried to the next frame. */
static void reset_result(void)
{
	current->ae = current->af = current->awb = current->noise = current->edge = current->iso = -1;
	current->has_compensation = false;
	current->timestamp = current->exposure = current->duration = -1;
}

static void result_time(const camera_metadata_t *metadata, uint32_t tag, atomic_llong *value)
{
	camera_metadata_ro_entry_t e;
	if (!find_camera_metadata_ro_entry(metadata, tag, &e) && e.type == TYPE_INT64 && e.count == 1)
		*value = e.data.i64[0];
}

static char result_row[320];
/* Preserve the last completed preview separately from final result states. */
static char metering_states[48], highlight_choice[64];

static void report_result(void)
{
	char ev[32] = "";
	if (current->has_compensation)
		snprintf(ev, sizeof(ev), " EV_steps=%d", current->compensation);
	int n = snprintf(result_row, sizeof(result_row), "capture result: frame=%d exposure_ns=%lld ISO=%d duration_ns=%lld "
		"AE=%d AF=%d AWB=%d NR=%d edge=%d timestamp_ns=%lld%s%s%s\n",
		current->frame, current->exposure, current->iso, current->duration, current->ae, current->af,
		current->awb, current->noise, current->edge, current->timestamp, ev, metering_states, highlight_choice);
	require(n > 0 && (size_t)n < sizeof(result_row), "capture result");
	fputs(result_row, stderr);
}

static bool read_states(struct request_slot *slot, const AParcel *p, int64_t fmq, int32_t end)
{
	int32_t limit, count;
	if (fmq > MAX_METADATA || !object(p, &limit) || limit > end)
		return false;
	int32_t start = AParcel_getDataPosition(p);
	if (!get(p, &count) || count < 0 || count > MAX_METADATA || (count && fmq))
		return false;
	if (!fmq && !count)
		return skip_to(p, limit);
	struct metadata_bytes raw = {0};
	bool ok;
	if (fmq) {
		raw.size = fmq;
		raw.bytes = malloc(raw.size);
		ok = raw.bytes && queue_read(raw.bytes, raw.size);
	} else {
		ok = AParcel_setDataPosition(p, start) == STATUS_OK &&
		     AParcel_readByteArray(p, &raw, metadata_space) == STATUS_OK;
	}
	const camera_metadata_t *metadata = (const camera_metadata_t *)raw.bytes;
	ok = ok && skip_to(p, limit) && raw.size >= 48 &&
	     validate_camera_metadata_structure(metadata, &raw.size) == 0;
	if (ok) {
		result_state(metadata, ANDROID_CONTROL_AE_STATE, &slot->ae);
		result_state(metadata, ANDROID_CONTROL_AF_STATE, &slot->af);
		result_state(metadata, ANDROID_CONTROL_AWB_STATE, &slot->awb);
		result_state(metadata, ANDROID_NOISE_REDUCTION_MODE, &slot->noise);
		result_state(metadata, ANDROID_EDGE_MODE, &slot->edge);
		result_time(metadata, ANDROID_SENSOR_EXPOSURE_TIME, &slot->exposure);
		result_time(metadata, ANDROID_SENSOR_FRAME_DURATION, &slot->duration);
		result_time(metadata, ANDROID_SENSOR_TIMESTAMP, &slot->timestamp);
		camera_metadata_ro_entry_t e;
		if (!find_camera_metadata_ro_entry(metadata, ANDROID_SENSOR_SENSITIVITY, &e) &&
		    e.type == TYPE_INT32 && e.count == 1)
			slot->iso = e.data.i32[0];
		if (!find_camera_metadata_ro_entry(metadata, ANDROID_CONTROL_AE_EXPOSURE_COMPENSATION, &e) &&
		    e.type == TYPE_INT32 && e.count == 1) {
			slot->compensation = e.data.i32[0];
			slot->has_compensation = true;
		}
	}
	free(raw.bytes);
	return ok;
}

/* Insert missing byte controls into a copy with space for two triggers. */
static void set_control(camera_metadata_t *metadata, uint32_t tag, uint8_t value)
{
	camera_metadata_entry_t entry;
	if (!find_camera_metadata_entry(metadata, tag, &entry)) {
		require(entry.type == TYPE_BYTE && entry.count == 1, "focus control");
		entry.data.u8[0] = value;
	} else {
		require(!add_camera_metadata_entry(metadata, tag, &value, 1), "focus control");
	}
}

/* Byte and single int32 entries fit inline. Reserve three new entries. */
static camera_metadata_t *editable_settings(struct metadata_bytes *raw)
{
	const camera_metadata_t *original = (const camera_metadata_t *)raw->bytes;
	camera_metadata_t *copy = allocate_camera_metadata(get_camera_metadata_entry_count(original) + 3,
							 get_camera_metadata_data_count(original));
	require(copy && !append_camera_metadata(copy, original), "focus settings");
	free(raw->bytes);
	raw->bytes = (int8_t *)copy;
	raw->size = get_camera_metadata_size(copy);
	require(raw->size <= MAX_METADATA, "focus settings");
	return copy;
}

static camera_metadata_t *apply_controls(struct metadata_bytes *raw, struct camera_size camera)
{
	if (!camera.ev_override && camera.noise < 0 && camera.edge < 0)
		return (camera_metadata_t *)raw->bytes;
	camera_metadata_t *copy = editable_settings(raw);
	if (camera.ev_override) {
		camera_metadata_entry_t e;
		uint32_t tag = ANDROID_CONTROL_AE_EXPOSURE_COMPENSATION;
		if (find_camera_metadata_entry(copy, tag, &e))
			require(!add_camera_metadata_entry(copy, tag, &camera.compensation, 1), "EV setting");
		else {
			require(e.type == TYPE_INT32 && e.count == 1, "EV setting");
			e.data.i32[0] = camera.compensation;
		}
		fprintf(stderr, "request EV steps=%d\n", camera.compensation);
	}
	if (camera.noise >= 0)
		set_control(copy, ANDROID_NOISE_REDUCTION_MODE, camera.noise);
	if (camera.edge >= 0)
		set_control(copy, ANDROID_EDGE_MODE, camera.edge);
	return copy;
}

static void focus_settings(struct metadata_bytes *raw, bool start)
{
	camera_metadata_t *copy = editable_settings(raw);
	if (shot.autofocus) {
		set_control(copy, ANDROID_CONTROL_AF_MODE, ANDROID_CONTROL_AF_MODE_AUTO);
		set_control(copy, ANDROID_CONTROL_AF_TRIGGER, start ? ANDROID_CONTROL_AF_TRIGGER_START :
								 ANDROID_CONTROL_AF_TRIGGER_IDLE);
	}
	set_control(copy, ANDROID_CONTROL_AE_PRECAPTURE_TRIGGER, start ?
		    ANDROID_CONTROL_AE_PRECAPTURE_TRIGGER_START : ANDROID_CONTROL_AE_PRECAPTURE_TRIGGER_IDLE);
}

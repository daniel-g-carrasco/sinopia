// SPDX-License-Identifier: GPL-3.0-or-later
/* Bounded Android camera.device AIDL V3 capture. Included by the private NDK client. */
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdatomic.h>
#include <time.h>

enum {
	DEVICE_SUPPORTS = FIRST_CALL_TRANSACTION + 3,
	DEVICE_OPEN = FIRST_CALL_TRANSACTION + 4,
	SESSION_CLOSE = FIRST_CALL_TRANSACTION,
	SESSION_CONFIGURE = FIRST_CALL_TRANSACTION + 1,
	SESSION_DEFAULT = FIRST_CALL_TRANSACTION + 2,
	SESSION_FLUSH = FIRST_CALL_TRANSACTION + 3,
	SESSION_RESULTS = FIRST_CALL_TRANSACTION + 5,
	SESSION_CAPTURE = FIRST_CALL_TRANSACTION + 7,
	SESSION_CONFIGURE_V2 = FIRST_CALL_TRANSACTION + 11,
	NOTIFY = FIRST_CALL_TRANSACTION,
	RESULT = FIRST_CALL_TRANSACTION + 1,
	REQUEST_BUFFERS = FIRST_CALL_TRANSACTION + 2,
	RETURN_BUFFERS = FIRST_CALL_TRANSACTION + 3,
	STREAM_ID = 0, JPEG_STREAM = 1,
	BLOB = ANDROID_SCALER_AVAILABLE_FORMATS_BLOB, JFIF = 0x08c20000,
	READ_OFTEN = 3, CAMERA_WRITE = 1 << 17, PROTECTED_CONTENT = 1 << 14,
};

/* AOSP 15 libnativewindow C ABI. Resolve inside the vendor namespace so
 * GraphicBuffer uses the same vendor libui, Binder and mapper as the HAL.
 */
struct buffer_desc {
	uint32_t width, height, layers, format;
	uint64_t usage;
	uint32_t stride, reserved;
	uint64_t reserved64;
};

struct handle {
	int version, fds, ints, data[];
};

static struct {
	int (*allocate)(const struct buffer_desc *, void **);
	const struct handle *(*handle)(const void *);
	int (*lock)(void *, uint64_t, int, const void *, struct planes *);
	int (*lock_blob)(void *, uint64_t, int, const void *, void **);
	int (*unlock)(void *, int *);
	void (*release)(void *);
} window;

static void load_window(void)
{
	void *lib = dlopen("/trial/vendor/libnativewindow.so", RTLD_NOW | RTLD_LOCAL);
	require(lib != NULL, "native window library");
	window.allocate = dlsym(lib, "AHardwareBuffer_allocate");
	window.handle = dlsym(lib, "AHardwareBuffer_getNativeHandle");
	window.lock = dlsym(lib, "AHardwareBuffer_lockPlanes");
	window.lock_blob = dlsym(lib, "AHardwareBuffer_lock");
	window.unlock = dlsym(lib, "AHardwareBuffer_unlock");
	window.release = dlsym(lib, "AHardwareBuffer_release");
	require(window.allocate && window.handle && window.lock && window.unlock && window.release,
		"native window symbols");
}

#include "camera-slots.h"

static struct {
	AIBinder *session;
	atomic_bool submitted, managed, failed;
	bool autofocus;
	int partials, max_buffers;
} shot;

static bool put(AParcel *p, int32_t n)
{
	return AParcel_writeInt32(p, n) == STATUS_OK;
}

static bool put64(AParcel *p, int64_t n)
{
	return AParcel_writeInt64(p, n) == STATUS_OK;
}

/* Non-null parcelables carry a presence flag, then a size including
 * the size field. Unions instead carry their tag after the flag.
 */
static bool begin(AParcel *p, int32_t *start)
{
	if (!put(p, 1))
		return false;
	*start = AParcel_getDataPosition(p);
	return put(p, 0);
}

static bool finish(AParcel *p, int32_t start)
{
	int32_t end = AParcel_getDataPosition(p);
	return end >= start && AParcel_setDataPosition(p, start) == STATUS_OK &&
	       put(p, end - start) && AParcel_setDataPosition(p, end) == STATUS_OK;
}

static bool write_handle(AParcel *p, bool include)
{
	int32_t start;
	if (!begin(p, &start) || !put(p, include ? current->fds : 0))
		return false;
	if (include) {
		const struct handle *h = current->handle;
		for (uint32_t i = 0; i < current->fds; ++i)
			if (AParcel_writeParcelFileDescriptor(p, h->data[i]) != STATUS_OK)
				return false;
		if (AParcel_writeInt32Array(p, h->data + h->fds, current->ints) != STATUS_OK)
			return false;
	} else if (!put(p, 0)) {
		return false;
	}
	return finish(p, start);
}

static bool write_buffer(AParcel *p, int32_t stream, bool include, bool cached)
{
	int32_t start;
	return begin(p, &start) && put(p, stream) && put64(p, include || cached ? current->buffer_id : 0) &&
	       write_handle(p, include) && put(p, 0) && write_handle(p, false) &&
	       write_handle(p, false) && finish(p, start);
}

static bool read_states(struct request_slot *slot, const AParcel *p, int64_t fmq, int32_t end);
#include "camera-callback.h"
#include "camera-focus.h"

static binder_status_t device_event(AIBinder *binder, transaction_code_t code,
				    const AParcel *in, AParcel *out)
{
	if (code < NOTIFY || code > RETURN_BUFFERS)
		return STATUS_UNKNOWN_TRANSACTION;
	(void)binder;
	binder_status_t status = reply_ok(out);
	if (status != STATUS_OK)
		return status;
	if (code == REQUEST_BUFFERS) {
		int32_t start;
		if (!buffer_request(in)) {
			callback_event("buffer request rejected", false);
			atomic_store(&shot.failed, true);
			return put(out, 3) && put(out, 0) ? STATUS_OK : STATUS_BAD_VALUE;
		}
		/* OK, one StreamBufferRet, union tag buffers, one buffer. */
		if (put(out, 0) && put(out, 1) && begin(out, &start) && put(out, STREAM_ID) &&
		    put(out, 1) && put(out, 1) && put(out, 1) &&
		    write_buffer(out, STREAM_ID, true, false) && finish(out, start)) {
			callback_event("managed buffer supplied", true);
			return STATUS_OK;
		}
		callback_event("buffer reply failed", false);
		atomic_store(&shot.failed, true);
		return STATUS_BAD_VALUE;
	}
	if (code == RETURN_BUFFERS) {
		/* No frame number on returnStreamBuffers. The single supplied
		 * buffer came back unused and cannot complete our request. */
		if (expect(in, 1))
			receive_buffer(in, AParcel_getDataSize(in), -1, true);
		else
			callback_event("return count rejected", false);
		atomic_store(&shot.failed, true);
	} else {
		/* Keep FMQ consumption and the complete parcel batch together. */
		acquire_decoder();
		if (!read_events(in, code == NOTIFY))
			atomic_store(&shot.failed, true);
		release_decoder();
	}
	return STATUS_OK;
}

static void phase(const char *name)
{
	/* Private clock sample for ordering driver events against flush.
	 * The report exports only the phase name. */
	struct timespec now;
	if (clock_gettime(CLOCK_MONOTONIC, &now) == 0)
		fprintf(stderr, "phase clock %s %lld\n", name,
			(long long)now.tv_sec * 1000000 + now.tv_nsec / 1000);
	fprintf(stderr, "frame step: %s\n", name);
	/* A single append on the inherited descriptor orders markers with
	 * provider messages, even when a failed transaction ends in _exit.
	 */
	dprintf(STDOUT_FILENO, "\n[trial phase %s]\n", name);
}

static bool session_command(transaction_code_t command, const char *step)
{
	AParcel *out = transact(shot.session, command, prepare(shot.session, step), step);
	if (!out)
		return false;
	AParcel_delete(out);
	fprintf(stderr, "session command: %s OK\n", step);
	return true;
}

static void stop_session(void)
{
	on_error = NULL;
	if (streaming)
		fprintf(stderr, "video requested=%d emitted=%d missing=%d\n",
			video_requested, video_emitted, video_requested-video_emitted);
	phase("shutdown");
	fprintf(stderr, "session peer: %s\n", AIBinder_isAlive(shot.session) ? "not known dead" : "dead");
	bool flushed = !shot.submitted || session_command(SESSION_FLUSH, "flush");
	bool closed = session_command(SESSION_CLOSE, "session close");
	AIBinder_decStrong(shot.session);
	shot.session = NULL;
	require(closed, "session close");
	require(flushed, "flush");
}

static volatile sig_atomic_t stopping;
static bool starting_session;

static void stop_requested(int signal_number)
{
	(void)signal_number;
	stopping = 1;
}

static void check_stop(void)
{
	require(!stopping && access("/trial/camera-control/stop", F_OK) < 0 &&
		(!starting_session || access("/trial/requests/stop", F_OK) < 0), "stop requested");
}

static void open_session(AIBinder *device)
{
	AIBinder_Class *events = AIBinder_Class_define("android.hardware.camera.device.ICameraDeviceCallback",
						     create_callback, destroy_callback, device_event);
	AIBinder *listener = AIBinder_new(events, NULL);
	require(listener != NULL, "callback binder");
	AIBinder_markVintfStability(listener);
	const char *step = "open session";
	AParcel *input = prepare(device, step);
	require(input != NULL, step);
	require(AParcel_writeStrongBinder(input, listener) == STATUS_OK, "callback handle");
	check_stop();
	AParcel *out = call(device, DEVICE_OPEN, input, step);
	require(AParcel_readStrongBinder(out, &shot.session) == STATUS_OK && shot.session &&
		AIBinder_associateClass(shot.session, interface("android.hardware.camera.device.ICameraDeviceSession")),
		"session binder");
	on_error = stop_session;
	AParcel_delete(out);
	AIBinder_decStrong(listener);
}

static void report_setting(const camera_metadata_t *metadata, uint32_t tag, const char *name)
{
	camera_metadata_ro_entry_t entry;
	if (find_camera_metadata_ro_entry(metadata, tag, &entry) == 0 &&
	    entry.type == TYPE_BYTE && entry.count == 1)
		fprintf(stderr, "request %s=%u\n", name, (unsigned)entry.data.u8[0]);
}

static struct metadata_bytes capture_settings(struct camera_size camera, bool still)
{
	enum { PREVIEW = 1, STILL_CAPTURE = 2 };
	AParcel *input = request(shot.session);
	fprintf(stderr, "request template: %s\n", still ? "STILL_CAPTURE" : "PREVIEW");
	require(put(input, still ? STILL_CAPTURE : PREVIEW), "default request template");
	struct metadata_bytes raw = read_metadata(call(shot.session, SESSION_DEFAULT, input, "default request"));
	camera_metadata_t *metadata = apply_controls(&raw, camera);
	camera_metadata_entry_t entry;
	if (find_camera_metadata_entry(metadata, ANDROID_FLASH_MODE, &entry) == 0) {
		require(entry.type == TYPE_BYTE && entry.count == 1, "flash metadata");
		entry.data.u8[0] = ANDROID_FLASH_MODE_OFF;
	} else {
		require(!camera.flash, "flash setting missing");
	}
	require(find_camera_metadata_entry(metadata, ANDROID_CONTROL_AE_MODE, &entry) == 0 &&
		entry.type == TYPE_BYTE && entry.count == 1, "auto exposure");
	entry.data.u8[0] = ANDROID_CONTROL_AE_MODE_ON;
	if (camera.video) {
		require(camera.fps_min && !find_camera_metadata_entry(metadata,
			ANDROID_CONTROL_AE_TARGET_FPS_RANGE, &entry) && entry.type == TYPE_INT32 && entry.count == 2, "video fps");
		entry.data.i32[0] = camera.fps_min;
		entry.data.i32[1] = camera.fps_max;
		fprintf(stderr, "video target fps=%d..%d\n", camera.fps_min, camera.fps_max);
	}
	if (camera.jpeg && still) {
		require(!find_camera_metadata_entry(metadata, ANDROID_JPEG_ORIENTATION, &entry) &&
			entry.type == TYPE_INT32 && entry.count == 1, "JPEG rotation");
		entry.data.i32[0] = camera.rotation;
		/* No thumbnail stream or scaler node. */
		if (!find_camera_metadata_entry(metadata, ANDROID_JPEG_THUMBNAIL_SIZE, &entry)) {
			require(entry.type == TYPE_INT32 && entry.count == 2, "JPEG thumbnail");
			entry.data.i32[0] = entry.data.i32[1] = 0;
		}
		fprintf(stderr, "JPEG rotation requested=%d\n", camera.rotation);
	}
	report_setting(metadata, ANDROID_CONTROL_CAPTURE_INTENT, "intent");
	report_setting(metadata, ANDROID_NOISE_REDUCTION_MODE, "noise reduction");
	report_setting(metadata, ANDROID_EDGE_MODE, "edge");
	return raw;
}

static int stream_count(struct camera_size camera)
{
	return camera.jpeg ? 2 : 1;
}

static AParcel *stream_config(AIBinder *binder, struct camera_size camera, const char *step)
{
	AParcel *p = prepare(binder, step);
	if (!p)
		return NULL;
	int32_t config, stream, params;
	int32_t pixel_mode = 0;
	/* Normal mode, no physical routing, no group, standard dynamic range,
	 * default use case and colour space. No input or session parameters.
	 */
	int streams = stream_count(camera);
	require(begin(p, &config) && put(p, streams), step);
	for (int id = 0; id < streams; ++id) {
		bool blob = id == JPEG_STREAM;
		require(begin(p, &stream) && put(p, id) && put(p, 0) &&
			put(p, blob ? camera.native.width : camera.yuv.width) &&
			put(p, blob ? camera.native.height : camera.yuv.height) &&
			put(p, blob ? BLOB : YUV_420_888) && put64(p, READ_OFTEN) &&
			put(p, blob ? JFIF : 0) && put(p, 0) && AParcel_writeString(p, "", 0) == STATUS_OK &&
			put(p, blob ? camera.jpeg_max : 0) && put(p, -1) &&
			AParcel_writeInt32Array(p, &pixel_mode, 1) == STATUS_OK &&
			put64(p, 1) && put64(p, 0) && put(p, -1) && finish(p, stream), step);
	}
	require(put(p, 0) && begin(p, &params) && put(p, 0) && finish(p, params) &&
		put(p, 1) && AParcel_writeBool(p, false) == STATUS_OK && put64(p, 0) &&
		finish(p, config), "configure parcel");
	return p;
}

/* Probe the same parcel before opening. Some HALs do not implement
 * this query, so keep its outcome distinct from configureStreams.
 */
static void check_combination(AIBinder *device, struct camera_size camera)
{
	const char *step = "stream support";
	AParcel *out = transact(device, DEVICE_SUPPORTS, stream_config(device, camera, step), step);
	bool supported = false;
	const char *result = "unknown";
	if (out) {
		if (AParcel_readBool(out, &supported) == STATUS_OK)
			result = supported ? "yes" : "no";
		AParcel_delete(out);
	}
	fprintf(stderr, "stream combination: %s\n", result);
	require(!camera.full_requested || supported, "stream combination unsupported");
}

static void configure(struct camera_size camera, uint64_t usage[2])
{
	const char *step = "configure streams";
	AParcel *p = stream_config(shot.session, camera, step);
	bool v2 = camera.management == ANDROID_INFO_SUPPORTED_BUFFER_MANAGEMENT_VERSION_SESSION_CONFIGURABLE;
	fprintf(stderr, "stream method: %s\n", v2 ? "configureStreamsV2" : "configureStreams");
	AParcel *out = call(shot.session, v2 ? SESSION_CONFIGURE_V2 : SESSION_CONFIGURE, p, step);
	fputs("session command: configure streams OK\n", stderr);
	int32_t end, outer = AParcel_getDataSize(out), count, dataspace;
	char physical[1];
	int64_t producer, consumer;
	bool offline, managed;
	int streams = stream_count(camera);
	require((!v2 || object(out, &outer)) && expect(out, streams), "stream response");
	for (int i = 0; i < streams; ++i) {
		int32_t id;
		require(object(out, &end) && end <= outer && get(out, &id) && id >= 0 && id < streams &&
			!usage[id] && expect(out, id == JPEG_STREAM ? BLOB : YUV_420_888) &&
			AParcel_readInt64(out, &producer) == STATUS_OK &&
			AParcel_readInt64(out, &consumer) == STATUS_OK && get(out, &count) && count > 0 &&
			get(out, &dataspace) && AParcel_readString(out, physical, empty_space) == STATUS_OK &&
			AParcel_readBool(out, &offline) == STATUS_OK && AParcel_readBool(out, &managed) == STATUS_OK &&
			skip_to(out, end) && !((producer | consumer) & PROTECTED_CONTENT), "stream response");
		shot.managed = v2 ? managed :
			camera.management == ANDROID_INFO_SUPPORTED_BUFFER_MANAGEMENT_VERSION_HIDL_DEVICE_3_5;
		require(!(camera.still || camera.burst > 1) || !shot.managed, "focus requires direct buffers");
		if (id == STREAM_ID)
			shot.max_buffers = count;
		usage[id] = producer | consumer | READ_OFTEN | CAMERA_WRITE;
	}
	AParcel_delete(out);
}

/* Only the public transport prefix belongs in the Binder native handle.
 * AIMapper version 5 starts with importBuffer, freeBuffer, getTransportSize.
 */
struct mapper_prefix {
	int version;
	void (*import_buffer)(void);
	void (*free_buffer)(void);
	int (*transport)(const struct handle *, uint32_t *, uint32_t *);
};

static const struct mapper_prefix *check_mapper(void *handle)
{
	require(handle != NULL, "dlopen mapper");
	const struct mapper_prefix *table = NULL;
	int (*load)(const struct mapper_prefix **) = dlsym(handle, "AIMapper_loadIMapper");
	require(load && !load(&table) && table && table->version == 5 && table->transport,
		"load stable mapper V5");
	return table;
}

static void allocate_output(struct image_size size, uint64_t usage)
{
	struct buffer_desc desc = {
		.width = size.width, .height = size.height, .layers = 1,
		.format = current->stream == JPEG_STREAM ? BLOB : YUV_420_888, .usage = usage,
	};
	require(window.allocate(&desc, &current->buffer) == 0 && current->buffer, "allocate output");
	const struct handle *h = window.handle(current->buffer);
	require(h && h->version == sizeof(*h) && h->fds > 0 && h->fds <= 32 &&
		h->ints >= 0 && h->ints <= 1024, "buffer handle");
	const struct mapper_prefix *table = check_mapper(dlopen(CAMERA_MAPPER, RTLD_NOW | RTLD_LOCAL));
	require(!table->transport(h, &current->fds, &current->ints) && current->fds > 0 &&
		current->fds <= (uint32_t)h->fds && current->ints <= (uint32_t)h->ints, "buffer handle transport");
	current->handle = h;
}

static void submit(struct metadata_bytes settings, bool cached)
{
	AParcel *p = request(shot.session);
	int32_t capture, metadata;
	bool direct = !atomic_load(&shot.managed);
	require(put(p, 1) && begin(p, &capture) && put(p, current->frame) && put64(p, 0) &&
		begin(p, &metadata) && AParcel_writeByteArray(p, settings.bytes, settings.size) == STATUS_OK &&
		finish(p, metadata) && write_buffer(p, -1, false, false) && put(p, 0) && put(p, 0) &&
		put(p, 1) && write_buffer(p, current->stream, direct && !cached, cached) && put(p, 0) &&
		finish(p, capture) && put(p, 0), "capture parcel");

	check_stop();
	if (!streaming || current->frame == 1)
		fprintf(stderr, "buffer route: %s\n", direct ? "direct" : "managed");
	atomic_store(&current->supplied, direct);
	shot.submitted = true;
	AParcel *out = call(shot.session, SESSION_CAPTURE, p, "capture request");
	require(expect(out, 1), "request count");
	AParcel_delete(out);
}

static int64_t monotonic_ms(void)
{
	struct timespec now;
	require(!clock_gettime(CLOCK_MONOTONIC, &now), "focus clock");
	return (int64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}


static void wait_result(int64_t deadline)
{
	for (int remaining = streaming ? 10000 : 1000; remaining; --remaining) {
		check_stop();
		require(!atomic_load(&shot.failed), "callback error");
		require(!deadline || monotonic_ms() < deadline, "preview callback timeout");
		if (current->shutter && current->fence != -2 && current->complete)
			return;
		usleep(streaming ? 1000 : 10000);
	}
	require(false, "result timeout");
}

static void write_all(int fd, const uint8_t *bytes, size_t size)
{
	size_t done = 0;
	while (done < size) {
		ssize_t n = write(fd, bytes + done, size - done);
		if (n <= 0)
			break;
		done += n;
	}
	require(done == size, "save frame");
}

static void save_private(const char *path, const uint8_t *bytes, size_t size)
{
	int fd = open(path, O_WRONLY | O_CLOEXEC | O_CREAT | O_EXCL | O_NOFOLLOW, 0600);
	require(fd >= 0, "frame directory");
	write_all(fd, bytes, size);
	require(close(fd) == 0, "save frame");
}

#include "camera-session.h"

static void wait_fence(int64_t deadline)
{
	int fd = atomic_load(&current->fence);
	if (fd >= 0) {
		struct pollfd fence = {.fd = fd, .events = POLLIN};
		int64_t left = deadline ? deadline - monotonic_ms() : 2000;
		require(left > 0, "preview fence timeout");
		int ready = poll(&fence, 1, left < 2000 ? (int)left : 2000);
		close(fd);
		require(ready == 1 && fence.revents == POLLIN, "fence timeout or error");
	}
}

#include "camera-highlights.h"

static int highlight_meter(struct camera_size camera)
{
	struct planes planes = {0};
	require(!window.lock(current->buffer, READ_OFTEN, -1, NULL, &planes), "lock metering");
	int ppm = planes.count == 3 ? clipped_ppm(camera.yuv, planes.plane[0]) : -1;
	require(!window.unlock(current->buffer, NULL) && ppm >= 0, "metering layout");
	int value = protect_highlights(ppm);
	if (value < camera.ev_min)
		value = camera.ev_min;
	snprintf(highlight_choice, sizeof(highlight_choice), " clip_ppm=%d chosen_steps=%d", ppm, value);
	return value;
}

static void next_request(void)
{
	current->shutter = false;
	current->fence = -2;
	current->complete = false;
	reset_result();
	++current->frame;
}

static void converge(struct metadata_bytes preview, struct metadata_bytes *still, struct camera_size camera)
{
	bool automatic = !camera.ev_override && camera.ev_range && camera.tenth_ev;
	int settle = 0;
	int64_t deadline = monotonic_ms() + FOCUS_SECONDS * 1000;
	current->ae = current->af = -1;
	focus_settings(&preview, true);
	for (int i = 0; i < FOCUS_MAX_FRAMES; ++i) {
		check_stop();
		/* Stop issuing previews at the deadline. Drain the last one before
		 * reusing its buffer. A missing callback or fence remains fatal. */
		if (i && monotonic_ms() >= deadline)
			break;
		submit(preview, i != 0);
		int64_t drain = deadline + 2000;
		wait_result(drain);
		wait_fence(drain);
		int ae = current->ae, af = current->af;
		snprintf(metering_states, sizeof(metering_states), " meter_AE=%d meter_AF=%d", ae, af);
		fprintf(stderr, "metering frame=%d AE=%d AF=%d\n", (int)current->frame, ae, af);
		bool exposed = ae == ANDROID_CONTROL_AE_STATE_CONVERGED || ae == ANDROID_CONTROL_AE_STATE_LOCKED;
		if (automatic && (exposed || i + 1 == FOCUS_MAX_FRAMES || monotonic_ms() >= deadline)) {
			automatic = false;
			camera.compensation = highlight_meter(camera);
			camera.ev_override = true;
			apply_controls(still, camera);
			if (camera.compensation) {
				apply_controls(&preview, camera);
				settle = 3;
			}
		} else if (settle) {
			--settle;
		}
		next_request();
		bool missed = shot.autofocus && af == ANDROID_CONTROL_AF_STATE_NOT_FOCUSED_LOCKED;
		if (!settle && exposed && (!shot.autofocus || missed || af == ANDROID_CONTROL_AF_STATE_FOCUSED_LOCKED)) {
			free(preview.bytes);
			fputs(missed ? "metering: focus missed, capturing\n" : "metering: converged\n", stderr);
			return;
		}
		if (!i)
			focus_settings(&preview, false);
	}
	free(preview.bytes);
	fputs("metering: limit reached, capturing\n", stderr);
}

static void save_jpeg(struct camera_size camera, int index)
{
	int32_t capacity = camera.jpeg_max;
	void *address = NULL;
	require(window.lock_blob && !window.lock_blob(current->buffer, READ_OFTEN, -1, NULL, &address)
		&& address, "lock JPEG");
	const uint8_t *bytes = address;
	/* AIDL CameraBlob at the end of the gralloc BLOB, two 32-bit fields. */
	int32_t header[2];
	memcpy(header, bytes + capacity - sizeof(header), sizeof(header));
	int32_t length = header[1];
	require(header[0] == 0xff && length >= 4 && length <= capacity - 8 &&
		bytes[0] == 0xff && bytes[1] == 0xd8 && bytes[length-2] == 0xff && bytes[length-1] == 0xd9,
		"JPEG payload");
	char path[64] = "/trial/frame/frame.jpg";
	if (camera.resident)
		snprintf(path, sizeof(path), "/trial/frame/frame-%02d.jpg", index + 1);
	save_private(path, bytes, length);
	require(!window.unlock(current->buffer, NULL), "unlock JPEG");
	window.release(current->buffer);
	fprintf(stderr, "JPEG %dx%d bytes=%d\n", camera.native.width, camera.native.height, length);
}

static struct image read_yuv(struct image_size size, uint32_t *stride)
{
	struct planes planes = {0};
	require(window.lock(current->buffer, READ_OFTEN, -1, NULL, &planes) == 0, "lock planes");
	struct image image = pack_image(size, &planes);
	int unlocked = window.unlock(current->buffer, NULL);
	*stride = planes.plane[0].row;
	require(unlocked == 0, "unlock buffer");
	require(image.bytes != NULL, "planes layout");
	check_stop();
	/* Test before formatting. Even a single differing Y sample is nonuniform. */
	if (image.variance == 0) {
		bool zero = true;
		for (size_t i = 0; i < image.size && zero; ++i)
			zero = image.bytes[i] == 0;
		fprintf(stderr, "frame rejected: zero luma variance, all planes zero=%s\n", zero ? "yes" : "no");
		free(image.bytes);
		if (on_error)
			on_error();
		_exit(42);
	}
	return image;
}

static void save_image(struct camera_size camera, int index)
{
	struct image_size size = camera.yuv;
	uint32_t stride;
	struct image image = read_yuv(size, &stride);
	window.release(current->buffer);
	char info[64];
	int length = snprintf(info, sizeof(info), "%s %d %dx%d\n", camera.facing, camera.orientation,
			      size.width, size.height);
	require(length > 0 && (size_t)length < sizeof(info), "frame metadata");
	if (!index)
		save_private("/trial/frame/frame.info", (const uint8_t *)info, (size_t)length);
	char path[64] = "/trial/frame/frame.i420";
	if (camera.burst > 1)
		snprintf(path, sizeof(path), "/trial/frame/frame-%02d.i420", index + 1);
	save_private(path, image.bytes, image.size);
	free(image.bytes);
	fprintf(stderr, "I420 %dx%d stride=%u bytes=%zu mean=%.3f variance=%.3f\n", size.width, size.height,
	       stride, image.size, image.mean, image.variance);
}

static void save_output(struct camera_size camera, int index)
{
	if (camera.jpeg)
		save_jpeg(camera, index);
	else
		save_image(camera, index);
}

#include "camera-video.h"

static void capture_frame(AIBinder *device, struct camera_size camera)
{
	require(camera.yuv.width > 0, "YUV stream unavailable");
	require(signal(SIGTERM, stop_requested) != SIG_ERR && signal(SIGINT, stop_requested) != SIG_ERR,
		"stop handler");
	load_window();
	fprintf(stderr, "advertised YUV_420_888 output: %dx%d\n", camera.yuv.width, camera.yuv.height);
	phase("checking");
	starting_session = camera.resident;
	check_stop();
	check_combination(device, camera);
	check_stop();
	phase("opening");
	open_session(device);
	phase("settings");
	struct metadata_bytes settings = capture_settings(camera, camera.still);
	struct metadata_bytes preview = {0};
	shot.partials = camera.partials;
	shot.autofocus = camera.auto_focus;
	open_result_queue();
	reset_result();
	if (camera.still) {
		preview = capture_settings(camera, false);
		focus_settings(&settings, false);
	}
	check_stop();
	phase("configuring");
	uint64_t usage[2] = {0};
	configure(camera, usage);
	check_stop();
	phase("allocating");
	struct image_size final_size = camera.jpeg ? (struct image_size){camera.jpeg_max, 1} : camera.yuv;
	if (camera.video) {
		starting_session = false;
		capture_stream(camera, settings, usage[STREAM_ID]);
		return;
	}
	allocate_output(camera.yuv, usage[STREAM_ID]);
	if (camera.still) {
		phase("metering");
		converge(preview, &settings, camera);
		check_stop();
		/* A stale preview must never pass as the final photograph. */
		window.release(current->buffer);
		++current->buffer_id;
		phase("allocating");
		current->stream = camera.jpeg ? JPEG_STREAM : STREAM_ID;
		allocate_output(final_size, usage[current->stream]);
	}
	starting_session = false;
	/* Keep one request in flight and defer packing until the last
	 * exposure of each command, including a resident burst. */
	_Static_assert(SESSION_MAX_SHOTS >= 8, "storage for the largest burst");
	void *frames[SESSION_MAX_SHOTS];
	char rows[SESSION_MAX_SHOTS][sizeof(result_row)];
	int completed = 0;
	bool interrupted = false;
	int64_t until = camera.resident ? session_clock() + SESSION_MAX_SECONDS * 1000 : 0;
	int64_t last = 0;
	while (completed < camera.burst) {
		check_stop();
		int first = completed;
		int count = camera.resident ? session_request(first, until) : camera.burst;
		if (!count)
			break;
		require(count > 0 && count <= camera.burst - first && (!camera.jpeg || count == 1), "capture count");
		while (completed < first + count) {
			check_stop();
			if (completed) {
				next_request();
				++current->buffer_id;
				allocate_output(final_size, usage[current->stream]);
			}
			if (camera.resident && !session_active(until, until)) {
				window.release(current->buffer);
				current->buffer = NULL;
				interrupted = true;
				break;
			}
			phase("submitting");
			submit(settings, false);
			phase("waiting");
			wait_result(0);
			wait_fence(0);
			check_stop();
			report_result();
			if (camera.burst > 1)
				require(current->timestamp > last, "burst timestamp");
			last = current->timestamp;
			frames[completed] = current->buffer;
			if (camera.resident)
				memcpy(rows[completed], result_row, sizeof(result_row));
			++completed;
		}
		if (!camera.resident)
			break;
		phase("reading");
		for (int i = first; i < completed; ++i) {
			current->buffer = frames[i];
			save_output(camera, i);
			session_publish(i, rows[i]);
		}
		if (interrupted)
			break;
	}
	free(settings.bytes);
	phase("closing");
	stop_session();
	require(!atomic_load(&shot.failed), "callback shutdown error");
	if (camera.resident) {
		if (!completed && current->buffer)
			window.release(current->buffer);
		require(!interrupted, "session command interrupted");
		fprintf(stderr, "session complete count=%d\n", completed);
		return;
	}
	phase("reading");
	for (int i = 0; i < completed; ++i) {
		check_stop();
		current->buffer = frames[i];
		save_output(camera, i);
	}
}

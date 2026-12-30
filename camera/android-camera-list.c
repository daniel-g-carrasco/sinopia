// SPDX-License-Identifier: GPL-3.0-or-later
/* AYH3 Binder NDK client. Static metadata and bounded private capture. */
#include <android/binder_ibinder.h>
#include <android/binder_process.h>
#include <android/binder_stability.h>
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <system/camera_metadata.h>
#include <unistd.h>
#include "camera-image.h"

/* The platform NDK manager header also has LLNDK build annotations. */
extern AIBinder *AServiceManager_checkService(const char *instance);
extern void *AServiceManager_openDeclaredPassthroughHal(const char *interface,
						      const char *instance, int flags);

enum {
	ALLOCATOR_GET_MAPPER_SUFFIX = FIRST_CALL_TRANSACTION + 3,
	PROVIDER_SET_CALLBACK = FIRST_CALL_TRANSACTION,
	PROVIDER_VENDOR_TAGS = FIRST_CALL_TRANSACTION + 1,
	PROVIDER_GET_IDS = FIRST_CALL_TRANSACTION + 2,
	PROVIDER_GET_DEVICE = FIRST_CALL_TRANSACTION + 3,
	DEVICE_GET_CHARACTERISTICS = FIRST_CALL_TRANSACTION,
	CALLBACK_PHYSICAL_STATUS = FIRST_CALL_TRANSACTION + 2,
	MAX_CAMERAS = 32,
	MAX_NAME = 256,
	MAX_METADATA = 1024 * 1024,
};

static void (*on_error)(void);

static void require(bool passed, const char *step)
{
	if (!passed) {
		fprintf(stderr, "camera query failed: %s\n", step);
		if (on_error)
			on_error();
		_exit(1);
	}
}

static void *create_callback(void *data)
{
	return data;
}

static void destroy_callback(void *data)
{
	(void)data;
}

static binder_status_t reply_ok(AParcel *out)
{
	AStatus *status = AStatus_newOk();
	binder_status_t result = AParcel_writeStatusHeader(out, status);
	AStatus_delete(status);
	return result;
}

static binder_status_t callback(AIBinder *binder, transaction_code_t code,
				const AParcel *in, AParcel *out)
{
	(void)binder;
	(void)in;
	if (code < FIRST_CALL_TRANSACTION || code > CALLBACK_PHYSICAL_STATUS)
		return STATUS_UNKNOWN_TRANSACTION;
	return reply_ok(out);
}

static AIBinder_Class *interface(const char *descriptor)
{
	return AIBinder_Class_define(descriptor, create_callback, destroy_callback, callback);
}

static AParcel *prepare(AIBinder *binder, const char *step)
{
	AParcel *input = NULL;
	binder_status_t rc = AIBinder_prepareTransaction(binder, &input);
	if (rc != STATUS_OK) {
		fprintf(stderr, "binder failure: %s prepare=%d\n", step, (int)rc);
		return NULL;
	}
	return input;
}

static AParcel *request(AIBinder *binder)
{
	AParcel *input = prepare(binder, "transaction");
	require(input != NULL, "prepare transaction");
	return input;
}

/* One status decoder for queries, configuration and best-effort cleanup.
 * Only call() invokes the error handler. Cleanup must still try close.
 */
static AParcel *transact(AIBinder *binder, transaction_code_t code, AParcel *input, const char *step)
{
	if (!input)
		return NULL;
	AParcel *output = NULL;
	AStatus *status = NULL;
	binder_status_t rc = AIBinder_transact(binder, code, &input, &output, 0);
	if (rc != STATUS_OK) {
		fprintf(stderr, "binder failure: %s transport=%d\n", step, (int)rc);
	} else if ((rc = AParcel_readStatusHeader(output, &status)) != STATUS_OK) {
		fprintf(stderr, "binder failure: %s header=%d\n", step, (int)rc);
	} else if (AStatus_isOk(status)) {
		AStatus_delete(status);
		return output;
	} else {
		binder_exception_t exception = AStatus_getExceptionCode(status);
		fprintf(stderr, "binder failure: %s exception=%d\n", step, (int)exception);
		if (exception == EX_SERVICE_SPECIFIC)
			fprintf(stderr, "binder failure: %s service=%d\n", step,
				(int)AStatus_getServiceSpecificError(status));
		else if (exception == EX_TRANSACTION_FAILED)
			fprintf(stderr, "binder failure: %s transport=%d\n", step,
				(int)AStatus_getStatus(status));
	}
	if (status)
		AStatus_delete(status);
	if (output)
		AParcel_delete(output);
	return NULL;
}

static AParcel *call(AIBinder *binder, transaction_code_t code, AParcel *input, const char *step)
{
	AParcel *output = transact(binder, code, input, step);
	require(output != NULL, step);
	return output;
}

struct names {
	int32_t count;
	char name[MAX_CAMERAS][MAX_NAME];
};

struct metadata_bytes {
	int8_t *bytes;
	size_t size;
};

static bool string_space(void *data, int32_t length, char **buffer)
{
	if (length <= 1 || length > MAX_NAME)
		return false;
	*buffer = data;
	return true;
}

static bool empty_space(void *data, int32_t length, char **buffer)
{
	*buffer = data;
	return length == 1;
}

static bool ids_space(void *data, int32_t length)
{
	struct names *names = data;
	if (length < 0 || length > MAX_CAMERAS)
		return false;
	names->count = length;
	return true;
}

static bool id_space(void *data, size_t index, int32_t length, char **buffer)
{
	struct names *names = data;
	return index < (size_t)names->count && string_space(names->name[index], length, buffer);
}

static bool metadata_space(void *data, int32_t length, int8_t **buffer)
{
	struct metadata_bytes *metadata = data;
	if (length <= 0 || length > MAX_METADATA)
		return false;
	metadata->size = (size_t)length;
	metadata->bytes = malloc(metadata->size);
	*buffer = metadata->bytes;
	return *buffer != NULL;
}

struct camera_size {
	struct image_size yuv, native;
	int32_t orientation;
	bool ev_range, ev_override, tenth_ev;
	int32_t compensation, noise, edge;
	unsigned noise_modes, edge_modes;
	int32_t ev_min, ev_max;
	int32_t fps_min, fps_max, pipeline_depth;
	bool video, resident, logical, flash, full_yuv, full_blob, full_requested, still, jpeg, auto_focus;
	int32_t jpeg_max, partials, rotation, burst;
	int management;
	const char *facing;
	int32_t width;
	int32_t height;
};

#include "camera-quality.h"
#include "camera-video-profile.h"

static void consider_streams(const camera_metadata_t *metadata, uint32_t tag,
			     struct camera_size *camera, bool report)
{
	camera_metadata_ro_entry_t entry;
	if (find_camera_metadata_ro_entry(metadata, tag, &entry) != 0)
		return;
	require(entry.type == TYPE_INT32 && entry.count % 4 == 0, "stream configurations");
	for (size_t i = 0; i < entry.count; i += 4) {
		int32_t width = entry.data.i32[i + 1];
		int32_t height = entry.data.i32[i + 2];
		if (entry.data.i32[i + 3] != ANDROID_SCALER_AVAILABLE_STREAM_CONFIGURATIONS_OUTPUT ||
		    width <= 0 || height <= 0)
			continue;
		if (report)
			fprintf(stderr, "quality output %s %u %d %d\n",
				tag == ANDROID_SCALER_AVAILABLE_STREAM_CONFIGURATIONS ? "default" : "maximum",
				(unsigned)entry.data.i32[i], width, height);
		if (tag == ANDROID_SCALER_AVAILABLE_STREAM_CONFIGURATIONS) {
			int format = entry.data.i32[i];
			if (format == YUV_420_888)
				consider_yuv(&camera->yuv, width, height);
			if (width == camera->native.width && height == camera->native.height) {
				camera->full_yuv |= format == YUV_420_888;
				camera->full_blob |= format == ANDROID_SCALER_AVAILABLE_FORMATS_BLOB;
			}
		}
		int64_t area = (int64_t)width * height;
		int64_t largest = (int64_t)camera->width * camera->height;
		if (area > largest || (area == largest && width > camera->width)) {
			camera->width = width;
			camera->height = height;
		}
	}
}

static struct metadata_bytes read_metadata(AParcel *result)
{
	int32_t present, size;
	require(AParcel_readInt32(result, &present) == STATUS_OK && present == 1, "metadata present");
	int32_t start = AParcel_getDataPosition(result);
	struct metadata_bytes raw = {0};
	require(AParcel_readInt32(result, &size) == STATUS_OK && size >= 8 &&
		size <= AParcel_getDataSize(result) - start &&
		AParcel_readByteArray(result, &raw, metadata_space) == STATUS_OK &&
		AParcel_getDataPosition(result) <= start + size, "metadata parcel");
	AParcel_delete(result);

	require(raw.size >= 48 &&
		validate_camera_metadata_structure((camera_metadata_t *)raw.bytes, &raw.size) == 0,
		"metadata structure");
	return raw;
}

static struct camera_size characteristics(AIBinder *device, const char *id, bool report)
{
	struct metadata_bytes raw = read_metadata(call(device, DEVICE_GET_CHARACTERISTICS,
						      request(device), "characteristics"));
	const camera_metadata_t *metadata = (const camera_metadata_t *)raw.bytes;
	camera_metadata_ro_entry_t facing;
	require(find_camera_metadata_ro_entry(metadata, ANDROID_LENS_FACING, &facing) == 0 &&
		facing.type == TYPE_BYTE && facing.count == 1, "lens metadata");
	struct camera_size camera = {.management = -1};
	camera_metadata_ro_entry_t entry;
	require(find_camera_metadata_ro_entry(metadata, ANDROID_SENSOR_ORIENTATION, &entry) == 0 &&
		entry.type == TYPE_INT32 && entry.count == 1, "sensor orientation");
	camera.orientation = entry.data.i32[0];
	require(camera.orientation >= 0 && camera.orientation < 360 && camera.orientation % 90 == 0,
		"sensor orientation");
	require(find_camera_metadata_ro_entry(metadata, ANDROID_REQUEST_AVAILABLE_CAPABILITIES, &entry) == 0 &&
		entry.type == TYPE_BYTE, "camera capabilities");
	camera.logical = memchr(entry.data.u8, ANDROID_REQUEST_AVAILABLE_CAPABILITIES_LOGICAL_MULTI_CAMERA,
				entry.count) != NULL;
	if (!find_camera_metadata_ro_entry(metadata, ANDROID_INFO_SUPPORTED_BUFFER_MANAGEMENT_VERSION, &entry)) {
		require(entry.type == TYPE_BYTE && entry.count == 1 && entry.data.u8[0] <= 1, "stream response");
		camera.management = entry.data.u8[0];
	}
	camera.partials = 1;
	if (!find_camera_metadata_ro_entry(metadata, ANDROID_REQUEST_PARTIAL_RESULT_COUNT, &entry) &&
	    entry.type == TYPE_INT32 && entry.count == 1)
		camera.partials = entry.data.i32[0];
	if (!find_camera_metadata_ro_entry(metadata, ANDROID_JPEG_MAX_SIZE, &entry) &&
	    entry.type == TYPE_INT32 && entry.count == 1)
		camera.jpeg_max = entry.data.i32[0];
	if (!find_camera_metadata_ro_entry(metadata, ANDROID_REQUEST_PIPELINE_MAX_DEPTH, &entry) &&
	    entry.type == TYPE_BYTE && entry.count == 1)
		camera.pipeline_depth = entry.data.u8[0];
	camera.auto_focus = !find_camera_metadata_ro_entry(metadata, ANDROID_CONTROL_AF_AVAILABLE_MODES, &entry) &&
		entry.type == TYPE_BYTE && memchr(entry.data.u8, ANDROID_CONTROL_AF_MODE_AUTO, entry.count);
	camera.flash = find_camera_metadata_ro_entry(metadata, ANDROID_FLASH_INFO_AVAILABLE, &entry) != 0 ||
		       entry.type != TYPE_BYTE || entry.count != 1 || entry.data.u8[0] != 0;
	switch (facing.data.u8[0]) {
	case ANDROID_LENS_FACING_FRONT: camera.facing = "front"; break;
	case ANDROID_LENS_FACING_BACK: camera.facing = "rear"; break;
	case ANDROID_LENS_FACING_EXTERNAL: camera.facing = "external"; break;
	default: require(false, "lens facing");
	}
	if (!id[1] && id[0] >= '0' && id[0] <= '2')
		camera.native = native_sizes[id[0] - '0'];
	control_limits(metadata, &camera);
	if (report)
		quality_info(metadata, id, &camera);
	if (report)
		fprintf(stderr, "quality pipeline_depth %d\n", camera.pipeline_depth);
	if (!find_camera_metadata_ro_entry(metadata, ANDROID_CONTROL_AE_AVAILABLE_TARGET_FPS_RANGES, &entry) &&
	    entry.type == TYPE_INT32 && entry.count % 2 == 0) {
		for (size_t i = 0; i < entry.count; i += 2) {
			int low = entry.data.i32[i], high = entry.data.i32[i+1];
			if (report)
				fprintf(stderr, "quality fps %d %d\n", low, high);
			consider_fps(&camera, low, high);
		}
	}
	consider_streams(metadata, ANDROID_SCALER_AVAILABLE_STREAM_CONFIGURATIONS, &camera, report);
	consider_streams(metadata, ANDROID_SCALER_AVAILABLE_STREAM_CONFIGURATIONS_MAXIMUM_RESOLUTION, &camera, report);
	free(raw.bytes);
	require(camera.width > 0, "maximum advertised output size");
	return camera;
}

#include "camera-frame.h"

/* Provider-wide AIDL VendorTagSection[]. Skip individual VendorTag objects. */
static bool sections(const AParcel *p)
{
	int32_t n, total = 0;
	if (!get(p, &n) || n < 0 || n > 1024)
		return false;
	for (int i = 0; i < n; ++i) {
		char name[MAX_NAME] = {0};
		int32_t end, count;
		if (!object(p, &end) || AParcel_readString(p, name, string_space) != STATUS_OK ||
		    !get(p, &count) || count < 0 || count > 65536 - total || !skip_to(p, end))
			return false;
		total += count;
		if (strspn(name, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.") == strlen(name))
			fprintf(stderr, "quality section %s\n", name);
	}
	fprintf(stderr, "quality vendor_total %d\n", total);
	return true;
}

static int list_cameras(AIBinder *provider, bool frame)
{
	char spec[64] = {0}, *selection = spec;
	char *wanted_id = NULL, *controls = NULL;
	bool still = false, full = false, jpeg = false, resident = false, video = false;
	int burst = 1, angle = 0;
	if (frame) {
		int fd = open("/trial/camera-selection", O_RDONLY | O_CLOEXEC);
		require(fd >= 0 && read(fd, spec, sizeof(spec) - 1) > 0, "camera selection");
		close(fd);
		/* Count and quarter turns (JPEG rotation or expected video sensor mount). */
		require(spec[0] && strchr("1248", spec[0]) && spec[1] >= '0' &&
			spec[1] <= '3' && spec[2] == '/', "camera selection options");
		burst = spec[0] - '0';
		angle = (spec[1] - '0') * 90;
		selection += 3;
		resident = !strncmp(selection, "live/", 5);
		if (resident)
			selection += 5;
		video = !strncmp(selection, "video/", 6);
		if (video) {
			selection += 6;
			video_selection(&selection);
		}
		jpeg = !strncmp(selection, "jpeg/", 5);
		if (jpeg)
			selection += 5;
		still = !strncmp(selection, "still/", 6);
		if (still)
			selection += 6;
		full = !strncmp(selection, "full/", 5);
		if (full)
			selection += 5;
		controls = strchr(selection, ',');
		if (controls)
			*controls++ = 0;
		wanted_id = strchr(selection, ':');
		if (wanted_id)
			*wanted_id++ = 0;
	}
	AIBinder *chosen = NULL;
	struct camera_size info = {0};
	require(AIBinder_associateClass(provider, interface("android.hardware.camera.provider.ICameraProvider")),
		"camera provider interface");
	AIBinder *listener = AIBinder_new(interface("android.hardware.camera.provider.ICameraProviderCallback"), NULL);
	require(listener != NULL, "create provider callback");
	AIBinder_markVintfStability(listener);
	ABinderProcess_startThreadPool();
	AParcel *input = request(provider);
	require(AParcel_writeStrongBinder(input, listener) == STATUS_OK, "write provider callback");
	AParcel_delete(call(provider, PROVIDER_SET_CALLBACK, input, "set provider callback"));

	struct names names = {0};
	AParcel *result = call(provider, PROVIDER_GET_IDS, request(provider), "camera ID list");
	require(AParcel_readStringArray(result, &names, ids_space, id_space) == STATUS_OK, "read camera IDs");
	AParcel_delete(result);
	if (!frame)
		printf("cameras: %d\n", names.count);
	fflush(stdout);

	AIBinder_Class *device_class = interface("android.hardware.camera.device.ICameraDevice");
	bool front = false, rear = false;
	for (int32_t i = 0; i < names.count; ++i) {
		input = request(provider);
		require(AParcel_writeString(input, names.name[i], strlen(names.name[i])) == STATUS_OK, "write camera ID");
		result = call(provider, PROVIDER_GET_DEVICE, input, "camera device interface");
		AIBinder *device = NULL;
		require(AParcel_readStrongBinder(result, &device) == STATUS_OK && device &&
			AIBinder_associateClass(device, device_class), "camera device binder");
		AParcel_delete(result);
		const char *id = strrchr(names.name[i], '/');
		id = id ? id + 1 : names.name[i];
		require(*id && strlen(id) <= 5 && strspn(id, "0123456789") == strlen(id), "camera ID");
		struct camera_size camera = characteristics(device, id, !frame);
		if (!frame)
			printf("%s: %dx%d id=%s orientation=%d logical=%s\n", camera.facing, camera.width,
			       camera.height, id, camera.orientation, camera.logical ? "yes" : "no");
		if (frame && !strcmp(camera.facing, selection) && (!wanted_id || !strcmp(wanted_id, id))) {
			require(!chosen, "camera selection ambiguous");
			fprintf(stderr, "selected camera: %s id=%s orientation=%d\n",
				camera.facing, id, camera.orientation);
			chosen = device;
			info = camera;
		} else {
			AIBinder_decStrong(device);
		}
		front |= strcmp(camera.facing, "front") == 0;
		rear |= strcmp(camera.facing, "rear") == 0;
	}
	if (!frame) {
		result = transact(provider, PROVIDER_VENDOR_TAGS, prepare(provider, "vendor tags"), "vendor tags");
		if (!result || !sections(result))
			fputs("quality vendor_total unavailable\n", stderr);
		if (result)
			AParcel_delete(result);
	}
	if (frame) {
		require(chosen && front && rear, "camera selection unavailable");
		select_controls(&info, controls);
		info.full_requested = full;
		info.still = still;
		info.jpeg = jpeg;
		info.video = video;
		if (video) {
			require(info.fps_min > 0, "video fps");
			require(info.pipeline_depth > 0, "video depth");
			require(resident && !full && !still && !jpeg && burst == 1 && info.native.width &&
				info.orientation == angle,
				"video profile");
		} else
			require(!resident || (still && full && burst == 1), "session profile");
		info.resident = resident;
		info.burst = resident ? SESSION_MAX_SHOTS : burst;
		info.rotation = jpeg ? angle : 0;
		require(info.partials > 0 && info.partials <= 32, "result count");
		require(!(still || full || burst > 1) || info.native.width, "camera selection profile");
		require(!still || info.auto_focus || !strcmp(info.facing, "front"), "focus unsupported");
		fprintf(stderr, "full size default mode: YUV=%s BLOB=%s\n",
			info.full_yuv ? "yes" : "no", info.full_blob ? "yes" : "no");
		if (jpeg) {
			require(full && still && burst == 1 &&
				info.full_blob && info.jpeg_max > 8 &&
				info.jpeg_max <= 64 * MAX_METADATA, "JPEG unsupported");
		} else if (info.full_requested) {
			require(info.full_yuv, "YUV full unavailable");
			info.yuv = info.native;
		}
		capture_frame(chosen, info);
		AIBinder_decStrong(chosen);
	}
	AIBinder_decStrong(listener);
	return front && rear ? 0 : 1;
}

static void allocator_mapper(AIBinder *allocator)
{
	require(AIBinder_associateClass(allocator, interface("android.hardware.graphics.allocator.IAllocator")),
		"allocator interface");
	AParcel *out = call(allocator, ALLOCATOR_GET_MAPPER_SUFFIX, request(allocator), "allocator mapper suffix");
	char suffix[MAX_NAME];
	require(AParcel_readString(out, suffix, string_space) == STATUS_OK &&
		strcmp(suffix, CAMERA_MAPPER_SUFFIX) == 0, "unexpected mapper suffix");
	AParcel_delete(out);
	check_mapper(AServiceManager_openDeclaredPassthroughHal("mapper", suffix, RTLD_NOW | RTLD_LOCAL));
	puts("mapper V5: loaded");
}

static int run(int argc, char **argv)
{
	require(argc == 3, "client arguments");
	if (strcmp(argv[1], "probe-mapper") == 0) {
		require(strcmp(argv[2], CAMERA_MAPPER) == 0, "mapper path");
		load_window();
		check_mapper(dlopen(CAMERA_MAPPER, RTLD_NOW | RTLD_LOCAL));
		puts("mapper V5: loaded");
		return 0;
	}
	bool check = strcmp(argv[1], "check") == 0;
	bool frame = !strcmp(argv[1], "frame") && !strcmp(argv[2], CAMERA_PROVIDER_SERVICE);
	bool list = strcmp(argv[1], "list") == 0 && strcmp(argv[2], CAMERA_PROVIDER_SERVICE) == 0;
	bool mapper = strcmp(argv[1], "mapper") == 0 && strcmp(argv[2], CAMERA_ALLOCATOR_SERVICE) == 0;
	require(frame || list || mapper || (check && (strcmp(argv[2], CAMERA_PROVIDER_SERVICE) == 0 ||
					    strcmp(argv[2], CAMERA_ALLOCATOR_SERVICE) == 0)), "service allowlist");
	AIBinder *binder = AServiceManager_checkService(argv[2]);
	require(binder != NULL, "service unavailable");
	int rc = 0;
	if (check)
		puts(argv[2]);
	else if (mapper)
		allocator_mapper(binder);
	else
		rc = list_cameras(binder, frame);
	AIBinder_decStrong(binder);
	return rc;
}

/* The AYH3 Android linker initialises Bionic before calling this entry. */
__attribute__((used)) void camera_main(void *stack)
{
	long *initial = stack;
	int rc = run((int)initial[0], (char **)(initial + 1));
	fflush(stdout);
	_exit(rc);
}

__asm__(".global _start\n_start:\n"
	"mov x0, sp\n"
	"bl camera_main\n"
	"brk #0\n");

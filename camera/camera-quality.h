// SPDX-License-Identifier: GPL-3.0-or-later
/* Static characteristics only. Never dump a metadata entry or vendor value. */
static void quality_modes(const camera_metadata_t *m, uint32_t tag, const char *key)
{
	camera_metadata_ro_entry_t e;
	fprintf(stderr, "quality %s", key);
	if (!find_camera_metadata_ro_entry(m, tag, &e) && e.type == TYPE_BYTE && e.count <= 256)
		for (size_t i = 0; i < e.count; ++i)
			fprintf(stderr, " %u", (unsigned)e.data.u8[i]);
	fputc('\n', stderr);
}

static unsigned processing_modes(const camera_metadata_t *m, uint32_t tag)
{
	camera_metadata_ro_entry_t e;
	unsigned mask = 0;
	if (!find_camera_metadata_ro_entry(m, tag, &e) && e.type == TYPE_BYTE)
		for (size_t i = 0; i < e.count; ++i)
			if (e.data.u8[i] <= 2)
				mask |= 1U << e.data.u8[i];
	return mask;
}

static int selected_mode(char code, unsigned modes)
{
	if (code == 'x')
		return -1;
	require(code >= '0' && code <= '2' && (modes & (1U << (code-'0'))), "processing mode unavailable");
	return code-'0';
}

static void select_controls(struct camera_size *camera, const char *spec)
{
	camera->noise = camera->edge = -1;
	if (!spec)
		return;
	require(strlen(spec) >= 3, "camera controls");
	camera->noise = selected_mode(*spec++, camera->noise_modes);
	camera->edge = selected_mode(*spec++, camera->edge_modes);
	if (!strcmp(spec, "x"))
		return;
	bool negative = *spec == '-';
	if (negative)
		++spec;
	require(*spec && strlen(spec) <= 10 && strspn(spec, "0123456789") == strlen(spec), "camera controls");
	int64_t steps = 0;
	while (*spec)
		steps = steps*10 + (*spec++-'0');
	if (negative)
		steps = -steps;
	require(camera->ev_range && steps >= camera->ev_min && steps <= camera->ev_max,
		"EV steps unavailable");
	camera->ev_override = true;
	camera->compensation = steps;
}

static void control_limits(const camera_metadata_t *m, struct camera_size *camera)
{
	camera->noise_modes = processing_modes(m, ANDROID_NOISE_REDUCTION_AVAILABLE_NOISE_REDUCTION_MODES);
	camera->edge_modes = processing_modes(m, ANDROID_EDGE_AVAILABLE_EDGE_MODES);
	camera_metadata_ro_entry_t e;
	if (!find_camera_metadata_ro_entry(m, ANDROID_CONTROL_AE_COMPENSATION_STEP, &e) &&
	    e.type == TYPE_RATIONAL && e.count == 1)
		camera->tenth_ev = e.data.r[0].numerator > 0 &&
			(int64_t)e.data.r[0].numerator * 10 == e.data.r[0].denominator;
	if (!find_camera_metadata_ro_entry(m, ANDROID_CONTROL_AE_COMPENSATION_RANGE, &e) &&
	    e.type == TYPE_INT32 && e.count == 2 && e.data.i32[0] <= 0 && e.data.i32[1] >= 0) {
		camera->ev_min = e.data.i32[0];
		camera->ev_max = e.data.i32[1];
		camera->ev_range = true;
	}
}

static void quality_info(const camera_metadata_t *m, const char *id, const struct camera_size *camera)
{
	fprintf(stderr, "quality camera %s %s\n", id, camera->facing);
	quality_modes(m, ANDROID_INFO_SUPPORTED_HARDWARE_LEVEL, "hardware");
	quality_modes(m, ANDROID_REQUEST_AVAILABLE_CAPABILITIES, "capabilities");
	quality_modes(m, ANDROID_NOISE_REDUCTION_AVAILABLE_NOISE_REDUCTION_MODES, "noise");
	quality_modes(m, ANDROID_EDGE_AVAILABLE_EDGE_MODES, "edge");
	quality_modes(m, ANDROID_HOT_PIXEL_AVAILABLE_HOT_PIXEL_MODES, "hot_pixel");
	quality_modes(m, ANDROID_SHADING_AVAILABLE_MODES, "shading");
	quality_modes(m, ANDROID_CONTROL_AE_AVAILABLE_MODES, "AE");
	quality_modes(m, ANDROID_CONTROL_AF_AVAILABLE_MODES, "AF");
	quality_modes(m, ANDROID_CONTROL_AWB_AVAILABLE_MODES, "AWB");
	quality_modes(m, ANDROID_CONTROL_AVAILABLE_SCENE_MODES, "scene");
	quality_modes(m, ANDROID_TONEMAP_AVAILABLE_TONE_MAP_MODES, "tonemap");
	camera_metadata_ro_entry_t e;
	if (camera->ev_range)
		fprintf(stderr, "quality EV_steps %d %d\n", camera->ev_min, camera->ev_max);
	if (!find_camera_metadata_ro_entry(m, ANDROID_CONTROL_AE_COMPENSATION_STEP, &e) &&
	    e.type == TYPE_RATIONAL && e.count == 1)
		fprintf(stderr, "quality EV_step %d %d\n", e.data.r[0].numerator, e.data.r[0].denominator);
	/* Each triple describes a profile, compatible profiles and latency.
	 * Export only the profile enum. */
	if (!find_camera_metadata_ro_entry(m, ANDROID_REQUEST_AVAILABLE_DYNAMIC_RANGE_PROFILES_MAP, &e) &&
	    e.type == TYPE_INT64 && e.count <= 36 && e.count % 3 == 0)
		for (size_t i = 0; i < e.count; i += 3)
			fprintf(stderr, "quality dynamic_range %lld\n", (long long)e.data.i64[i]);
	if (!find_camera_metadata_ro_entry(m, ANDROID_SENSOR_INFO_SENSITIVITY_RANGE, &e) &&
	    e.type == TYPE_INT32 && e.count == 2)
		fprintf(stderr, "quality ISO %d %d\n", e.data.i32[0], e.data.i32[1]);
	if (!find_camera_metadata_ro_entry(m, ANDROID_SENSOR_INFO_EXPOSURE_TIME_RANGE, &e) &&
	    e.type == TYPE_INT64 && e.count == 2)
		fprintf(stderr, "quality exposure_ns %lld %lld\n", (long long)e.data.i64[0], (long long)e.data.i64[1]);
	static const struct { uint32_t tag; const char *name; int type, count; } dng[] = {
		{ANDROID_SENSOR_COLOR_TRANSFORM1, "color1", TYPE_RATIONAL, 9},
		{ANDROID_SENSOR_COLOR_TRANSFORM2, "color2", TYPE_RATIONAL, 9},
		{ANDROID_SENSOR_FORWARD_MATRIX1, "forward1", TYPE_RATIONAL, 9},
		{ANDROID_SENSOR_FORWARD_MATRIX2, "forward2", TYPE_RATIONAL, 9},
		{ANDROID_SENSOR_CALIBRATION_TRANSFORM1, "calibration1", TYPE_RATIONAL, 9},
		{ANDROID_SENSOR_CALIBRATION_TRANSFORM2, "calibration2", TYPE_RATIONAL, 9},
		{ANDROID_SENSOR_BLACK_LEVEL_PATTERN, "black_level", TYPE_INT32, 4},
		{ANDROID_SENSOR_INFO_WHITE_LEVEL, "white_level", TYPE_INT32, 1},
	};
	for (size_t i = 0; i < sizeof(dng) / sizeof(*dng); ++i)
		fprintf(stderr, "quality %s %s\n", dng[i].name,
			!find_camera_metadata_ro_entry(m, dng[i].tag, &e) && e.type == dng[i].type &&
			e.count == (size_t)dng[i].count ? "yes" : "no");
	int vendor = 0;
	for (size_t i = 0; i < get_camera_metadata_entry_count(m); ++i)
		if (!get_camera_metadata_ro_entry(m, i, &e) && e.tag >= 0x80000000U)
			++vendor;
	fprintf(stderr, "quality vendor_static %d\n", vendor);
}

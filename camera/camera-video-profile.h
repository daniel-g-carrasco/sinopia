// SPDX-License-Identifier: GPL-3.0-or-later
/* Parsed once before enumerating devices. Only advertised pairs are eligible. */
static int video_seconds = SESSION_VIDEO_SECONDS, requested_min, requested_max;

static int video_number(char **cursor, int max)
{
	int n = 0;
	while (**cursor >= '0' && **cursor <= '9') {
		n = n * 10 + *(*cursor)++ - '0';
		require(n && n <= max, "video profile");
	}
	require(n > 0, "video profile");
	return n;
}

static void video_selection(char **cursor)
{
	video_seconds = video_number(cursor, SESSION_VIDEO_MAX_SECONDS);
	require(*(*cursor)++ == '/', "video profile");
	if (!strncmp(*cursor, "auto/", 5)) {
		*cursor += 5;
		return;
	}
	requested_min = video_number(cursor, SESSION_VIDEO_FPS);
	require(!strncmp(*cursor, "..", 2), "video fps");
	*cursor += 2;
	requested_max = video_number(cursor, SESSION_VIDEO_FPS);
	require(*(*cursor)++ == '/' && requested_min <= requested_max, "video fps");
}

static void consider_fps(struct camera_size *camera, int low, int high)
{
	if (low <= 0 || high < low || high > SESSION_VIDEO_FPS)
		return;
	if (requested_min ? low == requested_min && high == requested_max :
	    high > camera->fps_max || (high == camera->fps_max && low < camera->fps_min)) {
		camera->fps_min = low;
		camera->fps_max = high;
	}
}

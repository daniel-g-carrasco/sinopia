// SPDX-License-Identifier: GPL-3.0-or-later
/* The guest cannot write the command directory. Markers are single use.
 * Count suspend time as idle time even when CLOCK_MONOTONIC is paused. */
static int64_t session_clock(void)
{
	struct timespec now;
	require(!clock_gettime(CLOCK_BOOTTIME, &now), "session clock");
	return (int64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}

static bool session_active(int64_t until, int64_t idle)
{
	int64_t now = session_clock();
	if (!access("/trial/requests/stop", F_OK)) {
		fputs("session end stop\n", stderr);
		return false;
	}
	if (now >= until || now >= idle) {
		fprintf(stderr, "session end %s\n", now >= until ? "deadline" : "idle");
		return false;
	}
	return true;
}

static int session_request(int index, int64_t until)
{
	phase("idle");
	int64_t idle = session_clock() + SESSION_IDLE_SECONDS * 1000;
	if (!index)
		save_private("/trial/frame/ready", NULL, 0);
	while (session_active(until, idle)) {
		check_stop();
		require(!atomic_load(&shot.failed), "callback error");
		for (int n = 1; n <= SESSION_MAX_SHOTS - index; n *= 2) {
			char path[64];
			if (n == 1)
				snprintf(path, sizeof(path), "/trial/requests/shot-%02d", index + 1);
			else
				snprintf(path, sizeof(path), "/trial/requests/burst-%02d-%d", index + 1, n);
			if (!access(path, F_OK))
				return n;
		}
		usleep(25000);
	}
	return 0;
}

static void session_publish(int index, const char *row)
{
	char path[64];
	snprintf(path, sizeof(path), "/trial/frame/result-%02d", index + 1);
	save_private(path, (const uint8_t *)row, strlen(row));
}

// SPDX-License-Identifier: GPL-3.0-or-later
/* VM-only ordering experiment. No Android or TEE protocol, no device paths.
 * The initramfs supplies two partitions of its synthetic loop disk. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/major.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <time.h>
#include <unistd.h>

#include "vk-layout.h"

enum { DISK = 3, MODEL = 4, READ_ONLY = 5, EVIDENCE = 6 };
struct step {
	const char *name;
	int fd;
	off_t offset;
};
static const struct step steps[] = {
	{"model-reserve", MODEL, VK_COPY},
	{"model-primary", MODEL, 0},
	{"disk-primary", DISK, VK_FIRST},
	{"disk-reserve", DISK, VK_SECOND},
};

static int waiting(void)
{
	sigset_t set;
	if (sigpending(&set))
		return -1;
	return sigismember(&set, SIGTERM) || sigismember(&set, SIGALRM);
}

static int sequence(int stop, int late, int fail)
{
	unsigned char data[VK_RECORD], check[VK_RECORD];
	memset(data, 0x31 + stop + late + fail, sizeof(data));
	if (!stop)
		raise(SIGTERM);
	if (waiting()) {
		puts("before-start stopped 0");
		return stop == 0 ? 0 : 1;
	}

	/* A request or a missed deadline closes admission. Neither cancels I/O.
	 * The delayed acknowledgement models a busy service, not UFS timing. */
	dprintf(EVIDENCE, "begin %d\n", stop);
	if (late)
		ualarm(10000, 0);
	for (int i = 0; i < 4; i++) {
		const struct step *s = &steps[i];
		int fd = (fail && i == 2) ? READ_ONLY : s->fd;
		dprintf(EVIDENCE, "%d %d %s start\n", stop, i+1, s->name);
		ssize_t n = pwrite(fd, data, sizeof(data), s->offset);
		if (n != sizeof(data) || fsync(fd)) {
			int expected = fail && i == 2 && n == -1 && errno == EBADF;
			if (expected)
				dprintf(EVIDENCE, "%d %d %s rejected\n%d failure\n",
					stop, i+1, s->name, stop);
			printf("incomplete %d no-retry\n", i);
			return expected ? 0 : 1;
		}
		dprintf(EVIDENCE, "%d %d %s %s\n", stop, i+1, s->name,
			fd == MODEL ? "driver-ok" : "sync-ok");
		if (late && !i)
			usleep(50000);
		if (stop == i + 1)
			raise(SIGTERM);
		if (waiting())
			dprintf(EVIDENCE, "%d %s\n", stop, late ? "deadline" : "stop");
		if (pread(fd, check, sizeof(check), s->offset) != sizeof(check) ||
		    memcmp(check, data, sizeof(data)))
			return 1;
		dprintf(EVIDENCE, "%d %d %s %s\n", stop, i+1, s->name,
			fd == MODEL ? "ta-ok" : "readback-ok");
		printf("%s %d ack pending=%d\n", s->name, i + 1, waiting());
	}
	dprintf(EVIDENCE, "%d success\n", stop);
	puts("complete 4 idle");
	return fail || waiting() != (late || stop <= 4);
}

int main(void)
{
	struct stat a, b, ro;
	if (fstat(DISK, &a) || fstat(MODEL, &b) || fstat(READ_ONLY, &ro) ||
	    !S_ISBLK(a.st_mode) || !S_ISBLK(b.st_mode) || a.st_rdev == b.st_rdev ||
	    major(a.st_rdev) != LOOP_MAJOR || major(b.st_rdev) != LOOP_MAJOR ||
	    a.st_rdev != ro.st_rdev)
		return 1;
	sigset_t signals;
	sigemptyset(&signals);
	sigaddset(&signals, SIGTERM);
	sigaddset(&signals, SIGALRM);
	if (sigprocmask(SIG_BLOCK, &signals, NULL))
		return 1;
	for (int i = 0; i <= 7; i++) {
		printf("trial %d\n", i);
		if (sequence(i, i == 6, i == 7))
			return 1;
		if (i <= 4 || i == 6) {
			int sig;
			if (sigwait(&signals, &sig) || sig != (i == 6 ? SIGALRM : SIGTERM))
				return 1;
		}
	}
	return 0;
}

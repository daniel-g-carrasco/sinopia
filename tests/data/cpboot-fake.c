// SPDX-License-Identifier: GPL-3.0-or-later
/* Link-time substitutes for the four CP operations. No driver gets these calls. */
#define _DEFAULT_SOURCE
#include <endian.h>
#include <errno.h>
#include <inttypes.h>
#include <poll.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "../../modem/cpif.h"

static int call_number;
static uint32_t last_command;

static int number(const char *variable)
{
	const char *value = getenv(variable);

	return value ? atoi(value) : 0;
}

static const char *fault(void)
{
	if (++call_number != number("CPBOOT_FAIL_AT"))
		return "";
	const char *mode = getenv("CPBOOT_FAULT");

	return mode ? mode : "errno";
}

int __wrap_ioctl(int fd, unsigned long request, ...)
{
	unsigned long size = _IOC_SIZE(request);
	va_list ap;
	void *arg;

	(void)fd;
	va_start(ap, request);
	arg = va_arg(ap, void *);
	va_end(ap);
	printf("driver ioctl %08lx %lu", request, size);
	switch (request) {
	case CPIF_LOAD_CP_IMAGE: {
		struct cpif_image image;
		memcpy(&image, arg, sizeof(image));
		const unsigned char *data = (const unsigned char *)(uintptr_t)image.buffer;

		printf(" %" PRIu32 " %" PRIu32 " %" PRIu32 " %" PRIu32 " %" PRIu32 " %u %u",
		       image.total, image.destination, image.source, image.mode, image.length,
		       data[0], data[image.length - 1]);
		break;
	}
	case CPIF_REQ_SECURITY: {
		struct cpif_security security;
		memcpy(&security, arg, sizeof(security));
		printf(" %" PRIu32 " %" PRIu32 " %" PRIu32 " %" PRIu32,
		       security.mode, security.first, security.second, security.reserved);
		break;
	}
	case CPIF_START_CP_BOOTLOADER:
		printf(" %" PRIu32, *(const uint32_t *)arg);
		break;
	}
	putchar('\n');
	const char *mode = fault();

	if (strcmp(mode, "errno") == 0) {
		errno = EIO;
		return -1;
	}
	if (strcmp(mode, "positive") == 0)
		return 11;
	if (strcmp(mode, "other") == 0)
		return 5;
	return request == CPIF_GET_CP_STATUS ? number("CPBOOT_STATE") : 0;
}

ssize_t __wrap_write(int fd, const void *buf, size_t count)
{
	uint32_t word;

	(void)fd;
	if (count != sizeof(word)) {
		errno = EINVAL;
		return -1;
	}
	memcpy(&word, buf, sizeof(word));
	last_command = le32toh(word);
	printf("driver write %zu %04" PRIx32 "\n", count, last_command);
	const char *mode = fault();

	if (strcmp(mode, "errno") == 0) {
		errno = EIO;
		return -1;
	}
	return strcmp(mode, "short") == 0 ? 2 : (ssize_t)count;
}

int __wrap_poll(struct pollfd *fds, nfds_t count, int timeout)
{
	printf("driver poll %lu %d %d\n", (unsigned long)count, fds[0].events, timeout);
	const char *mode = fault();

	if (strcmp(mode, "errno") == 0) {
		errno = EIO;
		return -1;
	}
	if (strcmp(mode, "timeout") == 0)
		return 0;
	fds[0].revents = strcmp(mode, "hangup") == 0 ? POLLIN | POLLHUP : POLLIN;
	return 1;
}

ssize_t __wrap_read(int fd, void *buf, size_t count)
{
	uint32_t ack = last_command == CPIF_BOOT_DONE ? CPIF_BOOT_ACK : CPIF_FIN_ACK;
	const char *mode = fault();

	(void)fd;
	printf("driver read %zu\n", count);
	if (strcmp(mode, "errno") == 0) {
		errno = EIO;
		return -1;
	}
	if (count != sizeof(ack)) {
		errno = EINVAL;
		return -1;
	}
	ack = htole32(strcmp(mode, "wrong-ack") == 0 ? 0 : ack);
	memcpy(buf, &ack, sizeof(ack));
	return strcmp(mode, "short") == 0 ? 2 : (ssize_t)count;
}

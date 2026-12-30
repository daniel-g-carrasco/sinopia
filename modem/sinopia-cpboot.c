// SPDX-License-Identifier: GPL-3.0-or-later
/*
 * Plan or perform one cold start of the Sinopia modem through Samsung CPIF.
 * Usage: sinopia-cpboot check RADIO NV | boot [-n] DEVICE RADIO NV | status DEVICE
 * Build: aarch64-linux-gnu-gcc -O2 -static -o sinopia-cpboot modem/sinopia-cpboot.c
 * See docs/modem-study.md for the AYH3 format, protocol and trial prerequisites.
 */
#define _DEFAULT_SOURCE
#define _FILE_OFFSET_BITS 64
#include <endian.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <poll.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include "cpif.h"

enum stage_id { TOC, BOOT, MAIN, VSS, NV, STAGE_COUNT };

static const char *const stage_names[] = {
	[TOC] = "TOC", [BOOT] = "BOOT", [MAIN] = "MAIN", [VSS] = "VSS", [NV] = "NV",
};

struct region {
	uint32_t source;
	uint32_t destination;
	uint32_t length;
};

enum {
	INPUT_ERROR = 3, DEVICE_ERROR, STATUS_ERROR, POWER_ERROR, REINIT_ERROR,
	LOAD_ERROR, /* One code per stage from LOAD_ERROR onward. */
	TOC_ERROR = LOAD_ERROR + STAGE_COUNT, VSS_ERROR, VERIFY_BOOT_ERROR,
	START_ERROR, DONE_WRITE_ERROR, DONE_POLL_ERROR, DONE_READ_ERROR,
	FIN_WRITE_ERROR, FIN_POLL_ERROR, FIN_READ_ERROR, COMPLETE_ERROR,
};

static uint32_t le_word(const unsigned char *p)
{
	uint32_t word;

	memcpy(&word, p, sizeof(word));
	return le32toh(word);
}

static bool fits(uint32_t start, uint32_t length, uint64_t limit)
{
	return length != 0 && (uint64_t)start + length <= limit;
}

static bool overlaps(uint32_t a, uint32_t a_length, uint32_t b, uint32_t b_length)
{
	return a < (uint64_t)b + b_length && b < (uint64_t)a + a_length;
}

static bool has_name(const unsigned char *entry, const char *name)
{
	unsigned char padded[TOC_NAME_BYTES] = {0};

	memcpy(padded, name, strlen(name));
	return memcmp(entry, padded, sizeof(padded)) == 0;
}

static bool report(const char *step, bool ok, int error, int result)
{
	fprintf(stderr, "%s: %s errno=%d result=%d\n",
		step, ok ? "ok" : "failed", error, result);
	return ok;
}

static bool invalid(const char *detail, int error)
{
	fprintf(stderr, "check: %s\n", detail);
	return report("CHECK", false, error, -1);
}

static int open_path(const char *path, int access, mode_t type, struct stat *st)
{
	int error = 0;
	int fd;

	if (lstat(path, st) < 0)
		return -1;
	if ((st->st_mode & S_IFMT) != type) {
		errno = EINVAL;
		return -1;
	}
	fd = open(path, access | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
	if (fd < 0)
		return -1;
	if (fstat(fd, st) < 0)
		error = errno;
	else if ((st->st_mode & S_IFMT) != type)
		error = EINVAL;
	if (error) {
		close(fd);
		errno = error;
		return -1;
	}
	return fd;
}

static int pread_exact(int fd, void *data, size_t length, off_t offset)
{
	ssize_t n = pread(fd, data, length, offset);

	if (n < 0)
		return errno;
	return (size_t)n == length ? 0 : EIO;
}

static bool check_plan(int radio, uint64_t radio_bytes, uint64_t nv_bytes,
		       struct region plan[STAGE_COUNT])
{
	unsigned char header[TOC_BYTES];
	const size_t fields = TOC_NAME_BYTES;
	const unsigned char *offset = header + STAGE_COUNT * TOC_ENTRY_BYTES;
	const unsigned char *info = offset + TOC_ENTRY_BYTES;
	int error = pread_exact(radio, header, sizeof(header), 0);

	if (error)
		return invalid("incomplete TOC", error);
	if (le_word(header + TOC_ENTRY_BYTES - sizeof(uint32_t)) != STAGE_COUNT + 1)
		return invalid("unexpected TOC entry count", EINVAL);
	if (!has_name(offset, "OFFSET"))
		return invalid("missing OFFSET at the end of the TOC", EINVAL);

	for (int i = 0; i < STAGE_COUNT; i++) {
		const unsigned char *entry = header + i * TOC_ENTRY_BYTES;
		const struct region r = {
			.source = le_word(entry + fields),
			.destination = le_word(entry + fields + sizeof(uint32_t)) & CPIF_ADDRESS_MASK,
			.length = le_word(entry + fields + 2 * sizeof(uint32_t)),
		};

		if (!has_name(entry, stage_names[i]))
			return invalid("unexpected TOC entry name or order", EINVAL);
		if (i == NV) {
			if (r.source != 0 || !r.length || nv_bytes != r.length)
				return invalid("NV must start at zero and match its declared length", EINVAL);
		} else if (!fits(r.source, r.length, radio_bytes)) {
			return invalid("radio range outside the image", EINVAL);
		}
		if (i == TOC && (r.source != 0 || r.length < TOC_BYTES))
			return invalid("TOC payload does not contain the directory", EINVAL);
		if (i == VSS) {
			if (r.destination < CPIF_CP_BYTES ||
			    !fits(r.destination, r.length, CPIF_CP_BYTES + CPIF_VSS_BYTES))
				return invalid("VSS range outside VSS memory", EINVAL);
		} else if (!fits(r.destination, r.length, CPIF_CP_BYTES)) {
			return invalid("range outside CP memory", EINVAL);
		}
		for (int j = 0; j < i; j++) {
			const struct region p = plan[j];

			if (overlaps(r.destination, r.length, p.destination, p.length))
				return invalid("overlapping destinations", EINVAL);
			if (i != NV && overlaps(r.source, r.length, p.source, p.length))
				return invalid("overlapping radio ranges", EINVAL);
		}
		plan[i] = r;
	}

	/* AYH3 may carry trailing INFO metadata outside the counted entries. */
	if (has_name(info, "INFO")) {
		uint32_t start = le_word(info + fields);
		uint32_t length = le_word(info + fields + 2 * sizeof(uint32_t));

		if (!fits(start, length, radio_bytes))
			return invalid("INFO range outside the image", EINVAL);
		for (int i = TOC; i < NV; i++)
			if (overlaps(start, length, plan[i].source, plan[i].length))
				return invalid("INFO overlaps a radio payload", EINVAL);
		info += TOC_ENTRY_BYTES;
	}
	for (; info < header + sizeof(header); info++)
		if (*info)
			return invalid("unexpected data after the TOC entries", EINVAL);

	puts("stage source offset destination length");
	for (int i = 0; i < STAGE_COUNT; i++)
		printf("%s %s 0x%08" PRIx32 " 0x%08" PRIx32 " 0x%08" PRIx32 "\n",
		       stage_names[i], i == NV ? "nv" : "radio", plan[i].source,
		       plan[i].destination, plan[i].length);
	if (fflush(stdout) != 0)
		return invalid("cannot print the plan", errno);
	return report("CHECK", true, 0, 0);
}

/* The dry run uses the same sequence, but never opens the boot device. */
static bool zero_ioctl(int fd, const char *step, unsigned long request, void *arg)
{
	if (fd < 0) {
		printf("%s ioctl=0x%04lx\n", step, request);
		return true;
	}
	int result = ioctl(fd, request, arg);

	return report(step, result == 0, result < 0 ? errno : 0, result);
}

/* `also` is a second result that counts as success next to zero; pass 0 for none. */
static bool security(int fd, const char *step, uint32_t mode, uint32_t a, uint32_t b, int also)
{
	struct cpif_security request = {mode, a, b, 0};

	if (fd >= 0) {
		int result = ioctl(fd, CPIF_REQ_SECURITY, &request);

		return report(step, result == 0 || (also && result == also),
			      result < 0 ? errno : 0, result);
	}
	printf("%s ioctl=0x%04lx mode=%" PRIu32 " args=0x%" PRIx32 ",0x%" PRIx32 ",0\n",
	       step, (unsigned long)CPIF_REQ_SECURITY, mode, a, b);
	return true;
}

static bool load_stage(int fd, int source, const char *name, const struct region *r)
{
	unsigned char buffer[CPIF_CHUNK_BYTES];
	struct cpif_image image = {
		.buffer = (uintptr_t)buffer,
		.total = r->length,
		.source = r->source,
		.mode = CPIF_NORMAL,
	};
	char step[32];

	snprintf(step, sizeof(step), "LOAD_CP_IMAGE %s", name);
	for (uint32_t sent = 0; sent < r->length; sent += image.length) {
		image.length = r->length - sent;
		if (image.length > sizeof(buffer))
			image.length = sizeof(buffer);
		image.destination = r->destination + sent;
		int error = pread_exact(source, buffer, image.length, (off_t)r->source + sent);
		if (error)
			return report(step, false, error, -1);
		if (fd >= 0) {
			int result = ioctl(fd, CPIF_LOAD_CP_IMAGE, (void *)&image);
			if (result != 0)
				return report(step, false, result < 0 ? errno : 0, result);
		}
	}
	if (fd < 0) {
		printf("%s ioctl=0x%04lx chunk=%u last=%" PRIu32 "\n",
		       step, (unsigned long)CPIF_LOAD_CP_IMAGE, CPIF_CHUNK_BYTES, image.length);
		return true;
	}
	return report(step, true, 0, 0);
}

static int exchange(int fd, const char *name, int write_error, uint32_t command, uint32_t ack)
{
	uint32_t word = htole32(command);
	struct pollfd wait = {.fd = fd, .events = POLLIN};
	char step[32];
	ssize_t n;
	int error;

	if (fd < 0) {
		printf("%s write=0x%04" PRIx32 " poll=%dms read=0x%04" PRIx32 "\n",
		       name, command, CPIF_ACK_TIMEOUT_MS, ack);
		return 0;
	}
	snprintf(step, sizeof(step), "%s write", name);
	n = write(fd, &word, sizeof(word));
	error = n < 0 ? errno : n != sizeof(word) ? EIO : 0;
	if (!report(step, error == 0, error, n))
		return write_error;

	snprintf(step, sizeof(step), "%s poll", name);
	n = poll(&wait, 1, CPIF_ACK_TIMEOUT_MS);
	error = n < 0 ? errno : n == 0 ? ETIMEDOUT : 0;
	if (!error && ((wait.revents & (POLLERR | POLLHUP | POLLNVAL)) ||
		       !(wait.revents & POLLIN)))
		error = EIO;
	if (!report(step, error == 0, error, n))
		return write_error + 1;

	snprintf(step, sizeof(step), "%s read", name);
	n = read(fd, &word, sizeof(word));
	error = n < 0 ? errno : n != sizeof(word) ? EIO : 0;
	if (!error && le32toh(word) != ack)
		error = EPROTO;
	if (!report(step, error == 0, error, n))
		return write_error + 2;
	return 0;
}

static int cold_start(int fd, int radio, int nv, const struct region plan[STAGE_COUNT])
{
	uint32_t mode = CPIF_NORMAL;
	int result;

	if (fd < 0) {
		zero_ioctl(fd, "GET_CP_STATUS: require OFFLINE", CPIF_GET_CP_STATUS, NULL);
	} else {
		result = ioctl(fd, CPIF_GET_CP_STATUS, NULL);
		int error = result < 0 ? errno : result == CPIF_OFFLINE ? 0 : EBUSY;
		if (!report("GET_CP_STATUS", error == 0, error, result))
			return STATUS_ERROR;
	}
	if (!zero_ioctl(fd, "POWER_ON", CPIF_POWER_ON, NULL))
		return POWER_ERROR;
	if (!security(fd, "REQ_SECURITY REINIT", CPIF_REINIT, 0, 0, CPIF_REINIT_FIRST_BOOT))
		return REINIT_ERROR;
	for (int i = 0; i < STAGE_COUNT; i++)
		if (!load_stage(fd, i == NV ? nv : radio, stage_names[i], &plan[i]))
			return LOAD_ERROR + i;
	if (!security(fd, "REQ_SECURITY TOC", CPIF_VERIFY_TOC, plan[TOC].destination,
		      plan[TOC].length, 0))
		return TOC_ERROR;
	if (!security(fd, "REQ_SECURITY VSS", CPIF_VERIFY_VSS, plan[VSS].destination,
		      plan[VSS].length, 0))
		return VSS_ERROR;
	if (!security(fd, "REQ_SECURITY BOOT", CPIF_VERIFY_BOOT, plan[BOOT].length,
		      plan[MAIN].length, 0))
		return VERIFY_BOOT_ERROR;
	if (!zero_ioctl(fd, "START_CP_BOOTLOADER (normal)", CPIF_START_CP_BOOTLOADER, &mode))
		return START_ERROR;
	result = exchange(fd, "BOOT_DONE", DONE_WRITE_ERROR, CPIF_BOOT_DONE, CPIF_BOOT_ACK);
	if (result)
		return result;
	result = exchange(fd, "FIN", FIN_WRITE_ERROR, CPIF_FIN, CPIF_FIN_ACK);
	if (result)
		return result;
	if (!zero_ioctl(fd, "COMPLETE_NORMAL_BOOTUP", CPIF_COMPLETE_NORMAL_BOOTUP, NULL))
		return COMPLETE_ERROR;
	return 0;
}

static int status(const char *path)
{
	int fd = open(path, O_RDWR | O_CLOEXEC);

	if (fd < 0) {
		report("OPEN_DEVICE", false, errno, -1);
		return 1;
	}
	int result = ioctl(fd, CPIF_GET_CP_STATUS, NULL);
	int error = result < 0 ? errno : 0;

	close(fd);
	if (result < 0) {
		report("GET_CP_STATUS", false, error, result);
		return 1;
	}
	printf("status: %d\n", result);
	return 0;
}

int main(int argc, char **argv)
{
	bool check = argc == 4 && strcmp(argv[1], "check") == 0;
	bool boot = argc >= 2 && strcmp(argv[1], "boot") == 0;
	bool dry = boot && argc == 6 && strcmp(argv[2], "-n") == 0;
	struct region plan[STAGE_COUNT];
	struct stat st;
	uint64_t radio_bytes;
	int fd = -1, radio = -1, nv = -1;
	int code = INPUT_ERROR;

	if (argc == 3 && strcmp(argv[1], "status") == 0)
		return status(argv[2]);
	if (!check && !dry && !(boot && argc == 5 && strcmp(argv[2], "-n") != 0)) {
		fprintf(stderr, "usage: %s check RADIO NV | boot [-n] DEVICE RADIO NV | status DEVICE\n",
			argv[0]);
		return 2;
	}
	radio = open_path(argv[argc - 2], O_RDONLY, S_IFREG, &st);
	if (radio < 0) {
		invalid("cannot open a regular radio image", errno);
		goto out;
	}
	radio_bytes = st.st_size;
	nv = open_path(argv[argc - 1], O_RDONLY, S_IFREG, &st);
	if (nv < 0) {
		invalid("cannot open a regular NV file", errno);
		goto out;
	}
	if (!check_plan(radio, radio_bytes, st.st_size, plan))
		goto out;
	code = 0;
	if (!boot)
		goto out;

	if (!dry) {
		fd = open_path(argv[2], O_RDWR, S_IFCHR, &st);
		if (!report("OPEN_BOOT_DEVICE", fd >= 0, fd < 0 ? errno : 0, fd < 0 ? -1 : 0)) {
			code = DEVICE_ERROR;
			goto out;
		}
	}
	code = cold_start(fd, radio, nv, plan);
	if (dry && !code && fflush(stdout) != 0) {
		invalid("cannot print the dry run", errno);
		code = INPUT_ERROR;
	}
out:
	if (fd >= 0)
		close(fd);
	if (nv >= 0)
		close(nv);
	if (radio >= 0)
		close(radio);
	if (boot && !dry && code)
		fputs("Stopped. The loader leaves the modem as it is.\n", stderr);
	return code;
}

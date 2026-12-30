// SPDX-License-Identifier: GPL-3.0-or-later
/* Compare the two AYH3 copies. Only the parent reports a result. */
#define _GNU_SOURCE
#include <fcntl.h>
#include <linux/audit.h>
#include <linux/filter.h>
#include <linux/seccomp.h>
#include <signal.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/sysmacros.h>
#include <sys/wait.h>
#include <unistd.h>

#include "vk-layout.h"

#if !defined(__aarch64__) || !defined(__AARCH64EL__)
#error Requires a little-endian ARM64 reader
#endif

enum result { AGREE, DIFFER, ERROR };
static const char node[] = "/dev/by-name/steady";

static int no_swap(void)
{
	char line[512];
	FILE *f = fopen("/proc/swaps", "re");
	if (!f)
		return 0;
	int empty = fgets(line, sizeof(line), f) && !strncmp(line, "Filename", 8) &&
		    fgetc(f) == EOF && !ferror(f);
	fclose(f);
	return empty;
}

/* Check the kernel partition label before opening and pin the device number. */
static int partition(dev_t dev)
{
	char path[128], line[256];
	snprintf(path, sizeof(path), "/sys/dev/block/%u:%u/uevent", major(dev), minor(dev));
	FILE *f = fopen(path, "re");
	if (!f)
		return 0;
	int part = 0, label = 0;
	while (fgets(line, sizeof(line), f)) {
		if (!strchr(line, '\n'))
			break;
		part += !strcmp(line, "DEVTYPE=partition\n");
		label += !strcmp(line, "PARTNAME=steady\n");
	}
	int ok = feof(f) && !ferror(f) && part == 1 && label == 1;
	fclose(f);
	return ok;
}

#define LOAD(field) BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, field))
#define DENY BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_KILL_PROCESS)
#define ALLOW BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW)
#define REQUIRE(value) BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, value, 1, 0), DENY
#define HIGH(i) BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, args[i]) + 4)

/* After this point the reader cannot write, reopen or use ioctl. */
static int confine(int fd)
{
	struct sock_filter rules[] = {
		LOAD(arch), REQUIRE(AUDIT_ARCH_AARCH64),
		LOAD(nr),
		BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, SYS_exit_group, 0, 1), ALLOW,
		REQUIRE(SYS_pread64),
		HIGH(0), REQUIRE(0), LOAD(args[0]), REQUIRE((unsigned)fd),
		HIGH(2), REQUIRE(0), LOAD(args[2]), REQUIRE(VK_COPY),
		HIGH(3), REQUIRE(0), LOAD(args[3]),
		BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, VK_FIRST, 0, 1), ALLOW,
		REQUIRE(VK_SECOND), ALLOW,
	};
	struct sock_fprog program = { sizeof(rules) / sizeof(*rules), rules };
	return prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, &program) == 0;
}

static enum result compare(void)
{
	unsigned char copy[2][VK_COPY] = {0};
	struct stat before, after;
	struct rlimit none = {0, 0};
	if (setrlimit(RLIMIT_CORE, &none) || prctl(PR_SET_DUMPABLE, 0) ||
	    prctl(PR_SET_NO_NEW_PRIVS, 1L, 0L, 0L, 0L) ||
	    !no_swap() || mlock(copy, sizeof(copy)) ||
	    stat(node, &before) || !S_ISBLK(before.st_mode) || !partition(before.st_rdev))
		return ERROR;

	int fd = open(node, O_RDONLY | O_CLOEXEC | O_EXCL | O_NONBLOCK);
	if (fd < 0 || fstat(fd, &after) || !S_ISBLK(after.st_mode) ||
	    before.st_rdev != after.st_rdev || posix_fadvise(fd, 0, 0, POSIX_FADV_RANDOM) ||
	    !confine(fd))
		return ERROR;

	enum result result = ERROR;
	if (pread(fd, copy[0], VK_COPY, VK_FIRST) == VK_COPY &&
	    pread(fd, copy[1], VK_COPY, VK_SECOND) == VK_COPY) {
		unsigned diff = 0;
		for (size_t i = 0; i < VK_COPY; i++)
			diff |= copy[0][i] ^ copy[1][i];
		result = diff ? DIFFER : AGREE;
	}
	explicit_bzero(copy, sizeof(copy));
	return result;
}

static enum result run(void)
{
	const char *approval = getenv("SINOPIA_STEADY_APPROVED");
	if (getuid() || geteuid() || !approval || strcmp(approval, "vk-compare"))
		return ERROR;
	pid_t child = fork();
	if (child < 0)
		return ERROR;
	if (!child) {
		sigset_t set;
		sigemptyset(&set);
		if (signal(SIGALRM, SIG_DFL) == SIG_ERR || sigprocmask(SIG_SETMASK, &set, NULL))
			_exit(ERROR);
		alarm(5);
		_exit(compare());
	}
	int status;
	if (waitpid(child, &status, 0) != child || !WIFEXITED(status) ||
	    WEXITSTATUS(status) > DIFFER)
		return ERROR;
	return WEXITSTATUS(status);
}

int main(int argc, char **argv)
{
	(void)argv;
	static const char *const labels[] = {"agree", "differ", "error"};
	enum result result = argc == 1 ? run() : ERROR;
	if (puts(labels[result]) < 0 || fflush(stdout))
		return ERROR;
	return result;
}

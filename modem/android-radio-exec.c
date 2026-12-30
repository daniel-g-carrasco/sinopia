// SPDX-License-Identifier: GPL-3.0-or-later
/*
 * Launch a stock radio process as AID_RADIO. For cbd, mediate the state-changing
 * CPIF requests using copies of their arguments and a single known boot node.
 * The probe exercises the same filter and broker against /dev/null.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <grp.h>
#include <linux/audit.h>
#include <linux/capability.h>
#include <linux/filter.h>
#include <linux/seccomp.h>
#include <poll.h>
#include <signal.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/uio.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#include "cpif.h"
#include "radio-trial.h"

#if defined(__aarch64__)
#define NATIVE_ARCH AUDIT_ARCH_AARCH64
#elif defined(__x86_64__)
#define NATIVE_ARCH AUDIT_ARCH_X86_64
#else
#error unsupported architecture
#endif

#define STMT(code, value) ((struct sock_filter)BPF_STMT(code, value))
#define JMP(code, value, yes, no) ((struct sock_filter)BPF_JUMP(code, value, yes, no))

static const char boot_node[] = "/dev/umts_boot0";
static volatile sig_atomic_t stopped;

static void die(const char *step)
{
	perror(step);
	exit(1);
}

static int install_filter(bool broker)
{
	const uint32_t commands[] = {
		CPIF_POWER_ON, CPIF_REQ_SECURITY, CPIF_LOAD_CP_IMAGE,
		CPIF_START_CP_BOOTLOADER, CPIF_COMPLETE_NORMAL_BOOTUP,
	};
	struct sock_filter filter[32];
	size_t n = 0;

	filter[n++] = STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, arch));
	filter[n++] = JMP(BPF_JMP | BPF_JEQ | BPF_K, NATIVE_ARCH, 1, 0);
	filter[n++] = STMT(BPF_RET | BPF_K, SECCOMP_RET_KILL_PROCESS);
	filter[n++] = STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, nr));
	filter[n++] = JMP(BPF_JMP | BPF_JSET | BPF_K, 0x40000000, 0, 1);
	filter[n++] = STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | EPERM);
	filter[n++] = JMP(BPF_JMP | BPF_JEQ | BPF_K, SYS_ioctl, 1, 0);
	filter[n++] = STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW);
	filter[n++] = STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, args[1]));
	filter[n++] = JMP(BPF_JMP | BPF_JEQ | BPF_K, CPIF_GET_CP_STATUS, 2, 0);
	filter[n++] = JMP(BPF_JMP | BPF_JEQ | BPF_K, CPIF_GET_VERSION, 1, 0);
	filter[n++] = JMP(BPF_JMP | BPF_JEQ | BPF_K, CPIF_GET_TIME_AFTER_RESET, 0, 1);
	filter[n++] = STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW);
	if (broker) {
		for (size_t i = 0; i < sizeof(commands) / sizeof(*commands); ++i) {
			filter[n++] = JMP(BPF_JMP | BPF_JEQ | BPF_K, commands[i], 0, 1);
			filter[n++] = STMT(BPF_RET | BPF_K, SECCOMP_RET_USER_NOTIF);
		}
	}
	/* CPIF uses magic 'o'. Ordinary and Binder ioctls can still pass. */
	filter[n++] = STMT(BPF_ALU | BPF_AND | BPF_K, _IOC_TYPEMASK << _IOC_TYPESHIFT);
	filter[n++] = JMP(BPF_JMP | BPF_JEQ | BPF_K, CPIF_MAGIC << _IOC_TYPESHIFT, 0, 1);
	filter[n++] = STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | EPERM);
	filter[n++] = STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW);

	struct sock_fprog program = {.len = n, .filter = filter};
	return syscall(SYS_seccomp, SECCOMP_SET_MODE_FILTER,
		       broker ? SECCOMP_FILTER_FLAG_NEW_LISTENER : 0, &program);
}

#include "android-identity.h"

static int check_radio_access(char *const paths[])
{
	int binder = open("/dev/binder", O_RDWR | O_CLOEXEC);

	if (binder < 0)
		die("radio open /dev/binder");
	close(binder);
	if (access("/dev/socket/property_service", W_OK) < 0)
		die("radio access /dev/socket/property_service");
	for (; *paths; ++paths)
		if (access(*paths, R_OK) < 0)
			die(*paths);
	return 0;
}

static int send_listener(int socket, int fd)
{
	char byte = 'L';
	struct iovec payload = {&byte, sizeof(byte)};
	union { struct cmsghdr align; char bytes[CMSG_SPACE(sizeof(int))]; } control = {0};
	struct msghdr message = {
		.msg_iov = &payload, .msg_iovlen = 1,
		.msg_control = control.bytes, .msg_controllen = sizeof(control.bytes),
	};
	struct cmsghdr *header = CMSG_FIRSTHDR(&message);
	header->cmsg_level = SOL_SOCKET;
	header->cmsg_type = SCM_RIGHTS;
	header->cmsg_len = CMSG_LEN(sizeof(fd));
	memcpy(CMSG_DATA(header), &fd, sizeof(fd));
	return sendmsg(socket, &message, MSG_NOSIGNAL) == 1 ? 0 : -1;
}

static int receive_listener(int socket)
{
	char byte;
	struct iovec payload = {&byte, sizeof(byte)};
	union { struct cmsghdr align; char bytes[CMSG_SPACE(sizeof(int))]; } control = {0};
	struct msghdr message = {
		.msg_iov = &payload, .msg_iovlen = 1,
		.msg_control = control.bytes, .msg_controllen = sizeof(control.bytes),
	};
	if (recvmsg(socket, &message, MSG_CMSG_CLOEXEC) != 1)
		return -1;
	struct cmsghdr *header = CMSG_FIRSTHDR(&message);
	if (!header || header->cmsg_level != SOL_SOCKET || header->cmsg_type != SCM_RIGHTS ||
	    header->cmsg_len != CMSG_LEN(sizeof(int)) || message.msg_flags & MSG_CTRUNC)
		return -1;
	int fd;
	memcpy(&fd, CMSG_DATA(header), sizeof(fd));
	return fd;
}

struct boot {
	int fd;
	bool power_tried;
	bool powered;
	bool start_tried;
	bool started;
	bool complete_tried;
	unsigned verified;
};

static bool read_argument(pid_t pid, uint64_t address, void *target, size_t size)
{
	struct iovec local = {target, size};
	struct iovec remote = {(void *)(uintptr_t)address, size};
	return process_vm_readv(pid, &local, 1, &remote, 1, 0) == (ssize_t)size;
}

/* Return the exact driver result, including REINIT's first-boot value. */
static int driver_ioctl(int fd, bool probe, unsigned long request, void *arg)
{
	if (probe)
		return 0;
	int result = ioctl(fd, request, arg);
	return result < 0 ? -errno : result;
}

static int verify(struct boot *boot, const struct seccomp_notif *request, bool probe)
{
	struct cpif_security security;
	if (!read_argument(request->pid, request->data.args[2], &security, sizeof(security)))
		return -EFAULT;
	if (security.reserved || (security.mode != CPIF_REINIT && security.mode != CPIF_VERIFY_TOC &&
				 security.mode != CPIF_VERIFY_VSS && security.mode != CPIF_VERIFY_BOOT))
		return -EPERM;
	unsigned bit = 1U << security.mode;
	if (boot->verified & bit)
		return -EPERM;
	int result = driver_ioctl(boot->fd, probe, CPIF_REQ_SECURITY, &security);
	if (result == 0 || (security.mode == CPIF_REINIT && result == CPIF_REINIT_FIRST_BOOT))
		boot->verified |= bit;
	return result;
}

static int load(struct boot *boot, const struct seccomp_notif *request, bool probe)
{
	struct cpif_image image;
	if (!read_argument(request->pid, request->data.args[2], &image, sizeof(image)))
		return -EFAULT;
	if (image.mode != CPIF_NORMAL || !image.length ||
	    image.length > CPIF_CHUNK_BYTES ||
	    image.destination > CPIF_CP_BYTES + CPIF_VSS_BYTES - image.length)
		return -EPERM;

	void *data = malloc(image.length);
	if (!data)
		return -ENOMEM;
	int result = -EFAULT;
	if (read_argument(request->pid, image.buffer, data, image.length)) {
		image.buffer = (uintptr_t)data;
		result = driver_ioctl(boot->fd, probe, CPIF_LOAD_CP_IMAGE, &image);
	}
	free(data);
	return result;
}

static int boot_ioctl(struct boot *boot, int listener, const struct seccomp_notif *request, bool probe)
{
	unsigned long command = request->data.args[1];
	const unsigned all_checks = (1U << CPIF_REINIT) | (1U << CPIF_VERIFY_TOC) |
		(1U << CPIF_VERIFY_VSS) | (1U << CPIF_VERIFY_BOOT);
	if (ioctl(listener, SECCOMP_IOCTL_NOTIF_ID_VALID, &request->id) < 0)
		return -ENOENT;
	char path[80];
	struct stat supplied, expected;
	const char *device = probe ? "/dev/null" : boot_node;

	snprintf(path, sizeof(path), "/proc/%d/fd/%u", request->pid,
		 (unsigned)request->data.args[0]);
	if (stat(path, &supplied) < 0 || stat(device, &expected) < 0 ||
	    !S_ISCHR(supplied.st_mode) || supplied.st_rdev != expected.st_rdev)
		return -EBADF;
	if (command == CPIF_POWER_ON) {
		if (boot->power_tried)
			return -EPERM;
		boot->power_tried = true;
		boot->fd = open(device, O_RDWR | O_CLOEXEC | O_NOFOLLOW);
		if (boot->fd < 0)
			return -errno;
		if (!probe && ioctl(boot->fd, CPIF_GET_CP_STATUS) != CPIF_OFFLINE)
			return -EBUSY;
		int result = driver_ioctl(boot->fd, probe, command, NULL);
		boot->powered = result == 0;
		return result;
	}
	if (!boot->powered)
		return -EPERM;
	if (command == CPIF_COMPLETE_NORMAL_BOOTUP) {
		if (!boot->started || boot->complete_tried)
			return -EPERM;
		boot->complete_tried = true;
		return driver_ioctl(boot->fd, probe, command, NULL);
	}
	if (boot->start_tried)
		return -EPERM;
	if (command == CPIF_REQ_SECURITY)
		return verify(boot, request, probe);
	if (command == CPIF_LOAD_CP_IMAGE && (boot->verified & (1U << CPIF_REINIT)))
		return load(boot, request, probe);
	if (command == CPIF_START_CP_BOOTLOADER && boot->verified == all_checks) {
		uint32_t mode;
		if (!read_argument(request->pid, request->data.args[2], &mode, sizeof(mode)))
			return -EFAULT;
		if (mode != CPIF_NORMAL)
			return -EPERM;
		boot->start_tried = true;
		int result = driver_ioctl(boot->fd, probe, command, &mode);
		boot->started = result == 0;
		return result;
	}
	return -EPERM;
}

static void request_stop(int signal)
{
	(void)signal;
	stopped = 1;
}

static bool refused(int fd, unsigned long command, void *argument)
{
	return ioctl(fd, command, argument) == -1 && errno == EPERM;
}

static void probe_child(void)
{
	int fd = open("/dev/null", O_RDWR | O_CLOEXEC);
	int wrong = open("/dev/zero", O_RDWR | O_CLOEXEC);
	char data[] = "probe";
	struct cpif_image image = {.length = sizeof(data), .buffer = (uintptr_t)data};
	struct cpif_security security = {.mode = CPIF_REINIT};
	const unsigned verified[] = {CPIF_VERIFY_TOC, CPIF_VERIFY_VSS, CPIF_VERIFY_BOOT};
	uint32_t mode = CPIF_NORMAL;

	if (fd < 0 || wrong < 0 || ioctl(wrong, CPIF_POWER_ON) != -1 || errno != EBADF ||
	    ioctl(fd, CPIF_POWER_ON) != 0 ||
	    !refused(fd, CPIF_START_CP_BOOTLOADER, &mode) ||
	    ioctl(fd, CPIF_REQ_SECURITY, &security) != 0 ||
	    ioctl(fd, CPIF_LOAD_CP_IMAGE, &image) != 0)
		_exit(1);
	for (size_t i = 0; i < sizeof(verified) / sizeof(*verified); ++i) {
		security.mode = verified[i];
		if (ioctl(fd, CPIF_REQ_SECURITY, &security) != 0)
			_exit(1);
	}
	security.mode = 1; /* CP_DUMP in AYH3. */
	uint32_t dump = 1;
	if (!refused(fd, CPIF_REQ_SECURITY, &security) ||
	    !refused(fd, CPIF_START_CP_BOOTLOADER, &dump) ||
	    !refused(fd, CPIF_POWER_OFF, NULL) ||
	    !refused(fd, CPIF_POWER_ON, NULL) ||
	    ioctl(fd, CPIF_START_CP_BOOTLOADER, &mode) != 0 ||
	    ioctl(fd, CPIF_COMPLETE_NORMAL_BOOTUP) != 0 ||
	    !refused(fd, CPIF_START_CP_BOOTLOADER, &mode) ||
	    !refused(fd, CPIF_COMPLETE_NORMAL_BOOTUP, NULL))
		_exit(1);
	_exit(0);
}

static int run_broker(pid_t child, int listener, bool probe)
{
	struct boot boot = {.fd = -1};
	struct pollfd pending = {.fd = listener, .events = POLLIN};
	int status = 0;

	while (!stopped) {
		pid_t result = waitpid(child, &status, WNOHANG);
		if (result == child)
			break;
		if (result < 0 && errno != EINTR)
			goto stop_child;
		int ready = poll(&pending, 1, 100);
		if (ready < 0 && errno != EINTR)
			goto stop_child;
		if (ready <= 0 || !(pending.revents & POLLIN))
			continue;

		struct seccomp_notif request = {0};
		if (ioctl(listener, SECCOMP_IOCTL_NOTIF_RECV, &request) < 0) {
			if (errno == EINTR || errno == ENOENT || errno == EAGAIN)
				continue;
			goto stop_child;
		}
		int result_ioctl = boot_ioctl(&boot, listener, &request, probe);
		struct seccomp_notif_resp reply = {.id = request.id};
		if (result_ioctl < 0)
			reply.error = result_ioctl;
		else
			reply.val = result_ioctl;
		if (ioctl(listener, SECCOMP_IOCTL_NOTIF_SEND, &reply) < 0 && errno != ENOENT)
			goto stop_child;
	}
	if (!stopped) {
		if (boot.fd >= 0)
			close(boot.fd);
		if (probe && WIFEXITED(status) && WEXITSTATUS(status) == 0)
			puts("CPIF guard: boot admitted once; dump, power off and retry refused");
		return WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
	}
stop_child:
	kill(child, SIGKILL);
	while (waitpid(child, &status, 0) < 0 && errno == EINTR)
		;
	if (boot.fd >= 0)
		close(boot.fd);
	return 1;
}

int main(int argc, char **argv)
{
	bool probe = argc == 2 && strcmp(argv[1], "probe") == 0;
	bool check = argc >= 2 && strcmp(argv[1], "check") == 0;
	if (argc == 2 && strcmp(argv[1], "id") == 0) {
		printf("%d\n", RADIO_UID);
		return 0;
	}
	bool cbd = argc > 2 && strcmp(argv[1], "cbd") == 0 &&
		strcmp(argv[2], "/vendor/bin/cbd") == 0;
	bool client = argc > 2 && strcmp(argv[1], "client") == 0 &&
		(strcmp(argv[2], "/vendor/bin/hw/rild") == 0 ||
		 strcmp(argv[2], "/vendor/bin/secril_config_svc") == 0 ||
		 strcmp(argv[2], "/system/bin/getprop") == 0 ||
		 strcmp(argv[2], "/system/bin/setprop") == 0 ||
		 strcmp(argv[2], "/system/bin/log") == 0 ||
		 strcmp(argv[2], "/trial/vendor/radio-bionic-probe") == 0);
	if (!probe && !check && !cbd && !client) {
		fputs("expected probe, check, id, cbd or client\n", stderr);
		return 2;
	}

	if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) < 0)
		die("no new privileges");
	if (!probe)
		drop_identity(RADIO_UID, NULL);
	if (check)
		return check_radio_access(argv + 2);
	if (client) {
		if (install_filter(false) < 0)
			die("CPIF client filter");
		execv(argv[2], argv + 2);
		die(argv[2]);
	}

	struct sigaction handler = {.sa_handler = request_stop};
	if (prctl(PR_SET_DUMPABLE, 0, 0, 0, 0) < 0)
		die("protect CPIF broker");
	if (sigemptyset(&handler.sa_mask) < 0 || sigaction(SIGTERM, &handler, NULL) < 0 ||
	    sigaction(SIGINT, &handler, NULL) < 0)
		die("CPIF guard signals");
	int sockets[2];
	if (socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, sockets) < 0)
		die("CPIF guard socket");
	pid_t pid = fork();
	if (pid < 0)
		die("CPIF guard fork");
	if (pid == 0) {
		close(sockets[0]);
		int listener = install_filter(true);
		if (listener < 0 || send_listener(sockets[1], listener) < 0)
			die("CPIF listener");
		close(listener);
		close(sockets[1]);
		if (probe) {
			if (prctl(PR_SET_DUMPABLE, 1, 0, 0, 0) < 0)
				die("CPIF probe child");
			probe_child();
		}
		execv(argv[2], argv + 2);
		die(argv[2]);
	}
	close(sockets[1]);
	int listener = receive_listener(sockets[0]);
	close(sockets[0]);
	if (listener < 0) {
		kill(pid, SIGKILL);
		waitpid(pid, NULL, 0);
		fputs("CPIF listener unavailable\n", stderr);
		return 1;
	}
	return run_broker(pid, listener, probe);
}

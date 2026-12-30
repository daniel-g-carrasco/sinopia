// SPDX-License-Identifier: GPL-3.0-or-later
/* Drop the stock workers to mapped IDs and restrict video operations by stage. */
#define _GNU_SOURCE
#include <errno.h>
#include <grp.h>
#include <linux/android/binder.h>
#include <linux/audit.h>
#include <linux/dma-buf.h>
#include <linux/dma-heap.h>
#include <linux/capability.h>
#include <linux/filter.h>
#include <linux/seccomp.h>
#include <linux/videodev2.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/un.h>
#include <unistd.h>

#define STMT BPF_STMT
#define JUMP BPF_JUMP
#define LOAD_ARG(n) STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, args[n]))
#define MATCH(n, no) JUMP(BPF_JMP | BPF_JEQ | BPF_K, (n), 0, (no))
#define DENY STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | EPERM)
#define ALLOW STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW)

static _Noreturn void die(const char *step)
{
	perror(step);
	exit(1);
}

static void install_guard(uid_t identity, int frame, int jpeg)
{
	const struct sock_filter query = identity == CAMERA_PROVIDER_UID ?
		(struct sock_filter)ALLOW : (struct sock_filter)DENY;
	const struct sock_filter capture = frame ? query : (struct sock_filter)DENY;
	const struct sock_filter codec = jpeg ? capture : (struct sock_filter)DENY;
	struct sock_filter filter[] = {
		STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, arch)),
		MATCH(AUDIT_ARCH_AARCH64, 1),
		JUMP(BPF_JMP | BPF_JA, 1, 0, 0),
		STMT(BPF_RET | BPF_K, SECCOMP_RET_KILL_PROCESS),
		STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, nr)),
		MATCH(SYS_io_uring_setup, 1), DENY,
		MATCH(SYS_io_uring_enter, 1), DENY,
		MATCH(SYS_io_uring_register, 1), DENY,
		MATCH(SYS_ptrace, 1), DENY,
		MATCH(SYS_pidfd_getfd, 1), DENY,
		JUMP(BPF_JMP | BPF_JEQ | BPF_K, SYS_ioctl, 1, 0), ALLOW,
		LOAD_ARG(1),
		MATCH(VIDIOC_G_CTRL, 1), query,
		MATCH(VIDIOC_G_EXT_CTRLS, 1), query,
		/* The two queries above suffice for C1. Only the frame provider
		 * has a sensor and the Pablo leader operations below.
		 */
		/* libhwjpeg probes SMFC before setting the compressor format. */
		MATCH(VIDIOC_QUERYCAP, 1), codec,
		MATCH(VIDIOC_TRY_FMT, 1), codec,
		MATCH(VIDIOC_S_INPUT, 1), capture,
		MATCH(VIDIOC_G_FMT, 1), capture,
		MATCH(VIDIOC_S_FMT, 1), capture,
		MATCH(VIDIOC_G_PARM, 1), capture,
		MATCH(VIDIOC_S_PARM, 1), capture,
		MATCH(VIDIOC_S_CTRL, 1), capture,
		MATCH(VIDIOC_S_EXT_CTRLS, 1), capture,
		MATCH(VIDIOC_REQBUFS, 1), capture,
		MATCH(VIDIOC_QUERYBUF, 1), capture,
		MATCH(VIDIOC_QBUF, 1), capture,
		MATCH(VIDIOC_DQBUF, 1), capture,
		MATCH(VIDIOC_STREAMON, 1), capture,
		MATCH(VIDIOC_STREAMOFF, 1), capture,
		MATCH(BINDER_WRITE_READ, 1), ALLOW,
		MATCH(BINDER_SET_MAX_THREADS, 1), ALLOW,
		MATCH(BINDER_THREAD_EXIT, 1), ALLOW,
		MATCH(BINDER_VERSION, 1), ALLOW,
		MATCH(BINDER_ENABLE_ONEWAY_SPAM_DETECTION, 1), ALLOW,
		MATCH(DMA_HEAP_IOCTL_ALLOC, 1), ALLOW,
		MATCH(DMA_BUF_IOCTL_SYNC, 1), ALLOW,
		MATCH(DMA_BUF_SET_NAME, 1), ALLOW,
		DENY,
	};
	const struct sock_fprog program = {
		.len = sizeof(filter) / sizeof(*filter), .filter = filter,
	};
	if (prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, &program) < 0)
		die("camera ioctl guard");
}

/* Android logdw datagrams have an 11-byte packed header, then priority,
 * tag and text. Accept text buffers only. The kernel supplies the UID.
 */
static int bind_logger(void)
{
	const struct sockaddr_un address = {.sun_family = AF_UNIX, .sun_path = "/dev/socket/logdw"};
	int fd = socket(AF_UNIX, SOCK_DGRAM | SOCK_CLOEXEC, 0);
	int enabled = 1;
	if (fd < 0 || setsockopt(fd, SOL_SOCKET, SO_PASSCRED, &enabled, sizeof(enabled)) ||
	    bind(fd, (const struct sockaddr *)&address, sizeof(address)) ||
	    chmod(address.sun_path, 0222))
		die("private logdw");
	return fd;
}

static _Noreturn void receive_logs(int fd)
{
	for (;;) {
		char record[8192];
		union {
			struct cmsghdr align;
			char bytes[CMSG_SPACE(sizeof(struct ucred))];
		} control;
		struct iovec payload = {record, sizeof(record)};
		struct msghdr msg = {
			.msg_iov = &payload, .msg_iovlen = 1,
			.msg_control = control.bytes, .msg_controllen = sizeof(control.bytes),
		};
		ssize_t n = recvmsg(fd, &msg, 0);
		if (n < 0) {
			if (errno == EINTR)
				continue;
			die("receive logdw");
		}
		struct cmsghdr *header = CMSG_FIRSTHDR(&msg);
		if ((msg.msg_flags & (MSG_TRUNC | MSG_CTRUNC)) || !header ||
		    header->cmsg_level != SOL_SOCKET || header->cmsg_type != SCM_CREDENTIALS ||
		    header->cmsg_len != CMSG_LEN(sizeof(struct ucred)))
			continue;
		struct ucred peer;
		memcpy(&peer, CMSG_DATA(header), sizeof(peer));
		if (peer.uid != CAMERA_PROVIDER_UID && peer.uid != CAMERA_ALLOCATOR_UID)
			continue;
		if (n < 14 || (record[0] != 0 && record[0] != 3 && record[0] != 4))
			continue;
		char *tag = record + 12;
		char *end = memchr(tag, 0, n - 12);
		if (!end || end >= record + n - 1 || record[n - 1])
			continue;
		*end = ' ';
		record[n - 1] = '\n';
		int out = peer.uid == CAMERA_PROVIDER_UID ? STDOUT_FILENO : STDERR_FILENO;
		if (write(out, tag, n - 12) != n - 12)
			die("write logdw");
	}
}

/* Only the private JPEG Binder node has this supplementary group.
 * The frame client cannot join the allocator group (DMA heaps). */
static int worker_groups(gid_t *groups, uid_t identity, int jpeg, int frame_client)
{
	int n = 0;
	if (identity == CAMERA_PROVIDER_UID)
		groups[n++] = CAMERA_ALLOCATOR_UID;
	if (jpeg && (identity == CAMERA_PROVIDER_UID || identity == CAMERA_ALLOCATOR_UID || frame_client))
		groups[n++] = CAMERA_JPEG_GID;
	return n;
}

int main(int argc, char **argv)
{
	const char *trial = getenv("SINOPIA_CAMERA_TRIAL");
	if (!trial || strcmp(trial, "1") != 0 || access("/trial/camera-control", R_OK) < 0) {
		fputs("expected the private camera root\n", stderr);
		return 2;
	}
	int frame = access("/trial/camera-selection", R_OK) == 0;
	uid_t identity;
	gid_t group;
	gid_t extra[2];
	const char *path = NULL;
	int logger = -1;

	if (argc == 2 && strcmp(argv[1], "logger") == 0) {
		identity = CAMERA_LIST_UID;
		logger = bind_logger();
	} else if (argc == 2 && strcmp(argv[1], "allocator") == 0) {
		identity = CAMERA_ALLOCATOR_UID;
		path = CAMERA_ALLOCATOR;
	} else if (argc == 2 && strcmp(argv[1], "provider") == 0) {
		identity = CAMERA_PROVIDER_UID;
		path = CAMERA_PROVIDER;
	} else if (argc == 4 && strcmp(argv[1], "client") == 0 &&
		   (strcmp(argv[2], "check") == 0 || strcmp(argv[2], "list") == 0 ||
		    strcmp(argv[2], "mapper") == 0 || (frame && strcmp(argv[2], "frame") == 0))) {
		identity = CAMERA_LIST_UID;
		path = "/trial/vendor/android-camera-list";
	} else {
		fputs("expected logger, allocator, provider or client\n", stderr);
		return 2;
	}
	group = identity;
	struct stat bus;
	int jpeg = frame && stat("/dev/hwbinder", &bus) == 0 && bus.st_gid == CAMERA_JPEG_GID;
	int groups = worker_groups(extra, identity, jpeg, argc == 4 && !strcmp(argv[2], "frame"));
	if (setgroups(groups, extra) < 0 ||
	    setresgid(group, group, group) < 0 || setresuid(identity, identity, identity) < 0)
		die("drop camera identity");
	struct __user_cap_header_struct caps_header = {.version = _LINUX_CAPABILITY_VERSION_3};
	struct __user_cap_data_struct caps[2] = {0};
	if (syscall(SYS_capset, &caps_header, caps) < 0)
		die("drop camera capabilities");
	if (logger >= 0 && logger != 3 && dup2(logger, 3) < 0)
		die("keep logdw socket");
	if (syscall(SYS_close_range, logger >= 0 ? 4U : 3U, ~0U, 0U) < 0)
		die("close camera descriptors");
	if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) < 0)
		die("camera no new privileges");
	install_guard(identity, frame, jpeg);
	if (logger >= 0)
		receive_logs(3);
	if (argc == 4) {
		argv[1] = (char *)path;
		execv(path, argv + 1);
	} else {
		char *const command[] = {(char *)path, NULL};
		execv(path, command);
	}
	die(path);
}

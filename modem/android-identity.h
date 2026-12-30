// SPDX-License-Identifier: GPL-3.0-or-later
#ifndef SINOPIA_ANDROID_IDENTITY_H
#define SINOPIA_ANDROID_IDENTITY_H

#include <grp.h>
#include <linux/capability.h>
#include <sys/syscall.h>
#include <unistd.h>

/* Called after no_new_privs. The launcher supplies its fatal error handler. */
static void drop_identity(uid_t id, const gid_t *extra)
{
	struct __user_cap_header_struct header = {.version = _LINUX_CAPABILITY_VERSION_3};
	struct __user_cap_data_struct caps[2] = {0};

	if (setgroups(extra != NULL, extra) < 0)
		die("setgroups");
	if (setresgid(id, id, id) < 0)
		die("setresgid");
	if (setresuid(id, id, id) < 0)
		die("setresuid");
	if (syscall(SYS_capset, &header, caps) < 0)
		die("capset");
}

#endif

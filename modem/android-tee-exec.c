// SPDX-License-Identifier: GPL-3.0-or-later
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>

#include "radio-trial.h"

static void die(const char *step)
{
	perror(step);
	exit(1);
}

#include "android-identity.h"

int main(int argc, char **argv)
{
	const gid_t readproc = READPROC_GID;
	if (argc == 2 && !strcmp(argv[1], "ids")) {
		printf("%d %d\n", SYSTEM_UID, READPROC_GID);
		return 0;
	}
	int vault = argc == 2 && !strcmp(argv[1], "/vendor/bin/vaultkeeperd");
	const char *level = getenv("TEE_LEVEL");
	if (vault && (!level || strcmp(level, "tee-vault")))
		return 2;
	if (argc != 2 || (!vault && strcmp(argv[1], "/vendor/bin/tzdaemon") &&
			  strcmp(argv[1], "/vendor/bin/tzts_daemon")))
		return 2;
	if (getuid() || prctl(PR_GET_NO_NEW_PRIVS, 0, 0, 0, 0) != 1 ||
	    prctl(PR_GET_SECCOMP, 0, 0, 0, 0) != 2)
		return 3;
	drop_identity(SYSTEM_UID, !strcmp(argv[1], "/vendor/bin/tzdaemon") ? &readproc : NULL);
	/* Refuse to contact the secure world with inaccessible storage. */
	if ((vault && access("/dev/socket/vaultkeeper", W_OK | X_OK)) ||
	    access("/mnt/vendor/efs/tee", R_OK | W_OK | X_OK) ||
	    access("/data/vendor/tee", R_OK | W_OK | X_OK) ||
	    access("/dev/socket/iwt/ca", W_OK | X_OK))
		return 4;
	if (access("/trial/control/stop", F_OK) == 0)
		return 5;
	execl(argv[1], argv[1], (char *)NULL);
	die("TEE exec");
}

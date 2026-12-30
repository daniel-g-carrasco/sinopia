// SPDX-License-Identifier: GPL-3.0-or-later
/* Exercise Bionic's socket dispatch in the stock workers' linker section. */
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

#include "radio-trial.h"

static bool check_maps(void)
{
	struct {
		const char *name;
		unsigned count;
		bool required;
	} libraries[] = {
		{"libc.so", 0, true}, {"libm.so", 0, true}, {"libdl.so", 0, true},
		{"libdl_android.so", 0, false}, {"libc++.so", 0, true},
		{"libnetd_client.so", 0, true},
	};
	FILE *maps = fopen("/proc/self/maps", "re");
	if (!maps) {
		perror("Bionic probe /proc/self/maps");
		return false;
	}

	char line[1024];
	while (fgets(line, sizeof(line), maps)) {
		char *path = strchr(line, '/');
		char *permissions = strchr(line, ' ');
		if (!path || !permissions)
			continue;
		while (*permissions == ' ')
			++permissions;
		char *offset = strchr(permissions, ' ');
		/* These ELF objects each map their header at file offset zero.
		 * Count those mappings even if multiple loads use the same path.
		 */
		if (!offset || offset >= path || strtoul(offset, NULL, 16) != 0)
			continue;
		path[strcspn(path, "\r\n")] = '\0';
		const char *name = strrchr(path, '/') + 1;
		for (size_t i = 0; i < sizeof(libraries) / sizeof(*libraries); ++i) {
			if (strcmp(name, libraries[i].name) == 0) {
				++libraries[i].count;
				fprintf(stderr, "Bionic mapping: %s\n", path);
				break;
			}
		}
	}
	bool ok = !ferror(maps);
	fclose(maps);
	for (size_t i = 0; i < sizeof(libraries) / sizeof(*libraries); ++i) {
		if (libraries[i].count > 1 || (libraries[i].required && libraries[i].count != 1)) {
			fprintf(stderr, "Bionic mapping count for %s: %u\n",
				libraries[i].name, libraries[i].count);
			ok = false;
		}
	}
	return ok;
}

/* The Android linker runs the Bionic constructors before this entry point. */
void _start(void)
{
	if (getuid() != RADIO_UID || getgid() != RADIO_UID) {
		fputs("Bionic probe did not start as radio\n", stderr);
		_exit(1);
	}
	int fd = socket(AF_UNIX, SOCK_DGRAM | SOCK_CLOEXEC, 0);
	if (fd < 0) {
		perror("Bionic probe socket(AF_UNIX, SOCK_DGRAM)");
		_exit(1);
	}
	close(fd);
	if (!check_maps())
		_exit(1);
	fputs("radio Bionic socket and library mappings: OK\n", stderr);
	_exit(0);
}

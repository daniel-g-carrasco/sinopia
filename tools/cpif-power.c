// SPDX-License-Identifier: GPL-3.0-or-later
/*
 * Ask Samsung's modem interface driver (cpif) for the modem's state, or to power the modem off.
 * Usage: cpif-power <device, for example /dev/umts_boot0> <status|off>
 * The numbers are those of the driver's modem_prj.h. Android's cbd restarts a modem it finds
 * down: stop it first. Made to see what the rest of the tablet loses when the modem is off.
 * Build: aarch64-linux-gnu-gcc -O2 -static -o cpif-power tools/cpif-power.c
 */
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

#include "../modem/cpif.h"

int main(int argc, char **argv)
{
	int fd, result;

	if (argc != 3 || (strcmp(argv[2], "status") && strcmp(argv[2], "off"))) {
		fprintf(stderr, "usage: %s <device> <status|off>\n", argv[0]);
		return 2;
	}
	fd = open(argv[1], O_RDWR);
	if (fd < 0) {
		perror(argv[1]);
		return 1;
	}
	result = ioctl(fd, strcmp(argv[2], "off") ? CPIF_GET_CP_STATUS : CPIF_POWER_OFF);
	if (result < 0) {
		perror("ioctl");
		return 1;
	}
	printf("%s: %d\n", argv[2], result);
	close(fd);
	return 0;
}

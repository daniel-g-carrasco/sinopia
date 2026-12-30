// SPDX-License-Identifier: GPL-2.0-only
// PID 1 for the display test. Count on screen and request download mode.
#include <nolibc.h>
#include <linux/watchdog.h>
#include "reboot-call.h"
#include "trial.h"

static void return_to_download(void)
{
	long error;

	printf("Sinopia mainline | requesting download mode\n");
	error = reboot_call(REBOOT_CMD_RESTART2, "download");
	printf("Sinopia mainline | reboot system call returned (errno %ld)\n", -error);
	for (;;)
		sleep(1);
}

int main(void)
{
	struct utsname uts = {0};
	unsigned int deadline = TRIAL_RETURN_S;
	int watchdog = -1;
	int timeout;

	uname(&uts);
	if (TRIAL_WATCHDOG) {
		watchdog = open("/dev/watchdog", O_WRONLY);
		if (watchdog < 0 || ioctl(watchdog, WDIOC_GETTIMEOUT, &timeout) < 0 ||
		    timeout < 2) {
			printf("Sinopia mainline | watchdog unavailable, using short deadline\n");
			if (deadline > TRIAL_SHORT_MAX_S)
				deadline = TRIAL_SHORT_MAX_S;
		} else {
			printf("Sinopia mainline | watchdog opened, timeout %d s\n", timeout);
		}
	}
	printf("Sinopia mainline | return at tick %u\n", deadline);
	for (unsigned int tick = 0; ; tick++) {
		printf("Sinopia mainline | Linux %s | PID %d | tick %u\n",
		       uts.release, getpid(), tick);
		if (tick >= deadline)
			return_to_download();
		if (watchdog >= 0 && ioctl(watchdog, WDIOC_KEEPALIVE, 0) < 0) {
			printf("Sinopia mainline | watchdog keepalive failed (errno %d)\n", errno);
			return_to_download();
		}
		sleep(1);
	}
}

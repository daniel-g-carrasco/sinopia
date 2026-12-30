// SPDX-License-Identifier: GPL-3.0-or-later
/* AYH3 libhypervintf.so routes each QoS probe through this boolean
 * lookup. The private camera bus has no HyPer service. Return the same
 * absence immediately, without changing any Binder or thermal query. */
#include <stdbool.h>
#include <unistd.h>

bool camera_hyper_available(void) __asm__("_Z11getHyperHalv");

bool camera_hyper_available(void)
{
	static const char note[] = "trial HyPer: absent\n";
	write(STDERR_FILENO, note, sizeof(note) - 1);
	return false;
}

// SPDX-License-Identifier: GPL-3.0-or-later
#ifndef SINOPIA_VK_LAYOUT_H
#define SINOPIA_VK_LAYOUT_H

/* AYH3 libvkservice, VK table entry. Units are bytes. */
enum {
	VK_RECORD = 256,
	VK_COPY = 2 * VK_RECORD,
	VK_FIRST = 3596 * VK_RECORD,
	VK_SECOND = VK_FIRST + VK_COPY,
};

#endif

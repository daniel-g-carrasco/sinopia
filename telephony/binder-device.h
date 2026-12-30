/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef SINOPIA_BINDER_DEVICE_H
#define SINOPIA_BINDER_DEVICE_H

#include <linux/magic.h>
#include <stdbool.h>
#include <sys/statfs.h>

static inline bool binderfs_magic(long type)
{
    /* The laptop kernel uses 0x6c6f6f71. Samsung 6.6 uses the UAPI value. */
    return type == BINDERFS_SUPER_MAGIC || type == 0x6c6f6f71;
}

#endif

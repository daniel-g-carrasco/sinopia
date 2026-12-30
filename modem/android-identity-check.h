// SPDX-License-Identifier: GPL-3.0-or-later
/* Shared between the private publisher and the two guest readers. */
#define _GNU_SOURCE
#include <string.h>
#include <sys/prctl.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

#include "radio-trial.h"

extern int __system_property_area_init(void);
extern int __system_property_add(const char *, unsigned, const char *, unsigned);
extern int __system_property_get(const char *, char *);

/* Fixed failure categories for the host. Never log inputs or library errors. */
enum phase { INPUT = 20, BUILD, AREA, IDENTITY, COMPARE, BOUNDARY, UNEXPECTED, REACHED };
static enum phase failure = IDENTITY;

static inline void die(const char *step)
{
    (void)step;
    _exit(failure);
}

#include <linux/capability.h>
#include <sys/syscall.h>

static const char *const names[] = {
    "ro.boot.em.did", "ro.boot.em.status", "ro.build.version.incremental"
};
enum { VALUE = 92, VERSION = 2, COUNT = 3 };

static void check(int ok)
{
    if (!ok)
        _exit(failure);
}

static inline void transfer(int fd, void *buf, unsigned len, int sending)
{
    char *p = buf;
    while (len) {
        long n = sending ? write(fd, p, len) : read(fd, p, len);
        check(n > 0);
        len -= n;
        p += n;
    }
}

static inline void verify_system(void)
{
    struct __user_cap_header_struct header = {.version = _LINUX_CAPABILITY_VERSION_3};
    unsigned caps[6];

    check(getuid() == SYSTEM_UID && geteuid() == SYSTEM_UID &&
          getgid() == SYSTEM_UID && getegid() == SYSTEM_UID && getgroups(0, 0) == 0);
    check(syscall(SYS_capget, &header, caps) == 0);
    for (unsigned i = 0; i < 6; i++)
        check(caps[i] == 0);
}

static inline void verify_inputs(char expected[COUNT][VALUE])
{
    char value[VALUE];
    verify_system();
    /* Force a fresh read-only mapping as system before the parent unlinks it. */
    failure = AREA;
    check(__system_property_get(names[VERSION], value) > 0);
    check(write(1, "R", 1) == 1);
    transfer(0, expected, COUNT * VALUE, 0);
    failure = COMPARE;
    for (unsigned i = 0; i < COUNT; i++)
        check(__system_property_get(names[i], value) > 0 &&
              expected[i][VALUE-1] == 0 && !strcmp(value, expected[i]));
}

// SPDX-License-Identifier: GPL-3.0-or-later
/* AYH3 test dependencies. Neither library can perform storage or TEE I/O.
 * Any unexpected entry terminates the trial without returning data. */
#ifdef TEE_DOUBLE
#include <unistd.h>
#define REJECT(name) void name(void) { _exit(1); }
REJECT(TEEC_InitializeContext)
REJECT(TEEC_OpenSession)
REJECT(TEEC_InvokeCommand)
REJECT(TEEC_CloseSession)
REJECT(TEEC_FinalizeContext)
#else
#include "android-identity-check.h"
#include "vk-layout.h"

extern int getApSerialNo(char *);
extern int getBuildVersion(char *);
extern int checkPropValue(const char *, const char *, const char *);

static char expected[COUNT][VALUE];

__attribute__((constructor)) static void mapped(void)
{
    verify_inputs(expected);
}

void write_to_steady(void)
{
    _exit(UNEXPECTED);
}

void read_from_steady(void *buf, unsigned long size, unsigned offset)
{
    char serial[VALUE] = {0}, build[VALUE] = {0};
    failure = BOUNDARY;
    check(buf && offset == VK_FIRST && size == VK_COPY);
    /* Re-evaluate the stock getters in the daemon, without exporting
     * the property values or inspecting a command buffer. */
    check(getApSerialNo(serial) == 0 &&
          !memcmp(serial, expected[0] + (strlen(expected[0]) == 16 ? 2 : 0), 12));
    check(getBuildVersion(build) >= 2 && !strcmp(build, expected[VERSION]));
    check(checkPropValue(names[1], "0x1", "0x1") == -1 &&
          !strcmp(expected[1], "0x0"));
    check(checkPropValue("ro.build.type", "user", "") == 0 &&
          checkPropValue("ro.product.first_api_level", "", "") == FIRST_API &&
          checkPropValue("ro.build.version.sdk", "", "") == SDK &&
          checkPropValue("ro.factory.factory_binary", "factory", "") == -1 &&
          checkPropValue("vendor.tzts_daemon", "Ready", "") == 0);
    check(write(1, "B", 1) == 1);
    _exit(REACHED);
}
#endif

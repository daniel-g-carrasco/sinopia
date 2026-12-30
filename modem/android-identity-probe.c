// SPDX-License-Identifier: GPL-3.0-or-later
/* Diskless Bionic guest, built without an NDK. */
#include "android-identity-check.h"
#include "android-identity.h"

#ifdef THRESHOLD
static const char path[] = "/vendor/bin/vaultkeeperd";
#else
static const char path[] = "/system/bin/identity";
#endif

static void add(unsigned i, const char *value)
{
    check(__system_property_add(names[i], strlen(names[i]), value, strlen(value)) == 0);
}

static void line(char *buf)
{
    for (unsigned i = 0; i < VALUE; i++) {
        check(read(0, buf+i, 1) == 1);
        if (buf[i] == '\n') {
            check(i != 0);
            buf[i] = 0;
            return;
        }
        check(buf[i] >= '!' && buf[i] <= '~');
    }
    _exit(failure);
}

void _start(void)
{
    int data[2], ready[2], status;
    char values[COUNT][VALUE] = {{0}}, vendor[VALUE], c;
    check(prctl(PR_GET_NO_NEW_PRIVS, 0L, 0L, 0L, 0L) == 1);
#ifndef THRESHOLD
    if (getuid() == SYSTEM_UID) {
        char expected[COUNT][VALUE];
        verify_inputs(expected);
        _exit(0);
    }
#endif
    check(getuid() == 0 && access("/dev/block", 0) && access("/dev/tzdev", 0) &&
          access("/dev/umts_cass", 0) && access("/dev/binder", 0));
    umask(022);
    /* Bionic can report missing SELinux labels on this private tmpfs.
     * Require successful publication and a fresh reader in all cases. */
    __system_property_area_init();
    /* Only public trial inputs are present while the context has a name. */
    failure = INPUT;
    line(values[VERSION]);
    line(vendor);
    failure = BUILD;
    check(!strcmp(vendor, values[VERSION]));
    failure = AREA;
    add(VERSION, values[VERSION]);
#ifdef THRESHOLD
    /* Public AYH3 values checked at kit build time. Ready only models the
     * predecessor in this isolated property area. No init or rc listeners. */
#define TEXT_(x) #x
#define TEXT(x) TEXT_(x)
    static const char *const props[][2] = {
        {"ro.build.type", "user"}, {"ro.build.version.sdk", TEXT(SDK)},
        {"ro.product.first_api_level", TEXT(FIRST_API)}, {"vendor.tzts_daemon", "Ready"},
    };
    for (unsigned i = 0; i < sizeof(props)/sizeof(props[0]); ++i)
        check(!__system_property_add(props[i][0], strlen(props[i][0]),
                                     props[i][1], strlen(props[i][1])));
#endif
    check(!pipe(data) && !pipe(ready));
    failure = IDENTITY;
    int pid = fork();
    check(pid >= 0);
    if (!pid) {
        check(dup2(data[0], 0) == 0 && dup2(ready[1], 1) == 1);
        close(data[0]);
        close(data[1]);
        close(ready[0]);
        close(ready[1]);
        drop_identity(SYSTEM_UID, NULL);
        execl(path, path, (char *)0);
        _exit(failure);
    }
    close(data[0]);
    close(ready[1]);
    check(read(ready[0], &c, 1) == 1 && c == 'R');
    failure = AREA;
    check(!unlink("/dev/__properties__/u:object_r:default_prop:s0"));
    /* Only anonymous mappings and pipes now carry the two boot inputs. */
    for (unsigned i = 0; i < VERSION; i++) {
        failure = INPUT;
        line(values[i]);
        failure = AREA;
        add(i, values[i]);
    }
    failure = INPUT;
    check(read(0, &c, 1) == 1 && c == '+' && read(0, &c, 1) == 0);
    failure = COMPARE;
    transfer(data[1], values, sizeof(values), 1);
    close(data[1]);
    check(waitpid(pid, &status, 0) == pid && WIFEXITED(status));
#ifdef THRESHOLD
    failure = BOUNDARY;
    check(WEXITSTATUS(status) == REACHED && read(ready[0], &c, 1) == 1 && c == 'B' &&
          read(ready[0], &c, 1) == 0);
#else
    check(status == 0);
#endif
    _exit(0);
}

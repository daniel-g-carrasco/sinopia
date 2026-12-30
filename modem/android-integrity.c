// SPDX-License-Identifier: GPL-3.0-or-later
/* External FIVE reader. Nothing from this program is mapped into the daemon. */
#include "android-identity-check.h"
#include "android-identity.h"
#include <fcntl.h>
#include <stdio.h>
#include <errno.h>
#include <limits.h>

#define DAEMON "/vendor/bin/vaultkeeperd"

static const char *level(const char *text)
{
    /* Samsung include/linux/task_integrity.h, formatted by fs/proc/base.c. */
    static const char *const values[][2] = {
        {"0\n", "none"}, {"33333333\n", "preload"}, {"cccccccc\n", "preload-sign"},
        {"55555555\n", "mixed"}, {"5a5a5a5a\n", "mixed-sign"},
        {"aaaaaaaa\n", "verity"}, {"3c3c3c3c\n", "verity-sign"}
    };
    for (size_t i = 0; i < sizeof(values)/sizeof(*values); i++)
        if (!strcmp(text, values[i][0]))
            return values[i][1];
    return NULL; /* Unknown or still processing. */
}

static int field(int dir, const char *name, char *buf, size_t size)
{
    int fd = openat(dir, name, O_RDONLY | O_CLOEXEC);
    if (fd < 0)
        return 0;
    ssize_t n = read(fd, buf, size - 1);
    close(fd);
    if (n < 0 || (size_t)n == size - 1 || memchr(buf, 0, n))
        return 0;
    buf[n] = 0;
    return 1;
}

static int sample(int dir, char *category, size_t size)
{
    char text[128];
    if (!field(dir, "value", text, sizeof(text)))
        return 0;
    const char *state = level(text);
    if (!state || !field(dir, "reset_cause", text, sizeof(text)))
        return 0;
    if (*text && strcmp(state, "none"))
        return 0;
    /* Classify the first reset only. Never echo a proc field. */
    const char *reason = "", *origin = "";
    if (*text) {
        static const struct {
            const char *input, *category;
            int file;
        } causes[] = {
            {"no-cert\n", "-no-cert", 1}, {"tampered\n", "-tampered", 1},
            {"bad-fs\n", "-bad-fs", 1}, {"ptrace\n", "-ptrace", 0},
            {"vmrw\n", "-vmrw", 0}, {"exec\n", "-exec", 0},
            {"mismatch-label\n", "-mismatch-label", 0}, {"unknown\n", "-unknown", 0}
        };
        reason = "-other-reset";
        int classify_file = 0;
        for (size_t i = 0; i < sizeof(causes)/sizeof(*causes); i++) {
            if (!strcmp(text, causes[i].input)) {
                reason = causes[i].category;
                classify_file = causes[i].file;
                break;
            }
        }
        if (classify_file) {
            char file[PATH_MAX + 2];
            if (!field(dir, "reset_file", file, sizeof(file)) || !*file)
                return 0;
            origin = !strcmp(file, DAEMON "\n") ? "-executable" : "-other";
        }
    }
    /* Only classify the length line. Never copy label bytes to the report. */
    int fd = openat(dir, "label", O_RDONLY | O_CLOEXEC);
    if (fd < 0)
        return 0;
    ssize_t n = read(fd, text, 3);
    close(fd);
    if (n < 2)
        return 0;
    const char *label;
    if (n == 3 && !memcmp(text, "-1\n", 3))
        label = "absent";
    else if (text[0] >= '0' && text[0] <= '9')
        label = "present";
    else
        return 0;
    int count = snprintf(category, size, "%s%s%s label-%s", state, reason, origin, label);
    return count > 0 && (size_t)count < size;
}

static int mapped(int proc)
{
    static const char *const required[] = { DAEMON, REQUIRED_LIBS };
    unsigned seen = 0;
    int fd = openat(proc, "maps", O_RDONLY | O_CLOEXEC);
    if (fd < 0)
        return 0;
    FILE *maps = fdopen(fd, "r");
    check(maps != NULL);
    char line[1024];
    while (fgets(line, sizeof(line), maps)) {
        char *path = strchr(line, '/');
        if (!path || !strstr(line, "r-xp"))
            continue;
        path[strcspn(path, "\n")] = 0;
        for (size_t i = 0; i < sizeof(required)/sizeof(*required); i++)
            if (!strcmp(path, required[i]))
                seen |= 1U << i;
    }
    int ok = feof(maps) && seen == (1U << (sizeof(required)/sizeof(*required))) - 1;
    fclose(maps);
    return ok;
}

int main(void)
{
    check(!getuid() && prctl(PR_GET_NO_NEW_PRIVS, 0L, 0L, 0L, 0L) == 1);
    check(access("/dev/__properties__", F_OK) && access("/dev/block", F_OK) &&
          access("/dev/tzdev", F_OK) && access("/dev/socket", F_OK));
    drop_identity(SYSTEM_UID, NULL);
    verify_system();
    pid_t pid = fork();
    check(pid >= 0);
    if (!pid) {
        check(dup2(2, 1) == 1);
        execl(DAEMON, DAEMON, (char *)NULL);
        _exit(1);
    }
    char path[64], last[64] = "", current[64];
    snprintf(path, sizeof(path), "/proc/%d", pid);
    int proc = open(path, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    check(proc >= 0);
    int missing = 0, stable = 0;
    for (int i = 0; i < 12 && stable < 2; i++) {
        usleep(250000);
        if (!mapped(proc))
            continue;
        int dir = openat(proc, "integrity", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
        if (dir < 0) {
            missing = errno == ENOENT;
            break;
        }
        if (sample(dir, current, sizeof(current))) {
            stable = !strcmp(last, current) ? stable + 1 : 1;
            strcpy(last, current);
        } else {
            stable = 0;
        }
        close(dir);
    }
    close(proc);
    int status;
    check(waitpid(pid, &status, 0) == pid && WIFEXITED(status) && WEXITSTATUS(status) == 255);
    if (missing) {
        puts("integrity-audit: unavailable");
        return 1;
    }
    check(stable == 2);
    printf("integrity-audit: %s\n", last);
    return 0;
}

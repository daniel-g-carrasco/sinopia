// SPDX-License-Identifier: GPL-3.0-or-later
/*
 * reboot-to [MODE]: restart the tablet, optionally into a named mode
 * ("download", "recovery"), with the reboot(2) system call. The mode
 * "poweroff" turns the tablet off instead.
 *
 * The probe has no Android init to ask for a reboot and toybox in the stock
 * ramdisk has no reboot applet, so this is a freestanding AArch64 program
 * with no C library.
 */
#include "../tools/reboot-call.h"

#define SYS_SYNC 81
#define SYS_EXIT 93
#define SYS_WRITE 64

#define MODE_POWER_OFF "poweroff"

static void say(const char *text)
{
    long length = 0;

    while (text[length])
        length++;
    syscall4(SYS_WRITE, 2, (long)text, length, 0);
}

static int same(const char *a, const char *b)
{
    while (*a && *a == *b) {
        a++;
        b++;
    }
    return *a == *b;
}

void start_c(long *stack)
{
    long argc = stack[0];
    char **argv = (char **)(stack + 1);

    syscall4(SYS_SYNC, 0, 0, 0, 0);
    if (argc > 1 && same(argv[1], MODE_POWER_OFF))
        reboot_call(REBOOT_CMD_POWER_OFF, 0);
    else if (argc > 1)
        reboot_call(REBOOT_CMD_RESTART2, argv[1]);
    else
        reboot_call(REBOOT_CMD_RESTART, 0);

    /* reboot(2) only returns on failure. */
    say("reboot-to: the reboot system call failed\n");
    syscall4(SYS_EXIT, 1, 0, 0, 0);
}

__asm__(".text\n"
        ".global _start\n"
        "_start:\n"
        "    mov x29, #0\n"
        "    mov x0, sp\n"
        "    bl start_c\n");

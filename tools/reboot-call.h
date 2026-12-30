/* SPDX-License-Identifier: GPL-2.0-or-later */
/* AArch64 reboot(2) for the probe and the mainline trial. */
#ifndef S10FE_REBOOT_CALL_H
#define S10FE_REBOOT_CALL_H

#define SYS_REBOOT 142
#define REBOOT_MAGIC1 0xfee1deadL
#define REBOOT_MAGIC2 672274793L
#define REBOOT_CMD_RESTART 0x01234567L
#define REBOOT_CMD_RESTART2 0xa1b2c3d4L
#define REBOOT_CMD_POWER_OFF 0x4321fedcL

static inline long syscall4(long number, long a, long b, long c, long d)
{
    register long x8 __asm__("x8") = number;
    register long x0 __asm__("x0") = a;
    register long x1 __asm__("x1") = b;
    register long x2 __asm__("x2") = c;
    register long x3 __asm__("x3") = d;

    __asm__ volatile("svc #0"
                     : "+r"(x0)
                     : "r"(x8), "r"(x1), "r"(x2), "r"(x3)
                     : "memory");
    return x0;
}

static inline long reboot_call(long command, const char *mode)
{
    return syscall4(SYS_REBOOT, REBOOT_MAGIC1, REBOOT_MAGIC2, command, (long)mode);
}

#endif

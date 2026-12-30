/* SPDX-License-Identifier: GPL-2.0-only */
/* AYH3 PMU handoff and watchdog constants. See docs/mainline-study.md. */
#define PMU_BASE 0x11860000
#define PMU_SIZE 0x10000
#define INFORM2 0xb8
#define INFORM2_NORMAL_MASK 0x00ff0000
#define INFORM2_NORMAL_VALUE 0x004e0000
#define INFORM3 0xbc
#define INFORM3_DOWNLOAD 0x12345601
#define PMU_SWRESET 0x3c00
#define PMU_SWRESET_VALUE 0x2
#define PMU_RESET_PRIORITY 128
#define WDT_BASE 0x10050000
#define WDT_SIZE 0x100
#define WDT_IRQ 766
#define WDT_SOURCE_HZ 25600000
#define WDT_CLUSTER 0
/* Observed on 2026-12-29. The build checks the upper end of the Image span. */
#define IMAGE_LOAD_ADDR 0x80050000
#define LOADER_INITRD_START 0x85100000

// SPDX-License-Identifier: GPL-3.0-or-later
#ifndef SINOPIA_CPIF_H
#define SINOPIA_CPIF_H

#include <stdint.h>
#include <sys/ioctl.h>

/* AYH3: drivers/soc/samsung/exynos/cpif/modem_prj.h:45–104,147–153,214–228. */
struct cpif_image {
	uint64_t buffer;
	uint32_t total;
	uint32_t destination;
	uint32_t source;
	uint32_t mode;
	uint32_t length;
} __attribute__((packed));

struct cpif_security {
	uint32_t mode;
	uint32_t first;
	uint32_t second;
	uint32_t reserved;
} __attribute__((packed));

_Static_assert(sizeof(struct cpif_image) == 28, "CP image ABI");
_Static_assert(sizeof(struct cpif_security) == 16, "CP security ABI");

#define CPIF_MAGIC 'o'
#define CPIF_POWER_ON _IO(CPIF_MAGIC, 0x19)
#define CPIF_POWER_OFF _IO(CPIF_MAGIC, 0x20)
#define CPIF_START_CP_BOOTLOADER _IOW(CPIF_MAGIC, 0x22, uint32_t)
#define CPIF_COMPLETE_NORMAL_BOOTUP _IO(CPIF_MAGIC, 0x23)
#define CPIF_GET_CP_STATUS _IO(CPIF_MAGIC, 0x27)
#define CPIF_GET_TIME_AFTER_RESET _IOR(CPIF_MAGIC, 0x28, int64_t)
#define CPIF_GET_VERSION _IOR(CPIF_MAGIC, 0x56, char[20])
#define CPIF_LOAD_CP_IMAGE _IOW(CPIF_MAGIC, 0x40, struct cpif_image)
#define CPIF_REQ_SECURITY _IOW(CPIF_MAGIC, 0x53, struct cpif_security)

enum {
	CPIF_OFFLINE = 0,
	CPIF_NORMAL = 0,
	CPIF_VERIFY_BOOT = 0,
	CPIF_REINIT = 2,
	CPIF_VERIFY_TOC = 7,
	CPIF_VERIFY_VSS = 12,
};

/* What secure firmware answers to REINIT on AYH3 when the modem has never run. Stock cbd
 * (CBD-V3-20241202R1) logs it as a failure, 0xb, and goes on: seen in Android's log on this
 * tablet, 2026-12-29. cpboot_v3 accepts the same value for REINIT alone (BootDumpModap.cpp).
 */
enum { CPIF_REINIT_FIRST_BOOT = 11 };

/* cpboot_v3 @ 4ad6097665af: Protocol.h:49–56, Type.h:236 (directory layout);
 * BootDumpModap.cpp:21–22,434–472,530–604 (mask and transfers).
 */
enum {
	TOC_BYTES = 512,
	TOC_ENTRY_BYTES = 32,
	TOC_NAME_BYTES = 12,
	CPIF_ADDRESS_MASK = 0x3fffffff,
	CPIF_CHUNK_BYTES = 62 * 1024,
};

/* AYH3: s5e8855-cp-s5338-sipc.dtsi:609–632; link_device.c:4065. */
enum {
	CPIF_CP_BYTES = 0x0ca00000,
	CPIF_VSS_BYTES = 0x00700000,
};

/* cpboot_v3: Protocol.h:32–36, Protocol.cpp:44–90, ProtocolSipc.cpp:68–90,164–200. */
enum {
	CPIF_BOOT_DONE = 0x900d,
	CPIF_BOOT_ACK = 0xa00d,
	CPIF_FIN = 0x9f00,
	CPIF_FIN_ACK = 0xaf00,
	CPIF_ACK_TIMEOUT_MS = 30000,
};

#endif

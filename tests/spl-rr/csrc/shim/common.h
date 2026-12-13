/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * Shim for the SPL code that tests/spl-rr runs on the host unchanged:
 * drivers/mtd/nand/raw/sunxi_nand_spl.c (with P14, P18 and P17, which
 * includes sunxi_nand_spl_hynix_rr.c), and the functions that
 * csrc/test_spl_rr.c copies out of common/spl/spl_nand.c and
 * arch/arm/mach-sunxi/board.c. Register accesses go to the NFC model of
 * tests/equivalence/format (nfcsim.c) at the real SUNXI_NFC_BASE; console
 * output goes to the log of the test. The configuration comes from
 * generated/autoconf.h (the .config of the ctnand-rr-bc build) through
 * U-Boot's include/linux/kconfig.h, with CONFIG_SPL_BUILD set.
 */
#ifndef SHIM_SPLRR_COMMON_H
#define SHIM_SPLRR_COMMON_H

#include <stdio.h>
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <errno.h>
#include "nfcsim.h"

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef unsigned long ulong;

#define SUNXI_NFC_BASE		0x01c03000
#define readl(a)		emu_readl((uintptr_t)(a))
#define writel(v, a)		emu_writel((v), (uintptr_t)(a))
#define memcpy_fromio(d, s, n)	memcpy((d), (const void *)(uintptr_t)(s), (n))
#define udelay(x)		do { } while (0)
#define ARRAY_SIZE(a)		(sizeof(a) / sizeof((a)[0]))
#define ALIGN(x, a)		(((x) + (a) - 1) & ~((a) - 1))
#define NAND_CMD_RESET		0xff
#define NAND_CMD_READID		0x90
#define __weak			__attribute__((weak))
#define debug(...)		do { } while (0)

/* console of the SPL: into the test's log */
int con_printf(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
int con_puts(const char *s);
#define printf con_printf
#define puts con_puts

static inline int fls(int x)
{
	return x ? 32 - __builtin_clz((unsigned int)x) : 0;
}

/* nand_deselect(): clock gates of the CCM, a dummy here */
struct sunxi_ccm_reg {
	u32 ahb_gate0, ahb_gate1, nand0_clk_cfg;
};
extern struct sunxi_ccm_reg shim_ccm;
#define SUNXI_CCM_BASE		(&shim_ccm)
#define clrbits_le32(p, b)	(*(p) &= ~(u32)(b))
#define CLK_GATE_OPEN		1
#define AHB_GATE_OFFSET_NAND0	13
#define AHB_GATE_OFFSET_DMA	6
#define CCM_NAND_CTRL_ENABLE	(1u << 31)
#define AHB_DIV_1		0

void board_nand_init(void);
int nand_spl_load_image(uint32_t offs, unsigned int size, void *dest);
void nand_init(void);
void nand_deselect(void);

#endif

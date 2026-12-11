/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * Shim that lets U-Boot's drivers/mtd/nand/raw/sunxi_nand_spl.c compile on
 * the host unchanged: register accesses go to the NFC model (nfcsim.c),
 * which is mapped at the real SUNXI_NFC_BASE.
 */
#ifndef SHIM_SPL_COMMON_H
#define SHIM_SPL_COMMON_H

#include <stdio.h>
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <errno.h>
#include "../nfcsim.h"

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;

#define SUNXI_NFC_BASE		0x01c03000
#define readl(a)		emu_readl((uintptr_t)(a))
#define writel(v, a)		emu_writel((v), (uintptr_t)(a))
#define memcpy_fromio(d, s, n)	memcpy((d), (const void *)(uintptr_t)(s), (n))
#define udelay(x)		do { } while (0)
#define ARRAY_SIZE(a)		(sizeof(a) / sizeof((a)[0]))
#define ALIGN(x, a)		(((x) + (a) - 1) & ~((a) - 1))
#define NAND_CMD_RESET		0xff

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

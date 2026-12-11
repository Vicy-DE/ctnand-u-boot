// SPDX-License-Identifier: GPL-2.0-or-later
/*
 * Read of one boot0 page with the NFC set up the way the A20 boot ROM reads
 * boot0: page command, one 1 KiB sector in sequential (syndrome) layout,
 * BCH 64 bit, randomizer seed 0x4a80, erased-page exception on. These are
 * the register values of the BSP's NFC_Read_1K()/_read_single_page_1K()
 * (nfc_w.c, nand_phy.c) and of the image builder's boot0 mode; the ROM code
 * itself is not available. Unlike the BSP reader it does not re-read
 * without the randomizer when 60 or more bits were corrected, so it shows
 * the ECC engine's own margin.
 */
#include <string.h>
#include "nfcsim.h"

#define REG(o)		(EMU_NFC_BASE + (o))

int brom_read_1k(int page, uint8_t *buf, uint32_t *ecc_st, int *nbits)
{
	static uint8_t dma[1024];

	emu_owner(EMU_BROM);
	emu_set_dma(dma, sizeof(dma));
	emu_writel(1 | (3 << 8), REG(0x00));		/* CTL: EN, 8 KiB page */
	emu_writel(8192, REG(0xa0));			/* SPARE_AREA */
	emu_writel(1, REG(0x1c));			/* SECTOR_NUM */
	emu_writel(1024, REG(0x20));			/* CNT */
	emu_writel((0x4a80u << 16) | (8 << 12) | (1 << 9) | (1 << 4) | 1,
		   REG(0x34));				/* ECC_CTL */
	emu_writel((page & 0xffff) << 16, REG(0x14));
	emu_writel(page >> 16, REG(0x18));
	emu_writel((0xe0 << 16) | (0x05 << 8) | 0x30, REG(0x28));
	emu_writel((2u << 30) | (1 << 25) | (1 << 24) | (1 << 23) | (1 << 22) |
		   (1 << 21) | (1 << 19) | (4 << 16) | 0x00, REG(0x24));
	*ecc_st = emu_readl(REG(0x38));
	*nbits = emu_readl(REG(0x40)) & 0xff;
	memcpy(buf, dma, 1024);
	return (*ecc_st & 1) ? -1 : 0;
}

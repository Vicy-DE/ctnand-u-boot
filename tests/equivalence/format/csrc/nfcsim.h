/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * Software model of the Allwinner A10/A20 NAND flash controller (NFC) and
 * of the Hynix H27UCG8T2ATR-BC behind it, for the ctnand format tests.
 *
 * The register file and SRAM live at the A20 NFC address 0x01c03000 in the
 * test process, so that unmodified driver code (which uses integer
 * addresses, 32-bit pointers or "regs + offset") runs against it.
 */
#ifndef NFCSIM_H
#define NFCSIM_H

#include <stdint.h>
#include <stddef.h>

#define EMU_NFC_BASE		0x01c03000UL

/* chip geometry (H27UCG8T2ATR-BC, as in nand_ids.c of Linux and U-Boot) */
#define EMU_PAGE		8192
#define EMU_OOB			640
#define EMU_RAW			(EMU_PAGE + EMU_OOB)
#define EMU_PPB			256
#define EMU_BLOCKS		4096

int emu_init(void);
uint32_t emu_readl(uintptr_t addr);
void emu_writel(uint32_t val, uintptr_t addr);
void emu_set_dma(void *buf, uint32_t len);
enum { EMU_LINUX, EMU_UBOOT, EMU_BSP, EMU_SPL, EMU_BROM, EMU_OWNERS };
void emu_owner(int id);
void *emu_alloc32(size_t len);		/* buffer below 4 GiB (BSP DMA) */

/* raw flash access for the harness (no controller involved) */
void flash_reset(void);
void flash_erase_block(uint32_t block);
int flash_get_page(uint32_t page, uint8_t *buf);	/* 1: erased */
void flash_put_page(uint32_t page, const uint8_t *buf);
int flash_block_used(uint32_t block);

/* ECC engine model, shared with the harness for direct checks */
int emu_ecc_bytes(int strength);
int emu_ecc_encode(int strength, const uint8_t *data, int len, uint8_t *parity);
int emu_ecc_decode(int strength, uint8_t *data, int len, const uint8_t *parity);
uint16_t emu_lfsr_step(uint16_t state, int count);
void emu_scramble(uint16_t seed, int skip_bits, uint8_t *buf, int len);

/* trace of chip-level operations (for the evidence log) */
struct emu_stats {
	unsigned long programs, erases, reads, ecc_ops, page_ops;
	unsigned long ecc_fail, pattern_found;
};
extern struct emu_stats emu_stats;
extern int emu_verbose;

#endif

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

/*
 * Read-retry model of the H27UCG8T2ATR-BC (tests/spl-rr; off after
 * emu_init(), and then the chip behaves as before):
 *  - eight parameter registers CC BF AA AB CD AD AE AF, written by frames
 *    "36h, address, data, ..., 16h"; RESET (FFh) does not change them, nor
 *    does any reset of the test (they survive warm resets, as on the chip);
 *  - the OTP page: after the frame FFh=40h CCh=4Dh and 17h 04h 19h, the
 *    read of row 0x200 returns the 2 + 1024 bytes of otp[]; FFh leaves it;
 *  - each array read (30h) applies the registers; a page decodes only if
 *    they hold row L of the table and bit L is set in the page's level
 *    mask (default: level 0 only); otherwise the read is corrupted beyond
 *    any ECC;
 *  - stuck: after a reset in the middle of an operation the chip ignores
 *    every command and address until FFh; data out repeats the first ID
 *    byte (ad ad ad .., as on the bench board);
 *  - a transient fault: every array read is corrupted until the test's
 *    count of NAND inits reaches glitch_until_init.
 * The state lives in shared memory, so that it survives the forked SPL
 * runs of a test, like the chip survives a reset of the SoC.
 */
struct emu_rr {
	int enabled;
	uint8_t table[8][8];		/* [level][register], as the OTP holds it */
	uint8_t otp[2 + 1024];
	uint8_t reg[256];		/* written registers */
	uint8_t applied[256];		/* in use since the last array read */
	int stuck;
	unsigned int inits;		/* NAND inits of the SPL run (set by the test) */
	unsigned int glitch_until_init;	/* array reads corrupted before this init */
	uint8_t default_mask;		/* levels at which a page decodes */
	uint32_t mask_page[64];
	uint8_t mask_val[64];
	int nmask;
	/* protocol state */
	int setp;			/* 1: want address, 2: want data, 3: pair seen */
	uint8_t cur_addr, staged_addr[16], staged_val[16];
	int nstaged;
	int otp_stage, otp_mode, after_ff;
	/* counters */
	unsigned long otp_reads, otp_exits, frames, resets, array_reads, corrupted,
		      violations, ignored, program_erase;
};
extern struct emu_rr *emu_rr;
void emu_rr_enable(const uint8_t table[8][8], int level);
int emu_rr_level(const uint8_t *regs);	/* row of the table, -1 none */
void emu_rr_page_mask(uint32_t page, uint8_t mask);
void emu_set_id(const uint8_t *id);

/* trace of chip-level operations (for the evidence log) */
struct emu_stats {
	unsigned long programs, erases, reads, ecc_ops, page_ops;
	unsigned long ecc_fail, pattern_found;
};
extern struct emu_stats emu_stats;
extern int emu_verbose;

#endif

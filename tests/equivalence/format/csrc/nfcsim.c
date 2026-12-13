// SPDX-License-Identifier: GPL-2.0-or-later
/*
 * Model of the Allwinner A10/A20 NAND flash controller and of the
 * H27UCG8T2ATR-BC chip, at register level.
 *
 * What the model implements, and where each rule comes from:
 *
 * - Randomizer: 15-bit Fibonacci LFSR x^15 + x^14 + 1 (lfsr_step() of
 *   tools/sunxi-spl-image-builder.c == sunxi_nfc_randomizer_step() of both
 *   sunxi_nand.c). A transfer of N bytes with seed S XORs byte k with the
 *   low 8 bits of step(S, 15 + 8k) (scramble() in the image builder). In an
 *   ECC operation the OOB bytes (4 user bytes + parity) continue the stream
 *   at step(S, 8 * ecc_block + 15): "which is what the randomizer engine
 *   does internally before de/scrambling OOB data" (comment above
 *   sunxi_nfc_randomizer_ecc1024_seeds in Linux sunxi_nand.c).
 * - BCH: GF(2^14), primitive polynomial 0x5803, codeword = ecc_block data
 *   bytes + 4 user-data bytes, bit order reversed in every byte
 *   (encode_bch()/swap_bits() in the image builder; U-Boot lib/bch.c).
 *   Parity length ceil(14 t / 8) rounded up to even ("HW ECC always work
 *   with even numbers of ECC bytes", both sunxi_nand.c).
 * - ECC modes 0..8 = 16, 24, 28, 32, 40, 48, 56, 60, 64 bits
 *   (strengths[] of both sunxi_nand.c, ecc_tab[] of the BSP _check_ecc()).
 * - Layout of the page command (NFC_PAGE_OP, used by the BSP and by Linux'
 *   DMA path): step i has its data at column i*block and its 4+parity OOB
 *   bytes at SPARE_AREA + i*(4+parity); with NFC_SEQ the OOB bytes follow
 *   the data directly (column i*(block+4+parity)). The interleaved rule is
 *   the one the PIO paths of Linux, U-Boot and the SPL program explicitly;
 *   the hardware's page command matching it is established on hardware
 *   (on boards #2 to #4, U-Boot's PIO reader reads BSP page-command pages).
 * - Erased/pattern detection: if all raw bytes of a step (data, user data,
 *   parity) are 0xff (or all 0x00) the step reports NFC_ECC_PAT_FOUND and
 *   PAT_ID bit 0 = 1 for 0xff; with NFC_ECC_EXCEPTION set no ECC error is
 *   reported for it. Driver evidence: sunxi_nfc_hw_ecc_correct() (Linux),
 *   the SPL's "first chunk is empty" check, the BSP comment in
 *   _enable_ecc().
 * - Chip: ONFI-style command set (00/30, 05/E0, 80/85/10, 60/D0, 70, 90,
 *   FF), 5 address cycles, programming can only clear bits (AND).
 *
 * The register file and SRAM are mapped at the real NFC address, see
 * nfcsim.h.
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <stdint.h>
#include <linux/bch.h>
#include "nfcsim.h"

/* registers (offsets as in all three drivers) */
#define R_CTL		0x00
#define R_ST		0x04
#define R_INT		0x08
#define R_ADDR_LOW	0x14
#define R_ADDR_HIGH	0x18
#define R_SECTOR_NUM	0x1c
#define R_CNT		0x20
#define R_CMD		0x24
#define R_RCMD_SET	0x28
#define R_WCMD_SET	0x2c
#define R_IO_DATA	0x30
#define R_ECC_CTL	0x34
#define R_ECC_ST	0x38
#define R_ECC_CNT0	0x40
#define R_USER_DATA	0x50
#define R_SPARE_AREA	0xa0
#define R_PAT_ID	0xa4
#define R_RAM0		0x400

#define CTL_RESET	(1u << 1)
#define ST_CMD_INT	(1u << 1)
#define ST_DMA_INT	(1u << 2)
#define ST_FIFO		(1u << 3)

#define E_EN		(1u << 0)
#define E_EXCEPTION	(1u << 4)
#define E_BLOCK_512	(1u << 5)
#define E_RANDOM_EN	(1u << 9)

#define C_SEND_ADR	(1u << 19)
#define C_ACCESS_DIR	(1u << 20)
#define C_DATA_TRANS	(1u << 21)
#define C_SEND_CMD1	(1u << 22)
#define C_SEND_CMD2	(1u << 24)
#define C_SEQ		(1u << 25)

struct emu_stats emu_stats;
int emu_verbose;

static volatile uint8_t *mmio;
static uint8_t *blocks[EMU_BLOCKS];	/* NULL: erased */
static uint8_t *dma_buf;
static uint32_t dma_len;

/* ---------------------------------------------------------------- flash */

static uint8_t *page_ptr(uint32_t page, int alloc)
{
	uint32_t blk = page / EMU_PPB;

	if (blk >= EMU_BLOCKS)
		return NULL;
	if (!blocks[blk]) {
		if (!alloc)
			return NULL;
		blocks[blk] = malloc((size_t)EMU_PPB * EMU_RAW);
		memset(blocks[blk], 0xff, (size_t)EMU_PPB * EMU_RAW);
	}
	return blocks[blk] + (size_t)(page % EMU_PPB) * EMU_RAW;
}

void flash_erase_block(uint32_t block)
{
	if (block < EMU_BLOCKS && blocks[block]) {
		free(blocks[block]);
		blocks[block] = NULL;
	}
}

void flash_reset(void)
{
	uint32_t b;

	for (b = 0; b < EMU_BLOCKS; b++)
		flash_erase_block(b);
}

int flash_get_page(uint32_t page, uint8_t *buf)
{
	uint8_t *p = page_ptr(page, 0);

	if (!p) {
		memset(buf, 0xff, EMU_RAW);
		return 1;
	}
	memcpy(buf, p, EMU_RAW);
	return 0;
}

void flash_put_page(uint32_t page, const uint8_t *buf)
{
	uint8_t *p = page_ptr(page, 1);

	if (p)
		memcpy(p, buf, EMU_RAW);
}

int flash_block_used(uint32_t block)
{
	return block < EMU_BLOCKS && blocks[block] != NULL;
}

/* ----------------------------------------------------------------- chip */

enum { CH_IDLE, CH_READ, CH_PROG, CH_STATUS, CH_ID };

static struct {
	int state;
	int last_cmd;
	uint8_t addr[8];
	int naddr;
	uint32_t row;
	uint32_t col;
	uint8_t reg[EMU_RAW];	/* page (cache) register */
	int nid;
} chip;

static uint8_t chip_id[8] = { 0xad, 0xde, 0x94, 0xda, 0x74, 0xc4, 0, 0 };

void emu_set_id(const uint8_t *id)
{
	memcpy(chip_id, id, sizeof(chip_id));
}

/* ------------------------------------------- read-retry model (spl-rr) */

struct emu_rr *emu_rr;
static const uint8_t rr_regs[8] = { 0xcc, 0xbf, 0xaa, 0xab, 0xcd, 0xad, 0xae, 0xaf };

void emu_rr_enable(const uint8_t table[8][8], int level)
{
	struct emu_rr *r = emu_rr;
	int l, i;

	memset(r, 0, sizeof(*r));
	r->enabled = 1;
	memcpy(r->table, table, sizeof(r->table));
	/* OTP: header 08 08, eight copies of values and inverses */
	r->otp[0] = 8;
	r->otp[1] = 8;
	for (int c = 0; c < 8; c++)
		for (l = 0; l < 8; l++)
			for (i = 0; i < 8; i++) {
				r->otp[2 + 128 * c + 8 * l + i] = table[l][i];
				r->otp[2 + 128 * c + 64 + 8 * l + i] = ~table[l][i];
			}
	for (i = 0; i < 8; i++)
		r->reg[rr_regs[i]] = table[level][i];
	memcpy(r->applied, r->reg, sizeof(r->applied));
	r->default_mask = 0x01;
}

int emu_rr_level(const uint8_t *regs)
{
	for (int l = 0; l < 8; l++) {
		int i;

		for (i = 0; i < 8 && regs[rr_regs[i]] == emu_rr->table[l][i]; i++)
			;
		if (i == 8)
			return l;
	}
	return -1;
}

void emu_rr_page_mask(uint32_t page, uint8_t mask)
{
	struct emu_rr *r = emu_rr;

	if (r->nmask < 64) {
		r->mask_page[r->nmask] = page;
		r->mask_val[r->nmask++] = mask;
	}
}

static uint8_t rr_mask(uint32_t page)
{
	for (int i = 0; i < emu_rr->nmask; i++)
		if (emu_rr->mask_page[i] == page)
			return emu_rr->mask_val[i];
	return emu_rr->default_mask;
}

static int rr_on(void)
{
	return emu_rr && emu_rr->enabled;
}

static void chip_latch_addr(void)
{
	int n = chip.naddr;

	switch (chip.last_cmd) {
	case 0x00: case 0x80:		/* column (2) + row */
		chip.col = chip.addr[0] | (chip.addr[1] << 8);
		chip.row = 0;
		for (int i = 2; i < n; i++)
			chip.row |= (uint32_t)chip.addr[i] << ((i - 2) * 8);
		break;
	case 0x05: case 0x85:		/* column only */
		chip.col = chip.addr[0] | (n > 1 ? chip.addr[1] << 8 : 0);
		break;
	case 0x60:			/* row only */
		chip.row = 0;
		for (int i = 0; i < n; i++)
			chip.row |= (uint32_t)chip.addr[i] << (i * 8);
		break;
	default:
		break;
	}
}

static void chip_addr(const uint8_t *a, int n)
{
	if (rr_on()) {
		struct emu_rr *r = emu_rr;

		r->after_ff = 0;
		if (r->stuck) {
			r->ignored++;
			return;
		}
		if (r->setp == 1 || r->setp == 3) {
			r->cur_addr = a[n - 1];
			r->setp = 2;
			return;
		}
		if (r->setp == 2) {
			r->violations++;
			r->setp = 0;
		}
	}
	memcpy(chip.addr, a, n);
	chip.naddr = n;
	chip_latch_addr();
}

/* corrupt the page register beyond any ECC: a bit in every 8th byte */
static void rr_corrupt(void)
{
	for (int i = 0; i < EMU_RAW; i += 8)
		chip.reg[i] ^= 0x10;
	emu_rr->corrupted++;
}

/* 1: the read-retry model took the command */
static int rr_cmd(int c)
{
	struct emu_rr *r = emu_rr;
	int was_ff = r->after_ff;

	r->after_ff = 0;
	switch (c) {
	case 0x80: case 0x81: case 0x85: case 0x10: case 0x11: case 0x15:
	case 0x1a: case 0x60: case 0xd0: case 0xd1:
		r->program_erase++;
		break;
	}
	if (c == 0xff) {
		r->stuck = 0;
		r->setp = 0;
		r->nstaged = 0;
		r->otp_stage = 0;
		r->otp_mode = 0;
		r->after_ff = 1;
		r->resets++;
		return 0;		/* and the chip's own reset */
	}
	if (r->stuck) {
		r->ignored++;
		return 1;
	}
	if (r->setp) {
		if (c == 0x16 && r->setp == 3) {
			for (int i = 0; i < r->nstaged; i++)
				r->reg[r->staged_addr[i]] = r->staged_val[i];
			r->otp_stage = r->nstaged == 2 && r->staged_addr[0] == 0xff &&
				       r->staged_val[0] == 0x40 && r->staged_addr[1] == 0xcc &&
				       r->staged_val[1] == 0x4d;
			r->frames++;
		} else {
			r->violations++;
		}
		r->setp = 0;
		r->nstaged = 0;
		return 1;
	}
	switch (c) {
	case 0x36:
		r->setp = 1;
		r->nstaged = 0;
		r->otp_stage = 0;
		return 1;
	case 0x17: case 0x04: case 0x19:
		if (r->otp_stage == (c == 0x17 ? 1 : c == 0x04 ? 2 : 3))
			r->otp_mode = ++r->otp_stage == 4;
		else
			r->violations++, r->otp_stage = 0;
		return 1;
	case 0x38:
		if (was_ff)
			r->otp_exits++;
		else
			r->violations++;
		return 1;
	case 0x16:
		r->violations++;
		return 1;
	case 0x30:
		if (r->otp_mode) {
			memset(chip.reg, 0xff, EMU_RAW);
			if (chip.row == 0x200)
				memcpy(chip.reg, r->otp, sizeof(r->otp));
			else
				r->violations++;
			chip.state = CH_READ;
			chip.last_cmd = c;
			r->otp_reads++;
			return 1;
		}
		return 0;		/* array read: see chip_cmd() */
	default:
		return 0;
	}
}

static void chip_cmd(int c)
{
	uint8_t *p;

	if (rr_on() && rr_cmd(c))
		return;
	switch (c) {
	case 0x00: case 0x05: case 0x60:
		chip.naddr = 0;
		break;
	case 0x30:			/* READSTART: array -> page register */
		p = page_ptr(chip.row, 0);
		if (chip.row >= (uint32_t)EMU_BLOCKS * EMU_PPB)
			memset(chip.reg, 0xff, EMU_RAW);
		else if (p)
			memcpy(chip.reg, p, EMU_RAW);
		else
			memset(chip.reg, 0xff, EMU_RAW);
		chip.state = CH_READ;
		emu_stats.reads++;
		if (rr_on()) {
			struct emu_rr *r = emu_rr;
			int l;

			memcpy(r->applied, r->reg, sizeof(r->applied));
			l = emu_rr_level(r->applied);
			r->array_reads++;
			if (r->inits < r->glitch_until_init ||
			    l < 0 || !(rr_mask(chip.row) & (1u << l))) {
				rr_corrupt();
			}
		}
		break;
	case 0xe0:			/* RNDOUTSTART: column already latched */
		chip.state = CH_READ;
		break;
	case 0x80:			/* SEQIN */
		memset(chip.reg, 0xff, EMU_RAW);
		chip.naddr = 0;
		chip.state = CH_PROG;
		break;
	case 0x85:			/* RNDIN */
		chip.naddr = 0;
		break;
	case 0x10:			/* PAGEPROG: bits can only be cleared */
		if (chip.state == CH_PROG) {
			p = page_ptr(chip.row, 1);
			if (p)
				for (int i = 0; i < EMU_RAW; i++)
					p[i] &= chip.reg[i];
			emu_stats.programs++;
			if (emu_verbose)
				fprintf(stderr, "emu: program page %u\n", chip.row);
		}
		chip.state = CH_IDLE;
		break;
	case 0xd0:			/* ERASE2 */
		flash_erase_block(chip.row / EMU_PPB);
		emu_stats.erases++;
		chip.state = CH_IDLE;
		break;
	case 0x70:
		chip.state = CH_STATUS;
		break;
	case 0x90:
		chip.state = CH_ID;
		chip.nid = 0;
		break;
	case 0xff:
		chip.state = CH_IDLE;
		break;
	default:
		break;
	}
	chip.last_cmd = c;
}

static void chip_out(uint8_t *buf, int n)
{
	if (rr_on() && emu_rr->stuck) {
		memset(buf, chip_id[0], n);
		return;
	}
	for (int i = 0; i < n; i++) {
		switch (chip.state) {
		case CH_READ:
			buf[i] = chip.col < EMU_RAW ? chip.reg[chip.col] : 0xff;
			chip.col++;
			break;
		case CH_STATUS:
			buf[i] = 0xe0;		/* ready, not write protected */
			break;
		case CH_ID:
			buf[i] = chip_id[chip.nid++ & 7];
			break;
		default:
			buf[i] = 0xff;
		}
	}
}

static void chip_in(const uint8_t *buf, int n)
{
	if (rr_on()) {
		struct emu_rr *r = emu_rr;

		r->after_ff = 0;
		if (r->stuck) {
			r->ignored++;
			return;
		}
		if (r->setp == 2 && n == 1 && r->nstaged < 16) {
			r->staged_addr[r->nstaged] = r->cur_addr;
			r->staged_val[r->nstaged++] = buf[0];
			r->setp = 3;
			return;
		}
		if (r->setp) {
			r->violations++;
			r->setp = 0;
		}
	}
	for (int i = 0; i < n; i++) {
		if (chip.state == CH_PROG && chip.col < EMU_RAW)
			chip.reg[chip.col] = buf[i];
		chip.col++;
	}
}

/* ----------------------------------------------------- randomizer / BCH */

uint16_t emu_lfsr_step(uint16_t state, int count)
{
	state &= 0x7fff;
	while (count--)
		state = ((state >> 1) |
			 ((((state >> 0) ^ (state >> 1)) & 1) << 14)) & 0x7fff;
	return state;
}

void emu_scramble(uint16_t seed, int skip_bits, uint8_t *buf, int len)
{
	uint16_t state = emu_lfsr_step(seed, skip_bits);

	for (int i = 0; i < len; i++) {
		buf[i] ^= state;
		state = emu_lfsr_step(state, 8);
	}
}

static const int strengths[] = { 16, 24, 28, 32, 40, 48, 56, 60, 64 };
static struct bch_control *bchs[9];

int emu_ecc_bytes(int strength)
{
	int b = (strength * 14 + 7) / 8;

	return b + (b & 1);
}

static struct bch_control *get_bch(int strength)
{
	for (int i = 0; i < 9; i++) {
		if (strengths[i] != strength)
			continue;
		if (!bchs[i])
			bchs[i] = init_bch(14, strength, 0x5803);
		return bchs[i];
	}
	return NULL;
}

static void swap_bits(uint8_t *buf, int len)
{
	for (int j = 0; j < len; j++) {
		uint8_t b = buf[j], r = 0;

		for (int i = 0; i < 8; i++)
			if (b & (1 << i))
				r |= 1 << (7 - i);
		buf[j] = r;
	}
}

int emu_ecc_encode(int strength, const uint8_t *data, int len, uint8_t *parity)
{
	struct bch_control *bch = get_bch(strength);
	int eb = emu_ecc_bytes(strength);
	uint8_t tmp[1100];

	if (!bch || len > (int)sizeof(tmp))
		return -1;
	memcpy(tmp, data, len);
	memset(parity, 0, eb);
	swap_bits(tmp, len);
	encode_bch(bch, tmp, len, parity);
	swap_bits(parity, eb);
	return 0;
}

/* corrects data in place; returns bit errors corrected or -1 */
int emu_ecc_decode(int strength, uint8_t *data, int len, const uint8_t *parity)
{
	struct bch_control *bch = get_bch(strength);
	unsigned int errloc[64];
	uint8_t tmp[1100], recv[128];
	int n;

	if (!bch || len > (int)sizeof(tmp))
		return -1;
	memcpy(tmp, data, len);
	memcpy(recv, parity, bch->ecc_bytes);
	swap_bits(tmp, len);
	swap_bits(recv, bch->ecc_bytes);
	n = decode_bch(bch, tmp, len, recv, NULL, NULL, errloc);
	if (n < 0)
		return -1;
	for (int i = 0; i < n; i++)
		if (errloc[i] < (unsigned int)len * 8)
			tmp[errloc[i] >> 3] ^= 1 << (errloc[i] & 7);
	swap_bits(tmp, len);
	memcpy(data, tmp, len);
	return n;
}

/* ------------------------------------------------------------- the NFC */

static inline uint32_t reg(int off)
{
	return *(volatile uint32_t *)(mmio + off);
}

static inline void reg_set(int off, uint32_t v)
{
	*(volatile uint32_t *)(mmio + off) = v;
}

static uint8_t last_raw[1024];		/* raw bytes of the last data read */
static int last_raw_n;

struct ecc_cfg {
	int en, rand, exc, block, strength, eb;
	uint16_t seed;
};

static struct ecc_cfg ecc_cfg(void)
{
	uint32_t e = reg(R_ECC_CTL);
	struct ecc_cfg c;
	int mode = (e >> 12) & 0xf;

	c.en = !!(e & E_EN);
	c.rand = !!(e & E_RANDOM_EN);
	c.exc = !!(e & E_EXCEPTION);
	c.block = (e & E_BLOCK_512) ? 512 : 1024;
	c.strength = strengths[mode > 8 ? 8 : mode];
	c.eb = emu_ecc_bytes(c.strength);
	c.seed = (e >> 16) & 0x7fff;
	return c;
}

static void send_addr(uint32_t cmd)
{
	uint8_t a[8];
	uint32_t lo = reg(R_ADDR_LOW), hi = reg(R_ADDR_HIGH);
	int n = ((cmd >> 16) & 7) + 1;

	for (int i = 0; i < 4; i++)
		a[i] = lo >> (8 * i);
	for (int i = 0; i < 4; i++)
		a[4 + i] = hi >> (8 * i);
	chip_addr(a, n);
}

static void set_col(int c)
{
	uint8_t a[2] = { c & 0xff, c >> 8 };

	chip_addr(a, 2);
}

static int pattern(const uint8_t *a, int na, const uint8_t *b, int nb, uint8_t v)
{
	for (int i = 0; i < na; i++)
		if (a[i] != v)
			return 0;
	for (int i = 0; i < nb; i++)
		if (b[i] != v)
			return 0;
	return 1;
}

/*
 * One ECC step on read: data (already descrambled), raw data and the raw
 * OOB bytes of the step. Updates ECC_ST/ERR_CNT/USER_DATA for step i.
 */
static void ecc_read_step(struct ecc_cfg *c, int i, uint8_t *data,
			  const uint8_t *rawdata, const uint8_t *rawoob)
{
	uint8_t cw[1100], oob[128];
	int n = 4 + c->eb, pat = -1, nerr;
	uint32_t st = reg(R_ECC_ST), cnt;

	memcpy(oob, rawoob, n);
	if (c->rand)
		emu_scramble(c->seed, 8 * c->block + 15, oob, n);
	if (pattern(rawdata, c->block, rawoob, n, 0xff))
		pat = 1;
	else if (pattern(rawdata, c->block, rawoob, n, 0x00))
		pat = 0;

	emu_stats.ecc_ops++;
	if (pat >= 0) {
		emu_stats.pattern_found++;
		st |= 1u << (16 + i);
		reg_set(R_PAT_ID, (reg(R_PAT_ID) & ~1u) | pat);
		if (c->exc) {
			reg_set(R_ECC_ST, st);
			reg_set(R_USER_DATA + 4 * i, pat ? 0xffffffff : 0);
			return;
		}
	}
	memcpy(cw, data, c->block);
	memcpy(cw + c->block, oob, 4);
	nerr = emu_ecc_decode(c->strength, cw, c->block + 4, oob + 4);
	cnt = reg(R_ECC_CNT0 + (i & ~3));
	cnt &= ~(0xffu << ((i % 4) * 8));
	if (nerr < 0) {
		emu_stats.ecc_fail++;
		st |= 1u << i;
		cnt |= 0xffu << ((i % 4) * 8);
		/* data and user data stay as read */
		reg_set(R_USER_DATA + 4 * i, oob[0] | oob[1] << 8 | oob[2] << 16 |
			(uint32_t)oob[3] << 24);
	} else {
		memcpy(data, cw, c->block);
		cnt |= (uint32_t)nerr << ((i % 4) * 8);
		reg_set(R_USER_DATA + 4 * i, cw[c->block] | cw[c->block + 1] << 8 |
			cw[c->block + 2] << 16 | (uint32_t)cw[c->block + 3] << 24);
	}
	reg_set(R_ECC_CNT0 + (i & ~3), cnt);
	reg_set(R_ECC_ST, st);
}

static void ecc_write_oob(struct ecc_cfg *c, int i, const uint8_t *data,
			  uint8_t *out)
{
	uint8_t cw[1100];
	uint32_t u = reg(R_USER_DATA + 4 * i);

	memcpy(cw, data, c->block);
	for (int k = 0; k < 4; k++)
		cw[c->block + k] = u >> (8 * k);
	memcpy(out, cw + c->block, 4);
	emu_ecc_encode(c->strength, cw, c->block + 4, out + 4);
	if (c->rand)
		emu_scramble(c->seed, 8 * c->block + 15, out, 4 + c->eb);
	emu_stats.ecc_ops++;
}

static void normal_op(uint32_t cmd)
{
	struct ecc_cfg c = ecc_cfg();
	int type = cmd >> 30, wr = !!(cmd & C_ACCESS_DIR);
	uint8_t *ram = (uint8_t *)mmio + R_RAM0;
	uint8_t buf[1200];

	if (cmd & C_SEND_CMD1)
		chip_cmd(cmd & 0xff);
	if (cmd & C_SEND_ADR)
		send_addr(cmd);
	if (!wr && (cmd & C_SEND_CMD2))
		chip_cmd(reg(R_RCMD_SET) & 0xff);

	if (cmd & C_DATA_TRANS) {
		if (type == 1) {			/* ECC op: OOB part */
			int n = 4 + c.eb;

			if (!c.en)
				fprintf(stderr, "emu: ECC op with ECC disabled\n");
			if (wr) {
				ecc_write_oob(&c, 0, ram, buf);
				chip_in(buf, n);
			} else {
				reg_set(R_ECC_ST, 0);
				chip_out(buf, n);
				ecc_read_step(&c, 0, ram, last_raw, buf);
			}
		} else {				/* plain transfer */
			int n = reg(R_CNT) & 0x7ff;

			if (n > 1024)
				n = 1024;
			if (wr) {
				memcpy(buf, ram, n);
				if (c.rand)
					emu_scramble(c.seed, 15, buf, n);
				chip_in(buf, n);
			} else {
				chip_out(buf, n);
				memcpy(last_raw, buf, n);
				last_raw_n = n;
				if (c.rand)
					emu_scramble(c.seed, 15, buf, n);
				memcpy(ram, buf, n);
			}
		}
	}
	if (wr && (cmd & C_SEND_CMD2))
		chip_cmd(reg(R_WCMD_SET) & 0xff);
}

static void page_op(uint32_t cmd)
{
	struct ecc_cfg c = ecc_cfg();
	int wr = !!(cmd & C_ACCESS_DIR), seq = !!(cmd & C_SEQ);
	int steps = reg(R_SECTOR_NUM), spare = reg(R_SPARE_AREA);
	uint8_t data[1024], raw[1024], oob[128];

	emu_stats.page_ops++;
	if (cmd & C_SEND_CMD1)
		chip_cmd(cmd & 0xff);
	if (cmd & C_SEND_ADR)
		send_addr(cmd);
	if (!wr && (cmd & C_SEND_CMD2))
		chip_cmd(reg(R_RCMD_SET) & 0xff);
	if (!wr)
		reg_set(R_ECC_ST, 0);
	if (!dma_buf || dma_len < (uint32_t)(steps * c.block))
		fprintf(stderr, "emu: page op without a large enough DMA buffer\n");

	for (int i = 0; i < steps; i++) {
		int dcol = seq ? i * (c.block + 4 + c.eb) : i * c.block;
		int ocol = seq ? dcol + c.block : spare + i * (4 + c.eb);

		if (wr) {
			int rnd = (reg(R_WCMD_SET) >> 8) & 0xff;

			memcpy(data, dma_buf + i * c.block, c.block);
			memcpy(raw, data, c.block);
			if (c.rand)
				emu_scramble(c.seed, 15, raw, c.block);
			chip_cmd(rnd);
			set_col(dcol);
			chip_in(raw, c.block);
			ecc_write_oob(&c, i, data, oob);
			chip_cmd(rnd);
			set_col(ocol);
			chip_in(oob, 4 + c.eb);
		} else {
			int r0 = (reg(R_RCMD_SET) >> 8) & 0xff;
			int r1 = (reg(R_RCMD_SET) >> 16) & 0xff;

			chip_cmd(r0);
			set_col(dcol);
			chip_cmd(r1);
			chip_out(raw, c.block);
			memcpy(data, raw, c.block);
			if (c.rand)
				emu_scramble(c.seed, 15, data, c.block);
			chip_cmd(r0);
			set_col(ocol);
			chip_cmd(r1);
			chip_out(oob, 4 + c.eb);
			ecc_read_step(&c, i, data, raw, oob);
			memcpy(dma_buf + i * c.block, data, c.block);
		}
	}
	if (wr && (cmd & C_SEND_CMD2))
		chip_cmd(reg(R_WCMD_SET) & 0xff);
	reg_set(R_ST, reg(R_ST) | ST_DMA_INT);
}

uint32_t emu_readl(uintptr_t addr)
{
	uintptr_t off = addr - EMU_NFC_BASE;

	if (off >= 0x1000) {
		fprintf(stderr, "emu: read outside the NFC: %#lx\n", (unsigned long)addr);
		return 0;
	}
	return reg(off);
}

void emu_writel(uint32_t val, uintptr_t addr)
{
	uintptr_t off = addr - EMU_NFC_BASE;

	if (off >= 0x1000) {
		/* clock/pinmux registers of other blocks: ignored */
		return;
	}
	switch (off) {
	case R_ST:			/* write 1 to clear */
		reg_set(R_ST, (reg(R_ST) & ~(val & 7)) | 0x100);
		return;
	case R_CTL:
		reg_set(R_CTL, val & ~CTL_RESET);
		return;
	case R_CMD:
		reg_set(R_CMD, val);
		if ((val >> 30) == 2)
			page_op(val);
		else
			normal_op(val);
		reg_set(R_ST, reg(R_ST) | ST_CMD_INT);
		return;
	default:
		reg_set(off, val);
	}
}

/*
 * On the board only one driver ever programs the NFC. The tests run four
 * stacks against one model, so each keeps its own register file (offsets
 * 0x000-0x3ff); the flash and the chip are shared.
 */
void emu_owner(int id)
{
	static uint8_t saved[EMU_OWNERS][0x400];
	static int have[EMU_OWNERS];
	static int cur = -1;

	if (id == cur || id < 0 || id >= EMU_OWNERS)
		return;
	if (cur >= 0) {
		memcpy(saved[cur], (void *)mmio, 0x400);
		have[cur] = 1;
	}
	if (have[id]) {
		memcpy((void *)mmio, saved[id], 0x400);
	} else {
		memset((void *)mmio, 0, 0x400);
		reg_set(R_ST, 0x100);
	}
	cur = id;
}

void emu_set_dma(void *buf, uint32_t len)
{
	dma_buf = buf;
	dma_len = len;
}

void *emu_alloc32(size_t len)
{
	void *p = mmap(NULL, len, PROT_READ | PROT_WRITE,
		       MAP_PRIVATE | MAP_ANONYMOUS | MAP_32BIT, -1, 0);

	return p == MAP_FAILED ? NULL : p;
}

int emu_init(void)
{
	if (!mmio) {
		void *p = mmap((void *)EMU_NFC_BASE, 0x1000, PROT_READ | PROT_WRITE,
			       MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE,
			       -1, 0);

		if (p != (void *)EMU_NFC_BASE) {
			fprintf(stderr, "emu: cannot map the NFC at %#lx\n", EMU_NFC_BASE);
			return -1;
		}
		mmio = p;
	}
	if (!emu_rr) {
		void *p = mmap(NULL, sizeof(*emu_rr), PROT_READ | PROT_WRITE,
			       MAP_SHARED | MAP_ANONYMOUS, -1, 0);

		if (p == MAP_FAILED)
			return -1;
		emu_rr = p;
	}
	memset(emu_rr, 0, sizeof(*emu_rr));	/* model off */
	{
		static const uint8_t id[8] = { 0xad, 0xde, 0x94, 0xda, 0x74, 0xc4, 0, 0 };

		memcpy(chip_id, id, sizeof(chip_id));
	}
	memset((void *)mmio, 0, 0x1000);
	reg_set(R_ST, 0x100);		/* RB0 ready, FIFO empty */
	memset(&chip, 0, sizeof(chip));
	memset(&emu_stats, 0, sizeof(emu_stats));
	dma_buf = NULL;
	return 0;
}

// SPDX-License-Identifier: GPL-2.0-or-later
/*
 * U-Boot proper's NAND read path, as in U-Boot 2023.01: the functions of
 * drivers/mtd/nand/raw/sunxi_nand.c and nand_base.c that a "nand read",
 * UBI or the bad-block check use are copied verbatim by the Makefile
 * (gen/uboot_funcs.c) and run here against the NFC model. Only the
 * framework structures are re-declared, with the members these functions
 * use.
 */
#include "shim_kernel.h"

#define CONFIG_SYS_HZ	1000

static unsigned long shim_ticks;
static unsigned long get_timer(unsigned long base)
{
	return ++shim_ticks - base;
}

/* ---- framework structures (include/linux/mtd/rawnand.h, subset) ---- */
struct nand_hw_control { int dummy; };
struct list_head { void *next, *prev; };
struct nand_ecclayout {
	u32 eccbytes;
	u32 eccpos[680];
	struct { u32 offset, length; } oobfree[32];
};
struct mtd_ecc_stats { u32 corrected, failed; };
struct mtd_info {
	u32 writesize, erasesize, oobsize, ecc_step_size;
	struct mtd_ecc_stats ecc_stats;
	void *dev;
};
struct nand_ecc_ctrl {
	int mode, steps, size, bytes, strength;
	void *priv;
	struct nand_ecclayout *layout;
	int (*read_page)(struct mtd_info *, struct nand_chip *, uint8_t *, int, int);
	int (*write_page)(struct mtd_info *, struct nand_chip *, const uint8_t *, int, int);
	int (*read_subpage)(struct mtd_info *, struct nand_chip *, uint32_t, uint32_t, uint8_t *, int);
	int (*write_subpage)(struct mtd_info *, struct nand_chip *, uint32_t, uint32_t, const uint8_t *, int, int);
};
struct nand_chip {
	struct mtd_info mtd;
	unsigned int options, bbt_options;
	int page_shift, pagemask, badblockpos, badblockbits, chip_delay;
	struct nand_ecc_ctrl ecc;
	uint8_t *oob_poi;
	struct nand_hw_control *controller;
	void (*cmdfunc)(struct mtd_info *, unsigned int, int, int);
	void (*cmd_ctrl)(struct mtd_info *, int, unsigned int);
	int (*dev_ready)(struct mtd_info *);
	void (*read_buf)(struct mtd_info *, uint8_t *, int);
	void (*write_buf)(struct mtd_info *, const uint8_t *, int);
	uint8_t (*read_byte)(struct mtd_info *);
	u16 (*read_word)(struct mtd_info *);
};

static inline struct nand_chip *mtd_to_nand(struct mtd_info *mtd)
{
	return container_of(mtd, struct nand_chip, mtd);
}

static inline struct mtd_info *nand_to_mtd(struct nand_chip *chip)
{
	return &chip->mtd;
}

enum { NAND_ECC_NONE, NAND_ECC_SOFT, NAND_ECC_HW, NAND_ECC_HW_SYNDROME,
       NAND_ECC_HW_OOB_FIRST, NAND_ECC_SOFT_BCH };

/* ---- sunxi_nand.c private structures (members used by the copies) ---- */
struct sunxi_nand_hw_ecc {
	int mode;
	struct nand_ecclayout layout;
};
struct sunxi_nand_chip {
	struct list_head node;
	struct nand_chip nand;
	unsigned long clk_rate;
	u32 timing_cfg, timing_ctl;
	int selected, addr_cycles;
	u32 addr[2];
	int cmd_cycles;
	u8 cmd[2];
	int nsels;
};
struct sunxi_nfc {
	struct nand_hw_control controller;
	void *dev;
	void __iomem *regs;
};

static void nand_wait_ready(struct mtd_info *mtd) { (void)mtd; }
static void nand_wait_status_ready(struct mtd_info *mtd, unsigned long t) { (void)mtd; (void)t; }

#include "uboot_defs.h"
#include "uboot_funcs.c"

/* ---------------------------------------------------------- harness API */

static struct sunxi_nfc nfc;
static struct sunxi_nand_chip sn;
static uint8_t oob_buf[1024];

/*
 * Set up the chip as nand_scan_ident()/sunxi_nand_chip_init() would for
 * the H27UCG8T2ATR-BC with the ctnand DT (P1): options from the ID table,
 * ECC from the DT, bad-block page from nand_hynix.c.
 */
int uboot_init(int need_scrambling, int ecc_strength, int ecc_size,
	       int bits_per_cell_id_byte, int *out_mode, int *out_bytes,
	       int *out_bbt_lastpage)
{
	struct nand_chip *chip = &sn.nand;
	struct mtd_info *mtd = nand_to_mtd(chip);
	struct sunxi_nand_hw_ecc *data;
	int ret, bpc;

	emu_owner(EMU_UBOOT);

	memset(&sn, 0, sizeof(sn));
	nfc.regs = (void *)EMU_NFC_BASE;
	chip->controller = &nfc.controller;
	mtd->writesize = EMU_PAGE;
	mtd->erasesize = EMU_PAGE * EMU_PPB;
	mtd->oobsize = EMU_OOB;
	chip->page_shift = 13;
	chip->pagemask = EMU_BLOCKS * EMU_PPB - 1;
	chip->chip_delay = 200;
	chip->options = (need_scrambling ? NAND_NEED_SCRAMBLING : 0) | NAND_ROW_ADDR_3;
	if (chip->options & NAND_NEED_SCRAMBLING)
		chip->options |= NAND_NO_SUBPAGE_WRITE;
	chip->badblockpos = NAND_LARGE_BADBLOCK_POS;	/* nand_decode_bbm_options() */
	chip->badblockbits = 8;
	/* hynix_nand_init(): MLC -> NAND_BBT_SCANLASTPAGE */
	bpc = nand_get_bits_per_cell(bits_per_cell_id_byte);
	chip->bbt_options = bpc > 1 ? NAND_BBT_SCANLASTPAGE : NAND_BBT_SCAN2NDPAGE;
	chip->oob_poi = oob_buf;
	chip->cmdfunc = nand_command_lp;
	chip->cmd_ctrl = sunxi_nfc_cmd_ctrl;
	chip->read_buf = sunxi_nfc_read_buf;
	chip->write_buf = sunxi_nfc_write_buf;
	chip->read_byte = sunxi_nfc_read_byte;
	chip->dev_ready = NULL;
	chip->ecc.mode = NAND_ECC_HW;
	chip->ecc.size = ecc_size;
	chip->ecc.strength = ecc_strength;
	ret = sunxi_nand_hw_common_ecc_ctrl_init(mtd, &chip->ecc);
	if (ret)
		return ret;
	chip->ecc.steps = mtd->writesize / chip->ecc.size;
	mtd->ecc_step_size = chip->ecc.size;	/* nand_scan_tail() */
	data = chip->ecc.priv;
	*out_mode = data->mode;
	*out_bytes = chip->ecc.bytes;
	*out_bbt_lastpage = !!(chip->bbt_options & NAND_BBT_SCANLASTPAGE);

	/* sunxi_nfc_select_chip(mtd, 0) */
	writel(NFC_EN | NFC_PAGE_SHIFT(chip->page_shift - 10), nfc.regs + NFC_REG_CTL);
	writel(mtd->writesize, nfc.regs + NFC_REG_SPARE_AREA);
	return 0;
}

/*
 * nand_do_read_ops() for one page: READ0 + ecc.read_page(oob_required=1).
 * Returns 0, or -EBADMSG when ecc_stats.failed grew; *bitflips = max per
 * step; data and the 640-byte OOB view (oob_poi) are returned.
 */
int uboot_read_page(int page, uint8_t *buf, uint8_t *oob, int *bitflips)
{
	struct nand_chip *chip = &sn.nand;
	struct mtd_info *mtd = nand_to_mtd(chip);
	u32 failed = mtd->ecc_stats.failed;
	int ret;

	emu_owner(EMU_UBOOT);

	memset(oob_buf, 0xff, sizeof(oob_buf));
	chip->cmdfunc(mtd, NAND_CMD_READ0, 0x00, page);
	ret = sunxi_nfc_hw_ecc_read_page(mtd, chip, buf, 1, page);
	if (oob)
		memcpy(oob, oob_buf, mtd->oobsize);
	*bitflips = ret;
	if (ret < 0)
		return ret;
	if (mtd->ecc_stats.failed != failed)
		return -EBADMSG;
	return 0;
}

/*
 * nand_do_read_ops() for a read that does not cover the whole page (UBI
 * headers, the FIT header): NAND_SUBPAGE_READ is set, so U-Boot calls
 * ecc.read_subpage() for the ECC steps covering [col, col + len).
 */
int uboot_read_subpage(int page, int col, int len, uint8_t *out, int *bitflips)
{
	struct nand_chip *chip = &sn.nand;
	struct mtd_info *mtd = nand_to_mtd(chip);
	u32 failed = mtd->ecc_stats.failed;
	static uint8_t bufpoi[EMU_PAGE];
	int ret;

	emu_owner(EMU_UBOOT);

	ret = sunxi_nfc_hw_ecc_read_subpage(mtd, chip, col, len, bufpoi, page);
	memcpy(out, bufpoi + col, len);
	*bitflips = ret;
	if (ret < 0)
		return ret;
	return mtd->ecc_stats.failed != failed ? -EBADMSG : 0;
}

/* nand_block_bad(): the OOB marker check used when there is no BBT */
int uboot_block_bad(int block)
{
	struct nand_chip *chip = &sn.nand;

	emu_owner(EMU_UBOOT);

	return nand_block_bad(nand_to_mtd(chip),
			      (loff_t)block * EMU_PAGE * EMU_PPB);
}

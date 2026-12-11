// SPDX-License-Identifier: GPL-2.0-or-later
/*
 * Linux 6.12's raw NAND page path for the A20: the functions of
 * drivers/mtd/nand/raw/sunxi_nand.c (ECC page/chunk read and write, DMA and
 * PIO, randomizer, bad-block-marker handling, ECC set-up) and of
 * nand_base.c (erased-chunk check, bad-block check) are copied verbatim by
 * the Makefile (gen/linux_funcs.c). This file supplies the framework
 * structures with the members those functions use, and the generic
 * nand_*_op() helpers, which on the board go through sunxi_nfc_exec_op():
 * here they drive the same NFC model with plain command/address/data
 * transfers (randomizer and ECC as left by the caller).
 */
#include "shim_kernel.h"

/* ---- kernel environment ---- */
struct device { int dummy; };
struct device_node { int dummy; };
struct completion { int done; };
struct dma_chan { int dummy; };
struct scatterlist { const void *buf; unsigned int len; };
struct dma_async_tx_descriptor { int dummy; };
typedef int dma_cookie_t;
enum dma_data_direction { DMA_BIDIRECTIONAL, DMA_TO_DEVICE, DMA_FROM_DEVICE };
enum dma_transfer_direction { DMA_MEM_TO_DEV = 1, DMA_DEV_TO_MEM = 2 };
#define DMA_CTRL_ACK	2

static struct dma_async_tx_descriptor shim_dmad;

static void sg_init_one(struct scatterlist *sg, const void *buf, unsigned int len)
{
	sg->buf = buf;
	sg->len = len;
	emu_set_dma((void *)buf, len);
}
#define dma_map_sg(d, sg, n, dir)		(1)
#define dma_unmap_sg(d, sg, n, dir)		do { } while (0)
#define dmaengine_prep_slave_sg(c, sg, n, d, f)	(&shim_dmad)
#define dmaengine_submit(d)			(1)
#define dma_submit_error(c)			(0)
#define dma_async_issue_pending(c)		do { } while (0)
#define dmaengine_terminate_all(c)		do { } while (0)
#define sg_dma_address(sg)			((uintptr_t)(sg)->buf)
#define init_completion(c)			do { } while (0)
#define msecs_to_jiffies(m)			(m)
#define clk_set_rate(c, r)			do { } while (0)

#define readl_poll_timeout(addr, val, cond, sleep_us, timeout_us)	\
({									\
	int __ret = -ETIMEDOUT;						\
	for (int __i = 0; __i < 100000; __i++) {			\
		(val) = readl(addr);					\
		if (cond) {						\
			__ret = 0;					\
			break;						\
		}							\
	}								\
	__ret;								\
})

/* ---- MTD / raw NAND structures (include/linux/mtd, subset) ---- */
struct nand_controller { int dummy; };
struct mtd_ecc_stats { u32 corrected, failed; };
struct mtd_info {
	u32 writesize, erasesize, oobsize, ecc_step_size;
	struct mtd_ecc_stats ecc_stats;
};
struct mtd_oob_region { u32 offset, length; };
struct mtd_ooblayout_ops {
	int (*ecc)(struct mtd_info *, int, struct mtd_oob_region *);
	int (*free)(struct mtd_info *, int, struct mtd_oob_region *);
};
struct nand_device {
	struct { struct { unsigned int flags; } user_conf; } ecc;
};
enum nand_ecc_engine_type {
	NAND_ECC_ENGINE_TYPE_INVALID, NAND_ECC_ENGINE_TYPE_NONE,
	NAND_ECC_ENGINE_TYPE_SOFT, NAND_ECC_ENGINE_TYPE_ON_HOST,
	NAND_ECC_ENGINE_TYPE_ON_DIE,
};
struct nand_chip;
struct nand_ecc_ctrl {
	enum nand_ecc_engine_type engine_type;
	int steps, size, bytes, strength;
	int (*read_page)(struct nand_chip *, u8 *, int, int);
	int (*write_page)(struct nand_chip *, const u8 *, int, int);
	int (*read_subpage)(struct nand_chip *, u32, u32, u8 *, int);
	int (*write_subpage)(struct nand_chip *, u32, u32, const u8 *, int, int);
	int (*read_oob)(struct nand_chip *, int);
	int (*write_oob)(struct nand_chip *, int);
	int (*read_oob_raw)(struct nand_chip *, int);
	int (*write_oob_raw)(struct nand_chip *, int);
};
struct nand_chip {
	struct mtd_info mtd;
	struct nand_device base;
	struct nand_controller *controller;
	unsigned int options, bbt_options;
	int page_shift, pagemask, badblockpos, badblockbits, cur_cs;
	struct nand_ecc_ctrl ecc;
	u8 *oob_poi;
	u8 *data_buf;
	const struct mtd_ooblayout_ops *ooblayout;
};

static inline struct mtd_info *nand_to_mtd(struct nand_chip *c) { return &c->mtd; }
static inline struct nand_chip *mtd_to_nand(struct mtd_info *m)
{
	return container_of(m, struct nand_chip, mtd);
}
static inline struct nand_device *mtd_to_nanddev(struct mtd_info *m)
{
	return &mtd_to_nand(m)->base;
}
static inline u8 *nand_get_data_buf(struct nand_chip *c) { return c->data_buf; }
static inline u32 mtd_div_by_ws(u64 sz, struct mtd_info *m) { return sz / m->writesize; }
static inline void mtd_set_ooblayout(struct mtd_info *m, const struct mtd_ooblayout_ops *o)
{
	mtd_to_nand(m)->ooblayout = o;
}
static int nand_read_oob_std(struct nand_chip *c, int p) { (void)c; (void)p; return -1; }
static int nand_write_oob_std(struct nand_chip *c, int p) { (void)c; (void)p; return -1; }

/* ---- sunxi_nand.c private structures (members used by the copies) ---- */
struct sunxi_nand_chip_sel { u8 cs; signed char rb; };
struct sunxi_nand_hw_ecc { u32 ecc_ctl; };
struct sunxi_nand_chip {
	struct nand_chip nand;
	struct sunxi_nand_hw_ecc ecc;
	unsigned long clk_rate;
	u32 timing_cfg, timing_ctl;
	int nsels;
	struct sunxi_nand_chip_sel sels[1];
};
struct sunxi_nfc_caps { bool has_mdma; unsigned int reg_io_data, dma_maxburst; };
struct sunxi_nfc {
	struct nand_controller controller;
	struct device *dev;
	void __iomem *regs;
	void *mod_clk;
	unsigned long clk_rate;
	struct completion complete;
	struct dma_chan *dmac;
	const struct sunxi_nfc_caps *caps;
};

#include "linux_defs.h"

static inline unsigned long wait_for_completion_timeout(struct completion *c,
							unsigned long t)
{
	/* the model completes every command synchronously */
	(void)c; (void)t;
	return (emu_readl(EMU_NFC_BASE + NFC_REG_ST) & NFC_CMD_INT_FLAG) ? 1 : 0;
}

static void sunxi_nfc_read_buf(struct nand_chip *nand, uint8_t *buf, int len);
static void sunxi_nfc_write_buf(struct nand_chip *nand, const uint8_t *buf, int len);
static int nand_read_page_op(struct nand_chip *c, unsigned int page,
			     unsigned int col, void *buf, unsigned int len);
static int nand_change_read_column_op(struct nand_chip *c, unsigned int col,
				      void *buf, unsigned int len, bool force8);
static int nand_prog_page_begin_op(struct nand_chip *c, unsigned int page,
				   unsigned int col, const void *buf, unsigned int len);
static int nand_change_write_column_op(struct nand_chip *c, unsigned int col,
				       const void *buf, unsigned int len, bool force8);
static int nand_prog_page_end_op(struct nand_chip *c);

#include "linux_funcs.c"

/* ---- generic ops (sunxi_nfc_exec_op() on the board) ---- */

static void op(int cmd1, const u8 *addr, int naddr, int cmd2, int write)
{
	u32 cmd = NFC_SEND_CMD1 | cmd1, lo = 0, hi = 0;

	for (int i = 0; i < naddr; i++) {
		if (i < 4)
			lo |= (u32)addr[i] << (8 * i);
		else
			hi |= (u32)addr[i] << (8 * (i - 4));
	}
	if (naddr) {
		writel(lo, EMU_NFC_BASE + NFC_REG_ADDR_LOW);
		writel(hi, EMU_NFC_BASE + NFC_REG_ADDR_HIGH);
		cmd |= NFC_SEND_ADR | NFC_ADR_NUM(naddr);
	}
	if (cmd2 >= 0) {
		cmd |= NFC_SEND_CMD2;
		writel(cmd2, EMU_NFC_BASE + (write ? NFC_REG_WCMD_SET : NFC_REG_RCMD_SET));
	}
	if (write)
		cmd |= NFC_ACCESS_DIR;
	writel(cmd, EMU_NFC_BASE + NFC_REG_CMD);
	writel(NFC_CMD_INT_FLAG, EMU_NFC_BASE + NFC_REG_ST);
}

static void row_addr(u8 *a, unsigned int page, unsigned int col)
{
	a[0] = col; a[1] = col >> 8;
	a[2] = page; a[3] = page >> 8; a[4] = page >> 16;
}

static int nand_read_page_op(struct nand_chip *c, unsigned int page,
			     unsigned int col, void *buf, unsigned int len)
{
	u8 a[5];

	row_addr(a, page, col);
	op(NAND_CMD_READ0, a, 5, NAND_CMD_READSTART, 0);
	if (len)
		sunxi_nfc_read_buf(c, buf, len);
	return 0;
}

static int nand_change_read_column_op(struct nand_chip *c, unsigned int col,
				      void *buf, unsigned int len, bool force8)
{
	u8 a[2] = { col, col >> 8 };

	(void)force8;
	op(NAND_CMD_RNDOUT, a, 2, NAND_CMD_RNDOUTSTART, 0);
	if (len)
		sunxi_nfc_read_buf(c, buf, len);
	return 0;
}

static int nand_prog_page_begin_op(struct nand_chip *c, unsigned int page,
				   unsigned int col, const void *buf, unsigned int len)
{
	u8 a[5];

	row_addr(a, page, col);
	op(NAND_CMD_SEQIN, a, 5, -1, 1);
	if (len)
		sunxi_nfc_write_buf(c, buf, len);
	return 0;
}

static int nand_change_write_column_op(struct nand_chip *c, unsigned int col,
				       const void *buf, unsigned int len, bool force8)
{
	u8 a[2] = { col, col >> 8 };

	(void)force8;
	op(NAND_CMD_RNDIN, a, 2, -1, 1);
	if (len)
		sunxi_nfc_write_buf(c, buf, len);
	return 0;
}

static int nand_prog_page_end_op(struct nand_chip *c)
{
	(void)c;
	op(NAND_CMD_PAGEPROG, NULL, 0, -1, 1);
	return 0;
}

/* ---------------------------------------------------------- harness API */

static const struct sunxi_nfc_caps a10_caps = { .has_mdma = false };
static struct dma_chan shim_dmac;
static struct sunxi_nfc nfc;
static struct sunxi_nand_chip sn;
static u8 oob_buf[1024];
static u8 *data_buf;

/*
 * nand_scan() for the H27UCG8T2ATR-BC with the ctnand overlay: ID table
 * options, ECC from the DT (nand-ecc-strength/-step-size), on-host engine,
 * DMA channel present (sun7i-a20.dtsi "dmas"), bad-block pages from
 * hynix_nand_init(). use_dma = 0 runs the PIO fallback instead.
 */
int linux_init(int need_scrambling, int ecc_strength, int ecc_size, int id2,
	       int use_dma, u32 *ecc_ctl, int *ecc_bytes, int *bbm_flags)
{
	struct nand_chip *nand = &sn.nand;
	struct mtd_info *mtd = nand_to_mtd(nand);
	int ret;

	emu_owner(EMU_LINUX);

	memset(&sn, 0, sizeof(sn));
	memset(&nfc, 0, sizeof(nfc));
	if (!data_buf)
		data_buf = emu_alloc32(EMU_RAW);
	nfc.regs = (void *)EMU_NFC_BASE;
	nfc.caps = &a10_caps;
	nfc.dmac = use_dma ? &shim_dmac : NULL;
	nand->controller = &nfc.controller;
	nand->data_buf = data_buf;
	nand->oob_poi = oob_buf;
	sn.nsels = 1;
	sn.sels[0].cs = 0;
	sn.sels[0].rb = 0;
	mtd->writesize = EMU_PAGE;
	mtd->erasesize = EMU_PAGE * EMU_PPB;
	mtd->oobsize = EMU_OOB;
	nand->page_shift = 13;
	nand->pagemask = EMU_BLOCKS * EMU_PPB - 1;
	nand->badblockpos = NAND_BBM_POS_LARGE;
	nand->badblockbits = 8;
	nand->options = need_scrambling ? NAND_NEED_SCRAMBLING : 0;
	/* hynix_nand_init() */
	if (nand_get_bits_per_cell(id2) > 1)
		nand->options |= NAND_BBM_LASTPAGE;
	else
		nand->options |= NAND_BBM_FIRSTPAGE | NAND_BBM_SECONDPAGE;
	/* sunxi_nand_attach_chip() */
	if (nand->options & NAND_NEED_SCRAMBLING)
		nand->options |= NAND_NO_SUBPAGE_WRITE;
	nand->options |= NAND_SUBPAGE_READ;
	nand->ecc.engine_type = NAND_ECC_ENGINE_TYPE_ON_HOST;
	nand->ecc.size = ecc_size;
	nand->ecc.strength = ecc_strength;
	ret = sunxi_nand_hw_ecc_ctrl_init(nand, &nand->ecc, NULL);
	if (ret)
		return ret;
	nand->ecc.steps = mtd->writesize / nand->ecc.size;
	mtd->ecc_step_size = nand->ecc.size;
	*ecc_ctl = sn.ecc.ecc_ctl;
	*ecc_bytes = nand->ecc.bytes;
	*bbm_flags = nand->options & (NAND_BBM_FIRSTPAGE | NAND_BBM_SECONDPAGE |
				      NAND_BBM_LASTPAGE);
	sunxi_nfc_select_chip(nand, 0);
	return 0;
}

/* nand_do_write_ops() -> nand_write_page() for one full page */
int linux_write_page(int page, const u8 *data, const u8 *oob)
{
	struct nand_chip *nand = &sn.nand;

	emu_owner(EMU_LINUX);

	if (oob)
		memcpy(nand->oob_poi, oob, EMU_OOB);
	else
		memset(nand->oob_poi, 0xff, EMU_OOB);
	memcpy(data_buf, data, EMU_PAGE);	/* DMA-able bounce buffer */
	return nand->ecc.write_page(nand, data_buf, oob != NULL, page);
}

/* nand_write_page_raw(): what a raw MTD write (MTD_OPS_RAW) programs */
int linux_write_page_raw(int page, const u8 *raw)
{
	struct nand_chip *nand = &sn.nand;

	emu_owner(EMU_LINUX);

	writel(0, EMU_NFC_BASE + NFC_REG_ECC_CTL);
	nand_prog_page_begin_op(nand, page, 0, raw, EMU_PAGE);
	sunxi_nfc_write_buf(nand, raw + EMU_PAGE, EMU_OOB);
	return nand_prog_page_end_op(nand);
}

/* nand_do_read_ops() for one page; -EBADMSG when ecc_stats.failed grew */
int linux_read_page(int page, u8 *data, u8 *oob, int *bitflips)
{
	struct nand_chip *nand = &sn.nand;
	struct mtd_info *mtd = nand_to_mtd(nand);
	u32 failed = mtd->ecc_stats.failed;
	int ret;

	emu_owner(EMU_LINUX);

	memset(nand->oob_poi, 0xff, EMU_OOB);
	ret = nand->ecc.read_page(nand, data_buf, 1, page);
	memcpy(data, data_buf, EMU_PAGE);
	if (oob)
		memcpy(oob, nand->oob_poi, EMU_OOB);
	*bitflips = ret;
	if (ret < 0)
		return ret;
	return mtd->ecc_stats.failed != failed ? -EBADMSG : 0;
}

/* nand_block_bad() == scan_block_fast() + check_short_pattern() of the BBT scan */
int linux_block_bad(int block)
{
	emu_owner(EMU_LINUX);
	return nand_block_bad(&sn.nand, (int64_t)block * EMU_PAGE * EMU_PPB);
}

/* OOB layout (sunxi_nand_ooblayout_free/ecc): section -> offset/length */
int linux_ooblayout(int ecc, int section, u32 *offset, u32 *length)
{
	struct mtd_oob_region r;
	int ret;

	ret = ecc ? sunxi_nand_ooblayout_ecc(&sn.nand.mtd, section, &r) :
		    sunxi_nand_ooblayout_free(&sn.nand.mtd, section, &r);
	*offset = r.offset;
	*length = r.length;
	return ret;
}

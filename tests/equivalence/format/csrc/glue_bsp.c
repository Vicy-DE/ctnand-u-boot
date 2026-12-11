// SPDX-License-Identifier: GPL-2.0-or-later
/*
 * The Allwinner BSP NAND driver's boot-area page writers, as used by the
 * proven chain (ctnand v7 driver, nfd/nand_blk.c ct_wfile()):
 * PHY_SimpleWrite() (normal pages) and PHY_SimpleWrite_1K() (boot0 pages),
 * with everything below them (nand_simple_w.c, nand_simple_r.c,
 * nand_phy.c, nfc_w.c, nfc_r.c of drivers/sunxi-nand-v12/lib/src), copied
 * verbatim by the Makefile into gen/bsp_funcs.c. The BSP's own headers are
 * used; only the register macros are redirected to the NFC model (on the
 * board they are plain volatile accesses at nand_io_base), and the OSAL
 * (DMA, memset, print) is supplied here.
 *
 * The BSP code is 32-bit only: it casts buffer pointers to __u32 for its
 * DMA set-up, and _check_ecc() does the same with a stack array. The
 * harness therefore passes buffers from emu_alloc32() and runs every BSP
 * call on a stack below 4 GiB (run_low()).
 */
#include "nand_type.h"
#include "nand_physic.h"
#include "nfc.h"
#include "nand_simple.h"

#include <stdio.h>
#include <stdarg.h>
#include <string.h>
#include <stdint.h>
#include <ucontext.h>
#include "nfcsim.h"

#undef NFC_READ_REG
#undef NFC_WRITE_REG
#define NFC_READ_REG(reg)		emu_readl((uintptr_t)&(reg))
#define NFC_WRITE_REG(reg, data)	emu_writel((data), (uintptr_t)&(reg))

__u32 nand_io_base = EMU_NFC_BASE;

/* ---- OSAL (lib/osal/nand_osal.h) ---- */
void NAND_DMAConfigStart(int rw, unsigned int buff_addr, int len)
{
	(void)rw;
	emu_set_dma((void *)(uintptr_t)buff_addr, len);
}
int NAND_QueryDmaStat(void) { return 0; }
int NAND_WaitDmaFinish(void) { return 0; }
int NAND_WaitRbReady(void) { return 0; }
void *NAND_Memset(void *p, int c, unsigned int n) { return memset(p, c, n); }
void *NAND_Memcpy(void *d, const void *s, unsigned int n) { return memcpy(d, s, n); }
int NAND_Print(const char *fmt, ...)
{
	va_list ap;
	int r = 0;

	if (emu_verbose) {
		va_start(ap, fmt);
		r = vfprintf(stderr, fmt, ap);
		va_end(ap);
	}
	return r;
}

#include "bsp_funcs.c"

/* ---------------------------------------------------------- harness API */

/*
 * PHY_Init()/PHY_ChangeMode() subset: NandStorageInfo from the chip table
 * row of scan/nand_id.c (parsed by the harness), NFC page size and spare
 * area through NFC_ChangMode(), ECC mode through NFC_SetEccMode().
 */
int bsp_init(int sect_per_page, int pages_per_blk, int blks_per_die,
	     int op_opt, int ecc_mode)
{
	NFC_INIT_INFO info;

	emu_owner(EMU_BSP);

	memset(&NandStorageInfo, 0, sizeof(NandStorageInfo));
	NandStorageInfo.ChipCnt = 1;
	NandStorageInfo.ChipConnectInfo = 1;
	NandStorageInfo.RbCnt = 1;
	NandStorageInfo.RbConnectInfo = 1;
	NandStorageInfo.RbConnectMode = 1;
	NandStorageInfo.BankCntPerChip = 1;
	NandStorageInfo.DieCntPerChip = 1;
	NandStorageInfo.PlaneCntPerDie = 2;
	NandStorageInfo.SectorCntPerPage = sect_per_page;
	NandStorageInfo.PageCntPerPhyBlk = pages_per_blk;
	NandStorageInfo.BlkCntPerDie = blks_per_die;
	NandStorageInfo.OperationOpt = op_opt;
	NandStorageInfo.EccMode = ecc_mode;

	memset(&info, 0, sizeof(info));
	info.pagesize = SECTOR_CNT_OF_SINGLE_PAGE;
	NFC_ChangMode(&info);
	NFC_SetEccMode(ECC_MODE);
	return pagesize;
}

static ucontext_t main_ctx, low_ctx;
static void *low_stack;
static __s32 (*low_fn)(struct boot_physical_param *);
static struct boot_physical_param low_op;
static int low_ret;

static void low_tramp(void)
{
	low_ret = low_fn(&low_op);
}

static int run_low(__s32 (*fn)(struct boot_physical_param *), struct boot_physical_param *op)
{
	if (!low_stack)
		low_stack = emu_alloc32(1 << 20);
	low_fn = fn;
	low_op = *op;
	getcontext(&low_ctx);
	low_ctx.uc_stack.ss_sp = low_stack;
	low_ctx.uc_stack.ss_size = 1 << 20;
	low_ctx.uc_link = &main_ctx;
	makecontext(&low_ctx, low_tramp, 0);
	swapcontext(&main_ctx, &low_ctx);
	return low_ret;
}

static struct boot_physical_param op_for(int block, int page, void *main, void *oob)
{
	struct boot_physical_param op;

	memset(&op, 0, sizeof(op));
	op.chip = 0;
	op.block = block;
	op.page = page;
	op.mainbuf = main;
	op.oobbuf = oob;
	return op;
}

int bsp_erase(int block)
{
	struct boot_physical_param op = op_for(block, 0, NULL, NULL);

	emu_owner(EMU_BSP);

	return run_low(PHY_SimpleErase, &op);
}

/* data: pagesize bytes (normal) or 1024 bytes (boot0), below 4 GiB */
int bsp_write(int block, int page, void *data, void *oob, int boot0)
{
	struct boot_physical_param op = op_for(block, page, data, oob);

	emu_owner(EMU_BSP);

	return run_low(boot0 ? PHY_SimpleWrite_1K : PHY_SimpleWrite, &op);
}

/* the BSP's boot0 reader (PHY_SimpleRead_1K), 1024 bytes */
int bsp_read_1k(int block, int page, void *data, void *oob)
{
	struct boot_physical_param op = op_for(block, page, data, oob);

	emu_owner(EMU_BSP);

	return run_low(PHY_SimpleRead_1K, &op);
}

int bsp_seed(int page)
{
	return _cal_random_seed(page);
}

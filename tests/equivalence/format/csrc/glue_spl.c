// SPDX-License-Identifier: GPL-2.0-or-later
/*
 * SPL boot model: U-Boot 2023.01 drivers/mtd/nand/raw/sunxi_nand_spl.c
 * (compiled unchanged, see Makefile) plus the copy selection of
 * common/spl/spl_nand.c with ctnand patch P2 (0002-spl-nand-check-the-data-
 * CRC-of-each-U-Boot-copy): load the legacy image at 0x800000, check its
 * header and data CRC, on any failure load the copy at 0xC00000.
 *
 * nand_spl_load_image() keeps its detected configuration in a function
 * static, as on the board, where it lives from power-on to the jump into
 * U-Boot. Each boot therefore runs in a forked child: fresh statics, and a
 * crash (division by zero in the driver) is reported instead of killing
 * the test.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <signal.h>
#include <unistd.h>
#include <sys/mman.h>
#include <sys/wait.h>
#include <zlib.h>
#include "shim_spl/common.h"

struct sunxi_ccm_reg shim_ccm;

void board_nand_init(void)
{
	/* pinmux and clocks: nothing to do in the model */
}

#define IH_MAGIC	0x27051956
#define HDR_LEN		64

static uint32_t be32(const uint8_t *p)
{
	return (uint32_t)p[0] << 24 | p[1] << 16 | p[2] << 8 | p[3];
}

struct spl_result {
	int copy;		/* 0: copy A, 1: copy B, -1: none */
	int err[2];		/* per copy: 0 ok, <0 error code */
	char why[2][96];
	uint32_t size;		/* image size incl. header */
	int crashed;		/* signal number if the SPL code crashed */
	uint8_t image[4 << 20];
};

/* spl_nand_load_element() + P2's spl_nand_load_copy() for a legacy image */
static int load_copy(uint32_t offs, uint8_t *dest, uint32_t *size, char *why)
{
	/*
	 * nand_read_buffer() reads whole pages: on the board the header goes to
	 * the SPL load buffer in DRAM, here to a buffer of two pages.
	 */
	static uint8_t hdr[2 * 16384];
	uint8_t tmp[HDR_LEN];
	uint32_t hcrc, dsize, dcrc;
	int err;

	err = nand_spl_load_image(offs, HDR_LEN, hdr);
	if (err) {
		sprintf(why, "header read: nand_spl_load_image() = %d", err);
		return err;
	}
	if (be32(hdr) != IH_MAGIC) {
		sprintf(why, "no legacy image magic (%08x)", be32(hdr));
		return -EINVAL;		/* raw images are off (ctnand.config) */
	}
	/* spl_parse_legacy_header(): header CRC (SPL_LEGACY_IMAGE_CRC_CHECK) */
	memcpy(tmp, hdr, HDR_LEN);
	hcrc = be32(hdr + 4);
	memset(tmp + 4, 0, 4);
	if (crc32(0, tmp, HDR_LEN) != hcrc) {
		sprintf(why, "header CRC mismatch");
		return -EINVAL;
	}
	dsize = be32(hdr + 12);
	dcrc = be32(hdr + 24);
	if (dsize + HDR_LEN > sizeof(((struct spl_result *)0)->image) - 16384) {
		sprintf(why, "image too large");
		return -EINVAL;
	}
	/* spl_load_legacy_img(): header + data in one read */
	err = nand_spl_load_image(offs, dsize + HDR_LEN, dest);
	if (err) {
		sprintf(why, "image read: nand_spl_load_image() = %d", err);
		return err;
	}
	/* P2: data CRC */
	if (crc32(0, dest + HDR_LEN, dsize) != dcrc) {
		sprintf(why, "data CRC mismatch");
		return -EBADMSG;
	}
	*size = dsize + HDR_LEN;
	sprintf(why, "ok");
	return 0;
}

static struct spl_result *res;

static void crash_handler(int sig)
{
	res->crashed = sig;
	_exit(3);
}

static void spl_child(uint32_t off_a, uint32_t off_b)
{
	signal(SIGFPE, crash_handler);
	signal(SIGSEGV, crash_handler);
	signal(SIGABRT, crash_handler);
	emu_owner(EMU_SPL);
	nand_init();
	res->copy = -1;
	res->err[1] = 1;	/* not tried */
	strcpy(res->why[1], "not tried");
	res->err[0] = load_copy(off_a, res->image, &res->size, res->why[0]);
	if (!res->err[0]) {
		res->copy = 0;
	} else {
		res->err[1] = load_copy(off_b, res->image, &res->size, res->why[1]);
		if (!res->err[1])
			res->copy = 1;
	}
	nand_deselect();
	_exit(0);
}

/*
 * Boot the SPL model on the current flash content. Returns the copy that
 * would be started (0 = A, 1 = B, -1 = none); the loaded image goes to
 * image (up to max bytes), a description to log.
 */
int spl_boot(uint32_t off_a, uint32_t off_b, uint8_t *image, uint32_t max,
	     uint32_t *size, char *log, int loglen)
{
	pid_t pid;
	int status, copy;

	res = mmap(NULL, sizeof(*res), PROT_READ | PROT_WRITE,
		   MAP_SHARED | MAP_ANONYMOUS, -1, 0);
	if (res == MAP_FAILED)
		return -100;
	memset(res, 0, offsetof(struct spl_result, image));
	fflush(NULL);
	pid = fork();
	if (pid == 0)
		spl_child(off_a, off_b);
	waitpid(pid, &status, 0);
	if (res->crashed) {
		snprintf(log, loglen, "SPL CRASHED with signal %d (%s); copy A: %s",
			 res->crashed, res->crashed == SIGFPE ? "integer division by zero" :
			 "memory fault", res->why[0]);
		munmap(res, sizeof(*res));
		return -101;
	}
	snprintf(log, loglen, "copy A: %s (%d); copy B: %s (%d)",
		 res->why[0], res->err[0], res->why[1], res->err[1]);
	copy = res->copy;
	if (copy >= 0) {
		*size = res->size;
		memcpy(image, res->image, res->size < max ? res->size : max);
	}
	munmap(res, sizeof(*res));
	return copy;
}

/* One raw nand_spl_load_image() call in a fresh SPL (fork), for probes. */
int spl_load_raw(uint32_t offs, uint32_t size, uint8_t *dest)
{
	pid_t pid;
	int status;
	struct { int ret; int crashed; uint8_t buf[1 << 20]; } *r;

	if (size > sizeof(r->buf) - 16384)
		return -100;
	r = mmap(NULL, sizeof(*r), PROT_READ | PROT_WRITE,
		 MAP_SHARED | MAP_ANONYMOUS, -1, 0);
	fflush(NULL);
	pid = fork();
	if (pid == 0) {
		emu_owner(EMU_SPL);
		nand_init();
		r->ret = nand_spl_load_image(offs, size, r->buf);
		_exit(0);
	}
	waitpid(pid, &status, 0);
	if (!WIFEXITED(status)) {
		munmap(r, sizeof(*r));
		return -101;
	}
	memcpy(dest, r->buf, size);
	status = r->ret;
	munmap(r, sizeof(*r));
	return status;
}

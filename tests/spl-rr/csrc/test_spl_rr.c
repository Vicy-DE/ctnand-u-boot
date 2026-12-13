// SPDX-License-Identifier: GPL-2.0-or-later
/*
 * tests/spl-rr: the SPL's NAND boot with a chip left at a read-retry level,
 * and the SPL's way out when no U-Boot copy loads.
 *
 * Code under test, compiled unchanged (see Makefile):
 *  - drivers/mtd/nand/raw/sunxi_nand_spl.c with P14, P18 and P17, which
 *    includes sunxi_nand_spl_hynix_rr.c, and hynix_rr.c (P6);
 *  - spl_nand_get_uboot_raw_page(), spl_nand_load_copy() (P2) and
 *    spl_nand_load_image() (P2, P18), copied out of common/spl/spl_nand.c;
 *  - spl_nand_load_failed() (P18), copied out of arch/arm/mach-sunxi/board.c.
 * Underneath: the NFC model of tests/equivalence/format with its read-retry
 * model of the chip (nfcsim.h). Re-implemented here, as upstream code that
 * the patches do not change: the legacy-image part of spl_nand_load_element()
 * (header, header CRC, one read of header and data whose result is ignored,
 * as in spl_load_legacy_img()), and the platform calls of the hook: the
 * AXP209 data buffer (pmic_bus_read/write), reset_cpu() and return_to_fel().
 *
 * Each SPL run is a forked child: fresh statics, as after the boot ROM
 * loaded the SPL. The chip's registers and the AXP209 live in shared memory
 * and survive the child, as they survive a reset of the SoC. The boot ROM is
 * not modelled: every run starts in the SPL.
 *
 * Built twice: test_spl_rr (P17 on, as shipped) and test_spl_rr-norr (the
 * same driver with CONFIG_SPL_NAND_HYNIX_H27UCG8T2ATR_READ_RETRY off, the
 * control: it must show the failure the board showed).
 */
#include <stdarg.h>
#include <stdlib.h>
#include <signal.h>
#include <unistd.h>
#include <sys/mman.h>
#include <sys/wait.h>
#include <zlib.h>
#include "shim/common.h"

#ifdef SPLRR_CONTROL
#define P17 0
#else
#define P17 1
#endif

/* --- the SPL framework, as far as the copied functions use it ----------- */

#define IH_MAGIC	0x27051956
#define CHUNKSZ_CRC32	(64 * 1024)
#define BOOT_DEVICE_NAND 5

struct legacy_img_hdr {
	uint32_t ih_magic, ih_hcrc, ih_time, ih_size, ih_load, ih_ep, ih_dcrc;
	uint8_t ih_os, ih_arch, ih_type, ih_comp, ih_name[32];
};

struct spl_image_info {
	const char *name;
	u8 os;
	uintptr_t load_addr, entry_point;
	u32 size, flags;
	ulong dcrc_data, dcrc_length, dcrc;
};

struct spl_boot_device {
	int boot_device;
	const char *boot_device_name;
};

static u32 be32(const void *p)
{
	const uint8_t *b = p;

	return (u32)b[0] << 24 | b[1] << 16 | b[2] << 8 | b[3];
}

static u32 crc32_wd(u32 crc, const unsigned char *buf, unsigned int len,
		    unsigned int chunk)
{
	(void)chunk;
	return crc32(crc, buf, len);
}

static uint8_t hdrbuf[2 * 16384];
static void *spl_get_load_buffer(long offset, size_t size)
{
	(void)offset; (void)size;
	return hdrbuf;
}

/* the RAM U-Boot is loaded to (load address - 64: header included) */
static uint8_t dram[1 << 20];

/* --- shared between the SPL run (child) and the test (parent) ---------- */

enum { BOOTED = 1, RESET, FEL, HANG, CRASH };
static const char *const outcome_name[] = { "?", "booted", "reset", "FEL", "hang", "crash" };

struct shared {
	/* AXP209 data buffer 0x04-0x0f and faults */
	uint8_t axp[16];
	int axp_read_fails, axp_write_ignored;
	unsigned int axp_writes;
	/* the run */
	int outcome, copy, crashed;
	uint32_t fel_entry, loaded_from, loaded_size;
	int image_ok;
	unsigned int nand_inits;
	char log[32768];
	int loglen;
};
static struct shared *sh;
static int verbose;

int con_printf(const char *fmt, ...)
{
	va_list ap;
	int n;

	va_start(ap, fmt);
	n = vsnprintf(sh->log + sh->loglen, sizeof(sh->log) - sh->loglen, fmt, ap);
	va_end(ap);
	if (n > 0 && sh->loglen + n < (int)sizeof(sh->log)) {
		if (verbose)
			fputs(sh->log + sh->loglen, stdout);
		sh->loglen += n;
	}
	return n;
}

int con_puts(const char *s)
{
	return con_printf("%s", s);
}

/* --- platform calls of the code under test ------------------------------ */

struct sunxi_ccm_reg shim_ccm;

void board_nand_init(void)
{
	/* pinmux and clocks: nothing to model; counts the NAND inits */
	sh->nand_inits++;
	emu_rr->inits = sh->nand_inits;
}

int pmic_bus_read(u8 reg, u8 *data)
{
	if (sh->axp_read_fails || reg < 4 || reg > 0x0f)
		return -EIO;
	*data = sh->axp[reg];
	return 0;
}

int pmic_bus_write(u8 reg, u8 data)
{
	if (reg < 4 || reg > 0x0f)
		return -EIO;
	sh->axp_writes++;
	if (!sh->axp_write_ignored)
		sh->axp[reg] = data;
	return 0;
}

void reset_cpu(void)
{
	sh->outcome = RESET;
	_exit(0);
}

struct fel_stash {
	uint32_t sp, lr, cpsr, sctlr, vbar, cr;
} fel_stash = { .sp = 0x2000, .lr = 0xffff1234, .sctlr = 1 << 13 };
#define SUNXI_BROM_BASE	0xffff0000u

void return_to_fel(uint32_t sp, uint32_t lr)
{
	(void)sp;
	sh->outcome = FEL;
	sh->fel_entry = lr;
	_exit(0);
}

/*
 * spl_nand_load_element() for a legacy image, with SPL_RAW_IMAGE_SUPPORT
 * off (ctnand.config) and SPL_LEGACY_IMAGE_CRC_CHECK on: what U-Boot
 * 2023.01 runs there (spl_load_legacy_img(), spl_parse_legacy_header()).
 */
static int spl_nand_load_element(struct spl_image_info *spl_image,
				 struct spl_boot_device *bootdev, int offset,
				 struct legacy_img_hdr *header)
{
	struct legacy_img_hdr h;
	int err;

	(void)bootdev;
	err = nand_spl_load_image(offset, sizeof(*header), (void *)header);
	if (err)
		return err;
	if (be32(&header->ih_magic) != IH_MAGIC)
		return -EINVAL;		/* spl_parse_image_header(): no raw image */
	h = *header;
	h.ih_hcrc = 0;
	if (crc32(0, (const uint8_t *)&h, sizeof(h)) != be32(&header->ih_hcrc)) {
		puts("SPL: Image header CRC check failed!\n");
		return -EINVAL;
	}
	spl_image->size = be32(&header->ih_size) + sizeof(*header);
	if (spl_image->size > sizeof(dram))
		return -EFBIG;
	spl_image->load_addr = (uintptr_t)dram;
	spl_image->dcrc_data = (ulong)(dram + sizeof(*header));
	spl_image->dcrc_length = be32(&header->ih_size);
	spl_image->dcrc = be32(&header->ih_dcrc);
	/* spl_load_legacy_img(): the result of the read is not checked */
	(void)nand_spl_load_image(offset, spl_image->size, dram);
	sh->loaded_from = offset;
	sh->loaded_size = spl_image->size;
	return 0;
}

/* the copied functions (gen/spl_nand_x.c, gen/board_x.c; see Makefile) */
void spl_nand_load_failed(void);
#include "spl_nand_x.c"
#include "board_defs.h"
#include "board_x.c"

/* below: the test's own output, on stdout */
#undef printf
#undef puts

/* --- the flash: two U-Boot copies as Linux writes them ------------------- */

#define OFFS_A		0x800000
#define OFFS_B		0xc00000
#define PAGE		8192
#define IMG_DATA	(80 * 1024 + 100)	/* 11 pages with the header */

extern const uint16_t random_seed[128];	/* sunxi_nand_spl.c */
static uint8_t image[IMG_DATA + 64];

static void make_image(void)
{
	uint8_t *d = image + 64;
	struct legacy_img_hdr *h = (void *)image;
	uint32_t x = 12345;

	for (unsigned int i = 0; i < IMG_DATA; i++) {
		x = x * 1103515245 + 12345;
		d[i] = x >> 16;
	}
	memset(h, 0, sizeof(*h));
#define PUT32(f, v) do { uint32_t _v = (v); uint8_t *_p = (uint8_t *)&(f); \
		_p[0] = _v >> 24; _p[1] = _v >> 16; _p[2] = _v >> 8; _p[3] = _v; } while (0)
	PUT32(h->ih_magic, IH_MAGIC);
	PUT32(h->ih_size, IMG_DATA);
	PUT32(h->ih_load, 0x4a000000);
	PUT32(h->ih_ep, 0x4a000000);
	PUT32(h->ih_dcrc, crc32(0, d, IMG_DATA));
	h->ih_os = 17;
	h->ih_arch = 2;
	h->ih_type = 5;
	strcpy((char *)h->ih_name, "spl-rr test payload");
	PUT32(h->ih_hcrc, crc32(0, image, 64));
}

/* one page with BCH 40/1 KiB and the randomizer (format test, item A) */
static void put_page(uint32_t page, const uint8_t *data)
{
	static uint8_t raw[EMU_RAW];
	uint16_t seed = random_seed[page % 128];

	memset(raw, 0xff, sizeof(raw));
	for (int i = 0; i < 8; i++) {
		uint8_t cw[1028], oob[74];

		memcpy(cw, data + i * 1024, 1024);
		memset(cw + 1024, 0xff, 4);
		memcpy(oob, cw + 1024, 4);
		emu_ecc_encode(40, cw, 1028, oob + 4);
		memcpy(raw + i * 1024, data + i * 1024, 1024);
		emu_scramble(seed, 15, raw + i * 1024, 1024);
		emu_scramble(seed, 8 * 1024 + 15, oob, 74);
		memcpy(raw + PAGE + i * 74, oob, 74);
	}
	flash_put_page(page, raw);
}

static void write_copy(uint32_t offs)
{
	uint8_t page[PAGE];

	for (unsigned int o = 0; o < sizeof(image); o += PAGE) {
		memset(page, 0, sizeof(page));
		memcpy(page, image + o, sizeof(image) - o < PAGE ? sizeof(image) - o : PAGE);
		put_page((offs + o) / PAGE, page);
	}
}

/* the read-retry table of the bench board (fel-nandstate.py, SPEC §7) */
static const uint8_t table[8][8] = {
	{ 0x2f, 0x3e, 0x54, 0x9e, 0x34, 0x3e, 0x4a, 0x94 },
	{ 0x39, 0x43, 0x58, 0x95, 0x3e, 0x43, 0x4e, 0x8c },
	{ 0x37, 0x48, 0x52, 0x94, 0x3c, 0x47, 0x52, 0x8a },
	{ 0x35, 0x3d, 0x4e, 0x92, 0x3a, 0x3e, 0x46, 0x88 },
	{ 0x31, 0x3b, 0x4c, 0x8e, 0x36, 0x3c, 0x44, 0x85 },
	{ 0x2a, 0x39, 0x4a, 0x8c, 0x2f, 0x3b, 0x42, 0x84 },
	{ 0x20, 0x37, 0x48, 0x89, 0x25, 0x3a, 0x40, 0x7f },
	{ 0x16, 0x21, 0x36, 0x7d, 0x1b, 0x21, 0x2c, 0x73 },
};

/* a board: both copies intact, chip at @level, AXP209 counter cleared */
static void board(int level)
{
	emu_init();
	emu_owner(EMU_SPL);
	flash_reset();
	write_copy(OFFS_A);
	write_copy(OFFS_B);
	emu_rr_enable(table, level);
	memset(sh, 0, sizeof(*sh));
}

/* --- one SPL run --------------------------------------------------------- */

static void crash_handler(int sig)
{
	sh->crashed = sig;
	sh->outcome = CRASH;
	_exit(3);
}

static void spl_child(void)
{
	struct spl_image_info img;
	struct spl_boot_device bd = { .boot_device = BOOT_DEVICE_NAND };

	signal(SIGFPE, crash_handler);
	signal(SIGSEGV, crash_handler);
	signal(SIGABRT, crash_handler);
	memset(&img, 0, sizeof(img));
	con_puts("Trying to boot from NAND\n");	/* boot_from_devices() */
	if (spl_nand_load_image(&img, &bd)) {
		/* the SPL without P18: "failed to boot from all boot devices" */
		con_puts("SPL: failed to boot from all boot devices\n");
		sh->outcome = HANG;
		_exit(0);
	}
	sh->outcome = BOOTED;
	sh->copy = sh->loaded_from == OFFS_A ? 0 : sh->loaded_from == OFFS_B ? 1 : -1;
	sh->image_ok = sh->loaded_size == sizeof(image) &&
		       !memcmp(dram, image, sizeof(image));
	_exit(0);
}

/* run the SPL once on the current board state */
static int boot(void)
{
	pid_t pid;
	int status;

	sh->outcome = 0;
	sh->copy = -1;
	sh->loglen = 0;
	sh->log[0] = 0;
	sh->fel_entry = 0;
	sh->nand_inits = 0;
	sh->image_ok = 0;
	sh->loaded_from = 0;
	fflush(NULL);
	pid = fork();
	if (pid == 0)
		spl_child();
	waitpid(pid, &status, 0);
	if (!sh->outcome)
		sh->outcome = CRASH;
	return sh->outcome;
}

/* --- checks -------------------------------------------------------------- */

static unsigned int nchecks, nfail;
static char scenario[128];

static void check(int ok, const char *fmt, ...)
{
	va_list ap;

	nchecks++;
	if (ok)
		return;
	nfail++;
	printf("  FAIL [%s] ", scenario);
	va_start(ap, fmt);
	vprintf(fmt, ap);
	va_end(ap);
	printf("\n");
}

static int has(const char *s)
{
	return strstr(sh->log, s) != NULL;
}

static int count_of(const char *s)
{
	int n = 0;

	for (const char *p = sh->log; (p = strstr(p, s)); p++)
		n++;
	return n;
}

static void begin(const char *fmt, ...)
{
	va_list ap;

	va_start(ap, fmt);
	vsnprintf(scenario, sizeof(scenario), fmt, ap);
	va_end(ap);
}

static unsigned int scen_fail;
static void end(const char *result)
{
	printf("%-4s %-46s %s\n", nfail == scen_fail ? "PASS" : "FAIL", scenario, result);
	scen_fail = nfail;
}

static void expect_booted(int copy)
{
	check(sh->outcome == BOOTED, "outcome %s, expected booted", outcome_name[sh->outcome]);
	check(sh->copy == copy, "copy %d loaded, expected %d", sh->copy, copy);
	check(sh->image_ok, "the loaded image equals u-boot.img");
}

static void expect_clean_bus(void)
{
	check(emu_rr->violations == 0, "%lu protocol violations on the chip", emu_rr->violations);
	check(emu_rr->program_erase == 0, "no program or erase opcode");
}

static char line[256];
static const char *summary(void)
{
	snprintf(line, sizeof(line), "%s%s, chip at level %d, %lu OTP reads, AXP %02x/%02x",
		 outcome_name[sh->outcome], sh->outcome == BOOTED ? (sh->copy ? " B" : " A") : "",
		 emu_rr_level(emu_rr->reg), emu_rr->otp_reads, sh->axp[4], sh->axp[5]);
	return line;
}

/* --- scenarios ----------------------------------------------------------- */

/* the chip left at level L by a warm reset; pages decode at level 0 only */
static void t_levels(void)
{
	for (int l = 0; l < 8; l++) {
		begin("level %d left behind", l);
		board(l);
		boot();
		if (P17 || l == 0) {
			expect_booted(0);
			check(!has("bad ("), "no copy reported bad");
			check(emu_rr_level(emu_rr->reg) == 0 && emu_rr_level(emu_rr->applied) == 0,
			      "level 0 written and in use");
			check(sh->axp_writes == 0, "PMIC not written");
		} else {
			/* the board's failure at level 1, now with P18's way out */
			check(sh->outcome == RESET && has("U-Boot copy at 0x800000 bad") &&
			      has("trying 0xc00000") && has("NAND reset, trying again") &&
			      has("reset 1 of 3"),
			      "without P17: no copy, retry, reset 1 of 3 (%s)", outcome_name[sh->outcome]);
			check(emu_rr_level(emu_rr->reg) == l, "without P17: the chip stays at level %d", l);
		}
		if (P17) {
			check(has("SPL: NAND read-retry level 0"), "console: read-retry level 0");
			check(emu_rr->otp_reads == 1 && emu_rr->otp_exits == 1, "one OTP read, left again");
		} else {
			check(emu_rr->otp_reads == 0 && emu_rr->frames == 0, "without P17: no OTP read, no level written");
		}
		expect_clean_bus();
		end(summary());
	}
}

/* caught in the middle of an operation: nothing is taken before FFh */
static void t_stuck(void)
{
	begin("level 2, chip stuck until FFh");
	board(2);
	emu_rr->stuck = 1;
	boot();
	check(emu_rr->stuck == 0, "FFh ended the stuck state");
	if (P17) {
		expect_booted(0);
		check(emu_rr_level(emu_rr->reg) == 0, "level 0");
	} else {
		check(sh->outcome == RESET, "without P17: reset (%s)", outcome_name[sh->outcome]);
	}
	expect_clean_bus();
	end(summary());
}

/* one page of copy A decodes only at @mask's levels (worn) */
static void t_worn_page(const char *name, uint8_t mask, int expect_copy)
{
	uint32_t page = OFFS_A / PAGE + 5;

	begin("%s", name);
	board(0);
	emu_rr_page_mask(page, mask);
	boot();
	expect_booted(expect_copy);
	if (expect_copy == 0) {
		char want[64];
		int l = __builtin_ctz(mask);

		snprintf(want, sizeof(want), "page %u read at retry level %d", page, l);
		check(has(want), "console: %s", want);
	} else {
		check(has("U-Boot copy at 0x800000 bad (-74)"), "copy A bad (-74)");
		check(!has("read at retry level"), "no page recovered");
	}
	check(emu_rr_level(emu_rr->reg) == 0, "level 0 restored after the retry");
	expect_clean_bus();
	end(summary());
}

/* a transient read failure that a NAND reset clears: the second attempt */
static void t_transient(void)
{
	begin("transient read failure, cleared by a reset");
	board(0);
	emu_rr->glitch_until_init = 2;	/* every read corrupt before the 2nd nand_init() */
	boot();
	expect_booted(0);
	check(has("NAND reset, trying again"), "second attempt");
	check(sh->nand_inits == 2, "nand_init() twice (%u)", sh->nand_inits);
	check(sh->axp_writes == 0, "PMIC not written");
	expect_clean_bus();
	end(summary());
}

/* no copy loads at any level: retry, 3 counted resets, then FEL, bounded */
static void t_dead_end(void)
{
	int i;

	begin("no copy loads: resets, then FEL");
	board(0);
	emu_rr_page_mask(OFFS_A / PAGE + 3, 0);
	emu_rr_page_mask(OFFS_B / PAGE + 7, 0);
	for (i = 1; i <= 3; i++) {
		boot();
		check(sh->outcome == RESET, "run %d: reset (%s)", i, outcome_name[sh->outcome]);
		check(count_of("NAND reset, trying again") == 1, "run %d: one second attempt", i);
		check(sh->axp[4] == i && sh->axp[5] == 0xbc, "run %d: count %d, magic bc (%02x %02x)",
		      i, i, sh->axp[4], sh->axp[5]);
		check(sh->nand_inits == 2, "run %d: nand_init() twice", i);
	}
	check(has("reset 3 of 3"), "console: reset 3 of 3");
	boot();
	check(sh->outcome == FEL && sh->fel_entry == 0xffff0020,
	      "run 4: FEL at 0xffff0020 (%s, %08x)", outcome_name[sh->outcome], sh->fel_entry);
	check(has("entering FEL") && sh->axp[4] == 3, "run 4: count stays 3");
	boot();
	check(sh->outcome == FEL && sh->axp[4] == 3, "run 5: FEL again, no more resets");
	/* the system clears the counter after a repair (Linux after a boot) */
	emu_rr->nmask = 0;
	sh->axp[4] = 0;
	boot();
	expect_booted(0);
	expect_clean_bus();
	end("3 resets, FEL at 0xffff0020 twice, then booted after the counter was cleared");
}

static void t_pmic(const char *name, int count, int magic, int rfail, int wign, int want, int newcount)
{
	begin("%s", name);
	board(0);
	emu_rr_page_mask(OFFS_A / PAGE, 0);
	emu_rr_page_mask(OFFS_B / PAGE, 0);
	sh->axp[4] = count;
	sh->axp[5] = magic;
	sh->axp_read_fails = rfail;
	sh->axp_write_ignored = wign;
	boot();
	check(sh->outcome == want, "outcome %s, expected %s", outcome_name[sh->outcome],
	      outcome_name[want]);
	check(sh->axp[4] == newcount, "count %02x, expected %02x", sh->axp[4], newcount);
	if (want == FEL)
		check(sh->fel_entry == 0xffff0020, "FEL entry %08x", sh->fel_entry);
	end(summary());
}

/* P17 sends nothing but READ ID to another chip */
static void t_other_chip(void)
{
	static const uint8_t samsung[8] = { 0xec, 0xd7, 0x94, 0x7a, 0x54, 0xc3, 0, 0 };

	begin("another chip (Samsung ID)");
	board(0);
	emu_set_id(samsung);
	boot();
	expect_booted(0);
	check(emu_rr->otp_reads == 0 && emu_rr->frames == 0, "no OTP read, no frame");
	check(!has("read-retry"), "no read-retry message");
	expect_clean_bus();
	end(summary());
}

/*
 * A table that fails its checks: no level is written. The OTP entry itself
 * leaves CCh = 4Dh (and FFh = 40h), as P6 does at every boot (SPEC §8 of
 * ctnand-readretry); the other seven registers keep their level. Whether
 * CCh = 4Dh hurts the reads is not known; this model reads only at an exact
 * row of the table, its worst case: no copy, and P18 takes over.
 */
static void t_bad_table(int level)
{
	static const uint8_t regs[8] = { 0xcc, 0xbf, 0xaa, 0xab, 0xcd, 0xad, 0xae, 0xaf };
	int same = 1;

	begin("invalid OTP table, level %d", level);
	board(level);
	for (int c = 0; c < 8; c++)
		emu_rr->otp[2 + 128 * c + 64] ^= 0x01;	/* every copy: one inverse */
	boot();
	check(has("SPL: NAND read-retry off (-74)"), "console: read-retry off (-74)");
	check(count_of("read-retry off") == 2 && emu_rr->otp_reads == 10 && emu_rr->otp_exits == 10 &&
	      emu_rr->frames == 10, "per NAND init 5 OTP reads, each left again, only the unlock "
	      "frames (%lu, %lu, %lu)", emu_rr->otp_reads, emu_rr->otp_exits, emu_rr->frames);
	check(emu_rr->reg[0xcc] == 0x4d && emu_rr->reg[0xff] == 0x40, "CCh = 4Dh, FFh = 40h left");
	for (int i = 1; i < 8; i++)
		same &= emu_rr->reg[regs[i]] == table[level][i];
	check(same, "the other seven registers keep level %d", level);
	check(sh->outcome == RESET && has("reset 1 of 3"),
	      "model worst case: no copy, P18 resets (%s)", outcome_name[sh->outcome]);
	expect_clean_bus();
	end(summary());
}

int main(int argc, char **argv)
{
	verbose = argc > 1 && !strcmp(argv[1], "-v");
	sh = mmap(NULL, sizeof(*sh), PROT_READ | PROT_WRITE, MAP_SHARED | MAP_ANONYMOUS, -1, 0);
	if (sh == MAP_FAILED || emu_init())
		return 77;
	make_image();
	printf("tests/spl-rr: the SPL %s P17 (read-retry), with P18 (no dead end)\n",
	       P17 ? "with" : "WITHOUT (control)");

	t_levels();
	t_stuck();
	if (P17) {
		t_worn_page("copy A page 5 decodes at level 3 only", 0x08, 0);
		t_worn_page("copy A page 5 decodes at level 7 only", 0x80, 0);
		t_worn_page("copy A page 5 decodes at no level", 0x00, 1);
	} else {
		t_worn_page("copy A page 5 decodes at level 3 only", 0x08, 1);
	}
	t_transient();
	t_dead_end();
	t_pmic("PMIC: no magic, count garbage", 0x77, 0x00, 0, 0, RESET, 1);
	t_pmic("PMIC: count 2 (P9 counted 2 starts)", 2, 0xbc, 0, 0, RESET, 3);
	t_pmic("PMIC: count 3 already", 3, 0xbc, 0, 0, FEL, 3);
	t_pmic("PMIC: count ff (P9's maximum)", 0xff, 0xbc, 0, 0, FEL, 0xff);
	t_pmic("PMIC: cannot be read", 0, 0xbc, 1, 0, FEL, 0);
	t_pmic("PMIC: writes have no effect", 1, 0xbc, 0, 1, FEL, 1);
	t_other_chip();
	if (P17) {
		t_bad_table(0);
		t_bad_table(3);
	}

	printf("tests/spl-rr%s: %u checks, %u failed -> %s\n", P17 ? "" : " (control)",
	       nchecks, nfail, nfail ? "FAIL" : "PASS");
	return nfail ? 1 : 0;
}

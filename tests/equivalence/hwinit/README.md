<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
# Hardware-init equivalence: proven U-Boot vs ctnand U-Boot

**Question.** Does the ctnand U-Boot (2023.01 + `patches/`, variant
`ctnand`; also `ctnand-rr` with P6 and the shipped `ctnand-rr-bc` with P6 and P9) initialise the Cubietruck hardware
in the same way as the U-Boot that booted boards #2–#4? That covers
DRAM, clocks, PMIC, UART, pinmux and the SPL NAND loader settings.
Every difference must be shown and judged.

QEMU has no A20, so hardware init cannot be emulated. The test compares the
configuration, the control device tree and the machine code instead.

```
./run.sh             # build what is missing or stale, compare (also: make)
./run.sh --no-build  # compare again with the existing builds
./run.sh --record    # and keep the report in report/
./run.sh --help
```

Output: `REPORT.md` gives PASS, EXPECTED-DIFF, UNEXPECTED-DIFF, FAIL or SKIP
for each item; `summary.txt` and the other `*.txt` files hold the details.
They are written to `build/equivalence-hwinit/report/`. `report/` here is the
recorded run, and `report/runs.log` has one line per recorded run. The exit
status is 0 when no item is UNEXPECTED-DIFF or FAIL. Tools: the
`arm-linux-gnueabihf-` binutils and gcc, `dtc`, `patch`, `python3` (standard
library only). It never touches hardware or `/dev`.

**The proven side.** The binaries that ran on the boards are not public.
`proven/ct4.config` and `proven/ct4-sources.patch` are: the configuration of
the proven U-Boot and the three source files in which it differs from
U-Boot 2023.01. `run.sh` rebuilds the proven U-Boot from them. Without the
archive of the binaries, that rebuild is the proven side, and items P1 and
P2 are SKIP. With it (`PROVEN_DIR`, see [../README.md](../README.md)), the
archived build tree is the proven side, P1 identifies its files as the ones
that ran, and P2 shows that the public rebuild has the same code. The
recorded run used the archive.

## Result

**Overall: EXPECTED-DIFF.** There is no UNEXPECTED-DIFF. Every difference
comes from P1, P2, P14, P18, P6, P17 or the `ctnand.config` / layout
fragments, and none of them touches DRAM, clock, PMIC, UART or pinmux
initialisation.

| item | check | result |
|---|---|---|
| P1 | which files are the proven ones | PASS |
| P2 | the public rebuild (2023.01 + `proven/`) has the code of the proven ELFs | PASS |
| P3 | the analysed ctnand ELFs are those of `out/ctnand` | PASS |
| T1 | the comparison does flag a real hardware-init change | PASS: a ctnand SPL rebuilt with `DRAM_CLK` 480 and `AXP_DCDC2_VOLT` 1425 shows exactly `dram_para` and `sunxi_board_init` as CODE |
| C1 | `.config`, all 1775 options | EXPECTED-DIFF: 45 differ, all expected; 394 hardware options, 4 differ (3 SPL loader options from P2, `NAND_BBT_READONLY` from P4). Since P18: 1780 options, 51 differ, among them the four P18 options and `SPL_SYS_MALLOC_F_LEN` 0x2000 -> 0x400 |
| C2 | board-header `#define`s (UART clock/ports, SDRAM base, init RAM) | PASS |
| D1 | control DTB, 202 nodes | EXPECTED-DIFF: 3 properties of `nand@0` (P1) |
| M1 | SPL machine code, 268 symbols | EXPECTED-DIFF: every DRAM/clock/PMIC/I2C/UART/GPIO/timer function and the NAND controller set-up is IDENTICAL or RELOC; differences only in the image-load path (P2, P18), in the NAND read loop (P14), in `nand_init()` (P18: the configuration is detected again after a reset) and in `board_init_f_alloc_reserve` (one immediate: the smaller pre-DRAM malloc area) |
| M2 | SPL SRAM stack during `board_init_f` | EXPECTED-DIFF: same demand (≤ 464 B); margin 2332 → 784 B with P2 and P14; since P18 the pre-DRAM malloc area is 0x400 instead of 0x2000 (nothing allocates before DRAM), the stack starts at 0x7b00 instead of 0x5f00, margin 7656 B; fails below 512 B |
| M3 | U-Boot proper, hardware-related files (710 symbols) | EXPECTED-DIFF: 708 IDENTICAL/RELOC; `env_get_location` (no stored env) and `ofnode_get_path` (CMD_MTD off) |
| L1 | SPL NAND loader | EXPECTED-DIFF: copy A at 0x800000 (block 4), loaded as before; P2 adds copy B at block 6 and CRC checks; the reader's source differs only inside `nand_read_buffer()` (P14), `nand_init()` and the configuration static (P18); with no copy loadable P18 resets the NAND, tries again, resets the board (counted) and enters FEL instead of hanging |
| S1 | size budget | EXPECTED-DIFF: SPL 21428 → 22976 B of 24480 B (`ctnand`; 23272 B since P18); same eGON header and length |
| R1 | ctnand-rr vs ctnand | EXPECTED-DIFF: the SPL differs only by P17 (13 symbols: level 0 at NAND init and the per-page read-retry, after DRAM init); U-Boot proper differs only by P6 |
| R2 | ctnand-rr-bc (the shipped default, P6 + P9) vs ctnand-rr | EXPECTED-DIFF: the bootcount options; SPL: `board_init_r` only, where U-Boot's own `bootcount_inc()` call reduces to one read of `gd->flags` (the SPL has empty `bootcount_load/store`); U-Boot proper: the sunxi PMIC bus helpers (`pmic_bus_init/read/write`) and `uclass_get_device_by_driver`, linked in for P9's AXP209 backend; no other hardware-related symbol differs |

## Which binaries are "proven" (P1, P2)

These are the binaries that ran (paths inside the archive):

| file | role | identical to |
|---|---|---|
| `armbian/u-boot-cubietruck-nand_2023.01-ct4.1_armhf.deb`: `sunxi-spl.bin` | SPL in blocks 0–3 of boards #2–#4 | `u-boot-2023.01/spl/sunxi-spl.bin` = `scratch/uboot-split/spl-hwinit-nand-2023.bin` (FEL smoke test, first standalone boot) |
| same deb: `u-boot.img` | U-Boot ct4 in block 4 | `armbian/chain-ct4/uboot-proper-ct4.img`; its uImage payload = `u-boot-2023.01/u-boot-dtb.bin` |

P1 also confirms that `objcopy` of `u-boot-2023.01/u-boot` plus
`dts/dt.dtb` gives `u-boot-dtb.bin`. Likewise, `objcopy` of
`spl/u-boot-spl` gives the payload of `sunxi-spl.bin` after the
0x60-byte eGON header. **So the archived ELFs `spl/u-boot-spl` and
`u-boot` are exactly the proven SPL and U-Boot ct4.** The eGON checksum,
the uImage header CRC and the uImage data CRC all check out.

P2 ties the public files to them. `run.sh` first requires that
`proven/ct4.config` is the archived tree's `.config` and that
`proven/ct4-sources.patch` gives exactly its changed sources. It then
compares the rebuild (pristine 2023.01 tarball + `proven/`) with the
archived ELFs: the same `.config` after `olddefconfig`, an SPL that is
byte-identical in all 262 symbols, and a U-Boot identical in 4419 of 4420
symbols. The exception is `version_string`, which differs only in the build
date. The archived SPL ELF dates from 2026-07-06 and the `.config` from
2026-07-10 (ct3/ct4 changed only the bootcmd), so this also shows that
**the `.config` describes the proven SPL exactly**, and comparing
configurations is valid.

The 3 changed sources are a pylibfdt Makefile stub, the ct3
`nand_block_checkbad() { return 0; }` hack and the nfc node in the board DTS.

On the new side, `run.sh` builds `ctnand`, `ctnand-rr` and `ctnand-rr-bc` with
`KEEP_BUILD=1 ./build.sh` in the work directory, again whenever the patches,
the configuration fragments or `inputs.lock` change. P3 checks that every
output matches the repository's `out/ctnand` byte for byte. It also checks
that the kept ELFs produce those outputs.

## Method

**C1 `.config`.** Every option of both `.config` files is compared, with
numbers compared by value (`8192` equals `0x2000`). An option that appears
or disappears also counts as a difference. Each difference must match an
entry in `expected.py` with the exact proven and new values, its origin
(patch or fragment) and whether SPL or U-Boot proper uses it. Anything else
is UNEXPECTED-DIFF. A regex (`HW_CONFIG_RE`) selects the 394
hardware-relevant options for a separate table (`report/config.txt`).

**C2 defines.** These are the `#define CONFIG_*` lines in `spl/u-boot.cfg`
and `u-boot.cfg` that are not Kconfig options, i.e. those that come from
`include/configs/sunxi-common.h`.

**D1 DTB.** The tool parses both FDTs and compares every node and property
as raw bytes. This is valid because the phandle numbering is checked first
and is identical. Nodes are grouped into memory, cpus, pinctrl,
PMIC/regulators, clocks, UART, I2C, NAND, MMC and so on, and `dtc -s` diffs
go to `dtb.txt`. The SPL has no device tree (`SPL_OF_CONTROL` is not set in
either build).

**M1/M3 machine code (`elfcmp.py`).** Symbols (functions and objects) are
matched by name plus source file, the file taken from the DWARF line table
(`nm -l`). Each pair gets one of these results:

| result | meaning |
|---|---|
| IDENTICAL | same bytes |
| RELOC | same instruction stream (same lengths, same opcodes and operands); only addresses differ, and each one resolves to the same symbol+offset, linker label, section start/end or string content in both builds |
| STRINGS | as RELOC, but a referenced string literal has other text |
| CODE | the instructions or the object content differ (unified diff of the normalised listings in `*-diffs.txt`) |
| ONLY-A / ONLY-B | the symbol exists only in proven / only in new |

The normalisation does the following:
- Branch targets and `@ (addr <sym>)` comments become `<sym+off>`.
- Literal-pool words are compared raw first and then symbolically.
- Odd values count as Thumb pointers only if they land in a function.
- Unnamed constant tables and GCC's numbered `CSWTCH.N` / `__func__.N`
  objects are compared by content.
- PC-relative `.word` displacements in assembly are resolved.
- U-Boot's `.bss` overlays `.rel.dyn` in the ELF, so only its size is
  compared.

Register constants (for example CCU 0x01c20000) are not addresses inside
the image, so they must match exactly. A difference in any DRAM timing,
PLL factor, PMIC voltage or pin function therefore shows up as CODE.

**T1 sensitivity.** `run.sh` copies the kept ctnand build tree and changes
two hardware options (`DRAM_CLK` 432 → 480, `AXP_DCDC2_VOLT` 1400 → 1425).
It then rebuilds the SPL, and T1 requires the comparison to flag exactly
the two places that hold these values. One is the `dram_para` table; the
other is the `movw r0, #1425` immediate before `axp_set_dcdc2` in
`sunxi_board_init`. All other symbols must stay IDENTICAL/RELOC. The check
thus shows that the normalisation hides addresses but not hardware
constants.

**M2 stack (`stackdepth.py`).** Until `board_init_f` returns, the SPL runs
on an SRAM stack that starts at `CONFIG_SPL_STACK` minus the malloc_f and
gd reserve, and grows down toward the end of the image. This phase covers
clocks, UART, PMIC and DRAM init. Nothing stops the stack from growing into
the image, so M2 requires a margin of at least 512 B
(`stackdepth.MIN_SRAM_MARGIN`) and is FAIL below it.
`tests/check-static.py` applies the same check to the SPL of every variant
in `out/`, without the proven side. `stackdepth.py` computes a static worst
case over the call graph of `board_init_f`:
- The frame of a function is the sum of all its stack decrements.
- Tail calls count as calls.
- Indirect calls are resolved as follows: I2C adapter → `twsi_*`, serial
  → `eserial*`, tiny-printf → `putc_*`; `cyclic_run` has none because
  `cyclic_register` is not linked.

The result is an upper bound, with one exception that the report lists
under "recursion": a call cycle is counted once. The cycles here are the
console output inside `hang()` and `printf()` on error paths.

**L1 NAND loader.** This item shows the configuration, which objects the
SPL builds from `drivers/mtd`, and the `CONFIG_` symbols that
`sunxi_nand_spl.c` reads. It checks the constants in the machine code
(`mov.w r0, #8388608` for 0x800000, 0xc00000, the `crc32_wd` call) and
gives the instruction diff of the old loader against the new per-copy
loader. It also parses the uImages (magic, header CRC, data CRC, load,
entry). For the reader `sunxi_nand_spl.c` it compares the two source files:
`nand_spl_load_image`, into which GCC inlines the whole reader, may differ
only if every changed source line lies inside `nand_read_buffer()` (P14).

**S1 sizes.** Sizes are checked against `SPL_MAX_SIZE`, the eGON header is
compared byte for byte except the checksum, and both checksums are
verified. `u-boot.img` is checked against one NAND block minus one page.

## Findings

### Configuration (C1, C2)

All DRAM, CPU-clock, PMIC, UART, SPL-layout, BROM-header and NAND-geometry
options are equal. Examples:

| option | proven = new |
|---|---|
| `DRAM_CLK` / `DRAM_MBUS_CLK` / `DRAM_ZQ` / `DRAM_EMR1` / `DRAM_TPR3` / `DRAM_DQS_GATING_DELAY` | 432 / 300 / 127 / 4 / 0 / 0; `DRAM_ODT_EN` not set; `DRAM_TIMINGS_VENDOR_MAGIC=y` |
| `MACPWR`, `SATAPWR`, `USB*_VBUS_PIN` | equal |
| `SYS_CLK_FREQ` | 912000000 |
| `AXP209_POWER`, `AXP_DCDC2/3_VOLT`, `AXP_ALDO2/3/4_VOLT` | y, 1400/1250 mV, 3000/0/0 mV (`AXP_ALDO3_VOLT_SLOPE_NONE`) |
| `CONS_INDEX`, `BAUDRATE`, `SYS_NS16550_CLK` (header) | 1, 115200, 24000000 |
| `SPL_TEXT_BASE`, `SPL_MAX_SIZE`, `SPL_PAD_TO`, `SPL_STACK`, `SPL_SYS_MALLOC_F_LEN`, `SPL_STACK_R_ADDR`, `SPL_BSS_START_ADDR` | 0x60, 0x5fa0, 0x8000, 0x8000, 0x2000, 0x4fe00000, 0x4ff80000 |
| `SPL_IMAGE_TYPE`, `DEFAULT_DEVICE_TREE` | sunxi_egon, sun7i-a20-cubietruck |
| `SYS_NAND_BLOCK_SIZE` / `PAGE_SIZE` / `OOBSIZE`, `NAND_SUNXI_SPL_ECC_*` | 0x200000 / 8192 / 640, 64 bit / 1024 / 1024 |
| `SYS_NAND_U_BOOT_OFFS` | 0x800000 (block 4) |

Only 3 options that the SPL uses differ, all from P2 and its design:

| option | proven | new |
|---|---|---|
| `SYS_NAND_U_BOOT_OFFS_REDUND` | 0x800000 (= OFFS, so `#if OFFS != OFFS_REDUND` removes the fallback) | 0xC00000 (block 6) |
| `SPL_LEGACY_IMAGE_CRC_CHECK` | not set | y |
| `SPL_RAW_IMAGE_SUPPORT` | y | not set |

The other 42 differences are U-Boot proper only:
- bootcmd/bootargs, keyed autoboot, boot retry;
- `CMD_MTD` → `CMD_MTDPARTS` (and the sub-options it makes visible),
  `CMD_NAND_TRIMFFS` off;
- environment `ENV_IS_IN_FAT` → `ENV_IS_NOWHERE` with `ENV_SOURCE_FILE=ctnand`
  (P3);
- `MTDIDS/MTDPARTS_DEFAULT` from the layout fragment;
- `SYS_BOOTM_LEN`, `FIT_VERBOSE`, `PXE_STRICT_FDT` (P10), `ZSTD`/`XXHASH`
  (P8), `NAND_BBT_READONLY` (P4);
- `LOCALVERSION_AUTO` (the version string).

`report/REPORT.md` lists all of them with their reasons.

### Device tree (D1)

202 nodes on both sides and identical phandles. The memory, cpus, pinctrl
(17 nodes), PMIC/regulators (14), clocks (7), UART (9), I2C (5) and MMC
nodes are identical. Only `/soc/nand-controller@1c03000/nand@0` differs:
P1 adds `nand-ecc-strength = <40>`, `nand-ecc-step-size = <1024>` and
`nand-on-flash-bbt`.

Without the first two properties, the proven U-Boot proper already used 40
bit / 1 KiB. `sunxi_nand_ecc_init()` falls back to `nand_ids.c`, where
`H27UCG8T2ATR-BC` (ad de 94 da 74 c4) has `NAND_ECC_INFO(40, SZ_1K)`. The
test checks this in the sources. **The ECC setting is therefore unchanged.
The functional change is the flash BBT**, read-only through P4. It replaces
ct3's "no bad-block check at all", and it concerns NAND reads in U-Boot
proper, not hardware init.

### SPL machine code (M1)

| area | symbols | result |
|---|---|---|
| CPU start-up, vectors, cache (`arch/arm/cpu`, `arch/arm/lib`) | 19 | 17 IDENTICAL, 2 RELOC |
| SoC: `board_init_f`, `clock_init*`, `clock_set_pll1`, DRAM (`dramc_init`, `mctl_*`), timer, pinmux, PMIC bus (`arch/arm/mach-sunxi`) | 46 | 32 IDENTICAL, 14 RELOC |
| board: `sunxi_board_init`, `sunxi_dram_init`, `dram_para`, `board_nand_init` (`board/sunxi`) | 7 | 3 IDENTICAL, 4 RELOC (`dram_para` IDENTICAL) |
| PMIC AXP209 (`axp_init`, `axp_set_dcdc2/3`, `axp_set_aldo2/3/4`) | 7 | 1 IDENTICAL, 6 RELOC |
| I2C mvtwsi | 16 | 12 IDENTICAL, 4 RELOC |
| GPIO | 4 | 3 IDENTICAL, 1 RELOC |
| UART ns16550 / serial | 24 | 17 IDENTICAL, 7 RELOC |
| NAND SPL reader `sunxi_nand_spl.c` (incl. `ecc_bytes`, `random_seed`) | 11 | 10 IDENTICAL or RELOC, `nand_spl_load_image` CODE (P14) |
| SPL NAND loader `spl_nand.c` | 6 | 4 IDENTICAL/RELOC, `spl_nand_load_image` CODE, `spl_nand_load_copy` ONLY-B (P2) |
| SPL framework | 30 | 21 IDENTICAL/RELOC, 9 differences (below) |
| MMC, common, lib, no line info | 98 | IDENTICAL/RELOC except `image_check_hcrc` and `crc32*` (new, P2) |

The 17 differences (`report/spl-diffs.txt`) all belong to loading the U-Boot
image:
- `nand_spl_load_image` (P14): the read loop `nand_read_buffer()`, inlined
  here, keeps the seed period and restores it after a failed re-read. GCC
  allocates the registers of the whole function anew, so its listing differs
  throughout (640 → 716 B); L1 shows that the source differs only in those
  14 lines. `nand_init`, the pinmux and clock set-up, `nand_read_page` and
  both tables are IDENTICAL or RELOC.
- `spl_nand_load_image` (P2) and the new `spl_nand_load_copy`. The latter is
  the old element loader plus the CRC check; `nand-loader.txt` shows the
  instruction diff.
- `spl_parse_legacy_header`: header CRC, store the data-CRC parameters.
- `image_check_hcrc`, `crc32`, `crc32_no_comp`, `crc32_wd`, `crc_table`
  (new).
- `spl_parse_image_header`: no raw fallback, returns -EINVAL. Gone with it:
  `spl_set_header_raw_uboot`, `spl_get_image_pos` and three `_binman_*`
  symbols.
- `board_init_r`: `struct spl_image_info` gains 12 bytes (memset 36 → 48,
  frame +16), and the inlined `spl_load_image()` gains U-Boot's generic
  data-CRC check, which P2 skips by clearing `dcrc_length`. The boot order,
  loader loop, `spl_check_board_image` and `jump_to_image_no_args` calls
  are the same.
- `preloader_console_init`: the banner literal only.

**All code that runs before DRAM is up (`board_init_f`) is unchanged.**

### SRAM stack (M2)

| | initial sp | image end | SRAM between | worst-case `board_init_f` | margin |
|---|---|---|---|---|---|
| proven | 0x5f00 | 0x5414 | 2796 B | 464 B | 2332 B |
| new | 0x5f00 | 0x5a20 | 1248 B | 464 B | **784 B** |

The stack demand is the same because the code is the same. The new SPL is
1548 bytes longer (P2 with CRC32 1476 B, P14 72 B), which moves its end that
much closer to the stack. The static bound leaves 784 B; the guard is at
512 B. P2 and P14 themselves run later, on the DRAM stack (`SPL_STACK_R` at
0x4fe00000).

### U-Boot proper (M3)

The 710 symbols in hardware-related files are:
- `arch/arm/mach-sunxi`, `board/sunxi`, `arch/arm/cpu|lib`;
- `drivers/{power,clk,pinctrl,gpio,serial,i2c,core,reset,phy/allwinner,video/sunxi}`;
- `sunxi_mmc.c`, `designware.c`, `sunxi_nand.c`;
- `common/board_f.c`, `board_r.c`, `memsize.c`.

708 of them are IDENTICAL or RELOC. That includes DRAM-size detection
(`dram_init`, `dram_init_banksize`, `get_ram_size`), `board_init`,
`misc_init_r`, `clock_get_pll5p/pll6`, `clock_twi_onoff`, the pinctrl,
clock and UART drivers, the U-Boot proper NAND controller driver and the
`init_sequence_f` / `init_sequence_r` tables. AXP209 voltages are set only
in the SPL; U-Boot proper has no `axp_set_*`.

The two differences:
- `env_get_location`: no stored environment (`ENV_IS_NOWHERE`).
- `ofnode_get_path`: gone with `CMD_MTD`.

The other 233 differing symbols of U-Boot proper (zstd, UBIFS, mtdparts,
env, the ct3 checkbad hack vs P4, boot retry...) are not hardware init. They
are listed with their attribution in `report/proper-other.txt`.

### SPL NAND loader and P2 (L1)

- `sunxi_nand_spl.c` reads only `CONFIG_MACH_SUN9I`. On the first read it
  detects the format and caches it in `static struct nfc_config conf`:
  address cycles (5 then 4), page size (2K…16K), ECC step (1K then 512),
  strength (from the maximum down), and scrambling with the seed table.
  The source of this code is the same on both sides, so **ECC detection and
  the page size are unchanged**; its machine code is part of
  `nand_spl_load_image`, which P14 changes (see M1). P14 only acts after a
  page could not be corrected: a good copy A is read with the same
  controller commands as before. The page/OOB/ECC options only feed the
  `sunxi-spl-with-ecc.bin` image builder, whose boot0 page format is the
  subject of `tests/equivalence/format`.
- Copy A: `spl_nand_get_uboot_raw_page()` is IDENTICAL and returns 0x800000
  (block 4). New: copy B at 0xC00000 (block 6).
- **A U-Boot proper written at block 4 is loaded exactly as before.** The
  SPL calls `nand_spl_load_image(0x800000, 64, header)`, checks the magic,
  then calls `spl_load_legacy_img` with `spl_nand_legacy_read`. That loads
  header and data to load−64 and jumps to the entry: 0x4a000000 for both
  ct4 and the new `u-boot.img`. The same functions, struct offsets and
  arguments are used. P2 adds two checks that both images pass: the header
  CRC and the data CRC (`crc32_wd` over the data at its load address, in
  64 KiB chunks).

P2's change in behaviour:

| block 4 (copy A) | proven SPL | new SPL |
|---|---|---|
| valid uImage, CRCs good | load, jump | same reads, same jump; CRCs computed (they pass) |
| header good, data damaged | **starts the damaged image** (no CRC; `spl_load_legacy_img` ignores read errors, and the SPL reader does not report ECC errors on unscrambled pages) | `SPL: U-Boot copy at 0x800000 bad (err), trying 0xc00000` → block 6 |
| header CRC bad | uses the header | -EINVAL → block 6 |
| readable, no uImage magic | **starts it as raw u-boot.bin** | -EINVAL → block 6 |
| erased / unreadable first page | format detection fails → `SPL: failed to boot from all boot devices`, hang | block 6 (detection runs again there) |
| block 6 also bad | — | `failed to boot from all boot devices`, hang (the proven end state) |

Once the format has been detected on copy A, copy B is read with the cached
format. P14 makes sure that an uncorrectable page in copy A leaves that
cached format intact; `tests/equivalence/format` item R2 runs this case. Booting takes slightly longer
(header CRC + data CRC over ~780 KiB in the SPL).

### Size (S1)

| | u-boot-spl.bin | of SPL_MAX_SIZE | eGON length | u-boot.img | of block − page |
|---|---|---|---|---|---|
| proven | 21428 B | 24480 B (3052 free) | 0x6000 | 779140 B | 2088960 B |
| new | 22976 B | 24480 B (1504 free) | 0x6000 | 799596 B | 2088960 B |

The eGON headers are byte-identical apart from the checksum ("SPL" v2,
dt-name `sun7i-a20-cubietruck`, length 0x6000), and both checksums are
valid. The BROM therefore loads the same 24 KiB in both cases.

### ctnand-rr (R1)

The `.config` differences are `NAND_HYNIX_H27UCG8T2ATR_READ_RETRY=y` (P6) and,
since P17, `SPL_NAND_HYNIX_H27UCG8T2ATR_READ_RETRY=y`. Before P17 the SPL
was IDENTICAL in all 263 symbols. P17 adds its own code
(`sunxi_nand_spl_hynix_rr.c`, the ID check and table validation of
`hynix_rr.c`) and changes `nand_init` (the read-retry set-up after the
unchanged controller and chip reset) and `nand_spl_load_image` (the
per-page retry in the inlined `nand_read_buffer()`); all of it runs after
DRAM init, and nothing else in the SPL differs.
In U-Boot proper's hardware files:
- `board_quiesce_devices` is new and called by bootm just before the kernel
  starts, to restore the chip's default read thresholds.
- `sunxi_nfc_cmd_ctrl` compares `cmd_cycles` instead of post-decrementing
  it. The NFC command is the same for 1 or 2 command cycles; only an
  address-only flush no longer sends a stale CMD2.

Neither touches clocks, DRAM, PMIC, UART or pinmux.

## Conclusions and risks

1. **The hardware init is the same as proven.** That covers DRAM (same
   `dram_para`, same `dramc_init`/`mctl_*` code), clocks (PLL1 at
   912 MHz, the same `clock_init*`), PMIC (same AXP209 voltages and code),
   UART (UART0 at 115200 from 24 MHz, same ns16550 code), pinmux/GPIO,
   timer, the CPU start-up code and the SPL's NAND controller setup and
   format detection. The proof rests on the identical configuration, the
   identical board headers and function-by-function machine code that is
   either identical or identical after relocation; the data tables
   `dram_para`, `pll1_para`, `hpcr_value`, `tRFC_DDR3_table`, `ecc_bytes`
   and `random_seed` are byte-identical. U-Boot proper's
   DRAM-size detection and its clock, pinctrl and PMIC drivers are also
   identical. The DT is identical except for the NAND node, and its
   ECC values equal what the proven U-Boot used implicitly.
2. **Expected, and judged safe:** P2's loader changes (described above),
   which only alter the cases in which the proven SPL would have started a
   damaged or foreign image or stopped; P14, which only alters what the
   reader does after an uncorrectable page; the ECC/BBT properties of P1;
   and the U-Boot proper option changes of `ctnand.config`.
3. **Risk to watch: SRAM stack margin.** The `board_init_f` stack bound
   keeps 784 B of margin, down from 2332 B. The demand is unchanged, so this
   is low risk, but any further SPL growth eats directly into the margin.
   M2 and `tests/check-static.py` fail below 512 B.
4. **Not covered here (needs hardware or the format test):**
   - the BROM reading the new boot0 pages (`tests/equivalence/format`);
   - P2's fallback paths on real flash (bench T3/T10);
   - U-Boot proper's on-flash-BBT handling on the boards' aged blocks
     (P4).

## Files

| file | content |
|---|---|
| `run.sh` | the entry point (`Makefile`: shortcuts to it) |
| `proven/` | the proven U-Boot as source: its `.config` and its 3 changed files as a patch against U-Boot 2023.01 |
| `hwinit.py` | the checks and the report |
| `elfcmp.py` | ELF reader and relocation-normalised function/object comparison |
| `stackdepth.py` | static worst-case stack depth; the 512 B guard that `tests/check-static.py` shares |
| `expected.py` | every expected difference with origin and reason |
| `report/` | the recorded run (`run.sh --record`), `runs.log` |

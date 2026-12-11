<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
# On-flash page format: proven BSP stack vs new ctnand stack

This test checks, without hardware, whether the NAND pages written by the
new stack can be read wherever they must be: by the A20 boot ROM, the SPL,
U-Boot proper and Linux. The new stack is Linux 6.12 `sunxi_nand`, U-Boot
2023.01 with the ctnand base series (`patches/series`), and
`sunxi-spl-image-builder`. The proven stack is the Allwinner BSP driver,
which wrote the chain that boots boards #2 to #4. Byte equality with the
BSP format is reported for information only. An item passes when the new
stack works on its own terms.

```
./run.sh            # build the model, run everything (also: make)
./run.sh --record   # and keep the result in results/
./run.sh --help
```

Each item prints `PASS`, `DIFFERENT-BUT-FUNCTIONAL`, `FAIL`, `INFO` or
`SKIP`. The table goes to `summary.md` and the evidence to `details.txt` in
`tests/work/equivalence-format/results/`; `results/` here is the recorded
run. The exit status is 1 if any item is `FAIL`, and 77 if the host cannot
run the test. A run takes about 5 s.

Inputs, all read-only: the U-Boot 2023.01 tarball, the Linux v6.12 and BSP
driver sources and the ctnand overlay from `dl/` (`./fetch.sh`, pinned in
`inputs.lock`), `patches/`, and the build in `out/ctnand/` (`./build.sh
ctnand`). The SPL binary that ran on the boards is optional and not public:
see [../README.md](../README.md). Host: x86-64 Linux, gcc with the zlib
headers, python3, dtc, patch. Nothing touches a device.

## The model

**One NFC model, and the drivers' own code.** `csrc/nfcsim.c` models the
A10/A20 NAND controller at register level, together with the
H27UCG8T2ATR-BC behind it. Commands 00/30, 05/E0, 80/85/10 and 60/D0 work,
and programming can only clear bits. The model maps the register file and
SRAM at the real NFC address `0x01c03000` inside the test process.
Unmodified driver code therefore runs against it:

| Stack | Code that runs | How |
|---|---|---|
| SPL | `drivers/mtd/nand/raw/sunxi_nand_spl.c` as the series leaves it (with P14), whole file | compiled with stub headers (`csrc/shim_spl/`); copy selection and CRC checks of P2 re-implemented in `csrc/glue_spl.c`; each boot runs in a forked child, so the static `conf` starts fresh as at power-on. A second library holds the same file with P14 reverted, for the control `R2-ctl` |
| U-Boot proper | `sunxi_nand.c`: cmd_ctrl, read_buf, randomizer, `hw_ecc_read_chunk/page/subpage`, ECC set-up; `nand_base.c`: `nand_command_lp`, `nand_check_erased_*`, `nand_block_bad`, `nand_get_bits_per_cell` | copied verbatim by `tools/extract_c.py` (with `#line` back to the source) |
| Linux 6.12 | `sunxi_nand.c`: DMA and PIO page/chunk read and write, BBM randomization, OOB layout, `sunxi_nand_hw_ecc_ctrl_init`, DMA set-up; `nand_base.c`: `nand_block_bad`, `nand_bbm_get_next_page`, `nand_check_erased_*` | copied verbatim; `nand_*_op()` helpers re-implemented in `csrc/glue_linux.c` as plain NFC commands |
| BSP | `PHY_SimpleWrite[_1K]`, `PHY_SimpleRead_1K`, `PHY_SimpleErase` and everything under them in `nfc_w.c`, `nfc_r.c`, `nand_simple_*.c`, `nand_phy.c` | copied verbatim, with the BSP's own headers; register macros redirected to the model; the driver is 32-bit only, so every call runs on a stack below 4 GiB |
| Image builder | `tools/sunxi-spl-image-builder` with P13 | built from source as `tools/Makefile` does; F0.4 reproduces `out/ctnand/sunxi-spl-with-ecc.bin` byte for byte |

The ctnand v7 module's file writer (`ct_wfile()`) is re-implemented in
`py/sim.py`, as a loop of `PHY_SimpleErase`/`PHY_SimpleWrite[_1K]` calls
with `oobbuf = NULL`.

**Hardware rules of the model**, each from a source:
- **Randomizer.** A 15-bit LFSR (`lfsr_step()` = `sunxi_nfc_randomizer_step()`).
  Byte k of a transfer is XORed with `step(seed, 15 + 8k)` (`scramble()` of
  the builder). The OOB bytes of an ECC step continue at
  `step(seed, 8*1024 + 15)`. Linux states this in a comment, and F0.2
  recomputes Linux's `ecc1024`/`ecc512` seed tables from it.
- **BCH.** GF(2^14) with polynomial 0x5803, over 1 KiB of data plus 4 user
  bytes, with the bits of each byte reversed (image builder, `lib/bch.c`).
  Parity is ceil(14t/8) bytes, rounded up to even.
- **Layout.** Step i has its data at column i·1024 and its OOB at
  `SPARE_AREA + i·74`. With `NFC_SEQ` set (boot0), the OOB follows the data.
  An erased step (all 0xff, or all 0x00) sets `PAT_FOUND`.
- **One controller per stack.** Each stack has its own register file, as on
  the board, where only one driver uses the controller. The flash is shared.

**What the model checks about itself.** F0.1: the 5 seed tables are
identical. F0.2: the OOB scrambler rule above. F0.3: a BSP page written on
the model equals the independent image-builder implementation in data,
user bytes and parity. F0.4: the builder build and its arguments are the
ones the ctnand build uses. F0.5: Linux's DMA page command and its PIO
chunk path program the same bytes.

## Results

Classes follow the PASS criteria: (1) BROM acceptance, (2) the SPL reads
Linux-written U-Boot, (3) U-Boot reads Linux-written UBI and FIT pages,
(4) bad-block markers, (5) margin at the ECC limit. "BSP byte-equal" is
for information only.

| ID | Item | Must match? | Result | BSP byte-equal | Evidence |
|---|---|---|---|---|---|
| F0.1–5 | model cross-checks (see above) | yes | PASS | – | seed tables, OOB scrambler rule, builder vs model, F0.4 byte-identical build output, DMA = PIO |
| A | normal page, BSP `PHY_SimpleWrite` vs Linux (40/1024, scrambling); blocks 4, 6, 12, 188 × pages 0, 1, 127, 128, 255 | no | DIFFERENT-BUT-FUNCTIONAL | no | Equal: seed (`random_seed[page % 128]` on both sides, 256 pages per block), ECC mode 4 = 40 bit/1 KiB (BSP chip table, `nand_id.c:266`, vs overlay), non-syndrome layout, the whole data area, user bytes 2–3 of step 0, steps 1–7. Different in 3 places only. OOB[0:2]: Linux pre-XORs the BBM so raw = ff ff; the BSP has scrambled ff there. Step-0 parity follows from that. OOB 592–639: Linux writes scrambled ff, the BSP leaves it unprogrammed |
| B1 | (2) SPL loads Linux-written u-boot.img, copy A (block 4) and copy B (block 6) | yes | **PASS** | no | 98 pages, DMA and PIO writer; autodetect finds 40 bit with `random_seed[page % 128]`; header CRC and P2 data CRC OK; bytes = `u-boot.img` |
| B2 | control: SPL reads BSP `wfilen` pages | yes | PASS | – | proven on hardware; the model agrees |
| B3 | SPL on a full ctnand layout | yes | PASS | – | `nand_detect_config()` tries the 2K and 4K page sizes first. Those probes read block 16 page 0 (FIT data) and block 8 page 0 (erased) and are not misled |
| C1 | (3) U-Boot `sunxi_nand` reads Linux pages: random, UBI EC/VID headers, all-ff and all-00 data | yes | **PASS** | no | 20 pages, 0 ECC errors; OOB bytes 0–3 read ff ff ff ff |
| C2 | erased page; Linux BBT page (block 4095) | yes | PASS | – | erased → ff, no error; BBT page intact; `bbt_*_no_oob_descr` and patterns identical in both `nand_bbt.c`; both drivers force `NAND_BBT_NO_OOB` |
| C3 | control: U-Boot reads BSP pages | yes | PASS | – | data fine; BBM bytes read non-ff (see E2) |
| C4 | U-Boot partial-page reads (`ecc.read_subpage`) | yes | PASS | – | 64-byte UBI headers, 40-byte FIT header, mid-page and last step; an uncorrectable step is reported only for reads that cover it |
| D1 | boot0 parameters, builder (ctnand args) vs BSP `NFC_Write_1K` | yes | PASS | – | seed 0x4a80 vs 0x4a80; BCH 64/1024 vs ECC mode 8; 1 KiB per page vs `SECTOR_NUM` 1; sequential layout vs `NFC_SEQ` |
| D2 | (1) boot0 raw bytes, builder output written raw vs BSP `_write_signle_page_1K`, proven SPL, 4 copies | no | DIFFERENT-BUT-FUNCTIONAL | partly | Both write pages 0–23 of each block, and pages 24–255 stay erased in both. Bytes 0–1139 of every page (data, 4 user bytes ff, 112 parity) and raw OOB[0:2] = ff ff are identical. Only the filler differs (columns 1140–8191 and 8194–8831): the builder writes pseudo-random bytes there, the BSP leaves them unprogrammed |
| D3 | (1) BROM-format read-back and eGON checksum, both writers, and `out/ctnand/sunxi-spl-with-ecc.bin` | yes | **PASS** | – | The BSP boot0 reader and a BROM-configuration read (R5) return the SPL. The eGON.BT0 checksum is valid |
| D4 | July builder output (urandom filler) vs today (P13 filler) | no | PASS | – | only the filler differs |
| D5 | no all-ff 1 KiB chunk in the SPL | yes | PASS | – | the builder leaves all-ff chunks erased where the BSP programs them; neither SPL has one. Both end in 0x00 padding, so the "last page erased" premise does not hold |
| E1 | (4) Linux-written and builder pages never read as bad | yes | **PASS** | – | U-Boot `nand_block_bad` (raw OOB byte 0, last page, `nand_hynix.c`) and Linux (`read_oob` with ECC, `NAND_BBM_LASTPAGE`): good for a full Linux block, the 98-page U-Boot, the builder's boot0 and an erased block |
| E2 | old format: BSP blocks | no | INFO | – | A BSP block whose last page is written reads bad to both, because the BBM byte holds scrambled ff (raw 32 43). This is the ct3 `nand_block_checkbad` problem. It cannot happen with pages the new stack writes |
| E3 | (4) factory markers, U-Boot raw scan vs Linux ECC scan | yes | DIFFERENT-BUT-FUNCTIONAL | – | U-Boot finds all 3 variants. Linux misses a lone 0x00 marker byte on an otherwise erased last page: ECC fails, and `nand_check_erased_ecc_chunk()` counts 8 bitflips (≤ 40) and returns ff. With the on-flash BBT (P1, overlay) and P4, U-Boot uses only Linux's table, so the two always agree |
| E4 | SPL with copy A erased or all 0x00 | yes | PASS | – | P2 falls back to copy B |
| R1 | (5) SPL, 40 flips in every step of copy A | yes | PASS | – | copy A loads |
| **R2** | (5) SPL, one uncorrectable step in copy A | yes | **PASS** | – | copy B boots for page k = 0, 1, 5, 50 and 97 of copy A (with P14). See finding 1 |
| R2-ctl | control: the same scenarios without P14 | n/a | INFO | – | the bug shows: for k = 0, 1 and 5 the SPL divides by zero (a hang on the board), for k = 50 and 97 neither copy loads. If it did not show, this row would be `FAIL` |
| R3 | (5) U-Boot at 40/41/48/60 flips | yes | PASS | – | 12 of 12 corrected at 40; every case above 40 reported as `-EBADMSG`; 0 silent miscorrections |
| R4 | (5) Linux at 40/41 flips; erased page with flips, read by U-Boot | yes | PASS | – | corrected at 40, reported at 41; an erased page with ≤ 40 flips reads as ff, which UBI depends on |
| R5 | (1)(5) boot0 at the BROM read set-up (BCH 64, seed 0x4a80, `NFC_SEQ`) | yes | PASS | – | 24 of 24 pages at 0 and 64 flips; every case above 64 reported, 0 silent. The BSP reader re-reads without the randomizer once 60 or more bits are corrected, so it reports pages with ≥ 60 flips as failed; the ECC engine itself corrects up to 64 |

Recorded run (with the proven SPL): 28 rows, 23 PASS, 3
DIFFERENT-BUT-FUNCTIONAL, 2 INFO, 0 FAIL. Without the proven SPL the boot0
items D2, D3, D5, E and R5 use the SPL of this build, and D4 is `SKIP`.
Before P14 was in the series, R2 was the one `FAIL`.

## Findings

1. **The SPL reader broke the fallback to copy B after an uncorrectable
   page in copy A (R2); fixed by P14.** `nand_read_buffer()` in
   `sunxi_nand_spl.c` reacts to a page it cannot correct by assuming a
   shorter seed period: it sets `conf->nseeds = page % nseeds` and reads the
   page again. Without P14, if that read fails as well, the shortened value
   stays in the static `conf`. When the SPL then reads copy B, it uses wrong
   seeds, and as soon as `page % nseeds` is 0 it computes `page % 0`. The
   model reports SIGFPE. The A20 SPL is built with the private libgcc, so on
   the board `__aeabi_idivmod` calls `__div0()`, which calls `hang()`. If
   the failing page's index is a multiple of the current period (for
   example the header page), the SPL already hangs while reading copy A.
   - This was the one result here that could stop a board from booting:
     copy A with a single page beyond 40 bitflips. That can come from wear,
     read disturb or an interrupted update. P2 was written for exactly this
     case.
   - Copies that are erased or have a bad CRC fell back correctly even
     without the fix (E4).
   - The same code is in U-Boot mainline (checked at v2025.04).
   - P14 (`patches/0002-mtd-rawnand-sunxi_spl-fix-the-seed-period-…`)
     restores the period when the re-read fails and never retries with a
     period of 0. With it, copy B boots in every scenario (R2); `R2-ctl`
     keeps the reproducer alive by running the same scenarios without it.
     The fix has run on this model only, not on a board.
2. **Normal pages (A, B, C).** Linux's format is not the BSP's byte for
   byte. The data area, seeds, ECC and layout are identical. The OOB
   differs in 3 places:
   - Linux stores the BBM bytes so that the raw OOB holds ff ff;
   - so step 0 carries different parity;
   - Linux writes the spare OOB tail.

   The SPL and U-Boot read Linux pages correctly (criteria 2 and 3). The
   normal-page path uses no software ECC: every writer and reader uses the
   controller's BCH, with the same mode, seed table and column layout, and
   Linux and U-Boot apply the same BBM XOR. So this result does not rest on
   the model's BCH being bit-exact.
3. **Boot0 (D).** In every byte the boot ROM reads (columns 0–1139 of pages
   0–23, plus OOB[0:2]), the builder image is identical to the proven
   BSP-written boot0. It differs only in filler that the BSP leaves
   unprogrammed. Both write pages 0–23 of blocks 0–3; neither writes every
   page of the block. So the boot ROM sees the same bytes it has already
   booted. The model cannot prove one thing: that the builder's software
   BCH-64 equals the controller's. Every other comparison uses the same
   hardware engine on both sides. A read-only bench check settles it:
   `nand read.raw` of page 0 of block 0 on a board with the BSP-written SPL
   must equal bytes 0–1139 of page 0 of the image that
   `sunxi-spl-image-builder` makes from the same SPL. D2 predicts this
   exactly. Upstream, the NextThing CHIP (R8, an A13 derivative, with
   the same controller) boots from builder images.
4. **Bad blocks (E).**
   - No page the new stack writes ever looks bad, to U-Boot or to Linux.
   - BSP-written blocks look bad to both (E2). A Linux BBT created on a
     chip that still holds BSP data would list them as factory-bad. Design
     02 §11 already erases before the first BBT scan.
   - Linux misses a factory-bad block marked only by a single 0x00 byte
     (E3). Design 02 §11 step 7 (re-mark the harvested list) covers this.
     Without that step, UBI would only find such a block at run time.
   - The SPL has no bad-block check; P2's copy B covers a bad block 4 (E4).

## Limits

- The controller's real behaviour where no source shows it is modelled.
  This includes the content of SRAM for an erased step, the column
  wrap-around past 8832 bytes, and the exact `PAT_FOUND` rule. None of the
  results depends on these, except E3's "lone marker" variant and the SPL
  probes in B3.
- The boot ROM is closed. "Accepts" means it receives the same bytes as from
  the proven BSP boot0, read with the configuration the BSP and the builder
  use for it.
- P2's copy selection is re-implemented (`load_copy()`); the NAND reads
  beneath it are the real SPL code.

## Files

| Path | Content |
|---|---|
| `run.sh` | the entry point: checks the host and the inputs, builds, runs |
| `Makefile` | the build: U-Boot 2023.01 + `patches/series` into the work directory, extraction, `libctnandsim.so` and `libctnandsim-nop14.so` |
| `csrc/nfcsim.[ch]` | the controller and chip model, ECC and scrambler |
| `csrc/glue_*.c`, `csrc/shim_*` | environment for the copied driver code; harness API |
| `tools/extract_c.py` | copies functions, tables and `#define`s out of the sources |
| `py/sources.py` | reads every table and parameter from the sources and build outputs |
| `py/sim.py`, `py/run_tests.py` | ctypes front end; the comparisons |
| `results/` | the recorded run (`run.sh --record`) |

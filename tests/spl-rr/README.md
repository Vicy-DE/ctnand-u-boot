<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
# tests/spl-rr: the SPL with the chip at a read-retry level, and without a dead end

The H27UCG8T2ATR-BC keeps its eight read-retry registers through every warm
reset (watchdog, reset pin, RESET FFh). On the bench board a warm reset
that left the chip at level 1 stopped the boot in the SPL: the boot ROM
loaded the SPL, the SPL read neither U-Boot copy ("bad (-74)") and hung at
"Please RESET the board". This test runs the SPL code that answers both
halves of that, without hardware:

- **P17** (ctnand-readretry, applied after P6): at NAND init the SPL reads
  the chip's OTP table, writes level 0 and reads one page, before it reads
  U-Boot; a page that ECC cannot correct is read again at levels 1-7.
- **P18** (`patches/0014`, `0015`): when no copy loads, the SPL resets the
  NAND and tries every copy once more; then it resets the board by the
  watchdog, counting each reset in the AXP209 data buffer (register 0x04,
  magic 0xbc in 0x05: the P9 boot counter), at most 3 times; then it enters
  the boot ROM's FEL mode.

```
tests/spl-rr/run.sh        # build both programs, run them (about 5 s)
tests/spl-rr/run.sh -v     # and print the SPL's console of every run
```

Exit status 0 passed, 1 failed, 77 skipped. `tests/run-all.sh` runs it as
`spl-rr`. Needs `./fetch.sh` and `./build.sh ctnand-rr-bc` (its `.config` is
the configuration of the test); host: x86-64 Linux, gcc, zlib headers,
python3, patch.

## What runs

| Code | How |
|---|---|
| `drivers/mtd/nand/raw/sunxi_nand_spl.c` with P14, P18 and P17, which includes `sunxi_nand_spl_hynix_rr.c`; `hynix_rr.c` | compiled unchanged from U-Boot 2023.01 + `patches/series` + P6 + P17, against the shim in `csrc/shim/` and U-Boot's own `include/linux/kconfig.h` with the `.config` of `out/ctnand-rr-bc` as `autoconf.h` (`CONFIG_SPL_BUILD` set) |
| `spl_nand_get_uboot_raw_page()`, `spl_nand_load_copy()` (P2), `spl_nand_load_image()` (P2, P18) of `common/spl/spl_nand.c`; `spl_nand_load_failed()` (P18) of `arch/arm/mach-sunxi/board.c` | copied verbatim by `tests/equivalence/format/tools/extract_c.py`, with `#line` back to the source |
| the legacy-image part of `spl_nand_load_element()` (header, header CRC, one read of header and data whose result is ignored, as `spl_load_legacy_img()` does), `pmic_bus_read/write` (an AXP209 data buffer with faults), `reset_cpu()`, `return_to_fel()` | re-implemented in `csrc/test_spl_rr.c`: upstream code that the patches do not change, and the platform |
| the NAND controller and the chip | `tests/equivalence/format/csrc/nfcsim.c`: the register-level controller model with BCH and the randomizer, and its read-retry model of the chip (below) |

The U-Boot copies are written in the format Linux writes (BCH 40 bit/1 KiB,
`random_seed[page % 128]`), as item A of the format test describes.

**The chip model** (`nfcsim.h`, `struct emu_rr`; off in the format test):
eight parameter registers written by "36h, address, data, 16h" frames, not
changed by RESET or by any reset of the test; the OTP page after the frame
FFh=40h CCh=4Dh and 17h 04h 19h; each array read applies the registers, and
a page decodes only if they hold row L of the table (the bench board's
table) and L is in the page's level mask, by default level 0 only: the
strictest reading of "the SPL could not read at level 1". Also: a chip
caught in the middle of an operation that takes nothing until FFh, and a
transient fault that corrupts every read until the second NAND init. Every
command is checked against this protocol; a program or erase opcode, or a
frame or OTP step out of order, is a violation.

**Each SPL run is a forked child**: fresh statics, as after the boot ROM
loaded the SPL. The chip's registers and the AXP209 are in shared memory and
survive the run, as they survive a reset of the SoC. The boot ROM is not
modelled.

**Two programs.** `test_spl_rr` is the SPL as built. `test_spl_rr-norr` is the
same driver compiled with `CONFIG_SPL_NAND_HYNIX_H27UCG8T2ATR_READ_RETRY`
off: the control, which must show the board's failure.

## Scenarios and result

| Scenario | `test_spl_rr` (P17, P18) | control (P18 only) |
|---|---|---|
| chip left at level 0 | U-Boot from copy A | the same |
| chip left at level 1, 2, ..., 7 | "SPL: NAND read-retry level 0", U-Boot from copy A, chip at level 0 afterwards, one OTP read, PMIC untouched: **every level** | neither copy, "NAND reset, trying again", "reset 1 of 3"; the chip stays at its level (the board's failure, now a counted reset) |
| level 2 and the chip stuck until FFh | copy A | reset |
| page 5 of copy A decodes only at level 3, only at level 7, at no level | copy A ("page 1029 read at retry level 3", "... 7"); at no level copy B; level 0 restored each time | copy B |
| every read fails until the second NAND init | "NAND reset, trying again", copy A, PMIC untouched | the same |
| no copy loads at any level | runs 1-3: second attempt, then "reset N of 3", count N with magic 0xbc; runs 4 and 5: "entering FEL" at 0xffff0020, count stays 3; after the counter is cleared (as Linux does after a boot) and the copies repaired: copy A | the same |
| PMIC: no magic and a garbage count; count 2; count 3; count ff; read fails; writes ignored | reset (count 1); reset (count 3); FEL; FEL; FEL; FEL: never a reset that was not counted and read back | the same |
| another chip ID (Samsung) | copy A; no OTP read, no frame, no message | the same |
| invalid OTP table (every copy fails its inverse check), level 0 and 3 | "SPL: NAND read-retry off (-74)", per NAND init 5 OTP reads, each left again, no level written; the OTP entry leaves CCh = 4Dh as P6 does (SPEC §8 of ctnand-readretry). In this model, which reads only at an exact row, no copy then loads, and P18 resets: its worst case | — |

Recorded run (gcc 15.2): `test_spl_rr` 175 checks, 0 failed; the control
108 checks, 0 failed. Every run also checks that the chip saw no protocol
violation and no program or erase opcode.

## Limits

- The controller model is the format test's; its assumptions are listed in
  `tests/equivalence/format/README.md`. Whether the real chip reads at
  `CCh = 4Dh` is not known (see the last row).
- The boot ROM, the watchdog reset itself and the FEL entry are not run:
  `reset_cpu()` and `return_to_fel()` only record what was called with
  which address. The FEL entry 0xffff0020 is the one the bench's brom-probe
  stub (`tests/bench/brom-probe/stub.S`) entered FEL with on this board.
- `pmic_bus_read/write` stand for the I2C transfers to the AXP209; the bench
  test T19 (`BENCH-TEST.md`) shows the real ones.

<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
# Equivalence tests: the ctnand U-Boot against the proven boot chain

Boards #2 to #4 boot from NAND with an older chain: an SPL and a U-Boot
built from U-Boot 2023.01 ("ct4"), written to the flash by the Allwinner
BSP NAND driver. The ctnand U-Boot of this repository has not run on a
board yet. These two tests compare it with that proven chain, without
hardware:

| Test | Question | Method |
|---|---|---|
| [`format/`](format/README.md) | Can the boot ROM, the SPL, U-Boot and Linux read the NAND pages that the new stack writes? | the drivers' own code (SPL, U-Boot, Linux 6.12, BSP, image builder) runs on one register-level model of the NAND controller |
| [`hwinit/`](hwinit/README.md) | Does the new SPL and U-Boot set up DRAM, clocks, PMIC, UART and pinmux as the proven one does? | configuration, device tree and machine code of both builds, function by function |

```
make equivalence               # from the repository root: fetch, build ctnand, run both
tests/equivalence/run.sh       # both, with existing dl/ and out/ctnand
tests/equivalence/format/run.sh
tests/equivalence/hwinit/run.sh
```

Each `run.sh` has `--help`. `tests/run-all.sh` (`make test`) runs both as
`equiv-format` and `equiv-hwinit`. A run takes about 5 s (format) and about
2 minutes (hwinit: it builds four U-Boot trees; a second run reuses them).
Exit status: 0 passed, 1 failed, 77 skipped because the host cannot run the
test (the reason is printed).

Results go to the work directories (`tests/work/equivalence-format/results`,
`build/equivalence-hwinit/report`). The copies in git, `format/results/` and
`hwinit/report/`, are the author's last run with the proven binaries; only
`run.sh --record` writes them.

## What a fresh clone can reproduce

Everything the tests read is public and pinned, except the binaries that
ran on the boards.

| Input | Source | Public |
|---|---|---|
| U-Boot 2023.01, the ctnand patches, `out/ctnand` | this repository, `inputs.lock` | yes |
| Linux v6.12 NAND driver sources (7 files) | kernel.org tag, pinned by sha256 in `inputs.lock` | yes |
| Allwinner BSP NAND driver (12 files) | [sunxi-nand-bsp-port](https://github.com/Vicy-DE/sunxi-nand-bsp-port) at a pinned commit, sha256 in `inputs.lock` | yes |
| the proven U-Boot as source: `hwinit/proven/ct4.config` and `hwinit/proven/ct4-sources.patch` (3 files changed against 2023.01) | this repository | yes |
| the proven binaries: the build tree with the ELFs of 2026-07, the `u-boot-cubietruck-nand_2023.01-ct4.1` package, `uboot-proper-ct4.img`, `spl-hwinit-nand-2023.bin`, and a boot0 image made from that SPL | the author's archive | **no** |

Without the archive:

- **hwinit** rebuilds the proven U-Boot from the pristine release, the ct4
  configuration and the three changed sources, and compares the ctnand
  build with that rebuild. Items P1 ("these are the files that ran") and P2
  ("the rebuild has the code of the files that ran") are SKIP. Every other
  item runs. With the compiler of the recorded run (gcc 15.2) the rebuild
  is the proven code, symbol for symbol; that is what P2 showed there, and
  it is recorded in `hwinit/report/`. Another compiler gives other machine
  code on both sides, and the comparison between them is still valid.
- **format** needs the proven SPL only as a payload: the boot0 items write
  one 24 KiB SPL image with both writers and compare the pages. They use
  the SPL of this build instead, and say so in the result table. Item D4,
  which compares against a boot0 image made in July 2026, is SKIP.

With the archive, set `PROVEN_DIR` to its directory (it holds
`u-boot-2023.01/`, `armbian/` and `scratch/uboot-split/`), or name the files
one by one (`hwinit/run.sh --help`, `format/run.sh --help`). Then hwinit
first checks that `proven/ct4.config` and `proven/ct4-sources.patch` are
exactly the configuration and the changed sources of the archived tree, so
the public rebuild is tied to the binaries that ran.

## Host requirements

Beside those of the build: `gcc` for the host with the zlib headers
(`zlib1g-dev`), `dtc`, `patch`, and the binutils of the ARM cross compiler.
The format test runs on x86-64 Linux only: its model maps the controller's
registers at their real address and runs the 32-bit BSP code on a stack
below 4 GiB. Neither test touches a device or needs root.

# ctnand U-Boot: NAND boot for the Cubietruck

A patch series for U-Boot 2023.01, with its build and test tooling, that
lets a Cubietruck (Allwinner A20) boot Debian 13 from its on-board 8 GiB MLC
NAND (SK Hynix H27UCG8T2ATR).

- The SPL loads U-Boot from one of two copies on the raw NAND and checks the
  data CRC of each.
- U-Boot attaches UBI **read-only**, mounts the root UBIFS and boots Debian's
  own `/boot/extlinux/extlinux.conf`: unmodified Debian kernel, initrd and DTB.
- If the filesystem cannot be used, U-Boot boots one of two raw,
  hash-checked FIT slots, and after that removable media or the network.
- U-Boot never writes to the NAND.

This is the bootloader part of
[cubietruck-nand](https://github.com/Vicy-DE/cubietruck-nand). The design is
[designs/03-uboot-design.md](https://github.com/Vicy-DE/cubietruck-nand/blob/main/designs/03-uboot-design.md)
in that repository. The flash layout and the device-tree overlay come from
[ctnand-dt](https://github.com/Vicy-DE/ctnand-dt), the read-retry patch (P6)
from [ctnand-readretry](https://github.com/Vicy-DE/ctnand-readretry).

**Status:** everything is built and tested off-hardware: in the U-Boot
sandbox, in QEMU, and by comparison with the U-Boot that boots these boards
today ([tests/equivalence](tests/equivalence/README.md)). **Nothing has run
on a board yet.** What only hardware
can show is listed under [Hardware-only](#hardware-only); the plan for it is
[BENCH-TEST.md](BENCH-TEST.md).

## Quick start

```
make fetch     # pinned inputs into dl/ (about 75 MB, sha256-checked)
make build     # the four board variants into out/<variant>/ (about 1 min)
make test      # all variants + every off-hardware test (about 4 min)
```

`make equivalence` runs only the two comparisons with the proven boot chain,
and `make rig` builds the QEMU rig that one of the tests needs (see
[Tests](#tests)).

or directly `./fetch.sh`, `./build.sh`, `tests/run-all.sh`; each has `--help`.

Host requirements (package names of Debian and Ubuntu): `build-essential`,
`gcc-arm-linux-gnueabihf`, `bison`, `flex`, `libssl-dev`, `python3`, `git`,
`curl`, `bzip2`, `perl`; for the tests also `device-tree-compiler`, `cpio`,
`patch` and `zlib1g-dev`, and optionally `qemu-system-arm` (with `fakeroot`,
`xz-utils` and `dpkg` for `make rig`). This list is what the build host
of this work had; it was not checked on a minimal system. The tests run Debian's amd64
`mkfs.ubifs`, so they need an x86-64 host (or `MKFS_UBIFS`/`UBINIZE` pointing
to mtd-utils 2.x with zstd). Nothing needs root, and nothing touches a
device.

## Repository layout

| Path | Content |
|---|---|
| `patches/` | The patch stacks, git format, each directory with a `series` file |
| `configs/` | Config fragments merged onto `Cubietruck_defconfig` (or `sandbox_defconfig`) |
| `inputs.lock`, `fetch.sh` | Pinned external inputs and their download |
| `build.sh` | Reproducible build of all variants |
| `tests/` | Off-hardware tests; `tests/run-all.sh` runs all of them |
| `tests/equivalence/` | The two comparisons with the proven boot chain: on-flash page format, hardware init |
| `BENCH-TEST.md` | Hardware test plan |
| `dl/`, `build/`, `out/`, `tests/work/` | Generated; not in git; delete freely |

## Patches

All patches apply to the pristine U-Boot v2023.01 release. The IDs are those
of the design document and of `BENCH-TEST.md`.

Base series (`patches/series`), in every variant:

| ID | Patch | What it does | Origin | Tested off-hardware |
|---|---|---|---|---|
| P1 | `0001-ARM-dts-sun7i-cubietruck-enable-NAND-for-U-Boot` | NAND controller on, ECC 40 bit/1024 B as in Linux, `nand-on-flash-bbt` | new | static (DTB checked) |
| P14 | `0002-mtd-rawnand-sunxi_spl-fix-the-seed-period-after-a-re` | SPL NAND reader: an uncorrectable page no longer leaves a wrong randomizer seed period behind, which made the second U-Boot copy unreadable or hung the SPL | new; the bug is also in mainline | `equivalence/format` R2 (the reader's code on a controller model); **hardware** |
| P2 | `0003-spl-nand-check-the-data-CRC-of-each-U-Boot-copy` | SPL checks the data CRC of each U-Boot copy and falls back to the second | new | build and size; its logic re-implemented in `equivalence/format`; **hardware** |
| P3 | `0004-sunxi-add-a-NAND-boot-environment-for-the-Cubietruck` | `board/sunxi/ctnand.env`: the boot flow below | new | sandbox |
| P4 | `0005-mtd-rawnand-add-a-read-only-mode-for-the-on-flash-BB` | `CONFIG_NAND_BBT_READONLY`: never create or write the bad-block table | new | sandbox (4 scenarios, writes trapped) |
| P8 | `0006-fs-ubifs-add-zstd-decompression` | UBIFS zstd nodes | backport, v2024.10 | sandbox (images from Debian's `mkfs.ubifs` and from Linux) |
| P10 | `0007-boot-pxe-optionally-skip-labels-with-an-unusable-DTB` | `CONFIG_PXE_STRICT_FDT`: a label whose DTB or overlay fails is skipped | new | sandbox |
| P11 | `0008-fs-ubifs-fix-a-double-free-on-unmount` | `ubifsumount` after any file access freed the volume twice | backport, v2024.10 | sandbox (crashed without it) |
| P11 | `0009-fs-ubifs-put-the-inodes-that-the-U-Boot-wrappers-get` | inode leaks on lookup and mount | backport, v2024.10 | sandbox |
| P12 | `0010-boot-pxe-honour-the-prompt-keyword` | extlinux `prompt 0` was ignored | backport, v2023.04 | sandbox (`serial-noise`) |
| P13 | `0011-tools-sunxi-spl-image-builder-make-the-boot0-filler-` | host tool: deterministic filler with `SOURCE_DATE_EPOCH` | new | reproducibility test |

The table is in series order. P14 stands before P2 because P2's fallback
needs a reader that still works after a read error in the first copy; as a
fix of existing code it is also the patch to send upstream first.

Applied after the base series, depending on the variant:

| ID | Patch | What it does | Tested off-hardware |
|---|---|---|---|
| P6 | `P6-hynix-h27ucg8t2atr-read-retry.patch`, fetched from ctnand-readretry | Hynix read-retry in U-Boot proper | build only; **hardware** |
| P9 | `patches/bootcount/` (3 patches) | optional boot counter in the AXP209 data buffer and `altbootcmd`; fixes the `pmic_bus.h` header guard first | build; `altbootcmd` in the sandbox; **register behaviour on hardware** |
| P5 | `patches/spl-test/` (1 patch) | TEST ONLY: an SPL that loads U-Boot from NAND when started over FEL | build only; **hardware** |
| T1 | `patches/sandbox/` (5 patches) | TEST ONLY: three sandbox fixes, a NAND emulator with the chip's geometry, and a boot report | it is the test vehicle |

The gaps in the IDs: P5, P6 and P9 are the stacks above, and P7 (an SLC
mode) was dropped by the design. An older boot chain for this board patched
`nand_block_checkbad()` to ignore bad-block markers; P4 replaces that, and
`check-static.py` verifies that no patch touches the function.

The backports name their upstream commits. `tests/check-patches.sh` runs
U-Boot's `checkpatch.pl` (strict, U-Boot rules) on all 20 patches: no errors,
no checks, and six warnings that the script lists with their reasons. The
patches carry no `Signed-off-by`; add yours before sending one upstream.

## Boot flow

`board/sunxi/ctnand.env` (P3) is the whole default environment logic.
`bootcmd` is `run ctnand_bootcmd`, which is
`run ctnand_fs; run ctnand_slots; run ctnand_rescue`. A step returns only
when it could not boot.

1. **`ctnand_fs`**: a FEL script if one was supplied, then `ubi part rootfs`
   (read-only attach), `ubifsmount ubi0:rootfs` and
   `/boot/extlinux/extlinux.conf` through `sysboot`. `sysboot` tries every
   other label when the default label fails.
2. **`ctnand_slots`**: `bootargs` is cleared (the FIT's DTB has them). For
   `boot-a`, then `boot-b`: read the first page, take `totalsize` from the
   FDT header, read the FIT with bad-block skipping, `bootm`, which checks
   the sha256 of every image.
3. **`ctnand_rescue`**: SD card, SATA, USB, PXE, DHCP (`distro_bootcmd`).

After that U-Boot stops at the prompt and resets the board after 120 s.

Before it, the SPL (P2, P14): U-Boot copy A in block 4; on a read error, a
bad header or a bad data CRC, copy B in block 6.

| Failure | Result | Scenario that shows it |
|---|---|---|
| U-Boot copy A erased, without a valid header, or with a page that ECC cannot correct | copy B (SPL) | equivalence/format `E4`, `R2` (the SPL reader on a controller model; not on hardware) |
| kernel, initrd or DTB of the default label unreadable or missing | next label (`l1`) | sandbox `kernel-l0-unreadable`, `initrd-l0-unreadable`, `dtb-l0-missing` |
| overlay missing (all labels), or all kernels unreadable | slot A | `overlay-missing`, `both-kernels-unreadable` |
| `extlinux.conf` missing | slot A | `extlinux-missing` |
| UBIFS superblock, master nodes or index root unreadable | slot A | `ubifs-*-unreadable` |
| UBI volume table unreadable, or rootfs erased | slot A | `ubi-vtbl-unreadable`, `rootfs-erased` |
| power cut on an upper page: the paired lower page is damaged, its good copy is only in mlcguard's pool | slot A | linux-ubifs `cut-u*` |
| power cut on a lower page, or reset without unmount | `l0` (journal replayed in RAM) | linux-ubifs `cut-l*`, `upgrade-unclean` |
| slot A: hash mismatch, unreadable page, or erased | slot B | `slot-a-hash-mismatch`, `slot-a-unreadable`, `slot-a-erased` |
| bad block inside slot A | skipped, slot A boots | `rootfs-erased` (block 13 is bad there) |
| ECC bitflips at or above the threshold (30 or more of 40) | data used, nothing written | `bitflips-fs-and-slot`, `bitflips-slot` |
| nothing bootable | rescue media, prompt, reset after 120 s | `nothing-bootable` (the reset: config check only) |
| serial noise during the boot | no effect, no menu prompt | `serial-noise` |
| boot limit reached (P9) | slots first, see below | `altbootcmd-*` |

**With the boot counter (variant `ctnand-bc`, P9):** after 3 starts without
a completed boot, `altbootcmd` runs instead of `bootcmd`: the FIT slots, then
`extlinux-prev.conf`, then `extlinux.conf`, then the rescue media. The slots
come first because they do not depend on UBI or UBIFS, which also covers a
U-Boot that crashes or hangs in filesystem code. Both extlinux files are
tried on one UBI attach and one UBIFS mount.

### Cost of each path

The emulator counts NAND page reads, and `tests/sandbox/run.py` prints them
per scenario. With 40 of 3904 blocks in use: UBI attach about 3 900 (two
headers per block, so it grows to about 7 800 on a full partition), UBIFS
mount about 1 000, a 20 MiB initrd about 4 000.

| Path | Page reads | UBI attaches |
|---|---|---|
| normal boot (`l0`) | 10 130 | 1 |
| default kernel unreadable, `l1` boots | 17 288 | 1 |
| filesystem unusable, slot A boots | 5 700 – 8 800 | 1 |
| slot A bad, slot B boots (no filesystem) | 5 700 – 7 500 | 1 |
| `altbootcmd`, slot A boots | 1 775 | 0 |
| `altbootcmd`, no slot, no `extlinux-prev.conf`, `l0` boots | 10 133 | 1 |

No path attaches or mounts twice. Two costs remain by design. There is no
UBI fastmap, because Debian's kernel does not maintain one, so every boot
scans all blocks. And `sysboot` loads the initrd before the kernel, so a
label with an unreadable kernel costs a full initrd read first; u-boot-menu's
rescue labels double that.

## Flash layout (`ctnand-mlc-1`)

Blocks are 2 MiB. The partitions come from `uboot-mtdparts.config`, which
ctnand-dt generates from its `layout.json`; `tests/check-static.py` compares
them with `layout.json` and with the numbers of the design.

| Blocks | Offset | U-Boot partition | Content |
|---|---|---|---|
| 0–3 | 0x0 | `spl` ro | SPL in BROM boot0 format (`sunxi-spl-with-ecc.bin`) |
| 4–7 | 0x800000 | `uboot` ro | `u-boot.img`, copy A in block 4, copy B in block 6 |
| 8–11 | 0x1000000 | `bootenv` ro | reserved |
| 12–35 | 0x1800000 | `boot-a` ro | FIT slot A |
| 36–59 | 0x4800000 | `boot-b` ro | FIT slot B |
| 60–187 | 0x7800000 | `rootfs-pool` ro | mlcguard's backup pool (Linux only) |
| 188–4091 | 0x17800000 | `rootfs` ro | UBI, volume `rootfs`, UBIFS |
| 4092–4095 | 0x1FF800000 | none | bad-block table, written only by Linux |

In Linux, blocks 60–4091 are one partition, `rootfs-raw`, and the
[mlcguard](https://github.com/Vicy-DE/cubietruck-nand) module presents blocks
188–4091 as `rootfs`. U-Boot has no mlcguard and attaches UBI on those blocks
directly. The `ro` flag is what makes the attach read-only.

## Variants and outputs

| Variant | Patches | Use |
|---|---|---|
| `ctnand` | base | production image without read-retry |
| `ctnand-rr` | base + P6 | production image with read-retry |
| `ctnand-bc` | base + P6 + P9 | optional boot counter |
| `ctnand-t3` | base + P6 + P5 | bench test T3 only; never written to flash |
| `sandbox` | base + T1 | host build for `tests/` |
| `pristine` | none | warning baseline for `tests/` |

`./build.sh` builds the first four, `./build.sh --all` all six,
`./build.sh --list` shows them.

| File in `out/<variant>/` | Use |
|---|---|
| `sunxi-spl-with-ecc.bin` | SPL in BROM NAND page format (24 pages of 8192 + 640 B) for blocks 0–3 |
| `u-boot.img` | U-Boot proper, legacy uImage with CRC, for blocks 4 and 6 |
| `u-boot-sunxi-with-spl.bin` | SPL + U-Boot for FEL (`sunxi-fel uboot`) or an SD card |
| `sunxi-spl.bin`, `u-boot-dtb.bin` | SPL alone (eGON header); U-Boot proper raw |
| `u-boot.dtb`, `u-boot-initial-env`, `.config`, `defconfig` | U-Boot's DTB, the default environment, the full config and `savedefconfig` |
| `MANIFEST` | version string, sha256 of every input and output, sizes |
| `build.log`, `warnings.txt` | build log; compiler and linker warnings |

Sizes with gcc 15.2:

| | Size | Limit | Free |
|---|---|---|---|
| SPL `u-boot-spl.bin` (`ctnand-bc`: 22 984 B, `ctnand-t3`: 22 888 B) | 22 976 B | 24 480 B (`SPL_MAX_SIZE`) | 1 504 B |
| `u-boot.img`, `ctnand` | 799 596 B | 2 088 960 B (one block minus one page) | 61 % |
| `u-boot.img`, `ctnand-rr` | 802 628 B | | |
| `u-boot.img`, `ctnand-bc` | 803 772 B | | |

`build.sh` and `tests/check-static.py` fail when a limit is exceeded. P2 and
P14 are the only patches in the SPL and cost 112 B and 72 B.

The SPL's size has a second limit, which no build step checks. Until DRAM
is up, its stack lies in the SRAM directly above its image, and a longer
image leaves less of it. `tests/check-static.py` computes the worst-case
stack of that phase from the SPL ELF (464 B) and fails when less than 512 B
would stay free; the margin is 784 B (776 B for `ctnand-bc`). If a later compiler eats the
SPL's reserve, two config switches give it back; they are measured but not
applied, because they change SPL code that only hardware can test:
`CONFIG_DYNAMIC_CRC_TABLE=y` (−924 B, the CRC table moves to BSS) and
`# CONFIG_SPL_USE_ARCH_MEMCPY is not set` (−672 B, slower copy).

`u-boot-sunxi-with-spl.bin` is assembled by `build.sh` (SPL, 0xff up to
`SPL_PAD_TO`, `u-boot.img`), which is what binman's node describes. When
pylibfdt is installed, binman builds the image too, and `build.sh` requires
both to be identical.

## Configuration (`configs/ctnand.config`)

Merge order: `Cubietruck_defconfig`, `ctnand.config`, the layout fragment,
the variant's fragment. `build.sh` then requires every fragment line to be in
the final `.config`, which catches a missing patch: Kconfig drops unknown
symbols silently.

- NAND: `NAND_SUNXI`, 8 KiB pages, 640 B OOB, 2 MiB blocks; SPL boot0
  format BCH 64/1024; U-Boot copies at 0x800000 and 0xC00000.
- SPL: `SPL_LEGACY_IMAGE_CRC_CHECK=y`. `SPL_RAW_IMAGE_SUPPORT` is off:
  with it, an erased copy A would be started as a raw image instead of
  failing over to copy B.
- Read-only: every partition `ro`, `NAND_BBT_READONLY=y`, `ENV_IS_NOWHERE`
  and no other `ENV_IS_IN_*`, no UBI fastmap, no `CMD_NAND_TORTURE` or
  `CMD_NAND_TRIMFFS`.
- Boot: `BOOTCOMMAND="run ctnand_bootcmd"`, `ENV_SOURCE_FILE="ctnand"`,
  `CMD_UBI`, `CMD_UBIFS`, `ZSTD`, `OF_LIBFDT_OVERLAY`, `FIT`,
  `SYS_BOOTM_LEN` 64 MiB, `PXE_STRICT_FDT`.
- Headless: `AUTOBOOT_KEYED` with the stop string `ctnand` and
  `BOOTDELAY=1`, so a stray byte on the UART does not stop the boot; Ctrl-C
  is ignored while `bootcmd` runs; `BOOT_RETRY_TIME=120` with
  `RESET_TO_RETRY` resets a board that sits at the prompt.
- Version: `LOCALVERSION=-ctnand-<id>`, where `<id>` is a hash of all
  inputs, so the banner names the exact build.

## Read-only guarantees

- Partitions are `ro`: no MTD-level write or erase. UBI attaches in
  `ro_mode`: pending erases, scrubbing and wear-levelling stay in RAM, and
  its write functions return `-EROFS`.
- Bad-block table (P4): never created, mirrored, refreshed or updated.
  Without a table (a board still in the vendor format) the RAM table starts
  empty and the OOB markers are not scanned.
- No stored environment, and no script of the default environment contains
  a write command (`check-static.py` searches for all of them).
- Still possible by hand at the prompt: `nand erase`, `nand write`,
  `nand scrub`, `nand markbad` on the whole chip, which ignore partition
  flags. Flashing is done from Linux.

In every sandbox and QEMU scenario the emulator refuses and reports any
program or erase. None occurred.

## Inputs and reproducibility

`inputs.lock` pins every external input by sha256: the U-Boot 2023.01
release tarball, P6 and the layout files at fixed commits of their
repositories, and, used only by the tests, three Debian packages and the
Linux v6.12 and Allwinner BSP NAND driver sources. `fetch.sh`
downloads them into `dl/`; `build.sh` checks the hashes again and uses no
network.

Any input can be replaced: `TARBALL`, `P6` and `LAYOUT` for the build
(`./build.sh --help` lists these and `OUT`, `WORK`, `CROSS_COMPILE`, `JOBS`,
`SOURCE_DATE_EPOCH`, `KEEP_BUILD`), and `LAYOUT_JSON`, `DTBO`, `VMLINUZ`,
`DTB`, `MKFS_UBIFS`, `UBINIZE`, `QEMU_RIG` for the tests (`tests/inputs.py`).
A `P6` path that does not exist builds without read-retry.

The hashes of all inputs go into `MANIFEST` and into the version string.
`SOURCE_DATE_EPOCH` defaults to 2026-12-10 00:00 UTC, P13 makes the SPL ECC
image deterministic, and the transient commits in the build tree use a
fixed identity and date. `tests/check-reproducible.sh` builds `ctnand` a
second time in another directory and requires identical outputs and an
identical `MANIFEST`. The compiler is recorded in `MANIFEST` but not pinned:
another compiler gives other bytes.

This holds for the four board variants. The `sandbox` test binary is not
reproducible across directories, because its link-time optimisation records
the build directory in the debug information, and `pristine` has no P13.

## Tests

`tests/run-all.sh` builds all variants and runs everything below. It takes
about 4 minutes on a 16-thread machine. A fresh clone gives the same result
after `make fetch`.

| Test | What | Result |
|---|---|---|
| build | six variants; every fragment line in `.config`; size limits | PASS |
| `check-reproducible.sh` | second build in another directory | PASS, 8 outputs identical |
| `check-patches.sh` | U-Boot's `checkpatch.pl` on every patch | PASS, 20 patches |
| `check-static.py` | partitions against `layout.json`, all `ro`, bad-block table blocks uncovered; config assertions; boot order and fallbacks of the default environment, no write command in it; U-Boot's DTB; image headers, CRCs and sizes; the SPL's SRAM stack margin (at least 512 B); every patch in a series, authorship, SPDX tags; `MANIFEST` hashes; license | PASS, 433 checks |
| `check-warnings.py` | every compiler warning also occurs in the unpatched tree with the same config; none in files the patches touch in the sandbox build | PASS, 0 new |
| `tests/sandbox/` | the U-Boot sandbox with the base series, running the unchanged default environment of the ARM build on an emulated NAND with the chip's ID and geometry (8 GiB sparse image). UBIFS from Debian's `mkfs.ubifs` 2.3.0 with zstd; a real Debian armmp zImage, the Cubietruck DTB and the ctnand overlay; FIT slots made with the tree's `mkimage` | PASS, 29 of 29 scenarios |
| `tests/linux-ubifs/` | QEMU: Debian's 6.12 kernel writes the root UBIFS through mlcguard on a simulated MLC NAND (3904 blocks): clean install, upgrade followed by a reset, and power cuts at 5 upper-page and 5 lower-page positions of the upgrade (the last upper-page position lies after its end). Each flash image is then booted by this U-Boot | PASS, 12 of 12 |
| `tests/equivalence/format/` | the drivers' own code (SPL reader with P14, U-Boot, Linux 6.12, the BSP driver, the image builder) on one register-level model of the NAND controller: can the boot ROM, the SPL, U-Boot and Linux read what the new stack writes; ECC limits; the SPL's fallback to copy B | PASS: 28 rows, 0 FAIL (3 differ from the BSP format without effect) |
| `tests/equivalence/hwinit/` | configuration, device tree and machine code of the SPL and U-Boot against the U-Boot that boots the boards today, function by function | PASS: no unexpected difference; DRAM, clock, PMIC, UART and pinmux code identical |

The emulator sits below the unmodified raw NAND core, so `nand_base`,
`nand_bbt` with P4, the `nand` command, mtdparts, UBI and UBIFS run as on the
board. Its results come from a fault list: uncorrectable pages, bitflip
counts, factory-bad blocks. The sandbox `bootm` prints the CRC of the kernel
and initrd it would start, so each scenario proves which images were booted
and that they are intact and belong together.

`tests/linux-ubifs` needs the ctnand QEMU rig: a `vmlinuz` and an
`initrd.img` with Debian's kernel modules plus `simmlc.ko` and `mlcguard.ko`.
`make rig` builds it from the public
[ctnand-qemu-rig](https://github.com/Vicy-DE/ctnand-qemu-rig) at a pinned
commit into `dl/ctnand-qemu-rig` (about 20 MB of further downloads; the
build itself takes under a minute); the modules are only ever loaded inside
QEMU. Without a rig (or
`QEMU_RIG` pointing to one) this one test is **skipped** and reported as
skipped; everything else runs from a fresh clone.

The two equivalence tests compare with the boot chain that is proven on the
boards. Its binaries are not public; what a fresh clone reproduces instead,
and what it skips, is in
[tests/equivalence/README.md](tests/equivalence/README.md).

### Hardware-only

Not covered by any test here:

- the sunxi NAND controller driver, its BCH engine and the scrambler; the
  emulator stores plain data, and only the DTB's ECC settings are checked;
- the SPL: loading by the BROM, the SPL NAND reader, the fallback of P2
  and P14 (bench tests T2, T3, T10); `tests/equivalence` runs the reader's
  code on a model of the controller and compares the hardware init with the
  proven SPL, which narrows this but does not replace the bench;
- FEL, DRAM and PMIC setup, and whether the AXP209 registers keep the boot
  counter across a reset (T7);
- read-retry (P6) on the chip (T7b, T17);
- timings of UBI attach and file loads (T5, T8); the page-read counts above
  are the off-hardware substitute;
- real power cuts, real page pairing and read disturb (T11);
- the `BOOT_RETRY` reset and keyed autoboot on the real UART, which are
  only checked as configuration.

## Requirements on the Linux side

This U-Boot relies on the following, which the installed system must provide.

- **`prompt 0`**: u-boot-menu with `U_BOOT_PROMPT=0`. With P12 that boots the
  default label without reading the console, but only when `prompt` comes
  after the `menu title` line, which is the order u-boot-menu writes. Check
  the generated `extlinux.conf`.
- **`U_BOOT_FDT`**: prefer `U_BOOT_FDT=sun7i-a20-cubietruck.dtb`. It writes
  an `fdt` line, and a missing `fdt` file fails the label even without P10.
  With `fdtdir`, P10 gives the same result. The overlay is expected at
  `/boot/dtbo/ctnand.dtbo` (`fdtoverlays`).
- **FIT slot format**: one FIT per slot, written raw from the start of
  `boot-a` or `boot-b`, with the data inside the FDT (no `mkimage -E`),
  because U-Boot takes the size from the FDT header. sha256 for kernel,
  ramdisk and FDT; U-Boot would also accept a FIT without hashes. Kernel
  load and entry address 0x42000000. At most 48 MiB minus bad blocks.
  `/chosen/bootargs` in the DTB, since U-Boot clears `bootargs`; a marker
  such as `ctnand.src=slot-a` there lets Linux see that it was started from
  a slot. Slot A must always hold a kernel and initramfs that can mount the
  root through mlcguard (finding 4). Reference: `tests/bench/make-fit.sh`.
- **Boot counter reset (P9, `ctnand-bc` only)**: once the boot is complete,
  write 0 to AXP209 register 0x04: `i2cset -f -y 0 0x34 0x04 0`. Otherwise
  the fourth start runs `altbootcmd`. Also needed: `extlinux-prev.conf` for
  the previous kernel, and `panic=10` so that a kernel that cannot mount its
  root resets and is counted.
- P6 writes chip registers only and returns the chip to the default read
  level before the kernel starts.

## Findings from this work

1. **UBIFS double free in 2023.01 (P11).** `ubifs_ls`, `ubifs_exists`,
   `ubifs_size` and `ubifs_read` close the volume and leave `c->ubi`
   dangling; `ubifsumount` frees it again. The distro `ubifs_boot` script
   unmounts exactly when no label could boot, so the fallback to the slots
   ran on a corrupted heap. The sandbox crashed there.
2. **`prompt 0` ignored in 2023.01 (P12).** Every `menu` line forces the
   interactive prompt. One stray byte on the UART stops the timeout, Ctrl-C
   aborts `sysboot`, and a digit plus Enter picks another label.
3. **`fdtdir` and overlay failures (P10).** A DTB that fails to load under
   `fdtdir` makes `sysboot` fall back to U-Boot's own DTB, and a failed
   overlay is only reported. The kernel would start without the NAND
   controller. Only `fdt` fails the label in stock 2023.01.
4. **Paired-page damage reaches U-Boot.** After a power cut on an upper
   page, U-Boot finds the damaged lower page in the journal and the mount
   fails. The board boots slot A until Linux has repaired the block through
   mlcguard. A read-only reader for mlcguard's log in U-Boot would avoid
   these slot boots.
5. **SPL raw images must be off for P2**, or an erased copy is started.
6. **Layout.** U-Boot sees `rootfs-pool` and `rootfs` instead of one
   `rootfs` partition from block 60, and has no partition over the
   bad-block table. This supersedes §4 and the `MTDPARTS_DEFAULT` of §3.3
   of the design.
7. **`altbootcmd` tries the slots first**, not `extlinux-prev.conf` as in
   the design, to cover a U-Boot that fails inside UBIFS code.
8. **The UBIFS boot target** is defined in `ctnand.env` instead of
   `sunxi-common.h`, so other sunxi boards are unaffected.
9. **An erased `rootfs`** makes UBI log one line per block (about 3 900,
   roughly 15 s at 115200 baud) before the attach fails. This only happens
   on a board without UBI.

10. **The SPL's NAND reader broke the fallback it is meant to serve
    (P14).** After a page that ECC cannot correct, `nand_read_buffer()`
    kept a shortened randomizer seed period, or one of 0. The second U-Boot
    copy was then read with wrong seeds, or the SPL hung in a division by
    zero. One worn page in copy A was enough. The code is the same in
    mainline U-Boot. Found by `tests/equivalence/format` (item R2).
11. **The SPL's stack sits above its image** until DRAM is up. P2 and P14
    cut the static margin from 2332 B to 784 B; `check-static.py` now fails
    below 512 B.

## Changing a patch

```
KEEP_BUILD=1 ./build.sh ctnand     # build/ctnand is a git tree, one commit per patch
cd build/ctnand                    # edit, then amend the commit or add one
git format-patch --zero-commit --no-signature --full-index -o <dir> <base>..HEAD
```

Copy the result over the files in `patches/`, update the `series` file and
run `tests/run-all.sh`. The first commit of the tree is the pristine tarball.

## License

GPL-2.0-or-later, like U-Boot; see [LICENSE](LICENSE). Files that the patches
add to U-Boot carry `SPDX-License-Identifier: GPL-2.0+`.

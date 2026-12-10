# ctnand U-Boot: NAND boot for the Cubietruck (U-Boot 2023.01 + patches)

SPL and U-Boot for a Cubietruck that boots Debian 13 from its MLC NAND
(Hynix H27UCG8T2ATR, 8 GiB). U-Boot loads Debian's `/boot` from the root
UBIFS through `extlinux.conf`. If that fails, it boots one of two raw FIT
slots. U-Boot never writes to the NAND.

Design: `../../designs/03-uboot-design.md` (revision 4). Linux side:
`../../designs/02b-mlc-design.md` §6 and §9. Flash layout: `../dt/layout.json`
(the single source of truth).

Status 2026-12-10: everything is built and tested off-hardware (sandbox
and QEMU). Nothing has been run on a board. The bench plan is in
`BENCH-TEST.md`.

```
./build.sh              # build the default variants into out/<variant>/ (~1 min each)
./build.sh --list       # variants and what they contain
tests/run-all.sh        # every off-hardware test (~8 min)
```

## Files

| Path | Content |
|---|---|
| `build.sh` | Build from the local tarball `../../uboot-2023.01.tar.bz2` (sha256-pinned) plus `patches/`, plus P6 if `../readretry/uboot/P6-*.patch` exists. Fetches nothing. |
| `patches/series` | Base series against pristine v2023.01, in order |
| `patches/P*.patch` | Base patches, git format, author Vicy-DE |
| `patches/optional/P9-*` | Optional boot counter |
| `patches/test/P5-*`, `T1-*` | Test-only patches: SPL forced to NAND (bench T3), and the sandbox NAND emulator |
| `configs/ctnand.config` | Main config fragment (merged onto `Cubietruck_defconfig`) |
| `configs/ctnand-bootcount.config`, `ctnand-t3-test.config`, `sandbox-ctnand.config` | Fragments of the other variants |
| `tests/` | Off-hardware tests (see "Tests") |
| `BENCH-TEST.md` | Bench plan: FEL/RAM tests without writes, then the destructive steps |
| `out/<variant>/` | Build results (generated) |
| `build/`, `tests/work/`, `tests/dl/` | Build trees, test images, Debian mtd-utils (all generated; delete freely) |

## Flash layout (layout `ctnand-mlc-1`)

Blocks are 2 MiB. The U-Boot partitions come from `../dt/generated/uboot-mtdparts.config`,
which `../dt/gen-layout.py` generates from `layout.json`. `tests/check-static.py`
checks them against `layout.json` and against 02b §9 independently.

| Blocks | Offset | U-Boot partition | Linux | Content |
|---|---|---|---|---|
| 0–3 | 0x0 | `spl` ro | `spl` | SPL, BROM boot0 format (`sunxi-spl-with-ecc.bin`) |
| 4–7 | 0x800000 | `uboot` ro | `uboot` | `u-boot.img`, copy A in block 4, copy B in block 6 |
| 8–11 | 0x1000000 | `bootenv` ro | `bootenv` | reserved |
| 12–35 | 0x1800000 | `boot-a` ro | `boot-a` | FIT slot A |
| 36–59 | 0x4800000 | `boot-b` ro | `boot-b` | FIT slot B |
| 60–187 | 0x7800000 | `rootfs-pool` ro | first 128 blocks of `rootfs-raw` | mlcguard backup pool |
| 188–4091 | 0x17800000, size 0x1E8000000 | `rootfs` ro | `rootfs` (exposed by mlcguard, 1:1) | UBI, volume `rootfs`, UBIFS |
| 4092–4095 | 0x1FF800000 | none | none | bad-block table, written only by Linux |

The `ro` flag on `rootfs` is what makes UBI attach read-only ("MTD device
is write-protected, attach in read-only mode"). U-Boot cannot read
mlcguard's pool. It attaches UBI directly on blocks 188–4091.

## Patches

| ID | File | What | Origin | Tested off-hardware |
|---|---|---|---|---|
| P1 | `P1-arm-dts-cubietruck-enable-nand.patch` | `sun7i-a20-cubietruck-u-boot.dtsi`: NFC on, `nand@0`, ECC 40/1024, `nand-on-flash-bbt` | design | static (DTB checked) |
| P2 | `P2-spl-nand-per-copy-crc-fallback.patch` | SPL checks the data CRC of each U-Boot copy and falls back to copy B | design, ported to 2023.01 | build, size only; **hardware (T3, T10)** |
| P3 | `P3-sunxi-ctnand-boot-environment.patch` | `board/sunxi/ctnand.env`: the boot flow below | design, reworked | sandbox (25 scenarios) |
| P4 | `P4-rawnand-bbt-read-only.patch` | `CONFIG_NAND_BBT_READONLY`: never create or write the flash BBT | design, implemented | sandbox (4 BBT scenarios, writes trapped) |
| P8 | `P8-ubifs-zstd-backport.patch` | UBIFS zstd decompression | design (backport of v2025.04) | sandbox: Debian mkfs.ubifs zstd image and Linux-written zstd UBIFS |
| P10 | `P10-pxe-strict-fdt.patch` | `CONFIG_PXE_STRICT_FDT`: a label whose DTB (`fdtdir`) or overlay fails is skipped | **new** (finding 3) | sandbox |
| P11 | `P11-ubifs-fix-double-free-on-umount.patch` | UBIFS: double free on `ubifsumount`, inode leaks | **new**, backport of v2025.04 (finding 1) | sandbox (crashed without it) |
| P12 | `P12-pxe-honour-prompt.patch` | extlinux `prompt 0` was ignored | **new**, backport of v2025.04 (finding 2) | sandbox (`serial-noise`) |
| P13 | `P13-sunxi-spl-image-builder-reproducible.patch` | host tool: SPL ECC image filler seeded from `SOURCE_DATE_EPOCH` | **new** | reproducibility check |
| P6 | `../readretry/uboot/P6-hynix-h27ucg8t2atr-read-retry.patch` | Hynix read-retry (written by the read-retry work package) | external | build only (variants ctnand-rr, -bc, -t3); **hardware (T7b, T17)** |
| P9 | `optional/P9-bootcount-axp209.patch` | boot counter in AXP209 register 0x04/0x05, `altbootcmd` (slots first); also fixes the `pmic_bus.h` header guard | design, implemented | build; altbootcmd script in sandbox; **register behaviour hardware (T7)** |
| P5 | `test/P5-sunxi-test-force-nand-spl.patch` | TEST ONLY: FEL-started SPL loads U-Boot from NAND | design | build only; **hardware (T3)** |
| T1 | `test/T1-sandbox-ctnand-nand-emulator.patch` | TEST ONLY: sandbox NAND emulator plus three sandbox-only fixes | new | it is the test vehicle |

Not included: the ct3/ct4 `nand_block_checkbad()` hack (P4 replaces it;
`check-static.py` verifies that no patch touches the function) and P7
(SLC mode, deleted by the design).

## Variants (`out/<variant>/`)

| Variant | Patches | Use |
|---|---|---|
| `ctnand` | base series | production image without read-retry |
| `ctnand-rr` | base + P6 | production image with read-retry (built only when P6 exists) |
| `ctnand-bc` | base + P6 (if present) + P9 | optional boot counter |
| `ctnand-t3` | base + P6 (if present) + P5 | bench test T3 only, never written to flash |
| `sandbox` | base + T1 | host build for `tests/` |
| `pristine` | none | warning baseline for `tests/` |

Sizes (gcc 15.2): SPL `u-boot-spl.bin` 22 904 B of 24 480 B (1 576 B free,
P2 adds 112 B); `u-boot.img` 799 596 B (`ctnand`), 802 204 B (`ctnand-rr`),
803 148 B (`ctnand-bc`). The limit is one block minus one page, 2 088 960 B.

| File in `out/<variant>/` | Use |
|---|---|
| `u-boot-sunxi-with-spl.bin` | SPL + U-Boot for FEL (`sunxi-fel uboot ...`) or an SD card |
| `sunxi-spl.bin` | SPL alone (eGON header) |
| `sunxi-spl-with-ecc.bin` | SPL in BROM NAND page format (24 pages of 8192+640 B): blocks 0–3, written raw by `ctnand-bootchain` |
| `u-boot.img` | U-Boot proper, legacy uImage with CRC: blocks 4 and 6 |
| `u-boot-dtb.bin` | U-Boot proper raw, for `sunxi-fel write 0x4a000000` |
| `u-boot.dtb`, `u-boot-initial-env`, `.config`, `defconfig` | U-Boot's DTB, default environment, full config, `savedefconfig` (copy to `configs/Cubietruck_nand_defconfig` for packaging) |
| `MANIFEST` | sha256 of tarball, every patch and fragment; sha256 and size of every output; version string |
| `build.log`, `warnings.txt` | build log, compiler and linker warnings |

`u-boot-sunxi-with-spl.bin` is assembled by `build.sh`: `sunxi-spl.bin`,
0xff padding up to `SPL_PAD_TO` (0x8000), then `u-boot.img`, which is what
binman's node in `sunxi-u-boot.dtsi` describes. binman needs pylibfdt
(swig), which this host lacks. When pylibfdt is importable, `build.sh`
lets binman build the image as well and requires both files to be identical.

## Configuration (`configs/ctnand.config`)

Merge order: `Cubietruck_defconfig`, `ctnand.config`, the layout fragment,
then the variant fragments. `build.sh` then requires every fragment line to
be in the final `.config`. This catches a missing patch, because Kconfig
silently drops symbols it does not know.

- NAND: `NAND_SUNXI`, 8 KiB pages, 640 B OOB, 2 MiB blocks; SPL boot0
  format BCH 64/1024; U-Boot copies at 0x800000 and 0xC00000.
- SPL: `SPL_LEGACY_IMAGE_CRC_CHECK=y`. `SPL_RAW_IMAGE_SUPPORT` is off, so
  an erased copy A fails and copy B is tried; with it on, the SPL would jump
  into erased data.
- Read-only: every partition is `ro`, `NAND_BBT_READONLY=y`,
  `ENV_IS_NOWHERE` (no other `ENV_IS_IN_*`), no UBI fastmap,
  `CMD_NAND_TORTURE`/`CMD_NAND_TRIMFFS` off.
- Boot: `BOOTCOMMAND="run ctnand_bootcmd"`, `ENV_SOURCE_FILE="ctnand"`,
  `CMD_UBI`/`CMD_UBIFS`, `ZSTD`, `OF_LIBFDT_OVERLAY`, `FIT`,
  `SYS_BOOTM_LEN=64 MiB`, `PXE_STRICT_FDT`.
- Headless: `AUTOBOOT_KEYED` with stop string `ctnand`, `BOOTDELAY=1`.
  Ctrl-C is ignored while bootcmd runs (keyed autoboot without
  `AUTOBOOT_KEYED_CTRLC`). `BOOT_RETRY_TIME=120` + `RESET_TO_RETRY`: 120 s
  at the prompt (also after every boot source failed) resets the board.
- Version: `LOCALVERSION_AUTO` off. `build.sh` sets `LOCALVERSION=-ctnand-<id>`,
  where `<id>` is a hash of all inputs, so the banner names the exact build.

## Boot flow (`board/sunxi/ctnand.env`, P3)

`ctnand_bootcmd` = `ctnand_fs; ctnand_slots; ctnand_rescue`. A step only
returns when it could not boot.

1. `ctnand_fs`: a FEL script if one was supplied, then `bootcmd_ubifs0`. That
   runs `ubi part rootfs` (read-only attach), `ubifsmount ubi0:rootfs` and
   `/boot/extlinux/extlinux.conf` through `sysboot`, which tries every label
   when the default label fails.
2. `ctnand_slots`: `bootargs` is cleared (the FIT's DTB has them). For `boot-a`
   and then `boot-b`: read the first page, take `totalsize` from the FDT
   header, read the FIT with bad-block skipping, then `bootm`, which checks
   the sha256 of each image.
3. `ctnand_rescue`: SD, SATA, USB, PXE, DHCP (`distro_bootcmd`), then the
   prompt, then a reset after 120 s.

With P9: after 3 starts without a completed boot, `altbootcmd` runs instead.
It tries the slots first, then `extlinux-prev.conf`, then the normal flow.
The design had `extlinux-prev.conf` first. Slots first also covers a U-Boot
that crashes or hangs inside UBIFS code, which would otherwise loop.

| Failure | Result | Shown by |
|---|---|---|
| kernel, initrd or DTB of the default label unreadable or missing | next label (`l1`) | sandbox `kernel-l0-unreadable`, `initrd-l0-unreadable`, `dtb-l0-missing` |
| overlay missing (all labels) / all kernels unreadable | slot A | `overlay-missing`, `both-kernels-unreadable` |
| `extlinux.conf` missing | slot A | `extlinux-missing` |
| UBIFS superblock, master nodes or index root unreadable | slot A | `ubifs-*-unreadable` |
| UBI volume table unreadable, or rootfs erased | slot A | `ubi-vtbl-unreadable`, `rootfs-erased` |
| power cut on an upper page: paired lower page damaged, good copy only in mlcguard's pool | slot A | linux-ubifs `cut-u*` (4 cuts) |
| power cut on a lower page / reset without unmount | `l0` (journal replayed in RAM) | linux-ubifs `cut-l*` (5), `upgrade-unclean` |
| slot A hash mismatch, unreadable page, or erased | slot B | `slot-a-hash-mismatch`, `slot-a-unreadable`, `slot-a-erased` |
| bad block inside slot A | skipped, slot A boots | `rootfs-erased` (block 13 is bad there) |
| ECC bitflips at or above the threshold (≥ 30 of 40) | data used, nothing written | `bitflips-fs-and-slot`, `bitflips-slot` |
| nothing bootable | rescue media, prompt, reset after 120 s | `nothing-bootable` (reset: config only) |
| serial noise during the boot | no effect (no menu prompt) | `serial-noise` |
| boot limit reached (P9) | slots first | `altbootcmd-slots-first` |

## Read-only guarantees

- Partitions: `ro` → no MTD-level write or erase; UBI attaches with `ro_mode`
  (pending erases, scrubbing and wear-levelling stay in RAM; writes return
  `-EROFS`); autoresize is skipped.
- BBT (P4): no table is created, mirrored, refreshed or updated. Without a
  table (a board still in the BSP format) the RAM table starts empty and the
  OOB markers are not scanned (same effect as the old checkbad hack).
- No stored environment, and no default-environment script writes
  (`check-static.py` greps for every write command).
- Still possible by hand at the prompt: `nand erase/write/scrub/markbad` on
  the whole chip (they ignore partition flags). This build has no
  installer variant; flashing is done from Linux (`ctnand-bootchain`).

In every sandbox and QEMU scenario the emulator refused and reported any
program or erase. None reached the NAND.

## Reproducibility

The inputs are the pinned tarball, the patches and the fragments. Their
sha256 values go to `MANIFEST` and into the version string. `SOURCE_DATE_EPOCH`
defaults to 2026-12-10 00:00 UTC. P13 makes the SPL ECC image deterministic.
Transient commits in the build trees use a neutral identity.
`tests/check-reproducible.sh` rebuilds `ctnand` in another directory and
requires identical outputs (PASS). Host compiler: arm-linux-gnueabihf-gcc
15.2. It is recorded in `MANIFEST` and is not pinned.

## Tests (no hardware)

`tests/run-all.sh` runs everything (`--no-build`, `--no-qemu`).

| Test | What | Result |
|---|---|---|
| `build.sh` | all variants; every fragment line in `.config`; size limits | PASS |
| `tests/check-warnings.py` | warnings (file + message, counted) vs the unpatched tree with the same config; sandbox: none in patched files | PASS: 0 new (ctnand-bc 6 fewer) |
| `tests/check-static.py` | mtdparts vs `layout.json` and 02b; `ro` everywhere; BBT blocks uncovered; config assertions; env logic and fallback order; no write command in the env; DTB NAND node; image headers and CRCs; patch authorship, no AI attribution, no checkbad change; MANIFEST hashes | PASS (333 checks) |
| `tests/check-reproducible.sh` | rebuild in another dir, identical outputs | PASS |
| `tests/sandbox/` | U-Boot sandbox with the production patches + T1. The ARM build's default environment is imported unchanged; 25 scenarios on emulated NAND with the real chip ID and geometry (8 GiB sparse image); UBIFS from Debian's `mkfs.ubifs` 2.3.0 with zstd, real Debian armmp zImage, Cubietruck DTB and `ctnand.dtbo`; FIT slots built with the tree's mkimage | PASS 25/25 |
| `tests/linux-ubifs/` | QEMU: Debian 6.12 + simmlc + mlcguard (`../test/qemu`) write the root UBIFS through mlcguard (3904 PEBs) in full MLC: clean install, unclean upgrade, 4 upper-page and 5 lower-page power cuts. The flash is converted to a ctsim image and booted by this U-Boot | PASS 12/12 (cut u700 came after the upgrade had finished) |

The emulator (`patches/test/T1-*`) sits below the unmodified raw NAND core:
nand_base, nand_bbt with P4, the `nand` command, mtdparts, UBI and UBIFS
run as on the board. It returns `-EBADMSG` or bitflip counts from a fault
list. T1 also fixes three sandbox-only problems (asm/atomic.h, `nand read`
address mapping, hostfs claiming the `ubi` interface); they do not affect
ARM builds. The sandbox bootm prints the CRC of the kernel and initrd it
would start, so every scenario proves which images booted and that they
are uncorrupted and belong together.

Debian `mkfs.ubifs`/`ubinize`: `tests/fetch-mtd-utils.sh` fetches the amd64
build of trixie's mtd-utils 2.3.0-1, the same source as the armhf package in
`../test/qemu/dl`. This is a one-time download, sha256-pinned from the
cached Debian index; there is no host mtd-utils.

Hardware-only, not covered here:
- the sunxi NAND controller driver, its BCH engine and the scrambler (the
  emulator stores plain data). DTB ECC settings are checked statically.
- the SPL: BROM loading from NAND, the SPL NAND reader, P2's fallback
  (T2, T3, T10)
- FEL, DRAM, PMIC, and whether the AXP209 registers keep the boot counter
  (T7)
- read-retry P6 on the chip (T7b, T17)
- timings: UBI attach and file loads (T5, T8). For scale: in the emulator,
  attaching the 3904-PEB partition took 3 952 page reads (40 PEBs in use,
  so it scales with use), mounting about 1 000 and loading a 20 MiB initrd
  about 4 000.
- real power cuts, real pairing and read disturb (T11)
- `BOOT_RETRY` reset, keyed autoboot on the real UART (static config checks only)

## Findings and deviations from design 03

1. **UBIFS double free in 2023.01 (P11).** `ubifs_ls/exists/size/read`
   close the volume and leave `c->ubi` dangling, and `ubifsumount` frees it
   again. The distro `ubifs_boot` unmounts exactly when no label could
   boot, so the fallback to the slots ran on a corrupted heap. The sandbox
   segfaulted there. Fixed by backporting the v2025.04 code.
2. **`prompt 0` ignored in 2023.01 (P12).** Every `menu` line (u-boot-menu
   writes `menu title`) forces the interactive "Enter choice:" prompt. One
   stray byte on the UART stops the timeout, Ctrl-C aborts sysboot, and a
   digit plus Enter picks another label. With P12 `prompt 0` works, but only
   when it comes after the `menu title` line (u-boot-menu's order). T0d
   must check the generated file.
3. **`fdtdir` and overlay failures (P10).** In 2023.01 a DTB that fails to
   load under `fdtdir` makes sysboot fall back to U-Boot's control DTB, and
   a failed overlay is only reported. The kernel would start without the
   NAND enabled. The design's assumption F8 ("a missing DTB makes the label
   fail") holds only for `fdt`. P10 makes both cases fail the label.
4. **mlcguard limitation, measured.** After a power cut on an upper page,
   U-Boot finds the damaged lower page in the journal and the mount fails
   ("ubifs_recover_leb: corruption"). The board boots slot A until Linux,
   through mlcguard, has repaired the block. Slot A must therefore always
   hold a kernel and an initramfs that can mount the root through mlcguard
   (02b §8.3). A read-only reader for mlcguard's patch log in U-Boot would
   avoid these slot boots.
5. **Layout.** Design 03 §4 (`rootfs` 60–4091) is superseded. U-Boot now
   has `rootfs-pool` (60–187, ro) and `rootfs` (188–4091, ro), and no `bbt`
   partition (layout.json leaves the table blocks uncovered). Design 03
   §3.3 `MTDPARTS_DEFAULT` is obsolete; the layout fragment replaces it. No
   conflict remains between the layout, 02b and this build.
6. **SPL raw images** must be off for P2 (an erased copy would otherwise be
   started); design §3.3 did not list this.
7. **UBIFS boot target** is defined in `ctnand.env` (`bootcmd_ubifs0`)
   instead of `sunxi-common.h`, so other sunxi boards are unaffected. Same
   script as the distro macro.
8. **`altbootcmd`** tries the slots first (see "Boot flow").
9. **Dropped from the design's config:** `CMD_NAND_TORTURE` and
   `CMD_NAND_TRIMFFS` (write helpers).
10. **Erased rootfs:** UBI logs one "ubi_io_sync_erase: read-only mode"
    line per empty PEB (about 3 900, roughly 15 s at 115200 baud) before
    giving up. This only happens on boards without UBI (stage 1 of the bench).

Requirements on the Linux side that this build relies on:
- u-boot-menu: `U_BOOT_PROMPT=0` (with P12); prefer
  `U_BOOT_FDT=sun7i-a20-cubietruck.dtb` (writes `fdt`, a hard failure even
  without P10); overlay at `/boot/dtbo/ctnand.dtbo`; `prompt` after
  `menu title`.
- FIT slots: data inside the FDT (no `mkimage -E`); sha256 for kernel,
  ramdisk and FDT (U-Boot accepts a FIT without hashes); kernel
  load/entry 0x42000000; at most 48 MiB minus bad blocks;
  `/chosen/bootargs` in the DTB. Reference: `tests/bench/make-fit.sh`.
  Suggestion: a marker such as `ctnand.src=slot-a` in those bootargs, so
  that Linux can tell it was started from a slot.
- P9: `ctnand-bootok` writes 0 to AXP209 register 0x04
  (`i2cset -f -y 0 0x34 0x04 0`); `extlinux-prev.conf`; `panic=10`.
- P6 writes chip registers only. It returns the chip to the default
  read level before the kernel starts (in its own patch).

## Changing a patch

```
KEEP_BUILD=1 ./build.sh ctnand        # build/ctnand is a git tree, one commit per patch
cd build/ctnand && <edit> && git commit --amend      # or a new commit
git format-patch -1 --zero-commit --no-signature <commit>    # author: Vicy-DE
cp 0001-*.patch ../../patches/P<n>-<name>.patch && update patches/series
tests/run-all.sh
```

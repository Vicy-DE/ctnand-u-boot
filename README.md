# ctnand U-Boot: NAND boot for the Cubietruck

A patch series for U-Boot 2023.01, with its build and test tooling, that
lets a Cubietruck (Allwinner A20) boot Debian 13 from its on-board 8 GiB MLC
NAND (SK Hynix H27UCG8T2ATR).

- The SPL loads U-Boot from one of two copies on the raw NAND and checks the
  data CRC of each. It first writes the chip's default read-retry level,
  which a warm reset can leave changed (P17), and when no copy loads it
  tries again, then resets the board (counted, at most 3 times), then
  enters FEL instead of hanging (P18).
- U-Boot attaches UBI **read-only**, mounts the root UBIFS and boots Debian's
  own `/boot/extlinux/extlinux.conf`: unmodified Debian kernel, initrd and DTB.
  The UBI has the 16384-byte minimum I/O unit (two NAND pages) that Linux
  writes through mlcguard, and U-Boot uses the same (P15).
- If the filesystem cannot be used, U-Boot boots one of two raw,
  hash-checked FIT slots, the newer one first (by the generation that the
  Linux tool writes into each FIT), and after that removable media or the
  network.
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
make build     # the five board variants into out/<variant>/ (about 1 min)
make test      # all variants + every off-hardware test (7 to 14 min)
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
| P15 | `0012-mtd-ubi-allow-a-minimum-I-O-unit-of-several-flash-pa` | `CONFIG_MTD_UBI_MIN_IO_PAGES`: UBI's minimum I/O unit in flash pages (default 1, as before; 2 here, see [Flash layout](#flash-layout-ctnand-mlc-1)); above 1 the attach is always read-only | new | sandbox (all scenarios with 2 and with 1 page; a UBI of the other unit refused; a writable partition attached read-only), linux-ubifs (UBI written by Linux through mlcguard with `unit_pages=2` and `=1`); an earlier version of it on the board (BENCH-TEST.md) |
| P16 | `0013-ubi-only-read-the-VID-header-itself-not-its-whole-I-` | a VID header read takes the 64 bytes of the header, not its whole 16384-byte unit: one page read per mapped PEB at attach instead of two (a sub-page read on the board) | backport, Linux v4.8 | sandbox (page reads of the attach, both units) |
| P18 | `0014-sunxi-pmic_bus-fix-the-header-guard` | `pmic_bus.h` tested one guard macro and defined another; the SPL's board code includes it in every variant now (formerly the first patch of P9) | new | build (GCC 15 `-Wheader-guard` gone) |
| P18 | `0015-sunxi-spl-do-not-hang-when-no-U-Boot-copy-loads-from` | the SPL's dead end: no copy loaded → `nand_init()` (controller and chip reset, the read level of P17) and every copy once more (`SPL_NAND_LOAD_RETRY`) → up to 3 watchdog resets counted in AXP209 register 0x04 with magic 0xbc in 0x05, the P9 boot counter (`SPL_SUNXI_NAND_RESCUE`) → the boot ROM's FEL mode; `nand_init()` makes the reader detect the page format again | new | spl-rr (all paths, PMIC faults); hwinit (code confined); **hardware** (T19) |

The table is in series order. P14 stands before P2 because P2's fallback
needs a reader that still works after a read error in the first copy; as a
fix of existing code it is also the patch to send upstream first. P15 is
needed because Linux writes the UBI through mlcguard with 2-page write
units (see [Flash layout](#flash-layout-ctnand-mlc-1)); P16 keeps the cost
of that unit out of the attach.

Applied after the base series, depending on the variant:

| ID | Patch | What it does | Tested off-hardware |
|---|---|---|---|
| P6 | `P6-hynix-h27ucg8t2atr-read-retry.patch`, fetched from ctnand-readretry | Hynix read-retry in U-Boot proper | build only (its own tests in ctnand-readretry); **hardware** |
| P17 | `P17-spl-hynix-h27ucg8t2atr-read-retry.patch`, fetched from ctnand-readretry, applied right after P6 | the SPL part: at NAND init READ ID, then for this chip the OTP table (validated by P6's code), level 0 and one page read before U-Boot is read; a page that ECC cannot correct is read again at levels 1-7, then level 0 is restored (`SPL_NAND_HYNIX_H27UCG8T2ATR_READ_RETRY`, on with P6's option) | spl-rr (every level 0-7, worn pages, a stuck chip, refusals; a control build without it); in ctnand-readretry the bus cycles against P6's; **hardware** (T19) |
| P9 | `patches/bootcount/` (2 patches) | boot counter in the AXP209 data buffer and `altbootcmd` (a FEL script first, then the slots); part of the shipped default `ctnand-rr-bc`. Its header guard fix is in the base series now (P18) | build; the counter across simulated resets on an emulated AXP209, with P6 present (`bootcount.py`); `altbootcmd` in the sandbox; **register behaviour on hardware** |
| P5 | `patches/spl-test/` (1 patch) | TEST ONLY: an SPL that loads U-Boot from NAND when started over FEL | build only; **hardware** |
| T1 | `patches/sandbox/` (5 patches) | TEST ONLY: three sandbox fixes, a NAND emulator with the chip's geometry, and a boot report | it is the test vehicle |
| T2 | `patches/sandbox-bc/` (1 patch) | TEST ONLY: the sunxi PMIC bus helpers for the sandbox, the AXP209's registers in a host file, so that P9's backend runs unchanged across simulated resets (variant `sandbox-rr-bc`) | test vehicle of `bootcount.py` |

The gaps in the IDs: P5, P6, P9 and P17 are the stacks above, and P7 (an
SLC mode) was dropped by the design. An older boot chain for this board patched
`nand_block_checkbad()` to ignore bad-block markers; P4 replaces that, and
`check-static.py` verifies that no patch touches the function.

The backports name their upstream commits. `tests/check-patches.sh` runs
U-Boot's `checkpatch.pl` (strict, U-Boot rules) on all 26 patches: no errors,
no checks, and seven warnings that the script lists with their reasons. P6
and P17 are checked in their own repository (P17: 0 errors, two `#if` that
must stay preprocessor conditionals). The
patches carry no `Signed-off-by`; add yours before sending one upstream.

## Boot flow

`board/sunxi/ctnand.env` (P3) is the whole default environment logic.
`bootcmd` is `run ctnand_bootcmd`, which is
`run ctnand_fs; run ctnand_slots; run ctnand_rescue`. A step returns only
when it could not boot.

1. **`ctnand_fs`**: a FEL script if one was supplied, then `ubi part rootfs`
   (read-only attach, 16384-byte minimum I/O unit: P15), `ubifsmount ubi0:rootfs` and
   `/boot/extlinux/extlinux.conf` through `sysboot`. `sysboot` tries every
   other label when the default label fails.
2. **`ctnand_slots`**: `bootargs` is cleared (the FIT's DTB has them).
   Both slots are read first (`ctnand_slot_load`): the first page, then
   `totalsize` bytes from the FDT header, with bad-block skipping, boot-a
   to `ctnand_fit_a` (0x50000000), boot-b to `ctnand_fit_b` (0x54000000).
   Each gets its generation as the [FIT slot contract](#fit-slot-contract)
   defines it, 0 if none. The slot with the higher generation is booted
   first from its RAM with `bootm`, which checks the sha256 of every
   image; boot-a first on a tie. If that `bootm` returns, the other slot
   follows, also with generation 0. A slot that could not be read
   completely is not booted. No slot is read twice.
3. **`ctnand_rescue`**: SD card, SATA, USB, PXE, DHCP (`distro_bootcmd`).

After that U-Boot stops at the prompt and resets the board after 120 s.

Before it, the SPL (P2, P14): U-Boot copy A in block 4; on a read error, a
bad header or a bad data CRC, copy B in block 6.

At NAND init, before either copy is read, the SPL puts the chip at its
default read level (P17). The chip keeps its read-retry registers through
every warm reset (watchdog, reset pin, RESET); a reset while Linux or
U-Boot read at another level left it there, and the SPL then read neither
copy (seen at level 1 on the bench board). So the SPL reads the chip's OTP
table as U-Boot does (P6's code validates it), writes level 0 and reads one
page; console `SPL: NAND read-retry level 0`. A page of a copy that ECC
cannot correct is read again at levels 1-7 (`SPL: NAND page <n> read at
retry level <L>`), then level 0 is restored.

When no copy loads (P18): `SPL: NAND reset, trying again`, `nand_init()`
(controller reset, RESET, level 0 again) and both copies once more. Then,
instead of "Please RESET the board": the count in AXP209 register 0x04
(magic 0xbc in 0x05, the register of the P9 boot counter, read as 0 without
the magic) is read; below 3 the SPL writes count + 1 and the magic, reads
the count back and resets by the watchdog (`SPL: no U-Boot loaded, reset N
of 3`); at 3 or above, or if the PMIC cannot be read, written or read back,
it enters the boot ROM's FEL mode (`SPL: no U-Boot loaded, entering FEL`,
jump to 0xffff0020 with the CPU state the boot ROM handed over), where the
board waits for USB (`sunxi-fel`, `lsusb` 1f3a:efe8). The count is cleared
where the P9 counter is: by Linux after a completed boot
(`ctnand-bootchain bootcount-reset`). So at most 3 resets follow each other
without a completed boot, and U-Boot proper (P9) counts them as failed
starts: after 3 SPL resets and a fourth start that loads U-Boot, P9 sees 4
and runs `altbootcmd` (the slots first). A power cycle restores the chip's
registers; without a backup battery it may also clear the count.

What the boot ROM does before the SPL cannot be changed: at level 2 (3 of 3)
and in one of two cases at level 7 the bench board's boot ROM did not load
the SPL and entered FEL; a power cycle, or a U-Boot loaded over FEL and a
reset, recovers it (P6 writes level 0).

| Failure | Result | Scenario that shows it |
|---|---|---|
| U-Boot copy A erased, without a valid header, or with a page that ECC cannot correct | copy B (SPL) | equivalence/format `E4`, `R2` (the SPL reader on a controller model; not on hardware) |
| chip left at read-retry level 1-7 by a warm reset (boot ROM still loads the SPL) | level 0, copy A (SPL, P17) | spl-rr `level 0`-`level 7`; the control without P17: no copy, as on the board |
| a page of copy A readable only at another read-retry level | copy A, that page at its level (P17) | spl-rr `copy A page 5 decodes at level 3 only`, `... level 7 only` |
| neither copy loads, also not after a NAND reset | up to 3 counted watchdog resets, then FEL (P18) | spl-rr `no copy loads`, `PMIC: ...` |
| kernel, initrd or DTB of the default label unreadable or missing | next label (`l1`) | sandbox `kernel-l0-unreadable`, `initrd-l0-unreadable`, `dtb-l0-missing` |
| overlay missing (all labels), or all kernels unreadable | newer slot (A in the test images) | `overlay-missing`, `both-kernels-unreadable` |
| `extlinux.conf` missing | newer slot | `extlinux-missing` |
| UBIFS superblock, master nodes or index root unreadable | newer slot | `ubifs-*-unreadable` |
| UBI volume table unreadable, or rootfs erased | newer slot | `ubi-vtbl-unreadable`, `rootfs-erased` |
| UBI with another minimum I/O unit than `CONFIG_MTD_UBI_MIN_IO_PAGES` (the U-Boot without P15 on mlcguard's UBI, as on the board: "bad VID header offset 16384, expected 8192") | attach fails at the first PEB, newer slot | `ubi-min-io-mismatch` (both units), linux-ubifs `io*-clean-on-*` |
| power cut on an upper page: the paired lower page is damaged, its good copy is only in mlcguard's pool | newer slot | linux-ubifs `io*-cut-u*` |
| power cut on a lower page, or reset without unmount | `l0` (journal replayed in RAM) | linux-ubifs `io*-cut-l*`, `io*-upgrade-unclean` |
| generation of A higher, of B higher, equal; 0xFFFE against 0xFFFF | A; B; A; B | `slots-a-newer`, `slots-b-newer`, `slots-gen-equal`, `slots-gen-max` |
| newer slot: hash mismatch | the other slot, from RAM | `slot-a-hash-mismatch`, `slots-newest-hash-mismatch` |
| newer slot: header page or another page uncorrectable, or erased | its generation is 0: the other slot, the unreadable one is not booted | `slot-a-unreadable`, `slot-a-erased`, `slots-newest-header-unreadable`, `slots-newest-page-unreadable` |
| a slot without a generation (older format), generation 0, 0x10000, or 8 bytes long | counts as 0: the other slot first, then this one | `slots-no-generation-last`, `slots-no-generation-tried`, `slots-gen-zero`, `slots-gen-out-of-range`, `slots-gen-wrong-length` |
| both slots: hash mismatch, or header unreadable | rescue media | `slots-both-hash-mismatch`, `slots-both-headers-unreadable` |
| the FITs that ctnand-bootchain slot-sync wrote (A 1, B 2), and A set to 3 | B; A | `tool-fits-b-newer`, `tool-fits-a-newer` (optional, `BOOTCHAIN_FITS`) |
| bad block inside a slot | skipped | `slots-a-newer` (blocks 13 and 40 are bad there) |
| ECC bitflips at or above the threshold (30 or more of 40) | data used, nothing written | `bitflips-fs-and-slot`, `bitflips-slot` |
| nothing bootable | rescue media, prompt, reset after 120 s | `nothing-bootable` (the reset: config check only) |
| serial noise during the boot | no effect, no menu prompt | `serial-noise` |
| boot limit reached (P9) | a FEL script if there is one, then the slots, the newer one first, see below | `altbootcmd-*`, `bootcount.py` |

**With the boot counter (P9; the shipped default `ctnand-rr-bc`, and
`ctnand-bc`):** U-Boot counts every start in AXP209 register 0x04 (magic
0xbc in 0x05), which survives a reset. After 3 starts without a completed
boot, `altbootcmd` runs instead of `bootcmd`: a FEL script if the board was
FEL-booted with one (as in `bootcmd`; a FEL boot is deliberate and must not
be overridden by a crash loop), then the FIT slots (`ctnand_slots`, the
newer one first), then `extlinux-prev.conf`, then `extlinux.conf`, then the
rescue media. The slots come before the filesystem because they do not
depend on UBI or UBIFS, which also covers a U-Boot that crashes or hangs in
filesystem code. Both extlinux files are tried on one UBI attach and one
UBIFS mount. `tests/sandbox/bootcount.py` runs this with P9's own code on an
emulated AXP209, through the board's autoboot, over several resets: a crash
loop boots `l0` three times, then the newer slot without touching UBI;
clearing register 0x04 (what Linux does after a completed boot) starts the
count again; a FEL script runs first below and above the limit.

### Cost of each path

The emulator counts NAND page reads, and `tests/sandbox/run.py` prints them
per scenario. With 40 of 3904 blocks in use: UBI attach about 3 950 (the
EC header of every block and the VID header of every used block, one page
each, so it grows to about 7 800 on a full partition), UBIFS mount about
1 000, a 20 MiB initrd about 4 000. The 2-page minimum I/O unit changes
none of this: 3 951 pages to attach and 1 015 to mount, against 3 949 and
1 023 with a 1-page UBI (`sandbox-io1`); without P16 the attach would
read a second page for every VID header (3 991 here).

| Path | Page reads | UBI attaches |
|---|---|---|
| normal boot (`l0`) | 10 128 | 1 |
| default kernel unreadable, `l1` boots | 17 289 | 1 |
| filesystem unusable, a slot boots | 7 450 – 10 523 | 1 |
| UBI of another minimum I/O unit, a slot boots | 3 548 | 1 |
| the newer slot bad, the other one boots (no filesystem) | 5 679 – 7 450 | 1 |
| the slot step alone, both slots read, one boots | 3 544 | 0 |
| `altbootcmd`, a slot boots | 3 547 | 0 |
| `altbootcmd`, no slot, no `extlinux-prev.conf`, `l0` boots | 10 131 | 1 |

The slot step reads both FITs before it boots either (the generation is
only defined for a FIT that was read completely, see the contract): two
header pages plus `totalsize` / 8 KiB pages per slot, 1 771 for each 14.5
MB test FIT (`slot-reads` checks the exact count). Booting boot-a first,
as before, read one FIT when boot-a was good, so this costs one more FIT
on the fallback path: 1 771 pages for these FITs, 6 144 at the 48 MiB
maximum. Not measured on the board; at 5 to 12 MB/s (Linux read about
11.5 MB/s from this chip through the BSP driver) that is 1.2 to 3 s for
14.5 MB and 4 to 10 s for 48 MiB. The normal boot does not read the
slots.

No path attaches or mounts twice. Two costs remain by design. There is no
UBI fastmap, because Debian's kernel does not maintain one, so every boot
scans all blocks. And `sysboot` loads the initrd before the kernel, so a
label with an unreadable kernel costs a full initrd read first; u-boot-menu's
rescue labels double that.

## FEL boot (installer from RAM)

`u-boot-sunxi-with-spl.bin` of any board variant boots over USB in FEL mode
(FEL button, or a board without a bootable SPL). A U-Boot boot script that
`sunxi-fel` writes into RAM runs before anything is read from the NAND:
`ctnand_bootcmd` starts with `ctnand_fs`, whose first boot target is `fel`,
and with the boot counter `altbootcmd` also runs it first. The script is a
legacy script image (`mkimage -T script`); its address is the environment's
`scriptaddr`, **0x43100000**. For the shipped variant:

```
mkimage -A arm -O linux -T script -C none -n installer -d install.cmd install.scr
sunxi-fel -v uboot out/ctnand-rr-bc/u-boot-sunxi-with-spl.bin \
    write 0x42000000 vmlinuz \
    write 0x43000000 sun7i-a20-cubietruck.dtb \
    write 0x43400000 initrd.img \
    write 0x43100000 install.scr
```

`uboot` loads the SPL, which sets up the DRAM and returns to FEL, then
U-Boot proper; it starts U-Boot after the other `write` commands. For a
file that is a script image, `sunxi-fel` puts its address into the SPL
header (`fel_script_address`); U-Boot's `misc_init_r()` then sets
`fel_booted=1` and `fel_scriptaddr=43100000`, and `bootcmd_fel` runs
`source ${fel_scriptaddr}`. The other addresses are those of the
environment (`kernel_addr_r` 0x42000000, `fdt_addr_r` 0x43000000,
`ramdisk_addr_r` 0x43400000; the script must stay below `pxefile_addr_r`
0x43200000). An `install.cmd` for these files, for example:

```
setenv bootargs console=ttyS0,115200 <arguments of the installer>
bootz 0x42000000 0x43400000:<size of initrd.img in hex> 0x43000000
```

The keyed autoboot waits 1 s first (stop string `ctnand`). FEL boots are
counted by P9 like any start. Off hardware, `bootcount.py` (`fel-*`) checks
the U-Boot side: with `fel_booted` and `fel_scriptaddr` set as
`misc_init_r()` sets them and a script image at 0x43100000, the script runs
first, below and above the boot limit, and neither UBI nor a slot is read.
`sunxi-fel` itself was not run here.

## FIT slot contract

The slots are written only by `ctnand-bootchain slot-sync` (cubietruck-nand,
`ctnand-debian/bootchain`, version 1.1.0). Its README, section "FIT
generation contract", is the definition; this is what U-Boot relies on and
how `ctnand_slot_load` and `ctnand_slots` implement it.

| Rule | Contract | U-Boot |
|---|---|---|
| Slot | boot-a: blocks 12–35 at 0x01800000, boot-b: blocks 36–59 at 0x04800000, 0x03000000 each; the FIT from the first good block on, bad blocks skipped, `totalsize` bytes | `nand read <ram> boot-a 0x2000`, `fdt header get … totalsize`, `nand read <ram> boot-a <totalsize>`: skip-bad, and it fails if `totalsize` exceeds the good blocks of the partition |
| Property | `/ctnand,generation` in the root node, exactly 4 bytes, big-endian, 1 to 65535 | `fdt get size` must be 4, `fdt get value` gives `0x%08X`; `itest.s` against `0x00000001` and `0x0000FFFF` as strings, so a value that `fdt get value` would print as a string (some values above 0xFFFF) cannot pass |
| Generation | N if the magic is there, `totalsize` fits, all of it reads without an uncorrectable page, and the property is valid; else 0 | `ctnand_gen` = `0x00000000` unless all of that holds |
| Order | higher generation newer; boot-a newer on a tie (also 0 and 0); both tried, also one with 0; the hashes are not part of the order | `test ${ctnand_gen_b} -gt ${ctnand_gen_a}` puts boot-b first; `bootm` checks the hashes; a slot that was not read completely is not booted (its `bootm` could only fail) |
| Format | data inside the FDT (no `mkimage -E`), a root `description` (FIT), sha256 per image, kernel at 0x42000000, `/chosen/bootargs` in the DTB | as before |

The name of the property is in the FDT strings block, which mkimage puts
behind all image data, so a FIT has to be read up to its end to find the
generation; and only a complete read without an uncorrectable page gives
one. That is why both slots are read whole, each into its own RAM (48 MiB
each, 0x50000000 and 0x54000000, above the 160 MiB of `bootm_size` where
`bootm` places kernel, initrd and DTB), and the newer one boots from there.
An earlier version of this change read only the header page and the
strings block of each slot (four page reads); it could not tell a slot
with an uncorrectable page in its middle, which the contract gives
generation 0, and was replaced.

`tests/sandbox/mkimages.py` builds the slot FITs with the ITS of the
tool's `fit.py`. With `BOOTCHAIN` set to the tool's `ctnand-bootchain`
directory it builds each of them with `fit.build()` as well and requires
the same bytes, and requires `fit.generation()`, the tool's reading of the
contract, to give the generation the scenario expects U-Boot to find. With
`BOOTCHAIN_FITS` (default `<bootchain>/work/qemu/results`) the two FITs
that slot-sync wrote in the tool's QEMU test become the scenarios
`tool-fits-*`; without them these two are reported as skipped.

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

The chip pairs its pages as couples (2j, 2j+1), the two halves of a word
line, and the first page of an upper couple cannot be read reliably until
the second one is programmed (design 02b, §2.4, measured 2026-12-12). So
mlcguard has write units (`unit_pages`, 2 in `layout.json`): its `rootfs`
has 16384-byte pages, each a couple programmed as a whole, mapped one to
one onto the blocks above. UBI on it has a 16384-byte minimum I/O unit: EC
header at 0, VID header at 16384, data from 32768, LEB 2 064 384 bytes,
and the UBIFS records the same unit. U-Boot reads the same bytes through
8192-byte pages and needs the same unit: `CONFIG_MTD_UBI_MIN_IO_PAGES=2`
(P15). `check-static.py` requires it to equal `unit_pages` of
`layout.json`. Without it the attach fails at the first block ("bad VID
header offset 16384, expected 8192", seen on the board) and the board boots
the newer slot. With it, the attach is read-only even on a writable
partition.

## Variants and outputs

| Variant | Patches | Use |
|---|---|---|
| `ctnand` | base | production image without read-retry |
| `ctnand-rr` | base + P6 + P17 | production image with read-retry |
| `ctnand-rr-bc` | base + P6 + P17 + P9 | **the shipped default** (u-boot-cubietruck-nand): read-retry (also in the SPL) and the boot counter; P6 is required |
| `ctnand-bc` | base + P6, P17 (if present) + P9 | the same bytes as `ctnand-rr-bc` when P6 is present; without P6 the boot counter alone |
| `ctnand-t3` | base + P6 + P17 + P5 | bench test T3 only; never written to flash |
| `ctnand-rr-bc-dbg` | `ctnand-rr-bc` + `patches/debug-leds/` | DEBUG: the boot stage of U-Boot proper on the four LEDs, for a board without a serial console ([LED-CODES.md](LED-CODES.md)); never written to flash |
| `ctnand-rr-bc-dbg-norr`, `-nobc`, `-nopreboot` | `ctnand-rr-bc-dbg` with one change: P6 and P17 read-retry set-up off; boot counter off; no preboot (`usb start`) | DEBUG: isolation builds for the same bench ([LED-CODES.md](LED-CODES.md)) |
| `sandbox` | base + T1 | host build for `tests/` |
| `sandbox-rr-bc` | base + P6 + P17 + P9 + T1 + T2 | host build for `tests/`: the shipped combination, with the board's autoboot (P17 is SPL code: applied, not built) |
| `sandbox-io1` | base + T1 | host build for `tests/`: `sandbox` with a 1-page UBI minimum I/O unit (`configs/sandbox-io1.config`), the format of a UBI without mlcguard's write units |
| `pristine` | none | warning baseline for `tests/` |

`./build.sh` builds the first five, `./build.sh --all` all fourteen,
`./build.sh --list` shows them. Without P6, `ctnand-rr`, `ctnand-rr-bc` and
`sandbox-rr-bc` are skipped.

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
| SPL `u-boot-spl.bin`, `ctnand-rr-bc`, `ctnand-rr`, `ctnand-bc` (P17, P18) | 24 280 B | 24 480 B (`SPL_MAX_SIZE`) | 200 B |
| SPL `u-boot-spl.bin`, `ctnand` (P18 only) | 23 272 B | | 1 208 B |
| SPL `u-boot-spl.bin`, `ctnand-t3` | 24 192 B | | 288 B |
| `u-boot.img`, `ctnand` | 800 684 B | 2 088 960 B (one block minus one page) | 61 % |
| `u-boot.img`, `ctnand-rr` | 803 700 B | | |
| `u-boot.img`, `ctnand-rr-bc`, `ctnand-bc` | 804 876 B | | 61 % |

`build.sh` and `tests/check-static.py` fail when a limit is exceeded. P2 and
P14 cost 112 B and 72 B of SPL. P15 and P16 change U-Boot proper by -56 to
-72 B and leave the SPL as it was: built with the build ID of the release
before them, the SPL images and the default environment of every board
variant are identical byte for byte. P17 costs 1 008 B (OTP read, level 0,
per-page retry and their messages; `hynix_rr_parse()` alone 232 B) and P18
288 to 296 B: `ctnand-rr-bc` grew from 22 984 to 24 280 B, `ctnand` from
22 976 to 23 272 B. U-Boot proper is unchanged by both (same sizes).

The SPL's size has a second limit, which no build step checks. Until DRAM
is up, its stack lies in the SRAM between its image and the reserve below
`SPL_STACK` (gd and the pre-DRAM malloc area), and a longer image leaves
less of it. `tests/check-static.py` computes the worst-case stack of that
phase from the SPL ELF (464 B) and fails when less than 512 B would stay
free. With P2 and P14 the margin was 776 B (`ctnand-rr-bc`); P17 and P18
would have made it −632 B. The reserve held an 8 KiB malloc area
(`SPL_SYS_MALLOC_F_LEN` 0x2000) that nothing used: the only callers of
`malloc` in the SPL are the MMC loader's, which run after the stack and the
heap moved to DRAM (`SPL_STACK_R`). `ctnand.config` sets it to 0x400, and
`check-static.py` checks that `board_init_f` reaches no allocation. The
stack now starts at 0x7b00 instead of 0x5f00, and the margin is 6 648 B
(`ctnand-rr-bc`) and 7 656 B (`ctnand`); even an SPL of the full
`SPL_MAX_SIZE` would leave 6 448 B, so `SPL_MAX_SIZE`, which the build
checks, is now the only binding limit. No SPL code path changes with it
(hwinit M1, M2: one immediate in `board_init_f_alloc_reserve`).

200 B below `SPL_MAX_SIZE` remain for `ctnand-rr-bc`. If a later change or
compiler needs more, two config switches give it back. Both are measured
(gcc 15.2, `ctnand-rr-bc`) and not applied: each changes SPL code on which
the load of U-Boot depends, in a way that no test here runs as the board
runs it, so identical behaviour can only be shown on hardware.

- `CONFIG_DYNAMIC_CRC_TABLE=y`: SPL −916 B (23 364 B). The 1 KiB table
  leaves the image; `crc32_no_comp()` grows by 84 B and builds the table in
  BSS (DRAM) at the first CRC, the header CRC of copy A. The switch is not
  the SPL's alone: U-Boot proper gets the same code (+112 B). The table
  must come out the same and costs 2 048 loop steps once, but a wrong CRC
  rejects both copies and ends in P18's resets and FEL, and `tests/spl-rr`
  computes the CRCs with the host's zlib, not with this code.
- `# CONFIG_SPL_USE_ARCH_MEMCPY is not set`: SPL −664 B (23 616 B); only
  `memcpy` changes (736 B of assembler against 68 B of C), U-Boot proper
  not at all. The SPL reads the NAND controller's RAM with it
  (`memcpy_fromio`). The C version copies single bytes unless source and
  destination are both word-aligned, so P17's OTP read (1 024 bytes to
  offset 2 of its buffer) would read the controller's RAM byte by byte
  where the assembler version reads words. Page data, which is aligned,
  would still be copied in words. The controller model takes either;
  that the controller does is not shown.

Together 1 580 B. Another 200 B would come from shorter SPL messages, which
T19 and the tests match.

`u-boot-sunxi-with-spl.bin` is assembled by `build.sh` (SPL, 0xff up to
`SPL_PAD_TO`, `u-boot.img`), which is what binman's node describes. When
pylibfdt is installed, binman builds the image too, and `build.sh` requires
both to be identical.

## Configuration (`configs/ctnand.config`)

Merge order: `Cubietruck_defconfig`, `ctnand.config`, the layout fragment,
the variant's fragment. `build.sh` then requires every fragment line to be in
the final `.config`, which catches a missing patch: Kconfig drops unknown
symbols silently. A line that a later fragment overrides is exempt
(`sandbox-io1.config` sets the UBI unit back to one page).

- NAND: `NAND_SUNXI`, 8 KiB pages, 640 B OOB, 2 MiB blocks; SPL boot0
  format BCH 64/1024; U-Boot copies at 0x800000 and 0xC00000.
- SPL: `SPL_LEGACY_IMAGE_CRC_CHECK=y`. `SPL_RAW_IMAGE_SUPPORT` is off:
  with it, an erased copy A would be started as a raw image instead of
  failing over to copy B. No dead end (P18): `SPL_NAND_LOAD_RETRY`,
  `SPL_SUNXI_NAND_RESCUE` with 3 resets counted in AXP209 register 0x04.
  `SPL_SYS_MALLOC_F_LEN=0x400`: SRAM for the pre-DRAM stack (sizes above).
  The read level (P17) is on wherever P6 is.
- Read-only: every partition `ro`, `NAND_BBT_READONLY=y`, `ENV_IS_NOWHERE`
  and no other `ENV_IS_IN_*`, no UBI fastmap, no `CMD_NAND_TORTURE` or
  `CMD_NAND_TRIMFFS`.
- Boot: `BOOTCOMMAND="run ctnand_bootcmd"`, `ENV_SOURCE_FILE="ctnand"`,
  `CMD_UBI`, `CMD_UBIFS`, `ZSTD`, `OF_LIBFDT_OVERLAY`, `FIT`,
  `SYS_BOOTM_LEN` 64 MiB, `PXE_STRICT_FDT`.
- UBI: `MTD_UBI_MIN_IO_PAGES=2` (P15), mlcguard's `unit_pages`.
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
- P15: with a minimum I/O unit above one page, UBI attaches in `ro_mode`
  also when the partition is writable ("min. I/O unit of 2 flash pages,
  attach in read-only mode"; sandbox `ubi-writable-partition`: `ubi write`
  and `ubi remove` fail in UBI, no program or erase reaches the NAND).
- Bad-block table (P4): never created, mirrored, refreshed or updated.
  Without a table (a board still in the vendor format) the RAM table starts
  empty and the OOB markers are not scanned.
- No stored environment, and no script of the default environment contains
  a write command (`check-static.py` searches for all of them). Every
  command of the ctnand scripts is on a read-only list: `nand` only `read`,
  `fdt` only `addr`, `header get` and `get`, `ubi` only `part`.
- Still possible by hand at the prompt: `nand erase`, `nand write`,
  `nand scrub`, `nand markbad` on the whole chip, which ignore partition
  flags. Flashing is done from Linux.

In every sandbox and QEMU scenario the emulator refuses and reports any
program or erase. None occurred.

## Inputs and reproducibility

`inputs.lock` pins every external input by sha256: the U-Boot 2023.01
release tarball, P6, P17 and the layout files at fixed commits of their
repositories, and, used only by the tests, three Debian packages and the
Linux v6.12 and Allwinner BSP NAND driver sources. `fetch.sh`
downloads them into `dl/`; `build.sh` checks the hashes again and uses no
network.

Any input can be replaced: `TARBALL`, `P6`, `P17` and `LAYOUT` for the build
(`./build.sh --help` lists these and `OUT`, `WORK`, `CROSS_COMPILE`, `JOBS`,
`SOURCE_DATE_EPOCH`, `KEEP_BUILD`), and `LAYOUT_JSON`, `DTBO`, `VMLINUZ`,
`DTB`, `MKFS_UBIFS`, `UBINIZE`, `QEMU_RIG`, and the optional `BOOTCHAIN`
and `BOOTCHAIN_FITS` for the tests (`tests/inputs.py`).
A `P6` path that does not exist builds without read-retry; a `P17` path that
does not exist builds the SPL without it.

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
7 to 14 minutes on a 16-thread machine, depending on its load (417 s for
this release, nearly half of it the build). A fresh clone gives the same
result after `make fetch`.

| Test | What | Result |
|---|---|---|
| build | all fourteen variants; every fragment line in `.config`; size limits | PASS |
| `check-reproducible.sh` | second build of `ctnand` and of `ctnand-rr-bc` in another directory | PASS, 8 outputs and MANIFEST identical, each |
| `check-patches.sh` | U-Boot's `checkpatch.pl` on every patch | PASS, 26 patches |
| `check-static.py` | partitions against `layout.json`, all `ro`, bad-block table blocks uncovered; UBI's minimum I/O unit = mlcguard's `unit_pages`; config assertions; boot order and fallbacks of the default environment, the slot order of the FIT slot contract, every command of the ctnand scripts read-only and built in, no write command in it; the default environment against that of d580237 (`tests/env-baseline/`), every difference explained; U-Boot's DTB; image headers, CRCs and sizes; the SPL's SRAM stack margin (at least 512 B), no allocation before DRAM (the 1 KiB pre-DRAM malloc area); the P17 and P18 options per variant and their code in the SPL ELF (P18's hook counts in the PMIC, resets, enters FEL), P18's register = P9's; every patch in a series, authorship, SPDX tags; `MANIFEST` hashes; license | PASS, 1 323 checks |
| `check-warnings.py` | every compiler warning also occurs in the unpatched tree with the same config; none in files the patches touch in the sandbox builds | PASS, 0 new |
| `tests/sandbox/` | the U-Boot sandbox with the base series, running the unchanged default environment of the ARM build on an emulated NAND with the chip's ID and geometry (8192-byte pages, 640-byte OOB, 8 GiB sparse image). UBI and UBIFS from Debian's `ubinize` and `mkfs.ubifs` 2.3.0 with zstd and the board's 16384-byte minimum I/O unit (P15; the normal boot checks the unit U-Boot reports); a UBI of the other unit is refused at the first PEB; a writable `rootfs` partition is attached read-only all the same; a real Debian armmp zImage, the Cubietruck DTB and the ctnand overlay; FIT slots in the format of ctnand-bootchain made with the tree's `mkimage` (and with the tool's `fit.py` when `BOOTCHAIN` is set: same bytes, same generation) | PASS, 49 of 49 scenarios (47 without the tool's QEMU FITs, 2 skipped) |
| `tests/sandbox/run.py --variant rr-bc` | the same scenarios on `sandbox-rr-bc` (P6 and P9 compiled in) with the environment of the shipped `ctnand-rr-bc` | PASS, 49 of 49 |
| `tests/sandbox/run.py --variant io1` | the same scenarios with a 1-page unit on both sides: `sandbox-io1` on the images of `mkimages.py --min-io-pages 1` (`ubi-min-io-mismatch` then holds a 2-page UBI: the board's failure without P15); the writable-partition scenario does not apply | PASS, 48 of 48, 1 skipped; the same page reads as before P15 (normal boot 10 130) |
| `tests/sandbox/bootcount.py` | P9 with P6 present: real autoboots of `sandbox-rr-bc` (preboot imports the `ctnand-rr-bc` environment), several per sequence on one emulated AXP209: crash loop to the newer slot, counter reset, lost magic, broken newer slot, no slot, FEL script below and above the limit; P6 detects the chip and stays off on the emulator (no `cmd_ctrl`) | PASS, 8 of 8 sequences |
| `tests/linux-ubifs/` | QEMU: Debian's 6.12 kernel writes the root UBIFS through mlcguard on a simulated MLC NAND with the chip's geometry (8192-byte pages, 640-byte OOB, 3904 blocks), once with `unit_pages=2` (the board: 16384-byte unit, checked in the EC header Linux wrote) and once with `unit_pages=1`: clean install, upgrade followed by a reset, and power cuts at 5 upper-page and 5 lower-page positions of the upgrade. Each flash image is then booted by this U-Boot, the 2-page ones on `sandbox`, the 1-page ones on `sandbox-io1`: `l0` through `extlinux.conf` (clean), the new kernel after the journal replay in RAM (upgrade), a consistent kernel after every cut; each attach reports the unit of its image. Across, each clean image on the other build: refused at PEB 0, slot A | PASS, 26 of 26 |
| `tests/spl-rr/` | the SPL driver with P14, P18 and P17, P2's and P18's functions copied out of `spl_nand.c` and `board.c`, on the controller model of `equivalence/format` with a read-retry model of the chip (registers that survive resets, pages that decode only at level 0, a chip stuck until FFh, a transient fault) and an emulated AXP209 data buffer, over simulated resets ([README](tests/spl-rr/README.md)): the chip left at every level 0-7, worn pages, no copy at all, PMIC faults, another chip, an invalid table; and the control without P17 | PASS: 175 checks; control 108 checks (at levels 1-7 no copy without P17, as on the board) |
| `tests/equivalence/format/` | the drivers' own code (SPL reader with P14, U-Boot, Linux 6.12, the BSP driver, the image builder) on one register-level model of the NAND controller: can the boot ROM, the SPL, U-Boot and Linux read what the new stack writes; ECC limits; the SPL's fallback to copy B | PASS: 28 rows, 0 FAIL (3 differ from the BSP format without effect) |
| `tests/equivalence/hwinit/` | configuration, device tree and machine code of the SPL and U-Boot against the U-Boot that boots the boards today, function by function; R2: the shipped `ctnand-rr-bc` against `ctnand-rr` | PASS: no unexpected difference; DRAM, clock, PMIC, UART and pinmux code identical; R2: P9 adds only the boot counter, its PMIC bus helpers in U-Boot proper and a dead read of `gd->flags` in the SPL; P15 and P16: one option more (`MTD_UBI_MIN_IO_PAGES=2`) and UBI code in U-Boot proper, nothing in the SPL; P18: its options, the board hook, `nand_init()` and the loader, and the smaller pre-DRAM reserve (M2: the stack starts at 0x7b00); R1: the SPL differs from `ctnand` only by P17 (13 symbols, after DRAM init) |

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
commit into `dl/ctnand-qemu-rig`, with mlcguard at the pinned commit
7e6d7d4 (write units; the rig itself pins an older one) (about 20 MB of
further downloads; the build itself takes under a minute); the modules are
only ever loaded inside QEMU. A rig with an mlcguard without `unit_pages`
fails the test with a hint to rebuild it. simmlc models the pairing per
page, not the chip's couples, so a cut damages other pages than on the
chip; U-Boot's side does not depend on which ones. Without a rig (or
`QEMU_RIG` pointing to one) this one test is **skipped** and reported as
skipped; everything else runs from a fresh clone.

The two equivalence tests compare with the boot chain that is proven on the
boards. Its binaries are not public; what a fresh clone reproduces instead,
and what it skips, is in
[tests/equivalence/README.md](tests/equivalence/README.md).

`tests/qemu-leds/run.sh` (not part of `run-all.sh`) runs U-Boot proper of
`ctnand-rr-bc-dbg` on QEMU's A10 `cubieboard`, started as `sunxi-fel` starts
it, and checks the LED stages, the FEL script path and `tiny.scr`
([LED-CODES.md](LED-CODES.md), "Offline check").

### Hardware-only

Not covered by any test here:

- the sunxi NAND controller driver, its BCH engine and the scrambler; the
  emulator stores plain data, and only the DTB's ECC settings are checked;
- the SPL: loading by the BROM, the SPL NAND reader, the fallback of P2
  and P14 (bench tests T2, T3, T10); `tests/equivalence` runs the reader's
  code on a model of the controller and compares the hardware init with the
  proven SPL, which narrows this but does not replace the bench;
- P17 and P18 on the chip and the SoC (T19): the OTP read and level 0 in
  the SPL from a level a warm reset left, the AXP209 count of the SPL, the
  watchdog reset from the SPL and the jump into the boot ROM's FEL mode;
  `tests/spl-rr` runs the code on the controller model, and what a level
  does to the reads is the model's assumption;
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
- **FIT slots**: as in the [FIT slot contract](#fit-slot-contract), written
  by `ctnand-bootchain slot-sync`: one FIT per slot from the first good
  block of `boot-a` or `boot-b`, with the data inside the FDT (no
  `mkimage -E`), because U-Boot takes the size from the FDT header; sha256
  for kernel, ramdisk and FDT; kernel load and entry address 0x42000000;
  at most 48 MiB minus bad blocks; `/ctnand,generation` 1 to 65535, the
  slot written last with the higher one. `/chosen/bootargs` in the DTB,
  since U-Boot clears `bootargs`; a marker such as `ctnand.src=slot-a`
  there lets Linux see that it was started from a slot. The newer slot
  must always hold a kernel and initramfs that can mount the root through
  mlcguard (finding 4). `tests/bench/make-fit.sh` makes a FIT without a
  generation, for bench test T6 from RAM; in a slot it would count as
  generation 0.
- **Boot counter reset (P9: the shipped `ctnand-rr-bc`, and `ctnand-bc`)**:
  once the boot is complete, write 0 to AXP209 register 0x04:
  `i2cset -f -y 0 0x34 0x04 0` (`ctnand-bootchain bootcount-reset`).
  Otherwise the fourth start runs `altbootcmd`. The same write clears the
  count of the SPL's resets (P18, every board variant): without it, after 3
  SPL resets without a completed boot the next SPL that loads no copy
  enters FEL at once. FEL boots count too, so an
  installer started over FEL should clear it as well. Also needed: `extlinux-prev.conf` for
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
   fails. The board boots the newer slot until Linux has repaired the block through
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
12. **The slot order needs whole FITs.** The generation's value sits in
    the first page of a FIT, but its property name sits in the FDT strings
    block, which mkimage puts behind all image data, and the contract
    gives a slot a generation only if all of its FIT reads cleanly. So
    U-Boot reads both slots before it boots one. 2023.01's `fdt get value`
    prints a 4-byte value as a string when its bytes look like one, which
    is why the contract caps the generation at 65535 and U-Boot compares
    the bounds as fixed-width strings (`itest.s`).
13. **UBI's minimum I/O unit follows mlcguard's write unit (P15).** Once
    mlcguard programmed the chip's page couples as one 16384-byte page, the
    UBI on it had a 16384-byte unit, and U-Boot, which reads the raw
    blocks with 8192-byte pages, refused it at the first block ("bad VID
    header offset 16384, expected 8192", on the board): every boot would
    have gone to the slots. The unit is a format-time constant of the UBI,
    so U-Boot's must be built in, and `check-static.py` ties it to
    `unit_pages` of `layout.json`. The UBIFS superblock records the unit
    too, so offsets alone (`ubi part rootfs <offset>`) cannot do it.
14. **U-Boot read the whole VID header unit (P16).** 2023.01 (and
    2025.04) still read `vid_hdr_alsize` bytes for every VID header, which
    Linux stopped doing in v4.8. With a 2-page unit that is a second page
    per used block, up to 3 900 more page reads per boot on a full
    partition.
15. **The chip's read level survives warm resets (P17).** The H27UCG8T2ATR-BC
    keeps its read-retry registers through the watchdog, the reset pin and
    RESET; a reset while Linux read at a retry level left the chip there,
    and at level 1 the SPL read neither U-Boot copy and hung (bench board,
    2026-12-13). The SPL now writes level 0 before it reads U-Boot. The
    boot ROM, which runs before it, failed at levels 2 and 7; only a power
    cycle or a FEL-loaded U-Boot helps there.
16. **"Please RESET the board" was a dead end (P18)** on a headless board.
    The SPL now tries again, resets a bounded number of times, then waits in
    FEL. The 8 KiB pre-DRAM malloc area of the SPL was unused; its SRAM is
    the pre-DRAM stack's now, which P17 and P18 needed.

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

# Bench tests for the ctnand U-Boot

The hardware test plan for this build, derived from §12 of the
[bootloader design](https://github.com/Vicy-DE/cubietruck-nand/blob/main/designs/03-uboot-design.md).
None of it has been run yet. Off-hardware results (`README.md`, "Tests") are
referenced where they exist; the steps below cover only what needs the
board. Patch IDs (P1 ...) are those of `patches/series`.

Stage 1 is **non-destructive**: it runs from RAM over FEL on any board as
it is today (Allwinner BSP format, or an older NAND boot chain) and never
erases or programs the NAND. Stage 2 writes the NAND and is separated below.

## Rules for every test

- Start only binaries from `out/ctnand*/`. They contain P4 (read-only BBT)
  and mark every partition `ro`. Check that the banner's version equals the
  `version` line of that directory's `MANIFEST`. A U-Boot with
  `nand-on-flash-bbt` and without P4 writes a bad-block table into the last
  four blocks at its first NAND access (design §5.3).
- Capture the serial log of every run.
- Stopping autoboot: send the string `ctnand` (not any key) during
  "Autoboot in 1 s". Send it repeatedly from reset on; the UART FIFO keeps
  it. Ctrl-C does not interrupt a running bootcmd.
- Stage 1: never type `nand erase`, `nand write*`, `nand scrub`,
  `nand markbad`, `nand torture`, `ubi write`, `ubi create`, `ubi remove`.
  The partitions are `ro`, but the `nand` command works on the whole chip.
- Remove the SD card and USB sticks unless a step needs them. The rescue
  step boots from them.
- `$OUT` below is this repository's `out/` directory. Use `ctnand-rr`
  instead of `ctnand` if read-retry is under test, and `ctnand-rr-bc`, the
  variant that the package ships, for everything that the shipped boot
  chain does (boot counter, T7, T14).
- An installer or other program from RAM over FEL: README, "FEL boot"
  (`sunxi-fel -v uboot ... write 0x43100000 install.scr`). The script runs
  before U-Boot reads the NAND. With `ctnand-rr-bc` a FEL boot is counted
  like any start; the installer should clear the counter
  (`i2cset -f -y 0 0x34 0x04 0`).

## Without a serial console: where does a FEL start stop?

The debug builds `ctnand-rr-bc-dbg*` show the stage of U-Boot proper on the
four user LEDs, and `tiny.scr` answers on the LAN (DHCP, ping) and on USB
(fastboot) once U-Boot has reached the FEL script. Codes, commands and what
to run next: [LED-CODES.md](LED-CODES.md). These builds are RAM-only tools,
like the stage 1 tests; never write them to the NAND.

## Stage 1: FEL, RAM only, no NAND writes

Common start: board in FEL (FEL button), then
`sunxi-fel -v uboot $OUT/ctnand/u-boot-sunxi-with-spl.bin`, then stop
autoboot with `ctnand`.

Before and after every stage 1 session, record the CRC of the regions
that a misbehaving U-Boot would write first (BBT area, start of the UBI
area, slot A):

```
nand read 0x50000000 0x1ff800000 0x800000; crc32 0x50000000 0x800000
nand read 0x50000000 0x17800000 0x400000;  crc32 0x50000000 0x400000
nand read 0x50000000 boot-a 0x400000;      crc32 0x50000000 0x400000
```

Pass for the session: all three CRCs unchanged. On an MLC chip a re-read can
differ by corrected bitflips only if ECC fails; a CRC change after a
successful read means the content changed.

| ID | Test | Steps | Pass |
|---|---|---|---|
| T1 | NAND access, read-only BBT, no checkbad hack (P1, P4) | `version`; `nand info`; `mtdparts`; `nand bad`; then, on a board that already boots from NAND, read its existing chain by hand with that chain's offsets and sizes (`nand read` of DTB, kernel, initrd; `bootz`) | `nand info`: page 8192, OOB 640, erase 2 MiB, ECC 40 bits / 1024 B. `mtdparts`: the 7 partitions of README "Flash layout", every one with the read-only mask. On a board without a mainline BBT: "nand_bbt: no bad block table found, read-only: not creating one", `nand bad` lists only 0x1ff800000–0x1ffe00000 (reserved table area). No "Skipping bad block" while reading the existing chain. Kernel boots. Session CRCs unchanged. |
| T1a | Read-only UBI attach (P1, partitions `ro`) | `ubi part rootfs` | "MTD device N is write-protected, attach in read-only mode". On a BSP-format board the attach then fails (no UBI; about 3 900 lines "ubi_io_sync_erase: read-only mode"). Session CRCs unchanged. |
| T1b | Whole boot flow without a ctnand layout (dry run) | reset into FEL, start U-Boot again, do **not** stop autoboot; wait 3 minutes | log shows: "FIT slot boot-a not readable" and "boot-b not readable" (FDT_ERR_BADMAGIC), "FIT slot order boot-a boot-b", "FIT slot boot-a failed" / "boot-b failed", "trying removable media and network", the prompt, and after 120 s a reset (the board then boots its old chain or enters FEL). Session CRCs unchanged. |
| T2 | boot0 page format of the image builder vs what the BROM reads today | `KEEP_BUILD=1 ./build.sh ctnand`; build the reference with `build/ctnand/tools/sunxi-spl-image-builder -c 64/1024 -p 8192 -o 640 -u 1024 -e 0x200000 -s -b <SPL that is on flash> ref.bin` (if the SPL on the flash was written with 40/1024, use that; T2 settles which); `sunxi-fel write 0x51000000 ref.bin`; in U-Boot `nand read.raw 0x50000000 0 24`; per page `cmp.b` the first 1140 bytes (1024 data + 4 + 112 ECC) of `0x50000000 + n*0x2280` and `0x51000000 + n*0x2280` | only isolated bit flips differ. The rest of each page is random filler and is not compared. |
| T3 | SPL NAND path of this build, incl. P2 (needs P5) | `sunxi-fel spl $OUT/ctnand-t3/sunxi-spl.bin` (sunxi-fel times out, as the SPL does not return to FEL) | "Trying to boot from NAND", no "SPL: U-Boot copy at 0x800000 bad", the U-Boot in block 4 starts (its own banner). Note: on a board with another layout block 6 may hold something else than a U-Boot copy B; if block 4 were bad, the SPL would try that block. |
| T4 | Where the 2024/2025 FEL crash happens | as in the design, §3.1 (separate 2025.x builds, not made by `build.sh`) | stage identified |
| T5 | Read timing | `nand read 0x50000000 0x17800000 0x1000000` and `0x2800000` (16 and 40 MiB), timed from the timestamped serial log; then a loop of 64-byte reads over pages 0 and 2 of blocks 188–4091, where UBI's EC and VID headers are (`setenv i 0xbc; while itest ${i} -le 0xffb; do setexpr o ${i} * 0x200000; nand read 0x50000000 ${o} 0x40; setexpr o ${o} + 0x4000; nand read 0x50000000 ${o} 0x40; setexpr i ${i} + 1; done`). The serial output dominates; time 256 iterations and extrapolate, or redirect stdout if `nulldev` exists | numbers recorded. For scale, the emulator counts 3 951 page reads to attach the 3904-PEB partition with 40 PEBs in use (up to ~7 800 when every PEB is mapped; with P16 one page per VID header, also with the 2-page unit), ~1 000 to mount, ~4 000 for a 20 MiB initrd. |
| T6 | FIT slot path from RAM | `tests/bench/make-fit.sh <Debian vmlinuz> <Debian initrd> <Debian sun7i-a20-cubietruck.dtb> dl/ctnand-dt/ctnand.dtbo "root=... panic=10 ctnand.src=slot-a" slot.itb out/sandbox/mkimage`; `sunxi-fel write 0x50000000 slot.itb`; in U-Boot `setenv bootargs; bootm 0x50000000`; then a copy of `slot.itb` with one byte flipped in the initrd data | good FIT: hashes "sha256+ OK", kernel starts with the FIT's bootargs. Bad FIT: hash error, bootm returns to the prompt. Off-hardware: sandbox `slot-a-hash-mismatch`. |
| T7 | AXP209 data buffer for the boot counter (P9) | `i2c dev 0; i2c probe` (0x34); `i2c mw 0x34 0x04 0x5a; i2c md 0x34 0x04 2`; `reset` and read the register again (from Linux `i2cget -f -y 0 0x34 0x04`, or from a FEL-started U-Boot); power-cycle without battery, read; with battery, read | value survives the reset (needed by P9); power-cycle behaviour recorded. Also check that Linux's axp20x driver does not write 0x04/0x05. |
| T7b | Read-retry OTP table (P6) | FEL-start `$OUT/ctnand-rr/u-boot-sunxi-with-spl.bin`; compare the table P6 prints at probe (see `BENCH-TEST.md` of [ctnand-readretry](https://github.com/Vicy-DE/ctnand-readretry)) with the one the BSP driver logs on the same board | identical values; chip back at level 0 (P6's own checks) |

## Stage 2: writes the NAND (designated test board only)

> **Destructive.** These steps erase and program the NAND. Only on the
> designated test board, after the Linux side has migrated it: chip
> erased, BBT created by Linux, `rootfs-raw` with mlcguard, UBI and the
> root UBIFS. Never on a board in use before the procedure is proven.
> Keep the FEL recovery (design §8.3) at hand.

| ID | Test | Pass | Off-hardware counterpart |
|---|---|---|---|
| T8 | FEL-start `ctnand`: `ubi part rootfs`, `ubifsmount ubi0:rootfs`, `ubifsls /boot`, `load ubi 0 0x50000000 /boot/initrd.img-<ver>`, `crc32` compared with Linux's; time attach, mount and load; then `boot` | "attach in read-only mode", min. I/O 16384, VID header 16384, data offset 32768, LEB 2 064 384 (P15, mlcguard `unit_pages=2`); CRC equal; Debian boots from `l0`; times recorded | sandbox `normal`, `zstd-file-read`; linux-ubifs `io2-clean` |
| T9 | `ctnand-bootchain install`: U-Boot copies first (`u-boot.img` to blocks 4 and 6), each checked from a FEL-started U-Boot (`nand read` + `crc32`); SPL (`sunxi-spl-with-ecc.bin`) to block 3 only, raw read-back; T3 again; then blocks 2, 1, 0 | all read-backs clean; first cold boot from NAND reaches Debian | none (SPL and BROM are hardware-only) |
| T10 | Fault injection, one at a time: erase block 4 → SPL uses block 6; truncated image in block 4 → CRC fallback ("U-Boot copy at 0x800000 bad"); one page of block 4 rewritten raw with more than 40 flipped bits in one 1 KiB ECC step (`nand read.raw`, flip, `nand erase` + `nand write.raw` of the block from a FEL-started U-Boot) → SPL uses block 6, with no hang (P14); truncate `vmlinuz` of `l0` → `l1` boots; delete `extlinux.conf` → the slot with the higher generation ("FIT slot order" names it); corrupt that slot → the other one; `ctnand-bootchain slot-sync` after a kernel change, then delete `extlinux.conf` again → the slot just written (its generation is now the higher one); erase SPL block 0 → BROM uses block 1; both slots erased and no label → rescue media, then reset after 120 s | each fallback seen on serial, board boots | sandbox: all of the U-Boot-side rows (README "Boot flow" table); the SPL rows on a controller model only (equivalence/format `E4`, `R2`), the BROM row is hardware-only |
| T11 | Power cuts during root writes (100, random) | board reaches a running kernel every time; count of slot boots and of Linux mount failures recorded | linux-ubifs: upper-page cut → slot A (mount fails at the damaged lower page), lower-page cut and reset → `l0` with journal replay |
| T12 | Power cut at 20 points during `ctnand-bootchain install` and 20 during `ctnand-slot-sync` | boots every time; rerun completes | none |
| T13 | Real `apt upgrade` with a kernel bump, twice; one `apt autoremove`. Check that the generated `extlinux.conf` has `prompt 0` after `menu title` | new kernel boots from `l0` without a menu prompt; slots follow | sandbox `serial-noise`, linux-ubifs `upgrade-unclean` |
| T14 | Bad kernels: initrd without the NAND module, forced panic | without P9: manual recovery works; with P9 (`ctnand-bc`): the slot with the higher generation after 3 resets | sandbox `altbootcmd-*` (script only) |
| T15 | BROM probe points: `tests/bench/brom-probe/probe.py` (marker stubs at chosen blocks and pages, erased or damaged copies before them) | recorded; FEL recovers either way. **Done 2026-12-12, see "Bench record" below** | none |
| T16 | U-Boot write path diagnosis in one `bootenv` block (special build with that partition writable) | cause of the old `-5` known (informative) | none |
| T17 | Read-retry: read all of `rootfs` with ECC in `ctnand` and `ctnand-rr`, count uncorrectable pages; warm reset after a retry, SPL still loads | P6 never worse; level 0 restored | none |
| T18 | Soak: 200 cold boots, `ctnand-bootscrub` census before and after | no copy needs a rewrite; flip counts flat | none |
| T19 | The SPL with the chip left at a read-retry level (P17), and its way out when no U-Boot copy loads (P18): procedure below | from every level at which the boot ROM loads the SPL: "SPL: NAND read-retry level 0", copy A, Linux; no copy: 3 counted resets, then FEL | tests/spl-rr (every level, the dead end, PMIC faults; the boot ROM is not modelled) |

## T19: the SPL at a read-retry level (P17) and its dead end (P18)

Measured before P17 on the bench board (2026-12-13, 15 warm resets, the
level left behind read over FEL first): level 0 booted 4 of 4; level 1
booted 1 of 2, in the other case the SPL read neither copy ("SPL: U-Boot
copy at 0x800000 bad (-74), trying 0xc00000" ... "Please RESET the board")
and stayed there; levels 3 and 4 booted 4 of 4; at level 2 (3 of 3) and in
one of two cases at level 7 the boot ROM did not load the SPL and entered
FEL. T19 shows that from the SPL on every level boots, and that the SPL no
longer stops when no copy loads. **The boot ROM failures at levels 2 and 7
happen before the SPL and are not fixed by this build**: there FEL is the
expected result, as before.

Preconditions (stage 2: the SPL of this build is on the NAND):

- `u-boot-cubietruck-nand` built from this repository (variant
  `ctnand-rr-bc`) written with `ctnand-bootchain install`: SPL in blocks
  0-3, U-Boot copies in blocks 4 and 6. The SPL banner and the U-Boot
  banner show the `version` of `out/ctnand-rr-bc/MANIFEST`.
- The serial console logged (the bench's `uart-all.log`), the ESP32 rig
  (reset; FEL button, rig pin 23), FEL recovery at hand
  (`fel/fel-install.sh --uboot-only` of ctnand-debian).
- Linux with ctnand_rr 0.2; `D=/sys/kernel/debug/ctnand_rr`.
- The bench's tools in the handoff directory:
  `scratch/freeze-2026-12-12/tools/fel-nandstate.py --rr` (reads the eight
  registers through FEL after `FFh`, which does not change them, and names
  the row of the bench board's table; never use `--unsafe-set`) and
  `scratch/freeze-2026-12-12/tools/wdt-level.sh N` (N cycles of a read
  storm on `mtd0`, a hardware watchdog expiry with FEL held, the level read
  over FEL, then a plain reset).
- Nothing writes the NAND during a cycle; `sync` before every event.

**T19a, one level at a time** (deterministic). For L = 1, 2 and 7 first
(the levels that failed), then 3, 4, 5, 6; three cycles at L = 1:

```sh
modprobe -r ctnand_rr; modprobe ctnand_rr probe_only=1
echo L > $D/force_level
nanddump -q -l 8192 -f /dev/null /dev/mtd1   # one read at level L: the chip uses it now
sync
# PC: hold FEL (rig pin 23) through the expiry, as wdt-level.sh does; then
bash /root/ctnand-hwtest/setup.sh watchdog off
systemd-run --quiet --unit=wdt-expire sh -c 'exec 3>/dev/watchdog0; echo 1 >&3; sleep 600'
```

The hardware watchdog expires without any software running before the
reset (no restart handler, no emergency restore), so the chip keeps level
L. In FEL: `python3 scratch/freeze-2026-12-12/tools/fel-nandstate.py --rr`
must name level L (otherwise the cycle did not set up what it tests: repeat
it). Release FEL, plain rig reset, read the console.

Expected wherever the boot ROM loads the SPL:

```
U-Boot SPL 2023.01-ctnand-<id> (...)
...
Trying to boot from NAND
SPL: NAND read-retry level 0
U-Boot 2023.01-ctnand-<id> (...)
...
nand: H27UCG8T2ATR read-retry enabled (OTP copy 0, intact ff)
```

then Debian. None of "SPL: U-Boot copy at 0x800000 bad", "SPL: NAND reset,
trying again", "SPL: no U-Boot loaded", "Please RESET the board". At L = 2
and 7 the boot ROM may enter FEL instead (no SPL banner, `lsusb` 1f3a:efe8):
record it, recover with `fel-install.sh --uboot-only` and a plain reset, as
before. Record per cycle: L, the level read over FEL, SPL banner, the
read-retry line of the SPL, Linux reached.

**T19b, random levels** (the incident's load). ctnand_rr 0.2 no longer
retries in the boot0 area, so the storm of `wdt-level.sh` on `mtd0` leaves
level 0 unless the module is loaded with `boot_blocks=0`:
`modprobe -r ctnand_rr; modprobe ctnand_rr boot_blocks=0`, then
`scratch/freeze-2026-12-12/tools/wdt-level.sh 10`. Its log shows the level
of each cycle and "plain rig reset: SPL banner 1 (boots)" or "SPL banner 0"
(the boot ROM entered FEL; the script recovers it). The script counts SPL
banners only: check in `uart-all.log` that every cycle with a banner has
"SPL: NAND read-retry level 0" and reached Linux. Afterwards load the
module as the product does (`modprobe -r ctnand_rr; modprobe ctnand_rr`).

**Pass (T19a, T19b):** every reset that shows an SPL banner ends in Linux,
with "SPL: NAND read-retry level 0" and no copy reported bad, at every level
reached, at least three times at level 1. STOP if the SPL prints
"SPL: NAND read-retry off (<errno>)", reports a copy bad, or stops; keep the
log, recover with `fel-install.sh --uboot-only`, report.

**T19c, the dead end** (destructive: both U-Boot copies are erased; the
designated test board only). From a FEL-started `ctnand-rr-bc` U-Boot
(stage 1 common start, autoboot stopped with `ctnand`):

```
nand erase 0x800000 0x200000
nand erase 0xc00000 0x200000
i2c dev 0
i2c mw 0x34 0x04 0
i2c md 0x34 0x04 2
reset
```

Expected on the console: SPL banner, "SPL: NAND read-retry level 0", "SPL:
U-Boot copy at 0x800000 bad (...), trying 0xc00000", "SPL: NAND reset,
trying again", the read-retry line and both copies again, "SPL: no U-Boot
loaded, reset 1 of 3"; about half a second later (the watchdog) the next
SPL banner, "reset 2 of 3", "reset 3 of 3"; then "SPL: no U-Boot loaded,
entering FEL" and, within seconds, `lsusb` 1f3a:efe8. One more plain reset:
straight to "entering FEL" (no reset: the count is 3). Then
`sunxi-fel -v uboot $OUT/ctnand-rr-bc/u-boot-sunxi-with-spl.bin`, stop
autoboot, `i2c md 0x34 0x04 2` shows `04 bc` (three SPL resets and this FEL
start, which P9 counts). Restore the copies (`ctnand-bootchain install` from
Linux booted over FEL, or `nand write` of `u-boot.img` to 0x800000 and
0xc00000 from this U-Boot and a `crc32` check of both), `i2c mw 0x34 0x04
0`, plain reset: normal boot.

Pass: exactly three resets, each counted, then FEL, and FEL works (USB);
never "Please RESET the board". STOP if the SPL resets more than three times
in a row, or hangs without FEL. Off-hardware counterpart: tests/spl-rr,
"no copy loads" and the PMIC rows.


## Bench record 2026-12-12: UBI with a 2-page minimum I/O unit (T8, attach part)

Board #1 (H27UCG8T2ATR-BC), FEL boot, a FEL script that runs `ubi part
rootfs`, `ubifsmount ubi0:rootfs`, `ubifsls /`. On the NAND: the UBI that
Linux had written through mlcguard with `unit_pages=2` (8000 test files).

- `ctnand-rr-bc` without P15 (2023.01-ctnand-eadc308e, the U-Boot of
  u-boot-cubietruck-nand 2023.01+ctnand2-1): "MTD device 7 is
  write-protected, attach in read-only mode", then "validate_ec_hdr: bad
  VID header offset 16384, expected 8192", "validation failed for PEB 0",
  attach failed within a second; `ctnand_fs` would go on to the slots.
- `ctnand-rr-bc` with an experimental version of P15
  (`CONFIG_MTD_UBI_MIN_IO_PAGES=2`, without the forced read-only attach and
  without P16): read-only attach, "min./max. I/O unit sizes:
  16384/16384, sub-page size 16384", "VID header offset: 16384 (aligned
  16384), data offset: 32768", LEB 2 064 384, 3 901 good PEBs, 3 bad,
  0 corrupted; `ubifsmount` OK; `ubifsls /` lists the test directories.

Open: T8 with the released P15 and P16 (`ctnand-rr-bc` of
u-boot-cubietruck-nand 2023.01+ctnand3-1), the boot of `l0` and the times.

## Bench record 2026-12-12: boot ROM and the SPL copies (T2, T15, B-SPL64, B-SPLTAIL)

Board: Cubietruck with H27UCG8T2ATR-BC, sacrificial. It no longer booted
from NAND (FEL at every power-on, UART silent). All NAND access from a
FEL-started `ctnand-rr-bc` U-Boot: `nand read.raw`, `nand erase`, `nand
write.raw.noverify` (`nand write.raw` aborts on this MLC: its raw read-back
compare fails on single flipped bits). Tools: `tests/bench/brom-probe/`.

**Cause (T2).** Raw dumps of 24 pages of blocks 0, 1 and 2, taken before
any write, decoded with `boot0-decode` (seed 0x4a80, BCH-64 over 1 KiB +
4 B, one codeword per page): the SPL written in July by the BSP writer
("U-Boot SPL 2023.01 (Jul 06 2026 - 22:17:29 +0200)", one copy at page 0
of each block, rest of the page and of the block erased). The format is
the one the image builder makes. Flipped bits per page against the
re-encoded July SPL:

| Block | pages 0-23 |
|---|---|
| 0 | 5 0 20 1 11 2 4 1 37 14 13 0 18 4 33 3 20 8 0 0 **123** 32 0 0 |
| 1 | 6 0 13 3 14 11 7 1 24 18 3 1 21 10 38 1 20 10 0 0 **141** 47 0 0 |
| 2 | 6 0 14 1 21 7 26 4 34 15 26 2 35 24 **101** 6 44 23 0 0 **294** **92** 0 0 |

Page 20 is beyond BCH-64 in every block, so the eGON checksum fails
(stored 0xb1b4e7c3, computed 0xb1be13f1 in block 0) and the ROM rejects
every copy. No chip lock or parameter is involved: P6 and ctnand_rr only
send FFh, 36h/16h (volatile registers), 17h/04h/19h, 00h/30h and 38h, and
the same chip took and booted a fresh image.

**Fix on the board.** `out/ctnand-rr-bc/sunxi-spl-with-ecc.bin` (builder
arguments `-c 64/1024 -p 8192 -o 640 -u 1024 -e 0x200000 -s -b`, unchanged)
written raw: first to block 0 page 0 (boots: SPL banner after a reset and
after three power cycles), finally as ctnand-bootchain 1.3.0 writes it: 16
copies at pages 0, 64, 128, 192 of blocks 0-3, each followed by 8 filler
pages. Worst page of the 8 copies in blocks 0 and 1 after the write: 5
flipped bits. Reset (U-Boot `reset`, and the reset line): "U-Boot SPL
2023.01-ctnand-eadc308e", "Trying to boot from NAND"; then "SPL: failed to
boot from all boot devices", as blocks 4 and 6 hold no U-Boot yet.

**Search order of the boot ROM (T15, B-SPL64).** Marker stubs, one per
position, each run started by `reset` in U-Boot:

| Run | NAND content | Started |
|---|---|---|
| t1 | stubs at pages 0, 64, 128, 192 of blocks 0-3 | block 0 page 0 |
| t2 | block 0: 64, 128, 192 only | block 0 page 64 |
| t3 | block 0: 128, 192 only | block 0 page 128 |
| t4 | block 0: 192 only | block 0 page 192 |
| t5 | block 0 erased | block 1 page 0 |
| t6-t8 | blocks 0 and 1 erased; blocks 2, 3 full, then erased one by one | FEL |
| c1 | block 0: page 0 with a wrong eGON checksum (ECC valid), 64 and 128 valid | block 0 page 64 |
| c2 | block 0: copy at 0 with 200 flipped bits in page 20 | block 0 page 64 |
| c3 | block 0: copy at 0 with 200 flipped bits in page 0 | block 0 page 64 |
| c4 | block 0: all four copies damaged in page 20; block 1 valid | block 1 page 0 |
| d1 | block 0 erased; block 1: 0 damaged in page 20, 64 wrong checksum, 128 and 192 valid | block 1 page 128 |
| d1b | block 0 erased; block 1: 192 only | block 1 page 192 |
| d2 | page 0 of blocks 0 and 1 damaged in page 20; valid stubs at 0 and 64 of blocks 2 and 3 | FEL |
| d3 | stubs only at block 0 pages 24, 96 and block 1 page 32 (blocks 2, 3 as in d2) | FEL |

The ROM reads pages 0, 64, 128, 192 of block 0, then of block 1, and
starts the first copy with good ECC and eGON checksum. It skips erased,
uncorrectable and checksum-failing copies. It never reads blocks 2 and 3
(T9's "SPL to block 3 only" therefore cannot show a cold boot; d2 is the
state of this board in the morning: old copies in 0-2, a fresh one in 3).
Not tested: a block marked bad.

**Tail of a copy (B-SPLTAIL).** The pages that fail first (20, 21) are the
last programmed ones before the erased rest of the block. Eight fresh
copies in blocks 2 and 3, alternating without and with 8 programmed pages
after the copy; flipped bits in pages 20/21 right after the write and 12
minutes later: without 6/2, 4/3, 7/3, 9/3 then 8/2, 8/5, 8/4, 9/3; with
1/0, 2/0, 2/0, 2/0 then 1/1, 2/0, 2/0, 0/0 (all other pages 0-6 in both
groups). The copy written to block 0 without filler had 27 in page 20
after 36 minutes. ctnand-bootchain 1.3.0 therefore writes filler pages
after each copy (`SPL_TAIL_PAGES`). Open: the decay over weeks with the
filler.

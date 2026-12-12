# LED codes of the debug builds

For the four debug variants `ctnand-rr-bc-dbg*` only (`./build.sh
ctnand-rr-bc-dbg ...`, outputs in `out/<variant>/`). They show how far U-Boot
proper gets on a board **without a serial console**. Never write them to the
NAND and never ship them: on a fatal error they stop and blink instead of
resetting the board.

## Reading the LEDs

The four user LEDs show a number from 0 to 15. Add the values of the LEDs
that are on:

| LED | pin | value |
|---|---|---|
| blue | PH21 | 1 |
| orange | PH20 | 2 |
| white | PH11 | 4 |
| green | PH7 | 8 |

U-Boot writes the code when it reaches a stage. If it stops, **the code
stays on**. The table is in boot order; "x" = LED on.

| code | green | white | orange | blue | reached | if it stays like this, U-Boot stopped in |
|---|---|---|---|---|---|---|
| 0 | | | | | nothing | before U-Boot proper's first C function: the start over FEL, the image at 0x4A000000, or the CPU crashed at once (see "Code 0") |
| 1 | | | | x | U-Boot proper entered (`board_init_f`) | the init before relocation: DRAM size probe, timer, serial, early driver model, relocation |
| 2 | | | x | | relocated (`board_init_r`) | caches/MMU, malloc, driver model, `board_init` (I2C pins, SATA and MAC power), serial, watchdog |
| 3 | | | x | x | NAND probe starts (`nand_init`) | NAND controller reset, chip reset, READ ID, chip identification, before P6 |
| 10 | x | | x | | P6: read-retry OTP read starts | the OTP read of the Hynix read-retry table or the level-0 write (P6) |
| 11 | x | | x | x | P6 done | the rest of the chip identification (`nand_scan_ident`) |
| 12 | x | x | | | chip identified | NAND timings, ECC set-up, `nand_scan_tail`, registration |
| 4 | | x | | | NAND probe done | MMC, environment, console, FEL detection (`misc_init_r`), USB gadget (MUSB) probe, Ethernet (GMAC, PHY) |
| 5 | | x | | x | `main_loop` | (passes at once) |
| 6 | | x | x | | preboot starts | `usb start` |
| 7 | | x | x | x | preboot done | (passes at once to the boot counter) |
| 13 | x | x | | x | P9: AXP209 read | the driver-model probe of I2C0 and the AXP209, or the register reads 0x05/0x04; comes twice (the counter is read twice) |
| 14 | x | x | x | | P9: AXP209 write | writing the count to 0x04/0x05 |
| 8 | x | | | | boot counter done | the 1-second autoboot delay (`Autoboot in 1 s`); stays on if the autoboot was stopped |
| 9 | x | | | x | `bootcmd` (or `altbootcmd`) runs | `ctnand_fs` / `bootcmd_fel` before the script; stays on if the FEL script was **not** sourced (see "Code 9") |
| 15 | x | x | x | x | the FEL script is being sourced | the script; from here on the script drives the LEDs |

Order of a good run, a few seconds in all:
`1 2 3 10 11 12 4 5 6 7 13 14 13 8 9 15`.
The isolation builds skip what they leave out (table below).

**Blinking** (the code, then dark, twice a second): U-Boot stopped in
`hang()` or `panic()` after the stage that blinks: an init step returned an
error, or a CPU exception (data abort, undefined instruction). The
production build would reset the board there instead.

**15 means the script was reached.** The FEL script runs only after 15, and
`tiny.scr` (below) and the installer's `boot.scr` only switch LEDs on that are
already on. So all four on = U-Boot got as far as the script. Whether the
script then works shows on the LAN (DHCP/ARP) and on USB (fastboot).

### Code 0

Nothing lit at all. U-Boot proper never got to `board_init_f`, or the board
was reset by something. Check:
- `sunxi-fel` printed `Starting U-Boot (0x4A000000).`;
- the files written after `uboot` do not overlap U-Boot at 0x4A000000:
  the initrd at 0x43400000 must be smaller than 108 MiB (0x6C00000), the
  zImage at 0x42000000 smaller than 16 MiB, the DTB at 0x43000000 smaller
  than 1 MiB (the script follows at 0x43100000);
- whether the board is still in FEL (`sunxi-fel version`) or has booted
  its old system from the NAND.

### Code 9

U-Boot runs `bootcmd`, but `bootcmd_fel` did not source a script:
`fel_booted` or `fel_scriptaddr` was not set, or the script image at
0x43100000 is bad (header or data CRC). U-Boot then goes on to the NAND
(read-only UBI attach on a board in the BSP format: minutes), the FIT slots,
and the rescue targets. Their `dhcp` is the first network traffic.

## The variants

| variant | change against the shipped `ctnand-rr-bc` | LED sequence |
|---|---|---|
| `ctnand-rr-bc-dbg` | the LED stages only | `1 2 3 10 11 12 4 5 6 7 13 14 13 8 9 15` |
| `ctnand-rr-bc-dbg-norr` | + P6 read-retry set-up off: no OTP read, no set-parameter command to the chip (P6's other changes stay) | no 10, 11 |
| `ctnand-rr-bc-dbg-nobc` | + boot counter (P9) off: no I2C, no AXP209 access in U-Boot proper, no `altbootcmd` | no 13, 14 |
| `ctnand-rr-bc-dbg-nopreboot` | + no preboot: no `usb start` | 6 and 7 at once |
| `ctnand-rr-bc-dbg-quiet` | the LED stages without the `ctnand-dbg: LED stage` console lines, so the boot has the timing of `ctnand-rr-bc` | as `ctnand-rr-bc-dbg` |

The SPL of each is the one of `ctnand-rr-bc` (`-nobc`: the one of
`ctnand-rr`), byte for byte apart from the version string. Each `out/`
directory also holds a `tiny.scr` (see below).

What to run next:

| `ctnand-rr-bc-dbg` stops at | likely cause | confirm with (must reach 15) |
|---|---|---|
| 10 or 11 | P6, read-retry OTP access | `-norr` |
| 13 or 14 | P9, I2C / AXP209 in U-Boot proper | `-nobc` |
| 6 | preboot `usb start` | `-nopreboot` |
| 3, 12, 4 | NAND probe or init that the patches do not change | `-norr`; then `pristine`-like tests |
| 1 or 2 | init before the NAND (hardware, DRAM, relocation) | not a ctnand patch |
| 0 | start over FEL (see "Code 0") | |
| 8 | autoboot stopped (the string `ctnand` on the UART) | |
| 9 | no FEL script (see "Code 9") | |

## When `ctnand-rr-bc` stays dark but `ctnand-rr-bc-dbg` works

The debug build differs from `ctnand-rr-bc` only by the LED writes, the
console lines at each stage (a delay of up to a few ms each, also right
before the read-retry OTP sequence and around `usb start`), 464 bytes more
code (everything after it moves; the linker lists and the DTB alignment
stay the same), and blinking instead of a reset on panic. In this order:

1. `ctnand-rr-bc` with `tiny.scr` in the board state in which the debug build
   worked. It works: the failure depends on the state the board was in
   (the first FEL boot after the old system ran, or after a hang). It stays
   dark: the binary makes the difference, go on with 2.
2. `ctnand-rr-bc-dbg-quiet`. It stays dark (and shows where): the console
   delays of the debug build hide a timing fault. It works: the LED writes
   or the code layout hide it.

The boot counter in AXP209 register 0x04 records whether a dark run got as
far as P9: every start of `ctnand-rr-bc` or of a debug build with the
counter adds 1 at stage 14 (with the magic 0xbc in 0x05); `-nobc` does not
touch it. A dark run that left 0x04 unchanged stopped before stage 14.

## Quick test: U-Boot only, `tiny.scr`

Make the script for your bench once, with the address of the PC that
watches the LAN (`<PC-IP>`):

```
make tiny BEACON_IP=<PC-IP>        # out/tiny.scr
```

(or `tests/bench/mk-tiny.sh <PC-IP> <file>`; `BEACON_IP=<PC-IP> ./build.sh
...` puts it into the `out/` directories of the debug variants, which
otherwise hold one with the placeholder 192.0.2.1). Board in FEL, then:

```
sunxi-fel -v -p uboot out/ctnand-rr-bc-dbg/u-boot-sunxi-with-spl.bin \
    write 0x43100000 out/tiny.scr
```

`tiny.scr` (source `tests/bench/tiny.cmd`, `mkimage -T script`):

1. switches all four LEDs on;
2. `dhcp`, then `ping <PC-IP>`: DHCP DISCOVER and an ARP request on the LAN;
3. `fastboot usb 0`: the PC sees USB device `1f3a:1010` on the OTG port;
   `fastboot devices`, `fastboot getvar version-bootloader` (the U-Boot
   version), `fastboot reboot` (resets the board);
4. after `fastboot continue` (or if fastboot fails): stays idle, all LEDs
   on, and does not touch the NAND.

Every FEL boot counts in the AXP209 (P9). After three FEL boots without
clearing the counter, `altbootcmd` runs instead of `bootcmd`; it runs the
FEL script first as well, so the LEDs end the same way.

## Offline check

`tests/qemu-leds/run.sh [variant]` runs U-Boot proper of a debug variant
(rebuilt with LPAE off; the only change) on QEMU's `cubieboard` (A10),
started as `sunxi-fel` starts it, with `tiny.scr`. It checks the stage order
on the console and, with a QEMU plugin (`QEMU_PLUGIN_H` = the `qemu-plugin.h`
of the installed QEMU's plugin API), every LED register write: `1 2 3 4 5 6 7
13 14 13 8 9 15` (QEMU has no NAND controller, so no 10, 11, 12; `-nobc`
without 13 and 14), then the script's lines; and that a CPU exception
blinks. All four variants pass (QEMU 10.2.1). Not covered by QEMU: the NAND
chip (P6, stages 10 to 12), the GMAC, the USB gadget, the real TWI/AXP209.

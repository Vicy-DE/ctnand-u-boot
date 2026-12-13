#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
#
# Off-hardware check of the debug LED stages (LED-CODES.md): U-Boot proper of
# ctnand-rr-bc-dbg on QEMU's "cubieboard" (Allwinner A10, Cortex-A8). The A8
# has no LPAE, so the build tree is rebuilt with CONFIG_ARMV7_LPAE off;
# nothing else changes. U-Boot is started as sunxi-fel starts it: SPL header
# in SRAM with "eGON.FEL" and the script address 0x43100000, U-Boot at
# 0x4a000000, tiny.scr at 0x43100000. QEMU's A10 has the A20's UART0, timer,
# clock unit, I2C0 with an AXP209, USB hosts and SRAM; it has no NAND
# controller, no GMAC, no USB gadget and no PIO (writes are dropped, reads
# give 0).
#
# Checks:
#  1. console: the stages 3 4 5 6 7 13 14 13 8 9 15 in this order (1 and 2
#     print nothing; 10-12 need a NAND chip), FEL boot detected, tiny.scr runs
#     to its idle loop, and nothing touches the NAND after it;
#  2. with the QEMU plugin pioh.c (QEMU_PLUGIN_H = qemu-plugin.h of this
#     QEMU's plugin API): every write to the port H registers; the LED codes
#     are 1 2 3 4 5 6 7 13 14 13 8 9 15, each written as one DATA write with
#     only the LED bits, then the four expected pin-function writes;
#  3. with the plugin: a CPU exception in a script blinks the LEDs.
#
# usage: tests/qemu-leds/run.sh [variant]   a ctnand-rr-bc-dbg* variant, default
#        ctnand-rr-bc-dbg; exit 0 pass, 1 fail, 77 skipped
# Environment: OUT (compared with this build if it has the variant), TEST_WORK,
# QEMU_PLUGIN_H, CROSS_COMPILE, and those of build.sh.
set -uo pipefail
UB=$(cd "$(dirname "$0")/../.." && pwd)
HERE=$UB/tests/qemu-leds
V=${1:-ctnand-rr-bc-dbg}
W=${TEST_WORK:-$UB/tests/work}/qemu-leds/$V
CROSS_COMPILE=${CROSS_COMPILE:-arm-linux-gnueabihf-}

skip() { echo "SKIP  $*"; exit 77; }
fail() { echo "FAIL  $*"; exit 1; }

case $V in ctnand-rr-bc-dbg|ctnand-rr-bc-dbg-norr|ctnand-rr-bc-dbg-nobc|ctnand-rr-bc-dbg-nopreboot|ctnand-rr-bc-dbg-quiet) ;;
*) echo "usage: $0 [ctnand-rr-bc-dbg[-norr|-nobc|-nopreboot|-quiet]]" >&2; exit 2 ;; esac
command -v qemu-system-arm >/dev/null || skip "qemu-system-arm not found"
qemu-system-arm -M help | grep -q '^cubieboard ' || skip "QEMU has no cubieboard machine"

rm -rf "$W"
mkdir -p "$W"

# --- build: the debug variant, kept tree, then the same tree without LPAE ----
# tiny.scr with the placeholder address, whatever BEACON_IP is set to here
BEACON_IP=192.0.2.1 KEEP_BUILD=1 OUT="$W/out" WORK="$W/build" "$UB/build.sh" "$V" > "$W/build.log" 2>&1 \
	|| fail "build of $V, see $W/build.log"
T=$W/build/$V
REF=${OUT:-$UB/out}
if [ -f "$REF/$V/u-boot-sunxi-with-spl.bin" ]; then
	cmp -s "$W/out/$V/u-boot-sunxi-with-spl.bin" "$REF/$V/u-boot-sunxi-with-spl.bin" \
		|| fail "this build of $V differs from $REF/$V (stale?)"
	echo "PASS  the tested tree builds out/$V byte for byte"
fi
cp "$T/.config" "$W/config.board"
(cd "$T" && ./scripts/config --disable ARMV7_LPAE &&
	make -s CROSS_COMPILE="$CROSS_COMPILE" olddefconfig &&
	make -s CROSS_COMPILE="$CROSS_COMPILE" LOCALVERSION=-ctnand-qemu-leds CONFIG_PYLIBFDT= \
		-j"$(nproc)" u-boot-dtb.bin) > "$W/build-qemu.log" 2>&1 \
	|| fail "QEMU build (LPAE off), see $W/build-qemu.log"
d=$(diff "$W/config.board" "$T/.config" | grep '^[<>]' | sort)
[ "$d" = "$(printf '%s\n%s' '< CONFIG_ARMV7_LPAE=y' '> # CONFIG_ARMV7_LPAE is not set')" ] \
	|| fail "the QEMU build differs in more than ARMV7_LPAE: $d"
echo "PASS  QEMU build = board build with only CONFIG_ARMV7_LPAE off"

# mk-tiny.sh: the given address replaces the placeholder; a malformed one is refused
MKIMAGE="$T/tools/mkimage" "$UB/tests/bench/mk-tiny.sh" 198.51.100.7 "$W/tiny-test.scr" \
	|| fail "mk-tiny.sh 198.51.100.7"
grep -aq "setenv beacon_ip 198.51.100.7" "$W/tiny-test.scr" && ! grep -aq "192.0.2.1" "$W/tiny-test.scr" \
	&& "$T/tools/mkimage" -l "$W/tiny-test.scr" | grep -q "Script" \
	|| fail "mk-tiny.sh: tiny-test.scr is not a script image pinging 198.51.100.7"
! MKIMAGE="$T/tools/mkimage" "$UB/tests/bench/mk-tiny.sh" 300.1.2.3 "$W/bad.scr" 2>/dev/null \
	|| fail "mk-tiny.sh accepted 300.1.2.3"
echo "PASS  mk-tiny.sh: script image with the given address, a malformed one refused"

# --- inputs: FEL-style SPL header, scripts ------------------------------------
python3 - "$W/out/$V/sunxi-spl.bin" "$W/splhdr.bin" <<'EOF'
import struct, sys
h = bytearray(open(sys.argv[1], "rb").read()[:0x60])
h[4:12] = b"eGON.FEL"                       # what the sunxi-fel thunk leaves
struct.pack_into("<II", h, 0x18, 0x43100000, 0)  # fel_script_address, uEnv length
open(sys.argv[2], "wb").write(h)
EOF
printf 'echo "qemu-leds: CPU exception next"\nmw.l 0x44000000 0xe7f000f0\ngo 0x44000000\n' > "$W/exc.cmd"
"$T/tools/mkimage" -A arm -O linux -T script -C none -n exc -d "$W/exc.cmd" "$W/exc.scr" >/dev/null

plugin=
if [ -n "${QEMU_PLUGIN_H:-}" ] && [ -f "$QEMU_PLUGIN_H" ] && command -v gcc >/dev/null; then
	mkdir -p "$W/inc"
	cp "$QEMU_PLUGIN_H" "$W/inc/qemu-plugin.h"
	if ! echo '#include <glib.h>' | gcc -E -x c - $(pkg-config --cflags glib-2.0 2>/dev/null) >/dev/null 2>&1; then
		# the header needs only the names of two glib types
		printf 'typedef struct _GArray GArray;\ntypedef struct _GByteArray GByteArray;\n' > "$W/inc/glib.h"
	fi
	gcc -O2 -shared -fPIC -I"$W/inc" $(pkg-config --cflags glib-2.0 2>/dev/null) \
		-o "$W/libpioh.so" "$HERE/pioh.c" > "$W/plugin.log" 2>&1 && plugin=$W/libpioh.so
	[ -n "$plugin" ] || echo "note  plugin did not build ($W/plugin.log): register checks skipped"
else
	echo "note  QEMU_PLUGIN_H not set: register checks (2, 3) skipped"
fi

# run <tag> <script> <seconds> <stop-regex>: until the regex is on the console
run() {
	local tag=$1 scr=$2 secs=$3 stop=$4 i pid
	local -a pl=()
	[ -z "$plugin" ] || pl=(-plugin "$plugin" -d plugin -D "$W/$tag.plugin")
	qemu-system-arm -M cubieboard -m 1G -nographic -monitor none \
		-serial file:"$W/$tag.serial" "${pl[@]}" \
		-device loader,file="$W/splhdr.bin",addr=0x0,force-raw=on \
		-device loader,file="$scr",addr=0x43100000,force-raw=on \
		-device loader,file="$T/u-boot-dtb.bin",addr=0x4a000000,force-raw=on \
		-device loader,addr=0x4a000000,cpu-num=0 </dev/null >/dev/null 2>"$W/$tag.stderr" &
	pid=$!
	for ((i = 0; i < secs; i++)); do
		sleep 1
		kill -0 "$pid" 2>/dev/null || break
		if grep -aqE "$stop" "$W/$tag.serial" 2>/dev/null; then sleep 3; break; fi
	done
	kill "$pid" 2>/dev/null
	wait "$pid" 2>/dev/null
	grep -aqE "$stop" "$W/$tag.serial" || fail "$tag: '$stop' not on the console within $secs s (see $W/$tag.serial, $W/$tag.stderr)"
}

run tiny "$W/out/$V/tiny.scr" 150 'fastboot ended; idle'
[ -z "$plugin" ] || run exc "$W/exc.scr" 90 'stopped after LED stage'

python3 - "$W" "${plugin:+1}" "$V" <<'EOF'
import re, sys
w, plugin, v = sys.argv[1], sys.argv[2] == "1", sys.argv[3]
bad = 0
# LED codes on QEMU (no NAND chip: no 10, 11, 12); -nobc has no boot counter
full = [1, 2, 3, 4, 5, 6, 7] + ([] if v.endswith("-nobc") else [13, 14, 13]) + [8, 9, 15]


def check(ok, what, detail=""):
    global bad
    print("%s  %s%s" % ("PASS" if ok else "FAIL", what, "" if ok or not detail else "   [%s]" % detail))
    bad += not ok


con = open(w + "/tiny.serial", errors="replace").read().replace("\r", "")
stages = [int(s) for s in re.findall(r"ctnand-dbg: LED stage (\d+)", con)]
if v.endswith("-quiet"):
    check(stages == [], "console: no stage lines (quiet build)", stages)
else:
    check(stages == full[2:], "console: stages %s" % " ".join(map(str, full[2:])), stages)
check(("starting USB..." in con) != v.endswith("-nopreboot"),
      "console: preboot 'usb start' %s" % ("not run" if v.endswith("-nopreboot") else "runs"))
check("(FEL boot)" in con and "## Executing script at 43100000" in con,
      "console: FEL boot detected, bootcmd_fel sources 0x43100000")
check("bootcount: cannot" not in con, "console: %s" % ("no boot counter (P9 off)" if v.endswith("-nobc") else
                                                     "P9 reads and writes the emulated AXP209"))
order = ["ctnand tiny.scr: FEL script reached", "ctnand tiny.scr: dhcp, then ping 192.0.2.1",
         "ctnand tiny.scr: fastboot on the USB OTG port", "ctnand tiny.scr: fastboot ended; idle"]
pos = [con.find(s) for s in order]
check(all(p >= 0 for p in pos) and pos == sorted(pos), "console: tiny.scr runs to its idle loop", pos)
tail = con[con.find(order[-1]):]
check(not re.search(r"sunxi-nand|ubi|rootfs|FIT slot|Unknown command", tail),
      "console: nothing after tiny.scr's idle line (no NAND access, no unknown command)")

PINS = [21, 20, 11, 7]  # code bits 0..3: blue, orange, white, green
MASK = sum(1 << p for p in PINS)
FUNC = [(0x01c20904, 1 << 20), (0x01c20904, 1 << 16), (0x01c20900, 1 << 12), (0x01c208fc, 1 << 28)]


def codes(path):
    st = [(int(a, 16), int(v, 16)) for a, v in re.findall(r"PIOH store (0x[0-9a-f]+) = (0x[0-9a-f]+)", open(path).read())]
    out, i = [], 0
    while i < len(st):
        a, v = st[i]
        if a == 0x01c2090c and not v & ~MASK and st[i + 1:i + 5] == FUNC:
            out.append(sum(1 << b for b, p in enumerate(PINS) if v >> p & 1))
            i += 5
        else:
            i += 1
    return out


if plugin:
    c = codes(w + "/tiny.plugin")
    check(c == full,
          "registers: LED codes " + " ".join(map(str, full)) + " at 0x01c2090c (data) and "
          "0x01c208fc/900/904 (PH7, PH11, PH20/21 output)", c)
    c = codes(w + "/exc.plugin")
    blink = c[len(full):]
    check(c[:len(full)] == full and len(blink) >= 6 and
          all(x == (0 if k % 2 == 0 else 15) for k, x in enumerate(blink)),
          "registers: after a CPU exception the LEDs blink (0, 15, 0, 15 ...; QEMU reads back 0, so 15)",
          c[:20])
sys.exit(1 if bad else 0)
EOF

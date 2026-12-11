#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
#
# On-flash page format equivalence test, the single entry point: builds the
# NFC model with the drivers' own code and runs every comparison.
set -euo pipefail

usage() {
	cat <<'EOT'
usage: tests/equivalence/format/run.sh [--record]

Prints PASS, DIFFERENT-BUT-FUNCTIONAL, FAIL, INFO or SKIP per item and
writes summary.md (the table) and details.txt (the evidence) to
$FORMAT_WORK/results.

  --record   also copy both files to results/ of this directory (the run
             that is kept in git)

Needs the inputs of ./fetch.sh and the ctnand build (./build.sh ctnand).
Host: x86-64 Linux, gcc, zlib headers (zlib1g-dev), python3, dtc, patch.
Exit status: 0 no FAIL, 1 a FAIL, 77 skipped (the reason is printed).

Environment:
  DL, OUT, TEST_WORK   as for the other tests              [dl, out, tests/work]
  FORMAT_WORK          build and result directory          [$TEST_WORK/equivalence-format]
  LINUX, BSP           Linux v6.12 and BSP driver sources  [$DL/linux-6.12, $DL/sunxi-nand-v12]
  PROVEN_DIR           optional: archive of the proven binaries (see
                       tests/equivalence/README.md); or PROVEN_SPL and
                       JULY_BOOTPAGES. Without it the boot0 items use the
                       SPL of this build and item D4 is skipped.
EOT
}

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
UB=$(cd "$HERE/../../.." && pwd)
args=()
for a; do
	case $a in
	--record) args+=("$a") ;;
	-h|--help) usage; exit 0 ;;
	*) usage >&2; exit 2 ;;
	esac
done

skip() { echo "format: SKIP: $*"; exit 77; }
die() { echo "format: ERROR: $*" >&2; exit 1; }

# The model maps the NFC registers at their real address and gives the
# 32-bit BSP code a stack below 4 GiB: x86-64 Linux only.
[ "$(uname -sm)" = "Linux x86_64" ] || skip "needs an x86-64 Linux host (this is $(uname -sm))"
for t in gcc ld objcopy make python3 dtc patch tar sha256sum; do
	command -v "$t" >/dev/null || skip "host tool not found: $t"
done
echo '#include <zlib.h>' | gcc -E -x c - >/dev/null 2>&1 || skip "zlib headers not found (zlib1g-dev)"

export DL=${DL:-$UB/dl}
export OUT=${OUT:-$UB/out}
"$UB/fetch.sh" --check >/dev/null || die "inputs missing or changed: run ./fetch.sh"
ct=${CTNAND_OUT:-$OUT/ctnand}
for f in sunxi-spl.bin sunxi-spl-with-ecc.bin u-boot.img .config; do
	[ -f "$ct/$f" ] || die "no ctnand build ($ct/$f): run ./build.sh ctnand"
done

cd "$HERE"
make -s build
exec python3 py/run_tests.py "${args[@]}"

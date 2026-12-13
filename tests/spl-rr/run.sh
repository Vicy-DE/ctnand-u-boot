#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
#
# tests/spl-rr: builds the two test programs and runs them (README.md).
set -euo pipefail

usage() {
	cat <<'EOT'
usage: tests/spl-rr/run.sh [-v]

Runs the SPL's NAND loader (sunxi_nand_spl.c with P14, P18, P17) and P18's
recovery on the NFC model of tests/equivalence/format with a read-retry
model of the chip: test_spl_rr as built, test_spl_rr-norr with P17 off as
the control. -v prints the SPL's console of every run.

Needs ./fetch.sh and ./build.sh ctnand-rr-bc (its .config). Host: x86-64
Linux, gcc, the zlib headers, python3, patch.
Exit status: 0 passed, 1 failed, 77 skipped (the reason is printed).

Environment: DL, OUT, TEST_WORK, SPLRR_WORK [$TEST_WORK/spl-rr].
EOT
}

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
UB=$(cd "$HERE/../.." && pwd)
v=
for a; do
	case $a in
	-v) v=-v ;;
	-h|--help) usage; exit 0 ;;
	*) usage >&2; exit 2 ;;
	esac
done
skip() { echo "spl-rr: SKIP: $*"; exit 77; }
die() { echo "spl-rr: ERROR: $*" >&2; exit 1; }

# the NFC model is mapped at the controller's real address
[ "$(uname -sm)" = "Linux x86_64" ] || skip "needs an x86-64 Linux host (this is $(uname -sm))"
for t in gcc make python3 patch tar sha256sum; do
	command -v "$t" >/dev/null || skip "host tool not found: $t"
done
echo '#include <zlib.h>' | gcc -E -x c - >/dev/null 2>&1 || skip "zlib headers not found (zlib1g-dev)"
export DL=${DL:-$UB/dl} OUT=${OUT:-$UB/out}
"$UB/fetch.sh" --check >/dev/null || die "inputs missing or changed: run ./fetch.sh"
[ -f "$OUT/ctnand-rr-bc/.config" ] || die "no ctnand-rr-bc build: run ./build.sh ctnand-rr-bc"
W=${SPLRR_WORK:-${TEST_WORK:-$UB/tests/work}/spl-rr}

cd "$HERE"
make -s build SPLRR_WORK="$W" >/dev/null
rc=0
"$W/test_spl_rr" $v || rc=1
echo
"$W/test_spl_rr-norr" $v || rc=1
exit $rc

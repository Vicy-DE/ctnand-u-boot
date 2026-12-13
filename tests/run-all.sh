#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
#
# The single entry point of the off-hardware tests.
set -uo pipefail

usage() {
	cat <<'EOT'
usage: tests/run-all.sh [--no-build] [--no-qemu] [--strict]

Builds every variant, then runs every off-hardware test:

  build         all variants (./build.sh --all), every fragment line in .config,
                size limits
  reproducible  second builds of "ctnand" and "ctnand-rr-bc" in another
                directory are identical
  checkpatch    U-Boot's checkpatch.pl on every patch
  static        layout, configuration, default environment, DTB, images,
                patch and license hygiene
  warnings      no compiler warning that the unpatched tree does not have
  sandbox       boot-flow scenarios in the U-Boot sandbox on an emulated NAND,
                UBI with the board's 2-page minimum I/O unit
  sandbox-rr-bc the same scenarios on the sandbox with P6 and P9, with the
                environment of the shipped variant ctnand-rr-bc
  sandbox-io1   the same scenarios with a 1-page minimum I/O unit (images
                in tests/work/io1, build sandbox-io1)
  bootcount     the P9 boot counter across simulated resets (with P6), FEL
  linux-ubifs   a root UBIFS written by Linux in QEMU through mlcguard with
                2-page and with 1-page write units, read by U-Boot; needs
                qemu-system-arm and the ctnand QEMU rig ("make rig", or
                $QEMU_RIG), skipped without them
  spl-rr        the SPL's NAND boot with the chip left at read-retry levels
                0-7 (P17), and its way out when no U-Boot copy loads (P18),
                on the controller model of equiv-format (tests/spl-rr)
  equiv-format  on-flash page format: the drivers' own code on a model of
                the NAND controller (tests/equivalence/format)
  equiv-hwinit  hardware init of the SPL and U-Boot against the proven
                U-Boot (tests/equivalence/hwinit; builds five more trees)

  --no-build        test the existing out/ (the reproducibility test still builds)
  --no-qemu         skip linux-ubifs
  --no-equivalence  skip equiv-format and equiv-hwinit
  --strict          a skipped test counts as a failure

Needs the inputs of ./fetch.sh. Exit status 0 only if no test failed.
Environment: OUT, DL, TEST_WORK, QEMU_RIG, PROVEN_DIR (see
tests/equivalence/README.md) and the variables of build.sh.
EOT
}

UB=$(cd "$(dirname "$0")/.." && pwd)
cd "$UB" || exit 1
BUILD=1 QEMU=1 EQUIV=1 STRICT=0
for a; do
	case $a in
	--no-build) BUILD=0 ;;
	--no-qemu) QEMU=0 ;;
	--no-equivalence) EQUIV=0 ;;
	--strict) STRICT=1 ;;
	-h|--help) usage; exit 0 ;;
	*) usage >&2; exit 2 ;;
	esac
done

rc=0
skipped=0
summary=()
# step NAME COMMAND...: run it, record PASS, FAIL or SKIP (exit status 77)
step() {
	local name=$1 t0=$SECONDS status
	shift
	echo
	echo "==== $name"
	"$@"
	case $? in
	0) status=PASS ;;
	77) status=SKIP; skipped=$((skipped + 1)); [ "$STRICT" = 0 ] || rc=1 ;;
	*) status=FAIL; rc=1 ;;
	esac
	summary+=("$(printf '%-4s  %-13s %4d s' "$status" "$name" $((SECONDS - t0)))")
}

./fetch.sh --check >/dev/null || { echo "run-all: inputs missing or changed, run ./fetch.sh" >&2; exit 1; }

start=$SECONDS
repro=
if [ "$BUILD" = 1 ]; then
	# the second build for the reproducibility test runs beside the main one
	repro=$(mktemp -d "${TMPDIR:-/tmp}/ctnand-repro.XXXXXX")
	trap 'rm -rf "$repro"' EXIT
	OUT=$repro/out WORK=$repro/build ./build.sh ctnand ctnand-rr-bc > "$repro/build.log" 2>&1 &
	repro_pid=$!
	step build ./build.sh --all
	if wait "$repro_pid"; then
		step reproducible sh -c 'tests/check-reproducible.sh --compare "$1" ctnand &&
			tests/check-reproducible.sh --compare "$1" ctnand-rr-bc' sh "$repro/out"
	else
		step reproducible tail -n 20 "$repro/build.log"
		rc=1
	fi
else
	step reproducible sh -c 'tests/check-reproducible.sh ctnand && tests/check-reproducible.sh ctnand-rr-bc'
fi
step checkpatch tests/check-patches.sh
step static python3 tests/check-static.py
step warnings python3 tests/check-warnings.py
step sandbox-images python3 tests/sandbox/mkimages.py
step sandbox python3 tests/sandbox/run.py
step sandbox-rr-bc python3 tests/sandbox/run.py --variant rr-bc
step sandbox-io1 sh -c 'python3 tests/sandbox/mkimages.py --min-io-pages 1 "$1" &&
	python3 tests/sandbox/run.py --variant io1' sh "${TEST_WORK:-tests/work}/io1"
step bootcount python3 tests/sandbox/bootcount.py
step spl-rr tests/spl-rr/run.sh
if [ "$QEMU" = 1 ]; then
	step linux-ubifs python3 tests/linux-ubifs/linux_ubifs.py
else
	summary+=("SKIP  linux-ubifs   (--no-qemu)")
	skipped=$((skipped + 1))
	[ "$STRICT" = 0 ] || rc=1
fi
if [ "$EQUIV" = 1 ]; then
	step equiv-format tests/equivalence/format/run.sh
	step equiv-hwinit tests/equivalence/hwinit/run.sh
else
	summary+=("SKIP  equiv-format  (--no-equivalence)" "SKIP  equiv-hwinit  (--no-equivalence)")
	skipped=$((skipped + 2))
	[ "$STRICT" = 0 ] || rc=1
fi

echo
echo "==== summary ($((SECONDS - start)) s)"
printf '%s\n' "${summary[@]}"
if [ "$rc" != 0 ]; then echo "run-all: FAILURES (see above)"
elif [ "$skipped" = 0 ]; then echo "run-all: ALL PASSED"
else echo "run-all: ALL PASSED, $skipped SKIPPED (see above)"; fi
exit "$rc"

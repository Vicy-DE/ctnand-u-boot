#!/bin/bash
# Every off-hardware test, in order. Exit status 0 only if all pass.
#   --no-build   use the existing out/ (default: build first)
#   --no-qemu    skip tests/linux-ubifs (needs qemu-system-arm and ../../test/qemu/out)
set -uo pipefail
UB=$(cd "$(dirname "$0")/.." && pwd)
cd "$UB"
BUILD=1 QEMU=1
for a; do
	case $a in
	--no-build) BUILD=0 ;;
	--no-qemu) QEMU=0 ;;
	*) echo "usage: $0 [--no-build] [--no-qemu]"; exit 2 ;;
	esac
done
rc=0
step() {
	echo
	echo "==== $1"
	shift
	"$@" || { rc=1; echo "==== FAILED: $*"; }
}
if [ $BUILD = 1 ]; then
	step "build (all variants, pristine baseline, sandbox)" ./build.sh ctnand ctnand-rr ctnand-bc ctnand-t3 pristine sandbox
fi
step "static checks" python3 tests/check-static.py
step "compiler warnings vs pristine" python3 tests/check-warnings.py
step "reproducible build" tests/check-reproducible.sh
[ -x tests/dl/mkfs.ubifs ] || step "fetch Debian mtd-utils (once)" tests/fetch-mtd-utils.sh
step "sandbox: test images" python3 tests/sandbox/mkimages.py
step "sandbox: boot-flow scenarios" python3 tests/sandbox/run.py
if [ $QEMU = 1 ]; then
	step "Linux-written UBIFS (QEMU) read by U-Boot" python3 tests/linux-ubifs/linux_ubifs.py
fi
echo
[ $rc = 0 ] && echo "run-all: ALL PASSED" || echo "run-all: FAILURES (see above)"
exit $rc

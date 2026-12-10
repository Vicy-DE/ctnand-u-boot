#!/bin/bash
# Build the ctnand variant a second time in other directories and require
# byte-identical outputs (sha256 in MANIFEST) to out/ctnand.
set -euo pipefail
UB=$(cd "$(dirname "$0")/.." && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/ctnand-repro.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
OUT=$tmp/out WORK=$tmp/build "$UB/build.sh" ctnand > "$tmp/build.log" 2>&1 \
	|| { tail -n 20 "$tmp/build.log"; exit 1; }
a=$(sed -n '/^# outputs/,$p' "$UB/out/ctnand/MANIFEST")
b=$(sed -n '/^# outputs/,$p' "$tmp/out/ctnand/MANIFEST")
if [ "$a" = "$b" ]; then
	echo "PASS  ctnand rebuilt in another directory: outputs identical"
	echo "$a" | sed 1d | sed 's/^/        /'
else
	echo "FAIL  ctnand outputs differ between builds"
	diff <(echo "$a") <(echo "$b") | sed 's/^/        /'
	exit 1
fi

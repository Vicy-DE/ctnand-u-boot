#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
#
# Reproducibility: a second build of a variant in other directories must give
# byte-identical outputs (the sha256 and size lines of MANIFEST).
#
# usage: check-reproducible.sh [variant]         build it again in a temporary
#                                                directory and compare [ctnand]
#        check-reproducible.sh --compare DIR [variant]
#                                                compare with an existing second
#                                                build in DIR/<variant>
set -euo pipefail
UB=$(cd "$(dirname "$0")/.." && pwd)
OUT=${OUT:-$UB/out}

second=
if [ "${1:-}" = --compare ]; then
	second=${2:?usage: check-reproducible.sh --compare DIR [variant]}
	shift 2
fi
v=${1:-ctnand}
[ -f "$OUT/$v/MANIFEST" ] || { echo "FAIL  $OUT/$v/MANIFEST missing (./build.sh $v)"; exit 1; }

if [ -z "$second" ]; then
	tmp=$(mktemp -d "${TMPDIR:-/tmp}/ctnand-repro.XXXXXX")
	trap 'rm -rf "$tmp"' EXIT
	OUT=$tmp/out WORK=$tmp/build "$UB/build.sh" "$v" > "$tmp/build.log" 2>&1 \
		|| { tail -n 20 "$tmp/build.log"; exit 1; }
	second=$tmp/out
fi

a=$(sed -n '/^# outputs/,$p' "$OUT/$v/MANIFEST")
b=$(sed -n '/^# outputs/,$p' "$second/$v/MANIFEST")
n=$(echo "$a" | sed 1d | grep -c .)
if [ "$n" -gt 0 ] && [ "$a" = "$b" ] && cmp -s "$OUT/$v/MANIFEST" "$second/$v/MANIFEST"; then
	echo "PASS  $v built twice in different directories: $n outputs and MANIFEST identical"
	echo "$a" | sed 1d | sed 's/^/        /'
else
	echo "FAIL  $v differs between two builds"
	diff "$OUT/$v/MANIFEST" "$second/$v/MANIFEST" | sed 's/^/        /'
	exit 1
fi

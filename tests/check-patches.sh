#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
#
# U-Boot's own checkpatch.pl (v2023.01, with the tree's .checkpatch.conf:
# --strict and the U-Boot checks) on every patch in patches/. build.sh copies
# the script to out/pristine/checkpatch/.
#
# No error and no "check" is accepted. Warnings are accepted only if their
# type is listed below, with the reason; anything else fails.
set -euo pipefail
UB=$(cd "$(dirname "$0")/.." && pwd)
OUT=${OUT:-$UB/out}
CP=$OUT/pristine/checkpatch

# Not checked at all:
#   MISSING_SIGN_OFF     the patches carry no trailers in this repository;
#                        add your Signed-off-by before sending one upstream
#   FILE_PATH_CHANGES    "does MAINTAINERS need updating?" for every new file
#   UNKNOWN_COMMIT_ID    backports name upstream commits, which a tree made
#                        from the release tarball does not contain
IGNORE=MISSING_SIGN_OFF,FILE_PATH_CHANGES,UNKNOWN_COMMIT_ID
# Accepted warnings, per patch (extended regular expressions on "file:TYPE"):
#   PREFER_IF      0003: the dcrc_* members of struct spl_image_info only
#                  exist under the same #ifdef; 0006: backport, kept as
#                  upstream wrote it; 0015: the board's spl_nand_load_failed()
#                  may only exist with its option, because a strong
#                  definition always replaces the weak default
#   CMD_TEST       sandbox/0004: the "ctsim" command is itself test code
ACCEPT='^(0003-spl-nand-[^:]*|0006-fs-ubifs-add-zstd-[^:]*|0015-sunxi-spl-do-not-hang-[^:]*):PREFER_IF$|^sandbox/0004-[^:]*:CMD_TEST$'

[ -f "$CP/checkpatch.pl" ] || { echo "FAIL  $CP/checkpatch.pl missing (./build.sh pristine)"; exit 1; }
command -v perl >/dev/null || { echo "FAIL  perl not found"; exit 1; }

rc=0 n=0 accepted=0
cd "$UB/patches"
while IFS= read -r p; do
	n=$((n + 1))
	# run in $CP so that .checkpatch.conf is found
	cprc=0
	log=$(cd "$CP" && perl ./checkpatch.pl --show-types --terse --ignore "$IGNORE" "$UB/patches/$p" 2>&1) || cprc=$?
	bad=
	while IFS= read -r line; do
		case $line in
		*": ERROR:"*|*": WARNING:"*|*": CHECK:"*)
			kind=$(echo "$line" | sed -E 's/^.*: (ERROR|WARNING|CHECK):([A-Z0-9_]+):.*$/\2/')
			if echo "$line" | grep -q ': WARNING:' && echo "$p:$kind" | grep -Eq "$ACCEPT"; then
				accepted=$((accepted + 1))
			else
				bad+="        ${line#"$UB/patches/"}"$'\n'
			fi ;;
		esac
	done <<<"$log"
	# a clean patch prints nothing; otherwise the "total:" line must be there
	if [ "$cprc" != 0 ] && ! echo "$log" | grep -q '^total: '; then
		bad+="        checkpatch did not run: $(echo "$log" | head -n 2)"$'\n'
	fi
	if [ -n "$bad" ]; then
		rc=1
		echo "FAIL  $p"
		printf '%s' "$bad"
	fi
done < <(find . -name '*.patch' | sed 's|^\./||' | sort)

[ "$n" -gt 0 ] || { echo "FAIL  no patches found"; exit 1; }
if [ "$rc" = 0 ]; then
	echo "PASS  checkpatch: $n patches, 0 errors, 0 checks, $accepted accepted warnings (see tests/check-patches.sh)"
fi
exit "$rc"

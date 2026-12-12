#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
#
# Make tiny.scr, the FEL test script of LED-CODES.md, for one bench: the
# script pings BEACON-IP (the bench PC) after its DHCP request. tiny.cmd
# holds the placeholder 192.0.2.1 (TEST-NET-1, RFC 5737); no real address is
# kept in this repository.
#
# usage: tests/bench/mk-tiny.sh BEACON-IP OUT.scr
# Environment: MKIMAGE (default: out/sandbox/mkimage, else mkimage in PATH),
#              SOURCE_DATE_EPOCH (default as build.sh, for identical bytes)
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
UB=$(cd "$HERE/../.." && pwd)
PLACEHOLDER=192.0.2.1

[ $# -eq 2 ] || { sed -n 3,11p "$0" >&2; exit 2; }
ip=$1 out=$2
# a dotted quad, each part 0..255
if ! [[ $ip =~ ^([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})$ ]] ||
   [ "${BASH_REMATCH[1]}" -gt 255 ] || [ "${BASH_REMATCH[2]}" -gt 255 ] ||
   [ "${BASH_REMATCH[3]}" -gt 255 ] || [ "${BASH_REMATCH[4]}" -gt 255 ]; then
	echo "mk-tiny.sh: not an IPv4 address: $ip" >&2
	exit 2
fi
mkimage=${MKIMAGE:-}
if [ -z "$mkimage" ]; then
	if [ -x "$UB/out/sandbox/mkimage" ]; then mkimage=$UB/out/sandbox/mkimage
	else mkimage=$(command -v mkimage) || { echo "mk-tiny.sh: no mkimage (set MKIMAGE)" >&2; exit 1; }
	fi
fi
export SOURCE_DATE_EPOCH=${SOURCE_DATE_EPOCH:-1796860800}

src=$HERE/tiny.cmd
grep -qxF "setenv beacon_ip $PLACEHOLDER" "$src" \
	|| { echo "mk-tiny.sh: $src has no line 'setenv beacon_ip $PLACEHOLDER'" >&2; exit 1; }
tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT
sed "s/^setenv beacon_ip $PLACEHOLDER\$/setenv beacon_ip $ip/" "$src" > "$tmp"
"$mkimage" -A arm -O linux -T script -C none -n "ctnand tiny.scr" -d "$tmp" "$out" >/dev/null

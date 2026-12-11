#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
#
# Both equivalence tests, one after the other (README.md in this directory).
set -uo pipefail

usage() {
	cat <<'EOT'
usage: tests/equivalence/run.sh [--record]

  format   on-flash page format (format/run.sh --help)
  hwinit   hardware init against the proven U-Boot (hwinit/run.sh --help)

  --record   keep the results in format/results/ and hwinit/report/

Needs the inputs of ./fetch.sh and the ctnand build (./build.sh ctnand);
"make equivalence" does both first. Exit status 0 only if neither test
failed; a test that cannot run on this host is reported as SKIP.
Environment: PROVEN_DIR and the variables of the two tests.
EOT
}

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
args=()
for a; do
	case $a in
	--record) args+=("$a") ;;
	-h|--help) usage; exit 0 ;;
	*) usage >&2; exit 2 ;;
	esac
done

rc=0
summary=()
for t in format hwinit; do
	echo
	echo "==== equivalence/$t"
	"$HERE/$t/run.sh" "${args[@]}"
	case $? in
	0) summary+=("PASS  $t") ;;
	77) summary+=("SKIP  $t") ;;
	*) summary+=("FAIL  $t"); rc=1 ;;
	esac
done
echo
echo "==== equivalence summary"
printf '%s\n' "${summary[@]}"
exit "$rc"

#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
#
# Hardware-init equivalence test, the single entry point: the proven U-Boot
# (the ct4 chain that booted the Cubietruck boards) against the ctnand
# U-Boot of this repository. Off-hardware: configuration, control device
# tree and machine code.
set -euo pipefail

usage() {
	cat <<'EOT'
usage: tests/equivalence/hwinit/run.sh [--no-build] [--rebuild] [--record]

  1. rebuilds the proven U-Boot from the pristine 2023.01 tarball with
     proven/ct4.config and proven/ct4-sources.patch
  2. builds ctnand, ctnand-rr and ctnand-rr-bc with build.sh, KEEP_BUILD=1 (ELFs), and a
     ctnand SPL with DRAM_CLK and AXP_DCDC2_VOLT changed (sensitivity check)
  3. runs hwinit.py: REPORT.md, summary.txt and detail files in
     $HWINIT_WORK/report

  --no-build   reuse the builds in $HWINIT_WORK; fails if one is missing
  --rebuild    rebuild everything (default: build what is missing or stale)
  --record     also copy the report to report/ of this directory and add a
               line to report/runs.log (the run that is kept in git)

With PROVEN_DIR, the archive of the binaries that ran on the boards (not
public, see tests/equivalence/README.md), the proven side is that archive's
build tree, and items P1 and P2 check that the rebuild of step 1 has the
same code. Without it the proven side is the rebuild, and P1 and P2 are
SKIP.

Needs the inputs of ./fetch.sh and the ARM toolchain of the build.
Exit status: 0 every item PASS, EXPECTED-DIFF or SKIP; 1 otherwise;
77 skipped (the reason is printed).

Environment:
  PROVEN_DIR        archive of the proven binaries (optional), or one by one:
    PROVEN_TREE       u-boot-2023.01 tree with .config, spl/u-boot-spl, u-boot
    PROVEN_DEB        u-boot-cubietruck-nand_2023.01-ct4.1_armhf.deb
    PROVEN_CT4_IMG    chain-ct4/uboot-proper-ct4.img
    PROVEN_SPLIT_SPL  spl-hwinit-nand-2023.bin
  HWINIT_WORK       build and scratch directory  [<repo>/build/equivalence-hwinit]
  VARIANT, RR       variants to compare          [ctnand, ctnand-rr; RR= skips it]
  RRBC              the shipped variant, compared with RR (R2)  [ctnand-rr-bc; RRBC= skips it]
  DL, OUT           as for build.sh              [dl, out]
  CROSS_COMPILE     [arm-linux-gnueabihf-]
EOT
}

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
UB=$(cd "$HERE/../../.." && pwd)
P=${PROVEN_DIR:-}
PROVEN_TREE=${PROVEN_TREE:-${P:+$P/u-boot-2023.01}}
PROVEN_DEB=${PROVEN_DEB:-${P:+$P/armbian/u-boot-cubietruck-nand_2023.01-ct4.1_armhf.deb}}
PROVEN_CT4_IMG=${PROVEN_CT4_IMG:-${P:+$P/armbian/chain-ct4/uboot-proper-ct4.img}}
PROVEN_SPLIT_SPL=${PROVEN_SPLIT_SPL:-${P:+$P/scratch/uboot-split/spl-hwinit-nand-2023.bin}}
WORK=${HWINIT_WORK:-$UB/build/equivalence-hwinit}
VARIANT=${VARIANT:-ctnand}
RR=${RR-ctnand-rr}
RRBC=${RRBC-ctnand-rr-bc}
DL=${DL:-$UB/dl}
OUT=${OUT:-$UB/out}
export CROSS_COMPILE=${CROSS_COMPILE:-arm-linux-gnueabihf-}
export LC_ALL=C TZ=UTC
TARBALL=$DL/u-boot-2023.01.tar.bz2
CT4_CONFIG=$HERE/proven/ct4.config
CT4_PATCH=$HERE/proven/ct4-sources.patch
# the date in the banner of the rebuilt proven U-Boot (that of build.sh)
REBUILD_EPOCH=1796860800

BUILD=missing RECORD=0
for a; do
	case $a in
	--no-build) BUILD=no ;;
	--rebuild) BUILD=all ;;
	--record) RECORD=1 ;;
	-h|--help) usage; exit 0 ;;
	*) usage >&2; exit 2 ;;
	esac
done

die() { echo "hwinit: ERROR: $*" >&2; exit 1; }
skip() { echo "hwinit: SKIP: $*"; exit 77; }
log() { echo "hwinit: $*"; }

for t in "${CROSS_COMPILE}objdump" "${CROSS_COMPILE}nm" "${CROSS_COMPILE}objcopy" "${CROSS_COMPILE}gcc" \
	 dtc python3 make tar sha256sum diff patch; do
	command -v "$t" >/dev/null || skip "host tool not found: $t"
done
[ -f "$TARBALL" ] || die "not found: $TARBALL (run ./fetch.sh)"
want=$(awk '$3 == "u-boot-2023.01.tar.bz2" { print $2 }' "$UB/inputs.lock")
[ "$(sha256sum "$TARBALL" | cut -d' ' -f1)" = "$want" ] || die "tarball sha256 does not match inputs.lock"

# the archive of the proven binaries: all of it or nothing
have=0
for f in "$PROVEN_TREE/.config" "$PROVEN_TREE/spl/u-boot-spl" "$PROVEN_TREE/u-boot" "$PROVEN_DEB" \
	 "$PROVEN_CT4_IMG" "$PROVEN_SPLIT_SPL"; do
	if [ -n "$f" ] && [ -e "$f" ]; then have=$((have + 1)); fi
done
case $have in
6) ARCHIVE=1 ;;
0) ARCHIVE=0
   [ -z "$P" ] || die "PROVEN_DIR=$P holds none of the proven files (see --help)" ;;
*) die "only $have of the 6 proven files found (PROVEN_DIR or PROVEN_TREE, PROVEN_DEB, PROVEN_CT4_IMG, PROVEN_SPLIT_SPL; see --help)" ;;
esac
if [ "$ARCHIVE" = 1 ]; then
	command -v dpkg-deb >/dev/null || skip "host tool not found: dpkg-deb (needed with PROVEN_DIR)"
fi
mkdir -p "$WORK"

# 1. the proven U-Boot rebuilt from pristine 2023.01 + proven/
RB=$WORK/proven-rebuild
rb_id=$(cat "$CT4_CONFIG" "$CT4_PATCH" | sha256sum | cut -c1-16)-$REBUILD_EPOCH
if [ "$BUILD" = all ] || { [ "$BUILD" = missing ] && [ "$(cat "$RB/.hwinit-id" 2>/dev/null)" != "$rb_id" ]; }; then
	log "rebuilding the proven U-Boot in $RB"
	rm -rf "$RB"; mkdir -p "$RB"
	tar -xjf "$TARBALL" -C "$RB" --strip-components=1
	patch -d "$RB" -p1 -s < "$CT4_PATCH"
	cp "$CT4_CONFIG" "$RB/.config"
	make -C "$RB" -s CROSS_COMPILE="$CROSS_COMPILE" olddefconfig >/dev/null
	SOURCE_DATE_EPOCH=$REBUILD_EPOCH make -C "$RB" CROSS_COMPILE="$CROSS_COMPILE" CONFIG_PYLIBFDT= -j"$(nproc)" \
		spl/u-boot-spl u-boot u-boot.img u-boot-dtb.bin spl/sunxi-spl.bin \
		> "$WORK/proven-rebuild.log" 2>&1 || { tail -n 30 "$WORK/proven-rebuild.log"; die "proven rebuild failed"; }
	echo "$rb_id" > "$RB/.hwinit-id"
fi
[ -f "$RB/.hwinit-id" ] || die "no proven rebuild in $RB (run without --no-build)"
sed -n 's|^+++ b/||p' "$CT4_PATCH" > "$WORK/proven-modified-sources.txt"

# with the archive: proven/ must describe its tree (sources and .config)
if [ "$ARCHIVE" = 1 ]; then
	# include/generated holds the build date; other files that the build
	# makes exist in one tree only or are equal
	(cd "$RB" && find . -path ./include/generated -prune -o -type f \( -name '*.[chS]' -o -name '*.dts' \
		-o -name '*.dtsi' -o -name 'Kconfig*' -o -name 'Makefile' -o -name '*.lds' -o -name '*.env' \
		-o -name '*.mk' \) -print0) |
	while IFS= read -r -d '' f; do
		if [ -f "$PROVEN_TREE/$f" ] && ! cmp -s "$PROVEN_TREE/$f" "$RB/$f"; then echo "${f#./}"; fi
	done > "$WORK/proven-source-mismatch.txt"
	[ ! -s "$WORK/proven-source-mismatch.txt" ] ||
		die "proven/ct4-sources.patch does not give the sources of $PROVEN_TREE: $(tr '\n' ' ' < "$WORK/proven-source-mismatch.txt")"
	cmp -s "$PROVEN_TREE/.config" "$CT4_CONFIG" || die "proven/ct4.config differs from $PROVEN_TREE/.config"
fi

# 2. ctnand build trees with ELFs; rebuilt when patches, configs or inputs change
NB=$WORK/new
new_id=$(cd "$UB" && cat build.sh inputs.lock patches/series patches/*.patch patches/*/* configs/* | sha256sum | cut -c1-16)
if [ "$BUILD" != no ] && [ "$(cat "$NB/.hwinit-id" 2>/dev/null)" != "$new_id" ]; then
	rm -rf "$NB" "$WORK/mutant"
fi
need=()
for v in "$VARIANT" ${RR:+"$RR"} ${RRBC:+"$RRBC"}; do
	if [ "$BUILD" = all ] || { [ "$BUILD" = missing ] && [ ! -f "$NB/build/$v/spl/u-boot-spl" ]; }; then
		need+=("$v")
	fi
	if [ "$BUILD" = no ] && [ ! -f "$NB/build/$v/spl/u-boot-spl" ]; then
		die "no build of $v in $NB (run without --no-build)"
	fi
done
if [ ${#need[@]} -gt 0 ]; then
	log "building ${need[*]} (build.sh, KEEP_BUILD=1) in $NB"
	(cd "$UB" && DL="$DL" OUT="$NB/out" WORK="$NB/build" KEEP_BUILD=1 ./build.sh "${need[@]}") > "$WORK/build.log" 2>&1 \
		|| { tail -n 30 "$WORK/build.log"; die "build.sh failed"; }
	echo "$new_id" > "$NB/.hwinit-id"
fi

# 2b. sensitivity: the same SPL with DRAM_CLK 432->480 and AXP_DCDC2_VOLT 1400->1425
MUT=$WORK/mutant
if [ "$BUILD" = all ] || { [ "$BUILD" = missing ] && [ ! -f "$MUT/spl/u-boot-spl" ]; }; then
	log "building the sensitivity mutant in $MUT"
	rm -rf "$MUT"
	cp -a "$NB/build/$VARIANT" "$MUT"
	sed -i 's/^CONFIG_DRAM_CLK=432$/CONFIG_DRAM_CLK=480/; s/^CONFIG_AXP_DCDC2_VOLT=1400$/CONFIG_AXP_DCDC2_VOLT=1425/' "$MUT/.config"
	grep -qx 'CONFIG_DRAM_CLK=480' "$MUT/.config" && grep -qx 'CONFIG_AXP_DCDC2_VOLT=1425' "$MUT/.config" \
		|| die "mutant: DRAM_CLK/AXP_DCDC2_VOLT not found in .config"
	make -C "$MUT" -s CROSS_COMPILE="$CROSS_COMPILE" olddefconfig >/dev/null
	make -C "$MUT" CROSS_COMPILE="$CROSS_COMPILE" CONFIG_PYLIBFDT= -j"$(nproc)" spl/u-boot-spl \
		> "$WORK/mutant.log" 2>&1 || { tail -n 30 "$WORK/mutant.log"; die "mutant build failed"; }
fi

# 3. compare
s16() { sha256sum "$1" | cut -c1-16; }
head_id=$(git -C "$UB" rev-parse --short HEAD 2>/dev/null || echo '?')
if [ "$ARCHIVE" = 1 ]; then
	rm -rf "$WORK/deb"
	dpkg-deb -x "$PROVEN_DEB" "$WORK/deb"
	ptree=$PROVEN_TREE
	pimg=$PROVEN_CT4_IMG
	proven=$(cat <<EOT
proven side     the binaries that ran on the boards (PROVEN_DIR); P1 and P2 tie the public rebuild to them
proven tree     u-boot-2023.01  (.config $(s16 "$PROVEN_TREE/.config"))
proven deb      $(basename "$PROVEN_DEB")  $(s16 "$PROVEN_DEB")
proven SPL      sunxi-spl.bin $(s16 "$PROVEN_TREE/spl/sunxi-spl.bin"), ELF spl/u-boot-spl $(s16 "$PROVEN_TREE/spl/u-boot-spl")
proven U-Boot   uboot-proper-ct4.img $(s16 "$PROVEN_CT4_IMG"), ELF u-boot $(s16 "$PROVEN_TREE/u-boot")
EOT
	)
	archive_args=(--proven-deb-dir "$WORK/deb" --proven-split-spl "$PROVEN_SPLIT_SPL")
else
	ptree=$RB
	pimg=$RB/u-boot.img
	proven="proven side     rebuilt from U-Boot 2023.01 + proven/ct4.config + proven/ct4-sources.patch (no PROVEN_DIR: P1, P2 SKIP)"
	archive_args=()
fi
inputs=$(cat <<EOT
repository      $head_id$(git -C "$UB" diff --quiet HEAD -- . ':!tests/equivalence' 2>/dev/null || echo ' (+ local changes)')
variant         $VARIANT ($(sed -n 's/^version *//p' "$NB/out/$VARIANT/MANIFEST"))${RR:+, $RR}${RRBC:+, $RRBC}
$proven
proven rebuild  proven/ct4.config $(s16 "$CT4_CONFIG"), proven/ct4-sources.patch $(s16 "$CT4_PATCH") ($(tr '\n' ' ' < "$WORK/proven-modified-sources.txt" | sed 's/ $//'))
new SPL         sunxi-spl.bin $(s16 "$NB/out/$VARIANT/sunxi-spl.bin"), ELF $(s16 "$NB/build/$VARIANT/spl/u-boot-spl")
new U-Boot      u-boot.img $(s16 "$NB/out/$VARIANT/u-boot.img"), ELF $(s16 "$NB/build/$VARIANT/u-boot")
toolchain       $("${CROSS_COMPILE}gcc" --version | head -n1); $(dtc --version)
EOT
)
REPORT=$WORK/report
rm -rf "$REPORT"
rc=0
python3 -I "$HERE/hwinit.py" \
	--proven-tree "$ptree" --proven-img "$pimg" "${archive_args[@]}" \
	--proven-rebuild "$RB" --proven-modified "$WORK/proven-modified-sources.txt" \
	--new-tree "$NB/build/$VARIANT" --new-out "$NB/out/$VARIANT" \
	--repo-out "$OUT/$VARIANT" ${RR:+--rr-tree "$NB/build/$RR"} ${RRBC:+--rrbc-tree "$NB/build/$RRBC"} \
	--mutant-tree "$MUT" --variant "$VARIANT" \
	--work "$WORK/tmp" --report "$REPORT" --inputs "$inputs" || rc=$?
log "report: $REPORT/REPORT.md"
if [ "$RECORD" = 1 ]; then
	cp "$REPORT"/* "$HERE/report/"
	[ -s "$HERE/report/runs.log" ] || printf '# SPDX-License-Identifier: GPL-2.0-or-later\n# recorded runs of run.sh: time (UTC), repository HEAD, proven side (archive or rebuild), overall result\n' > "$HERE/report/runs.log"
	printf '%s  %s  %s  %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$head_id" \
		"$([ "$ARCHIVE" = 1 ] && echo archive || echo rebuild)" \
		"$(tail -n1 "$REPORT/summary.txt")" >> "$HERE/report/runs.log"
	log "recorded in tests/equivalence/hwinit/report/"
fi
exit "$rc"

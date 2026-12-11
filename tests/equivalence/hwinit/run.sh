#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
#
# Hardware-init equivalence test: proven U-Boot (the ct4 chain that booted
# the Cubietruck boards) vs the ctnand U-Boot of this repository.
# Off-hardware: configuration, control device tree and machine code.
set -euo pipefail

usage() {
	cat <<'EOT'
usage: tests/equivalence/hwinit/run.sh [--no-build] [--rebuild]

  1. extracts the proven deb, checks which proven files ran on the boards
  2. rebuilds the proven tree's sources + .config from the pristine
     tarball (proves the .config describes the proven SPL)
  3. builds ctnand and ctnand-rr with build.sh, KEEP_BUILD=1 (ELFs), and a
     ctnand SPL with DRAM_CLK and AXP_DCDC2_VOLT changed (sensitivity check)
  4. runs hwinit.py: report/REPORT.md, report/summary.txt, report/*.txt

  --no-build   reuse the builds in $HWINIT_WORK if they exist
  --rebuild    rebuild everything even if present (default: build what is missing)

Environment (defaults relative to the handoff directory ../.. of the repo):
  PROVEN_TREE       u-boot-2023.01 tree with .config, spl/u-boot-spl, u-boot
  PROVEN_DEB        u-boot-cubietruck-nand_2023.01-ct4.1_armhf.deb
  PROVEN_CT4_IMG    chain-ct4/uboot-proper-ct4.img
  PROVEN_SPLIT_SPL  scratch/uboot-split/spl-hwinit-nand-2023.bin
  HWINIT_WORK       build and scratch directory  [<repo>/build/equivalence-hwinit]
  VARIANT, RR       variants to compare          [ctnand, ctnand-rr; RR= skips it]
  CROSS_COMPILE     [arm-linux-gnueabihf-]
Exit status: 0 if every item is PASS or EXPECTED-DIFF.
EOT
}

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
UB=$(cd "$HERE/../../.." && pwd)
HANDOFF=$(cd "$UB/../.." && pwd)
PROVEN_TREE=${PROVEN_TREE:-$HANDOFF/u-boot-2023.01}
PROVEN_DEB=${PROVEN_DEB:-$HANDOFF/armbian/u-boot-cubietruck-nand_2023.01-ct4.1_armhf.deb}
PROVEN_CT4_IMG=${PROVEN_CT4_IMG:-$HANDOFF/armbian/chain-ct4/uboot-proper-ct4.img}
PROVEN_SPLIT_SPL=${PROVEN_SPLIT_SPL:-$HANDOFF/scratch/uboot-split/spl-hwinit-nand-2023.bin}
WORK=${HWINIT_WORK:-$UB/build/equivalence-hwinit}
VARIANT=${VARIANT:-ctnand}
RR=${RR-ctnand-rr}
export CROSS_COMPILE=${CROSS_COMPILE:-arm-linux-gnueabihf-}
export LC_ALL=C TZ=UTC
TARBALL=$UB/dl/u-boot-2023.01.tar.bz2

BUILD=missing
for a; do
	case $a in
	--no-build) BUILD=no ;;
	--rebuild) BUILD=all ;;
	-h|--help) usage; exit 0 ;;
	*) usage >&2; exit 2 ;;
	esac
done

die() { echo "hwinit: ERROR: $*" >&2; exit 1; }
log() { echo "hwinit: $*"; }

for t in "${CROSS_COMPILE}objdump" "${CROSS_COMPILE}nm" "${CROSS_COMPILE}objcopy" "${CROSS_COMPILE}gcc" \
	 dtc dpkg-deb python3 make tar sha256sum diff; do
	command -v "$t" >/dev/null || die "missing tool: $t"
done
for f in "$PROVEN_TREE/.config" "$PROVEN_TREE/spl/u-boot-spl" "$PROVEN_TREE/u-boot" "$PROVEN_DEB" \
	 "$PROVEN_CT4_IMG" "$PROVEN_SPLIT_SPL" "$TARBALL"; do
	[ -e "$f" ] || die "not found: $f"
done
want=$(awk '$3 == "u-boot-2023.01.tar.bz2" { print $2 }' "$UB/inputs.lock")
[ "$(sha256sum "$TARBALL" | cut -d' ' -f1)" = "$want" ] || die "tarball sha256 does not match inputs.lock"
mkdir -p "$WORK"

# 1. the deb that is installed on boards #2-#4
rm -rf "$WORK/deb"
dpkg-deb -x "$PROVEN_DEB" "$WORK/deb"

# 2. proven tree rebuilt from pristine 2023.01 + its modified sources + .config
RB=$WORK/proven-rebuild
if [ "$BUILD" = all ] || { [ "$BUILD" = missing ] && [ ! -f "$RB/spl/u-boot-spl" ]; }; then
	log "rebuilding the proven tree in $RB"
	rm -rf "$RB"; mkdir -p "$RB"
	tar -xjf "$TARBALL" -C "$RB" --strip-components=1
	# every pristine source file that the proven tree changed
	(cd "$RB" && find . -type f \( -name '*.[chS]' -o -name '*.dts' -o -name '*.dtsi' -o -name 'Kconfig*' \
		-o -name 'Makefile' -o -name '*.lds' -o -name '*.env' -o -name '*.mk' \) -print0) |
	while IFS= read -r -d '' f; do
		if [ -f "$PROVEN_TREE/$f" ] && ! cmp -s "$PROVEN_TREE/$f" "$RB/$f"; then
			cp "$PROVEN_TREE/$f" "$RB/$f"
			echo "${f#./}"
		fi
	done > "$WORK/proven-modified-sources.txt"
	cp "$PROVEN_TREE/.config" "$RB/.config"
	make -C "$RB" -s CROSS_COMPILE="$CROSS_COMPILE" olddefconfig >/dev/null
	make -C "$RB" CROSS_COMPILE="$CROSS_COMPILE" CONFIG_PYLIBFDT= -j"$(nproc)" spl/u-boot-spl u-boot \
		> "$WORK/proven-rebuild.log" 2>&1 || { tail -n 30 "$WORK/proven-rebuild.log"; die "proven rebuild failed"; }
fi
[ -f "$RB/spl/u-boot-spl" ] || die "no proven rebuild in $RB (run without --no-build)"

# 3. ctnand build trees with ELFs
NB=$WORK/new
need=()
for v in "$VARIANT" ${RR:+"$RR"}; do
	if [ "$BUILD" = all ] || { [ "$BUILD" = missing ] && [ ! -f "$NB/build/$v/spl/u-boot-spl" ]; }; then
		need+=("$v")
	fi
	if [ "$BUILD" = no ] && [ ! -f "$NB/build/$v/spl/u-boot-spl" ]; then
		die "no build of $v in $NB (run without --no-build)"
	fi
done
if [ ${#need[@]} -gt 0 ]; then
	log "building ${need[*]} (build.sh, KEEP_BUILD=1) in $NB"
	(cd "$UB" && OUT="$NB/out" WORK="$NB/build" KEEP_BUILD=1 ./build.sh "${need[@]}") > "$WORK/build.log" 2>&1 \
		|| { tail -n 30 "$WORK/build.log"; die "build.sh failed"; }
fi

# 3b. sensitivity: the same SPL with DRAM_CLK 432->480 and AXP_DCDC2_VOLT 1400->1425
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

# 4. compare
rel() { realpath --relative-to="$UB" "$1"; }
inputs=$(cat <<EOT
repository      $(git -C "$UB" rev-parse --short HEAD 2>/dev/null || echo '?')$(git -C "$UB" diff --quiet HEAD -- . ':!tests/equivalence' 2>/dev/null || echo ' (+ local changes)')
variant         $VARIANT ($(sed -n 's/^version *//p' "$NB/out/$VARIANT/MANIFEST"))${RR:+, $RR}
proven tree     $(rel "$PROVEN_TREE")  (.config $(sha256sum "$PROVEN_TREE/.config" | cut -c1-16))
proven deb      $(basename "$PROVEN_DEB")  $(sha256sum "$PROVEN_DEB" | cut -c1-16)
proven SPL      sunxi-spl.bin $(sha256sum "$PROVEN_TREE/spl/sunxi-spl.bin" | cut -c1-16), ELF spl/u-boot-spl $(sha256sum "$PROVEN_TREE/spl/u-boot-spl" | cut -c1-16)
proven U-Boot   uboot-proper-ct4.img $(sha256sum "$PROVEN_CT4_IMG" | cut -c1-16), ELF u-boot $(sha256sum "$PROVEN_TREE/u-boot" | cut -c1-16)
new SPL         sunxi-spl.bin $(sha256sum "$NB/out/$VARIANT/sunxi-spl.bin" | cut -c1-16), ELF $(sha256sum "$NB/build/$VARIANT/spl/u-boot-spl" | cut -c1-16)
new U-Boot      u-boot.img $(sha256sum "$NB/out/$VARIANT/u-boot.img" | cut -c1-16), ELF $(sha256sum "$NB/build/$VARIANT/u-boot" | cut -c1-16)
toolchain       $("${CROSS_COMPILE}gcc" --version | head -n1); $(dtc --version)
proven sources changed from pristine: $(tr '\n' ' ' < "$WORK/proven-modified-sources.txt")
EOT
)
rc=0
python3 -I "$HERE/hwinit.py" \
	--proven-tree "$PROVEN_TREE" --proven-deb-dir "$WORK/deb" \
	--proven-ct4-img "$PROVEN_CT4_IMG" --proven-split-spl "$PROVEN_SPLIT_SPL" \
	--proven-rebuild "$RB" --proven-modified "$WORK/proven-modified-sources.txt" --new-tree "$NB/build/$VARIANT" --new-out "$NB/out/$VARIANT" \
	--repo-out "$UB/out/$VARIANT" ${RR:+--rr-tree "$NB/build/$RR"} --mutant-tree "$MUT" --variant "$VARIANT" \
	--work "$WORK/tmp" --report "$HERE/report" --inputs "$inputs" || rc=$?
[ -s "$HERE/report/runs.log" ] || printf '# SPDX-License-Identifier: GPL-2.0-or-later\n# every run of run.sh: time (UTC), repository HEAD, overall result\n' > "$HERE/report/runs.log"
printf '%s  %s  %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$(git -C "$UB" rev-parse --short HEAD 2>/dev/null || echo '?')" \
	"$(tail -n1 "$HERE/report/summary.txt")" >> "$HERE/report/runs.log"
log "report: $(rel "$HERE/report/REPORT.md")"
exit "$rc"

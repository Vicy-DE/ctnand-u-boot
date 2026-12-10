#!/bin/bash
# Reproducible build of the ctnand U-Boot: pristine U-Boot 2023.01 from the
# local tarball + patches/ (+ the read-retry patch P6 if present).
#
#   ./build.sh                 build the default variants (see VARIANTS below)
#   ./build.sh ctnand sandbox  build the named variants only
#   ./build.sh --list          show the variants and what they contain
#
# Every variant is built from a fresh copy of the tarball in build/<variant>/
# and its results go to out/<variant>/ (see README.md for the file list).
# Nothing is fetched from the network.
#
# Environment overrides: TARBALL P6 LAYOUT OUT WORK CROSS_COMPILE JOBS
# SOURCE_DATE_EPOCH KEEP_BUILD=1 (keep build/<variant>/ after success).
set -euo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
CTNAND=$(cd "$HERE/.." && pwd)

TARBALL=${TARBALL:-$(cd "$CTNAND/.." && pwd)/uboot-2023.01.tar.bz2}
TARBALL_SHA256=69423bad380f89a0916636e89e6dcbd2e4512d584308d922d1039d1e4331950f
P6=${P6:-$CTNAND/readretry/uboot/P6-hynix-h27ucg8t2atr-read-retry.patch}
LAYOUT=${LAYOUT:-$CTNAND/dt/generated/uboot-mtdparts.config}
OUT=${OUT:-$HERE/out}
WORK=${WORK:-$HERE/build}
CROSS_COMPILE=${CROSS_COMPILE:-arm-linux-gnueabihf-}
JOBS=${JOBS:-$(nproc)}
# 2026-12-10 00:00 UTC; fixes the version date and the uImage timestamps
export SOURCE_DATE_EPOCH=${SOURCE_DATE_EPOCH:-1796860800}
export LC_ALL=C TZ=UTC

PATCHES=$HERE/patches
CONFIGS=$HERE/configs

die() { echo "build.sh: ERROR: $*" >&2; exit 1; }
log() { echo "build.sh: $*"; }

# ---- variants -------------------------------------------------------------
# name : defconfig : extra patches (after the base series) : extra fragments
# "P6?" means: P6 if the file exists. The base series is patches/series.
VARIANTS_DEFAULT="ctnand ctnand-rr ctnand-bc ctnand-t3"
variant_spec() {
	case $1 in
	ctnand)    echo "Cubietruck_defconfig::" ;;
	ctnand-rr) echo "Cubietruck_defconfig:P6:" ;;
	ctnand-bc) echo "Cubietruck_defconfig:P6? optional/P9-bootcount-axp209.patch:ctnand-bootcount.config" ;;
	ctnand-t3) echo "Cubietruck_defconfig:P6? test/P5-sunxi-test-force-nand-spl.patch:ctnand-t3-test.config" ;;
	sandbox)   echo "sandbox_defconfig:test/T1-sandbox-ctnand-nand-emulator.patch:sandbox-ctnand.config" ;;
	pristine)  echo "Cubietruck_defconfig:NONE:" ;;
	*) return 1 ;;
	esac
}
variant_about() {
	case $1 in
	ctnand)    echo "production image, base series without P6" ;;
	ctnand-rr) echo "production image, base series + P6 read-retry (needs \$P6)" ;;
	ctnand-bc) echo "base [+ P6] + P9 boot counter (optional feature)" ;;
	ctnand-t3) echo "base [+ P6] + P5: TEST SPL that loads U-Boot from NAND when FEL-started (bench T3 only)" ;;
	sandbox)   echo "host sandbox build with a NAND emulator, for tests/ only" ;;
	pristine)  echo "unpatched tree, same fragments: warning baseline for tests/" ;;
	esac
}

have_p6() { [ -f "$P6" ]; }

sha() { sha256sum "$1" | cut -d' ' -f1; }

# ---- helpers --------------------------------------------------------------
check_tools() {
	local t
	for t in git make gcc bison flex python3 sha256sum tar bzip2; do
		command -v "$t" >/dev/null || die "missing host tool: $t"
	done
}

unpack() { # dir
	[ -f "$TARBALL" ] || die "tarball not found: $TARBALL"
	[ "$(sha "$TARBALL")" = "$TARBALL_SHA256" ] || die "tarball sha256 mismatch: $TARBALL"
	rm -rf "$1"
	mkdir -p "$1"
	tar -xjf "$TARBALL" -C "$1" --strip-components=1
	git -C "$1" init -q
	git -C "$1" add -A
	gitc "$1" commit -q -m "U-Boot v2023.01 (pristine tarball)"
}

# transient commits in the build tree: neutral committer, fixed date
gitc() {
	local d=$1; shift
	GIT_AUTHOR_NAME=ctnand-build GIT_AUTHOR_EMAIL=build@invalid \
	GIT_COMMITTER_NAME=ctnand-build GIT_COMMITTER_EMAIL=build@invalid \
	GIT_AUTHOR_DATE="@$SOURCE_DATE_EPOCH" GIT_COMMITTER_DATE="@$SOURCE_DATE_EPOCH" \
		git -C "$d" -c commit.gpgsign=false "$@"
}

apply_patch() { # srcdir patchfile
	local src=$1 p=$2
	if head -n 20 "$p" | grep -q '^Subject:'; then
		gitc "$src" am -q --3way "$p" || { gitc "$src" am --abort || true; die "cannot apply $p"; }
	else
		# plain diff without a mail header
		git -C "$src" apply --index "$p" || die "cannot apply $p"
		gitc "$src" commit -q -m "$(basename "$p")"
	fi
}

# Bool symbols that a patch adds (+config FOO / +	bool), one per line
patch_new_bools() {
	awk '/^\+config [A-Z0-9_]+/ { sym=$2; next }
	     sym && /^\+[ \t]+bool/ { print sym; sym=""; next }
	     { sym="" }' "$1"
}

# Every line of every fragment must be in .config ("is not set" lines may
# also be absent when the symbol does not exist here).
check_fragments() { # config frag...
	local cfg=$1 f line sym bad=0; shift
	for f; do
		while IFS= read -r line; do
			case $line in
			CONFIG_*=*)
				grep -qxF -- "$line" "$cfg" || { echo "  not in .config: $line   ($f)"; bad=1; } ;;
			"# CONFIG_"*" is not set")
				sym=${line#\# }; sym=${sym%% *}
				if grep -q "^$sym=" "$cfg"; then
					echo "  set although the fragment unsets it: $(grep "^$sym=" "$cfg")   ($f)"; bad=1
				fi ;;
			esac
		done < "$f"
	done
	return $bad
}

kval() { sed -n "s/^$1=//p" "$2" | tr -d '"'; }

# ---- one variant ----------------------------------------------------------
build_variant() {
	local v=$1 spec defconfig extra frags src out id p f
	spec=$(variant_spec "$v") || die "unknown variant $v (see --list)"
	IFS=: read -r defconfig extra frags <<<"$spec"
	src=$WORK/$v
	out=$OUT/$v

	local -a plist=() flist=()
	if [ "$extra" != NONE ]; then
		while read -r p; do
			case $p in ''|\#*) continue ;; esac
			plist+=("$PATCHES/$p")
		done < "$PATCHES/series"
		for p in $extra; do
			case $p in
			P6)  have_p6 || die "variant $v needs P6, not found: $P6"; plist+=("$P6") ;;
			P6\?) have_p6 && plist+=("$P6") ;;
			*)   plist+=("$PATCHES/$p") ;;
			esac
		done
	fi
	if [ "$v" = sandbox ]; then
		# boot-logic symbols are compared with ctnand.config by tests/
		flist=("$LAYOUT" "$CONFIGS/$frags")
	else
		flist=("$CONFIGS/ctnand.config" "$LAYOUT")
		for f in $frags; do flist+=("$CONFIGS/$f"); done
	fi
	[ -f "$LAYOUT" ] || die "layout fragment not found: $LAYOUT (generate it with ../dt/gen-layout.py)"

	log "=== $v: $(variant_about "$v")"
	unpack "$src"
	for p in "${plist[@]}"; do
		[ -f "$p" ] || die "patch not found: $p"
		log "apply $(basename "$p")"
		apply_patch "$src" "$p"
	done

	# P6 adds its own Kconfig switches: enable every bool it introduces
	local rrfrag=$src/ctnand-p6.config
	: > "$rrfrag"
	if printf '%s\n' "${plist[@]}" | grep -qxF "$P6"; then
		patch_new_bools "$P6" | sed 's/^/CONFIG_/; s/$/=y/' > "$rrfrag"
		[ -s "$rrfrag" ] || log "note: P6 adds no bool Kconfig symbol"
		flist+=("$rrfrag")
	fi

	# Inputs fix the version suffix, so the banner names the exact build.
	{
		echo "tarball $TARBALL_SHA256"
		for p in "${plist[@]}"; do echo "patch $(sha "$p") $(basename "$p")"; done
		for f in "${flist[@]}"; do echo "fragment $(sha "$f") $(basename "$f")"; done
		echo "defconfig $defconfig"
	} > "$src/ctnand-inputs.txt"
	id=$(sha "$src/ctnand-inputs.txt" | cut -c1-8)

	# configure
	local -a mk=(make -C "$src")
	[ "$v" = sandbox ] || mk+=(CROSS_COMPILE="$CROSS_COMPILE")
	"${mk[@]}" -s "$defconfig" >/dev/null
	(cd "$src" && ./scripts/kconfig/merge_config.sh -m .config "${flist[@]}" >"$src/merge.log" 2>&1) \
		|| { cat "$src/merge.log"; die "merge_config failed"; }
	"${mk[@]}" -s olddefconfig >/dev/null
	if [ "$v" != pristine ]; then
		check_fragments "$src/.config" "${flist[@]}" \
			|| die "$v: fragment lines missing from .config (patch not applied, or symbol renamed?)"
	fi

	# build; binman needs pylibfdt (swig), which is optional here
	local binman=0
	python3 -c 'import libfdt' 2>/dev/null && binman=1
	local -a targets
	if [ "$v" = sandbox ]; then
		targets=(u-boot u-boot.dtb)
	else
		targets=(u-boot.img u-boot-dtb.bin spl/sunxi-spl.bin spl/sunxi-spl-with-ecc.bin u-boot-initial-env)
		[ $binman = 1 ] && targets+=(all)
	fi
	local -a mkargs=(LOCALVERSION="-ctnand-$id" KBUILD_BUILD_USER=ctnand KBUILD_BUILD_HOST=build)
	[ $binman = 1 ] || mkargs+=(CONFIG_PYLIBFDT=)
	[ "$v" = sandbox ] && mkargs+=(NO_SDL=1)
	log "make ${targets[*]}  (LOCALVERSION=-ctnand-$id)"
	if ! "${mk[@]}" "${mkargs[@]}" -j"$JOBS" "${targets[@]}" > "$src/build.log" 2>&1; then
		tail -n 40 "$src/build.log"
		die "$v: build failed, full log in $src/build.log"
	fi

	rm -rf "$out"; mkdir -p "$out"
	cp "$src/build.log" "$src/.config" "$src/ctnand-inputs.txt" "$out/"
	grep -E '(^|[^a-z])warning:' "$src/build.log" > "$out/warnings.txt" || true
	"${mk[@]}" -s savedefconfig >/dev/null && cp "$src/defconfig" "$out/defconfig"

	if [ "$v" = sandbox ]; then
		cp "$src/u-boot" "$src/u-boot.dtb" "$out/"
	else
		collect_arm "$src" "$out" $binman
	fi
	manifest "$v" "$src" "$out" "$id" "${plist[@]}" -- "${flist[@]}"
	[ "${KEEP_BUILD:-0}" = 1 ] || [ "$v" = sandbox ] || [ "$v" = pristine ] || rm -rf "$src"
	log "$v done: $out"
}

collect_arm() { # src out binman
	local src=$1 out=$2 binman=$3 cfg=$1/.config pad spl max img limit
	cp "$src/spl/sunxi-spl.bin" "$src/spl/sunxi-spl-with-ecc.bin" "$src/spl/u-boot-spl.bin" \
	   "$src/u-boot.img" "$src/u-boot-dtb.bin" "$src/u-boot-initial-env" "$out/"
	cp "$src/dts/dt.dtb" "$out/u-boot.dtb"

	# u-boot-sunxi-with-spl.bin = sunxi-spl.bin, 0xff up to SPL_PAD_TO,
	# u-boot.img (the binman node in arch/arm/dts/sunxi-u-boot.dtsi, ARM32)
	pad=$(( $(kval CONFIG_SPL_PAD_TO "$cfg") ))
	spl=$(stat -c %s "$src/spl/sunxi-spl.bin")
	[ "$spl" -le "$pad" ] || die "sunxi-spl.bin ($spl B) larger than SPL_PAD_TO ($pad B)"
	{ cat "$src/spl/sunxi-spl.bin"
	  head -c $((pad - spl)) /dev/zero | tr '\0' '\377'
	  cat "$src/u-boot.img"; } > "$out/u-boot-sunxi-with-spl.bin"
	if [ "$binman" = 1 ]; then
		cmp "$out/u-boot-sunxi-with-spl.bin" "$src/u-boot-sunxi-with-spl.bin" \
			|| die "assembled u-boot-sunxi-with-spl.bin differs from binman's"
		echo "binman" > "$out/.with-spl-source"
	else
		echo "assembled by build.sh (no pylibfdt for binman)" > "$out/.with-spl-source"
	fi

	# size limits
	max=$(( $(kval CONFIG_SPL_MAX_SIZE "$cfg") ))
	[ "$(stat -c %s "$src/spl/u-boot-spl.bin")" -le "$max" ] || die "u-boot-spl.bin exceeds SPL_MAX_SIZE ($max)"
	img=$(stat -c %s "$src/u-boot.img")
	limit=$(( $(kval CONFIG_SYS_NAND_BLOCK_SIZE "$cfg") - $(kval CONFIG_SYS_NAND_PAGE_SIZE "$cfg") ))
	[ "$img" -le "$limit" ] || die "u-boot.img ($img B) does not fit one block minus one page ($limit B)"
}

manifest() { # variant src out id patches... -- fragments...
	local v=$1 src=$2 out=$3 id=$4 f; shift 4
	{
		echo "# ctnand U-Boot build manifest"
		echo "variant        $v"
		echo "version        2023.01-ctnand-$id"
		echo "layout         $(sed -n 's/.*layout "\([^"]*\)".*/\1/p' "$LAYOUT" | head -n1)"
		echo "source_date    $SOURCE_DATE_EPOCH"
		if [ "$v" = sandbox ]; then echo "compiler       $(gcc --version | head -n1)"
		else echo "compiler       $(${CROSS_COMPILE}gcc --version | head -n1)"; fi
		echo "p6             $(have_p6 && echo "present: $P6" || echo "absent: $P6")"
		echo
		echo "# inputs (sha256)"
		echo "tarball        $TARBALL_SHA256  $(basename "$TARBALL")"
		while [ $# -gt 0 ] && [ "$1" != -- ]; do
			echo "patch          $(sha "$1")  $(basename "$1")"; shift
		done
		shift
		for f; do
			echo "fragment       $(sha "$f")  $(basename "$f")"
			case $f in "$src"/*) sed 's/^/                 generated: /' "$f" ;; esac
		done
		echo
		echo "# outputs (sha256, size)"
		for f in "$out"/*.bin "$out"/*.img "$out"/u-boot "$out"/u-boot.dtb "$out"/u-boot-initial-env; do
			if [ -f "$f" ]; then
				printf '%s  %9d  %s\n' "$(sha "$f")" "$(stat -c %s "$f")" "$(basename "$f")"
			fi
		done
	} > "$out/MANIFEST"
}

# ---- main -----------------------------------------------------------------
if [ "${1:-}" = --list ]; then
	for v in $VARIANTS_DEFAULT sandbox pristine; do
		printf '%-10s %s\n' "$v" "$(variant_about "$v")"
	done
	have_p6 && echo "P6: $P6" || echo "P6: not present ($P6); ctnand-rr is skipped"
	exit 0
fi

check_tools
command -v "${CROSS_COMPILE}gcc" >/dev/null || die "cross compiler ${CROSS_COMPILE}gcc not found"

if [ $# -eq 0 ]; then
	set -- $VARIANTS_DEFAULT
fi
for v; do
	if [ "$v" = ctnand-rr ] && ! have_p6; then
		log "skip ctnand-rr: P6 not present ($P6)"
		continue
	fi
	build_variant "$v"
done

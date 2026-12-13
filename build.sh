#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
#
# Reproducible build of the ctnand U-Boot: pristine U-Boot 2023.01 plus the
# patch stacks in patches/ and the read-retry patches P6 and P17.
set -euo pipefail

usage() {
	cat <<'EOT'
usage: ./build.sh [variant...]     build the named variants (default: the five
                                   board variants)
       ./build.sh --all            board variants, debug variants, sandbox
                                   and pristine
       ./build.sh --list           show the variants and what they contain
       ./build.sh -h | --help      this text

Every variant is built from a fresh copy of the pinned U-Boot tarball in
build/<variant>/ and its results go to out/<variant>/ (file list: README.md).
Several variants are built in parallel. The inputs come from ./fetch.sh;
build.sh itself never uses the network.

Environment:
  DL                 download directory of fetch.sh             [./dl]
  TARBALL            U-Boot 2023.01 tarball (sha256 is checked)  [$DL/u-boot-2023.01.tar.bz2]
  P6                 read-retry patch; a path that does not exist
                     builds without it and skips ctnand-rr       [$DL/ctnand-readretry/P6-...patch]
  P17                its SPL part, applied after P6 wherever P6
                     is; a path that does not exist leaves it
                     out                                         [$DL/ctnand-readretry/P17-...patch]
  LAYOUT             config fragment with MTDIDS/MTDPARTS        [$DL/ctnand-dt/generated/uboot-mtdparts.config]
  OUT                output directory                            [./out]
  WORK               build directory                             [./build]
  CROSS_COMPILE      ARM toolchain prefix                        [arm-linux-gnueabihf-]
  JOBS               parallel compile jobs in total              [number of CPUs]
  PARALLEL           variants built at the same time             [6]
  SOURCE_DATE_EPOCH  build date                                  [1796860800]
  KEEP_BUILD=1       keep build/<variant>/ (a git tree with one commit per
                     patch) after a successful build
  CTNAND_BUILD_ID    replaces the hash of the inputs in the version string;
                     only for comparing the binaries of two patch sets
  BEACON_IP          address that tiny.scr of the debug variants pings
                     (the bench PC; tests/bench/mk-tiny.sh)  [192.0.2.1]
EOT
}

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
DL=${DL:-$HERE/dl}
LOCK=$HERE/inputs.lock
TARBALL=${TARBALL:-$DL/u-boot-2023.01.tar.bz2}
P6=${P6:-$DL/ctnand-readretry/P6-hynix-h27ucg8t2atr-read-retry.patch}
P17=${P17:-$DL/ctnand-readretry/P17-spl-hynix-h27ucg8t2atr-read-retry.patch}
LAYOUT=${LAYOUT:-$DL/ctnand-dt/generated/uboot-mtdparts.config}
OUT=${OUT:-$HERE/out}
WORK=${WORK:-$HERE/build}
CROSS_COMPILE=${CROSS_COMPILE:-arm-linux-gnueabihf-}
JOBS=${JOBS:-$(nproc)}
PARALLEL=${PARALLEL:-6}
# 2026-12-10 00:00 UTC; fixes the version date and the uImage timestamps
export SOURCE_DATE_EPOCH=${SOURCE_DATE_EPOCH:-1796860800}
export LC_ALL=C TZ=UTC

PATCHES=$HERE/patches
CONFIGS=$HERE/configs

die() { echo "build.sh: ERROR: $*" >&2; exit 1; }
log() { echo "build.sh: $*"; }

# ---- variants -------------------------------------------------------------
# name : defconfig : patch stacks after the base series : extra fragments
# A stack is a directory of patches/ with a series file. "P6" is the
# read-retry patch, "P6?" the same if the file exists. NONE: no patch at all.
VARIANTS_BOARD="ctnand ctnand-rr ctnand-bc ctnand-rr-bc ctnand-t3"
# DEBUG ONLY (LED-CODES.md): the shipped default with the boot stage on the
# LEDs, and single-change isolation builds of it; never for a production image
VARIANTS_DEBUG="ctnand-rr-bc-dbg ctnand-rr-bc-dbg-norr ctnand-rr-bc-dbg-nobc ctnand-rr-bc-dbg-nopreboot ctnand-rr-bc-dbg-quiet"
VARIANTS_ALL="$VARIANTS_BOARD $VARIANTS_DEBUG sandbox sandbox-rr-bc sandbox-io1 pristine"
variant_spec() {
	case $1 in
	ctnand)    echo "Cubietruck_defconfig::" ;;
	ctnand-rr) echo "Cubietruck_defconfig:P6:" ;;
	ctnand-bc) echo "Cubietruck_defconfig:P6? bootcount:ctnand-bootcount.config" ;;
	ctnand-rr-bc) echo "Cubietruck_defconfig:P6 bootcount:ctnand-bootcount.config" ;;
	ctnand-t3) echo "Cubietruck_defconfig:P6? spl-test:ctnand-t3-test.config" ;;
	ctnand-rr-bc-dbg) echo "Cubietruck_defconfig:P6 bootcount debug-leds:ctnand-bootcount.config ctnand-dbg-leds.config" ;;
	ctnand-rr-bc-dbg-norr) echo "Cubietruck_defconfig:P6 bootcount debug-leds:ctnand-bootcount.config ctnand-dbg-leds.config ctnand-dbg-norr.config" ;;
	ctnand-rr-bc-dbg-nobc) echo "Cubietruck_defconfig:P6 bootcount debug-leds:ctnand-dbg-leds.config ctnand-dbg-nobc.config" ;;
	ctnand-rr-bc-dbg-nopreboot) echo "Cubietruck_defconfig:P6 bootcount debug-leds:ctnand-bootcount.config ctnand-dbg-leds.config ctnand-dbg-nopreboot.config" ;;
	ctnand-rr-bc-dbg-quiet) echo "Cubietruck_defconfig:P6 bootcount debug-leds debug-quiet:ctnand-bootcount.config ctnand-dbg-leds.config ctnand-dbg-quiet.config" ;;
	sandbox)   echo "sandbox_defconfig:sandbox:sandbox-ctnand.config" ;;
	sandbox-rr-bc) echo "sandbox_defconfig:P6 bootcount sandbox sandbox-bc:sandbox-ctnand.config sandbox-rr-bc.config" ;;
	sandbox-io1) echo "sandbox_defconfig:sandbox:sandbox-ctnand.config sandbox-io1.config" ;;
	pristine)  echo "Cubietruck_defconfig:NONE:" ;;
	*) return 1 ;;
	esac
}
variant_about() {
	case $1 in
	ctnand)    echo "production image, base series without P6" ;;
	ctnand-rr) echo "production image, base series + P6 read-retry" ;;
	ctnand-bc) echo "base [+ P6] + boot counter P9 (optional feature)" ;;
	ctnand-rr-bc) echo "base + P6 read-retry + P9 boot counter: the shipped default" ;;
	ctnand-t3) echo "base [+ P6] + P5: TEST SPL that loads U-Boot from NAND when FEL-started (bench T3 only)" ;;
	ctnand-rr-bc-dbg) echo "DEBUG: ctnand-rr-bc + boot stage on the LEDs (LED-CODES.md)" ;;
	ctnand-rr-bc-dbg-norr) echo "DEBUG: ctnand-rr-bc-dbg, P6 read-retry set-up off" ;;
	ctnand-rr-bc-dbg-nobc) echo "DEBUG: ctnand-rr-bc-dbg, boot counter (P9) off" ;;
	ctnand-rr-bc-dbg-nopreboot) echo "DEBUG: ctnand-rr-bc-dbg, no preboot (usb start)" ;;
	ctnand-rr-bc-dbg-quiet) echo "DEBUG: ctnand-rr-bc-dbg without console output (timing of ctnand-rr-bc)" ;;
	sandbox)   echo "host sandbox build with a NAND emulator, for tests/ only" ;;
	sandbox-rr-bc) echo "sandbox with P6, P9 and an emulated AXP209 data buffer, for tests/ only" ;;
	sandbox-io1) echo "sandbox with a 1-page UBI minimum I/O unit (MTD_UBI_MIN_IO_PAGES=1), for tests/ only" ;;
	pristine)  echo "unpatched tree, same fragments: warning baseline for tests/" ;;
	esac
}

have_p6() { [ -f "$P6" ]; }
have_p17() { [ -f "$P17" ]; }

is_sandbox() { case $1 in sandbox*) return 0 ;; *) return 1 ;; esac; }

is_debug() { case " $VARIANTS_DEBUG " in *" $1 "*) return 0 ;; *) return 1 ;; esac; }

sha() { sha256sum "$1" | cut -d' ' -f1; }

# ---- helpers --------------------------------------------------------------
check_tools() {
	local t
	for t in git make gcc bison flex python3 sha256sum tar bzip2 awk; do
		command -v "$t" >/dev/null || die "missing host tool: $t"
	done
}

# Files below $DL must match inputs.lock; files given through TARBALL, P6 or
# LAYOUT from elsewhere are the caller's choice and are only recorded.
verify_locked() { # file
	local rel want
	case $1 in "$DL"/*) rel=${1#"$DL"/} ;; *) return 0 ;; esac
	want=$(awk -v f="$rel" '$3 == f { print $2 }' "$LOCK")
	[ -n "$want" ] || return 0
	[ "$(sha "$1")" = "$want" ] || die "sha256 mismatch (inputs.lock): $1"
}

check_inputs() {
	local tarball_sha
	tarball_sha=$(awk '$3 == "u-boot-2023.01.tar.bz2" { print $2 }' "$LOCK")
	[ -n "$tarball_sha" ] || die "no tarball entry in $LOCK"
	[ -f "$TARBALL" ] || die "U-Boot tarball not found: $TARBALL (run ./fetch.sh)"
	[ "$(sha "$TARBALL")" = "$tarball_sha" ] || die "not the pristine U-Boot 2023.01 tarball (sha256 mismatch): $TARBALL"
	[ -f "$LAYOUT" ] || die "layout fragment not found: $LAYOUT (run ./fetch.sh)"
	verify_locked "$LAYOUT"
	if have_p6; then verify_locked "$P6"; fi
	if have_p17; then verify_locked "$P17"; fi
	TARBALL_SHA256=$tarball_sha
}

# transient commits in the build tree: neutral committer, fixed date
gitc() {
	local d=$1; shift
	GIT_AUTHOR_NAME=ctnand-build GIT_AUTHOR_EMAIL=build@invalid \
	GIT_COMMITTER_NAME=ctnand-build GIT_COMMITTER_EMAIL=build@invalid \
	GIT_AUTHOR_DATE="@$SOURCE_DATE_EPOCH" GIT_COMMITTER_DATE="@$SOURCE_DATE_EPOCH" \
		git -C "$d" -c commit.gpgsign=false -c core.hooksPath=/dev/null "$@"
}

unpack() { # dir
	rm -rf "$1"
	mkdir -p "$1"
	tar -xjf "$TARBALL" -C "$1" --strip-components=1
	git -C "$1" init -q
	git -C "$1" add -A
	gitc "$1" commit -q -m "U-Boot v2023.01 (pristine tarball)"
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

# Patch files of a stack (a directory with a series file), one per line
stack_patches() { # dir
	local dir=$1 p
	[ -f "$dir/series" ] || die "no series file in $dir"
	while read -r p; do
		p=${p%%#*}
		p=${p%"${p##*[![:space:]]}"}
		[ -n "$p" ] || continue
		[ -f "$dir/$p" ] || die "$dir/series names a missing patch: $p"
		echo "$dir/$p"
	done < "$dir/series"
}

# Bool symbols that a patch adds (+config FOO / +	bool), one per line
patch_new_bools() {
	awk '/^\+config [A-Z0-9_]+/ { sym=$2; next }
	     sym && /^\+[ \t]+bool/ { print sym; sym=""; next }
	     { sym="" }' "$1"
}

# Symbol of a fragment line ("CONFIG_X=..." or "# CONFIG_X is not set"), or
# nothing for any other line
frag_sym() {
	case $1 in
	CONFIG_*=*) echo "${1%%=*}" ;;
	"# CONFIG_"*" is not set") local s=${1#\# }; echo "${s%% *}" ;;
	esac
}

# Every line of every fragment must be in .config ("is not set" lines may
# also be absent when the symbol does not exist here), unless a later
# fragment sets the same symbol: merge_config.sh lets the last one win
# (sandbox-io1.config overrides a line of sandbox-ctnand.config).
check_fragments() { # config frag...
	local cfg=$1 f line sym bad=0 i; shift
	local -a frags=("$@")
	for ((i = 0; i < ${#frags[@]}; i++)); do
		f=${frags[i]}
		while IFS= read -r line; do
			sym=$(frag_sym "$line")
			[ -n "$sym" ] || continue
			if [ $((i + 1)) -lt ${#frags[@]} ] &&
			   grep -qE "^($sym=|# $sym is not set\$)" "${frags[@]:i+1}"; then
				continue
			fi
			case $line in
			CONFIG_*=*)
				grep -qxF -- "$line" "$cfg" || { echo "  not in .config: $line   ($f)"; bad=1; } ;;
			*)
				if grep -q "^$sym=" "$cfg"; then
					echo "  set although the fragment unsets it: $(grep "^$sym=" "$cfg")   ($f)"; bad=1
				fi ;;
			esac
		done < "$f"
	done
	return "$bad"
}

kval() { sed -n "s/^$1=//p" "$2" | tr -d '"'; }

# ---- one variant ----------------------------------------------------------
build_variant() { # variant jobs
	local v=$1 jobs=$2 spec defconfig stacks frags src out id p f s list with_p6=0 with_p17=0
	spec=$(variant_spec "$v") || die "unknown variant $v (see --list)"
	IFS=: read -r defconfig stacks frags <<<"$spec"
	src=$WORK/$v
	out=$OUT/$v

	local -a plist=() flist=() more=()
	if [ "$stacks" != NONE ]; then
		# through a variable, so that an error in a series file stops the build
		list=$(stack_patches "$PATCHES")
		mapfile -t plist <<<"$list"
		for s in $stacks; do
			case $s in
			P6)  have_p6 || die "variant $v needs P6, not found: $P6 (run ./fetch.sh)"
			     plist+=("$P6"); with_p6=1 ;;
			P6\?) if have_p6; then plist+=("$P6"); with_p6=1; fi ;;
			*)   list=$(stack_patches "$PATCHES/$s")
			     mapfile -t more <<<"$list"
			     plist+=("${more[@]}") ;;
			esac
			# P17 (the SPL part of the read-retry support) right after P6
			if [ "${s%\?}" = P6 ] && [ "$with_p6" = 1 ] && have_p17; then
				plist+=("$P17"); with_p17=1
			fi
		done
	fi
	if is_sandbox "$v"; then
		# boot-logic symbols are compared with ctnand.config by tests/
		flist=("$LAYOUT")
		for f in $frags; do flist+=("$CONFIGS/$f"); done
	else
		flist=("$CONFIGS/ctnand.config" "$LAYOUT")
		for f in $frags; do flist+=("$CONFIGS/$f"); done
	fi

	log "=== $v: $(variant_about "$v")"
	unpack "$src"
	for p in "${plist[@]}"; do
		log "$v: apply ${p#"$PATCHES"/}"
		apply_patch "$src" "$p"
	done

	# P6 adds its own Kconfig switches: enable every bool it introduces,
	# except one that a fragment of the variant switches off (isolation
	# builds). The same for P17's, on the board variants: its option is
	# for the sunxi SPL, which the sandbox does not have.
	local rrfrag=$src/ctnand-p6.config sym rrsyms
	if [ "$with_p6" = 1 ]; then
		: > "$rrfrag"
		rrsyms=$(patch_new_bools "$P6")
		if [ "$with_p17" = 1 ] && ! is_sandbox "$v"; then
			rrsyms="$rrsyms $(patch_new_bools "$P17")"
		fi
		for sym in $rrsyms; do
			if grep -qxF "# CONFIG_$sym is not set" "${flist[@]}"; then
				log "$v: CONFIG_$sym of P6/P17 stays off (variant fragment)"
				continue
			fi
			echo "CONFIG_$sym=y" >> "$rrfrag"
		done
		[ -s "$rrfrag" ] || log "note: no P6 bool Kconfig symbol enabled"
		flist+=("$rrfrag")
	fi

	# The inputs fix the version suffix, so the banner names the exact
	# build. Patches are named relative to patches/ (P6 by its file name).
	{
		echo "tarball $TARBALL_SHA256 u-boot-2023.01.tar.bz2"
		for p in "${plist[@]}"; do
			case $p in "$PATCHES"/*) f=${p#"$PATCHES"/} ;; *) f=$(basename "$p") ;; esac
			echo "patch $(sha "$p") $f"
		done
		for f in "${flist[@]}"; do echo "fragment $(sha "$f") $(basename "$f")"; done
		echo "defconfig $defconfig"
	} > "$src/ctnand-inputs.txt"
	id=${CTNAND_BUILD_ID:-$(sha "$src/ctnand-inputs.txt" | cut -c1-8)}

	# configure
	local -a mk=(make -C "$src")
	is_sandbox "$v" || mk+=(CROSS_COMPILE="$CROSS_COMPILE")
	"${mk[@]}" -s "$defconfig" >/dev/null
	(cd "$src" && ./scripts/kconfig/merge_config.sh -m .config "${flist[@]}" >"$src/merge.log" 2>&1) \
		|| { cat "$src/merge.log"; die "$v: merge_config failed"; }
	"${mk[@]}" -s olddefconfig >/dev/null
	if [ "$v" != pristine ]; then
		check_fragments "$src/.config" "${flist[@]}" \
			|| die "$v: fragment lines missing from .config (patch not applied, or symbol renamed?)"
	fi

	# build; binman needs pylibfdt (swig), which is optional here
	local binman=0
	if python3 -c 'import libfdt' 2>/dev/null; then binman=1; fi
	local -a targets
	if is_sandbox "$v"; then
		targets=(u-boot u-boot.dtb)
	else
		targets=(u-boot.img u-boot-dtb.bin spl/sunxi-spl.bin spl/sunxi-spl-with-ecc.bin u-boot-initial-env)
		[ "$binman" = 0 ] || targets+=(all)
	fi
	local -a mkargs=(LOCALVERSION="-ctnand-$id" KBUILD_BUILD_USER=ctnand KBUILD_BUILD_HOST=build)
	[ "$binman" = 1 ] || mkargs+=(CONFIG_PYLIBFDT=)
	! is_sandbox "$v" || mkargs+=(NO_SDL=1)
	log "$v: make ${targets[*]}  (LOCALVERSION=-ctnand-$id, -j$jobs)"
	if ! "${mk[@]}" "${mkargs[@]}" -j"$jobs" "${targets[@]}" > "$src/build.log" 2>&1; then
		tail -n 40 "$src/build.log"
		die "$v: build failed, full log in $src/build.log"
	fi

	rm -rf "$out"; mkdir -p "$out"
	cp "$src/build.log" "$src/.config" "$src/ctnand-inputs.txt" "$out/"
	# warnings without the build directory, comparable between variants
	grep -E '(^|[^a-z])warning:' "$src/build.log" | sed "s|$src/||g" > "$out/warnings.txt" || true
	"${mk[@]}" -s savedefconfig >/dev/null && cp "$src/defconfig" "$out/defconfig"

	case $v in
	sandbox*)
		# mkimage of the same tree builds the FIT images of the tests
		cp "$src/u-boot" "$src/u-boot.dtb" "$src/tools/mkimage" "$out/" ;;
	pristine)
		collect_arm "$src" "$out" "$binman"
		# U-Boot's checkpatch for tests/check-patches.sh
		mkdir -p "$out/checkpatch"
		cp "$src/scripts/checkpatch.pl" "$src/scripts/spelling.txt" \
		   "$src/scripts/const_structs.checkpatch" "$src/.checkpatch.conf" "$out/checkpatch/" ;;
	*)
		collect_arm "$src" "$out" "$binman"
		if is_debug "$v"; then
			# the FEL test script of LED-CODES.md, made with this tree's mkimage
			MKIMAGE="$src/tools/mkimage" "$HERE/tests/bench/mk-tiny.sh" \
				"${BEACON_IP:-192.0.2.1}" "$out/tiny.scr"
		fi ;;
	esac
	manifest "$v" "$src" "$out" "$id" "$with_p6" "$with_p17"
	[ "${KEEP_BUILD:-0}" = 1 ] || rm -rf "$src"
	log "$v: done, $out"
}

collect_arm() { # src out binman
	local src=$1 out=$2 binman=$3 cfg=$1/.config pad spl max img limit
	cp "$src/spl/sunxi-spl.bin" "$src/spl/sunxi-spl-with-ecc.bin" "$src/spl/u-boot-spl.bin" \
	   "$src/u-boot.img" "$src/u-boot-dtb.bin" "$src/u-boot-initial-env" "$out/"
	cp "$src/dts/dt.dtb" "$out/u-boot.dtb"
	# the SPL ELF without debug information: tests/check-static.py computes
	# the worst-case SRAM stack from it
	"${CROSS_COMPILE}objcopy" --strip-debug "$src/spl/u-boot-spl" "$out/u-boot-spl.elf"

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
	spl=$(stat -c %s "$src/spl/u-boot-spl.bin")
	[ "$spl" -le "$max" ] || die "u-boot-spl.bin ($spl B) exceeds SPL_MAX_SIZE ($max B)"
	img=$(stat -c %s "$src/u-boot.img")
	limit=$(( $(kval CONFIG_SYS_NAND_BLOCK_SIZE "$cfg") - $(kval CONFIG_SYS_NAND_PAGE_SIZE "$cfg") ))
	[ "$img" -le "$limit" ] || die "u-boot.img ($img B) does not fit one block minus one page ($limit B)"
	echo "$spl $max $img $limit" > "$out/.sizes"
}

# The manifest names no host path, so that two builds of the same inputs in
# different directories give the same file.
manifest() { # variant src out id with_p6 with_p17
	local v=$1 src=$2 out=$3 id=$4 with_p6=$5 with_p17=$6 f kind hash name spl max img limit
	{
		echo "# ctnand U-Boot build manifest"
		echo "variant        $v"
		echo "version        2023.01-ctnand-$id"
		echo "layout         $(sed -n 's/.*layout "\([^"]*\)".*/\1/p' "$LAYOUT" | head -n1)"
		echo "source_date    $SOURCE_DATE_EPOCH"
		if is_sandbox "$v"; then echo "compiler       $(gcc --version | head -n1)"
		else echo "compiler       $("${CROSS_COMPILE}gcc" --version | head -n1)"; fi
		if [ "$with_p6" = 1 ] && grep -qx 'CONFIG_SPL_NAND_HYNIX_H27UCG8T2ATR_READ_RETRY=y' "$src/.config"; then
			echo "read_retry     yes (P6; in the SPL: P17)"
		elif [ "$with_p6" = 1 ] && [ -s "$src/ctnand-p6.config" ]; then
			echo "read_retry     yes (P6$([ "$with_p17" = 1 ] && echo '; P17 applied, not in this build'))"
		elif [ "$with_p6" = 1 ]; then
			echo "read_retry     no (P6 applied, its options off by a variant fragment)"
		else
			echo "read_retry     no"
		fi
		is_debug "$v" && echo "debug          YES: boot stage on the LEDs (LED-CODES.md); not for a production image"
		if [ -f "$out/.sizes" ]; then
			read -r spl max img limit < "$out/.sizes"
			echo "spl_size       $spl of $max B ($((max - spl)) free)"
			echo "uboot_size     $img of $limit B ($((limit - img)) free)"
			rm -f "$out/.sizes"
		fi
		echo
		echo "# inputs (sha256)"
		while read -r kind hash name; do
			if [ "$kind" = defconfig ]; then
				printf '%-14s %s\n' "$kind" "$hash"
				continue
			fi
			printf '%-14s %s  %s\n' "$kind" "$hash" "$name"
			if [ "$name" = ctnand-p6.config ]; then
				sed 's/^/                 generated: /' "$src/ctnand-p6.config"
			fi
		done < "$src/ctnand-inputs.txt"
		echo
		echo "# outputs (sha256, size)"
		for f in "$out"/*.bin "$out"/*.img "$out"/u-boot "$out"/u-boot.dtb "$out"/u-boot-initial-env "$out"/*.scr; do
			if [ -f "$f" ]; then
				printf '%s  %9d  %s\n' "$(sha "$f")" "$(stat -c %s "$f")" "$(basename "$f")"
			fi
		done
	} > "$out/MANIFEST"
}

# ---- main -----------------------------------------------------------------
variants=()
for arg; do
	case $arg in
	-h|--help) usage; exit 0 ;;
	--list)
		for v in $VARIANTS_ALL; do
			printf '%-27s %s\n' "$v" "$(variant_about "$v")"
		done
		if have_p6; then echo "P6: $P6"
		else echo "P6: not present ($P6); ctnand-rr, ctnand-rr-bc and sandbox-rr-bc are skipped"; fi
		if have_p17; then echo "P17: $P17"
		else echo "P17: not present ($P17); the SPL is built without read-retry"; fi
		exit 0 ;;
	--all) read -r -a variants <<<"$VARIANTS_ALL" ;;
	-*) usage >&2; exit 2 ;;
	*) variant_spec "$arg" >/dev/null || die "unknown variant: $arg (see --list)"
	   variants+=("$arg") ;;
	esac
done
[ ${#variants[@]} -gt 0 ] || read -r -a variants <<<"$VARIANTS_BOARD"

case $JOBS$PARALLEL in *[!0-9]*|'') die "JOBS and PARALLEL must be numbers" ;; esac
[ "$JOBS" -ge 1 ] || die "JOBS must be at least 1"
check_tools
check_inputs
todo=()
for v in "${variants[@]}"; do
	if [[ $(variant_spec "$v") =~ :P6[[:space:]:] ]] && ! have_p6; then
		log "skip $v: P6 not present ($P6)"
		continue
	fi
	if ! is_sandbox "$v"; then
		command -v "${CROSS_COMPILE}gcc" >/dev/null || die "cross compiler ${CROSS_COMPILE}gcc not found"
	fi
	todo+=("$v")
done
[ ${#todo[@]} -gt 0 ] || die "nothing to build"
mkdir -p "$OUT" "$WORK"

par=$PARALLEL
[ "$par" -le ${#todo[@]} ] || par=${#todo[@]}
[ "$par" -ge 1 ] || par=1
if [ "$par" = 1 ]; then
	for v in "${todo[@]}"; do build_variant "$v" "$JOBS"; done
	exit 0
fi

# Several variants at a time. Much of a build is serial (unpack, configure,
# link), so the compile jobs are oversubscribed by a factor of two. Each
# variant writes to its own log; a failed one shows the end of its log.
jobs_each=$(( (2 * JOBS + par - 1) / par ))
mkdir -p "$WORK/log"
failed=()
running=()
reap() { # wait for the oldest running variant
	local v=${running[0]%%:*} pid=${running[0]##*:}
	running=("${running[@]:1}")
	if wait "$pid"; then
		tail -n 1 "$WORK/log/$v.log"
	else
		failed+=("$v")
		echo "build.sh: $v FAILED, end of $WORK/log/$v.log:" >&2
		tail -n 45 "$WORK/log/$v.log" >&2
	fi
}
log "building ${todo[*]} ($par at a time, -j$jobs_each each)"
for v in "${todo[@]}"; do
	[ ${#running[@]} -lt "$par" ] || reap
	( build_variant "$v" "$jobs_each" ) > "$WORK/log/$v.log" 2>&1 &
	running+=("$v:$!")
done
while [ ${#running[@]} -gt 0 ]; do reap; done
[ ${#failed[@]} -eq 0 ] || die "failed: ${failed[*]}"

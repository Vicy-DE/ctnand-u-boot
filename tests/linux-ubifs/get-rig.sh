#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
#
# Fetch and build the ctnand QEMU rig that tests/linux-ubifs needs: Debian's
# armmp kernel with an initramfs that holds the simmlc and mlcguard modules.
set -euo pipefail

RIG_REPO=${RIG_REPO:-https://github.com/Vicy-DE/ctnand-qemu-rig}
RIG_COMMIT=${RIG_COMMIT:-7eed33e26597d0b84f7b87d19103b28bfa28c54f}
# The mlcguard that the board runs: write units (unit_pages, 2 for the
# H27UCG8T2ATR-BC), newer than the one the rig pins
MLCGUARD_REPO=${MLCGUARD_REPO:-https://github.com/Vicy-DE/mlcguard}
MLCGUARD_COMMIT=${MLCGUARD_COMMIT:-7e6d7d4913eb7cbe4b2b550d96ae5e5806231ecb}

usage() {
	cat <<EOT
usage: tests/linux-ubifs/get-rig.sh

Checks out $RIG_REPO
at the pinned commit ${RIG_COMMIT:0:12} into \$DL/ctnand-qemu-rig, and
$MLCGUARD_REPO
at the pinned commit ${MLCGUARD_COMMIT:0:12} (write units, unit_pages=1 or 2;
the commit the rig pins has none) into \$DL/mlcguard-<commit>, and runs the
rig's build-all.sh with that mlcguard: it downloads the pinned Debian
packages (about 76 MB) and cross-compiles the two kernel modules. The result
is \$DL/ctnand-qemu-rig/out (vmlinuz, initrd.img), where the tests look for
it. Nothing is installed and no module is loaded on this host; the modules
only ever run inside QEMU.

Host tools: those of the rig's README (git, curl, dpkg-deb, xz, cpio,
fakeroot, make, the ARM cross compiler, python3) and qemu-system-arm.

Environment: DL (default ./dl), RIG_REPO, RIG_COMMIT, MLCGUARD_REPO,
MLCGUARD_COMMIT (full commit ids; a repository may be a local clone).
A rig built elsewhere can be used instead: QEMU_RIG=<its out directory>;
its mlcguard must have the unit_pages parameter.
EOT
}

case ${1:-} in
-h|--help) usage; exit 0 ;;
'') ;;
*) usage >&2; exit 2 ;;
esac

UB=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
DL=${DL:-$UB/dl}
RIG=$DL/ctnand-qemu-rig

die() { echo "get-rig.sh: ERROR: $*" >&2; exit 1; }
command -v git >/dev/null || die "missing host tool: git"

head_of() { git -C "$1" rev-parse --verify -q 'HEAD^{commit}' 2>/dev/null || true; }

if [ ! -d "$RIG/.git" ] || [ "$(head_of "$RIG")" != "$RIG_COMMIT" ]; then
	echo "get-rig.sh: fetch $RIG_REPO @ ${RIG_COMMIT:0:12}"
	mkdir -p "$RIG"
	[ -d "$RIG/.git" ] || git -C "$RIG" init -q
	git -C "$RIG" fetch -q --depth 1 "$RIG_REPO" "$RIG_COMMIT" ||
		die "cannot fetch commit $RIG_COMMIT from $RIG_REPO"
	git -C "$RIG" -c advice.detachedHead=false checkout -q --detach FETCH_HEAD
	[ "$(head_of "$RIG")" = "$RIG_COMMIT" ] || die "fetched commit is not $RIG_COMMIT"
fi

# The rig's kernel package is the one that fetch.sh has already verified
# for the other tests (same sha256 pin on both sides): spare the rig that
# download. The rig checks the hash again and ignores a file it does not
# expect.
for deb in "$DL"/debian/linux-image-*-armmp_*_armhf.deb; do
	if [ -f "$deb" ] && [ ! -e "$RIG/dl/linux-image-armmp/$(basename "$deb")" ]; then
		mkdir -p "$RIG/dl/linux-image-armmp"
		cp "$deb" "$RIG/dl/linux-image-armmp/"
	fi
done

MG=$DL/mlcguard-$MLCGUARD_COMMIT
if [ "$(head_of "$MG")" != "$MLCGUARD_COMMIT" ]; then
	echo "get-rig.sh: fetch $MLCGUARD_REPO @ ${MLCGUARD_COMMIT:0:12}"
	rm -rf "$MG.part" "$MG"
	mkdir -p "$MG.part"
	git -C "$MG.part" init -q
	git -C "$MG.part" fetch -q --depth 1 "$MLCGUARD_REPO" "$MLCGUARD_COMMIT" ||
		die "cannot fetch commit $MLCGUARD_COMMIT from $MLCGUARD_REPO"
	git -C "$MG.part" -c advice.detachedHead=false checkout -q --detach FETCH_HEAD
	[ "$(head_of "$MG.part")" = "$MLCGUARD_COMMIT" ] || die "fetched commit is not $MLCGUARD_COMMIT"
	mv "$MG.part" "$MG"
fi

# fetch-debs, module build with that mlcguard (the rig copies its sources
# and never writes them), initramfs
(cd "$RIG" && MLCGUARD_SRC=$MG ./build-all.sh)

for f in vmlinuz initrd.img; do
	[ -f "$RIG/out/$f" ] || die "the rig build did not produce out/$f"
done
grep -q "commit ${MLCGUARD_COMMIT:0:12}" "$RIG/out/logs/mlcguard-origin.txt" ||
	die "the rig's mlcguard is not ${MLCGUARD_COMMIT:0:12}: $(cat "$RIG/out/logs/mlcguard-origin.txt")"
echo "get-rig.sh: rig ready in $RIG/out"

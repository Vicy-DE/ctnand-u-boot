#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
#
# Fetch and build the ctnand QEMU rig that tests/linux-ubifs needs: Debian's
# armmp kernel with an initramfs that holds the simmlc and mlcguard modules.
set -euo pipefail

RIG_REPO=${RIG_REPO:-https://github.com/Vicy-DE/ctnand-qemu-rig}
RIG_COMMIT=${RIG_COMMIT:-7eed33e26597d0b84f7b87d19103b28bfa28c54f}

usage() {
	cat <<EOT
usage: tests/linux-ubifs/get-rig.sh

Checks out $RIG_REPO
at the pinned commit ${RIG_COMMIT:0:12} into \$DL/ctnand-qemu-rig and runs its
build-all.sh: it downloads the pinned Debian packages (about 76 MB) and the
pinned mlcguard sources, and cross-compiles the two kernel modules. The
result is \$DL/ctnand-qemu-rig/out (vmlinuz, initrd.img), where the tests
look for it. Nothing is installed and no module is loaded on this host; the
modules only ever run inside QEMU.

Host tools: those of the rig's README (git, curl, dpkg-deb, xz, cpio,
fakeroot, make, the ARM cross compiler, python3) and qemu-system-arm.

Environment: DL (default ./dl), RIG_REPO, RIG_COMMIT (a full commit id).
A rig built elsewhere can be used instead: QEMU_RIG=<its out directory>.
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

# fetch-debs, the pinned mlcguard commit, module build, initramfs
(cd "$RIG" && env -u MLCGUARD_SRC ./build-all.sh)

for f in vmlinuz initrd.img; do
	[ -f "$RIG/out/$f" ] || die "the rig build did not produce out/$f"
done
echo "get-rig.sh: rig ready in $RIG/out"

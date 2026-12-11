# SPDX-License-Identifier: GPL-2.0-or-later
"""Where the tests find their inputs and outputs.

Defaults are the directories of fetch.sh (dl/) and build.sh (out/); each
path can be replaced through the environment variable of the same name.
"""

import os
import sys

UB = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DL = os.environ.get("DL") or os.path.join(UB, "dl")
OUT = os.environ.get("OUT") or os.path.join(UB, "out")
# test images and logs
TEST_WORK = os.environ.get("TEST_WORK") or os.path.join(UB, "tests", "work")

# Debian kernel whose zImage and DTB the test images contain
KVER = "6.12.121+deb13-armmp"


def _dl(env, *rel):
    return os.environ.get(env) or os.path.join(DL, *rel)


LAYOUT_JSON = _dl("LAYOUT_JSON", "ctnand-dt", "layout.json")
DTBO = _dl("DTBO", "ctnand-dt", "ctnand.dtbo")
VMLINUZ = _dl("VMLINUZ", "debian", "linux-image", "boot", "vmlinuz-" + KVER)
DTB = _dl("DTB", "debian", "linux-image", "usr", "lib", "linux-image-" + KVER,
          "sun7i-a20-cubietruck.dtb")
MKFS_UBIFS = _dl("MKFS_UBIFS", "bin", "mkfs.ubifs")
UBINIZE = _dl("UBINIZE", "bin", "ubinize")
MKIMAGE = os.environ.get("MKIMAGE") or os.path.join(OUT, "sandbox", "mkimage")
# Linux side of tests/linux-ubifs: a directory with vmlinuz and initrd.img of
# the ctnand QEMU rig (Debian armmp kernel, simmlc and mlcguard modules).
# $QEMU_RIG, else the rig that tests/linux-ubifs/get-rig.sh builds below dl/,
# else a ctnand-qemu-rig checkout next to this repository.
QEMU_RIG = os.environ.get("QEMU_RIG") or next(
    (d for d in (os.path.join(DL, "ctnand-qemu-rig", "out"),
                 os.path.join(os.path.dirname(UB), "ctnand-qemu-rig", "out"))
     if os.path.exists(os.path.join(d, "initrd.img"))),
    os.path.join(DL, "ctnand-qemu-rig", "out"))


# ctnand-bootchain, the Linux tool that writes the FIT slots (package source
# directory "ctnand-bootchain" of cubietruck-nand/ctnand-debian/bootchain).
# Optional: when present, tests/sandbox/mkimages.py builds the slot FITs with
# its fit.py as well and requires the same bytes, and takes the FITs that its
# QEMU test wrote ($BOOTCHAIN_FITS, default <bootchain>/work/qemu/results:
# boot-a.bin, boot-b.bin) for two more scenarios.
BOOTCHAIN = os.environ.get("BOOTCHAIN") or next(
    (d for d in (os.path.join(os.path.dirname(UB), "cubietruck-nand", "ctnand-debian", "bootchain",
                              "ctnand-bootchain"),)
     if os.path.exists(os.path.join(d, "ctnand_bootchain", "fit.py"))), None)
BOOTCHAIN_FITS = os.environ.get("BOOTCHAIN_FITS") or (
    os.path.join(os.path.dirname(BOOTCHAIN), "work", "qemu", "results") if BOOTCHAIN else None)


def require(*paths):
    """Exit with a hint if an input is missing."""
    missing = [p for p in paths if not os.path.exists(p)]
    if missing:
        sys.exit("missing: %s\n(run ./fetch.sh for inputs, ./build.sh --all for outputs)"
                 % ", ".join(missing))

#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Build the NAND images for the sandbox boot-flow tests (run.py).

Inputs (from fetch.sh and build.sh, see tests/inputs.py): Debian's armmp
kernel and Cubietruck DTB, the ctnand overlay and layout.json of ctnand-dt,
Debian's mkfs.ubifs/ubinize 2.3.0, and mkimage of the sandbox build.
Output: tests/work/ with NAND images (*.nand, sparse), payload files and
facts.json (CRC of every kernel/initrd, NAND pages for fault injection).

The root filesystem is built like a Debian /boot on UBIFS: two kernels
with initrd and DTB, ctnand.dtbo, and an extlinux.conf as written by
u-boot-menu (fdtdir + fdtoverlays, prompt 0). UBIFS uses zstd. The FIT
slots hold two further kernels, so that every boot path is identified
by the CRC of the kernel it starts.

UBI and UBIFS have the minimum I/O unit of the board: mlcguard's
unit_pages of layout.json (2: 16384 bytes, VID header at 16384, data at
32768), or --min-io-pages N (1 for the images of the sandbox-io1 build).
The image "other-min-io" holds a UBI with the other unit (1 page if N > 1,
else 2), which U-Boot must refuse without writing.

Usage: mkimages.py [--min-io-pages N] [work directory]

The slot FITs have the format of ctnand-bootchain, the Linux tool that
writes them, including /ctnand,generation, which orders the slots in
U-Boot. With the tool at hand (tests/inputs.py: BOOTCHAIN), its fit.py
builds each of them as well and must give the same bytes and read the
same generation, and the two FITs that its QEMU test wrote go into the
images "tool-*".
"""

import hashlib
import json
import os
import random
import shutil
import struct
import subprocess
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import inputs as I         # noqa: E402
import nandimg as N        # noqa: E402

KVER_A = I.KVER
KVER_B = "6.12.120+deb13-armmp"                        # "previous" kernel (l1)
VMLINUZ, DTB, DTBO, LAYOUT = I.VMLINUZ, I.DTB, I.DTBO, I.LAYOUT_JSON
MKIMAGE, MKFS, UBINIZE = I.MKIMAGE, I.MKFS_UBIFS, I.UBINIZE

MAX_LEB = 3820                              # 3904 PEBs - 80 bad reserve - 4
APPEND = "root=ubi0:rootfs rootfstype=ubifs ro panic=10"
# build.sh's SOURCE_DATE_EPOCH, as the FIT timestamp and ctnand,created
SOURCE_DATE = 1796860800

# The slot format of ctnand-bootchain: the ITS of its fit.py, verbatim. The
# root node carries the tool's metadata; ctnand,generation is one 32-bit
# cell, higher = written later (README.md, "FIT generation contract").
CONTRACT_ITS = '''/dts-v1/;
/ {
	description = "%(description)s";
	#address-cells = <1>;
	ctnand,slot = "%(slot)s";
	ctnand,kernel-release = "%(release)s";
	ctnand,generation = <%(generation)d>;
	ctnand,source-id = "%(source_id)s";
	ctnand,created = <%(created)d>;
	images {
		kernel-1 {
			description = "Linux %(release)s";
			data = /incbin/("kernel");
			type = "kernel"; arch = "arm"; os = "linux"; compression = "none";
			load = <%(load)#x>; entry = <%(load)#x>;
			hash-1 { algo = "sha256"; };
		};
		ramdisk-1 {
			description = "initramfs %(release)s";
			data = /incbin/("initrd");
			type = "ramdisk"; arch = "arm"; os = "linux"; compression = "none";
			hash-1 { algo = "sha256"; };
		};
		fdt-1 {
			description = "DTB + ctnand.dtbo";
			data = /incbin/("merged.dtb");
			type = "flat_dt"; arch = "arm"; compression = "none";
			hash-1 { algo = "sha256"; };
		};
	};
	configurations {
		default = "conf-1";
		conf-1 { kernel = "kernel-1"; ramdisk = "ramdisk-1"; fdt = "fdt-1"; };
	};
};
'''

# The format before ctnand-bootchain (tests/bench/make-fit.sh): no ctnand,*
# properties, so no generation
LEGACY_ITS = '''/dts-v1/;
/ {
	description = "ctnand %(slot)s";
	#address-cells = <1>;
	images {
		kernel-1 {
			description = "kernel"; data = /incbin/("kernel");
			type = "kernel"; arch = "arm"; os = "linux"; compression = "none";
			load = <0x42000000>; entry = <0x42000000>;
			hash-1 { algo = "sha256"; };
		};
		ramdisk-1 {
			description = "initrd"; data = /incbin/("initrd");
			type = "ramdisk"; arch = "arm"; os = "linux"; compression = "none";
			hash-1 { algo = "sha256"; };
		};
		fdt-1 {
			description = "dtb + ctnand.dtbo"; data = /incbin/("merged.dtb");
			type = "flat_dt"; arch = "arm"; compression = "none";
			hash-1 { algo = "sha256"; };
		};
	};
	configurations {
		default = "conf-1";
		conf-1 { kernel = "kernel-1"; ramdisk = "ramdisk-1"; fdt = "fdt-1"; };
	};
};
'''


def run(*cmd):
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)


def crc(data):
    return "%08x" % (zlib.crc32(data) & 0xffffffff)


def variant(data, seed):
    """A distinct 'kernel': the zImage with one byte changed in the middle
    (sandbox never runs it, it only checks the zImage header and the CRC)."""
    d = bytearray(data)
    d[len(d) // 2 + seed] ^= 0xff
    return bytes(d)


def needle(data, pos):
    """512 bytes around data[pos] inside one 4 KiB UBIFS block (a data node
    of incompressible data holds the block verbatim). Around the byte in
    which the kernel variants differ, so that the match is unique."""
    start = max(pos - 256, pos // 4096 * 4096)
    return data[start:start + 512]


def rnd(n, seed):
    return random.Random(seed).randbytes(n)


def extlinux_conf(kvers=(KVER_A, KVER_B)):
    """As u-boot-menu writes it (U_BOOT_PROMPT=0): label l<i> boots kvers[i]."""
    out = ["## /boot/extlinux/extlinux.conf (test copy, format of u-boot-menu)",
           "", "default l0", "menu title U-Boot menu", "prompt 0", "timeout 10", ""]
    for i, k in enumerate(kvers):
        for suffix, extra in (("", ""), ("r", " single")):
            out += ["label l%d%s" % (i, suffix),
                    "\tmenu label Debian GNU/Linux 13 (trixie) %s%s" % (k, " (rescue target)" if suffix else ""),
                    "\tlinux /boot/vmlinuz-" + k,
                    "\tinitrd /boot/initrd.img-" + k,
                    "\tfdtdir /usr/lib/linux-image-%s/" % k,
                    "\tfdtoverlays /boot/dtbo/ctnand.dtbo",
                    "\tappend " + APPEND + extra, ""]
    return "\n".join(out) + "\n"


def make_tree(root, files, drop=()):
    shutil.rmtree(root, ignore_errors=True)
    for path, data in files.items():
        if path in drop:
            continue
        full = os.path.join(root, path.lstrip("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as f:
            f.write(data)


def leb_size(min_io):
    """LEB size of a UBI with this minimum I/O unit and no sub-pages: the
    EC header and the VID header take one unit each (2 080 768 for 8192,
    2 064 384 for 16384)."""
    return N.BLOCK - 2 * min_io


def make_ubi(work, name, files, min_io, drop=(), add=None):
    """UBIFS and UBI as Linux has them on the guarded device: minimum I/O
    unit = sub-page = min_io bytes."""
    tree = os.path.join(work, "tree-" + name)
    make_tree(tree, dict(files, **(add or {})), drop)
    fs = os.path.join(work, name + ".ubifs")
    ubi = os.path.join(work, name + ".ubi")
    run(MKFS, "-r", tree, "-m", str(min_io), "-e", str(leb_size(min_io)), "-c", str(MAX_LEB),
        "-x", "zstd", "-o", fs)
    ini = os.path.join(work, name + ".ini")
    with open(ini, "w") as f:
        f.write("[rootfs]\nmode=ubi\nimage=%s\nvol_id=0\nvol_type=dynamic\n"
                "vol_name=rootfs\nvol_flags=autoresize\n" % fs)
    run(UBINIZE, "-o", ubi, "-m", str(min_io), "-p", str(N.BLOCK), "-s", str(min_io), ini)
    shutil.rmtree(tree)
    with open(ubi, "rb") as f:
        return f.read()


def bootchain_fit():
    """fit.py of ctnand-bootchain, or None without the tool."""
    if not I.BOOTCHAIN:
        return None
    sys.path.insert(0, I.BOOTCHAIN)
    from ctnand_bootchain import fit    # noqa: E402
    return fit


def contract_generation(generation):
    """The generation that the contract reads from a FIT made with
    make_fit(generation=...): 0 = none."""
    return generation if isinstance(generation, int) and 1 <= generation <= 0xffff else 0


def make_fit(work, name, kernel, initrd, bootargs, slot, generation=None):
    """FIT for slot "boot-a" or "boot-b" in the format of ctnand-bootchain
    with that generation (an int, or the cells of the property as text,
    "0 5" = 8 bytes), or in the older format without one (None)."""
    d = os.path.join(work, "fit-" + name)
    os.makedirs(d, exist_ok=True)
    for fn, data in (("kernel", kernel), ("initrd", initrd)):
        with open(os.path.join(d, fn), "wb") as f:
            f.write(data)
    merged = os.path.join(d, "merged.dtb")
    run("fdtoverlay", "-i", DTB, "-o", merged, DTBO)
    run("fdtput", "-t", "s", merged, "/chosen", "bootargs", bootargs)
    meta = dict(slot=slot, release=KVER_A, generation=generation, created=SOURCE_DATE, load=0x42000000,
                source_id=hashlib.sha256(kernel + initrd + bootargs.encode()).hexdigest()[:32],
                description="ctnand FIT %s: Linux %s" % (slot, KVER_A))
    its = os.path.join(d, "slot.its")
    with open(its, "w") as f:
        text = (CONTRACT_ITS if generation is not None else LEGACY_ITS) % dict(meta, generation=0)
        if generation is not None:
            text = text.replace("ctnand,generation = <0>;", "ctnand,generation = <%s>;" % generation)
        f.write(text)
    itb = os.path.join(work, name + ".itb")
    subprocess.run([MKIMAGE, "-f", its, itb], check=True, stdout=subprocess.DEVNULL,
                   env=dict(os.environ, SOURCE_DATE_EPOCH=str(SOURCE_DATE)))
    with open(itb, "rb") as f:
        img = f.read()
    tool = bootchain_fit()
    if tool:
        # the tool's own builder on the same files gives the same bytes, and
        # its reading of the contract gives the generation U-Boot must find
        if isinstance(generation, int):
            theirs = tool.build(os.path.join(d, "kernel"), os.path.join(d, "initrd"), DTB, DTBO, bootargs,
                                meta, {"mkimage": MKIMAGE}, workdir=work)
            info = tool.verify(img)
            if theirs != img or not info.ok or info.slot != slot:
                sys.exit("mkimages: %s differs from the FIT of ctnand-bootchain's fit.py (%s)"
                         % (name, "; ".join(info.errors) or "bytes"))
        if tool.generation(img) != contract_generation(generation):
            sys.exit("mkimages: %s: ctnand-bootchain reads generation %s, expected %s"
                     % (name, tool.generation(img), contract_generation(generation)))
    shutil.rmtree(d)
    return img


def fdt_prop(blob, path, name):
    """Value of property `name` of node `path` ("/images/kernel-1") of a
    flattened device tree, or None."""
    where = fdt_find(blob, path, name)
    return blob[where[0]:where[0] + where[1]] if where else None


def fdt_find(blob, path, name):
    """(offset, length) of the value of property `name` of node `path` of a
    flattened device tree, or None."""
    off_struct, off_strings = struct.unpack(">II", blob[8:16])
    want = [p for p in path.split("/") if p]
    stack, pos = [], off_struct
    while True:
        tag = struct.unpack(">I", blob[pos:pos + 4])[0]
        pos += 4
        if tag == 1:                                    # FDT_BEGIN_NODE
            end = blob.index(b"\0", pos)
            stack.append(blob[pos:end].decode())
            pos = (end + 4) & ~3
        elif tag == 2:                                  # FDT_END_NODE
            stack.pop()
        elif tag == 3:                                  # FDT_PROP
            ln, nameoff = struct.unpack(">II", blob[pos:pos + 8])
            key = blob[off_strings + nameoff:blob.index(b"\0", off_strings + nameoff)].decode()
            if stack[1:] == want and key == name:
                return pos + 8, ln
            pos = (pos + 8 + ln + 3) & ~3
        elif tag == 9:                                  # FDT_END
            return None


def tool_fits():
    """The FITs that ctnand-bootchain slot-sync wrote in its QEMU test
    ($BOOTCHAIN_FITS/boot-a.bin, boot-b.bin), or None: {slot: bytes}."""
    d = I.BOOTCHAIN_FITS
    names = {"boot-a": "boot-a.bin", "boot-b": "boot-b.bin"}
    if not d or not all(os.path.exists(os.path.join(d, n)) for n in names.values()):
        return None
    out = {}
    for slot, n in names.items():
        with open(os.path.join(d, n), "rb") as f:
            out[slot] = f.read()
    return out


def set_generation(fit, generation):
    """The same FIT with another /ctnand,generation, in place (the hashes
    cover only the images)."""
    off, ln = fdt_find(fit, "/", "ctnand,generation")
    assert ln == 4
    return fit[:off] + struct.pack(">I", generation) + fit[off + 4:]


def unit_pages():
    """mlcguard's write unit in pages, from layout.json (1 without the key)."""
    with open(LAYOUT) as f:
        return json.load(f)["mlcguard"].get("unit_pages", 1)


def main(work, pages=None):
    I.require(MKIMAGE, MKFS, UBINIZE, VMLINUZ, DTB, DTBO, LAYOUT)
    work = os.path.abspath(work)        # facts.json names the images by path
    os.makedirs(work, exist_ok=True)
    parts = N.load_layout(LAYOUT)
    pages = pages or unit_pages()
    min_io = pages * N.PAGE
    other_io = N.PAGE if pages > 1 else 2 * N.PAGE
    with open(VMLINUZ, "rb") as f:
        k_a = f.read()
    kernels = {"l0": k_a, "l1": variant(k_a, 1), "slot-a": variant(k_a, 2), "slot-b": variant(k_a, 3)}
    initrds = {"l0": rnd(20 << 20, 10), "l1": rnd(18 << 20, 11),
               "slot-a": rnd(8 << 20, 12), "slot-b": rnd(8 << 20, 13)}
    with open(DTB, "rb") as f:
        dtb = f.read()
    with open(DTBO, "rb") as f:
        dtbo = f.read()
    text = ("".join("line %06d of a compressible test file for UBIFS zstd\n" % i
                    for i in range(40000))).encode()
    files = {
        "/boot/vmlinuz-" + KVER_A: kernels["l0"],
        "/boot/initrd.img-" + KVER_A: initrds["l0"],
        "/boot/vmlinuz-" + KVER_B: kernels["l1"],
        "/boot/initrd.img-" + KVER_B: initrds["l1"],
        "/usr/lib/linux-image-%s/sun7i-a20-cubietruck.dtb" % KVER_A: dtb,
        "/usr/lib/linux-image-%s/sun7i-a20-cubietruck.dtb" % KVER_B: dtb,
        "/boot/dtbo/ctnand.dtbo": dtbo,
        "/boot/extlinux/extlinux.conf": extlinux_conf().encode(),
        "/usr/share/ctnand-test/zstd.txt": text,
        "/etc/hostname": b"cubietruck\n",
    }

    print("mkimages: UBIFS/UBI images (Debian mkfs.ubifs + ubinize, zstd), minimum I/O unit %d "
          "(%d page%s; other-min-io: %d)" % (min_io, pages, "s" if pages > 1 else "", other_io))
    ubi = {
        "good": make_ubi(work, "good", files, min_io),
        "nodtb-l0": make_ubi(work, "nodtb-l0", files, min_io,
                             drop=("/usr/lib/linux-image-%s/sun7i-a20-cubietruck.dtb" % KVER_A,)),
        "nooverlay": make_ubi(work, "nooverlay", files, min_io, drop=("/boot/dtbo/ctnand.dtbo",)),
        "noconf": make_ubi(work, "noconf", files, min_io, drop=("/boot/extlinux/extlinux.conf",)),
        # extlinux-prev.conf of the boot counter: the previous kernel only
        "prevconf": make_ubi(work, "prevconf", files, min_io, add={
            "/boot/extlinux/extlinux-prev.conf": extlinux_conf((KVER_B,)).encode()}),
        # the same files in a UBI of the other unit: U-Boot must not attach it
        "other-min-io": make_ubi(work, "other-min-io", files, other_io),
    }
    tool = bootchain_fit()
    print("mkimages: FIT slots (format of ctnand-bootchain; %s)" %
          ("each also built by its fit.py at %s: same bytes" % I.BOOTCHAIN if tool else
           "its fit.py not found, set BOOTCHAIN to compare with it"))
    args = {s: APPEND + " ctnand.src=" + s for s in ("slot-a", "slot-b")}

    def fit(slot, gen, name=None):
        key = slot.replace("slot", "boot")
        return make_fit(work, name or "%s-g%s" % (slot, gen), kernels[slot], initrds[slot], args[slot], key, gen)

    def hash_bad(img):
        img = bytearray(img)
        img[len(img) // 3] ^= 0x01         # inside the kernel or initrd data: hash mismatch
        return bytes(img)

    # default: slot A holds the newer kernel; slot-a.itb and slot-b.itb are
    # also the slots of tests/linux-ubifs
    fit_a, fit_b = fit("slot-a", 2, "slot-a"), fit("slot-b", 1, "slot-b")
    fit_a1, fit_b2 = fit("slot-a", 1), fit("slot-b", 2)
    fit_a_legacy = fit("slot-a", None, "slot-a-legacy")
    # generations that the contract reads as 0 (none), and its upper limit
    fit_a0 = fit("slot-a", 0)
    fit_b_big = fit("slot-b", 0x10000)
    fit_b_wide = fit("slot-b", "0 5", "slot-b-g0-5")
    fit_a_max1, fit_b_max = fit("slot-a", 0xfffe), fit("slot-b", 0xffff)

    bad = {"factory": [13, 4093], "worn": [40, 200]}   # boot-a, BBT area, boot-b, UBI area
    allbad = bad["factory"] + bad["worn"]

    facts = {"min_io": min_io, "other_min_io": other_io,
             "kernels": {k: crc(v) for k, v in kernels.items()},
             "initrds": {k: crc(v) for k, v in initrds.items()},
             "kernel_len": {k: len(v) for k, v in kernels.items()},
             # ctnand.src= in the bootargs of each slot boot path
             "src": {"slot-a": "slot-a", "slot-b": "slot-b"},
             "zstd_txt": {"path": "/usr/share/ctnand-test/zstd.txt", "crc": crc(text), "len": len(text)},
             "bad_blocks": bad, "fit_builder": I.BOOTCHAIN if tool else None, "images": {}}

    def build(name, ubi_img=None, slot_a=fit_a, slot_b=fit_b, bbt="both", bad_blocks=True):
        path = os.path.join(work, name + ".nand")
        nand = N.NandImage(path, allbad if bad_blocks else ())
        info = {"path": path}
        if bbt != "none":
            info["bbt"] = nand.write_bbt(*parts["bbt"], factory_bad=bad["factory"],
                                         worn=bad["worn"], main=True, mirror=(bbt == "both"))
        if slot_a is not None:
            info["slot_a"] = nand.write_region(*parts["boot-a"], slot_a)
        if slot_b is not None:
            info["slot_b"] = nand.write_region(*parts["boot-b"], slot_b)
        if ubi_img is not None:
            where = N.place_ubi(nand, *parts["rootfs"], ubi_img)
            pebs = N.ubi_pebs(ubi_img)
            mid = len(kernels["l0"]) // 2
            root = N.ubifs_master_root(ubi_img, pebs)
            info.update({
                "ubi_pebs": len(where),
                "ubi_min_io": pebs[0][3],           # VID header offset = minimum I/O unit
                "compr": N.ubifs_compr_types(ubi_img, pebs),
                "page_kernel_l0": N.find_page(ubi_img, needle(kernels["l0"], mid + 1), where),
                "page_kernel_l1": N.find_page(ubi_img, needle(kernels["l1"], mid + 1), where),
                "page_initrd_l0": N.find_page(ubi_img, initrds["l0"][5 << 20:(5 << 20) + 1024], where),
                "pages_master": [N.leb_data_page(pebs, where, 0, 1), N.leb_data_page(pebs, where, 0, 2)],
                "page_sb": N.leb_data_page(pebs, where, 0, 0),
                "page_index_root": N.leb_data_page(pebs, where, 0, root[0], root[1]),
                "pages_vtbl": [N.leb_data_page(pebs, where, N.UBI_LAYOUT_VOL, 0),
                               N.leb_data_page(pebs, where, N.UBI_LAYOUT_VOL, 1)],
            })
        if slot_a is not None:
            first = info["slot_a"][1][1] if len(info["slot_a"]) > 1 else info["slot_a"][0][1]
            info["page_slot_a_mid"] = first * N.PPB + 17
            info["pages_slot_a"] = [info["slot_a"][0][1] * N.PPB + p for p in (0, 3, 100)]
            info["page_slot_a_head"] = info["slot_a"][0][1] * N.PPB
        if slot_b is not None:
            first = info["slot_b"][1][1] if len(info["slot_b"]) > 1 else info["slot_b"][0][1]
            info["page_slot_b_mid"] = first * N.PPB + 17
            info["page_slot_b_head"] = info["slot_b"][0][1] * N.PPB
        if slot_a is not None and slot_b is not None:
            # what ctnand_slots reads: header page and the whole FIT of each slot
            info["slot_read_pages"] = sum(1 + -(-len(f) // N.PAGE) for f in (slot_a, slot_b))
        nand.close()
        facts["images"][name] = info
        print("mkimages: %-14s %s" % (name, ", ".join("%s=%s" % (k, v) for k, v in info.items()
                                                    if k in ("ubi_pebs", "ubi_min_io", "compr", "bbt"))))

    build("good", ubi["good"])
    build("nodtb-l0", ubi["nodtb-l0"])
    build("nooverlay", ubi["nooverlay"])
    build("noconf", ubi["noconf"])
    build("nofs", None)
    build("nofs-slota-bad", None, slot_a=hash_bad(fit_a))
    build("nofs-slota-erased", None, slot_a=None)
    build("nofs-noslots", None, slot_a=None, slot_b=None)
    build("nobbt", ubi["good"], bbt="none", bad_blocks=False)
    build("bbt-mainonly", ubi["good"], bbt="main")
    build("noslots", ubi["good"], slot_a=None, slot_b=None)
    build("prevconf-noslots", ubi["prevconf"], slot_a=None, slot_b=None)
    # slot order by generation (filesystem unusable, except good-b-newer)
    build("nofs-b-newer", None, slot_a=fit_a1, slot_b=fit_b2)
    build("nofs-gen-equal", None, slot_a=fit_a, slot_b=fit_b2)
    build("nofs-b-newer-b-bad", None, slot_a=fit_a1, slot_b=hash_bad(fit_b2))
    build("nofs-a-legacy", None, slot_a=fit_a_legacy, slot_b=fit_b)
    build("nofs-a-legacy-b-bad", None, slot_a=fit_a_legacy, slot_b=hash_bad(fit_b))
    build("nofs-both-bad", None, slot_a=hash_bad(fit_a), slot_b=hash_bad(fit_b))
    build("nofs-a-gen0", None, slot_a=fit_a0, slot_b=fit_b)
    build("nofs-b-gen-big", None, slot_a=fit_a1, slot_b=fit_b_big)
    build("nofs-b-gen-wide", None, slot_a=fit_a1, slot_b=fit_b_wide)
    build("nofs-gen-max", None, slot_a=fit_a_max1, slot_b=fit_b_max)
    build("good-b-newer", ubi["good"], slot_a=fit_a1, slot_b=fit_b2)
    build("good-b-newer-b-bad", ubi["good"], slot_a=fit_a1, slot_b=hash_bad(fit_b2))
    build("other-min-io", ubi["other-min-io"])

    # a FEL boot script as sunxi-fel passes it (tests/sandbox/bootcount.py):
    # boots the FIT that sunxi-fel would have written to RAM
    with open(os.path.join(work, "fel.cmd"), "w") as f:
        f.write("echo ctnand-test: FEL script runs\nsetenv bootargs\nbootm 0x4c000000\n")
    run(MKIMAGE, "-A", "arm", "-O", "linux", "-T", "script", "-C", "none", "-n", "ctnand FEL test",
        "-d", os.path.join(work, "fel.cmd"), os.path.join(work, "fel.scr"))

    # the FITs that ctnand-bootchain slot-sync wrote in its QEMU test: slot A
    # generation 1, slot B generation 2, the same kernel and initrd
    real = tool_fits()
    if real:
        for s, path in (("a", "tool-slot-a"), ("b", "tool-slot-b")):
            img = real["boot-" + s]
            facts["kernels"][path] = crc(fdt_prop(img, "/images/kernel-1", "data"))
            facts["initrds"][path] = crc(fdt_prop(img, "/images/ramdisk-1", "data"))
            facts["src"][path] = "slot-" + s
        print("mkimages: FITs of ctnand-bootchain slot-sync from %s" % I.BOOTCHAIN_FITS)
        build("tool", None, slot_a=real["boot-a"], slot_b=real["boot-b"])
        build("tool-a-newer", None, slot_a=set_generation(real["boot-a"], 3), slot_b=real["boot-b"])
    else:
        print("mkimages: no FITs of ctnand-bootchain slot-sync (BOOTCHAIN_FITS): the tool-* scenarios are skipped")

    with open(os.path.join(work, "facts.json"), "w") as f:
        json.dump(facts, f, indent=1, sort_keys=True)
    for name in ubi:
        for ext in (".ubifs", ".ini"):
            N.remove(os.path.join(work, name + ext))


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--min-io-pages", type=int, choices=(1, 2, 4, 8),
                    help="UBI minimum I/O unit in NAND pages (default: unit_pages of layout.json)")
    ap.add_argument("work", nargs="?", default=I.TEST_WORK)
    a = ap.parse_args()
    main(a.work, a.min_io_pages)

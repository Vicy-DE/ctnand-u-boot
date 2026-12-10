#!/usr/bin/env python3
"""Build the NAND images for the sandbox boot-flow tests (run.py).

Inputs (read-only): Debian's armmp kernel and Cubietruck DTB from
../../test/qemu/dl, the ctnand overlay and layout from ../../dt, the
sandbox build (mkimage), Debian's mkfs.ubifs/ubinize 2.3.0 (tests/dl).
Output: WORK/ with NAND images (*.nand), payload files and facts.json
(CRC of every kernel/initrd, NAND pages for fault injection).

The root filesystem is built like a Debian /boot on UBIFS: two kernels
with initrd and DTB, ctnand.dtbo, and an extlinux.conf as written by
u-boot-menu (fdtdir + fdtoverlays, prompt 0). UBIFS uses zstd. The FIT
slots hold two further kernels, so that every boot path is identified
by the CRC of the kernel it starts.
"""

import json
import os
import random
import shutil
import subprocess
import sys
import zlib

import nandimg as N

HERE = os.path.dirname(os.path.abspath(__file__))
UB = os.path.dirname(os.path.dirname(HERE))            # ctnand/u-boot
CT = os.path.dirname(UB)                                # ctnand
KVER_A = "6.12.121+deb13-armmp"
KVER_B = "6.12.120+deb13-armmp"                        # "previous" kernel (l1)
DEB = os.path.join(CT, "test/qemu/dl/linux-image-armmp/x")
VMLINUZ = os.path.join(DEB, "boot/vmlinuz-" + KVER_A)
DTB = os.path.join(DEB, "usr/lib/linux-image-%s/sun7i-a20-cubietruck.dtb" % KVER_A)
DTBO = os.path.join(CT, "dt/ctnand.dtbo")
LAYOUT = os.path.join(CT, "dt/layout.json")
MKIMAGE = os.path.join(UB, "build/sandbox/tools/mkimage")
MKFS = os.path.join(UB, "tests/dl/mkfs.ubifs")
UBINIZE = os.path.join(UB, "tests/dl/ubinize")

LEB_SIZE = 2 * 1024 * 1024 - 2 * N.PAGE     # 2 080 768: EC + VID page
MAX_LEB = 3820                              # 3904 PEBs - 80 bad reserve - 4
APPEND = "root=ubi0:rootfs rootfstype=ubifs ro panic=10"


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


def extlinux_conf():
    """As u-boot-menu writes it with the settings of design 03 section 7.1."""
    out = ["## /boot/extlinux/extlinux.conf (test copy, format of u-boot-menu)",
           "", "default l0", "menu title U-Boot menu", "prompt 0", "timeout 10", ""]
    for i, k in ((0, KVER_A), (1, KVER_B)):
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


def make_ubi(work, name, files, drop=()):
    tree = os.path.join(work, "tree-" + name)
    make_tree(tree, files, drop)
    fs = os.path.join(work, name + ".ubifs")
    ubi = os.path.join(work, name + ".ubi")
    run(MKFS, "-r", tree, "-m", str(N.PAGE), "-e", str(LEB_SIZE), "-c", str(MAX_LEB),
        "-x", "zstd", "-o", fs)
    ini = os.path.join(work, name + ".ini")
    with open(ini, "w") as f:
        f.write("[rootfs]\nmode=ubi\nimage=%s\nvol_id=0\nvol_type=dynamic\n"
                "vol_name=rootfs\nvol_flags=autoresize\n" % fs)
    run(UBINIZE, "-o", ubi, "-m", str(N.PAGE), "-p", str(N.BLOCK), "-s", str(N.PAGE), ini)
    shutil.rmtree(tree)
    with open(ubi, "rb") as f:
        return f.read()


def make_fit(work, name, kernel, initrd, bootargs):
    d = os.path.join(work, "fit-" + name)
    os.makedirs(d, exist_ok=True)
    for fn, data in (("kernel", kernel), ("initrd", initrd)):
        with open(os.path.join(d, fn), "wb") as f:
            f.write(data)
    merged = os.path.join(d, "merged.dtb")
    run("fdtoverlay", "-i", DTB, "-o", merged, DTBO)
    run("fdtput", "-t", "s", merged, "/chosen", "bootargs", bootargs)
    its = os.path.join(d, "slot.its")
    with open(its, "w") as f:
        f.write('''/dts-v1/;
/ {
	description = "ctnand %s";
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
''' % name)
    itb = os.path.join(work, name + ".itb")
    run(MKIMAGE, "-f", its, itb)
    shutil.rmtree(d)
    with open(itb, "rb") as f:
        return f.read()


def main(work):
    os.makedirs(work, exist_ok=True)
    for tool in (MKIMAGE, MKFS, UBINIZE, VMLINUZ, DTB, DTBO, LAYOUT):
        if not os.path.exists(tool):
            sys.exit("mkimages: missing %s" % tool)
    parts = N.load_layout(LAYOUT)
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

    print("mkimages: UBIFS/UBI images (Debian mkfs.ubifs + ubinize, zstd)")
    ubi = {
        "good": make_ubi(work, "good", files),
        "nodtb-l0": make_ubi(work, "nodtb-l0", files,
                             drop=("/usr/lib/linux-image-%s/sun7i-a20-cubietruck.dtb" % KVER_A,)),
        "nooverlay": make_ubi(work, "nooverlay", files, drop=("/boot/dtbo/ctnand.dtbo",)),
        "noconf": make_ubi(work, "noconf", files, drop=("/boot/extlinux/extlinux.conf",)),
    }
    print("mkimages: FIT slots")
    fit_a = make_fit(work, "slot-a", kernels["slot-a"], initrds["slot-a"], APPEND + " ctnand.src=slot-a")
    fit_b = make_fit(work, "slot-b", kernels["slot-b"], initrds["slot-b"], APPEND + " ctnand.src=slot-b")
    fit_a_bad = bytearray(fit_a)
    fit_a_bad[len(fit_a) // 3] ^= 0x01         # inside the kernel or initrd data: hash mismatch

    bad = {"factory": [13, 4093], "worn": [40, 200]}   # boot-a, BBT area, boot-b, UBI area
    allbad = bad["factory"] + bad["worn"]

    facts = {"kernels": {k: crc(v) for k, v in kernels.items()},
             "initrds": {k: crc(v) for k, v in initrds.items()},
             "kernel_len": {k: len(v) for k, v in kernels.items()},
             "zstd_txt": {"path": "/usr/share/ctnand-test/zstd.txt", "crc": crc(text), "len": len(text)},
             "bad_blocks": bad, "images": {}}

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
            root = N.ubifs_master_root(ubi_img, pebs, LEB_SIZE)
            info.update({
                "ubi_pebs": len(where),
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
        nand.close()
        facts["images"][name] = info
        print("mkimages: %-14s %s" % (name, ", ".join("%s=%s" % (k, v) for k, v in info.items()
                                                    if k in ("ubi_pebs", "compr", "bbt"))))

    build("good", ubi["good"])
    build("nodtb-l0", ubi["nodtb-l0"])
    build("nooverlay", ubi["nooverlay"])
    build("noconf", ubi["noconf"])
    build("nofs", None)
    build("nofs-slota-bad", None, slot_a=bytes(fit_a_bad))
    build("nofs-slota-erased", None, slot_a=None)
    build("nofs-noslots", None, slot_a=None, slot_b=None)
    build("nobbt", ubi["good"], bbt="none", bad_blocks=False)
    build("bbt-mainonly", ubi["good"], bbt="main")

    with open(os.path.join(work, "facts.json"), "w") as f:
        json.dump(facts, f, indent=1, sort_keys=True)
    for name in ubi:
        for ext in (".ubifs", ".ini"):
            N.remove(os.path.join(work, name + ext))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(UB, "tests/work"))

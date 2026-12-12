#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""U-Boot reads a root UBIFS that Linux wrote through mlcguard.

For each minimum I/O unit (--units, default 2 and 1; mlcguard unit_pages):

1. Guest (QEMU, Debian armmp 6.12 with the simmlc and mlcguard modules of
   the ctnand QEMU rig, init = ./init): simmlc with the chip's geometry
   (8192-byte pages, 640-byte OOB, 256 pages per block), mlcguard with
   unit_pages=N on it; ubiformat the 3904-PEB "rootfs", install a
   Debian-like /boot (kernels A and B), clean unmount. The host then reads
   the EC header that Linux wrote: VID header at N * 8192, data at
   2 * N * 8192.
2. On copies of that flash: install kernel C like apt + u-boot-menu, then
   reset without unmounting (unclean UBIFS, C only in the journal); and the
   same with power cuts at the N-th upper-page program (paired lower page
   damaged; its good copy is only in mlcguard's pool, which U-Boot cannot
   read).
3. Convert each simmlc store into a ctsim NAND image (simmlc block b ->
   NAND block 60 + b; damaged pages -> uncorrectable), add the FIT slots and
   boot it with the production environment in the sandbox (../sandbox/run.py):
   unit 2 on the sandbox build (CONFIG_MTD_UBI_MIN_IO_PAGES=2, as on the
   board), unit 1 on sandbox-io1.

Expected: clean -> l0 = A, found through /boot/extlinux/extlinux.conf;
unclean upgrade -> l0 = C (journal replayed in RAM); every cut -> some
consistent kernel (A, B, C or a slot), no write. Every attach that succeeds
reports the unit of its image. Across: the clean image of each unit on the
sandbox of the other one fails at the first PEB ("bad VID header offset")
and boots slot A, without a write.

simmlc models the pairing per page (distance 3), not the chip's couples, so
a cut damages other pages than it would on the chip; what U-Boot does with
an uncorrectable page does not depend on that.

The rig is a directory with vmlinuz (Debian's armmp kernel) and initrd.img
(busybox, mtd-utils, the kernel's UBI/UBIFS modules, simmlc.ko and
mlcguard.ko, which must have write units): $QEMU_RIG, or
dl/ctnand-qemu-rig/out, which get-rig.sh (or "make rig") builds from the
public ctnand-qemu-rig and mlcguard repositories at pinned commits. Without
a rig, or without qemu-system-arm, the test is skipped (exit status 77).

Usage: linux_ubifs.py [--units 2,1] [--cuts N,N,...] [--blocks 4032] [-j N]
"""

import argparse
import concurrent.futures
import gzip
import json
import os
import shutil
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), os.path.join(os.path.dirname(HERE), "sandbox")]
import inputs as I         # noqa: E402
import mkimages as MK      # noqa: E402
import nandimg as N        # noqa: E402
import run as R            # noqa: E402

RIG = I.QEMU_RIG
WORK = os.path.join(I.TEST_WORK, "linux")
SKIP = 77
KVER_C = "6.12.122+deb13-armmp"
POOL = 128          # mlcguard's pool blocks: guard block 0 = simmlc block 128
OOB = 640           # the chip's OOB bytes per page (simmlc oobsize in ./init)
# the sandbox build that reads the UBI of each unit
SANDBOXES = {2: "sandbox", 1: "sandbox-io1"}


def sandbox_of(unit):
    d = os.path.join(I.OUT, SANDBOXES[unit])
    return os.path.join(d, "u-boot"), os.path.join(d, "u-boot.dtb")


def payload(stage, kern, initrd):
    """rootfs (A newest, B previous) and the upgrade (C) as u-boot-menu writes them."""
    with open(MK.DTB, "rb") as f:
        dtb = f.read()
    with open(MK.DTBO, "rb") as f:
        dtbo = f.read()

    def conf(kvers):
        out = ["default l0", "menu title U-Boot menu", "prompt 0", "timeout 10", ""]
        for i, k in enumerate(kvers):
            for sfx, extra in (("", ""), ("r", " single")):
                out += ["label l%d%s" % (i, sfx), "\tmenu label Debian GNU/Linux 13 (trixie) " + k,
                        "\tlinux /boot/vmlinuz-" + k, "\tinitrd /boot/initrd.img-" + k,
                        "\tfdtdir /usr/lib/linux-image-%s/" % k, "\tfdtoverlays /boot/dtbo/ctnand.dtbo",
                        "\tappend " + MK.APPEND + extra, ""]
        return ("\n".join(out) + "\n").encode()

    root = {"/boot/dtbo/ctnand.dtbo": dtbo, "/etc/hostname": b"cubietruck\n"}
    for name, k in (("A", MK.KVER_A), ("B", MK.KVER_B)):
        root["/boot/vmlinuz-" + k] = kern[name]
        root["/boot/initrd.img-" + k] = initrd[name]
        root["/usr/lib/linux-image-%s/sun7i-a20-cubietruck.dtb" % k] = dtb
    root["/boot/extlinux/extlinux.conf"] = conf([MK.KVER_A, MK.KVER_B])
    MK.make_tree(os.path.join(stage, "payload/rootfs"), root)
    up = {"/boot/vmlinuz-" + KVER_C: kern["C"], "/boot/initrd.img-" + KVER_C: initrd["C"],
          "/extlinux.conf": conf([KVER_C, MK.KVER_A, MK.KVER_B])}
    MK.make_tree(os.path.join(stage, "payload/upgrade"), up)
    # the DTB of C: same file, in C's directory (written before the switch)
    os.makedirs(os.path.join(stage, "payload/rootfs/usr/lib/linux-image-%s" % KVER_C))
    with open(os.path.join(stage, "payload/rootfs/usr/lib/linux-image-%s/sun7i-a20-cubietruck.dtb"
                           % KVER_C), "wb") as f:
        f.write(dtb)


def build_initrd(kern, initrd):
    """The rig's initramfs followed by a second archive with ./init and the
    payload: the kernel unpacks both, later files replace earlier ones (no
    device nodes have to be created on the host)."""
    stage = os.path.join(WORK, "stage")
    shutil.rmtree(stage, ignore_errors=True)
    os.makedirs(stage)
    shutil.copy(os.path.join(HERE, "init"), os.path.join(stage, "init"))
    os.chmod(os.path.join(stage, "init"), 0o755)
    payload(stage, kern, initrd)
    files = subprocess.run(["find", ".", "-mindepth", "1"], cwd=stage, capture_output=True,
                           check=True).stdout
    cpio = subprocess.run(["cpio", "-o", "-H", "newc", "-R", "0:0", "--quiet"], input=files,
                          cwd=stage, capture_output=True, check=True).stdout
    out = os.path.join(WORK, "initrd.img")
    with open(os.path.join(RIG, "initrd.img"), "rb") as f:
        rig = f.read()
    with open(out, "wb") as f:
        f.write(rig)
        f.write(gzip.compress(cpio, compresslevel=1))
    shutil.rmtree(stage)
    return out


def qemu(disk, initrd, append, log, timeout=1800):
    cmd = ["qemu-system-arm", "-M", "virt", "-cpu", "cortex-a15", "-m", "512", "-nographic",
           "-no-reboot", "-kernel", os.path.join(RIG, "vmlinuz"), "-initrd", initrd,
           "-append", "console=ttyAMA0 panic=-1 " + append,
           "-drive", "if=none,id=nand,file=%s,format=raw,cache=unsafe" % disk,
           "-device", "virtio-blk-device,drive=nand"]
    with open(log, "wb") as f:
        subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                       timeout=timeout)
    return open(log, errors="replace").read()


def _rnd(x, a):
    return (x + a - 1) // a * a


def simmlc_layout(blocks, ppb, ws, oob):
    """Offsets of the page states, OOB and data areas of a simmlc store
    (simmlc.c), and the size it needs."""
    npages = blocks * ppb
    off_state = _rnd(4096 + blocks * 16, 4096)
    off_oob = _rnd(off_state + npages, 4096)
    off_data = _rnd(off_oob + npages * oob, 1 << 20)
    return off_state, off_oob, off_data, off_data + npages * ws


def ubi_offsets(store):
    """(VID header offset, data offset) of the EC header that Linux wrote at
    the start of the guarded device (simmlc block POOL, page 0)."""
    with open(store, "rb") as f:
        hdr = f.read(48)
        _ver, blocks, ppb, ws, oob = struct.unpack("<5I", hdr[8:28])
        off_data = simmlc_layout(blocks, ppb, ws, oob)[2]
        f.seek(off_data + POOL * ppb * ws)
        magic, _v, _ec, vid_off, data_off = struct.unpack(">IB3xQII", f.read(24))
    if magic != N.UBI_EC_MAGIC:
        return None
    return vid_off, data_off


def simmlc_to_nand(store, nand_path, first_block, slots):
    """simmlc backing store (simmlc.c of the QEMU rig) -> ctsim image."""
    with open(store, "rb") as f:
        hdr = f.read(48)
        assert hdr[:8] == b"SIMMLC01", "not a simmlc store"
        _ver, blocks, ppb, ws, oob = struct.unpack("<5I", hdr[8:28])
        assert ppb == N.PPB and ws == N.PAGE and oob == OOB, "not the chip's geometry"
        off_state, _off_oob, off_data, _size = simmlc_layout(blocks, ppb, ws, oob)
        f.seek(4096)
        blk = f.read(blocks * 16)
        assert not any(blk[i * 16] for i in range(blocks)), "bad blocks in simmlc"
        f.seek(off_state)
        state = f.read(blocks * ppb)
        nand = N.NandImage(nand_path)
        damaged, programmed = [], 0
        for pp, st in enumerate(state):
            if st == 0xff:
                continue
            page = first_block * N.PPB + pp
            if st == 0x02:
                damaged.append(page)
                continue
            f.seek(off_data + pp * ws)
            nand.write_page(page, f.read(ws))
            programmed += 1
    parts = N.load_layout(MK.LAYOUT)
    nand.write_bbt(*parts["bbt"])
    nand.write_region(*parts["boot-a"], slots[0])
    nand.write_region(*parts["boot-b"], slots[1])
    nand.close()
    return damaged, programmed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--units", default="2,1",
                    help="minimum I/O units to test, in pages (mlcguard unit_pages): 2 = the board")
    ap.add_argument("--cuts", default="u40,u150,u300,u500,u700,l20,l100,l250,l500,l900",
                    help="u<N>: cut at the N-th upper-page program, l<N>: lower-page program")
    ap.add_argument("--blocks", type=int, default=4032)
    ap.add_argument("-j", type=int, default=max(2, (os.cpu_count() or 4) // 2),
                    help="guests and sandbox runs at the same time")
    args = ap.parse_args()
    units = [int(u) for u in args.units.split(",") if u]
    if not units or any(u not in SANDBOXES for u in units):
        sys.exit("linux-ubifs: --units: 1 and/or 2")
    missing = [p for p in (os.path.join(RIG, "vmlinuz"), os.path.join(RIG, "initrd.img"))
               if not os.path.exists(p)]
    if missing or not shutil.which("qemu-system-arm"):
        print("SKIP  linux-ubifs: %s" % ("no QEMU rig (%s); run \"make rig\" or set QEMU_RIG" % ", ".join(missing)
                                         if missing else "qemu-system-arm not installed"))
        return SKIP
    I.require(os.path.join(I.TEST_WORK, "facts.json"), MK.VMLINUZ, MK.DTB, MK.DTBO, MK.LAYOUT,
              *[p for u in units for p in sandbox_of(u)])
    origin = os.path.join(RIG, "logs", "mlcguard-origin.txt")
    if os.path.exists(origin):
        print("linux-ubifs: rig %s: %s" % (RIG, open(origin).read().strip()))
    os.makedirs(WORK, exist_ok=True)
    with open(os.path.join(I.TEST_WORK, "facts.json")) as f:
        facts = json.load(f)
    with open(MK.VMLINUZ, "rb") as f:
        k_a = f.read()
    kern = {"A": k_a, "B": MK.variant(k_a, 1), "C": MK.variant(k_a, 5)}
    initrd = {k: MK.rnd(4 << 20, 30 + i) for i, k in enumerate("ABC")}
    known = {"kernels": {k: v for k, v in facts["kernels"].items() if k.startswith("slot")},
             "initrds": {k: v for k, v in facts["initrds"].items() if k.startswith("slot")}}
    for k in "ABC":
        known["kernels"]["linux-" + k] = MK.crc(kern[k])
        known["initrds"]["linux-" + k] = MK.crc(initrd[k])
    slots = []
    for s in ("slot-a", "slot-b"):
        with open(os.path.join(I.TEST_WORK, s + ".itb"), "rb") as f:
            slots.append(f.read())

    initrd_img = build_initrd(kern, initrd)
    size = simmlc_layout(args.blocks, N.PPB, N.PAGE, OOB)[3] + (1 << 20)

    def base_of(unit):
        return os.path.join(WORK, "base-io%d.simmlc" % unit)

    def install(unit):
        base = base_of(unit)
        if os.path.exists(base):
            os.unlink(base)
        with open(base, "wb") as f:
            f.truncate(size)
        log = qemu(base, initrd_img, "ct.phase=install ct.blocks=%d ct.unit=%d" % (args.blocks, unit),
                   os.path.join(WORK, "install-io%d.log" % unit))
        return unit, "CTU: INSTALL DONE" in log, ubi_offsets(base)

    print("linux-ubifs: install, units %s (ubiformat %d PEBs through mlcguard unit_pages=N, "
          "Debian 6.12 in QEMU)" % (",".join(map(str, units)), args.blocks - 128))
    with concurrent.futures.ThreadPoolExecutor(len(units)) as ex:
        installs = list(ex.map(install, units))
    for unit, ok, offs in installs:
        if not ok:
            sys.exit("linux-ubifs: install with unit %d failed, see %s/install-io%d.log" % (unit, WORK, unit))
        want = (unit * N.PAGE, 2 * unit * N.PAGE)
        print("%s  io%d: the EC header that Linux wrote: VID header offset %s, data offset %s (expected %d, %d)"
              % ("PASS" if offs == want else "FAIL", unit, *(offs or ("-", "-")), *want))
        if offs != want:
            return 1

    cases = []
    for unit in units:
        cases += [("io%d-clean" % unit, unit, None, 0), ("io%d-upgrade-unclean" % unit, unit, 0, 2)] + \
                 [("io%d-cut-%s" % (unit, c), unit, int(c[1:]), {"u": 2, "l": 1}[c[0]])
                  for c in args.cuts.split(",") if c]

    def guest(case):
        name, unit, cut, kind = case
        store = os.path.join(WORK, name + ".simmlc")
        if cut is None:
            return name, unit, base_of(unit), "clean install"
        subprocess.run(["cp", "--sparse=always", base_of(unit), store], check=True)
        log = qemu(store, initrd_img, "ct.phase=upgrade ct.blocks=%d ct.unit=%d ct.cut=%d ct.cutkind=%d" %
                   (args.blocks, unit, cut, kind), os.path.join(WORK, name + ".log"))
        if "UPGRADE WRITTEN" in log:
            return name, unit, store, "reset after upgrade"
        return name, unit, store, "cut %s page" % ("upper+partner" if kind == 2 else "lower")

    def to_nand(g):
        name, unit, store, how = g
        nand = os.path.join(WORK, name + ".nand")
        damaged, programmed = simmlc_to_nand(store, nand, 60, slots)
        return name, unit, nand, how, damaged, programmed

    def uboot(job):
        """job: (run name, image unit, NAND image, sandbox unit, how, damaged, programmed)"""
        run, unit, nand, sb_unit, how, damaged, programmed = job
        log = R.run_sandbox(os.path.join(WORK, "runs", run), nand, {"ecc": damaged}, "ctnand",
                            "run ctnand_bootcmd", 600, sandbox=sandbox_of(sb_unit))
        return job, log

    with concurrent.futures.ThreadPoolExecutor(args.j) as ex:
        guests = list(ex.map(guest, cases))
        images = list(ex.map(to_nand, guests))
        jobs = [(name, unit, nand, unit, how, damaged, programmed)
                for name, unit, nand, how, damaged, programmed in images]
        # across: the clean image of each unit on the sandbox of the other unit
        if len(units) > 1:
            for name, unit, nand, how, damaged, programmed in images:
                if name.endswith("-clean"):
                    other = [u for u in units if u != unit][0]
                    jobs.append(("%s-on-%s" % (name, SANDBOXES[other]), unit, nand, other,
                                 "clean, other unit", damaged, programmed))
        booted_logs = list(ex.map(uboot, jobs))

    results = []
    fails = 0
    for (run, unit, _nand, sb_unit, how, damaged, programmed), log in booted_logs:
        size_io = unit * N.PAGE
        must, mustnot = [], []
        if sb_unit != unit:
            expect = "slot-a"
            must = ["bad VID header offset %d, expected %d" % (size_io, sb_unit * N.PAGE),
                    "validation failed for PEB 0"]
            mustnot = ["Retrieving file", "ubi0: attached mtd"]
        else:
            expect = {"clean": "linux-A", "upgrade-unclean": "linux-C"}.get(run.split("-", 1)[1])
            if expect:
                must = ["Retrieving file: /boot/extlinux/extlinux.conf"]
            if "ubi0: attached mtd" in log:
                must += ["min./max. I/O unit sizes: %d/%d, sub-page size %d" % (size_io, size_io, size_io),
                         "VID header offset: %d (aligned %d), data offset: %d" % (size_io, size_io, 2 * size_io)]
        _, booted, errs = R.check(run, log, known, expect if expect else "any", must, mustnot)
        if not expect:      # cut cases: any consistent boot is a pass
            errs = [e for e in errs if not e.startswith("expected boot")]
            if booted is None:
                errs.append("nothing booted")
        replay = "replayed journal" if "recovery" in log.lower() or "replay" in log.lower() else ""
        fails += bool(errs)
        results.append((run, unit, SANDBOXES[sb_unit], how, programmed, len(damaged), booted, errs))
        print("%s  %-26s %-11s %-21s pages=%-6d damaged=%d boot=%s %s" %
              ("PASS" if not errs else "FAIL", run, SANDBOXES[sb_unit], how, programmed, len(damaged),
               booted, replay))
        for e in errs:
            print("        " + e)
    with open(os.path.join(WORK, "results.json"), "w") as f:
        json.dump(results, f, indent=1)
    print("%d/%d cases passed; logs in %s" % (len(results) - fails, len(results), WORK))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())

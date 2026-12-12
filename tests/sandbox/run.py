#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Boot-flow tests: the production environment in the sandbox on the ctsim
NAND emulator. Run mkimages.py first.

Each scenario boots U-Boot (out/sandbox) on one NAND image with a fault
list, imports the default environment of the ARM build unchanged
(out/ctnand/u-boot-initial-env, or out/ctnand-bc/ for altbootcmd), and runs
ctnand_bootcmd. The sandbox bootm prints "ctsim-boot: kernel crc32=..."
for the kernel a board would start, then exits; the CRCs name the boot
path (l0, l1 = extlinux labels; slot-a, slot-b = FIT slots), and
ctnand.src= in the bootargs tells the slots apart where both hold the same
kernel (tool-*: the FITs of ctnand-bootchain's QEMU test).

Checked for every scenario, besides its expected boot path:
  - no program, erase or mark-bad reached the NAND ("ctsim: REFUSED",
    refused_writes=0),
  - no attempt to write the bad-block table,
  - kernel and initrd CRC belong to the same boot path (nothing corrupt
    or mixed is started), and the DTB has the NAND controller enabled.

The summary shows the NAND page reads and the UBI attaches of each path
(the emulator's counters); sandbox-results.json keeps them. A scenario in
READ_EXACT must read exactly the pages that facts.json gives for its
image between its first and its last "ctsim" line. A scenario whose
image mkimages.py did not build (tool-* without the FITs of
ctnand-bootchain) is skipped.

The images have the board's UBI minimum I/O unit (mkimages.py: 16384
bytes, two NAND pages, as Linux writes the UBI through mlcguard), and the
sandbox build has the same (P15, CONFIG_MTD_UBI_MIN_IO_PAGES=2). The
variant io1 runs every scenario with a 1-page unit on both sides instead.

Usage: run.py [-j N] [--env-out DIR] [--variant rr-bc|io1] [scenario...]
  --env-out DIR   take <variant>/u-boot-initial-env from DIR instead of out/
                  (to run the scenarios with the environment of another build)
  --variant rr-bc the shipped combination: the sandbox-rr-bc build (P6 and
                  P9 compiled in) and the environment of ctnand-rr-bc for
                  every scenario; logs in runs-rr-bc/
  --variant io1   the 1-page UBI minimum I/O unit: the sandbox-io1 build on
                  the images of "mkimages.py --min-io-pages 1 <work>/io1";
                  facts, logs and results in <work>/io1/
"""

import argparse
import concurrent.futures
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import inputs as I         # noqa: E402
import nandimg as N        # noqa: E402

OUT = I.OUT
WORK = I.TEST_WORK
SANDBOX = os.path.join(OUT, "sandbox/u-boot")
SANDBOX_DTB = os.path.join(OUT, "sandbox/u-boot.dtb")
ENV = {"ctnand": os.path.join(OUT, "ctnand/u-boot-initial-env"),
       "ctnand-bc": os.path.join(OUT, "ctnand-bc/u-boot-initial-env")}
SCRATCH_ADDR = "0x30000000"     # sandbox RAM is 1.5 GiB; the board's addresses stay valid
RUNS, RESULTS = "runs", "sandbox-results.json"      # below WORK


def F(key, idx=None):
    """Fault-page lookup in facts.json, resolved per image at run time."""
    return (key, idx)


# Stray bytes on a noisy, unattended UART (no Ctrl-C: autoboot disables it
# while bootcmd runs on the board, but sandbox -c does not).
NOISE = b"x\r1\r\x1b[A q\r" * 64

# name: (image, faults, env, commands, expected boot, must-contain, must-not-contain)
# faults: {"ecc": [...], "flips": [(page, n)], "bad": [blocks]}, pages via F().
# must-contain: a string, or (string, n) for exactly n occurrences.
BOOT = "run ctnand_bootcmd"
# The rescue step ends in PXE and DHCP, which nothing answers in the sandbox.
# One second per BOOTP attempt instead of U-Boot's default is enough to see
# that the step ran; "ctsim" then prints the counters (no boot does it).
NO_NET_WAIT = "setenv bootpretryperiod 1000; "
ATTACH = "ubi0: attaching mtd"
# the attach used the unit of the image set (facts.json: min_io)
UNIT_LINES = ["min./max. I/O unit sizes: %(min_io)d/%(min_io)d, sub-page size %(min_io)d",
              "VID header offset: %(min_io)d (aligned %(min_io)d), data offset: %(data_offset)d"]
# rootfs without "ro": U-Boot attaches it read-only all the same [P15]
WRITABLE_ROOTFS = "setenv mtdparts mtdparts=sunxi-nand.0:7808m@0x17800000(rootfs); "
SCENARIOS = {
    # --- primary path ---------------------------------------------------------------
    "normal": ("good", {}, "ctnand", BOOT, "l0",
               ["attach in read-only mode", "Retrieving file: /boot/extlinux/extlinux.conf"] + UNIT_LINES,
               ["Enter choice"]),
    # extlinux.conf has "menu title" + "prompt 0" (u-boot-menu): no menu prompt [P12]
    "serial-noise": ("good", {}, "ctnand", BOOT, "l0", [], ["Enter choice", "x not found"]),
    # --- class A: a file of the default label cannot be loaded -> next label ---------
    "kernel-l0-unreadable": ("good", {"ecc": [F("page_kernel_l0")]}, "ctnand", BOOT, "l1",
                             ["Skipping l0 for failure retrieving kernel",
                              "Skipping l0r for failure retrieving kernel"], []),
    "initrd-l0-unreadable": ("good", {"ecc": [F("page_initrd_l0")]}, "ctnand", BOOT, "l1",
                             ["Skipping l0 for failure retrieving initrd"], []),
    "dtb-l0-missing": ("nodtb-l0", {}, "ctnand", BOOT, "l1",
                       ["Skipping l0 for failure retrieving FDT"], []),
    "both-kernels-unreadable": ("good", {"ecc": [F("page_kernel_l0"), F("page_kernel_l1")]},
                                "ctnand", BOOT, "slot-a",
                                ["Skipping l1 for failure retrieving kernel",
                                 "ctnand: trying FIT slot boot-a"], []),
    "overlay-missing": ("nooverlay", {}, "ctnand", BOOT, "slot-a",
                        ["Skipping l0 for failure applying FDT overlays"], []),
    # --- class B: filesystem unusable -> FIT slot A -------------------------------
    "extlinux-missing": ("noconf", {}, "ctnand", BOOT, "slot-a", [], ["Retrieving file"]),
    "ubifs-superblock-unreadable": ("good", {"ecc": [F("page_sb")]}, "ctnand", BOOT, "slot-a", [], []),
    "ubifs-master-unreadable": ("good", {"ecc": [F("pages_master", 0), F("pages_master", 1)]},
                                "ctnand", BOOT, "slot-a", [], []),
    "ubifs-index-root-unreadable": ("good", {"ecc": [F("page_index_root")]}, "ctnand", BOOT,
                                    "slot-a", [], []),
    "ubi-vtbl-unreadable": ("good", {"ecc": [F("pages_vtbl", 0), F("pages_vtbl", 1)]},
                            "ctnand", BOOT, "slot-a", [], []),
    "rootfs-erased": ("nofs", {}, "ctnand", BOOT, "slot-a",
                      ["Skipping bad block 0x01a00000"], []),
    # a UBI of the other minimum I/O unit (on the board: the U-Boot without
    # P15 on the UBI that mlcguard writes): the attach fails at the first PEB
    "ubi-min-io-mismatch": ("other-min-io", {}, "ctnand", BOOT, "slot-a",
                            ["bad VID header offset %(other_min_io)d, expected %(min_io)d",
                             "validation failed for PEB 0", (ATTACH, 1)],
                            ["Retrieving file", "ubi0: attached mtd"]),
    # --- FIT slots ----------------------------------------------------------------
    "slot-a-hash-mismatch": ("nofs-slota-bad", {}, "ctnand", BOOT, "slot-b",
                             ["ctnand: FIT slot order boot-a boot-b", "ctnand: FIT slot boot-a failed"], []),
    # an uncorrectable page or no FIT: no generation, and nothing to boot from RAM
    "slot-a-unreadable": ("nofs", {"ecc": [F("page_slot_a_mid")]}, "ctnand", BOOT, "slot-b",
                          ["ctnand: FIT slot boot-a not readable", "ctnand: FIT slot order boot-b boot-a"],
                          ["ctnand: trying FIT slot boot-a"]),
    "slot-a-erased": ("nofs-slota-erased", {}, "ctnand", BOOT, "slot-b",
                      ["ctnand: FIT slot boot-a not readable", "ctnand: FIT slot order boot-b boot-a"],
                      ["ctnand: trying FIT slot boot-a"]),
    "nothing-bootable": ("nofs-noslots", {}, "ctnand", NO_NET_WAIT + BOOT + "; ctsim", None,
                         ["ctnand: no bootable FIT slot", "ctnand: trying removable media and network",
                          "BOOTP broadcast", (ATTACH, 1)], []),
    # --- ECC bitflips at or above the threshold are corrected data -------------------
    "bitflips-fs-and-slot": ("good", {"flips": [(F("page_kernel_l0"), 35), (F("page_initrd_l0"), 38),
                                                (F("pages_master", 0), 31)]},
                             "ctnand", BOOT, "l0", [], []),
    "bitflips-slot": ("nofs", {"flips": [(F("pages_slot_a", 0), 39), (F("pages_slot_a", 2), 35)]},
                      "ctnand", BOOT, "slot-a", [], []),
    # --- bad-block table, read-only (P4) ------------------------------------------------
    "bbt-absent": ("nobbt", {}, "ctnand", BOOT, "l0",
                   ["nand_bbt: no bad block table found, read-only: not creating one"], []),
    "bbt-absent-markers-ignored": ("nobbt", {"bad": list(range(12, 60)) + list(range(188, 200))},
                                   "ctnand", BOOT, "l0", [], ["Skipping bad block"]),
    "bbt-mirror-missing": ("bbt-mainonly", {}, "ctnand", BOOT, "l0", [], []),
    "bbt-main-unreadable": ("good", {"ecc": [4095 * N.PPB]}, "ctnand",
                            "nand bad; ubi part rootfs; ubifsmount ubi0:rootfs; ubifsumount; " + BOOT,
                            "l0", ["  01a00000", "  05000000", "  19000000"], []),
    # --- slot order: the higher /ctnand,generation first ---------------------------------
    # both slots are read into RAM, then the newer one boots from there; nofs:
    # slot A generation 2, slot B generation 1, bad blocks 13 (boot-a) and 40 (boot-b)
    "slots-a-newer": ("nofs", {}, "ctnand", BOOT, "slot-a",
                      ["ctnand: FIT slot boot-a read, generation 0x00000002",
                       "ctnand: FIT slot boot-b read, generation 0x00000001",
                       "ctnand: FIT slot order boot-a boot-b", "Skipping bad block 0x01a00000",
                       "Skipping bad block 0x05000000"],
                      ["ctnand: trying FIT slot boot-b"]),
    "slots-b-newer": ("nofs-b-newer", {}, "ctnand", BOOT, "slot-b",
                      ["ctnand: FIT slot boot-a read, generation 0x00000001",
                       "ctnand: FIT slot boot-b read, generation 0x00000002", "ctnand: FIT slot order boot-b boot-a"],
                      ["ctnand: trying FIT slot boot-a"]),
    "slots-gen-equal": ("nofs-gen-equal", {}, "ctnand", BOOT, "slot-a",
                        ["ctnand: FIT slot boot-a read, generation 0x00000002",
                         "ctnand: FIT slot boot-b read, generation 0x00000002", "ctnand: FIT slot order boot-a boot-b"],
                        ["ctnand: trying FIT slot boot-b"]),
    "slots-gen-max": ("nofs-gen-max", {}, "ctnand", BOOT, "slot-b",
                      ["ctnand: FIT slot boot-a read, generation 0x0000FFFE",
                       "ctnand: FIT slot boot-b read, generation 0x0000FFFF", "ctnand: FIT slot order boot-b boot-a"],
                      ["ctnand: trying FIT slot boot-a"]),
    # the newest slot first, its hash check fails, the other one boots (from RAM)
    "slots-newest-hash-mismatch": ("nofs-b-newer-b-bad", {}, "ctnand", BOOT, "slot-a",
                                   ["ctnand: FIT slot order boot-b boot-a", "ctnand: FIT slot boot-b failed",
                                    "ctnand: trying FIT slot boot-a"], []),
    "slots-newest-header-unreadable": ("nofs-b-newer", {"ecc": [F("page_slot_b_head")]}, "ctnand", BOOT,
                                       "slot-a", ["ctnand: FIT slot boot-b not readable",
                                                  "ctnand: FIT slot order boot-a boot-b"],
                                       ["ctnand: trying FIT slot boot-b"]),
    "slots-newest-page-unreadable": ("nofs-b-newer", {"ecc": [F("page_slot_b_mid")]}, "ctnand", BOOT,
                                     "slot-a", ["ctnand: FIT slot boot-b not readable",
                                                "ctnand: FIT slot order boot-a boot-b"],
                                     ["ctnand: trying FIT slot boot-b"]),
    # generation 0: none, the other slot first, but still tried
    "slots-no-generation-last": ("nofs-a-legacy", {}, "ctnand", BOOT, "slot-b",
                                 ["ctnand: FIT slot boot-a read, generation 0x00000000",
                                  "ctnand: FIT slot order boot-b boot-a"],
                                 ["ctnand: trying FIT slot boot-a"]),
    "slots-no-generation-tried": ("nofs-a-legacy-b-bad", {}, "ctnand", BOOT, "slot-a",
                                  ["ctnand: FIT slot boot-a read, generation 0x00000000",
                                   "ctnand: FIT slot order boot-b boot-a", "ctnand: FIT slot boot-b failed",
                                   "ctnand: trying FIT slot boot-a"], []),
    "slots-gen-zero": ("nofs-a-gen0", {}, "ctnand", BOOT, "slot-b",
                       ["ctnand: FIT slot boot-a read, generation 0x00000000",
                        "ctnand: FIT slot order boot-b boot-a"], ["ctnand: trying FIT slot boot-a"]),
    "slots-gen-out-of-range": ("nofs-b-gen-big", {}, "ctnand", BOOT, "slot-a",
                               ["ctnand: FIT slot boot-b read, generation 0x00000000",
                                "ctnand: FIT slot order boot-a boot-b"], ["ctnand: trying FIT slot boot-b"]),
    "slots-gen-wrong-length": ("nofs-b-gen-wide", {}, "ctnand", BOOT, "slot-a",
                               ["ctnand: FIT slot boot-b read, generation 0x00000000",
                                "ctnand: FIT slot order boot-a boot-b"], ["ctnand: trying FIT slot boot-b"]),
    "slots-both-hash-mismatch": ("nofs-both-bad", {}, "ctnand", NO_NET_WAIT + BOOT + "; ctsim", None,
                                 ["ctnand: FIT slot order boot-a boot-b", "ctnand: FIT slot boot-a failed",
                                  "ctnand: FIT slot boot-b failed", "ctnand: no bootable FIT slot",
                                  "ctnand: trying removable media and network", "BOOTP broadcast"], []),
    "slots-both-headers-unreadable": ("nofs", {"ecc": [F("page_slot_a_head"), F("page_slot_b_head")]},
                                      "ctnand", NO_NET_WAIT + BOOT + "; ctsim", None,
                                      ["ctnand: FIT slot boot-a not readable", "ctnand: FIT slot boot-b not readable",
                                       "ctnand: no bootable FIT slot", "ctnand: trying removable media and network",
                                       "BOOTP broadcast"], ["ctnand: trying FIT slot"]),
    # what the slot step reads: the header page and the whole FIT of each slot,
    # once; the boot then needs no NAND read
    "slot-reads": ("nofs-b-newer", {}, "ctnand", "nand bad; ctsim; run ctnand_slots", "slot-b",
                   ["ctnand: FIT slot order boot-b boot-a"], []),
    # the FITs that ctnand-bootchain slot-sync wrote (A generation 1, B generation 2),
    # and the same with generation 3 written into slot A
    "tool-fits-b-newer": ("tool", {}, "ctnand", BOOT, "tool-slot-b",
                          ["ctnand: FIT slot boot-a read, generation 0x00000001",
                           "ctnand: FIT slot boot-b read, generation 0x00000002", "ctnand: FIT slot order boot-b boot-a"],
                          ["ctnand: trying FIT slot boot-a"]),
    "tool-fits-a-newer": ("tool-a-newer", {}, "ctnand", BOOT, "tool-slot-a",
                          ["ctnand: FIT slot boot-a read, generation 0x00000003",
                           "ctnand: FIT slot order boot-a boot-b"], ["ctnand: trying FIT slot boot-b"]),
    # --- optional boot counter: altbootcmd tries the slots first (P9) ------------------
    "altbootcmd-slots-first": ("good", {}, "ctnand-bc", "run altbootcmd", "slot-a",
                               ["ctnand: boot limit reached", "ctnand: FIT slot order boot-a boot-b"],
                               ["Retrieving file", ATTACH]),
    "altbootcmd-newest-slot": ("good-b-newer", {}, "ctnand-bc", "run altbootcmd", "slot-b",
                               ["ctnand: boot limit reached", "ctnand: FIT slot order boot-b boot-a"],
                               ["Retrieving file", ATTACH, "ctnand: trying FIT slot boot-a"]),
    # no slot: previous kernel from extlinux-prev.conf, then extlinux.conf, on one
    # attach and one mount (no unmount before the kernel starts)
    "altbootcmd-prev-conf": ("prevconf-noslots", {}, "ctnand-bc", "run altbootcmd", "l1",
                             ["ctnand: no bootable FIT slot",
                              "Retrieving file: /boot/extlinux/extlinux-prev.conf", (ATTACH, 1)],
                             ["Retrieving file: /boot/extlinux/extlinux.conf"]),
    "altbootcmd-prev-conf-missing": ("noslots", {}, "ctnand-bc", "run altbootcmd", "l0",
                                     ["ctnand: no bootable FIT slot",
                                      "Retrieving file: /boot/extlinux/extlinux.conf", (ATTACH, 1),
                                      ("Unmounting UBIFS", 0)],
                                     ["extlinux-prev.conf"]),
    "altbootcmd-prev-kernel-unreadable": ("prevconf-noslots", {"ecc": [F("page_kernel_l1")]}, "ctnand-bc",
                                          "run altbootcmd", "l0",
                                          ["Retrieving file: /boot/extlinux/extlinux-prev.conf",
                                           "Retrieving file: /boot/extlinux/extlinux.conf", (ATTACH, 1),
                                           ("Unmounting UBIFS", 0)], []),
    "altbootcmd-nothing-bootable": ("nofs-noslots", {}, "ctnand-bc",
                                    NO_NET_WAIT + "run altbootcmd; ctsim", None,
                                    ["ctnand: no bootable FIT slot",
                                     "ctnand: trying removable media and network", (ATTACH, 1)], []),
    # --- a writable rootfs partition: P15 attaches it read-only all the same. The
    # auto-resize flag of the image (a volume-table write on a read-write attach)
    # and the write commands stop in UBI: no program or erase reaches the NAND ---
    "ubi-writable-partition": ("good", {}, "ctnand",
                               WRITABLE_ROOTFS + "ubi part rootfs; ubifsmount ubi0:rootfs; ubifsls /boot; "
                               "ubifsumount; ubi write 0x30000000 rootfs 0x2000; ubi remove rootfs; ctsim", None,
                               ["min. I/O unit of %(pages)d flash pages, attach in read-only mode",
                                "vmlinuz-6.12.121+deb13-armmp", "Cannot start volume update",
                                "It's read-only mode", "refused_writes=0"] + UNIT_LINES,
                               ["write-protected"]),
    # --- UBIFS content: zstd nodes from Debian's mkfs.ubifs ------------------------------
    "zstd-file-read": ("good", {}, "ctnand",
                       "ubi part rootfs; ubifsmount ubi0:rootfs; ubifsls /boot; "
                       "load ubi 0 " + SCRATCH_ADDR + " %(zstd_path)s; crc32 " + SCRATCH_ADDR +
                       " ${filesize}; ubifsumount; ctsim", None,
                       ["attach in read-only mode", "==> %(zstd_crc)s", "refused_writes=0"], []),
}


# page reads between the first and the last "ctsim" line of a scenario, as
# the facts.json key of its image ("ctsim-boot" prints the counters too)
READ_EXACT = {"slot-reads": "slot_read_pages"}

# scenarios that need a minimum I/O unit of more than one page (P15's
# read-only attach of a writable partition): skipped by the io1 variant
MULTI_PAGE_ONLY = {"ubi-writable-partition"}


def resolve(facts, image, spec):
    if isinstance(spec, int):
        return spec
    key, idx = spec
    v = facts["images"][image][key]
    return v[idx] if idx is not None else v


def run_sandbox(d, image, faults, env, cmds, timeout, console_in=None, sandbox=None):
    """Boot the sandbox on `image` (via a symlink in run dir d, so that runs
    can share an image) with a resolved fault dict; return the console log.
    console_in: bytes arriving on the serial console (default: none).
    sandbox: (u-boot, u-boot.dtb) of another sandbox build."""
    binary, dtb = sandbox or (SANDBOX, SANDBOX_DTB)
    os.makedirs(d, exist_ok=True)
    nand = os.path.join(d, "nand")
    N.remove(nand)
    os.symlink(image, nand)
    N.write_faults(nand + ".faults", **faults)
    # backing file of the sandbox's emulated USB stick (sandbox.dtsi); without
    # it the rescue step spends 80 s probing the stick
    with open(os.path.join(d, "flash.bin"), "wb") as f:
        f.truncate(1 << 20)
    script = ("load hostfs - %s %s; env import -d -t %s ${filesize}; " %
              (SCRATCH_ADDR, ENV[env], SCRATCH_ADDR)) + cmds
    try:
        p = subprocess.run([binary, "-d", dtb, "--ctsim", nand] + (["-c", script] if cmds else []),
                           cwd=d, capture_output=True, timeout=timeout, input=console_in or b"")
        log = (p.stdout + p.stderr).decode(errors="replace")
        if p.returncode not in (0, 1):
            log += "\nSANDBOX EXIT %d\n" % p.returncode
    except subprocess.TimeoutExpired as e:
        log = ((e.stdout or b"") + (e.stderr or b"")).decode(errors="replace") + "\nTIMEOUT\n"
    log = re.sub(r"\x1b\[[0-9;]*m", "", log)
    with open(os.path.join(d, "log.txt"), "w") as f:
        f.write(log)
    return log


def run_one(name, facts, timeout):
    image, faults, env, cmds, expect, must, mustnot = SCENARIOS[name]
    if image not in facts["images"] or (name in MULTI_PAGE_ONLY and facts["min_io"] <= N.PAGE):
        return name, None, None, None, 0
    resolved = {"ecc": [resolve(facts, image, p) for p in faults.get("ecc", [])],
                "flips": [(resolve(facts, image, p), n) for p, n in faults.get("flips", [])],
                "bad": faults.get("bad", [])}
    subst = {"zstd_path": facts["zstd_txt"]["path"], "zstd_crc": facts["zstd_txt"]["crc"],
             "min_io": facts["min_io"], "other_min_io": facts["other_min_io"],
             "data_offset": 2 * facts["min_io"], "pages": facts["min_io"] // N.PAGE}
    log = run_sandbox(os.path.join(WORK, RUNS, name), facts["images"][image]["path"],
                      resolved, env, cmds % subst, timeout,
                      NOISE if name == "serial-noise" else None)
    must = [m if isinstance(m, tuple) else m % subst for m in must]
    mustnot = [m % subst for m in mustnot]
    name, booted, errs = check(name, log, facts, expect, must, mustnot)
    if name in READ_EXACT:
        reads = [int(n) for n in re.findall(r"ctsim: page_reads=(\d+)", log)]
        used = reads[-1] - reads[0] if len(reads) >= 2 else None
        want = facts["images"][image][READ_EXACT[name]]
        if used != want:
            errs.append("page reads: %s, expected %d" % (used, want))
        return name, booted, errs, used, counters(log)[1]
    return (name, booted, errs) + counters(log)[:2]


def counters(log):
    """(page reads, UBI attaches) of a run; reads is None without a counter line."""
    m = re.findall(r"ctsim: page_reads=(\d+) ecc_failed=\d+ refused_writes=(\d+)", log)
    return (int(m[-1][0]) if m else None, log.count(ATTACH), int(m[-1][1]) if m else None)


def check(name, log, facts, expect, must, mustnot):
    errs = []
    if counters(log)[2]:
        errs.append("write attempts counted by the emulator: %d" % counters(log)[2])
    if "TIMEOUT" in log:
        errs.append("timed out")
    if "SANDBOX EXIT" in log:
        errs.append("U-Boot crashed: " + log.rsplit("SANDBOX EXIT", 1)[1].strip())
    for bad in ("ctsim: REFUSED", "nand_bbt: read-only, not writing"):
        if bad in log:
            errs.append("write attempt: " + next(l for l in log.splitlines() if bad in l))
    if "ctsim: cannot open" in log or "ctsim: nand_scan" in log:
        errs.append("emulator did not start")
    boots = re.findall(r'ctsim-boot: kernel crc32=(\w+) len=\d+ initrd crc32=(\w+) len=\d+ '
                       r'nfc=(\S+) bootargs="([^"]*)"', log)
    booted = None
    if boots:
        kcrc, icrc, nfc, bootargs = boots[0]
        # ctnand.src= of each FIT boot path (default: its name, for slot-*)
        src = dict({k: k for k in facts["kernels"] if k.startswith("slot")}, **facts.get("src", {}))
        paths = [k for k, v in facts["kernels"].items() if v == kcrc and facts["initrds"].get(k) == icrc]
        if len(paths) > 1:      # the same images in both slots: the bootargs tell them apart
            paths = [k for k in paths if k in src and "ctnand.src=%s " % src[k] in bootargs + " "]
        if len(paths) != 1:
            errs.append("started unknown or mixed images: kernel %s initrd %s" % (kcrc, icrc))
        else:
            booted = paths[0]
        if nfc != "okay":
            errs.append("NAND controller in the kernel's DTB: %s" % nfc)
        if booted in src:
            if "ctnand.src=%s " % src[booted] not in bootargs + " ":
                errs.append("bootargs not from the FIT's DTB: %r" % bootargs)
        elif "root=ubi0:rootfs" not in bootargs or "ctnand.src" in bootargs:
            errs.append("bootargs not from extlinux.conf: %r" % bootargs)
    if expect != booted:
        errs.append("expected boot %s, got %s" % (expect, booted))
    for m in must:
        if isinstance(m, tuple):
            if log.count(m[0]) != m[1]:
                errs.append("%r: %d times in output, expected %d" % (m[0], log.count(m[0]), m[1]))
        elif m not in log:
            errs.append("missing in output: %r" % m)
    for m in mustnot:
        if m in log:
            errs.append("unexpected in output: %r" % m)
    return name, booted, errs


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("-j", type=int, default=os.cpu_count())
    ap.add_argument("-t", "--timeout", type=int, default=300)
    ap.add_argument("--env-out", metavar="DIR", help="directory with <variant>/u-boot-initial-env")
    ap.add_argument("--variant", choices=("rr-bc", "io1"),
                    help="rr-bc: sandbox-rr-bc with the ctnand-rr-bc environment; "
                         "io1: sandbox-io1 on the 1-page images in <work>/io1")
    ap.add_argument("names", nargs="*")
    args = ap.parse_args()
    global SANDBOX, SANDBOX_DTB, RUNS, RESULTS, WORK
    if args.env_out:
        for v in ENV:
            ENV[v] = os.path.join(os.path.abspath(args.env_out), v, "u-boot-initial-env")
    if args.variant == "io1":
        SANDBOX = os.path.join(OUT, "sandbox-io1/u-boot")
        SANDBOX_DTB = os.path.join(OUT, "sandbox-io1/u-boot.dtb")
        WORK = os.path.join(WORK, "io1")
    elif args.variant:
        SANDBOX = os.path.join(OUT, "sandbox-rr-bc/u-boot")
        SANDBOX_DTB = os.path.join(OUT, "sandbox-rr-bc/u-boot.dtb")
        for v in ENV:
            ENV[v] = os.path.join(os.path.abspath(args.env_out or OUT), "ctnand-rr-bc", "u-boot-initial-env")
        RUNS, RESULTS = "runs-rr-bc", "sandbox-rr-bc-results.json"
    I.require(os.path.join(WORK, "facts.json"), SANDBOX, SANDBOX_DTB, *ENV.values())
    with open(os.path.join(WORK, "facts.json")) as f:
        facts = json.load(f)
    names = args.names or list(SCENARIOS)
    unknown = [n for n in names if n not in SCENARIOS]
    if unknown:
        sys.exit("run.py: unknown scenario: %s" % ", ".join(unknown))
    fails = skips = 0
    results = {}
    with concurrent.futures.ThreadPoolExecutor(args.j) as ex:
        for name, booted, errs, reads, attaches in ex.map(lambda n: run_one(n, facts, args.timeout), names):
            if errs is None:
                skips += 1
                why = ("needs a minimum I/O unit of more than one page" if name in MULTI_PAGE_ONLY else
                       "image %s not built (FITs of ctnand-bootchain: BOOTCHAIN_FITS)" % SCENARIOS[name][0])
                results[name] = {"pass": None, "skipped": why}
                print("SKIP  %-34s %s" % (name, why))
                continue
            status = "PASS" if not errs else "FAIL"
            fails += bool(errs)
            results[name] = {"pass": not errs, "boot": booted, "page_reads": reads, "ubi_attaches": attaches}
            print("%s  %-34s boot=%-7s page reads=%-6s UBI attaches=%d" %
                  (status, name, booted or "-", "-" if reads is None else reads, attaches))
            for e in errs:
                print("        " + e)
    with open(os.path.join(WORK, RESULTS), "w") as f:
        json.dump(results, f, indent=1, sort_keys=True)
    print("%d/%d scenarios passed%s; logs in %s" % (len(names) - fails - skips, len(names) - skips,
                                                   ", %d skipped" % skips if skips else "",
                                                   os.path.join(WORK, RUNS)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Boot-flow tests: the production environment in the sandbox on the ctsim
NAND emulator. Run mkimages.py first.

Each scenario boots U-Boot (out/sandbox) on one NAND image with a fault
list, imports the default environment of the ARM build unchanged
(out/ctnand/u-boot-initial-env, or out/ctnand-bc/ for altbootcmd), and runs
ctnand_bootcmd. The sandbox bootm prints "ctsim-boot: kernel crc32=..."
for the kernel a board would start, then exits; the CRCs name the boot
path (l0, l1 = extlinux labels; slot-a, slot-b = FIT slots).

Checked for every scenario, besides its expected boot path:
  - no program, erase or mark-bad reached the NAND ("ctsim: REFUSED"),
  - no attempt to write the bad-block table,
  - kernel and initrd CRC belong to the same boot path (nothing corrupt
    or mixed is started), and the DTB has the NAND controller enabled.

Usage: run.py [-j N] [-k] [scenario...]   (-k: keep going, list all failures)
"""

import argparse
import concurrent.futures
import json
import os
import re
import subprocess
import sys

import nandimg as N

HERE = os.path.dirname(os.path.abspath(__file__))
UB = os.path.dirname(os.path.dirname(HERE))
OUT = os.path.join(UB, "out")
WORK = os.path.join(UB, "tests/work")
SANDBOX = os.path.join(OUT, "sandbox/u-boot")
SANDBOX_DTB = os.path.join(OUT, "sandbox/u-boot.dtb")
ENV = {"ctnand": os.path.join(OUT, "ctnand/u-boot-initial-env"),
       "ctnand-bc": os.path.join(OUT, "ctnand-bc/u-boot-initial-env")}
SCRATCH_ADDR = "0x30000000"     # sandbox RAM is 1.5 GiB; the board's addresses stay valid


def F(key, idx=None):
    """Fault-page lookup in facts.json, resolved per image at run time."""
    return (key, idx)


# Stray bytes on a noisy, unattended UART (no Ctrl-C: autoboot disables it
# while bootcmd runs on the board, but sandbox -c does not).
NOISE = b"x\r1\r\x1b[A q\r" * 64

# name: (image, faults, env, commands, expected boot, must-contain, must-not-contain)
# faults: {"ecc": [...], "flips": [(page, n)], "bad": [blocks]}, pages via F().
BOOT = "run ctnand_bootcmd"
SCENARIOS = {
    # --- primary path ---------------------------------------------------------------
    "normal": ("good", {}, "ctnand", BOOT, "l0",
               ["attach in read-only mode", "Retrieving file: /boot/extlinux/extlinux.conf"],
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
    # --- FIT slots ----------------------------------------------------------------
    "slot-a-hash-mismatch": ("nofs-slota-bad", {}, "ctnand", BOOT, "slot-b",
                             ["ctnand: FIT slot boot-a failed"], []),
    "slot-a-unreadable": ("nofs", {"ecc": [F("page_slot_a_mid")]}, "ctnand", BOOT, "slot-b",
                          ["ctnand: FIT slot boot-a failed"], []),
    "slot-a-erased": ("nofs-slota-erased", {}, "ctnand", BOOT, "slot-b",
                      ["ctnand: FIT slot boot-a failed"], []),
    "nothing-bootable": ("nofs-noslots", {}, "ctnand", BOOT, None,
                         ["ctnand: no bootable FIT slot", "ctnand: trying removable media and network"], []),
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
    # --- optional boot counter: altbootcmd tries the slots first (P9) ------------------
    "altbootcmd-slots-first": ("good", {}, "ctnand-bc", "run altbootcmd", "slot-a",
                               ["ctnand: boot limit reached"], ["Retrieving file"]),
    # --- UBIFS content: zstd nodes from Debian's mkfs.ubifs ------------------------------
    "zstd-file-read": ("good", {}, "ctnand",
                       "ubi part rootfs; ubifsmount ubi0:rootfs; ubifsls /boot; "
                       "load ubi 0 " + SCRATCH_ADDR + " %(zstd_path)s; crc32 " + SCRATCH_ADDR +
                       " ${filesize}; ubifsumount; ctsim", None,
                       ["attach in read-only mode", "==> %(zstd_crc)s", "refused_writes=0"], []),
}


def resolve(facts, image, spec):
    if isinstance(spec, int):
        return spec
    key, idx = spec
    v = facts["images"][image][key]
    return v[idx] if idx is not None else v


def run_sandbox(d, image, faults, env, cmds, timeout, console_in=None):
    """Boot the sandbox on `image` (via a symlink in run dir d, so that runs
    can share an image) with a resolved fault dict; return the console log.
    console_in: bytes arriving on the serial console (default: none)."""
    os.makedirs(d, exist_ok=True)
    nand = os.path.join(d, "nand")
    N.remove(nand)
    os.symlink(image, nand)
    N.write_faults(nand + ".faults", **faults)
    script = ("load hostfs - %s %s; env import -d -t %s ${filesize}; " %
              (SCRATCH_ADDR, ENV[env], SCRATCH_ADDR)) + cmds
    try:
        p = subprocess.run([SANDBOX, "-d", SANDBOX_DTB, "--ctsim", nand, "-c", script],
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
    resolved = {"ecc": [resolve(facts, image, p) for p in faults.get("ecc", [])],
                "flips": [(resolve(facts, image, p), n) for p, n in faults.get("flips", [])],
                "bad": faults.get("bad", [])}
    subst = {"zstd_path": facts["zstd_txt"]["path"], "zstd_crc": facts["zstd_txt"]["crc"]}
    log = run_sandbox(os.path.join(WORK, "runs", name), facts["images"][image]["path"],
                      resolved, env, cmds % subst, timeout,
                      NOISE if name == "serial-noise" else None)
    return check(name, log, facts, expect, [m % subst for m in must], mustnot)


def check(name, log, facts, expect, must, mustnot):
    errs = []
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
        kpath = [k for k, v in facts["kernels"].items() if v == kcrc]
        ipath = [k for k, v in facts["initrds"].items() if v == icrc]
        if not kpath or not ipath or kpath != ipath:
            errs.append("started unknown or mixed images: kernel %s initrd %s" % (kcrc, icrc))
        else:
            booted = kpath[0]
        if nfc != "okay":
            errs.append("NAND controller in the kernel's DTB: %s" % nfc)
        if booted and booted.startswith("slot"):
            if "ctnand.src=" + booted not in bootargs:
                errs.append("bootargs not from the FIT's DTB: %r" % bootargs)
        elif "root=ubi0:rootfs" not in bootargs or "ctnand.src" in bootargs:
            errs.append("bootargs not from extlinux.conf: %r" % bootargs)
    if expect != booted:
        errs.append("expected boot %s, got %s" % (expect, booted))
    for m in must:
        if m not in log:
            errs.append("missing in output: %r" % m)
    for m in mustnot:
        if m in log:
            errs.append("unexpected in output: %r" % m)
    return name, booted, errs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-j", type=int, default=os.cpu_count())
    ap.add_argument("-t", "--timeout", type=int, default=300)
    ap.add_argument("names", nargs="*")
    args = ap.parse_args()
    with open(os.path.join(WORK, "facts.json")) as f:
        facts = json.load(f)
    for p in [SANDBOX, SANDBOX_DTB] + list(ENV.values()):
        if not os.path.exists(p):
            sys.exit("run.py: missing %s (run ../../build.sh ctnand ctnand-bc sandbox)" % p)
    names = args.names or list(SCENARIOS)
    fails = 0
    with concurrent.futures.ThreadPoolExecutor(args.j) as ex:
        for name, booted, errs in ex.map(lambda n: run_one(n, facts, args.timeout), names):
            status = "PASS" if not errs else "FAIL"
            fails += bool(errs)
            print("%s  %-30s boot=%s" % (status, name, booted or "-"))
            for e in errs:
                print("        " + e)
    print("%d/%d scenarios passed; logs in %s" % (len(names) - fails, len(names),
                                                 os.path.join(WORK, "runs")))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())

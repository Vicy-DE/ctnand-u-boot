#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Boot counter (P9) with read-retry (P6) present: real autoboots of the
sandbox-rr-bc build, each one a start of the board. Run mkimages.py first.

A sequence runs the sandbox several times in one directory. There the file
axp209.regs plays the AXP209's registers, which survive a SoC reset
(patches/sandbox-bc/). Each start: preboot imports the environment of the
ARM build ctnand-rr-bc (preboot.env) and runs the scenario's ctnand_test;
then the board's own bootdelay_process() counts with P9's
bootcount_axp209.c and runs bootcmd or, past bootlimit (3), altbootcmd.
A start ends at bootm: the kernel would run. A kernel that crashes after
that is modelled by leaving the counter as it is; a completed boot by
clearing register 0x04, as `i2cset -f -y 0 0x34 0x04 0` does in Linux.

Checked at every start: the boot path (kernel and initrd CRCs, as in
run.py), the count and magic in axp209.regs, the messages listed, no write
to the NAND, and that P6 ran its detection ("H27UCG8T2ATR read-retry"; on
the emulator it finds no cmd_ctrl and stays off).

Usage: bootcount.py [sequence...]
"""

import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import inputs as I         # noqa: E402
import run as R            # noqa: E402

OUT = I.OUT
WORK = I.TEST_WORK
SANDBOX = os.path.join(OUT, "sandbox-rr-bc", "u-boot")
SANDBOX_DTB = os.path.join(OUT, "sandbox-rr-bc", "u-boot.dtb")
ENV = os.path.join(OUT, "ctnand-rr-bc", "u-boot-initial-env")
REG, MAGIC = 0x04, 0xbc             # CONFIG_BOOTCOUNT_AXP209_REG, bootcount_axp209.c
P6_SEEN = "H27UCG8T2ATR read-retry"
LIMIT = "Warning: Bootlimit (3) exceeded. Using altbootcmd."
ATTACH = R.ATTACH
QUICK = "setenv bootdelay 0"
# a FEL boot that supplied a script: what misc_init_r() sets, and what
# sunxi-fel would have written (the script to scriptaddr, a FIT to RAM)
FEL = (QUICK + "; setenv fel_booted 1; setenv fel_scriptaddr 43100000; "
       "load hostfs - 0x43100000 %(work)s/fel.scr; load hostfs - 0x4c000000 %(work)s/slot-a.itb")

# A step: ("boot", ctnand_test, expected boot, count after, must, must not)
#         ("clear", register)       the booted system clears the count
#         ("set", {register: value}) registers before the first start
SEQUENCES = {
    # a kernel that crashes after the hand-over, every time: three starts
    # of bootcmd, then altbootcmd and the newer slot (B), without UBI
    "crash-loop": ("good-b-newer", [
        ("boot", QUICK, "l0", 1, [], [LIMIT]),
        ("boot", QUICK, "l0", 2, [], [LIMIT]),
        ("boot", QUICK, "l0", 3, [], [LIMIT]),
        ("boot", QUICK, "slot-b", 4, [LIMIT, "ctnand: FIT slot order boot-b boot-a"],
         [ATTACH, "ctnand: trying FIT slot boot-a"]),
        ("boot", QUICK, "slot-b", 5, [LIMIT], [ATTACH]),
        # the slot kernel completes its boot and resets the counter
        ("clear", REG),
        ("boot", QUICK, "l0", 1, [], [LIMIT]),
    ]),
    # register 0x04 without the magic in 0x05 (a PMIC that lost power): count from 0
    "power-lost": ("good-b-newer", [
        ("set", {REG: 7, REG + 1: 0}),
        ("boot", QUICK, "l0", 1, [], [LIMIT]),
    ]),
    # past the limit, the newer slot fails its hash check: the other slot, from RAM
    "limit-newer-slot-broken": ("good-b-newer-b-bad", [
        ("set", {REG: 3, REG + 1: MAGIC}),
        ("boot", QUICK, "slot-a", 4, [LIMIT, "ctnand: FIT slot order boot-b boot-a",
                                      "ctnand: FIT slot boot-b failed"], [ATTACH]),
    ]),
    # past the limit without slots: the previous kernel from extlinux-prev.conf
    "limit-no-slots": ("prevconf-noslots", [
        ("set", {REG: 3, REG + 1: MAGIC}),
        ("boot", QUICK, "l1", 4, [LIMIT, "ctnand: no bootable FIT slot",
                                  "Retrieving file: /boot/extlinux/extlinux-prev.conf"], []),
    ]),
    # FEL boot with a script: it runs first, below and above the limit, and
    # neither UBI nor the slots are read
    "fel-below-limit": ("good-b-newer", [
        ("boot", FEL, "slot-a", 1, ["(FEL boot)", "ctnand-test: FEL script runs"],
         [LIMIT, ATTACH, "ctnand: FIT slot order"]),
    ]),
    "fel-above-limit": ("good-b-newer", [
        ("set", {REG: 5, REG + 1: MAGIC}),
        ("boot", FEL, "slot-a", 6, [LIMIT, "(FEL boot)", "ctnand-test: FEL script runs"],
         [ATTACH, "ctnand: FIT slot order"]),
    ]),
    # first FEL boot after another system ran: whatever it left in the data
    # buffer. With the magic, the highest count (0xff) stays 0xff and the
    # FEL script still runs first (altbootcmd); without it, counting starts
    # at 1. Neither skips the script.
    "fel-leftover-with-magic": ("good-b-newer", [
        ("set", {REG: 0xff, REG + 1: MAGIC}),
        ("boot", FEL, "slot-a", 0xff, [LIMIT, "(FEL boot)", "ctnand-test: FEL script runs"],
         [ATTACH, "ctnand: FIT slot order"]),
    ]),
    "fel-leftover-no-magic": ("good-b-newer", [
        ("set", {REG: 0xff, REG + 1: 0x5a}),
        ("boot", FEL, "slot-a", 1, ["(FEL boot)", "ctnand-test: FEL script runs"],
         [LIMIT, ATTACH, "ctnand: FIT slot order"]),
    ]),
}


def regs(d):
    p = os.path.join(d, "axp209.regs")
    if not os.path.exists(p):
        return bytes(256)
    with open(p, "rb") as f:
        return f.read()


def set_regs(d, values):
    r = bytearray(regs(d))
    for k, v in values.items():
        r[k] = v
    with open(os.path.join(d, "axp209.regs"), "wb") as f:
        f.write(bytes(r))


def run_sequence(name, facts):
    image, steps = SEQUENCES[name]
    d = os.path.join(WORK, "runs-bootcount", name)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    with open(ENV) as f:
        env = f.read()
    out, n = [], 0
    for step in steps:
        if step[0] == "set":
            set_regs(d, step[1])
            continue
        if step[0] == "clear":
            set_regs(d, {step[1]: 0})
            out.append(("clear", "register 0x%02x = 0 (completed boot)" % step[1], []))
            continue
        _, test, expect, count, must, mustnot = step
        n += 1
        with open(os.path.join(d, "preboot.env"), "w") as f:
            f.write(env + "ctnand_test=%s\n" % (test % {"work": WORK}))
        log = R.run_sandbox(d, facts["images"][image]["path"], {"ecc": [], "flips": [], "bad": []},
                            "ctnand", "", 120)
        os.rename(os.path.join(d, "log.txt"), os.path.join(d, "log%d.txt" % n))
        _, booted, errs = R.check(name, log, facts, expect, must + [P6_SEEN], mustnot)
        r = regs(d)
        if (r[REG], r[REG + 1]) != (count, MAGIC):
            errs.append("AXP209 registers 0x%02x/0x%02x = %d/0x%02x, expected %d/0x%02x"
                        % (REG, REG + 1, r[REG], r[REG + 1], count, MAGIC))
        out.append(("start %d" % n, "count %d, boot %s" % (r[REG], booted or "-"), errs))
    return name, image, out


def main():
    I.require(os.path.join(WORK, "facts.json"), os.path.join(WORK, "fel.scr"), SANDBOX, SANDBOX_DTB, ENV)
    R.SANDBOX, R.SANDBOX_DTB = SANDBOX, SANDBOX_DTB
    with open(os.path.join(WORK, "facts.json")) as f:
        facts = json.load(f)
    names = sys.argv[1:] or list(SEQUENCES)
    unknown = [x for x in names if x not in SEQUENCES]
    if unknown:
        sys.exit("bootcount.py: unknown sequence: %s" % ", ".join(unknown))
    fails, results = 0, {}
    for name in names:
        name, image, steps = run_sequence(name, facts)
        bad = [e for _, _, errs in steps for e in errs]
        fails += bool(bad)
        results[name] = {"pass": not bad, "steps": [(s, what, errs) for s, what, errs in steps]}
        print("%s  %-26s %s: %s" % ("PASS" if not bad else "FAIL", name, image,
                                    "; ".join("%s %s" % (s, what) for s, what, _ in steps)))
        for e in bad:
            print("        " + e)
    with open(os.path.join(WORK, "bootcount-results.json"), "w") as f:
        json.dump(results, f, indent=1, sort_keys=True)
    print("%d/%d sequences passed; logs in %s" % (len(names) - fails, len(names),
                                                 os.path.join(WORK, "runs-bootcount")))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())

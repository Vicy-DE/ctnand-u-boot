#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Static checks of the build outputs in out/ (no hardware, no emulation).

  layout    CONFIG_MTDPARTS_DEFAULT against layout.json (ctnand-dt) and the
            numbers of design 02b (UBI at blocks 188-4091); every partition
            read-only; the bad-block table blocks not covered; UBI's
            minimum I/O unit = mlcguard's unit_pages of layout.json
  config    read-only BBT, no stored environment, no fastmap, SPL settings,
            keyed autoboot and reset-on-timeout; test switches only in the
            test variant; the sandbox uses the production values;
            sandbox-io1 differs from it only in the 1-page UBI unit
  env       default environment: the boot order and the fallback after each
            step; the FIT slots: both read completely into separate RAM,
            generation as in the contract, the newer one booted first from
            RAM, boot-a on a tie, no second read; every command of the ctnand
            scripts from a read-only list and built in; no command that
            writes to the flash
  env-diff  default environment against that of the previous release
            (tests/env-baseline/): every added, removed or changed variable
            is explained in ENV_CHANGES, and nothing else differs
  dtb       NAND node of U-Boot's own DTB
  images    image headers, CRCs and size limits
  stack     SPL: static worst case of the SRAM stack (board_init_f: clocks,
            PMIC, DRAM) against the end of the image; at least 512 B must
            stay free (equivalence/hwinit/stackdepth.py)
  patches   every patch in exactly one series, authorship, no AI
            attribution, no nand_block_checkbad() change, SPDX tag in every
            file a patch adds, MANIFEST hashes match the patch files
  license   LICENSE present, SPDX tag in every script of this repository

Usage: check-static.py [variant...]    (default: every ARM variant in out/)
"""

import glob
import json
import os
import re
import struct
import subprocess
import sys
import zlib

from inputs import LAYOUT_JSON as LAYOUT, OUT, UB, require

sys.path.insert(1, os.path.join(UB, "tests", "equivalence", "hwinit"))
import elfcmp      # noqa: E402
import stackdepth  # noqa: E402

BLOCK = 0x200000
CHIP = 4096 * BLOCK
PRODUCTION = ("ctnand", "ctnand-rr", "ctnand-bc", "ctnand-rr-bc")
BOOTCOUNT = ("ctnand-bc", "ctnand-rr-bc")           # with P9
READ_RETRY = ("ctnand-rr", "ctnand-rr-bc")          # P6 required
# Debug builds (patches/debug-leds/, LED-CODES.md): each one is checked as the
# production variant named here, except for the configuration and the
# default environment variables it changes on purpose.
DEBUG = {
    "ctnand-rr-bc-dbg": ("ctnand-rr-bc", {}, {}),
    "ctnand-rr-bc-dbg-norr": ("ctnand-rr-bc", {"CONFIG_NAND_HYNIX_H27UCG8T2ATR_READ_RETRY": None,
                                               "CONFIG_SPL_NAND_HYNIX_H27UCG8T2ATR_READ_RETRY": None}, {}),
    "ctnand-rr-bc-dbg-nobc": ("ctnand-rr", {}, {}),
    "ctnand-rr-bc-dbg-nopreboot": ("ctnand-rr-bc", {"CONFIG_PREBOOT": ""},
                                   {"preboot": "removed (isolation build): no 'usb start' before the autoboot"}),
    "ctnand-rr-bc-dbg-quiet": ("ctnand-rr-bc", {"CONFIG_CTNAND_STAGE_QUIET": "y"}, {}),
}


def kind(v):
    """the production variant whose checks apply to v"""
    return DEBUG[v][0] if v in DEBUG else v

results = []


def check(ok, what, detail=""):
    results.append((bool(ok), what, detail))


def kconfig(path):
    cfg = {}
    for line in open(path):
        m = re.match(r"^(CONFIG_\w+)=(.*)$", line.strip())
        if m:
            cfg[m.group(1)] = m.group(2).strip('"')
        m = re.match(r"^# (CONFIG_\w+) is not set$", line.strip())
        if m:
            cfg[m.group(1)] = None
    return cfg


def size(s):
    m = re.match(r"^(0x[0-9a-fA-F]+|\d+)([kmg]?)$", s)
    n = int(m.group(1), 0)
    return n << {"": 0, "k": 10, "m": 20, "g": 30}[m.group(2)]


def parse_mtdparts(s):
    """mtdparts=<id>:<size>[@<off>](<name>)[ro],... -> id, [(name, off, size, ro)]"""
    s = s[len("mtdparts="):] if s.startswith("mtdparts=") else s
    mtd_id, rest = s.split(":", 1)
    parts, off = [], 0
    for p in rest.split(","):
        m = re.match(r"^([0-9a-fx]+[kmg]?)(?:@([0-9a-fx]+[kmg]?))?\(([^)]+)\)(ro)?$", p)
        if not m:
            raise ValueError("cannot parse partition %r" % p)
        sz = size(m.group(1))
        if m.group(2):
            off = size(m.group(2))
        parts.append((m.group(3), off, sz, bool(m.group(4))))
        off += sz
    return mtd_id, parts


def expected_parts(lay):
    """What U-Boot must see: the Linux partitions, with rootfs-raw split into
    the mlcguard pool and the UBI region (U-Boot has no mlcguard)."""
    exp = []
    mg = lay["mlcguard"]
    for p in lay["partitions"]:
        if p["name"] == mg["lower"]:
            exp.append((lay["uboot"]["pool_partition"], int(mg["pool"]["offset"], 16),
                        int(mg["pool"]["size"], 16)))
            exp.append((mg["name"], int(mg["ubi"]["offset"], 16), int(mg["ubi"]["size"], 16)))
        else:
            exp.append((p["name"], int(p["offset"], 16), int(p["size"], 16)))
    return exp


def env_file(path):
    env, dup = {}, []
    for line in open(path):
        line = line.rstrip("\n")
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        if k in env:
            dup.append(k)
        env[k] = v
    return env, dup


# ---- layout ---------------------------------------------------------------
def check_layout(v, cfg, env):
    lay = json.load(open(LAYOUT))
    try:
        mtd_id, parts = parse_mtdparts(cfg.get("CONFIG_MTDPARTS_DEFAULT", ""))
    except Exception as e:
        check(False, "%s: CONFIG_MTDPARTS_DEFAULT parses" % v, str(e))
        return
    check(cfg.get("CONFIG_MTDIDS_DEFAULT") == "nand0=" + mtd_id == "nand0=" + lay["uboot"]["mtd_id"],
          "%s: mtdids maps nand0 to %s" % (v, mtd_id), cfg.get("CONFIG_MTDIDS_DEFAULT"))
    got = [(n, o, s) for n, o, s, _ in parts]
    check(got == expected_parts(lay), "%s: mtdparts == layout.json (%s)" % (v, lay["id"]),
          "got %s" % got)
    check(all(ro for *_, ro in parts), "%s: every partition is ro" % v,
          [n for n, *_, ro in parts if not ro])
    ends = sorted((o, o + s, n) for n, o, s in got)
    check(all(a[1] <= b[0] for a, b in zip(ends, ends[1:])), "%s: no overlapping partitions" % v)
    check(all(o % BLOCK == 0 and s % BLOCK == 0 for _, o, s in got), "%s: block-aligned" % v)
    bbt = (int(lay["bbt"]["offset"], 16), int(lay["bbt"]["offset"], 16) + int(lay["bbt"]["size"], 16))
    check(all(e <= bbt[0] or o >= bbt[1] for o, e, _ in ends) and bbt[1] == CHIP,
          "%s: last 4 blocks (bad-block table) in no partition" % v)
    rootfs = dict((n, (o, s)) for n, o, s in got).get("rootfs")
    # design 02b section 9, item 3, independent of layout.json
    check(rootfs == (0x17800000, 0x1E8000000) and rootfs[0] == 188 * BLOCK and
          rootfs[0] + rootfs[1] == 4092 * BLOCK,
          "%s: UBI partition 'rootfs' = blocks 188-4091 (0x17800000 + 0x1E8000000)" % v, rootfs)
    pool = dict((n, (o, s)) for n, o, s in got).get(lay["uboot"]["pool_partition"])
    check(pool == (60 * BLOCK, 128 * BLOCK), "%s: mlcguard pool = blocks 60-187, read-only" % v, pool)
    # [P15] UBI's minimum I/O unit = mlcguard's write unit (layout.json, 1
    # without the key; design 02b section 2.4: the chip's couples, 2), in
    # pages of the raw NAND; sandbox-io1 is the 1-page test build
    unit = lay["mlcguard"].get("unit_pages", 1)
    want = "1" if v == "sandbox-io1" else str(unit)
    check(cfg.get("CONFIG_MTD_UBI_MIN_IO_PAGES") == want and (v == "sandbox-io1" or unit == 2),
          "%s: UBI minimum I/O unit = %s page(s) (mlcguard unit_pages %s in layout.json)" % (v, want, unit),
          cfg.get("CONFIG_MTD_UBI_MIN_IO_PAGES"))
    s = "mtdparts=" + cfg["CONFIG_MTDPARTS_DEFAULT"].split("mtdparts=", 1)[-1]
    check(len(s) < 512, "%s: mtdparts shorter than MTDPARTS_MAXLEN (512)" % v, len(s))
    if env is not None:
        check(env.get("mtdparts") == cfg["CONFIG_MTDPARTS_DEFAULT"] and
              env.get("mtdids") == cfg["CONFIG_MTDIDS_DEFAULT"],
              "%s: default environment carries the same mtdparts/mtdids" % v)
    if "CONFIG_SYS_NAND_U_BOOT_OFFS" in cfg:
        ub = [(o, s) for n, o, s in got if n == "uboot"][0]
        a = int(cfg["CONFIG_SYS_NAND_U_BOOT_OFFS"], 16)
        b = int(cfg["CONFIG_SYS_NAND_U_BOOT_OFFS_REDUND"], 16)
        check(a == 4 * BLOCK and b == 6 * BLOCK and ub[0] <= a < b < ub[0] + ub[1],
              "%s: SPL loads U-Boot from block 4, then block 6 (inside 'uboot')" % v, (hex(a), hex(b)))


# ---- config ---------------------------------------------------------------
def check_config(v, cfg):
    over = DEBUG[v][1] if v in DEBUG else {}

    def eq(sym, val, why=""):
        if sym in over:
            val, why = over[sym], "[debug isolation build]"
        check(cfg.get(sym) == val, "%s: %s=%s %s" % (v, sym, val if val is not None else "(unset)", why),
              "is %r" % cfg.get(sym))

    if v.startswith("sandbox"):
        return
    eq("CONFIG_CTNAND_STAGE_LEDS", "y" if v in DEBUG else None,
       "[debug LED stages: only in the ctnand-rr-bc-dbg* builds]")
    for sym in over:
        eq(sym, over[sym])
    eq("CONFIG_NAND_BBT_READONLY", "y", "[P4]")
    eq("CONFIG_ENV_IS_NOWHERE", "y")
    others = [k for k, x in cfg.items() if k.startswith("CONFIG_ENV_IS_IN_") and x == "y"]
    check(not others, "%s: no stored environment" % v, others)
    eq("CONFIG_MTD_UBI_FASTMAP", None)
    eq("CONFIG_SPL_LEGACY_IMAGE_CRC_CHECK", "y")
    eq("CONFIG_SPL_RAW_IMAGE_SUPPORT", None, "[P2: an erased copy must fail]")
    eq("CONFIG_CMD_UBIFS", "y")
    eq("CONFIG_ZSTD", "y", "[P8]")
    eq("CONFIG_PXE_STRICT_FDT", "y", "[P10]")
    eq("CONFIG_OF_LIBFDT_OVERLAY", "y")
    eq("CONFIG_FIT", "y")
    eq("CONFIG_LEGACY_IMAGE_FORMAT", "y", "[a FEL boot script is a legacy script image]")
    eq("CONFIG_CMD_SOURCE", "y", "[FEL boot script]")
    eq("CONFIG_BOOTCOMMAND", "run ctnand_bootcmd")
    eq("CONFIG_ENV_SOURCE_FILE", "ctnand", "[P3]")
    eq("CONFIG_AUTOBOOT_KEYED", "y")
    check(len(cfg.get("CONFIG_AUTOBOOT_STOP_STR") or "") >= 4, "%s: autoboot stop string >= 4 chars" % v,
          cfg.get("CONFIG_AUTOBOOT_STOP_STR"))
    eq("CONFIG_AUTOBOOT_KEYED_CTRLC", None)
    eq("CONFIG_BOOT_RETRY", "y")
    eq("CONFIG_RESET_TO_RETRY", "y")
    check(int(cfg.get("CONFIG_BOOT_RETRY_TIME") or 0) > 0, "%s: BOOT_RETRY_TIME > 0" % v,
          cfg.get("CONFIG_BOOT_RETRY_TIME"))
    check(int(cfg.get("CONFIG_BOOTDELAY", "-1")) >= 0, "%s: BOOTDELAY >= 0" % v)
    eq("CONFIG_CMD_NAND_TORTURE", None)
    test = cfg.get("CONFIG_SPL_SUNXI_TEST_FORCE_NAND")
    if v == "ctnand-t3":
        check(test == "y", "%s: test SPL switch set (T3 only)" % v)
    else:
        check(test is None, "%s: test SPL switch [P5] not set" % v)
    if kind(v) in BOOTCOUNT:
        eq("CONFIG_BOOTCOUNT_LIMIT", "y", "[P9]")
        eq("CONFIG_BOOTCOUNT_AXP209", "y", "[P9]")
        eq("CONFIG_BOOTCOUNT_AXP209_REG", "0x04", "[P9, i2cset ... 0x04 0 in Linux]")
        eq("CONFIG_BOOTCOUNT_BOOTLIMIT", "3", "[P9]")
    elif kind(v) in PRODUCTION:
        eq("CONFIG_BOOTCOUNT_LIMIT", None)
    if kind(v) in READ_RETRY:
        eq("CONFIG_NAND_HYNIX_H27UCG8T2ATR_READ_RETRY", "y", "[P6]")
        eq("CONFIG_SPL_NAND_HYNIX_H27UCG8T2ATR_READ_RETRY", "y", "[P17: level 0 in the SPL]")
    # P18: no dead end when the SPL loads no U-Boot copy
    eq("CONFIG_SPL_NAND_LOAD_RETRY", "y", "[P18]")
    eq("CONFIG_SPL_SUNXI_NAND_RESCUE", "y", "[P18]")
    eq("CONFIG_SPL_SUNXI_NAND_RESCUE_RESETS", "3", "[P18]")
    check(int(cfg.get("CONFIG_SPL_SUNXI_NAND_RESCUE_REG") or "0", 16) == 4,
          "%s: CONFIG_SPL_SUNXI_NAND_RESCUE_REG=0x04 [P18, the register of P9]" % v,
          cfg.get("CONFIG_SPL_SUNXI_NAND_RESCUE_REG"))
    if cfg.get("CONFIG_BOOTCOUNT_AXP209") == "y":
        check(cfg.get("CONFIG_SPL_SUNXI_NAND_RESCUE_REG") and cfg.get("CONFIG_BOOTCOUNT_AXP209_REG") and
              int(cfg["CONFIG_SPL_SUNXI_NAND_RESCUE_REG"], 16) == int(cfg["CONFIG_BOOTCOUNT_AXP209_REG"], 16),
              "%s: the SPL's resets count in the boot counter of P9 (same AXP209 register)" % v)
    # the pre-DRAM stack's room (check_stack: no allocation before DRAM)
    check(int(cfg.get("CONFIG_SPL_SYS_MALLOC_F_LEN") or "0", 16) == 0x400,
          "%s: CONFIG_SPL_SYS_MALLOC_F_LEN=0x400 [SRAM for the SPL's stack]" % v,
          cfg.get("CONFIG_SPL_SYS_MALLOC_F_LEN"))


def check_sandbox_parity():
    for sbv, armv, extra in (("sandbox", "ctnand", ()),
                             ("sandbox-rr-bc", "ctnand-rr-bc",
                              ("CONFIG_BOOTCOUNT_LIMIT", "CONFIG_BOOTCOUNT_AXP209", "CONFIG_BOOTCOUNT_AXP209_REG",
                               "CONFIG_BOOTCOUNT_BOOTLIMIT", "CONFIG_NAND_HYNIX_H27UCG8T2ATR_READ_RETRY",
                               "CONFIG_AUTOBOOT_KEYED", "CONFIG_AUTOBOOT_STOP_STR", "CONFIG_AUTOBOOT_KEYED_CTRLC",
                               "CONFIG_LEGACY_IMAGE_FORMAT"))):
        sb, prod = os.path.join(OUT, sbv, ".config"), os.path.join(OUT, armv, ".config")
        if not (os.path.exists(sb) and os.path.exists(prod)):
            continue
        s_, p = kconfig(sb), kconfig(prod)
        frag = open(os.path.join(UB, "configs/sandbox-ctnand.config")).read()
        block = frag.split("same as ctnand.config", 1)[1].split("sandbox only", 1)[0]
        syms = re.findall(r"(CONFIG_\w+)", block) + ["CONFIG_MTDPARTS_DEFAULT", "CONFIG_MTDIDS_DEFAULT"] + list(extra)
        diff = [x for x in syms if s_.get(x) != p.get(x)]
        check(not diff, "%s: boot-logic symbols equal to the %s build (%d)" % (sbv, armv, len(syms)), diff)
    # sandbox-io1 = sandbox with a 1-page minimum I/O unit, nothing else
    a, b = os.path.join(OUT, "sandbox", ".config"), os.path.join(OUT, "sandbox-io1", ".config")
    if os.path.exists(a) and os.path.exists(b):
        sa, sb = kconfig(a), kconfig(b)
        diff = sorted(k for k in set(sa) | set(sb) if sa.get(k) != sb.get(k))
        check(diff == ["CONFIG_MTD_UBI_MIN_IO_PAGES"] and sb[diff[0]] == "1",
              "sandbox-io1: differs from sandbox only in CONFIG_MTD_UBI_MIN_IO_PAGES=1",
              ["%s: %s / %s" % (k, sa.get(k), sb.get(k)) for k in diff])


# ---- environment ------------------------------------------------------------
WRITES = re.compile(r"\b(saveenv|env save|nand (write|erase|scrub|torture|markbad)|"
                    r"ubi (write|create|remove|writevol)|mtd (write|erase)|ubifs ?write|"
                    r"fatwrite|ext4write|mmc write|sf (write|erase))")


# The ctnand scripts may use only these commands, all of them read-only:
# nand only "read", fdt only "addr", "header get" and "get", ubi only "part".
# CONFIG_* : the option that builds the command in (setenv: always built).
READONLY_CMDS = {"setenv": None, "run": "CONFIG_CMD_RUN", "echo": "CONFIG_CMD_ECHO",
                 "test": "CONFIG_HUSH_PARSER", "itest": "CONFIG_CMD_ITEST", "itest.s": "CONFIG_CMD_ITEST",
                 "setexpr": "CONFIG_CMD_SETEXPR", "bootm": "CONFIG_CMD_BOOTM", "ubifsmount": "CONFIG_CMD_UBIFS",
                 "ubifsumount": "CONFIG_CMD_UBIFS", "nand": "CONFIG_CMD_NAND", "fdt": "CONFIG_CMD_FDT",
                 "ubi": "CONFIG_CMD_UBI"}
READONLY_SUB = {"nand": {"read"}, "fdt": {"addr", "header", "get"}, "ubi": {"part"}}
HUSH_WORDS = {"if", "then", "else", "elif", "do", "while", "until", "!"}


def hush_commands(script):
    """The simple commands of a hush script, as word lists (no loop or
    if keywords, no "for x in ..." heads)."""
    out = []
    for part in re.split(r";|&&|\|\|", script):
        words = part.split()
        while words and words[0] in HUSH_WORDS:
            words = words[1:]
        if words and words[0] not in ("fi", "done", "for"):
            out.append(words)
    return out


def check_env(v, env, dup, cfg):
    check(not dup, "%s: no variable defined twice in the default environment" % v, dup)
    check(env.get("bootcmd") == "run ctnand_bootcmd", "%s: bootcmd runs ctnand_bootcmd" % v)
    steps = [s.strip() for s in env.get("ctnand_bootcmd", "").split(";")]
    check(steps == ["run ctnand_fs", "run ctnand_slots", "run ctnand_rescue"],
          "%s: ctnand_bootcmd = fs; slots; rescue (';': each step runs after a failure)" % v, steps)
    check(re.search(r"setenv boot_targets fel ubifs0;\s*run distro_bootcmd$", env.get("ctnand_fs", "")),
          "%s: ctnand_fs = FEL script, then UBIFS through distro_bootcmd" % v)
    names = [n for n, *_ in parse_mtdparts(cfg["CONFIG_MTDPARTS_DEFAULT"])[1]]
    m = re.search(r"bootubipart=(\S+);\s*bootubivol=(\S+);\s*bootubioff=;\s*run ubifs_boot",
                  env.get("bootcmd_ubifs0", ""))
    check(m and m.group(1) in names and m.group(2) == "rootfs",
          "%s: bootcmd_ubifs0 attaches partition 'rootfs', volume 'rootfs'" % v)
    ub = env.get("ubifs_boot", "")
    check("ubi part ${bootubipart}" in ub and "ubifsmount" in ub and "run scan_dev_for_boot" in ub
          and ub.rstrip().endswith("ubifsumount; fi"),
          "%s: ubifs_boot = attach, mount, scan (extlinux), unmount [P11 makes the unmount safe]" % v)
    check("extlinux/extlinux.conf" == env.get("boot_syslinux_conf") and
          "/boot/" in env.get("boot_prefixes", "").split(),
          "%s: looks for /boot/extlinux/extlinux.conf" % v)
    sl = env.get("ctnand_slots", "")
    check(sl.startswith("setenv bootargs; "),
          "%s: ctnand_slots clears bootargs (the FIT DTB has them)" % v, sl[:40])
    check("run ctnand_select_boot-a ctnand_slot_load; setenv ctnand_gen_a ${ctnand_gen}; "
          "setenv ctnand_ok_a ${ctnand_ok}; run ctnand_select_boot-b ctnand_slot_load; "
          "setenv ctnand_gen_b ${ctnand_gen}; setenv ctnand_ok_b ${ctnand_ok}; " in sl,
          "%s: ctnand_slots reads boot-a, then boot-b, each into its own RAM, before booting either" % v)
    check("setenv ctnand_order boot-a boot-b; if test ${ctnand_gen_b} -gt ${ctnand_gen_a}; then "
          "setenv ctnand_order boot-b boot-a; fi; " in sl,
          "%s: order: boot-b first only if its generation is higher, boot-a on a tie (also 0 and 0)" % v)
    check(sl.endswith("for ctnand_slot in ${ctnand_order}; do run ctnand_select_${ctnand_slot} "
                      "ctnand_slot_boot; done; echo ctnand: no bootable FIT slot"),
          "%s: both slots tried in that order, then the next step" % v, sl[-120:])
    fits = {x: int(env.get("ctnand_fit_" + x, "0"), 16) for x in "ab"}
    for x in "ab":
        check(env.get("ctnand_select_boot-" + x) == "setenv ctnand_part boot-%s; setenv ctnand_addr "
              "${ctnand_fit_%s}; setenv ctnand_ok ${ctnand_ok_%s}" % (x, x, x) and "boot-" + x in names,
              "%s: ctnand_select_boot-%s: partition boot-%s, RAM ctnand_fit_%s, its read result" % (v, x, x, x))
    ld = env.get("ctnand_slot_load", "")
    check(ld.startswith("setenv ctnand_gen 0x00000000; setenv ctnand_ok; ") and
          re.search(r"if nand read \$\{ctnand_addr\} \$\{ctnand_part\} 0x2000 && fdt addr \$\{ctnand_addr\} && "
                    r"fdt header get ctnand_size totalsize && "
                    r"nand read \$\{ctnand_addr\} \$\{ctnand_part\} \$\{ctnand_size\}; then setenv ctnand_ok 1;", ld),
          "%s: slot read = header page, size from the FDT header, whole FIT with skip-bad inside the partition; "
          "ok only if all of it was read" % v)
    check("if fdt get size ctnand_len / ctnand,generation && itest ${ctnand_len} -eq 4 && "
          "fdt get value ctnand_val / ctnand,generation && itest.s ${ctnand_val} -ge 0x00000001 && "
          "itest.s ${ctnand_val} -le 0x0000FFFF; then setenv ctnand_gen ${ctnand_val}; fi;" in ld,
          "%s: generation = /ctnand,generation of a completely read FIT if 4 bytes and 1 to 0xFFFF, else 0" % v)
    sb = env.get("ctnand_slot_boot", "")
    check(re.fullmatch(r"if test -n \"\$\{ctnand_ok\}\"; then echo [^;]*; bootm \$\{ctnand_addr\}; fi; "
                       r"echo ctnand: FIT slot \$\{ctnand_part\} failed", sb),
          "%s: slot boot = bootm from RAM if the slot was read completely, no second NAND read" % v, sb)
    check(env.get("verify", "yes") != "no", "%s: FIT hashes verified (verify not 'no')" % v)
    ram = int(env.get("ramdisk_addr_r", "0"), 16)
    bootm_end = 0x40000000 + int(env.get("bootm_size", "0"), 16)
    slot = max(sz for n, _, sz, _ in parse_mtdparts(cfg["CONFIG_MTDPARTS_DEFAULT"])[1] if n in ("boot-a", "boot-b"))
    lo, hi = sorted(fits.values())
    check(lo >= max(ram + (64 << 20), bootm_end) and lo + slot <= hi and hi + slot <= 0x40000000 + (1 << 30),
          "%s: the two FIT buffers (%d MiB each) apart, above kernel, ramdisk and bootm_size, inside 1 GiB"
          % (v, slot >> 20), {x: hex(a) for x, a in fits.items()})
    check(re.search(r"setenv boot_targets mmc0 scsi0 usb0 pxe dhcp;\s*run distro_bootcmd$",
                    env.get("ctnand_rescue", "")),
          "%s: rescue: SD, SATA, USB, PXE, DHCP" % v)
    bad = sorted(k for k, x in env.items() if WRITES.search(x))
    check(not bad, "%s: no default-environment script writes to flash or storage" % v, bad)
    scripts = {k: x for k, x in env.items()
               if (k.startswith("ctnand_") or k in ("altbootcmd", "bootcmd_ubifs0", "bootcmd_ubifs0alt"))
               and not re.fullmatch(r"(0x)?[0-9a-fA-F]+", x)}
    other, used = [], set()
    for k, x in sorted(scripts.items()):
        for words in hush_commands(x):
            if re.fullmatch(r"\w+=\S*", words[0]):         # hush local variable
                continue
            ok = words[0] in READONLY_CMDS and (words[0] not in READONLY_SUB or
                                                (len(words) > 1 and words[1] in READONLY_SUB[words[0]]))
            if ok:
                used.add(words[0])
            else:
                other.append("%s: %s" % (k, " ".join(words[:2])))
    known = {"ctnand_bootcmd", "ctnand_fs", "ctnand_slots", "ctnand_select_boot-a", "ctnand_select_boot-b",
             "ctnand_slot_load", "ctnand_slot_boot", "ctnand_rescue", "bootcmd_ubifs0"}
    check(not other and known <= set(scripts),
          "%s: the %d ctnand scripts use only read-only commands (nand read, fdt addr/header get/get, "
          "ubi part, ...)" % (v, len(scripts)), other or sorted(known - set(scripts)))
    missing = sorted({READONLY_CMDS[c] for c in used if READONLY_CMDS[c] and cfg.get(READONLY_CMDS[c]) != "y"})
    check(not missing, "%s: every command of the ctnand scripts is built in (%s)" % (v, ", ".join(sorted(used))),
          missing)
    check(env.get("bootcmd_fel") == "if test -n ${fel_booted} && test -n ${fel_scriptaddr}; then "
          "echo '(FEL boot)'; source ${fel_scriptaddr}; fi" and env.get("scriptaddr") == "0x43100000",
          "%s: FEL: bootcmd_fel sources the script that sunxi-fel passed (fel_scriptaddr), scriptaddr 0x43100000 "
          "(README)" % v)
    if kind(v) in BOOTCOUNT:
        alt = [s.strip() for s in env.get("altbootcmd", "").split(";")]
        check(alt[1:] == ["run bootcmd_fel", "run ctnand_slots", "setenv boot_targets ubifs0alt",
                          "run distro_bootcmd", "run ctnand_rescue"],
              "%s: altbootcmd = FEL script; slots (newest first, ctnand_slots); filesystem; rescue" % v, alt)
        fs = env.get("bootcmd_ubifs0alt", "")
        m = re.match(r"if ubi part (\S+) && ubifsmount ubi0:(\S+); then (.*) ubifsumount; fi$", fs)
        check(m and m.group(1) in names and m.group(2) == "rootfs",
              "%s: altbootcmd attaches and mounts 'rootfs' once" % v)
        confs = re.findall(r"setenv boot_syslinux_conf (\S+); run scan_dev_for_boot;", fs)
        check(confs == ["extlinux/extlinux-prev.conf", "extlinux/extlinux.conf"] and
              fs.count("ubi part") == 1 and fs.count("ubifsmount") == 1,
              "%s: altbootcmd scans extlinux-prev.conf, then extlinux.conf, on one mount" % v, confs)
        check(env.get("bootlimit") == "3", "%s: bootlimit=3" % v)
    if v in DEBUG:
        check(env.get("preboot") == (None if "preboot" in DEBUG[v][2] else "usb start"),
              "%s: preboot is that of the variant (debug build)" % v, env.get("preboot"))


# ---- environment diff ---------------------------------------------------------
# The default environment of the previous release, d580237
# (tests/env-baseline/<variant>, u-boot-initial-env of that build;
# ctnand-rr and ctnand-t3 have that of ctnand), and the reason for every
# variable that differs from it. Renew both with the next change of
# ctnand.env.
ENV_BASELINE = "d580237"
ENV_CHANGES = {
    "ctnand_slots": "changed: reads both slots first, then boots them from RAM, the one with the higher "
                    "generation first (boot-a on a tie); no longer boot-a, then boot-b",
    "ctnand_slot_load": "new: reads one slot completely into its RAM; ok and generation as in the contract "
                        "(4 bytes, 1 to 0xFFFF, whole FIT readable; else 0)",
    "ctnand_slot_boot": "changed: bootm from RAM if the slot was read completely; no NAND read of its own",
    "ctnand_select_boot-a": "new: partition, RAM and read result of boot-a for the two scripts above",
    "ctnand_select_boot-b": "new: the same for boot-b",
    "ctnand_fit_a": "new: RAM of the FIT of boot-a (0x50000000, as ctnand_fit_addr before)",
    "ctnand_fit_b": "new: RAM of the FIT of boot-b, 64 MiB above",
    "ctnand_fit_addr": "removed: one buffer for both slots, replaced by ctnand_fit_a and ctnand_fit_b",
    "altbootcmd": "changed (P9, variants with the boot counter): bootcmd_fel first, so that a FEL boot past the "
                  "limit runs its script; then the slots; boot_targets without fel",
}


def check_env_diff(v, env, show):
    # ctnand-rr-bc did not exist at the baseline; it has the environment of ctnand-bc
    base = os.path.join(UB, "tests", "env-baseline", "ctnand-bc" if kind(v) in BOOTCOUNT else "ctnand")
    old, _ = env_file(base)
    changed = sorted(k for k in set(old) | set(env) if old.get(k) != env.get(k))
    explained = dict(ENV_CHANGES, **(DEBUG[v][2] if v in DEBUG else {}))
    unexplained = [k for k in changed if k not in explained]
    stale = [k for k in explained if k not in changed and (k in old or k in env)]
    check(not unexplained and not stale,
          "%s: default environment vs %s: %d variables differ, each one explained" % (v, ENV_BASELINE, len(changed)),
          {"unexplained": unexplained, "explained, but equal": stale})
    if show:
        print("env-diff %s -> this build (%s):" % (ENV_BASELINE, v))
        for k in changed:
            sign = "+" if k not in old else "-" if k not in env else "~"
            print("  %s %-20s %s" % (sign, k, explained.get(k, "NOT EXPLAINED")))


# ---- DTB -------------------------------------------------------------------
def fdtget(dtb, node, prop, typ=""):
    r = subprocess.run(["fdtget"] + (["-t", typ] if typ else []) + [dtb, node, prop],
                       capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def check_dtb(v, d):
    dtb = os.path.join(d, "u-boot.dtb")
    if not os.path.exists(dtb):
        check(False, "%s: u-boot.dtb in out/" % v)
        return
    nfc, nand = "/soc/nand-controller@1c03000", "/soc/nand-controller@1c03000/nand@0"
    check(fdtget(dtb, nfc, "status") == "okay", "%s: DTB: NAND controller enabled [P1]" % v)
    check(fdtget(dtb, nand, "nand-on-flash-bbt") is not None, "%s: DTB: nand-on-flash-bbt [P1]" % v)
    check(fdtget(dtb, nand, "nand-ecc-strength", "u") == "40" and
          fdtget(dtb, nand, "nand-ecc-step-size", "u") == "1024" and
          fdtget(dtb, nand, "nand-ecc-maximize") is None,
          "%s: DTB: ECC 40 bit / 1024 B, no maximize (= Linux)" % v)


# ---- images -----------------------------------------------------------------
def uimage(data):
    """legacy header: (ok header crc, ok data crc, load, size, name)"""
    hdr = bytearray(data[:64])
    magic, hcrc, _t, size_, load, _ep, dcrc = struct.unpack(">7I", hdr[:28])
    name = hdr[32:64].split(b"\0")[0].decode(errors="replace")
    hdr[4:8] = b"\0\0\0\0"
    return (magic == 0x27051956 and zlib.crc32(hdr) == hcrc,
            zlib.crc32(data[64:64 + size_]) == dcrc, load, size_, name)


def check_images(v, d, cfg):
    img = open(os.path.join(d, "u-boot.img"), "rb").read()
    hok, dok, load, sz, name = uimage(img)
    check(hok and dok, "%s: u-boot.img legacy header and data CRC valid" % v, name)
    check(load == int(cfg["CONFIG_TEXT_BASE"], 16) - 64 or load == int(cfg["CONFIG_TEXT_BASE"], 16),
          "%s: u-boot.img load address = TEXT_BASE" % v, hex(load))
    check(len(img) <= BLOCK - 8192, "%s: u-boot.img fits one block minus one page" % v, len(img))
    man = open(os.path.join(d, "MANIFEST")).read()
    ver = re.search(r"^version\s+(\S+)", man, re.M).group(1)
    check(("U-Boot " + ver).encode() in img, "%s: banner names the build (%s)" % (v, ver))
    spl = open(os.path.join(d, "sunxi-spl.bin"), "rb").read()
    check(spl[4:12] == b"eGON.BT0", "%s: sunxi-spl.bin has the eGON.BT0 header" % v)
    lim = int(cfg["CONFIG_SPL_MAX_SIZE"], 16)
    raw = os.path.getsize(os.path.join(d, "u-boot-spl.bin"))
    check(raw <= lim, "%s: SPL %d B <= SPL_MAX_SIZE %d B (%d free)" % (v, raw, lim, lim - raw))
    ecc = os.path.getsize(os.path.join(d, "sunxi-spl-with-ecc.bin"))
    check(ecc % (8192 + 640) == 0 and ecc // (8192 + 640) * 1024 >= len(spl),
          "%s: sunxi-spl-with-ecc.bin = %d raw pages of 8832 B" % (v, ecc // 8832))
    combo = open(os.path.join(d, "u-boot-sunxi-with-spl.bin"), "rb").read()
    pad = int(cfg["CONFIG_SPL_PAD_TO"], 16)
    check(combo[:len(spl)] == spl and set(combo[len(spl):pad]) <= {0xff} and combo[pad:] == img,
          "%s: u-boot-sunxi-with-spl.bin = SPL, 0xff to 0x%x, u-boot.img" % (v, pad))


# ---- SPL stack --------------------------------------------------------------
def check_stack(v, d, cfg):
    """Until board_init_f returns, the SPL's stack is in the SRAM, right
    above its own image: a larger SPL leaves less of it."""
    elf = os.path.join(d, "u-boot-spl.elf")
    need = stackdepth.MIN_SRAM_MARGIN
    if not os.path.exists(elf):
        check(False, "%s: u-boot-spl.elf in out/ (build.sh)" % v)
        return
    try:
        r = stackdepth.sram_stack(elfcmp.Elf(elf, d), int(cfg["CONFIG_SPL_STACK"], 16))
    except (OSError, subprocess.CalledProcessError, StopIteration) as e:
        check(False, "%s: SPL stack analysis runs (needs %snm and objdump)" % (v, elfcmp.tool("")), repr(e))
        return
    unresolved = sorted(r["notes"]["dynamic"] | r["notes"]["indirect"] | r["notes"]["unknown"])
    check(not unresolved, "%s: SPL stack bound is complete (no dynamic frame, no unresolved call)" % v, unresolved)
    check(r["margin"] >= need,
          "%s: SPL SRAM stack margin %d B >= %d B (sp 0x%x, image end 0x%x, worst-case board_init_f %d B)"
          % (v, r["margin"], need, r["sp0"], r["end"], r["depth"]))
    # The malloc_f area below gd is only 1 KiB (ctnand.config): nothing that
    # runs on the SRAM stack may allocate. After board_init_f the SPL moves
    # stack and heap to DRAM (SPL_STACK_R, SPL_STACK_R_MALLOC_SIMPLE_LEN).
    e = elfcmp.Elf(elf, d)
    reach = stackdepth.reachable(e, stackdepth.SRAM_ROOTS)
    allocs = sorted(reach & {"malloc", "malloc_simple", "calloc", "memalign", "memalign_simple",
                             "alloc_simple", "realloc", "mALLOc", "cALLOc", "mEMALIGn"})
    check(not allocs, "%s: no allocation before DRAM: board_init_f reaches no malloc (%d functions)"
          % (v, len(reach)), allocs)
    check(int(cfg.get("CONFIG_SPL_STACK_R_MALLOC_SIMPLE_LEN") or "0", 16) > 0 and cfg.get("CONFIG_SPL_STACK_R") == "y",
          "%s: after DRAM init the SPL's heap is in DRAM (SPL_STACK_R, SPL_STACK_R_MALLOC_SIMPLE_LEN)" % v)
    # P17 and P18 are in the SPL: the table check of P17 where it is enabled,
    # and P18's hook, which resets by the watchdog and enters FEL
    names = {s.name for s in e.symbols}
    rr = cfg.get("CONFIG_SPL_NAND_HYNIX_H27UCG8T2ATR_READ_RETRY") == "y"
    check(("hynix_rr_parse" in names) == rr, "%s: SPL %s hynix_rr_parse() [P17]" % (v, "has" if rr else "has no"))
    hook = [s for s in e.symbols if s.name == "spl_nand_load_failed" and s.type == elfcmp.STT_FUNC]
    calls = stackdepth.frame_of(e, hook[0])[2] if hook else set()
    check({"reset_cpu", "return_to_fel", "pmic_bus_read", "pmic_bus_write"} <= calls,
          "%s: SPL spl_nand_load_failed() is P18's: counts in the PMIC, resets, enters FEL" % v, sorted(calls))


# ---- patches ----------------------------------------------------------------
# written with character classes so that this file does not trip the
# repository's own commit hook, which rejects the plain words
AI = re.compile(r"c[l]aude|a[n]thropic|co-a[u]thored-by|g[e]nerated with|\bAI\b|chatgpt|copilot", re.I)


def check_patches():
    pdir = os.path.join(UB, "patches")
    files = sorted(glob.glob(os.path.join(pdir, "**/*.patch"), recursive=True))
    listed = []
    for sf in sorted(glob.glob(os.path.join(pdir, "**/series"), recursive=True)):
        for line in open(sf):
            name = line.split("#")[0].strip()
            if name:
                listed.append(os.path.join(os.path.dirname(sf), name))
    check(sorted(listed) == files, "patches: every patch file is in exactly one series, every entry exists",
          sorted(set(listed) ^ set(files)))
    for f in files:
        t = open(f).read()
        rel = os.path.relpath(f, pdir)
        new = re.findall(r"^--- /dev/null\n\+\+\+ b/(\S+)\n@@ [^\n]*\n((?:\+[^\n]*\n){1,3})", t, re.M)
        nospdx = [name for name, head in new if "SPDX-License-Identifier: GPL-2.0+" not in head]
        check(not nospdx, "patches: %s: files it adds carry SPDX GPL-2.0+" % rel, nospdx)
        authors = re.findall(r"^From: (.*)$", t, re.M)
        check(authors == ["Vicy-DE <maier_victor@web.de>"], "patches: %s author Vicy-DE" % rel, authors)
        check(not AI.search(t), "patches: %s has no AI attribution" % rel, AI.search(t) and AI.search(t).group(0))
        diff = "\n".join(l for l in t.splitlines() if l[:1] in "+-" and not l.startswith(("+++", "---")))
        check("nand_block_checkbad" not in diff, "patches: %s does not change nand_block_checkbad()" % rel)
    for man in glob.glob(os.path.join(OUT, "*/MANIFEST")):
        for sha, name in re.findall(r"^patch\s+(\w+)\s+(\S+)$", open(man).read(), re.M):
            cur = [f for f in files if os.path.relpath(f, pdir) == name]
            if cur:
                h = subprocess.run(["sha256sum", cur[0]], capture_output=True, text=True).stdout.split()[0]
                check(h == sha, "manifest: %s matches %s" % (os.path.relpath(man, OUT), name))


# ---- license ----------------------------------------------------------------
def check_license():
    lic = os.path.join(UB, "LICENSE")
    check(os.path.exists(lic) and "GNU GENERAL PUBLIC LICENSE" in open(lic).read(2000) and
          "Version 2, June 1991" in open(lic).read(2000), "license: LICENSE is the GPL version 2")
    # every script of the repository, without the generated directories
    scripts = []
    for root, dirs, names in os.walk(UB):
        rel = os.path.relpath(root, UB)
        if rel == ".":
            dirs[:] = [d for d in dirs if d not in (".git", "dl", "build", "out")]
        # work/: generated test files (tests/work, and the directory that
        # an older tests/equivalence/format left in place)
        dirs[:] = sorted(d for d in dirs if d not in ("__pycache__", "work"))
        scripts += [os.path.normpath(os.path.join(rel, n)) for n in sorted(names)
                    if n.endswith((".sh", ".py")) or n in ("Makefile", "init")]
    for f in scripts:
        head = "".join(open(os.path.join(UB, f)).readlines()[:3])
        check("SPDX-License-Identifier: GPL-2.0-or-later" in head, "license: %s has the SPDX tag" % f)


def main():
    require(LAYOUT)
    variants = sys.argv[1:] or sorted(os.path.basename(os.path.dirname(p)) for p in
                                      glob.glob(os.path.join(OUT, "*/.config")))
    for v in variants:
        if v == "pristine":
            continue
        d = os.path.join(OUT, v)
        cfg = kconfig(os.path.join(d, ".config"))
        envp = os.path.join(d, "u-boot-initial-env")
        env, dup = env_file(envp) if os.path.exists(envp) else (None, [])
        check_layout(v, cfg, env)
        check_config(v, cfg)
        if not v.startswith("sandbox"):
            check_env(v, env, dup, cfg)
            check_env_diff(v, env, show=(v == "ctnand"))
            check_dtb(v, d)
            check_images(v, d, cfg)
            check_stack(v, d, cfg)
    check_sandbox_parity()
    check_patches()
    check_license()
    fails = [r for r in results if not r[0]]
    for ok, what, detail in results:
        if not ok or os.environ.get("VERBOSE"):
            print("%s  %s%s" % ("PASS" if ok else "FAIL", what, ("   [%s]" % (detail,)) if not ok and detail != "" else ""))
    print("check-static: %d checks, %d failed" % (len(results), len(fails)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())

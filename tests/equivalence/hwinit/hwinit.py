#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Hardware-initialisation equivalence of the ctnand U-Boot with the U-Boot
that booted the Cubietruck boards (proven: the ct4 build of U-Boot 2023.01).

Compares configuration, control device tree and machine code; writes
REPORT.md and detail files into --report. Run through run.sh, which also
explains the two forms of the proven side (archive of the binaries that
ran, or the rebuild from proven/).
"""

import argparse
import hashlib
import os
import re
import struct
import subprocess
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import elfcmp      # noqa: E402
import expected    # noqa: E402
import stackdepth  # noqa: E402

PASS, EXP, UNEXP, FAIL, INFO, SKIP = (
    'PASS', 'EXPECTED-DIFF', 'UNEXPECTED-DIFF', 'FAIL', 'INFO', 'SKIP')
RANK = {PASS: 0, INFO: 0, SKIP: 0, EXP: 1, UNEXP: 2, FAIL: 3}
OK_CODE = ('IDENTICAL', 'RELOC')


def sha(path):
    with open(path, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()


def rd(path):
    with open(path, 'rb') as f:
        return f.read()


class Item:
    def __init__(self, ident, title):
        self.ident, self.title = ident, title
        self.status = PASS
        self.summary = ''
        self.lines = []

    def worse(self, st):
        if RANK[st] > RANK[self.status]:
            self.status = st

    def add(self, line=''):
        self.lines.append(line)


class Report:
    def __init__(self, outdir):
        self.outdir = outdir
        self.items = []
        os.makedirs(outdir, exist_ok=True)

    def item(self, ident, title):
        it = Item(ident, title)
        self.items.append(it)
        return it

    def detail(self, name, text):
        tag = 'SPDX-License-Identifier: GPL-2.0-or-later'
        head = '<!-- %s -->\n' % tag if name.endswith('.md') else '# %s\n' % tag
        with open(os.path.join(self.outdir, name), 'w') as f:
            f.write(head + text.rstrip('\n') + '\n')


# ---- binary formats -----------------------------------------------------------
def egon(b):
    """eGON.BT0 header of a sunxi SPL image: dict of fields + checksum check."""
    length, = struct.unpack_from('<I', b, 0x10)
    stored, = struct.unpack_from('<I', b, 0x0c)
    data = bytearray(b[:length])
    data[0x0c:0x10] = struct.pack('<I', 0x5F0A6C39)
    calc = sum(struct.unpack('<%dI' % (length // 4), bytes(data))) & 0xffffffff
    name_off, = struct.unpack_from('<I', b, 0x20)
    name = b[name_off:b.index(b'\0', name_off)].decode() if 0 < name_off < 0x60 else ''
    return {'magic': b[4:12].decode('latin-1'), 'length': length,
            'checksum_ok': calc == stored, 'spl_sig': b[0x14:0x17].decode('latin-1'),
            'spl_ver': b[0x17], 'dt_name': name, 'header': bytes(b[:0x60])}


IH_OS = {5: 'Linux', 17: 'U-Boot', 23: 'ARM Trusted Firmware'}
IH_TYPE = {2: 'kernel', 5: 'firmware', 6: 'script', 17: 'standalone'}


def uimage(b):
    (magic, hcrc, tstamp, size, load, ep, dcrc, os_, arch, typ,
     comp) = struct.unpack('>IIIIIIIBBBB', b[:32])
    h = bytearray(b[:64])
    h[4:8] = b'\0\0\0\0'
    return {'magic_ok': magic == 0x27051956, 'size': size, 'load': load, 'ep': ep,
            'hcrc_ok': zlib.crc32(bytes(h)) & 0xffffffff == hcrc,
            'dcrc_ok': zlib.crc32(b[64:64 + size]) & 0xffffffff == dcrc,
            'dcrc': dcrc, 'os': IH_OS.get(os_, str(os_)), 'type': IH_TYPE.get(typ, str(typ)),
            'comp': comp, 'arch': arch, 'name': b[32:64].rstrip(b'\0').decode('latin-1'),
            'payload': b[64:64 + size], 'file_size': len(b)}


NODTB_SECTIONS = ['.text', '.secure_text', '.secure_data', '.rodata', '.hash', '.data',
                  '.got', '.got.plt', '__u_boot_list', '.rel.dyn', '.binman_sym_table',
                  '.text_rest', '.dtb.init.rodata', '.efi_runtime', '.efi_runtime_rel']


def objcopy_bin(elf, out, gapfill):
    """U-Boot's u-boot-nodtb.bin / u-boot-spl-nodtb.bin rule (Makefile)."""
    cmd = [elfcmp.tool('objcopy')]
    if gapfill:
        cmd.append('--gap-fill=0xff')
    for s in NODTB_SECTIONS:
        cmd += ['-j', s]
    cmd += ['-O', 'binary', elf, out]
    subprocess.run(cmd, check=True)
    return rd(out)


# ---- .config ---------------------------------------------------------------------
def parse_config(path):
    out = {}
    with open(path) as f:
        for line in f:
            line = line.rstrip('\n')
            m = re.match(r'^CONFIG_([A-Za-z0-9_]+)=(.*)$', line)
            if m:
                out[m.group(1)] = m.group(2)
                continue
            m = re.match(r'^# CONFIG_([A-Za-z0-9_]+) is not set$', line)
            if m:
                out[m.group(1)] = 'n'
    return out


def as_int(v):
    if v is None:
        return None
    try:
        return int(v, 0)
    except ValueError:
        return None


def same_value(a, b):
    if a == b:
        return True
    ia, ib = as_int(a), as_int(b)
    return ia is not None and ia == ib


def matches(want, got):
    if want == '*':
        return got not in (None, 'n')
    if want is None or got is None:
        return want is got
    return same_value(want, got)


HW_CONFIG_RE = re.compile(
    r'^(DRAM|MACPWR|SYS_SDRAM|NR_DRAM|SYS_CLK_FREQ|CPU|ARMV7|SYS_ARCH|SYS_CPU|SYS_SOC|'
    r'SYS_VENDOR|SYS_BOARD|SYS_CONFIG_NAME|MACH_|SUN|ARCH_SUNXI|TIMER|SYS_HZ|COUNTER|AXP|'
    r'PMIC|SPL_POWER|SPL_I2C|SYS_I2C|I2C|R_I2C|DM_PMIC|REGULATOR|DM_REGULATOR|CONS_INDEX|'
    r'BAUDRATE|SYS_NS16550|NS16550|DEBUG_UART|SPL_SERIAL|SERIAL|UART|GPIO|DM_GPIO|SPL_GPIO|'
    r'PINCTRL|SPL_PINCTRL|SATAPWR|USB[0-9]_VBUS|SPL_MAX|SPL_PAD|SPL_TEXT|SPL_BSS|SPL_STACK|'
    r'SPL_SYS_MALLOC|SYS_MALLOC_F|SPL_SIZE_LIMIT|SPL_SEPARATE_BSS|SYS_INIT_RAM|TEXT_BASE|'
    r'SYS_LOAD_ADDR|SPL_NAND|NAND|SYS_NAND|SPL_LEGACY|SPL_RAW_IMAGE|SPL_LOAD_FIT|SPL_CRC32|'
    r'SPL_IMAGE|DEFAULT_DEVICE_TREE|SPL_BOOTROM|SPL_FRAMEWORK|SPL_LIBGENERIC|SPL_LIBCOMMON|'
    r'SPL_DM|SPL_OF|SPL_MMC|SPL_FS|SPL_USB|SYS_THUMB|SPL_SYS_THUMB|SYS_CACHE|SYS_DCACHE|'
    r'SYS_ICACHE|SYS_L2|ARM_ERRATA|NONSEC|ARMV7_PSCI|VIDEO_SUNXI|VIDEO_HDMI|SPL_SYS_DCACHE|'
    r'SYS_ARM_CACHE|SPL_OPTIMIZE|SPL_LDSCRIPT|SPL_BOARD|SPL_FIT|SPL_GZIP|SPL_LZMA|'
    r'SPL_WATCHDOG|WDT|SPL_TINY|SPL_USE_TINY|SPL_PANIC|SPL_SPI|SPI_SUNXI|SPL_ENV|MMC[0-3]_|'
    r'MMC_SUNXI|INITIAL_USB|SUN7I_GMAC|RGMII|GMAC|PHY_ADDR|SPL_SYS_MALLOC_SIMPLE|'
    r'SPL_STRTO|SPL_PRINTF|SPL_SPRINTF|SPL_CLK|CLK|SPL_MTD|SPL_SEPARATE|SPL_SYS_STACK)')

# the options named in the task, shown in REPORT.md
CURATED = [
    'DRAM_CLK', 'DRAM_MBUS_CLK', 'DRAM_ZQ', 'DRAM_ODT_EN', 'DRAM_EMR1', 'DRAM_TPR3',
    'DRAM_DQS_GATING_DELAY', 'DRAM_TIMINGS_DDR3_1066F_1333H', 'DRAM_TIMINGS_DDR3_800E_1066G_1333J',
    'MACPWR', 'SYS_CLK_FREQ', 'TIMER_CLK_FREQ', 'AXP209_POWER', 'AXP_DCDC2_VOLT', 'AXP_DCDC3_VOLT',
    'AXP_ALDO2_VOLT', 'AXP_ALDO3_VOLT', 'AXP_ALDO4_VOLT', 'AXP_DLDO1_VOLT', 'SPL_POWER', 'SYS_I2C_MVTWSI',
    'I2C0_ENABLE', 'CONS_INDEX', 'BAUDRATE', 'SYS_NS16550', 'SYS_NS16550_SERIAL', 'SPL_SERIAL',
    'SATAPWR', 'USB1_VBUS_PIN', 'USB2_VBUS_PIN', 'SPL_TEXT_BASE', 'SPL_MAX_SIZE', 'SPL_PAD_TO',
    'SPL_BSS_START_ADDR', 'SPL_BSS_MAX_SIZE', 'SPL_STACK', 'SPL_STACK_R_ADDR', 'SPL_SYS_MALLOC_F_LEN',
    'SPL_SYS_THUMB_BUILD', 'SPL_OF_CONTROL', 'SPL_IMAGE_TYPE', 'SPL_IMAGE_TYPE_SUNXI_EGON',
    'DEFAULT_DEVICE_TREE', 'SPL_NAND_SUPPORT', 'NAND_SUNXI', 'NAND_SUNXI_SPL_ECC_STRENGTH',
    'NAND_SUNXI_SPL_ECC_SIZE', 'NAND_SUNXI_SPL_USABLE_PAGE_SIZE', 'SYS_NAND_BLOCK_SIZE',
    'SYS_NAND_PAGE_SIZE', 'SYS_NAND_OOBSIZE', 'SYS_NAND_U_BOOT_OFFS', 'SYS_NAND_U_BOOT_OFFS_REDUND',
    'SPL_LEGACY_IMAGE_FORMAT', 'SPL_LEGACY_IMAGE_CRC_CHECK', 'SPL_RAW_IMAGE_SUPPORT', 'TEXT_BASE',
    'SYS_LOAD_ADDR', 'SYS_SDRAM_BASE', 'NR_DRAM_BANKS',
]


def fmt(v):
    return '(absent)' if v is None else ('(not set)' if v == 'n' else v)


def check_config(rep, pcfg, ncfg, label='new'):
    it = rep.item('C1', '.config: every option, proven vs ' + label)
    syms = sorted(set(pcfg) | set(ncfg))
    diffs, rows = [], []
    for s in syms:
        a, b = pcfg.get(s), ncfg.get(s)
        if a is None and b == 'n' or b is None and a == 'n':
            same = False         # visibility change: still listed
        else:
            same = same_value(a, b)
        if same:
            continue
        e = expected.CONFIG.get(s)
        if e and matches(e[0], a) and matches(e[1], b):
            st, why = EXP, '%s [%s] %s' % (e[3], e[2], e[4])
        elif e:
            st, why = UNEXP, 'listed as %s -> %s, found otherwise' % (fmt(e[0]), fmt(e[1]))
        else:
            st, why = UNEXP, 'no expectation for this option'
        diffs.append((s, a, b, st, why))
        it.worse(st)
    hw = [s for s in syms if HW_CONFIG_RE.match(s)]
    hw_diff = [d for d in diffs if HW_CONFIG_RE.match(d[0])]
    unused = [s for s in expected.CONFIG if s not in {d[0] for d in diffs}]
    it.summary = '%d options; %d differ (%d expected, %d unexpected); %d hardware-relevant options, %d of them differ' % (
        len(syms), len(diffs), sum(1 for d in diffs if d[3] == EXP),
        sum(1 for d in diffs if d[3] == UNEXP), len(hw), len(hw_diff))
    it.add('| option | proven | %s | verdict | origin / reason |' % label)
    it.add('|---|---|---|---|---|')
    for s, a, b, st, why in diffs:
        it.add('| `%s` | `%s` | `%s` | %s | %s |' % (s, fmt(a)[:60], fmt(b)[:60], st, why))
    it.add()
    it.add('Hardware-relevant options named in the task (all %d hardware-relevant options: config.txt):' % len(hw))
    it.add()
    it.add('| option | proven | %s | |' % label)
    it.add('|---|---|---|---|')
    for s in CURATED:
        a, b = pcfg.get(s), ncfg.get(s)
        st = 'same' if same_value(a, b) else next((d[3] for d in diffs if d[0] == s), '?')
        it.add('| `%s` | `%s` | `%s` | %s |' % (s, fmt(a), fmt(b), st))
    if unused:
        it.add()
        it.add('Expectations not used by this comparison (other variants): ' + ', '.join(unused))
    det = ['# .config, proven vs %s: every difference' % label, '']
    for s, a, b, st, why in diffs:
        det.append('%-16s CONFIG_%s\n    proven: %s\n    %s: %s\n    %s' % (st, s, fmt(a), label, fmt(b), why))
    det += ['', '# hardware-relevant options (regex HW_CONFIG_RE in hwinit.py): %d' % len(hw), '']
    for s in hw:
        a, b = pcfg.get(s), ncfg.get(s)
        st = 'same' if same_value(a, b) else next((d[3] for d in diffs if d[0] == s), 'DIFF')
        det.append('%-16s %-44s %-24s %s' % (st, s, fmt(a)[:24], fmt(b)[:60]))
    rep.detail('config.txt', '\n'.join(det))
    return it


def parse_defines(path):
    out = {}
    with open(path) as f:
        for line in f:
            m = re.match(r'^#define (CONFIG_[A-Za-z0-9_]+)(?: (.*))?$', line.rstrip('\n'))
            if m:
                out[m.group(1)] = m.group(2) or ''
    return out


def check_defines(rep, ptree, ntree, pcfg, ncfg):
    it = rep.item('C2', 'u-boot.cfg: #defines that are not Kconfig options (board headers)')
    kc = {'CONFIG_' + s for s in set(pcfg) | set(ncfg)}
    det = []
    n_total = 0
    for part in ('spl/u-boot.cfg', 'u-boot.cfg'):
        a, b = parse_defines(os.path.join(ptree, part)), parse_defines(os.path.join(ntree, part))
        names = sorted(n for n in set(a) | set(b) if n not in kc)
        n_total += len(names)
        det.append('# %s: %d non-Kconfig defines' % (part, len(names)))
        for n in names:
            va, vb = a.get(n), b.get(n)
            if va == vb:
                det.append('same             %s %s' % (n, (va or '')[:80]))
                continue
            e = expected.DEFINES.get(n)
            if e:
                st, why = EXP, '%s [%s] %s' % (e[1], e[0], e[2])
            else:
                st, why = UNEXP, 'no expectation'
            it.worse(st)
            det.append('%-16s %s\n    proven: %s\n    new:    %s\n    %s' % (
                st, n, (va or '(absent)')[:100], (vb or '(absent)')[:100], why))
            it.add('- `%s` (%s): %s %s' % (n, part, st, why))
        det.append('')
    it.summary = ('%d header defines in spl/u-boot.cfg + u-boot.cfg, all equal (UART clock and ports, SDRAM base, '
                  'init RAM, baud rates)' % n_total if it.status == PASS else
                  '%d header defines; differences listed below' % n_total)
    rep.detail('defines.txt', '\n'.join(det))
    return it


# ---- device tree ---------------------------------------------------------------------
def fdt_flatten(b):
    (magic, total, off_struct, off_strings, _rsv, _ver, _lcv, _cpu, size_strings,
     size_struct) = struct.unpack('>10I', b[:40])
    if magic != 0xd00dfeed:
        raise ValueError('not an FDT')

    def cstr(o):
        return b[o:b.index(b'\0', o)].decode('latin-1')

    p, path, props, order = off_struct, [], {}, []
    cur = None
    while True:
        tok, = struct.unpack_from('>I', b, p)
        p += 4
        if tok == 1:
            name = cstr(p)
            p = (p + len(name) + 1 + 3) & ~3
            path.append(name)
            cur = '/' + '/'.join(path[1:]) if len(path) > 1 else '/'
            props[cur] = {}
            order.append(cur)
        elif tok == 2:
            path.pop()
            cur = '/' + '/'.join(path[1:]) if len(path) > 1 else '/'
        elif tok == 3:
            ln, nameoff = struct.unpack_from('>II', b, p)
            props[cur][cstr(off_strings + nameoff)] = b[p + 8:p + 8 + ln]
            p = (p + 8 + ln + 3) & ~3
        elif tok == 4:
            continue
        elif tok == 9:
            break
        else:
            raise ValueError('bad FDT token %d' % tok)
    return order, props


def dt_text(v):
    if v is None:
        return None
    if not v:
        return ''
    if v[-1] == 0 and all(32 <= c < 127 or c == 0 for c in v[:-1]) and b'\0\0' not in v and v[0] != 0:
        return ', '.join('"%s"' % s for s in v[:-1].decode().split('\0'))
    if len(v) % 4 == 0:
        return '<%s>' % ' '.join('0x%x' % w for w in struct.unpack('>%dI' % (len(v) // 4), v))
    return '[%s]' % v.hex(' ')


DT_CATS = [('memory', r'^/memory'), ('cpus', r'^/cpus'), ('pinctrl', r'pinctrl@'),
           ('PMIC/regulators', r'pmic@|regulator|axp'), ('clocks', r'^/clocks|clock-controller@|@1c20000$'),
           ('UART', r'serial@'), ('I2C', r'i2c@'), ('NAND', r'nand-controller@'), ('MMC', r'mmc@'),
           ('chosen/aliases', r'^/(chosen|aliases)'), ('other', r'')]


def dt_cat(path):
    return next(c for c, rx in DT_CATS if re.search(rx, path))


def implicit_ecc(tree):
    """ECC that U-Boot proper's sunxi_nand uses for the Hynix H27UCG8T2ATR
    when the DT names none: the nand_ids.c entry, via sunxi_nand_ecc_init()."""
    ids = open(os.path.join(tree, 'drivers/mtd/nand/raw/nand_ids.c')).read()
    drv = open(os.path.join(tree, 'drivers/mtd/nand/raw/sunxi_nand.c')).read()
    m = re.search(r'"H27UCG8T2ATR-BC[^"]*",\s*\{ \.id = \{0xad, 0xde, 0x94, 0xda, 0x74, 0xc4\} \},'
                  r'[^}]*?NAND_ECC_INFO\((\d+), SZ_(\d+)K\)', ids)
    fallback = re.search(r'if \(!ecc->size\) \{\s*ecc->size = nand->ecc_step_ds;\s*'
                         r'ecc->strength = nand->ecc_strength_ds;', drv)
    if m and fallback:
        return int(m.group(1)), int(m.group(2)) * 1024
    return None


def check_dtb(rep, pdtb, ndtb, pcfg, ncfg, work, ptree=None):
    it = rep.item('D1', 'U-Boot control device tree (appended to u-boot-dtb.bin)')
    po, pp = fdt_flatten(rd(pdtb))
    no, np_ = fdt_flatten(rd(ndtb))
    ph_a = {n: p['phandle'] for n, p in pp.items() if 'phandle' in p}
    ph_b = {n: p['phandle'] for n, p in np_.items() if 'phandle' in p}
    if ph_a != ph_b:
        it.worse(UNEXP)
        it.add('- phandle numbering differs: property values that are phandles cannot be compared raw')
    diffs = []
    for node in sorted(set(pp) | set(np_)):
        a, b = pp.get(node), np_.get(node)
        if a is None or b is None:
            diffs.append((node, '(node)', None if a is None else 'present', None if b is None else 'present'))
            continue
        for prop in sorted(set(a) | set(b)):
            if a.get(prop) != b.get(prop):
                diffs.append((node, prop, dt_text(a.get(prop)), dt_text(b.get(prop))))
    rows = []
    for node, prop, va, vb in diffs:
        e = expected.DTB.get((node, prop))
        if e and va == e[0] and vb == e[1]:
            st, why = EXP, '%s: %s' % (e[2], e[3])
        else:
            st, why = UNEXP, 'no expectation'
        it.worse(st)
        rows.append((node, prop, va, vb, st, why))
    cats = {}
    diff_nodes = {r[0] for r in rows}
    for node in set(pp) | set(np_):
        c = dt_cat(node)
        n, d = cats.get(c, (0, 0))
        cats[c] = (n + 1, d + (node in diff_nodes))
    it.summary = '%d / %d nodes; phandles %s; %d property differences' % (
        len(po), len(no), 'equal' if ph_a == ph_b else 'DIFFER', len(rows))
    it.add('| category | nodes | nodes that differ |')
    it.add('|---|---|---|')
    for c, _rx in DT_CATS:
        if c in cats:
            it.add('| %s | %d | %d |' % (c, cats[c][0], cats[c][1]))
    it.add()
    for node, prop, va, vb, st, why in rows:
        it.add('- %s `%s` `%s`: proven %s, new %s — %s' % (
            st, node, prop, '(absent)' if va is None else '`%s`' % va, '(absent)' if vb is None else '`%s`' % vb, why))
    ecc = implicit_ecc(ptree) if ptree else None
    if ecc:
        it.add('- ECC in effect: the proven U-Boot proper had no ECC properties, so sunxi_nand_ecc_init() took the '
               'nand_ids.c entry of the H27UCG8T2ATR-BC (ad de 94 da 74 c4): %d bit per %d B. The new properties '
               'state the same %d/%d, so the ECC setting of U-Boot proper is unchanged; '
               'nand-on-flash-bbt is the functional change (bad-block table, with P4 read-only).' % (
                   ecc[0], ecc[1], ecc[0], ecc[1]))
        if ecc != (40, 1024):
            it.worse(UNEXP)
    spl_dt = pcfg.get('SPL_OF_CONTROL'), ncfg.get('SPL_OF_CONTROL')
    it.add('- The SPL has no device tree (CONFIG_SPL_OF_CONTROL proven %s, new %s): '
           'SPL hardware init depends only on .config and code.' % (fmt(spl_dt[0]), fmt(spl_dt[1])))
    # human-readable diff of the decompiled trees
    pd, nd = os.path.join(work, 'proven.dts'), os.path.join(work, 'new.dts')
    for src, dst in ((pdtb, pd), (ndtb, nd)):
        subprocess.run(['dtc', '-q', '-I', 'dtb', '-O', 'dts', '-s', '-o', dst, src], check=True)
    d = subprocess.run(['diff', '-u', '--label', 'proven (dts/dt.dtb)', '--label', 'new (u-boot.dtb)', pd, nd],
                       capture_output=True, text=True).stdout
    det = ['# control DTB, proven vs new', '', '## per node and property'] + [
        '%-16s %s : %s\n    proven: %s\n    new:    %s\n    %s' % (st, n, p, va, vb, w) for n, p, va, vb, st, w in rows]
    det += ['', '## every node, category', ''] + ['%-16s %s%s' % (dt_cat(n), n, '   <- differs' if n in diff_nodes else '')
                                                 for n in po]
    det += ['', '## dtc -s decompiled, diff -u', '', d or '(no difference)']
    rep.detail('dtb.txt', '\n'.join(det))
    return it


# ---- machine code ---------------------------------------------------------------------
SPL_CATS = [
    ('CPU start-up, vectors, cache', ('arch/arm/cpu/', 'arch/arm/lib/')),
    ('SoC: board_init_f, clocks, DRAM, timer, pinmux, PMIC bus', ('arch/arm/mach-sunxi/',)),
    ('board: sunxi_board_init, DRAM parameters, NAND pinmux/clock', ('board/sunxi/',)),
    ('PMIC AXP209', ('drivers/power/',)),
    ('I2C (mvtwsi)', ('drivers/i2c/',)),
    ('GPIO', ('drivers/gpio/', 'drivers/pinctrl/')),
    ('UART (ns16550)', ('drivers/serial/',)),
    ('NAND SPL reader (sunxi_nand_spl.c)', ('drivers/mtd/',)),
    ('SPL NAND loader (spl_nand.c)', ('common/spl/spl_nand.c',)),
    ('SPL framework', ('common/spl/',)),
    ('MMC', ('drivers/mmc/', 'drivers/block/')),
    ('common', ('common/', 'boot/')),
    ('lib', ('lib/',)),
    ('other / no line info', ('',)),
]
HWINIT_CATS = SPL_CATS[:9]


def spl_cat(src):
    return next(c for c, pre in SPL_CATS if src.startswith(pre))


def judge(results, table):
    """(result, verdict, reason) per result; table: expected.*_SYMBOLS."""
    out = []
    for r in results:
        if r.status in OK_CODE:
            out.append((r, PASS, ''))
            continue
        e = table.get(r.name)
        if e and r.status in e[0]:
            out.append((r, EXP, '%s: %s' % (e[1], e[2])))
        else:
            out.append((r, UNEXP, 'no expectation for %s' % r.status))
    return out


def symtable(judged, cat):
    lines = []
    for r, v, why in judged:
        s = r.a or r.b
        lines.append('%-10s %-16s %-6s %-40s %-36s %s %s' % (
            r.status, v, r.kind, r.name, r.src or '-', cat(r.src) if cat else '',
            ('  # ' + why) if why else ''))
        for a, b in r.strings:
            lines.append('    string: %r\n         -> %r' % (a, b))
    return '\n'.join(lines)


def check_spl_code(rep, pelf, nelf):
    it = rep.item('M1', 'SPL machine code: every function and object, proven vs new')
    res = elfcmp.compare(pelf, nelf)
    judged = judge(res, expected.SPL_SYMBOLS)
    for _r, v, _w in judged:
        it.worse(v)
    from collections import Counter
    cnt = Counter(r.status for r in res)
    it.summary = '%d symbols: %s; every difference in the boot-image path (P2, P14, P18) or the pre-DRAM reserve' % (
        len(res), ', '.join('%s %d' % (k, cnt[k]) for k in ('IDENTICAL', 'RELOC', 'STRINGS', 'CODE', 'ONLY-A', 'ONLY-B') if cnt[k]))
    if any(v == UNEXP for _r, v, _w in judged):
        it.summary = it.summary.replace('every difference in the boot-image path (P2, P14, P18) or the pre-DRAM reserve',
                                        'UNEXPECTED differences')
    it.add('| category | symbols | IDENTICAL | RELOC | other |')
    it.add('|---|---|---|---|---|')
    for c, _pre in SPL_CATS:
        rs = [r for r in res if spl_cat(r.src) == c]
        if not rs:
            continue
        other = ['%s %s' % (r.name, r.status) for r in rs if r.status not in OK_CODE]
        it.add('| %s | %d | %d | %d | %s |' % (c, len(rs), sum(r.status == 'IDENTICAL' for r in rs),
                                              sum(r.status == 'RELOC' for r in rs), ', '.join(other) or '—'))
    it.add()
    it.add('Hardware-init path, per function (proven -> new):')
    it.add()
    for c, _pre in HWINIT_CATS:
        rs = [r for r in res if spl_cat(r.src) == c]
        if rs:
            it.add('- **%s**: %s' % (c, ', '.join('%s %s' % (r.name, r.status) for r in rs)))
    it.add()
    it.add('Differences and their verdicts:')
    it.add()
    for r, v, why in judged:
        if v != PASS:
            it.add('- %s `%s` (%s, %s): %s' % (v, r.name, r.src or '-', r.status, why))
    rep.detail('spl-symbols.txt', '# SPL: every function and object (IDENTICAL = same bytes; RELOC = same\n'
               '# instructions, only addresses of referenced symbols differ)\n\n' + symtable(judged, spl_cat))
    rep.detail('spl-diffs.txt', '\n\n'.join('### %s (%s) %s\n%s' % (r.name, r.src, r.status, r.diff or '(no listing)')
                                            for r, v, _w in judged if r.status == 'CODE'))
    return it, res


def stack_check(rep, pelf, nelf, pcfg, ncfg):
    it = rep.item('M2', 'SPL SRAM stack during board_init_f (clocks, UART, PMIC, DRAM)')
    need = stackdepth.MIN_SRAM_MARGIN
    rows = [(label, stackdepth.sram_stack(elf, as_int(cfg.get('SPL_STACK'))))
            for label, elf, cfg in (('proven', pelf, pcfg), ('new', nelf, ncfg))]
    it.add('| | SPL_STACK | gd + malloc_f reserve | initial sp | image end | SRAM between | worst-case board_init_f stack | margin |')
    it.add('|---|---|---|---|---|---|---|---|')
    for label, r in rows:
        it.add('| %s | 0x%x | 0x%x | 0x%x | 0x%x | %d B | %d B | %d B |' % (
            label, r['top'], r['reserve'], r['sp0'], r['end'], r['room'], r['depth'], r['margin']))
    it.add()
    p, n = rows[0][1], rows[1][1]
    it.add('- Worst path (%s): %s' % ('same in both' if p['path'] == n['path'] else 'new', ' > '.join(n['path'])))
    for k in ('dynamic', 'indirect', 'recursion', 'unknown'):
        if n['notes'][k]:
            it.add('- %s: %s' % (k, ', '.join(sorted(n['notes'][k]))))
    it.add('- After board_init_f the SPL moves its stack to DRAM (SPL_STACK_R, 0x%x); board_init_r, '
           'the NAND loader, P2, P14, P17 and P18 run there.' % as_int(ncfg.get('SPL_STACK_R_ADDR')))
    it.add('- Guard: the margin of the new SPL must be at least %d B (stackdepth.MIN_SRAM_MARGIN; '
           'tests/check-static.py applies the same limit to every variant): %s.' % (
               need, 'met' if n['margin'] >= need else 'NOT MET'))
    if n['margin'] < need:
        it.worse(FAIL)
        it.summary = 'SRAM stack margin %d B is below the minimum of %d B (demand %d B, room %d B)' % (
            n['margin'], need, n['depth'], n['room'])
    elif p['depth'] == n['depth'] and (p['top'], p['reserve'], p['sp0']) == (n['top'], n['reserve'], n['sp0']):
        it.worse(EXP)
        it.summary = ('same stack demand (%d B, static upper bound) and same initial sp 0x%x; the larger image '
                      'leaves %d B instead of %d B of margin (minimum %d B)' % (
                          n['depth'], n['sp0'], n['margin'], p['margin'], need))
    elif (p['depth'] == n['depth'] and p['top'] == n['top'] and
          p['reserve'] - n['reserve'] == as_int(pcfg.get('SPL_SYS_MALLOC_F_LEN')) - as_int(ncfg.get('SPL_SYS_MALLOC_F_LEN'))):
        it.worse(EXP)
        it.add('- The reserve below SPL_STACK (gd and the pre-DRAM malloc area) shrinks by exactly the change '
               'of SPL_SYS_MALLOC_F_LEN (0x%x -> 0x%x, ctnand.config): the stack starts at 0x%x instead of 0x%x. '
               'Nothing in the SPL allocates before DRAM (tests/check-static.py: board_init_f reaches no malloc); '
               'gd stays at the top of SRAM A2.' % (
                   as_int(pcfg.get('SPL_SYS_MALLOC_F_LEN')), as_int(ncfg.get('SPL_SYS_MALLOC_F_LEN')), n['sp0'], p['sp0']))
        it.summary = ('same stack demand (%d B, static upper bound); the pre-DRAM malloc area is 0x%x instead of 0x%x '
                      '(ctnand.config), so the stack starts at 0x%x instead of 0x%x and %d B stay free instead of %d B '
                      '(minimum %d B)' % (n['depth'], as_int(ncfg.get('SPL_SYS_MALLOC_F_LEN')),
                                          as_int(pcfg.get('SPL_SYS_MALLOC_F_LEN')), n['sp0'], p['sp0'],
                                          n['margin'], p['margin'], need))
    else:
        it.worse(UNEXP)
        it.summary = 'stack demand or layout differs: %d -> %d B' % (p['depth'], n['depth'])
    rep.detail('stack.txt', '\n'.join('%s: worst %d B, margin %d B\n  %s\n  notes %s' % (
        label, r['depth'], r['margin'], ' > '.join(r['path']),
        {k: sorted(v) for k, v in r['notes'].items()}) for label, r in rows))
    return it


def check_proper_code(rep, pelf, nelf):
    it = rep.item('M3', 'U-Boot proper machine code: hardware-related files (DRAM size, clocks, PMIC, pinctrl, UART...)')
    res = elfcmp.compare(pelf, nelf)
    hw = [r for r in res if r.src.startswith(expected.HW_PREFIXES)]
    other = [r for r in res if not r.src.startswith(expected.HW_PREFIXES)]
    judged = judge(hw, expected.PROPER_HW_SYMBOLS)
    for _r, v, _w in judged:
        it.worse(v)
    from collections import Counter
    c = Counter(r.status for r in hw)
    it.summary = '%d symbols in hardware-related files: %s' % (
        len(hw), ', '.join('%s %d' % (k, c[k]) for k in ('IDENTICAL', 'RELOC', 'STRINGS', 'CODE', 'ONLY-A', 'ONLY-B', 'SIZE') if c[k]))
    keyfuncs = ['dram_init', 'dram_init_banksize', 'get_ram_size', 'board_init', 'board_early_init_f',
                'misc_init_r', 'board_late_init', 'clock_get_pll6', 'clock_get_pll5p', 'clock_twi_onoff',
                'axp_set_dcdc2', 'axp_set_dcdc3', 'axp_set_aldo2', 'axp_set_aldo3', 'axp_set_aldo4',
                'pmic_bus_init', 'pmic_bus_read', 'pmic_bus_write', 'sunxi_get_boot_device', 'board_nand_init',
                'sunxi_pinctrl_probe', 'sunxi_gpio_set_cfgpin', 'ns16550_serial_probe', 'NS16550_init',
                'timer_init', 'init_sequence_f', 'init_sequence_r', 'sunxi_clk_probe', 'sunxi_nand_chip_init',
                'sunxi_nand_probe', 'sunxi_nfc_init']
    byname = {r.name: r for r in hw}
    it.add('Named functions/objects (DRAM-size detection, init sequences, PMIC, clocks, NAND controller):')
    it.add()
    it.add(', '.join('%s %s' % (n, byname[n].status) for n in keyfuncs if n in byname))
    it.add()
    it.add('| directory | symbols | IDENTICAL | RELOC | other |')
    it.add('|---|---|---|---|---|')
    dirs = {}
    for r in hw:
        d = next(p for p in expected.HW_PREFIXES if r.src.startswith(p))
        dirs.setdefault(d, []).append(r)
    for d in expected.HW_PREFIXES:
        if d in dirs:
            rs = dirs[d]
            o = ['%s %s' % (r.name, r.status) for r in rs if r.status not in OK_CODE]
            it.add('| %s | %d | %d | %d | %s |' % (d, len(rs), sum(r.status == 'IDENTICAL' for r in rs),
                                                  sum(r.status == 'RELOC' for r in rs), ', '.join(o) or '—'))
    it.add()
    for r, v, why in judged:
        if v != PASS:
            it.add('- %s `%s` (%s, %s): %s' % (v, r.name, r.src, r.status, why))
    # everything else: informational
    oc = Counter(r.status for r in other)
    od = [r for r in other if r.status not in OK_CODE]
    attr = []
    for r in od:
        origin = next((o for p, o in expected.PROPER_OTHER_ORIGINS if r.src.startswith(p)), None)
        if origin is None and r.src == '':
            origin = {'version_string': 'version string', 'default_environment': 'P3 environment',
                      'env_help_text': 'ENV_IS_NOWHERE (help text)', 'nand_help_text': 'CMD_NAND_TRIMFFS/CMD_MTDPARTS (help text)'
                      }.get(r.name, 'no line info (compiler/linker object)')
        attr.append((r, origin or 'not attributed (not hardware init)'))
    it.add()
    it.add('Not hardware init (INFO only, attributed by source file): %d symbols, %s; %d differ — %s.' % (
        len(other), ', '.join('%s %d' % (k, oc[k]) for k in ('IDENTICAL', 'RELOC', 'STRINGS', 'CODE', 'ONLY-A', 'ONLY-B', 'SIZE') if oc[k]),
        len(od), '; '.join('%s %d' % (o, n) for o, n in Counter(o for _r, o in attr).most_common())))
    rep.detail('proper-hw-symbols.txt', '# U-Boot proper, hardware-related files (expected.HW_PREFIXES)\n\n' +
               symtable(judged, None))
    rep.detail('proper-other.txt', '# U-Boot proper, other files: differences with attribution (INFO)\n\n' +
               '\n'.join('%-8s %-40s %-40s %s' % (r.status, r.name, r.src or '-', o) for r, o in attr))
    rep.detail('proper-diffs.txt', '\n\n'.join('### %s (%s) %s\n%s' % (r.name, r.src, r.status, r.diff or '(no listing)')
                                               for r, v, _w in judged if r.status == 'CODE'))
    return it


# ---- SPL NAND loader ---------------------------------------------------------------------
def source_diff_in(a, b, funcs):
    """Compare two versions of a C file: (changed lines in b, True if every
    change lies inside one of funcs in b: its body, or the lines between the
    end of the function before it and its first line, e.g. a new file-scope
    variable it uses); (None, False) if a file or a function is missing."""
    import difflib
    try:
        la, lb = open(a).read().split('\n'), open(b).read().split('\n')
    except OSError:
        return None, False
    regions = []
    for func in ([funcs] if isinstance(funcs, str) else funcs):
        start = next((i for i, l in enumerate(lb) if re.match(r'^(static )?\w.*\b%s\(' % re.escape(func), l)), None)
        if start is None:
            return None, False
        end = next(i for i in range(start, len(lb)) if lb[i] == '}')
        before = max([i for i in range(start) if lb[i] == '}'] or [-1])
        regions.append((before, end))
    changed, inside = 0, True
    for tag, _i1, _i2, j1, j2 in difflib.SequenceMatcher(None, la, lb, autojunk=False).get_opcodes():
        if tag == 'equal':
            continue
        changed += max(j2 - j1, 1)
        if not any(s < j1 and j2 <= e for s, e in regions):
            inside = False
    return changed, inside


def func_text(elf, name):
    s = next((s for s in elf.symbols if s.name == name and s.type == elfcmp.STT_FUNC), None)
    return '\n'.join(elfcmp.listing(elf, s)) if s else None


def check_nand_loader(rep, pelf, nelf, pcfg, ncfg, spl_res, ptree, ntree, imgs):
    it = rep.item('L1', 'SPL NAND loader: offsets, ECC/page detection, P2 fallback')
    it.worse(EXP)
    blk = as_int(ncfg['SYS_NAND_BLOCK_SIZE'])
    rows = [('SYS_NAND_U_BOOT_OFFS', 'copy A'), ('SYS_NAND_U_BOOT_OFFS_REDUND', 'copy B'),
            ('SYS_NAND_BLOCK_SIZE', ''), ('SYS_NAND_PAGE_SIZE', 'sunxi-spl-with-ecc.bin only'),
            ('SYS_NAND_OOBSIZE', 'sunxi-spl-with-ecc.bin only'),
            ('NAND_SUNXI_SPL_ECC_STRENGTH', 'sunxi-spl-with-ecc.bin only'),
            ('NAND_SUNXI_SPL_ECC_SIZE', 'sunxi-spl-with-ecc.bin only'),
            ('NAND_SUNXI_SPL_USABLE_PAGE_SIZE', 'sunxi-spl-with-ecc.bin only'),
            ('SPL_NAND_SUPPORT', ''), ('SPL_LEGACY_IMAGE_FORMAT', ''),
            ('SPL_LEGACY_IMAGE_CRC_CHECK', 'P2'), ('SPL_RAW_IMAGE_SUPPORT', 'P2'), ('SPL_LOAD_FIT', '')]
    it.add('| option | proven | new | note |')
    it.add('|---|---|---|---|')
    for s, note in rows:
        a, b = pcfg.get(s), ncfg.get(s)
        if s.startswith('SYS_NAND_U_BOOT_OFFS') and as_int(b):
            note += ' = block %d' % (as_int(b) // blk)
        if s == 'SYS_NAND_U_BOOT_OFFS_REDUND' and same_value(a, pcfg.get('SYS_NAND_U_BOOT_OFFS')):
            note += '; proven: = OFFS, so `#if OFFS != OFFS_REDUND` drops the fallback'
        it.add('| `%s` | `%s` | `%s` | %s |' % (s, fmt(a), fmt(b), note))
    # which SPL objects are built from drivers/mtd: only sunxi_nand_spl.o?
    objs = {}
    for label, tree in (('proven', ptree), ('new', ntree)):
        d = os.path.join(tree, 'spl/drivers/mtd/nand/raw')
        objs[label] = sorted(f for f in os.listdir(d) if f.endswith('.o') and f != 'built-in.o') if os.path.isdir(d) else []
    src = os.path.join(ntree, 'drivers/mtd/nand/raw/sunxi_nand_spl.c')
    used = sorted(set(re.findall(r'CONFIG_[A-Z0-9_]+', open(src).read()))) if os.path.exists(src) else []
    it.add()
    it.add('- SPL NAND objects: proven %s, new %s; `sunxi_nand_spl.c` uses only %s, so page size, OOB size '
           'and ECC options never reach SPL code: it detects address cycles, page size (2K..16K), ECC step '
           '(1K/512), strength and scrambler seeds from the first page it reads, once '
           '(`static struct nfc_config conf`).' % (objs['proven'], objs['new'], ', '.join(used) or 'no CONFIG_'))
    reader = [r for r in spl_res if r.src == 'drivers/mtd/nand/raw/sunxi_nand_spl.c']
    # P14 changes nand_read_buffer(), which is inlined into nand_spl_load_image
    # (as is the format detection); P18 moves the configuration static of
    # nand_spl_load_image() to file scope (nand_conf) and clears it in
    # nand_init(). These symbols may differ if, and only if, the source
    # differs nowhere else.
    p14 = {'nand_spl_load_image': 'CODE', 'nand_init': 'CODE', 'conf.0': 'ONLY-A', 'nand_conf': 'ONLY-B'}
    changed, inside = source_diff_in(os.path.join(ptree, 'drivers/mtd/nand/raw/sunxi_nand_spl.c'), src,
                                     ('nand_read_buffer', 'nand_init', 'nand_spl_load_image'))
    bad = [r for r in reader if r.status not in OK_CODE and not (p14.get(r.name) == r.status and inside)]
    it.add('- `sunxi_nand_spl.c` machine code: %s' % ', '.join('%s %s' % (r.name, r.status) for r in reader))
    it.add('- `sunxi_nand_spl.c` source, proven vs new: %s' % (
        'identical' if changed == 0 else
        '%d changed lines, all inside nand_read_buffer() (P14: the seed period is restored after a failed '
        're-read, no retry with a period of 0), nand_init() and nand_spl_load_image() (P18: the configuration '
        'static becomes nand_conf at file scope, declared right before nand_init(), which clears it). '
        'nand_detect_config(), nand_detect_ecc_config(), nand_read_page() and the tables are the same source; '
        'the compiler inlines them and nand_read_buffer() into nand_spl_load_image, whose machine code '
        'therefore differs as a whole' % changed if inside else
        '%s changed lines, NOT confined to nand_read_buffer(), nand_init() and nand_spl_load_image()' % (
            changed if changed is not None else 'unknown:')))
    if bad or not reader or (changed and not inside) or changed is None:
        it.worse(UNEXP)
    chain = {r.name: r.status for r in spl_res if r.name in (
        'spl_nand_get_uboot_raw_page', 'spl_nand_legacy_read', 'spl_load_legacy_img', 'nand_get_mtd',
        'spl_get_load_buffer', 'jump_to_image_no_args', 'nand_spl_load_image', 'nand_init', 'nand_deselect',
        'board_nand_init', 'nand_pinmux_setup', 'nand_clock_setup')}
    it.add('- Load chain: %s' % ', '.join('%s %s' % kv for kv in sorted(chain.items())))
    if any(v not in OK_CODE and not (p14.get(k) == v and inside) for k, v in chain.items()):
        it.worse(UNEXP)
    # constants in the machine code
    ta = func_text(pelf, 'spl_nand_get_uboot_raw_page') or ''
    tb = func_text(nelf, 'spl_nand_get_uboot_raw_page') or ''
    la = func_text(pelf, 'spl_nand_load_image') or ''
    lb = (func_text(nelf, 'spl_nand_load_image') or '') + (func_text(nelf, 'spl_nand_load_copy') or '')
    offs_a, offs_b = '#8388608' in ta, '#8388608' in tb
    redund_a, redund_b = '#12582912' in la, '#12582912' in lb
    crc_b = 'crc32_wd' in lb
    it.add('- Machine code: `spl_nand_get_uboot_raw_page` returns 0x800000 (`mov.w r0, #8388608`) in proven: %s, new: %s; '
           '0xc00000 appears in the NAND loader of proven: %s, new: %s; new loader calls crc32_wd: %s.' % (
               offs_a, offs_b, redund_a, redund_b, crc_b))
    if not (offs_a and offs_b and redund_b and not redund_a and crc_b):
        it.worse(UNEXP)
    # the images
    it.add()
    it.add('| image | magic | header CRC | data CRC | load / entry | type / os / comp | size |')
    it.add('|---|---|---|---|---|---|---|')
    for label, path in imgs:
        u = uimage(rd(path))
        it.add('| %s | %s | %s | %s | 0x%x / 0x%x | %s / %s / %d | %d B |' % (
            label, 'ok' if u['magic_ok'] else 'BAD', 'ok' if u['hcrc_ok'] else 'BAD',
            'ok' if u['dcrc_ok'] else 'BAD', u['load'], u['ep'], u['type'], u['os'], u['comp'], u['file_size']))
        if not (u['magic_ok'] and u['hcrc_ok'] and u['dcrc_ok']):
            it.worse(UNEXP)
    it.add()
    it.add('Behaviour by state of block 4 (from the code above and common/spl, unchanged parts identical):')
    it.add()
    it.add('| block 4 (copy A) | proven SPL | new SPL (P2) |')
    it.add('|---|---|---|')
    it.add('| valid uImage, CRCs good (both images above; all boards) | reads the 64-byte header at 0x800000, '
           'loads header+data to load-64, jumps to the entry point | the same NAND reads, load address and jump; '
           'in addition header CRC and data CRC are computed and pass |')
    it.add('| header good, data damaged (bad page, interrupted write) | starts the damaged image: no CRC check, and '
           'spl_load_legacy_img() ignores the read result | "SPL: U-Boot copy at 0x800000 bad (err), trying 0xc00000", '
           'loads block 6 |')
    it.add('| header CRC bad | uses the header as it is | -EINVAL, block 6 |')
    it.add('| readable, but no uImage magic | starts the data as a raw u-boot.bin (SPL_RAW_IMAGE_SUPPORT) | -EINVAL, block 6 |')
    it.add('| erased or unreadable first page | page-format detection fails: "SPL: failed to boot from all boot '
           'devices", hang | block 6 (detection runs again there) |')
    it.add('| block 6 bad as well | — | proven end state with P2 alone: "SPL: failed to boot from all boot devices", '
           'hang. With P18: "SPL: NAND reset, trying again", nand_init() and both copies once more; then up to 3 '
           'watchdog resets, counted in AXP209 register 0x04 (magic 0xbc in 0x05), then the boot ROM\'s FEL mode |')
    it.summary = ('copy A 0x800000 (block 4) in both; reader source equal except nand_read_buffer() (P14), nand_init() '
                  'and the configuration static (P18); new: copy B 0xc00000 (block 6), header+data CRC per copy, no '
                  'raw-image fallback (P2), no dead end (P18)')
    # the element loader of proven spl_nand_load_image (after nand_init and
    # spl_get_load_buffer) against new spl_nand_load_copy, offsets removed
    import difflib
    strip = lambda t: [re.sub(r'^\+[0-9a-f]+ \d ', '', l) for l in t.splitlines()]
    core = '\n'.join(difflib.unified_diff(strip(la), strip(func_text(nelf, 'spl_nand_load_copy') or ''),
                                          'proven spl_nand_load_image', 'new spl_nand_load_copy',
                                          lineterm='', n=40))
    it.add()
    it.add('- The copy loader of the new SPL (`spl_nand_load_copy`) is the proven `spl_nand_load_image` body '
           '(nand_get_mtd, 64-byte header read, magic check, spl_load_legacy_img with spl_nand_legacy_read, '
           'same struct offsets) plus `dcrc_length = 0` on entry and the crc32_wd check at the end: '
           'nand-loader.txt shows the instruction diff.')
    rep.detail('nand-loader.txt', '\n\n'.join([
        '# proven spl_nand_load_image vs new spl_nand_load_copy (instructions, offsets removed)\n' + core,
        '# proven spl_nand_load_image\n' + la,
        '# new spl_nand_load_image\n' + (func_text(nelf, 'spl_nand_load_image') or ''),
        '# new spl_nand_load_copy\n' + (func_text(nelf, 'spl_nand_load_copy') or ''),
        '# proven spl_nand_get_uboot_raw_page\n' + ta, '# new spl_nand_get_uboot_raw_page\n' + tb]))
    return it


# ---- sizes ---------------------------------------------------------------------------
def check_sizes(rep, pfiles, nfiles, pcfg, ncfg):
    it = rep.item('S1', 'Size budget: SPL vs BROM/eGON limit, U-Boot proper vs its NAND block')
    it.add('| | u-boot-spl.bin | SPL_MAX_SIZE | free | eGON length | eGON checksum | sunxi-spl.bin | u-boot.img | block - page |')
    it.add('|---|---|---|---|---|---|---|---|---|')
    out = []
    for label, f, cfg in (('proven', pfiles, pcfg), ('new', nfiles, ncfg)):
        spl = os.path.getsize(f['spl'])
        mx = as_int(cfg['SPL_MAX_SIZE'])
        e = egon(rd(f['sunxi']))
        img = os.path.getsize(f['img'])
        lim = as_int(cfg['SYS_NAND_BLOCK_SIZE']) - as_int(cfg['SYS_NAND_PAGE_SIZE'])
        it.add('| %s | %d B | %d B | %d B | 0x%x | %s | %d B | %d B | %d B |' % (
            label, spl, mx, mx - spl, e['length'], 'ok' if e['checksum_ok'] else 'BAD',
            os.path.getsize(f['sunxi']), img, lim))
        ok = spl <= mx and e['checksum_ok'] and e['length'] <= 0x6000 and img <= lim and e['magic'] == 'eGON.BT0'
        if not ok:
            it.worse(UNEXP)
        out.append((spl, e, img))
    (ps, pe, pi), (ns, ne, ni) = out
    hdr_same = pe['header'][:0x0c] == ne['header'][:0x0c] and pe['header'][0x10:] == ne['header'][0x10:]
    it.add()
    it.add('- eGON header (0x60 bytes) proven vs new: %s except the checksum; SPL signature "%s" v%d, '
           'DT name "%s", length 0x%x: the BROM loads the same 24 KiB in both cases (U-Boot\'s limit for the '
           'A20: SPL_MAX_SIZE 0x5fa0 + 0x60 header = 0x6000, SRAM A1+A2 = 0x0000-0x7fff).' % (
               'identical' if hdr_same else 'DIFFERENT', ne['spl_sig'], ne['spl_ver'], ne['dt_name'], ne['length']))
    if not hdr_same:
        it.worse(UNEXP)
    it.add('- SPL grows by %d B (P2 + CRC32: crc32 table 1 KiB, crc32_wd, header/data CRC; P14: the reader fix), %d B below SPL_MAX_SIZE.' % (
        ns - ps, as_int(ncfg['SPL_MAX_SIZE']) - ns))
    it.worse(EXP)
    it.summary = 'SPL %d -> %d B of %d B; eGON 0x%x both, checksums ok; u-boot.img %d -> %d B of %d B' % (
        ps, ns, as_int(ncfg['SPL_MAX_SIZE']), ne['length'], pi, ni,
        as_int(ncfg['SYS_NAND_BLOCK_SIZE']) - as_int(ncfg['SYS_NAND_PAGE_SIZE']))
    return it


# ---- provenance ------------------------------------------------------------------------
def same_but_date(ea, eb, r):
    """version_string of two builds that differ only in the '(date - time zone)' part"""
    va, vb = ea.read_sym(r.a).rstrip(b'\0'), eb.read_sym(r.b).rstrip(b'\0')
    strip = lambda v: re.sub(rb'\([A-Z][a-z]{2} \d\d \d{4} - [0-9:]{8} [+-]\d{4}\)', b'(DATE)', v)
    return strip(va) == strip(vb)


NO_ARCHIVE = ('needs the binaries that ran on the boards, which are not public (PROVEN_DIR); the proven '
              'side of this run is the rebuild from U-Boot 2023.01 + proven/ct4.config + '
              'proven/ct4-sources.patch')


def check_provenance(rep, a, work):
    it = rep.item('P1', 'Which files are the proven ones (binaries that ran on the boards)')
    if not a.proven_deb_dir:
        it.status, it.summary = SKIP, NO_ARCHIVE
        return it
    T = a.proven_tree
    deb_spl = os.path.join(a.proven_deb_dir, 'usr/lib/u-boot-cubietruck-nand/sunxi-spl.bin')
    deb_img = os.path.join(a.proven_deb_dir, 'usr/lib/u-boot-cubietruck-nand/u-boot.img')
    checks = []
    tree_spl = os.path.join(T, 'spl/sunxi-spl.bin')
    checks.append(('deb sunxi-spl.bin == tree spl/sunxi-spl.bin', sha(deb_spl) == sha(tree_spl)))
    checks.append(('uboot-split/spl-hwinit-nand-2023.bin == tree spl/sunxi-spl.bin', sha(a.proven_split_spl) == sha(tree_spl)))
    checks.append(('deb u-boot.img == chain-ct4/uboot-proper-ct4.img', sha(deb_img) == sha(a.proven_img)))
    u = uimage(rd(a.proven_img))
    checks.append(('uboot-proper-ct4.img: uImage magic, header CRC, data CRC', u['magic_ok'] and u['hcrc_ok'] and u['dcrc_ok']))
    checks.append(('uboot-proper-ct4.img payload == tree u-boot-dtb.bin', u['payload'] == rd(os.path.join(T, 'u-boot-dtb.bin'))))
    nodtb = objcopy_bin(os.path.join(T, 'u-boot'), os.path.join(work, 'proven-u-boot-nodtb.bin'), True)
    checks.append(('objcopy(tree u-boot ELF) + tree dts/dt.dtb == tree u-boot-dtb.bin',
                   nodtb + rd(os.path.join(T, 'dts/dt.dtb')) == rd(os.path.join(T, 'u-boot-dtb.bin'))))
    splbin = objcopy_bin(os.path.join(T, 'spl/u-boot-spl'), os.path.join(work, 'proven-u-boot-spl.bin'), False)
    sx = rd(tree_spl)
    checks.append(('objcopy(tree spl/u-boot-spl ELF) == sunxi-spl.bin[0x60:] (rest zero padding)',
                   sx[0x60:0x60 + len(splbin)] == splbin and set(sx[0x60 + len(splbin):]) <= {0}))
    e = egon(sx)
    checks.append(('sunxi-spl.bin eGON.BT0 header and checksum', e['magic'] == 'eGON.BT0' and e['checksum_ok']))
    for d, ok in checks:
        it.add('- %s: %s' % ('ok' if ok else 'FAILED', d))
        if not ok:
            it.worse(FAIL)
    it.add('- SHA-256: sunxi-spl.bin %s; u-boot.img (ct4) %s; SPL ELF %s; U-Boot ELF %s' % (
        sha(tree_spl)[:16], sha(a.proven_img)[:16], sha(os.path.join(T, 'spl/u-boot-spl'))[:16],
        sha(os.path.join(T, 'u-boot'))[:16]))
    it.summary = ('tree spl/u-boot-spl and u-boot ELFs are exactly the SPL and U-Boot ct4 that ran on boards #2-#4'
                  if it.status == PASS else 'provenance chain BROKEN')
    return it


def check_rebuild(rep, a):
    it = rep.item('P2', 'The public rebuild (2023.01 + proven/) has the code of the proven ELFs')
    if not a.proven_deb_dir:
        it.status, it.summary = SKIP, NO_ARCHIVE
        return it
    T, R = a.proven_tree, a.proven_rebuild
    ok_cfg = rd(os.path.join(T, '.config')) == rd(os.path.join(R, '.config'))
    it.add('- proven/ct4.config and proven/ct4-sources.patch equal the .config and the changed sources of '
           'the proven tree (checked by run.sh before the comparison)')
    it.add('- rebuild .config == tree .config after olddefconfig: %s' % ok_cfg)
    if not ok_cfg:
        it.worse(FAIL)
    notes = []
    for part in ('spl/u-boot-spl', 'u-boot'):
        ea, eb = elfcmp.Elf(os.path.join(T, part), T), elfcmp.Elf(os.path.join(R, part), R)
        res = elfcmp.compare(ea, eb, ('proven', 'rebuild'))
        bad = [r for r in res if r.status != 'IDENTICAL' and not (r.name == 'version_string' and same_but_date(ea, eb, r))]
        it.add('- %s: %d symbols, %d identical%s' % (part, len(res), sum(r.status == 'IDENTICAL' for r in res),
                                                      '; differ: ' + ', '.join('%s %s' % (r.name, r.status) for r in bad) if bad else
                                                      ' (version_string: build date only)' if part == 'u-boot' else ''))
        if bad:
            it.worse(FAIL)
        notes.append(len(res))
    mod = []
    if a.proven_modified and os.path.exists(a.proven_modified):
        mod = [l.strip() for l in open(a.proven_modified) if l.strip()]
    it.add('- sources of the tree that differ from pristine 2023.01 (proven/ct4-sources.patch): %s' % (', '.join(mod) or 'none'))
    it.add('- The proven SPL ELF is older than the tree\'s .config (ct3/ct4 changed only the boot command), '
           'so this also shows that the .config describes the SPL that ran.')
    it.summary = ('pristine 2023.01 + proven/ct4-sources.patch (%d files) + proven/ct4.config rebuild to identical '
                  'SPL code (%d symbols) and U-Boot code (%d symbols, only the build date differs)' % tuple([len(mod)] + notes)
                  if it.status == PASS else 'proven/ does NOT describe the proven SPL')
    return it


def check_new_build(rep, a, work):
    it = rep.item('P3', 'The analysed ctnand ELFs are those of the shipped out/%s binaries' % a.variant)
    O, N = a.new_out, a.new_tree
    if a.repo_out and os.path.isdir(a.repo_out):
        for f in ('sunxi-spl.bin', 'u-boot-spl.bin', 'u-boot.img', 'u-boot-dtb.bin', 'u-boot.dtb',
                  'sunxi-spl-with-ecc.bin', '.config'):
            ok = rd(os.path.join(O, f)) == rd(os.path.join(a.repo_out, f))
            it.add('- %s: this build == repo out/%s/%s' % ('ok' if ok else 'DIFFERENT', a.variant, f))
            if not ok:
                it.worse(FAIL)
    else:
        it.add('- repo out/%s not present: nothing to compare with' % a.variant)
    spl = objcopy_bin(os.path.join(N, 'spl/u-boot-spl'), os.path.join(work, 'new-u-boot-spl.bin'), False)
    nodtb = objcopy_bin(os.path.join(N, 'u-boot'), os.path.join(work, 'new-u-boot-nodtb.bin'), True)
    u = uimage(rd(os.path.join(O, 'u-boot.img')))
    checks = [('objcopy(spl/u-boot-spl ELF) == u-boot-spl.bin', spl == rd(os.path.join(O, 'u-boot-spl.bin'))),
              ('objcopy(u-boot ELF) + u-boot.dtb == u-boot-dtb.bin',
               nodtb + rd(os.path.join(O, 'u-boot.dtb')) == rd(os.path.join(O, 'u-boot-dtb.bin'))),
              ('u-boot.img payload == u-boot-dtb.bin', u['payload'] == rd(os.path.join(O, 'u-boot-dtb.bin')))]
    for d, ok in checks:
        it.add('- %s: %s' % ('ok' if ok else 'FAILED', d))
        if not ok:
            it.worse(FAIL)
    ver = open(os.path.join(O, 'MANIFEST')).read().split('\n')[2].split()[-1] if os.path.exists(os.path.join(O, 'MANIFEST')) else '?'
    it.summary = 'version %s; ELFs from a KEEP_BUILD=1 run of build.sh, byte-identical outputs' % ver
    return it


def check_rr(rep, a, nelf_spl, ncfg):
    it = rep.item('R1', 'ctnand-rr (with P6 read-retry) vs ctnand: SPL and hardware init')
    if not a.rr_tree:
        it.status, it.summary = SKIP, 'no --rr-tree'
        return it
    R = a.rr_tree
    rcfg = parse_config(os.path.join(R, '.config'))
    cd = [s for s in sorted(set(ncfg) | set(rcfg)) if not same_value(ncfg.get(s), rcfg.get(s))]
    it.add('- .config differences: %s' % (', '.join('%s %s -> %s' % (s, fmt(ncfg.get(s)), fmt(rcfg.get(s))) for s in cd) or 'none'))
    if [s for s in cd if s not in ('NAND_HYNIX_H27UCG8T2ATR_READ_RETRY', 'SPL_NAND_HYNIX_H27UCG8T2ATR_READ_RETRY')]:
        it.worse(UNEXP)
    res = elfcmp.compare(nelf_spl, elfcmp.Elf(os.path.join(R, 'spl/u-boot-spl'), R), ('ctnand', 'ctnand-rr'))
    bad = [r for r in res if r.status not in OK_CODE and not (r.name == 'preloader_console_init' and r.status == 'STRINGS')]
    p17 = [r for r in bad if RR_SPL.get((r.name, r.src, r.status))]
    bad = [r for r in bad if r not in p17]
    it.add('- SPL: %d symbols, %d identical, %d relocated only%s' % (
        len(res), sum(r.status == 'IDENTICAL' for r in res), sum(r.status == 'RELOC' for r in res),
        '; differ: ' + ', '.join('%s %s' % (r.name, r.status) for r in bad) if bad else
        '; no other code difference than P17 (below; the banner literal in .rodata carries another build id)'))
    for r in p17:
        it.add('- %s `%s` (%s, %s): %s' % (EXP, r.name, r.src, r.status, RR_SPL[(r.name, r.src, r.status)]))
        it.worse(EXP)
    if bad:
        it.worse(UNEXP)
    pe = elfcmp.Elf(os.path.join(a.new_tree, 'u-boot'), a.new_tree)
    re_ = elfcmp.compare(pe, elfcmp.Elf(os.path.join(R, 'u-boot'), R), ('ctnand', 'ctnand-rr'))
    hw = [r for r in re_ if r.src.startswith(expected.HW_PREFIXES) and r.status not in OK_CODE]
    rr_ok = {
        ('board_quiesce_devices', 'arch/arm/lib/bootm.c', 'ONLY-A'):
            'P6: the empty weak default is replaced by the board version below',
        ('board_quiesce_devices', 'board/sunxi/board.c', 'ONLY-B'):
            'P6: called by bootm right before the kernel starts; writes the default read thresholds back '
            'to the Hynix chip (does nothing for other chips)',
        ('sunxi_nfc_cmd_ctrl', 'drivers/mtd/nand/raw/sunxi_nand.c', 'CODE'):
            'P6: cmd_cycles is compared (> 0, > 1) instead of post-decremented; for 1 or 2 command cycles the '
            'NFC sees the same command, for 0 (an address-only flush) the old code sent a stale CMD2. '
            'U-Boot proper NAND driver, not SPL, not clock/DRAM/PMIC',
    }
    for r in hw:
        why = rr_ok.get((r.name, r.src, r.status))
        it.add('- %s `%s` (%s, %s)%s' % (EXP if why else UNEXP, r.name, r.src, r.status, ': ' + why if why else ''))
        it.worse(EXP if why else UNEXP)
    it.summary = ('SPL differs from ctnand only by P17 (%d symbols: level 0 and read-retry at NAND init, after '
                  'DRAM init); U-Boot proper hardware files differ only by P6 (%d symbols)' % (len(p17), len(hw))
                  if it.status in (PASS, EXP) else 'UNEXPECTED differences, see below')
    return it


# R1: what P17 (the SPL part of the read-retry support) may change in the SPL
_P17_NEW = ('P17: sunxi_nand_spl_hynix_rr.c, called only from nand_init() (READ ID, OTP read, level 0, one '
            'page read) and from nand_read_buffer() for a page that ECC cannot correct; after DRAM init, on the '
            'DRAM stack; the table buffer is in the SPL BSS (DRAM)')
_P17_RR = 'P17 / P6: hynix_rr.c, shared with U-Boot proper and the Linux module; the SPL links the ID check and the table validation'
RR_SPL = {(n, 'drivers/mtd/nand/raw/sunxi_nand_spl_hynix_rr.c', 'ONLY-B'): _P17_NEW for n in (
    'hrr_spl', 'hrr_spl_nfc', 'hrr_spl_ops', 'hrr_spl_otp_entry', 'hrr_spl_otp_exit',
    'hrr_spl_read_row', 'hrr_spl_set_level')}
RR_SPL.update({(n, 'drivers/mtd/nand/raw/hynix_rr.c', 'ONLY-B'): _P17_RR for n in (
    'hynix_rr_chip_id', 'hynix_rr_id_matches', 'hynix_rr_parse', 'hynix_rr_reg_addr')})
RR_SPL.update({
    ('nand_init', 'drivers/mtd/nand/raw/sunxi_nand_spl.c', 'CODE'):
        'P17: after the unchanged controller and chip reset, the inlined read-retry set-up (READ ID; '
        'for the H27UCG8T2ATR-BC only the OTP read, level 0 and one page read)',
    ('nand_spl_load_image', 'drivers/mtd/nand/raw/sunxi_nand_spl.c', 'CODE'):
        'P17: nand_read_buffer(), inlined here, reads a page that ECC cannot correct again at the '
        'other read-retry levels, then restores level 0'})


# R2: what P9 may change between ctnand-rr and ctnand-rr-bc. .config: symbol ->
# reason; machine code: (name, source, status) -> reason. Anything else is
# UNEXPECTED-DIFF.
_BC_FRAG = 'configs/ctnand-bootcount.config (P9)'
_BC_CHOICE = ('shown once BOOTCOUNT_LIMIT is on: the other backends of the choice, the bootcount command and '
              'the byte order of the generic backend, all unused (not set, or not read by the AXP209 backend)')
RRBC_CONFIG = dict({s: _BC_FRAG for s in ('BOOTCOUNT_LIMIT', 'BOOTCOUNT_AXP209', 'BOOTCOUNT_AXP209_REG',
                                          'BOOTCOUNT_BOOTLIMIT')},
                   **{s: _BC_CHOICE for s in ('BOOTCOUNT_ENV', 'BOOTCOUNT_EXT', 'BOOTCOUNT_GENERIC', 'BOOTCOUNT_I2C',
                                             'BOOTCOUNT_RAM', 'DM_BOOTCOUNT', 'CMD_BOOTCOUNT', 'SYS_BOOTCOUNT_BE',
                                             'SYS_BOOTCOUNT_LE')})
RRBC_SPL = {
    ('board_init_r', 'common/spl/spl.c', 'CODE'):
        'U-Boot 2023.01 calls bootcount_inc() here; with BOOTCOUNT_LIMIT but not SPL_BOOTCOUNT_LIMIT, spl.c '
        'defines bootcount_load() and bootcount_store() empty, so the inlined call leaves one read of gd->flags '
        '(mov r3, r9; ldr r3, [r3, #4]) and nothing else: no PMIC access, no store. The calls (spl_init, '
        'timer_init, board_boot_order, the loader loop with the CRC check of P2, jump_to_image_no_args) are '
        'the same, only rescheduled. After DRAM init, not hardware init (board_init_f is unchanged)',
}
_BC_PMIC = ('P9: bootcount_axp209.c reads and writes the AXP209 data buffer (registers 0x04 and 0x05 only) '
            'through the sunxi PMIC bus helpers, so U-Boot proper now links them; they reach the PMIC through '
            'the DM AXP driver (PMIC_AXP) on the existing I2C bus. ctnand-rr has them in the SPL only, where '
            'they set the voltages')
RRBC_HW = {
    ('pmic_bus_init', 'arch/arm/mach-sunxi/pmic_bus.c', 'ONLY-B'): _BC_PMIC,
    ('pmic_bus_read', 'arch/arm/mach-sunxi/pmic_bus.c', 'ONLY-B'): _BC_PMIC,
    ('pmic_bus_write', 'arch/arm/mach-sunxi/pmic_bus.c', 'ONLY-B'): _BC_PMIC,
    ('pmic', 'arch/arm/mach-sunxi/pmic_bus.c', 'ONLY-B'): _BC_PMIC,
    ('needs_init.0', 'arch/arm/mach-sunxi/pmic_bus.c', 'ONLY-B'): _BC_PMIC,
    ('uclass_get_device_by_driver', 'drivers/core/uclass.c', 'ONLY-B'):
        'P9: pmic_bus_init() looks up the AXP PMIC device with it (generic driver-model lookup)',
}


def check_rrbc(rep, a):
    it = rep.item('R2', 'ctnand-rr-bc (the shipped default: P6 + P9) vs ctnand-rr: SPL and hardware init')
    if not (a.rr_tree and a.rrbc_tree):
        it.status, it.summary = SKIP, 'no --rr-tree or --rrbc-tree'
        return it
    R, B = a.rr_tree, a.rrbc_tree
    rcfg, bcfg = parse_config(os.path.join(R, '.config')), parse_config(os.path.join(B, '.config'))
    cd = [x for x in sorted(set(rcfg) | set(bcfg)) if not same_value(rcfg.get(x), bcfg.get(x))]
    for x in cd:
        why = RRBC_CONFIG.get(x)
        it.add('- .config %s `%s` %s -> %s%s' % (EXP if why else UNEXP, x, fmt(rcfg.get(x)), fmt(bcfg.get(x)),
                                                 ': ' + why if why else ''))
        it.worse(EXP if why else UNEXP)
    res = elfcmp.compare(elfcmp.Elf(os.path.join(R, 'spl/u-boot-spl'), R),
                         elfcmp.Elf(os.path.join(B, 'spl/u-boot-spl'), B), ('ctnand-rr', 'ctnand-rr-bc'))
    bad = [r for r in res if r.status not in OK_CODE and not (r.name == 'preloader_console_init' and r.status == 'STRINGS')]
    it.add('- SPL: %d symbols, %d identical, %d relocated only' % (
        len(res), sum(r.status == 'IDENTICAL' for r in res), sum(r.status == 'RELOC' for r in res)))
    for r in bad:
        why = RRBC_SPL.get((r.name, r.src, r.status))
        it.add('  - %s `%s` (%s, %s)%s' % (EXP if why else UNEXP, r.name, r.src, r.status, ': ' + why if why else ''))
        it.worse(EXP if why else UNEXP)
    rp_ = elfcmp.compare(elfcmp.Elf(os.path.join(R, 'u-boot'), R), elfcmp.Elf(os.path.join(B, 'u-boot'), B),
                         ('ctnand-rr', 'ctnand-rr-bc'))
    hw = [r for r in rp_ if r.src.startswith(expected.HW_PREFIXES) and r.status not in OK_CODE]
    it.add('- U-Boot proper, hardware-related files: %d symbols, %d differ' % (
        sum(r.src.startswith(expected.HW_PREFIXES) for r in rp_), len(hw)))
    for r in hw:
        why = RRBC_HW.get((r.name, r.src, r.status))
        it.add('  - %s `%s` (%s, %s)%s' % (EXP if why else UNEXP, r.name, r.src, r.status, ': ' + why if why else ''))
        it.worse(EXP if why else UNEXP)
    other = [r for r in rp_ if not r.src.startswith(expected.HW_PREFIXES) and r.status not in OK_CODE]
    it.add('- U-Boot proper, other files (not hardware init): %s' % (
        ', '.join('%s %s' % (r.name, r.status) for r in other) or 'none'))
    it.summary = ('SPL: %s; U-Boot proper hardware files: %s; P9 adds the boot counter and altbootcmd'
                  % ('no code difference' if not bad else 'differs in %s only (P9)' % ', '.join(r.name for r in bad),
                     'identical' if not hw else '%d symbols added by P9 (PMIC bus helpers)' % len(hw))
                  if it.status in (PASS, EXP) else 'UNEXPECTED differences, see below')
    return it


def check_sensitivity(rep, nelf, mut_tree):
    it = rep.item('T1', 'Sensitivity: the comparison flags a changed DRAM clock and DCDC2 voltage')
    if not mut_tree or not os.path.exists(os.path.join(mut_tree, 'spl/u-boot-spl')):
        it.status, it.summary = SKIP, 'no mutant build'
        return it
    res = elfcmp.compare(nelf, elfcmp.Elf(os.path.join(mut_tree, 'spl/u-boot-spl'), mut_tree), ('ctnand', 'mutant'))
    flagged = sorted('%s %s' % (r.name, r.status) for r in res if r.status not in OK_CODE)
    want = ['dram_para CODE', 'sunxi_board_init CODE']
    for r in res:
        if r.status not in OK_CODE:
            it.add('- `%s` (%s) %s: %s' % (r.name, r.src, r.status, r.diff.split('\n')[0][:160]))
    if flagged != want:
        it.worse(FAIL)
    it.summary = ('ctnand SPL rebuilt with DRAM_CLK 432->480 and AXP_DCDC2_VOLT 1400->1425: exactly %s flagged, '
                  'the other %d symbols IDENTICAL/RELOC' % (' and '.join(want), len(res) - len(flagged))
                  if it.status == PASS else 'mutant flagged %s, expected %s' % (flagged, want))
    return it


# ---- main ------------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--proven-tree', required=True, help='build tree of the proven U-Boot (archive or rebuild)')
    ap.add_argument('--proven-img', required=True, help='u-boot.img of the proven U-Boot')
    ap.add_argument('--proven-deb-dir', help='archive only: dpkg-deb -x of the ct4.1 deb')
    ap.add_argument('--proven-split-spl', help='archive only: the SPL binary of the first standalone boot')
    ap.add_argument('--proven-rebuild', required=True, help='tree rebuilt from 2023.01 + proven/')
    ap.add_argument('--proven-modified', help='list of the sources that proven/ct4-sources.patch changes')
    ap.add_argument('--new-tree', required=True, help='build tree kept by build.sh (KEEP_BUILD=1)')
    ap.add_argument('--new-out', required=True)
    ap.add_argument('--repo-out')
    ap.add_argument('--rr-tree')
    ap.add_argument('--rrbc-tree', help='kept build tree of ctnand-rr-bc (R2)')
    ap.add_argument('--mutant-tree', help='new SPL rebuilt with DRAM_CLK and AXP_DCDC2_VOLT changed')
    ap.add_argument('--variant', default='ctnand')
    ap.add_argument('--work', required=True)
    ap.add_argument('--report', required=True)
    ap.add_argument('--inputs', default='', help='text for the report header')
    a = ap.parse_args()
    os.makedirs(a.work, exist_ok=True)
    rep = Report(a.report)
    T, N, O = a.proven_tree, a.new_tree, a.new_out

    check_provenance(rep, a, a.work)
    check_rebuild(rep, a)
    check_new_build(rep, a, a.work)
    pcfg, ncfg = parse_config(os.path.join(T, '.config')), parse_config(os.path.join(N, '.config'))
    check_config(rep, pcfg, ncfg)
    check_defines(rep, T, N, pcfg, ncfg)
    check_dtb(rep, os.path.join(T, 'dts/dt.dtb'), os.path.join(O, 'u-boot.dtb'), pcfg, ncfg, a.work, T)
    pspl, nspl = elfcmp.Elf(os.path.join(T, 'spl/u-boot-spl'), T), elfcmp.Elf(os.path.join(N, 'spl/u-boot-spl'), N)
    _it, spl_res = check_spl_code(rep, pspl, nspl)
    stack_check(rep, pspl, nspl, pcfg, ncfg)
    check_proper_code(rep, elfcmp.Elf(os.path.join(T, 'u-boot'), T), elfcmp.Elf(os.path.join(N, 'u-boot'), N))
    check_nand_loader(rep, pspl, nspl, pcfg, ncfg, spl_res, T, N,
                      [('proven ct4 (deb, block 4 on the boards)' if a.proven_deb_dir else
                        'proven ct4 (rebuilt)', a.proven_img),
                       ('new %s u-boot.img' % a.variant, os.path.join(O, 'u-boot.img'))])
    check_sizes(rep, {'spl': os.path.join(T, 'spl/u-boot-spl.bin'), 'sunxi': os.path.join(T, 'spl/sunxi-spl.bin'),
                      'img': a.proven_img},
                {'spl': os.path.join(O, 'u-boot-spl.bin'), 'sunxi': os.path.join(O, 'sunxi-spl.bin'),
                 'img': os.path.join(O, 'u-boot.img')}, pcfg, ncfg)
    check_rr(rep, a, nspl, ncfg)
    check_rrbc(rep, a)
    check_sensitivity(rep, nspl, a.mutant_tree)

    worst = max((i.status for i in rep.items), key=lambda s: RANK[s])
    order = ['P1', 'P2', 'P3', 'T1', 'C1', 'C2', 'D1', 'M1', 'M2', 'M3', 'L1', 'S1', 'R1', 'R2']
    rep.items.sort(key=lambda i: order.index(i.ident))
    out = ['# Hardware-init equivalence: proven U-Boot (ct4) vs ctnand U-Boot', '',
           'Generated by `tests/equivalence/hwinit/run.sh`; method and conclusions: README.md.', '']
    if a.inputs:
        out += ['```', a.inputs.strip(), '```', '']
    out += ['**Overall: %s**' % worst, '',
            '| item | check | result | summary |', '|---|---|---|---|']
    out += ['| %s | %s | **%s** | %s |' % (i.ident, i.title, i.status, i.summary) for i in rep.items]
    for i in rep.items:
        out += ['', '## %s %s — %s' % (i.ident, i.title, i.status), '', i.summary, ''] + i.lines
    out += ['', 'Detail files: config.txt, defines.txt, dtb.txt, spl-symbols.txt, spl-diffs.txt, stack.txt, '
            'proper-hw-symbols.txt, proper-diffs.txt, proper-other.txt, nand-loader.txt.']
    rep.detail('REPORT.md', '\n'.join(out))
    rep.detail('summary.txt', '\n'.join('%-4s %-16s %s' % (i.ident, i.status, i.title) for i in rep.items) +
               '\nOVERALL %s' % worst)
    print(''.join(l for l in open(os.path.join(a.report, 'summary.txt')) if not l.startswith('#')), end='')
    return 0 if RANK[worst] <= RANK[EXP] else 1


if __name__ == '__main__':
    sys.exit(main())

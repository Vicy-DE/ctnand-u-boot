# SPDX-License-Identifier: GPL-2.0-or-later
"""
Constants and tables read out of the real sources and build outputs, so
that no number in the comparison is typed in by hand.
"""
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'tools'))
import extract_c  # noqa: E402

REPO = os.environ.get('REPO', os.path.abspath(os.path.join(HERE, '../../..')))
DL = os.environ.get('DL') or os.path.join(REPO, 'dl')
# generated files: the unpacked and patched U-Boot, the model libraries
WORK = os.environ.get('FORMAT_WORK') or os.path.join(
    os.environ.get('TEST_WORK') or os.path.join(REPO, 'tests', 'work'), 'equivalence-format')
UBOOT = os.path.join(WORK, 'uboot')
LINUX = os.environ.get('LINUX') or os.path.join(DL, 'linux-6.12')
BSP = os.environ.get('BSP') or os.path.join(DL, 'sunxi-nand-v12')
CTNAND_OUT = os.environ.get('CTNAND_OUT') or os.path.join(
    os.environ.get('OUT') or os.path.join(REPO, 'out'), 'ctnand')
CTNAND_DTBO = os.environ.get('CTNAND_DTBO') or os.path.join(DL, 'ctnand-dt/ctnand.dtbo')

# Optional, not public: the SPL binary that booted the boards and the boot0
# image the image builder made from it in July 2026. PROVEN_DIR is the
# author's archive of the proven binaries (see ../README.md).
_PROVEN_DIR = os.environ.get('PROVEN_DIR') or ''
PROVEN_SPL = os.environ.get('PROVEN_SPL') or (
    os.path.join(_PROVEN_DIR, 'scratch/uboot-split/spl-hwinit-nand-2023.bin') if _PROVEN_DIR else '')
JULY_BOOTPAGES = os.environ.get('JULY_BOOTPAGES') or (
    os.path.join(_PROVEN_DIR, 'scratch/uboot-split/spl-hwinit-nand-2023-bootpages.img') if _PROVEN_DIR else '')
HAVE_PROVEN_SPL = bool(PROVEN_SPL) and os.path.exists(PROVEN_SPL)
# The boot0 comparisons (D2, D3, D5, E, R5) write one SPL image with both
# writers. Without the proven binary they use the SPL of this build; what
# they compare, the two writers, does not depend on the payload.
BOOT0_SPL = PROVEN_SPL if HAVE_PROVEN_SPL else os.path.join(CTNAND_OUT, 'sunxi-spl.bin')
BOOT0_SPL_NAME = 'proven SPL' if HAVE_PROVEN_SPL else 'ctnand SPL (stand-in for the proven SPL, which is not public)'


def _patch(pattern):
    """A patch of the base series by the fixed part of its file name."""
    import glob
    hits = glob.glob(os.path.join(REPO, 'patches', '[0-9]*-' + pattern + '*.patch'))
    if len(hits) != 1:
        raise SystemExit('expected one patch matching %r in patches/, found %d' % (pattern, len(hits)))
    return hits[0]


P = {
    'spl': os.path.join(UBOOT, 'drivers/mtd/nand/raw/sunxi_nand_spl.c'),
    'uboot': os.path.join(UBOOT, 'drivers/mtd/nand/raw/sunxi_nand.c'),
    'uboot_ids': os.path.join(UBOOT, 'drivers/mtd/nand/raw/nand_ids.c'),
    'uboot_bbt': os.path.join(UBOOT, 'drivers/mtd/nand/raw/nand_bbt.c'),
    'builder': os.path.join(UBOOT, 'tools/sunxi-spl-image-builder.c'),
    'makefile_spl': os.path.join(UBOOT, 'scripts/Makefile.spl'),
    'egon': os.path.join(UBOOT, 'tools/sunxi_egon.c'),
    'linux': os.path.join(LINUX, 'drivers/mtd/nand/raw/sunxi_nand.c'),
    'linux_ids': os.path.join(LINUX, 'drivers/mtd/nand/raw/nand_ids.c'),
    'linux_bbt': os.path.join(LINUX, 'drivers/mtd/nand/raw/nand_bbt.c'),
    'linux_a20_dtsi': os.path.join(LINUX, 'arch/arm/boot/dts/allwinner/sun7i-a20.dtsi'),
    'bsp_seed': os.path.join(BSP, 'lib/src/physic/nand_simple_r.c'),
    'bsp_ids': os.path.join(BSP, 'lib/src/scan/nand_id.c'),
    'bsp_nfc_w': os.path.join(BSP, 'lib/src/nfc/nfc_w.c'),
    'bsp_simple_w': os.path.join(BSP, 'lib/src/physic/nand_simple_w.c'),
    'p1': _patch('ARM-dts-sun7i-cubietruck-enable-NAND'),
    'build_sh': os.path.join(REPO, 'build.sh'),
    'ctnand_config': os.path.join(CTNAND_OUT, '.config'),
}


def rel(path):
    """Short name of a source path for evidence strings."""
    for base, name in ((UBOOT, 'u-boot-2023.01'), (LINUX, 'linux-6.12'),
                       (BSP, 'bsp-v12'), (REPO, '')):
        if path.startswith(base + '/'):
            return (name + '/' if name else '') + path[len(base) + 1:]
    return os.path.basename(path)


def read(path):
    return open(path, encoding='utf-8', errors='replace').read()


def definition(path, name):
    src = read(path)
    clean = extract_c.blank_comments(src)
    depth = extract_c.depth_map(clean)
    r = extract_c.find_definition(src, clean, depth, name)
    if not r:
        raise KeyError('%s: %s' % (path, name))
    return src[r[0]:r[1]], src.count('\n', 0, r[0]) + 1


def c_table(path, name):
    """Numbers of an initialised C array, and the line it starts on."""
    text, line = definition(path, name)
    body = extract_c.blank_comments(text)
    body = body[body.index('{') + 1:body.rindex('}')]
    return [int(x, 0) for x in re.findall(r'0x[0-9a-fA-F]+|\b\d+\b', body)], line


def lfsr_step(state, count):
    state &= 0x7fff
    for _ in range(count):
        state = ((state >> 1) | (((state ^ (state >> 1)) & 1) << 14)) & 0x7fff
    return state


def seed_tables():
    t = {}
    t['BSP random_seed[] (nand_simple_r.c)'] = c_table(P['bsp_seed'], 'random_seed')
    t['SPL random_seed[] (sunxi_nand_spl.c)'] = c_table(P['spl'], 'random_seed')
    t['U-Boot sunxi_nfc_randomizer_page_seeds[]'] = c_table(P['uboot'], 'sunxi_nfc_randomizer_page_seeds')
    t['Linux sunxi_nfc_randomizer_page_seeds[]'] = c_table(P['linux'], 'sunxi_nfc_randomizer_page_seeds')
    t['image builder default_scrambler_seeds[]'] = c_table(P['builder'], 'default_scrambler_seeds')
    return t


def ecc_seed_tables():
    return {
        'linux1024': c_table(P['linux'], 'sunxi_nfc_randomizer_ecc1024_seeds'),
        'linux512': c_table(P['linux'], 'sunxi_nfc_randomizer_ecc512_seeds'),
        'uboot1024': c_table(P['uboot'], 'sunxi_nfc_randomizer_ecc1024_seeds'),
    }


def boot0_seeds():
    """Seed of the boot0 writers: image builder table and BSP literal."""
    b, line_b = c_table(P['builder'], 'brom_scrambler_seeds')
    src = read(P['bsp_simple_w'])
    text, line = definition(P['bsp_simple_w'], '_write_signle_page_1K')
    m = re.search(r'random_seed\s*=\s*(0x[0-9a-fA-F]+)', text)
    off = text[:m.start()].count('\n')
    return b[0], line_b, int(m.group(1), 16), line + off


def nand_ids_entry(path, name='H27UCG8T2ATR-BC'):
    src = read(path)
    i = src.index('"' + name)
    j = src.index('},', src.index('NAND_ECC_INFO', i)) + 1
    e = src[i:j]
    ids = [int(x, 16) for x in re.search(r'\.id\s*=\s*\{([^}]*)\}', e).group(1).replace(' ', '').split(',')]
    rest = e[e.index('}', e.index('.id')) + 1:]
    rest = rest[rest.index('}') + 1:]
    fields = [f.strip() for f in rest.split(',')]
    while fields and not fields[0]:
        fields.pop(0)
    # pagesize, chipsize, erasesize, options, id_len, oobsize, ECC info
    ecc = re.search(r'NAND_ECC_INFO\((\d+),\s*SZ_(\d+)K\)', e)
    line = src.count('\n', 0, i) + 1
    return {
        'id': ids,
        'pagesize': fields[0],
        'erasesize': fields[2],
        'options': fields[3],
        'need_scrambling': 'NAND_NEED_SCRAMBLING' in fields[3],
        'oobsize': int(fields[5]),
        'ecc_strength': int(ecc.group(1)),
        'ecc_step': int(ecc.group(2)) * 1024,
        'line': line,
    }


def bsp_chip_row():
    src = read(P['bsp_ids'])
    lines = src.split('\n')
    for n, l in enumerate(lines):
        if re.search(r'\{\s*0xad,\s*0xde,\s*0x94,\s*0xda,\s*0x74', l):
            hdr = None
            for k in range(n, 0, -1):
                if 'NAND_CHIP_ID' in lines[k] and 'EccMode' in lines[k]:
                    hdr = lines[k].replace('//', '').split()
                    break
            vals = l[l.index('}') + 1:].split('}')[0]
            vals = [v.strip() for v in vals.split(',') if v.strip()]
            cols = hdr[1:]
            row = dict(zip(cols, vals))
            return {k: (int(v, 0) if re.fullmatch(r'0x[0-9a-fA-F]+|\d+', v) else v)
                    for k, v in row.items()}, n + 1, l.split('//')[-1].strip()
    raise KeyError('BSP chip row')


def p1_ecc():
    s = read(P['p1'])
    st = int(re.search(r'nand-ecc-strength\s*=\s*<(\d+)>', s).group(1))
    sz = int(re.search(r'nand-ecc-step-size\s*=\s*<(\d+)>', s).group(1))
    return st, sz, 'nand-on-flash-bbt' in s


def overlay_ecc():
    dts = subprocess.run(['dtc', '-q', '-I', 'dtb', '-O', 'dts', CTNAND_DTBO],
                         capture_output=True, text=True, check=True).stdout
    st = int(re.search(r'nand-ecc-strength\s*=\s*<(0x[0-9a-f]+|\d+)>', dts).group(1), 0)
    sz = int(re.search(r'nand-ecc-step-size\s*=\s*<(0x[0-9a-f]+|\d+)>', dts).group(1), 0)
    return st, sz, 'nand-on-flash-bbt' in dts, 'nand-ecc-engine' in dts


def a20_dma():
    s = read(P['linux_a20_dtsi'])
    i = s.index('nand-controller@1c03000')
    node = s[i:s.index('};', i)]
    return 'dmas' in node and 'rxtx' in node


def kconfig(path=None):
    cfg = {}
    for l in read(path or P['ctnand_config']).split('\n'):
        m = re.match(r'(CONFIG_\w+)=(.*)', l)
        if m:
            cfg[m.group(1)] = m.group(2).strip('"')
    return cfg


def builder_args():
    """The image builder command line of scripts/Makefile.spl with the
    values of the ctnand build's .config."""
    mk = read(P['makefile_spl'])
    m = re.search(r'cmd_sunxi_spl_image_builder\s*=\s*\$\(objtree\)/tools/sunxi-spl-image-builder((?:.|\n)*?)\$<', mk)
    tmpl = m.group(1).replace('\\\n', ' ')
    cfg = kconfig()
    args = []
    for tok in tmpl.split():
        tok = re.sub(r'\$\((CONFIG_\w+)\)', lambda x: cfg[x.group(1)], tok)
        args.append(tok)
    line = mk.count('\n', 0, m.start()) + 1
    return args, line


def source_date_epoch():
    s = read(P['build_sh'])
    return re.search(r'SOURCE_DATE_EPOCH:-(\d+)', s).group(1)


def bbt_descriptors(path):
    """The no-OOB BBT descriptors and patterns of nand_bbt.c, normalised."""
    out = {}
    for name in ('bbt_pattern', 'mirror_pattern', 'bbt_main_no_oob_descr',
                 'bbt_mirror_no_oob_descr'):
        text, line = definition(path, name)
        body = text[text.index('=') + 1:]
        body = re.sub(r'/\*.*?\*/', ' ', body, flags=re.S)
        body = re.sub(r'\s+', ' ', body).strip()
        out[name] = body
    return out


def bsp_boot0_write_config():
    """ECC mode and layout flag that NFC_Write_1K() programs (nfc_w.c)."""
    text, line = definition(P['bsp_nfc_w'], 'NFC_Write_1K')
    mode = int(re.search(r'\(0x([0-9a-f]+)<<12\)', text).group(1), 16)
    seq = 'cfg |= 0x1<<25;' in text
    sectors = re.search(r'NFC_REG_SECTOR_NUM,\s*([^)]*)\)', text).group(1)
    return mode, seq, sectors.strip(), line


def egon_checksum_ok(img):
    """eGON.BT0 check as in tools/sunxi_egon.c (egon_verify_header): the
    32-bit sum of the image with the checksum field replaced by the stamp
    0x5F0A6C39 equals the stored checksum."""
    import struct
    if img[4:12] != b'eGON.BT0':
        return False, 'no eGON.BT0 magic'
    csum, length = struct.unpack('<II', img[12:20])
    if length > len(img) or length % 4:
        return False, 'bad length %d' % length
    words = list(struct.unpack('<%dI' % (length // 4), img[:length]))
    words[3] = 0x5F0A6C39
    s = sum(words) & 0xffffffff
    return s == csum, 'length %d, checksum %#010x, computed %#010x' % (length, csum, s)

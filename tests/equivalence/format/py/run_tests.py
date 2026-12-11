#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""
On-flash page format equivalence of the proven (BSP) and the new
(Linux sunxi_nand / U-Boot 2023.01 / image builder) Cubietruck NAND stack,
run on the NFC model (csrc/nfcsim.c) with the drivers' own code.

Classes: PASS, DIFFERENT-BUT-FUNCTIONAL, FAIL; INFO rows only report; SKIP
rows need an input that is not there (the reason is in the row).
Output: a line per comparison on stdout; summary.md (table) and details.txt
(evidence) in the work directory, and with --record also in results/.
Exit status: 1 if any row is FAIL.
"""
import json
import os
import random
import shutil
import subprocess
import sys
import time
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sources as S  # noqa: E402
import sim  # noqa: E402
from sim import PAGE, OOB, RAW, PPB  # noqa: E402

HERE = S.HERE
WORK = S.WORK
RES = os.path.join(WORK, 'results')
RECORD = os.path.join(HERE, 'results')
rows = []
details = []


def log(*a):
    s = ' '.join(str(x) for x in a)
    details.append(s)


def row(tid, item, must, cls, bsp, evidence):
    rows.append((tid, item, must, cls, bsp, evidence))
    print('%-26s %-5s %s -- %s' % (cls, tid, item, evidence))
    log('[%s] %s: %s | BSP byte-equal: %s | %s' % (tid, cls, item, bsp, evidence))


# ------------------------------------------------------------ configuration

IDS_L = S.nand_ids_entry(S.P['linux_ids'])
IDS_U = S.nand_ids_entry(S.P['uboot_ids'])
BSP_ROW, BSP_ROW_LINE, BSP_ROW_NAME = S.bsp_chip_row()
P1_STRENGTH, P1_STEP, P1_BBT = S.p1_ecc()
OV_STRENGTH, OV_STEP, OV_BBT, OV_ENGINE = S.overlay_ecc()
A20_DMA = S.a20_dma()
STRENGTHS = [16, 24, 28, 32, 40, 48, 56, 60, 64]
ID2 = IDS_L['id'][2]
NORMAL_PAGES = [0, 1, 127, 128, 255]
NORMAL_BLOCKS = [4, 6, 12, 188]


def init_all(use_dma=1):
    sim.flash_reset()
    lx = sim.linux_init(int(IDS_L['need_scrambling']), OV_STRENGTH, OV_STEP, ID2, use_dma)
    ub = sim.uboot_init(int(IDS_U['need_scrambling']), P1_STRENGTH, P1_STEP, ID2)
    bs = sim.bsp_init(BSP_ROW['SecCnt'], BSP_ROW['PagCnt'], BSP_ROW['BlkCnt'],
                      BSP_ROW['OpOpt'], BSP_ROW['EccMode'])
    return lx, ub, bs


def rnd_page(seed, n=PAGE):
    r = random.Random(seed)
    return bytes(r.getrandbits(8) for _ in range(n))


def regions_normal(eb=70):
    """Byte regions of a normal 8 KiB page (40 bit / 1 KiB, 8 steps)."""
    reg = [('data', 0, PAGE)]
    for i in range(8):
        o = PAGE + i * (4 + eb)
        if i == 0:
            reg += [('bbm0-1', o, o + 2), ('user0b2-3', o + 2, o + 4)]
        else:
            reg.append(('user%d' % i, o, o + 4))
        reg.append(('parity%d' % i, o + 4, o + 4 + eb))
    reg.append(('extra-oob', PAGE + 8 * (4 + eb), RAW))
    return reg


def region_diff(a, b, regions):
    out = []
    for name, s, e in regions:
        n = sum(1 for i in range(s, e) if a[i] != b[i])
        if n:
            out.append('%s:%d/%d' % (name, n, e - s))
    return out


def write_linux_file(block, data):
    """mtd write of a file from the start of a block, 0xff-padded pages."""
    npages = (len(data) + PAGE - 1) // PAGE
    data = data + b'\xff' * (npages * PAGE - len(data))
    for b in range(block, block + (npages - 1) // PPB + 1):
        sim.flash_erase_block(b)
    for p in range(npages):
        r = sim.linux_write_page(block * PPB + p, data[p * PAGE:(p + 1) * PAGE])
        assert r == 0
    return npages


# ===================================================================== F0

def test_model():
    tabs = S.seed_tables()
    ref = None
    lines = []
    ok = True
    for name, (vals, line) in tabs.items():
        lines.append('%s:%d' % (name, line))
        if ref is None:
            ref = vals
        ok &= vals == ref and len(vals) == 128
    row('F0.1', 'page seed tables: BSP, SPL, U-Boot, Linux, image builder', 'yes',
        'PASS' if ok else 'FAIL', 'yes' if ok else 'no',
        '5 tables of 128 seeds identical (%s)' % '; '.join(
            '%s line %d' % (k.split(' (')[0], v[1]) for k, v in tabs.items()))

    et = S.ecc_seed_tables()
    page = ref
    ok1024 = all(et['linux1024'][0][i] == S.lfsr_step(page[i], 1024 * 8 + 15) for i in range(128))
    ok512 = all(et['linux512'][0][i] == S.lfsr_step(page[i], 512 * 8 + 15) for i in range(128))
    oku = et['uboot1024'][0] == et['linux1024'][0]
    ok = ok1024 and ok512 and oku
    row('F0.2', 'OOB scrambler state = step(page seed, 8*step+15) (model rule)', 'yes',
        'PASS' if ok else 'FAIL', 'n/a',
        'Linux ecc1024/ecc512 seed tables (sunxi_nand.c:%d/%d) recomputed from the page '
        'seeds; U-Boot ecc1024 table identical' % (et['linux1024'][1], et['linux512'][1]))

    # model page command vs. the independent image-builder implementation
    init_all()
    data = rnd_page(0xF03, 2 * PAGE)
    src = os.path.join(WORK, 'f03.bin')
    dst = os.path.join(WORK, 'f03-builder.bin')
    open(src, 'wb').write(data)
    subprocess.run([os.path.join(WORK, 'sunxi-spl-image-builder'), '-c', '40/1024',
                    '-p', str(PAGE), '-o', str(OOB), '-e', str(PAGE * PPB), '-s', src, dst],
                   check=True)
    img = open(dst, 'rb').read()
    sim.bsp_erase(4)
    diffs = []
    for p in range(2):
        sim.bsp_write(4, p, data[p * PAGE:(p + 1) * PAGE], 0)
        raw = sim.get_page(4 * PPB + p)[0]
        diffs.append(region_diff(raw, img[p * RAW:(p + 1) * RAW], regions_normal()))
    expect = all(d and set(x.split(':')[0] for x in d) <= {'bbm0-1', 'extra-oob'}
                 for d in diffs)
    row('F0.3', 'model ECC+scrambler+layout vs image builder (normal mode, 40/1024)', 'yes',
        'PASS' if expect else 'FAIL', 'n/a',
        'BSP page command on the model vs sunxi-spl-image-builder -c 40/1024 -s (independent C '
        'implementation of scrambler, BCH and layout), pages 0-1: data, all user bytes and all '
        'parity byte-identical; differ only in raw OOB[0:2] (the builder overwrites them with ff '
        'after computing the parity) and the extra OOB (builder scrambles ff into it): %s' % diffs)

    # the ctnand build's boot0 image is reproduced by this builder + args
    args, line = S.builder_args()
    sde = S.source_date_epoch()
    out = os.path.join(WORK, 'ctnand-spl-with-ecc.bin')
    env = dict(os.environ, SOURCE_DATE_EPOCH=sde)
    subprocess.run([os.path.join(WORK, 'sunxi-spl-image-builder')] + args +
                   [os.path.join(S.CTNAND_OUT, 'sunxi-spl.bin'), out], check=True, env=env)
    same = open(out, 'rb').read() == open(os.path.join(S.CTNAND_OUT, 'sunxi-spl-with-ecc.bin'), 'rb').read()
    row('F0.4', 'image builder + Makefile.spl args reproduce out/ctnand/sunxi-spl-with-ecc.bin',
        'yes', 'PASS' if same else 'FAIL', 'n/a',
        'args %s (scripts/Makefile.spl:%d with out/ctnand/.config), SOURCE_DATE_EPOCH=%s '
        '(build.sh): %s' % (' '.join(args), line, sde, 'byte-identical' if same else 'DIFFERENT'))

    # Linux DMA (page command) and PIO (chunk commands) program the same bytes
    raws = {}
    for dma in (1, 0):
        init_all(use_dma=dma)
        for p in NORMAL_PAGES:
            sim.linux_write_page(4 * PPB + p, rnd_page(p))
        raws[dma] = [sim.get_page(4 * PPB + p)[0] for p in NORMAL_PAGES]
    ok = raws[0] == raws[1]
    row('F0.5', 'Linux DMA page command vs PIO chunk path: same raw pages', 'yes',
        'PASS' if ok else 'FAIL', 'n/a',
        'sunxi_nfc_hw_ecc_write_page_dma() vs sunxi_nfc_hw_ecc_write_page(), pages %s' % NORMAL_PAGES)


# ====================================================================== A

def test_normal_format():
    lx, ub, bs = init_all()
    eb = lx[2]
    log('Linux ecc_ctl %#x ecc.bytes %d bbm flags %#x; U-Boot mode %d bytes %d lastpage %s'
        % (lx[1], lx[2], lx[3], ub[1], ub[2], ub[3]))
    # parameters
    mode_l = (lx[1] >> 12) & 0xf
    params = [
        ('seed', 'random_seed[page % 128] (_cal_random_seed, page in block)',
         'page_seeds[page % min(256,128)] (sunxi_nfc_randomizer_state, absolute page)',
         'same: 256 pages/block is a multiple of 128'),
        ('ECC', 'mode %d = %d bit, 1024 B (nand_id.c:%d EccMode of %s)' %
         (BSP_ROW['EccMode'], STRENGTHS[BSP_ROW['EccMode']], BSP_ROW_LINE, BSP_ROW_NAME),
         'mode %d = %d bit, 1024 B (ctnand.dtbo nand-ecc-strength %d / step %d)' %
         (mode_l, STRENGTHS[mode_l], OV_STRENGTH, OV_STEP), 'same'),
        ('layout', 'NFC_PAGE_OP, no NFC_SEQ: data i*1024, OOB 8192+i*74',
         'page command (DMA) / chunks at oob_off = writesize + i*(bytes+4)', 'same (non-syndrome)'),
        ('user data', 'oobbuf NULL -> ff ff ff ff in every step (ct_wfile)',
         'oob_poi = ff; step 0 bytes 0-1 XORed with the BBM scrambler state '
         '(sunxi_nfc_hw_ecc_set_prot_oob_bytes)', 'DIFFERENT: bytes 0-1 of step 0'),
        ('extra OOB 592-639', 'not programmed (ff)', 'written scrambled (write_extra_oob, NAND_NEED_SCRAMBLING)',
         'DIFFERENT'),
    ]
    for p in params:
        log('  param %-18s BSP: %s | Linux: %s | %s' % p)
    total = {}
    data_equal = True
    for blk in NORMAL_BLOCKS:
        sim.flash_erase_block(blk)
        sim.flash_erase_block(blk + 1)
        for p in NORMAL_PAGES:
            d = rnd_page(blk * 1000 + p)
            sim.linux_write_page(blk * PPB + p, d)
            sim.bsp_write(blk + 1, p, d, 0)
        for p in NORMAL_PAGES:
            a = sim.get_page(blk * PPB + p)[0]
            b = sim.get_page((blk + 1) * PPB + p)[0]
            # the BSP copy sits in the next block: the seed depends on page % 128 only
            d = region_diff(a, b, regions_normal(eb))
            log('  block %d page %3d (seed %#06x): Linux vs BSP differ in %s' %
                (blk, p, sim.bsp_seed(p), d))
            data_equal &= not any(x.startswith('data') for x in d)
            for x in d:
                k = x.split(':')[0]
                total[k] = total.get(k, 0) + 1
    regions = sorted(total)
    ok_params = mode_l == BSP_ROW['EccMode'] and P1_STRENGTH == OV_STRENGTH
    cls = 'DIFFERENT-BUT-FUNCTIONAL' if data_equal and set(regions) <= {
        'bbm0-1', 'parity0', 'extra-oob'} and ok_params else 'FAIL'
    row('A', 'normal page: BSP PHY_SimpleWrite vs Linux sunxi_nand (40/1024, scrambling)',
        'no (informative)', cls, 'no',
        'blocks %s x pages %s: data area, seeds, ECC mode %d, interleaving, user bytes 2-3 of '
        'step 0 and steps 1-7 byte-identical; differences only in %s (pages affected: %s). '
        'Cause: Linux pre-scrambles the BBM so raw OOB[0:2] = ff ff, which changes step-0 parity; '
        'Linux also fills OOB 592-639' % (NORMAL_BLOCKS, NORMAL_PAGES, mode_l, regions, total))


# ====================================================================== B

def uboot_img():
    return open(os.path.join(S.CTNAND_OUT, 'u-boot.img'), 'rb').read()


def spl_check(tag, expect_copy, image):
    r, img, logline = sim.spl_boot()
    ok = r == expect_copy and img == image
    log('  SPL %s: copy=%d match=%s; %s' % (tag, r, img == image, logline))
    return ok, r, logline


def test_spl():
    image = uboot_img()
    res = []
    for dma in (1, 0):
        init_all(use_dma=dma)
        n = write_linux_file(4, image)
        write_linux_file(6, image)
        ok, r, l = spl_check('Linux-%s' % ('DMA' if dma else 'PIO'), 0, image)
        res.append(ok)
    row('B1', 'SPL (sunxi_nand_spl.c + P2) loads Linux-written U-Boot copy A', 'yes',
        'PASS' if all(res) else 'FAIL', 'no (see A)',
        'u-boot.img %d B = %d pages at 0x800000 and 0xC00000, written by Linux DMA and by PIO; '
        'autodetect + legacy header CRC + P2 data CRC OK, loaded bytes == u-boot.img' %
        (len(image), n))

    init_all()
    sim.bsp_wfile(4, image, 0)
    sim.bsp_wfile(6, image, 0)
    ok, r, l = spl_check('BSP-control', 0, image)
    row('B2', 'control: SPL loads BSP-written (wfilen) U-Boot (proven on hardware)', 'yes',
        'PASS' if ok else 'FAIL', 'n/a', 'ct_wfile(normal) model of nfd/nand_blk.c; %s' % l)

    # whole layout, so that the SPL's probes with 2K/4K/16K page guesses hit
    # real neighbours: boot0 in 0-3, FIT slot A over block 16, UBI at 188
    init_all()
    full_layout()
    ok, r, l = spl_check('full-layout', 0, image)
    row('B3', 'SPL on a full ctnand layout (probe reads hit FIT/bootenv/boot0 blocks)', 'yes',
        'PASS' if ok else 'FAIL', 'n/a', l)


def full_layout():
    """ctnand-mlc-1 layout written the new way."""
    image = uboot_img()
    builder_raw_boot0(range(4))
    write_linux_file(4, image)
    write_linux_file(6, image)
    # FIT slot A from block 12, 10 MiB (covers block 16 page 0 = the SPL's 2K-page probe)
    r = random.Random(0xF17)
    for blk in range(12, 17):
        sim.flash_erase_block(blk)
        for p in range(0, PPB, 51):          # a sample of pages per block
            sim.linux_write_page(blk * PPB + p, bytes(r.getrandbits(8) for _ in range(PAGE)))
    for p in range(3):
        sim.linux_write_page(188 * PPB + p, ubi_page(p))


def ubi_page(p):
    r = random.Random(1880 + p)
    if p == 0:
        return b'UBI#\x01' + bytes(r.getrandbits(8) for _ in range(59)) + b'\xff' * (PAGE - 64)
    if p == 1:
        return b'UBI!\x01' + bytes(r.getrandbits(8) for _ in range(59)) + b'\xff' * (PAGE - 64)
    return bytes(r.getrandbits(8) for _ in range(PAGE))


# ====================================================================== C

def test_uboot():
    init_all()
    bad = []
    n = 0
    pages = []
    for blk in NORMAL_BLOCKS:
        sim.flash_erase_block(blk)
        for p in NORMAL_PAGES:
            if blk == 188 and p < 2:
                d = ubi_page(p)
            elif p == 127:
                d = b'\xff' * PAGE                      # all-ff data, written
            elif p == 128:
                d = b'\x00' * PAGE
            else:
                d = rnd_page(blk * 7 + p)
            sim.linux_write_page(blk * PPB + p, d)
            pages.append((blk * PPB + p, d))
    for pg, d in pages:
        r, data, oob, bf = sim.uboot_read_page(pg)
        n += 1
        if r or data != d or oob[:4] != b'\xff' * 4:
            bad.append((pg, r, data == d, oob[:4].hex()))
    row('C1', 'U-Boot sunxi_nand reads Linux-written pages (UBI, FIT, U-Boot copies)', 'yes',
        'PASS' if not bad else 'FAIL', 'no (see A)',
        '%d pages (blocks %s x pages %s; random, UBI EC/VID header, all-ff and all-00 data): '
        'data identical, 0 ECC errors, OOB bytes 0-3 (BBM + free bytes) read back ff ff ff ff%s'
        % (n, NORMAL_BLOCKS, NORMAL_PAGES, '; failures %s' % bad if bad else ''))

    # erased page and on-flash BBT page
    r, data, oob, bf = sim.uboot_read_page(300 * PPB + 5)
    er_ok = r == 0 and data == b'\xff' * PAGE
    bbt = bytearray(b'\xff' * PAGE)
    bbt[0:4] = b'Bbt0'
    bbt[4] = 1
    bbt[5 + 100 // 4] &= ~(3 << ((100 % 4) * 2)) & 0xff       # block 100 marked bad
    sim.linux_write_page(4095 * PPB, bytes(bbt))
    r2, data2, oob2, bf2 = sim.uboot_read_page(4095 * PPB)
    du = S.bbt_descriptors(S.P['uboot_bbt'])
    dl = S.bbt_descriptors(S.P['linux_bbt'])
    ok = er_ok and r2 == 0 and data2 == bytes(bbt) and du == dl
    row('C2', 'erased page and Linux BBT page (NO_OOB, block 4095) read by U-Boot', 'yes',
        'PASS' if ok else 'FAIL', 'n/a',
        'erased page -> all ff, ret %d; BBT page decoded intact (ret %d); bbt_pattern/'
        'mirror_pattern/bbt_*_no_oob_descr identical in both nand_bbt.c: %s; both drivers set '
        'NAND_BBT_NO_OOB with on-flash BBT; P1 nand-on-flash-bbt=%s, overlay=%s' %
        (r, r2, du == dl, P1_BBT, OV_BBT))

    # partial-page reads (read_subpage): UBI EC/VID headers, FIT header, mid-page
    init_all()
    sub = []
    for p in range(3):
        sim.linux_write_page(188 * PPB + p, ubi_page(p))
    fit0 = rnd_page(0xF1)
    sim.linux_write_page(12 * PPB, fit0)
    cases = [(188 * PPB, 0, 64, ubi_page(0)), (188 * PPB + 1, 0, 64, ubi_page(1)),
             (188 * PPB + 2, 0, 4096, ubi_page(2)), (12 * PPB, 0, 40, fit0),
             (12 * PPB, 3000, 2000, fit0), (12 * PPB, 7168, 1024, fit0)]
    for pg, col, ln, d in cases:
        r, out, bf = sim.uboot_read_subpage(pg, col, ln)
        sub.append(r == 0 and out == d[col:col + ln])
    pg = 12 * PPB + 9
    d = rnd_page(0xF2)
    sim.linux_write_page(pg, d)
    sim.inject(pg, 48, random.Random(9), steps=[3])
    r_bad, out, bf = sim.uboot_read_subpage(pg, 3000, 1500)   # steps 2-4
    r_ok, out2, bf2 = sim.uboot_read_subpage(pg, 0, 1024)     # step 0 only
    ok = all(sub) and r_bad != 0 and r_ok == 0 and out2 == d[:1024]
    row('C4', 'U-Boot partial-page reads (ecc.read_subpage) of Linux pages', 'yes',
        'PASS' if ok else 'FAIL', 'n/a',
        '%d reads (UBI EC/VID header 64 B, 4 KiB UBI data, FIT header 40 B, mid-page, last step): '
        'all intact; with step 3 uncorrectable, a read over steps 2-4 returns %d and a read of '
        'step 0 alone still succeeds' % (len(cases), r_bad))

    init_all()
    image = uboot_img()
    sim.bsp_wfile(4, image[:3 * PAGE], 0)
    ok = True
    for p in range(3):
        r, data, oob, bf = sim.uboot_read_page(4 * PPB + p)
        ok &= r == 0 and data == image[p * PAGE:(p + 1) * PAGE]
        log('  U-Boot reads BSP page %d: ret %d data ok %s OOB[0:4] %s' % (p, r, data == image[p * PAGE:(p + 1) * PAGE], oob[:4].hex()))
    row('C3', 'control: U-Boot reads BSP-written pages (proven on hardware)', 'yes',
        'PASS' if ok else 'FAIL', 'n/a',
        'data and ECC fine; the OOB view shows non-ff BBM bytes (descrambled ff XOR BBM state), see E')


# ====================================================================== D

def builder_boot0_image():
    args, line = S.builder_args()
    out = os.path.join(WORK, 'proven-spl-with-ecc.bin')
    env = dict(os.environ, SOURCE_DATE_EPOCH=S.source_date_epoch())
    subprocess.run([os.path.join(WORK, 'sunxi-spl-image-builder')] + args + [S.BOOT0_SPL, out],
                   check=True, env=env)
    return open(out, 'rb').read(), args


def builder_raw_boot0(blocks):
    img, args = builder_boot0_image()
    for b in blocks:
        sim.flash_erase_block(b)
        for p in range(len(img) // RAW):
            sim.linux_write_page_raw(b * PPB + p, img[p * RAW:(p + 1) * RAW])
    return img


def boot0_regions():
    return [('data0-1023', 0, 1024), ('user1024-1027', 1024, 1028),
            ('parity1028-1139', 1028, 1140), ('filler1140-8191', 1140, PAGE),
            ('bbm8192-8193', PAGE, PAGE + 2), ('oobfiller8194-8831', PAGE + 2, RAW)]


def brom_model_read(block, npages):
    """Read boot0 the way the BSP's boot0 reader does (PHY_SimpleRead_1K:
    page command, NFC_SEQ, 1 x 1 KiB, 64-bit ECC, seed 0x4a80)."""
    out = b''
    rets = []
    for p in range(npages):
        r, d, o = sim.bsp_read_1k(block, p)
        rets.append(r)
        out += d
    return out, rets


def test_boot0():
    spl = open(S.BOOT0_SPL, 'rb').read()
    ck, ckmsg = S.egon_checksum_ok(spl)
    bseed, bline, pseed, pline = S.boot0_seeds()
    mode, seq, sectors, wline = S.bsp_boot0_write_config()
    args, aline = S.builder_args()
    cfg = S.kconfig()
    b_str, b_step = cfg['CONFIG_NAND_SUNXI_SPL_ECC_STRENGTH'], cfg['CONFIG_NAND_SUNXI_SPL_ECC_SIZE']
    usable = cfg['CONFIG_NAND_SUNXI_SPL_USABLE_PAGE_SIZE']
    ok = bseed == pseed and STRENGTHS[mode] == int(b_str) and int(b_step) == 1024 and seq \
        and int(usable) == 1024
    row('D1', 'boot0 parameters: image builder (ctnand args) vs BSP NFC_Write_1K', 'yes',
        'PASS' if ok else 'FAIL', 'n/a',
        'seed %#x (builder brom_scrambler_seeds, line %d) vs %#x (nand_simple_w.c:%d); ECC %s/%s '
        '(.config) vs mode %d = %d bit (nfc_w.c:%d); 1 KiB per page (-u %s) vs SECTOR_NUM %s; '
        'sequential layout data|user|parity (builder -b) vs NFC_SEQ=%s' %
        (bseed, bline, pseed, pline, b_str, b_step, mode, STRENGTHS[mode], wline, usable, sectors, seq))

    init_all()
    for b in range(4):
        sim.bsp_wfile(b, spl, 1)
    bsp_pages = [[sim.get_page(b * PPB + p) for p in range(PPB)] for b in range(4)]
    img = builder_raw_boot0(range(4, 8))      # same flash, blocks 4-7 stand in for 0-3
    new_pages = [[sim.get_page(b * PPB + p) for p in range(PPB)] for b in range(4, 8)]
    nb = [sum(1 for p in blk if not p[1] and p[0] != b'\xff' * RAW) for blk in bsp_pages]
    nn = [sum(1 for p in blk if not p[1] and p[0] != b'\xff' * RAW) for blk in new_pages]
    diffs = {}
    for b in range(4):
        for p in range(24):
            for x in region_diff(bsp_pages[b][p][0], new_pages[b][p][0], boot0_regions()):
                k = x.split(':')[0]
                diffs[k] = diffs.get(k, 0) + 1
    consumed_equal = not any(k.startswith(('data', 'user', 'parity', 'bbm')) for k in diffs)
    rest_erased = all(p[0] == b'\xff' * RAW for blk in bsp_pages + new_pages for p in blk[24:])
    log('  boot0 pages written per block: BSP %s, image builder %s; region diffs over 4x24 pages %s'
        % (nb, nn, diffs))
    row('D2', 'boot0 raw bytes: image builder (raw MTD write) vs BSP _write_signle_page_1K', 'no (informative)',
        'DIFFERENT-BUT-FUNCTIONAL' if consumed_equal and nb == nn and rest_erased else 'FAIL', 'partly',
        '%s %d B (%s): both write pages 0-23 of each block (BSP %s, builder %s), pages '
        '24-255 erased in both. Per page bytes 0-1139 (1 KiB data, 4 user bytes ff, 112 parity) and '
        'raw OOB[0:2]=ff ff identical; differences only in the bytes the BSP leaves unprogrammed and '
        'the builder fills with a pseudo-random filler: %s' %
        (S.BOOT0_SPL_NAME, len(spl), ckmsg, nb, nn, diffs))

    rb_bsp = [brom_model_read(b, 24) for b in range(4)]
    rb_new = [brom_model_read(b, 24) for b in range(4, 8)]
    # the image the new tooling will really write: out/ctnand/sunxi-spl-with-ecc.bin
    ct_spl = open(os.path.join(S.CTNAND_OUT, 'sunxi-spl.bin'), 'rb').read()
    ct_img = open(os.path.join(S.CTNAND_OUT, 'sunxi-spl-with-ecc.bin'), 'rb').read()
    sim.flash_erase_block(8)
    for p in range(len(ct_img) // RAW):
        sim.linux_write_page_raw(8 * PPB + p, ct_img[p * RAW:(p + 1) * RAW])
    rb_ct = brom_model_read(8, len(ct_img) // RAW)
    ck_ct, ckmsg_ct = S.egon_checksum_ok(rb_ct[0])
    brom_ct = all(sim.brom_read_1k(8 * PPB + p)[1] == ct_spl[p * 1024:(p + 1) * 1024]
                  for p in range(len(ct_img) // RAW))
    ok = all(d == spl and not any(r) for d, r in rb_bsp + rb_new) and ck and \
        rb_ct[0] == ct_spl and not any(rb_ct[1]) and ck_ct and brom_ct
    row('D3', 'BROM-format read-back (BSP boot0 reader) of both, eGON checksum', 'yes',
        'PASS' if ok else 'FAIL', 'n/a',
        'PHY_SimpleRead_1K (seed 0x4a80, NFC_SEQ, 64 bit) on all 4 copies of each writer: 24 KiB '
        'returned == the %s, ECC status 0, eGON.BT0 checksum valid; the BROM '
        'consumes exactly the bytes shown identical in D2. Same for the image the new tooling '
        'writes, out/ctnand/sunxi-spl-with-ecc.bin (raw MTD write): == out/ctnand/sunxi-spl.bin, '
        '%s, also with the BROM read set-up of R5' % (S.BOOT0_SPL_NAME.split(' (')[0], ckmsg_ct))

    # pages the builder would leave erased: 1 KiB chunks that are all ff
    ff = {}
    for name, b in ((('proven SPL', spl),) if S.HAVE_PROVEN_SPL else ()) + (('ctnand SPL', ct_spl),):
        ff[name] = [i for i in range(0, len(b), 1024) if b[i:i + 1024] == b'\xff' * 1024]
    row('D5', 'no all-ff 1 KiB chunk in the SPL (the builder would leave that page erased)', 'yes',
        'PASS' if not any(ff.values()) else 'FAIL', 'n/a',
        'write_page() skips chunks of only ff ("We leave empty pages at 0xff") where the BSP '
        'programs them; chunks found: %s. An SPL ends in 0x00 padding (mkimage sunxi_egon), so '
        'all 24 pages are written. The claim that the builder leaves the last page erased does '
        'not hold for these images' % ff)

    d4 = 'July builder output (pre-P13, /dev/urandom filler) vs today (P13 filler)'
    if S.HAVE_PROVEN_SPL and S.JULY_BOOTPAGES and os.path.exists(S.JULY_BOOTPAGES):
        july = open(S.JULY_BOOTPAGES, 'rb').read()
        eq = len(july) == len(img) and all(
            july[p * RAW:p * RAW + 1140] == img[p * RAW:p * RAW + 1140] and
            july[p * RAW + PAGE:p * RAW + PAGE + 2] == img[p * RAW + PAGE:p * RAW + PAGE + 2]
            for p in range(len(img) // RAW))
        row('D4', d4, 'no (informative)', 'PASS' if eq else 'FAIL', 'n/a',
            '%s: bytes 0-1139 and BBM of all %d pages identical; only the filler differs'
            % (os.path.basename(S.JULY_BOOTPAGES), len(img) // RAW))
    else:
        row('D4', d4, 'no (informative)', 'SKIP', 'n/a',
            'needs the proven SPL and the boot0 image made from it in July 2026, which are not '
            'public (PROVEN_DIR, or PROVEN_SPL and JULY_BOOTPAGES)')


# ====================================================================== E

def bbm_raw(page):
    raw = sim.get_page(page)[0]
    return raw[PAGE:PAGE + 2].hex()


def test_bbm():
    lx, ub, bs = init_all()
    out = []
    image = uboot_img()
    spl = open(S.BOOT0_SPL, 'rb').read()

    def verdict(blk, writer):
        u = sim.uboot_block_bad(blk)
        l = sim.linux_block_bad(blk)
        out.append((writer, blk, bbm_raw(blk * PPB), bbm_raw(blk * PPB + PPB - 1), u, l))
        return u, l

    # Linux-written: a full block and a partly written one
    for p in range(PPB):
        sim.linux_write_page(20 * PPB + p, rnd_page(p))
    write_linux_file(4, image)
    v_lfull = verdict(20, 'Linux, full block')
    v_lpart = verdict(4, 'Linux, u-boot.img (98 pages)')
    # BSP-written full block and the 98-page U-Boot
    sim.bsp_wfile(30, rnd_page(30, PAGE * PPB), 0)
    sim.bsp_wfile(6, image, 0)
    v_bfull = verdict(30, 'BSP wfilen, full block')
    v_bpart = verdict(6, 'BSP wfilen, u-boot.img')
    # boot0 by both writers
    sim.bsp_wfile(0, spl, 1)
    builder_raw_boot0([1])
    v_b0 = verdict(0, 'BSP wfile0 boot0')
    v_n0 = verdict(1, 'image builder boot0, raw')
    v_er = verdict(40, 'erased')
    log('  BBM matrix (writer, block, raw OOB[0:2] page 0, last page, U-Boot nand_block_bad, Linux nand_block_bad):')
    for o in out:
        log('    %-30s blk %3d  p0 %s  last %s  U-Boot %d  Linux %d' % o)
    linux_ok = v_lfull == (0, 0) and v_lpart == (0, 0) and v_n0 == (0, 0) and v_er == (0, 0)
    row('E1', 'Linux-written and image-builder pages never read as bad (U-Boot, Linux)', 'yes',
        'PASS' if linux_ok else 'FAIL', 'n/a',
        'U-Boot nand_block_bad (raw OOB byte 0, NAND_BBT_SCANLASTPAGE from nand_hynix.c) and Linux '
        'nand_block_bad (ECC read_oob, NAND_BBM_LASTPAGE): full Linux block %s, u-boot.img block %s, '
        'builder boot0 %s, erased %s (U-Boot, Linux; 0 = good). Linux writes raw OOB[0:2]=ff ff on '
        'every page' % (v_lfull, v_lpart, v_n0, v_er))
    row('E2', 'old format: BSP-written blocks look bad to both mainline readers', 'no (informative)',
        'INFO', 'n/a',
        'BSP full block %s (raw BBM %s), BSP u-boot.img block %s (last page erased -> good), BSP '
        'boot0 %s: the ct3 nand_block_checkbad issue is the scrambled ff in OOB byte 0 of the last '
        'page; Linux sees the same. It cannot occur for pages the new stack writes' %
        (v_bfull, out[2][3], v_bpart, v_b0))

    # factory-bad markers on the last page
    variants = [
        ('marker byte 00 only', lambda raw: raw[:PAGE] + b'\x00' + raw[PAGE + 1:]),
        ('whole last page 00', lambda raw: b'\x00' * RAW),
        ('marker 00 + random page', lambda raw: rnd_page(77, PAGE) + b'\x00' + rnd_page(78, OOB - 1)),
    ]
    fb = []
    for i, (name, mk) in enumerate(variants):
        blk = 50 + i
        sim.flash_erase_block(blk)
        last = blk * PPB + PPB - 1
        sim.put_page(last, mk(b'\xff' * RAW))
        u, l = sim.uboot_block_bad(blk), sim.linux_block_bad(blk)
        fb.append((name, u, l))
    log('  factory-bad variants (U-Boot raw scan, Linux ECC scan): %s' % fb)
    cons = all(u == 1 for _, u, l in fb)
    agree = all(u == l for _, u, l in fb)
    row('E3', 'factory bad-block markers: U-Boot raw scan vs Linux ECC scan', 'yes',
        'PASS' if cons and agree else ('DIFFERENT-BUT-FUNCTIONAL' if cons else 'FAIL'), 'n/a',
        '%s -> (U-Boot, Linux) %s. With nand-on-flash-bbt (P1, overlay) and P4, U-Boot only uses '
        "Linux's BBT and never scans markers itself, so both always agree on Linux's view%s" %
        ([v[0] for v in fb], [(u, l) for _, u, l in fb],
         '' if agree else '; Linux does NOT see a lone 00 marker byte on an otherwise erased page '
         '(ECC fails, nand_check_erased_ecc_chunk() counts 8 bitflips <= 40 and returns ff): such '
         'a block would be missing from the BBT that Linux creates, and so from U-Boot too'))


def test_spl_bad_copy_a():
    image = uboot_img()
    res = []
    for name, mk in [('erased copy A', None),
                     ('copy A block all 00 (factory-bad style)', b'\x00' * RAW)]:
        init_all()
        write_linux_file(6, image)
        sim.flash_erase_block(4)
        if mk:
            for p in range(PPB):
                sim.put_page(4 * PPB + p, mk)
        r, img, l = sim.spl_boot()
        res.append((name, r, img == image, l))
        log('  SPL with %s: copy %d match %s; %s' % (name, r, img == image, l))
    ok = all(r == 1 and m for _, r, m, _ in res)
    row('E4', 'SPL has no bad-block check: unusable block 4 -> P2 falls back to copy B', 'yes',
        'PASS' if ok else 'FAIL', 'n/a', '; '.join('%s: copy %s' % (n, 'B' if r == 1 else r) for n, r, m, l in res))


# ====================================================================== R

def test_robustness():
    image = uboot_img()
    rng = random.Random(0x5EED)
    # SPL: 40 flips in every step of every page of copy A
    init_all()
    n = write_linux_file(4, image)
    write_linux_file(6, image)
    for p in range(n):
        sim.inject(4 * PPB + p, 40, rng)
    r, img, l = sim.spl_boot()
    ok40 = r == 0 and img == image
    log('  SPL, 40 bitflips in every step of copy A: copy %d match %s; %s' % (r, img == image, l))
    row('R1', 'SPL: 40 bitflips in every ECC step of copy A (t=40)', 'yes',
        'PASS' if ok40 else 'FAIL', 'n/a', 'copy A loaded and CRC-verified (%s)' % l)

    # SPL: one uncorrectable step in copy A
    out = r2_scenarios(rng)
    ok = all(r == 1 and m for k, r, m, l in out)
    failed = [k for k, r, m, l in out if not (r == 1 and m)]
    for k, r, m, l in out:
        log('  SPL, 48 bitflips in step 3 of copy A page %d: copy %d match %s; %s' % (k, r, m, l))

    def outcome(k, r, m):
        return 'k=%d: %s' % (k, 'copy B' if r == 1 and m else ('crash' if r == -101 else 'no copy'))

    row('R2', 'SPL: uncorrectable step in copy A must fall back to copy B (P2, P14)', 'yes',
        'PASS' if ok else 'FAIL', 'n/a',
        '48 flips in one ECC step of page k of copy A: %s. %s' % (
            ', '.join(outcome(k, r, m) for k, r, m, l in out),
            'sunxi_nand_spl.c with P14: nand_read_buffer() restores the seed period after the '
            'failed re-read and never uses a period of 0' if ok else
            'Copy B is not booted for k=%s' % failed))

    # control: the same scenarios without P14 must show the bug, or R2 proves nothing
    env = dict(os.environ, CTNAND_SIM_LIB=os.path.join(WORK, 'libctnandsim-nop14.so'))
    js = subprocess.run([sys.executable, os.path.abspath(__file__), '--r2-json'], env=env,
                        capture_output=True, text=True, check=True).stdout
    ctl = json.loads(js)
    seen = [outcome(k, r, m) for k, r, m, l in ctl]
    for k, r, m, l in ctl:
        log('  without P14: SPL, copy A page %d: copy %d match %s; %s' % (k, r, m, l))
    bug = all(not (r == 1 and m) for k, r, m, l in ctl) and any(r == -101 for k, r, m, l in ctl)
    row('R2-ctl', 'control: the same scenarios without P14 (pristine sunxi_nand_spl.c)', 'n/a',
        'INFO' if bug else 'FAIL', 'n/a',
        '%s: %s. Cause: after a failing page nand_read_buffer() sets conf->nseeds = page %% nseeds '
        'and keeps it in the static configuration, so copy B is read with a wrong seed period; '
        'when page %% nseeds is 0 the period becomes 0 and "page %% conf->nseeds" divides by zero '
        '(SIGFPE here; in the A20 SPL, built with the private libgcc, __aeabi_idivmod -> __div0() '
        '-> hang())' % ('the bug shows, so R2 can detect it' if bug else
                       'the bug does NOT show: R2 is not a valid test', ', '.join(seen)))

    # U-Boot: t and t+1.. on Linux pages, silent miscorrection count
    init_all()
    results = {}
    for nfl in (40, 41, 48, 60):
        okc, det, silent = 0, 0, 0
        for t in range(12):
            pg = 200 * PPB + t
            d = rnd_page(nfl * 100 + t)
            sim.flash_erase_block(200) if t == 0 else None
            sim.linux_write_page(pg, d)
            sim.inject(pg, nfl, rng, steps=[t % 8])
            r, data, oob, bf = sim.uboot_read_page(pg)
            if r == 0 and data == d:
                okc += 1
            elif r != 0:
                det += 1
            else:
                silent += 1
        results[nfl] = (okc, det, silent)
    ok = results[40] == (12, 0, 0) and all(results[n][0] == 0 and results[n][2] == 0 for n in (41, 48, 60))
    row('R3', 'U-Boot: <=40 flips corrected, >40 reported (-EBADMSG), never silent', 'yes',
        'PASS' if ok else 'FAIL', 'n/a',
        '(corrected, detected, silent) per 12 pages: %s' % results)

    # Linux reading its own pages, and erased pages with bitflips (UBI)
    init_all()
    res_l = {}
    for nfl in (40, 41):
        okc = det = silent = 0
        for t in range(8):
            pg = 210 * PPB + nfl * 2 + t
            d = rnd_page(t + nfl)
            sim.linux_write_page(pg, d)
            sim.inject(pg, nfl, rng, steps=[t])
            r, data, oob, bf = sim.linux_read_page(pg)
            okc += r == 0 and data == d
            det += r != 0
            silent += r == 0 and data != d
        res_l[nfl] = (okc, det, silent)
    er = []
    for nfl in (8, 40, 41):
        pg = 220 * PPB + nfl
        sim.inject(pg, nfl, rng, steps=[2])
        r, data, oob, bf = sim.uboot_read_page(pg)
        er.append((nfl, r, data == b'\xff' * PAGE))
    ok = res_l[40] == (8, 0, 0) and res_l[41][0] == 0 and res_l[41][2] == 0 and \
        er[0][1:] == (0, True) and er[1][1:] == (0, True) and er[2][1] != 0
    row('R4', 'Linux self-read t/t+1; erased page with bitflips seen by U-Boot', 'yes',
        'PASS' if ok else 'FAIL', 'n/a',
        'Linux (ok, detected, silent): %s; erased page with n flips in one step -> U-Boot '
        '(n, ret, reads as ff): %s (nand_check_erased_ecc_chunk threshold = strength)' % (res_l, er))

    # boot0 at the BROM's ECC (64 bit)
    init_all()
    builder_raw_boot0([0])
    spl = open(S.BOOT0_SPL, 'rb').read()
    res_b = {}
    for nfl in (0, 64, 65, 72):
        okc = det = silent = 0
        for p in range(24):
            raw = sim.get_page(p)[0]
            if nfl:
                sim.inject(p, nfl, rng, strength=64, steps=[0], seq=True)
            r, d, st, nb = sim.brom_read_1k(p)
            good = d == spl[p * 1024:(p + 1) * 1024]
            okc += r == 0 and good
            det += r != 0
            silent += r == 0 and not good
            sim.put_page(p, raw)
        res_b[nfl] = (okc, det, silent)
    ok = res_b[0] == (24, 0, 0) and res_b[64] == (24, 0, 0) and \
        all(res_b[n][0] == 0 and res_b[n][2] == 0 for n in (65, 72))
    row('R5', 'boot0 (builder image) at the BROM read set-up (BCH 64, seed 0x4a80, NFC_SEQ)', 'yes',
        'PASS' if ok else 'FAIL', 'n/a',
        '(ok, detected, silent) per 24 pages of a copy, by bitflips per page: %s. A failing '
        'copy makes the BROM try the next block (4 copies). Note: the BSP reader '
        'PHY_SimpleRead_1K reports failure from 60 corrected bits on, because it re-reads '
        'without the randomizer when _check_ecc() returns ECC_LIMIT' % res_b)


def r2_scenarios(rng):
    image = uboot_img()
    out = []
    for k in (0, 1, 5, 50, 97):
        init_all()
        write_linux_file(4, image)
        write_linux_file(6, image)
        sim.inject(4 * PPB + k, 48, rng, steps=[3])
        r, img, l = sim.spl_boot()
        out.append((k, r, img == image, l))
    return out


# ================================================================== report

def main():
    t0 = time.time()
    os.makedirs(RES, exist_ok=True)
    for f in (test_model, test_normal_format, test_spl, test_uboot, test_boot0, test_bbm,
              test_spl_bad_copy_a, test_robustness):
        f()
    count = dict((c, sum(1 for r in rows if r[3] == c))
                 for c in ('PASS', 'DIFFERENT-BUT-FUNCTIONAL', 'FAIL', 'INFO', 'SKIP'))
    total = '%d rows: %s' % (len(rows), ', '.join('%d %s' % (n, c) for c, n in count.items() if n or c == 'FAIL'))
    with open(os.path.join(RES, 'summary.md'), 'w') as f:
        f.write('<!-- SPDX-License-Identifier: GPL-2.0-or-later -->\n'
                '<!-- generated by py/run_tests.py; do not edit -->\n\n')
        f.write('boot0 payload of D2, D3, D5, E and R5: %s.\n\n' % S.BOOT0_SPL_NAME)
        f.write('| ID | Item | Must match? | Result | BSP byte-equal | Evidence |\n|---|---|---|---|---|---|\n')
        for r in rows:
            f.write('| %s |\n' % ' | '.join(x.replace('|', '/') for x in r))
        f.write('\n%s\n' % total)
    with open(os.path.join(RES, 'details.txt'), 'w') as f:
        f.write('# SPDX-License-Identifier: GPL-2.0-or-later\n' + '\n'.join(details) + '\n')
    print('\n%s (%.0f s); table: %s' % (total, time.time() - t0, os.path.join(RES, 'summary.md')))
    if '--record' in sys.argv[1:]:
        os.makedirs(RECORD, exist_ok=True)
        for name in ('summary.md', 'details.txt'):
            shutil.copy(os.path.join(RES, name), os.path.join(RECORD, name))
        print('recorded in %s' % RECORD)
    return 1 if count['FAIL'] else 0


if __name__ == '__main__':
    if sys.argv[1:] == ['--r2-json']:
        print(json.dumps(r2_scenarios(random.Random(0x5EED))))
        sys.exit(0)
    if [a for a in sys.argv[1:] if a != '--record']:
        sys.exit('usage: run_tests.py [--record]   (run through ../run.sh)')
    sys.exit(main())

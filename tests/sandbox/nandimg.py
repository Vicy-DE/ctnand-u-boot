# SPDX-License-Identifier: GPL-2.0-or-later
"""Images for the ctsim sandbox NAND emulator (patches/sandbox/).

The emulator reads the data area of page n at byte n * PAGE of a host file,
stored inverted (byte ^ 0xff) so that holes of a sparse file read as erased.
This module writes such files: raw regions with bad-block skipping, a
bad-block table in the format of Linux's nand_bbt.c (NAND_BBT_NO_OOB,
2 bits per block, version byte, main "Bbt0" + mirror "1tbB" in the last
blocks), and UBI images placed PEB by PEB like ubiformat does.
"""

import json
import os
import struct

PAGE = 8192
PPB = 256
BLOCK = PAGE * PPB          # 2 MiB
BLOCKS = 4096
_INV = bytes(range(256))[::-1]   # x -> 0xff - x == x ^ 0xff


def load_layout(path):
    """Block ranges from layout.json of ctnand-dt (the layout source of truth)."""
    with open(path) as f:
        lay = json.load(f)
    parts = {p["name"]: (p["first_block"], p["last_block"]) for p in lay["partitions"]}
    ubi = lay["mlcguard"]["ubi"]
    parts["rootfs"] = (ubi["first_block"], ubi["last_block"])
    parts["bbt"] = (lay["bbt"]["first_block"], lay["bbt"]["last_block"])
    return parts


class NandImage:
    def __init__(self, path, bad_blocks=()):
        self.path = path
        self.bad = set(bad_blocks)
        self.f = open(path, "wb")
        self.f.truncate(BLOCKS * BLOCK)      # sparse: all erased

    def close(self):
        self.f.close()

    def write_page(self, page, data):
        """Write one page; all-0xff pages stay holes (= erased)."""
        assert len(data) <= PAGE
        data = data + b"\xff" * (PAGE - len(data))
        if data.count(0xff) == PAGE:
            return
        self.f.seek(page * PAGE)
        self.f.write(data.translate(_INV))

    def write_block(self, block, data):
        assert len(data) <= BLOCK
        for i in range(0, len(data), PAGE):
            self.write_page(block * PPB + i // PAGE, data[i:i + PAGE])

    def good_blocks(self, first, last):
        return [b for b in range(first, last + 1) if b not in self.bad]

    def write_region(self, first, last, data):
        """Like nandwrite -p: consecutive good blocks of [first, last].
        Returns the list of (offset in data, block)."""
        blocks = self.good_blocks(first, last)
        need = (len(data) + BLOCK - 1) // BLOCK
        if need > len(blocks):
            raise ValueError("region %d-%d too small" % (first, last))
        placed = []
        for i in range(need):
            self.write_block(blocks[i], data[i * BLOCK:(i + 1) * BLOCK])
            placed.append((i * BLOCK, blocks[i]))
        return placed

    def write_bbt(self, first, last, factory_bad=(), worn=(), version=1,
                  main=True, mirror=True):
        """Bad-block table as Linux writes it with nand-on-flash-bbt on
        sunxi (NAND_BBT_NO_OOB | 2BIT | VERSION | LASTBLOCK, 4 blocks):
        page 0 of the table block = pattern, version, 2 bits per block
        (11 good, 10 worn, 00 factory bad), LSB first."""
        table = bytearray(b"\xff" * (BLOCKS // 4))
        for b in factory_bad:
            table[b >> 2] &= ~(0x3 << ((b & 3) * 2)) & 0xff
        for b in worn:
            table[b >> 2] &= ~(0x1 << ((b & 3) * 2)) & 0xff
        # Linux puts the main table in the last good block, the mirror below
        spots = [b for b in range(last, first - 1, -1) if b not in self.bad]
        used = []
        if main:
            self.write_page(spots[0] * PPB, b"Bbt0" + bytes([version]) + bytes(table))
            used.append(("main", spots[0]))
        if mirror:
            self.write_page(spots[1] * PPB, b"1tbB" + bytes([version]) + bytes(table))
            used.append(("mirror", spots[1]))
        return used


# ---- UBI image (ubinize output) -----------------------------------------
UBI_EC_MAGIC = 0x55424923      # "UBI#"
UBI_VID_MAGIC = 0x55424921     # "UBI!"
UBI_LAYOUT_VOL = 0x7FFFEFFF


def ubi_pebs(img, peb=BLOCK):
    """[(index, vol_id, lnum, vid_hdr_offset, data_offset)] of an ubinize image."""
    out = []
    for i in range(len(img) // peb):
        p = img[i * peb:(i + 1) * peb]
        magic, _ver, _ec, vid_off, data_off = struct.unpack(">IB3xQII", p[:24])
        if magic != UBI_EC_MAGIC:
            continue
        vmagic = struct.unpack(">I", p[vid_off:vid_off + 4])[0]
        if vmagic != UBI_VID_MAGIC:
            out.append((i, None, None, vid_off, data_off))
            continue
        vol_id, lnum = struct.unpack(">II", p[vid_off + 8:vid_off + 16])
        out.append((i, vol_id, lnum, vid_off, data_off))
    return out


def place_ubi(nand, first, last, img):
    """Write an ubinize image PEB by PEB into the good blocks of [first,
    last] (as ubiformat does). Returns {peb index: physical block}."""
    blocks = nand.good_blocks(first, last)
    n = len(img) // BLOCK
    if n > len(blocks):
        raise ValueError("UBI image larger than the partition")
    where = {}
    for i in range(n):
        nand.write_block(blocks[i], img[i * BLOCK:(i + 1) * BLOCK])
        where[i] = blocks[i]
    return where


def find_page(img, needle, peb_to_block):
    """NAND page that holds the bytes `needle` (taken from an uncompressed
    UBIFS data node, e.g. a slice of a zImage) in the placed UBI image."""
    off = img.find(needle)
    if off < 0:
        raise ValueError("pattern not found in UBI image")
    peb, in_peb = divmod(off, BLOCK)
    return peb_to_block[peb] * PPB + in_peb // PAGE


def leb_data_page(pebs, peb_to_block, vol_id, lnum, offset=0):
    """NAND page of byte `offset` of LEB (vol_id, lnum)."""
    for i, v, l, _vid, data_off in pebs:
        if v == vol_id and l == lnum:
            return peb_to_block[i] * PPB + (data_off + offset) // PAGE
    raise ValueError("LEB %s:%s not in image" % (vol_id, lnum))


def ubifs_master_root(img, pebs, leb_size):
    """(root_lnum, root_offs) of the UBIFS index, from the master node in
    LEB 1 of volume 0 (layout: common header 24 B, highest_inum 8, cmt_no 8,
    flags 4, log_lnum 4, root_lnum 4, root_offs 4)."""
    for i, v, l, _vid, data_off in pebs:
        if v == 0 and l == 1:
            m = img[i * BLOCK + data_off:i * BLOCK + data_off + 64]
            assert struct.unpack("<I", m[:4])[0] == 0x06101831, "no UBIFS node"
            return struct.unpack("<II", m[48:56])
    raise ValueError("no master LEB")


def ubifs_compr_types(img, pebs):
    """Count UBIFS data nodes per compression type in volume 0 (0 none,
    1 lzo, 2 zlib, 3 zstd): proves which decompressors a test exercises."""
    counts = {}
    for i, v, _l, _vid, data_off in pebs:
        if v != 0:
            continue
        leb = img[i * BLOCK + data_off:(i + 1) * BLOCK]
        pos = 0
        while pos + 24 <= len(leb):
            magic, _crc, _sq, ln, ntype = struct.unpack("<IIQIB", leb[pos:pos + 21])
            if magic != 0x06101831 or ln < 24:
                break
            if ntype == 1:      # UBIFS_DATA_NODE: key 16, size 4, compr_type 2
                ct = struct.unpack("<H", leb[pos + 44:pos + 46])[0]
                counts[ct] = counts.get(ct, 0) + 1
            if ntype == 5:      # UBIFS_PAD_NODE: pad_len follows the header
                pos += 28 + struct.unpack("<I", leb[pos + 24:pos + 28])[0]
                continue
            pos += (ln + 7) & ~7
    return counts


def write_faults(path, ecc=(), flips=(), bad=()):
    with open(path, "w") as f:
        for p in ecc:
            f.write("ecc %d\n" % p)
        for p, n in flips:
            f.write("flips %d %d\n" % (p, n))
        for b in bad:
            f.write("bad %d\n" % b)


def remove(path):
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass

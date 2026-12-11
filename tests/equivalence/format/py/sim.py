# SPDX-License-Identifier: GPL-2.0-or-later
"""ctypes front end of work/libctnandsim.so (NFC model + driver code)."""
import ctypes as C
import os
import random

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE, OOB, RAW, PPB = 8192, 640, 8832, 256

_lib = C.CDLL(os.environ.get('CTNAND_SIM_LIB', os.path.join(HERE, 'work', 'libctnandsim.so')))
_u8p = C.POINTER(C.c_uint8)


def _proto(name, res, *args):
    f = getattr(_lib, name)
    f.restype = res
    f.argtypes = list(args)
    return f


emu_init = _proto('emu_init', C.c_int)
flash_reset = _proto('flash_reset', None)
flash_erase_block = _proto('flash_erase_block', None, C.c_uint32)
_flash_get_page = _proto('flash_get_page', C.c_int, C.c_uint32, C.c_char_p)
_flash_put_page = _proto('flash_put_page', None, C.c_uint32, C.c_char_p)
emu_alloc32 = _proto('emu_alloc32', C.c_void_p, C.c_size_t)
emu_ecc_bytes = _proto('emu_ecc_bytes', C.c_int, C.c_int)

_uboot_init = _proto('uboot_init', C.c_int, C.c_int, C.c_int, C.c_int, C.c_int,
                     C.POINTER(C.c_int), C.POINTER(C.c_int), C.POINTER(C.c_int))
_uboot_read_page = _proto('uboot_read_page', C.c_int, C.c_int, C.c_char_p, C.c_char_p,
                          C.POINTER(C.c_int))
_uboot_read_subpage = _proto('uboot_read_subpage', C.c_int, C.c_int, C.c_int, C.c_int,
                             C.c_char_p, C.POINTER(C.c_int))
uboot_block_bad = _proto('uboot_block_bad', C.c_int, C.c_int)

_linux_init = _proto('linux_init', C.c_int, C.c_int, C.c_int, C.c_int, C.c_int, C.c_int,
                     C.POINTER(C.c_uint32), C.POINTER(C.c_int), C.POINTER(C.c_int))
_linux_write_page = _proto('linux_write_page', C.c_int, C.c_int, C.c_char_p, C.c_char_p)
_linux_write_page_raw = _proto('linux_write_page_raw', C.c_int, C.c_int, C.c_char_p)
_linux_read_page = _proto('linux_read_page', C.c_int, C.c_int, C.c_char_p, C.c_char_p,
                          C.POINTER(C.c_int))
linux_block_bad = _proto('linux_block_bad', C.c_int, C.c_int)
_linux_ooblayout = _proto('linux_ooblayout', C.c_int, C.c_int, C.c_int,
                          C.POINTER(C.c_uint32), C.POINTER(C.c_uint32))

bsp_init = _proto('bsp_init', C.c_int, C.c_int, C.c_int, C.c_int, C.c_int, C.c_int)
bsp_erase = _proto('bsp_erase', C.c_int, C.c_int)
_bsp_write = _proto('bsp_write', C.c_int, C.c_int, C.c_int, C.c_void_p, C.c_void_p, C.c_int)
_bsp_read_1k = _proto('bsp_read_1k', C.c_int, C.c_int, C.c_int, C.c_void_p, C.c_void_p)
bsp_seed = _proto('bsp_seed', C.c_int, C.c_int)

_brom_read_1k = _proto('brom_read_1k', C.c_int, C.c_int, C.c_char_p, C.POINTER(C.c_uint32),
                       C.POINTER(C.c_int))
_spl_boot = _proto('spl_boot', C.c_int, C.c_uint32, C.c_uint32, C.c_char_p, C.c_uint32,
                   C.POINTER(C.c_uint32), C.c_char_p, C.c_int)

if emu_init():
    raise SystemExit('cannot map the NFC model at its A20 address')

# DMA-able buffers for the BSP code (it keeps pointers in 32-bit variables)
_bsp_main = emu_alloc32(16384)
_bsp_oob = emu_alloc32(4096)


def get_page(page):
    b = C.create_string_buffer(RAW)
    erased = _flash_get_page(page, b)
    return bytes(b.raw), bool(erased)


def put_page(page, data):
    assert len(data) == RAW
    _flash_put_page(page, bytes(data))


def page_is_erased(page):
    return get_page(page)[1] or get_page(page)[0] == b'\xff' * RAW


# ---------------------------------------------------------------- U-Boot

def uboot_init(need_scrambling, strength, size, id2):
    mode, nbytes, lastpage = C.c_int(), C.c_int(), C.c_int()
    r = _uboot_init(need_scrambling, strength, size, id2, C.byref(mode),
                    C.byref(nbytes), C.byref(lastpage))
    return r, mode.value, nbytes.value, bool(lastpage.value)


def uboot_read_page(page):
    d = C.create_string_buffer(PAGE)
    o = C.create_string_buffer(OOB)
    bf = C.c_int()
    r = _uboot_read_page(page, d, o, C.byref(bf))
    return r, bytes(d.raw), bytes(o.raw), bf.value


def uboot_read_subpage(page, col, length):
    d = C.create_string_buffer(length)
    bf = C.c_int()
    r = _uboot_read_subpage(page, col, length, d, C.byref(bf))
    return r, bytes(d.raw), bf.value


# ----------------------------------------------------------------- Linux

def linux_init(need_scrambling, strength, size, id2, use_dma):
    ctl, nbytes, bbm = C.c_uint32(), C.c_int(), C.c_int()
    r = _linux_init(need_scrambling, strength, size, id2, use_dma, C.byref(ctl),
                    C.byref(nbytes), C.byref(bbm))
    return r, ctl.value, nbytes.value, bbm.value


def linux_write_page(page, data, oob=None):
    assert len(data) == PAGE
    return _linux_write_page(page, bytes(data), None if oob is None else bytes(oob))


def linux_write_page_raw(page, raw):
    assert len(raw) == RAW
    return _linux_write_page_raw(page, bytes(raw))


def linux_read_page(page):
    d = C.create_string_buffer(PAGE)
    o = C.create_string_buffer(OOB)
    bf = C.c_int()
    r = _linux_read_page(page, d, o, C.byref(bf))
    return r, bytes(d.raw), bytes(o.raw), bf.value


def linux_ooblayout(ecc, section):
    off, ln = C.c_uint32(), C.c_uint32()
    r = _linux_ooblayout(ecc, section, C.byref(off), C.byref(ln))
    return r, off.value, ln.value


# ------------------------------------------------------------------- BSP

def bsp_write(block, page, data, boot0, oob=None):
    C.memmove(_bsp_main, bytes(data), len(data))
    if oob is not None:
        C.memmove(_bsp_oob, bytes(oob), len(oob))
    return _bsp_write(block, page, _bsp_main, _bsp_oob if oob is not None else None, boot0)


def bsp_read_1k(block, page):
    C.memset(_bsp_main, 0, 1024)
    C.memset(_bsp_oob, 0, 64)
    r = _bsp_read_1k(block, page, _bsp_main, _bsp_oob)
    return r, C.string_at(_bsp_main, 1024), C.string_at(_bsp_oob, 8)


def bsp_wfile(block, data, boot0):
    """ct_wfile() of the v7 driver (nfd/nand_blk.c): erase every touched
    block, then one PHY_SimpleWrite[_1K] per page with oobbuf = NULL; the
    file is padded with 0xff to whole pages (1 KiB in boot0 mode)."""
    psz = 1024 if boot0 else PAGE
    npages = (len(data) + psz - 1) // psz
    buf = bytes(data) + b'\xff' * (npages * psz - len(data))
    last = block + (npages - 1) // PPB
    for b in range(block, last + 1):
        bsp_erase(b)
    rets = []
    for p in range(npages):
        rets.append(bsp_write(block + p // PPB, p % PPB, buf[p * psz:(p + 1) * psz], boot0))
    return rets


def brom_read_1k(page):
    b = C.create_string_buffer(1024)
    st, nb = C.c_uint32(), C.c_int()
    r = _brom_read_1k(page, b, C.byref(st), C.byref(nb))
    return r, bytes(b.raw), st.value, nb.value


# ------------------------------------------------------------------- SPL

def spl_boot(off_a=0x800000, off_b=0xC00000):
    img = C.create_string_buffer(4 << 20)
    size = C.c_uint32()
    log = C.create_string_buffer(512)
    r = _spl_boot(off_a, off_b, img, len(img), C.byref(size), log, len(log))
    return r, img.raw[:size.value] if r >= 0 else b'', log.value.decode()


# ------------------------------------------------------- error injection

def flip_bits(page, positions):
    """Flip raw bits (byte*8+bit) of a page directly in the array."""
    raw = bytearray(get_page(page)[0])
    for p in positions:
        raw[p >> 3] ^= 1 << (p & 7)
    put_page(page, raw)


def step_bits(step, strength=40, block=1024, seq=False):
    """Bit positions of ECC step `step` in the raw page: data, user data,
    parity (normal layout: data at step*block, OOB at PAGE + step*(4+eb);
    boot0 layout: one sequential codeword at column 0)."""
    eb = emu_ecc_bytes(strength)
    if seq:
        start = step * (block + 4 + eb)
        return list(range(start * 8, (start + block + 4 + eb) * 8))
    d = list(range(step * block * 8, (step + 1) * block * 8))
    o0 = PAGE + step * (4 + eb)
    return d + list(range(o0 * 8, (o0 + 4 + eb) * 8))


def inject(page, nflips, rng, strength=40, steps=range(8), seq=False):
    pos = []
    for s in steps:
        pos += rng.sample(step_bits(s, strength, seq=seq), nflips)
    flip_bits(page, pos)

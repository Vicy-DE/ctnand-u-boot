# SPDX-License-Identifier: GPL-2.0-or-later
"""ELF32/ARM function and data-object comparison, normalised for relocation.

Two builds of the same code at different addresses differ in every branch
offset and every literal-pool word that holds an address. This module
compares them symbol by symbol and reports, for each function or object:

  IDENTICAL  same bytes
  RELOC      same instruction stream; only addresses of referenced symbols
             differ (branch targets, literal-pool pointers resolve to the
             same symbol+offset or to the same string)
  STRINGS    as RELOC, but a referenced string literal has other content
  CODE       the instruction stream (or object content) differs
  SIZE       (objects in .bss) only the size is comparable and it differs
  ONLY-A / ONLY-B   present in one build only

Symbols are matched by (name, source file) where the source file comes from
the DWARF line table (nm -l), so local functions with the same name in two
files do not collide. GCC clone suffixes (.constprop.N, .isra.N, .part.N)
are compared without their number.
"""

import bisect
import os
import re
import struct
import subprocess

STT_OBJECT, STT_FUNC, STT_FILE = 1, 2, 4
SHF_ALLOC, SHF_EXECINSTR = 0x2, 0x4
SHT_NOBITS = 8

CLONE_RE = re.compile(r'\.(constprop|isra|part|cold|lto_priv)\.\d+')
# objects that GCC numbers per translation unit (switch tables, __func__);
# the number changes when unrelated code changes, so they are compared by
# content wherever they are referenced and not listed on their own
NUMBERED_RE = re.compile(r'^(CSWTCH|__func__|__PRETTY_FUNCTION__)\.\d+$')


def clone_norm(name):
    return CLONE_RE.sub(r'.\1', name)


def tool(name):
    return os.environ.get('CROSS_COMPILE', 'arm-linux-gnueabihf-') + name


def run(cmd):
    env = dict(os.environ, LC_ALL='C')
    return subprocess.run(cmd, check=True, capture_output=True, text=True,
                          env=env).stdout


class Section:
    def __init__(self, name, typ, flags, addr, off, size):
        self.name, self.type, self.flags = name, typ, flags
        self.addr, self.off, self.size = addr, off, size

    def contains(self, a):
        return self.addr <= a < self.addr + self.size


class Symbol:
    def __init__(self, name, value, size, typ, bind, shndx, srcfile):
        self.name, self.value, self.size = name, value, size
        self.type, self.bind, self.shndx = typ, bind, shndx
        self.src = srcfile          # path relative to the tree, '' if unknown
        self.addr = value & ~1 if typ == STT_FUNC else value
        self.thumb = typ == STT_FUNC and (value & 1) == 1

    @property
    def key(self):
        return (clone_norm(self.name), self.src)


class Elf:
    """Minimal ELF32 little-endian reader: sections, symbols, bytes."""

    def __init__(self, path, tree):
        self.path = path
        self.tree = os.path.realpath(tree).rstrip('/') + '/'
        with open(path, 'rb') as f:
            self.data = f.read()
        d = self.data
        if d[:4] != b'\x7fELF' or d[4] != 1 or d[5] != 1:
            raise ValueError('%s: not an ELF32 little-endian file' % path)
        shoff, = struct.unpack_from('<I', d, 0x20)
        shentsize, shnum, shstrndx = struct.unpack_from('<HHH', d, 0x2e)
        raw = [struct.unpack_from('<IIIIIIIIII', d, shoff + i * shentsize)
               for i in range(shnum)]
        strsec = raw[shstrndx]

        def cstr(off):
            end = d.index(b'\0', off)
            return d[off:end].decode('latin-1')

        self.sections = []
        for (nm, typ, flags, addr, off, size, link, info, align, ent) in raw:
            self.sections.append(Section(cstr(strsec[4] + nm), typ, flags,
                                         addr, off, size))
        self.alloc = [s for s in self.sections if s.flags & SHF_ALLOC and s.size]
        srcmap = self._srcmap()
        self.symbols = []
        self.labels = {}            # address -> names of size-0 symbols
        for i, (nm, typ, flags, addr, off, size, link, info, align, ent) in enumerate(raw):
            if typ != 2:            # SHT_SYMTAB
                continue
            strtab = raw[link][4]
            for j in range(size // 16):
                st_name, value, ssize, info_, other, shndx = struct.unpack_from(
                    '<IIIBBH', d, off + j * 16)
                styp, bind = info_ & 0xf, info_ >> 4
                if shndx == 0 or shndx >= 0xff00 or styp > STT_FUNC:
                    continue
                name = cstr(strtab + st_name)
                if ssize == 0 or styp not in (STT_OBJECT, STT_FUNC):
                    if name and not name.startswith('$'):
                        self.labels.setdefault(value & ~1 if styp == STT_FUNC
                                               else value, set()).add(name)
                    continue
                a = value & ~1 if styp == STT_FUNC else value
                self.symbols.append(Symbol(name, value, ssize, styp, bind, shndx,
                                           srcmap.get((name, a), '')))
        # address lookup: sorted by start address, functions/objects only
        self._sorted = sorted(self.symbols, key=lambda s: s.addr)
        self._starts = [s.addr for s in self._sorted]
        self._disasm = None

    def _srcmap(self):
        out = {}
        for line in run([tool('nm'), '-l', '--defined-only', self.path]).splitlines():
            if '\t' not in line:
                continue
            left, loc = line.split('\t', 1)
            parts = left.split()
            if len(parts) != 3:
                continue
            addr, _typ, name = parts
            path = loc.rsplit(':', 1)[0]
            path = os.path.normpath(path)
            if path.startswith(self.tree):
                path = path[len(self.tree):]
            elif os.path.isabs(path):
                # a path from another tree (should not happen); keep the tail
                path = re.sub(r'^.*?/(arch|board|common|drivers|lib|include|'
                              r'cmd|fs|env|disk|boot|net|dts)/', r'\1/', path)
            out[(name, int(addr, 16) & ~1)] = path
        return out

    def section_of(self, addr):
        for s in self.alloc:
            if s.contains(addr):
                return s
        return None

    def read(self, addr, n):
        s = self.section_of(addr)
        if s is None or s.type == SHT_NOBITS:
            return None
        o = s.off + (addr - s.addr)
        return self.data[o:o + n]

    def is_bss(self, sym):
        sec = self.sections[sym.shndx]
        # U-Boot's ARM linker script makes .bss a non-alloc PROGBITS section
        # that overlays .rel.dyn: it has no content of its own
        return sec.type == SHT_NOBITS or sec.name.startswith('.bss')

    def read_sym(self, sym):
        sec = self.sections[sym.shndx]
        o = sec.off + (sym.addr - sec.addr)
        return self.data[o:o + sym.size]

    def sym_at(self, addr):
        """Function or object that contains addr (innermost by start)."""
        i = bisect.bisect_right(self._starts, addr) - 1
        while i >= 0:
            s = self._sorted[i]
            if s.addr <= addr < s.addr + s.size:
                return s
            if s.addr + 0x10000 < addr:
                break
            i -= 1
        return None

    def string_at(self, addr):
        s = self.section_of(addr)
        if s is None or s.type == SHT_NOBITS or s.flags & SHF_EXECINSTR:
            return None
        o = s.off + (addr - s.addr)
        end = self.data.find(b'\0', o, o + 512)
        if end < o:
            return None
        b = self.data[o:end]
        if all(32 <= c < 127 or c in (9, 10, 13, 27) for c in b):
            return b.decode('ascii')
        return None

    def ref_keys(self, value, deref=True):
        """Symbolic names of a 32-bit word that may be an address.

        A set, because an address can be the start of an object and a
        linker label (e.g. __bss_start) at the same time; two words are the
        same reference when their sets share a member."""
        keys = set()
        # an odd value is a Thumb function pointer only if it lands in a
        # function; byte arrays (u8 tables, strings) can start at odd addresses
        s = self.sym_at(value)
        if (s is None or s.type != STT_FUNC) and value & 1:
            f = self.sym_at(value & ~1)
            if f is not None and f.type == STT_FUNC:
                s = f
        if s is not None and NUMBERED_RE.match(s.name) and deref:
            keys.add(('numbered', (s.name.split('.')[0], value - s.addr,
                                   self.anon_key(s.addr, s.size))))
        elif s is not None:
            thumb = s.type == STT_FUNC and value & 1
            off = (value & ~1 if thumb else value) - s.addr
            k = '%s+0x%x' % (clone_norm(s.name), off) if off else clone_norm(s.name)
            if thumb:
                k += '|thumb'
            keys.add(('sym', k))
        for n in self.labels.get(value, ()):
            keys.add(('lbl', n))
        for sec in self.sections:
            if sec.name and (sec.flags & SHF_ALLOC or sec.name.startswith('.')):
                if value == sec.addr and sec.addr:
                    keys.add(('secstart', sec.name))
                elif value == sec.addr + sec.size and sec.addr:
                    keys.add(('secend', sec.name))
        if not keys:
            st = self.string_at(value)
            if st is not None:
                keys.add(('str', st))
        if not keys and deref:
            a = self.anon_key(value)
            if a is not None:
                keys.add(a)
        return keys

    def anon_key(self, value, size=64):
        """Content key of an unnamed constant (e.g. a table of string
        pointers that GCC emitted without a symbol): its first words (at
        most size bytes), each one replaced by its symbolic name when it is
        an address."""
        sec = self.section_of(value)
        if sec is None or sec.type == SHT_NOBITS or sec.flags & SHF_EXECINSTR:
            return None
        n = min(size, sec.addr + sec.size - value)
        # stop at the next symbol: the bytes after it belong to other data
        i = bisect.bisect_right(self._starts, value)
        if i < len(self._starts):
            n = min(n, self._starts[i] - value)
        if n <= 0:
            return None
        if n % 4:
            raw = self.read(value, n)
            return ('anon', raw) if raw else None
        raw = self.read(value, n)
        if not raw:
            return None
        items = []
        for o in range(0, len(raw), 4):
            w, = struct.unpack_from('<I', raw, o)
            k = self.ref_keys(w, deref=False)
            items.append(min(k) if k else ('raw', w))
        return ('anon', tuple(items))

    def ref_key(self, value):
        """One printable name for listings (None: not an address)."""
        keys = self.ref_keys(value)
        if not keys:
            sec = self.section_of(value)
            return ('sec', '%s+0x%x' % (sec.name, value - sec.addr)) if sec else None
        order = {'sym': 0, 'lbl': 1, 'secstart': 2, 'secend': 3, 'str': 4,
                 'anon': 5, 'numbered': 6}
        k = sorted(keys, key=lambda k: (order[k[0]], k[1]))
        return k[0] if len(k) == 1 else ('|'.join(x[0] for x in k),
                                         '|'.join(x[1] for x in k))

    # -- disassembly ----------------------------------------------------
    def disasm(self):
        if self._disasm is None:
            ins = {}
            for line in run([tool('objdump'), '-d', '-z', '-w',
                             '--no-show-raw-insn', self.path]).splitlines():
                m = re.match(r'^\s*([0-9a-f]+):\t(.*)$', line)
                if m:
                    ins[int(m.group(1), 16)] = m.group(2).rstrip()
            self._addrs = sorted(ins)
            self._disasm = ins
        return self._disasm

    def insns(self, sym):
        d = self.disasm()
        lo = bisect.bisect_left(self._addrs, sym.addr)
        hi = bisect.bisect_left(self._addrs, sym.addr + sym.size)
        addrs = self._addrs[lo:hi]
        out = []
        for i, a in enumerate(addrs):
            nxt = addrs[i + 1] if i + 1 < len(addrs) else sym.addr + sym.size
            out.append((a, nxt - a, d[a]))
        return out


WORD_RE = re.compile(r'^\.word\s+0x([0-9a-f]+)$')
ADDR_SYM_RE = re.compile(r'\b[0-9a-f]+ (<[^>]+>)')


def norm_text(text, own):
    """Instruction text without absolute addresses; own-function refs relative."""
    code, _, comment = text.partition('\t@')
    code = ADDR_SYM_RE.sub(r'\1', code)
    refs = re.findall(r'<[^>]+>', comment)
    t = ' '.join(code.split())
    if refs:
        t += ' ; ' + ' '.join(refs)
    t = clone_norm(t)
    return t.replace('<%s+' % own, '<.+').replace('<%s>' % own, '<.>')


class Result:
    def __init__(self, key, kind, status, a=None, b=None, strings=(), diff=''):
        self.key, self.kind, self.status = key, kind, status
        self.a, self.b = a, b
        self.strings = list(strings)
        self.diff = diff

    @property
    def name(self):
        return self.key[0]

    @property
    def src(self):
        return self.key[1]


def _word_equal(ea, eb, va, vb, strings, at_a=None, at_b=None):
    if va == vb:
        return True
    ka, kb = ea.ref_keys(va), eb.ref_keys(vb)
    if ka & kb:
        return True
    if at_a is not None and at_b is not None:
        # a position-independent displacement (.word target - .) in asm
        ra = ea.ref_keys((va + at_a) & 0xffffffff, deref=False)
        rb = eb.ref_keys((vb + at_b) & 0xffffffff, deref=False)
        if ra & rb:
            return True
    sa = [k[1] for k in ka if k[0] == 'str']
    sb = [k[1] for k in kb if k[0] == 'str']
    if sa and sb and len(ka) == 1 and len(kb) == 1:
        strings.append((sa[0], sb[0]))
        return True
    return False


def listing(elf, sym):
    own = clone_norm(sym.name)
    out = []
    for a, n, t in elf.insns(sym):
        m = WORD_RE.match(t)
        if m:
            v = int(m.group(1), 16)
            k = elf.ref_key(v)
            out.append('+%04x %d .word %s' % (a - sym.addr, n,
                       '%s:%r' % k if k else '0x%08x' % v))
        else:
            out.append('+%04x %d %s' % (a - sym.addr, n, norm_text(t, own)))
    return out


def compare_func(ea, sa, eb, sb, labels=('proven', 'new')):
    ba, bb = ea.read_sym(sa), eb.read_sym(sb)
    if ba == bb and sa.size == sb.size:
        return 'IDENTICAL', [], ''
    ia, ib = ea.insns(sa), eb.insns(sb)
    strings = []
    why = ''
    if len(ia) != len(ib) or sa.size != sb.size:
        why = 'size %d -> %d bytes, %d -> %d instructions/words' % (
            sa.size, sb.size, len(ia), len(ib))
    else:
        own_a, own_b = clone_norm(sa.name), clone_norm(sb.name)
        for (aa, na, ta), (ab, nb, tb) in zip(ia, ib):
            off = aa - sa.addr
            if na != nb or off != ab - sb.addr:
                why = '+%04x: instruction length %d -> %d' % (off, na, nb)
                break
            ma, mb = WORD_RE.match(ta), WORD_RE.match(tb)
            if ma and mb:
                va, vb = int(ma.group(1), 16), int(mb.group(1), 16)
                if not _word_equal(ea, eb, va, vb, strings, aa, ab):
                    why = '+%04x: literal 0x%08x %s -> 0x%08x %s' % (
                        off, va, sorted(ea.ref_keys(va)) or '(no symbol)',
                        vb, sorted(eb.ref_keys(vb)) or '(no symbol)')
                    break
            elif ma or mb:
                why = '+%04x: %s -> %s' % (off, ta, tb)
                break
            elif norm_text(ta, own_a) != norm_text(tb, own_b):
                why = '+%04x: %s -> %s' % (off, norm_text(ta, own_a),
                                          norm_text(tb, own_b))
                break
    if not why:
        return ('STRINGS' if strings else 'RELOC'), strings, ''
    import difflib
    diff = '\n'.join(difflib.unified_diff(listing(ea, sa), listing(eb, sb),
                                          labels[0], labels[1], lineterm='', n=3))
    return 'CODE', [], 'first difference: %s\n%s' % (why, diff)


def compare_object(ea, sa, eb, sb, labels=('proven', 'new')):
    if ea.is_bss(sa) or eb.is_bss(sb):
        if ea.is_bss(sa) == eb.is_bss(sb) and sa.size == sb.size:
            return 'IDENTICAL', [], ''
        return 'SIZE', [], 'bss size %d -> %d' % (sa.size, sb.size)
    ba, bb = ea.read_sym(sa), eb.read_sym(sb)
    if ba == bb:
        return 'IDENTICAL', [], ''
    strings = []
    ok = (sa.size == sb.size and sa.size % 4 == 0
          and sa.addr % 4 == 0 and sb.addr % 4 == 0)
    if ok:
        for o in range(0, sa.size, 4):
            va, = struct.unpack_from('<I', ba, o)
            vb, = struct.unpack_from('<I', bb, o)
            if not _word_equal(ea, eb, va, vb, strings):
                ok = False
                break
    if ok:
        return ('STRINGS' if strings else 'RELOC'), strings, ''
    lines = []
    for o in range(0, max(sa.size, sb.size), 4):
        wa = ba[o:o + 4] if o < sa.size else b''
        wb = bb[o:o + 4] if o < sb.size else b''
        if wa != wb:
            def show(elf, w):
                if len(w) != 4:
                    return w.hex() or '-'
                v, = struct.unpack('<I', w)
                k = elf.ref_key(v)
                return '0x%08x (%d)%s' % (v, v, ' [as address: %s]' % k[1] if k else '')
            lines.append('+%04x %s %s, %s %s' % (o, labels[0], show(ea, wa), labels[1], show(eb, wb)))
    if sa.size != sb.size:
        lines.insert(0, 'size %d -> %d' % (sa.size, sb.size))
    return 'CODE', [], '\n'.join(lines[:60])


def compare(ea, eb, labels=('proven', 'new')):
    """All functions and objects of two ELFs; list of Result."""
    def index(elf):
        idx = {}
        for s in elf.symbols:
            if NUMBERED_RE.match(s.name):
                continue
            k = s.key
            if k in idx and idx[k].addr != s.addr:
                # same name and file twice: disambiguate by order
                n = 2
                while (k[0] + '#%d' % n, k[1]) in idx:
                    n += 1
                k = (k[0] + '#%d' % n, k[1])
            idx.setdefault(k, s)
        return idx

    ia, ib = index(ea), index(eb)
    # a symbol without source info on one side: match by name alone
    for idx_x, idx_y in ((ia, ib), (ib, ia)):
        for k in list(idx_x):
            if k not in idx_y:
                cands = [k2 for k2 in idx_y if k2[0] == k[0] and k2 not in idx_x]
                if len(cands) == 1 and (k[1] == '' or cands[0][1] == ''):
                    s = idx_y.pop(cands[0])
                    idx_y[k] = s
    out = []
    for k in sorted(set(ia) | set(ib), key=lambda k: (k[1], k[0])):
        sa, sb = ia.get(k), ib.get(k)
        if sa is None:
            out.append(Result(k, 'func' if sb.type == STT_FUNC else 'object',
                              'ONLY-B', None, sb))
            continue
        if sb is None:
            out.append(Result(k, 'func' if sa.type == STT_FUNC else 'object',
                              'ONLY-A', sa, None))
            continue
        if sa.type == STT_FUNC and sb.type == STT_FUNC:
            st, strings, diff = compare_func(ea, sa, eb, sb, labels)
            out.append(Result(k, 'func', st, sa, sb, strings, diff))
        else:
            st, strings, diff = compare_object(ea, sa, eb, sb, labels)
            out.append(Result(k, 'object', st, sa, sb, strings, diff))
    return out

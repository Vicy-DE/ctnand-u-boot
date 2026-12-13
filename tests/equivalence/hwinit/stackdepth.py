# SPDX-License-Identifier: GPL-2.0-or-later
"""Static worst-case stack depth of a call tree in an ARM/Thumb ELF.

Used for the SPL phase that runs on the SRAM stack (board_init_f: clocks,
UART, PMIC, DRAM). The frame of each function is the sum of every
stack-pointer decrement in its body (push/stmdb/vpush, sub sp, pre-indexed
stores to sp); summing all of them, not only the prologue, over-estimates
functions with several paths, which is the safe direction. Calls (bl/blx)
and tail branches to other functions are edges. Indirect calls cannot be
resolved statically; every function whose address is stored anywhere in the
image is taken as a possible target, again the safe direction.

sram_stack() applies this to an SPL: the stack starts below the gd and
malloc_f reserve at CONFIG_SPL_STACK and may grow down to the end of the
image. MIN_SRAM_MARGIN is the least margin that tests/check-static.py and
the hwinit test (item M2) accept.
"""

import re
import struct

from elfcmp import STT_FUNC, WORD_RE

# bytes that must stay free between the worst-case stack and the SPL image
MIN_SRAM_MARGIN = 512
SRAM_ROOTS = ('board_init_f', 'board_init_f_init_reserve')

REG_LIST = re.compile(r'\{([^}]*)\}')
CALL = re.compile(r'^(bl|blx)\s+<([^>+]+)>')
TAIL = re.compile(r'^b(?:eq|ne|cs|cc|mi|pl|vs|vc|hi|ls|ge|lt|gt|le|al)?(?:\.[nw])?\s+<([^>+]+)>')
INDIRECT = re.compile(r'^(blx\s+(r\d+)|bx\s+(r(?:[0-9]|1[0-2]))\b|mov\s+pc,|ldr(?:\.w)?\s+pc,\s*\[(?!sp\]))')
LITLOAD = re.compile(r'^ldr(?:\.w)?\s+(r\d+),\s*\[pc,\s*#\d+\]\s*;\s*<([^>]+)>')

# Indirect calls on the SRAM-stack path, resolved from the source:
# caller (regex) -> possible targets among the address-taken functions
# (regex; None = no target can be registered in this image).
INDIRECT_TARGETS = [
    (r'^i2c_', r'^twsi_i2c_'),              # struct i2c_adapter ops (mvtwsi only)
    (r'^(serial_|eserial)', r'^eserial\d+_'),  # struct serial_device ops
    (r'^_vprintf', r'^putc_'),               # tiny-printf: info->putc
    (r'^cyclic_run$', None),                # cyclic_register() is not linked
    # stdio_devices[]->putc/puts: only used once GD_FLG_DEVINIT is set,
    # which the SPL never does; the device would be the serial port
    (r'^(putc|puts|console_puts_select)', r'^eserial\d+_'),
]


def count_regs(lst):
    n = 0
    for part in lst.split(','):
        part = part.strip()
        m = re.match(r'^([rd])(\d+)-[rd](\d+)$', part)
        if m:
            n += (int(m.group(3)) - int(m.group(2)) + 1) * (8 if m.group(1) == 'd' else 4)
        elif part.startswith('d'):
            n += 8
        elif part:
            n += 4
    return n


def _lit_target(elf, sym, ref):
    """Function whose address a literal-pool word (<sym+off>) holds."""
    m = re.match(r'^(.*?)(?:\+0x([0-9a-f]+))?$', ref)
    base = sym.addr if m.group(1) == sym.name else None
    if base is None:
        return None
    raw = elf.read(base + int(m.group(2) or '0', 16), 4)
    if not raw or len(raw) < 4:
        return None
    w, = struct.unpack('<I', raw)
    s = elf.sym_at(w & ~1)
    if s is not None and s.type == STT_FUNC and s.addr == w & ~1:
        return s.name
    return None


def frame_of(elf, sym):
    """(bytes, dynamic, calls, tails, indirect) of one function."""
    total, dynamic, indirect = 0, False, False
    calls, tails = set(), set()
    regs = {}                       # register -> function loaded from a literal
    for _a, _n, t in elf.insns(sym):
        code = ' '.join(t.partition('\t@')[0].split())
        code = re.sub(r'\b[0-9a-f]+ (<[^>]+>)', r'\1', code)
        refs = re.findall(r'<([^>]+)>', t.partition('\t@')[2])
        if WORD_RE.match(code):
            continue
        ml = LITLOAD.match(code + (' ; <%s>' % refs[0] if refs else ''))
        if ml:
            regs[ml.group(1)] = _lit_target(elf, sym, ml.group(2))
        op = code.split(' ', 1)[0]
        if op in ('push', 'push.w', 'vpush') or (op.startswith('stmdb') and code.split(' ')[1].startswith('sp!')):
            m = REG_LIST.search(code)
            if m:
                total += count_regs(m.group(1))
        elif re.match(r'^sub(?:s|w|\.w)?\s+sp,\s*(?:sp,\s*)?#(\d+)', code):
            total += int(re.match(r'^sub(?:s|w|\.w)?\s+sp,\s*(?:sp,\s*)?#(\d+)', code).group(1))
        elif re.match(r'^sub(?:s|\.w)?\s+sp,\s*sp,\s*r\d+', code) or re.match(r'^mov\s+sp,\s*r\d+', code):
            dynamic = True
        elif re.match(r'^str\S*\s+.*\[sp, #-(\d+)\]!', code):
            total += int(re.search(r'\[sp, #-(\d+)\]!', code).group(1))
        m = CALL.match(code)
        if m:
            calls.add(m.group(2))
            continue
        m = TAIL.match(code)
        if m and m.group(1) != sym.name:
            tails.add(m.group(1))
            continue
        mi = INDIRECT.match(code)
        if mi:
            reg = mi.group(2) or mi.group(3)
            if reg and regs.get(reg):
                calls.add(regs[reg])
            else:
                indirect = True
    return total, dynamic, calls, tails, indirect


def address_taken(elf):
    """Functions whose (Thumb or ARM) address is stored as a word anywhere."""
    funcs = {s.addr: s for s in elf.symbols if s.type == STT_FUNC}
    out = set()
    for sec in elf.alloc:
        if sec.type == 8:
            continue
        raw = elf.data[sec.off:sec.off + sec.size]
        for o in range(0, len(raw) - 3, 2 if sec.flags & 4 else 4):
            w, = struct.unpack_from('<I', raw, o)
            s = funcs.get(w & ~1)
            if s is not None and (w & 1) == (1 if s.thumb else 0):
                out.add(s.name)
    return out


def worst_depth(elf, roots):
    byname = {}
    for s in elf.symbols:
        if s.type == STT_FUNC:
            byname.setdefault(s.name, s)
    info = {}

    def get(n):
        if n not in info:
            s = byname.get(n)
            info[n] = frame_of(elf, s) if s else (0, False, set(), set(), False)
        return info[n]

    taken = address_taken(elf)
    notes = {'dynamic': set(), 'indirect': set(), 'recursion': set(),
             'unknown': set()}
    memo = {}
    on_path = set()

    def depth(n):
        if n in memo:
            return memo[n]
        if n in on_path:
            notes['recursion'].add(n)
            return 0, [n + ' (recursion)']
        if n not in byname:
            notes['unknown'].add(n)
        on_path.add(n)
        frame, dyn, calls, tails, ind = get(n)
        if dyn:
            notes['dynamic'].add(n)
        best, path = 0, []
        targets = set(calls) | set(tails)
        if ind:
            rule = next((r for r in INDIRECT_TARGETS if re.match(r[0], n)), None)
            if rule is None:
                notes['indirect'].add(n)        # unresolved: every candidate
                targets |= {t for t in taken if t != n}
            elif rule[1] is not None:
                targets |= {t for t in taken if re.match(rule[1], t)}
        for c in sorted(targets):
            d, p = depth(c)
            if d > best:
                best, path = d, p
        on_path.discard(n)
        memo[n] = (frame + best, ['%s (%d)' % (n, frame)] + path)
        return memo[n]

    best, path = 0, []
    for r in roots:
        d, p = depth(r)
        if d > best:
            best, path = d, p
    return best, path, notes


def reachable(elf, roots):
    """Names of every function a call tree from roots can reach, with the
    same resolution of indirect calls as worst_depth() (an unresolved one
    reaches every address-taken function)."""
    byname = {}
    for s in elf.symbols:
        if s.type == STT_FUNC:
            byname.setdefault(s.name, s)
    taken = address_taken(elf)
    seen, todo = set(), list(roots)
    while todo:
        n = todo.pop()
        if n in seen:
            continue
        seen.add(n)
        s = byname.get(n)
        if not s:
            continue
        _f, _d, calls, tails, ind = frame_of(elf, s)
        todo += list(calls | tails)
        if ind:
            rule = next((r for r in INDIRECT_TARGETS if re.match(r[0], n)), None)
            if rule is None:
                todo += [t for t in taken if t != n]
            elif rule[1] is not None:
                todo += [t for t in taken if re.match(rule[1], t)]
    return seen


def sram_stack(elf, spl_stack):
    """The SRAM stack of an SPL ELF (spl_stack: CONFIG_SPL_STACK).

    Returns a dict: reserve (gd + malloc_f, from board_init_f_alloc_reserve),
    sp0 (initial stack pointer), end (__image_copy_end), room (sp0 - end),
    depth (static worst case of board_init_f), margin (room - depth), path
    and notes as worst_depth() gives them.
    """
    res = next(s for s in elf.symbols if s.name == 'board_init_f_alloc_reserve')
    reserve = sum(int(m) for _a, _n, t in elf.insns(res)
                  for m in re.findall(r'^sub(?:s|\.w)?\s+r0,\s*(?:r0,\s*)?#(\d+)',
                                      t.split('\t@')[0].replace('\t', ' ')))
    sp0 = (spl_stack - reserve) & ~15
    end = next(a for a, names in elf.labels.items() if '__image_copy_end' in names)
    depth, path, notes = worst_depth(elf, list(SRAM_ROOTS))
    return {'top': spl_stack, 'reserve': reserve, 'sp0': sp0, 'end': end, 'room': sp0 - end,
            'depth': depth, 'margin': sp0 - end - depth, 'path': path, 'notes': notes}

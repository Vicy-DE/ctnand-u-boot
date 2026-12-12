#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
# undump.py <uart.log> <name> <out>: extract an md.b dump between "== DUMP <name> start/end"
import sys,re
d=open(sys.argv[1],'rb').read().decode('latin1')
a=d.index('== DUMP %s start'%sys.argv[2]); b=d.index('== DUMP %s end'%sys.argv[2],a)
out=bytearray(); exp=None
for l in d[a:b].splitlines():
    m=re.match(r'^([0-9a-f]{8}): ((?:[0-9a-f]{2} ){1,16})',l)
    if not m: continue
    ad=int(m.group(1),16)
    if exp is not None and ad!=exp: sys.exit('gap at %x (expected %x)'%(ad,exp))
    bs=bytes.fromhex(m.group(2).replace(' ','')); out+=bs; exp=ad+len(bs)
open(sys.argv[3],'wb').write(out); print(sys.argv[2],len(out),'bytes')

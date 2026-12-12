#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
# flips.py <uart.log> <ref.ecc>: raw bit flips per page (first 1140 bytes) of every "== HDR" dump
import sys,re
ref=open(sys.argv[2],'rb').read(); d=open(sys.argv[1],'rb').read().decode('latin1')
for m in re.finditer(r'== HDR (\S+) (\S+) start(.*?)== HDR \S+ \S+ end',d,re.S):
    pages=[]; cur=bytearray(); last=None
    for l in m.group(3).splitlines():
        mm=re.match(r'^([0-9a-f]{8}): ((?:[0-9a-f]{2} ){1,16})',l)
        if not mm: continue
        a=int(mm.group(1),16)
        if last is not None and a!=last: pages.append(bytes(cur)); cur=bytearray()
        bs=bytes.fromhex(mm.group(2).replace(' ','')); cur+=bs; last=a+len(bs)
    pages.append(bytes(cur))
    fl=[sum(bin(x^y).count('1') for x,y in zip(pg,ref[i*8832:i*8832+1140])) for i,pg in enumerate(pages)]
    print('%-4s %-7s max %3d sum %4d :'%(m.group(1),m.group(2),max(fl),sum(fl)),' '.join('%2d'%x for x in fl), '' if all(len(p)==1140 for p in pages) and len(pages)==24 else 'BAD DUMP %d'%len(pages))

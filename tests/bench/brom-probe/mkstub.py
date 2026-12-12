#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
# mkstub.py <stub.bin> <id> <out> [size]: patch the ID, pad, set eGON length and checksum
import sys,struct
d=bytearray(open(sys.argv[1],'rb').read()); ident=sys.argv[2].encode(); size=int(sys.argv[4],0) if len(sys.argv)>4 else 0x6000
i=d.index(b'ID______________'); assert len(ident)<=16
d[i:i+16]=ident.ljust(16,b' ')
d=d.ljust(size,b'\0')
struct.pack_into('<II',d,12,0x5F0A6C39,size)
s=sum(struct.unpack('<%dI'%(size//4),d))&0xffffffff
struct.pack_into('<I',d,12,s)
open(sys.argv[3],'wb').write(d)

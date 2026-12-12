#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Boot ROM probe for bench tests T15 / B-SPL64 (DESTRUCTIVE: erases and
programs the SPL blocks of the NAND).

probe.py NAME [--erase B,B] [--put ID:BLOCK:PAGE[:VARIANT]]...
         [--raw FILE:BLOCK:PAGE]... [--extrafile CMDS] [--no-reset]

Builds marker stubs (stub.S: an eGON image of the SPL's size that prints
"BROMSTUB <ID>" on UART0 and jumps back to FEL), converts them to the boot0
page format with sunxi-spl-image-builder, FEL-starts U-Boot with a script
that erases the blocks, writes each stub with `nand write.raw.noverify` and
resets. The boot ROM then starts whichever copy it accepts; the marker in
the UART log names it, and the board is back in FEL for the next run.

VARIANT: ok (default) | badsum (valid ECC, wrong eGON checksum) |
badpage20 (page 20 left erased) | eccbadN (200 flipped bits in page N).
--raw writes a file of raw pages (data + OOB) as it is.

Environment: SUNXI_FEL, UBOOT (u-boot-sunxi-with-spl.bin of a variant with
the NAND commands), BUILDER (sunxi-spl-image-builder), UART (default
/dev/ttyUSB1), WORK (default ./work). Needs pyserial, mkimage and
`make` in this directory (stub.bin)."""
import sys, os, subprocess, time, argparse
HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
FEL = os.environ.get('SUNXI_FEL', 'sunxi-fel')
UB = os.environ.get('UBOOT', TOP + '/out/ctnand-rr-bc/u-boot-sunxi-with-spl.bin')
BLD = os.environ.get('BUILDER', TOP + '/tests/work/equivalence-format/sunxi-spl-image-builder')
UART = os.environ.get('UART', '/dev/ttyUSB1')
WORK = os.environ.get('WORK', os.path.join(HERE, 'work'))
PG = 8832
ap = argparse.ArgumentParser()
ap.add_argument('name'); ap.add_argument('--erase', default=''); ap.add_argument('--put', action='append', default=[])
ap.add_argument('--raw', action='append', default=[]); ap.add_argument('--extrafile'); ap.add_argument('--extra', default=''); ap.add_argument('--pre', default=''); ap.add_argument('--no-reset', action='store_true')
ap.add_argument('--log', default=None); ap.add_argument('--wait', type=float, default=240)
a = ap.parse_args()
T = WORK + '/' + a.name; os.makedirs(T, exist_ok=True)
log = a.log or T + '/uart.log'
cmds = ['setenv stdout serial', 'setenv stderr serial', 'echo "== %s start"' % a.name]
if a.pre: cmds += a.pre.split(';')
for b in [int(x) for x in a.erase.split(',') if x != '']:
    cmds.append('nand erase 0x%x 0x200000' % (b * 0x200000))
writes = []
for i, p in enumerate(a.put):
    f = p.split(':'); ident, blk, page = f[0], int(f[1]), int(f[2]); var = f[3] if len(f) > 3 else 'ok'
    raw = T + '/%s.bin' % ident; ecc = T + '/%s.ecc' % ident
    subprocess.check_call([sys.executable, HERE + '/mkstub.py', HERE + '/stub.bin', ident, raw])
    if var == 'badsum':
        d = bytearray(open(raw, 'rb').read()); d[0x5000] ^= 0xff; open(raw, 'wb').write(d)
    subprocess.check_call([BLD, '-c', '64/1024', '-p', '8192', '-o', '640', '-u', '1024', '-e', '0x200000', '-s', '-b', raw, ecc])
    d = bytearray(open(ecc, 'rb').read()); assert len(d) == 24 * PG
    if var == 'badpage20':
        d[20 * PG:21 * PG] = b'\xff' * PG; open(ecc, 'wb').write(d)
    if var.startswith('eccbad'):          # eccbadN: 200 flipped bits in the codeword of page N
        import random; n = int(var[6:]); r = random.Random(1)
        for bit in r.sample(range(1140 * 8), 200): d[n * PG + bit // 8] ^= 1 << (bit % 8)
        open(ecc, 'wb').write(d)
    addr = 0x44000000 + i * 0x40000
    writes += ['write', '0x%x' % addr, ecc]
    cmds.append('nand write.raw.noverify 0x%x 0x%x 18' % (addr, blk * 0x200000 + page * 0x2000))
base = 0x44000000 + len(a.put) * 0x40000
for p in a.raw:
    f = p.split(':'); n = os.path.getsize(f[0]); assert n % PG == 0
    writes += ['write', '0x%x' % base, f[0]]
    cmds.append('nand write.raw.noverify 0x%x 0x%x %x' % (base, int(f[1]) * 0x200000 + int(f[2]) * 0x2000, n // PG))
    base += (n + 0xffff) & ~0xffff
if a.extrafile: cmds += open(a.extrafile).read().splitlines()
if a.extra: cmds += a.extra.split(';')
cmds.append('echo "== %s DONE"' % a.name)
if not a.no_reset: cmds.append('reset')
open(T + '/x.cmd', 'w').write('\n'.join(cmds) + '\n')
subprocess.check_call(['mkimage', '-A', 'arm', '-O', 'linux', '-T', 'script', '-C', 'none', '-d', T + '/x.cmd', T + '/x.scr'], stdout=subprocess.DEVNULL)
lg = None
if not a.log:
    lg = subprocess.Popen([sys.executable, HERE + '/uartlog.py', log, str(a.wait + 30), UART])
    time.sleep(1.5)
start = os.path.getsize(log) if os.path.exists(log) else 0
subprocess.check_call([FEL, '-p', 'uboot', UB] + writes + ['write', '0x43100000', T + '/x.scr'])
end = time.time() + a.wait; done = None; res = 'TIMEOUT'
def fel_up():
    return subprocess.run('lsusb | grep -q 1f3a:efe8', shell=True).returncode == 0
while time.time() < end:
    time.sleep(1)
    d = open(log, 'rb').read()[start:]
    if done is None and (b'== %s DONE' % a.name.encode()) in d:
        done = time.time()
        if a.no_reset: res = 'DONE(no reset)'; break
    if done:
        tail = d[d.index(b'== %s DONE' % a.name.encode()):]
        if b'BROMSTUB' in tail and b'\n' in tail[tail.index(b'BROMSTUB'):]:
            res = tail[tail.index(b'BROMSTUB'):].split(b'\r')[0].decode(); break
        if b'U-Boot SPL' in tail and time.time() - done > 6: res = 'REAL SPL BOOTED'; break
        if time.time() - done > 12 and fel_up(): res = 'FEL, UART silent'; break
if lg: lg.terminate()
time.sleep(1)
print('RESULT %s: %s | fel=%s' % (a.name, res, fel_up()))
open(WORK + '/results.txt', 'a').write('%s %s: erase=[%s] put=%s -> %s\n' % (time.strftime('%H:%M:%S'), a.name, a.erase, a.put, res))

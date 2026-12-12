#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
# uartlog.py LOG SECONDS [PORT]
import serial, sys, time
# robust UART logger: reopens the port after unplug/replug, timestamps each chunk
port, logf, secs = '/dev/ttyUSB1', sys.argv[1], float(sys.argv[2])
if len(sys.argv) > 3:
    port = sys.argv[3]
f = open(logf, 'ab')
end = time.time() + secs
s = None
while time.time() < end:
    if s is None:
        try:
            s = serial.Serial(port, 115200, timeout=0.2)
            f.write(('\n[uartlog %s port open]\n' % time.strftime('%H:%M:%S')).encode())
            f.flush()
        except Exception:
            time.sleep(0.5)
            continue
    try:
        d = s.read(16384)
    except Exception:
        try:
            s.close()
        except Exception:
            pass
        s = None
        f.write(('\n[uartlog %s port lost]\n' % time.strftime('%H:%M:%S')).encode())
        f.flush()
        continue
    if d:
        f.write(d)
        f.flush()

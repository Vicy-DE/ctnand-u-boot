#!/usr/bin/env python3
"""Zero new compiler/linker warnings.

ARM variants: every warning (file, message; positions removed, counted
with multiplicity) must also occur in out/pristine, the unpatched tree
built by build.sh with the same configuration fragments.

sandbox (test build, no unpatched baseline): no warning in a file that any
patch in patches/ touches.
"""

import collections
import glob
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
UB = os.path.dirname(HERE)
OUT = os.path.join(UB, "out")


def norm(line):
    line = re.sub(r"^.*?/build/[^/]+/", "", line)      # absolute build path
    line = re.sub(r"^(\./)+", "", line)
    line = re.sub(r":\d+(:\d+)?:", ":", line, count=1)  # line:col
    return line.strip()


def warnings(v):
    p = os.path.join(OUT, v, "warnings.txt")
    return collections.Counter(norm(l) for l in open(p) if l.strip())


def touched_files():
    files = set()
    for p in glob.glob(os.path.join(UB, "patches/**/*.patch"), recursive=True):
        files.update(re.findall(r"^\+\+\+ b/(\S+)$", open(p).read(), re.M))
    return files


def main():
    rc = 0
    if not os.path.exists(os.path.join(OUT, "pristine/warnings.txt")):
        sys.exit("check-warnings: out/pristine missing (./build.sh pristine)")
    base = warnings("pristine")
    for d in sorted(glob.glob(os.path.join(OUT, "*/warnings.txt"))):
        v = os.path.basename(os.path.dirname(d))
        if v in ("pristine", "sandbox"):
            continue
        new = warnings(v) - base
        gone = base - warnings(v)
        print("%s  %-10s %d warnings, %d new, %d fewer than pristine" %
              ("PASS" if not new else "FAIL", v, sum(warnings(v).values()),
               sum(new.values()), sum(gone.values())))
        for w, n in new.items():
            print("        new (%dx): %s" % (n, w))
        rc |= bool(new)
    if os.path.exists(os.path.join(OUT, "sandbox/warnings.txt")):
        mine = touched_files()
        hits = [w for w in warnings("sandbox") if w.split(":", 1)[0] in mine]
        print("%s  sandbox    no warning in the %d files the patches touch" %
              ("PASS" if not hits else "FAIL", len(mine)))
        for w in hits:
            print("        " + w)
        rc |= bool(hits)
    return rc


if __name__ == "__main__":
    sys.exit(main())

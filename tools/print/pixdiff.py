"""Draw page N of the source and of the printed PDF at 50 dpi and compare
pixels over the common area: proves no margin, no scaling, no offset.

    python3 -I pixdiff.py SOURCE.pdf PRINTED.pdf N [N ...]

Each page against the source, and against the source shifted by 3 px (the
control). Exit 0 when every page's mean difference is below its control's.
"""
import os
import shutil
import struct
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pngpx import px


def size(p):
    with open(p, "rb") as f:
        d = f.read()
    return struct.unpack(">II", d[16:24])


src, printed = sys.argv[1:3]
tmp = tempfile.mkdtemp(prefix="pdfpane-pixdiff-")
ok = True
try:
    for n in sys.argv[3:]:
        a, b = os.path.join(tmp, "dA.png"), os.path.join(tmp, "dB.png")
        subprocess.run(["mutool", "draw", "-q", "-r", "50", "-o", a, src, n],
                       stderr=subprocess.DEVNULL)
        subprocess.run(["mutool", "draw", "-q", "-r", "50", "-o", b, printed,
                        n], stderr=subprocess.DEVNULL)
        (wa, ha), (wb, hb) = size(a), size(b)
        ga, gb = px(a), px(b)
        tot = cnt = big = 0
        for y in range(min(ha, hb)):
            for x in range(min(wa, wb)):
                d = sum(abs(p - q) for p, q in zip(ga(x, y), gb(x, y))) / 3
                tot += d
                cnt += 1
                big += d > 64
        sh = sc = 0
        for y in range(min(ha, hb) - 3):
            for x in range(min(wa, wb) - 3):
                sh += sum(abs(p - q) for p, q in
                          zip(ga(x, y), gb(x + 3, y + 3))) / 3
                sc += 1
        mean, control = tot / cnt, sh / sc
        ok = ok and mean < control
        print("page %s: source %dx%d printed %dx%d mean|d| %.2f, px>64: %d; "
              "shifted-3px control mean|d| %.2f %s"
              % (n, wa, ha, wb, hb, mean, big, control,
                 "ok" if mean < control else "NOT BELOW THE CONTROL"))
finally:
    shutil.rmtree(tmp, ignore_errors=True)
sys.exit(0 if ok else 1)

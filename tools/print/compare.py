"""Compare the printed PDF's page boxes with the source's, page by page.

    python3 -I compare.py SOURCE.pdf PRINTED.pdf [TOLERANCE_PT]

Exit 0 when every page's box is within the tolerance (default 0.75 pt).
"""
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))
import renderer

src, printed = sys.argv[1:3]
tol = float(sys.argv[3]) if len(sys.argv) > 3 else 0.75
b = renderer.detect_backend("mupdf")
a = b.geometry(src)
p = b.geometry(printed)
print("source pages %d, printed pages %d" % (len(a), len(p)))
worst = 0
bad = []
for i, (x, y) in enumerate(zip(a, p), 1):
    d = max(abs(x.w_pt - y.w_pt), abs(x.h_pt - y.h_pt))
    worst = max(worst, d)
    if d > tol:
        bad.append((i, (round(x.w_pt, 2), round(x.h_pt, 2)),
                    (round(y.w_pt, 2), round(y.h_pt, 2))))
print("worst |delta| %.3f pt; pages off by > %g pt: %d %s"
      % (worst, tol, len(bad), bad[:8]))
sys.exit(0 if len(a) == len(p) and not bad else 1)

"""Draw pages of a source and of its pdftocairo pass at 30 dpi and compare
them (mean |d| per sample, and samples off by more than 64), worst first.

    python3 -I cmpdoc.py SOURCE.pdf CAIRO.pdf 1,2,3
"""
import os, sys, subprocess
HERE = os.path.dirname(os.path.abspath(__file__))
src, cai, pages = sys.argv[1], sys.argv[2], [int(p) for p in sys.argv[3].split(",")]
rows = []
for p in pages:
    for f, out in ((src, "s"), (cai, "c")):
        subprocess.run(["pdftoppm", "-q", "-r", "30", "-cropbox", "-png", "-f", str(p), "-l", str(p), "-singlefile", f, out])
    r = subprocess.run(["mutool", "run", os.path.join(HERE, "cmp.js"), "s.png", "c.png"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout.decode().split()
    rows.append((float(r[0]), int(r[1]), p, r[2], r[3]))
rows.sort(reverse=True)
print("pages compared %d; mean of means %.3f; worst:" % (len(rows), sum(r[0] for r in rows) / len(rows)))
for r in rows[:5]: print("  page %d mean|d| %.3f samples>64 %d sizes %s %s" % (r[2], r[0], r[1], r[3], r[4]))

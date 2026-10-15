"""Write a job progressively, as printing.Job does: the page first, then the
images one by one (renamed from .part), state.js rewritten atomically.

    python3 -I prog_writer.py SRCDIR PDF JOBDIR MODE DELAY_MS

SRCDIR holds page-NNNN.jpg drawn already (make_job.py). MODE is done,
cancel (cancelled half way), fail (the job failed half way) or fail69 (a
page that could not be drawn, then done). Prints READY, then ALL WRITTEN or
CANCELLED / FAILED.
"""
import os
import shutil
import sys
import time

sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
import printout as P
import renderer as R

src, pdf, job, mode, delay = (sys.argv[1], sys.argv[2], sys.argv[3],
                              sys.argv[4], int(sys.argv[5]) / 1000.0)
boxes = R.detect_backend("mupdf").geometry(pdf)
shutil.rmtree(job, ignore_errors=True)
os.makedirs(job)
stem = os.path.splitext(os.path.basename(pdf))[0]
with open(os.path.join(job, P.PAGE), "w", encoding="utf-8") as f:
    f.write(P.build(stem, [(i, b.w_pt, b.h_pt)
                           for i, b in enumerate(boxes, 1)], "jpg"))


def put_state(done, failed, st, reason=""):
    tmp = os.path.join(job, P.STATE_TMP)
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(P.state(done, failed, len(boxes), st, reason))
    os.replace(tmp, os.path.join(job, P.STATE))


n = len(boxes)
done, failed = [], {}
put_state(done, failed, "running")
print("READY", flush=True)
time.sleep(0.3)
for p in range(1, n + 1):
    time.sleep(delay)
    if mode == "cancel" and p == n // 2:
        put_state(done, failed, "cancelled")
        print("CANCELLED at", p, flush=True)
        sys.exit(0)
    if mode == "fail" and p == n // 2:
        put_state(done, failed, "failed", "[Errno 28] No space left on device")
        print("FAILED at", p, flush=True)
        sys.exit(0)
    s = os.path.join(src, "page-%04d.jpg" % p)
    if os.path.exists(s) and not (mode == "fail69" and p == 69):
        part = os.path.join(job, "page-%04d.part" % p)
        shutil.copy(s, part)
        os.replace(part, os.path.join(job, "page-%04d.jpg" % p))
        done.append(p)
    else:
        failed[p] = "could not be drawn"
    put_state(done, failed, "running")
put_state(done, failed, "done")
print("ALL WRITTEN", time.time(), flush=True)

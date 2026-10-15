"""Prepare a print job's folder the way printing.Job does, without Sublime.

    python3 -I make_job.py PDF OUTDIR [--backend mupdf|poppler]
                           [--pages 1,3,7-9] [--one-size] [--state done]

The job's renderer half in its own order -- copy, prepare_print (the print
rules and the permission), geometry, print.html, the chunks, state.js --
using the package's renderer.py and printout.py, so what Chromium is shown
is what Print shows it. --one-size is the control: every sheet at the first
page's size, which compare.py must catch. --state leaves state.js running,
cancelled or failed instead of done. Prints one line: the pages, the time.
"""
import argparse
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

ap = argparse.ArgumentParser()
ap.add_argument("pdf")
ap.add_argument("out")
ap.add_argument("--backend", default="mupdf")
ap.add_argument("--pages", default="all")
ap.add_argument("--one-size", action="store_true")
ap.add_argument("--state", default="done")
args = ap.parse_args()

t0 = time.time()
backend = R.detect_backend(args.backend)
shutil.rmtree(args.out, ignore_errors=True)
os.makedirs(args.out)
source = os.path.join(args.out, P.SOURCE)
shutil.copyfile(args.pdf, source)
runner = R.KillableRunner()
if not backend.prepare_print(runner, source):
    sys.exit("this PDF does not allow printing")
boxes = backend.geometry(source)
chosen = P.parse_pages(args.pages, len(boxes))
if chosen is None:
    sys.exit("bad --pages")
sheets = [(p, boxes[p - 1].w_pt, boxes[p - 1].h_pt) for p in chosen]
if args.one_size:
    sheets = [(p, sheets[0][1], sheets[0][2]) for p, _w, _h in sheets]
stem = os.path.splitext(os.path.basename(args.pdf))[0]
with open(os.path.join(args.out, P.PAGE), "w", encoding="utf-8") as f:
    f.write(P.build(stem, sheets, backend.print_ext))
planned = []
for p in chosen:
    dpi, w, h = R.print_scale(boxes[p - 1].w_pt, boxes[p - 1].h_pt)
    planned.append((p, dpi, w * h))
failed = {}
for key, (dpi, pages, pixels) in enumerate(R.print_chunks(
        planned, contiguous=backend.name == "poppler")):
    failed.update(backend.print_chunk(runner, source, args.out, pages, dpi,
                                      timeout=R.chunk_timeout(pixels),
                                      key=key))
os.unlink(source)
done = [p for p in chosen if p not in failed]
with open(os.path.join(args.out, P.STATE), "w", encoding="utf-8") as f:
    f.write(P.state(done, failed, len(chosen), args.state,
                    "a reason" if args.state == "failed" else ""))
with open(os.path.join(args.out, "dpi.txt"), "w") as f:
    f.write("\n".join("%d %s" % (p, R.dpi_arg(d)) for p, d, _px in planned))
print("%s: %d pages, %d not drawn %s, %.1f s"
      % (stem, len(chosen), len(failed), sorted(failed), time.time() - t0))

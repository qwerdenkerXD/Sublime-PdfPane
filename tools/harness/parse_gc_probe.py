"""P3: the worker's parse leaves fewer objects alive for the GC (parse-stall
round 2, 2026-11-16; design ~/.claude-scratch/pdfpane/parse-stall/
design-2.md, sections 3 and 6).

Everything a decode builds is alive until the parse is done, so each index
chunk pushed tens of thousands of dicts into the old generation, and the
full collections that followed ran on the text worker -- 16-19 per job in
the plugin host, 32-37 ms each, the GIL held. Two object_hooks let what the
parse never reads die young: the count decodes with pdftext._hollow (every
object but the one holding "pages" keeps only its keys), parse_json with
pdftext._text_block (a text block keeps its (text, box) spans, not its line
dicts).

verify.pdf's stext JSON, read by the real mutool, is repeated to ~3 MB. The
text worker's path on it -- stext's page count, then parse_json, keeping
probes_of and span_boxes per page as Viewer._deliver_index keeps them -- runs
10 times per arm, with gc.callbacks counting the collections of generations
1 and 2. Two arms in one run, on the same input, each after a gc.collect():

  old  _hollow and _text_block replaced by the plain hand-over hook
       (pdftext._hand_over): the decode before this round
  new  as shipped

  P3  new's gen-1 + gen-2 collections <= 0.6 x old's

The counts are deterministic for a given Python and input (the GC counts
allocations, not time); both arms run on this thread, where the courtesy
never sleeps. In the design's model: 78 -> 37-38. Revert either hook and the
ratio rises above 0.6 (model: the count's alone 53/78 = 0.68, parse_json's
alone 62/78 = 0.79): FAIL. The probe refuses to judge (FAIL "too few
collections") if old makes fewer than 20: the ratio would be too coarse.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 parse_gc_probe.py
"""
import gc
import json
import os
import sys
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime                                          # noqa: F401
import PdfPane.core.renderer as R
from PdfPane.core import pdftext

FIX = os.path.join(os.path.realpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "PdfPane")), "tests",
    "fixtures")
VERIFY = os.path.join(FIX, "verify.pdf")
JSON_SIZE = 3 * 1000 * 1000     # characters, ~ a 64-page chunk of pgfmanual
RUNS = 10
BAR = 0.6
FLOOR = 20                      # old's collections under this: too coarse
FAIL = []


def check(label, ok, detail=""):
    print("%-44s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


def repeated_json(raw, size):
    """The document with its pages repeated to about `size` characters,
    written as renderer._join_json writes one."""
    doc = json.loads(raw)
    times = -(-size // len(raw))
    doc["pages"] = doc["pages"] * times
    return json.dumps(doc), len(doc["pages"])


def collections(text, pages):
    """The worker path RUNS times -> ({generation: collections}, right)."""
    counted = {0: 0, 1: 0, 2: 0}

    def on_gc(phase, info):
        if phase == "start":
            counted[info["generation"]] += 1

    kept = {}
    right = True
    gc.collect()
    gc.callbacks.append(on_gc)
    try:
        for run in range(RUNS):
            right &= R._json_page_count(text) == pages
            parsed = pdftext.parse_json(text)
            right &= len(parsed) == pages
            for i, page in enumerate(parsed):
                kept[run * pages + i] = (pdftext.probes_of(page),
                                         pdftext.span_boxes(page))
            del parsed
    finally:
        gc.callbacks.remove(on_gc)
    del kept
    gc.collect()
    return counted, right


def main():
    backend = R.detect_backend("mupdf")
    with open(os.path.join(FIX, "verify.json"), encoding="utf-8") as f:
        count = json.load(f)["pages"]
    text, pages = repeated_json(
        backend.stext(VERIFY, list(range(1, count + 1)), "json",
                      page_count=count), JSON_SIZE)
    print("python %s; JSON %d chars, %d pages, %d runs per arm; gc "
          "thresholds %s" % (sys.version.split()[0], len(text), pages, RUNS,
                             gc.get_threshold()))
    with mock.patch.object(pdftext, "_hollow", pdftext._hand_over), \
            mock.patch.object(pdftext, "_text_block", pdftext._hand_over):
        old, old_right = collections(text, pages)
    new, new_right = collections(text, pages)
    for label, got in (("old", old), ("new", new)):
        print("%s: gen-0 %d, gen-1 %d, gen-2 %d" % (label, got[0], got[1],
                                                    got[2]))
    check("P3 both arms read every page", old_right and new_right,
          "old %s, new %s" % (old_right, new_right))
    before, after = old[1] + old[2], new[1] + new[2]
    if before < FLOOR:
        check("too few collections", False,
              "old made %d gen-1 + gen-2 collections, under %d" % (before,
                                                                   FLOOR))
        return
    check("P3 fewer collections (gen-1 + gen-2)", after <= BAR * before,
          "%d -> %d, ratio %.2f, bar %.1f" % (before, after, after / before,
                                              BAR))


try:
    main()
except Exception as e:
    import traceback
    traceback.print_exc()
    check("parse_gc_probe ran to its end", False, repr(e))
print()
print("FAILED: %s" % FAIL if FAIL else "all passed")
sys.exit(1 if FAIL else 0)

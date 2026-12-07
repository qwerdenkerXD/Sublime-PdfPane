"""What a closed Viewer still holds before any garbage collection (perf2,
item 2).

A closed Viewer sits in a reference cycle, so its memory goes only at a
full collection -- which an idle plugin host may not run for long. Measured
headless on pgfmanual (master 843a078): 41.4 MB of Python objects alive
after the close, until a gc.collect freed them -- the index (probe strings,
line boxes), the links and a decoded chunk. close() now drops the big
per-document stores itself (Viewer._drop_stores).

  M1  after close(), the closed Viewer's stores are empty: index_probes,
      line_boxes, text_rects, Find All's store, links_by_page, the raster
      cache, the stretched and previous-build rasters and the html memos --
      each an empty container, never None. The three this read leaves empty
      (Find All's store, stale, previous) get one entry each first.
  M2  the memory tracemalloc traces falls back near the baseline at the
      close itself, with no collection between (the collector is disabled
      from the moment the reads are done to the measurement, so no
      collection the host might or might not run can pass the row): what
      stays is at most a quarter of what the open had grown.

Everything is the shipped code with the real MuPDF backend; only `sublime`
and the view are fakes. The document is generated: 320 pages of distinct
text, 30 links each. Reverts: close() without its `self._drop_stores()`
(M1 and M2 fail); any one store's line in _drop_stores (M1 fails).

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 close_memory_probe.py
"""
import gc
import os
import shutil
import sys
import tempfile
import time
import tracemalloc

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
from buffer_view import BufferView, RealPhantom, LAID
import PdfPane.core.viewer as V
from PdfPane.core import pdftext as T
from PdfPane.core.renderer import detect_backend

sublime.Phantom = RealPhantom
FAIL = []
PAGES, LINES, LINKS = 320, 40, 30


def check(label, ok, detail=""):
    print("%-60s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


def text_and_links_pdf(path):
    """PAGES pages, each LINES lines of words of its own and LINKS link
    annotations to other pages."""
    objs = {1: b"<< /Type /Catalog /Pages 2 0 R >>",
            3: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"}
    page_ids = [10 + i * (2 + LINKS) for i in range(PAGES)]
    objs[2] = ("<< /Type /Pages /Count %d /Kids [%s] >>" % (
        PAGES, " ".join("%d 0 R" % n for n in page_ids))).encode()
    for i, pid in enumerate(page_ids):
        rows = []
        for line in range(LINES):
            words = " ".join("w%dp%dl%dk%d" % (k, i, line, (k * 7 + i) % 13)
                             for k in range(8))
            rows.append("BT /F1 9 Tf 40 %d Td (%s) Tj ET"
                        % (760 - line * 18, words))
        stream = "\n".join(rows).encode()
        objs[pid + 1] = (b"<< /Length %d >>\nstream\n" % len(stream)
                         + stream + b"\nendstream")
        links = []
        for k in range(LINKS):
            n = pid + 2 + k
            y = 760 - (k % LINES) * 18
            objs[n] = ("<< /Type /Annot /Subtype /Link /Rect [40 %d 200 %d] "
                       "/Border [0 0 0] /Dest [%d 0 R /XYZ 0 792 0] >>" % (
                           y - 2, y + 9, page_ids[(i + k + 1) % PAGES])
                       ).encode()
            links.append("%d 0 R" % n)
        objs[pid] = ("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                     "/Resources << /Font << /F1 3 0 R >> >> "
                     "/Contents %d 0 R /Annots [%s] >>" % (
                         pid + 1, " ".join(links))).encode()
    out = bytearray(b"%PDF-1.7\n")
    offsets = {}
    for number in sorted(objs):
        offsets[number] = len(out)
        out += b"%d 0 obj\n" % number + objs[number] + b"\nendobj\n"
    xref = len(out)
    size = max(objs) + 1
    out += b"xref\n0 %d\n0000000000 65535 f \n" % size
    for number in range(1, size):
        if number in offsets:
            out += b"%010d 00000 n \n" % offsets[number]
        else:
            out += b"0000000000 65535 f \n"
    out += (b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (size, xref))
    with open(path, "wb") as f:
        f.write(out)
    return path


class _Sheet:
    def __init__(self, view):
        self._view = view

    def view(self):
        return self._view


class FrontWindow:
    def id(self):
        return 424242

    def active_sheet(self):
        return _Sheet(FRONT[0])


FRONT = [None]
sublime.active_window = lambda: FrontWindow()


def settle(v, until, timeout=120.0, step=0.01):
    deadline = time.time() + timeout
    while time.time() < deadline:
        sublime.drain()
        if until():
            return True
        with v.text_cond:
            v._text_wake = True
            v.text_cond.notify()
        time.sleep(step)
    sublime.drain()
    return until()


def traced():
    return tracemalloc.get_traced_memory()[0]


TMP = tempfile.mkdtemp(prefix="close memory probe ")
try:
    path = text_and_links_pdf(os.path.join(TMP, "links and text.pdf"))
    mupdf = detect_backend("mupdf")
    tracemalloc.start(1)
    gc.collect()
    base = traced()
    view = BufferView()
    view.extent = LAID
    view.settings().set("pdf_pane_path", path)
    v = V.Viewer(view, path, mupdf)
    V.VIEWERS[view.id()] = v
    FRONT[0] = view
    v.start()
    landed = settle(v, lambda: v.layout is not None)
    v.start_search("w3p5l7", T.Flags(False, False, False), page=0)
    read = settle(v, lambda: v.index_state == "complete"
                  and v.links_state == "ready" and bool(v.cache))
    check("setup: landed, the index and the links read, pages drawn",
          landed and read, "index %s, links %s, %d rasters" % (
              v.index_state, v.links_state, len(v.cache)))
    check("setup: the stores hold the document",
          len(v.index_probes) == PAGES and len(v.line_boxes) == PAGES
          and sum(len(links) for links in v.links_by_page.values())
          == PAGES * LINKS,
          "%d probes, %d boxes, %d links" % (
              len(v.index_probes), len(v.line_boxes),
              sum(len(links) for links in v.links_by_page.values())))
    # The three stores this read leaves empty get one entry each, as a
    # Find All list (_list_store), a size change (stale) and a recompile
    # (previous) leave them, so M1 sees each go.
    some_raster = next(iter(v.cache.values()))
    v._list_store[0] = (612.0, [], [])
    with v.cond:
        v.stale[1] = some_raster
        v.previous[2] = some_raster
    # From here no collection runs until the measurement: what falls,
    # falls at the close.
    gc.disable()
    grown = traced() - base
    v.close()
    V.VIEWERS.pop(view.id(), None)
    sublime.drain()
    FRONT[0] = None
    stores = {name: getattr(v, name) for name in (
        "index_probes", "line_boxes", "text_rects", "_list_store",
        "links_by_page", "cache", "stale", "previous", "_html",
        "_spacer_html")}
    check("M1 after close() every store is an empty dict",
          all(type(store) is dict and not store
              for store in stores.values()),
          {name: len(store) if store is not None else None
           for name, store in stores.items()})
    # The probe's own references go too, as the tab's would.
    del v, view, stores
    left = traced() - base
    check("M2 traced memory near the baseline at the close, no collection",
          grown > 0 and left < grown / 4.0,
          "open +%.1f MB, after close +%.1f MB" % (grown / 1e6, left / 1e6))
finally:
    gc.enable()
    shutil.rmtree(TMP, ignore_errors=True)

print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)

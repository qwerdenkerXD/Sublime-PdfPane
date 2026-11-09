"""The text index across a reload.

His Q-R answer (2026-11-09, design v4.1 10.7), rows M-R1 and M-R2.

  * M-R1: a reload re-reads the index as the open does, for every document
    -- here verify.pdf, which has no SyncTeX data, with no search open --
    until index_state is complete and every page has its line boxes, so
    `text_near` answers True and False again rather than None. On the
    Poppler backend, which reads no structured text, a reload starts no
    index and says no index line.
  * M-R2: a reload while the index is reading a chunk. The old chunk's
    delivery is dropped (doc_gen), and the new document's chunk 0 is read
    once -- whether the old read comes back before the reload's geometry
    lands or after it. (A find step during the geometry read can read it
    twice: master's own race, W8, declared, and not driven here.)

Everything is the shipped code with the real MuPDF backend (and Poppler for
its arm); only `sublime` and the views are fakes, and the backend's stext
is wrapped to record each read and hold one in flight.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 indexing_probe.py
"""
import os
import shutil
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
from buffer_view import BufferView, RealPhantom
import PdfPane.core.viewer as V
from PdfPane.core.renderer import detect_backend

sublime.Phantom = RealPhantom
FIX = os.path.join(os.path.realpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "PdfPane")), "tests", "fixtures")
VERIFY = os.path.join(FIX, "verify.pdf")      # 70 pages: two chunks, no sidecar
SLIDES = os.path.join(FIX, "slides.pdf")      # 4 pages
FAIL = []


def check(label, ok, detail=""):
    print("%-66s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


def kick(v):
    with v.text_cond:
        v._text_wake = True
        v.text_cond.notify()


def settle(v, until, timeout=30.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        sublime.drain()
        if until():
            return True
        kick(v)
        time.sleep(0.02)
    return False


class Reads:
    """The backend's stext, wrapped: every index read recorded with the
    doc_gen it ran under, and one read held in flight on request."""

    def __init__(self, backend, viewer_box):
        self.real = backend.stext
        self.viewer_box = viewer_box    # [viewer], set once it exists
        self.calls = []                 # (doc_gen, first page, last page)
        self.hold_from = None           # hold the index read starting here
        self.entered = threading.Event()
        self.release = threading.Event()
        self.fail_held = False
        backend.stext = self

    def __call__(self, path, pages, fmt="xml", **kw):
        if fmt == "json":
            v = self.viewer_box[0]
            self.calls.append((v.doc_gen if v else None, pages[0], pages[-1]))
            if self.hold_from is not None and pages[0] == self.hold_from:
                # Read first, then held: what comes back is the file as it
                # was when the read began, as a slow read of it would be.
                self.hold_from = None
                raw = self.real(path, pages, fmt, **kw)
                self.entered.set()
                self.release.wait(60)
                if self.fail_held:
                    raise RuntimeError("held read failed on purpose")
                return raw
        return self.real(path, pages, fmt, **kw)

    def chunk0_reads(self, gen):
        return [c for c in self.calls if c[0] == gen and c[1] == 1]


def replace(path, src, mtime):
    shutil.copyfile(src, path)
    os.utime(path, (mtime, mtime))


def open_tab(path, backend):
    view = BufferView()
    view.extent = (900.0, 40000.0)
    v = V.Viewer(view, path, backend)
    V.VIEWERS[view.id()] = v
    landed = [0]
    real_reloaded = v._reloaded

    def answered(*args):
        landed[0] += 1
        real_reloaded(*args)
    v._reloaded = answered
    v.start()
    return v, landed


mupdf = detect_backend("mupdf")
N_VERIFY = len(mupdf.geometry(VERIFY))
N_SLIDES = len(mupdf.geometry(SLIDES))
check("verify.pdf spans two index chunks, slides.pdf one",
      N_VERIFY > V.INDEX_CHUNK >= N_SLIDES, "%d / %d" % (N_VERIFY, N_SLIDES))

tmp = tempfile.mkdtemp(prefix="indexing probe ")      # a space, on purpose
NOW = time.time()
try:
    # ------------------------------------------------------------------
    # M-R1: a reload re-reads the index, SyncTeX or not, search or not
    # ------------------------------------------------------------------
    doc = os.path.join(tmp, "the document.pdf")
    replace(doc, SLIDES, NOW - 3600)
    v, landed = open_tab(doc, mupdf)
    check("M-R1 the tab opens slides.pdf and indexes it",
          settle(v, lambda: v.layout is not None
                 and v.index_state == "complete"), v.index_state)
    check("M-R1 with no SyncTeX and no search: the case that never re-indexed",
          not v.sync_usable() and v.search is None,
          "sync_usable=%s search=%s" % (v.sync_usable(), v.search))
    replace(doc, VERIFY, NOW - 60)
    after = []
    real = v._reloaded

    def seen_after(*args):
        real(*args)
        after.append(v.index_state)
    v._reloaded = seen_after
    v.reload()
    settle(v, lambda: bool(after))
    check("M-R1 right after the reload lands, the index is building",
          after == ["building"], repr(after))
    check("M-R1 and it runs to complete",
          settle(v, lambda: v.index_state == "complete"), v.index_state)
    check("M-R1 every page of the new document has its line boxes",
          sorted(v.line_boxes) == list(range(N_VERIFY)),
          "%d of %d" % (len(v.line_boxes), N_VERIFY))
    boxes = v.line_boxes.get(0) or []
    on_text = None
    if len(boxes) >= 4:
        on_text = v.text_near(0, (boxes[0] + boxes[2]) / 2.0,
                              (boxes[1] + boxes[3]) / 2.0)
    check("M-R1 text_near answers True on a line again", on_text is True,
          repr(on_text))
    blank = v.text_near(11, 100.0, 100.0)    # page 12 has no text
    check("M-R1 and False on a blank page, not None", blank is False,
          repr(blank))
    v.close()

    # ------------------------------------------------------------------
    # M-R1, the Poppler arm: no structured text, so no index on a reload
    # ------------------------------------------------------------------
    try:
        poppler = detect_backend("poppler")
    except Exception as e:
        poppler = None
        check("M-R1 Poppler: the backend is installed", False, str(e))
    if poppler is not None:
        doc = os.path.join(tmp, "the poppler document.pdf")
        replace(doc, SLIDES, NOW - 3600)
        said = []
        stext_calls = [0]
        real_p = poppler.stext

        def counted(*a, **kw):
            stext_calls[0] += 1
            return real_p(*a, **kw)
        poppler.stext = counted
        v, landed = open_tab(doc, poppler)
        settle(v, lambda: v.layout is not None)
        # What the OPEN does on Poppler is master's and not this row's (W7
        # read it, nobody had run it): printed, not checked.
        settle(v, lambda: v.index_state != "building", timeout=10.0)
        print("    (Poppler open, master's: index_state=%s, find line=%r)"
              % (v.index_state, v.view._st.get("pdfpane_find")))
        real_say = v._set_search_status

        def recorded(text):
            said.append(text)
            real_say(text)
        v._set_search_status = recorded
        calls_before = stext_calls[0]
        replace(doc, VERIFY, NOW - 60)
        landed[0] = 0
        v.reload()
        check("M-R1 Poppler: the reload lands",
              settle(v, lambda: landed[0] > 0) and v.n_pages() == N_VERIFY,
              "%d pages" % v.n_pages())
        for _ in range(25):                  # let any index run and fail
            settle(v, lambda: False, timeout=0.02)
        check("M-R1 Poppler: no index is started (index_state stays absent)",
              v.index_state == "absent", v.index_state)
        check("M-R1 Poppler: no structured text is asked for",
              stext_calls[0] == calls_before,
              "%d read(s)" % (stext_calls[0] - calls_before))
        check("M-R1 Poppler: and no index line is said",
              not any("index" in (t or "") for t in said), repr(said))
        v.close()

    # ------------------------------------------------------------------
    # M-R2: a reload during a running index
    # ------------------------------------------------------------------
    def reload_mid_index(old_back_first):
        """Open verify.pdf with its chunk 0 held, replace it by slides.pdf
        and reload. `old_back_first`: the held read comes back during the
        geometry read (before _reloaded), else after it."""
        backend = detect_backend("mupdf")
        box = [None]
        reads = Reads(backend, box)
        reads.hold_from = 1
        doc = os.path.join(tmp, "mid index %d.pdf" % old_back_first)
        replace(doc, VERIFY, NOW - 3600)
        v, landed = open_tab(doc, backend)
        box[0] = v
        tag = "M-R2 (old read back %s _reloaded)" % (
            "before" if old_back_first else "after")
        settle(v, lambda: v.layout is not None)
        check(tag + ": the open's chunk 0 is in flight",
              reads.entered.wait(30) and v.index_state == "building",
              v.index_state)
        old_gen = v.doc_gen
        replace(doc, SLIDES, NOW - 60)
        geometry_done = threading.Event()
        real_geometry = backend.geometry

        def geometry(*a, **kw):
            try:
                return real_geometry(*a, **kw)
            finally:
                geometry_done.set()
        backend.geometry = geometry
        landed[0] = 0
        v.reload()                           # no drain: _reloaded waits
        geometry_done.wait(30)
        new_gen = v.doc_gen
        if old_back_first:
            reads.release.set()
            # The worker returns the old read; give it time to take any
            # request queued in the meantime, as a double start would.
            deadline = time.time() + 1.5
            while time.time() < deadline and not reads.chunk0_reads(new_gen):
                kick(v)
                time.sleep(0.02)
            settle(v, lambda: landed[0] > 0)
        else:
            settle(v, lambda: landed[0] > 0)
            reads.release.set()
        check(tag + ": the reload landed with a new doc_gen",
              landed[0] > 0 and new_gen != old_gen
              and v.n_pages() == N_SLIDES,
              "gen %s -> %s, %d pages" % (old_gen, new_gen, v.n_pages()))
        check(tag + ": the new index runs to complete",
              settle(v, lambda: v.index_state == "complete"), v.index_state)
        # A second start shows only once its read has run: count after the
        # worker has had time to take anything still asked for.
        settle(v, lambda: False, timeout=1.0)
        check(tag + ": the old chunk's delivery is dropped",
              sorted(v.line_boxes) == list(range(N_SLIDES))
              and sorted(v.index_probes) == list(range(N_SLIDES)),
              "line_boxes keys %s" % sorted(v.line_boxes)[-3:])
        new_reads = reads.chunk0_reads(new_gen)
        check(tag + ": chunk 0 read once for the new doc_gen",
              len(new_reads) == 1, repr(new_reads))
        check(tag + ": and no chunk read twice for it",
              len(set(c for c in reads.calls if c[0] == new_gen))
              == len([c for c in reads.calls if c[0] == new_gen]),
              repr([c for c in reads.calls if c[0] == new_gen]))
        v.close()

    reload_mid_index(True)
    reload_mid_index(False)
finally:
    shutil.rmtree(tmp, ignore_errors=True)


print()
print("FAILED: %s" % FAIL if FAIL else "all passed")
sys.exit(1 if FAIL else 0)

"""The text index across a reload, and the menu row that says it is building.

Design v4.1 10.10 and his Q-R answer (2026-11-09), rows M-R1, M-R2, M-I1.

  * M-R1: a reload re-reads the index as the open does, for every document
    -- here verify.pdf, which has no SyncTeX data, with no search open --
    until index_state is complete and every page has its line boxes, so
    `text_near` answers True and False again rather than None. On the
    Poppler backend, which reads no structured text, a reload starts no
    index and says no index line.
  * M-R2: a reload while the index is reading a chunk. The old chunk's
    delivery is dropped (doc_gen), and the new document's chunk 0 is read
    once -- whether the old read comes back before the reload's geometry
    lands or after it. (A find step during the geometry read reads nothing
    since index-order v2: index_order_probe.py, row I8.)
  * Not while the reads gate is closed (declined, paused), and again once
    reads resume -- the put-back and the declined state's Reload.
  * The same row while the pressed page's picture scan is still to come
    (his decision of 2026-11-13): "Indexing ... page N: Image follows",
    only while that scan will come, gone once it has landed.
  * M-I1: `pdf_pane_index_note`, the menu's first row, through the real
    command over synthetic presses, while verify.pdf's second chunk is held
    in flight: shown on an unindexed page and naming it, NOT shown on the
    blank pages 12 and 13 of the delivered first chunk (they hold an empty
    array: indexed, with no text), nor on an indexed page, off the paper,
    after a failed index, before one starts, once complete, or on a backend
    with no structured text -- in a fake that never offers a scan, so no
    page's picture scan is to come there; the scan's arm, a failed index's
    included, is the "scan row" and "gate" rows'. Never enabled, and its
    run does nothing.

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
from buffer_view import BufferView, RealPhantom, LAID
import PdfPane.core.viewer as V
import PdfPane.core.pdfpane as P
from PdfPane.core.layout import Layout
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
    view.extent = LAID
    v = V.Viewer(view, path, backend)
    V.VIEWERS[view.id()] = v
    landed = [0]
    real_reloaded = v._reloaded

    def answered(*args, **kwargs):
        landed[0] += 1
        real_reloaded(*args, **kwargs)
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

    def seen_after(*args, **kwargs):
        real(*args, **kwargs)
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
        # Pumped, not waited on: an index chunk is taken only once every
        # owed delivery has landed (copy-image design v4.1 10.12, row
        # 4.31), and the open's links, annotations and outline are
        # delivered on the UI thread this loop stands for.
        check(tag + ": the open's chunk 0 is in flight",
              settle(v, reads.entered.is_set)
              and v.index_state == "building", v.index_state)
        old_gen = v.doc_gen
        replace(doc, SLIDES, NOW - 60)
        geometry_done = threading.Event()
        real_geometry = backend.geometry
        real_outlined = backend.geometry_outline

        def geometry(*a, **kw):
            try:
                return real_geometry(*a, **kw)
            finally:
                geometry_done.set()

        def outlined(*a, **kw):
            # The read the viewer makes on the real MuPDF backend (the
            # section drop's Part 1): the geometry and the outline in one.
            try:
                return real_outlined(*a, **kw)
            finally:
                geometry_done.set()
        backend.geometry = geometry
        backend.geometry_outline = outlined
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


# ----------------------------------------------------------------------
# M-I1: the indexing row, through the real command
# ----------------------------------------------------------------------
WIDTH = 800
HEADER = 30.0


class FakeWindow:
    def id(self): return 7
    def views(self, include_transient=False): return []
    def focus_view(self, view): pass
    def num_groups(self): return 1
    def active_view_in_group(self, group): return view


class FakeView(sublime.ViewPhantoms):  # the buffer's phantoms (harness)
    def __init__(self):
        self._status = {}
        self._settings = sublime._Settings()
        self.window_ = FakeWindow()
        self.scroll = 0.0

    def line_height(self): return 18.0
    def id(self): return 77
    def is_valid(self): return True
    def window(self): return self.window_
    def viewport_position(self): return (0.0, self.scroll)
    def em_width(self): return 8.25  # the shield's 11 (Consolas, rig RI-4)
    def viewport_extent(self): return (float(WIDTH) + 40, 900.0)
    def set_viewport_position(self, pos, animate=True): self.scroll = pos[1]
    def text_point(self, row, col): return row
    def set_status(self, k, val): self._status[k] = val
    def erase_status(self, k): self._status.pop(k, None)
    def settings(self): return self._settings
    def style(self): return {"background": "#303841", "foreground": "#d8dee9"}
    def size(self): return 0

    def window_to_layout(self, point):
        x, y = point
        return (float(x), float(y) - HEADER + self.scroll)


backend = detect_backend("mupdf")
box = [None]
reads = Reads(backend, box)
reads.hold_from = V.INDEX_CHUNK + 1         # chunk 1: pages 65-70
view = FakeView()
view.settings().set("pdf_pane", True)
v = V.Viewer(view, VERIFY, backend)
box[0] = v
V.VIEWERS[view.id()] = v
v.layout = Layout(backend.geometry(VERIFY), chrome=24.0)
v.layout.set_width(WIDTH)
v.width = WIDTH
v.tab_place.visible = (0, 2)
v._ranges = [v.tab_place.visible]
# The buffer one line per page, as write_buffer leaves it, so the pages are
# pushed: since the drawn window (2026-12-02) a press on a page not drawn
# answers "Redrawing ... page N" (redrawing(), the review's V-6).
view.size = lambda: v.n_pages() - 1
note = P.PdfPaneIndexNoteCommand(view)


def event_on(page, x_pt=None, y_pt=None):
    """A menu press at a point of `page` in stext units (its middle by
    default), in window coordinates -- the view on that page first, its
    window drawn, as the reader presses only what he sees."""
    view.scroll = v.layout.offsets()[page]
    v.apply_phantoms()
    w_pt = v.layout.boxes[page].w_pt
    scale = v.layout.page_size(page)[0] / w_pt
    x_pt = w_pt / 2.0 if x_pt is None else x_pt
    y_pt = 100.0 if y_pt is None else y_pt
    top = v.layout.offsets()[page] + v.layout.chrome
    return {"button": 2, "modifier_keys": {},
            "x": x_pt * scale + v.paper_left(),
            "y": top + y_pt * scale + HEADER - view.scroll}


def row(event):
    """(shown, enabled, text) as the menu would ask them, in that order."""
    shown = note.is_visible(event=event)
    return shown, note.is_enabled(event=event), note.description(event=event)


v.start_index()
check("M-I1 chunk 0 delivered, chunk 1 held in flight",
      settle(v, reads.entered.is_set)
      and 0 in v.line_boxes and v.index_state == "building",
      "%s, %d pages indexed" % (v.index_state, len(v.line_boxes)))
check("M-I1 the fixture: pages 12 and 13 are indexed with no text ([])",
      11 in v.line_boxes and 12 in v.line_boxes
      and len(v.line_boxes[11]) == 0 and len(v.line_boxes[12]) == 0,
      repr((v.line_boxes.get(11), v.line_boxes.get(12))))
check("M-I1 and the document has no SyncTeX", not v.sync_usable())

# Copy > Image's wait is named only where it can show (design v4.1 10.10,
# pictures_possible); the master rows below have no clipboard route, as on
# master. The harness's default fake route comes back for 10.10's rows.
sublime.ROUTE[0] = None
del V._ROUTE[:]
shown, enabled, text = row(event_on(65))
check("M-I1 an unindexed page while building: the row is shown", shown)
check("M-I1 naming the pressed page, 1-based, and nothing waiting",
      text == "Indexing … page 66", repr(text))
check("M-I1 never enabled", enabled is False, repr(enabled))
status_before = dict(view._status)
check("M-I1 its run does nothing",
      note.run(None, event=event_on(65)) is None
      and view._status == status_before and v.index_state == "building")
check("M-I1 with no event, the page the press cached",
      note.description() == "Indexing … page 66",
      repr(note.description()))
check("M-I1 and no event alone shows nothing", note.is_visible() is False)
check("M-I1 the last page too", row(event_on(N_VERIFY - 1))[:1] == (True,)
      and row(event_on(N_VERIFY - 1))[2] == "Indexing … page %d"
      % N_VERIFY, repr(row(event_on(N_VERIFY - 1))))

real_sync = v.sync_usable
v.sync_usable = lambda: True
check("M-I1 with SyncTeX usable it names the source lookup",
      row(event_on(65))[2]
      == "Indexing … page 66: source lookup follows",
      repr(row(event_on(65))[2]))
v.sync_usable = real_sync

sublime.ROUTE[0] = sublime.FakeRoute()
del V._ROUTE[:]
check("10.10 with a clipboard route on MuPDF it names Image, which waits "
      "for the page's scan",
      V.pictures_possible(v.backend)
      and row(event_on(65))[2] == "Indexing … page 66: Image follows",
      repr(row(event_on(65))[2]))
v.sync_usable = lambda: True
check("10.10 and Image before the source lookup",
      row(event_on(65))[2]
      == "Indexing … page 66: Image and source lookup follow",
      repr(row(event_on(65))[2]))
v.sync_usable = real_sync

check("M-I1 W2: not on blank page 12, indexed with no text",
      row(event_on(11))[0] is False, repr(row(event_on(11))))
check("M-I1 W2: nor on blank page 13", row(event_on(12))[0] is False)
check("M-I1 nor on an indexed page with text", row(event_on(0))[0] is False)
top_of_2 = v.layout.offsets()[1]
off = {"button": 2, "modifier_keys": {}, "x": 120.0,
       "y": top_of_2 + 1.0 + HEADER - view.scroll}
check("M-I1 the off-paper press is off the paper (the fixture)",
      note.point_under(off) is None)
check("M-I1 nor off the paper", note.is_visible(event=off) is False)
check("M-I1 the enabled answer is False there too",
      note.is_enabled(event=off) is False)

real_backend = v.backend
v.backend = detect_backend("poppler")
check("M-I1 nor on a backend that reads no structured text",
      v.backend.supports_stext is False
      and note.is_visible(event=event_on(65)) is False)
v.backend = real_backend

# The held chunk fails: "failed", and nothing more will come.
reads.fail_held = True
reads.release.set()
check("M-I1 the held chunk fails the index",
      settle(v, lambda: v.index_state == "failed"), v.index_state)
check("M-I1 not after a failed index while no view wants a scan (this "
      "fake offers none; the scan's arm after a failed index is the gate "
      "rows')", row(event_on(65))[0] is False)

v._drop_text()
check("M-I1 not before an index starts (absent)",
      v.index_state == "absent" and row(event_on(65))[0] is False,
      v.index_state)

v.start_index()
check("M-I1 the index runs to complete",
      settle(v, lambda: v.index_state == "complete"), v.index_state)
check("M-I1 not once complete", row(event_on(65))[0] is False)
v.index_state = "complete"
del v.line_boxes[65]
check("M-I1 not when complete, even on a page missing from the boxes",
      row(event_on(65))[0] is False)
v.close()


# ----------------------------------------------------------------------
# The row while the pressed page's picture scan is still to come (his
# decision of 2026-11-13: "for the user there is no difference between
# images and text. Both are scanned ... So same wording, but also
# appearing during image scan"). pictures.pdf, its index complete, the
# scan of its screen pages held in flight: the row says "Indexing ...
# page N: Image follows" -- Image alone, the source lookup answers by then
# -- and only while that scan will come: not without a route, not on a
# backend that scans no pictures, not in the declined state, not on a
# FAILED page, not on a page the render failed; and gone once the scan has
# landed. (Both waiting, "Image and source lookup follow", is 10.10's
# check above.) Reverts: is_visible without scan_coming; each condition
# of scan_coming dropped; the source lookup named in the scan's arm.
# ----------------------------------------------------------------------

class HeldScan:
    """The backend's pictures(), wrapped: every scan job held until
    released, then answered by the real scan."""

    def __init__(self, backend):
        self.real = backend.pictures
        self.entered = threading.Event()
        self.release = threading.Event()
        backend.pictures = self

    def __call__(self, path, pages, **kw):
        self.entered.set()
        self.release.wait(60)
        return self.real(path, pages, **kw)


PICTURES = os.path.join(FIX, "pictures.pdf")
sublime.ROUTE[0] = sublime.FakeRoute()
del V._ROUTE[:]
pback = detect_backend("mupdf")
held = HeldScan(pback)
view = FakeView()
view.settings().set("pdf_pane", True)
v = V.Viewer(view, PICTURES, pback)
V.VIEWERS[view.id()] = v
v.layout = Layout(pback.geometry(PICTURES), chrome=24.0)
v.layout.set_width(WIDTH)
v.width = WIDTH
v.tab_place.visible = (0, 2)
v._ranges = [v.tab_place.visible]
# The buffer one line per page, as write_buffer leaves it, so the pages are
# pushed: since the drawn window (2026-12-02) a press on a page not drawn
# answers "Redrawing ... page N" (redrawing(), the review's V-6).
view.size = lambda: v.n_pages() - 1
note = P.PdfPaneIndexNoteCommand(view)
v.start_index()
check("scan row: the plant -- pictures.pdf indexed, nothing scanned",
      settle(v, lambda: v.index_state == "complete") and not v.pictures
      and V.pictures_possible(v.backend), v.index_state)
check("scan row: before the scan is offered, no row (no view wants it)",
      row(event_on(0))[0] is False)
v._offer_scan([0, 1, 2], [(0, 2)], set())
check("scan row: the plant -- the screen job held in flight",
      settle(v, held.entered.is_set) and not v.pictures)
shown, enabled, text = row(event_on(0))
check("scan row: indexed, its scan to come: shown, Image alone",
      shown and enabled is False and text == "Indexing … page 1: Image "
      "follows", repr((shown, text)))
check("scan row: and on a page of the chunk off screen",
      row(event_on(20))[:1] == (True,), repr(row(event_on(20))))
v.sync_usable = lambda: True
check("scan row: with SyncTeX usable still Image alone (the lookup answers)",
      row(event_on(0))[2] == "Indexing … page 1: Image follows",
      repr(row(event_on(0))[2]))
del v.sync_usable

sublime.ROUTE[0] = None
del V._ROUTE[:]
check("scan row: not without a clipboard route", row(event_on(0))[0] is False)
sublime.ROUTE[0] = sublime.FakeRoute()
del V._ROUTE[:]
v.backend.supports_pictures = False
check("scan row: not on a backend that scans no pictures",
      row(event_on(0))[0] is False)
del v.backend.supports_pictures
check("scan row: the plant -- shown again with both",
      row(event_on(0))[0] is True)

claim = v.claim
v._enter(V.declined.CHANGED, V.file_state(PICTURES))
check("scan row: not in the declined state (no scan runs there)",
      v.reads_open is False and row(event_on(0))[0] is False,
      repr((v.disk, row(event_on(0)))))
v._enter(V.declined.CLAIMED, claim)
check("scan row: the plant -- claimed again, shown again",
      v.reads_open and row(event_on(0))[0] is True)

with v.text_cond:
    v._scan.fail([20], "the probe's FAILED page")
check("scan row: not on a FAILED page", row(event_on(20))[0] is False)
check("scan row: the plant -- its neighbour still shown",
      row(event_on(21))[0] is True)
v._scan.render_failed = frozenset([25])
check("scan row: not on a page the render failed, which is never scanned",
      row(event_on(25))[0] is False)
v._scan.render_failed = frozenset()

# Review 13's F1: the scan is booked on the text worker, so it can land
# between the menu's is_visible and its description. The row was shown;
# the scan lands with the UI thread still in the menu (no drain); the
# description then names nothing that no longer waits -- the page alone.
# Revert: the names by possibility (pictures_possible, sync_usable).
v.sync_usable = lambda: True
shown_then = note.is_visible(event=event_on(0))
held.release.set()
deadline = time.time() + 30
while time.time() < deadline and 0 not in v.pictures:
    kick(v)                 # the worker only: the UI queue is not run
    time.sleep(0.01)
text_now = note.description(event=event_on(0))
check("scan row: the plant -- shown, then the scan booked mid-menu",
      shown_then is True and 0 in v.pictures, repr(shown_then))
check("scan row: so the description names nothing (the page alone)",
      text_now == "Indexing … page 1", repr(text_now))
del v.sync_usable
check("scan row: the scan lands", settle(v, lambda: 0 in v.pictures
                                         and v._scan.running is None))
check("scan row: gone once the page is scanned",
      row(event_on(0))[0] is False, repr(row(event_on(0))))
v.close()


# ----------------------------------------------------------------------
# The index's half of the row while the reads gate is closed (the
# coordinator's decision of 2026-11-13, his severity rule): nothing reads
# the file while the reads gate is closed -- `changed`, `writing`,
# `reloading`, `gone`, or paused; here `changed` and paused -- so no index
# moves, and
# "Indexing ... page N" is not said there; it is said again once reads
# resume -- the put-back, and the declined state's Reload, which re-reads
# the document and builds its index again. A real tab of verify.pdf, its
# second index chunk held in flight; page 66 the unindexed page pressed.
# Revert: indexing() without the reads gate.
# ----------------------------------------------------------------------

gate_tmp = tempfile.mkdtemp(prefix="indexing gate ")
try:
    gback = detect_backend("mupdf")
    gbox = [None]
    greads = Reads(gback, gbox)
    greads.hold_from = V.INDEX_CHUNK + 1
    gdoc = os.path.join(gate_tmp, "the declined document.pdf")
    replace(gdoc, VERIFY, NOW - 3600)
    tab, landed = open_tab(gdoc, gback)
    gbox[0] = tab
    gnote = P.PdfPaneIndexNoteCommand(tab.view)
    # The press resolved to page 66 (the menu's mapping is M-I1's above).
    gnote._pressed_page = lambda event: 65

    def gshown():
        return gnote.is_visible(event={})
    check("gate: the plant -- chunk 1 held, page 66 unindexed, shown",
          settle(tab, greads.entered.is_set) and tab.reads_open
          and tab.index_state == "building" and 65 not in tab.line_boxes
          and gshown(), repr((tab.index_state, tab.reads_open)))
    # The tab on page 66, as the reader presses only what he sees: since the
    # drawn window (2026-12-02) a page not drawn shows the "Redrawing" row
    # whatever the index does (redrawing(), the review's V-6).
    tab.tab_place.goto(66, remember=False)
    # Review 13's F2 (a): a page still waiting for its index chunk is
    # indexing()'s, never scan_coming()'s -- even with its chunk wanted by
    # a view, as a far jump makes it. Revert: scan_coming without its
    # index condition.
    tab._offer_scan([65], [(65, 65)], set())
    check("gate: an unindexed page, its chunk wanted: indexing, not "
          "scan_coming", tab.indexing(65) is True
          and tab.scan_coming(65) is False,
          repr((tab.indexing(65), tab.scan_coming(65))))
    claim = tab.claim
    tab._pause()
    check("gate: not while paused (the reads gate closed)",
          tab.reads_open is False and gshown() is False)
    tab._enter(V.declined.CLAIMED, claim)
    check("gate: shown again once reads resume (claimed)",
          tab.reads_open and gshown() is True)
    replace(gdoc, VERIFY, NOW - 60)         # the file changes on disk
    tab._enter(V.declined.CHANGED, V.file_state(gdoc))
    check("gate: not in the declined state, page 66 still unindexed",
          tab.disk[0] == V.declined.CHANGED and tab.index_state == "building"
          and 65 not in tab.line_boxes and gshown() is False,
          repr((tab.disk[0], tab.index_state)))
    # The declined state's Reload: the document read again, its index built
    # again, chunk 1 held once more.
    first = greads.release
    greads.entered, greads.release = threading.Event(), threading.Event()
    greads.hold_from = V.INDEX_CHUNK + 1
    first.set()
    before = landed[0]
    tab.reload()
    check("gate: the Reload lands and the index builds again, chunk 1 held",
          settle(tab, lambda: landed[0] > before and greads.entered.is_set())
          and tab.disk[0] == V.declined.CLAIMED
          and tab.index_state == "building" and 65 not in tab.line_boxes,
          repr((landed[0], tab.disk[0], tab.index_state)))
    check("gate: shown again once the tab is reloaded and indexing resumes",
          gshown() is True)
    # Review 13's F2 (b): the index fails with page 66 unindexed; the scan
    # queue then takes every page, so its scan still comes, and the row
    # says so until it lands. Revert: scan_coming not after a failed index.
    gheld = HeldScan(gback)
    tab._offer_scan([65], [(65, 65)], set())
    greads.fail_held = True
    greads.release.set()
    check("gate: the plant -- the index failed, page 66 unindexed",
          settle(tab, lambda: tab.index_state == "failed")
          and 65 not in tab.line_boxes and 65 not in tab.pictures,
          tab.index_state)
    check("gate: after a failed index, its scan to come: shown, Image alone",
          gshown() is True and gnote.description(event={})
          == "Indexing … page 66: Image follows",
          repr(gnote.description(event={})))
    gheld.release.set()
    check("gate: the scan lands after the failed index",
          settle(tab, lambda: 65 in tab.pictures), repr(sorted(tab.pictures)))
    check("gate: and the row is gone", gshown() is False)
    tab.close()
finally:
    shutil.rmtree(gate_tmp, True)

print()
print("FAILED: %s" % FAIL if FAIL else "all passed")
sys.exit(1 if FAIL else 0)

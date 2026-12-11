"""The text index reads the chunk on screen first (index-order design v2,
his decision to Q-E, 2026-11-09; rows I1-I17).

  * I1-I3: the first read is the screen's chunk (897-960 for p. 900); a
    jump while a chunk is in flight is followed at the next chunk; a clone
    on screen is read with the tab, the lower page first.
  * I4: two finds typed while the first chunk is in flight read every
    chunk once (F2: master read every later chunk twice).
  * I5: with the open's link, annotation and outline passes held, End right
    after the open makes the first index read the last chunk (A4: the
    request still queued follows the screen).
  * I6: a find step outstanding is served first, while it waits on a
    candidate's XML too (A3), backward and wrapping forward.
  * I7: the note: a hit beyond pages not indexed yet says how many it
    passed, in the past tense, singular for one (his Q1, (b); B4, B6).
  * I8-I10, I16, I17: the reload's hold. Nothing is read during the
    geometry read; the first pick after it uses the new numbering (A1); a
    Find All in the window lists the new document (A2, F6); a failed
    reload leaves the index failed until a good one, and every find, count
    and new query says so (A5, B2); a find parked before a reload is
    re-driven (B3).
  * I11: a dead text worker's chunk is read again (A6). I12: after Save
    As's "absent" (C-11) every chunk is read once more. I13: Poppler starts
    no index, at an open or a reload (F4). I14: Status's SyncTeX index
    line (A10). I15: inverse search's line on a page with no index (F5, B1).
    I18: Find All leaves no find step parked, so a reload after it does
    not scroll the view to a hit; nor does Find All again on a held,
    finished list after Escape (list_rebind), nor on a resumed one.
  * I19-I21 (reload-bands): an index chunk that proposes a page on screen
    asks for its band, also when the page's render landed first -- after a
    reload (I19) and for a find typed while the index builds (I20); a
    chunk that proposes nothing on screen asks nothing, and a page the
    walk asks for in the same delivery is read once (I21).

The rows with "real" run the shipped Viewer on the real MuPDF backend (and
Poppler for I13) and real files in folders whose names have spaces: I7 on a
1,300-page PDF written here, "needle" on pp. 898 and 1000 (the second
attack's `big doc.pdf`, generated rather than shipped); I19 and I20 on a
70-page one, "needle" on pp. 1-30; I8-I10, I14's
failed arm, I15's reload arms, I16 and I17 on verify.pdf (70 pages)
replaced by inherited-box.pdf (21). The others run it on a fake backend
that records every read and holds one on request, with over-inclusive
candidates as the index makes them: the index says the word, the XML does
not. The screen's ranges are always written by the shipped sync_wanted
from a view that scrolls. Where a fake row stubs something, it says so.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 index_order_probe.py [ROW ...]
"""
import array
import contextlib
import io
import os
import re
import shutil
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
from buffer_view import BufferView, RealPhantom, LAID
import PdfPane.core.viewer as V
import PdfPane.core.status as S
import PdfPane.core.pdfpane as P
from PdfPane.core import listing, pdftext
from PdfPane.core.layout import Layout
from PdfPane.core.renderer import detect_backend

sublime.Phantom = RealPhantom
FIX = os.path.join(os.path.realpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "PdfPane")), "tests", "fixtures")
VERIFY = os.path.join(FIX, "verify.pdf")              # 70 pages
INHERITED = os.path.join(FIX, "inherited-box.pdf")    # 21 pages
SLIDES = os.path.join(FIX, "slides.pdf")              # 4 pages
CHUNK = V.INDEX_CHUNK
ONLY = set(sys.argv[1:])
FAIL = []
TMP = tempfile.mkdtemp(prefix="index order probe ")   # a space, on purpose


def check(label, ok, detail=""):
    print("%-70s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


def kick(v):
    with v.text_cond:
        v._text_wake = True
        v.text_cond.notify()


def settle(v, until, timeout=30.0):
    """Drain the UI queue as Sublime's would (every 2 ms) until `until`."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        sublime.drain()
        if until():
            return True
        kick(v)
        time.sleep(0.002)
    return False


class Sink(listing.Holder):
    """Find All's list, as the Viewer's driver sees it (core/matches.py is
    its real one): the rows and statuses it was given."""

    def __init__(self):
        self.rows, self.statuses = [], []

    def list_rows(self, rows):
        self.rows.extend(rows)

    def list_status(self, status):
        self.statuses.append(status)

    @property
    def last(self):
        return self.statuses[-1] if self.statuses else None

    def finished(self):
        return self.last is not None and self.last.state in ("done",
                                                            "capped")


def find_line(v):
    return v.view._st.get("pdfpane_find") if hasattr(v.view, "_st") \
        else v.view._status.get("pdfpane_find")


# The page a current-match line names, in every form of listing.count_words
# ("match K of M (page P)", "...; page P, i of n on that page", "page P,
# match i of n on that page; at least F in all so far"): None for another
# line. Since the count, the line's words are listing's, so a row asks the
# page, the cursor and the note, not the exact string.
_LINE_PAGE = re.compile(r"^PdfPane: '.*' -- (?:match [\d,]+ of .*?"
                        r"(?:\(page (\d+)\)|; page (\d+),)|page (\d+), "
                        r"match )")


def line_page(line):
    match = _LINE_PAGE.match(line or "")
    return int(next(g for g in match.groups() if g)) if match else None


ROWS = []


def row(name):
    def register(function):
        ROWS.append((name, function))
        return function
    return register


# ----------------------------------------------------------------------
# The fake backend and the tab it is drawn in
# ----------------------------------------------------------------------

class Box:
    def __init__(self):
        self.w_pt, self.h_pt = 600.0, 800.0


class FakeBackend:
    """Records every read, 0-based, in the order the worker made them.
    `needles`: pages whose text has "needle"; `false`: pages whose index
    says it and whose XML does not (an over-inclusive candidate)."""
    name = "mupdf"
    supports_stext = True
    supports_invert = True
    supports_outline = True
    supports_annotations = True
    supports_links = True
    supports_pictures = False    # no scan: Copy > Image is not this probe's
    speed_factor = 1.0

    def __init__(self, needles=(), false=(), delay=0.002):
        self.needles = set(needles)
        self.false = set(false)
        self.delay = delay
        self.reads = []                 # (form, first, last)
        self.hold = {}                  # json read's first page -> Event
        self.entered = {}               # json read's first page -> Event
        self.passes = threading.Event()  # the open's three passes wait here
        self.passes.set()
        self.die_at = None              # a json read that kills the worker
        self.fail_at = None             # a json read that fails

    def json_reads(self):
        return [first for form, first, _last in self.reads if form == "json"]

    def stext(self, path, pages, form="json", page_count=None,
              password=None):
        first, last = pages[0] - 1, pages[-1] - 1
        self.reads.append((form, first, last))
        if form == "json":
            if self.entered.get(first) is not None:
                self.entered[first].set()
            if self.hold.get(first) is not None:
                self.hold[first].wait(60)
            if self.die_at == first:
                self.die_at = None
                raise SystemExit("the text worker dies (a BaseException)")
            if self.fail_at == first:
                raise RuntimeError("chunk %d-%d failed on purpose"
                                   % (first + 1, last + 1))
        time.sleep(self.delay)
        if form == "json":
            return '{"pages":[%s]}' % ",".join(
                '{"blocks":[{"type":"text","bbox":{"x":0,"y":0,"w":10,'
                '"h":10},"lines":[{"bbox":{"x":0,"y":0,"w":10,"h":10},'
                '"text":"%s"}]}]}'
                % ("needle" if p - 1 in self.needles | self.false else "hay")
                for p in pages)
        out = []
        for p in pages:
            text = "needle" if p - 1 in self.needles else "hay"
            chars = "".join('<char quad="%d 0 %d 0 %d 12 %d 12" c="%s"/>'
                            % (i * 6, i * 6 + 6, i * 6, i * 6 + 6, c)
                            for i, c in enumerate(text))
            out.append('<page id="page%d" width="600" height="800"><block>'
                       '<line>%s</line></block></page>' % (p, chars))
        return "<document>%s</document>" % "".join(out)

    def links(self, path, password=None):
        self.passes.wait(60)
        return []

    def annotations(self, path, password=None):
        self.passes.wait(60)
        return []

    def outline(self, path, password=None):
        self.passes.wait(60)
        return []


def fake_tab(n_pages, backend, page=1):
    """A tab of `n_pages` fake pages in a view that scrolls, opened at the
    1-based `page`. The screen reaches the Viewer only through the shipped
    sync_wanted. The view's reveal of a hit is stubbed: where a hit scrolls
    to is not these rows' subject, and the fake rows assert reads."""
    view = BufferView()
    view.settings().set("pdf_pane", True)
    v = V.Viewer(view, os.path.join(TMP, "fake doc.pdf"), backend)
    V.VIEWERS[view.id()] = v
    v.layout = Layout([Box() for _ in range(n_pages)], chrome=24.0)
    v.layout.set_width(800)
    v.width = 800
    view.extent = (800.0, v.layout.total_height())
    v.write_buffer()
    v.reveal_hit = lambda page, hit: None
    at(v, page)
    return v


def at(v, page, view=None):
    """Scroll the tab (or `view`, a clone) to the 1-based `page`, and let
    the poll's sync_wanted read the screen."""
    if view is None:
        v.tab_place.goto(page, remember=False)
    else:
        view.set_viewport_position((0.0, v.layout.offsets()[page - 1]))
    v.sync_wanted()


# ----------------------------------------------------------------------
# The real backend
# ----------------------------------------------------------------------

def write_pdf(path, n_pages, needles):
    """An `n_pages` PDF whose page k says "page k", and "needle" on the
    1-based pages in `needles` (the second attack's gen_pdf.py)."""
    objs = []

    def add(body):
        objs.append(body)
        return len(objs)
    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    pages_id = len(objs) + 1
    objs.append(None)
    kids = []
    for k in range(1, n_pages + 1):
        text = "page %d%s" % (k, " needle" if k in needles else "")
        stream = ("BT /F1 24 Tf 72 700 Td (%s) Tj ET" % text).encode()
        content = add(b"<< /Length %d >>\nstream\n" % len(stream) + stream
                      + b"\nendstream")
        kids.append(add(b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 612 "
                        b"792] /Resources << /Font << /F1 %d 0 R >> >> "
                        b"/Contents %d 0 R >>" % (pages_id, font, content)))
    objs[pages_id - 1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (
        b" ".join(b"%d 0 R" % k for k in kids), n_pages)
    catalog = add(b"<< /Type /Catalog /Pages %d 0 R >>" % pages_id)
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += (b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (len(objs) + 1, catalog, xref))
    with open(path, "wb") as f:
        f.write(out)


class RealReads:
    """The real backend's stext, wrapped: every index read recorded as
    (first, last, page_count), 1-based as asked; the n-th held on request."""

    def __init__(self, backend):
        self.real = backend.stext
        self.calls = []
        self.hold_nth = {}              # n (1-based count of json reads) -> Event
        self.entered = {}               # n -> Event
        backend.stext = self

    def __call__(self, path, pages, fmt="xml", page_count=None, password=None):
        if fmt == "json":
            self.calls.append((pages[0], pages[-1], page_count))
            n = len(self.calls)
            if n in self.entered:
                self.entered[n].set()
            if n in self.hold_nth:
                self.hold_nth[n].wait(60)
        return self.real(path, pages, fmt, page_count=page_count,
                         password=password)


def real_tab(src, name, backend=None):
    """A copy of `src` at a path with a space, opened by the real start()."""
    doc = os.path.join(TMP, name)
    shutil.copyfile(src, doc)
    backend = backend or detect_backend("mupdf")
    view = BufferView()
    view.extent = LAID
    v = V.Viewer(view, doc, backend)
    V.VIEWERS[view.id()] = v
    v.start()
    settle(v, lambda: v.layout is not None)
    return v, doc, backend


class Geometry:
    """The backend's geometry, wrapped: `done` set after every read, and
    the next read failing on request (a transient failure: stext works)."""

    def __init__(self, backend):
        self.real = backend.geometry
        self.done = threading.Event()
        self.fail_next = False
        backend.geometry = self
        # The real MuPDF backend's class reads the outline in the same run
        # (geometry_outline, the section drop's Part 1), and that is the
        # read the viewer makes: wrapped the same way. Poppler has none.
        if getattr(type(backend), "geometry_outline", None) is not None:
            real_outline = backend.geometry_outline
            backend.geometry_outline = (
                lambda *args, **kw: self._read(real_outline, *args, **kw))

    def __call__(self, *args, **kw):
        return self._read(self.real, *args, **kw)

    def _read(self, real, *args, **kw):
        try:
            if self.fail_next:
                self.fail_next = False
                raise RuntimeError("mutool timed out after 60 s")
            return real(*args, **kw)
        finally:
            self.done.set()


def reload_to(v, doc, src, geometry, fail=False):
    """Replace the file by `src` and reload; return once the geometry was
    read, with _reloaded posted and NOT run (the window)."""
    shutil.copyfile(src, doc)
    geometry.done.clear()
    geometry.fail_next = fail
    v.reload()
    geometry.done.wait(30)
    time.sleep(0.05)


def window_reads(v, reads, seconds=0.3):
    """Let the worker run for `seconds` with nothing drained: the index
    reads the window would make, without _reloaded."""
    before = len(reads.calls)
    deadline = time.time() + seconds
    while time.time() < deadline:
        kick(v)
        time.sleep(0.01)
    return reads.calls[before:]


def failed_reload(name):
    """verify.pdf opened and indexed, a search open, then a reload whose
    geometry fails while stext works: (v, doc, backend, reads, geometry)."""
    v, doc, backend = real_tab(VERIFY, name)
    reads = RealReads(backend)
    geometry = Geometry(backend)
    settle(v, lambda: v.index_state == "complete")
    v.start_search("the", page=0)
    settle(v, lambda: v._pending_step is None)
    reload_to(v, doc, INHERITED, geometry, fail=True)
    del reads.calls[:]
    settle(v, lambda: v._reload_hold == "failed")
    return v, doc, backend, reads, geometry


SEARCH_FAILED = ("PdfPane: the text of this document could not be read, so "
                 "search is unavailable -- reload to try again")
COUNT_FAILED = "PdfPane: the text of this document could not be read"
SYNC_FAILED = ("PdfPane: the text of this document could not be read, so "
               "inverse search is unavailable -- reload to try again")


# ----------------------------------------------------------------------
# The rows
# ----------------------------------------------------------------------

@row("I1")
def screen_first():
    backend = FakeBackend()
    v = fake_tab(1300, backend, page=900)
    check("I1 the screen is p. 900", v._ranges[0][0] == 899, repr(v._ranges))
    v.start_index()
    settle(v, lambda: backend.json_reads())
    first = backend.json_reads()[:1]
    check("I1 the first read is the screen's chunk, 897-960",
          first == [896], "pages %s" % [f + 1 for f in first])
    v.close()


@row("I2")
def jump_followed():
    backend = FakeBackend()
    backend.hold[896] = threading.Event()
    backend.entered[896] = threading.Event()
    v = fake_tab(1300, backend, page=900)
    v.start_index()
    check("I2 897-960 is in flight", backend.entered[896].wait(10)
          and v._index_taken == (896, 959), repr(v._index_taken))
    at(v, 200)
    settle(v, lambda: False, timeout=0.1)
    backend.hold[896].set()
    settle(v, lambda: len(backend.json_reads()) >= 2)
    reads = backend.json_reads()
    check("I2 a jump to p. 200 is followed at the next chunk: 193-256",
          reads[:2] == [896, 192], "pages %s" % [f + 1 for f in reads[:3]])
    v.close()


@row("I3")
def clone_too():
    backend = FakeBackend()
    v = fake_tab(1300, backend, page=900)
    clone = v.view.clone()
    clone.extent = v.view.extent
    clone.row_tops = lambda r: v.layout.offsets()[r] \
        if r < v.n_pages() else v.layout.total_height()
    at(v, 100, view=clone)
    check("I3 the tab at p. 900 and a clone at p. 100 are both on screen",
          len(v._ranges) == 2 and v._ranges[1][0] == 99, repr(v._ranges))
    v.start_index()
    settle(v, lambda: len(backend.json_reads()) >= 2)
    reads = backend.json_reads()
    check("I3 the clone's chunk 65-128 first, then the tab's 897-960",
          reads[:2] == [64, 896], "pages %s" % [f + 1 for f in reads[:3]])
    v.close()


@row("I4")
def once_each():
    backend = FakeBackend(needles={150}, delay=0.05)
    backend.hold[0] = threading.Event()
    backend.entered[0] = threading.Event()
    v = fake_tab(320, backend, page=1)
    v.start_index()
    backend.entered[0].wait(10)
    v.start_search("nee")
    v.start_search("needle")
    backend.hold[0].set()
    settle(v, lambda: v.index_state == "complete")
    settle(v, lambda: False, timeout=0.5)     # a duplicate would land here
    reads = backend.json_reads()
    counts = dict((first, reads.count(first)) for first in reads)
    check("I4 two finds typed while 1-64 is in flight: every chunk read "
          "once", sorted(reads) == [0, 64, 128, 192, 256]
          and set(counts.values()) == {1}, repr(counts))
    v.close()


@row("I5")
def end_after_open():
    backend = FakeBackend()
    backend.passes.clear()
    v = fake_tab(1300, backend, page=1)
    # start()'s order: the three whole-document passes, then the index.
    v.start_links()
    v.start_annots()
    v.start_outline()
    v.start_index()
    settle(v, lambda: False, timeout=0.1)
    check("I5 the passes are ahead of the index's first request",
          not backend.json_reads() and v._index_want == (0, 63),
          repr(v._index_want))
    at(v, 1300)                         # End, right after the open
    settle(v, lambda: False, timeout=0.1)
    backend.passes.set()
    settle(v, lambda: backend.json_reads())
    first = backend.json_reads()[:1]
    check("I5 End right after the open: the first index read is 1281-1300",
          first == [1280], "pages %s" % [f + 1 for f in first])
    v.close()


def reads_before_the_hit(backend, hit):
    out = []
    for form, first, last in backend.reads:
        if form == "xml" and first <= hit <= last:
            return out
        if form == "json":
            out.append(first // CHUNK)
    return out


@row("I6")
def a_step_is_served_first():
    backend = FakeBackend(needles={700}, false={849, 780})
    v = fake_tab(1300, backend, page=900)
    v.start_index()
    v.start_search("needle", page=899)
    v.step_search(-1)
    settle(v, lambda: v._pending_step is None)
    before = reads_before_the_hit(backend, 700)
    check("I6 backward from p. 900 to p. 701, false candidates on pp. 850 "
          "and 781: 14, 13, 12, 11, 10", before == [14, 13, 12, 11, 10],
          repr(before))
    check("I6 and it answers p. 701",
          "page 701," in (find_line(v) or ""), repr(find_line(v)))
    v.close()

    backend = FakeBackend(needles={4}, false={1290})
    v = fake_tab(1300, backend, page=900)
    v.start_index()
    v.start_search("needle", page=899)
    settle(v, lambda: v._pending_step is None)
    before = reads_before_the_hit(backend, 4)
    check("I6 forward wrapping to p. 5, a false candidate on p. 1291: "
          "14 ... 20, then 0", before == [14, 15, 16, 17, 18, 19, 20, 0],
          repr(before))
    check("I6 and it answers p. 5",
          line_page(find_line(v)) == 5, repr(find_line(v)))
    v.close()


@row("I7")
def the_note():
    doc = os.path.join(TMP, "big doc.pdf")
    write_pdf(doc, 1300, {898, 1000})
    backend = detect_backend("mupdf")
    reads = RealReads(backend)
    reads.entered[2] = threading.Event()
    reads.hold_nth[2] = threading.Event()
    view = BufferView()
    view.extent = LAID
    v = V.Viewer(view, doc, backend)
    V.VIEWERS[view.id()] = v
    try:
        v.start()
        settle(v, lambda: v.layout is not None)
        v.tab_place.goto(900, remember=False)
        v.sync_wanted()
        settle(v, lambda: 897 in v.line_boxes and reads.entered[2].is_set())
        check("I7 real: 897-960 read first, 961-1024 in flight",
              reads.calls[:2] == [(897, 960, 1300), (961, 1024, 1300)],
              repr(reads.calls[:2]))
        v.start_search("needle", page=899)
        reads.entered[3] = threading.Event()
        reads.hold_nth[3] = threading.Event()
        reads.hold_nth[2].set()
        settle(v, lambda: v._pending_step is None
               and reads.entered[3].is_set())
        line = find_line(v) or ""
        check("I7 forward from p. 900: p. 1000 in walk order, no note",
              line_page(line) == 1000 and v.search.cursor == (999, 0)
              and len(v.search.resolved.get(999) or ()) == 1
              and "skipped" not in line, repr(line))
        check("I7 with pages 1025-1300 and 1-896 not indexed",
              1023 in v.line_boxes and 1024 not in v.line_boxes
              and 895 not in v.line_boxes,
              "%d pages indexed" % len(v.line_boxes))
        v.step_search(1)
        line = find_line(v) or ""
        check("I7 Find Next: p. 898, past 276 + 896 pages not indexed",
              line_page(line) == 898 and v.search.cursor == (897, 0)
              and line.endswith("  (skipped 1172 pages that were not "
                                "indexed yet)"), repr(line))
    finally:
        for event in reads.hold_nth.values():
            event.set()
        v.close()

    # Arm 2: one page passed, through the shipped _drive_search and
    # _cursor_line on a session as the index left it.
    v = fake_tab(65, FakeBackend(), page=64)
    v.index_state = "building"
    v.search = pdftext.SearchSession("needle", 65, 63)
    v.search.absorb(dict((p, ("needle",) if p == 9 else ("hay",))
                         for p in range(64)))
    v.search.record_page(9, [pdftext.Hit(9, 0, 0, 6)])
    v._drive_search(1)
    line = find_line(v) or ""
    check("I7 65 pages, from p. 64, p. 65 not indexed: one page, singular",
          line.endswith("(skipped 1 page that was not indexed yet)")
          and line_page(line) == 10, repr(line))
    v.close()


@row("I8")
def the_window():
    v, doc, backend = real_tab(VERIFY, "window doc.pdf")
    reads = RealReads(backend)
    geometry = Geometry(backend)
    try:
        v.tab_place.goto(66, remember=False)
        v.sync_wanted()
        settle(v, lambda: v.index_state == "complete")
        check("I8 real: verify.pdf indexed, the tab on p. 66",
              v.n_pages() == 70 and v.tab_place.current_page() == 65,
              "%d pages, p. %d" % (v.n_pages(),
                                   v.tab_place.current_page() + 1))
        del reads.calls[:]
        reload_to(v, doc, INHERITED, geometry)
        v.start_search("the", page=65)
        line = find_line(v)
        during = window_reads(v, reads)
        check("I8 a find step in the geometry read: no index read",
              during == [] and v.index_state == "absent",
              "%r, %s" % (during, v.index_state))
        check("I8 and it parks truthfully",
              line == "PdfPane: searching, 0/70 pages indexed", repr(line))
        settle(v, lambda: v.index_state == "complete"
               and v._pending_step is None)
        settle(v, lambda: False, timeout=0.3)
        check("I8 after _reloaded: pages 1-21 read once, with 21 pages",
              reads.calls == [(1, 21, 21)], repr(reads.calls))
        stale = [p for p in list(v.line_boxes) + list(v.index_probes)
                 + list(v.unreadable_pages) if p >= 21]
        check("I8 no page past 21 anywhere", v.n_pages() == 21 and not stale,
              repr(stale[:5]))
        line = find_line(v) or ""
        check("I8 the find answers on the new document",
              line_page(line) is not None
              and line.startswith("PdfPane: 'the' -- "), repr(line))
    finally:
        v.close()


@row("I9")
def find_all_in_the_window():
    for arm in ("a new query", "the same query"):
        v, doc, backend = real_tab(VERIFY, "count %s.pdf" % arm)
        geometry = Geometry(backend)
        try:
            settle(v, lambda: v.index_state == "complete")
            if arm == "the same query":
                v.start_search("the", page=65)
                settle(v, lambda: v._pending_step is None)
            reload_to(v, doc, INHERITED, geometry)
            if arm == "a new query":
                v.start_search("the", page=65)    # findui's "all": both
            sink = Sink()
            sub, line = v.list_open("w", sink)
            check("I9 Find All in the window, %s: a list that waits for the "
                  "reload" % arm, sub is not None
                  and sink.last.state == "waiting"
                  and "is being read again -- listing waits at page 1 of 70"
                  in sink.last.line,
                  "%r" % (sink.last and sink.last.line or line))
            settle(v, lambda: sink.last.state == "changed")
            settle(v, lambda: v.index_state == "complete")
            again = Sink()
            v.list_open("w", again)
            settle(v, again.finished)
            line = again.last.line if again.last else ""
            check("I9 after _reloaded the list is told, and a new one is the "
                  "new document's (%s)" % arm, sink.last.state == "changed"
                  and re.match(r"\d+ matches on 21 pages$", line)
                  is not None, repr(line))
        finally:
            v.close()


@row("I10")
def a_failed_reload():
    for arm in ("find", "count"):
        v, doc, backend = real_tab(VERIFY, "failed %s.pdf" % arm)
        reads = RealReads(backend)
        geometry = Geometry(backend)
        try:
            settle(v, lambda: v.index_state == "complete")
            del reads.calls[:]
            reload_to(v, doc, INHERITED, geometry, fail=True)
            v.start_search("the", page=65)
            settle(v, lambda: v._reload_hold == "failed")
            listed = None
            if arm == "count":
                listed = v.list_open("w", Sink())
            settle(v, lambda: False, timeout=0.5)
            check("I10 real, geometry failed (%s): nothing read after it"
                  % arm, reads.calls == [] and v.index_state == "failed",
                  "%r, %s" % (reads.calls, v.index_state))
            line = find_line(v) if arm == "find" else listed[1]
            # The count arm is findui's Find All, a list now: it opens
            # nothing on a failed index, and no step is left parked (I18).
            check("I10 the %s says the failed line, nothing left parked"
                  % arm, line == (SEARCH_FAILED if arm == "find"
                                  else COUNT_FAILED)
                  and v._pending_step is None,
                  "%r pending=%s" % (line, v._pending_step))
            v.start_search("page", page=0)
            settle(v, lambda: False, timeout=0.3)
            check("I10 a new query (%s arm) reads nothing, and says so" % arm,
                  reads.calls == [] and find_line(v) == SEARCH_FAILED,
                  "%r %r" % (reads.calls, find_line(v)))
            reload_to(v, doc, INHERITED, geometry)
            settle(v, lambda: v.index_state == "complete")
            check("I10 a good reload then indexes the new layout (%s arm)"
                  % arm, v._reload_hold is None and v.n_pages() == 21
                  and reads.calls == [(1, 21, 21)],
                  "%r hold=%r" % (reads.calls, v._reload_hold))
        finally:
            v.close()


@row("I11")
def a_dead_worker():
    backend = FakeBackend()
    backend.die_at = 64
    v = fake_tab(200, backend, page=1)
    v.start_index()
    settle(v, lambda: backend.die_at is None
           and not v.text_worker.is_alive(), timeout=10)
    check("I11 the worker died with 65-128 taken",
          not v.text_worker.is_alive() and v._index_taken == (64, 127)
          and v.index_state == "building",
          "%s taken=%r" % (v.index_state, v._index_taken))
    v.start_search("needle", page=0)
    ok = settle(v, lambda: v.index_state == "complete", timeout=10)
    check("I11 start_search revives it: the chunk is read, complete",
          ok and len(v.line_boxes) == 200
          and backend.json_reads().count(64) == 2,
          "%s, %d pages, reads %s" % (v.index_state, len(v.line_boxes),
                                      backend.json_reads()))
    v.close()


@row("I12")
def after_save_as():
    backend = FakeBackend()
    v = fake_tab(200, backend, page=1)
    v.start_index()
    settle(v, lambda: v.index_state == "complete")
    del backend.reads[:]
    if v.index_state != "building":     # C-11, as pdfpane.py does it
        v.index_state = "absent"
    v.start_search("needle", page=0)
    settle(v, lambda: v.index_state == "complete")
    settle(v, lambda: False, timeout=0.3)
    check("I12 C-11's absent, then a search: every chunk read once more",
          sorted(backend.json_reads()) == [0, 64, 128, 192],
          repr(backend.json_reads()))
    v.close()


@row("I13")
def poppler():
    try:
        backend = detect_backend("poppler")
    except Exception as e:
        return check("I13 Poppler: the backend is installed", False, str(e))
    calls = [0]
    real = backend.stext

    def counted(*a, **kw):
        calls[0] += 1
        return real(*a, **kw)
    backend.stext = counted
    v, doc, backend = real_tab(SLIDES, "poppler doc.pdf", backend)
    said = []
    real_say = v._set_search_status

    def recorded(text):
        said.append(text)
        return real_say(text)
    v._set_search_status = recorded
    try:
        settle(v, lambda: False, timeout=0.5)
        check("I13 Poppler open: absent, no stext, no index line",
              v.index_state == "absent" and calls[0] == 0
              and not find_line(v),
              "%s, %d read(s), %r" % (v.index_state, calls[0], find_line(v)))
        geometry = Geometry(backend)
        reload_to(v, doc, VERIFY, geometry)
        settle(v, lambda: v.n_pages() == 70)
        settle(v, lambda: False, timeout=0.5)
        check("I13 Poppler reload: absent, no stext, no index line",
              v.index_state == "absent" and calls[0] == 0
              and not any("index" in (t or "") for t in said),
              "%s, %d read(s), %r" % (v.index_state, calls[0], said))
    finally:
        v.close()


def synctex_status_line(v):
    """PdfPane: Status's index line for `v`'s tab (status.synctex_lines),
    with SyncTeX usable -- the line is said only then: the tab's own test
    stubbed true, its place's synctex cache primed present (Status reads
    the cache, never probes). BufferView has no is_scratch, which the part
    prints: stubbed False."""
    v.sync_usable = lambda: True
    v.view.is_scratch = lambda: False
    v.view.settings().set("pdf_pane_path", v.path)     # the keyed tab
    state = V.location_of(v.path)
    with V._synctex_lock:
        was = state.sync_spec, state.sync_probed
        state.sync_spec = V.R.ToolSpec("synctex", ["synctex"], "native",
                                       "synctex 1.5")
        state.sync_probed = True
    try:
        lines = [line.strip() for line in S.synctex_lines(v.view)
                 if "the text index is" in line]
    finally:
        with V._synctex_lock:
            state.sync_spec, state.sync_probed = was
    return lines[0] if lines else None


@row("I14")
def synctex_status():
    backend = FakeBackend()
    backend.hold[64] = threading.Event()
    backend.entered[64] = threading.Event()
    v = fake_tab(1300, backend, page=1)
    v.start_index()
    settle(v, lambda: backend.entered[64].is_set() and 0 in v.line_boxes)
    line = synctex_status_line(v)
    check("I14 building, 64 of 1300",
          line == "the text index is building -- inverse search answers on "
          "64 of 1300 pages now", repr(line))
    backend.hold[64].set()
    settle(v, lambda: v.index_state == "complete")
    if v.index_state != "building":     # C-11, as pdfpane.py does it
        v.index_state = "absent"
    line = synctex_status_line(v)
    check("I14 after C-11, 1300 of 1300",
          line == "the text index is absent -- inverse search answers on "
          "1300 of 1300 pages now", repr(line))
    v.close()

    v, doc, backend, reads, geometry = failed_reload("synctex failed.pdf")
    try:
        line = synctex_status_line(v)
        check("I14 real: after a failed reload, failed and 0 of 70",
              line == "the text index is failed -- inverse search answers "
              "on 0 of 70 pages now", repr(line))
    finally:
        v.close()


def press(v, page, x_pt=500.0, y_pt=700.0):
    """inverse_search_at, the line it says; SyncTeX taken as usable."""
    said = []
    v.sync_usable = lambda: True
    v._set_sync_status = lambda text, hold=False, places=None: \
        said.append(text)
    v.inverse_search_at(page, x_pt, y_pt)
    return said[-1] if said else None


@row("I15")
def inverse_search_lines():
    backend = FakeBackend()
    backend.hold[64] = threading.Event()
    backend.entered[64] = threading.Event()
    v = fake_tab(200, backend, page=1)
    v.start_index()
    settle(v, lambda: backend.entered[64].is_set() and 0 in v.line_boxes)
    v.line_boxes[3] = array.array("f")             # indexed, no text on it
    check("I15 an indexed page with no text: no text there",
          press(v, 3) == "PdfPane: no text there -- inverse search needs a "
          "line", repr(press(v, 3)))
    v.line_boxes[4] = array.array("f", [10.0, 10.0, 50.0, 20.0])
    check("I15 a page with spans, a point on none: the same line",
          press(v, 4) == "PdfPane: no text there -- inverse search needs a "
          "line", repr(press(v, 4)))
    check("I15 a page not indexed while building: not indexed yet",
          press(v, 100) == "PdfPane: that page is not indexed yet",
          repr(press(v, 100)))
    backend.fail_at = 128
    backend.hold[64].set()
    settle(v, lambda: v.index_state == "failed")
    check("I15 a page past a failed chunk: the failed line",
          press(v, 150) == SYNC_FAILED, repr(press(v, 150)))
    v.close()

    v = fake_tab(200, FakeBackend(), page=1)
    check("I15 absent, nothing holding: a search starts the index",
          v.index_state == "absent" and press(v, 5)
          == "PdfPane: that page is not indexed -- a search starts the index",
          repr(press(v, 5)))
    v.close()

    v, doc, backend = real_tab(VERIFY, "press window.pdf")
    geometry = Geometry(backend)
    try:
        settle(v, lambda: v.index_state == "complete")
        reload_to(v, doc, INHERITED, geometry)
        # An explicit action while the file is read again says so (the
        # declined-reload rule, v4 1.1), before the index's own line.
        check("I15 real: in the reload's geometry read, the reloading line",
              press(v, 0) == "PdfPane: press window.pdf is being read again "
              "-- try again in a moment", repr(press(v, 0)))
    finally:
        v.close()

    v, doc, backend, reads, geometry = failed_reload("press failed.pdf")
    asked = []
    real_dialog = sublime.ok_cancel_dialog
    sublime.ok_cancel_dialog = lambda *a, **k: (asked.append(a), False)[1]
    try:
        # The reload of a CHANGED file failed: the declined state with its
        # reason (the declined-reload rule, 0.3), where an explicit action
        # asks with the Reload dialog (Cancel here), and says nothing else.
        said = press(v, 0)
        check("I15 real: after a failed reload of a changed file, the "
              "Reload dialog", len(asked) == 1 and said is None,
              repr((asked, said)))
    finally:
        sublime.ok_cancel_dialog = real_dialog
        v.close()


@row("I16")
def parked_before_a_reload():
    v, doc, backend = real_tab(VERIFY, "parked doc.pdf")
    reads = RealReads(backend)
    geometry = Geometry(backend)
    hold = threading.Event()
    try:
        settle(v, lambda: v.index_state == "complete")
        v._drop_text()                  # index again, the second chunk held
        reads.hold_nth[len(reads.calls) + 2] = hold
        v.start_index()
        settle(v, lambda: 63 in v.line_boxes)
        v.start_search("Wicks", page=0)
        line = find_line(v)
        check("I16 real: a find parked at 64 of 70",
              line == "PdfPane: searching, 64/70 pages indexed"
              and v._pending_step == 1, repr(line))
        reload_to(v, doc, INHERITED, geometry)
        line = find_line(v)
        check("I16 during the geometry read it says the window's line",
              line == "PdfPane: searching, 0/70 pages indexed"
              and v._pending_step == 1,
              "%r pending=%s" % (line, v._pending_step))
        hold.set()
        settle(v, lambda: v.index_state == "complete"
               and v._pending_step is None)
        settle(v, lambda: False, timeout=0.3)
        line = find_line(v) or ""
        check("I16 after _reloaded the walk answers on the new document",
              line_page(line) == 1 and line.startswith("PdfPane: 'Wicks'")
              and v._pending_step is None,
              "%r pending=%s" % (line, v._pending_step))
    finally:
        hold.set()
        v.close()


@row("I17")
def failed_then_save_as():
    v, doc, backend, reads, geometry = failed_reload("save as failed.pdf")
    try:
        check("I17 real: the failed reload's state", v.index_state == "failed"
              and v.search is not None, v.index_state)
        if v.index_state != "building":     # C-11, as pdfpane.py does it
            v.index_state = "absent"
        v.step_search(1)
        settle(v, lambda: False, timeout=0.3)
        check("I17 C-11's absent, then Find Next: the failed line",
              find_line(v) == SEARCH_FAILED and v._pending_step is None,
              "%r pending=%s" % (find_line(v), v._pending_step))
        if v.index_state != "building":
            v.index_state = "absent"
        sink = Sink()
        _sub, line = v.list_open("w", sink)
        settle(v, lambda: False, timeout=0.3)
        said = line or (sink.last.line if sink.last else "")
        # The list says the reads state the failed reload left (it read
        # nothing of the file); master's count said the failed line.
        check("I17 and Find All: no list reads, its line says why",
              said and "reading" not in said and (
                  "could not be" in said or "changed on disk" in said),
              repr(said))
        check("I17 and nothing was read", reads.calls == [],
              repr(reads.calls))
    finally:
        v.close()


@row("I18")
def find_all_then_a_reload():
    """Find All leaves no step parked behind its count: on master the
    reload's _drop_text hid such a step, and since B3 keeps a parked step
    for the reload to re-drive, it scrolled the view to a hit. The same on
    the other paths a Find All takes: a held, finished list after Escape
    is made live through list_rebind (on 9665ba4 the step stayed and the
    next delivery jumped the view), a stopped one resumed through
    list_open. Reverts: no _list_takes_search in list_open (the reload and
    resumed arms), in list_rebind (the again arms)."""
    v, doc, backend = real_tab(VERIFY, "find all doc.pdf")
    geometry = Geometry(backend)
    try:
        settle(v, lambda: v.index_state == "complete")
        v.tab_place.goto(30, remember=False)
        v.sync_wanted()
        v.start_search("the", page=29)      # findui's Find All: both
        sink = Sink()
        v.list_open("w", sink)
        settle(v, sink.finished)
        counted = find_line(v)
        check("I18 real: Find All on p. 30 lists, and leaves no step",
              sink.finished() and v._pending_step is None
              and v.tab_place.current_page() == 29,
              "%r pending=%s p. %d" % (sink.last and sink.last.line,
                                       v._pending_step,
                                       v.tab_place.current_page() + 1))
        reload_to(v, doc, VERIFY, geometry)
        settle(v, lambda: v.index_state == "complete")
        settle(v, lambda: False, timeout=0.5)
        v.sync_wanted()                     # the poll reads where it is
        check("I18 then a reload: the view stays on p. 30, the find line "
              "unchanged", v.tab_place.current_page() == 29
              and find_line(v) == counted,
              "p. %d, %r" % (v.tab_place.current_page() + 1, find_line(v)))
        # Find All again on the same query after Escape (the rig's *Second
        # Find All parked step (9665ba4)*): the list is held and finished,
        # so again() makes it live on the new session through list_rebind,
        # not list_open; on 9665ba4 the step stayed parked and the next
        # delivery jumped the view to the first match from p. 40.
        v.start_search("the", page=29)      # a first Find All, listed
        sink = Sink()
        v.list_open("w2", sink)
        settle(v, sink.finished)
        v.clear_search()                    # Escape
        v.tab_place.goto(40, remember=False)
        v.sync_wanted()
        v.start_search("the", page=39)      # findui's Find All, live None
        parked = v._pending_step
        rebound = v.list_rebind("w2")        # List.again, finished, not live
        check("I18 again: the finished list rebinds, the step it found "
              "parked goes, no cursor, no find line",
              parked is not None and rebound and v._pending_step is None
              and v.search.cursor is None and not find_line(v),
              "parked=%s rebound=%s pending=%s cursor=%s %r" % (
                  parked, rebound, v._pending_step, v.search.cursor,
                  find_line(v)))
        settle(v, lambda: v.search.cursor is not None, timeout=1.0)
        v.sync_wanted()
        check("I18 again, then the deliveries: no jump, still p. 40",
              v.tab_place.current_page() == 39 and v.search.cursor is None
              and not find_line(v),
              "p. %d cursor=%s %r" % (v.tab_place.current_page() + 1,
                                      v.search.cursor, find_line(v)))
        # A list stopped for a reason that is not final (Escape while it
        # read) is resumed through list_open: it drops the step as before.
        v.clear_search()
        v.start_search("the", page=39)
        parked = v._pending_step
        sub = v.list_subscription("w2")
        resumed, _line = v.list_open("w2", sink, resume=(
            sub.frontier, sub.count, sub.pages))
        check("I18 resumed: list_open drops the step, as on 9665ba4",
              parked is not None and resumed is not None
              and v._pending_step is None and v.search.cursor is None,
              "parked=%s pending=%s cursor=%s" % (
                  parked, v._pending_step, v.search.cursor))
    finally:
        v.close()


# ----------------------------------------------------------------------
# reload-bands: an index chunk that proposes a page on screen asks for its
# band (I19-I21)
# ----------------------------------------------------------------------

def needle_tab(name, needles, hold_first_read=False):
    """A real tab on a 70-page PDF written here, "needle" on the 1-based
    `needles`, opened at p. 1. With `hold_first_read`, the index's first
    read (the screen's chunk, 1-64) is held from the open on: (v, doc,
    reads, geometry, hold)."""
    doc_src = os.path.join(TMP, "src " + name)
    write_pdf(doc_src, 70, needles)
    backend = detect_backend("mupdf")
    reads = RealReads(backend)
    hold = threading.Event()
    if hold_first_read:
        reads.hold_nth[1] = hold
        reads.entered[1] = threading.Event()
    v, doc, _backend = real_tab(doc_src, name, backend)
    geometry = Geometry(backend)
    return v, doc, doc_src, reads, geometry, hold


def rendered(v):
    """The render worker is idle with every page it wants: no render
    delivery is owed, so none is left to ask for a band."""
    with v.cond:
        return (bool(v.wanted) and not v.inflight
                and all(p in v.cache or p in v.failed for p in v.wanted))


def count_renders(v):
    """Every render delivery from now on, in a list."""
    seen = []
    real = v.deliver

    def deliver(*args, **kw):
        seen.append(args[4])
        return real(*args, **kw)
    v.deliver = deliver
    return seen


@row("I19")
def reload_band_after_its_render():
    """The rig's miss (reload-bands, bf59828): after a reload, the re-render
    of the page on screen lands BEFORE the index chunk that makes it a
    candidate again. The render's sync_text found no candidate; the chunk's
    delivery asked nothing, and no render came after it: no band for 30 s.
    Forced here: the chunk's read is held until the render is idle with
    every page it wants. Revert: no sync_text in _deliver_index."""
    v, doc, doc_src, reads, geometry, hold = needle_tab(
        "reload bands.pdf", set(range(1, 31)))
    try:
        settle(v, lambda: v.index_state == "complete")
        v.start_search("needle", page=0)
        settle(v, lambda: 0 in v.text_rects)
        screen = sorted(v._on_screen())
        check("I19 real: before the reload, p. 1 on screen has its band",
              0 in screen and 0 in v.text_rects, repr(screen))
        n = len(reads.calls) + 1
        reads.hold_nth[n] = hold
        reads.entered[n] = threading.Event()
        reload_to(v, doc, doc_src, geometry)        # the same bytes
        settle(v, lambda: reads.entered[n].is_set() and rendered(v))
        renders = count_renders(v)
        check("I19 the re-render landed, the chunk held, no band",
              reads.entered[n].is_set() and rendered(v)
              and 0 not in v.search.candidates and not v.text_rects,
              "entered=%s rendered=%s cand0=%s rects=%s" % (
                  reads.entered[n].is_set(), rendered(v),
                  0 in v.search.candidates, sorted(v.text_rects)))
        hold.set()
        settle(v, lambda: 0 in v.text_rects, timeout=5.0)
        check("I19 then the chunk: p. 1's band is asked and delivered, "
              "with no render after it", 0 in v.text_rects and not renders,
              "rects=%s renders after=%s" % (sorted(v.text_rects), renders))
    finally:
        hold.set()
        v.close()


@row("I20")
def typed_band_after_its_render():
    """The same gap for a search typed while the index builds: the page on
    screen is rendered, the chunk proposing it lands after, and the walk
    reads only from the start page on (p. 11 here, the reveal stubbed so
    the view stays on p. 1). Revert: no sync_text in _deliver_index."""
    v, doc, doc_src, reads, geometry, hold = needle_tab(
        "typed bands.pdf", set(range(1, 31)), hold_first_read=True)
    v.reveal_hit = lambda page, hit: None
    try:
        settle(v, lambda: reads.entered[1].is_set() and rendered(v))
        renders = count_renders(v)
        v.start_search("needle", page=10)
        line = find_line(v) or ""
        check("I20 real: rendered, the first chunk held, the find parked",
              reads.entered[1].is_set() and rendered(v)
              and v._pending_step == 1 and "indexed" in line,
              "%r pending=%s" % (line, v._pending_step))
        hold.set()
        settle(v, lambda: 0 in v.text_rects and 10 in v.text_rects,
               timeout=5.0)
        check("I20 then the chunk: the walk's p. 11 and p. 1 on screen "
              "both have their band, with no render after it",
              0 in v.text_rects and 10 in v.text_rects and not renders,
              "rects=%s renders after=%s screen=%s" % (
                  sorted(v.text_rects), renders, sorted(v._on_screen())))
    finally:
        hold.set()
        v.close()


@row("I21")
def chunks_off_screen_ask_nothing():
    """Only a chunk that proposes a page on screen asks (the cost bound: a
    big document delivers a chunk per 64 pages). 1,300 fake pages, the
    screen on p. 900, "needle" on pp. 5, 900 and 1200; the find typed
    before the index: 21 chunks, ONE sync_text -- the screen chunk's. Its
    page is read once, though the walk asks for it in the same delivery.
    Reverts: no sync_text in _deliver_index (no call); the call without
    its gate (21)."""
    backend = FakeBackend(needles={4, 899, 1199})
    v = fake_tab(1300, backend, page=900)
    calls = []
    real = v.sync_text

    def sync_text():
        calls.append(sorted(v._index_read))
        return real()
    v.sync_text = sync_text
    try:
        v.start_search("needle", page=899)
        settle(v, lambda: v.index_state == "complete"
               and v._pending_step is None and 899 in v.text_rects)
        settle(v, lambda: False, timeout=0.2)
        chunks = len(v._index_read)
        check("I21 21 chunks, one sync_text: the screen chunk's (896-959)",
              chunks == 21 and calls == [[899 // CHUNK]],
              "chunks=%d calls=%s" % (chunks, calls))
        xml = [(first, last) for form, first, last in backend.reads
               if form == "xml" and first <= 899 <= last]
        check("I21 p. 900 has its band and was read once",
              899 in v.text_rects and len(xml) == 1,
              "rects=%s reads=%s" % (899 in v.text_rects, xml))
    finally:
        v.close()


try:
    for name, function in ROWS:
        if not ONLY or name in ONLY:
            function()
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print()
print("FAILED: %s" % FAIL if FAIL else "all passed")
sys.exit(1 if FAIL else 0)

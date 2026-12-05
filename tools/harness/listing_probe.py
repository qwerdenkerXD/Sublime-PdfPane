"""Find All's list driver in the Viewer (find-all design v3.5, build step 2;
rows L4-L12b, L18-L24, and B4).

The list's surface is core/matches.py's (step 3), so every row here drives
the Viewer through a fake subscriber: an object with list_rows and
list_status that records what it was told, as matches.List will be. What a
row checks is what the Viewer does -- the rows it feeds, when, the lines it
says, what it reads -- never what a panel draws.

  * B4: today's lines, recorded before the build: Find and Find All on a
    locked tab, and Find All's count on a PDF whose XML fails where its
    JSON reads (generated here: a glyph mapped to U+FFFF, which mutool's
    XML writes as `&#xffff;` and no XML parser accepts).
  * L4 zero matches; L5 the frontier; L5b `waiting`; L5c the list below
    the index; L6 Poppler, a failed index, a scanned PDF; L7 a locked tab;
    L8 the reads states; L9 a reload; L10 the cap; L11 the flags; L12 and
    L12b a search that changed; L18 the same list again; L19 no search;
    L20 a failed index; L21 a page whose XML failed; L22 a hand-over; L23
    two lists, one token; L24 F3 while listing.
  * I5 a hand-over moves the identity (and I2's hand-over arm); I16 the
    heir keeps the build's time; I17 a restart reads it back; I18 no
    claim, no build; R1 a late failure of a failed page says nothing;
    R6-F3 a list's reads never overwrite the walk's answer; R7-09 nor its
    batch reads; R7-08 a parked list's path follows the heir's.

The rows marked "real" run the shipped Viewer on the real MuPDF backend
(Poppler for L6) and real files in folders whose names have spaces; the
others run a fake backend that records every read and fails on request.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 listing_probe.py [ROW ...]
"""
import collections
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
from buffer_view import BufferView, RealPhantom, LAID
import PdfPane.core.viewer as V
import PdfPane.core.pdfpane as P
from PdfPane.core import declined, listing, pdftext
from PdfPane.core import renderer as R
from PdfPane.core.layout import Layout

sublime.Phantom = RealPhantom
FIX = os.path.join(os.path.realpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "PdfPane")), "tests",
    "fixtures")
VERIFY = os.path.join(FIX, "verify.pdf")              # 70 pages
OUTLINE = os.path.join(FIX, "outline.pdf")
SLIDES = os.path.join(FIX, "slides.pdf")
SCANNED = os.path.join(FIX, "scanned.pdf")
CHUNK = V.INDEX_CHUNK
ONLY = set(sys.argv[1:])
FAIL = []
TMP = tempfile.mkdtemp(prefix="listing probe ")      # a space, on purpose


def check(label, ok, detail=""):
    print("%-72s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


ROWS = []


def row(name):
    def register(function):
        ROWS.append((name, function))
        return function
    return register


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
    sublime.drain()
    return until()


def find_line(v):
    """The PDF tab's find status (pdfpane_find)."""
    return getattr(v.view, "_st", None) and v.view._st.get("pdfpane_find") \
        or getattr(v.view, "_status", {}).get("pdfpane_find")


#: The walk's own progress words: a line holding one says a walk is
#: searching, which a list's read must never put over the walk's answer.
PROGRESS_WORDS = ("searching", "could not be read together",
                  "searching the rest", "search stopped at page")


def the_cursors_line(v, text):
    """Is `text` the walk's answer as the cursor says it now -- the
    current-match line _set_cursor writes (with the count, which goes on
    after the answer: the line is said again as it moves) -- and no
    progress line? The class-1 guard of R6-F3 and R7-09, kept through the
    count's re-say."""
    if not text or v.search is None or v.search.cursor is None:
        return False
    said = v._cursor_said
    return (not any(word in text for word in PROGRESS_WORDS)
            and text == v._cursor_line(said[1] if said else 0))


def match_line(text):
    """A current-match line as said at its moment (the count moves it on
    after): the walk's answer, no progress words."""
    return bool(text) and not any(word in text for word in PROGRESS_WORDS) \
        and ("' -- match " in text or "' -- page " in text)


def pump(v, seconds):
    settle(v, lambda: False, timeout=seconds)


class Sink(listing.Holder):
    """What matches.List is to the driver: it holds its identity in the
    one slot (listing.Holder, as matches.List does) and records."""

    def __init__(self):
        self.rows = []
        self.batches = []
        self.statuses = []

    def list_rows(self, rows):
        self.rows.extend(rows)
        self.batches.append(list(rows))

    def list_status(self, status):
        self.statuses.append(status)

    @property
    def last(self):
        return self.statuses[-1] if self.statuses else None

    def state(self):
        return self.last.state if self.last else None

    def finished(self):
        return self.state() in (listing.DONE, listing.CAPPED)


# ----------------------------------------------------------------------
# The fake backend and its tab
# ----------------------------------------------------------------------

class Box:
    def __init__(self):
        self.w_pt, self.h_pt = 600.0, 800.0


class FakeBackend:
    """Records every read, 0-based, in order. `needles`: page -> how many
    times the page says "needle"; `false`: pages whose index says it and
    whose XML does not; `unreadable`: pages the index marks unreadable;
    `xml_fails`: pages whose XML read raises, alone or in a batch;
    `fail_json_at`: the first page of a json read that fails."""
    name = "mupdf"
    supports_stext = True
    supports_invert = True
    supports_outline = True
    supports_annotations = True
    supports_links = True
    supports_pictures = False
    speed_factor = 1.0

    def __init__(self, needles=None, false=(), unreadable=(), xml_fails=(),
                 delay=0.002):
        self.needles = dict(needles or {})
        self.false = set(false)
        self.unreadable = set(unreadable)
        self.xml_fails = set(xml_fails)
        self.delay = delay
        self.reads = []                 # (form, first, last)
        self.hold = {}                  # json read's first page -> Event
        self.fail_json_at = None
        self.xml_gate = None            # an Event every xml read waits on

    def json_reads(self):
        return [first for form, first, _last in self.reads if form == "json"]

    def xml_pages(self):
        return [p for form, first, last in self.reads if form == "xml"
                for p in range(first, last + 1)]

    def stext(self, path, pages, form="json", page_count=None,
              password=None):
        first, last = pages[0] - 1, pages[-1] - 1
        self.reads.append((form, first, last))
        if form == "json":
            if self.hold.get(first) is not None:
                self.hold[first].wait(60)
            if self.fail_json_at == first:
                raise RuntimeError("chunk %d-%d failed on purpose"
                                   % (first + 1, last + 1))
        elif self.xml_gate is not None:
            self.xml_gate.wait(60)
        time.sleep(self.delay)
        if form == "json":
            return '{"pages":[%s]}' % ",".join(self._json(p - 1)
                                               for p in pages)
        if any(p - 1 in self.xml_fails for p in pages):
            raise RuntimeError("xml of pages %d-%d failed on purpose"
                               % (first + 1, last + 1))
        out = []
        for p in pages:
            text = self._text(p - 1, xml=True)
            chars = "".join('<char quad="%d 0 %d 0 %d 12 %d 12" c="%s"/>'
                            % (i * 6, i * 6 + 6, i * 6, i * 6 + 6, c)
                            for i, c in enumerate(text))
            out.append('<page id="page%d" width="600" height="800"><block>'
                       '<line>%s</line></block></page>' % (p, chars))
        return "<document>%s</document>" % "".join(out)

    def _text(self, page, xml):
        n = self.needles.get(page, 0)
        if not xml and page in self.false:
            n = max(n, 1)
        return " ".join(["needle"] * n + ["hay"]) if n else "hay"

    def _json(self, page):
        if page in self.unreadable:
            return '{"blocks":[],"unreadable":true}'
        return ('{"blocks":[{"type":"text","bbox":{"x":0,"y":0,"w":10,'
                '"h":10},"lines":[{"bbox":{"x":0,"y":0,"w":10,"h":10},'
                '"text":"%s"}]}]}' % self._text(page, xml=False))

    def links(self, path, password=None):
        return []

    def annotations(self, path, password=None):
        return []

    def outline(self, path, password=None):
        return []


def fake_tab(n_pages, backend, page=1):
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
    v.tab_place.goto(page, remember=False)
    v.sync_wanted()
    return v


def done_closing(v):
    try:
        v.close()
    except Exception:
        pass


# ----------------------------------------------------------------------
# The real backend and its tab
# ----------------------------------------------------------------------

REAL = R.detect_backend("mupdf")


class Counting:
    """The real backend, every read counted: stext by its form, renders."""

    def __init__(self, real=REAL):
        self.real = real
        self.calls = collections.Counter()
        self.xml = []                   # 1-based pages of every xml read

    def stext(self, path, pages, form="json", *a, **k):
        self.calls["stext." + form] += 1
        if form == "xml":
            self.xml.extend(pages)
        return self.real.stext(path, pages, form, *a, **k)

    def render(self, *a, **k):
        self.calls["render"] += 1
        return self.real.render(*a, **k)

    def render_tinted(self, *a, **k):
        self.calls["render"] += 1
        return self.real.render_tinted(*a, **k)

    def __getattr__(self, name):
        return getattr(self.real, name)


class Tab(BufferView):
    """A PdfPane tab that names its file (disk_probe's)."""

    def __init__(self, path=None, buffer=None):
        BufferView.__init__(self, buffer)
        self.path = path
        self.scratch = True

    def file_name(self): return self.path
    def retarget(self, name): self.path = name
    def set_name(self, name): pass
    def name(self): return os.path.basename(self.path or "")
    def set_scratch(self, flag): self.scratch = flag
    def is_scratch(self): return self.scratch
    def is_dirty(self): return self.dirty or not self.scratch
    def clone(self): return Tab(None, self.store)
    def assign_syntax(self, syntax): pass

    def run_command(self, name, args=None):
        if name == "pdf_pane_touch":
            return None
        return BufferView.run_command(self, name, args)


def copy_of(name, source=VERIFY):
    folder = tempfile.mkdtemp(prefix="a case ", dir=TMP)
    path = os.path.join(folder, name)
    shutil.copy(source, path)
    return path


def open_tab(path, backend=None):
    backend = backend or Counting()
    view = Tab(path)
    view.extent = LAID
    view.settings().set("pdf_pane", True)
    view.settings().set("pdf_pane_path", path)
    view.settings().set("pdf_pane_view", True)
    sublime.made(view)
    v = V.Viewer(view, path, backend)
    V.VIEWERS[view.id()] = v
    v.start()
    if not settle(v, lambda: v.layout is not None):
        raise RuntimeError("load: %s" % path)
    settle(v, lambda: v.index_state == "complete", 30)
    pump(v, 0.2)
    return view, v, backend


def listed(v, token, query, flags=None, sink=None):
    """Search `query` and list it under `token`: (sink, subscription)."""
    v.start_search(query, flags)
    sink = sink or Sink()
    sub, line = v.list_open(token, sink)
    if sub is None:
        raise RuntimeError("list_open said %r" % line)
    return sink, sub


def cold_rows(v, query, flags=pdftext.PLAIN):
    """Every match of `query` read straight from the backend: what the
    list must end with (page, ordinal, text, start, end)."""
    raw = REAL.stext(v.path, list(range(1, v.n_pages() + 1)), "xml",
                     page_count=v.n_pages())
    out = []
    for number, page in zip(pdftext.page_numbers(raw), pdftext.parse_xml(raw)):
        for k, hit in enumerate(pdftext.search_page(page, query, number - 1,
                                                    flags)):
            out.append((number - 1, k) + pdftext.snippet(page, hit))
    return out


def as_cold(rows):
    return [(r.page, r.ordinal, r.text, r.start, r.end) for r in rows]


def write_ffff_pdf(path):
    """Three pages; page 2 says "needle ? here" with its glyph mapped to
    U+FFFF: mutool's JSON reads the page, its XML writes &#xffff; and the
    XML parser refuses the page (B4's PDF)."""
    cmap = ("/CIDInit /ProcSet findresource begin 12 dict begin begincmap "
            "/CMapName /X def 1 begincodespacerange <00> <FF> "
            "endcodespacerange 1 beginbfchar <41> <FFFF> endbfchar endcmap "
            "CMapName currentdict /CMap defineresource pop end end").encode()
    objs = []

    def add(body):
        objs.append(body)
        return len(objs)
    cm = add(b"<< /Length %d >>\nstream\n" % len(cmap) + cmap
             + b"\nendstream")
    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
               b"/ToUnicode %d 0 R >>" % cm)
    pages_id = len(objs) + 1
    objs.append(None)
    kids = []
    for text in (b"(page one hay) Tj", b"(needle A here) Tj",
                 b"(page three) Tj"):
        stream = b"BT /F1 24 Tf 72 700 Td " + text + b" ET"
        content = add(b"<< /Length %d >>\nstream\n" % len(stream) + stream
                      + b"\nendstream")
        kids.append(add(b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 612 "
                        b"792] /Resources << /Font << /F1 %d 0 R >> >> "
                        b"/Contents %d 0 R >>" % (pages_id, font, content)))
    objs[pages_id - 1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (
        b" ".join(b"%d 0 R" % k for k in kids), len(kids))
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


# ----------------------------------------------------------------------
# B4: today's lines, recorded first
# ----------------------------------------------------------------------

@row("B4")
def _():
    """What master says, recorded before the list existed: kept as the
    lines the list must answer to (L7, L21)."""
    # (a) A locked tab: the open fails asking for a password, no Viewer is
    # left for the find panel (viewer_of None), so findui.act hands the
    # press back to Sublime; a Viewer without a layout says "nothing
    # loaded" to a search and "search first" to a count.
    locked = os.path.join(tempfile.mkdtemp(prefix="a lock ", dir=TMP),
                          "locked doc.pdf")
    subprocess.run(["mutool", "clean", "-E", "aes-128", "-U", "swordfish",
                    SLIDES, locked], capture_output=True, check=True)
    view = Tab(locked)
    view.settings().set("pdf_pane", True)
    view.settings().set("pdf_pane_path", locked)
    sublime.made(view)
    v = V.Viewer(view, locked, REAL)
    V.VIEWERS[view.id()] = v
    v.start()
    settle(v, lambda: v.locked, 20)
    search_line = v.start_search("anchor")
    # Master's count said "search first, then Find All counts them" here;
    # the count went with step 3 (L17), and the list says what Find says.
    check("B4 (a) a locked tab: Viewer.locked, no layout", v.locked
          and v.layout is None, "locked=%s" % v.locked)
    check("B4 (a) today: a search on it says \"nothing loaded\"",
          search_line == "PdfPane: nothing loaded", repr(search_line))
    sub, line = v.list_open("w1", Sink())
    check("L7 a locked tab: Find All lists nothing and says what Find says",
          sub is None and line == search_line, repr(line))
    done_closing(v)
    # (b) An XML-only failure. The PDF written here, whose page 2 maps a
    # glyph to U+FFFF, was one until master b4a6f3b made such XML parse
    # (pdftext.well_formed): it reads now, and the list finds its needle.
    path = os.path.join(tempfile.mkdtemp(prefix="a ffff ", dir=TMP),
                        "ffff doc.pdf")
    write_ffff_pdf(path)
    view, v, backend = open_tab(path)
    try:
        sink, _sub = listed(v, "w1", "needle")
        settle(v, sink.finished, 20)
        check("B4 (b) since b4a6f3b the U+FFFF page reads: listed, nothing "
              "unreadable", sink.last.line == "1 match on 1 page"
              and [r.page for r in sink.rows] == [1], repr(sink.last.line))
    finally:
        done_closing(v)
    # So the failure is made, as master's xml_names_probe X2 makes it: the
    # real backend, but page 2's XML does not parse; its JSON reads.
    view, v, backend = open_tab(path, FailingXml(REAL))
    try:
        sink, _sub = listed(v, "w1", "needle")
        settle(v, sink.finished, 20)
        check("L21 real: page 2's XML fails, the list's zero line names it",
              sink.last.line == 'no match for "needle" in this document  '
              "(page 2's text could not be read)" and 1 in v.search.failed,
              repr(sink.last.line))
    finally:
        done_closing(v)


class FailingXml(Counting):
    """The real backend, every XML read holding page 2 answered with XML
    that does not parse (xml_names_probe's X2)."""

    def stext(self, path, pages, form="json", *a, **k):
        if form == "xml" and 2 in list(pages):
            self.calls["stext.xml"] += 1
            return ('<document>\n<page id="page2" width="612" '
                    'height="792">\n<block>&</block>\n</page>\n'
                    '</document>\n')
        return Counting.stext(self, path, pages, form, *a, **k)


# ----------------------------------------------------------------------
# The rows
# ----------------------------------------------------------------------

@row("F1")
def _():
    """Review 2, F1: a plugin reload (shutdown closes every Viewer) does not
    tell the lists their PDF was closed: a list still reading stops with
    C41's line, a finished one is told nothing. Revert: the retired branch
    removed (each is told CLOSED)."""
    done_backend = FakeBackend(needles={1: 1})
    a = fake_tab(6, done_backend)
    gate = threading.Event()
    reading_backend = FakeBackend(needles={p: 1 for p in range(30)})
    reading_backend.xml_gate = gate
    b = fake_tab(30, reading_backend)
    try:
        done_sink, _sub = listed(a, "f1 a", "needle")
        settle(a, done_sink.finished, 10)
        said_before = len(done_sink.statuses)
        reading_sink, _sub = listed(b, "f1 b", "needle")
        pump(b, 0.2)
        V.shutdown()
        gate.set()
        check("F1 a plugin reload: a finished list is told nothing",
              len(done_sink.statuses) == said_before,
              repr(done_sink.statuses[said_before:]))
        check("F1 a reading list stops with C41's line, never 'closed'",
              reading_sink.last.state == listing.STOPPED
              and reading_sink.last.line.startswith("stopped at page 1: "
                                                    "PdfPane was reloaded")
              and reading_sink.last.line.endswith("Find All again to finish "
                                                  "it"),
              repr(reading_sink.last.line))
    finally:
        V.sublime.retired = False
        done_closing(a)
        done_closing(b)


@row("F2")
def _():
    """Review 2, F2: lists parked for an heir that closes before its load
    are told the PDF closed, finished (R5) or still reading (R5b) -- never
    left saying their last line. Revert: nothing takes the parked lists."""
    for arm in ("finished", "reading"):
        path = copy_of("f2 %s.pdf" % arm)
        backend = Counting()
        view, v, _backend = open_tab(path, backend)
        gate = threading.Event()
        try:
            sink = Sink()
            if arm == "reading":
                real = backend.stext

                def gated(path, pages, form="json", *a, **k):
                    if form == "xml":
                        gate.wait(30)
                    return real(path, pages, form, *a, **k)
                backend.stext = gated
            v.start_search("the")
            v.list_open("w1", sink)
            if arm == "finished":
                settle(v, sink.finished, 30)
            else:
                pump(v, 0.3)
            heir = view.clone()
            heir.extent = LAID
            sublime.made(heir)
            V._backend = Counting()
            P.PdfPaneListener().on_pre_close(view)
            view.close()
            P.PdfPaneListener().on_pre_close(heir)
            heir.close()
            try:
                P.PdfPaneListener().on_close(heir)
            except Exception:
                pass
            gate.set()
            pump(v, 0.5)
            alive = [x for x in V.VIEWERS.values() if x.path == path]
            check("F2 heir closed before its load, the list %s: told closed"
                  % arm, not alive and sink.last.state == listing.CLOSED
                  and not V._LIST_HEIRS,
                  "%s %r parked=%s" % (sink.last.state, sink.last.line,
                                       list(V._LIST_HEIRS)))
        finally:
            gate.set()
            done_closing(v)


FREE_TEXT_JS = r"""
var doc = Document.openDocument(scriptArgs[0]);
var page = doc.loadPage(0);
var a = page.createAnnotation("FreeText");
a.setRect([100,100,400,160]);
a.setContents("zebraword appears here");
a.update();
doc.save(scriptArgs[1], "incremental");
"""


@row("F3")
def _():
    """Review 2, F3: our own save that removes a FreeText (its appearance
    draws words into the page's text) tells the list its rows describe the
    version before; one that writes a highlight keeps it live (L9c's
    rebase). Revert: the rebase on every save of ours."""
    folder = tempfile.mkdtemp(prefix="f3 ", dir=TMP)
    script = os.path.join(folder, "free text.js")
    with open(script, "w") as f:
        f.write(FREE_TEXT_JS)
    path = os.path.join(folder, "free text.pdf")
    subprocess.run(["mutool", "run", script, SLIDES, path], check=True,
                   capture_output=True)
    view, v, backend = open_tab(path)
    try:
        settle(v, lambda: bool(v.annots_by_page.get(0)), 10)
        pump(v, 0.3)
        sink, _sub = listed(v, "w1", "zebraword")
        settle(v, sink.finished, 30)
        listed_rows = len(sink.rows)
        free = [a for a in (v.annots_by_page.get(0) or ())
                if a.kind == "FreeText"]
        v.remove_annotation(free[0])
        v.flush_pending()
        pump(v, 0.3)
        cold = cold_rows(v, "zebraword")
        check("F3 a save that removed a FreeText: the list told it changed",
              listed_rows == 1 and cold == [] and not v.list_live("w1")
              and sink.last.state == listing.CHANGED,
              "rows=%d cold=%d said=%s" % (listed_rows, len(cold),
                                           sink.last.state))
        sink, _sub = listed(v, "w2", "slide")
        settle(v, sink.finished, 30)
        rect = (50.0, 50.0, 120.0, 70.0)
        v.add_pending(R.PageAnnotation(0, "Highlight", [rect], "",
                                       V.HIGHLIGHT_COLOUR))
        v.flush_pending()
        pump(v, 0.3)
        check("F3 a save that wrote a highlight: the list stays live",
              v.list_live("w2") and sink.last.state == listing.DONE,
              "said=%s" % sink.last.state)
    finally:
        done_closing(v)


@row("L4")
def _():
    """Zero matches: "... in this document", and the note on pages whose
    text could not be read. Revert: the note not appended."""
    backend = FakeBackend(unreadable={3})
    v = fake_tab(12, backend)
    try:
        sink, _sub = listed(v, "w1", "xyzzy")
        settle(v, sink.finished)
        check("L4 zero matches: the line names the document and page 4",
              sink.last.state == listing.DONE and sink.last.line
              == 'no match for "xyzzy" in this document  (page 4\'s text '
              "could not be read)" and sink.rows == [], repr(sink.last))
    finally:
        done_closing(v)


@row("L5")
def _():
    """The frontier with an out-of-order chunk: no row past it at any time;
    "so far" counts the rows shown; the end equals a cold full read.
    Revert: rows shown as pages arrive."""
    n = CHUNK * 4
    needles = {2: 1, CHUNK + 5: 2, CHUNK * 3 + 1: 1, CHUNK * 3 + 7: 3}
    backend = FakeBackend(needles=needles, false={CHUNK * 2 + 3})
    v = fake_tab(n, backend, page=CHUNK * 3 + 2)   # the screen: chunk 3
    log = []

    class Ordered(Sink):
        def list_rows(self, rows):
            Sink.list_rows(self, rows)
            # Every row given lies before the frontier it was given at.
            log.append(("rows", len(self.rows),
                        max(r.page for r in rows), sub_of().frontier))

        def list_status(self, status):
            Sink.list_status(self, status)
            log.append(("status", status.count))

    def sub_of():
        return v._lists["w1"]
    try:
        sink = Ordered()
        v.start_search("needle")
        v.list_open("w1", sink)
        settle(v, sink.finished)
        given, counts_ok, past = 0, True, []
        for entry in log:
            if entry[0] == "rows":
                given = entry[1]
                if entry[2] >= entry[3]:
                    past.append(entry)
            elif entry[1] != given:
                counts_ok = False
        pages = [r.page for r in sink.rows]
        check("L5 rows come in page order, none past the frontier",
              pages == sorted(pages) and not past, "past=%s" % past)
        check("L5 \"so far\" counts the rows shown, at every status",
              counts_ok and any(e[0] == "status" for e in log), str(log[:6]))
        expected = [(p, k) for p in sorted(needles)
                    for k in range(needles[p])]
        check("L5 the end equals a cold full read",
              [(r.page, r.ordinal) for r in sink.rows] == expected
              and sink.last.line == "7 matches on 4 pages",
              "%s %r" % ([(r.page, r.ordinal) for r in sink.rows],
                         sink.last.line))
        # Either chunk may be read first: the search's step and the list
        # both ask, and which the worker takes first is the threads' race
        # (review 2, F6: fixed, this failed 5 runs of 5 alone). Out of
        # order either way: the screen's chunk before chunks 1 and 2.
        check("L5 the out-of-order chunk: the frontier's and the screen's "
              "first", sorted(backend.json_reads()[:2]) == [0, CHUNK * 3],
              str(backend.json_reads()))
    finally:
        done_closing(v)


@row("L5b")
def _():
    """`waiting` is the parked step's page when a step is parked, else the
    frontier (U12). Read where it is computed, with no worker running, so
    no chunk is taken under the row: next_index_chunk records what it was
    asked. Revert: the frontier always -> F3 from p. 900 waits on 1-899."""
    n = CHUNK * 30
    screen = CHUNK * 25 + 4
    backend = FakeBackend(needles={1: 1, screen + 3: 1})
    v = fake_tab(n, backend, page=screen + 1)
    v._ensure_text_worker = lambda: None
    asked = []
    real_next = V.next_index_chunk

    def recording(n_pages, size, read, ranges, waiting=None):
        asked.append(waiting)
        return real_next(n_pages, size, read, ranges, waiting)
    V.next_index_chunk = recording
    try:
        v.start_search("needle")
        v.list_open("w1", Sink())
        check("L5b no step parked: waiting is the list's frontier",
              v._pending_step is None and asked[-1:] == [0], str(asked))
        v._pending_step = 1                 # F3 from the screen, parked
        v._queue_index_chunk()
        check("L5b a step parked: waiting is the step's first unread page",
              asked[-1] == v.search.first_unread(1) == screen,
              "%s, step's %s" % (asked[-1:], v.search.first_unread(1)))
    finally:
        V.next_index_chunk = real_next
        done_closing(v)


@row("L5c")
def _():
    """Listing an unindexed 1,321-page document while he jumps to p. 900:
    the screen's chunk is indexed within one chunk of the jump, no page of
    the list is read before it, and F3 from the screen lands on the
    screen's match (F1). Revert: the list on _xml_urgent -> the list's
    frontier drags the index along page by page, the screen's chunk late."""
    n = 1321
    screen = 900
    needles = {p: 1 for p in range(1, n, 3)}
    backend = FakeBackend(needles=needles, delay=0.001)
    hold = threading.Event()
    backend.hold[CHUNK * 2] = hold          # the third chunk, in flight
    v = fake_tab(n, backend, page=1)
    landed = []
    v.reveal_hit = lambda page, hit: landed.append(page)
    try:
        v.start_search("needle")
        sink = Sink()
        v.list_open("w1", sink)
        settle(v, lambda: CHUNK * 2 in backend.json_reads(), 30)
        v.tab_place.goto(screen + 1, remember=False)    # he jumps
        v.sync_wanted()
        mark = len(backend.reads)
        hold.set()
        screen_chunk = (screen // CHUNK) * CHUNK
        settle(v, lambda: screen_chunk in backend.json_reads(), 60)
        after = [first for form, first, _last in backend.reads[mark:]
                 if form == "json"]
        position = after.index(screen_chunk) if screen_chunk in after else -1
        check("L5c the screen's chunk is read within one chunk of the jump",
              0 <= position <= 1, "reads after the jump: %s" % after[:6])
        listed_before = sorted(set(
            p for form, first, last in backend.reads[mark:]
            [:[i for i, r in enumerate(backend.reads[mark:])
               if r[0] == "json" and r[1] == screen_chunk][0]]
            if form == "xml" for p in range(first, last + 1)
            if not screen_chunk <= p < screen_chunk + CHUNK))
        check("L5c no page of the list is read before the screen's chunk",
              listed_before == [], "read first: %s" % listed_before[:8])
        # F3 from the screen: the walk starts where he is, as findui's
        # start_search does from the place's remembered page.
        landed[:] = []
        v.search.cursor = None
        v.search.start_page = screen
        v.step_search(1, v.tab_place)
        settle(v, lambda: landed, 30)
        check("L5c F3 from the screen lands on the screen's match",
              landed[:1] and landed[0] >= screen, str(landed[:3]))
        settle(v, sink.finished, 90)
        check("L5c the list still ends complete",
              len(sink.rows) == len(needles), "%d of %d"
              % (len(sink.rows), len(needles)))
    finally:
        done_closing(v)


class Witness(Sink):
    """A Sink that notes, at each status it is told, how many pages the
    session had indexed then and the index's state (P1)."""

    def __init__(self, v):
        Sink.__init__(self)
        self.v = v
        self.seen = []                  # (status, indexed, index_state)

    def list_status(self, status):
        Sink.list_status(self, status)
        session = self.v.search
        self.seen.append((status, len(session.indexed) if session else -1,
                          self.v.index_state))


def waiting_counts(seen):
    """The N of every `waiting for the text index: N of ...` said."""
    out = []
    for status, _indexed, _state in seen:
        if "waiting for the text index: " in status.line:
            out.append(int(status.line.split("waiting for the text index: ")
                           [1].split(" of ")[0].replace(",", "")))
    return out


@row("P1")
def _():
    """B1 (v3.12, finding 9), as an observable sequence: a fake 1,321-page
    document, the reader on its last page (so the index reads the short
    last chunk first), Find All. While the index builds and the frontier's
    XML is not being read, the status says `waiting for the text index: N
    of 1,321 pages indexed`; N is the pages the session has indexed when
    it is said, strictly rises across the chunk deliveries and stays below
    1,321; the say after the last chunk is the ordinary line; a second
    reading list on the same Viewer (resumed further on, so its frontier's
    XML is never queued) says the waiting line through the whole wait
    (finding 10). Reverts: the old arm (`page N is not indexed yet`) -> no
    waiting line; the count from len(_index_read) x 64 -> N is not the
    pages indexed; a waiting line after `complete` -> a wait claimed that
    is over; the arm keyed on an unindexed frontier -> the second list
    says the static line once its page is indexed."""
    n = 1321
    needles = {p: 1 for p in range(1, n, 3)}
    backend = FakeBackend(needles=needles, delay=0.004)
    v = fake_tab(n, backend, page=n)
    try:
        v.start_search("needle")
        first = Witness(v)
        sub, _line = v.list_open("w1", first)
        second = Witness(v)
        second._set_identity(first.identity)
        v.list_open("w2", second, resume=(700, 0, 0))
        settle(v, lambda: v.index_state == "complete", 60)
        settle(v, first.finished, 90)
        counts = waiting_counts(first.seen)
        truthful = all(int(st.line.split("index: ")[1].split(" of ")[0]
                           .replace(",", "")) == indexed
                       for st, indexed, _s in first.seen
                       if "waiting for the text index: " in st.line)
        check("P1 the waiting line moves: N strictly rises, below 1,321, "
              "and is the pages indexed when said",
              len(counts) >= 5 and truthful
              and all(a < b for a, b in zip(counts, counts[1:]))
              and max(counts) < n and listing.INDEX_WAIT in [
                  st.header for st, _i, _s in first.seen],
              "%d waiting lines, truthful=%s: %s" % (
                  len(counts), truthful, counts[:4] + ["..."] + counts[-3:]))
        after = [st for st, _i, state in first.seen if state == "complete"]
        check("P1 the say after the last chunk is the ordinary line",
              after and "waiting for the text index" not in after[0].line
              and after[0].line.startswith(("reading -- listed pages",
                                            "reading -- no page")),
              repr(after[0].line if after else None))
        building = [st for st, _i, state in second.seen
                    if state == "building"]
        check("P1 a second reading list says the waiting line through the "
              "wait", len(building) >= 3 and all(
                  "waiting for the text index: " in st.line
                  for st in building[1:]),
              repr([st.line[:60] for st in building[-2:]]))
    finally:
        done_closing(v)


@row("L6")
def _():
    """Poppler: today's line, no list; a failed index at the start: no
    list; a scanned PDF: the list with its line. Revert: the backend gate
    removed -> "search first" on Poppler, which can never search."""
    poppler = R.detect_backend("poppler")
    path = copy_of("poppler doc.pdf", SLIDES)
    view = Tab(path)
    view.extent = LAID
    view.settings().set("pdf_pane", True)
    view.settings().set("pdf_pane_path", path)
    sublime.made(view)
    v = V.Viewer(view, path, poppler)
    V.VIEWERS[view.id()] = v
    v.start()
    settle(v, lambda: v.layout is not None)
    try:
        search_line = v.start_search("anchor")
        sub, line = v.list_open("w1", Sink())
        check("L6 real Poppler: no list, the backend's own line",
              sub is None and line == search_line
              and "cannot locate text" in line, repr(line))
    finally:
        done_closing(v)
    backend = FakeBackend(needles={1: 1})
    backend.fail_json_at = 0
    v = fake_tab(30, backend)
    try:
        v.start_search("needle")
        settle(v, lambda: v.index_state == "failed", 10)
        sub, line = v.list_open("w1", Sink())
        check("L6 a failed index at the start: no list, today's line",
              sub is None and line
              == "PdfPane: the text of this document could not be read",
              repr(line))
    finally:
        done_closing(v)
    path = copy_of("scanned doc.pdf", SCANNED)
    view, v, backend = open_tab(path)
    try:
        sink, _sub = listed(v, "w1", "anchor")
        settle(v, sink.finished, 20)
        check("L6 real scanned: the list, its no-text line, no rows",
              sink.last.line == "no text layer (probably scanned), so it "
              "cannot be searched" and not sink.rows, repr(sink.last.line))
    finally:
        done_closing(v)


@row("L8")
def _():
    """Each reads state while reading: its line at the edge, before any
    delivery; no stext read; rows kept; a put-back resumes. In `changed`
    a follow goes with no dialog and nothing read. Revert: the say in
    _enter removed -> "reading" stays."""
    for state in ("changed", "writing", "reloading", "gone", "paused"):
        path = copy_of("states %s.pdf" % state)
        view, v, backend = open_tab(path)
        try:
            gate = threading.Event()
            real_stext = backend.stext

            def slow(path_, pages, form="json", *a, **k):
                if form == "xml" and v._listing:
                    gate.wait(30)
                return real_stext(path_, pages, form, *a, **k)
            backend.stext = slow
            sink, _sub = listed(v, "w1", "the")
            settle(v, lambda: len(sink.rows) > 0 or v._xml_inflight, 10)
            claim = v.claim
            if state == "paused":
                v._pause()
            else:
                v._enter(state, claim if state != "gone" else None)
            at_edge = sink.last
            xml_before = backend.calls["stext.xml"]
            gate.set()
            pump(v, 0.4)
            after_pump = backend.calls["stext.xml"]
            rows_kept = list(sink.rows)
            expected_state = (listing.STOPPED if state == "changed"
                              else listing.WAITING)
            check("L8 %s while reading: its line at the edge" % state,
                  at_edge.state == expected_state and
                  "page %d of 70" % (at_edge.frontier + 1) in at_edge.line,
                  repr(at_edge.line))
            check("L8 %s: no stext read after the edge" % state,
                  after_pump - xml_before <= 1,
                  "%d -> %d" % (xml_before, after_pump))
            if state == "changed" and rows_kept:
                asked = []
                v.disk_allows = lambda *a, **k: asked.append(a) or False
                renders = backend.calls["render"]
                xml = backend.calls["stext.xml"]
                line = v.follow_hit(v.tab_place, "w1", rows_kept[0], "the")
                pump(v, 0.2)
                check("L8 changed: a follow goes, no dialog, nothing read",
                      not asked and backend.calls["stext.xml"] == xml
                      and backend.calls["render"] == renders and line,
                      "asked=%s line=%r" % (asked, line))
            v._enter(declined.CLAIMED, claim)
            settle(v, sink.finished, 30)
            check("L8 %s: a put-back resumes, the rows kept" % state,
                  sink.finished() and sink.rows[:len(rows_kept)] == rows_kept,
                  repr(sink.last.line if sink.last else None))
        finally:
            done_closing(v)


@row("L9")
def _():
    """His Q2 on the driver's side: a reload bringing another claim tells
    the list its rows describe another version; a re-open lists the new
    one; a reload of the unchanged file re-lists nothing (C35). Revert:
    the claim test removed -> told "changed" after every reload."""
    path = copy_of("reload doc.pdf")
    view, v, backend = open_tab(path)
    try:
        sink, _sub = listed(v, "w1", "the")
        settle(v, sink.finished, 30)
        rows = len(sink.rows)
        xml = len(backend.xml)
        statuses = len(sink.statuses)
        v.reload()
        settle(v, lambda: v.index_state == "complete"
               and v.reading_state() is None, 30)
        pump(v, 0.3)
        told = [s.state for s in sink.statuses[statuses:]]
        # The search's own XML of the pages on screen is read again after
        # every reload (its highlights); the list reads none.
        first, last = v.tab_place.visible
        again = backend.xml[xml:]
        check("L9 real an unchanged file reloaded: nothing re-listed",
              listing.CHANGED not in told and v._lists.get("w1") is not None
              and all(first + 1 <= p <= last + 1 for p in again)
              and len(sink.rows) == rows,
              "told=%s xml pages after: %s (screen %d-%d)"
              % (told, again, first + 1, last + 1))
        stamp = os.path.getmtime(path) + 30
        shutil.copyfile(OUTLINE, path + ".new")
        os.utime(path + ".new", (stamp, stamp))
        os.replace(path + ".new", path)
        v.reload()
        settle(v, lambda: sink.state() == listing.CHANGED, 30)
        check("L9 real another claim: the list is told its rows are of "
              "the version before", sink.last.state == listing.CHANGED
              and not sink.last.valid and "w1" not in v._lists,
              repr(sink.last))
        settle(v, lambda: v.index_state == "complete", 30)
        again, _sub = listed(v, "w1", "the")
        settle(v, again.finished, 30)
        check("L9 real a re-open lists the new version",
              as_cold(again.rows) == cold_rows(v, "the"),
              "%d rows" % len(again.rows))
    finally:
        done_closing(v)


@row("L10")
def _():
    """The cap: reading stops at the end of the page where the rows reach
    it; the line gives the real count; Find All again reads nothing.
    Revert: the real count replaced by the cap; resume past the cap."""
    backend = FakeBackend(needles={p: 7 for p in range(40)})
    v = fake_tab(40, backend)
    cap = listing.CAP
    listing.CAP = 50
    try:
        sink, sub = listed(v, "w1", "needle")
        settle(v, sink.finished, 20)
        check("L10 the cap: the page that reaches it is listed whole",
              sink.last.state == listing.CAPPED and len(sink.rows) == 56
              and sink.last.frontier == 8, repr(sink.last))
        check("L10 the line gives the real count",
              "at 56 matches (the limit is 50)" in sink.last.line,
              repr(sink.last.line))
        reads = len(backend.xml_pages())
        again, line = v.list_open("w1", sink)
        pump(v, 0.3)
        check("L10 Find All again reads nothing more",
              again is sub and len(backend.xml_pages()) == reads
              and len(sink.rows) == 56, "%d -> %d"
              % (reads, len(backend.xml_pages())))
    finally:
        listing.CAP = cap
        done_closing(v)


@row("L11")
def _():
    """Regex, case, whole word: rows equal search_page's. Revert: flags
    not passed."""
    path = copy_of("flags doc.pdf")
    view, v, backend = open_tab(path)
    try:
        for query, flags in (("Th[a-z]+", pdftext.Flags(regex=True)),
                             ("The", pdftext.Flags(case=True)),
                             ("the", pdftext.Flags(whole_word=True))):
            sink, _sub = listed(v, "w1", query, flags)
            settle(v, sink.finished, 30)
            cold = cold_rows(v, query, flags)
            check("L11 real %r %s: the rows are search_page's"
                  % (query, "regex" if flags.regex else "case"
                     if flags.case else "whole word"),
                  as_cold(sink.rows) == cold and cold
                  and sub_flags(v, "w1") == flags,
                  "%d vs %d" % (len(sink.rows), len(cold)))
    finally:
        done_closing(v)


def sub_flags(v, token):
    return v._lists[token].identity.flags


@row("L12")
def _():
    """A new query, a toggle or the search cleared while reading: stopped,
    its own line; rows keep previewing (own band) and following (own
    line, no cursor, no _set_cursor). Revert: a _set_cursor in
    follow_hit's branch for a list that is not live."""
    for change in ("query", "toggle", "clear"):
        path = copy_of("changed %s.pdf" % change)
        view, v, backend = open_tab(path)
        try:
            gate = threading.Event()
            real_stext = backend.stext

            def slow(path_, pages, form="json", *a, **k):
                if form == "xml" and v._listing and len(sink.rows) > 0:
                    gate.wait(30)
                return real_stext(path_, pages, form, *a, **k)
            backend.stext = slow
            sink, _sub = listed(v, "w1", "the")
            settle(v, lambda: len(sink.rows) > 0, 20)
            if change == "query":
                v.start_search("node")
            elif change == "toggle":
                v.start_search("the", pdftext.Flags(case=True))
            else:
                v.clear_search()
            gate.set()
            pump(v, 0.3)
            why = {"query": listing.SEARCH_CHANGED,
                   "toggle": listing.SEARCH_CHANGED,
                   "clear": listing.SEARCH_CLEARED}[change]
            check("L12 real %s while reading: stopped with its own line"
                  % change, sink.last.state == listing.STOPPED and why
                  in sink.last.line and "Find All again to finish it"
                  in sink.last.line, repr(sink.last.line))
            described = []
            real_set_cursor = v._set_cursor
            v._set_cursor = lambda *a: described.append(a) or \
                real_set_cursor(*a)
            cursor = v.search.cursor if v.search is not None else None
            target = sink.rows[0]
            position = v.preview_hit(v.tab_place, "w1", target)
            check("L12 %s: a preview marks the row's own band, no cursor"
                  % change, v._previewed is not None
                  and v._previewed[1] == target.page and position is not None
                  and (v.search.cursor if v.search is not None else None)
                  == cursor, "previewed=%s" % (v._previewed,))
            try:
                line = v.follow_hit(v.tab_place, "w1", target, "the")
                raised = None
            except Exception as e:
                line, raised = None, e
            now = {"query": '"node"', "toggle": '"the"',
                   "clear": "the search was cleared"}[change]
            check("L12 %s: a follow writes the list's own line, no "
                  "_set_cursor" % change, raised is None
                  and not described and line and '"the" (the list)' in line
                  and now in line, "%r %r" % (line, raised))
        finally:
            done_closing(v)


@row("L12b")
def _():
    """The preview band after a new query marks exactly the row's rect,
    not the session's k-th. Revert: the band drawn from search.cursor."""
    path = copy_of("band doc.pdf")
    view, v, backend = open_tab(path)
    try:
        sink, _sub = listed(v, "w1", "the")
        settle(v, sink.finished, 30)
        target = next(r for r in sink.rows if r.ordinal > 0)
        v.start_search("of")
        settle(v, lambda: v.search.cursor is not None, 20)
        v.preview_hit(v.tab_place, "w1", target)
        w, h = v.layout.page_size(target.page)
        bands, _hrefs, _titles = v.page_bands(target.page, w, h)
        current = [b[:4] for b in bands if b[4] == v.bands["current"]]
        wanted = pdftext.scale_rects(list(target.rects), target.width_pt, w,
                                     pad=0.5)
        check("L12b real the current band is the row's rect, only it",
              current == [tuple(r) for r in wanted],
              "current=%s wanted=%s" % (current, wanted))
        v.step_search(1, v.tab_place)
        check("L12b real a walk step (F3) ends the preview band",
              v._previewed is None, str(v._previewed))
    finally:
        done_closing(v)


@row("L9b2")
def _():
    """(L9's other half) A reload of the unchanged file while the list is
    still reading: it is not told its rows changed, and it goes on from its
    frontier to the rows of a cold full read, no row twice. Revert: the
    claim test removed."""
    path = copy_of("reload reading.pdf")
    view, v, backend = open_tab(path)
    try:
        gate = threading.Event()
        real_stext = backend.stext

        def slow(path_, pages, form="json", *a, **k):
            if form == "xml" and v._listing and sink.rows:
                gate.wait(30)
            return real_stext(path_, pages, form, *a, **k)
        backend.stext = slow
        sink, _sub = listed(v, "w1", "the")
        settle(v, lambda: len(sink.rows) > 0, 20)
        frontier = v._lists["w1"].frontier
        v.reload()
        gate.set()
        settle(v, sink.finished, 60)
        told = [s.state for s in sink.statuses]
        check("L9 real the unchanged file reloaded mid-read: the list goes "
              "on, equal to a cold read, never said stopped",
              listing.CHANGED not in told and listing.STOPPED not in told
              and as_cold(sink.rows) == cold_rows(v, "the"),
              "frontier then %d, %d rows, told %s"
              % (frontier, len(sink.rows), sorted(set(told))))
    finally:
        done_closing(v)


@row("L9c")
def _():
    """(beyond the rows) Our own save of his marks claims the file anew:
    the text is the one the list read, so it stays live and is not told
    its rows changed. Revert: no rebase at a save's claim."""
    path = copy_of("saved doc.pdf")
    view, v, backend = open_tab(path)
    try:
        sink, _sub = listed(v, "w1", "the")
        settle(v, sink.finished, 30)
        live_before = v.list_live("w1")
        stamp = os.path.getmtime(path) + 5
        os.utime(path, (stamp, stamp))      # the save wrote the file
        v._claim(V._stat(path), by_save=True)
        check("L9c real our own save: the list stays live, its rows valid",
              live_before and v.list_live("w1")
              and listing.rows_valid(v._lists["w1"].identity, v.claim),
              "before=%s after=%s" % (live_before, v.list_live("w1")))
    finally:
        done_closing(v)


@row("L18")
def _():
    """Find All again for the same live search: the same list, nothing
    read, the rows intact. Revert: list_open always clears and re-lists."""
    path = copy_of("again doc.pdf")
    view, v, backend = open_tab(path)
    try:
        sink, sub = listed(v, "w1", "the")
        settle(v, sink.finished, 30)
        rows = list(sink.rows)
        xml = backend.calls["stext.xml"]
        again, line = v.list_open("w1", sink)
        pump(v, 0.3)
        check("L18 real the same list again: nothing read, rows intact",
              again is sub and backend.calls["stext.xml"] == xml
              and sink.rows == rows and line == "",
              "xml %d -> %d" % (xml, backend.calls["stext.xml"]))
    finally:
        done_closing(v)


@row("L19")
def _():
    """No search (an empty field cleared it): no list, the line. (A regex
    that does not compile leaves the old session: _perform's own check,
    step 3.)"""
    backend = FakeBackend(needles={1: 1})
    v = fake_tab(10, backend)
    try:
        v.start_search("needle")
        v.start_search("")
        sub, line = v.list_open("w1", Sink())
        check("L19 an empty field: no list, \"search first\"",
              sub is None and line
              == "PdfPane: search first, then Find All lists them",
              repr(line))
    finally:
        done_closing(v)


@row("L20")
def _():
    """The index fails at chunk 6 while listing: the stopped line at the
    failure, the rows kept. Revert: no say in _deliver_index."""
    n = CHUNK * 10
    backend = FakeBackend(needles={p: 1 for p in range(0, n, 3)})
    hold = threading.Event()
    backend.hold[CHUNK * 6] = hold
    v = fake_tab(n, backend)
    try:
        sink, _sub = listed(v, "w1", "needle")
        settle(v, lambda: CHUNK * 6 in backend.json_reads(), 20)
        backend.fail_json_at = CHUNK * 6
        hold.set()
        settle(v, lambda: v.index_state == "failed", 10)
        at_failure = sink.last
        check("L20 the index failing while listing: said at the failure, "
              "where the list will stop", "the index stopped at pages "
              "%d–%d, whose text could not be read (chunk" % (
                  CHUNK * 6 + 1, CHUNK * 7) in at_failure.line
              and at_failure.line.endswith(
                  "so the list stops at page %d" % (CHUNK * 6 + 1)),
              repr(at_failure.line))
        settle(v, lambda: sink.state() == listing.STOPPED, 20)
        rows = list(sink.rows)
        pump(v, 0.2)
        expected = [p for p in sorted(backend.needles) if p < CHUNK * 6]
        check("L20 then stopped at the failed page, with its reason",
              sink.last.line.startswith("stopped at page %d: the index "
                                        "stopped at pages %d–%d"
                                        % (CHUNK * 6 + 1, CHUNK * 6 + 1,
                                           CHUNK * 7)),
              repr(sink.last.line))
        # Review 2, F5: it reads no more, and no snippet is made for it.
        check("L20 the stopped list reads no more, no snippets made",
              not v._lists["w1"].reading and not v._listing,
              "reading=%s listing=%s" % (v._lists["w1"].reading,
                                         v._listing))
        check("L20 the rows kept: every page before it listed",
              [r.page for r in rows] == expected and sink.rows == rows,
              "%d rows of %d" % (len(rows), len(expected)))
    finally:
        done_closing(v)


@row("L21")
def _():
    """A candidate whose XML read fails alone: the note names it on the
    status whose range holds it. Revert: the note over unreadable_pages
    only."""
    backend = FakeBackend(needles={1: 1, 5: 2, 9: 1}, xml_fails={5})
    v = fake_tab(12, backend)
    try:
        sink, _sub = listed(v, "w1", "needle")
        settle(v, sink.finished, 20)
        check("L21 a page whose XML failed is named on the status",
              5 in v.search.failed and sink.last.line == "2 matches on 2 "
              "pages  (page 6's text could not be read)",
              repr(sink.last.line))
    finally:
        done_closing(v)


@row("L22")
def _():
    """Closing the PDF tab with a Split View clone left (a hand-over): with
    the claim unchanged the list carries to the heir Viewer, previews, and
    is not live until Find All; with another claim it is told so; with no
    clone, the PDF closed. Revert: the claim test removed in the adoption
    -> rows carried onto a changed file."""
    for variant in ("same", "changed", "reading", "no clone"):
        path = copy_of("handed %s.pdf" % variant)
        view, v, backend = open_tab(path)
        heir_viewer = None
        try:
            gate = threading.Event()
            if variant == "reading":
                real_stext = backend.stext

                def slow(path_, pages, form="json", *a, **k):
                    if form == "xml" and v._listing and sink.rows:
                        gate.wait(30)
                    return real_stext(path_, pages, form, *a, **k)
                backend.stext = slow
            sink, _sub = listed(v, "w1", "the")
            if variant == "reading":
                settle(v, lambda: len(sink.rows) > 0, 20)
            else:
                settle(v, sink.finished, 30)
            rows = list(sink.rows)
            heir = None
            if variant != "no clone":
                heir = view.clone()
                heir.extent = LAID
                sublime.made(heir)
            if variant == "changed":
                stamp = os.path.getmtime(path) + 30
                shutil.copyfile(VERIFY, path + ".new")
                with open(path + ".new", "ab") as f:
                    f.write(b"\n% one more line\n")
                os.utime(path + ".new", (stamp, stamp))
                os.replace(path + ".new", path)
            V._backend = Counting()
            P.PdfPaneListener().on_pre_close(view)
            view.close()
            gate.set()
            at_close = sink.last
            if heir is None:
                check("L22 real no clone: the list is told the PDF closed",
                      at_close.state == listing.CLOSED and not at_close.valid,
                      repr(at_close))
                continue
            heir_viewer = V.for_view(heir)
            settle(v, lambda: heir_viewer is not None
                   and heir_viewer.layout is not None, 30)
            pump(v, 0.2)
            if variant == "changed":
                check("L22 real another claim: the list is told it changed",
                      sink.last.state == listing.CHANGED
                      and "w1" not in heir_viewer._lists, repr(sink.last))
                continue
            carried = "w1" in heir_viewer._lists
            check("L22 real %s: the list carries to the heir, not live"
                  % variant, carried and not heir_viewer.list_live("w1")
                  and sink.rows == rows, "carried=%s live=%s"
                  % (carried, carried and heir_viewer.list_live("w1")))
            if variant == "reading":
                check("L22 real reading: it stopped, the way on said",
                      at_close.state == listing.STOPPED
                      and listing.MOVED in at_close.line, repr(at_close.line))
            position = heir_viewer.preview_hit(heir_viewer.tab_place, "w1",
                                               rows[0])
            check("L22 real %s: it previews on the heir" % variant,
                  position is not None
                  and heir_viewer._previewed[1] == rows[0].page,
                  str(position))
            heir_viewer.start_search("the")
            again, _sub = heir_viewer.list_open("w1", sink)
            check("L22 real %s: Find All makes it live" % variant,
                  heir_viewer.list_live("w1"), "")
        finally:
            if heir_viewer is not None:
                done_closing(heir_viewer)


def subs_of(sink):
    """I2's invariant (ID-9): every subscription feeding `sink` across every
    Viewer and the parked heirs: (at most one and reading the slot, n)."""
    subs = [sub for v in list(V.VIEWERS.values())
            for sub in v._lists.values() if sub.sink is sink]
    subs += [sub for _path, parked in V._LIST_HEIRS.values()
             for sub in parked if sub.sink is sink]
    return (len(subs) <= 1 and all(sub.identity is sink.identity
                                   for sub in subs)), len(subs)


@row("I5")
def _():
    """A hand-over to a clone with the claim unchanged (0.1's hand-over
    mover): the identity moves viewer -> the heir, doc_gen -> its own,
    search_gen -> None; buffer, path, claim, built, query and flags kept;
    one subscription (I2's hand-over arm); it previews and follows on the
    heir; Find All makes it live. Revert: the heir given a fresh value
    built from its own state -> the query and the build lost."""
    path = copy_of("handed over.pdf")
    view, v, _backend = open_tab(path)
    heir_viewer = None
    saved = V._backend
    V._backend = Counting()             # the heir's maker finds a renderer
    try:
        sink, _sub = listed(v, "w1", "the")
        settle(v, sink.finished, 30)
        before = sink.identity
        heir = view.clone()
        heir.extent = LAID
        sublime.made(heir)
        P.PdfPaneListener().on_pre_close(view)
        view.close()
        heir_viewer = V.for_view(heir)
        settle(v, lambda: heir_viewer is not None
               and heir_viewer.layout is not None, 30)
        pump(v, 0.2)
        ident = sink.identity
        kept = ("buffer", "path", "claim", "built", "query", "flags")
        check("I5 the identity moved to the heir: viewer, doc_gen, no "
              "search_gen", ident.viewer is heir_viewer
              and ident.doc_gen == heir_viewer.doc_gen
              and ident.search_gen is None, repr(ident[4:7]))
        check("I5 buffer, path, claim, built, query and flags kept",
              all(getattr(ident, f) == getattr(before, f) for f in kept),
              repr([f for f in kept
                    if getattr(ident, f) != getattr(before, f)]))
        ok, n = subs_of(sink)
        check("I2 hand-over: one subscription, reading the slot",
              ok and n == 1 and "w1" in heir_viewer._lists, "n=%d" % n)
        row = sink.rows[0]
        shown = heir_viewer.preview_hit(heir_viewer.tab_place, "w1", row)
        followed = heir_viewer.follow_hit(heir_viewer.tab_place, "w1", row,
                                          ident.query)
        check("I5 it previews and follows on the heir",
              shown is not None and heir_viewer._previewed[1] == row.page
              and bool(followed),
              "%s %s" % (shown, followed))
        heir_viewer.start_search("the")
        again, _sub = heir_viewer.list_open("w1", sink)
        check("I5 Find All makes it live", heir_viewer.list_live("w1"), "")
    finally:
        V._backend = saved
        if heir_viewer is not None:
            done_closing(heir_viewer)
        done_closing(v)


def our_save(v, minutes=60):
    """Our own text-free save of his marks, `minutes` after the build."""
    st = os.stat(v.path)
    later = st.st_mtime_ns + minutes * 60 * 10 ** 9
    os.utime(v.path, ns=(later, later))
    v._claim(os.stat(v.path), by_save=True, text_kept=True)


def forget_own_saves():
    """The own-saves record lost (the cache folder deleted, OS-6): only the
    view's pdf_pane_built and the Viewer's own state can say then."""
    path = V._cache_file(V.OWN_SAVES_FILE)
    if os.path.exists(path):
        os.remove(path)


@row("I16")
def _():
    """The heir of a hand-over gets the Viewer's build time: after a marks
    save, a list created on the heir says the build's time, not the save's.
    Revert: `pdf_pane_built` not among the hand-over's keys -> the heir's
    new lists say the save's time."""
    path = copy_of("heir after a save.pdf")
    view, v, _backend = open_tab(path)
    heir_viewer = None
    saved = V._backend
    V._backend = Counting()             # the heir's maker finds a renderer
    try:
        build = v.built_ns
        our_save(v)
        forget_own_saves()          # the handed pdf_pane_built alone says it
        heir = view.clone()
        heir.extent = LAID
        sublime.made(heir)
        P.PdfPaneListener().on_pre_close(view)
        view.close()
        heir_viewer = V.for_view(heir)
        settle(v, lambda: heir_viewer is not None
               and heir_viewer.layout is not None, 30)
        pump(v, 0.2)
        sink, _sub = listed(heir_viewer, "w2", "the")
        check("I16 the heir keeps the build's time; its new list says it",
              build == v.claim[0] - 3600 * 10 ** 9
              and heir_viewer.built_ns == build
              and sink.identity.built == build
              and heir_viewer.claim[0] != build,
              "build %s heir %s list %s" % (build, heir_viewer.built_ns,
                                            sink.identity.built))
        # G5 (review 6): the heir's own save records its claim as the
        # build's file, so a Reload of that unchanged file keeps the build.
        our_save(heir_viewer, minutes=30)
        forget_own_saves()          # the Viewer's _built_claim alone says it
        heir_viewer._claim(os.stat(path))
        check("G5 a save on the heir, then a Reload of the unchanged file: "
              "the build's time kept", heir_viewer.built_ns == build,
              "%s vs %s" % (heir_viewer.built_ns, build))
    finally:
        V._backend = saved
        if heir_viewer is not None:
            done_closing(heir_viewer)
        done_closing(v)


def restarted(view, path):
    """A restart: a new view with the keys the session kept, and a new
    Viewer that reads the file (no carry)."""
    kept = {key: view.settings().get(key) for key in (
        "pdf_pane", "pdf_pane_path", "pdf_pane_view", "pdf_pane_identity",
        "pdf_pane_built")}
    again = Tab(path)
    again.extent = LAID
    for key, value in kept.items():
        if value is not None:
            again.settings().set(key, value)
    sublime.made(again)
    v = V.Viewer(again, path, Counting())
    V.VIEWERS[again.id()] = v
    v.start()
    if not settle(v, lambda: v.layout is not None):
        raise RuntimeError("load: %s" % path)
    settle(v, lambda: v.index_state == "complete", 30)
    return again, v


@row("I17")
def _():
    """A restart: `pdf_pane_built` (digits) is read while
    `pdf_pane_identity` still matches the file, so a list created after
    the restart says the build's time; the file rebuilt while closed, the
    claim's mtime. Revert: `pdf_pane_built` not stored -> after a save and
    a restart every new list says the save's time."""
    path = copy_of("restarted.pdf")
    view, v, _backend = open_tab(path)
    viewers = [v]
    try:
        build = v.built_ns
        our_save(v)
        forget_own_saves()          # the stored pdf_pane_built alone says it
        stored = view.settings().get("pdf_pane_built")
        check("I17 kept as digits beside the identity",
              stored == str(build), repr(stored))
        done_closing(v)
        again, v2 = restarted(view, path)
        viewers.append(v2)
        sink, _sub = listed(v2, "w1", "the")
        check("I17 after a restart: the build's time",
              v2.built_ns == build and sink.identity.built == build
              and v2.claim[0] != build,
              "%s / %s vs build %s" % (v2.built_ns, sink.identity.built,
                                       build))
        done_closing(v2)
        rebuilt = os.stat(path).st_mtime_ns + 7200 * 10 ** 9
        os.utime(path, ns=(rebuilt, rebuilt))
        third, v3 = restarted(again, path)
        viewers.append(v3)
        check("I17 the file rebuilt while closed: the claim's mtime",
              v3.built_ns == rebuilt, "%s vs %s" % (v3.built_ns, rebuilt))
        # A plugin reload carries the Viewer's build time (_CARRY "built"),
        # with the view's own record taken away so only the carry can say.
        our_save(v3)
        v3.geometry_stamp = v3.claim        # as flush_pending's save does
        carry = V.carry_out()[third.id()]
        done_closing(v3)
        third.settings().erase("pdf_pane_built")
        fourth = Tab(path)
        fourth.extent = LAID
        for key in ("pdf_pane", "pdf_pane_path", "pdf_pane_view",
                    "pdf_pane_identity"):
            fourth.settings().set(key, third.settings().get(key))
        sublime.made(fourth)
        v4 = V.Viewer(fourth, path, Counting())
        V.VIEWERS[fourth.id()] = v4
        viewers.append(v4)
        v4.start(carried=carry)
        settle(v4, lambda: v4.layout is not None, 30)
        check("I17 a plugin reload carries the build's time",
              v4.layout is not None and v4.built_ns == rebuilt
              and v4.claim[0] != rebuilt and carry.get("built") == rebuilt,
              "%s vs %s (carried %s)" % (v4.built_ns, rebuilt,
                                         carry.get("built")))
    finally:
        for each in viewers:
            done_closing(each)


@row("R7-09")
def _():
    """Review 7's r7-09: F3's guard on the batch line alone. The walk has
    answered; a list's batch read then fails: "pages N-M could not be read
    together -- trying them one at a time" is a walk's line, and must not
    land on the answer either (the single page's line is R6-F3's). Revert:
    the batch line said whatever read failed."""
    backend = FakeBackend(needles={1: 1, 5: 1, 8: 1}, xml_fails={5})
    v = fake_tab(12, backend)
    said = []
    try:
        v.start_search("needle", page=0)
        settle(v, lambda: v._pending_step is None, 20)
        answer = v.view._st.get("pdfpane_find")
        real = v._set_search_status
        v._set_search_status = lambda text: said.append(text) or real(text)
        v._deliver_hits([6, 7], None, "a list's batch")
        pump(v, 0.2)
        check("R7-09 after the answer, a list's batch failure puts no walk "
              "line over it: the key is the cursor's line",
              match_line(answer)
              and all(match_line(text) for text in said)
              and the_cursors_line(v, v.view._st.get("pdfpane_find")),
              repr((answer, said)))
    finally:
        done_closing(v)


@row("R7-08")
def _():
    """Review 7's r7-08, the hand-over half of F1: the path changes while
    the list is parked for the heir (the heir's Viewer made, not loaded
    yet: set_path, the path mover, cannot reach a parked list); at the
    heir's load the adoption moves the list's path to the heir's. Revert:
    _lists_adopt not moving the path -> the slot keeps the old one."""
    path = copy_of("handed and renamed.pdf")
    other = os.path.join(os.path.dirname(path), "the new name.pdf")
    os.link(path, other)                    # both names, one file
    view, v, _backend = open_tab(path)
    heir_viewer = None
    saved = V._backend
    V._backend = Counting()
    try:
        sink, _sub = listed(v, "w1", "the")
        settle(v, sink.finished, 30)
        heir = view.clone()
        heir.extent = LAID
        sublime.made(heir)
        P.PdfPaneListener().on_pre_close(view)
        view.close()
        heir_viewer = V.for_view(heir)
        parked = heir_viewer is not None and heir_viewer.layout is None \
            and "w1" not in heir_viewer._lists
        heir_viewer.set_path(other)         # the path moves while parked
        settle(v, lambda: heir_viewer.layout is not None, 30)
        pump(v, 0.2)
        check("R7-08 a path change while parked: the adoption moves the "
              "list's path to the heir's", parked
              and "w1" in heir_viewer._lists
              and sink.identity.path == other == heir_viewer.path,
              "parked=%s %s vs %s" % (parked, sink.identity.path,
                                      heir_viewer.path))
    finally:
        V._backend = saved
        if heir_viewer is not None:
            done_closing(heir_viewer)
        done_closing(v)


@row("L23")
def _():
    """Find All on PDF A, then on PDF B under the same token while A reads:
    no row of A after, A's reading stops with its line, a late SyncTeX
    answer for A writes nothing; two tokens on one live search both grow.
    Revert: a single callback -> A's rows under B's header."""
    path_a = copy_of("list a.pdf")
    path_b = copy_of("list b.pdf")
    view_a, a, backend_a = open_tab(path_a)
    view_b, b, backend_b = open_tab(path_b)
    try:
        gate = threading.Event()
        real_stext = backend_a.stext

        def slow(path_, pages, form="json", *x, **k):
            if form == "xml" and a._listing and sink_a.rows:
                gate.wait(30)
            return real_stext(path_, pages, form, *x, **k)
        backend_a.stext = slow
        sink_a, _sub = listed(a, "w1", "the")
        settle(a, lambda: len(sink_a.rows) > 0, 20)
        # A late SyncTeX answer for A, asked now.
        answered = []
        release = threading.Event()
        a.sync_usable = lambda: True
        a.has_sidecar = lambda: True
        orig_tool = V.synctex_tool
        V.synctex_tool = lambda pdf=None: ("native", "synctex")
        a._lookup_source = lambda page, x, y: (release.wait(10) and None) or \
            ("found", None, None, "no data", False, 0.0)
        asked = a.source_of_hit("w1", sink_a.rows[0], answered.append)
        rows_a = len(sink_a.rows)
        sink_b, _sub = listed(b, "w1", "the")
        gate.set()
        release.set()
        xml_a = backend_a.calls["stext.xml"]
        settle(b, sink_b.finished, 30)
        pump(a, 0.3)
        V.synctex_tool = orig_tool
        check("L23 real B under A's token: no row of A after it",
              len(sink_a.rows) == rows_a and "w1" not in a._lists,
              "%d -> %d" % (rows_a, len(sink_a.rows)))
        check("L23 real A stops with \"another list took its place\"",
              sink_a.last.state == listing.STOPPED
              and listing.REPLACED in sink_a.last.line,
              repr(sink_a.last.line))
        check("L23 real A reads nothing more", backend_a.calls["stext.xml"]
              <= xml_a + 1, "%d -> %d" % (xml_a, backend_a.calls["stext.xml"]))
        check("L23 real a late SyncTeX answer for A writes nothing",
              asked is None and answered == [], "asked=%r answered=%s"
              % (asked, answered))
        # Two tokens (two windows) on one live search: both fed.
        sink_1, _ = listed(b, "w1", "the")
        sink_2 = Sink()
        sub_2, _line = b.list_open("w2", sink_2)
        settle(b, lambda: sink_1.finished() and sink_2.finished(), 30)
        check("L23 real two windows on one live search: both grow",
              len(sink_1.rows) == len(sink_2.rows) > 0
              and as_cold(sink_1.rows) == as_cold(sink_2.rows),
              "%d / %d" % (len(sink_1.rows), len(sink_2.rows)))
    finally:
        done_closing(a)
        done_closing(b)


@row("L24")
def _():
    """F3 while listing answers at once; the list goes on; I18: the step
    Find All's own search parked is dropped. Revert: _resume_step drives
    only the list -> F3 parked."""
    n = CHUNK * 4
    needles = {p: 2 for p in range(0, n, 2)}
    backend = FakeBackend(needles=needles, delay=0.01)
    v = fake_tab(n, backend, page=CHUNK * 3)
    landed = []
    v.reveal_hit = lambda page, hit: landed.append(page)
    try:
        v.start_search("needle")
        check("L24 I18: the search's own first step is parked",
              v._pending_step is not None, str(v._pending_step))
        sink = Sink()
        v.list_open("w1", sink)
        check("L24 I18: Find All dropped it", v._pending_step is None,
              str(v._pending_step))
        settle(v, lambda: v.index_state == "complete"
               and len(sink.rows) > 4, 20)
        landed[:] = []
        v.step_search(1, v.tab_place)
        settle(v, lambda: landed, 10)
        listed_then = len(sink.rows)
        check("L24 F3 while listing lands", landed and landed[0] >= CHUNK * 3,
              "landed=%s rows then %d of %d" % (landed[:2], listed_then,
                                               2 * len(needles)))
        settle(v, sink.finished, 30)
        check("L24 the list goes on to the end",
              len(sink.rows) == 2 * len(needles), "%d" % len(sink.rows))
    finally:
        done_closing(v)


@row("r45")
def _():
    """Review 3's gap r45 (F2's second site): the heir's load fails, so no
    Viewer of the buffer adopts the parked lists: they are told the PDF
    could not be opened (UNOPENED, E10K: the heir tab stays open, so never
    "closed"). An heir's failed load always ends in _kept
    (finish_hand_over's on_error), which closes its Viewer, and close()
    takes the parked lists (F2): that is the one site. Reverts: close()
    takes nothing; _kept closing with no cause (told CLOSED)."""
    _r45("kept")


def _r45(arm):
    path = copy_of("r45 heir fails %s.pdf" % arm)
    view, v, _backend = open_tab(path, Counting())
    saved = V._backend

    class Failing(Counting):
        def geometry(self, *a, **k):
            raise RuntimeError("the heir's load fails on purpose")
    try:
        sink = Sink()
        v.start_search("the")
        v.list_open("w1", sink)
        settle(v, sink.finished, 30)
        heir = view.clone()
        heir.extent = LAID
        sublime.made(heir)
        V._backend = Failing()
        P.PdfPaneListener().on_pre_close(view)
        view.close()
        settle(v, lambda: sink.last.state == listing.UNOPENED, 10)
        check("r45 the heir's load failed (%s): the parked list told "
              "it could not be opened" % arm,
              sink.last.state == listing.UNOPENED and not V._LIST_HEIRS,
              "%s %r parked=%s" % (sink.last.state, sink.last.line,
                                   list(V._LIST_HEIRS)))
    finally:
        V._backend = saved
        V._LIST_HEIRS.clear()
        done_closing(v)


@row("RV-locked")
def _():
    """Reviewer's: the real hand-over route, the heir's load LOCKED
    (PasswordRequired): told UNOPENED, nothing parked, the heir's own line
    says it needs a password."""
    _rv_heir("locked", lambda: R.PasswordRequired("needs a password"),
             listing.UNOPENED, "password")


@row("RV-said")
def _():
    """Reviewer's: the real hand-over route, the heir's load refused in
    PdfPane's own words with a bar form (a Said with its `brief`; until the
    tool map retired F15 this was its S1): told UNOPENED; the heir's line
    is the bar form, the console has the whole sentence in the same
    event."""
    err = R.Said("a.pdf could not be opened in PdfPane's own long words, "
                 "which the console says whole")
    err.brief = "a.pdf could not be opened -- see the console"
    _rv_heir("said", lambda: err, listing.UNOPENED, err.brief, str(err))


def _rv_heir(arm, make, want, line_has, console_has=None):
    import io, contextlib
    path = copy_of("rv heir %s.pdf" % arm)
    view, v, _backend = open_tab(path, Counting())
    saved = V._backend

    class Failing(Counting):
        def geometry(self, *a, **k):
            raise make()
    out = io.StringIO()
    try:
        sink = Sink()
        v.start_search("the")
        v.list_open("w1", sink)
        settle(v, sink.finished, 30)
        heir = view.clone()
        heir.extent = LAID
        sublime.made(heir)
        V._backend = Failing()
        with contextlib.redirect_stdout(out):
            P.PdfPaneListener().on_pre_close(view)
            view.close()
            settle(v, lambda: sink.last.state == want, 10)
            pump(v, 0.3)
        err = heir.get_status("pdfpane_err") or ""
        printed = out.getvalue()
        check("RV %s: told %s, nothing parked, heir line %r" % (arm, want,
                                                              line_has),
              sink.last.state == want and not V._LIST_HEIRS
              and line_has in err
              and (console_has is None or console_has in printed)
              and (console_has is None or console_has not in err),
              "%s %r parked=%s err=%r printed=%r" % (
                  sink.last.state, sink.last.line, list(V._LIST_HEIRS), err,
                  printed[-600:]))
    finally:
        V._backend = saved
        V._LIST_HEIRS.clear()
        done_closing(v)


@row("r4-heir")
def _():
    """Review 4: the file gone when the original closes, so the heir's
    attach returns at say_missing with no Viewer: the parked list is told
    the PDF is missing (MISSING, E10K: the heir tab is open, so never
    "closed"), and nothing stays parked -- also after the heir closes
    too. Reverts: the early return tells nothing; it tells CLOSED."""
    path = copy_of("heir missing.pdf")
    view, v, _backend = open_tab(path)
    saved = V._backend
    try:
        sink, _sub = listed(v, "w1", "the")
        settle(v, sink.finished, 30)
        heir = view.clone()
        heir.extent = LAID
        sublime.made(heir)
        os.replace(path, path + ".away")
        V._backend = Counting()
        P.PdfPaneListener().on_pre_close(view)
        view.close()
        pump(v, 0.3)
        P.PdfPaneListener().on_pre_close(heir)
        heir.close()
        try:
            P.PdfPaneListener().on_close(heir)
        except Exception:
            pass
        pump(v, 0.3)
        parked = sum(len(subs) for _p, subs in V._LIST_HEIRS.values())
        check("r4-heir the heir's file gone: the list told it is missing, "
              "none parked",
              parked == 0 and sink.last.state == listing.MISSING,
              "parked=%d %s %r" % (parked, sink.last.state, sink.last.line))
    finally:
        V._backend = saved
        V._LIST_HEIRS.clear()
        if os.path.exists(path + ".away"):
            os.replace(path + ".away", path)
        done_closing(v)


@row("M-R1")
def _():
    """Master's race R1 (xml-fix review), against the list: a late failure
    for a page already in session.failed, after the list finished. Master's
    walk line is overwritten by "the text of page N could not be read --
    searching the rest"; the list's own status is not: it is said only when
    it changes, and the page was already in its note. A pin, not a fix."""
    backend = FakeBackend(needles={1: 1, 5: 2, 8: 1}, xml_fails={5})
    v = fake_tab(12, backend)
    try:
        sink, _sub = listed(v, "w1", "needle")
        settle(v, sink.finished, 20)
        said = list(sink.statuses)
        v._deliver_hits([5], None, "a late failure")
        pump(v, 0.2)
        check("M-R1 a late failure of a failed page: the list says nothing "
              "new, its line still names the page",
              sink.statuses == said and "(page 6's text could not be read)"
              in sink.last.line, repr(sink.last.line))
    finally:
        done_closing(v)


@row("R1")
def _():
    """Master's race R1 (xml-fix review), its fix: a failure delivered for
    a page already in session.failed -- queued again while its one-page
    retry was out, and failing again after the answer -- sets no line on
    the walk's `pdfpane_find` key, which Find All's follow and not-in-front
    lines share. Revert: the guard removed -> "the text of page 6 could not
    be read -- searching the rest" over the answer."""
    backend = FakeBackend(needles={1: 1, 5: 2, 8: 1}, xml_fails={5})
    v = fake_tab(12, backend)
    try:
        sink, _sub = listed(v, "w1", "needle")
        settle(v, sink.finished, 20)
        pump(v, 0.2)
        # No answer stands before it: the list's own start_search parked a
        # step whose line list_open takes down (stale find line, F1).
        v.set_find_status('PdfPane: "needle" (the list) -- page 2; the '
                          "search was cleared")
        line = v.view._st.get("pdfpane_find")
        v._deliver_hits([5], None, "a late failure")
        pump(v, 0.2)
        check("R1 a late failure of a failed page leaves the line alone",
              5 in v.search.failed and line
              and v.view._st.get("pdfpane_find") == line,
              repr(v.view._st.get("pdfpane_find")))
    finally:
        done_closing(v)
    # While a walk waits on a later page, a late second failure of the page
    # it already crossed does not put that page's line over "searching page
    # 9..." (F3's gate lets a waiting walk's lines through; this is R1's).
    backend = FakeBackend(needles={1: 1, 5: 1, 8: 1}, xml_fails={5})
    v = fake_tab(12, backend)
    gate = threading.Event()
    real_stext = backend.stext

    def stext(path, pages, form="json", *a, **k):
        if form == "xml" and list(pages) == [9]:
            gate.wait(20)
        return real_stext(path, pages, form, *a, **k)
    backend.stext = stext
    try:
        v.start_search("needle")
        settle(v, lambda: v._pending_step is None, 20)
        v.step_search(1, v.tab_place)
        waiting = settle(v, lambda: 5 in v.search.failed
                         and v._pending_step is not None
                         and "searching page 9" in (
                             v.view._st.get("pdfpane_find") or ""), 20)
        line = v.view._st.get("pdfpane_find")
        said = []
        real_say = v._set_search_status
        v._set_search_status = lambda text: said.append(text) or \
            real_say(text)
        v._deliver_hits([5], None, "a late failure")
        pump(v, 0.1)
        check("R1 a walk waits on page 9: a late failure of page 6 says "
              "nothing of page 6", waiting and not any(
                  "page 6" in (text or "") for text in said)
              and v.view._st.get("pdfpane_find") == line,
              repr((line, said)))
    finally:
        gate.set()
        done_closing(v)
    # A walk that crosses a page whose XML fails still says so on its way
    # (the lines R1 and F3 keep off a finished answer are a walk's).
    backend = FakeBackend(needles={5: 1, 8: 1}, xml_fails={5})
    v = fake_tab(12, backend)
    said = []
    real = v._set_search_status
    v._set_search_status = lambda text: said.append(text) or real(text)
    try:
        v.start_search("needle")
        settle(v, lambda: v._pending_step is None, 20)
        check("R1 a walk crossing a failed page says so on its way",
              any("the text of page 6 could not be read -- searching the "
                  "rest" in (text or "") for text in said), repr(said))
    finally:
        done_closing(v)


def mixed_pdf():
    """Five pages, two of them (2 and 4) set in a font whose name breaks
    mutool's XML (xml-fix's crafted name): readable as JSON, unreadable as
    the structured text the walk and a list read."""
    sys.path.insert(0, FIX)
    import mkpdf
    bad = "/A#22#20size#3D#2212#22#3E#0A#3Cchar#26"
    cmap = ("/CIDInit /ProcSet findresource begin 12 dict begin begincmap "
            "/CMapName /X def 1 begincodespacerange <00> <FF> "
            "endcodespacerange 1 beginbfchar <41> <0041> endbfchar "
            "endcmap CMapName currentdict /CMap defineresource pop end end")
    fonts, pages = {}, []
    for i, (name, text) in enumerate((
            ("/Helvetica", "hay one"), (bad, "needle two"),
            ("/Helvetica", "needle three"), (bad, "needle four"),
            ("/Helvetica", "hay five"))):
        fonts[1000 + 2 * i] = "<< /Length %d >>\nstream\n%s\nendstream" % (
            len(cmap), cmap)
        fonts[1001 + 2 * i] = ("<< /Type /Font /Subtype /Type1 /BaseFont %s "
                               "/ToUnicode %d 0 R >>" % (name, 1000 + 2 * i))
        pages.append({"media": "0 0 612 792",
                      "res": "/Font << /F1 %d 0 R >>" % (1001 + 2 * i),
                      "content": "BT /F1 24 Tf 72 700 Td (%s) Tj ET" % text})
    folder = tempfile.mkdtemp(prefix="a case ", dir=TMP)
    path = os.path.join(folder, "mixed.pdf")
    mkpdf.build(path, pages, fonts)
    return path


@row("R6-F3")
def _():
    """Review 6, F3 (class 1, since ff04547): the walk answers; then Find
    All reads a page whose XML fails, the list's first read of it. That
    failure must not overwrite the walk's answer on `pdfpane_find` with
    "the text of page N could not be read -- searching the rest" -- no
    walk is searching -- and the line stays the answer after the list is
    done; the list says the page in its own status. Real MuPDF, mixed.pdf,
    three rounds of three queries [review 6's rv_note_r6.py, 6 of 6].
    Revert: the walk's lines said whatever read failed."""
    view, v, _backend = open_tab(mixed_pdf())
    try:
        bad = []
        for round_ in range(3):
            for query in ("needle four", "hay", "needle"):
                v.start_search(query, page=0)
                settle(v, lambda: v._pending_step is None, 20)
                walk = v.view._st.get("pdfpane_find")
                sink = Sink()
                sub, _line = v.list_open("w1", sink)
                settle(v, lambda: sub is None or sub.final is not None, 20)
                pump(v, 0.6)
                after = v.view._st.get("pdfpane_find")
                # The count says the answer again as it moves (its re-say):
                # the key must still be the cursor's line, never a walk's
                # progress line.
                if v.search.cursor is None:
                    ok = after == walk          # "no match": as it was
                else:
                    ok = the_cursors_line(v, after)
                if not ok or "searching the rest" in (after or ""):
                    bad.append((round_, query, walk, after))
                v.list_close("w1")
        last = sink.last.line if sink.last is not None else ""
        check("R6-F3 the list's reads leave the key the cursor's line",
              not bad, repr(bad[:2]))
        check("R6-F3 the list says the unreadable page in its own status",
              "could not be read" in last, repr(last))
    finally:
        done_closing(v)


try:
    for name, function in ROWS:
        if not ONLY or name in ONLY:
            try:
                function()
            except Exception as e:
                import traceback
                traceback.print_exc()
                check("%s raised" % name, False, repr(e))
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print()
print("FAILED: %s" % FAIL if FAIL else "all passed")
sys.exit(1 if FAIL else 0)

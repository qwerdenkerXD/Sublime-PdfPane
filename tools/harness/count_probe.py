"""The find line's count (design ~/.claude-scratch/pdfpane/count/design.md
rev 2, his answers of 2026-11-30, the three attacks' fixes; PLAN "The find
line's count").

The real Viewer, pdftext, listing and the MuPDF backend; only `sublime`, the
views and the active window are fakes. The active window's active sheet is
FRONT[0] (ACTIVE[0] the window, None for none): `_count_in_front` asks only
that. The stub runs no delayed timer, so the async tick is `v.poll()` called
by `settle(..., tick=True)`.

Fixtures: the repo's slides.pdf and verify.pdf (page 69 unreadable on
purpose); pgfmanual from TeX Live's docs, or the file PDFPANE_PGFMANUAL
names (the rows marked [pgf] need it, and print NOT RUN without it: they are
the rows a 4 MB read, a kill and a pause can be seen on); a 20,000-page PDF made by tests/bigpdf.py; FreeText variants of
verify.pdf made by `mutool run` (as save_text_probe's).

  R1   totals = an independent brute force (XML of every page, search_page),
       plain / case / whole word / regex; `partial` iff a page is unreadable.
       R1b [pgf] "a" whole word: 12,222 (the JSON index's lines give 12,065)
  R2   F3 M times from the first match comes back to it, K = 1..M, 1, past
       the unreadable page too (verify.pdf)
  R3   an unreadable page: a final total "on the pages that could be read"
       with its note, no "so far"
  R4   one page's XML failing: total = brute - its matches, its note
  R5   "so far" exactly while a page is to come: [pgf] during the index
       (every K and "at least" true against the final); a failed index ends
       it with its "not indexed" note
  R6   [pgf] typing leaves nothing of an old query; a key kills the read in
       flight within 50 ms
  R7   a reload mid-count: the new file's total
  R7b  a page failing in version 1 and readable in version 2
  R8   [pgf] F3 that reads a page while a count read is in flight: median
       within +60 ms of the count off
  R9   [pgf] a count answer never overwrites another line on the key
  R9b  a counted page whose later read fails: the line follows at once
  R10  Find All DONE: its count and note = the line's total and note
  R11  while list pages wait, no count read is taken
  R12  [pgf] the count's read steps aside for the UI (parse_convoy's mean)
  R13  20,000 pages: total 20,000; one line < 16 ms (the median)
  R14  Find All's cap: the list stops, the line reaches the total
  R15  [pgf] only the tab in front: a code tab, an image sheet, no window
  R16  [pgf] a clone in front counts; a twin's view in front does not
  R17  [pgf] a paused tab's F3 works and its line follows; no read starts
  R18  both forms (COUNT_FORM short and long) say the same numbers, and no
       count wording lives in viewer.py
  R19  the short form's cap note names the page's own count
  AT1  our own FreeText save mid-count: the new file's total, never the old
  AT2  [pgf] Escape (clear_search): no count read runs on or is taken after
  AP1  a paused 20,000-page tab: a tick is a front test, no tally
  AP1N three paused tabs: still front tests only
  AP2  33 ticks with the UI thread held: one _count_resume queued, not 33

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && PYTHONDONTWRITEBYTECODE=1 python3 count_probe.py [R1 R6 ...]
"""
import gc
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
ROWS = set(sys.argv[1:])
import sublime
from buffer_view import BufferView, RealPhantom, LAID
import PdfPane.core.viewer as V
import PdfPane.core.renderer as R
from PdfPane.core import listing
from PdfPane.core import pdftext as T
from PdfPane.core.renderer import detect_backend

sublime.Phantom = RealPhantom
HERE = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(
    __file__)), "PdfPane"))
FIX = os.path.join(HERE, "tests", "fixtures")
sys.path.insert(0, os.path.join(HERE, "tests"))
from bigpdf import big_pdf                              # noqa: E402

VERIFY = os.path.join(FIX, "verify.pdf")
SLIDES = os.path.join(FIX, "slides.pdf")
# pgfmanual: PDFPANE_PGFMANUAL names it, else the Debian/Ubuntu TeX Live doc
# paths. Without it the [pgf] rows print NOT RUN, never PASS (the harness's
# convention, as PDFPANE_MUTOOL_WIN's arms): the gate's NOT RUN count says so.
PGF = next((p for p in (
    os.environ.get("PDFPANE_PGFMANUAL"),
    "/usr/share/doc/texlive-doc/generic/pgf/pgfmanual.pdf",
    "/usr/share/texlive/texmf-dist/doc/generic/pgf/pgfmanual.pdf")
    if p and os.path.exists(p)), None)
NOT_RUN = []
FAIL = []
KEY = V.FIND_STATUS_KEY
clk = time.perf_counter
F = T.Flags
TMP = tempfile.mkdtemp(prefix="count probe ")          # a space, on purpose


def check(label, ok, detail=""):
    print("%-66s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    sys.stdout.flush()
    if not ok:
        FAIL.append(label)


def want(row, pgf=False):
    if ROWS and row not in ROWS:
        return False
    if pgf and PGF is None:
        if row not in NOT_RUN:
            NOT_RUN.append(row)
            print("%-66s NOT RUN (no pgfmanual: set PDFPANE_PGFMANUAL)" % row)
        return False
    return True


def kick(v):
    with v.text_cond:
        v._text_wake = True
        v.text_cond.notify()


def settle(v, until, timeout=60.0, step=0.01, tick=False):
    """Drain and kick until `until()`; `tick`: v.poll() every 120 ms, as
    the async tick does in Sublime (the stub runs no delayed timer)."""
    vs = v if isinstance(v, list) else [v]
    deadline = time.time() + timeout
    polled = 0.0
    while time.time() < deadline:
        if tick and time.time() - polled >= 0.12:
            polled = time.time()
            for each in vs:
                each.poll()
        sublime.drain()
        if until():
            return True
        for each in vs:
            kick(each)
        time.sleep(step)
    sublime.drain()
    return until()


class _Sheet:
    def __init__(self, view):
        self._view = view

    def view(self):
        return self._view


class FrontWindow:
    """The active window, as _count_in_front asks it: its active sheet's
    view is FRONT[0] (None: an image sheet, or no sheet)."""
    def id(self):
        return 424242

    def active_sheet(self):
        return _Sheet(FRONT[0]) if FRONT[0] is not None else None


FRONT = [None]
ACTIVE = [FrontWindow()]
sublime.active_window = lambda: ACTIVE[0]


def open_tab(path, backend, front=True, indexed=True):
    view = BufferView()
    view.extent = LAID
    # Keyed, as a PdfPane tab is (its clone finds it: viewer_of)
    view.settings().set("pdf_pane_path", path)
    v = V.Viewer(view, path, backend)
    V.VIEWERS[view.id()] = v
    if front:
        FRONT[0] = view
    v.start()
    if indexed:
        settle(v, lambda: v.layout is not None
               and v.index_state == "complete", 300, 0.02)
    else:
        settle(v, lambda: v.layout is not None, 120, 0.005)
    return v


def close(v):
    v.close()
    V.VIEWERS.pop(v.view.id(), None)
    sublime.drain()


def line(v):
    return v.view.get_status(KEY) or ""


def tally(v):
    return v.search.tally(v.unreadable_pages, v.index_state != "failed")


def total_of(v):
    return tally(v).total if v.search is not None else None


def counted_out(v):
    return v.search is not None and not tally(v).counting


def brute(path, query, flags=T.PLAIN):
    """Every page's XML, search_page: the independent count, and per page."""
    backend = detect_backend("mupdf")
    n = len(backend.geometry(path))
    total, per_page = 0, {}
    for lo in range(0, n, 16):
        pages = list(range(lo + 1, min(n, lo + 16) + 1))
        raw = backend.stext(path, pages, "xml", page_count=n)
        for number, page in zip(T.page_numbers(raw), T.parse_xml(raw)):
            hits = len(T.search_page(page, query, number - 1, flags))
            total += hits
            if hits:
                per_page[number - 1] = hits
    return total, per_page


FREETEXT_JS = """var doc = new PDFDocument(scriptArgs[0]);
for (var i = 2; i < scriptArgs.length; i++) {
  var spec = scriptArgs[i].split(":");
  var page = doc.loadPage(parseInt(spec[0]));
  var a = page.createAnnotation("FreeText");
  a.setRect([100, 100, 400, 140]);
  a.setContents(spec[1]);
  a.update();
  page.update();
}
doc.save(scriptArgs[1], "");
"""


def freetexts(source, name, marks):
    """`source` with a FreeText per (0-based page, text), by mutool run."""
    script = os.path.join(TMP, "freetext.js")
    with open(script, "w") as f:
        f.write(FREETEXT_JS)
    out = os.path.join(TMP, name)
    subprocess.run(["mutool", "run", script, source, out]
                   + ["%d:%s" % mark for mark in marks], check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return out


def flags_name(flags):
    return "".join(c for c, on in zip("rcw", flags) if on) or "-"


class Failing:
    """A backend whose XML of page `bad` (1-based) raises while `on`."""
    def __init__(self, real, bad):
        self.real, self.bad, self.on = real, bad, True

    def __getattr__(self, name):
        return getattr(self.real, name)

    def stext(self, path, pages, form="json", **kw):
        if self.on and form == "xml" and self.bad in pages:
            raise RuntimeError("page %d will not parse" % self.bad)
        return self.real.stext(path, pages, form, **kw)


class Sink(listing.Holder):
    """A Find All list's sink, as listing_probe and the attacks make it."""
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
        return self.last is not None and self.last.state in (
            listing.DONE, listing.CAPPED)


def spy_reads(v):
    """The count's reads: (start, end, pages, query, result)."""
    reads = []
    real = v._read_counts

    def counted(pages, query, flags, runner):
        start = clk()
        out = real(pages, query, flags, runner)
        reads.append((start, clk(), len(pages), query,
                      "cancelled" if out == V.COUNT_CANCELLED else "ok"))
        return out
    v._read_counts = counted
    return reads


def spy_tallies(v):
    calls = []
    real = v.search.tally

    def timed(*a, **kw):
        start = clk()
        out = real(*a, **kw)
        calls.append((clk() - start) * 1000)
        return out
    v.search.tally = timed
    return calls


def spy_lines(v):
    said = []
    real_say = v.say

    def spy(key, text, *a, **k):
        if key == KEY:
            said.append((text, v.search.cursor if v.search else None,
                         v.index_state))
        return real_say(key, text, *a, **k)
    v.say = spy
    return said


NOTE = re.compile(r"  \((?:page \d+'s text|the text of [^)]*) could not be "
                  r"read\)")
K_OF_M = re.compile(r"-- match ([\d,]+) of (?:at least )?([\d,]+)")
mupdf = detect_backend("mupdf")


def num(text):
    return int(text.replace(",", ""))


try:
    # ------------------------------------------------------------ R1-R3, R18
    QUERIES = [("the", F()), ("e", F()), ("The", F(case=True)),
               ("a", F(whole_word=True)), (r"\w+ing", F(regex=True))]
    if want("R1") or want("R2") or want("R3") or want("R18"):
        for doc in (SLIDES, VERIFY):
            v = open_tab(doc, mupdf)
            name = os.path.basename(doc)
            for q in QUERIES:
                truth = brute(doc, *q)[0]
                v.start_search(q[0], q[1], page=0)
                ok = settle(v, lambda: counted_out(v), 120)
                t = tally(v)
                check("R1 %s %r %s: total = brute; partial iff unreadable"
                      % (name, q[0], flags_name(q[1])),
                      ok and t.total == truth
                      and t.partial == bool(v.unreadable_pages),
                      "total %s partial %s, brute %d" % (
                          t.total, t.partial, truth))
                if not truth:
                    check("R1 %s %r: no match, no cursor" % (name, q[0]),
                          v.search.cursor is None
                          and "no match" in line(v), repr(line(v)))
                    continue
                # R2: K along the walk, in page order, on every page
                settle(v, lambda: v.search.cursor is not None, 30)
                first = v.search.cursor
                seen = []
                for step in range(truth + 1):
                    if step:
                        v.step_search(1)
                        settle(v, lambda: v._pending_step is None, 30, 0.002)
                    m = K_OF_M.search(line(v))
                    seen.append((v.search.cursor,
                                 num(m.group(1)) if m else None,
                                 num(m.group(2)) if m else None))
                wrong = [(i, c, k, m_) for i, (c, k, m_) in enumerate(seen)
                         if k != (i % truth) + 1 or m_ != truth]
                check("R2 %s %r: %d steps back to the first, K = 1..M, 1"
                      % (name, q[0], truth),
                      seen[-1][0] == first and not wrong,
                      "%d lines, %d wrong %s" % (len(seen), len(wrong),
                                                 wrong[:3]))
                text = line(v)
                if v.unreadable_pages:
                    check("R3 %s %r: the readable total, its note, no 'so "
                          "far'" % (name, q[0]),
                          "on the pages that could be read" in text
                          and "page 69's text could not be read" in text
                          and "so far" not in text, repr(text))
                else:
                    check("R3 %s %r: a whole total says no qualifier"
                          % (name, q[0]),
                          "could be read" not in text and "so far" not in text
                          and "(page " in text, repr(text))
                # R18: the long form says the same numbers
                listing.COUNT_FORM = "long"
                try:
                    v._set_cursor(v.search.cursor)
                    long_line = line(v)
                finally:
                    listing.COUNT_FORM = "short"
                    v._set_cursor(v.search.cursor)
                lm, sm = K_OF_M.search(long_line), K_OF_M.search(line(v))
                check("R18 %s %r: long and short forms, the same K and M"
                      % (name, q[0]),
                      bool(lm and sm) and lm.groups() == sm.groups()
                      and "on that page" in long_line
                      and "on that page" not in line(v),
                      "%r / %r" % (long_line, line(v)))
            close(v)
        import ast
        tree = ast.parse(open(os.path.join(HERE, "core", "viewer.py")).read())
        docstrings = set()
        for node in ast.walk(tree):
            body = getattr(node, "body", None)
            if isinstance(body, list) and body \
                    and isinstance(body[0], ast.Expr) \
                    and isinstance(body[0].value, ast.Constant):
                docstrings.add(id(body[0].value))
        strings = [node.value for node in ast.walk(tree)
                   if isinstance(node, ast.Constant)
                   and isinstance(node.value, str)
                   and id(node) not in docstrings]
        inline = [text for text in strings if any(
            w in text for w in ("could be read", "of at least",
                                "in all so far", "not indexed:"))]
        check("R18 no count wording in viewer.py's strings (listing's only)",
              not inline, "%s" % inline)

    if want("R1b", pgf=True):
        v = open_tab(PGF, mupdf)
        shipped = T._DEFER_TO
        T._DEFER_TO = frozenset()
        v.start_search("a", F(whole_word=True), page=0)
        ok = settle(v, lambda: counted_out(v), 600, 0.05)
        T._DEFER_TO = shipped
        check("R1b [pgf] 'a' whole word: 12,222 (the XML's, not the index's "
              "12,065)", ok and total_of(v) == 12222, "%s" % total_of(v))
        close(v)

    # ------------------------------------------------------------------ R4
    if want("R4"):
        truth, per = brute(VERIFY, "the")
        lost = per.get(4, 0)
        v = open_tab(VERIFY, Failing(mupdf, 5))
        v.start_search("the", F(), page=0)
        ok = settle(v, lambda: 4 in v.search.failed and counted_out(v), 60)
        v.step_search(1)
        settle(v, lambda: v._pending_step is None, 30)
        t = tally(v)
        text = line(v)
        check("R4 page 5's XML failing: total = brute - its matches, note",
              ok and t.partial and t.total == truth - lost and lost > 0
              and "on the pages that could be read" in text
              and "pages 5 and 69 could not be read" in text
              and "so far" not in text,
              "%r (brute %d, page 5 holds %d)" % (text, truth, lost))
        close(v)

    # ------------------------------------------------------------------ R5
    if want("R5", pgf=True):
        final, per = brute(PGF, "pgfmathparse")
        v = open_tab(PGF, mupdf, indexed=False)
        said = spy_lines(v)
        v.start_search("pgfmathparse", F(), page=0)
        for _ in range(40):
            v.step_search(1)
            settle(v, lambda: v._pending_step is None, 60, 0.005)
            if v.index_state == "complete":
                break
        ok = settle(v, lambda: counted_out(v), 300, 0.02)
        v.step_search(1)
        settle(v, lambda: v._pending_step is None, 60)
        bad, during = [], 0
        for text, cursor, state in said:
            m = K_OF_M.search(text)
            if state != "complete" and "so far" in text:
                during += 1
            if m and cursor is not None:
                rank = sum(n for p, n in per.items() if p < cursor[0]) \
                    + cursor[1] + 1
                if num(m.group(1)) != rank:
                    bad.append(("K", text, rank))
            least = re.search(r"at least ([\d,]+)", text)
            if least and num(least.group(1)) > final:
                bad.append(("at least", text))
        check("R5 [pgf] during the index: 'so far' said, every K and 'at "
              "least' true; none after", ok and during > 0 and not bad
              and total_of(v) == final and "so far" not in line(v),
              "%d lines with 'so far' while indexing, %d wrong %s; last %r"
              % (during, len(bad), bad[:2], line(v)))
        close(v)
    if want("R5"):
        # A failed index: its pages are unreadable, the total final with the
        # "not indexed" note. The chunk of pages 65-70 is held until the
        # count of the first chunk is done, then fails; the line is said
        # again as a list's preview says it (_set_cursor).
        held = threading.Event()

        class HeldIndex:
            def __init__(self, real):
                self.real = real

            def __getattr__(self, name):
                return getattr(self.real, name)

            def stext(self, path, pages, form="json", **kw):
                if form == "json" and pages[0] == 65:
                    held.wait(60)
                    raise RuntimeError("chunk 2 will not read")
                return self.real.stext(path, pages, form, **kw)
        v = open_tab(VERIFY, HeldIndex(mupdf), indexed=False)
        settle(v, lambda: 0 in v.index_probes, 60)
        v.start_search("the", F(), page=0)
        settle(v, lambda: v.search.cursor is not None, 60)
        open_line = line(v)             # pages 65-70 still to come
        known = set(v.search.resolved) | set(v.search.counted)
        per = brute(VERIFY, "the")[1]
        least = re.search(r"at least ([\d,]+)", open_line)
        # The "at least" is exactly the known pages' matches (an independent
        # brute force per page), not only a bound under the total: a wrong
        # "at least" on the line is red here as well as in find_line_probe's
        # H-list-pending (the review's thin spot).
        check("R5 the 'at least' is exactly the known pages' matches",
              least is not None and known
              and num(least.group(1)) == sum(per.get(p, 0) for p in known),
              "%r; known pages %s -> %d" % (open_line, sorted(known)[:10],
                                           sum(per.get(p, 0) for p in known)))
        held.set()
        settle(v, lambda: v.index_state == "failed" and counted_out(v), 60)
        v._set_cursor(v.search.cursor)
        t = tally(v)
        text = line(v)
        check("R5 a failed index: 'so far' before, then a final total with "
              "the 'not indexed' note",
              "so far" in open_line and t.total is not None and t.partial
              and "6 pages were not indexed: the text index failed" in text
              and "so far" not in text,
              "before %r; after %r" % (open_line, text))
        held.set()
        close(v)

    # ------------------------------------------------------------------ R6
    if want("R6", pgf=True):
        v = open_tab(PGF, mupdf)
        reads = spy_reads(v)
        ui = []
        word = "pgfmathparse"
        for i in range(1, len(word) + 1):
            start = clk()
            v.start_search(word[:i], F(), page=0)
            ui.append((clk() - start) * 1000)
            end = time.time() + 0.150
            while time.time() < end:
                sublime.drain()
                time.sleep(0.005)
        ok = settle(v, lambda: counted_out(v), 300, 0.02)
        stale = [p for p in v.search.counted
                 if p not in v.search.candidates]
        check("R6 [pgf] typing: the last total 144, nothing of an old query",
              ok and total_of(v) == 144 and not stale,
              "%s; keystroke start_search median %.1f max %.1f ms" % (
                  total_of(v), statistics.median(ui), max(ui)))
        lags, seen, results = [], 0, set()
        # A full (gen-2) collection landing inside a timed key cost key 1
        # 88-107 ms in some runs, ~20 ms without it, on e958f32, 60ab282
        # and 8008984 alike (~/.claude-scratch/pdfpane/r6/): the heap's
        # garbage is collected first and the survivors frozen out of the
        # collector until the keys are timed.
        gc.collect()
        gc.freeze()
        try:
            for i in range(8):
                v.start_search("e" if i % 2 == 0 else "the", F(), page=0)
                settle(v, lambda: bool(v._count_inflight), 60, 0.005)
                time.sleep(0.1)
                if not v._count_inflight:
                    continue
                seen += 1
                key = clk()
                # A query with no match: the walk asks no page, so only
                # start_search's own teardown can end the old read.
                v.start_search("zqxj" if i % 2 == 0 else "qzjx", F(),
                               page=0)
                settle(v, lambda: any(r[0] < key < r[1] for r in reads), 30,
                       0.001)
                for r in reads:
                    if r[0] < key < r[1]:
                        lags.append((r[1] - key) * 1000)
                        results.add(r[4])
        finally:
            gc.unfreeze()
        check("R6 [pgf] a key ends the read in flight within 50 ms",
              seen >= 6 and len(lags) == seen and max(lags) < 50
              and results == {"cancelled"},
              "%d keys over a read: %s ms, %s" % (
                  seen, ", ".join("%.1f" % x for x in lags), results))
        close(v)

    # ------------------------------------------------------------ R7, R7b
    if want("R7"):
        # A reload mid-count onto a version whose page 10 says "e" ten
        # times more (a FreeText): a page counted before the reload must
        # be counted again (the version's numbers go with forget()).
        doc = os.path.join(TMP, "the doc.pdf")
        shutil.copyfile(VERIFY, doc)
        os.utime(doc, (time.time() - 3600,) * 2)
        more = freetexts(VERIFY, "more e.pdf", [(9, "eeeeeeeeee")])
        truth = brute(more, "e")[0]
        v = open_tab(doc, mupdf)
        v.start_search("e", F(), page=0)
        settle(v, lambda: 9 in v.search.counted, 60, 0.002)
        mid = dict(v.search.counted)
        shutil.copyfile(more, doc)
        os.utime(doc, (time.time() - 60,) * 2)
        v.reload()
        ok = settle(v, lambda: v.index_state == "complete"
                    and counted_out(v), 60)
        v.step_search(1)
        settle(v, lambda: v._pending_step is None, 30)
        check("R7 a reload mid-count: the new file's total",
              ok and 9 in mid and total_of(v) == truth,
              "%s vs %d (page 10 counted %s before the reload); %r" % (
                  total_of(v), truth, mid.get(9), line(v)))
        close(v)
    if want("R7b"):
        doc = os.path.join(TMP, "the doc.pdf")
        shutil.copyfile(VERIFY, doc)
        os.utime(doc, (time.time() - 3600,) * 2)
        truth = brute(VERIFY, "the")[0]
        failing = Failing(mupdf, 5)
        v = open_tab(doc, failing)
        v.start_search("the", F(), page=0)
        settle(v, lambda: counted_out(v), 60)
        v.step_search(1)
        settle(v, lambda: v._pending_step is None, 30)
        first = line(v)
        failing.on = False
        os.utime(doc, (time.time() - 30,) * 2)
        v.reload()
        ok = settle(v, lambda: v.index_state == "complete"
                    and counted_out(v), 60)
        v.step_search(1)
        settle(v, lambda: v._pending_step is None, 30)
        notes = NOTE.findall(line(v))
        check("R7b page 5 failing in version 1, read in version 2",
              ok and "pages 5 and 69" in first and total_of(v) == truth
              and notes == ["  (page 69's text could not be read)"],
              "v1 %r; v2 %r (brute %d)" % (first, line(v), truth))
        close(v)

    # ------------------------------------------------------------------ R8
    if want("R8", pgf=True):
        v = open_tab(PGF, mupdf)

        def f3_times(count_on, presses=10):
            if not count_on:
                v._queue_count = lambda: None
            v.start_search("e", F(), page=600)
            settle(v, lambda: v.search.cursor is not None, 60)
            out = []
            for _ in range(presses):
                page, i = v.search.cursor
                hits = v.search.resolved.get(page) or []
                v.search.cursor = (page, max(0, len(hits) - 1))
                for later in [p for p in v.search.resolved if p > page]:
                    del v.search.resolved[later]
                    v.text_rects.pop(later, None)
                if count_on:
                    settle(v, lambda: bool(v._count_inflight), 30, 0.002)
                    time.sleep(0.1)
                else:
                    time.sleep(0.3)
                sublime.drain()
                busy = bool(v._count_inflight)
                before = v.search.cursor
                start = clk()
                v.step_search(1)
                settle(v, lambda: v.search.cursor != before
                       and v._pending_step is None, 30, 0.001)
                out.append(((clk() - start) * 1000, busy))
            if not count_on:
                del v._queue_count
            return out
        on, off = f3_times(True), f3_times(False)
        t_on, t_off = [t for t, _ in on], [t for t, _ in off]
        # The bar: a key's kill measured 9-48 ms (R6), so +100 ms holds
        # it with the load of a gate beside; a read F3 waited out is
        # 0.5-0.9 s (the revert).
        check("R8 [pgf] F3 that reads a page: counting vs not, median +100 "
              "ms at most", sum(b for _, b in on) >= 8
              and statistics.median(t_on) < statistics.median(t_off) + 100,
              "on (%d over a count read) median %.0f max %.0f; off median "
              "%.0f max %.0f ms" % (sum(b for _, b in on),
                                    statistics.median(t_on), max(t_on),
                                    statistics.median(t_off), max(t_off)))
        close(v)

    # ------------------------------------------------------------ R9, R9b
    if want("R9", pgf=True):
        v = open_tab(PGF, mupdf)
        reads = spy_reads(v)
        v.start_search("node", F(), page=0)
        settle(v, lambda: v.search.cursor is not None, 60)
        v.set_find_status("PdfPane: an event line")
        n = len(reads)
        settle(v, lambda: len(reads) >= n + 3, 60, 0.005)
        check("R9 [pgf] count answers never overwrite an event line",
              len(reads) >= n + 3 and line(v) == "PdfPane: an event line",
              "%d answers after it; key %r" % (len(reads) - n, line(v)))
        close(v)
    if want("R9b"):
        failing = Failing(mupdf, 0)
        failing.on = False
        v = open_tab(VERIFY, failing)
        v.start_search("the", F(), page=0)
        ok = settle(v, lambda: counted_out(v), 60)
        v.step_search(1)
        settle(v, lambda: v._pending_step is None, 30)
        before = line(v)
        page = max(v.search.counted)            # counted, never walked
        on_it = v.search.counted[page]
        failing.bad, failing.on = page + 1, True
        with v.text_cond:                       # the screen asks for it
            v._xml_want.append(page)
            v._text_wake = True
            v.text_cond.notify()
        settle(v, lambda: page in v.search.failed, 30)
        after = line(v)
        mb, ma = K_OF_M.search(before), K_OF_M.search(after)
        check("R9b a counted page failing later: the line follows at once",
              bool(ok and on_it and mb and ma)
              and num(ma.group(2)) == num(mb.group(2)) - on_it
              and "pages %s and %s could not be read" % tuple(
                  sorted((page + 1, 69))) in after,
              "page %d counted %s; %r -> %r" % (page + 1, on_it, before,
                                                after))
        close(v)

    # ----------------------------------------------------------- R10, R11
    if want("R10") or want("R11"):
        for label, path, backend in (("slides", SLIDES, mupdf),
                                     ("verify", VERIFY, mupdf),
                                     ("verify p5 failing", VERIFY,
                                      Failing(mupdf, 5))):
            v = open_tab(path, backend)
            taken = []
            real_next = v._next_text_job

            def logged(real_next=real_next, v=v, taken=taken):
                listed = len(v._xml_list)
                job = real_next()
                if job:
                    taken.append((job[0], job[2] if len(job) > 2
                                  and isinstance(job[2], str) else "",
                                  listed))
                return job
            v._next_text_job = logged
            for q, flags in (("the", F()), ("e", F()),
                             (r"\w+ing", F(regex=True))):
                del taken[:]
                v.start_search(q, flags, page=0)
                sink = Sink()
                sub, _said = v.list_open("t", sink)
                ok = settle(v, lambda: sink.finished() and counted_out(v),
                            180)
                v.step_search(1)
                settle(v, lambda: v._pending_step is None, 30)
                t = tally(v)
                lnote = NOTE.findall(line(v))
                fnote = NOTE.findall(sink.last.line if sink.last else "")
                if want("R10"):
                    check("R10 %s %r %s: Find All's count and note = the "
                          "line's" % (label, q, flags_name(flags)),
                          ok and sink.last.state == listing.DONE
                          and sub.count == t.total
                          and (lnote == fnote or not t.partial),
                          "list %s %r | line %r" % (
                              sub.count, sink.last.line if sink.last
                              else None, line(v)))
                if want("R11"):
                    early = [j for j in taken if j[0] == "count" and j[2]]
                    lists = sum(1 for j in taken if j[1] == "list")
                    # slides' four pages are all the walk's first read
                    check("R11 %s %r: no count read taken while list pages "
                          "wait" % (label, q), not early
                          and (lists > 0 or label == "slides"),
                          "%d list reads, %d count reads, %d taken over "
                          "waiting list pages" % (
                              lists, sum(1 for j in taken
                                         if j[0] == "count"), len(early)))
                v.list_close("t")
            close(v)

    # ----------------------------------------------------------------- R12
    if want("R12", pgf=True):
        # parse_convoy_probe's measure on the count's own path: a worker
        # loops the real Viewer._read_counts over pgfmanual pp. 100-109's
        # XML (read once, so the arm is the parse and the search alone); a
        # thread registered by defer_to plays the UI.
        n = len(mupdf.geometry(PGF))
        raw = mupdf.stext(PGF, list(range(100, 110)), "xml", page_count=n)

        class Cached:
            supports_stext = True

            def stext(self, *a, **kw):
                return raw
        host = types.SimpleNamespace(backend=Cached(), path=PGF,
                                     password=None, n_pages=lambda: n)

        def arm(defer):
            stop, go = threading.Event(), threading.Event()
            calls, rounds = [], []

            def work():
                go.wait()
                while not stop.is_set():
                    out = V.Viewer._read_counts(
                        host, list(range(99, 109)), "e", F(),
                        R.KillableRunner())
                    rounds.append(sum(out.values()))

            def ui():
                defer(threading.get_ident())
                go.set()
                for _ in range(40):
                    time.sleep(0.120)
                    for _ in range(20):
                        start = clk()
                        time.sleep(0)
                        calls.append((clk() - start) * 1000)
                stop.set()
            threads = [threading.Thread(target=work),
                       threading.Thread(target=ui)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            return statistics.fmean(calls), len(rounds)
        shipped = T._DEFER_TO

        def none(_ident):
            T._DEFER_TO = frozenset()

        def as_shipped(ident):
            T._DEFER_TO = shipped
            T.defer_to(ident)
        try:
            mean_a, rounds_a = arm(none)
            mean_b, rounds_b = arm(as_shipped)
        finally:
            T._DEFER_TO = shipped
        check("R12 [pgf] the count's read steps aside: mean B < 2.5 ms, "
              "A > 3 ms", mean_b < 2.5 and mean_a > 3.0,
              "A (courtesy off) %.2f ms, %d reads; B %.2f ms, %d reads" % (
                  mean_a, rounds_a, mean_b, rounds_b))

    # ------------------------------------------------- R13, AP1, AP1N, AP2
    if want("R13") or want("AP1") or want("AP1N") or want("AP2"):
        BIG = big_pdf(os.path.join(TMP, "big.pdf"))
        shipped = T._DEFER_TO
        T._DEFER_TO = frozenset()
        a = open_tab(BIG, mupdf, indexed=False)
        a.start_search("Hello", F(), page=0)
        settle(a, lambda: a.index_state == "complete", 900, 0.05)
        if want("R13"):
            ok = settle(a, lambda: counted_out(a), 600, 0.05)
            times = []
            for _ in range(20):
                start = clk()
                a._cursor_line()
                times.append((clk() - start) * 1000)
            # The median, as the design states it; the max of 20 samples
            # of a pure-Python pass doubles under a neighbour's load (the
            # review's F3: 16.6 ms once), so its bound is only generous.
            check("R13 20,000 pages: total 20,000; one line < 16 ms median",
                  ok and total_of(a) == 20000
                  and statistics.median(times) < 16 and max(times) < 64,
                  "%s; line median %.1f max %.1f ms; %r" % (
                      total_of(a), statistics.median(times), max(times),
                      line(a)))
        T._DEFER_TO = shipped

        def paused_tab(v):
            """A count under way, then a code tab in front: paused."""
            v.start_search("Hello", F(), page=0)
            FRONT[0] = v.view
            settle(v, lambda: len(v.search.counted) > 1500, 120, 0.005)
            FRONT[0] = BufferView()
            settle(v, lambda: v._count_paused and not v._count_inflight
                   and not v._count_want, 30, 0.01, tick=True)
            return v._count_paused

        def ticks(vs, n=25):
            """Each tick as the host does it: every poll, then the UI
            callbacks it queued (timed)."""
            ui = []
            for _ in range(n):
                for v in vs:
                    v.poll()
                start = clk()
                sublime.drain()
                ui.append((clk() - start) * 1000)
                time.sleep(0.12)
            return ui
        if want("AP1"):
            paused = paused_tab(a)
            calls = spy_tallies(a)
            ui = ticks([a])
            check("AP1 a paused 20,000-page tab: a tick is a front test, no "
                  "tally", paused and not calls and max(ui) < 1.0,
                  "%d tallies; the tick's UI callbacks median %.3f max %.3f "
                  "ms" % (len(calls), statistics.median(ui), max(ui)))
        if want("AP2"):
            paused_tab(a)
            sublime.drain()
            ran = []
            real_resume = a._count_resume

            def resume():
                ran.append(1)
                real_resume()
            a._count_resume = resume
            for _ in range(33):
                a.poll()
            start = clk()
            sublime.drain()
            took = (clk() - start) * 1000
            del a._count_resume
            check("AP2 33 ticks while the UI thread is held: one "
                  "_count_resume queued", len(ran) == 1 and took < 5,
                  "%d ran, %.2f ms" % (len(ran), took))
        if want("AP1N"):
            tabs = [a]
            for _ in range(2):
                b = open_tab(BIG, mupdf, indexed=False)
                settle(b, lambda: b.index_state == "complete", 900, 0.05)
                tabs.append(b)
            states = [paused_tab(v) for v in tabs]
            calls = [spy_tallies(v) for v in tabs]
            ui = ticks(tabs)
            check("AP1N three paused 20,000-page tabs: front tests only",
                  all(states) and not any(calls) and max(ui) < 2.0,
                  "paused %s; tallies %s; a tick's UI median %.3f max %.3f "
                  "ms" % (states, [len(c) for c in calls],
                          statistics.median(ui), max(ui)))
            for b in tabs[1:]:
                close(b)
        close(a)

    # ----------------------------------------------------------------- R14
    if want("R14"):
        truth = brute(VERIFY, "e")[0]
        cap = listing.CAP
        listing.CAP = 50
        try:
            v = open_tab(VERIFY, mupdf)
            v.start_search("e", F(), page=0)
            sink = Sink()
            sub, _said = v.list_open("t", sink)
            ok = settle(v, lambda: sink.finished() and counted_out(v), 120)
            v.step_search(1)
            settle(v, lambda: v._pending_step is None, 30)
            m = K_OF_M.search(line(v))
            check("R14 Find All's cap: the list stops, the line reaches the "
                  "total", ok and sink.last.state == listing.CAPPED
                  and total_of(v) == truth and m is not None
                  and num(m.group(2)) == truth,
                  "list %s at %s; line %r (brute %d)" % (
                      sink.last.state if sink.last else None, sub.count,
                      line(v), truth))
            v.list_close("t")
            close(v)
        finally:
            listing.CAP = cap

    # ---------------------------------------------- R15, R16, R17, AT2 [pgf]
    if want("R15", pgf=True) or want("R16", pgf=True) \
            or want("R17", pgf=True) or want("AT2", pgf=True):
        shipped = T._DEFER_TO
        T._DEFER_TO = frozenset()
        a = open_tab(PGF, mupdf)
        reads = spy_reads(a)
        if want("R15"):
            a.start_search("node", F(), page=0)
            settle(a, lambda: len(a.search.counted) > 30, 120, 0.01)
            for label, front, window in (
                    ("a code tab", BufferView(), ACTIVE[0]),
                    ("an image sheet", None, ACTIVE[0]),
                    ("no active window", a.view, None)):
                FRONT[0], ACTIVE[0] = front, window
                away = clk()
                settle(a, lambda: not a._count_inflight
                       and not a._count_want, 30, 0.005, tick=True)
                before = len(a.search.counted)
                settle(a, lambda: False, 1.5, 0.01, tick=True)
                late = [r for r in reads if r[0] > away + 0.15]
                check("R15 [pgf] %s in front: no read starts after 150 ms"
                      % label, not late and a._count_paused
                      and len(a.search.counted) == before,
                      "%d started late, paused %s" % (len(late),
                                                      a._count_paused))
                ACTIVE[0], FRONT[0] = FrontWindow(), a.view
                back = clk()
                settle(a, lambda: any(r[0] > back for r in reads), 10, 0.005,
                       tick=True)
                first = [r[0] - back for r in reads if r[0] > back]
                check("R15 [pgf] back in front: it goes on within 300 ms",
                      bool(first) and first[0] < 0.3,
                      "%.0f ms, %d pages kept" % (
                          (first[0] * 1000) if first else -1, before))
            ok = settle(a, lambda: counted_out(a), 300, 0.05, tick=True)
            check("R15 [pgf] the total after three pauses: 6,560",
                  ok and total_of(a) == 6560, "%s" % total_of(a))
        if want("R16"):
            clone = a.view.clone()
            a.start_search("pgfmathparse", F(), page=0)
            FRONT[0] = clone
            ok = settle(a, lambda: counted_out(a), 300, 0.02, tick=True)
            check("R16 [pgf] a clone in front counts",
                  V.viewer_of(clone) is a and ok and total_of(a) == 144,
                  "%s, paused %s" % (total_of(a), a._count_paused))
            b = open_tab(PGF, mupdf, front=False)
            a.start_search("node", F(), page=0)
            FRONT[0] = b.view
            settle(a, lambda: False, 1.0, 0.01, tick=True)
            check("R16 [pgf] another Viewer of the same file in front: this "
                  "one waits", a._count_paused and not a._count_in_front()
                  and b._count_in_front(), "paused %s" % a._count_paused)
            close(b)
        if want("R17"):
            FRONT[0] = a.view
            a.start_search("node", F(), page=0)
            settle(a, lambda: len(a.search.counted) > 30, 120, 0.01)
            FRONT[0] = BufferView()
            settle(a, lambda: a._count_paused and not a._count_inflight, 30,
                   0.005, tick=True)
            n = len(reads)
            before = a.search.cursor
            a.step_search(1)
            settle(a, lambda: a._pending_step is None, 30, 0.005, tick=True)
            settle(a, lambda: False, 0.5, 0.01, tick=True)
            check("R17 [pgf] a paused tab: F3 works, its line follows, no "
                  "read starts", a.search.cursor != before
                  and K_OF_M.search(line(a)) is not None
                  and "so far" in line(a) and len(reads) == n,
                  "%s -> %s; %r; %d reads" % (before, a.search.cursor,
                                              line(a), len(reads) - n))
        if want("AT2"):
            FRONT[0] = a.view
            for arm_name in ("in flight", "wanted"):
                del reads[:]
                a.start_search("node", F(), page=0)
                settle(a, lambda: bool(a._count_inflight), 60, 0.001)
                if arm_name == "wanted":
                    settle(a, lambda: not a._count_inflight, 30, 0.001)
                    with a.text_cond:
                        a._count_want = [
                            p for p in sorted(a.search.candidates)
                            if p not in a.search.resolved
                            and p not in a.search.counted][:40]
                cleared = clk()
                a.clear_search()
                settle(a, lambda: False, 2.0, 0.01, tick=True)
                after = [r for r in reads if r[0] >= cleared]
                ran_on = [r for r in reads if r[0] < cleared < r[1]
                          and (r[1] - cleared > 0.05 or r[4] == "ok")]
                check("AT2 [pgf] Escape with a read %s: none runs on or "
                      "starts after" % arm_name, not after and not ran_on,
                      "started after %d, ran on %s" % (
                          len(after), [(round(r[1] - cleared, 3), r[4])
                                       for r in ran_on]))
        T._DEFER_TO = shipped
        close(a)

    # ----------------------------------------------------------------- R19
    if want("R19"):
        bands = V.MAX_HIT_BANDS
        V.MAX_HIT_BANDS = 3
        try:
            v = open_tab(SLIDES, mupdf)
            v.start_search("e", F(), page=0)
            settle(v, lambda: counted_out(v), 60)
            v.step_search(1)
            settle(v, lambda: v._pending_step is None, 30)
            page = v.search.cursor[0]
            n = len(v.search.resolved[page])
            rects = len(v.text_rects[page][1])
            text = line(v)
            check("R19 the short form's cap note names the page's own count",
                  n == rects and n > 3
                  and text.endswith("  (at most 3 of that page's %d marked)"
                                    % n),
                  "%r (hits %d, rects %d)" % (text, n, rects))
            close(v)
        finally:
            V.MAX_HIT_BANDS = bands

    # ----------------------------------------------------------------- AT1
    if want("AT1"):
        zebra = [(p, "zebra") for p in list(range(11)) + [59]]
        v1 = freetexts(VERIFY, "v1.pdf", zebra)
        v2 = freetexts(VERIFY, "v2.pdf", zebra[:-1])
        doc = os.path.join(TMP, "the saved doc.pdf")
        shutil.copyfile(v1, doc)
        v = open_tab(doc, mupdf)
        v.start_search("zebra", F(), page=0)
        settle(v, lambda: counted_out(v) and v.search.cursor is not None, 60)
        v.step_search(1)
        settle(v, lambda: v._pending_step is None, 30)
        before = line(v)
        held = 59 in v.search.counted
        said = spy_lines(v)
        shutil.copyfile(v2, doc)
        st = os.stat(doc)
        os.utime(doc, ns=(st.st_atime_ns, st.st_mtime_ns + 2 * 10 ** 9))
        v.stat(by_save=True, text_kept=False)     # the flush's own claim
        ok = settle(v, lambda: v.index_state == "complete"
                    and counted_out(v), 60)
        v.step_search(1)
        settle(v, lambda: v._pending_step is None, 30)
        truth = brute(doc, "zebra")[0]
        old = [t for t, _c, _s in said if " of 12" in t]
        check("AT1 our own FreeText save mid-count: the new file's total, "
              "never the old one again",
              held and ok and total_of(v) == truth == 11 and not old
              and " of 11 " in line(v),
              "before %r; after %r; old totals said after the save: %d" % (
                  before, line(v), len(old)))
        close(v)
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print()
if NOT_RUN:
    print("NOT RUN (no pgfmanual; PDFPANE_PGFMANUAL unset): %d row(s): %s"
          % (len(NOT_RUN), " ".join(NOT_RUN)))
print("FAILED: %s" % FAIL if FAIL else "all passed")
sys.exit(1 if FAIL else 0)

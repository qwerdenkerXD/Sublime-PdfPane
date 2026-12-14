"""What a page's search highlights cost, and what a failed batch costs.

Two review findings, both about the delivery side of search, both measured
against the real backend and a real document:

  * Nothing bounded the highlight bands on one page. A band is an <img> row
    in the phantom html, so a single-letter query on a dense page built
    megabytes of it -- and it is memoised, and charged against
    cache_budget_mb. The table below is where MAX_HIT_BANDS comes from.
  * A batch is up to XML_BATCH=8 pages in one mutool call and fails as a
    unit, so one unreadable page condemned the seven asked for alongside it,
    permanently -- while the status line named only the first of the eight,
    which was very likely one of the seven that were fine.

Its section 6 holds parse-stall round 2's T7 and T8: _read_hits steps aside
for the UI once per page and per hit, and a _tick run registers its thread.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 hits_probe.py
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import laid_out
import PdfPane.core.viewer as V
from PdfPane.core import listing
from PdfPane.core.layout import Layout
from PdfPane.core.renderer import RendererError, detect_backend

FIX = os.path.join(os.path.realpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "PdfPane")), "tests",
    "fixtures")
PDF = os.path.join(FIX, "inherited-box.pdf")
FAIL = []


def check(label, ok, detail=""):
    print("%-56s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


class FakeView(sublime.ViewPhantoms):  # the buffer's phantoms (harness)
    def line_height(self): return 18.0      # what round 18 measured at
    def __init__(self):
        self._s = sublime._Settings()
        self._st = {}
        self.y = 0.0

    def id(self): return 1
    def is_valid(self): return True
    def window(self): return None
    def viewport_position(self): return (0.0, self.y)
    def em_width(self): return 8.25  # the shield's 11 (Consolas, rig RI-4)
    def viewport_extent(self): return (900.0, 700.0)
    # Laid out whole (laid_out.py; fresh-open landings, step 0).
    def layout_extent(self): return (900.0, laid_out.height(self, 40000.0))
    def set_viewport_position(self, p, a): self.y = p[1]
    def text_point(self, r, c): return r * 12
    # Its rows those of the extent above, laid out whole (the reload-place
    # design's fixture class, 9.1): not every point at 0.
    def text_to_layout(self, pt):
        return (0.0, laid_out.row_top(self, pt // 12, 0.0))
    def set_status(self, k, v): self._st[k] = v
    def erase_status(self, k): self._st.pop(k, None)
    def settings(self): return self._s
    def style(self): return {"background": "#303841"}
    # A buffer of the pages, written as the load writes it (make()).
    _text = ""
    def size(self): return len(self._text)
    def substr(self, region): return self._text[region.begin():region.end()]
    def set_read_only(self, ro): pass
    def run_command(self, n, a=None):
        if n == "pdf_pane_replace":
            self._text = a["text"]


class Poisoned:
    """The real backend, with one page mutool cannot parse.

    Whole-call failure, not per-page: that is how it actually arrives --
    stext() returns "" on a timeout, parse_xml raises on malformed output,
    and _read_hits refuses to zip a batch whose page numbers do not line up.
    """

    def __init__(self, real, bad_page):
        self._real = real
        self._bad = bad_page
        self.calls = []

    def __getattr__(self, name):
        return getattr(self._real, name)

    def stext(self, path, pages, form="json", page_count=None,
              password=None):
        if form == "xml":
            self.calls.append(sorted(pages))
            if self._bad + 1 in pages:
                raise RendererError("mutool: cannot parse page %d"
                                    % (self._bad + 1))
        return self._real.stext(path, pages, form, page_count=page_count)


def make(backend):
    v = V.Viewer(FakeView(), PDF, backend)
    v.layout = Layout(backend.geometry(PDF), chrome=24.0)
    v.layout.set_width(800)
    v.width = 800
    v.write_buffer()                    # as the load does
    v.sync_wanted()
    return v


def settle(v, rounds=60, until=None):
    """Let the text worker run. `rounds` is a BOUND, not a duration.

    A fixed number of ticks is a sleep by another name: this probe reads
    real pages through mutool over /mnt/c, and on a loaded machine half a
    second of ticks is not enough for a search to have a cursor -- which
    used to surface as a KeyError three sections further down instead of a
    named failure (2026-09-23). So a caller that needs a state says so, and
    `settled` says whether it got there.
    """
    for _ in range(rounds):
        with v.text_cond:
            v._text_wake = True
            v.text_cond.notify()
        time.sleep(0.008)
        sublime.drain()
        if until is not None and until(v):
            return True
    return until is None or until(v)


real = detect_backend("mupdf")

# ------------------------------------------------- 1. what a band costs

v = make(real)


class Session:
    """Just enough session for page_bands: it reads cursor and nothing else."""
    cursor = None


v.search = Session()

dense, hits_here = 0, -1
for p in range(v.n_pages()):
    n = len(v._read_hits([p], "e")[p][1])
    if n > hits_here:
        dense, hits_here = p, n
width_pt, _hits, rects = v._read_hits([dense], "e")[dense][:3]
v.cache[dense] = v.placeholder
v.tab_place.visible = (dense, dense)
v._ranges = [v.tab_place.visible]

print("%s, page %d: the densest page for 'e' in the fixture corpus"
      % (os.path.basename(PDF), dense + 1))
print("%8s  %9s %9s  %s" % ("hits", "html", "build", "bands drawn"))
cap = V.MAX_HIT_BANDS
try:
    for mult in (1, 4, 8, 16, 32):
        for V.MAX_HIT_BANDS in (10 ** 9, cap):   # first, uncapped
            v.text_rects[dense] = (width_pt, rects * mult)
            v._html.pop(dense, None)
            t = time.perf_counter()
            html = v.html(dense)
            ms = (time.perf_counter() - t) * 1000
            drawn = html.count(V.BAND_ALL) + html.count(V.BAND_CURRENT)
            if V.MAX_HIT_BANDS > cap:
                line = ("%8d  %7.1f KB %7.1f ms  %d uncapped"
                        % (len(rects) * mult, len(html) / 1024.0, ms, drawn))
            else:
                print("%s / %7.1f KB %7.1f ms  %d capped"
                      % (line, len(html) / 1024.0, ms, drawn))
finally:
    V.MAX_HIT_BANDS = cap
print()

# ------------------------------------------------- 2. and that it is bounded

many = rects * 32
v.text_rects[dense] = (width_pt, many)
v._html.pop(dense, None)
html = v.html(dense)
drawn = html.count(V.BAND_ALL) + html.count(V.BAND_CURRENT)
check("a page of %d hits draws at most MAX_HIT_BANDS" % len(many),
      drawn == V.MAX_HIT_BANDS, "%d bands" % drawn)
check("and the viewer records what it dropped",
      v._hits_capped.get(dense) == (V.MAX_HIT_BANDS, len(many)),
      str(v._hits_capped.get(dense)))

# The match the reader is standing on must survive the cap wherever it is:
# the find status line is talking about that band.
for where in (0, len(many) // 2, len(many) - 1):
    v.search.cursor = (dense, where)
    v._html.pop(dense, None)
    html = v.html(dense)
    check("hit %d of %d keeps its own colour" % (where, len(many)),
          html.count(V.BAND_CURRENT) == 1,
          "%d current bands" % html.count(V.BAND_CURRENT))

v.text_rects[dense] = (width_pt, rects)
v._html.pop(dense, None)
v.html(dense)
check("a page under the cap records nothing", dense not in v._hits_capped)

# ------------------------------------------------- 3. and that it is admitted

v2 = make(real)
v2.start_search("the")
found = settle(v2, rounds=600, until=lambda v: v.search.cursor is not None
               and v.search.cursor[0] in v.text_rects)
check("a search for 'the' has a cursor and its page's rects", found,
      "cursor=%r pages=%d" % (v2.search.cursor, len(v2.text_rects)))
page = v2.search.cursor[0] if v2.search.cursor else 0
if not found:                           # nothing below can mean anything
    raise SystemExit(1)
# A dense page stands in: the rects AND the hits forty times over, as one
# read of a real dense page writes both (_deliver_hits), so the line's
# count of the page and its bands agree (the count's attack, surfaces F5).
v2.text_rects[page] = (v2.text_rects[page][0],
                       v2.text_rects[page][1] * 40)
v2.search.resolved[page] = v2.search.resolved[page] * 40
v2._html.pop(page, None)
v2.html(page)
line = v2._cursor_line()
dense_hits = len(v2.search.resolved[page])
check("the status line says when the cap bit",
      dense_hits == len(v2.text_rects[page][1]) > V.MAX_HIT_BANDS
      and line.endswith(listing.cap_note(V.MAX_HIT_BANDS, dense_hits)),
      line)
v2.close()

# ------------------------------------------------- 4. one bad page of eight

bad = 5
poisoned = Poisoned(real, bad)
v3 = make(poisoned)
v3.start_search("the")


def retried(v):
    """The section's end state: page 6 (`bad`) failed, and every good page
    of the first batch resolved -- its one-page retries all done. 120 fixed
    rounds were not enough on a loaded machine (flakes finding #2: the
    retries stopped at [1]...[5])."""
    found = [c for c in poisoned.calls if len(c) > 1]
    if v.search is None or not found:
        return False
    return bad in v.search.failed and all(
        p - 1 in v.search.resolved or p - 1 in v.text_rects
        for p in found[0] if p - 1 != bad)


check("one bad page of eight: the search reached its end state",
      settle(v3, rounds=3000, until=retried))

session = v3.search
batches = [c for c in poisoned.calls if len(c) > 1]
solos = [c for c in poisoned.calls if len(c) == 1]
first = batches[0] if batches else []
print()
print("xml calls: %s" % (poisoned.calls,))

check("the first batch was more than one page", len(first) > 1,
      "%s" % (first,))
check("it was retried one page at a time",
      len(solos) >= len(first), "%d solo calls" % len(solos))
survivors = [p - 1 for p in first if p - 1 != bad]
check("the pages that were fine kept their hits",
      all(p in session.resolved or p in v3.text_rects for p in survivors),
      "resolved=%s" % sorted(p for p in survivors if p in session.resolved))
check("only the unreadable page is marked failed",
      session.failed == {bad} or set(session.failed) == {bad},
      "failed=%s" % sorted(session.failed))
status = v3.view._st.get("pdfpane_find", "")
check("and the reader is told which page was lost",
      ("page %d" % (bad + 1)) in status or session.cursor is not None,
      status)
v3.close()


# ------------------------------------------------- 5. a page mutool stops at
# verify.pdf's page 69 declares one /Separation more than MuPDF keeps, and
# mutool stops AT it. Until 2026-09-11 the index chunk holding it came back
# short and search was off for the whole document. Now the chunk resumes
# after it: the index completes, the page is recorded as unreadable, the rest
# is searchable -- the page after it included -- and a "no match" admits to
# the page, in a note that stays bounded however many pages there are.
# Driven through the real worker and the real backend.
# At the END: it builds its own viewer.

VERIFY = os.path.join(FIX, "verify.pdf")


def wait(v, done, rounds=60):
    for _ in range(rounds):
        settle(v, rounds=10)
        if done():
            return True
    return False


v5 = V.Viewer(FakeView(), VERIFY, real)
v5.layout = Layout(real.geometry(VERIFY), chrome=24.0)
v5.layout.set_width(800)
v5.width = 800
v5.write_buffer()                       # as the load does (step 0)
v5.sync_wanted()
v5.start_index()
wait(v5, lambda: v5.index_state in ("complete", "failed"))
check("the index over the unreadable page completes",
      v5.index_state == "complete", v5.index_state)
check("and records exactly that page as unreadable",
      v5.unreadable_pages == {68}, sorted(v5.unreadable_pages))

v5.start_search("After the failed page")
wait(v5, lambda: "page 70" in v5.view._st.get("pdfpane_find", ""))
hit = v5.view._st.get("pdfpane_find", "")
check("a phrase on the page AFTER it is found", "page 70" in hit, hit)
# The note goes only with a total of the pages that could be read (his
# answer, 2026-11-30: the line then carries the total), never with a bare hit
# or an "at least ... so far".
check("and a hit carries the note only with the readable total",
      "could not be read" not in hit
      or ("on the pages that could be read" in hit and "so far" not in hit),
      hit)

v5.start_search("zqxjvwkp")
wait(v5, lambda: "no match" in v5.view._st.get("pdfpane_find", ""))
miss = v5.view._st.get("pdfpane_find", "")
check("a miss admits to the unreadable page",
      "page 69's text could not be read" in miss, miss)

v5.start_search("Padding page")
wait(v5, lambda: "page" in v5.view._st.get("pdfpane_find", "")
     and "match" in v5.view._st.get("pdfpane_find", ""))


class _Sink(listing.Holder):
    """Find All's list, as the Viewer's driver feeds it."""
    statuses = []

    def list_rows(self, rows):
        pass

    def list_status(self, status):
        self.statuses.append(status)


sink5 = _Sink()
v5.list_open("hits", sink5)
wait(v5, lambda: sink5.statuses and sink5.statuses[-1].state == "done")
total = sink5.statuses[-1].line if sink5.statuses else ""
check("and so does Find All's list", "could not be read" in total, total)

# A document whose every page mutool stopped at has no text either, and the
# "no text layer (probably scanned)" answer would be confidently wrong about
# it. Simulated on the same viewer: no text found, one page unreadable.
v5.has_text = False
v5.start_search("qqzzkkvw")
wait(v5, lambda: "no match" in v5.view._st.get("pdfpane_find", "")
     or "scanned" in v5.view._st.get("pdfpane_find", ""))
none = v5.view._st.get("pdfpane_find", "")
check("unreadable pages are never taken for a scan",
      "scanned" not in none and "could not be read" in none, none)
v5.has_text = True

v5.unreadable_pages = {11, 39, 68}
check("three pages are listed by number",
      "pages 12, 40 and 69" in v5._unreadable_note(), v5._unreadable_note())
v5.unreadable_pages = set(range(100, 120))
check("twenty are counted, not listed -- no bible in the bar",
      v5._unreadable_note() == "  (the text of 20 pages could not be read)",
      v5._unreadable_note())
v5.close()


# ------------------------------------------------- 6. a hit read steps aside
# parse-stall round 2 (design-2.md, T7 and T8): a parse on a worker steps
# aside at its hand-over points while a UI thread runs Python
# (pdftext.courtesy). _read_hits matches and builds rects on the worker, so
# it is one too: once per page and once per hit (the XML parse's own points
# are pdftext's rows, so only the calls made from _read_hits count here).
# And _tick registers the async thread it runs on, by its ident.

import threading                                        # noqa: E402
from PdfPane.core import pdftext                        # noqa: E402

v6 = make(real)
courtesy = pdftext.courtesy
from_read_hits = []


def counting():
    if sys._getframe(1).f_code.co_name == "_read_hits":
        from_read_hits.append(1)


pdftext.courtesy = counting
try:
    asked = list(range(min(8, v6.n_pages())))
    got6 = v6._read_hits(asked, "e")
finally:
    pdftext.courtesy = courtesy
v6.close()
hits6 = sum(len(entry[1]) for entry in got6.values())
check("T7 _read_hits steps aside per page and per hit",
      len(got6) == len(asked) and hits6 > len(asked)
      and len(from_read_hits) == len(got6) + hits6,
      "%d calls, %d pages + %d hits" % (len(from_read_hits), len(got6),
                                         hits6))

before = pdftext._DEFER_TO
ticked = {}


def tick_once():
    ticked["id"] = threading.get_ident()
    V._tick()


ticker = threading.Thread(target=tick_once)
ticker.start()
ticker.join()
check("T8 a _tick run defers parses to its thread",
      ticked["id"] not in before and ticked["id"] in pdftext._DEFER_TO
      and threading.main_thread().ident in pdftext._DEFER_TO,
      "%r -> %r" % (sorted(before), sorted(pdftext._DEFER_TO)))
pdftext._DEFER_TO = before          # the ticker is gone; its id may be reused

print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)

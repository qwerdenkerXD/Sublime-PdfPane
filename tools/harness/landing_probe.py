"""Fresh-open landings: land when laid out (design 3, 2026-11-17).

A long or byte-heavy PDF is not laid out by Sublime when its load reaches
on_ready: `layout_extent` is a page prefix (the rig's 2,460 px) for seconds,
every scroll is clamped to it, and the last read-back repair puts y at 0.
PdfPane must not move or record against such a view; what it wants to do
then is held (`owed`) and done at the first reading that qualifies.

The scene is a view that lays out as the rig measured it (LView, on the
harness's BufferView: a real buffer, clones, row tops): `partial` px until
complete(), which lays the rest out and puts y at 0 (measured); the bytes'
extent while the buffer holds a read-back's bytes; every write clamped to
the extent, as Sublime clamps; and `on_set`, a poll run from inside
set_viewport_position (the B1 window). The poll is the real Viewer.poll,
the clock a fake one (`CLOCK`). Rows are the design's (section 6); the
reverts that turn each one RED are in the build notes.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 landing_probe.py
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
from buffer_view import BufferView
import PdfPane.core.viewer as V
from PdfPane.core.layout import Layout
from PdfPane.core import synctex

FAIL = []


def check(label, ok, detail=""):
    print("%-66s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


# -- the fake clock: the poll's `now` (the last exit, 2.6) ------------------

CLOCK = [1000.0]


class _Time(object):
    """time, with time() on the probe's clock."""
    def __getattr__(self, name):
        return getattr(time, name)

    def time(self):
        return CLOCK[0]


V.time = _Time()


class Box:
    def __init__(self):
        self.w_pt, self.h_pt = 595.0, 842.0
        self.rot, self.ox_pt, self.oy_pt = 0, 0.0, 0.0


class FakeBackend:
    name = "mupdf"
    supports_invert = supports_tint = supports_outline = True
    # Nothing a reload would start a worker for: the landing is the row.
    supports_links = supports_annotations = supports_stext = False
    supports_pictures = False
    speed_factor = 1.0

    def __init__(self, n):
        self.n = n

    def outline(self, pdf, password=None):
        return []

    def geometry(self, pdf, password=None):
        return [Box() for _ in range(self.n)]

    def render(self, *args, **kwargs):
        return {}                       # no rasters: the layout is the row


N = 70
PDF = os.path.join(os.environ.get("TMPDIR") or "/tmp", "landing probe.pdf")
BYTES = "%PDF-1.5 a read-back's bytes\n" * 3000


class LView(BufferView):
    """A view laid out as the rig measured (see the module's docstring)."""

    def __init__(self, buffer=None):
        BufferView.__init__(self, buffer)
        self.laid_chrome = None         # None: only `partial` laid out
        self.partial = 2460.0
        self.bytes_h = 2000000.0        # the bytes' extent (fig's: longer)
        self.refused = None             # a whole extent settled refuses
        self.refused_chrome = None      # ... and its rows, when they agree
        self.on_set = None
        self.layout = None              # the Viewer's, for clone rows
        self.writes = 0
        # Its rows too, the tab's as well as a clone's: since the drawn
        # window (2026-12-02) PdfPane reads the chrome off the tab's own
        # rows, never off the whole extent.
        self.row_tops = self.rows

    @property
    def whole(self):
        """The whole extent once laid out: the Layout's pages at their
        current widths (Sublime lays a zoom out again) and the chrome
        Sublime really draws (`laid_chrome`)."""
        if self.laid_chrome is None or self.layout is None:
            return None
        return sum(self.layout._page_heights()) \
            + self.layout.n_pages() * self.laid_chrome

    def clone(self):
        clone = LView(self.store)
        clone.layout = self.layout
        clone.partial = self.partial
        return clone

    def bytes_in(self):
        return self.store.text.startswith("%PDF")

    def layout_extent(self):
        if self.bytes_in():
            return (26638.0, self.bytes_h)
        if self.refused is not None:
            return (900.0, self.refused)
        return (900.0, self.whole if self.whole is not None
                else self.partial)

    def set_viewport_position(self, p, animate=True):
        if self.on_set is not None:
            hook, self.on_set = self.on_set, None
            hook()
        self.writes += 1
        top = max(0.0, self.layout_extent()[1] - self.viewport_extent()[1])
        self.x, self.y = float(p[0]), min(max(0.0, float(p[1])), top)

    def rows(self, row):
        """The view's row tops: the pages' once laid -- each page its
        picture and the chrome Sublime really draws (`laid_chrome`), never
        the Viewer's Layout (attack-f3c's lesson) -- rows of line_px over
        the bytes, before its layout came, or while it is laid out only in
        part (`refused`) -- unless the refused extent is a whole one whose
        chrome the Layout refuses (`refused_chrome`, L8b): then its rows
        are that extent's, the pages' at that chrome (the reload-place
        design's fixture class, 9.1: an extent and rows that agree)."""
        if self.refused is not None and self.layout is not None \
                and self.refused_chrome is not None \
                and not self.bytes_in():
            heights = self.layout._page_heights()
            row = min(row, len(heights) - 1)
            return sum(heights[:row]) + row * self.refused_chrome
        if self.bytes_in() or self.whole is None or self.layout is None \
                or self.refused is not None:
            return row * self.line_px
        heights = self.layout._page_heights()
        row = min(row, len(heights) - 1)
        return sum(heights[:row]) + row * self.laid_chrome

    def complete(self, chrome=None):
        """Sublime lays the rest out: the whole extent, y to 0 (measured,
        RQ1: inside the last repair, before the first whole reading)."""
        chrome = self.layout.chrome if chrome is None else chrome
        for view in self.store._views:
            view.laid_chrome = chrome
            view.y = 0.0

    def clobber(self):
        """A read-back's bytes land: the buffer is no page lines, every
        view's y clamped to the bytes' extent (Sublime's)."""
        self.store.text = BYTES
        self.store.starts = None
        for view in self.store._views:
            top = max(0.0, view.bytes_h - view.viewport_extent()[1])
            view.y = min(view.y, top)


def scene(laid=False, n=N, clone=False):
    """A Viewer on an LView, its load done as _loaded does it (layout,
    write_buffer), not laid out yet unless `laid`."""
    sublime._pending[:] = []
    del sublime._delayed[:]
    view = LView()
    v = V.Viewer(view, PDF, FakeBackend(n))
    V.VIEWERS[view.id()] = v
    v.layout = Layout([Box() for _ in range(n)], chrome=24.0)
    # The fit width (inline pages: the viewport less the host line's
    # reserve and a side each way), as _loaded sets it.
    v.width = V.fit_room(view)
    v.layout.set_width(v.width)
    view.layout = v.layout
    v.write_buffer()
    v.last_stat = time.time() + 1e9          # no disk tick
    clones = []
    if clone:
        other = view.clone()
        other.row_tops = other.rows
        clones.append(other)
    if laid:
        view.complete()
        tick(v)
    return (v, view) if not clone else (v, view, clones[0])


def loaded(page=None, clone_page=None, n=N, zoom=None, clone_width=None):
    """A Viewer through the real _loaded (nav_probe's route): the
    session's pdf_pane_page `page` on the tab and `clone_page` on a clone,
    else the store's, and its pdf_pane_zoom `zoom`. A clone too, with no
    stored page, when `clone_width` names its viewport's width. Not laid
    out."""
    sublime._pending[:] = []
    del sublime._delayed[:]
    view = LView()
    clone = None
    if zoom is not None:
        view.settings().set("pdf_pane_zoom", zoom)
    if page is not None:
        view.settings().set("pdf_pane_page", page)
    if clone_page is not None or clone_width is not None:
        clone = view.clone()
        if clone_page is not None:
            clone.settings().set("pdf_pane_page", clone_page)
        if clone_width is not None:
            clone.viewport_extent = lambda: (clone_width, 800.0)
        clone.row_tops = clone.rows
    v = V.Viewer(view, PDF, FakeBackend(n))
    V.VIEWERS[view.id()] = v
    v._loaded(v.generation, [Box() for _ in range(n)], "", None, False,
              None, None)
    view.layout = v.layout
    if clone is not None:
        clone.layout = v.layout
    v.last_stat = time.time() + 1e9
    return v, view, clone


def tick(v, dt=0.12):
    """One poll on the fake clock, then the UI queue."""
    CLOCK[0] += dt
    v.last_stat = time.time() + 1e9
    v.poll()
    sublime.drain()


def page_shown(v, view):
    place = v.place(view)
    return v.layout.anchor_from(place.to_layout(view.y))[0] + 1


def page_of(v, y):
    return v.layout.anchor_from(y)[0] + 1


def stored_page(place):
    a = place.last_anchor
    return None if a is None else a[0] + 1


def store():
    return V.remembered_page(PDF)


def bar(view):
    return view._st.get("pdfpane") or ""


def sync_line(view):
    return view._st.get("pdfpane_sync") or ""


def record_on(page):
    """A synctex view record a third down `page` (1-based)."""
    return synctex.ViewRecord(page, 100.0, 300.0, 72.0, 300.0, 450.0, 10.0)


def forward(v, page):
    """The forward search's answer for `page` (1-based), as _forward_done
    gets it from the worker."""
    v._forward_done("/x/main.tex", 12, [record_on(page)], None, None,
                    False, 0)


def flashed(v):
    return v.flash is not None


def target_of(v, page):
    """reveal_rect's y for a record on `page` (1-based)."""
    i = page - 1
    rect = synctex.record_box(record_on(page), v.layout.boxes[i])
    w, _h = v.layout.page_size(i)
    y = v.layout.offsets()[i] + v.layout.chrome \
        + rect[1] * float(w) / v.layout.boxes[i].w_pt
    return max(0.0, y - 800.0 / 3.0)


def fresh_store(page):
    V.remember_page(PDF, page)


# ===================================================================== L1
# FS-1: a forward search into a partial view. In the wait the view does not
# move, no line, no flash, where it is going -- and no page named, the
# buffer being page lines in a partial layout (his decision A, 2026-11-18:
# a page only when certain) -- nothing recorded; at the whole: the target,
# the line, the flash.
fresh_store(5)
v, view = scene()
p = v.tab_place
tick(v)
forward(v, 40)
writes = view.writes
for _ in range(5):
    tick(v)
check("L1 in the wait: the view not written, y 0",
      view.writes == writes and view.y == 0.0, "y %.0f" % view.y)
check("L1 in the wait: no forward line, no flash",
      "is on page" not in sync_line(view) and not flashed(v),
      repr(sync_line(view)))
check("L1 in the wait: no page named (page lines, a partial layout), going "
      "to the target",
      bar(view).startswith(u"Page \u2013 / 70 (laying out; going to 40)  ")
      and view.y == 0.0, repr(bar(view)))
check("L1 in the wait: nothing recorded (store, pdf_pane_page)",
      store() == 5 and view.settings().get("pdf_pane_page") is None,
      "store %s, page setting %s" % (store(),
                                     view.settings().get("pdf_pane_page")))
view.complete()
tick(v)
check("L1 at the whole: on the target, owed none",
      abs(view.y - target_of(v, 40)) < 1.0 and p.owed is None and p.laid,
      "y %.0f, target %.0f" % (view.y, target_of(v, 40)))
check("L1 at the whole: the line and the flash, then",
      "is on page 40" in sync_line(view) and flashed(v), repr(sync_line(view)))
tick(v)
check("L1 after: the bar and the store say 40",
      bar(view).startswith("Page 40 / 70  ") and store() == 40,
      "%r, store %s" % (bar(view), store()))

# ===================================================================== L2
# FS-2: store 9 stays 9 in the wait; it lands on p. 9 (the load's restore,
# set_viewport_y, with the read-back's repairs between).
fresh_store(9)
v, view, _none = loaded()                       # the store's p. 9
p = v.tab_place
seen = set()
for i in range(6):
    if i in (1, 3):
        view.clobber()                          # a read-back piece
    tick(v)
    seen.add(store())
    seen.add(view.settings().get("pdf_pane_page"))
check("L2 in the wait (with repairs): store 9, nothing else recorded",
      seen <= {9, None} and store() == 9, repr(sorted(seen, key=str)))
view.complete()
tick(v)
tick(v)
check("L2 at the whole: on p. 9, store 9, pdf_pane_page 9",
      page_shown(v, view) == 9 and store() == 9
      and view.settings().get("pdf_pane_page") == 9,
      "p. %d, store %s" % (page_shown(v, view), store()))

# ===================================================================== L3
# FS-3: the page route (open_at(page=10) -> turn_to -> goto).
fresh_store(1)
v, view = scene()
p = v.tab_place
p.goto(10)
tick(v)
check("L3 in the wait: no page named, going to 10, view at the top",
      bar(view).startswith(u"Page \u2013 / 70 (laying out; going to 10)  ")
      and view.y == 0.0, repr(bar(view)))
view.complete()
tick(v)
check("L3 at the whole: on p. 10", page_shown(v, view) == 10,
      "p. %d" % page_shown(v, view))

# ===================================================================== L4
# Settled at on_ready: the same call, the same lines and counts as master.
fresh_store(1)
v, view = scene(laid=False)
view.complete()                                 # laid out before the press
p = v.tab_place
before = p.destinations
forward(v, 40)
check("L4 laid: lands in the same call, the line and the flash with it",
      abs(view.y - target_of(v, 40)) < 1.0 and "is on page 40"
      in sync_line(view) and flashed(v), "y %.0f" % view.y)
check("L4 laid: one destination, nothing owed, laid, bar without the note",
      p.destinations == before + 1 and p.owed is None and p.laid
      and "laying out" not in bar(view), "%d, %r" % (p.destinations - before,
                                                     bar(view)))
check("L4 laid: _hold_reveal armed as on master (one 60 ms timer)",
      len([t for t in sublime._delayed if t[0] - sublime._now[0] == 60]) == 1,
      repr([t[0] - sublime._now[0] for t in sublime._delayed]))
p.goto(12)
check("L4 laid: goto writes the view at once",
      page_shown(v, view) == 12 and p.owed is None, "p. %d" % page_shown(v, view))

# ==================================================================== L-W
# W-1: in the wait the bar's first number is read from the view's own rows
# (clone_range's rule), never from the stored place; a dash while they are
# no pages.
def wait_bar(v, view):
    tick(v)
    return bar(view)


# L-W1: the tab's rows are the Layout's inside a partial extent that holds
# p. 3; Sublime's own scroll (a wheel) puts the view there in the wait. Rows
# read in the wait are no certainty (the rig on 2715427 saw them name pages
# no frame showed): the dash, wherever the wheel goes (decision A).
fresh_store(1)
v, view = scene()
view.partial = v.layout.page_top(5)
view.row_tops = lambda row: v.layout.offsets()[min(row, N - 1)]
p = v.tab_place
tick(v)
forward(v, 40)
tick(v)
view.y = v.layout.page_top(2) + 10.0            # the wheel, inside partial
check("L-W1 a wheel over page lines in the wait (p. 3's rows): the dash",
      p.owed is not None and wait_bar(v, view).startswith(
          u"Page \u2013 / 70 (laying out; going to 40)  "), repr(bar(view)))
view.y = v.layout.page_top(1) + 10.0
check("L-W1 ... and to p. 2's rows: the dash",
      wait_bar(v, view).startswith(u"Page \u2013 / 70 (laying out; going to 40)  "),
      repr(bar(view)))

# L-W2: a read-back's bytes in the buffer while owed: no page is shown.
# The poll says nothing over bytes (it posts the repair); a status write
# that is not the poll's does -- a render's delivery ends in
# update_status().
fresh_store(1)
v, view = scene()
p = v.tab_place
tick(v)
forward(v, 40)
tick(v)
view.clobber()
v.update_status()                               # deliver's, over the bytes
check("L-W2 bytes in the buffer while owed: the dash form",
      p.owed is not None and bar(view).startswith(
          u"Page \u2013 / 70 (laying out; going to 40)  ")
      and u"\u00a7" not in bar(view), repr(bar(view)))
sublime.drain()

# L-W3: a clone whose rows are not laid while it is owed: the dash; its
# rows laid (the tab still partial): still the dash (decision A).
v, view, clone = loaded(page=4, clone_page=9)
cp = v.place(clone)
tick(v)
check("L-W3 a clone, rows unlaid, owed: the dash form",
      cp.owed is not None and bar(clone).startswith(
          u"Page \u2013 / 70 (laying out; going to 9)  "), repr(bar(clone)))
clone.row_tops = lambda row: v.layout.offsets()[min(row, N - 1)]
clone.y = v.layout.page_top(1) + 10.0
tick(v)
check("L-W3 ... its rows laid, still owed: still the dash",
      cp.owed is not None and bar(clone).startswith(
          u"Page \u2013 / 70 (laying out; going to 9)  "), repr(bar(clone)))

# L-W5: the section and "could not be drawn" describe the page SHOWN -- the
# one certain page, page 1 at the top of the empty buffer's wait; with no
# page shown, neither is said.


def emptied(view):
    """The buffer empty, as the rig measured it in the wait."""
    view.store.text = ""
    view.store.starts = None


fresh_store(1)
v, view = scene()
v._install_outline([(0, "Opening", 1), (0, "Far away", 40)])
v.failed = set([0, 39])
p = v.tab_place
tick(v)
forward(v, 40)
tick(v)
v.apply_phantoms()
emptied(view)
v.update_status()
check("L-W5 in the wait: the shown page's section and failed note",
      bar(view).startswith("Page 1 / 70 (laying out; going to 40)  ")
      and u"\u00a7 Opening" in bar(view) and "Far away" not in bar(view)
      and "could not be drawn" in bar(view), repr(bar(view)))
v.failed = set([39])
v.update_status()
check("L-W5 ... the target's failed note is not the shown page's",
      "could not be drawn" not in bar(view), repr(bar(view)))
v.failed = set([0, 39])
view.clobber()
v.update_status()
check("L-W5 no page shown: no section, no failed note",
      bar(view).startswith(u"Page \u2013 ") and u"\u00a7" not in bar(view)
      and "could not be drawn" not in bar(view), repr(bar(view)))
sublime.drain()

# L-W4: Home in the wait over page lines: owed p. 1, but no page is
# certain there -- the dash with "going to 1" (Home's "(laying out)" alone is
# the empty buffer's, L-W6).
fresh_store(1)
v, view = scene()
p = v.tab_place
tick(v)
p.goto(1)
tick(v)
check("L-W4 Home over page lines in the wait: the dash, going to 1",
      p.owed is not None and bar(view).startswith(
          u"Page \u2013 / 70 (laying out; going to 1)  "), repr(bar(view)))

# L-W6: a fresh open's wait with the buffer EMPTY (the rig's RIG-5: size 0
# from on_ready until the buffer is ours) and our phantoms up -- every one at
# point 0, page 1's title and sheet first: the bar says "Page 1" while the
# view's top is inside page 1's slot (his decision 2026-11-18); below it the
# rig found no push order (build2b's re-check: page 1 again at slot 2, the
# target at slot 3), so the dash. The poll rewrites the bar on a scroll in
# the wait (no render, no other status write). No phantoms up -> the dash.


fresh_store(1)
v, view, other = scene(clone=True)
p = v.tab_place
tick(v)
forward(v, 40)
tick(v)
v.apply_phantoms()
emptied(view)
v._repairing = True             # the repair does not take in the wait (rig)
tick(v)
check("L-W6 the empty buffer, phantoms up, y 0: page 1's sheet -- 'Page 1 / "
      "70 (laying out; going to 40)'",
      p.owed is not None and view.size() == 0 and not v.buffer_is_ours()
      and bar(view).startswith("Page 1 / 70 (laying out; going to 40)  "),
      repr(bar(view)))
slot = v.layout.offsets()[1]            # page 1's line and sheet
view.y = slot - 10.0                    # still inside page 1's slot
tick(v)
check("L-W6 ... a wheel inside page 1's slot: still 'Page 1'",
      bar(view).startswith("Page 1 / 70 (laying out; going to 40)  "),
      repr(bar(view)))
view.y = slot + 10.0                    # a wheel past it: no render, a tick
tick(v)
check("L-W6 ... a wheel past page 1's slot: the dash, at the next tick",
      bar(view).startswith(u"Page \u2013 / 70 (laying out; going to 40)  "),
      repr(bar(view)))
view.y = v.layout.offsets()[2] + 10.0   # the model's slot 3: not known
tick(v)
check("L-W6 ... deeper (the model's slot 3): the dash",
      bar(view).startswith(u"Page \u2013 / 70 (laying out; going to 40)  "),
      repr(bar(view)))
view.y = 0.0                            # back to the top
tick(v)
check("L-W6 ... back to the top: 'Page 1' again",
      bar(view).startswith("Page 1 / 70 (laying out; going to 40)  "),
      repr(bar(view)))
p.goto(1)                               # Home in the wait
tick(v)
check("L-W6 ... Home in the wait: 'Page 1 / 70 (laying out)'",
      p.owed is not None
      and bar(view).startswith("Page 1 / 70 (laying out)  "),
      repr(bar(view)))
cp = v.place(other)
cp.goto(1)
tick(v)
check("L-W6 ... its clone, owed p. 1: 'Page 1 / 70 (laying out)'",
      cp.owed is not None
      and bar(other).startswith("Page 1 / 70 (laying out)  "),
      repr(bar(other)))
v._pushed = None                        # no phantoms of ours up
tick(v)
check("L-W6 ... no phantoms of ours up: the dash",
      bar(view).startswith(u"Page \u2013 / 70 (laying out; going to 1)  "),
      repr(bar(view)))
v._repairing = False
sublime.drain()

# L-W7: the turn (the rig on 2715427): the empty buffer's wait, then the
# buffer becomes our page lines just before the landing, its rows not laid
# at the view's y yet (every line's top still 0: the rows read the last
# page), owed -- a status write then (a render's delivery) says the dash,
# never the rows' page; then the landing's own line.
fresh_store(1)
v, view = scene()
p = v.tab_place
tick(v)
forward(v, 40)
tick(v)
v.apply_phantoms()
emptied(view)
v.update_status()
was = bar(view)
v.write_buffer()                        # our page lines again
v.apply_phantoms()
view.row_tops = lambda row: 0.0         # not laid at the view's y yet
v.update_status()                       # deliver's
turn = bar(view)
view.row_tops = None
view.complete()
tick(v)
tick(v)
check("L-W7 the turn to page lines before the landing: the dash, never the "
      "rows' page; then the landing's line",
      was.startswith("Page 1 / 70 (laying out; going to 40)  ")
      and turn.startswith(u"Page \u2013 / 70 (laying out; going to 40)  ")
      and bar(view).startswith("Page 40 / 70  ") and p.owed is None,
      repr((was, turn, bar(view))))

# ===================================================================== L5
# Replaced: a forward search, then turn_to p. 3 -> p. 3, the forward line
# never said; two forwards -> the second's line only.
v, view = scene()
p = v.tab_place
forward(v, 10)
p.goto(3)
view.complete()
tick(v)
tick(v)
check("L5 forward then turn_to 3: lands p. 3, the forward line never said",
      page_shown(v, view) == 3 and "is on page" not in sync_line(view)
      and not flashed(v), "p. %d, %r" % (page_shown(v, view), sync_line(view)))
v, view = scene()
forward(v, 10)
forward(v, 20)
view.complete()
said = []
real = v._set_sync_status
v._set_sync_status = lambda text, hold=False: (said.append(text),
                                               real(text, hold))[1]
tick(v)
check("L5 two forwards: the second's line only",
      [s for s in said if "is on page" in s] == [
          "PdfPane: main.tex:12 is on page 20"], repr(said))

# ===================================================================== L6
# PdfPane's keys in the wait act on the target.
v, view = scene()
p = v.tab_place
tick(v)
forward(v, 10)                                  # Back pushed: the top
p.step_page(1)
check("L6 PgDn in the wait: the target moves to p. 11, the view does not",
      stored_page(p) == 11 and view.y == 0.0, "stored p. %s" % stored_page(p))
y = p.reader_position()[1]
p.scroll_by(200)
check("L6 scroll_by(+200) in the wait: not clamped to the partial",
      abs(p.reader_position()[1] - (y + 200)) < 0.5,
      "%.0f -> %.0f" % (y, p.reader_position()[1]))
was = p.reader_position()
p.goto(30, remember=False, keep_place=False)    # the outline's preview
p.put_back(was)                                 # ... and its cancel
check("L6 outline preview + cancel in the wait: the target put back",
      abs(p.reader_position()[1] - was[1]) < 0.5 and view.y == 0.0
      and p.owed is not None, "%.0f" % p.reader_position()[1])
view.complete()
tick(v)
check("L6 at the whole: lands where the keys left it",
      abs(view.y - was[1]) < 1.0, "y %.0f, want %.0f" % (view.y, was[1]))
p.go_back()
check("L6 Back: the place before the forward search (the top)",
      page_shown(v, view) == 1, "p. %d" % page_shown(v, view))

# ===================================================================== L7
# A zoom-in in the wait: the guard keeps the place, it lands at the new
# whole on the same page, with its line.
v, view = scene()
p = v.tab_place
forward(v, 40)
v.set_zoom(1.25)
check("L7 zoom in the wait: still owed on p. 40",
      p.owed is not None and stored_page(p) == 40 and view.y == 0.0,
      "stored p. %s" % stored_page(p))
view.complete()
tick(v)
check("L7 at the new whole: p. 40 with its line",
      page_shown(v, view) == 40 and "is on page 40" in sync_line(view),
      "p. %d, %r" % (page_shown(v, view), sync_line(view)))

# ===================================================================== L8
# Keep-owed: a partial tail of 25 fake s. Owed throughout, the store
# untouched; it lands at the whole with its line (G-1's scene).
fresh_store(50)
v, view = scene()
p = v.tab_place
p.set_viewport_y(v.layout.page_top(49))
forward(v, 40)
start = CLOCK[0]
stores = set()
while CLOCK[0] - start < 25.0:
    tick(v, 0.5)
    stores.add(store())
check("L8 a 25 s tail: owed throughout, store 50, view untouched",
      p.owed is not None and stores == {50} and view.y == 0.0
      and "is on page" not in sync_line(view), repr(stores))
view.complete()
tick(v)
tick(v)
check("L8 at the whole: p. 40, the line, store 40",
      page_shown(v, view) == 40 and "is on page 40" in sync_line(view)
      and store() == 40, "p. %d, store %s" % (page_shown(v, view), store()))

# ==================================================================== L8b
# The last exit: a view that never qualifies (a whole extent settled
# refuses, A1's shape). Owed until LAST_EXIT_S; then one write, no line,
# and recording resumes.
fresh_store(50)
v, view = scene()
p = v.tab_place
view.refused = sum(v.layout._page_heights()) + N * 260.0   # chrome > 200
view.refused_chrome = 260.0             # and its rows: that chrome's
forward(v, 40)
start = CLOCK[0]
tick(v)
while CLOCK[0] - start < V.LAST_EXIT_S - 1.0:
    tick(v, 1.0)
check("L8b before LAST_EXIT_S: still owed, store 50, view untouched",
      p.owed is not None and not p.laid and store() == 50 and view.y == 0.0,
      "laid %s, store %s" % (p.laid, store()))
writes = view.writes
for _ in range(3):
    tick(v, 1.0)
check("L8b at LAST_EXIT_S: laid, one write on the target, no line",
      p.laid and p.owed is None and view.writes == writes + 1
      and page_shown(v, view) == 40 and "is on page" not in sync_line(view)
      and not flashed(v), "writes %d, p. %d, %r" % (
          view.writes - writes, page_shown(v, view), sync_line(view)))
p.step_page(1)
tick(v)
check("L8b after: master's -- keys move the view, the store records",
      page_shown(v, view) == 41 and store() == 41,
      "p. %d, store %s" % (page_shown(v, view), store()))

# ==================================================================== L8c
# G-3: the exit (and a normal settle) find the buffer not ours when they
# run: they wait for the next tick.
for expired in (False, True):
    fresh_store(50)
    v, view = scene()
    p = v.tab_place
    forward(v, 40)
    tick(v)
    if expired:
        view.refused = sum(v.layout._page_heights()) + N * 260.0
        view.refused_chrome = 260.0     # and its rows: that chrome's
        CLOCK[0] += V.LAST_EXIT_S
    else:
        view.complete()
        # A6's shape: a bytes extent that Layout.settled would take, so only
        # the buffer question stops the landing over the bytes.
        view.bytes_h = view.whole
    v.last_stat = time.time() + 1e9
    v.poll()                                    # posts settle
    view.clobber()                              # a piece lands first
    writes = view.writes
    sublime.drain()                             # settle runs: not ours
    check("L8c %s: settle over the bytes waits (not laid, owed, no write)"
          % ("exit" if expired else "settle"),
          not p.laid and p.owed is not None and view.writes == writes
          and "is on page" not in sync_line(view),
          "laid %s, writes %d" % (p.laid, view.writes - writes))
    tick(v)                                     # the repair
    tick(v)
    tick(v)
    check("L8c %s: lands at the next qualifying tick" % (
        "exit" if expired else "settle"),
        p.laid and p.owed is None and page_shown(v, view) == 40
        and (("is on page 40" in sync_line(view)) != expired),
        "p. %d, %r" % (page_shown(v, view), sync_line(view)))

# ===================================================================== L9
# Closed in the wait: nothing written, nothing said.
fresh_store(50)
v, view = scene()
p = v.tab_place
forward(v, 40)
tick(v)
v.close()
view.complete()
writes = view.writes
p.settle()
sublime.drain()
check("L9 closed in the wait: nothing written, said or recorded",
      view.writes == writes and "is on page" not in sync_line(view)
      and not flashed(v) and store() == 50,
      "writes %d, store %s" % (view.writes - writes, store()))

# ==================================================================== L10
# Clones at a restart: the tab on p. 4, the clone on p. 9 (each its own
# pdf_pane_page), the clone laid out later. Each lands on its own page.
v, view, clone = loaded(page=4, clone_page=9)
p = v.tab_place
cp = v.place(clone)
tick(v)
view.complete()
clone.laid_chrome = None                        # the clone lays out later
clone.y = 0.0
tick(v)
tick(v)
check("L10 the tab lands on p. 4 while the clone waits",
      page_shown(v, view) == 4 and p.laid and not cp.laid
      and cp.owed is not None, "tab p. %d, clone laid %s" % (
          page_shown(v, view), cp.laid))
clone.laid_chrome = view.laid_chrome
tick(v)
tick(v)
check("L10 the clone lands on its own p. 9",
      page_shown(v, clone) == 9 and cp.laid and cp.owed is None,
      "clone p. %d" % page_shown(v, clone))

# ==================================================================== L11
# Calibrate at the settling tick (the real chrome 25, not 24): the posted
# restore and settle in one tick; lands on the target, the line once.
# Since the drawn window (2026-12-02) the chrome is read off the rows on the
# UI thread, so the tick posts the adoption -- its restore inside it, in the
# same callback -- and settled() is the whole document's: the landing
# follows at the next tick, once the Layout holds 25.
v, view = scene()
p = v.tab_place
forward(v, 40)
tick(v)
said = []
real = v._set_sync_status
v._set_sync_status = lambda text, hold=False: (said.append(text),
                                               real(text, hold))[1]
view.complete(chrome=25.0)
v.last_stat = time.time() + 1e9
v.poll()
queued = [getattr(f, "__name__", "lambda") for f in sublime._pending]
adopts = [f for f in sublime._pending
          if "_adopt_geometry" in getattr(getattr(
              getattr(f, "__wrapped__", f), "__code__", None),
              "co_names", ())]
sublime.drain()
adopted = v.layout.chrome
landed_at = page_shown(v, view)
for _ in range(2):
    tick(v)
check("L11 the settling tick queues the adoption first, then the landing",
      len(adopts) == 1 and adopted == 25.0
      and queued[0] == "<lambda>", "%r, chrome %s after it, p. %d"
      % (queued, adopted, landed_at))
check("L11 lands on p. 40 at chrome 25, the line said once",
      page_shown(v, view) == 40 and v.layout.chrome == 25.0
      and len([s for s in said if "is on page" in s]) == 1,
      "p. %d, chrome %s, %r" % (page_shown(v, view), v.layout.chrome, said))

# ==================================================================== L13
# A reload in the wait: it lands on the same content, the forward line is
# not said (its doc_gen is gone).
v, view = scene()
p = v.tab_place
forward(v, 40)
tick(v)
v.reload()
for _ in range(100):                            # the geometry thread
    sublime.drain()
    if v.disk[0] != V.declined.RELOADING:
        break
    time.sleep(0.01)
view.complete()
tick(v)
tick(v)
check("L13 a reload in the wait: lands on p. 40, no forward line",
      page_shown(v, view) == 40 and "is on page" not in sync_line(view)
      and not flashed(v), "p. %d, %r" % (page_shown(v, view),
                                         sync_line(view)))

# ==================================================================== L14
# A hand-over in the wait (D5, declared): the clone's place goes to its
# heir, its own -- not the tab's landing. A clone over unlaid rows that never
# had a place of its own leaves none (the restart spot's handoff_pair,
# RS-13): its reading is its rows' garbage (FINDING 2), so nothing is
# written and the heir keeps the keys it has (_give_keys' page).
v, view, clone = scene(clone=True)
p = v.tab_place
cp = v.place(clone)
forward(v, 40)
fresh = not cp.laid and cp.last_anchor is None
v.taken_place(clone)
left = clone.settings().get("pdf_pane_anchor")
check("L14 hand-over in the wait: a clone with no place of its own leaves "
      "none, nor the tab's landing", fresh and left is None
      and clone.settings().get("pdf_pane_page") is None
      and stored_page(p) == 40, repr(left))


def heir_lands(heir):
    """The heir's own Viewer, as finish_hand_over makes it: a new tab over
    the heir, through the real _loaded. Its y in its Layout."""
    nv = V.Viewer(heir, PDF, FakeBackend(N))
    V.VIEWERS[heir.id()] = nv
    nv._loaded(nv.generation, [Box() for _ in range(N)], "", None, False,
               None, None)
    heir.layout = nv.layout
    sublime.drain()
    place = nv.tab_place
    return nv, nv.layout.position_from_anchor(*place.last_anchor) \
        if place.last_anchor is not None else heir.y


def clone_at_rest(clone_page=12):
    """A laid tab on p. 40 and its clone read to rest mid p. `clone_page`:
    each with its own keys, the pair (the restart spot)."""
    v, view, clone = scene(laid=True, clone=True)
    view.settings().set("pdf_pane", True)
    view.settings().set("pdf_pane_path", PDF)
    v.tab_place.goto(40)
    cp = v.place(clone)
    tick(v)
    clone.y = v.layout.page_top(clone_page - 1) + 300.0
    for _ in range(3):
        tick(v)
    return v, view, clone, cp


# L14 (extended, the restart spot): on_pre_close's order -- _give_keys
# first, then taken_place. The heir's pdf_pane_page is the page _give_keys
# leaves it (here: none of its own, the original's p. 40 copied); the pair
# taken_place writes makes the heir's own point win, and its new Viewer
# lands at it. Revert: taken_place writing the point alone (the start's
# agreement rule then follows the original's page).
v, view, clone, cp = clone_at_rest()
mark = v.layout.anchor_from(cp.to_layout(clone.y))
clone.settings().erase("pdf_pane_page")
V._give_keys(clone, PDF, view.settings(), v)
given = clone.settings().get("pdf_pane_page")
v.taken_place(clone)
v.close()
nv, landed = heir_lands(clone)
y = nv.layout.position_from_anchor(*mark)
check("L14 the heir: _give_keys' p. 40, then the pair -- it lands at its "
      "own point", given == 40 and abs(landed - y) <= 1.0,
      "given %r, landed %.1f, its point %.1f" % (given, landed, y))
# And the heir's page key from before a wheel the poll had not read: the
# pair is the view's own now.
v, view, clone, cp = clone_at_rest()
clone.y += 2.0 * (v.layout.page_top(13) - v.layout.page_top(12))
mark = v.layout.anchor_from(cp.to_layout(clone.y))
V._give_keys(clone, PDF, view.settings(), v)
v.taken_place(clone)
v.close()
nv, landed = heir_lands(clone)
y = nv.layout.position_from_anchor(*mark)
check("L14 the heir wheeled two pages since its last tick: lands at its "
      "point, not its old page's top", abs(landed - y) <= 1.0,
      "landed %.1f, its point %.1f" % (landed, y))

# L14 family (the restart spot, seams S6 / correctness F11): adopt.
# (a) An orphan Viewer (its tab closed with no hook): taken_place first, so
# _give_keys finds the survivor's own page and keeps it -- it lands at its
# own rest pair.
v, view, clone, cp = clone_at_rest()
mark = v.layout.anchor_from(cp.to_layout(clone.y))
sublime._made.remove(view)              # closed with no hook: listed nowhere
adopted = V.adopt(clone, orphan=v, attach_now=False)
nv, landed = heir_lands(clone)
y = nv.layout.position_from_anchor(*mark)
check("L14 adopt with an orphan: the survivor lands at its own rest pair",
      adopted is not None and abs(landed - y) <= 1.0,
      "adopted %r, landed %.1f, its point %.1f" % (adopted, landed, y))
# (b) No orphan, a closed keyed view's keys (a kept tab): a survivor with its
# own pair lands at it (master: its page's top); one with none gets the
# closed view's page, at its top.
for own in (True, False):
    v, view, clone, cp = clone_at_rest()
    mark = v.layout.anchor_from(cp.to_layout(clone.y))
    v.close()
    sublime._made.remove(view)
    if not own:
        clone.settings().erase("pdf_pane_page")
        clone.settings().erase("pdf_pane_anchor")
    adopted = V.adopt(clone, attach_now=False)
    nv, landed = heir_lands(clone)
    want = nv.layout.position_from_anchor(*mark) if own \
        else nv.layout.page_top(39)
    check("L14 adopt from a closed keyed view: %s" % (
        "a survivor with its own pair lands at it" if own else
        "one without lands at the closed view's page top"),
        adopted is not None and abs(landed - want) <= 1.0,
        "adopted %r, landed %.1f, want %.1f" % (adopted, landed, want))

# ==================================================================== L15
# A laid place's rebuild whose restore meets a partial extent is not
# parked: master's clamp (the rig's 0 of 371; `laid` is one-way).
v, view = scene(laid=True)
p = v.tab_place
p.goto(30)
tick(v)
view.laid_chrome = None                         # a partial at the restore
writes = view.writes
v.rebuild_buffer()
check("L15 a laid place's rebuild on a partial: written (clamped), not owed",
      p.laid and p.owed is None and view.writes == writes + 1
      and view.y == view.partial - 800.0, "owed %r, y %.0f" % (p.owed, view.y))

# ==================================================================== L16
# (the build's own) A UI thread busy across ticks: the poll queues one
# settle per place, not one per tick, and that one lands it.
v, view = scene()
p = v.tab_place
forward(v, 40)
view.complete()
for _ in range(5):
    v.last_stat = time.time() + 1e9
    v.poll()                                    # no UI turn between
queued = [getattr(f, "__name__", "?") for f in sublime._pending]
sublime.drain()
check("L16 five ticks over a busy UI: one settle queued, and it lands",
      queued.count("settle") == 1 and page_shown(v, view) == 40
      and p.owed is None, repr(queued))

# ===================================================================== B1
# A poll inside set_viewport_position (the async thread in the write's
# IPC window): (i) during settle's write, (ii) during a key's write right
# after the extent arrived, before any poll saw it (B1''). Never p. 1; it
# ends on the key's page.
fresh_store(50)
v, view = scene()
p = v.tab_place
p.set_viewport_y(v.layout.page_top(49))
for _ in range(3):
    tick(v)
view.complete()
v.last_stat = time.time() + 1e9
v.poll()                                        # posts settle
seen = {}


def in_window(v=v, view=view):
    v.last_stat = time.time() + 1e9
    v.poll()
    seen.update(store=store(), setting=view.settings().get("pdf_pane_page"),
                bar=bar(view))


view.on_set = in_window
sublime.drain()
# The bar may name p. 1 as SHOWN (W-1: the whole puts y at 0), never as
# where the reader is: then it says where it is going.
check("B1 (i) a poll inside settle's write: store, pdf_pane_page, bar never 1",
      seen.get("store") == 50 and seen.get("setting") in (None, 50)
      and (not seen.get("bar", "").startswith("Page 1 ")
           or "(laying out; going to 50)" in seen["bar"]), repr(seen))
tick(v)
check("B1 (i) after the next tick: p. 50, store 50",
      page_shown(v, view) == 50 and store() == 50,
      "p. %d, store %s" % (page_shown(v, view), store()))
fresh_store(50)
v, view = scene()
p = v.tab_place
p.set_viewport_y(v.layout.page_top(49))
tick(v)
view.complete(chrome=25.0)                      # arrived; no poll saw it
seen = {}


def in_key_window(v=v):
    v.last_stat = time.time() + 1e9
    v.poll()
    seen["queued"] = [getattr(f, "__name__", "?") for f in sublime._pending]
    seen["store"] = store()


view.on_set = in_key_window
p.step_page(1)                                  # his PgDn
sublime.drain()
tick(v)
tick(v)
check("B1 (ii) a poll inside a key's write at the arrival: ends on the "
      "key's p. 51, store 51, never 1",
      page_shown(v, view) == 51 and store() == 51 and seen.get("store") != 1,
      "p. %d, store %s, %r" % (page_shown(v, view), store(), seen))

# ===================================================================== F1
# A2: the bytes' extent SHORTER than his y (main.pdf's shape): PgDn,
# scroll_by(+200), ctrl+= inside the bytes window act on his real place
# (p. 60) and stay; the store with them.
for label, act, want in (
        ("PgDn", lambda p, v: p.step_page(1), 61),
        ("scroll_by(+200)", lambda p, v: p.scroll_by(200), 60),
        ("ctrl+= (zoom 1.25)", lambda p, v: v.set_zoom(1.25), 60)):
    fresh_store(1)
    v, view = scene(laid=True)
    p = v.tab_place
    p.goto(60)
    tick(v)
    view.bytes_h = 40000.0
    view.clobber()                              # y clamped to the bytes
    act(p, v)
    tick(v)                                     # the repair
    tick(v)
    check("F1 short bytes, %s: ends p. %d, store with it" % (label, want),
          page_shown(v, view) == want and store() == want,
          "p. %d, store %s" % (page_shown(v, view), store()))

# ==================================================================== F1c
# The rig's third round: during a rebuild's bytes window master's store and
# pdf_pane_page held wrong pages for a moment (56, 77, 268 on main.pdf at
# p. 882). Here: anything that runs update_status inside the window (a
# repair's, a key's, a zoom's) records nothing; the store stays on p. 60.
for label, short in (("shorter", True), ("longer", False)):
    fresh_store(1)
    v, view = scene(laid=True)
    p = v.tab_place
    p.goto(60)
    tick(v)
    if short:
        view.bytes_h = 40000.0
    view.clobber()
    seen = set()
    for _ in range(3):
        v.sync_wanted()
        v.update_status()
        seen.add(store())
        seen.add(view.settings().get("pdf_pane_page"))
    check("F1c bytes %s than y: no transient store in the window" % label,
          seen == {60}, repr(sorted(seen, key=str)))

# ==================================================================== F1b
# The bytes LONGER than the document (fig's): y kept; the key is kept.
v, view = scene(laid=True)
p = v.tab_place
p.goto(60)
tick(v)
view.clobber()
p.step_page(1)
tick(v)
tick(v)
check("F1b long bytes, PgDn: the key kept (p. 61)",
      page_shown(v, view) == 61, "p. %d" % page_shown(v, view))

# ===================================================================== F2
# A far clone on p. 60: a key in it while the bytes are in maps through no
# rows of pages (F2's B), and a repair whose own restore reads stale rows,
# then a laid one, keeps p. 60.
v, view, clone = scene(laid=True, clone=True)
cp = v.place(clone)
cp.goto(60)
tick(v)
view.clobber()
cp.scroll_by(200)
tick(v)
tick(v)
check("F2 (T3) a key in a far clone during the bytes: stays on p. 60",
      page_shown(v, clone) == 60 and cp.last_anchor[0] + 1 == 60,
      "clone p. %d" % page_shown(v, clone))
v, view, clone = scene(laid=True, clone=True)
cp = v.place(clone)
cp.goto(60)
tick(v)
view.clobber()
stale = [True]
clone.row_tops = lambda row: row * clone.line_px if stale[0] \
    else clone.rows(row)
tick(v)                                         # repair; rows still stale
tick(v)
mid = cp.last_anchor
stale[0] = False
view.clobber()
tick(v)
tick(v)
check("F2 (T3b) a repair over stale clone rows, then a laid one: p. 60",
      page_shown(v, clone) == 60 and mid is not None and mid[0] + 1 == 60,
      "between p. %s, ends p. %d" % (mid and mid[0] + 1,
                                     page_shown(v, clone)))

# ===================================================================== N1
# RL-1: a move of ours on a laid p. 50, then a repair with no poll between:
# the move stays, the store with it. The reveal before the bytes and
# inside them; then each move of ours.


def rl1(move, label, want, inside=False):
    fresh_store(1)
    v, view = scene(laid=True)
    p = v.tab_place
    p.goto(20)
    tick(v)
    p.goto(50)
    tick(v)
    if inside:
        view.clobber()
    move(v, p)
    if not inside:
        view.clobber()
    v.ensure_buffer()                           # the late repair
    sublime.drain()
    shown = page_shown(v, view)
    tick(v)
    check("N1 %s, then a repair: p. %d, store with it" % (label, want),
          shown == want and page_shown(v, view) == want and store() == want,
          "p. %d, store %s" % (page_shown(v, view), store()))


rl1(lambda v, p: forward(v, 10), "forward reveal before the bytes",
    v.layout.anchor_from(target_of(v, 10))[0] + 1)
rl1(lambda v, p: forward(v, 10), "forward reveal inside the bytes",
    v.layout.anchor_from(target_of(v, 10))[0] + 1, inside=True)
rl1(lambda v, p: p.step_page(1), "PgDn", 51)
rl1(lambda v, p: p.go_back(), "Back", 20)
rl1(lambda v, p: p.goto(33), "go to page", 33)
rl1(lambda v, p: (p.goto(33, remember=False, keep_place=False),
                  p.put_back(p.last_position)), "outline preview + cancel", 33)


class Row(object):
    def __init__(self, page):
        self.page, self.width_pt, self.rects, self.ordinal = page, 595.0, [], 0


# (a match a third down page 15 shows p. 14 at the top; likewise 17)
rl1(lambda v, p: v.preview_hit(p, "probe", Row(14)), "Find All follow", 14)
rl1(lambda v, p: v.reveal_hit(16, None), "the find reveal", 16)

# ===================================================================== N2
# A deferred restore takes a newer move of ours: calibrate's capture, a
# reload's, _seen_rewrites'.
v, view = scene(laid=True)
p = v.tab_place
p.goto(50)
tick(v)
view.laid_chrome -= 2.0                         # the chrome moves                           # the chrome moves
v.last_stat = time.time() + 1e9
v.poll()                                        # captures p. 50, posts
p.step_page(1)
sublime.drain()
check("N2 calibrate capture, PgDn, drain: the PgDn's p. 51",
      page_shown(v, view) == 51, "p. %d" % page_shown(v, view))
v, view = scene(laid=True)
p = v.tab_place
p.goto(50)
tick(v)
v.reload()                                      # captures p. 50
p.step_page(1)
for _ in range(100):
    sublime.drain()
    if v.disk[0] != V.declined.RELOADING:
        break
    time.sleep(0.01)
check("N2 reload, PgDn, _reloaded: the PgDn's p. 51",
      page_shown(v, view) == 51, "p. %d" % page_shown(v, view))
v, view = scene(laid=True)
p = v.tab_place
p.goto(50)
tick(v)
v._shared.rewrites += 1                         # a clone rewrote it
v.last_stat = time.time() + 1e9
v.poll()                                        # captures, posts follow
p.step_page(1)
sublime.drain()
check("N2 _seen_rewrites, PgDn, _follow_rewrite: the PgDn's p. 51",
      page_shown(v, view) == 51, "p. %d" % page_shown(v, view))

# ===================================================================== F4
# A preview, calibrate's capture of it, Escape (put_back), drain: the
# Escape's place (T4).
v, view = scene(laid=True)
p = v.tab_place
p.goto(10)
tick(v)
was = p.reader_position()
p.goto(30, remember=False, keep_place=False)
view.laid_chrome -= 2.0                         # the chrome moves
v.last_stat = time.time() + 1e9
v.poll()
p.put_back(was)
sublime.drain()
check("F4 preview, calibrate capture, Escape, drain: the Escape's p. 10",
      page_shown(v, view) == 10, "p. %d" % page_shown(v, view))

# ===================================================================== F5
# A PgDn between the async anchor read and the hold (inside calibrate();
# since the drawn window, inside the adoption that takes the new chrome
# off the rows, Layout.adopt, after the hold).
v, view = scene(laid=True)
p = v.tab_place
p.goto(50)
tick(v)
view.laid_chrome -= 2.0                         # the chrome moves
real_cal = v.layout.adopt


def cal(*args, **kwargs):
    answer = real_cal(*args, **kwargs)
    p.step_page(1)
    return answer


v.layout.adopt = cal
v.last_stat = time.time() + 1e9
v.poll()
sublime.drain()
del v.layout.adopt
check("F5 PgDn between the anchor read and the hold: p. 51",
      page_shown(v, view) == 51, "p. %d" % page_shown(v, view))

# ===================================================================== F6
# A reveal lands mid-poll (between its read and its write), then a repair
# before the next tick: the reveal's page (T7).
v, view = scene(laid=True)
p = v.tab_place
p.goto(50)
tick(v)
real_ra = p.reader_anchor
fired = []


def ra():
    answer = real_ra()
    if not fired:
        fired.append(1)
        forward(v, 10)                          # the UI thread, mid-poll
    return answer


p.reader_anchor = ra
v.last_stat = time.time() + 1e9
v.poll()
del p.reader_anchor
view.clobber()
v.ensure_buffer()
sublime.drain()
want = v.layout.anchor_from(target_of(v, 10))[0] + 1
check("F6 a reveal mid-poll, then a repair: the reveal's p. %d" % want,
      page_shown(v, view) == want, "p. %d" % page_shown(v, view))

# ===================================================================== F3
# Calibrate captures p. 50, a forward search reveals p. 10, drain: the
# reveal's page, and the line true (T8; reveal_rect writes no anchor).
v, view = scene(laid=True)
p = v.tab_place
p.goto(50)
tick(v)
view.laid_chrome -= 2.0                         # the chrome moves
v.last_stat = time.time() + 1e9
v.poll()
forward(v, 10)
sublime.drain()
want = v.layout.anchor_from(target_of(v, 10))[0] + 1
check("F3 calibrate capture, forward reveal, drain: p. %d, the line true"
      % want, page_shown(v, view) == want
      and "is on page 10" in sync_line(view), "p. %d" % page_shown(v, view))

# ===================================================================== F8
# A lingering anchor (_reloaded's dropped answer), a wheel away, then
# on_reload's rebuild_buffer: the view stays where the wheel left it.
v, view = scene(laid=True)
p = v.tab_place
p.goto(50)
tick(v)
v.reload()                                      # holds p. 50
v.doc_gen += 1                                  # ... its answer dropped
for _ in range(100):
    sublime.drain()
    if v.disk[0] != V.declined.RELOADING:
        break
    time.sleep(0.01)
view.set_viewport_position((0.0, v.layout.page_top(19)), False)   # wheel
tick(v)
view.clobber()
v.rebuild_buffer()                              # on_reload
sublime.drain()
check("F8 a dropped reload's anchor, a wheel to p. 20, on_reload: p. 20",
      page_shown(v, view) == 20, "p. %d" % page_shown(v, view))

# ===================================================================== C1
# Find All's live-list preview in the wait: no leaving(); Escape puts
# back. Both sides read the place's reader_position().
from PdfPane.core import matches as M


class PreviewList(M.List):
    """A List's own preview / _tick_moved / escape, its panel faked."""

    class _Window(object):
        def run_command(self, *a, **k):
            pass

        def focus_view(self, view):
            pass

    def __init__(self, view, viewer):
        self.token = "panel:probe"
        self.inert = self.stale = False
        self.anchor = None
        self.previewed = False
        self.preview_at = None
        self.preview_view_id = None
        self.rows = [Row(39)]
        self.keep = None
        self.left = 0
        self.window = self._Window()
        self._view, self._viewer = view, viewer

    def live_viewer(self):
        return self._view, self._viewer, self._viewer.place(self._view)

    def viewer(self):
        return self._viewer

    def pdf_view(self):
        return self._view

    def _sight_ok(self):
        pass

    def _front(self, line):
        pass

    def leaving(self):
        self.left += 1
        M.List.leaving(self)


M._in_sight = lambda view: True
M._view_by_id = lambda view_id: next(
    (view for view in (LIVE_VIEW,) if view.id() == view_id), None)
v, view = scene()
LIVE_VIEW = view
p = v.tab_place
tick(v)
lst = PreviewList(view, v)
lst.preview(0)
for _ in range(3):
    tick(v)
    lst._tick_moved()
check("C1 a preview in the wait: owed, no leaving()",
      p.owed is not None and lst.left == 0 and lst.anchor is not None,
      "left %d" % lst.left)
view.complete()
tick(v)
lst._tick_moved()
check("C1 after the landing: the match a third down p. 40, no leaving()",
      page_shown(v, view) == 39 and lst.left == 0, "p. %d, left %d" % (
          page_shown(v, view), lst.left))
lst.escape()
tick(v)
check("C1 Escape: put back where he was (the top)",
      page_shown(v, view) == 1, "p. %d" % page_shown(v, view))

# ======================================================== the review's RV rows
# The review of a6d9dd5 (fwd-clamp/review/review.md): R-1, a put_back or
# set_viewport_y that is the first write on a whole reading (the rig's RG4
# order: keys pressed in the wait run just after the whole, before the
# poll's settle) left the place owed for good; R-2, a zoom or refit in the
# wait left the stored position in the old Layout, and an arrow key then
# acted from it. Rows RV1, RV2, RV2b, RV3, RV7, RV8 are the reviewer's.
# ===================================================================== RV1
# put_back at the first qualifying reading, before the poll's settle:
# `_waits()` turns `laid` True, put_back writes -- does `owed` clear?
fresh_store(5)
v, view = scene()
p = v.tab_place
tick(v)
forward(v, 40)
was = p.reader_position()
p.goto(30, remember=False, keep_place=False)        # the outline's preview
view.complete()                                     # whole, no poll yet
p.put_back(was)                                     # ... its cancel
for _ in range(5):
    tick(v)
check("RV1 put_back at the first whole reading: owed cleared, reads",
      p.owed is None and p.reads(), "owed %r" % (p.owed,))
# his wheel to p. 60
view.y = p.from_layout(v.layout.page_top(59)) + 10
for _ in range(3):
    tick(v)
check("RV1 a wheel to p. 60 after: bar and store follow",
      bar(view).startswith("Page 60 / 70  ") and store() == 60,
      "%r, store %s" % (bar(view), store()))
p.step_page(1)
check("RV1 PgDn after the wheel: p. 61",
      page_shown(v, view) == 61, "p. %d" % page_shown(v, view))

# ===================================================================== RV2
# A zoom in the wait, then an arrow key (scroll_by) in the wait: the key
# must act from the target, at the new zoom.
for zoom in (2.0, 0.5):
    fresh_store(1)
    v, view = scene()
    p = v.tab_place
    tick(v)
    forward(v, 40)
    v.set_zoom(zoom)
    tick(v)
    p.scroll_by(40)
    tick(v)
    check("RV2 zoom %.1f then scroll_by(40) in the wait: still p. 40" % zoom,
          stored_page(p) == 40, "stored p. %s" % stored_page(p))
    view.complete()
    tick(v)
    tick(v)
    check("RV2 zoom %.1f: lands on p. 40, store 40" % zoom,
          page_shown(v, view) == 40 and store() == 40,
          "p. %d, store %s" % (page_shown(v, view), store()))

# ===================================================================== RV3
# A refit in the wait -- the group narrowed to 500 px, so refit() lays
# the pages out at its target_width() (472 px, not the scene's 900) --
# then scroll_by: the key acts from the target in the new Layout (R-2).
fresh_store(1)
v, view = scene()
p = v.tab_place
tick(v)
forward(v, 40)
view.viewport_extent = lambda: (500.0, 800.0)      # the narrower group
v.refit()
narrowed = v.width
tick(v)
p.scroll_by(40)
view.complete()
tick(v)
tick(v)
check("RV3 refit to a 500 px group in the wait, then scroll_by(40): "
      "lands on p. 40", narrowed == v.target_width() < 900
      and page_shown(v, view) == 40,
      "width %s, p. %d" % (narrowed, page_shown(v, view)))

# ===================================================================== RV7
# A Find All preview + Escape across the first whole reading (the List's
# own put_back path): owed must not survive.
fresh_store(5)
v, view = scene()
p = v.tab_place
tick(v)
p.goto(20)
pre = p.reader_position()
p._scroll_to((0.0, p.from_layout(v.layout.page_top(44))))   # a preview
view.complete()
p.put_back(pre)                                           # Escape
tick(v); tick(v)
check("RV7 preview, whole, Escape before the poll: on p. 20, reads",
      page_shown(v, view) == 20 and p.reads(),
      "p. %d owed %r bar %r" % (page_shown(v, view), p.owed, bar(view)))


# ===================================================================== RV8
# The stuck state (RV1) across a read-back: does the repair put him back?
fresh_store(5)
v, view = scene()
p = v.tab_place
tick(v)
forward(v, 40)
was = p.reader_position()
p.goto(30, remember=False, keep_place=False)
view.complete()
p.put_back(was)
for _ in range(3):
    tick(v)
view.y = p.from_layout(v.layout.page_top(59)) + 10      # his wheel: p. 60
for _ in range(3):
    tick(v)
view.bytes_h = 30000.0
view.clobber()
for _ in range(6):
    tick(v)
check("RV8 stuck place across a read-back: back on p. 60",
      page_shown(v, view) == 60, "p. %d" % page_shown(v, view))

# ===================================================================== RV2b
# The rig's RG4 order: keys pressed in the wait run just AFTER the whole,
# before the poll's settle. A zoom, then an arrow key, both queued.
for zoom in (1.25, 2.0):
    fresh_store(1)
    v, view = scene()
    p = v.tab_place
    tick(v)
    forward(v, 40)
    view.complete()                     # the whole; no poll yet
    v.set_zoom(zoom)                    # the queued ctrl+=
    p.scroll_by(40)                     # the queued down arrow
    tick(v)
    tick(v)
    check("RV2b zoom %.2f + arrow queued across the whole: on p. 40, store 40"
          % zoom, page_shown(v, view) == 40 and store() == 40,
          "p. %d, store %s" % (page_shown(v, view), store()))

# ==================================================================== L-F
# Batch1 item 4 (F-1) while a narrower clone's landing is owed: the fit's
# x is kept with the owed place (the owed branch of restore_anchor) and
# the landing writes it through fit_x (settle), so it lands centred. Each
# fit_x alone is caught by its own row: L-F3 the owed branch, L-F2 settle.
import PdfPane.core.pdfpane as P

CLONE_W = 463.0
def _room(width):
    """The fit page's width in a view `width` wide at the fakes' em 8.25 and
    the default margin (fit_box; inline pages: less the host's reserve)."""
    left, right, side = V.fit_box(width, 8.25, 28)
    return right - left - 2 * side


FIT = _room(CLONE_W) / _room(900.0)         # F-3's width fit, tab 900


def narrowed(view, width=CLONE_W):
    """The clone in a narrower group: its viewport, nothing reflows (the
    poll refits on the tab's width only, X-CLONE-RESIZE)."""
    view.viewport_extent = lambda: (width, 800.0)


def centred_x(v, view):
    """F-1's x in `view`: the page centred, within SIDE_SLACK."""
    width = v.layout.page_size(0)[0]
    vw = view.viewport_extent()[0]
    left = v.paper_left()
    extra = view.em_width() + 5         # inline: the layout past the paper
    return max(0.0, min(left - (vw - width) / 2.0,
                        left + width + extra - vw + V.SIDE_SLACK))


def clone_waits(v, view, clone):
    """L10's road: the tab laid on its page, the clone's landing owed."""
    tick(v)
    view.complete()
    clone.laid_chrome = None
    clone.y = 0.0
    tick(v)
    tick(v)


v, view, clone = loaded(page=4, clone_page=9)
narrowed(clone)
cp = v.place(clone)
clone_waits(v, view, clone)
owed_at_fit = cp.owed is not None and v.tab_place.laid
# The command's own fit (F-3), set as its run() does: the probe's view is
# in no window for the command's viewer() to resolve.
v.set_zoom(P.PdfPaneZoomCommand(clone)._fit(v, "width"))
sublime.drain()
want = centred_x(v, clone)
check("L-F3 a fit while the clone's landing is owed: the stored x centred",
      owed_at_fit and abs(v.zoom - FIT) < 1e-9 and cp.owed is not None
      and abs(cp.last_position[0] - want) < 0.5 and clone.x == 0.0,
      "zoom %.4f, stored x %.1f, want %.1f, view x %.1f"
      % (v.zoom, cp.last_position[0], want, clone.x))
clone.laid_chrome = view.laid_chrome
tick(v)
tick(v)
check("L-F1 ... then laid: it lands centred on its own p. 9",
      cp.owed is None and abs(clone.x - want) < 0.5
      and page_shown(v, clone) == 9 and view.x == 0.0,
      "x %.1f, want %.1f, p. %d, tab x %.1f"
      % (clone.x, want, page_shown(v, clone), view.x))

# L-F2: owed by a PgDn in the wait, no reflow: a restart at the fitted zoom
# with the clone still as wide as the tab (x 0 is its F-1 x), the clone
# then narrowed (no reflow), PgDn in it: the landing centres it.
v, view, clone = loaded(page=4, clone_page=9, zoom=FIT)
cp = v.place(clone)
clone_waits(v, view, clone)
narrowed(clone)
tick(v)
moves = cp.destinations
cp.step_page(1)
# Parked: owed, counted, its x the stored 0. (Its y is the clone's unlaid
# rows' -- _note keeps the older anchor there, F2's B -- not this row's.)
parked = cp.owed is not None and cp.destinations == moves + 1 \
    and cp.last_position[0] == 0.0
clone.laid_chrome = view.laid_chrome
tick(v)
tick(v)
want = centred_x(v, clone)
check("L-F2 owed by a PgDn in the wait (stored x 0, no reflow): it lands "
      "centred", parked and cp.owed is None and cp.laid
      and abs(clone.x - want) < 0.5 and view.x == 0.0,
      "parked %s, x %.1f, want %.1f, tab x %.1f"
      % (parked, clone.x, want, view.x))

# L-F4: a restart with a fitted narrower clone on p. 1, or with no stored
# page (set_viewport_y never places it; Place.place_x does), laid out late
# as a real open is: the x is parked, the view not touched, and the landing
# writes it centred (review4 F-1: it was written into the unlaid view).
for arm, clone_page in (("p. 1", 1), ("no stored page", None)):
    v, view, clone = loaded(page=4, clone_page=clone_page, zoom=FIT,
                            clone_width=CLONE_W)
    cp = v.place(clone)
    want = centred_x(v, clone)
    parked = (not cp.laid and cp.owed is not None and clone.x == 0.0
              and cp.last_position is not None
              and abs(cp.last_position[0] - want) < 0.5)
    seen = (cp.laid, cp.owed, clone.x, cp.last_position)
    tick(v)
    view.complete()
    tick(v)
    tick(v)
    check("L-F4 a restart with a fitted clone, %s, laid out late: its x "
          "parked, then it lands centred on p. 1" % arm,
          parked and cp.laid and cp.owed is None
          and abs(clone.x - want) < 0.5 and page_shown(v, clone) == 1
          and view.x == 0.0,
          "at the load (laid, owed, x, stored) %r; x %.1f, want %.1f, p. %d"
          % (seen, clone.x, want, page_shown(v, clone)))

# ===================================================================== fo8
# The fold's font tick (BS-4): his own size in PdfPane Pages.sublime-settings,
# changed with PDFs open, lays every view of the syntax out again, and the
# poll notices by the line's height. The tab and a clone read page 300 at
# 0.4 at line 4 / chrome 22; the line goes to 18 and the layout to chrome 36.
# Sublime may keep the viewport's pixel y (i) or its top line (ii) -- which,
# is unmeasured -- and both views end on page 300 at 0.4 either way.
#
# The view lays out at the probe's own chrome (`laid_chrome`), its rows too:
# never the Viewer's Layout, which only calibrate moves (attack-f3c's lesson:
# a fake that reads the product's own numbers agrees with it by
# construction). Reverts: the font tick removed (today's mixed reads) --
# variant (ii) lands pages off; `_regeometry_since` never cleared -- a later
# scroll is not recorded.

class FView(LView):
    """A view whose rows follow its own laid chrome (fo8). `stale_line`, when
    set, is what the next line_height() answers, once: a re-layout that
    lands inside a poll tick, after its first read of the height."""

    stale_line = None

    def line_height(self):
        if self.stale_line is not None:
            line, self.stale_line = self.stale_line, None
            return line
        return self.line_px

    def clone(self):
        clone = FView(self.store)
        clone.layout = self.layout
        clone.partial = self.partial
        clone.line_px = self.line_px
        return clone

    def rows(self, row):
        if self.refused is not None and self.refused_chrome is not None \
                and self.layout is not None and not self.bytes_in():
            # A whole layout at a chrome Layout.settled refuses: its rows
            # are the pages' at that chrome (LView.rows's own rule).
            return LView.rows(self, row)
        if self.bytes_in() or self.whole is None or self.layout is None:
            return row * self.line_px
        heights = self.layout._page_heights()
        row = min(row, len(heights) - 1)
        top = sum(heights[:row]) + row * self.laid_chrome
        if self.refused is not None:
            # Laid out in part (a re-layout half way): the pages' rows as
            # far as the extent reaches, the rows past it at its end -- an
            # extent that ends at its last row, as a real layout's does.
            return min(top, self.refused)
        return top


FONT_N = 338
FONT_PAGE, FONT_FRACTION = 299, 0.4            # page 300 at 0.4, 0-based


def font_scene():
    """The tab and a clone on page 300 at 0.4, laid out at line 4 / chrome
    22, each place's reading taken."""
    sublime._pending[:] = []
    del sublime._delayed[:]
    view = FView()
    view.line_px = 4.0
    v = V.Viewer(view, PDF, FakeBackend(FONT_N))
    V.VIEWERS[view.id()] = v
    v.layout = Layout([Box() for _ in range(FONT_N)], chrome=24.0)
    # The fit width (inline pages: the viewport less the host line's
    # reserve and a side each way), as _loaded sets it.
    v.width = V.fit_room(view)
    v.layout.set_width(v.width)
    view.layout = v.layout
    v.write_buffer()
    v.last_stat = time.time() + 1e9
    clone = view.clone()
    clone.row_tops = clone.rows
    cp = v.place(clone)
    view.complete(chrome=22.0)
    tick(v)
    tick(v)
    for each in (view, clone):
        each.y = font_y(each, FONT_PAGE, FONT_FRACTION)
    tick(v)
    tick(v)
    return v, view, clone, cp


def span_of(view, page):
    return view.layout._page_heights()[page] + view.laid_chrome


def font_y(view, page, fraction):
    """The y of (page, fraction) in `view` as it is laid out now."""
    return view.rows(page) + fraction * span_of(view, page)


def font_anchor(view):
    """(page, fraction) at `view`'s y, by its own layout."""
    page = 0
    while page + 1 < FONT_N and view.rows(page + 1) <= view.y:
        page += 1
    return page, (view.y - view.rows(page)) / span_of(view, page)


def on_page_300(view):
    page, fraction = font_anchor(view)
    return page == FONT_PAGE and abs(fraction - FONT_FRACTION) < 0.005


def font_change(views, keep, laid=36.0):
    """The line to 18, the layout to `laid`; each view's y by `keep`: "px"
    (unchanged) or "line" (the same line's new top, the same px into it)."""
    for each in views:
        page = font_anchor(each)[0]
        into = each.y - each.rows(page)
        each.line_px = 18.0
        each.laid_chrome = laid
        if keep == "line":
            each.y = each.rows(page) + into


for keep in ("px", "line"):
    v, view, clone, cp = font_scene()
    tp = v.tab_place
    ready = (v.layout.chrome == 22.0 and on_page_300(view)
             and on_page_300(clone) and tp.last_anchor is not None
             and tp.last_anchor[0] == FONT_PAGE
             and cp.last_anchor is not None
             and cp.last_anchor[0] == FONT_PAGE)
    font_change((view, clone), keep)
    tick(v)
    tick(v)
    check("fo8 (%s) the font tick: calibrate takes 36, the tab and the clone "
          "back on page 300 at 0.4" % keep, ready and v.layout.chrome == 36.0
          and on_page_300(view) and on_page_300(clone)
          and v._regeometry_since is None,
          "ready %s, chrome %.1f, tab %r, clone %r, window %r"
          % (ready, v.layout.chrome, font_anchor(view), font_anchor(clone),
             v._regeometry_since))
    view.y += 3000.0                            # his wheel, after the window
    tick(v)
    want = v.layout.anchor_from(view.y)
    check("fo8 (%s) and a later scroll is recorded again (the readings "
          "resumed)" % keep, tp.last_anchor is not None
          and tp.last_anchor[0] == want[0]
          and abs(tp.last_anchor[1] - want[1]) < 1e-6,
          "stored %r, the view's %r" % (tp.last_anchor, want))

# The race (the fold review's C3-1): the re-layout lands inside one tick,
# after the poll read the height (still 4) and before it read the extent
# (the new one). The second read of the height makes that tick the font
# tick: both views back on page 300 at 0.4, the window closed in it, the
# held anchors consumed. Revert: no second read -- the tick's readings and
# calibrate's anchors mixed (the review's race_note: the clone on p. 297 with
# the px kept, the tab on p. 303 with the line), and the window open 10 s.
for keep in ("px", "line"):
    v, view, clone, cp = font_scene()
    tp = v.tab_place
    before = (tp.last_anchor, tp.last_position, cp.last_anchor,
              cp.last_position)
    font_change((view, clone), keep)
    view.stale_line = 4.0
    # The race tick's poll alone, before its restore runs (which writes the
    # places again): the readings this tick took, mixed, are put back to
    # the previous tick's (_font_tick; the review's R2-2). Revert: the
    # put-back dropped -- the clone's stored place off with the px kept,
    # the tab's with the line.
    CLOCK[0] += 0.12
    v.last_stat = time.time() + 1e9
    v.poll()
    after = (tp.last_anchor, tp.last_position, cp.last_anchor,
             cp.last_position)
    check("fo8 (%s) the race tick puts its mixed readings back: each "
          "place's stored anchor and position the previous tick's" % keep,
          before[0] is not None and before[2] is not None and after == before,
          "before %r, after %r" % (before, after))
    sublime.drain()
    closed = v._regeometry_since is None
    tick(v)
    check("fo8 (%s) a re-layout inside one tick: both views back on page "
          "300 at 0.4, the window closed in that tick" % keep,
          v.layout.chrome == 36.0 and on_page_300(view) and on_page_300(clone)
          and closed and tp.anchor is None and cp.anchor is None,
          "chrome %.1f, tab %r, clone %r, closed %s, held %r / %r"
          % (v.layout.chrome, font_anchor(view), font_anchor(clone), closed,
             tp.anchor, cp.anchor))

# A move of ours inside the window wins at the restore: the layout is half
# way through its re-layout for a tick (an extent no Layout takes), a goto
# of ours lands meanwhile, then the layout settles at 36.
v, view, clone, cp = font_scene()
for each in (view, clone):
    each.refused = 1000.0                       # laid out in part
font_change((view, clone), "px")
tick(v)
opened = v._regeometry_since is not None and v.layout.chrome == 22.0
v.tab_place.goto(100, remember=False)
sublime.drain()
for each in (view, clone):
    each.refused = None
tick(v)
tick(v)
check("fo8 a move of ours inside the window wins: the tab on page 100, the "
      "clone back on page 300", opened and page_shown(v, view) == 100
      and on_page_300(clone) and v._regeometry_since is None,
      "window opened %s, tab p. %d, clone %r"
      % (opened, page_shown(v, view), font_anchor(clone)))

# And a layout that never settles closes the window REGEOMETRY_S after the
# font tick: the readings resume, whatever the layout. Never settles: a
# whole layout at a chrome Layout.settled refuses (260), its rows the
# pages' at that chrome and its extent their bottom -- Sublime lays the
# phantoms out at once after the font change (sublime-phantom-facts).
v, view, clone, cp = font_scene()
for each in (view, clone):
    each.refused_chrome = 260.0
    each.refused = sum(v.layout._page_heights()) + FONT_N * 260.0
font_change((view, clone), "px")
tick(v)
held = v._regeometry_since is not None
for _ in range(int(V.REGEOMETRY_S / 0.12) + 2):
    tick(v)
closed = v._regeometry_since is None
view.y = 5000.0
tick(v)
check("fo8 a layout that never settles: the window closes after "
      "REGEOMETRY_S, the readings resume", held and closed
      and v.tab_place.last_anchor is not None
      and v.tab_place.last_anchor[0] == v.layout.anchor_from(5000.0)[0],
      "opened %s, closed %s, stored %r" % (held, closed,
                                          v.tab_place.last_anchor))

# ===================================================================== SW
# Scroll sideways to it (his answer to RQ6b, 2026-12-08): a forward search
# onto a page wider than the view brings the band into sight across, the
# least move as Sublime's show() makes it, a band wider than the view at its
# start; y is the upper third as before; fit width never moves sideways.
# The rig's fixture: two columns of 226 pt (h 72 and 311) on a 595 pt page,
# at zoom 2.0 (relative: twice the fit width). Reverts in PLAN.md.
LEFT_COL, RIGHT_COL, FULL = (72.0, 226.0), (311.0, 226.0), (72.0, 451.0)


def column_record(page, column):
    h, w = column
    return synctex.ViewRecord(page, h, 300.0, h, 300.0, w, 10.0)


def forward_to(v, page, column):
    v._forward_done("/x/main.tex", 12, [column_record(page, column)], None,
                    None, False, 0)


def band_of(v, page, column):
    """The band across, in layout px: the record's box scaled, from the
    paper's left (the rig's 'band x')."""
    i = page - 1
    rect = synctex.record_box(column_record(page, column), v.layout.boxes[i])
    scale = float(v.layout.page_size(i)[0]) / v.layout.boxes[i].w_pt
    return v.paper_left() + rect[0] * scale, v.paper_left() + rect[2] * scale


def in_sight(view, band):
    return view.x <= band[0] + 0.5 and band[1] <= view.x + \
        view.viewport_extent()[0] + 0.5


def zoomed(zoom=2.0):
    fresh_store(1)
    v, view = scene(laid=True)
    v.set_zoom(zoom)
    sublime.drain()
    tick(v)
    return v, view


def far_right(v, view):
    """The reader at the far right, where the across clamp stops him on
    PdfPane's own paper (LView's extent is 900 px across, so scroll_by
    itself would stop at SIDE_SLACK)."""
    view.x = v.paper_left() + v.width + V.SIDE_SLACK \
        - view.viewport_extent()[0]
    return view.x


v, view = zoomed()
vw = view.viewport_extent()[0]
band = band_of(v, 40, RIGHT_COL)
wide = v.width > vw and band[1] > vw            # the scene is the rig's
view.x = 0.0
forward_to(v, 40, RIGHT_COL)
check("SW1 zoom 2, a right-column line, the reader at x 0: the band in "
      "sight, the least move (its end at the view's right edge)",
      wide and in_sight(view, band) and abs(view.x - (band[1] - vw)) < 0.5,
      "width %d, band %.0f-%.0f, x %.1f" % (v.width, band[0], band[1],
                                            view.x))
check("SW1 the y is the upper third, as before",
      abs(view.y - target_of(v, 40)) < 1.0,
      "y %.0f, want %.0f" % (view.y, target_of(v, 40)))

v, view = zoomed()
right = far_right(v, view)
band = band_of(v, 40, LEFT_COL)
gone = band[0] < right                 # its start out of sight (the rig's Z2)
forward_to(v, 40, LEFT_COL)
check("SW2 zoom 2, the reader scrolled right, a left-column line: the band "
      "in sight, its start at the view's left edge",
      gone and in_sight(view, band) and abs(view.x - band[0]) < 0.5,
      "from x %.0f, band %.0f-%.0f, x %.1f" % (right, band[0], band[1],
                                               view.x))

v, view = zoomed()
band = band_of(v, 40, RIGHT_COL)
here = band[1] - view.viewport_extent()[0] + 20.0   # in sight, with room
view.x = here
forward_to(v, 40, RIGHT_COL)
check("SW3 the band already in sight: x unchanged",
      view.x == here and in_sight(view, band), "x %.1f, was %.1f"
      % (view.x, here))

v, view = zoomed(3.0)
band = band_of(v, 40, FULL)
view.x = 0.0
forward_to(v, 40, FULL)
check("SW4 zoom 3, a line wider than the view, the reader at x 0: its "
      "start at the view's left edge",
      band[1] - band[0] > view.viewport_extent()[0]
      and abs(view.x - band[0]) < 0.5,
      "band %.0f-%.0f, x %.1f" % (band[0], band[1], view.x))

# A box synctex runs past the page's right edge: the band is drawn cropped
# to the page (overlay.clamp_bands), and the landing shows that band -- its
# end at the paper's end, inside the across clamp -- not the box's start.
v, view = zoomed()
vw = view.viewport_extent()[0]
paper_end = v.paper_left() + v.width
view.x = 0.0
forward_to(v, 40, (311.0, 400.0))               # 311 + 400 > 595 pt
check("SW4b a box past the page's edge: the drawn band's end at the view's "
      "right edge, inside the across clamp",
      abs(view.x - (paper_end - vw)) < 0.5
      and view.x <= paper_end + V.SIDE_SLACK - vw,
      "x %.1f, want %.1f" % (view.x, paper_end - vw))

# A box synctex starts left of the page (negative h): the band is drawn from
# the paper's left edge, and the landing starts there, not before it.
v, view = zoomed()
view.x = 300.0
forward_to(v, 40, (-40.0, 200.0))
check("SW4c a box starting left of the page: x at the paper's left",
      abs(view.x - v.paper_left()) < 0.5,
      "x %.1f, paper_left %.1f" % (view.x, v.paper_left()))

# In the wait: the sideways x is parked with the landing and taken at the
# whole (settle's fit_x keeps a wide page's x).
fresh_store(1)
v, view, _none = loaded(zoom=2.0)
tick(v)
band = band_of(v, 40, RIGHT_COL)
forward_to(v, 40, RIGHT_COL)
parked = view.y == 0.0 and view.x == 0.0 and v.tab_place.owed is not None
view.complete()
tick(v)
vw = view.viewport_extent()[0]
check("SW5 zoom 2, laid out late, a right-column line: the sideways x "
      "parked, then it lands with the y",
      parked and v.width > vw and abs(view.x - (band[1] - vw)) < 0.5
      and abs(view.y - target_of(v, 40)) < 1.0,
      "parked %s, x %.1f, band %.0f-%.0f, y %.0f"
      % (parked, view.x, band[0], band[1], view.y))

# Fit width: no sideways scroll, whatever the column and wherever x sits in
# Sublime's SIDE_SLACK; and the rule is not even asked (it never has a
# move to make there, so only a spy tells the guard is in place).
asked = []
real_shown = V.shown_across


def spy(*args):
    asked.append(args)
    return real_shown(*args)


V.shown_across = spy
try:
    seen = []
    for x in (0.0, V.SIDE_SLACK):
        for column in (LEFT_COL, RIGHT_COL, FULL):
            fresh_store(1)
            v, view = scene(laid=True)
            view.x = x
            forward_to(v, 40, column)
            seen.append((x, view.x, abs(view.y - target_of(v, 40)) < 1.0))
finally:
    V.shown_across = real_shown
check("SW6 fit width: x unchanged for each column, at x 0 and 17, y the "
      "upper third", all(was == now and y_ok for was, now, y_ok in seen)
      and v.width <= view.viewport_extent()[0], repr(seen))
check("SW6 fit width: the sideways rule not asked", not asked, repr(asked))


# The landing's x is the band's until something moves the view (round 2 of
# the review: RV1-RV4, RV7). The resize is the join's: the pane narrows and
# the poll refits; `resized` runs it as the poll does.
def resized(v, view, width):
    view.viewport_extent = lambda: (width, 800.0)
    for _ in range(4):
        tick(v, 0.4)


def holds_timers(limit=50):
    """The held reveal's 60 ms timers, one by one."""
    for _ in range(limit):
        if not sublime._delayed:
            break
        t = min(sublime._delayed)
        sublime._delayed.remove(t)
        t[2]()
        sublime.drain()


def in_sight_down(view, v, page):
    """The band's top inside the view's height (y is the anchor's)."""
    y = target_of(v, page) + 800.0 / 3.0
    return view.y <= y <= view.y + view.viewport_extent()[1]


# SW7 (RV1): the held reveal on a wide page -- the first y write clamped
# (Sublime knows a shorter document), then the extent grows: the retry
# writes the landing's x again, and the band stays the landing's.
v, view = zoomed()
vw = view.viewport_extent()[0]
band = band_of(v, 40, RIGHT_COL)
view.x = 0.0
real_extent = view.layout_extent
view.layout_extent = lambda: (900.0, 5000.0)    # y pinned near the top
sublime._delayed[:] = []
forward_to(v, 40, RIGHT_COL)
first = (view.x, view.y)
view.y = 0.0
view.layout_extent = real_extent
holds_timers()
check("SW7 the held reveal on a wide page: the retry writes the band's x, "
      "y the upper third", abs(view.x - (band[1] - vw)) < 0.5
      and abs(view.y - target_of(v, 40)) < 1.0
      and v.tab_place.kept_landing() is not None,
      "first %r, now x %.1f y %.0f, want x %.1f, band %r"
      % (first, view.x, view.y, band[1] - vw, v.tab_place.landed))

# SW8 (RV2, RV2b): a refit in the wait, 900 -> 600 and 900 -> 450 before the
# layout lands: the band in sight across at the width it lands at, inside
# the across clamp; y the anchor's (as every parked place's), the band in
# the view's height.
for width in (600.0, 450.0):
    fresh_store(1)
    v, view, _none = loaded(zoom=2.0)
    tick(v)
    forward_to(v, 40, RIGHT_COL)
    resized(v, view, width)
    view.complete()
    for _ in range(4):
        tick(v, 0.4)
    band = band_of(v, 40, RIGHT_COL)
    clamp = v.paper_left() + v.width + V.SIDE_SLACK - width
    check("SW8 a refit in the wait (900 -> %d): the band in sight across, "
          "inside the across clamp" % width,
          in_sight(view, band) and view.x <= clamp
          and in_sight_down(view, v, 40) and flashed(v),
          "width %d, band %.0f-%.0f, x %.1f..%.1f, clamp %.1f, y %.0f"
          % (v.width, band[0], band[1], view.x, view.x + width, clamp,
             view.y))

# SW8c: landed late, then the join's refit to 500: the settle's write is
# the band's, so the refit puts it back in sight across.
fresh_store(1)
v, view, _none = loaded(zoom=2.0)
tick(v)
forward_to(v, 40, RIGHT_COL)
view.complete()
tick(v)
settled_x = view.x
resized(v, view, 500.0)
band = band_of(v, 40, RIGHT_COL)
check("SW8c landed late, then the join's refit to 500: the band in sight "
      "across", in_sight(view, band), "x %.1f -> %.1f..%.1f, band %.0f-%.0f"
      % (settled_x, view.x, view.x + 500.0, band[0], band[1]))

# SW9 (RV3, RV4): laid, the landing at 900, then the join narrows the pane to
# 500 and the poll refits: the band put back in sight across, from x 0 and
# from x 700, for each column (RV4, the extent still 900 at the reveal, is
# the same road).
for column, name in ((RIGHT_COL, "right"), (LEFT_COL, "left")):
    for start in (0.0, 700.0):
        v, view = zoomed()
        view.x = start
        forward_to(v, 40, column)
        landed_x = view.x
        resized(v, view, 500.0)
        band = band_of(v, 40, column)
        check("SW9 landed at 900, the join's refit to 500 (%s column, from "
              "x %d): the band in sight across" % (name, start),
              in_sight(view, band),
              "x %.1f -> %.1f..%.1f, band %.0f-%.0f, width %d"
              % (landed_x, view.x, view.x + 500.0, band[0], band[1],
                 v.width))

# SW9b: two refits in a row (900 -> 700 -> 500): each restore's write is
# the band's, so the second puts it back too.
v, view = zoomed()
view.x = 0.0
forward_to(v, 40, RIGHT_COL)
resized(v, view, 700.0)
resized(v, view, 500.0)
band = band_of(v, 40, RIGHT_COL)
check("SW9b two refits after the landing (700, then 500): the band in sight "
      "across", in_sight(view, band), "x %.1f..%.1f, band %.0f-%.0f"
      % (view.x, view.x + 500.0, band[0], band[1]))

# SW10 (RV7): the extent already 500 at the reveal, the layout still 900's,
# then the refit.
for column, name in ((RIGHT_COL, "right"), (LEFT_COL, "left")):
    for start in (0.0, 700.0):
        v, view = zoomed()
        view.x = start
        view.viewport_extent = lambda: (500.0, 800.0)
        forward_to(v, 40, column)
        landed_x = view.x
        for _ in range(4):
            tick(v, 0.4)
        band = band_of(v, 40, column)
        check("SW10 the extent 500 at the reveal, the refit after (%s "
              "column, from x %d): the band in sight across" % (name, start),
              in_sight(view, band),
              "x %.1f -> %.1f..%.1f, band %.0f-%.0f, width %d"
              % (landed_x, view.x, view.x + 500.0, band[0], band[1],
                 v.width))


# SW11, guards: a reader who moved after the landing is never moved by the
# band -- a wheel across, a wheel down, a key of ours (scroll_by), his zoom.
# Each against the same road with no band at all: the same x.
def after_landing(move, band_kept=True):
    v, view = zoomed()
    view.x = 0.0
    forward_to(v, 40, RIGHT_COL)
    tick(v)
    if not band_kept:
        v.tab_place.landed = None
    move(v, view)
    tick(v)
    resized(v, view, 500.0)
    return view.x, view.y


def wheel_across(v, view):
    view.x = 100.0


def wheel_down(v, view):
    view.y += 300.0


def key_down(v, view):
    v.tab_place.scroll_by(40.0)


def zoom_in(v, view):
    v.set_zoom(2.5)
    sublime.drain()


for move, name in ((wheel_across, "a wheel across"),
                   (wheel_down, "a wheel down"),
                   (key_down, "a key down (scroll_by)"),
                   (zoom_in, "his zoom")):
    got = after_landing(move)
    control = after_landing(move, band_kept=False)
    check("SW11 %s after the landing, then the refit: the band not put back "
          "(x as with no band)" % name, abs(got[0] - control[0]) < 0.5
          and abs(got[1] - control[1]) < 0.5, "x %.1f, without a band %.1f"
          % (got[0], control[0]))

# And the band does matter there: the same refit with nothing moved puts it
# back where the no-band road would not (the guards' control).
got = after_landing(lambda v, view: None)
control = after_landing(lambda v, view: None, band_kept=False)
check("SW11 control: nothing moved, the band's x differs from the no-band "
      "road's", abs(got[0] - control[0]) > 20.0,
      "x %.1f, without a band %.1f" % (got[0], control[0]))


# SW12, a guard in the wait: a key of his after the parked landing (left,
# scroll_by across) is a destination of ours -- the settle lands his x, not
# the band's. Against the same road with no band.
def key_in_wait(band_kept=True):
    fresh_store(1)
    v, view, _none = loaded(zoom=2.0)
    tick(v)
    forward_to(v, 40, RIGHT_COL)
    if not band_kept:
        v.tab_place.landed = None
    v.tab_place.scroll_by(-400.0, across=True)
    view.complete()
    tick(v)
    return view.x


got, control = key_in_wait(), key_in_wait(band_kept=False)
check("SW12 a key across in the wait after the landing: the settle lands his "
      "x (as with no band)", abs(got - control) < 0.5,
      "x %.1f, without a band %.1f" % (got, control))

print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)

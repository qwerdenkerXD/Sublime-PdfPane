"""The drawn window: only the pages near sight carry a phantom (layout design
2026-12-02, section 5; docs/PLAN.md "The drawn window (prototype)").

Rows W1-W8, over a view laid out by its PHANTOMS (phantom_layout.py, CM-11):
its extent and its rows are what the phantoms pushed declare, never the
Layout's own numbers -- so a spacer of the wrong height, a page left without
its phantom, or a window that misses the screen moves the fake, and a row
can see it. Two pins hold the fake itself (P1, P2): on master it agrees with
laid_out.py on every row, and with one page's phantom gone it does not.

Every row runs on master f1ea7cc too (its reds are the "before"): what a
build without the window lacks is read with getattr, never assumed.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 window_probe.py
"""
import bisect
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import laid_out
from buffer_view import API
from phantom_layout import PhantomView
import PdfPane.core.viewer as V
import PdfPane.core.overlay as overlay
from PdfPane.core import pdfpane

FAIL = []


def check(label, ok, detail=""):
    print("%-70s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


CLOCK = [1000.0]


class _Time(object):
    """time, with time() on the probe's clock (the poll's `now`)."""

    def __getattr__(self, name):
        return getattr(time, name)

    def time(self):
        return CLOCK[0]


V.time = _Time()


class Box:
    def __init__(self, h_pt=842.0):
        self.w_pt, self.h_pt = 595.0, h_pt
        self.rot, self.ox_pt, self.oy_pt = 0, 0.0, 0.0


class FakeBackend:
    name = "mupdf"
    supports_invert = supports_tint = supports_outline = True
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


class WView(PhantomView):
    """A PhantomView with a press's window point (window_to_layout: the
    viewport's offset), `tail_px` after the last line -- Sublime's one extra
    pixel at the document's end (rig RI-3, F2), 0 unless a row sets it --
    and Sublime's viewport rule as the rig measured it (F4, F6,
    2026-12-02): a view whose top line is a PAGE's line is anchored on that
    line and the px into it, lazily -- a change of the phantoms keeps that
    line and that offset, read at the next look at the viewport -- while a
    view whose top is a spacer's line or a bare line keeps its pixel y (F6:
    a spacer turned into its pages under it). A write of the viewport ends
    the anchor."""

    tail_px = 0.0

    def __init__(self, buffer=None):
        PhantomView.__init__(self, buffer)
        self._anchored = None           # (line, px into it), lazily

    def clone(self):
        clone = WView(self.store)
        clone.line_px = self.line_px
        clone.tail_px = self.tail_px
        return clone

    def _seen(self):
        # Before the change: every view of the buffer keeps its top line.
        for view in self.store._views:
            if isinstance(view, WView) and view._anchored is None:
                tops = view._tops()
                line = max(0, min(len(tops) - 2,
                                  bisect.bisect_right(tops, view.y) - 1))
                # "pixel": decided until the next look, as an anchor is.
                view._anchored = (line, view.y - tops[line]) \
                    if view._page_line(line) else "pixel"
        PhantomView._seen(self)

    def _page_line(self, line):
        """Does `line` carry a page's phantom (not a spacer's, not none)?"""
        starts = self.line_starts()
        store = self.store.phantoms
        for phantom_id, point in store.at.items():
            info = store.info.get(phantom_id)
            if info is None or bisect.bisect_right(starts, point) - 1 != line:
                continue
            if 'id="pdfpane"' in info[1]:
                return True
        return False

    def viewport_position(self):
        if self._anchored is not None:
            anchored, self._anchored = self._anchored, None
            if anchored != "pixel":
                line, into = anchored
                tops = self._tops()
                self.y = max(0.0, tops[min(line, len(tops) - 1)] + into)
        return (self.x, self.y)

    def set_viewport_position(self, p, animate=True):
        self._anchored = None
        PhantomView.set_viewport_position(self, p, animate)

    def layout_extent(self):
        return (900.0, PhantomView.layout_extent(self)[1] + self.tail_px)

    def window_to_layout(self, point):
        x, y = self.viewport_position()
        return (point[0] + x, point[1] + y)


PDF = os.path.join(os.environ.get("TMPDIR") or "/tmp", "window probe.pdf")
BLOCK = getattr(V, "DRAW_BLOCK", None)      # None on master: no window


def opened(n, page=None, clone_page=None, tail=0.0, anchor=None,
           drain=True):
    """A Viewer through the real _loaded on a WView: the session's
    pdf_pane_page `page`, a clone with its own `clone_page`, a reload's or
    a hand-over's exact place `anchor` (pdf_pane_anchor). Returns (v, view,
    clone or None, the API calls the landing made)."""
    sublime._pending[:] = []
    del sublime._delayed[:]
    view = WView()
    view.tail_px = tail
    if page is not None:
        view.settings().set("pdf_pane_page", page)
    if anchor is not None:
        view.settings().set("pdf_pane_anchor", anchor)
    clone = None
    if clone_page is not None:
        clone = view.clone()
        clone.settings().set("pdf_pane_page", clone_page)
    v = V.Viewer(view, PDF, FakeBackend(n))
    V.VIEWERS[view.id()] = v
    before = dict(API)
    v._loaded(v.generation, [Box() for _ in range(n)], "", None, False,
              None, None)
    if drain:                           # what the landing posted, run
        sublime.drain()
    calls = {k: API[k] - before[k] for k in API}
    v.last_stat = time.time() + 1e9
    return v, view, clone, calls


def tick(v, n=1):
    for _ in range(n):
        CLOCK[0] += 0.12
        v.last_stat = time.time() + 1e9
        v.poll()
        sublime.drain()


def shown(v):
    """{point: content} of the pages' key, now."""
    return dict(v.view.phantoms_of(v.ps.key))


def holds(v, pages):
    """The pages of `pages` whose line does NOT carry their own html."""
    up = shown(v)
    return [i for i in pages if up.get(v.view.text_point(i, 0)) != v.html(i)]


def window_pages(v, view):
    """The pages meeting the window around `view`'s reader: its screen and
    two screens above, three below (DRAW_ABOVE_VH, DRAW_BELOW_VH)."""
    place = v.place(view)
    y = place.to_layout(place.reader_position()[1])
    vh = view.viewport_extent()[1]
    first, last = v.layout.visible_range(y - 2 * vh, 5 * vh)
    return range(first, last + 1)


def on_screen(v, view):
    place = v.place(view)
    y = place.to_layout(view.y)
    first, last = v.layout.visible_range(y, view.viewport_extent()[1])
    return range(first, last + 1)


def page_of(v, view):
    place = v.place(view)
    return v.layout.anchor_from(place.to_layout(view.y))[0] + 1


def rows_agree(v, view):
    """[(row, the fake's top, laid_out's)] where they differ by > 0.5, the
    pages DRAWN only (every page on master) and every block's first line,
    plus the extent against the Layout's height (row -1)."""
    n = v.n_pages()
    drawn = getattr(v, "drawn", lambda page: True)
    rows = [i for i in range(n) if drawn(i)
            or (BLOCK is not None and i % BLOCK == 0)]
    bad = []
    for i in rows:
        mine = view.text_to_layout(view.text_point(i, 0))[1]
        want = laid_out.row_top(view, i, None)
        if abs(mine - want) > 0.5:
            bad.append((i, mine, want))
    extent, height = view.layout_extent()[1], laid_out.height(view)
    if abs(extent - height) > 0.5:
        bad.append((-1, extent, height))
    return bad


def html_builds():
    """Count overlay.page_body's calls from now: html built."""
    real = overlay.page_body
    count = [0]

    def counted(*args, **kwargs):
        count[0] += 1
        return real(*args, **kwargs)
    overlay.page_body = counted
    return count, lambda: setattr(overlay, "page_body", real)


# ===================================================================== P1/P2
# The fake itself (CM-11). P1: it agrees with laid_out -- the Layout's
# numbers -- on every drawn row and every block's first line, and the
# extent with the Layout's height, on a 338-page document left on page 200.
# P2: with one drawn page's phantom deleted, it does not. Green on both.

v, view, _c, _calls = opened(338, page=200)
tick(v, 3)
bad = rows_agree(v, view)
check("P1 the fake agrees with laid_out on every drawn row and the extent",
      not bad, "%d off, first %r" % (len(bad), bad[:3]))
page = page_of(v, view) - 1
record = v.page_record()
victim = [p for p in record
          if view.phantom_at.get(p.id) == view.text_point(page, 0)]
for p in victim:
    view.erase_phantom_by_id(p.id)
bad = rows_agree(v, view)
check("P2 with page %d's phantom deleted, the fake disagrees" % (page + 1),
      bool(victim) and bool(bad), "%d deleted, %d off" % (len(victim),
                                                          len(bad)))

# ======================================================================= W1
# An open of a 20,000-page document restored at p. 10,000: the landing adds
# at most 1,000 phantoms (master: 20,000), and lands on p. 10,000.
# Revert: D = every block.

N = 20000
v, view, _c, calls = opened(N, page=10000)
check("W1 a 20,000-page open restored at p. 10,000: <= 1,000 adds",
      calls["add_phantom"] <= 1000 and page_of(v, view) == 10000,
      "adds %d, p. %d" % (calls["add_phantom"], page_of(v, view)))
tick(v, 3)

# ======================================================================= W2
# set_zoom on it: <= 1,000 adds and <= 1,000 page bodies built.

before = dict(API)
built, unwrap = html_builds()
v.set_zoom(1.5)
unwrap()
adds = API["add_phantom"] - before["add_phantom"]
check("W2 set_zoom at 20,000 pages: <= 1,000 adds, <= 1,000 bodies built",
      adds <= 1000 and built[0] <= 1000 and page_of(v, view) == 10000,
      "adds %d, built %d, p. %d" % (adds, built[0], page_of(v, view)))
tick(v, 3)

# ======================================================================= W3
# A tint restyle (restyle's tint branch: invalidate, every raster dropped)
# and the outline's arrival (every title moves): <= 1,000 adds each.

v.appearance = V.SCHEME                 # the scheme appearance: a tint
v.refresh_placeholder({"background": "#203040", "foreground": "#e0e0e0"})
tint = v.tint
before = dict(API)
v.refresh_placeholder({"background": "#402030", "foreground": "#f0f0d0"})
moved = v.tint != tint
v.invalidate()                          # restyle's tint branch
adds = API["add_phantom"] - before["add_phantom"]
check("W3 a tint restyle at 20,000 pages: <= 1,000 adds",
      moved and 0 < adds <= 1000, "tint moved %s, adds %d" % (moved, adds))
tick(v, 2)
before = dict(API)
v._deliver_outline([(1, "Opening", 1), (1, "The middle", 9000),
                    (1, "The end", 15000)], None)
adds = API["add_phantom"] - before["add_phantom"]
check("W3 the outline's arrival at 20,000 pages: <= 1,000 adds",
      adds <= 1000 and v.outline, "adds %d" % adds)

# ======================================================================= W4
# PIN: the fake's extent is the Layout's height after the open, a zoom, a
# T5 reload (the page count changes), a gap change, and a change of the
# bare line's pitch with its font tick -- on 1,321 pages (pgfmanual's), the
# tab on p. 700. Revert: H without the -(len-1)P term.


def extent_is_total(v, view):
    return abs(view.layout_extent()[1] - v.layout.total_height()) <= 0.5


v, view, _c, _calls = opened(1321, page=700)
tick(v, 3)
steps = [("open", extent_is_total(v, view), page_of(v, view))]
v.set_zoom(1.3)
tick(v, 3)
steps.append(("zoom", extent_is_total(v, view), page_of(v, view)))
boxes = [Box() for _ in range(1330)]
v._reloaded(v.doc_gen, v.layout.chrome, boxes, "", None)
sublime.drain()
tick(v, 3)
steps.append(("T5", extent_is_total(v, view), page_of(v, view)))
header = V._HEADER[0]
V._HEADER[0] = (30, header[1])
v.regap(V._HEADER[0], CLOCK[0])
tick(v, 4)
steps.append(("gap 30", extent_is_total(v, view), page_of(v, view)))
V._HEADER[0] = header
v.regap(V._HEADER[0], CLOCK[0])
tick(v, 4)
view.line_px = 21.0                     # line_padding: the bare lines grow
tick(v, 4)
steps.append(("pitch 21", extent_is_total(v, view), page_of(v, view)))
check("W4 PIN extent == Layout height after open, zoom, T5, gap, pitch",
      all(ok and page == 700 for _s, ok, page in steps), repr(steps))

# ======================================================================= W5
# PIN: after each mover, every page in the window of every place holds its
# own html, at once -- before any poll. Revert: drop draw_for from
# set_viewport_y (the restore and the heir land on a spacer).

results = []


def after(name, v, views):
    missing = []
    for each in views:
        missing += holds(v, window_pages(v, each))
    results.append((name, len(missing)))


# At once: before what _loaded posted runs (the poll's own push among it).
v, view, clone, _calls = opened(1321, page=700, clone_page=300, drain=False)
after("restore (tab p. 700, clone p. 300)", v, (view, clone))
sublime.drain()
v2, view2, _c, _calls = opened(1321, anchor=[900, 0.25, None], drain=False)
after("heir (pdf_pane_anchor p. 901)", v2, (view2,))
sublime.drain()
tick(v, 2)
v.tab_place.goto(1100)
after("goto p. 1100 (tab)", v, (view,))
v.place(clone).goto(20)
after("goto p. 20 (clone)", v, (clone,))
was = v.tab_place.reader_position()
v.tab_place.goto(500, remember=False, keep_place=False)
v.tab_place.put_back(was)
after("put_back", v, (view,))
v.set_zoom(0.7)
after("zoom", v, (view, clone))
v._reloaded(v.doc_gen, v.layout.chrome, [Box() for _ in range(1300)], "",
            None)
after("T5 reload", v, (view, clone))
tick(v, 2)
v.set_suffix(40, "far host line")
host = shown(v).get(view.text_point(40, 0)) == v.html(40)
results.append(("host line on p. 41", 0 if host else 1))
check("W5 PIN each mover's window holds its html at once",
      all(missing == 0 for _n, missing in results), repr(results))

# ======================================================================= W6
# A jump made by "Sublime" -- the scrollbar, the minimap, Goto Anything --
# into a spacer: not drawn before the poll (the jump did land in one), drawn
# after one poll tick and its posted push. Revert: no poll check.

v, view, _c, _calls = opened(N, page=100)
tick(v, 2)
y = v.layout.page_top(15000)
view.set_viewport_position((view.x, y), False)
before_poll = holds(v, on_screen(v, view))
tick(v, 1)
after_poll = holds(v, on_screen(v, view))
check("W6 a jump into a spacer: undrawn before the poll, drawn after one",
      bool(before_poll) and not after_poll,
      "undrawn before %d, after %d" % (len(before_poll), len(after_poll)))

# W6b: the same jump with an anchor left held (a dropped reload's, F8: a
# restore that never came) -- the window follows the screen, not the
# anchor. Revert: the held anchor replaces the reading (elif).

v, view, _c, _calls = opened(N, page=100)
tick(v, 2)
v.tab_place.hold_anchor((50, 0.0))
y = v.layout.page_top(12000)
view.set_viewport_position((view.x, y), False)
before_poll = holds(v, on_screen(v, view))
tick(v, 1)
after_poll = holds(v, on_screen(v, view))
check("W6b with an anchor left held: the jump is drawn after one poll",
      bool(before_poll) and not after_poll
      and v.tab_place.anchor is not None,
      "undrawn before %d, after %d" % (len(before_poll), len(after_poll)))

# ======================================================================= W9
# A block under a view's top line is never retired, wherever its reader
# is: Sublime keeps a view on its top LINE (F4), so a page line turned bare
# under it would carry the view away. Here the tab's reader is a pending
# restore's target far down (Sublime's find moved the view; the restore
# has not run), the view itself still on p. 100: after three polls its top
# block is drawn and the view where it was. Revert: the view's own top left
# out of the window (_place_ys).

v, view, _c, _calls = opened(N, page=100)
tick(v, 2)
y = view.viewport_position()[1]
v.tab_place.restore.target = (view.x, v.layout.page_top(15000))
tick(v, 3)
still = view.viewport_position()[1]
kept = not holds(v, on_screen(v, view))
target_drawn = not holds(v, [15000])
far = bool(holds(v, [5000]))            # a window: far pages are not drawn
v.tab_place.restore.target = None
check("W9 the block under a view's top line is never retired (F4)",
      kept and target_drawn and far and still == y,
      "top drawn %s, target drawn %s, p. 5001 undrawn %s, y %.0f -> %.0f"
      % (kept, target_drawn, far, y, still))

# ======================================================================= W7
# A press on an undrawn page is refused like a redrawing one: in the tick
# before the poll draws it, the menu's point is None (every point entry
# hidden); on a drawn page it is the page. Revert: the refusal line.

v, view, _c, _calls = opened(N, page=100)
tick(v, 2)
command = pdfpane.PdfPaneCopyCommand(view)
paper = v.paper_left() + 50.0
mid = v.layout.page_size(99)[1] / 2.0
drawn_at = command.point_under({"x": paper - view.x, "y": v.layout.page_top(
    99) + mid - view.y})
view.set_viewport_position((view.x, v.layout.page_top(15000)), False)
undrawn_at = command.point_under({"x": paper - view.x,
                                  "y": v.layout.page_top(15000) + mid
                                  - view.y})
check("W7 a press on an undrawn page is refused, on a drawn one it is not",
      drawn_at is not None and drawn_at[0] == 99 and undrawn_at is None,
      "drawn %r, undrawn %r" % (drawn_at, undrawn_at))

# ======================================================================= W8
# The chrome is the gap itself, independent of D: a fake with Sublime's one
# extra pixel at the document's end (tail 1), the tab read down through 40
# blocks; the chrome never moves off 22 (master: 22 + 1/n). Revert: the
# chrome from the whole extent (calibrate) instead of the rows.

v, view, _c, _calls = opened(N, page=100, tail=1.0)
tick(v, 3)
seen = set()
for step in range(40):
    view.set_viewport_position(
        (view.x, v.layout.page_top(100 + step * 70)), False)
    tick(v, 2)
    seen.add(v.layout.chrome)
check("W8 scrolling across 40 blocks: the chrome is the gap, 22, always",
      seen == {22.0} and extent_is_total(v, view),
      "chromes %r, extent %.1f, height %.1f"
      % (sorted(seen)[:4], view.layout_extent()[1],
         v.layout.total_height()))

print("\n%d failed" % len(FAIL))
for label in FAIL:
    print("  FAIL", label)
sys.exit(1 if FAIL else 0)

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


def set_header(gap, size):
    """His two settings, read as a change of them reads them (077 rev 4:
    each Viewer draws from the settings pair, not from _HEADER)."""
    V.settings().set("page_gap", gap)
    V.settings().set("page_title_size", size)
    return V.header_from_settings()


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
        # {line: px} this view lays out taller than the tab, while the line
        # carries its page (a title wrapped in a narrower clone, NO-CLONE2
        # (a)); a bare line or a spacer's takes nothing more.
        self.taller = {}

    def _stamp(self):
        return PhantomView._stamp(self) + (tuple(sorted(self.taller.items())),)

    def line_heights(self):
        heights = PhantomView.line_heights(self)
        for line, px in self.taller.items():
            if line < len(heights) and self._page_line(line):
                heights[line] += px
        return heights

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
# A tint restyle and the outline's arrival (every title moves): <= 1,000
# adds each. The restyle is the real one, the scheme moved under the scheme
# appearance (put on by hand first, no redraw): its invalidate keeps the
# pages in view up (stretch, his decision 2026-12-12), recorded.

v.appearance = V.SCHEME                 # the scheme appearance: a tint
v.refresh_placeholder({"background": "#203040", "foreground": "#e0e0e0"})
tint = v.tint
stretched = []
real_invalidate = v.invalidate
v.invalidate = lambda keep_anchor=True, stretch=False: (
    stretched.append(stretch), real_invalidate(keep_anchor, stretch))
real_sync, real_shown = V.sync_scheme, V.shown_appearance
V.sync_scheme = lambda view: ("#402030", "#f0f0d0")    # the new scheme
V.shown_appearance = lambda: V.SCHEME
before = dict(API)
try:
    acted = v.restyle()
finally:
    V.sync_scheme, V.shown_appearance = real_sync, real_shown
    del v.invalidate
moved = acted and v.appearance == V.SCHEME and v.tint != tint
adds = API["add_phantom"] - before["add_phantom"]
check("W3 a tint restyle at 20,000 pages: <= 1,000 adds, the pages in view "
      "kept (stretch)", moved and stretched == [True] and 0 < adds <= 1000,
      "tint moved %s, stretch %s, adds %d" % (moved, stretched, adds))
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
header = V._HEADER_SET[0]
set_header(30, header[1])
v.regap(V.current_header(), CLOCK[0])
tick(v, 4)
steps.append(("gap 30", extent_is_total(v, view), page_of(v, view)))
# Not vacuous (077 rev 4: a Viewer draws its settings pair, not _HEADER):
# the gap step really drew 30 on the page lines.
drawn_30 = (v.header()[0], 'padding-top:%dpx' % (30 - header[1] - 3)
            in v.html(700))
set_header(*header)
v.regap(V.current_header(), CLOCK[0])
tick(v, 4)
view.line_px = 21.0                     # line_padding: the bare lines grow
tick(v, 4)
steps.append(("pitch 21", extent_is_total(v, view), page_of(v, view)))
check("W4 PIN extent == Layout height after open, zoom, T5, gap, pitch",
      all(ok and page == 700 for _s, ok, page in steps), repr(steps))
check("W4 the gap step drew the 30-px gap (the row is not vacuous)",
      drawn_30 == (30, True), repr(drawn_30))

# ======================================================================= W5
# PIN: after each mover, every page in the window of every place holds its
# own html, at once -- before any poll and before what the mover posted
# runs. Each sub-row names the one draw it rests on; its revert turns that
# sub-row red (the review's V-1):
#   W5a restore            set_viewport_y's draw_for
#   W5b heir, W5c goto     _scroll_to's draw_for (every move of ours)
#   W5d goto in a clone    from_layout's draw_for: a clone whose page lines
#       that lays a line   are taller than the tab's lands exactly only if
#       out taller         its rows are the pages' when it converts
#   W5e _match_position    from_layout's draw_for, the same way
#   W5f put_back           put_back's draw_for
#   W5g zoom, W5h T5       the held anchor in D: the reflow's own push draws
#                          the anchor's window, one push, the restore none
#   W5i a far host line    _set_suffix's own push: a host on a page no place
#                          is near (the review's S5 shape)


def missing_in(v, views):
    return sum(len(holds(v, window_pages(v, each))) for each in views)


def pushes(v, act):
    """How many pushes `act` makes that change the slots or their html:
    the publishes of a push that pushed (a push moves the generation at
    its start and at its end, R2-1)."""
    made = [0]
    real = getattr(v, "_publish", None)
    if real is None:                    # master: no window, no push counted
        act()
        return 0

    def counted(slots, spacer_px, forced, pushed=True):
        made[0] += 1 if pushed else 0
        return real(slots, spacer_px, forced, pushed)
    v._publish = counted
    try:
        act()
    finally:
        del v._publish
    return made[0]


# At once: before what _loaded posted runs (the poll's own push among it).
# The tab alone first: a clone's own draw would draw the tab's window too.
v, view, _c, _calls = opened(1321, page=700, drain=False)
check("W5a restore (the tab on p. 700): drawn at once",
      missing_in(v, (view,)) == 0, "%d pages missing" % missing_in(v, (view,)))
sublime.drain()
v, view, clone, _calls = opened(1321, page=700, clone_page=300, drain=False)
check("W5a restore (and a clone on p. 300): drawn at once",
      missing_in(v, (view, clone)) == 0,
      "%d pages missing" % missing_in(v, (view, clone)))
sublime.drain()
v2, view2, _c, _calls = opened(1321, anchor=[900, 0.25, None], drain=False)
check("W5b heir (pdf_pane_anchor p. 901): drawn at once",
      missing_in(v2, (view2,)) == 0, "%d missing" % missing_in(v2, (view2,)))
sublime.drain()
tick(v, 2)
v.tab_place.goto(1100)
check("W5c goto p. 1100 (tab): drawn at once", missing_in(v, (view,)) == 0,
      "%d missing" % missing_in(v, (view,)))
# The clone lays two page lines of block 0 out taller, 2,000 px each: the
# spacer it shows there hides them, so a conversion before the draw lands
# 4,000 px short of p. 20.
clone.taller = {5: 2000.0, 12: 2000.0}
cp = v.place(clone)
cp.goto(20)
landed = v.layout.anchor_from(cp.to_layout(clone.viewport_position()[1]))
check("W5d goto p. 20 in a clone with taller lines: lands on p. 20, drawn",
      landed[0] == 19 and abs(landed[1]) < 0.05
      and missing_in(v, (clone,)) == 0,
      "landed %r, %d missing" % (landed, missing_in(v, (clone,))))
# _match_position in the clone, on a page in another block it shows as a
# spacer, with a taller line above the page in that block.
clone.taller = {5: 2000.0, 12: 2000.0, 130: 3000.0}
page = 140
undrawn = bool(holds(v, [page]))
x, y = v._match_position(cp, page, None, None)
height = cp.viewport_extent()[1]
# Where the page's line really is in the clone once its block is drawn:
# what the reader will see there.
getattr(v, "draw_for", lambda *args: None)([v.layout.offsets()[page]], cp)
row = clone.text_to_layout(clone.text_point(page, 0))[1]
check("W5e _match_position in a clone with a taller line: the page's top",
      undrawn and abs(y + height / 3.0 - row) < 1.0,
      "undrawn %s, aimed %.1f, the page's row %.1f"
      % (undrawn, y + height / 3.0, row))
clone.taller = {}
was = v.tab_place.reader_position()
v.tab_place.goto(500, remember=False, keep_place=False)
tick(v, 1)                              # the preview held: p. 1100 retired
retired = bool(holds(v, [1099]))
v.tab_place.put_back(was)
check("W5f put_back to p. 1100: drawn at once",
      retired and missing_in(v, (view,)) == 0,
      "retired before %s, %d missing" % (retired, missing_in(v, (view,))))
made = pushes(v, lambda: v.set_zoom(0.7))
check("W5g zoom: both windows drawn at once, by the zoom's own push alone",
      missing_in(v, (view, clone)) == 0 and made == 1,
      "%d missing, %d pushes" % (missing_in(v, (view, clone)), made))
# T5 with every page's size changed (a recompile to another paper): the
# old pixel y names other pages, so only the held anchor draws the window.
# Each place's anchor held first, as reload() holds it before its read.
for each in v.live_places():
    each.hold_anchor(each.reader_anchor())
made = pushes(v, lambda: v._reloaded(
    v.doc_gen, v.layout.chrome, [Box(600.0) for _ in range(1300)], "",
    None))
check("W5h T5 reload: both windows drawn at once, by its own push alone",
      missing_in(v, (view, clone)) == 0 and made == 1,
      "%d missing, %d pushes" % (missing_in(v, (view, clone)), made))
tick(v, 2)
far = 1250                              # no place within a hundred pages
near = not holds(v, [far])
v.set_suffix(far, "far host line")
host = shown(v).get(view.text_point(far, 0)) == v.html(far)
check("W5i a host line on p. 1251, far from every place: drawn at once",
      not near and host, "drawn before %s, after %s" % (near, host))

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
said = []
real_message = sublime.status_message
sublime.status_message = said.append
command.said_redrawing({"x": paper - view.x, "y": v.layout.page_top(15000)
                        + mid - view.y})
sublime.status_message = real_message
check("W7 a press on an undrawn page is refused, on a drawn one it is not",
      drawn_at is not None and drawn_at[0] == 99 and undrawn_at is None
      and said == ["PdfPane: page 15001 is not drawn yet -- try again in a "
                   "moment"], "drawn %r, undrawn %r, said %r"
      % (drawn_at, undrawn_at, said))
# W7b: the menu's first row on that undrawn press names it Redrawing, never
# a disk wait -- here with the file's state WRITING (the PDF on disk not
# complete), a state whose own wait the row would otherwise name (the
# re-review's R2-4). Revert: the row's wait asked whatever the page.
event = {"x": paper - view.x, "y": v.layout.page_top(15000) + mid - view.y}
v.reading_state = lambda: V.declined.WRITING
row_text = pdfpane.PdfPaneIndexNoteCommand(view).description(event=event)
writing_reason = v.kept_waits()
del v.reading_state
check("W7b the menu's row on an undrawn page, the file writing: Redrawing",
      writing_reason is not None
      and row_text == "Redrawing \u2026 page 15001",
      "kept_waits %r, row %r" % (writing_reason, row_text))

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

# ====================================================================== W10
# The true-up (RW-1 (c)): Sublime lays every spacer out 3 px taller than
# its declared height (the review's S11 shape). After the open's ticks the
# extent is the Layout's, every drawn row at its offset, the reader on p.
# 10,000, a residual per spacer kept. Revert: no true-up.


_WView = WView


class TallerSpacers(_WView):
    def line_heights(self):
        heights = _WView.line_heights(self)
        starts = self.line_starts()
        store = self.store.phantoms
        for phantom_id, point in store.at.items():
            info = store.info.get(phantom_id)
            if info is not None and "pdfpane-spacer" in info[1]:
                heights[bisect.bisect_right(starts, point) - 1] += 3.0
        return heights


WView = TallerSpacers
v, view, _c, _calls = opened(N, page=10000)
WView = _WView
tick(v, 6)
bad = rows_agree(v, view)
residuals = len(getattr(v, "_residual", {}))
check("W10 spacers laid out 3 px taller: the true-up converges",
      extent_is_total(v, view) and not bad and page_of(v, view) == 10000
      and residuals > 0, "extent %.0f, height %.0f, rows off %d, p. %d, "
      "residuals %d" % (view.layout_extent()[1], v.layout.total_height(),
                        len(bad), page_of(v, view), residuals))

# ====================================================================== W11
# A clone's y inside a block it shows as a spacer maps, by its rows alone,
# to the Layout y its pages would give (_spacer_rows): the middle of the
# block's rows is the middle of its span. Revert: no spacer mapping.

v, view, clone, _calls = opened(N, page=100, clone_page=300)
tick(v, 2)
k = 200                                 # a block far from both views
first, end = k * (BLOCK or 64), (k + 1) * (BLOCK or 64)
spacer = bool(holds(v, [first + 10]))
top = clone.text_to_layout(clone.text_point(first, 0))[1]
bottom = clone.text_to_layout(clone.text_point(end, 0))[1]
mapped = v.from_clone(clone, 0.0, top + 0.5 * (bottom - top))[1]
want = v.layout.offsets()[first] + 0.5 * (v.layout.offsets()[end]
                                          - v.layout.offsets()[first])
check("W11 a clone's y in a spacer maps into its block, linearly",
      spacer and abs(mapped - want) < 1.0,
      "spacer %s, mapped %.0f, want %.0f" % (spacer, mapped, want))

# ====================================================================== W12
# A push between the poll's two looks at the push generation (the extent
# read across it) is a torn reading: nothing is posted from it, and it is
# read again at the next tick. Revert: no torn-extent guard.

v, view, _c, _calls = opened(N, page=100)
tick(v, 2)
real_extent = view.layout_extent
stale = real_extent()


def torn_extent():
    view.layout_extent = real_extent
    # A push lands mid-read (master: its push takes no blocks).
    v.apply_phantoms(range(300, 302)) if BLOCK else v.apply_phantoms()
    return (stale[0], stale[1] + 7.0)   # half the old layout, half the new


view.layout_extent = torn_extent
CLOCK[0] += 0.12
v.last_stat = time.time() + 1e9
before = v.last_layout
v.poll()
posted = getattr(v, "_adopt_posted", True)
kept = v.last_layout == before
sublime.drain()
check("W12 an extent read across a push: nothing posted, read again",
      not posted and kept, "posted %s, last reading kept %s"
      % (posted, kept))

# ====================================================================== W13
# A clone moved by Sublime into a block it shows as a spacer: in that very
# tick its visible pages -- its bar's page, the render's priority -- are
# the ones it shows, not the block's first (the review's V-2, S15).
# Revert: the clone's viewport read as raw rows (no from_clone).

v, view, clone, _calls = opened(N, page=100, clone_page=300)
tick(v, 3)
cp = v.place(clone)
target = v.layout.page_top(15020) + 200.0
clone.set_viewport_position((clone.x, cp.from_layout(target, draw=False)
                             if BLOCK else target), False)
undrawn = bool(holds(v, [15020]))
CLOCK[0] += 0.12
v.last_stat = time.time() + 1e9
v.poll()                                # reads, posts; not drained
named = cp.visible
sublime.drain()
check("W13 a clone's visible pages in the tick of a jump into a spacer",
      undrawn and named[0] == 15020, "undrawn %s, named %r" % (undrawn,
                                                               named))

# ====================================================================== W14
# A zoom's own push draws the held anchor's window and no other: not the
# old viewport's y read in the new geometry (the review's V-5). Revert:
# the reflow's push reads the pixels too.

v, view, _c, _calls = opened(N, page=10000)
tick(v, 3)
v.set_zoom(1.5)
drawn = sorted(getattr(v, "_window", (0, ()))[1])
around = v._blocks_around([(v.layout.page_top(9999), 800.0)], 2.0, 3.0) \
    if BLOCK else set()
check("W14 a zoom's own push draws the anchor's window alone",
      bool(drawn) and set(drawn) <= around, "drawn %r, the anchor's %r"
      % (drawn, sorted(around)))

# ====================================================================== W15
# A push on the UI thread between a clone's row reads in the poll (the
# re-review's R2-1, its v7probe): whole (full), or with its adds done and
# its end still to run when the poll takes its closing look (deferred: the
# UI thread still inside apply_phantoms). Either way the tick's clone note
# is dropped -- read again next tick -- never one straddling a spacer and
# its pages. Revert: no rows_torn guard.


def mid_read(mode, m):
    """One poll with a push at the m-th row read of the clone's reading;
    (the push fired, the clone's note written that tick)."""
    v, view, clone, _calls = opened(N, page=100, clone_page=300)
    tick(v, 3)
    place = v.place(clone)
    k = 15020 // BLOCK
    clone.set_viewport_position((clone.x, v.to_clone(
        clone, v.layout.page_top(15020) + 200.0)), False)
    before = place.last_anchor
    state = {"n": 0, "armed": False, "fired": False, "held": None}
    real_line_top = V._line_top

    def line_top(view_, line):
        if state["armed"]:
            state["n"] += 1
            if state["n"] == m and not state["fired"]:
                state["fired"] = True
                if mode == "deferred":
                    v._publish = lambda *args, **kwargs: state.update(
                        held=(args, kwargs))
                    v.apply_phantoms([k])
                    del v._publish
                else:
                    v.apply_phantoms([k])
        return real_line_top(view_, line)
    real_anchor = place.reader_anchor

    def reader_anchor():
        state["armed"] = True
        try:
            return real_anchor()
        finally:
            state["armed"] = False
    V._line_top = line_top
    place.reader_anchor = reader_anchor
    CLOCK[0] += 0.12
    v.last_stat = time.time() + 1e9
    try:
        v.poll()
    finally:
        V._line_top = real_line_top
        del place.reader_anchor
    if state["held"] is not None:
        args, kwargs = state["held"]
        V.Viewer._publish(v, *args, **kwargs)
    sublime.drain()
    return state["fired"], place.last_anchor is not before


if BLOCK:
    seen = [(mode, m) + mid_read(mode, m) for mode in ("full", "deferred")
            for m in (1, 3, 5, 9)]
else:
    seen = []
fired = [s for s in seen if s[2]]
noted = [s[:2] for s in fired if s[3]]
check("W15 a push mid-read, whole or still in flight: no clone note that tick",
      len(fired) == 8 and not noted, "%d pushes mid-read, noted at %r"
      % (len(fired), noted))

# ====================================================================== W16
# The true-up's residuals outlive a reflow (the re-review's R2-2, its
# v9probe): under W10's Sublime that lays every spacer out 3 px taller, the
# residual learned at the open stays through a zoom, so the zoom is one
# push and the extent the Layout's at once -- not a push more and 936 px
# off for a tick while it is learned again. Revert: the residuals cleared
# in invalidate.

WView = TallerSpacers
v, view, _c, _calls = opened(N, page=10000)
WView = _WView
tick(v, 6)
learned = len(getattr(v, "_residual", {}))
made = pushes(v, lambda: (v.set_zoom(1.4), sublime.drain()))
at_once = view.layout_extent()[1] - v.layout.total_height()
made += pushes(v, lambda: tick(v, 3))
check("W16 a zoom keeps the residuals learned: one push, the extent exact",
      learned > 0 and made == 1 and abs(at_once) <= 0.5
      and page_of(v, view) == 10000, "learned %d, pushes %d, off at once "
      "%.0f px, p. %d" % (learned, made, at_once, page_of(v, view)))

print("\n%d failed" % len(FAIL))
for label in FAIL:
    print("  FAIL", label)
sys.exit(1 if FAIL else 0)

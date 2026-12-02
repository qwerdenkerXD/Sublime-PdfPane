"""Inline pages (2026-11-20; freeze/inline-design.md, 'Round 3 -- build spec'):
the model's rows ib2, ib5-ib8, ib12, ib13 and ib15.

One LAYOUT_INLINE phantom per page, its header exactly the gap (page_gap)
with the title (page_title_size) at its bottom; the paper INLINE_LEFT right of
the html pad (paper_left); fit width reserving the find panel's host line;
a press beside the paper put back. The model cannot lay out: the view here
lays out at the probe's OWN chrome (`laid_chrome`, the gap Sublime draws,
and its one extra pixel at the document's end: rig F2, 2026-12-02 -- read
as the gap + 1/n before the drawn window), its rows too, the tab's as well
as a clone's -- never the Viewer's Layout (attack-f3c's lesson) --
and every px, face, frame and focus claim is the rig's. Reverts: each row's,
in its check.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 inline_probe.py
"""
import contextlib
import io
import math
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
from buffer_view import BufferView
import PdfPane.core.viewer as V
import PdfPane.core.pdfpane as P
from PdfPane.core import declined
from PdfPane.core.layout import Layout

FAIL = []


def check(label, ok, detail=""):
    print("%-66s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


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
    supports_links = supports_annotations = supports_stext = False
    supports_pictures = False
    speed_factor = 1.0

    def __init__(self, n):
        self.n = n
        self.gate = threading.Event()
        self.gate.set()

    def outline(self, pdf, password=None):
        return []

    def geometry(self, pdf, password=None):
        self.gate.wait(10)
        return [Box() for _ in range(self.n)]

    def render(self, *args, **kwargs):
        return {}


PDF = os.path.join(os.environ.get("TMPDIR") or "/tmp", "inline probe.pdf")
SETTINGS = sublime.load_settings(V.SETTINGS_FILE)


class IView(BufferView):
    """A view laid out as Sublime lays an inline page: each line its page's
    header + image, at the probe's own `laid_chrome` (the gap), and the one
    extra pixel after the last line (F2); rows -- the tab's too: the drawn
    window reads its chrome off them -- answer the line's TOP (rig RI-5); `floors` rounds a y set down to a
    pixel, as Sublime's own scroll does; `em` is em_width()."""

    def __init__(self, buffer=None):
        BufferView.__init__(self, buffer)
        self.layout = None
        self.laid_chrome = None
        self.em = 8.25
        self.floors = False
        self.row_tops = self.rows

    def em_width(self):
        return self.em

    def clone(self):
        clone = IView(self.store)
        clone.layout = self.layout
        clone.laid_chrome = self.laid_chrome
        clone.row_tops = clone.rows
        return clone

    def heights(self):
        return self.layout._page_heights()

    def rows(self, row):
        heights = self.heights()
        row = min(row, len(heights) - 1)
        return sum(heights[:row]) + row * self.laid_chrome

    def layout_extent(self):
        n = len(self.heights())
        return (900.0, sum(self.heights()) + n * self.laid_chrome + 1.0)

    def set_viewport_position(self, p, animate=True):
        y = max(0.0, float(p[1]))
        y = min(y, max(0.0, self.layout_extent()[1] - 800.0))
        self.x, self.y = float(p[0]), math.floor(y) if self.floors else y


def tick(v, dt=0.12):
    CLOCK[0] += dt
    v.last_stat = time.time() + 1e9
    v.poll()
    sublime.drain()


def settle(v, view, ms):
    for _ in range(int(ms / 120)):
        tick(v)


def header_settings(gap, size):
    SETTINGS.set("page_gap", gap)
    SETTINGS.set("page_title_size", size)


def scene(n, clone=False):
    """A Viewer on an IView, laid out at the current header, n pages."""
    sublime._pending[:] = []
    del sublime._delayed[:]
    view = IView()
    view.settings().set("pdf_pane_path", PDF)       # the keyed tab
    v = V.Viewer(view, PDF, FakeBackend(n))
    V.VIEWERS[view.id()] = v
    v.layout = Layout([Box() for _ in range(n)],
                      chrome=V.current_header()[0])
    v.width = V.fit_room(view)
    v.layout.set_width(v.width)
    view.layout = v.layout
    view.laid_chrome = float(V.current_header()[0])
    v.write_buffer()
    v.apply_phantoms()                  # _loaded's first push
    v.last_stat = time.time() + 1e9
    other = None
    if clone:
        other = view.clone()
        v.place(other)
    tick(v)
    tick(v)
    return v, view, other


def anchor_in(view, page_count):
    """(page, fraction) at `view`'s y, by its own rows."""
    page = 0
    while page + 1 < page_count and view.rows(page + 1) <= view.y:
        page += 1
    span = view.heights()[page] + view.laid_chrome
    return page, (view.y - view.rows(page)) / span


def put(view, page, fraction):
    span = view.heights()[page] + view.laid_chrome
    view.y = view.rows(page) + fraction * span


def lines_of(fn):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        fn()
    return [line for line in out.getvalue().splitlines()
            if line.startswith("PdfPane:")]


def close_all():
    for viewer in list(V.VIEWERS.values()):
        viewer.close()
    V.VIEWERS.clear()
    sublime.drain()


# ===================================================================== ib2
# header_from_settings over a grid: the gap clamped to 2-100; the title's
# size clamped to 0-24 and shrunk to fit the gap, hidden only when even 1 px
# cannot fit (his "if a user can't read it, he makes it taller"); padding +
# height == gap; a bool rejected; one console line per value drawn
# otherwise than written, from one call -- with Viewers open, not one each.
# Reverts: a readability floor (gap 9 -> hidden instead of a 6 px title); no
# cap (padding < 0); int(True); a line per Viewer.
import re
bad = []
V._HEADER_SAID.clear()
last = {}               # the rule's own memory: a line only on a change (F5)
for gap in list(range(-5, 30)) + [60, 99, 100, 101, 200, 250]:
    for size in list(range(-3, 30)) + [40]:
        header_settings(gap, size)
        said = lines_of(V.header_from_settings)
        drawn = V.current_header()
        want_gap = min(max(gap, 2), 100)
        want_t = min(min(max(size, 0), 24), want_gap - 3)
        want_t = want_t if want_t >= 1 else 0
        html = V.overlay.header(drawn[0], drawn[1], "page 1 of 2")
        pad = int(re.search(r"padding-top:(-?\d+)px", html).group(1))
        height = re.search(r"height:(\d+)px", html)
        total = pad + (int(height.group(1)) if height else 0)
        expected_lines = 0
        for key, written, drawn_value in (("gap", gap, want_gap),
                                          ("size", size, want_t)):
            if last.get(key) != (written, drawn_value):
                last[key] = (written, drawn_value)
                expected_lines += drawn_value != written
        if drawn != (want_gap, want_t) or total != drawn[0] or pad < 0 \
                or len(said) != expected_lines:
            bad.append((gap, size, drawn, total, pad, said))
check("ib2 the grid: clamped, shrunk, hidden only below a 4 px gap, the "
      "header exactly the gap, one line per value drawn otherwise",
      not bad, repr(bad[:3]))
header_settings(9, 11)
lines_of(V.header_from_settings)
check("ib2 a 9 px gap draws a 6 px title (no readability floor)",
      V.current_header() == (9, 6), repr(V.current_header()))
for value, want in ((True, 22), ("22", 22), ("22px", 22), (22.7, 22)):
    header_settings(value, 11)
    said = lines_of(V.header_from_settings)
    check("ib2 page_gap %r -> %d (a bool, text, a float)" % (value, want),
          V.current_header()[0] == want
          and len(said) == (0 if value in ("22", 22.7) else 1),
          "%r %r" % (V.current_header(), said))
header_settings(22, 11)
lines_of(V.header_from_settings)
html = V.overlay.header(*V.current_header(), text="page 1 of 2")
check("ib2 the defaults (22, 11): padding 8, height 14",
      V.current_header() == (22, 11) and "padding-top:8px;" in html
      and "height:14px;" in html, html[:60])
# One call's lines, with three documents open.
viewers = [scene(5)[0] for _ in range(3)]
header_settings(150, 30)
said = lines_of(lambda: (V.header_from_settings(), V.regap_all()))
check("ib2 three Viewers open: one line per value, not one per Viewer",
      len(said) == 2, repr(said))
said = lines_of(lambda: (V.header_from_settings(), V.regap_all()))
check("ib2 (F5) the same clamped values read again: no line repeated",
      said == [], repr(said))
close_all()
header_settings(22, 11)
lines_of(V.header_from_settings)

# ===================================================================== ib5
# A runtime change of page_gap (header_from_settings, regap_all): the tab at
# p. 1300 and a clone at p. 900 kept across 22 -> 100 -> 2 though Sublime
# lays the view out again 2 s later, keeping the PIXEL y (RB-3); a title-only
# change pushes with no window; a reloading Viewer is skipped and its
# landing built at the new header; the tightened scale reset. Reverts: a
# chrome preset with an immediate restore; no RELOADING skip; the scale kept.
N5 = 1400
v, view, clone = scene(N5, clone=True)
tp, cp = v.tab_place, v.place(clone)
put(view, 1299, 0.4)
put(clone, 899, 0.4)
tick(v)
tick(v)
kept = []
for gap in (100, 2):
    v._title_scale = 1.5
    header_settings(gap, 11)
    lines_of(lambda: (V.header_from_settings(), V.regap_all()))
    window = v._regeometry_since is not None
    scale = v._title_scale
    settle(v, view, 2000)               # Sublime not laid out yet
    for each in (view, clone):          # ...now it is, the pixel y kept
        each.laid_chrome = float(gap)
    settle(v, view, 600)
    kept.append((gap, window, scale, anchor_in(view, N5)[0],
                 round(anchor_in(view, N5)[1], 3), anchor_in(clone, N5)[0],
                 round(anchor_in(clone, N5)[1], 3), v._regeometry_since))
check("ib5 22 -> 100 -> 2: the window opened, the scale reset, the tab on "
      "p. 1300 and the clone on p. 900 at 0.4 each time",
      all(k[1] and k[2] == 1.0 and k[3:7] == (1299, 0.4, 899, 0.4)
          and k[7] is None for k in kept), repr(kept))
add_before = len(view.added_ids) if hasattr(view, "added_ids") else None
header_settings(2, 0)                   # the title off: the same gap
lines_of(lambda: (V.header_from_settings(), V.regap_all()))
bodies = [p.content for p in v.ps.phantoms[:2]]
check("ib5 a title-only change pushes the bodies, with no window",
      v._regeometry_since is None
      and all("font-size:0;" in body for body in bodies), bodies[0][:120])
close_all()
header_settings(22, 11)
lines_of(V.header_from_settings)
# A reloading Viewer: skipped, and its landing built at the new header.
v, view, _ = scene(70)
v.backend.gate.clear()
v.reload()
held = [place.anchor for place in v.live_places()]
header_settings(60, 11)
lines_of(lambda: (V.header_from_settings(), V.regap_all()))
skipped = (v._regeometry_since is None
           and [place.anchor for place in v.live_places()] == held)
v.backend.gate.set()
deadline = time.time() + 10
while time.time() < deadline and v._reload_hold is not None:
    sublime.drain()
    time.sleep(0.01)
check("ib5 a reloading Viewer is skipped, and its landing builds at the new "
      "header's height", skipped and v.layout.chrome == 60.0,
      "skipped %s, chrome %.2f" % (skipped, v.layout.chrome))
# (F5) a title-only change during the read keeps the calibrated chrome.
v.layout.calibrate(sum(v.layout._page_heights()) + 70 * 60.25)
calibrated = v.layout.chrome
v.backend.gate.clear()
v.reload()
header_settings(60, 9)
lines_of(lambda: (V.header_from_settings(), V.regap_all()))
v.backend.gate.set()
deadline = time.time() + 10
while time.time() < deadline and v._reload_hold is not None:
    sublime.drain()
    time.sleep(0.01)
check("ib5 (F5) a title-only change during a read keeps the calibrated "
      "chrome", calibrated == 60.25 and v.layout.chrome == calibrated,
      "%.3f -> %.3f" % (calibrated, v.layout.chrome))
close_all()
header_settings(22, 11)
lines_of(V.header_from_settings)

# ===================================================================== ib6
# paper_left(): the paper starts INLINE_LEFT right of the html pad, for every
# x consumer. A press at the paper's left + 1 is the page's x 1; the h
# anchor's round trip across a zoom 1 -> 4 -> 1 keeps x (no drift); the
# across clamp stops at PdfPane's own paper too. Revert: one consumer on
# `_pad` (test_wiring's pin, and the drift here).
v, view, _ = scene(30)
left = v.paper_left()
y = v.layout.page_top(3) + 10
hit = v.layout.point_at(left + 1, y, left)
check("ib6 a press at the paper's left + 1 is x 1 on its page",
      hit is not None and hit[0] == 3 and abs(hit[1] - 1.0) < 1e-9
      and left == v._pad + V.INLINE_LEFT, repr((hit, left, v._pad)))
place = v.tab_place
place.keep_anchor()
h_before = place.h_anchor
v.set_zoom(4.0)
sublime.drain()
tick(v)
h_zoomed = place._h_anchor_from()
v.set_zoom(1.0)
sublime.drain()
tick(v)
check("ib6 the h anchor across a zoom 1 -> 4 -> 1: no drift",
      h_before is not None and abs(h_zoomed - h_before) < 1e-3
      and view.x == 0.0, "h %.4f -> %.4f, x %.1f" % (h_before or -1,
                                                    h_zoomed, view.x))
v.set_zoom(2.0)                         # a page wider than the view
sublime.drain()
view.layout_extent = lambda: (16000000.0, 900000.0)     # a transient line
for _ in range(10):
    place.scroll_by(5000.0, across=True)
own = v.paper_left() + v.width + V.SIDE_SLACK - view.viewport_extent()[0]
check("ib6 the across clamp stops at PdfPane's own paper (attack D2)",
      abs(view.x - max(0.0, own)) < 0.5, "x %.1f, own %.1f" % (view.x, own))
close_all()

# ===================================================================== ib7
# Fit width, by fit_box's arithmetic at em 6.05 / 8.25 / 9.0 / 11.55 / 21:
# the layout (paper_left + paper + em + 5, + the host) inside the viewport
# with and without a host line; the paper centred in the full viewport (his
# "centred": the host's reserve on both sides); the em read at each call.
# Without a host line the layout stays clear of Sublime's horizontal bar;
# with one it may not (his decision 2026-11-22: the 2 em + 1 slack that kept
# the bar away during a search dropped). Reverts: no host reserve; the
# margin alone at em 21; the em cached; the slack back (ib7's width row).
results = []
for em in (6.05, 8.25, 9.0, 11.55, 21.0):
    v, view, _ = scene(5)
    view.em = em
    v.apply_width()
    v.apply_phantoms()
    vw = view.viewport_extent()[0]
    # The host line's width as MEASURED (rig RI-6: 30 px at Consolas 11's em
    # 8.25, 3.64 em), never the product's own constant.
    host = math.ceil(3.64 * em)
    paper = v.width
    left = v.paper_left()
    right_edge = left + paper + em + 5
    # His answer (2026-11-20): "centred" -- in the full viewport, the
    # host's reserve on both sides.
    centred = abs(left - (vw - paper) / 2.0) <= 1.0
    # Sublime draws a horizontal bar once the layout passes ~vw - (2 em +
    # 0.5) (rig 'Inline fixes (fadfd89)': vw - 16.5 at em 8.25, vw - 24.9 at
    # 11.55): at rest the layout stays inside that; with the host laid it
    # stays inside the viewport (the mark on screen), the bar allowed.
    results.append((em, paper, left,
                    right_edge <= vw - (2 * em + 0.5),
                    right_edge + host <= vw, centred))
    close_all()
check("ib7 every em: the layout clear of the bar without a host, inside "
      "the viewport with one, the paper centred in the full viewport",
      all(r[3] and r[4] and r[5] for r in results), repr(results))
# ib7's width row (his decision 2026-11-22): the fit page is the viewport
# less the host's reserve and a side, each way, and nothing more --
# vw - 2 ceil(3.75 em) - 2 side at every em, 808 at 900 px and em 8.25 (772
# with the 2 em + 1 slack a side it had from 2026-11-21). Revert: the slack
# back. The expectation is spelled out here, not read from fit_box.
widths = []
for em in (6.05, 8.25, 9.0, 11.55, 21.0):
    v, view, _ = scene(5)
    view.em = em
    vw = view.viewport_extent()[0]
    side = max(28 / 2.0, math.ceil(em + 5) + 1)
    widths.append((em, V.fit_room(view),
                   vw - 2 * math.ceil(3.75 * em) - 2 * side))
    close_all()
check("ib7 the fit page is vw - 2 host - 2 side at every em, 808 at "
      "900 px and em 8.25: no scrollbar slack",
      all(got == want for _em, got, want in widths)
      and [got for em, got, _w in widths if em == 8.25] == [808],
      repr(widths))
# (F4) a page the box cannot hold but the viewport can: centred in the full
# viewport, not left at x 4. Revert: 0 as soon as the box cannot hold it.
v, view, _ = scene(5)
v.layout.set_width(850)
v.width = 850
v.apply_phantoms()
check("ib7 (F4) an 850 px page in a 900 px view: centred, not at x 4",
      abs(v.paper_left() - (900 - 850) / 2.0) <= 1.0,
      "paper_left %d" % v.paper_left())
close_all()
v, view, _ = scene(5)
first = V.fit_room(view)
view.em = 11.55
second = V.fit_room(view)
check("ib7 the em read at each call", second < first,
      "%r -> %r" % (first, second))
close_all()

# ===================================================================== ib8
# The title detector: a host line laid -> False; no title -> False; at rest
# (paper_left + paper + em + 5) False at each em; 3 px over -> True.
# Reverts: the constant 12; the host not ignored; the em cached.
answers = []
for em in (6.05, 8.25, 11.55):
    v, view, _ = scene(5)
    view.em = em
    v.apply_width()
    v.apply_phantoms()
    rest = v.paper_left() + v.width + em + 5
    answers.append((em, v._title_overflowed(rest),
                    v._title_overflowed(rest + 3)))
    v.set_suffix(1, "qlorem")
    answers.append(("host", v._title_overflowed(rest + 40)))
    close_all()
header_settings(22, 0)
lines_of(V.header_from_settings)
v, view, _ = scene(5)
v.apply_phantoms()
no_title = v._title_overflowed(v.paper_left() + v.width + 200)
close_all()
header_settings(22, 11)
lines_of(V.header_from_settings)
check("ib8 at rest False and 3 px over True at each em; False with a host "
      "line laid and with no title",
      all(a[1:] == (False, True) for a in answers if a[0] != "host")
      and all(a[1] is False for a in answers if a[0] == "host")
      and no_title is False, repr((answers, no_title)))

# ===================================================================== ib12
# A left press in a PdfPane page view (S6 as decided, the rig's arm B2f): the
# package's mousemap binds button1 to pdf_pane_press there (test_wiring pins
# the files), which focuses the view pressed and touches neither its
# selection nor its viewport -- on the tab and on a clone. In any other view
# (only where Sublime ignores the mousemap's context) it runs Sublime's own
# drag_select with the press. Reverts: the command moving the caret; no
# forwarding elsewhere.


class FocusWindow(object):
    def __init__(self):
        self.focused = []

    def focus_view(self, view):
        self.focused.append(view.id())


v, view, clone = scene(30, clone=True)
clone.settings().set("pdf_pane_view", True)     # y_everywhere's, as dressed
window = FocusWindow()
results = []
for pressed in (view, clone):
    pressed.window = lambda w=window: w
    pressed.y = 4000.0
    before = (list(pressed.selection), pressed.viewport_position())
    ran = []
    pressed.run_command = lambda name, args=None, ran=ran: ran.append(name)
    P.PdfPanePressCommand(pressed).run(None, event={"x": 880.0, "y": 300.0})
    results.append((window.focused[-1:] == [pressed.id()],
                    (list(pressed.selection), pressed.viewport_position())
                    == before, ran))
plain = BufferView()
plain.window = lambda: window
forwarded = []
plain.run_command = lambda name, args=None: forwarded.append((name, args))
P.PdfPanePressCommand(plain).run(None, event={"x": 5, "y": 5}, by="words")
check("ib12 a press focuses the tab and a clone, moving nothing; a plain "
      "view gets Sublime's own drag_select with the press",
      results == [(True, True, []), (True, True, [])]
      and forwarded == [("drag_select", {"event": {"x": 5, "y": 5},
                                         "by": "words"})],
      repr((results, forwarded)))
close_all()

# ===================================================================== ib13
# ViewportRestore (C3): Sublime's find scrolls the host line's text into
# view, and inline that text sits at the line's BOTTOM; the restore reads
# its centring off the host page's bottom. The landing keeps the top.
# Revert: the line's top (offsets[page]).
v, view, _ = scene(30)
v.set_suffix(4, "qlorem")
place = v.tab_place
line = place.restore._current_line()
check("ib13 the restore's line is the host page's bottom",
      line == v.layout.offsets()[5] and place.host_line_y()
      == v.layout.offsets()[4], "line %r, offsets %r"
      % (line, v.layout.offsets()[4:6]))
close_all()

# ===================================================================== ib15
# The gap's floor: at the smallest gap a Page Down x5 and a reopen x3 land
# on their pages though Sublime rounds the y it is given down to a pixel
# (with no gap the page's top is ~1/n past the line's, and the rounding lands
# on the page above). Revert: the floor 0.
header_settings(0, 11)
lines_of(V.header_from_settings)
v, view, _ = scene(120)
view.floors = True
place = v.tab_place
landed = []
for _ in range(5):
    place.step_page(1)
    sublime.drain()
    landed.append(v.layout.anchor_from(view.y)[0])
for page in (37, 81, 113):
    place.set_viewport_y(v.layout.page_top(page))
    landed.append(v.layout.anchor_from(view.y)[0])
check("ib15 at the floor gap (%d): Page Down x5 and a reopen x3 on their "
      "pages" % V.current_header()[0],
      landed == [1, 2, 3, 4, 5, 37, 81, 113], repr(landed))
close_all()
header_settings(22, 11)
lines_of(V.header_from_settings)

print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)

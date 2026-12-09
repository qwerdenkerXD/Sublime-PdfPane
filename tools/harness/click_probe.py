"""Probe: a press on a page, told where it landed.

M8's first piece. Before it, an anchor could only say *that* it had been
pressed, so every distinguishable place on a page needed an anchor of its
own carrying an index -- 76 to 103 of them, none allowed to touch its
neighbour. A `subl:` link runs a command, a command with `want_event()` is
handed `{'button', 'modifier_keys', 'x', 'y'}`, and identity moves from the
anchor to the coordinates.

What that buys, and what this holds to its contract:

  * a press converts to a page and a point in stext units, through
    `Layout.point_pt` -- the arithmetic `tests/test_layout.py` checks
    against its inverse, here against a real document's geometry;
  * a press in the GAP between two spans still finds a line, which no drawn
    target could do without stealing its neighbour's clicks;
  * a press on blank paper finds nothing and says so, rather than snapping
    onto the nearest line and answering confidently about a place the
    reader did not press;
  * a press focuses the pane whatever else it does -- with no page-sized
    anchor left, the text is what carries click-to-focus, so a press that
    lands on nothing must still focus;
  * the document's own links are hit-tested in Python, so the emission-order
    rule that used to decide overlap is not needed.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 click_probe.py
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import PdfPane.core.viewer as V
import PdfPane.core.pdfpane as P
from PdfPane.core.layout import Layout
from PdfPane.core.renderer import PageLink, detect_backend

HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(os.path.realpath(os.path.join(HERE, "PdfPane")),
                   "tests", "fixtures", "synctex")
PDF = os.path.join(FIX, "main.pdf")

WIDTH = 800
HEADER = 30.0           # the tab strip: window y - HEADER + scroll = layout y
FAILURES = []


def check(label, ok, detail=""):
    print("%-58s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAILURES.append(label)


class FakeView(sublime.ViewPhantoms):  # the buffer's phantoms (harness)
    def line_height(self): return 18.0      # what round 18 measured at
    def __init__(self):
        self._status = {}
        self._settings = sublime._Settings()
        self.window_ = FakeWindow()
        self.scroll = 0.0

    def id(self): return 1
    # Its own buffer: inverse search's open_source asks which sheet shows
    # the PDF (084 review F1).
    def buffer_id(self): return 1
    def is_valid(self): return True
    def window(self): return self.window_
    def viewport_position(self): return (0.0, self.scroll)
    def em_width(self): return 8.25  # the shield's 11 (Consolas, rig RI-4)
    def viewport_extent(self): return (float(WIDTH) + 40, 900.0)
    def set_viewport_position(self, pos, animate=True): self.scroll = pos[1]
    def text_point(self, row, col): return row
    def set_status(self, k, v): self._status[k] = v
    def erase_status(self, k): self._status.pop(k, None)
    def settings(self): return self._settings
    def style(self): return {"background": "#303841", "foreground": "#d8dee9"}
    def size(self): return 0

    def window_to_layout(self, point):
        """Sublime's own conversion, as measured in the editor: a press at
        (563.5, 333.5) with the viewport at layout y 18700.0 converted to
        (220.5, 18999.5). The difference is the chrome above the buffer."""
        x, y = point
        return (float(x), float(y) - HEADER + self.scroll)


class FakeWindow:
    def __init__(self):
        self.opened = []
        self.focused = []

    def open_file(self, spec, flags=0, group=-1): self.opened.append(spec)
    def views(self, include_transient=False): return []
    # It lists no views, so no file is open in it (open_source asks before
    # open_file: with the PDF alone selected the source joins beside it).
    def find_open_file(self, name): return None
    def focus_view(self, view): self.focused.append(view)
    # One group, its view the probe's one, which is selected (as in Sublime,
    # where the active view's sheet is always among the selected).
    def num_groups(self): return 1
    def active_group(self): return 0
    def active_view_in_group(self, group): return view
    def selected_sheets_in_group(self, group): return [FakeSheet()]


class FakeSheet:
    """The probe's one view's sheet."""
    def view(self): return view


#: What clicked() named for each press: the probe's view every time, so
#: no press passes through pressed()'s fallback to the command's own view
#: (triage 076: the presses lay below the 900 px pane, which no real press
#: can, and only that fallback placed them).
CLICKED = []


def press(x_layout, y_layout, modifiers=None, button=1, **kw):
    """Run the real command over a synthetic event, in window coordinates,
    at a point the pane shows: a point below or above it is scrolled to
    first, 300 px down the pane, as the reader scrolls to what he presses."""
    height = view.viewport_extent()[1]
    if not view.scroll <= float(y_layout) < view.scroll + height:
        view.scroll = max(0.0, float(y_layout) - 300.0)
    event = {"button": button,
             "modifier_keys": modifiers or {},
             "x": float(x_layout),
             "y": float(y_layout) + HEADER - view.scroll}
    command = P.PdfPanePageClickCommand(view)
    CLICKED.append(command.clicked(event))
    command.run(None, event, **kw)


def wait_for(predicate, rounds=200):
    for _ in range(rounds):
        sublime.drain()
        if predicate():
            return True
        time.sleep(0.02)
    return False


backend = detect_backend("mupdf")
view = FakeView()
view.settings().set("pdf_pane", True)
v = V.Viewer(view, PDF, backend)
V.VIEWERS[view.id()] = v
v.layout = Layout(backend.geometry(PDF), chrome=24.0)
v.layout.set_width(WIDTH)
v.width = WIDTH
v.tab_place.visible = (0, 2)
v._ranges = [v.tab_place.visible]
# The pages drawn, as every open draws them before a press can reach one:
# since the drawn window (2026-12-02) a press on a page not drawn is refused.
# The buffer one line per page, as write_buffer leaves it.
view.size = lambda: v.n_pages() - 1
v.apply_phantoms()

# ----------------------------------------------------------------------
# 1. window -> layout -> page -> stext points
# ----------------------------------------------------------------------
seen = []
real_click = v.click


def spy(x, y, modifiers=None, button=1, action="auto", clone=None):
    seen.append((x, y, dict(modifiers or {}), button, clone))
    return real_click(x, y, modifiers, button, action, clone)


v.click = spy

top_of_page_2 = v.layout.offsets()[1] + v.layout.chrome
press(120.0, top_of_page_2 + 40.0)
check("the command reaches the viewer", len(seen) == 1, str(seen[-1:]))
check("with the press converted out of window space",
      seen and seen[-1][0] == 120.0
      and abs(seen[-1][1] - (top_of_page_2 + 40.0)) < 1e-6,
      str(seen[-1][:2]) if seen else "")

# The same press at a different scroll position must name the same page:
# that is the whole of "x/y are window coordinates".
view.scroll = v.layout.offsets()[1]
del seen[:]
press(120.0, top_of_page_2 + 40.0)
check("and the answer does not move when the page is scrolled",
      seen and abs(seen[-1][1] - (top_of_page_2 + 40.0)) < 1e-6,
      str(seen[-1][:2]) if seen else "")
view.scroll = 0.0
v.click = real_click

check("the point lands on the page the reader pressed",
      v.layout.point_pt(120.0, top_of_page_2 + 40.0)[0] == 1,
      str(v.layout.point_pt(120.0, top_of_page_2 + 40.0)))
check("and off the pages is not a page",
      v.layout.point_pt(120.0, v.layout.offsets()[1] + 1.0) is None)

# ----------------------------------------------------------------------
# 2. a press focuses the pane, whatever else it does
# ----------------------------------------------------------------------
del view.window_.focused[:]
press(120.0, v.layout.offsets()[1] + 1.0)          # in the chrome: no page
check("a press that lands on nothing still focuses the pane",
      view.window_.focused == [view], str(view.window_.focused))
del view.window_.focused[:]
P.PdfPanePageClickCommand(view).run(None, None)
check("and so does one that arrives with no event at all",
      view.window_.focused == [view])

# ----------------------------------------------------------------------
# 3. the document's own links, hit-tested rather than emitted in order
# ----------------------------------------------------------------------
v.links_by_page = {1: [PageLink(1, (100.0, 100.0, 200.0, 120.0), 2, None),
                       PageLink(1, (150.0, 105.0, 160.0, 115.0), 0, None)]}
check("a point inside a link finds it", v._link_at(1, 110.0, 110.0) == 0)
check("the later of two overlapping links wins",
      v._link_at(1, 155.0, 110.0) == 1)
check("a point beside a link finds nothing -- links do not snap",
      v._link_at(1, 210.0, 110.0) is None)
check("and neither does one a whole line away",
      v._link_at(1, 155.0, 140.0) is None)

went = []
v.tab_place.goto = lambda page, **how: went.append(page)
scale = v.layout.page_size(1)[0] / v.layout.boxes[1].w_pt
press(110.0 * scale + v.paper_left(), top_of_page_2 + 110.0 * scale)
check("a press on a link follows it", went == [3], str(went))
del went[:]
press(210.0 * scale + v.paper_left(), top_of_page_2 + 110.0 * scale)
check("a press beside it does not", went == [], str(went))
v.links_by_page = {}

# ----------------------------------------------------------------------
# 4. ctrl+shift: inverse search, at a point, with snapping
# ----------------------------------------------------------------------
# The index is what a press is resolved against, and nothing is drawn for
# it: no anchors over the text, no mode to enter.
v.find_sidecar()
v.prepare_sync()
wait_for(lambda: v.index_state != "absent")
for _ in range(120):
    with v.text_cond:
        v._text_wake = True
        v.text_cond.notify()
    time.sleep(0.01)
    sublime.drain()
check("the index arrived", bool(v.line_boxes),
      "pages=%s" % sorted(v.line_boxes))

boxes = v.line_boxes[1]
x0, y0, x1, y1 = boxes[0:4]
CTRL_SHIFT = {"ctrl": True, "shift": True}


def press_pt(x_pt, y_pt, modifiers=None, **kw):
    """Press a point given in stext units on page 2.

    The centring pad has to go back ON here -- the viewer shifts the page
    image and every band by it, and point_pt takes it off again. Without it
    every press in this probe landed a few points to the left of where it
    said it did, and the inverse-search checks passed anyway because
    span_at snapped them back onto the line.
    """
    press(x_pt * scale + v.paper_left(), top_of_page_2 + y_pt * scale,
          modifiers, **kw)


del view.window_.opened[:]
press_pt((x0 + x1) / 2.0, (y0 + y1) / 2.0, CTRL_SHIFT)
check("ctrl+shift on a line asks synctex",
      wait_for(lambda: bool(view.window_.opened)),
      str(view.window_.opened))
check("and opens the source it came from",
      view.window_.opened and ".tex:" in view.window_.opened[0],
      str(view.window_.opened[:1]))

# The gap between two spans: dead to a drawn target, live to a point.
import PdfPane.core.pdftext as pdftext
rows = sorted({(boxes[k * 4 + 1], boxes[k * 4 + 3])
               for k in range(len(boxes) // 4)})
gap = None
for (_a_top, a_bottom), (b_top, _b_bottom) in zip(rows, rows[1:]):
    if 0.5 < b_top - a_bottom < 12.0:
        gap = (a_bottom + b_top) / 2.0
        break
check("the fixture has a gap between two rows to press", gap is not None,
      "%.2f pt" % gap if gap is not None else "")
if gap is not None:
    check("a press in it still finds a line",
          pdftext.span_at(boxes, (x0 + x1) / 2.0, gap) is not None)

# Blank paper is not a line, and must not be snapped onto one.
del view.window_.opened[:]
view._status.pop("pdfpane_sync", None)
press_pt((x0 + x1) / 2.0, v.layout.boxes[1].h_pt - 2.0, CTRL_SHIFT)
sublime.drain()
check("a press on blank paper says so instead of guessing",
      "no text there" in (view._status.get("pdfpane_sync") or ""),
      view._status.get("pdfpane_sync"))
check("and asks synctex nothing", not view.window_.opened,
      str(view.window_.opened))

# A plain press is not inverse search: today's gesture is unchanged.
del view.window_.opened[:]
press_pt((x0 + x1) / 2.0, (y0 + y1) / 2.0)
sublime.drain()
time.sleep(0.2)
sublime.drain()
check("a plain press does not teleport the editor", not view.window_.opened,
      str(view.window_.opened))

# ----------------------------------------------------------------------
# 5. the anchors themselves: shaped like the content, carrying no identity
# ----------------------------------------------------------------------
# A page showing the placeholder has no glyphs under the pointer and gets
# no anchors, which is the gate that keeps this affordable -- so the page
# has to have a raster before there is anything to look at.
v.cache[1] = v.placeholder
v._html.pop(1, None)
w1, h1 = v.layout.page_size(1)


def anchors_of(page, w, h):
    """Every anchor a page draws, as (band, title).

    Since the deletions there is only one kind -- the document's own links.
    Nothing else on a page is an anchor, which is what makes the pointer
    mean something: a hand is a link and nothing else is.
    """
    bands, hrefs, titles = v.page_bands(page, w, h)
    return [(b, t) for b, href, t in zip(bands, hrefs, titles)
            if href == V.CLICK_HREF]


drawn = anchors_of(1, w1, h1)
check("a page with no links draws no anchor at all", not drawn,
      "%d" % len(drawn))

# The text is still INDEXED -- that is what a press is resolved against --
# and the distinction is the whole of M8: the spans decide what a press
# means, and nothing has to be drawn for them.
check("while the text under it is fully indexed",
      len(v.line_boxes.get(1, ())) // 4 > 1,
      "%d spans known, %d anchors drawn"
      % (len(v.line_boxes.get(1, ())) // 4, len(drawn)))

v.links_by_page = {1: [PageLink(1, (100.0, 100.0, 200.0, 120.0), 2, None)]}
v._html.pop(1, None)
with_link = anchors_of(1, w1, h1)
check("a link is the only anchor a page ever gets", len(with_link) == 1,
      "%d" % len(with_link))
check("and it is the link's own rectangle, not the page",
      with_link and with_link[0][0][2] < w1 and with_link[0][0][3] < h1,
      str(with_link[0][0][:4]) if with_link else "")
v.links_by_page = {}
v._html.pop(1, None)

# A tooltip has to be REACHABLE, which is a different question from being
# present. Emission order is retired for presses -- the coordinates decide
# -- but a tooltip belongs to whichever element the pointer is over, so
# where two anchors overlap the later one wins. Only links overlap now, and
# the rule is the same one the sort has always applied.
row0 = (v.line_boxes[1][0], v.line_boxes[1][1],
        v.line_boxes[1][2], v.line_boxes[1][3])
v.links_by_page = {1: [PageLink(1, (60.0, 40.0, 300.0, 60.0), 2, None),
                       PageLink(1, (70.0, 44.0, 120.0, 56.0), 0, None)]}
v._html.pop(1, None)
labels = [t for _b, t in anchors_of(1, w1, h1)]
check("of two overlapping links the smaller is written later",
      labels == ["Go to page 3", "Go to page 1"], str(labels))
v.links_by_page = {}
v._html.pop(1, None)

# ----------------------------------------------------------------------
# 6. what a MOUSE BINDING asks for, which is not read off the modifiers
# ----------------------------------------------------------------------
# A mousemap is the one caller that reaches the viewer without an anchor:
# button 2 over a phantom fires one, with coordinates, where button 1 is
# taken by minihtml whether or not a link is under the pointer. So a bound
# gesture can act on a point the page draws nothing for -- no anchor, and
# therefore no hand.
mid_x = (x0 + x1) / 2.0
mid_y = (y0 + y1) / 2.0

del view.window_.opened[:]
press_pt(mid_x, mid_y)                       # no modifiers, no action
sublime.drain()
time.sleep(0.2)
sublime.drain()
check("a plain press on paper asks synctex nothing", not view.window_.opened,
      str(view.window_.opened))

del view.window_.opened[:]
press_pt(mid_x, mid_y, button=2, action="source")
check("but action=source does, with no modifier held",
      wait_for(lambda: bool(view.window_.opened)),
      str(view.window_.opened[:1]))

# On a LINK, where "focus" and "auto" visibly differ: auto follows it.
# Anywhere else the two agree, and a check that cannot tell them apart
# passes with the parameter removed -- which is what the first version of
# this one did.
v.links_by_page = {1: [PageLink(1, (row0[0], row0[1], row0[2], row0[3]),
                                2, None)]}
v._html.pop(1, None)
del went[:]
del view.window_.focused[:]
press_pt(mid_x, mid_y, button=2, action="focus")
sublime.drain()
check("action=focus focuses and stops, even on a link",
      view.window_.focused == [view] and not went,
      "focused=%d, followed=%s" % (len(view.window_.focused), went))
del went[:]
press_pt(mid_x, mid_y, button=2)
check("where the same press on auto follows it", went == [3], str(went))
v.links_by_page = {}
v._html.pop(1, None)

# A typo in someone's mousemap is otherwise silent: the gesture would
# quietly do the default thing for the life of the binding.
view._status.pop("pdfpane_err", None)
press_pt(mid_x, mid_y, button=2, action="sauce")
check("an unknown action says so instead of guessing",
      "unknown click action" in (view._status.get("pdfpane_err") or ""),
      view._status.get("pdfpane_err"))

# ----------------------------------------------------------------------
# 6. the row geometry is kept for EVERY document, not only SyncTeX ones
# ----------------------------------------------------------------------
# It used to be filled only when inverse search could run, because inverse
# search was the only thing that asked. The right-click menu asks now --
# `text_near` is how the Copy entries tell text from blank paper -- and a
# cache that exists only on a LaTeX build would give one menu on his thesis
# and another on every other PDF. That is the failure copy_unit_at's own
# docstring warned about when it declined to use this cache.
#
# Forcing sync_usable False on THIS viewer is the faithful way to ask: it
# is exactly what an ordinary PDF is, and the fixture keeps its geometry.
was_usable = v.sync_usable
v.sync_usable = lambda: False
v.line_boxes = {}
v.index_state = "absent"
# start() calls this for every document now, which is the point: a PDF
# with no sidecar could not gate its own menu, because the boxes the gate
# reads were only ever built where inverse search could run.
v.start_index()
for _ in range(120):
    with v.text_cond:
        v._text_wake = True
        v.text_cond.notify()
    time.sleep(0.01)
    sublime.drain()
check("a document with no inverse search still keeps its row geometry",
      bool(v.line_boxes), "pages=%s" % sorted(v.line_boxes))

plain = v.line_boxes.get(1)
check("and page 2 is among them", bool(plain))
if plain:
    px0, py0, px1, py1 = plain[0:4]
    check("text_near says yes in the middle of a row",
          v.text_near(1, (px0 + px1) / 2.0, (py0 + py1) / 2.0) is True)
    check("and no on blank paper, which is what hides the Copy entries",
          v.text_near(1, (px0 + px1) / 2.0,
                      v.layout.boxes[1].h_pt - 2.0) is False)
check("and NONE for a page not indexed yet, so the entries stay shown",
      v.text_near(9999, 10.0, 10.0) is None)
# A page that WAS indexed and holds no text -- a scan, a full-page figure
# -- is the one case where the answer is most certainly no. It stores an
# empty array, and `not boxes` read that as "not indexed yet".
import array as _array
v.line_boxes[7] = _array.array("f", [])
check("but FALSE for an indexed page with no text at all -- a scan",
      v.text_near(7, 10.0, 10.0) is False)
v.line_boxes.pop(7, None)
v.sync_usable = was_usable

check("every press lay inside the pane: clicked() named the view, never "
      "the fallback", CLICKED and all(found is view for found in CLICKED),
      "%d presses, %d placed" % (len(CLICKED),
                                 sum(found is view for found in CLICKED)))

print()
if FAILURES:
    print("FAILED: " + ", ".join(FAILURES))
    sys.exit(1)
print("click_probe: all checks passed")

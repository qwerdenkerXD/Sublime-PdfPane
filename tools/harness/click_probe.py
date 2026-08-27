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
import PdfPane.viewer as V
import PdfPane.pdfpane as P
from PdfPane.layout import Layout
from PdfPane.renderer import PageLink, detect_backend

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


class FakeView:
    def __init__(self):
        self._status = {}
        self._settings = sublime._Settings()
        self.window_ = FakeWindow()
        self.scroll = 0.0

    def id(self): return 1
    def is_valid(self): return True
    def window(self): return self.window_
    def viewport_position(self): return (0.0, self.scroll)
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
    def views(self): return []
    def focus_view(self, view): self.focused.append(view)


def press(x_layout, y_layout, modifiers=None, button=1, **kw):
    """Run the real command over a synthetic event, in window coordinates."""
    event = {"button": button,
             "modifier_keys": modifiers or {},
             "x": float(x_layout),
             "y": float(y_layout) + HEADER - view.scroll}
    P.PdfPanePageClickCommand(view).run(None, event, **kw)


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
v.visible = (0, 2)

# ----------------------------------------------------------------------
# 1. window -> layout -> page -> stext points
# ----------------------------------------------------------------------
seen = []
real_click = v.click


def spy(x, y, modifiers=None, button=1, action="auto"):
    seen.append((x, y, dict(modifiers or {}), button))
    return real_click(x, y, modifiers, button, action)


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
v.goto = lambda page: went.append(page)
scale = v.layout.page_size(1)[0] / v.layout.boxes[1].w_pt
press(110.0 * scale + v._pad, top_of_page_2 + 110.0 * scale)
check("a press on a link follows it", went == [3], str(went))
del went[:]
press(210.0 * scale + v._pad, top_of_page_2 + 110.0 * scale)
check("a press beside it does not", went == [], str(went))
v.links_by_page = {}

# ----------------------------------------------------------------------
# 4. ctrl+shift: inverse search, at a point, with snapping
# ----------------------------------------------------------------------
# start_index() directly, not arm_hotspots(): the arming machine is what M8
# deletes, and a probe for the new path must not be propped up by it.
v.find_sidecar()
v.start_index()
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
    press(x_pt * scale + v._pad, top_of_page_2 + y_pt * scale,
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
import PdfPane.pdftext as pdftext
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
    """(row anchors, full-height anchors) -- the second is the focus strip.

    The strip is the one anchor that runs the height of the paper, so it is
    told apart by shape rather than by its target: every anchor carries the
    same href, which is the point of M8.
    """
    bands, hrefs, titles = v.page_bands(page, w, h)
    both = [(b, t) for b, href, t in zip(bands, hrefs, titles)
            if href == V.CLICK_HREF]
    return ([x for x in both if x[0][3] < h], [x for x in both if x[0][3] >= h])


# Inert until armed: the text is arrow-by-default, like paper.
rows_before, strip_before = anchors_of(1, w1, h1)
check("an unarmed page has no anchors over its text", not rows_before,
      "%d" % len(rows_before))
check("but it has the focus strip, so a press still focuses the pane",
      len(strip_before) == 1, "%d full-height anchors" % len(strip_before))
check("the strip is a sliver, not the sheet",
      strip_before and strip_before[0][0][2] < w1 / 8.0,
      "%d px of %d" % (strip_before[0][0][2] if strip_before else -1, w1))
check("and it says what it is for",
      strip_before and strip_before[0][1] == "Click to focus this pane",
      str(strip_before[0][1]) if strip_before else "")

v.arm_click()
v._html.pop(1, None)
anchors, page_sized = anchors_of(1, w1, h1)
check("arming puts anchors on the text", bool(anchors), "%d" % len(anchors))
rows_known = len(v.row_boxes.get(1, ())) // 4
spans_known = len(v.line_boxes.get(1, ())) // 4
check("one per row, and every one carries the same href",
      len(anchors) == rows_known,
      "%d anchors, %d rows known" % (len(anchors), rows_known))
check("and the only full-height anchor is still the strip",
      len(page_sized) == 1, "%d" % len(page_sized))
# One per ROW, not one per span: the spans are what a press is resolved
# against, the rows are what it is drawn on. Equality above and inequality
# here is the whole distinction -- if the anchors were built from the spans
# the first check would count spans_known instead.
check("which is one per row a reader sees, not one per span",
      rows_known < spans_known, "%d rows, %d spans"
      % (rows_known, spans_known))
tops = [b[1] for b, _t in anchors]
check("and they are emitted top to bottom", tops == sorted(tops),
      "%s..." % tops[:5])

# Padded, which the per-span targets could not be: a fatter rectangle used
# to eat its neighbour's clicks, because the anchor WAS the answer. These
# carry no answer, so two of them meeting costs nothing and closes the gap
# a press would otherwise fall into.
scale_px = w1 / v.layout.boxes[1].w_pt
rows = v.row_boxes[1]
row_h = [(rows[k * 4 + 3] - rows[k * 4 + 1]) for k in range(rows_known)]
drawn_h = sorted(b[3] for b, _t in anchors)  # rows only; the strip is out
check("the anchors are padded past the rows they follow",
      drawn_h and min(drawn_h) > min(row_h) * scale_px,
      "smallest row %.1f px, smallest anchor %d px"
      % (min(row_h) * scale_px, min(drawn_h)))

# A link's tooltip: a phantom has no hover, so this is the only preview a
# reader gets before following one.
v.links_by_page = {1: [PageLink(1, (100.0, 100.0, 200.0, 120.0), 2, None),
                       PageLink(1, (100.0, 140.0, 200.0, 160.0), None,
                                "https://example.org/a")]}
v._html.pop(1, None)
_b, hrefs2, titles2 = v.page_bands(1, w1, h1)
labels = [t for t in titles2 if t]
check("a link says where it goes", "Go to page 3" in labels,
      str([t for t in labels if t.startswith(("Go to", "http"))]))
check("and an external one says the address",
      "https://example.org/a" in labels,
      str([t for t in labels if t.startswith(("Go to", "http"))]))
check("the tooltip survives into the html",
      'title="Go to page 3"' in v.html(1))
# On the ANCHOR, not on the image it wraps. Measured in a real tab: a title
# on an <img> inside an <a> raised no tooltip, where 16D's title on a bare
# <img> and on an <a> both did. Section 16G holds all four placements.
check("and it is on the anchor, where a tooltip survives being wrapped",
      '<a href="%s" title="Go to page 3">' % V.CLICK_HREF in v.html(1))
# And the tooltip has to be REACHABLE, which is a different question from
# being present. Emission order is retired for presses -- the coordinates
# decide -- but a tooltip belongs to whichever element the pointer is over,
# so where a row and a link overlap the later one still wins. A hyperref box
# reaches a little above the text it marks, which put the link BEFORE its
# row, the row after it, and the row's title is None: link tooltips were
# dead on exactly the documents that have rows.
rows_p1 = v.row_boxes[1]
row0 = (rows_p1[0], rows_p1[1], rows_p1[2], rows_p1[3])
for dy, label in ((0.0, "level with its row"),
                  (-2.0, "2 pt above its row"),
                  (2.0, "2 pt below its row")):
    v.links_by_page = {1: [PageLink(1, (row0[0] + 2.0, row0[1] + dy,
                                        row0[0] + 30.0, row0[3]), 2, None)]}
    v._html.pop(1, None)
    bands, hrefs, titles = v.page_bands(1, w1, h1)
    drawn = [(b, t) for b, href, t in zip(bands, hrefs, titles)
             if href == V.CLICK_HREF]
    # Every anchor carries the same href, so the link is found by its
    # label -- and what matters is that it is written AFTER every anchor
    # covering the same pixels, because the later one takes the pointer.
    link_i = [i for i, (_b, t) in enumerate(drawn) if t == "Go to page 3"]
    cx = sum(b[0] + b[2] / 2.0 for b, t in drawn if t == "Go to page 3")
    cy = sum(b[1] + b[3] / 2.0 for b, t in drawn if t == "Go to page 3")
    covering = [i for i, (b, t) in enumerate(drawn)
                if t != "Go to page 3"
                and b[0] <= cx <= b[0] + b[2] and b[1] <= cy <= b[1] + b[3]]
    check("a link %s is written after every anchor over it" % label,
          len(link_i) == 1 and all(link_i[0] > i for i in covering),
          "link at %s, covered by %s of %d" % (link_i, covering, len(drawn)))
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

# While armed, a plain press still means what it has meant since M4 -- the
# bridge that keeps that gesture alive until the arming machine goes.
del view.window_.opened[:]
press_pt(mid_x, mid_y)
check("a plain press on an ARMED page opens the source",
      wait_for(lambda: bool(view.window_.opened)),
      str(view.window_.opened[:1]))
check("and one press disarms the page", not v.sync_armed)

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

print()
if FAILURES:
    print("FAILED: " + ", ".join(FAILURES))
    sys.exit(1)
print("click_probe: all checks passed")

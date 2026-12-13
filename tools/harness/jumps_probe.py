"""Precise jumps in the viewer and the panel (design rev 2.1,
~/.claude-scratch/pdfpane/precise-jumps/design.md §3-§5): rows L1-L13,
S1, S3-S6, S10, S12-S17, T9. The reads and the pure lookups are
tests/test_jumps.py's.

Against the real viewer.py and the real MuPDF backend, on outline.pdf and
the generated tests/fixtures/dest_cases.py files, written to a folder whose
name has a space. Each label begins with its row; each row's revert is in
its comment.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 jumps_probe.py
"""
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
from buffer_view import BufferView, RealPhantom, LAID
import PdfPane.core.viewer as V
import PdfPane.core.pdfpane as P
import PdfPane.core.renderer as R

sublime.Phantom = RealPhantom
FIX = os.path.join(os.path.realpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "PdfPane")), "tests",
    "fixtures")
sys.path.insert(0, FIX)
import dest_cases                       # noqa: E402

ROOT = tempfile.mkdtemp(prefix="jumps probe ")
CASES = dest_cases.write_all(ROOT)
OUTLINE = os.path.join(ROOT, "outline.pdf")
shutil.copy(os.path.join(FIX, "outline.pdf"), OUTLINE)
VERIFY = os.path.join(ROOT, "verify.pdf")
shutil.copy(os.path.join(FIX, "verify.pdf"), VERIFY)
FAIL = []
V.REBUILD_LINE_S = 600.0
REAL = R.detect_backend("mupdf")
M = V.JUMP_MARGIN_PT


def check(label, ok, detail=""):
    print("%-72s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


def settle(until, timeout=30.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        sublime.drain()
        if until():
            return True
        time.sleep(0.01)
    sublime.drain()
    return until()


def pump(seconds=0.3):
    deadline = time.time() + seconds
    while time.time() < deadline:
        sublime.drain()
        time.sleep(0.01)


class Tab(BufferView):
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
    def is_dirty(self): return False
    def assign_syntax(self, syntax): pass


def open_tab(path):
    view = Tab(path)
    view.extent = LAID
    view.settings().set("pdf_pane", True)
    view.settings().set("pdf_pane_path", path)
    view.settings().set("pdf_pane_view", True)
    sublime.made(view)
    v = V.Viewer(view, path, REAL)
    V.VIEWERS[view.id()] = v
    v.start()
    if not settle(lambda: v.layout is not None):
        raise RuntimeError("load: %s" % path)
    settle(lambda: v.outline_state not in ("absent", "reading"), 10)
    settle(lambda: v.links_state == "ready", 10) if v.links_state != "absent" \
        else None
    pump(0.3)
    return view, v


def top(v, view=None):
    return (view or v.view).viewport_position()[1]


def entry(v, title):
    return next((at, e) for at, e in enumerate(v.outline) if e[1] == title)


def outline_jump(v, title, place=None):
    at, e = entry(v, title)
    (place or v.tab_place).goto(e[2], spot=e[3], how=V.OUTLINE_JUMP,
                                section=("entry", at, v.outline_pair))
    sublime.drain()
    return e


def bar_section(v, place=None):
    """What the bar names for `place` after a poll's reading of it."""
    place = place or v.tab_place
    place.last_position = place.view.viewport_position()
    place.last_anchor = v.layout.anchor_from(place.to_layout(
        place.last_position[1]))
    place.read_visible()
    at, (entries, _gaps) = v.bar_section_index(place)
    return entries[at][1] if at is not None else None


def expect_outline_top(v, e):
    """The Layout y an outline jump to `e` writes (L1's rule)."""
    i, y = e[2] - 1, e[3][1]
    t = v.layout.page_top(i)
    if y > M:
        t = max(t, v.layout.y_at(i, y - M))
    return min(t, v.tab_place.bottom())


# ------------------------------------------------------------- L1-L6

view, v = open_tab(OUTLINE)
p = v.tab_place
e = outline_jump(v, "Alpha One")
# Revert: goto ignores `spot` (the page's top, 0.0).
check("L1 an outline jump: its line 8 pt under the view's top",
      abs(top(v) - expect_outline_top(v, e)) < 0.01 and top(v) > 100,
      "%.2f vs %.2f" % (top(v), expect_outline_top(v, e)))
# L2: y <= 8 pt -> page_top; page 1's is 0.0. Revert: rev 1.1's floor
# (max(page_top, y_at(i, y - 8))), which lands inside page 1's header.
p.goto(1, spot=(None, 5.0), how=V.OUTLINE_JUMP)
at1 = top(v)
p.goto(2, spot=(None, 5.0), how=V.OUTLINE_JUMP)
check("L2 an outline target within 8 pt of the top: page_top exactly "
      "(page 1: 0.0)", at1 == 0.0
      and abs(top(v) - v.layout.page_top(1)) < 0.01, "%r %r" % (at1, top(v)))
# L3: the last screenful -> bottom(). Revert: drop the cap.
p.goto(3, spot=(None, 700.0), how=V.OUTLINE_JUMP)
out_y, bottom = top(v), p.bottom()
out_stored = p.last_position[1]
p.goto(3, spot=(None, 700.0), how=V.LINK_JUMP)
check("L3 a target in the last screenful: the view at bottom() (outline "
      "and link), the stored place reachable",
      abs(out_y - bottom) < 0.01 and abs(top(v) - bottom) < 0.01
      and abs(out_stored - bottom) < 0.01
      and abs(p.last_position[1] - bottom) < 0.01,
      "%.1f %.1f %.1f" % (out_y, top(v), bottom))
# L4: a link: its target a third down. Revert: the outline rule for links.
p.goto(2, spot=(None, 300.0), how=V.LINK_JUMP)
want = p.from_layout(v.layout.y_at(1, 300.0)) - p.viewport_extent()[1] / 3.0
check("L4 a link: its target a third down the view",
      abs(top(v) - want) < 0.01, "%.2f vs %.2f" % (top(v), want))
# L4b: a link within 8 pt of the top -> the page-top jump. Revert: drop
# the y <= JUMP_MARGIN_PT test for links (a third down shows page 1).
p.goto(2, spot=(None, 5.0), how=V.LINK_JUMP)
check("L4b a link to its page's very top: the page-top jump",
      abs(top(v) - v.layout.page_top(1)) < 0.01, "%.2f" % top(v))
# L5: y >= h - 8 pt (mupdf's clamp of a top below the page) -> page top.
# Revert: drop the guard.
h_pt = v.layout.boxes[1].h_pt
p.goto(2, spot=(None, h_pt), how=V.OUTLINE_JUMP)
check("L5 a target at its page's bottom edge (the clamp): page top",
      abs(top(v) - v.layout.page_top(1)) < 0.01, "%.2f" % top(v))

# L6: across, on a zoomed page. Revert: the span to the paper's right edge.
v.set_zoom(2.5)
settle(lambda: v.layout.page_size(0)[0] > 1500, 10)
pump(0.5)
w = v.layout.page_size(0)[0]
scale = w / v.layout.boxes[0].w_pt
left = v.paper_left()
view.x = w / 2.0
p.goto(1, spot=(124.8, 300.0), how=V.LINK_JUMP)
flush = abs(view.x - (left + 124.8 * scale)) < 0.5
view.x = left + 100.0 * scale
p.goto(1, spot=(124.8, 300.0), how=V.LINK_JUMP)
kept = abs(view.x - (left + 100.0 * scale)) < 0.5
view.x = w / 2.0
p.goto(1, spot=(124.8, None), how=V.LINK_JUMP)
fitv = abs(view.x - (left + 124.8 * scale)) < 0.5
check("L6 across on a zoomed page: a target left of the view flush, one in "
      "sight not moved, FitV's x used", flush and kept and fitv,
      repr((flush, kept, fitv, view.x)))
v.set_zoom(1.0)
settle(lambda: v.layout.page_size(0)[0] < 1000, 10)
pump(0.5)
view.x = 0.0
p.goto(1, spot=(124.8, 300.0), how=V.LINK_JUMP)
check("L6 ... a page the view holds keeps the reader's x", view.x == 0.0,
      repr(view.x))

# ------------------------------------------------------------- the bar

# S1: the reading line moved down page 3 in 1 pt steps (page 1's top is the
# document's: its line starts a third down, past Alpha). Revert: the bar by
# the page's last entry (Gamma One A i throughout).
y_of = {x[1]: x[3][1] for x in v.outline}
p.landed = None
switches = []
last = None
height = p.viewport_extent()[1]
for y_pt in range(60, 300):
    line = v.layout.y_at(2, float(y_pt))
    view.y = line - height / 3.0 - p.BAND_SLACK
    name = bar_section(v)
    if name != last:
        switches.append((y_pt, name))
        last = name
want = ["Beta One", "Gamma", "Gamma One", "Gamma One A", "Gamma One A i"]
got = [n for _y, n in switches]
exact = all(abs(y - y_of[n]) <= 1.0 for y, n in switches[1:])
check("S1 the bar's section switches as each heading reaches the line a "
      "third down", got[-len(want):] == want and exact, repr(switches))

# S3: an outline jump with the next heading inside the top third: held.
# Revert: drop the hold (held_landing None).
e = outline_jump(v, "Alpha One")
held = bar_section(v)
view.y += 3.0
moved = bar_section(v)
check("S3 an outline jump names the entry picked while held; a 3 px scroll "
      "names the reading line's", held == "Alpha One" and moved != "Alpha One",
      repr((held, moved)))

# S4: a link landing, the hold cleared, read back 1 px above the write.
# Revert: drop BAND_SLACK from the reading point.
p.goto(1, spot=(None, 219.74), how=V.LINK_JUMP,
       section=("point", 1, 219.74))
p.landed = None
view.y -= 1.0
check("S4 the reading point alone: a link landing read back 1 px above "
      "still names its target", bar_section(v) == "Alpha One A",
      repr(bar_section(v)))

# S13: held_landing clears nothing. Revert: clear in the predicate.
outline_jump(v, "Alpha One")
view.y += 50.0
p.last_position = view.viewport_position()
gone = p.held_landing()
check("S13 a landing that no longer holds: held_landing says None and "
      "clears nothing", gone is None and p.landed is not None, repr(p.landed))

# S15: a zoom after a jump keeps the section held, drops only the span.
# Revert: set_zoom clears the record.
p.goto(1, spot=(124.8, 173.46), how=V.OUTLINE_JUMP,
       section=("entry", 1, v.outline_pair))
v.set_zoom(1.25)
settle(lambda: v.layout.page_size(0)[0] > 950, 10)
pump(0.5)
check("S15 a zoom after an outline jump: the section still held, the span "
      "dropped", p.landed is not None and p.landed.across is None
      and bar_section(v) == "Alpha One", repr((p.landed, bar_section(v))))
v.set_zoom(1.0)
settle(lambda: v.layout.page_size(0)[0] < 1000, 10)
pump(0.5)

# S17: outline_pair is the one store. Revert: two attributes.
try:
    v.outline = []
    settable = True
except AttributeError:
    settable = False
stores = []
real_setattr = V.Viewer.__setattr__


def counting(self, name, value):
    if name in ("outline", "outline_gaps", "outline_pair"):
        stores.append(name)
    real_setattr(self, name, value)


V.Viewer.__setattr__ = counting
v._install_outline([(0, "A", 1), (0, "B", 2)])
V.Viewer.__setattr__ = real_setattr
check("S17 outline/outline_gaps are setter-less; an install stores only "
      "outline_pair", not settable and stores == ["outline_pair"],
      repr((settable, stores)))

# T9: a reload that moved only y's keeps the title memo. Revert: the memo
# keyed on the whole entries (spots included).
v._install_outline([(0, "A", 1, (None, 100.0)), (0, "B", 2, (None, 200.0))])
v.apply_phantoms()
key = v._title_outline
titles = dict(v._titles)
v._install_outline([(0, "A", 1, (None, 140.0)), (0, "B", 2, (None, 260.0))])
v.apply_phantoms()
check("T9 only y's moved: the titles memo kept", v._title_outline == key
      and titles and all(v._titles.get(k) is t for k, t in titles.items()),
      repr(len(titles)))

# ------------------------------------------------------------- the panel

panels = []
real_panel = P.sublime.show_quick_panel


def firing_panel(window, items, on_select, flags=0, selected=-1,
                 on_highlight=None):
    """outline_probe.py:125's fake, firing on_highlight(selected) INSIDE
    the call, as Sublime does (RG2, 4215 + 4213)."""
    sublime.checked_quick_panel(items, on_select, flags, selected,
                                on_highlight)
    panels.append((items, (on_select, flags, selected, on_highlight)))
    if on_highlight is not None and selected >= 0:
        on_highlight(selected)


P.sublime.show_quick_panel = firing_panel
view, v = open_tab(OUTLINE)
p = v.tab_place
# Mid-section, more than a page below Alpha One's landing: on page 3.
p.goto(3, spot=(None, 600.0), how=V.LINK_JUMP)
p.landed = None
before = (top(v), p.destinations)
P.PdfPaneOutlineCommand(view).run(None)
items, (chosen, _f, start, previewed) = panels[-1]
# L12: the open does not move the view. Revert: drop the `opening` flag.
check("L12 ctrl+r's open does not move the view (on_highlight fired inside "
      "the call)", (top(v), p.destinations) == before, repr((before, top(v))))
# S12: the start row is the bar's entry. Revert: today's nearest-page row.
want_start = v.bar_section_index(p)[0]
check("S12 ctrl+r opens on the section the bar names", start == want_start
      and v.outline[start][1] == "Gamma One A i", repr((start, want_start)))
# L7: preview and Enter on one y; Escape after a preview puts back; Back.
at = entry(v, "Beta One")[0]
previewed(at)
sublime.drain()
preview_y = top(v)
chosen(at)
sublime.drain()
enter_y = top(v)
p.go_back()
back_y = top(v)
p.go_forward()
fwd_y = top(v)
check("L7 preview and Enter land on one y; Back returns to before the "
      "panel; Forward to the landing", abs(preview_y - enter_y) < 0.01
      and abs(back_y - before[0]) < 1.0 and abs(fwd_y - enter_y) < 1.0,
      repr((preview_y, enter_y, back_y, before[0], fwd_y)))
# L7 ... a bare open and Escape write nothing. Revert: Escape always
# put_back.
P.PdfPaneOutlineCommand(view).run(None)
items, (chosen, _f, start, previewed) = panels[-1]
count = p.destinations
chosen(-1)
sublime.drain()
check("L7 ... a bare open + Escape writes nothing", p.destinations == count,
      repr((count, p.destinations)))
P.PdfPaneOutlineCommand(view).run(None)
items, (chosen, _f, start, previewed) = panels[-1]
was = top(v)
previewed(entry(v, "Alpha")[0])
sublime.drain()
chosen(-1)
sublime.drain()
check("L7 ... Escape after a preview puts the reader back", top(v) == was,
      repr((was, top(v))))
# L8: the entry re-found after a reload brings the reloaded spot. Revert:
# the old entry's spot.
P.PdfPaneOutlineCommand(view).run(None)
items, (chosen, _f, start, previewed) = panels[-1]
old = list(v.outline)
v._install_outline([e[:3] + ((None, e[3][1] + 40.0),) for e in old])
at = entry(v, "Gamma One")[0]
chosen(at)
sublime.drain()
moved_e = v.outline[at]
check("L8 a pick re-found after a reload lands on the NEW spot",
      abs(top(v) - expect_outline_top(v, moved_e)) < 0.01,
      repr((top(v), expect_outline_top(v, moved_e))))

# S5: a capped jump whose target lands BELOW the reading line. Revert: drop
# the hold.
v._install_outline(old)
p.goto(3, spot=(None, 790.0 - 30.0), how=V.OUTLINE_JUMP,
       section=("entry", entry(v, "Gamma")[0], v.outline_pair))
line_y = v.layout.y_at(2, 760.0)
below = line_y > p.to_layout(top(v)) + p.viewport_extent()[1] / 3.0
held = bar_section(v)
check("S5 a capped landing below the reading line names its entry while "
      "held", below and held == "Gamma", repr((below, held)))

# S10: a page-1-hole entry is never held. Revert: hold any entry.
entries, gaps = R._read_outline(["O 0 0 it - - Title",
                                  "O 0 1 it 100 - Ch1",
                                  "O 0 0 it 300 - Late", "OUTLINE-END"])
v._install_outline(entries, gaps)
p.goto(1, spot=(None, 300.0), how=V.OUTLINE_JUMP,
       section=("entry", 2, v.outline_pair))
check("S10 a page-1-hole entry is never held", bar_section(v) != "Late",
      repr(bar_section(v)))
v._install_outline(old)

# S14: a forward search on a CAPPED band, a heading between the reading line
# and the band. Revert: no section in the forward search's record.
v.reveal_rect(2, (124.8, 700.0, 300.0, 712.0))
sublime.drain()
bar_section(v)
reading_y = p.reading[1]
late = (reading_y + 700.0) / 2.0
# A heading between the reading line and the band (installed: the same
# pair the record names is not needed -- a point is looked up afresh).
v._install_outline(old + [(1, "Late heading", 3, (None, late))])
check("S14 a capped forward search names its band's section while held (a "
      "heading between the reading line and the band)",
      p.reading[0] == 3 and reading_y < late < 700.0
      and bar_section(v) == "Late heading", repr((reading_y, late,
                                                   bar_section(v))))
v._install_outline(old)

# R23: a capped LINK landing's held point -- a link through _follow_link to
# a line in the last screenful, a heading between the reading line and its
# target. Revert: _follow_link's section=None.
p.landed = None
v.links_by_page[0] = [R.PageLink(0, (0, 0, 10, 10), 2, "#nameddest=x",
                                 (None, 700.0), True)]
v._follow_link(0, 0)
sublime.drain()
bar_section(v)
late = (p.reading[1] + 700.0) / 2.0
v._install_outline(old + [(1, "Late heading", 3, (None, late))])
check("R23 a capped link landing names its target's section while held",
      p.reading[1] < late < 700.0 and bar_section(v) == "Late heading",
      repr((p.reading, late, bar_section(v))))
v._install_outline(old)

# R24: an outline jump held, then the outline reinstalled with an entry
# inserted before it: the held position names another entry now, so the
# bar reads its reading line. Revert: hold the position whatever pair.
outline_jump(v, "Gamma One")
held_at = entry(v, "Gamma One")[0]
v._install_outline([(0, "Inserted", 1, (None, 400.0))] + list(old))
now = bar_section(v)
want = v.outline[R.section_index(v.outline_gaps, *p.reading)][1]
check("R24 a reinstalled outline with an entry inserted while held: the "
      "reading line's section, not the entry now at the held position",
      now == want and now != v.outline[held_at][1],
      repr((now, want, v.outline[held_at][1])))
v._install_outline(old)

# R25: the reading line inside a page's header chrome counts none of that
# page's entries, a page-top entry included. Revert: _read_point clamps
# y at 0 (the page's top entry named from inside its header).
v._install_outline(old + [(0, "Top of 3", 3, None)])
p.landed = None
view.y = v.layout.offsets()[2] + v.layout.chrome / 2.0 \
    - p.viewport_extent()[1] / 3.0 - p.BAND_SLACK
check("R25 the reading line in page 3's header chrome: page 2's section, "
      "not page 3's top entry", bar_section(v) == "Beta One"
      and p.reading[0] == 3 and p.reading[1] < 0,
      repr((bar_section(v), p.reading)))
v._install_outline(old)

# F2: his "Show the first section (Recommended)" (to an option saying "as
# today"): on the first entry's own page, above it, the bar names it and
# ctrl+r opens on it (revert F2a: section_index's `first` ignored); on a page
# before it, no section and ctrl+r's nearest-page row (revert F2b: `first`
# on any page, as rev 2.1's build had it).
late_start = [(0, "First", 2, (None, 600.0)), (0, "Second", 3, None)]
v._install_outline(late_start)
p.landed = None


def f2_arm(y):
    view.y = y
    named = bar_section(v)
    P.PdfPaneOutlineCommand(view).run(None)
    start = panels[-1][1][2]
    panels[-1][1][0](-1)
    sublime.drain()
    return named, start, p.reading


# The reading line on page 2, above First (y 600): on its own page.
own = f2_arm(v.layout.y_at(1, 100.0) - p.viewport_extent()[1] / 3.0
             - p.BAND_SLACK)
check("F2a on the first entry's own page, above it: the bar names it, "
      "ctrl+r opens on it", own[0] == "First" and own[1] == 0
      and own[2][0] == 2, repr(own))
before_page = f2_arm(0.0)
check("F2b on a page before the first entry's: no section; ctrl+r's "
      "nearest-page row", before_page[0] is None and before_page[2][0] == 1,
      repr(before_page))
v._install_outline(old)

# S6: ties (verify.pdf front.0 / title.1 at 126.795): Enter on the first.
# Revert: hold by point, not entry.
P.sublime.show_quick_panel = firing_panel
view2, v2 = open_tab(VERIFY)
first_two = v2.outline[:2]
tie = first_two[0][2:] == first_two[1][2:]
P.PdfPaneOutlineCommand(view2).run(None)
items, (chosen, _f, start, previewed) = panels[-1]
chosen(0)
sublime.drain()
check("S6 tied destinations: Enter on the first names the first",
      tie and bar_section(v2) == first_two[0][1],
      repr((first_two, bar_section(v2))))
P.sublime.show_quick_panel = real_panel

# ------------------------------------------------------------- links

view, v = open_tab(CASES["foreign"])
settle(lambda: v.links_state == "ready", 10)
links = v.links_by_page.get(0) or []
statuses = []
real_set = V.Place.set_status
V.Place.set_status = lambda self, key, text: statuses.append(text)
by_uri = {}
for index, link in enumerate(links):
    by_uri.setdefault(link.uri, index)
v._follow_link(0, 0)                      # explicit foreign: internal, none
v.links_by_page[0] = list(links) + [R.PageLink(
    0, (0, 0, 1, 1), None, "file:other.pdf#page=1", None, False)]
v._follow_link(0, len(links))             # a GoToR: another file
label = V._link_label(links[0])
V.Place.set_status = real_set
fake = R.PageLink(0, (0, 0, 1, 1), None, "file:../other folder/b.pdf#page=1")
web = R.PageLink(0, (0, 0, 1, 1), None, "tel:+1-555")
# L13: the press lines and the hover. Revert: today's one "does not
# resolve" line; the hover the raw URI.
check("L13 press lines: does not resolve / another file / not web; the "
      "hover of an internal one", statuses[-2:-1] == [
          "PdfPane: that cross-reference does not resolve "
          "(#page=1&zoom=nan,72,192)"]
      and statuses[-1:] == [
          "PdfPane: that link goes to another file -- other.pdf"]
      and V._unfollowed_line(fake)
      == "PdfPane: that link goes to another file -- b.pdf"
      and V._unfollowed_line(web)
      == "PdfPane: that link is not a web or mail address -- tel:+1-555"
      and label == "This cross-reference does not resolve",
      repr((statuses, V._unfollowed_line(fake), label)))

# L9 + S16: a link pressed in a clone moves only the clone; each view its own
# section. Revert: goto on the tab's place.
view, v = open_tab(OUTLINE)
clone = view.clone()
clone.extent = LAID
sublime.made(clone)
cp = v.place(clone)
v.links_by_page[0] = [R.PageLink(0, (0, 0, 10, 10), 2, "#nameddest=x",
                                 (None, 300.0), True)]
tab_before = top(v)
v._follow_link(0, 0, cp)
sublime.drain()
# The clone's destination: written, or parked until its rows are laid.
check("L9 a link pressed in a clone moves only the clone, to its spot",
      cp is not None and top(v) == tab_before
      and abs(cp.last_position[1]
              - cp.third_down(v.layout.y_at(2, 300.0))) < 1.0,
      repr((tab_before, top(v), cp.last_position)))
cp.landed = v.tab_place.landed = None
cp.owed, cp.laid = None, True             # the clone laid out, as Sublime does
cp.rows_laid = lambda: True               # its rows the pages': a reading
cp.reading = None
view.y = 0.0
clone.y = v.layout.page_top(2) + 400.0
cp.last_position = clone.viewport_position()
tab_name = bar_section(v)
clone_name = bar_section(v, cp)
# The clone's line a third down its own view lands in page 3's last section;
# the tab's, at its top, in page 1's. Revert (R26): the clone reads no
# point of its own.
check("S16 the clone and the tab each name their own section",
      clone_name == "Gamma One A i" and tab_name == "Alpha One",
      repr((clone_name, tab_name)))

# L11: a page the reload removed: the page-top jump, no spot. Revert: the
# spot applied after clamping.
p = v.tab_place
p.goto(9, spot=(None, 300.0), how=V.OUTLINE_JUMP)
check("L11 a page past the end: the last page's top, no spot",
      abs(top(v) - min(v.layout.page_top(2), p.bottom())) < 0.01,
      "%.1f" % top(v))

# L10: a parked jump re-applies its span after a refit in the wait. Revert:
# the record without its span.
view, v = open_tab(OUTLINE)
p = v.tab_place
v.set_zoom(2.5)
settle(lambda: v.layout.page_size(0)[0] > 1500, 10)
pump(0.5)
p.laid = False
p.qualifies = lambda: False             # a view Sublime has not laid out
view.x = 0.0
p.goto(1, spot=(300.0, 300.0), how=V.LINK_JUMP)
parked = p.owed is not None
# The stored x as a refit in the wait leaves it, read at another width.
p.last_position = (0.0, p.last_position[1])
p.laid = False
p.settle(expired=True)
del p.qualifies
sublime.drain()
w = v.layout.page_size(0)[0]
s = w / v.layout.boxes[0].w_pt
check("L10 a parked jump: the settle brings its span into sight on the "
      "layout it lands on", parked and view.x <= v.paper_left() + 300.0 * s
      <= view.x + view.viewport_extent()[0], repr((parked, view.x)))

print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
shutil.rmtree(ROOT, ignore_errors=True)
sys.exit(1 if FAIL else 0)

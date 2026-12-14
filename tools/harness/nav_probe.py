"""Back/forward, and the remembered reading position.

Both were review findings: a link, an outline entry or a forward search
moved the reader somewhere with no way back, and reopening a document
always landed on page 1 although the zoom was already remembered.

Neither is reachable from tests/ -- they live on the Viewer, which imports
sublime -- and both are state machines, which is what this harness is for.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 nav_probe.py
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import laid_out
import PdfPane.core.viewer as V
from PdfPane.core.layout import Layout
from PdfPane.core.renderer import detect_backend

FIX = os.path.join(os.path.realpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "PdfPane")), "tests", "fixtures")
PDF = os.path.join(FIX, "inherited-box.pdf")
FAIL = []

def check(label, ok, detail=""):
    print("%-52s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok: FAIL.append(label)

class FakeView(sublime.ViewPhantoms):  # the buffer's phantoms (harness)
    def line_height(self): return 18.0      # what round 18 measured at
    def __init__(self):
        sublime.made(self)            # open in a window (15g: liveness)
        self._s = sublime._Settings(); self._st = {}; self.y = 0.0
        # x, and NOT clamped on the way in: measured in a running 4213
        # (../PdfPane-Rig, ANSWERS.md item 11) -- asked for an x nothing
        # can scroll to, Sublime hands it straight back. A fake that
        # clamped would pass a viewer that does not.
        self.x = 0.0
        # A real buffer, not a stub that answers 0. The one-line-per-page
        # shape is what every offset in layout.py is derived from, and
        # `size() -> 0` cannot tell a correct buffer from a clobbered one.
        self._text = ""
    def id(self): return 1
    def buffer_id(self): return 1   # every view has one; this one alone
    def is_valid(self): return True
    def is_dirty(self): return False
    def window(self): return None
    def viewport_position(self): return (self.x, self.y)
    def em_width(self): return 8.25  # the shield's 11 (Consolas, rig RI-4)
    def viewport_extent(self): return (900.0, 800.0)
    # Laid out whole, as Sublime lays a PDF of this size out by on_ready
    # (laid_out.py; fresh-open landings, step 0).
    def layout_extent(self): return (self.width, laid_out.height(self, 40000.0))
    width = 900.0                       # fit-width: the layout is no wider
    def set_read_only(self, ro): pass
    def run_command(self, name, args=None):
        if name == "pdf_pane_replace":
            self._text = args["text"]
    def set_name(self, name): pass
    def assign_syntax(self, s): pass
    def retarget(self, path): pass
    def set_scratch(self, v): pass
    def set_viewport_position(self, p, a): self.x, self.y = p[0], p[1]
    def text_point(self, r, c): return r
    # Its rows those of the extent above, laid out whole (the reload-place
    # design's fixture class, 9.1): not every point at 0.
    def text_to_layout(self, pt): return (0.0, laid_out.row_top(self, pt, 0.0))
    def set_status(self, k, v): self._st[k] = v
    def erase_status(self, k): self._st.pop(k, None)
    def settings(self): return self._s
    def style(self): return {"background": "#303841"}
    def size(self): return len(self._text)
    def substr(self, region):
        return self._text[region.begin():region.end()]
    def rowcol(self, point):
        head = self._text[:point]
        row = head.count("\n")
        return (row, point - (head.rfind("\n") + 1))
    def line(self, point):
        start = self._text.rfind("\n", 0, point) + 1
        end = self._text.find("\n", point)
        return sublime.Region(start, len(self._text) if end < 0 else end)

backend = detect_backend("mupdf")
view = FakeView()
v = V.Viewer(view, PDF, backend)
v.layout = Layout(backend.geometry(PDF), chrome=24.0)
v.layout.set_width(900)
v.width = 900
v.write_buffer()                        # as the load does: a buffer of pages

v.tab_place.goto(5)
at5 = view.y
v.tab_place.goto(12)
at12 = view.y
# Kept as an anchor, the page and a fraction of it (call 40): a zoom or a
# reload moves every y, and Back lands on the same content.
check("a jump remembers where it came from",
      v.tab_place.back and v.tab_place.back[-1] == v.layout.anchor_from(at5),
      repr(v.tab_place.back[-1:]))
check("back returns there", v.tab_place.go_back() and abs(view.y - at5) < 1, "y=%.0f" % view.y)
check("forward returns again", v.tab_place.go_forward() and abs(view.y - at12) < 1)
check("back is empty at the start of a session", not V.Viewer(
    FakeView(), PDF, backend).tab_place.back)
v.tab_place.scroll_by(200)
depth = len(v.tab_place.back)
v.tab_place.scroll_by(200)
check("scrolling does not stack up", len(v.tab_place.back) == depth, "%d entries" % len(v.tab_place.back))
check("nothing to go forward to after a new jump",
      (v.tab_place.goto(3) or True) and not v.tab_place.forward)

# Call 40, a plain tab's Back after a zoom: the same content, not the same y.
# The jump is from page 3's top; at twice the width every y below the first
# page moves, and Back lands on the same place of page 3 -- its anchor, the
# page and the same fraction of it -- where the old y is pages away.
v.tab_place.goto(3)
left = v.layout.anchor_from(view.y)
old_y = view.y
v.tab_place.goto(12)
v.layout.set_width(1800)
v.width = 1800
v.tab_place.go_back()
back_at = v.layout.anchor_from(view.y)
check("Back after a zoom lands on the same content, not the same y",
      back_at[0] == left[0] == 2 and abs(back_at[1] - left[1]) < 1e-6
      and v.layout.anchor_from(old_y)[0] != 2,
      "left %r, back at %r" % (left, back_at))
v.layout.set_width(900)
v.width = 900

# -- left and right: scrolling ACROSS the page (2026-09-23) -----------------
#
# New: every scroll in this package was vertical until his "we could even
# bind left and right to scroll left and right". The two measurements it
# rests on are in ../PdfPane-Rig, ANSWERS.md item 11, and both are here --
# the furthest x is `layout - viewport + SIDE_SLACK`, and **Sublime does
# not clamp x itself**, so a viewer that forgets to would scroll the page
# out of the window with no key that brings it back.
from PdfPane.core.viewer import SIDE_SLACK

view.x = 0.0
# The Viewer's own page is the fake layout's width too: since inline pages
# the across clamp also reads PdfPane's own paper (attack-inline D2).
view.width = v.width = 2000.0                     # zoomed in: a page wider than the
limit = 2000.0 - 900.0 + SIDE_SLACK     # window, so there is travel
v.tab_place.scroll_by(135.0, across=True)
check("right scrolls across the page", abs(view.x - 135.0) < 0.5,
      "x=%.1f" % view.x)
before = view.y
v.tab_place.scroll_by(-135.0, across=True)
check("left comes back, and neither touches y",
      abs(view.x) < 0.5 and view.y == before, "x=%.1f y=%.1f" % (view.x, view.y))
v.tab_place.scroll_by(-135.0, across=True)
check("and left at the left edge stays there", view.x == 0.0, "x=%.1f" % view.x)
for _ in range(40):                     # bounded: 40 * 135 px > the layout
    v.tab_place.scroll_by(135.0, across=True)
check("right stops at the last x the view can take",
      abs(view.x - limit) < 0.5, "x=%.1f, the limit %.1f" % (view.x, limit))

# Fit-width, where the layout is NARROWER than the viewport: the arithmetic
# alone says there is nothing to scroll, and the measurement says there are
# SIDE_SLACK px past it. The key takes them and then does nothing more --
# the same answer `down` gives at the end of the document.
#
# 4.0 px is the rig's OWN number, at the rig's own fit-width, which is why
# the fake is set 13 px narrower to reproduce it.
view.x = 0.0
view.width = v.width = 887.0                      # 13 px narrower, as the rig
                                        # measured at fit-width: 4 px left
for _ in range(5):
    v.tab_place.scroll_by(135.0, across=True)
check("at fit-width right stops at the few px there are",
      abs(view.x - 4.0) < 0.5, "x=%.1f, the rig measured 4.0" % view.x)
# And the case NOBODY has measured, which is OURS and not Sublime's: a
# layout more than SIDE_SLACK narrower than the viewport, where the limit
# comes out negative. Sublime has no opinion -- it does not clamp x at all
# -- so what happens is whatever scroll_by's `max(0.0, ...)` says, and this
# check states that choice rather than reporting a measurement: x stays 0,
# the page is never pushed off to the left.
view.x = 0.0
view.width = v.width = 700.0                      # 200 px narrower: the limit is < 0
v.tab_place.scroll_by(135.0, across=True)
check("and a negative limit is OUR choice: x stays at 0",
      view.x == 0.0, "x=%.1f" % view.x)
view.width = v.width = 900.0
view.x = 0.0

# And the key itself: pdf_pane_scroll with "across", which is what the three
# keymaps bind left and right to. The fraction is of the viewport's WIDTH
# here and of its HEIGHT otherwise, and the two extents differ in this fake
# (900 x 800) precisely so that a command taking the wrong one is visible.
import PdfPane.core.pdfpane as P
V.VIEWERS[view.id()] = v
view.width = v.width = 2000.0
view.x = 0.0
P.PdfPaneScrollCommand(view).run(None, by="viewport", amount=0.15,
                                 across=True)
check("the key moves 0.15 of the viewport's WIDTH, not its height",
      abs(view.x - 0.15 * 900.0) < 0.5, "x=%.1f" % view.x)
before = view.y
P.PdfPaneScrollCommand(view).run(None, by="viewport", amount=-0.15,
                                 across=True)
check("and back again, with y untouched",
      view.x == 0.0 and view.y == before, "x=%.1f y=%.1f" % (view.x, view.y))
x = view.x
P.PdfPaneScrollCommand(view).run(None, by="viewport", amount=0.15)
check("without it the same command still scrolls DOWN, and not across",
      view.x == x and view.y == before + 0.15 * 800.0,
      "x=%.1f y=%.1f" % (view.x, view.y))
view.set_viewport_position((0.0, before), False)
view.width = v.width = 900.0
del V.VIEWERS[view.id()]

v.update_status()
check("the reading position is remembered",
      view._s.get("pdf_pane_page") == v.tab_place.current_page() + 1,
      "setting=%s page=%d" % (view._s.get("pdf_pane_page"), v.tab_place.current_page() + 1))

# A fresh tab on the same document, with the setting the session restored.
view2 = FakeView()
view2._s["pdf_pane_page"] = 9
v2 = V.Viewer(view2, PDF, backend)
v2.start()
for _ in range(40):
    sublime.drain()
    if v2.layout: break
    import time; time.sleep(0.02)
sublime.drain()
check("and restored when the document is reopened", v2.tab_place.current_page() + 1 == 9,
      "landed on page %s" % (v2.tab_place.current_page() + 1))
# Opening a document starts its text index, whatever kind of document it
# is. It used to start only where synctex data existed, and everything
# that reads the index -- the right-click gate above all -- then behaved
# one way on a LaTeX build and another on every other PDF. Reported twice
# in one day from opposite directions.
check("opening a document starts its text index, sidecar or not",
      v2.index_state != "absent", v2.index_state)


# ... and the case that setting does NOT cover, which is the one the reader
# meant: pdf_pane_page lives in the view's settings, so it survives a restart
# with the tab open and dies with the tab. Closing a document and opening it
# again landed on page 1, whatever page it had been left on.
# The earlier session's tab is gone in a later one: closed, or its queued
# work (a poll's remember_place) could store its page 9 while the reopen's
# read waits out LOADING_PAINT_MS -- the order this arm assumed.
v2.close()
sublime.drain()
V.remember_page(PDF, 7)
V.save_places()
V._places = None                        # a later session, reading the file
check("the reading place outlives the tab", V.remembered_page(PDF) == 7,
      "stored %s" % V.remembered_page(PDF))

view3 = FakeView()                      # no pdf_pane_page: an opened tab,
v3 = V.Viewer(view3, PDF, backend)      # not a restored one
v3.start()
for _ in range(40):
    sublime.drain()
    if v3.layout: break
    import time; time.sleep(0.02)
sublime.drain()
check("a reopened document lands where it was left", v3.tab_place.current_page() + 1 == 7,
      "landed on page %s" % (v3.tab_place.current_page() + 1))

V.remember_page(PDF, 2)
check("and the session value still wins over it",
      V.remembered_page(PDF) == 2 and view2._s.get("pdf_pane_page") == 9)

# The ratchet. Restoring put the viewport on offsets[i], which is the
# boundary between page i-1 and page i -- and chrome is an estimate until
# calibrate() corrects it from the first real layout_extent() reading, at
# which point every offset moves and a viewport parked on the boundary is
# inside the page before. That page then got remembered, so every reopen
# went one page lower. He counted it down by hand.
# The earlier viewers first: they are still ticking, they are on the same
# document, and remember_place() runs on every poll -- so a live tab on page
# 9 re-stamps the store under any tab that opens after it. One tab per path
# is what keeps that out of the editor (see find_view), and it is exactly
# what M6 has to answer for.
v2.close()
v3.close()
sublime.drain()
V.remember_page(PDF, 3)
V._places_dirty = False
view4 = FakeView()
v4 = V.Viewer(view4, PDF, backend)
v4.start()
for _ in range(40):
    sublime.drain()
    if v4.layout: break
    import time; time.sleep(0.02)
sublime.drain()
v4.layout.calibrate(v4.layout.total_height() + 0.6 * v4.n_pages())
v4.sync_wanted()
v4.tab_place.remember_place()
check("and a reopen does not walk the page backwards",
      V.remembered_page(PDF) == 3, "came back as %s" % V.remembered_page(PDF))

# A closed Viewer writes nothing, not even from a delivery its worker took
# while close() ran: close() bumps the generation first and stops the worker
# last, so a batch taken in between carries the NEW generation and passed
# deliver's stale check. Its update_status then put the closed tab's page
# into the place store -- "a reopened document lands where it was left"
# above landed on page 9, 4 runs in 40. Made deterministic here: the
# delivery is handed to deliver directly, with the generation it would
# carry.
v4.close()
sublime.drain()
view5 = FakeView()
view5._s["pdf_pane_page"] = 9
v5 = V.Viewer(view5, PDF, backend)
v5.start()
for _ in range(40):
    sublime.drain()
    if v5.layout: break
    import time; time.sleep(0.02)
sublime.drain()
on_page = v5.tab_place.current_page()
v5.close()
V.remember_page(PDF, 4)                 # written after the close
view5._s["pdf_pane_page"] = 4
# The line for page 9 is up already, and a place writes only a changed line:
# cleared, a late update_status would show.
v5.tab_place._status_line = None
view5._st.pop("pdfpane", None)
status_before = dict(view5._st)
v5.deliver(v5.generation, v5.width, v5.invert, v5.tint, [on_page],
           {on_page: "drawn"}, None)
check("a delivery to a closed Viewer writes no place and no status",
      on_page + 1 == 9 and V.remembered_page(PDF) == 4
      and view5._s.get("pdf_pane_page") == 4 and view5._st == status_before,
      "on page %d, stored %s, pdf_pane_page %s, status %s"
      % (on_page + 1, V.remembered_page(PDF), view5._s.get("pdf_pane_page"),
         "unchanged" if view5._st == status_before else view5._st))

# And the text worker's deliveries the same (the review of navfix, F1):
# _run_text takes a job under the doc_gen close() has already bumped, so
# deliver_text's doc_gen test passed it too. A find walk's hits landing
# after the close scrolled the view and rewrote its find line; an index
# error said 'could not index the text' on it.
view6 = FakeView()
v6 = V.Viewer(view6, PDF, backend)
v6.start()
for _ in range(60):
    sublime.drain()
    if v6.layout and v6.index_state == "complete": break
    import time; time.sleep(0.03)
sublime.drain()
v6.tab_place.goto(0)
sublime.drain()
v6.start_search("the")
walk_pages = list(v6._xml_urgent) or [0]
walk_hits = v6._read_hits(walk_pages, "the")
v6.close()
sublime.drain()
y_before, status_before = view6.y, dict(view6._st)
v6._pending_step = 1                    # the walk still outstanding
v6._delivered(v6.doc_gen, v6.search_gen, ("xml", walk_pages, "urgent"),
              walk_hits, None)
v6._delivered(v6.doc_gen, v6.search_gen, ("index", 0, 0), None, "boom")
sublime.drain()
check("a text delivery to a closed Viewer moves nothing and says nothing",
      walk_hits and view6.y == y_before and view6._st == status_before,
      "%d page(s) of hits, y %s -> %s, status %s"
      % (len(walk_hits or ()), y_before, view6.y,
         "unchanged" if view6._st == status_before else view6._st))

# remember_page on the status tick: the same page at the front of the store
# is nothing to record (no re-insert, nothing to save); the same page behind
# another document's is a touch, and moves to the front, so the touch order
# PLACES_MAX evicts by stays true. The test was inverted against its
# comment: it re-inserted and dirtied the front entry on every tick, and
# never moved one behind.
saved_places, saved_dirty = V._places, V._places_dirty
V._places, V._places_dirty = {}, False
V.remember_page("/front-a.pdf", 3)
V.remember_page("/front-b.pdf", 5)
V._places_dirty = False
V.remember_page("/front-b.pdf", 5)
front_kept = (not V._places_dirty, [os.path.basename(k) for k in V._places])
V.remember_page("/front-a.pdf", 3)
moved = (V._places_dirty, [os.path.basename(k) for k in V._places])
V._places, V._places_dirty = saved_places, saved_dirty
check("the same page at the front: no re-insert, nothing to save",
      front_kept == (True, ["front-a.pdf", "front-b.pdf"]), repr(front_kept))
check("the same page behind another: moved to the front",
      moved == (True, ["front-b.pdf", "front-a.pdf"]), repr(moved))

# ----------------------------------------------------------------------
# the buffer shape, which is an invariant and was not checked anywhere
# ----------------------------------------------------------------------
# From the editor, 2026-08-26: "the PDF view vanishes, it becomes the
# original text". Retargeting a tab back onto its PDF makes Sublime read
# the file into the buffer and does NOT report it as a reload, so nothing
# put the shape back -- and "PdfPane: Reload" rewrote the buffer only when
# the page COUNT had changed, so the reader's escape hatch came back with
# the pages embedded in the PDF's source.
#
# Since 2026-09-13 the lines are EMPTY -- the number is a phantom's -- and
# buffer_is_ours() is one exact question: is the size n - 1, plus the find
# panel's host line while one is laid? That second half is suffix_probe.py's.
v.write_buffer()
n = v.n_pages()
check("write_buffer gives one EMPTY line per page",
      view._text == "\n" * (n - 1),
      "%d lines, %d other characters, for %d pages"
      % (view._text.count("\n") + 1, len(view._text.replace("\n", "")), n))
check("and buffer_is_ours says it is ours", v.buffer_is_ours())
for label, text in (
        ("one line too many", "\n" * n),
        ("one line too few", "\n" * (n - 2)),
        ("the numbered lines it held until 2026-09-13",
         "\n".join("%*d / %d" % (len(str(n)), i + 1, n) for i in range(n)))):
    view._text = text
    check("a buffer of %s is not ours" % label, not v.buffer_is_ours())
view._text = "\n" * (n - 1)
# True when it cannot tell: a rebuild on a guess replaces the reader's buffer.
view.size = lambda: 1 // 0
check("and it answers True when it cannot tell", v.buffer_is_ours())
del view.size
layout, v.layout = v.layout, None
check("nor before there is a layout", v.buffer_is_ours())
v.layout = layout

with open(PDF, "rb") as handle:                 # what Sublime would load
    view._text = handle.read().decode("latin-1")
check("a buffer holding the document's own bytes is spotted",
      not v.buffer_is_ours(),
      "%d lines" % (view._text.count("\n") + 1,))
check("and ensure_buffer puts it back",
      v.ensure_buffer() and v.buffer_is_ours())
check("and says so only when there was something to do",
      v.ensure_buffer() is False)

# The right number of lines with text on the last: the line count alone was
# never the test, because a page could be lost without changing it.
view._text = view._text.rsplit("\n", 1)[0] + "\nnot a page line"
check("a buffer of the right line count but the wrong content is spotted",
      not v.buffer_is_ours())
v.ensure_buffer()

# And the tick is what actually catches it. The load that clobbers the
# buffer arrives about a second after the retarget that caused it, with no
# event to hang a repair on -- so poll() checks the shape, before it reads
# any measurement off the buffer, and schedules the repair onto the UI
# thread. It must NOT write to the view itself: poll() runs on Sublime's
# async thread.
with open(PDF, "rb") as handle:
    view._text = handle.read().decode("latin-1")
before = v.layout.chrome
v.poll()
check("poll spots a clobbered buffer without touching the view",
      not v.buffer_is_ours() and v._repairing is True,
      "repairing=%r" % (v._repairing,))
check("and does not feed the wrong height to calibrate",
      v.layout.chrome == before, "%.2f -> %.2f" % (before, v.layout.chrome))
sublime.drain()
check("and the queued repair puts the pages back",
      v.buffer_is_ours() and v._repairing is False)

# ...and puts the reader back where they were. The viewport after a repair
# used to be 0 -- page one -- because restore_anchor()'s anchor had been
# consumed the last time it ran, and one taken here would describe the
# clobbered buffer.
v.tab_place.goto(9)
at9 = view.y
v.poll()                                    # records the anchor
with open(PDF, "rb") as handle:
    view._text = handle.read().decode("latin-1")
view.y = 0.0                                # what a rewrite leaves behind
v.poll()
sublime.drain()
check("and the reader is where they were, not on page one",
      abs(view.y - at9) < 1, "y=%.0f, was %.0f" % (view.y, at9))

# ----------------------------------------------------------------------
# The tab's x across every fit and zoom: pinned to master (batch1 item 4)
# ----------------------------------------------------------------------
# Place.fit_x centres a page that fits a NARROWER CLONE; in the tab the pad
# is int((vw - width) / 2) and it gives 0, the x master gives. So the tab's
# x after each arm below is pinned to the numbers master af64fd3 printed for
# the same arms (run with this block on master): fit width, fit page, fit
# height, zoom in past fit with a sideways move of his, zoom out to fit and
# below, `centre_pages` off, and a restore (the load's placement and a
# reload's carried place, C-6). Re-pinned at inline pages (2026-11-20),
# whose geometry moves every zoomed x on purpose: the fit page is the
# viewport less the host line's reserve on both sides and a side each way
# (fit_box, his "centred", the host's 31 px each side: 808 px here, not
# 872), centred, and the paper starts INLINE_LEFT right of the pad
# (paper_left). Re-pinned again 2026-11-22, when his decision dropped the
# 2 em + 1 slack (18 px) the host's reserve had each side (772 -> 808). By
# hand: at fit h = 0.5; zoom in 1, 0.5 x 1010 + 4 - 450 = 59; zoom in 2,
# 0.5 x 1262 + 4 - 450 = 185; zoom in 3, 0.5 x 1578 + 4 - 450 = 343;
# centre_pages off (pad 0), x 100 at 1212 px wide is h 546 / 1212, at
# 1515 px x = 546 / 1212 x 1515 + 4 - 450 = 236.5; the reload's h 0.3 at
# 1.8, 0.3 x 1454 + 4 - 450 < 0, so 0. Every fit and restore arm stays 0.
import PdfPane.core.pdfpane as P
TAB_X_ON_MASTER = [
    ('fit width from 1.5, his x 200', 0.0),
    ('fit page', 0.0),
    ('fit height', 0.0),
    ('zoom in 1', 59.0),
    ('zoom in 2', 185.0),
    ('zoom in 3', 343.0),
    ('zoom out 1', 185.0),
    ('zoom out 2', 59.0),
    ('zoom out 3', 0.0),
    ('zoom out 4', 0.0),
    ('centre_pages off: fit width', 0.0),
    ('centre_pages off: zoom out', 0.0),
    ('centre_pages off: zoom in, his x 100', 236.5),
    ('a restore: the load at zoom 0.6, p. 5', 0.0),
    ('a restore: the load at zoom 1.8, p. 5', 0.0),
    ("a reload's place: h 0.3 at zoom 1.8", 0.0),
]


def tab_arms():
    """The arms, each its tab's x after it."""
    xs = []
    package = sublime.load_settings(V.SETTINGS_FILE)

    def started(zoom=None, page=None, anchor=None):
        tab = FakeView()
        if zoom is not None:
            tab._s["pdf_pane_zoom"] = zoom
        if page is not None:
            tab._s["pdf_pane_page"] = page
        if anchor is not None:
            tab._s["pdf_pane_anchor"] = anchor
        viewer = V.Viewer(tab, PDF, backend)
        V.VIEWERS[tab.id()] = viewer
        viewer.start()
        for _ in range(100):
            sublime.drain()
            if viewer.layout:
                break
            time.sleep(0.02)
        sublime.drain()
        return tab, viewer

    def key(tab, **args):
        P.PdfPaneZoomCommand(tab).run(None, **args)
        sublime.drain()

    import time
    tab, viewer = started(zoom=1.5)
    tab.x = 200.0
    key(tab, fit="width")
    xs.append(("fit width from 1.5, his x 200", tab.x))
    key(tab, fit="page")
    xs.append(("fit page", tab.x))
    key(tab, fit="height")
    xs.append(("fit height", tab.x))
    key(tab, fit="width")
    for n in (1, 2, 3):
        key(tab, factor=1.25)
        xs.append(("zoom in %d" % n, round(tab.x, 1)))
    for n in (1, 2, 3, 4):
        key(tab, factor=0.8)
        xs.append(("zoom out %d" % n, round(tab.x, 1)))
    package.set("centre_pages", False)
    try:
        viewer.invalidate()
        sublime.drain()
        key(tab, fit="width")
        xs.append(("centre_pages off: fit width", tab.x))
        key(tab, factor=0.8)
        xs.append(("centre_pages off: zoom out", tab.x))
        key(tab, fit="width")
        key(tab, factor=1.5)
        tab.x = 100.0
        key(tab, factor=1.25)
        xs.append(("centre_pages off: zoom in, his x 100", round(tab.x, 1)))
    finally:
        package.erase("centre_pages")
    viewer.close()
    V.VIEWERS.pop(tab.id(), None)
    for zoom in (0.6, 1.8):
        tab, viewer = started(zoom=zoom, page=5)
        xs.append(("a restore: the load at zoom %s, p. 5" % zoom,
                   round(tab.x, 1)))
        viewer.close()
        V.VIEWERS.pop(tab.id(), None)
    tab, viewer = started(zoom=1.8, anchor=[4, 0.25, 0.3])
    xs.append(("a reload's place: h 0.3 at zoom 1.8", round(tab.x, 1)))
    viewer.close()
    V.VIEWERS.pop(tab.id(), None)
    sublime.drain()
    return xs


tab_xs = tab_arms()
if "--print-tab-x" in sys.argv:
    for label, x in tab_xs:
        print("    (%r, %r)," % (label, x))
check("the tab's x after every fit and zoom is master's (batch1 item 4)",
      tab_xs == TAB_X_ON_MASTER,
      repr([(a, b) for a, b in zip(tab_xs, TAB_X_ON_MASTER) if a != b]
           or len(tab_xs)))

# ----------------------------------------------------------------------
# Back and Forward in the right-click menu, gated
# ----------------------------------------------------------------------
# LAST, and deliberately: these keep a viewer registered and alive while
# they run, and sitting in the middle of the probe that was enough for its
# poll to write its page into the remembered place before the next viewer
# read it. "a reopened document lands where it was left" then failed one
# run in four, on unchanged code. Six clean runs without the block said it
# was this and not a real fault.
#
# The two surfaces want opposite things. The palette lists them always,
# because a reader searching by name reads a missing name as a package that
# cannot do it; the menu shows them only when there is somewhere to go,
# because nobody searches a menu and an entry that cannot act is noise over
# the page.
import PdfPane.core.pdfpane as P
V.VIEWERS[view.id()] = v
nav = P.PdfPaneGoBackCommand(view)
v.tab_place.back = []
v.tab_place.forward = []
check("neither is in the menu with nowhere to go",
      not nav.is_visible(in_menu=True)
      and not nav.is_visible(forward=True, in_menu=True))
check("but both stay in the palette, where a missing name reads as a "
      "missing feature",
      nav.is_visible() and nav.is_visible(forward=True))
v.tab_place.back = [(1, 0.5)]
check("Back appears once there is somewhere to go back to",
      nav.is_visible(in_menu=True))
check("and Forward still does not -- each gates on ITS OWN stack, which "
      "is the fault the palette had",
      not nav.is_visible(forward=True, in_menu=True))
v.tab_place.forward = [(4, 0.5)]
check("and Forward once there is somewhere forward",
      nav.is_visible(forward=True, in_menu=True))

# -- and the syntax the tab wears is actually FOUND -------------------------
#
# Since the page lines went empty it scopes one thing, the native find
# panel's folded suffix on the host line. The part that can silently not
# happen: Sublime does not report an
# assign_syntax to a path that does not exist -- the tab simply keeps Plain
# Text. The harness's find_resources globs the real directory, so this runs
# the shipped lookup against the real file rather than a canned answer.

found = V.page_syntax()
check("the page syntax is found, not the Plain Text fallback",
      found != V.PLAIN_SYNTAX, repr(found))
check("and it is ours, by the package name in its path",
      found.endswith("/" + V.PAGE_SYNTAX) and "/PdfPane/" in found,
      repr(found))

print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)

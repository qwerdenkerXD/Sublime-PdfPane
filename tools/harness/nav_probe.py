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
import PdfPane.viewer as V
from PdfPane.layout import Layout
from PdfPane.renderer import detect_backend

FIX = os.path.join(os.path.realpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "PdfPane")), "tests", "fixtures")
PDF = os.path.join(FIX, "inherited-box.pdf")
FAIL = []

def check(label, ok, detail=""):
    print("%-52s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok: FAIL.append(label)

class FakeView:
    def line_height(self): return 18.0      # what round 18 measured at
    def __init__(self):
        self._s = sublime._Settings(); self._st = {}; self.y = 0.0
        # A real buffer, not a stub that answers 0. The one-line-per-page
        # shape is what every offset in layout.py is derived from, and
        # `size() -> 0` cannot tell a correct buffer from a clobbered one.
        self._text = ""
    def id(self): return 1
    def is_valid(self): return True
    def window(self): return None
    def viewport_position(self): return (0.0, self.y)
    def viewport_extent(self): return (900.0, 800.0)
    def layout_extent(self): return (900.0, 40000.0)
    def set_read_only(self, ro): pass
    def run_command(self, name, args=None):
        if name == "pdf_pane_replace":
            self._text = args["text"]
    def set_name(self, name): pass
    def assign_syntax(self, s): pass
    def retarget(self, path): pass
    def set_scratch(self, v): pass
    def set_viewport_position(self, p, a): self.y = p[1]
    def text_point(self, r, c): return r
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

v.goto(5)
at5 = view.y
v.goto(12)
at12 = view.y
check("a jump remembers where it came from", v.back and abs(v.back[-1] - at5) < 1)
check("back returns there", v.go_back() and abs(view.y - at5) < 1, "y=%.0f" % view.y)
check("forward returns again", v.go_forward() and abs(view.y - at12) < 1)
check("back is empty at the start of a session", not V.Viewer(
    FakeView(), PDF, backend).back)
v.scroll_by(200)
depth = len(v.back)
v.scroll_by(200)
check("scrolling does not stack up", len(v.back) == depth, "%d entries" % len(v.back))
check("nothing to go forward to after a new jump",
      (v.goto(3) or True) and not v.forward)

v.update_status()
check("the reading position is remembered",
      view._s.get("pdf_pane_page") == v.current_page() + 1,
      "setting=%s page=%d" % (view._s.get("pdf_pane_page"), v.current_page() + 1))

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
check("and restored when the document is reopened", v2.current_page() + 1 == 9,
      "landed on page %s" % (v2.current_page() + 1))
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
check("a reopened document lands where it was left", v3.current_page() + 1 == 7,
      "landed on page %s" % (v3.current_page() + 1))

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
v4.remember_place()
check("and a reopen does not walk the page backwards",
      V.remembered_page(PDF) == 3, "came back as %s" % V.remembered_page(PDF))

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
v.goto(9)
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
import PdfPane.pdfpane as P
V.VIEWERS[view.id()] = v
nav = P.PdfPaneGoBackCommand(view)
v.back = []
v.forward = []
check("neither is in the menu with nowhere to go",
      not nav.is_visible(in_menu=True)
      and not nav.is_visible(forward=True, in_menu=True))
check("but both stay in the palette, where a missing name reads as a "
      "missing feature",
      nav.is_visible() and nav.is_visible(forward=True))
v.back = [123.0]
check("Back appears once there is somewhere to go back to",
      nav.is_visible(in_menu=True))
check("and Forward still does not -- each gates on ITS OWN stack, which "
      "is the fault the palette had",
      not nav.is_visible(forward=True, in_menu=True))
v.forward = [456.0]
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

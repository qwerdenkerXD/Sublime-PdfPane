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
    def __init__(self): self._s = sublime._Settings(); self._st = {}; self.y = 0.0
    def id(self): return 1
    def is_valid(self): return True
    def window(self): return None
    def viewport_position(self): return (0.0, self.y)
    def viewport_extent(self): return (900.0, 800.0)
    def layout_extent(self): return (900.0, 40000.0)
    def set_read_only(self, ro): pass
    def run_command(self, name, args=None): pass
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
    def size(self): return 0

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

print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)

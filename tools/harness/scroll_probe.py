"""Do a page's click targets survive a scroll?

They did not. page_bands() builds SyncTeX line targets only for pages on
screen -- which is what keeps arming affordable -- and html() is memoised
per page, so the memo made before a scroll survived it and every page
scrolled ONTO kept a target-free phantom. In "armed" mode that is the whole
gesture broken for anyone who scrolls to find their line; in "always" mode
it is silent, because those targets are invisible.

It is the same bug the index delivery already guarded against, arriving
through the other door: one entry point was patched, the invariant was
never stated.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 scroll_probe.py
"""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import PdfPane.viewer as V
from PdfPane.layout import Layout
from PdfPane.renderer import detect_backend

FIX = os.path.join(os.path.realpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "PdfPane")), "tests", "fixtures")
PDF = os.path.join(FIX, "synctex", "main.pdf")
FAIL = []
def check(label, ok, detail=""):
    print("%-56s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok: FAIL.append(label)

class FakeView:
    def __init__(self): self._s = sublime._Settings(); self._st = {}; self.y = 0.0
    def id(self): return 1
    def is_valid(self): return True
    def window(self): return None
    def viewport_position(self): return (0.0, self.y)
    def viewport_extent(self): return (900.0, 700.0)
    def layout_extent(self): return (900.0, 9000.0)
    def set_viewport_position(self, p, a): self.y = p[1]
    def text_point(self, r, c): return r
    def set_status(self, k, v): self._st[k] = v
    def erase_status(self, k): self._st.pop(k, None)
    def settings(self): return self._s
    def style(self): return {"background": "#303841"}
    def size(self): return 0
    def set_read_only(self, ro): pass
    def run_command(self, n, a=None): pass

backend = detect_backend("mupdf")
view = FakeView()
v = V.Viewer(view, PDF, backend)
v.layout = Layout(backend.geometry(PDF), chrome=24.0)
v.layout.set_width(800); v.width = 800
v.find_sidecar(); v.arm_hotspots()
for _ in range(60):
    with v.text_cond:
        v._text_wake = True; v.text_cond.notify()
    time.sleep(0.01); sublime.drain()
for p in range(v.n_pages()):
    v.cache[p] = v.placeholder

def targets(page):
    """Row anchors on a page.

    Every anchor carries the same href now -- that is the point of M8 -- so
    they cannot be told apart by their target and are counted instead. The
    focus strip is excluded by its LABEL: it is on every rendered page
    whether or not anything is armed, and shape will not tell it apart,
    because scale_rects rounds a band to whole pixels and "as tall as the
    page" is a rounding error away from wrong.
    """
    w, h = v.layout.page_size(page)
    _bands, hrefs, titles = v.page_bands(page, w, h)
    return sum(1 for href, t in zip(hrefs, titles)
               if href == V.CLICK_HREF and t != V.FOCUS_TITLE)

# armed on page 1, then the reader scrolls to page 3 to find the line
v.sync_wanted()
v.arm_click()
check("armed: the page in view has targets", targets(0) > 0, "%d" % targets(0))
view.y = v.layout.offsets()[2]
v.sync_wanted()
sublime.drain()
check("armed: the page scrolled onto has them too", targets(2) > 0,
      "%d targets on page 3" % targets(2))
check("armed: the page left behind loses them", targets(0) == 0)

# And the other half of the same bug, which the first version of this probe
# did not state: a scroll WITHIN a page changes neither the first nor the
# last visible page, so sync_wanted() drops no memo -- and page_bands() used
# to narrow its targets to the part of the page on screen when it built
# them. The frozen slice was then the only clickable part of the page for
# the life of the phantom, which is "not all lines are highlighted".
full = len(v.row_boxes.get(2, ())) // 4
check("armed: a visible page carries EVERY line, not the visible slice",
      full > 0 and targets(2) == full, "%d of %d" % (targets(2), full))
view.y = v.layout.offsets()[2] + 400.0     # same page, further down it
v.sync_wanted()
sublime.drain()
check("armed: scrolling inside a page does not shrink its targets",
      targets(2) == full, "%d of %d" % (targets(2), full))

# "always" mode: every rendered page on screen is clickable, whenever
sublime.load_settings("PdfPane.sublime-settings")["synctex_click"] = "always"
v.disarm_click(); v.repaint_all()
view.y = v.layout.offsets()[1]
v.sync_wanted(); sublime.drain()
check("always: a page scrolled onto is clickable", targets(1) > 0,
      "%d targets on page 2" % targets(1))
sublime.load_settings("PdfPane.sublime-settings")["synctex_click"] = "armed"

print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)

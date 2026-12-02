"""Does any page's html depend on where the reader has scrolled?

**It must not, and this probe exists because it once did.** page_bands()
built SyncTeX line targets only for pages on screen, html() is memoised per
page, and the memo made before a scroll survived it -- so every page
scrolled ONTO kept a target-free phantom. Half a page of dead lines, which
is what "not all lines are highlighted" turned out to mean. The index
delivery already guarded the same bug through a different door; one entry
point had been patched and the invariant was never stated.

M8 deleted the thing that broke it: no anchor is gated on the visible range
any more, so poll() drops no memo on scroll and there is nothing left to get
wrong. The invariant outlives the code:

    anything the html depends on that changes must drop the pages it
    changed for

so this probe now guards it from the other side. It scrolls a document from
end to end and asserts that no cached page's html moves. If a band is ever
gated on the visible range again -- a lazy per-page index is exactly the
shape that would do it -- this fails and names the page.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 scroll_probe.py
"""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import PdfPane.core.viewer as V
from PdfPane.core.layout import Layout
from PdfPane.core.renderer import detect_backend

FIX = os.path.join(os.path.realpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "PdfPane")), "tests", "fixtures")
PDF = os.path.join(FIX, "synctex", "main.pdf")
FAIL = []
def check(label, ok, detail=""):
    print("%-56s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok: FAIL.append(label)

class FakeView(sublime.ViewPhantoms):  # the buffer's phantoms (harness)
    def line_height(self): return 18.0      # what round 18 measured at
    def __init__(self): self._s = sublime._Settings(); self._st = {}; self.y = 0.0
    def id(self): return 1
    def is_valid(self): return True
    def window(self): return None
    def viewport_position(self): return (0.0, self.y)
    def em_width(self): return 8.25  # the shield's 11 (Consolas, rig RI-4)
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
v.find_sidecar(); v.prepare_sync()
def tick():
    with v.text_cond:
        v._text_wake = True; v.text_cond.notify()
    time.sleep(0.01); sublime.drain()


for _ in range(60):
    tick()
for p in range(v.n_pages()):
    v.cache[p] = v.placeholder

def html_of_cached():
    """Every cached page's html, as it stands right now."""
    return {p: v.html(p) for p in range(v.n_pages()) if p in v.cache}


# A link on page 2, because a link is the ONLY thing a page draws now --
# without one there is no html to watch change, and the probe would pass
# for a document with nothing in it.
from PdfPane.core.renderer import PageLink
v.links_by_page[1] = [PageLink(1, (70.0, 90.0, 300.0, 104.0), 2, None)]
v._html.clear()

view.y = 0.0
v.sync_wanted()
sublime.drain()
before = html_of_cached()
check("every page is drawn", len(before) == v.n_pages(),
      "%d of %d" % (len(before), v.n_pages()))
check("page 2 carries its link",
      before[1].count('<a href="%s"' % V.CLICK_HREF) == 1,
      "%d anchors" % before[1].count('<a href="%s"' % V.CLICK_HREF))
check("and the others carry no anchor at all",
      all(V.CLICK_HREF not in h for p, h in before.items() if p != 1))

moved = []
for page in range(v.n_pages()):
    view.y = v.layout.offsets()[page] + 40.0
    v.sync_wanted()
    sublime.drain()
    after = html_of_cached()
    for p, html in after.items():
        if p in before and html != before[p]:
            moved.append((page, p))
check("no page's html changes as the reader scrolls", not moved,
      "changed at %s" % moved[:4])

# The other half of the same rule: something the html DOES depend on must
# still drop the memo. Links are that something.
v.links_by_page[1] = [PageLink(1, (70.0, 90.0, 300.0, 104.0), 2, None),
                      PageLink(1, (70.0, 120.0, 300.0, 134.0), 0, None)]
check("a memo that is not dropped keeps the old page",
      v.html(1) == before[1], "the memo is the point")
v.repaint_pages({1})
check("and dropping it picks the new link up",
      v.html(1).count('<a href="%s"' % V.CLICK_HREF) == 2,
      "%d anchors" % v.html(1).count('<a href="%s"' % V.CLICK_HREF))

# Row 5.14 (route_default_probe) counts this probe's scan jobs, and the
# first is asked once the scroll has set what is on screen: tick on,
# bounded, until one has run and been booked, so a loaded machine does not
# end the probe before it (flakes finding #2).
for _ in range(3000):
    if v._scan.states:
        break
    tick()

print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)

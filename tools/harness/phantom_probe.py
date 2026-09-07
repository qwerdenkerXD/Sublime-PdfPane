"""What apply_phantoms() costs, at 338 pages and at 1000.

The review asked whether re-pushing a phantom for every page of the document
three to five times a second is a problem, and said to measure it before
deciding. It is measured here against Sublime's OWN PhantomSet, copied out of
`Lib/python33/sublime.py` of the installed ST 4200 -- the harness stub is a
one-line no-op, so without the real algorithm the interesting half of the
question is invisible.

What it says:

  * The diff works. One page changed out of 338 costs zero add_phantom and
    zero erase_phantom_by_id calls: nothing is redrawn that did not change,
    and that part is left alone.
  * What is paid regardless is O(pages): one view.text_point() per page to
    build the list, and one query_phantoms() carrying every phantom id. The
    Python side of that is ~0.5 ms at 338 pages and ~1.5 ms at 1000; the API
    crossings are on top and cannot be measured from here, which is the
    reason to cut them rather than to argue about them.

So the viewer caches the text points (they move only when the buffer is
rewritten, and view.size() notices) and skips the push outright when the
content list is the same objects as the one already up. This probe measures
both, and then checks that neither changes what is drawn.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 phantom_probe.py
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import PdfPane.viewer as V
from PdfPane.layout import Layout

FAIL = []
API = {"text_point": 0, "query_phantoms": 0, "add_phantom": 0, "erase": 0}


def check(label, ok, detail=""):
    print("%-56s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


# -- Sublime's own Phantom/PhantomSet, from Lib/python33/sublime.py (4200).
# Only the three sublime_api calls are replaced, by counters.

class RealPhantom:
    def __init__(self, region, content, layout, on_navigate=None):
        self.region = region
        self.content = content
        self.layout = layout
        self.on_navigate = on_navigate
        self.id = None

    def to_tuple(self):
        return ((self.region.a, self.region.b), self.content, self.layout,
                self.on_navigate)


class RealPhantomSet:
    _next_id = [0]

    def __init__(self, view, key=""):
        self.view = view
        self.key = key
        self.phantoms = []

    def update(self, new_phantoms):
        new_phantoms = {p.to_tuple(): p for p in new_phantoms}
        API["query_phantoms"] += len(self.phantoms)
        regions = [p.region for p in self.phantoms]
        for phantom, region in zip(self.phantoms, regions):
            phantom.region = region
        current = {p.to_tuple(): p for p in self.phantoms}
        for key, p in new_phantoms.items():
            try:
                p.id = current[key].id
            except KeyError:
                RealPhantomSet._next_id[0] += 1
                p.id = RealPhantomSet._next_id[0]
                API["add_phantom"] += 1
        new_ids = set([p.id for p in new_phantoms.values()])
        for p in self.phantoms:
            if p.id not in new_ids:
                API["erase"] += 1
        self.phantoms = [p for p in new_phantoms.values()]


sublime.Phantom = RealPhantom


class Box:
    def __init__(self):
        self.w_pt, self.h_pt = 595.0, 842.0


class FakeView:
    def __init__(self):
        self._s = sublime._Settings()
        self._st = {}
        self._size = 0

    def id(self): return 1
    def is_valid(self): return True
    def viewport_position(self): return (0.0, 0.0)
    def viewport_extent(self): return (900.0, 800.0)
    def settings(self): return self._s
    def style(self): return {"background": "#303841"}
    def set_status(self, k, v): self._st[k] = v
    def erase_status(self, k): self._st.pop(k, None)
    def set_read_only(self, ro): pass
    def run_command(self, name, args=None): self._size = len(args["text"])
    def size(self): return self._size

    def text_point(self, row, col):
        API["text_point"] += 1
        return row * 12


class FakeBackend:
    name = "mupdf"
    supports_invert = supports_tint = supports_links = supports_stext = True
    speed_factor = 1.0


# A resident page really is this big: an 800 px wide A4 page is ~150 KB of
# PNG, and base64 is a third again on top.
RASTER = "data:image/png;base64," + "A" * 200000


def make(n):
    v = V.Viewer(FakeView(), "/tmp/x.pdf", FakeBackend())
    v.ps = RealPhantomSet(v.view, "pdfpane")
    v.layout = Layout([Box() for _ in range(n)], chrome=24.0)
    v.layout.set_width(800)
    v.width = 800
    v.visible = (0, 3)
    v.view._size = n * 12
    # What a 64 MB budget holds: the rest of the document shows placeholders.
    for p in range(min(n, 320)):
        v.cache[p] = RASTER
    return v


def timed(fn, rounds=20):
    for k in API:
        API[k] = 0
    t = time.perf_counter()
    for i in range(rounds):
        fn(i)
    return (time.perf_counter() - t) / rounds * 1000


print("Sublime's own PhantomSet.update(), per apply_phantoms() call:")
print("%6s  %-26s %8s %8s %8s %8s %8s"
      % ("pages", "case", "ms", "txt_pt", "query", "add", "erase"))
for n in (338, 1000):
    v = make(n)
    v.apply_phantoms()

    def uncached(i, v=v):
        # Exactly what the shipped code did before: no point cache, no skip.
        v._points = []
        v._points_size = -1
        v._pushed = None
        v.apply_phantoms()

    ms = timed(uncached)
    print("%6d  %-26s %8.2f %8d %8d %8.1f %8.1f"
          % (n, "unchanged, no caching", ms, API["text_point"] / 20,
             API["query_phantoms"] / 20, API["add_phantom"] / 20,
             API["erase"] / 20))

    ms = timed(lambda i, v=v: v.apply_phantoms())
    print("%6d  %-26s %8.2f %8d %8d %8.1f %8.1f"
          % (n, "unchanged, as shipped", ms, API["text_point"] / 20,
             API["query_phantoms"] / 20, API["add_phantom"] / 20,
             API["erase"] / 20))

    def one_page(i, v=v, n=n):
        # A delivery: one page's raster arrives and its memo is dropped.
        v._html.pop(i % n, None)
        v.apply_phantoms()

    ms = timed(one_page)
    print("%6d  %-26s %8.2f %8d %8d %8.1f %8.1f"
          % (n, "one page redelivered", ms, API["text_point"] / 20,
             API["query_phantoms"] / 20, API["add_phantom"] / 20,
             API["erase"] / 20))
print()

# -- and now that none of it changes what is drawn -------------------------

v = make(338)
v.apply_phantoms()
before = [p.content for p in v.ps.phantoms]
for k in API:
    API[k] = 0
v.apply_phantoms()
check("an unchanged redraw is skipped entirely",
      API["query_phantoms"] == 0 and API["text_point"] == 0)
check("and leaves the phantoms exactly as they were",
      [p.content for p in v.ps.phantoms] == before)

for k in API:
    API[k] = 0
v.cache[100] = RASTER.replace("AAAA", "BBBB", 1)
v._html.pop(100, None)
v.apply_phantoms()
check("a page whose html changed is pushed", API["query_phantoms"] == 338,
      "add_phantom=%d erase=%d" % (API["add_phantom"], API["erase"]))
check("and only that page is redrawn", API["add_phantom"] == 1
      and API["erase"] == 1)
check("its content is the new html",
      v.ps.phantoms[100].content == v.html(100))

# The buffer being rewritten is the one thing the point cache must notice:
# Sublime reloads the PDF's own bytes into the tab, rebuild_buffer() puts the
# page numbers back, and every cached text point described the other buffer.
v.write_buffer()
for k in API:
    API[k] = 0
v.apply_phantoms()
check("a rewritten buffer forces a full push",
      API["text_point"] == 338 and API["query_phantoms"] == 338)

# A cheaper page count, to be sure the cache is keyed on the document and not
# merely on "have I run before".
v2 = make(4)
v2.apply_phantoms()
check("a short document pushes 4 phantoms", len(v2.ps.phantoms) == 4)

# -- a page that will never arrive does not look like one that will --------
#
# At the END of the file, deliberately. A block added in the middle of
# nav_probe.py once kept a viewer alive long enough for its own poll to
# write into the state a later check read, and made that probe fail one run
# in four. Checks that build their own viewer go last.
#
# `failed` was read in exactly one place until 2026-09-07 -- to stop
# re-requesting the page -- so page_html() handed a failed page the ordinary
# placeholder and it was pixel-identical to one still loading, forever.

v3 = make(8)
v3.cache.clear()
v3._html.clear()
loading = v3.html(3)
v3.failed.add(3)
v3._html.pop(3, None)
broken = v3.html(3)
check("a failed page does not look like a loading one", loading != broken)

w, h = v3.layout.page_size(3)
check("and declares the same box, so Layout never notices",
      ('width="%d"' % w) in broken and ('height="%d"' % h) in broken,
      "%dx%d" % (w, h))

check("its sheet is the failed one, not the placeholder",
      v3.failed_paper in broken and v3.placeholder not in broken)

# The memo is the half that is easy to get wrong. Every writer of the cache
# has to drop the matching html, and entering `failed` is now such a writer
# -- it changes what the page LOOKS like. Driven through the real delivery
# path rather than by setting the flag, because that is the code that has to
# remember.
v4 = make(8)
v4.cache.clear()
v4._html.clear()
v4.apply_phantoms()
was = v4.ps.phantoms[2].content
v4.deliver(v4.generation, v4.width, v4.invert, v4.tint, [2], {}, None)
sublime.drain()
v4.apply_phantoms()
check("a batch that comes back empty marks the page failed", 2 in v4.failed)
check("and the phantom already on screen is replaced",
      v4.ps.phantoms[2].content != was)
check("and its neighbour still shows the ordinary placeholder",
      v4.placeholder in v4.html(1)
      and v4.failed_paper not in v4.html(1))

print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)

"""What apply_phantoms() costs, at 338 pages and at 1000.

The review asked whether re-pushing a phantom for every page of the document
three to five times a second is a problem, and said to measure it before
deciding. It is measured here against Sublime's OWN PhantomSet, copied out of
`Lib/python33/sublime.py` of the installed ST 4200 into buffer_view.py -- the
harness stub is a one-line no-op, so without the real algorithm the
interesting half of the question is invisible.

What it says:

  * The diff works. One page changed out of 338 costs zero add_phantom and
    zero erase_phantom_by_id calls: nothing is redrawn that did not change,
    and that part is left alone.
  * What is paid regardless is O(pages): one view.text_point() per page to
    build the list, and one query_phantoms() carrying every phantom id. The
    Python side of that is ~0.5 ms at 338 pages and ~1.5 ms at 1000; the API
    crossings are on top and cannot be measured from here, which is the
    reason to cut them rather than to argue about them.

So the viewer caches the text points (they move when the buffer is
rewritten, which view.size() notices, and when the find panel's host line is
spliced, which shifts them in place -- suffix_probe.py holds that half) and
skips the push outright when the content list is the same objects as the one
already up. This probe measures both, and then checks that neither changes
what is drawn.

From 2026-09-13 every page had a second phantom, its title, so the list was
twice as long. Measured here then, three runs each: a push that redraws one
page went from 0.5 to 0.9 ms at 338 pages, from 1.1-1.8 to 2.5-2.6 ms at 782
and from 1.4 to 3.3 ms at 1000; a skipped push at 782 from 0.2-0.4 to 0.3
ms. The fold (2026-11-20) put the title in the page's own phantom, its first
row, and the list is one per page again (rows fo1, fo3, fo4, fo12 below).

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 phantom_probe.py
"""
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import PdfPane.core.viewer as V
from PdfPane.core.layout import Layout
from buffer_view import API, Phantoms, RealPhantom, RealPhantomSet
import laid_out

FAIL = []


def check(label, ok, detail=""):
    print("%-56s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


sublime.Phantom = RealPhantom


class Box:
    def __init__(self):
        self.w_pt, self.h_pt = 595.0, 842.0


# A buffer of empty lines whose points never move -- text_point is row * 12
# -- so the phantoms stay where they were put. buffer_view.BufferView is the
# view whose text moves them.
class FakeView(Phantoms):
    line_px = 18.0                      # round 18's line height
    extent = None                       # what layout_extent() answers

    _ids = [0]

    def __init__(self):
        sublime.made(self)            # open in a window (15g: liveness)
        Phantoms.__init__(self)
        self._s = sublime._Settings()
        self._st = {}
        self._size = 0
        # Its own id, so its own buffer: the phantoms are the buffer's
        # (sublime.ViewPhantoms), and the eraser finds a buffer's views by
        # it (viewer.live_views). They all answered 1 until 2026-11-23.
        FakeView._ids[0] += 1
        self._id = FakeView._ids[0]

    def id(self): return self._id
    def line_height(self): return self.line_px
    def layout_extent(self): return self.extent
    def is_valid(self): return True
    def viewport_position(self): return (0.0, 0.0)
    def em_width(self): return 8.25  # the shield's 11 (Consolas, rig RI-4)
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

    def text_to_layout(self, point):
        """Its rows those of `extent` (the reload-place design's fixture
        class, 9.1): the Layout's pages as far as the extent reaches -- the
        part laid out (a zoom's push before its re-layout leaves the extent
        short) -- and the rows past it at the extent's end; with no extent,
        every point at 0, as before."""
        if self.extent is None:
            return (0.0, 0.0)
        top = laid_out.row_top(self, point // 12, 0.0)
        return (0.0, min(top, float(self.extent[1])))


class FakeBackend:
    name = "mupdf"
    supports_invert = supports_tint = supports_links = supports_stext = True
    supports_pictures = False    # no scan: Copy > Image is not this probe's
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
    v.tab_place.visible = (0, 3)
    v._ranges = [v.tab_place.visible]
    v.view._size = n - 1                # what write_buffer writes
    # What a 64 MB budget holds: the rest of the document shows placeholders.
    for p in range(min(n, 320)):
        v.cache[p] = RASTER
    return v


# One phantom per DRAWN page (the fold, 2026-11-20; the drawn window,
# 2026-12-02): the page's body, its title the first row -- its slot in the
# record, ("page", i).
def page_of(v, page):
    return v.ps.phantoms[v._slots.index(("page", page))]


def title_of(v, page):
    """The header read out of the page's body: the div right after
    BODY_OPEN, before the page's own div (inline pages: the gap, the title
    at its bottom)."""
    body = page_of(v, page).content
    found = re.match(re.escape(V.overlay.BODY_OPEN)
                     + r'(<div[^>]*font-size:[^>]*>[^<]*</div>)<div', body)
    return found.group(1) if found else ""


def timed(fn, view, rounds=20):
    # Less what the view's side of PhantomSet cost: in the editor those are
    # API calls, and buffer_view.Phantoms charges them to the fake.
    for k in API:
        API[k] = 0
    view.fake_seconds = 0.0
    t = time.perf_counter()
    for i in range(rounds):
        fn(i)
    return (time.perf_counter() - t - view.fake_seconds) / rounds * 1000


print("Sublime's own PhantomSet.update(), per apply_phantoms() call:")
print("%6s  %-26s %8s %8s %8s %8s %8s"
      % ("pages", "case", "ms", "txt_pt", "query", "add", "erase"))
for n in (338, 782, 1000):
    v = make(n)
    v.apply_phantoms()

    def uncached(i, v=v):
        # Exactly what the shipped code did before: no point cache, no skip.
        v._points = []
        v._points_size = -1
        v._pushed = None
        v.apply_phantoms()

    ms = timed(uncached, v.view)
    print("%6d  %-26s %8.2f %8d %8d %8.1f %8.1f"
          % (n, "unchanged, no caching", ms, API["text_point"] / 20,
             API["query_phantoms"] / 20, API["add_phantom"] / 20,
             API["erase"] / 20))

    ms = timed(lambda i, v=v: v.apply_phantoms(), v.view)
    print("%6d  %-26s %8.2f %8d %8d %8.1f %8.1f"
          % (n, "unchanged, as shipped", ms, API["text_point"] / 20,
             API["query_phantoms"] / 20, API["add_phantom"] / 20,
             API["erase"] / 20))

    def one_page(i, v=v, n=n):
        # A delivery: one page's raster arrives and its memo is dropped.
        v._html.pop(i % n, None)
        v.apply_phantoms()

    ms = timed(one_page, v.view)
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

# fo12, per SLOT (the drawn window): until 2026-12-02 every page was a
# phantom, and the row redrew page 100. Now the view is at the top, so the
# first block is drawn and page 100 lies in a spacer: a DRAWN page whose
# html changed is pushed and alone redrawn, and a spacer's page whose html
# changed pushes nothing (it has no phantom to redraw).
for k in API:
    API[k] = 0
v.cache[10] = RASTER.replace("AAAA", "BBBB", 1)
v._html.pop(10, None)
v.apply_phantoms()
# The trusted path (the apply_phantoms CPU fix, 2026-11-23): `_pushed`
# proves where the phantoms are, so no query of every id -- the canary's one
# id, the last slot's, and no PhantomSet diff.
check("fo12 a drawn page whose html changed is pushed (one phantom a slot)",
      API["query_phantoms"] == 1 and API["update"] == 0,
      "query=%d update=%d" % (API["query_phantoms"], API["update"]))
check("and only that page is redrawn", API["add_phantom"] == 1
      and API["erase"] == 1)
check("its content is the new html",
      page_of(v, 10).content == v.html(10))
for k in API:
    API[k] = 0
v.cache[100] = RASTER.replace("AAAA", "CCCC", 1)
v._html.pop(100, None)
v.apply_phantoms()
check("fo12 a spacer's page whose html changed pushes nothing",
      ("page", 100) not in v._slots and API["add_phantom"] == 0
      and API["erase"] == 0, "add=%d erase=%d" % (API["add_phantom"],
                                                   API["erase"]))
slots = len(v._slots)

# The buffer being rewritten is the one thing the point cache must notice:
# Sublime reloads the PDF's own bytes into the tab, rebuild_buffer() puts the
# page lines back, and every cached text point described the other buffer.
# Every page's point is read again, and the full path asks where every SLOT
# is (it asked every page's while each page was one).
v.write_buffer()
for k in API:
    API[k] = 0
v.apply_phantoms()
check("fo12 a rewritten buffer forces a full push",
      API["text_point"] == 338 and API["query_phantoms"] == slots
      and slots < 338, "text_point=%d query=%d slots=%d"
      % (API["text_point"], API["query_phantoms"], slots))

# A cheaper page count, to be sure the cache is keyed on the document and not
# merely on "have I run before".
v2 = make(4)
v2.apply_phantoms()
check("fo12 a short document pushes 4 phantoms, one a page",
      len(v2.ps.phantoms) == 4)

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
was = page_of(v4, 2).content
v4.deliver(v4.generation, v4.width, v4.invert, v4.tint, [2], {}, None)
sublime.drain()
v4.apply_phantoms()
check("a batch that comes back empty marks the page failed", 2 in v4.failed)
check("and the phantom already on screen is replaced",
      page_of(v4, 2).content != was)
check("and its neighbour still shows the ordinary placeholder",
      v4.placeholder in v4.html(1)
      and v4.failed_paper not in v4.html(1))

# -- the page title: the first row of the page's own phantom ---------------
#
# Since 2026-09-13 the buffer's lines are empty, and each page carries a
# title -- "page 3 of 338 · 2.1 Methods". Since the fold (2026-11-20) it is
# the first row of the page's block phantom, at the head of its body.

def visible(title):
    return re.search(r'">([^<]*)</div>$', title).group(1)

def quiet(v):
    # poll() is driven below for its title half only: no reload (it never
    # reloads a file it does not see whole, whatever its mtime), no render
    # scheduling, no status bar.
    v._complete_on_disk = lambda: False
    v.sync_wanted = v.update_status = lambda: None

v5 = make(6)
quiet(v5)
v5.apply_phantoms()
got = v5.ps.phantoms
check("fo1 one phantom per page", len(got) == 6, "%d for 6 pages" % len(got))
check("ib1 each INLINE, with the page's handler",
      [p.layout for p in got] == [sublime.LAYOUT_INLINE] * 6
      and all(p.on_navigate == v5._navigate for p in got),
      repr([p.layout for p in got]))
check("fo1 each at the page line's own point",
      all(got[i].region.a == got[i].region.b == v5._points[i]
          for i in range(6)))
# Row ib1's last arm (inline pages): never the one-point state -- over a
# buffer that is not one line per page, apply_phantoms pushes nothing.
# Revert: the push kept (N phantoms at one point).
v12 = make(6)
v12.view._size = 0                      # an empty buffer: not ours
v12.apply_phantoms()
check("ib1 nothing pushed while the buffer is not ours",
      v12.ps.phantoms == [] and not v12.phantoms_up(),
      "%d phantoms" % len(v12.ps.phantoms))
check("fo1 each body: BODY_OPEN, the title div, the page div",
      all(p.content.startswith(V.overlay.BODY_OPEN + title_of(v5, i)
                               + "<div")
          and title_of(v5, i) and p.content.endswith("</body>")
          for i, p in enumerate(got)), got[0].content[:160])
check("with no outline a title is the number alone",
      visible(title_of(v5, 2)) == "page 3 of 6",
      repr(visible(title_of(v5, 2))))

# The outline arrives long after the pages, through the text worker's
# delivery -- driven here through that path, because it is the code that
# has to remember to re-push.
for k in API:
    API[k] = 0
v5.deliver_text(v5.doc_gen, v5.search_gen, ("outline", v5._outline_gen),
                [(1, "2.1 Methods", 3)], None)
check("fo3 the outline arriving re-titles the pages it covers",
      visible(title_of(v5, 2)) == u"page 3 of 6 · 2.1 Methods"
      and visible(title_of(v5, 5))
      == u"page 6 of 6 · 2.1 Methods",
      repr(visible(title_of(v5, 2))))
check("a page before the first section keeps its number alone",
      visible(title_of(v5, 1)) == "page 2 of 6")
check("fo3 and only those four pages' bodies are redrawn",
      API["add_phantom"] == 4 and API["erase"] == 4,
      "add=%d erase=%d" % (API["add_phantom"], API["erase"]))

# A change of the editor's font: the title's px are pinned (the fold), so
# nothing is pushed again, at the shipped 4 px line or any other.
page_px = v5.layout.page_size(0)[0]
# One pixel past the paper and its pad: what Sublime lays a block phantom
# out at (round 18d: a 300 px block, layout 301).
v5.view.extent = (page_px + v5._pad + 1, v5.layout.total_height())
v5.poll()
sublime.drain()
TITLE_PX = "padding-top:8px; height:14px; font-size:11px; line-height:12px;"
for line_px in (4.0, 13.0):
    for k in API:
        API[k] = 0
    v5.view.line_px = line_px
    v5.poll()
    sublime.drain()
    v5.apply_phantoms()
    check("fo2 at a %d px line the title keeps its px, nothing redrawn"
          % line_px, TITLE_PX in title_of(v5, 0)
          and API["add_phantom"] == 0 and API["erase"] == 0,
          "%r add=%d" % (title_of(v5, 0)[:90], API["add_phantom"]))
v5.view.line_px = 18.0

# A reload's read keeps the outline (the section drop, Part 1): the old one
# stands with the old layout it describes until the landing installs the
# new one. It forgot it here until 2026-11-21, and the sections left every
# title, and the bar, for the read and the worker's reads after it.
v5._drop_text()
v5.apply_phantoms()
check("a reload's read keeps the sections on the titles",
      visible(title_of(v5, 2)) == u"page 3 of 6 \u00b7 2.1 Methods"
      and v5.outline_state == "ready",
      repr((visible(title_of(v5, 2)), v5.outline_state)))

v6 = make(3)
quiet(v6)
v6.apply_phantoms()
long_section = "A section whose title runs on " * 12
v6.deliver_text(v6.doc_gen, v6.search_gen, ("outline", v6._outline_gen),
                [(1, long_section, 1)], None)
first = title_of(v6, 0)
check("a section too long for the paper is cut, with an ellipsis",
      visible(first).endswith(u"…"), repr(visible(first)[-20:]))
check("and the whole title rides on the title's own div",
      first.startswith(u'<div title="page 1 of 3 · ' + long_section.strip())
      and page_of(v6, 0).content.startswith(V.overlay.BODY_OPEN + first))

# The budget is the paper's width: a zoom or a refit moves it. Both widths
# past the 900 px viewport, so the pad is 0 on both sides -- a narrower page
# that is still centred changes the pad too, and the pad drops the memo by
# itself, which is how a first version of this check passed with the width
# taken out of the memo's inputs.
v6.layout.set_width(1600)
v6.apply_phantoms()
wide = len(visible(title_of(v6, 0)))
v6.layout.set_width(1000)
v6.apply_phantoms()
narrow = len(visible(title_of(v6, 0)))
check("a narrower page cuts its title shorter, pad or no pad",
      narrow < wide and v6._pad == 0,
      "%d -> %d characters, pad %d" % (wide, narrow, v6._pad))
v6.layout.set_width(800)
v6.apply_phantoms()

# The budget is an estimate, so poll() compares the layout's width with the
# paper's and tightens it when a title ran past.
shown = len(visible(first))
v6.view.extent = (page_px + v6._pad + 300, v6.layout.total_height())
v6.poll()
sublime.drain()
check("fo4 a title seen running past its page tightens the estimate",
      v6._title_scale > 1.0, "%.2f" % v6._title_scale)
check("fo4 and the re-pushed bodies carry the shorter title",
      len(visible(title_of(v6, 0))) < shown,
      "%d -> %d characters" % (shown, len(visible(title_of(v6, 0)))))
# A width the titles cannot explain: every reading is new and none improves.
scales = []
for extra in range(1, 60):
    v6.view.extent = (page_px + v6._pad + 300 + extra,
                      v6.layout.total_height())
    v6.poll()
    sublime.drain()
    scales.append(v6._title_scale)
check("and a width that never improves stops at the bound",
      scales[-1] == V.overlay.TITLE_SCALE_MAX and len(set(scales)) <= 10,
      "%d distinct scales, last %.2f" % (len(set(scales)), scales[-1]))

# One bad reading costs one zoom level at most: the estimate belongs to the
# paper and the font it was tightened against.
v6.layout.set_width(1000)
v6.apply_phantoms()
check("a zoom after a tightening resets the estimate",
      v6._title_scale == 1.0, "%.2f" % v6._title_scale)

# The pixel of tolerance on its own. Not in the font-change tick above: a
# new line height resets the estimate, which hid a tightening there, and a
# first version of this check passed with the pixel taken away.
v10 = make(3)
quiet(v10)
v10.apply_phantoms()
v10.view.extent = (page_px + v10._pad + 1, v10.layout.total_height())
v10.poll()
sublime.drain()
check("and a layout one pixel past the paper and its pad tightens nothing",
      v10._title_scale == 1.0, "%.2f" % v10._title_scale)

# poll() reads the width on the async thread, and a reading can be one
# taken in the middle of a zoom. _tighten_titles decides from the width it
# reads itself, on the UI thread, when it runs.
v7 = make(3)
quiet(v7)
v7.apply_phantoms()
v7.view.extent = (page_px + v7._pad + 300, v7.layout.total_height())
v7.poll()                               # a stale, overflowing reading...
v7.view.extent = (page_px + v7._pad + 1, v7.layout.total_height())
sublime.drain()                         # ...settled by the time it runs
check("a stale overflowing reading followed by a settled one tightens "
      "nothing", v7._title_scale == 1.0, "%.2f" % v7._title_scale)

# poll()'s callbacks can land after close(), which took the phantoms down.
# None may put them back: a change of line height (the font tick's
# restore), nor a tightening.
v8 = make(3)
quiet(v8)
v8.apply_phantoms()
v8.view.extent = (page_px + v8._pad + 1, v8.layout.total_height())
v8.poll()
v8.view.line_px = 13.0
v8.poll()                               # a change of line height
v8.close()
sublime.drain()
check("a line-height change before close() puts nothing back",
      v8.ps.phantoms == [], "%d phantoms" % len(v8.ps.phantoms))

v9 = make(3)
quiet(v9)
v9.apply_phantoms()
v9.view.extent = (page_px + v9._pad + 300, v9.layout.total_height())
v9.poll()                               # schedules a tightening
v9.close()
sublime.drain()
check("nor does a tightening scheduled before it",
      v9.ps.phantoms == [] and v9._title_scale == 1.0,
      "%d phantoms, scale %.2f" % (len(v9.ps.phantoms), v9._title_scale))

# Row fo3: the memo. The body carries the title, so every input of a title
# -- the per-character scale, the pad, the page count, and the outline above
# -- gives the page's body the new title, and a rebuild that changes nothing
# pushes nothing. Revert: `_titles.clear()` without `_html.clear()` -- the
# body keeps the old title.
v11 = make(6)
quiet(v11)
v11.apply_phantoms()
v11.deliver_text(v11.doc_gen, v11.search_gen, ("outline", v11._outline_gen),
                 [(1, "A section whose title runs on " * 8, 1)], None)
was = visible(title_of(v11, 0))
v11._title_scale = 1.5
v11.apply_phantoms()
check("fo3 a scale change gives the body the shorter title",
      len(visible(title_of(v11, 0))) < len(was),
      "%d -> %d" % (len(was), len(visible(title_of(v11, 0)))))
pad_before = v11._pad
v11.view.viewport_extent = lambda: (1000.0, 800.0)
v11.apply_phantoms()
check("fo3 a pad change gives the body the title at the new pad",
      v11._pad != pad_before
      and "padding-left:%dpx;" % v11._pad in title_of(v11, 0),
      "pad %d %r" % (v11._pad, title_of(v11, 0)[:100]))
v11.layout.boxes.append(Box())
v11.layout._invalidate()
v11.view._size = 6
v11.apply_phantoms()
check("fo3 a count change gives the body the new count",
      visible(title_of(v11, 0)).startswith("page 1 of 7")
      and len(v11.ps.phantoms) == 7,
      "%r, %d phantoms" % (visible(title_of(v11, 0))[:20],
                           len(v11.ps.phantoms)))
v11._html.clear(), v11._titles.clear()
for k in API:
    API[k] = 0
v11.apply_phantoms()
check("fo3 an identical rebuild adds nothing",
      API["add_phantom"] == 0 and API["erase"] == 0,
      "add=%d erase=%d" % (API["add_phantom"], API["erase"]))

# Row ap0 (the apply_phantoms CPU fix, S1): the harness counts every push's
# queries by id (sublime.PUSHES): a trusted push makes no PhantomSet update
# and asks ONE id, the canary. This probe must have run at least one, or its
# rows proved nothing about the trusted path. Red under: the trusted path
# reverted; a fixture whose record ids are None (every canary False).
check("ap0 at least one push took the trusted path",
      sublime.PUSHES["trusted"] >= 1, repr(sublime.PUSHES))

print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)

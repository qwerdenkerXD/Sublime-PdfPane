"""Probe: drive M4 end to end with only Sublime faked.

The backend is the REAL MuPDF one, the PDF is the real fixture, and synctex
is the real binary -- so what this exercises is the wiring: does the index
retain line boxes, do the hotspots appear in the phantom html, does a forward
search land on the right page and set a flash, does a click on a hotspot
resolve back to the right .tex line.

None of that is reachable from tests/, which must never import sublime.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 synctex_probe.py
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import PdfPane.viewer as V
from PdfPane.layout import Layout
from PdfPane.renderer import detect_backend

HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(os.path.realpath(os.path.join(HERE, "PdfPane")),
                   "tests", "fixtures", "synctex")
PDF = os.path.join(FIX, "main.pdf")
CHAPTER = os.path.join(FIX, "chapter.tex")

WIDTH = 800
FAILURES = []


def check(label, ok, detail=""):
    print("%-46s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAILURES.append(label)


class FakeView:
    def __init__(self):
        self._status = {}
        self._settings = sublime._Settings()
        self.window_ = FakeWindow()

    def id(self): return 1
    def is_valid(self): return True
    def window(self): return self.window_
    def viewport_position(self): return (0.0, self.scroll)
    def viewport_extent(self): return (float(WIDTH) + 40, 900.0)
    def set_viewport_position(self, pos, animate): self.scroll = pos[1]
    def text_point(self, row, col): return row
    def set_status(self, k, v): self._status[k] = v
    def erase_status(self, k): self._status.pop(k, None)
    def settings(self): return self._settings
    def style(self): return {"background": "#303841", "foreground": "#d8dee9"}
    def size(self): return 0

    scroll = 0.0


class FakeWindow:
    def __init__(self): self.opened = []
    def open_file(self, spec, flags=0, group=-1): self.opened.append(spec)
    def views(self): return []
    def focus_view(self, view): pass


def settle(v, rounds=60):
    """Let the text worker run and deliver, the way Sublime's loop would."""
    for _ in range(rounds):
        with v.text_cond:
            v._text_wake = True
            v.text_cond.notify()
        time.sleep(0.01)
        sublime.drain()


def wait_for(predicate, rounds=200):
    for _ in range(rounds):
        sublime.drain()
        if predicate():
            return True
        time.sleep(0.02)
    return False


backend = detect_backend("mupdf")
view = FakeView()
v = V.Viewer(view, PDF, backend)
v.layout = Layout(backend.geometry(PDF), chrome=24.0)
v.layout.set_width(WIDTH)
v.width = WIDTH
v.visible = (0, 2)

check("synctex binary found", V.synctex_tool() is not None,
      str(V.synctex_tool()))
check("sidecar found beside the fixture", v.find_sidecar() is not None,
      os.path.basename(v.sync_sidecar or ""))
check("inverse search is usable here", v.sync_usable())
check("but the page is inert until asked", not v.hotspots_wanted(),
      "mode=%s" % v.sync_mode())

# Page 1 is rendered and drawn BEFORE the index arrives, which is the real
# order: the raster comes back in tens of milliseconds and the whole-document
# text index takes seconds. Its phantom therefore exists without hotspots,
# and the index has to drop that memo or the page stays silently unclickable.
v.cache[0] = v.placeholder
drawn_early = v.html(0)

v.arm_hotspots()
wait_for(lambda: v.index_state != "absent")
settle(v)
check("the tool probe armed the index", v.index_state == "complete",
      v.index_state)
check("index retained line boxes", bool(v.line_boxes),
      "pages=%s spans=%s" % (sorted(v.line_boxes),
                             [len(b) // 4 for _, b in
                              sorted(v.line_boxes.items())]))


def tex_hrefs_of(page):
    """The row anchors on a page.

    Every anchor carries the same href since M8 -- identity comes from the
    coordinates -- so they are counted rather than matched, and the
    page-sized fallback band is excluded by its size.
    """
    w, h = v.layout.page_size(page)
    bands, hrefs, _titles = v.page_bands(page, w, h)
    return [href for band, href in zip(bands, hrefs)
            if href == V.CLICK_HREF and not (band[2] >= w and band[3] >= h)]


v.cache[1] = v.placeholder
page2_spans = v.line_boxes[1]
# Put page 2 on screen, so the viewport-slice arithmetic has something
# consistent to work with -- targets are only built for what can be aimed at.
view.scroll = v.layout.offsets()[1]
v.arm_click()
check("arming puts targets on the page", len(tex_hrefs_of(1)) >= 3,
      "%d spans" % len(tex_hrefs_of(1)))
check("they reach the phantom html", V.CLICK_HREF in v.html(1),
      "%d bytes" % len(v.html(1)))
# The memo is what the phantom is built from, so a page drawn before its
# boxes arrived must have lost it -- otherwise its clicks vanish for the
# life of the tab, with no symptom at all.
# The page drawn before its rows arrived had exactly one anchor -- the
# page-sized fallback -- and has to gain the rest, or its clicks are lost
# for the life of the tab with no symptom at all.
check("including a page drawn before the index arrived",
      drawn_early.count('<a href="%s">' % V.CLICK_HREF) == 1
      and v.html(0).count('<a href="%s">' % V.CLICK_HREF) > 1,
      "%d anchors before, %d after"
      % (drawn_early.count('<a href="%s">' % V.CLICK_HREF),
         v.html(0).count('<a href="%s">' % V.CLICK_HREF)))
check("and the status bar says what to do",
      "click one of the highlighted lines"
      in (view._status.get("pdfpane_sync") or ""),
      view._status.get("pdfpane_sync"))
check("armed targets are visible, not transparent",
      V.BAND_TEX_ARMED in v.html(1))
# The whole page is a focus target, first in the order so everything else
# outranks it: a press on the picture has to focus the tab, or the next key
# goes to whatever pane the reader came from.
# The page is a click target only while the tab is unfocused, and it asks
# the pointer to stay an arrow -- a page that reports itself as a hyperlink
# is a lie about the document.
# ... and where there ARE rows, the page-sized band is gone. That band is
# what put the hand pointer over the whole sheet, and an anchor is exactly
# where the hand appears -- one minihtml function hit-tests the point for
# both -- so removing it is the difference between "this page is a link"
# and "these words are".
w1, h1 = v.layout.page_size(1)
bands1, hrefs1, _t1 = v.page_bands(1, w1, h1)
page_sized = [b for b, href in zip(bands1, hrefs1)
              if href == V.CLICK_HREF and b[2] >= w1 and b[3] >= h1]
check("a page with rows carries no page-sized anchor", not page_sized,
      "%d" % len(page_sized))
# A rendered page with no rows to anchor -- not indexed yet, or a scan with
# no text at all -- keeps the page-sized band, or clicking it in a split
# window would not bring the pane forward.
kept_rows = v.row_boxes.pop(1)
v._html.pop(1, None)
bare, bare_hrefs, _bt = v.page_bands(1, w1, h1)
check("but a page with no rows still does, so a press still focuses",
      any(href == V.CLICK_HREF and b[2] >= w1 and b[3] >= h1
          for b, href in zip(bare, bare_hrefs)))
v.row_boxes[1] = kept_rows
v._html.pop(1, None)
# A page whose raster is not resident shows a placeholder: no glyphs under
# the cursor, so no click targets. Building them for the whole document is
# what turned a zoom step on a 338-page file into 145 ms of blocked UI.
check("a page with no raster gets none even while armed",
      not tex_hrefs_of(2), "%d spans" % len(tex_hrefs_of(2)))
# A resident page the reader has scrolled past is not a page they can aim
# at: tiling those cost 180 ms of UI thread and tens of thousands of rows
# no press could reach.
v.cache[0] = v.placeholder
v.visible = (1, 1)
v._html.pop(0, None)
check("an off-screen page gets none either", not tex_hrefs_of(0),
      "%d spans" % len(tex_hrefs_of(0)))
v.visible = (0, 2)
v._html.pop(0, None)

# A dense page must not carry more targets than a page will answer: 70 of
# them fire in the editor and 199 do not, so the cap is what stands between
# "click a line" and a page that responds to nothing.
import array as _array
page2_rows = v.row_boxes[1]
v.row_boxes[1] = _array.array("f")
for k in range(400):
    top = 40.0 + k * 2.0
    v.row_boxes[1].extend((70.0, top, 300.0, top + 1.5))
v._html.pop(1, None)
count = len(tex_hrefs_of(1))
check("every visible row gets an anchor by default", count > 200,
      "%d anchors" % count)
sublime.load_settings("PdfPane.sublime-settings")["synctex_max_targets"] = 40
v._html.pop(1, None)
check("and the ceiling is there for anyone who needs it",
      len(tex_hrefs_of(1)) == 40, "%d anchors" % len(tex_hrefs_of(1)))
sublime.load_settings("PdfPane.sublime-settings")["synctex_max_targets"] = 0
v._html.pop(1, None)
# Emission order is load-bearing: a crowd of rows whose painted positions
# run backwards answers only its first press.
tops = [int(chunk.split("top:-")[1].split("px")[0])
        for chunk in v.html(1).split("<div style=\"line-height")[1:]]
check("anchors are emitted top to bottom",
      tops == sorted(tops, reverse=True), "%s..." % tops[:6])
v.row_boxes[1] = page2_rows
v._html.pop(1, None)

# Overlap USED to be expressed as emission order: of two <a> rows on the
# same pixels the later one takes the press, so a link had to be emitted
# after every line target or a cross-reference stopped working the moment
# inverse search was armed over it. That rule is retired. Both anchors now
# carry the same href, the press arrives with its coordinates, and _link_at
# decides -- so whichever anchor minihtml picks, the answer is the same.
from PdfPane.renderer import PageLink

span = tuple(v.line_boxes[1][8:12])
v.links_by_page[1] = [PageLink(1, span, 2, None)]
v._html.pop(1, None)
mid = ((span[0] + span[2]) / 2.0, (span[1] + span[3]) / 2.0)
check("a link over a line is found by the point, not by the order",
      v._link_at(1, *mid) == 0)
check("and the line under it is still anchored",
      len(tex_hrefs_of(1)) > 1, "%d anchors" % len(tex_hrefs_of(1)))
check("a point off the link finds no link at all",
      v._link_at(1, span[0] - 40.0, mid[1]) is None)
check("and the link's tooltip says where it goes",
      "Go to page 3" == V._link_label(v.links_by_page[1][0]),
      V._link_label(v.links_by_page[1][0]))
v.links_by_page.pop(1, None)
v._html.pop(1, None)

# Cancelling no longer takes the anchors away, and that is the change: they
# are not inverse-search targets any more, they are where the text is. A
# plain press focuses the pane, ctrl+shift asks synctex, and neither needs a
# mode -- which is what always-on targets were rejected for at M4.
v.disarm_click()
check("cancelling leaves the anchors where the text is",
      len(tex_hrefs_of(1)) >= 2, "%d anchors" % len(tex_hrefs_of(1)))
check("and the page still carries no page-sized one",
      not [b for b, href in zip(*v.page_bands(1, w1, h1)[:2])
           if href == V.CLICK_HREF and b[2] >= w1 and b[3] >= h1])
v.arm_click()

# -- forward search ---------------------------------------------------------

v.forward_search(CHAPTER, 5)
wait_for(lambda: v.flash is not None)
check("forward search flashed a band", v.flash is not None, str(v.flash))
check("forward search landed on page 2",
      v.flash is not None and v.flash[0] == 1,
      "page %s" % (v.flash[0] + 1 if v.flash else None))
check("forward search reported it",
      "page 2" in (view._status.get("pdfpane_sync") or ""),
      view._status.get("pdfpane_sync"))
page_w, page_h = v.layout.page_size(1)
bands, _hrefs, _titles = v.page_bands(1, page_w, page_h)
check("the flash is drawn as a band", len(bands) > len(tex_hrefs_of(1)),
      "%d bands" % len(bands))


# Two searches inside FLASH_MS: the first band must not be left baked into
# the memoised html of a page nothing will repaint again.
def painted_flash_pages():
    return [i for i in range(v.n_pages())
            if "pdfpane" in v.html(i) and BAND_FLASH_MARK in v.html(i)]


BAND_FLASH_MARK = V.BAND_FLASH
v.forward_search(CHAPTER, 5)
wait_for(lambda: v.flash is not None and v.flash[0] == 1)
v.forward_search(CHAPTER, 10)
wait_for(lambda: v.flash is not None and v.flash[0] == 2)
check("only one page carries a flash band", len(painted_flash_pages()) == 1,
      "pages %s" % painted_flash_pages())

sublime.drain_delayed()          # as if FLASH_MS had elapsed
check("the flash clears itself", v.flash is None)
check("and leaves no band behind", not painted_flash_pages(),
      "pages %s" % painted_flash_pages())

# -- inverse search ---------------------------------------------------------

# Click the lowest span on page 2. That is "Beta paragraph two", which
# chapter.tex sets on line 7 -- so this checks the answer, not just that an
# answer arrived: a hotspot that resolved by page rather than by position
# would come back with the section heading's line instead.
boxes = v.line_boxes[1]
targets = [(i, tuple(boxes[i * 4:i * 4 + 4])) for i in range(len(boxes) // 4)]
print("   page 2 spans:", targets)
index = max(range(len(targets)), key=lambda i: targets[i][1][3])
v.inverse_search(1, index)
check("the click disarms the page", not v.sync_armed)
wait_for(lambda: view.window_.opened)
opened = view.window_.opened[-1] if view.window_.opened else ""
check("inverse search opened a .tex", opened.startswith(FIX), opened)
check("inverse search chose chapter.tex", "chapter.tex" in opened, opened)
check("inverse search found the right line",
      opened.endswith("chapter.tex:7:1"), opened)

# -- twice in a row, across a rebuild ---------------------------------------
#
# "Inverse search worked once and I cannot reproduce it" -- the sequence a
# LaTeX reader actually performs: arm, click, rebuild the PDF, arm again.
# The rebuild drops everything derived from the text, and whether it is
# rebuilt was gated on targets being on the page AT THAT MOMENT, which in
# armed mode they never are.

v.arm_click()
check("it arms a second time", v.sync_armed and len(tex_hrefs_of(1)) >= 3,
      "%d spans" % len(tex_hrefs_of(1)))
v.disarm_click()

# The shipped reload path, not a copy of it: this is what poll() calls when
# the PDF changes on disk.
v.reload()
check("a rebuild drops the line boxes", not v.line_boxes)
wait_for(lambda: v.layout is not None and v.index_state != "absent")
settle(v)
check("and the index comes back on its own", v.index_state == "complete",
      v.index_state)
check("with the line boxes", bool(v.line_boxes),
      "%d pages" % len(v.line_boxes))
v.cache[1] = v.placeholder
v.arm_click()
check("so it still arms after a rebuild", len(tex_hrefs_of(1)) >= 3,
      "%d spans" % len(tex_hrefs_of(1)))
v.disarm_click()

# -- a document with no synctex data ----------------------------------------

plain = os.path.join(os.path.dirname(FIX), "outline.pdf")
v2 = V.Viewer(FakeView(), plain, backend)
v2.layout = Layout(backend.geometry(plain), chrome=24.0)
v2.layout.set_width(WIDTH)
v2.find_sidecar()
check("a PDF without synctex arms nothing", not v2.sync_usable())
v2.arm_hotspots()
settle(v2, rounds=5)
check("and indexes nothing", v2.index_state == "absent", v2.index_state)
v2.forward_search(os.path.join(FIX, "main.tex"), 12)
wait_for(lambda: v2.view._status.get("pdfpane_sync"))
check("and says why", "-synctex=1" in (v2.view._status.get("pdfpane_sync")
                                       or ""),
      v2.view._status.get("pdfpane_sync"))

# -- the WSL branch, which this machine never takes on its own -------------
#
# On Windows, find_tool() reports mode "wsl" and every path crosses the
# boundary in both directions. Nothing here does, so that whole branch went
# unexercised -- and shipped a NameError that killed SyncTeX for a whole
# session, with the traceback going to a console nobody was watching. This
# forces it.

from PdfPane.renderer import ToolSpec

real_find_tool = V.find_tool
V.find_tool = lambda name, override=None, probe_login_shell=True: ToolSpec(
    name, list(V.synctex_tool.__globals__.get("_argv_for_probe", ["synctex"])),
    "wsl", "synctex 1.5")
V.wsl_distro = lambda: "Ubuntu"
V.forget_synctex()

spec = V.synctex_tool()
check("a wsl-mode tool is discovered without raising",
      spec is not None and spec.mode == "wsl", str(spec))
check("a WSL source path comes back as a UNC path",
      V.from_tool(spec, "/home/franz/thesis/main.tex")
      == r"\\wsl.localhost\Ubuntu\home\franz\thesis\main.tex",
      V.from_tool(spec, "/home/franz/thesis/main.tex"))
check("a /mnt/c path comes back as a drive letter",
      V.from_tool(spec, "/mnt/c/Users/x/main.tex") == r"C:\Users\x\main.tex",
      V.from_tool(spec, "/mnt/c/Users/x/main.tex"))

# The same again with no distro -- which is what wsl_distro() returns when
# it cannot tell -- against a document whose sources really do live inside
# the Linux filesystem. wsl_to_win refuses to invent a UNC path there, and
# the click has to report that rather than die on a worker thread.
#
# It needs a document built under /home, because what matters is the path
# recorded INSIDE the synctex file, not where the PDF sits now.
import shutil
import subprocess

wsl_project = os.path.join(os.path.expanduser("~"), ".pdfpane-probe")
have_latex = shutil.which("pdflatex") is not None
if have_latex:
    shutil.rmtree(wsl_project, ignore_errors=True)
    os.makedirs(wsl_project)
    for name in ("main.tex", "chapter.tex"):
        shutil.copy(os.path.join(FIX, name), wsl_project)
    subprocess.run(["pdflatex", "-synctex=1", "-interaction=nonstopmode",
                    "main.tex"], cwd=wsl_project, capture_output=True)

if have_latex and os.path.isfile(os.path.join(wsl_project, "main.synctex.gz")):
    V.wsl_distro = lambda: ""
    V.forget_synctex()
    inside = os.path.join(wsl_project, "main.pdf")
    v3 = V.Viewer(FakeView(), inside, backend)
    v3.layout = Layout(backend.geometry(inside), chrome=24.0)
    v3.layout.set_width(WIDTH)
    v3.find_sidecar()
    v3.line_boxes[1] = v.line_boxes[1]
    v3._run_inverse(v3.doc_gen, 1, 106.0, 114.0)
    sublime.drain()
    status = v3.view._status.get("pdfpane_sync") or ""
    check("a source inside WSL that cannot be mapped is reported, not raised",
          "SyncTeX failed" in status and "wsl" in status.lower(), status)
    shutil.rmtree(wsl_project, ignore_errors=True)
else:
    print("%-46s SKIP no pdflatex, so the unmappable-path case was not run"
          % "a source inside WSL")

V.find_tool = real_find_tool
V.wsl_distro = V.wsl_distro
V.forget_synctex()

print("")
print("RESULT:", "PASS" if not FAILURES else "FAIL -- %s" % ", ".join(FAILURES))
sys.exit(1 if FAILURES else 0)

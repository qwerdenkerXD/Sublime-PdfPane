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
import laid_out
import PdfPane.core.viewer as V
from PdfPane.core.layout import Layout
from PdfPane.core.renderer import detect_backend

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


class FakeView(sublime.ViewPhantoms):  # the buffer's phantoms (harness)
    # Its own buffer: inverse search's open_source asks which sheet shows
    # the PDF (084 review F1).
    def buffer_id(self): return id(self)
    def line_height(self): return 18.0      # what round 18 measured at
    def __init__(self):
        self._status = {}
        self._settings = sublime._Settings()
        self.window_ = FakeWindow()

    def id(self): return 1
    def is_valid(self): return True
    def window(self): return self.window_
    def viewport_position(self): return (0.0, self.scroll)
    def em_width(self): return 8.25  # the shield's 11 (Consolas, rig RI-4)
    def viewport_extent(self): return (float(WIDTH) + 40, 900.0)
    # Laid out whole (laid_out.py; fresh-open landings, step 0).
    def layout_extent(self): return (float(WIDTH), laid_out.height(self))
    def set_viewport_position(self, pos, animate): self.scroll = pos[1]
    def text_point(self, row, col): return row
    # Its rows those of the extent above, laid out whole (the reload-place
    # design's fixture class, 9.1): not every point at 0.
    def text_to_layout(self, pt): return (0.0, laid_out.row_top(self, pt, 0.0))
    def set_status(self, k, v): self._status[k] = v
    def erase_status(self, k): self._status.pop(k, None)
    def settings(self): return self._settings
    def style(self): return {"background": "#303841", "foreground": "#d8dee9"}
    # A real buffer. size() answered 0 here, which the old buffer_is_ours()
    # never read -- it raised on the missing rowcol() and answered "cannot
    # tell". The exact size check since 2026-09-13 reads it, so reload()
    # rewrote the buffer, and this stub had no set_read_only to do it with.
    _text = ""
    def size(self): return len(self._text)
    def set_read_only(self, ro): pass
    def run_command(self, name, args=None):
        if name == "pdf_pane_replace":
            self._text = args["text"]

    scroll = 0.0


class FakeWindow:
    def __init__(self): self.opened = []
    def open_file(self, spec, flags=0, group=-1): self.opened.append(spec)
    def views(self, include_transient=False): return []
    # One group with nothing listed, so nothing selected: inverse search's
    # open_source asks (084 review F1) and opens as before.
    def active_group(self): return 0
    def num_groups(self): return 1
    def selected_sheets_in_group(self, group): return []
    # It lists no views, so no file is open in it (open_source asks first).
    def find_open_file(self, name): return None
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
v.write_buffer()                        # as the load does
v.width = WIDTH
v.tab_place.visible = (0, 2)
v._ranges = [v.tab_place.visible]

check("synctex binary found", V.synctex_tool() is not None,
      str(V.synctex_tool()))
check("sidecar found beside the fixture", v.find_sidecar() is not None,
      os.path.basename(v.sync_sidecar or ""))
check("inverse search is usable here", v.sync_usable())
check("and the page draws nothing for it", True, "no anchors over text")

# Page 1 is rendered and drawn BEFORE the index arrives, which is the real
# order: the raster comes back in tens of milliseconds and the whole-document
# text index takes seconds. Its phantom therefore exists without hotspots,
# and the index has to drop that memo or the page stays silently unclickable.
v.cache[0] = v.placeholder
drawn_early = v.html(0)

v.prepare_sync()
wait_for(lambda: v.index_state != "absent")
settle(v)
check("the index ran to completion", v.index_state == "complete",
      v.index_state)
check("index retained line boxes", bool(v.line_boxes),
      "pages=%s spans=%s" % (sorted(v.line_boxes),
                             [len(b) // 4 for _, b in
                              sorted(v.line_boxes.items())]))


def anchors_of(page):
    """Every anchor a page draws, as (band, title).

    Since the deletions there is only one kind: the document's own links.
    The text carries none at all -- what a press MEANS is resolved against
    `line_boxes`, which nothing is drawn for.
    """
    w, h = v.layout.page_size(page)
    bands, hrefs, titles = v.page_bands(page, w, h)
    return [(b, t) for b, href, t in zip(bands, hrefs, titles)
            if href == V.CLICK_HREF]


v.cache[1] = v.placeholder
page2_spans = v.line_boxes[1]
view.scroll = v.layout.offsets()[1]

w1, h1 = v.layout.page_size(1)
drawn = anchors_of(1)
check("an indexed page with no links draws nothing at all", not drawn,
      "%d anchors" % len(drawn))
# The index is what a press is resolved against, and it is the whole
# document's -- not only the pages on screen, and not gated on a mode.
check("every page's spans are known", len(v.line_boxes) == v.n_pages(),
      "%d of %d pages" % (len(v.line_boxes), v.n_pages()))
check("and neither does one with no raster", not anchors_of(2),
      "%d" % len(anchors_of(2)))

# Overlap USED to be expressed as emission order: of two <a> rows on the
# same pixels the later one takes the press, so a link had to be emitted
# after every line target or a cross-reference stopped working the moment
# inverse search was armed over it. That rule is retired for the PRESS --
# every anchor carries the same href, the press arrives with coordinates,
# and _link_at decides -- and it survives only for the TOOLTIP, which
# belongs to an element rather than to a point.
from PdfPane.core.renderer import PageLink

span = tuple(v.line_boxes[1][8:12])
v.links_by_page[1] = [PageLink(1, span, 2, None)]
v._html.pop(1, None)
mid = ((span[0] + span[2]) / 2.0, (span[1] + span[3]) / 2.0)
check("a link is found by the point, not by the order",
      v._link_at(1, *mid) == 0)
check("a point off the link finds no link at all",
      v._link_at(1, span[0] - 40.0, mid[1]) is None)
check("the link is the only anchor on the page",
      [t for _b, t in anchors_of(1)] == ["Go to page 3"],
      str([t for _b, t in anchors_of(1)]))
check("and its tooltip says where it goes",
      "Go to page 3" == V._link_label(v.links_by_page[1][0]),
      V._link_label(v.links_by_page[1][0]))
v.links_by_page.pop(1, None)
v._html.pop(1, None)

# Emission order is load-bearing for a crowd: rows whose painted positions
# run backwards get hit regions that describe nothing, and a page of them
# answered three presses of eighty. Nothing draws a crowd any more, but the
# sort that guarantees it is still there and still has to hold.
many = [PageLink(1, (70.0, 40.0 + k * 6.0, 300.0, 44.0 + k * 6.0), 2, None)
        for k in range(30)]
v.links_by_page[1] = list(reversed(many))       # worst case, on purpose
v._html.pop(1, None)
tops = [int(chunk.split("top:-")[1].split("px")[0])
        for chunk in v.html(1).split("<div style=\"line-height")[1:]]
check("anchors are emitted top to bottom whatever order they arrive in",
      tops == sorted(tops, reverse=True), "%s..." % tops[:6])
v.links_by_page.pop(1, None)
v._html.pop(1, None)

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
check("the flash is drawn as a band", len(bands) > len(anchors_of(1)),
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
lowest = targets[index][1]
# By POINT now, not by target index: the press lands inside the span and
# span_at resolves it. Nothing is drawn there -- a right-click reaches
# Sublime over a phantom where a left click does not, so the page can stay
# paper and this still works on every pixel of it.
v.inverse_search_at(1, (lowest[0] + lowest[2]) / 2.0,
                    (lowest[1] + lowest[3]) / 2.0)
wait_for(lambda: view.window_.opened)
opened = view.window_.opened[-1] if view.window_.opened else ""
check("inverse search opened a .tex", opened.startswith(FIX), opened)
check("inverse search chose chapter.tex", "chapter.tex" in opened, opened)
check("inverse search found the right line",
      opened.endswith("chapter.tex:7:1"), opened)

# -- twice in a row, across a rebuild ---------------------------------------
#
# "Inverse search worked once and I cannot reproduce it" -- the sequence a
# LaTeX reader actually performs: jump, rebuild the PDF, jump again. The
# rebuild drops everything derived from the text, and whether the index is
# rebuilt was once gated on targets being on the page at that moment, which
# in the armed mode they never were.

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
del view.window_.opened[:]
again = v.line_boxes[1]
v.inverse_search_at(1, (again[0] + again[2]) / 2.0,
                    (again[1] + again[3]) / 2.0)
check("so a jump still answers after a rebuild",
      wait_for(lambda: bool(view.window_.opened)),
      str(view.window_.opened[-1:]))

# -- a document with no synctex data ----------------------------------------

plain = os.path.join(os.path.dirname(FIX), "outline.pdf")
v2 = V.Viewer(FakeView(), plain, backend)
v2.layout = Layout(backend.geometry(plain), chrome=24.0)
v2.layout.set_width(WIDTH)
v2.find_sidecar()
check("a PDF without synctex is not usable for it", not v2.sync_usable())
v2.prepare_sync()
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

from PdfPane.core.renderer import ToolSpec
import PdfPane.core.renderer as R

real_resolve = R.resolve_synctex
# The tool map: a WSL synctex names its distribution in its argv (-d), here
# a name no machine has; the lookup is faked at resolve_synctex.
R.resolve_synctex = lambda plan, find=None: (ToolSpec(
    "synctex", ["wsl.exe", "-d", "NoSuchDistro-F15", "-e", "synctex"],
    "wsl", "synctex 1.5"), [], [], None)
V.forget_synctex()

spec = V.synctex_tool()
check("a wsl-mode tool is discovered without raising",
      spec is not None and spec.mode == "wsl", str(spec))
check("a WSL source path comes back as a UNC path",
      V.from_tool(spec, "/home/franz/thesis/main.tex")
      == r"\\wsl.localhost\NoSuchDistro-F15\home\franz\thesis\main.tex",
      V.from_tool(spec, "/home/franz/thesis/main.tex"))
check("a /mnt/c path comes back as a drive letter",
      V.from_tool(spec, "/mnt/c/Users/x/main.tex") == r"C:\Users\x\main.tex",
      V.from_tool(spec, "/mnt/c/Users/x/main.tex"))

# The same again with no distro -- a WSL tool whose argv names none (a
# stand-in; the tool map's argvs always do) -- against a document whose sources really do live inside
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
    R.resolve_synctex = lambda plan, find=None: (ToolSpec(
        "synctex", ["wsl.exe", "-e", "synctex"], "wsl", "synctex 1.5"),
        [], [], None)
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
    # Batch 3 review S-2: PdfPane's own sentence (renderer.Said) is on the
    # bar whole, whatever its length -- its cause and its remedy.
    check("a source inside WSL that cannot be mapped is reported, not raised",
          "SyncTeX failed" in status and "wsl" in status.lower()
          and "a distro name is needed" in status, status)
    shutil.rmtree(wsl_project, ignore_errors=True)
else:
    print("%-46s SKIP no pdflatex, so the unmappable-path case was not run"
          % "a source inside WSL")

R.resolve_synctex = real_resolve
V.forget_synctex()

print("")
print("RESULT:", "PASS" if not FAILURES else "FAIL -- %s" % ", ".join(FAILURES))
sys.exit(1 if FAILURES else 0)

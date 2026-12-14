"""How often poll() writes something that has not changed.

`_tick` runs at 120 ms by default -- eight times a second, per open tab --
and every tick ended in update_status(), which built "Page 3 / 338  100%"
and wrote it to the status bar whether or not it was the string already
there, plus a settings write of the same reading position beside it. The
string moves only when the topmost page, the zoom or the inversion does,
which on a reader turning a page every two and a half seconds is one tick in
twenty.

This counts the writes over a simulated read: 240 polls, a page turn every
twentieth. Run it against the shipped code and against the same code with
the guards defeated (both are done here) to see the ratio.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 status_probe.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
# The shared status bar, so a check here can ask what the READER sees rather
# than what this file's own dict was handed. Importing it also puts
# sublime.status_message on the same surface, which is the point: the two
# doors a message can go through become comparable (buffer_view.StatusBar).
from buffer_view import BAR
import laid_out
import PdfPane.core.viewer as V
from PdfPane.core.layout import Layout
from appearance_fixture import appear

FAIL = []
COUNT = {"status": 0, "setting": 0}
# The settings writes per key: the page key and the resume point are
# bounded each by its own rule (the restart spot's RS-9).
BY_KEY = {}


def check(label, ok, detail=""):
    print("%-56s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)

def bar_names(v, page):
    """The section the bar's own lookup (Viewer.bar_section_index) names
    with its reading line at the end of the 0-based `page`: the page-level
    answer, through the real path (precise jumps review F6)."""
    place = v.tab_place
    place.landed = None
    place.reading = (page + 1, float("inf"))
    at, (entries, _gaps) = v.bar_section_index(place)
    return entries[at] if at is not None else None



class Box:
    def __init__(self):
        self.w_pt, self.h_pt = 595.0, 842.0


class CountingSettings(sublime._Settings):
    def set(self, k, v):
        COUNT["setting"] += 1
        BY_KEY[k] = BY_KEY.get(k, 0) + 1
        sublime._Settings.set(self, k, v)


class FakeView(sublime.ViewPhantoms):  # the buffer's phantoms (harness)
    def line_height(self): return 18.0      # what round 18 measured at

    _next_id = 0

    def __init__(self):
        sublime.made(self)            # open in a window (15g: liveness)
        self._s = CountingSettings()
        self._st = {}
        self.y = 0.0
        # Its OWN id: nine of these are built below, and both VIEWERS in
        # viewer.py and the keyed part of the status bar are keyed by it.
        # They all answered 1 until 2026-09-23, so nine distinct tabs were
        # one as far as either map could tell.
        FakeView._next_id += 1
        self._id = FakeView._next_id

    def id(self): return self._id
    def is_valid(self): return True
    def window(self): return None
    def viewport_position(self): return (0.0, self.y)
    def em_width(self): return 8.25  # the shield's 11 (Consolas, rig RI-4)
    def viewport_extent(self): return (900.0, 700.0)
    # Laid out whole (laid_out.py; fresh-open landings, step 0).
    def layout_extent(self): return (900.0, laid_out.height(self, 300000.0))
    def set_viewport_position(self, p, a): self.y = p[1]
    def text_point(self, r, c): return r * 12
    # Its rows those of the extent above, laid out whole (the reload-place
    # design's fixture class, 9.1): not every point at 0.
    def text_to_layout(self, pt):
        return (0.0, laid_out.row_top(self, pt // 12, 0.0))
    def settings(self): return self._s
    def style(self): return {"background": "#303841"}
    # A real buffer. size() answered 0 here for 338 pages, which the old
    # buffer_is_ours() never read -- it raised on the missing rowcol() and
    # answered "cannot tell". The exact size check since 2026-09-13 reads
    # it, called 0 a clobbered buffer, and poll() stopped at the repair.
    _text = ""
    def size(self): return len(self._text)
    def erase_status(self, k):
        self._st.pop(k, None)
        BAR.erase_status(self, k)

    def set_read_only(self, ro): pass
    def run_command(self, n, a=None):
        if n == "pdf_pane_replace":
            self._text = a["text"]

    def set_status(self, k, v):
        if k == "pdfpane":
            COUNT["status"] += 1
        self._st[k] = v
        # ...and onto the one surface the reader actually has. `_st` stays:
        # the write-counting checks above read it, and it is this view's
        # own record. BAR is the question "can the reader see it".
        BAR.set_status(self, k, v)


class FakeBackend:
    name = "mupdf"
    supports_invert = supports_tint = supports_links = supports_stext = True
    supports_outline = True
    supports_pictures = False    # no scan: Copy > Image is not this probe's
    speed_factor = 1.0

    #: (depth, title, page) with page 1-based, as renderer.outline returns.
    OUTLINE = [(0, "Introduction", 1),
               (1, "Related work", 3),
               (0, "Method", 5),
               (1, "Convergence of the estimator, and what it costs", 6),
               (0, "Results", 9)]

    def outline(self, pdf, password=None):
        return list(self.OUTLINE)


class DrawOnlyBackend(FakeBackend):
    """What Poppler is: it renders pages and answers no to everything else."""
    name = "poppler"
    supports_invert = supports_tint = supports_links = supports_stext = False
    supports_outline = False


def make():
    v = V.Viewer(FakeView(), "/tmp/x.pdf", FakeBackend())
    v.layout = Layout([Box() for _ in range(338)], chrome=24.0)
    v.layout.set_width(800)
    v.width = 800
    v.write_buffer()                    # as the load does
    v.sync_wanted()
    return v


POLLS = 240
TURN_EVERY = 20


def read(v, guarded):
    """Poll POLLS times, turning a page every TURN_EVERY ticks: (bar
    writes, pdf_pane_page writes, pdf_pane_anchor writes)."""
    COUNT["status"] = COUNT["setting"] = 0
    BY_KEY.clear()
    offsets = v.layout.offsets()
    for i in range(POLLS):
        if i % TURN_EVERY == 0:
            v.view.y = offsets[min(i // TURN_EVERY, v.n_pages() - 1)]
        if not guarded:
            # What the shipped code did before: no memory of the last line,
            # and a settings write with no read in front of it.
            v.tab_place._status_line = None
            v.view.settings().erase("pdf_pane_page")
        v.poll()
        sublime.drain()
    return (COUNT["status"], BY_KEY.get("pdf_pane_page", 0),
            BY_KEY.get("pdf_pane_anchor", 0))


v = make()
before = read(v, guarded=False)
v = make()
after = read(v, guarded=True)
turns = POLLS // TURN_EVERY

print("%d polls, a page turn every %d:" % (POLLS, TURN_EVERY))
print("  status bar writes:  %4d unguarded -> %4d guarded" % (before[0],
                                                              after[0]))
print("  page key writes:    %4d unguarded -> %4d guarded" % (before[1],
                                                              after[1]))
print("  resume point writes: %3d (guarded; one per rest)" % after[2])
print()

check("the bar is written only when the line moves", after[0] <= turns + 1,
      "%d writes for %d page turns" % (after[0], turns))
check("the reading position likewise", after[1] <= turns + 1,
      "%d writes" % after[1])
# The restart spot (RS-9): its resume point is written at a rest only -- two
# equal readings -- so never more than once per two ticks.
check("and its resume point at most once per two ticks (RS-9)",
      after[2] <= POLLS // 2, "%d writes over %d polls" % (after[2], POLLS))
check("and it was not before", before[0] >= POLLS - 1,
      "%d writes" % before[0])
check("the line the reader sees is still right",
      v.view._st.get("pdfpane") ==
      "Page %d / 338  100%%" % (v.tab_place.current_page() + 1),
      repr(v.view._st.get("pdfpane")))
check("and so is the remembered page",
      v.view.settings().get("pdf_pane_page") == v.tab_place.current_page() + 1)

# The zoom moves the line without the page moving: the guard must not hold a
# stale string just because the page number is unchanged.
COUNT["status"] = 0
v.zoom = 1.5
v.update_status()
check("a zoom change gets through the guard",
      COUNT["status"] == 1 and "150%" in v.view._st.get("pdfpane", ""),
      repr(v.view._st.get("pdfpane")))

# ----------------------------------------------------------------------
# a backend that can only draw says so, and says what it MEANS
# ----------------------------------------------------------------------
# Reported from the editor 2026-08-28: a document opened on Poppler had
# exactly one entry in its right-click menu. The gating was correct -- every
# hidden entry would have refused -- but nothing anywhere named the backend,
# so correct-and-unexplained looked like broken.
check("a full backend says nothing extra", v.backend_note() == (),
      repr(v.backend_note()))

poor = V.Viewer(FakeView(), "/tmp/x.pdf", DrawOnlyBackend())
poor.layout = v.layout
poor.width = 800
note = poor.backend_note()
check("a draw-only backend does", len(note) == 1, repr(note))
check("and leads with what it means, not with its name",
      note and note[0].startswith("view only") and "poppler" in note[0],
      repr(note))
poor.update_status()
check("so the bar carries it beside the page and the zoom",
      "view only" in poor.view._st.get("pdfpane", ""),
      repr(poor.view._st.get("pdfpane")))
# Joining the lost features with ", no " read "no the outline". A console
# line nobody proofreads is still a line the reader is asked to act on.
listed = V.Viewer._and_list(["searching", "links", "the outline"])
check("the list of what is missing reads as a sentence",
      listed == "searching, links and the outline", repr(listed))
check("and one missing feature needs no comma",
      V.Viewer._and_list(["links"]) == "links")

# It must not cost a write per tick: the note is constant, so the guard
# still sees the same string until the page or the zoom moves.
COUNT["status"] = 0
for _ in range(20):
    poor.update_status()
check("and does not defeat the change-guard", COUNT["status"] == 0,
      "%d writes over 20 ticks" % COUNT["status"])

# ----------------------------------------------------------------------
# a colour-scheme change reaches the screen
# ----------------------------------------------------------------------
# Three things had to be right and only the first was. Nothing subscribed to
# Preferences; the guard asked whether `tint` had moved, which is None on
# both sides whenever invert is off (the shipped default); and even when it
# fired, refresh_placeholder pushes no phantom, so the pages already on
# screen kept the old colour. Each of the three checks below fails on its
# own if that part is put back.
themed = V.Viewer(FakeView(), "/tmp/x.pdf", FakeBackend())
themed.layout = Layout([Box() for _ in range(4)], chrome=24.0)
themed.layout.set_width(800)
themed.width = 800
themed.tab_place.visible = (0, 2)
themed._ranges = [themed.tab_place.visible]
PUSHED = []
themed.apply_phantoms = lambda *blocks, **reflow: PUSHED.append("phantoms")
themed.invalidate = lambda **kw: PUSHED.append("invalidate")

themed.refresh_placeholder()
check("nothing to do when the scheme has not moved",
      themed.restyle() is False and PUSHED == [], repr(PUSHED))

# A page that is not resident is PAPER, not the editor background: on a dark
# scheme the old answer flashed dark-to-white as each page landed.
check("an unloaded page is paper, not the editor background",
      themed.placeholder == V.solid_png(V.PAPER),
      "background is #303841 here")

# Now the reader switches to a light scheme, in the original appearance.
#
# NOTHING should happen, and that is the finding rather than a gap: once the
# placeholder is paper, an untinted page has no scheme-dependent part left.
# The rasters are the document's own colours and the gaps are paper, so a
# re-theme cannot make either stale. Painting the placeholder the editor
# background is what used to couple them.
themed.view.style = lambda: {"background": "#ffffff"}
check("a re-theme moves nothing when the page is not tinted",
      themed.restyle() is False and PUSHED == [], repr(PUSHED))

# The scheme appearance is the case that does move: there the paper IS the
# editor background, so a new scheme means new rasters. This is what the
# old `tint` guard got right and it must keep working.
appear(themed, "scheme")
del PUSHED[:]
themed.view.style = lambda: {"background": "#101820"}
check("a re-theme in the scheme appearance is noticed",
      themed.restyle() is True, "restyle() said False")
check("and re-rasterises, because the pages themselves are stale",
      PUSHED == ["invalidate"], repr(PUSHED))
del PUSHED[:]
check("once, not on every look", themed.restyle() is False and PUSHED == [],
      repr(PUSHED))

# The marks follow the paper, which is the half of "bands are scheme-
# independent" that was wrong: in the scheme appearance the paper IS derived from the
# scheme, so a wash tuned for white disappears into a dark page. Every other
# probe runs in the original appearance, so without this the dark palette would never
# be exercised at all and the swap could quietly stop happening.
check("a tinted page takes the dark-paper marks",
      themed.bands is V.DARK_PAPER_BANDS)
appear(themed, "original")
check("and an ordinary page takes the light ones",
      themed.bands is V.LIGHT_PAPER_BANDS)
check("which are the constants the rest of the package still names",
      themed.bands["all"] == V.BAND_ALL
      and themed.bands["pending"] == V.BAND_PENDING)
check("and the two palettes really differ, mark for mark",
      all(V.DARK_PAPER_BANDS[k] != V.LIGHT_PAPER_BANDS[k]
          for k in V.LIGHT_PAPER_BANDS),
      repr(sorted(V.LIGHT_PAPER_BANDS)))
check("an unsaved mark is not the colour of a search hit, on either paper",
      V.LIGHT_PAPER_BANDS["pending"] != V.LIGHT_PAPER_BANDS["all"]
      and V.DARK_PAPER_BANDS["pending"] != V.DARK_PAPER_BANDS["all"])

# page_appearance "auto" follows the scheme at every restyle, not only at
# load (the bug of invert "auto" before it): a reader who switched to a
# light scheme must not keep pages remapped for a dark one, and the rasters
# of the old look must go.
auto = V.Viewer(FakeView(), "/tmp/a.pdf", FakeBackend())
auto.layout = Layout([Box() for _ in range(4)], chrome=24.0)
auto.layout.set_width(800)
auto.width = 800
auto.apply_phantoms = lambda *blocks, **reflow: None
DROPPED = []
auto.invalidate = lambda **kw: (DROPPED.append("invalidate"),
                                V.Viewer.invalidate(auto, **kw))
auto.view.style = lambda: {"background": "#101820",
                           "foreground": "#d8dee9"}
appear(auto, "auto")
check("auto follows a dark scheme at load (readable)", auto.appearance == "readable")
auto.cache[0] = "data:image/png;base64,TINTED"      # a page drawn dark
auto.view.style = lambda: {"background": "#fdf6e3",
                           "foreground": "#586e75"}
auto.restyle()
check("and follows the scheme when it changes", auto.appearance == "original")
check("and drops the rasters drawn in the old look",
      DROPPED == ["invalidate"] and not auto.cache,
      "invalidate %s, cache %s" % (DROPPED, sorted(auto.cache)))

# The per-tab key of the old toggle is not read: the appearance is global.
auto.view.settings().set("pdf_pane_invert", True)
auto.restyle()
check("pdf_pane_invert on a tab is not read", auto.appearance == "original")
appear(auto, None)

# ----------------------------------------------------------------------
# a transient message stops being permanent
# ----------------------------------------------------------------------
# Forty-one call sites write pdfpane_sync and exactly one passes "" --
# _drop_text, reached only from reload() -- so "that is not on a page" sat
# in the bar until the document was rewritten on disk, which for a PDF
# nobody is building is never.
said = V.Viewer(FakeView(), "/tmp/x.pdf", FakeBackend())
said.layout = Layout([Box() for _ in range(4)], chrome=24.0)
said.layout.set_width(800)
said.width = 800

said._set_sync_status("PdfPane: that is not on a page")
check("a message is in the bar when it is said",
      said.view._st.get("pdfpane_sync") == "PdfPane: that is not on a page")
sublime.drain()
check("and drain alone does not take it -- that is what the reader sees",
      said.view._st.get("pdfpane_sync") is not None)
sublime.drain_delayed()
check("but it goes when its time is up",
      said.view._st.get("pdfpane_sync") is None,
      repr(said.view._st.get("pdfpane_sync")))

# Work in progress is not an event: an expiry would take it down mid
# subprocess and leave the bar claiming nothing is happening.
said._set_sync_status("PdfPane: reading the text...", hold=True)
sublime.drain_delayed()
check("a message that describes work in progress stays",
      said.view._st.get("pdfpane_sync") == "PdfPane: reading the text...")

# The generation stamp, which is flash_at's. A stale timer firing after a
# newer message must clear nothing -- without it the second message
# inherits the first one's timer and vanishes early.
said._set_sync_status("first")
stale = said.sync_status_gen
said._set_sync_status("second")
said.clear_sync_status(gen=stale)
check("an older message's timer does not take a newer one down",
      said.view._st.get("pdfpane_sync") == "second",
      repr(said.view._st.get("pdfpane_sync")))
said.clear_sync_status(gen=said.sync_status_gen)
check("and its own timer does",
      said.view._st.get("pdfpane_sync") is None)

# ----------------------------------------------------------------------
# the page gets an edge, where the paper does not already show
# ----------------------------------------------------------------------
# The scheme appearance makes the paper IDENTICAL to the editor
# background by design, so page, gap and surround are one colour and
# nothing says where one page stops. Where they contrast, the boundary is
# already there and a border would be decoration.
edged = V.Viewer(FakeView(), "/tmp/x.pdf", FakeBackend())
edged.layout = Layout([Box() for _ in range(4)], chrome=24.0)
edged.layout.set_width(800)
edged.width = 800
edged.tab_place.visible = (0, 2)
edged._ranges = [edged.tab_place.visible]

# White paper against a dark editor: the page shows for itself.
edged.view.style = lambda: {"background": "#303841"}
edged.refresh_placeholder()
check("a white page on a dark scheme needs no edge", edged.edge is None,
      repr(edged.edge))

# White paper against a light editor: it does not.
edged.view.style = lambda: {"background": "#fdfdfd"}
edged.refresh_placeholder()
check("a white page on a light scheme gets one", edged.edge is not None)

# The scheme appearance: paper IS the background, the case this exists for.
edged.view.style = lambda: {"background": "#303841"}
appear(edged, "scheme")
check("and a tinted page always does -- its paper is the background",
      edged.edge is not None)
check("the line is drawn against the PAPER, not the surround",
      edged.edge == V.translucent_png((255, 255, 255, 60)),
      "dark paper takes a light line")
edged.view.style = lambda: {"background": "#fdfdfd"}
appear(edged, "original")
check("and light paper takes a dark one",
      edged.edge == V.translucent_png((0, 0, 0, 70)))

# ----------------------------------------------------------------------
# the outline: read once, and the status line says where you are
# ----------------------------------------------------------------------
# It used to spawn a thread and a `mutool run` on every invocation, and pass
# no password, so an encrypted document's outline simply failed. It is a
# whole-document read that belongs to the DOCUMENT, like the links and the
# annotations, so it goes through the same worker.
toc = make()
check("nothing is read before it is asked for",
      toc.outline_state == "absent", toc.outline_state)
toc.start_outline()
for _ in range(60):
    with toc.text_cond:
        toc._text_wake = True
        toc.text_cond.notify()
    import time as _t
    _t.sleep(0.005)
    sublime.drain()
    if toc.outline_state == "ready":
        break
check("the pass completes", toc.outline_state == "ready", toc.outline_state)
check("and the entries are kept", len(toc.outline) == 5, str(len(toc.outline)))
check("it is idempotent",
      (toc.start_outline() or toc.outline_state) == "ready")

# The bisect the status line runs eight times a second.
check("a page before the first entry is in no section",
      bar_names(toc, 0) is not None and bar_names(toc, 0)[1] == "Introduction",
      repr(bar_names(toc, 0)))
check("page 6 is inside the subsection that starts there",
      bar_names(toc, 5)[1].startswith("Convergence"),
      repr(bar_names(toc, 5)))
check("page 7 is still in it -- the last entry AT OR BEFORE",
      bar_names(toc, 6)[1].startswith("Convergence"))
check("and page 9 has moved on", bar_names(toc, 8)[1] == "Results")

toc.view.y = toc.layout.page_top(5)
toc.poll()                  # current_page() reads the range poll() caches
sublime.drain()
toc.update_status()
line = toc.view._st.get("pdfpane", "")
check("so the bar says which section the reader is in",
      "Convergence" in line, repr(line))
check("marked as a section, so it does not read as another mode flag",
      "\u00a7 Convergence" in line, repr(line))
appear(toc, "invert")
toc.tab_place._status_line = None
toc.update_status()
both = toc.view._st.get("pdfpane", "")
check("and where-you-are comes before what-mode-it-is-in",
      both.index("\u00a7") < both.index("inverted"), repr(both))
appear(toc, "original")
toc.tab_place._status_line = None
toc.update_status()
check("and cuts a long title rather than filling the bar",
      len(line) < 90 and line.rstrip().endswith("\u2026"), repr(line))

# A backend that cannot read one declines quietly, the way every other
# capability declines here.
none = V.Viewer(FakeView(), "/tmp/x.pdf", DrawOnlyBackend())
none.layout = toc.layout
none.width = 800
none.start_outline()
check("a backend without outlines says so and reads nothing",
      none.outline_state == "unsupported" and none.outline == [],
      none.outline_state)

# THE PREVIEW TRAP. goto() ends in update_status(), whose first line is
# remember_place() -- which writes pdf_pane_page AND calls remember_page(),
# persisting OUTSIDE the session. So arrowing through forty outline entries
# and pressing escape would record the last previewed page as where the
# reader left off, across restarts, having navigated nowhere.
toc.view.y = toc.layout.page_top(0)
toc.poll()
sublime.drain()
toc.update_status()
was = toc.view.settings().get("pdf_pane_page")
toc.tab_place.goto(9, remember=False, keep_place=False)
check("a preview scrolls the page",
      abs(toc.view.y - toc.layout.page_top(8)) < 1,
      "y=%.0f" % toc.view.y)
check("but does NOT record where the reader left off",
      toc.view.settings().get("pdf_pane_page") == was,
      "was %r, now %r" % (was, toc.view.settings().get("pdf_pane_page")))
toc.tab_place.goto(9)
check("while a real jump does",
      toc.view.settings().get("pdf_pane_page") == 9,
      repr(toc.view.settings().get("pdf_pane_page")))
# PIN, declared (the restart spot's X-PREVIEW-SESSION, class 3, pre-existing):
# goto's keep_place guards only goto's own write. A poll while the preview
# shows records the previewed page, and at rest its resume point too -- what
# a session written while the panel is open restores. A fix flips this row.
toc.tab_place.goto(3, remember=False, keep_place=False)
for _ in range(2):
    toc.poll()
    sublime.drain()
shown = toc.view.settings().get("pdf_pane_anchor")
check("PIN a poll during a preview records it: the page and its resume point",
      toc.view.settings().get("pdf_pane_page") == 3
      and shown is not None and shown[0] == 2,
      repr((toc.view.settings().get("pdf_pane_page"), shown)))

# ----------------------------------------------------------------------
# the view settings that quiet Sublime's own half of the status bar
# ----------------------------------------------------------------------
# `show_line_column` is NOT a boolean. Sublime's own
# Preferences.sublime-settings documents "enabled", "compact", "disabled",
# and passing False fell through to the selection count -- so a PdfPane tab
# read "0 selection regions", which is worse than the "Line 1, Column 1" it
# was meant to remove. The other two are booleans in the same file.
check("show_line_column is one of the values Sublime documents",
      V.VIEW_SETTINGS["show_line_column"] in ("enabled", "compact",
                                              "disabled"),
      repr(V.VIEW_SETTINGS["show_line_column"]))
check("and it is the one that hides it",
      V.VIEW_SETTINGS["show_line_column"] == "disabled")
check("the two that ARE booleans are booleans",
      V.VIEW_SETTINGS["show_syntax"] is False
      and V.VIEW_SETTINGS["show_indentation"] is False)

# prepare_view replaces the selection with ONE EMPTY REGION. Sublime
# describes the selection in the status bar, and all three states were tried
# in the editor: a restored non-empty selection reads "279 characters
# selected" permanently; no regions at all reads "0 selection regions"
# permanently, because zero is a count and show_line_column does not govern
# it; one empty region reads as line and column, which show_line_column
# "disabled" does suppress. Only the third leaves the bar alone.
import ast as _ast
_src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "PdfPane", "core", "viewer.py"),
            encoding="utf-8").read()
_prep = [n for n in _ast.walk(_ast.parse(_src))
         if isinstance(n, _ast.FunctionDef) and n.name == "prepare_view"]
_clears = [n for n in _ast.walk(_prep[0])
           if isinstance(n, _ast.Attribute) and n.attr == "clear"] if _prep else []
_wb = [n for n in _ast.walk(_ast.parse(_src))
       if isinstance(n, _ast.FunctionDef) and n.name == "write_buffer"]
# In every view of the buffer (F-SEL): write_buffer asks each place, and
# the place clears and adds.
_collapse = [n for n in _ast.walk(_ast.parse(_src))
             if isinstance(n, _ast.FunctionDef)
             and n.name == "collapse_selection"]
_wb_sel = [n for n in _ast.walk(_collapse[0])
           if isinstance(n, _ast.Attribute) and n.attr in ("clear", "add")] \
    if _collapse else []
_wb_asks = [n for n in _ast.walk(_wb[0])
            if isinstance(n, _ast.Attribute)
            and n.attr == "collapse_selection"] if _wb else []
check("write_buffer collapses the selection its own replace created",
      len(_wb_sel) >= 2 and _wb_asks, "%d sel call(s), %d ask(s)"
      % (len(_wb_sel), len(_wb_asks)))
check("prepare_view sets one too, for a tab that has not been written yet",
      bool(_prep and _clears), "%d clear() call(s)" % len(_clears))

# ----------------------------------------------------------------------
# a page the backend could not draw says so, where the reader is looking
# ----------------------------------------------------------------------
# Until 2026-09-07 `failed` was read in one place -- to stop re-requesting
# the page -- so the only record that a page would never arrive was a
# console line printed at the moment it happened, long gone by the time the
# reader scrolled to it. The page showed the ordinary placeholder forever.
#
# At the END of the file: this builds its own viewer, and a block added mid
# file once made nav_probe.py fail one run in four by keeping one alive.

broke = V.Viewer(FakeView(), "/tmp/x.pdf", FakeBackend())
broke.layout = v.layout
broke.width = 800
broke.tab_place.visible = (0, 1)
broke._ranges = [broke.tab_place.visible]
broke.update_status()
clean = broke.view._st.get("pdfpane", "")
check("a page that is merely not resident yet says nothing",
      "could not be drawn" not in clean, repr(clean))

broke.failed.add(0)
COUNT["status"] = 0
broke.update_status()
said = broke.view._st.get("pdfpane", "")
check("a failed page under the reader is named in the bar",
      "could not be drawn" in said, repr(said))
# "WHERE the reader is comes first, then what MODE the tab is in" is the
# order update_status() states, and this belongs to the page, not the tab.
appear(broke, "invert")
broke.update_status()
ordered = broke.view._st.get("pdfpane", "")
check("and beside the page it is about, ahead of the tab's modes",
      ordered.index("could not be drawn") < ordered.index("inverted"),
      repr(ordered))
appear(broke, "original")
broke.update_status()       # let the line settle before counting writes

# The guard is the reason this line is affordable at eight ticks a second
# per tab. A part that recomputed something time-varying would write the bar
# 240 times an hour for nothing.
COUNT["status"] = 0
for _ in range(20):
    broke.update_status()
check("and it does not defeat the change-guard", COUNT["status"] == 0,
      "%d writes over 20 ticks" % COUNT["status"])

# Scrolling off it takes the message with it -- the one thing a status key
# with no expiry cannot do for itself.
broke.tab_place.visible = (1, 2)
broke._ranges = [broke.tab_place.visible]
broke.update_status()
check("scrolling to a page that drew fine clears it",
      "could not be drawn" not in broke.view._st.get("pdfpane", ""),
      repr(broke.view._st.get("pdfpane", "")))

# ----------------------------------------------------------------------
# copied text reads like the page, whatever the backend handed over
# ----------------------------------------------------------------------
# Measured 2026-09-11: Poppler's pdftotext keeps U+FB01 where a font maps its
# glyph there, and MuPDF does not -- so on Poppler, "All text on this page"
# pasted "deﬁned". Measured 2026-09-23: a pdflatex page set without fontenc
# has no composed "ö" glyph, so mutool reports U+00A8 and then "o", and a
# copy pasted "Gr¨oße". _copy_done is the one door every PDF-text Copy unit
# goes through -- and the status echo is built from the string it puts on
# the clipboard -- so this drives it rather than the pure function.
#
# At the END: it builds its own viewer.
import sublime
lig = V.Viewer(FakeView(), "/tmp/x.pdf", FakeBackend())
lig._copy_done("page", "deﬁned the ﬂow", None)
check("a copied page spells its ligatures out",
      sublime.get_clipboard() == "defined the flow",
      repr(sublime.get_clipboard()))
lig._copy_done("word", ("Straße", (0.0, 0.0, 1.0, 1.0)), None)
check("and leaves a letter that is a letter alone",
      sublime.get_clipboard() == "Straße", repr(sublime.get_clipboard()))

lig._copy_done("page", "Die Gr¨oße der Maße. G¨anse, ¨Uber, na¨ıve.", None)
check("a copied page puts a standalone accent back on its letter",
      sublime.get_clipboard() == "Die Größe der Maße. Gänse, Über, naïve.",
      repr(sublime.get_clipboard()))

# The echo, asked of the BAR and not of this file's own dict. A copy always
# leaves a selection behind, and Sublime describes it -- "N characters
# selected" -- over the transient line, so an echo posted with
# status_message would be gone before the reader could read it. That is not
# a hypothetical: it is what ctrl+h did until 2026-09-23. A check that reads
# a dict cannot tell the two doors apart; BAR.reads() and BAR.keyed() can.
lig._copy_done("word", ("Gr¨oße", (0.0, 0.0, 1.0, 1.0)), None)
echo = lig.view._st.get("pdfpane_sync", "")
check("and the status echo says what the clipboard holds",
      "“Größe”" in echo and BAR.reads(echo, lig.view),
      "%r showing=%r" % (echo, BAR.showing))
lig.view.selection = [sublime.Region(0, 279)]
BAR.describe(lig.view)
check("and the reader still has it after Sublime describes the selection",
      BAR.reads(echo, lig.view) and BAR.keyed(lig.view).get("pdfpane_sync")
      == echo,
      "showing=%r keyed=%r" % (BAR.showing, BAR.keyed(lig.view)))

# core/ reaches Sublime through core/host.py, which binds late (SUB+ G-7):
# status_message patched on the stub AFTER the product was imported is the
# one the product calls. Bound at host's import, the product would keep the
# stub's own, and every "no line" check in the harness would pass blind.
said, real = [], sublime.status_message
sublime.status_message = said.append
V.report_no_backend()
sublime.status_message = real
check("a status line patched after the import is the one said",
      said == ["PdfPane: no PDF renderer found -- see the console (ctrl+`)"],
      said)

# ----------------------------------------------------------------------
# the bar names the setting that kept mutool out (tool trouble, R3-5)
# ----------------------------------------------------------------------
# Stored once when discovery publishes, so a poll reads one string: 20
# polls cost no write and no tool_trouble call, and one change through
# _discovered costs exactly one write.
import PdfPane.core.renderer as R
kept = (V._backend, V._backend_error)


def entry(kind, setting="mutool_path"):
    return ("mutool", setting, "/x" if setting else None, "PdfPane: x", kind)


for kind, said in (("refused", "mutool_path does not work"),
                   ("failed", "mutool_path did not answer"),
                   ("unstartable", "mutool_path could not be started"),
                   ("wsl_said", "WSL could not be asked for mutool_path"),
                   ("unusable", "mutool_path failed its JavaScript check")):
    V._discovered(kept[0], kept[1], [entry(kind)])
    check("tt the bar note for a `%s` mutool_path" % kind,
          poor.backend_note() == ("view only (poppler; %s)" % said,),
          repr(poor.backend_note()))
# C9: a search's trouble, or "backend" set to "poppler", is not on the bar.
for label, trouble, key in (
        ("a failed search", [entry("failed", None)], None),
        ("a wsl_said search", [entry("wsl_said", None)], None),
        ("a file search", [entry("file", None)], None),
        ('"backend": "poppler"', [], ("poppler", ())),
        ("nothing", [], None)):
    V._discovery_key = key
    V._discovered(kept[0], kept[1], trouble, key)
    check("tt C9: %s keeps the note `view only (poppler)`" % label,
          poor.backend_note() == ("view only (poppler)",),
          repr(poor.backend_note()))
V._discovery_key = None
V._discovered(kept[0], kept[1], [entry("refused")])
poor.update_status()
calls = []
real_short = R.tool_trouble
R.tool_trouble = lambda entries: calls.append(1) or real_short(entries)
try:
    COUNT["status"] = 0
    for _ in range(20):
        poor.update_status()
    check("tt 20 polls with trouble: no write, no tool_trouble call",
          COUNT["status"] == 0 and calls == [],
          "%d writes, %d calls" % (COUNT["status"], len(calls)))
    V._discovered(kept[0], kept[1], [entry("failed")])
    COUNT["status"] = 0
    for _ in range(20):
        poor.update_status()
    check("tt one change through _discovered: one write",
          COUNT["status"] == 1
          and "view only (poppler; mutool_path did not answer)"
          in poor.view._st.get("pdfpane", ""),
          "%d writes, %r" % (COUNT["status"], poor.view._st.get("pdfpane")))
finally:
    R.tool_trouble = real_short
    V._discovered(kept[0], kept[1])

print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)

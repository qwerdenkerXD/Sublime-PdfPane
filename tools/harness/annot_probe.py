"""Probe: the annotations a file already has, end to end.

M8 phase 2. PdfPane showed nothing of them until now on any backend --
mutool draws them INTO the page image, so a highlight was visible while its
comment was not, and a sticky note was a small icon that could not be
opened. What this holds to contract:

  * the whole-document pass runs on load, off the text worker, like the
    link pass beside it, and is not gated by a search stamp;
  * an annotation with something to say gets a transparent hit area and a
    tooltip -- and one with nothing to say gets NEITHER, because the page
    image already shows it completely and an anchor would cost a hand
    pointer for nothing;
  * a press inside it opens its text;
  * a backend that cannot read them declines quietly, the way every other
    capability declines here.

The fixture is `inherited-box.pdf`, which turned out to carry a real /Text
note on page 6 all along. The multi-rect case is built here, because no
shipped fixture has a text-markup annotation and that is the kind with one
rectangle per line of text it covers.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 annot_probe.py
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import PdfPane.core.viewer as V
from PdfPane.core.layout import Layout
from PdfPane.core.renderer import detect_backend

HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(os.path.realpath(os.path.join(HERE, "PdfPane")),
                   "tests", "fixtures")
WIDTH = 800
FAILURES = []


def check(label, ok, detail=""):
    print("%-58s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAILURES.append(label)


class _FakeSel:
    """view.sel(), enough of it: what a reading surface needs is clear()."""

    def __init__(self, view):
        self._view = view

    def clear(self):
        self._view.selection = []

    def __len__(self):
        return len(self._view.selection)


class FakeView(sublime.ViewPhantoms):  # the buffer's phantoms (harness)
    def line_height(self): return 18.0      # what round 18 measured at
    def __init__(self):
        self._s = sublime._Settings()
        self._status = {}
        self.popups = []
        self.selection = []

    def id(self): return 1
    def is_valid(self): return True
    text = ""
    name = ""
    def viewport_position(self): return (0.0, 0.0)
    def em_width(self): return 8.25  # the shield's 11 (Consolas, rig RI-4)
    def viewport_extent(self): return (float(WIDTH) + 40, 900.0)
    def set_viewport_position(self, p, a=True): pass
    def text_point(self, row, col): return row
    def set_status(self, k, v): self._status[k] = v
    def erase_status(self, k): self._status.pop(k, None)
    def settings(self): return self._s
    def style(self): return {"background": "#303841", "foreground": "#d8dee9"}
    def size(self): return 0
    def show_popup(self, html, flags=0, location=0, w=0, h=0):
        self.popups.append((html, location))
    def window(self): return self.window_
    def set_name(self, n): self.name = n
    def set_scratch(self, b): pass
    def set_read_only(self, b): pass
    def run_command(self, name, args=None):
        if name == "pdf_pane_replace":
            self.text = (args or {}).get("text", "")
            # Sublime's own `replace` leaves the selection over what it
            # wrote, which is why the note panel arrived looking
            # highlighted. The fake has to do that too, or the fix for it
            # is measured against a panel that could not have the bug.
            self.selection = [(0, len(self.text))]

    def sel(self):
        return _FakeSel(self)


class FakeInput:
    """An input box holding typed text (the note's, say). Showing an output
    panel over it closes it through its on_cancel (pwfocus rig 2026-10-31;
    le-rig2 A1 for the annotation panel, 2026-12-15), as report_probe's
    InputPanel models it."""

    def __init__(self):
        self.cancelled = 0

    def cancel(self):
        self.cancelled += 1


class FakeWindow:
    def __init__(self):
        self.opened = []
        self.panels = {}
        self.shown = []
        # The panel shown, as active_panel() reads it ("input" while an
        # input box is up), and that box when there is one.
        self.panel = None
        self.input = None

    def active_panel(self): return self.panel

    def new_file(self):
        v = FakeView()
        self.opened.append(v)
        return v

    def create_output_panel(self, name, unlisted=False):
        # Named panels are reused, which is the whole reason a panel was
        # chosen over a tab: twenty notes must not leave twenty of anything.
        panel = self.panels.get(name)
        if panel is None:
            panel = FakeView()
            self.panels[name] = panel
        return panel

    def run_command(self, name, args=None):
        if name == "show_panel":
            self.shown.append((args or {}).get("panel"))
            if self.panel == "input" and self.input is not None:
                self.input.cancel()
            self.panel = (args or {}).get("panel")
        elif name == "hide_panel":
            self.panel = None

    def focus_view(self, v): pass
    def views(self, include_transient=False): return []


def settle(v, rounds=80):
    for _ in range(rounds):
        with v.text_cond:
            v._text_wake = True
            v.text_cond.notify()
        time.sleep(0.01)
        sublime.drain()


def _label_of(viewer, page):
    for annot in viewer.annots_by_page.get(page, ()):
        if annot.kind == "Highlight":
            return V._annot_label(annot)
    return ""


backend = detect_backend("mupdf")
tmp = tempfile.mkdtemp()
pdf = os.path.join(tmp, "annotated.pdf")
shutil.copy(os.path.join(FIX, "inherited-box.pdf"), pdf)

# A Highlight over three consecutive lines of page 1, so the multi-rect
# case is real: one quad per line, which is what a reader dragging over a
# paragraph in another editor produces.
import PdfPane.core.pdftext as pdftext
page1 = pdftext.parse_xml(backend.stext(pdf, [1], "xml"))[0]
rows = [line.box for line in page1.lines[:3]]
script = os.path.join(tmp, "w.js")
with open(script, "w") as fh:
    fh.write("""
var d = Document.openDocument(scriptArgs[0]);
var p = d.loadPage(0);
var a = p.createAnnotation('Highlight');
var quads = [];
var parts = scriptArgs[1].split(';');
for (var i = 0; i < parts.length; i++) {
	var b = parts[i].split(' ').map(Number);
	quads.push([b[0], b[1], b[2], b[1], b[0], b[3], b[2], b[3]]);
}
a.setQuadPoints(quads);
a.setContents(scriptArgs[2]);
a.update();
var q = p.createAnnotation('Square');
q.setRect([40, 600, 200, 640]);
q.update();                      /* no contents: nothing to say */
d.save(scriptArgs[0], 'incremental');
""")
NOTE = "Three lines of it, and a comment long enough to need wrapping."
subprocess.run(
    backend.argv("mutool", "run", backend.path(script), backend.path(pdf),
                 ";".join(" ".join(str(v) for v in r) for r in rows), NOTE),
    capture_output=True)

view = FakeView()
window = FakeWindow()
view.window_ = window
v = V.Viewer(view, pdf, backend)
v.layout = Layout(backend.geometry(pdf), chrome=24.0)
v.layout.set_width(WIDTH)
v.width = WIDTH
v.tab_place.visible = (0, 2)
v._ranges = [v.tab_place.visible]
# The pages drawn, as every open draws them before a press can reach one:
# since the drawn window (2026-12-02) a press on a page not drawn is refused.
# The buffer one line per page, as write_buffer leaves it.
view.size = lambda: v.n_pages() - 1
v.apply_phantoms()

# ----------------------------------------------------------------------
# 1. the pass
# ----------------------------------------------------------------------
check("nothing is read before it is asked for", v.annots_state == "absent",
      v.annots_state)
v.start_annots()
settle(v)
check("the pass completes", v.annots_state == "ready", v.annots_state)
check("and finds both pages", sorted(v.annots_by_page) == [0, 5],
      str(sorted(v.annots_by_page)))
check("it is idempotent", (v.start_annots() or v.annots_state) == "ready")

marked = [a for a in v.annots_by_page[0] if a.kind == "Highlight"]
check("a highlight over three lines keeps three rects",
      marked and len(marked[0].rects) == 3,
      "%d rect(s)" % (len(marked[0].rects) if marked else 0))
check("in the space the text is in",
      marked and all(abs(r[1] - row[1]) < 1.5
                     for r, row in zip(marked[0].rects, rows)),
      str([round(r[1], 1) for r in marked[0].rects]) + " vs "
      + str([round(r[1], 1) for r in rows]))
check("and the fixture's own note is read too",
      any(a.kind == "Text" and a.contents for a in v.annots_by_page[5]))

# ----------------------------------------------------------------------
# 2. what the page draws for them
# ----------------------------------------------------------------------
v.cache[0] = v.placeholder
w0, h0 = v.layout.page_size(0)
bands, hrefs, titles = v.page_bands(0, w0, h0)
hot = [(b, t) for b, href, t in zip(bands, hrefs, titles)
       if href == V.CLICK_HREF]
check("the annotation with a note gets one hit area per rect",
      len(hot) == 3, "%d" % len(hot))
check("each carries its text as a tooltip",
      all(t and NOTE.split(",")[0] in " ".join(t.split()) for _b, t in hot),
      str(hot[0][1])[:60].replace("\n", "|") if hot else "")
check("and names the kind first",
      all(t.startswith("Highlight:") for _b, t in hot))
# The tooltip is the only thing this package can put near the pointer -- a
# popup is placed at a text point and this buffer is one line per PAGE, so
# its only anchor is the page top, which is off screen exactly when the
# reader is at the bottom of a long page. So the hover carries the note,
# wrapped here, because Sublime splits a title on newlines and wraps
# nothing itself.
check("the tooltip is wrapped, not one enormous line",
      hot and all(len(part) <= V.ANNOT_TOOLTIP_COLS + 12
                  for part in hot[0][1].split("\n")),
      "longest %d cols"
      % max(len(p) for p in hot[0][1].split("\n")) if hot else "")
check("and carries the whole note when it fits",
      hot and hot[0][1].rstrip().endswith("wrapping."),
      hot[0][1].split("\n")[-1] if hot else "")
# The Square has no contents. The page image already shows it completely,
# so an anchor would buy a hand pointer and nothing else.
check("the one with nothing to say gets no anchor at all", len(hot) == 3,
      "%d anchors for 2 annotations" % len(hot))

# ----------------------------------------------------------------------
# 2b. the heading line: who made the mark, and when
# ----------------------------------------------------------------------
# The fixture signs nothing, so the byline is set on the object here. A
# probe that only read the fixture would pass whether or not either field
# was carried at all -- the round trip through mutool is asserted in
# tests/test_renderer.py, which writes a real name with setAuthor().
marked[0].author = "R. Marginal"
marked[0].when = "2024-08-20T19:06:55Z"
signed = V._annot_label(marked[0])
head, rest = signed.split("\n", 1)
check("the tooltip names who made the mark, and when",
      head == "Highlight -- R. Marginal, 20 Aug 2024:", repr(head))
check("and the note starts on its own line, not after the colon",
      rest.startswith(NOTE[:12]), repr(rest[:40]))
unsigned = V._annot_label(V.R.PageAnnotation(0, "Text", [(0, 0, 1, 1)], "hi"))
check("an unsigned mark heads with just its kind",
      unsigned.split("\n")[0] == "Text:", repr(unsigned))
marked[0].author = ""
marked[0].when = ""
v._html.clear()

# ----------------------------------------------------------------------
# 2c. the line an edit leaves behind, when it keeps somebody's provenance
# ----------------------------------------------------------------------
# The note is the reader's document. A package that grows it by a line
# every time a typo is fixed is worse than one that says nothing, so the
# trailing line is REWRITTEN rather than added to.
once = V._edited_by("their remark", "R. Marginal", today="28 Aug 2026")
check("an edit adds a line naming who and when",
      once == "their remark\n\nEdited by: R. Marginal On: 28 Aug 2026",
      repr(once))
twice = V._edited_by(once, "R. Marginal", today="29 Aug 2026")
check("editing again rewrites that line rather than stacking another",
      twice.count("Edited by:") == 1 and "29 Aug 2026" in twice,
      repr(twice))
third = V._edited_by(twice, "Someone Else", today="30 Aug 2026")
check("and a different editor replaces it too, not appends",
      third.count("Edited by:") == 1 and "Someone Else" in third,
      repr(third))
own = V._edited_by("Edited by: me, in my own words On: nothing",
                   "R. Marginal", today="28 Aug 2026")
check("a note whose own text merely starts that way is left alone",
      own.count("Edited by:") == 2, repr(own))

# ----------------------------------------------------------------------
# 3. the press
# ----------------------------------------------------------------------
rect = marked[0].rects[1]
mid = ((rect[0] + rect[2]) / 2.0, (rect[1] + rect[3]) / 2.0)
check("a point inside it finds it", v.annot_at(0, *mid) is marked[0])
check("a point outside finds nothing",
      v.annot_at(0, rect[0] - 40.0, mid[1]) is None)

scale = w0 / v.layout.boxes[0].w_pt


def note_text():
    """What is in the note panel, or "" if there is no such panel.

    Through .get, so that a change which makes a differently-named panel
    per note reports as a named check failing rather than as a KeyError
    three lines earlier -- a crash says something broke, a check says what.
    """
    panel = window.panels.get(V.ANNOT_PANEL)
    return panel.text if panel is not None else ""


def press_annot():
    v.click(mid[0] * scale + v.paper_left(),
            v.layout.offsets()[0] + v.layout.chrome + mid[1] * scale)


# EVERY annotation with a comment opens on a press, including one the
# hover showed completely. It carries an anchor, an anchor is where the
# hand appears, and a hand is a promise that a press will act -- so a note
# that can be hovered and not pressed is the page-sized focus band's
# over-promise in miniature.
del window.shown[:]
press_annot()
check("a press opens the note even when the hover showed all of it",
      window.shown == ["output." + V.ANNOT_PANEL], str(window.shown))
check("carrying the note it was hovering",
      NOTE.split(",")[0] in note_text(),
      note_text()[-30:])
check("in a PANEL, not a tab -- a note is transient and a tab is not",
      not window.opened, "%d tab(s)" % len(window.opened))
check("and nothing in it is selected -- it is a reading surface",
      len(window.panels[V.ANNOT_PANEL].selection) == 0,
      repr(window.panels[V.ANNOT_PANEL].selection))

# ----------------------------------------------------------------------
# an annotation lying on top of one of the document's own links
# ----------------------------------------------------------------------
# Reported from the editor 2026-08-28: *"if the note is located on top of a
# link, I get the link's tooltip and context. On click I follow the link."*
# Both halves were ordering and both were ours: the press by the order the
# lookups run in click(), the tooltip by the rank the band is emitted at.
from PdfPane.core.renderer import PageLink

over = marked[0].rects[1]
v.links_by_page = {0: [PageLink(0, (over[0] - 2.0, over[1] - 2.0,
                                    over[2] + 2.0, over[3] + 2.0),
                                None, "https://example.invalid/no-open")]}
v.links_state = "ready"
v._html.clear()

check("the link really does cover the note", v._link_at(0, *mid) == 0)
followed = []
v._follow_link = lambda page, index, clone=None: followed.append(index)
del window.shown[:]
press_annot()
check("a press there opens the note and does NOT follow the link",
      window.shown == ["output." + V.ANNOT_PANEL] and not followed,
      "shown %s, followed %s" % (window.shown, followed))

# NO CHECK HERE on which of the two owns the TOOLTIP, and the absence is
# the finding. Emission order is sorted by (top, rank, area), so top
# dominates: swapping BAND_RANK_ANNOT and BAND_RANK_LINK produced byte-
# identical html both ways, measured 2026-08-28. A tooltip check written
# against this fixture passes whichever way the ranks are set, which is a
# check that tests nothing. Giving an annotation the tooltip over a link it
# covers needs the band emitted after the link regardless of vertical
# order, and that is the rule the top-to-bottom sort exists to keep.

del v._follow_link
v.links_by_page = {}
v.links_state = "absent"
v._html.clear()

# ----------------------------------------------------------------------
# copying what is under the pointer, without a page fetch
# ----------------------------------------------------------------------
# Copy > Note is the cheapest entry in that submenu: annot_at is cached
# and text_of already counts an unsaved edit, so unlike Word and Line it
# reads nothing from the document. Driven through the command, because
# what is being checked is the GATE as much as the copy -- an entry must
# not be offered where it would refuse.
import PdfPane.core.pdfpane as P

# A command finds its Viewer through V.for_view, which reads V.VIEWERS --
# and a Viewer built directly, as this probe does, never registers itself.
# Without this every gate below answers False for the right reason and the
# checks would be measuring the registry, not the menu.
V.VIEWERS[view.id()] = v

copy = P.PdfPaneCopyCommand(view)
window_event = {"x": mid[0] * scale + v.paper_left(),
                "y": v.layout.offsets()[0] + v.layout.chrome + mid[1] * scale}
view.window_to_layout = lambda xy: (xy[0], xy[1])

sublime.set_clipboard("")
check("Copy > Note is offered over an annotation that has text",
      copy.is_visible("note", window_event))
copy.run(None, unit="note", event=window_event)
check("and copying it takes the note, not the page",
      sublime.get_clipboard() == NOTE, repr(sublime.get_clipboard()[:40]))

off_page = {"x": 5.0, "y": 5.0}
# ON the page, but nowhere near the annotation's row: blank paper.
blank_event = {"x": mid[0] * scale + v.paper_left(),
               "y": (v.layout.offsets()[0] + v.layout.chrome
                     + (rect[3] + 400.0) * scale)}
check("it is NOT offered where there is no annotation",
      not copy.is_visible("note", off_page))
check("nor is Word, off the paper",
      not copy.is_visible("word", off_page))
check("but the whole page always is -- it is what keeps Copy from "
      "opening onto nothing",
      copy.is_visible("page", off_page))
# An entry must never offer what it will refuse -- and "Highlight this
# word" answered True for every press anywhere, including the grey margin
# beside the paper. Reported from the editor 2026-08-28: *"On right-click I
# always get 'Highlight this word', in any context, even on blank."*
hi = P.PdfPaneHighlightHereCommand(view)
check("Highlight is offered over a page",
      hi.is_visible(window_event))
check("and NOT off the paper", not hi.is_visible(off_page))
check("nor when the menu gave no position at all",
      not hi.is_visible(None))

# And the same on BLANK PAPER, which is a different question from being
# off it. The gate asked whether a PAGE was under the pointer, because
# knowing whether a WORD was there was thought to need a subprocess -- so
# both Highlight and the four Copy text units offered themselves over a
# margin. It needs the row geometry the index keeps, which is now kept for
# every document. Reported 2026-08-29 against Copy -- "I thought it is
# dynamic, so those should only appear if a word is close" -- and it was
# the same condition for Highlight.
#
# Until the index reaches a page, text_near answers None and the entries
# are SHOWN: an entry that vanishes and comes back a second later reads as
# broken. That is why the checks above pass with no boxes at all, and why
# these have to put some there to mean anything.
import array
v.line_boxes[0] = array.array("f", [rect[0], rect[1], rect[2], rect[3]])
check("Highlight is still offered ON a row", hi.is_visible(window_event))
check("but NOT on blank paper once the page is indexed",
      not hi.is_visible(blank_event), str(blank_event))
check("and neither is Copy > Word", not copy.is_visible("word", blank_event))
check("nor Sentence, nor Paragraph",
      not copy.is_visible("sentence", blank_event)
      and not copy.is_visible("paragraph", blank_event))
check("while Copy > All text on this page still is -- it keeps the "
      "submenu from opening onto nothing",
      copy.is_visible("page", blank_event))
check("and a sticky note is still offered there, because bare paper is "
      "where one goes",
      P.PdfPaneNoteHereCommand(view).is_visible(blank_event))
# The same condition again, and the one whose own refusal already said so:
# "no text there -- inverse search needs a line".
v.sync_usable = lambda: True
src_gated = P.PdfPaneSourceHereCommand(view)
check("Open the source of this line is offered ON a row",
      src_gated.is_visible(window_event))
check("and not on blank paper, which its own error message knew",
      not src_gated.is_visible(blank_event))
del v.sync_usable
v.line_boxes.pop(0, None)

# The same fault, milder: Open the source of this line asked only whether
# SyncTeX was usable at all, so it showed in the margin too.
src = P.PdfPaneSourceHereCommand(view)
v.sync_usable = lambda: True
check("the source entry is offered over a page", src.is_visible(window_event))
check("and not beside it", not src.is_visible(off_page))
del v.sync_usable

del view.window_to_layout

# A note too long for the hover: the click is the way to read the rest, and
# a TAB rather than a popup, because a tab is placed nowhere and is
# therefore always on screen.
long_note = " ".join("word%d" % i for i in range(400))
marked[0].contents = long_note
v._html.pop(0, None)
check("a long note is cut in the tooltip",
      _label_of(v, 0).endswith("click to read the rest"),
      _label_of(v, 0)[-40:].replace("\n", "|"))
del window.shown[:]
press_annot()
press_annot()
check("and a press on it opens the panel too",
      window.shown == ["output." + V.ANNOT_PANEL] * 2, str(window.shown))
check("carrying the whole note",
      note_text().strip().endswith("word399"),
      note_text().strip()[-20:])
check("naming the kind and the page",
      note_text().startswith("Highlight annotation, "
                                                   "page 1"),
      note_text().split("\n")[0])
# Three presses in this probe, one panel: a named output panel is reused,
# which is the whole reason a panel beats a tab here. Twenty annotations
# must not leave twenty of anything.
check("and reusing the one panel rather than making another",
      list(window.panels) == [V.ANNOT_PANEL], str(list(window.panels)))
marked[0].contents = NOTE

# ----------------------------------------------------------------------
# 3b. Escape over the annotation panel (design le-escape rev 3)
# ----------------------------------------------------------------------
# Escape's clear-the-search binding (K1) stands aside while one of
# PdfPane's own bottom panels is shown, the annotation panel among them, so
# Escape there is Sublime's hide_panel: it closes the panel and keeps the
# search, which makes the bar's "escape to close" true (E4).
import json
import re

KEYMAPS = os.path.realpath(os.path.join(HERE, "PdfPane"))
listener = P.PdfPaneListener()


def k1_matches(in_view, platform):
    """Does Escape's clear-the-search binding match in `in_view`, by its
    context in `platform`'s keymap, each key answered as Sublime asks it:
    a setting from the view, every other key from PdfPane's listener?"""
    path = os.path.join(KEYMAPS, "Default (%s).sublime-keymap" % platform)
    with open(path, encoding="utf-8") as f:
        text = re.sub(r"^\s*//.*$", "", f.read(), flags=re.M)
    bindings = json.loads(re.sub(r",(\s*[\]}])", r"\1", text))
    clear = [b for b in bindings if b["keys"] == ["escape"]
             and b["command"] == "pdf_pane_find_clear"]
    for context in clear[0]["context"]:
        name, operand = context["key"], context.get("operand", True)
        if name.startswith("setting."):
            ok = in_view.settings().get(name[len("setting."):]) == operand
        else:
            ok = bool(listener.on_query_context(
                in_view, name, sublime.OP_EQUAL, operand, True))
        if not ok:
            return False
    return True


def k1_everywhere(in_view):
    return [k1_matches(in_view, platform)
            for platform in ("Linux", "OSX", "Windows")]


def panel_shown(in_view):
    return listener.on_query_context(in_view, "pdfpane_panel_shown",
                                     sublime.OP_EQUAL, True, False)


view.settings().set("pdf_pane_view", True)
v.search = object()                     # a search up: K1's other clauses
window.panel = None
check("E4 with a search up and no panel, Escape clears it (K1, 3 OSes)",
      k1_everywhere(view) == [True] * 3, str(k1_everywhere(view)))
press_annot()
check("E4 a press shows the annotation panel",
      window.active_panel() == "output." + V.ANNOT_PANEL,
      repr(window.active_panel()))
check("E4 and pdfpane_panel_shown holds for the PDF view",
      panel_shown(view) is True, repr(panel_shown(view)))
check("E4 so K1 stands aside: Escape is Sublime's hide_panel (3 OSes)",
      k1_everywhere(view) == [False] * 3, str(k1_everywhere(view)))
window.run_command("hide_panel", {"cancel": True})
check("E4 once the panel is closed, pdfpane_panel_shown is False",
      panel_shown(view) is False, repr(panel_shown(view)))
check("E4 and a second Escape clears the search (K1, 3 OSes)",
      k1_everywhere(view) == [True] * 3, str(k1_everywhere(view)))
v.search = None

# ----------------------------------------------------------------------
# 3c. a clone of the PDF in a second window (design le-escape rev 3, 5.4)
# ----------------------------------------------------------------------
# The panel opens in the window of the view the press landed in, and its
# "escape to close" is said on that view only: in the tab's window it
# would lie twice -- a panel the window pressed in does not have, and a
# line in a window whose Escape cannot close it (E6; attack 1 of rev 1).
window_b = FakeWindow()
clone_view = FakeView()
clone_view.id = lambda: 2
clone_view.window_ = window_b
clone_place = V.Place(v, clone_view, False)
clone_place.live = lambda: True         # a window lists it
v.places[clone_view.id()] = clone_place
LINE = "PdfPane: Highlight annotation -- escape to close"


def said(on_view):
    return on_view._status.get("pdfpane_sync")


for each in (view, clone_view):
    each._status.clear()
window.panel = window_b.panel = None
del window.shown[:]
v.click(mid[0] * scale + v.paper_left(),
        v.layout.offsets()[0] + v.layout.chrome + mid[1] * scale,
        place=clone_place)
check("E6a a press in the clone opens the panel in ITS window (B)",
      window_b.shown == ["output." + V.ANNOT_PANEL] and window.shown == [],
      "A %s, B %s" % (window.shown, window_b.shown))
check("E6a and the line is the clone's, not the tab's in window A",
      said(clone_view) == LINE and said(view) is None,
      "clone %r, tab %r" % (said(clone_view), said(view)))
check("E6c Escape in the clone stands aside: pdfpane_panel_shown holds",
      panel_shown(clone_view) is True and panel_shown(view) is False,
      "clone %r, tab %r" % (panel_shown(clone_view), panel_shown(view)))
for each in (view, clone_view):
    each._status.clear()
window.panel = window_b.panel = None
del window.shown[:]
del window_b.shown[:]
press_annot()
check("E6b a press in the tab opens the panel in window A",
      window.shown == ["output." + V.ANNOT_PANEL] and window_b.shown == [],
      "A %s, B %s" % (window.shown, window_b.shown))
check("E6b and the clone in window B is not told 'escape to close'",
      said(view) == LINE and said(clone_view) is None,
      "tab %r, clone %r" % (said(view), said(clone_view)))
del v.places[clone_view.id()]
window.panel = None

# ----------------------------------------------------------------------
# 3d. a press while an input box is up (design le-escape rev 3, 5.4b)
# ----------------------------------------------------------------------
# Showing the annotation panel over an input box closes the box through its
# on_cancel and loses what was typed (le-rig2 A1, 8 of 8). So a press waits
# for it, as Status and Report a bug do: no panel, the box and its text
# kept, and one line on the pressed view's bar saying why (E7). The fake
# window runs the box's on_cancel when a panel is shown over it.
WAIT = ("PdfPane: the annotation's text would close the input box that is "
        "open -- click back into it and finish it, or press Escape there, "
        "then click the annotation again")
followed = []
v.links_by_page = {0: [PageLink(0, (over[0] - 2.0, over[1] - 2.0,
                                    over[2] + 2.0, over[3] + 2.0),
                                None, "https://example.invalid/no-open")]}
v.links_state = "ready"
v._follow_link = lambda page, index, clone=None: followed.append(index)
for each in (view, clone_view):
    each._status.clear()
del window.shown[:]
del window_b.shown[:]
window.panel, window.input = "input", FakeInput()
press_annot()
check("E7a a press with an input box up shows no panel",
      window.shown == [] and window.active_panel() == "input",
      "shown %s, active %r" % (window.shown, window.active_panel()))
check("E7a the box's on_cancel is not provoked: its text is kept",
      window.input.cancelled == 0, "%d cancel(s)" % window.input.cancelled)
check("E7a the pressed view's bar says why, and how to read it after",
      said(view) == WAIT, repr(said(view)))
check("E7a nor does the refused press follow the link beneath",
      not followed, str(followed))
window.panel, window.input = None, None
del window.shown[:]
window_b.panel, window_b.input = "input", FakeInput()
press_annot()
check("E7b a box in ANOTHER window does not stop a press in this one",
      window.shown == ["output." + V.ANNOT_PANEL] and window_b.shown == []
      and window_b.input.cancelled == 0,
      "A %s, B %s, B's cancels %d" % (window.shown, window_b.shown,
                                      window_b.input.cancelled))
del window.shown[:]
window.panel = None
v.click(mid[0] * scale + v.paper_left(),
        v.layout.offsets()[0] + v.layout.chrome + mid[1] * scale,
        place=clone_place)
check("E7c a press in a clone whose window has the box up waits there",
      window.shown == [] and window_b.shown == []
      and window_b.input.cancelled == 0 and said(clone_view) == WAIT,
      "A %s, B %s, B's cancels %d, clone %r"
      % (window.shown, window_b.shown, window_b.input.cancelled,
         said(clone_view)))
window_b.panel, window_b.input = None, None
del v._follow_link
v.links_by_page = {}
v.links_state = "absent"
v._html.clear()

# ----------------------------------------------------------------------
# 4. a backend that cannot read them
# ----------------------------------------------------------------------
class NoAnnots:
    name = "poppler-ish"
    supports_annotations = False
    supports_links = False
    supports_stext = False


v2 = V.Viewer(FakeView(), pdf, NoAnnots())
v2.layout = v.layout
v2.start_annots()
check("a backend without the capability declines quietly",
      v2.annots_state == "unsupported", v2.annots_state)
check("and draws nothing", not v2.annots_by_page)

shutil.rmtree(tmp, ignore_errors=True)
# ----------------------------------------------------------------------
# 5. a note's own line breaks
# ----------------------------------------------------------------------
# Reported from a real thesis: 69 of its 150 reviewer notes carry breaks,
# and none of them reached the reader. The transport flattened them, so the
# tooltip showed one river of words -- and every edit and removal of such a
# note silently matched nothing, the text compared not being the text in
# the file.
from PdfPane.core.renderer import PageAnnotation
tmp2 = tempfile.mkdtemp()
broken = os.path.join(tmp2, "breaks.pdf")
shutil.copy(os.path.join(FIX, "inherited-box.pdf"), broken)
NOTE2 = "first line\nsecond line\n\nafter a blank one"
backend.write_annotations(broken, [PageAnnotation(
    0, "Text", [(120.0, 120.0, 138.0, 138.0)], NOTE2)])
v3 = V.Viewer(FakeView(), broken, backend)
v3.layout = Layout(backend.geometry(broken), chrome=24.0)
v3.layout.set_width(WIDTH)
v3.width = WIDTH
v3.start_annots()
settle(v3)
kept = [a for a in v3.annots_by_page.get(0, ()) if a.kind == "Text"]
check("a note arrives with its breaks intact",
      kept and kept[0].contents == NOTE2,
      repr(kept[0].contents[:40]) if kept else "none")
label = V._annot_label(kept[0]) if kept else ""
check("the tooltip keeps them rather than running the words together",
      label.count("\n") >= 3, "%d line(s)" % (label.count("\n") + 1))
check("including the blank line between two remarks",
      "" in label.split("\n")[1:], repr(label.split("\n")[1:4]))
check("and a long paragraph is still wrapped inside them",
      all(len(part) <= V.ANNOT_TOOLTIP_COLS + 12
          for part in label.split("\n")))

# ----------------------------------------------------------------------
# 6. a pending mark looks like what the save will do (UX #5, #6, #7)
# ----------------------------------------------------------------------
# His "fix all three", 2026-12-01. An edit is not a removal, so it wears
# the band of a change still to be saved, never the red one; a new note's
# hover is wrapped like every other note's; and a mark queued for removal
# says so on hover -- its old anchor, whose press annot_at refuses, no
# longer covers the red band with the note's plain label.
v3.cache[0] = v3.placeholder
w3, h3 = v3.layout.page_size(0)


def pending_bands(viewer):
    viewer._html.pop(0, None)
    out = viewer.page_bands(0, w3, h3)
    return list(zip(*out)) if out[0] else []


palette3 = v3.bands_for(0)
if kept:
    v3.pending = [V.PendingMark("note", kept[0], text="an edit of it",
                                base=kept[0].contents)]
    marks = [(b, t) for b, href, t in pending_bands(v3)
             if href is None and t and "edited note" in t]
    check("an edited note wears the pending band, not the red one",
          marks and all(b[-1] == palette3["pending"] for b, _t in marks),
          "%d band(s), %s" % (len(marks), [
              "pending" if b[-1] == palette3["pending"] else
              "removing" if b[-1] == palette3["removing"] else "other"
              for b, _t in marks]))
else:
    check("an edited note wears the pending band, not the red one", False,
          "NOT RUN: no note read")

LONG_NEW = ("a new note of mine, " * 30).strip() + "\nits second line"
v3.pending = [V.PendingMark("add", PageAnnotation(
    0, "Text", [(300.0, 300.0, 318.0, 318.0)], LONG_NEW))]
new_titles = [t for _b, href, t in pending_bands(v3)
              if href is None and t and "not saved yet" in t]
check("a new note's hover is wrapped",
      new_titles and len(new_titles[0].split("\n")) > 3 and all(
          len(part) <= V.ANNOT_TOOLTIP_COLS + 12
          for part in new_titles[0].split("\n")),
      "longest %d cols" % max(len(p) for p in new_titles[0].split("\n"))
      if new_titles else "no title")
check("and keeps the note's own line break",
      new_titles and new_titles[0].split("\n")[-1] == "its second line",
      repr(new_titles[0].split("\n")[-1]) if new_titles else "")

if kept:
    v3.pending = [V.PendingMark("remove", kept[0],
                                base=kept[0].contents)]
    titled = [(href, t) for _b, href, t in pending_bands(v3) if t]
    check("a mark queued for removal says so on hover, and only that",
          titled and all("will be REMOVED" in t for _h, t in titled),
          str([t.split("\n")[0] for _h, t in titled]))
    check("and offers no hand a press would refuse",
          not [h for h, _t in titled if h == V.CLICK_HREF]
          and v3.annot_at(0, 129.0, 129.0) is None,
          str([h for h, _t in titled]))
else:
    check("a mark queued for removal says so on hover, and only that",
          False, "NOT RUN: no note read")

# F3 of the decisions review: a note edited, then removed, before a save.
# Both ops stay pending; the save removes the mark, so only the removal is
# drawn -- no green edit band beside the red one, no second tooltip.
if kept:
    v3.pending = [V.PendingMark("note", kept[0], text="an edit of it",
                                base=kept[0].contents),
                  V.PendingMark("remove", kept[0], base=kept[0].contents)]
    drawn = [(b[-1], href, t) for b, href, t in pending_bands(v3) if t]
    check("a note edited and then removed shows the removal alone",
          drawn and all(src == palette3["removing"] and href is None
                        and "will be REMOVED" in t
                        for src, href, t in drawn),
          str([("removing" if src == palette3["removing"] else "pending"
                if src == palette3["pending"] else "other",
                t.split("\n")[0]) for src, _h, t in drawn]))
else:
    check("a note edited and then removed shows the removal alone", False,
          "NOT RUN: no note read")
v3.pending = []
shutil.rmtree(tmp2, ignore_errors=True)

print()
if FAILURES:
    print("FAILED: " + ", ".join(FAILURES))
    sys.exit(1)
print("annot_probe: all checks passed")

"""Probe: making an annotation, and the save that commits it.

M8 phase 3 -- the first thing this package writes into a reader's file, so
what it holds to contract is mostly about NOT writing:

  * a mark is PENDING. Nothing reaches the document until a save, because
    a mark must be an act and never a side effect of a click;
  * the tab goes modified, which is what makes the dot appear and closing
    ask -- set_scratch is the switch, since is_dirty() is read-only;
  * the refusal that normally eats every save STANDS ASIDE when there is
    something to write, or on_pre_save would never run and the marks would
    have no way out;
  * the write is incremental: the original bytes stay byte-for-byte at the
    head of the file;
  * a FAILED write keeps the marks. Losing the reader's work to a fault
    that also failed to save it would be two losses for one;
  * a plugin reload does not lose them either -- they are mirrored onto the
    view's settings, because rebuild_views() makes a new Viewer and
    re-applies set_scratch(True).

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 write_probe.py
"""
import atexit
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import PdfPane.core.viewer as V
import PdfPane.core.pdfpane as P
from PdfPane.core.layout import Layout
from PdfPane.core.renderer import PageAnnotation, RendererError, detect_backend

HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(os.path.realpath(os.path.join(HERE, "PdfPane")),
                   "tests", "fixtures")
WIDTH = 800
FAILURES = []


def check(label, ok, detail=""):
    print("%-58s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAILURES.append(label)


class FakeView(sublime.ViewPhantoms):  # the buffer's phantoms (harness)
    _next = 1

    def line_height(self): return 18.0      # what round 18 measured at
    def __init__(self, name=None):
        sublime.made(self)            # open in a window (15g: liveness)
        self._s = sublime._Settings()
        self._status = {}
        self._name = name
        self.scratch = True
        self.text = ""
        self.window_ = None
        self.id_ = FakeView._next
        FakeView._next += 1

    def id(self): return self.id_
    def buffer_id(self): return self.id_     # one buffer per fake view
    def is_valid(self): return True
    def window(self): return self.window_
    def file_name(self): return self._name
    def retarget(self, name): self._name = name
    def viewport_position(self): return (0.0, 0.0)
    def em_width(self): return 8.25  # the shield's 11 (Consolas, rig RI-4)
    def viewport_extent(self): return (float(WIDTH) + 40, 900.0)
    def set_viewport_position(self, p, a=True): pass
    def text_point(self, row, col): return row
    def set_status(self, k, v): self._status[k] = v
    def erase_status(self, k): self._status.pop(k, None)
    def settings(self): return self._s
    def style(self): return {"background": "#303841", "foreground": "#d8dee9"}
    # The buffer's text, as pdf_pane_replace leaves it: a Save As judges
    # the buffer it writes by it (C1, step 8b); a fake answering 0 for every
    # buffer was "not page lines" for every tab of more than one page.
    def size(self): return len(self.text)
    def substr(self, region): return self.text[region.begin():region.end()]
    def set_scratch(self, flag): self.scratch = flag
    def is_scratch(self): return self.scratch
    # Sublime's own reading (v3.10 reads it): this fake's scratch is the
    # switch, and a fake that is not scratch has been touched.
    def is_dirty(self): return not self.scratch
    def is_loading(self): return False
    def set_read_only(self, flag): pass
    def is_read_only(self): return False

    # The tab's caption. Recorded rather than ignored: the adopt step calls
    # set_name inside a try/except, so a fake without it swallows the call
    # and the check for it cannot fail.
    #
    # AND IT DROPS THE FILE NAME, which is the hostile part and the whole
    # reason this fake earns its keep. In the editor 2026-08-29 a Save As
    # left the view answering file_name() with None, and SublimeLinter's
    # on_post_save_async -- which runs only when a save really completes --
    # died on open(None) reaching for it. The only naming call in that path
    # is set_name, and _open_pdf has always followed it with a retarget
    # (new_file, set_name, retarget), which is why nothing else ever showed
    # this. A fake that kept _name through a set_name would let the missing
    # retarget pass unnoticed, exactly as an over-kind fake has done twice
    # before in this file.
    name = ""

    def set_name(self, n):
        self.name = n
        self._name = None

    def run_command(self, name, args=None):
        if name == "pdf_pane_replace":
            self.text = (args or {}).get("text", "")
            # Sublime's `replace` leaves the selection over what it wrote.
            self.selection = [(0, len(self.text))]

    selection = []

    def sel(self):
        # The note panel is a reading surface and clears its selection, so
        # a fake that cannot be asked for one turns a working call into an
        # AttributeError on a worker thread.
        view = self

        class _Sel:
            def clear(self): view.selection = []
            def __len__(self): return len(view.selection)

        return _Sel()


class FakeWindow:
    """Enough for the note panel: a named output panel, reused."""

    def __init__(self):
        self.panels = {}
        self.shown = []

    def id(self): return 1
    def active_view(self): return None
    def active_panel(self): return None     # no input box up (5.4b's test)

    def create_output_panel(self, name, unlisted=False):
        panel = self.panels.get(name)
        if panel is None:
            panel = FakeView()
            self.panels[name] = panel
        return panel

    def run_command(self, name, args=None):
        if name == "show_panel":
            self.shown.append((args or {}).get("panel"))

    def focus_view(self, v): pass
    def views(self, include_transient=False): return []
    def status_message(self, m): pass


def wait(predicate, rounds=200):
    for _ in range(rounds):
        sublime.drain()
        if predicate():
            return True
        time.sleep(0.02)
    return False


def own_tmp():
    """A folder of this probe's own in the temp folder, removed at its exit
    whatever happens before (the gate counts what a probe leaves there)."""
    folder = tempfile.mkdtemp()
    atexit.register(shutil.rmtree, folder, True)
    return folder


backend = detect_backend("mupdf")
tmp = own_tmp()
pdf = os.path.join(tmp, "marked.pdf")
shutil.copy(os.path.join(FIX, "inherited-box.pdf"), pdf)
with open(pdf, "rb") as fh:
    ORIGINAL = fh.read()

view = FakeView(pdf)
window = FakeWindow()
view.window_ = window
view.settings().set("pdf_pane", True)
view.settings().set("pdf_pane_path", pdf)
v = V.Viewer(view, pdf, backend)
V.VIEWERS[view.id()] = v
v.layout = Layout(backend.geometry(pdf), chrome=24.0)
v.layout.set_width(WIDTH)
v.width = WIDTH
v.tab_place.visible = (0, 0)
v._ranges = [v.tab_place.visible]
v.cache[0] = v.placeholder

# ----------------------------------------------------------------------
# 1. the gesture: a word, not a line
# ----------------------------------------------------------------------
import PdfPane.core.pdftext as pdftext
page1 = pdftext.parse_xml(backend.stext(pdf, [1], "xml"))[0]
line = page1.lines[0]
scale = v.layout.page_size(0)[0] / v.layout.boxes[0].w_pt
x_pt = line.box[0] + 2.0
y_pt = (line.box[1] + line.box[3]) / 2.0

check("nothing is pending to begin with", not v.pending)
check("and the tab is scratch, so it shows no dot", view.is_scratch())

v.highlight_at(x_pt * scale + v.paper_left(),
               v.layout.offsets()[0] + v.layout.chrome + y_pt * scale)
check("the mark arrives", wait(lambda: bool(v.pending)),
      "%d pending" % len(v.pending))
mark = v.pending[0].annot if v.pending else None
check("it is a highlight", mark is not None and mark.kind == "Highlight")
check("on the word, not on the line",
      mark is not None and mark.rects[0][2] - mark.rects[0][0]
      < (line.box[2] - line.box[0]) / 2.0,
      "%.0f pt wide, the line is %.0f"
      % ((mark.rects[0][2] - mark.rects[0][0]) if mark else -1,
         line.box[2] - line.box[0]))
check("the tab is now modified, so the dot shows and closing asks",
      not view.is_scratch())
check("and the file has not been touched",
      open(pdf, "rb").read() == ORIGINAL)

# ----------------------------------------------------------------------
# 2. what the page draws for a mark that is not in the file yet
# ----------------------------------------------------------------------
w0, h0 = v.layout.page_size(0)
bands, hrefs, titles = v.page_bands(0, w0, h0)
painted = [(b, t) for b, href, t in zip(bands, hrefs, titles)
           if href is None and t and "not saved yet" in t]
check("a pending mark is PAINTED, because mutool has not drawn it",
      len(painted) == 1, "%d" % len(painted))
check("it says it is unsaved", painted and "ctrl+s" in painted[0][1],
      painted[0][1].split("\n")[0] if painted else "")
check("and carries no anchor, so no hand where a press does nothing",
      all(href is not None or t is None or "not saved" not in (t or "")
          or href is None for _b, href, t in zip(bands, hrefs, titles)))
check("the painted band is visible, not transparent",
      V.BAND_PENDING in v.html(0))

def fresh_history(viewer):
    """A section starts on nothing pending and no history (the better
    undo: `pending` is derived from the history, never written)."""
    viewer.history = V.history.History()
    viewer._derive()
    viewer._save_pending()


# ----------------------------------------------------------------------
# 3. the save guard stands aside, and only for this
# ----------------------------------------------------------------------
listener = P.PdfPaneListener()
check("a save is allowed through while a mark is pending",
      listener.on_text_command(view, "save", {}) is None)
kept, dot = v.pending, view.settings().get("pdf_pane_dot")
mirror = view.settings().get("pdf_pane_pending")
v.pending = []
view.settings().set("pdf_pane_dot", {"at": 0, "saved_at": 0, "pending": 0})
view.settings().set("pdf_pane_pending", [])
check("and is refused again when there is nothing to write",
      listener.on_text_command(view, "save", {})
      == ("pdf_pane_refuse_save", {}))
v.pending = kept
view.settings().set("pdf_pane_dot", dot)
view.settings().set("pdf_pane_pending", mirror)

# ----------------------------------------------------------------------
# 4. the write
# ----------------------------------------------------------------------
listener.on_pre_save(view)
check("the save wrote it", not v.pending, "%d left" % len(v.pending))
check("the tab is scratch again -- the dot goes", view.is_scratch())
with open(pdf, "rb") as fh:
    after = fh.read()
check("the original bytes are still at the head of the file",
      after[:len(ORIGINAL)] == ORIGINAL and len(after) > len(ORIGINAL),
      "grew by %d bytes" % (len(after) - len(ORIGINAL)))
found = [a for a in backend.annotations(pdf) if a.kind == "Highlight"]
check("and the document really carries it now", len(found) == 1,
      "%d" % len(found))
check("on the word it was written over",
      found and abs(found[0].rects[0][0] - mark.rects[0][0]) < 1.0,
      "%.1f vs %.1f" % (found[0].rects[0][0] if found else -1,
                        mark.rects[0][0]))
check("the raster was dropped, so the page will show it",
      0 not in v.cache)
check("and poll() will not reload against our own write",
      v.claim == V.file_state(pdf),
      "%r vs %r" % (v.claim, V.file_state(pdf)))
# The save's other half, as Sublime runs it: every pre has its post (R1),
# and the buffer's save is one record until its last post (G', v3.14).
listener.on_post_save(view)
# Its read-back, landed as Sublime's read would land it, right after the
# save: this fake's Revert reads nothing. Landed later, after the writes
# below changed the file, it would be read again and held (15a: a
# read-back ends only over the file its read began on).
V.read_back_done(view)

# ----------------------------------------------------------------------
# 5. a write that fails keeps the marks
# ----------------------------------------------------------------------
class Failing:
    name = "failing"
    supports_annotations = True
    supports_stext = True

    def apply_annotations(self, *a, **k):
        raise RendererError("no")


v.backend = Failing()
v.pending = [V.PendingMark(
    "add", PageAnnotation(0, "Highlight", [(10.0, 10.0, 50.0, 20.0)], ""))]
view.set_scratch(False)
try:
    listener.on_pre_save(view)
except Exception:
    pass
check("a failed write keeps the marks", len(v.pending) == 1,
      "%d left" % len(v.pending))
check("and leaves the tab modified, so the next save tries again",
      not view.is_scratch())
v.backend = backend

# ----------------------------------------------------------------------
# 5b. a write that SUCCEEDS and a repaint that fails
# ----------------------------------------------------------------------
# on_pre_save reports an exception out of flush_pending as "could not write
# the annotations ... they are still unsaved", in a MODAL. Everything after
# the backend write is bookkeeping and repaint, so a fault there used to
# raise that message over a document that had just been written correctly.
# Reported from the editor 2026-08-29: "an error that it could not be saved,
# even though it actually saved".
def _boom(*a, **k):
    raise RuntimeError("the repaint fell over")


repaint = v.apply_phantoms
v.apply_phantoms = _boom
before = len([a for a in backend.annotations(pdf) if a.kind == "Highlight"])
v.pending = [V.PendingMark(
    "add", PageAnnotation(0, "Highlight", [(60.0, 60.0, 90.0, 70.0)], ""))]
view.set_scratch(False)
wrote = None
try:
    wrote = v.flush_pending()
    raised = False
except Exception:
    raised = True
v.apply_phantoms = repaint
check("a repaint that fails does not raise out of the save", not raised)
check("and the save still reports what it wrote", wrote == 1, repr(wrote))
now = len([a for a in backend.annotations(pdf) if a.kind == "Highlight"])
check("because the mark really is in the document",
      now == before + 1, "%d -> %d" % (before, now))
check("so it is not left pending to be written a second time",
      not v.pending, "%d left" % len(v.pending))
v.apply_phantoms()

# ----------------------------------------------------------------------
# 6. a plugin reload does not lose them
# ----------------------------------------------------------------------
# Through add_pending, NOT by calling _save_pending here: the question is
# whether MAKING a mark mirrors it, and a probe that mirrors it itself
# answers a question nobody asked. (It did, until this line was fixed.)
v.pending = []
view.settings().set("pdf_pane_pending", [])
v.add_pending(PageAnnotation(0, "Highlight", [(10.0, 10.0, 50.0, 20.0)], ""))
check("making a mark mirrors it onto the view's settings",
      len(view.settings().get("pdf_pane_pending") or []) == 1,
      str(len(view.settings().get("pdf_pane_pending") or [])))
# What rebuild_views() does: a brand-new Viewer over the same view, and
# prepare_view()'s set_scratch(True) with it.
view.set_scratch(True)
v2 = V.Viewer(view, pdf, backend)
V.VIEWERS[view.id()] = v2            # as attach() registers it (v3.6 fixture)
v2.layout = v.layout
v2._load_pending()
# The new Viewer's marks are verified by a read of the file (the better
# undo 5.1): this fixture has no worker, so the read is handed in.
v2._deliver_annots(backend.annotations(pdf), None)
check("a rebuilt viewer takes them back", len(v2.pending) == 1,
      "%d" % len(v2.pending))
check("and marks the tab modified again", not view.is_scratch())
v2.drop_pending()
check("discarding clears them", not v2.pending)
check("and the settings with them",
      not (view.settings().get("pdf_pane_pending") or []))
check("and the tab goes back to scratch", view.is_scratch())

# ----------------------------------------------------------------------
# 7. undo and redo, which mean the reader's marks here
# ----------------------------------------------------------------------
# The better undo (design rev 4): ONE ordered history; a fresh one here.
v2.history = V.history.History()
v2._derive()
v2._save_pending()
view.set_scratch(True)
NOTHING_TO_UNDO, NOTHING_TO_REDO = (V.history.NOTHING_TO_UNDO,
                                    V.history.NOTHING_TO_REDO)
first = PageAnnotation(0, "Highlight", [(10.0, 10.0, 50.0, 20.0)], "one")
second = PageAnnotation(0, "Highlight", [(60.0, 10.0, 90.0, 20.0)], "two")
v2.add_pending(first)
v2.add_pending(second)
check("two marks are pending", len(v2.pending) == 2)

check("undo takes the last one back",
      v2.undo_mark().startswith("PdfPane: took back the highlight"))
check("leaving the first",
      [m.annot.contents for m in v2.pending] == ["one"],
      str([m.annot.contents for m in v2.pending]))
check("and the tab is still modified, because one is left",
      not view.is_scratch())
v2.undo_mark()
check("undo again empties it", not v2.pending)
check("and the tab goes back to scratch -- the dot goes",
      view.is_scratch())
check("undo at the history's start says so", v2.undo_mark() ==
      NOTHING_TO_UNDO)

v2.redo_mark()
check("redo puts the first back", [m.annot.contents for m in v2.pending]
      == ["one"])
check("and marks the tab modified again", not view.is_scratch())
v2.redo_mark()
check("redo again, in the order they were made",
      [m.annot.contents for m in v2.pending] == ["one", "two"],
      str([m.annot.contents for m in v2.pending]))
check("redo at the end says so", v2.redo_mark() == NOTHING_TO_REDO)

# A new mark ends the redo line, the way it does in every editor.
v2.undo_mark()
v2.add_pending(PageAnnotation(0, "Highlight", [(1.0, 1.0, 2.0, 2.0)], "new"))
check("a new mark ends the redo line", v2.redo_mark() == NOTHING_TO_REDO)

# Discarding everything is one step: ctrl+z brings it all back.
v2.drop_pending()
check("discarding everything is one step", not v2.pending
      and view.is_scratch())
v2.undo_mark()
check("and ctrl+z brings every mark back at once",
      sorted(m.annot.contents for m in v2.pending) == ["new", "one"],
      str([m.annot.contents for m in v2.pending]))

# A save keeps the redo line (native S07-S10): undo, save, redo.
v2.undo_mark()                          # back to the Discard: none pending
v2.redo_mark()                          # and back: both pending again
v2.add_pending(PageAnnotation(
    0, "Highlight", [(108.0, 106.0, 200.0, 128.0)], "saved one"))
v2.undo_mark()
v2.flush_pending()
check("a save keeps the redo line",
      v2.redo_mark().startswith("PdfPane: put back the highlight"))
v2.flush_pending()

# ----------------------------------------------------------------------
# 8. undo reaches a mark that has already been SAVED
# ----------------------------------------------------------------------
# It cannot be dropped -- it is in the document -- so undoing its add
# queues a REMOVAL, which the next save carries out.
line = v2.undo_mark()
check("undo on a saved mark queues its removal",
      [m.op for m in v2.pending] == ["remove"], line)
check("the tab is modified again", not view.is_scratch())
check("and the document still has it until the save",
      len([a for a in backend.annotations(pdf)
           if a.contents == "saved one"]) == 1)

w1, h1 = v2.layout.page_size(0)
bands, hrefs, titles = v2.page_bands(0, w1, h1)
striking = [t for b, href, t in zip(bands, hrefs, titles)
            if href is None and t and "will be REMOVED" in t]
check("the page says it is going", len(striking) == 1,
      "%d" % len(striking))
check("in a different colour from a mark that is arriving",
      V.BAND_REMOVING in v2.html(0) and V.BAND_PENDING not in v2.html(0))

# ctrl+y calls the removal off: the mark goes back to being saved and
# untouched; ctrl+z queues it once more.
v2.redo_mark()
check("redo calls the removal off", not v2.pending,
      "%d pending" % len(v2.pending))
v2.undo_mark()
check("and undo queues it once more",
      len(v2.pending) == 1 and v2.pending[0].op == "remove")

v2.flush_pending()
check("the save removes it from the document",
      not [a for a in backend.annotations(pdf)
           if a.contents == "saved one"])
with open(pdf, "rb") as fh:
    grown = fh.read()
check("and the removal is an append too -- the original is still there",
      grown[:len(ORIGINAL)] == ORIGINAL and len(grown) > len(ORIGINAL),
      "%d bytes" % len(grown))
check("ctrl+y after it would put it back (a relink on the next save)",
      v2.redo_mark().startswith("PdfPane: put back the highlight -- put "
                                "back into"))
v2.undo_mark()

# And the key route. The tab has to be UNDIVERTED first: on_pre_save
# retargets it to a throwaway file so Sublime's write misses the PDF, and
# while that is true the tab does not look like a PdfPane tab to anything
# keyed on the path -- this interception included. on_post_save is what
# puts it back, and a real save always runs both.
listener.on_post_save(view)
check("the tab is itself again after the save",
      view.file_name() == pdf, view.file_name())

# ctrl+z is intercepted whatever the stacks hold, because Sublime's own
# undo would take the tab's buffer back to whatever it was before --
# and the phantoms hang off its lines.
check("undo is intercepted in a PdfPane tab",
      listener.on_text_command(view, "undo", {})
      == ("pdf_pane_undo_mark", {}))
check("and redo",
      listener.on_text_command(view, "redo", {})
      == ("pdf_pane_redo_mark", {}))
check("but not in an ordinary file",
      listener.on_text_command(FakeView("/tmp/notes.txt"), "undo", {})
      is None)

# ----------------------------------------------------------------------
# 9. notes: written, edited, and cleared
# ----------------------------------------------------------------------
fresh_history(v2)
view.set_scratch(True)

# A note on bare page: a new sticky note, pending like anything else.
def notes():
    """The sticky notes on page 1 -- NOT every annotation on it. The
    highlight from section 4 is still there, and comparing whole-page lists
    made three checks fail about something they were not testing."""
    return [a for a in backend.annotations(pdf)
            if a.page == 0 and a.kind == "Text"]


v2.note_at(0, 300.0, 400.0, "a note on the page")
check("a new note is pending", len(v2.pending) == 1
      and v2.pending[0].annot.kind == "Text",
      v2.pending[0].annot.kind if v2.pending else "none")
check("it is a box, not a region",
      abs((v2.pending[0].annot.rects[0][2] - v2.pending[0].annot.rects[0][0])
          - V.NOTE_BOX_PT) < 0.01)
check("and the file is untouched so far", not notes(),
      "%d note(s)" % len(notes()))

# Editing one that is still pending changes it where it sits -- there is
# nothing in the document to change.
v2.note_annotation(v2.pending[0].annot, "changed before saving")
check("editing a pending note does not queue a second action",
      len(v2.pending) == 1, "%d" % len(v2.pending))
check("it just says something else",
      v2.pending[0].annot.contents == "changed before saving",
      v2.pending[0].annot.contents)
v2.flush_pending()
saved = notes()
check("and the save writes what it says now",
      len(saved) == 1 and saved[0].contents == "changed before saving",
      str([a.contents for a in saved]))

# Editing one that IS in the document is an update, in place.
v2.note_annotation(saved[0], "edited after saving")
check("editing a saved note queues a note action",
      len(v2.pending) == 1 and v2.pending[0].op == "note",
      v2.pending[0].op if v2.pending else "none")
check("the tab is modified", not view.is_scratch())
check("and the document still says the old thing",
      [a.contents for a in notes()] == ["changed before saving"],
      str([a.contents for a in notes()]))
v2.flush_pending()
check("the save changes it in place",
      [a.contents for a in notes()] == ["edited after saving"],
      str([a.contents for a in notes()]))
check("one note still, not two -- an edit is not a remove and an add",
      len(notes()) == 1, "%d" % len(notes()))

# Editing twice before a save amends the queued edit rather than stacking.
now = notes()[0]
v2.note_annotation(now, "first go")
v2.note_annotation(now, "second go")
check("two edits before a save are one action", len(v2.pending) == 1,
      "%d" % len(v2.pending))
check("carrying the later text", v2.pending[0].text == "second go",
      v2.pending[0].text)
v2.flush_pending()
check("which is what lands",
      [a.contents for a in notes()] == ["second go"],
      str([a.contents for a in notes()]))

# The same note, edited again across a save, WITHOUT re-reading the file.
# That is what a reader does -- the menu's annot_at answers from
# annots_by_page -- and it only works if the flush moves the model with the
# file: an edit's base is the record's contents (M5), so a model still
# saying the old thing would be read as another program's edit. The flush
# books what it wrote into annots_by_page, from its own fresh read (M4).
same = notes()[0]
v2.note_annotation(same, "round one")
v2.flush_pending()
same = [a for a in v2.annots_by_page.get(same.page, ())
        if a.obj == same.obj][0]
v2.note_annotation(same, "round two")
v2.flush_pending()
check("the same note can be edited again without re-reading it",
      [a.contents for a in notes()] == ["round two"],
      str([a.contents for a in notes()]))

# And clearing a note is an edit to nothing, not a removal.
final = notes()[0]
v2.note_annotation(final, "")
v2.flush_pending()
left = notes()
check("clearing a note leaves the annotation", len(left) == 1,
      "%d" % len(left))
check("with nothing to say", left and not left[0].contents,
      repr(left[0].contents) if left else "")

# ----------------------------------------------------------------------
# 10. the three things the editor found
# ----------------------------------------------------------------------
fresh_history(v2)
view.set_scratch(True)
# The completed save's read-back landed right after it (section 4): left
# in flight, every mark below would be held (X: _highlight_done asks).
v2.annots_state = "absent"
v2.start_annots()
for _ in range(80):
    with v2.text_cond:
        v2._text_wake = True
        v2.text_cond.notify()
    time.sleep(0.01)
    sublime.drain()

# (1) a word already highlighted is not highlighted again.
existing = [a for a in v2.annots_by_page.get(0, ()) if a.kind == "Highlight"]
check("the page has a saved highlight to test against", bool(existing),
      "%d" % len(existing))
rect = existing[0].rects[0]
check("it is already highlighted", v2._already_highlighted(0, rect))
check("and a word beside it is not",
      not v2._already_highlighted(0, (rect[2] + 50.0, rect[1],
                                      rect[2] + 90.0, rect[3])))
# And the GESTURE refuses, not just the predicate: the first version of
# this check asked _already_highlighted directly, which passes with the
# refusal removed. _highlight_done is what a press ends in.
fresh_history(v2)
word = ("Dvipdfm", (400.0, 500.0, 460.0, 512.0))
v2._highlight_done(0, word, None)
check("the gesture makes a mark", len(v2.pending) == 1,
      "%d" % len(v2.pending))
v2._highlight_done(0, word, None)
check("and the same word again makes no second one", len(v2.pending) == 1,
      "%d" % len(v2.pending))
check("saying so rather than doing nothing",
      "already highlighted" in (view._status.get("pdfpane_sync") or ""),
      view._status.get("pdfpane_sync"))
check("a mark queued but not saved counts too",
      v2._already_highlighted(0, (410.0, 502.0, 450.0, 510.0)))
# But one queued for REMOVAL does not: the reader asked for it to go, and
# putting it back has to be possible.
fresh_history(v2)
v2.remove_annotation(existing[0])
check("one queued for removal does not count",
      not v2._already_highlighted(0, rect))
fresh_history(v2)

# (2) an edit shows everywhere at once, not only after a save.
note = None
for annots in v2.annots_by_page.values():
    for a in annots:
        if a.contents.strip():
            note = a
            break
if note is None:
    fresh_history(v2)
    v2.add_pending(PageAnnotation(0, "Text", [(300.0, 300.0, 318.0, 318.0)],
                                  "before", V.HIGHLIGHT_COLOUR))
    v2.flush_pending()
    note = [a for a in v2.annots_by_page.get(0, ())
            if a.contents == "before"][0]
was = note.contents
v2.note_annotation(note, "the edited text")
check("text_of answers with the unsaved edit",
      v2.text_of(note) == "the edited text", v2.text_of(note))
check("and the annotation itself still says the old thing until a save",
      note.contents == was, note.contents)
check("the tooltip shows the edit",
      "the edited text" in V._annot_label(note, v2.text_of(note)))
v2._show_annot(note)
panel = window.panels.get(V.ANNOT_PANEL)
check("the panel shows the edit",
      panel is not None and "the edited text" in panel.text,
      (panel.text[-40:] if panel is not None else "no panel"))
check("and an annotation whose only text is an unsaved edit is still shown",
      bool(v2.text_of(note).strip()))
fresh_history(v2)

# ----------------------------------------------------------------------
# 11. a mark that is not saved yet is still a mark
# ----------------------------------------------------------------------
# Reported from the editor: the menu offered "Add a note here" over a note
# the reader had just made, and no way to remove it -- because annot_at
# searched only what was in the FILE.
fresh_history(v2)
view.set_scratch(True)
v2.note_at(0, 500.0, 300.0, "brand new")
fresh = v2.pending[0].annot
check("a pending note is found under its own point",
      v2.annot_at(0, 505.0, 305.0) is fresh)
check("and is known to be pending", v2.is_pending(fresh))
check("its text comes back for the prompt to prefill",
      v2.text_of(fresh) == "brand new", v2.text_of(fresh))

# Removing one that was never saved is dropping the action, not queueing a
# write: there is nothing in the document to take out.
check("removing it drops the action", v2.remove_annotation(fresh) == "dropped")
check("so nothing is pending", not v2.pending, "%d" % len(v2.pending))
# Add then Remove: two steps past the save point, nothing to write -- the
# dot stays (the better undo, D2; a save would clear it).
check("the tab keeps its dot, nothing to write", not view.is_scratch()
      and not v2.pending)
# The Remove was a step (the better undo, C7): ctrl+z brings it back.
check("and it can be brought back",
      v2.undo_mark().startswith("PdfPane: the note is back")
      and len(v2.pending) == 1)
fresh_history(v2)

# A saved one is the other case: queued, struck through, undoable.
saved_marks = [a for a in v2.annots_by_page.get(0, ())
               if a.kind == "Highlight"]
if saved_marks:
    check("removing a saved one queues it",
          v2.remove_annotation(saved_marks[0]) == "queued")
    check("asking twice does not queue it twice",
          v2.remove_annotation(saved_marks[0]) == "already"
          and len(v2.pending) == 1, "%d pending" % len(v2.pending))
    check("and it is no longer found under its own point -- it is going",
          v2.annot_at(0, (saved_marks[0].rects[0][0]
                          + saved_marks[0].rects[0][2]) / 2.0,
                      (saved_marks[0].rects[0][1]
                       + saved_marks[0].rects[0][3]) / 2.0) is None)
    fresh_history(v2)

# ----------------------------------------------------------------------
# 12. an edit that changes nothing is nothing
# ----------------------------------------------------------------------
# Reported from the editor: opening the prompt on a note and pressing enter
# marked it edited. The tab went modified and the mark showed as changed,
# for a change nobody made.
fresh_history(v2)
view.set_scratch(True)
v2.note_at(0, 520.0, 320.0, "as written")
fresh2 = v2.pending[0].annot
v2.flush_pending()
saved_note = [a for a in v2.annots_by_page.get(0, ())
              if a.contents == "as written"]
if not saved_note:
    v2.annots_state = "absent"
    v2.start_annots()
    for _ in range(80):
        with v2.text_cond:
            v2._text_wake = True
            v2.text_cond.notify()
        time.sleep(0.01)
        sublime.drain()
    saved_note = [a for a in v2.annots_by_page.get(0, ())
                  if a.contents == "as written"]
check("there is a saved note to re-open", bool(saved_note),
      "%d" % len(saved_note))
target = saved_note[0]
view.set_scratch(True)
check("re-typing the same text is not an edit",
      v2.note_annotation(target, "as written") == "unchanged")
check("so nothing is queued", not v2.pending, "%d" % len(v2.pending))
check("and the tab stays clean", view.is_scratch())

# A real change queues one; typing it back cancels that rather than
# queueing a second edit that undoes the first.
check("a real change queues an edit",
      v2.note_annotation(target, "something else") == "queued")
check("the tab is modified", not view.is_scratch())
check("typing the old text back cancels it",
      v2.note_annotation(target, "as written") == "reverted")
check("leaving nothing to write", not v2.pending, "%d" % len(v2.pending))
# Two steps past the save point, nothing to write: the dot stays, as
# native's does for an edit typed back (the better undo, D2).
check("and the tab keeps its dot", not view.is_scratch())

# And editing a mark that is still pending is amended in place, not queued
# a second time.
fresh_history(v2)
v2.add_pending(PageAnnotation(0, "Text", [(1.0, 1.0, 19.0, 19.0)], "draft"))
check("editing a pending mark says so",
      v2.note_annotation(v2.pending[0].annot, "draft two") == "edited")
check("and the same text again is nothing",
      v2.note_annotation(v2.pending[0].annot, "draft two") == "unchanged")
fresh_history(v2)

shutil.rmtree(tmp, ignore_errors=True)
# ----------------------------------------------------------------------
# Save As: an annotated COPY, and the original left alone
# ----------------------------------------------------------------------
# Reachable at all because of one measurement: Sublime renames the view
# BEFORE on_pre_save, so file_name() differing from pdf_pane_path is the
# signal. What it must not do is touch the document the reader was on.
# Its own directory: the one above is removed partway through this probe.
as_tmp = own_tmp()
copy_src = os.path.join(as_tmp, "as-copy-src.pdf")
shutil.copy(os.path.join(FIX, "inherited-box.pdf"), copy_src)
before_bytes = open(copy_src, "rb").read()

cv = FakeView(copy_src)
cv.window_ = FakeWindow()
cv.settings().set("pdf_pane", True)
cv.settings().set("pdf_pane_path", copy_src)
cw = V.Viewer(cv, copy_src, backend)
V.VIEWERS[cv.id()] = cw
cw.layout = Layout(backend.geometry(copy_src), chrome=24.0)
cw.layout.set_width(WIDTH)
cw.width = WIDTH
# The page lines, as a loaded tab's buffer holds them: a Save As of a
# buffer that is anything else is refused (C1, step 8b).
cw.write_buffer()
cw.add_pending(PageAnnotation(0, "Highlight", [(60.0, 60.0, 140.0, 74.0)],
                              "", V.HIGHLIGHT_COLOUR))
check("a mark is pending on the original", len(cw.pending) == 1)

# Sublime has already asked for the path and renamed the view by now.
target = os.path.join(as_tmp, "a copy with marks.pdf")
cv._name = target
listener = P.PdfPaneListener()
check("and that rename is what says this is a Save As",
      listener._is_save_as(cv, copy_src))
listener.on_pre_save(cv)

# NOTHING is written yet, and that is the fix. on_pre_save used to write
# the copy here and retarget the view off the destination so Sublime's own
# write would miss it -- which made Sublime abandon the save with "Unable
# to save <target>" and an EMPTY error string, over a copy that was on the
# disk and correct. Measured in the editor 2026-08-29. So the tab must be
# left pointing exactly where Sublime put it.
check("the tab is NOT moved off the destination mid-save",
      cv.file_name() == target, cv.file_name())
check("and nothing is written until Sublime has finished",
      not os.path.exists(target))
check("so the marks are still pending", len(cw.pending) == 1)

# Sublime writes the tab's buffer to the chosen path and reports success.
# That is the window this design accepts: the reader's NEW file holds the
# buffer -- one empty line per page -- for the length of one write.
with open(target, "wb") as fh:
    fh.write(b"\n" * (cw.n_pages() - 1))
listener.on_post_save(cv)

check("the copy exists at the path the reader named",
      os.path.isfile(target))
check("THE ORIGINAL IS UNTOUCHED, which is the whole point",
      open(copy_src, "rb").read() == before_bytes)
check("the copy is longer -- the mark was appended to it",
      os.path.getsize(target) > len(before_bytes),
      "%d vs %d" % (os.path.getsize(target), len(before_bytes)))
check("and it opens as a PDF with the mark in it",
      any(a.kind == "Highlight" for a in backend.annotations(target)))
check("the original still has none",
      not [a for a in backend.annotations(copy_src) if a.kind == "Highlight"])

# The tab moves onto the copy: everything keyed by path has to follow.
check("the viewer now reads the copy", cw.path == target, cw.path)
check("and so does the setting the restore sweep finds tabs by",
      cv.settings().get("pdf_pane_path") == target)
# The tab's caption is set explicitly at open and does not follow a
# retarget, so it kept the original's name after the copy -- and Sublime
# offers that name in the NEXT Save As dialog, proposing the very file the
# reader had just chosen not to write to.
check("and the tab is captioned with the copy, not the original",
      cv.name == os.path.basename(target), repr(cv.name))
check("nothing is left pending", not cw.pending)
check("and the tab carries the copy's name afterwards",
      cv.file_name() == target, cv.file_name())
# Named separately because this is what OTHER packages read, and what one
# of them crashed on: SublimeLinter's on_post_save_async does
# `open(view.file_name())` and got None.
check("and file_name() is not None -- other packages read it on save",
      cv.file_name() is not None, repr(cv.file_name()))

# The buffer Sublime put there is gone: the copy went over it.
check("the copy overwrote what Sublime wrote, so it is a PDF",
      open(target, "rb").read(4) == b"%PDF",
      repr(open(target, "rb").read(4)))

# A Save As of ours in flight must not register a second one -- that would
# write two copies for one gesture. A second on_pre_save of the buffer
# while its save is open only protects (G', v3.14): no second copy, and the
# one save's post finishes it.
again = os.path.join(as_tmp, "saved as twice.pdf")
# The first Save As's read-back of the copy, landed as Sublime's read would
# land it: this fake's Revert reads nothing, and a Save As during a
# read-back is refused (C1, step 8b).
V.read_back_done(cv)
cw.add_pending(PageAnnotation(0, "Highlight", [(60.0, 60.0, 140.0, 74.0)],
                              "", V.HIGHLIGHT_COLOUR))
cv._name = again
copies = []
real_copy = cw.write_copy
# write_copy's own keywords (the gate, the name) passed through.
cw.write_copy = lambda into, sizes=None, **kw: (copies.append(into)
                                                or real_copy(into, sizes, **kw))
try:
    listener.on_pre_save(cv)
    listener.on_pre_save(cv)            # a second pre, the save still open
finally:
    cw.write_copy = real_copy
check("a Save As already in flight is not a new one: one copy",
      len(copies) == 1, repr(copies))
with open(again, "wb") as fh:
    fh.write(b"\n" * (cw.n_pages() - 1))   # Sublime's write
listener.on_post_save(cv)
check("and its first post leaves it open: nothing over Sublime's write yet",
      open(again, "rb").read(4) != b"%PDF")
listener.on_post_save(cv)
check("its last post puts the one copy there, the marks in it",
      open(again, "rb").read(4) == b"%PDF" and not cw.pending
      and cv.file_name() == again, cv.file_name())

# A divert in flight means the name on the tab is OURS: a second
# on_pre_save during a save must not read the throwaway as a Save As target
# and move the tab onto it -- which is what broke three checks above the
# first time this was written. It only protects (G').
dv = FakeView(copy_src)
dv.settings().set("pdf_pane", True)
dv.settings().set("pdf_pane_path", copy_src)
listener.on_pre_save(dv)
throwaway = dv.file_name()
listener.on_pre_save(dv)
check("a tab wearing our own throwaway is not a Save As",
      dv.file_name() == throwaway and throwaway != copy_src,
      dv.file_name())
listener.on_post_save(dv)
listener.on_post_save(dv)
check("and is the document again once the save is done",
      dv.file_name() == copy_src, dv.file_name())

# ----------------------------------------------------------------------
# Print's half of the save: the marks written into a COPY
# ----------------------------------------------------------------------
# A print writes the tab's unsaved marks into its own copy of the file,
# through write_pending -- the save's write, split out of flush_pending,
# which keeps the bookkeeping. None of that bookkeeping may follow a
# print: the tab's file, its buffer, its pending list and the text of every
# annotation it holds stay as they were. Otherwise the next ctrl+s matches
# a note on text that is no longer in the file, and the edit is dropped.
import types
import PdfPane.core.printing as PR

pt_tmp = own_tmp()
pt_pdf = os.path.join(pt_tmp, "print then save.pdf")
shutil.copy(os.path.join(FIX, "print", "annot-flags.pdf"), pt_pdf)
pv = FakeView(pt_pdf)
pv.window_ = FakeWindow()
pv.settings().set("pdf_pane", True)
pv.settings().set("pdf_pane_path", pt_pdf)
pw = V.Viewer(pv, pt_pdf, backend)
V.VIEWERS[pv.id()] = pw
pw.layout = Layout(backend.geometry(pt_pdf), chrome=24.0)
pw.layout.set_width(WIDTH)
pw.width = WIDTH
# Red, the one square drawn on screen and printed: blue (NoView|Print) is
# not a mark (hidden-marks design section 5), so the tab never reads it.
squares = sorted(backend.annotations(pt_pdf), key=lambda a: a.rects[0][0])
pw.note_annotation(squares[0], "a note edited before printing")
pw.add_pending(PageAnnotation(0, "Highlight", [(20.0, 20.0, 280.0, 40.0)],
                              "", V.HIGHLIGHT_COLOUR))


def tab_state():
    with open(pt_pdf, "rb") as fh:
        held = fh.read()
    return (held, pv.text, list(pw.pending),
            [(m.op, m.annot, m.text) for m in pw.pending],
            [a.contents for a in squares + [m.annot for m in pw.pending]])


before = tab_state()
print_copy = os.path.join(pt_tmp, "the print's copy.pdf")
shutil.copy(pt_pdf, print_copy)
V.write_pending(backend, print_copy, None, pw.pending, "R. Marginal", "keep")
after = tab_state()
check("the split write into a copy leaves the tab's file alone",
      after[0] == before[0])
check("and its buffer", after[1] == before[1])
check("and its pending list, mark for mark",
      after[2] == before[2] and after[3] == before[3])
check("and every annotation's text", after[4] == before[4],
      repr(after[4]))
check("while the copy really has the edit",
      any(a.contents.startswith("a note edited before printing")
          for a in backend.annotations(print_copy)))


class _Opened:
    def open_new_tab(self, url):
        return True


PR.print_folder = lambda: pt_tmp
PR.webbrowser = types.SimpleNamespace(get=lambda using=None: _Opened())
PR.start_print(pv, pv.window_, pv)
job = PR._job
check("a print of the tab runs to the end",
      wait(lambda: job.final is not None and not job.thread.is_alive(),
           rounds=1500) and job.final == "done", repr(job.final))
check("and leaves the tab as it was", tab_state()[1:] == before[1:]
      and tab_state()[0] == before[0])
listener = P.PdfPaneListener()
listener.on_pre_save(pv)
listener.on_post_save(pv)           # the save's other half, as Sublime runs it
check("a pending note edit, a print, then ctrl+s: the edit lands in the file",
      any(a.contents == "a note edited before printing"
          for a in backend.annotations(pt_pdf)),
      repr([a.contents for a in backend.annotations(pt_pdf)]))
check("and the highlight with it",
      any(a.kind == "Highlight" for a in backend.annotations(pt_pdf)))
PR.plugin_unloaded()
shutil.rmtree(pt_tmp, ignore_errors=True)

# ----------------------------------------------------------------------
# A hybrid-reference file: a later save must not hide an earlier one
# ----------------------------------------------------------------------
# slides.pdf is Word's, with /XRefStm in its trailer. Until 2026-10-20 a
# save that only edited a note took every note saved before it off the
# page (renderer.py, saveIncremental). Here through the tab's own saves,
# and a Save As whose copy carries an edit.
hy_tmp = own_tmp()
hy_pdf = os.path.join(hy_tmp, "hybrid.pdf")
shutil.copy(os.path.join(FIX, "slides.pdf"), hy_pdf)
hv = FakeView(hy_pdf)
hv.window_ = FakeWindow()
hv.settings().set("pdf_pane", True)
hv.settings().set("pdf_pane_path", hy_pdf)
hw = V.Viewer(hv, hy_pdf, backend)
V.VIEWERS[hv.id()] = hw
hw.layout = Layout(backend.geometry(hy_pdf), chrome=24.0)
hw.layout.set_width(WIDTH)
hw.width = WIDTH


def hybrid_notes(path):
    return sorted(a.contents for a in backend.annotations(path)
                  if a.page == 0 and a.kind == "Text")


def hybrid_note(path, text):
    return [a for a in backend.annotations(path)
            if a.page == 0 and a.contents == text][0]


hw.note_at(0, 100.0, 100.0, "first")
hw.note_at(0, 100.0, 200.0, "second")
hw.flush_pending()
check("hybrid: two notes saved", hybrid_notes(hy_pdf) == ["first", "second"],
      str(hybrid_notes(hy_pdf)))
hw.note_annotation(hybrid_note(hy_pdf, "second"), "second, edited")
hw.flush_pending()
check("hybrid: a save that only edits keeps both notes",
      hybrid_notes(hy_pdf) == ["first", "second, edited"],
      str(hybrid_notes(hy_pdf)))
hw.remove_annotation(hybrid_note(hy_pdf, "first"))
hw.note_annotation(hybrid_note(hy_pdf, "second, edited"), "second, again")
hw.flush_pending()
check("hybrid: a removal and an edit in one save",
      hybrid_notes(hy_pdf) == ["second, again"], str(hybrid_notes(hy_pdf)))
hy_copy = os.path.join(hy_tmp, "hybrid copy.pdf")
hw.note_annotation(hybrid_note(hy_pdf, "second, again"), "in the copy")
hw.flush_pending(into=hy_copy)
check("hybrid: a Save As copy carrying only an edit keeps the note",
      hybrid_notes(hy_copy) == ["in the copy"], str(hybrid_notes(hy_copy)))
check("hybrid: and the original keeps its own",
      hybrid_notes(hy_pdf) == ["second, again"], str(hybrid_notes(hy_pdf)))
shutil.rmtree(hy_tmp, ignore_errors=True)

print()
if FAILURES:
    print("FAILED: " + ", ".join(FAILURES))
    sys.exit(1)
print("write_probe: all checks passed")

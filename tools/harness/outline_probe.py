"""Outlines of damaged PDFs in the viewer and the panel (~/.claude-scratch/
pdfpane/outline-trust/design.md, 'Round 3 -- build spec', B-3/B-4): rows
ot4 (the page-1 hole's panel row), ot7 (every panel sentence true), ot8
(_install_outline's equality), ot10 (a cycle is not read again) and ot11
(the index sorted once per installed outline). And outline-foreign's F7,
F8/G16 and G15 (~/.claude-scratch/pdfpane/outline-foreign/design.md rev
3.1): a foreign entry has no row, the bar names nothing in its span, and
the title memo's key follows the spans' pages, never their ends. The reader's rows are
tests/test_renderer.py's TestOutlineTrust.

Against the real viewer.py and the real MuPDF backend, behind `Counted` (a
class WITH geometry_outline, its outline() reads counted), on the generated
cases of tests/fixtures/outline_cases.py written to a folder whose name has
a space. Each label begins with its row.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 outline_probe.py
"""
import collections
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
from buffer_view import BufferView, RealPhantom, LAID
import PdfPane.core.viewer as V
import PdfPane.core.pdfpane as P
import PdfPane.core.renderer as R

sublime.Phantom = RealPhantom
FIX = os.path.join(os.path.realpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "PdfPane")), "tests",
    "fixtures")
sys.path.insert(0, FIX)
import outline_cases                    # noqa: E402

ROOT = tempfile.mkdtemp(prefix="outline probe ")
CASES = outline_cases.write_all(ROOT)
FAIL = []
V.REBUILD_LINE_S = 600.0


def check(label, ok, detail=""):
    print("%-72s %s %s" % (label, "PASS" if ok else "FAIL", detail))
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



class Counted:
    """The real MuPDF backend, geometry_outline on its class (the primary
    path), its worker's outline() reads counted."""

    def __init__(self, real):
        self.real = real
        self.calls = collections.Counter()

    def geometry_outline(self, *a, **k):
        self.calls["geometry_outline"] += 1
        return self.real.geometry_outline(*a, **k)

    def outline(self, *a, **k):
        self.calls["outline"] += 1
        return self.real.outline(*a, **k)

    def __getattr__(self, name):
        return getattr(self.real, name)


REAL = R.detect_backend("mupdf")


def settle(until, timeout=30.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        sublime.drain()
        if until():
            return True
        time.sleep(0.01)
    sublime.drain()
    return until()


def pump(seconds=0.3):
    deadline = time.time() + seconds
    while time.time() < deadline:
        sublime.drain()
        time.sleep(0.01)


class Tab(BufferView):
    def __init__(self, path=None, buffer=None):
        BufferView.__init__(self, buffer)
        self.path = path
        self.scratch = True

    def file_name(self): return self.path
    def retarget(self, name): self.path = name
    def set_name(self, name): pass
    def name(self): return os.path.basename(self.path or "")
    def set_scratch(self, flag): self.scratch = flag
    def is_scratch(self): return self.scratch
    def is_dirty(self): return False
    def assign_syntax(self, syntax): pass


def open_tab(path):
    backend = Counted(REAL)
    view = Tab(path)
    view.extent = LAID
    view.settings().set("pdf_pane", True)
    view.settings().set("pdf_pane_path", path)
    view.settings().set("pdf_pane_view", True)
    v = V.Viewer(view, path, backend)
    V.VIEWERS[view.id()] = v
    v.start()
    if not settle(lambda: v.layout is not None):
        raise RuntimeError("load: %s" % path)
    settle(lambda: v.outline_state not in ("absent", "reading"), 10)
    pump(0.3)
    return view, v, backend


panels, said = [], []
real_panel, real_said = P.sublime.show_quick_panel, P.sublime.status_message
P.sublime.show_quick_panel = lambda window, items, *a, **k: panels.append(
    (sublime.checked_quick_panel(items, *a, **k), a))
P.sublime.status_message = lambda text: said.append(text)


def command(view):
    """The outline command once: (what it said, the panel it showed)."""
    del said[:], panels[:]
    P.PdfPaneOutlineCommand(view).run(None)
    sublime.drain()
    return list(said), (panels[-1] if panels else None)


def label(item):
    return getattr(item, "trigger", item[0] if isinstance(item, list)
                   else item).strip(" ")


def annotation(item):
    """The row's annotation, "p. N" -- the fallback two-string row (a build
    without QuickPanelItem; the harness has one since v32-F1) writes
    "page N"."""
    said = getattr(item, "annotation", item[1] if isinstance(item, list)
                   else None)
    return said.replace("page ", "p. ", 1) if said else said


try:
    # ------------------------------------------------------------- ot4
    # r3_titlepage_last: a real page-1 bookmark placed last (was q05, whose
    # MID is now skipped: outline-foreign). Revert: rule 5 dropped -- the
    # rows stay, the bar names "Title page" on pp.1-2 and "Ch3" on pp.30-40.
    view, v, backend = open_tab(CASES["r3_titlepage_last"])
    told, shown = command(view)
    rows = [(label(i), annotation(i)) for i in shown[0]] if shown else []
    check("ot4 a page-1 hole keeps its panel row, \"p. 1\"",
          rows == [("Ch1", "p. 3"), ("Ch2", "p. 15"), ("Ch3", "p. 30"),
                   ("Title page", "p. 1")], repr((told, rows)))
    if shown:
        v.tab_place.goto(20, remember=False)
        sublime.drain()
        shown[1][0](3)
        sublime.drain()
    check("ot4 ... and picking it goes to page 1",
          v.tab_place.current_page() == 0, repr(v.tab_place.current_page()))
    named = [(bar_names(v, p) or (0, None))[1] for p in range(40)]
    check("ot4 ... while pp.1-2 and pp.30-40 name nothing",
          named == [None] * 2 + ["Ch1"] * 12 + ["Ch2"] * 15 + [None] * 11,
          repr(named))

    # --------------------------------------------------------- F8, G16
    # outline-foreign: M2's "Item two" (a /Page not in /Kids) has no row; the
    # bar names "Item one" on p.1, nothing on p.2 (its span), "Item three"
    # on p.3 (his D3, "Name nothing there"). Reverts: outlineForeign answers
    # namedForeign only ("Item two" listed at "p. 1", named on pp.1-2); the
    # walk prints the foreign entry as x (p.2 "Item one").
    view, v, backend = open_tab(CASES["M2_dest_not_in_tree"])
    told, shown = command(view)
    rows = [(label(i), annotation(i)) for i in shown[0]] if shown else []
    check("F8 a foreign entry has no row",
          rows == [("Item one", "p. 1"), ("Item three", "p. 3")],
          repr((told, rows)))
    named = [(bar_names(v, p) or (0, None))[1] for p in range(3)]
    check("F8 ... and the bar names nothing in its span (p.2)",
          named == ["Item one", None, "Item three"], repr(named))

    # ------------------------------------------------------------- ot7
    # A cut with a prefix: the prefix's rows, then the row that says so;
    # picking it after a preview puts the reader back, nothing pushed.
    view, v, backend = open_tab(CASES["O_nested_break"])
    told, shown = command(view)
    rows = [(label(i), annotation(i)) for i in shown[0]] if shown else []
    check("ot7 a cut: the prefix's rows, then \"nothing more ... from p. 2\"",
          rows == [("Ch1", "p. 1"), ("1.1", "p. 2"),
                   ("… nothing more of the outline can be shown",
                    "from p. 2")], repr((told, rows)))
    raised = None
    if shown:
        opened = v.view.viewport_position()[1]
        back = len(v.tab_place.back)
        shown[1][3](1)                  # a preview moves the view
        sublime.drain()
        moved = v.view.viewport_position()[1]
        try:
            shown[1][0](len(shown[0]) - 1)
        except Exception as e:
            raised = e
        sublime.drain()
        check("ot7 ... picking that row: the preview undone, nothing else",
              raised is None and moved != opened
              and v.view.viewport_position()[1] == opened
              and len(v.tab_place.back) == back,
              repr((raised, opened, moved, v.view.viewport_position()[1])))
    for case, sentence in (
            ("F_next_cycle", "PdfPane: the outline of F_next_cycle.pdf loops "
             "back on itself and cannot be shown"),
            ("I3_first_free", "PdfPane: the outline of I3_first_free.pdf could "
             "not be read -- it breaks off at its first entry"),
            ("K1_nametree_lost", "PdfPane: none of the outline's entries "
             "points to a page in this PDF"),
            # F7 (outline-foreign): every entry to a foreign page object.
            # Revert: outlineForeign answers namedForeign only (three rows
            # "p. 1").
            ("f5_all_foreign", "PdfPane: none of the outline's entries "
             "points to a page in this PDF"),
            # The review's F1: what follows the break was never read.
            ("xcut_web_then_break", "PdfPane: the outline of "
             "xcut_web_then_break.pdf could not be read -- it breaks off "
             "before any entry that points to a page")):
        view, v, backend = open_tab(CASES[case])
        told, shown = command(view)
        check("ot7 %s: \"%s\"" % (case, sentence[9:40] + "..."),
              told == [sentence] and shown is None, repr((told, shown)))
    plain = os.path.join(ROOT, "no outline.pdf")
    shutil.copy(os.path.join(FIX, "scanned.pdf"), plain)
    view, v, backend = open_tab(plain)
    told, shown = command(view)
    check("ot7 no O line at all: \"this PDF has no outline\"",
          told == ["PdfPane: this PDF has no outline"], repr(told))

    # Through the wait: an outline that turns "failed" there is said as
    # what it is; a timeout alone keeps "not ready yet"; one that lands
    # while waiting is shown through _show, its sentence included.
    view, v, backend = open_tab(CASES["A_clean"])
    for turn, want in (
            ("failed", "PdfPane: the outline of A_clean.pdf could not be "
             "read"),
            (None, "PdfPane: the outline is not ready yet -- try again"),
            ("loops", "PdfPane: the outline of A_clean.pdf loops back on "
             "itself and cannot be shown")):
        v.outline_state = "reading"
        del said[:], panels[:]
        P.PdfPaneOutlineCommand(view).run(None)
        if turn == "failed":
            v.outline_state = "failed"
        elif turn == "loops":
            v._install_outline([], R.OutlineGaps(1, (), "loops", True, True,
                                                 ()))
        for _ in range(400):
            if len(said) > 1 or not sublime.drain_delayed(1):
                break
            sublime.drain()
        check("ot7 the wait, %s: \"%s\"" % (turn or "a timeout",
                                             want[9:45] + "..."),
              said == ["PdfPane: reading the outline...", want],
              repr(said))
    v.outline_state = "ready"

    # ------------------------------------------------------------- ot8
    view, v, backend = open_tab(CASES["A_clean"])
    entries, gaps = REAL.outline(CASES["A_clean"])
    held = (v.outline, v.outline_gaps)
    changed = v._install_outline(list(entries), R.OutlineGaps(*gaps))
    same = (v.outline, v.outline_gaps) == held and v.outline is held[0] \
        and v.outline_gaps is held[1]
    check("ot8 equal entries and gaps: the same objects, nothing new",
          not changed and same, repr(changed))
    cut = gaps._replace(cut_from=3, why="breaks")
    changed = v._install_outline(list(entries), cut)
    check("ot8 ... the same entries with other gaps: installed",
          changed and v.outline_gaps is cut and bar_names(v, 2) is None,
          repr((changed, v.outline_gaps)))

    # ------------------------------------------------------------ G15
    # The title memo's key follows the nameless spans' pages (outline-foreign
    # rev 3.1, attack M6) and never their end y (T9). Revert: _titles_key
    # without the spans (the keys with and without a span agree).
    view, v, backend = open_tab(CASES["f10_deleted_inside"])
    entries, gaps = REAL.outline(CASES["f10_deleted_inside"])
    v._install_outline(list(entries), gaps)
    spanned = v._titles_key()
    v._install_outline(list(entries), gaps._replace(spans=(), span_ends=()))
    plain = v._titles_key()
    v._install_outline(list(entries), gaps._replace(span_ends=(7.0,)))
    moved = v._titles_key()
    check("G15 the title key: a span changes it, its end y does not",
          spanned != plain and moved == spanned, repr((spanned, plain, moved)))

    # ------------------------------------------------------------ ot10
    view, v, backend = open_tab(CASES["G_first_cycle"])
    pump(0.5)
    check("ot10 a cycle: \"ready\", \"loops\", the worker never asked",
          v.outline_state == "ready" and v.outline_gaps.why == "loops"
          and backend.calls["outline"] == 0, repr((v.outline_state,
                                                   dict(backend.calls))))

    # ------------------------------------------------------------ ot11
    view, v, backend = open_tab(CASES["r1_appendix_first"])
    sorts = []
    R.sorted = lambda *a, **k: sorts.append(1) or sorted(*a, **k)
    try:
        v._install_outline([(0, "B", 9), (0, "A", 2)])
        installed = len(sorts)
        for page in range(60):
            bar_names(v, page)
        asked = len(sorts) - installed
    finally:
        del R.sorted
    check("ot11 the index: one sort per install, none per bar lookup",
          (installed, asked) == (1, 0), repr((installed, asked)))
finally:
    P.sublime.show_quick_panel = real_panel
    P.sublime.status_message = real_said
    for viewer in list(V.VIEWERS.values()):
        viewer.close()
    sublime.drain()
    shutil.rmtree(ROOT, ignore_errors=True)

print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)

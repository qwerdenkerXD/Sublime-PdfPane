"""The forward line on the .tex (F15 rig F5, his (b), 2026-11-23).

A forward search's answer is written on the PDF's views (`pdfpane_sync`, as
it always was) AND on the view the press came from, under `pdfpane_forward`
(viewer.FORWARD_STATUS_KEY): the command puts the focus back on the .tex
before any answer comes, so the PDF's line alone sat on a bar nobody looks
at. Every row drives the REAL command (PdfPaneForwardSearchCommand.run ->
open_at -> _open_pdf -> ready() -> show()), the real worker and the real
posts; only Sublime, the window's focus, synctex's answers, the tool cache
and the sidecar are faked -- and S3/F7 run the real synctex 1.5 on the
fixture.

"TEX line" is BAR.keyed(tex)["pdfpane_forward"] after the answer. Every
answer row also checks that the PDF's `pdfpane_sync` is master's text,
character for character, and that no status_message was used (BAR.showing
is empty: option (b), not an echo) -- L/M excepted, which ARE status
messages. The spec's rows (fwdfail/spec.md section 11) keep their names;
the revert that turns each one RED is in the build notes. F7-F9 also
check the console line those three answers print once (his 'ok, write the
console line', 2026-11-23), S1/S2 that a success prints none, N2 that the
retried press prints once.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 forward_line_probe.py
"""
import io
import os
import shutil
import sys
import tempfile
import threading
import time
import contextlib
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
from buffer_view import BAR
import laid_out
import PdfPane.core.viewer as V
import PdfPane.core.pdfpane as P
import PdfPane.core.renderer as R
from PdfPane.core.layout import Layout

KEY = V.FORWARD_STATUS_KEY
FIX = os.path.join(os.path.realpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "PdfPane")),
    "tests", "fixtures", "synctex")
PDF = os.path.join(FIX, "main.pdf")     # real, for the real-synctex rows
WORK = tempfile.mkdtemp(prefix="forward-line-")
TEX = os.path.join(WORK, "a.tex")

FAIL = []


def check(label, ok, detail=""):
    print("%-70s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


VIEW_OUT = """This is SyncTeX command line utility, version 1.5
SyncTeX result begin
Output:main.pdf
Page:2
x:94.527451
y:102.649696
h:70.866135
v:104.586876
W:453.543304
H:8.855677
before:
offset:-1
middle:
after:
SyncTeX result end
"""
VIEW_SILENT = "This is SyncTeX command line utility, version 1.5\n"
VIEW_NO_TAG = VIEW_SILENT + "SyncTeX Warning: No tag for ./a.tex\n"
VIEW_EMPTY = VIEW_SILENT + "SyncTeX result begin\nSyncTeX result end\n"

# Master 903d550's lines on the PDF, as the investigation's probe read them
# (fwdfail/out.txt): the PDF's own line must not change by a character --
# but for rule R's note (2026-11-30), which a stale verdict words through
# synctex.stale_words, here the age arm's hedge.
HEDGE = ("SyncTeX data may be from an earlier build: 2 minutes older than "
         "the PDF")
STALE = "  (%s)" % HEDGE
M = {
    "A": "PdfPane: a.tex:12 is on page 2",
    "B": "PdfPane: a.tex:12 is on page 2" + STALE,
    "R1": "PdfPane: chapter.tex:5 is on page 2",
    "C": "PdfPane: SyncTeX failed (timed out)",
    "D": "PdfPane: synctex was not found -- install it or set "
         "\"synctex_path\"",
    "E": "PdfPane: synctex_path does not work -- see \"PdfPane: Status\"",
    "F": "PdfPane: no SyncTeX data beside main.pdf -- rebuild with "
         "-synctex=1",
    "G1": "PdfPane: SyncTeX failed (timed out)",
    "G2": "PdfPane: SyncTeX failed (could not be started)",
    "G3": "PdfPane: SyncTeX failed (SyncTeX reported an error)",
    "G4": "PdfPane: SyncTeX failed (exited with code 1)",
    "H": "PdfPane: SyncTeX failed (PdfPane only reads files of the default "
         "WSL distribution)",
    "I1": "PdfPane: a.tex is not part of main.pdf -- is this the right PDF?",
    "R2": "PdfPane: cropped.tex is not part of main.pdf -- is this the "
          "right PDF?",
    "I2": "PdfPane: a.tex is not in the SyncTeX data" + STALE,
    "J": "PdfPane: SyncTeX has nothing for a.tex:12",
    "NR": "PdfPane: main.pdf has not finished loading -- try again",
    "K": "PdfPane: main.pdf is no longer on disk",
    "KP": "PdfPane: main.pdf is changing on disk -- try again in a moment",
    "OFF": "PdfPane: SyncTeX is off -- set \"synctex\" to true to use it",
}


# -------------------------------------------------------------- the fakes

class FakeWindow:
    def __init__(self):
        self.focused = None
        self._views = []
        self.focus_log = []

    def id(self): return 7
    def views(self, include_transient=False): return list(self._views)
    def active_view(self): return self.focused
    def focus_view(self, view):
        self.focused = view
        self.focus_log.append(view.name)
    def active_sheet_in_group(self, g): return None
    def selected_sheets_in_group(self, g): return []
    def get_view_index(self, v): return (0, 0)
    # The list a press opens where no PDF is found (findpdf, Q6), and
    # Browse's dialog: recorded, never answered.
    panels = []
    def show_quick_panel(self, items, *a, **k):
        self.panels.append(sublime.checked_quick_panel(items, *a, **k))
    def folders(self): return []
    def project_data(self): return None
    def project_file_name(self): return None


DIALOGS = []
sublime.open_dialog = lambda *a, **k: DIALOGS.append(a)
WIN = FakeWindow()
sublime._windows.append(WIN)

WRITES = []          # (writer, view-name, key, text, focused-name, clock)


def focused_name():
    return WIN.focused.name if WIN.focused is not None else None


_orig_message = BAR.message


def message(text):
    WRITES.append(("status_message", "-", "-", text, focused_name(),
                   sublime._now[0]))
    _orig_message(text)


sublime.status_message = message
import PdfPane.core.host as H
try:
    H.status_message = message
except Exception:
    pass


class _Keys:
    """A real view's status keys, through the one bar, every write logged
    with the view focused at that moment and the clock."""

    def get_status(self, k): return self._st.get(k, "")

    def set_status(self, k, v):
        self._st[k] = v
        BAR.set_status(self, k, v)
        WRITES.append(("set_status", self.name, k, v, focused_name(),
                       sublime._now[0]))

    def erase_status(self, k):
        self._st.pop(k, None)
        BAR.erase_status(self, k)
        WRITES.append(("erase_status", self.name, k, "", focused_name(),
                       sublime._now[0]))


class PdfView(_Keys, sublime.ViewPhantoms):
    def line_height(self): return 18.0

    def __init__(self, name="PDF", vid=101):
        sublime.made(self)
        self.name, self._id = name, vid
        self._s = sublime._Settings()
        self._st = {}
        self.y = 0.0
        self.partial = None         # a layout_extent Sublime has not finished
    def id(self): return self._id
    def buffer_id(self): return 1000 + self._id
    def is_valid(self): return True
    def window(self): return WIN
    def file_name(self): return None
    def viewport_position(self): return (0.0, self.y)
    def em_width(self): return 8.25
    def viewport_extent(self): return (900.0, 700.0)
    def layout_extent(self):
        if self.partial is not None:
            return (900.0, self.partial)
        return (900.0, laid_out.height(self, 300000.0))
    def set_viewport_position(self, p, a=True): self.y = p[1]
    def text_point(self, r, c): return r * 12
    # Its rows those of the extent above (the reload-place design's fixture
    # class, 9.1): the pages' once laid out whole, none while `partial`.
    def text_to_layout(self, pt):
        if self.partial is not None:
            return (0.0, 0.0)
        return (0.0, laid_out.row_top(self, pt // 12, 0.0))
    def settings(self): return self._s
    def style(self): return {"background": "#303841"}
    _text = ""
    def size(self): return len(self._text)
    def set_read_only(self, ro): pass
    def sheet(self): return None
    def run_command(self, n, a=None):
        if n == "pdf_pane_replace":
            self._text = a["text"]


class TexView(_Keys):
    """The .tex he presses in: a real view's status keys, and `valid`
    settable (an invalid source, rows V1/V2/R)."""

    def __init__(self, path=TEX, row=11, name="TEX", vid=202):
        self._s = sublime._Settings()
        self._st = {}
        self._path, self._row = path, row
        self.name, self._id = name, vid
        self.valid = True
        self.changes = 0
    def id(self): return self._id
    def change_count(self): return self.changes
    def window_to_text(self, xy): return 0
    def buffer_id(self): return 1000 + self._id
    def is_valid(self): return self.valid
    def window(self): return WIN
    def file_name(self): return self._path
    def sel(self): return [sublime.Region(120)]
    def rowcol(self, p): return (self._row, 0)
    def size(self): return 0
    def substr(self, region): return ""
    def settings(self): return self._s


# main.pdf's page count: the real-synctex rows read its real sidecar, whose
# last sheet rule R compares with the tab's pages (2026-11-30).
PAGES = 3


class Box:
    def __init__(self):
        self.w_pt, self.h_pt = 595.0, 842.0
        self.rot, self.ox_pt, self.oy_pt = 0, 0.0, 0.0


GEOMETRY_GATE = [None]      # an Event the reload's read waits on, or None
GEOMETRY_ERROR = [None]     # what the reload's read raises, or None


class FakeBackend:
    name = "mupdf"
    supports_invert = supports_tint = supports_outline = True
    # Nothing a reload would start a worker for (as landing_probe): the
    # landing is what N1 and X need.
    supports_links = supports_annotations = supports_stext = False
    supports_pictures = False
    speed_factor = 1.0
    def outline(self, *a, **k): return []

    def geometry(self, pdf, password=None, **kw):
        gate = GEOMETRY_GATE[0]
        if gate is not None:
            gate.wait(10)
        if GEOMETRY_ERROR[0] is not None:
            raise R.RendererError(GEOMETRY_ERROR[0])
        return [Box() for _ in range(PAGES)]


PDFS = {}           # path -> (view, viewer)


def make_pdf(path, name, vid):
    view = PdfView(name, vid)
    viewer = V.Viewer(view, path, FakeBackend())
    viewer.layout = Layout([R.PageBox(595, 842) for _ in range(PAGES)],
                           chrome=24.0)
    viewer.layout.set_width(800)
    viewer.width = 800
    viewer.write_buffer()
    sublime.advance()
    V.VIEWERS[view.id()] = viewer
    PDFS[os.path.abspath(path)] = (view, viewer)
    WIN._views.append(view)
    return view, viewer


def copy_pdf(name):
    path = os.path.join(WORK, name)
    shutil.copyfile(PDF, path)
    return path


pdf, viewer = make_pdf(PDF, "PDF", 101)
tex = TexView()
WIN._views.append(tex)

# The command's plumbing: resolve_pdf by the .tex (ROUTE, else main.pdf),
# and the REAL open_at -> open_pdf -> _open_pdf: an open tab is focused
# first (home.focus_view), then on_ready runs the command's ready().
ROUTE = {}
NO_PDF = [False]
REAL_RESOLVE = V.resolve_pdf        # the menu rows' real lookup (OP4)
V.resolve_pdf = lambda window, tex_path, text, override=None, may_stat=None: (
    None if NO_PDF[0] else ROUTE.get(tex_path, PDF))
V.find_view = lambda window, path: PDFS.get(os.path.abspath(path),
                                            (None,))[0]
_BY_VIEW = {}


def _for_view(view):
    for v, vr in PDFS.values():
        if v is view:
            return vr
    return None


V.for_view = _for_view

REAL = dict(synctex_tool=V.synctex_tool, run_synctex=V.run_synctex,
            to_tool=V.to_tool,
            newest_sidecar=V.synctex.newest_sidecar,
            verdict=V.synctex.verdict)


class Spec:
    argv = ["synctex"]
    mode = "native"


# synctex's runs: each run takes the next answer queued, else `default`;
# an answer is (out, problem) or a Gate, which holds the worker there.
RUNS = []
ANSWERS = []
HELD = set()


class Gate:
    """Holds one synctex run on its worker until released, then answers
    (out, problem)."""

    def __init__(self, out, problem=None):
        self.out, self.problem = out, problem
        self.go = threading.Event()
        self.arrived = threading.Event()
        self.thread = None

    def wait(self):
        self.thread = threading.current_thread()
        HELD.add(self.thread)
        self.arrived.set()
        self.go.wait(10)
        return self.out, self.problem

    def release(self):
        HELD.discard(self.thread)
        self.go.set()


DEFAULT = [(VIEW_OUT, None)]


def fake_run(spec, args, timeout=20):
    RUNS.append(args)
    answer = ANSWERS.pop(0) if ANSWERS else DEFAULT[0]
    if isinstance(answer, Gate):
        return answer.wait()
    return answer


def fresh():
    """A row's start: master's fakes, every PDF claimed and readable, the
    PDF at its top, focus in the .tex, nothing on the transient line."""
    V.synctex_tool = lambda pdf=None: Spec()
    V.run_synctex = fake_run
    V.to_tool = lambda spec, path, pdf=None: path
    V.synctex.newest_sidecar = lambda p: os.path.join(WORK,
                                                      "main.synctex.gz")
    V.synctex.verdict = lambda *a, **k: (False, "", False)
    with V._synctex_lock:
        V._synctex_probed = True
        V._synctex_spec = Spec()
        V._synctex_failed = None
        V._synctex_refused = None
    DEFAULT[0] = (VIEW_OUT, None)
    del ANSWERS[:]
    del RUNS[:]
    for view, vr in PDFS.values():
        if vr.disk[0] != V.declined.CLAIMED:
            vr.disk = (V.declined.CLAIMED,) + tuple(vr.disk[1:])
        vr.paused = False
        view.y = 0.0
    V.settings().set("synctex", True)
    NO_PDF[0] = False
    ROUTE.clear()
    WIN.focused = tex
    del WIN.focus_log[:]
    BAR.showing, BAR.showing_writer = "", None
    del BAR.messages[:]
    del sublime._errors[:]
    del WRITES[:]


def deliver(before):
    """The workers started since `before` run to their end (a held one
    excepted) and everything they posted is delivered on the UI thread."""
    for _ in range(500):
        sublime.drain()
        alive = [t for t in threading.enumerate()
                 if t not in before and t.is_alive() and t not in HELD]
        if not alive and not sublime._pending:
            break
        time.sleep(0.01)
    sublime.drain()


def press(source=None, keep_focus=True, held=None, menu=None):
    """He presses Forward search in `source`: run(), then open_pdf's tick
    (focus to the PDF, ready(): show(), refocus()). With `held`, a Gate,
    returns once the worker waits there; else the answer is delivered.
    `menu`, an event: the .tex's right-click row instead, in Sublime's
    measured order (RQ1): is_enabled, description, is_visible at the
    opening, is_enabled again at the click, then run -- only if that last
    one is True."""
    source = source or tex
    WIN.focused = source
    before = set(threading.enumerate())
    cmd = P.PdfPaneForwardSearchCommand(source)
    if menu is not None:
        open_menu(source, menu)
        if cmd.is_enabled(event=menu, in_menu=True):
            cmd.run(None, event=menu, in_menu=True)
    else:
        cmd.run(None, keep_focus=keep_focus)
    if held is not None:
        sublime.drain()
        held.arrived.wait(5)
        return before
    deliver(before)
    return before


def tex_line(view=None):
    return BAR.keyed(view or tex).get(KEY)


def pdf_line(view=None):
    return BAR.keyed(view or pdf).get("pdfpane_sync")


def writes_on(view, kind=None, key=KEY):
    return [w for w in WRITES if w[1] == view.name and w[2] == key
            and (kind is None or w[0] == kind)]


def advance():
    """Time passes: every timer fires (the 6 s clears, the flash)."""
    sublime.advance()


def advance_to(t):
    """The clock to `t`: every timer due by then fires, in order."""
    while True:
        sublime.drain()
        due = [d for d in sublime._delayed if d[0] <= t]
        if not due:
            break
        timer = min(due)
        sublime._delayed.remove(timer)
        sublime._now[0] = max(sublime._now[0], timer[0])
        timer[2]()
    sublime._now[0] = max(sublime._now[0], t)


CONSOLE = []         # what the last press printed, line by line


def open_menu(source, event):
    """The .tex's menu opens over `event`: (enabled, caption, visible), as
    Sublime asks them (RQ1 MEASURED, 4215 + 4213)."""
    cmd = P.PdfPaneForwardSearchCommand(source)
    enabled = cmd.is_enabled(event=event, in_menu=True)
    caption = cmd.description(event=event, in_menu=True)
    visible = cmd.is_visible(event=event, in_menu=True)
    return enabled, caption, visible


def answer_row(label, setup, expected, source=None, keep_focus=True,
               modal=None, printed=None, menu=None):
    """One press whose answer is a line: the TEX line is the PDF's, the
    PDF's is master's, no transient line, written with the focus back on
    the .tex, erased once at +6000. Returns what was seen."""
    source = source or tex
    fresh()
    setup()
    start = sublime._now[0]
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        press(source, keep_focus=keep_focus, menu=menu)
    sys.stdout.write(out.getvalue())
    CONSOLE[:] = [l for l in out.getvalue().splitlines() if l.strip()]
    seen = dict(tex=tex_line(source), pdf=pdf_line(), showing=BAR.showing,
                messages=list(BAR.messages), errors=len(sublime._errors),
                y=pdf.y, focused=focused_name(), runs=len(RUNS))
    sets = writes_on(source, "set_status")
    check("%s: the TEX line is the answer" % label,
          seen["tex"] == expected, repr(seen["tex"]))
    check("%s: the PDF's line is master's" % label,
          seen["pdf"] == expected, repr(seen["pdf"]))
    check("%s: no status_message (no echo)" % label,
          seen["showing"] == "" and not seen["messages"],
          repr(seen["messages"]))
    if keep_focus:
        check("%s: written once, with the focus back on %s"
              % (label, source.name),
              len(sets) == 1 and sets[0][4] == source.name,
              repr([(w[4], w[5] - start) for w in sets]))
    if printed is not None:
        # The console line (his 'ok, write the console line'): the bar's
        # line, printed once; and never a success's line.
        lines = [l for l in CONSOLE if l == expected]
        check("%s: console line %s" % (label, "once" if printed
                                       else "none of it"),
              len(lines) == (1 if printed else 0), repr(CONSOLE))
    if modal is not None:
        check("%s: modal %d (the modal-once rule, unchanged)"
              % (label, modal), seen["errors"] == modal,
              "errors %d" % seen["errors"])
    advance()
    erases = writes_on(source, "erase_status")
    written_at = sets[-1][5] if sets else None
    check("%s: erased once, at +6000 from its write" % label,
          tex_line(source) is None and len(erases) == 1
          and written_at is not None
          and erases[0][5] - written_at == V.SYNC_STATUS_MS,
          repr([(w[5] - (written_at or 0)) for w in erases]))
    return seen


def guarded(label, body, echo=False):
    """A row that must not raise: a traceback is a FAIL of its own. And no
    status_message in it (option (b), not an echo) -- but where the row's
    own line IS one (`echo`: L/M, and R's late line after the stop)."""
    try:
        body()
    except Exception:
        traceback.print_exc()
        check("%s ran to its end" % label, False)
    if not echo:
        said = [w[3] for w in WRITES if w[0] == "status_message"]
        if said:
            check("%s: no status_message" % label, False, repr(said))


def ok():
    pass


def stale_success():
    V.synctex.verdict = lambda *a, **k: (True, HEDGE, False)


def run_fails(problem):
    def setup():
        DEFAULT[0] = ("", problem)
    return setup


def real():
    V.synctex_tool = REAL["synctex_tool"]
    V.run_synctex = REAL["run_synctex"]
    V.to_tool = REAL["to_tool"]
    V.synctex.newest_sidecar = REAL["newest_sidecar"]
    V.synctex.verdict = REAL["verdict"]
    V.forget_synctex()


# ================================================================ S1-S4

def s1():
    seen = answer_row("S1 success", ok, M["A"], printed=False)
    check("S1 the PDF moved (the landing ran)", seen["y"] > 0,
          "y=%.0f" % seen["y"])


guarded("S1", s1)
guarded("S2", lambda: answer_row("S2 stale success (the caveat whole)",
                                 stale_success, M["B"], printed=False))
CHAPTER = TexView(os.path.join(FIX, "chapter.tex"), row=4, name="CHAPTER",
                  vid=203)
WIN._views.append(CHAPTER)
guarded("S3", lambda: answer_row("S3 real synctex 1.5, chapter.tex:5", real,
                                 M["R1"], source=CHAPTER))


def s4():
    """FL-park: the PDF's place not laid at the answer; both lines come at
    the landing, not before."""
    fresh()
    place = viewer.tab_place
    place.laid = False
    pdf.partial = 2460.0                # a prefix, as the rig measured
    try:
        press()
        before_settle = (tex_line(), pdf_line(), place.owed is not None)
        check("S4 parked: no TEX line and no PDF line before the landing",
              before_settle[0] is None and before_settle[1] is None
              and before_settle[2], repr(before_settle))
        pdf.partial = None
        place.settle()
        sublime.drain()
        check("S4 at the landing: the TEX line with the PDF's",
              tex_line() == M["A"] and pdf_line() == M["A"],
              repr((tex_line(), pdf_line())))
    finally:
        pdf.partial = None
        place.laid = True
        advance()


guarded("S4", s4)

# ================================================================ F1-F10


def probe_failed():
    V.synctex_tool = lambda pdf=None: None
    with V._synctex_lock:
        V._synctex_probed = False
        V._synctex_spec = None
        V._synctex_failed = V.SyncProblem("timed out", "after 5s: synctex")


guarded("F1", lambda: answer_row("F1 C, the probe failed", probe_failed,
                                 M["C"]))


def not_found():
    V.synctex_tool = lambda pdf=None: None
    with V._synctex_lock:
        V._synctex_probed = True
        V._synctex_spec = None
        V._synctex_failed = None


viewer._sync_told.discard("tool")
guarded("F2a", lambda: answer_row("F2 D1 not found, 1st press", not_found,
                                  M["D"], modal=1))
guarded("F2b", lambda: answer_row("F2 D2 not found, 2nd press", not_found,
                                  M["D"], modal=0))


def refused():
    not_found()
    with V._synctex_lock:
        V._synctex_refused = ("synctex", "synctex_path", "/nope/synctex",
                              "PdfPane: synctex_path /nope/synctex: no such "
                              "file", "refused")


viewer._sync_told.discard("tool")
guarded("F3a", lambda: answer_row("F3 E1 synctex_path refused, 1st press",
                                  refused, M["E"], modal=1))
guarded("F3b", lambda: answer_row("F3 E2 synctex_path refused, 2nd press",
                                  refused, M["E"], modal=0))


def no_sidecar():
    V.synctex.newest_sidecar = lambda p: None


viewer._sync_told.discard("data")
guarded("F4a", lambda: answer_row("F4 F1 no sidecar, 1st press", no_sidecar,
                                  M["F"], modal=1))
guarded("F4b", lambda: answer_row("F4 F2 no sidecar, 2nd press", no_sidecar,
                                  M["F"], modal=0))

for key, problem in (
        ("G1", V.SyncProblem("timed out", "after 20s: synctex")),
        ("G2", V.SyncProblem("could not be started", "ENOENT")),
        ("G3", V.SyncProblem("SyncTeX reported an error",
                             "SyncTeX ERROR: bad argument")),
        ("G4", V.SyncProblem("exited with code 1", ""))):
    guarded("F5 " + key, lambda key=key, problem=problem: answer_row(
        "F5 %s a failed run" % key, run_fails(problem), M[key]))


def raises():
    def boom(spec, path, pdf=None):
        raise R.RendererError(
            "PdfPane only reads files of the default WSL distribution")
    V.to_tool = boom


guarded("F6", lambda: answer_row("F6 H, the worker raises", raises, M["H"]))


def untagged():
    DEFAULT[0] = (VIEW_NO_TAG, None)


guarded("F7a", lambda: answer_row("F7 I1 not part of", untagged, M["I1"],
                                  printed=True))
CROPPED = TexView(os.path.join(FIX, "cropped.tex"), row=4, name="CROPPED",
                  vid=204)
WIN._views.append(CROPPED)
guarded("F7b", lambda: answer_row("F7 R2 real synctex, cropped.tex", real,
                                  M["R2"], source=CROPPED, printed=True))


def untagged_stale():
    untagged()
    stale_success()


guarded("F8", lambda: answer_row("F8 I2 not in the (stale) data",
                                 untagged_stale, M["I2"], printed=True))


def empty():
    DEFAULT[0] = (VIEW_EMPTY, None)


guarded("F9", lambda: answer_row("F9 J nothing for the line", empty, M["J"],
                                 printed=True))


def f10():
    """NOT_READY: the layout gone between the run and the answer."""
    fresh()
    gate = Gate(VIEW_OUT)
    ANSWERS.append(gate)
    layout = viewer.layout
    before = press(held=gate)
    viewer.layout = None
    try:
        gate.release()
        deliver(before)
        check("F10 NOT_READY: the TEX line is the PDF's 'has not finished "
              "loading'",
              tex_line() == M["NR"] and pdf_line() == M["NR"],
              repr((tex_line(), pdf_line())))
    finally:
        viewer.layout = layout
        advance()


guarded("F10", f10)

# ================================================================ N1-N5


def n1():
    """A press kept while the tab reloads (the real reload, its read held),
    the reload lands, the kept press runs and fails: its TEX line."""
    fresh()
    DEFAULT[0] = ("", V.SyncProblem("exited with code 1", ""))
    gate = threading.Event()
    GEOMETRY_GATE[0] = gate
    try:
        before = set(threading.enumerate())
        viewer.reload()
        check("N1 the tab reloads", viewer.disk[0] == V.declined.RELOADING,
              viewer.disk[0])
        sublime.drain()
        WIN.focused = tex
        P.PdfPaneForwardSearchCommand(tex).run(None)
        sublime.drain()
        kept = list(viewer._after_reload)
        check("N1 the press is kept, nothing run, no TEX line yet",
              len(kept) == 1 and not RUNS and tex_line() is None,
              "kept %d runs %d %r" % (len(kept), len(RUNS), tex_line()))
        gate.set()
        GEOMETRY_GATE[0] = None
        deliver(before)
        check("N1 at the landing the kept press answers on TEX",
              viewer.disk[0] == V.declined.CLAIMED and len(RUNS) == 1
              and tex_line() == M["G4"] and pdf_line() == M["G4"],
              "%s runs %d %r %r" % (viewer.disk[0], len(RUNS), tex_line(),
                                    pdf_line()))
    finally:
        gate.set()
        GEOMETRY_GATE[0] = None
        advance()


guarded("N1", n1)


def n2():
    """`again`: the document moved on under the run; the retry answers."""
    fresh()
    gate = Gate("", V.SyncProblem("exited with code 1", ""))
    ANSWERS.append(gate)
    DEFAULT[0] = (VIEW_EMPTY, None)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        before = press(held=gate)
        viewer.doc_gen += 1                 # on the UI thread, as a reload
        gate.release()
        deliver(before)
    sys.stdout.write(out.getvalue())
    check("N2 again: the retry ran (2 runs) and TEX has its answer",
          len(RUNS) == 2 and tex_line() == M["J"] and pdf_line() == M["J"],
          "runs %d %r %r" % (len(RUNS), tex_line(), pdf_line()))
    check("N2 again: one console line for the one press",
          out.getvalue().splitlines().count(M["J"]) == 1,
          repr(out.getvalue().splitlines()))
    advance()


guarded("N2", n2)


def n2c():
    """The exit sweep's E3, N2's route with the tab closed instead of
    reloaded: the PDF's Viewer closes while synctex runs (close() moves
    doc_gen, as a reload does). Its answer neither lands nor asks again:
    one run. Revert: _post's guarded() without its _closed test (2 runs,
    the second for a tab that is gone)."""
    fresh()
    path = copy_pdf("n2c.pdf")
    view, vr = make_pdf(path, "N2C", 401 + len(PDFS))
    ROUTE[TEX] = path
    gate = Gate("", V.SyncProblem("exited with code 1", ""))
    ANSWERS.append(gate)
    DEFAULT[0] = (VIEW_EMPTY, None)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        before = press(held=gate)
        V.VIEWERS.pop(view.id(), None)
        vr.close()                          # on the UI thread, as a close
        gate.release()
        deliver(before)
    sys.stdout.write(out.getvalue())
    check("N2c the tab closed under the run: one run, nothing asked again",
          len(RUNS) == 1 and vr._closed, "runs %d" % len(RUNS))
    advance()


guarded("N2c", n2c)


def n3(state, seen, ending):
    """Kept while a build writes the PDF; the build ends `state` with no
    reload: the press is dropped, never run, and its .tex says so."""
    label = "N3 %s" % state
    fresh()
    path = copy_pdf("n3-%s.pdf" % state)
    view, vr = make_pdf(path, "N3" + state, 301 + len(PDFS))
    ROUTE[TEX] = path
    vr.disk = (V.declined.WRITING, vr.disk[1])
    press()
    kept = list(vr._after_reload)
    check("%s: kept while the build writes, nothing run" % label,
          len(kept) == 1 and not RUNS and tex_line() is None,
          "kept %d runs %d %r" % (len(kept), len(RUNS), tex_line()))
    before = set(threading.enumerate())
    vr._enter(state, seen(path))
    deliver(before)                         # a run started there, if any
    held = BAR.keyed(view).get(V.declined.DISK_STATUS)
    # On the .tex its "this tab" names the PDF's tab (the review of
    # fwd-refuse, F1): "since this tab read it" there is the .tex.
    # And its Reload says where it works: PdfPane: Reload does nothing
    # from the .tex (focus_sel_probe OPK12).
    tab = "%s's tab" % os.path.basename(path)
    told = held and held.replace("this tab", tab).replace(
        "Reload", "Reload in " + tab)
    check("%s: TEX = the PDF's held line naming the PDF's tab, '%s', and "
          "only it" % (label, ending[-28:]),
          held is not None and held.endswith(ending) and tex_line() == told
          and "this tab" not in told
          and [w[3] for w in writes_on(tex, "set_status")] == [told],
          repr((tex_line(), held)))
    check("%s: the dropped press never ran: no synctex, the PDF unmoved, "
          "no PDF answer" % label,
          not RUNS and view.y == 0.0 and vr.flash is None
          and pdf_line(view) is None and vr._after_reload == [],
          "runs %d y %.0f flash %r %r" % (len(RUNS), view.y, vr.flash,
                                         pdf_line(view)))
    advance()
    check("%s: the TEX line erased at +6000" % label, tex_line() is None,
          repr(tex_line()))


guarded("N3 changed", lambda: n3(
    V.declined.CHANGED, V.file_state,
    " -- the forward search was not run; Reload, then search again"))
guarded("N3 gone", lambda: n3(V.declined.GONE, lambda path: None,
                              " -- the forward search was not run"))


def n4(branch):
    """Kept while the tab reloads; the reload FAILS: the press is dropped,
    and its .tex is told the line now on the PDF."""
    label = "N4 %s" % branch
    fresh()
    path = copy_pdf("n4-%s.pdf" % branch)
    view, vr = make_pdf(path, "N4" + branch, 301 + len(PDFS))
    ROUTE[TEX] = path
    vr.disk = (V.declined.RELOADING, vr.disk[1])
    press()
    check("%s: kept while the tab reloads" % label,
          len(vr._after_reload) == 1 and not RUNS, len(vr._after_reload))
    # The claim branch: the file the tab claims did not change.
    vr.version = (vr.version[0], (5, 6))
    stamp = (5, 6) if branch == "claim" else (1, 2)
    vr._reloaded(vr.doc_gen, vr.layout.chrome, None, "", "boom",
                 stamp=stamp)
    sublime.drain()
    if branch == "claim":
        said = BAR.keyed(view).get("pdfpane_err")
        expected = ("PdfPane: could not read %s again (boom) -- PdfPane: "
                    "Reload tries again" % os.path.basename(path))
    else:
        said = BAR.keyed(view).get(V.declined.DISK_STATUS)
        expected = V.declined.failed_line(path, "boom")
    # On the .tex its Reload says where it works (the review of
    # fwd-refuse, F1's remedies: PdfPane: Reload does nothing from the
    # .tex, focus_sel_probe OPK12); the PDF's line keeps its words.
    told = expected.replace(
        "PdfPane: Reload", "PdfPane: Reload in %s's tab"
        % os.path.basename(path))
    check("%s: TEX = the PDF's line, its Reload in the PDF's tab (%r)"
          % (label, (expected or "")[:40]),
          said == expected and tex_line() == told and told != said
          and not RUNS, repr((tex_line(), said)))
    advance()


guarded("N4 claim", lambda: n4("claim"))
guarded("N4 changed", lambda: n4("changed"))


def n5():
    """C2 reached: kept while the tab reloads, `synctex` turned off before
    the landing; the kept press says SyncTeX is off, on TEX too."""
    fresh()
    viewer.disk = (V.declined.RELOADING, viewer.disk[1])
    press()
    kept, viewer._after_reload = list(viewer._after_reload), []
    viewer.disk = (V.declined.CLAIMED, viewer.disk[1])
    V.settings().set("synctex", False)
    try:
        for step in kept:
            step()
        sublime.drain()
        check("N5 SyncTeX off at the landing: TEX says so",
              len(kept) == 1 and tex_line() == M["OFF"]
              and pdf_line() == M["OFF"], repr((tex_line(), pdf_line())))
    finally:
        V.settings().set("synctex", True)
        advance()


guarded("N5", n5)

# ================================================================ X


def x():
    """The reload erase: TEX's line (written by this PDF) goes with the
    PDF's at the reload; TEX2's (another PDF's) stands; TEX3's press, kept
    while the build writes, still answers at the landing."""
    fresh()
    path2 = copy_pdf("x2.pdf")
    view2, vr2 = make_pdf(path2, "PDF2", 401)
    tex2 = TexView(os.path.join(WORK, "two.tex"), name="TEX2", vid=402)
    tex3 = TexView(os.path.join(WORK, "three.tex"), name="TEX3", vid=403)
    WIN._views.extend([tex2, tex3])
    ROUTE[tex2.file_name()] = path2
    DEFAULT[0] = (VIEW_EMPTY, None)
    press(tex)
    press(tex2)
    check("X a TEX line (main.pdf's) and a TEX2 line (x2.pdf's) stand",
          tex_line() is not None and tex_line(tex2) is not None
          and pdf_line() is not None, repr((tex_line(), tex_line(tex2))))
    viewer.disk = (V.declined.WRITING, viewer.disk[1])
    DEFAULT[0] = ("", V.SyncProblem("exited with code 1", ""))
    press(tex3)
    check("X TEX3's press kept while the build writes",
          len(viewer._after_reload) == 1 and tex_line(tex3) is None,
          len(viewer._after_reload))
    gate = threading.Event()
    GEOMETRY_GATE[0] = gate
    try:
        before = set(threading.enumerate())
        viewer.reload()
        check("X at the reload call: TEX's line and the PDF's both gone",
              tex_line() is None and pdf_line() is None,
              repr((tex_line(), pdf_line())))
        check("X ... TEX2's line (another PDF's) stands",
              tex_line(tex2) == "PdfPane: SyncTeX has nothing for two.tex:12",
              repr(tex_line(tex2)))
        gate.set()
        GEOMETRY_GATE[0] = None
        deliver(before)
        check("X TEX3's kept press answers at the landing",
              tex_line(tex3) == M["G4"], repr(tex_line(tex3)))
    finally:
        gate.set()
        GEOMETRY_GATE[0] = None
        advance()


guarded("X", x)

# ================================================================ T1-T4


def t1():
    """A newer line is not erased by the older line's timer."""
    fresh()
    DEFAULT[0] = ("", V.SyncProblem("exited with code 1", ""))
    t0 = sublime._now[0]
    press()
    first = tex_line()
    advance_to(t0 + 3000)
    DEFAULT[0] = (VIEW_EMPTY, None)
    press()
    advance_to(t0 + 6000)
    at6 = tex_line()
    advance_to(t0 + 8999)
    at9m = tex_line()
    advance_to(t0 + 9000)
    erases = writes_on(tex, "erase_status")
    check("T1 at +6000 TEX still shows press 2's line",
          first == M["G4"] and at6 == M["J"] and at9m == M["J"],
          repr((first, at6, at9m)))
    check("T1 press 2's line erased at +9000, once (the mint took press 1's)",
          tex_line() is None
          and [w[5] - t0 for w in erases] == [3000, 9000],
          repr([w[5] - t0 for w in erases]))
    advance()


guarded("T1", t1)


def t2():
    """Out of order: press 1's late failure never reaches TEX; the PDF
    ends on it (D1, master's race)."""
    fresh()
    gate = Gate("", V.SyncProblem("timed out", "after 20s: synctex"))
    ANSWERS.append(gate)
    before = press(held=gate)
    press()                                 # press 2: success
    second = tex_line()
    gate.release()
    deliver(before)
    texts = [w[3] for w in writes_on(tex, "set_status")]
    check("T2 TEX shows press 2's line, never 'SyncTeX failed'",
          second == M["A"] and tex_line() == M["A"]
          and not any("failed" in t for t in texts), repr(texts))
    check("T2 the PDF ends on press 1's failure (D1)",
          pdf_line() == M["G1"], repr(pdf_line()))
    advance()


guarded("T2", t2)


def t3():
    """The mint erases: press 1's failure stands; press 2 pending."""
    fresh()
    DEFAULT[0] = ("", V.SyncProblem("timed out", "after 20s: synctex"))
    press()
    first = tex_line()
    gate = Gate(VIEW_EMPTY)
    ANSWERS.append(gate)
    before = press(held=gate)
    pending = tex_line()
    gate.release()
    deliver(before)
    check("T3 the TEX key empty while press 2 is pending, then its line",
          first == M["G1"] and pending is None and tex_line() == M["J"],
          repr((first, pending, tex_line())))
    advance()


guarded("T3", t3)


def t4():
    """Two sources into one PDF: each .tex gets its own press's line."""
    fresh()
    tex_a = TexView(os.path.join(WORK, "a.tex"), name="TEXa", vid=501)
    tex_b = TexView(os.path.join(WORK, "b.tex"), name="TEXb", vid=502)
    WIN._views.extend([tex_a, tex_b])
    gate = Gate("", V.SyncProblem("exited with code 1", ""))
    ANSWERS.append(gate)
    before = press(tex_a, held=gate)
    DEFAULT[0] = (VIEW_EMPTY, None)
    press(tex_b)
    gate.release()
    deliver(before)
    check("T4 TEX-a has its own (late) answer, TEX-b its own",
          tex_line(tex_a) == M["G4"]
          and tex_line(tex_b) == "PdfPane: SyncTeX has nothing for b.tex:12",
          repr((tex_line(tex_a), tex_line(tex_b))))
    advance()


guarded("T4", t4)

# ================================================================ V1, V2


def v1():
    fresh()
    gate = Gate("", V.SyncProblem("exited with code 1", ""))
    ANSWERS.append(gate)
    before = press(held=gate)
    tex.valid = False
    try:
        gate.release()
        deliver(before)
        check("V1 an invalid source: no write on TEX, the PDF line written",
              not writes_on(tex, "set_status") and tex_line() is None
              and pdf_line() == M["G4"], repr(writes_on(tex)))
        other = TexView(os.path.join(WORK, "v1.tex"), name="V1OTHER",
                        vid=601)
        DEFAULT[0] = (VIEW_EMPTY, None)
        press(other)
        check("V1 the entry pruned at the next forward_press",
              tex.id() not in V._FORWARD and other.id() in V._FORWARD,
              sorted(V._FORWARD))
    finally:
        tex.valid = True
        advance()


guarded("V1", v1)


def v2():
    fresh()
    tex_a = TexView(os.path.join(WORK, "va.tex"), name="V2a", vid=701)
    tex_b = TexView(os.path.join(WORK, "vb.tex"), name="V2b", vid=702)
    DEFAULT[0] = (VIEW_EMPTY, None)
    press(tex_a)
    written = tex_line(tex_a)
    tex_a.valid = False
    press(tex_b)
    mark = len(writes_on(tex_a))
    raised = None
    try:
        advance()
    except Exception as e:
        traceback.print_exc()
        raised = e
    check("V2 a pruned entry's timer: no raise, no write on TEX-a",
          written is not None and raised is None
          and len(writes_on(tex_a)) == mark and tex_a.id() not in V._FORWARD,
          "%r raised %r" % (written, raised))


guarded("V2", v2)

# ================================================================ K, K2, L/M


def k():
    """A refused press (his decision 2026-12-12, "Stay in the .tex"; until
    then no TEX write and the focus left on the PDF): the line on the PDF's
    bar AND the .tex's, no transient, and the keyboard back on the .tex.
    GONE, and reads paused (the rig's "changing on disk"). Reverts: the
    refused refocus dropped; disk_allows' telling dropped."""
    for name, line in (("GONE", M["K"]), ("paused", M["KP"])):
        fresh()
        if name == "GONE":
            viewer.disk = (V.declined.GONE,) + tuple(viewer.disk[1:])
        else:
            viewer.paused = True
        try:
            press()
        finally:
            viewer.paused = False
        sets = writes_on(tex, "set_status")
        check("K %s refusal: the TEX and the PDF bars say it, focus back "
              "on the TEX" % name,
              [w[3] for w in sets] == [line] and pdf_line() == line
              and tex_line() == line and focused_name() == "TEX"
              and BAR.showing == "",
              repr((sets, pdf_line(), focused_name())))
        advance()


guarded("K", k)


def k2():
    seen = answer_row("K2 G1 keep_focus false",
                      run_fails(V.SyncProblem("timed out",
                                              "after 20s: synctex")),
                      M["G1"], keep_focus=False)
    pdf_sets = [w for w in WRITES if w[1] == "PDF"
                and w[2] == "pdfpane_sync" and w[0] == "set_status"]
    check("K2 focus on the PDF, its line once (key only), TEX written too",
          seen["focused"] == "PDF" and len(pdf_sets) == 1
          and seen["tex"] == M["G1"] and seen["showing"] == "",
          repr((seen["focused"], len(pdf_sets))))


guarded("K2", k2)


def lm():
    fresh()
    DEFAULT[0] = ("", V.SyncProblem("timed out", "after 20s: synctex"))
    press()
    older = tex_line()
    entry = list(V._FORWARD[tex.id()])
    tex._path = None
    try:
        # OP12 (C10): only a direct call of run() reaches an untitled
        # .tex (is_enabled refuses it), and it says nothing: the old
        # "save this file" line could never be seen.
        raised = None
        try:
            press()
        except Exception as e:
            raised = e
        check("L/OP12 run() on an untitled .tex: no line, no raise, the "
              "older TEX line stands, nothing minted",
              raised is None and BAR.showing == "" and not BAR.messages
              and tex_line() == older == M["G1"]
              and V._FORWARD[tex.id()][1] is entry[1],
              repr((raised, BAR.showing, tex_line())))
    finally:
        tex._path = TEX
    BAR.showing = ""
    NO_PDF[0] = True
    try:
        # findpdf (Q5, Q6): no PDF found opens the list -- or, with nothing
        # to list, Browse's dialog -- on the look's answer; the old "no PDF
        # found" line is gone. Nothing is minted until a pick.
        panels, dialogs = len(WIN.panels), len(DIALOGS)
        press()
        check("M no PDF found: the list (or Browse) opens, no 'no PDF "
              "found' line, the older TEX line stands, nothing minted",
              not BAR.showing.startswith("PdfPane: no PDF found")
              and len(WIN.panels) + len(DIALOGS) == panels + dialogs + 1
              and tex_line() == older
              and V._FORWARD[tex.id()][1] is entry[1],
              repr((BAR.showing, tex_line(), len(WIN.panels) - panels,
                    len(DIALOGS) - dialogs)))
    finally:
        NO_PDF[0] = False
    advance()


guarded("L/M", lm, echo=True)

# ================================================================ I


def inverse():
    """Inverse search's loud=True paths write nothing on a .tex, also after
    a forward press from it (so a 'last source' would have a target)."""
    fresh()
    DEFAULT[0] = ("", V.SyncProblem("exited with code 1", ""))
    press()
    advance()
    cleared = tex_line()
    mark = len(writes_on(tex))
    not_found()
    viewer._sync_missing_tool(loud=True)            # inverse_search_at
    before = set(threading.enumerate())
    viewer._run_inverse(viewer.doc_gen, 0, 10.0, 10.0)
    deliver(before)
    check("I inverse search writes no pdfpane_forward",
          cleared is None and len(writes_on(tex)) == mark
          and pdf_line() is not None, repr(writes_on(tex)[mark:]))
    advance()


guarded("I", inverse)

# ======================================== OP1-OP12: the .tex's menu row
#
# openinpdf rev 3 (~/.claude-scratch/pdfpane/openinpdf/design.md), section
# 13. The REAL command on every route; the menu in Sublime's measured order
# (open_menu, press(menu=...)). The revert that turns each row RED is in
# docs/PLAN.md's "Show this line in main.pdf".

import ntpath
import posixpath


class MenuTex(TexView):
    """A .tex whose points are lines: point = 100 * row + column, a window
    point (x, y) is row y // 20 and column x // 10, the caret on line 12."""

    def rowcol(self, p): return (p // 100, p % 100)
    def window_to_text(self, xy): return int(xy[1]) // 20 * 100 \
        + int(xy[0]) // 10
    def sel(self): return [sublime.Region(1100)]


MTEX = MenuTex(os.path.join(WORK, "menu.tex"), name="MTEX", vid=205)
WIN._views.append(MTEX)
MENU_AT = {"text_point": 405, "x": 900.0, "y": 990.0}    # line 5, col 6


def searched(source, **kwargs):
    """(line, column) of what one press asked the PDF to show, or None:
    Viewer.forward_search recorded, not run. `menu`: the event of a menu
    click, else run()'s own arguments."""
    asked = []
    viewer.forward_search = lambda path, line, column, **kw: asked.append(
        (line, column))
    try:
        fresh()
        WIN.focused = source
        menu = kwargs.pop("menu", None)
        before = set(threading.enumerate())
        if menu is not None:
            press(source, menu=menu)
        else:
            P.PdfPaneForwardSearchCommand(source).run(None, **kwargs)
            deliver(before)
    finally:
        del viewer.forward_search
    return asked[0] if asked else None


def op_point():
    got = searched(MTEX, menu=MENU_AT)
    check("OP1 a menu text_point decides line and column (caret and x/y "
          "elsewhere)", got == (5, 6), repr(got))
    got = searched(MTEX, menu={"x": 35.0, "y": 61.0})
    check("OP2 a menu event with x and y only: window_to_text", got == (4, 4),
          repr(got))
    got = (searched(MTEX, line=7, event=MENU_AT),
           searched(MTEX, event={"x": 35.0, "y": 61.0}),
           searched(MTEX))
    check("OP10 the order: line, then the event, then the caret",
          got == ((7, 1), (4, 4), (12, 1)), repr(got))
    got = searched(MTEX, event={"button": 1, "x": 35.0, "y": 61.0},
                   keep_focus=True)
    check("OP11 the gesture's shape (no in_menu, {button, x, y}): the "
          "clicked line", got == (4, 4), repr(got))


guarded("OP1/OP2/OP10/OP11", op_point)


def op3():
    fresh()
    minted = V._FORWARD.get(MTEX.id())
    WIN.focused = MTEX
    P.PdfPaneForwardSearchCommand(MTEX).run(None, in_menu=True)
    deliver(set())
    check("OP3 in_menu with no event: the shared line, no run, no press",
          BAR.showing == P.NO_POSITION and not RUNS
          and V._FORWARD.get(MTEX.id()) is minted,
          repr((BAR.showing, len(RUNS))))
    BAR.showing = ""
    del BAR.messages[:]


guarded("OP3", op3, echo=True)


@contextlib.contextmanager
def counted_stats():
    """Every os.stat in the block, by path (os.path.isfile, getmtime and
    the sidecar look all come through it)."""
    seen = []
    real_stat = os.stat

    def stat(path, *a, **k):
        seen.append(os.fspath(path) if not isinstance(path, int) else path)
        return real_stat(path, *a, **k)
    os.stat = stat
    try:
        yield seen
    finally:
        os.stat = real_stat


@contextlib.contextmanager
def real_resolution():
    """The menu's real PDF lookup: resolve_pdf and newest_sidecar."""
    fake = V.resolve_pdf
    V.resolve_pdf = REAL_RESOLVE
    V.synctex.newest_sidecar = REAL["newest_sidecar"]
    try:
        yield
    finally:
        V.resolve_pdf = fake


STATES = os.path.join(WORK, "states")
os.makedirs(STATES)
STEX = os.path.join(STATES, "main.tex")
SPDF = os.path.join(STATES, "main.pdf")
SIDE = os.path.join(STATES, "main.synctex.gz")


#: The set paths' refusals the probe cache can hold (renderer's trouble
#: entries: name, setting, written, line, kind): synctex_path refused, a
#: wsl_synctex_paths entry refused (the review's F1), synctex_path that
#: could not be started.
REFUSALS = {
    "refused": ("synctex", "synctex_path", "/nope", "refused", "refused"),
    "map refused": ("synctex", "wsl_synctex_paths' Ubuntu entry",
                    r"\\wsl$\Debian\usr\bin\synctex", "refused",
                    "refused"),
    "unstartable": ("synctex", "synctex_path", r"C:\x.exe", "unstartable",
                    "unstartable"),
}


def tool(state):
    """The probe cache for the PDF's place: present, absent, absent with
    one of REFUSALS, unknown."""
    with V._synctex_lock:
        V._synctex_probed = state != "unknown"
        V._synctex_spec = Spec() if state == "present" else None
        V._synctex_failed = None
        V._synctex_refused = REFUSALS.get(state)


def state_row(label, path, files, synctex=True, cache="present",
              expect=(False, None, False), rnw_key=None):
    """One opening of the menu on a .tex at `path` with `files` existing
    beside it: (enabled, caption, visible) as expected. Returns the
    opening's file-system calls (os.stat), its three methods only."""
    fresh()
    for name in (SPDF, SIDE):
        if os.path.exists(name):
            os.remove(name)
    for name in files:
        shutil.copyfile(PDF, name)
    V.settings().set("synctex", synctex)
    tool(cache)
    view = MenuTex(path, name="S", vid=206)
    with real_resolution(), counted_stats() as stats:
        got = open_menu(view, MENU_AT)
    ok = (got[0], got[2]) == (expect[0], expect[2]) and (
        expect[1] is None or got[1] == expect[1])
    check("OP4 %s" % label, ok, repr(got))
    V.settings().set("synctex", True)
    return stats


def op4():
    shown = "Show this line in main.pdf"
    stats = state_row("row 1, a .py: hidden", os.path.join(STATES, "a.py"),
                      [SPDF, SIDE])
    check("OP4 row 1, a .py: zero file-system calls across is_enabled, "
          "description, is_visible", stats == [], repr(stats))
    state_row("row 1, .rnw: hidden in the menu",
              os.path.join(STATES, "main.rnw"), [SPDF, SIDE])
    rnw = MenuTex(os.path.join(STATES, "main.rnw"), name="R", vid=209)
    check("OP4 .rnw: the key's gate still takes it",
          P.PdfPaneForwardSearchCommand(rnw).is_enabled() is True
          and P.PdfPaneForwardSearchCommand(rnw).is_visible() is True)
    stats = state_row("row 2, no file name: hidden", None, [SPDF, SIDE]) \
        + state_row("row 3, synctex off: hidden", STEX, [SPDF, SIDE],
                    synctex=False)
    check("OP4 rows 2-3: zero file-system calls", stats == [], repr(stats))
    # findpdf (Q5, supersedes "no PDF found: hidden"): before any look
    # the row is "a PDF…", enabled; its click opens the list.
    state_row("row 4 (findpdf CHOOSE), no PDF: 'a PDF…', enabled", STEX,
              [], expect=(True, "Show this line in a PDF\u2026", True))
    state_row("row 5, no sidecar: greyed", STEX, [SPDF],
              expect=(False, shown + " -- it has no SyncTeX data", True))
    state_row("row 6, tool absent, synctex_path refused: greyed", STEX,
              [SPDF, SIDE], cache="refused",
              expect=(False, shown + " -- synctex_path does not work", True))
    # F1: the row says the key's own words, whatever the refusal names.
    for cache, words in (
            ("map refused", "wsl_synctex_paths' Ubuntu entry does not work"),
            ("unstartable", "synctex_path could not be started")):
        state_row("row 6, %s: greyed with the key's words" % cache, STEX,
                  [SPDF, SIDE], cache=cache,
                  expect=(False, shown + " -- " + words, True))
        tool("present")

        def refused_so(cache=cache):
            not_found()
            with V._synctex_lock:
                V._synctex_refused = REFUSALS[cache]
        viewer._sync_told.discard("tool")
        answer_row("OP4 row 6, %s: the key's line, the same words" % cache,
                   refused_so, "PdfPane: " + words + " -- " + R.SEE_STATUS)
    state_row("row 7, tool absent: greyed", STEX, [SPDF, SIDE],
              cache="absent",
              expect=(False, shown + " -- synctex was not found", True))
    state_row("row 8, tool present: shown, enabled", STEX, [SPDF, SIDE],
              expect=(True, shown, True))
    state_row("row 8, tool unknown: shown, enabled", STEX, [SPDF, SIDE],
              cache="unknown", expect=(True, shown, True))
    tool("present")


guarded("OP4", op4)


def op4b():
    """M4: a candidate on a network share other than the .tex's own is not
    stat'ed and counts as absent; the .tex's own share is. Windows' rules
    for the call only (sys.platform), the candidates given."""
    fresh()
    real_candidates = V.synctex.pdf_candidates
    other = r"\\server\share\thesis\main.pdf"
    own = r"\\server\share\doc\main.pdf"
    platform = sys.platform
    # The captions by Windows' path rules too, as the locations are: under
    # posixpath a `\\server\share` name is a RELATIVE one, which relpath
    # joins to the process's working folder, so the caption depended on
    # where the probe ran (the landing gate's TMPDIR: "../../tmp.X/\\server
    # ..."). On Windows ntpath.relpath refuses another share (ValueError)
    # and menu_name gives the whole path -- what these rows expect.
    real_name = V.synctex.menu_name
    V.synctex.menu_name = lambda pdf, tex, pathmod=None: real_name(
        pdf, tex, ntpath)
    try:
        V.synctex.pdf_candidates = lambda *a, **k: [other]
        local = MenuTex(STEX, name="L", vid=207)
        local.settings().set("pdf_pane_pdf", other)
        sys.platform = "win32"
        with real_resolution(), counted_stats() as stats:
            got = open_menu(local, MENU_AT)
        sys.platform = platform
        # findpdf C2-3: an explicit target in another location is named,
        # enabled, and checked at the press -- still never stat'ed here.
        check("OP4b pdf_pane_pdf on \\\\server\\share from a local .tex: "
              "not stat'ed, the row names it, enabled",
              other not in stats and got == (
                  True, "Show this line in " + other, True),
              repr((stats, got)))
        V.synctex.pdf_candidates = lambda *a, **k: [own]
        shared = MenuTex(r"\\server\share\doc\main.tex", name="SH", vid=208)
        sys.platform = "win32"
        with real_resolution(), counted_stats() as stats:
            open_menu(shared, MENU_AT)
        sys.platform = platform
        check("OP4b the .tex's own share is stat'ed", own in stats,
              repr(stats))
        # F3: the skipped share ranks first and a local sibling exists:
        # the key would take the share, so the menu hides, never offering
        # the lower PDF.
        fresh()
        for name in (SPDF, SIDE):
            shutil.copyfile(PDF, name)
        V.synctex.pdf_candidates = lambda *a, **k: [other, SPDF]
        sys.platform = "win32"
        with real_resolution(), counted_stats() as stats:
            got = open_menu(local, MENU_AT)
        sys.platform = platform
        check("OP4b a skipped share ranked first, a local PDF below it: "
              "pdf_pane_pdf decides alone (C1), the share named, not "
              "stat'ed", got == (True, "Show this line in " + other, True)
              and other not in stats, repr((got, stats)))
        # The same, by %!TEX root (E2(a), findpdf F-7): the root's folder
        # on another share ranked above a local candidate that exists --
        # the share's PDF named, enabled, checked at the press, never
        # stat'ed at the opening (M4; F-9 declared: the key does not fall
        # to the local one).
        rooted = MenuTex(STEX, name="RT", vid=210)
        rooted.substr = lambda region: "% !TEX root = main.tex\n"
        rooted.size = lambda: 24
        with open(STEX, "w") as f:
            f.write("\\documentclass{article}\n")       # the root, local
        sys.platform = "win32"
        try:
            with real_resolution(), counted_stats() as stats:
                got = open_menu(rooted, MENU_AT)
        finally:
            sys.platform = platform
            os.remove(STEX)
        check("OP4b E2(a): a skipped share ranked first, a local PDF below "
              "it: the share named, enabled, not stat'ed",
              got == (True, "Show this line in " + other, True)
              and other not in stats, repr((got, stats)))
        # The re-check: a skipped share ranked BELOW a PDF found is passed
        # over -- the row shows that PDF, the share still not stat'ed.
        V.synctex.pdf_candidates = lambda *a, **k: [SPDF, other]
        sys.platform = "win32"
        with real_resolution(), counted_stats() as stats:
            got = open_menu(local, MENU_AT)
        sys.platform = platform
        check("OP4b a skipped share ranked below a local PDF: passed over, "
              "the row shows the local one",
              got == (True, "Show this line in main.pdf", True)
              and other not in stats, repr((got, stats)))
    finally:
        sys.platform = platform
        V.synctex.pdf_candidates = real_candidates
        V.synctex.menu_name = real_name


guarded("OP4b", op4b)


def op5():
    name = V.synctex.menu_name
    tex = r"C:\Users\x\thesis\main.tex"
    cases = [
        ("sibling", r"C:\Users\x\thesis\main.pdf", tex, "main.pdf"),
        ("build/", r"C:\Users\x\thesis\build\main.pdf", tex,
         "build/main.pdf"),
        ("../", r"C:\Users\x\main.pdf", tex, "../main.pdf"),
        ("two up", r"C:\Users\main.pdf", tex, "../../main.pdf"),
        ("three up: absolute", r"C:\main.pdf", tex, r"C:\main.pdf"),
        ("another drive", r"D:\out\main.pdf", tex, r"D:\out\main.pdf"),
        ("\\\\wsl$ against \\\\wsl.localhost",
         r"\\wsl$\Ubuntu\home\x\main.pdf",
         r"\\wsl.localhost\Ubuntu\home\x\main.tex",
         r"\\wsl$\Ubuntu\home\x\main.pdf"),
        ("another share", r"\\srv\docs\main.pdf", tex,
         r"\\srv\docs\main.pdf"),
    ]
    for label, pdf, source, want in cases:
        got = name(pdf, source, ntpath)
        check("OP5 %s: %s" % (label, want), got == want, repr(got))
    deep = (r"D:\a-long-folder-name\another-long-folder-name"
            r"\and-one-more-level\build\thesis-final.pdf")
    got = name(deep, tex, ntpath)
    check("OP5 the cap: drive, ellipsis, the leaf's folder and the leaf",
          got == u"D:\\\u2026\\build\\thesis-final.pdf"
          and len(got) <= 60, repr(got))
    leaf = "x" * 70 + ".pdf"
    got = name(r"D:\a\b\%s" % leaf, tex, ntpath)
    check("OP5 the leaf is never cut", got.endswith(leaf)
          and got.startswith(u"D:\\\u2026"), repr(got))
    got = name("/srv/elsewhere/deep/main.pdf", "/home/x/t/main.tex",
               posixpath)
    check("OP5 POSIX, outside the tree: absolute, never a bare leaf",
          got == "/srv/elsewhere/deep/main.pdf", repr(got))


guarded("OP5", op5)


def op6():
    fresh()
    NO_PDF[0] = True
    cmd = P.PdfPaneForwardSearchCommand(MTEX)
    got = (cmd.is_visible(), cmd.is_enabled(), cmd.description())
    NO_PDF[0] = False
    check("OP6 without in_menu the gate is unchanged: a .tex with no PDF "
          "is visible and enabled, no caption of ours", got == (True, True,
                                                              None),
          repr(got))


guarded("OP6", op6)


# OP7: the menu click's answers, character for character the key's.
guarded("OP7 A", lambda: answer_row("OP7 menu: success", ok, M["A"],
                                    menu=MENU_AT))
guarded("OP7 I1", lambda: answer_row("OP7 menu: not part of", untagged,
                                     M["I1"], menu=MENU_AT, printed=True))
guarded("OP7 J", lambda: answer_row("OP7 menu: nothing for the line", empty,
                                    M["J"], menu=MENU_AT, printed=True))


def op7_loading():
    fresh()
    gate = Gate(VIEW_OUT)
    ANSWERS.append(gate)
    layout = viewer.layout
    before = press(held=gate, menu=MENU_AT)
    viewer.layout = None
    try:
        gate.release()
        deliver(before)
        check("OP7 menu: the loading line, as the key's",
              tex_line() == M["NR"] and pdf_line() == M["NR"],
              repr((tex_line(), pdf_line())))
    finally:
        viewer.layout = layout
        advance()


guarded("OP7 NR", op7_loading)


def counting_states():
    calls = []
    real_state = P._menu_state

    def counted(view):
        calls.append(view)
        return real_state(view)
    P._menu_state = counted
    return calls, lambda: setattr(P, "_menu_state", real_state)


def op8():
    fresh()
    calls, undo = counting_states()
    try:
        P._MenuSlot.key = None
        cmd = P.PdfPaneForwardSearchCommand(tex)
        open_menu(tex, MENU_AT)
        at_opening = len(calls)
        enabled = cmd.is_enabled(event=MENU_AT, in_menu=True)
        named = P._MenuSlot.named
        before = set(threading.enumerate())
        cmd.run(None, event=MENU_AT, in_menu=True)
        deliver(before)
        check("OP8 one evaluation per opening, one at the click, none in "
              "run; the click's keeps `named`",
              at_opening == 1 and len(calls) == 2 and enabled
              and named == PDF and len(RUNS) == 1
              and tex_line() == M["A"],
              repr((at_opening, len(calls), named, len(RUNS))))
        advance()
        fresh()
        mark = len(calls)
        NO_PDF[0] = True            # a build moved the PDF away meanwhile
        got = open_menu(tex, MENU_AT)
        check("OP8 a second opening at the same pixel re-evaluates",
              len(calls) == mark + 1
              and got == (True, "Show this line in a PDF\u2026", True),
              repr(got))
    finally:
        NO_PDF[0] = False
        undo()


guarded("OP8", op8)


def op9():
    """The click's PDF is not the one the caption named: the 'menu showed'
    line, no jump, nothing minted."""
    fresh()
    other = copy_pdf("other.pdf")
    P._MenuSlot.key = None
    got = open_menu(tex, MENU_AT)
    ROUTE[tex.file_name()] = other          # the .tex's PDF changed
    minted = V._FORWARD.get(tex.id())
    y = pdf.y
    cmd = P.PdfPaneForwardSearchCommand(tex)
    if cmd.is_enabled(event=MENU_AT, in_menu=True):
        cmd.run(None, event=MENU_AT, in_menu=True)
    deliver(set())
    check("OP9 a different target: the 'menu showed' line, no jump",
          got[1] == "Show this line in %s" % V.synctex.menu_name(PDF, TEX)
          and BAR.showing == "PdfPane: the menu showed %s, but other.pdf "
          "is the PDF for a.tex now -- right-click again"
          % V.synctex.menu_name(PDF, TEX)
          and not RUNS and pdf.y == y
          and V._FORWARD.get(tex.id()) is minted,
          repr((got[1], BAR.showing, len(RUNS))))
    BAR.showing = ""
    del BAR.messages[:]


guarded("OP9", op9, echo=True)


def op9b():
    """A run on a key miss (a direct call with an event): the state once,
    run on a row-8 target; otherwise the key's path, whose lines answer."""
    fresh()
    calls, undo = counting_states()
    try:
        P._MenuSlot.key = None
        before = set(threading.enumerate())
        P.PdfPaneForwardSearchCommand(tex).run(None, event=MENU_AT,
                                               in_menu=True)
        deliver(before)
        check("OP9b key miss, row 8: one evaluation, the search runs",
              len(calls) == 1 and len(RUNS) == 1 and tex_line() == M["A"],
              repr((len(calls), len(RUNS), tex_line())))
        advance()
        fresh()
        no_sidecar()
        P._MenuSlot.key = None
        before = set(threading.enumerate())
        P.PdfPaneForwardSearchCommand(tex).run(None, event=MENU_AT,
                                               in_menu=True)
        deliver(before)
        check("OP9b key miss, row 5: the key's path answers",
              tex_line() == M["F"], repr(tex_line()))
        advance()
    finally:
        undo()


guarded("OP9b", op9b)


# ======================================= FX1: the jump's argument (findpdf)
#
# Design findpdf rev 3.1, 4.4 (X-DOTDOT, case aliases): the real command,
# the real worker, the real synctex 1.5 on PDFs pdflatex builds here, in
# folders whose names have spaces. A `\input{../shared/s}` file and a case
# alias land; a file not in the data still says "is not part of". The
# revert (`_run_forward` always passing to_tool(tex)) turns the first two
# red.

import shutil as _shutil
import subprocess as _subprocess


def _latex(folder, body, files):
    os.makedirs(folder, exist_ok=True)
    for name, text in files.items():
        path = os.path.join(folder, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
    with open(os.path.join(folder, "main.tex"), "w") as f:
        f.write("\\documentclass{article}\n\\begin{document}\n%s\n"
                "\\end{document}\n" % body)
    _subprocess.run(["pdflatex", "-synctex=1", "-interaction=nonstopmode",
                     "main.tex"], cwd=folder, stdout=_subprocess.DEVNULL,
                    stderr=_subprocess.DEVNULL, timeout=120)
    return os.path.join(folder, "main.pdf")


def fx1():
    if not _shutil.which("pdflatex") or not _shutil.which("synctex"):
        check("FX1 NOT RUN: pdflatex and synctex are needed", False)
        return
    three = "\\newpage A.\\newpage B."
    rel = _latex(os.path.join(WORK, "fx rel", "doc"),
                 "Main.\n\\input{../shared/s}\n" + three,
                 {"../shared/s.tex": "Shared text.\n"})
    alias = _latex(os.path.join(WORK, "fx case"),
                   "Main.\n\\input{chapters/Ch1}\n" + three,
                   {"chapters/Ch1.tex": "Chapter one.\n"})
    rel_view, _rel = make_pdf(rel, "REL", 811)
    alias_view, _alias = make_pdf(alias, "ALIAS", 812)
    s_tex = TexView(os.path.join(WORK, "fx rel", "shared", "s.tex"), row=0,
                    name="S", vid=813)
    ch1 = TexView(os.path.join(WORK, "fx case", "chapters", "ch1.tex"),
                  row=0, name="CH1", vid=814)
    other = TexView(os.path.join(WORK, "fx rel", "doc", "nowhere.tex"),
                    row=0, name="NOWHERE", vid=815)
    for view in (s_tex, ch1, other):
        WIN._views.append(view)
    names = V.synctex.savenet.names_the_pdf

    def folding(a, b, path=os.path, **kw):
        # A folding file system's answer for two spellings that differ
        # only in case: one file (names_the_pdf's "same file").
        if a == b:
            return "exact"
        return "same file" if a.casefold() == b.casefold() else "not"
    try:
        fresh()
        real()
        ROUTE[s_tex._path] = rel
        press(s_tex)
        check("FX1 ../shared/s.tex lands (its literal Input)",
              tex_line(s_tex) == "PdfPane: s.tex:1 is on page 1",
              repr(tex_line(s_tex)))
        advance()
        fresh()
        real()
        ROUTE[ch1._path] = alias
        V.synctex.savenet.names_the_pdf = folding
        press(ch1)
        V.synctex.savenet.names_the_pdf = names
        check("FX1 Ch1 lands on a folding model (the alias' literal)",
              tex_line(ch1) == "PdfPane: ch1.tex:1 is on page 1",
              repr(tex_line(ch1)))
        advance()
        fresh()
        real()
        ROUTE[other._path] = rel
        press(other)
        check("FX1 a file not in the data still says 'is not part of'",
              tex_line(other) == "PdfPane: nowhere.tex is not part of "
              "main.pdf -- is this the right PDF?", repr(tex_line(other)))
        advance()
    finally:
        V.synctex.savenet.names_the_pdf = names
        for view in (rel_view, alias_view):
            PDFS.pop(os.path.abspath(V.for_view(view).path), None) \
                if V.for_view(view) else None


guarded("FX1", fx1)


# ================================================================ R (last)


def r():
    """The stop: two standing lines, one pending press, one invalid view;
    V.shutdown() erases the two, raises nothing, nothing after it."""
    fresh()
    ra = TexView(os.path.join(WORK, "ra.tex"), name="Ra", vid=801)
    rb = TexView(os.path.join(WORK, "rb.tex"), name="Rb", vid=802)
    rc = TexView(os.path.join(WORK, "rc.tex"), name="Rc", vid=803)
    rd = TexView(os.path.join(WORK, "rd.tex"), name="Rd", vid=804)
    DEFAULT[0] = (VIEW_EMPTY, None)
    press(ra)
    press(rb)
    press(rc)
    rc.valid = False                        # its line, on an invalid view
    gate = Gate(VIEW_EMPTY)
    ANSWERS.append(gate)
    before = press(rd, held=gate)           # pending: gen None
    standing = (tex_line(ra), tex_line(rb), V._FORWARD[rd.id()][2])
    check("R before: Ra and Rb stand, Rd pending",
          standing[0] is not None and standing[1] is not None
          and standing[2] is None, repr(standing))
    mark = len(WRITES)
    raised = None
    try:
        V.shutdown()
    except Exception as e:
        traceback.print_exc()
        raised = e
    at_stop = (tex_line(ra), tex_line(rb))
    erased_rc = writes_on(rc, "erase_status")
    gate.release()
    try:
        deliver(before)
        advance()
    except Exception as e:
        traceback.print_exc()
        raised = raised or e
    after = [w for w in WRITES[mark:] if w[2] == KEY and w[0] == "set_status"]
    check("R at the shutdown call: both standing lines erased",
          at_stop == (None, None), repr(at_stop))
    check("R nothing raised, nothing written after it, _FORWARD empty, no "
          "erase on the invalid view",
          raised is None and not after and V._FORWARD == {}
          and not erased_rc and tex_line(rd) is None,
          "raised %r after %r forward %r" % (raised, after, V._FORWARD))


guarded("R", r, echo=True)

shutil.rmtree(WORK, ignore_errors=True)
print()
if FAIL:
    print("FAILED: %r" % FAIL)
    sys.exit(1)
print("all passed")

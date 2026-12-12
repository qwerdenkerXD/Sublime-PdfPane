"""The tool map's information boxes and bar lines (design rev 10.1, build-
order step 5: ~/.claude-scratch/pdfpane/tool-map/design.md and the revs it
keeps -- R-AUTO's boxes, R-TEXT, R-BOX, the note). Rows T5''' (the box at
every load route), T37 and T51 (once per location and tool, the note), T38
and T50 (when a box shows: in front, Sublime the foreground program, no
modal out; the retries), T48 (b': never noted), T56 (WSL unavailable: b,
noted), T41 (a wrong entry named), T26'' (nothing written to the settings),
T7'' (no Cancel), B4'' and B7'' (through pdfpane_modal, noted before it
shows), T49 (off Windows: none) and (c)'s status line. The texts' words are
tests/test_renderer.py's TestToolTexts.

The fake Sublime is matches_probe's, as toolmap_probe's: a file named
"deb-..." lies inside WSL's Debian, anything else on Windows' own side;
a lookup is viewer.resolve, answered per location with a fake backend and
the verdicts R-AUTO's row gives. Windows is sys.platform "win32" around
each landing; the foreground test's user32 is a stand-in, and the box is
the stub's message_dialog, recorded.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 notice_probe.py
"""
import contextlib
import ctypes
import io
import json
import os
import shutil
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
_src = open(os.path.join(HERE, "matches_probe.py")).read()
_src = _src[:_src.index('@row("L1")')]
sys.argv[1:] = []                       # matches_probe's ONLY: none
exec(compile(_src, "matches_probe_head", "exec"))

FAIL = []
FakeWindow.project_data = lambda self: None


def check(label, ok, detail=""):
    print("%-72s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


def wait(until, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        sublime.drain()
        if until():
            return True
        time.sleep(0.005)
    sublime.drain()
    return until()


@contextlib.contextmanager
def windows():
    real = sys.platform
    sys.platform = "win32"
    try:
        yield
    finally:
        sys.platform = real


def spec(name, argv, mode, version):
    return R.ToolSpec(name, argv, mode, version)


class Mutool(GeometryBackend):
    """A mutool backend: the Windows one, or a WSL distribution's."""

    def __init__(self, argv, mode, version="mutool 1.28.5"):
        GeometryBackend.__init__(self, n=6)
        self.mode = mode
        self.tools = {"mutool": spec("mutool", argv, mode, version)}


class Poppler(GeometryBackend):
    name = "poppler"
    supports_stext = False
    supports_links = False
    supports_annotations = False
    supports_outline = False
    supports_invert = False

    def __init__(self):
        GeometryBackend.__init__(self, n=6)
        self.mode = "native"
        self.tools = {"pdftoppm": spec(
            "pdftoppm", ["C:\\Poppler\\bin\\pdftoppm.exe"], "native",
            "pdftoppm 24.02.0")}


#: The palette command the texts name (a literal here, so the probe runs
#: -- and fails row by row -- where the texts do not exist yet).
CHOOSE = "PdfPane: Choose the tools\u2026"
NOTICES_FILE = getattr(V, "NOTICES_FILE", "notices.json")
WIN = Mutool(["mutool"], "native")
UBUNTU = Mutool(R.wsl_argv("Ubuntu-24.04", "/usr/bin/mutool"), "wsl",
                "mutool 1.23.10")
DEBIAN = Mutool(R.wsl_argv("Debian", "/usr/bin/mutool"), "wsl",
                "mutool 1.23.10")
POPPLER = Poppler()
ABSENT_DEB = ("Debian", "mutool", R.ABSENT, "", "")
ABSENT_WIN = ("Windows", "mutool", R.ABSENT, "", "")
FOUND_WIN = ("Windows", "mutool", R.FOUND, "", "")
FOUND_UBU = ("Ubuntu-24.04", "mutool", R.FOUND, "", "")
NODISTRO = ("Windows Subsystem for Linux has no installed distributions "
            "(WSL_E_DEFAULT_DISTRO_NOT_FOUND)")
UNAVAILABLE = (R.DEFAULT_DISTRO, "mutool", R.UNAVAILABLE, NODISTRO, "")
TIMED_OUT = (R.DEFAULT_DISTRO, "mutool", R.FAILED,
             "PdfPane stopped its probe after 10 s", "")
POPPLER_FOUND = ("Windows", "pdftoppm", R.FOUND, "", "")
WRONG = ("Debian", "mutool", R.ENTRY_WRONG,
         "wsl_mutool_paths' Debian entry is set to '/opt/x/mutool', which "
         "does not run as mutool. Fix or clear that setting (%s)."
         % CHOOSE, "wsl_mutool_paths' Debian entry")


def fake_location(path):
    if os.path.basename(path or "").startswith("deb-"):
        return "debian", "Debian"
    return R.NATIVE, ""


class Lookups:
    """renderer.resolve, faked: each location's (backend, verdicts)."""

    def __init__(self):
        self.answers = {}
        self.runs = []

    def __call__(self, plan):
        distro = plan.get("distro")
        self.runs.append(distro)
        backend, verdicts = self.answers.get(distro, (None, []))
        return R.Resolution(backend, None if backend else "none", [],
                            list(verdicts))


LOOKUPS = Lookups()
R.location = fake_location
V.resolve = LOOKUPS

#: The boxes shown: (text, inside a pdfpane_modal about this buffer, the
#: note file's keys at that moment).
BOXES = []
OTHER_DIALOGS = []


def message_dialog(text):
    inside = V.declined.in_our_modal(sys._getframe(1))
    BOXES.append((text, inside[1] if inside else None, note_file()))


sublime.message_dialog = message_dialog
sublime.ok_cancel_dialog = lambda *a, **k: OTHER_DIALOGS.append(a) or True
sublime.yes_no_cancel_dialog = lambda *a, **k: OTHER_DIALOGS.append(a) or 0


class FakeUser32:
    """GetForegroundWindow / GetWindowThreadProcessId: the foreground
    window's process through the out-parameter, the return value a thread
    id (F7)."""
    SUBLIME = 4100

    def __init__(self):
        self.pid = self.SUBLIME
        self.thread = 977
        self.calls = 0

    def GetForegroundWindow(self):
        return 0x1234

    def GetWindowThreadProcessId(self, hwnd, ref):
        self.calls += 1
        ref._obj.value = self.pid
        return self.thread


USER32 = FakeUser32()


def note_file():
    path = V._cache_file(NOTICES_FILE)
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def fresh_world(answers, note=True):
    """No Viewer, no location looked up but this system's; `answers` per
    location (None: this system's); no box shown or pending; with `note`
    False the note file is kept (a restart)."""
    for v in list(V.VIEWERS.values()):
        try:
            v.close()
        except Exception:
            pass
    V.VIEWERS.clear()
    V._tried.clear()
    V._carried.clear()
    V._tried_before.clear()
    V._viewed_before.clear()
    V.CLOSED.clear()
    sublime._windows[:] = []
    sublime._made[:] = []
    sublime._pending[:] = []
    del sublime._delayed[:]
    V._ticking = False
    V._LOCATIONS.clear()
    LOOKUPS.answers = dict(answers)
    LOOKUPS.runs[:] = []
    native, verdicts = answers.get(None, (None, []))
    V._backend, V._backend_error = native, None if native else "none here"
    V._verdicts = tuple(tuple(v) for v in verdicts)
    V._discovery_started, V._discovery_key = True, None
    V._share, V._cross_distro = None, None
    for name in ("_BOX_PENDING", "_NOTED", "_USER32", "_SUBLIME_PID"):
        if not hasattr(V, name):
            setattr(V, name, [])
    V._BOX_PENDING[:] = []
    V._NOTED[:] = []
    getattr(V, "_SAID_THIS_SESSION", set()).clear()
    if note:
        try:
            os.remove(V._cache_file(NOTICES_FILE))
        except OSError:
            pass
    V._USER32[:] = [(ctypes, USER32)]
    V._SUBLIME_PID[:] = [FakeUser32.SUBLIME]
    USER32.pid = FakeUser32.SUBLIME
    USER32.calls = 0
    BOXES[:] = []
    OTHER_DIALOGS[:] = []


def window_of(names, front):
    window = FakeWindow()
    views = {}
    for name in names:
        view, _path = pdf_view(name)
        window.add(view, select=(name == front))
        views[name] = view
    sublime._made[:] = []
    if front is not None:
        window._front = views[front]
        window._focused = views[front]
    if window in sublime._windows:
        sublime._windows.remove(window)
    sublime._windows.insert(0, window)      # the active window
    return window, views


def loaded(view):
    v = V.for_view(view)
    return v is not None and v.layout is not None


def open_tab(view):
    """attach, as an open does, its location looked up at this need."""
    path = view.settings().get("pdf_pane_path")
    done = []
    V.with_backend_for(path, lambda: done.append(V.attach(view)))
    wait(lambda: loaded(view))
    sublime.drain()
    sublime.drain()


def a1(pdf, version="1.28.5"):
    return (
        "%s is inside WSL's Debian. PdfPane found no mutool on Debian's PATH "
        "(as `wsl -e` sees it), so it opened the PDF with the Windows mutool "
        "(%s).\n\nSmall PDFs save as fast with it (0.2 s for a 70-page PDF). "
        "Large ones save slower, because their saves cross the WSL bridge and "
        "Sublime waits for them: 2.3 s for a 1,300-page, 10 MB PDF, 5.4 s for "
        "a 50 MB one, 10 s for a 20,000-page one. Reading is about as fast "
        "for short PDFs, but slows as the page count grows: very long ones "
        "(many thousands of pages) wait several seconds for each new page "
        "and word copy, longer for the first page, and a search can take "
        "many minutes while PdfPane reads the whole PDF's text."
        "\n\nInstall mutool inside Debian (see PdfPane's README), then "
        "restart Sublime. To choose another mutool: PdfPane: Choose the "
        "tools\u2026." % (pdf, version))


A1_BAR = "%s: Windows mutool (no mutool in Debian; slower saves of large PDFs)"
DEB_A1 = {None: (WIN, []), "Debian": (WIN, [ABSENT_DEB, FOUND_WIN])}
settings = V.settings()


# =================================================================== T5'''
fresh_world(DEB_A1)
window, views = window_of(["deb-a.pdf", "deb-b.pdf"], "deb-a.pdf")
with windows():
    open_tab(views["deb-a.pdf"])
    first = list(BOXES)
    # The second tab in front at its landing: only the note keeps its box.
    window._front = window._focused = views["deb-b.pdf"]
    open_tab(views["deb-b.pdf"])
noted = note_file()
check("T5''' a Debian PDF opened with the Windows mutool: one box at its "
      "landing, the a1 text, through pdfpane_modal about its buffer",
      len(first) == 1 and first[0][0] == a1("deb-a.pdf")
      and first[0][1] == views["deb-a.pdf"].buffer_id(), repr(first))
check("T37 a second Debian PDF: no box (one per location and tool)",
      len(BOXES) == 1, repr(BOXES[1:]))
bars = [V.for_view(views[n]).backend_note() for n in ("deb-a.pdf",
                                                      "deb-b.pdf")]
check("T37 the bar line on both tabs, each its own",
      bars == [(A1_BAR % "deb-a.pdf",), (A1_BAR % "deb-b.pdf",)], repr(bars))
check("B7'' the note is written before the box shows (a plugin reload with "
      "it up does not show it again)",
      first and first[0][2] is not None and len(first[0][2]) == 1
      and noted == first[0][2], repr((first[:1], noted)))
check("T7'' the box is OK-only: a message_dialog, no ok_cancel or "
      "yes_no_cancel dialog", len(first) == 1 and OTHER_DIALOGS == [],
      repr((len(first), OTHER_DIALOGS)))
with windows():
    V.for_view(views["deb-a.pdf"]).reload()
    wait(lambda: loaded(views["deb-a.pdf"]))
    sublime.drain()
check("T37 PdfPane: Reload shows none", len(BOXES) == 1, repr(BOXES[1:]))
check("T26'' the box shown, nothing is written to the settings",
      len(first) == 1 and all(settings.get(k) is None for k in (
          "mutool_path", "wsl_mutool_paths", "backend")),
      repr([settings.get(k) for k in ("mutool_path", "wsl_mutool_paths")]))


def one_route(route):
    """A fresh note, the route's landing: the boxes shown."""
    fresh_world(DEB_A1)
    window, views = window_of(["deb-r.pdf", "c.pdf"], "deb-r.pdf")
    view = views["deb-r.pdf"]
    with windows():
        route(window, view)
        wait(lambda: loaded(view) or BOXES, 3)
        sublime.drain()
        sublime.drain()
    return [text for text, _about, _note in BOXES]


def via_rebuild(window, view):
    V.rebuild_views()


def via_wake(window, view):
    window._front = window._focused = None
    window.selected[0] = set()
    V.rebuild_views()
    sublime.drain()
    if not getattr(V.for_view(view), "asleep", None):
        raise RuntimeError("the hidden tab did not sleep: no wake to test")
    window._front = window._focused = view
    window.selected[0] = {view.id()}
    V.for_view(view).wake("activated", by_him=True)


def via_heir(window, view):
    heir = view.clone()
    window.add(heir, 0, True)
    window._front = window._focused = heir
    V._give_keys(heir, view.settings().get("pdf_pane_path"),
                 view.settings(), None)
    V.with_backend_for(view.settings().get("pdf_pane_path"), lambda: None)
    wait(lambda: V.answered(V.location_named("debian")))
    V.finish_hand_over(heir, None)


for label, route in (("a restart (rebuild_views)", via_rebuild),
                     ("a wake (an asleep tab activated)", via_wake),
                     ("a hand-over's heir", via_heir)):
    shown = one_route(route)
    check("T5''' the box through %s" % label,
          shown == [a1("deb-r.pdf")], repr(shown))


# ============================================================ T37, T51
fresh_world(DEB_A1)
window, views = window_of(["deb-n.pdf"], "deb-n.pdf")
which = shutil.which
shutil.which = lambda name, *a, **k: "C:\\Tools\\mupdf\\mutool.exe" \
    if name == "mutool" else which(name, *a, **k)
try:
    with windows():
        open_tab(views["deb-n.pdf"])
finally:
    shutil.which = which
key = (note_file() or [[None] * 4])[0]
check("T51 the note's key: the location, the kind, the PATH tool as "
      "Sublime's PATH resolves it (never the bare name), its version, the "
      "verdicts",
      key[:4] == ["debian", "a1", "C:\\Tools\\mupdf\\mutool.exe",
                  "mutool 1.28.5"]
      and key[4:] == [["Debian", "absent", "", ""], ["Windows", "found", "",
                                                       ""]], repr(key))


def landing_boxes(answers, note=False, name="deb-k.pdf"):
    """A restart: the note file kept (unless `note`), the session's sets
    new; one tab of `name` opened; the boxes it showed."""
    fresh_world(answers, note=note)
    window, views = window_of([name], name)
    with windows():
        open_tab(views[name])
    return [text for text, _about, _n in BOXES], views[name]


fresh_world(DEB_A1)
shown_a, _ = landing_boxes(DEB_A1, note=True)
newer = Mutool(["mutool"], "native", "mutool 1.29.0")
shown_b, _ = landing_boxes({None: (newer, []),
                            "Debian": (newer, [ABSENT_DEB, FOUND_WIN])})
shown_a2, view = landing_boxes(DEB_A1)
kept_bar = V.for_view(view).backend_note()
check("T37 after a restart with the note kept: no box, the bar line",
      shown_a2 == [] and kept_bar == (A1_BAR % "deb-k.pdf",), repr(kept_bar))
check("T37 a changed tool for the location (another version) shows one "
      "again; A -> B -> A shows A once and B once",
      shown_a == [a1("deb-k.pdf")] and shown_b == [a1("deb-k.pdf", "1.29.0")]
      and shown_a2 == [], repr((shown_a, shown_b, shown_a2)))
try:
    os.remove(V._cache_file(NOTICES_FILE))
except OSError:
    pass
check("T37 a lost note file shows one again",
      landing_boxes(DEB_A1)[0] == [a1("deb-k.pdf")])

# An unwritable cache folder: one console line, no raise, the session holds.
fresh_world(DEB_A1)
folder = os.path.dirname(V._cache_file(NOTICES_FILE))
blocked = folder + ".kept"
os.makedirs(folder, exist_ok=True)
os.rename(folder, blocked)
with open(folder, "w") as f:
    f.write("not a folder")
said = io.StringIO()
try:
    window, views = window_of(["deb-u.pdf", "deb-v.pdf"], "deb-u.pdf")
    with windows(), contextlib.redirect_stdout(said):
        open_tab(views["deb-u.pdf"])
        window._front = window._focused = views["deb-v.pdf"]
        open_tab(views["deb-v.pdf"])
        raised = None
finally:
    os.remove(folder)
    os.rename(blocked, folder)
check("T51 an unwritable cache folder: the box once, one console line, no "
      "raise; the session's set holds",
      len(BOXES) == 1 and said.getvalue().count("could not be written") == 1,
      repr((len(BOXES), said.getvalue()[-300:])))


# ============================================================ T38, T50
fresh_world(DEB_A1)
window, views = window_of(["deb-f.pdf", "c.pdf"], "c.pdf")
with windows():
    open_tab(views["deb-f.pdf"])
    hidden = list(BOXES)
    window._front = window._focused = views["deb-f.pdf"]
    V.activated(views["deb-f.pdf"])
    sublime.drain()
check("T38 not in front: no box; its activation brings it",
      hidden == [] and len(BOXES) == 1, repr((hidden, BOXES)))

fresh_world(DEB_A1)
window, views = window_of(["deb-g.pdf"], "deb-g.pdf")
USER32.pid = 999                        # another program in front
with windows():
    open_tab(views["deb-g.pdf"])
    behind = list(BOXES)
    asked = USER32.calls
    V._tick()
    sublime.drain()
    still = list(BOXES)
    ticks_ask = USER32.calls - asked
    USER32.pid = FakeUser32.SUBLIME     # he comes back to Sublime
    V._tick()
    sublime.drain()
check("T38 Sublime not the foreground program: no box; each tick looks once "
      "while one is pending; the tick after his return shows it (startup, "
      "once Sublime is in front)",
      behind == [] and still == [] and ticks_ask == 1 and len(BOXES) == 1,
      repr((behind, still, ticks_ask, len(BOXES))))
calls = USER32.calls
with windows():
    V._tick()
    sublime.drain()
check("T38 no box pending (the one shown): the tick makes no foreground call",
      len(BOXES) == 1 and USER32.calls == calls, repr(USER32.calls - calls))

fresh_world(DEB_A1)
window, views = window_of(["deb-o.pdf"], "deb-o.pdf")
USER32.pid = 999
USER32.thread = FakeUser32.SUBLIME      # the RETURN value is a thread id
with windows():
    open_tab(views["deb-o.pdf"])
    behind = list(BOXES)
    USER32.thread = 977
    USER32.pid = FakeUser32.SUBLIME
    V._tick()
    sublime.drain()
check("T50 (F7) the foreground test reads the out-parameter: a thread id "
      "equal to Sublime's pid does not pass; Sublime's pid there does",
      behind == [] and len(BOXES) == 1, repr((behind, BOXES)))

fresh_world(DEB_A1)
window, views = window_of(["deb-m.pdf"], "deb-m.pdf")
inside = []
with windows():
    V.pdfpane_modal(views["deb-m.pdf"].buffer_id(), lambda: (
        open_tab(views["deb-m.pdf"]), inside.append(list(BOXES))))
    sublime.drain()
check("T38 (F10) a PdfPane modal out: no box under it; its release shows it",
      inside == [[]] and len(BOXES) == 1, repr((inside, BOXES)))

fresh_world(DEB_A1)
window, views = window_of(["deb-s.pdf"], None)
tab = views["deb-s.pdf"]
clone = tab.clone()
window.add(clone, 0, True)
window._front = window._focused = clone
with windows():
    open_tab(tab)
check("T50 (F11) a clone of the buffer in front counts as the tab in front",
      len(BOXES) == 1 and BOXES[0][1] == tab.buffer_id(), repr(BOXES))

fresh_world(DEB_A1)
window, views = window_of(["deb-p.pdf", "c.pdf"], "c.pdf")
with windows():
    open_tab(views["deb-p.pdf"])
    pending = list(V._BOX_PENDING)
    # His palette pick, or a settings edit: Debian answers another tool.
    V._publish_for(V.location_named("debian"), DEBIAN, None,
                   resolution=R.Resolution(DEBIAN, None, [], [
                       ("Debian", "mutool", R.FOUND, "", "")]))
    window._front = window._focused = views["deb-p.pdf"]
    V.activated(views["deb-p.pdf"])
    sublime.drain()
check("T50 (F8) a deferred box is dropped once the location answers another "
      "tool", len(pending) == 1 and BOXES == [] and V._BOX_PENDING == [],
      repr((pending, BOXES)))


# ============================================================ T48, T56, a2
B_PRIME = (
    "c-b.pdf opened view only, with Poppler, for now. No mutool on the PATH "
    "Sublime started with; WSL's default distribution could not be asked: "
    "PdfPane stopped its probe after 10 s. Restart Sublime to ask again.\n\n"
    "To choose a mutool PdfPane did not find: PdfPane: Choose the tools"
    "\u2026.")
FAILED_ROW = {None: (POPPLER, [ABSENT_WIN, TIMED_OUT, POPPLER_FOUND])}
shown, view = landing_boxes(FAILED_ROW, note=True, name="c-b.pdf")
bar = V.for_view(view).backend_note()
check("T48 b': Windows absent, WSL's default distribution failed, a Windows "
      "Poppler: Poppler, box b' with the words, restart Sublime to ask again",
      shown == [B_PRIME], repr(shown))
check("T48 b''s bar line: for now, restart Sublime to ask again",
      bar == ("c-b.pdf: view only (Poppler) for now -- no mutool on the PATH "
              "Sublime started with; WSL's default distribution could not be "
              "asked -- restart Sublime to ask again",), repr(bar))
check("T48 b' is never noted (shown, the note file empty)",
      shown == [B_PRIME] and note_file() in (None, []), repr(note_file()))
again = []
window = sublime._windows[0]
other, _p = pdf_view("c-b2.pdf")
window.add(other, select=True)
window._front = window._focused = other
with windows():
    open_tab(other)
check("T48 b' once per session: another tab of the location shows none",
      len(BOXES) == 1, repr(BOXES[1:]))
check("T48 ... and after a restart (never noted) it shows again",
      landing_boxes(FAILED_ROW, name="c-b.pdf")[0] == [B_PRIME])

B_TEXT = (
    "c-w.pdf opened view only, with Poppler. No mutool on the PATH Sublime "
    "started with; WSL could not run it: %s.\n\nWithout mutool PdfPane "
    "cannot do searching, links, annotations, the outline, the scheme, "
    "readable and invert appearances, SyncTeX, and cannot make or save "
    "marks.\n\nInstall mutool for Windows (see PdfPane's README), then "
    "restart Sublime. To choose a mutool PdfPane did not find: PdfPane: "
    "Choose the tools\u2026." % NODISTRO)
UNAVAILABLE_ROW = {None: (POPPLER, [ABSENT_WIN, UNAVAILABLE, POPPLER_FOUND])}
shown, view = landing_boxes(UNAVAILABLE_ROW, note=True, name="c-w.pdf")
check("T56 WSL unavailable (no distribution): box b, noted, the Windows "
      "remedy only",
      shown == [B_TEXT] and len(note_file() or []) == 1
      and landing_boxes(UNAVAILABLE_ROW, name="c-w.pdf")[0] == [],
      repr(shown))

A2_TEXT = (
    "c-2.pdf is on Windows. PdfPane found no mutool on the PATH Sublime "
    "started with, so it opened the PDF with Ubuntu-24.04's mutool (1.23.10), "
    "WSL's default distribution.\n\nEach save copies the PDF into WSL and "
    "back, and Sublime waits for it: about 1 s for a 50 MB PDF and 4 s for "
    "200 MB (measured 2026-12-08). Short PDFs read quickly, but reading "
    "slows as the page count grows: very long ones (many thousands of pages) "
    "wait several seconds for each new page and word copy, longer for the "
    "first page, and a search can take many minutes while PdfPane reads the "
    "whole PDF's text.\n\nInstall mutool for "
    "Windows (see PdfPane's README), then restart Sublime. To choose another "
    "mutool: PdfPane: Choose the tools\u2026.")
shown, view = landing_boxes({None: (UBUNTU, [ABSENT_WIN, FOUND_UBU])},
                            note=True, name="c-2.pdf")
check("T26'' a Windows PDF with WSL's default distribution's mutool: box a2",
      shown == [A2_TEXT], repr(shown))
check("T26'' a2's bar line", V.for_view(view).backend_note() == (
    "c-2.pdf: Ubuntu-24.04's mutool (no mutool on the PATH Sublime started "
    "with; slower saves of large PDFs)",), repr(V.for_view(view)
                                                .backend_note()))


# ===================================================================== T41
WRONG_ROW = {None: (WIN, []), "Debian": (WIN, [WRONG, FOUND_WIN])}
shown, view = landing_boxes(WRONG_ROW, note=True, name="deb-w.pdf")
first = shown[0].split("\n\n")[0] if shown else ""
check("T41 a wrong entry: the box's first paragraph names the entry, its "
      "value and why; the remedy fixes it",
      first == "deb-w.pdf is inside WSL's Debian. wsl_mutool_paths' Debian "
      "entry is set to '/opt/x/mutool', which does not run as mutool, so "
      "PdfPane opened the PDF with the Windows mutool (1.28.5)."
      and shown[0].endswith("\n\nFix or clear wsl_mutool_paths' Debian entry "
                            "(PdfPane: Choose the tools\u2026)."),
      repr(shown))
check("T41 ... and the bar line names it",
      V.for_view(view).backend_note() == (
          "deb-w.pdf: Windows mutool (wsl_mutool_paths' Debian entry does "
          "not work; slower saves of large PDFs)",),
      repr(V.for_view(view).backend_note()))


# ===================================================================== T49
fresh_world(DEB_A1)
window, views = window_of(["deb-l.pdf"], "deb-l.pdf")
open_tab(views["deb-l.pdf"])
check("T49 off Windows: no box, the bar master's, no note",
      BOXES == [] and V.for_view(views["deb-l.pdf"]).backend_note() == ()
      and note_file() is None and USER32.calls == 0,
      repr((BOXES, V.for_view(views["deb-l.pdf"]).backend_note())))
fresh_world({None: (POPPLER, [ABSENT_WIN, POPPLER_FOUND])})
window, views = window_of(["c-l.pdf"], "c-l.pdf")
open_tab(views["c-l.pdf"])
check("T49 off Windows a Poppler tab keeps master's note",
      V.for_view(views["c-l.pdf"]).backend_note() == ("view only (poppler)",)
      and BOXES == [], repr(V.for_view(views["c-l.pdf"]).backend_note()))
shown, view = landing_boxes({None: (POPPLER, [
    ("Windows", "pdftoppm", R.FOUND, "", "")])}, note=True, name="c-q.pdf")
control, view = landing_boxes({None: (POPPLER, [ABSENT_WIN, POPPLER_FOUND])},
                              note=True, name="c-q.pdf")
check("T20'' (f) \"backend\": \"poppler\" (no mutool looked for): no box; "
      "the same Poppler after a mutool lookup: box b",
      shown == [] and len(control) == 1, repr((shown, control)))


# ================================================ the review's F6 rows
# The merge: another process's note, written after this one read the file,
# survives this one's next note.
MIXED = {None: (POPPLER, [ABSENT_WIN, UNAVAILABLE, POPPLER_FOUND]),
         "Debian": (WIN, [ABSENT_DEB, FOUND_WIN])}
fresh_world(MIXED)
window, views = window_of(["deb-x.pdf", "c-x.pdf"], "deb-x.pdf")
OTHER = ["arch", "a1", "C:\\other\\mutool.exe", "mutool 1.28.5"]
with windows():
    open_tab(views["deb-x.pdf"])
    with open(V._cache_file(NOTICES_FILE), "w") as f:
        json.dump((note_file() or []) + [OTHER], f)
    window._front = window._focused = views["c-x.pdf"]
    open_tab(views["c-x.pdf"])
merged = note_file() or []
check("F6 the merge: another process's note survives this one's next note",
      len(BOXES) == 2 and OTHER in merged and len(merged) == 3,
      repr((len(BOXES), merged)))

# A PDF on a network share: WSL's tool is not its (R-CROSS RL4), its box is
# b with WSL not looked at -- never "WSL found one" nor "WSL failed".
SHARED = {None: (UBUNTU, [ABSENT_WIN, FOUND_UBU, POPPLER_FOUND])}
fresh_world(SHARED)
V._share = (POPPLER, None)
real_on_share = R.on_share
R.on_share = lambda path: os.path.basename(path or "").startswith("share-")
try:
    window, views = window_of(["share-a.pdf"], "share-a.pdf")
    with windows():
        open_tab(views["share-a.pdf"])
        bar = V.for_view(views["share-a.pdf"]).backend_note()
finally:
    R.on_share = real_on_share
    V._share = None
check("F6 a network share's PDF on Poppler: box b, WSL cannot reach it",
      [text.split("\n\n")[0] for text, _a, _n in BOXES] == [
          "share-a.pdf opened view only, with Poppler. No mutool on the PATH "
          "Sublime started with; WSL cannot reach a PDF on a network share."]
      and bar == ("share-a.pdf: view only (Poppler) -- no mutool on the PATH "
                  "Sublime started with; WSL cannot reach a PDF on a network "
                  "share",), repr((BOXES[:1], bar)))


# take_notice's own test: a tab whose landing comes after its location
# answered anew (another mutool) says nothing of the new answer.
class HeldMutool(Mutool):
    gate = None

    def geometry(self, path, password=None, progress=None):
        self.gate.wait(10)
        return Mutool.geometry(self, path, password, progress)


held = HeldMutool(["mutool"], "native")
held.gate = threading.Event()
fresh_world({None: (WIN, []), "Debian": (held, [ABSENT_DEB, FOUND_WIN])})
window, views = window_of(["deb-h.pdf"], "deb-h.pdf")
view = views["deb-h.pdf"]
with windows():
    V.with_backend_for(view.settings().get("pdf_pane_path"),
                       lambda: V.attach(view))
    wait(lambda: V.for_view(view) is not None, 3)
    newer = Mutool(["mutool"], "native", "mutool 1.29.0")
    V._publish_for(V.location_named("debian"), newer, None,
                   resolution=R.Resolution(newer, None, [],
                                           [ABSENT_DEB, FOUND_WIN]))
    held.gate.set()
    wait(lambda: loaded(view))
    sublime.drain()
    note = V.for_view(view).backend_note()
# Master's bar, and since the tool map's step 6 R-FOUND's clause: the
# location's answer is not this tab's tool.
check("F6 a landing under an older answer: no notice -- no box, master's bar",
      BOXES == [] and note == ("the Windows mutool (1.29.0) is found now -- "
                               "PdfPane: Reopen with the tool now set",)
      and loaded(view), repr((BOXES, note)))


# The foreground test that cannot be read answers True: the box shows (the
# declared X-BOX-BEHIND), with one console line.
class BrokenUser32(FakeUser32):
    def GetForegroundWindow(self):
        raise OSError("no user32 here")


fresh_world(DEB_A1)
V._USER32[:] = [(ctypes, BrokenUser32())]
if hasattr(V, "_FOREGROUND_SAID"):
    V._FOREGROUND_SAID[:] = []
said = io.StringIO()
window, views = window_of(["deb-y.pdf", "deb-z.pdf"], "deb-y.pdf")
with windows(), contextlib.redirect_stdout(said):
    open_tab(views["deb-y.pdf"])
check("F6 the foreground unreadable: the box shows, one console line",
      len(BOXES) == 1 and said.getvalue().count(
          "which program is in front could not be read") == 1,
      repr((len(BOXES), said.getvalue()[-200:])))


# ====================================================================== (c)
fresh_world({None: (None, [ABSENT_WIN, UNAVAILABLE])})
V._backend_error = "the R-TEXT text"
posted = []
real_status = sublime.status_message
sublime.status_message = posted.append
said = io.StringIO()
try:
    with windows(), contextlib.redirect_stdout(said):
        V.report_no_backend(os.path.join(TMP, "c-c.pdf"))
    with contextlib.redirect_stdout(io.StringIO()):
        V.report_no_backend(os.path.join(TMP, "c-c.pdf"))
finally:
    sublime.status_message = real_status
check("T20'' (d) (c) on Windows: the status names the PDF; off Windows "
      "master's",
      posted == ["PdfPane: no PDF renderer for c-c.pdf -- see the console "
                 "(ctrl+`)", "PdfPane: no PDF renderer found -- see the "
                 "console (ctrl+`)"] and "the R-TEXT text" in said.getvalue(),
      repr(posted))

# K4 (xplat-fix part 1, section A), plumbing only: the console's key is
# Sublime's own ctrl+` on every platform (its OSX keymap's ctrl+backquote).
posted = []
sublime.status_message = posted.append
try:
    with sublime.on_platform("darwin"), \
            contextlib.redirect_stdout(io.StringIO()):
        V.report_no_backend(os.path.join(TMP, "c-c.pdf"))
        V.report_no_backend()
finally:
    sublime.status_message = real_status
check("K4 (macOS) the console's key: ctrl+` (plumbing only)",
      len(posted) == 2 and all(line.endswith("see the console (ctrl+`)")
                               for line in posted), repr(posted))

shutil.rmtree(TMP, ignore_errors=True)  # its files, as toolmap_probe's
print("\n%d failing" % len(FAIL))
for label in FAIL:
    print("  FAIL", label)
sys.exit(1 if FAIL else 0)

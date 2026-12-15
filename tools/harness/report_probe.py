"""PdfPane: Status and PdfPane: Report a bug, run (design status-report rev
3.1, ~/.claude-scratch/pdfpane/status-report/design-rev3.md, section 5.2:
rows P-1..P-7).

The real core/status.py, the two commands and the listener of pdfpane.py,
and viewer.py's writers, under the harness's sublime stub with a window,
its output panel and its tabs faked here. Places and tabs are set up as
state, never by a lookup: Status reads memory, and each row also patches
every way to start work -- a thread, a timer, the synctex probe, discovery,
reader_state -- to record itself and raise, so a call shows up even where an
`except` would swallow it, and the record must stay empty.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 report_probe.py [P-1 ...]
"""
import builtins
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
from buffer_view import BufferView
import PdfPane.core.viewer as V
import PdfPane.core.pdfpane as P
import PdfPane.core.status as S
import PdfPane.core.findui as F
import PdfPane.core.matches as M
from PdfPane.core import renderer as R

ONLY = set(sys.argv[1:])
FAIL = []
# No Copy > Image route: Status's clipboard line says why (the harness's
# fake route has no tool to name).
sublime.ROUTE[0] = None
del V._ROUTE[:]
TMP = tempfile.mkdtemp(prefix="report probe ")       # a space, on purpose
#: The fixture's document folder: no Status may touch a file in it (P-7).
DOCS = os.path.join(TMP, "Franz-Eric Sill", "Ünterlagen")
os.makedirs(DOCS)
listener = P.PdfPaneListener()


def check(label, ok, detail=""):
    print("%-72s %s %s" % (label, "PASS" if ok else "FAIL",
                           detail if not ok else ""))
    if not ok:
        FAIL.append(label)


ROWS = []


def row(name):
    def register(function):
        ROWS.append((name, function))
        return function
    return register


# ----------------------------------------------------------------------
# The fake Sublime: views, a window and its output panel
# ----------------------------------------------------------------------

class View(BufferView):
    """A tab: a buffer view with a file name, a caption, scratch, a change
    count, and the `append` command as Sublime runs it."""

    def __init__(self, path=None, buffer=None):
        BufferView.__init__(self, buffer)
        sublime._made.remove(self)          # listed by its window alone
        self._file = path
        self.scratch = False
        self.caption = ""
        self.changes = 0
        self.syntax = None
        self.shown_at = None
        self.undo_clears = 0

    def file_name(self): return self._file
    def set_name(self, name): self.caption = name
    def name(self): return self.caption
    def set_scratch(self, flag): self.scratch = flag
    def is_scratch(self): return self.scratch
    # Sublime's rule: a scratch buffer never reads dirty.
    def is_dirty(self): return self.changes > 0 and not self.scratch
    def change_count(self): return self.changes
    def assign_syntax(self, syntax): self.syntax = syntax
    def show(self, point, *args, **kwargs): self.shown_at = point
    def clear_undo_stack(self): self.undo_clears += 1

    def clone(self):
        return View(buffer=self.store)

    def _edit(self, a, b, text, undoable=True):
        BufferView._edit(self, a, b, text, undoable)
        self.changes += 1

    def run_command(self, name, args=None):
        if name == "append":
            end = len(self.text)
            self._edit(end, end, args["characters"])
            return
        BufferView.run_command(self, name, args)

    def type(self, text):
        """He types at the caret: one edit, then Sublime's on_modified."""
        point = self.selection[0].b
        self._edit(point, point, text)
        listener.on_modified(sublime.fresh(self))


class Panel(View):
    """An output panel: a first write into it leaves its whole text
    selected, as the dev rig measured (2026-12-11, [[0, 1572]])."""

    def element(self): return "output:output"

    def _edit(self, a, b, text, undoable=True):
        empty = not self.text
        View._edit(self, a, b, text, undoable)
        if empty and self.text:
            self.selection[:] = [sublime.Region(0, len(self.text))]


class InputPanel:
    """An input panel holding typed text: showing an output panel over it,
    or a new tab, runs its on_cancel (pwfocus rig 2026-10-31 measured the
    first; the second is assumed alike)."""

    def __init__(self):
        self.cancelled = 0

    def cancel(self):
        self.cancelled += 1


class Window:
    _next = [500]

    def __init__(self):
        self._id = Window._next[0]
        Window._next[0] += 1
        self.tabs = []
        self.panels = {}
        self.created = []
        self.panel = None
        self.front = None
        self.front_sheet = None
        self.commands = []
        self.input = None
        self.new_files = []
        sublime._windows.append(self)

    def id(self): return self._id

    def add(self, view):
        view._window = self
        self.tabs.append(view)
        return view

    def views(self, include_transient=False):
        return [sublime.fresh(v) for v in self.tabs]

    def active_sheet(self):
        if self.front_sheet is not None:
            return self.front_sheet
        return self.front.sheet() if self.front is not None else None

    def active_view(self):
        return sublime.fresh(self.front) if self.front is not None else None

    def active_panel(self): return self.panel

    def find_output_panel(self, name):
        panel = self.panels.get(name)
        return sublime.fresh(panel) if panel is not None else None

    def create_output_panel(self, name, unlisted=False):
        self.created.append(name)
        panel = self.panels.get(name)
        if panel is None:
            panel = self.panels[name] = Panel()
            panel._window = self
        else:
            panel.text = ""                 # a second create empties it
        return sublime.fresh(panel)

    def run_command(self, name, args=None):
        self.commands.append((name, args))
        if name == "show_panel":
            if self.panel == "input" and self.input is not None:
                self.input.cancel()
            self.panel = args["panel"]
        elif name == "hide_panel":
            self.panel = None

    def new_file(self, flags=0, syntax=""):
        if self.panel == "input" and self.input is not None:
            self.input.cancel()
            self.panel = None
        view = self.add(View())
        self.front = view
        self.new_files.append(view)
        return sublime.fresh(view)


class Backend:
    def __init__(self, name, tools, outline=True, invert=True, speed=1.0,
                 stext=True):
        self.name = name
        self.mode = "native"
        self.tools = tools
        self.supports_outline = outline
        self.supports_invert = invert
        self.supports_stext = stext
        self.speed_factor = speed


MUTOOL = R.ToolSpec("mutool", ["mutool"], "native", "mutool 1.23.10")
MUPDF = Backend("mupdf", {"mutool": MUTOOL})
SYNCTEX = R.ToolSpec("synctex", ["synctex"], "native", "synctex 1.21")


class FakeViewer:
    """A loaded Viewer as Status reads it: memory only. sync_usable and
    sync_enabled are the real Viewer's."""
    sync_usable = V.Viewer.sync_usable
    sync_enabled = V.Viewer.sync_enabled
    asleep = None

    def __init__(self, view, path, sidecar=None):
        self.view = view
        self.path = path
        self.backend = MUPDF
        self.sync_sidecar = sidecar
        self.sync_absent = False
        self.index_state = "complete"
        self.line_boxes = {}
        self.tab_place = types.SimpleNamespace(visible=(0, -1))
        self._html = {}
        self.links_by_page = {}
        self.layout = types.SimpleNamespace(boxes=[], n_pages=lambda: 12)
        self.scale = 1.0
        self.width = 800
        self.render_width = 800

    def n_pages(self): return 12
    def page_record(self): return []


def asleep(view, path, waking=False):
    """An asleep Viewer of `view`'s buffer (V.asleep_of finds it)."""
    viewer = types.SimpleNamespace(asleep=(None, None), path=path,
                                   _shared_key=("buffer", view.buffer_id()),
                                   _waking=waking, layout=None)
    V.VIEWERS[view.id()] = viewer
    return viewer


class FakeWinreg(types.ModuleType):
    """winreg, as far as the Report reads it: one key's values."""
    HKEY_LOCAL_MACHINE = "HKLM"

    def __init__(self, values):
        types.ModuleType.__init__(self, "winreg")
        self.values = values
        self.opened = []

    def OpenKey(self, root, path):
        self.opened.append((root, path))
        values = self.values

        class Key:
            def __enter__(self): return self
            def __exit__(self, *exc): return False
            def get(self, name):
                if name not in values:
                    raise FileNotFoundError(name)
                return values[name]
        return Key()

    def QueryValueEx(self, key, name):
        return key.get(name), 1


class Reason(str):
    """A probe reason with a kind (renderer.reason_kind)."""
    kind = "wsl_said"


def place_of(path):
    """renderer.location for the fixture's paths: \\\\wsl.localhost\\<X>\\
    names WSL's X, anything else is this system's."""
    match = re.match(r"\\\\wsl\.localhost\\([^\\]+)\\", path or "")
    if match:
        return match.group(1).casefold(), match.group(1)
    return R.NATIVE, ""


R.location = place_of


def reset():
    """A new editor: no window, no Viewer, no place answered."""
    sublime._windows[:] = []
    V.VIEWERS.clear()
    V._LOCATIONS.clear()
    for name, value in (
            ("_backend", None), ("_backend_error", None),
            ("_discovery_started", False), ("_discovery_key", None),
            ("_tool_trouble", ()), ("_published_key", None),
            ("_looked_at", None), ("_mutool_why", ""), ("_bar_trouble", ""),
            ("_share", None), ("_run_gen", 0), ("_published_gen", 0),
            ("_synctex_spec", None), ("_synctex_probed", False),
            ("_synctex_failed", None), ("_synctex_probing", None),
            ("_synctex_last", None), ("_synctex_refused", None)):
        setattr(V, name, value)
    F._FALLBACK.clear()
    F._EVIDENCE.clear()
    del F.TRACE[:]
    settings = V.settings()
    settings.clear()
    settings.set("synctex", True)
    return Window()


RECORD = []


@contextlib.contextmanager
def forbidden():
    """Every way to start work records itself and raises."""
    del RECORD[:]
    saved = []

    def trap(owner, name):
        saved.append((owner, name, getattr(owner, name)))

        def called(*args, **kwargs):
            RECORD.append(name)
            raise RuntimeError("Status called %s" % name)
        setattr(owner, name, called)
    trap(threading.Thread, "start")
    for name in ("set_timeout", "set_timeout_async"):
        trap(sublime, name)
    for name in ("synctex_probe", "discover_for", "discover_backend",
                 "discover_all", "reader_state", "with_backend",
                 "with_backend_for"):
        trap(V, name)
    try:
        yield
    finally:
        for owner, name, value in saved:
            setattr(owner, name, value)


MESSAGES = []
sublime.status_message = MESSAGES.append


def doc(name):
    return os.path.join(DOCS, name)


def panel_lines(window):
    panel = window.panels.get(S.PANEL)
    return panel.text.split("\n") if panel is not None else []


def contains_run(lines, part):
    """Does `lines` hold `part` as one contiguous run, in order?"""
    if not part:
        return True
    for i in range(len(lines) - len(part) + 1):
        if lines[i:i + len(part)] == part:
            return True
    return False


def scene():
    """P-1's world: four places and five tabs (design 5.2)."""
    window = reset()
    # This system: MuPDF, synctex present, and the network shares answered
    # apart, with no renderer (r3a1 #2).
    V._backend = MUPDF
    V._discovery_started = True
    V._run_gen = V._published_gen = 1
    V._looked_at = time.time()
    V._share = (None, "share line one\nshare line two")
    V._synctex_spec, V._synctex_probed = SYNCTEX, True
    # Debian: answered with none; its synctex probe failed, a refusal set
    # too (_probe_synctex publishes both).
    debian = V.location_named("debian", "Debian")
    debian.started = True
    debian.run_gen = debian.published_gen = 1
    debian.error = "debian line one\ndebian line two"
    debian.looked_at = time.time()
    debian.sync_failed = "timed out"
    debian.sync_refused = ("synctex", "wsl_synctex_paths' Debian entry",
                           "/opt/tex/synctex",
                           "PdfPane: wsl_synctex_paths' Debian entry "
                           "(/opt/tex/synctex) did not answer", "failed")
    # Ubuntu: started, not answered, its probe running.
    ubuntu = V.location_named("ubuntu", "Ubuntu")
    ubuntu.started = True
    ubuntu.run_gen = 1
    ubuntu.sync_probing = threading.Event()
    # Kali: answered, a re-lookup running; its synctex failed earlier and
    # a retry runs (sync_failed stays until it publishes).
    kali = V.location_named("kali", "Kali")
    kali.started = True
    kali.run_gen, kali.published_gen = 2, 1
    kali.backend = MUPDF
    kali.looked_at = time.time()
    kali.sync_failed = "timed out"
    kali.sync_probing = threading.Event()
    # Arch: made by a restored tab, never started.
    V.location_named("arch", "Arch")
    tabs = types.SimpleNamespace(window=window)
    tabs.live = window.add(View())
    tabs.live.settings().set("pdf_pane_path", doc("paper.pdf"))
    V.VIEWERS[tabs.live.id()] = FakeViewer(tabs.live, doc("paper.pdf"),
                                           sidecar=doc("paper.synctex.gz"))
    tabs.live.set_status("pdfpane", "Page 3 / 12  100%")
    tabs.live.set_status(V.SAVE_STATUS, "PdfPane: 1 mark not saved")
    tabs.live.set_status(V.TOOL_GONE_STATUS, "PdfPane: mutool is gone")
    tabs.big = window.add(View())
    tabs.big.settings().set("pdf_pane_path", doc("big.pdf"))
    asleep(tabs.big, doc("big.pdf"))
    tabs.arch = window.add(View())
    arch = "\\\\wsl.localhost\\Arch\\home\\u\\arch.pdf"
    tabs.arch.settings().set("pdf_pane_path", arch)
    asleep(tabs.arch, arch, waking=True)
    tabs.kept = window.add(View())
    tabs.kept.settings().set("pdf_pane_path", doc("locked.pdf"))
    tabs.kept.set_status("pdfpane_err", "PdfPane: locked.pdf needs a "
                         "password -- PdfPane: Reload asks for it")
    tabs.clone = window.add(tabs.live.clone())
    # The live tab fell back to the prompt.
    F._FALLBACK[tabs.live.id()] = "a reason"
    F._EVIDENCE[tabs.live.id()] = "a test"
    window.front = tabs.live
    return tabs


# ----------------------------------------------------------------------
# P-1: the snapshot
# ----------------------------------------------------------------------

@row("P-1")
def snapshot():
    tabs = scene()
    window = tabs.window
    with forbidden():
        P.PdfPaneStatusCommand(window).run()
        P.PdfPaneStatusCommand(window).run()
    panel = window.panels.get(S.PANEL)
    check("P-1 the panel is made once and reused by the second run, shown, "
          "read-only, undo cleared",
          window.created == [S.PANEL] and panel is not None
          and window.panel == "output." + S.PANEL and panel.read_only
          and panel.undo_clears == 2, repr((window.created, window.panel)))
    check("P-1 the caret at the top, nothing selected (a first write selects "
          "it all)", [(r.a, r.b) for r in panel.selection] == [(0, 0)],
          repr([(r.a, r.b) for r in panel.selection]))
    lines = panel_lines(window)
    native = V.all_locations()[0]
    check("P-1 the header is dated, the parts in order",
          re.match(r'PdfPane status, \d\d:\d\d:\d\d -- "PdfPane: Report a '
                   r'bug" puts it in a tab', lines[0]) is not None
          and lines.index("Tools") < lines.index("Open PDF tabs")
          < lines.index("SyncTeX"), lines[:3])
    windows = sublime.windows()
    for label, part in (
            ("tools_lines", S.tools_lines()),
            ("print_lines", S.print_lines(native.backend)),
            ("clipboard_lines", S.clipboard_lines()),
            ("find_ui", S.find_ui(windows)[1]),
            ("tabs_lines", S.tabs_lines(windows)),
            ("synctex_lines", S.synctex_lines(tabs.live))):
        check("P-1 each line is its writer's: %s" % label,
              contains_run(lines, part), repr(part))
    native_heading = "  " + S._capitalised(V.place_phrase(R.NATIVE, ""))
    share = [native_heading + " on a network share",
             "    backend           NONE FOUND",
             "      share line one", "      share line two"]
    check("P-1 the share block: its heading and both its error lines",
          contains_run(lines, share), repr(lines))
    deb = lines.index("  Debian's PDFs")
    debian = lines[deb:lines.index("  Ubuntu's PDFs")]
    check("P-1 Debian: both error lines, then FAILED before the refusal's "
          "line, never `not looked up yet`",
          debian == ["  Debian's PDFs",
                     "    backend           NONE FOUND",
                     "      debian line one", "      debian line two",
                     "    synctex",
                     "      FAILED: timed out -- not kept; it is asked "
                     "again next time.",
                     "      wsl_synctex_paths' Debian entry "
                     "(/opt/tex/synctex) did not answer"], repr(debian))
    for place in ("Ubuntu", "Kali"):
        at = lines.index("  %s's PDFs" % place)
        check("P-1 %s: `being looked up` twice (no old answer, no FAILED)"
              % place,
              lines[at + 1:at + 3] == ["    backend           being looked up",
                                       "    synctex           being looked up"],
              repr(lines[at:at + 4]))
    at = lines.index("  Arch's PDFs")
    check("P-1 Arch, made and never started: `not looked up yet` twice",
          lines[at + 1:at + 3] == ["    backend           not looked up yet",
                                   "    synctex           not looked up yet"],
          repr(lines[at:at + 4]))
    tab_part = lines[lines.index("Open PDF tabs") + 1:lines.index("SyncTeX")
                     - 1]
    check("P-1 the tabs: the live one's three values sorted by key; asleep; "
          "waking; kept; the clone adds no line",
          tab_part == [
              "  paper.pdf         PdfPane: mutool is gone",
              "                    Page 3 / 12  100%",
              "                    PdfPane: 1 mark not saved",
              "  big.pdf           sleeps until seen",
              # basename splits a WSL path on Windows only, as find_ui's.
              "  %-17s Arch's PDFs: being looked up"
              % os.path.basename(V.VIEWERS[tabs.arch.id()].path),
              "  locked.pdf        PdfPane: locked.pdf needs a password -- "
              "PdfPane: Reload asks for it"], repr(tab_part))
    check("P-1 the tab fallen back to the prompt is named under find UI",
          "  but paper.pdf uses PdfPane's find prompt: a reason" in lines
          and "    its evidence: a test" in lines, repr(lines))
    check("P-1 nothing started, probed, looked up or woken", RECORD == [],
          repr(RECORD))


# ----------------------------------------------------------------------
# P-2: the SyncTeX part
# ----------------------------------------------------------------------

def because(lines):
    return [line for line in lines if line.startswith("    because: ")]


def status_of(window):
    with forbidden():
        P.PdfPaneStatusCommand(window).run()
    lines = panel_lines(window)
    return lines[lines.index("SyncTeX") + 1:], list(RECORD)


@row("P-2")
def synctex_part():
    tabs = scene()
    window = tabs.window
    # Native synctex unknown, after forget_synctex, with the load's
    # sync_absent still set (r2a2 #2).
    V.forget_synctex()
    viewer = V.VIEWERS[tabs.live.id()]
    viewer.sync_absent = True
    part, record = status_of(window)
    check("P-2 a PDF with a sidecar, cache unknown after forget_synctex: "
          "`because: synctex not looked up yet`",
          because(part) == ["    because: synctex not looked up yet"]
          and record == [], repr(part))
    bare = window.add(View())
    bare.settings().set("pdf_pane_path", doc("plain.pdf"))
    V.VIEWERS[bare.id()] = FakeViewer(bare, doc("plain.pdf"))
    window.front = bare
    part, _record = status_of(window)
    check("P-2 a PDF with no sidecar, cache unknown: `there is no "
          ".synctex.gz beside the PDF`",
          because(part) == ["    because: there is no .synctex.gz beside "
                            "the PDF"], repr(part))
    window.front = tabs.clone
    part, _record = status_of(window)
    check("P-2 a clone in front gives its tab's block",
          "  %s" % doc("paper.pdf") in part
          and because(part) == ["    because: synctex not looked up yet"],
          repr(part))
    for name, view, line in (
            ("an asleep tab", tabs.big, "  big.pdf           sleeps until "
                                        "seen"),
            ("a kept tab with no Viewer", tabs.kept,
             "  locked.pdf        PdfPane: locked.pdf needs a password -- "
             "PdfPane: Reload asks for it")):
        window.front = view
        part, _record = status_of(window)
        check("P-2 %s: its tab line only, no block" % name,
              part[-1] == line and not [l for l in part
                                        if l.startswith("This tab")],
              repr(part))
    tex = window.add(View(path=doc("main.tex")))
    tex.text = "\\documentclass{article}\n"
    tex.set_status(V.FORWARD_STATUS_KEY, "PdfPane: line 4 is not part of "
                   "main.pdf")
    window.front = tex
    part, _record = status_of(window)
    check("P-2 a .tex: its three lines and its forward line",
          part[-4:] == ["  %!TEX root              (none declared)",
                        "  %!TEX output_directory  (none)",
                        "  pdf_pane_pdf            (unset)",
                        "  pdfpane_forward         PdfPane: line 4 is not "
                        "part of main.pdf"]
          and "This tab is a LaTeX source file" in part, repr(part))
    neither = ("This tab is neither a PDF nor a .tex, so there is nothing "
               "to check. Open one and run this again.")
    window.front = window.add(View(path=doc("x.py")))
    part, _record = status_of(window)
    check("P-2 a .py: the neither line", part[-1] == neither, repr(part))
    # An image sheet in front: no view; the window's active_view still
    # answers the PDF tab, which Status must not take.
    window.front = tabs.live
    window.front_sheet = types.SimpleNamespace(view=lambda: None,
                                               id=lambda: 9999)
    part, _record = status_of(window)
    check("P-2 an image sheet in front: the neither line", part[-1] == neither,
          repr(part))
    window.front_sheet = None
    # The refusal's and the failure's reasons point at Tools.
    viewer.sync_absent = False
    V._synctex_probed, V._synctex_spec = True, None
    V._synctex_refused = ("synctex", "synctex_path", "/x", "PdfPane: "
                          "synctex_path (/x) does not work", "refused")
    part, _record = status_of(window)
    check("P-2 a refused synctex_path: `... (see Tools above)`",
          because(part) == ["    because: synctex_path does not work (see "
                            "Tools above)"], repr(because(part)))
    V._synctex_probed, V._synctex_refused = False, None
    V._synctex_failed = "timed out"
    part, _record = status_of(window)
    check("P-2 a failed probe: `the synctex probe failed (see Tools above)`",
          because(part) == ["    because: the synctex probe failed (see "
                            "Tools above)"], repr(because(part)))


# ----------------------------------------------------------------------
# P-3: the place's setting
# ----------------------------------------------------------------------

@row("P-3")
def the_setting():
    reset()
    debian_pdf = "\\\\wsl.localhost\\Debian\\home\\u\\a.pdf"
    native_pdf = doc("a.pdf")
    debian = V.location_named("debian", "Debian")
    debian.sync_probed = True
    V._synctex_probed = True
    for pdf, setting in ((debian_pdf, "wsl_synctex_paths' Debian entry"),
                         (native_pdf, '"synctex_path"')):
        state = V.location_of(pdf)
        said = []

        class Tab:
            path = pdf
            _sync_told = set()

            def _sync_cannot(self, key, short, long, loud, tell_source=None):
                said.append((short, long))
        V.Viewer._sync_missing_tool(Tab(), loud=True)
        V.Viewer._sync_no_data(Tab(), loud=True)
        paused = []

        class Lst:
            def _pdf(self):
                return pdf

            def _pause_for(self, cause, reason=None, said=None):
                paused.append(said)
        M.List._pause_absent(Lst())
        state.sync_failed = Reason("WSL said no")
        M.List._pause_probe(Lst(), "WSL said no")
        state.sync_failed = None
        lines = V.synctex_binary_lines(state)
        bar, box = said[0]
        check("P-3 %s: Status's NOT FOUND, the bar line and box, Find All's "
              "two pauses name %s" % (os.path.basename(pdf), setting),
              lines[0] == "  NOT FOUND. Install TeX Live or MiKTeX, or set "
              "%s." % setting
              and bar == "PdfPane: synctex was not found -- install it or "
              "set %s" % setting
              and "set %s in the PdfPane settings" % setting in box
              and paused[0].endswith("restart Sublime, or set %s" % setting)
              and "install it or set %s, then Find All again" % setting
              in paused[1], repr((lines, said, paused)))
        no_data = said[1]
        check("P-3 %s: the no-data box and line name no PdfPane: Status"
              % os.path.basename(pdf),
              "PdfPane: Status" not in no_data[0] + no_data[1]
              and "-synctex=1" in no_data[1], repr(no_data))
    check("P-3 the Searched line is this system's alone",
          V.synctex_binary_lines(V.location_of(native_pdf))[1:]
          == ["  Searched: the PATH Sublime started with, then "
              "/usr/local/bin, /usr/bin, /bin, /home/linuxbrew/.linuxbrew/bin "
              "and ~/.local/bin."]
          and V.synctex_binary_lines(V.location_of(debian_pdf))[1:] == [])


# ----------------------------------------------------------------------
# P-4: never over an input panel
# ----------------------------------------------------------------------

@row("P-4")
def input_panel():
    tabs = scene()
    window = tabs.window
    window.panel = "input"
    window.input = InputPanel()
    del MESSAGES[:]
    with forbidden():
        P.PdfPaneStatusCommand(window).run()
        P.PdfPaneReportBugCommand(window).run()
    check("P-4 an input panel up: no panel made or shown, no tab, each "
          "command's line, the prompt's on_cancel never ran",
          window.created == [] and window.new_files == []
          and window.panel == "input" and window.input.cancelled == 0
          and MESSAGES == [
              "PdfPane: Status would close the input box that is open -- "
              "click back into it and finish it, or press Escape there, then "
              "run PdfPane: Status again",
              "PdfPane: Report a bug would close the input box that is open "
              "-- click back into it and finish it, or press Escape there, "
              "then run PdfPane: Report a bug again"], repr((window.created, MESSAGES)))


# ----------------------------------------------------------------------
# P-5: Escape
# ----------------------------------------------------------------------

@row("P-5")
def escape():
    """le-escape E3: `pdfpane_panel_shown` holds for PdfPane's own three
    bottom panels only -- Status, Find All's list, the annotation panel --
    and never for the find panel, an input box, the console, another
    package's output panel, no panel or a view with no window."""
    tabs = scene()
    window = tabs.window

    def asked(view):
        return listener.on_query_context(
            sublime.fresh(view), "pdfpane_panel_shown", sublime.OP_EQUAL,
            True, False)
    panels = ("output." + S.PANEL, M.PANEL, "output." + V.ANNOT_PANEL,
              "find", "input", "console", "output.exec", None)
    answers = []
    for panel in panels:
        window.panel = panel
        answers.append(asked(tabs.live))
    window.panel = "output." + V.ANNOT_PANEL
    answers.append(asked(View()))       # a view no window lists
    check("P-5 pdfpane_panel_shown: true only with one of PdfPane's own "
          "panels shown",
          answers == [True] * 3 + [False] * 6,
          repr(list(zip(panels + ("no window",), answers))))


# ----------------------------------------------------------------------
# P-6: the Report
# ----------------------------------------------------------------------

def report(window):
    with forbidden():
        P.PdfPaneReportBugCommand(window).run()
    return window.new_files[-1]


def section(text, heading):
    """The fenced lines under `heading`."""
    lines = text.split("\n")
    at = lines.index(heading)
    start = lines.index("````text", at) + 1
    return lines[start:lines.index("````", start)]


def version_of(root, module="core/status.py"):
    real = S.__dict__["__file__"]
    S.__dict__["__file__"] = os.path.join(root, module)
    try:
        return S._version()
    finally:
        S.__dict__["__file__"] = real


def git_root(name, head, refs=None, packed=None, dot_git_file=False):
    root = os.path.join(TMP, "Franz-Eric Sill", "Ünterlagen", name)
    os.makedirs(os.path.join(root, "core"))
    if dot_git_file:
        with open(os.path.join(root, ".git"), "w") as f:
            f.write("gitdir: /elsewhere\n")
        return root
    git = os.path.join(os.fsencode(root), b".git")
    os.makedirs(git)
    with open(os.path.join(git, b"HEAD"), "wb") as f:
        f.write(head)
    for ref, commit in (refs or {}).items():
        path = os.path.join(git, *ref.split(b"/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(commit + b"\n")
    if packed is not None:
        with open(os.path.join(git, b"packed-refs"), "wb") as f:
            f.write(packed)
    return root


HEX = b"abcdef0123456789abcdef0123456789abcdef01"


@row("P-6")
def the_report():
    tabs = scene()
    window = tabs.window
    real_platform, real_scale = sublime.platform, V.read_scale
    sublime.platform = lambda: "windows"
    # As the dev rig measured on a 26300 machine (P12): platform_version
    # names kernel32's 26100, .build 9200, the registry the OS (CurrentBuild
    # 26300, UBR 10251, as `cmd ver`'s 10.0.26300.10251). platform.version()
    # is never to be called: a COM query, or a spawned `cmd /c ver`.
    sys.getwindowsversion = lambda: types.SimpleNamespace(
        build=9200, platform_version=(10, 0, 26100))
    registry = sys.modules["winreg"] = FakeWinreg({"CurrentBuild": "26300",
                                                   "UBR": 10251})
    real_version = S.platform.version
    called = []

    def version():
        called.append("platform.version")
        raise RuntimeError("platform.version() called")
    S.platform.version = version
    V.read_scale = lambda view: 1.25
    V._UI_SCALE[:] = [1.0]
    had_channel = hasattr(sublime, "channel")
    if had_channel:
        del sublime.channel
    try:
        view = report(window)
    finally:
        sublime.platform, V.read_scale = real_platform, real_scale
        S.platform.version = real_version
        del sys.getwindowsversion
        del sys.modules["winreg"]
    text = view.text
    lines = text.split("\n")
    check("P-6 the tab: named, scratch until his first edit, the caret on "
          "the slot, Markdown when there",
          view.caption == "PdfPane bug report" and view.scratch
          and not view.is_dirty()
          and lines[text.count("\n", 0, view.selection[0].b) - 2]
          .startswith("**What happened**")
          and text[view.selection[0].b] == "\n"
          and view.settings().get("word_wrap") is False
          and RECORD == [], repr((view.caption, view.scratch, RECORD)))
    check("P-6 the OS from the registry's CurrentVersion key, once: "
          "platform.version() never called",
          called == [] and registry.opened == [
              ("HKLM", "SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion")],
          repr((called, registry.opened)))
    headings = [line for line in lines if line.startswith("#")]
    check("P-6 the sections in order",
          headings == ["## PdfPane bug report", "### Environment",
                       "### Status", "### Find log", "### Console"],
          repr(headings))
    environment = section(text, "### Environment")
    check("P-6 the Environment lines: Written, Sublime, OS by build, "
          "version, display",
          re.match(r"Written        \d{4}-\d\d-\d\d \d\d:\d\d:\d\d$",
                   environment[0]) is not None
          and environment[1] == "Sublime Text   4213 unknown channel, "
          "windows x64, plugin host Python %s" % sys.version.split()[0]
          and environment[2] == "OS             Windows 11 (build 26300.10251)"
          and environment[3] == "PdfPane        " + S.LOADED
          and environment[4] == "display scale  1.25 for this window "
          "(Preferences' ui_scale 1.0)"
          and environment[5] == "tab in front   drawn at scale 1.0, 800 "
          "layout units wide (800 device px)"
          and environment[6:] == [
              "viewport_extent   900.0 x 800.0 layout units",
              "em_width          8.250", "line_height       18.000"],
          repr(environment))
    notice = " ".join(text[:text.index("-->")].split())
    check("P-6 the notice names the open PDFs' names, user names, the "
          "activated files' paths, the searches and the section titles; the "
          "issue link",
          "the names of your open PDFs" in notice
          and "your user name inside file paths" in notice
          and "the full path of every file you switched to lately" in notice
          and "the section titles of your open PDFs" in notice
          and S.ISSUES in text, text[:700])
    check("P-6 the Status section is the panel's, without the header",
          section(text, "### Status") == S.status_lines(
              window, tabs.live, header=False), "")
    check("P-6 the find log is diagnostics(), whole",
          section(text, "### Find log") == F.diagnostics(window).split("\n"))
    check("P-6 the console slot: its line, empty fence",
          "Paste the console here (View \u203a Show Console), the lines from "
          "when it happened." in text
          and "PdfPane's can quote your note texts." in text
          and text.endswith("### Console\nPaste the console here (View "
                            "\u203a Show Console), the lines from when it "
                            "happened. Check what you\npaste: the console "
                            "holds every package's lines, and PdfPane's can "
                            "quote your note texts.\n````text\n\n````\n"),
          text[-300:])
    check("P-6 no size line under 50,000 characters",
          "characters before your additions" not in text and len(text)
          < 50000)
    # A search up in a tab: its query is in the tab's line, so in the Report,
    # and the notice names it (review F1).
    tabs.live.set_status(V.FIND_STATUS_KEY, "PdfPane: 2 of 7 for my secret "
                         "query")
    window.front = tabs.live            # a Report tab took the front
    searched = report(window).text
    notice = " ".join(searched[:searched.index("-->")].split())
    check("P-6 a search up: its query is in the Report, and the notice names "
          "the search in each PDF",
          "my secret query" in searched
          and "the search you have up in each PDF (its tab line)" in notice,
          notice)
    tabs.live.erase_status(V.FIND_STATUS_KEY)
    # A Viewer still loading in front (layout None): no "tab in front" line
    # with its zero widths (review F2; design 2: a loaded Viewer).
    loading = V.VIEWERS[tabs.live.id()]
    kept_layout = loading.layout
    loading.layout = None
    real_scale = V.read_scale
    V.read_scale = lambda view: 1.25
    window.front = tabs.live
    try:
        environment = section(report(window).text, "### Environment")
    finally:
        loading.layout = kept_layout
        V.read_scale = real_scale
    check("P-6 a Viewer still loading in front: no `tab in front` line",
          not [l for l in environment if l.startswith("tab in front")]
          and environment[4].startswith("display scale  1.25"),
          repr(environment))
    # His first edit: the tab becomes a normal one (N1).
    view.type("It froze.")
    check("P-6 typed in: no longer scratch, dirty (a close asks)",
          not view.scratch and view.is_dirty(), repr(view.scratch))
    view.type(" Twice.")
    check("P-6 later edits change nothing more", not view.scratch)
    other = window.add(View())
    other.scratch = True
    other.type("x")
    check("P-6 another scratch view typed in stays scratch", other.scratch)
    # A long find log: the size line, counting itself.
    F.TRACE[:] = ["%04d %s" % (i, "x" * 1200) for i in range(F.TRACE_MAX)]
    big = report(window).text
    said = re.search(r"This report is (\d+) characters before your "
                     r"additions; a GitHub issue holds at most 65,536 -- "
                     r"shorten it before you paste it\.", big)
    check("P-6 above 50,000 characters, the size line, its count true",
          said is not None and int(said.group(1)) == len(big)
          and big.split("\n")[2] == said.group(0), repr(len(big)))
    del F.TRACE[:]
    # The channel, when Sublime has it.
    sublime.channel = lambda: "stable"
    try:
        channel = section(report(window).text, "### Environment")[1]
    finally:
        del sublime.channel
    check("P-6 the channel, when there is one",
          channel.startswith("Sublime Text   4213 stable, "), channel)
    # The version line, per install.
    meta = os.path.join(TMP, "Franz-Eric Sill", "Ünterlagen", "PdfPaneDev")
    os.makedirs(os.path.join(meta, "core"))
    with open(os.path.join(meta, "package-metadata.json"), "w") as f:
        json.dump({"version": "1.0.0", "url": "x"}, f)
    packed = os.path.join(TMP, "Franz-Eric Sill", "X.sublime-package")
    with zipfile.ZipFile(packed, "w") as z:
        z.writestr("package-metadata.json", json.dumps({"version": "1.0.0"}))
        z.writestr("core/status.py", "")
    cases = (
        ("metadata in the folder", meta, "1.0.0 (Package Control)"),
        ("metadata in the zip", packed, "1.0.0 (Package Control)"),
        ("a non-ASCII branch", git_root("g1", b"ref: refs/heads/f\xfcr\n",
                                        {b"refs/heads/f\xfcr": HEX}),
         "git abcdef0 (f?r)"),
        ("a branch in packed-refs", git_root(
            "g2", b"ref: refs/heads/main\n",
            packed=b"# pack-refs with: peeled\n" + HEX
            + b" refs/heads/main\n"), "git abcdef0 (main)"),
        ("a detached HEAD", git_root("g3", HEX + b"\n"), "git abcdef0"),
        ("reftable", git_root("g4", b"ref: refs/heads/.invalid\n"),
         "unknown"),
        ("a worktree (.git a file)", git_root("g5", b"", dot_git_file=True),
         "unknown"))
    for label, root, said in cases:
        got = version_of(root)
        check("P-6 version, %s: %s" % (label, said),
              re.match(r"%s, loaded at \d\d:\d\d:\d\d -- %s$"
                       % (re.escape(said), re.escape(root)), got) is not None,
              repr(got))


# ----------------------------------------------------------------------
# P-7: no forbidden I/O
# ----------------------------------------------------------------------

IO = []


def forbidden_path(path):
    if isinstance(path, int):
        return False
    try:
        path = os.fsdecode(path)
    except TypeError:
        return False
    low = path.lower()
    return (low.endswith((".pdf", ".tex", ".synctex.gz"))
            or low.startswith(("\\\\wsl.localhost", "\\\\wsl$"))
            or os.path.abspath(path).startswith(DOCS))


@contextlib.contextmanager
def guarded_io():
    """Each file call on a document, a .tex, a WSL path or the fixture's
    folder records itself and raises."""
    del IO[:]
    saved = []

    def trap(owner, name):
        real = getattr(owner, name)
        saved.append((owner, name, real))

        def call(path, *args, **kwargs):
            first = path[0] if name == "Popen" and isinstance(
                path, (list, tuple)) else path
            if forbidden_path(first):
                IO.append((name, first))
                raise OSError("Status touched %r" % (first,))
            return real(path, *args, **kwargs)
        setattr(owner, name, call)
    for owner, name in ((os, "stat"), (os.path, "isfile"),
                        (os.path, "exists"), (os.path, "isdir"),
                        (os.path, "getsize"), (os, "listdir"),
                        (builtins, "open"), (subprocess, "Popen")):
        trap(owner, name)
    try:
        yield
    finally:
        for owner, name, real in saved:
            setattr(owner, name, real)


@row("P-7")
def no_io():
    tabs = scene()
    window = tabs.window
    tex = window.add(View(path=doc("main.tex")))
    for front in (tabs.live, tex):
        window.front = front
        with guarded_io():
            with forbidden():
                P.PdfPaneStatusCommand(window).run()
                P.PdfPaneReportBugCommand(window).run()
        check("P-7 Status and the Report in %s touch no document file"
              % os.path.basename(front.file_name() or "paper.pdf"),
              IO == [] and RECORD == [], repr((IO, RECORD)))


def main():
    try:
        for name, function in ROWS:
            if ONLY and name not in ONLY:
                continue
            try:
                function()
            except Exception:
                import traceback
                traceback.print_exc()
                check("%s ran to its end" % name, False)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    print("")
    print("%d failed" % len(FAIL) if FAIL else "all passed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())

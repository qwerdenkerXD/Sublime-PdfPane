"""Tool trouble on every surface (synctex-status design.md, Round 3, R3-10):
what kept mutool, Poppler or synctex from being used is carried from the
probe that saw it to every surface that reports a tool missing -- the
status bar, the console, the quick panel, PdfPane: Status (its Tools and
SyncTeX parts), the Poppler announcement, the outline, printing, forward
and inverse search, and Find All -- and each says what is true. Rows tt1-tt16
and q3b's viewer half; the renderer's rows are tests/test_renderer.py's
TestToolTrouble, the bar note's tools/harness/status_probe.py, the pins
tests/test_wiring.py's tp20, tp24 and tp25.

Discovery is real (discover_backend, its _discover run here, drained);
the tools are not: run_raw answers what each row says and every other argv
as a program that is not there, sys.platform is patched for Windows, and
mutool's JavaScript check answers as the row says. WSL's answers are the
captured bytes: the execvpe line of a tool WSL does not have
(synctex-status/capture, made through interop from inside WSL; the bare
name from Windows is expected to read the same, not measured) and
tests/fixtures/wsl-nodistro.stdout at rc 4294967295 (his machine's; that a
bare-name probe with no default distribution prints the same class of
diagnostic is assumed, not measured: R3-11). tt15 runs a real script that
hangs, and kills it by a verified pid if the probe's own kill did not.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 tool_trouble_probe.py [ROW ...]
"""
import contextlib
import io
import re
import os
import signal
import sys
import tempfile
import threading
import time
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import matches_probe as MP
from matches_probe import check
import PdfPane.core.viewer as V
import PdfPane.core.renderer as R
import PdfPane.core.pdfpane as P
import PdfPane.core.status as S
import PdfPane.core.matches as M
import PdfPane.core.printing as PR

ROWS = []


def row(name):
    def register(function):
        ROWS.append((name, function))
        return function
    return register


# ------------------------------------------------------------- the world

FNF = (None, b"", b"", "could not be started: FileNotFoundError: x")
TIMEOUT = (-1, b"", b"", "timed out")
FOLDER = (None, b"", b"", "could not be started: PermissionError: [Errno 13] "
          "Permission denied: '/usr/bin'")
NODISTRO_BYTES = open(os.path.join(MP.FIX, "wsl-nodistro.stdout"), "rb").read()
NODISTRO = (4294967295, NODISTRO_BYTES, b"", None)
CUT = str(R.wsl_line(NODISTRO_BYTES))        # the bar's cut form, with "…"
SAID = ("Es ist keine Distribution mit dem angegebenen Namen vorhanden "
        "(WSL_E_DISTRO_NOT_FOUND)")
#: A diagnostic of wsl.exe's that is not on the tool map's whitelist of
#: definite answers (R-VERDICT, W5): a failure, said in WSL's words.
UNEXPECTED_BYTES = ("Catastrophic failure\r\nError code: "
                    "Wsl/Service/E_UNEXPECTED\r\n").encode("utf-16-le")
UNEXPECTED = (4294967295, UNEXPECTED_BYTES, b"", None)
CUT_U = str(R.wsl_line(UNEXPECTED_BYTES))
DENIED = (1, b"", b"<3>WSL (3961545 - Relay) ERROR: CreateProcessCommon:881: "
          b"execvpe(/usr/bin) failed: Permission denied\n", None)
def fix(name):
    """A set path's remedy off Windows (V2, xplat-fix part 1): the palette
    command for the tools it chooses (mutool, synctex), then no fallback."""
    choose = " (%s)" % R.CHOOSE_TOOLS if name in ("mutool", "synctex") \
        else ""
    return (" Fix or clear that setting%s; PdfPane will not fall back to a "
            "different %s." % (choose, name))
#: On Windows the remedy promises no fallback (the tool map's R-AUTO).
FIX_WIN = " Fix or clear that setting (%s)." % R.CHOOSE_TOOLS
HINT = ("\n\nTo stop PdfPane taking over .pdf tabs, run 'PdfPane: Disable "
        "auto-open' from the command palette.\n")
#: The tool map's R-TEXT on Windows (step 5, knowingly changed from the
#: install help): the places looked in, then each verdict's remedy.
# Since xplat-fix part 1 §E each place's absent tools are said once.
WIN_SAID_SEARCH = (
    "No mutool or pdftoppm on the PATH Sublime started with; WSL could not "
    "run it: %s.\nInstall mutool for Windows (see PdfPane's README), then "
    "restart Sublime. To choose a mutool PdfPane did not find: %s."
    % (SAID, R.CHOOSE_TOOLS))
U_STATUS = "PdfPane: no PDF renderer found -- see the console (ctrl+`)"
LOST = "searching, links, annotations, the outline, the scheme, readable and invert appearances and SyncTeX"
SEE_STATUS_TAIL = ' -- ' + R.SEE_STATUS


def wsl_absent(name):
    """The captured answer of WSL for a tool it does not have."""
    return (1, b"", b"<3>WSL (778773 - Relay) ERROR: CreateProcessCommon:881: "
            b"execvpe(%s) failed: No such file or directory\n"
            % name.encode(), None)


def banner(name, version="24.02.0"):
    return (0, b"", ("%s version %s\n" % (name, version)).encode(), None)


#: The tool map's world: WSL's default distribution, as the cross step's one
#: spawn names it, and the distribution a set path inside WSL names.
DEFAULT = "Ubuntu"


def wsl(name):
    """WSL's part of a lookup, as the tool map runs it: a set path inside
    WSL probed in the distribution it names (`-d`); a bare name -- a
    Windows PDF's search -- is the cross step's one spawn in WSL's default
    distribution (`command -v`)."""
    if name.startswith("/"):
        return ("wsl.exe", "-d", DEFAULT, "-e", name, "-v")
    return ("wsl.exe", "-e", "/bin/sh", "-c",
            "echo $WSL_DISTRO_NAME; command -v %s" % name)


#: A path inside WSL on Windows names its distribution (R-VALUE).
WSL_NOPE = "\\\\wsl.localhost\\%s\\usr\\bin\\nope" % DEFAULT


POPPLER = {(name, "-v"): banner(name)
           for name in ("pdftoppm", "pdfinfo", "pdftotext")}
MUTOOL = {("mutool", "-v"): banner("mutool", "1.23.10")}
SYNCTEX_OK = (0, b"This is SyncTeX command line utility, version 1.5\n", b"",
              None)

#: The spawn's walk (renderer.spawn_sees) sees what this world's run_raw
#: has (world() widens it to the bare names it answers): every program it
#: answers as not there (FileNotFoundError) is not on the PATH either. The host's own /usr/bin/mutool, pdftoppm and synctex
#: are never seen -- a seen file's FileNotFoundError is a launch error
#: since the review of 172929e (F1), so a real walk here would turn "not
#: there" into "could not start".
R.spawn_sees = lambda exe: None

def hide_candidates(*names):
    """The candidate folders' files of `names` read as not there (the host's
    /usr/bin/synctex is not this world's): a FileNotFoundError of a file
    isfile saw is a launch error (the review of 172929e). Returns the undo."""
    real_isfile = os.path.isfile
    hidden = {os.path.join(folder, name)
              for folders in R._CANDIDATE_DIRS.values() for folder in folders
              for name in names}
    os.path.isfile = lambda path: path not in hidden and real_isfile(path)

    def undo():
        os.path.isfile = real_isfile
    return undo


RUNS = []                       # every argv run_raw was asked, this world
JS_OK = [True]                  # mutool's JavaScript check passes
STATUS = []                     # the status bar, as sublime.status_message
PANELS = []                     # quick panels' items
sublime.status_message = STATUS.append
sublime.show_quick_panel = lambda window, items, *a, **k: PANELS.append(
    sublime.checked_quick_panel(items, *a, **k))


def _run_js(self, script, pdf, *args, **kwargs):
    if JS_OK[0]:
        return 0, "ok\n", ""
    return 1, "", "unknown command: run"


REAL_RUN_JS = R.MuPdfBackend._run_js
R.MuPdfBackend._run_js = _run_js


@contextlib.contextmanager
def world(answers=None, platform=None, distro=""):
    """run_raw answering `answers` (argv tuple -> answer), every other
    argv as a program that is not there; sys.platform as `platform`.
    (`distro`: F15's default-distribution ask, gone with the tool map --
    WSL's answers are run_raw's now; kept for the rows' calls.)"""
    answers = dict(answers or {})
    real = (sys.platform, R.run_raw)

    def run_raw(argv, timeout=120):
        RUNS.append(list(argv))
        answer = answers.get(tuple(argv), FNF)
        if argv[:3] == ["wsl.exe", "-e", "/bin/sh"] \
                and b"execvpe" in (answer[2] or b""):
            # WSL has no such tool: its default distribution names itself
            # and `command -v` finds none.
            return 1, DEFAULT.encode() + b"\n", b"", None
        return answer
    R.run_raw = run_raw
    # The walk sees a bare name this world answers as there (anything but
    # FileNotFoundError: a launch error included), and nothing else.
    R.spawn_sees = lambda exe: ("/fake/bin/" + exe) if answers.get(
        (exe, "-v"), FNF) is not FNF else None
    # And a candidate folder's tool file is there only when this world
    # answers it (the host's /usr/bin/mutool is not this world's). The
    # host's search seams are this world's too (xplat-fix part 2, F-seam):
    # the candidate folders the constant's, never expanded (no home's
    # ~/.local/bin is read), the walk none; any other host file a lookup
    # looks at raises.
    real_isfile = os.path.isfile
    real_seams = (R._candidate_dirs, R._exec_path)
    candidates = {os.path.join(folder, name)
                  for folders in R._CANDIDATE_DIRS.values()
                  for folder in folders
                  for name in ("mutool", "pdftoppm", "pdfinfo", "pdftotext",
                               "pdftocairo", "synctex")}
    R._candidate_dirs = lambda platform_name, name: list(
        R._CANDIDATE_DIRS.get(platform_name, []))
    R._exec_path = lambda name: []

    tools = ("mutool", "pdftoppm", "pdfinfo", "pdftotext", "pdftocairo",
             "synctex")

    def isfile(path):
        # A tool file anywhere -- a candidate folder's, a set path's
        # sibling -- is there only when this world answers it, and the
        # host's is never read; any other host file raises.
        if path in candidates or os.path.basename(str(path)) in tools:
            return answers.get((path, "-v"), FNF) is not FNF
        if not str(path).startswith("/") or os.path.realpath(path).startswith(
                os.path.realpath(tempfile.gettempdir()) + "/"):
            return real_isfile(path)
        raise AssertionError("F-seam: the world looked at the host's %r"
                             % (path,))
    os.path.isfile = isfile
    if platform:
        sys.platform = platform
    try:
        yield
    finally:
        sys.platform, R.run_raw = real
        R.spawn_sees = lambda exe: None
        R._candidate_dirs, R._exec_path = real_seams
        os.path.isfile = real_isfile


def settings(**kw):
    s = V.settings()
    for key in ("mutool_path", "pdftoppm_path", "synctex_path", "backend"):
        s.erase(key)
    for key, value in kw.items():
        s.set(key, value)


@contextlib.contextmanager
def holding(held):
    """viewer's threading.Thread, for the block: each thread's (target,
    args) kept in `held`, not started."""
    class Held:
        def __init__(self, target=None, args=(), daemon=None, **kw):
            self.call = (target, args)

        def start(self):
            held.append(self.call)
    fake = types.SimpleNamespace(**{name: getattr(threading, name)
                                    for name in dir(threading)
                                    if not name.startswith("__")})
    fake.Thread = Held
    real = V.threading
    V.threading = fake
    try:
        yield held
    finally:
        V.threading = real


def land(held, out=None):
    """Run the held discoveries here, then the UI thread's timers."""
    out = out or io.StringIO()
    with contextlib.redirect_stdout(out):
        for target, args in held:
            target(*args)
        sublime.drain()
    return out.getvalue()


def discover():
    """A real discovery under the settings now: discover_backend(force),
    its _discover run here and drained. Returns its console."""
    held = []
    with holding(held):
        V._discovery_started = False
        V.discover_backend(force=True)
    return land(held)


def reset():
    """A clean slate, through _discovered (R3-10)."""
    settings()
    V.forget_synctex()
    V._discovered(None, None)
    V._discovery_key = None
    V._discovery_started = False
    P._offered_disable = False
    JS_OK[0] = True
    del STATUS[:], PANELS[:], RUNS[:]


def look(answers=None, platform=None, distro="", js_ok=True, **kw):
    """reset, set `kw`, discover in that world (mutool's JavaScript check
    answering `js_ok`): its console."""
    reset()
    JS_OK[0] = js_ok
    settings(**kw)
    with world(answers, platform, distro):
        return discover()


def no_backend_report():
    """report_no_backend's own status and console, apart from
    discovery's."""
    del STATUS[:]
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        V.report_no_backend()
    return list(STATUS), out.getvalue()


class PanelWindow:
    def show_quick_panel(self, items, *a, **k):
        PANELS.append(sublime.checked_quick_panel(items, *a, **k))


def panel_row0(path=None):
    """The no-renderer panel's first row: its details (a QuickPanelItem's,
    xplat-fix part 1 §E: the details themselves, which Sublime reads as
    HTML, never the list fallback's join), or the plain list's second field
    (no verdicts: today's text). The panel is shown through PdfPane's own
    route and checked as Sublime checks it (v32-F1)."""
    del PANELS[:]
    P._offered_disable = False
    P.offer_disable_auto_open(PanelWindow(), path)
    first = PANELS[-1][0]
    return first.details if isinstance(first, sublime.QuickPanelItem) \
        else first[1]


def row0_of(text):
    """Row 0's details for a console text "sentence\nremedies": the
    sentence, then the remedies and how the declined PDF comes back."""
    sentence, remedies = text.split("\n")
    return [sentence, "%s %s" % (remedies, R.REOPEN_DECLINED)]


def merged(*answers):
    """One answers dict of several."""
    out = {}
    for one in answers:
        out.update(one)
    return out


class FakeView(sublime.ViewPhantoms):  # the buffer's phantoms (harness)
    def __init__(self):
        self._settings = sublime._Settings()

    def viewport_extent(self): return (800.0, 600.0)
    def em_width(self): return 8.0
    def line_height(self): return 16.0
    def layout_extent(self): return (800.0, 600.0)
    def file_name(self): return None
    def id(self): return 999
    def is_valid(self): return True
    def settings(self): return self._settings
    def window(self): return None


def self_check():
    """This system's renderer lines as PdfPane: Status says them (its Tools
    part, status.tools_lines): from "backend" to its synctex label, the
    block's indent taken off."""
    lines = S.tools_lines()[1:]
    end = next(i for i, l in enumerate(lines) if l.startswith("    synctex"))
    return [l[4:] for l in lines[:end]]


def looked_line():
    return "looked for at %s; %s" % (
        time.strftime("%H:%M", time.localtime(V.looked_at())), R.LOOK_AGAIN)


def poppler_lines():
    return ["backend           poppler (native)",
            "tools             pdfinfo 24.02.0, pdftoppm 24.02.0, "
            "pdftotext 24.02.0",
            "argv prefix       pdftoppm",
            "outline / invert  no / no",
            "cost per page     5.4x MuPDF"]


#: R-TEXT's remedies on Windows (step 5): "then restart Sublime" after an
#: install, and an entry's own fix -- true beside WSL's diagnostic, which
#: R3-10's old-remedy check is not about.
R_TEXT_REMEDY = re.compile(
    r"Install mutool [^.]*\(see PdfPane's README\), then restart Sublime\."
    r"|Fix or clear \S+ \(%s\)\." % re.escape(R.CHOOSE_TOOLS))


def no_old_remedy(text, kind):
    """The old remedies are absent for `kind` (R3-10's bound fixtures)."""
    text = R_TEXT_REMEDY.sub("", text)
    bad = ["NOT FOUND", "Searched", "killed by signal",
           "could not be started: timed out"]
    if kind not in ("refused", "unstartable", "broken"):
        bad.append("Fix or clear")
    if kind in ("wsl_said", "file"):
        bad += ["did not answer", "may be installed", "estart",
                "looks again"]
    return [b for b in bad if b in text]


def status_tab():
    """Status's synctex lines for this system's place (Tools, V.
    synctex_binary_lines), after the probe ran live: it reads the cache
    only."""
    V.synctex_probe()
    return V.synctex_binary_lines(V.all_locations()[0])


def sync_missing():
    """_sync_missing_tool's status, its modal's text (or None), console."""
    said = {"status": None, "modal": None}

    class Fake:
        _sync_told = set()
        path = None                 # this system's synctex (the tool map)

        def _set_sync_status(self, line):
            said["status"] = line

        # The Viewer's signatures as they are now: forward search's teller
        # rides through both (the forward line on the .tex, 2026-11-23).
        def _forward_line(self, line, tell_source=None):
            said["status"] = line

        def _sync_cannot(self, key, short, long, loud, tell_source=None):
            said["status"] = short
            said["modal"] = long
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        V.Viewer._sync_missing_tool(Fake(), loud=True)
    return said["status"], said["modal"], out.getvalue()


# ------------------------------------------------------------------ rows

# The renderer's cases, each a discovery: (label, kwargs of look()).
U_LINUX = dict()
REFUSED = dict(mutool_path="/usr/bin/nope")
FAILED = dict(mutool_path="/opt/x/mutool",
              answers={("/opt/x/mutool", "-v"): TIMEOUT})
UNSTARTABLE = dict(mutool_path="/usr/bin", answers={("/usr/bin", "-v"): FOLDER})
WSL_SAID_SEARCH = dict(platform="win32", answers={
    wsl(name): NODISTRO for name in ("mutool", "pdftoppm")})
WSL_SAID_SETTING = dict(platform="win32", mutool_path=WSL_NOPE,
                        answers={wsl("/usr/bin/nope"): NODISTRO})
BOTH = dict(mutool_path="/usr/bin/nope", pdftoppm_path="/opt/nope/pdftoppm")
UNUSABLE = dict(answers=MUTOOL, js_ok=False)
UNUSABLE_LINE = ("ignoring a mutool that failed its JavaScript check: unknown "
                 "command: run")

REFUSED_LINE = ("mutool_path is set to '/usr/bin/nope', which does not run as "
                "mutool." + fix("mutool"))
FAILED_LINE = ("mutool_path is set to '/opt/x/mutool', and PdfPane stopped "
               "its probe after 20 s.")
UNSTARTABLE_LINE = ("mutool_path is set to '/usr/bin', which could not be "
                    "started (PermissionError: [Errno 13] Permission denied: "
                    "'/usr/bin')." + fix("mutool"))
WSL_SAID_LINE = ("mutool_path is set to %r, and WSL could not be "
                 "asked for it: %s." % (WSL_NOPE, SAID))
SEARCH_SAID = ("no %s on PATH answered, and WSL could not be asked for it: "
               "%s.")
PDFTOPPM_LINE = ("pdftoppm_path is set to '/opt/nope/pdftoppm', which does "
                 "not run as pdftoppm." + fix("pdftoppm"))


#: (c)'s text off Windows (xplat-fix part 1 §E): R-TEXT's, as on Windows --
#: the verdicts (each place's absent tools once), then the remedies;
#: LINUX_HELP and WIN_HELP, the install commands, are gone.
SEARCHED = ("the PATH Sublime started with or in /usr/local/bin, /usr/bin, "
            "/bin, /home/linuxbrew/.linuxbrew/bin or ~/.local/bin")
NO_PDFTOPPM = "no pdftoppm on " + SEARCHED
UNFOUND = "To choose a mutool PdfPane did not find: %s." % R.CHOOSE_TOOLS
FIX_MUTOOL = "Fix or clear mutool_path (%s)." % R.CHOOSE_TOOLS
U_TEXT = ("No mutool or pdftoppm on %s.\nInstall mutool (see PdfPane's "
          "README), then restart Sublime. %s" % (SEARCHED, UNFOUND))
REFUSED_TEXT = ("mutool_path is set to '/usr/bin/nope', which does not run as "
                "mutool; %s.\n%s" % (NO_PDFTOPPM, FIX_MUTOOL))
FAILED_TEXT = ("mutool_path is set to '/opt/x/mutool', and PdfPane stopped its "
               "probe after 20 s; %s.\nRestart Sublime to ask again. %s"
               % (NO_PDFTOPPM, UNFOUND))
UNSTARTABLE_TEXT = ("mutool_path is set to '/usr/bin', which could not be "
                    "started (PermissionError: [Errno 13] Permission denied: "
                    "'/usr/bin'); %s.\n%s" % (NO_PDFTOPPM, FIX_MUTOOL))
BOTH_TEXT = ("mutool_path is set to '/usr/bin/nope', which does not run as "
             "mutool; pdftoppm_path is set to '/opt/nope/pdftoppm', which "
             "does not run as pdftoppm.\n%s Fix or clear pdftoppm_path."
             % FIX_MUTOOL)
UNUSABLE_TEXT = ("Linux has a mutool that failed its JavaScript check: "
                 "unknown command: run; %s.\nReplace mutool, or choose "
                 "another mutool (%s)." % (NO_PDFTOPPM, R.CHOOSE_TOOLS))


def console(lines, helptext, again):
    return ("PdfPane: no PDF renderer found.\n"
            + ("\n".join(lines) + "\n\n" if lines else "") + helptext
            + ("\n" + R.LOOK_AGAIN if again else "") + HINT)


@row("tt1")
def _():
    """tt1: report_no_backend's own status and console, whole-text, apart
    from discovery's lines: U byte-identical to today's; each kind's line
    first, then the help; LOOK_AGAIN only where a setting or a probe a new
    look can change is named -- never for WSL's own diagnostic, as a
    search or as a setting (Re-check R10)."""
    for label, case, status, lines, helptext, again, kind in (
            ("U", U_LINUX, U_STATUS, [], U_TEXT, False, None),
            ("refused", REFUSED, "PdfPane: no PDF renderer -- mutool_path "
             "does not work; see the console (ctrl+`)", [REFUSED_LINE],
             REFUSED_TEXT, True, "refused"),
            ("failed", FAILED, "PdfPane: no PDF renderer -- mutool_path did "
             "not answer; see the console (ctrl+`)", [FAILED_LINE],
             FAILED_TEXT, True, "failed"),
            ("unstartable", UNSTARTABLE, "PdfPane: no PDF renderer -- "
             "mutool_path could not be started; see the console (ctrl+`)",
             [UNSTARTABLE_LINE], UNSTARTABLE_TEXT, True, "unstartable"),
            ("wsl_said search", WSL_SAID_SEARCH, U_STATUS,
             [SEARCH_SAID % ("mutool", SAID), SEARCH_SAID % ("pdftoppm", SAID)],
             WIN_SAID_SEARCH, False, "wsl_said"),
            ("wsl_said setting", WSL_SAID_SETTING, "PdfPane: no PDF renderer "
             "-- WSL could not be asked for mutool_path; see the console "
             "(ctrl+`)", [WSL_SAID_LINE], WSL_SAID_LINE[:-1] + "; no pdftoppm "
             "on the PATH "
             "Sublime started with.\nFix or clear mutool_path (%s)."
             % R.CHOOSE_TOOLS, False, "wsl_said"),
            ("both settings", BOTH, "PdfPane: no PDF renderer -- mutool_path "
             "does not work; pdftoppm_path does not work; see the console "
             "(ctrl+`)", [REFUSED_LINE, PDFTOPPM_LINE], BOTH_TEXT, True,
             "refused"),
            # review F4 (V6): a mutool that fails its JavaScript check is a
            # probe a new look can change: LOOK_AGAIN shows.
            ("unusable", UNUSABLE, "PdfPane: no PDF renderer -- mutool "
             "failed its JavaScript check; see the console (ctrl+`)",
             [UNUSABLE_LINE], UNUSABLE_TEXT, True, "unusable")):
        said = look(**case)
        got_status, got_console = no_backend_report()
        # On every OS (R-TEXT, step 5; xplat-fix part 1 §E) the console's
        # text is the verdicts and their remedies: the entries' lines are
        # not repeated there. report_no_backend() has no path, so no
        # "Then open the PDF with PdfPane: Open PDF." (XP-V6d).
        want = console([], helptext, again)
        check("tt1 %s: the status bar" % label, got_status == [status],
              repr(got_status))
        check("tt1 %s: the console, whole" % label,
              got_console == want and not no_old_remedy(got_console, kind),
              repr((got_console, want)))
        check("tt1 %s: discovery's own lines are the entries'" % label,
              said == "".join("PdfPane: %s\n" % line for line in lines
                              if not line.startswith("no ")),
              repr(said))


@row("tt2")
def _():
    """tt2: the quick panel's row 0 (xplat-fix part 1 §E, his "Quick panel,
    better text"): what is missing and where PdfPane looked, what to do,
    and how the declined PDF comes back -- the console's own parts, on
    every OS. Revert: the panel from tool_trouble (the short form)."""
    for label, case, want in (
            ("U", U_LINUX, row0_of(U_TEXT)),
            ("refused", REFUSED, row0_of(REFUSED_TEXT)),
            ("unstartable", UNSTARTABLE, row0_of(UNSTARTABLE_TEXT)),
            ("wsl_said setting", WSL_SAID_SETTING, row0_of(
                WSL_SAID_LINE[:-1] + "; no pdftoppm on the PATH Sublime "
                "started with.\n" + FIX_MUTOOL)),
            ("wsl_said search", WSL_SAID_SEARCH, row0_of(WIN_SAID_SEARCH))):
        look(**case)
        with world(None, case.get("platform")):   # the panel's own platform
            got = panel_row0()
        check("tt2 %s: row 0" % label, got == want, repr(got))


@row("XP-V6a")
def _():
    """XP-V6a (xplat-fix part 1 §E): the no-renderer panel's first row is
    a QuickPanelItem whose details are the console's parts -- on macOS too
    -- read through the harness's stand-in, never the list fallback's
    join; a set path's & and < come out escaped (Sublime reads the details
    as HTML); with no verdicts (a lookup that raised) today's text; a PDF
    on a network share on Windows: WSL cannot reach it, and no WSL remedy.
    Reverts: the panel from tool_trouble; the sentence dropped from the
    panel; no escape; home_and_verdicts without the share adjustment."""
    def published(verdicts):
        reset()
        V._publish_for(V._NATIVE, None, "the error", (),
                       resolution=R.Resolution(None, "the error", [],
                                               verdicts))
    odd = "/a&b/<x>/mutool"
    published([("macOS", "mutool", R.ENTRY_WRONG,
                "mutool_path is set to %r, which does not run as mutool. Fix "
                "or clear that setting (%s); PdfPane will not fall back to a "
                "different mutool." % (odd, R.CHOOSE_TOOLS), "mutool_path",
                odd),
               ("macOS", "pdftoppm", R.ABSENT, "", "", "")])
    with world(None, "darwin"):
        got = panel_row0()
    check("XP-V6a (macOS) row 0's details: the sentence, the remedies and "
          "how the PDF comes back; the set path escaped",
          got == ["mutool_path is set to '/a&amp;b/&lt;x&gt;/mutool', which "
                  "does not run as mutool; no pdftoppm on the PATH Sublime "
                  "started with or in /opt/homebrew/bin, /usr/local/bin, "
                  "/opt/local/bin or /usr/bin.",
                  "Fix or clear mutool_path (%s). %s" % (
                      R.CHOOSE_TOOLS, R.REOPEN_DECLINED)], repr(got))
    published([])
    with world(None, "darwin"):
        got = panel_row0()
    check("XP-V6a no verdicts: today's text", got == "install a renderer and "
          "it will work -- see the console", repr(got))
    published([("Windows", "mutool", R.ABSENT, "", "", ""),
               ("Ubuntu", "mutool", R.FOUND, "", "", ""),
               ("Windows", "pdftoppm", R.ABSENT, "", "", "")])
    real_on_share = R.on_share
    R.on_share = lambda path: bool(path)
    try:
        with world(None, "win32"):
            got = panel_row0("\\\\server\\share\\a.pdf")
    finally:
        R.on_share = real_on_share
    check("XP-V6a (Windows) a PDF on a network share: WSL cannot reach it, "
          "the Windows install only",
          got == ["No mutool or pdftoppm on the PATH Sublime started with; WSL "
                  "cannot reach a PDF on a network share.",
                  "Install mutool for Windows (see PdfPane's README), then "
                  "restart Sublime. %s %s" % (UNFOUND, R.REOPEN_DECLINED)],
          repr(got))


@row("tt3")
def _():
    """tt3: Status's renderer lines for this system, whole-text: no backend with a
    refused path and with WSL's own diagnostic (F2); a backend found with a
    refused path, a failed search, WSL's diagnostic (Poppler for Windows
    with no distribution: the commonest Windows install) and a file WSL
    does not have. "looked for at", LOOK_AGAIN and "restart" only beside a
    refused path or a failed search."""
    refused_lines = ["  " + line for line in REFUSED_TEXT.splitlines()]
    unusable_lines = ["  " + line for line in UNUSABLE_TEXT.splitlines()]
    win_lines = ["  " + line for line in WIN_SAID_SEARCH.splitlines()]
    poppler_win = dict(POPPLER)
    cases = (
        ("no backend + refused", REFUSED, lambda: (
            ["backend           NONE FOUND"] + refused_lines
            + [looked_line()])),
        ("no backend + wsl_said", WSL_SAID_SEARCH, lambda: (
            ["backend           NONE FOUND"] + win_lines)),
        ("found + refused", dict(REFUSED, answers=POPPLER), lambda: (
            poppler_lines() + ["not used          " + REFUSED_LINE,
                               looked_line()])),
        ("found + a failed search", dict(platform="win32", answers=merged(poppler_win, {wsl("mutool"): TIMEOUT})), lambda: (
            poppler_lines() + [
                "not used          mutool did not answer when PdfPane looked "
                "for it (PdfPane stopped its probe after 20 s); it may be "
                "installed.", looked_line()])),
        ("found + wsl_said", dict(platform="win32", answers=merged(poppler_win, {wsl("mutool"): NODISTRO})), lambda: (
            poppler_lines() + ["not used          "
                               + SEARCH_SAID % ("mutool", SAID)])),
        ("found + file", dict(platform="win32", answers=merged(poppler_win, {wsl("mutool"): wsl_absent("mutool")})), lambda: (
            poppler_lines() + [
                "not used          no mutool on PATH answered, and WSL's "
                "default distribution, Ubuntu, has none on its PATH."])),
        # review F4 (V6): `unusable` shows the time and LOOK_AGAIN.
        ("no backend + unusable (failed check)", UNUSABLE, lambda: (
            ["backend           NONE FOUND"] + unusable_lines
            + [looked_line()])))
    for label, case, want in cases:
        look(**case)
        got = self_check()
        text = "\n".join(got)
        extra = [] if "refused" in label or "failed" in label else [
            b for b in ("looked for at", "looks again", "estart")
            if b in R_TEXT_REMEDY.sub("", text)]
        check("tt3 %s" % label, got == want() and not extra,
              repr((got, want(), extra)))


@row("tt5")
def _():
    """tt5: the carry. A real discovery -> carry_out(vouched=True) -> a
    fresh generation's take_backend: the trouble, when it looked and the
    key it was published under survive, all plain. Three discoveries: a
    refused mutool_path with Poppler found, a failed search (a timeout
    Reason, with its `after`), and a search WSL answered with W1's real
    bytes (a wsl_line Reason). One discovery cannot hold a refused entry
    and a failed search with a backend found (a failed search of a Poppler
    tool leaves no Poppler), so they are three carries."""
    for label, case in (
            ("a refused mutool_path", dict(REFUSED, answers=POPPLER)),
            ("a failed search", dict(platform="win32", answers=merged(POPPLER, {wsl("mutool"): TIMEOUT}))),
            ("W1's bytes", dict(platform="win32", answers=merged(POPPLER, {wsl("mutool"): NODISTRO})))):
        look(**case)
        before = (V.discovery_trouble(), V.looked_at(), V._published_key)
        lines = io.StringIO()
        with contextlib.redirect_stdout(lines):
            out = P.carry_out(vouched=True)
        carried = out.get("backend")
        # The next generation: nothing published, then its take_backend.
        V._discovered(None, None)
        V._discovery_key, V._discovery_started = None, False
        V.take_backend(carried)
        after = (V.discovery_trouble(), V.looked_at(), V._published_key)
        plain = all(type(field) in (str, type(None))
                    for entry in after[0] for field in entry)
        check("tt5 %s: trouble, looked_at and published_key survive, plain"
              % label,
              carried is not None and "could not carry" not in lines.getvalue()
              and before[0] and after == before and plain
              and V._require_plain(carried, "backend") is carried
              and V._mutool_why == V._mutool_why_of(
                  [e for e in after[0] if e[0] == "mutool"], after[2]),
              repr((before, after, carried, lines.getvalue())))


@row("tt5b")
def _():
    """tt5b (F15): the re-discovery triggers are unchanged. A vouched
    reload while a discovery with a newer key is held: the new generation's
    _discovery_key is the carried "key" (the latest), so an unchanged-
    settings save starts no discovery, and a changed mutool_path starts
    one."""
    look(**dict(REFUSED, answers=POPPLER))
    published = V._published_key
    settings(mutool_path="/opt/newer/mutool")
    held = []
    with world(POPPLER), holding(held):
        V.discover_backend(force=True)
    newer = V._discovery_key
    out = P.carry_out(vouched=True)
    V._discovered(None, None)
    V._discovery_key, V._discovery_started = None, False
    V.take_backend(out.get("backend"))
    check("tt5b the new generation's key is the carried latest key",
          V._discovery_key == newer and V._published_key == published
          and newer != published and len(held) == 1,
          repr((V._discovery_key, newer, V._published_key, published)))
    started = []
    with holding(started), world(POPPLER), contextlib.redirect_stdout(
            io.StringIO()):
        P._settings_changed()
    check("tt5b an unchanged-settings save: _discover started 0 times",
          started == [], repr(started))
    settings(mutool_path="/opt/other/mutool")
    with holding(started), world(POPPLER), contextlib.redirect_stdout(
            io.StringIO()):
        P._settings_changed()
    check("tt5b a changed mutool_path: started once", len(started) == 1,
          repr(started))


# The SyncTeX cases: (label, settings, world, the binary's lines, the
# kind of the refusal or None, _sync_missing_tool's (status, modal)).
SYNC_REFUSED = ("synctex_path is set to '/usr/bin/nope', which does not run "
                "as synctex." + fix("synctex"))
SYNC_FAILED = ("synctex_path is set to '/opt/x/synctex', and PdfPane stopped "
               "its probe after 20 s.")
SYNC_WSL = ("synctex_path is set to %r, and WSL could not be "
            "asked for it: %s." % (WSL_NOPE, SAID))
SYNC_FOLDER = ("synctex_path is set to '/usr/bin', which could not be started "
               "(PermissionError: [Errno 13] Permission denied: '/usr/bin')."
               + fix("synctex"))
WSL_BIN = WSL_NOPE[:-len("\\nope")]
#: A native probe the OS killed (xplat-fix part 2, F.3): rc -9.
KILL = (-9, b"", b"", None)
#: A Windows launch error of the native synctex (PZ-win's twin).
WIN_LAUNCH = (None, b"", b"", "could not be started: PermissionError: "
              "[WinError 5] Access is denied")
SYNC_BROKEN = ("synctex_path is set to '/opt/x/synctex', which could not be "
               "used (it ended by SIGKILL before it answered)."
               + fix("synctex"))
#: L.5's tool-permanent row: a native synctex that could not start or could
#: not work is asked again at each use, and a retry cannot help.
SYNC_KILLED = ('  FAILED: PdfPane could not use synctex (it ended by SIGKILL '
               'before it answered) -- asked again at each use; fix it, or '
               'set "synctex_path".')
SYNC_WIN_LAUNCH = ('  FAILED: PdfPane could not start the Windows synctex '
                   '(PermissionError: [WinError 5] Access is denied) -- asked '
                   'again at each use; fix it, or set "synctex_path".')
#: tt-nt (xplat-fix part 2, F.10; PZ-nt's twin): a native Windows synctex
#: whose -v ends with a status (0xC0000135, a missing DLL) takes the same
#: permanent row, "could not use".
SYNC_WIN_STATUS = ('  FAILED: PdfPane could not use the Windows synctex (it '
                   'ended with status 0xC0000135, a missing DLL, before it '
                   'answered) -- asked again at each use; fix it, or set '
                   '"synctex_path".')
SYNC_TWIN = ("synctex_path is set to %r, a path inside WSL, which "
             "could not be started (WSL: Permission denied)." % WSL_BIN
             + FIX_WIN)
#: The search's own order (xplat-fix part 1, V1b): Linux's folders; on
#: Windows the PATH, then WSL's default distribution if there is one;
#: macOS's folders (no login shell is asked on any OS).
NOT_FOUND = ["  NOT FOUND. Install TeX Live or MiKTeX, or set "
             "\"synctex_path\".",
             "  Searched: the PATH Sublime started with, then /usr/local/bin, "
             "/usr/bin, /bin, /home/linuxbrew/.linuxbrew/bin and "
             "~/.local/bin."]
NOT_FOUND_WIN = NOT_FOUND[:1] + [
    "  Searched: the PATH Sublime started with, then WSL's default "
    "distribution, if there is one."]
NOT_FOUND_MAC = NOT_FOUND[:1] + [
    "  Searched: the PATH Sublime started with, then /opt/homebrew/bin, "
    "/usr/local/bin, /opt/local/bin and /usr/bin."]
U_SHORT = "PdfPane: synctex was not found -- install it or set \"synctex_path\""
U_LONG = ("PdfPane cannot do LaTeX synchronisation: the `synctex` program was "
          "not found.\n\nIt ships with TeX Live and MiKTeX. If it is "
          "installed somewhere unusual, set \"synctex_path\" in the PdfPane "
          "settings.\n\nRun \"PdfPane: Status\" for the details.")
AGAIN = "  " + R.SYNCTEX_LOOK_AGAIN


def failed(reason):
    return "  FAILED: %s -- not kept; it is asked again next time." % reason


def modal(line):
    return ("PdfPane cannot do LaTeX synchronisation: %s\n\nRun \"PdfPane: "
            "Status\" for the details." % line)


SYNC_CASES = (
    ("U absent", {}, dict(), NOT_FOUND, None, (U_SHORT, U_LONG)),
    ("refused", dict(synctex_path="/usr/bin/nope"), dict(),
     ["  " + SYNC_REFUSED, AGAIN], "refused",
     ('PdfPane: synctex_path does not work -- see "PdfPane: Status"',
      modal(SYNC_REFUSED))),
    ("failed", dict(synctex_path="/opt/x/synctex"),
     dict(answers={("/opt/x/synctex", "-v"): TIMEOUT}),
     [failed("timed out"), "  " + SYNC_FAILED], "failed",
     ("PdfPane: SyncTeX failed (timed out)", None)),
    ("wsl_said", dict(synctex_path=WSL_NOPE),
     dict(platform="win32", answers={wsl("/usr/bin/nope"): NODISTRO}),
     [failed(CUT), "  " + SYNC_WSL], "wsl_said",
     ("PdfPane: SyncTeX failed (%s)" % CUT, None)),
    ("unstartable, native", dict(synctex_path="/usr/bin"),
     dict(answers={("/usr/bin", "-v"): FOLDER}),
     [failed("could not be started"), "  " + SYNC_FOLDER, AGAIN],
     "unstartable", ("PdfPane: SyncTeX failed (could not be started)", None)),
    ("unstartable, its WSL twin", dict(synctex_path=WSL_BIN),
     dict(platform="win32", answers={wsl("/usr/bin"): DENIED}),
     ["  " + SYNC_TWIN, "  " + R.SYNCTEX_LOOK_AGAIN_WINDOWS], "unstartable",
     ('PdfPane: synctex_path could not be started -- see "PdfPane: Status"',
      modal(SYNC_TWIN))),
    # xplat-fix part 2, F-broken-refusal: a set path that started and was
    # killed is the set path's to fix: the unstartable branch's texts.
    ("broken, native", dict(synctex_path="/opt/x/synctex"),
     dict(answers={("/opt/x/synctex", "-v"): KILL}),
     [failed("ended by SIGKILL before it answered"), "  " + SYNC_BROKEN,
      AGAIN], "broken",
     ("PdfPane: SyncTeX failed (ended by SIGKILL before it answered)",
      None)),
    # tt6-kill: a searched synctex that was killed (L.5's tool-permanent
    # row): never "not kept; it is asked again next time" alone.
    ("U failed, a kill", {}, dict(answers={("synctex", "-v"): KILL}),
     [SYNC_KILLED], None,
     ("PdfPane: SyncTeX failed (ended by SIGKILL before it answered)",
      None)),
    # F.5 item 6: a Windows synctex launch error takes the same row (a
    # restart cannot help); WSL's default distribution has none.
    ("U failed, a Windows launch error", {},
     dict(platform="win32", answers={("synctex", "-v"): WIN_LAUNCH,
                                     wsl("synctex"): wsl_absent("synctex")}),
     [SYNC_WIN_LAUNCH], None,
     ("PdfPane: SyncTeX failed (could not be started)", None)),
    ("U failed, a timeout", {},
     dict(platform="win32", answers={wsl("synctex"): TIMEOUT}),
     [failed("timed out")], None, ("PdfPane: SyncTeX failed (timed out)",
                                   None)),
    ("U failed, WSL's diagnostic", {},
     dict(platform="win32", answers={wsl("synctex"): UNEXPECTED}),
     [failed(CUT_U)], None, ("PdfPane: SyncTeX failed (%s)" % CUT_U, None)),
    # The tool map's whitelist (R-VERDICT): WSL's definite answer that no
    # tool can run there is no failure -- not found.
    ("U, WSL unavailable", {},
     dict(platform="win32", answers={wsl("synctex"): NODISTRO}),
     NOT_FOUND_WIN, None, (U_SHORT, U_LONG)),
    ("U, a file WSL does not have (Q3)", {},
     dict(platform="win32", answers={wsl("synctex"): wsl_absent("synctex")}),
     NOT_FOUND_WIN, None, (U_SHORT, U_LONG)))


def synctex_world(kw, env):
    reset()
    settings(**kw)
    V.forget_synctex()
    return world(**env)


@row("tt6")
def _():
    """tt6: Status's synctex lines (Tools) for every R3-7 row,
    whole-text: a set path's own line, never NOT FOUND or Searched;
    SYNCTEX_LOOK_AGAIN under `refused` and `unstartable`, and not under a
    failure (which says "asked again next time")."""
    for label, kw, env, want, kind, _missing in SYNC_CASES:
        with synctex_world(kw, env):
            got = status_tab()
        text = "\n".join(got)
        check("tt6 %s" % label,
              got == want
              and (kind is None or not no_old_remedy(text, kind)),
              repr((got, want)))
    # V1b (xplat-fix part 1): macOS's Searched line names its folders; no
    # login shell is asked on any OS. HOME, ENV, BASH_ENV and ZDOTDIR are
    # an empty folder's, so a revert that lets one through reads no
    # profile of his.
    profile = ("HOME", "ENV", "BASH_ENV", "ZDOTDIR")
    real_env = {key: os.environ.get(key) for key in profile}
    with tempfile.TemporaryDirectory(prefix="tt6 home ") as home:
        os.environ.update(HOME=home, ENV=os.path.join(home, ".shrc"),
                          BASH_ENV=os.path.join(home, ".bashrc"),
                          ZDOTDIR=home)
        try:
            with synctex_world({}, dict(platform="darwin")):
                got = status_tab()
        finally:
            for key, value in real_env.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
    check("tt6 U absent, macOS: Searched names its folders", got
          == NOT_FOUND_MAC, repr(got))


@row("tt-nt")
def _():
    """tt-nt (xplat-fix part 2, F.10; PZ-nt's twin): a native Windows
    synctex whose -v ends with a status (0xC0000135) is not absent:
    Status's binary line is L.5's permanent row, "could not use"; forward
    and inverse search's line names the status (tt7's form), no modal.
    Revert: F.10's branch removed (NOT FOUND; "synctex was not found")."""
    env = dict(platform="win32", answers={
        ("synctex", "-v"): (0xC0000135, b"", b"", None),
        wsl("synctex"): wsl_absent("synctex")})
    with synctex_world({}, env):
        got = status_tab()
    check("tt-nt a Windows synctex that ended with a status: could not use",
          got == [SYNC_WIN_STATUS], repr(got))
    with synctex_world({}, env):
        V.synctex_probe()
        got = sync_missing()
    want = ("PdfPane: SyncTeX failed (ended with status 0xC0000135, a missing "
            "DLL, before it answered)", None)
    check("tt-nt forward and inverse search: the status named",
          got[:2] == want, repr((got[:2], want)))


@row("tt7")
def _():
    """tt7: forward and inverse search's missing-tool line and modal for
    each case: a set path that does not work says the setting, never "not
    found" or "set synctex_path"; a failed probe keeps "SyncTeX failed
    (<reason>)" (C4)."""
    for label, kw, env, _binary, kind, (status, long) in SYNC_CASES:
        with synctex_world(kw, env):
            V.synctex_probe()
            got = sync_missing()
        check("tt7 %s" % label, got[:2] == (status, long),
              repr((got[:2], (status, long))))

    # The rig's tool-trouble run: the loud refusal's console line had two
    # "PdfPane:" prefixes. The real _sync_cannot prints it with one; a text
    # of PdfPane's that has none still gets it.
    class Quiet:
        _sync_told = set()

        def _set_sync_status(self, line):
            pass

        def _forward_line(self, line, tell_source=None):
            pass
    for long, line in (
            (modal(SYNC_REFUSED), modal(SYNC_REFUSED).replace("\n", " ")),
            (U_LONG, U_LONG.replace("\n", " ")),
            ("There is no SyncTeX data for x.pdf.\n\nRebuild.",
             "PdfPane: There is no SyncTeX data for x.pdf.  Rebuild.")):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            V.Viewer._sync_cannot(Quiet(), "tool", "short", long, False)
        check("tt7 the console line has one PdfPane: (%s)" % line[:30],
              out.getvalue() == line + "\n"
              and "PdfPane: PdfPane" not in out.getvalue(),
              repr(out.getvalue()))


@row("tt8")
def _():
    """tt8 (F3): Find All, driven through _ask -> done by a real refused
    synctex_path probe: exactly one console line, cause `setting`; three
    ticks keep it with no further line; forget_synctex() and a tick lift
    it. A `failed` setting pauses `setting_probe` with the reason put in;
    unset, a timeout pauses `probe_failed` and WSL's own diagnostic
    `probe`."""
    def scene():
        s = MP.Scene(sidecar=True, needles={p: 1 for p in range(4)},
                     n_pages=4)
        lst = s.lst()
        M.tick()
        return s, lst

    reset()
    settings(synctex_path="/usr/bin/nope")
    s, lst = scene()
    try:
        out = io.StringIO()
        with world(), contextlib.redirect_stdout(out):
            V.synctex_probe()
            answer = V._lookup_answer(("tool",))
            s.look.pending.pop(0)(answer)
            for _ in range(3):
                M.tick()
                sublime.drain()
        lines = [l for l in out.getvalue().splitlines()
                 if "source links paused" in l]
        head = lst._head_text()
        check("tt8 a refused synctex_path through done: one line, `setting`",
              answer == ("absent",) and lst.pause == ("setting", None)
              and lines == ["PdfPane: Find All's source links paused -- "
                            "synctex_path does not work -- see \"PdfPane: "
                            "Status\""]
              and "synctex was not found" not in out.getvalue()
              and "install" not in head,
              repr((answer, lst.pause, lines, head)))
        V.forget_synctex()
        settings()
        M.tick()
        check("tt8 ... a settings change and a tick lift it",
              lst.pause is None, repr(lst.pause))
    finally:
        s.close()
    for label, kw, env, cause, text in (
            ("a failed synctex_path", dict(synctex_path="/opt/x/synctex"),
             dict(answers={("/opt/x/synctex", "-v"): TIMEOUT}),
             "setting_probe", 'synctex_path did not answer (timed out) -- see '
             '"PdfPane: Status", then Find All again'),
            ("U, a timeout", {}, dict(platform="win32", answers={
                wsl("synctex"): TIMEOUT}), "probe_failed",
             "synctex did not answer (timed out) -- Find All again to look "
             "again"),
            ("U, WSL's diagnostic", {}, dict(platform="win32", answers={
                wsl("synctex"): UNEXPECTED}), "probe",
             "synctex could not be run (%s) -- install it or set "
             "\"synctex_path\", then Find All again" % CUT_U),
            # review F4 (V7, C23): a native folder's short form already says
            # it could not be started; no "(could not be started)" after it.
            ("a native folder as synctex_path", dict(synctex_path="/usr/bin"),
             dict(answers={("/usr/bin", "-v"): FOLDER}), "setting_probe",
             'synctex_path could not be started -- see "PdfPane: Status", '
             'then Find All again')):
        reset()
        settings(**kw)
        s, lst = scene()
        try:
            out = io.StringIO()
            with world(**env), contextlib.redirect_stdout(out):
                V.synctex_probe()
                answer = V._lookup_answer(("tool",))
                s.look.pending.pop(0)(answer)
            said = lst._pause_text() if lst.pause else None
            check("tt8 %s: `%s`" % (label, cause),
                  lst.pause is not None and lst.pause[0] == cause
                  and said == text and "%s" not in said,
                  repr((lst.pause, said)))
        finally:
            s.close()


class Tab:
    """A Viewer of a draw-only backend, as the four sites read one."""

    def __new__(cls, backend, path="/tmp/x.pdf"):
        viewer = V.Viewer.__new__(V.Viewer)
        viewer.backend = backend
        viewer.path = path
        viewer.outline_state = "unsupported"
        viewer.sync_absent = False
        viewer.disk_allows = lambda what: True
        viewer.read_refused = lambda: False
        return viewer


class Subject:
    def __init__(self, path):
        self._settings = sublime._Settings()
        self._settings.set("pdf_pane_path", path)

    def settings(self): return self._settings
    def file_name(self): return None


class Window:
    def __init__(self):
        self.said = []

    def status_message(self, line):
        self.said.append(line)


def print_line(viewer):
    """What printing says at its pdftocairo check (printing 432)."""
    window = Window()
    real = (V.reader_state, V.for_view, PR._job)
    V.reader_state = lambda subject: "ready"
    V.for_view = lambda subject: viewer
    PR._job = None
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            PR.start_print(Subject(viewer.path), window)
    finally:
        V.reader_state, V.for_view, PR._job = real
    return window.said[-1] if window.said else None


def why_not(viewer):
    return S.why_not(viewer, V.settings())


def announce(viewer):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        V.Viewer.announce_backend(viewer)
    return out.getvalue().strip()


def sites(clause, name="x.pdf"):
    """The four sites' texts for `clause` ('' : today's)."""
    if clause:
        return ("PdfPane: %s is drawn by poppler, which can only render pages. "
                "No %s: %s." % (name, LOST, clause),
                "PdfPane: the poppler backend cannot read outlines; " + clause,
                PR.NEEDS_PDFTOCAIRO_BECAUSE % clause,
                "the poppler backend has no structured text -- inverse search "
                "needs MuPDF; " + clause)
    return ("PdfPane: %s is drawn by poppler, which can only render pages. "
            "No %s. Install mutool for those." % (name, LOST),
            "PdfPane: the poppler backend cannot read outlines; install "
            "mutool for that",
            PR.NEEDS_PDFTOCAIRO,
            "the poppler backend has no structured text -- inverse search "
            "needs MuPDF")


def read_sites(viewer):
    return (announce(viewer), P.outline_sentence(viewer), print_line(viewer),
            why_not(viewer))


@row("tt9")
def _():
    """tt9: Status's "usable here" reason (status.why_not): a refused
    synctex_path's short form in place of "the synctex binary was not
    found", and R3-4's clause after "needs MuPDF"."""
    with synctex_world(dict(synctex_path="/usr/bin/nope"), {}):
        V.synctex_probe()
    viewer = Tab(MP.FakeBackend())
    viewer.sync_absent = True
    # A sidecar: the reason after it is the binary's (status-report 3.1,
    # F-E: no sidecar is said first).
    viewer.sync_sidecar = "/tmp/x.synctex.gz"
    got = why_not(viewer)
    check("tt9 a refused synctex_path", got == 'synctex_path does not work '
          '(see Tools above)', repr(got))
    # Unset, and its probe found none (F-E reads the cache, not the load's
    # sync_absent).
    with synctex_world({}, {}):
        V.synctex_probe()
    viewer.sync_absent = True
    got = why_not(viewer)
    check("tt9 ... unset, absent: today's", got == "the synctex binary was "
          "not found", repr(got))
    look(**dict(REFUSED, answers=POPPLER))
    got = why_not(Tab(V.backend()))
    check("tt9 R3-4's clause", got == sites("mutool_path does not work"
                                            + SEE_STATUS_TAIL)[3], repr(got))


@row("tt3b")
def _():
    """The review's F4: on Windows Status's renderer lines for this system
    are the PDFs on Windows' own -- headed so, never "on this machine" --
    while a WSL distribution's PDFs open with its tools, in their own
    block."""
    look(**WSL_SAID_SEARCH)
    debian = V.location_named("debian", "Debian")
    debian.backend, debian.error = R.MuPdfBackend({"mutool": R.ToolSpec(
        "mutool", R.wsl_argv("Debian", "mutool"), "wsl", "mutool 1.23.10")}), \
        None
    try:
        with world({}, "win32"):
            got = S.tools_lines()
    finally:
        V._LOCATIONS.clear()
    debian = got.index("  Debian's PDFs") if "  Debian's PDFs" in got \
        else None
    check("tt3b (F4) on Windows, Debian's PDFs served: this system's block "
          "names its scope, Debian's its own tools, never 'on this machine'",
          got[0] == "  Windows PDFs"
          and got[1] == "    backend           NONE FOUND"
          and debian is not None
          and got[debian + 1] == "    backend           mupdf (wsl)"
          and not any("on this machine" in line for line in got),
          repr(got))


@row("tt10")
def _():
    """tt10 (A1): nothing set, a discovery probe that did not answer (a
    win32 timeout of wsl.exe -e mutool): the bar says so, never "install",
    and Status's block says none was found. The panel's first row is the
    console's text since xplat-fix part 1 §E (his "Quick panel, better
    text"): the places looked in -- WSL's default distribution could not
    be asked -- and each verdict's remedy, the Windows install among them
    (true: the Windows PATH has none). WSL's no-distribution diagnostic:
    the places and the install for Windows (true: there is no
    distribution to hold a tool)."""
    look(platform="win32", answers={wsl("mutool"): TIMEOUT})
    status, _console = no_backend_report()
    with world(None, "win32"):
        row0 = panel_row0()
    got = (status, row0, self_check()[0])
    want = (["PdfPane: no PDF renderer -- mutool did not answer; see the "
             "console (ctrl+`)"], [
                "No mutool or pdftoppm on the PATH Sublime started with; WSL's "
                "default distribution could not be asked: PdfPane stopped its "
                "probe after 20 s.",
                "Install mutool for Windows (see PdfPane's README), then "
                "restart Sublime. Restart Sublime to ask again. %s %s"
                % (UNFOUND, R.REOPEN_DECLINED)],
            "backend           NONE FOUND")
    check("tt10 a timeout: the fixed texts", got == want, repr(got))
    look(**WSL_SAID_SEARCH)
    status, _console = no_backend_report()
    with world(None, "win32"):
        row0 = panel_row0()
    got = (status, row0, self_check()[0])
    want = ([U_STATUS], row0_of(WIN_SAID_SEARCH), "backend           NONE "
            "FOUND")
    check("tt10 no distribution: the places looked in and the install for "
          "Windows", got == want, repr(got))


@row("tt11")
def _():
    """tt11 (A2, R3-4): the four sites -- announce_backend, outline_sentence,
    printing's pdftocairo line, _why_not -- for every case, whole-text, with
    Poppler found. Plus the settings changed from "poppler" to "auto" with
    the discovery not landed: the clause stays true (past tense)."""
    with_poppler = dict(answers=POPPLER)
    cases = (
        ("refused", dict(REFUSED, answers=POPPLER),
         "mutool_path does not work" + SEE_STATUS_TAIL),
        ("failed setting", dict(mutool_path="/opt/x/mutool", answers=merged(POPPLER, {("/opt/x/mutool", "-v"): TIMEOUT})),
         "mutool_path did not answer" + SEE_STATUS_TAIL),
        ("wsl_said setting", dict(platform="win32", mutool_path=WSL_NOPE,
                                  answers=merged(POPPLER, {
                                      wsl("/usr/bin/nope"): NODISTRO})),
         "WSL could not be asked for mutool_path" + SEE_STATUS_TAIL),
        ("failed search", dict(platform="win32", answers=merged(POPPLER, {wsl("mutool"): TIMEOUT})),
         "mutool did not answer" + SEE_STATUS_TAIL),
        ("unusable", dict(answers=merged(POPPLER, MUTOOL)),
         "mutool failed its JavaScript check" + SEE_STATUS_TAIL),
        ('"backend": "poppler"', dict(with_poppler, backend="poppler"),
         '"backend" was "poppler" when PdfPane looked for a renderer'),
        ("wsl_said search", dict(platform="win32", answers=merged(POPPLER, {wsl("mutool"): NODISTRO})), ""),
        ("file", dict(platform="win32", answers=merged(POPPLER, {wsl("mutool"): wsl_absent("mutool")})), ""),
        ("none", with_poppler, ""))
    for label, case, clause in cases:
        reset()
        JS_OK[0] = label != "unusable"
        settings(**{k: v for k, v in case.items()
                    if k not in ("answers", "platform")})
        with world(case.get("answers"), case.get("platform")):
            discover()
        JS_OK[0] = True
        backend = V.backend()
        got = read_sites(Tab(backend)) if backend is not None else None
        check("tt11 %s" % label,
              backend is not None and backend.name == "poppler"
              and got == sites(clause), repr((got, sites(clause))))
    look(**dict(with_poppler, backend="poppler"))
    settings(backend="auto")
    held = []
    with holding(held):
        V.discover_backend(force=True)
    got = read_sites(Tab(V.backend()))
    check("tt11 settings changed to \"auto\", the discovery not landed",
          len(held) == 1 and got == sites(
              '"backend" was "poppler" when PdfPane looked for a renderer'),
          repr(got))


class DrawOnly(MP.FakeBackend):
    """A tab's Poppler: it draws, and does nothing else."""
    name = "poppler"
    supports_stext = supports_invert = supports_outline = False
    supports_annotations = supports_links = False

    def can_print(self):
        return False


@row("tt11b")
def _():
    """tt11b (S4, F18): a tab opened under a refused mutool_path, and one
    under "backend": "poppler"; the setting is changed and a real discovery
    lands on MuPDF. The old tabs' outline, print and _why_not sentences
    name the backend found now and say to close EVERY tab of the file --
    the same from a Split View clone, whose Viewer is the buffer's. Never
    "install mutool"."""
    window = MP.FakeWindow()
    for label, case, change in (
            ("case 1", dict(REFUSED, answers=POPPLER), dict()),
            ("case 2", dict(answers=merged(POPPLER, MUTOOL),
                            backend="poppler"), dict())):
        look(**case)
        view, viewer = MP.fake_tab(window, 2, DrawOnly(),
                                   name="tt11b %s.pdf" % label)
        clone = MP.clone_of(window, view)
        settings(**change)
        with world(merged(POPPLER, MUTOOL)):
            discover()
        name = os.path.basename(viewer.path)
        clause = ("the mupdf backend is found now -- close every tab of %s "
                  "and open it again to use it" % name)
        want = list(sites(clause, name)[1:])
        # The backend found now can print: reopen, not install (review F6).
        want[1] = PR.NEEDS_PDFTOCAIRO_REOPEN % clause
        want = tuple(want)
        for which, of in (("the tab", view), ("its clone", clone)):
            tab = V.viewer_of(of)
            got = (P.outline_sentence(tab), print_line(tab), why_not(tab))
            check("tt11b %s, %s" % (label, which),
                  V.backend().name == "mupdf" and tab is viewer
                  and got == want
                  and not any("install mutool" in g for g in got),
                  repr((got, want)))
        MP.done_closing(viewer)
        window.remove(view)
        window.remove(clone)


@row("tt12")
def _():
    """tt12 (S3): a discovery held, then a newer key's discovery publishes,
    then the held one lands: dropped -- the newer backend and trouble
    stay -- and the waiters are drained once."""
    reset()
    settings(mutool_path="/usr/bin/nope")
    first, second, called = [], [], []
    with world(POPPLER):
        with holding(first):
            V.discover_backend(force=True)
        V.with_backend(lambda: called.append(1))
        settings()
        with holding(second):
            V.discover_backend(force=True)
        land(second)
        newer = (V.backend(), V.discovery_trouble(), V._published_key)
        land(first)
    check("tt12 the held run lands after a newer one: dropped, drained once",
          called == [1] and newer[0] is not None and newer[1] == ()
          and (V.backend(), V.discovery_trouble(), V._published_key) == newer
          and V._published_key == V._discovery_key,
          repr((called, newer, V.discovery_trouble())))


@row("tt12b")
def _():
    """tt12b (F14): the settings change after discover_backend took its key
    and before _discover runs: the run probes the overrides it was given,
    not the settings read again."""
    reset()
    settings(mutool_path="/opt/old/mutool")
    held = []
    with world(POPPLER):
        with holding(held):
            V.discover_backend(force=True)
        key = V._discovery_key
        settings(mutool_path="/opt/new/mutool")
        del RUNS[:]
        land(held)
    check("tt12b the run probes the path it was given",
          ["/opt/old/mutool", "-v"] in RUNS
          and ["/opt/new/mutool", "-v"] not in RUNS
          and V._published_key == key,
          repr((RUNS[:4], V._published_key)))


@row("tt13")
def _():
    """tt13 (S2): a synctex probe held, then forget_synctex() (a settings
    change) and a new synctex_path, then it lands: nothing is cached, and
    the next probe runs the new path."""
    reset()
    settings(synctex_path="/usr/bin/nope")
    real = V.find_tool
    inside, release, asked = threading.Event(), threading.Event(), []

    def held(name, override=None, **kw):
        asked.append(override)
        if len(asked) == 1:
            inside.set()
            release.wait(10)
        return real(name, override, **kw)
    results = []
    V.find_tool = held
    try:
        with world():
            worker = threading.Thread(
                target=lambda: results.append(V.synctex_probe()))
            worker.start()
            inside.wait(10)
            V.forget_synctex()
            settings(synctex_path="/opt/new/synctex")
            release.set()
            worker.join(10)
            known, refusal = V.synctex_known(), V.synctex_refusal()
            V.synctex_probe()
    finally:
        V.find_tool = real
    check("tt13 the held probe lands after a change: nothing cached",
          results == [("absent", None, None)] and known[0] == "unknown"
          and refusal is None
          and asked == ["/usr/bin/nope", "/opt/new/synctex"],
          repr((results, known, refusal, asked)))


@row("tt13b")
def _():
    """tt13b (review F4, V3): a synctex probe that FAILS, held, then a
    settings change and a new synctex_path, then it lands: its failure and
    refusal are not published into the new generation; its own caller
    still has its result."""
    reset()
    settings(synctex_path="/opt/x/synctex")
    real = V.find_tool
    inside, release, asked = threading.Event(), threading.Event(), []

    def held(name, override=None, **kw):
        asked.append(override)
        inside.set()
        release.wait(10)
        return real(name, override, **kw)
    results = []
    V.find_tool = held
    try:
        with world({("/opt/x/synctex", "-v"): TIMEOUT}):
            worker = threading.Thread(
                target=lambda: results.append(V.synctex_probe()))
            worker.start()
            inside.wait(10)
            V.forget_synctex()
            settings(synctex_path="/opt/new/synctex")
            release.set()
            worker.join(10)
            failure, refusal = V.synctex_failure(), V.synctex_refusal()
    finally:
        V.find_tool = real
    check("tt13b a held FAILED probe lands after a change: nothing published",
          results == [("failed", None, "timed out")] and failure is None
          and refusal is None, repr((results, failure, refusal)))


@row("tt17")
def _():
    """tt17 (review F1): a Find All list whose synctex probe FAILED -- a
    timeout, a launch error, WSL's own UTF-16 diagnostic -- crosses a
    plugin reload: its answers are plain data, and pdfpane.carry_out keeps
    the "matches" part."""
    for label, env in (
            ("a timeout", dict(answers={("synctex", "-v"): TIMEOUT})),
            ("a launch error", dict(answers={("synctex", "-v"): (
                None, b"", b"", "could not be started: PermissionError: "
                "[Errno 13] Permission denied: 'synctex'")})),
            ("WSL's diagnostic", dict(platform="win32", answers={
                wsl("synctex"): UNEXPECTED}))):
        reset()
        s = MP.Scene(sidecar=True, needles={p: 1 for p in range(4)},
                     n_pages=4)
        try:
            lst = s.lst()
            M.tick()
            with world(**env), contextlib.redirect_stdout(io.StringIO()):
                V.synctex_probe()
                answer = V._lookup_answer(("tool",))
                s.look.pending.pop(0)(answer)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                carried = P.carry_out(vouched=False)
            kinds = {type(a[1]) for a in lst.sources.values()}
            check("tt17 %s: the lists cross a reload" % label,
                  answer[0] == "failed" and kinds == {str}
                  and "matches" in carried
                  and "could not carry matches" not in out.getvalue(),
                  repr((answer, kinds, sorted(carried), out.getvalue())))
        finally:
            s.close()


class PrintingPoppler:
    """A Poppler that can print (it has pdftocairo), or not."""
    name = "poppler"
    supports_stext = supports_outline = False

    def __init__(self, cairo):
        self.cairo = cairo

    def can_print(self):
        return self.cairo


@row("tt18")
def _():
    """tt18 (review F6): a tab's Poppler has no pdftocairo, and the backend
    found now is a Poppler that has it: printing says to reopen, not to
    install."""
    reset()
    V._discovered(PrintingPoppler(True), None)
    got = print_line(Tab(PrintingPoppler(False)))
    want = ("PdfPane: printing with Poppler needs pdftocairo (part of "
            "Poppler); the poppler backend is found now -- close every tab "
            "of x.pdf and open it again to use it")
    check("tt18 the backend found now can print: reopen, no install",
          got == want and "install" not in got, repr(got))


class OpenedView(sublime.ViewPhantoms):  # the buffer's phantoms (harness)
    """A tab the real load runs in (synctex_probe.py's, with what the load
    and the status tab read)."""
    _next = [700]

    def __init__(self, path):
        OpenedView._next[0] += 1
        self._id = OpenedView._next[0]
        self._status = {}
        self._settings = sublime._Settings()
        self._settings.set("pdf_pane_path", path)
        self.scroll = 0.0
        self._text = ""

    def id(self): return self._id
    def buffer_id(self): return self._id
    def is_valid(self): return True
    def window(self): return None
    def line_height(self): return 18.0
    def viewport_position(self): return (0.0, self.scroll)
    def em_width(self): return 8.25
    def viewport_extent(self): return (840.0, 900.0)

    def layout_extent(self):
        import laid_out
        return (800.0, laid_out.height(self))

    def set_viewport_position(self, pos, animate=True): self.scroll = pos[1]
    def text_point(self, row, col): return row
    def set_status(self, key, value): self._status[key] = value
    def get_status(self, key): return self._status.get(key, "")
    def erase_status(self, key): self._status.pop(key, None)
    def settings(self): return self._settings
    def style(self): return {"background": "#303841", "foreground": "#d8dee9"}
    def size(self): return len(self._text)
    def set_read_only(self, flag): pass
    def file_name(self): return None
    def is_read_only(self): return True
    def is_scratch(self): return True

    def run_command(self, name, args=None):
        if name == "pdf_pane_replace":
            self._text = args["text"]


SYNCTEX_PDF = os.path.join(MP.FIX, "synctex", "main.pdf")


def opened(synctex_path):
    """A fresh open of a PDF with SyncTeX data (Viewer.start, the real
    load, with the real mutool), synctex_path as given, and nothing else:
    no forward search, no Find All, no status tab. Returns (every bar line
    said, the Viewer, its view, the synctex probes run, by override)."""
    reset()
    settings(synctex_path=synctex_path)
    said, probes = [], []
    real_say = V.Viewer._set_sync_status
    real_find = V.find_tool
    view = OpenedView(SYNCTEX_PDF)
    R.MuPdfBackend._run_js = REAL_RUN_JS
    V.Viewer._set_sync_status = \
        lambda self, text, *a, **k: said.append(text) or real_say(
            self, text, *a, **k)
    V.find_tool = lambda name, override=None, **kw: (
        probes.append(override), real_find(name, override, **kw))[1]
    try:
        backend = R.detect_backend("mupdf")
        viewer = V.Viewer(view, SYNCTEX_PDF, backend)
        V.VIEWERS[view.id()] = viewer
        with contextlib.redirect_stdout(io.StringIO()):
            viewer.start()
            for _ in range(800):
                sublime.drain()
                with viewer.text_cond:
                    viewer._text_wake = True
                    viewer.text_cond.notify()
                if viewer.index_state == "complete" and probes \
                        and V._synctex_probing is None:
                    break
                time.sleep(0.01)
            for _ in range(30):
                sublime.drain()
                time.sleep(0.01)
    finally:
        V.Viewer._set_sync_status = real_say
        R.MuPdfBackend._run_js = _run_js
    return said, viewer, view, probes


def probes_after(probes, act):
    """How many synctex probes `act` started (its threads given time)."""
    before = len(probes)
    with contextlib.redirect_stdout(io.StringIO()):
        act()
        for _ in range(30):
            sublime.drain()
            time.sleep(0.01)
    return len(probes) - before


def status_tab_of(view):
    """Status's SyncTeX part for `view`, and its synctex lines for this
    system's place (Tools): memory only, no probe."""
    return (S.synctex_lines(view)
            + V.synctex_binary_lines(V.all_locations()[0]))


def restyle_all():
    """viewer.restyle_all, the real one, on the open document."""
    V.restyle_all()


@row("tt19")
def _():
    """tt19 (the rig's tool-trouble run, 9a, and the coordinator's call on
    Q-B): a fresh open of a PDF with SyncTeX data asks the synctex probe
    once, when its cache is unknown -- the load alone. With synctex there
    it says "SyncTeX ready"; with a broken synctex_path it never does, the
    cache holds the refusal after the load, and the status tab says "usable
    here False" and why under its own line. A restyle starts no probe, and
    a probe that FAILED at load is not asked again by one."""
    folder = tempfile.mkdtemp(prefix="tool trouble ready ")
    good = os.path.join(folder, "synctex")
    with open(good, "w") as f:
        f.write("#!/bin/sh\necho 'This is SyncTeX command line utility, "
                "version 1.5'\n")
    os.chmod(good, 0o755)
    try:
        for label, path in (("synctex there", good),
                            ("a broken synctex_path", "/usr/bin/nope"),
                            ("a probe that fails (a folder)", "/usr/bin")):
            said, viewer, view, probes = opened(path)
            try:
                ready = any("SyncTeX ready" in t for t in said if t)
                if path == good:
                    check("tt19 %s: the load alone says ready, one probe"
                          % label,
                          ready and probes == [good]
                          and V.synctex_known()[0] == "present",
                          repr((said, probes, V.synctex_known())))
                elif path == "/usr/bin/nope":
                    refusal = V.synctex_refusal()
                    check("tt19 %s: never ready; the load cached the refusal"
                          % label,
                          not ready and probes == [path]
                          and V.synctex_known()[0] == "absent"
                          and refusal is not None
                          and refusal[R.ENTRY_LINE] == "PdfPane: "
                          + SYNC_REFUSED,
                          repr((said, probes, V.synctex_known(), refusal)))
                else:
                    check("tt19 %s: never ready; failed, not cached" % label,
                          not ready and probes == [path]
                          and V.synctex_known()[0] == "unknown"
                          and V.synctex_failure() == "could not be started",
                          repr((said, probes, V.synctex_known())))
                more = probes_after(probes, restyle_all)
                check("tt19 %s: a restyle starts no probe" % label,
                      more == 0, "%d more" % more)
                if path == "/usr/bin":
                    # The load's probe failed (not cached) and so does the
                    # tab's own: never "ready" under its FAILED line.
                    tab = status_tab_of(view)
                    check("tt19 %s: the status tab, not usable, and why"
                          % label,
                          "  usable here    False" in tab
                          # A failure decides, its refusal said under
                          # Tools (status-report 3.1, M1).
                          and '    because: the synctex probe failed (see '
                          'Tools above)' in tab
                          and not any("Inverse search is ready" in l
                                      for l in tab),
                          repr([l for l in tab if "usable" in l
                                or "because" in l or "ready" in l]))
                if path == "/usr/bin/nope":
                    tab = status_tab_of(view)
                    check("tt19 %s: the status tab, not usable, and why"
                          % label,
                          "  usable here    False" in tab
                          and '    because: synctex_path does not work (see '
                          'Tools above)' in tab
                          and not any("Inverse search is ready" in l
                                      for l in tab)
                          and "  " + SYNC_REFUSED in tab,
                          repr([l for l in tab if "usable" in l
                                or "because" in l or "ready" in l]))
                if path == good:
                    tab = status_tab_of(view)
                    check("tt19 %s: the status tab says usable" % label,
                          "  usable here    True" in tab
                          and any("Inverse search is ready" in l
                                  for l in tab), repr(tab[-12:]))
                    # K4 (xplat-fix part 1, section A): the gesture is
                    # Example.sublime-mousemap's; on macOS it has none of
                    # ctrl+right-click (keys.name's SOURCE_CLICK).
                    with sublime.on_platform("darwin"):
                        mac = S.synctex_lines(view)
                    check("tt19 %s: K4 the gesture's line, ctrl+right-click; "
                          "on macOS a right-click gesture" % label,
                          "  (Example.sublime-mousemap has ctrl+right-click "
                          "for" in tab and "  (Example.sublime-mousemap has "
                          "a right-click gesture for" in mac,
                          repr([l for l in tab + mac if "mousemap" in l]))
            finally:
                V.find_tool = real_find_tool
                MP.done_closing(viewer)
                V.VIEWERS.pop(view.id(), None)
    finally:
        import shutil
        shutil.rmtree(folder, ignore_errors=True)


real_find_tool = V.find_tool


def settle_tab(viewer, until=lambda: True):
    """The tab's worker and the UI thread's timers, until `until()`."""
    for _ in range(800):
        sublime.drain()
        with viewer.text_cond:
            viewer._text_wake = True
            viewer.text_cond.notify()
        if until():
            break
        time.sleep(0.01)
    for _ in range(30):
        sublime.drain()
        time.sleep(0.01)


@row("tt19b")
def _():
    """tt19b (re-check RC2): a plugin reload's adopted tab
    (start(carried=...), the cache unknown again) starts no synctex probe;
    a fresh open still starts one."""
    said, viewer, view, probes = opened("/usr/bin/nope")
    try:
        fresh = list(probes)
        with contextlib.redirect_stdout(io.StringIO()):
            carry = V.carry_out(vouched=True).get(view.id())
        V.VIEWERS.pop(view.id(), None)
        V.forget_synctex()
        R.MuPdfBackend._run_js = REAL_RUN_JS
        try:
            adopted = V.Viewer(view, SYNCTEX_PDF, viewer.backend)
            V.VIEWERS[view.id()] = adopted
            more = probes_after(probes, lambda: (
                adopted.start(carried=carry),
                settle_tab(adopted, lambda: adopted.layout is not None)))
        finally:
            R.MuPdfBackend._run_js = _run_js
        check("tt19b an open: 1 probe; the adopted tab: 0",
              fresh == ["/usr/bin/nope"] and carry is not None
              and adopted.layout is not None and more == 0
              and V.synctex_known()[0] == "unknown",
              repr((fresh, carry is not None, more, V.synctex_known())))
        MP.done_closing(adopted)
    finally:
        V.find_tool = real_find_tool
        MP.done_closing(viewer)
        V.VIEWERS.pop(view.id(), None)


def press_first_line(viewer):
    """An inverse-search press on page 1's first line of text: (every bar
    line said after it, every modal's text)."""
    said, modals = [], []
    real_say = V.Viewer._set_sync_status
    V.Viewer._set_sync_status = \
        lambda self, text, *a, **k: said.append(text) or real_say(
            self, text, *a, **k)
    real_box = sublime.error_message
    sublime.error_message = modals.append
    box = list(viewer.line_boxes[0][0:4])
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            viewer.inverse_search_at(0, (box[0] + box[2]) / 2,
                                     (box[1] + box[3]) / 2)
            for _ in range(150):
                sublime.drain()
                if [t for t in said if t and "looking up" not in t]:
                    break
                time.sleep(0.01)
            sublime.drain()
    finally:
        V.Viewer._set_sync_status = real_say
        sublime.error_message = real_box
    return [t for t in said if t], modals


def source_entry_visible(viewer, view):
    cmd = P.PdfPaneSourceHereCommand.__new__(P.PdfPaneSourceHereCommand)
    cmd.view = view
    cmd.viewer = lambda: viewer
    cmd.text_under = lambda event: True
    return cmd.is_visible({"x": 1, "y": 1})


@row("tt20")
def _():
    """tt20 (re-check RC1): after the load's probe, the right-click "Open
    the source of this line" is hidden when synctex cannot run (his menu
    rule: a menu shows only what applies here), and an inverse-search press
    says the specific R3-7 text -- the setting named, or the not-installed
    text -- loudly, never "not available for this document". A probe that
    failed says it failed. The document's line stays for a PDF with no
    SyncTeX data."""
    real_run_raw = R.run_raw

    def no_synctex(argv, timeout=120):
        """No synctex on this machine, anything else as it is."""
        if os.path.basename(argv[0]) == "synctex" or argv[:3] == [
                "wsl.exe", "-e", "synctex"]:
            return FNF
        return real_run_raw(argv, timeout)
    for label, path, fake, status, modal_text in (
            ("refused", "/usr/bin/nope", False,
             'PdfPane: synctex_path does not work -- see "PdfPane: Status"',
             modal(SYNC_REFUSED)),
            ("not installed", "", True, U_SHORT, U_LONG),
            ("failed (a folder)", "/usr/bin", False,
             "PdfPane: SyncTeX failed (could not be started)", None)):
        undo_hidden = lambda: None
        if fake:
            R.run_raw = no_synctex
            undo_hidden = hide_candidates("synctex")
        try:
            _said, viewer, view, _probes = opened(path)
        finally:
            V.find_tool = real_find_tool
        try:
            visible = source_entry_visible(viewer, view)
            said, modals = press_first_line(viewer)
        finally:
            R.run_raw = real_run_raw
            undo_hidden()
            MP.done_closing(viewer)
            V.VIEWERS.pop(view.id(), None)
        check("tt20 %s: the entry %s; a press says why" % (
                  label, "hidden" if path != "/usr/bin" else "kept"),
              visible == (path == "/usr/bin")
              and said[-1:] == [status]
              and not any("not available for this document" in t
                          for t in said)
              and modals == ([modal_text] if modal_text else []),
              repr((visible, said, modals)))
    viewer = Tab(MP.FakeBackend())
    viewer.sync_sidecar = None
    viewer.view = OpenedView(SYNCTEX_PDF)
    viewer.sync_status_gen = 0
    viewer._places = {}
    said = []
    real_say = V.Viewer._set_sync_status
    V.Viewer._set_sync_status = lambda self, text, *a, **k: said.append(text)
    try:
        V.Viewer.inverse_search_at(viewer, 0, 1.0, 1.0)
    finally:
        V.Viewer._set_sync_status = real_say
    check("tt20 a PDF with no SyncTeX data: the document's line",
          said == ["PdfPane: SyncTeX is not available for this document"],
          repr(said))


@row("tt21")
def _():
    """tt21 (re-check RC4): the load's probe answers AFTER the index has
    ended (the probe held until then): "SyncTeX ready" is said by the
    probe's answer, once."""
    folder = tempfile.mkdtemp(prefix="tool trouble late ")
    good = os.path.join(folder, "synctex")
    with open(good, "w") as f:
        f.write("#!/bin/sh\necho 'This is SyncTeX command line utility, "
                "version 1.5'\n")
    os.chmod(good, 0o755)
    reset()
    settings(synctex_path=good)
    release, said = threading.Event(), []
    real_say = V.Viewer._set_sync_status

    def held(name, override=None, **kw):
        release.wait(20)
        return real_find_tool(name, override, **kw)
    V.find_tool = held
    V.Viewer._set_sync_status = \
        lambda self, text, *a, **k: said.append(text) or real_say(
            self, text, *a, **k)
    R.MuPdfBackend._run_js = REAL_RUN_JS
    view = OpenedView(SYNCTEX_PDF)
    viewer = None
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            viewer = V.Viewer(view, SYNCTEX_PDF, R.detect_backend("mupdf"))
            V.VIEWERS[view.id()] = viewer
            viewer.start()
            settle_tab(viewer, lambda: viewer.index_state == "complete")
            before = [t for t in said if t and "SyncTeX ready" in t]
            ended = viewer.index_state
            release.set()
            settle_tab(viewer, lambda: V._synctex_probing is None
                       and V.synctex_known()[0] == "present")
        ready = [t for t in said if t and "SyncTeX ready" in t]
        check("tt21 the probe answers after the index ended: ready, once",
              ended == "complete" and before == [] and len(ready) == 1,
              repr((ended, before, ready)))
    finally:
        release.set()
        V.find_tool = real_find_tool
        V.Viewer._set_sync_status = real_say
        R.MuPdfBackend._run_js = _run_js
        if viewer is not None:
            MP.done_closing(viewer)
        V.VIEWERS.pop(view.id(), None)
        import shutil
        shutil.rmtree(folder, ignore_errors=True)


@row("tt14")
def _():
    """tt14: transitions. A refused synctex_path fixed: the spec shows and
    no refusal line. A refused mutool_path cleared: the next discovery
    publishes no trouble, and every text is U's again -- the bar note back
    to `view only (poppler)`, the announcement and the no-renderer
    texts."""
    with synctex_world(dict(synctex_path="/usr/bin/nope"), {}):
        before = status_tab()
    settings(synctex_path="/opt/ok/synctex")
    V.forget_synctex()
    with world({("/opt/ok/synctex", "-v"): SYNCTEX_OK}):
        after = status_tab()
    check("tt14 refused -> fixed synctex_path: the spec, no refusal line",
          before[0] == "  " + SYNC_REFUSED
          and after == ["  %s" % (V.synctex_known()[1],), "  runs natively"]
          and "/opt/ok/synctex" in after[0]
          and V.synctex_refusal() is None, repr((before, after)))
    look(**dict(REFUSED, answers=POPPLER))
    tab = Tab(V.backend())
    noted = V.Viewer.backend_note(tab)
    settings()
    with world(POPPLER):
        discover()
    check("tt14 mutool_path cleared: no trouble, U's texts",
          noted == ("view only (poppler; mutool_path does not work)",)
          and V.discovery_trouble() == ()
          and V.Viewer.backend_note(tab) == ("view only (poppler)",)
          and announce(tab) == sites("")[0], repr((noted, announce(tab))))
    look(**REFUSED)
    settings()
    with world():
        discover()
    got = no_backend_report()
    check("tt14 ... and with no renderer, U's report",
          got == ([U_STATUS], console([], U_TEXT, False)), repr(got))


@row("tt15")
def _():
    """tt15: a real script that hangs, given as mutool_path, through
    find_tool with the probe's timeout made 0.5 s: "..., and PdfPane
    stopped its probe after 0.5 s." The child is gone after, or killed
    here by its verified pid."""
    folder = tempfile.mkdtemp(prefix="tool trouble ")
    script = os.path.join(folder, "hanging mutool")
    pidfile = os.path.join(folder, "pid")
    with open(script, "w") as f:
        f.write("#!/bin/sh\necho $$ > '%s'\nexec sleep 30\n" % pidfile)
    os.chmod(script, 0o755)
    defaults = R._version_of.__defaults__
    R._version_of.__defaults__ = (0.5,) + defaults[1:]
    trouble, out = [], io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            spec = V.find_tool("mutool", override_path=script,
                               trouble=trouble)
    finally:
        R._version_of.__defaults__ = defaults
    alive = None
    try:
        pid = int(open(pidfile).read().strip())
        cmdline = open("/proc/%d/cmdline" % pid, "rb").read()
        alive = pid if b"sleep" in cmdline else None
    except (OSError, ValueError):
        pass
    if alive is not None:
        os.kill(alive, signal.SIGKILL)          # verified: our sleep
    import shutil
    shutil.rmtree(folder, ignore_errors=True)
    check("tt15 a real hang: PdfPane stopped its probe after 0.5 s",
          spec is None and out.getvalue() == (
              "PdfPane: mutool_path is set to %r, and PdfPane stopped its "
              "probe after 0.5 s.\n" % script)
          and [e[4] for e in trouble] == ["failed"],
          repr((out.getvalue(), trouble, alive)))
    check("tt15 ... its child is not left running", alive is None,
          "killed here: %r" % alive)


@row("tt16")
def _():
    """tt16 (Re-check R3): a harness's _discovered(X, None) publishes with
    no key, _mutool_why '' and nothing raised."""
    reset()
    backend = MP.FakeBackend()
    try:
        V._discovered(backend, None)
        ok = (V.backend() is backend and V._published_key is None
              and V._mutool_why == "" and V.discovery_trouble() == ())
        raised = None
    except Exception as e:
        ok, raised = False, e
    check("tt16 _discovered(X, None) publishes", ok, repr(raised))


@row("tt22")
def _():
    """Triage 089: a discovery that raises an exception with no message
    (an OSError() from a dead wsl.exe) is named by its class, as
    clipboard.error_text names one -- never "OSError: " with a dangling
    colon. Revert: _discover's '%s: %s' back."""
    reset()
    real = V.resolve

    def raises(*args, **kwargs):
        raise OSError()
    V.resolve = raises
    try:
        discover()
    finally:
        V.resolve = real
    check("tt22 a message-less raise in discovery: its class, no ': '",
          V.backend() is None and V._backend_error == "OSError",
          repr(V._backend_error))
    reset()


@row("tt23")
def _():
    """tt22's RendererError twin: discovery's own error class with no
    message is named by its class -- "RendererError", never "", an empty
    reason; one with a message keeps it whole, no class prefixed. Revert: _discover's
    RendererError branch back to str(e)."""
    real = V.resolve
    for raised, want in ((R.RendererError(), "RendererError"),
                         (R.RendererError("no mutool here"),
                          "no mutool here")):
        reset()

        def raises(*args, **kwargs):
            raise raised
        V.resolve = raises
        try:
            discover()
        finally:
            V.resolve = real
        check("tt23 a RendererError(%r) in discovery: %r" % (str(raised),
                                                            want),
              V.backend() is None and V._backend_error == want,
              repr(V._backend_error))
    reset()


@row("tt24")
def _():
    """Triage 049 (the synctex-status review's M3): the load's probe FAILED
    (a timeout: not cached, the entry shown), and the press's own probe then
    finds synctex absent -- the lookup's "tool" answer (_run_inverse), not
    the refusal before it. The press says "not found" loudly: the bar's
    line and the modal, as a press refused before the lookup does (tt20).
    Plant (M3): that answer quiet again (loud=False) -- no modal."""
    real_run_raw = R.run_raw
    answer = [TIMEOUT]

    def synctex_answers(argv, timeout=120):
        """synctex answers `answer[0]`; anything else as it is."""
        if os.path.basename(argv[0]) == "synctex" or argv[:3] == [
                "wsl.exe", "-e", "synctex"]:
            return answer[0]
        return real_run_raw(argv, timeout)
    R.run_raw = synctex_answers
    undo_hidden = hide_candidates("synctex")    # synctex answers as told
    viewer = view = None
    try:
        _said, viewer, view, _probes = opened("")
        V.find_tool = real_find_tool
        loaded = (V.synctex_known()[0], V.synctex_failure(),
                  viewer.sync_usable(), source_entry_visible(viewer, view))
        answer[0] = FNF                 # gone by the press
        said, modals = press_first_line(viewer)
    finally:
        R.run_raw = real_run_raw
        undo_hidden()
        V.find_tool = real_find_tool
        if viewer is not None:
            MP.done_closing(viewer)
            V.VIEWERS.pop(view.id(), None)
    check("tt24 the plant: the load's probe failed, the entry shown",
          loaded == ("unknown", "timed out", True, True), repr(loaded))
    check("tt24 the press's lookup finds synctex absent: not found, the "
          "modal once", said[-1:] == [U_SHORT] and modals == [U_LONG],
          repr((said, modals)))


@row("q3b")
def _():
    """q3b, the probe's half (the renderer's is test_renderer's q3): with
    synctex_path unset, the captured execvpe of a bare `wsl.exe -e synctex`
    is absent, cached: one probe for two synctex_probe() calls."""
    reset()
    with world({wsl("synctex"): wsl_absent("synctex")}, "win32"):
        first = V.synctex_probe()
        second = V.synctex_probe()
    probes = [argv for argv in RUNS if argv == list(wsl("synctex"))]
    check("q3b unset synctex, WSL has none: absent, cached, probed once",
          first == second == ("absent", None, None)
          and V.synctex_known()[0] == "absent" and len(probes) == 1,
          repr((first, second, probes)))


@row("F-pick")
def _():
    """xplat-fix part 2, F-pick: the real probe_tool_entry -- the palette's
    check of a typed mutool -- reads _attempt's six fields by index: (1) a
    working mutool is FOUND; (2) one that exits 127 off Windows is
    ENTRY_WRONG, "which could not be used (...)". Revert: its five-name
    unpack (a ValueError)."""
    reset()
    good = {("/opt/x/mutool", "-v"): banner("mutool", "1.24.0")}
    with world(good, "linux"), contextlib.redirect_stdout(io.StringIO()):
        found = V.probe_tool_entry(R.NATIVE, "", "mutool", "/opt/x/mutool")
    check("F-pick (1) a working mutool: FOUND", found == (R.FOUND, ""),
          repr(found))
    broken = {("/opt/x/mutool", "-v"): (
        127, b"", b"/usr/bin/env: 'python3': No such file or directory\n",
        None)}
    with world(broken, "linux"), contextlib.redirect_stdout(io.StringIO()):
        found = V.probe_tool_entry(R.NATIVE, "", "mutool", "/opt/x/mutool")
    check("F-pick (2) exit 127: ENTRY_WRONG, which could not be used",
          found[0] == R.ENTRY_WRONG and found[1].startswith(
              "mutool_path is set to '/opt/x/mutool', which could not be used "
              "(it exited with code 127: /usr/bin/env: 'python3': No such "
              "file or directory). Fix or clear"), repr(found))


@row("F-pick-nt")
def _():
    """xplat-fix part 2, F.10, F-pick's Windows twin: the real
    probe_tool_entry in a win32 world, a typed mutool whose -v ends with
    0xC0000135 (a missing DLL): ENTRY_WRONG, "which could not be used (it
    ended with status ...)". Revert: F.10's branch removed ("which does not
    run as mutool")."""
    reset()
    path = "C:\\x\\mutool.exe"
    broken = {(path, "-v"): (0xC0000135, b"", b"", None)}
    with world(broken, "win32"), contextlib.redirect_stdout(io.StringIO()):
        found = V.probe_tool_entry(R.NATIVE, "", "mutool", path)
    check("F-pick-nt a Windows status: ENTRY_WRONG, which could not be used",
          found[0] == R.ENTRY_WRONG and found[1].startswith(
              "mutool_path is set to 'C:\\\\x\\\\mutool.exe', which could "
              "not be used (it ended with status 0xC0000135, a missing DLL, "
              "before it answered). Fix or clear"), repr(found))


@row("F-note")
def _():
    """xplat-fix part 2, F-note: _note_path stays as it was -- a bare
    name's note path is shutil.which's, on Windows too (the walk's change
    is spawn_sees', never the note's)."""
    real_which, real_platform = V.shutil.which, sys.platform
    try:
        V.shutil.which = lambda name: "C:\\x\\%s.exe" % name
        sys.platform = "win32"
        got = V._note_path(R.ToolSpec("mutool", ["mutool"], "native",
                                      "mutool 1.28.5"))
    finally:
        V.shutil.which, sys.platform = real_which, real_platform
    check("F-note a bare name's note path is shutil.which's",
          got == "C:\\x\\mutool.exe", repr(got))


if __name__ == "__main__":
    try:
        MP.run(ROWS)
    finally:
        reset()

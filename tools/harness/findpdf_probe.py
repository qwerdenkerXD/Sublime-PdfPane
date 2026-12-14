"""Finding the PDF of a .tex (design findpdf rev 3.1,
~/.claude-scratch/pdfpane/findpdf/design.md, section 16): rows FW1-FW5,
FP1-FP6, FR1-FR2, FF1-FF9, FK1, FL1-FL3, FC1, FS1-FS4 and FG1 (FS5 went
with the SyncTeX check's deep dive, status-report rev 3.1).

The REAL commands (PdfPaneForwardSearchCommand, PdfPaneChoosePdfCommand),
the real look on its worker, the real store
in the harness's cache folder, real files in folders whose names have
spaces; fakes are Sublime, the windows and views, the quick panel and the
file dialog (recorded and answered here), and the jump itself (_search_on
recorded: what the press would show, and where). Sidecars are written here
with the Input lines TeX writes (TeX Live 2023, MEASURED in the design's
evidence). The revert that turns each row red is in docs/PLAN.md's findpdf
section.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 findpdf_probe.py
"""
import contextlib
import gzip
import html
import io
import json
import ntpath
import os
import posixpath
import shutil
import sys
import tempfile
import threading
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import PdfPane.core.viewer as V
import PdfPane.core.pdfpane as P
import PdfPane.core.findpdf as F
import PdfPane.core.host as H

S = V.synctex
SAVENET = F.savenet
FAIL = []
ROOT = tempfile.mkdtemp(prefix="find pdf probe ")
MAIN_THREAD = threading.current_thread()


def check(label, ok, detail=""):
    print("%-72s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


ONLY = [x for x in os.environ.get("FINDPDF_ONLY", "").split(",") if x]


def guarded(label, body):
    if ONLY and not any(label.startswith(x) for x in ONLY):
        return
    try:
        body()
    except Exception:
        traceback.print_exc()
        check("%s ran to its end" % label, False)
    finally:
        reset()


# ------------------------------------------------------------- the fakes

# The harness's QuickPanelItem, as the real one; the window's panel
# checks the rows as Sublime does (sublime.checked_quick_panel).
Item = sublime.QuickPanelItem
MESSAGES = []
sublime.status_message = lambda text: MESSAGES.append(text)
DIALOGS = []
sublime.open_dialog = lambda callback, types=None, folder=None, *a, **k: \
    DIALOGS.append((callback, types, folder))


class Panel:
    def __init__(self, items, on_select, flags=0, selected_index=-1,
                 on_highlight=None, placeholder=None):
        self.items, self.on_select = items, on_select
        self.selected, self.placeholder = selected_index, placeholder

    def triggers(self):
        return [i.trigger if isinstance(i, Item) else i[0]
                for i in self.items]


class FakeWindow:
    def __init__(self, wid=7):
        self._id = wid
        self._views = []
        self.focused = None
        self.panels = []
        self._folders = []
        self._project = None
        self._project_file = None

    def id(self): return self._id
    def views(self, include_transient=False): return list(self._views)
    def active_view(self): return self.focused
    def active_sheet(self): return None
    def sheets(self): return []
    def num_groups(self): return 1
    def active_group(self): return 0
    def focus_view(self, view): self.focused = view
    def folders(self): return list(self._folders)
    def project_data(self): return self._project
    def project_file_name(self): return self._project_file
    def get_view_index(self, view): return (0, 0)
    def selected_sheets_in_group(self, group): return []
    def active_sheet_in_group(self, group): return None
    def status_message(self, text): MESSAGES.append(text)

    def show_quick_panel(self, items, on_select, *args, **kwargs):
        sublime.checked_quick_panel(items, on_select, *args, **kwargs)
        self.panels.append(Panel(items, on_select, *args, **kwargs))


WIN = FakeWindow()
sublime._windows.append(WIN)
CALLS = []                  # (view name, method) of every view call


class TexView:
    """A .tex he works in: its head is its text; points are 100 * row +
    column; every call counted (FR1's IPC)."""

    def __init__(self, path, head="", name="TEX", vid=None, window=WIN,
                 settings=None):
        self._path, self.head, self.name = path, head, name
        self._id = vid or (300 + len(window._views))
        self._win = window
        self._s = sublime._Settings(settings or {})
        self.status = {}
        self.changes = 0
        window._views.append(self)

    def _c(self, what):
        CALLS.append((self.name, what))

    def id(self): self._c("id"); return self._id
    def buffer_id(self): self._c("buffer_id"); return 5000 + self._id
    def file_name(self): self._c("file_name"); return self._path
    def window(self): self._c("window"); return self._win
    def settings(self): self._c("settings"); return self._s
    def size(self): self._c("size"); return len(self.head)
    def substr(self, region):
        self._c("substr")
        return self.head[region.begin():region.end()]
    def sel(self): self._c("sel"); return [sublime.Region(1100)]
    def rowcol(self, p): self._c("rowcol"); return (p // 100, p % 100)
    def window_to_text(self, xy):
        self._c("window_to_text")
        return int(xy[1]) // 20 * 100 + int(xy[0]) // 10
    def change_count(self): self._c("change_count"); return self.changes
    def is_valid(self): return True
    def get_status(self, key): return self.status.get(key, "")
    def set_status(self, key, value): self.status[key] = value
    def erase_status(self, key): self.status.pop(key, None)
    def sheet(self): return None
    def sheet_id(self): return 0
    def is_loading(self): return False
    def is_primary(self): return True
    def element(self): return None
    def is_scratch(self): return False
    def is_read_only(self): return False
    def is_dirty(self): return False


class FakeViewer:
    """An open PdfPane tab: the registry's path is all the look reads."""

    def __init__(self, path):
        self.path = path


MENU_AT = {"text_point": 405, "x": 900.0, "y": 990.0}       # line 5
JUMPS = []                  # (tex, pdf, line, column) of every jump


def _jump(self, path, target, line, column, keep_focus):
    JUMPS.append((path, target, line, column))


P.PdfPaneForwardSearchCommand._search_on = _jump
V.synctex_known = lambda pdf=None: ("present", None, None)
V.synctex_refusal = lambda pdf=None: None

# ------------------------------------------------------------ the fixtures

PDF_BYTES = b"%PDF-1.4\n%fake\n"


def path(*parts):
    return os.path.join(ROOT, *parts)


def write(target, text=""):
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(target, "w") as f:
        f.write(text)
    return target


def sidecar(pdf, inputs, truncated=False, raw=()):
    """A `<base>.synctex.gz` beside `pdf` (made) whose Inputs are `inputs`
    (names; Input:1 first) and `raw` byte lines."""
    os.makedirs(os.path.dirname(pdf), exist_ok=True)
    if not os.path.exists(pdf):
        with open(pdf, "wb") as f:
            f.write(PDF_BYTES)
    lines = [b"SyncTeX Version:1"]
    for i, name in enumerate(inputs):
        lines.append(("Input:%d:%s" % (i + 1, name)).encode("utf-8"))
    lines += list(raw)
    lines += [b"Output:pdf", b"Content:", b"{1", b"x" * 300, b"}1",
              b"Postamble:"]
    data = b"\n".join(lines) + b"\n"
    side = os.path.splitext(pdf)[0] + ".synctex.gz"
    with gzip.open(side, "wb") as f:
        f.write(data)
    if truncated:
        with open(side, "rb") as f:
            whole = f.read()
        with open(side, "wb") as f:
            f.write(whole[:len(whole) // 2])
    return side


def pdf_only(pdf):
    os.makedirs(os.path.dirname(pdf), exist_ok=True)
    with open(pdf, "wb") as f:
        f.write(PDF_BYTES)
    return pdf


def dot(folder, rel):
    """TeX's spelling of a name given relatively in `folder`: `/./`."""
    return folder + "/./" + rel


DOC = "\\documentclass{report}\n\\begin{document}\n\\end{document}\n"


def thesis(name, main_name="main.tex", builds=("build/main.pdf",),
           git=True):
    """A project `name`: main.tex, chapters/ch1.tex, each of `builds`
    listing both (Input:1 the main with `/./`). Returns (folder, ch1)."""
    folder = path(name)
    write(os.path.join(folder, main_name), DOC)
    ch1 = write(os.path.join(folder, "chapters", "ch1.tex"), "Chapter.\n")
    if git:
        os.makedirs(os.path.join(folder, ".git"), exist_ok=True)
    for build in builds:
        sidecar(os.path.join(folder, build), [
            dot(folder, main_name), "/usr/share/x/report.cls",
            dot(folder, "chapters/ch1.tex")])
    return folder, ch1


# ------------------------------------------------------------ the drivers

HELD = set()


def deliver(before=None, limit=600):
    """The looks and checks started since `before` run to their end (held
    ones excepted) and their posts are delivered."""
    before = before if before is not None else set()
    for _ in range(limit):
        sublime.drain()
        alive = [t for t in threading.enumerate()
                 if t not in before and t.is_alive() and t not in HELD
                 and t is not MAIN_THREAD]
        if not alive and not sublime._pending:
            break
        time.sleep(0.01)
    sublime.drain()


def unheld():
    """After a gate's release: until every held thread has left its hold."""
    for _ in range(500):
        if not HELD:
            return
        time.sleep(0.01)


def threads():
    return set(threading.enumerate())


def settle(view, full=True):
    """A full look of `view`'s .tex, run and delivered."""
    facts = F.capture(view, anchor=F.anchor_of(
        view, view.settings().get("pdf_pane_pdf")))
    deliver()                       # every look running ends first
    F.start(facts, full=full)
    deliver()
    return F.last_look(facts.key)


def opening(view, event=None):
    """The menu opens over `event`: (enabled, caption, visible), Sublime's
    measured order."""
    event = dict(event or MENU_AT)
    cmd = P.PdfPaneForwardSearchCommand(view)
    enabled = cmd.is_enabled(event=event, in_menu=True)
    caption = cmd.description(event=event, in_menu=True)
    visible = cmd.is_visible(event=event, in_menu=True)
    return enabled, caption, visible


def click(view, event=None, settle_after=True):
    """A menu click: the opening, is_enabled at the click, run."""
    event = dict(event or MENU_AT)
    before = threads()
    opening(view, event)
    cmd = P.PdfPaneForwardSearchCommand(view)
    if cmd.is_enabled(event=event, in_menu=True):
        cmd.run(None, event=event, in_menu=True)
    if settle_after:
        deliver(before)
    return before


def key(view, **kwargs):
    before = threads()
    P.PdfPaneForwardSearchCommand(view).run(None, **kwargs)
    deliver(before)


def palette(view):
    before = threads()
    P.PdfPaneChoosePdfCommand(view).run(None)
    deliver(before)


def answer_panel(index):
    """He picks row `index` of the last panel (-1: Escape)."""
    panel = WIN.panels[-1]
    before = threads()
    panel.on_select(index)
    deliver(before)


def answer_dialog(chosen):
    callback = DIALOGS[-1][0]
    before = threads()
    callback(chosen)
    deliver(before)


def store():
    try:
        with open(V._cache_file(F.CHOICES_FILE)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def reset():
    """Each row's start: no looks, no records, nothing said."""
    with F._lock:
        F._TEX.clear()
        F._CHOICES.update(records=[], stamp=None, loaded=False)
        F._CHOICES["touched"].clear()
    F._RETIRED[0] = False
    try:
        os.remove(V._cache_file(F.CHOICES_FILE))
    except OSError:
        pass
    S._facts.clear()
    V.VIEWERS.clear()
    del MESSAGES[:], DIALOGS[:], JUMPS[:], WIN.panels[:], CALLS[:]
    del WIN._views[:]
    WIN._folders, WIN._project, WIN._project_file = [], None, None
    P._MenuSlot.key = P._MenuSlot.state = P._MenuSlot.named = None
    P._MenuSlot.token = None
    V.settings().set("synctex", True)


def name_of(pdf, tex):
    return S.menu_name(pdf, tex)


@contextlib.contextmanager
def counted():
    """os.stat, os.scandir and gzip.open on the main thread, by path, and
    find_view calls (FR1)."""
    seen = {"stat": [], "scandir": [], "gzip": [], "find_view": 0}
    real_stat, real_scandir, real_gzip = os.stat, os.scandir, gzip.open
    real_find = V.find_view

    def stat(p, *a, **k):
        if threading.current_thread() is MAIN_THREAD:
            seen["stat"].append(os.fspath(p) if not isinstance(p, int)
                                else p)
        return real_stat(p, *a, **k)

    def scandir(p=".", *a, **k):
        if threading.current_thread() is MAIN_THREAD:
            seen["scandir"].append(p)
        return real_scandir(p, *a, **k)

    def gz(p, *a, **k):
        if threading.current_thread() is MAIN_THREAD:
            seen["gzip"].append(p)
        return real_gzip(p, *a, **k)

    def find_view(*a, **k):
        seen["find_view"] += 1
        return real_find(*a, **k)
    os.stat, os.scandir, gzip.open = stat, scandir, gz
    V.find_view = find_view
    try:
        yield seen
    finally:
        os.stat, os.scandir, gzip.open = real_stat, real_scandir, real_gzip
        V.find_view = real_find


class Gate:
    """Holds every look at its start until released."""

    def __init__(self):
        self.go = threading.Event()
        self.arrived = threading.Event()
        self.real = F.run_look

    def __enter__(self):
        gate = self

        def held(facts, *a, **k):
            HELD.add(threading.current_thread())
            gate.arrived.set()
            gate.go.wait(20)
            HELD.discard(threading.current_thread())
            return gate.real(facts, *a, **k)
        F.run_look = held
        return self

    def release(self):
        self.go.set()
        unheld()

    def __exit__(self, *a):
        self.go.set()
        F.run_look = self.real


def looks_started(key):
    with F._lock:
        state = F._TEX.get(key)
        return state.seq if state is not None else 0


reset()

# ============================================================ FW: rule W


def fw1():
    folder, ch1 = thesis("fw1 thesis")
    write(os.path.join(folder, "chapters", "build", "x.txt"))
    view = TexView(ch1)
    facts = F.capture(view)
    calls = []

    def scandir(p):
        calls.append(p)
        return os.scandir(p)
    look = F.Look(facts, 1)
    listed = [f for f, _n, _d in F.walk(facts, look, scandir=scandir)]
    want = [os.path.join(folder, "chapters"),
            os.path.join(folder, "chapters", "build"), folder,
            os.path.join(folder, "build")]
    check("FW1 the walk stops at a project top (.git), output folders "
          "listed one level", listed == want and calls == want,
          repr(calls))
    deep = write(path("fw1 deep", "a b", "c", "d", "e", "x.tex"))
    facts = F.capture(TexView(deep))
    listed = [f for f, _n, _d in F.walk(facts, F.Look(facts, 1))]
    check("FW1 with no top: four folders, no more", len(listed) == 4
          and listed[-1] == path("fw1 deep", "a b"), repr(listed))
    home = path("fw1 home u")
    write(os.path.join(home, "build", "old.pdf"))
    tex = write(os.path.join(home, "papers", "x.tex"))
    old = os.environ.get("HOME")
    os.environ["HOME"] = home
    try:
        facts = F.capture(TexView(tex))
        listed = [f for f, _n, _d in F.walk(facts, F.Look(facts, 1))]
    finally:
        if old is None:
            del os.environ["HOME"]
        else:
            os.environ["HOME"] = old
    check("FW1 a home stops the walk and gets no output folders",
          listed == [os.path.join(home, "papers"), home], repr(listed))
    homes = {SAVENET.fold_case(S.respell(r"C:\Users\u"))}
    spellings = [F.is_home(h, homes) for h in (
        "/home/u", "/Users/u", "/root", r"\\wsl.localhost\Ubuntu\home\u",
        r"\\wsl$\Ubuntu\root", r"c:\users\u")]
    check("FW1 each home spelling", all(spellings) and not F.is_home(
        "/home/u/papers", homes), repr(spellings))
    roots = [F.is_root("/", posixpath), F.is_root("C:\\", ntpath),
             F.is_root(r"\\server\share", ntpath),
             F.is_root(r"\\wsl.localhost\Ubuntu", ntpath),
             F.is_root(r"\\wsl$\Ubuntu" + "\\", ntpath)]
    check("FW1 each root spelling", all(roots) and not F.is_root(
        r"C:\x", ntpath) and not F.is_root("/x", posixpath), repr(roots))


guarded("FW1", fw1)


def fw2():
    folder, ch1 = thesis("fw2 tabs", builds=())
    far = path("fw2 elsewhere", "out", "book.pdf")
    sidecar(far, [dot(folder, "main.tex"), dot(folder, "chapters/ch1.tex")])
    view = TexView(ch1)
    WIN2 = FakeWindow(9)
    V.VIEWERS[901] = FakeViewer(far)
    sublime._windows.append(WIN2)
    try:
        look = settle(view)
        got = opening(view)
        check("FW2 an open tab in any window counts (D-USE takes it)",
              got == (True, "Show this line in %s" % name_of(far, ch1), True)
              and any(b.tab and b.pdf == far for b in look.builds),
              repr(got))
    finally:
        sublime._windows.remove(WIN2)
    reset()
    folder, ch1 = thesis("fw2 far", builds=())
    share = path("fw2 far share", "book.pdf")
    sidecar(share, [dot(folder, "main.tex"),
                    dot(folder, "chapters/ch1.tex")])
    V.VIEWERS[902] = FakeViewer(share)
    real_place = F.place
    F.place = lambda p: ("far", None) if "far share" in p else ("", None)
    try:
        view = TexView(ch1)
        with counted() as seen:
            look = settle(view)
        got = opening(view)
        check("FW2 another location is not looked at",
              got == (True, "Show this line in a PDF\u2026", True)
              and not any(b.pdf == share for b in look.builds),
              repr((got, look.builds)))
    finally:
        F.place = real_place


guarded("FW2", fw2)


def fw3():
    folder, ch1 = thesis("fw3 fold")
    pdf = os.path.join(folder, "build", "main.pdf")
    V.VIEWERS[903] = FakeViewer(os.path.join(folder, "build", "Main.pdf"))
    real_names, real_newest = SAVENET.names_the_pdf, S.newest_sidecar

    def folding(a, b, path=os.path, scandir=None, lexists=None):
        if a == b:
            return "exact"
        return "same file" if a.casefold() == b.casefold() else "not"

    def newest(p):
        base = os.path.splitext(os.path.basename(p))[0].casefold()
        try:
            for entry in os.listdir(os.path.dirname(p)):
                if entry.casefold() == base + ".synctex.gz":
                    return os.path.join(os.path.dirname(p), entry)
        except OSError:
            pass
        return None
    SAVENET.names_the_pdf, S.newest_sidecar = folding, newest
    try:
        view = TexView(ch1)
        look = settle(view)
        got = opening(view)
    finally:
        SAVENET.names_the_pdf, S.newest_sidecar = real_names, real_newest
    check("FW3 a tab's Main.pdf and the listing's main.pdf are one build "
          "(the listing's spelling), D-USE holds",
          got[1] == "Show this line in %s" % name_of(pdf, ch1)
          and len(look.builds) == 1 and look.builds[0].tab,
          repr((got, look.builds)))


guarded("FW3", fw3)


def fw4():
    folder, ch1 = thesis("fw4 act")
    view = TexView(ch1)
    WIN.focused = view
    before = threads()
    try:
        P.PdfPaneListener().on_activated(view)
    except Exception:
        traceback.print_exc()
    deliver(before)
    got = opening(view)
    check("FW4 an activation alone fills the look: the next opening names "
          "the D-USE build", got == (True, "Show this line in ../build/"
                                     "main.pdf", True), repr(got))
    seq = looks_started(F.respelled(ch1))
    try:
        P.PdfPaneListener().on_activated(view)
    except Exception:
        traceback.print_exc()
    deliver(before)
    check("FW4 a second activation within 2 s starts no look",
          looks_started(F.respelled(ch1)) == seq, repr(seq))
    base = time.monotonic() + 100.0
    F.activated(view, now=base)
    deliver()
    first = looks_started(F.respelled(ch1))
    F.activated(view, now=base + 1.5)
    deliver()
    within = looks_started(F.respelled(ch1))
    F.activated(view, now=base + 3.6)
    deliver()
    check("FW4 the throttle: none within 2 s of the last, one after",
          within == first and looks_started(F.respelled(ch1)) == first + 1,
          repr((first, within, looks_started(F.respelled(ch1)))))
    py = TexView(os.path.join(folder, "x.py"), name="PY")
    del CALLS[:]
    with counted() as seen:
        F.activated(py)
    check("FW4 a .py's activation: no stat, no look; one file_name read",
          seen["stat"] == [] and not F._TEX.get(F.respelled(py._path))
          and CALLS == [("PY", "file_name")], repr((seen, CALLS)))


guarded("FW4", fw4)


def fw5():
    folder, ch1 = thesis("fw5 load")
    view = TexView(ch1)
    WIN.focused = view
    view.status[F.STATUS_KEY] = "PdfPane: looking for the PDF of ch1.tex\u2026"
    before = threads()
    try:
        P.plugin_loaded()
    except Exception:
        traceback.print_exc()
    deliver(before)
    check("FW5 the plugin_loaded sweep erases a leftover key and fills the "
          "front .tex's look", F.STATUS_KEY not in view.status
          and F.last_look(F.respelled(ch1)) is not None,
          repr((view.status, F.last_look(F.respelled(ch1)))))


guarded("FW5", fw5)

# ============================================================ FP: rule P


def fp1():
    folder = path("fp1 e1")
    ch = write(os.path.join(folder, "ch.tex"), "x")
    sib = pdf_only(os.path.join(folder, "ch.pdf"))
    sidecar(sib, [dot(folder, "ch.tex")])
    out = os.path.join(folder, "out", "x.pdf")
    sidecar(out, [dot(folder, "ch.tex")])
    view = TexView(ch, settings={"pdf_pane_pdf": "out/x.pdf"})
    got = opening(view)
    key(view)
    check("FP1 E1 exists: the row names it, the key jumps there",
          got == (True, "Show this line in out/x.pdf", True)
          and JUMPS[-1][1] == out, repr((got, JUMPS)))
    del JUMPS[:], MESSAGES[:]
    view = TexView(ch, settings={"pdf_pane_pdf": "nope.pdf"})
    got = opening(view)
    key(view)
    check("FP1 E1 missing: greyed, the line names pdf_pane_pdf, the "
          "sibling not used", got == (
              False, "Show this line in nope.pdf -- pdf_pane_pdf points "
              "there, and it does not exist", True)
          and MESSAGES == ["PdfPane: pdf_pane_pdf points to nope.pdf, "
                           "which does not exist"] and not JUMPS,
          repr((got, MESSAGES, JUMPS)))
    del MESSAGES[:]
    key(TexView(ch), pdf="gone.pdf")
    check("FP1 E1 missing by the pdf argument: the line names it",
          MESSAGES == ["PdfPane: the command's pdf argument points to "
                       "gone.pdf, which does not exist"] and not JUMPS,
          repr(MESSAGES))
    real_place = F.place
    F.place = lambda p: ("far", None) if "far share" in p else ("", None)
    try:
        far = path("fp1 far share", "x.pdf")
        view = TexView(ch, settings={"pdf_pane_pdf": far})
        with counted() as seen:
            got = opening(view)
        check("FP1 E1 in another location: named, enabled, no stat of it",
              got == (True, "Show this line in %s" % name_of(far, ch), True)
              and far not in seen["stat"], repr((got, seen["stat"])))
    finally:
        F.place = real_place
    # The project anchor against the .tex anchor, through each caller.
    proj = path("fp1 anchor proj")
    ch1 = write(os.path.join(proj, "chapters", "ch1.tex"), "x")
    built = os.path.join(proj, "build", "main.pdf")
    sidecar(built, [dot(proj, "main.tex"), dot(proj, "chapters/ch1.tex")])
    WIN._project = {"settings": {"pdf_pane_pdf": "build/main.pdf"}}
    WIN._project_file = os.path.join(proj, "thesis.sublime-project")
    view = TexView(ch1, settings={"pdf_pane_pdf": "build/main.pdf"})
    got = opening(view)
    check("FP1 the project anchor: _menu_state names the project's PDF",
          got == (True, "Show this line in ../build/main.pdf", True),
          repr(got))
    del JUMPS[:]
    key(view)
    check("FP1 the project anchor: the forward command jumps there",
          JUMPS and JUMPS[-1][1] == built, repr(JUMPS))
    check("FP1 the project anchor: resolve_pdf takes it",
          V.resolve_pdf(None, ch1, "", "build/main.pdf",
                        anchor=proj) == built
          and V.resolve_pdf(None, ch1, "", "build/main.pdf") is None)
    WIN._project_file = None
    got = opening(view)
    check("FP1 a project with no file: the .tex anchor (missing here)",
          got[0] is False and "pdf_pane_pdf points there" in got[1],
          repr(got))
    WIN._project = None
    # A record under E1: never used.
    F.remember(F.respelled(ch), sib, True, True)
    for value, want in (("out/x.pdf", (True, "Show this line in out/x.pdf",
                                       True)),
                        ("nope.pdf", (False, "Show this line in nope.pdf -- "
                                      "pdf_pane_pdf points there, and it "
                                      "does not exist", True))):
        view = TexView(ch, settings={"pdf_pane_pdf": value})
        settle(view)
        got = opening(view)
        check("FP1 a record under E1 (%s): never used" % value,
              got == want, repr(got))


guarded("FP1", fp1)


def fp2():
    folder = path("fp2 e2")
    write(os.path.join(folder, "main.tex"), DOC)
    ch = write(os.path.join(folder, "parts", "ch.tex"), "x")
    view = TexView(ch, "% !TEX root = ../mian.tex\n")
    got = opening(view)
    key(view)
    check("FP2 (r) a typo'd root: greyed, the same line on the key",
          got == (False, "Show this line in the PDF -- %!TEX root names "
                  "../mian.tex, which does not exist", True)
          and MESSAGES == ["PdfPane: %!TEX root names ../mian.tex, which "
                           "does not exist"], repr((got, MESSAGES)))
    # (a) the first existing candidate, no tab override.
    root_pdf = pdf_only(os.path.join(folder, "main.pdf"))
    sidecar(root_pdf, [dot(folder, "main.tex")])
    own = pdf_only(os.path.join(folder, "parts", "ch.pdf"))
    sidecar(own, [dot(folder, "parts/ch.tex")])
    V.VIEWERS[904] = FakeViewer(own)
    TexView(None, name="PDFTAB", settings={"pdf_pane_path": own})
    view = TexView(ch, "% !TEX root = ../main.tex\n")
    with counted() as seen:
        got = opening(view)
    check("FP2 (a) the first existing candidate, a tab on a lower one does "
          "not override, no find_view", got == (
              True, "Show this line in ../main.pdf", True)
          and seen["find_view"] == 0, repr((got, seen["find_view"])))
    V.VIEWERS.clear()
    for p in (root_pdf, own):
        os.remove(p)
    # (b)1: the root's build in the root's own folder, past the walk.
    deep = path("fp2 deep")
    write(os.path.join(deep, "main.tex"), DOC)
    dch = write(os.path.join(deep, "a", "b", "c", "d", "ch.tex"), "x")
    build = os.path.join(deep, "build", "main.pdf")
    sidecar(build, [dot(deep, "main.tex"), dot(deep, "a/b/c/d/ch.tex")])
    view = TexView(dch, "% !TEX root = ../../../../main.tex\n")
    settle(view)
    got = opening(view)
    check("FP2 (b)1 one root build, in the root's folder the walk does not "
          "reach: it", got == (True, "Show this line in %s"
                               % name_of(build, dch), True), repr(got))
    second = os.path.join(deep, "out", "main.pdf")
    sidecar(second, [dot(deep, "main.tex"), dot(deep, "a/b/c/d/ch.tex")])
    settle(view)
    got = opening(view)
    key(view)
    panel = WIN.panels[-1] if WIN.panels else None
    check("FP2 (b)1 two root builds: 'a PDF…', the key's list limited to "
          "them", got == (True, "Show this line in a PDF\u2026", True)
          and panel is not None and sorted(panel.triggers()[:2]) == sorted(
              [name_of(build, dch), name_of(second, dch)])
          and len(panel.items) == 3, repr((got, panel and
                                          panel.triggers())))
    F.remember(F.respelled(dch), second, True, True)
    settle(view)
    got = opening(view)
    check("FP2 (b)1 two root builds, a valid record among them: used",
          got == (True, "Show this line in %s" % name_of(second, dch),
                  True), repr(got))
    reset()
    # (b)2: a root-name PDF without data; (b)3: NOT-BUILT.
    nb = path("fp2 nb")
    write(os.path.join(nb, "main.tex"), DOC)
    nch = write(os.path.join(nb, "parts", "ch.tex"), "x")
    view = TexView(nch, "% !TEX root = ../main.tex\n")
    settle(view)
    got = opening(view)
    key(view)
    check("FP2 (b)3 nothing built: greyed 'not built yet', the key's line "
          "names the root", got == (
              False, "Show this line in ../main.pdf -- not built yet", True)
          and MESSAGES[-1:] == ["PdfPane: main.pdf is not built yet -- "
                                "build main.tex (the %!TEX root of "
                                "ch.tex)"], repr((got, MESSAGES)))
    nodata = pdf_only(os.path.join(nb, "build", "main.pdf"))
    settle(view)
    got = opening(view)
    check("FP2 (b)2 a root-name PDF with no data: the no-data row, never "
          "'not built yet'", got == (
              False, "Show this line in %s -- it has no SyncTeX data"
              % name_of(nodata, nch), True), repr(got))
    # A record under E2(a) and under a single E2(b) target: never used.
    other = os.path.join(nb, "elsewhere.pdf")
    sidecar(other, [dot(nb, "other.tex"), dot(nb, "parts/other.tex")])
    F.remember(F.respelled(nch), other, True, True)
    settle(view)
    got = opening(view)
    check("FP2 a record under a single E2(b) target: never used",
          got[1] == "Show this line in %s -- it has no SyncTeX data"
          % name_of(nodata, nch), repr(got))
    rp = pdf_only(os.path.join(nb, "main.pdf"))
    sidecar(rp, [dot(nb, "main.tex")])
    got = opening(view)
    check("FP2 a record under E2(a): never used",
          got == (True, "Show this line in ../main.pdf", True), repr(got))


guarded("FP2", fp2)


def stale_list(view):
    """The key on a .tex whose record went stale: (the Resolution the list
    was opened on, the list's placeholder, its rows' details lines)."""
    seen = []
    real_choose = P.choose

    def spy(view_, facts_, res_, *args, **kwargs):
        seen.append(res_)
        return real_choose(view_, facts_, res_, *args, **kwargs)
    P.choose = spy
    try:
        key(view)
    finally:
        P.choose = real_choose
    panel = WIN.panels[-1] if WIN.panels else None
    return (seen[-1] if seen else None, panel and panel.placeholder,
            [line for item in (panel.items if panel else ())
             for line in (item.details if isinstance(item, Item)
                          else item[1:])])


def fp3():
    folder, ch1 = thesis("fp3 rec")
    build = os.path.join(folder, "build", "main.pdf")
    chosen = os.path.join(folder, "other", "x.pdf")
    sidecar(chosen, [dot(folder, "main.tex"),
                     dot(folder, "chapters/ch1.tex")])
    sib = os.path.join(folder, "chapters", "ch1.pdf")
    view = TexView(ch1)
    key_ = F.respelled(ch1)
    F.remember(key_, chosen, True, True)
    settle(view)
    got = opening(view)
    check("FP3 a valid record: it, before D-USE",
          got == (True, "Show this line in ../other/x.pdf", True), repr(got))
    sidecar(sib, [dot(folder, "chapters/ch1.tex")])
    settle(view)
    got = opening(view)
    check("FP3 a valid record: it, before the sibling",
          got == (True, "Show this line in ../other/x.pdf", True), repr(got))
    os.remove(sib)
    os.remove(os.path.splitext(sib)[0] + ".synctex.gz")
    # V1 proven gone.
    os.rename(chosen, chosen + ".moved")
    settle(view)
    got = opening(view)
    res, placeholder, details = stale_list(view)
    check("FP3 V1 proven gone: 'a PDF…', the plain question, the "
          "record's row says why (his decision 2026-12-13: no reason in "
          "front)", got == (True, "Show this line in a PDF\u2026", True)
          and res is not None and res.tier == "record"
          and res.reason == "../other/x.pdf is gone"
          and placeholder == "Show ch1.tex:12 in which PDF?"
          and "chosen before -- ../other/x.pdf is gone" in details,
          repr((got, res, placeholder, details)))
    os.rename(chosen + ".moved", chosen)
    # V1 unreachable: used.
    unreachable = path("fp3 nowhere", "deep", "x.pdf")
    F.remember(key_, unreachable, True, True)
    settle(view)
    del JUMPS[:]
    key(view)
    check("FP3 V1 unreachable (its folder does not list): the record is "
          "used", JUMPS and JUMPS[-1][1] == unreachable, repr(JUMPS))
    # V2: it listed at the pick, the newest version does not.
    F.remember(key_, chosen, True, True)
    sidecar(chosen, [dot(folder, "main.tex"), dot(folder, "other.tex")])
    settle(view)
    got = opening(view)
    check("FP3 V2 no longer listed: 'a PDF…'",
          got == (True, "Show this line in a PDF\u2026", True)
          and not F.last_look(key_).record_check.valid, repr(got))
    res, placeholder, details = stale_list(view)
    check("FP3 V2's list: the plain question, the record's row says why",
          res is not None and res.tier == "record"
          and placeholder == "Show ch1.tex:12 in which PDF?"
          and "chosen before -- ../other/x.pdf no longer lists ch1.tex"
          in details, repr((res, placeholder, details)))
    # A record that never listed is kept.
    F.remember(key_, chosen, False, True)
    settle(view)
    got = opening(view)
    check("FP3 a record that never listed is kept",
          got == (True, "Show this line in ../other/x.pdf", True), repr(got))
    # V2 needs "not listed", never an unknown verdict ("folded": a listing
    # failed): the record is kept.
    sidecar(chosen, [dot(folder, "main.tex"),
                     dot(folder, "chapters/CH1.tex")])
    F.remember(key_, chosen, True, True)
    real_names = SAVENET.names_the_pdf

    def folded(a, b, path=os.path, scandir=None, lexists=None):
        if a == b:
            return "exact"
        return "folded" if a.casefold() == b.casefold() else "not"
    SAVENET.names_the_pdf = folded
    try:
        settle(view)
    finally:
        SAVENET.names_the_pdf = real_names
    got = opening(view)
    check("FP3 V2 on an unknown verdict: the record is kept",
          got == (True, "Show this line in ../other/x.pdf", True)
          and F.last_look(key_).record_check.valid, repr(got))
    # V3 needs its transition: a main unknown at the pick (main False)
    # stays kept when that main is gone now.
    write(os.path.join(folder, "old.tex"), DOC)
    sidecar(chosen, [dot(folder, "old.tex"),
                     dot(folder, "chapters/ch1.tex")])
    F.remember(key_, chosen, True, False)
    os.remove(os.path.join(folder, "old.tex"))
    settle(view)
    got = opening(view)
    check("FP3 V3 without its transition (main not present at the pick): "
          "kept", F.last_look(key_).record_check.valid, repr(got))
    # V3, a `/./` main and an absolute one.
    for label, main in (("a /./ main", dot(folder, "old.tex")),
                        ("an absolute main", folder + "/old.tex")):
        write(os.path.join(folder, "old.tex"), DOC)
        sidecar(chosen, [main, dot(folder, "chapters/ch1.tex")])
        F.remember(key_, chosen, True, True)
        os.remove(os.path.join(folder, "old.tex"))
        settle(view)
        got = opening(view)
        check("FP3 V3 orphaned, %s: 'a PDF…'" % label,
              got == (True, "Show this line in a PDF\u2026", True)
              and "which is gone" in (F.last_look(key_).record_check.reason
                                      or ""), repr(got))
        res, placeholder, details = stale_list(view)
        check("FP3 V3's list, %s: the plain question, the record's row "
              "says why" % label, res is not None and res.tier == "record"
              and placeholder == "Show ch1.tex:12 in which PDF?"
              and "chosen before -- ../other/x.pdf was built from old.tex, "
              "which is gone" in details, repr((res, placeholder, details)))
    # Invalid: never the sibling nor D-USE in its place.
    sidecar(sib, [dot(folder, "chapters/ch1.tex")])
    settle(view)
    got = opening(view)
    check("FP3 an invalid record: neither the sibling nor D-USE instead",
          got == (True, "Show this line in a PDF\u2026", True)
          and os.path.isfile(build), repr(got))


guarded("FP3", fp3)


def fp4():
    folder, ch1 = thesis("fp4 order")
    sib = os.path.join(folder, "chapters", "ch1.pdf")
    sidecar(sib, ["/elsewhere/./ch1.tex"])        # not a build that lists
    view = TexView(ch1)
    settle(view)
    got = opening(view)
    check("FP4 the sibling beats D-USE with no record",
          got == (True, "Show this line in ch1.pdf", True), repr(got))
    F.remember(F.respelled(ch1), os.path.join(folder, "build", "main.pdf"),
               True, True)
    settle(view)
    got = opening(view)
    check("FP4 a valid record beats the sibling",
          got == (True, "Show this line in ../build/main.pdf", True),
          repr(got))


guarded("FP4", fp4)


def fp5():
    folder, ch1 = thesis("fp5 duse")
    view = TexView(ch1)
    settle(view)
    check("FP5 one build lists it: D-USE", opening(view) == (
        True, "Show this line in ../build/main.pdf", True))
    old = os.path.join(folder, "out", "old.pdf")
    sidecar(old, [dot(folder, "old.tex"), dot(folder, "chapters/ch1.tex")])
    settle(view)
    got = opening(view)
    check("FP5 one plus an orphan: the one", got == (
        True, "Show this line in ../build/main.pdf", True), repr(got))
    bad = os.path.join(folder, "out", "bad.pdf")
    sidecar(bad, [dot(folder, "main.tex")], truncated=True)
    settle(view)
    got = opening(view)
    check("FP5 one plus an unknown: CHOOSE", got == (
        True, "Show this line in a PDF\u2026", True), repr(got))
    os.remove(os.path.splitext(bad)[0] + ".synctex.gz")
    write(os.path.join(folder, "thesis.tex"), DOC)
    sidecar(os.path.join(folder, "out", "thesis.pdf"), [
        dot(folder, "thesis.tex"), dot(folder, "chapters/ch1.tex")])
    settle(view)
    got = opening(view)
    check("FP5 two build list it: CHOOSE", got == (
        True, "Show this line in a PDF\u2026", True), repr(got))


guarded("FP5", fp5)


def fp6():
    folder = path("fp6 main")
    main = write(os.path.join(folder, "main.tex"), DOC)
    view = TexView(main, DOC)
    settle(view)
    got = opening(view)
    key(view)
    check("FP6 a main file with no PDF: NOT-BUILT, and its key line",
          got == (False, "Show this line in main.pdf -- not built yet", True)
          and MESSAGES[-1:] == ["PdfPane: main.pdf is not built yet -- "
                                "build main.tex"], repr((got, MESSAGES)))
    nodata = pdf_only(os.path.join(folder, "build", "main.pdf"))
    settle(view)
    got = opening(view)
    check("FP6 a no-data build/main.pdf: the no-data row", got == (
        False, "Show this line in build/main.pdf -- it has no SyncTeX data",
        True), repr(got))
    sidecar(nodata, [dot(folder, "main.tex")])
    settle(view)
    got = opening(view)
    check("FP6 its -outdir build: D-USE", got == (
        True, "Show this line in build/main.pdf", True), repr(got))


guarded("FP6", fp6)

# ============================================================ FR: the cost


def fr1():
    folder, ch1 = thesis("fr1 cost")
    view = TexView(ch1)
    settle(view)
    build = os.path.join(folder, "build", "main.pdf")
    sib = os.path.join(folder, "chapters", "ch1.pdf")
    gz = os.path.splitext(build)[0]
    with counted() as seen:
        got = opening(view)
    want = sorted([sib, build, os.path.join(folder, "main.tex"),
                   gz + ".synctex.gz", gz + ".synctex", gz + ".synctex.gz"])
    check("FR1 a D-USE target: sibling, target, its main, its sidecars, one "
          "mtime -- nothing else, no listing, no inflate, no find_view",
          got[0] and sorted(seen["stat"]) == want and not seen["scandir"]
          and not seen["gzip"] and seen["find_view"] == 0,
          repr((sorted(seen["stat"]), seen["scandir"], seen["gzip"])))
    write(os.path.join(folder, "thesis.tex"), DOC)
    sidecar(os.path.join(folder, "out", "thesis.pdf"), [
        dot(folder, "thesis.tex"), dot(folder, "chapters/ch1.tex")])
    settle(view)
    with counted() as seen:
        got = opening(view)
    check("FR1 CHOOSE: the sibling's isfile only", got == (
        True, "Show this line in a PDF\u2026", True)
        and seen["stat"] == [sib], repr(seen["stat"]))
    out = os.path.join(folder, "chapters", "x.pdf")
    sidecar(out, [dot(folder, "chapters/ch1.tex")])
    e1 = TexView(ch1, settings={"pdf_pane_pdf": "x.pdf"})
    with counted() as seen:
        got = opening(e1)
    xs = os.path.splitext(out)[0]
    check("FR1 E1 exists: isfile, its sidecars, one mtime", got[0]
          and sorted(seen["stat"]) == sorted([out, xs + ".synctex.gz",
                                              xs + ".synctex",
                                              xs + ".synctex.gz"]),
          repr(seen["stat"]))
    e1m = TexView(ch1, settings={"pdf_pane_pdf": "y.pdf"})
    with counted() as seen:
        opening(e1m)
    check("FR1 E1 missing: its isfile only",
          seen["stat"] == [os.path.join(folder, "chapters", "y.pdf")],
          repr(seen["stat"]))
    r = TexView(ch1, "% !TEX root = ../nope.tex\n")
    with counted() as seen:
        opening(r)
    check("FR1 E2(r): the root's stat only",
          seen["stat"] == [os.path.join(folder, "nope.tex")],
          repr(seen["stat"]))
    py = TexView(os.path.join(folder, "x.py"), name="PY")
    del CALLS[:]
    with counted() as seen:
        got = opening(py)
    check("FR1 a .py: no stat, no look, one file_name per call (master's)",
          got == (False, "Show this line in the PDF", False)
          and seen["stat"] == []
          and not F._TEX.get(F.respelled(py._path))
          and all(c == ("PY", "file_name") for c in CALLS
                  if c[0] == "PY" and c[1] not in ("id", "change_count")),
          repr((got, seen["stat"], CALLS)))


guarded("FR1", fr1)


def fr2():
    folder, ch1 = thesis("fr2 first")
    chosen = os.path.join(folder, "build", "main.pdf")
    F.remember(F.respelled(ch1), chosen, True, True)
    with F._lock:
        F._TEX.clear()
    F.load_choices(force=True)
    view = TexView(ch1)
    got = opening(view)
    check("FR2 before any look: a record captions its name, enabled",
          got == (True, "Show this line in ../build/main.pdf", True),
          repr(got))
    reset()
    folder, ch1 = thesis("fr2 none")
    got = opening(TexView(ch1))
    check("FR2 before any look: anything else is 'a PDF…', enabled",
          got == (True, "Show this line in a PDF\u2026", True), repr(got))


guarded("FR2", fr2)

# ============================================================ FF: rule F


def ff():
    # FF1 X -> X.
    folder, ch1 = thesis("ff1")
    view = TexView(ch1)
    settle(view)
    click(view)
    check("FF1 caption X, now X: the jump at the clicked line",
          JUMPS == [(ch1, os.path.join(folder, "build", "main.pdf"), 5, 6)],
          repr(JUMPS))
    reset()
    # FF2 "a PDF…" -> a target: the list, it first and preselected.
    folder, ch1 = thesis("ff2")
    view = TexView(ch1)
    got = opening(view, {"text_point": 405, "x": 1.0, "y": 1.0})
    click(view)
    panel = WIN.panels[-1] if WIN.panels else None
    check("FF2 'a PDF…', now a target: the list, that PDF first and "
          "preselected", got[1] == "Show this line in a PDF\u2026"
          and panel is not None and panel.selected == 0
          and panel.triggers()[0] == "../build/main.pdf" and not JUMPS,
          repr((got, panel and panel.triggers())))
    reset()
    # FF3 "a PDF…" -> NOT-BUILT: its line.
    folder = path("ff3")
    main = write(os.path.join(folder, "main.tex"), DOC)
    view = TexView(main, DOC)
    click(view)
    check("FF3 'a PDF…', now NOT-BUILT: its line",
          MESSAGES == ["PdfPane: main.pdf is not built yet -- build "
                       "main.tex"] and not JUMPS and not WIN.panels,
          repr(MESSAGES))
    reset()
    # FF4 X in another location, unchecked: it exists -> the jump.
    folder = path("ff4")
    ch = write(os.path.join(folder, "ch.tex"), "x")
    far = path("ff4 far share", "x.pdf")
    sidecar(far, [dot(folder, "ch.tex")])
    real_place = F.place
    F.place = lambda p: ("far", None) if "far share" in p else ("", None)
    try:
        view = TexView(ch, settings={"pdf_pane_pdf": far})
        click(view)
    finally:
        F.place = real_place
    check("FF4 X unchecked in another location, it exists: the jump",
          JUMPS and JUMPS[-1][1] == far, repr((JUMPS, MESSAGES)))
    reset()
    # FF5 X -> CHOOSE, and FF6 X -> Y, the look held across the change.
    for label, change, want in (
            ("FF5 caption X, now CHOOSE: 'the menu showed X, but <reason> "
             "-- choose its PDF', then the list", "second",
             "PdfPane: the menu showed ../build/main.pdf, but 2 builds list "
             "ch1.tex -- choose its PDF"),
            ("FF6 caption X, now Y: 'right-click again'", "moved",
             "PdfPane: the menu showed ../build/main.pdf, but ../out/"
             "thesis.pdf is the PDF for ch1.tex now -- right-click again")):
        folder, ch1 = thesis(label[:3])
        view = TexView(ch1)
        settle(view)
        with Gate() as gate:
            before = threads()
            got = opening(view)
            gate.arrived.wait(5)
            write(os.path.join(folder, "thesis.tex"), DOC)
            sidecar(os.path.join(folder, "out", "thesis.pdf"), [
                dot(folder, "thesis.tex"), dot(folder, "chapters/ch1.tex")])
            if change == "moved":
                os.remove(os.path.join(folder, "build", "main.pdf"))
            cmd = P.PdfPaneForwardSearchCommand(view)
            if cmd.is_enabled(event=dict(MENU_AT), in_menu=True):
                cmd.run(None, event=dict(MENU_AT), in_menu=True)
            gate.release()
            deliver(before)
        opened = bool(WIN.panels)
        check(label, got[1] == "Show this line in ../build/main.pdf"
              and MESSAGES[:1] == [want] and not JUMPS
              and opened == (change == "second"),
              repr((got, MESSAGES, JUMPS, opened)))
        reset()
    # `named` held across a second opening during the wait.
    folder, ch1 = thesis("ff named")
    other_folder, other = thesis("ff named other")
    view, view2 = TexView(ch1), TexView(other, name="TEX2")
    settle(view)
    settle(view2)
    with Gate() as gate:
        before = threads()
        opening(view)
        cmd = P.PdfPaneForwardSearchCommand(view)
        cmd.is_enabled(event=dict(MENU_AT), in_menu=True)
        cmd.run(None, event=dict(MENU_AT), in_menu=True)
        gate.arrived.wait(5)
        opening(view2, {"text_point": 205, "x": 5.0, "y": 5.0})
        gate.release()
        deliver(before)
    check("FF named is held across a second opening during the wait",
          JUMPS[:1] == [(ch1, os.path.join(folder, "build", "main.pdf"), 5,
                         6)] and not MESSAGES, repr((JUMPS, MESSAGES)))
    reset()
    # A rename in a terminal, no activation: 'a PDF…', the click says V3.
    folder, ch1 = thesis("ff rename")
    build = os.path.join(folder, "build", "main.pdf")
    view = TexView(ch1)
    F.remember(F.respelled(ch1), build, True, True)
    settle(view)
    os.rename(os.path.join(folder, "main.tex"),
              os.path.join(folder, "thesis.tex"))
    got = opening(view, {"text_point": 405, "x": 2.0, "y": 2.0})
    click(view, {"text_point": 405, "x": 2.0, "y": 2.0})
    panel = WIN.panels[-1] if WIN.panels else None
    details = [line for item in (panel.items if panel else ())
               for line in item.details]
    check("FF rename with no activation: 'a PDF…' (F6's main stat), the "
          "click's list gives V3's reason in the record's row, the plain "
          "question (his decision 2026-12-13)", got[1] == "Show this line "
          "in a PDF\u2026" and panel is not None and panel.placeholder ==
          "Show ch1.tex:5 in which PDF?" and "chosen before -- "
          "../build/main.pdf was built from main.tex, which is gone"
          in details, repr((got, panel and panel.placeholder, details)))


guarded("FF1-FF6", ff)


def ff7():
    folder, ch1 = thesis("ff7")
    view = TexView(ch1)
    keyname = F.respelled(ch1)
    with Gate() as gate:
        before = threads()
        F.activated(view)
        gate.arrived.wait(5)
        seq = looks_started(keyname)
        P.PdfPaneForwardSearchCommand(view).run(None, line=5)
        P.PdfPaneForwardSearchCommand(view).run(None, line=9)
        started = looks_started(keyname)
        gate.release()
        deliver(before)
    check("FF7 a press during a running look waits for that look alone",
          started == seq and looks_started(keyname) == seq, repr(
              (seq, started, looks_started(keyname))))
    check("FF7 two presses: the latest's point, one jump",
          [j[2] for j in JUMPS] == [9], repr(JUMPS))


guarded("FF7", ff7)


def ff8():
    folder, ch1 = thesis("ff8")
    write(os.path.join(folder, "thesis.tex"), DOC)
    sidecar(os.path.join(folder, "out", "thesis.pdf"), [
        dot(folder, "thesis.tex"), dot(folder, "chapters/ch1.tex")])
    view = TexView(ch1)
    with Gate() as gate:
        before = threads()
        P.PdfPaneForwardSearchCommand(view).run(None)
        gate.arrived.wait(5)
        waiting = view.status.get(F.STATUS_KEY)
        gate.release()
        deliver(before)
    check("FF8 the key while it waits, erased at the answer",
          waiting == "PdfPane: looking for the PDF of ch1.tex\u2026"
          and F.STATUS_KEY not in view.status and WIN.panels,
          repr((waiting, view.status)))
    view.status[F.STATUS_KEY] = "x"
    answer_panel(-1)
    check("FF8 Escape erases it", F.STATUS_KEY not in view.status
          and not JUMPS and not store(), repr(view.status))
    # Held past the bound: the step's line, erased when the look ends.
    real_list, gate2 = F._list, threading.Event()
    hold = threading.Event()

    def held(folder_, look, scandir):
        if not gate2.is_set():
            look.step = "listing %s" % folder_
            HELD.add(threading.current_thread())
            hold.set()
            gate2.wait(20)
            HELD.discard(threading.current_thread())
        return real_list(folder_, look, scandir)
    F._list, F.WAIT_MS = held, 300
    try:
        before = threads()
        P.PdfPaneForwardSearchCommand(view).run(None)
        hold.wait(5)
        for _ in range(100):
            sublime.drain()
            if "gave up" in view.status.get(F.STATUS_KEY, ""):
                break
            time.sleep(0.02)
        gave_up = view.status.get(F.STATUS_KEY)
        gate2.set()
        unheld()
        deliver(before)

    finally:
        F._list, F.WAIT_MS = real_list, 5000
        gate2.set()
    check("FF8 a look held past the bound: the step's line",
          gave_up == "PdfPane: gave up waiting for the PDF of ch1.tex -- "
          "still listing %s" % os.path.join(folder, "chapters"),
          repr(gave_up))
    check("FF8 ... erased when that look ends, nothing acted",
          F.STATUS_KEY not in view.status and len(WIN.panels) == 1
          and not JUMPS, repr((view.status, len(WIN.panels))))


guarded("FF8", ff8)


def ff9():
    """F-A: every opening is a press, a reopening at the same pixel with
    no edit too (its description starts the look); the click starts none
    of its own and is answered by its opening's look."""
    # A rename in a terminal and a new build, no activation, then the
    # same pixel again: the reopening's look sees thesis.pdf.
    folder, ch1 = thesis("ff9 rename")
    view = TexView(ch1)
    keyname = F.respelled(ch1)
    settle(view)
    before = threads()
    opening(view)
    deliver(before)
    n0 = looks_started(keyname)
    os.rename(os.path.join(folder, "main.tex"),
              os.path.join(folder, "thesis.tex"))
    sidecar(os.path.join(folder, "build", "thesis.pdf"), [
        dot(folder, "thesis.tex"), dot(folder, "chapters/ch1.tex")])
    before = threads()
    got = opening(view)
    n1 = looks_started(keyname)
    cmd = P.PdfPaneForwardSearchCommand(view)
    if cmd.is_enabled(event=dict(MENU_AT), in_menu=True):
        cmd.run(None, event=dict(MENU_AT), in_menu=True)
    n2 = looks_started(keyname)
    deliver(before)
    panel = WIN.panels[-1] if WIN.panels else None
    check("FF9 rename: the reopening starts one look, the list has "
          "thesis.pdf first and preselected",
          n1 == n0 + 1 and n2 == n1 and panel is not None
          and panel.triggers()[0] == "../build/thesis.pdf"
          and "../build/main.pdf" in panel.triggers()[1:]
          and panel.selected == 0 and not JUMPS,
          repr((n0, n1, n2, got, panel and panel.triggers(),
                panel and panel.selected, JUMPS, MESSAGES)))
    reset()
    # A second build listing ch1.tex, made after the first opening's look
    # was delivered: the reopening's look sees two builds.
    folder, ch1 = thesis("ff9 build")
    view = TexView(ch1)
    keyname = F.respelled(ch1)
    settle(view)
    before = threads()
    opening(view)
    deliver(before)
    n0 = looks_started(keyname)
    write(os.path.join(folder, "thesis.tex"), DOC)
    sidecar(os.path.join(folder, "out", "thesis.pdf"), [
        dot(folder, "thesis.tex"), dot(folder, "chapters/ch1.tex")])
    before = threads()
    got = opening(view)
    n1 = looks_started(keyname)
    cmd = P.PdfPaneForwardSearchCommand(view)
    if cmd.is_enabled(event=dict(MENU_AT), in_menu=True):
        cmd.run(None, event=dict(MENU_AT), in_menu=True)
    n2 = looks_started(keyname)
    deliver(before)
    check("FF9 second build: the reopening starts one look, the click none",
          n1 == n0 + 1 and n2 == n1, repr((n0, n1, n2)))
    check("FF9 second build: 'the menu showed X, but 2 builds list it -- "
          "choose its PDF', then the list",
          MESSAGES[:1] == ["PdfPane: the menu showed ../build/main.pdf, but "
                           "2 builds list ch1.tex -- choose its PDF"]
          and bool(WIN.panels) and not JUMPS,
          repr((got, MESSAGES, JUMPS, len(WIN.panels))))
    reset()
    # The control: an opening whose look has finished, then its click.
    folder, ch1 = thesis("ff9 inherit")
    view = TexView(ch1)
    keyname = F.respelled(ch1)
    settle(view)
    before = threads()
    opening(view)
    deliver(before)
    n0 = looks_started(keyname)
    before = threads()
    cmd = P.PdfPaneForwardSearchCommand(view)
    if cmd.is_enabled(event=dict(MENU_AT), in_menu=True):
        cmd.run(None, event=dict(MENU_AT), in_menu=True)
    deliver(before)
    check("FF9 the click inherits: no look at the click, FF1's jump",
          looks_started(keyname) == n0
          and JUMPS == [(ch1, os.path.join(folder, "build", "main.pdf"), 5,
                         6)],
          repr((n0, looks_started(keyname), JUMPS, MESSAGES)))


guarded("FF9", ff9)

# ============================================================ FK: routes


def fk1():
    folder, ch1 = thesis("fk1", builds=())
    view = TexView(ch1)
    for route, kwargs in (("the key", {}), ("the palette's forward search",
                                             {}),
                          ("the gesture", {"event": {"button": 1, "x": 35.0,
                                                     "y": 61.0}})):
        del WIN.panels[:], DIALOGS[:], MESSAGES[:]
        write(os.path.join(folder, "chapters", "n.pdf"))   # to list
        key(view, **kwargs)
        check("FK1 %s in CHOOSE: the list (Q6), no 'no PDF found'" % route,
              len(WIN.panels) == 1 and not any(
                  "no PDF found" in m for m in MESSAGES), repr(MESSAGES))
    main = write(os.path.join(folder, "solo", "main.tex"), DOC)
    del MESSAGES[:]
    key(TexView(main, DOC))
    nb = MESSAGES[-1:]
    key(TexView(ch1, settings={"pdf_pane_pdf": "none.pdf"}))
    e1 = MESSAGES[-1:]
    key(TexView(ch1, "% !TEX root = ../nope.tex\n"))
    e2 = MESSAGES[-1:]
    check("FK1 NOT-BUILT, E1 missing and E2(r) each say their line",
          nb == ["PdfPane: main.pdf is not built yet -- build main.tex"]
          and e1 == ["PdfPane: pdf_pane_pdf points to none.pdf, which does "
                     "not exist"]
          and e2 == ["PdfPane: %!TEX root names ../nope.tex, which does not "
                     "exist"], repr((nb, e1, e2)))
    rnw = write(os.path.join(folder, "x.rnw"), "x")
    del MESSAGES[:], WIN.panels[:]
    key(TexView(rnw))
    check("FK1 .rnw keeps today's path", MESSAGES == [
        "PdfPane: no PDF found for x.rnw -- build it, or point at it with "
        "%!TEX root / \"pdf_pane_pdf\""] and not WIN.panels, repr(MESSAGES))


guarded("FK1", fk1)

# ============================================================ FL: the list


def fl_project():
    folder, ch1 = thesis("fl list")
    build = os.path.join(folder, "build", "main.pdf")
    write(os.path.join(folder, "thesis.tex"), DOC)
    tabbed = os.path.join(folder, "out", "thesis.pdf")
    sidecar(tabbed, [dot(folder, "thesis.tex"),
                     dot(folder, "chapters/ch1.tex")])
    V.VIEWERS[905] = FakeViewer(tabbed)
    bad = os.path.join(folder, "chapters", "bad.pdf")
    sidecar(bad, [dot(folder, "main.tex")], truncated=True)
    orphan = os.path.join(folder, "out", "old.pdf")
    sidecar(orphan, [dot(folder, "old.tex"), dot(folder, "chapters/ch1.tex")])
    notes = pdf_only(os.path.join(folder, "chapters", "notes.pdf"))
    moved = os.path.join(folder, "chapters", "moved.pdf")
    sidecar(moved, ["/elsewhere/./main.tex", "/elsewhere/./chapters/ch1.tex"])
    foreign = os.path.join(folder, "build", "foreign.pdf")
    sidecar(foreign, ["/w/./main.tex"], raw=[b"Input:7:/w/\xff\xfe.tex"])
    return folder, ch1, dict(build=build, tabbed=tabbed, bad=bad,
                             orphan=orphan, notes=notes, moved=moved,
                             foreign=foreign)


def fl1():
    folder, ch1, p = fl_project()
    view = TexView(ch1)
    key(view, line=42)
    panel = WIN.panels[-1] if WIN.panels else Panel([], None)
    rows = [(i.trigger, i.details[:1], i.annotation) for i in panel.items]
    n = lambda k: name_of(p[k], ch1)               # noqa: E731
    want = [(n("tabbed"), [p["tabbed"]], ""), (n("build"), [p["build"]], ""),
            (n("bad"), [p["bad"]], "its SyncTeX data could not be read"),
            (n("orphan"), [p["orphan"]], "built from old.tex, which is gone"),
            (n("moved"), [p["moved"]], "its SyncTeX data does not name this "
             "file's path"),
            (n("notes"), [p["notes"]], "no SyncTeX data"),
            (n("foreign"), [p["foreign"]], "its SyncTeX names files in "
             "another encoding"),
            ("Browse for the PDF of ch1.tex\u2026", [], "")]
    check("FL1 sections, order, annotations, full paths", rows == want,
          "\n".join(map(repr, rows)))
    check("FL1 preselected: the first build neither unknown nor an orphan",
          panel.selected == 0, repr(panel.selected))
    check("FL1 the forward placeholder",
          panel.placeholder == "Show ch1.tex:42 in which PDF?",
          repr(panel.placeholder))
    palette(view)
    check("FL1 the palette's placeholder", WIN.panels[-1].placeholder ==
          "Choose the PDF for ch1.tex", repr(WIN.panels[-1].placeholder))
    reset()
    folder = path("fl1 empty")
    ch = write(os.path.join(folder, "ch.tex"), "x")
    os.makedirs(os.path.join(folder, ".git"))
    key(TexView(ch))
    check("FL1 only Browse: the dialog opens at once, from the .tex's folder",
          not WIN.panels and len(DIALOGS) == 1 and DIALOGS[0][2] == folder,
          repr((len(WIN.panels), DIALOGS)))
    reset()
    folder, ch1, p = fl_project()
    for k in ("tabbed", "build"):
        os.remove(os.path.splitext(p[k])[0] + ".synctex.gz")
    key(TexView(ch1))
    panel = WIN.panels[-1]
    check("FL1 nothing pickable: Browse preselected, never no-data, unknown "
          "or an orphan", panel.triggers()[panel.selected].startswith(
              "Browse"), repr((panel.selected, panel.triggers())))


guarded("FL1", fl1)


def fl2():
    folder, ch1, p = fl_project()
    view = TexView(ch1)
    keyname = F.respelled(ch1)
    F.remember(keyname, p["build"], True, True)
    os.rename(os.path.join(folder, "main.tex"), os.path.join(folder,
                                                               "m2.tex"))
    key(view)                      # V3: the list, the old record invalid
    triggers = WIN.panels[-1].triggers()
    answer_panel(triggers.index(name_of(p["notes"], ch1)))
    check("FL2 a no-data pick: his line, nothing stored, the old record "
          "kept, no jump", MESSAGES[-1:] == [P.NO_DATA_PICK] and not JUMPS
          and [r["pdf"] for r in store()] == [p["build"]],
          repr((MESSAGES, store())))
    key(view)
    answer_panel(-1)
    check("FL2 Escape: nothing stored, jumped or said; the invalid record "
          "stays", not JUMPS and [r["pdf"] for r in store()] == [p["build"]]
          and MESSAGES[-1:] == [P.NO_DATA_PICK], repr((MESSAGES, store())))
    key(view)
    triggers = WIN.panels[-1].triggers()
    answer_panel(triggers.index(name_of(p["moved"], ch1)))
    rec = store()[-1]
    check("FL2 a pick stored with `listed` and `main` of that moment, then "
          "the jump", rec == {"tex": keyname, "pdf": p["moved"],
                              "listed": False, "main": False}
          and JUMPS[-1][1] == p["moved"], repr((rec, JUMPS)))
    reset()
    folder, ch1 = thesis("fl2 same")
    view = TexView(ch1)
    palette(view)
    triggers = WIN.panels[-1].triggers()
    answer_panel(triggers.index("../build/main.pdf"))
    check("FL2 a pick equal to rule P's answer, no record: not stored",
          not store() and MESSAGES[-1:] == [
              "PdfPane: ch1.tex's PDF is ../build/main.pdf now"],
          repr((store(), MESSAGES)))
    write(os.path.join(folder, "thesis.tex"), DOC)
    other = os.path.join(folder, "out", "thesis.pdf")
    sidecar(other, [dot(folder, "thesis.tex"),
                    dot(folder, "chapters/ch1.tex")])
    palette(view)
    triggers = WIN.panels[-1].triggers()
    answer_panel(triggers.index(name_of(other, ch1)))
    check("FL2 another pick: stored, listed and main", store() == [
        {"tex": F.respelled(ch1), "pdf": other, "listed": True,
         "main": True}], repr(store()))
    # A held check: the bound and the key.
    real = S.sidecar_inputs
    hold = threading.Event()

    def held(side):
        HELD.add(threading.current_thread())
        hold.wait(20)
        HELD.discard(threading.current_thread())
        return real(side)
    palette(view)
    triggers = WIN.panels[-1].triggers()
    S.sidecar_inputs, F.WAIT_MS = held, 300
    try:
        before = threads()
        WIN.panels[-1].on_select(triggers.index("../build/main.pdf"))
        for _ in range(100):
            sublime.drain()
            if "gave up" in view.status.get(F.STATUS_KEY, ""):
                break
            time.sleep(0.02)
        said = view.status.get(F.STATUS_KEY)
        told = len(MESSAGES)
        hold.set()
        unheld()
        deliver(before)
    finally:
        S.sidecar_inputs, F.WAIT_MS = real, 5000
        hold.set()
    check("FL2 a held check: the key, and the bound's line",
          said == "PdfPane: gave up waiting for ../build/main.pdf -- still "
          "checking ../build/main.pdf", repr(said))
    check("FL2 a held check: its late answer is not acted on after 'gave "
          "up'", len(MESSAGES) == told and not JUMPS,
          repr(MESSAGES[told:]))


guarded("FL2", fl2)


def fl3():
    folder, ch1 = thesis("fl3 browse", builds=())
    view = TexView(ch1)
    key(view)                          # only Browse: the dialog
    picked = os.path.join(folder, "picked.pdf")
    sidecar(picked, [dot(folder, "chapters/ch1.tex")])
    answer_dialog(os.path.join(folder, "notes.txt"))
    check("FL3 a .txt: refused, said, the dialog again",
          MESSAGES[-1:] == ["PdfPane: notes.txt is not a PDF -- choose a "
                            ".pdf"] and len(DIALOGS) == 2 and not JUMPS,
          repr((MESSAGES, len(DIALOGS))))
    answer_dialog(None)
    check("FL3 Cancel: nothing", len(DIALOGS) == 2 and not JUMPS
          and not store())
    answer_dialog([picked])
    check("FL3 a list: its first, picked and jumped to",
          JUMPS and JUMPS[-1][1] == picked and store()[-1]["pdf"] == picked,
          repr((JUMPS, store())))
    second = os.path.join(folder, "second.pdf")
    sidecar(second, [dot(folder, "chapters/ch1.tex")])
    palette(view)
    answer_panel([i for i, t in enumerate(WIN.panels[-1].triggers())
                  if t.startswith("Browse")][0])
    answer_dialog(second)
    check("FL3 a str (the palette's Browse): stored", store()[-1]["pdf"]
          == second, repr(store()))


guarded("FL3", fl3)

# ============================================================ FC: palette


def fc1():
    folder, ch1 = thesis("fc1")
    view = TexView(ch1)
    cmd = P.PdfPaneChoosePdfCommand(view)
    py = P.PdfPaneChoosePdfCommand(TexView(os.path.join(folder, "a.py")))
    untitled = P.PdfPaneChoosePdfCommand(TexView(None))
    V.settings().set("synctex", False)
    off = cmd.is_visible()
    V.settings().set("synctex", True)
    check("FC1 listed in a .tex with synctex on only", cmd.is_visible()
          and not py.is_visible() and not untitled.is_visible() and not off)
    out = os.path.join(folder, "build", "main.pdf")
    lines = []
    WIN._project = {"settings": {"pdf_pane_pdf": "build/main.pdf"}}
    WIN._project_file = os.path.join(folder, "thesis.sublime-project")
    for settings, head in (({"pdf_pane_pdf": "build/main.pdf"}, ""),
                           ({"pdf_pane_pdf": "../build/main.pdf"}, ""),
                           ({}, "% !TEX root = ../main.tex\n"),
                           ({}, "% !TEX output_directory = ../build\n")):
        del MESSAGES[:]
        palette(TexView(ch1, head, settings=settings))
        lines.append(MESSAGES[-1] if MESSAGES else None)
    WIN._project = WIN._project_file = None
    check("FC1 each true source's line", lines == [
        "PdfPane: pdf_pane_pdf in thesis.sublime-project decides the PDF of "
        "ch1.tex -- change it there",
        "PdfPane: the pdf_pane_pdf setting decides the PDF of ch1.tex -- "
        "change it where it is set",
        "PdfPane: the %!TEX root line of ch1.tex decides its PDF -- change "
        "it there",
        "PdfPane: the %!TEX output_directory line of ch1.tex decides its "
        "PDF -- change it there"], "\n".join(map(repr, lines)))
    F.remember(F.respelled(ch1), out, True, True)
    del WIN.panels[:]
    palette(TexView(ch1, settings={"pdf_pane_pdf": "../build/main.pdf"}))
    panel = WIN.panels[-1] if WIN.panels else None
    check("FC1 a dormant record: a one-row list, Forget, the source's line "
          "its placeholder", panel is not None and panel.triggers() == [
              "Forget the PDF chosen for ch1.tex (../build/main.pdf)"]
          and panel.placeholder.startswith("the pdf_pane_pdf setting"),
          repr(panel and (panel.triggers(), panel.placeholder)))
    answer_panel(0)
    check("FC1 Forget: the record gone, his line", not store()
          and MESSAGES[-1:] == ["PdfPane: ch1.tex has no chosen PDF now -- "
                                "the next search looks for it again"],
          repr((store(), MESSAGES)))
    reset()
    deep = path("fc1 deep")
    write(os.path.join(deep, "main.tex"), DOC)
    dch = write(os.path.join(deep, "a", "ch.tex"), "x")
    for b in ("build/main.pdf", "out/main.pdf"):
        sidecar(os.path.join(deep, b), [dot(deep, "main.tex"),
                                        dot(deep, "a/ch.tex")])
    write(os.path.join(deep, "a", "zzz.pdf"))
    palette(TexView(dch, "% !TEX root = ../main.tex\n"))
    panel = WIN.panels[-1]
    check("FC1 E2(b) with several builds: the limited list", sorted(
        panel.triggers()[:-1]) == ["../build/main.pdf", "../out/main.pdf"],
        repr(panel.triggers()))
    answer_panel(0)
    check("FC1 a palette pick never jumps", not JUMPS and store()
          and MESSAGES[-1].endswith(" now"), repr((JUMPS, MESSAGES)))


guarded("FC1", fc1)

# ============================================================ FS: the store


def fs():
    one = S.respell(r"\\wsl$\Ubuntu\home\u\thesis\chapters\Ch1.tex")
    two = S.respell(r"\\wsl.localhost\ubuntu\home\u\thesis\chapters\ch1.tex")
    F.remember(one, "/a.pdf", True, True)
    F.remember(two, "/b.pdf", True, True)
    check("FS1 the store's key is respelled (Windows' rules)",
          F.respelled(r"\\wsl$\Ubuntu\home\u\ch1.tex", ntpath)
          == "\\\\wsl.localhost\\ubuntu\\home\\u\\ch1.tex"
          and F.respelled(r"c:\x\a.tex", ntpath) == "C:\\x\\a.tex",
          repr(F.respelled(r"\\wsl$\Ubuntu\home\u\ch1.tex", ntpath)))
    check("FS1 respelled exact keys: two case-distinct WSL .tex, two "
          "records", [r["tex"] for r in store()] == [one, two]
          and one.startswith("\\\\wsl.localhost\\ubuntu\\"),
          repr(store()))
    reset()
    folder = path("fs1 case")
    a = TexView(write(os.path.join(folder, "Ch1.tex"), "x"))
    b = TexView(write(os.path.join(folder, "ch1.tex"), "x"), name="TEX2")
    for view, pdf in ((a, "/a.pdf"), (b, "/b.pdf")):
        facts = F.capture(view)
        F.remember(facts.key, pdf, True, True)
    check("FS1 two case-distinct .tex views, two records", len(store()) == 2,
          repr(store()))
    reset()
    F.remember("/t/a.tex", "/a.pdf", True, True)
    with open(V._cache_file(F.CHOICES_FILE), "w") as f:
        json.dump([{"tex": "/t/b.tex", "pdf": "/b.pdf", "listed": True,
                    "main": True}], f)        # another process: A forgotten,
    F.remember("/t/c.tex", "/c.pdf", True, True)   # B picked
    check("FS2 a write re-reads and applies its one change: the other "
          "process's Forget and pick survive",
          [r["tex"] for r in store()] == ["/t/b.tex", "/t/c.tex"]
          and [r["tex"] for r in F._CHOICES["records"]] == ["/t/b.tex",
                                                             "/t/c.tex"],
          repr(store()))
    reset()
    for t in ("a", "b", "c"):
        F.remember("/t/%s.tex" % t, "/%s.pdf" % t, True, True)
    F.touch("/t/a.tex")
    F.touch("/t/b.tex")
    untouched = [r["tex"] for r in store()]
    kept = [r for r in store() if r["tex"] != "/t/a.tex"]
    with open(V._cache_file(F.CHOICES_FILE), "w") as f:
        json.dump(kept, f)              # another process forgot a.tex
    V.save_places()
    check("FS3 a touch waits for the batch; it moves only keys still on "
          "disk", untouched == ["/t/a.tex", "/t/b.tex", "/t/c.tex"]
          and [r["tex"] for r in store()] == ["/t/c.tex", "/t/b.tex"],
          repr(store()))
    reset()
    real = V._cache_write

    def refuse(*a, **k):
        raise OSError("disk full")
    V._cache_write = refuse
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            F.remember("/t/x.tex", "/x.pdf", True, True)
    finally:
        V._cache_write = real
    printed = [l for l in out.getvalue().splitlines() if l.strip()]
    check("FS4 a failed write: one console line, memory keeps the record",
          len(printed) == 1 and "could not save" in printed[0]
          and F.record_of("/t/x.tex") is not None, repr(printed))


guarded("FS1-FS4", fs)


# ============================================================ FG: reload


def fg1():
    folder, ch1 = thesis("fg1")
    view = TexView(ch1)
    facts = F.capture(view)
    before = threads()
    F.start(facts, full=True)
    for t in threads() - before:
        t.join(5)
    F.shutdown()                    # the plugin reload, the look posted
    sublime.drain()
    check("FG1 a plugin reload drops a posted look",
          F.last_look(facts.key) is None)


guarded("FG1", fg1)

# ============================================ the review's rows (fix round)
#
# ~/.claude-scratch/pdfpane/findpdf/review.md: F-1 to F-4 (R-PARENT,
# R-JOBNAME, R-SOURCE, R-FAR), and F-7's rows for the reverts that stayed
# green (the E2(a) other location, section 8's stat sets).


def r_parent():
    """F-1: a main file not built yet never names another document's PDF
    in a parent folder: proj/main.pdf is proj/main.tex's, not v2's."""
    proj = path("r parent")
    os.makedirs(os.path.join(proj, ".git"), exist_ok=True)
    write(os.path.join(proj, "main.tex"), DOC)
    sidecar(os.path.join(proj, "main.pdf"), [dot(proj, "main.tex")])
    v2 = write(os.path.join(proj, "v2", "main.tex"), DOC)
    view = TexView(v2, DOC)
    settle(view)
    got = opening(view)
    key(view)
    check("R-PARENT a not-built main file: 'not built yet', never the "
          "parent's main.pdf", got == (
              False, "Show this line in main.pdf -- not built yet", True)
          and not JUMPS and MESSAGES[-1:] == [
              "PdfPane: main.pdf is not built yet -- build main.tex"],
          repr((got, JUMPS, MESSAGES)))
    sidecar(os.path.join(proj, "v2", "build", "main.pdf"),
            [dot(os.path.join(proj, "v2"), "main.tex")])
    settle(view)
    check("R-PARENT ... its own output folder's main.pdf still counts",
          opening(view)[1] == "Show this line in build/main.pdf")


guarded("R-PARENT", r_parent)


def r_jobname():
    """F-2: a main file built under other names (-jobname), both listing
    it, no main.pdf: the list, never 'not built yet'."""
    folder = path("r jobname")
    os.makedirs(os.path.join(folder, ".git"), exist_ok=True)
    tex = write(os.path.join(folder, "main.tex"), DOC)
    for name in ("thesis-draft.pdf", "thesis-final.pdf"):
        sidecar(os.path.join(folder, name), [dot(folder, "main.tex")])
    view = TexView(tex, DOC)
    settle(view)
    got = opening(view)
    key(view)
    check("R-JOBNAME two builds list main.tex: 'a PDF…', the key's list",
          got == (True, "Show this line in a PDF\u2026", True)
          and WIN.panels and not any("not built yet" in m
                                     for m in MESSAGES),
          repr((got, MESSAGES)))
    reset()
    folder = path("r jobname unknown")
    os.makedirs(os.path.join(folder, ".git"), exist_ok=True)
    tex = write(os.path.join(folder, "main.tex"), DOC)
    sidecar(os.path.join(folder, "draft.pdf"), [dot(folder, "main.tex")],
            truncated=True)
    view = TexView(tex, DOC)
    settle(view)
    check("R-JOBNAME an unknown build: 'a PDF…', never 'not built yet'",
          opening(view) == (True, "Show this line in a PDF\u2026", True))


guarded("R-JOBNAME", r_jobname)


def r_source():
    """F-3: `% !TEX output_directory` alone, the PDF found beside the
    .tex: the palette names the output_directory line, never a root
    line the file has not got."""
    folder = path("r source")
    os.makedirs(os.path.join(folder, ".git"), exist_ok=True)
    ch = write(os.path.join(folder, "ch.tex"), "x")
    sidecar(os.path.join(folder, "ch.pdf"), [dot(folder, "ch.tex")])
    palette(TexView(ch, "% !TEX output_directory = build\n"))
    check("R-SOURCE output_directory alone: its own line",
          MESSAGES[-1:] == ["PdfPane: the %!TEX output_directory line of "
                            "ch.tex decides its PDF -- change it there"],
          repr(MESSAGES))


guarded("R-SOURCE", r_source)


def r_far():
    """F-4: a record in another location (a Browse pick) is named and
    checked at the press, never stat'ed at the opening."""
    folder, ch1 = thesis("r far rec", builds=())
    far = path("r far share", "book.pdf")
    sidecar(far, [dot(folder, "main.tex"), dot(folder, "chapters/ch1.tex")])
    real_place = F.place
    F.place = lambda p: ("far", None) if "far share" in p else ("", None)
    try:
        view = TexView(ch1)
        F.remember(F.respelled(ch1), far, True, True)
        settle(view)
        with counted() as seen:
            got = opening(view)
        far_stats = [p for p in seen["stat"] if "far share" in str(p)]
        check("R-FAR a record in another location: named, enabled, no stat "
              "of it at the opening", got == (
                  True, "Show this line in %s" % name_of(far, ch1), True)
              and not far_stats, repr((got, far_stats)))
        click(view)
        check("R-FAR ... checked at the press, then the jump",
              JUMPS and JUMPS[-1][1] == far, repr((JUMPS, MESSAGES)))
        check("R-FAR ... and the pick recorded as used (its touch)",
              F.respelled(ch1) in F._CHOICES["touched"],
              repr(F._CHOICES["touched"]))
    finally:
        F.place = real_place


guarded("R-FAR", r_far)


def r_far_main():
    """F-4's second half (the re-check's Q6): a local record whose main
    file is in another location: the opening never stats that main."""
    folder, ch1 = thesis("r far main", builds=())
    chosen = os.path.join(folder, "build", "main.pdf")
    far_main = path("r far share", "book", "main.tex")
    sidecar(chosen, [far_main, dot(folder, "chapters/ch1.tex")])
    real_place = F.place
    F.place = lambda p: ("far", None) if "far share" in p else ("", None)
    try:
        view = TexView(ch1)
        F.remember(F.respelled(ch1), chosen, True, False)
        settle(view)
        with counted() as seen:
            got = opening(view)
        far_stats = [p for p in seen["stat"] if "far share" in str(p)]
        check("R-FARMAIN a record's main in another location: not stat'ed "
              "at the opening", got == (
                  True, "Show this line in ../build/main.pdf", True)
              and F.last_look(F.respelled(ch1)).record_check.main
              == far_main and not far_stats, repr((got, far_stats)))
    finally:
        F.place = real_place


guarded("R-FARMAIN", r_far_main)


def r_e2far():
    """F-7 (RV2, RV3): E2(a)'s first candidate in another location (the
    root's folder on a share): named, enabled, never stat'ed."""
    folder = path("r e2far")
    os.makedirs(os.path.join(folder, ".git"), exist_ok=True)
    ch = write(os.path.join(folder, "ch.tex"), "x")
    far_root = path("r far share", "thesis", "main.tex")
    far_pdf = os.path.splitext(far_root)[0] + ".pdf"
    real_place = F.place
    F.place = lambda p: ("far", None) if "far share" in p else ("", None)
    try:
        view = TexView(ch, "% !TEX root = " + far_root + "\n")
        with counted() as seen:
            got = opening(view)
        far_stats = [p for p in seen["stat"] if "far share" in str(p)]
        check("R-E2FAR E2(a)'s candidate in another location: named, "
              "enabled, no stat of it", got == (
                  True, "Show this line in %s" % name_of(far_pdf, ch), True)
              and not far_stats, repr((got, far_stats)))
    finally:
        F.place = real_place


guarded("R-E2FAR", r_e2far)


def r_stats():
    """F-7 (RV18) and section 8: the exact stat sets of E2(a), E2(b)'s
    single root build (no main stat: the root is E2(r)'s) and a record."""
    folder = path("r stats")
    os.makedirs(os.path.join(folder, ".git"), exist_ok=True)
    main = write(os.path.join(folder, "main.tex"), DOC)
    ch = write(os.path.join(folder, "parts", "ch.tex"), "x")
    build = os.path.join(folder, "build", "main.pdf")
    sidecar(build, [dot(folder, "main.tex"), dot(folder, "parts/ch.tex")])
    view = TexView(ch, "% !TEX root = ../main.tex\n")
    settle(view)
    with counted() as seen:
        got = opening(view)
    b = os.path.splitext(build)[0]
    want = sorted([main, os.path.join(folder, "main.pdf"),
                   os.path.join(folder, "parts", "ch.pdf"), build,
                   b + ".synctex.gz", b + ".synctex", b + ".synctex.gz"])
    check("R-STATS E2(b) one root build: the root, the candidates, the "
          "target, its sidecars, one mtime -- no main stat",
          got[1] == "Show this line in ../build/main.pdf"
          and sorted(seen["stat"]) == want, repr(sorted(seen["stat"])))
    root_pdf = os.path.join(folder, "main.pdf")
    sidecar(root_pdf, [dot(folder, "main.tex")])
    r = os.path.splitext(root_pdf)[0]
    with counted() as seen:
        got = opening(view)
    check("R-STATS E2(a): the root, the first existing candidate, its "
          "sidecars, one mtime", got[1] == "Show this line in ../main.pdf"
          and sorted(seen["stat"]) == sorted([
              main, root_pdf, r + ".synctex.gz", r + ".synctex",
              r + ".synctex.gz"]), repr(sorted(seen["stat"])))
    reset()
    folder, ch1 = thesis("r stats rec", builds=("build/main.pdf",
                                                 "out/main.pdf"))
    chosen = os.path.join(folder, "out", "main.pdf")
    F.remember(F.respelled(ch1), chosen, True, True)
    view = TexView(ch1)
    settle(view)
    with counted() as seen:
        got = opening(view)
    c = os.path.splitext(chosen)[0]
    check("R-STATS a record: the sibling, the target, its main, its "
          "sidecars, one mtime", got[1] == "Show this line in ../out/"
          "main.pdf" and sorted(seen["stat"]) == sorted([
              os.path.join(folder, "chapters", "ch1.pdf"), chosen,
              os.path.join(folder, "main.tex"), c + ".synctex.gz",
              c + ".synctex", c + ".synctex.gz"]),
          repr(sorted(seen["stat"])))


guarded("R-STATS", r_stats)


# ============================================================ FP-esc

def fp_esc():
    """FP-esc (xplat-fix part 2 §Q): a quick panel's details are minihtml
    (VERIFY G6 v35), so every PDF row's details are escaped exactly once,
    by _item, and every trigger is plain text, never escaped. A project
    folder `x<y&z>` holds main.tex and its main.pdf; the record,
    out/a<b&c.pdf (a sidecar of its own listing main.tex), is chosen and
    then moved away (stale_list's way), so its line says it is gone. A
    second arm: list_rows' `first` row for a PDF no row lists, and an
    orphan's annotation naming its gone main `g&<o>ne.tex`. Reverts:
    _item escaping only with a flag again; list_rows' row escaping too (a
    double escape); the trigger escaped as well; the `first` fallback
    escaping its path itself (a double escape); the annotation escaped."""
    folder = path("x<y&z>")
    tex = write(os.path.join(folder, "main.tex"), DOC)
    main_pdf = os.path.join(folder, "main.pdf")
    sidecar(main_pdf, [dot(folder, "main.tex")])
    chosen = os.path.join(folder, "out", "a<b&c.pdf")
    sidecar(chosen, [dot(folder, "main.tex")])
    view = TexView(tex)
    F.remember(F.respelled(tex), chosen, True, True)
    settle(view)
    os.rename(chosen, chosen + ".moved")
    settle(view)
    seen = []
    real_choose = P.choose

    def spy(view_, facts_, res_, *args, **kwargs):
        seen.append((facts_, res_))
        return real_choose(view_, facts_, res_, *args, **kwargs)
    P.choose = spy
    try:
        key(view)
    finally:
        P.choose = real_choose
    check("FP-esc the list opened on the stale record", len(seen) == 1
          and seen[-1][1].tier == "record", repr(seen))
    facts, res = seen[-1]
    rows = P.list_rows(facts, F.last_look(facts.key), res, palette=True)
    pdfs = [(item, action[1]) for item, action, _pick in rows
            if action[0] == "pdf"]
    check("FP-esc both PDFs are rows", sorted(pdf for _i, pdf in pdfs)
          == sorted([main_pdf, chosen]), repr(rows))
    for item, pdf in pdfs:
        check("FP-esc %s: its path escaped once in details[0]"
              % os.path.basename(pdf), isinstance(item, Item)
              and item.details[0] == html.escape(pdf, quote=False)
              and "x&lt;y&amp;z&gt;" in item.details[0],
              repr(getattr(item, "details", item)))
        check("FP-esc %s: the trigger is menu_name's, unescaped"
              % os.path.basename(pdf), isinstance(item, Item)
              and item.trigger == S.menu_name(pdf, tex), repr(item))
    triggers = {pdf: item.trigger for item, pdf in pdfs}
    check("FP-esc the triggers read main.pdf and out/a<b&c.pdf raw",
          triggers.get(main_pdf) == "main.pdf"
          and triggers.get(chosen) == "out/a<b&c.pdf", repr(triggers))
    record = [item for item, pdf in pdfs if pdf == chosen]
    check("FP-esc the record's row: its path and its reason, escaped once",
          record and record[0].details == [
              html.escape(chosen, quote=False),
              "chosen before -- out/a&lt;b&amp;c.pdf is gone"],
          repr(record and record[0].details))
    forget = [item for item, action, _pick in rows if action == ("forget",)]
    check("FP-esc the Forget row's trigger names out/a<b&c.pdf raw",
          len(forget) == 1 and "(out/a<b&c.pdf)" in forget[0].trigger
          and "&lt;" not in forget[0].trigger and "&amp;" not in
          forget[0].trigger, repr(forget))
    # The `first` row of a PDF no row lists, and an annotation holding
    # & < >: an orphan whose main file, gone, is named so (the review of
    # xplat-rest, finding 3; the coordinator's call).
    reset()
    folder = path("first<&>")
    tex = write(os.path.join(folder, "main.tex"), DOC)
    orphan = os.path.join(folder, "out", "old.pdf")
    sidecar(orphan, [dot(folder, "g&<o>ne.tex"), dot(folder, "main.tex")])
    view = TexView(tex)
    facts = F.capture(view, anchor=F.anchor_of(
        view, view.settings().get("pdf_pane_pdf")))
    look = settle(view)
    absent = os.path.join(folder, "nowhere", "p&<q>.pdf")
    rows = P.list_rows(facts, look, None, first=absent)
    item, action, pickable = rows[0]
    check("FP-esc first: an absent PDF's row, first, pickable",
          action == ("pdf", absent) and pickable
          and ("pdf", absent) not in [a for _i, a, _p in rows[1:]],
          repr(rows))
    check("FP-esc first: its path escaped once in its details",
          isinstance(item, Item) and item.details
          == [html.escape(absent, quote=False)], repr(item))
    check("FP-esc first: its trigger menu_name's, raw",
          isinstance(item, Item) and item.trigger
          == S.menu_name(absent, tex) and "&<q>" in item.trigger, repr(item))
    gone = [i for i, a, _p in rows if a == ("pdf", orphan)]
    check("FP-esc an annotation holding & < > stays raw",
          len(gone) == 1 and gone[0].annotation
          == "built from g&<o>ne.tex, which is gone", repr(gone))


guarded("FP-esc", fp_esc)


# ============================================================ FP-sp

def fp_sp():
    """FP-sp (VERIFY FQ-sp, the dev rig v38; his decision 2026-12-14, "Fix:
    non-breaking spaces (Recommended)"): a detail line's run of spaces is
    U+00A0 characters, one per space, after the escape (the form v38
    measured, not the &nbsp; entity). The coordinator's call: a tab is one
    U+00A0, and a single space between other characters stays a plain
    space. Reverts: no U+00A0 step (the runs and the tab come back raw);
    tabs left raw; a single space made U+00A0 too; the &nbsp; entity
    written in place of the character."""
    item = P._item("t", ["a  b", "a     b", "a\tb", "a b", "x<  &y"], None)
    check("FP-sp two spaces, five spaces, a tab, one space, a run beside "
          "& and <", isinstance(item, Item) and item.details == [
              "a\xa0\xa0b", "a\xa0\xa0\xa0\xa0\xa0b",
              "a\xa0b", "a b", "x&lt;\xa0\xa0&amp;y"],
          repr(getattr(item, "details", item)))
    plain = P._item("a  b\tc", [], "d  e\tf")
    check("FP-sp the trigger and the annotation stay as given",
          isinstance(plain, Item) and plain.trigger == "a  b\tc"
          and plain.annotation == "d  e\tf", repr(plain))


guarded("FP-sp", fp_sp)


shutil.rmtree(ROOT, ignore_errors=True)
print()
if FAIL:
    print("FAILED: %r" % FAIL)
    sys.exit(1)
print("all passed")

"""The tool map's step 6 (design rev 10.1, ~/.claude-scratch/pdfpane/
tool-map/design.md, with rev 9's R-REOPEN, R-FOUND and pick box, and rev
6's palette): PdfPane: Choose the tools…, R-FOUND's clause, R-REOPEN (the
gate run three times, the carry, the other views closed, the restore),
the pick box (R-PICK), the note panel across a reopen (§1.3). Rows R1-R3,
R5-R7, R11, R14-R21, R25's reopen arms, T60 and T43'' (the palette); the
save rows of R-TOOLGONE (R22-R25) are savenet_probe's.

The world is tab_probe's and reopen_probe's fake Sublime (windows,
groups, select_sheets as Q-SG measured, Split View, closing) with a PDF
tab whose buffer carries scratch and dirty as Sublime's does (scratch
hides the modified state; set back, it shows again), whose `close(cb)`
asks "Save changes?" for a dirty buffer -- one view of several included,
as NO-TWIN measured 3x on 4213 -- and calls cb(False) on his Cancel (the
harsh answer) or cb(True) once closed; a closed view stays valid and,
where a row says so, listed (RP4's harsh case). Locations as
notice_probe's: a file named "deb-..." lies inside WSL's Debian, "ubu-..."
inside Ubuntu-24.04, anything else on Windows' own side; a lookup is
viewer.resolve, answered per location on a worker with a fake backend.
The load is the real Viewer.start over a fake backend's geometry, so the
real _loaded restores the carried marks, page and zoom. Dialogs are
stubs: ok_cancel_dialog answers as a row says and records its text and
OK label; open_dialog is never real (agents never drive it).

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 reopen_tool_probe.py [ROW ...]
"""
import contextlib
import os
import shutil
import sys
import tempfile
import threading
import time
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import matches_probe as MP
import tab_probe as TP
import reopen_probe as RP
from matches_probe import check, unwrap
import PdfPane.core.viewer as V
import PdfPane.core.pdfpane as P
import PdfPane.core.findui as F
import PdfPane.core.matches as M
import PdfPane.core.renderer as R
from PdfPane.core import declined, listing

listener = MP.listener
ROWS = []
HERE = tempfile.mkdtemp(prefix="reopen tool ",
                        dir=os.environ.get("TMPDIR"))
#: The palette command the texts name (a literal: the probe runs, and fails
#: row by row, where the step's code is not there).
REOPEN = "PdfPane: Reopen with the tool now set"


def row(name):
    def register(function):
        ROWS.append((name, function))
        return function
    return register


@contextlib.contextmanager
def windows():
    real = sys.platform
    sys.platform = "win32"
    try:
        yield
    finally:
        sys.platform = real


def wait(until, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        sublime.drain()
        if until():
            return True
        time.sleep(0.003)
    sublime.drain()
    return until()


# ----------------------------------------------------------------- locations

def fake_location(path):
    name = os.path.basename(path or "")
    if name.startswith("deb-"):
        return "debian", "Debian"
    if name.startswith("ubu-"):
        return "ubuntu-24.04", "Ubuntu-24.04"
    return R.NATIVE, ""


R.location = fake_location


class Mutool(MP.GeometryBackend):
    """A mutool backend: the Windows one, or a WSL distribution's."""

    def __init__(self, argv, mode, version="mutool 1.28.5", setting=None,
                 n=40):
        MP.GeometryBackend.__init__(self, n=n)
        self.mode = mode
        self.tools = {"mutool": R.ToolSpec("mutool", argv, mode, version,
                                           setting=setting)}


WIN = Mutool(["C:\\mupdf-1.28.5-windows\\mutool.exe"], "native",
             setting="mutool_path")
DEB = Mutool(R.wsl_argv("Debian", "/usr/bin/mutool"), "wsl",
             "mutool 1.23.10")
#: Debian's mutool as a pick sets it.
DEB_SET = Mutool(R.wsl_argv("Debian", "/usr/local/bin/mutool"), "wsl",
                 "mutool 1.24.0", setting="wsl_mutool_paths' Debian entry")


class Lookups:
    """viewer.resolve, faked: each location's answer, on its worker; a
    location in `held` waits for release()."""

    def __init__(self):
        self.answers = {}
        self.runs = []
        self.held = {}

    def __call__(self, plan):
        distro = plan.get("distro")
        self.runs.append(distro)
        gate = self.held.get(distro)
        if gate is not None:
            gate.wait(10)
        backend = self.answers.get(distro)
        return R.Resolution(backend, None if backend else "no mutool", [],
                            [])

    def hold(self, distro):
        self.held[distro] = threading.Event()

    def release(self, distro):
        gate = self.held.pop(distro, None)
        if gate is not None:
            gate.set()


LOOKUPS = Lookups()
V.resolve = LOOKUPS


# ------------------------------------------------------------- the PDF tab

class PdfView(RP.OpenedPdf):
    """A PdfPane tab new_file made (see the docstring)."""

    transient = False
    semi = False

    def clone(self):
        clone = PdfView(self.store)
        clone.extent = self.extent
        return clone

    # Scratch and the modified state are the buffer's (Sublime).
    def set_scratch(self, flag):
        self.store.scratch = bool(flag)

    def is_scratch(self):
        return getattr(self.store, "scratch", False)

    def is_dirty(self):
        return not self.is_scratch() and getattr(self.store, "edited", False)

    def _edit(self, a, b, text, undoable=True):
        RP.OpenedPdf._edit(self, a, b, text, undoable)
        self.store.edited = True

    def sheet(self):
        view = self
        return types.SimpleNamespace(
            id=lambda: view._id, view=lambda: view,
            is_transient=lambda: view.transient,
            is_semi_transient=lambda: view.semi)

    def close(self, on_close=None):
        window = self._window
        if window is None or not self.valid:
            if on_close is not None:
                on_close(False)
            return False
        return window.close_with(self, on_close)


#: Sublime's "Save Changes?" asks: (view id, buffer id) each.
ASKED = []


class Win(RP.ReopenWindow):
    """reopen_probe's window, PDF tabs on; a close of a view of a dirty
    buffer asks (`answer`: "cancel", the harsh one, or "close");
    set_view_index; bring_to_front records and puts it first."""

    pdf_mode = True
    answer = "cancel"
    keep_listed = False             # a closed view stays in the editor's

    def __init__(self):
        RP.ReopenWindow.__init__(self)
        self.indexed = []

    def new_file(self, flags=0, syntax=""):
        self.new_files.append(flags)
        view = PdfView()
        focused = self.focused
        group = 0
        if focused is not None and not isinstance(focused, MP.FakePanel):
            group = max(0, self.get_view_index(focused)[0])
        self.add(view, group, select=False)
        if flags & sublime.ADD_TO_SELECTION:
            self.selected[group].add(view.id())
        else:
            self.selected[group] = {view.id()}
        self._focus_to(view)
        return sublime.fresh(view)

    def close_with(self, view, on_close):
        target = unwrap(view)
        if target.is_dirty():
            ASKED.append((target.id(), target.buffer_id()))
            if self.answer == "cancel":
                if on_close is not None:
                    on_close(False)
                return False
        TP.TabWindow.close_view(self, target)
        if not self.keep_listed and target in sublime._made:
            sublime._made.remove(target)
        if target in target.store._views and not self.keep_listed:
            pass                        # still valid (R17), buffer's views
        if on_close is not None:
            on_close(True)
        return True

    def close_view(self, view):
        return self.close_with(view, None)

    def set_view_index(self, view, group, index):
        target = unwrap(view)
        self.indexed.append((target.id(), group, index))
        self.remove(target)
        views = self.groups.setdefault(group, [])
        views.insert(min(index, len(views)), target)
        self.selected.setdefault(group, set())
        target._window = self

    def bring_to_front(self):
        FRONTS.append(self.id())
        if self in sublime._windows:
            sublime._windows.remove(self)
        sublime._windows.insert(0, self)


FRONTS = []


# ----------------------------------------------------------------- the world

#: ok_cancel_dialog's answers, in order (default True), and what it was
#: shown: (text, ok label, inside our modal about this buffer).
ANSWERS = []
DIALOGS = []


def ok_cancel_dialog(text, ok_title="", title=""):
    inside = declined.in_our_modal(sys._getframe(1))
    DIALOGS.append((text, ok_title, inside[1] if inside else None))
    if ANSWERS:
        answer = ANSWERS.pop(0)
        return answer() if callable(answer) else answer
    return True


sublime.ok_cancel_dialog = ok_cancel_dialog
STATUS = []
_status = sublime.status_message


def status_message(text):
    STATUS.append(text)
    return _status(text)


sublime.status_message = status_message


def pdf_file(name):
    path = os.path.join(HERE, name)
    if not os.path.exists(path):
        with open(path, "wb") as f:
            f.write(b"%PDF-1.4 a fake the backend reads nothing of\n%%EOF\n")
    return path


def fresh_world(native=WIN, debian=WIN, ubuntu=None):
    """No Viewer, no window; this system's side and Debian answered (the
    Windows mutool for both: a1), nothing asked or said."""
    for v in list(V.VIEWERS.values()):
        try:
            v.close()
        except Exception:
            pass
    V.VIEWERS.clear()
    V._tried.clear()
    V._carried.clear()
    V.CLOSED.clear()
    sublime._windows[:] = []
    sublime._made[:] = []
    sublime._pending[:] = []
    del sublime._delayed[:]
    V._LOCATIONS.clear()
    LOOKUPS.answers = {None: native, "Debian": debian,
                       "Ubuntu-24.04": ubuntu}
    LOOKUPS.runs[:] = []
    V._backend, V._backend_error = native, None if native else "none"
    V._discovery_started, V._discovery_key = True, \
        V._plan(V._NATIVE)[1] if hasattr(V, "_plan") else None
    for key, name, backend in (("debian", "Debian", debian),
                               ("ubuntu-24.04", "Ubuntu-24.04", ubuntu)):
        if backend is not None:
            state = V.location_named(key, name)
            state.backend, state.error = backend, None
            state.started = True
            state.run_key = V._plan(state)[1]
    for name in ("_PICKS", "_DEFERRED"):
        for module in (V, P):
            if hasattr(module, name):
                getattr(module, name).clear()
    V.settings().erase("mutool_path")
    V.settings().erase("wsl_mutool_paths")
    ASKED[:] = []
    DIALOGS[:] = []
    ANSWERS[:] = []
    FRONTS[:] = []
    STATUS[:] = []


def window():
    win = Win()
    sublime._windows.remove(win)
    sublime._windows.append(win)
    return win


def open_tab(win, name, group=0, mark=False, page=None):
    """A PdfPane tab of `name`, opened as an open opens one (the real
    _open_pdf, the real load), in `group`: (view, viewer)."""
    path = pdf_file(name)
    win.focused = None
    for view in win.groups.get(group, []):
        win.focused = view
    if win.focused is None and win.groups.get(group) is None:
        win.groups[group] = []
        win.selected[group] = set()
    with windows():
        V._open_pdf(win, path, False, None)
        found = [v for v in win.views()
                 if v.settings().get("pdf_pane_path") == path]
        view = unwrap(found[-1])
        viewer = V.for_view(view)
        if not wait(lambda: viewer.layout is not None):
            raise RuntimeError("no load: " + name)
        sublime.drain()
        if page:
            viewer.tab_place.goto(page, remember=False)
        if mark:
            add_mark(viewer)
    return view, viewer


def add_mark(viewer, page=0):
    viewer.add_pending(R.PageAnnotation(
        page, "Highlight", [(72.0, 72.0, 200.0, 90.0)], "",
        V.HIGHLIGHT_COLOUR))
    sublime.drain()


def k0(view):
    """K0: unwritten marks read dirty."""
    return not V.unwritten(view) or view.is_dirty()


def tab_of(path, win=None):
    """(view, Viewer) of the live keyed tab of `path`, or Nones."""
    for each in ([win] if win else sublime._windows):
        for view in each.views():
            if view.settings().get("pdf_pane_path") == path:
                target = unwrap(view)
                return target, V.for_view(target)
    return None, None


def run_reopen(win, view=None):
    """PdfPane: Reopen with the tool now set, from `win`'s front view (or
    `view` focused first); the loads it starts landed."""
    if view is not None:
        win.focus_view(view)
    with windows():
        P.PdfPaneReopenWithToolCommand(win).run()
        sublime.drain()
        wait(lambda: all(v.layout is not None
                         for v in list(V.VIEWERS.values())
                         if not V.sleeping(v)))
        sublime.drain()


def set_debian(backend):
    """Debian's location answers `backend` now, as a re-run publishes."""
    state = V.location_named("debian", "Debian")
    V._publish_for(state, backend, None if backend else "no mutool",
                   resolution=R.Resolution(backend, None, [], []))
    sublime.drain()


def bar(viewer):
    return viewer.backend_note()


# ====================================================================== rows

@row("R1")
def _():
    """R-REOPEN, one view: a Debian tab on the Windows mutool with a
    pending mark, zoom 1.5, the Save As pointers, its build, a save reason
    and a password, at a mid-page place, after Debian's mutool is set: the
    new tab is made inside close()'s callback with the closed tab still
    listed and valid (K7), keyed, carrying the mark and dirty right after
    the open (K1) and through its load; it has Debian's mutool, the zoom,
    the pointers, the build, the reason, the password, the tab's group and
    index, and lands where the old one stood (the anchor computed, not
    copied). Reverts: keep written after prepare_view; a hand-picked carry;
    find_view in the keep path."""
    fresh_world()
    win = window()
    try:
        other, _ov = open_tab(win, "plain.pdf")
        view, viewer = open_tab(win, "deb-r1.pdf", mark=True, page=12)
        mid_page(viewer)
        path = viewer.path
        viewer.set_zoom(1.5)
        sublime.drain()
        s = view.settings()
        s.set("pdf_pane_saveas_kept", ["probe", "kept copy"])
        V.set_save_status(view, "noroom", "deb-r1.pdf")
        viewer.password = "secret"
        place = viewer.tab_place.resume_point()
        group, index = win.get_view_index(view)
        built = s.get("pdf_pane_built")
        set_debian(DEB_SET)
        win.keep_listed = True          # RP4's harsh case
        seen = {}
        real_open = V._open_kept

        def watched(window_, path_, *a, **k):
            seen["listed"] = any(v.id() == view.id()
                                 for v in sublime._EDITOR.views())
            seen["valid"] = view.is_valid()
            made = real_open(window_, path_, *a, **k)
            if made is not None:
                seen["k1"] = (V.unwritten(made), made.is_dirty(),
                              made.is_scratch(),
                              V.for_view(made).layout is None)
            return made
        V._open_kept = watched
        try:
            run_reopen(win, view)
        finally:
            V._open_kept = real_open
            win.keep_listed = False
        new, nv = tab_of(path, win)
        check("R1 a new tab, made inside the callback with the closed tab "
              "still listed and valid (K7)",
              new is not None and new.id() != view.id()
              and seen.get("listed") and seen.get("valid"), repr(seen))
        check("R1 K0 right after the open, before its load (K1)",
              seen.get("k1") == (1, True, False, True), repr(seen))
        check("R1 the new tab has Debian's mutool, the mark, K0 after its load",
              nv is not None and nv.backend is DEB_SET
              and len(nv.pending) == 1 and k0(new) and new.is_dirty(),
              repr((nv and nv.backend.tools, nv and len(nv.pending))))
        ns = new.settings()
        check("R1 zoom, the Save As pointers, the build and the save reason "
              "carried; the password passed",
              nv.zoom == 1.5
              and ns.get("pdf_pane_saveas_kept") == ["probe", "kept copy"]
              and ns.get("pdf_pane_built") == built
              and V.save_reason(new)[0] == "noroom"
              and nv.held_password() == "secret",
              repr((nv.zoom, ns.get("pdf_pane_saveas_kept"),
                    ns.get("pdf_pane_built"), V.save_reason(new),
                    nv.held_password())))
        check("R1 at the tab's group and index, where it stood (the anchor "
              "computed: mid-page lands mid-page)",
              win.get_view_index(new) == (group, index)
              and nv.tab_place.resume_point() == place,
              repr((win.get_view_index(new), (group, index),
                    nv.tab_place.resume_point(), place)))
        check("R1 no 'Save changes?' (the tab was made scratch first)",
              ASKED == [], repr(ASKED))
    finally:
        fresh_world()



def mid_page(viewer, page=12):
    """`viewer`'s tab 300 px into page `page`: a place no page top is."""
    viewer.tab_place.set_viewport_y(viewer.layout.page_top(page - 1) + 300.0)
    sublime.drain()
    return viewer.tab_place.resume_point()


def lines(view=None):
    """The lines posted, and `view`'s own statuses (a state's reply goes
    on the tab, disk_allows' _set_sync_status)."""
    said = [line for line in STATUS if line]
    if view is not None:
        said += [line for line in unwrap(view)._st.values() if line]
    return said


@row("R2")
def _():
    """The gate's refusals, each with its line and nothing closed: the
    published answer "no tool" (K4: no R-FOUND clause, not counted); a
    keyed twin; reads paused (a state's own line); a side-bar preview; the
    same tool. Revert: the gate passing everything."""
    def unchanged(view, viewer, win):
        return (V.for_view(view) is viewer and view.valid
                and view.window() is win and not ASKED)
    fresh_world()
    win = window()
    try:
        view, viewer = open_tab(win, "deb-r2.pdf", mark=True)
        set_debian(None)
        STATUS[:] = []
        run_reopen(win, view)
        check("R2 no tool published now: refused, its line, nothing closed "
              "(K4)", unchanged(view, viewer, win) and lines()[-1:] == [
                  "PdfPane: no PDF tool is found for deb-r2.pdf now -- it "
                  "stays on the Windows mutool (1.28.5)"], repr(lines()))
        with windows():
            clause = bar(viewer)
            counted = P.counted_for_pick({"gens": {"debian": 0},
                                          "said": "x"})
        check("R2 ... and no R-FOUND clause, not counted",
              not any("now --" in part for part in clause)
              and counted == ([], []), repr((clause, counted)))
        set_debian(DEB_SET)
        for arm, setup, want in (
                ("a keyed twin", "twin",
                 "PdfPane: deb-r2.pdf has two PdfPane tabs -- close one "
                 "first"),
                ("paused reads", "paused",
                 declined.paused_line(viewer.path)),
                ("a side-bar preview", "preview",
                 "PdfPane: open deb-r2.pdf as a tab first")):
            twin = None
            if setup == "twin":
                twin = view.clone()
                win.add(twin, 0, select=False)
                twin.settings().set("pdf_pane_path", viewer.path)
            elif setup == "paused":
                viewer.paused = True
            else:
                view.semi = True
            STATUS[:] = []
            run_reopen(win, view)
            check("R2 %s: refused, its line, nothing closed" % arm,
                  unchanged(view, viewer, win) and want in lines(view),
                  repr(lines(view)))
            if twin is not None:
                win.remove(twin)
                twin.valid = False
                twin.store._views.remove(twin)
            viewer.paused = False
            view.semi = False
        set_debian(WIN)
        STATUS[:] = []
        run_reopen(win, view)
        check("R2 the same tool: its line, nothing closed",
              unchanged(view, viewer, win) and lines()[-1:] == [
                  "PdfPane: deb-r2.pdf already uses the Windows mutool "
                  "(1.28.5)"], repr(lines()))
    finally:
        fresh_world()


@row("R3")
def _():
    """K2, K3 (rev 10.1 N1's K3 fix): the file rewritten with no tick
    since -- gate (1) stats it and asks master's declined question; his
    Cancel leaves the tab unreopened in `changed`; deleted with no tick --
    refused "is no longer on disk", the tab kept with its mark (fresh_state
    passes complete False for a gone file). Revert: disk_allows without
    fresh_state."""
    fresh_world()
    win = window()
    try:
        view, viewer = open_tab(win, "deb-r3.pdf", mark=True)
        set_debian(DEB_SET)
        path = viewer.path
        st = os.stat(path)
        with open(path, "ab") as f:
            f.write(b"% rebuilt\n%%EOF\n")
        os.utime(path, ns=(st.st_mtime_ns + 5 * 10 ** 9,) * 2)
        ANSWERS[:] = [False]            # his Cancel
        run_reopen(win, view)
        check("R3 a rewrite with no tick: the declined question, Cancel -> "
              "unreopened, `changed`",
              len(DIALOGS) == 1 and DIALOGS[0][1] == "Reload"
              and "changed on disk" in DIALOGS[0][0]
              and V.for_view(view) is viewer
              and viewer.disk[0] == declined.CHANGED,
              repr((DIALOGS, viewer.disk[0])))
    finally:
        fresh_world()
    win = window()
    try:
        view, viewer = open_tab(win, "deb-r3b.pdf", mark=True)
        set_debian(DEB_SET)
        os.remove(viewer.path)
        STATUS[:] = []
        run_reopen(win, view)
        check("R3 K3: deleted with no tick -> refused 'no longer on disk', "
              "the tab kept with its mark, nothing closed",
              V.for_view(view) is viewer and view.valid
              and viewer.disk[0] == declined.GONE
              and "PdfPane: deb-r3b.pdf is no longer on disk" in lines(view)
              and len(viewer.pending) == 1 and not DIALOGS,
              repr((viewer.disk[0], lines(view), DIALOGS)))
    finally:
        pdf_file("deb-r3b.pdf")
        fresh_world()


@row("R4")
def _():
    """A save of the buffer open (V.SAVES holds it): the reopen is deferred,
    nothing closed; at its post (reopen_after_save, posted after
    erase_save_mark) gate (3) runs and the tab reopens with its mark; a
    save still open then defers it again. Revert: reopen at once."""
    fresh_world()
    win = window()
    try:
        view, viewer = open_tab(win, "deb-r4.pdf", mark=True)
        set_debian(DEB_SET)
        buffer_id = view.buffer_id()
        V.SAVES[buffer_id] = P._Gap()
        run_reopen(win, view)
        deferred = buffer_id in P._DEFERRED and V.for_view(view) is viewer
        P.reopen_after_save(buffer_id)          # a save still open
        again = buffer_id in P._DEFERRED and V.for_view(view) is viewer
        V.SAVES.pop(buffer_id, None)
        with windows():
            P.reopen_after_save(buffer_id)
            sublime.drain()
            wait(lambda: all(v.layout is not None
                             for v in list(V.VIEWERS.values())))
        new, nv = tab_of(viewer.path, win)
        check("R4 deferred while the save is open, again while one still is; "
              "at the post reopened with the mark",
              deferred and again and nv is not None and nv is not viewer
              and len(nv.pending) == 1 and buffer_id not in P._DEFERRED,
              repr((deferred, again, nv)))
    finally:
        V.SAVES.clear()
        fresh_world()


@row("R6")
def _():
    """The tab's own close refused (did_close False): kept with its marks
    (K0, the mirror) and the line, nothing opened. Revert: open anyway."""
    fresh_world()
    win = window()
    try:
        view, viewer = open_tab(win, "deb-r6.pdf", mark=True)
        set_debian(DEB_SET)
        made = len(win.new_files)
        real = PdfView.close

        def refuse(self, on_close=None):
            if self.id() == view.id():
                if on_close is not None:
                    on_close(False)
                return False
            return real(self, on_close)
        PdfView.close = refuse
        STATUS[:] = []
        try:
            run_reopen(win, view)
        finally:
            PdfView.close = real
        check("R6 nothing opened; the tab kept, keyed, its mark in the "
              "mirror, dirty; the line",
              len(win.new_files) == made and view.valid
              and len(view.settings().get("pdf_pane_pending") or []) == 1
              and view.is_dirty() and V.for_view(view) is None
              and ("PdfPane: deb-r6.pdf would not close -- nothing was "
                   "reopened; PdfPane: Reload opens it again with Debian's "
                   "mutool (1.24.0)") in lines(),
              repr((len(win.new_files) - made, view.is_dirty(), lines())))
    finally:
        fresh_world()


@row("R7")
def _():
    """A note panel and a find prompt open on the tab across the reopen
    (K6, K9, V2): Enter lands in the new tab -- a new note, and an edit of
    the carried pending mark -- whether the closed view answers is_valid()
    False (the model) or True (4213, R17); the prompt's target is released
    at step 4. Reverts: is_valid() in _keyed_now; no forget_view."""
    for arm in ("model", "R17"):
        for kind in ("new note", "edit"):
            fresh_world()
            win = window()
            try:
                view, viewer = open_tab(win, "deb-r7.pdf", mark=True)
                set_debian(DEB_SET)
                annot = viewer.pending[0].annot if kind == "edit" else None
                command = P.PdfPaneNoteHereCommand(view)
                command._target = lambda event, a=annot: (
                    viewer, a, 0, 300.0, 400.0)
                command.said_redrawing = lambda *a, **k: False
                with windows():
                    command.run(None, {"x": 0.0, "y": 0.0})
                panel = win.input
                released = []
                # Released at step 4 -- the tab still in its window --
                # never later by a focus change.
                F._BARS[win.id()] = types.SimpleNamespace(
                    target_id=view.id(),
                    release=lambda: released.append(
                        (view.window() is win, V.for_view(view) is None)))
                run_reopen(win, view)
                if arm == "model":
                    view.valid = False
                new, nv = tab_of(viewer.path, win)
                STATUS[:] = []
                with windows():
                    panel.callbacks[0]("my text")
                    sublime.drain()
                texts = [nv.text_of(m.annot) for m in nv.pending] \
                    if nv else []
                check("R7 %s, %s: Enter lands in the new tab" % (arm, kind),
                      nv is not None and nv is not viewer
                      and "my text" in texts
                      and len(nv.pending) == (2 if kind == "new note" else 1),
                      repr((texts, lines())))
                check("R7 %s, %s: the find prompt let go of the tab at "
                      "step 4" % (arm, kind),
                      bool(released) and released[0][0] is True
                      and win.id() not in F._BARS, repr(released))
            finally:
                F._BARS.pop(win.id(), None)
                fresh_world()


@row("R11")
def _():
    """R-FOUND: a published tool that is not the tab's binary gives the
    clause; one that is (a new object, the same argv and version) gives
    none; an argv that differs only in `-d` is the same binary; an asleep
    tab has none; a keyed twin gets the refusal's words in place of the
    command. Revert: compare argvs."""
    fresh_world(debian=DEB)
    win = window()
    try:
        view, viewer = open_tab(win, "deb-r11.pdf")
        with windows():
            set_debian(DEB_SET)
            first = bar(viewer)
            set_debian(Mutool(R.wsl_argv("Debian", "/usr/bin/mutool"),
                              "wsl", "mutool 1.23.10"))
            same = bar(viewer)
            set_debian(Mutool(["wsl.exe", "-e", "/usr/bin/mutool"], "wsl",
                              "mutool 1.23.10"))
            no_d = bar(viewer)
            set_debian(DEB_SET)
            viewer.asleep = (None, {})
            asleep = V.found_clause(viewer)
            viewer.asleep = None
            twin = view.clone()
            win.add(twin, 0, select=False)
            twin.settings().set("pdf_pane_path", viewer.path)
            refused = bar(viewer)
        check("R11 a pick gives the clause",
              first == ("Debian's mutool (1.24.0) is set now -- %s"
                        % REOPEN,), repr(first))
        check("R11 the tab's own binary again: no clause; with or without "
              "-d the same binary", same == () and no_d == (),
              repr((same, no_d)))
        check("R11 asleep: none; a keyed twin: the refusal's words",
              asleep == "" and refused == (
                  "Debian's mutool (1.24.0) is set now -- deb-r11.pdf has "
                  "two PdfPane tabs -- close one first",),
              repr((asleep, refused)))
    finally:
        fresh_world()


def clone_into(win, view, group=0):
    """A Split View clone of `view` in `win`'s `group`."""
    clone = view.clone()
    win.groups.setdefault(group, [])
    win.selected.setdefault(group, set())
    win.add(clone, group, select=True)
    return clone


@row("R15")
def _():
    """His "the first option": a tab with a Split View clone in another
    group and one in a second window, a pending mark. The palette asks
    first, naming both views and their windows; Cancel closes nothing. OK
    closes both with no "Save changes?" (the buffer made scratch before
    the first close, K8, V1) and no hand-over, then reopens the tab with
    the mark. A clone that will not close stops the reopen with its line,
    nothing else closed, the tab K0 (keep_marked_dirty, N2). Revert:
    scratch only at step 5 (the clones' closes ask: Sublime's box)."""
    fresh_world()
    win, win2 = window(), window()
    try:
        view, viewer = open_tab(win, "deb-r15.pdf", mark=True)
        c1 = clone_into(win, view, group=1)
        c2 = clone_into(win2, view)
        set_debian(DEB_SET)
        ANSWERS[:] = [False]
        run_reopen(win, view)
        check("R15 the palette asks first, naming both views and windows; "
              "Cancel closes nothing",
              len(DIALOGS) == 1 and DIALOGS[0][1] == "Reopen"
              and "its 2 other views (in this window, in window 2)"
              in DIALOGS[0][0] and DIALOGS[0][2] == view.buffer_id()
              and c1.window() is win and c2.window() is win2
              and V.for_view(view) is viewer, repr(DIALOGS))
        DIALOGS[:] = []
        run_reopen(win, view)
        new, nv = tab_of(viewer.path, win)
        check("R15 OK: both clones closed, no 'Save changes?', no heir "
              "keyed; the tab reopened with the mark",
              c1.window() is None and c2.window() is None and ASKED == []
              and not c1.settings().get("pdf_pane_path")
              and not c2.settings().get("pdf_pane_path")
              and nv is not None and nv is not viewer
              and len(nv.pending) == 1,
              repr((c1.window(), c2.window(), ASKED)))
    finally:
        fresh_world()
    win, win2 = window(), window()
    try:
        view, viewer = open_tab(win, "deb-r15b.pdf", mark=True)
        stubborn = clone_into(win2, view)
        set_debian(DEB_SET)
        real = PdfView.close

        def refuse(self, on_close=None):
            if self.id() == stubborn.id():
                if on_close is not None:
                    on_close(False)
                return False
            return real(self, on_close)
        PdfView.close = refuse
        STATUS[:] = []
        try:
            run_reopen(win, view)
        finally:
            PdfView.close = real
        check("R15/N2 a clone that will not close: its line, nothing else "
              "closed, the tab K0 (dirty, not scratch)",
              V.for_view(view) is viewer and view.window() is win
              and view.is_dirty() and not view.is_scratch()
              and ("PdfPane: the second view of deb-r15b.pdf would not close "
                   "-- nothing was reopened") in lines(),
              repr((view.is_dirty(), view.is_scratch(), lines())))
    finally:
        fresh_world()


def text_view(win, group=0, name="main.tex"):
    """An editor tab of a .tex, unkeyed."""
    tex = PdfView()
    tex.tex_name = name
    win.groups.setdefault(group, [])
    win.selected.setdefault(group, set())
    win.add(tex, group, select=False)
    return tex


def pair(win, a, b, keyboard):
    """`a` and `b` selected side by side in their group, the keyboard in
    `keyboard`."""
    group = win.get_view_index(a)[0]
    win.selected[group] = {a.id(), b.id()}
    win.focused = keyboard


def pick_box(record_said="Debian's mutool is set (/usr/local/bin/mutool)",
             keys=("debian",)):
    """R-PICK's box for a pick whose runs were these locations'."""
    with windows():
        P.consider_pick_box({"gens": {key: 0 for key in keys},
                             "said": record_said})
        sublime.drain()
        wait(lambda: all(v.layout is not None
                         for v in list(V.VIEWERS.values())
                         if not V.sleeping(v)))
        sublime.drain()


@row("R16")
def _():
    """V3 (and rev 9's R5): two windows, each with a .tex|PDF pair and the
    keyboard on its .tex -- window 1 the tab, window 2 a clone. OK in the
    pick box from window 2: each window's keyboard and every group's
    selection as held, the new sheet in the tab's place, the closed
    clone's gone; one select_sheets per window. Revert: a global active
    view, select_sheets per group."""
    fresh_world()
    win, win2 = window(), window()
    try:
        view, viewer = open_tab(win, "deb-r16.pdf", mark=True)
        tex1 = text_view(win)
        pair(win, tex1, view, tex1)
        clone = clone_into(win2, view)
        tex2 = text_view(win2)
        pair(win2, tex2, clone, tex2)
        sublime._windows.remove(win2)
        sublime._windows.insert(0, win2)    # he is in window 2
        set_debian(DEB_SET)
        win.select_calls[:] = []
        win2.select_calls[:] = []
        pick_box()
        new, nv = tab_of(viewer.path, win)
        check("R16 each window's keyboard as held (the .tex in each)",
              nv is not None and win.focused is tex1
              and win2.focused is tex2,
              repr((win.focused, win2.focused)))
        check("R16 the open joined the pair: new_file with ADD_TO_SELECTION "
              "(RP2 is the rig's)",
              bool(win.new_files) and bool(win.new_files[-1]
                                           & sublime.ADD_TO_SELECTION),
              repr(win.new_files))
        check("R16 every selection as held, the new sheet in the tab's "
              "place; one select_sheets per window",
              win.selected.get(0) == {tex1.id(), new.id()}
              and win2.selected.get(0) == {tex2.id()}
              and len(win.select_calls) == 1
              and len(win2.select_calls) == 1,
              repr((win.selected, win2.selected, win.select_calls,
                    win2.select_calls)))
    finally:
        fresh_world()


@row("R17")
def _():
    """V4: the file changes while the palette's confirmation is up -- gate
    (2) asks the declined question, and its Cancel leaves the clone open,
    nothing closed; a save of the buffer opened meanwhile -- deferred, and
    at the post gate (3) refusing (the file gone by then) closes nothing.
    Revert: close the views before gate (2)."""
    fresh_world()
    win = window()
    try:
        view, viewer = open_tab(win, "deb-r17.pdf", mark=True)
        clone = clone_into(win, view, group=1)
        set_debian(DEB_SET)
        path = viewer.path

        def rewrite():
            st = os.stat(path)
            with open(path, "ab") as f:
                f.write(b"% rebuilt\n%%EOF\n")
            os.utime(path, ns=(st.st_mtime_ns + 5 * 10 ** 9,) * 2)
            return True
        ANSWERS[:] = [rewrite, False]
        run_reopen(win, view)
        check("R17 changed under the dialog: gate (2) asks the declined "
              "question; Cancel -> the clone open, nothing closed",
              len(DIALOGS) == 2 and DIALOGS[1][1] == "Reload"
              and clone.window() is win and V.for_view(view) is viewer
              and ASKED == [], repr(([d[1] for d in DIALOGS], ASKED)))
    finally:
        fresh_world()
    win = window()
    try:
        view, viewer = open_tab(win, "deb-r17b.pdf", mark=True)
        clone = clone_into(win, view, group=1)
        set_debian(DEB_SET)
        buffer_id = view.buffer_id()

        def save_opens():
            V.SAVES[buffer_id] = P._Gap()
            return True
        ANSWERS[:] = [save_opens]
        run_reopen(win, view)
        deferred = buffer_id in P._DEFERRED
        V.SAVES.pop(buffer_id, None)
        os.remove(viewer.path)
        P.reopen_after_save(buffer_id)
        sublime.drain()
        check("R17 a save opened meanwhile: deferred; the post's gate (3) "
              "refusing (gone) -> nothing closed",
              deferred and clone.window() is win
              and V.for_view(view) is viewer
              and buffer_id not in P._DEFERRED,
              repr((deferred, clone.window(), V.for_view(view))))
    finally:
        pdf_file("deb-r17b.pdf")
        fresh_world()


def probe_answers(verdicts):
    """The palette's check of a value, faked: FOUND unless `verdicts`
    names it."""
    def probe(key, place, tool, value):
        return verdicts.get(value, (R.FOUND, ""))
    V.probe_tool_entry = probe


def pick(path, tool, value):
    """His palette pick, written (P.write_tool), the runs it started
    answered."""
    with windows():
        P.write_tool(path, tool, value)
        wait(lambda: not any(V.location_named(k).published_gen
                             < V.location_named(k).run_gen
                             for k in ("debian",)), 5)
        sublime.drain()
        wait(lambda: all(v.layout is not None
                         for v in list(V.VIEWERS.values())
                         if not V.sleeping(v)))
        sublime.drain()


@row("R18")
def _():
    """V5: (a) a session that never looked Windows up, a pick for Debian:
    the box comes after Debian's publish only, and never at a later
    Windows open; (b) a pick writing the value already there starts no run:
    no record, no box, and a later hand edit shows none. Revert: keep the
    record on an empty set."""
    fresh_world()
    win = window()
    real_probe = V.probe_tool_entry
    try:
        probe_answers({})
        view, viewer = open_tab(win, "deb-r18.pdf", mark=True)
        V._discovery_started = False            # Windows never needed
        LOOKUPS.answers["Debian"] = DEB_SET
        ANSWERS[:] = [False]
        pick(viewer.path, "mutool", "/usr/local/bin/mutool")
        boxes = [d for d in DIALOGS if d[1].startswith("Reopen")]
        check("R18 (a) the box after Debian's publish",
              len(boxes) == 1 and "Debian's PDFs" not in boxes[0][1],
              repr(DIALOGS))
        DIALOGS[:] = []
        with windows():
            other, _ov = open_tab(win, "win-r18.pdf")
        check("R18 (a) no box at a later Windows open", DIALOGS == [],
              repr(DIALOGS))
        before = list(V._PICKS)
        with windows():
            P.write_tool(viewer.path, "mutool", "/usr/local/bin/mutool")
            sublime.drain()
        check("R18 (b) the same value again: no run, no record",
              V._PICKS == before == [], repr(V._PICKS))
        with windows():
            V.settings().set("backend", "auto")
            P._settings_changed()
            wait(lambda: False, 0.2)
        check("R18 (b) a later hand edit: no box", DIALOGS == [],
              repr(DIALOGS))
    finally:
        V.probe_tool_entry = real_probe
        V.settings().erase("backend")
        fresh_world()


@row("R19")
def _():
    """V6: between the box and OK a counted tab closes (still is_valid),
    and another gets a clone: each is left out with gate (2)'s line, the
    loop goes on; the view he was in, closed meanwhile, is not focused.
    Revert: OK acting on the list made before the box."""
    fresh_world()
    win = window()
    try:
        a, va = open_tab(win, "deb-r19a.pdf")
        b, vb = open_tab(win, "deb-r19b.pdf")
        c, vc = open_tab(win, "deb-r19c.pdf")
        tex = text_view(win)
        win.focus_view(tex)
        set_debian(DEB_SET)

        def meanwhile():
            win.close_view(a)               # still is_valid (R17)
            clone_into(win, b, group=1)
            win.close_view(tex)
            return True
        ANSWERS[:] = [meanwhile]
        STATUS[:] = []
        pick_box()
        nc, nvc = tab_of(vc.path, win)
        check("R19 the closed tab and the cloned one left out with gate "
              "(2)'s line; the third reopened",
              nvc is not None and nvc is not vc and V.for_view(b) is vb
              and tab_of(va.path, win)[0] is None
              and ("PdfPane: deb-r19a.pdf's views changed since you were "
                   "asked -- nothing was reopened") in lines()
              and ("PdfPane: deb-r19b.pdf's views changed since you were "
                   "asked -- nothing was reopened") in lines(),
              repr(lines()))
        check("R19 the view he was in, closed meanwhile, not focused",
              win.focused is not tex, repr(win.focused))
    finally:
        fresh_world()


@row("R20")
def _():
    """V7 (declared X-REOPEN-PANEL): an open Find All panel list of the
    PDF is named by the confirmation; the Viewer's lists are told
    REOPENED (a results tab freezes "reopened with another tool"), never
    CLOSED or MOVED. Revert: (a text pin) the panel not named."""
    fresh_world()
    win = window()
    real_close = V.Viewer.close
    told = []
    try:
        view, viewer = open_tab(win, "deb-r20.pdf", mark=True)
        clone_into(win, view, group=1)
        set_debian(DEB_SET)
        M._LISTS[win.id()] = types.SimpleNamespace(
            retired=False, identity=types.SimpleNamespace(
                buffer=view.buffer_id()))

        def close(self, gone=None):
            told.append(gone)
            return real_close(self, gone)
        V.Viewer.close = close
        ANSWERS[:] = [False]
        run_reopen(win, view)
        check("R20 the confirmation names the panel's list",
              DIALOGS and "the Find All list of deb-r20.pdf in this window "
              "closes with it" in DIALOGS[0][0], repr(DIALOGS))
        M._LISTS.pop(win.id(), None)
        told[:] = []
        run_reopen(win, view)
        check("R20 the lists are told REOPENED",
              told[:1] == [getattr(listing, "REOPENED", "?")], repr(told))
        frozen = M._froze_words({"cause": getattr(M, "FROZE_NEW_TOOL", "?"),
                                 "name": "deb-r20.pdf"})
        check("R20 a results tab freezes 'reopened with another tool'",
              frozen[1] == "deb-r20.pdf was reopened with another tool",
              repr(frozen))
    finally:
        V.Viewer.close = real_close
        M._LISTS.pop(win.id(), None)
        fresh_world()


@row("R21")
def _():
    """V8, N6: run from a clone in another window that closes -- the new
    tab is focused, and its window is the last brought to the front, never
    the window the closed clone leaves behind. Revert: focus the held
    active view blindly (the acted window last)."""
    fresh_world()
    win, win2 = window(), window()
    try:
        view, viewer = open_tab(win, "deb-r21.pdf", mark=True)
        clone = clone_into(win2, view)
        set_debian(DEB_SET)
        sublime._windows.remove(win2)
        sublime._windows.insert(0, win2)
        run_reopen(win2, clone)
        new, nv = tab_of(viewer.path, win)
        check("R21 the new tab focused, its window last in front",
              nv is not None and win.focused is new
              and FRONTS[-1:] == [win.id()],
              repr((win.focused, FRONTS, win.id(), win2.id())))
    finally:
        fresh_world()


@row("R25")
def _():
    """Rev 10.1's reopen arms: N1 -- a "tool gone" save reason is not
    carried, a non-tool one is; N4 -- the carry holds no SAVE_OPEN, and
    the new tab is not stuck at a plugin reload; N5 -- the pick box counts
    by state only: a changed marked tab, no dialog while counting, named
    "deb-x.pdf (changed on disk)"; tool_present in CreateProcess's order: a
    mutool in System32 is present, gone when removed. Reverts: carry_of
    copying the reason; carry_of keeping SAVE_OPEN; counting with the
    dialog; tool_present by shutil.which."""
    fresh_world()
    win = window()
    try:
        view, viewer = open_tab(win, "deb-r25.pdf", mark=True)
        set_debian(DEB_SET)
        V.set_save_status(view, "tool gone", "deb-r25.pdf")
        view.settings().set(V.SAVE_OPEN, "a mark")
        carry = V.carry_of(view, viewer)
        check("R25 N1/N4: the carry holds no 'tool gone' reason, no "
              "SAVE_OPEN", "pdf_pane_save_reason" not in carry
              and V.SAVE_OPEN not in carry, repr(sorted(carry)))
        view.settings().erase(V.SAVE_OPEN)
        run_reopen(win, view)
        new, nv = tab_of(viewer.path, win)
        check("R25 N1: the new tab's bar says no 'gone'; N4: not stuck",
              nv is not None and V.save_reason(new)[0] is None
              and not any("gone" in str(v) for v in new._st.values())
              and not V.stuck(new), repr((V.save_reason(new), new._st)))
    finally:
        fresh_world()
    win = window()
    try:
        view, viewer = open_tab(win, "deb-r25b.pdf", mark=True)
        set_debian(DEB_SET)
        path = viewer.path
        st = os.stat(path)
        with open(path, "ab") as f:
            f.write(b"% rebuilt\n%%EOF\n")
        os.utime(path, ns=(st.st_mtime_ns + 5 * 10 ** 9,) * 2)
        with windows():
            counted, left = P.counted_for_pick({"gens": {"debian": 0},
                                                "said": "x"})
        check("R25 N5: counted by state only -- no dialog, left out "
              "'(changed on disk)'",
              DIALOGS == [] and counted == []
              and [w for _v, w in left] == ["deb-r25b.pdf (changed on "
                                            "disk)"], repr((DIALOGS, left)))
    finally:
        fresh_world()
    root = tempfile.mkdtemp(prefix="sysroot ", dir=HERE)
    os.makedirs(os.path.join(root, "System32"))
    exe = os.path.join(root, "System32", "mutool.exe")
    open(exe, "wb").close()
    saved = (os.environ.get("SystemRoot"), os.environ.get("PATH"))
    try:
        os.environ["SystemRoot"] = root
        os.environ["PATH"] = HERE
        with windows():
            present = V.tool_present(Mutool(["mutool"], "native"))
            os.remove(exe)
            gone = V.tool_present(Mutool(["mutool"], "native"))
        check("R25 tool_present: a mutool in System32 is present; removed, "
              "gone", present is True and gone is False,
              repr((present, gone)))
    finally:
        for name, value in zip(("SystemRoot", "PATH"), saved):
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


@row("T60")
def _():
    """The pick box (his Q2): a pick for Debian with two loaded Debian
    tabs on the Windows mutool, an asleep Debian tab and a Windows tab: one
    ok_cancel_dialog through pdfpane_modal, "Reopen the 2 open PDFs from
    Debian", OK "Reopen 2 tabs"; Cancel reopens none, both bars carry the
    clause, and the palette command reopens one; OK reopens both, the
    asleep and the Windows tab untouched. A pick that changes no tab's
    tool shows no box; a hand edit none. Revert: count asleep tabs."""
    fresh_world()
    win = window()
    real_probe = V.probe_tool_entry
    try:
        probe_answers({})
        a, va = open_tab(win, "deb-t60a.pdf", mark=True)
        b, vb = open_tab(win, "deb-t60b.pdf")
        z, vz = open_tab(win, "deb-t60z.pdf")
        w, vw = open_tab(win, "win-t60.pdf")
        vz.asleep = (None, {})          # asleep: wakes with the new tool
        LOOKUPS.answers["Debian"] = DEB_SET
        ANSWERS[:] = [False]
        pick(va.path, "mutool", "/usr/local/bin/mutool")
        boxes = [d for d in DIALOGS if d[1].startswith("Reopen")]
        check("T60 one box through pdfpane_modal: the 2 open PDFs from "
              "Debian, 'Reopen 2 tabs'",
              len(boxes) == 1 and "Reopen the 2 open PDFs from Debian with "
              "Debian's mutool (1.24.0) now?" in boxes[0][0]
              and boxes[0][1] == "Reopen 2 tabs"
              and boxes[0][2] is not None
              and "Left out: deb-t60z.pdf (asleep: it opens with the new tool "
              "when you look at it)." in boxes[0][0], repr(DIALOGS))
        with windows():
            clauses = [bar(va)[-1:], bar(vb)[-1:]]
        check("T60 Cancel: none reopened, both bars carry the clause",
              V.for_view(a) is va and V.for_view(b) is vb
              and all(c and "is set now -- " + REOPEN in c[0]
                      for c in clauses), repr(clauses))
        run_reopen(win, b)
        check("T60 ... and the palette command reopens one",
              tab_of(vb.path, win)[1] not in (None, vb), "")
        DIALOGS[:] = []
        P.consider_pick_box({"gens": {"debian": 0}, "said": "x"})
        sublime.drain()
        wait(lambda: all(v.layout is not None
                         for v in list(V.VIEWERS.values())
                         if not V.sleeping(v)))
        check("T60 OK: the counted tab reopened, the asleep and the Windows "
              "tab untouched",
              tab_of(va.path, win)[1] not in (None, va)
              and V.for_view(z) is vz and V.for_view(w) is vw, "")
        DIALOGS[:] = []
        V.settings().set("mutool_path", "C:\\x\\mutool.exe")
        pick(w.settings().get("pdf_pane_path"), "mutool", "")
        check("T60 a pick that changes no open tab's tool: no box",
              not [d for d in DIALOGS if d[1].startswith("Reopen")],
              repr(DIALOGS))
    finally:
        V.probe_tool_entry = real_probe
        fresh_world()



class Dialogs:
    """sublime.open_dialog, stubbed (agents never drive it): each call
    recorded (file types, folder) and answered with the next of `picks`,
    or not at all (None: no answer, as a dialog still up)."""

    def __init__(self, picks):
        self.picks = list(picks)
        self.calls = []

    def __call__(self, callback, file_types=(), directory=None, **kw):
        self.calls.append((list(file_types or []), directory))
        if self.picks:
            sublime.set_timeout(lambda p=self.picks.pop(0): callback(p), 0)


def palette(win, view, rows_of=None):
    """PdfPane: Choose the tools… from `view`: the quick panel's rows, and
    a function that picks one by its caption's start."""
    shown = {}

    def quick_panel(items, chosen, *a, **k):
        sublime.checked_quick_panel(items, chosen, *a, **k)
        shown["items"], shown["chosen"] = list(items), chosen
    win.show_quick_panel = quick_panel
    win.focus_view(view)
    with windows():
        P.PdfPaneChooseToolsCommand(win).run()

    def choose(start):
        index = next(i for i, item in enumerate(shown["items"])
                     if item.startswith(start))
        with windows():
            shown["chosen"](index)
            sublime.drain()
            wait(lambda: not P._TOOL_CHECKS, 3)
            sublime.drain()
    return shown.get("items", []), choose


@row("T43''")
def _():
    """PdfPane: Choose the tools… (rev 6 §4.5-4.6, rev 4 §4.5): for a PDF
    inside Debian, rows for mutool then synctex -- Browse…, Enter the
    path…, Use the Windows mutool (the cross tool R-AUTO uses now) -- and
    Clear once an entry is set. Browse… starts in \\\\wsl.localhost\\Debian
    \\usr\\bin with no file types; a pick inside Debian is written as /R,
    another distribution's refused (the dialog again, the why said), a
    Windows program written as it is (the cross-side choice). The typed
    path takes only /… or Debian's own UNC: a Windows path, the panel
    again with the why and the text; a value that is not a working mutool,
    the panel again, nothing written. Each write goes through
    save_settings_safely, under the key that names Debian already (R-NAME);
    a map that is not an object is never written over (R-VALID). For a
    Windows PDF: Browse… is programs from Program Files, a bare /R refused.
    Revert: a typed Windows path for X written."""
    fresh_world()
    win = window()
    real_probe = V.probe_tool_entry
    real_dialog = getattr(sublime, "open_dialog", None)
    try:
        probe_answers({"/opt/bad/mutool": (R.ENTRY_WRONG,
                                           "it answers as no mutool")})
        view, viewer = open_tab(win, "deb-t43.pdf")
        items, choose = palette(win, view)
        check("T43'' the rows for Debian's PDFs, mutool then synctex, no "
              "Clear with no entry",
              items == ["Browse for mutool for Debian's PDFs…",
                        "Enter the path of mutool for Debian's PDFs…",
                        "Use the Windows mutool for Debian's PDFs",
                        "Browse for synctex for Debian's PDFs…",
                        "Enter the path of synctex for Debian's PDFs…"],
              repr(items))
        V.settings().set("wsl_mutool_paths", {"debian": "/old/mutool"})
        dialog = Dialogs(["\\\\wsl.localhost\\Ubuntu\\usr\\bin\\mutool",
                          "\\\\wsl.localhost\\Debian\\usr\\local\\bin\\mutool"])
        sublime.open_dialog = dialog
        saved = len(sublime.SAVED)
        STATUS[:] = []
        items, choose = palette(win, view)
        choose("Browse for mutool")
        check("T43'' Browse…: from the entry's folder, no file types; "
              "another distribution's pick refused, the dialog again; a "
              "pick inside Debian written as /R under the key that names "
              "Debian, saved",
              dialog.calls == [([], "\\\\wsl.localhost\\Debian\\old")] * 2
              and any("inside WSL's Ubuntu" in line for line in lines())
              and V.settings().get("wsl_mutool_paths")
              == {"debian": "/usr/local/bin/mutool"}
              and len(sublime.SAVED) > saved,
              repr((dialog.calls, V.settings().get("wsl_mutool_paths"),
                    lines())))
        dialog.picks = ["C:\\Tools\\mutool.exe"]
        items, choose = palette(win, view)
        check("T43'' Clear offered once an entry is set",
              any(item.startswith("Clear wsl_mutool_paths' debian entry")
                  for item in items), repr(items))
        choose("Browse for mutool")
        check("T43'' Browse… of a Windows program for Debian: written as "
              "it is (the cross-side choice)",
              V.settings().get("wsl_mutool_paths")
              == {"debian": "C:\\Tools\\mutool.exe"},
              repr(V.settings().get("wsl_mutool_paths")))
        items, choose = palette(win, view)
        choose("Enter the path of mutool")
        first = win.input
        with windows():
            first.callbacks[0]("C:\\Tools\\other.exe")
            sublime.drain()
        second = win.input
        check("T43'' a typed Windows path for Debian: the panel again with "
              "the why and the text; nothing written",
              second is not first and second.text == "C:\\Tools\\other.exe"
              and V.settings().get("wsl_mutool_paths")
              == {"debian": "C:\\Tools\\mutool.exe"},
              repr((second.text, V.settings().get("wsl_mutool_paths"))))
        with windows():
            second.callbacks[0]('"/opt/bad/mutool"')
            sublime.drain()
            wait(lambda: not P._TOOL_CHECKS, 3)
            sublime.drain()
        third = win.input
        check("T43'' a value that is not a working mutool: the panel again, "
              "nothing written",
              third is not second
              and V.settings().get("wsl_mutool_paths")
              == {"debian": "C:\\Tools\\mutool.exe"},
              repr(V.settings().get("wsl_mutool_paths")))
        with windows():
            third.callbacks[0]("/opt/good/mutool")
            sublime.drain()
            wait(lambda: not P._TOOL_CHECKS, 3)
            sublime.drain()
        check("T43'' a working typed path: written",
              V.settings().get("wsl_mutool_paths")
              == {"debian": "/opt/good/mutool"},
              repr(V.settings().get("wsl_mutool_paths")))
        items, choose = palette(win, view)
        choose("Clear")
        check("T43'' Clear: the entry goes",
              V.settings().get("wsl_mutool_paths") == {},
              repr(V.settings().get("wsl_mutool_paths")))
        items, choose = palette(win, view)
        choose("Use the Windows mutool")
        check("T43'' Use the Windows mutool: the cross tool R-AUTO uses now, "
              "pinned in Debian's entry",
              V.settings().get("wsl_mutool_paths")
              == {"Debian": WIN.tools["mutool"].argv[0]},
              repr(V.settings().get("wsl_mutool_paths")))
        V.settings().set("wsl_mutool_paths", "oops")
        STATUS[:] = []
        with windows():
            P.write_tool(viewer.path, "mutool", "/usr/bin/mutool")
        check("T43'' a map that is not an object: never written over",
              V.settings().get("wsl_mutool_paths") == "oops"
              and any("not an object" in line for line in lines()),
              repr(lines()))
        V.settings().erase("wsl_mutool_paths")
        wview, _wv = open_tab(win, "win-t43.pdf")
        dialog = Dialogs(["/usr/bin/mutool",
                          "\\\\wsl.localhost\\Ubuntu-24.04\\usr\\bin\\mutool"])
        sublime.open_dialog = dialog
        items, choose = palette(win, wview)
        choose("Browse for mutool")
        check("T43'' a Windows PDF: programs from Program Files; a bare /R "
              "refused; a WSL path naming its distribution written",
              dialog.calls[0][0] == [("Programs", ["exe"])]
              and dialog.calls[0][1].endswith("Program Files")
              and len(dialog.calls) == 2
              and V.settings().get("mutool_path")
              == "\\\\wsl.localhost\\Ubuntu-24.04\\usr\\bin\\mutool",
              repr((dialog.calls, V.settings().get("mutool_path"))))
    finally:
        V.probe_tool_entry = real_probe
        if real_dialog is None:
            sublime.__dict__.pop("open_dialog", None)
        else:
            sublime.open_dialog = real_dialog
        V.settings().erase("wsl_mutool_paths")
        V.settings().erase("mutool_path")
        fresh_world()


@row("XP-V1")
def _():
    """V1 (xplat-fix part 1, section B): PdfPane: Choose the tools…'s Clear
    row and the line its write says name this system's own search in its
    order (renderer's native_search_order) -- the PATH Sublime started
    with, then Linux's or macOS's folders; on Windows the PATH alone.
    Revert: "the PATH" off Windows (linux and darwin red)."""
    fresh_world()
    path = pdf_file("c-xpv1.pdf")
    order = {
        "linux": "the PATH Sublime started with, then /usr/local/bin, "
                 "/usr/bin, /bin, /home/linuxbrew/.linuxbrew/bin and "
                 "~/.local/bin",
        "darwin": "the PATH Sublime started with, then /opt/homebrew/bin, "
                  "/usr/local/bin, /opt/local/bin and /usr/bin",
        "win32": "the PATH Sublime started with"}
    try:
        for platform, searched in order.items():
            where = "Windows PDFs" if platform == "win32" else "these PDFs"
            with sublime.on_platform(platform):
                V.settings().set("mutool_path", "/x/mutool")
                rows = P.choose_rows(path)
                said = V.write_tool_choice(path, "mutool", "")[0]
            clear = [caption for caption, act, tool in rows
                     if act == "clear" and tool == "mutool"]
            check("XP-V1 (%s) the Clear row and the write line name the "
                  "search's order" % platform,
                  clear == ["Clear mutool_path (/x/mutool) -- search %s"
                            % searched]
                  and said == "mutool_path is cleared, so mutool for %s is "
                  "searched on %s" % (where, searched), repr((clear, said)))
    finally:
        V.settings().erase("mutool_path")
        fresh_world()


@row("XP-T1")
def _():
    """T1 (xplat-fix part 1, section C): PdfPane: Choose the tools… from any
    view of a PDF. With no renderer there is no PdfPane tab, so the command
    the remedies name must work from the declined view the open leaves in
    front: its location's rows (no "Use" row: nothing is published), and a
    typed path checked and written to mutool_path. A view that is not a PDF
    in front: the new refusal. Revert: the old run (the declined arm red:
    "works on a PDF's tab")."""
    fresh_world(native=None)
    win = window()
    real_probe = V.probe_tool_entry
    try:
        probe_answers({})
        path = pdf_file("c-xpt1.pdf")
        declined_view = PdfView()
        declined_view.file_name = lambda: path
        win.groups.setdefault(0, [])
        win.selected.setdefault(0, set())
        win.add(declined_view, 0, select=True)
        STATUS[:] = []
        items, choose = palette(win, declined_view)
        check("XP-T1 a declined view of c-xpt1.pdf in front, no Viewer: its "
              "location's rows, no Use row",
              V.for_view(declined_view) is None and items == [
                  "Browse for mutool for Windows PDFs…",
                  "Enter the path of mutool for Windows PDFs…",
                  "Browse for synctex for Windows PDFs…",
                  "Enter the path of synctex for Windows PDFs…"],
              repr((items, lines())))
        if items:
            choose("Enter the path of mutool")
            with windows():
                win.input.callbacks[0]("C:\\Tools\\mutool.exe")
                sublime.drain()
                wait(lambda: not P._TOOL_CHECKS, 3)
                sublime.drain()
        check("XP-T1 ... a typed path checked and written to mutool_path",
              V.settings().get("mutool_path") == "C:\\Tools\\mutool.exe",
              repr((V.settings().get("mutool_path"), lines())))
        text = text_view(win, name="notes.txt")
        win.focused = text
        win._front = text
        STATUS[:] = []
        items, _choose = palette(win, text)
        check("XP-T1 a view that is not a PDF in front: the refusal names "
              "what the command accepts",
              items == [] and lines() == [
                  "PdfPane: Choose the tools… works with a PDF in front -- "
                  "open one first"], repr((items, lines())))
    finally:
        V.probe_tool_entry = real_probe
        V.settings().erase("mutool_path")
        fresh_world()


@row("R14")
def _():
    """W3, W9c: a hand edit after the pick's write and before its run
    answered -- the pick's run is dropped (newest only), and the box comes
    at the newer run's publish, counting against the tool published then.
    Revert: the record answered only by its own run's generation."""
    fresh_world()
    win = window()
    real_probe = V.probe_tool_entry
    try:
        probe_answers({})
        view, viewer = open_tab(win, "deb-r14.pdf", mark=True)
        LOOKUPS.answers["Debian"] = DEB_SET
        LOOKUPS.hold("Debian")
        ANSWERS[:] = [False]
        with windows():
            P.write_tool(viewer.path, "mutool", "/usr/local/bin/mutool")
            sublime.drain()
            first = DIALOGS[:]
            newer = Mutool(R.wsl_argv("Debian", "/opt/x/mutool"), "wsl",
                           "mutool 1.25.0", setting="wsl_mutool_paths' "
                           "Debian entry")
            LOOKUPS.answers["Debian"] = newer
            V.settings().set("wsl_mutool_paths", {"Debian": "/opt/x/mutool"})
            P._settings_changed()
            LOOKUPS.release("Debian")
            wait(lambda: V.location_named("debian").backend is newer, 5)
            wait(lambda: bool(DIALOGS), 2)
        check("R14 no box before an answer; one at the newer publish, "
              "counting against it",
              first == [] and len(DIALOGS) == 1
              and V.location_named("debian").backend is newer
              and "Reopen deb-r14.pdf with Debian's mutool (1.25.0) now?"
              in DIALOGS[0][0],
              repr((first, DIALOGS)))
    finally:
        LOOKUPS.release("Debian")
        V.probe_tool_entry = real_probe
        V.settings().erase("wsl_mutool_paths")
        fresh_world()


class Poppler(MP.GeometryBackend):
    name = "poppler"
    supports_stext = False
    supports_annotations = False

    def __init__(self):
        MP.GeometryBackend.__init__(self, n=6)
        self.mode = "native"
        self.tools = {"pdftoppm": R.ToolSpec("pdftoppm", ["pdftoppm"],
                                             "native", "pdftoppm 24.02.0")}


@row("R24a")
def _():
    """R-POPSAVE's save line after the tool map (rev 9 §4): a Poppler tab's
    marks stay "until it opens with mutool: PdfPane: Reopen with the tool
    now set" when R-FOUND sees a mutool for its place, else "(see PdfPane's
    README)". Revert: master's restart clause."""
    pop = Poppler()
    fresh_world(debian=pop)
    win = window()
    try:
        view, viewer = open_tab(win, "deb-r24.pdf")
        viewer.pending = [object()]
        with windows():
            readme = V.view_only_said(viewer)
            set_debian(DEB_SET)
            reopen = V.view_only_said(viewer)
        head = ("PdfPane: deb-r24.pdf is drawn by poppler (view only), which "
                "cannot write annotations; your mark stays in this tab until "
                "it opens with mutool")
        check("R24a the README pointer; with a mutool published, the reopen",
              readme == head + " (see PdfPane's README)"
              and reopen == head + ": " + REOPEN, repr((readme, reopen)))
        viewer.pending = []
    finally:
        fresh_world()



@row("RV-POP")
def _():
    """The review's F2 (the coordinator's call): a tab with a mark on a set
    mutool; a Clear after which its place finds only Poppler. The marked tab
    is not counted (no box) and is named as left out; the bar offers no
    reopen; the palette's reopen refuses with its line, the tab kept on its
    mutool. An unmarked tab of the place is still offered, the box naming
    Poppler. Reverts: view_only_for_marks answering False; the box saying
    "with it"."""
    fresh_world(debian=DEB)
    win = window()
    real_probe = V.probe_tool_entry
    try:
        probe_answers({})
        LOOKUPS.answers["Debian"] = DEB_SET
        view, viewer = open_tab(win, "deb-rvpop.pdf", mark=True)
        ANSWERS[:] = [False]
        pick(viewer.path, "mutool", "/usr/local/bin/mutool")
        run_reopen(win, view)
        view, viewer = tab_of(viewer.path, win)
        DIALOGS[:] = []
        LOOKUPS.answers["Debian"] = Poppler()
        ANSWERS[:] = [True]
        pick(viewer.path, "mutool", "")
        boxes = [d for d in DIALOGS if d[1].startswith("Reopen")]
        with windows():
            counted, left = P.counted_for_pick({"gens": {"debian": 0},
                                                "said": "x"})
            clause = V.found_clause(viewer)
        check("RV-POP the marked tab: no box, named left out, no clause, still "
              "on its mutool",
              not boxes and counted == []
              and [w for _v, w in left] == [
                  "deb-rvpop.pdf would open with Poppler, which cannot write "
                  "annotations: your marks could not be saved there -- it "
                  "stays on Debian's mutool (1.24.0)"]
              and clause == "" and V.for_view(view) is viewer
              and viewer.backend.name == "mupdf",
              repr((boxes, left, clause)))
        STATUS[:] = []
        run_reopen(win, view)
        check("RV-POP the palette's reopen refuses with its line",
              V.for_view(view) is viewer and lines()[-1:] == [
                  "PdfPane: deb-rvpop.pdf would open with Poppler, which "
                  "cannot write annotations: your marks could not be saved "
                  "there -- it stays on Debian's mutool (1.24.0)"],
              repr(lines()))
        plain, pv = open_tab(win, "deb-rvpop2.pdf")
        pv.backend = DEB_SET
        DIALOGS[:] = []
        ANSWERS[:] = [False]
        pick_box(record_said="x")
        boxes = [d for d in DIALOGS if d[1].startswith("Reopen")]
        check("RV-POP an unmarked tab is offered, the box naming Poppler",
              len(boxes) == 1 and "Reopen deb-rvpop2.pdf with Poppler (view "
              "only) now?" in boxes[0][0], repr(boxes))
    finally:
        V.probe_tool_entry = real_probe
        fresh_world()


@row("U12")
def _():
    """unverified-design row 12 (the attack's B8): the note panel open over
    a note of an unmarked tab, the tab reopened onto Poppler (view only),
    then Enter: the new tab cannot read marks -- "this tab's tool cannot
    read N's marks -- your text is in the console", never "removed or
    hidden". Revert: `unsupported` not checked (row F's words)."""
    fresh_world(debian=DEB_SET)
    win = window()
    try:
        view, viewer = open_tab(win, "deb-u12.pdf")
        annot = R.PageAnnotation(0, "Text", [(100.0, 100.0, 118.0, 118.0)],
                                 "N", (1.0, 1.0, 0.0), obj=5)
        command = P.PdfPaneNoteHereCommand(view)
        command._target = lambda event: (viewer, annot, 0, 300.0, 400.0)
        command.said_redrawing = lambda *a, **k: False
        with windows():
            command.run(None, {"x": 0.0, "y": 0.0})
        panel = win.input
        with windows():
            set_debian(Poppler())
        ANSWERS[:] = [True]
        run_reopen(win, view)
        new, nv = tab_of(viewer.path, win)
        STATUS[:] = []
        with windows():
            panel.callbacks[0]("my text")
            sublime.drain()
        state = V.marks_unknown(new, nv).state if nv is not None else None
        check("U12 a reopen onto Poppler with the panel up: row 12's line",
              nv is not None and nv is not viewer and state == "12"
              and STATUS[-1:] == ["PdfPane: this tab's tool cannot read "
                                  "deb-u12.pdf's marks -- your text is in "
                                  "the console"],
              repr((state, STATUS[-2:])))
    finally:
        fresh_world()


@row("U13r")
def _():
    """unverified-design row 13r: a kept tab (no Viewer) whose PDF's
    location answered with no renderer: Enter and ctrl+z (enabled on a
    keyed tab with no Viewer) say "no renderer yet -- ...; see "PdfPane:
    Status"". Revert: "no renderer" not checked (row 13's words)."""
    fresh_world(debian=DEB_SET)
    win = window()
    try:
        view, viewer = open_tab(win, "deb-u13r.pdf")
        annot = R.PageAnnotation(0, "Text", [(100.0, 100.0, 118.0, 118.0)],
                                 "N", (1.0, 1.0, 0.0), obj=5)
        command = P.PdfPaneNoteHereCommand(view)
        command._target = lambda event: (viewer, annot, 0, 300.0, 400.0)
        command.said_redrawing = lambda *a, **k: False
        with windows():
            command.run(None, {"x": 0.0, "y": 0.0})
            panel = win.input
            V._kept(view, viewer.path, "the probe's failure")
            set_debian(None)
            sublime.drain()
            STATUS[:] = []
            panel.callbacks[0]("my text")
            sublime.drain()
            entered = list(STATUS)
            STATUS[:] = []
            undo = P.PdfPaneUndoMarkCommand(view)
            enabled = undo.is_enabled()
            if enabled:
                undo.run(None)
            undone = list(STATUS)
        state = V.marks_unknown(view, None).state
        fact = "PdfPane: no renderer yet"
        remedy = 'see "PdfPane: Status"'
        check("U13r a kept tab, no renderer: row 13r -- Enter and ctrl+z",
              state == "13r" and enabled
              and entered[-1:] == ["%s -- your text is in the console; %s"
                                   % (fact, remedy)]
              and undone == ["%s -- not undone; %s" % (fact, remedy)],
              repr((state, entered[-2:], undone)))
    finally:
        fresh_world()


@row("RV-POPCLAUSE")
def _():
    """The review's F2: the bar's clause when the place now publishes
    Poppler and the tab, marked, runs a mutool: none. Unmarked: offered.
    Revert: view_only_for_marks answering False."""
    fresh_world(debian=DEB_SET)
    win = window()
    try:
        view, viewer = open_tab(win, "deb-rvpc.pdf", mark=True)
        other, ov = open_tab(win, "deb-rvpc2.pdf")
        with windows():
            set_debian(Poppler())
            clause = V.found_clause(viewer)
            offered = V.found_clause(ov)
        check("RV-POPCLAUSE no reopen offered onto a view-only tool for a "
              "marked tab; offered, Poppler named, for an unmarked one",
              clause == "" and offered.startswith(
                  "Poppler (view only) is found now -- "),
              repr((clause, offered)))
    finally:
        fresh_world()


@row("S")
def _():
    """The review's S: the tab at index 1 of 3 reopens at index 1 (new_file
    puts it last). Revert: no set_view_index."""
    fresh_world()
    win = window()
    try:
        open_tab(win, "a-s.pdf")
        view, viewer = open_tab(win, "deb-s.pdf", mark=True)
        open_tab(win, "c-s.pdf")
        set_debian(DEB_SET)
        before = win.get_view_index(view)
        run_reopen(win, view)
        new, nv = tab_of(viewer.path, win)
        check("S the reopened tab at its old index (1 of 3)",
              before == (0, 1) and nv is not None
              and win.get_view_index(new) == (0, 1),
              repr((before, win.get_view_index(new) if new else None)))
    finally:
        fresh_world()


@row("U")
def _():
    """The review's U (its RV-FOCUS): window 1 a .tex|PDF pair, the
    keyboard on the .tex, where he is; window 2's front view a clone of the
    PDF. The pick box's OK: the clone's window gives way to the new tab,
    and at the end the keyboard is back on the .tex he was in. Revert: no
    focus back at the end."""
    fresh_world()
    win, win2 = window(), window()
    try:
        view, viewer = open_tab(win, "deb-u.pdf", mark=True)
        tex1 = text_view(win)
        pair(win, tex1, view, tex1)
        clone = clone_into(win2, view)
        win2.focused = clone
        sublime._windows.remove(win)
        sublime._windows.insert(0, win)
        set_debian(DEB_SET)
        pick_box()
        new, nv = tab_of(viewer.path, win)
        check("U the keyboard back on the .tex he was in",
              nv is not None and win.focused is tex1,
              repr((win.focused, tex1, new)))
    finally:
        fresh_world()


@row("AC")
def _():
    """The review's AC: a transient tab (a Goto preview) reopens
    transient. Revert: transient never carried."""
    fresh_world()
    win = window()
    try:
        view, viewer = open_tab(win, "deb-ac.pdf", mark=True)
        view.transient = True
        set_debian(DEB_SET)
        made = len(win.new_files)
        run_reopen(win, view)
        flags = win.new_files[made:]
        check("AC the new tab made transient",
              flags and flags[-1] & sublime.TRANSIENT, repr(flags))
    finally:
        fresh_world()


if __name__ == "__main__":
    try:
        MP.run(ROWS)
    finally:
        shutil.rmtree(HERE, ignore_errors=True)

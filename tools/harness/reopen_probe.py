"""Find All's closed-PDF reopen and the page label's underline (find-all
design v3.18: 4.5.4 "Following a closed PDF's frozen row", 8.2 "The page
label's underline", always drawn by his decision of 2026-11-16; rule 0.1's
ninth mover; the rig's R-1, RC-1): rows Z1-Z26, U1, U2, U5-U12 and Va1.
`reopen_probe.py Z1 U9` runs those rows.

tab_probe's fake Sublime (its window, results tabs, clones, restarts and
plugin reloads, as the tab rig measured them), and the REAL open route
around the press: matches -> pdfpane.open_at -> viewer.open_pdf ->
_open_pdf -> window.new_file. Only these are faked:

  * `new_file` in a window set to open PDFs makes a PDF tab, placed as
    the tab rig measured it (RT1 A8, A10: with ADD_TO_SELECTION it joins
    the focused sheet's group's selection, without it the selection
    collapses to it, A9), the keyboard in it;
  * Viewer.start, the load: a layout of the scene's pages and the claim of
    the file as it is then, delivered on the next tick (or held, to press
    during a load), then its on_ready -- as _loaded calls it;
  * pdfpane.unlock where a row needs the password prompt (Z17): it keeps
    the proceed it is given, which the row calls or never calls (escaped).

`viewer.open_pdf` and `viewer.file_state` are wrapped to count their calls,
never replaced.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 reopen_probe.py [ROW ...]
"""
import ast
import io
import contextlib
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import matches_probe as MP
import tab_probe as TP
from matches_probe import check, caret_tick, unwrap, field, settle
from tab_probe import TabScene, TabWindow, at_tab_row, ticks, restart
import PdfPane.core.viewer as V
import PdfPane.core.pdfpane as P
import PdfPane.core.findui as F
import PdfPane.core.matches as M
from PdfPane.core import declined, listing
from PdfPane.core.layout import Layout

listener = MP.listener
ROWS = []


def row(name):
    def register(function):
        def run():
            purge()
            function()
        ROWS.append((name, run))
        return function
    return register


def purge():
    """PDF tabs an earlier row closed or left, taken out of the harness's
    editor window (which lists every view made while it is valid, 15g):
    Sublime lists a closed tab nowhere, and find_view must not meet one."""
    listed = {id(unwrap(view)) for window in sublime._windows
              for view in window.views()}
    for view in list(sublime._made):
        if isinstance(view, MP.PdfTab) and id(view) not in listed:
            sublime._made.remove(view)


# ----------------------------------------------------------------------
# The fakes around the real open route
# ----------------------------------------------------------------------

class OpenedPdf(MP.PdfTab):
    """A PDF tab _open_pdf made with new_file."""

    def clone(self):
        return OpenedPdf(self.store)

    def get_status(self, key):
        return self._st.get(key, "")

    def set_name(self, name):
        self.tab_name = name

    def retarget(self, path):
        self.target = path


class ReopenWindow(TabWindow):
    """tab_probe's window; `pdf_mode` on, its new_file makes a PDF tab."""

    pdf_mode = False

    def project_data(self):
        return None                     # no project (boot_probe's window)

    def close_view(self, view):
        """tab_probe's close; and a closed PDF tab is listed by no window
        after it -- the harness's editor window lists every view it ever
        made while it is valid (15g), which would leave find_view finding
        a PDF Sublime has closed."""
        TabWindow.close_view(self, view)
        target = unwrap(view)
        if not isinstance(target, TP.FakeTab) and target in sublime._made:
            sublime._made.remove(target)

    def new_file(self, flags=0, syntax=""):
        if not self.pdf_mode:
            return TabWindow.new_file(self, flags, syntax)
        self.new_files.append(flags)
        view = OpenedPdf()
        focused = self.focused
        group = 0
        if focused is not None and not isinstance(focused, MP.FakePanel):
            group = max(0, self.get_view_index(focused)[0])
        self.add(view, group, select=False)
        if flags & sublime.ADD_TO_SELECTION:
            self.selected[group].add(view.id())          # RT1 A8, A10
        else:
            self.selected[group] = {view.id()}           # A9
        self._focus_to(view)
        return sublime.fresh(view)


class Opens:
    """The real open route with the load faked (see the docstring). `hold`:
    loads wait for release(); `before_claim`: a function run on the
    Viewer just before its load claims the file (Z4)."""

    def __init__(self, s, windows=(), hold=False):
        self.s = s
        self.windows = [s.window] + list(windows)
        self.hold = hold
        self.held = []
        self.viewers = []
        self.calls = []             # viewer.open_pdf's, as asked
        self.stats = 0              # viewer.file_state's
        self.before_claim = None
        self.anchors = {}           # Viewer -> where its load left it
        # `partial`: the view's layout_extent at the load's on_ready is this
        # many px only, as Sublime's for a long PDF (rig R-1); complete()
        # lays the rest out.
        self.partial = None
        self.full = {}              # Viewer -> its whole extent

    def __enter__(self):
        purge()
        self.real = (V.Viewer.start, V._backend, V.open_pdf, V.file_state)
        opens = self
        real_open, real_state = V.open_pdf, V.file_state

        def start(viewer, on_ready=None, on_error=None, carried=None):
            opens.viewers.append(viewer)

            def load():
                if not viewer.view.is_valid():
                    return
                n = opens.s.v.n_pages() if opens.s.v.layout else 12
                viewer.layout = Layout([MP.Box() for _ in range(n)],
                                       chrome=24.0)
                viewer.layout.set_width(800)
                viewer.width = 800
                whole = (800.0, viewer.layout.total_height())
                opens.full[viewer] = whole
                unwrap(viewer.view).extent = whole if opens.partial is None \
                    else (800.0, float(opens.partial))
                viewer.write_buffer()
                if opens.before_claim is not None:
                    opens.before_claim(viewer)
                viewer._claim(os.stat(viewer.path))
                viewer.tab_place.goto(1, remember=False)
                opens.anchors[viewer] = viewer.tab_place.reader_anchor()
                if on_ready:
                    on_ready()
            if opens.hold:
                opens.held.append(load)
            else:
                sublime.set_timeout(load, 0)

        def open_pdf(window, path, transient=False, on_ready=None,
                     password=None, add_to_selection=False):
            opens.calls.append({"window": window, "path": path,
                                "on_ready": on_ready, "password": password,
                                "add": add_to_selection,
                                "transient": transient})
            return real_open(window, path, transient, on_ready, password,
                             add_to_selection)

        def file_state(path):
            opens.stats += 1
            return real_state(path)
        V.Viewer.start = start
        V._backend = self.s.backend
        V.open_pdf = open_pdf
        V.file_state = file_state
        for window in self.windows:
            window.pdf_mode = True
        return self

    def complete(self):
        """Sublime has laid every partly laid-out view out whole."""
        for viewer, whole in self.full.items():
            unwrap(viewer.view).extent = whole

    def release(self):
        held, self.held = self.held, []
        for load in held:
            load()
        sublime.drain()

    def __exit__(self, *exc):
        (V.Viewer.start, V._backend, V.open_pdf, V.file_state) = self.real
        for window in self.windows:
            window.pdf_mode = False
        for viewer in self.viewers:
            MP.done_closing(viewer)
            for window in self.windows:
                window.remove(unwrap(viewer.view))
        purge()
        return False


def closed_scene(**kw):
    """A results tab of a finished Find All, its PDF closed: frozen
    `closed`, its rows kept."""
    purge()
    kw.setdefault("window", ReopenWindow())
    s = TabScene(**kw)
    lst, tab = s.lst(), s.tab()
    s.window.close_view(s.view)
    sublime.drain()
    return s, lst, tab


def press(view, index):
    """The caret onto row `index` of `view` and Enter."""
    unwrap(view).press(index + M.List.FIRST_ROW_LINE)
    caret_tick()
    P.PdfPaneMatchesFollowCommand(view).run(None)


def pdf_of(path, window=None):
    """(view, Viewer) of the tab showing `path`, or Nones."""
    found = V.find_view(window, path)
    return (found, V.viewer_of(found)) if found is not None else (None, None)


def band(viewer, lst, index):
    """Is `viewer`'s Find All band row `index` of `lst`, its own token's?"""
    r = lst.rows[index]
    return viewer is not None and viewer._previewed == (
        lst.token, r.page, r.width_pt, r.rects)


def scrolled_to(viewer, view, lst, index):
    """Did the landing scroll to the row's match: a second scroll to it
    (the preview's own) moves nothing."""
    place = viewer.place(view)
    at = view.viewport_position()
    was = viewer._previewed
    viewer.preview_hit(place, "probe", lst.rows[index])
    again = view.viewport_position()
    viewer._previewed = was
    return at == again and lst.rows[index].page > 0 and at[1] > 0


def find_line(view):
    return unwrap(view)._st.get("pdfpane_find", "")


def labels_in(view):
    """{key: [text, ...]} of the page-label underline keys in `view`."""
    raw = unwrap(view)
    return {key: [raw.text[a:b] for a, b in spans]
            for key, spans in raw.regions.items()
            if key.startswith(M.LABEL_PREFIX) and spans}


LINE_CLOSED = ("PdfPane: this list is frozen -- fake doc.pdf was closed, and "
               "its matches were not kept across %s -- open the PDF and Find "
               "All again")


# ----------------------------------------------------------------------
# The rows: the reopen (4.5.4)
# ----------------------------------------------------------------------

@row("Z1")
def _():
    """A tab frozen because its PDF was closed, the file unchanged: Enter,
    keypad Enter and a double-click off a link each open the PDF in the
    tab's window through open_at (viewer.open_pdf records it), and on_ready
    lands on the row's page and match -- the band its token's with the
    row's rects, scrolled there -- the PDF has the keyboard, the tab stays
    frozen. Revert: today's frozen refusal."""
    s, lst, tab = closed_scene()
    try:
        name, text = tab.name(), tab.text
        with Opens(s) as opens:
            gestures = []
            for index, how in ((1, "enter"), (4, "keypad"), (6, "double")):
                tab.press(index + M.List.FIRST_ROW_LINE)
                caret_tick()
                if how == "double":
                    point = tab.text_point(index + M.List.FIRST_ROW_LINE, 30)
                    answer = MP.double_click(tab, point)
                else:
                    key = "enter" if how == "enter" else "keypad_enter"
                    answer = MP.keys(tab, key)
                    if answer[0] == "pdf_pane_matches_follow":
                        P.PdfPaneMatchesFollowCommand(tab).run(None)
                calls = list(opens.calls)
                sublime.drain()
                view, viewer = pdf_of(lst.identity.path)
                gestures.append(how)
                check("Z1 %s: the PDF opened in the tab's window, through "
                      "open_at" % how,
                      answer is not None and answer[0] ==
                      "pdf_pane_matches_follow" and len(calls) == 1
                      and calls[0]["window"] is s.window
                      and calls[0]["add"] is True and view is not None
                      and view.window() is s.window, repr((answer, calls)))
                check("Z1 %s: landed on the row's page and match" % how,
                      band(viewer, lst, index)
                      and scrolled_to(viewer, view, lst, index),
                      repr(viewer._previewed if viewer else None))
                check("Z1 %s: the PDF has the keyboard; the tab still frozen"
                      % how, s.window.focused is unwrap(view)
                      and lst.frozen["cause"] == "closed"
                      and tab.name() == name and tab.text == text,
                      repr(tab.name()))
                del opens.calls[:]
                s.window.close_view(view)
                sublime.drain()
    finally:
        s.close()


@row("Z2")
def _():
    """The PDF already open, in this window or another: no second open. Its
    claim the list's -> the landing there. Its claim another: one stat;
    the disk the list's -> `the open … is not the version this list read
    -- reload it, or Find All again`; the disk another -> `… changed since
    this list read it -- Find All again`; no landing either way. Revert:
    the disk tested alone."""
    s, lst, tab = closed_scene()
    other = ReopenWindow()
    try:
        path = lst.identity.path
        with Opens(s, windows=[other]) as opens:
            # Open in the other window, as he would.
            V._open_pdf(other, path, False, None)
            sublime.drain()
            view, viewer = pdf_of(path)
            files = len(s.window.new_files) + len(other.new_files)
            press(tab, 2)
            sublime.drain()
            check("Z2 open in another window: no second open, the landing "
                  "there", band(viewer, lst, 2) and view.window() is other
                  and len(s.window.new_files) + len(other.new_files) == files
                  and pdf_of(path, s.window)[0].id() == view.id(),
                  repr(viewer._previewed))
            # The open tab shows another version, the disk the list's.
            claim = viewer.claim
            viewer.version = (viewer.version[0] + 1,
                              (claim[0] + 7, claim[1]))
            viewer._previewed = None
            mark, stats = len(s.window.messages), opens.stats
            press(tab, 3)
            sublime.drain()
            check("Z2 the open tab another version, the disk the list's: "
                  "reload it", s.window.messages[mark:] == [
                      "PdfPane: the open fake doc.pdf is not the version "
                      "this list read -- reload it, or Find All again"]
                  and viewer._previewed is None and opens.stats == stats + 1,
                  repr(s.window.messages[mark:]))
            # And the disk moved on too.
            st = os.stat(path)
            os.utime(path, ns=(st.st_mtime_ns + 60 * 10 ** 9,) * 2)
            mark = len(s.window.messages)
            press(tab, 3)
            sublime.drain()
            check("Z2 the open tab and the disk both another: Find All "
                  "again", s.window.messages[mark:] == [
                      "PdfPane: fake doc.pdf changed since this list read "
                      "it -- Find All again"] and viewer._previewed is None,
                  repr(s.window.messages[mark:]))
            os.utime(path, ns=(st.st_mtime_ns,) * 2)
    finally:
        s.close()


@row("Z3")
def _():
    """The file changed on disk after the close, no PDF open: `… changed on
    disk since this list read it -- open it and Find All again`, nothing
    opens; the file gone: `… is no longer at <path>`. Revert: no test."""
    s, lst, tab = closed_scene()
    try:
        path = lst.identity.path
        st = os.stat(path)
        with Opens(s) as opens:
            os.utime(path, ns=(st.st_mtime_ns + 60 * 10 ** 9,) * 2)
            mark = len(s.window.messages)
            press(tab, 1)
            sublime.drain()
            check("Z3 changed on disk: the line, nothing opens",
                  s.window.messages[mark:] == [
                      "PdfPane: fake doc.pdf changed on disk since this list "
                      "read it -- open it and Find All again"]
                  and opens.calls == [] and pdf_of(path)[0] is None,
                  repr(s.window.messages[mark:]))
            os.utime(path, ns=(st.st_mtime_ns,) * 2)
            moved = path + ".away"
            os.rename(path, moved)
            try:
                mark = len(s.window.messages)
                press(tab, 1)
                sublime.drain()
            finally:
                os.rename(moved, path)
            check("Z3 the file gone: no longer at its path, nothing opens",
                  s.window.messages[mark:] == [
                      "PdfPane: fake doc.pdf is no longer at %s" % path]
                  and opens.calls == [], repr(s.window.messages[mark:]))
    finally:
        s.close()


@row("Z4")
def _():
    """The file changed between the press's test and the open's read:
    on_ready's second test refuses -- `… changed on disk while it was
    opening -- the match is not marked` -- the PDF stays where it opened,
    and never the `reload it` line. Revert: one test only."""
    s, lst, tab = closed_scene()
    try:
        path = lst.identity.path
        st = os.stat(path)
        with Opens(s) as opens:
            opens.before_claim = lambda viewer: os.utime(
                path, ns=(st.st_mtime_ns + 60 * 10 ** 9,) * 2)
            mark = len(s.window.messages)
            press(tab, 5)
            sublime.drain()
            view, viewer = pdf_of(path)
            said = s.window.messages[mark:]
            check("Z4 the read's version another: the line, no band",
                  view is not None and viewer._previewed is None
                  and said[-1] == "PdfPane: fake doc.pdf changed on disk "
                  "while it was opening -- the match is not marked"
                  and not any("reload it" in line for line in said),
                  repr(said))
        os.utime(path, ns=(st.st_mtime_ns,) * 2)
    finally:
        s.close()


@row("RV-unopened")
def _():
    """Reviewer's: the PDF's tab stays open but its Viewer closes with
    UNOPENED (_kept's route): frozen 'could not be opened', rows kept; a
    follow brings that tab (open_at with no landing) and names no 'closed';
    after a restart Enter names the true cause, not 'was closed'."""
    s = TabScene(window=ReopenWindow())
    try:
        lst, tab = s.lst(), s.tab()
        V.VIEWERS.pop(s.view.id(), None)
        s.v.close(gone=listing.UNOPENED)
        s.view.set_status("pdfpane_err", "PdfPane: could not open fake "
                          "doc.pdf -- see the console; PdfPane: Reload tries "
                          "again")
        sublime.drain()
        foot = lst._foot_text()
        check("RV-unopened frozen with its cause, rows kept",
              lst.frozen is not None and lst.frozen["cause"] == "unopened"
              and bool(lst.rows) and "was closed" not in foot
              and "could not be opened" in foot, foot)
        with Opens(s) as opens:
            press(tab, 1)
            sublime.drain()
            check("RV-unopened a follow brings the open tab, no landing",
                  len(opens.calls) == 1 and lst.pending is None,
                  repr(opens.calls))
        restart([tab])
        sublime.drain()
        again = M._TABS.get(tab.buffer_id())
        press(tab, 1)
        sublime.drain()
        line = tab._st.get(M.TAB_STATUS)
        check("RV-unopened after a restart: the true cause named",
              line == "PdfPane: this list is frozen -- fake doc.pdf could "
              "not be opened, and its matches were not kept across the "
              "restart -- open the PDF and Find All again", repr(line))
    finally:
        s.close()


@row("Z5")
def _():
    """Tabs with no row data, or frozen by another cause, refuse with their
    cause's true line and open nothing: a closed-frozen tab after a
    restart names it; `changed`, `restart` and `lost` say their way on.
    Revert: a follow from the label's page alone."""
    s, lst, tab = closed_scene()
    try:
        with Opens(s) as opens:
            restart([tab])
            sublime.drain()
            again = M._TABS.get(tab.buffer_id())
            press(tab, 1)
            sublime.drain()
            check("Z5 closed, after a restart: the restart named, nothing "
                  "opens", again.rows == [] and tab._st.get(M.TAB_STATUS) ==
                  LINE_CLOSED % "the restart" and opens.calls == [],
                  repr(tab._st.get(M.TAB_STATUS)))
    finally:
        s.close()
    for cause, line in (
            (M.FROZE_CHANGED, "Find All lists the current version"),
            (M.FROZE_RESTART, "Find All lists it again"),
            (M.FROZE_LOST, "Find All lists it again")):
        s = TabScene(window=ReopenWindow())
        try:
            lst, tab = s.lst(), s.tab()
            with Opens(s) as opens:
                lst.freeze(cause)
                s.window.close_view(s.view)
                sublime.drain()
                press(tab, 1)
                sublime.drain()
                check("Z5 frozen %s: its own line, nothing opens" % cause,
                      tab._st.get(M.TAB_STATUS) == "PdfPane: this list is "
                      "frozen -- " + line and opens.calls == []
                      and lst.rows == [],
                      repr(tab._st.get(M.TAB_STATUS)))
        finally:
            s.close()


@row("Z6")
def _():
    """The row data is kept at a closed freeze and dropped at every other.
    Revert: dropped at the closed one (Z1 then fails too)."""
    s, lst, tab = closed_scene()
    try:
        check("Z6 a closed freeze keeps the rows (page, ordinal, width, "
              "rects)", len(lst.rows) == lst.n_rows > 0
              and all(r.rects and r.width_pt for r in lst.rows),
              "%d/%d" % (len(lst.rows), lst.n_rows))
    finally:
        s.close()
    s = TabScene(window=ReopenWindow())
    try:
        lst = s.lst()
        MP.new_version(s.v)
        s.v._lists_reclaimed()
        sublime.drain()
        check("Z6 a changed freeze drops them", lst.frozen["cause"] ==
              "changed" and lst.rows == [] and lst.n_rows > 0, "")
    finally:
        s.close()


@row("Z7")
def _():
    """Back after the landing returns to where the PDF opened (or was).
    Revert: no push_history."""
    s, lst, tab = closed_scene()
    try:
        with Opens(s) as opens:
            press(tab, 6)
            sublime.drain()
            view, viewer = pdf_of(lst.identity.path)
            place = viewer.place(view)
            check("Z7 Back holds where it opened",
                  band(viewer, lst, 6) and place.back
                  and place.back[-1] == opens.anchors[viewer],
                  repr((place.back[-1:], opens.anchors.get(viewer))))
            press(tab, 1)
            sublime.drain()
            check("Z7 a second landing pushes where it was",
                  band(viewer, lst, 1) and len(place.back) == 2, "")
    finally:
        s.close()


@row("Z8")
def _():
    """A pending follow (R3): a second press while this list's own open
    still loads replaces the pending row, says `opening … at p. M…` again,
    opens nothing more, and the one landing is the second row's; a
    callback whose token is not the pending one does nothing; the tab
    closed before on_ready: no landing, no exception. Reverts: a list of
    pendings; the not-ready drop; no token."""
    s, lst, tab = closed_scene()
    try:
        path = lst.identity.path
        with Opens(s, hold=True) as opens:
            press(tab, 1)
            sublime.drain()
            view, viewer = pdf_of(path)
            first = lst.pending
            mark = len(s.window.messages)
            s.window.focus_view(tab)
            press(tab, 5)
            sublime.drain()
            row5 = lst.rows[5].page + 1
            check("Z8 a press during our own load: the row replaced, said "
                  "again, nothing opened", len(opens.calls) == 1
                  and lst.pending is not None and lst.pending[0] == first[0]
                  and lst.pending[1] is lst.rows[5]
                  and s.window.messages[mark:] == [
                      "PdfPane: opening fake doc.pdf at p. %d…" % row5],
                  repr(s.window.messages[mark:]))
            before = lst.pending
            lst._reopened(first[0] + 99)
            check("Z8 a callback of another token does nothing",
                  lst.pending is before and viewer._previewed is None, "")
            opens.release()
            check("Z8 one landing, on the second row; the keyboard back in "
                  "the PDF he had left for the tab", band(viewer, lst, 5)
                  and lst.pending is None
                  and s.window.focused is unwrap(view),
                  repr(viewer._previewed))
            s.window.close_view(view)
            sublime.drain()
            press(tab, 2)
            sublime.drain()
            view2, viewer2 = pdf_of(path)
            s.window.close_view(tab)
            sublime.drain()
            raised = []
            try:
                opens.release()
            except Exception as e:
                raised.append(e)
            check("Z8 the tab closed before on_ready: no landing, no "
                  "exception", viewer2 is not None
                  and viewer2._previewed is None and raised == []
                  and lst.pending is None, repr(raised))
    finally:
        s.close()


@row("Z9")
def _():
    """A Split View clone of the frozen tab: a follow from the clone's
    caret opens its own row. Revert: the original's caret."""
    s, lst, tab = closed_scene()
    try:
        clone = s.window.split_view(tab)
        tab.press(0 + M.List.FIRST_ROW_LINE)
        with Opens(s) as opens:
            press(clone, 4)
            sublime.drain()
            view, viewer = pdf_of(lst.identity.path)
            check("Z9 the clone's own row", band(viewer, lst, 4),
                  repr(viewer._previewed if viewer else None))
    finally:
        s.close()


@row("Z10")
def _():
    """Two frozen tabs on one closed file: the first follow opens it, the
    second finds it open and lands; each band is its own token's; nothing
    opens twice. Revert: a second open without find_view."""
    s = TabScene(window=ReopenWindow())
    try:
        first, first_tab = s.lst(), s.tab()
        field(s.window, "hay")
        s.focus(s.view)
        s.find_all("hay")
        second, second_tab = s.lst(), s.tab()
        field(s.window, "needle")
        s.window.close_view(s.view)
        sublime.drain()
        with Opens(s) as opens:
            press(first_tab, 1)
            sublime.drain()
            view, viewer = pdf_of(first.identity.path)
            one = band(viewer, first, 1)
            press(second_tab, 0)
            sublime.drain()
            check("Z10 two tabs, one open, each band its token's",
                  first is not second and one and band(viewer, second, 0)
                  and s.window.new_files[-1] & sublime.ADD_TO_SELECTION
                  and len([v for v in s.window.views()
                           if isinstance(unwrap(v), OpenedPdf)]) == 1,
                  repr(viewer._previewed))
    finally:
        field(s.window, "needle")
        s.close()


@row("Z11")
def _():
    """An open PDF tab with no layout (F2, R6). Loading, no pending of this
    list: `… is not ready yet`, nothing tested or opened, nothing owed.
    Locked: through open_at with no callback, focused, asked
    (`_explicit`). Kept with its error: its own line. on_ready with no
    laid-out Viewer: the not-ready line. Reverts: the None claim compared;
    `not ready yet` for every unloaded tab."""
    s, lst, tab = closed_scene()
    try:
        path = lst.identity.path
        with Opens(s, hold=True) as opens:
            V._open_pdf(s.window, path, False, None)     # he opens it
            view, viewer = pdf_of(path)
            s.window.focus_view(tab)
            mark, stats, calls = len(s.window.messages), opens.stats, \
                len(opens.calls)
            press(tab, 1)
            sublime.drain()
            check("Z11 loading, his open: not ready yet, nothing owed",
                  s.window.messages[mark:] == [
                      "PdfPane: fake doc.pdf is not ready yet"]
                  and opens.stats == stats and len(opens.calls) == calls
                  and lst.pending is None, repr(s.window.messages[mark:]))
            # Locked (the tab's own pdfpane_err, its Viewer dropped as
            # _kept drops it), not in front.
            V.VIEWERS.pop(view.id(), None)
            unwrap(view).set_status("pdfpane_err",
                                    "PdfPane: fake doc.pdf needs a password")
            V._locked.add(view.id())
            asked, at = [], []
            real_explicit, real_open_at = P._explicit, P.open_at
            P._explicit = lambda v: asked.append(v.id())
            P.open_at = lambda *a, **k: at.append((a, k)) or \
                real_open_at(*a, **k)
            told = []
            real_status = sublime.status_message
            sublime.status_message = lambda text: told.append(text)
            try:
                s.window.focus_view(tab)
                # A landing owed from before (the review's X2): dropped.
                lst.pending = (40, lst.rows[0], s.window)
                press(tab, 2)
                sublime.drain()
            finally:
                P._explicit, P.open_at = real_explicit, real_open_at
                sublime.status_message = real_status
                V._locked.discard(view.id())
            check("Z11 locked: open_at without a callback, focused, asked, "
                  "a landing owed dropped",
                  len(at) == 1 and at[0][1].get("on_ready") is None
                  and not at[0][1].get("add_to_selection")
                  and asked == [view.id()]
                  and s.window.focused is unwrap(view)
                  and lst.pending is None, repr(at))
            unwrap(view).set_status("pdfpane_err", "PdfPane: fake doc.pdf "
                                    "could not be read: damaged")
            told = []
            sublime.status_message = lambda text: told.append(text)
            try:
                s.window.focus_view(tab)
                press(tab, 3)
                sublime.drain()
            finally:
                sublime.status_message = real_status
            check("Z11 kept with its error: its own line",
                  told[-1:] == ["PdfPane: fake doc.pdf could not be read: "
                                "damaged"] and lst.pending is None, repr(told))
            unwrap(view).erase_status("pdfpane_err")
            V.VIEWERS[view.id()] = viewer
            # on_ready with no laid-out Viewer.
            lst.pending = (41, lst.rows[1], s.window)
            mark = len(s.window.messages)
            lst._reopened(41)
            check("Z11 on_ready with no layout: the not-ready line",
                  s.window.messages[mark:][-1:] == [
                      "PdfPane: fake doc.pdf is not ready yet"]
                  and viewer._previewed is None,
                  repr(s.window.messages[mark:]))
            opens.release()
    finally:
        s.close()


@row("Z12")
def _():
    """A reopen into a Viewer with no find session: its own line,
    `PdfPane: "needle" (the list) -- page N`, never `the search was
    cleared`. Revert: follow_hit's line kept."""
    s, lst, tab = closed_scene()
    try:
        with Opens(s):
            press(tab, 3)
            sublime.drain()
            view, viewer = pdf_of(lst.identity.path)
            line = find_line(view)
            check("Z12 no session: the list's own line", viewer.search is None
                  and line == 'PdfPane: "needle" (the list) -- page %d'
                  % (lst.rows[3].page + 1), repr(line))
    finally:
        s.close()


@row("Z13")
def _():
    """A closed-frozen tab restored after a restart, after any plugin
    reload, or by a project switch (a new view with on_load, RT2) names the
    route that lost its rows. Revert: the stored cause alone."""
    for route in ("restart", "reload"):
        s, lst, tab = closed_scene()
        try:
            if route == "restart":
                restart([tab])
            else:
                data = V._require_plain(M.carry_out(), "matches")
                M.shutdown()
                V.sublime_plugin.__dict__[V.STARTED] = True
                M.carry_in(json.loads(json.dumps(data)))
            sublime.drain()
            again = M._TABS.get(tab.buffer_id())
            press(tab, 1)
            want = LINE_CLOSED % ("the restart" if route == "restart"
                                  else "the plugin reload")
            check("Z13 after a %s: the route named" % route,
                  again is not None and again is not lst and again.rows == []
                  and tab._st.get(M.TAB_STATUS) == want,
                  repr(tab._st.get(M.TAB_STATUS)))
        finally:
            s.close()
    s, lst, tab = closed_scene()
    try:
        fresh = TP.FakeTab()
        fresh.store.text = tab.text
        for key in (M.SETTING, M.TAB_SETTING, M.SOURCES_SETTING,
                    M.STATE_SETTING):
            fresh.settings().set(key, tab.settings().get(key))
        s.window.add(fresh)
        listener.on_activated(sublime.fresh(fresh))
        listener.on_load(sublime.fresh(fresh))
        switched = M._TABS.get(fresh.buffer_id())
        press(fresh, 1)
        check("Z13 a project switch: the route named",
              switched is not None and switched.rows == []
              and switched.frozen["cause"] == "closed"
              and fresh._st.get(M.TAB_STATUS) == "PdfPane: this list is "
              "frozen -- fake doc.pdf was closed, and its matches were not "
              "kept when this tab was reopened -- open the PDF and Find All "
              "again", repr(fresh._st.get(M.TAB_STATUS)))
    finally:
        s.close()


@row("Z14")
def _():
    """`opening <name> at p. N…` is a transient of kind `opening` in the
    pressing window, no status key; on_ready takes it down first in every
    outcome, so the bar never shows it beside the landing, and the
    not-ready line replaces it. Reverts: a tab status key; no clear in
    on_ready."""
    s, lst, tab = closed_scene()
    try:
        with Opens(s, hold=True) as opens:
            mark = len(s.window.messages)
            press(tab, 2)
            sublime.drain()
            page = lst.rows[2].page + 1
            standing = M._TRANSIENTS.get(s.window.id())
            keys = {k: v for view in s.window.views()
                    for k, v in unwrap(view)._st.items()
                    if "opening" in str(v)}
            check("Z14 a transient of kind opening, no status key",
                  s.window.messages[mark:] == [
                      "PdfPane: opening fake doc.pdf at p. %d…" % page]
                  and standing is not None and standing[0] == M.OPENING
                  and keys == {}, repr((standing, keys)))
            opens.release()
            view, viewer = pdf_of(lst.identity.path)
            check("Z14 landed: `opening …` taken down first, the landing's "
                  "line on the PDF", band(viewer, lst, 2)
                  and s.window.bar == "" and "opening" not in find_line(view),
                  repr(s.window.messages[mark:]))
            # A tab still loading (#6, idle-lazy AS-11): the open's ending
            # waits for its landing -- `opening …` stands, no "not ready
            # yet" -- and the landing takes it down and lands the row.
            press(tab, 3)
            layout, viewer.layout = viewer.layout, None     # loading
            mark = len(s.window.messages)
            sublime.drain()
            waiting = list(getattr(viewer, "_landing_waiters", []))
            check("Z14 a tab still loading: the open waits for its landing, "
                  "`opening …` standing",
                  s.window.messages[mark:] == [] and len(waiting) == 1
                  and M._TRANSIENTS.get(s.window.id()) is not None
                  and M._TRANSIENTS[s.window.id()][0] == M.OPENING,
                  repr((s.window.messages[mark:], len(waiting))))
            viewer.layout = layout      # the landing (_loaded's end)
            viewer._landing_waiters = []
            for posted in waiting:
                sublime.set_timeout(posted, 0)
            sublime.drain()
            check("Z14 ... then landed: `opening …` taken down, the row's "
                  "band", band(viewer, lst, 3) and s.window.bar == "",
                  repr(s.window.messages[mark:]))
    finally:
        s.close()


@row("Z15")
def _():
    """One table, one line each (R1), and the stat only on a press whose
    open tab differs: a press that lands in an open tab stats nothing; one
    with no tab stats once. Revert: a stat on every press."""
    s, lst, tab = closed_scene()
    try:
        with Opens(s) as opens:
            stats = opens.stats
            press(tab, 1)
            sublime.drain()
            no_tab = opens.stats - stats
            view, viewer = pdf_of(lst.identity.path)
            stats = opens.stats
            press(tab, 2)
            sublime.drain()
            check("Z15 no tab: one stat; an open tab of the version: none",
                  no_tab == 1 and opens.stats == stats
                  and band(viewer, lst, 2), "%d %d" % (no_tab,
                                                       opens.stats - stats))
    finally:
        s.close()


@row("Z16")
def _():
    """The ninth mover (F9, R7, R8): reopen, highlight, Ctrl+S -- our own
    text-free save -- moves every closed-frozen list of that PDF whose
    claim was the one before the save (mirror and slot), and a row still
    lands; `built` stays; a list of another claim is untouched. A FreeText
    save (the text not kept) moves none: the next press says it changed
    (the review's X1). Save As: the lists of the TARGET path. A mover
    raising on one list: the claim's own tail ran, the others moved, one
    console line. A list naming the PDF by another spelling of it
    (names_the_pdf "same file") moves too (the review's X11). Reverts: no
    mover; the mover without its text_kept condition; keyed on the source
    path; one shared try; an exact spelling only."""
    s = TabScene(window=ReopenWindow())
    try:
        a, a_tab = s.lst(), s.tab()
        field(s.window, "hay")
        s.focus(s.view)
        s.find_all("hay")
        b, b_tab = s.lst(), s.tab()
        field(s.window, "needle")
        s.window.close_view(s.view)
        sublime.drain()
        path = a.identity.path
        st = os.stat(path)
        # b read another version (its claim not the one the save moves).
        b.move_identity(claim=(1, 2))
        with Opens(s) as opens:
            press(a_tab, 1)
            sublime.drain()
            view, viewer = pdf_of(path)
            before, built = viewer.claim, a.identity.built
            with open(path, "ab") as f:
                f.write(b"% his highlight\n")
            viewer.stat(by_save=True, text_kept=True)
            mirror = a_tab.settings().get(M.STATE_SETTING)["identity"]
            check("Z16 our own save: the list moved, mirror and slot; "
                  "built kept; another claim untouched",
                  a.identity.claim == viewer.claim != before
                  and mirror["claim"] == [str(n) for n in viewer.claim]
                  and a.identity.built == built
                  and b.identity.claim == (1, 2),
                  repr((a.identity.claim, viewer.claim)))
            viewer._previewed = None
            press(a_tab, 4)
            sublime.drain()
            check("Z16 a row still lands after the save", band(viewer, a, 4),
                  repr(viewer._previewed))
            # A FreeText save: the page's text is not the list's any more.
            before = viewer.claim
            with open(path, "ab") as f:
                f.write(b"% a FreeText\n")
            viewer.stat(by_save=True, text_kept=False)
            viewer._previewed = None
            mark = len(s.window.messages)
            press(a_tab, 3)
            sublime.drain()
            check("Z16 a FreeText save moves no frozen list; the next press "
                  "says it changed", a.identity.claim == before !=
                  viewer.claim and viewer._previewed is None
                  and s.window.messages[mark:] == [
                      "PdfPane: fake doc.pdf changed since this list read "
                      "it -- Find All again"],
                  repr((a.identity.claim, s.window.messages[mark:])))
            a.move_identity(claim=viewer.claim)
            # Save As: the target's lists are the ones tested.
            target = os.path.join(os.path.dirname(path), "copy doc.pdf")
            with open(target, "wb") as f:
                f.write(open(path, "rb").read())
            b.move_identity(path=target, claim=viewer.claim)
            pre = viewer.claim
            viewer.set_path(target)
            viewer.stat(by_save=True, text_kept=True)
            check("Z16 Save As: the target's list moved, the source's not",
                  b.identity.claim == viewer.claim != pre
                  and a.identity.claim == pre,
                  repr((a.identity.claim, b.identity.claim, viewer.claim)))
            # A raise on one list.
            viewer.set_path(path)
            viewer.stat()
            a.move_identity(claim=viewer.claim)
            b.move_identity(path=path, claim=viewer.claim)
            pre = viewer.claim
            real = M.TabList.move_identity

            def raising(self, **changes):
                if self is a:
                    raise RuntimeError("the fake raises")
                return real(self, **changes)
            M.TabList.move_identity = raising
            out = io.StringIO()
            try:
                with open(path, "ab") as f:
                    f.write(b"% another\n")
                viewer.view.settings().erase("pdf_pane_identity")
                with contextlib.redirect_stdout(out):
                    viewer.stat(by_save=True, text_kept=True)
            finally:
                M.TabList.move_identity = real
            lines = [l for l in out.getvalue().splitlines() if l.strip()]
            check("Z16 a raise on one list: the claim's tail ran, the other "
                  "moved, one console line",
                  viewer.view.settings().get("pdf_pane_identity")
                  and viewer.reading_state() is None
                  and b.identity.claim == viewer.claim != pre
                  and a.identity.claim == pre and len(lines) == 1,
                  repr(lines))
            # Another spelling of the PDF's path, which names_the_pdf takes
            # for it ("same file": a case-folding filesystem's answer).
            other = os.path.join(os.path.dirname(path), "Fake Doc.pdf")
            b.move_identity(path=other, claim=viewer.claim)
            pre = viewer.claim
            real_names = V.savenet.names_the_pdf

            def names(name, pdf, *args, **kw):
                if name == other and pdf == path:
                    return "same file"
                return real_names(name, pdf, *args, **kw)
            V.savenet.names_the_pdf = names
            try:
                with open(path, "ab") as f:
                    f.write(b"% once more\n")
                viewer.stat(by_save=True, text_kept=True)
            finally:
                V.savenet.names_the_pdf = real_names
            check("Z16 a list naming the PDF by another spelling moves too",
                  b.identity.claim == viewer.claim != pre,
                  repr((b.identity.claim, viewer.claim)))
            os.remove(target)
        with open(path, "wb") as f:
            f.write(b"%PDF-1.4 the fake backend reads nothing here\n%%EOF\n")
        os.utime(path, ns=(st.st_mtime_ns,) * 2)
    finally:
        field(s.window, "needle")
        s.close()


@row("Z17")
def _():
    """A password-protected PDF: the follow goes through open_at, which
    asks BEFORE the open; after the password, the landing (the flag
    there too); an escaped prompt opens nothing. Revert: open_pdf
    directly."""
    s, lst, tab = closed_scene()
    asked = []
    real_unlock = P.unlock
    P.unlock = lambda window, path, proceed: asked.append(proceed)
    try:
        with Opens(s) as opens:
            press(tab, 2)
            sublime.drain()
            check("Z17 asked before any open", len(asked) == 1
                  and opens.calls == [], repr(opens.calls))
            asked.pop()("secret")
            sublime.drain()
            view, viewer = pdf_of(lst.identity.path)
            check("Z17 after the password: opened with it, the flag kept, "
                  "landed", opens.calls and opens.calls[0]["password"] ==
                  "secret" and opens.calls[0]["add"] is True
                  and s.window.new_files[-1] & sublime.ADD_TO_SELECTION
                  and band(viewer, lst, 2), repr(opens.calls))
            s.window.close_view(view)
            sublime.drain()
            del opens.calls[:]
            press(tab, 3)
            sublime.drain()
            asked.pop()         # escaped: proceed never called
            check("Z17 escaped: nothing opens", opens.calls == []
                  and pdf_of(lst.identity.path)[0] is None, "")
    finally:
        P.unlock = real_unlock
        s.close()


@row("Z18")
def _():
    """His `.tex | results` pair (click .tex, ctrl+click results), the PDF
    closed: the follow's new_file has ADD_TO_SELECTION and not TRANSIENT,
    the group shows `.tex | results | PDF`, the keyboard in the PDF, no
    select_sheets; a second follow keeps it. Revert: no flag."""
    s, lst, tab = closed_scene()
    try:
        tex = MP.PdfTab()
        tex.settings().set("syntax", "LaTeX")
        s.window.add(tex, 0, select=False)
        s.window.focus_view(tex)
        TP.ctrl_click(s, tab)
        s.window.focus_view(tab)
        with Opens(s) as opens:
            press(tab, 1)
            sublime.drain()
            view, viewer = pdf_of(lst.identity.path)
            flags = s.window.new_files[-1]
            selected = s.window.selected[0]
            check("Z18 the flag, a third pane, the keyboard in the PDF, no "
                  "select_sheets", flags & sublime.ADD_TO_SELECTION
                  and not flags & sublime.TRANSIENT
                  and selected == {tex.id(), tab.id(), view.id()}
                  and s.window.focused is unwrap(view)
                  and s.window.select_calls == [] and band(viewer, lst, 1),
                  "%r %r" % (flags, selected))
            press(tab, 2)
            sublime.drain()
            check("Z18 a second follow keeps the three",
                  s.window.selected[0] == {tex.id(), tab.id(), view.id()}
                  and s.window.focused is unwrap(view)
                  and band(viewer, lst, 2), repr(s.window.selected[0]))
    finally:
        s.close()


@row("Z19")
def _():
    """A Split View clone of the results tab in another window: the PDF
    opens in the clone's window. Revert: the tab's own window."""
    s, lst, tab = closed_scene()
    other = ReopenWindow()
    try:
        clone = tab.clone()
        other.add(clone, 0, select=True)
        other._focus_to(clone)
        with Opens(s, windows=[other]) as opens:
            press(clone, 3)
            sublime.drain()
            view, viewer = pdf_of(lst.identity.path)
            standing = M._TRANSIENTS.get(other.id())
            check("Z19 opened in the clone's window; its `opening …` taken "
                  "down there", opens.calls
                  and opens.calls[0]["window"] is other
                  and view.window() is other and band(viewer, lst, 3)
                  and (standing is None or standing[0] != M.OPENING)
                  and other.messages[-1:] == [""],
                  repr(([c["window"] for c in opens.calls], standing,
                        other.messages[-2:])))
    finally:
        s.close()


@row("Z20")
def _():
    """The frozen tab closed after a landing: the reopened PDF's band of
    its token goes (that Viewer found by path). Revert: through the dead
    pdf_view_id."""
    s, lst, tab = closed_scene()
    try:
        with Opens(s):
            press(tab, 3)
            sublime.drain()
            view, viewer = pdf_of(lst.identity.path)
            landed = band(viewer, lst, 3)
            s.window.close_view(tab)
            sublime.drain()
            check("Z20 the band goes with the tab", landed
                  and viewer._previewed is None, repr(viewer._previewed))
    finally:
        s.close()


@row("Z21")
def _():
    """A plugin reload with a closed-frozen tab holding rows: carry_out
    skips it; it comes back through restored() with no rows; Enter names
    the plugin reload; its setting keeps frozen, the cause and the facts;
    its labels underlined from the text, the older generation's planted key
    replaced. Revert: a partial carry."""
    s, lst, tab = closed_scene()
    try:
        # A label key a generation left in the view (regions survive).
        tab.add_regions(M.LABEL_PREFIX + "1",
                        [sublime.Region(tab.text.index("p. "),
                                        tab.text.index("p. ") + 4)])
        data = V._require_plain(M.carry_out(), "matches")
        M.shutdown()
        V.sublime_plugin.__dict__[V.STARTED] = True
        M.carry_in(json.loads(json.dumps(data)))
        sublime.drain()
        again = M._TABS.get(tab.buffer_id())
        state = tab.settings().get(M.STATE_SETTING)
        press(tab, 1)
        check("Z21 not carried; restored with no rows; the reload named; "
              "state kept; no label key",
              str(tab.buffer_id()) not in data["tabs"] and again is not None
              and again is not lst and again.rows == []
              and tab._st.get(M.TAB_STATUS) == LINE_CLOSED
              % "the plugin reload"
              and state["frozen"]["cause"] == "closed" and state["facts"]
              and underlined_all(tab)[0],
              repr((tab._st.get(M.TAB_STATUS), underlined_all(tab))))
    finally:
        s.close()


@row("Z22")
def _():
    """A landing in a Viewer WITH a find session: follow_line's own line
    stays, with its true tail `the find panel now searches "X"`; the own
    line is not written. Revert: the own line always."""
    s, lst, tab = closed_scene()
    try:
        with Opens(s):
            press(tab, 1)
            sublime.drain()
            view, viewer = pdf_of(lst.identity.path)
            viewer.start_search("hay")
            settle(viewer, lambda: viewer.search is not None, 5)
            press(tab, 4)
            sublime.drain()
            line = find_line(view)
            check("Z22 with a session: follow_line's true tail",
                  band(viewer, lst, 4) and line == listing.follow_line(
                      "needle", lst.rows[4].page, "hay"), repr(line))
    finally:
        s.close()


@row("Z23")
def _():
    """`_package.pdfpane` absent (a staged or stopped generation): a press
    posts nothing, owes nothing, raises nothing. Revert: an attribute
    lookup."""
    s, lst, tab = closed_scene()
    package = M._package
    real = package.pdfpane
    try:
        with Opens(s) as opens:
            lst.pending = (7, lst.rows[0], s.window)
            del package.pdfpane
            mark = len(s.window.messages)
            raised = []
            try:
                press(tab, 1)
                sublime.drain()
            except Exception as e:
                raised.append(e)
            check("Z23 nothing posted, nothing owed, no raise",
                  raised == [] and s.window.messages[mark:] == []
                  and lst.pending is None and opens.calls == [],
                  repr((raised, s.window.messages[mark:])))
    finally:
        package.pdfpane = real
        s.close()


@row("Z24")
def _():
    """The master-path pin: every other open reaches new_file with today's
    flags exactly (0, or TRANSIENT where asked), and a tab already open
    answers without one. Revert: the flag on by default."""
    s = TabScene(window=ReopenWindow())
    try:
        folder = os.path.dirname(s.v.path)
        paths = []
        for n in range(5):
            path = os.path.join(folder, "other %d.pdf" % n)
            with open(path, "wb") as f:
                f.write(b"%PDF-1.4 fake\n%%EOF\n")
            paths.append(path)
        with Opens(s):
            mark = len(s.window.new_files)
            V._open_pdf(s.window, paths[0], False, None)
            V.open_pdf(s.window, paths[1])
            sublime.drain()
            P.open_at(s.window, paths[2])
            sublime.drain()
            P.open_at(s.window, paths[3], page=2)
            sublime.drain()
            plain = s.window.new_files[mark:]
            P.open_at(s.window, paths[0], add_to_selection=True)
            sublime.drain()
            check("Z24 every other open: today's flags; an open tab, none",
                  plain == [0, 0, 0, 0] and s.window.new_files[mark:] == plain,
                  repr(s.window.new_files[mark:]))
            V._open_pdf(s.window, paths[4], True, None)
            sublime.drain()
            check("Z24 transient asked: TRANSIENT alone",
                  s.window.new_files[-1:] == [sublime.TRANSIENT],
                  repr(s.window.new_files[mark:]))
        for path in paths:
            os.remove(path)
    finally:
        s.close()


def polls(n=1, dt=0.12):
    """One tick of the editor's loop, as viewer._tick runs it: every
    Viewer's poll (the landing rule's settle lives there, posted), then
    the lists' tick posted after them while one is listing, then the UI
    queue."""
    for _ in range(n):
        CLOCK[0] += dt
        for viewer in list(V.VIEWERS.values()):
            viewer.last_stat = time.time() + 1e9
            viewer.poll()
        if M.listing_now():
            sublime.set_timeout(M.tick, 0)
        sublime.drain()


class _Clock(object):
    """time, with time() on CLOCK while a row runs the fake clock."""
    def __getattr__(self, name):
        return getattr(_time, name)

    def time(self):
        return CLOCK[0]


import time
import time as _time
CLOCK = [_time.time()]


def find_lines(viewer):
    """Every pdfpane_find line `viewer` writes from now on, in order: what
    the bar shows in turn, the passing ones too."""
    said = []
    real_say = viewer.say

    def say(key, text):
        if key == "pdfpane_find":
            said.append(text)
        return real_say(key, text)
    viewer.say = say
    return said


def landings(viewer, view):
    """Count the landings -- a follow_hit, or the preview_hit a landing with
    no search draws by -- and the y values the view is written to: one
    landing is one of them and one distinct y."""
    seen = {"follows": 0, "ys": []}
    real_follow, real_preview = viewer.follow_hit, viewer.preview_hit
    inside = []

    def follow_hit(*args, **kwargs):
        seen["follows"] += 1
        inside.append(1)
        try:
            return real_follow(*args, **kwargs)
        finally:
            inside.pop()

    def preview_hit(place, token, row):
        # A landing with no search draws through preview_hit itself; the
        # probe's own scrolled_to asks with the token "probe".
        if token != "probe" and not inside:
            seen["follows"] += 1
        return real_preview(place, token, row)
    viewer.follow_hit = follow_hit
    viewer.preview_hit = preview_hit
    raw = unwrap(view)
    real_set = raw.set_viewport_position

    def set_viewport_position(p, animate=True):
        seen["ys"].append(round(float(p[1]), 1))
        return real_set(p, animate)
    raw.set_viewport_position = set_viewport_position
    return seen


@row("Z25")
def _():
    """The rig's R-1 on the landing rule (fresh-open landings, design 3,
    3): a long PDF's view is laid out only in part at the load's on_ready,
    and a scroll then is clamped. The reopen's landing is the place's own:
    parked, `opening …` standing, no band, no line, no scroll; the
    Viewers' poll lands it at the first reading that qualifies, however
    long that takes (a 25 s tail, G-4), and then the band, the line and
    the keyboard (RC-1). A press in the wait opens again and replaces it
    (R3): one landing, the later row's, one jump. The PDF closed in the
    wait: nothing said (W4). A claim changed in the wait: master's 'changed
    on disk while it was opening' line, nothing marked. Reverts: the line
    at on_ready; the rows_valid guard off; master's `awaiting` beside the
    park (two jumps)."""
    s, lst, tab = closed_scene(needles={2: 1, 9: 1, 10: 1}, n_pages=12)
    try:
        with Opens(s) as opens:
            opens.partial = 300
            mark = len(s.window.messages)
            press(tab, 1)                       # p. 10
            sublime.drain()
            view, viewer = pdf_of(lst.identity.path)
            place = viewer.place(view)
            check("Z25' laid out in part at on_ready: parked, no band, no "
                  "line, no scroll, `opening …` standing",
                  viewer._previewed is None and place.owed is not None
                  and unwrap(view).y == 0.0
                  and s.window.messages[mark:][-1:] == [
                      "PdfPane: opening fake doc.pdf at p. %d…"
                      % (lst.rows[1].page + 1)]
                  and find_line(view) == "",
                  repr((viewer._previewed, s.window.messages[mark:])))
            polls(2)
            check("Z25' a poll before the layout: still waiting",
                  viewer._previewed is None and place.owed is not None, "")
            press(tab, 2)                       # p. 11, R3 while it waits
            sublime.drain()
            seen = landings(viewer, view)
            lines = find_lines(viewer)
            opens.complete()
            polls(2)
            row = lst.rows[2]
            check("Z25' the landing writes only its own line: never 'the "
                  "search was cleared' (the rig on 50c402a; attack v316 F3)",
                  lines == ['PdfPane: "needle" (the list) -- page %d'
                            % (lst.rows[2].page + 1)], repr(lines))
            check("Z25' laid out whole: one landing, the later row's, one "
                  "jump, on its page, its line, the keyboard",
                  band(viewer, lst, 2)
                  and scrolled_to(viewer, view, lst, 2)
                  and seen["follows"] == 1 and len(set(seen["ys"])) == 1
                  and lst.pending is None and place.owed is None
                  and find_line(view) == 'PdfPane: "needle" (the list) -- '
                  "page %d" % (row.page + 1)
                  and s.window.focused is unwrap(view),
                  repr((viewer._previewed, find_line(view), seen)))
            s.window.close_view(view)
            sublime.drain()
            press(tab, 0)
            sublime.drain()
            view2, viewer2 = pdf_of(lst.identity.path)
            waiting = viewer2.place(view2).owed is not None
            seen = landings(viewer2, view2)
            s.window.close_view(view2)
            sublime.drain()
            mark = len(s.window.messages)
            polls(2)
            said = s.window.messages[mark:]
            check("Z25' the PDF closed while it waits: nothing said, "
                  "nothing landed (W4)",
                  waiting and seen["follows"] == 0
                  and not any("not ready" in line for line in said)
                  and lst.pending is None, repr((said, seen)))
            press(tab, 1)
            sublime.drain()
            view3, viewer3 = pdf_of(lst.identity.path)
            viewer3._claim(os.stat(os.path.abspath(__file__)))
            mark = len(s.window.messages)
            opens.complete()
            polls(2)
            said = s.window.messages[mark:]
            check("Z25' a claim changed in the wait: 'changed on disk while "
                  "it was opening', nothing marked",
                  viewer3._previewed is None and find_line(view3) == ""
                  and said[-1:] == ["PdfPane: fake doc.pdf changed on disk "
                                    "while it was opening -- the match is "
                                    "not marked"], repr(said))
            s.window.close_view(view3)
            sublime.drain()
            real_time, V.time = V.time, _Clock()
            try:
                press(tab, 2)
                sublime.drain()
                view4, viewer4 = pdf_of(lst.identity.path)
                start = CLOCK[0]
                while CLOCK[0] - start < 25.0:
                    polls(1, 0.5)
                parked = viewer4._previewed is None \
                    and viewer4.place(view4).owed is not None
                opens.complete()
                polls(2)
            finally:
                V.time = real_time
            check("Z25' a 25 s tail (G-4): parked throughout, then it lands",
                  parked and band(viewer4, lst, 2)
                  and scrolled_to(viewer4, view4, lst, 2),
                  repr(viewer4._previewed))
    finally:
        s.close()


@row("Z26")
def _():
    """The rig's RC-1: a landing seconds late takes the keyboard only if it
    is still in the view he pressed in or in the reopening PDF. Moved to
    another tab meanwhile: it lands (band, Back, its line) and that tab
    keeps the keyboard. Still in the PDF, or back in the results tab: the
    PDF gets it. Revert: the keyboard taken always."""
    s, lst, tab = closed_scene()
    other = MP.PdfTab()
    s.window.add(other, 0, select=False)
    try:
        with Opens(s, hold=True) as opens:
            press(tab, 2)
            sublime.drain()
            view, viewer = pdf_of(lst.identity.path)
            lines = find_lines(viewer)
            s.window.focus_view(other)          # he moves on
            opens.release()
            check("Z26 a landing laid out at on_ready writes only its own "
                  "line, never 'the search was cleared'",
                  lines == ['PdfPane: "needle" (the list) -- page %d'
                            % (lst.rows[2].page + 1)], repr(lines))
            check("Z26 moved to another tab: it lands, that tab keeps the "
                  "keyboard", band(viewer, lst, 2)
                  and s.window.focused is other
                  and find_line(view).endswith("page %d"
                                               % (lst.rows[2].page + 1))
                  and len(viewer.place(view).back) == 1,
                  repr(s.window.focused))
            s.window.close_view(view)
            sublime.drain()
            s.window.focus_view(tab)
            press(tab, 4)
            sublime.drain()
            view, viewer = pdf_of(lst.identity.path)
            opens.release()
            check("Z26 still in the PDF: it gets the keyboard",
                  band(viewer, lst, 4) and s.window.focused is unwrap(view),
                  repr(s.window.focused))
    finally:
        s.window.remove(other)
        s.close()


# ----------------------------------------------------------------------
# The rows: the page label's underline (8.2), variant (a)
# ----------------------------------------------------------------------

def label_check(view, lst):
    """Every row's label underline: `p. N` exactly, the link's scope and
    flags, one key per batch."""
    raw = unwrap(view)
    found = labels_in(view)
    texts = [t for key in sorted(found) for t in found[key]]
    want = ["p. %d" % (r.page + 1) for r in lst.rows]
    args = {raw.region_args.get(key) for key in found}
    return (sorted(texts) == sorted(want) and len(found) == lst.batches
            and args == {(M.LINK_SCOPE, "", M.LINK_FLAGS)}), (texts[:3], args)


def underlined_all(view):
    """Every row line of `view` -- `p. N:` or a frozen `p. N (old):` -- has
    its `p. N` underlined, nothing else is, in the link's scope and flags:
    (ok, detail). The text says what the rows are, so it holds for any
    state, a restored tab's too."""
    raw = unwrap(view)
    want = sorted((m.start(), m.end())
                  for m in re.finditer(r"(?m)^p\. \d+", raw.text))
    keys = [key for key, spans in raw.regions.items()
            if key.startswith(M.LABEL_PREFIX) and spans]
    have = sorted(tuple(span) for key in keys for span in raw.regions[key])
    args = {raw.region_args.get(key) for key in keys}
    return (bool(want) and have == want
            and args == {(M.LINK_SCOPE, "", M.LINK_FLAGS)}), (
        len(have), len(want), sorted(keys)[:3], args)


@row("U1")
def _():
    """A live list, panel and tab, in claimed, declined and writing: one
    region per row over `p. N` in `pdfpane_lbl_<n>` keys (one a batch),
    the link's scope and flags, from the rows' own write. Reverts: no
    label regions; one key for all rows."""
    s = MP.Scene()
    try:
        ok, detail = label_check(s.panel(), s.lst())
        check("U1 the panel: every label underlined", ok, repr(detail))
    finally:
        s.close()
    s = TabScene(press=False, needles={p: 2 for p in range(40)}, n_pages=40)
    try:
        s.backend.delay = 0.0
        s.focus(s.view)
        F.act(s.window, "all")
        settle(s.v, s.finished, 60)
        lst, tab = s.lst(), s.tab()
        ok, detail = label_check(tab, lst)
        check("U1 the tab: every label underlined, %d keys for %d rows"
              % (len(labels_in(tab)), len(lst.rows)),
              ok and lst.batches > 1 and len(labels_in(tab)) < len(lst.rows),
              repr(detail))
        for state in (declined.CHANGED, declined.WRITING):
            s.v._enter(state, s.v.disk[1])
            M.tick()
            ok, detail = label_check(tab, lst)
            check("U1 the tab in %s: still underlined" % state, ok,
                  repr(detail))
        s.v._enter(declined.CLAIMED, s.v.disk[1])
    finally:
        s.close()


@row("U2")
def _():
    """Underlined in every state of the list (his decision 2026-11-16: "a
    link is a link, whether it works or not"): a stale panel, an inert one,
    a tab frozen by `changed`; where the rows themselves go -- a re-list
    (_reset), a retired panel -- the old underline goes with them. Revert:
    the erase at stale, inert or freeze kept."""
    s = MP.Scene()
    try:
        lst, panel = s.lst(), s.panel()
        s.focus(s.view)
        s.window.run_command("hide_panel", {"panel": M.PANEL})
        MP.new_version(s.v)
        s.v._lists_reclaimed()
        MP.pump(s.v, 0.1)
        ok, detail = underlined_all(panel)
        check("U2 a stale panel: still underlined", lst.stale and ok,
              repr(detail))
        s.window.run_command("show_panel", {"panel": M.PANEL})
        M.tick()
        settle(s.v, s.finished, 20)
        ok, detail = label_check(panel, lst)
        check("U2 re-listed (_reset): the new rows' labels only",
              ok and not lst.stale, repr(detail))
        # Shown, another search typed, the PDF rebuilt: inert at once.
        s.v.start_search("hay")
        settle(s.v, lambda: s.v.search is not None
               and s.v.search.query == "hay", 5)
        MP.new_version(s.v)
        s.v._lists_reclaimed()
        MP.pump(s.v, 0.1)
        ok, detail = underlined_all(panel)
        check("U2 an inert panel: still underlined", lst.inert and ok,
              repr(detail))
    finally:
        s.close()
    s = MP.Scene()
    try:
        lst, panel = s.lst(), s.panel()
        had = labels_in(panel)
        lst.retire(destroy=False)
        check("U2 retired (its rows erased): none", had
              and labels_in(panel) == {}, "")
    finally:
        s.close()
    s = TabScene()
    try:
        lst, tab = s.lst(), s.tab()
        MP.new_version(s.v)
        s.v._lists_reclaimed()
        sublime.drain()
        ok, detail = underlined_all(tab)
        check("U2 a freeze by changed: still underlined, `p. N` only",
              lst.frozen and ok, repr(detail))
    finally:
        s.close()


@row("U5")
def _():
    """A double-click on the underlined label follows (live) or reopens
    (closed-frozen, same version); it never opens a source. Revert: label
    keys counted as link keys (the live half sees it; under variant (a) a
    frozen tab has no label region to mistake)."""
    s = TabScene(sidecar=True)
    try:
        lst, tab = s.lst(), s.tab()
        # Row 2 has a found link; row 3's label is pressed.
        MP.plant(lst, 2, ("source", "/a/b.tex", 7, 1, False))
        link = MP.double_click(tab, MP.link_point(tab, lst, 2))
        point = tab.text_point(3 + M.List.FIRST_ROW_LINE, 1)
        del s.window.opened[:]
        answer = MP.double_click(tab, point)
        check("U5 live: the label's double-click follows; a link's opens",
              link[0] == "pdf_pane_matches_open"
              and answer == ("pdf_pane_matches_follow", {})
              and s.window.opened == [], repr((link, answer)))
    finally:
        s.close()
    s, lst, tab = closed_scene()
    try:
        with Opens(s) as opens:
            point = tab.text_point(2 + M.List.FIRST_ROW_LINE, 1)
            tab.press(2 + M.List.FIRST_ROW_LINE)
            caret_tick()
            answer = MP.double_click(tab, point)
            sublime.drain()
            view, viewer = pdf_of(lst.identity.path)
            check("U5 closed-frozen: the label's double-click reopens",
                  answer == ("pdf_pane_matches_follow", {})
                  and band(viewer, lst, 2) and s.window.opened == [],
                  repr(answer))
    finally:
        s.close()


@row("U11")
def _():
    """His rule, 2026-11-16 ("a link is a link, whether it works or not.
    If it doesn't work, it can still show the failing status"; review 2,
    W7): a double-click on an underlined page label in a tab whose rows
    cannot follow -- frozen by a change, restored after a restart -- says
    the line Enter says; a double-click elsewhere on such a row is still
    Sublime's word selection (T24). Revert: the label not asked."""
    s = TabScene()
    try:
        lst, tab = s.lst(), s.tab()
        MP.new_version(s.v)
        s.v._lists_reclaimed()
        sublime.drain()
        line = tab.text.split("\n")[2 + M.List.FIRST_ROW_LINE]
        start = tab.text_point(2 + M.List.FIRST_ROW_LINE, 0)
        label = MP.double_click(tab, start + 1)
        said = tab._st.get(M.TAB_STATUS)
        tab.erase_status(M.TAB_STATUS)
        elsewhere = MP.double_click(tab, start + len(line) - 2)
        check("U11 frozen by a change: the label's double-click says the "
              "frozen line, elsewhere Sublime's own",
              label == ("pdf_pane_matches_follow", {})
              and said == "PdfPane: this list is frozen -- Find All lists "
              "the current version" and elsewhere is None
              and tab._st.get(M.TAB_STATUS) is None,
              repr((label, said, elsewhere)))
    finally:
        s.close()
    s, lst, tab = closed_scene()
    try:
        restart([tab])
        sublime.drain()
        start = tab.text_point(1 + M.List.FIRST_ROW_LINE, 0)
        label = MP.double_click(tab, start + 1)
        check("U11 restored after a restart: the label says the restart "
              "line", label == ("pdf_pane_matches_follow", {})
              and tab._st.get(M.TAB_STATUS) == LINE_CLOSED % "the restart",
              repr((label, tab._st.get(M.TAB_STATUS))))
    finally:
        s.close()


@row("U12")
def _():
    """A live list, panel and tab: Enter while its PDF has no layout (a
    reload under way) says `<name> is not ready yet`, the line a preview
    says, instead of nothing. Revert: the silent return."""
    for form in ("panel", "tab"):
        s = MP.Scene() if form == "panel" else TabScene()
        try:
            lst = s.lst()
            view = s.panel() if form == "panel" else s.tab()
            layout, s.v.layout = s.v.layout, None
            try:
                # The caret onto the row first: its preview says the line
                # too; only Enter's is asked here.
                unwrap(view).press(1 + M.List.FIRST_ROW_LINE)
                caret_tick()
                mark = len(s.window.messages)
                P.PdfPaneMatchesFollowCommand(view).run(None)
                said = s.window.messages[mark:]
            finally:
                s.v.layout = layout
            check("U12 %s: Enter with no layout says not ready" % form,
                  (getattr(lst, "frozen", None) is None and not lst.stale)
                  and said[-1:] == ["PdfPane: fake doc.pdf is not ready yet"],
                  repr(said))
        finally:
            s.close()


@row("U6")
def _():
    """The underline sits on `p. N` only, live and after a freeze's ` (old)`
    insert -- which goes in at each label's end; whether Sublime stretches
    a region over it is unmeasured (RZ (2)), so here the harsh reading is
    planted: every label region stretched over ` (old):` before the freeze
    redraws them from the text. Reverts: a region over the whole label; no
    redraw at the freeze."""
    s = TabScene()
    try:
        lst, tab = s.lst(), s.tab()
        texts = [t for ts in labels_in(tab).values() for t in ts]
        live = texts and all(re.match(r"^p\. \d+$", t) for t in texts)
        real = M.TabList._relabel

        def stretched(self):
            real(self)
            for key, spans in list(tab.regions.items()):
                if key.startswith(M.LABEL_PREFIX):
                    tab.regions[key] = [(a, b + len(" (old):"))
                                        for a, b in spans]
        M.TabList._relabel = stretched
        try:
            lst.freeze(M.FROZE_CHANGED)
        finally:
            M.TabList._relabel = real
        ok, detail = underlined_all(tab)
        check("U6 `p. N` only, live and after the freeze's insert", live
              and ok and " (old):" in tab.text, repr((texts[:3], detail)))
    finally:
        s.close()


@row("U7")
def _():
    """A Split View clone of a results tab gets the label keys with the
    other regions, and after a freeze both views are underlined (`p. N`
    only); a clone made after a freeze or a restore gets the keys drawn
    from the text. Reverts: the original's view only; a clone copying only
    the live batches."""
    s = TabScene()
    try:
        lst, tab = s.lst(), s.tab()
        clone = s.window.split_view(tab)
        ok, detail = label_check(clone, lst)
        check("U7 the clone underlined too", ok, repr(detail))
        MP.new_version(s.v)
        s.v._lists_reclaimed()
        sublime.drain()
        ok, detail = underlined_all(tab)
        ok2, detail2 = underlined_all(clone)
        check("U7 after a freeze both views underlined", ok and ok2,
              repr((detail, detail2)))
        later = s.window.split_view(tab)
        ok3, detail3 = underlined_all(later)
        check("U7 a clone made after the freeze underlined too", ok3,
              repr(detail3))
    finally:
        s.close()
    s = TabScene()
    try:
        tab = s.tab()
        restart([tab])
        sublime.drain()
        clone = s.window.split_view(tab)
        ok, detail = underlined_all(clone)
        check("U7 a clone of a restored tab underlined too", ok,
              repr(detail))
    finally:
        s.close()


@row("U8")
def _():
    """A tab restored after a restart (its regions lost, RT2) has every
    label underlined again from its text, in keys of LABELS_PER_KEY rows --
    600 rows, 3 keys -- and its follow refuses with the restart named.
    Revert: no labels drawn at a restore."""
    s, lst, tab = closed_scene()
    try:
        restart([tab])
        sublime.drain()
        press(tab, 1)
        ok, detail = underlined_all(tab)
        check("U8 restored: underlined again, the restart named",
              ok and tab._st.get(M.TAB_STATUS)
              == LINE_CLOSED % "the restart", repr(detail))
    finally:
        s.close()
    s = TabScene(press=False, needles={p: 6 for p in range(100)},
                 n_pages=100)
    try:
        s.backend.delay = 0.0
        s.focus(s.view)
        F.act(s.window, "all")
        settle(s.v, s.finished, 120)
        tab = s.tab()
        restart([tab])
        sublime.drain()
        ok, detail = underlined_all(tab)
        keys = [k for k in tab.regions if k.startswith(M.LABEL_PREFIX)]
        check("U8 600 rows restored: underlined in 3 keys", ok
              and len(keys) == 3, repr(detail))
    finally:
        s.close()


@row("U9")
def _():
    """`keep in a tab` copies the label keys with the outline batches; the
    kept rows keep their underline. Revert: the outlines only."""
    s = MP.Scene(window=ReopenWindow())
    try:
        lst = s.lst()
        lst.keep_in_tab()
        tab_list = next(t for t in M._TABS.values() if not t.retired)
        tab = unwrap(tab_list.panel)
        ok, detail = label_check(tab, tab_list)
        check("U9 kept: every row still underlined", ok, repr(detail))
    finally:
        for t in list(M._TABS.values()):
            t._end()
        s.close()


@row("U10")
def _():
    """A saved results tab is an ordinary file, no longer a list: its page
    labels' underline goes on every view, with its source links and
    outlines. Revert: the labels kept at saved()."""
    s = TabScene()
    try:
        lst, tab = s.lst(), s.tab()
        clone = s.window.split_view(tab)
        had = underlined_all(tab)[0] and underlined_all(clone)[0]
        M.saved(sublime.fresh(tab))
        check("U10 saved: no label key on any view", had
              and labels_in(tab) == {} and labels_in(clone) == {},
              repr((labels_in(tab), labels_in(clone))))
    finally:
        s.close()


@row("Va1")
def _():
    """Always underlined (his decision 2026-11-16, replacing the variants):
    a freeze of every cause keeps every label underlined on every view,
    `p. N` only; a closed-frozen row still reopens; restored() at a plugin
    reload draws them from the text, the older generation's keys replaced.
    Revert: a freeze erasing them."""
    for cause in (M.FROZE_CLOSED, M.FROZE_CHANGED, M.FROZE_RESTART,
                  M.FROZE_RELOADED, M.FROZE_REOPENED):
        s = TabScene(window=ReopenWindow())
        try:
            lst, tab = s.lst(), s.tab()
            clone = s.window.split_view(tab)
            if cause == M.FROZE_CLOSED:
                s.window.close_view(s.view)
                sublime.drain()
            else:
                lst.freeze(cause)
            ok, detail = underlined_all(tab)
            ok2, detail2 = underlined_all(clone)
            check("Va1 a freeze by %s: underlined on every view" % cause,
                  lst.frozen["cause"] == cause and ok and ok2,
                  repr((detail, detail2)))
            if cause == M.FROZE_CLOSED:
                with Opens(s):
                    press(tab, 1)
                    sublime.drain()
                    view, viewer = pdf_of(lst.identity.path)
                    check("Va1 a closed-frozen row still reopens",
                          band(viewer, lst, 1), "")
        finally:
            s.close()
    s = TabScene()
    try:
        lst, tab = s.lst(), s.tab()
        lst.freeze(M.FROZE_CHANGED)
        # An older generation's label key in the view, wrong (regions
        # outlive a plugin reload in their view), then a plugin reload.
        tab.add_regions(M.LABEL_PREFIX + "1", [sublime.Region(0, 4)])
        data = V._require_plain(M.carry_out(), "matches")
        M.shutdown()
        V.sublime_plugin.__dict__[V.STARTED] = True
        M.carry_in(json.loads(json.dumps(data)))
        sublime.drain()
        ok, detail = underlined_all(tab)
        check("Va1 restored() at a plugin reload: drawn from the text",
              M._TABS.get(tab.buffer_id()) is not None and ok, repr(detail))
    finally:
        s.close()


if __name__ == "__main__":
    MP.run(ROWS)

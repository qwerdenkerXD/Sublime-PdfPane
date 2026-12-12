"""Find All's results tab (find-all design v3.9 4.5, build step 3b): rows
T1-T25, T7b, T20b, I9, I10 and S10 (the tab's half); design v3.12's P6,
P12, P13 (one results tab per window and group is PdfPane's) and P7t, P4t
(B7's and B3's tab halves); v3.13's P16 (a restored tab's links underlined
again from its sources); RF1t-RF3t (matches_probe's RF1-RF3 in the tab
form); the exit-close sweep's E10 (a list parked for an heir with no Viewer),
E10CS (that heir closed by Close Selected Tabs) and E10K (that heir's load
failing or its file missing, its tab open); the Close Selected
sweep's CS1-CS3 (a results tab, a panel's PDF view, a results tab's primary
closed by Close Selected Tabs). `tab_probe.py T8 T17` runs those rows.

The real core/matches.py, findui.py, pdfpane.py's commands and listener, and
the Viewer's list driver, on matches_probe's fake Sublime (its window, PDF
tabs, keymap and panel, as R1-R6 measured them), plus a results tab and the
window calls around it as the tab rig measured them on 4215 and 4213
(find-all rig/README.txt, "RT1-RT9 (results tab)"), and nothing kinder:

  * FakeTab, a `new_file` tab, keeps its PHANTOMS on its buffer, so a
    Split View clone shows the links (RT4); its REGIONS, settings and
    statuses are each view's own, so a clone has none of them (RT4);
    read-only, scratch, the name and the syntax are the buffer's;
  * every API insert fires one on_selection_modified, synchronously, inside
    the write, the caret unmoved -- here on every view of the buffer, the
    harsher reading of an unmeasured clone (RT3); a phantom or a region at
    size() stays put through an append (R5, RT3);
  * `select_sheets` sets the selection of each group named in it and
    leaves any other group alone (rig Q-SG); where the keyboard lands
    after it varied across runs, so here the first sheet of the first
    group changed gets it, which only a focus_view after it puts right;
  * `new_file(ADD_TO_SELECTION)` opens the tab beside the focused sheet as
    a selected pair, the keyboard in it (RT1 A8); from a selected pair it is
    the third (A10); without the flag the group's selection collapses to the
    tab alone (A9);
  * Split View: on_activated(clone) comes BEFORE on_clone (RT4);
  * a drag fires on_pre_move / on_post_move, the view id kept and its
    window followed; a keyed move_to_group fires none (RT5);
  * closing: on_pre_close -> on_activated(next) -> on_close, window() None
    at on_close; the closed view stays is_valid() and writable until the
    next tab is made (RT7); then on_close_buffer at the buffer's last view;
    Close Selected Tabs fires no on_pre_close and no on_close, only
    on_close_buffer (closesel rig, TabWindow.close_selected);
  * hot exit keeps a tab's text, name and every view setting and loses its
    phantoms, regions and statuses; a restart sends plugin_loaded and no
    on_load; a project switch brings it back as a new view with on_load
    (RT2).

Not modelled: pixels, the hand pointer, a minimised window (in sight then is
undecidable, TAB-15, declared). What only the rig can say is RT10's.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 tab_probe.py [ROW ...]
"""
import json
import ntpath
import os
import re
import sys
import threading
import time
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import matches_probe as MP
from matches_probe import (check, settle, pump, caret_tick, unwrap, keys,
                           Lookups, REAL_TOOL, HOSTILE, new_version,
                           clone_of, field, PdfTab, fake_tab, FakeBackend)
from buffer_view import BufferView
import PdfPane.core.viewer as V
import PdfPane.core.pdfpane as P
import PdfPane.core.findui as F
import PdfPane.core.matches as M
import PdfPane.core.renderer as R
from PdfPane.core import declined, listing, pdftext

listener = MP.listener
SETTINGS = sublime.load_settings("PdfPane.sublime-settings")
ROWS = []


def row(name):
    def register(function):
        ROWS.append((name, function))
        return function
    return register


# ----------------------------------------------------------------------
# The results tab and the window around it (RT1-RT9)
# ----------------------------------------------------------------------

#: Views closed and still valid until the next tab is made (RT7).
CLOSED_VALID = []


class ClosedBuffer:
    """sublime.Buffer as on_close_buffer is handed it: its id() is the
    closed views' buffer_id(), and views() is empty (closesel rig)."""

    def __init__(self, buffer_id):
        self._id = buffer_id

    def id(self):
        return self._id

    def views(self):
        return []


def _buffer_closed(target, buffer_id=None):
    """on_close_buffer for `target`'s buffer once no probe window lists a
    view of it -- after the last view's on_close on ctrl+w, the tab menu's
    closes and the API (closesel rig, 4215 + 4213). Not the _Editor's
    listing: it keeps a closed view that is still valid. A window close is
    not routed here: whether it fires the hook is unmeasured. `buffer_id`:
    the id read while the view lived (a dead one answers 0)."""
    if buffer_id is None:
        buffer_id = target.buffer_id()
    if any(getattr(other, "buffer_id", lambda: None)() == buffer_id
           for window in sublime._windows for other in window.views()):
        return
    hook = getattr(listener, "on_close_buffer", None)   # called if defined
    if hook is not None:
        hook(ClosedBuffer(buffer_id))


class _NoBuffer:
    """Buffer(0): what a dead view's buffer() is -- no views."""

    def id(self):
        return 0

    def views(self):
        return []


_NO_BUFFER = _NoBuffer()


def _buffer_field(name, default):
    def get(self):
        return getattr(self.store, "tab_" + name, default)

    def put(self, value):
        if getattr(self, "_ready", False):
            setattr(self.store, "tab_" + name, value)
    return property(get, put)


class FakeTab(BufferView):
    """A results tab, `window.new_file()`'s view (see the docstring)."""

    read_only = _buffer_field("read_only", False)

    def __init__(self, buffer=None):
        BufferView.__init__(self, buffer)
        store = self.store
        if not hasattr(store, "ph_at"):
            store.ph_at, store.ph_info, store.ph_next = {}, {}, [0]
            store.tab_name, store.tab_scratch, store.tab_syntax = "", False, \
                None
        self._ready = True
        self.regions = {}
        self.region_args = {}
        self.writes = 0
        self.undo_clears = 0
        self.top = 0
        self.height = 30
        self.closed = False

    def clone(self):
        return FakeTab(self.store)

    def window(self):
        return None if self.closed else self._window

    # A dead view answers buffer_id 0 and so an empty buffer: Sublime's
    # View.is_valid() is `view_buffer_id(id) != 0` and View.buffer() is
    # Buffer(self.buffer_id()) (4215 Lib/python314/sublime.py).
    def buffer_id(self):
        return self.store.id if self.valid else 0

    def buffer(self):
        return self.store if self.valid else _NO_BUFFER

    def element(self): return ""
    def set_name(self, name): self.store.tab_name = name
    def name(self): return self.store.tab_name
    def set_scratch(self, flag): self.store.tab_scratch = flag
    def is_scratch(self): return self.store.tab_scratch
    def assign_syntax(self, path): self.store.tab_syntax = path

    def clear_undo_stack(self):
        self.undo_clears += 1
        del self.edits[:]

    rowcol = MP.FakePanel.rowcol
    window_to_text = MP.FakePanel.window_to_text
    visible_region = MP.FakePanel.visible_region
    add_regions = MP.FakePanel.add_regions
    get_regions = MP.FakePanel.get_regions
    erase_regions = MP.FakePanel.erase_regions
    press = MP.FakePanel.press
    caret_line = MP.FakePanel.caret_line

    # -- phantoms: the buffer's (RT4)

    def add_phantom(self, key, region, content, layout, on_navigate=None):
        store = self.store
        store.ph_next[0] += 1
        phantom_id = store.ph_next[0]
        store.ph_at[phantom_id] = region.a
        store.ph_info[phantom_id] = (key, content, layout, on_navigate)
        return phantom_id

    def query_phantoms(self, ids):
        return [sublime.Region(self.store.ph_at.get(i, -1)) for i in ids]

    def erase_phantom_by_id(self, phantom_id):
        self.store.ph_at.pop(phantom_id, None)
        self.store.ph_info.pop(phantom_id, None)

    def erase_phantoms(self, key):
        for phantom_id, info in list(self.store.ph_info.items()):
            if info[0] == key:
                self.erase_phantom_by_id(phantom_id)

    def phantoms(self, key=None):
        store = self.store
        return [(i, store.ph_at.get(i), info[1], info[3])
                for i, info in sorted(store.ph_info.items())
                if key is None or info[0] == key]

    def lost_at_restart(self):
        """What a hot exit drops (RT2): phantoms, regions, statuses."""
        self.store.ph_at.clear()
        self.store.ph_info.clear()
        self.regions.clear()
        self._st.clear()

    # -- writes: RT3, R5

    def run_command(self, name, args=None):
        if not self.valid:
            # A closed view gone invalid takes no command: the freeze's
            # writes through a primary Close Selected Tabs had closed never
            # reached its Split View clone (closesel rig2 S3).
            return
        if name == "pdf_pane_matches_write":
            self.writes += 1
            if (args or {}).get("edits") is not None:
                self.link_writes = getattr(self, "link_writes", 0) + 1
            P.PdfPaneMatchesWriteCommand(self).run(None, **(args or {}))
            return
        if name == "pdf_pane_matches_freeze":
            self.writes += 1
            P.PdfPaneMatchesFreezeCommand(self).run(None, **(args or {}))
            return
        BufferView.run_command(self, name, args)

    def _edit(self, a, b, text, undoable=True):
        size = len(self.text)
        at_end = a == b == size
        tabs = [view for view in self.store._views
                if isinstance(view, FakeTab)]
        delta = len(text) - (b - a)

        def moved(point):
            if at_end:
                return point            # R5: at size() it stays put
            if point <= a:
                return point
            if point >= b:
                return point + delta
            return a
        before = {id(view): {k: list(v) for k, v in view.regions.items()}
                  for view in tabs}
        phantoms = dict(self.store.ph_at)
        BufferView._edit(self, a, b, text, undoable)
        self.store.ph_at.update({i: moved(p) for i, p in phantoms.items()})
        for view in tabs:
            view.regions = {k: [(moved(x), moved(y)) for x, y in v]
                            for k, v in before[id(view)].items()}
        for view in tabs:                # RT3, on every view of it
            listener.on_selection_modified(sublime.fresh(view))


class TabWindow(MP.FakeWindow):
    """matches_probe's window, with the tab's window calls (RT1-RT7)."""

    def __init__(self):
        MP.FakeWindow.__init__(self)
        self.new_files = []
        self.select_calls = []

    def project_data(self):
        """A window with no project, as boot_probe's windows answer: a real
        Window has it, and a hand-over's attach reads it (prepare_view's
        scheme); without it that attach raised in the scene's own window
        and CS2's same-window arms passed through the gap (triage 032)."""
        return None

    def _focus_to(self, target):
        before = self.focused
        if before is not None and before is not target:
            listener.on_deactivated(sublime.fresh(before))
        self.focused = target
        if before is not target:
            listener.on_activated(sublime.fresh(target))

    def active_sheet_in_group(self, group):
        """The FOCUSED sheet of the group only (RT1: A says hidden for a
        PDF shown beside the focused tab)."""
        focused = self.focused
        if focused is not None and not isinstance(focused, MP.FakePanel) \
                and self.get_view_index(focused)[0] == group:
            return focused.sheet()
        selected = self.selected_sheets_in_group(group)
        return selected[0] if selected else None

    def select_sheets(self, sheets):
        """Window.select_sheets, as the rig measured it (Q-SG, 4215 + 4213):
        each group named in `sheets` gets exactly those sheets selected; a
        group with none of them passed is left alone. Where the keyboard
        lands after it varies across runs, so here it lands on the first
        sheet of the first group changed -- the harsh case, which only a
        focus_view after it puts right."""
        self.select_calls.append([sheet.id() for sheet in sheets])
        wanted = {}
        for sheet in sheets:
            for group, views in self.groups.items():
                if any(v.id() == sheet.id() for v in views):
                    wanted.setdefault(group, set()).add(sheet.id())
        first = None
        for group, ids in wanted.items():
            if ids != self.selected.get(group):
                self.selected[group] = set(ids)
                if first is None:
                    first = next(v for v in self.groups[group]
                                 if v.id() in ids)
        if first is not None:
            self._focus_to(first)

    def new_file(self, flags=0, syntax=""):
        self.new_files.append(flags)
        for old in list(CLOSED_VALID):      # RT7: until the next tab
            old.valid = False
            if old in old.store._views:
                old.store._views.remove(old)
            CLOSED_VALID.remove(old)
        tab = FakeTab()
        focused = self.focused
        group = 0
        if focused is not None and not isinstance(focused, MP.FakePanel):
            group = max(0, self.get_view_index(focused)[0])
        self.add(tab, group, select=False)
        if flags & sublime.ADD_TO_SELECTION:
            self.selected[group].add(tab.id())          # RT1 A8, A10
        else:
            self.selected[group] = {tab.id()}           # A9: collapsed
        self._focus_to(tab)
        return sublime.fresh(tab)

    def split_view(self, view):
        """File > Split View: clone_file {add_to_selection: true}; the
        clone beside it with the keyboard, on_activated before on_clone
        (RT4)."""
        target = unwrap(view)
        clone = target.clone()
        if isinstance(target, PdfTab):
            clone.extent = target.extent
        group = max(0, self.get_view_index(target)[0])
        self.add(clone, group, select=False)
        self.selected[group].add(clone.id())
        self._focus_to(clone)
        listener.on_clone(sublime.fresh(clone))
        return clone

    def close_view(self, view):
        """on_pre_close -> on_activated(next) -> on_close; window() None
        at on_close; still valid until the next tab (RT7); then
        on_close_buffer if it was the buffer's last view (closesel rig)."""
        target = unwrap(view)
        handle = sublime.fresh(target)
        listener.on_pre_close(handle)
        group = max(0, self.get_view_index(target)[0])
        self.remove(target)
        if self.focused is target:
            self.focused = None
            rest = self.groups.get(group) or [v for g in sorted(self.groups)
                                              for v in self.groups[g]]
            if rest:
                nxt = rest[-1]
                self.selected[group] = {nxt.id()}
                self._focus_to(nxt)
        self._closed(target)
        listener.on_close(handle)
        _buffer_closed(target)

    def _closed(self, target):
        """`target` is out of the window: window() None, still valid until
        the next tab (RT7)."""
        if isinstance(target, FakeTab):
            target.closed = True
            CLOSED_VALID.append(target)
        else:
            target._window = None

    def close_selected(self, views, buffers_first=False, dead_by_post=False):
        """Close Selected Tabs (`close_selected`; closesel rig, 4215 + 4213,
        `~/.claude-scratch/pdfpane/closesel/README.txt`): on_window_command;
        NO on_pre_close and NO on_close; each closing view in turn is
        activated a moment while still listed with its window, deactivated
        and taken out of every window's views (window() None, still valid:
        the post-command saw them so); the view left in front
        of its group is activated (an emptied group's new empty view is not
        modelled: the harsh case, no activation anywhere);
        on_post_window_command; on_close_buffer for every buffer whose last
        view closed -- after the post, or before it (`buffers_first`): the
        order varied by 1-3 ms. `dead_by_post`: the closed results tabs are
        dead before the post-command (invalid, buffer_id 0, out of their
        buffer's views) -- the post came at 6-30 ms, the first dead sample
        at 11-37 ms."""
        targets = [unwrap(view) for view in views]
        buffer_ids = [target.buffer_id() for target in targets]
        args = {"group": -1, "index": -1}
        listener.on_window_command(self, "close_selected", args)
        group = -1
        for target in targets:
            self._focus_to(target)
            listener.on_deactivated(sublime.fresh(target))
            self.focused = None
            group = max(0, self.get_view_index(target)[0])
            self.remove(target)
            self._closed(target)
            if target in sublime._made:     # out of every window's views
                sublime._made.remove(target)
        rest = self.groups.get(group)
        if rest:
            self.selected[group] = {rest[-1].id()}
            self._focus_to(rest[-1])

        def buffers():
            seen = set()
            for target, buffer_id in zip(targets, buffer_ids):
                if buffer_id not in seen:
                    seen.add(buffer_id)
                    _buffer_closed(target, buffer_id)
        if buffers_first:
            buffers()
        if dead_by_post:
            for target in targets:
                if isinstance(target, FakeTab):
                    _expire(target)
        listener.on_post_window_command(self, "close_selected", args)
        if not buffers_first:
            buffers()

    def drag_to(self, view, window, group=0):
        """A drag of the tab to `window`'s tab bar (RT5, its raw logs): the
        press deactivates the tab some 10-15 ms in, before on_pre_move; then
        the drag unlists the tab (no window lists it until it is placed
        again, vhG/movecal), and inside that gap Sublime activates the old
        group's previously active view, by focus history (movecal: the
        clone, x.txt or y.txt), a moment and deactivates it again -- here
        the last view left in the group stands in for it; the tab is listed
        and activated in its new place, then on_post_move. View and sheet
        ids, settings, regions, links kept."""
        target = unwrap(view)
        if self.focused is target:
            listener.on_deactivated(sublime.fresh(target))
            self.focused = None
        if hasattr(listener, "on_pre_move"):
            listener.on_pre_move(sublime.fresh(target))
        group_from = max(0, self.get_view_index(target)[0])
        self.remove(target)
        left = self.groups.get(group_from) or []
        if left:
            front = left[-1]
            listener.on_activated(sublime.fresh(front))
            listener.on_deactivated(sublime.fresh(front))
        window.add(target, group, select=True)
        window.focused = None
        window._focus_to(target)
        listener.on_post_move(sublime.fresh(target))

    def move_to_group(self, view, group):
        """ctrl+shift+N: no move event at all (RT5)."""
        target = unwrap(view)
        self.remove(target)
        self.add(target, group, select=True)
        self._focus_to(target)


def setting(value):
    SETTINGS.set("find_all_results", value)


class TabScene(MP.Scene):
    """matches_probe's Scene in the tab form: a window with one PDF tab,
    the find field holding `query`, `find_all_results` "tab", Find All
    pressed."""

    def __init__(self, needles=None, n_pages=12, query="needle",
                 flags=pdftext.PLAIN, press=True, window=None, form="tab",
                 sidecar=False):
        setting(form)
        MP.Scene.__init__(self, needles=needles, n_pages=n_pages, query=query,
                          flags=flags, press=False,
                          window=window or TabWindow(), sidecar=sidecar)
        if press:
            self.find_all()

    def tabs(self):
        return [tab for tab in M._TABS.values()
                if tab.identity is not None
                and tab.identity.buffer == self.v.buffer_id()]

    def lst(self):
        tabs = self.tabs()
        return tabs[-1] if tabs else None

    def tab(self, lst=None):
        lst = lst or self.lst()
        return unwrap(lst.panel) if lst is not None else None

    def close(self):
        for tab in list(M._TABS.values()):
            tab._end()
        M._TABS.clear()
        M._CARRIED_TABS.clear()
        for window in sublime._windows:
            for views in getattr(window, "groups", {}).values():
                for view in views:
                    if isinstance(view, FakeTab):
                        view.valid = False
        MP.Scene.close(self)
        setting("panel")


def at_tab_row(s, index, view=None):
    """The tab's caret onto row `index`, as a key moves it, and the tick."""
    (view or s.tab()).press(index + M.List.FIRST_ROW_LINE)
    caret_tick()


def plain(content):
    return re.sub(r"<[^>]+>", "", content or "")


def link_of(tab, lst, index):
    """Row `index`'s link run in `tab`, its padding stripped, or None."""
    run = MP.run_of(tab, lst, index)
    return run.rstrip() if run is not None else None


def ticks(n=1):
    for _ in range(n):
        M.tick()
        sublime.drain()


# ----------------------------------------------------------------------
# The rows
# ----------------------------------------------------------------------

@row("T1")
def _():
    """find_all_results "tab" opens a tab, "panel" the panel, an unknown
    value the panel and one console line. Revert: the console line
    removed."""
    import io
    import contextlib
    for value, want in (("tab", "tab"), ("panel", "panel"),
                        ("tabs", "panel")):
        s = TabScene(press=False)
        try:
            setting(value)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                s.focus(s.view)
                F.act(s.window, "all")
                settle(s.v, lambda: (s.lst() or M._LISTS.get(s.window.id()))
                       is not None and ((s.lst() or M._LISTS.get(
                           s.window.id())).status or listing.Status(
                               None, 0, 0, 0, 0, 0, 0)).state
                       == listing.DONE, 20)
            got = "tab" if s.lst() is not None else (
                "panel" if M._LISTS.get(s.window.id()) else None)
            line = [text for text in out.getvalue().splitlines()
                    if "find_all_results" in text]
            check("T1 %r: the %s" % (value, want), got == want
                  and (line == ['PdfPane: find_all_results "tabs" is not '
                                '"panel" or "tab"; using "panel"']
                       if value == "tabs" else line == []),
                  "got=%s line=%s" % (got, line))
        finally:
            lst = M._LISTS.get(s.window.id())
            if lst is not None:
                lst.retire(destroy=True)
            s.close()


@row("T1b")
def _():
    """Placement (RT1 A8, A10): with the PDF focused the tab opens with
    ADD_TO_SELECTION, beside it as a selected pair with the keyboard; from
    a .tex | PDF pair the pair stays and the tab is the third. Revert: the
    flag dropped (the plain open collapses the pair)."""
    s = TabScene()
    try:
        tab = s.tab()
        check("T1b from a lone PDF: ADD_TO_SELECTION, beside it, focused",
              s.window.new_files == [sublime.ADD_TO_SELECTION]
              and s.window.selected[0] == {s.view.id(), tab.id()}
              and s.window.focused is tab and M._in_sight(s.view),
              "flags=%s selected=%s" % (s.window.new_files,
                                        s.window.selected[0]))
    finally:
        s.close()
    s = TabScene(press=False)
    try:
        tex = PdfTab()
        s.window.add(tex, 0, select=False)
        s.window.selected[0] = {tex.id(), s.view.id()}      # .tex | PDF
        s.focus(s.view)
        s.find_all()
        tab = s.tab()
        check("T1b from a .tex | PDF pair: the pair kept, the tab the third",
              s.window.selected[0] == {tex.id(), s.view.id(), tab.id()},
              repr(s.window.selected[0]))
    finally:
        s.close()


@row("T3")
def _():
    """The tab's name, scratch, read-only and settings (RT2: closing a
    scratch tab asks nothing). Revert: not scratch."""
    s = TabScene()
    try:
        tab = s.tab()
        settings = tab.settings()
        check("T3 name, scratch, read-only, its settings",
              tab.name() == 'Find All "needle" — fake doc.pdf'
              and tab.is_scratch() and tab.is_read_only()
              and settings.get(M.SETTING) is True
              and settings.get(M.TAB_SETTING) is True
              and settings.get(M.PANEL_SETTING) is None
              and settings.get("gutter") is False
              and settings.get("line_numbers") is False
              and settings.get("word_wrap") is False
              and isinstance(settings.get(M.STATE_SETTING), dict)
              and settings.get(M.SOURCES_SETTING) == []
              and tab.store.tab_syntax is not None,
              "name=%r scratch=%s ro=%s" % (tab.name(), tab.is_scratch(),
                                            tab.is_read_only()))
        rows = tab.text.split("\n")
        check("T3 the header, a blank line, the rows",
              rows[0] == 'Find All  "needle"  in fake doc.pdf'
              and rows[1] == "" and rows[2].startswith("p. 2:")
              and len(s.lst().rows) == 7, repr(rows[:3]))
    finally:
        s.close()


@row("T2")
def _():
    """Reuse (0.1's one rule): the same list finished -> focused, nothing
    read; stopped -> continued from its frontier, rows, caret and links
    kept, no page before it read again; another query -> a new tab; a
    frozen tab never reused; reuse finds the tab in another window.
    Reverts: re-list from page 1; reuse limited to the window."""
    s = TabScene(needles={p: 1 for p in range(40)}, n_pages=40)
    try:
        lst = s.lst()
        tab = s.tab()
        s.focus(s.view)
        reads = len(s.backend.reads)
        s.find_all()
        check("T2 finished: the same tab focused, nothing read",
              s.lst() is lst and len(M._TABS) == 1
              and s.window.focused is tab
              and len(s.backend.reads) == reads, "tabs=%d reads %d -> %d"
              % (len(M._TABS), reads, len(s.backend.reads)))
        # Another query: a new tab.
        field(s.window, "hay")
        s.focus(s.view)
        s.find_all("hay")
        check("T2 another query: a new tab", len(M._TABS) == 2
              and s.lst() is not lst, "tabs=%d" % len(M._TABS))
        field(s.window, "needle")
        Scene_current = MP.Scene.current
        # Dragged to another window, Find All from the PDF finds it there.
        window2 = TabWindow()
        s.window.drag_to(tab, window2)
        s.focus(s.view)
        s.find_all("needle")
        check("T2 reuse finds the tab in another window",
              len(M._TABS) == 2 and window2.focused is tab
              and s.window.new_files == [sublime.ADD_TO_SELECTION] * 2,
              "tabs=%d new=%d" % (len(M._TABS), len(s.window.new_files)))
        # Frozen: never reused.
        new_version(s.v)
        s.v._lists_reclaimed()
        settle(s.v, lambda: False, 0.1)
        s.focus(s.view)
        s.find_all("needle")
        check("T2 a frozen tab is never reused: a new tab",
              lst.frozen is not None and s.lst() is not lst
              and len(M._TABS) == 3, "tabs=%d" % len(M._TABS))
        del Scene_current
    finally:
        s.close()
    # Stopped by another search, then continued from its frontier.
    s = TabScene(press=False, needles={p: 1 for p in range(60)}, n_pages=60,
                 sidecar=True)
    try:
        s.backend.delay = 0.02
        s.focus(s.view)
        F.act(s.window, "all")
        settle(s.v, lambda: s.lst() is not None and 5 < len(s.lst().rows)
               < 40, 20)
        lst = s.lst()
        tab = s.tab()
        s.v.start_search("hay")             # another search: it stops
        sublime.drain()
        frontier = lst.sub.frontier if lst.sub else lst.status.frontier
        MP.plant(lst, 0, ("source", "/a/b.tex", 3, 1, False))
        tab.press(4)
        caret_tick()
        line = tab.caret_line()
        first = list(lst.rows)
        queued = []
        real_needed = listing.needed

        def needed(session, frontier_, store, limit):
            pages = real_needed(session, frontier_, store, limit)
            queued.extend(pages)
            return pages
        V.listing.needed = needed
        try:
            s.focus(s.view)
            s.find_all("needle")
        finally:
            V.listing.needed = real_needed
        check("T2 stopped: continued from its frontier, rows, caret and "
              "links kept", s.lst() is lst and len(lst.rows) == 60
              and queued and min(queued) >= frontier
              and lst.rows[:len(first)] == first
              and all(a is b for a, b in zip(lst.rows, first))
              and tab.caret_line() == line and 0 in lst.link_keys
              and len(M._TABS) == 1, "frontier %d, the list asked from %s"
              % (frontier, min(queued) if queued else None))
    finally:
        s.close()


@row("T4")
def _():
    """In sight = a selected sheet (RT1): the tab and the PDF side by side
    in one group, the keyboard in the tab: a caret move previews; the tab
    covering the PDF: no scroll and the not-in-sight line; a Split View
    clone of the PDF in sight is used, its Viewer looked up by buffer.
    Revert: active_sheet_in_group."""
    s = TabScene()
    try:
        tab = s.tab()
        check("T4 the pair is side by side, the keyboard in the tab",
              s.window.focused is tab and M._in_sight(s.view), "")
        y = s.view.viewport_position()
        at_tab_row(s, 3)
        check("T4 beside the PDF: a caret move previews",
              s.v._previewed is not None
              and s.v._previewed[1] == s.lst().rows[3].page
              and s.view.viewport_position() != y, repr(s.v._previewed))
        # The tab covering the PDF: the PDF not selected.
        s.window.selected[0] = {tab.id()}
        y = s.view.viewport_position()
        at_tab_row(s, 5)
        check("T4 covering the PDF: no scroll, the not-in-sight line on "
              "the tab", s.view.viewport_position() == y
              and s.v._previewed[1] == s.lst().rows[3].page
              and tab._st.get(M.TAB_STATUS) == "PdfPane: the PDF is not in "
              "sight -- Enter goes there; put this tab beside it to preview",
              repr(tab._st.get(M.TAB_STATUS)))
        # A Split View clone of the PDF in another group, in sight.
        clone = clone_of(s.window, s.view, group=1)
        s.window.selected[1] = {clone.id()}
        s.window.selected[0] = {tab.id()}
        y_clone = clone.viewport_position()
        at_tab_row(s, 6)
        check("T4 a clone of the PDF in sight is used, by its buffer",
              V.for_view(clone) is None and s.v._previewed[1] ==
              s.lst().rows[6].page and clone.viewport_position() != y_clone
              and s.view.viewport_position() == y,
              "clone %s -> %s" % (y_clone, clone.viewport_position()))
    finally:
        s.close()


@row("T4b")
def _():
    """The not-in-sight line goes at the first working preview and at the
    tab's on_deactivated (TAB-10). Revert: not erased."""
    s = TabScene()
    try:
        tab = s.tab()
        s.window.selected[0] = {tab.id()}
        at_tab_row(s, 2)
        said = tab._st.get(M.TAB_STATUS)
        s.window.selected[0] = {tab.id(), s.view.id()}  # put beside it
        at_tab_row(s, 3)
        check("T4b erased at the first preview that works",
              said is not None and M.TAB_STATUS not in tab._st
              and s.v._previewed is not None, repr(tab._st))
        s.window.selected[0] = {tab.id()}
        at_tab_row(s, 4)
        said = tab._st.get(M.TAB_STATUS)
        listener.on_deactivated(sublime.fresh(tab))
        check("T4b erased at the tab's deactivation", said is not None
              and M.TAB_STATUS not in tab._st, repr(tab._st))
    finally:
        s.close()


@row("T5")
def _():
    """Follow from a tab covering the PDF: the anchor taken at the follow,
    Back returns to the place before; the follow's line on the PDF tab's
    pdfpane_find. Reverts: no anchor at follow; the line on the tab."""
    s = TabScene()
    try:
        tab = s.tab()
        s.window.selected[0] = {tab.id()}       # covering the PDF
        s.view.set_viewport_position((0.0, 0.0))
        s.window.selected[0] = {tab.id()}
        anchor = s.v.tab_place.reader_anchor()
        tab.press(4 + M.List.FIRST_ROW_LINE)
        caret_tick()
        command, _args = keys(tab, "enter")
        P.PdfPaneMatchesFollowCommand(tab).run(None)
        target = s.lst().rows[4]
        line = s.view._st.get("pdfpane_find")
        check("T5 Enter follows from a covering tab: the PDF focused, on "
              "the match", command == "pdf_pane_matches_follow"
              and s.window.focused is s.view
              and s.v.search.cursor == (target.page, target.ordinal),
              "cursor=%s" % (s.v.search.cursor,))
        check("T5 the follow's line is on the PDF tab's pdfpane_find",
              line is not None and "needle" in line
              and M.TAB_STATUS not in tab._st, repr(line))
        s.v.tab_place.go_back()
        check("T5 Back returns to where it was before",
              s.v.tab_place.reader_anchor() == anchor,
              "%s vs %s" % (s.v.tab_place.reader_anchor(), anchor))
    finally:
        s.close()


@row("T6")
def _():
    """Escape in a tab (RT8; the panel_visible clause is RT10's): with an
    anchor it puts back and keeps the tab; with a panel visible, Default's
    hide_panel; without an anchor, Sublime's Escape; the panel's Escape
    binding never matches in a tab. Reverts: the panel_visible context
    removed; the panel's Escape bound on setting.pdf_pane_matches."""
    for platform in ("Linux", "Windows", "OSX"):
        s = TabScene()
        try:
            tab = s.tab()
            check("T6 %s: no anchor -> Sublime's own Escape" % platform,
                  keys(tab, "escape", platform) == ("sublime", None),
                  repr(keys(tab, "escape", platform)))
            y = s.view.viewport_position()
            at_tab_row(s, 3)
            moved = s.view.viewport_position()
            panel_up = keys(tab, "escape", platform, panel_visible=True)
            command, _args = keys(tab, "escape", platform)
            check("T6 %s: an anchor, a panel visible -> Default's hide_panel"
                  % platform, panel_up == ("sublime", None),
                  repr(panel_up))
            check("T6 %s: an anchor -> the put-back" % platform,
                  command == "pdf_pane_matches_put_back", repr(command))
            P.PdfPaneMatchesPutBackCommand(tab).run(None)
            check("T6 %s: put back, the tab and the keyboard kept"
                  % platform, moved != y
                  and s.view.viewport_position() == y
                  and s.v._previewed is None and tab.valid
                  and not tab.closed and s.window.focused is tab
                  and keys(tab, "escape", platform) == ("sublime", None),
                  "%s -> %s" % (moved, s.view.viewport_position()))
        finally:
            s.close()


@row("T7")
def _():
    """In a tab the find keys are Sublime's own: no handoff binding
    matches (pdf_pane_matches_panel false there); in the panel they hand
    off (L28). Revert: the handoff context on tabs too."""
    finds = {"Linux": ("ctrl+f", "ctrl+i", "ctrl+shift+i", "ctrl+h", "f3",
                       "shift+f3", "alt+f3"),
             "Windows": ("ctrl+f", "ctrl+i", "ctrl+shift+i", "ctrl+h", "f3",
                         "shift+f3", "alt+f3"),
             "OSX": ("super+f", "super+i", "super+shift+i", "super+alt+f",
                     "f3", "shift+f3", "ctrl+super+g")}
    s = TabScene()
    try:
        tab = s.tab()
        for platform, names in finds.items():
            ours = {key: keys(tab, key, platform) for key in names}
            check("T7 %s: every find key in a tab is Sublime's own"
                  % platform,
                  all(command == "sublime" for command, _a in ours.values()),
                  repr({k: v[0] for k, v in ours.items()
                        if v[0] != "sublime"}))
    finally:
        s.close()


@row("T7b")
def _():
    """Sublime's own find in a tab moves the tab's caret from row to row:
    each found row previews (the PDF in sight) and the first takes the
    anchor; the first Escape closes the find panel, the second puts the PDF
    back (C43). Revert: preview gated on PdfPane's own key events."""
    s = TabScene()
    try:
        tab = s.tab()
        rows = s.lst().rows
        at_tab_row(s, 6)                    # a preview with a key first
        y = s.view.viewport_position()      # where the search begins
        # Ctrl+F: Sublime's find panel takes the keyboard (the tab's
        # deactivation: leaving, 0.6 (a)); find-as-you-type selects the
        # match in the tab's text: a selection event in the tab, as any
        # caret move (RT11).
        listener.on_deactivated(sublime.fresh(tab))
        for index in (1, 4):
            point = tab.text_point(index + M.List.FIRST_ROW_LINE, 4)
            tab.selection[:] = [sublime.Region(point, point + 6)]
            listener.on_selection_modified(sublime.fresh(tab))
            caret_tick()
            check("T7b a found row %d previews its match" % index,
                  s.v._previewed is not None
                  and s.v._previewed[1] == rows[index].page,
                  repr(s.v._previewed))
        first = keys(tab, "escape", panel_visible=True)
        listener.on_activated(sublime.fresh(tab))   # the find panel hidden
        second, _args = keys(tab, "escape")
        P.PdfPaneMatchesPutBackCommand(tab).run(None)
        check("T7b Escape: first the find panel's hide, then the put-back to "
              "where the search began", first == ("sublime", None)
              and second == "pdf_pane_matches_put_back"
              and s.view.viewport_position() == y, "%s %s %s / %s" % (
                  first, second, s.view.viewport_position(), y))
    finally:
        s.close()


LINKS_FROM = re.compile(r"^source links: from the build of \d+ \w{3} "
                        r"\d\d:\d\d -- ")


def after_links(text):
    """A frozen line with its `source links: from the build of ...` first
    part taken off (v3.12, findings 7, 17), or None when it has none."""
    found = LINKS_FROM.match(text or "")
    return text[found.end():] if found else None


def outlines(view):
    """`view`'s outline keys (pdfpane_m_*): the page labels' underline and
    the links have keys of their own."""
    return {key: spans for key, spans in unwrap(view).regions.items()
            if key.startswith(M.REGION_PREFIX)}


def frozen_checks(label, s, lst, tab, cause_text, how_on, kept=False):
    """`kept`: a CLOSED freeze keeps the row data, which reopens the PDF
    (find-all v3.16 A, Z6); every other drops it."""
    rows = tab.text.split("\n")
    labels = [line for line in rows[2:] if line.startswith("p. ")]
    check("%s: the name says (old)" % label,
          tab.name() == 'Find All "needle" — fake doc.pdf (old)',
          repr(tab.name()))
    check("%s: every label p. N (old):, the row data %s" % (
              label, "kept" if kept else "dropped"),
          labels and all(re.match(r"p\. \d+ \(old\): ", line)
                         for line in labels)
          and len(lst.rows) == (len(labels) if kept else 0)
          and lst.n_rows == len(labels),
          repr(labels[:2]))
    head = lst._head_text()
    foot = lst._foot_text()
    check("%s: header and status say the cause and the facts" % label,
          cause_text in head and cause_text in foot
          and foot.endswith(how_on) and re.search(r"\(\d+ \w{3} \d\d:\d\d\)",
                                                  foot) is not None,
          foot)


@row("T8")
def _():
    """The PDF changed (a different claim) while a tab lists or is done:
    it freezes -- `… (old)`, the cause with its date and time AND the last
    state's facts, `p. N (old):`, found links live as `ch 1.tex:12` with
    the build's time first in the header and the foot and the freeze's
    after its cause (v3.12, finding 7), rows not looked up marked `not
    looked up` in their runs, rows inert, row data dropped, never reused.
    Reverts: facts not kept; labels not rewritten."""
    for when in ("done", "reading", "capped"):
        needles = {p: 1 for p in range(60)} if when != "capped" else \
            {p: 3 for p in range(30)}
        s = TabScene(press=False, needles=needles, sidecar=True,
                     n_pages=60 if when != "capped" else 30)
        try:
            Lookups(s.v).install()
            if when == "capped":
                M.listing.CAP, cap = 10, M.listing.CAP
            s.backend.delay = 0.02 if when == "reading" else 0.001
            s.focus(s.view)
            F.act(s.window, "all")
            if when == "reading":
                settle(s.v, lambda: s.lst() is not None
                       and 5 < len(s.lst().rows) < 40, 20)
            else:
                settle(s.v, s.finished, 20)
            lst = s.lst()
            tab = s.tab()
            MP.plant(lst, 1, ("source", HOSTILE[0], 12, 1, False))
            tab.press(3 + M.List.FIRST_ROW_LINE)
            caret_tick()
            caret = tab.caret_line()
            regions = outlines(tab)
            new_version(s.v)
            s.v._lists_reclaimed()
            sublime.drain()
            word = {"done": "finished", "reading": "unfinished",
                    "capped": "stopped at the limit of 10"}[when]
            frozen_checks("T8 %s" % when, s, lst, tab,
                          "frozen: as read before the PDF changed",
                          "Find All lists the current version")
            check("T8 %s: the last state's facts kept" % when,
                  word in lst._foot_text() and "listed pages 1–" in
                  lst._foot_text(), lst._foot_text())
            found = plain(link_of(tab, lst, 1))
            check("T8 %s: a found link live, ch 1.tex:12" % when,
                  MP.underlined(tab, lst, 1) == ["ch 1.tex:12"]
                  and found == "ch 1.tex:12", found)
            built = "source links: from the build of %s -- frozen: as read " \
                "before the PDF changed (" % M._when(lst.identity.built)
            check("T8 %s: both times named apart, the build's first" % when,
                  lst._foot_text().startswith(built)
                  and lst._head_text().startswith("— " + built)
                  and M._when(lst.identity.built) != M._when(
                      int(lst.frozen["when"])), lst._foot_text())
            marks = [plain(link_of(tab, lst, i)) for i in (0, 2)]
            check("T8 %s: rows not looked up say so, not as links" % when,
                  all(m == M.NOT_LOOKED_UP for m in marks)
                  and MP.underlined(tab, lst, 0) == [], repr(marks))
            check("T8 %s: the caret on its row, the outlines moved with the "
                  "text, undo stack clear" % when,
                  tab.caret_line() == caret and tab.edits == []
                  and len(outlines(tab)) == len(regions), "")
            tab.press(4)
            caret_tick()
            y = s.view.viewport_position()
            P.PdfPaneMatchesFollowCommand(tab).run(None)
            check("T8 %s: rows do nothing; Enter says it is frozen" % when,
                  s.view.viewport_position() == y
                  and tab._st.get(M.TAB_STATUS) == "PdfPane: this list is "
                  "frozen -- Find All lists the current version",
                  repr(tab._st.get(M.TAB_STATUS)))
            state = tab.settings().get(M.STATE_SETTING)
            check("T8 %s: the state setting says frozen, its cause" % when,
                  state["frozen"]["cause"] == "changed"
                  and state["facts"]["state"] in (listing.DONE,
                                                  listing.READING,
                                                  listing.CAPPED),
                  repr(state.get("frozen")))
        finally:
            if when == "capped":
                M.listing.CAP = cap
            V.synctex_tool = REAL_TOOL
            s.close()


@row("T9")
def _():
    """The PDF's last view closed: a tab freezes `before fake doc.pdf was
    closed … -- open it and Find All again`, in PdfPane's own on_pre_close
    (RT7: a later listener finds the Viewer gone); the panel is destroyed.
    Revert: the close path not wired to the freeze."""
    s = TabScene()
    try:
        lst = s.lst()
        tab = s.tab()
        seen = {}
        inside = [False]
        real = M.TabList.freeze
        real_pre = listener.on_pre_close

        def watched(self, cause, dated=True):
            seen.setdefault("in on_pre_close", inside[0])
            return real(self, cause, dated)

        def pre(view):
            inside[0] = True
            try:
                real_pre(view)
            finally:
                inside[0] = False
        M.TabList.freeze = watched
        listener.on_pre_close = pre
        try:
            s.window.close_view(s.view)
        finally:
            M.TabList.freeze = real
            del listener.on_pre_close
        frozen_checks("T9", s, lst, tab,
                      "frozen: as read before fake doc.pdf was closed",
                      "open it and Find All again", kept=True)
        check("T9 frozen inside PdfPane's own on_pre_close (RT7)",
              seen.get("in on_pre_close") is True, repr(seen))
        check("T9 no link column for a PDF without SyncTeX data (S1)",
              lst.link_keys == {} and M.RESERVED not in tab.text
              and M.NOT_LOOKED_UP not in tab.text, "")
    finally:
        s.close()


def restart(views):
    """A hot exit and a restart (RT2): each tab keeps its text, name and
    view settings, loses phantoms, regions and statuses; the generation
    starts with plugin_loaded (carry None), and no on_load."""
    for tab in list(M._TABS.values()):
        tab.retired = True
    M._TABS.clear()
    M._CARRIED_TABS.clear()
    for view in views:
        view.lost_at_restart()
    new_plugin_host()
    M.carry_in(None)


def new_plugin_host():
    """A restart's plugin host: sublime_plugin is a fresh module, with no
    generation's start marked on it (V.STARTED)."""
    V.sublime_plugin.__dict__.pop(V.STARTED, None)


@row("T10")
def _():
    """A restored tab (RT2): at plugin_loaded with no on_load, again
    idempotently at the front tab's on_activated, and at on_load for the
    project switch. Already frozen -> links drawn again, labels untouched
    (no (old) (old)); not frozen at plugin_loaded with no carried List ->
    `before Sublime was closed` with the stored facts; any other list-less
    case -> `reopened without its list`; settings missing -> the "could not
    be kept" header, no links. Reverts: cause re-derived; handling only at
    on_load."""
    s = TabScene(sidecar=True)
    try:
        look = s.look
        lst = s.lst()
        tab = s.tab()
        look.pending[:] = []
        lst.sources = {0: ("source", HOSTILE[0], 3, 1, False),
                       2: ("none", "no line there")}
        lst.column = True
        lst._write_links([0, 2])
        lst._flush_sources()
        lst._said()
        frozen_one = None
        # A second tab, frozen before the restart.
        field(s.window, "hay")
        s.focus(s.view)
        s.find_all("hay")
        frozen_one = s.lst()
        frozen_tab = s.tab()
        frozen_one.sources = {0: ("source", HOSTILE[2], 9, 2, False)}
        frozen_one._write_links([0])
        frozen_one.column = True
        frozen_one.freeze(M.FROZE_CHANGED)
        sublime.drain()
        text_frozen = frozen_tab.text
        field(s.window, "needle")
        restart([tab, frozen_tab])
        sublime.drain()
        again = M._TABS.get(tab.buffer_id())
        check("T10 at plugin_loaded, no on_load: frozen 'before Sublime was "
              "closed', the stored facts kept", again is not None
              and again.frozen["cause"] == "restart"
              and (after_links(again._foot_text()) or "").startswith(
                  "frozen: as read before Sublime was closed -- listed "
                  "pages 1–12 of 12, finished, 7 matches on 4 pages")
              and tab.name().endswith("(old)"), again and again._foot_text())
        content = link_of(tab, again, 0) or ""
        check("T10 its links underlined again from the sources (P16)",
              content == "ch 1.tex:3"
              and MP.underlined(tab, again, 0) == ["ch 1.tex:3"]
              and link_of(tab, again, 2) == M.NO_SOURCE
              and MP.underlined(tab, again, 2) == []
              and link_of(tab, again, 1) == M.NOT_LOOKED_UP, content)
        other = M._TABS.get(frozen_tab.buffer_id())
        check("T10 a tab frozen before: labels and header untouched",
              other is not None and frozen_tab.text == text_frozen
              and "(old) (old)" not in frozen_tab.text
              and other.frozen["cause"] == "changed"
              and (after_links(other._foot_text()) or "").startswith(
                  "frozen: as read before the PDF changed (")
              and MP.underlined(frozen_tab, other, 0)
              == ['a & "b".tex:9'], other and other._foot_text())
        # Idempotent at the front tab's activation.
        phantoms = len(tab.store.ph_info)
        keys = sorted(tab.regions)
        listener.on_activated(sublime.fresh(tab))
        check("T10 the front tab's on_activated: handled once only",
              M._TABS.get(tab.buffer_id()) is again
              and len(tab.store.ph_info) == phantoms
              and sorted(tab.regions) == keys, "")
        # The project switch: a new view with the settings, on_activated
        # before on_load (RT2).
        state = dict(tab.settings().get(M.STATE_SETTING))
        state.pop("frozen")
        fresh_tab = FakeTab()
        fresh_tab.store.text = tab.text.replace(" (old):", ":")
        for key in (M.SETTING, M.TAB_SETTING, M.SOURCES_SETTING):
            fresh_tab.settings().set(key, tab.settings().get(key))
        fresh_tab.settings().set(M.STATE_SETTING, state)
        s.window.add(fresh_tab)
        listener.on_activated(sublime.fresh(fresh_tab))
        listener.on_load(sublime.fresh(fresh_tab))
        switched = M._TABS.get(fresh_tab.buffer_id())
        check("T10 the project switch: 'reopened without its list'",
              switched is not None and switched.frozen["cause"] == "reopened"
              and (after_links(switched._foot_text()) or "").startswith(
                  "frozen: this tab was reopened without its list (")
              and fresh_tab.text.count(" (old):") == 7,
              switched and switched._foot_text())
        # Settings that cannot be read.
        lost = FakeTab()
        lost.store.text = "Find All  \"x\"  in y.pdf\n\np. 1:  x\n"
        lost.settings().set(M.TAB_SETTING, True)
        lost.settings().set(M.STATE_SETTING, {"identity": "garbled"})
        s.window.add(lost)
        M.carry_in(None)
        gone = M._TABS.get(lost.buffer_id())
        check("T10 settings missing: the 'could not be kept' header, no "
              "links", gone is not None and gone.link_keys == {}
              and "this list's state could not be kept" in gone._head_text(),
              gone and gone._head_text())
    finally:
        V.synctex_tool = REAL_TOOL
        s.close()


@row("T11")
def _():
    """A plugin reload carries the panel's and every tab's List (rows,
    sources, state, token); the old generation's phantoms are erased and
    drawn again, the links' regions kept with their keys; a reading list
    stops with "PdfPane was reloaded -- …
    Find All again to finish it". Revert: the carry removed."""
    s = TabScene(press=False, needles={p: 1 for p in range(60)}, n_pages=60,
                 sidecar=True)
    try:
        s.backend.delay = 0.02
        s.focus(s.view)
        F.act(s.window, "all")
        settle(s.v, lambda: s.lst() is not None and 5 < len(s.lst().rows)
               < 40, 20)
        lst = s.lst()
        tab = s.tab()
        MP.plant(lst, 0, ("source", HOSTILE[0], 3, 1, False))
        text = tab.text
        old = [i for i, _p, _c, _n in tab.phantoms()]
        regions = dict(tab.regions)
        data = V._require_plain(M.carry_out(), "matches")
        M.shutdown()
        s.v.list_close(lst.token)       # the generation's Viewer goes
        M.carry_in(json.loads(json.dumps(data)))
        new = M._TABS.get(tab.buffer_id())
        check("T11 the tab's List carried: rows, text, sources, token",
              new is not None and new is not lst and new.frozen is None
              and len(new.rows) == len(lst.rows) and tab.text == text
              and new.token == lst.token and 0 in new.sources
              and tab.regions == regions, "rows=%s"
              % (len(new.rows) if new else None))
        left = [i for i in old if i in tab.store.ph_info]
        check("T11 the old phantoms erased by id, drawn again",
              left == [] and new.head_id in tab.store.ph_info
              and 0 in new.link_keys, repr(left))
        check("T11 a reading list says it stopped, and how to finish it",
              "PdfPane was reloaded" in new._foot_text()
              and "Find All again to finish it" in new._foot_text(),
              new._foot_text())
        M.tick()
        check("T11 adopted by its Viewer at the next poll, not reading",
              s.v.list_subscription(new.token) is new.sub
              and new.sub is not None and not new.sub.reading, "")
    finally:
        s.close()


@row("T12")
def _():
    """A frozen or a declined link press opens its stored absolute path
    at line:col, for the hostile paths of S3. Revert: a re-lookup instead
    of the stored answer."""
    s = TabScene(sidecar=True)
    try:
        look = Lookups(s.v).install()
        lst = s.lst()
        tab = s.tab()
        look.pending[:] = []
        for index, path in enumerate(HOSTILE):
            MP.plant(lst, index, ("source", path, 12, 1, False))
        s.v._enter(declined.CHANGED, s.v.disk[1])
        asked = len(look.asked)
        for index, path in enumerate(HOSTILE):
            del s.window.opened[:]
            MP.double_click(tab, MP.link_point(tab, lst, index))
            check("T12 declined: %s opens at 12:1" % ntpath.basename(path),
                  s.window.opened == [("%s:12:1" % path,
                                       sublime.ENCODED_POSITION)],
                  repr(s.window.opened))
        s.v._enter(declined.CLAIMED, s.v.disk[1])
        new_version(s.v)
        s.v._lists_reclaimed()
        sublime.drain()
        for index, path in enumerate(HOSTILE):
            del s.window.opened[:]
            content = link_of(tab, lst, index)
            MP.double_click(tab, MP.link_point(tab, lst, index))
            base = ntpath.basename(path) if "\\" in path \
                else os.path.basename(path)
            check("T12 frozen: %s opens at 12:1, its text as it is"
                  % ntpath.basename(path),
                  s.window.opened == [("%s:12:1" % path,
                                       sublime.ENCODED_POSITION)]
                  and content == base + ":12", repr(s.window.opened))
        check("T12 nothing looked up again", len(look.asked) == asked,
              "%d -> %d" % (asked, len(look.asked)))
    finally:
        V.synctex_tool = REAL_TOOL
        s.close()


@row("T13")
def _():
    """Every answer is in pdf_pane_matches_sources within 2 s, and at the
    freeze; the paths absolute as found; a .tex on another drive and a UNC
    path store fine -- fed through ntpath, so a relpath fails here too.
    Revert: relpath reintroduced."""
    s = TabScene(needles={p: 1 for p in range(10)}, n_pages=10)
    clock = [1000.0]
    real_clock, real_os = M._clock, M.os
    try:
        M._clock = lambda: clock[0]
        # The module's os.path is Windows' for this row: what a link stores
        # is checked against ntpath, so a relpath across drives raises here
        # as it does on Windows (TAB-13).
        M.os = types.SimpleNamespace(**{k: getattr(os, k) for k in dir(os)
                                        if not k.startswith("__")})
        M.os.path = ntpath
        look = Lookups(s.v).install()
        tab = s.tab()
        answers = ["D:\\proj\\ch 1.tex", "\\\\wsl.localhost\\Ubuntu\\home\\x"
                   "\\ch 2.tex", "C:\\Users\\x\\Git Repos\\ch 3.tex"]
        M.tick()
        for index, path in enumerate(answers):
            settle(s.v, lambda: look.pending, 2)
            look.pending.pop(0)(("source", path, 4 + index, 1, False))
        clock[0] += 1.9
        M.tick()
        early = tab.settings().get(M.SOURCES_SETTING)
        clock[0] += 0.1
        M.tick()
        stored = tab.settings().get(M.SOURCES_SETTING)
        check("T13 batched, not per answer: in the setting within 2 s",
              early == [] and len(stored) >= 3, "early=%s stored=%s"
              % (early, stored))
        check("T13 absolute paths as found, another drive and UNC fine",
              [entry[1] for entry in stored[:3]] == ["source"] * 3
              and [entry[2] for entry in stored[:3]] == answers
              and [entry[3] for entry in stored[:3]] == [4, 5, 6],
              repr(stored))
        settle(s.v, lambda: look.pending, 2)
        look.pending.pop(0)(("source", answers[0], 9, 1, False))
        M.os = real_os
        new_version(s.v)
        s.v._lists_reclaimed()
        sublime.drain()
        at_freeze = tab.settings().get(M.SOURCES_SETTING)
        check("T13 at the freeze, every answer stored", len(at_freeze) == 4
              and at_freeze[3][3] == 9, repr(at_freeze))
    finally:
        M._clock, M.os = real_clock, real_os
        V.synctex_tool = REAL_TOOL
        s.close()


@row("T14")
def _():
    """A Split View clone of a tab (bare: no settings, regions or status,
    RT4) gets them at the first of on_activated / on_clone; each later
    batch reaches every view; closing the original with the clone left
    keeps the list reading and its status true. Reverts: keyed by view;
    re-apply only at on_clone."""
    s = TabScene(press=False, needles={p: 1 for p in range(60)}, n_pages=60)
    try:
        s.backend.delay = 0.02
        s.focus(s.view)
        F.act(s.window, "all")
        settle(s.v, lambda: s.lst() is not None and 3 < len(s.lst().rows)
               < 30, 20)
        lst = s.lst()
        tab = s.tab()
        at_activation = {}
        real_clone = listener.on_clone

        def on_clone(view):
            # What on_activated(clone), which comes first (RT4), left.
            at_activation.setdefault("settings", unwrap(view).settings().get(
                M.TAB_SETTING))
            at_activation.setdefault("regions", set(unwrap(view).regions))
            real_clone(view)
        listener.on_clone = on_clone
        try:
            clone = s.window.split_view(tab)
        finally:
            del listener.on_clone
        lst._tab_status("PdfPane: a line")
        check("T14 the clone dressed at its on_activated, before on_clone: "
              "settings, outlines; a one-shot line on both views",
              at_activation.get("settings") is True
              and at_activation.get("regions") == set(tab.regions)
              and clone.settings().get(M.SETTING) is True
              and set(clone.regions) == set(tab.regions)
              and clone._st.get(M.TAB_STATUS) == "PdfPane: a line"
              and tab._st.get(M.TAB_STATUS) == "PdfPane: a line",
              "%s regions %s/%s status %r" % (
                  at_activation, sorted(clone.regions), sorted(tab.regions),
                  clone._st.get(M.TAB_STATUS)))
        settle(s.v, s.finished, 30)
        check("T14 each later batch reaches every view",
              set(clone.regions) == set(tab.regions)
              and len(outlines(tab)) == lst.batches, "%d / %d" % (
                  len(clone.regions), len(tab.regions)))
        # The original closed mid-read, the clone left.
        s2 = TabScene(press=False, needles={p: 1 for p in range(60)},
                      n_pages=60, window=TabWindow())
        s2.backend.delay = 0.02
        s2.focus(s2.view)
        F.act(s2.window, "all")
        settle(s2.v, lambda: s2.lst() is not None and 3 < len(s2.lst().rows)
               < 30, 20)
        lst2 = s2.lst()
        tab2 = s2.tab()
        clone2 = s2.window.split_view(tab2)
        s2.window.close_view(tab2)
        settle(s2.v, s2.finished, 30)
        check("T14 the original closed: the list reads on through the clone, "
              "its status true", M._TABS.get(clone2.buffer_id()) is lst2
              and not lst2.retired and lst2.status.state == listing.DONE
              and unwrap(lst2.panel) is clone2
              and "60 matches on 60 pages" in plain(
                  clone2.store.ph_info[lst2.foot_id][1]), "")
        s2.close()
    finally:
        s.close()


@row("T15")
def _():
    """A tab dragged to another window keeps its List (the buffer token);
    previews whenever its PDF is in sight -- asked at every preview, so a
    keyed move_to_group, which fires no move event (RT5), needs no hook;
    a panel list opened in the old window does not unsubscribe it. Revert:
    the token keyed by window."""
    s = TabScene(press=False, needles={p: 1 for p in range(60)}, n_pages=60)
    try:
        s.backend.delay = 0.02
        s.focus(s.view)
        F.act(s.window, "all")
        settle(s.v, lambda: s.lst() is not None and 3 < len(s.lst().rows)
               < 30, 20)
        lst = s.lst()
        tab = s.tab()
        window2 = TabWindow()
        s.window.drag_to(tab, window2)
        check("T15 dragged: the same List, its window followed",
              M._TABS.get(tab.buffer_id()) is lst and lst.window is window2
              and s.v.list_subscription(lst.token) is lst.sub, "")
        # A panel list in the old window: the tab keeps reading.
        setting("panel")
        s.focus(s.view)
        F.act(s.window, "all")
        settle(s.v, lambda: M._LISTS.get(s.window.id()) is not None, 5)
        settle(s.v, s.finished, 30)
        check("T15 a panel in the old window leaves the tab subscribed",
              lst.status.state == listing.DONE and len(lst.rows) == 60,
              "%s rows=%d" % (lst.status.state, len(lst.rows)))
        M._LISTS[s.window.id()].retire(destroy=True)
        y = s.view.viewport_position()
        at_tab_row(s, 7)
        check("T15 in window 2, the PDF in sight in window 1: it previews",
              s.v._previewed is not None and s.view.viewport_position() != y,
              "")
        window2.move_to_group(tab, 1)
        y = s.view.viewport_position()
        at_tab_row(s, 9)
        check("T15 a keyed move (no move event): still the same list, "
              "previewing", M._TABS.get(tab.buffer_id()) is lst
              and s.v._previewed[1] == lst.rows[9].page, "")
    finally:
        s.close()


@row("T16")
def _():
    """The buffer's last view closed mid-read: unsubscribed at on_close,
    the closed flag set, no more writes although the view stays
    is_valid() (RT7); the Viewer with no subscribers stops listing; an
    unsubscription that leaves a list unfinished re-says a stopped line.
    Reverts: open tested by is_valid(); no state_changed at
    unsubscription."""
    s = TabScene(press=False, needles={p: 1 for p in range(60)}, n_pages=60)
    try:
        s.backend.delay = 0.02
        s.focus(s.view)
        F.act(s.window, "all")
        settle(s.v, lambda: s.lst() is not None and 3 < len(s.lst().rows)
               < 30, 20)
        lst = s.lst()
        tab = s.tab()
        s.window.close_view(tab)
        writes = tab.writes
        reads = len(s.backend.xml_pages())
        pump(s.v, 0.4)
        check("T16 closed mid-read: unsubscribed, the closed flag, no write "
              "though still valid", tab.is_valid() and lst.closed
              and lst.retired and s.v.list_subscription(lst.token) is None
              and tab.writes == writes and lst.token not in s.v._lists,
              "valid=%s writes %d -> %d" % (tab.is_valid(), writes,
                                            tab.writes))
        check("T16 the Viewer with no subscribers stops listing",
              not s.v._listing and not s.v._xml_list
              and len(s.backend.xml_pages()) <= reads + 8, "%d -> %d"
              % (reads, len(s.backend.xml_pages())))
    finally:
        s.close()
    s = TabScene(press=False, needles={p: 1 for p in range(60)}, n_pages=60)
    try:
        s.backend.delay = 0.02
        s.focus(s.view)
        F.act(s.window, "all")
        settle(s.v, lambda: s.lst() is not None and 3 < len(s.lst().rows)
               < 30, 20)
        lst = s.lst()
        s.v.list_close(lst.token, listing.REPLACED)
        check("T16 an unsubscription leaving it unfinished says stopped",
              lst.status.state == listing.STOPPED
              and listing.REPLACED in lst._foot_text(), lst._foot_text())
    finally:
        s.close()


@row("T16b")
def _():
    """Find All in b.pdf with tab A of a.pdf reading in the same window: A
    keeps its subscription and reads on (TAB-2). Revert: a window-keyed
    token."""
    s = TabScene(press=False, needles={p: 1 for p in range(60)}, n_pages=60)
    try:
        s.backend.delay = 0.02
        s.focus(s.view)
        F.act(s.window, "all")
        settle(s.v, lambda: s.lst() is not None and 3 < len(s.lst().rows)
               < 30, 20)
        a = s.lst()
        backend_b = FakeBackend({1: 1, 2: 1})
        view_b, v_b = fake_tab(s.window, 4, backend_b, name="b doc.pdf")
        s.focus(view_b)
        F.act(s.window, "all")
        settle(v_b, lambda: any(t.identity.buffer == v_b.buffer_id()
                                for t in M._TABS.values()), 10)
        settle(s.v, s.finished, 30)
        check("T16b A keeps its subscription and finishes",
              a.status.state == listing.DONE and len(a.rows) == 60
              and len(M._TABS) == 2, "%s rows=%d tabs=%d" % (
                  a.status.state, len(a.rows), len(M._TABS)))
        MP.done_closing(v_b)
        s.window.remove(view_b)
    finally:
        s.close()


@row("T17")
def _():
    """`keep in a tab`: the List moves (no page read again), its links
    written to the tab's sources at once, its identity mirror written
    (ID-4, I9), the background lookups start, the panel destroyed; on a
    stale panel the tab opens frozen, "the PDF changed". Reverts: panel
    emptied, not destroyed; links not written."""
    s = TabScene(form="panel", needles={p: 1 for p in range(30)},
                 n_pages=30, sidecar=True)
    try:
        look = s.look
        lst = M._LISTS[s.window.id()]
        panel = s.window.panels[M.NAME]
        M.tick()
        look.answer_all(("source", HOSTILE[0], 5, 1, False))
        M.tick()
        look.answer_all(("source", HOSTILE[0], 6, 1, False))
        found = dict(lst.sources)
        s.focus(panel)
        panel.press(3 + M.List.FIRST_ROW_LINE)
        caret_tick()
        head = panel.phantom_info[lst.head_id]
        check("T17 the panel's header carries `keep in a tab`",
              'href="keep"' in head[1] and head[3] is not None, head[1])
        reads = len(s.backend.reads)
        text = panel.text
        head[3]("keep")
        new = s.lst()
        tab = s.tab()
        check("T17 the list moved into a tab, nothing read again",
              new is not None and len(new.rows) == 30 and tab.text == text
              and len(s.backend.reads) == reads
              and s.v.list_subscription(new.token) is new.sub
              and new.sub is not None and new.sub.sink is new,
              "reads %d -> %d" % (reads, len(s.backend.reads)))
        check("T17 the panel destroyed, not emptied",
              M.NAME in s.window.destroyed and s.window.id() not in M._LISTS
              and lst.retired, repr(s.window.destroyed))
        stored = tab.settings().get(M.SOURCES_SETTING)
        mirror = tab.settings().get(M.STATE_SETTING)["identity"]
        check("T17 its links in the sources at once, its mirror written",
              len(stored) == len(found) and mirror == M._projection(
                  new.identity) and isinstance(mirror["claim"][0], str),
              "%d stored, mirror=%s" % (len(stored), mirror))
        check("T17 the caret's row and the links kept",
              tab.caret_line() == 3 + M.List.FIRST_ROW_LINE
              and set(found) <= set(new.link_keys)
              and all(MP.underlined(tab, new, i) == ["ch 1.tex:%d"
                                                     % found[i][2]]
                      for i in found), "")
        asked = len(look.asked)
        M.tick()
        check("T17 the background lookups start", len(look.asked) > asked
              and look.asked[-1][0] not in [r.page for i, r in enumerate(
                  new.rows) if i in found], repr(look.asked[asked:]))
    finally:
        V.synctex_tool = REAL_TOOL
        s.close()
    # A stale panel: the tab opens frozen.
    s = TabScene(form="panel")
    try:
        lst = M._LISTS[s.window.id()]
        panel = s.window.panels[M.NAME]
        s.focus(s.view)
        s.window.run_command("hide_panel", {"panel": M.PANEL})
        new_version(s.v)
        s.v._lists_reclaimed()
        sublime.drain()
        stale = lst.stale
        panel.phantom_info[lst.head_id][3]("keep")
        new = s.lst()
        check("T17 a stale panel kept: a frozen tab, 'the PDF changed'",
              stale and new is not None and new.frozen is not None
              and new.frozen["cause"] == "changed"
              and s.tab().name().endswith("(old)"), "")
    finally:
        s.close()


@row("T18")
def _():
    """The tab's half: in every reads state a found link opens and a live
    row follows, no dialog, nothing read; the link's text the same in
    every state, the header and foot saying `source links: from the build
    of ...` outside claimed and not inside (C73); in a frozen tab rows
    inert and only links open. Revert: the state check kept for links."""
    for state in ("changed", "writing", "reloading", "gone", "paused"):
        s = TabScene(sidecar=True)
        try:
            lst = s.lst()
            tab = s.tab()
            MP.plant(lst, 0, ("source", "/a/b.tex", 7, 1, False))
            before = plain(link_of(tab, lst, 0))
            ends_before = lst._head_text() + lst._foot_text()
            if state == "paused":
                s.v._pause()
            else:
                s.v._enter(state, s.v.disk[1])
            M.tick()
            during = plain(link_of(tab, lst, 0))
            ends_during = lst._head_text() + lst._foot_text()
            reads, renders = len(s.backend.reads), s.backend.renders
            asked = []
            P.sublime.ok_cancel_dialog = lambda *a, **k: asked.append(a) \
                or True
            MP.double_click(tab, MP.link_point(tab, lst, 0))
            at_tab_row(s, 2)
            P.PdfPaneMatchesFollowCommand(tab).run(None)
            s.v._enter(declined.CLAIMED, s.v.disk[1])
            M.tick()
            after = plain(link_of(tab, lst, 0))
            ends_after = lst._head_text() + lst._foot_text()
            line = "source links: from the build of 14 Nov "
            check("T18 %s: the link opens, a row follows, nothing read; "
                  "the build in the header and foot, and back" % state,
                  s.window.opened[-1][0] == "/a/b.tex:7:1" and asked == []
                  and len(s.backend.reads) == reads
                  and s.backend.renders == renders
                  and s.window.focused is s.view
                  and before == during == after == "b.tex:7"
                  and line not in ends_before and line not in ends_after
                  and ends_during.count(line) == 2,
                  "%s | %s | %s" % (ends_before, ends_during, ends_after))
        finally:
            s.close()


@row("T19")
def _():
    """One-shot lines: the not-in-sight line on the tab (RT6: it shows
    while the tab has the keyboard), the follow's on the PDF tab's
    pdfpane_find. Revert: the not-in-sight line put on the PDF tab."""
    s = TabScene()
    try:
        tab = s.tab()
        s.window.selected[0] = {tab.id()}
        at_tab_row(s, 2)
        check("T19 not in sight: the line on the tab, not on the PDF",
              tab._st.get(M.TAB_STATUS, "").startswith(
                  "PdfPane: the PDF is not in sight")
              and "not in sight" not in (s.view._st.get("pdfpane_find")
                                         or ""), repr(tab._st))
        P.PdfPaneMatchesFollowCommand(tab).run(None)
        check("T19 the follow's line on the PDF tab's pdfpane_find",
              "needle" in (s.view._st.get("pdfpane_find") or ""),
              repr(s.view._st.get("pdfpane_find")))
    finally:
        s.close()


def heir_of(s, clone):
    """The Viewer a hand-over gives the clone (finish_hand_over's attach):
    its own claim of the file, its lists adopted at its load."""
    heir = V.Viewer(clone, s.v.path, s.backend)
    V.VIEWERS[clone.id()] = heir
    heir.layout = s.v.layout
    heir.width = s.v.width
    heir._claim(os.stat(s.v.path))
    heir._lists_adopt()
    clone.settings().set("pdf_pane", True)
    clone.settings().set("pdf_pane_path", s.v.path)
    return heir


@row("T20")
def _():
    """A hand-over to a clone with the claim unchanged: the tab carries
    (rows, caret, links), rebinds to the heir, previews and follows; with a
    different claim it freezes "before the PDF changed". Revert: freeze on
    every hand-over."""
    for variant in ("same", "changed"):
        s = TabScene(sidecar=True)
        try:
            lst = s.lst()
            tab = s.tab()
            MP.plant(lst, 0, ("source", "/a/b.tex", 7, 1, False))
            clone = clone_of(s.window, s.view, group=1)
            s.window.selected[1] = {clone.id()}
            s.v._list_heir = lambda: clone
            if variant == "changed":
                new_version(s.v)        # the heir claims the new file
            s.v.close()
            s.window.remove(s.view)
            V.CLOSED.add(s.view.id())
            M.view_closed(sublime.fresh(s.view))
            heir = heir_of(s, clone)
            if variant == "changed":
                check("T20 another claim: the tab freezes 'before the PDF "
                      "changed'", lst.frozen is not None
                      and lst.frozen["cause"] == "changed", "")
                continue
            y = clone.viewport_position()
            at_tab_row(s, 3)
            check("T20 the claim unchanged: carried, rebound to the heir, "
                  "previews", lst.frozen is None and len(lst.rows) == 7
                  and heir.list_subscription(lst.token) is lst.sub
                  and lst.identity.viewer is heir and 0 in lst.link_keys
                  and clone.viewport_position() != y, "")
            P.PdfPaneMatchesFollowCommand(tab).run(None)
            check("T20 and follows into the heir", s.window.focused is clone
                  and heir._previewed is not None, "")
        finally:
            V.VIEWERS.pop(clone.id(), None)
            s.close()


@row("T20b")
def _():
    """A hand-over (claim unchanged) while the tab reads: it stops with
    `stopped at page N: the PDF moved to its other view -- search
    "needle" and Find All again to finish it`; Find All continues it from
    its frontier on the heir (C42). Revert: no stop line."""
    s = TabScene(press=False, needles={p: 1 for p in range(60)}, n_pages=60)
    try:
        s.backend.delay = 0.02
        s.focus(s.view)
        F.act(s.window, "all")
        settle(s.v, lambda: s.lst() is not None and 3 < len(s.lst().rows)
               < 30, 20)
        lst = s.lst()
        clone = clone_of(s.window, s.view, group=1)
        s.window.selected[1] = {clone.id()}
        s.v._list_heir = lambda: clone
        s.v.close()
        s.window.remove(s.view)
        V.CLOSED.add(s.view.id())
        M.view_closed(sublime.fresh(s.view))
        at_close = lst._foot_text()
        check("T20b at the close, before the heir has loaded: stopped, not "
              "reading", "the PDF moved to its other view" in at_close,
              at_close)
        heir = heir_of(s, clone)
        line = lst._foot_text()
        check("T20b it stopped, the way on said",
              re.match(r'stopped at page \d+: the PDF moved to its other view'
                       r' -- .* -- search "needle" and Find All again to '
                       r'finish it$', line) is not None, line)
        frontier = lst.status.frontier
        before = len(s.backend.xml_pages())
        heir.search = None
        s.view = clone
        s.v = heir
        s.focus(clone)
        heir.start_search("needle")
        s.find_all("needle")
        again = s.backend.xml_pages()[before:]
        check("T20b Find All continues it on the heir from its frontier",
              s.lst() is lst and len(lst.rows) == 60 and again
              and min(again) >= frontier, "frontier %d, read from %s"
              % (frontier, min(again) if again else None))
    finally:
        V.VIEWERS.pop(clone.id(), None)
        s.close()


@row("E10")
def _():
    """The exit-close sweep's E10 (rig: reproduced 3/3 on 4215, 1/1 on
    4213): the original closes while its tab reads, and the heir -- its
    Split View clone, given the keys by the real on_pre_close -- gets NO
    Viewer ("no renderer yet": discovery has no renderer); the list is
    parked for it, "the PDF moved to its other view". Once the buffer's
    last view closes, no Viewer can adopt it: the tab freezes as the PDF's
    close freezes it, "frozen: as read before fake doc.pdf was closed",
    and nothing stays parked. Arms: reading; finished before the hand-over
    (no moved line, the same freeze); a Viewer comes to the heir later
    (heir_of, as a Reload's or discovery's attach gives one): adopted, not
    frozen, Find All goes on; a second clone is left when the heir closes:
    still parked (it is the heir now), frozen at ITS close.
    Reverts: on_close not telling the parked lists (the tab keeps the moved
    line); the parked lists told at the "no renderer" return (frozen while
    a Viewer can still come); the other-view test dropped (frozen while
    the second clone is open)."""
    for arm in ("reading", "finished", "a Viewer comes", "a second clone"):
        s = TabScene(press=False, needles={p: 1 for p in range(60)},
                     n_pages=60)
        discovery = V._backend, V._backend_error
        clone = None
        try:
            s.backend.delay = 0.001 if arm == "finished" else 0.02
            s.focus(s.view)
            F.act(s.window, "all")
            if arm == "finished":
                settle(s.v, s.finished, 20)
            else:
                settle(s.v, lambda: s.lst() is not None
                       and 3 < len(s.lst().rows) < 30, 20)
            lst = s.lst()
            clone = clone_of(s.window, s.view, group=1)
            second = clone_of(s.window, s.view, group=1, select=False) \
                if arm == "a second clone" else None
            # No renderer at the hand-over: its location answered with
            # none (the tool map's W4: a heir of a location not answered
            # yet waits for it instead, with no line).
            V._backend, V._backend_error = None, "none here"
            s.window.close_view(s.view)
            moved = lst._foot_text()
            check("E10 %s: the heir got no Viewer, the list parked for it, "
                  "not frozen" % arm, V.for_view(clone) is None
                  and "no renderer yet" in clone._st.get("pdfpane_err", "")
                  and bool(V._LIST_HEIRS) and lst.frozen is None
                  and lst.sub is not None
                  and (("the PDF moved to its other view" in moved)
                       == (arm != "finished")), moved)
            if arm == "a Viewer comes":
                V._backend, V._backend_error = s.backend, None
                heir = heir_of(s, clone)
                check("E10 a Viewer comes: the heir adopts the list, not "
                      "frozen", lst.frozen is None and not V._LIST_HEIRS
                      and heir.list_subscription(lst.token) is lst.sub
                      and lst.identity.viewer is heir, lst._foot_text())
                frontier = lst.status.frontier
                before = len(s.backend.xml_pages())
                s.view, s.v = clone, heir
                s.focus(clone)
                heir.start_search("needle")
                s.find_all("needle")
                again = s.backend.xml_pages()[before:]
                check("E10 a Viewer comes: Find All finishes it on the heir",
                      s.lst() is lst and len(lst.rows) == 60
                      and lst.frozen is None and again
                      and min(again) >= frontier, lst._foot_text())
                continue
            s.window.close_view(clone)
            if second is not None:
                check("E10 a second clone left: it is the heir now, the list "
                      "still parked, not frozen",
                      lst.frozen is None and bool(V._LIST_HEIRS)
                      and second.settings().get("pdf_pane_path") == s.v.path
                      and lst.pdf_view_id == second.id(), lst._foot_text())
                s.window.close_view(second)
            foot = lst._foot_text()
            check("E10 %s: the last view closed: frozen as the PDF closed, "
                  "nothing parked" % arm, lst.frozen is not None
                  and lst.frozen["cause"] == M.FROZE_CLOSED
                  and lst.sub is None and not V._LIST_HEIRS
                  and foot.startswith("frozen: as read before fake doc.pdf "
                                      "was closed (")
                  and ("unfinished" in foot) == (arm != "finished")
                  and foot.endswith("open it and Find All again"), foot)
        finally:
            V._backend, V._backend_error = discovery
            V._LIST_HEIRS.clear()
            if clone is not None:
                V.VIEWERS.pop(clone.id(), None)
            s.close()


def _e10_parked(form="tab", second_clone=False):
    """The E10 state: a list reading, the original closed (ctrl+w) with no
    renderer, its Split View clone the Viewer-less heir the list is parked
    for. (scene, list, clone, second clone or None, discovery)."""
    s = TabScene(press=False, needles={p: 1 for p in range(60)}, n_pages=60,
                 form=form)
    discovery = V._backend, V._backend_error
    s.backend.delay = 0.02
    s.focus(s.view)
    F.act(s.window, "all")

    def lst():
        return M._LISTS.get(s.window.id()) if form == "panel" else s.lst()
    settle(s.v, lambda: lst() is not None and 3 < len(lst().rows) < 30, 20)
    clone = clone_of(s.window, s.view, group=1)
    second = clone_of(s.window, s.view, group=1, select=False) \
        if second_clone else None
    V._backend, V._backend_error = None, None
    s.window.close_view(s.view)
    return s, lst(), clone, second, discovery


class _Hooks:
    """Counts the close hooks PdfPane's listener is handed while in use,
    and passes each on (the instrument: Close Selected Tabs fires no
    on_pre_close and no on_close)."""

    NAMES = ("on_pre_close", "on_close", "on_close_buffer")

    def __enter__(self):
        self.seen = {name: 0 for name in self.NAMES}
        for name in self.NAMES:
            real = getattr(listener, name, None)
            if real is None:
                continue

            def counted(*args, _name=name, _real=real):
                self.seen[_name] += 1
                return _real(*args)
            setattr(listener, name, counted)
        return self

    def __exit__(self, *exc):
        for name in self.NAMES:
            listener.__dict__.pop(name, None)


@row("E10CS")
def _():
    """E10-CS (closesel rig: reproduced 4/4 on 4215, 1/1 on 4213 at
    f364f69): the Viewer-less heir a Find All list is parked for (E10) is
    closed by Close Selected Tabs, which fires NO on_pre_close and NO
    on_close; the buffer's on_close_buffer comes, after the post-command or
    before it. The list freezes as at the PDF's close, nothing stays
    parked -- the same as E10's ctrl+w. Arms: the post first; the buffer
    first; the heir with another tab selected (two buffers closed); a
    second clone left open (no on_close_buffer for the PDF: still parked,
    not frozen); the panel form (the panel goes, nothing parked); a window
    close of the heir -- on_pre_close and on_close, the heir listed until
    the act ends, NO on_close_buffer (unmeasured there): frozen at its
    on_close.
    Reverts: the on_close_buffer call removed (the tab keeps the moved
    line); the on_close call removed (the window close keeps it)."""
    for arm in ("post first", "buffer first", "with another tab",
                "a second clone left", "panel", "window close"):
        form = "panel" if arm == "panel" else "tab"
        s, lst, clone, second, discovery = _e10_parked(
            form, second_clone=arm == "a second clone left")
        try:
            if form == "panel":
                check("E10CS panel: the panel follows the heir, parked",
                      not lst.retired and lst.pdf_view_id == clone.id()
                      and bool(V._LIST_HEIRS), lst.status and lst.status.line)
            else:
                check("E10CS %s: parked for the heir, the moved line" % arm,
                      lst.frozen is None and bool(V._LIST_HEIRS)
                      and V.for_view(clone) is None
                      and "the PDF moved to its other view"
                      in lst._foot_text(), lst._foot_text())
            with _Hooks() as hooks:
                if arm == "window close":
                    handle = sublime.fresh(unwrap(clone))
                    listener.on_pre_close(handle)
                    listener.on_close(handle)
                    s.window.remove(unwrap(clone))
                    unwrap(clone)._window = None
                elif arm == "with another tab":
                    other = s.window.add(FakeTab(), 1, select=False)
                    s.window.close_selected([clone, other])
                else:
                    s.window.close_selected(
                        [clone], buffers_first=arm == "buffer first")
            if arm != "window close":
                check("E10CS %s: Close Selected fired no on_pre_close, no "
                      "on_close (the instrument)" % arm,
                      hooks.seen["on_pre_close"] == hooks.seen["on_close"]
                      == 0, repr(hooks.seen))
            closed_buffers = hooks.seen["on_close_buffer"]
            if arm == "a second clone left":
                check("E10CS a second clone left: no on_close_buffer, still "
                      "parked, not frozen", closed_buffers == 0
                      and lst.frozen is None and bool(V._LIST_HEIRS),
                      "%r %s" % (hooks.seen, lst._foot_text()))
                s.window.close_view(second)
            elif arm == "panel":
                check("E10CS panel: the heir closed: the panel goes, "
                      "nothing parked", lst.retired and not V._LIST_HEIRS,
                      "retired=%s parked=%s hooks=%r" % (
                          lst.retired, bool(V._LIST_HEIRS), hooks.seen))
                continue
            elif arm == "window close":
                check("E10CS window close: no on_close_buffer (the "
                      "instrument)", closed_buffers == 0, repr(hooks.seen))
            else:
                check("E10CS %s: on_close_buffer once per closed buffer "
                      "(the instrument)" % arm, closed_buffers
                      == (2 if arm == "with another tab" else 1),
                      repr(hooks.seen))
            sublime.drain()
            foot = lst._foot_text()
            check("E10CS %s: no view of the PDF left: frozen as the PDF "
                  "closed, nothing parked" % arm, lst.frozen is not None
                  and lst.frozen["cause"] == M.FROZE_CLOSED
                  and lst.sub is None and not V._LIST_HEIRS
                  and foot.startswith("frozen: as read before fake doc.pdf "
                                      "was closed (")
                  and "unfinished" in foot
                  and foot.endswith("open it and Find All again"),
                  foot + " | parked=%s" % bool(V._LIST_HEIRS))
        finally:
            V._backend, V._backend_error = discovery
            V._LIST_HEIRS.clear()
            for view in (clone, second):
                if view is not None:
                    V.VIEWERS.pop(view.id(), None)
            s.close()


@row("E10K")
def _():
    """E10K (the E10 review's item 4, his "fix it" 2026-11-24): the
    Viewer-less heir a Find All list is parked for (E10) gets a Viewer as
    an attach with _kept as its on_error gives it (a Reload's, the
    hand-over's), and its load FAILS -- a load error, a locked file -- or
    attach finds the file missing (say_missing). The heir tab stays open
    with its own line, so the tab must not say the PDF "was closed": it
    freezes "as read before fake doc.pdf could not be opened" / "went
    missing", with that cause's way on, nothing parked, the rows kept (a
    follow brings the heir tab, as at a close). Control: the heir closed
    by ctrl+w still freezes "was closed".
    Reverts: _kept closing the Viewer with no cause (frozen "was closed"
    while the heir is open); the missing branch telling CLOSED."""
    path = None
    for arm in ("a load error", "a locked file", "missing", "ctrl+w"):
        s, lst, clone, second, discovery = _e10_parked()
        path = s.v.path
        aside = path + ".aside"
        try:
            check("E10K %s: parked for the heir (the instrument)" % arm,
                  lst.frozen is None and bool(V._LIST_HEIRS)
                  and V.for_view(clone) is None, lst._foot_text())
            if arm == "ctrl+w":
                s.window.close_view(clone)
            else:
                V._backend, V._backend_error = s.backend, None

                def geometry(pdf, password=None, arm=arm, **kw):
                    if arm == "a locked file":
                        raise R.PasswordRequired("fake doc.pdf needs a "
                                                 "password")
                    raise R.RendererError("mupdf: cannot open fake doc.pdf")
                s.backend.geometry = geometry
                if arm == "missing":
                    # attach's missing branch, before any Viewer is made.
                    os.rename(path, aside)
                    V.attach(clone, on_error=V._kept)
                else:
                    # attach's end, past prepare_view (which the fakes do
                    # not carry): the heir's Viewer, its load's failure
                    # answered by _kept.
                    heir = V.Viewer(clone, path, s.backend)
                    V.VIEWERS[clone.id()] = heir
                    heir.start(on_error=lambda message: V._kept(
                        clone, path, message, True))
                settle(s.v, lambda: lst.frozen is not None
                       or clone._st.get("pdfpane_err"), 10)
                sublime.drain()
                said = clone._st.get("pdfpane_err") or ""
                check("E10K %s: the heir tab is open, saying why"
                      % arm, any(v.id() == clone.id()
                                 for v in s.window.views())
                      and V.for_view(clone) is None
                      and ({"a load error": "could not open fake doc.pdf",
                            "a locked file": "needs a password",
                            "missing": "is not there right now"}[arm]
                           in said), said)
            foot = lst._foot_text()
            # The causes' strings by getattr: master's core has neither,
            # and its red must be the line, not an AttributeError.
            unopened = getattr(M, "FROZE_UNOPENED", "unopened")
            cause, phrase, way = {
                "a load error": (unopened, "could not be opened",
                                 "its tab says why; once it opens, Find "
                                 "All again"),
                "a locked file": (unopened, "could not be opened",
                                  "its tab says why; once it opens, Find "
                                  "All again"),
                "missing": (getattr(M, "FROZE_MISSING", "missing"),
                            "went missing",
                            "once it is back, Reload its tab and Find All "
                            "again"),
                "ctrl+w": (M.FROZE_CLOSED, "was closed",
                           "open it and Find All again")}[arm]
            check("E10K %s: frozen 'as read before fake doc.pdf %s', its way "
                  "on, nothing parked, the rows kept" % (arm, phrase),
                  lst.frozen is not None and lst.frozen["cause"] == cause
                  and lst.sub is None and not V._LIST_HEIRS
                  and foot.startswith("frozen: as read before fake doc.pdf "
                                      "%s (" % phrase)
                  and "unfinished" in foot and foot.endswith(way)
                  and (arm == "ctrl+w") == ("was closed" in foot)
                  and lst.reopens(),
                  foot + " | parked=%s" % bool(V._LIST_HEIRS))
            if arm != "ctrl+w":
                check("E10K %s: the tab's header says the same" % arm,
                      ("before fake doc.pdf %s (" % phrase)
                      in lst._head_text() and "was closed"
                      not in lst._head_text(), lst._head_text())
        finally:
            if os.path.exists(aside):
                os.rename(aside, path)
            s.backend.__dict__.pop("geometry", None)
            V._backend, V._backend_error = discovery
            V._LIST_HEIRS.clear()
            V.VIEWERS.pop(clone.id(), None)
            s.close()


def _expire(view):
    """A view Close Selected Tabs closed is invalid 11-37 ms after the
    command (closesel rig, 4215 + 4213), long before anything later: what
    RT7's next tab does to a closed tab -- invalid, out of its buffer's
    views -- done now."""
    target = unwrap(view)
    target.valid = False
    if target in target.store._views:
        target.store._views.remove(target)
    if target in CLOSED_VALID:
        CLOSED_VALID.remove(target)


def _no_close_hooks(label, hooks):
    check("%s: Close Selected fired no on_pre_close, no on_close (the "
          "instrument)" % label,
          hooks.seen["on_pre_close"] == hooks.seen["on_close"] == 0,
          repr(hooks.seen))


@row("CS1")
def _():
    """Close Selected S1 (closesel rig2: reproduced 3/3 on 4215, 1/1 on
    4213 at f364f69): the results tab closed by Close Selected Tabs with
    another tab, its PDF left open. As ctrl+w (T16): the list ends -- out
    of _TABS, its tick no more -- and Find All of the same query opens a
    new, live tab, so its line 'the list is in its tab' is true. Arms: the
    post-command first, on_close_buffer first, the tab dead by the post
    (buffer_id 0 there), ctrl+w (the control).
    Reverts: the post-command's view_gone call removed (the old list kept
    and ticking, no new tab, the line false); the buffer id read at the
    post instead of at the pre (the dead arm: the list never ends)."""
    for arm in ("close selected", "buffer first", "dead by the post",
                "ctrl+w"):
        label = "CS1 %s" % arm
        s = TabScene(needles={1: 1, 3: 1}, n_pages=12)
        try:
            lst = s.lst()
            tab = s.tab(lst)
            with _Hooks() as hooks:
                if arm == "ctrl+w":
                    s.window.close_view(tab)
                else:
                    other = s.window.add(FakeTab(), 0, select=False)
                    s.window.close_selected(
                        [tab, other], buffers_first=arm == "buffer first",
                        dead_by_post=arm == "dead by the post")
            _expire(tab)
            if arm != "ctrl+w":
                _no_close_hooks(label, hooks)
            ticked = [0]
            real_tick = lst.tick

            def counted():
                ticked[0] += 1
                return real_tick()
            lst.tick = counted
            ticks(3)
            check("%s: the list ends, its tick no more" % label,
                  lst.retired and lst.closed and ticked[0] == 0
                  and all(other is not lst for other in M._TABS.values())
                  and s.v.list_subscription(lst.token) is None,
                  "retired=%s closed=%s ticks=%d" % (
                      lst.retired, lst.closed, ticked[0]))
            before = len(s.window.new_files)
            mark = len(s.window.messages)
            s.focus(s.view)
            s.find_all("needle")
            now = s.lst()
            shown = s.tab(now) if now is not None else None
            check("%s: Find All again opens a new, live tab; its line true"
                  % label, len(s.window.new_files) == before + 1
                  and now is not lst and shown is not None
                  and shown.is_valid()
                  and any(view.id() == shown.id()
                          for view in s.window.views())
                  and s.window.messages[mark:][-1:] == [
                      'PdfPane: Find All "needle" -- the list is in its tab'],
                  "new=%d same=%s lines=%r" % (
                      len(s.window.new_files) - before, now is lst,
                      s.window.messages[mark:]))
        finally:
            s.close()


@row("CS2")
def _():
    """Close Selected S2 (closesel rig2: reproduced 3/3 on 4215, 1/1 on
    4213 at f364f69): the panel form; the PDF view the list was asked from
    closed by Close Selected Tabs with another tab. As ctrl+w (L14, C2):
    with a Split View clone of it in the same window the list moves to the
    clone, and Enter on a row lands there with no 'not ready yet'; with the
    clone in another window only, the panel goes. Arms: each by Close
    Selected and by ctrl+w (the control). Revert: the post-command's
    view_gone call removed (the list keeps the closed view: 'fake doc.pdf
    is not ready yet'; the panel stays)."""
    for route in ("close selected", "ctrl+w"):
        for where in ("same window", "another window"):
            label = "CS2 %s, the clone in %s" % (route, where)
            s = TabScene(needles={1: 1, 3: 1, 7: 1}, n_pages=12,
                         form="panel")
            window2 = TabWindow() if where == "another window" else None
            # The heir's own load, through the real attach (triage 032):
            # the fake's backend answers the document's geometry, the
            # tab's 12 pages.
            s.backend.geometry = lambda path, password=None, progress=None: [
                R.PageBox(600, 800) for _ in range(12)]
            clone = None
            discovery = V._backend, V._backend_error
            try:
                lst = M._LISTS.get(s.window.id())
                clone = clone_of(window2 or s.window, s.view, group=1,
                                 select=False)
                V._backend, V._backend_error = s.backend, None
                with _Hooks() as hooks:
                    if route == "ctrl+w":
                        s.window.close_view(s.view)
                    else:
                        other = s.window.add(FakeTab(), 0, select=False)
                        s.window.close_selected([s.view, other])
                if route != "ctrl+w":
                    _no_close_hooks(label, hooks)
                    unwrap(s.view).valid = False
                    s.v.poll()          # the orphan hands on (15g)
                    settle(s.v, lambda: (sublime.drain(), s.v._closed)[1],
                           5)
                if where == "another window":
                    check("%s: the panel goes with the PDF's last view in "
                          "its window" % label, lst.retired
                          and M._LISTS.get(s.window.id()) is None
                          and M.NAME in s.window.destroyed,
                          "retired=%s pdf_view_id=%s" % (
                              lst.retired, lst.pdf_view_id))
                    continue
                # The hand-over's own attach made the heir (finish_hand_
                # over), never this row (heir_of): a row that made it here
                # passed while the attach raised (triage 032).
                heir = V.for_view(clone)
                check("%s: the hand-over's attach gave the clone its Viewer"
                      % label, heir is not None, repr(heir))
                if heir is None:
                    continue
                settle(heir, lambda: bool(heir.layout), 5)
                check("%s: the list moves to the clone" % label,
                      not lst.retired and lst.pdf_view_id == clone.id()
                      and heir.list_subscription(lst.token) is lst.sub,
                      "retired=%s pdf_view_id=%s clone=%s" % (
                          lst.retired, lst.pdf_view_id, clone.id()))
                panel = lst.panel
                s.window.focus_view(panel)
                panel.press(2 + M.List.FIRST_ROW_LINE)
                MP.caret_tick()
                followed = []
                real_follow = heir.follow_hit

                def follow_hit(place, token, row, query):
                    followed.append((place is heir.place(clone), row))
                    return real_follow(place, token, row, query)
                heir.follow_hit = follow_hit
                mark = len(s.window.messages)
                M.follow(sublime.fresh(panel))
                sublime.drain()
                target = lst.rows[2]
                check("%s: Enter on a row lands in the clone, no 'not "
                      "ready'" % label,
                      not any("not ready" in line
                              for line in s.window.messages[mark:])
                      and followed == [(True, target)],
                      "followed=%r lines=%r" % (
                          followed, s.window.messages[mark:]))
            finally:
                V._backend, V._backend_error = discovery
                if clone is not None:
                    V.VIEWERS.pop(clone.id(), None)
                s.close()
                if window2 is not None:
                    sublime._windows.remove(window2)


@row("CS3")
def _():
    """Close Selected S3 (closesel rig2: reproduced 3/3 on 4215, 1/1 on
    4213 at f364f69, by the freeze): a results tab's Split View clone in
    group 1 whose primary is closed by Close Selected Tabs with another
    tab. As ctrl+w (T16): writes go through the clone -- the rows still
    being read arrive there, and when the PDF closes the clone freezes:
    every label 'p. N (old):', the name '... (old)', the frozen header.
    Arms: finished, then the PDF closed; reading, then finished, then the
    PDF closed; each by Close Selected, by Close Selected with the primary
    dead by the post (buffer_id 0, an empty buffer()), and by ctrl+w (the
    control).
    Reverts: the post-command's view_gone call removed (the writes go to
    the closed primary: the clone keeps live labels, rows stop); the rest
    through the primary's buffer().views() (the dead arm: the list ends
    while the clone shows it)."""
    for route in ("close selected", "dead by the post", "ctrl+w"):
        for when in ("finished", "reading"):
            label = "CS3 %s, %s" % (route, when)
            if when == "reading":
                s = TabScene(press=False, needles={p: 1 for p in range(60)},
                             n_pages=60)
                s.backend.delay = 0.02
                s.focus(s.view)
                F.act(s.window, "all")
                settle(s.v, lambda: s.lst() is not None
                       and 3 < len(s.lst().rows) < 30, 20)
            else:
                s = TabScene(needles={1: 1, 3: 1}, n_pages=12)
            try:
                lst = s.lst()
                tab = s.tab(lst)
                clone = s.window.split_view(tab)
                s.window.move_to_group(clone, 1)
                with _Hooks() as hooks:
                    if route == "ctrl+w":
                        s.window.close_view(tab)
                    else:
                        other = s.window.add(FakeTab(), 0, select=False)
                        s.window.close_selected(
                            [tab, other],
                            dead_by_post=route == "dead by the post")
                _expire(tab)
                if route != "ctrl+w":
                    _no_close_hooks(label, hooks)
                check("%s: writes go through the clone" % label,
                      not lst.retired and lst.panel is not None
                      and lst.panel.id() == clone.id(),
                      "panel=%s clone=%s" % (
                          lst.panel.id() if lst.panel else None, clone.id()))
                if when == "reading":
                    settle(s.v, s.finished, 30)
                    rows = [line for line in clone.text.split("\n")
                            if line.startswith("p. ")]
                    check("%s: the rows read after the close reach the "
                          "clone" % label, len(lst.rows) == 60
                          and len(rows) == 60, "rows %d, in the clone %d" % (
                              len(lst.rows), len(rows)))
                s.window.close_view(s.view)
                sublime.drain()
                frozen_checks(label, s, lst, clone,
                              "frozen: as read before fake doc.pdf was "
                              "closed", "open it and Find All again",
                              kept=True)
            finally:
                s.close()


@row("T21")
def _():
    """A press on a link whose .tex is gone: no open_file, the line
    `PdfPane: ch 9.tex is no longer at <path>`. Revert: the isfile check
    removed."""
    s = TabScene(sidecar=True)
    try:
        lst = s.lst()
        tab = s.tab()
        gone = os.path.join(MP.TMP, "Git Repos", "ch 9.tex")
        MP.plant(lst, 0, ("source", gone, 3, 1, False))
        del s.window.opened[:]
        MP.double_click(tab, MP.link_point(tab, lst, 0))
        check("T21 a .tex that is gone: nothing opened, the line says where",
              s.window.opened == [] and tab._st.get(M.TAB_STATUS) ==
              "PdfPane: ch 9.tex is no longer at %s" % gone,
              "%s %r" % (s.window.opened, tab._st.get(M.TAB_STATUS)))
    finally:
        s.close()


@row("T22")
def _():
    """Background lookups in a live tab: every row, on-screen first, one
    at a time; none while the text worker has a job; none outside claimed
    or in a frozen tab; at a freeze the rows not reached say `not looked
    up` in their runs. The text worker's job is a walk's page, queued as
    find-next queues one and taken by the live worker, in flight until its
    delivery lands. Reverts: S2's on-screen-only rule run in a tab;
    lookups during text work; a delivery that leaves its page in flight;
    text_idle not counting a queued page."""
    s = TabScene(needles={p: 1 for p in range(40)}, n_pages=40, sidecar=True)
    try:
        look = s.look
        look.asked[:], look.pending[:] = [], []
        s.lst().asked = None
        lst = s.lst()
        tab = s.tab()
        tab.top, tab.height = 20, 5             # rows 18-23 on screen
        # A walk's page queued as find-next queues one (under text_cond,
        # the worker woken), then waited for until the worker holds it: in
        # flight until its delivery lands, which only a drain does, so the
        # job lasts as long as the row needs it. Not a page planted with no
        # wake and deleted again: the worker is live, a wake can be pending
        # (the Find All's last delivery notifies it), and a worker that
        # took the planted page kept it in flight past the delete, so the
        # tab never went idle (the flake of 2026-11-16..18).
        with s.v.text_cond:
            s.v._xml_urgent.append(3)
            # text_cond re-enters (a Condition's RLock), and the worker
            # cannot take the page while it is held: the queued page alone.
            check("T22 the urgent page makes the text worker busy",
                  not s.v.text_idle(), repr(s.v._xml_urgent))
            s.v._text_wake = True
            s.v.text_cond.notify()
        deadline = time.time() + 10
        while 3 not in s.v._xml_inflight and time.time() < deadline:
            time.sleep(0.001)
        check("T22 setup: the text worker holds the walk's page",
              3 in s.v._xml_inflight, repr(s.v._xml_inflight))
        M.tick()
        visible = lst.visible_rows()
        check("T22 one at a time, a row on screen first, the text worker "
              "busy or not (review 8)", len(look.asked) == 1
              and look.asked[0][0] == lst.rows[visible[0]].page,
              repr(look.asked))
        one_each = True
        for _ in visible:
            one_each = one_each and len(look.pending) == 1
            if not look.pending:
                break
            look.pending.pop(0)(("source", HOSTILE[0], 1, 1, False))
        check("T22 the rows off screen wait while the text worker has a job",
              one_each and look.pending == []
              and [page for page, _o in look.asked] ==
              [lst.rows[i].page for i in visible], repr(look.asked))
        idle = settle(s.v, s.v.text_idle, 10)   # the page's delivery lands
        check("T22 the walk's page delivered: the text worker idle", idle,
              repr(s.v._xml_inflight))
        M.tick()
        for _ in range(4):
            check_one = len(look.pending) == 1
            if not look.pending:
                break
            look.pending.pop(0)(("source", HOSTILE[0], 1, 1, False))
            if not check_one:
                break
        asked_pages = [page for page, _o in look.asked]
        check("T22 then, idle, the rows below the screen, in row order, one "
              "at a time", check_one and asked_pages == [
                  lst.rows[i].page for i in visible + list(range(5))],
              repr(asked_pages))
        asked = len(look.asked)
        look.pending[:] = []
        lst.asked = None
        s.v._enter(declined.CHANGED, s.v.disk[1])
        M.tick()
        check("T22 none outside claimed", len(look.asked) == asked,
              "%d -> %d" % (asked, len(look.asked)))
        s.v._enter(declined.CLAIMED, s.v.disk[1])
        new_version(s.v)
        s.v._lists_reclaimed()
        sublime.drain()
        M.tick()
        marks = [plain(link_of(tab, lst, i)) for i in range(lst.n_rows)
                 if i not in lst.sources]
        check("T22 frozen: no lookup; the rows not reached say so",
              len(look.asked) == asked and marks and all(
                  m == M.NOT_LOOKED_UP for m in marks), "%d marks" % len(marks))
    finally:
        V.synctex_tool = REAL_TOOL
        s.close()


@row("T23")
def _():
    """A saved results tab (on_post_save) is let go: unsubscribed, its
    settings removed, no further writes or freeze. Revert: no detach."""
    s = TabScene(press=False, needles={p: 1 for p in range(60)}, n_pages=60)
    try:
        s.backend.delay = 0.02
        s.focus(s.view)
        F.act(s.window, "all")
        settle(s.v, lambda: s.lst() is not None and 3 < len(s.lst().rows)
               < 30, 20)
        lst = s.lst()
        tab = s.tab()
        listener.on_post_save(sublime.fresh(tab))
        text = tab.text
        pump(s.v, 0.3)
        new_version(s.v)
        s.v._lists_reclaimed()
        sublime.drain()
        check("T23 saved: let go, no settings, no writes, no freeze",
              lst.retired and tab.buffer_id() not in M._TABS
              and s.v.list_subscription(lst.token) is None
              and tab.settings().get(M.SETTING) is None
              and tab.settings().get(M.TAB_SETTING) is None
              and tab.settings().get(M.STATE_SETTING) is None
              and tab.text == text and " (old)" not in tab.text
              and not tab.is_read_only(), "")
    finally:
        s.close()


@row("T24")
def _():
    """A double-click on a frozen row is Sublime's word selection; on a
    live row it follows. Revert: the hook on frozen rows."""
    s = TabScene()
    try:
        tab = s.tab()
        args = {"by": "words", "event": {"x": 1, "y": 1}}
        live = listener.on_text_command(sublime.fresh(tab), "drag_select",
                                        args)
        new_version(s.v)
        s.v._lists_reclaimed()
        sublime.drain()
        frozen = listener.on_text_command(sublime.fresh(tab), "drag_select",
                                          args)
        check("T24 live: the follow; frozen: Sublime's own",
              live == ("pdf_pane_matches_follow", {}) and frozen is None,
              "%r %r" % (live, frozen))
    finally:
        s.close()


@row("T25")
def _():
    """A plugin reload while a tab reads: C41's stopped line; Find All
    continues from its frontier, no page before it read again. Revert: the
    reading list re-listed from page 1 after the reload."""
    s = TabScene(press=False, needles={p: 1 for p in range(60)}, n_pages=60)
    try:
        s.backend.delay = 0.02
        s.focus(s.view)
        F.act(s.window, "all")
        settle(s.v, lambda: s.lst() is not None and 5 < len(s.lst().rows)
               < 40, 20)
        lst = s.lst()
        tab = s.tab()
        data = V._require_plain(M.carry_out(), "matches")
        M.shutdown()
        s.v.list_close(lst.token)
        M.carry_in(json.loads(json.dumps(data)))
        new = M._TABS.get(tab.buffer_id())
        M.tick()
        check("T25 the stopped line of C41",
              "stopped at page" in new._foot_text()
              and "PdfPane was reloaded" in new._foot_text(),
              new._foot_text())
        frontier = new.sub.frontier
        before = len(s.backend.xml_pages())
        s.focus(s.view)
        s.find_all("needle")
        again = s.backend.xml_pages()[before:]
        check("T25 Find All continues from the frontier",
              s.lst() is new and len(new.rows) == 60 and again
              and min(again) >= frontier, "frontier %d, read from %s"
              % (frontier, min(again) if again else None))
    finally:
        s.close()


@row("I9")
def _():
    """The tab's mirror equals the slot's savable projection (digit
    strings) after creation, every mover, `keep in a tab` (T17 checks
    that), on every view of the buffer, a Split View clone included; a
    restore rebuilds the slot from it alone. Reverts: the mirror written at
    the freeze only; on the original only."""
    s = TabScene()
    try:
        lst = s.lst()
        tab = s.tab()

        def mirrors():
            return [view.settings().get(M.STATE_SETTING, {}).get("identity")
                    for view in (unwrap(v) for v in lst.views())]
        want = M._projection(lst.identity)
        check("I9 after creation: the projection, digit strings",
              mirrors() == [want] and isinstance(want["claim"][0], str)
              and want["claim"][0] == str(s.v.claim[0])
              and want["built"] == str(s.v.built_ns)
              and want["flags"] == [False, False, False], repr(want))
        clone = s.window.split_view(tab)
        s.v.set_path(s.v.path)              # nothing moves
        movers = {
            "save": lambda: lst.move_identity(claim=(s.v.claim[0] + 1,
                                                     s.v.claim[1])),
            "reclaim": lambda: lst.move_identity(doc_gen=99),
            "rebind": lambda: lst.move_identity(search_gen=77),
            "path": lambda: lst.move_identity(path=s.v.path + " renamed"),
        }
        for name, move in movers.items():
            move()
            want = M._projection(lst.identity)
            check("I9 after the %s mover: on every view" % name,
                  mirrors() == [want, want] and lst.identity.claim ==
                  tuple(int(n) for n in want["claim"]), repr(mirrors()))
        check("I9 the path mover renames the tab",
              tab.name().endswith("renamed") and clone.name() == tab.name(),
              tab.name())
        # A restore rebuilds the slot from the mirror alone.
        state = tab.settings().get(M.STATE_SETTING)
        lost = FakeTab()
        lost.store.text = tab.text
        for key, value in ((M.TAB_SETTING, True), (M.STATE_SETTING, state)):
            lost.settings().set(key, value)
        s.window.add(lost)
        M.carry_in(None)
        back = M._TABS.get(lost.buffer_id())
        check("I9 a restore rebuilds the slot from the mirror",
              back is not None and back.identity.claim == lst.identity.claim
              and back.identity.built == lst.identity.built
              and back.identity.query == "needle"
              and back.identity.path == lst.identity.path
              and back.identity.viewer is None, repr(back and back.identity))
    finally:
        s.close()


@row("I10")
def _():
    """The tab's move_identity writes the mirror first, then the slot: a
    raise in the mirror's write leaves the old value in both. Revert: the
    slot first."""
    s = TabScene()
    try:
        lst = s.lst()
        tab = s.tab()
        old_value = lst.identity
        old_mirror = tab.settings().get(M.STATE_SETTING)["identity"]
        real = tab.settings().set

        def broken(key, value):
            if key == M.STATE_SETTING:
                raise OSError("the setting could not be written")
            real(key, value)
        tab.settings().set = broken
        try:
            lst.move_identity(claim=(1, 2))
        except OSError:
            pass
        finally:
            tab.settings().set = real
        check("I10 a raise in the mirror's write: the old value in both",
              lst.identity is old_value
              and tab.settings().get(M.STATE_SETTING)["identity"] ==
              old_mirror, repr(lst.identity.claim))
    finally:
        s.close()


@row("S10t")
def _():
    """The tab's phantoms (the header's and the frozen status) use
    var(--...) colours only (v3.13: links are text, coloured by their
    scopes). Revert: a literal colour."""
    s = TabScene()
    try:
        lst = s.lst()
        tab = s.tab()
        new_version(s.v)
        s.v._lists_reclaimed()
        sublime.drain()
        contents = [content for _i, _p, content, _n in tab.phantoms()]
        colours = [c for content in contents
                   for c in re.findall(r"color:\s*([^;\"]+)", content)]
        check("S10t every colour in the tab's phantoms is a var(--...)",
              colours and all("var(--" in c for c in colours)
              and not any(re.search(r"#[0-9a-fA-F]{3,6}\b|rgb\(", content)
                          for content in contents), repr(colours[:4]))
    finally:
        s.close()


# ----------------------------------------------------------------------
# Review 8's rows (review8/evidence/probes/r8_rows.py), kept as written
# ----------------------------------------------------------------------

NOT_IN_SIGHT = ("PdfPane: the PDF is not in sight -- Enter goes there; put "
                "this tab beside it to preview")

@row("R8-inert-keep")
def _():
    """Review 8, class 1: a FINISHED panel list, another search typed, the PDF rebuilt while
    the panel is shown -> inert (rows of an old version, no re-list). Then
    `keep in a tab`: a frozen tab. Do its facts say what the list was
    (finished), or 'unfinished'?"""
    s = TabScene(form="panel", needles={p: 1 for p in range(12)})
    try:
        lst = M._LISTS[s.window.id()]
        panel = s.window.panels[M.NAME]
        before = lst._foot_text()
        state0 = lst.status.state
        field(s.window, "hay")
        s.v.start_search("hay")
        sublime.drain()
        s.window.run_command("show_panel", {"panel": M.PANEL})
        new_version(s.v)
        s.v._lists_reclaimed()
        sublime.drain()
        inert = lst.inert
        panel.phantom_info[lst.head_id][3]("keep")
        new = M._TABS and list(M._TABS.values())[-1]
        foot = new._foot_text() if new else None
        check("R8-inert-keep setup: finished, then inert",
              state0 == listing.DONE and inert, "%s inert=%s" % (state0,
                                                               inert))
        check("R8-inert-keep the frozen tab's facts say finished",
              foot is not None and "finished" in foot
              and "unfinished" not in foot,
              "before=%r | frozen=%r" % (before, foot))
    finally:
        field(s.window, "needle")
        s.close()


@row("R8-nohandoff")
def _():
    """A live, finished tab; a plugin reload whose hand-over is dropped
    (boot._take_handoff: 'from another version -- it was dropped' -> None,
    so plugin_loaded passes matches.carry_in(None)) or whose matches part
    raised (pdfpane.carry_out prints and leaves it out): what does the tab
    say happened?"""
    V.started_before()      # the host started once before (plugin_loaded)
    for how in ("dropped", "matches part raised", "one tab's carry raised"):
        s = TabScene()
        try:
            lst = s.lst()
            tab = s.tab()
            if how == "dropped":
                handoff = None
            elif how == "matches part raised":
                real = M.carry_out
                M.carry_out = lambda: 1 / 0
                try:
                    handoff = P.carry_out(False)
                finally:
                    M.carry_out = real
            else:
                real = M.TabList.carry
                M.TabList.carry = lambda self: 1 / 0
                try:
                    handoff = P.carry_out(False)
                finally:
                    M.TabList.carry = real
            M.shutdown()
            s.v.list_close(lst.token)
            M.carry_in((handoff or {}).get("matches"))
            new = M._TABS.get(tab.buffer_id())
            foot = new._foot_text() if new else None
            check("R8-nohandoff %s: no line says Sublime was closed" % how,
                  foot is not None and "Sublime was closed" not in foot,
                  repr(foot))
        finally:
            s.close()


@row("R8-closed-before-adopt")
def _():
    """The implementer's declared class 3: a live tab carried by a plugin
    reload, its PDF closed before the next tick adopts it. What does the
    tab say then?"""
    s = TabScene()
    try:
        lst = s.lst()
        tab = s.tab()
        data = V._require_plain(M.carry_out(), "matches")
        M.shutdown()
        s.v.list_close(lst.token)
        M.carry_in(json.loads(json.dumps(data)))
        new = M._TABS.get(tab.buffer_id())
        s.window.close_view(s.view)
        ticks(3)
        check("R8-closed-before-adopt the tab is frozen 'closed'",
              new.frozen is not None, "frozen=%s name=%r foot=%r" % (
                  new.frozen, tab.name(), new._foot_text()))
    finally:
        s.close()


@row("R8-clone-caret")
def _():
    """A Split View clone B of a results tab that is still reading. The
    caret: row 7 in B, then row 2 in A (A is where he is). A batch is
    appended (a write: RT3's selection event inside it). Enter in A: which
    row does it follow?"""
    s = TabScene(press=False, needles={p: 1 for p in range(80)}, n_pages=80)
    try:
        s.backend.delay = 0.03
        s.focus(s.view)
        F.act(s.window, "all")
        settle(s.v, lambda: s.lst() is not None and 10 < len(s.lst().rows)
               < 30, 20)
        lst = s.lst()
        a = s.tab()
        b = s.window.split_view(a)
        b.press(7 + M.List.FIRST_ROW_LINE)
        caret_tick()
        s.window._focus_to(a)
        a.press(2 + M.List.FIRST_ROW_LINE)
        caret_tick()
        rows_before = len(lst.rows)
        settle(s.v, lambda: len(lst.rows) > rows_before + 1, 10)
        s.window._focus_to(a)
        P.PdfPaneMatchesFollowCommand(a).run(None)
        target = lst.rows[2]
        got = s.v.search.cursor
        check("R8-clone-caret Enter in A follows A's row (2), not B's (7)",
              got == (target.page, target.ordinal),
              "cursor=%s A's row=%s B's row=%s caret_view=%s A=%s B=%s" % (
                  got, (target.page, target.ordinal),
                  (lst.rows[7].page, lst.rows[7].ordinal),
                  lst.caret_view_id, a.id(), b.id()))
    finally:
        s.close()


@row("R8-clone-tick")
def _():
    """Review 8's (4), its other half: a caret move in A arms the preview
    tick, and a write lands before the tick (its selection event, RT3, on
    every view of the buffer): the tick previews A's row, never the clone
    B's. Revert: the caret's view recorded inside the write's event."""
    s = TabScene()
    try:
        lst = s.lst()
        a = s.tab()
        b = s.window.split_view(a)
        b.press(5 + M.List.FIRST_ROW_LINE)
        caret_tick()
        s.window._focus_to(a)
        a.press(2 + M.List.FIRST_ROW_LINE)      # armed, not yet previewed
        lst._write("")                          # a write before the tick
        caret_tick()
        check("R8-clone-tick the tick previews A's row, not the clone's",
              s.v._previewed is not None
              and s.v._previewed[1] == lst.rows[2].page
              and lst.caret_view_id == a.id(), "previewed page %s, A's %s, "
              "B's %s" % (s.v._previewed and s.v._previewed[1],
                          lst.rows[2].page, lst.rows[5].page))
    finally:
        s.close()


@row("R8-onscreen-reading")
def _():
    """The coordinator's call (review 8): while a tab still reads, the rows
    on its screen are looked up as the panel's are -- not "…" for the
    whole read; the rows off screen wait. Revert: on-screen rows waiting
    for an idle text worker too."""
    s = TabScene(press=False, needles={p: 1 for p in range(80)}, n_pages=80)
    try:
        look = Lookups(s.v).install()
        s.backend.delay = 0.03
        s.focus(s.view)
        F.act(s.window, "all")
        settle(s.v, lambda: s.lst() is not None and 6 < len(s.lst().rows)
               < 40, 20)
        lst = s.lst()
        reading = lst.sub is not None and lst.sub.reading
        M.tick()
        visible = lst.visible_rows()
        check("R8-onscreen-reading while it reads, a row on screen is "
              "looked up", reading and len(look.asked) == 1
              and look.asked[0][0] == lst.rows[visible[0]].page,
              "reading=%s asked=%s" % (reading, look.asked))
    finally:
        V.synctex_tool = REAL_TOOL
        s.close()


@row("R8-drag")
def _():
    """The not-in-sight line, then the tab dragged to group 1 beside the
    PDF (what the line asks for): RT5 sends no on_deactivated(tab) for a
    drag, only on_activated(tab). Is the line still there, while the PDF
    is in sight?"""
    s = TabScene()
    try:
        tab = s.tab()
        s.window.selected[0] = {tab.id()}          # the tab covers the PDF
        at_tab_row(s, 2)
        said = tab._st.get(M.TAB_STATUS)
        s.window.drag_to(tab, s.window, group=1)
        s.window.selected[0] = {s.view.id()}       # the PDF front of group 0
        in_sight = M._in_sight(s.view)
        now = tab._st.get(M.TAB_STATUS)
        check("R8-drag the line was set while covered", said == NOT_IN_SIGHT,
              repr(said))
        check("R8-drag after the drag beside the PDF, the bar does not say "
              "'not in sight'", not (in_sight and now == NOT_IN_SIGHT),
              "in_sight=%s focused_is_tab=%s line=%r" % (
                  in_sight, s.window.focused is tab, now))
        at_tab_row(s, 3)
        check("R8-drag (control) the next caret move erases it",
              M.TAB_STATUS not in tab._st, repr(tab._st.get(M.TAB_STATUS)))
    finally:
        s.close()


@row("R8-drag-anchor")
def _():
    """A drag deactivates the tab before its move (RT5's raw logs): a
    preview's anchor goes on Back there and is dropped, so Escape in the
    tab beside the PDF is Sublime's, and Back returns to where it was.
    Revert (the fake): a drag with no deactivation keeps the anchor."""
    s = TabScene()
    try:
        tab = s.tab()
        anchor = s.v.tab_place.reader_anchor()
        at_tab_row(s, 3)
        held = s.lst().anchor is not None
        s.window.drag_to(tab, s.window, group=1)
        check("R8-drag-anchor the drag drops the anchor, Escape is Sublime's",
              held and s.lst().anchor is None
              and keys(tab, "escape") == ("sublime", None), "held=%s" % held)
        s.v.tab_place.go_back()
        check("R8-drag-anchor and Back returns to the place before",
              s.v.tab_place.reader_anchor() == anchor, "")
    finally:
        s.close()


@row("R8-keep-band")
def _():
    """A preview in the panel, then `keep in a tab`, then the tab closed:
    the preview band went with the list (list_move), so the tab's end takes
    it down -- no band of a list that is gone stays on the page."""
    s = TabScene(form="panel")
    try:
        lst = M._LISTS[s.window.id()]
        panel = s.window.panels[M.NAME]
        s.focus(panel)
        panel.press(3 + M.List.FIRST_ROW_LINE)
        caret_tick()
        band = s.v._previewed
        panel.phantom_info[lst.head_id][3]("keep")
        new = list(M._TABS.values())[-1]
        moved = s.v._previewed
        s.window.close_view(new.panel)
        sublime.drain()
        check("R8-keep-band setup: a band under the panel's token",
              band is not None and band[0] == lst.token, repr(band and
                                                              band[0]))
        check("R8-keep-band the band follows into the tab, and goes when "
              "the tab closes", moved is not None and moved[0] == new.token
              and s.v._previewed is None, "moved=%r after=%r" % (
                  moved and moved[0], s.v._previewed and s.v._previewed[0]))
    finally:
        s.close()


@row("R8-leaving-b-clone")
def _():
    """A preview into a Split View clone of the PDF (the original covered),
    then the wheel scrolls the CLONE: leaving (b) -- the anchor goes on
    Back and Escape no longer puts back."""
    s = TabScene()
    try:
        tab = s.tab()
        clone = clone_of(s.window, s.view, group=1)
        s.window.selected[1] = {clone.id()}
        s.window.selected[0] = {tab.id()}
        at_tab_row(s, 4)
        lst = s.lst()
        held = lst.anchor is not None and lst.previewed
        ticks(2)
        check("R8-leaving-b-clone no scroll: the anchor still held after "
              "two polls", lst.anchor is not None, "")
        x, y = clone.viewport_position()
        clone.set_viewport_position((x, y + 400.0))
        ticks(2)
        check("R8-leaving-b-clone setup: previewed into the clone",
              held and lst.preview_view_id == clone.id(), repr(held))
        check("R8-leaving-b-clone a wheel scroll in the clone is leaving: "
              "no anchor held", lst.anchor is None,
              "anchor=%s" % (lst.anchor is not None))
    finally:
        s.close()


@row("R8-close-order")
def _():
    """A Split View clone of a reading tab closed FIRST, then the original:
    the list ends at the buffer's last view (unsubscribed, out of _TABS),
    whatever buffer().views() still answers for the closed clone."""
    s = TabScene(press=False, needles={p: 1 for p in range(60)}, n_pages=60)
    try:
        s.backend.delay = 0.02
        s.focus(s.view)
        F.act(s.window, "all")
        settle(s.v, lambda: s.lst() is not None and 5 < len(s.lst().rows)
               < 40, 20)
        lst = s.lst()
        a = s.tab()
        b = s.window.split_view(a)
        s.window.close_view(b)
        s.window.close_view(a)
        sublime.drain()
        check("R8-close-order clone then original: the list ended",
              lst.retired and lst.closed
              and a.buffer_id() not in M._TABS
              and s.v.list_subscription(lst.token) is None,
              "retired=%s closed=%s in_tabs=%s sub=%s" % (
                  lst.retired, lst.closed, a.buffer_id() in M._TABS,
                  s.v.list_subscription(lst.token)))
    finally:
        s.close()


@row("R8-one-synctex")
def _():
    """Review 8's m01: one synctex lookup at a time across every tab (4.5.6),
    two tabs of one PDF with rows on screen and no answer yet: one asks,
    the other waits until that answer is in. Revert: each tab asks for
    itself."""
    s = TabScene()
    try:
        look = Lookups(s.v).install()
        first = s.lst()
        field(s.window, "hay")
        s.focus(s.view)
        s.find_all("hay")
        second = s.lst()
        look.asked[:] = []
        look.pending[:] = []
        first.asked = second.asked = None
        most = 0
        for _ in range(30):
            ticks()
            most = max(most, len(look.pending))
            if not look.pending:
                break
            look.pending.pop(0)(("source", HOSTILE[0], 1, 1, False))
            most = max(most, len(look.pending))
        check("R8-one-synctex two tabs: never two lookups in flight, and "
              "both tabs looked up", second is not first and most == 1
              and len(first.sources) == len(first.rows)
              and len(second.sources) == len(second.rows),
              "most in flight %d; %d/%d and %d/%d" % (
                  most, len(first.sources), len(first.rows),
                  len(second.sources), len(second.rows)))
    finally:
        field(s.window, "needle")
        V.synctex_tool = REAL_TOOL
        s.close()


@row("R8-clone-enter")
def _():
    """Review 8's (4), the follow half: A's caret on row 2, then B's (the
    clone) on row 7, then he clicks back into A's tab -- no caret move --
    and presses Enter there: A's row 2 is followed. Revert: the follow
    reads the view whose caret moved last."""
    s = TabScene()
    try:
        lst = s.lst()
        a = s.tab()
        b = s.window.split_view(a)
        s.window._focus_to(a)
        a.press(2 + M.List.FIRST_ROW_LINE)
        caret_tick()
        s.window._focus_to(b)
        b.press(5 + M.List.FIRST_ROW_LINE)
        caret_tick()
        s.window._focus_to(a)
        P.PdfPaneMatchesFollowCommand(a).run(None)
        target = lst.rows[2]
        check("R8-clone-enter Enter in A follows A's row, not the clone's",
              s.v.search.cursor == (target.page, target.ordinal),
              "cursor=%s A's=%s B's=%s" % (
                  s.v.search.cursor, (target.page, target.ordinal),
                  (lst.rows[5].page, lst.rows[5].ordinal)))
    finally:
        s.close()


@row("R8-restart-marker")
def _():
    """A NEW plugin host (sublime_plugin a fresh module, no marker)
    restoring a live tab is a restart -- 'before Sublime was closed',
    undated -- and it marks the host for the next start."""
    s = TabScene()
    try:
        tab = s.tab()
        lst = s.lst()
        M.shutdown()
        s.v.list_close(lst.token)
        tab.lost_at_restart()
        V.sublime_plugin.__dict__.pop(V.STARTED, None)
        M.carry_in(None)
        new = M._TABS.get(tab.buffer_id())
        foot = new._foot_text()
        check("R8-restart-marker a new host: 'before Sublime was closed', "
              "no date", foot.startswith("frozen: as read before Sublime "
                                         "was closed --"), repr(foot))
        check("R8-restart-marker the marker set for the next start",
              V.STARTED in V.sublime_plugin.__dict__, "")
    finally:
        s.close()


@row("R8-many-tabs")
def _():
    """40 Find Alls of different queries in one PDF (one tab each), half
    closed mid-read, half after: nothing left behind in _TABS,
    _CARRIED_TABS, the Viewer's lists; the Viewer stops listing."""
    s = TabScene(press=False, needles={p: 1 for p in range(30)}, n_pages=30)
    try:
        made = []
        for k in range(40):
            # a different flag set per tab would be another list; use the
            # same query but a new session each time is reuse -- so use
            # different claims? Simplest: the same query, each tab
            # finished then frozen by a new version before the next.
            s.backend.delay = 0.004 if k % 2 else 0.0
            s.focus(s.view)
            F.act(s.window, "all")
            if k % 2:
                settle(s.v, lambda: s.lst() is not None
                       and s.lst() not in made and len(s.lst().rows) > 2, 10)
            else:
                settle(s.v, lambda: s.lst() is not None
                       and s.lst() not in made and s.lst().status is not None
                       and s.lst().status.state == listing.DONE, 10)
            lst = s.lst()
            made.append(lst)
            if k % 2:
                s.window.close_view(lst.panel)       # closed mid-read
            else:
                new_version(s.v)                     # frozen, then closed
                s.v._lists_reclaimed()
                sublime.drain()
                s.window.close_view(lst.panel)
        sublime.drain()
        left = [t for t in M._TABS.values()]
        check("R8-many-tabs 40 tabs opened",
              len(made) == 40 and len({id(t) for t in made}) == 40,
              "%d" % len(made))
        check("R8-many-tabs nothing left: _TABS, _CARRIED_TABS, the "
              "Viewer's lists, its listing flag",
              left == [] and not M._CARRIED_TABS and not s.v._lists
              and not s.v._listing and not s.v._xml_list,
              "tabs=%d carried=%d lists=%d listing=%s" % (
                  len(left), len(M._CARRIED_TABS), len(s.v._lists),
                  s.v._listing))
    finally:
        s.close()


@row("R8-keep-reading")
def _():
    """`keep in a tab` while the panel list is still reading: the tab
    goes on reading to the end, every page read once, the rows the
    panel's plus the rest, the panel destroyed, the tab's header without
    `keep in a tab`."""
    s = TabScene(form="panel", press=False, needles={p: 1 for p in range(60)},
                 n_pages=60)
    try:
        s.backend.delay = 0.02
        s.focus(s.view)
        F.act(s.window, "all")
        settle(s.v, lambda: s.window.id() in M._LISTS
               and 5 < len(M._LISTS[s.window.id()].rows) < 30, 20)
        lst = M._LISTS[s.window.id()]
        panel = s.window.panels[M.NAME]
        first = list(lst.rows)
        panel.phantom_info[lst.head_id][3]("keep")
        new = list(M._TABS.values())[-1]
        settle(s.v, lambda: new.status is not None
               and new.status.state == listing.DONE, 30)
        reads = [p for p in s.backend.reads]
        tab = unwrap(new.panel)
        head = [c for _i, _p, c, _n in tab.phantoms(M.HEAD_KEY)]
        check("R8-keep-reading the tab finished, 60 rows, the first ones "
              "the panel's", new.status is not None
              and new.status.state == listing.DONE and len(new.rows) == 60
              and all(a is b for a, b in zip(new.rows, first)),
              "rows=%d state=%s" % (len(new.rows), new.status
                                    and new.status.state))
        check("R8-keep-reading no page read twice",
              len(reads) == len(set(map(repr, reads))),
              "%d reads, %d distinct" % (len(reads),
                                         len(set(map(repr, reads)))))
        check("R8-keep-reading the tab's header has no 'keep in a tab'",
              head and not any("keep" in c for c in head), repr(head))
    finally:
        s.close()


@row("R8-big-freeze")
def _():
    """Review 8b, v3.13: a freeze of 600 rows with a link column: every row
    relabelled, every row never looked up gets `not looked up` in its run
    in ONE write (RT9: 10,000 in 0.14-0.26 s), every found link's text and
    underline kept, the row data dropped. Revert: a write per row."""
    n = 600
    s = TabScene(press=False, needles={p: 6 for p in range(100)},
                 n_pages=100, sidecar=True)
    try:
        s.backend.delay = 0.0
        s.focus(s.view)
        F.act(s.window, "all")
        settle(s.v, s.finished, 120)
        lst = s.lst()
        tab = s.tab()
        found = list(range(0, n, 7))
        for i in found:
            lst.sources[i] = ("source", HOSTILE[0], i + 1, 1, False)
        lst._write_links(found)
        lst.column = True
        writes = getattr(tab, "link_writes", 0)
        new_version(s.v)
        s.v._lists_reclaimed()
        sublime.drain()
        rows = [l for l in tab.text.split("\n") if l.startswith("p. ")]
        old = [l for l in rows if re.match(r"p\. \d+ \(old\):", l)]
        check("R8-big-freeze %d rows frozen, all relabelled, row data dropped"
              % len(rows), len(rows) == n and len(old) == n
              and lst.rows == [] and lst.n_rows == n, "%d/%d" % (len(old),
                                                                len(rows)))
        runs = [link_of(tab, lst, i) for i in range(n)]
        check("R8-big-freeze every row's run, in one write: its link or "
              "`not looked up`", getattr(tab, "link_writes", 0) == writes + 1
              and all(runs[i] == ("ch 1.tex:%d" % (i + 1) if i in found
                                  else M.NOT_LOOKED_UP) for i in range(n))
              and all(MP.underlined(tab, lst, i) == [runs[i]]
                      for i in found[:5]),
              "writes %d -> %d, %r" % (writes, getattr(tab, "link_writes", 0),
                                       runs[:2]))
    finally:
        s.close()


@row("R8-carried-inert-keep")
def _():
    """Review 8b's x4: a FINISHED panel list carried by a plugin reload;
    before its Viewer adopts it the PDF is rebuilt and another search is
    typed, so the adoption tells it CHANGED and the shown panel goes inert;
    then `keep in a tab`. Its facts come from the carried status (_fill's
    last_status): finished, not unfinished. Revert: _fill keeps no
    last_status."""
    s = TabScene(form="panel", needles={p: 1 for p in range(12)})
    try:
        lst = M._LISTS[s.window.id()]
        state0 = lst.status.state
        data = V._require_plain(M.carry_out(), "matches")
        M.shutdown()
        s.v.list_close(lst.token)
        M.carry_in(json.loads(json.dumps(data)))
        new = M._LISTS[s.window.id()]
        panel = s.window.panels[M.NAME]
        field(s.window, "hay")
        s.v.start_search("hay")
        sublime.drain()
        s.window.run_command("show_panel", {"panel": M.PANEL})
        new_version(s.v)
        M.tick()                            # adopted: CHANGED, re-listed
        sublime.drain()
        inert = new.inert
        panel.phantom_info[new.head_id][3]("keep")
        tab = list(M._TABS.values())[-1]
        foot = tab._foot_text()
        check("R8-carried-inert-keep setup: finished, carried, then inert",
              state0 == listing.DONE and inert, "%s inert=%s" % (state0,
                                                               inert))
        check("R8-carried-inert-keep the frozen tab's facts say finished",
              "finished" in foot and "unfinished" not in foot, repr(foot))
    finally:
        field(s.window, "needle")
        s.close()


# v3.12's tab rows (P6, P12, P13, P4's and P7's tab halves): one results
# tab per window and group is PdfPane's, the rest his.

def listed_tab(s, query):
    """Find All for `query` from the PDF in the tab form: its results tab."""
    field(s.window, query)
    s.focus(s.view)
    s.find_all()
    lst = next(tab for tab in reversed(s.tabs())
               if tab.identity.query == query and tab.frozen is None)
    return s.tab(lst)


def selected(s, group=0):
    return set(s.window.selected.get(group, set()))


def ctrl_click(s, tab, group=0):
    """He adds a tab to the group's selection himself (ctrl+click)."""
    s.window.selected[group].add(tab.id())


@row("P6")
def _():
    """B5 (v3.12): Find All in the tab form three times and `keep in a tab`
    once, with no change of his: the selection is always the PDF and the
    newest results tab, the keyboard in the newest, the record the newest.
    Reverts: the record not updated -> four panes; no focus_view after
    select_sheets -> the keyboard where select_sheets left it."""
    s = TabScene(press=False)
    try:
        bad = []
        for query in ("needle", "hay", "nee"):
            tab = listed_tab(s, query)
            if selected(s) != {s.view.id(), tab.id()} \
                    or s.window.focused is not tab \
                    or M._PLACED.get((s.window.id(), 0)) != tab.id():
                bad.append((query, sorted(selected(s)), tab.id()))
        setting("panel")
        field(s.window, "needl")
        s.focus(s.view)
        F.act(s.window, "all")
        settle(s.v, lambda: M._LISTS.get(s.window.id()) is not None
               and M._LISTS[s.window.id()].status is not None, 20)
        M._LISTS[s.window.id()].keep_in_tab()
        kept = s.tab()
        if selected(s) != {s.view.id(), kept.id()} \
                or s.window.focused is not kept \
                or M._PLACED.get((s.window.id(), 0)) != kept.id():
            bad.append(("keep", sorted(selected(s)), kept.id()))
        check("P6 always [PDF, the newest results tab], the keyboard in it",
              not bad and len(M._TABS) == 4, repr(bad))
    finally:
        field(s.window, "needle")
        s.close()


@row("P12")
def _():
    """Reuse of an older results tab that is not selected (v3.12): in a
    group whose selection holds the PDF, select_sheets (every group's
    selection, this one's changed) before focus_view -- the PDF stays
    selected, the recorded tab gives way; in a group without a view of the
    PDF, an ordinary focus_view (finding 15). Reverts: focus_view alone ->
    the selection collapses to the tab (UI-F); select_sheets in a group
    without the PDF -> his .tex pane split."""
    s = TabScene(press=False)
    try:
        first = listed_tab(s, "needle")
        second = listed_tab(s, "hay")
        calls = len(s.window.select_calls)
        again = listed_tab(s, "needle")
        check("P12 the reused tab beside the PDF, the newer one let go",
              again is first and selected(s) == {s.view.id(), first.id()}
              and len(s.window.select_calls) == calls + 1
              and s.window.focused is first
              and M._PLACED.get((s.window.id(), 0)) == first.id(),
              "%s %s" % (sorted(selected(s)), s.window.select_calls[-1:]))
        tex = BufferView()
        s.window.add(tex, 1)
        s.window.move_to_group(first, 1)
        s.window.selected[1] = {tex.id()}
        s.focus(s.view)
        calls = len(s.window.select_calls)
        again = listed_tab(s, "needle")
        check("P12 a group without the PDF: an ordinary focus_view",
              again is first and len(s.window.select_calls) == calls
              and s.window.focused is first
              and selected(s) == {s.view.id()}
              and selected(s, 1) == {first.id()},
              "%s %s %s" % (s.window.select_calls[calls:], sorted(selected(s)),
                            sorted(selected(s, 1))))
    finally:
        field(s.window, "needle")
        s.close()


@row("P13")
def _():
    """The one-tab record (v3.12, finding 3): "a" -> [p, A]; "b" -> B
    replaces A; he ctrl+clicks A -> [p, A, B]; "c" -> the record B is still
    selected, so C replaces it and A stays; he ctrl+clicks B -> [p, A, B,
    C]; "d" -> D replaces C. A tab he selected is never unselected; with the
    record lost (a plugin reload) the next Find All adds. Revert: every
    results tab of the group let go (v3.11's tuple) -> his pair unselected."""
    s = TabScene(press=False)
    try:
        p = s.view.id()
        bad = []

        def step(name, want):
            if selected(s) != want:
                bad.append((name, sorted(selected(s)), sorted(want)))
        a = listed_tab(s, "needle")
        step("a", {p, a.id()})
        b = listed_tab(s, "hay")
        step("b", {p, b.id()})
        ctrl_click(s, a)
        c = listed_tab(s, "nee")
        step("c", {p, a.id(), c.id()})
        ctrl_click(s, b)
        d = listed_tab(s, "needl")
        step("d", {p, a.id(), b.id(), d.id()})
        M._PLACED.clear()                   # a plugin reload
        e = listed_tab(s, "eedle")
        step("after the record was lost", {p, a.id(), b.id(), d.id(),
                                           e.id()})
        check("P13 only PdfPane's last tab is replaced; his stay selected",
              not bad, repr(bad))
    finally:
        field(s.window, "needle")
        s.close()


@row("P13b")
def _():
    """A reuse of a tab already selected (review 9, F2 and F6, the
    reviewer's X1 and X3): [p, A, B] with B recorded and A ctrl+clicked by
    him; Find All for A's query again keeps the selection as it was, the
    keyboard in A, and the record on B, the tab PdfPane put there; so a new
    Find All "c" replaces B: [p, A, C]. Reverts: the swap applied to a
    selected tab -> B let go; the record moved to A -> "c" lets A go."""
    s = TabScene(press=False)
    try:
        a = listed_tab(s, "needle")
        b = listed_tab(s, "hay")
        ctrl_click(s, a)
        before = selected(s)
        again = listed_tab(s, "needle")
        check("P13b a selected tab reused: the selection as it was",
              again is a and selected(s) == before == {
                  s.view.id(), a.id(), b.id()}
              and s.window.focused is a
              and M._PLACED.get((s.window.id(), 0)) == b.id(),
              "%s -> %s" % (sorted(before), sorted(selected(s))))
        c = listed_tab(s, "nee")
        check("P13b then a new Find All replaces B, PdfPane's, and keeps A",
              selected(s) == {s.view.id(), a.id(), c.id()}
              and s.window.focused is c, repr(sorted(selected(s))))
    finally:
        field(s.window, "needle")
        s.close()


@row("P16")
def _():
    """Restart (v3.12, v3.13): a restored results tab's link text came back
    with the session; its underlines are re-added from
    pdf_pane_matches_sources, and a double-click on a link opens the
    stored path; a Split View clone of a live tab gets the underlines too;
    in the frozen tab a reads-state edge writes no link text and adds no
    region (P14). Revert: regions not re-added at the restore -> the
    double-click does not open."""
    s = TabScene(sidecar=True)
    try:
        lst = s.lst()
        tab = s.tab()
        MP.plant(lst, 1, ("source", HOSTILE[0], 12, 1, False))
        clone = s.window.split_view(tab)
        check("P16 a Split View clone gets the link's underline",
              MP.underlined(clone, lst, 1) == ["ch 1.tex:12"],
              repr(MP.underlined(clone, lst, 1)))
        s.window.close_view(clone)
        lst._flush_sources()
        restart([tab])
        sublime.drain()
        again = M._TABS.get(tab.buffer_id())
        check("P16 restored: the text from the session, the underline "
              "re-added", again is not None and again.frozen is not None
              and link_of(tab, again, 1) == "ch 1.tex:12"
              and MP.underlined(tab, again, 1) == ["ch 1.tex:12"],
              repr(again and MP.underlined(tab, again, 1)))
        del s.window.opened[:]
        answer = MP.double_click(tab, MP.link_point(tab, again, 1))
        check("P16 a double-click on the restored link opens its path",
              s.window.opened == [(HOSTILE[0] + ":12:1",
                                   sublime.ENCODED_POSITION)],
              "%r %r" % (answer, s.window.opened))
        calls = MP.link_calls(tab)
        s.v._enter(declined.CHANGED, s.v.disk[1])
        M.tick()
        s.v._enter(declined.CLAIMED, s.v.disk[1])
        M.tick()
        check("P14 a frozen tab: no link text or region at a state edge",
              MP.link_calls(tab) == calls, "%r -> %r"
              % (calls, MP.link_calls(tab)))
    finally:
        s.close()


def counting(view, names):
    """Count calls of `names` on the fake `view` (review 10's K1)."""
    counts = {name: 0 for name in names}
    for name in names:
        real = getattr(view, name)

        def wrapped(*a, _real=real, _name=name, **k):
            counts[_name] += 1
            return _real(*a, **k)
        setattr(view, name, wrapped)
    return counts


VIEW_API = ("substr", "line", "text_point", "rowcol", "get_regions",
            "add_regions", "erase_regions", "size")


@row("F1t")
def _():
    """Review 10, F1 (the reviewer's K1): a 1,200-row results tab whose
    links are answered one at a time, as the background lookups write
    them: its underlines in a few keys, not one per answer; a Split View
    clone gets them in a call or two a key; its freeze reads the text once
    -- a bounded number of view calls, not three a row -- and every link
    still opens its own row's source after the freeze's ` (old)` shifted
    the text. Reverts: one key per answer; the runs read row by row."""
    n = 1200
    real = M._isfile
    M._isfile = lambda path: path.startswith("/a/ch") or real(path)
    s = TabScene(press=False, needles={p: 12 for p in range(100)},
                 n_pages=100, sidecar=True)
    try:
        s.backend.delay = 0.0
        s.focus(s.view)
        F.act(s.window, "all")
        settle(s.v, s.finished, 120)
        lst = s.lst()
        tab = s.tab()
        found = [i for i in range(n) if i % 3]
        for i in found:
            lst.sources[i] = ("source", "/a/ch%d.tex" % i, i + 1, 1, False)
            lst._write_links([i])
        keys = len(set(lst.link_keys.values()))
        clone = s.window.split_view(tab)
        check("F1t %d answers: %d keys; a clone gets them in as many adds"
              % (len(found), keys),
              keys == -(-len(found) // M.LINKS_PER_KEY)
              and getattr(clone, "link_adds", 0) == keys,
              "keys %d, clone adds %d" % (keys,
                                          getattr(clone, "link_adds", 0)))
        s.window.close_view(clone)
        lst.column = True
        calls = counting(tab, VIEW_API)
        new_version(s.v)
        s.v._lists_reclaimed()
        sublime.drain()
        check("F1t the freeze's view calls are bounded, not per row",
              sum(calls.values()) < 100 and calls["substr"] < 10
              and lst.frozen is not None, repr(calls))
        bad = []
        for i in found[:40] + found[-40:]:
            del s.window.opened[:]
            MP.double_click(tab, MP.link_point(tab, lst, i))
            if s.window.opened != [("/a/ch%d.tex:%d:1" % (i, i + 1),
                                    sublime.ENCODED_POSITION)]:
                bad.append((i, s.window.opened))
        check("F1t after the freeze each link opens its own row's source",
              not bad and link_of(tab, lst, 0) == M.NOT_LOOKED_UP,
              repr(bad[:3]))
    finally:
        M._isfile = real
        s.close()


@row("Y11")
def _():
    """Frozen (L5): a tab paused for failures freezes; its header has no
    `Find All again to retry`, its failed rows keep `lookup failed`, and
    a restore reads them back as failed, never `no source` (Y13: the
    saved kind). Reverts: the pause kept at the freeze; failed answers
    saved in no-source's shape."""
    s = TabScene(sidecar=True, needles={p: 1 for p in range(12)},
                 n_pages=12)
    try:
        lst = s.lst()
        tab = s.tab()
        for _ in range(6):
            M.tick()
            MP.failing(s)
        paused = lst.pause
        failed = sorted(i for i, a in lst.sources.items()
                        if a[0] == "failed")
        lst._flush_sources()
        stored = tab.settings().get(M.SOURCES_SETTING)
        new_version(s.v)
        s.v._lists_reclaimed()
        sublime.drain()
        ends = lst._head_text() + lst._foot_text()
        check("Y11 frozen: no retry tail, its failed rows keep their text",
              paused is not None and lst.frozen is not None
              and "Find All again to retry" not in ends and failed
              and all(link_of(tab, lst, i) == M.LOOKUP_FAILED
                      for i in failed), ends)
        check("Y13 the sources keep the kind",
              all(entry[1] == "failed" for entry in stored
                  if entry[0] in failed), repr(stored))
        restart([tab])
        sublime.drain()
        again = M._TABS.get(tab.buffer_id())
        check("Y13 restored: read back as failed, never no source",
              again is not None and all(
                  again.sources.get(i, ("?",))[0] == "failed" for i in failed)
              and "Find All again to retry" not in again._head_text(),
              repr(again and again.sources))
    finally:
        s.close()


@row("X4")
def _():
    """Frozen and restored (v3.14): a row that failed before the freeze
    keeps `lookup failed`, a row never tried gets `not looked up`, a found
    one keeps its link; nothing is looked up in the frozen tab; after a
    restart the texts are the session's. Revert: failed rows written as
    `no source`."""
    s = TabScene(sidecar=True, needles={p: 1 for p in range(12)},
                 n_pages=12)
    try:
        lst = s.lst()
        tab = s.tab()
        M.tick()
        s.look.pending.pop(0)(("failed", "timed out", "", None))
        M.tick()
        s.look.pending.pop(0)(("none", "why"))
        M.tick()
        s.look.pending.pop(0)(("source", HOSTILE[0], 3, 1, False))
        s.look.pending[:] = []
        lst.asked = None
        new_version(s.v)
        s.v._lists_reclaimed()
        sublime.drain()
        asked = len(s.look.asked)
        for _ in range(5):
            M.tick()
        runs = [link_of(tab, lst, i) for i in range(4)]
        want = [M.LOOKUP_FAILED, M.NO_SOURCE, "ch 1.tex:3", M.NOT_LOOKED_UP]
        check("X4 frozen: failed, no source, link, not looked up; nothing "
              "asked", runs == want and len(s.look.asked) == asked,
              repr(runs))
        restart([tab])
        sublime.drain()
        again = M._TABS.get(tab.buffer_id())
        check("X4 restored: the session's texts",
              [link_of(tab, again, i) for i in range(4)] == want, "")
    finally:
        s.close()


def _row_index(lst, asked):
    page, ordinal = asked
    return next((i for i, r in enumerate(lst.rows)
                 if r.page == page and r.ordinal == ordinal), None)


def _drive(s, lst, answer_for, now, ticks=400, step=11.0):
    """Tick the tab, answering each pending lookup by its row (review
    11's rows)."""
    for _ in range(ticks):
        M.tick()
        sublime.drain()
        while s.look.pending:
            index = _row_index(lst, s.look.asked[-len(s.look.pending)])
            s.look.pending.pop(0)(answer_for(index))
        now[0] += step


@row("Y9t")
def _():
    """Y9's tab half (review 11, F1): rows that failed twice off screen,
    and rows of an outage that paused the tab, are asked again after Find
    All again. Revert: the background pass not rewound -> never asked."""
    real = M._clock
    now = [1000.0]
    M._clock = lambda: now[0]
    ok = lambda i: ("source", "/a/ch%d.tex" % i, i + 1, 1, False)
    bad = ("failed", "timed out", "", None)
    try:
        for dead in ({32, 37}, {30, 31, 32}):
            s = TabScene(sidecar=True, needles={p: 1 for p in range(40)},
                         n_pages=40)
            try:
                lst = s.lst()
                _drive(s, lst, lambda i: bad if i in dead else ok(i), now)
                off = not (dead & set(lst.visible_rows()))
                before = len(s.look.asked)
                s.focus(s.view)
                s.find_all()
                _drive(s, lst, ok, now)
                asked = {_row_index(lst, a) for a in s.look.asked[before:]}
                check("Y9t %s off screen%s: asked again after Find All again"
                      % (sorted(dead), ", paused" if len(dead) == 3 else ""),
                      off and dead <= asked and all(
                          lst.sources[i][0] == "source" for i in dead),
                      repr((sorted(asked)[:8], lst.scan)))
            finally:
                s.close()
    finally:
        M._clock = real


@row("R11-F4")
def _():
    """The tab's retry pass gives every failed row its second attempt
    (review 11, F4): a lower row whose gap ends later is not skipped.
    Revert: the pass's single sweep in row order -> it is."""
    s = TabScene(sidecar=True, needles={p: 1 for p in range(4)}, n_pages=4)
    try:
        lst = s.lst()
        lst.sources = {3: ("failed", "timed out"), 8: ("failed", "timed out")}
        lst.attempts = {3: 1, 8: 1}
        lst.failed_at = {3: 5.0, 8: 0.0}
        first = lst._retry_next(10.0)
        lst.attempts[8], lst.failed_at[8] = 2, 10.5
        second = lst._retry_next(16.0)
        check("R11-F4 row 8 at t=10, then row 3 once its gap is over",
              (first, second) == (8, 3), repr((first, second)))
    finally:
        s.close()


@row("Y6")
def _():
    """No UI-thread probe (L8): a results tab's construction, ticks,
    _said, _answered, freeze and restore, with nothing cached: the probe
    never runs on the UI thread. Revert: link_state calling
    synctex_tool()."""
    main = threading.main_thread()
    on_ui = []

    def find(name, override=None, probe_login_shell=True, report=None, **kw):
        if threading.current_thread() is main:
            on_ui.append(name)
        return None
    real = V.find_tool
    s = TabScene(press=False, needles={p: 1 for p in range(8)}, n_pages=8)
    try:
        s.v.has_sidecar = lambda: True
        V.find_tool = find
        V.forget_synctex()
        s.find_all()
        lst = s.lst()
        tab = s.tab()
        for _ in range(5):
            M.tick()
            pump(s.v, 0.05)
        lst._said()
        lst._answered(0)
        new_version(s.v)
        s.v._lists_reclaimed()
        sublime.drain()
        V.forget_synctex()
        restart([tab])
        sublime.drain()
        M.tick()
        check("Y6 nothing probed on the UI thread", on_ui == [],
              repr(on_ui))
    finally:
        V.find_tool = real
        V.forget_synctex()
        s.close()


@row("P7t")
def _():
    """B7's tab halves: Find All in the tab form says `-- the list is in its
    tab` through its own window; `keep in a tab` says the tab's line in
    place of the panel's; the tab closed within 5 s takes it down. In the
    tab form no not-in-sight status message is posted (P4: the tab's own
    status says it). Reverts: keep posting nothing -> "in the panel below"
    stands over a destroyed panel; the tab's not-in-sight as a message."""
    s = TabScene(press=False)
    try:
        mark = len(s.window.messages)
        tab = listed_tab(s, "needle")
        check("P7t the tab form: `the list is in its tab`",
              s.window.messages[mark:][-1:] == [
                  'PdfPane: Find All "needle" -- the list is in its tab'],
              repr(s.window.messages[mark:]))
        s.window.selected[0] = {tab.id()}
        mark = len(s.window.messages)
        at_tab_row(s, 2)
        check("P4t the tab form posts no status message when not in sight",
              s.window.messages[mark:] == []
              and tab._st.get(M.TAB_STATUS, "").startswith(
                  "PdfPane: the PDF is not in sight"),
              repr(s.window.messages[mark:]))
        setting("panel")
        field(s.window, "hay")
        s.focus(s.view)
        F.act(s.window, "all")
        settle(s.v, lambda: M._LISTS.get(s.window.id()) is not None, 20)
        panel_line = s.window.messages[-1]
        M._LISTS[s.window.id()].keep_in_tab()
        kept = s.tab()
        check("P7t keep in a tab: the tab's line in place of the panel's",
              panel_line.endswith("-- the list is in the panel below")
              and s.window.messages[-1] ==
              'PdfPane: Find All "hay" -- the list is in its tab',
              repr(s.window.messages[-2:]))
        mark = len(s.window.messages)
        s.window.close_view(kept)
        check("P7t the tab closed within 5 s: its line taken down",
              s.window.messages[mark:] == [""],
              repr(s.window.messages[mark:]))
    finally:
        field(s.window, "needle")
        s.close()


# Find All again after Escape, the tab form (matches_probe's RF1-RF3: the
# same again() through _open_tab).

@row("RF1t")
def _():
    MP.refind_finished(TabScene, "RF1t")


@row("RF2t")
def _():
    MP.refind_stopped(TabScene, "RF2t")


@row("RF3t")
def _():
    MP.refind_reader_step(TabScene, "RF3t")


if __name__ == "__main__":
    # reopen_probe.py imports this module's fakes and runs its own rows.
    MP.run(ROWS)

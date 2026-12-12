"""A multi-selection kept when PdfPane brings a hidden tab forward (item
084, docs/PLAN.md "Focus keeps the selection"): rows FS1-FS8; the review's
F1-F5: OF1-OF5 (inverse search and Find All's source link through
open_file), TS1-TS2 (to_sublime), NV1 (the on_navigate-only press), CL1-CL2
(a clone in sight), RJ1 (a reopen's join); round 3's R1a-R1c (a results
tab beside the pair), R3 (a given-back active view keeps the keyboard), R4
(panel Enter stays in its window); the one rule of his decision
2026-11-29 (a jump to the source never lets the PDF leave the screen):
J1-J4; P1, P1b (the rule in the PDF's group when the active one shows no
view of it) and P3 (a lone image sheet replaced), the review of focus-one.
`focus_sel_probe.py FS1 OF2` runs those rows.

Measured on 4215 (rig UI-F, 2026-11-15): `window.focus_view` on a sheet
that is NOT selected collapses its group's multi-selection to that sheet;
on a selected one it keeps it. Every route here brings a tab forward that
is hidden behind two or more sheets he selected side by side (.tex | bib),
and the rule the results tabs already follow -- select_sheets with every
group's selection, the target added, then focus_view -- keeps them.

tab_probe's fake Sublime (matches_probe's window, whose focus_view
collapses a group's selection to an unselected target and keeps it for a
selected one, as UI-F measured; TabWindow's select_sheets, which sets only
the groups named and puts the keyboard on the first sheet of the first
group changed, the harsh reading of Q-SG), and the REAL code of each
route. Faked beyond that, in FS6 only: plain_view (the clean Sublime view
is given), drop_preview_clones (none), unlock (no password asked) and
take_over (recorded, not run) -- the row is about the focus line in
_open_named's proceed, which runs for real.

OpenWindow adds `open_file` as the dev rig measured it on 4215 and 4213,
with PdfPane loaded and without (~/.claude-scratch/pdfpane/focus-sel/
rig-L1-L4.md, "open_file alone"): on a file whose sheet is selected the
group's selection is kept; on a file open but hidden, or not open, the
group collapses to that file alone; with ADD_TO_SELECTION a hidden or new
file joins and a selected one gets a NEW view of its buffer beside it (the
duplicate). The keyboard goes to the file; ENCODED_POSITION's line:column is
the view's caret. A new file's tab goes after the focused sheet (4213's L3)
or after the first sheet (4215's T3, `insert="first"`): both were seen.
`set_view_index` moves a tab and collapses the group's selection to it, a
hidden tab (measured by round 2's rig run, 4215 + 4213 L2/L4b: the selection
read right after it returned was the moved tab alone) and a selected one
alike (memory: ADD_TO_SELECTION, then set_view_index, collapsed it). Faked beyond the fakes above: Find All's row sources
set directly (OF3), the hit handed to _inverse_done (OF1, OF2, OF4, OF5).

Not modelled, so the rig's: a target in another group than the selection
(whether Sublime's focus_view there touches this group's selection is
unmeasured; the fake leaves it), pixels, where the new pane is drawn.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 focus_sel_probe.py [ROW ...]
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import matches_probe as MP
import tab_probe as TP
from matches_probe import check, unwrap
from tab_probe import TabScene, TabWindow
import PdfPane.core.viewer as V
import PdfPane.core.pdfpane as P
import PdfPane.core.matches as M
from PdfPane.core.layout import Layout

ROWS = []


def row(name):
    def register(function):
        ROWS.append((name, function))
        return function
    return register


def hide_behind_pair(window, *shown):
    """Two plain tabs, .tex and bib, added to group 0 and selected side by
    side there, so whatever else group 0 holds is hidden; `shown`: more
    sheets kept in that selection (a results tab beside them). Returns
    (tex, bib); the keyboard on the .tex."""
    tex, bib = MP.PdfTab(), MP.PdfTab()
    window.add(tex, 0, select=False)
    window.add(bib, 0, select=False)
    window.selected[0] = {tex.id(), bib.id()} | {v.id() for v in shown}
    window.focus_view(tex)
    return tex, bib


def selection(window, group=0):
    """Group `group`'s selected view ids, as a set."""
    return set(window.selected.get(group, set()))


def kept(window, *views):
    """Is every one of `views` still selected in group 0?"""
    return {v.id() for v in views} <= selection(window)


@row("FS1")
def _():
    """Enter on a row of the panel's list while the PDF is hidden behind
    .tex | bib (List.follow, L13's 'Enter brings it'): the PDF joins the
    pair, the keyboard in it, and it follows. Master: the pair collapses
    to the PDF. Revert: List.follow's plain focus_view."""
    s = MP.Scene(window=TabWindow())
    try:
        tex, bib = hide_behind_pair(s.window)
        s.focus(s.panel())
        MP.at_row(s, 2)
        P.PdfPaneMatchesFollowCommand(s.panel()).run(None)
        sublime.drain()
        target = s.lst().rows[2]
        check("FS1 panel Enter: .tex | bib kept, the PDF joins and has the "
              "keyboard, followed",
              kept(s.window, tex, bib, s.view)
              and s.window.focused is s.view
              and s.v.search.cursor == (target.page, target.ordinal),
              "selected=%s focused=%s" % (sorted(selection(s.window)),
                                          getattr(s.window.focused, "_id",
                                                  None)))
    finally:
        s.close()


@row("FS2")
def _():
    """Enter in a results tab put beside the .tex, the PDF hidden behind
    them (List.follow in the tab form): the PDF joins .tex | results.
    Master: both collapse to the PDF. Revert: as FS1."""
    s = TabScene()
    try:
        tab = s.tab()
        tex = MP.PdfTab()
        s.window.add(tex, 0, select=False)
        s.window.selected[0] = {tex.id(), tab.id()}
        s.window.focus_view(tab)
        TP.at_tab_row(s, 3)
        P.PdfPaneMatchesFollowCommand(tab).run(None)
        sublime.drain()
        target = s.lst().rows[3]
        check("FS2 tab Enter: .tex | results kept, the PDF joins and has "
              "the keyboard, followed",
              kept(s.window, tex, tab, s.view)
              and s.window.focused is s.view
              and s.v.search.cursor == (target.page, target.ordinal),
              "selected=%s" % sorted(selection(s.window)))
    finally:
        s.close()


@row("FS3")
def _():
    """A find key (F3) pressed in the panel while the PDF is hidden behind
    .tex | bib (matches.handoff, L28): the PDF joins the pair, has the
    keyboard, and the key's command runs there. Master: the pair
    collapses. Revert: handoff's plain focus_view."""
    s = MP.Scene(window=TabWindow())
    try:
        tex, bib = hide_behind_pair(s.window)
        panel = s.panel()
        s.focus(panel)
        MP.at_row(s, 1)
        P.PdfPaneMatchesHandoffCommand(panel).run(
            None, command="pdf_pane_find_next")
        focused = s.window.focused is s.view
        sublime.drain()
        ran = "pdf_pane_find_next" in [c for c, _a in
                                       getattr(s.view, "commands", [])]
        check("FS3 handoff: .tex | bib kept, the PDF joins and has the "
              "keyboard, the key runs there",
              kept(s.window, tex, bib, s.view) and focused and ran,
              "selected=%s ran=%s" % (sorted(selection(s.window)), ran))
    finally:
        s.close()


@row("FS4")
def _():
    """The panel's `keep in a tab` while the PDF is hidden behind .tex |
    bib (_new_tab): the PDF and its results tab join the pair. Master: the
    pair collapses to PDF | results. Revert: _new_tab's plain
    focus_view."""
    s = TabScene(form="panel")
    try:
        tex, bib = hide_behind_pair(s.window)
        lst = M._LISTS[s.window.id()]
        s.focus(s.panel())
        lst.keep_in_tab()
        sublime.drain()
        tab = s.tab()
        check("FS4 keep in a tab: .tex | bib kept, the PDF and the results "
              "tab join them, the keyboard in the tab",
              tab is not None and kept(s.window, tex, bib, s.view, tab)
              and s.window.focused is tab,
              "selected=%s" % sorted(selection(s.window)))
    finally:
        s.close()


def opened_scene():
    """A window with the PDF tab open and laid out, and no list."""
    window = TabWindow()
    backend = MP.FakeBackend({1: 1})
    view, v = MP.fake_tab(window, 4, backend)
    window.focus_view(view)
    return window, view, v


@row("FS5")
def _():
    """A forward search from the .tex of .tex | bib, the PDF open but
    hidden behind them (open_at -> _open_pdf's hand-off to the open tab,
    then ready()'s refocus on the source): .tex | bib | PDF stay selected
    and the keyboard ends in the .tex. Master: the hand-off collapses the
    pair to the PDF and the refocus to the .tex alone, the PDF hidden
    again. Also PdfPane: Open and the side bar's Open on that PDF (the
    same open_at). Revert: _open_pdf's plain focus_view."""
    window, view, v = opened_scene()
    try:
        tex, bib = hide_behind_pair(window)
        handed = []
        P.open_at(window, v.path,
                  on_ready=lambda: handed.append(
                      (window.focused is view, selection(window))))
        sublime.drain()
        window.focus_view(tex)          # ready()'s refocus (keep_focus)
        at_hand_off = handed[0] if handed else (None, set())
        check("FS5 open_at on the hidden PDF: it joins .tex | bib with the "
              "keyboard; the refocus keeps all three",
              at_hand_off[0] is True
              and {tex.id(), bib.id(), view.id()} <= at_hand_off[1]
              and kept(window, tex, bib, view)
              and window.focused is tex,
              "at hand-off=%s after=%s" % (at_hand_off,
                                           sorted(selection(window))))
    finally:
        MP.done_closing(v)
        window.remove(view)


@row("FS6")
def _():
    """PdfPane: Open (or the side bar's) on a PDF open as Sublime's own
    view, hidden behind .tex | bib (_open_named's proceed, design 2.4):
    that view joins the pair with the keyboard before it is taken over
    (take_over: the take-over design 2.1, the entry). Master: the pair
    collapses to it. Faked: plain_view, drop_preview_clones, unlock,
    take_over (see the docstring). Revert: proceed's plain focus_view."""
    window = TabWindow()
    plain = MP.PdfTab()
    window.add(plain, 0)
    tex, bib = hide_behind_pair(window)
    adopted = []
    saved = (V.plain_view, V.drop_preview_clones, P.unlock, P.take_over)
    V.plain_view = lambda w, name, closing=(): sublime.fresh(plain)
    V.drop_preview_clones = lambda w, name: ()
    P.unlock = lambda w, path, proceed: proceed(None)
    P.take_over = lambda view, path, password=None: adopted.append(
        (window.focused is plain, selection(window)))
    try:
        P.PdfPaneOpenCommand(window)._open_named(
            os.path.join(MP.TMP, "fake doc.pdf"), None)
        sublime.drain()
        at_adopt = adopted[0] if adopted else (None, set())
        check("FS6 Open on the hidden plain view: it joins .tex | bib with "
              "the keyboard, then is taken over",
              at_adopt[0] is True
              and {tex.id(), bib.id(), plain.id()} <= at_adopt[1],
              "at adopt=%s" % (at_adopt,))
    finally:
        V.plain_view, V.drop_preview_clones, P.unlock, P.take_over = saved


@row("FS7")
def _():
    """No change where nothing was collapsed: (a) the .tex | PDF pair and
    a forward search's open_at + refocus: the pair kept, no select_sheets;
    (b) the PDF hidden behind ONE tab: open_at gives the PDF alone, as
    before, no select_sheets; (c) panel Enter with the PDF in sight in a
    .tex | PDF pair: no select_sheets, the pair kept."""
    window, view, v = opened_scene()
    try:
        tex = MP.PdfTab()
        window.add(tex, 0, select=False)
        window.selected[0] = {tex.id(), view.id()}
        window.focus_view(tex)
        P.open_at(window, v.path)
        sublime.drain()
        window.focus_view(tex)
        check("FS7a .tex | PDF: open_at + refocus keep the pair, no "
              "select_sheets", selection(window) == {tex.id(), view.id()}
              and window.focused is tex and window.select_calls == [],
              "selected=%s calls=%s" % (sorted(selection(window)),
                                        window.select_calls))
        window.selected[0] = {tex.id()}
        window.focus_view(tex)
        P.open_at(window, v.path)
        sublime.drain()
        check("FS7b PDF hidden behind one tab: open_at shows it alone, as "
              "before, no select_sheets",
              selection(window) == {view.id()} and window.focused is view
              and window.select_calls == [],
              "selected=%s calls=%s" % (sorted(selection(window)),
                                        window.select_calls))
    finally:
        MP.done_closing(v)
        window.remove(view)
    s = MP.Scene(window=TabWindow())
    try:
        tex = MP.PdfTab()
        s.window.add(tex, 0, select=False)
        s.window.selected[0] = {tex.id(), s.view.id()}
        s.focus(s.panel())
        MP.at_row(s, 2)
        P.PdfPaneMatchesFollowCommand(s.panel()).run(None)
        sublime.drain()
        check("FS7c panel Enter, the PDF in sight beside the .tex: the pair "
              "kept, no select_sheets",
              selection(s.window) == {tex.id(), s.view.id()}
              and s.window.focused is s.view and s.window.select_calls == [],
              "selected=%s calls=%s" % (sorted(selection(s.window)),
                                        s.window.select_calls))
    finally:
        s.close()


class SourceView(MP.PdfTab):
    """A .tex tab: a view of a file (`file_name`), its own buffer."""

    def __init__(self, path):
        MP.PdfTab.__init__(self)
        self.path = path
        self.caret = None

    def file_name(self):
        return self.path

    def close(self, on_close=None):
        window = self._window
        window.remove(self)
        self.valid = False
        if on_close is not None:
            on_close(True)


class OpenWindow(TabWindow):
    """TabWindow with open_file, find_open_file and set_view_index as the
    docstring says."""

    insert = "focused"

    def __init__(self):
        TabWindow.__init__(self)
        self.open_calls = []

    land = "first"

    def bring_to_front(self):
        self.raised = True

    def select_sheets(self, sheets):
        """TabWindow's; with `land` "last", the keyboard on the LAST
        selected sheet of group 0 in tab order instead (rig UI-E saw that
        landing)."""
        TabWindow.select_sheets(self, sheets)
        if self.land == "last" and self.selected.get(0):
            last = [v for v in self.groups[0] if v.id() in self.selected[0]]
            self._focus_to(last[-1])

    def get_sheet_index(self, sheet):
        """(group, index) of a sheet, a view's or an image's."""
        for group, views in self.groups.items():
            for index, each in enumerate(views):
                if each.id() == sheet.id():
                    return group, index
        return -1, -1

    def find_open_file(self, path):
        for view in self.views():
            if getattr(unwrap(view), "file_name", lambda: None)() == path:
                return view
        return None

    def set_view_index(self, view, group, index):
        target = unwrap(view)
        for views in self.groups.values():
            if target in views:
                views.remove(target)
        self.groups[group].insert(index, target)
        self.selected[group] = {target.id()}    # round 2's rig; selected too

    def open_file(self, spec, flags=0, group=-1):
        self.open_calls.append((spec, flags))
        path, caret = spec, None
        if flags & sublime.ENCODED_POSITION:
            path, line, column = spec.rsplit(":", 2)
            caret = (int(line), int(column))
        found = self.find_open_file(path)
        add = flags & sublime.ADD_TO_SELECTION
        if found is not None:
            view = unwrap(found)
            group = self.get_view_index(view)[0]
            if view.id() in self.selected[group]:
                if add:                         # the duplicate (T1-E|A)
                    clone = SourceView(path)
                    clone.store = view.store
                    self.groups[group].insert(
                        self.groups[group].index(view) + 1, clone)
                    clone._window = self
                    self.selected[group].add(clone.id())
                    view = clone
            elif add:
                self.selected[group].add(view.id())
            else:
                self.selected[group] = {view.id()}      # L2: collapsed
        else:
            view = SourceView(path)
            group = 0 if group < 0 else group
            views = self.groups[group]
            focused = unwrap(self.focused) if self.focused is not None \
                else None
            if self.insert == "first" or focused not in views:
                at = 1 if views else 0
            else:
                at = views.index(focused) + 1
            view._window = self
            views.insert(at, view)
            if add:
                self.selected[group].add(view.id())
            else:
                self.selected[group] = {view.id()}      # L3: collapsed
        if caret is not None:
            view.caret = caret
        self._focus_to(view)
        return sublime.fresh(view)


def tex_file(name):
    path = os.path.join(MP.TMP, name)
    if not os.path.exists(path):
        with open(path, "w") as f:
            f.write("\\section{x}\n")
    return path


def paired(insert="focused", chapter="hidden", focus="pdf", land="first"):
    """main.tex | the PDF selected side by side in group 0 of an
    OpenWindow; chapter.tex open behind them after the PDF (as the rig's
    arrangement), or not open. Returns (window, pdf view, viewer, tex,
    chapter or None)."""
    window = OpenWindow()
    window.insert = insert
    window.land = land
    tex = SourceView(tex_file("main.tex"))
    window.add(tex, 0, select=False)
    backend = MP.FakeBackend({1: 1})
    view, v = MP.fake_tab(window, 4, backend, select=False)
    chapter_view = None
    if chapter == "hidden":
        chapter_view = SourceView(tex_file("chapter.tex"))
        window.add(chapter_view, 0, select=False)
    window.selected[0] = {tex.id(), view.id()}
    window.focus_view(view if focus == "pdf" else tex)
    return window, view, v, tex, chapter_view


def tab_order(window, group=0):
    return [v.id() for v in window.groups[group]]


def hit(line, column=1):
    import types
    return types.SimpleNamespace(line=line, column=column, path="x")


def inverse(v, path, line):
    """The answer of an inverse-search press, as synctex hands it over."""
    v._inverse_done(hit(line), path, None)
    sublime.drain()


def pair_of(window, source, pdf, tex):
    """(ok, detail): source | PDF selected, the keyboard in the source, the
    source left of the PDF as the .tex was, the .tex still a tab."""
    order = tab_order(window)
    ok = selection(window) == {source.id(), pdf.id()} \
        and window.focused is unwrap(source) \
        and order.index(source.id()) < order.index(pdf.id()) \
        and tex.id() in order
    return ok, "selected=%s order=%s focused=%s" % (
        sorted(selection(window)), order,
        getattr(window.focused, "_id", None))


@row("OF1")
def _():
    """Inverse search from the PDF of main.tex | PDF, the hit in
    chapter.tex open behind them after the PDF (rig L2): chapter.tex |
    PDF, the PDF where it was, the caret on the hit's line, main.tex a tab
    behind. Master: the group collapses to chapter.tex alone. Revert:
    _inverse_done's open_file."""
    window, view, v, tex, chapter = paired()
    try:
        inverse(v, chapter.path, 4)
        ok, detail = pair_of(window, chapter, view, tex)
        check("OF1 inverse search into a hidden chapter: chapter | PDF, "
              "caret on line 4, ENCODED_POSITION",
              ok and unwrap(chapter).caret == (4, 1)
              and all(f & sublime.ENCODED_POSITION
                      for _s, f in window.open_calls), detail)
    finally:
        MP.done_closing(v)


@row("OF2")
def _():
    """Inverse search, chapter.tex not open (rig L3): opened as chapter |
    PDF, wherever Sublime puts its tab -- after the focused PDF (4213's L3)
    or after the first tab (4215's T3); and with select_sheets landing the
    keyboard on the last selected sheet (rig UI-E). Master: chapter alone.
    Revert: _inverse_done's open_file; the side move (_take_side) dropped
    turns the 'after the PDF' arms red; open_source's own focus_view
    dropped turns the 'last' arm red."""
    for insert, land in (("focused", "first"), ("first", "first"),
                         ("focused", "last")):
        window, view, v, tex, _none = paired(insert=insert, land=land,
                                              chapter="closed")
        try:
            inverse(v, tex_file("chapter.tex"), 4)
            source = window.find_open_file(tex_file("chapter.tex"))
            ok, detail = (False, "not opened") if source is None else \
                pair_of(window, source, view, tex)
            check("OF2 inverse search, chapter not open (tab after %s, "
                  "select_sheets landing on the %s): chapter | PDF, caret "
                  "on line 4"
                  % ("the PDF" if insert == "focused" else "the first tab",
                     land),
                  ok and unwrap(source).caret == (4, 1), detail)
        finally:
            MP.done_closing(v)


@row("OF3")
def _():
    """Find All's source link double-clicked to chapter.tex hidden behind
    main.tex | PDF (rig L4b): chapter | PDF, the caret on the link's line.
    Master: chapter alone. Revert: open_source's open_file."""
    s = MP.Scene(window=OpenWindow())
    try:
        window, view = s.window, s.view
        tex = SourceView(tex_file("main.tex"))
        chapter = SourceView(tex_file("chapter.tex"))
        window.add(tex, 0, select=False)
        window.add(chapter, 0, select=False)
        window.set_view_index(tex, 0, 0)        # main.tex, PDF, chapter
        lst = s.lst()
        lst.sources[0] = ("source", chapter.path, 7, 3, False)
        window.selected[0] = {tex.id(), view.id()}
        window.focus_view(s.panel())
        lst.open_source(0)
        sublime.drain()
        ok, detail = pair_of(window, chapter, view, tex)
        check("OF3 Find All's link into a hidden chapter: chapter | PDF, "
              "caret 7:3", ok and chapter.caret == (7, 3), detail)
    finally:
        s.close()


@row("OF4")
def _():
    """What does not change: the hit in main.tex, selected (rig L1): the
    pair kept, the caret on the line, no select_sheets, no move."""
    window, view, v, tex, chapter = paired()
    try:
        order = tab_order(window)
        inverse(v, tex.path, 12)
        check("OF4 inverse search into the selected .tex: pair kept, caret "
              "12, nothing selected or moved",
              selection(window) == {tex.id(), view.id()}
              and window.focused is tex and tex.caret == (12, 1)
              and window.select_calls == [] and tab_order(window) == order,
              "selected=%s calls=%s" % (sorted(selection(window)),
                                        window.select_calls))
    finally:
        MP.done_closing(v)


@row("OF5")
def _():
    """Today's open_file where the rule does not apply: (b) two selected,
    neither the PDF (main.tex | bib) -> chapter alone, as Sublime does; (c)
    the chapter open in group 1 -> focused there, group 0 untouched. No
    select_sheets in either. (Its arm (a), three selected -> the chapter
    alone, is J1 since his decision of 2026-11-29: the chapter joins.)"""
    window, view, v, tex, chapter = paired()
    try:
        bib = SourceView(tex_file("bib.tex"))
        window.add(bib, 0, select=False)
        window.selected[0] = {tex.id(), bib.id()}
        window.focus_view(tex)
        inverse(v, chapter.path, 4)
        b = selection(window) == {chapter.id()}
        window.remove(unwrap(chapter))
        window.add(unwrap(chapter), 1, select=True)
        window.selected[0] = {tex.id(), view.id()}
        window.focus_view(view)
        inverse(v, chapter.path, 4)
        c = selection(window) == {tex.id(), view.id()} \
            and window.focused is unwrap(chapter)
        check("OF5 no PDF / another group: open_file as today, no "
              "select_sheets", b and c and window.select_calls == [],
              "b=%s c=%s calls=%s" % (b, c, window.select_calls))
    finally:
        MP.done_closing(v)


@row("TS1")
def _():
    """to_sublime (a failed load given back, not asked) on a PDF tab
    hidden behind main.tex | bib: the pair comes back after open_file's
    collapse, the reopened view stays hidden, the keyboard where it was.
    Master: open_file's collapse to the reopened view, then the focus
    collapses to main.tex alone. Revert: was_multi's old gate."""
    window, view, v, tex, _none = paired(chapter="closed")
    try:
        bib = SourceView(tex_file("bib.tex"))
        window.add(bib, 0, select=False)
        window.selected[0] = {tex.id(), bib.id()}
        window.focus_view(tex)
        view.close = lambda on_close: (window.remove(unwrap(view)),
                                       on_close(True))
        front = sublime.active_window
        sublime.active_window = lambda: window      # his window in front
        try:
            P.to_sublime(view, v.path)
        finally:
            sublime.active_window = front
        sublime.drain()
        reopened = window.find_open_file(v.path)
        check("TS1 to_sublime behind .tex | bib: the pair kept, the "
              "reopened view hidden, the keyboard on .tex",
              reopened is not None
              and selection(window) == {tex.id(), bib.id()}
              and window.focused is tex,
              "selected=%s" % sorted(selection(window)))
    finally:
        MP.done_closing(v)


@row("TS2")
def _():
    """to_sublime asked (Open as Text) on a PDF tab hidden behind main.tex
    | bib: the reopened view joins them with the keyboard (the 084 rule).
    Master: the group collapses to the reopened view. Revert: as TS1."""
    window, view, v, tex, _none = paired(chapter="closed")
    try:
        bib = SourceView(tex_file("bib.tex"))
        window.add(bib, 0, select=False)
        window.selected[0] = {tex.id(), bib.id()}
        window.focus_view(tex)
        view.close = lambda on_close: (window.remove(unwrap(view)),
                                       on_close(True))
        front = sublime.active_window
        sublime.active_window = lambda: window      # his window in front
        try:
            P.to_sublime(view, v.path, asked=True)
        finally:
            sublime.active_window = front
        sublime.drain()
        reopened = window.find_open_file(v.path)
        check("TS2 Open as Text behind .tex | bib: the three selected, the "
              "keyboard on the text view",
              reopened is not None
              and selection(window) == {tex.id(), bib.id(), reopened.id()}
              and window.focused is unwrap(reopened),
              "selected=%s" % sorted(selection(window)))
    finally:
        MP.done_closing(v)


@row("NV1")
def _():
    """A press only on_navigate saw (no event: an image focused beside the
    PDF, fs-links) with the tab hidden and its Split View clone selected
    beside main.tex: the clone takes the focus, the pair kept. Master: the
    hidden tab is focused and the pair collapses to it. Revert:
    _pressed_place answering the tab."""
    window, view, v, tex, _none = paired(chapter="closed")
    try:
        clone = MP.clone_of(window, view, select=False)
        window.selected[0] = {tex.id(), clone.id()}
        window.focus_view(tex)
        v.place(clone)
        v._press_focused = False
        v._navigate(V.CLICK_HREF)
        sublime.drain()
        check("NV1 on_navigate-only press: the clone in sight focused, "
              ".tex | clone kept",
              selection(window) == {tex.id(), clone.id()}
              and window.focused is clone,
              "selected=%s focused=%s" % (sorted(selection(window)),
                                          getattr(window.focused, "_id",
                                                  None)))
    finally:
        MP.done_closing(v)


def shows(window, buffer_id, group=0):
    return sum(1 for v in window.groups[group]
               if v.id() in window.selected[group]
               and v.buffer_id() == buffer_id)


@row("CL1")
def _():
    """Panel Enter with the tab hidden and its clone selected beside
    main.tex (review F4, H4): the list follows in the clone, the selection
    unchanged, the PDF shown once. 78976de: the tab joins, the PDF twice;
    master: the pair collapses to the tab. Revert: List.live_viewer asking
    pdf_view() only."""
    s = MP.Scene(window=TabWindow())
    try:
        tex = MP.PdfTab()
        clone = MP.clone_of(s.window, s.view, select=False)
        s.window.add(tex, 0, select=False)
        s.window.selected[0] = {tex.id(), clone.id()}
        s.focus(s.panel())
        MP.at_row(s, 2)
        P.PdfPaneMatchesFollowCommand(s.panel()).run(None)
        sublime.drain()
        check("CL1 panel Enter beside the clone: followed in the clone, "
              ".tex | clone kept, the PDF once",
              selection(s.window) == {tex.id(), clone.id()}
              and s.window.focused is clone
              and shows(s.window, s.view.buffer_id()) == 1,
              "selected=%s" % sorted(selection(s.window)))
    finally:
        s.close()


@row("CL2")
def _():
    """A forward search's hand-off (open_at) to the tab hidden behind
    main.tex | its clone: the tab takes the clone's place, the PDF shown
    once, the keyboard back on main.tex after the refocus (the search
    lands in the tab, X-CLONE-FWD). 78976de: the PDF twice. Revert: the
    helper's same-buffer rule dropped."""
    window, view, v = opened_scene()
    try:
        tex = MP.PdfTab()
        clone = MP.clone_of(window, view, select=False)
        window.add(tex, 0, select=False)
        window.selected[0] = {tex.id(), clone.id()}
        window.focus_view(tex)
        P.open_at(window, v.path)
        sublime.drain()
        at = (selection(window), window.focused is view)
        window.focus_view(tex)
        check("CL2 hand-off beside the clone: .tex | tab, the PDF once, "
              "the tab in front then the .tex",
              at == ({tex.id(), view.id()}, True)
              and selection(window) == {tex.id(), view.id()},
              "at hand-off=%s" % (at,))
    finally:
        MP.done_closing(v)
        window.remove(view)


@row("RJ1")
def _():
    """A frozen row's reopen with the PDF open, hidden behind the ONE
    results tab he pressed in (review F5, HB): open_at's add_to_selection
    reaches the hand-off and the PDF joins it. Master and 78976de: the PDF
    replaces it. Revert: the hand-off's join_one dropped."""
    window, view, v = opened_scene()
    try:
        tab = MP.PdfTab()
        window.add(tab, 0, select=True)
        window.focus_view(tab)
        P.open_at(window, v.path, add_to_selection=True)
        sublime.drain()
        check("RJ1 reopen's hand-off behind one tab: results | PDF, the "
              "keyboard in the PDF",
              selection(window) == {tab.id(), view.id()}
              and window.focused is view,
              "selected=%s" % sorted(selection(window)))
    finally:
        MP.done_closing(v)
        window.remove(view)


@row("FS8")
def _():
    """FS3 (a find key in the panel) with the PDF AFTER .tex | bib in tab
    order, so select_sheets lands the keyboard on .tex (review F6): the
    helper's own focus_view puts it on the PDF before the key's command
    runs. (Enter's follow focuses the PDF again after, so it cannot pin
    this.) Revert: that focus_view dropped."""
    s = MP.Scene(window=TabWindow())
    try:
        tex, bib = hide_behind_pair(s.window)
        views = s.window.groups[0]
        views.remove(s.view)
        views.append(s.view)
        panel = s.panel()
        s.focus(panel)
        MP.at_row(s, 1)
        P.PdfPaneMatchesHandoffCommand(panel).run(
            None, command="pdf_pane_find_next")
        focused = s.window.focused is s.view
        sublime.drain()
        check("FS8 handoff, the PDF last in tab order: kept, the keyboard "
              "in the PDF", kept(s.window, tex, bib, s.view) and focused,
              "focused=%s" % getattr(s.window.focused, "_id", None))
    finally:
        s.close()


def ids(*views):
    return {unwrap(v).id() for v in views}


def results_tab(window):
    """A results tab as PdfPane marks it (matches.TAB_SETTING), added to
    group 0 after the others."""
    tab = SourceView(None)
    tab.settings().set(M.TAB_SETTING, True)
    window.add(tab, 0, select=False)
    return tab


@row("R1a")
def _():
    """.tex | PDF | a results tab (Find All's tab form beside the pair,
    review R1), chapter.tex hidden: inverse search into the chapter gives
    chapter | PDF | results -- the results tab never replaced and still
    selected, the .tex a tab behind, the caret on line 4. Master: all
    three collapse to the chapter. Revert: results tabs counted as other
    sheets."""
    window, view, v, tex, chapter = paired()
    try:
        results = results_tab(window)
        window.selected[0] = ids(tex, view, results)
        window.focus_view(view)
        inverse(v, chapter.path, 4)
        order = tab_order(window)
        check("R1a .tex | PDF | results, inverse search into a hidden "
              "chapter: chapter | PDF | results",
              selection(window) == ids(chapter, view, results)
              and window.focused is unwrap(chapter)
              and unwrap(chapter).caret == (4, 1)
              and order.index(chapter.id()) < order.index(view.id())
              and tex.id() in order,
              "selected=%s order=%s" % (sorted(selection(window)), order))
    finally:
        MP.done_closing(v)


@row("R1b")
def _():
    """The same arrangement as PdfPane builds it -- Find All in the tab
    form opens the results tab beside .tex | PDF (RT1 A10) -- and a source
    link double-clicked IN that tab into chapter.tex hidden: chapter | PDF
    | results tab. Master: the chapter alone. Revert: as R1a."""
    s = TP.TabScene(window=OpenWindow(), press=False)
    try:
        window, view = s.window, s.view
        tex = SourceView(tex_file("main.tex"))
        chapter = SourceView(tex_file("chapter.tex"))
        window.add(tex, 0, select=False)
        window.add(chapter, 0, select=False)
        window.set_view_index(tex, 0, 0)        # main.tex, PDF, chapter
        window.selected[0] = ids(tex, view)
        window.focus_view(view)
        s.find_all()
        tab = s.tab()
        lst = s.lst()
        lst.sources[0] = ("source", chapter.path, 7, 3, False)
        selected_before = selection(window)
        window.focus_view(tab)
        lst.open_source(0)
        sublime.drain()
        check("R1b the results tab's link into a hidden chapter: chapter | "
              "PDF | results tab, the caret 7:3",
              selected_before == ids(tex, view, tab)
              and selection(window) == ids(chapter, view, tab)
              and window.focused is chapter and chapter.caret == (7, 3),
              "before=%s after=%s" % (sorted(selected_before),
                                      sorted(selection(window))))
    finally:
        s.close()


@row("R1c")
def _():
    """PDF | results tab, no other sheet (the coordinator's third case):
    inverse search into chapter.tex not open -- the chapter joins as one
    more pane just left of the PDF: chapter | PDF | results. Master: the
    chapter alone. Revert: the join case dropped (today's open_file)."""
    window, view, v, tex, _none = paired(chapter="closed")
    try:
        results = results_tab(window)
        window.selected[0] = ids(view, results)
        window.focus_view(view)
        inverse(v, tex_file("chapter.tex"), 4)
        source = window.find_open_file(tex_file("chapter.tex"))
        order = tab_order(window)
        ok = source is not None \
            and selection(window) == ids(source, view, results) \
            and window.focused is unwrap(source) \
            and order.index(source.id()) == order.index(view.id()) - 1
        check("R1c PDF | results, inverse search into a new chapter: it "
              "joins just left of the PDF",
              ok and unwrap(source).caret == (4, 1),
              "selected=%s order=%s" % (sorted(selection(window)), order))
    finally:
        MP.done_closing(v)


@row("R3")
def _():
    """to_sublime giving back the ACTIVE PDF of PDF | .tex (not asked),
    select_sheets landing on the last sheet (rig UI-E): the reopened view
    joins the pair and keeps the keyboard (the reviewer's row, review R3).
    Master and 78976de: the keyboard on the .tex. Revert: the focus only
    when asked."""
    window = OpenWindow()
    window.land = "last"
    backend = MP.FakeBackend({1: 1})
    view, v = MP.fake_tab(window, 4, backend, select=False)
    tex = SourceView(tex_file("main.tex"))
    window.add(tex, 0, select=False)
    window.selected[0] = ids(view, tex)
    window.focus_view(view)
    view.close = lambda on_close: (window.remove(unwrap(view)),
                                   on_close(True))
    front = sublime.active_window
    sublime.active_window = lambda: window
    try:
        P.to_sublime(view, v.path)
    finally:
        sublime.active_window = front
    sublime.drain()
    reopened = window.find_open_file(v.path)
    check("R3 give-back of the active PDF in a pair: the pair kept, the "
          "keyboard on the reopened view", reopened is not None
          and selection(window) == ids(reopened, tex)
          and window.focused is unwrap(reopened),
          "selected=%s focused=%s" % (sorted(selection(window)),
                                      getattr(window.focused, "_id", None)))
    MP.done_closing(v)


@row("R4")
def _():
    """Panel Enter in window A, the PDF hidden there behind .tex | bib, a
    clone of it in sight in window B (the reviewer's row, review R4): the
    list follows in window A -- the PDF joins A's pair -- and B is left
    alone. 657afde: it followed into B's clone. Revert: live_viewer looking
    in every window for the panel too."""
    s = MP.Scene(window=TabWindow())
    other = TabWindow()
    try:
        clone = s.view.clone()
        other.add(clone, 0)
        other.focus_view(clone)
        tex, bib = hide_behind_pair(s.window)
        s.focus(s.panel())
        MP.at_row(s, 2)
        P.PdfPaneMatchesFollowCommand(s.panel()).run(None)
        sublime.drain()
        check("R4 panel Enter follows in its own window, not window B's "
              "clone", s.window.focused is s.view
              and kept(s.window, tex, bib, s.view)
              and unwrap(other.focused) is clone,
              "A selected=%s A focused=%s" % (
                  sorted(selection(s.window)),
                  getattr(s.window.focused, "_id", None)))
    finally:
        s.close()


def joined_left(window, source, pdf, *kept_views):
    """(ok, detail): `source` selected beside every one of `kept_views` and
    the PDF, just left of the PDF in tab order, with the keyboard."""
    order = tab_order(window)
    ok = selection(window) == ids(source, pdf, *kept_views) \
        and window.focused is unwrap(source) \
        and order.index(unwrap(source).id()) == order.index(
            unwrap(pdf).id()) - 1
    return ok, "selected=%s order=%s focused=%s" % (
        sorted(selection(window)), order,
        getattr(window.focused, "_id", None))


@row("J1")
def _():
    """.tex | bib | PDF (two other sheets, the reviewer's R5) and an
    inverse search into chapter.tex hidden: the chapter joins just left of
    the PDF -- four panes, nothing replaced (his decision 2026-11-29: a
    chapter jump never lets the PDF leave the screen). a3b814c: the chapter
    alone. Revert: two or more others back to today's open_file."""
    window, view, v, tex, chapter = paired()
    try:
        bib = SourceView(tex_file("bib.tex"))
        window.add(bib, 0, select=False)
        window.set_view_index(bib, 0, 1)        # main.tex, bib, PDF, chapter
        window.selected[0] = ids(tex, bib, view)
        window.focus_view(view)
        inverse(v, chapter.path, 4)
        ok, detail = joined_left(window, chapter, view, tex, bib)
        check("J1 .tex | bib | PDF, a jump into a hidden chapter: it joins "
              "left of the PDF, caret 4", ok and unwrap(chapter).caret == (4, 1),
              detail)
    finally:
        MP.done_closing(v)


@row("J2")
def _():
    """Four sheets selected -- .tex | bib | PDF | results tab -- and an
    inverse search into chapter.tex not open: it joins just left of the
    PDF, five panes, the results tab kept. a3b814c: the chapter alone.
    Revert: as J1."""
    window, view, v, tex, _none = paired(chapter="closed")
    try:
        bib = SourceView(tex_file("bib.tex"))
        window.add(bib, 0, select=False)
        window.set_view_index(bib, 0, 1)        # main.tex, bib, PDF
        results = results_tab(window)
        window.selected[0] = ids(tex, bib, view, results)
        window.focus_view(view)
        inverse(v, tex_file("chapter.tex"), 4)
        source = window.find_open_file(tex_file("chapter.tex"))
        ok, detail = (False, "not opened") if source is None else \
            joined_left(window, source, view, tex, bib, results)
        check("J2 four selected, a jump into a new chapter: it joins left "
              "of the PDF, five panes", ok, detail)
    finally:
        MP.done_closing(v)


@row("J3")
def _():
    """The PDF alone in its group: an inverse search into chapter.tex
    hidden, and into one not open -- chapter | PDF both times, the PDF on
    screen. a3b814c: the chapter alone (Sublime's open). Revert: the PDF
    alone back to today's open_file."""
    results = []
    for chapter_state in ("hidden", "closed"):
        window, view, v, tex, chapter = paired(chapter=chapter_state)
        try:
            window.selected[0] = ids(view)
            window.focus_view(view)
            inverse(v, tex_file("chapter.tex"), 4)
            source = window.find_open_file(tex_file("chapter.tex"))
            results.append((False, "not opened") if source is None else
                           joined_left(window, source, view))
        finally:
            MP.done_closing(v)
    check("J3 the PDF alone, a jump into a hidden and a new chapter: "
          "chapter | PDF", all(ok for ok, _d in results),
          " / ".join(d for _o, d in results))


@row("J4")
def _():
    """The PDF beside its own Split View clone (PDF | clone, the review's
    N1), an inverse search into main.tex hidden: main.tex joins left of
    the PDF, both views of it kept -- the clone is a view of the PDF and
    never replaced. a3b814c: main.tex alone. Revert: the PDF's views
    counted as other sheets."""
    window, view, v, tex, _none = paired(chapter="closed")
    try:
        clone = MP.clone_of(window, view, select=False)
        window.selected[0] = ids(view, clone)
        window.focus_view(view)
        inverse(v, tex.path, 12)
        ok, detail = joined_left(window, tex, view, clone)
        check("J4 PDF | clone, a jump into a hidden .tex: .tex | PDF | "
              "clone", ok and tex.caret == (12, 1), detail)
    finally:
        MP.done_closing(v)


def panes(window, group=0):
    """Group `group`'s selected view ids in tab order."""
    return [v.id() for v in window.groups.get(group, [])
            if v.id() in window.selected.get(group, set())]


@row("P1")
def _():
    """A results tab alone active in group 0; the PDF alone in group 1 with
    chapter.tex hidden behind it: a source link (the reviewer's P1). The
    rule runs in the PDF's group: chapter | PDF there, the results tab
    kept in group 0. 2a1ea03: group 1 collapses to the chapter, the PDF
    gone. Revert: the active group only."""
    window, view, v, tex, chapter = paired()
    try:
        for each in (view, chapter):
            window.remove(unwrap(each))
            window.add(each, 1, select=False)
        window.selected[1] = ids(view)
        results = results_tab(window)
        window.selected[0] = ids(results)
        window.focus_view(results)
        window.active_group = lambda: 0
        V.open_source(window, chapter.path, 4, 1, view.buffer_id())
        sublime.drain()
        check("P1 results tab active in group 0, PDF in group 1 with the "
              "chapter hidden behind it: chapter | PDF in group 1",
              panes(window, 1) == [chapter.id(), view.id()]
              and panes(window, 0) == [results.id()]
              and window.focused is unwrap(chapter)
              and unwrap(chapter).caret == (4, 1),
              "g0=%s g1=%s pdf=%s chapter=%s" % (
                  panes(window, 0), panes(window, 1), view.id(),
                  chapter.id()))
    finally:
        MP.done_closing(v)


@row("P1b")
def _():
    """The same with chapter.tex NOT open: it opens in the PDF's group 1
    (open_file's group argument), joining just left of the PDF -- not in
    the active group 0, where Sublime's open would put it. 2a1ea03: it
    opens in group 0 and collapses the results tab there. Revert: the
    first group showing the PDF dropped."""
    window, view, v, tex, _none = paired(chapter="closed")
    try:
        window.remove(unwrap(view))
        window.add(view, 1, select=False)
        window.selected[1] = ids(view)
        results = results_tab(window)
        window.selected[0] = ids(results)
        window.focus_view(results)
        window.active_group = lambda: 0
        V.open_source(window, tex_file("chapter.tex"), 4, 1, view.buffer_id())
        sublime.drain()
        source = window.find_open_file(tex_file("chapter.tex"))
        check("P1b results tab active in group 0, PDF alone in group 1, the "
              "chapter not open: chapter | PDF in group 1",
              source is not None
              and panes(window, 1) == [unwrap(source).id(), view.id()]
              and panes(window, 0) == [results.id()],
              "g0=%s g1=%s" % (panes(window, 0), panes(window, 1)))
    finally:
        MP.done_closing(v)


class ImageTab(MP.PdfTab):
    """An image sheet: selected like any sheet, no view behind it."""

    def sheet(self):
        import types
        return types.SimpleNamespace(id=lambda: self._id, view=lambda: None,
                                     is_transient=lambda: False)


@row("P3")
def _():
    """image | PDF, the image sheet (no view) the one other selected sheet,
    chapter.tex hidden after the PDF (the reviewer's P3): the image is
    replaced -- chapter | PDF, the image a tab behind -- its index read by
    get_sheet_index. Revert: _tab_index's image branch reading a view."""
    window, view, v, tex, chapter = paired()
    try:
        image = ImageTab()
        window.add(image, 0, select=False)
        window.set_view_index(image, 0, 0)
        window.selected[0] = ids(image, view)
        window.focus_view(view)
        error = None
        try:
            inverse(v, chapter.path, 4)
        except Exception as e:
            error = repr(e)
        check("P3 image | PDF: chapter | PDF, the image a tab behind",
              error is None and panes(window) == [chapter.id(), view.id()]
              and image.id() in tab_order(window),
              "error=%s panes=%s order=%s image=%s" % (
                  error, panes(window), tab_order(window), image.id()))
    finally:
        MP.done_closing(v)


# ========================================== OPJ1-OPJ7, OPK1-OPK10: the join
#
# openinpdf rev 3 (~/.claude-scratch/pdfpane/openinpdf/design.md), 4.1 and
# 4.2: a forward search's PDF joins the .tex where it has no tab or hides
# in the .tex's group, on every route, only while the .tex is the active
# view; at the landing the keyboard goes back to the .tex only if it is
# still where the hand-off put it. The REAL command (run(), _join_wanted,
# open_at, _open_pdf, ready()); faked: resolve_pdf (the PDF given), the
# search itself (recorded), and for a new tab unlock, the backend and the
# load (as reopen_probe's Opens). The reverts are in docs/PLAN.md's "Show
# this line in main.pdf".


class TexSource(SourceView):
    """A .tex the command runs in: the caret at 0, line 1."""

    def rowcol(self, point): return (0, 0)
    def change_count(self): return 0
    def sel(self): return [sublime.Region(0)]


class JoinWindow(OpenWindow):
    """OpenWindow, whose new_file makes a PDF tab RIGHT of the focused
    sheet, as Sublime puts a new_file(ADD_TO_SELECTION) beside the .tex
    (MEASURED, 'F5 cause'; openinpdf rig RQ6 J2/J4)."""

    def new_file(self, flags=0, syntax=""):
        self.new_files.append(flags)
        tab = TP.FakeTab()
        focused = unwrap(self.focused) if self.focused is not None else None
        group = max(0, self.get_view_index(focused)[0]) \
            if focused is not None else 0
        views = self.groups[group]
        at = views.index(focused) + 1 if focused in views else len(views)
        tab._window = self
        views.insert(at, tab)
        if flags & sublime.ADD_TO_SELECTION:
            self.selected[group].add(tab.id())
        else:
            self.selected[group] = {tab.id()}
        self._focus_to(tab)
        return sublime.fresh(tab)


class Forward:
    """A forward search's world: resolve_pdf answers `target`; the search
    is recorded, not run; open_at's add_to_selection recorded; with `new`,
    a new tab's open (unlock, the backend, the load) faked."""

    def __init__(self, target, new=False):
        self.target, self.new = target, new
        self.flags = []
        self.searched = []
        self.loads = []

    def __enter__(self):
        self.saved = (V.resolve_pdf, V.Viewer.forward_search, P.open_at,
                      P.unlock, V.backend_for, V.Viewer.start,
                      sublime.active_window)
        world = self
        # Sublime's active window: the pressing .tex's (press_forward sets
        # it), or the one a row moves him to (FRONT).
        sublime.active_window = lambda: FRONT[0]
        real_open_at = P.open_at
        V.resolve_pdf = lambda *a, **k: world.target
        V.Viewer.forward_search = lambda viewer, *a, **k: \
            world.searched.append(viewer)

        def open_at(window, path, page=None, on_ready=None,
                    add_to_selection=False):
            world.flags.append(add_to_selection)
            return real_open_at(window, path, page, on_ready,
                                add_to_selection)
        P.open_at = open_at
        if self.new:
            P.unlock = lambda w, path, proceed: proceed(None)
            backend = MP.FakeBackend({1: 1})
            V.backend_for = lambda path: backend

            def start(viewer, on_ready=None, on_error=None, carried=None):
                def load():
                    viewer.layout = Layout([MP.Box() for _ in range(4)],
                                           chrome=24.0)
                    viewer.layout.set_width(800)
                    viewer.width = 800
                    unwrap(viewer.view).extent = (
                        800.0, viewer.layout.total_height())
                    viewer.write_buffer()
                    viewer._claim(os.stat(viewer.path))
                    viewer.tab_place.goto(1, remember=False)
                    world.loads.append(viewer)
                    if on_ready:
                        on_ready()
                sublime.set_timeout(load, 0)
            V.Viewer.start = start
        return self

    def __exit__(self, *exc):
        (V.resolve_pdf, V.Viewer.forward_search, P.open_at, P.unlock,
         V.backend_for, V.Viewer.start, sublime.active_window) = self.saved
        FRONT[0] = None
        for viewer in self.loads:
            MP.done_closing(viewer)
            window = viewer.view.window()
            if window is not None:
                window.remove(unwrap(viewer.view))
        return False


_PDFS = [0]


def fresh_pdf():
    """A PDF name no earlier row used: the harness's windows list every
    view made while it is valid, so find_view could meet an earlier row's
    tab of "fake doc.pdf" in another window."""
    _PDFS[0] += 1
    return "join %d.pdf" % _PDFS[0]


#: Sublime's active window inside a Forward block.
FRONT = [None]


def press_forward(source, menu=None):
    """He presses forward search in `source` (the key; `menu`, an event:
    the .tex's right-click row, in Sublime's measured order), in its window,
    the active one."""
    FRONT[0] = source.window()
    command = P.PdfPaneForwardSearchCommand(source)
    if menu is None:
        command.run(None)
    else:
        P._MenuSlot.key = None
        command.is_enabled(event=menu, in_menu=True)
        command.description(event=menu, in_menu=True)
        command.is_visible(event=menu, in_menu=True)
        if command.is_enabled(event=menu, in_menu=True):
            command.run(None, event=menu, in_menu=True)
    sublime.drain()


def tex_with_pdf(order="pdf-first", group=0, window=None):
    """A JoinWindow (or `window`): main.tex selected alone in group 0 and
    focused, the PDF tab hidden in `group` (before or after the .tex in tab
    order). Returns (window, tex, pdf view, viewer)."""
    window = window or JoinWindow()
    tex = TexSource(tex_file("main.tex"))
    backend = MP.FakeBackend({1: 1})
    if order == "tex-first":
        window.add(tex, 0, select=False)
    view, v = MP.fake_tab(window, 4, backend, name=fresh_pdf(), group=group,
                          select=False)
    if order != "tex-first":
        window.add(tex, 0, select=False)
    window.selected[0] = {tex.id()}
    if group != 0:
        window.selected[group] = {view.id()} if window.selected.get(group) \
            is None else window.selected[group]
    window.focus_view(tex)
    return window, tex, view, v


def done(window, view, v):
    MP.done_closing(v)
    window.remove(view)


@row("OPJ1")
def _():
    """No tab: a new tab right of the .tex, joined (ADD_TO_SELECTION), the
    keyboard back on the .tex at the landing. Revert: add_to_selection
    never passed."""
    window = JoinWindow()
    tex = TexSource(tex_file("main.tex"))
    other = TexSource(tex_file("other.tex"))
    window.add(tex, 0, select=False)
    window.add(other, 0, select=False)
    window.selected[0] = {tex.id()}
    window.focus_view(tex)
    path = os.path.join(MP.TMP, "solo.pdf")
    with open(path, "wb") as f:
        f.write(b"%PDF-1.4 the fake load reads nothing here\n%%EOF\n")
    with Forward(path, new=True) as world:
        press_forward(tex)
        sublime.drain()
        opened = world.loads[0].view if world.loads else None
        order = tab_order(window)
        check("OPJ1 no tab: a new tab right of the .tex, .tex | PDF, the "
              "keyboard back on the .tex",
              opened is not None and world.flags == [True]
              and window.new_files[-1] & sublime.ADD_TO_SELECTION
              and order.index(unwrap(opened).id()) == order.index(tex.id())
              + 1 and selection(window) == ids(tex, opened)
              and window.focused is tex and len(world.searched) == 1,
              "flags=%s order=%s selected=%s focused=%s" % (
                  world.flags, order, sorted(selection(window)),
                  getattr(window.focused, "_id", None)))


@row("OPJ2")
def _():
    """The PDF hidden in the .tex's group, on either side: it joins on its
    own tab-order side, no tab moved, the keyboard back on the .tex.
    Revert: add_to_selection never passed (the PDF alone, then hidden by
    the refocus: AS5)."""
    for order in ("pdf-first", "tex-first"):
        window, tex, view, v = tex_with_pdf(order)
        try:
            before = tab_order(window)
            with Forward(v.path) as world:
                press_forward(tex)
            check("OPJ2 hidden in the .tex's group (%s): joined on its "
                  "side, no tab moved, the keyboard on the .tex" % order,
                  world.flags == [True]
                  and selection(window) == ids(tex, view)
                  and tab_order(window) == before
                  and window.focused is tex and len(world.searched) == 1,
                  "flags=%s selected=%s focused=%s" % (
                      world.flags, sorted(selection(window)),
                      getattr(window.focused, "_id", None)))
        finally:
            done(window, view, v)


@row("OPJ3")
def _():
    """The PDF in another group: no join; brought forward there alone, the
    .tex stays selected in its own. Revert: the join's group test."""
    window = JoinWindow()
    window.groups[1], window.selected[1] = [], set()
    window, tex, view, v = tex_with_pdf("pdf-first", group=1, window=window)
    try:
        bystander = TexSource(tex_file("notes.tex"))
        window.add(bystander, 1, select=True)
        window.focus_view(tex)
        with Forward(v.path) as world:
            press_forward(tex)
        check("OPJ3 another group: no join, the PDF alone in its group, the "
              ".tex in its own",
              world.flags == [False] and selection(window, 0) == ids(tex)
              and selection(window, 1) == ids(view)
              and window.focused is tex,
              "flags=%s g0=%s g1=%s" % (world.flags,
                                        sorted(selection(window, 0)),
                                        sorted(selection(window, 1))))
    finally:
        done(window, view, v)


@row("OPJ4")
def _():
    """Already selected beside the .tex: no join, no select_sheets."""
    window, tex, view, v = tex_with_pdf("tex-first")
    try:
        window.selected[0] = ids(tex, view)
        window.focus_view(tex)
        with Forward(v.path) as world:
            press_forward(tex)
        check("OPJ4 already selected: no join, no select_sheets, the pair "
              "kept", world.flags == [False] and window.select_calls == []
              and selection(window) == ids(tex, view)
              and window.focused is tex,
              "flags=%s calls=%s" % (world.flags, window.select_calls))
    finally:
        done(window, view, v)


@row("OPJ5")
def _():
    """The PDF in another window: no join; that tab answers, the .tex's
    window untouched. Revert: the join's window test."""
    home = JoinWindow()
    backend = MP.FakeBackend({1: 1})
    view, v = MP.fake_tab(home, 4, backend, name=fresh_pdf())
    window = JoinWindow()
    tex = TexSource(tex_file("main.tex"))
    window.add(tex, 0, select=True)
    window.focus_view(tex)
    try:
        with Forward(v.path) as world:
            press_forward(tex)
        check("OPJ5 another window: no join, the .tex's window untouched",
              world.flags == [False] and selection(window) == ids(tex)
              and window.focused is tex and len(world.searched) == 1,
              "flags=%s selected=%s" % (world.flags,
                                        sorted(selection(window))))
    finally:
        done(home, view, v)


@row("OPJ6")
def _():
    """The join by where the PDF is, never by the route: OPJ2's
    arrangement through the .tex's right-click row joins as the key does.
    (FS7b pins open_at without the flag.) Revert: the flag tied to
    in_menu (the key's red in OPJ2) or never passed."""
    event = {"text_point": 0, "x": 1.0, "y": 1.0}
    window, tex, view, v = tex_with_pdf("pdf-first")
    real_state = P._menu_state
    P._menu_state = lambda source: P.MenuState(8, v.path)
    try:
        with Forward(v.path) as world:
            press_forward(tex, menu=event)
        check("OPJ6 the menu's route joins as the key's",
              world.flags == [True] and selection(window) == ids(tex, view)
              and window.focused is tex and len(world.searched) == 1,
              "flags=%s selected=%s" % (world.flags,
                                        sorted(selection(window))))
    finally:
        P._menu_state = real_state
        done(window, view, v)


@row("OPJ7")
def _():
    """The source not the active view (a direct call from another view's
    plugin, S5): no join, today's open. Revert: _join_wanted's active-view
    test."""
    window, tex, view, v = tex_with_pdf("pdf-first")
    try:
        other = TexSource(tex_file("other.tex"))
        window.add(other, 0, select=False)
        window.selected[0] = ids(tex, other)
        window.focus_view(other)
        with Forward(v.path) as world:
            press_forward(tex)
        check("OPJ7 the source not active: no join",
              world.flags == [False], "flags=%s" % world.flags)
    finally:
        done(window, view, v)


@row("OPK1")
def _():
    """A laid PDF in another group, the keyboard on it at the landing: back
    to the .tex. Revert: the check too strict (only with the source
    active)."""
    window = JoinWindow()
    window.groups[1], window.selected[1] = [], set()
    window, tex, view, v = tex_with_pdf("pdf-first", group=1, window=window)
    try:
        window.focus_view(tex)
        with Forward(v.path) as world:
            press_forward(tex)
        check("OPK1 the keyboard on the PDF at the landing: back on the "
              ".tex", window.focused is tex and len(world.searched) == 1,
              "focused=%s" % getattr(window.focused, "_id", None))
    finally:
        done(window, view, v)


def loading(v):
    """v's load not landed yet: its layout taken away; returns the
    landing, which gives it back and posts its waiters."""
    layout = v.layout
    v.layout = None

    def land():
        v.layout = layout
        v._post_landing_waiters()
        sublime.drain()
    return land


@row("OPK2")
def _():
    """He moved to another tab while the PDF loaded: no refocus, his
    selection kept (AS2's shape). Revert: the refocus check removed."""
    window, tex, view, v = tex_with_pdf("pdf-first")
    try:
        other = TexSource(tex_file("other.tex"))
        window.add(other, 0, select=False)
        land = loading(v)
        with Forward(v.path) as world:
            press_forward(tex)
            joined = selection(window) == ids(tex, view)
            window.focus_view(other)            # he moves on
            land()
        check("OPK2 moved during the load: the keyboard and his selection "
              "stay", joined and window.focused is other
              and selection(window) == ids(other)
              and len(world.searched) == 1,
              "joined=%s focused=%s selected=%s" % (
                  joined, getattr(window.focused, "_id", None),
                  sorted(selection(window))))
    finally:
        done(window, view, v)


@row("OPK3")
def _():
    """A locked tab (a found tab with no Viewer, locked): its own line,
    the keyboard stays on it -- it is asked for its password there (pin
    #7, unchanged by his decision 2026-12-12)."""
    window, tex, view, v = tex_with_pdf("tex-first")
    try:
        window.selected[0] = ids(tex, view)
        window.focus_view(tex)
        del V.VIEWERS[view.id()]
        V._locked.add(view.id())
        # The ask itself is pwfocus's (its probe runs mutool): recorded,
        # the explicit one (his press), not the activations.
        real_front, asks = P._front, []
        P._front = lambda window, explicit=None, **k: \
            explicit is not None and asks.append(explicit)
        try:
            locked = V.locked_now(view)
            with Forward(v.path) as world:
                press_forward(tex)
        finally:
            P._front = real_front
            V._locked.discard(view.id())
            V.VIEWERS[view.id()] = v
        check("OPK3 a locked tab keeps the keyboard, and is asked there",
              locked and window.focused is view and not world.searched
              and asks == [view],
              "locked=%s focused=%s asks=%d" % (
                  locked, getattr(window.focused, "_id", None), len(asks)))
    finally:
        done(window, view, v)


@row("OPK10")
def _():
    """His decision 2026-12-12 ("Stay in the .tex"): a tab kept with no
    Viewer and NOT locked (its file missing, its load failed) refuses the
    press: the keyboard back on the .tex, the tab's own line told there
    and kept on the tab -- there its "this tab's" names the PDF's tab and
    its PdfPane: Reload says where it works (the review's F1; red on
    1834d27, the Reload clause red on f2d08cb). Revert: that branch's plain
    `return V.say_own_line(view)` (master's)."""
    window, tex, view, v = tex_with_pdf("tex-first")
    try:
        window.selected[0] = ids(tex, view)
        window.focus_view(tex)
        name = os.path.basename(v.path)
        own = ("PdfPane: could not open %s -- this tab's mutool runs in "
               "WSL's Debian, which cannot reach %s on a network share; "
               "PdfPane: Reload tries again" % (name, name))
        own_tex = ("PdfPane: could not open %s -- %s's tab's mutool runs in "
                   "WSL's Debian, which cannot reach %s on a network share; "
                   "PdfPane: Reload in %s's tab tries again"
                   % (name, name, name, name))
        view.set_status("pdfpane_err", own)
        del V.VIEWERS[view.id()]
        try:
            locked = V.locked_now(view)
            with Forward(v.path) as world:
                press_forward(tex)
        finally:
            V.VIEWERS[view.id()] = v
        told = tex.get_status(V.FORWARD_STATUS_KEY)
        check("OPK10 a kept tab (not locked) refuses: the keyboard back on "
              "the .tex, its line on the .tex (naming the PDF's tab) and "
              "still on the tab",
              not locked and window.focused is tex and not world.searched
              and told == own_tex and view.get_status("pdfpane_err") == own,
              "locked=%s focused=%s told=%r" % (
                  locked, getattr(window.focused, "_id", None), told))
        view.erase_status("pdfpane_err")
    finally:
        done(window, view, v)


@row("OPK11")
def _():
    """The review's F1, master's older route: a press kept while a build
    writes the PDF, and the build ends `changed`: the press is dropped and
    its .tex is told the PDF's held line -- "since this tab read it" there
    names the PDF's tab, its Reload remedies say "in x.pdf's tab" (PdfPane:
    Reload does nothing from the .tex, OPK12), the PDF's own line keeps its
    words. Red on 1834d27, and on f2d08cb (the Reload clauses). Revert:
    the teller without declined.told_on_source."""
    window, tex, view, v = tex_with_pdf("pdf-first")
    try:
        v._enter(V.declined.WRITING, V.file_state(v.path))
        with Forward(v.path) as world:
            press_forward(tex)
            kept = len(v._after_reload)
            v._enter(V.declined.CHANGED, V.file_state(v.path))
            sublime.drain()
        name = os.path.basename(v.path)
        told = tex.get_status(V.FORWARD_STATUS_KEY) or ""
        held = view.get_status(V.declined.DISK_STATUS) or ""
        want = ("PdfPane: %s changed on disk (its date or size) since %s's "
                "tab read it -- PdfPane: Reload in %s's tab reads it again "
                "-- the forward search was not run; Reload in %s's tab, then "
                "search again" % (name, name, name, name))
        check("OPK11 a kept press dropped at `changed`: the .tex's line "
              "names the PDF's tab and where Reload works, the PDF's keeps "
              "its words", kept == 1 and not world.searched and told == want
              and held == want.replace("%s's tab" % name, "this tab")
              .replace("Reload in this tab", "Reload"),
              "kept=%d told=%r held=%r" % (kept, told, held))
    finally:
        done(window, view, v)


@row("OPK12")
def _():
    """The review's F1, its remedies: which remedy of a line told on the
    .tex works FROM the .tex. Measured, the premise of told_on_source's
    Reload rewrite: PdfPane: Reload in the .tex is not visible and not
    enabled (Sublime's palette hides such a row, a measured fact), and a
    direct run there reloads nothing and reopens nothing. PdfPane: Status
    from the .tex works: its text holds the PDF tab's own line (Open PDF
    tabs; its Tools part is every place's whatever the subject). Green on
    f2d08cb too: a
    measurement, not a change."""
    window, tex, view, v = tex_with_pdf("pdf-first")
    try:
        own = ("PdfPane: could not open %s -- see the console; PdfPane: "
               "Reload tries again" % os.path.basename(v.path))
        view.set_status("pdfpane_err", own)
        reloads, reopens = [], []
        real_reload, real_reopen = v.reload, V.reopen
        v.reload = lambda *a, **k: reloads.append(a)
        V.reopen = lambda *a, **k: reopens.append(a)
        try:
            command = P.PdfPaneReloadCommand(tex)
            shown, enabled = command.is_visible(), command.is_enabled()
            command.run(None)
            sublime.drain()
        finally:
            v.reload, V.reopen = real_reload, real_reopen
        check("OPK12 PdfPane: Reload in the .tex: hidden, disabled, and a "
              "run does nothing",
              not shown and not enabled and not reloads and not reopens,
              "visible=%s enabled=%s reloads=%d reopens=%d" % (
                  shown, enabled, len(reloads), len(reopens)))
        # Status's parts that depend on where it runs: its subject is the
        # view in front (status.subject_of); its Tools part takes no
        # subject at all (status_lines calls tools_lines()), and the fake
        # backend has no tools to list.
        # He runs it in the .tex's window, Sublime's active one.
        window.focus_view(tex)
        real_active = sublime.active_window
        sublime.active_window = lambda: window
        try:
            subject = P.status.subject_of(window)
            tabs = "\n".join(P.status.tabs_lines([window]))
            sync = "\n".join(P.status.synctex_lines(subject))
        finally:
            sublime.active_window = real_active
        check("OPK12 PdfPane: Status from the .tex: about the .tex, and the "
              "PDF tab's own line is in it",
              subject is tex and own in tabs
              and "This tab is a LaTeX source file" in sync,
              "subject=%s own=%s" % (getattr(subject, "_id", None),
                                     own in tabs))
        view.erase_status("pdfpane_err")
    finally:
        done(window, view, v)


@row("OPK4")
def _():
    """N2: the PDF in another window. The .tex's window still on the .tex at
    the landing: refocused; on a third view: not. Revert: the refocus
    check removed (the second arm)."""
    for arm in ("source", "third"):
        home = JoinWindow()
        backend = MP.FakeBackend({1: 1})
        view, v = MP.fake_tab(home, 4, backend, name=fresh_pdf())
        window = JoinWindow()
        tex = TexSource(tex_file("main.tex"))
        third = TexSource(tex_file("third.tex"))
        window.add(tex, 0, select=True)
        window.add(third, 0, select=False)
        window.focus_view(tex)
        focused = []
        real_focus = window.focus_view

        def focus_view(target, real_focus=real_focus, focused=focused):
            focused.append(unwrap(target))
            real_focus(target)
        window.focus_view = focus_view
        try:
            land = loading(v)
            with Forward(v.path) as world:
                press_forward(tex)
                if arm == "third":
                    window.focus_view(third)
                mark = len(focused)
                land()
            refocused = tex in focused[mark:]
            check("OPK4 another window, the .tex's window on the %s at the "
                  "landing: %s" % (arm, "refocused" if arm == "source"
                                   else "not refocused"),
                  refocused == (arm == "source")
                  and window.focused is (tex if arm == "source" else third)
                  and len(world.searched) == 1,
                  "refocused=%s focused=%s" % (
                      refocused, getattr(window.focused, "_id", None)))
        finally:
            done(home, view, v)


@row("OPK5")
def _():
    """N4: a PDF already joined beside the .tex and still loading: the
    keyboard back on the .tex at its landing. Revert: the check too strict
    (only with the source active)."""
    window, tex, view, v = tex_with_pdf("tex-first")
    try:
        window.selected[0] = ids(tex, view)
        window.focus_view(tex)
        land = loading(v)
        with Forward(v.path) as world:
            press_forward(tex)
            at_press = window.focused is view
            land()
        check("OPK5 already joined and loading: on the PDF until it lands, "
              "then back on the .tex",
              at_press and window.focused is tex
              and selection(window) == ids(tex, view)
              and len(world.searched) == 1,
              "at press=%s focused=%s" % (
                  at_press, getattr(window.focused, "_id", None)))
    finally:
        done(window, view, v)


@row("OPK6")
def _():
    """His decision 2026-12-12 ("Stay in the .tex"; master kept the
    keyboard on the PDF here, 9df56ef's N1): disk_allows -- the real one
    -- refuses the press. Reads paused while the PDF changes on disk (the
    rig's "is changing on disk -- try again in a moment", vhH box 7), the
    file gone, `changed` with no dialog (item P: a password asked now),
    and `changed` with the dialog answered Cancel: never searched, never
    kept, the keyboard back on the .tex; the refusal's line on the .tex's
    bar and on the PDF's (Cancel: no line, as before). Reverts: the
    refused route's refocus dropped (master's `elif will_repeat`), all
    arms; disk_allows' telling of the .tex dropped, the three line arms.
    The .tex's copy of item P's line names the PDF's tab, never "this
    tab" (the review's F1; red on 1834d27). And a generation retired while the dialog is up (a plugin reload
    inside it) goes on with nothing: the keyboard stays where the box left
    it, nothing told (pdfpane_modal's rule; revert: the refocus with no
    retired test)."""
    real_dialog = sublime.ok_cancel_dialog
    for arm in ("paused", "gone", "changed, no dialog", "changed, Cancel",
                "changed, retired in the dialog"):
        window, tex, view, v = tex_with_pdf("pdf-first")
        asked = []
        try:
            if arm == "paused":
                v._pause()
                want = V.declined.paused_line(v.path)
            elif arm == "gone":
                v._enter(V.declined.GONE, None)
                want = V.declined.gone_line(v.path)
            else:
                v._enter(V.declined.CHANGED, V.file_state(v.path))
                if arm == "changed, no dialog":
                    v.password_now = lambda: True
                    want = v._changed_line()
                else:
                    want = None
            # On the .tex the PDF's "this tab" names the PDF's tab (the
            # review's F1): item P's "close this tab and open x.pdf again"
            # read in the .tex said to close the .tex.
            name = os.path.basename(v.path)
            want_tex = want and want.replace(
                "close this tab", "close %s's tab" % name)
            retire = arm.endswith("dialog") and arm != "changed, no dialog"

            def dialog(*a, **k):
                asked.append(a)
                if retire:
                    V.sublime.retired = True
                return retire               # his Reload, in the retired arm
            sublime.ok_cancel_dialog = dialog
            try:
                with Forward(v.path) as world:
                    press_forward(tex)
            finally:
                V.sublime.retired = False
            told = tex.get_status(V.FORWARD_STATUS_KEY) or None
            on_pdf = view.get_status("pdfpane_sync") or None
            check("OPK6 refused (%s): %s, the line on its bar%s" % (
                      arm, "the keyboard stays on the PDF" if retire
                      else "the keyboard back on the .tex",
                      " and the PDF's" if want else " (none)"),
                  window.focused is (view if retire else tex)
                  and not world.searched
                  and not v._after_reload and told == want_tex
                  and on_pdf == want
                  and "this tab" not in (told or "")
                  and len(asked) == (0 if want else 1),
                  "focused=%s told=%r pdf=%r asked=%d kept=%d" % (
                      getattr(window.focused, "_id", None), told, on_pdf,
                      len(asked), len(v._after_reload)))
        finally:
            sublime.ok_cancel_dialog = real_dialog
            v.__dict__.pop("password_now", None)
            done(window, view, v)


@row("OPK7")
def _():
    """F4: the kept press's refocus is the checked one too. A press kept
    by the real disk_allows (a build writes the PDF) at the landing of a
    loading PDF: back on the .tex if the keyboard is still on the PDF; not
    if he moved to another tab. Revert: that branch's plain
    focus_view(source)."""
    for arm in ("stayed", "moved"):
        window, tex, view, v = tex_with_pdf("pdf-first")
        try:
            other = TexSource(tex_file("other.tex"))
            window.add(other, 0, select=False)
            v._enter(V.declined.WRITING, V.file_state(v.path))
            land = loading(v)
            with Forward(v.path) as world:
                press_forward(tex)
                if arm == "moved":
                    window.focus_view(other)
                land()
            want = tex if arm == "stayed" else other
            kept = [step for step in v._after_reload
                    if getattr(step, "tell_source", None) is not None]
            check("OPK7 kept (a build writes the PDF), the keyboard %s: %s"
                  % (arm, "back on the .tex" if arm == "stayed"
                     else "stays where he went"),
                  len(kept) == 1 and window.focused is want
                  and not world.searched,
                  "kept=%d focused=%s" % (len(kept), getattr(
                      window.focused, "_id", None)))
        finally:
            v._after_reload = []
            done(window, view, v)


@row("OPK9")
def _():
    """The re-check (F2b): the PDF in another window, whose window the
    hand-off raised, so it is Sublime's active one at the landing; the
    .tex's window still on the .tex: refocused -- the PDF's OWN window is
    allowed, not only the .tex's. Revert: only the .tex's window allowed."""
    home = JoinWindow()
    backend = MP.FakeBackend({1: 1})
    view, v = MP.fake_tab(home, 4, backend, name=fresh_pdf())
    window = JoinWindow()
    tex = TexSource(tex_file("main.tex"))
    window.add(tex, 0, select=True)
    window.focus_view(tex)
    focused = []
    real_focus = window.focus_view

    def focus_view(target):
        focused.append(unwrap(target))
        real_focus(target)
    window.focus_view = focus_view
    try:
        land = loading(v)
        with Forward(v.path) as world:
            press_forward(tex)
            FRONT[0] = home                 # the hand-off raised it
            mark = len(focused)
            land()
        check("OPK9 the PDF's own window in front at the landing: the "
              ".tex refocused", tex in focused[mark:]
              and len(world.searched) == 1,
              "focused after=%s" % [getattr(f, "_id", None)
                                    for f in focused[mark:]])
    finally:
        done(home, view, v)


@row("OPK8")
def _():
    """F2: he went to another Sublime window while the PDF loaded: the
    .tex's window's active view is still the PDF (active_view is per
    window), but no refocus -- focus_view there would raise the .tex's
    window over the one he is in. Revert: the active-window test."""
    window, tex, view, v = tex_with_pdf("pdf-first")
    elsewhere = JoinWindow()
    try:
        land = loading(v)
        with Forward(v.path) as world:
            press_forward(tex)
            on_pdf = window.focused is view
            FRONT[0] = elsewhere            # he switches windows
            land()
        check("OPK8 another Sublime window in front at the landing: no "
              "refocus", on_pdf and window.focused is view
              and len(world.searched) == 1,
              "on pdf=%s focused=%s" % (on_pdf, getattr(window.focused,
                                                        "_id", None)))
    finally:
        done(window, view, v)


if __name__ == "__main__":
    MP.run(ROWS)

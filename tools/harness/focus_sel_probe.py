"""A multi-selection kept when PdfPane brings a hidden tab forward (item
084, docs/PLAN.md "Focus keeps the selection"): rows FS1-FS7.
`focus_sel_probe.py FS1 FS5` runs those rows.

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
adopt_loaded (recorded, not run) -- the row is about the focus line in
_open_named's proceed, which runs for real.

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
    that view joins the pair with the keyboard before it is adopted.
    Master: the pair collapses to it. Faked: plain_view, drop_preview_
    clones, unlock, adopt_loaded (see the docstring). Revert: proceed's
    plain focus_view."""
    window = TabWindow()
    plain = MP.PdfTab()
    window.add(plain, 0)
    tex, bib = hide_behind_pair(window)
    adopted = []
    saved = (V.plain_view, V.drop_preview_clones, P.unlock, P.adopt_loaded)
    V.plain_view = lambda w, name, closing=(): sublime.fresh(plain)
    V.drop_preview_clones = lambda w, name: ()
    P.unlock = lambda w, path, proceed: proceed(None)
    P.adopt_loaded = lambda view, path, password=None: adopted.append(
        (window.focused is plain, selection(window)))
    try:
        P.PdfPaneOpenCommand(window)._open_named(
            os.path.join(MP.TMP, "fake doc.pdf"), None)
        sublime.drain()
        at_adopt = adopted[0] if adopted else (None, set())
        check("FS6 Open on the hidden plain view: it joins .tex | bib with "
              "the keyboard, then is adopted",
              at_adopt[0] is True
              and {tex.id(), bib.id(), plain.id()} <= at_adopt[1],
              "at adopt=%s" % (at_adopt,))
    finally:
        V.plain_view, V.drop_preview_clones, P.unlock, P.adopt_loaded = saved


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


if __name__ == "__main__":
    MP.run(ROWS)

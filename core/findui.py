"""PdfPane's find UI: Sublime's own find panel, and a prompt as its fallback.

Sublime's find panel is the find UI for every reader (docs/PLAN.md, item 1,
step 5). Its buttons and toggles dispatch no command -- measured three times
-- so it is heard through what they DO: they move the target view's
selection. The page line of the search carries a folded, invisible suffix of
decoys built from the query (decoys.py, laid by Viewer.set_suffix), where
Sublime's find lands on it says which button or toggle was pressed and with
which options, and PdfPane's own search does the searching. Design B', "the
decoy line"; the measured rules it rests on are in
../PdfPane-Brainstorming/native_find_panel.md, and docs/PLAN.md wins where
the two differ.

Every find action ends in act() -- the panel's keys, F3 in the tab, and the
landing handler alike -- because "having two paths means they must behave
the same by construction. If F3 walks differently than 'Find', it is a
crucial inconsistency."

The prompt, show_input_panel's one line, stays as the fallback the
edge-cases step (step 6) sends a tab to when the model of Sublime's find
stops holding. How it was the find UI before B', and the three shapes
rejected on the way to it, is in its docstring. The rule that cost those
four attempts: a measurement can say a UI is possible and never that it is
right.
"""

import traceback

from . import host as sublime
from . import decoys
from . import keys
from . import matches
from . import pdftext
from . import renderer as R
from . import viewer as V

# Per window, because the prompt is. {window id: Prompt}
_BARS = {}

# Keystrokes coalesce into one search. Every keystroke starting a search
# would queue an XML fetch per candidate page, and the measured cost of one
# is 0.117 s -- so a five-letter word typed at speed is five searches racing
# and four of them wasted.
TYPE_MS = 180


def bar_for(window, create=False):
    if window is None:
        return None
    bar = _BARS.get(window.id())
    if bar is None and create:
        bar = _BARS[window.id()] = Prompt(window)
    return bar


def close_for(window):
    if window is not None:
        bar = _BARS.pop(window.id(), None)
        if bar is not None:
            bar.release()


def carry_fallback():
    """The fallback state, for a vouched reload (a fallback lasts until the
    tab is reopened, not until PdfPane's code is): plain data."""
    return {"fallback": dict(_FALLBACK), "evidence": dict(_EVIDENCE),
            "told": sorted(_TOLD)}


def take_fallback(carry):
    if not carry:
        return
    _FALLBACK.update(carry.get("fallback", {}))
    _EVIDENCE.update(carry.get("evidence", {}))
    _TOLD.update(carry.get("told", ()))


def release_all():
    """Every prompt lets go of its window's input view, each on its own:
    at the stop of this generation, whose prompts' own Escape and Enter do
    nothing from then on (viewer.shutdown, round-2 F1)."""
    for wid in list(_BARS):
        try:
            _BARS.pop(wid).release()
        except Exception:
            traceback.print_exc()


def forget_view(view):
    """A PdfPane tab is going away; take its prompt and its decoys with it,
    and its fallback: a fallback lasts until the tab is reopened (step 6)."""
    _TABS.pop(view.id(), None)
    _FALLBACK.pop(view.id(), None)
    _EVIDENCE.pop(view.id(), None)
    _TOLD.discard(view.id())
    for wid, bar in list(_BARS.items()):
        if bar.target_id == view.id():
            _BARS.pop(wid, None)
            bar.release()


def unmark(view):
    """Erase the prompt's settings from an input widget.

    Deliberately does not check is_valid() first: release() runs from
    on_done, where Sublime is already taking the panel down, and a widget
    that answers False there is exactly the one that must not keep the
    mark -- it is the view the NEXT input panel in this window will be.
    """
    if view is None:
        return
    try:
        settings = view.settings()
        for key in Prompt.SETTINGS:
            settings.erase(key)
    except Exception:                   # a view Sublime has truly finished with
        pass


def stale_mark(view):
    """This widget wears the prompt's mark but no live prompt owns it.

    The state that made "go to page" swallow its own enter. Anything that
    notices it may erase it; nothing has to.
    """
    if view is None:
        return False
    try:
        if not view.settings().get("pdf_pane_find_prompt"):
            return False
    except Exception:
        return False
    return prompt_owning(view) is None


def prompt_owning(view):
    """The Prompt whose widget this view IS, or None.

    The question every one of the prompt's key bindings has to answer, and
    a setting on the widget cannot answer it -- see Prompt.release(). This
    can: it compares the focused view against the widget a live, open
    Prompt is actually holding.
    """
    if view is None:
        return None
    for bar in _BARS.values():
        if bar.owns(view):
            return bar
    return None


# A ring of what the find plumbing actually did, for the find log in
# "PdfPane: Report a bug". Every round of "it still does not work" has
# come down to not knowing WHICH hop dropped it -- whether the key binding
# was reached at all, whether the context key was asked, whether the
# replacement took. Guessing at that from the outside has now cost three
# rounds; a list append costs nothing.
TRACE = []
TRACE_MAX = 120


def trace(line):
    TRACE.append(line)
    if len(TRACE) > TRACE_MAX:
        del TRACE[:-TRACE_MAX]


# ------------------------------------------------------------ the target
#
# The PdfPane tab each window's find panel is searching, found through a
# listener: the view the reader activated last in the window, or the tab a
# command of ours named. window.active_view() answers the tab in front even
# while the find field has the focus (4213, measured: memory
# sublime-phantom-facts, 2026-09-11), but it cannot say which tab a command
# named, nor when the target moved.
_ACTIVE = {}

# The find panel's input view, per window. Kept rather than looked up:
# window.views() does not list widgets, so there is no way to find it again
# once it has been activated -- and it is the only place the query lives.
_FOCUS = {}             # window id -> "widget" | "tab" | "foreign" (a
#                         replace or incremental find panel's input) |
#                         "other"; and
#                         ("widget", window id) -> the focused widget's
#                         view id (pwfocus's F: a widget holds the focus)
_WIDGETS = {}


def view_kind(view):
    """pwfocus (rev. 5): "widget" for a view with sheet_id() == 0 (an input
    panel, find, the console, an overlay's input, an output panel); "tab"
    for one whose sheet is not transient -- a semi-transient side-bar
    preview included (RF-TR a); None for a transient sheet, ignored (RF-TR
    b). No except (the review's F2; RF-VK measured no raise on any view,
    live, closing or dead). A dead view answers sheet_id() 0 and a
    TextSheet(0), never a sheet of None, so it reads "widget" -- but both
    callers return earlier on its window() None, and it writes no record."""
    if view.sheet_id() == 0:
        return "widget"
    sheet = view.sheet()
    if sheet is not None and sheet.is_transient():
        return None
    return "tab"


def _note_widget(view, window):
    """F's one field: a widget's activation records it; a tab's clears it
    (every measured order deactivates the widget first, #6); a transient
    sheet's leaves it."""
    kind = view_kind(view)
    if kind == "widget":
        _FOCUS[("widget", window.id())] = view.id()
    elif kind == "tab":
        _FOCUS.pop(("widget", window.id()), None)


def note_inactive(view):
    """on_deactivated: the widget it names loses the field, in every window
    (#6: by id, across windows)."""
    for key in [key for key, value in _FOCUS.items()
                if type(key) is tuple and value == view.id()]:
        _FOCUS.pop(key, None)


def focused_widget(window):
    """F's reader: the id of the widget holding `window`'s focus, or None."""
    return _FOCUS.get(("widget", window.id())) if window is not None \
        else None


def _in_front(window):
    """Is `window` the active window? By id: Sublime hands out a fresh
    wrapper for every call, so an identity test is never true (the repo
    compares windows by id everywhere). A window switch moves it at once
    (le-rig11 S0-BGSHOW); a switch to another program, or a minimize, does
    not (dev rig 2026-11-30; le-rig13 S0-APPSW)."""
    front = sublime.active_window()
    return front is not None and window is not None \
        and front.id() == window.id()


def _field_has_keyboard(window):
    """May PdfPane show the find panel in `window` now, without raising a
    window or taking the keyboard: the window is in front and its find
    field holds the keyboard. The gate of the relay's re-show
    (_Tab.rewritten), of R2's (landed) and of their payment
    (note_active).

    The field half reads F (focused_widget), not panel_focused: F is
    dropped at every deactivation of the widget (note_inactive), and
    _FOCUS is not. A switch to another window, another program or a
    minimize deactivates the field (le-rig11 141117; le-rig13 S0-APPSW)
    while active_window() can still name the window left, so with F the
    gate fails there, and with _FOCUS's "widget" it would pass."""
    widget = find_widget(window)
    return _in_front(window) and widget is not None \
        and focused_widget(window) == widget.id()


def _why_the_field_waits(window):
    """Why _field_has_keyboard said no, for the trace of a re-show owed."""
    return "not the active window" if not _in_front(window) \
        else "the keyboard is not in the find field"


def note_active(view):
    """Called for every view that becomes active, widgets included."""
    window = view.window()
    if window is None:
        return
    _note_widget(view, window)
    if is_find_widget(view):
        _WIDGETS[window.id()] = view
        _FOCUS[window.id()] = "widget"
        trace("activated: the find widget (element=%r)"
              % (view.element() if hasattr(view, "element") else "?"))
        state = _state(window)
        if (not state.hooked or state.reshow_owed) \
                and window.active_panel() == "find" \
                and getattr(view, "element", lambda: None)() == "find:input":
            # Find > Find... from the menu is taken to open the panel where
            # no hook sees it (unmeasured on 4213), so rule 1's origin stays
            # at whatever caret the tab had, and a toggle's re-search starts
            # there (review of 2026-09-13). Shown again by _reshow, it is
            # set. Decided here, at the activation: _reshow marks the panel
            # before it shows it, so the activation its own show_panel
            # causes finds it marked and asks for nothing more.
            #
            # And the save's relay owed it (reshow_owed, _Tab.rewritten):
            # the field's activation -- a click in it, a return to its
            # window (le-rig11 S0-BGSHOW) -- pays. Checked again at the
            # tick: a click on the tab right after the return may have
            # taken the keyboard meanwhile, and a show_panel then would
            # take it back into the field, where the next key replaces the
            # query. Then nothing is shown and the debt waits for the
            # field's next activation. The field's selection is kept
            # (keep_field), so a click's caret stays where it fell.
            sublime.set_timeout(lambda: _pay_reshow(window), 0)
        return
    if view.settings().get("is_widget"):
        # A foreign find-family panel's input (FOREIGN_PANELS) is told apart
        # from every other widget for one reader, the landing (_may_land):
        # its panel is the one the landing swaps.
        element = getattr(view, "element", lambda: None)()
        _FOCUS[window.id()] = "foreign" \
            if element in _FOREIGN_INPUTS else "other"
        if _input_panel_over_find(window, view):
            trace("activated: the input panel, in find's place")
            _panel_replaced(window)
            return
        # Named, not just counted. "some other widget" was the line in the
        # first real trace that could not be told apart from the find panel
        # failing to be recognised, and that ambiguity cost a round.
        trace("activated: widget %r, ignored"
              % (getattr(view, "element", lambda: None)() or "unnamed"))
        return                              # some other panel; changes nothing
    is_ours = V.viewer_of(view) is not None
    _FOCUS[window.id()] = "tab"
    before = _ACTIVE.get(window.id())
    # The view in front, Viewer or not (X-FIND-NOTARGET's rule): an open
    # that activates its tab does so before the Viewer exists (on_new_buffer,
    # on_activated, on_load: measured), so the record names the tab and
    # target_of answers it from the Viewer's birth on. A view that never
    # gets a Viewer -- a code tab, a results tab -- is never a target.
    _ACTIVE[window.id()] = view.id()
    # getattr, because this is a diagnostic and a diagnostic that raises is
    # worse than no diagnostic. Not every view answers every accessor.
    name = getattr(view, "file_name", lambda: None)() or "an untitled view"
    trace("activated: %s -> target is %s"
          % (name, "this tab" if is_ours else "nothing (no Viewer)"))
    owed = _OWED.pop(window.id(), None)
    if before != view.id():
        _target_changed(window, before, view if is_ours else None)
    elif is_ours and owed == view.id():
        # Its landing came while it could not take the panel's half
        # (viewer_ready): this activation, the reader's, pays it.
        trace("activated: %s -> the landing's panel half, owed" % name)
        _target_changed(window, None, view)


# window id -> the target view whose landing owes the panel's half: it came
# while that view could not take it without stealing (viewer_ready); the
# view's next activation pays it (note_active), any other drops it.
_OWED = {}


def viewer_ready(view, restored=False):
    """A Viewer's first layout landed (Viewer._loaded, the UI thread).

    The view in front of its window -- the tab or a clone of it, findui's
    record (`_ACTIVE`) -- has been the target since the Viewer's birth
    (note_active), but with no layout the panel's half was dropped
    (_reshow and _swap_panel need one): the find panel up over it shown
    again, so its suffix is laid and calibrated; a replace or incremental
    find panel up swapped, as for a tab activated with one up. A tab not in
    front of its window takes nothing: the record names the view in front,
    whatever it is.

    The half runs a tick later and only where it cannot steal (_may_land);
    otherwise it is OWED and the view's next activation pays it. Always
    owed for `restored` -- rebuild_views' tabs, a restart's and a plugin
    reload's: the activation that recorded them is the one Sublime
    synthesizes at a plugin's load, which names window.active_view() --
    the tab even while the find field has the keyboard (4213, measured:
    memory sublime-phantom-facts, 2026-09-11, 2026-10-17).

    A window with no record -- no activation heard since this module
    loaded: a restart's or a reload's background window -- takes its
    active view as the record, if that is a tab, and only the record: no
    focus is written and the half is owed, since active_view() says
    nothing about what holds the keyboard."""
    for each in V.buffer_views(view):
        window = each.window()
        if window is None:
            continue
        taken = False
        if window.id() not in _ACTIVE:
            front = window.active_view()
            if front is not None and view_kind(front) == "tab" \
                    and _view_in(window, front.id()) is not None:
                _ACTIVE[window.id()] = front.id()
                taken = True
        if not _same_view(target_of(window), each):
            continue
        if restored or taken:
            _owe(window, each, "restored" if restored else "taken")
            continue
        sublime.set_timeout(lambda window=window, each=each:
                            _land(window, each), 0)


def _owe(window, view, why):
    _OWED[window.id()] = view.id()
    trace("loaded: %s -> the target; the panel half owed (%s)"
          % (getattr(view, "file_name", lambda: None)() or "an untitled view",
             why))


def _land(window, view):
    """The landing's panel half, one tick after _loaded: a forward search's
    on_ready refocuses its .tex inside _loaded, and the half must see that,
    whenever its activation comes."""
    if not _same_view(target_of(window), view):
        return
    reason = _may_land(window, view)
    if reason is not None:
        _owe(window, view, reason)
        return
    trace("loaded: %s -> the target, laid out"
          % (getattr(view, "file_name", lambda: None)() or "an untitled view"))
    _target_changed(window, None, view)


def _may_land(window, view):
    """None when the landing's panel half may run over `view` now, else
    why not. It shows the panel and may focus the view (_reshow's
    keep_focus, _swap_panel), so only: `window` the active window (a
    background window's focus_view raises it: measured, F5 rig), `view`
    its front sheet (an image sheet clicked activates nothing: pwfocus
    rig), not a side bar preview (semi-transient: the side bar may hold the
    keyboard, unmeasured), and the keyboard in that tab or in the find field
    (not an overlay's or another panel's input: `_FOCUS` "other"). A
    replace or incremental find panel's input ("foreign") may: its panel
    is the one the half swaps for the find panel, as ctrl+h pressed there
    would (_swap_panel; his call 2026-09-23, "swap"), in the same panel
    slot of the same window -- no window raised, no sheet changed; only
    what was typed in that input goes (the coordinator's call, for him to
    overrule: the fix brief chose "accept", the builder found this price;
    his 2026-09-23 decision accepts that loss when he clicks a PDF tab, not
    at a landing)."""
    active = sublime.active_window()
    if active is None or active.id() != window.id():
        return "not the active window"
    sheet = window.active_sheet()
    front = sheet.view() if sheet is not None else None
    if front is None or front.id() != view.id():
        return "not the front sheet"
    if getattr(sheet, "is_semi_transient", lambda: False)():
        return "a preview"
    if _FOCUS.get(window.id()) not in ("tab", "widget", "foreign"):
        return "the keyboard elsewhere"
    return None


def _input_panel_over_find(window, view):
    """Is `view` an input panel's field taking the find panel's place?

    show_input_panel -- Go to page, a password, the print range, PDF path,
    another package's -- puts its field where find was and runs no
    show_panel, so the pre-hook never sees find replaced, and its Escape is
    a hide_panel over a panel that is no longer find. The park stayed under
    it, "150 characters selected" with no time limit (rig, 2026-11-22,
    decoy counts and selection, B1 and B2). The field's activation is the
    one thing of it that reaches PdfPane, for every input panel, so the
    rule is kept here: the panel closing collapses the selection (PLAN
    item 1, decided 2026-09-12).

    `hooked` says find's session was up; ONE panel slot says the input
    panel ended it. An overlay's field -- Goto Anything, the command
    palette -- is not input:input, and leaves find up. PdfPane's own
    prompt is find itself, the fallback's, and keeps its own behaviour:
    owned once shown, and `opening` while show_input_panel runs, since
    Sublime activates the field inside that call (rig, 2026-11-22, park
    collapse fix, 4215 and 4213; active_panel() reads "input" by then).

    And only while the target's selection IS the park: `hooked` can
    outlive find on a route no hook sees, and then the selection is the
    reader's own, which an input panel must not move (the review's N1).
    """
    element = getattr(view, "element", None)
    state = _WINDOWS.get(window.id())       # asked, not made
    if element is None or element() != INPUT_PANEL \
            or state is None or not state.hooked:
        return False
    bar = bar_for(window)
    return prompt_owning(view) is None \
        and not (bar is not None and bar.opening) and _parked(window)


def recheck_vim(view):
    """The listener's on_activated, and only it -- not the find commands
    that call note_active too, where it would run on every F3 (review of
    step 6, B5). The vim question asked again at the moment the reader looks
    at a PDF tab, and not only when ignored_packages changes: a package
    installed while the answer was being cached would otherwise stay
    unseen. One find_resources() per activation. A tab that now has a
    reason to use the prompt loses its decoys at once."""
    global _vim
    viewer = V.viewer_of(view)
    if viewer is None or is_find_widget(view):
        return
    _vim = None
    _drop_if_fallen(view, viewer)


def find_widget(window):
    widget = _WIDGETS.get(window.id()) if window is not None else None
    return widget if widget is not None and widget.is_valid() else None


def forget_window(window):
    if window is not None:
        forget_window_id(window.id())


def forget_closed(open_ids):
    """Every record of a window not in `open_ids` dropped (pwfocus #11)."""
    # Every dict a window is known by: the take writes _ACTIVE and _OWED
    # with no _FOCUS (viewer_ready), so _FOCUS alone missed such a window.
    held = {key if type(key) is int else key[1] for key in _FOCUS} \
        | set(_ACTIVE) | set(_OWED)
    for window_id in held - set(open_ids):
        forget_window_id(window_id)


def forget_window_id(window_id):
    """forget_window by the id alone: for a window already closed (pwfocus's
    _front drops the records of windows no longer open, #11)."""
    _ACTIVE.pop(window_id, None)
    _OWED.pop(window_id, None)
    _WIDGETS.pop(window_id, None)
    _FOCUS.pop(window_id, None)
    _FOCUS.pop(("widget", window_id), None)
    _WINDOWS.pop(window_id, None)


def _view_in(window, view_id):
    for view in window.views():
        if view.id() == view_id:
            return view
    return None


def _same_view(a, b):
    """Are `a` and `b` the same view? By id, never by identity: Sublime
    hands out a fresh View object from window.views(), active_view() and
    every listener callback, so `is` is False between two handles to one
    tab (review of 2026-09-13). View's own == compares ids too; this
    also answers None safely."""
    return a is not None and b is not None and a.id() == b.id()


def target_of(window):
    """The PdfPane tab this window's find panel belongs to, or None."""
    if window is None:
        return None
    view_id = _ACTIVE.get(window.id())
    if view_id is None:
        return None
    view = _view_in(window, view_id)
    return view if view is not None and V.viewer_of(view) is not None else None


def viewer_of(window):
    view = target_of(window)
    return V.viewer_of(view) if view is not None else None


# TWO predicates, and the difference is the point (2026-09-23). The query
# field is the ONE input PdfPane reads a query out of, and it must name
# exactly one thing; the family below is every find-panel input a refused
# key can be pressed in, which is wider. Sublime's element() spellings are
# its API reference's (View.element in Lib/python314/sublime.py).
FIND_FIELD = "find:input"
# Sublime's input panel, any package's: show_input_panel's field, one per
# window -- Go to page, PdfPane's password and range prompts, the side bar's
# Rename..., prompt_goto_line (Goto Line... and ctrl+g are the Goto overlay
# instead, goto_anything:input).
INPUT_PANEL = "input:input"
_FIND_FAMILY = (FIND_FIELD, "incremental_find:input",
                "replace:input:find", "replace:input:replace",
                "find_in_files:input:find", "find_in_files:input:location",
                "find_in_files:input:replace")


def is_find_widget(view):
    """Is `view` THE find field, the input PdfPane takes the query from?

    Only find:input. Incremental find spells its own input
    incremental_find:input, and accepting that here poisoned _WIDGETS with
    it: PdfPane laid decoys for the incremental query, searched it, and --
    because _panel_closing returns at once when the active panel is not
    "find" -- kept it as "the find field" after escape, so F3 in the tab
    searched a query the reader could no longer see (2026-09-23).

    element() is ST4 (4050+) and is what Sublime's own history_list.py uses
    to recognise these; the settings fallback is for anything older, which
    cannot tell one widget from another and so takes any of them for the
    field.
    """
    element = getattr(view, "element", None)
    if element is not None:
        return element() == FIND_FIELD
    return bool(view.settings().get("is_widget"))


def is_find_family_widget(view):
    """Is `view` a find-family input whose find keys PdfPane answers?

    For the refusals only -- never for reading a query. The replace panel's
    two inputs are replace:input:find and replace:input:replace, and with
    the focus in either of them Replace and Replace All reached Sublime
    unrefused: only the tab being read-only stopped them, silently, which
    is what a broken button looks like (2026-09-23).

    Incremental find's field IS here, although PdfPane never reads a query
    from it: a refused key pressed there is still a key PdfPane answers for
    the tab behind it. What must NOT follow from that is an ACTION -- see
    the find_all_under guard in pdfpane._find_instead, which is where
    widening this predicate would otherwise have re-made the bug it was
    widened to fix.
    """
    element = getattr(view, "element", None)
    if element is not None:
        return element() in _FIND_FAMILY
    return bool(view.settings().get("is_widget"))


def widget_text(view):
    return view.substr(sublime.Region(0, view.size()))


def widget_query(view):
    return widget_text(view).split("\n", 1)[0]


def field_text(window):
    """All of the find field, what Sublime's own find searches for: the
    decoys are built from this, and a multi-line paste gets none (rule 8).
    "" when the field is empty or was never seen."""
    widget = find_widget(window)
    return widget_text(widget) if widget is not None else ""


def field_query(window):
    """The find field's first line, what PdfPane's search searches for."""
    return field_text(window).split("\n", 1)[0]


# ------------------------------------------------------------- the options
#
# ONE state per window, what the search runs with. Under B' the decoder
# writes it, from where each landing fell (decoys.decide); the prompt's own
# alt+r, alt+c and alt+w write it too, since the prompt has no landings.
#
# The toggle COMMANDS -- alt+r, alt+c and alt+w in Sublime's panel run
# toggle_regex, toggle_case_sensitive and toggle_whole_word -- are no longer
# a source. They were, by watching them go past, and that could never know
# the state a panel OPENS with, which Sublime remembers across sessions and
# tells nobody; and the buttons run no command at all. They are a
# cross-check now: a toggle that went past is compared with what the next
# landing read, and the trace says whether the two agree (step 3).
_TOGGLE_COMMANDS = {
    "toggle_regex": "regex",
    "toggle_case_sensitive": "case",
    "toggle_whole_word": "whole_word",
}

# Watched only to report that they are ignored.
_TOGGLE_IGNORED = {
    "toggle_preserve_case": "Preserve Case, which belongs to replace",
    "toggle_in_selection": "In Selection -- there is no text selection in "
                           "a PDF",
}


def options(window):
    """The search options for this window, a pdftext.Flags."""
    if window is None:
        return pdftext.PLAIN
    return _state(window).options


def note_toggle(window, command_name):
    """A find-panel toggle went past. Returns a message, or "".

    Called from the command hook and deliberately not replacing anything:
    the toggle must still happen, this only watches it happen. It writes no
    option (see above), and says nothing about the mode on the status line:
    "the fact that options are respected is all a user needs" (step 3).
    """
    if window is None:
        return ""
    if command_name in _TOGGLE_IGNORED:
        return "PdfPane: ignoring %s" % _TOGGLE_IGNORED[command_name]
    if command_name in _TOGGLE_COMMANDS and viewer_of(window) is not None:
        state = _state(window)
        state.toggled = command_name
        state.calibration = None        # an event of the reader's
        trace("toggle %s went past; the landing it causes reads the options"
              % command_name)
    return ""


def watching(window):
    """Is a find panel open over one of our tabs right now?

    The gate on tracing commands: every command in the editor is offered to
    the listener, and tracing all of them would be a ring full of noise by
    the time anyone read it.
    """
    return find_widget(window) is not None and viewer_of(window) is not None


def panel_focused(window):
    """Is the find widget the thing that most recently took focus?

    The gate that the first version of the button check did not have, and
    it reported a false YES on the first run: the palette's own typing --
    the reader opening "PdfPane: Find diagnostics" -- was counted as
    evidence that a button had fired. A detector that answers yes for the
    wrong reason is worse than no detector, because it is read as a
    discovery.

    Clicking a find-panel button does NOT move the focus -- the panel stays
    open and keeps it, measured 2026-08-19 -- so "the widget was the last
    thing activated" is exactly the window in which a button press could
    arrive.
    """
    return window is not None and _FOCUS.get(window.id()) == "widget"


def _button_evidence():
    """Did anything reach us while the find panel itself had the focus?

    The recorded conclusion about Sublime's find panel is that its BUTTONS
    dispatch no command, and it rests on a single observer: nothing appeared
    under `sublime.log_commands` when they were clicked. That inference
    assumes the console log and a listener see the same thing, and on
    2026-08-26 the two were measured NOT to -- File > Save printed
    `command: save {"async": true}` and never reached on_text_command.

    So four command hooks and two effects (a selection that moved, a buffer
    that changed) report into the ring now, and this line says whether any
    of them fired. Nothing here proves a button IS answerable; it only
    stops one observer speaking for all of them.
    """
    return [t for t in TRACE if t.startswith("while the panel had focus: ")
            # Our own commands are not evidence of anything: pdf_pane_find
            # IS ctrl+f, and show_panel is the panel opening.
            and "pdf_pane_" not in t and "show_panel" not in t]


def diagnostics(window):
    """Everything the find plumbing knows, and everything it did.

    Ordered so the first thing a reader sees is the one that has been wrong
    three times: whether the key binding was reached at all.
    """
    asked = [t for t in TRACE if t.startswith("pdf_pane_find_step ran")]
    acted = [t for t in TRACE if t.startswith("act ")]
    pre = [t for t in TRACE if t.startswith("pre ")]
    landed = [t for t in TRACE if t.startswith("landing ")]
    lines = ["PdfPane: find log",
             # The counts read every event kept, the trace prints the last
             # 60 of them (design status-report rev 3.1, F-J).
             "  counts below are over the last %d events kept (at most %d)"
             % (len(TRACE), TRACE_MAX),
             "  a PdfPane tab behind %s" % (viewer_of(window) is not None),
             "  the find widget seen %s" % (find_widget(window) is not None),
             "",
             "  Did the key binding fire?              %s"
             % ("YES, %d time(s)" % len(asked) if asked else
                "NO -- the binding was never even considered"),
             "  Did it reach the PDF's search?         %s"
             % ("YES, %d time(s)" % len(acted) if acted else "NO"),
             "  Did the command hooks see find_next?   %s"
             % ("YES, %d time(s)" % len(pre) if pre else "NO"),
             "  Did Sublime's find land on the decoys? %s"
             % ("YES, %d time(s)" % len(landed) if landed else "NO"),
             "",
             "  Did anything reach us WHILE THE PANEL",
             "  had the focus?                         %s"
             % ("YES, %d -- see the trace" % len(_button_evidence())
                if _button_evidence() else
                "no (six observers: four command hooks,"),
             "                                         %s"
             % ("" if _button_evidence()
                else " a selection, a buffer)"),
             "",
             "  What that means:",
             "    binding fired, search reached -> it works; the fault is",
             "                                     further in.",
             "    binding fired, no search      -> the tab behind the panel",
             "                                     was not recognised.",
             "    binding NEVER fired           -> Sublime is not choosing",
             "                                     it: a keymap or",
             "                                     precedence problem, not",
             "                                     a logic one.",
             "    a button, and no landing      -> Sublime's find found no",
             "                                    decoys to land on.",
             "",
             "  Trace, oldest first (the last %d):" % min(60, len(TRACE))]
    lines.extend("    %s" % t for t in TRACE[-60:] or ["(nothing recorded)"])
    lines.append("")
    if not asked:
        lines.append("  Because the binding never fired, the next step is")
        lines.append("  Sublime's own logging, which sees what this cannot --")
        lines.append("  every other package's bindings, and your own keymap,")
        lines.append("  which loads last and beats them all:")
        lines.append("")
        lines.append("    1. in the console: sublime.log_input(True);")
        lines.append("       sublime.log_commands(True)")
        lines.append("    2. press enter in the find panel over a PDF")
        lines.append("    3. paste the console")
        lines.append("")
        lines.append("  A key that prints with no command after it means no")
        lines.append("  binding matched at all. A command that is not")
        lines.append("  pdf_pane_find_step names whatever won.")
        lines.append("")
    lines.append(options_report(window))
    return "\n".join(lines)


def options_report(window):
    """Which search modes are on, and where they came from."""
    flags = options(window)
    lines = ["PdfPane: search modes",
             "  regular expressions   %s" % ("ON" if flags.regex else "off"),
             "  case sensitivity      %s" % ("ON" if flags.case else "off"),
             "  whole word            %s"
             % ("ON" if flags.whole_word else "off"),
             "",
             "  In Sublime's find panel these are read from where its own",
             "  find lands on the page line holding the search: every",
             "  landing reads them, and opening the panel runs one find to",
             "  read them. In the prompt they are %s, %s and %s,"
             % (keys.name(keys.REGEX), keys.name(keys.CASE),
                keys.name(keys.WORD)),
             "  and the caption says which are on.",
             "",
             "  There used to be a fallback that read these out of the",
             "  window's and the widget's settings. It was removed: it",
             "  never answered, and then it answered WRONG -- something on",
             "  the window said regex, so the prompt opened claiming regex",
             "  before a key was pressed, and %s could not clear it."
             % keys.name(keys.REGEX)]
    return "\n".join(lines)


def open_native(window):
    # No pre-fill: the panel restores the last query and selects it, which
    # is what every other search in the editor does.
    #
    # Wrap ON (his decision 2026-12-16, "Turn wrap on"). Every opening of
    # the find panel PdfPane performs comes through here -- ctrl+f, ctrl+i,
    # ctrl+h, the swap, F3 with nothing searched and every _reshow -- so
    # this one argument covers them all. `wrap` SETS the button, it does
    # not toggle it (le-rig10 W2), and Wrap is the window's: it reaches the
    # window's other tabs, windows made from it, and the saved session
    # (W3). With Wrap off, a toggle pressed after the search went back to
    # an earlier page made no landing, so PdfPane never heard it (le-rig8
    # S0-D); PdfPane's own walk wraps whatever the button shows. Measured
    # as this exact call (le-rig11 W0-a, 4213 + 4215): with the panel
    # closed it changes nothing but Wrap; with the panel up and Wrap off,
    # Sublime searches once more inside the show_panel, and the search
    # restarts from the page being read (X-WRAP-FLIP, docs/PLAN.md).
    window.run_command("show_panel",
                       {"panel": "find", "reverse": False, "wrap": True})


def open_find(view, viewer):
    """What "the find panel" means for this tab: Sublime's, with Wrap on,
    or the prompt for a tab on the fallback. ctrl+f, ctrl+i, the replace
    panel and F3 with nothing searched all come here, so they cannot
    disagree."""
    window = view.window()
    if window is None:
        return
    reason = fallback_reason(view)
    if reason is None:
        open_native(window)
        return
    _tell(view, reason)
    bar_for(window, create=True).open(view, viewer)


# ------------------------------------------------------------ the fallback
#
# The safety net for when the model of Sublime's find stops holding
# (docs/PLAN.md, item 1, step 6). Such a tab uses the prompt: the native
# wiring leaves it alone (_target), its hidden line is taken away, and
# every way of asking for find there opens the prompt (open_find). Three
# reasons, in the order they are asked:
#
#   - a build below 4149, whose FindFlags the decoder reads options with;
#   - a vim mode, whose n, N and / search the buffer themselves;
#   - one of the two signals that the model is wrong (fall_back): a view
#     restore that loses its retry too, and a typed landing away from where
#     rule 1's origin predicts it. Never a stray: that is a click, not
#     Sublime.
#
# A signal's fallback lasts until the tab is reopened (forget_view), or
# until "PdfPane: Try the native find panel again" (try_native_again).

NATIVE_BUILD = 4149

# The vim modes, by package name. Vintage ships with Sublime and is in the
# default ignored_packages; NeoVintageous is installed by the reader.
VIM_PACKAGES = ("Vintage", "NeoVintageous")

_FALLBACK = {}          # view id -> why a signal sent the tab to the prompt
_EVIDENCE = {}          # view id -> that signal's evidence, for Status
_TOLD = set()           # view ids already told why they use the prompt

# (ignored_packages, the vim package on) as last worked out: find_resources
# lists every plugin file of every package, which is too much to ask on
# every keystroke, and ignored_packages is what turning a package on or off
# changes.
_vim = None


def _build():
    try:
        return int(sublime.version())
    except (TypeError, ValueError):
        return None


def _os_name():
    """This system's name, as renderer's native_place writes it."""
    return R.native_place()


def vim_package():
    """The vim mode that is on, or None: a package from VIM_PACKAGES that
    is installed -- it has plugin files -- and not in ignored_packages."""
    global _vim
    ignored = tuple(sublime.load_settings("Preferences.sublime-settings")
                    .get("ignored_packages") or ())
    if _vim is None or _vim[0] != ignored:
        files = sublime.find_resources("*.py")
        on = next((name for name in VIM_PACKAGES if name not in ignored
                   and any(path.startswith("Packages/%s/" % name)
                           for path in files)), None)
        _vim = (ignored, on)
    return _vim[1]


def standing_reason():
    """Why every PDF tab uses the prompt, whatever happens in it -- the
    build or a vim mode -- or None. Status reports it too."""
    build = _build()
    if build is not None and build < NATIVE_BUILD:
        return ("Sublime's find panel needs build %d or later, and this is "
                "build %d" % (NATIVE_BUILD, build))
    vim = vim_package()
    if vim is not None:
        return "%s is on, whose n, N and / search the buffer themselves" % vim
    return None


def fallback_reason(view):
    """Why this tab uses the prompt instead of Sublime's find panel, or
    None when it uses the panel."""
    if view is None:
        return None
    return standing_reason() or _FALLBACK.get(view.id())


def _tell(view, reason):
    """Once per tab: why it uses the prompt, on the status bar."""
    if view.id() in _TOLD:
        return
    _TOLD.add(view.id())
    sublime.status_message("PdfPane: %s; this tab uses PdfPane's find "
                           "prompt" % reason)


def fall_back(view, evidence):
    """A signal: the model of Sublime's find stopped holding in this tab.

    From now on the tab uses the prompt. Its hidden line goes, the status
    bar says so, naming the build and the OS, and the console gets the
    evidence and the trace that led to it. Sublime's panel, if it is open
    over the tab, closes a tick later (_hide_after_fallback).
    """
    if view is None or view.id() in _FALLBACK:
        return
    reason = ("Sublime's find panel behaved in a way build %s on %s was not "
              "measured for" % (sublime.version(), _os_name()))
    _FALLBACK[view.id()] = reason
    _EVIDENCE[view.id()] = evidence
    _TOLD.add(view.id())
    trace("fallback to the prompt: %s" % evidence)
    print("PdfPane: %s; this tab uses PdfPane's find prompt. The evidence: "
          "%s. What led to it, oldest first:" % (reason, evidence))
    for line in TRACE[-20:]:
        print("    %s" % line)
    _drop_if_fallen(view, V.viewer_of(view))
    sublime.status_message("PdfPane: %s; this tab uses PdfPane's find prompt"
                           % reason)
    window = view.window()
    if window is not None:
        sublime.set_timeout(lambda: _hide_after_fallback(window, view), 0)


def _hide_after_fallback(window, view):
    """A tick after a signal: Sublime's panel over that tab closes, with no
    cancel, so the highlights stay (his decision (a), 2026-09-13). A tick
    later because a signal can fire inside a selection event, and asked
    again then: the reader may have moved to another tab, or brought the
    panel back with "Try the native find panel again", meanwhile."""
    if view.id() in _FALLBACK and window.active_panel() == "find" \
            and _same_view(target_of(window), view):
        window.run_command("hide_panel")


def _drop_if_fallen(view, viewer):
    """A tab with a reason to use the prompt keeps no decoys, whichever way
    it got the reason: a signal, or a vim mode switched on while they were
    laid. True when it has one."""
    if not fallback_reason(view):
        return False
    # Its decoys go with the line, when the line is laid for it (2.6b).
    if viewer is not None and viewer.owns_suffix(view):
        viewer.clear_suffix()
    return True


def fell_back(view):
    """Did a signal send this tab to the prompt?"""
    return view is not None and view.id() in _FALLBACK


def fallback_evidence(view):
    """The evidence of the signal that sent this tab to the prompt, or
    None: what Status shows beside the tab."""
    return _EVIDENCE.get(view.id()) if view is not None else None


def try_native_again(view):
    """"PdfPane: Try the native find panel again". A message for the bar.

    With Sublime's panel still open over the tab, it is shown again for it
    (_reshow): the decoys laid and the options read, so its buttons work at
    once rather than after the next keystroke or ctrl+f."""
    _FALLBACK.pop(view.id(), None)
    _EVIDENCE.pop(view.id(), None)
    _TOLD.discard(view.id())
    reason = fallback_reason(view)
    if reason is not None:
        return "PdfPane: %s; this tab keeps PdfPane's find prompt" % reason
    window = view.window()
    if window is not None and window.active_panel() == "find" \
            and _same_view(target_of(window), view):
        _reshow(window, view, keep_focus=_FOCUS.get(window.id()) == "tab")
    return "PdfPane: this tab uses Sublime's find panel again"


# ------------------------------------------------------------------ native
#
# Sublime's own panel, heard through its landings (the module's docstring).
# What arrives, and where it goes:
#
#   a key -- enter, shift+enter, F3 in the panel or the tab      act()
#   a button or toggle, the Find menu, Find All's key            landed()
#   a keystroke into the field                                   typed()
#   show_panel, hide_panel, find_next/prev/all going past        command_passing()
#   a caret move going past -- move, move_to                     command_passing()
#
# landed() and typed() decide in the event's own frame -- no vertical
# scroll, no search -- and hand over to act(), which runs at +0 ms whoever
# called it.

VERBS = ("next", "prev", "all", "research", "first")
_STEP = {"next": 1, "prev": -1}

# The hidden output panel Sublime's regex engine is asked in (_engine).
REGEX_PANEL = "pdfpane_regex"

# decoys.FindCall's fields, and the sublime.FindFlags each one is. By name,
# never by value (step 3).
_FIND_FLAGS = (("literal", "LITERAL"), ("ignorecase", "IGNORECASE"),
               ("whole_word", "WHOLEWORD"), ("reverse", "REVERSE"),
               ("wrap", "WRAP"))


class _Revealed:
    """What a caret move going past leaves behind for its landing.

    FOUR facts that have to agree, so they travel as one value rather
    than as four holds that could expire apart:

      `command` -- the name, as the trace and the probes read it.
      `view_id` -- the tab whose caret moved. The reading below is that
                   tab's viewport and nobody else's, so a landing in a
                   SECOND PDF tab of the same window must not spend it
                   (it falls back instead).
      `position` -- what the place's reader_position() answered AT HOOK ENTRY,
                   before Sublime scrolled to show the caret. This is the
                   whole point of the pre-hook: measured on 4213 (rig run
                   `20260923-095654`), the viewport at `on_text_command`
                   for a `move` is the reader's to the pixel, and 0.9 ms
                   later, inside the selection event, it is the top of the
                   document. reader_position() and not the raw viewport,
                   so a pending restore's target still wins -- the rule
                   everywhere else in this package.
      `destinations` -- the place's destinations when that reading was taken.
                   A FROZEN NUMBER CANNOT REFRESH ITSELF, which is the one
                   thing remembered_position() had over it: if this package
                   sets a destination of its own between the hook and the
                   landing -- a scroll key, goto, a reveal -- the reading
                   is of a view nobody is looking at any more, and the
                   landing must go back to remembered_position(), which
                   follows _scroll_to. Compared as a COUNT and never as a
                   position: poll() rewrites last_position from the async
                   thread eight times a second, so "the position moved"
                   fires on the reader sitting still and would disarm the
                   fix on every landing (review, 2026-09-23).
    """

    def __init__(self, command, view_id, position, destinations):
        self.command = command
        self.view_id = view_id
        self.position = position
        self.destinations = destinations

    def stands(self, view, viewer):
        """Is this reading still the reader's, for a landing in `view`?

        No, if it was taken in another tab, or if `viewer` has been sent
        somewhere since. Either way the caller falls back to today's
        answer rather than inventing one.
        """
        return self.view_id == view.id() \
            and self.destinations == viewer.place(view).destinations

    def __repr__(self):
        return "<revealed %s in view %r at %r after %d destinations>" \
            % (self.command, self.view_id, self.position, self.destinations)


class _Window:
    """The find panel's state in one window."""

    def __init__(self):
        self.options = pdftext.PLAIN
        # find_next, find_prev or find_all, seen going past: the next
        # landing takes its verb from the name wherever it fell (rule 7).
        self.expect = None
        # A caret move seen going past -- `move`, `move_to`. Sublime shows
        # the caret BEFORE it tells a listener, so the next landing carries
        # a viewport that is not the reader's (_REVEALING_COMMANDS). A
        # _Revealed: the name, the tab, and where the reader was when the
        # hook ran, which is what the landing restores to.
        self.revealed = None
        # Our own find_next (_calibrate): (generation, the landings it can
        # make). Its landing reads the options and nothing is acted on,
        # whenever it arrives; the reader's next event ends it.
        self.calibration = None
        self.calibrations = 0
        # Our own find_next is being dispatched: its name going past is no
        # key's.
        self.ours = False
        # show_panel for find passed the pre-hook since the panel was last
        # closed or replaced. Find > Find... from the menu is taken to reach
        # no hook (unmeasured on 4213, where the Find menu's measured rows
        # do reach one: PLAN, "What the Find menu reaches on 4213").
        self.hooked = False
        # _reshow's own show_panel is running: _reshow did its opening, so
        # the pre-hook, if it sees it at all, has nothing left to do.
        self.ours_show = False
        # The save's relay laid the decoys again, or R2 read a landing
        # again (landed), while this window was not in front or its find
        # field did not hold the keyboard. The next activation of the field
        # shows the panel again (note_active), or the next opening re-takes
        # the start. Cleared by _opening.
        self.reshow_owed = False
        # Set by _opening for the calibration it schedules: True only for
        # R's or R2's re-show (the save's relay, _Tab.rewritten; an
        # anomaly read again, landed), whose calibration may read a toggle
        # the save kept from being read; read and cleared by that
        # calibration's landing (landed, _search_is_stale), or by the next
        # anomaly's (landed: R2 then shows nothing again).
        self.research_if_stale = False
        # A keystroke, and the coalesced search it is waiting for. The
        # typed flag goes with that search, not with a landing: the first
        # keystroke into an empty field never landed (step 0, item 6).
        self.typed_gen = 0
        self.typing = False
        # What act() has been asked to do, in the order it was asked.
        self.queue = []
        self.drain_armed = False
        # The last toggle command seen going past, for the cross-check.
        self.toggled = None
        self._holds = {}

    def hold(self, name, value):
        """`name` is `value` until the next tick, then None.

        For a key's name -- find_next, find_prev, find_all -- seen going
        past, and for a caret move's (`revealed`). Its landing is an event
        of that command, and if none comes (no decoys, nothing found) the
        name must not be pinned on the next landing, which may be a click.
        The calibration is not held this way: by position its landing reads
        as Find, and would step (see _calibrate).

        ONE TICK IS THE WHOLE GUARANTEE, and the two holds do not degrade
        alike when it runs out:

          `expect` degrades. A landing delivered later is decoded by where
          it fell, which reads all three verbs from the park, and Find Prev
          from a closed panel's caret, as the same verbs. The name is a
          shortcut, not the only route.

          `revealed` does NOT. It is the only thing that says Sublime
          scrolled before telling us, and a landing that arrives after it
          has expired restores to the post-scroll view -- which is the
          2026-09-23 jump, whole. There is no second route for it: the
          shape test only covers a landing that looks like a find. It
          carries the pre-hook's reading of where the reader is as well
          (_Revealed), and that too exists only inside the tick: nothing
          re-reads it afterwards, because by then Sublime has scrolled.

        So same-frame delivery is load-bearing for `revealed`, and it is
        MEASURED, not assumed: with the frame counter on (../PdfPane-Rig,
        run `20260923-093440`), shift+right's command, its selection event
        and the landing all carry the SAME frame number, 2.39 ms with no
        return to the message pump; PdfPane's own 0 ms timer is the next
        frame. That rules the late landing out on 4213 -- it does not make
        it impossible, which is why it is written down here rather than
        assumed away.
        """
        setattr(self, name, value)
        self._holds[name] = self._holds.get(name, 0) + 1
        mine = self._holds[name]

        def expire():
            if self._holds.get(name) == mine:
                setattr(self, name, None)
        sublime.set_timeout(expire, 0)


_WINDOWS = {}           # window id -> _Window


def _state(window):
    state = _WINDOWS.get(window.id())
    if state is None:
        state = _WINDOWS[window.id()] = _Window()
    return state


class _Tab:
    """What the wiring keeps per view of a PDF -- the tab, or a clone -- and
    that view's place's suffix_watcher (W1).

    The decoys are the buffer's (Viewer.decoys, laid for one view). Kept
    here, moved through every splice of ours: rule 1's origin, the point
    Sublime takes at show_panel and starts its as-you-type and toggle
    re-searches from until the first keystroke after it -- except where
    our own insertion lands on that point (an opening away from the host,
    whose caret is where _hear then inserts), which pushes Sublime's past
    the new text and not ours (INFERRED, le-rig8 S0-D6; decoys.moved); and
    Sublime's last landing, which round 9's searches going on start from.
    After a keystroke's re-lay on the host's own line, every as-you-type
    search and every toggle re-search starts at the suffix's first
    character (INFERRED, rule S; measured as landings, le-rig8 S0-A),
    until a host move carries it, or a save makes Sublime take it from
    elsewhere, which the relay's re-show (or the field's next activation)
    shows the panel again for; a toggle that lands in the current set
    after it all the same is read again by R2 (landed; PLAN, F-OPT, the
    save).
    """

    def __init__(self, view):
        self.view = view
        self.origin = None          # absolute
        self.last_landing = None    # absolute (a, b)
        # No typed landing since show_panel set rule 1's origin: the next
        # one is the one rule 1 predicts (step 0, item 9), so only it can
        # be the fallback's typed signal (step 6). Where the later
        # keystrokes land was measured (rule A: le-rig6, 380 of 380); their
        # start is INFERRED to be the old park, sent to the suffix's first
        # character by the re-lay's erase (insert-then-erase, F-OPT).
        self.rule1 = False
        # Changes of the find field since rule 1 was armed. Only the first
        # never lands (step 0, item 6), so a landing a search from the park
        # reproduces after exactly one is a button clicked meanwhile; after
        # more, it is the keystroke's own, searching from the park instead
        # of rule 1's origin -- the signal (review of step 6, B1).
        self.changes = 0

    def spliced(self, a, b, length):
        """a..b was replaced by `length` characters (Viewer._splice)."""
        self.origin = decoys.moved(self.origin, a, b, length)
        if self.last_landing is not None:
            self.last_landing = tuple(decoys.moved(point, a, b, length)
                                      for point in self.last_landing)

    def active(self):
        """Is this still the wiring's tab for its view? Not after a reload
        of this module, which empties _TABS in place. A clone whose buffer
        another view's search holds is told apart by the viewer, through
        the host line's owner (Viewer.landing_waits)."""
        return _TABS.get(self.view.id()) is self

    def moved(self):
        """reveal_hit took the suffix to another page: park it there."""
        window = self.view.window()
        viewer = V.viewer_of(self.view)
        if window is not None and viewer is not None:
            _rest(window, viewer, self)

    def restore_failed(self, target, seen):
        """The view restore's retry did not hold either (ViewportRestore):
        never seen in step 0, whose retry always held, so one of the two
        signals that the model of Sublime's find is wrong (step 6). Not
        after a reload of this module: an old wiring's restore is not
        evidence about this one."""
        evidence = ("a view restore lost its retry too: wanted %r, the view "
                    "is at %r" % (target, seen))
        trace(evidence)
        if self.active():
            fall_back(self.view, evidence)

    def rewritten(self):
        """The hidden line was taken away and the relay asks for it again:
        a save's keyed pre cleared it and the save is over (viewer.
        relay_host), a repair rewrote the buffer, a clone rewrote it. With
        the panel open over this tab and a query in the field, laid again
        now; with it closed, the next act lays it (_ensure_suffix).

        AND SHOWN AGAIN (PLAN, F-OPT, the save). After a save a toggle
        pressed with the panel up landed in the current set and was not
        read (le-rig8 s0a; le-rig11 S0-RESHOW (t), from the tab too):
        Sublime's find start was no longer where any edit of ours puts it
        (INFERRED from the landings; the selection's begin after the
        relay's park, or a copy taken at the save, H-T or H-S). A
        show_panel with the panel up re-takes it: Sublime's own ctrl+f
        seconds after the save did (le-rig11 S0-RESHOW, Wrap ON and OFF).
        This one, in the relay's tick, did not: a toggle seconds later
        still landed in the current set (le-rig17 R-SAVE, 4/4 on 4213 and
        4215), and a second re-show re-took the start at ~+2.1 s after the
        save but at none up to ~+0.64 s (le-rig18; INFERRED: the save
        leaves something in Sublime's find start for a while). Its
        calibration still reads a toggle pressed during the save, which
        made no landing on the empty line (le-rig8 S0-SAVE(a); le-rig17),
        and only this re-show's calibration, or R2's, searches again when
        the live search was made with other options (research_if_stale,
        landed). The later toggle's landing in the current set is read
        again by R2 (landed): this same re-show, at that landing.

        Only in the window in front with its find field holding the
        keyboard (_field_has_keyboard). Anywhere else the re-show is owed
        to the field's next activation (note_active), because a
        show_panel in a window behind raises it and takes the keyboard
        (le-rig11 S0-BGSHOW); a toggle re-searches only from the field
        (X-TOGGLE-FROM-VIEW), so nothing is lost by waiting; and a re-show
        that takes the keyboard from a dirty tab makes save_on_focus_lost
        save, and after a save refused inside on_pre_save, which relays
        and leaves the tab dirty, could do so again (F-4)."""
        window = self.view.window()
        if not self.active() or window is None \
                or window.active_panel() != "find":
            return
        view, viewer = _target(window)
        text = field_text(window)
        if viewer is not None and _same_view(view, self.view) and text:
            _ensure_suffix(window, view, viewer, text)
            laid = viewer.decoys
            if not viewer.owns_suffix(view) or laid is None \
                    or laid.query != text:
                return              # nothing laid: the save still open, rule 8
            if _field_has_keyboard(window):
                _reshow(window, view, keep_field=True, research_if_stale=True)
                return
            _state(window).reshow_owed = True
            trace("the relay's re-show waits: %s"
                  % _why_the_field_waits(window))


_TABS = {}              # view id -> _Tab


def _tab(view, viewer):
    tab = _TABS.get(view.id())
    if tab is None:
        tab = _TABS[view.id()] = _Tab(view)
    # Every time, not once: a reload of the package or the document can
    # hand the tab a new Viewer. Bound to the view's own place (W1): a
    # splice reaches every place's wiring, a restore its own view's.
    place = viewer.place(view)
    place.suffix_watcher = tab
    place.restore.failed = tab.restore_failed
    return tab


def _target(window):
    """(view, viewer) of the find panel's target, or (None, None) -- also
    for a tab on the prompt, which the native wiring leaves alone."""
    view = target_of(window)
    viewer = V.viewer_of(view) if view is not None else None
    if viewer is None or not viewer.layout or _drop_if_fallen(view, viewer):
        return None, None
    return view, viewer


# -- act: where every find action ends ----------------------------------------

def act(window, verb, query=None):
    """Do what the reader pressed: `verb` is next, prev, all or research.

    Called by every find action and by nothing else: the panel's enter,
    shift+enter and F3 (pdf_pane_find_step), F3 and shift+F3 in the tab
    (pdf_pane_find_next), the find input's right-click menu, the landing
    handler and typing's coalesced search. So a key and a button cannot walk
    differently. The search runs at +0 ms, in the order asked, whoever
    asked: two clicks are two steps.

    `query` is pdf_pane_find's own, for a caller that names one; everyone
    else searches the find field's. A search started with one is not the
    field's, so the next enter or F3 is a new question -- the field's query
    searched -- rather than a step of it. Nothing in the package passes one.

    False when no PdfPane tab is behind this window's find, or one on the
    prompt, so a key can hand the press back to Sublime.
    """
    if window is None:
        return False
    state = _state(window)
    if verb not in VERBS or viewer_of(window) is None \
            or fallback_reason(target_of(window)):
        return False
    state.calibration = None            # an event of the reader's
    state.queue.append((verb, query))
    if not state.drain_armed:
        state.drain_armed = True
        sublime.set_timeout(lambda: _drain(window), 0)
    return True


def _drain(window):
    state = _state(window)
    state.drain_armed = False
    queued, state.queue = state.queue, []
    for verb, query in queued:
        # One press that raises must not take the ones queued after it
        # with it (review of 2026-09-13).
        try:
            _perform(window, verb, query)
        except Exception as e:
            trace("act %s raised %s: %s" % (verb, type(e).__name__, e))
            traceback.print_exc()


def _perform(window, verb, query):
    """One queued press of act(), at +0 ms: its search, and what it says."""
    view, viewer = _target(window)
    state = _state(window)
    trace("act %s: viewer=%s" % (verb, viewer is not None))
    if viewer is None:
        held = viewer_of(window)
        if held is not None and held.layout is None:
            # A target still loading -- the fresh open's, since
            # X-FIND-NOTARGET's rule, whose field takes enter, F3 and its
            # menu: the tab's own line ("loading x.pdf..."), as F3 in the
            # tab and Find All from the palette say it, never silence
            # (attack-lines L3).
            V.say_not_ready(target_of(window))
        elif verb == "all" and held is not None:
            # A tab whose document is not loaded -- locked, loading: Find
            # All says what a search there says (L7).
            matches.post(window, "PdfPane: nothing loaded", matches.NOTE)
        return
    if query is None:
        query = field_query(window)
    if not query and (verb in _STEP or verb == "first"):
        # Nothing to find: F3 opens find, as it does in any text file with
        # nothing searched. Only then -- after escape it re-finds the
        # field's query instead (his choice, 2026-09-12). Find All Under
        # does what F3 does (his decision (b), 2026-09-13).
        open_native(window)
        return
    _ensure_suffix(window, view, viewer, field_text(window))
    flags = state.options
    live = viewer.search
    messages = []
    if verb == "first":
        # Find All Under: the query searched again from the FIRST page and
        # walked to its first match (his decision (b), 2026-09-13).
        state.typed_gen += 1
        state.typing = False
        messages.append(viewer.start_search(query, flags, 0,
                                            viewer.place(view)))
        messages.append(viewer.step_search(1, viewer.place(view)))
    elif verb == "research" or live is None or live.query != query \
            or live.flags != flags:
        # A new question: a keystroke's coalesced search, a toggle, the
        # search escape dropped (F3 re-finds), or enter straight after
        # typing, before the coalescing timer -- which is moot now.
        state.typed_gen += 1
        state.typing = False
        place = viewer.place(view)
        messages.append(viewer.start_search(
            query, flags, place.remembered_page(), place))
        if verb in _STEP:
            # Walk to the first match rather than stopping at "searching":
            # the reader pressed enter, and enter means go there.
            messages.append(viewer.step_search(_STEP[verb],
                                               viewer.place(view)))
    elif verb in _STEP:
        messages.append(viewer.step_search(_STEP[verb], viewer.place(view)))
    listed = None
    if verb == "all":
        # The list of every match, only when the live search is the find
        # field's (U14): a regex that does not compile leaves the old
        # session in place, and its line is the one said; an empty field
        # lists nothing.
        session = viewer.search
        if not query:
            messages.append(FIND_ALL_FIRST)
        elif session is not None and session.query == query \
                and session.flags == flags:
            listed = matches.open(window, view, viewer)
            messages.append(listed)
    message = next((m for m in reversed(messages) if m), "")
    if verb == "all":
        _said_find_all(window, message, listed)
    # Any other verb says nothing here: the search's line is on the tab's
    # key, and only there (stale find line, item 12) -- a transient copy
    # doubled it on the bar, outlived escape, and could contradict it
    # ("searching page 15..." beside the hit).


#: Find All with nothing to list and nothing else said (2.1, v3.12 finding
#: 2): an empty field, or a whitespace-only one, whose start_search clears
#: the search and says nothing.
FIND_ALL_FIRST = "PdfPane: search first, then Find All lists them"


def _said_find_all(window, message, listed):
    """Every Find All that reaches _perform posts a PdfPane line (2.1, C72),
    or Sublime's own `Found N matches`, counting the decoys, stays: through
    _perform's own window (finding 14), recorded by kind (finding 13) --
    the list's line, kind `find-all`, cleared when that list is closed or
    hidden within 5 s; else the search's own line, or the empty-field
    line."""
    if message and message is listed \
            and matches.listed_by(window) is not None:
        matches.post(window, message, matches.FIND_ALL,
                     matches.listed_by(window))
    else:
        matches.post(window, message or FIND_ALL_FIRST, matches.NOTE)


# -- the decoys ----------------------------------------------------------------

def _ensure_suffix(window, view, viewer, text):
    """The suffix lives as long as the find field has a query (step 5).

    Laid again when it is missing -- a tab that stopped being the target
    lost it (Q5), and F3 back there lays it -- when it was laid for other
    text, or when another view laid it: a clone in another window, whose
    search took the buffer's one hidden line (review of the clone fix). On
    this tab's own host line if it has one, else on the reader's page.
    `text` is the field's, whoever named the query: the decoys are there
    for Sublime's own find, which searches the field.

    Not while the tab's save is open or its read-back in flight (X): the
    save's pre cleared the host line so that Sublime writes page lines
    alone, and its end lays them again (C1, round 3; viewer.relay_host).
    """
    if V.reading_back(view):
        return
    _tab(view, viewer)
    # Laid again for this view when it is not the one the line was laid
    # for, or the query differs: the same rule as "another view laid it"
    # (2.6b).
    laid = viewer.decoys
    if viewer.owns_suffix(view) and laid is not None and laid.query == text:
        return
    page = viewer.host_page if viewer.owns_suffix(view) else None
    _lay(window, view, viewer, text,
         viewer.place(view).remembered_page() if page is None else page)


def _lay(window, view, viewer, query, page):
    """The decoys for `query` on page `page`'s line, folded and parked.

    The region laid, or None: an empty or multi-line query gets no decoys
    (rule 8), a splice that did not take leaves nothing laid, and nothing
    is laid while the tab's save is open or its read-back in flight (C1).
    """
    if V.reading_back(view):
        return None
    tab = _tab(view, viewer)
    # The calibration's regions describe the decoys it was sent over.
    _state(window).calibration = None
    layout = decoys.layout(query, _engine(window))
    viewer.decoys = None
    if not layout.text:
        viewer.clear_suffix()
        return None
    # Laid for this view (2.6b): its landings are read, another view's not.
    region = viewer.set_suffix(page, layout.text, view.id())
    if region is not None:
        viewer.decoys = layout
        _rest(window, viewer, tab)
    return region


def _rest(window, viewer, tab, panel_open=None):
    """Refold, then the selection where the next find must start.

    With the panel up, reversed over the current set: Find then lands in
    the next set and Find Prev in the sentinel. With it down, a caret at
    the current set's end, where a Find Next from the Find menu still lands
    in the next set. "Panel visible" decides, never widget focus: Find All
    can leave the panel open with the focus on the view (rule 7).
    """
    # A new park of ours: a calibration mark from the old one would take a
    # real press that lands where the old find could have (review of
    # 2026-09-13). _lay, reveal_hit's move and every stray come through.
    _state(window).calibration = None
    park = _park(viewer)
    if park is None:
        return
    viewer.refold_suffix()
    if panel_open is None:
        panel_open = window.active_panel() == "find"
    viewer.place(tab.view).select([park if panel_open
                                   else sublime.Region(park.a)])


def _park(viewer):
    """The park: reversed over the laid current set, from its end to its
    start; None with nothing laid."""
    region = viewer.suffix_region()
    laid = viewer.decoys
    if region is None or laid is None:
        return None
    return sublime.Region(region.begin() + laid.current.end,
                          region.begin() + laid.current.start)


def _parked(window):
    """Is the target tab's selection the park, exactly?"""
    view, viewer = _target(window)
    park = _park(viewer) if viewer is not None else None
    if park is None:
        return False
    selection = _tab(view, viewer).view.sel()     # the view _rest parks in
    return [(r.a, r.b) for r in selection] == [(park.a, park.b)]


def _engine(window):
    """decoys' accept(pattern, text): Sublime's own regex engine has the
    last word on a witness, since Python's is not Sublime's.

    Sublime has no regex API but View.find on a buffer, so the text goes
    into a hidden output panel of the window and the pattern is found in
    it, in regex mode, under either case option; a match must cover the
    whole text. A call that raises is a rejection -- decoys.witness catches
    it and keeps no witness.
    """
    def accept(pattern, text):
        panel = V.hidden_panel(window, REGEX_PANEL)
        panel.run_command("pdf_pane_replace", {"text": text})
        for flags in (sublime.FindFlags.NONE, sublime.FindFlags.IGNORECASE):
            found = panel.find(pattern, 0, flags)
            if found is None or found.begin() != 0 \
                    or found.end() != len(text):
                return False
        return True
    return accept


def _finder(view):
    """View.find, as decoys' `find(pattern, start, call)` (decoys.FindCall).

    (begin, end), or None for no match -- and None for anything the call
    raises: a pattern the engine rejects cannot have landed anywhere, and a
    build without FindFlags reproduces nothing, so its landings decode as
    strays rather than as a traceback in the selection handler.
    """
    def find(pattern, start, call):
        try:
            flags = sublime.FindFlags.NONE
            for field, name in _FIND_FLAGS:
                if getattr(call, field):
                    flags |= getattr(sublime.FindFlags, name)
            found = view.find(pattern, start, flags)
        except Exception:
            return None
        if found is None or found.begin() < 0:
            return None
        return (found.begin(), found.end())
    return find


# -- the landing handler -------------------------------------------------------

def landed(view):
    """on_selection_modified of a PDF tab: did Sublime's find land here?

    In the landing's own frame, with no vertical scroll and no search
    (rule 3): decoys.decide, rule 10, the options stored, the suffix
    refolded, x to 0, the park laid again, and the view put back by step
    0's rules. Then act(verb), at +0 ms and in order -- but a landing in
    the current set that no rule predicts (`anomaly`) is acted on a tick
    later, after R2's gate (below): re-shown there when the field holds the
    keyboard, owed or not shown otherwise; inside our own show_panel or
    with a marked calibration pending it is acted at once. A landing of
    our own find_next (the calibration) and one right after a keystroke
    read the options and nothing else.
    """
    viewer = V.viewer_of(view)
    if viewer is None or viewer.is_busy:
        return                          # our own edit or park
    place = viewer.place(view)
    region = viewer.suffix_region()
    tab = _TABS.get(view.id())
    window = view.window()
    if region is None or window is None:
        return
    if _drop_if_fallen(view, viewer):
        return                          # a tab on the prompt hears nothing
    if not viewer.owns_suffix(view):
        # A hidden line laid for another view: the tab or a clone, in this
        # window or in another, whose selection moved with that view's edits
        # of their shared buffer. Its decoys are not this view's to read,
        # whatever its query (review of 2026-09-13, point 7, of the clone
        # fix, and design 2.6b's landing gate).
        return
    if tab is None or viewer.decoys is None:
        # A hidden line nobody here laid: this module was reloaded -- a
        # Package Control upgrade does that -- and forgot it. Taken away;
        # the next act or keystroke lays it again. Left, it kept the poll
        # waiting for a handler for good (review of 2026-09-13).
        trace("an orphaned hidden line, taken away")
        viewer.clear_suffix()
        return
    selection = [(r.a, r.b) for r in view.sel()]
    if selection == place.selected_by_us:
        # Where we put it: our own park or collapse, its event arriving
        # after our call returned, where the busy flag no longer covers it
        # (review of 2026-09-13). Sublime's find always selects a match,
        # never the whole current set, nor a caret.
        return
    state = _state(window)
    calibrating = _is_calibration(state, selection)
    # A keystroke's search selects one match: several regions are Find All,
    # clicked within the typing window (review of step 6, B2).
    typed = state.typing and not calibrating and len(selection) == 1
    if typed and tab.rule1 and tab.changes <= 1 \
            and _from_the_park(view, viewer, region, selection):
        # Find or Find Prev clicked within the typing window, after the one
        # keystroke that never lands (step 0, item 6): a search from rule
        # 1's origin, in front of the suffix, never lands where one from the
        # park does, so this is the button, acted on as one (review of step
        # 6, R3). After a second keystroke it is that keystroke's own
        # landing, searched from the park: the signal (B1).
        typed = False
    # The typed starts are rule 1's origin and the last landing. A later
    # keystroke's search starts at the suffix's first character (INFERRED,
    # rule S; measured as landings, le-rig8 S0-A), since the suffix on its
    # own line is laid by insert-then-erase (F-OPT); while it was replaced
    # in place, any change that left two characters or more landed in the
    # current set (the dev rig, 2026-11-13). decide() still reads a
    # keystroke's landing there as its own (`typed_park`), which is no
    # longer expected.
    # The selection the find started from was ours; a caret at the current
    # set's end is what a closed panel leaves, and only from there does
    # Find Previous land on the current set's last copy without meaning
    # In Selection (review of 2026-09-13).
    current_end = region.begin() + viewer.decoys.current.end
    command = None if calibrating else state.expect
    decoded = decoys.decide(
        _finder(view), viewer.decoys, region.begin(), selection, state.options,
        command=command, typed=typed,
        origin=tab.origin, last_landing=tab.last_landing,
        caret=place.selected_by_us == [(current_end, current_end)])
    trace("landing %s: %s -- %s (anomaly=%s predicted=%s continued=%s)%s"
          % (selection[:2], decoded.verb or "stray", decoded.reason,
             decoded.anomaly, decoded.predicted, decoded.continued,
             " [calibration %d]" % state.calibration[0] if calibrating
             else ""))
    if decoded.stray:
        # Rule 10: Sublime's find did not put it there -- a click, an arrow
        # key. Refold and park again, and act on nothing; the key's name
        # stays for the landing it waits for, and the new park ends a
        # calibration's mark (_rest). With the panel up the view is put
        # back like after any event: Sublime re-shows the selection after
        # the listeners (rule 3), and the park may be far from the click.
        #
        # Where to is ONE question: did Sublime scroll for this landing
        # before telling us? It did exactly when the event revealed
        # something (_REVEALING_COMMANDS), and then the view is Sublime's,
        # so the reader's is the one from before -- the pre-hook's reading
        # where there is one, else the pending restore's target or the last
        # poll. It did not when nothing was revealed,
        # and then the view IS the reader's and the poll, up to 125 ms old,
        # would undo their last scroll.
        #
        # Two signals answer it, and each covers what the other cannot:
        #
        #   the command that preceded the landing. `move` or `move_to` is
        #   a caret the reader moved, and Sublime scrolled to show it --
        #   the jump he reported on 2026-09-23, in both panel states, with
        #   the landing carrying y=0.0 while the view had been at 11779.
        #   `drag_select` is a click and reveals nothing, which is the
        #   default here. The strongest signal, and blind to a route that
        #   reaches no hook: the Find menu was taken to be one (on 4213 its
        #   Find Next reaches a pre-hook; Find Previous is unmeasured).
        #
        #   the SHAPE: a match of the query where it starts, under any
        #   options. That is a find's landing the decoder could not place,
        #   whatever route dispatched it -- the menu included -- and a find
        #   has scrolled to its match already. Not a click's shape that
        #   merely lies inside the suffix, such as round 16's gap click
        #   over the whole of it, or shift+right from the park.
        #
        # What is NOT used, and was measured to be usable: the viewport at
        # the landing against the last poll. "Sublime has already scrolled"
        # and "the reader scrolled and no poll has run yet" are the same
        # reading, and the second is a real case -- a wheel, then a click
        # inside the poll's 125 ms (the checks at findui_probe.py's "a
        # stray just after a scroll" and the two round-16 shapes). A
        # signal that cannot tell the reader's own scroll from Sublime's
        # would undo it.
        #
        # WHERE THE RESTORE TAKES ITS NUMBER FROM, and what that still
        # costs (2026-09-23, after the pre-hook measurement).
        #
        # WHAT WAS MEASURED, and what it cost. `remembered_position()`
        # answers a pending restore's target, else the LAST POLL -- so with
        # no restore pending it is up to one poll interval old (`poll_ms`,
        # 120 ms by default). Review reproduced two ways that shows: a
        # wheel of 600 px with no poll in between and then shift+right,
        # which reveals nothing because the park sits on the host line and
        # that line is usually on screen; and the reader's own wheel inside
        # the same 120 ms with a command that DID reveal. Either pulls him
        # back by what he wheeled. "Did it actually scroll" has no answer
        # in this handler (above), so neither could be fixed by arming
        # differently.
        #
        # WHAT THE PRE-HOOK REMOVES. The rig then measured the one place
        # where the question does have an answer: at `on_text_command` for
        # a `move`, on 4213, the viewport is the reader's to the pixel
        # (11700.0), and 0.9 ms later the selection event carries 0.0 --
        # Sublime scrolls BETWEEN the hook and the event (run
        # `20260923-095654`, two independent readings agreeing). So
        # _moved_caret reads `reader_position()` there and holds it beside
        # the command name, and this branch restores to that reading. Both
        # cases above are gone for the caret route: the reading is the
        # reader's own, taken after his wheel and before Sublime's scroll,
        # whether or not anything was revealed and whether or not a poll
        # has run.
        #
        # WHAT IS LEFT, AND IT IS ONE CASE. The SHAPE route -- a find that
        # reached no hook, the Find menu above all -- has no pre-hook to
        # read, so it keeps `remembered_position()` and keeps that route's
        # own staleness: up to one poll interval of the reader's scrolling,
        # undone by a menu find. Bounded, not removed, and removing it
        # would need a signal this handler does not have. It is now the
        # ONLY stale reading in this branch: the caret route reads its own
        # position, and the un-revealed stray reads the live view. A key of
        # PdfPane's own is in neither: _scroll_to() writes `last_position`,
        # so a destination this package set is the reader's from the moment
        # it is set (viewer.py). And the caret route falls back to exactly
        # this whenever the hold expired, its reading belongs to another
        # tab, or this package overtook it -- today's behaviour, rather
        # than an invented one (below, and _Revealed.stands).
        find = _finder(view)
        found_shape = all(
            a != b and (min(a, b), max(a, b)) in decoys.landings(
                find, viewer.decoys.query, [(min(a, b), False)])
            for a, b in selection)
        # Consumed HERE and nowhere else, so every early return above leaves
        # it armed for the rest of the tick -- `_expect` has the same shape,
        # and by design. A landing of ours swallows it only when PdfPane is
        # mid-edit (`is_busy`) or re-hears its own park (`selected_by_us`),
        # and clearing it there would be worse than leaving it: those two
        # returns fire for events that are NOT the move's landing -- a park
        # of ours delivered late is the one the guard exists for -- so
        # clearing would disarm a reveal that is still coming, which is the
        # expensive side of the asymmetry. It expires a tick later anyway.
        reveal, state.revealed = state.revealed, None
        if reveal is not None and reveal.stands(view, viewer):
            # THE PRE-HOOK'S OWN READING. Taken at on_text_command, before
            # Sublime scrolled, so it is the reader's position and not a
            # remembered one -- no poll interval to be stale by.
            here = reveal.position
        elif reveal is not None or found_shape:
            # No reading to use, so today's behaviour rather than an
            # invented one. THREE WAYS TO GET HERE, and they differ:
            #
            #   the SHAPE route -- a find that reached no hook, the Find
            #   menu above all. There was no pre-hook, so there is nothing
            #   to have read; remembered_position() is all this route has
            #   ever had, and the staleness below is its own, not a
            #   leftover of the caret path.
            #
            #   a reveal whose reading is not this view's. The hold names
            #   the TAB whose caret moved, and a landing in a second PDF
            #   tab of the same window would be restored to the first
            #   tab's viewport -- a jump this cannot see. Its own
            #   remembered position is the honest answer.
            #
            #   a reveal whose reading has been OVERTAKEN: this package
            #   sent the view somewhere between the hook and the landing
            #   (the place's destinations). The frozen number is then of a view
            #   nobody is looking at, while remembered_position() follows
            #   _scroll_to and is right again -- which is the one thing
            #   the remembered answer has over a read one, and the reason
            #   it is still the fallback rather than an older reading.
            here = place.remembered_position()
        else:
            here = place.reader_position()
        _rest(window, viewer, tab)
        # WITH THE PANEL CLOSED TOO (2026-09-23). Rule 10 re-parks after
        # every stray, and the park is on the search's page line, which
        # after a click several pages away is somewhere else entirely:
        # gating the restore on the panel being up left that re-park to
        # scroll the reader to the search's page. Nothing about the restore
        # needs the panel: `displaced` stays None, so ViewportRestore's
        # _undone answers False whatever happens and this restore can never
        # fire the fallback's "lost its retry too" signal.
        place.restore.begin(here)
        return
    before = place.remembered_position()
    if not typed:
        # A find of Sublime's own came between show_panel and the first
        # keystroke -- our calibration, a button. The keystroke's search
        # then starts at neither rule 1's origin nor that find's hit but
        # where rule S puts Sublime's one find start (INFERRED; the landings
        # after a reopen's calibration are measured, le-rig6 Q1 and le-rig8
        # S0-A), so rule 1 no longer predicts it (review of step 6, R4 and
        # R5; docs/PLAN.md, F-OPT).
        tab.rule1 = False
    # A landing in the current set says nothing about rule 1: In
    # Selection's (`anomaly`), or a keystroke's own (`typed_park`, which
    # decide() reads with no anomaly). A key's landing inside the typing
    # window is neither, and spends the shot as before.
    in_park = decoded.anomaly or decoded.typed_park
    if typed and tab.rule1 and not in_park:
        # The shot is spent only on a landing this can actually read. A
        # landing in the current set is never predicted BY CONSTRUCTION
        # (decoys._read, decoys._typed_in_park), so it says nothing either
        # way -- and disarming rule 1 on it threw the tab's ONE chance away:
        # In Selection on for one keystroke and off for the next left a
        # genuine violation unseen for the rest of that tab's life (review,
        # 2026-09-23).
        tab.rule1 = False
        if decoded.predicted is False:
            # The fallback's typed signal (step 6): the first keystroke's
            # search starts at rule 1's origin, measured, and this landing
            # is not where that start puts it. Nothing is read from it; the
            # view goes back as after any landing, x included (rule 4).
            #
            # A landing in the parked current set never gets this far
            # (the guard above): it is never predicted BY CONSTRUCTION --
            # decoys._read returns predicted=False for that area whatever
            # reproduced it, and a keystroke's own there is typed_park --
            # and "In selection" makes such landings routinely. Step 6
            # decided on 2026-09-13 that they are no fallback signal
            # (docs/PLAN.md, "A landing in the current set"); `decide` was
            # changed then and this branch was not, so a keystroke with In
            # Selection on sent the tab to the prompt (2026-09-23). It
            # falls through to the landing's handling below, as a landing
            # that was not typed already does -- and rule 1 stays armed,
            # so if Sublime really is starting the typed search at the
            # park's caret the NEXT keystroke says so.
            view.set_viewport_position((0.0, view.viewport_position()[1]),
                                       False)
            fall_back(view, "a typed landing at %r, which rule 1's origin "
                            "%r does not predict" % (selection[0], tab.origin))
            place.restore.begin(before)
            return
    # Consumed -- or a landing of the reader's came first, which ends a
    # calibration whose own landing never arrived.
    state.expect = None
    state.revealed = None
    state.calibration = None
    # A landing in the current set that no rule predicts (`anomaly`) is
    # acted on as decoded -- the options kept, the verb run -- after R2
    # (below) has read it again, and said nowhere but in its trace lines.
    # Every one measured came after a save (le-rig17, le-rig18); decoys._read
    # names the other possible causes (In Selection, a search going on from
    # Sublime's last hit, Find Prev from the current set's end, a show_panel
    # no hook sees), and R2 reads those again too. In Selection on lands
    # nowhere on 4213 and 4215 (fa-isel2, 2026-11-14: Sublime's own
    # "Unable to find ... in selection"), so the line it posted,
    # IN_SELECTION, went with its branch (his "delete it", 2026-12-01).
    _cross_check(state, decoded.flags)
    state.options = decoded.flags
    if len(selection) == 1:
        tab.last_landing = selection[0]
    # Where Sublime's find put the view. A restore that loses its retry
    # too is the fallback's signal only when the view is back HERE --
    # Sublime undoing our set -- and not when the reader's wheel, a zoom or
    # a reload moved it meanwhile (review of step 6, R1).
    displaced = view.viewport_position()
    # Rule 4: Sublime scrolled across to the match in the unfolded suffix,
    # and clamps back only later. Across only: a vertical scroll of ours in
    # this frame is pulled back when Sublime re-shows the selection (rule 3).
    view.set_viewport_position((0.0, view.viewport_position()[1]), False)
    line = place.host_line_y()
    _rest(window, viewer, tab)
    place.restore.begin(before, displaced, line)
    if calibrating:
        # C-ACT (PLAN, F-OPT, the save): the calibration of R's or R2's
        # re-show reads a toggle the save kept from being read. That
        # toggle's own tail, a tick late: the live search is redone with
        # the options read, as a read toggle's is. Only for those
        # calibrations (the mark, _opening): at every other one PdfPane
        # searches nothing, as his X-TOGGLE-FROM-VIEW decision says. At
        # R2's, the anomaly's verb is queued (_search_is_stale says no),
        # unless a drain armed before R2's tick ran it first, with the old
        # options: then this is its second search, the right one.
        marked, state.research_if_stale = state.research_if_stale, False
        if marked and _search_is_stale(window, viewer):
            trace("calibration read options the live search was not made "
                  "with: searched again")
            act(window, "research")
        return
    if typed:
        return
    if decoded.anomaly and not state.ours_show:
        # R2 (PLAN, F-OPT, the save, rev 4). A toggle seconds after a save
        # lands here although the relay's re-show ran (le-rig17), and a
        # landing here never reads the options (decoys._read): the button
        # would show an option the search ignores. So the landing is read
        # again -- the panel shown again, whose calibration reads every
        # option (le-rig17 S0-SAVE(a)) -- and only THEN is its verb acted,
        # one tick later (_reread_then_act): the verb searches once, with
        # the options its buttons show. Not inline: a show_panel inside
        # Sublime's own re-search dispatch is unmeasured, and with Wrap OFF
        # its flip would re-enter here.
        #
        # Checked before the mark: a landing inside our own show_panel
        # (`ours_show`, the Wrap flip of R's or R2's) is acted on as
        # always, and leaves the mark to that show's calibration. Bounded:
        # with the mark up (a calibration of R or R2 pending) nothing is
        # shown again -- the mark is cleared and the verb acted at once --
        # so a calibration that lands here unrecognised ends the loop, and
        # one reader's landing makes at most one re-show.
        if state.research_if_stale:
            state.research_if_stale = False
            trace("anomaly: not shown again: a marked calibration is "
                  "pending")
        else:
            verb = decoded.verb
            sublime.set_timeout(
                lambda: _reread_then_act(window, view, verb), 0)
            return
    act(window, decoded.verb)


def _reread_then_act(window, view, verb):
    """R2's tick (landed): an anomalous landing of the reader's on `view`,
    read again, then its `verb` acted.

    With the find panel up over `view` and the find field holding the
    keyboard in the window in front (_field_has_keyboard, as R), the panel
    is shown again: _reshow's _opening queues _hear before act below
    queues _drain, so the calibration writes the options that the verb's
    search reads when it runs (_perform), and C-ACT stays out (the verb is
    queued). That ordering, same-delay ticks first in first out, is
    INFERRED (the fake has it by construction; R and CA-6 rely on it too);
    the other order makes C-ACT search a second time, the second right.
    Failing only the keyboard half, the re-show is owed to the field's next
    activation (reshow_owed, note_active), as R's. Panel closed or another
    target: nothing shown. The verb is acted in every branch, also when the
    re-show raises: the reader's press is never lost.
    """
    try:
        target, viewer = _target(window)
        if window.active_panel() != "find":
            trace("anomaly: not shown again: the find panel is not up")
        elif viewer is None or not _same_view(target, view):
            trace("anomaly: not shown again: the tab is no longer the find "
                  "panel's target")
        elif _field_has_keyboard(window):
            trace("anomaly: shown again to read the options")
            _reshow(window, view, keep_field=True, research_if_stale=True)
        else:
            _state(window).reshow_owed = True
            trace("anomaly: the re-show waits: %s"
                  % _why_the_field_waits(window))
    except Exception as e:
        trace("anomaly: the re-show raised %s: %s" % (type(e).__name__, e))
        traceback.print_exc()
    act(window, verb)


def _search_is_stale(window, viewer):
    """C-ACT's three conditions, after a calibration wrote the options:
    the live search is the field's question (a search for another query is
    not, and with none C-ACT starts nothing); it was made with other
    options; and nothing is queued, since every queued verb restarts the
    search with the options it reads when it runs (_perform), and C-ACT
    would only add a second search."""
    state = _state(window)
    search = viewer.search
    return search is not None and search.query == field_query(window) \
        and search.flags != state.options and not state.queue


def _from_the_park(view, viewer, region, selection):
    """Does a search from the park -- Find, Find Prev -- land exactly
    there, under any options?"""
    if len(selection) != 1:
        return False
    kinds = decoys.starts(viewer.decoys, region.begin())
    return bool(decoys.reproduce(
        _finder(view), viewer.decoys.query, selection[0],
        kinds["next"] + kinds["prev"] + kinds["prev end"]))


def _is_calibration(state, selection):
    """Is this the landing of our own find_next? One of those it can make
    from the park, with no event of the reader's since it was sent."""
    return state.calibration is not None and len(selection) == 1 \
        and (min(selection[0]), max(selection[0])) in state.calibration[1]


def _cross_check(state, flags):
    if state.toggled is None:
        return
    flag = _TOGGLE_COMMANDS[state.toggled]
    trace("cross-check: %s went past, and the landing %s %s"
          % (state.toggled, "changed" if getattr(flags, flag)
             != getattr(state.options, flag) else "did NOT change", flag))
    state.toggled = None


# -- typing --------------------------------------------------------------------

def typed(widget):
    """on_modified of the find field: the query changed.

    The decoys are laid again for it (on the host's own line by
    insert-then-erase, Viewer.set_suffix), folded and parked; the viewport is
    recorded, since this event comes before Sublime's own search; and the
    typed flag goes up until the coalesced search, act(research), runs. A
    landing meanwhile only reads the options.
    """
    window = widget.window() or sublime.active_window()
    if window is None:
        return
    _WIDGETS[window.id()] = widget
    view, viewer = _target(window)
    if viewer is None:
        return
    state = _state(window)
    state.calibration = None            # an event of the reader's
    # While a restore is pending its target, not the view (step 0, item 4).
    place = viewer.place(view)
    position = place.reader_position()
    page = viewer.host_page
    if page is None:
        page = place.reader_anchor()[0]
    # An emptied field starts the count over: the next keystroke is a first
    # one into an empty field again, which never lands (step 0, item 6) --
    # the reader typing, deleting and retyping, or a replacement Sublime
    # reports as two changes (review of step 6, round 3).
    tab = _tab(view, viewer)
    tab.changes = tab.changes + 1 if widget_text(widget) else 0
    _lay(window, view, viewer, widget_text(widget), page)
    state.typed_gen += 1
    generation = state.typed_gen
    state.typing = True
    # Every event of ours restores, clearing the query included (step 0,
    # item 2): Sublime moves the view for it without any landing.
    place.restore.begin(position)
    sublime.set_timeout(lambda: _typing_settled(window, generation), TYPE_MS)


def _typing_settled(window, generation):
    state = _state(window)
    if state.typed_gen != generation:
        return                          # a later keystroke, or a key, took it
    state.typing = False
    act(window, "research")


# -- the commands going past ---------------------------------------------------

def wraps_here(window, view):
    """Is the find panel a show_panel opens in `window` one over a PdfPane
    tab that uses Sublime's panel? The window hook's answer for Wrap ON in
    PdfPane tabs (pdfpane.py, _wrap_instead).

    The panel's target when it names a viewer; with no target at all, the
    hook's `view` when it is a loaded PdfPane tab not on the fallback --
    the rule command_passing uses for the tab the panel opens over
    (X-FIND-NOTARGET), so the field's ctrl+f over a code tab is left alone.
    _target is the one definition of the panel's PDF tab. Its one side
    effect, clearing a fallen tab's suffix, is idempotent with the hook's
    own pass, whose _panel_opening makes the same call."""
    if target_of(window) is None:
        viewer = V.viewer_of(view) if view is not None else None
        return viewer is not None and bool(viewer.layout) \
            and fallback_reason(view) is None
    return _target(window)[1] is not None


def command_passing(window, command_name, args, view=None):
    """The command hooks' pre-hook for the find panel. Replaces nothing.

    `view` is the one on_text_command was given, where there is one: a
    caret move has to be told apart by WHOSE caret moved, and the view the
    hook hands over for a find-panel press is the WIDGET, not the tab.
    """
    if window is None:
        return
    args = args or {}
    if command_name == "show_panel":
        if args.get("panel") == "find":
            # A window with no target: the tab the panel opens over is
            # what it searches, as for Find, Find Next and Find All. A
            # fresh open no longer comes here -- the record names the tab
            # in front from its activation, Viewer or not (note_active) --
            # but a PDF tab the record does not name does: an activation
            # PdfPane never heard (a restart's or a reload's background
            # window before its front tab lands; Sublime synthesizes one
            # activation, for the active window). Find > Find... from the
            # menu, which runs no command of ours, opened a panel with no
            # suffix over it (X-FIND-NOTARGET). `view` is the hook's: the
            # tab (on_text_command, the tab focused), the field
            # (on_text_command for a press in it), which has no Viewer and
            # is left alone, or window.active_view() (on_window_command),
            # which is the tab in front even while the field has the focus
            # (4213, measured). Only with no target: a target set by a
            # command of ours run on a tab not in front (the console's
            # pdf_pane_find) stays the one it named.
            if target_of(window) is None and view is not None \
                    and V.viewer_of(view) is not None:
                note_active(view)
            _panel_opening(window, bool(args.get("reverse")))
        elif window.active_panel() == "find":
            _panel_replaced(window)
    elif command_name == "hide_panel":
        _panel_closing(window, args)
    elif command_name in decoys.KEY_VERBS:
        _expect(window, command_name)
    elif command_name in _REVEALING_COMMANDS:
        _moved_caret(window, view, command_name)


def _panel_opening(window, reverse=False):
    """show_panel for find: collapse the selection to the suffix's start.

    Sublime takes the caret here as the origin its as-you-type and toggle
    re-searches start from (rule 1) until the first keystroke, which takes
    its own (INFERRED, rule S) -- unless our own insertion lands on the
    caret first (no suffix on the reader's line yet), which pushes
    Sublime's point past the new text (INFERRED, le-rig8 S0-D6). With
    nothing selected find_selected_text has nothing to prefill. Nothing
    else: moving the decoys inside this hook stops search-as-you-type for
    the whole panel session (step 0, item 5), so they are laid one tick
    later.

    `reverse`: a panel a binding of the reader's opens searching backward,
    whose typing was never measured, so rule 1 predicts nothing there
    (review of step 6, B1 reversed).
    """
    state = _state(window)
    state.hooked = True
    state.calibration = None            # an event of the reader's
    if state.ours_show:
        return                          # _reshow has opened it already
    view, viewer = _target(window)
    if viewer is not None:
        _opening(window, view, viewer, arm=not reverse)


def _opening(window, view, viewer, arm=True, research_if_stale=False):
    """Collapse for rule 1's origin now; lay, park and calibrate a tick
    later. What a show_panel for find needs, whoever shows it. `arm`: rule
    1 predicts the first keystroke's landing. `research_if_stale`: the
    calibration it schedules searches again when it reads options the live
    search was not made with -- only for R's or R2's re-show (the save's
    relay, _Tab.rewritten; an anomaly read again, landed). Whoever opens or
    re-shows the panel has paid the debt (reshow_owed)."""
    state = _state(window)
    state.research_if_stale = research_if_stale
    state.reshow_owed = False
    tab = _tab(view, viewer)
    page = viewer.place(view).remembered_page()
    region = viewer.suffix_region()
    # Where the suffix will start: on the reader's page, which is where the
    # tick after this lays it. A line start is before its space, so the
    # origin is before the prev set either way.
    point = region.begin() if region is not None \
        and viewer.host_page == page else viewer.line_start(page)
    viewer.place(view).select([sublime.Region(point)])
    tab.origin = point
    tab.rule1 = arm
    tab.changes = 0
    sublime.set_timeout(lambda: _hear(window, view), 0)


def _hear(window, view):
    """Lay the decoys on the reader's page, park, and calibrate.

    One tick after show_panel, and when a tab becomes the target with the
    panel up. Skipped when the field is empty: nothing to lay, nothing to
    calibrate against.
    """
    viewer = V.viewer_of(view)
    if viewer is None or not viewer.layout \
            or not _same_view(target_of(window), view):
        return
    # And only while the panel is up: ctrl+f then escape in one tick left
    # this to run a calibration find_next over a closed panel (review of
    # 2026-09-13).
    if window.active_panel() != "find":
        return
    if _lay(window, view, viewer, field_text(window),
            viewer.place(view).remembered_page()) is not None:
        _calibrate(window, view, viewer, _tab(view, viewer))


def _reshow(window, view=None, keep_focus=False, keep_field=False,
            research_if_stale=False):
    """show_panel for find once more: for a panel no hook saw open, and for
    `view`, a tab that became the target with the panel up (_target_changed,
    try_native_again, note_active); after a save's relay (_Tab.rewritten),
    for R2, an anomalous landing read again (_reread_then_act), or at the
    field's activation that pays one of theirs owed (note_active).

    The opening is done here, before the panel is shown -- the selection
    collapsed where rule 1's origin must be, the decoys laid and the options
    read a tick later -- so nothing hangs on the pre-hook seeing a plugin's
    own show_panel, which is unmeasured (review of 2026-09-13).

    Dropped when `view` is no longer the target: two tabs activated in one
    tick queue two re-shows, and the first one's refocus made its tab the
    target again, which queued another, without end (review of 2026-09-13,
    X1). `keep_focus` gives the tab back the focus show_panel takes into
    the field, where the next key -- space to scroll, `n` or `/` from the
    Example keymap -- would replace the query. Whether rule 1's origin
    survives that refocus is unmeasured (docs/VERIFY.md, 8).

    `keep_field` puts the field's selection back as it was before the
    show_panel, which selects the field's whole text (le-rig8 S0-F;
    le-rig11 S0-RESHOW (k), put back by hand it held): for the relay's
    re-show and its payment, where the reader may be typing -- saved
    mid-word, or a click's caret in the field -- and his next letter must
    not replace the query. `research_if_stale` goes to _opening.
    """
    target, viewer = _target(window)
    if window.active_panel() != "find" or viewer is None:
        return
    if view is not None and not _same_view(target, view):
        return
    state = _state(window)
    # Marked before the panel is shown: a field that activates again on
    # being shown finds it marked, and asks for no re-show of its own.
    state.hooked = True
    state.calibration = None
    _opening(window, target, viewer, research_if_stale=research_if_stale)
    widget = find_widget(window) if keep_field else None
    field = [(r.a, r.b) for r in widget.sel()] if widget is not None else []
    state.ours_show = True
    try:
        open_native(window)
    finally:
        state.ours_show = False
    if field and widget.is_valid():
        widget.sel().clear()
        for a, b in field:
            widget.sel().add(sublime.Region(a, b))
    if keep_focus and _same_view(target_of(window), target):
        window.focus_view(target)


def _pay_reshow(window):
    """note_active's re-show, a tick after the find field's activation:
    only while the field still holds the keyboard in the window in front
    (_field_has_keyboard). Otherwise the debt, if any, stays, and so does
    `hooked`; the field's next activation asks again."""
    if _field_has_keyboard(window):
        _reshow(window, keep_field=True)


def _calibrate(window, view, viewer, tab):
    """Sublime's own find_next, once, marked as ours (step 3).

    The toggles belong to the window and are shared with code tabs, and
    the replaced keys never land, so the stored options can be stale:
    regex toggled in a .py tab, then enter on the restored query here. The
    landing reads them; nothing is acted on, and the view is put back like
    after any landing.

    Marked with every landing a find_next from the park can make, under
    any options, rather than held for a tick: Sublime may deliver it later,
    and read by where it fell it is Find, which steps (review of
    2026-09-13). The reader's next event ends the mark -- a keystroke, a
    key, a toggle, the panel shown or hidden, a landing of theirs.
    """
    state = _state(window)
    state.calibrations += 1
    region = viewer.suffix_region()
    state.calibration = (state.calibrations, decoys.landings(
        _finder(view), viewer.decoys.query,
        decoys.starts(viewer.decoys, region.begin())["next"]))
    trace("calibration %d: our own find_next" % state.calibrations)
    state.ours = True
    try:
        window.run_command("find_next")
    finally:
        state.ours = False
    # The command has run, and the selection shows where it landed, but no
    # event for it may have come: it can come later, or -- coalesced with
    # ours, dropped -- never, and then the mark would take the reader's
    # first Find. Taken now (review of 2026-09-13).
    if _is_calibration(state, [(r.a, r.b) for r in view.sel()]):
        landed(view)


def _panel_closing(window, args):
    """hide_panel over a PDF tab's find: collapse the selection.

    Escape, {"cancel": true}, also clears the highlights as the prompt's
    cancel does, and the suffix stays, so F3 re-finds. Any other hide_panel
    keeps them. Escape moves nothing, so there is nothing to put back (step
    0, item 7).
    """
    if window.active_panel() != "find":
        return                          # the console, an output panel
    state = _state(window)
    state.hooked = False
    state.calibration = None            # an event of the reader's
    view, viewer = _target(window)
    if viewer is None:
        return
    # The panel session rule 1 was armed for is over; a panel no hook sees
    # open next (Find > Find... from the menu) must not inherit it (review
    # of step 6, B7).
    _tab(view, viewer).rule1 = False
    if args.get("cancel"):
        drop_search(window, viewer)
    _rest(window, viewer, _tab(view, viewer), panel_open=False)


def _panel_replaced(window):
    """Another panel takes find's place -- the console, an output panel, an
    input panel (_input_panel_over_find) -- and no hide_panel runs. Collapse
    as hide_panel does: a park left up could have Find... from the menu
    prefill the field with the current set's text, and search for the
    decoys (review of 2026-09-13)."""
    state = _state(window)
    state.hooked = False
    state.calibration = None
    view, viewer = _target(window)
    if viewer is not None:
        # Incremental find, ctrl+i with the focus in the field, takes the
        # panel's place and searches from the caret parked here, not from
        # rule 1's origin (review of step 6, R7).
        #
        # SEAM (his call, open 2026-09-23): in a PDF TAB ctrl+i is bound to
        # what ctrl+f runs -- one panel to support, not two -- but in the
        # FIELD it is Sublime's, and this is where that lands. A binding
        # that made ctrl+i in the find field mean PdfPane's find would be a
        # keymap entry with a context on the widget, and would reach the
        # pre-hook instead of here. Not built: a key that means one thing
        # in the tab and another in its own panel is his call.
        _tab(view, viewer).rule1 = False
        _rest(window, viewer, _tab(view, viewer), panel_open=False)


def drop_search(window, viewer):
    """Escape: the highlights go -- over the panel, as the prompt's cancel
    does, and in the tab (pdf_pane_find_clear). And a coalesced search
    waiting to run is moot, or it would bring them back (review of
    2026-09-13)."""
    if window is not None:
        state = _state(window)
        state.typed_gen += 1
        state.typing = False
        # And a press queued in the same tick, which would search again.
        del state.queue[:]
    viewer.clear_search()


# The commands whose whole job is to move the selection, and which Sublime
# therefore REVEALS the result of before any listener hears about it.
#
# Measured in a running 4213 on 2026-09-23 (../PdfPane-Rig, ANSWERS.md,
# "which order 4213 uses"): what decides whether Sublime has already
# scrolled when PdfPane hears the event is whether the event reveals
# something. A find reveals its match -- 447 px away, and 695 px across for
# a menu find. A caret-moving arrow reveals the caret -- the landing
# carried vp y=0.0 while the view had been at 11779. **A click reveals
# nothing** -- vp was exactly where the reader was -- because the reader
# clicked what they could already see.
#
# So the signal is the COMMAND, not the shape of the selection and not the
# viewport. The default for a landing no command was seen for is unchanged
# -- the view as it stands, which is the click's answer.
#
# **THE RULE IS NOT ABOUT THE KIND OF EVENT. It is about whether the
# command REVEALS something.** That sentence is the whole test, and it is
# what keeps this tuple from being extended by guesswork: a command that
# leaves Sublime with something to show scrolls before any listener hears
# about it, and a command that does not, does not -- however much the two
# look alike from the plugin's side.
#
# Measured on 4213, all of it (../PdfPane-Rig, ANSWERS.md; the arrow and
# the click in the §8h rows, the two 2026-09-23 runs `20260923-093311` and
# `-093357` for the rest):
#
#   move            YES -- `right`: the landing carried y=0.0 while the
#                   view had been at 11779.
#   move_to         YES -- ctrl+Home / ctrl+End. It goes through the same
#                   hook and the same hold as `move`, so it gains the
#                   pre-hook's reading with it: ctrl+End after a wheel
#                   keeps the wheel (2026-09-23, and nobody had written
#                   this down).
#   expand_selection YES -- ctrl+l, and it JUMPS: the landing carried
#                   vp=[0.0, 975.0] with the reader at 11700. 10,725 px,
#                   the same shape as the arrow. Bound by Sublime's own
#                   default keymap, and PdfPane refuses neither it nor the
#                   selection it makes.
#   find_next       YES -- 447 px, and 695 px ACROSS from the menu.
#   select_all      **NO.** ctrl+a reaches Sublime's select_all, the
#                   selection becomes the whole buffer, and the landing
#                   carries vp=[0.0, 11700.0] -- exactly where the reader
#                   was. Sublime does not scroll to the caret at the
#                   buffer's end, so there is nothing to undo. Named here
#                   so nobody adds it back on the reasoning that it "moves
#                   a selection too": that inference was made in review,
#                   and the measurement contradicted it. Arming for it
#                   would cost a restore to a poll up to poll_ms old on
#                   every ctrl+a, for no jump.
#   drag_select     NO -- vp exactly where the reader was; a click reveals
#                   nothing, because the reader clicked what they could see.
#                   Inline pages made a press right of the paper, mid-page,
#                   jump the view to its line's top (rig RI-C4); since then
#                   no press Sublime's Default mousemap gives drag_select
#                   reaches it in a PdfPane page view (the package's
#                   mousemap: pdf_pane_press).
#
# A command joins this tuple on a MEASUREMENT of that question, not on a
# resemblance to one that is in it.
_REVEALING_COMMANDS = ("move", "move_to", "expand_selection")


def _moved_caret(window, view, command_name):
    """A caret move going past: Sublime scrolls to show the caret before
    the landing, so the viewport inside that landing is Sublime's and not
    the reader's.

    Only the TARGET TAB's own caret. Left and right in the find field are
    `move` as well, and that caret is in the query -- nothing is revealed
    in the tab and no landing follows, but a name held for the tab is a
    name the next event there could be read by. The view the hook hands
    over for a press in the panel is the widget, which is what makes them
    tellable apart at all.

    Held for one tick, like _expect's verb and for the same reason: a
    caret that could not move makes no landing, and the name must not be
    pinned on the next event, which may be a click.

    AND WHERE THE READER IS, READ HERE (2026-09-23). This hook is the last
    moment before Sublime scrolls, so it is the only place the reader's
    position can still be asked for rather than remembered: the rig read
    11700.0 here and 0.0 inside the selection event 0.9 ms later (run
    `20260923-095654`, two independent readings agreeing). The landing
    restores to THIS instead of remembered_position(), which is the last
    poll and so up to `poll_ms` stale -- see landed().

    `reader_position()`, not the raw viewport: a restore of ours still
    pending is the reader's destination, and reading around it would put
    back the view it is on its way to undo.
    """
    viewer = viewer_of(window)
    if viewer is None or not _same_view(target_of(window), view):
        return
    place = viewer.place(view)
    reading = place.reader_position()
    _state(window).hold("revealed",
                        _Revealed(command_name, view.id(), reading,
                                  place.destinations))
    trace("pre %s: the next landing is a caret Sublime has shown already, "
          "and the reader is at %r" % (command_name, reading))


def _expect(window, command_name):
    """find_next, find_prev or find_all going past: no longer replaced.
    They run and land, and the landing takes the verb from the name."""
    if viewer_of(window) is None:
        return
    state = _state(window)
    if state.ours:
        return                          # our own find_next: the calibration
    state.calibration = None            # an event of the reader's
    state.hold("expect", command_name)
    trace("pre %s: the next landing takes its verb from the name"
          % command_name)


# The find-family panels a PDF tab can become the target of while one of
# them is up, and that a swap takes away: Sublime's own panel names, as
# show_panel takes them and active_panel() gives them back.
#
# "find" is NOT here -- _target_changed shows that one again for the new
# tab. Nor is find_in_files, and that is HIS CALL of 2026-09-23: *"find in
# files is not tab-only, so it should not be replaced."* The cut is
# TAB-SCOPED or not. Replace and incremental find act on the tab that is
# IN FRONT, so over a PDF tab they are aimed straight at a page of pixels
# with no buffer their buttons could touch: dead chrome, and taking it
# away costs the reader nothing they had. Find in Files is aimed at files
# on disk and writes its own results tab, so becoming this tab's panel
# does not point it at this tab.
#
# AND IT IS NOT "it can never reach the page" -- it can, and the package
# has always said so. Find in Files over the OPEN files matches the hidden
# line's suffix (README's "The find panel leaves a trace"; docs/PLAN.md,
# "Find in Files over open files can match the host line's suffix. Rare
# and harmless; noted, not handled"). What makes that harmless is what
# makes the Find menu's own Replace... harmless: the reach is cosmetic --
# a hit shown on a line nobody looks at -- and the tab is READ-ONLY, so a
# replace across the open files changes nothing here. A swap was never
# what was stopping it, which is why removing the swap costs nothing.
#
# WHAT A SWAP COSTS, in general: a panel the reader opened somewhere else
# goes away the moment they click a PDF tab, with whatever they had typed
# in it. That is the price of the two tab-scoped panels being useless
# here, and it is what ctrl+h has always done. For Find in Files the same
# price buys nothing and takes something real: review measured it -- open
# Find in Files from the PDF tab, glance at a code tab, click back, and
# the swap takes the panel away with the *Where* path in it.
FOREIGN_PANELS = ("replace", "incremental_find")
# Their inputs, as element() spells them (_FIND_FAMILY).
_FOREIGN_INPUTS = tuple(element for element in _FIND_FAMILY
                        if element.split(":")[0] in FOREIGN_PANELS)


def _target_changed(window, before_id, view):
    """The panel's target moved from tab `before_id` to `view` (or none).

    The tab it left loses its suffix at once (Q5, his: "keeping it in the
    old one could introduce edge cases that break the search"); F3 there
    lays it again. The tab it reached hears the panel at once if the panel
    is up, whose buttons need decoys to land on: through show_panel again,
    since Sublime recorded rule 1's origin in the tab it left (review of
    2026-09-13).
    """
    old = _view_in(window, before_id) if before_id is not None else None
    viewer = V.viewer_of(old) if old is not None else None
    if viewer is not None and viewer.host_page is not None:
        viewer.clear_suffix()
        _tab(old, viewer).layout = None
    if view is not None and window.active_panel() == "find":
        sublime.set_timeout(lambda: _reshow(
            window, view, keep_focus=_FOCUS.get(window.id()) == "tab"), 0)
    elif view is not None and window.active_panel() in FOREIGN_PANELS:
        # HIS CALL, 2026-09-23: "swap". The other half of the hole found
        # that day -- a foreign find-family panel left up when a PDF tab
        # becomes its target, over a tab whose keys PdfPane answers, with
        # no decoys for its buttons to land on. It is swapped for the find
        # panel, exactly as ctrl+h's show_panel is, and the tab says why.
        sublime.set_timeout(lambda: _swap_panel(window, view), 0)


def _swap_panel(window, view):
    """A foreign find-family panel, swapped for the find panel (his call,
    2026-09-23: "swap"). One tick after the activation, like _reshow.

    Through pdf_pane_no_replace, which is what ctrl+h already runs: one
    place opens the find panel -- Sublime's, or the prompt for a tab on the
    fallback, through open_find -- and says one thing on the tab's keyed
    status, where the park Sublime describes a tick later cannot paint over
    it. `panel` names what was up, for the message and the trace.

    Dropped when the panel or the target moved in that tick: two tabs
    activated in one tick queue two swaps, as they queue two re-shows
    (_reshow, review of 2026-09-13, X1), and the second must not swap a
    panel the first already replaced. And dropped for a tab with no layout
    yet, so a swap is never announced that open_find would not perform.

    No loop: the show_panel it causes is for "find", which the pre-hook
    takes as a panel opening (_panel_opening) and no arm here, and it moves
    no target, so nothing brings this back. The focus goes back to the tab
    the reader just clicked, for the reason _reshow's `keep_focus` gives:
    they asked for a tab, not for a field, and the next key would otherwise
    land in the query.
    """
    panel = window.active_panel()
    if panel not in FOREIGN_PANELS or not _same_view(target_of(window), view):
        return
    viewer = V.viewer_of(view)
    if viewer is None or not viewer.layout:
        return
    keep_focus = _FOCUS.get(window.id()) == "tab"
    trace("%s was up when this tab became the target: swapped for find"
          % panel)
    window.run_command("pdf_pane_no_replace", {"swapped": panel})
    if keep_focus and _same_view(target_of(window), view):
        window.focus_view(view)


def _post_if_key_unseen(window, viewer, message):
    """The prompt's answer as a transient line, only where the reader cannot
    see it on the tab's key (stale find line, item 13; rig RM-away, 4215):
    Sublime's bar shows the ACTIVE view's keys, and the prompt stays open
    while the reader clicks another view to the front, one group or two --
    a click back into its field leaves that view active. Then `message`,
    the line the search returned, is posted; with one of the Viewer's live
    places in front the key shows it and nothing is posted (a copy doubled
    it, outlived escape, and could contradict it). A clone of the PDF with
    no place carries no key, so it is posted there too. The test is
    V.shows_keys_of. Declared class 3: the copy is the step's line at the
    press, so a later answer (find as you type's, also F3's after
    "searching...") is not posted."""
    if not message:
        return
    if V.shows_keys_of(window, viewer):
        return
    sublime.status_message(message)


class Prompt:
    """The fallback find UI: one native input line, and nothing else.

    Sublime's find panel is the find UI since B' (the module's docstring);
    this is where the edge-cases step sends a tab when the model of
    Sublime's find stops holding. It was the find UI before that, and three
    shapes were built before it, each rejected by the only test that
    counts, which is looking at it:

      - Sublime's find panel, adopted through its keys. Its BUTTONS
        dispatch no command at all, so before B' nothing could answer Find,
        Find Next, Find All or the option toggles, and nothing in the API
        reaches panel chrome to take them away. A panel of dead buttons is
        worse than no panel.
      - An output panel of our own carrying minihtml controls. "A Terminal
        feeling inside a GUI" -- it is a text buffer with a caret in it,
        and no styling changes that.
      - The same, wearing Sublime's own widget settings and using
        create_io_panel for a real input box. The input field was right;
        the panel half below it was not.

    So: the input field alone. show_input_panel is the native one-line
    widget, the same one Go to Line uses, and it has been in the API since
    ST3 -- no build floor, no panel, nothing of ours to look wrong.

    What is lost with the panel is the clickable previous/next, and there
    is nowhere left to put them: the API has no button, and minihtml needs
    a surface. What replaces them is the keyboard, which is where find-next
    has always lived: enter goes to the first match, f3 and shift+f3 walk.
    """

    # What Sublime's own widget views carry, from Default.sublime-package ->
    # Widget.sublime-settings, plus the two paddings: the widget is one line
    # by construction and the padding is the only height left to give back.
    SETTINGS = {
        "pdf_pane_find_prompt": True,   # the context its keys hang on
        "line_padding_top": 0,
        "line_padding_bottom": 0,
        "gutter": False,
        "line_numbers": False,
        "draw_indent_guides": False,
        "highlight_line": False,
        "draw_white_space": "none",
        "scroll_past_end": False,
    }

    def __init__(self, window):
        self.window = window
        self.target_id = None
        self.gen = 0
        self.open_panel = False
        self.widget = None
        # The showings Sublime calls back, counted: the newest is the one up
        # (open; a re-show from the field is the same showing, M1). And the
        # one a shown list closed, whose late on_cancel is not Escape (U1).
        self.shown = 0
        self.listed = None
        # show_input_panel is running for this prompt: a field activated
        # inside that call is the prompt's, though not yet held
        # (_input_panel_over_find).
        self.opening = False

    # Flag, and the short word the label uses. Short because the label is
    # one line and every character of it widens the prompt. The keys are
    # keys.name's (TOGGLES), so the label names this platform's.
    MODES = (("regex", "regex"),
             ("case", "case"),
             ("whole_word", "word"))

    def caption(self):
        """The prompt's label. One line, and short.

        MEASURED, 2026-08-19: a newline in a show_input_panel caption is
        NOT honoured. The label is a single line whatever the string
        contains, so a laid-out legend does not render as a legend -- it
        renders as "Find in PDF:" followed by all the padding, and the
        label grows to hold it. There is no multi-line label in this API.

        So the label carries only what a label can: which modes are ON, and
        the keys that change them. Everything a mode does is one keystroke
        away and named in the README; what the label has to answer is "is
        this search doing what I think it is", and only the exceptions
        answer that.
        """
        flags = options(self.window)
        on = [word for flag, word in self.MODES if getattr(flags, flag)]
        return "Find in PDF%s  (%s):" % (
            (" [%s]" % ", ".join(on)) if on else "",
            keys.name(keys.TOGGLES))

    def open(self, view, viewer, text=None, typing=False,
             same_showing=False):
        """The prompt up on `text`, or the search there is. Selected, so that
        what he types next asks a new question, unless he is `typing`: a mode
        key reopens the prompt under his hands and keeps what stands there,
        a selection or a caret (rig, 2026-11-06).

        `shown` numbers a showing the way Sublime treats it (M1). Every show
        through open_find -- ctrl+f, ctrl+i, F3 with nothing searched, the
        palette, and ctrl+h, alt+F3 or the Main menu's Replace... with the
        field focused -- REPLACES the showing that was up: its on_cancel
        comes about 3 ms after this show returned, active_panel() "input"
        (le-rig M1 O, le-rig3 S0, le-rig5; 4215 and 4213). So it is a new
        showing. A re-show from the prompt's own field, toggle and reopen,
        passes `same_showing`: Sublime KEEPS the first showing and calls it
        back at the later real close, never this one (le-rig M1 T and R;
        le-rig3 S0-a page/strip and S0-c)."""
        self.target_id = view.id()
        self.open_panel = True
        if text is None:
            # The search there is, or the one a reload carried (C-7).
            text = viewer.search.query if viewer.search \
                else viewer.last_query or ""
        self.release()                  # the mark, off whatever held it
        if not same_showing:
            self.shown += 1
        shown = self.shown
        self.opening = True
        try:
            self.widget = sublime.show_input_panel(
                self.window, self.caption(), text, self.done, self.typed,
                lambda: self.cancelled(shown))
        finally:
            self.opening = False
        if self.widget is not None:
            settings = self.widget.settings()
            for key, value in self.SETTINGS.items():
                settings.set(key, value)
            if not typing:
                V.select_panel_text(self.widget)

    def walk(self, view, viewer, forward=True):
        """F3 in a tab on the fallback, the prompt closed or open: what F3
        did before B'. It walks the search there is -- the one Sublime's
        panel started, before a signal sent the tab here, included -- and
        opens the prompt when there is none."""
        if viewer.search is None and viewer.last_query:
            # The search a reload carried (C-7), started again from the page
            # he is on: no hit was shown since, and nothing scrolls before
            # this press.
            place = viewer.place(view)
            message = viewer.start_search(
                viewer.last_query, viewer.last_flags,
                place.remembered_page(), place)
            _post_if_key_unseen(self.window, viewer, message)
        if viewer.search is None:
            open_find(view, viewer)
            return
        message = viewer.step_search(1 if forward else -1,
                                     viewer.place(view))
        _post_if_key_unseen(self.window, viewer, message)

    def first(self, view, viewer):
        """Find All Under on a tab on the fallback: the search there is,
        from the first page, walked to its first match; the prompt when
        there is none -- as walk() is to F3."""
        if viewer.search is None:
            open_find(view, viewer)
            return
        messages = [viewer.start_search(viewer.search.query,
                                        options(self.window), 0,
                                        viewer.place(view)),
                    viewer.step_search(1, viewer.place(view))]
        message = next((m for m in reversed(messages) if m), "")
        _post_if_key_unseen(self.window, viewer, message)

    def search_for(self, viewer, query):
        """pdf_pane_find with a `query`, over a tab on the fallback."""
        message = viewer.start_search(
            query, options(self.window),
            *self._from_here(viewer))
        _post_if_key_unseen(self.window, viewer, message)

    def text(self):
        if self.widget is None or not self.widget.is_valid():
            return ""
        return self.widget.substr(
            sublime.Region(0, self.widget.size())).split("\n", 1)[0]

    def hand_focus_back(self):
        """Put the focus on the PDF tab -- unless the reader has moved.

        MEASURED, 2026-08-26, from "escape switches to the pdf tab if I do
        it in a different tab": the prompt stays open when the reader clicks
        into another tab, and escape then dragged them back to the PDF. The
        focus call was written for the ordinary case, the panel holding the
        focus over our tab. On 4213 window.active_view() is then the tab in
        front, our tab (measured, find fix R1, 2026-10-17); a build that
        answered with the widget is told apart by the views() test, a widget
        not being listed. An active view that IS in window.views() and is
        not our tab means the reader chose to be somewhere else. Escape
        means put it back the way it was, not take me somewhere.
        """
        view = self.target()
        if view is None:
            return
        active = self.window.active_view()
        if active is not None and active.id() != view.id():
            if any(v.id() == active.id() for v in self.window.views()):
                return
        self.window.focus_view(view)

    def owns(self, view):
        """Is this view the widget this prompt is open in, right now?"""
        return (self.open_panel and view is not None
                and self.widget is not None and self.widget.is_valid()
                and self.widget.id() == view.id())

    def release(self):
        """Take the prompt's mark back off the input widget.

        MEASURED, 2026-08-26, from "go to page asks for a number and enter
        does nothing": Sublime keeps ONE input-panel view per window and
        hands the same View to every show_input_panel -- ours, Go to page,
        Go to line, the side bar's New Name, anybody's. The mark our key
        bindings hang on is a SETTING of that view, so a prompt that closed
        without clearing it left the next input panel in the window wearing
        it, and enter -- bound in the prompt's context so it walks matches
        instead of dismissing the widget -- was taken from a panel that had
        nothing to do with PdfPane. Nothing gave the key back: the binding
        matched, the command ran, it walked a search in a PDF tab that was
        not even in front, and Go to page never heard its own enter.

        So the mark goes on when the prompt opens and comes off every way
        it can close. It is still only half the answer -- a setting cannot
        say "right now" -- which is what owns() and prompt_owning() are
        for, and every one of the prompt's commands asks them before acting.
        """
        widget = self.widget
        self.widget = None
        unmark(widget)

    NAMES = {"regex": "regular expressions", "case": "case sensitivity",
             "whole_word": "whole word"}

    def toggle(self, flag):
        """A mode key -- alt+r, alt+c, alt+w -- inside the prompt.

        Reopens rather than mutates, because the caption is fixed when the
        widget is made. The query survives. A re-show keeps the old caption
        on screen (rig, 2026-11-06), so the label does not change while the
        prompt stays up. Sublime keeps calling the first showing back
        (le-rig M1 T and R; le-rig3 S0-a page/strip and S0-c), so this is
        the same showing (open's `same_showing`).
        """
        state = _state(self.window)
        state.options = state.options._replace(
            **{flag: not getattr(state.options, flag)})
        sublime.status_message("PdfPane: %s %s"
                               % (self.NAMES[flag],
                                  "ON" if getattr(state.options, flag)
                                  else "off"))
        viewer = self.viewer()
        view = self.target()
        text = self.text()
        if viewer is None or view is None:
            return
        self.open(view, viewer, text, typing=True, same_showing=True)
        # And the search itself: a mode change is a different question
        # about the same words.
        self.gen += 1
        message = viewer.start_search(
            text, options(self.window),
            *self._from_here(viewer))
        _post_if_key_unseen(self.window, viewer, message)

    # -- the tab it belongs to --------------------------------------------

    def target(self):
        for view in self.window.views():
            if view.id() == self.target_id:
                return view
        return None

    def viewer(self):
        view = self.target()
        return V.viewer_of(view) if view is not None else None

    def _from_here(self, viewer):
        """(page, place) a search of this prompt starts from: the target
        view's own page and place -- a clone's, not its tab's (C2)."""
        place = viewer.place(self.target())
        return place.remembered_page(), place

    # -- what the widget tells us -----------------------------------------

    def typed(self, text):
        """on_change: search as you type, coalesced."""
        self.gen += 1
        gen = self.gen
        sublime.set_timeout(lambda: self._search(gen, text), TYPE_MS)

    def _search(self, gen, text):
        if gen != self.gen or not self.open_panel:
            return
        viewer = self.viewer()
        if viewer is None:
            return
        message = viewer.start_search(
            text, options(self.window),
            *self._from_here(viewer))
        _post_if_key_unseen(self.window, viewer, message)

    def step(self, forward=True):
        """enter / shift+enter, from the binding that keeps the prompt open.

        show_input_panel closes on enter -- that is on_done's contract --
        so enter is bound in the prompt's own context instead and never
        reaches it. Walking the matches with the query still in front of
        you is the whole point of a find bar.
        """
        viewer = self.viewer()
        if viewer is None:
            return False
        text = self.text()
        flags = options(self.window)
        live = viewer.search
        if live is None or live.query != text or live.flags != flags:
            self.gen += 1                   # any coalesced search is moot
            message = viewer.start_search(
                text, flags,
                *self._from_here(viewer))
            _post_if_key_unseen(self.window, viewer, message)
        message = viewer.step_search(1 if forward else -1,
                                     viewer.place(self.target()))
        _post_if_key_unseen(self.window, viewer, message)
        return True

    def find_all(self, view=None):
        """Find All on a tab on the prompt (U1, his Q4): its query is searched
        with its options if that is not the live search already, and the
        list opens. When a list is shown -- a panel list or a results tab --
        the prompt closes as done() closes it, no clear_search, no focus
        handed back. The input panel's late on_cancel, 10-23 ms after the
        list's panel replaces it [mem: 4213], is then ignored by the
        `listed` test (cancelled).

        When Find All lists nothing -- nothing loaded, an empty or blank
        field, a pattern that will not compile, a live search that is not
        the field's, a list refused -- it only posts its line, and the
        prompt stays up and working: typing searches, enter walks, Escape
        closes it (his decision 2026-12-15, "Keep it working"; Sublime's own
        find panel does the same, le-rig3 D). Closed before the list was
        asked for, as it was until then, it left a dead field: drawn,
        focused, and searching nothing."""
        was_open = self.open_panel and self.widget is not None
        text = self.text() if was_open else None
        if view is not None:
            self.target_id = view.id()
        if self._list_all(text, was_open) or not was_open:
            # A list took the input panel's slot (or no prompt was up): the
            # prompt closes as done() closes it.
            self.open_panel = False
            self.release()
            self.gen += 1                   # any pending coalesced search
        # Else Find All only posted its line: the prompt stays up and working.

    def _list_all(self, text, was_open):
        """find_all's search and list, `text` the field's when the prompt
        `was_open`. True when a list took the input panel's slot."""
        target = self.target()
        viewer = self.viewer()
        if viewer is None or target is None or not viewer.layout:
            matches.post(self.window, "PdfPane: nothing loaded", matches.NOTE)
            return False
        flags = options(self.window)
        if text is None:
            text = viewer.search.query if viewer.search is not None \
                else viewer.last_query or ""
        if not text:
            matches.post(self.window, FIND_ALL_FIRST, matches.NOTE)
            return False
        live = viewer.search
        message = ""
        if live is None or live.query != text or live.flags != flags:
            message = viewer.start_search(text, flags,
                                          *self._from_here(viewer))
        live = viewer.search
        listed = None
        took_slot = False
        if live is not None and live.query == text and live.flags == flags:
            # Written before the list can take the slot, so a cancel that
            # comes inside its show is covered too; put back when nothing
            # took it, so the kept prompt's Escape is a real one.
            listed_before = self.listed
            if was_open:
                self.listed = self.shown
            listed = matches.open(self.window, target, viewer)
            took_slot = matches.listed_by(self.window) is not None
            if not took_slot:
                self.listed = listed_before
            message = listed or message
        # The same lines as _perform's, through the same helper (2.1).
        _said_find_all(self.window, message, listed)
        return took_slot

    def done(self, text):
        """on_done: enter, IF the binding above did not take it first.

        Reaching here means the prompt is closing anyway, so it goes to a
        match and hands the focus back. The highlights stay up, which is
        what makes f3 still useful afterwards.
        """
        self.open_panel = False
        self.release()
        self.gen += 1                       # any pending coalesced search
        viewer = self.viewer()
        if viewer is None:
            return
        live = viewer.search
        flags = options(self.window)
        if live is None or live.query != text or live.flags != flags:
            viewer.start_search(
                text, flags,
                *self._from_here(viewer))
        message = viewer.step_search(1, viewer.place(self.target()))
        _post_if_key_unseen(self.window, viewer, message)
        self.hand_focus_back()

    def cancelled(self, shown=None):
        """on_cancel: escape. Dismisses the prompt AND clears the bands.

        The first version left them up, on the reasoning that f3 could still
        walk them. That is not what escape means to anyone: it means put it
        back the way it was.

        Not for the panel Find All closed: the list's panel replaces it, and
        its on_cancel comes 10-23 ms later (U1). The search it would clear
        is the list's. `shown` is which showing of the input panel this
        on_cancel belongs to (open). It is the showing Sublime holds, which
        a mode key or ctrl+f in the field did not renumber, so after alt+c
        the list's late cancel carries `listed` exactly (le-rig M1 TF).

        Not for a showing a newer showing of this prompt replaced (M1): a
        show from a tab while the prompt is up -- ctrl+f on another tab or
        after a click on this one's, the palette -- has Sublime call the old
        showing's on_cancel about 3 ms after the new show returned, with
        active_panel() "input" (le-rig M1 O, le-rig3 S0, le-rig5; 4215 and
        4213). Acting on it released the prompt that had just opened: its
        mark gone, its search cleared, typing searched nothing. An older
        showing's cancel with any other panel up -- an Escape reads None,
        the find panel "find", a list its output panel -- still acts.

        No focus is handed back while an input panel is up (B4): another
        input panel that replaced this one -- a note, Go to page -- calls
        this late, after its own show returned, with active_panel()
        already "input", and focus_view takes the keyboard from a live
        input panel while it stays drawn (the dev rig's K0 arm 4, v38,
        4215 and 4213). After an Escape active_panel() reads None.
        """
        if shown is not None:
            if shown == self.listed:
                return                                  # U1: Find All closed it
            if shown < self.shown and self.window.active_panel() == "input":
                trace("the prompt's showing %d: its late cancel, after showing "
                      "%d replaced it -- ignored" % (shown, self.shown))
                return                                  # M1
        self.open_panel = False
        self.gen += 1
        self.release()
        viewer = self.viewer()
        if viewer is not None:
            viewer.clear_search()
        if self.window.active_panel() != "input":
            self.hand_focus_back()

    def reopen(self):
        """ctrl+f while the prompt is already up.

        Without this, ctrl+f in the prompt opens SUBLIME's find panel: our
        binding for it is gated on setting.pdf_pane_view, which is a setting of
        the PDF's views, and the focused view is the widget. `open` selects
        the query, which is what ctrl+f does everywhere else in the editor.
        Sublime keeps calling the first showing back (le-rig M1 T and R;
        le-rig3 S0-a page/strip and S0-c), so this is the same showing
        (open's `same_showing`).
        """
        viewer = self.viewer()
        view = self.target()
        if viewer is None or view is None:
            return False
        self.open(view, viewer, self.text(), same_showing=True)
        return True

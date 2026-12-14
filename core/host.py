"""Sublime, as one generation of core/ sees it (SUB+ G-7).

Every core module that talks to Sublime imports this module in its place,
`from . import host as sublime`, and uses it as it used `sublime`. Four entry
points are this module's own, because through them Sublime calls the
generation back LATER: set_timeout, set_timeout_async, show_input_panel and
show_quick_panel. Each wraps every callable it is handed, and a wrapped
callable returns at once once `retired` is set, so no timer, no worker's
delivery and no panel answer of a stopped generation runs its code (boot.py
imports a new generation before the old one's last callbacks come).

What a late call SAYS is the call's own (C-2's K-8 line, LATE): a panel's
answer says it, and a timer only when it carries a user action's result
(`late_line`); the tick, the settle and a flash's clear stay silent. A note
panel (`keep_text`) prints what was typed instead, so his text is never lost
silently (G-3'').

The note panel's record is this module's too (xplat-fix part 2, §K): which
input-panel widget holds PdfPane's note panel, per window, so that
PdfPaneListener answers the context key `pdfpane_note_panel` that the OSX
keymap's shift+enter hangs on. show_input_panel, the door every PdfPane
input panel goes through, takes the window's record off before it shows.

The status bar's record is this module's too (N5 of the decisions review):
`status_message`, reached through __getattr__, records each text it posts;
`window_status_message` posts on a window's bar and records it, and
`last_posted` reads the record.
STATUS_STANDS_S is how long a status message stands.

Everything else is `sublime` itself, looked up at each access (__getattr__),
never bound here -- `status_message` too, under its record: a probe that
patches sublime.status_message after the import, or a host that swaps a
function, reaches the code through this module too.
"""
import functools
import itertools
import json
import time
import uuid

import sublime as _sublime

#: Which generation this is. A mark written into Sublime's own state (a view
#: setting) names it, so a later generation can tell its own from a dead
#: one's; a fresh import is a fresh token.
GENERATION = uuid.uuid4().hex
#: Set when this generation stops (viewer.shutdown), never cleared: its late
#: callbacks do nothing from then on.
retired = False
#: Set by boot.py before this generation stops, when the unload is PdfPane's
#: removal (the removal design rev 4.2, section 3), to its route: "event"
#: (Package Control's fresh remove event) or "nowhere" (the package is in
#: neither Packages nor Installed Packages: a hand delete). None otherwise.
#: Never cleared. It words the late lines (REMOVED_LATE), keeps the cache
#: files unwritten on the event route (viewer.shutdown), and gates five
#: listener hooks (pdfpane.PdfPaneListener) -- keyed to this, not to
#: `retired`, so a start that raised keeps its behaviour.
removed = None
#: What a user action that reached a stopped generation says (C-2, K-8).
LATE = "PdfPane was reloaded meanwhile -- nothing changed; try again"
#: And a note panel's Enter or Escape there: the text goes to the console.
LATE_NOTE = ("PdfPane was reloaded meanwhile -- your note text is in the "
             "console; add it again")
#: The two after a removal (data-6): nothing comes back to try again in,
#: or to add the note to.
REMOVED_LATE = "PdfPane was removed meanwhile -- nothing changed"
REMOVED_LATE_NOTE = ("PdfPane was removed meanwhile -- your note text is in "
                     "the console")
#: What a stopped generation's command says when Sublime runs it (F2). A
#: plugin reload started from Python -- a reloader package's
#: sublime_plugin.reload_plugin -- is followed by no create_*_commands, so
#: Sublime keeps routing commands to the old instances (M2, rig 2026-10-18)
#: until it loads a plugin itself: any plugin load of its own re-creates
#: every command (AutomaticPackageReloader writes a dummy User file for
#: that), and a view opened meanwhile gets new text commands at once (the
#: modal-retired review's D1, C1; 4215 and 4213). So the line promises no
#: lasting state: the next press usually reaches the new generation.
STALE = ("PdfPane was reloaded meanwhile, and Sublime ran an old command of "
         "it -- nothing changed; try again, or restart Sublime if this "
         "repeats")


#: The last status message this generation posted -- (text, monotonic
#: time) -- through sublime.status_message (read through __getattr__) or a
#: window's (window_status_message()). N5 of the decisions review: a copy
#: is taken down only while it is still the last one posted. Sublime gives
#: no read-back of the bar, so another plugin's message is not seen here.
_LAST_POSTED = [None]
#: How long a status message stands (s; measured 4-5 s, rig UI-G): a ''
#: posted later than this to take one down would wipe whatever came after
#: it (matches.clear, viewer.end_checking_copy; 4.3, P18).
STATUS_STANDS_S = 5.0


def __getattr__(name):
    found = getattr(_sublime, name)
    if name == "status_message":
        return functools.partial(_post, found)
    return found


def _post(status_message, text):
    _posted(text)
    return status_message(text)


def _posted(text):
    """Record `text` as the last status message this generation posted."""
    _LAST_POSTED[0] = (text, time.monotonic())


def window_status_message(window, text):
    """`text` on `window`'s status bar -- that window's, never the active
    one -- recorded as posted."""
    window.status_message(text)
    _posted(text)


def last_posted():
    """(text, when) of the last status message this generation posted, or
    None. The same tuple until the next post, so `is` tells "still it"."""
    return _LAST_POSTED[0]


def say_late(detail=None, line=LATE):
    """The K-8 line, on the status bar and, with `detail`, in the console;
    after a removal (`removed`), its removed wording."""
    if removed:
        line = {LATE: REMOVED_LATE, LATE_NOTE: REMOVED_LATE_NOTE}.get(line,
                                                                      line)
    print(line if detail is None else "%s -- %s" % (line, detail))
    _sublime.status_message(line)


def _stale_run(*_args, **_kwargs):
    """A stopped generation's command, run: nothing, and STALE said."""
    say_late(line=STALE)


def stop_commands(classes):
    """Each command class of `classes`, of a generation that has stopped
    (viewer.stop_commands, at its unload): its run does nothing from now
    on and says STALE.
    The instances Sublime still holds after a reload started from Python
    are of these classes, so their next run is this one; a run already
    under way (a box of its still up) goes on, and stops at the box
    (viewer.pdfpane_modal)."""
    for cls in classes:
        cls.run = _stale_run


def _live(callback, late=None):
    """`callback`, run only while this generation is not retired; after,
    `late(*args)` in its place, if there is one. It keeps the callback's
    name, so whatever reads a queued callback reads it."""
    if not callable(callback):
        return callback

    @functools.wraps(callback)
    def run(*args):
        if not retired:
            return callback(*args)
        if late is not None:
            late(*args)
    return run


def _late_line(late_line):
    """`late` for a timer: K-8 when `late_line` is True, or a function,
    called when the late call comes, that answers whether K-8 is said (a
    command waits; or the delivery's own late work done, as Copy > Image
    takes its held line down); a str is the delivery's own message, said
    instead, for an effect already made (an export written: K-8's "nothing
    changed" would be false)."""
    if not late_line:
        return None

    def late(*_args):
        if isinstance(late_line, str):
            say_late(line=late_line)
        elif late_line is True or late_line():
            say_late()
    return late


def set_timeout(callback, delay=0, late_line=False):
    _sublime.set_timeout(_live(callback, _late_line(late_line)), delay)


def set_timeout_async(callback, delay=0, late_line=False):
    _sublime.set_timeout_async(_live(callback, _late_line(late_line)), delay)


#: PdfPane's note panel, per window (part 2 §K): window id -> (window, the
#: widget's id, the showing's token). Written once a note's
#: show_input_panel returned a widget (note_shown); taken off by that
#: showing's own on_done or on_cancel (note_closed, its token only) and by
#: every PdfPane input panel before it shows (show_input_panel). Nothing
#: else takes it off, and nothing times it out: a closed window's record
#: reads False (its active_panel() is not "input").
_NOTE_PANELS = {}
#: Each showing of a note panel's token: a replaced showing's late
#: on_cancel (after the new show returned, 1.8-3.4 ms: the dev rig's K0 arm
#: 4, v38) must not take off the record of the showing that replaced it.
_NOTE_TOKENS = itertools.count(1)


def note_token():
    """A new note panel showing's token, made before its show."""
    return next(_NOTE_TOKENS)


def note_shown(window, widget, token):
    """The note panel `token` is up in `widget`: the window's record. A
    None widget records nothing."""
    if widget is not None:
        _NOTE_PANELS[window.id()] = (window, widget.id(), token)


def note_closed(window, token):
    """The note panel `token` closed (its on_done or on_cancel): the
    window's record goes, if it is still that showing's."""
    record = _NOTE_PANELS.get(window.id())
    if record is not None and record[2] == token:
        del _NOTE_PANELS[window.id()]


def note_panel_open(view):
    """Is `view` the widget of a note panel that is up? Its record's
    widget, in a window whose active panel is an input panel. The window
    is the record's: a widget's own window() is never asked."""
    for window, widget_id, _token in _NOTE_PANELS.values():
        if widget_id == view.id():
            return window.active_panel() == "input"
    return False


def _answered(*_args):
    say_late()


def show_input_panel(window, caption, initial_text, on_done, on_change,
                     on_cancel, keep_text=False, baseline=""):
    """window.show_input_panel, its three callbacks wrapped: an answer
    after the stop says K-8, an Escape nothing. With `keep_text` (a note),
    the text typed is recorded as it changes whatever the generation's
    state (what was typed after the stop is his too; only on_change's own
    action is gated), and an Enter or an Escape after the stop -- a new
    generation's prompt replacing the panel is one -- prints it unless it
    is `baseline`, the text already safe: the note's saved contents, or ""
    for a new note. Never the panel's initial text: a panel reopened after
    a refused commit starts with what he typed, which is nowhere else.

    The window's note-panel record is taken off first, whatever showing it
    is of (part 2 §K, rule 3): every PdfPane input panel opens here, the
    find prompt and a second note among them, so none of them reads the
    record of a note panel it replaces before that panel's late on_cancel
    arrives. A note's own record is written after this returns
    (note_shown)."""
    _NOTE_PANELS.pop(window.id(), None)
    if not keep_text:
        return window.show_input_panel(
            caption, initial_text, _live(on_done, _answered),
            _live(on_change), _live(on_cancel))
    typed = [initial_text]
    changed = _live(on_change)

    def record(text):
        typed[0] = text
        if changed is not None:
            changed(text)

    def kept(text):
        if text == baseline:
            return False                # nothing of his would be lost
        say_late("your text: %s" % json.dumps(text), LATE_NOTE)
        return True

    return window.show_input_panel(
        caption, initial_text,
        _live(on_done, lambda text: kept(text) or say_late()), record,
        _live(on_cancel or (lambda: None), lambda: kept(typed[0])))


def _picked(index=-1, *_args):
    if index >= 0:
        say_late()


def show_quick_panel(window, items, *args, **kwargs):
    """window.show_quick_panel, with the arguments it was given and every
    callable among them wrapped: on_select, whose choice after the stop
    says K-8, and on_highlight, which runs the code too (a preview moves
    the page) and stays silent."""
    args = [_live(a, _picked if at == 0 else None)
            for at, a in enumerate(args)]
    kwargs = {k: _live(a, _picked if k == "on_select" else None)
              for k, a in kwargs.items()}
    return window.show_quick_panel(items, *args, **kwargs)

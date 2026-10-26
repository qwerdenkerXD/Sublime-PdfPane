"""Sublime, as one generation of core/ sees it (SUB+ G-7).

Every core module that talks to Sublime imports this module in its place,
`from . import host as sublime`, and uses it as it used `sublime`. Four entry
points are this module's own, because through them Sublime calls the
generation back LATER: set_timeout, set_timeout_async, show_input_panel and
show_quick_panel. Each wraps every callable it is handed, and a wrapped
callable returns at once once `retired` is set, so no timer, no worker's
delivery and no panel answer of a stopped generation runs its code (boot.py
imports a new generation before the old one's last callbacks come).

Everything else is `sublime` itself, looked up at each access (__getattr__),
never bound here: a probe that patches sublime.status_message after the
import, or a host that swaps a function, reaches the code through this module
too.
"""
import functools
import uuid

import sublime as _sublime

#: Which generation this is. A mark written into Sublime's own state (a view
#: setting) names it, so a later generation can tell its own from a dead
#: one's; a fresh import is a fresh token.
GENERATION = uuid.uuid4().hex
#: Set when this generation stops, never cleared: its late callbacks do
#: nothing from then on.
retired = False


def __getattr__(name):
    return getattr(_sublime, name)


def _live(callback):
    """`callback`, run only while this generation is not retired. It keeps
    the callback's name, so whatever reads a queued callback reads it."""
    if not callable(callback):
        return callback

    @functools.wraps(callback)
    def run(*args):
        if not retired:
            return callback(*args)
    return run


def set_timeout(callback, delay=0):
    _sublime.set_timeout(_live(callback), delay)


def set_timeout_async(callback, delay=0):
    _sublime.set_timeout_async(_live(callback), delay)


def show_input_panel(window, caption, initial_text, on_done, on_change,
                     on_cancel, keep_text=False):
    """window.show_input_panel, its three callbacks wrapped. With
    `keep_text`, the text typed is recorded as it changes whatever the
    generation's state (what was typed after the stop is his too); only
    on_change's own action is gated."""
    typed = [initial_text]
    if keep_text:
        changed = _live(on_change)

        def on_change(text):
            typed[0] = text
            if changed is not None:
                changed(text)
    else:
        on_change = _live(on_change)
    return window.show_input_panel(caption, initial_text, _live(on_done),
                                   on_change, _live(on_cancel))


def show_quick_panel(window, items, *args, **kwargs):
    """window.show_quick_panel, with the arguments it was given and every
    callable among them wrapped: on_select, and on_highlight, which runs
    the code too (a preview moves the page)."""
    return window.show_quick_panel(
        items, *[_live(a) for a in args],
        **{k: _live(a) for k, a in kwargs.items()})

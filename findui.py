"""PdfPane's find UI: one native input line, and Sublime's panel as an option.

`find_ui` chooses:

  "prompt"  a native one-line input (the default)
  "native"  Sublime's own find panel

Four shapes were built to get here, and the three that were discarded are
worth keeping in writing, because each was discarded for a different reason
and only one of them was a matter of taste.

1. **Sublime's find panel, adopted.** Its keys can be answered and are:
   enter, shift+enter, f3 and shift+f3 all reach PdfPane over a PDF tab, and
   the regex, case and whole-word toggles are honoured. Its BUTTONS cannot
   be answered at all -- Find, Find Next, Find All and the option toggles
   dispatch NO command when clicked, nothing prints under
   sublime.log_commands, so nothing in any package can ever hear them. And
   nothing in the API reaches panel chrome to hide or grey a control, so
   they cannot be taken away either. A panel of dead buttons is worse than
   no panel. It stays available as "native" for anyone who works from the
   keyboard.

2. **An output panel of ours, carrying minihtml controls.** Possible: four
   things had to be true and section 14 of the self-check measured all four
   -- a panel view accepts a phantom, gives a LAYOUT_BLOCK one room,
   delivers a press on an <a> inside it, and stays open under the press.
   Rejected on sight all the same: "a Terminal feeling inside a GUI". It is
   a text buffer with a caret in it.

3. **The same, wearing Sublime's own Widget.sublime-settings and using
   create_io_panel (4200) for a real input box.** The input field was right.
   The panel half below it was not.

So: the input field alone. show_input_panel is the native one-line widget --
the same one Go to Line uses -- it has been in the API since ST3, and there
is nothing of ours in it to look wrong.

What goes with the panel is the clickable previous/next, and there is
nowhere left to put them: the API has no button anywhere, and minihtml needs
a surface. What replaces them is the keyboard, which is where find-next has
always lived.

**The rule this cost four attempts to learn: a measurement can say a UI is
possible and never that it is right.** Build what the platform makes native,
and treat a control surface of your own as the fallback rather than the goal.
"""

import sublime

from . import pdftext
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


def forget_view(view):
    """A PdfPane tab is going away; take its prompt with it."""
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


# A ring of what the find plumbing actually did, for
# "PdfPane: Find diagnostics". Every round of "it still does not work" has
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


# "bar" is kept as a spelling of "prompt": it named the output panel that
# was built and then removed, and someone may have it in their settings.
MODES = ("prompt", "native", "bar")


def mode():
    chosen = V.settings().get("find_ui", "prompt")
    if chosen == "bar":
        return "prompt"
    return chosen if chosen in MODES else "prompt"


# ------------------------------------------------------------------ native
#
# Sublime's own panel, adopted. Everything it does funnels through a handful
# of commands -- its Enter, its shift+Enter and its arrow buttons all run
# find_next and find_prev -- so intercepting those is the whole of driving
# it, and intercepting the rest is the whole of saying what it cannot do.

# The PdfPane tab each window was last looking at, so the find panel knows
# what it is searching. Read from a listener rather than from
# window.active_view(), which is the find WIDGET while the panel has focus.
_ACTIVE = {}

# Coalesced like the bar's, and for the same measured reason.
_TYPED = {}

# The find panel's input view, per window. Kept rather than looked up:
# window.views() does not list widgets, so there is no way to find it again
# once it has been activated -- and it is the only place the query lives.
_FOCUS = {}             # window id -> "widget" | "tab" | "other"
_WIDGETS = {}


def note_active(view):
    """Called for every view that becomes active, widgets included."""
    window = view.window()
    if window is None:
        return
    if is_find_widget(view):
        _WIDGETS[window.id()] = view
        _FOCUS[window.id()] = "widget"
        trace("activated: the find widget (element=%r)"
              % (view.element() if hasattr(view, "element") else "?"))
        return
    if view.settings().get("is_widget"):
        _FOCUS[window.id()] = "other"
        # Named, not just counted. "some other widget" was the line in the
        # first real trace that could not be told apart from the find panel
        # failing to be recognised, and that ambiguity cost a round.
        trace("activated: widget %r, ignored"
              % (getattr(view, "element", lambda: None)() or "unnamed"))
        return                              # some other panel; changes nothing
    is_ours = V.for_view(view) is not None
    _FOCUS[window.id()] = "tab"
    _ACTIVE[window.id()] = view.id() if is_ours else None
    # getattr, because this is a diagnostic and a diagnostic that raises is
    # worse than no diagnostic. Not every view answers every accessor.
    name = getattr(view, "file_name", lambda: None)() or "an untitled view"
    trace("activated: %s -> target is %s"
          % (name, "this tab" if is_ours else "nothing"))


def find_widget(window):
    widget = _WIDGETS.get(window.id()) if window is not None else None
    return widget if widget is not None and widget.is_valid() else None


def forget_window(window):
    if window is not None:
        _ACTIVE.pop(window.id(), None)
        _TYPED.pop(window.id(), None)
        _WIDGETS.pop(window.id(), None)
        _FOCUS.pop(window.id(), None)
        _TOGGLES.pop(window.id(), None)


def target_of(window):
    """The PdfPane tab this window's find panel belongs to, or None."""
    if window is None:
        return None
    view_id = _ACTIVE.get(window.id())
    if view_id is None:
        return None
    for view in window.views():
        if view.id() == view_id:
            return view if V.for_view(view) is not None else None
    return None


def viewer_of(window):
    view = target_of(window)
    return V.for_view(view) if view is not None else None


def is_find_widget(view):
    """The find panel's own input, however this build spells it.

    element() is ST4 (4050+) and is what Sublime's own history_list.py uses
    to recognise these; the settings fallback is for anything older, where
    the worst case is that incremental search does not run.
    """
    element = getattr(view, "element", None)
    if element is not None:
        return element() in ("find:input", "incremental_find:input")
    return bool(view.settings().get("is_widget"))


def widget_query(view):
    return view.substr(sublime.Region(0, view.size())).split("\n", 1)[0]


# The find panel's toggles.
#
# They are NOT settings. Reading them out of the widget's or the window's
# settings was a guess, and it was measured wrong: "PdfPane: Find options"
# came back with "nothing that looks like a find flag" on both objects with
# the toggles on. Nothing in sublime.py reports them either -- the strings
# case_sensitive, whole_word, preserve_case and in_selection appear zero
# times in the whole module.
#
# They are COMMANDS. Sublime's own keymap binds alt+r, alt+c, alt+w and
# alt+a to toggle_regex / toggle_case_sensitive / toggle_whole_word /
# toggle_preserve_case under a find-panel context, and the buttons run the
# same commands. So the state is tracked by watching those go past, which
# is the only route that exists.
#
# The one thing that cannot be recovered is the state a panel OPENS with:
# Sublime remembers the toggles across sessions and will not say what it
# remembered. So tracking starts from off and can be out of step until each
# toggle has been pressed once -- which is why flipping one says out loud
# what PdfPane now believes.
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

_TOGGLES = {}                           # window id -> {flag: bool}

def note_toggle(window, command_name):
    """A find-panel toggle went past. Returns a message, or "".

    Called from the command hook and deliberately not replacing anything:
    the toggle must still happen, this only watches it happen.
    """
    if window is None:
        return ""
    if command_name in _TOGGLE_IGNORED:
        return "PdfPane: ignoring %s" % _TOGGLE_IGNORED[command_name]
    flag = _TOGGLE_COMMANDS.get(command_name)
    if flag is None:
        return ""
    state = _TOGGLES.setdefault(window.id(), {})
    state[flag] = not state.get(flag, False)
    trace("toggle %s -> %s" % (flag, state[flag]))
    return "PdfPane: %s %s" % (
        {"regex": "regular expressions", "case": "case sensitivity",
         "whole_word": "whole word"}[flag],
        "ON" if state[flag] else "off")


def panel_flags(window):
    """The search modes for this window. Tracked, and only tracked.

    There used to be a fallback that read the flags out of the widget's and
    the window's settings. It never returned anything -- the sweep proved
    the toggles are commands, not settings -- and then it did: something on
    the window answered `regex` truthy, so the prompt opened saying [regex]
    before anything had been pressed, and alt+r could not clear it, because
    toggle() flips the TRACKED value and the tracked value was never the
    one being read. A fallback that can only be wrong is worse than none.
    """
    if window is None:
        return pdftext.PLAIN
    tracked = _TOGGLES.get(window.id(), {})
    return pdftext.Flags(regex=bool(tracked.get("regex")),
                         case=bool(tracked.get("case")),
                         whole_word=bool(tracked.get("whole_word")))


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
    steps = [t for t in TRACE if t.startswith("step")]
    pre = [t for t in TRACE if t.startswith("pre ")]
    post = [t for t in TRACE if t.startswith("post ")]
    lines = ["PdfPane: find diagnostics",
             "  mode                 %s" % mode(),
             "  a PdfPane tab behind %s" % (viewer_of(window) is not None),
             "  the find widget seen %s" % (find_widget(window) is not None),
             "",
             "  Did the key binding fire?              %s"
             % ("YES, %d time(s)" % len(asked) if asked else
                "NO -- the binding was never even considered"),
             "  Did it reach the PDF's search?         %s"
             % ("YES, %d time(s)" % len(steps) if steps else "NO"),
             "  Did the command hooks see find_next?   %s"
             % ("YES, %d time(s)" % len(pre) if pre else "NO"),
             "  Did it run anyway, after the hook?     %s"
             % ("YES, %d time(s)" % len(post) if post else "NO"),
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
             "    hooks saw it, post saw it    -> the replacement did not",
             "                                    take, as with `save`.",
             "",
             "  Trace, oldest first:"]
    lines.extend("    %s" % t for t in TRACE[-60:] or ["(nothing recorded)"])
    lines.append("")
    if not asked:
        lines.append("  Because the binding never fired, the next step is")
        lines.append("  Sublime's own logging, which sees what this cannot --")
        lines.append("  every other package's bindings, and your own keymap,")
        lines.append("  which loads last and beats them all:")
        lines.append("")
        lines.append("    1. run \"PdfPane: Log keys and commands for 30")
        lines.append("       seconds\"")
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
    flags = panel_flags(window)
    lines = ["PdfPane: search modes",
             "  regular expressions   %s" % ("ON" if flags.regex else "off"),
             "  case sensitivity      %s" % ("ON" if flags.case else "off"),
             "  whole word            %s"
             % ("ON" if flags.whole_word else "off"),
             "",
             "  These are PdfPane's own, and nothing else can set them.",
             "  In the prompt they are alt+r, alt+c and alt+w, and the",
             "  caption says which are on. In \"native\" mode they are",
             "  tracked by watching Sublime's toggle_regex,",
             "  toggle_case_sensitive and toggle_whole_word commands go",
             "  past -- the only route there is, since nothing in the API",
             "  reports the find panel's state. What that panel OPENS with",
             "  is remembered by Sublime and told to nobody, so press a",
             "  toggle twice there if it is out of step.",
             "",
             "  There used to be a fallback that read these out of the",
             "  window's and the widget's settings. It was removed: it",
             "  never answered, and then it answered WRONG -- something on",
             "  the window said regex, so the prompt opened claiming regex",
             "  before a key was pressed, and alt+r could not clear it."]
    return "\n".join(lines)


def open_native(window):
    # No pre-fill: the panel restores the last query and selects it, which
    # is what every other search in the editor does.
    window.run_command("show_panel", {"panel": "find", "reverse": False})


def widget_typed(view):
    """The find panel's query changed, over a PdfPane tab."""
    window = view.window()
    if window is None or viewer_of(window) is None:
        return
    gen = _TYPED.get(window.id(), 0) + 1
    _TYPED[window.id()] = gen
    text = widget_query(view)
    sublime.set_timeout(lambda: _native_search(window, gen, text), TYPE_MS)


def _native_search(window, gen, text):
    if _TYPED.get(window.id()) != gen:
        return
    viewer = viewer_of(window)
    trace("search %r (viewer=%s)" % (text, viewer is not None))
    if viewer is None:
        return
    sublime.status_message(viewer.start_search(text, panel_flags(window)) or "")


def native_step(window, forward=True):
    """What find_next and find_prev become. Returns False if not ours."""
    viewer = viewer_of(window)
    trace("step %s: viewer=%s widget=%s"
          % ("forward" if forward else "back", viewer is not None,
             find_widget(window) is not None))
    if viewer is None:
        return False
    widget = find_widget(window)
    flags = panel_flags(window)
    if widget is not None:
        text = widget_query(widget)
        live = viewer.search
        if live is None or live.query != text or live.flags != flags:
            # Enter straight after typing, before the coalescing timer --
            # or after a toggle was flipped, which changes the search
            # without changing a character of it.
            _TYPED[window.id()] = _TYPED.get(window.id(), 0) + 1
            message = viewer.start_search(text, flags)
            if message:
                sublime.status_message(message)
            # Walk to the first match rather than stopping at "searching":
            # the reader pressed enter, and enter means go there.
            viewer.step_search(1 if forward else -1)
            return True
    message = viewer.step_search(1 if forward else -1)
    if message:
        sublime.status_message(message)
    return True


def native_count(window):
    """Find All over a PdfPane tab. False if this window has none."""
    viewer = viewer_of(window)
    trace("count all: viewer=%s" % (viewer is not None))
    if viewer is None:
        return False
    widget = find_widget(window)
    flags = panel_flags(window)
    if widget is not None:
        text = widget_query(widget)
        live = viewer.search
        if live is None or live.query != text or live.flags != flags:
            _TYPED[window.id()] = _TYPED.get(window.id(), 0) + 1
            viewer.start_search(text, flags)
    message = viewer.count_all()
    if message:
        sublime.status_message(message)
    return True


def wanted():
    """Is our own prompt the chosen UI?"""
    return mode() == "prompt"

class Prompt:
    """The find UI: one native input line, and nothing else.

    Three shapes were built before this one and each was rejected by the
    only test that counts, which is looking at it:

      - Sublime's find panel, adopted. Its keys can be answered; its
        BUTTONS dispatch no command at all, so Find, Find Next, Find All
        and the option toggles can never be made to work, and nothing in
        the API reaches panel chrome to take them away. A panel of dead
        buttons is worse than no panel.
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

    # Key, flag, and the word for it. One table, so the caption, the
    # legend and the toggle command cannot drift apart.
    # Key, flag, and the short word the label uses. Short because the
    # label is one line and every character of it widens the prompt.
    MODES = (("alt+r", "regex", "regex"),
             ("alt+c", "case", "case"),
             ("alt+w", "whole_word", "word"))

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
        flags = panel_flags(self.window)
        on = [word for _key, flag, word in self.MODES
              if getattr(flags, flag)]
        return "Find in PDF%s  (alt+r/c/w):" % (
            (" [%s]" % ", ".join(on)) if on else "")

    def open(self, view, viewer, text=None):
        self.target_id = view.id()
        self.open_panel = True
        if text is None:
            text = viewer.search.query if viewer.search else ""
        self.release()                  # the mark, off whatever held it
        self.widget = self.window.show_input_panel(
            self.caption(), text, self.done, self.typed, self.cancelled)
        if self.widget is not None:
            settings = self.widget.settings()
            for key, value in self.SETTINGS.items():
                settings.set(key, value)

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
        focus call was written for the ordinary case, where the thing with
        the focus is the WIDGET -- and a widget is not in window.views(),
        which is exactly what tells the two apart. An active view that IS in
        window.views() and is not our tab means the reader chose to be
        somewhere else. Escape means put it back the way it was, not take me
        somewhere.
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
        widget is made and the caption is the only place the mode is
        visible. The query survives; the reader sees the label change.
        """
        state = _TOGGLES.setdefault(self.window.id(), {})
        state[flag] = not state.get(flag, False)
        sublime.status_message("PdfPane: %s %s"
                               % (self.NAMES[flag],
                                  "ON" if state[flag] else "off"))
        viewer = self.viewer()
        view = self.target()
        text = self.text()
        if viewer is None or view is None:
            return
        self.open(view, viewer, text)
        # And the search itself: a mode change is a different question
        # about the same words.
        self.gen += 1
        message = viewer.start_search(text, panel_flags(self.window))
        if message:
            sublime.status_message(message)

    # -- the tab it belongs to --------------------------------------------

    def target(self):
        for view in self.window.views():
            if view.id() == self.target_id:
                return view
        return None

    def viewer(self):
        view = self.target()
        return V.for_view(view) if view is not None else None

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
        message = viewer.start_search(text, panel_flags(self.window))
        if message:
            sublime.status_message(message)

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
        flags = panel_flags(self.window)
        live = viewer.search
        if live is None or live.query != text or live.flags != flags:
            self.gen += 1                   # any coalesced search is moot
            message = viewer.start_search(text, flags)
            if message:
                sublime.status_message(message)
        message = viewer.step_search(1 if forward else -1)
        if message:
            sublime.status_message(message)
        return True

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
        flags = panel_flags(self.window)
        if live is None or live.query != text or live.flags != flags:
            viewer.start_search(text, flags)
        message = viewer.step_search(1)
        if message:
            sublime.status_message(message)
        self.hand_focus_back()

    def cancelled(self):
        """on_cancel: escape. Dismisses the prompt AND clears the bands.

        The first version left them up, on the reasoning that f3 could still
        walk them. That is not what escape means to anyone: it means put it
        back the way it was.
        """
        self.open_panel = False
        self.gen += 1
        self.release()
        viewer = self.viewer()
        if viewer is not None:
            viewer.clear_search()
        self.hand_focus_back()

    def reopen(self):
        """ctrl+f while the prompt is already up.

        Without this, ctrl+f in the prompt opens SUBLIME's find panel: our
        binding for it is gated on setting.pdf_pane, which is a setting of
        the PDF TAB, and the focused view is the widget. Re-showing selects
        the query, which is what ctrl+f does everywhere else in the editor.
        """
        viewer = self.viewer()
        view = self.target()
        if viewer is None or view is None:
            return False
        self.open(view, viewer, self.text())
        return True

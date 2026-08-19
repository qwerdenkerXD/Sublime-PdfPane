"""PdfPane's find UI, in three shapes, because only a person can pick one.

`find_ui` chooses:

  "native"  Sublime's own find panel, adopted (the default)
  "bar"     a panel of ours carrying its own controls
  "prompt"  the plain one-line input

The history is the argument for keeping all three. Sublime's find panel
cannot be adapted -- its Find All, In Selection, regex and whole-word
controls mean nothing over a buffer holding one line per page, and no API
reaches panel chrome to hide, grey or relabel any of them. So a bar was
built instead, on four things section 14 of the self-check measured in the
editor on 2026-08-19 (Windows, build 4200), none of them derivable:

  1. a panel view accepts a phantom;
  2. the panel gives a LAYOUT_BLOCK phantom room to draw;
  3. a press on an <a> inside it is delivered to on_navigate;
  4. the panel stays open under the press, and the caret stays where it was.

The fourth follows from the M4 fact that a press landing on a phantom
reaches neither a mousemap nor Sublime's own focus handling. All four held --
and the bar was still rejected, in his words, as "a Terminal feeling inside
a GUI". It is a text buffer with a caret in it, and no amount of styling
changes that.

So "native" is the default: the editor's own panel looks right because it is
right, and its buttons are Sublime's, which makes them platform-independent
in a way our own glyphs were not. What we cannot do, we intercept and say
so, which is the closest thing to disabling a button that exists here.

The other two stay because this is a judgement about how something feels,
made on one machine, and a setting is cheaper than being wrong.
"""

import sublime

from . import overlay
from . import pdftext
from . import viewer as V
from .renderer import glyph_png

PANEL = "pdfpane_find"
SHOW = "output.%s" % PANEL

# Per window, because the panel is. {window id: FindBar}
_BARS = {}

# Keystrokes coalesce into one search. Every keystroke starting a search
# would queue an XML fetch per candidate page, and the measured cost of one
# is 0.117 s -- so a five-letter word typed at speed is five searches racing
# and four of them wasted.
TYPE_MS = 180

# The controls, in the order they are drawn. Only what the viewer can
# actually do: there is no case toggle because fold() lowercases
# unconditionally, no regex because search_page matches literally, and no
# "find all" because a total means reading the text of every page that might
# match -- which for a common word is the whole document.
#
# The shapes themselves live in overlay.py, which is where markup that has
# to be testable goes -- tests/ may not import this module, because it
# imports sublime.
_CONTROLS = (
    ("prev", "previous match (shift+enter)"),
    ("next", "next match (enter)"),
    ("close", "close (escape)"),
)

GLYPH_PX = 11


def bar_for(window, create=False):
    if window is None:
        return None
    bar = _BARS.get(window.id())
    if bar is None and create:
        bar = _BARS[window.id()] = FindBar(window)
    return bar


def close_for(window):
    bar = _BARS.pop(window.id(), None) if window is not None else None
    if bar is not None:
        bar.close()


def forget_view(view):
    """A PdfPane tab is going away; take its bar with it."""
    for bar in list(_BARS.values()):
        if bar.target_id == view.id():
            bar.close()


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


MODES = ("native", "bar", "prompt")


def mode():
    chosen = V.settings().get("find_ui", "bar")
    return chosen if chosen in MODES else "bar"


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
_WIDGETS = {}


def note_active(view):
    """Called for every view that becomes active, widgets included."""
    window = view.window()
    if window is None:
        return
    if is_find_widget(view):
        _WIDGETS[window.id()] = view
        trace("activated: the find widget (element=%r)"
              % (view.element() if hasattr(view, "element") else "?"))
        return
    if view.settings().get("is_widget"):
        # Named, not just counted. "some other widget" was the line in the
        # first real trace that could not be told apart from the find panel
        # failing to be recognised, and that ambiguity cost a round.
        trace("activated: widget %r, ignored"
              % (getattr(view, "element", lambda: None)() or "unnamed"))
        return                              # some other panel; changes nothing
    is_ours = V.for_view(view) is not None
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

# The settings names the first attempt looked under. Kept only so the
# options report can show that they are still empty wherever anyone looks.
_FLAG_KEYS = {
    "regex": ("regex", "find_regex", "search_regex"),
    "case": ("case_sensitive", "find_case_sensitive"),
    "whole_word": ("whole_word", "find_whole_word"),
}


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

# Read but not honoured, and they have to say so: a control that silently
# does nothing is the failure this whole milestone is about.
_FLAGS_IGNORED = {
    "in_selection": "In Selection -- there is no text selection in a PDF",
    "preserve_case": "Preserve Case, which belongs to replace",
}

# Said once per panel, not once per keystroke.
_TOLD = set()


def _flag(objects, names):
    for obj in objects:
        if obj is None:
            continue
        for name in names:
            value = obj.get(name)
            if value is not None:
                return bool(value)
    return False


def flag_sources(window):
    """The settings objects a find flag might live on, nearest first."""
    widget = find_widget(window)
    out = []
    if widget is not None:
        out.append(widget.settings())
    if window is not None:
        out.append(window.settings())
    return out


def panel_flags(window):
    """What the panel's toggles are, as far as anything here can know.

    Tracked state first, because it is the only thing measured. The
    settings lookup stays underneath it as a pure fallback: it has never
    returned anything, and if a future build ever does put the flags in a
    settings object this will start working without being touched.
    """
    if window is None:
        return pdftext.PLAIN
    tracked = _TOGGLES.get(window.id(), {})
    objects = flag_sources(window)
    return pdftext.Flags(
        regex=tracked.get("regex", _flag(objects, _FLAG_KEYS["regex"])),
        case=tracked.get("case", _flag(objects, _FLAG_KEYS["case"])),
        whole_word=tracked.get(
            "whole_word", _flag(objects, _FLAG_KEYS["whole_word"])))


def watching(window):
    """Is a find panel open over one of our tabs right now?

    The gate on tracing commands: every command in the editor is offered to
    the listener, and tracing all of them would be a ring full of noise by
    the time anyone read it.
    """
    return find_widget(window) is not None and viewer_of(window) is not None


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
    """Everything on both settings objects that could be a find flag."""
    interesting = ("regex", "case", "word", "wrap", "selection", "preserve",
                   "highlight", "find", "search")
    lines = ["PdfPane: find options"]
    for label, obj in zip(("find widget", "window"), flag_sources(window)):
        lines.append("  %s:" % label)
        found = False
        for key in sorted(set(sum(_FLAG_KEYS.values(), ()))
                          | set(_FLAGS_IGNORED)
                          | {"wrap", "highlight", "show_context",
                             "preserve_case", "in_selection"}):
            value = obj.get(key)
            if value is not None:
                lines.append("    %-22s %r" % (key, value))
                found = True
        if not found:
            lines.append("    (nothing that looks like a find flag)")
    lines.append("  tracked from toggle commands: %r"
                 % (_TOGGLES.get(window.id() if window else 0, {}),))
    lines.append("  resolved: %r" % (panel_flags(window),))
    lines.append("")
    lines.append("  The settings lookup above is expected to be empty: the")
    lines.append("  toggles are commands, not settings, and nothing in the")
    lines.append("  API reports them. The tracked line is the real one, and")
    lines.append("  it fills in as each toggle is pressed -- what a panel")
    lines.append("  OPENS with is remembered by Sublime and never told to")
    lines.append("  anyone, so press a toggle twice if it is out of step.")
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
    """Is our own bar the chosen UI?"""
    return mode() == "bar"


class FindBar:

    def __init__(self, window):
        self.window = window
        self.panel = None               # what you type in
        self.canvas = None              # what the controls are drawn on
        self.phantoms = None
        self.target_id = None
        self.status = ""
        self.gen = 0

    # -- lifecycle ---------------------------------------------------------

    # Exactly what Sublime applies to its own widget views, copied from
    # Default.sublime-package -> Widget.sublime-settings. `is_widget` is the
    # one that matters: it is how a theme knows to draw an input field
    # rather than a slab of editor, and drawing a slab of editor is what
    # made the first version of this bar read as "a Terminal feeling inside
    # a GUI".
    WIDGET_SETTINGS = {
        "rulers": [], "translate_tabs_to_spaces": False, "gutter": False,
        "margin": 1, "syntax": "Packages/Text/Plain text.tmLanguage",
        "is_widget": True, "word_wrap": False, "auto_match_enabled": False,
        "scroll_past_end": False, "draw_indent_guides": False,
        "draw_centered": False, "auto_complete": False,
        "match_selection": False, "mini_diff": False,
        "highlight_line": False, "line_numbers": False,
        "draw_white_space": "none", "spell_check": False,
    }

    def open(self, view, viewer):
        self.target_id = view.id()
        # create_io_panel gives an output panel WITH a real input box and
        # hands back both views -- which is the shape this wants and the
        # reason it exists. Build 4200; the package floor is 4107, so the
        # output panel below is the fallback and not a lesser thing, only a
        # less native-looking one.
        make_io = getattr(self.window, "create_io_panel", None)
        panel = None
        if make_io is not None:
            try:
                out, panel = make_io(PANEL, self.entered, unlisted=True)
                self.canvas = out
            except Exception as e:
                # Present but unhappy is a case getattr cannot see, and a
                # find bar that raises is worse than one that looks less
                # native. Fall through to the panel that has always worked.
                print("PdfPane: create_io_panel failed (%s), using an "
                      "output panel" % e)
                panel = None
        if panel is None:
            panel = self.window.create_output_panel(PANEL, unlisted=True)
            self.canvas = panel
        self.panel = panel
        for target in {id(panel): panel, id(self.canvas): self.canvas}.values():
            s = target.settings()
            for key, value in self.WIDGET_SETTINGS.items():
                s.set(key, value)
            # The context every key binding of the bar hangs on. Sublime
            # picks a binding by the FOCUSED view's settings, and that is
            # the panel, not the PDF tab -- so setting.pdf_pane would not
            # match and enter would put a newline in the query.
            s.set("pdf_pane_find_panel", True)
        panel.set_read_only(False)

        previous = viewer.search.query if viewer.search else ""
        panel.run_command("pdf_pane_replace", {"text": previous})
        self.window.run_command("show_panel", {"panel": SHOW})
        self.window.focus_view(panel)
        panel.sel().clear()
        panel.sel().add(sublime.Region(0, panel.size()))
        self.status = viewer.view.get_status("pdfpane_find")
        # Every later status line -- "searching page 12...", "no matches",
        # the one the walk writes when it lands -- arrives asynchronously,
        # long after the keystroke. Without this the bar would show the
        # answer to the previous question.
        viewer.status_sink = self.refresh
        self.draw()

    def entered(self, text):
        """Enter in an io panel's input box. An API contract, not a binding.

        The one route to enter that cannot be outranked by anything: it is
        a callback create_io_panel was given, not a key binding competing
        with Sublime's own.
        """
        self.step(True)

    def close(self):
        _BARS.pop(self.window.id(), None)
        viewer = self.viewer()
        if viewer is not None and viewer.status_sink == self.refresh:
            viewer.status_sink = None
        self.phantoms = None                # its phantoms go with it
        self.canvas = None
        if self.window.active_panel() == SHOW:
            self.window.run_command("hide_panel", {"panel": SHOW})
        self.window.destroy_output_panel(PANEL)
        self.panel = None
        target = self.target()
        if target is not None:
            self.window.focus_view(target)

    def is_open(self):
        return (self.panel is not None and self.panel.is_valid()
                and self.window.active_panel() == SHOW)

    # -- the tab it belongs to --------------------------------------------

    def target(self):
        for view in self.window.views():
            if view.id() == self.target_id:
                return view
        return None

    def viewer(self):
        view = self.target()
        return V.for_view(view) if view is not None else None

    # -- the query ---------------------------------------------------------

    def query(self):
        if self.panel is None or not self.panel.is_valid():
            return ""
        # One line, whatever arrives. A paste can carry newlines and the
        # panel is a real buffer, so it would happily hold them.
        text = self.panel.substr(sublime.Region(0, self.panel.size()))
        return text.split("\n", 1)[0]

    def typed(self):
        """The panel changed. Coalesce, then search."""
        self.gen += 1
        gen = self.gen
        sublime.set_timeout(lambda: self._search(gen), TYPE_MS)

    def _search(self, gen):
        if gen != self.gen or not self.is_open():
            return
        viewer = self.viewer()
        if viewer is None:
            return self.close()
        text = self.query()
        whole = self.panel.substr(sublime.Region(0, self.panel.size()))
        if whole != text:                   # a pasted newline, taken back out
            self.panel.run_command("pdf_pane_replace", {"text": text})
        self.refresh(viewer.start_search(text))

    def step(self, forward=True):
        viewer = self.viewer()
        if viewer is None:
            return self.close()
        if viewer.search is None or viewer.search.query != self.query():
            # Enter before the coalescing timer fired, which is what happens
            # to anyone who types and presses enter in one motion.
            self.gen += 1
            return self.refresh(viewer.start_search(self.query()))
        self.refresh(viewer.step_search(1 if forward else -1))

    # -- drawing -----------------------------------------------------------

    def refresh(self, status=None):
        if status is not None:
            self.status = status
        if self.is_open():
            self.draw()

    def pressed(self, href):
        what = href.split("/")[-1]
        if what == "next":
            self.step(True)
        elif what == "prev":
            self.step(False)
        elif what == "close":
            viewer = self.viewer()
            if viewer is not None:
                viewer.clear_search()
            self.close()

    def draw(self):
        canvas = self.canvas
        if canvas is None or not canvas.is_valid():
            return
        if self.phantoms is None:
            self.phantoms = sublime.PhantomSet(canvas, "pdfpane_findbar")
        end = canvas.size()
        self.phantoms.update([sublime.Phantom(
            sublime.Region(end, end), self.html(), sublime.LAYOUT_BLOCK,
            self.pressed)])

    def ink(self):
        """The control colour, from the colour scheme rather than chosen.

        His standard for anything this package draws: it has to look like it
        belongs to the window it is in.
        """
        style = self.canvas.style() if self.canvas is not None else {}
        text = style.get("foreground") or "#c0c5ce"
        return _rgb(text) + (255,)

    def html(self):
        ink = self.ink()
        style = ("padding:0 7px; text-decoration:none; cursor:default;")
        controls = "".join(
            '<a href="pdfpane:findbar/%s" title="%s" style="%s">'
            '<img src="%s" width="%d" height="%d"></a>'
            % (name, title, style, glyph_png(overlay.CONTROL_SHAPES[name], ink),
               GLYPH_PX, GLYPH_PX)
            for name, title in _CONTROLS)
        status = self.status or "Find in PDF -- enter for the next match"
        return ('<body id="pdfpane" style="margin:0; padding:0;">'
                '<div style="padding:2px 4px;">%s<span style="padding-left:'
                '10px;">%s</span></div></body>'
                % (controls, _escape(status)))


def _rgb(text, fallback=(192, 197, 206)):
    """"#rrggbb" or "#rgb" -> (r, g, b). view.style() gives the first."""
    value = (text or "").strip().lstrip("#")
    try:
        if len(value) == 3:
            return tuple(int(c * 2, 16) for c in value)
        if len(value) >= 6:
            return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        pass
    return fallback


def _escape(text):
    return (text.replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))

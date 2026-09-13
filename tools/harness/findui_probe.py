"""Both find UIs: Sublime's panel driven, and our own bar.

The native half first, because it is the default. Its whole mechanism is
interception -- find_next and find_prev become ours, everything else the
panel can start becomes a sentence saying why it cannot -- and the tab it
belongs to is found through a listener rather than window.active_view(),
which is the find WIDGET while the panel has focus. Three places to get
wrong, none of them reachable from tests/.

Then the bar: does typing search, does a control press walk, does close
put everything back?

None of it is reachable from tests/ -- the bar is a panel, a phantom and an
event listener -- and none of it is reachable by reading either: the bar
holds a coalescing timer, a reference to a Viewer that can go away under it,
and a status callback the Viewer calls from wherever the search happens to
be. Those are the three things that have gone wrong in this package before.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 findbar_probe.py
"""
import os, re, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import PdfPane.viewer as V
import PdfPane.findui as F
import PdfPane.pdfpane as P
from PdfPane.layout import Layout
from PdfPane.renderer import detect_backend

REPO = os.path.realpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "PdfPane"))
PDF = os.path.join(REPO, "tests", "fixtures", "synctex", "main.pdf")
FAIL = []
def check(label, ok, detail=""):
    print("%-56s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok: FAIL.append(label)


class FakeSel(list):
    def clear(self): del self[:]
    def add(self, r): self.append(r)


class FakeView:
    _next = [1]

    def line_height(self): return 18.0      # what round 18 measured at
    def __init__(self, window=None, text=""):
        self._id = FakeView._next[0]; FakeView._next[0] += 1
        self._s = sublime._Settings()
        self._text = text
        self._status = {}
        self._win = window
        self._sel = FakeSel()
        self.y = 0.0
    def id(self): return self._id
    def is_valid(self): return True
    def window(self): return self._win
    def settings(self): return self._s
    def size(self): return len(self._text)
    def substr(self, region): return self._text[region.a:region.b]
    def sel(self): return self._sel
    def set_read_only(self, ro): pass
    def assign_syntax(self, s): pass
    def set_status(self, k, v): self._status[k] = v
    def get_status(self, k): return self._status.get(k, "")
    def erase_status(self, k): self._status.pop(k, None)
    def viewport_position(self): return (0.0, self.y)
    def viewport_extent(self): return (900.0, 700.0)
    def layout_extent(self): return (900.0, 9000.0)
    def set_viewport_position(self, p, a): self.y = p[1]
    def text_point(self, r, c): return r
    def style(self): return {"background": "#303841"}
    def run_command(self, name, args=None):
        if name == "pdf_pane_replace":
            self._text = args["text"]
    def type(self, text):
        """What a keystroke does: change the buffer, then on_modified."""
        self._text = text
        bar = F.bar_for(self._win)
        if bar is not None:
            bar.typed()


class FakeWindow:
    def __init__(self):
        self._views = []
        self._panels = {}
        self._shown = None
        self.focused = None
        self._settings = sublime._Settings()
    def id(self): return 3
    def views(self): return list(self._views)
    def focus_view(self, v): self.focused = v
    def active_panel(self): return self._shown
    def create_output_panel(self, name, unlisted=False):
        panel = self._panels.get(name)
        if panel is None:
            panel = self._panels[name] = FakeView(self)
        return panel
    on_input = None
    def create_io_panel(self, name, on_input, unlisted=False):
        # Build 4200 only. A build without it does not have the attribute
        # at all, which is what `io_panels = False` stands in for -- the
        # probe deletes the method rather than raising from it.
        out = self._panels.setdefault(name, FakeView(self))
        inp = self._panels.setdefault(name + ":input", FakeView(self))
        self.on_input = on_input
        return out, inp
    def destroy_output_panel(self, name):
        self._panels.pop(name, None)
    def show_input_panel(self, *a): return FakeView(self)
    def settings(self): return self._settings
    def active_view(self):
        # The widget while a panel has focus, exactly as the real one does.
        # This is why findui tracks the tab through a listener instead.
        return self.focused if self.focused is not None else (
            self._views[-1] if self._views else None)
    def run_command(self, name, args=None):
        if name == "show_panel":
            self._shown = args["panel"]
        elif name == "hide_panel":
            self._shown = None


backend = detect_backend("mupdf")
window = FakeWindow()
sublime._windows.append(window)
view = FakeView(window)
window._views.append(view)
v = V.Viewer(view, PDF, backend)
V.VIEWERS[view.id()] = v
v.start()
for _ in range(60):
    sublime.drain()
    if v.layout: break
    time.sleep(0.05)
check("the document is open", v.layout is not None and v.n_pages() > 0,
      "%s pages" % v.n_pages())

# ======================================================================
# native: Sublime's own panel, adopted
# ======================================================================
settings = sublime.load_settings("PdfPane.sublime-settings")
check("the prompt is the shipped default -- Sublime's panel has buttons "
      "that dispatch nothing",
      (settings.pop("find_ui", None), F.mode())[1] == "prompt")
settings["find_ui"] = "native"


class FakeWidget(FakeView):
    """The find panel's input. Not in window.views(), like the real one."""
    def element(self): return "find:input"


class FakeWindowSettings(sublime._Settings):
    pass


listener = P.PdfPaneListener()

# The tab is what a find panel opened now would search...
listener.on_activated(view)
check("the tab a find panel would belong to is remembered",
      F.target_of(window) is view)
# ...and it stays that, once the widget takes the focus.
widget = FakeWidget(window)
listener.on_activated(widget)
check("and stays remembered when the widget takes the focus",
      F.target_of(window) is view and F.find_widget(window) is widget)

native = []
real_start = v.start_search
real_step = v.step_search


class FakeSession:
    def __init__(self, query, flags=None):
        import PdfPane.pdftext as _T
        self.query = query
        self.flags = flags or _T.PLAIN


def fake_start(query, flags=None):
    # The session too, not just the record: native_step decides between
    # searching and stepping by comparing the live query with the typed
    # one, so a stub that never advances the state would make every enter
    # look like a first enter.
    native.append(("search", query, flags))
    v.search = FakeSession(query, flags)
    return ""


v.start_search = fake_start
v.step_search = lambda d: native.append(("step", d)) or ""

widget._text = "Gr"
listener.on_modified(widget)
widget._text = "Größe"
listener.on_modified(widget)
sublime.drain()
check("typing in Sublime's panel does not search on every keystroke",
      not native, "%r" % (native,))
sublime.drain_delayed(); sublime.drain()
check("and coalesces into one search of the PDF",
      len(native) == 1 and native[0][:2] == ("search", "Größe"),
      "%r" % (native,))

del native[:]
check("find_next over a PdfPane tab becomes ours",
      listener.on_window_command(window, "find_next", None)
      == ("pdf_pane_find_step_window", {"forward": True}))
check("and find_prev too",
      listener.on_window_command(window, "find_prev", None)
      == ("pdf_pane_find_step_window", {"forward": False}))
P.PdfPaneFindStepWindowCommand(window).run(forward=True)
check("which walks the matches", native == [("step", 1)], "%r" % (native,))

check("quick-add-next becomes a sentence instead of a selection",
      (listener.on_window_command(window, "find_under_expand", None) or
       ("", {}))[0] == "pdf_pane_find_unsupported_window")

# The gate: a window whose active tab is NOT a PDF must be left alone, or
# ctrl+f in a .tex would stop working.
other = FakeView(window)
window._views.append(other)
listener.on_activated(other)
check("an ordinary tab's find panel is left alone",
      listener.on_window_command(window, "find_next", None) is None
      and listener.on_window_command(window, "find_all", None) is None)
listener.on_activated(view)

del native[:]
widget._text = "other"
F.native_step(window, True)
check("enter before the timer searches for what was typed",
      native and native[0][:2] == ("search", "other"), "%r" % (native,))
check("and goes to the match rather than stopping at the search",
      ("step", 1) in native, "%r" % (native,))

# -- the panel's toggles ------------------------------------------------
import PdfPane.pdftext as T
check("with nothing set, the search is literal and case-insensitive",
      F.panel_flags(window) == T.Flags(), "%r" % (F.panel_flags(window),))
# A settings fallback used to sit under this. It never answered in the
# editor -- the toggles are COMMANDS, not settings -- and then it answered
# WRONG: something on the window said `regex`, so the prompt opened claiming
# regex before a key was pressed, and alt+r could not clear it, because
# toggle() flips the TRACKED value and the tracked value was never the one
# being read. A fallback that can only be wrong is worse than none.
widget._s["regex"] = True
window._settings["case_sensitive"] = True
check("a stray setting cannot turn a mode on behind our back",
      F.panel_flags(window) == T.Flags(), "%r" % (F.panel_flags(window),))
widget._s.pop("regex"); window._settings.pop("case_sensitive")

# The route that does work: watching the toggle commands go past.
listener.on_window_command(window, "toggle_regex", None)
check("a toggle command is watched, not swallowed",
      F.panel_flags(window) == T.Flags(regex=True),
      "%r" % (F.panel_flags(window),))
check("and the command itself still runs",
      listener.on_window_command(window, "toggle_regex", None) is None)
check("toggling twice comes back", F.panel_flags(window) == T.Flags(),
      "%r" % (F.panel_flags(window),))
listener.on_window_command(window, "toggle_case_sensitive", None)
listener.on_window_command(window, "toggle_whole_word", None)
check("each toggle is its own flag",
      F.panel_flags(window) == T.Flags(case=True, whole_word=True),
      "%r" % (F.panel_flags(window),))
listener.on_window_command(window, "toggle_case_sensitive", None)
listener.on_window_command(window, "toggle_whole_word", None)

# A toggle changes the search without changing a character of it, so the
# next press has to notice that the FLAGS moved, not just the query.
del native[:]
widget._text = "other"
v.search = FakeSession("other")
F.native_step(window, True)
check("the same query with the same flags only steps",
      native == [("step", 1)], "%r" % (native,))
del native[:]
listener.on_window_command(window, "toggle_regex", None)
F.native_step(window, True)
check("flipping a toggle re-runs the search it changed",
      native and native[0][0] == "search"
      and native[0][2] == T.Flags(regex=True), "%r" % (native,))
listener.on_window_command(window, "toggle_regex", None)

report = F.options_report(window)
check("the modes report says which are on, and which key sets each",
      "regular expressions" in report and "alt+r" in report)

# Find All: the one button whose meaning survives the translation to a PDF.
del native[:]
counted = []
v.count_all = lambda: counted.append(True) or "PdfPane: 3 matches on 2 pages"
taken = listener.on_window_command(window, "find_all", None)
check("find_all is answered, not refused",
      taken == ("pdf_pane_find_all_window", {}), "%r" % (taken,))
P.PdfPaneFindAllWindowCommand(window).run()
check("and it counts", counted == [True], "%r" % (counted,))
check("a window with no PdfPane tab is left alone",
      (listener.on_activated(other) or
       listener.on_window_command(window, "find_all", None)) is None)
listener.on_activated(view)

# The press has to be handed back where it is not ours. The binding is gated
# on Sublime's own two context keys and nothing else, so it fires in every
# window, and a package that swallowed enter in everyone's find panel would
# be a package nobody should install.
listener.on_activated(other)
handed = []
window.run_command = lambda name, args=None, _r=window.run_command: (
    handed.append(name), _r(name, args))[1]
P.PdfPaneFindStepCommand(FakeView(window)).run(None, forward=True)
check("a press in someone else's find panel is handed straight back",
      handed == ["find_next"], "%r" % (handed,))
P.PdfPaneFindStepCommand(FakeView(window)).run(None, forward=False)
check("and backwards too", handed == ["find_next", "find_prev"],
      "%r" % (handed,))
listener.on_activated(view)
del handed[:]
P.PdfPaneFindStepCommand(FakeView(window)).run(None, forward=True)
check("but a press over a PdfPane tab is kept", handed == [],
      "%r" % (handed,))

d = F.diagnostics(window)
check("the diagnostics say whether the binding fired",
      "Did the key binding fire?" in d and "YES" in d.split(
          "Did the key binding fire?")[1][:40], d.splitlines()[5:6])

v.start_search = real_start
v.step_search = real_step
F.forget_window(window)

# ======================================================================
# prompt: one native input line, and nothing else
# ======================================================================
settings["find_ui"] = "prompt"
check("the prompt is the chosen UI", F.mode() == "prompt")
check('and "bar" still spells it, for anyone who set it',
      (settings.__setitem__("find_ui", "bar"), F.mode())[1] == "prompt")
settings["find_ui"] = "prompt"

asked = []
# ONE widget for the window, handed to every show_input_panel -- ours, Go
# to page, Go to line, the side bar's New Name. That is what Sublime does,
# and the first version of this stub made a fresh FakeView per call, which
# is why the probe could not see the bug in section "the mark comes off"
# below: a fixture cleaner than the real thing reports a pass the real
# thing does not earn.
the_widget = FakeView(window)
def fake_input(caption, initial, done, change, cancel):
    the_widget._text = initial
    asked.append((caption, initial, done, change, cancel, the_widget))
    # Sublime focuses the input panel when it opens, so window.active_view()
    # is the WIDGET while the prompt is up -- which is the state
    # hand_focus_back() reads to tell "the panel has the focus" from "the
    # reader has gone to another tab". Without this the stub answered with
    # the last tab in the window and the prompt looked as though the reader
    # had always moved away.
    window.focused = the_widget
    return the_widget
window.show_input_panel = fake_input

del native[:]
v.start_search = fake_start
v.step_search = lambda d: native.append(("step", d)) or ""
prompt = F.bar_for(window, create=True)
prompt.open(view, v)
check("it opens the native input widget and nothing else",
      len(asked) == 1 and asked[0][0].startswith("Find in PDF"),
      "%r" % (asked[0][0] if asked else None,))

caption, initial, done, change, cancel, widget = asked[0]
check("the widget carries the context its keys hang on",
      widget.settings().get("pdf_pane_find_prompt") is True)
check("and no line padding, so it is one line and no taller",
      widget.settings().get("line_padding_top") == 0
      and widget.settings().get("line_padding_bottom") == 0)
change("Gr")
change("Größe")
sublime.drain()
check("typing does not search on every keystroke", not native,
      "%r" % (native,))
sublime.drain_delayed(); sublime.drain()
check("and coalesces into one search",
      len(native) == 1 and native[0][:2] == ("search", "Größe"),
      "%r" % (native,))

# enter is the BINDING, not on_done: the prompt has to stay open while you
# walk, and show_input_panel closes on on_done by contract.
del native[:]
widget._text = "Größe"
stepper = P.PdfPaneFindStepCommand(widget)
stepper.run(None, forward=True)
check("enter walks without searching again", native == [("step", 1)],
      "%r" % (native,))
check("and the prompt is still open", prompt.open_panel is True)
stepper.run(None, forward=False)
check("shift+enter walks back", native == [("step", 1), ("step", -1)],
      "%r" % (native,))

# The modes, which a one-line input has no buttons for.
del native[:]
del asked[:]
P.PdfPaneFindToggleCommand(widget).run(None, flag="regex")
caption = asked[-1][0] if asked else ""
check("alt+r turns regex on and the label says so",
      caption == "Find in PDF [regex]  (alt+r/c/w):", "%r" % (caption,))
# A newline in a show_input_panel caption is NOT honoured -- measured in
# the editor: the label is one line whatever the string holds, so a
# laid-out legend rendered as "Find in PDF:" and a great deal of padding.
check("the label is one line, and short enough not to widen the prompt",
      "\n" not in caption and len(caption) < 50, "%d chars" % len(caption))
check("and nothing is put on the status bar",
      "pdfpane_modes" not in view._status, "%r" % (view._status,))
check("and re-runs the search with it",
      native and native[0][2] == T.Flags(regex=True), "%r" % (native,))
check("the query survives the toggle", asked[-1][1] == "Größe",
      "%r" % (asked[-1][1],))
P.PdfPaneFindToggleCommand(asked[-1][5]).run(None, flag="regex")
check("and toggling back clears it",
      asked[-1][0] == "Find in PDF  (alt+r/c/w):", "%r" % (asked[-1][0],))
widget = asked[-1][5]
done = asked[-1][2]
cancel = asked[-1][4]
change = asked[-1][3]

del native[:]
done("Größe")
check("on_done still answers, for a build where the binding does not",
      ("step", 1) in native, "%r" % (native,))
check("and gives the tab back the focus", window.focused is view)

del native[:]
widget._text = "other"
change("other")
done("other")
check("enter after a change searches for what was typed",
      native and native[0][:2] == ("search", "other") and ("step", 1) in native,
      "%r" % (native,))
sublime.drain_delayed(); sublime.drain()
check("and the coalescing timer does not then run it again",
      len([x for x in native if x[0] == "search"]) == 1, "%r" % (native,))

cleared = []
v.clear_search = lambda: cleared.append(True)
cancel()
check("escape clears the highlights -- it means put it back",
      cleared == [True], "%r" % (cleared,))
check("and gives the tab back the focus", window.focused is view)

# ...but only when the reader has not gone somewhere else meanwhile. The
# prompt stays open across a tab switch, and escape there used to drag them
# back to the PDF.
other = FakeView(window)
window._views.append(other)
del cleared[:]
prompt.open(view, v, "elsewhere")
window.focused = other                          # the reader clicked away
asked[-1][4]()                                  # escape, in the other tab
check("escape in another tab clears the search without stealing the focus",
      cleared == [True] and window.focused is other,
      "focused=%r" % (window.focused is other,))
window._views.remove(other)
window.focused = view

# ctrl+f inside the prompt, which otherwise opens SUBLIME's find panel:
# our ctrl+f is gated on setting.pdf_pane, a setting of the TAB, and the
# focused view is the widget.
del asked[:]
prompt.open(view, v, "again")
P.PdfPaneFindRefocusCommand(prompt.widget).run(None)
check("ctrl+f in the prompt reopens it with the query, not Sublime's panel",
      len(asked) == 2 and asked[-1][1] == "again", "%r" % (asked,))

# ======================================================================
# the mark comes off: one input widget is shared by every panel
# ======================================================================
# From the editor, 2026-08-26: "go to page asks for input, but typing and
# hitting enter then doesn't do something". The prompt's keys hang on a
# SETTING of the input widget, the widget is the window's only one, and a
# prompt that closed without clearing it left Go to page wearing the mark
# -- so enter was taken by pdf_pane_find_step and Go to page never heard
# its own.
del asked[:]
prompt.open(view, v, "marked")
widget = prompt.widget
check("the prompt marks the widget while it is open",
      widget.settings().get("pdf_pane_find_prompt") is True)
check("and the prompt owns it", F.prompt_owning(widget) is prompt)
asked[-1][4]()                                  # escape
check("escape takes the mark off again",
      not widget.settings().get("pdf_pane_find_prompt"),
      "%r" % (widget.settings().get("pdf_pane_find_prompt"),))
check("and nothing owns the widget any more", F.prompt_owning(widget) is None)

# The same widget, now Go to page's. Enter must reach ITS on_done.
del native[:]
went = []
window.show_input_panel("Go to page (1-4):", "1", lambda t: went.append(t),
                        None, None)
the_widget._text = "3"
P.PdfPaneFindStepCommand(the_widget).run(None, forward=True)
check("enter in the next panel is not taken by the find prompt", not native,
      "%r" % (native,))
check("nor is alt+r", (P.PdfPaneFindToggleCommand(the_widget).run(
          None, flag="regex"), len(asked))[1] == len(asked))

# And the net under it, for a mark that outlived its prompt some other way
# -- a plugin reload with the prompt open empties _BARS and leaves it on.
the_widget.settings().set("pdf_pane_find_prompt", True)
check("a mark with no prompt behind it reads as stale",
      F.stale_mark(the_widget) is True)
del native[:]
P.PdfPaneFindStepCommand(the_widget).run(None, forward=True)
check("a stale mark is erased rather than acted on",
      not native and not the_widget.settings().get("pdf_pane_find_prompt"),
      "%r %r" % (native, the_widget.settings().get("pdf_pane_find_prompt")))
the_widget.settings().set("pdf_pane_find_prompt", True)
P.PdfPaneListener().on_activated(the_widget)
check("and activating the widget sweeps it, before any key arrives",
      not the_widget.settings().get("pdf_pane_find_prompt"))

F.forget_view(view)
check("closing the PDF tab forgets the prompt", F.bar_for(window) is None)
check("and takes the mark with it",
      not the_widget.settings().get("pdf_pane_find_prompt"))

print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)

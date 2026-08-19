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
check("the bar is the shipped default -- Sublime's panel has buttons "
      "that dispatch nothing",
      (settings.pop("find_ui", None), F.mode())[1] == "bar")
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
widget._s["regex"] = True
widget._s["case_sensitive"] = True
check("a toggle on the find widget is read",
      F.panel_flags(window) == T.Flags(regex=True, case=True),
      "%r" % (F.panel_flags(window),))
widget._s.pop("regex"); widget._s.pop("case_sensitive")
window._settings["whole_word"] = True
check("and one on the window is read too",
      F.panel_flags(window) == T.Flags(whole_word=True),
      "%r" % (F.panel_flags(window),))
window._settings.pop("whole_word")

# ... but that settings lookup has never returned anything in the editor,
# because the toggles are COMMANDS. This is the route that works.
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
check("the options report names both places it looked",
      "find widget" in report and "window" in report
      and "resolved" in report)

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
# bar: a panel of our own
# ======================================================================
settings["find_ui"] = "bar"
check("the bar is reachable by setting alone", F.mode() == "bar")

# -- opening ------------------------------------------------------------
bar = F.bar_for(window, create=True)
bar.open(view, v)
check("the bar opens as a panel", bar.is_open(), window.active_panel())
check("and takes the focus", window.focused is bar.panel)
check("the panel carries the context its keys hang on",
      bar.panel.settings().get("pdf_pane_find_panel") is True)
check("and the widget settings a theme styles an input field by",
      bar.panel.settings().get("is_widget") is True
      and bar.canvas.settings().get("is_widget") is True)
if hasattr(FakeWindow, "create_io_panel"):
    check("an io panel puts the controls on the OUTPUT half",
          bar.canvas is not bar.panel)
    check("and enter arrives through the callback, not a key binding",
          callable(window.on_input))
else:
    check("without create_io_panel it is one panel, still widget-styled",
          bar.canvas is bar.panel
          and bar.panel.settings().get("is_widget") is True)
hrefs = re.findall(r'href="([^"]+)"', bar.phantoms.phantoms[0].content)
check("its controls are the ones the viewer supports",
      hrefs == ["pdfpane:findbar/prev", "pdfpane:findbar/next",
                "pdfpane:findbar/close"], "%r" % (hrefs,))

# -- typing -------------------------------------------------------------
searches = []
real_start = v.start_search
v.start_search = lambda q: (searches.append(q), real_start(q))[1]

for text in ("t", "th", "the"):          # one word, typed
    bar.panel.type(text)
sublime.drain()
check("typing does not search on every keystroke", not searches,
      "%r" % (searches,))
sublime.drain_delayed()
sublime.drain()
check("and coalesces into one search when the typing stops",
      searches == ["the"], "%r" % (searches,))
check("the viewer is searching for what is in the bar",
      v.search is not None and v.search.query == "the")

# -- the status the search writes later ---------------------------------
v._set_search_status("PdfPane: searching page 2...")
check("a status written later reaches the bar",
      "searching page 2" in bar.phantoms.phantoms[0].content,
      bar.status)

# -- pressing a control -------------------------------------------------
steps = []
v.step_search = lambda d: steps.append(d) or ""
bar.pressed("pdfpane:findbar/next")
bar.pressed("pdfpane:findbar/prev")
check("the controls walk the matches", steps == [1, -1], "%r" % (steps,))

# -- enter before the timer fired ---------------------------------------
del searches[:]
bar.panel.type("other")
bar.step(True)                            # enter, straight after typing
check("enter before the timer starts the search it was typed for",
      searches == ["other"], "%r" % (searches,))
sublime.drain_delayed(); sublime.drain()
check("and the coalescing timer does not then run it twice",
      searches == ["other"], "%r" % (searches,))

# -- a pasted newline ---------------------------------------------------
del searches[:]
bar.panel.type("two\nlines")
sublime.drain_delayed(); sublime.drain()
check("a pasted newline is taken back out", searches == ["two"],
      "%r" % (searches,))

# -- closing ------------------------------------------------------------
cleared = []
v.clear_search = lambda: cleared.append(True)
bar.pressed("pdfpane:findbar/close")
check("close clears the search", cleared == [True])
check("close hides the panel", window.active_panel() is None)
check("close gives the tab back the focus", window.focused is view)
check("and the viewer is no longer talking to a bar that is gone",
      v.status_sink is None)
check("the window has no bar any more", F.bar_for(window) is None)

# -- the tab going away under it ----------------------------------------
bar2 = F.bar_for(window, create=True)
bar2.open(view, v)
check("a second bar opens", bar2.is_open())
F.forget_view(view)
check("closing the PDF tab takes the bar with it",
      F.bar_for(window) is None and window.active_panel() is None)

print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)

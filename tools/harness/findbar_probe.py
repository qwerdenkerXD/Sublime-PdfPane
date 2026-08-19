"""The find bar: does typing search, does a control press walk, does close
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
import PdfPane.findbar as F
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
    def id(self): return 3
    def views(self): return list(self._views)
    def focus_view(self, v): self.focused = v
    def active_panel(self): return self._shown
    def create_output_panel(self, name, unlisted=False):
        panel = self._panels.get(name)
        if panel is None:
            panel = self._panels[name] = FakeView(self)
        return panel
    def destroy_output_panel(self, name):
        self._panels.pop(name, None)
    def show_input_panel(self, *a): return FakeView(self)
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

# -- opening ------------------------------------------------------------
bar = F.bar_for(window, create=True)
bar.open(view, v)
check("the bar opens as a panel", bar.is_open(), window.active_panel())
check("and takes the focus", window.focused is bar.panel)
check("the panel carries the context its keys hang on",
      bar.panel.settings().get("pdf_pane_find_panel") is True)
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

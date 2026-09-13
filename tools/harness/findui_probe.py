"""Both find UIs: Sublime's panel heard through its landings, and the prompt.

The native half is step 5 of the native find plan (docs/PLAN.md, item 1):
design B'. The page line of the search carries a folded suffix of decoys,
where Sublime's own find lands on it says which button or toggle was
pressed, and every find action ends in findui.act. What has to hold,
against a buffer that moves phantoms, folds, points and the selection the
way the editor was measured moving them (buffer_view.py):

  * act is where every find action ends, and a key and a landing make the
    same calls on the viewer and leave the same end state, for every verb;
  * the landing's frame neither scrolls vertically nor searches, and act
    runs at +0 ms in the order it was asked;
  * the view is put back after every event of ours, and the poll reads the
    pending target meanwhile; act starts from the remembered page;
  * typing coalesces, the typed flag expires without a landing, and a typed
    landing only reads the options;
  * show_panel's pre-hook collapses the selection and moves no decoy; the
    calibration landing reads the options and acts on nothing;
  * escape clears the highlights and keeps the decoys, so F3 re-finds, and
    F3 opens find only with an empty field;
  * a tab that stops being the target loses its suffix at once (Q5);
  * the decision is decoys.decide's, a stray acts on nothing, our own edits
    and parks are never decoded, and Sublime's regex engine has the last
    word on a witness.

WHERE IT IS UNREAL. FakeFind below lands where the probe rounds measured
Sublime landing, with Python's `re` (tests/find_stand_in.py), not Sublime's
engine. When Sublime delivers a selection event is unmeasured, so the
checks the review of 2026-09-13 found timing-dependent run both ways:
during the call that caused it, and on the next tick (Scene's `late`).
Its viewport sets always take, where step 0 item 1 found about half of the
+0 ms sets lost; that half is tests/test_viewport.py's. The editor's
answers are docs/VERIFY.md, section 10.

The prompt half is the fallback's: does typing search, does a control press
walk, does close put everything back? Its widget is Sublime's one input
view per window, shared with every other panel.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 findui_probe.py
"""
import os, re, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import buffer_view
from buffer_view import (STAND_IN, BufferView, RealPhantom, RealPhantomSet,
                         later)
import PdfPane.viewer as V
import PdfPane.findui as F
import PdfPane.pdfpane as P
import PdfPane.decoys as D
import PdfPane.pdftext as T
from PdfPane.layout import Layout
from PdfPane.renderer import detect_backend

sublime.Phantom = RealPhantom
REPO = os.path.realpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "PdfPane"))
PDF = os.path.join(REPO, "tests", "fixtures", "synctex", "main.pdf")
FAIL = []
def check(label, ok, detail=""):
    print("%-66s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok: FAIL.append(label)


class Listener:
    """PdfPaneListener, called as Sublime calls it: every view and window it
    is handed is a fresh handle (sublime.Fresh), never the object a probe
    holds. `real` is the listener behind it."""

    def __init__(self):
        self.real = P.PdfPaneListener()

    def __getattr__(self, name):
        method = getattr(self.real, name)
        return lambda *args: method(*[sublime.fresh(arg) if hasattr(arg, "id")
                                      else arg for arg in args])


def same(a, b):
    """The same view or window, by id: handles are fresh, as in Sublime."""
    return a is not None and b is not None and a.id() == b.id()


listener = Listener()


def settle():
    """Every timer, as the editor's loop would run them, until quiet."""
    sublime.advance()


# ======================================================================
# native: Sublime's panel, heard through its landings (B')
# ======================================================================

N = 12
READER = 5                      # the page the reader is on
HIT = {1: 9, -1: 1}             # where the stand-in search finds a match
CASE = T.Flags(case=True)


class Box:
    def __init__(self):
        self.w_pt, self.h_pt = 595.0, 842.0


class FakeBackend:
    name = "mupdf"
    supports_invert = supports_tint = supports_links = supports_stext = True
    speed_factor = 1.0


class Session:
    """What a search is, as far as the viewer reads it outside the search:
    sync_text asks a delivery's pages against these."""

    def __init__(self, query, flags):
        self.query, self.flags = query, flags or T.PLAIN
        self.candidates, self.resolved, self.failed = set(), {}, set()
        self.cursor = None

    def absorb(self, probes):
        """An index chunk delivered to the search (the prompt half's real
        document indexes on a worker thread). Nothing here searches it."""


def posix_engine(text, pattern, start, flags):
    """Sublime's regex engine, as far as this probe needs it to differ from
    Python's: `[[:alpha:]]` is a class of letters, where Python's `re` reads
    a set of punctuation and letters followed by a `]`."""
    source = pattern.replace("[:alpha:]", "a-zA-Z").replace("[:digit:]",
                                                            "0-9")
    try:
        rx = re.compile(source, re.I if flags & sublime.FindFlags.IGNORECASE
                        else 0)
    except re.error:
        return sublime.Region(-1, -1)
    match = rx.search(text, start)
    return sublime.Region(*match.span()) if match else sublime.Region(-1, -1)


class Panel:
    """A hidden output panel, whose find is posix_engine."""
    engine = staticmethod(posix_engine)
    _next = [900]

    def __init__(self, window=None):
        self.text = ""
        self._window = window
        self._id = Panel._next[0]
        Panel._next[0] += 1
        self._s = sublime._Settings()

    def id(self): return self._id
    def element(self): return "output:output"
    def window(self): return self._window
    def settings(self): return self._s
    def sel(self): return []
    def is_valid(self): return True

    def run_command(self, name, args=None):
        if name == "pdf_pane_replace":
            self.text = args["text"]

    def find(self, pattern, start, flags):
        return self.engine(self.text, pattern, start, flags)


class Window:
    _next = [10]

    def __init__(self):
        self._id = Window._next[0]
        Window._next[0] += 1
        self._views = []
        self.panel = None
        self.commands = []
        self.created = []
        self.panels = {}
        self.fake = None
        self.focused = None
        # A plugin's show_panel reaches the command hooks; False is the case
        # the review of 2026-09-13 asked about, where it would not.
        self.plugin_show_hooked = True
        # Sublime focuses the field when it shows the panel; whether that
        # reaches on_activated is modelled only where asked.
        self.activate_on_show = False

    def id(self): return self._id
    # Fresh handles, as Sublime's are (sublime.Fresh).
    def views(self): return [sublime.fresh(v) for v in self._views]
    def active_panel(self): return self.panel
    def focus_view(self, view):
        self.focused = view
        listener.on_activated(view)
    def active_view(self):
        return sublime.fresh(self.focused or (self._views[-1] if self._views
                                              else None))
    # Whether it finds an unlisted panel is unmeasured (step 4); a panel
    # made here is found, as a fresh handle.
    def find_output_panel(self, name):
        return sublime.fresh(self.panels.get(name))

    def create_output_panel(self, name, unlisted=False):
        self.created.append(name)
        panel = self.panels[name] = Panel(self)
        return panel

    def run_command(self, name, args=None):
        """A command from a key or a plugin: the hooks see it first."""
        self.commands.append(name)
        replaced = None
        if name != "show_panel" or self.plugin_show_hooked:
            replaced = listener.on_window_command(self, name, args)
        if replaced is not None:
            self.commands.append(replaced[0])
            return
        if name == "show_panel":
            self.panel = args["panel"]
            if self.panel == "find":
                self.fake.opened()
                self.focused = self.fake.widget
                if self.activate_on_show:
                    listener.on_activated(self.fake.widget)
        elif name == "hide_panel":
            self.panel = None
        elif name in D.KEY_VERBS:
            self.fake.find(name)


class Widget:
    """The find panel's input. Not in window.views(), like the real one."""
    _next = [500]

    def __init__(self, window, text=""):
        self._window, self.text = window, text
        self._id = Widget._next[0]
        Widget._next[0] += 1
        self._s = sublime._Settings()
    def id(self): return self._id
    def window(self): return self._window
    def is_valid(self): return True
    def element(self): return "find:input"
    def settings(self): return self._s
    def size(self): return len(self.text)
    def substr(self, region): return self.text[region.begin():region.end()]
    def sel(self): return []


class FakeFind:
    """Sublime's find panel, as far as the probe rounds measured it.

    Find searches forward from the selection's larger end, Find Prev back
    from its smaller; a toggle re-searches forward from rule 1's origin,
    which Sublime records at show_panel and moves through edits; typing
    searches from the origin the first time and from the previous hit's
    start after (step 0, item 9); a folded match is unfolded to show it
    (rule 2), and the found line is centred and the match scrolled across
    to (rules 3 and 4). Nothing here knows what PdfPane is.
    """

    def __init__(self, window, widget):
        self.window, self.widget = window, widget
        window.fake = self
        self.options = T.PLAIN
        self.landings = 0
        self.fresh = True
        self.late = 0                   # ticks before a landing is reported
        self.applied_late = False       # the landing itself waits that long
        self.drop_events = 0            # landings whose event never comes
        self.poll_first = False         # the poll ticks before the handler

    def view(self):
        return F.target_of(self.window)

    def search(self, start, reverse=False, wrap=True):
        o = self.options
        return STAND_IN.search(self.view().text, self.widget.text, start,
                               not o.regex, not o.case, o.whole_word,
                               reverse, wrap)

    def land(self, regions):
        self.landings += 1
        if self.applied_late:
            later(lambda: self._apply(regions), self.late)
        else:
            self._apply(regions)

    def _apply(self, regions):
        view = self.view()
        v = V.for_view(view)
        view.selection[:] = [sublime.Region(a, b) for a, b in regions]
        view.unfold(sublime.Region(regions[0][0], regions[-1][1]))
        row = view.text.count("\n", 0, regions[0][0])
        view.set_viewport_position(
            (250.0, max(0.0, v.layout.offsets()[row] - 400.0)))
        if len(regions) == 1:
            view.points["last"] = regions[0][0]
        if self.poll_first:
            v.poll()                    # the async thread, in between
        if self.drop_events:
            self.drop_events -= 1       # coalesced, or never sent
        elif self.late and not self.applied_late \
                and not view.selection.late:
            later(view.selection._deliver, self.late)
        else:
            view.selection.tell()

    def opened(self):
        view = self.view()
        if view is not None:
            view.points["origin"] = view.selection[0].b
        self.fresh = True

    def find(self, name):
        """Find, Find Prev or Find All: a key's command, a button, the Find
        menu -- the search is the same, only the key's name is seen."""
        view = self.view()
        if view is None:
            return
        sel = view.selection[0]
        if name == "find_all":
            spans, pos = [], 0
            for _ in range(10000):
                found = self.search(pos, wrap=False)
                if found is None:
                    break
                spans.append(found)
                pos = found[0] + 1
            if spans:
                self.land(spans)
            return
        found = self.search(max(sel.a, sel.b)) if name == "find_next" \
            else self.search(min(sel.a, sel.b), reverse=True)
        if found:
            self.land([found])

    button = find                       # a button dispatches nothing

    def toggle(self, flag):
        """Re-search from rule 1's origin; in a tab where Sublime never
        recorded one, from its caret (an assumption)."""
        self.options = self.options._replace(
            **{flag: not getattr(self.options, flag)})
        view = self.view()
        sel = view.selection[0]
        found = self.search(view.points.get("origin", max(sel.a, sel.b)))
        if found:
            self.land([found])

    def type(self, text, lands=True):
        view = self.view()
        self.widget.text = text
        listener.on_modified(self.widget)
        if not text:
            # Clearing the query moves the view with no landing (item 2).
            view.set_viewport_position((0.0, view.y + 777.0))
            return
        if not lands:
            return                      # the first keystroke never landed
        start = view.points["origin"] if self.fresh \
            else view.points.get("last", view.points["origin"])
        found = self.search(start)
        if found:
            self.fresh = False
            self.land([found])


def tab(window, clone_of=None):
    """A PDF tab in `window` -- or, given `clone_of`, a second view on that
    tab's buffer, a clone, with a Viewer of its own."""
    view = clone_of.clone() if clone_of is not None else BufferView()
    view._window = window
    window._views.append(view)
    view.settings().set("pdf_pane", True)
    v = V.Viewer(view, "/tmp/x.pdf", FakeBackend())
    v.ps = RealPhantomSet(view, "pdfpane")
    v.layout = Layout([Box() for _ in range(N)], chrome=24.0)
    v.layout.set_width(800)
    v.width = 800
    v.layout.offsets()
    # The layout's own height, so a scroll stops near where Sublime's
    # would; the view's real bottom a few px above the estimate from it.
    view.extent = (800.0, v.layout.total_height())
    view.bottom_margin = 3.0
    v.visible = (0, 3)                  # current_page() is 0: not the reader's
    v.mtime = float("inf")
    v.sync_wanted = v.update_status = lambda: None
    if clone_of is None:
        v.write_buffer()
    v.apply_phantoms()
    V.VIEWERS[view.id()] = v
    view.selection.changed = lambda: listener.on_selection_modified(view)
    # The viewer's three search entry points, recorded. A step "finds" a
    # match on HIT's page and reveals it with the real reveal_hit.
    v.calls = []

    def start(query, flags=None, page=None):
        v.calls.append(("start", query, flags, page))
        v.search = Session(query, flags)
        return ""

    def step(direction):
        v.calls.append(("step", direction))
        v.reveal_hit(HIT[direction], "a hit")   # text_rects, where set
        return ""

    def count():
        v.calls.append(("count",))
        return ""
    v.start_search, v.step_search, v.count_all = start, step, count
    return view, v


def reader_at(view, v, page=READER):
    view.set_viewport_position((0.0, v.layout.offsets()[page] + 300.0))
    v.poll()


class Scene:
    """One window, one PDF tab on page 5, the find field holding `query`,
    and (unless told otherwise) ctrl+f pressed and settled."""

    def __init__(self, query="lorem", options=T.PLAIN, open_panel=True,
                 late=None, ticks=1):
        self.window = Window()
        self.view, self.v = tab(self.window)
        # late: None; "landings", Sublime's reported `ticks` late; "all",
        # every selection event so; "applied", Sublime's landing itself
        # made `ticks` late, after the command has returned.
        self.view.selection.late = ticks if late == "all" else 0
        self.widget = Widget(self.window, query)
        self.fake = FakeFind(self.window, self.widget)
        self.fake.options = options
        self.fake.late = ticks if late is not None else 0
        self.fake.applied_late = late == "applied"
        listener.on_activated(self.view)        # the target
        listener.on_activated(self.widget)      # the field, seen
        reader_at(self.view, self.v)
        self.reader = self.view.viewport_position()
        if open_panel:
            P.PdfPaneFindCommand(self.view).run(None)
            settle()
        del self.v.calls[:]

    def walking(self):
        """A search already walking, so next and prev are steps."""
        F.act(self.window, "next")
        settle()
        del self.v.calls[:]
        return self

    def tab_state(self):
        return F._TABS[self.view.id()]

    def park(self):
        region = self.v.suffix_region()
        current = self.tab_state().layout.current
        return [(region.begin() + current.end,
                 region.begin() + current.start)]

    def selection(self):
        return [(r.a, r.b) for r in self.view.selection]

    def folded_right(self):
        region = self.v.suffix_region()
        return [(r.a, r.b) for r in self.view.folded_regions()] == \
            ([(region.begin(), region.end())] if region else [])

    def end_state(self):
        v, view = self.v, self.view
        return (round(view.y, 1), round(view.x, 1), v.host_page,
                self.selection(), F.options(self.window),
                (v.search.query, v.search.flags) if v.search else None)


class Spy:
    """decoys.decide, counted, with the finder it was handed."""

    def __init__(self):
        self.real = D.decide
        self.finders = []
        D.decide = self

    def __call__(self, find, *args, **kwargs):
        self.finders.append(find)
        return self.real(find, *args, **kwargs)

    def close(self):
        D.decide = self.real


# -- ctrl+f: the pre-hook, the tick after, the calibration ---------------------

s = Scene(options=CASE, open_panel=False)
view, v = s.view, s.v
F._lay(s.window, view, v, "lorem", 2)       # an earlier session's suffix
before = (view.text, list(view.folds))
in_hook = []
def spy_hook(window, name, args):
    out = listener.real.on_window_command(sublime.fresh(window), name, args)
    if name == "show_panel":
        in_hook.append(((view.text, list(view.folds)) == before,
                        s.selection()))
    return out
listener.on_window_command = spy_hook
P.PdfPaneFindCommand(view).run(None)
del listener.on_window_command
check("ctrl+f opens Sublime's find panel, always",
      "show_panel" in s.window.commands and s.window.panel == "find")
check("show_panel's pre-hook moves no decoy (step 0, item 5)",
      in_hook and in_hook[0][0], repr(in_hook))
check("and collapses the selection to where the suffix goes (rule 1)",
      in_hook and in_hook[0][1] == [(v.line_start(READER),) * 2],
      repr(in_hook))
check("nothing is laid until the tick after", v.host_page == 2)
spy = Spy()
settle()
spy.close()
check("one tick later the suffix is on the reader's page", v.host_page
      == READER, repr(v.host_page))
check("and the calibration ran our own find_next",
      s.window.commands.count("find_next") == 1, repr(s.window.commands))
check("the calibration landing read the panel's options",
      F.options(s.window) == CASE, repr(F.options(s.window)))
check("and acted on nothing", v.calls == [], repr(v.calls))
check("parked reversed over the current set, the fold exactly the suffix",
      s.selection() == s.park() and s.folded_right(), repr(s.selection()))
check("and the view put back where the reader was",
      view.viewport_position() == s.reader, repr(view.viewport_position()))
check("decoys.decide made the decision, with the view's own find",
      len(spy.finders) == 1
      and spy.finders[0]("lorem", 0, D.FindCall(True, True, False, False,
                                                True))
      == (lambda r: (r.a, r.b))(view.find(
          "lorem", 0, sublime.FindFlags.LITERAL
          | sublime.FindFlags.IGNORECASE | sublime.FindFlags.WRAP)),
      repr(len(spy.finders)))

# ctrl+f again with the panel up -- show_panel is dispatched on every one
# (rule 1) -- after the reader moved: a lay inside the pre-hook would move
# the suffix within it, where step 0 item 5 says typing then never lands.
reader_at(view, v, 7)
before = (view.text, list(view.folds))
del in_hook[:]
listener.on_window_command = spy_hook
P.PdfPaneFindCommand(view).run(None)
del listener.on_window_command
check("and on ctrl+f again with the panel up, none either",
      in_hook and in_hook[0][0], repr(in_hook))
settle()
check("the suffix follows the reader a tick later", v.host_page == 7,
      repr(v.host_page))

empty = Scene(query="", open_panel=True)
check("with an empty field nothing is laid and nothing calibrated",
      empty.v.host_page is None and "find_next" not in empty.window.commands)

# -- a button: the landing's frame, then act at +0 ---------------------------

s = Scene()
view, v = s.view, s.v
s.fake.button("find_next")
check("in the landing's frame: no search", v.calls == [], repr(v.calls))
displaced = view.y
check("and no vertical scroll: the view is where Sublime left it",
      displaced != s.reader[1], "%r" % displaced)
check("but across it is back at 0 (rule 4)", view.x == 0.0, repr(view.x))
check("the fold and the park are laid again in the frame",
      s.folded_right() and s.selection() == s.park())
v.poll()
check("a poll while the restore is pending reads its target (item 4)",
      v.last_position == s.reader, repr(v.last_position))
settle()
check("act ran at +0: a new search from the REMEMBERED page, then a step",
      v.calls == [("start", "lorem", T.PLAIN, READER), ("step", 1)],
      repr(v.calls))
check("the hit on another page took the suffix there (reveal_hit)",
      v.host_page == HIT[1] and s.selection() == s.park()
      and s.folded_right(), repr(v.host_page))
check("and the view ends on the hit, not on the page before the landing",
      view.y == max(0.0, v.layout.offsets()[HIT[1]] - 800.0 / 3.0),
      repr(view.y))

# -- the same press from a key and from a landing ------------------------------

KEYS = {
    "next": lambda s: P.PdfPaneFindStepCommand(s.widget).run(None,
                                                             forward=True),
    "prev": lambda s: P.PdfPaneFindStepCommand(s.widget).run(None,
                                                             forward=False),
    "all": lambda s: P.PdfPaneMenuFindCommand(s.widget).run(None, do="all"),
    "research": lambda s: F.act(s.window, "research"),
}
LANDINGS = {
    "next": lambda s: s.fake.button("find_next"),
    "prev": lambda s: s.fake.button("find_prev"),
    "all": lambda s: s.fake.button("find_all"),
    "research": lambda s: s.fake.toggle("case"),
}
differ = []
for verb in F.VERBS:
    for walking in (False, True):
        key, landing = Scene(), Scene()
        if verb == "research":
            # What the toggle's landing reads, so both search the same.
            F._state(key.window).options = CASE
        if walking:
            key.walking()
            landing.walking()
        KEYS[verb](key)
        LANDINGS[verb](landing)
        settle()
        if key.v.calls != landing.v.calls or not key.v.calls \
                or key.end_state() != landing.end_state():
            differ.append("%s%s: %r %r / %r %r" % (
                verb, " walking" if walking else "", key.v.calls,
                key.end_state(), landing.v.calls, landing.end_state()))
check("a key and a landing: the same calls and the same end state, "
      "every verb", not differ, "; ".join(differ))

# -- the queue -----------------------------------------------------------------

s = Scene().walking()
s.fake.button("find_next")
s.fake.button("find_prev")
check("two presses before the tick: nothing searched yet", s.v.calls == [])
settle()
check("then two steps, in the order pressed",
      s.v.calls == [("step", 1), ("step", -1)], repr(s.v.calls))

# -- typing ----------------------------------------------------------------------

s = Scene(query="", open_panel=True)
view, v = s.view, s.v
spy = Spy()
landings = s.fake.landings
s.fake.type("l", lands=False)
check("a keystroke lays the decoys for the query, folded and parked",
      v.host_page == READER and F._TABS[view.id()].layout.query == "l"
      and s.selection() == s.park() and s.folded_right())
check("and raises the typed flag, with no landing (step 0, item 6)",
      F._state(s.window).typing)
s.fake.type("lo")
s.fake.type("lor")
sublime.drain()
check("typed landings read the options and act on nothing",
      v.calls == [] and s.fake.landings == landings + 2, repr(v.calls))
typed = [t for t in F.TRACE if "right after a keystroke" in t]
check("the first typed landing is where rule 1's origin predicts",
      len(typed) >= 2 and "predicted=True" in typed[-2], repr(typed[-2:]))
settle()
check("the keystrokes coalesce into one search, of the last query",
      v.calls == [("start", "lor", T.PLAIN, READER)], repr(v.calls))
check("and the typed flag has gone with it", not F._state(s.window).typing)
check("every keystroke's view is put back", view.viewport_position()
      == s.reader, repr(view.viewport_position()))
check("our own splices and parks are never decoded, only Sublime's landings",
      len(spy.finders) == s.fake.landings - landings,
      "%d decoded, %d landed" % (len(spy.finders),
                                 s.fake.landings - landings))
spy.close()
del v.calls[:]
s.fake.type("lorem ip")
P.PdfPaneFindStepCommand(s.widget).run(None, forward=True)
sublime.drain()
check("enter straight after typing searches what was typed, then steps",
      v.calls == [("start", "lorem ip", T.PLAIN, READER), ("step", 1)],
      repr(v.calls))
settle()
check("and the coalesced search is moot", len(v.calls) == 2, repr(v.calls))
del v.calls[:]
before = view.viewport_position()
s.fake.type("")
settle()
check("clearing the query clears the suffix and the search",
      v.host_page is None and [c[:2] for c in v.calls] == [("start", "")],
      repr(v.calls))
check("and the view Sublime moved for it is put back (item 2)",
      view.viewport_position() == before, repr(view.viewport_position()))
s.fake.type("a\nb", lands=False)
check("a multi-line paste lays no decoys (rule 8)", v.host_page is None)

# -- escape, F3, and the other hide_panel ------------------------------------

s = Scene().walking()
view, v = s.view, s.v
s.window.run_command("hide_panel", {"cancel": True})
check("escape clears the highlights and keeps the suffix",
      v.search is None and v.host_page is not None)
region = v.suffix_region()
current_end = region.begin() + s.tab_state().layout.current.end \
    if region is not None else None
check("and collapses the selection to the current set's end",
      s.selection() == [(current_end, current_end)], repr(s.selection()))
opened = s.window.commands.count("show_panel")
P.PdfPaneFindNextCommand(view).run(None, forward=True, from_key=True)
settle()
check("F3 after escape re-finds the field's query",
      v.calls[:1] == [("start", "lorem", T.PLAIN, v.remembered_page())]
      and v.calls[1:] == [("step", 1)]
      and s.window.commands.count("show_panel") == opened, repr(v.calls))
s.widget.text = ""
del v.calls[:]
P.PdfPaneFindNextCommand(view).run(None, forward=True, from_key=True)
settle()
check("and F3 with an empty field opens find instead",
      s.window.commands.count("show_panel") == opened + 1
      and v.calls == [], repr(v.calls))

s = Scene().walking()
s.window.run_command("hide_panel")
check("any other hide_panel keeps the highlights",
      s.v.search is not None and s.v.host_page is not None)
s.fake.button("find_next")              # the Find menu: no hook sees it
settle()
check("the Find menu's Find Next, panel closed, lands and steps",
      s.v.calls == [("step", 1)], repr(s.v.calls))
check("and with the panel closed the landing leaves a caret, not a park",
      len(s.selection()) == 1 and s.selection()[0][0]
      == s.selection()[0][1], repr(s.selection()))

# -- the keys' names -------------------------------------------------------------

s = Scene().walking()
s.window.run_command("find_all")
settle()
check("find_all runs and lands; its name makes it Find All",
      s.v.calls == [("count",)]
      and any("find_all command preceded it" in t for t in F.TRACE[-8:]),
      repr(s.v.calls))
check("find_next, find_prev and find_all are no longer replaced",
      all(listener.on_window_command(s.window, name, None) is None
          for name in D.KEY_VERBS))
check("the unsupported ones still get their sentence",
      (listener.on_window_command(s.window, "find_under_expand", None)
       or ("",))[0] == "pdf_pane_find_unsupported_window")
del s.v.calls[:]
F._expect(s.window, "find_next")
sublime.drain()                         # its landing never came
s.fake.button("find_prev")
settle()
check("a key's name that lands nowhere is gone by the next tick",
      s.v.calls == [("step", -1)], repr(s.v.calls))
before = F.options(s.window)
s.window.run_command("toggle_case_sensitive")
check("a toggle command going past writes no option (a cross-check)",
      F.options(s.window) == before)
s.fake.toggle("case")
check("the landing reads it, and the trace says the two agreed",
      F.options(s.window).case
      and any("toggle_case_sensitive went past, and the landing changed"
              in t for t in F.TRACE[-6:]), repr(F.options(s.window)))

# -- strays (rule 10) -----------------------------------------------------------------

s = Scene().walking()
view, v = s.view, s.v
region = v.suffix_region()
view.selection[:] = [sublime.Region(region.end(), region.begin())]
view.selection.tell()                   # round 16: a click in the gap
settle()
check("a click selecting the whole folded suffix acts on nothing",
      v.calls == [] and s.selection() == s.park(), repr(v.calls))
view.selection[:] = [sublime.Region(*s.park()[0]),
                     sublime.Region(region.begin() - 1)]
view.selection.tell()                   # the park and a ctrl+click caret
settle()
check("nor does the park plus a ctrl+click", v.calls == []
      and s.selection() == s.park(), repr(v.calls))

# -- Q5: one target, one suffix ---------------------------------------------------

s = Scene()
view_a, a = s.view, s.v
view_b, b = tab(s.window)
listener.on_activated(view_b)
check("a tab that stops being the target loses its suffix at once (Q5)",
      a.host_page is None)
settle()
check("and the new target hears the open panel", b.host_page is not None)
s.window.run_command("hide_panel")
listener.on_activated(view_a)
settle()
check("back again with the panel closed: B's is gone, A gets none yet",
      b.host_page is None and a.host_page is None)
P.PdfPaneFindNextCommand(view_a).run(None, forward=True, from_key=True)
settle()
check("F3 back there lays it again", a.host_page is not None)
other = BufferView()
other._window = s.window
s.window._views.append(other)
listener.on_activated(other)
check("and an ordinary tab becoming the target takes it away too",
      a.host_page is None and F.target_of(s.window) is None)
handed = []
real_run = s.window.run_command
s.window.run_command = lambda name, args=None: (handed.append(name),
                                                real_run(name, args))
P.PdfPaneFindStepCommand(s.widget).run(None, forward=True)
check("a press in someone else's find panel is handed straight back",
      handed == ["find_next"], repr(handed))
del s.window.run_command

# -- when Sublime is late, and where the view ends (review of 2026-09-13) ----
#
# The review's experiments E1b, E2, E2b, E3, E4 and E6, as checks. Fixes 1
# to 3 run with Sublime's landings reported on the next tick, and with every
# selection event so.

LATE = [(late, ticks) for late in ("landings", "all", "applied")
        for ticks in (1, 2)]


def how(late, ticks):
    return "(%s late, %d tick%s)" % (late, ticks, "" if ticks == 1 else "s")


for late, ticks in LATE:
    s = Scene(options=CASE, open_panel=False, late=late, ticks=ticks)
    P.PdfPaneFindCommand(s.view).run(None)
    settle()
    check("opening the panel acts on nothing %s" % how(late, ticks),
          s.v.calls == [], repr(s.v.calls))
    check("the calibration still reads the options %s" % how(late, ticks),
          F.options(s.window) == CASE, repr(F.options(s.window)))
    s = Scene(late=late, ticks=ticks)
    s.fake.button("find_next")
    settle()
    check("a Find button searches and steps, once %s" % how(late, ticks),
          s.v.calls == [("start", "lorem", T.PLAIN, READER), ("step", 1)],
          repr(s.v.calls))

for ticks in (1, 2):
    s = Scene(query="", late="all", ticks=ticks)
    spy = Spy()
    landings = s.fake.landings
    for text in ("l", "lo", "lor"):
        s.fake.type(text, lands=text != "l")
        sublime.drain()                 # the keystrokes are ticks apart
    settle()
    spy.close()
    check("typing decodes Sublime's landings, nothing of ours %s"
          % how("all", ticks),
          len(spy.finders) == s.fake.landings - landings,
          "%d decoded, %d landed" % (len(spy.finders),
                                     s.fake.landings - landings))
    last = s.tab_state().last_landing
    check("the last landing kept is Sublime's, not our park %s"
          % how("all", ticks),
          last is not None and last[0] == s.view.points["last"]
          and [last] != s.park(), repr((last, s.park())))
    check("and the keystrokes still make one search %s" % how("all", ticks),
          s.v.calls == [("start", "lor", T.PLAIN, READER)], repr(s.v.calls))

for late, ticks in ((None, 1), ("all", 1), ("all", 2)):
    for name, press in (("Find All", lambda s: s.fake.button("find_all")),
                        ("a toggle", lambda s: s.fake.toggle("case"))):
        s = Scene(late=late, ticks=ticks).walking()
        reader = s.view.viewport_position()
        s.fake.poll_first = True
        press(s)
        settle()
        check("a poll before the handler of %s %s: the view is put back"
              % (name, how(late, ticks) if late else "(in the call)"),
              s.view.viewport_position() == reader,
              "%r, reader %r" % (s.view.viewport_position(), reader))

# The calibration's own event never arriving: coalesced with ours, or
# dropped. Its landing is taken when our find_next returns (E2).
for late in (None, "all"):
    s = Scene(open_panel=False, late=late)
    s.fake.drop_events = 1
    P.PdfPaneFindCommand(s.view).run(None)
    settle()
    del s.v.calls[:]
    s.fake.button("find_next")
    settle()
    check("a calibration whose event never came takes no Find %s"
          % (how(late, 1) if late else "(in the call)"),
          s.v.calls == [("start", "lorem", T.PLAIN, READER), ("step", 1)],
          repr(s.v.calls))
# And one Sublime applied late and never reported: the mark ends with the
# next park of ours.
s = Scene(open_panel=False, late="applied")
s.fake.drop_events = 1
P.PdfPaneFindCommand(s.view).run(None)
settle()
F._rest(s.window, s.v, s.tab_state())
settle()
del s.v.calls[:]
s.fake.button("find_next")
settle()
check("a calibration mark ends with the next park of ours",
      s.v.calls == [("start", "lorem", T.PLAIN, READER), ("step", 1)],
      repr(s.v.calls))

s = Scene().walking()
view, v = s.view, s.v
lost = sum("lost its retry" in t for t in F.TRACE)
v.text_rects[N - 1] = (595.0, [[(10.0, 800.0, 60.0, 812.0)]])
HIT[1] = N - 1
s.fake.button("find_next")
settle()
HIT[1] = 9
bottom = view.extent[1] - view.viewport_extent()[1] - view.bottom_margin
check("a match low on the last page: the view ends at the document's end",
      view.y == bottom and v.restore.target is None
      and sum("lost its retry" in t for t in F.TRACE) == lost,
      "y %r, bottom %r" % (view.y, bottom))
check("and the position remembered is one the view can take",
      v.last_position[1] <= view.extent[1] - view.viewport_extent()[1],
      repr(v.last_position))
HIT[-1] = 0
s.fake.button("find_prev")
settle()
HIT[-1] = 1
check("and a match at the top: the view at 0, nothing lost",
      view.y == 0.0 and sum("lost its retry" in t for t in F.TRACE) == lost,
      repr(view.y))

s = Scene().walking()
s.window.run_command("hide_panel")
steps = []
del F.TRACE[:]
for _ in range(3):
    del s.v.calls[:]
    s.fake.button("find_prev")          # the Find menu, panel closed
    settle()
    steps.append(list(s.v.calls))
check("the Find menu's Find Previous, panel closed, steps every press",
      steps == [[("step", -1)]] * 3, repr(steps))
landed_lines = [t for t in F.TRACE if t.startswith("landing")]
check("and none of them is an anomaly (step 6 would say In selection)",
      len(landed_lines) == 3
      and all(": prev --" in t and "anomaly=False" in t
              for t in landed_lines),
      repr(landed_lines))

s = Scene().walking()
s.window.run_command("hide_panel", {"cancel": True})
del s.v.calls[:]
shown = s.window.commands.count("show_panel")
s.window.panel = "find"                 # Find > Find... from the menu:
s.fake.opened()                         # no hook, the origin at the caret
listener.on_activated(s.widget)         # and the field takes the focus
settle()
check("a panel no hook saw open is shown again, through the pre-hook",
      s.window.commands.count("show_panel") == shown + 1)
del s.v.calls[:]
s.fake.toggle("case")
settle()
check("so a toggle in it searches again rather than stepping",
      s.v.calls[:1] and s.v.calls[0][0] == "start"
      and ("step", 1) not in s.v.calls, repr(s.v.calls))

s = Scene().walking()
s.window.run_command("show_panel", {"panel": "console"})
check("the console in find's place collapses the park",
      len(s.selection()) == 1 and s.selection()[0][0] == s.selection()[0][1],
      repr(s.selection()))

s = Scene()
view_b, b = tab(s.window)
listener.on_activated(view_b)
settle()
del b.calls[:]
s.fake.toggle("case")
settle()
check("another tab with the panel up: a toggle there searches again",
      b.calls[:1] and b.calls[0][0] == "start" and ("step", 1) not in b.calls,
      repr(b.calls))

s = Scene().walking()
view, v = s.view, s.v
reader = view.viewport_position()
view.selection[:] = [sublime.Region(v.line_start(2))]   # beside a title
view.selection.tell()
view.set_viewport_position(                 # Sublime shows the park (rule 3)
    (0.0, max(0.0, v.layout.offsets()[v.host_page] - 400.0)))
settle()
check("a stray with the panel up is parked, and the view put back",
      view.viewport_position() == reader and s.selection() == s.park()
      and v.calls == [], repr(view.viewport_position()))

s = Scene().walking()
folds = s.view.calls.get("fold", 0)
s.v.refold_suffix()
check("a suffix folded already is not folded again; the park stays",
      s.view.calls.get("fold", 0) == folds and s.selection() == s.park(),
      repr(s.selection()))

s = Scene().walking()
real_step = s.v.step_search
def fails_once(direction):
    s.v.step_search = real_step
    raise RuntimeError("a press that fails, on purpose")
s.v.step_search = fails_once
s.fake.button("find_next")
s.fake.button("find_prev")
try:
    settle()
except RuntimeError:
    pass
check("a press that raises does not take the next one with it",
      s.v.calls == [("step", -1)], repr(s.v.calls))

s = Scene(query="")
s.fake.type("lo")
P.PdfPaneFindClearCommand(s.view).run(None)     # escape, in the tab
settle()
check("escape in the tab: no coalesced search brings it back",
      s.v.calls == [] and s.v.search is None, repr(s.v.calls))

s = Scene(query="")
listener.on_activated(s.widget)                  # the panel has the focus
s.fake.type("a.c", lands=False)
settle()
del F.TRACE[:]
landings = s.fake.landings
for text in ("a.c ", "a.c x"):
    s.fake.type(text)
settle()
evidence = [t for t in F._button_evidence() if "the PDF tab" in t]
check("the find diagnostics count Sublime's landings, not our own edits",
      len(evidence) == s.fake.landings - landings,
      "%d counted, %d landed" % (len(evidence), s.fake.landings - landings))

# -- the second review of 2026-09-13 ------------------------------------------

s = Scene().walking()
view, v = s.view, s.v
y = view.y + 600.0
view.set_viewport_position((0.0, y))    # the reader scrolls; no poll yet
view.selection[:] = [sublime.Region(v.line_start(2))]  # beside a title
view.selection.tell()
settle()
check("a stray just after a scroll puts back the view as it was, not a poll",
      view.y == y, "%r, reader at %r" % (view.y, y))

s = Scene()
s.window.activate_on_show = True
view_b, b = tab(s.window)
s.window.focus_view(view_b)             # the reader clicks the other tab
settle()
check("switching tabs with the panel up leaves the focus in the tab",
      same(s.window.focused, view_b), repr(s.window.focused))

s = Scene().walking()
s.window.run_command("hide_panel")
settle()
s.window.plugin_show_hooked = False     # our show_panel reaches no hook,
s.window.activate_on_show = True        # and showing activates the field
shown = s.window.commands.count("show_panel")
s.window.panel = "find"                 # Find > Find... from the menu
s.fake.opened()
listener.on_activated(s.widget)
for _ in range(20):
    sublime.drain()
check("a re-show no hook sees does not re-show again and again",
      s.window.commands.count("show_panel") - shown <= 1,
      "%d shows" % (s.window.commands.count("show_panel") - shown))
s.window.panel = None                   # stop a loop, should there be one
sublime.drain()

s = Scene().walking()
view, v = s.view, s.v
s.window.run_command("hide_panel")
settle()
F._TABS.clear()                         # findui.py reloaded
view.selection[:] = [sublime.Region(v.line_start(1))]  # moved, no event yet
for dy in (1000.0, 2000.0, 3000.0):
    view.set_viewport_position((0.0, dy))
    v.poll()
check("after a reload of findui the poll still follows the reader",
      v.last_position == (0.0, 3000.0), repr(v.last_position))
view.selection.tell()                   # its event: a click nobody laid for
settle()
check("and the orphaned hidden line is taken away at the next event",
      v.host_page is None, repr(v.host_page))

s = Scene().walking()
s.fake.button("find_next")              # its act queued for +0...
s.window.run_command("hide_panel", {"cancel": True})   # ...escape, same tick
settle()
check("escape empties the queue: a press queued before it searches no more",
      s.v.calls == [] and s.v.search is None, repr(s.v.calls))

# -- the third review of 2026-09-13 -------------------------------------------

s = Scene()
view_b, b = tab(s.window)
view_c, c = tab(s.window)
s.window.focus_view(s.view)             # the focus in tab A
settle()
shown = s.window.commands.count("show_panel")
s.window.focus_view(view_b)             # two tabs activated in one tick:
s.window.focus_view(view_c)             # a tab closed, a session restored
try:
    sublime.advance(limit=400)
    ended = True
except RuntimeError:
    ended = False
check("two tabs activated in one tick: one re-show, and it ends (X1)",
      ended and s.window.commands.count("show_panel") - shown == 1,
      "ended %s, %d shows" % (ended,
                              s.window.commands.count("show_panel") - shown))
check("with the target and the focus in the tab activated last",
      same(F.target_of(s.window), view_c) and same(s.window.focused, view_c),
      repr(s.window.focused))
if not ended:
    s.window.panel = None               # stop the loop for what follows
    try:
        sublime.advance(limit=100000)
    except RuntimeError:
        pass

s = Scene().walking()
view, v = s.view, s.v
reader = view.viewport_position()
region = v.suffix_region()
second = [p for p in s.tab_state().layout.next.variants if p.copy == 2][0]
s.tab_state().last_landing = None       # a start the decoder does not model
# What a Find selects there: the match alone, not the glued copy around it.
s.fake.land([STAND_IN.search(view.text, "lorem", region.begin() + second.start,
                             True, True, False, False, wrap=False)])
settle()
check("a find landing read as a stray is put back where the reader was (X2)",
      view.viewport_position() == reader and v.calls == [],
      "%r, reader %r" % (view.viewport_position(), reader))

s = Scene().walking()
view, v = s.view, s.v
region = v.suffix_region()
current_end = region.begin() + s.tab_state().layout.current.end
last = STAND_IN.search(view.text, "lorem", current_end, True, True, False,
                       True, wrap=False)   # In Selection's Find Prev
del F.TRACE[:]
s.fake.land([last])
settle()
lines = [t for t in F.TRACE if t.startswith("landing")]
check("In Selection's Find Prev with the panel open stays an anomaly (X3)",
      lines and "anomaly=True" in lines[0], repr(lines[:1]))

s = Scene().walking()
s.window.run_command("hide_panel")
settle()
s.window.plugin_show_hooked = False     # our show_panel reaches no hook
calibrations = F._state(s.window).calibrations
s.window.panel = "find"                 # Find > Find... from the menu
s.fake.opened()
listener.on_activated(s.widget)
settle()
check("a re-show no hook sees still collapses, lays and calibrates (X5)",
      F._state(s.window).calibrations == calibrations + 1
      and s.selection() == s.park(), repr(s.selection()))
del s.v.calls[:]
s.fake.toggle("case")
settle()
check("and a toggle then searches again rather than stepping",
      s.v.calls[:1] and s.v.calls[0][0] == "start"
      and ("step", 1) not in s.v.calls, repr(s.v.calls))

# -- the fourth review of 2026-09-13 ------------------------------------------

def stray_after_scroll(s, selection):
    """A click-shaped selection just after the reader scrolled, with no
    poll yet: where does the view end?"""
    view, v = s.view, s.v
    v.poll()
    y = view.y + 600.0
    view.set_viewport_position((0.0, y))
    view.selection[:] = [sublime.Region(a, b) for a, b in selection]
    view.selection.tell()
    settle()
    return view.y == y, "%r, reader at %r" % (view.y, y)


s = Scene().walking()
region = s.v.suffix_region()
ok, detail = stray_after_scroll(s, [(region.end(), region.begin())])
check("round 16's gap click over the suffix, after a scroll: the reader's view",
      ok, detail)
s = Scene().walking()
region = s.v.suffix_region()
ok, detail = stray_after_scroll(s, [(s.park()[0][0], region.end())])
check("shift+right from the park, after a scroll: the reader's view", ok,
      detail)

s = Scene().walking()
s.window.run_command("hide_panel")
settle()
calibrations = F._state(s.window).calibrations
s.window.run_command("show_panel", {"panel": "find"})      # ctrl+f...
s.window.run_command("hide_panel", {"cancel": True})       # ...escape, one tick
settle()
check("ctrl+f then escape in one tick: no calibration over a closed panel",
      F._state(s.window).calibrations == calibrations,
      "%d calibrations" % (F._state(s.window).calibrations - calibrations))

s = Scene().walking()
s.window.run_command("hide_panel")
settle()
s.window.activate_on_show = True        # our show_panel seen by the hook
calibrations = F._state(s.window).calibrations
shown = s.window.commands.count("show_panel")
s.window.panel = "find"                 # Find > Find... from the menu
s.fake.opened()
listener.on_activated(s.widget)
settle()
check("a re-show the hook sees calibrates exactly once",
      F._state(s.window).calibrations == calibrations + 1
      and s.window.commands.count("show_panel") == shown + 1,
      "%d calibrations, %d shows"
      % (F._state(s.window).calibrations - calibrations,
         s.window.commands.count("show_panel") - shown))

# -- clones: two views on one buffer, a Viewer each (point 7) --------------

def park_of(view, v):
    """Where the wiring parks the selection in `view`: reversed over the
    current set of the decoys its tab laid."""
    region, lay = v.suffix_region(), F._TABS[view.id()].layout
    return [(region.begin() + lay.current.end,
             region.begin() + lay.current.start)]


def folded_in(view):
    return [(r.a, r.b) for r in view.folded_regions()]


# With folds the buffer's and each view's own (unmeasured), each with the
# selection events during the call and a tick late.
for late, per_view in [(late, per_view) for per_view in (False, True)
                       for late in (None, "all")]:
    buffer_view.Buffer.per_view_folds = per_view
    mode = "%s %s" % (how(late, 1) if late else "(in the call)",
                      "(folds per view)" if per_view else "(folds per buffer)")
    s = Scene(late=late, open_panel=False)  # A, the reader on page 6
    view_b, b = tab(s.window, clone_of=s.view)
    view_b.selection.late = s.view.selection.late
    # Clone B on page 3: its hidden line comes before A's caret, so laying
    # it moves A's selection, and A's event arrives with nobody to read it.
    reader_at(view_b, b, 2)
    P.PdfPaneFindCommand(s.view).run(None)  # ctrl+f in A, clone B open
    settle()
    del s.v.calls[:]
    for viewer in (b, s.v):
        viewer.poll()
    settle()
    check("clones: A's hidden line, then both polls: left alone %s" % mode,
          s.v.host_page == READER and b.buffer_is_ours()
          and s.v.buffer_is_ours(), repr(s.view.lines()[READER][:12]))
    region = s.v.suffix_region()
    check("and clone B shows it folded %s" % mode,
          folded_in(view_b) == [(region.a, region.b)], repr(folded_in(view_b)))
    spy = Spy()
    landings = s.fake.landings
    s.window.focus_view(view_b)         # the focus to clone B, panel up
    settle()
    spy.close()
    check("the focus to clone B: the hidden line goes to B's page, parked %s"
          % mode, b.host_page == 2 and [(r.a, r.b) for r in view_b.selection]
          == park_of(view_b, b), repr(b.host_page))
    region = b.suffix_region()
    check("and clone A shows B's hidden line folded %s" % mode,
          folded_in(s.view) == [(region.a, region.b)], repr(folded_in(s.view)))
    check("and nothing in clone A is read as a landing %s" % mode,
          len(spy.finders) == s.fake.landings - landings and s.v.calls == [],
          "%d decoded, %d landed" % (len(spy.finders),
                                     s.fake.landings - landings))
    del b.calls[:]
    s.fake.toggle("case")
    settle()
    check("a toggle in clone B searches B again %s" % mode,
          b.calls[:1] and b.calls[0][0] == "start"
          and ("step", 1) not in b.calls, repr(b.calls))
    s.view.set_viewport_position((0.0, 2000.0))
    s.v.poll()
    check("and clone A's poll still follows its reader %s" % mode,
          s.v.last_position == (0.0, 2000.0), repr(s.v.last_position))
    listener.on_pre_close(s.view)       # clone A closes
    s.view.close()
    s.window._views.remove(s.view)
    del b.calls[:]
    s.fake.button("find_next")
    settle()
    check("closing clone A leaves B working: a Find there steps %s" % mode,
          b.calls[-1:] == [("step", 1)] and b.buffer_is_ours(), repr(b.calls))
buffer_view.Buffer.per_view_folds = False

# Window 2 searching another query, and the same one: the suffix's text
# cannot tell whose it is, the owner can.
for late, query2 in [(late, query2) for query2 in ("ipsum", "lorem")
                     for late in (None, "all")]:
    mode = "%s, window 2 searching %r" % (
        how(late, 1) if late else "(in the call)", query2)
    s = Scene(late=late)                # window 1: A searching "lorem"
    w2 = Window()
    view_b, b = tab(w2, clone_of=s.view)    # its clone in window 2
    view_b.selection.late = s.view.selection.late
    widget2 = Widget(w2, query2)
    fake2 = FakeFind(w2, widget2)
    fake2.late = s.fake.late
    listener.on_activated(view_b)
    listener.on_activated(widget2)
    # On page 3: window 2's hidden line comes before A's caret, so laying it
    # moves A's selection, and A is window 1's target.
    reader_at(view_b, b, 2)
    spy = Spy()
    P.PdfPaneFindCommand(view_b).run(None)  # window 2 searches
    settle()
    spy.close()
    check("a clone in another window takes the hidden line: none of its "
          "decoys is decoded here %s" % mode,
          len(spy.finders) == fake2.landings and s.v.calls == [],
          "%d decoded, %d landed in window 2"
          % (len(spy.finders), fake2.landings))
    where = (0.0, s.v.layout.offsets()[9] + 50.0)
    s.view.set_viewport_position(where)     # the reader scrolls A
    s.v.poll()
    check("clone A in window 1 still follows its reader %s" % mode,
          s.v.last_position == where, repr(s.v.last_position))
    del s.v.calls[:]
    F.act(s.window, "next")                 # F3 in window 1
    settle()
    check("F3 in window 1 takes the hidden line back, and searches %s" % mode,
          s.v.owns_suffix and s.v.host_text
          == F._TABS[s.view.id()].layout.text
          and s.v.calls[:1] and s.v.calls[0][0] == "start",
          "owns %s, calls %r" % (s.v.owns_suffix, s.v.calls))
    P.PdfPaneFindCommand(view_b).run(None)  # window 2 takes it once more
    settle()
    host = b._host
    s.v.reveal_hit(1, None)                 # window 1's search, a late hit
    check("a late hit in window 1 leaves window 2's hidden line alone %s"
          % mode, b.owns_suffix and b._host == host, repr(b._host))

# -- Sublime's engine has the last word on a witness ----------------------------

s = Scene(query="", open_panel=True)
POSIX = "[[:alpha:]]"
check("the probe's engine differs from Python's on a POSIX class",
      any(x.name.startswith("mutated") for x in D.variants(POSIX)))
s.fake.type(POSIX, lands=False)
laid = s.tab_state().layout
check("the laid decoys have no witness Sublime's engine rejects",
      laid is not None and laid.query == POSIX
      and not any(p.name.startswith("mutated") for p in laid.prev.variants),
      repr(laid and [p.name for p in laid.prev.variants][:4]))
s.fake.type("a.c", lands=False)
check("and keep one it accepts", any(
    p.name.startswith("mutated") for p in s.tab_state().layout.prev.variants))
check("one hidden panel per window, made once",
      s.window.created.count(F.REGEX_PANEL) == 1, repr(s.window.created))
accept = F._engine(s.window)
Panel.engine = staticmethod(lambda text, pattern, start, flags:
                            sublime.Region(0, len(text) - 1))
check("a match short of the whole text is a rejection",
      accept("a.c", "axc") is False)
def raising(*args):
    raise RuntimeError("the panel is gone")
Panel.engine = staticmethod(raising)
check("and a call that raises is one too",
      D.witness("a.c", accept) is None)
Panel.engine = staticmethod(posix_engine)

d = F.diagnostics(s.window)
check("the diagnostics say whether Sublime's find landed",
      "Did Sublime's find land on the decoys?" in d)

# ======================================================================
# prompt: one native input line, the fallback
# ======================================================================


class FakeSel(list):
    def clear(self): del self[:]
    def add(self, r): self.append(r)


class FakeView:
    _next = [1000]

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


class FakeWindow:
    def __init__(self):
        self._views = []
        self._panels = {}
        self._shown = None
        self.focused = None
        self._settings = sublime._Settings()
    def id(self): return 3
    def views(self): return [sublime.fresh(v) for v in self._views]
    def focus_view(self, v): self.focused = v
    def active_panel(self): return self._shown
    def create_output_panel(self, name, unlisted=False):
        panel = self._panels.get(name)
        if panel is None:
            panel = self._panels[name] = FakeView(self)
        return panel
    def show_input_panel(self, *a): return FakeView(self)
    def settings(self): return self._settings
    def active_view(self):
        # The widget while a panel has focus, exactly as the real one does.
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

native = []


def fake_start(query, flags=None, page=None):
    native.append(("search", query, flags))
    v.search = Session(query, flags)
    return ""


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
check("the prompt's modes are the window's one options state",
      F.options(window) == T.Flags(regex=True))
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
check("and gives the tab back the focus", same(window.focused, view))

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
check("and gives the tab back the focus", same(window.focused, view))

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
      cleared == [True] and same(window.focused, other),
      "focused=%r" % (same(window.focused, other),))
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
listener.on_activated(the_widget)
check("and activating the widget sweeps it, before any key arrives",
      not the_widget.settings().get("pdf_pane_find_prompt"))

F.forget_view(view)
check("closing the PDF tab forgets the prompt", F.bar_for(window) is None)
check("and takes the mark with it",
      not the_widget.settings().get("pdf_pane_find_prompt"))

print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)

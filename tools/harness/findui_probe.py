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

WHERE IT IS UNREAL. FakeFind below lands where the probe rounds and the
dev rig measured Sublime landing, from one find start INFERRED from those
landings (rule S, F-OPT), with Python's `re` (tests/find_stand_in.py), not
Sublime's engine; it wraps as the window's Wrap button says, which only
measured calls change (Window.wrap), and models neither of rule S's two
exceptions that have no known mechanism (FakeFind's docstring). When
Sublime delivers a selection event is unmeasured, so the checks the review
of 2026-09-13 found timing-dependent run both ways:
during the call that caused it, and on the next tick (Scene's `late`).
Its viewport sets always take, where step 0 item 1 found about half of the
+0 ms sets lost; that half is tests/test_viewport.py's. The editor's
answers are docs/VERIFY.md, section 8.

The prompt half is the fallback's: does typing search, does a control press
walk, does close put everything back? Its widget is Sublime's one input
view per window, shared with every other panel.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 findui_probe.py
"""
import json, os, re, sys, time, types
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import laid_out
import buffer_view
from buffer_view import (STAND_IN, BufferView, RealPhantom, RealPhantomSet,
                         later)
import PdfPane.core.viewer as V
import PdfPane.core.findui as F
import PdfPane.core.pdfpane as P
import PdfPane.core.decoys as D
import PdfPane.core.pdftext as T

# Find All is the live search and then its list (core/matches.py, find-all
# step 3), whose own probe is matches_probe.py: here the list's opening is
# recorded on the tab's viewer, as the count was. And recorded as SHOWN, as
# matches.open's _shown records it: the window's last list forgotten first,
# then a token. A stub that records nothing is a list that never showed,
# and the prompt, which closes only once a list took the slot (M1), would
# stay up for the fixture's sake.
def _stub_list(window, view, v):
    F.matches._OPENED.pop(window.id(), None)
    v.calls.append(("list",))
    F.matches._OPENED[window.id()] = "probe-list"
    return ""


F.matches.open = _stub_list
from PdfPane.core.layout import Layout
from PdfPane.core.renderer import detect_backend

sublime.Phantom = RealPhantom
REPO = os.path.realpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "PdfPane"))
PDF = os.path.join(REPO, "tests", "fixtures", "synctex", "main.pdf")
FAIL = []
# Every re-dispatched show_panel the hook answered AGAIN (W0-c): with
# PdfPane alone none may be (part B's "no loop"); checked at the end.
REDISPATCH_ANSWERED = []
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

# pwfocus (the C4-C5 review's F2): T1 and F's field must really run here --
# every view_kind answer is counted, and the end checks some were kinds.
KINDS = []
_real_view_kind = F.view_kind


def _counted_view_kind(view):
    kind = _real_view_kind(view)
    KINDS.append(kind)
    return kind


F.view_kind = _counted_view_kind

# Every fallback to the prompt, counted from the first scenario on (step 6):
# nothing the harness knows to be benign may send a tab there.
FALLBACKS = []
_real_fall_back = F.fall_back


def _counted_fall_back(view, evidence):
    FALLBACKS.append(evidence)
    _real_fall_back(view, evidence)


F.fall_back = _counted_fall_back
# What reached the status bar, newest last. buffer_view.BAR is the bar
# itself -- ONE surface, with Sublime writing to it too (see StatusBar) --
# and STATUS is its transient messages, which is what these checks asked
# for before the bar was modelled. A check about what the READER SEES asks
# BAR.reads(); a check about what PdfPane SAID asks STATUS.
BAR = buffer_view.BAR
STATUS = BAR.messages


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
        # The count's half (count design rev 2): pages counted, none here.
        self.counted = {}

    def absorb(self, probes):
        """An index chunk delivered to the search (the prompt half's real
        document indexes on a worker thread). Nothing here searches it."""

    def tally(self, unreadable=(), index_open=True):
        """The count as far as it goes: nothing known here, nothing to come
        that this fake would ever count (no count reads: count_batch)."""
        return T.Tally(0, None, None, False, False)

    def count_batch(self, cost, budget, max_pages, busy=()):
        """No count read: this fake searches nothing."""
        return []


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
    def sheet_id(self): return 0            # a widget (pwfocus's view_kind)
    def sheet(self): return None
    def element(self): return "output:output"
    def file_name(self): return None        # a panel names no file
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
        self.prompts = []               # (caption, initial) per input panel
        self.inputs = []                # (field, on_done, on_cancel) per one
        # Sublime activates an input panel's field. "inside": within
        # show_input_panel, which is unmeasured, as "after" is; None: no
        # activation modelled, as for every row before the park rows.
        self.activate_input = None
        # Sublime's Wrap button: the WINDOW's (le-rig10 W3), ON on a fresh
        # start (11 of 11 there). show_panel with `wrap` sets it (W2),
        # without keeps it (C0, W1c0); toggle_wrap flips it after the hooks
        # (W1); FakeFind.click_wrap is the button, no command at all.
        self.wrap = True
        # Two records of a show_panel, so a rewrite is never counted as a
        # second command: `asked`, the arguments its CALLER passed to
        # run_command, before any hook (what PdfPane asked of Sublime); and
        # `shown`, those of the show_panel performed, once per command run,
        # after any rewrite. `flips`: (before, after, panel up) per
        # performed show_panel that changed Wrap.
        self.asked = []
        self.shown = []
        self.flips = []
        # Listed as every real window is: pwfocus's _front drops the
        # records of windows sublime.windows() no longer lists.
        sublime._windows.append(self)

    def id(self): return self._id

    def finds_asked(self):
        """The show_panels for find run_command was asked for."""
        return [a for a in self.asked if a.get("panel") == "find"]

    def finds_shown(self):
        """The show_panels for find performed."""
        return [a for a in self.shown if a.get("panel") == "find"]
    # Window.status_message: the same one bar (a window's own, find-all
    # v3.12 finding 14; this harness has one window in front).
    def status_message(self, text): sublime.status_message(text)
    # Fresh handles, as Sublime's are (sublime.Fresh).
    def views(self, include_transient=False): return [sublime.fresh(v) for v in self._views]
    def active_panel(self): return self.panel
    def active_sheet(self):
        view = self.active_view()
        return view.sheet() if view is not None and view.sheet_id() else None

    def show_input_panel(self, caption, initial, done, change, cancel):
        """An input panel -- PdfPane's prompt, Go to page, anybody's: it
        takes the find panel's place, and runs no show_panel."""
        self.prompts.append((caption, initial))
        self.panel = "input"
        widget = Widget(self, initial)
        widget.element = lambda: "input:input"
        self.inputs.append((widget, done, cancel))
        if self.activate_input == "inside":
            self.focused = widget
            listener.on_activated(widget)
        return widget

    def input_activated(self):
        """The last input panel's field, activated after the call returned
        (activate_input "after"); nothing for the other models."""
        if self.activate_input == "after":
            self.focused = self.inputs[-1][0]
            listener.on_activated(self.inputs[-1][0])
    def focus_view(self, view):
        self.focused = view
        listener.on_activated(view)

    # The view holding the keyboard, and the TAB in front: measured on 4213,
    # window.active_view() stays the tab in front while a widget -- the
    # find field, the console, the palette, an output panel -- has the
    # focus (memory sublime-phantom-facts, 2026-09-11 and 2026-10-17). Until
    # the attack on X-FIND-NOTARGET's rule (2026-11-30) this fake answered
    # the focused widget, and a row built on that passed for the fake's
    # reason (the restart's take).
    _focused = None
    _front = None

    @property
    def focused(self):
        return self._focused

    @focused.setter
    def focused(self, view):
        self._focused = view
        if view is not None and view.sheet_id():
            self._front = view

    def active_view(self):
        front = self._front
        if front is None or all(v.id() != front.id() for v in self._views):
            front = self._views[-1] if self._views else None
        return sublime.fresh(front)
    # Whether it finds an unlisted panel is unmeasured (step 4); a panel
    # made here is found, as a fresh handle.
    def find_output_panel(self, name):
        return sublime.fresh(self.panels.get(name))

    def create_output_panel(self, name, unlisted=False):
        self.created.append(name)
        panel = self.panels[name] = Panel(self)
        return panel

    # Sublime's OTHER find-family panels, each a surface of its own: ONE
    # panel slot, and one input per panel, spelled as element() spells it
    # (findui._FIND_FAMILY). Modelled since the swap of 2026-09-23, whose
    # whole case is "one of these is up over a code tab".
    PANEL_INPUTS = {"replace": "replace:input:find",
                    "incremental_find": "incremental_find:input",
                    "find_in_files": "find_in_files:input:find"}

    def open_find_family(self, name, text=""):
        """One of them opened: through run_command, so the hooks see it,
        and with its own input focused, as the editor focuses it. Returns
        the input, or None when a hook replaced the show_panel."""
        self.run_command("show_panel", {"panel": name})
        if self.panel != name:
            return None
        widget = Widget(self, text)
        widget.element = lambda: Window.PANEL_INPUTS[name]
        self.focus_view(widget)
        return widget

    def run_command(self, name, args=None):
        """A command from a key or a plugin: the hooks see it first.

        A show_panel the hook answers with a show_panel is W0-c's rewrite
        (le-rig11, measured): Sublime runs the pre-hook again with the new
        arguments, then performs it -- one command, recorded once. Any
        other replacement is recorded by name and not run, as before."""
        self.commands.append(name)
        if name == "show_panel":
            self.asked.append(dict(args or {}))
        replaced = None
        if name != "show_panel" or self.plugin_show_hooked:
            replaced = listener.on_window_command(self, name, args)
            if replaced is not None and name == "show_panel" \
                    and replaced[0] == name:
                args = replaced[1]
                again = listener.on_window_command(self, name, args)
                if again is not None:
                    REDISPATCH_ANSWERED.append((args, again))
                replaced = None
        if replaced is not None:
            self.commands.append(replaced[0])
            return
        if name == "show_panel":
            self.shown.append(dict(args or {}))
            up = self.panel == "find"
            before = self.wrap
            if "wrap" in (args or {}):
                self.wrap = bool(args["wrap"])
            if self.wrap != before:
                self.flips.append((before, self.wrap, up))
            self.panel = args["panel"]
            if self.panel == "find":
                self.fake.opened()
                # The field's whole text selected, as show_panel selects it
                # (le-rig8 S0-F; le-rig11 S0-RESHOW (k): (3, 3) -> (0, 3)).
                field = self.fake.widget
                field.sel().clear()
                field.sel().add(sublime.Region(0, len(field.text)))
                if up and self.wrap and not before:
                    # W0-a(ii), W0-c: Wrap OFF -> ON with the panel already
                    # up re-searches once, from the find start show_panel
                    # just set, before the command returns.
                    self.fake.research()
                self.focused = self.fake.widget
                if self.activate_on_show:
                    listener.on_activated(self.fake.widget)
        elif name == "toggle_wrap":
            self.wrap = not self.wrap
        elif name == "hide_panel":
            self.panel = None
        elif name == "pdf_pane_no_replace":
            # A window command of OURS, dispatched by name as Sublime
            # dispatches one: findui._swap_panel runs it through the
            # window, so what the probe measures has to be the command
            # running and not its name in a list.
            P.PdfPaneNoReplaceCommand(sublime.fresh(self)).run(
                **(args or {}))
        elif name in D.KEY_VERBS:
            self.fake.find(name)


class Widget:
    """A panel's input. Not in window.views(), like the real one.

    `is_widget` is set, as Sublime sets it on every widget: without it
    findui.note_active fell through to its TAB branch for any widget whose
    element() it did not know, made the window's target None and pulled the
    suffix out from under the tab -- so a check about a foreign panel was
    measuring a target change instead (review, 2026-09-23). `element()` is
    the find panel's here; a probe overrides it for another panel's input.
    """
    _next = [500]

    def __init__(self, window, text=""):
        self._window, self.text = window, text
        self._id = Widget._next[0]
        Widget._next[0] += 1
        self._s = sublime._Settings()
        self._s.set("is_widget", True)
    def id(self): return self._id
    # Its own buffer, as a real widget's (on_deactivated reaches
    # matches.deactivated, which asks it).
    def buffer_id(self): return 100000 + self._id
    def sheet_id(self): return 0            # a widget (pwfocus's view_kind)
    def sheet(self): return None
    def window(self): return self._window
    def is_valid(self): return True
    def element(self): return "find:input"
    def is_read_only(self): return False     # an input is written to
    def is_loading(self): return False
    def file_name(self): return None
    def settings(self): return self._s
    def size(self): return len(self.text)
    def substr(self, region): return self.text[region.begin():region.end()]

    # The field's selection (fopt-save's keep_field reads and puts it
    # back): a caret after the text until something sets it -- show_panel
    # selects the whole text (Window.run_command), FakeFind.type leaves the
    # caret after what it typed, a click places one (f_step "field click").
    _selection = None

    def sel(self):
        if self._selection is None:
            self._selection = WidgetSel([sublime.Region(len(self.text))])
        return self._selection

    def caret(self, point):
        """A caret at `point`, as a click in the field places one."""
        self.sel().clear()
        self.sel().add(sublime.Region(point))

    def selected(self):
        return [(r.a, r.b) for r in self.sel()]


class WidgetSel(list):
    """A widget's Selection: clear and add, as sublime.Selection's."""
    def clear(self): del self[:]
    def add(self, region): self.append(region)


class FakeFind:
    """Sublime's find panel, as far as the dev rig measured it.

    ONE find start per view, `view.points["find start"]`, where rule S puts
    it (F-OPT; INFERRED from the rig's landings, le-rig4, le-rig6 and
    le-rig8 -- the start itself is never seen): show_panel sets it to the
    selection's begin (opened()); every change of the field sets it to the
    selection's begin BEFORE PdfPane's on_modified splices (type()); and
    every edit moves it, by BufferView's map for named points, which pushes
    a point at an insertion point past the new text (le-rig8 S0-D6). As-
    you-type and a toggle's re-search start there, forward, wrapping; a
    toggle never moves it (S0-B and S0-C read: a toggle and Find Prev leave
    it, INFERRED from the reads). Find searches forward from the selection's
    larger end, Find Prev back from its smaller; a folded match is unfolded
    to show it (rule 2), and the found line is centred and the match
    scrolled across to (rules 3 and 4).

    Wrap (Wrap ON in PdfPane tabs, docs/PLAN.md), measured behaviour only:
    every search here uses the window's Wrap (Window.wrap) -- a toggle's
    re-search, typing, the Find and Find Prev buttons; Find All searches
    the whole buffer anyway. Rule S with Wrap off predicted S0-D1 to D4 and
    D8 (le-rig8), so those routes' wrap-off results are measured ones. A
    show_panel whose `wrap` turns Wrap OFF -> ON with the find panel up
    re-searches once from the find start it set (research(); le-rig11
    W0-a(ii), W0-c; that it searches with the new Wrap is INFERRED).
    click_wrap() is the button: no command, no hook, no re-search -- the
    click's own re-search has no known rule (le-rig8 s0a: ON -> OFF 8 of
    16, OFF -> ON 16 of 16 but always after an unread alt+c).

    A save (lose_start(), the f_step "pre-save"): until the next
    show_panel or field change, a toggle re-searches from the view
    selection's begin. That is one start consistent with le-rig8's four
    save rows, whose toggles after the relay landed in the current set
    (S0-SAVE(b), S0-D6(c), S0-D7, S0-D7w): INFERRED, H-T; an untracked copy
    taken at the save (H-S) fits them too, and neither is a mechanism. That
    opened() re-takes the start after a save is the relay's re-show's
    premise (fopt-save), built in here: le-rig11 S0-RESHOW measured it for
    Sublime's own show_panel. For PdfPane's own in the relay's tick
    le-rig17 R-SAVE found it did not, and a second re-show re-took it at
    ~+2.1 s after the save but at none up to ~+0.64 s (le-rig18);
    `lost_survives_shows` models that (R2's rows), and is 0 for every row
    before them.

    Not modelled: the measured exception to rule S that has no known
    mechanism -- S0-D9's read after the host went back twice and then
    forward -- nor, with Wrap off, D5's second toggle and D6(b). A
    mechanism made up for them would be a guess. Nothing here knows what
    PdfPane is.
    """

    def __init__(self, window, widget):
        self.window, self.widget = window, widget
        window.fake = self
        self.options = T.PLAIN
        self.landings = 0
        self.late = 0                   # ticks before a landing is reported
        self.applied_late = False       # the landing itself waits that long
        self.drop_events = 0            # landings whose event never comes
        self.poll_first = False         # the poll ticks before the handler
        self.lost = set()               # view ids whose start a save took
        # The save's lost start survives the next `lost_survives_shows`
        # show_panels (INFERRED from le-rig18: a re-show at <= +0.64 s
        # after the save did not re-take it, one at ~+2.1 s did; mechanism
        # unknown). 1: R's re-show does not re-take it; 2: R2's first
        # does not either (design detail 4). 0: the next show_panel
        # re-takes it, as every row before R2's assumes.
        self.lost_survives_shows = 0

    def view(self):
        return F.target_of(self.window)

    # "In Selection", the one find-panel option PdfPane cannot see: the
    # button dispatches no command, and nothing reaches a hook. Round 21
    # measured a TOGGLE's re-search staying inside the parked selection;
    # his 2026-09-23 run on build 4213 found Find, Find Prev and enter
    # clamped the same way, which falsifies round 21's "Find lands
    # normally with it on". So it clamps every search here, and wraps
    # inside the park, which is what makes a landing in the current set the
    # ordinary case rather than a curiosity.
    in_selection = False

    def _plain(self, start, reverse, wrap):
        o = self.options
        return STAND_IN.search(self.view().text, self.widget.text, start,
                               not o.regex, not o.case, o.whole_word,
                               reverse, wrap)

    def search(self, start, reverse=False, wrap=None):
        if wrap is None:
            wrap = self.window.wrap
        if not self.in_selection:
            return self._plain(start, reverse, wrap)
        sel = self.view().selection[0]
        lo, hi = min(sel.a, sel.b), max(sel.a, sel.b)
        tries = [min(start, hi) if reverse else max(start, lo)]
        if wrap:
            tries.append(hi if reverse else lo)
        for pos in tries:
            found = self._plain(pos, reverse, False)
            if found and found[0] >= lo and found[1] <= hi:
                return found
        return None

    def land(self, regions):
        self.landings += 1
        if self.applied_late:
            later(lambda: self._apply(regions), self.late)
        else:
            self._apply(regions)

    def _apply(self, regions):
        view = self.view()
        v = V.viewer_of(view)           # a clone's: its tab's
        view.selection[:] = [sublime.Region(a, b) for a, b in regions]
        view.unfold(sublime.Region(regions[0][0], regions[-1][1]))
        row = view.text.count("\n", 0, regions[0][0])
        # Centred by the view's own rows: a clone's are its own.
        top = view.row_tops(row) if view.row_tops is not None \
            else v.layout.offsets()[row]
        view.set_viewport_position((250.0, max(0.0, top - 400.0)))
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

    def lose_start(self):
        """A save: until the next opened() or type(), a toggle re-searches
        from the selection's begin (INFERRED, H-T; the class docstring)."""
        view = self.view()
        if view is not None:
            self.lost.add(view.id())

    def opened(self):
        """show_panel: the find start at the selection's begin -- unless
        the save's lost start survives this one (lost_survives_shows)."""
        view = self.view()
        if view is not None:
            sel = view.selection[0]
            view.points["find start"] = min(sel.a, sel.b)
            if view.id() in self.lost and self.lost_survives_shows:
                self.lost_survives_shows -= 1
            else:
                self.lost.discard(view.id())

    def research(self):
        """Sublime's re-search of the field's query from the find start,
        which it leaves where it is; in a tab where Sublime never recorded
        one, from its caret (an assumption). A toggle's, and a show_panel's
        that turns Wrap on with the panel up. Nothing over a window with no
        target: a code tab's text is not modelled."""
        view = self.view()
        if view is None:
            return
        sel = view.selection[0]
        if view.id() in self.lost:
            found = self.search(min(sel.a, sel.b))
        else:
            found = self.search(view.points.get("find start",
                                                max(sel.a, sel.b)))
        if found:
            self.land([found])

    def click_wrap(self):
        """A click on the Wrap button: it flips, and that is all that is
        modelled (no command, no hook, no re-search). The new state."""
        self.window.wrap = not self.window.wrap
        return self.window.wrap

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
        """The option flipped, then Sublime's re-search (research())."""
        self.options = self.options._replace(
            **{flag: not getattr(self.options, flag)})
        self.research()

    def keystroke(self, chars):
        """`chars` typed into the field where its selection is: a selected
        range replaced, at a caret inserted, the caret left after them; then
        what type() does with the new text. type() itself sets the whole
        text, which every row before fopt-save passes."""
        text = self.widget.text
        region = self.widget.sel()[0]
        lo, hi = min(region.a, region.b), max(region.a, region.b)
        self.type(text[:lo] + chars + text[hi:])
        self.widget.caret(lo + len(chars))

    def type(self, text, lands=True):
        """A change of the field: the find start taken from the selection
        first, then PdfPane's on_modified (whose splices move it), then the
        search from it. `lands` False: the search finds nothing, as the
        first keystroke into an empty field never landed (step 0, item 6)."""
        view = self.view()
        self.widget.text = text
        self.widget.caret(len(text))
        sel = view.selection[0]
        view.points["find start"] = min(sel.a, sel.b)
        self.lost.discard(view.id())
        listener.on_modified(self.widget)
        if not text:
            # Clearing the query moves the view with no landing (item 2).
            view.set_viewport_position((0.0, view.y + 777.0))
            return
        if not lands:
            return
        found = self.search(view.points["find start"])
        if found:
            self.land([found])


def tab(window, clone_of=None):
    """A PDF tab in `window` -- or, given `clone_of`, a second view on that
    tab's buffer, a clone, with a Viewer of its own."""
    view = clone_of.clone() if clone_of is not None else BufferView()
    view._window = window
    window._views.append(view)
    # Both keys, as prepare_view writes them together (find fix D8, F8),
    # one file per tab.
    path = "/tmp/x%d.pdf" % view.id()
    view.settings().set("pdf_pane", True)
    view.settings().set("pdf_pane_path", path)
    v = V.Viewer(view, path, FakeBackend())
    v.ps = RealPhantomSet(view, "pdfpane")
    v.layout = Layout([Box() for _ in range(N)], chrome=24.0)
    v.layout.set_width(800)
    v.width = 800
    v.layout.offsets()
    # The layout's own height, so a scroll stops near where Sublime's
    # would; the view's real bottom a few px above the estimate from it.
    view.extent = (800.0, v.layout.total_height())
    view.bottom_margin = 3.0
    # And the rows that extent is the sum of: the Layout's, followed as it
    # changes (the reload-place design's fixture class, 9.1). A callable,
    # as Scene._apply centres by view.row_tops.
    view.row_tops = (lambda row, v=v: v.layout.offsets()[
        min(row, len(v.layout.offsets()) - 1)])
    v.tab_place.visible = (0, 3)                  # current_page() is 0: not the reader's
    v._ranges = [v.tab_place.visible]
    # No reload from poll(), whatever lies at the path: it reloads on ANY
    # mtime change, so no claimed mtime can stop it, but it never reloads a
    # file it does not see whole.
    v._complete_on_disk = lambda: False
    # update_status is NOT stubbed out any more (2026-09-23): it is what
    # writes the page/zoom line, a keyed status, and the bar has to carry
    # the real thing for a check about a message surviving beside it to
    # mean anything.
    v.sync_wanted = lambda: None
    if clone_of is None:
        v.write_buffer()
    v.apply_phantoms()
    V.VIEWERS[view.id()] = v
    view.selection.changed = lambda: listener.on_selection_modified(view)
    # The viewer's three search entry points, recorded. A step "finds" a
    # match on HIT's page and reveals it with the real reveal_hit.
    v.calls = []

    def start(query, flags=None, page=None, place=None):
        v.calls.append(("start", query, flags, page))
        v.search = Session(query, flags)
        return ""

    def step(direction, place=None):
        v.calls.append(("step", direction))
        v._stepping = place                     # as step_search keeps it
        v.reveal_hit(HIT[direction], "a hit")   # text_rects, where set
        return ""

    v.start_search, v.step_search = start, step
    # Open for a tick, as a tab is by the time anything is pressed in it:
    # the poll has seen it laid out and settle() has run (fresh-open
    # landings, step 0: until then the poll records no reading of it). Not
    # a tab on a buffer some row hands it as it is: the row's own polls.
    if clone_of is None:
        v.poll()
        sublime.drain()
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
        # The window the reader works in is the active one, as in the
        # editor: sublime.active_window() is the stub's first window
        # (make_active), and a row about another window in front says so.
        sublime._windows.remove(self.window)
        sublime._windows.insert(0, self.window)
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
        """Where the wiring parks the selection; [] with nothing laid, so a
        check comparing against it fails by name rather than crashing the
        probe and hiding every check after it."""
        region = self.v.suffix_region()
        tab = F._TABS.get(self.view.id())
        if region is None or tab is None or self.v.decoys is None:
            return []
        current = self.v.decoys.current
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

# X-FIND-NOTARGET's net on findui's own path: Find > Find... from the menu
# -- show_panel for find, which reaches a pre-hook as the Find menu's
# measured rows do on 4213 (on_window_command with the panel focused,
# on_text_command with the tab focused; PLAN, "What the Find menu reaches on
# 4213": Find... itself unmeasured) -- over a PDF tab the window's record
# does not name: an activation PdfPane never heard, the record left on a
# code tab. (A fresh open is no longer that state: the record names the tab
# in front, Viewer or not -- the "fresh open" rows below.) The panel had no
# target: no suffix, no calibration, and its enter handed back to
# Sublime's find_next over the page lines. The pre-hook makes the tab the
# target, as Find, Find Next and Find All do. Revert: command_passing
# without note_active. Since 2026-12-16 Find... with the panel closed and
# the PDF tab focused is measured to reach the WINDOW hook (le-rig11 W0-m,
# 4213 + 4215), where part B of Wrap ON rewrites it; the text-hook route
# stays as X-FIND-NOTARGET's model and is the one part B leaves alone
# (X-FIND-TEXTHOOK, declared), with the fake's Wrap ON as on a fresh start.
for route in ("the window hook", "the text hook"):
    s = Scene(open_panel=False)
    unheard = BufferView()                      # a code tab
    unheard._window = s.window
    s.window._views.append(unheard)
    F.note_active(unheard)                      # the last activation heard
    s.window.focused = s.view                   # the PDF in front, unheard
    planted = F.target_of(s.window)
    s.window.activate_on_show = True            # the field, focused
    shown = {"panel": "find", "reverse": False}
    if route == "the text hook":
        listener.on_text_command(s.view, "show_panel", shown)
        s.window.plugin_show_hooked = False     # seen by that hook alone
    s.window.run_command("show_panel", shown)
    settle()
    target, host = F.target_of(s.window), s.v.host_page
    # And enter in the field searches the PDF (act), not Sublime's
    # find_next over the page lines.
    P.PdfPaneFindStepCommand(s.widget).run(None, forward=True)
    settle()
    check("X-FIND-NOTARGET (%s): the plant, no target before Find..."
          % route, planted is None, repr(planted))
    check("X-FIND-NOTARGET (%s): Find... from the menu makes the tab the "
          "target, lays the suffix on the reader's page and calibrates; "
          "enter searches the PDF" % route,
          same(target, s.view) and host == READER
          and s.window.commands.count("find_next") == 1
          and s.v.calls[:1] and s.v.calls[0][:2] == ("start", "lorem"),
          repr((target, host, s.window.commands, s.v.calls)))

# The cure's gate (the leftovers review's R3): only a window with NO target
# takes the hook's view. A target named by a command of ours run on a tab
# not in front -- the console's view.run_command("pdf_pane_find") on T1
# while T2 is the window's active view -- stays T1 through that command's
# own show_panel and through Find... from the menu after it. Revert: the
# gate removed (the hook's active view, T2, taken as the target).
s = Scene(open_panel=False)                     # T1, activated
view_t2, t2 = tab(s.window)
reader_at(view_t2, t2, 3)
s.window.focused = view_t2                      # T2 in front
listener.on_activated(view_t2)
P.PdfPaneFindCommand(s.view).run(None)          # the console, on T1
settle()
named = F.target_of(s.window)
s.window.run_command("show_panel", {"panel": "find", "reverse": False})
settle()
check("X-FIND-NOTARGET's gate: pdf_pane_find on T1 with T2 in front, then "
      "Find... from the menu: the target stays T1, T2 lays no suffix",
      same(named, s.view) and same(F.target_of(s.window), s.view)
      and s.v.host_page == READER and t2.host_page is None,
      repr((named, F.target_of(s.window), s.v.host_page, t2.host_page)))

# X-FIND-NOTARGET's rule, the panel's half at the landing (findui.viewer_ready,
# which Viewer._loaded calls: matches_probe FT-SWAP, FT-RESTART and
# E-RELOADFIELD run the real load). A fresh PDF opened in front of a code tab
# with the find panel up: the open activates the tab before its Viewer
# exists, so the record names it and target_of answers it from the birth;
# with no layout the re-show was dropped. At the landing -- a tick later, and
# only where it cannot steal (findui._may_land: the active window, its front
# sheet, the keyboard in the tab or the field) -- the panel is shown again
# over the tab: the suffix on the reader's page, one calibration, the focus
# handed back to the tab. Anywhere else it is OWED, and the view's next
# activation pays it. Behind another PdfPane tab the landing does nothing.
# Reverts: viewer_ready a no-op; its target check removed; _may_land always
# None (the A rows below); the owed half not paid (A2r).
def fresh_open(window, front=True):
    """A PDF tab whose activation (if `front`) came before its Viewer: the
    Viewer held back over the activation, then put in place (the birth).
    Its layout is the probe's: the landing is `ready(view)`."""
    view, v = tab(window)
    held = V.VIEWERS.pop(view.id())
    if front:
        window.focused = view
        listener.on_activated(view)             # the open's activation
    V.VIEWERS[view.id()] = held                 # the birth
    reader_at(view, v)
    return view, v


def ready(view, restored=False):
    """The landing's call, as Viewer._loaded makes it (`restored` for
    rebuild_views' tabs); nothing where the core has none (900fb23), and
    no `restored` where it takes none (the first prototype, 712fdc0)."""
    landing = getattr(F, "viewer_ready", None)
    if landing is None:
        return
    try:
        landing(view, restored=restored)
    except TypeError:
        landing(view)


def make_active(window):
    """`window` the active window (sublime.active_window(): the stub's
    first)."""
    sublime._windows.remove(window)
    sublime._windows.insert(0, window)


def code_tab(window):
    code = BufferView()
    code._window = window
    window._views.append(code)
    return code


def spy_focus(window):
    """Every focus_view `window` is asked for, by view id."""
    calls = []
    real = window.focus_view

    def focus_view(view):
        calls.append(view.id())
        real(view)
    window.focus_view = focus_view
    return calls


def panel_over_code(query="lorem"):
    """A window in front with the find panel up over a code tab: the Scene's
    own tab is the stand-in nobody looks at."""
    s = Scene(query=query, open_panel=False)
    make_active(s.window)
    code = code_tab(s.window)
    s.window.focused = code
    listener.on_activated(code)
    s.window.run_command("show_panel", {"panel": "find", "reverse": False})
    settle()
    return s, code


s, code = panel_over_code()
shown_before = len(s.window.shown)      # performed (P-1, Wrap ON)
fresh, fv = fresh_open(s.window)
born = F.target_of(s.window)
settle()
laid_at_birth = fv.host_page
ready(fresh)
settle()
check("fresh open, find panel up: the target from the birth, nothing laid "
      "before the landing",
      same(born, fresh) and laid_at_birth is None,
      repr((born, laid_at_birth)))
check("fresh open, find panel up: at the landing the panel is shown again, "
      "the suffix on the reader's page, one calibration, the focus the tab's",
      len(s.window.shown) == shown_before + 1
      and fv.host_page == READER
      and s.window.commands.count("find_next") == 1
      and same(s.window.focused, fresh),
      repr((s.window.commands, fv.host_page, s.window.focused)))

s = Scene()                                     # T1 the target, panel up
make_active(s.window)
calibrations = s.window.commands.count("find_next")
behind, bv = fresh_open(s.window, front=False)
ready(behind)
settle()
check("fresh open behind the target, find panel up: the landing re-shows "
      "nothing, lays nothing in it, and T1 keeps the target and its suffix",
      same(F.target_of(s.window), s.view) and bv.host_page is None
      and s.v.host_page == READER
      and s.window.commands.count("find_next") == calibrations,
      repr((F.target_of(s.window), bv.host_page, s.v.host_page)))

# A restart's or a plugin reload's background window, the find panel up:
# findui has no record of it, and its front tab's landing takes the window's
# active view as the RECORD ONLY. window.active_view() answers the tab even
# while the field has the keyboard (4213, measured), so it says nothing about
# the focus: no _FOCUS is written, nothing is shown or focused; the half is
# owed, and the tab's own activation pays it. (Rev 1 took the focus as the
# tab's and re-showed: the attacks' A4b and E-RELOADFIELD.) Reverts: the take
# acting (A4b's red); the owed half not paid.
s = Scene()
make_active(s.window)
F.forget_window(s.window)                       # this generation heard nothing
s.window.activate_on_show = True                # the re-show focuses the field
s.v.clear_suffix()
calls = spy_focus(s.window)
shows = s.window.commands.count("show_panel")
ready(s.view)
settle()
check("restart, find panel up: the landing takes the tab as the target and "
      "nothing else -- no focus record, no re-show, no focus_view",
      same(F.target_of(s.window), s.view)
      and F._FOCUS.get(s.window.id()) is None
      and s.window.commands.count("show_panel") == shows and calls == [],
      repr((F.target_of(s.window), F._FOCUS.get(s.window.id()),
            s.window.commands.count("show_panel") - shows, calls)))
s.window.focus_view(s.view)                     # the reader's click
settle()
check("restart, find panel up: the tab's activation pays the owed half -- "
      "its suffix on the reader's page, the keyboard the tab's",
      s.v.host_page == READER and same(s.window.focused, s.view),
      repr((s.v.host_page, s.window.focused)))

# The attack on the rule's targets (2026-11-30, attack-targets.md A1-A5):
# what the landing may act on when the reader is not looking at the view.

# A1. An IMAGE sheet clicked while a fresh PDF loads, the find panel up.
# Measured (memory sublime-phantom-facts, pwfocus rig 2026-10-31): clicking
# an image/HTML sheet activates nothing and active_view() is None.
s, code = panel_over_code()
fresh, fv = fresh_open(s.window)
settle()
s.window.focused = None
s.window.active_view = lambda: None             # the image sheet in front
calls = spy_focus(s.window)
shows = s.window.commands.count("show_panel")
calib = s.window.commands.count("find_next")
ready(fresh)
settle()
check("A1 image sheet in front at the landing: no re-show, no calibration, "
      "no focus_view on the PDF behind it",
      calls == [] and s.window.commands.count("show_panel") == shows
      and s.window.commands.count("find_next") == calib,
      repr((calls, s.window.commands.count("show_panel") - shows,
            s.window.commands.count("find_next") - calib, fv.host_page)))

# A2. A fresh PDF loading in W1 (find panel up there); the reader switches
# to W2 before it lands. Measured: a window switch activates the incoming
# window's front tab; focus_view on a view in a BACKGROUND window raises it
# (F5 rig 2026-11-23).
s, code = panel_over_code()
fresh, fv = fresh_open(s.window)
settle()
w2 = Window()
other = code_tab(w2)
w2.focused = other
make_active(w2)
listener.on_activated(other)                    # the window switch
calls = spy_focus(s.window)
shows = s.window.commands.count("show_panel")
ready(fresh)
settle()
check("A2 landing in a BACKGROUND window: no show_panel, no focus_view "
      "there (focus_view raises a background window, measured)",
      calls == [] and s.window.commands.count("show_panel") == shows,
      repr((calls, s.window.commands.count("show_panel") - shows)))
# A2r. Back to W1 (the window switch activates its front tab): the owed
# half runs now, in the window in front -- the suffix laid on the reader's
# page. Revert: note_active not paying the owed half.
make_active(s.window)
s.window.focused = fresh
listener.on_activated(fresh)
settle()
check("A2r back in W1: the owed half runs, the fresh tab's suffix is laid",
      fv.host_page == READER, repr(fv.host_page))

# A3. A plugin reload with the find panel up in a background window W1 (its
# PDF tab in front), the reader in W2. findui restarts empty; Sublime
# synthesizes ONE on_activated, for active_window().active_view()
# (sublime_plugin.load_module, 4213's and 4215's Lib/python314, line 434);
# rebuild_views then lands each tab, restored.
s = Scene()                                     # W1: T, find panel up
w2 = Window()
other = code_tab(w2)
w2.focused = other
make_active(w2)
F.forget_window(s.window)
F.forget_window(w2)
held = V.VIEWERS.pop(s.view.id())
listener.on_activated(other)                    # the synthesized activation
V.VIEWERS[s.view.id()] = held
s.window.focused = s.view
s.v.clear_suffix()
calls = spy_focus(s.window)
shows = s.window.commands.count("show_panel")
ready(s.view, restored=True)
settle()
check("A3 reload, find panel up in a BACKGROUND window: its landing does "
      "not show_panel or focus_view there",
      calls == [] and s.window.commands.count("show_panel") == shows,
      repr((calls, s.window.commands.count("show_panel") - shows,
            F.target_of(s.window))))

# A4. A plugin reload in the ACTIVE window while the find FIELD holds the
# keyboard. window.active_view() answers the TAB while the field has the
# focus (4213, measured), so the synthesized on_activated is the tab's: the
# record says "tab" though the field has the keyboard. The reload's landing
# is restored, so it owes. Revert: viewer_ready ignoring `restored`.
s = Scene()                                     # ctrl+f: the field focused
make_active(s.window)
field_before = s.window.focused
F.forget_window(s.window)
held = V.VIEWERS.pop(s.view.id())
listener.on_activated(s.window.active_view())   # synthesized: the tab
V.VIEWERS[s.view.id()] = held
s.v.clear_suffix()
ready(s.view, restored=True)
settle()
check("A4 reload with the field focused: the keyboard stays in the field",
      same(s.window.focused, field_before)
      and not same(s.window.focused, s.view),
      repr((field_before, s.window.focused, F._FOCUS.get(s.window.id()))))

# A4b. The take itself (no record: a background window, or a restart's
# unfocused window) with the field focused in that window: active_view()
# answers the tab, so the take happens; it writes no _FOCUS.
s = Scene()
w2 = Window()
other = code_tab(w2)
w2.focused = other
make_active(w2)
F.forget_window(s.window)
s.v.clear_suffix()
ready(s.view)
settle()
check("A4b take with the field focused: _FOCUS is not invented as 'tab'",
      F._FOCUS.get(s.window.id()) != "tab",
      repr((F._ACTIVE.get(s.window.id()), F._FOCUS.get(s.window.id()),
            s.window.focused)))

# A5 (declared, X-REPLACE-INPUTS' exception): a Split View clone in front
# while its tab LOADS is no target -- viewer_of(clone) answers None until the
# tab's layout exists (viewer.py viewer_of) -- so ctrl+h and Quick Find over
# it are Sublime's until the landing (FT-CLONE). The tab itself is answered.
# A pin of the declaration, green on 900fb23 too.
s = Scene(open_panel=False)
clone = s.view.clone()
clone._window = s.window
s.window._views.append(clone)
real = P.PdfPaneListener()
s.window.focused = clone
listener.on_activated(clone)
control = (V.viewer_of(clone) is s.v, same(F.target_of(s.window), clone),
           real._replace_instead(s.window, clone, "show_panel",
                                 {"panel": "replace"}))
layout, s.v.layout = s.v.layout, None           # the tab loading
loading = (V.viewer_of(clone), F.target_of(s.window),
           real._replace_instead(s.window, clone, "show_panel",
                                 {"panel": "replace"}),
           real._find_instead(s.window, clone, "find_under",
                              "pdf_pane_find_unsupported",
                              "pdf_pane_find_first"))
s.window.focused = s.view
listener.on_activated(s.view)
tab_loading = real._replace_instead(s.window, s.view, "show_panel",
                                    {"panel": "replace"})
s.v.layout = layout
check("A5 control: a clone of a LOADED tab is the target, ctrl+h answered",
      control[0] and control[1] and control[2] is not None, repr(control))
check("A5 the TAB loading: ctrl+h answered by PdfPane",
      tab_loading is not None, repr(tab_loading))
check("A5 a CLONE in front of a LOADING tab: no target, ctrl+h and Quick "
      "Find Sublime's (declared in X-REPLACE-INPUTS)",
      loading[1] is None and loading[2] is None and loading[3] is None,
      repr(loading))
make_active(s.window)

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
      v.tab_place.last_position == s.reader, repr(v.tab_place.last_position))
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
# Every verb a landing can mean. "first" is Find All Under's, from its key
# or the command hook only: from the Find menu it lands, and several regions
# are Find All (step 6).
LANDING_VERBS = [verb for verb in F.VERBS if verb != "first"]
check("every verb but Find All Under's has a landing",
      sorted(LANDINGS) == sorted(LANDING_VERBS), repr(sorted(LANDINGS)))
differ = []
for verb in LANDING_VERBS:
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
      v.host_page == READER and v.decoys.query == "l"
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
current_end = region.begin() + s.v.decoys.current.end \
    if region is not None else None
check("and collapses the selection to the current set's end",
      s.selection() == [(current_end, current_end)], repr(s.selection()))
opened = s.window.commands.count("show_panel")
P.PdfPaneFindNextCommand(view).run(None, forward=True, from_key=True)
settle()
check("F3 after escape re-finds the field's query",
      v.calls[:1] == [("start", "lorem", T.PLAIN, v.tab_place.remembered_page())]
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
      s.v.calls == [("list",)]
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
      view.y == bottom and v.tab_place.restore.target is None
      and sum("lost its retry" in t for t in F.TRACE) == lost,
      "y %r, bottom %r" % (view.y, bottom))
check("and the position remembered is one the view can take",
      v.tab_place.last_position[1] <= view.extent[1] - view.viewport_extent()[1],
      repr(v.tab_place.last_position))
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
check("and none of them is an anomaly",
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
def fails_once(direction, place=None):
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
shown = len(s.window.shown)              # performed (P-1, Wrap ON)
s.window.panel = "find"                 # Find > Find... from the menu
s.fake.opened()
listener.on_activated(s.widget)
for _ in range(20):
    sublime.drain()
check("a re-show no hook sees does not re-show again and again",
      len(s.window.shown) - shown <= 1,
      "%d shows" % (len(s.window.shown) - shown))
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
      v.tab_place.last_position == (0.0, 3000.0), repr(v.tab_place.last_position))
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
second = [p for p in s.v.decoys.next.variants if p.copy == 2][0]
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
# THE option's one model (FakeFind.in_selection), not a landing built by
# hand to look like one: two models of the same thing drift, and this one
# had the clamp written into the check rather than into the panel.
s.fake.in_selection = True
del F.TRACE[:]
s.fake.find("find_prev")
settle()
lines = [t for t in F.TRACE if t.startswith("landing")]
check("In Selection's Find Prev with the panel open stays an anomaly (X3)",
      lines and "anomaly=True" in lines[0], repr(lines[:1]))
s.fake.in_selection = False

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
shown = len(s.window.shown)              # performed (P-1, Wrap ON)
s.window.panel = "find"                 # Find > Find... from the menu
s.fake.opened()
listener.on_activated(s.widget)
settle()
check("a re-show the hook sees calibrates exactly once",
      F._state(s.window).calibrations == calibrations + 1
      and len(s.window.shown) == shown + 1,
      "%d calibrations, %d shows"
      % (F._state(s.window).calibrations - calibrations,
         len(s.window.shown) - shown))

# -- clones: two views on one buffer, a Viewer each (point 7) --------------

def park_of(view, v):
    """Where the wiring parks the selection in `view`: reversed over the
    current set of the decoys its tab laid."""
    region, lay = v.suffix_region(), v.decoys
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
          s.v.tab_place.last_position == (0.0, 2000.0), repr(s.v.tab_place.last_position))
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
          s.v.tab_place.last_position == where, repr(s.v.tab_place.last_position))
    del s.v.calls[:]
    F.act(s.window, "next")                 # F3 in window 1
    settle()
    check("F3 in window 1 takes the hidden line back, and searches %s" % mode,
          s.v.owns_suffix(s.view) and s.v.host_text == s.v.decoys.text
          and s.v.calls[:1] and s.v.calls[0][0] == "start",
          "owns %s, calls %r" % (s.v.owns_suffix(s.view), s.v.calls))
    P.PdfPaneFindCommand(view_b).run(None)  # window 2 takes it once more
    settle()
    host = b._host
    s.v.reveal_hit(1, None)                 # window 1's search, a late hit
    check("a late hit in window 1 leaves window 2's hidden line alone %s"
          % mode, b.owns_suffix(view_b) and b._host == host, repr(b._host))

# -- C6b: find in a clone, which has no Viewer of its own (design 2.6b) ------
#
# One Viewer per buffer: the clone's find is laid by the tab's Viewer, for
# the clone. The search and its hits are the buffer's; the step, the park,
# the restore and the landing are the clone's. Reverts: the owner the
# Viewer's own view (the clone's landing unread, its step moves the tab);
# the step revealed in the tab.
s = Scene()                             # tab A, the panel up over it
view_c = s.view.clone()                 # its Split View, no Viewer
view_c._window = s.window
s.window._views.append(view_c)
view_c.settings().set("pdf_pane_view", True)
view_c.extent = s.view.extent
view_c.bottom_margin = 3.0
# Dressed as the tab (F-DRESS): its rows are the tab's Layout's.
view_c.row_tops = lambda row: s.v.layout.offsets()[row] \
    if row < N else s.v.layout.total_height()
view_c.selection.changed = lambda: listener.on_selection_modified(view_c)
listener.on_activated(view_c)
settle()
tab_at = s.view.viewport_position()
check("C6b: the clone becomes the find panel's target, through the tab's "
      "Viewer", F._same_view(F.target_of(s.window), view_c)
      and V.viewer_of(view_c) is s.v, repr(F.target_of(s.window)))
del s.v.calls[:]
F.act(s.window, "next")                 # F3 in the clone
settle()
check("C6b: F3 in the clone lays the decoys for the clone and steps it; "
      "the tab unmoved", s.v.owns_suffix(view_c)
      and not s.v.owns_suffix(s.view)
      and ("step", 1) in s.v.calls
      and view_c.viewport_position()[1] >= s.v.layout.offsets()[HIT[1]] - 600.0,
      repr((s.v._shared.owner, view_c.id(), s.v.calls,
            view_c.viewport_position())))
check("C6b: ... and the tab stays where it was", s.view.viewport_position()
      == tab_at, repr((s.view.viewport_position(), tab_at)))
del s.v.calls[:]
s.fake.button("find_next")              # Sublime's own Find, in the clone
settle()
check("C6b: a landing in the clone is read there and steps it",
      ("step", 1) in s.v.calls and s.view.viewport_position() == tab_at,
      repr(s.v.calls))
# W1: a splice laid for the clone moves the tab's wiring's points too.
spliced = []
tab_wiring = F._TABS[s.view.id()]
real_spliced = tab_wiring.spliced
tab_wiring.spliced = lambda a, b, n: (spliced.append((a, b, n)),
                                      real_spliced(a, b, n))[1]
F._lay(s.window, view_c, s.v, "ipsum", 3)
settle()
del spliced[:]                          # the line is the clone's now
F._lay(s.window, view_c, s.v, "lorem", 3)
settle()
del tab_wiring.spliced
check("C6b (W1): a splice of the clone's line reaches the tab's wiring",
      spliced and s.v.owns_suffix(view_c), repr(spliced))
# V1: a save's pre takes the line away; at X's end it is laid again for
# the view it was laid for, the clone.
s.v.clear_suffix(relay=True)
gone = s.v.host_page is None
V.relay_host(s.view)
settle()
check("C6b (V1): after a save's gap the line is laid again for the clone",
      gone and s.v.host_page is not None and s.v.owns_suffix(view_c),
      repr((gone, s.v.host_page, s.v._shared.owner)))
# C2: a search that names no page -- the fallback prompt's -- starts from
# the clone's own page, not the tab's.
view_c.set_viewport_position((0.0, s.v.layout.offsets()[7] + 100.0))
s.v.poll()
prompt = F.Prompt(s.window)
prompt.target_id = view_c.id()
del s.v.calls[:]
prompt.search_for(s.v, "lorem")
settle()
starts = [call for call in s.v.calls if call[0] == "start"]
check("C6b (C2): the prompt's search in the clone starts from the clone's "
      "page", starts[:1] and starts[0][3] == 7
      and s.v.tab_place.remembered_page() != 7, repr(starts))
listener.on_activated(s.view)           # back to the tab
settle()
del s.v.calls[:]
F.act(s.window, "next")
settle()
check("C6b: F3 back in the tab lays them for the tab again",
      s.v.owns_suffix(s.view) and not s.v.owns_suffix(view_c)
      and ("step", 1) in s.v.calls, repr(s.v._shared.owner))

# -- step 6: the edge cases ---------------------------------------------------

check("no scenario above went to the prompt: strays, calibration, clones, "
      "two windows, a reload, late delivery in every mode",
      not FALLBACKS and not F._FALLBACK, repr(FALLBACKS[:2]))

import contextlib, io


def pinned(view, y):
    """Sublime puts the view back on the found line after every set of
    ours: the model of step 0, item 1 broken. Undone with unpin()."""
    real = type(view).set_viewport_position
    view.set_viewport_position = lambda p, animate=True: real(view, (p[0], y))


def unpin(view):
    del view.set_viewport_position


def signal_message(message):
    return message == ("PdfPane: Sublime's find panel behaved in a way build "
                       "4213 on Linux was not measured for; this tab uses "
                       "PdfPane's find prompt")


# The first signal: a view restore that loses its retry too, in every
# delivery mode.
for late, ticks in [(None, 1)] + LATE:
    mode = how(late, ticks) if late else "(in the call)"
    s = Scene(late=late, ticks=ticks).walking()
    view, v = s.view, s.v
    pinned(view, max(0.0, v.layout.offsets()[v.host_page] - 400.0))
    del STATUS[:]
    console = io.StringIO()
    with contextlib.redirect_stdout(console):
        s.fake.button("find_next")
        settle()
    unpin(view)
    check("a restore that loses its retry sends the tab to the prompt %s"
          % mode, F.fell_back(view) and v.host_page is None
          and s.v.decoys is None, repr(FALLBACKS[-1:]))
    check("saying so with the build and the OS, the evidence in the console "
          "%s" % mode, any(signal_message(m) for m in STATUS)
          and "lost its retry too" in console.getvalue(), repr(STATUS[-2:]))
    check("and the find panel over it closes, the highlights kept %s" % mode,
          s.window.panel != "find" and v.search is not None,
          repr(s.window.panel))

# What a tab on the prompt then does (the last of those, applied late).
s_fell, view_fell, v_fell = s, view, v
del v.calls[:]
shown = s.window.commands.count("show_panel")
P.PdfPaneFindCommand(view).run(None)
settle()
check("on the prompt, ctrl+f opens the prompt and not Sublime's panel",
      len(s.window.prompts) == 1 and s.window.panel == "input"
      and s.window.commands.count("show_panel") == shown
      and v.host_page is None, repr(s.window.prompts))
P.PdfPaneFindNextCommand(view).run(None, forward=True, from_key=True)
settle()
check("and F3 in the tab walks the search there is, as before B'",
      v.calls == [("step", 1)] and v.host_page is None, repr(v.calls))
del v.calls[:]
s.window.panel = "find"                 # the Find menu's Find...
s.fake.opened()
listener.on_activated(s.widget)
s.fake.type("lorem ipsum", lands=False)
finds = s.window.commands.count("find_next")
P.PdfPaneFindStepCommand(s.widget).run(None, forward=True)
settle()
check("and Sublime's panel over it lays nothing and searches nothing",
      v.host_page is None and v.calls == [], repr(v.calls))
check("its enter handed back to Sublime's own find_next",
      s.window.commands.count("find_next") == finds + 1,
      repr(s.window.commands[-3:]))
prompts = len(s.window.prompts)
P.PdfPaneNoReplaceCommand(s.window).run()
check("and the replace panel over it opens the prompt too",
      len(s.window.prompts) == prompts + 1, repr(s.window.prompts))
native_tab = Scene()
check("\"Try the native find panel again\" is offered there, and only there",
      P.PdfPaneFindNativeAgainCommand(view).is_enabled()
      and not P.PdfPaneFindNativeAgainCommand(native_tab.view).is_enabled())
s.window.run_command("hide_panel")
del STATUS[:]
P.PdfPaneFindNativeAgainCommand(view).run(None)
P.PdfPaneFindCommand(view).run(None)
settle()
check("and brings the panel back: ctrl+f is Sublime's, with its decoys",
      not F.fell_back(view) and s.window.panel == "find"
      and v.host_page is not None
      and STATUS[:1] == ["PdfPane: this tab uses Sublime's find panel "
                         "again"], repr(STATUS[:1]))

# The second signal: a typed landing away from where rule 1 predicts it.


def unreproducible_landing(s, query):
    """A real match of the query that no start of the decoder's reproduces,
    which is what a real rule-1 violation looks like: the second copy of
    the first next-set variant it matches. A Find from the park stops at
    the first copy, so this is not a Find click's landing either."""
    region, lay = s.v.suffix_region(), s.v.decoys
    first = STAND_IN.search(s.view.text, query,
                            region.begin() + lay.next.start,
                            True, True, False, False, wrap=False)
    return STAND_IN.search(s.view.text, query, first[1], True, True, False,
                           False, wrap=False)


for late, ticks in ((None, 1), ("all", 1), ("all", 2)):
    mode = how(late, ticks) if late else "(in the call)"
    s = Scene(query="", late=late, ticks=ticks)
    view, v = s.view, s.v
    fallbacks = len(FALLBACKS)
    s.fake.type("lorem", lands=False)
    with contextlib.redirect_stdout(io.StringIO()):
        s.fake.land([unreproducible_landing(s,"lorem")])
        settle()
    check("the first typed landing away from rule 1's origin: the prompt %s"
          % mode, F.fell_back(view) and len(FALLBACKS) == fallbacks + 1
          and "rule 1's origin" in FALLBACKS[-1] and v.host_page is None,
          repr(FALLBACKS[fallbacks:]))
    check("with nothing searched from it, and the view put back %s" % mode,
          v.calls == [] and view.viewport_position() == s.reader,
          "%r %r" % (v.calls, view.viewport_position()))
    check("and the find panel over it closes %s" % mode,
          s.window.panel != "find", repr(s.window.panel))

# The same landing after the keystroke's own restore has held and gone,
# more than 16 ms after the keystroke: the landing's own restore is then
# all that puts the view back.
s = Scene(query="")
view = s.view
s.fake.type("lorem", lands=False)
sublime.drain()                         # the keystroke's restore: set...
sublime.drain_delayed(limit=1)          # ...and held at +16
held = s.v.tab_place.restore.target is None
with contextlib.redirect_stdout(io.StringIO()):
    s.fake.land([unreproducible_landing(s,"lorem")])
    settle()
check("and a typed signal after the keystroke's restore still puts it back",
      held and F.fell_back(view) and view.viewport_position() == s.reader,
      "%r %r" % (held, view.viewport_position()))

s = Scene(query="")
view, v = s.view, s.v
s.fake.type("l", lands=False)
s.fake.type("lo")                       # the first typed landing: predicted
sublime.drain()
del F.TRACE[:]
s.fake.type("lor", lands=False)
s.fake.land([unreproducible_landing(s,"lor")])
settle()
later_lines = [t for t in F.TRACE if "right after a keystroke" in t]
check("a later keystroke's unpredicted landing is traced, not a signal",
      not F.fell_back(view) and later_lines
      and "predicted=False" in later_lines[-1], repr(later_lines[-1:]))

# Below build 4149, and a vim mode: the prompt from the start.
real_version = sublime.version
for build, native in (("4148", False), ("4149", True)):
    sublime.version = lambda build=build: build
    s = Scene(open_panel=False)
    del STATUS[:]
    P.PdfPaneFindCommand(s.view).run(None)
    settle()
    if native:
        check("build 4149 itself opens Sublime's panel",
              s.window.panel == "find" and not s.window.prompts
              and s.v.host_page is not None, repr(s.window.prompts))
        continue
    check("build 4148 opens the prompt, laying nothing",
          s.window.panel == "input" and len(s.window.prompts) == 1
          and s.v.host_page is None, repr(s.window.prompts))
    check("and says why, naming the build", STATUS[-1:] == [
        "PdfPane: Sublime's find panel needs build 4149 or later, and this "
        "is build 4148; this tab uses PdfPane's find prompt"],
          repr(STATUS[-1:]))
    s.window.panel = "find"             # the Find menu's Find...
    s.fake.opened()
    listener.on_activated(s.widget)
    settle()
    check("and Sublime's panel opened from the menu lays nothing there",
          s.v.host_page is None)
sublime.version = real_version

real_find_resources = sublime.find_resources
preferences = sublime.load_settings("Preferences.sublime-settings")
for package in F.VIM_PACKAGES:
    sublime.find_resources = lambda pattern, package=package: (
        real_find_resources(pattern) + (["Packages/%s/plugin.py" % package]
                                        if pattern == "*.py" else []))
    # The package installed without ignored_packages changing: the answer
    # worked out before is kept until it does (findui._vim).
    F._vim = None
    for ignored in ([], [package]):
        preferences.set("ignored_packages", ignored)
        s = Scene(open_panel=False)
        del STATUS[:]
        P.PdfPaneFindCommand(s.view).run(None)
        settle()
        if ignored:
            check("%s installed but ignored: Sublime's panel" % package,
                  s.window.panel == "find" and not s.window.prompts)
        else:
            check("%s on: that tab gets the prompt, and is told why"
                  % package, s.window.panel == "input"
                  and s.v.host_page is None and STATUS[-1:]
                  and STATUS[-1].startswith("PdfPane: %s is on" % package),
                  repr(STATUS[-1:]))
sublime.find_resources = real_find_resources
preferences.erase("ignored_packages")
F._vim = None
s = Scene(open_panel=False)
P.PdfPaneFindCommand(s.view).run(None)
check("and with neither installed, Sublime's panel", s.window.panel == "find")

# The line findui.IN_SELECTION posted for a landing in the current set,
# verbatim, so every row can still ask that nothing says it: the line and
# its branch are gone (his "delete it", 2026-12-01). In Selection on lands
# nowhere on 4213 and 4215 (fa-isel2, 2026-11-14); where a fake still lands
# a press in the park, it is acted on as decoded and said nowhere.
GONE = ("PdfPane: the search stayed inside the selection; if In "
        "selection is on, that is why")

# A landing in the current set (step 0, item 24): no line of its own.
for late in (None, "all"):
    mode = how(late, 1) if late else "(in the call)"
    s = Scene(options=CASE, late=late).walking()
    view, v = s.view, s.v
    region, lay = v.suffix_region(), v.decoys
    stored = F.options(s.window)
    inside = STAND_IN.search(view.text, "lorem", region.begin()
                             + lay.current.start, True, True, False, False,
                             wrap=False)
    del STATUS[:]
    s.fake.land([inside])               # a toggle's re-search, In Selection on
    settle()
    check("a landing in the current set posts no In selection line %s"
          % mode, GONE not in STATUS and not any(
              "inside the selection" in str(m) for m in STATUS)
          and inside[1] <= region.begin() + lay.current.end, repr(STATUS))
    check("leaves the options alone, and searches again %s" % mode,
          F.options(s.window) == stored == CASE
          and v.calls[:1] and v.calls[0][0] == "start"
          and ("step", 1) not in v.calls and not F.fell_back(view),
          "%r %r" % (F.options(s.window), v.calls))
s = Scene().walking()
region = s.v.suffix_region()
current_end = region.begin() + s.v.decoys.current.end
del STATUS[:]
s.fake.land([STAND_IN.search(s.view.text, "lorem", current_end, True, True,
                             False, True, wrap=False)])
settle()
check("In Selection's Find Prev says nothing either, and steps back",
      GONE not in STATUS and s.v.calls == [("step", -1)],
      "%r %r" % (STATUS, s.v.calls))
s = Scene().walking()
s.window.run_command("hide_panel")
del STATUS[:]
s.fake.button("find_prev")              # the Find menu, panel closed
settle()
check("nor the Find menu's Find Previous from a closed panel",
      GONE not in STATUS and s.v.calls == [("step", -1)],
      "%r %r" % (STATUS, s.v.calls))

# The replace panel, and find_under and friends.
s = Scene().walking()
check("ctrl+h's show_panel over a PDF tab is replaced",
      listener.on_window_command(s.window, "show_panel", {"panel": "replace"})
      == ("pdf_pane_no_replace", {}))
s.window.run_command("hide_panel")
settle()
BAR.clear()
P.PdfPaneNoReplaceCommand(s.window).run()
# What the COMMAND said, before any tick: "in the log somewhere" would pass
# on a message posted and instantly buried, which is the bug (2026-09-23).
in_run = [text for _, text in BAR.log]
# The zero-delay ticks only: `settle()` would also run the keyed status's
# own expiry, seconds away, and a message that has gone away on time is not
# a message that was painted over.
for _ in range(10):
    if not sublime.drain() and any(a != b for a, b in s.selection()):
        break
check("by the find panel, and \"nothing to replace\" as its last word",
      s.window.panel == "find" and s.v.host_page is not None
      and in_run[-1:] == [P.NOTHING_TO_REPLACE], repr(in_run))
# AND THE READER CAN STILL READ IT (2026-09-23). The tick after the command
# lays the decoys and parks a non-empty selection, which Sublime describes
# in the bar; a transient status_message posted in run() is gone by then.
check("and it is still on the bar after the park Sublime describes",
      BAR.reads(P.NOTHING_TO_REPLACE, s.view),
      "showing=%r keyed=%r" % (BAR.showing, BAR.keyed(s.view)))
check("which is Sublime's writer, over the transient line",
      BAR.showing_writer == "sublime" and any(a != b for a, b in
                                              s.selection()),
      "%r %r" % (BAR.showing, s.selection()))
# AND IT DOES NOT STEAL A HELD LINE (2026-09-23). `pdfpane_sync` also
# carries four state lines that pass hold=True -- "reading the text...",
# "looking up the source...", a warning that is still true -- and a held
# line has no timer to bring it back, so writing this message on that key
# blanked something that had not finished being true.
settle()
BAR.clear()
HELD = "PdfPane: reading the text..."
s.v._set_sync_status(HELD, hold=True)
P.PdfPaneNoReplaceCommand(s.window).run()
for _ in range(10):
    if not sublime.drain():
        break
check("and ctrl+h does not wipe a held line that is still true",
      BAR.reads(HELD, s.view) and BAR.reads(P.NOTHING_TO_REPLACE, s.view),
      repr(BAR.keyed(s.view)))
settle()

# THE SWAP (his call, 2026-09-23: "swap"). The other door into the same
# command: a find-family panel opened over a CODE tab and left up when a
# PDF tab becomes the find panel's target. Nothing was pressed over the
# PDF, so nothing reached a hook, and the panel stayed up over a tab whose
# keys PdfPane answers with no decoys under its buttons. It is swapped for
# the find panel, through pdf_pane_no_replace, and the tab says what
# happened -- on the keyed status, because a swap is exactly the moment
# PdfPane is about to park a non-empty selection.


def foreign(panel, query="lorem"):
    """A PDF tab, a code tab activated in front of it, and `panel` up over
    the code tab: the reader one click away from the PDF."""
    scene = Scene(query=query, open_panel=False)
    code = BufferView()
    code._window = scene.window
    scene.window._views.append(code)
    listener.on_activated(code)
    settle()
    return scene, code, scene.window.open_find_family(panel)


check("the harness has a surface for every panel findui calls foreign",
      set(F.FOREIGN_PANELS) <= set(Window.PANEL_INPUTS),
      "%r vs %r" % (F.FOREIGN_PANELS, tuple(Window.PANEL_INPUTS)))
# HIS CALL, 2026-09-23: *"find in files is not tab-only, so it should not
# be replaced."* The harness keeps a surface for it all the same -- the
# negative below drives it -- so the list findui swaps is named here and
# nowhere else.
check("find in files is NOT foreign: it is not tab-only (his call)",
      "find_in_files" not in F.FOREIGN_PANELS
      and "find" not in F.FOREIGN_PANELS
      and set(F.FOREIGN_PANELS) == {"replace", "incremental_find"},
      repr(F.FOREIGN_PANELS))
# The two that are swapped. Driven off findui's own list, so a panel it
# stopped calling foreign fails the check above by name rather than
# quietly dropping its checks here.
for panel in F.FOREIGN_PANELS:
    fs, code, widget = foreign(panel)
    check("%s opens over a code tab unreplaced, with an input of its own"
          % panel, fs.window.panel == panel and widget is not None
          and not F.is_find_widget(widget)
          and F.is_find_family_widget(widget),
          "panel=%r element=%r" % (fs.window.panel, widget
                                   and widget.element()))
    BAR.clear()
    del fs.window.commands[:]
    fallbacks = len(FALLBACKS)
    listener.on_activated(fs.view)      # the reader clicks the PDF tab
    check("%s: nothing happens inside the activation itself" % panel,
          fs.window.panel == panel and not fs.window.commands,
          "panel=%r %r" % (fs.window.panel, fs.window.commands))
    # The zero-delay ticks only, as the ctrl+h checks above run them: the
    # keyed status's own expiry is seconds away, and a message that went
    # away on time is not a message that was painted over.
    for _ in range(10):
        if not sublime.drain() and any(a != b for a, b in fs.selection()):
            break
    check("%s up when a PDF tab becomes the target: the find panel instead,"
          " with the tab's decoys" % panel,
          fs.window.panel == "find" and fs.v.host_page is not None
          and fs.folded_right(),
          "panel=%r host_page=%r" % (fs.window.panel, fs.v.host_page))
    check("...and the reader can read why, after the park Sublime describes",
          BAR.reads(P.SWAPPED_FOR_FIND, fs.view)
          and BAR.showing_writer == "sublime",
          "showing=%r keyed=%r" % (BAR.showing, BAR.keyed(fs.view)))
    check("...through ONE swap, whose one show_panel is the find panel's",
          fs.window.commands.count("pdf_pane_no_replace") == 1
          and fs.window.commands.count("show_panel") == 1,
          repr(fs.window.commands))
    check("...the focus back in the tab the reader clicked, not the field",
          same(fs.window.focused, fs.view), repr(fs.window.focused))
    # .get, so a swap that never happened fails this check by name instead
    # of raising out of the probe and taking every check after it with it.
    state = F._TABS.get(fs.view.id())
    check("...no fallback, and rule 1 not left armed as if they had typed",
          len(FALLBACKS) == fallbacks and not F.fell_back(fs.view)
          and state is not None and not state.rule1,
          "%r %r" % (FALLBACKS[fallbacks:], state and state.rule1))
    settle()
    del fs.v.calls[:]
    fs.fake.toggle("regex")
    settle()
    check("...and a toggle in the panel it left searches again",
          any(c[0] == "start" for c in fs.v.calls), repr(fs.v.calls))
    # The find start is Sublime's, set when it showed the panel, so having
    # one is part of what this asserts: without a swap there is no panel to
    # type into, and this must say so rather than raise out of the probe.
    opened = "find start" in fs.view.points
    if opened:
        with contextlib.redirect_stdout(io.StringIO()):
            fs.fake.type("lorem ")
            settle()
    check("...and a letter typed after it is no fallback signal either",
          opened and len(FALLBACKS) == fallbacks and not F.fell_back(fs.view),
          "opened=%r %r" % (opened, FALLBACKS[fallbacks:]))

# THE NEGATIVE, and it is the same door (his call, 2026-09-23: *"find in
# files is not tab-only, so it should not be replaced"*). Exactly the scene
# above -- find in files up over a code tab, the reader clicks the PDF tab
# -- and NOTHING happens: the panel is still up, still with its own input
# and what was typed in it, no pdf_pane_no_replace ran, and nothing was
# said. It searches files on disk and writes its own results tab, so its
# buttons never reach the page; swapping it away cost the *Where* path for
# no gain. Driven through the harness surface findui no longer names, so
# this fails by name if find_in_files is ever put back in FOREIGN_PANELS.
fs, code, widget = foreign("find_in_files")
widget.text = "/home/franz/notes"       # what the reader typed in *Where*
check("find in files opens over a code tab with an input of its own",
      fs.window.panel == "find_in_files" and widget is not None
      and not F.is_find_widget(widget) and F.is_find_family_widget(widget),
      "panel=%r element=%r" % (fs.window.panel, widget and widget.element()))
BAR.clear()
del fs.window.commands[:]
fallbacks = len(FALLBACKS)
listener.on_activated(fs.view)          # the reader clicks the PDF tab back
for _ in range(10):                     # the zero-delay ticks, as above
    if not sublime.drain():
        break
check("find in files up when a PDF tab becomes the target: STILL UP",
      fs.window.panel == "find_in_files"
      and same(fs.window.focused, widget) and widget.text
      == "/home/franz/notes",
      "panel=%r focused=%r text=%r" % (fs.window.panel, fs.window.focused,
                                       widget.text))
check("...no pdf_pane_no_replace, and no show_panel of ours either",
      not fs.window.commands, repr(fs.window.commands))
check("...and nothing is said about a swap that did not happen",
      not BAR.messages and not BAR.reads(P.SWAPPED_FOR_FIND, fs.view)
      and not BAR.keyed(fs.view),
      "%r %r" % (BAR.messages, BAR.keyed(fs.view)))
check("...no decoys laid for a panel PdfPane is not answering",
      fs.v.host_page is None, repr(fs.v.host_page))
check("...and no fallback came of leaving it alone",
      len(FALLBACKS) == fallbacks and not F.fell_back(fs.view),
      repr(FALLBACKS[fallbacks:]))
settle()

# A tab on the fallback is swapped the same way: open_find is the one place
# that decides what "the find panel" means for a tab, so it gets the prompt.
fs, code, widget = foreign("replace")
with contextlib.redirect_stdout(io.StringIO()):
    F.fall_back(fs.view, "a test")
BAR.clear()
prompts = len(fs.window.prompts)
listener.on_activated(fs.view)
for _ in range(10):                     # the zero-delay ticks only, as above
    if not sublime.drain():
        break
check("a tab on the prompt is swapped too, into the prompt it uses",
      len(fs.window.prompts) == prompts + 1 and fs.window.panel == "input"
      and BAR.reads(P.SWAPPED_FOR_FIND, fs.view),
      "panel=%r prompts=%d keyed=%r" % (fs.window.panel,
                                        len(fs.window.prompts),
                                        BAR.keyed(fs.view)))

# Two PDF tabs activated in one tick: the second swap is dropped, as the
# second re-show is (_reshow, X1), and the one that happens is the tab in
# front's.
fs, code, widget = foreign("replace")
view2, v2 = tab(fs.window)
reader_at(view2, v2)
del fs.window.commands[:]
listener.on_activated(fs.view)
listener.on_activated(view2)
settle()
check("two PDF tabs activated in one tick: one swap, for the tab in front",
      fs.window.commands.count("pdf_pane_no_replace") == 1
      and fs.window.panel == "find" and v2.host_page is not None
      and fs.v.host_page is None, repr(fs.window.commands))

# Clicked into a PDF tab and away again in one tick: the swap is dropped
# whole. A message about a swap that did not happen is worse than none.
fs, code, widget = foreign("replace")
del fs.window.commands[:]
BAR.clear()
listener.on_activated(fs.view)
listener.on_activated(code)
settle()
check("clicked into a PDF tab and away again in one tick: no swap, and "
      "nothing said about one",
      fs.window.panel == "replace" and not fs.window.commands
      and not BAR.messages and not BAR.reads(P.SWAPPED_FOR_FIND, fs.view),
      "panel=%r %r %r" % (fs.window.panel, fs.window.commands, BAR.messages))

# A swap belongs to the window it happened in: window 2 keeps its panel.
fs, code, widget = foreign("replace")
w2 = Window()
view2, v2 = tab(w2)
widget2 = Widget(w2, "lorem")
fake2 = FakeFind(w2, widget2)
reader_at(view2, v2)
code2 = BufferView()
code2._window = w2
w2._views.append(code2)
listener.on_activated(code2)            # window 2's reader is in a code tab
w2.open_find_family("replace")          # with a replace panel of its own
BAR.clear()
listener.on_activated(fs.view)          # window 1's reader clicks its PDF
for _ in range(10):
    if not sublime.drain() and any(a != b for a, b in fs.selection()):
        break
check("a swap is its own window's: window 2's panel and tab are untouched",
      fs.window.panel == "find" and w2.panel == "replace"
      and v2.host_page is None and BAR.reads(P.SWAPPED_FOR_FIND, fs.view)
      and not BAR.reads(P.SWAPPED_FOR_FIND, view2),
      "window 1 %r, window 2 %r" % (fs.window.panel, w2.panel))
settle()

# A panel that is NOT find's family -- the console, an output panel -- is
# not swapped: nothing about it lands on the page, and the reader is
# reading it (findui.FOREIGN_PANELS, and the "find" branch beside it).
fs, code, widget = foreign("replace")
fs.window.run_command("hide_panel")
fs.window.panel = "console"
del fs.window.commands[:]
BAR.clear()
listener.on_activated(fs.view)
settle()
check("the console up when a PDF tab becomes the target: left alone",
      fs.window.panel == "console" and not fs.window.commands
      and fs.v.host_page is None
      and not BAR.reads(P.SWAPPED_FOR_FIND, fs.view),
      "panel=%r %r" % (fs.window.panel, fs.window.commands))

# A PDF tab whose document has not laid out yet: no swap at all, rather
# than a message about a find panel pdf_pane_no_replace would not open.
fs, code, widget = foreign("replace")
fs.v.layout = None
del fs.window.commands[:]
BAR.clear()
listener.on_activated(fs.view)
settle()
check("a PDF tab with no layout yet: the panel is left as it is",
      fs.window.panel == "replace" and not fs.window.commands
      and not BAR.reads(P.SWAPPED_FOR_FIND, fs.view),
      "panel=%r %r" % (fs.window.panel, fs.window.commands))

# And with no PDF in the window at all, the replace panel is nobody's
# business: the reader gets the panel they asked for.
w3 = Window()
plain = BufferView()
plain._window = w3
w3._views.append(plain)
listener.on_activated(plain)
BAR.clear()
del w3.commands[:]
w3.open_find_family("replace")
listener.on_activated(plain)
settle()
check("the replace panel over a code tab with no PDF in the window: "
      "untouched", w3.panel == "replace" and w3.commands == ["show_panel"]
      and not BAR.messages and not BAR.keyed(plain),
      "%r %r" % (w3.commands, BAR.messages))
BAR.clear()
refused = []
for name in ("find_under", "find_under_prev", "find_under_expand",
             "find_under_expand_skip"):
    want = P._FIND_UNSUPPORTED.get(name)
    if listener.on_window_command(s.window, name, None) != (
            "pdf_pane_find_unsupported_window", {"what": want}) \
            or listener.on_text_command(s.widget, name, None) != (
                "pdf_pane_find_unsupported", {"what": want}):
        refused.append(name)
check("find_under and Quick Add refused from the keys, with their "
      "messages", not refused, repr(refused))
del s.v.calls[:]
region = s.v.suffix_region()
spans, point = [], region.begin()
for _ in range(1000):                   # Find All Under from the Find menu
    found = STAND_IN.search(s.view.text, "lorem", point, True, True, False,
                            False, wrap=False)
    if found is None:
        break
    spans.append(found)
    point = found[0] + 1
s.fake.land(spans)
settle()
check("from the Find menu it lands, and several regions count as Find All",
      s.v.calls == [("list",)], repr(s.v.calls))
other = BufferView()
other._window = s.window
s.window._views.append(other)
listener.on_activated(other)
check("and none of it is touched over an ordinary tab",
      listener.on_window_command(s.window, "show_panel", {"panel": "replace"})
      is None and listener.on_window_command(s.window, "find_under", None)
      is None)

# The fold commands, copy and cut.
s = Scene().walking()
# Every fold command Sublime's default keymaps bind (step 7).
wrong = [name for name in ("fold", "unfold", "unfold_all", "fold_by_level",
                           "fold_tag_attributes")
         if listener.on_text_command(s.view, name, None)
         != ("pdf_pane_ignore", {})]
check("fold, unfold, unfold_all, fold_by_level and fold_tag_attributes do "
      "nothing in a PDF tab", not wrong, repr(wrong))
wrong = [name for name in ("copy", "cut")
         if listener.on_text_command(s.view, name, None)
         != ("pdf_pane_ignore", {"message": P.NOTHING_SELECTED})]
check("copy and cut are answered instead", not wrong, repr(wrong))
sublime.set_clipboard("the reader's own")
del STATUS[:]
P.PdfPaneIgnoreCommand(s.view).run(None, message=P.NOTHING_SELECTED)
check("leaving the clipboard alone, and saying what copies text here",
      sublime.get_clipboard() == "the reader's own"
      and STATUS == [P.NOTHING_SELECTED] and s.folded_right())
plain = BufferView()
check("but not in the find field, nor in an ordinary tab",
      listener.on_text_command(s.widget, "copy", None) is None
      and listener.on_text_command(plain, "copy", None) is None
      and listener.on_text_command(plain, "unfold_all", None) is None)

# Edit > Undo from the menu: the repair, then the decoys laid again.


def laid_right(s):
    v, view = s.v, s.view
    return (v.host_page is not None and v.owns_suffix(view)
            and v.buffer_is_ours() and v.host_text == v.decoys.text
            and s.selection() == s.park() and s.folded_right()
            and not view.hidden_phantoms())


for late, ticks in ((None, 1), ("all", 1), ("all", 2)):
    mode = how(late, ticks) if late else "(in the call)"
    s = Scene(late=late, ticks=ticks).walking()
    view, v = s.view, s.v
    del v.calls[:]
    view.undo()                         # takes back our last splice
    check("an undone splice is not ours %s" % mode, not v.buffer_is_ours())
    v.poll()
    settle()
    check("menu undo, panel open: repaired, the decoys laid again at once %s"
          % mode, laid_right(s) and v.calls == [],
          "%r %r" % (v.host_page, v.calls))
s = Scene().walking()
view, v = s.view, s.v
s.window.run_command("hide_panel")
view.undo()
v.poll()
settle()
check("with the panel closed the repair lays nothing",
      v.host_page is None and v.buffer_is_ours() and not view.hidden_phantoms())
P.PdfPaneFindNextCommand(view).run(None, forward=True, from_key=True)
settle()
check("and F3 lays them again",
      v.host_page is not None and v.owns_suffix(view))
for per_view in (False, True):
    buffer_view.Buffer.per_view_folds = per_view
    mode = "(folds per view)" if per_view else "(folds per buffer)"
    s = Scene().walking()               # A searching, B its clone, not searching
    view_b, b = tab(s.window, clone_of=s.view)
    b.view.undo()                       # Edit > Undo in B: shared history
    b.poll()
    settle()
    s.v.poll()
    settle()
    check("menu undo in a clone: the searching one lays its decoys again %s"
          % mode, laid_right(s) and not b.owns_suffix(view_b),
          repr(s.v.host_page))
buffer_view.Buffer.per_view_folds = False
# Clones in two windows, each with its panel open over its own: the repair
# in the one that does not own the line gives it back to its owner, and
# does not take it (_SharedBuffer.lost_owner).
s = Scene().walking()                   # window 1: A owns the line
w2 = Window()
view_b, b = tab(w2, clone_of=s.view)
widget2 = Widget(w2, "lorem")
FakeFind(w2, widget2)
listener.on_activated(view_b)
listener.on_activated(widget2)
w2.panel = "find"                       # window 2's panel, up over B
b.view.undo()
b.poll()
settle()
s.v.poll()
settle()
check("menu undo in a clone in another window: the line goes back to A",
      laid_right(s) and not b.owns_suffix(view_b),
      repr((s.v.owns_suffix(s.view), b.owns_suffix(view_b))))

# A restored session: a tab comes back with an old suffix in its buffer,
# and perhaps the fold that hid it.
for folded in (False, True):
    seed = BufferView()
    seed.text = "\n" * 3 + " qloremq  lorem  lorem" + "\n" * (N - 4)
    if folded:
        seed.fold(sublime.Region(4, len(seed.text) - (N - 4)))
    window = Window()
    view, v = tab(window, clone_of=seed)   # a new Viewer on that buffer
    seed.close()
    check("a restored suffix is not ours%s" % (", folded" if folded else ""),
          not v.buffer_is_ours())
    v.poll()
    settle()
    check("the size check fails and the buffer is rewritten%s, nothing hidden"
          % (", its fold gone" if folded else ""),
          view.lines() == [""] * N and v.buffer_is_ours()
          and not view.folded_regions() and not view.hidden_phantoms(),
          "%r %r" % (view.folded_regions(), view.hidden_phantoms()))
    seed = BufferView()                 # the same, taken by the load itself
    seed.text = "\n" * 3 + " qloremq  lorem" + "\n" * (N - 4)
    if folded:
        seed.fold(sublime.Region(4, len(seed.text) - (N - 4)))
    view, v = tab(Window(), clone_of=seed)
    seed.close()
    v.write_buffer()                    # what Viewer._loaded does first
    v.apply_phantoms()
    check("and the load's own write leaves no fold to hide a page%s"
          % (", folded" if folded else ""),
          view.lines() == [""] * N and not view.folded_regions()
          and not view.hidden_phantoms(), repr(view.folded_regions()))

# -- the review of step 6: no false fallback -----------------------------------


def run_until(t):
    """Timers as the editor runs them, up to and including t ms."""
    for _ in range(10000):
        if sublime._pending:
            sublime._pending.pop(0)()
            continue
        due = [timer for timer in sublime._delayed if timer[0] <= t]
        if not due:
            return
        timer = min(due)
        sublime._delayed.remove(timer)
        sublime._now[0] = max(sublime._now[0], timer[0])
        timer[2]()
    raise RuntimeError("run_until: a loop?")


def wheel(s):
    """The reader's mouse wheel: the view moves, no event of PdfPane's."""
    s.view.set_viewport_position((s.view.x, s.view.y + 120.0))


def click(s):
    """A click beside a title, far from the host line: a stray."""
    s.view.selection[:] = [sublime.Region(s.v.line_start(2))]
    s.view.selection.tell()


def reload_(s):
    """What a reload does to the view: reload() anchors on the viewport as
    it is, and _reloaded() lays the pages again and puts the anchor back.
    Only that half: the rest of _reloaded starts the link, annotation,
    outline and text workers, which the fake backend cannot run."""
    v = s.v
    v.tab_place.anchor = v.layout.anchor_from(s.view.viewport_position()[1])
    v.apply_width()
    v.apply_phantoms()
    v.tab_place.restore_anchor()


def stays_native(label, s, press, between):
    """`press`, then `between` at +0 and again after the +16 check's retry,
    inside the 32 ms of the restore: no fallback."""
    fallbacks = len(FALLBACKS)
    t0 = sublime._now[0]
    with contextlib.redirect_stdout(io.StringIO()):
        press(s)
        run_until(t0)
        between(s)
        run_until(t0 + CHECK)
        between(s)
        run_until(t0 + 3 * CHECK)
        settle()
    check(label, not F.fell_back(s.view) and len(FALLBACKS) == fallbacks,
          repr(FALLBACKS[fallbacks:][:1]))


CHECK = 16                              # viewport.CHECK_MS
PRESSES = (("a keystroke that lands", lambda s: s.fake.type("lore")),
           ("a keystroke that does not", lambda s: s.fake.type("lore",
                                                               lands=False)),
           ("a Find click", lambda s: s.fake.button("find_next")),
           ("a stray click", click))
MOVES = (("the reader's wheel", wheel),
         ("a zoom", lambda s: s.v.set_zoom(s.v.zoom * 1.25)),
         ("a refit", lambda s: s.v.refit()),
         ("a reload", reload_))
for press_name, press in PRESSES:
    for move_name, move in MOVES:
        stays_native("%s during the restore after %s: no signal (R1)"
                     % (move_name, press_name), Scene().walking(), press, move)

# The same with the view kept away from where the reader was by something
# that is not Sublime's find: an event no find moved is never a signal.
for name, press in (("a stray click", click),
                    ("a keystroke that does not land",
                     lambda s: s.fake.type("lore", lands=False))):
    s = Scene().walking()
    pinned(s.view, s.view.y + 700.0)
    with contextlib.redirect_stdout(io.StringIO()):
        press(s)
        settle()
    unpin(s.view)
    check("%s whose restore is lost twice is no signal" % name,
          not F.fell_back(s.view))

# R3: Find clicked within the typing window, the first keystroke not landed.
for name, step in (("find_next", 1), ("find_prev", -1)):
    s = Scene(query="")
    fallbacks = len(FALLBACKS)
    s.fake.type("lorem", lands=False)   # a paste into the empty field
    del s.v.calls[:]
    s.fake.button(name)                 # before the 180 ms are up
    with contextlib.redirect_stdout(io.StringIO()):
        settle()
    check("%s clicked before the first keystroke landed: acted on, no "
          "signal (R3)" % name, not F.fell_back(s.view)
          and len(FALLBACKS) == fallbacks and ("step", step) in s.v.calls,
          repr(s.v.calls))

def type_from(s, text, start, reverse=False):
    """A keystroke whose search starts at `start(s)`, read after our
    on_modified laid the new suffix: Sublime's typing searching from
    somewhere rule S does not put it (FakeFind's docstring)."""
    s.widget.text = text
    listener.on_modified(s.widget)
    found = s.fake.search(start(s), reverse=reverse)
    if found:
        s.fake.land([found])


def caret(s):
    """The selection's larger end: the caret ctrl+i's incremental find
    searches from, parked at the current set's end."""
    return max(s.view.selection[0].a, s.view.selection[0].b)


# R4, R5, R7: a find of Sublime's own between show_panel and the first
# letter. (Until F-OPT a second model, typing from that find's hit, ran
# beside this one; rule A measured where typing starts, and it is gone.)
s = Scene()                         # opened with a query: calibrated
with contextlib.redirect_stdout(io.StringIO()):
    s.fake.type("lorem ")
    settle()
check("reopened with a query, then a letter: no signal (R4)",
      not F.fell_back(s.view), repr(FALLBACKS[-1:]))
s = Scene()
view2, v2 = tab(s.window)
reader_at(view2, v2)
listener.on_activated(view2)        # a tab switch with the panel up
with contextlib.redirect_stdout(io.StringIO()):
    settle()
    s.fake.type("lorem ")
    settle()
check("a tab switch with the panel up, then a letter: no signal (R5)",
      not F.fell_back(view2), repr(FALLBACKS[-1:]))
s = Scene()
s.window.run_command("show_panel", {"panel": "incremental_find"})
with contextlib.redirect_stdout(io.StringIO()):
    type_from(s, "lorem ", caret)   # incremental find: from the caret
    settle()
check("ctrl+i in the find field, then a letter: no signal (R7)",
      not F.fell_back(s.view), repr(FALLBACKS[-1:]))
# With a query in the field the calibration has disarmed rule 1 already.
# The case only _panel_replaced covers: the panel opened on an empty field,
# a first letter that did not land (step 0, item 6), and then ctrl+i, whose
# incremental find searches from the caret parked at the current set's end.
s = Scene(query="")
s.fake.type("l", lands=False)
s.window.run_command("show_panel", {"panel": "incremental_find"})
with contextlib.redirect_stdout(io.StringIO()):
    type_from(s, "lo", caret)
    settle()
check("ctrl+i after a first letter that did not land, then a letter: no "
      "signal (R7)", not F.fell_back(s.view), repr(FALLBACKS[-1:]))

# R9: the retry entry with the panel still open.
s = Scene().walking()
with contextlib.redirect_stdout(io.StringIO()):
    F.fall_back(s.view, "a test")
P.PdfPaneFindNativeAgainCommand(s.view).run(None)
settle()
del s.v.calls[:]
s.fake.button("find_next")
settle()
check("the retry with the panel open: its decoys laid, Find works at once "
      "(R9)", s.v.host_page is not None and ("step", 1) in s.v.calls,
      "%r %r" % (s.v.host_page, s.v.calls))
check("a retry before the tick keeps the panel open",
      s.window.panel == "find", repr(s.window.panel))

# Guards: a reload of findui, once per signal, told once (M1, M6, M7, R10).
s = Scene().walking()
stale = s.tab_state()
F._TABS.pop(s.view.id())                # findui.py reloaded
with contextlib.redirect_stdout(io.StringIO()):
    stale.restore_failed((0.0, 0.0), (0.0, 500.0))
check("a lost retry of the wiring from before a reload is no signal",
      not F.fell_back(s.view))
s = Scene().walking()
del STATUS[:]
console = io.StringIO()
with contextlib.redirect_stdout(console):
    F.fall_back(s.view, "one")
    F.fall_back(s.view, "two")
P.PdfPaneFindCommand(s.view).run(None)
P.PdfPaneFindCommand(s.view).run(None)
check("two signals, then ctrl+f twice: the message and the evidence once",
      len(STATUS) == 1 and signal_message(STATUS[0])
      and console.getvalue().count("The evidence") == 1, repr(STATUS))
sublime.version = lambda: "4148"
s = Scene(open_panel=False)
del STATUS[:]
P.PdfPaneFindCommand(s.view).run(None)
P.PdfPaneFindCommand(s.view).run(None)
sublime.version = real_version
check("below 4149, told once per tab why it uses the prompt",
      len(STATUS) == 1 and "needs build 4149" in STATUS[0], repr(STATUS))

# The vim cache, and decoys a tab keeps when it gains a reason (point 7).
vintage = lambda pattern: real_find_resources(pattern) + (
    ["Packages/Vintage/plugin.py"] if pattern == "*.py" else [])
preferences.set("ignored_packages", [])
F._vim = None
s = Scene().walking()                   # no vim: the answer is cached
sublime.find_resources = vintage        # installed; ignored_packages as it was
listener.on_activated(s.view)           # the reader looks at the tab
check("vim installed while the answer was cached: seen at the next "
      "activation, and the decoys go", F.fallback_reason(s.view)
      and s.v.host_page is None and s.v.decoys is None,
      repr(s.v.host_page))
sublime.find_resources = real_find_resources
F._vim = None
for route, event in (("a keystroke", lambda s: s.fake.type("lorem i",
                                                           lands=False)),
                     ("a Find click", lambda s: s.fake.button("find_next"))):
    preferences.set("ignored_packages", ["Vintage"])
    sublime.find_resources = vintage
    s = Scene().walking()               # Vintage installed and ignored
    preferences.set("ignored_packages", [])     # switched on, decoys laid
    del s.v.calls[:]
    event(s)
    settle()
    check("vim switched on with decoys laid: %s takes them away and acts on "
          "nothing" % route, s.v.host_page is None and s.v.calls == [],
          "%r %r" % (s.v.host_page, s.v.calls))
sublime.find_resources = real_find_resources
preferences.erase("ignored_packages")
F._vim = None

# -- an input panel in find's place: the park collapses ------------------------
#
# His rule (PLAN item 1, decided 2026-09-12): "The panel closing collapses the
# selection." show_input_panel -- Go to page, the password prompt, the print
# range -- takes find's place with no show_panel, and its Escape is a
# hide_panel over a panel that is no longer find, so neither hook saw it: the
# park stayed, "150 characters selected" with no time limit (rig, 2026-11-22,
# decoy counts and selection, B1 and B2). The field's activation decides
# (findui._input_panel_over_find); whether Sublime activates it inside the
# show_input_panel call or after it is unmeasured, so both are run.
import PdfPane.core.printing as PR


def parked_scene(activate):
    """A walking search with the panel up, the park checked as there, and
    the input panels modelled as activating `activate`."""
    s = Scene().walking()
    s.window.activate_input = activate
    park = s.park()
    ok = park and park == s.selection() and park[0][0] != park[0][1]
    return s, park, ok


def collapsed(s, park):
    """The caret _rest leaves with the panel down: at the current set's end."""
    return bool(park) and s.selection() == [(park[0][0], park[0][0])]


for activate in ("inside", "after"):
    for arm in ("enter", "escape"):
        s, park, parked = parked_scene(activate)
        P.PdfPaneGotoPageCommand(s.view).run(None)
        s.window.input_activated()
        at_open = s.selection()
        field, done, cancel = s.window.inputs[-1]
        if arm == "enter":
            s.window.panel = None           # Sublime closes it, then on_done
            done("3")
        else:
            s.window.run_command("hide_panel", {"cancel": True})
        settle()
        check("Go to page over the find panel (%s, activated %s): the park "
              "collapses" % (arm, activate),
              parked and s.window.prompts[-1][0].startswith("Go to page")
              and collapsed(s, park) and at_open == s.selection(),
              "%r -> %r, %r" % (park, at_open, s.selection()))
        check("...and the search, its highlights and decoys stay, as under "
              "the console (%s, %s)" % (arm, activate),
              s.v.search is not None and s.v.suffix_region() is not None,
              repr(s.v.search))
    s, park, parked = parked_scene(activate)
    with contextlib.redirect_stdout(io.StringIO()):
        P._ask_password(s.window, "/tmp/x.pdf", None, lambda *a: None)
    s.window.input_activated()
    check("the password prompt over the find panel (activated %s): the park "
          "collapses" % activate,
          parked and s.window.prompts[-1][0].startswith("Password for")
          and collapsed(s, park), "%r -> %r" % (park, s.selection()))
    s, park, parked = parked_scene(activate)
    s.v.backend.print_ext = "png"
    PR.ask_pages(s.view, s.window, s.view, s.v)
    s.window.input_activated()
    check("the print range prompt over the find panel (activated %s): the "
          "park collapses" % activate,
          parked and s.window.prompts[-1][0] == PR.RANGE_CAPTION % (
              N, PR.printout.estimate_mb(PR._pixels(s.v.layout.boxes),
                                         "png"))
          and collapsed(s, park), "%r -> %r" % (park, s.selection()))

    # PdfPane's own prompt is find itself: vim switched on with Sublime's
    # panel up, then ctrl+f -- the Vintage route to the fallback.
    preferences.set("ignored_packages", ["Vintage"])
    sublime.find_resources = vintage
    F._vim = None
    s, park, parked = parked_scene(activate)
    preferences.set("ignored_packages", [])     # switched on, find up
    replaced = []
    real_replaced = F._panel_replaced
    F._panel_replaced = lambda window: (replaced.append(window.id()),
                                        real_replaced(window))
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            P.PdfPaneFindCommand(s.view).run(None)
            s.window.input_activated()
            settle()
    finally:
        F._panel_replaced = real_replaced
    check("vim on, ctrl+f over the find panel opens PdfPane's prompt "
          "(activated %s): find itself, not a panel in its place" % activate,
          parked and s.window.prompts
          and s.window.prompts[-1][0].startswith("Find in PDF")
          and replaced == [] and F._state(s.window).hooked,
          "%r %r %r" % (s.window.prompts[-1:], replaced,
                        F._state(s.window).hooked))
    sublime.find_resources = real_find_resources
    preferences.erase("ignored_packages")
    F._vim = None
    F.close_for(s.window)

# An overlay over the field keeps find up, and the park with it: Goto
# Anything's ctrl+g in the field, the command palette (rig B3-B5).
for overlay, element in (("goto", "goto_anything:input"),
                         ("command_palette", "command_palette:input")):
    s, park, parked = parked_scene("after")
    s.window.run_command("show_overlay", {"overlay": overlay})
    field = Widget(s.window)
    field.element = lambda e=element: e
    s.window.focused = field
    listener.on_activated(field)
    s.window.run_command("hide_overlay")
    listener.on_activated(s.widget)
    settle()
    check("%s's overlay over the find field, then Escape: find up, the park "
          "kept" % overlay, parked and s.window.panel == "find"
          and s.selection() == park and F._state(s.window).hooked,
          "%r -> %r" % (park, s.selection()))

# With find closed, an input panel moves no caret of the reader's.
s, park, parked = parked_scene("after")
s.window.run_command("hide_panel", {"cancel": True})
settle()
s.view.selection[:] = [sublime.Region(s.v.line_start(2))]
before = s.selection()
P.PdfPaneGotoPageCommand(s.view).run(None)
s.window.input_activated()
check("Go to page with find closed: the reader's caret is left alone",
      parked and s.selection() == before, "%r -> %r" % (before,
                                                       s.selection()))

# find closed by a route no hook sees (the slot emptied directly): `hooked`
# outlives it, and the selection is the reader's own (the review's N1).
for activate in ("inside", "after"):
    s, park, parked = parked_scene(activate)
    s.window.panel = None
    s.view.selection[:] = [sublime.Region(s.v.line_start(2),
                                          s.v.line_start(2) + 1)]
    before = s.selection()
    P.PdfPaneGotoPageCommand(s.view).run(None)
    s.window.input_activated()
    check("find closed unseen, the reader's own selection, Go to page "
          "(activated %s): left alone" % activate,
          parked and F._state(s.window).hooked and s.selection() == before,
          "%r -> %r" % (before, s.selection()))

# find closed by Escape, a selection of the reader's on the park's very span:
# no session, so nothing of find's to collapse.
s, park, parked = parked_scene("after")
s.window.run_command("hide_panel", {"cancel": True})
settle()
s.view.selection[:] = [sublime.Region(*park[0])]
P.PdfPaneGotoPageCommand(s.view).run(None)
s.window.input_activated()
check("find closed by Escape, the reader's selection on the park's span, Go "
      "to page: left alone", parked and s.selection() == park,
      "%r -> %r" % (park, s.selection()))

# PdfPane: Status names the find UI in use, and why (step 7): what a report
# from macOS or Linux, where the panel is unmeasured, most needs to say.
import PdfPane.core.status as SC
s = Scene().walking()
with contextlib.redirect_stdout(io.StringIO()):
    F.fall_back(s.view, "the evidence of a test")
label, lines = SC.find_ui([s.window])
check("Status names the prompt for a tab a signal sent there, with "
      "the reason and the evidence", label == "panel,1-on-prompt"
      and any("uses PdfPane's find prompt" in line and "not measured for"
              in line for line in lines)
      and "    its evidence: the evidence of a test" in lines,
      "%r %r" % (label, lines))
# Two tabs fallen back in one window: each shows its own evidence, and
# nothing of the fallbacks before them.
s2 = Scene().walking()
other, _ = tab(s2.window)
with contextlib.redirect_stdout(io.StringIO()):
    F.fall_back(s2.view, "the first tab's evidence")
    F.fall_back(other, "the second tab's evidence")
label2, lines2 = SC.find_ui([s2.window])


def evidence_of(view):
    # Named by its file, as every tab is (tab() writes pdf_pane_path).
    at = [i for i, line in enumerate(lines2)
          if line.startswith("  but x%d.pdf " % view.id())]
    return lines2[at[0] + 1] if at else None


check("two tabs fallen back: each shows its own evidence and only its own",
      label2 == "panel,2-on-prompt"
      and evidence_of(s2.view) == "    its evidence: the first tab's evidence"
      and evidence_of(other) == "    its evidence: the second tab's evidence"
      and not any("a test" in line for line in lines2), repr(lines2))
P.PdfPaneFindNativeAgainCommand(s.view).run(None)
settle()
check("and the panel for every tab once it is tried again",
      SC.find_ui([s.window]) == ("panel",
                                 ["find UI           Sublime's find panel"]),
      repr(SC.find_ui([s.window])))
sublime.version = lambda: "4148"
label, lines = SC.find_ui([s.window])
sublime.version = real_version
check("below 4149 Status names the prompt, and the build",
      label == "prompt" and "needs build 4149" in lines[0], repr(lines))
preferences.set("ignored_packages", [])
sublime.find_resources = vintage
F._vim = None
label, lines = SC.find_ui([s.window])
sublime.find_resources = real_find_resources
preferences.erase("ignored_packages")
F._vim = None
check("and with a vim mode on, the prompt and the package",
      label == "prompt" and "Vintage is on" in lines[0], repr(lines))

# -- the second review of step 6 -----------------------------------------------



def outcome(s):
    return "the prompt" if F.fell_back(s.view) else "native"


# B1: the failure the typed signal is for -- the second letter's search
# starts from the park, not rule 1's origin -- after a first that did not
# land. It is the signal, never a Find click, and nothing steps.
#
# From the park's END the search leaves the park and lands in the next set:
# a landing a rule does predict somewhere else, so it is the signal. From
# the park's CARET it lands in the parked current set, and THAT is the one
# area no rule ever predicts, by construction (decoys._read): step 6
# decided on 2026-09-13 that a current-set landing is not a fallback signal
# -- "In selection" makes them routinely -- and until 2026-09-23 this
# branch of landed() still read its predicted=False as one, so the first
# keystroke with the option on sent the tab to the prompt.
s = Scene(query="")
with contextlib.redirect_stdout(io.StringIO()):
    s.fake.type("l", lands=False)
    del s.v.calls[:]
    type_from(s, "lo", lambda s: max(s.park()[0]))
    settle()
check("the second letter searched from the park's end: the signal, and no "
      "step (B1)", F.fell_back(s.view)
      and not any(c[0] == "step" for c in s.v.calls), repr(s.v.calls))
# A current-set landing has TWO causes, and the wiring cannot tell them
# apart: "In Selection" clamping the search, and Sublime starting the typed
# search inside the park -- which the dev rig measured on 2026-11-13 as
# what EVERY keystroke after the first does on 4213 and 4215, the option
# off. Both are checked here. The line says what was SEEN and offers the
# option as the explanation (his decision, 2026-09-23), and for a keystroke
# it is said for neither: with the option off it would be false on every
# query of two letters or more, and either way the search a keystroke makes
# is PdfPane's coalesced one, which no selection constrains. A press's
# landing there still says it (the "(1) and (3)" checks below).
check("the In selection line is gone (his \"delete it\", 2026-12-01)",
      not hasattr(F, "IN_SELECTION"), repr(getattr(F, "IN_SELECTION", "")))
for cause in ("In Selection on", "the park's caret, the option OFF"):
    s = Scene(query="")
    with contextlib.redirect_stdout(io.StringIO()):
        s.fake.type("l", lands=False)
        settle()
        del s.v.calls[:]
        del FALLBACKS[:]
        BAR.clear()
        if cause == "In Selection on":
            s.fake.in_selection = True
            s.fake.type("lo")
        else:
            type_from(s, "lo", lambda s: min(s.park()[0]))
        settle()
    check("a keystroke landing in the current set (%s) is no signal" % cause,
          not F.fell_back(s.view) and not FALLBACKS
          and not any(c[0] == "step" for c in s.v.calls),
          "%s %r" % (outcome(s), s.v.calls))
    check("and nothing says In selection: a keystroke is no press (%s)"
          % cause, GONE not in STATUS
          and not BAR.reads(GONE, s.view),
          "showing=%r messages=%r" % (BAR.showing, STATUS[-2:]))
    # And the tab's ONE rule-1 shot is not spent on a landing that says
    # nothing: with the option off for the next keystroke, a landing the
    # origin really does not predict is still the signal.
    check("rule 1 is still armed after it (%s)" % cause,
          s.tab_state().rule1 is True, repr(s.tab_state().rule1))
    s.fake.in_selection = False
    del FALLBACKS[:]
    with contextlib.redirect_stdout(io.StringIO()):
        type_from(s, "lox", lambda s: max(s.park()[0]))
        settle()
    check("so the NEXT keystroke's real violation is still caught (%s)"
          % cause, F.fell_back(s.view) and bool(FALLBACKS), outcome(s))
s = Scene(query="", open_panel=False)       # a reader's reversed binding
s.window.run_command("show_panel", {"panel": "find", "reverse": True})
with contextlib.redirect_stdout(io.StringIO()):
    settle()
    s.fake.type("l", lands=False)
    type_from(s, "lo", lambda s: F._TABS[s.view.id()].origin, reverse=True)
    settle()
check("a reversed panel arms no rule 1: typing backward is no signal (B1)",
      not F.fell_back(s.view) and not F._TABS[s.view.id()].rule1,
      outcome(s))

# B2: Find All clicked in R3's window is Find All.
s = Scene(query="")
s.fake.type("lorem", lands=False)
del s.v.calls[:]
s.fake.button("find_all")
with contextlib.redirect_stdout(io.StringIO()):
    settle()
check("Find All clicked before the first keystroke landed lists (B2)",
      ("list",) in s.v.calls and not F.fell_back(s.view), repr(s.v.calls))

# B3: Sublime undoing every set of ours, re-showing the selection --
# wherever the step has taken it. B4, inverted (v35-F2): keeping its own x
# is no signal; x carries no evidence.
in_apply = [False]
real_apply = FakeFind._apply


def applying(self, regions):
    in_apply[0] = True
    try:
        real_apply(self, regions)
    finally:
        in_apply[0] = False


def forced(view, y_of=None, x=None):
    """Every set of ours ends at y_of() / x; Sublime's own scroll is left."""
    real = type(view).set_viewport_position

    def set_(p, animate=True):
        if in_apply[0]:
            return real(view, p, animate)
        return real(view, (p[0] if x is None else x,
                           p[1] if y_of is None else y_of()), animate)
    view.set_viewport_position = set_


FakeFind._apply = applying
for label, walking, rule in (
        ("at the old host line, the decoys not moved", True, "old"),
        ("at the current host line, the decoys moved by the step", False,
         "current")):
    s = Scene()
    if walking:
        s.walking()
    v = s.v
    old = v.host_page
    # Sublime scrolls the host line's TEXT into view, and inline that text
    # sits at the page-tall line's bottom (inline pages, C3): the next
    # page's line's top.
    def bottom(page, v=v):
        offsets = v.layout.offsets()
        return offsets[page + 1] if page + 1 < len(offsets) \
            else v.layout.total_height()
    old_y = max(0.0, bottom(old) - 400.0)
    forced(s.view, (lambda: old_y) if rule == "old" else
           (lambda v=v: max(0.0, bottom(
               v.host_page if v.host_page is not None else old) - 400.0)))
    with contextlib.redirect_stdout(io.StringIO()):
        s.fake.button("find_next")
        settle()
    unpin(s.view)
    check("Sublime re-showing the selection %s: the signal (B3)" % label,
          F.fell_back(s.view), "host %s -> %s" % (old, v.host_page))
s = Scene().walking()
forced(s.view, x=250.0)
with contextlib.redirect_stdout(io.StringIO()):
    s.fake.button("find_next")
    settle()
unpin(s.view)
check("a restore lost only across, back at the find's x: no signal "
      "(v35-F2)",
      not F.fell_back(s.view), repr(s.view.viewport_position()))
FakeFind._apply = real_apply
stays_native("the reader's own horizontal scroll during a restore: no "
              "signal (B4)", Scene().walking(),
              lambda s: s.fake.button("find_next"),
              lambda s: s.view.set_viewport_position((s.view.x + 150.0,
                                                      s.view.y)))

# Our own moves: a zoom right after a landing ends where the zoom put it.
s = Scene().walking()
t0 = sublime._now[0]
with contextlib.redirect_stdout(io.StringIO()):
    s.fake.button("find_next")
    run_until(t0)
    s.v.set_zoom(s.v.zoom * 1.25)
    zoomed = s.view.viewport_position()
    settle()
check("a zoom right after a landing ends where the zoom put it",
      s.view.viewport_position() == zoomed and not F.fell_back(s.view),
      "%r, zoomed to %r" % (s.view.viewport_position(), zoomed))

# B5: the vim question from the listener's activation only.
counted_calls = [0]


def counted(pattern):
    counted_calls[0] += 1
    return real_find_resources(pattern)


s = Scene().walking()                   # the answer is cached by now
sublime.find_resources = counted
with contextlib.redirect_stdout(io.StringIO()):
    for _ in range(10):
        P.PdfPaneFindNextCommand(s.view).run(None, forward=True,
                                             from_key=True)
        P.PdfPaneFindCommand(s.view).run(None)
    settle()
presses = counted_calls[0]
for _ in range(10):
    listener.on_activated(s.view)
    F.fallback_reason(s.view)
activations = counted_calls[0] - presses
sublime.find_resources = real_find_resources
check("ten F3 and ten ctrl+f ask find_resources nothing; ten activations "
      "ask ten times (B5)", presses == 0 and activations == 10,
      "%d, %d" % (presses, activations))

# B7: escape ends rule 1's session.
s = Scene(query="")
s.window.run_command("hide_panel", {"cancel": True})
settle()
check("escape disarms rule 1 (B7)", not s.tab_state().rule1)

# -- the third review of step 6 ------------------------------------------------

# 1: a field emptied and retyped, or one replacement reported as two
# changes, then Find inside the typing window: still the button.
for label, steps in (
        ("'l', emptied, 'm' (a first keystroke again), then Find",
         [("l", False), ("", True), ("m", False)]),
        ("a select-all replacement reported twice, then Find",
         [("", True), ("x", False)])):
    s = Scene(query="")
    with contextlib.redirect_stdout(io.StringIO()):
        for text, lands in steps:
            s.fake.type(text, lands=lands)
        del s.v.calls[:]
        s.fake.button("find_next")
        settle()
    check("%s: acted on, no signal" % label,
          not F.fell_back(s.view) and ("step", 1) in s.v.calls,
          repr(s.v.calls))

# M12: a count left from another panel session. Tab A counts a letter that
# did not land, the panel moves to B and the field is emptied there -- B's
# count, not A's -- and the panel comes back to A on the empty field.
s = Scene(query="")
view_b, b = tab(s.window)
with contextlib.redirect_stdout(io.StringIO()):
    s.fake.type("l", lands=False)
    settle()
    listener.on_activated(view_b)
    settle()
    s.fake.type("", lands=True)
    settle()
    listener.on_activated(s.view)
    settle()
    s.fake.type("m", lands=False)
    del s.v.calls[:]
    s.fake.button("find_next")
    settle()
check("a count left from an earlier panel session starts over (M12)",
      not F.fell_back(s.view) and ("step", 1) in s.v.calls, repr(s.v.calls))


# 2: our own move inside a restore whose +0 set was lost ends at the reader,
# never at the host line Sublime's find put the view on.
class SyncThread:
    def __init__(self, target=None, daemon=None):
        self.target = target

    def start(self):
        self.target()


def reload_same(s):
    """PdfPane: Reload, the same geometry, its worker run in the call."""
    v = s.v
    v.backend.geometry = lambda path, password=None: [Box() for _ in range(N)]
    v.search = None
    v.sync_usable = lambda: False
    for name in ("start_links", "start_annots", "start_outline",
                 "find_sidecar"):
        setattr(v, name, lambda *a, **k: None)
    real_thread = V.threading.Thread
    V.threading.Thread = SyncThread
    try:
        v.reload()
    finally:
        V.threading.Thread = real_thread


def displaced_then(move):
    s = Scene(query="")
    with contextlib.redirect_stdout(io.StringIO()):
        s.fake.type("l", lands=False)
        settle()
    reader = s.view.viewport_position()
    anchor = s.v.layout.anchor_from(reader[1])
    s.fake.type("lo")                   # a typed landing: Sublime scrolled
    displaced = s.view.viewport_position()
    sublime.drain()                     # +0: our set...
    s.view.set_viewport_position(displaced)     # ...lost (step 0, item 1)
    with contextlib.redirect_stdout(io.StringIO()):
        move(s)
        settle()
    return s, reader, anchor


def at_reader(s, anchor):
    """Where the reader was, in the layout as it is now. A refit or a reload
    lays the pages out again -- here at the width apply_width reads off the
    view -- so the same place is a different y even with no restore pending
    (measured: 6080 before, 6616 after, the anchor (5, 0.26) both times)."""
    end = s.v.layout.anchor_from(s.view.viewport_position()[1])
    return end[0] == anchor[0] and abs(end[1] - anchor[1]) < 0.02, \
        "%r, reader %r" % (end, anchor)


s, reader, anchor = displaced_then(lambda s: s.v.refit())
ok, detail = at_reader(s, anchor)
check("a refit inside the restore, its +0 set lost: ends at the reader",
      ok, detail)
s, reader, anchor = displaced_then(lambda s: s.v.set_zoom(1.25))
ok, detail = at_reader(s, anchor)
check("a zoom inside the restore, its +0 set lost: ends on the reader's page",
      ok, detail)
s, reader, anchor = displaced_then(reload_same)
ok, detail = at_reader(s, anchor)
check("a reload inside the restore, its +0 set lost: ends at the reader",
      ok, detail)
s, reader, anchor = displaced_then(lambda s: s.v.tab_place.scroll_by(120.0))
check("scroll_by inside the restore, its +0 set lost: 120 px below the "
      "reader", s.view.viewport_position()[1] == reader[1] + 120.0,
      "%r, reader %r" % (s.view.viewport_position(), reader))
s, reader, anchor = displaced_then(lambda s: s.v.tab_place.goto(8))
s.v.tab_place.go_back()
settle()
check("back after a jump inside the restore, its +0 set lost: at the reader",
      s.view.viewport_position()[1] == reader[1],
      "%r, reader %r" % (s.view.viewport_position(), reader))

# (a): the hide waits a tick and asks again.
s = Scene().walking()
view_b, b = tab(s.window)
with contextlib.redirect_stdout(io.StringIO()):
    F.fall_back(s.view, "a test")
    listener.on_activated(view_b)       # the reader moved to B meanwhile
    settle()
check("a signal's hide leaves the panel to the tab now in front",
      s.window.panel == "find", repr(s.window.panel))

# (b): Find All Under runs F3's search from the first page.
s = Scene().walking()
check("Find All Under over a PDF tab: the hook answers it, text and window",
      listener.on_window_command(s.window, "find_all_under", None)
      == ("pdf_pane_find_first_window", {})
      and listener.on_text_command(s.widget, "find_all_under", None)
      == ("pdf_pane_find_first", {}))
FIRST = [("start", "lorem", T.PLAIN, 0), ("step", 1)]
for label, closed in (("with the panel open", False),
                      ("with it closed", True)):
    s = Scene().walking()
    if closed:
        s.window.run_command("hide_panel")
        settle()
    del s.v.calls[:]
    P.PdfPaneFindFirstCommand(s.view).run(None)
    settle()
    check("Find All Under (%s): the field's query from the first page, "
          "walked to its first match" % label, s.v.calls == FIRST,
          repr(s.v.calls))
s = Scene().walking()
del s.v.calls[:]
P.PdfPaneFindFirstWindowCommand(s.window).run()
settle()
check("Find All Under through the hook's window command: the same",
      s.v.calls == FIRST, repr(s.v.calls))
s = Scene().walking()
s.widget.text = ""
shown = s.window.commands.count("show_panel")
del s.v.calls[:]
P.PdfPaneFindFirstCommand(s.view).run(None)
settle()
check("Find All Under with the field empty opens find, as F3 does",
      s.window.commands.count("show_panel") == shown + 1 and s.v.calls == [],
      repr(s.v.calls))
s = Scene().walking()
with contextlib.redirect_stdout(io.StringIO()):
    F.fall_back(s.view, "a test")
    settle()
del s.v.calls[:]
P.PdfPaneFindFirstCommand(s.view).run(None)
settle()
check("Find All Under on a tab on the prompt: the prompt's search from the "
      "first page", s.v.calls == FIRST, repr(s.v.calls))
s = Scene()
with contextlib.redirect_stdout(io.StringIO()):
    F.fall_back(s.view, "a test")
    settle()
prompts = len(s.window.prompts)
P.PdfPaneFindFirstCommand(s.view).run(None)
check("Find All Under on the prompt with nothing searched opens the prompt",
      len(s.window.prompts) == prompts + 1 and s.v.calls == [],
      repr(s.v.calls))
other = BufferView()
other._window = s.window
s.window._views.append(other)
listener.on_activated(other)
check("and Find All Under over an ordinary tab is left to Sublime",
      listener.on_window_command(s.window, "find_all_under", None) is None)

# -- the fourth review of step 6 -----------------------------------------------
#
# Another widget -- the console's input -- has the focus while a PDF stays
# the find panel's target: its alt+f3, ctrl+d and ctrl+h are its own. A
# real ST4 widget answers element(); the fake says what the console does.
s = Scene().walking()
console = BufferView()
console._window = s.window
console.settings().set("is_widget", True)
console.element = lambda: "console:input"
listener.on_activated(console)
check("alt+f3 and ctrl+d in another widget are left to Sublime "
      "(on_text_command)",
      listener.on_text_command(console, "find_all_under", None) is None
      and listener.on_text_command(console, "find_under_expand", None)
      is None)
s.window.focused = console
# The find fix's item 1 (~/.claude-scratch/pdfpane/find-fix/design.md, R1
# and R3, 4213, 2026-10-17): keys pressed in ANY widget, and their Find menu
# rows, reach on_window_command, whose view is window.active_view() -- the
# tab in front -- and Sublime's own command acts on that tab; PdfPane
# answering them for the PDF is the same, on purpose (not a bug; Q1 kept).
# Until 2026-11-30 the fake answered the focused widget and this check
# asserted "left alone" for that reason only; it now pins the measured
# world (find fix D8, C1-C4).
check("and through the window hook they are answered as the tab's "
      "(find fix item 1: active_view() is the tab)",
      listener.on_window_command(s.window, "find_all_under", None)
      == ("pdf_pane_find_first_window", {})
      and listener.on_window_command(s.window, "find_under_expand", None)
      is not None and listener.on_window_command(
          s.window, "show_panel", {"panel": "replace"})
      == ("pdf_pane_no_replace", {}))
s.window.focused = s.widget
check("while in the find field they are still answered",
      listener.on_window_command(s.window, "find_all_under", None)
      == ("pdf_pane_find_first_window", {})
      and listener.on_text_command(s.widget, "find_all_under", None)
      == ("pdf_pane_find_first", {}))

# -- Sublime's engine has the last word on a witness ----------------------------

s = Scene(query="", open_panel=True)
POSIX = "[[:alpha:]]"
check("the probe's engine differs from Python's on a POSIX class",
      any(x.name.startswith("mutated") for x in D.variants(POSIX)))
s.fake.type(POSIX, lands=False)
laid = s.v.decoys
check("the laid decoys have no witness Sublime's engine rejects",
      laid is not None and laid.query == POSIX
      and not any(p.name.startswith("mutated") for p in laid.prev.variants),
      repr(laid and [p.name for p in laid.prev.variants][:4]))
s.fake.type("a.c", lands=False)
check("and keep one it accepts", any(
    p.name.startswith("mutated") for p in s.v.decoys.prev.variants))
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

# -- the six of 2026-09-23 -----------------------------------------------------
#
# Every one of these passed the 361 checks this probe shipped with, because
# the fake was kinder than the editor in four places: it had no status bar
# Sublime could write to, no "In Selection", no incremental-find widget,
# and no stray while the panel was closed. Those four are modelled above
# and in buffer_view.StatusBar; these are the checks they buy.


def landed_area(s, span=None):
    """Which area of the decoy line the selection is in now, or `span`, an
    (a, b) of the buffer, is in."""
    region = s.v.suffix_region()
    tab = F._TABS.get(s.view.id())
    if region is None or tab is None or s.v.decoys is None \
            or not (span or s.selection()):
        return "-"
    a, b = span or s.selection()[0]
    return D.classify(s.v.decoys,
                      (a - region.begin(), b - region.begin())).area


def landing_areas(s):
    """The area each of Sublime's landings falls in, read AS IT LANDS --
    before PdfPane's handler re-parks the selection, after which the
    selection is the park whatever landed (triage 087 (c): read after,
    the check below could never fail)."""
    areas = []
    real_land = s.fake.land

    def land(regions):
        areas.append(landed_area(s, regions[0]))
        return real_land(regions)
    s.fake.land = land
    return areas


def searches_out_loud(s):
    """The viewer's searches answer a SENTENCE, as a live session does, and
    say it on the tab's key, as _set_search_status does.

    viewer.start_search and step_search return "" in this fake, so
    findui._perform had nothing to write and a message it would have
    painted over looked safe. _drive_search never returns "" for a live
    session (viewer.py). The line is the KEY's since the stale find line:
    findui posts no transient copy of it, so a check reads the key
    (keyed_line).
    """
    real_start, real_step = s.v.start_search, s.v.step_search

    def start(query, flags=None, page=None, place=None):
        real_start(query, flags, page, place)
        return s.v._set_search_status("PdfPane: no match for %r" % query)

    def step(direction, place=None):
        real_step(direction, place)
        return s.v._set_search_status("PdfPane: match 3 of 9")
    s.v.start_search, s.v.step_search = start, step


def keyed_line(s):
    """The search's line on the tab's key, as the reader's bar shows it."""
    return BAR.keyed(s.view).get(V.FIND_STATUS_KEY)


# (1) and (3): a landing in the parked current set, which "In Selection"
# makes routinely -- no fallback signal (his decision, 2026-09-13), and the
# tab says so where the reader can still read it.
s = Scene().walking()
searches_out_loud(s)
s.fake.in_selection = True              # the reader clicked In Selection
stored = F.options(s.window)
BAR.clear()
del s.v.calls[:]
s.fake.toggle("case")                   # a toggle re-searches, clamped
settle()
check("with In Selection on a toggle's re-search lands in the current set",
      landed_area(s) == D.CURRENT, landed_area(s))
check("the options are left exactly as they were (round 21's misread)",
      F.options(s.window) == stored, repr(F.options(s.window)))
check("and no In selection line: the bar is the search's own",
      GONE not in STATUS and not BAR.reads(GONE, s.view),
      "showing=%r said=%r" % (BAR.showing, STATUS[-2:]))

s = Scene().walking()
searches_out_loud(s)
s.fake.in_selection = True
BAR.clear()
del s.v.calls[:]
del FALLBACKS[:]
s.window.run_command("find_next")       # the key, whose name PdfPane sees
settle()
check("Find with In Selection on lands in the current set and still steps",
      landed_area(s) == D.CURRENT and ("step", 1) in s.v.calls,
      "%s %r" % (landed_area(s), s.v.calls))
check("and no In selection line after the step either",
      GONE not in STATUS and not BAR.reads(GONE, s.view),
      "showing=%r said=%r" % (BAR.showing, STATUS[-2:]))
check("no press with the option on is a fallback signal", not FALLBACKS
      and not F.fell_back(s.view), repr(FALLBACKS))

s = Scene(query="")
listener.on_activated(s.widget)
searches_out_loud(s)
with contextlib.redirect_stdout(io.StringIO()):
    s.fake.type("l", lands=False)       # the first keystroke never lands
    settle()
s.fake.in_selection = True              # ... and now the option goes on
del FALLBACKS[:]
BAR.clear()
areas = landing_areas(s)
with contextlib.redirect_stdout(io.StringIO()):
    s.fake.type("lo")                   # the second: clamped into the park
    settle()
check("a KEYSTROKE with In Selection on lands in the current set",
      areas == [D.CURRENT], repr(areas))
check("and rule 1 does not read that as the typed fallback signal",
      not F.fell_back(s.view) and not FALLBACKS, repr(FALLBACKS))
# Not "In selection": a keystroke's landing in the park was find-as-you-
# type's own with the option off too before the suffix was laid by
# insert-then-erase (the rig, 2026-11-13; F-OPT), and _typed_in_park still
# reads one so; the line would be a guess, and the search the reader sees
# is the coalesced one.
check("and it says the coalesced search's own line, not In selection",
      keyed_line(s) == "PdfPane: no match for 'lo'"
      and GONE not in STATUS,
      "keyed=%r said=%r" % (keyed_line(s), STATUS[-2:]))


# Typing, In Selection OFF. The dev rig, 2026-11-13, job fa-isel, on 4213
# and 4215: every change that left two characters or more in the field
# landed in the parked current set, and master said "the search stayed
# inside the selection" 2 to 4 times per query -- a lie, class 1. That was
# the in-place replace of the suffix carrying Sublime's start into the
# current set (INFERRED, rule S); since the suffix is laid by insert-then-
# erase (F-OPT) none is expected to land there, and none did on the rig
# (le-rig8 S0-A: 284 of 284 later keystrokes in the prev set).
# _typed_in_park stays the guard for one that does, so its rows plant the
# start the replace carried there: each change that leaves two characters
# or more searches from the park (type_from). Each way a query reaches the
# field is run, and each must (a) really land in the current set at least
# once, or the check below it proves nothing; (b) say no In selection; and
# (c) search what was typed, from the reader's page, with the options
# kept. The same typings through the fake's own start (rule S) follow: every
# keystroke's landing in the prev set.
class Areas:
    """decoys.decide, recorded: the area of each landing it was asked about,
    and whether it came right after a keystroke."""

    def __init__(self):
        self.real, self.seen = D.decide, []
        D.decide = self

    def __call__(self, find, layout, suffix_start, selection, *args, **kw):
        a, b = selection[0]
        self.seen.append((D.classify(layout, (a - suffix_start,
                                              b - suffix_start)).area,
                          kw.get("typed")))
        return self.real(find, layout, suffix_start, selection, *args, **kw)

    def typed_current(self):
        return sum(1 for area, typed in self.seen
                   if typed and area == D.CURRENT)

    def close(self):
        D.decide = self.real


def keyed(s, text):
    """A keystroke, its search from the fake's own start (rule S)."""
    s.fake.type(text)


def from_park(s, text):
    """A keystroke as the 2026-11-13 rig saw it before F-OPT's fix: a
    change that leaves two characters or more searches from the park."""
    if len(text) < 2:
        s.fake.type(text)
    else:
        type_from(s, text, lambda s: min(s.park()[0]))


def human(s, texts, press=keyed):
    for text in texts:                  # each keystroke's search runs
        press(s, text)
        settle()


def burst(s, texts, press=keyed):
    for text in texts:                  # a tick apart, inside 180 ms
        press(s, text)
        sublime.drain()
    settle()


TYPINGS = (
    # name, the field's query when the panel opens, the query typed before
    # (searched and settled, not checked here), and the typing checked;
    # ctrl+a only selects the field's text, which changes nothing
    ("typed at a human pace into an empty field", "", [],
     lambda s, press: human(s, ["l", "lo", "lor"], press)),
    ("typed in a burst into an empty field", "", [],
     lambda s, press: burst(s, ["l", "lo", "lor"], press)),
    ("typed at a human pace over the previous query", "lorem", [],
     lambda s, press: human(s, ["i", "ip", "ips"], press)),
    ("typed in a burst after ctrl+a, a query typed before", "", ["d", "do"],
     lambda s, press: burst(s, ["l", "lo", "lor", "lore"], press)),
    ("pasted after ctrl+a, a query typed before", "", ["d", "do"],
     lambda s, press: human(s, ["ipsum"], press)),
)
for name, query, before, typing in TYPINGS:
    s = Scene(query=query)
    searches_out_loud(s)
    stored = F.options(s.window)
    with contextlib.redirect_stdout(io.StringIO()):
        human(s, before)
    areas = Areas()
    del STATUS[:]
    del FALLBACKS[:]
    with contextlib.redirect_stdout(io.StringIO()):
        typing(s, from_park)
    areas.close()
    final = s.widget.text
    check("%s from the park: a keystroke landed in the current set" % name,
          areas.typed_current() >= 1, repr(areas.seen))
    check("%s from the park: and nothing says In selection" % name,
          GONE not in STATUS
          and not BAR.reads(GONE, s.view), repr(STATUS))
    check("%s from the park: the query is searched from the reader's page, "
          "the options kept, and no fallback" % name,
          s.v.calls and s.v.calls[-1] == ("start", final, stored, READER)
          and not any(c[0] == "step" for c in s.v.calls)
          and F.options(s.window) == stored
          and keyed_line(s) == "PdfPane: no match for %r" % final
          and not FALLBACKS and not F.fell_back(s.view),
          "%r %r %r" % (s.v.calls[-2:], keyed_line(s), FALLBACKS))

# The same typings through the fake's own start (F-OPT, rule S; INFERRED
# from landings, measured on the suffix laid by insert-then-erase in
# le-rig8 S0-A, 380 of 380 typed landings): every keystroke's landing lies
# in the prev set, none in the current set, and each reads the options it
# was typed with. Red under the suffix replaced in place again.
p1_typed = []
for name, query, before, typing in TYPINGS:
    s = Scene(query=query)
    searches_out_loud(s)
    stored = F.options(s.window)
    with contextlib.redirect_stdout(io.StringIO()):
        human(s, before)
    areas = Areas()
    del STATUS[:]
    del FALLBACKS[:]
    with contextlib.redirect_stdout(io.StringIO()):
        typing(s, keyed)
    areas.close()
    typed_areas = [area for area, typed in areas.seen if typed]
    final = s.widget.text
    if not (typed_areas and set(typed_areas) == {D.PREV}
            and GONE not in STATUS and F.options(s.window) == stored
            and s.v.calls and s.v.calls[-1] == ("start", final, stored,
                                                READER)
            and not FALLBACKS and not F.fell_back(s.view)):
        p1_typed.append("%s: %r %r %r" % (name, areas.seen, s.v.calls[-1:],
                                          FALLBACKS))
check("typed through the find start: every keystroke's landing in the prev "
      "set, the options kept", not p1_typed, "; ".join(p1_typed))

# A paste as the FIRST change after the panel opened on the previous query
# (the calibration's landing just made): measured landing in the current
# set too before F-OPT's fix (fa-isel's arm c, fa-isel2), so the search
# starts from the park here, as in the rows above.
s = Scene(query="lorem")
searches_out_loud(s)
stored = F.options(s.window)
areas = Areas()
del STATUS[:]
del FALLBACKS[:]
with contextlib.redirect_stdout(io.StringIO()):
    type_from(s, "ipsum", lambda s: min(s.park()[0]))
    settle()
areas.close()
check("a paste as the first change, from the park: it landed in the "
      "current set", areas.typed_current() == 1, repr(areas.seen))
check("and nothing says In selection, the paste is searched from the "
      "reader's page, the options kept, and no fallback",
      GONE not in STATUS
      and s.v.calls == [("start", "ipsum", stored, READER)]
      and keyed_line(s) == "PdfPane: no match for 'ipsum'"
      and not FALLBACKS and not F.fell_back(s.view),
      "%r %r %r %r" % (STATUS, s.v.calls, keyed_line(s), FALLBACKS))

# The guard's other half: a KEY's landing inside the typing window is not a
# keystroke's own, even though it is typed and reads no `predicted` either,
# so it spends rule 1's shot as it always did. The route (review of the
# insel fix, F1): a keystroke lands in the park, which leaves rule 1 armed;
# Find's key, inside the 180 ms, lands in the next set; then a keystroke
# searched from the park's end. Read as a keystroke's own, the key's
# landing would keep rule 1 armed, and that last keystroke would send the
# tab to the prompt.
s = Scene(query="")
searches_out_loud(s)
del FALLBACKS[:]
with contextlib.redirect_stdout(io.StringIO()):
    s.fake.type("l", lands=False)
    sublime.drain()
    type_from(s, "lo", lambda s: min(s.park()[0]))
    sublime.drain()
    armed_before = s.tab_state().rule1
    areas = Areas()
    s.window.run_command("find_next")   # the key, inside the typing window
    areas.close()
    armed_after = s.tab_state().rule1
    settle()
    type_from(s, "lox", lambda s: max(s.park()[0]))
    settle()
check("Find's key inside the typing window, after a keystroke in the park: "
      "it lands in the next set, typed",
      armed_before is True and areas.seen == [(D.NEXT, True)],
      "%r %r" % (armed_before, areas.seen))
check("and spends rule 1, so the next keystroke is no fallback",
      armed_after is False and not FALLBACKS and not F.fell_back(s.view),
      "%r %r %s" % (armed_after, FALLBACKS, outcome(s)))

# The positive controls: with In Selection ON, a press -- Find and Find
# Prev from the panel's buttons, which carry no name, the keys, and a
# toggle -- still lands in the park and says so; and so it does right after
# typing, in the same panel session.
PRESSES = (
    ("Find's button", lambda s: s.fake.button("find_next")),
    ("Find Prev's button", lambda s: s.fake.button("find_prev")),
    ("Find's key", lambda s: s.window.run_command("find_next")),
    ("Find Prev's key", lambda s: s.window.run_command("find_prev")),
    ("a toggle", lambda s: s.fake.toggle("case")),
)
for after_typing in (False, True):
    for name, press in PRESSES:
        s = Scene().walking()
        searches_out_loud(s)
        with contextlib.redirect_stdout(io.StringIO()):
            if after_typing:
                human(s, ["i", "ip", "ips"])
                del s.v.calls[:]
            s.fake.in_selection = True
            areas = Areas()
            del STATUS[:]
            BAR.clear()
            press(s)
            settle()
            areas.close()
        check("In Selection on, %s%s: lands in the park and says no "
              "In selection line" % (name, ", after typing" if after_typing
                                     else ""),
              any(area == D.CURRENT and not typed
                  for area, typed in areas.seen)
              and GONE not in STATUS
              and not BAR.reads(GONE, s.view),
              "%r %r showing=%r" % (areas.seen, STATUS, BAR.showing))
        s.fake.in_selection = False

# (1, second half): Find's key pressed inside the typing window, In
# Selection on, lands in the park and is still typed, so landed() returns
# without act(); Escape drops the search it belonged to. A later Find says
# its own line, and nothing says In selection (the line and the note that
# carried it are gone: his "delete it", 2026-12-01; the review's F5).
s = Scene(query="")
listener.on_activated(s.widget)
searches_out_loud(s)
with contextlib.redirect_stdout(io.StringIO()):
    s.fake.type("l", lands=False)
    settle()
    s.fake.type("lo")
    s.fake.in_selection = True
    s.window.run_command("find_next")   # lands in the park
    # Escape before the coalescing timer runs: the search it belonged to is
    # dropped and never happens.
    s.window.run_command("hide_panel", {"cancel": True})
    settle()
s.fake.in_selection = False
BAR.clear()
del s.v.calls[:]
F.act(s.window, "next")                 # ... and, much later, Find
settle()
check("a landing in the park, then a later Find: its own line",
      GONE not in STATUS and keyed_line(s) == "PdfPane: match 3 of 9",
      "said=%r keyed=%r" % (STATUS[-2:], keyed_line(s)))


# (2): a stray with the panel CLOSED -- which no check had ever covered.
for panel_open in (True, False):
    s = Scene().walking()
    if not panel_open:
        s.window.run_command("hide_panel")
        settle()
    host_y = max(0.0, s.v.layout.offsets()[s.v.host_page] - 400.0)
    s.view.set_viewport_position((0.0, s.v.layout.offsets()[2] + 300.0))
    s.v.poll()
    settle()
    reader = s.view.viewport_position()
    del FALLBACKS[:]
    # A click in the strip beside a title, several pages from the match;
    # then Sublime shows the new park after the listeners (rule 3), which
    # is the search's page line and not where the reader is.
    s.view.selection[:] = [sublime.Region(s.v.line_start(2))]
    s.view.selection.tell()
    s.view.set_viewport_position((0.0, host_y))
    settle()
    check("a stray with the panel %s leaves the view with the reader"
          % ("up" if panel_open else "CLOSED"),
          abs(s.view.y - reader[1]) < 1.0,
          "y=%.1f, the reader at %.1f, the search's page at %.1f"
          % (s.view.y, reader[1], host_y))
    check("and re-parking after it is no fallback signal (panel %s)"
          % ("up" if panel_open else "CLOSED"),
          not FALLBACKS and not F.fell_back(s.view), repr(FALLBACKS))


# (2, the other half, 2026-09-23): THE ARROW AFTER THAT CLICK -- his jump.
#
# The chain, measured in a running 4213 (../PdfPane-Rig, ANSWERS.md, "the
# arrow after it -- and WHICH arrow"): the click re-parks the caret on the
# MATCH's page, the reader is pages away, and `right` -- which reached no
# binding of PdfPane's -- ran Sublime's own `move` on that caret. Sublime
# scrolled to the match's page to SHOW the caret and only then told the
# plugin, so the landing carried y=0.0 while the view had been at 11779,
# and the stray branch read that as the reader's position and put it back
# there. Both panel states, and whichever side of the listeners the scroll
# falls on.


def click_then_arrow(panel_open, scrolls_first):
    """The reported case end to end. Returns the scene, the reader's y and
    the match's page, so a check can name all three."""
    s = Scene().walking()
    view, v = s.view, s.v
    if not panel_open:
        s.window.run_command("hide_panel")
        settle()
    match_y = max(0.0, v.layout.offsets()[v.host_page] - 400.0)
    view.set_viewport_position((0.0, v.layout.offsets()[2] + 300.0))
    v.poll()
    settle()
    reader = view.viewport_position()
    view.selection[:] = [sublime.Region(v.line_start(2))]   # beside a title
    view.selection.tell()
    view.set_viewport_position((0.0, match_y))  # Sublime shows the new park
    settle()
    v.poll()
    del FALLBACKS[:]
    # `right`: Sublime's own move, which DOES reach the command hook --
    # `on_text_command saw move` is in the ring before every one of these.
    caret = max(s.park()[0]) + 1
    listener.on_text_command(view, "move", {"by": "characters",
                                            "forward": True})
    if scrolls_first:                   # Sublime shows the caret, then tells
        view.set_viewport_position((0.0, match_y))
        view.selection[:] = [sublime.Region(caret)]
        view.selection.tell()
    else:                               # ... or tells, then shows (rule 3)
        view.selection[:] = [sublime.Region(caret)]
        view.selection.tell()
        view.set_viewport_position((0.0, match_y))
    settle()
    return s, reader[1], match_y


for panel_open in (True, False):
    for scrolls_first in (True, False):
        s, reader_y, match_y = click_then_arrow(panel_open, scrolls_first)
        where = "panel %s, Sublime scrolls %s" % (
            "up" if panel_open else "CLOSED",
            "first" if scrolls_first else "after")
        check("a caret move Sublime scrolled for leaves the reader where "
              "he was (%s)" % where, abs(s.view.y - reader_y) < 1.0,
              "y=%.1f, the reader at %.1f, the match's page at %.1f"
              % (s.view.y, reader_y, match_y))
        check("and it makes no fallback signal (%s)" % where,
              not FALLBACKS and not F.fell_back(s.view)
              and s.v.tab_place.restore.displaced is None,
              "%r displaced=%r" % (FALLBACKS, s.v.tab_place.restore.displaced))

# The click itself is untouched by that: it reveals nothing, so the view it
# arrives with IS the reader's -- including the 125 ms in which the poll has
# not caught up with their wheel yet. The name of a caret move that never
# landed must not be pinned on it.
s = Scene().walking()
view, v = s.view, s.v
listener.on_text_command(view, "move", {"by": "characters", "forward": True})
settle()                                # the tick the hold expires on
y = view.y + 600.0
view.set_viewport_position((0.0, y))    # the reader scrolls; no poll yet
view.selection[:] = [sublime.Region(v.line_start(2))]   # ... then clicks
view.selection.tell()
settle()
check("a caret move that never landed does not follow the next click",
      view.y == y, "%r, the reader at %r" % (view.y, y))

# And a click that follows a caret move IN THE SAME TICK -- drag_select is
# not `move`, and the hold is consumed by the landing it belongs to.
s = Scene().walking()
view, v = s.view, s.v
v.poll()
y = view.y + 600.0
view.set_viewport_position((0.0, y))
listener.on_text_command(view, "drag_select", {"event": {"x": 1, "y": 1}})
view.selection[:] = [sublime.Region(v.line_start(2))]
view.selection.tell()
settle()
check("a click's own command is no reveal either", view.y == y,
      "%r, the reader at %r" % (view.y, y))

# And left/right IN THE FIELD are `move` too -- of the query's caret, which
# reveals nothing in the tab. The hook is handed the widget, not the tab.
s = Scene().walking()
view, v = s.view, s.v
v.poll()
y = view.y + 600.0
view.set_viewport_position((0.0, y))
listener.on_text_command(s.widget, "move", {"by": "characters",
                                            "forward": True})
view.selection[:] = [sublime.Region(v.line_start(2))]   # a click, same tick
view.selection.tell()
settle()
check("a caret move in the find FIELD is not the tab's caret", view.y == y,
      "%r, the reader at %r" % (view.y, y))
check("...and nothing was read for it either: no view, no reading",
      F._state(s.window).revealed is None,
      repr(F._state(s.window).revealed))


# THE PRE-HOOK'S READING (2026-09-23, rig run `20260923-095654`). At
# on_text_command for a `move` the viewport is still the reader's to the
# pixel; 0.9 ms later, inside the selection event, Sublime has scrolled.
# So the hook reads it there and the landing restores to THAT, instead of
# remembered_position(), which is the last poll and up to poll_ms stale.
#
# THE CASE IS THE WHEEL WITH NO POLL IN BETWEEN. The reader wheels 600 px,
# presses a revealing caret key, and must stay where he wheeled. Both
# shapes of it: the key that reveals NOTHING (shift+right inside the host
# line, which is on screen -- the view never moves, and the old rule pulled
# him back to the poll all the same), and the key that DOES reveal
# (Sublime scrolls to the match's page, and the restore has to undo exactly
# that much and no more).
for reveals in (False, True):
    for panel_open in (True, False):
        s = Scene().walking()
        view, v = s.view, s.v
        if not panel_open:
            s.window.run_command("hide_panel")
            settle()
        v.poll()                        # the poll's reading, then stale
        settle()
        polled = view.y
        view.set_viewport_position((0.0, polled + 600.0))   # THE WHEEL
        wheeled = view.y
        park = s.park()[0]
        host_y = max(0.0, v.layout.offsets()[v.host_page] - 400.0)
        listener.on_text_command(view, "move", {"by": "characters",
                                                "forward": True,
                                                "extend": not reveals})
        view.selection[:] = [sublime.Region(min(park), min(park) + 1)]
        if reveals:                     # Sublime scrolls to show the caret
            view.set_viewport_position((0.0, host_y))
        view.selection.tell()
        settle()
        where = "%s, panel %s" % ("it reveals" if reveals else "it reveals "
                                  "nothing", "up" if panel_open else "CLOSED")
        check("a wheel with no poll, then a caret key: the wheel stands "
              "(%s)" % where, abs(view.y - wheeled) < 1.0,
              "y=%.1f, the wheel left him at %.1f, the poll had %.1f"
              % (view.y, wheeled, polled))

# TWO MOVES IN ONE TICK. The second hook overwrites the first's hold, and
# what it reads is right either way: before the first landing nothing has
# scrolled, and after it a restore of ours is pending -- so
# reader_position() answers that restore's TARGET rather than the view it
# is on its way to undo. Both orders, in one scene each.
s = Scene().walking()
view, v = s.view, s.v
v.poll()
settle()
view.set_viewport_position((0.0, view.y + 600.0))       # the wheel
wheeled = view.y
park = s.park()[0]
host_y = max(0.0, v.layout.offsets()[v.host_page] - 400.0)
# TWO DIFFERENT commands, and a second wheel between them, so that keeping
# the FIRST hold is visible in both fields. Two `move`s from one position
# are indistinguishable, and a check that cannot tell them apart is a
# check a mutant walks through (review, 2026-09-23).
listener.on_text_command(view, "move", {"by": "characters", "forward": True})
first = F._state(s.window).revealed
view.set_viewport_position((0.0, wheeled + 300.0))      # he wheels again
wheeled = view.y
listener.on_text_command(view, "move_to", {"to": "eof"})
check("two moves before any landing: the hold is the SECOND one's, name "
      "and reading both",
      first is not None and first.command == "move"
      and F._state(s.window).revealed.command == "move_to"
      and abs(F._state(s.window).revealed.position[1] - wheeled) < 1.0
      and abs(first.position[1] - wheeled) > 1.0,
      "first %r, then %r, the second wheel left him at %.1f"
      % (first, F._state(s.window).revealed, wheeled))
view.selection[:] = [sublime.Region(min(park), min(park) + 1)]
view.set_viewport_position((0.0, host_y))
view.selection.tell()
settle()
check("...and the one landing that follows them puts the wheel back",
      abs(view.y - wheeled) < 1.0,
      "y=%.1f wheel=%.1f" % (view.y, wheeled))

s = Scene().walking()
view, v = s.view, s.v
v.poll()
settle()
view.set_viewport_position((0.0, view.y + 600.0))
wheeled = view.y
park = s.park()[0]
host_y = max(0.0, v.layout.offsets()[v.host_page] - 400.0)
listener.on_text_command(view, "move", {"by": "characters", "forward": True})
view.selection[:] = [sublime.Region(min(park), min(park) + 1)]
view.set_viewport_position((0.0, host_y))       # Sublime shows the caret
view.selection.tell()                           # ... the first landing
# The restore it began is still PENDING here: the view is Sublime's, the
# reader's is the restore's target. The second hook must read the target.
listener.on_text_command(view, "move", {"by": "characters", "forward": True})
check("a move read while the first one's restore is pending reads that "
      "restore's TARGET, not the view it is undoing",
      abs(F._state(s.window).revealed.position[1] - wheeled) < 1.0
      and abs(view.y - host_y) < 1.0,
      "%r, the wheel left him at %.1f, the view is at %.1f"
      % (F._state(s.window).revealed, wheeled, view.y))
view.selection[:] = [sublime.Region(min(park) + 1, min(park) + 2)]
view.set_viewport_position((0.0, host_y))
view.selection.tell()                           # ... the second landing
settle()
check("...and after both landings the reader is back at his wheel",
      abs(view.y - wheeled) < 1.0,
      "y=%.1f wheel=%.1f host=%.1f" % (view.y, wheeled, host_y))

# A READING THAT BELONGS TO ANOTHER TAB. The hold names the view whose
# caret moved, because the reading is THAT view's viewport: spending it on
# a landing in a second PDF tab of the same window would write one tab's y
# into the other. NO ROUTE REACHES THIS TODAY -- _moved_caret arms only for
# the target, and a target change clears the tab it left (_target_changed),
# so the other tab's landings return early on `tab.layout is None`. So this
# is the guard's own check, with the hold set by hand and said so, not a
# scene: an invariant that is cheap to assert and silent to lose.
s = Scene().walking()
view, v = s.view, s.v
view2, v2 = tab(s.window)               # a second PDF tab, never the target
v.poll()
settle()
polled = view.y
view.set_viewport_position((0.0, polled + 600.0))       # the wheel
park = s.park()[0]
host_y = max(0.0, v.layout.offsets()[v.host_page] - 400.0)
F._state(s.window).hold("revealed",
                        F._Revealed("move", view2.id(), (0.0, 0.0),
                                    v.tab_place.destinations))
view.selection[:] = [sublime.Region(min(park), min(park) + 1)]
view.set_viewport_position((0.0, host_y))
view.selection.tell()
settle()
check("a reading belonging to another tab is not spent here: the fallback",
      abs(view.y - polled) < 1.0,
      "y=%.1f, the fallback is the poll at %.1f, the other tab's reading "
      "was 0.0" % (view.y, polled))

# A READING THIS PACKAGE OVERTOOK (review, 2026-09-23). The one thing
# remembered_position() has over a read one is that it REFRESHES: it
# follows _scroll_to, so a destination of ours is the reader's from the
# moment it is set. A frozen reading cannot do that, so it carries the
# destination COUNT it was taken at and stands down when that has moved.
# The chain: poll, `move` arms, the landing is swallowed by an edit of
# ours so the hold survives its tick, one of our own scroll keys sets a
# destination, and the next stray must go to the DESTINATION and not to
# where the reader was before the key. Not reachable by hand -- it needs a
# swallowed landing and a key inside one ~2.4 ms frame -- but it is the
# same class `_scroll_to` writing last_position was added to close.
s = Scene().walking()
view, v = s.view, s.v
v.poll()
settle()
polled = view.y
listener.on_text_command(view, "move", {"by": "characters", "forward": True})
before = v.tab_place.destinations
v._shared.busy += 1                     # our own edit swallows the landing
park = s.park()[0]
view.selection[:] = [sublime.Region(min(park), min(park) + 1)]
view.selection.tell()
v._shared.busy -= 1
P.PdfPaneScrollCommand(view).run(None, by="viewport", amount=0.15)
destination = view.y
check("a scroll key of ours counts itself, so a frozen reading can tell",
      v.tab_place.destinations > before and abs(destination - polled) > 1.0,
      "destinations %d -> %d, y %.1f -> %.1f"
      % (before, v.tab_place.destinations, polled, destination))
view.selection[:] = [sublime.Region(v.line_start(2))]   # ... then a click
view.selection.tell()
settle()
check("a reading this package overtook stands down: the DESTINATION wins",
      abs(view.y - destination) < 1.0,
      "y=%.1f, our key left him at %.1f, the frozen reading was %.1f"
      % (view.y, destination, polled))

# THE HOLD EXPIRING WITH NO LANDING, read for its reading this time: the
# caret could not move, nothing landed, and the tick took the whole record
# away -- not just the name.
s = Scene().walking()
view, v = s.view, s.v
v.poll()
listener.on_text_command(view, "move", {"by": "characters", "forward": True})
check("a move that never landed holds a reading for the tick",
      F._state(s.window).revealed is not None,
      repr(F._state(s.window).revealed))
settle()
check("...and the tick takes the reading away with the name",
      F._state(s.window).revealed is None,
      repr(F._state(s.window).revealed))

# THE MENU ROUTE, AND WHY THE TWO PATHS DIFFER. Find > Find Next reaches
# no command hook, so there was no pre-hook and nothing to read; the
# landing is placed by its SHAPE instead and restores to
# remembered_position() -- exactly as it did before this change, WITH that
# route's own staleness. Driven here with the same wheel-and-no-poll the
# caret path now survives, so the check says which of the two answers this
# route gives: it goes back to the POLL, not to the wheel. That is the cost
# that is left, pinned rather than argued about, and a route that started
# answering reader_position() instead would bring the menu jump back.
s = Scene().walking()
view, v = s.view, s.v
v.poll()
settle()
polled = view.y
view.set_viewport_position((0.0, polled + 600.0))       # the wheel, no poll
wheeled = view.y
# X2's recipe: a real find landing the decoder cannot place, so it is a
# stray whose SHAPE is a match -- the Find menu's own route, which reaches
# no command hook at all.
region = v.suffix_region()
second = [p for p in s.v.decoys.next.variants if p.copy == 2][0]
s.tab_state().last_landing = None       # a start the decoder does not model
s.fake.land([STAND_IN.search(view.text, "lorem",
                             region.begin() + second.start,
                             True, True, False, False, wrap=False)])
check("the menu's find reaches no hook, so nothing is held for it",
      F._state(s.window).revealed is None,
      repr(F._state(s.window).revealed))
settle()
check("a menu find's landing restores by SHAPE, to the POLL -- the "
      "staleness this route keeps", abs(view.y - polled) < 1.0
      and abs(wheeled - polled) > 1.0,
      "y=%.1f, the poll had %.1f, the wheel left him at %.1f"
      % (view.y, polled, wheeled))

# A KEY OF OURS, then a caret key inside one poll (review, 2026-09-23).
# `remembered_position()` falls back on the last poll, and the poll runs
# eight times a second -- so until _scroll_to() started writing
# last_position, a landing inside that window put back the view from
# BEFORE the scroll key the reader had just pressed. Down, then shift+down
# 10 ms later, and the page came back up.
s = Scene().walking()
view, v = s.view, s.v
v.poll()
settle()
polled = view.y
P.PdfPaneScrollCommand(view).run(None, by="viewport", amount=0.15)
settle()
after_key = view.y
check("our own scroll key is where the reader is, before any poll",
      v.tab_place.remembered_position()[1] == after_key and after_key != polled,
      "remembered %r, the key left him at %r, the poll had %r"
      % (v.tab_place.remembered_position()[1], after_key, polled))
park = s.park()[0]
listener.on_text_command(view, "move", {"by": "lines", "forward": True,
                                        "extend": True})
view.selection[:] = [sublime.Region(min(park), min(park) + 1)]
view.selection.tell()
settle()
check("a key of ours, then a caret key inside one poll: our key survives",
      abs(view.y - after_key) < 1.0,
      "y=%.1f, our key left him at %.1f, the poll had %.1f"
      % (view.y, after_key, polled))

# The same for the sideways key, which moves x and must not let a landing
# put the old x back.
s = Scene().walking()
view, v = s.view, s.v
view.extent = (4000.0, view.extent[1])          # wide enough to scroll
v.width = 4000.0        # its paper too: the across clamp reads it (D2)
v.poll()
settle()
P.PdfPaneScrollCommand(view).run(None, by="viewport", amount=0.15,
                                 across=True)
settle()
after_key = (view.x, view.y)
check("and the sideways key is remembered too",
      v.tab_place.remembered_position() == after_key and view.x > 0.0,
      "remembered %r, the key left him at %r"
      % (v.tab_place.remembered_position(), after_key))

# ctrl+a and ctrl+l, the two selection commands Sublime's own keymap binds
# in a PDF tab and PdfPane refuses neither. The rig measured them on 4213
# (../PdfPane-Rig, runs 20260923-093311 and -093357) and they are OPPOSITE,
# which is the whole reason the list is measured rather than reasoned:
#
#   ctrl+a  select_all -- the selection becomes the whole buffer and
#           Sublime does NOT scroll to the caret at its end. The landing
#           carried the reader's own y. Nothing to undo, nothing armed.
#   ctrl+l  expand_selection -- it DOES reveal, and the landing carried
#           vp=[0.0, 975.0] with the reader at 11700: a 10,725 px jump,
#           the same shape as the arrow.
for panel_open in (True, False):
    s = Scene().walking()
    view, v = s.view, s.v
    if not panel_open:
        s.window.run_command("hide_panel")
        settle()
    v.poll()
    settle()
    reader = view.y
    listener.on_text_command(view, "select_all", {})
    check("select_all arms nothing: it was measured NOT to reveal (panel %s)"
          % ("up" if panel_open else "CLOSED"),
          F._state(s.window).revealed is None,
          repr(F._state(s.window).revealed))
    # And the event it makes, with the view where the reader left it --
    # which is what the rig read inside the landing.
    view.selection[:] = [sublime.Region(0, view.size())]
    view.selection.tell()
    settle()
    check("...and the reader stays where he was (panel %s)"
          % ("up" if panel_open else "CLOSED"),
          abs(view.y - reader) < 1.0,
          "y=%.1f reader=%.1f" % (view.y, reader))

s = Scene().walking()
view, v = s.view, s.v
v.poll()
settle()
polled = view.y
# The wheel first, so the reading and the poll DISAGREE: without it both
# answers are the same number and the check sees nothing (review).
view.set_viewport_position((0.0, polled + 600.0))
reader = view.y
park = s.park()[0]
listener.on_text_command(view, "expand_selection", {"to": "line"})
check("expand_selection DOES arm: measured to reveal, and to jump",
      getattr(F._state(s.window).revealed, "command", None)
      == "expand_selection",
      repr(F._state(s.window).revealed))
check("...and the arm carries the reader's WHEEL, not the poll behind it",
      F._state(s.window).revealed.position == (view.x, reader)
      and F._state(s.window).revealed.view_id == view.id()
      and abs(reader - polled) > 1.0,
      "%r, the wheel left him at %r, the poll had %r"
      % (F._state(s.window).revealed, reader, polled))
# ctrl+l takes the whole line the caret is on -- here, the host line.
start = view.text.rfind("\n", 0, min(park)) + 1
stop = view.text.find("\n", min(park))
stop = len(view.text) if stop < 0 else stop
view.set_viewport_position((0.0, max(0.0, v.layout.offsets()[v.host_page])))
view.selection[:] = [sublime.Region(start, stop)]
view.selection.tell()
settle()
check("...and the reader stays where he was", abs(view.y - reader) < 1.0,
      "y=%.1f reader=%.1f" % (view.y, reader))


# (5): incremental find has a field of its own, and it is not ours.
s = Scene(query="lorem").walking()
check("ctrl+i in the field reaches the hook and is not intercepted",
      listener.on_window_command(s.window, "show_panel",
                                 {"panel": "incremental_find"}) is None)
s.window.panel = "incremental_find"
inc = Widget(s.window, "")
inc.element = lambda: "incremental_find:input"
listener.on_activated(inc)
check("incremental_find:input is not taken for the find field",
      not F.is_find_widget(inc))
check("and activating it leaves the PDF tab as the panel's target",
      F.target_of(s.window) is not None
      and F.target_of(s.window).id() == s.view.id()
      and s.v.host_page is not None,
      "target=%r host_page=%r" % (F.target_of(s.window), s.v.host_page))
check("so the field PdfPane reads a query from is still the find panel's",
      F.find_widget(s.window) is not None
      and F.find_widget(s.window).id() == s.widget.id(),
      repr(F.field_query(s.window)))
del s.v.calls[:]
inc.text = "zz"
listener.on_modified(inc)
settle()
check("typing in it lays no decoys for the incremental query",
      getattr(s.v.decoys, "query", None) != "zz",
      repr(getattr(s.v.decoys, "query", None)))
check("and starts no search for it", not any(
    c[0] == "start" and c[1] == "zz" for c in s.v.calls), repr(s.v.calls))
listener.on_window_command(s.window, "hide_panel", {"cancel": True})
s.window.panel = None
del s.v.calls[:]
P.PdfPaneFindNextCommand(s.view).run(None, forward=True, from_key=True)
settle()
check("so F3 in the tab afterwards searches the FIND panel's query, which "
      "the reader can still see", F.field_query(s.window) == "lorem"
      and not any("zz" in repr(c) for c in s.v.calls), repr(s.v.calls))


# (6): the refusals cover the whole family -- TWO predicates, not one.
FAMILY = ("find:input", "replace:input:find", "replace:input:replace",
          "find_in_files:input:find", "find_in_files:input:location",
          "find_in_files:input:replace")
s = Scene(query="lorem").walking()
s.window.panel = "replace"
missed, named, acted = [], [], []
for element in FAMILY:
    w = Widget(s.window, "lorem")
    w.element = lambda e=element: e
    s.window.focus_view(w)              # as the editor focuses one
    if F.is_find_widget(w) != (element == "find:input"):
        named.append(element)
    for name in ("replace_next", "replace_all"):
        what = P._FIND_UNSUPPORTED[name]
        if listener.on_window_command(s.window, name, None) \
                != ("pdf_pane_find_unsupported_window", {"what": what}):
            missed.append((element, name, "window"))
        if listener.on_text_command(w, name, None) \
                != ("pdf_pane_find_unsupported", {"what": what}):
            missed.append((element, name, "text"))
    # An ACTION is not a refusal: Find All Under searches the FIND
    # panel's query, so anywhere but the query field it would search text
    # the reader cannot see -- bug 5 through the other door.
    # The text hook is handed the input itself and tells them apart; the
    # window hook sees the tab (find fix item 1, above) and acts from
    # every one of them.
    answered = (listener.on_window_command(s.window, "find_all_under", None),
                listener.on_text_command(w, "find_all_under", None))
    wanted = (("pdf_pane_find_first_window", {}), ("pdf_pane_find_first", {})) \
        if element == "find:input" else (("pdf_pane_find_first_window", {}),
                                         None)
    if answered != wanted:
        acted.append((element, answered))
check("Replace and Replace All are refused from every find-family input",
      not missed, repr(missed))
check("while the QUERY field stays narrow: only find:input names it",
      not named, repr(named))
check("and Find All Under is ACTED on from the query field alone (the "
      "text hook; the window hook acts from all: find fix item 1)",
      not acted, repr(acted))
other = Widget(s.window, "x")
other.element = lambda: "console:input"
s.window.focus_view(other)
check("and a widget outside the family is still left alone by the text "
      "hook (the window hook refuses it as the tab's: find fix item 1)",
      listener.on_window_command(s.window, "replace_next", None)
      == ("pdf_pane_find_unsupported_window",
          {"what": P._FIND_UNSUPPORTED["replace_next"]})
      and listener.on_text_command(other, "replace_next", None) is None)
s.window.focus_view(s.widget)
s.window.panel = "find"


# (4): "nothing to replace" carries the package's prefix, like every other
# message it says (tests/test_wiring.py pins the README to it).
check("NOTHING_TO_REPLACE says who is talking",
      P.NOTHING_TO_REPLACE.startswith("PdfPane: "), P.NOTHING_TO_REPLACE)
check("and so does the swap's own message",
      P.SWAPPED_FOR_FIND.startswith("PdfPane: "), P.SWAPPED_FOR_FIND)


# -- F-OPT: the panel's options read after a keystroke ----------------------
#
# docs/PLAN.md, F-OPT (design rev 2.3, ~/.claude-scratch/pdfpane/fopt/
# design.md, section 8). The dev rig (le-rig4, le-rig6) found a toggle after
# a keystroke unread, and a deletion reading options nobody set: the
# in-place replace of the suffix carried Sublime's find start deep into the
# current set (INFERRED, rule S). The suffix on its own line is now laid by
# insert-then-erase, which sends that start to the suffix's first
# character, where every toggle reads (le-rig8 S0-A). "Read" means what the
# reader can check: PdfPane's options equal the buttons (the fake's), Find
# All's header names exactly them, and Enter searches with them. Regex for
# a query without metacharacters is the known limit, so the regex rows use
# `t.e`. Each step settles, as a person's pace does, unless it ends in "!".

F_KEYS = {"case": "toggle_case_sensitive", "whole_word": "toggle_whole_word",
          "regex": "toggle_regex"}
TYPE_THE = [("type", "t"), ("type", "th"), ("type", "the")]
TYPE_TE = [("type", "t"), ("type", "t."), ("type", "t.e")]


def f_step(s, step):
    kind, arg = step[0].rstrip("!"), (step[1:] or (None,))[0]
    if kind == "type":
        s.fake.type(arg)
    elif kind == "key":                 # the toggle's key: a command first
        s.window.run_command(F_KEYS[arg])
        s.fake.toggle(arg)
    elif kind == "click":               # the button: no command at all
        s.fake.toggle(arg)
    elif kind == "enter":
        P.PdfPaneFindStepCommand(s.widget).run(None, forward=True)
    elif kind == "shift+enter":
        P.PdfPaneFindStepCommand(s.widget).run(None, forward=False)
    elif kind == "find":                # the Find button
        s.fake.button("find_next")
    elif kind == "tab and back":        # a click on the tab, then the field
        listener.on_activated(s.view)
        listener.on_activated(s.widget)
    elif kind == "reopen":              # Escape twice, ctrl+f
        s.window.run_command("hide_panel", {"cancel": True})
        P.PdfPaneFindCommand(s.view).run(None)
    # -- the save (fopt-save): its keyed pre, the save open, X's end --------
    elif kind == "pre-save":            # on_pre_save: the host line erased
        s.v.clear_suffix(relay=True)
        s.fake.lose_start()
    elif kind == "gap":                 # the save open: no lay until its end
        V.SAVES[s.view.buffer_id()] = P._Gap()
    elif kind == "relay":               # the save's end: relay_host
        V.SAVES.pop(s.view.buffer_id(), None)
        s.focus_at_relay = F.focused_widget(s.window)   # F, for the route
        V.relay_host(s.view)
    elif kind == "reader up":           # the reader scrolls to page 2
        reader_at(s.view, s.v, 2)
    elif kind == "reader to 0 with the host on 1":
        # S0-D7's geometry: ctrl+f in the field on page 1 (Sublime's own
        # show_panel) lays the host there, then the reader goes to page 0,
        # where the relay lays it again.
        reader_at(s.view, s.v, 1)
        s.window.run_command("show_panel", {"panel": "find",
                                            "reverse": False})
        settle()
        reader_at(s.view, s.v, 0)
    elif kind == "letter":              # a keystroke at the field's selection
        s.fake.keystroke(arg)
    elif kind == "front":               # this window is the active one
        make_active(s.window)
    elif kind == "field click":         # the find field's activation
        s.window.focused = s.widget
        listener.on_activated(s.widget)
        if arg is not None:
            s.widget.caret(arg)         # the click's caret
    elif kind == "tab click":           # the tab's activation
        listener.on_deactivated(s.widget)
        s.window.focused = s.view
        listener.on_activated(s.view)
    elif kind == "switch away":         # another window or program in front
        # The field deactivates (le-rig11 141117 line 86, a window switch;
        # le-rig13 S0-APPSW, a program or a minimize); for a window the
        # active window moves, for a program it does not.
        if F.focused_widget(s.window) == s.widget.id():
            listener.on_deactivated(s.widget)
        if arg == "window":
            s.other = getattr(s, "other", None) or Window()
            make_active(s.other)
    elif kind == "back":                # the return: the field re-activates
        make_active(s.window)           # (le-rig11 S0-BGSHOW, both builds)
        s.window.focused = s.widget
        listener.on_activated(s.widget)
    else:
        raise ValueError(step)
    if not step[0].endswith("!"):
        settle()


def f_bits(flags):
    return "".join(c if on else "." for c, on in
                   zip("RCW", (flags.regex, flags.case, flags.whole_word)))


def f_read(s):
    """After a route: '' when the reader reads the buttons' options
    everywhere, else what differs. Find All first (it moves no host), then
    Enter."""
    want = s.fake.options
    got = F.options(s.window)
    del s.v.calls[:]
    s.fake.button("find_all")
    settle()
    listed = ("list",) in s.v.calls
    header = F.matches._flag_words(s.v.search.flags) if s.v.search else None
    P.PdfPaneFindStepCommand(s.widget).run(None, forward=True)
    settle()
    enter = s.v.search.flags if s.v.search else None
    if got == want and listed and header == F.matches._flag_words(want) \
            and enter == want:
        return ""
    return "buttons %s PdfPane %s header %r enter %s%s" % (
        f_bits(want), f_bits(got), header, enter and f_bits(enter),
        "" if listed else " (nothing listed)")


def f_route(steps, read_after, query=""):
    """`steps` from a panel opened on `query`, read after each step whose
    index is in `read_after`, each in a scene of its own (Enter moves the
    host): the misreadings, as 'step: what differs'."""
    wrong = []
    for at in read_after:
        s = Scene(query=query)
        with contextlib.redirect_stdout(io.StringIO()):
            for step in steps[:at + 1]:
                f_step(s, step)
            said = f_read(s)
        if said:
            wrong.append("after %s: %s" % ("/".join(
                str(x) for x in steps[at]), said))
    return wrong


# F1: typed letter by letter, each keystroke settled; ON, a letter, OFF.
for flag, typed, more in (("case", TYPE_THE, "then"),
                          ("whole_word", TYPE_THE, "then"),
                          ("regex", TYPE_TE, "t.en")):
    for via in ("key", "click"):
        steps = typed + [(via, flag), ("type", more), (via, flag)]
        wrong = f_route(steps, (len(typed), len(steps) - 1))
        check("F1 %r typed, %s ON by %s, a letter, OFF: read"
              % (typed[-1][1], flag, via), not wrong, "; ".join(wrong))

# F1b: the typing window -- the toggle before the keystroke's coalesced
# search, read through the typed branch. Headless only: no rig row has
# placed a toggle within 0.18 s of a keystroke (PLAN's 2026-11-13
# declaration stands).
for flag, typed in (("case", TYPE_THE), ("whole_word", TYPE_THE),
                    ("regex", TYPE_TE)):
    for via in ("key", "click"):
        steps = typed[:-1] + [("type!", typed[-1][1]), (via, flag)]
        s = Scene(query="")
        with contextlib.redirect_stdout(io.StringIO()):
            for step in steps[:-1]:
                f_step(s, step)
            del F.TRACE[:]              # capped at TRACE_MAX: no index
            typing = F._state(s.window).typing
            f_step(s, steps[-1])
            lines = [t for t in F.TRACE if t.startswith("landing")]
            said = f_read(s)
        typed_read = bool(lines) and "right after a keystroke; options now" \
            in lines[-1]
        check("F1b %r typed, %s ON by %s inside the typing window: read "
              "through the typed branch" % (typed[-1][1], flag, via),
              typing and typed_read and not said,
              "typing=%r %r %s" % (typing, lines[-1:], said))

# F2: deletions, nothing toggled: the options stay all off.
wrong = []
for steps in (TYPE_THE + [("type", "th")],
              [("type", "T"), ("type", "Th"), ("type", "The"), ("type", "Th")],
              [("type", "a"), ("type", "an"), ("type", "and"), ("type", "an")],
              TYPE_THE + [("type", "te")]):
    wrong += f_route(steps, (len(steps) - 1,))
check("F2 Backspace on the/The/and, mid-word on the -> te: all off, the "
      "header without brackets", not wrong, "; ".join(wrong))

# F3: the host moved by Enter (5 -> 9) or shift+Enter (5 -> 1), then a
# toggle: read, the fake wrapping. The route's proof is the host's page.
for name, move, page in (("Enter", "enter", HIT[1]),
                         ("shift+Enter", "shift+enter", HIT[-1])):
    steps = TYPE_THE + [(move,), ("key", "case")]
    s = Scene(query="")
    with contextlib.redirect_stdout(io.StringIO()):
        for step in steps[:-1]:
            f_step(s, step)
    moved_to = s.v.host_page
    wrong = f_route(steps, (len(steps) - 1,))
    check("F3 'the' typed, %s (host %d -> %d), case ON: read"
          % (name, READER, page), moved_to == page and not wrong,
          "host %r; %s" % (moved_to, "; ".join(wrong)))

# F4: the next hit on the host's own page, as on the rig (le-rig6
# Q2-findbtn), so a Find click leaves the host where it is.
real_next = HIT[1]
HIT[1] = READER
for name, between in (("the Find button", ("find",)),
                      ("a click on the tab and back", ("tab and back",))):
    steps = TYPE_THE + [between, ("key", "case")]
    wrong = f_route(steps, (len(steps) - 1,))
    check("F4 'the' typed, %s, case ON: read" % name, not wrong,
          "; ".join(wrong))
HIT[1] = real_next

# F8: le-rig6's Q1 route -- ON, reopen (the calibration reads it), a
# letter, OFF -- by key and by click; read after the reopen's calibration
# and at the OFF step.
for flag in ("case", "whole_word"):
    for via in ("key", "click"):
        steps = TYPE_THE + [(via, flag), ("reopen",), ("type", "then"),
                            (via, flag)]
        wrong = f_route(steps, (len(TYPE_THE) + 1, len(steps) - 1))
        check("F8 'the', %s ON by %s, reopen, 'then', OFF: read" % (flag, via),
              not wrong, "; ".join(wrong))


# -- F-OPT, the save: the relay's re-show (fopt-save) ------------------------
#
# docs/PLAN.md, F-OPT, "The save"; design ~/.claude-scratch/pdfpane/
# fopt-save/design.md rev 3.1, section 5. A save's keyed pre erases the host
# line (pre-save), the save stays open (gap: no lay until its end), and X's
# end relays (relay: the tick after, _Tab.rewritten lays it again). After
# it a toggle landed in the current set, unread (le-rig8; FakeFind's
# lose_start, INFERRED H-T). With the panel up, the field holding the
# keyboard in the window in front, the relay shows the panel again
# (_reshow with keep_field), whose calibration reads a toggle pressed in
# the gap and, for that calibration only, redoes a live search made with
# other options (C-ACT). Anywhere else the re-show is owed to the field's
# next activation (reshow_owed, note_active). Every row first checks its
# route ran: the relay reached rewritten, and the focus is the row's.

SAVE = [("pre-save",), ("gap",), ("relay",)]
# The field holds the keyboard, as after ctrl+f on the rig (FIELD-FOCUSED,
# le-rig11): its activation. The fake's show_panel activates nothing
# (activate_on_show), and Scene's ctrl+f from the tab ran note_active on
# the tab, which drops F.
FIELD = [("field click", None)]
FTHE = FIELD + TYPE_THE
CACT = "calibration read options the live search was not made with"
WAITS = "the relay's re-show waits"


def fs_run(steps, query="", scene=None):
    """`steps` run in a Scene of their own (or `scene`), quietly; the
    scene. Each step settles unless it ends in "!"."""
    s = scene or Scene(query=query)
    with contextlib.redirect_stdout(io.StringIO()):
        for step in steps:
            f_step(s, step)
    return s


def fs_traced(s, steps):
    """`steps` run in `s` with the trace emptied first; its lines."""
    del F.TRACE[:]                      # capped at TRACE_MAX: no index
    fs_run(steps, scene=s)
    return list(F.TRACE)


# The route's mark, whatever rewritten's body does: every view whose
# _Tab.rewritten the relay reached (view ids are unique across scenes).
FS_REWRITTEN = []
FS_REAL_REWRITTEN = F._Tab.rewritten


def fs_rewritten(self):
    FS_REWRITTEN.append(self.view.id())
    return FS_REAL_REWRITTEN(self)


F._Tab.rewritten = fs_rewritten


def relayed(s, view=None, field=True):
    """The row's route ran: the relay reached rewritten for `view` (the
    scene's tab), with F naming the field (`field`) or nothing at the
    relay."""
    return (view or s.view).id() in FS_REWRITTEN \
        and getattr(s, "focus_at_relay", "unset") \
        == (s.widget.id() if field else None)


def fs_route_ran(steps, field=True):
    """`steps` through their relay, in a scene of their own: did the route
    run? For the rows f_route reads, which build their own scenes."""
    last = max(i for i, step in enumerate(steps) if step[0] == "relay")
    return relayed(fs_run(steps[:last + 1]), field=field)


def researches(lines):
    return [line for line in lines if line.startswith("act research")]


def starts(s):
    """The searches started, as (query, flags): the page is the reader's,
    which a walk may have moved."""
    return [c[1:3] for c in s.v.calls if c[0] == "start"]


# FS1: `the` typed, a save from the field, then case / whole word ON, OFF.
for flag in ("case", "whole_word"):
    for via in ("key", "click"):
        steps = FTHE + SAVE + [(via, flag), (via, flag)]
        ran = fs_route_ran(steps)
        wrong = f_route(steps, (len(FTHE) + 3, len(steps) - 1))
        check("FS1 'the', a save from the field, %s ON then OFF by %s: read "
              "after each" % (flag, via), ran and not wrong,
              "ran %r; %s" % (ran, "; ".join(wrong)))

# FS2: the toggle inside the gap (the line erased, the save open), then OFF
# after the relay: read after the relay and at OFF.
for flag in ("case", "whole_word"):
    for via in ("key", "click"):
        steps = FTHE + [("pre-save",), ("gap",), (via, flag),
                            ("relay",), (via, flag)]
        ran = fs_route_ran(steps)
        wrong = f_route(steps, (len(FTHE) + 3, len(steps) - 1))
        check("FS2 'the', %s ON by %s inside the save's gap, then OFF: read "
              "after the relay and at OFF" % (flag, via), ran and not wrong,
              "ran %r; %s" % (ran, "; ".join(wrong)))

# FS3: the re-show from the field: one show_panel, the field's caret kept,
# no focus_view, the keyboard still the field's.
s = fs_run(FTHE)
focus_calls = spy_focus(s.window)
before = s.widget.selected()
shown = len(s.window.finds_shown())
lines = fs_traced(s, SAVE)
check("FS3 a save from the field, panel up: exactly one show_panel after "
      "the relay, the field's selection (3, 3) before and after, no "
      "focus_view, the keyboard the field's",
      relayed(s) and len(s.window.finds_shown()) == shown + 1
      and before == s.widget.selected() == [(3, 3)] and focus_calls == []
      and same(s.window.focused, s.widget)
      and F.focused_widget(s.window) == s.widget.id(),
      repr((len(s.window.finds_shown()) - shown, before,
            s.widget.selected(), focus_calls, s.window.focused)))

# FS5 / FS5b: the relay lays on the reader's page -- after a scroll to page
# 2, or S0-D7's geometry (the host on page 1, the reader on page 0).
for name, move, page in (("FS5 the reader up on page 2", "reader up", 2),
                         ("FS5b S0-D7's geometry: the host on page 1, the "
                          "reader on page 0", "reader to 0 with the host on 1",
                          0)):
    for flag in ("case", "whole_word"):
        steps = FTHE + [(move,)] + SAVE + [("key", flag)]
        s = fs_run(steps[:-1])
        host = s.v.host_page
        wrong = f_route(steps, (len(steps) - 1,))
        check("%s, a save (the relay lays there), %s ON: read"
              % (name, flag), relayed(s) and host == page and not wrong,
              "host %r; %s" % (host, "; ".join(wrong)))

# FS6: a letter typed after the re-show is appended (keep_field), and the
# next toggle reads -- no fallback.
for flag in ("case", "whole_word"):
    steps = FTHE + SAVE + [("letter", "n"), ("key", flag)]
    s = fs_run(steps[:-1])
    field = s.widget.text
    wrong = f_route(steps, (len(steps) - 1,))
    s = fs_run(steps)
    fell = F.fallback_reason(s.view)
    check("FS6 'the', a save, 'n' typed: the field reads 'then' (appended), "
          "then %s ON: read, no fallback" % flag,
          relayed(s) and field == "then" and not wrong and fell is None,
          "%r; %s %r" % (field, "; ".join(wrong), fell))

# FS8: a clone in the same window owns the line (C6b's set-up): a save,
# then a toggle in the clone, read; one show_panel; the target the clone.
for flag in ("case", "whole_word"):
    s = Scene()
    view_c = s.view.clone()
    view_c._window = s.window
    s.window._views.append(view_c)
    view_c.settings().set("pdf_pane_view", True)
    view_c.extent = s.view.extent
    view_c.bottom_margin = 3.0
    view_c.row_tops = lambda row, s=s: s.v.layout.offsets()[row] \
        if row < N else s.v.layout.total_height()
    view_c.selection.changed = \
        lambda view_c=view_c: listener.on_selection_modified(view_c)
    with contextlib.redirect_stdout(io.StringIO()):
        listener.on_activated(view_c)
        settle()
        listener.on_activated(s.widget)
        F.act(s.window, "next")             # F3: the clone takes the line
        settle()
    owned = s.v.owns_suffix(view_c)
    shown = len(s.window.finds_shown())
    lines = fs_traced(s, SAVE)
    shows = len(s.window.finds_shown()) - shown
    with contextlib.redirect_stdout(io.StringIO()):
        f_step(s, ("key", flag))
        said = f_read(s)
    check("FS8 a clone in the same window owns the line: a save, %s ON in "
          "the clone: read; one show_panel; the target stays the clone"
          % flag, owned and relayed(s, view_c) and shows == 1 and not said
          and F._same_view(F.target_of(s.window), view_c),
          repr((owned, shows, said, F.target_of(s.window))))

# FS9: a keystroke whose coalesced search is still pending, then a save:
# the pending act runs once, with the options read; one show_panel; C-ACT
# adds nothing (the live search is the old query's); then case ON reads.
s = fs_run(FIELD + TYPE_THE[:-1])
del s.v.calls[:]
shown = len(s.window.finds_shown())
lines = fs_traced(s, [("type!", "the"), ("pre-save!",), ("gap!",),
                      ("relay!",)])
pending = F._state(s.window).typing
del F.TRACE[:]
with contextlib.redirect_stdout(io.StringIO()):
    settle()                            # the relay's tick, then the typing's
lines += list(F.TRACE)
found = starts(s)
with contextlib.redirect_stdout(io.StringIO()):
    f_step(s, ("key", "case"))
    said = f_read(s)
check("FS9 a coalesced search pending at the save: it runs once, with the "
      "options read; one show_panel; no C-ACT; then case ON reads",
      pending and relayed(s) and len(s.window.finds_shown())
      == shown + 1 and found == [("the", T.PLAIN)]
      and not any(CACT in line for line in lines) and not said,
      repr((pending, len(s.window.finds_shown()) - shown, found, said)))


# -- G-BG: the re-show only in the window in front, the field holding the
# keyboard; else owed to the field's next activation ------------------------

def fs_owes(s):
    return F._state(s.window).reshow_owed


# BG-0: Sublime's active_window() is a fresh wrapper of the same window:
# the gate compares ids, so R re-shows.
s = fs_run(FTHE)
real_active = sublime.active_window
sublime.active_window = lambda w=s.window: sublime.fresh(w)
try:
    shown = len(s.window.finds_shown())
    lines = fs_traced(s, SAVE)
finally:
    sublime.active_window = real_active
check("BG-0 active_window() a fresh wrapper of the same window: R re-shows "
      "(one show_panel)", relayed(s)
      and len(s.window.finds_shown()) == shown + 1 and not fs_owes(s),
      repr((len(s.window.finds_shown()) - shown, fs_owes(s))))

# BG-1: a switch to another window inside the gap (the field deactivated,
# the active window moved): no show_panel, no find_next, no focus_view in
# this window; owed.
BG1 = FTHE + [("pre-save",), ("gap",), ("switch away", "window"),
                  ("relay",)]
s = fs_run(FTHE)
focus_calls = spy_focus(s.window)
shown, finds = len(s.window.finds_shown()), s.window.commands.count(
    "find_next")
lines = fs_traced(s, BG1[len(FTHE):])
check("BG-1 a switch to another window inside the gap: no show_panel, no "
      "find_next, no focus_view there; the re-show owed",
      relayed(s, field=False)
      and any("not the active window" in line for line in lines)
      and len(s.window.finds_shown()) == shown
      and s.window.commands.count("find_next") == finds
      and focus_calls == [] and fs_owes(s),
      repr((len(s.window.finds_shown()) - shown, focus_calls, fs_owes(s),
            [line for line in lines if WAITS in line])))

# BG-2: BG-1, then back: the field re-activates and pays -- one show_panel,
# one calibration, the field's selection kept -- then a toggle reads.
for via in ("key", "click"):
    s = fs_run(BG1)
    owed = fs_owes(s)
    before = s.widget.selected()
    shown = len(s.window.finds_shown())
    calibrations = F._state(s.window).calibrations
    fs_run([("back",)], scene=s)
    paid = (len(s.window.finds_shown()) - shown,
            F._state(s.window).calibrations - calibrations,
            s.widget.selected(), fs_owes(s))
    with contextlib.redirect_stdout(io.StringIO()):
        f_step(s, (via, "case"))
        said = f_read(s)
    check("BG-2 BG-1, then back (the field re-activates): one show_panel, "
          "one calibration, the field's selection as before; case ON by %s "
          "reads" % via, relayed(s, field=False)
          and owed and paid == (1, 1, before, False)
          and before == [(3, 3)] and not said, repr((owed, paid, said)))

# BG-3: the active window, the TAB holding the keyboard: a save shows
# nothing and owes; a click in the field pays with the click's caret kept,
# and whole word then reads.
s = fs_run(FTHE + [("tab click",)])
focus_calls = spy_focus(s.window)
shown = len(s.window.finds_shown())
lines = fs_traced(s, SAVE)
at_relay = (len(s.window.finds_shown()) - shown, list(focus_calls),
            s.window.focused, fs_owes(s))
fs_run([("field click", 3)], scene=s)
paid = (len(s.window.finds_shown()) - shown, s.widget.selected(),
        fs_owes(s))
with contextlib.redirect_stdout(io.StringIO()):
    f_step(s, ("key", "whole_word"))
    said = f_read(s)
check("BG-3 the tab holding the keyboard, a save: no show_panel, no "
      "focus_view, the keyboard the tab's, owed; a click in the field: one "
      "show_panel, the field (3, 3); whole word ON reads",
      relayed(s, field=False)
      and any("the keyboard is not in the find field" in line for line in lines)
      and at_relay[:2] == (0, []) and same(at_relay[2], s.view)
      and at_relay[3] and paid == (1, [(3, 3)], False) and not said,
      repr((at_relay, paid, said)))

# BG-4: a debt, then ctrl+f (an opening pays it), then the field's
# activation: one show_panel at the ctrl+f, none at the activation.
s = fs_run(FTHE + [("tab click",)] + SAVE)
owed = fs_owes(s)
shown = len(s.window.finds_shown())
with contextlib.redirect_stdout(io.StringIO()):
    P.PdfPaneFindCommand(s.view).run(None)  # ctrl+f in the tab
    settle()
at_open = len(s.window.finds_shown()) - shown
fs_run([("field click", None)], scene=s)
check("BG-4 a debt, ctrl+f, then the field's activation: one show_panel at "
      "the ctrl+f, none at the activation", relayed(s, field=False)
      and owed and at_open == 1
      and len(s.window.finds_shown()) - shown == 1 and not fs_owes(s),
      repr((owed, at_open, len(s.window.finds_shown()) - shown)))

# BG-5 (pin of the rejected design, the debt as hooked = False): BG-3's
# debt, then Go to page's input panel over find: the park collapses, as the
# 2026-11-22 rule does (_input_panel_over_find reads `hooked`).
s = fs_run(FTHE + [("tab click",)] + SAVE)
s.window.activate_input = "inside"
owed = fs_owes(s)
park = s.park()
parked = bool(park) and park == s.selection() and park[0][0] != park[0][1]
with contextlib.redirect_stdout(io.StringIO()):
    P.PdfPaneGotoPageCommand(s.view).run(None)
check("BG-5 a debt, then Go to page over the find panel: the park collapses",
      relayed(s, field=False) and owed and parked and collapsed(s, park),
      "%r -> %r" % (park, s.selection()))

# BG-6: a live search, a gap toggle, a switch to another window inside the
# gap, the relay, then the return: the payment's calibration reads the
# toggle, and nothing is searched there (X-SAVE-GAP's declared residue).
s = fs_run(FTHE + [("enter",)])
searched = s.v.search.flags if s.v.search else None
lines = fs_traced(s, [("pre-save",), ("gap",), ("key", "case"),
                      ("switch away", "window"), ("relay",)])
owed = fs_owes(s)
del s.v.calls[:]
shown = len(s.window.finds_shown())
lines = fs_traced(s, [("back",)])
check("BG-6 a gap toggle, a switch away inside the gap, the return: the "
      "payment reads the toggle; no research there, the live search's flags "
      "unchanged", relayed(s, field=False) and owed and searched == T.PLAIN
      and len(s.window.finds_shown()) == shown + 1
      and F.options(s.window) == s.fake.options == CASE
      and not researches(lines) and starts(s) == []
      and s.v.search.flags == T.PLAIN,
      repr((owed, len(s.window.finds_shown()) - shown,
            F.options(s.window), researches(lines), s.v.calls,
            s.v.search and s.v.search.flags)))

# BG-7: the field held the keyboard, then another PROGRAM in front inside
# the gap (the field deactivated, active_window() unchanged): owed.
s = fs_run(FTHE)
shown = len(s.window.finds_shown())
lines = fs_traced(s, [("pre-save",), ("gap",), ("switch away", "program"),
                      ("relay",)])
check("BG-7 another program in front inside the gap (the field "
      "deactivated, the window still the active one): no show_panel, owed",
      relayed(s, field=False) and same(sublime.active_window(), s.window)
      and any("the keyboard is not in the find field" in line
              for line in lines)
      and len(s.window.finds_shown()) == shown and fs_owes(s),
      repr((len(s.window.finds_shown()) - shown, fs_owes(s))))

# BG-8: a debt; the field's activation and the tab's in the same tick: the
# payment's tick finds the keyboard in the tab and shows nothing, the debt
# kept; a click in the field then pays.
s = fs_run(FTHE + [("tab click",)] + SAVE)
shown = len(s.window.finds_shown())
with contextlib.redirect_stdout(io.StringIO()):
    f_step(s, ("field click!", None))
    f_step(s, ("tab click",))           # settles: the payment's tick
at_tick = (len(s.window.finds_shown()) - shown, s.window.focused,
           fs_owes(s))
fs_run([("field click", 3)], scene=s)
check("BG-8 a debt; the field's and the tab's activation in one tick: no "
      "show_panel, the keyboard the tab's, still owed; a click in the field "
      "pays (one show_panel)", relayed(s, field=False)
      and at_tick[0] == 0 and same(at_tick[1], s.view)
      and at_tick[2] and len(s.window.finds_shown()) == shown + 1
      and not fs_owes(s), repr((at_tick, len(s.window.finds_shown())
                                - shown, fs_owes(s))))


# -- C-ACT: R's own calibration redoes a live search left stale -------------

# CA-1: a live search, a toggle in the gap, the relay: one research after
# R's calibration; the live search's flags == PdfPane's == the buttons'.
for flag, want in (("case", CASE), ("whole_word", T.Flags(whole_word=True))):
    s = fs_run(FTHE + [("enter",)])
    lines = fs_traced(s, [("pre-save",), ("gap",), ("key", flag),
                          ("relay",)])
    check("CA-1 a live search, %s ON inside the gap, the relay: one "
          "research after R's calibration; the live search has it" % flag,
          relayed(s) and len(researches(lines)) == 1
          and any(CACT in line for line in lines)
          and s.v.search.flags == F.options(s.window) == s.fake.options
          == want, repr((researches(lines), s.v.search.flags,
                         F.options(s.window))))

# CA-1b: S0-GAPLEN's burst -- the toggle, then Enter inside the gap: Enter
# steps with the old options; after the relay the live search has the
# toggle.
s = fs_run(FTHE + [("enter",)])
del s.v.calls[:]
fs_run([("pre-save",), ("gap",), ("key", "case"), ("enter",)], scene=s)
in_gap = (list(s.v.calls), s.v.search.flags)
lines = fs_traced(s, [("relay",)])
check("CA-1b case ON then Enter inside the gap: Enter steps with the old "
      "options; after the relay the live search has case",
      relayed(s) and in_gap == ([("step", 1)], T.PLAIN)
      and len(researches(lines)) == 1
      and s.v.search.flags == F.options(s.window) == CASE,
      repr((in_gap, researches(lines), s.v.search.flags)))

# CA-2 (pin): a save with nothing changed and a live search: no research.
s = fs_run(FTHE + [("enter",)])
del s.v.calls[:]
lines = fs_traced(s, SAVE)
check("CA-2 a save with a live search and no option changed: R's "
      "calibration searches nothing", relayed(s)
      and not researches(lines) and starts(s) == [],
      repr((researches(lines), s.v.calls)))

# CA-3 (pin: C-ACT only at R's calibration): a live search of `lorem`
# without case, an option changed elsewhere, then an opening that re-shows:
# its calibration reads case and nothing is searched, the view unmoved.


def ca3_view_toggle(s):
    """case flipped with the keyboard in the PDF tab: Sublime flips the
    option and searches nothing (X-TOGGLE-FROM-VIEW)."""
    fs_run([("tab click",)], scene=s)
    s.fake.options = s.fake.options._replace(case=not s.fake.options.case)


for scene in ("a", "b", "c"):
    s = Scene().walking()
    with contextlib.redirect_stdout(io.StringIO()):
        if scene == "a":                # case over a code tab
            code = code_tab(s.window)
            listener.on_activated(code)
            settle()
            s.fake.toggle("case")
        elif scene == "b":              # case from the tab
            ca3_view_toggle(s)
        else:                           # a second PDF tab reads case
            other, o = tab(s.window)
            reader_at(other, o, 3)
            listener.on_activated(other)
            settle()
            F.act(s.window, "next")
            settle()
            s.fake.toggle("case")
            settle()
        at = s.view.viewport_position()
        del s.v.calls[:]
        if scene == "b":                # ctrl+f in the tab
            P.PdfPaneFindCommand(s.view).run(None)
        else:                           # a click on the PDF tab
            listener.on_activated(s.view)
        settle()
    check("CA-3 (%s) a live search without case, case read at an opening "
          "(%s): no search, the view where it was" % (scene, {
              "a": "over a code tab, then a click on the PDF tab",
              "b": "toggled from the tab, then ctrl+f",
              "c": "read in a second PDF tab, then a click on the first"}[
                  scene]),
          F.options(s.window) == CASE and s.v.search.flags == T.PLAIN
          and starts(s) == [] and s.view.viewport_position() == at,
          repr((F.options(s.window), s.v.search.flags, s.v.calls,
                s.view.viewport_position(), at)))

# CA-4 (pin): a gap toggle and NO live search: R starts none.
s = fs_run(FIELD, query="the")
lines = fs_traced(s, [("pre-save",), ("gap",), ("key", "case"), ("relay",)])
check("CA-4 a gap toggle with no live search: R starts no search",
      relayed(s) and F.options(s.window) == CASE
      and s.v.search is None and starts(s) == [],
      repr((F.options(s.window), s.v.search, s.v.calls)))

# CA-5 (pin): FS9's pending coalesced search plus a gap toggle: one
# start_search, the coalesced one, with the options read -- no C-ACT.
s = fs_run(FIELD + TYPE_THE[:-1])
del s.v.calls[:]
lines = fs_traced(s, [("type!", "the"), ("pre-save!",), ("gap!",),
                      ("key!", "case"), ("relay!",)])
del F.TRACE[:]
with contextlib.redirect_stdout(io.StringIO()):
    settle()
lines += list(F.TRACE)
check("CA-5 a coalesced search pending and a gap toggle: one start_search, "
      "the coalesced one, with case; no C-ACT",
      relayed(s) and starts(s) == [("the", CASE)]
      and not any(CACT in line for line in lines),
      repr((s.v.calls, [line for line in lines if CACT in line])))

# CA-6: one item queued before R's calibration lands -- a toggle, Enter or
# Find All in the tick between R's show_panel and _hear: exactly one
# start_search after the relay; Enter keeps its step, Find All its list.


def ca6_inject(s, press):
    """`press` run right after R's show_panel, inside the relay's tick."""
    real = s.window.run_command

    def run_command(name, args=None):
        out = real(name, args)
        if name == "show_panel" and (args or {}).get("panel") == "find":
            s.window.run_command = real
            press()
        return out
    s.window.run_command = run_command
    return real


for name, press, want in (
        ("a toggle (X-SAVE-TICK)",
         lambda s: (s.window.run_command("toggle_whole_word"),
                    s.fake.toggle("whole_word")),
         lambda c: [k[0] for k in c] == ["start"]),
        ("Enter", lambda s: P.PdfPaneFindStepCommand(s.widget).run(
            None, forward=True),
         lambda c: [k[0] for k in c] == ["start", "step"]),
        ("Find All", lambda s: F.act(s.window, "all"),
         lambda c: [k[0] for k in c] == ["start", "list"])):
    s = fs_run(FTHE + [("enter",)])
    fs_run([("pre-save",), ("gap",), ("key", "case")], scene=s)
    del s.v.calls[:]
    real = ca6_inject(s, lambda s=s, press=press: press(s))
    with contextlib.redirect_stdout(io.StringIO()):
        f_step(s, ("relay",))
    s.window.run_command = real
    check("CA-6 %s queued before R's calibration lands: exactly one "
          "start_search after the relay" % name, relayed(s)
          and want(s.v.calls)
          and s.v.search.flags == F.options(s.window) == s.fake.options,
          repr((s.v.calls, F.options(s.window))))

# CA-7: Wrap OFF before the save (the button), a gap toggle, the relay: R's
# show_panel turns Wrap ON, whose re-search inside it is queued; C-ACT adds
# none -- one research (X-WRAP-FLIP).
s = fs_run(FTHE + [("enter",)])
s.fake.click_wrap()
wrap_off = not s.window.wrap
fs_run([("pre-save",), ("gap",), ("key", "case")], scene=s)
del s.v.calls[:]
lines = fs_traced(s, [("relay",)])
check("CA-7 Wrap OFF, a gap toggle, the relay: Wrap ON after, exactly one "
      "research", relayed(s) and wrap_off and s.window.wrap
      and len(starts(s)) == 1
      and len(researches(lines)) == 1
      and s.v.search.flags == F.options(s.window) == CASE,
      repr((wrap_off, s.window.wrap, s.v.calls, researches(lines))))

# CA-8 (pin of X-CACT-STALE): an unread toggle from the tab, a click into
# the field, a save from the field: R's calibration reads case and C-ACT
# searches once.
s = Scene().walking()
ca3_view_toggle(s)
fs_run([("field click", None)], scene=s)
del s.v.calls[:]
lines = fs_traced(s, SAVE)
check("CA-8 an unread toggle from the tab, a click in the field, a save: "
      "R's calibration reads case, C-ACT searches once",
      relayed(s) and len(researches(lines)) == 1
      and starts(s) == [("lorem", CASE)],
      repr((researches(lines), s.v.calls)))

# CA-9 (the mark's reset): R's calibration lands nowhere (labelled: the
# fake's In Selection lands in the current set and is acted on, where the
# rig's lands nowhere, so the landing is suppressed here instead), then a
# stale live search (CA-3 (b)'s toggle from the tab), then ctrl+f: nothing
# searched from the relay on.
s = fs_run(FIELD, scene=Scene().walking())
real_find = s.fake.find


def swallow_one(name, s=s):
    s.fake.find = real_find             # the calibration's find_next only
    if name != "find_next":
        real_find(name)


s.fake.find = swallow_one
del s.v.calls[:]
lines = fs_traced(s, SAVE)
# The swallow ran, and the mark is still up: no landing consumed it.
swallowed = s.fake.find is real_find \
    and F._state(s.window).research_if_stale
ca3_view_toggle(s)
with contextlib.redirect_stdout(io.StringIO()):
    P.PdfPaneFindCommand(s.view).run(None)
    settle()
check("CA-9 R's calibration lands nowhere, then a stale live search, then "
      "ctrl+f: no start_search", relayed(s) and swallowed
      and F.options(s.window) == CASE and starts(s) == [],
      repr((swallowed, F.options(s.window), s.v.calls)))


# -- R2: an anomalous landing read again (F-OPT, the save, rev 4) -----------
#
# docs/PLAN.md, F-OPT, the save, rev 4; design ~/.claude-scratch/pdfpane/
# fopt-anomaly/design.md rev 2. le-rig17: R's re-show ran as designed, and a
# toggle seconds later still landed in the current set, unread; le-rig18:
# only a re-show at ~+2.1 s after the save re-took the start. Here
# FakeFind's lost_survives_shows keeps the save's lost start through R's
# show_panel (1), or through R's and R2's first (2): INFERRED, labelled
# there. R2: a landing in the current set that no rule predicts (`anomaly`)
# is read again a tick later -- _reshow(keep_field, research_if_stale) when
# the find field holds the keyboard in the window in front -- and THEN its
# verb is acted. Every row first checks its route ran: the landing it is
# about was traced anomaly=True (or, for a pin, False). Rows marked PLANTED
# put an anomaly where no fake route makes one, and say why.

R2_SHOWN = "anomaly: shown again to read the options"
R2_MARKED = "anomaly: not shown again: a marked calibration is pending"
R2_WAITS = "anomaly: the re-show waits: "
R2_CLOSED = "anomaly: not shown again: the find panel is not up"
R2_RETARGETED = ("anomaly: not shown again: the tab is no longer the find "
                 "panel's target")
R2_RAISED = "anomaly: the re-show raised"
WHOLE_WORD = T.Flags(whole_word=True)


def r2_saved(k, steps=FTHE):
    """`steps` (by default the field holding the keyboard, `the` typed),
    then a save whose lost start survives the next `k` show_panels: the
    scene, R's re-show done."""
    s = fs_run(steps)
    s.fake.lost_survives_shows = k
    fs_run(SAVE, scene=s)
    return s


def r2_spy():
    """From now on, in order: ("landing", anomaly) as a landing is traced,
    ("reshow", keyword args) and ("act", verb, inside a landing) -- through
    findui's module names, which its own calls look up too. (events,
    restore)."""
    events, depth = [], [0]
    real = (F.landed, F._reshow, F.act, F.trace)

    def landed(view):
        depth[0] += 1
        try:
            return real[0](view)
        finally:
            depth[0] -= 1

    def reshow(*args, **kwargs):
        events.append(("reshow", kwargs))
        return real[1](*args, **kwargs)

    def act(window, verb, query=None):
        events.append(("act", verb, depth[0] > 0))
        return real[2](window, verb, query)

    def trace(line):
        if line.startswith("landing "):
            events.append(("landing", "anomaly=True" in line))
        return real[3](line)

    def restore():
        F.landed, F._reshow, F.act, F.trace = real
    F.landed, F._reshow, F.act, F.trace = landed, reshow, act, trace
    return events, restore


def r2_run(s, steps):
    """`steps` traced and spied: (trace lines, events). A loop of timers
    (advance()'s RuntimeError) is caught, its queue emptied, and reported
    as the event ("loop",), so a revert shows red rather than ending the
    probe."""
    events, restore = r2_spy()
    try:
        lines = fs_traced(s, steps)
    except RuntimeError as e:
        lines = list(F.TRACE) + ["LOOP %s" % e]
        events.append(("loop",))
        del sublime._pending[:]
        del sublime._delayed[:]
    finally:
        restore()
    return lines, events


def r2_count(lines, text):
    return sum(1 for line in lines if text in line)


RESHOW_R2 = ("reshow", {"keep_field": True, "research_if_stale": True})

# R2-1: a toggle seconds after a save lands in the current set (le-rig17
# R-SAVE): one tick later one _reshow(keep_field, research_if_stale), THEN
# the verb acted, outside the landing; its one search has the options the
# calibration read; no C-ACT; the field (3, 3), no focus_view. And the next
# toggle: with k=1 R2's show_panel re-took the start, so it reads by
# itself; with k=2 it lands in the current set again and R2 reads it again
# (design detail 4).
for flag, want in (("case", CASE), ("whole_word", WHOLE_WORD)):
    for via in ("key", "click"):
        for k in (1, 2):
            s = r2_saved(k)
            focus_calls = spy_focus(s.window)
            shown = len(s.window.finds_shown())
            del s.v.calls[:]
            lines, events = r2_run(s, [(via, flag)])
            first = events[:1] == [("landing", True)]
            reshows = [e for e in events if e[0] == "reshow"]
            acts = [e for e in events if e[0] == "act"]
            in_order = first and reshows == [RESHOW_R2] \
                and acts == [("act", "research", False)] \
                and events.index(RESHOW_R2) < events.index(acts[0])
            one = (len(s.window.finds_shown()) - shown,
                   r2_count(lines, R2_SHOWN), r2_count(lines, CACT),
                   starts(s), F.options(s.window), s.fake.options)
            kept = (s.widget.selected(), list(focus_calls),
                    F.focused_widget(s.window) == s.widget.id(),
                    fs_owes(s), F._state(s.window).research_if_stale)
            del s.v.calls[:]
            lines2, events2 = r2_run(s, [(via, flag)])
            again = (r2_count(lines2, R2_SHOWN), starts(s),
                     F.options(s.window) == s.fake.options == T.PLAIN)
            with contextlib.redirect_stdout(io.StringIO()):
                said = f_read(s)
            check("R2-1 a save, the start lost through %d show_panel(s), %s "
                  "ON by %s: anomaly, one re-show, then the verb: one "
                  "search with %s, no C-ACT; OFF: %s" % (
                      k, flag, via, flag,
                      "read again by R2" if k == 2 else "read by itself"),
                  relayed(s) and in_order
                  and one == (1, 1, 0, [("the", want)], want, want)
                  and kept == ([(3, 3)], [], True, False, False)
                  and again == (1 if k == 2 else 0, [("the", T.PLAIN)], True)
                  and events2[:1] == [("landing", k == 2)] and not said,
                  repr((events, one, kept, again, events2[:1], said)))

# R2-2 (pins): no re-show for a landing that is not an anomaly -- a toggle
# with no save, and one after a save whose start R's show_panel re-took
# (k=0, every row before R2's): read, no R2 line, no show_panel.
for name, steps in (("no save", FTHE), ("a save, the start re-taken by R",
                                         FTHE + SAVE)):
    s = fs_run(steps)
    shown = len(s.window.finds_shown())
    del s.v.calls[:]
    lines, events = r2_run(s, [("key", "case")])
    check("R2-2 %s, case ON: no anomaly, no R2 line, no show_panel, one "
          "search with case" % name,
          events[:1] == [("landing", False)]
          and not any(line.startswith("anomaly:") for line in lines)
          and len(s.window.finds_shown()) == shown
          and starts(s) == [("the", CASE)] and F.options(s.window) == CASE,
          repr((events, len(s.window.finds_shown()) - shown, starts(s))))


def r2_plant(window, when):
    """PLANTED: the next landing in `window` for which `when(state, typed)`
    holds is
    decoded an anomaly (the options kept). decide() flags no typed
    landing, no recognised calibration's and, in the fake, no landing
    inside our own show_panel (_opening collapses the selection first);
    these pin landed()'s order should one ever come. The restore."""
    real = D.decide
    done = []

    def decide(find, layout, start, selection, stored, **kwargs):
        decoded = real(find, layout, start, selection, stored, **kwargs)
        if not done and not decoded.stray \
                and when(F._state(window), kwargs.get("typed")):
            done.append(decoded)
            return decoded._replace(anomaly=True, flags=stored,
                                    typed_park=False)
        return decoded
    D.decide = decide
    return lambda: setattr(D, "decide", real), done


# R2-2b (PLANTED): a typed landing and a recognised calibration's landing
# flagged an anomaly: landed() returns before R2 for both -- no R2 line,
# no show_panel.
for name, steps, when in (
        ("a keystroke's landing", [("letter", "n")],
         lambda state, typed: typed),
        ("a calibration's landing (Escape, ctrl+f)", [("reopen",)],
         lambda state, typed: state.calibration is not None)):
    s = fs_run(FTHE)
    shown = len(s.window.finds_shown())
    undo, done = r2_plant(s.window, when)
    try:
        lines, events = r2_run(s, steps)
    finally:
        undo()
    check("R2-2b PLANTED %s decoded an anomaly: not re-shown (no R2 line)"
          % name, bool(done) and ("landing", True) in events
          and not any(line.startswith("anomaly:") for line in lines)
          and len(s.window.finds_shown()) - shown
          == (1 if "calibration" in name else 0),
          repr((done[:1], events, len(s.window.finds_shown()) - shown)))

# R2-2c (PLANTED): a landing inside our own show_panel (ours_show) -- R's
# Wrap flip after Wrap OFF -- decoded an anomaly: acted on at once, no R2
# line, and the mark left up for R's calibration (checked right after the
# show_panel). Checked before the mark: with the mark first, the flip's
# landing took R's mark, and under In Selection (whose calibration lands
# in the current set) R2 then showed the panel a second time.
s = fs_run(FTHE + [("enter",)])
s.fake.click_wrap()
fs_run([("pre-save",), ("gap",), ("key", "case")], scene=s)
mark_after_show = []
real_run = s.window.run_command


def r2_after_show(name, args=None, s=s):
    out = real_run(name, args)
    if name == "show_panel" and (args or {}).get("panel") == "find":
        mark_after_show.append(F._state(s.window).research_if_stale)
    return out


s.window.run_command = r2_after_show
undo, done = r2_plant(s.window, lambda state, typed: state.ours_show)
try:
    lines, events = r2_run(s, [("relay",)])
finally:
    undo()
    s.window.run_command = real_run
check("R2-2c PLANTED a landing inside R's show_panel (the Wrap flip) "
      "decoded an anomaly: acted at once, no R2 line, R's mark still up "
      "after the show_panel, one show_panel",
      relayed(s) and bool(done) and s.window.wrap
      and ("act", "research", True) in events
      and not any(line.startswith("anomaly:") for line in lines)
      and mark_after_show == [True]
      and s.v.search.flags == F.options(s.window) == CASE,
      repr((done[:1], events, mark_after_show, s.v.search.flags)))

# R2-2d: the mark up (PLANTED: as if a calibration of R's were still
# pending) at an anomalous toggle: nothing shown again, the mark cleared,
# the verb acted at once, inside the landing; the toggle stays unread (the
# declared line: a marked calibration that never landed swallows one
# re-show).
s = r2_saved(1)
F._state(s.window).research_if_stale = True
shown = len(s.window.finds_shown())
del s.v.calls[:]
lines, events = r2_run(s, [("key", "case")])
check("R2-2d PLANTED the mark up at an anomalous toggle: not shown again, "
      "the mark cleared, the verb acted at once, the toggle unread",
      events[:1] == [("landing", True)] and r2_count(lines, R2_MARKED) == 1
      and not any(e[0] == "reshow" for e in events)
      and [e for e in events if e[0] == "act"] == [("act", "research", True)]
      and len(s.window.finds_shown()) == shown
      and not F._state(s.window).research_if_stale
      and F.options(s.window) == T.PLAIN,
      repr((events, len(s.window.finds_shown()) - shown,
            F._state(s.window).research_if_stale)))

# R2-2e: the panel closed, or another tab the target, within the tick:
# nothing shown, nothing owed, the verb acted (as today).
for name, after, said_line in (
        ("Escape", lambda s: s.window.run_command(
            "hide_panel", {"cancel": True}), R2_CLOSED),
        ("a click on another PDF tab", lambda s: listener.on_activated(
            s.other_pdf), R2_RETARGETED)):
    s = r2_saved(1)
    s.other_pdf, _ = tab(s.window)
    reader_at(s.other_pdf, _, 3)
    shown = len(s.window.finds_shown())
    events, restore = r2_spy()
    try:
        del F.TRACE[:]
        with contextlib.redirect_stdout(io.StringIO()):
            f_step(s, ("key!", "case"))
            after(s)
            settle()
        lines = list(F.TRACE)
    finally:
        restore()
    check("R2-2e an anomalous toggle, then %s in its tick: no R2 re-show, "
          "nothing owed, the verb acted" % name,
          events[:1] == [("landing", True)]
          and r2_count(lines, said_line) == 1
          and r2_count(lines, R2_SHOWN) == 0 and not fs_owes(s)
          and ("act", "research", False) in events,
          repr((events, [line for line in lines
                         if line.startswith("anomaly:")], fs_owes(s))))

# R2-3: the keyboard not in the field at R2's tick -- the tab clicked, or
# another window in front, in the toggle's tick: no show_panel, no
# focus_view, owed (traced why), the verb acted.
for name, away, why in (
        ("the tab clicked", ("tab click",),
         "the keyboard is not in the find field"),
        ("another window in front", ("switch away", "window"),
         "not the active window")):
    s = r2_saved(1)
    focus_calls = spy_focus(s.window)
    shown = len(s.window.finds_shown())
    lines, events = r2_run(s, [("key!", "case"), away])
    check("R2-3 an anomalous toggle, then %s in its tick: no show_panel, "
          "no focus_view, owed, the verb acted" % name,
          events[:1] == [("landing", True)]
          and r2_count(lines, R2_WAITS + why) == 1
          and len(s.window.finds_shown()) == shown and focus_calls == []
          and fs_owes(s)
          and [e for e in events if e[0] == "act"]
          == [("act", "research", False)],
          repr((events, [line for line in lines
                         if line.startswith("anomaly:")],
                len(s.window.finds_shown()) - shown, focus_calls)))

# R2-3b: the re-show raises: the verb is acted all the same, and traced.
s = r2_saved(1)
real_reshow = F._reshow


def r2_raises(*args, **kwargs):
    raise ValueError("planted")


F._reshow = r2_raises
del s.v.calls[:]
try:
    with contextlib.redirect_stderr(io.StringIO()):
        lines, events = r2_run(s, [("key", "case")])
    crashed = None
except Exception as e:                  # the raise left R2's tick
    lines, events, crashed = list(F.TRACE), [], repr(e)
    del sublime._pending[:]
finally:
    F._reshow = real_reshow
check("R2-3b the re-show raises: the reader's verb is acted all the same "
      "(one search), the raise traced",
      crashed is None and r2_count(lines, R2_RAISED) == 1
      and [e for e in events if e[0] == "act"]
      == [("act", "research", False)] and len(starts(s)) == 1,
      repr((crashed, events, starts(s))))

# R2-4: the loop's bound. In Selection on (the fake's lands in the current
# set; on 4213/4215 it lands nowhere, fa-isel2) and the field holding the
# keyboard: a toggle or Find lands in the current set; R2 shows the panel
# again; its calibration lands in the current set too, unrecognised, with
# the mark up: not shown again, the mark cleared, no loop. Declared: that
# press searches twice.
for name, press in (("a toggle", ("key", "case")), ("Find", ("find",))):
    s = fs_run(FTHE)
    s.fake.in_selection = True
    shown = len(s.window.finds_shown())
    del s.v.calls[:]
    lines, events = r2_run(s, [press])
    s.fake.in_selection = False
    check("R2-4 In Selection, %s with the field holding the keyboard: one "
          "R2 re-show, its calibration an anomaly with the mark up: not "
          "shown again, the mark cleared, no loop; two searches" % name,
          ("loop",) not in events and events[:1] == [("landing", True)]
          and r2_count(lines, R2_SHOWN) == 1
          and r2_count(lines, R2_MARKED) == 1
          and len(s.window.finds_shown()) == shown + 1
          and not F._state(s.window).research_if_stale and not fs_owes(s)
          and len(researches(lines)) == 2 and len(starts(s)) == 2,
          repr((events, len(s.window.finds_shown()) - shown,
                researches(lines), starts(s))))

# R2-5: a drain armed before R2's tick -- Enter in the toggle's own tick:
# the queued verbs run before R2's calibration, with the old options (the
# declared case); the calibration reads case and C-ACT searches once more.
# The last search has the buttons' options. The one row that needs the
# mark on R2's calibration for C-ACT.
s = r2_saved(1, FTHE + [("enter",)])
del s.v.calls[:]
lines, events = r2_run(s, [("key!", "case"), ("enter",)])
found = starts(s)
check("R2-5 a drain armed in the anomaly's tick (Enter): its verbs run "
      "with the old options, R2's calibration reads case, C-ACT searches "
      "once more; the last search has the buttons' options",
      events[:1] == [("landing", True)] and r2_count(lines, R2_SHOWN) == 1
      and r2_count(lines, CACT) == 1 and len(found) >= 2
      and found[0] == ("the", T.PLAIN) and found[-1] == ("the", CASE)
      and s.v.search.flags == F.options(s.window) == s.fake.options == CASE,
      repr((events, found, s.v.search.flags)))

# R2-6: X-WRAP-FLIP gains R2 (declared): Wrap switched OFF after a save,
# then a toggle: R2's show_panel turns Wrap ON, and the flip's landing
# inside it queues a research beside R2's verb -- one drain, two searches,
# both with the new options; no C-ACT.
s = r2_saved(1)
s.fake.click_wrap()
wrap_off = not s.window.wrap
del s.v.calls[:]
lines, events = r2_run(s, [("key", "case")])
check("R2-6 Wrap OFF after a save, then case ON: R2's show_panel turns "
      "Wrap ON; two searches, both with case; no C-ACT",
      wrap_off and s.window.wrap and events[:1] == [("landing", True)]
      and r2_count(lines, R2_SHOWN) == 1 and r2_count(lines, CACT) == 0
      and starts(s) == [("the", CASE), ("the", CASE)]
      and F.options(s.window) == s.fake.options == CASE,
      repr((wrap_off, s.window.wrap, events, starts(s))))


# F6: the fake's fidelity. With the old in-place replace planted, the fake
# (Under R2, F-OPT save rev 4: the anomalies here stay unread because the
# fake's find field does not hold the keyboard in this scene, so R2 only
# owes its re-show (reshow_owed); with R2's keyboard gate reverted this
# row goes red. That is the intended owed branch, not R2 missing.)
# lands where le-rig6 measured on 39f0839, relative to the suffix's start,
# and the wiring reads what the rig read there: case ON an anomaly kept,
# whole word and regex ON strays, Backspace case + whole word. Red when the
# fake's toggle starts from rule 1's origin, or its points move by the trim
# diff instead of rule S's map.
def in_place(self, page, text, owner):
    """Viewer._set_suffix's same-line branch as it was before F-OPT: one
    in-place splice. Every other case goes to the real method."""
    if not text or "\n" in text or self._host is None \
            or self._host[0] != page:
        return F_REAL_SET_SUFFIX(self, page, text, owner)
    self.ensure_buffer()
    if self._host is None or self._host[0] != page:
        return F_REAL_SET_SUFFIX(self, page, text, owner)
    old = self.suffix_region()
    if not self._splice(page, old.begin(), old.end(), text):
        self._rewrite_buffer("a splice of the host line did not take")
        return None
    self._host = (page, text)
    self._shared.owner = owner if owner is not None else self.view.id()
    region = sublime.Region(old.begin(), old.begin() + len(text))
    for view in self._buffer_views():
        view.fold(region)
    return region


def f_landed(s):
    """The relative span of every landing of the fake, as it lands."""
    spans = []
    real_land = s.fake.land

    def land(regions):
        start = s.v.suffix_region().begin()
        spans.append((regions[0][0] - start, regions[0][1] - start))
        return real_land(regions)
    s.fake.land = land
    return spans


F_REAL_SET_SUFFIX = V.Viewer._set_suffix
V.Viewer._set_suffix = in_place
fidelity = []
for name, steps, want, reading in (
        ("C-the typed", TYPE_THE, [(3, 4), (66, 68), (79, 82)], None),
        ("case ON", TYPE_THE + [("key", "case")], [(85, 88)], "anomaly"),
        ("whole word ON", TYPE_THE + [("key", "whole_word")], [(79, 82)],
         "stray"),
        ("t.e regex ON", TYPE_TE + [("key", "regex")], [(150, 153)], "stray"),
        ("Backspace", TYPE_THE + [("type", "th")], [(34, 36)], ".CW"),
        ("Q1 OFF", TYPE_THE + [("key", "case"), ("reopen",), ("type", "then"),
                               ("key", "case")], [(86, 90)], None)):
    s = Scene(query="")
    with contextlib.redirect_stdout(io.StringIO()):
        for step in steps[:-len(want)]:
            f_step(s, step)
        spans = f_landed(s)
        del F.TRACE[:]                  # capped at TRACE_MAX: no index
        for step in steps[-len(want):]:
            f_step(s, step)
    line = ([t for t in F.TRACE if t.startswith("landing")] or [""])[-1]
    if reading == "anomaly":
        read = "anomaly=True" in line and F.options(s.window) == T.PLAIN
    elif reading == "stray":
        read = ": stray --" in line and F.options(s.window) == T.PLAIN
    elif reading == ".CW":
        read = F.options(s.window) == T.Flags(case=True, whole_word=True)
    else:
        read = True
    if spans != want or not read:
        fidelity.append("%s: %r, want %r; %s %s" % (
            name, spans, want, f_bits(F.options(s.window)), line[:90]))
V.Viewer._set_suffix = F_REAL_SET_SUFFIX
check("F6 the fake on the in-place replace lands at le-rig6's spans, and "
      "the wiring reads what the rig read", not fidelity,
      "; ".join(fidelity))


# FS0: the fake's fidelity to le-rig8's save rows. With the relay as it was
# (Under R2, F-OPT save rev 4: the toggle stays unread here because the
# fake's find field does not hold the keyboard in this scene, so R2 only
# owes its re-show (reshow_owed); with R2's keyboard gate reverted this
# row goes red. That is the intended owed branch, not R2 missing.)
# before fopt-save planted (a lay, no re-show), a toggle after a save lands
# where the rig measured, relative to the suffix's start, and is not read:
# whole word on S0-SAVE(b)'s route (same page) at (74, 77), case on S0-D7's
# route (the host on page 1, the relay laying on page 0) at (85, 88) --
# the rig's (75, 78) and (86, 89) from the line's start. Red when the
# fake's lose_start does nothing.
def fs0_rewritten(self):
    """_Tab.rewritten as it was on 0b58c72: laid again, nothing shown."""
    window = self.view.window()
    if not self.active() or window is None \
            or window.active_panel() != "find":
        return
    view, viewer = F._target(window)
    text = F.field_text(window)
    if viewer is not None and F._same_view(view, self.view) and text:
        F._ensure_suffix(window, view, viewer, text)


FS0_SPY = F._Tab.rewritten               # fs_rewritten
F._Tab.rewritten = fs0_rewritten
fs_fidelity = []
for flag, route, want in (
        ("whole_word", [], [(74, 77)]),
        ("case", [("reader to 0 with the host on 1",)], [(85, 88)])):
    s = fs_run(TYPE_THE + route + SAVE)
    spans = f_landed(s)
    fs_run([("key", flag)], scene=s)
    if spans != want or F.options(s.window) != T.PLAIN:
        fs_fidelity.append("%s: %r, want %r; %s" % (
            flag, spans, want, f_bits(F.options(s.window))))
F._Tab.rewritten = FS0_SPY
check("FS0 the fake after a save, the relay as it was: le-rig8's "
      "current-set spans, unread", not fs_fidelity, "; ".join(fs_fidelity))


# ======================================================================
# Wrap ON in PdfPane tabs (his decision 2026-12-16, "Turn wrap on")
# ======================================================================
#
# docs/PLAN.md, "Wrap ON in PdfPane tabs"; design ~/.claude-scratch/
# pdfpane/fopt-wrap/design.md, section 7. Part A: every find-panel opening
# PdfPane performs passes `wrap: True` (findui.open_native). Part B: the
# window hook answers a show_panel for find it did not issue with the same
# arguments plus `wrap: True` (PdfPaneListener._wrap_instead). The W rows
# read what PdfPane ASKED (Window.asked, before any hook), so part B's
# rewrite of PdfPane's own show_panel cannot hide part A's argument; the WF
# rows read what the fake's Wrap then does; the B rows read part B. Every
# row first checks its route ran: a show_panel for find performed (shown),
# or the route's own mark where it names one.

WRAP_ASKED = {"panel": "find", "reverse": False, "wrap": True}


def w_mark(window):
    """Where a row's show_panels start: (asked, shown) so far."""
    return len(window.finds_asked()), len(window.finds_shown())


def w_since(window, mark):
    """The show_panels for find asked and performed since `mark`."""
    return window.finds_asked()[mark[0]:], window.finds_shown()[mark[1]:]


def w_row(label, window, mark, exactly_one=False):
    """A W row: its route ran (a find shown), and every find PdfPane asked
    for carries `wrap: True` (and `reverse: False` and nothing else);
    `exactly_one`: one asked, one performed, the same."""
    asked, shown = w_since(window, mark)
    ok = bool(shown) and bool(asked) and all(a == WRAP_ASKED for a in asked)
    if exactly_one:
        ok = ok and asked == [WRAP_ASKED] and shown == [WRAP_ASKED]
    check(label, ok, "asked=%r shown=%r" % (asked, shown))


# W-1: ctrl+f from the tab, the panel closed.
s = Scene(open_panel=False)
mark = w_mark(s.window)
P.PdfPaneFindCommand(s.view).run(None)
settle()
w_row("W-1 ctrl+f from the tab, panel closed: PdfPane asks show_panel for "
      "find with wrap, once, and it is performed once", s.window, mark, True)

# W-2: ctrl+f from the TAB with the panel up (the field's ctrl+f is B-0).
s = Scene()
s.window.focus_view(s.view)
settle()
mark = w_mark(s.window)
P.PdfPaneFindCommand(s.view).run(None)
settle()
w_row("W-2 ctrl+f from the tab with the panel up: the same", s.window, mark,
      True)

# W-3: ctrl+i and ctrl+shift+i: pdf_pane_find with the args every keymap
# binds them to, ctrl+f's (test_wiring, TestIncrementalFindOpensTheFindPanel
# and TestTheFindKeyOnATabWithNoDocument).
s = Scene(open_panel=False)
s.view.settings().set("pdf_pane_view", True)
mark = w_mark(s.window)
P.PdfPaneFindCommand(s.view).run(None, from_key=True)
settle()
w_row("W-3 ctrl+i / ctrl+shift+i (pdf_pane_find, from_key): the same",
      s.window, mark, True)

# W-4: ctrl+h (pdf_pane_no_replace) from the tab, the panel closed.
s = Scene(open_panel=False)
mark = w_mark(s.window)
P.PdfPaneNoReplaceCommand(s.window).run()
settle()
w_row("W-4 ctrl+h: the find panel it opens is asked with wrap", s.window,
      mark)

# W-5: the swap -- incremental find up over a code tab, the PDF tab clicked.
fs, code, widget = foreign("incremental_find")
mark = w_mark(fs.window)
listener.on_activated(fs.view)
for _ in range(10):
    if not sublime.drain():
        break
w_row("W-5 the swap (incremental find over a code tab, the PDF tab "
      "clicked): its find panel is asked with wrap", fs.window, mark)

# W-6: the target change -- the panel up over a code tab, the PDF clicked.
s, code = panel_over_code()
mark = w_mark(s.window)
shown_before = len(s.window.shown)
s.window.focus_view(s.view)
settle()
w_row("W-6 the panel over a code tab, the PDF tab clicked: the re-show is "
      "asked with wrap", s.window, mark)
check("W-6 ...one show_panel more than before, as today",
      len(s.window.shown) == shown_before + 1,
      "%d shows" % (len(s.window.shown) - shown_before))

# W-7: the opening no hook sees: the re-show (_reshow) is part A's alone.
s = Scene().walking()
s.window.run_command("hide_panel")
settle()
s.window.plugin_show_hooked = False
s.window.activate_on_show = True
mark = w_mark(s.window)
s.window.panel = "find"                 # a show_panel no hook saw
s.fake.opened()
listener.on_activated(s.widget)
settle()
w_row("W-7 a panel no hook saw open, the field activated: the re-show is "
      "asked with wrap", s.window, mark)
s.window.panel = None
sublime.drain()

# W-8: F3 with an empty field: act opens the find panel.
s = Scene(query="", open_panel=False)
mark = w_mark(s.window)
F.act(s.window, "next")
settle()
w_row("W-8 F3 with nothing searched: its find panel is asked with wrap",
      s.window, mark)

# W-9: "Try the native find panel again" with the panel up over a tab on
# the fallback (Find... from the menu over it, which part B leaves alone).
s = Scene(open_panel=False)
_real_fall_back(s.view, "the probe's signal")
settle()
s.window.run_command("show_panel", {"panel": "find", "reverse": False})
settle()
fallen_shown = s.window.finds_shown()[-1:]
mark = w_mark(s.window)
F.try_native_again(s.view)
settle()
check("W-9 the plant: Find... over the fallen tab is not rewritten",
      fallen_shown == [{"panel": "find", "reverse": False}],
      repr(fallen_shown))
w_row("W-9 Try the native find panel again with the panel up: its re-show "
      "is asked with wrap", s.window, mark)

# W-10: a fresh open with the panel up: the landing's re-show.
s, code = panel_over_code()
mark = w_mark(s.window)
fresh, fv = fresh_open(s.window)
settle()
ready(fresh)
settle()
w_row("W-10 a fresh open with the panel up: the landing's re-show is asked "
      "with wrap", s.window, mark)

# P-2 (pin): a tab on the fallback, ctrl+f: the prompt, no find panel.
s = Scene(open_panel=False)
_real_fall_back(s.view, "the probe's signal")
settle()
mark = w_mark(s.window)
prompts = len(s.window.prompts)
P.PdfPaneFindCommand(s.view).run(None)
settle()
asked, shown = w_since(s.window, mark)
check("P-2 a tab on the fallback, ctrl+f: the prompt opens, and no "
      "show_panel for find is asked or performed",
      len(s.window.prompts) == prompts + 1 and not asked and not shown,
      "prompts %d asked=%r shown=%r" % (len(s.window.prompts) - prompts,
                                         asked, shown))


# -- the fake's Wrap, and the harm itself ------------------------------------

def real_walk(v, hits):
    """The viewer's two search entry points on a real pdftext.SearchSession
    (the stock stub has no cursor and reveals a fixed page): `hits`
    {page: how many matches}, every page indexed and read, each match's
    rect mid-page. advance walks it, and the real _set_cursor and
    reveal_hit say and show the hit; the reveal's _scroll_to writes the
    place's last_position, which remembered_page() then reads.

    Mid-page on purpose: the reveal puts a match a third down the view, so
    the view's top -- the page remembered_page() names -- stays on the
    match's page only when the match is that far below its page's top. A
    match in the top third leaves it on the page before (from the code:
    Place.third_down, Place.remembered_page)."""
    def start(query, flags=None, page=None, place=None):
        v.calls.append(("start", query, flags, page))
        session = T.SearchSession(
            query, N, (place or v.tab_place).current_page() if page is None
            else page, flags or T.PLAIN)
        session.indexed = set(range(N))
        session.candidates = set(hits)
        for at, count in hits.items():
            session.record_page(at, [T.Hit(at, 0, i, i + 1)
                                     for i in range(count)])
        v.search = session
        v.text_rects = {at: (595.0, [[(100.0, 400.0 + 20 * i, 200.0,
                                        412.0 + 20 * i)]
                                      for i in range(count)])
                        for at, count in hits.items()}
        return step(1, place)

    def step(direction, place=None):
        v.calls.append(("step", direction))
        v._stepping = place
        outcome = v.search.advance(direction)
        if outcome[0] != T.HIT:
            return ""
        said = v._set_cursor(v.search.cursor, v.search.unread_passed)
        v.reveal_hit(outcome[1], v.search.current())
        return said

    v.start_search, v.step_search = start, step


def back_route(s):
    """A lay on an earlier page, then case ON by its key: 'the' typed, then
    shift+Enter takes the host from the reader's page back to HIT[-1]'s,
    behind Sublime's find start, which the last keystroke left on the
    reader's page. That is le-rig8's S0-D2 (shift+Enter, unread 4/4 with
    Wrap off); S0-D1 is the same mechanism with typing's research moving
    the host, which the stock stub's start_search never reveals. Returns
    (the host went back, the toggle landed, f_read's '' when read)."""
    with contextlib.redirect_stdout(io.StringIO()):
        for step in TYPE_THE:
            f_step(s, step)
        f_step(s, ("shift+enter",))
        back = s.v.host_page == HIT[-1] < READER
        landings = s.fake.landings
        f_step(s, ("key", "case"))
        toggled = s.fake.landings > landings
        said = f_read(s)
    return back, toggled, said


# WF-0 (a fake check, the instrument itself): Wrap OFF by a click stays OFF
# through a show_panel without `wrap` (C0) and flips with toggle_wrap (W1);
# a toggle's re-search with Wrap OFF from a find start past the decoys
# makes no landing, with Wrap ON it does; the click re-searches nothing.
s = Scene()
s.window.plugin_show_hooked = False     # the show_panel as Sublime runs it
landings = s.fake.landings
clicked = s.fake.click_wrap()
no_research = s.fake.landings == landings and not s.window.flips
s.window.run_command("show_panel", {"panel": "find", "reverse": False})
kept = s.window.wrap
s.window.run_command("toggle_wrap")
toggled_on = s.window.wrap
s.window.run_command("toggle_wrap")
settle()
s.view.points["find start"] = s.v.line_start(READER + 1)  # past the decoys
landings = s.fake.landings
with contextlib.redirect_stdout(io.StringIO()):
    s.fake.toggle("case")
    settle()
off_landed = s.fake.landings > landings
s.window.wrap = True
s.view.points["find start"] = s.v.line_start(READER + 1)
landings = s.fake.landings
with contextlib.redirect_stdout(io.StringIO()):
    s.fake.toggle("case")
    settle()
on_landed = s.fake.landings > landings
check("WF-0 the fake: a click turns Wrap OFF with no re-search; a show_panel "
      "without wrap keeps it OFF (C0); toggle_wrap flips it (W1); Wrap OFF, "
      "a toggle from past the decoys lands nowhere, Wrap ON it lands",
      clicked is False and no_research and kept is False and toggled_on
      and not off_landed and on_landed,
      repr((clicked, no_research, kept, toggled_on, off_landed, on_landed)))

# WF-1: Wrap OFF, the panel closed, then ctrl+f from the tab, then a
# backward lay and a toggle (back_route): the toggle lands and is read, and
# nothing landed before the first keystroke (an empty field: not even a
# calibration).
s = Scene(query="", open_panel=False)
s.fake.click_wrap()
mark = w_mark(s.window)
landings = s.fake.landings
P.PdfPaneFindCommand(s.view).run(None)
settle()
ran = bool(w_since(s.window, mark)[1])
opened_on, quiet = s.window.wrap, s.fake.landings == landings
back, toggled, said = back_route(s)
check("WF-1 Wrap OFF, panel closed, ctrl+f from the tab: Wrap ON, no "
      "landing before the first keystroke, and the toggle after a backward "
      "lay lands and is read",
      ran and back and opened_on and quiet and toggled and not said,
      "ran=%r back=%r wrap=%r quiet=%r toggled=%r %s"
      % (ran, back, opened_on, quiet, toggled, said))

# WF-2 (positive control): ctrl+f with Wrap ON, then Wrap clicked OFF with
# the panel up, then back_route: the toggle makes no landing and is not
# read -- the fake sees X-WRAP-CLICKED, so WF-1 could have failed.
s = Scene(query="")
ran = bool(s.window.finds_shown())
s.fake.click_wrap()
back, toggled, said = back_route(s)
check("WF-2 control: Wrap clicked OFF with the panel up, then a backward "
      "lay: no landing for the toggle, and it is not read (X-WRAP-CLICKED)",
      ran and back and not toggled and said and s.window.wrap is False,
      "ran=%r back=%r toggled=%r wrap=%r %s"
      % (ran, back, toggled, s.window.wrap, said))

# WF-3: Wrap OFF over a code tab with the panel up, then the PDF tab
# clicked (_reshow), then back_route: Wrap ON, and the toggle is read.
s, code = panel_over_code(query="")
s.fake.click_wrap()
mark = w_mark(s.window)
s.window.focus_view(s.view)
settle()
ran = bool(w_since(s.window, mark)[1])
opened_on = s.window.wrap
back, toggled, said = back_route(s)
check("WF-3 Wrap OFF over a code tab, the PDF tab clicked: Wrap ON, and "
      "the toggle after a backward lay lands and is read",
      ran and back and opened_on and toggled and not said,
      "ran=%r back=%r wrap=%r toggled=%r %s"
      % (ran, back, opened_on, toggled, said))


def flip_scene(hits, reader):
    """X-WRAP-FLIP's route A1 (design 3.2): the panel up on 'lorem', a live
    search on a real session walked to its last match, the host on that
    page, the reader back on `reader` (before the host), the tab focused,
    and Wrap clicked OFF with the panel up. Returns the scene and the
    session walked."""
    s = Scene()
    real_walk(s.v, hits)
    last = sorted(hits)[-1]
    with contextlib.redirect_stdout(io.StringIO()):
        for _ in range(sum(hits.values())):
            F.act(s.window, "next")
            settle()
            if s.v.search.cursor == (last, 0):
                break
    reader_at(s.view, s.v, reader)
    s.window.focus_view(s.view)
    settle()
    s.fake.click_wrap()
    return s, s.v.search


def flip_read(s, run):
    """`run` the flip; what it did: (route ran, flip with the panel up, the
    landing lines that are not the calibration's, the calibration lines,
    the research acted, calibrations, fallbacks, the session)."""
    mark = w_mark(s.window)
    flips = len(s.window.flips)
    calibrations = F._state(s.window).calibrations
    fallbacks = len(FALLBACKS)
    del F.TRACE[:]
    with contextlib.redirect_stdout(io.StringIO()):
        run()
        settle()
    lines = [t for t in F.TRACE if t.startswith("landing")]
    return types.SimpleNamespace(
        ran=bool(w_since(s.window, mark)[1]),
        flip=s.window.flips[flips:] == [(False, True, True)],
        landings=[t for t in lines if "[calibration" not in t],
        calibration_lines=[t for t in lines if "[calibration" in t],
        order=[t.split(":")[0] if t.startswith("act ") else
               ("calibration" if "[calibration" in t else "landing")
               for t in F.TRACE if t.startswith(("landing", "act "))],
        calibrations=F._state(s.window).calibrations - calibrations,
        fallbacks=FALLBACKS[fallbacks:], session=s.v.search)


# WF-4: X-WRAP-FLIP, route A1, the reader's page has matches. Pages 5 (3
# matches) and 8 (2); walked to (8, 0), the host on 8, the reader back on
# 5; Wrap clicked OFF; ctrl+f from the tab. The flip's one re-search lands
# on the old decoys and is decoded research, options unchanged, BEFORE the
# one calibration; then act research: a new session from the remembered
# page, its cursor on that page's first match, the place scrolled to it.
s, walked = flip_scene({5: 3, 8: 2}, READER)
walked_to, host_before = walked.cursor, s.v.host_page
page_read = s.v.place(s.view).remembered_page()
got = flip_read(s, lambda: P.PdfPaneFindCommand(s.view).run(None))
session = got.session
place = s.v.place(s.view)
width_pt, per_hit = s.v.text_rects[READER]
first_hit_at = s.v._match_position(place, READER, width_pt, per_hit[0])
first = got.landings[0] if got.landings else ""
check("WF-4 the plant: a live search walked to (8, 0), the host on 8, the "
      "reader back on 5, Wrap OFF",
      walked_to == (8, 0) and host_before == 8 and page_read == READER,
      repr((walked_to, host_before, page_read)))
check("WF-4 X-WRAP-FLIP (A1): Wrap ON; one landing besides the calibration, "
      "before it, research with the options unchanged; one calibration; no "
      "fallback",
      got.ran and got.flip and s.window.wrap
      and len(got.landings) == 1 and ": research --" in first
      and "options unchanged" in first
      and got.order[:2] == ["landing", "calibration"]
      and got.calibrations == 1 and not got.fallbacks,
      "ran=%r flip=%r wrap=%r %r order=%r calibrations=%d %r"
      % (got.ran, got.flip, s.window.wrap, got.landings, got.order,
         got.calibrations, got.fallbacks))
check("WF-4 ...then act research: a new session from the remembered page, "
      "its cursor on that page's first match, the place scrolled there, the "
      "options the calibration's",
      session is not walked and session is not None
      and session.start_page == page_read and session.cursor == (READER, 0)
      and s.v.host_page == READER
      and place.remembered_page() == READER
      and s.view.viewport_position() == place.last_position == first_hit_at
      and F.options(s.window) == s.fake.options,
      repr((session is walked, session and session.start_page,
            session and session.cursor, s.v.host_page,
            place.remembered_page(), s.view.viewport_position(),
            place.last_position, F.options(s.window))))

# WF-4b: the reader's page has no match. Pages 2, 7 and 8 match; walked to
# (8, 0); the reader back on 5, which has none: the research goes to the
# first match of the next page that has one, 7, and a new query typed
# then starts its session from 7.
s, walked = flip_scene({2: 2, 7: 2, 8: 3}, READER)
walked_to, host_before = walked.cursor, s.v.host_page
got = flip_read(s, lambda: P.PdfPaneFindCommand(s.view).run(None))
session = got.session
place = s.v.place(s.view)
moved = (session.cursor if session is not None else None,
         s.v.host_page, place.remembered_page())
del s.v.calls[:]
with contextlib.redirect_stdout(io.StringIO()):
    s.fake.type("lorem ipsum")
    settle()
starts = [c for c in s.v.calls if c[0] == "start"]
check("WF-4b X-WRAP-FLIP, the reader's page without a match: the research's "
      "cursor on the next page's first match (7, 0), the place there, "
      "remembered_page() 7; a new query typed then starts from 7",
      walked_to == (8, 0) and host_before == 8
      and got.ran and got.flip and len(got.landings) == 1
      and session is not walked and moved == ((7, 0), 7, 7)
      and starts[-1:] and starts[-1][1] == "lorem ipsum"
      and starts[-1][3] == 7,
      repr((walked_to, host_before, got.ran, got.flip, got.landings, moved,
            starts)))

# WF-5 (a pin of section 3.2's B1 inference, a literal query): Wrap OFF
# over a code tab with the panel up, then the PDF tab -- which had a live
# search -- clicked: the flip happens with the panel up, but the tab lost
# its suffix when the panel left it, so nothing lands but the calibration,
# and the live search is the same session, its cursor where it was.
s = Scene()
real_walk(s.v, {5: 3, 8: 2})
with contextlib.redirect_stdout(io.StringIO()):
    F.act(s.window, "next")
    settle()
walked, cursor = s.v.search, s.v.search.cursor
code = code_tab(s.window)
s.window.focus_view(code)
settle()
s.fake.click_wrap()
got = flip_read(s, lambda: s.window.focus_view(s.view))
check("WF-5 B1: Wrap OFF over a code tab, the PDF tab with a live search "
      "clicked: the flip with the panel up, no landing but the calibration, "
      "the same session, its cursor unmoved",
      got.flip and not got.landings and got.calibrations == 1
      and got.session is walked and walked.cursor == cursor,
      "flip=%r %r calibrations=%d same=%r cursor %r -> %r"
      % (got.flip, got.landings, got.calibrations, got.session is walked,
         cursor, walked.cursor))

# WF-6 (a pin of a declared effect, X-WRAP-FLIP): WF-4's state, then
# ctrl+h. The flip's research runs, and the find status ends as its find
# line, not "nothing to replace". Red means the declaration is stale.
s, walked = flip_scene({5: 3, 8: 2}, READER)
got = flip_read(s, lambda: P.PdfPaneNoReplaceCommand(s.window).run())
status = BAR.keyed(s.view).get(V.FIND_STATUS_KEY)
check("WF-6 X-WRAP-FLIP after ctrl+h: the research runs, and its find line "
      "replaces \"nothing to replace\" (declared)",
      got.flip and "act research" in got.order
      and got.session is not walked
      and status == s.v._cursor_line() and status != P.NOTHING_TO_REPLACE,
      "flip=%r order=%r status=%r" % (got.flip, got.order, status))


# -- part B: the window hook's rewrite ---------------------------------------

def count_openings():
    """findui._panel_opening, counted: (the list, a function to restore)."""
    calls = []
    real = F._panel_opening

    def counted(window, reverse=False):
        calls.append(reverse)
        return real(window, reverse)
    F._panel_opening = counted
    return calls, lambda: setattr(F, "_panel_opening", real)


def field_ctrl_f(s, args=None):
    """Sublime's own ctrl+f in the find field: its Default binding's
    show_panel, which the window hook sees (le-rig8 s0b; W0-c). Returns
    (the hook's show_panel calls, _panel_opening calls, calibrations)."""
    hooked = []
    real = listener.on_window_command

    def spy(window, name, a):
        if name == "show_panel":
            hooked.append(dict(a or {}))
        return real(window, name, a)
    listener.on_window_command = spy
    openings, restore = count_openings()
    calibrations = F._state(s.window).calibrations
    try:
        s.window.run_command("show_panel", dict(
            args or {"panel": "find", "reverse": False}))
        settle()
    finally:
        restore()
        del listener.on_window_command
    return hooked, openings, F._state(s.window).calibrations - calibrations


# B-0: the field's ctrl+f, Wrap ON before: the show_panel performed carries
# wrap, and the opening passes the hook once (one _panel_opening, one
# calibration), the hook called twice: the original, then the rewritten.
s = Scene()
s.window.focus_view(s.widget)
settle()
mark = w_mark(s.window)
hooked, openings, calibrations = field_ctrl_f(s)
asked, shown = w_since(s.window, mark)
check("B-0 the field's ctrl+f: the show_panel performed carries wrap; the "
      "opening passed once (one _panel_opening, one calibration); the hook "
      "saw the original, then the rewritten",
      asked == [{"panel": "find", "reverse": False}] and shown == [WRAP_ASKED]
      and len(openings) == 1 and calibrations == 1
      and hooked == [{"panel": "find", "reverse": False}, WRAP_ASKED],
      "asked=%r shown=%r openings=%d calibrations=%d hooked=%r"
      % (asked, shown, len(openings), calibrations, hooked))

# B-1, B-2: the hook's answer itself, over a PDF target.
s = Scene()
answers = [(args, listener.on_window_command(s.window, "show_panel", args))
           for args in ({"panel": "find", "reverse": False},
                        {"panel": "find", "reverse": True},
                        {"panel": "find", "wrap": False},
                        {"event": {"modifier_keys": {}}, "panel": "find",
                         "reverse": False})]
check("B-1 show_panel for find over a PDF target is answered with the same "
      "show_panel plus wrap",
      answers[0][1] == ("show_panel", WRAP_ASKED), repr(answers[0][1]))
check("B-2 its other arguments are kept (reverse, the menu's event), and an "
      "explicit wrap False is answered with wrap True",
      [a for _args, a in answers[1:]] == [
          ("show_panel", {"panel": "find", "reverse": True, "wrap": True}),
          ("show_panel", {"panel": "find", "wrap": True}),
          ("show_panel", {"event": {"modifier_keys": {}}, "panel": "find",
                          "reverse": False, "wrap": True})],
      repr(answers[1:]))
check("B-2 ...and the rewrite is in the find trace",
      "show_panel for find: answered with wrap" in F.TRACE[-1:],
      repr(F.TRACE[-1:]))

# B-3: X-WRAP-CLICKED cured by the field's ctrl+f: Wrap clicked OFF with the
# panel up, then the field's ctrl+f (the flip: WF-4's one research landing,
# one calibration), then a backward lay's route: the toggle is read.
s = Scene()
s.window.focus_view(s.widget)
settle()
s.fake.click_wrap()
got = flip_read(s, lambda: s.window.run_command(
    "show_panel", {"panel": "find", "reverse": False}))
back, toggled, said = back_route(s)
check("B-3 X-WRAP-CLICKED, then the field's ctrl+f: Wrap ON, one research "
      "landing and one calibration, and the toggle after a backward lay is "
      "read",
      got.ran and got.flip and s.window.wrap and len(got.landings) == 1
      and ": research --" in got.landings[0] and got.calibrations == 1
      and back and toggled and not said,
      "ran=%r flip=%r wrap=%r %r calibrations=%d back=%r toggled=%r %s"
      % (got.ran, got.flip, s.window.wrap, got.landings, got.calibrations,
         back, toggled, said))

# B-4: through the fake's run_command and W0-c's re-dispatch, the field's
# show_panel from Wrap ON and from Wrap OFF: the opening passes once.
passes = []
for wrap_before in (True, False):
    s = Scene()
    s.window.focus_view(s.widget)
    settle()
    s.window.wrap = wrap_before
    hooked, openings, calibrations = field_ctrl_f(s)
    passes.append((wrap_before, len(hooked), len(openings), calibrations))
check("B-4 the field's ctrl+f from Wrap ON and from Wrap OFF: the opening "
      "passes the hook once (one _panel_opening, one calibration)",
      [p[2:] for p in passes] == [(1, 1), (1, 1)], repr(passes))

# B-5 (pins): never answered -- wrap already True (no loop); the field's
# ctrl+f over a code tab; a tab on the fallback; incremental find and
# replace are not rewritten (replace still goes to pdf_pane_no_replace).
s = Scene()
already = listener.on_window_command(s.window, "show_panel", WRAP_ASKED)
others = (listener.on_window_command(s.window, "show_panel",
                                     {"panel": "incremental_find"}),
          listener.on_window_command(s.window, "show_panel",
                                     {"panel": "replace"}))
s_code, code = panel_over_code()
over_code = listener.on_window_command(
    s_code.window, "show_panel", {"panel": "find", "reverse": False})
s_fallen = Scene()
_real_fall_back(s_fallen.view, "the probe's signal")
fallen = listener.on_window_command(
    s_fallen.window, "show_panel", {"panel": "find", "reverse": False})
settle()
check("B-5 not answered: wrap already True, over a code tab, over a tab on "
      "the fallback; incremental find not rewritten; replace still "
      "pdf_pane_no_replace",
      already is None and over_code is None and fallen is None
      and (others[0] is None or others[0][0] != "show_panel")
      and others[1] == ("pdf_pane_no_replace", {}),
      repr((already, over_code, fallen, others)))

# B-6: no target (X-FIND-NOTARGET's route): the hook's view decides -- a
# loaded PDF tab in front is answered with wrap, a code tab is not.
s = Scene(open_panel=False)
unheard = code_tab(s.window)
F.note_active(unheard)                  # the last activation heard: code
s.window.focused = s.view               # the PDF in front, unheard
planted = F.target_of(s.window)
over_pdf = listener.on_window_command(s.window, "show_panel",
                                      {"panel": "find"})
s.window.focused = unheard
over_code = listener.on_window_command(s.window, "show_panel",
                                       {"panel": "find"})
check("B-6 no target: the hook's PDF tab is answered with wrap, its code "
      "tab is not",
      planted is None and over_pdf == ("show_panel",
                                       {"panel": "find", "wrap": True})
      and over_code is None, repr((planted, over_pdf, over_code)))


# ======================================================================
# prompt: one native input line, the fallback
# ======================================================================


class FakeSel(list):
    def clear(self): del self[:]
    def add(self, r): self.append(r)


class FakeView(sublime.ViewPhantoms):  # the buffer's phantoms (harness)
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
    def sheet_id(self):
        """A tab's id while its window lists it; 0 for the input panel's
        field and an output panel, which no window lists (4213: find fix
        D8, F2; pwfocus's view_kind)."""
        listed = self._win is not None and any(
            v.id() == self._id for v in self._win._views)
        return self._id if listed else 0
    def is_loading(self): return False
    def sheet(self):
        return types.SimpleNamespace(id=lambda: self._id, view=lambda: self,
                                     is_transient=lambda: False)
    def is_valid(self): return True
    def window(self): return self._win
    # A tab of no file, as every view answers file_name() (R-START's M3 runs
    # at each activation and reads it).
    def file_name(self): return None
    def settings(self): return self._s
    def size(self): return len(self._text)
    def substr(self, region): return self._text[region.a:region.b]
    def sel(self): return self._sel
    def set_read_only(self, ro): pass
    def is_read_only(self): return False
    def assign_syntax(self, s): pass
    def set_status(self, k, v): self._status[k] = v
    def get_status(self, k): return self._status.get(k, "")
    def erase_status(self, k): self._status.pop(k, None)
    def viewport_position(self): return (0.0, self.y)
    def em_width(self): return 8.25  # the shield's 11 (Consolas, rig RI-4)
    def viewport_extent(self): return (900.0, 700.0)
    # Laid out whole (laid_out.py; fresh-open landings, step 0).
    def layout_extent(self): return (900.0, laid_out.height(self, 9000.0))
    def set_viewport_position(self, p, a): self.y = p[1]
    def text_point(self, r, c): return r
    # Its rows those of the extent above, laid out whole (the reload-place
    # design's fixture class, 9.1): not every point at 0.
    def text_to_layout(self, pt): return (0.0, laid_out.row_top(self, pt, 0.0))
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
        # The OLD model when True: active_view() the widget holding the
        # keyboard, as a build before 4213 may answer (find fix D8; the
        # escape scene C7 runs on it for hand_focus_back's views() test).
        self.answers_widget = False
    def id(self): return 3
    def views(self, include_transient=False): return [sublime.fresh(v) for v in self._views]
    def focus_view(self, v): self.focused = v

    # The view holding the keyboard, and the TAB in front: measured on 4213,
    # window.active_view() stays the tab in front while a widget -- the
    # input panel's field among them -- has the focus (memory
    # sublime-phantom-facts, 2026-09-11 and 2026-10-17; find fix R1). Until
    # 2026-11-30 this fake answered the focused widget.
    _focused = None
    _front = None

    @property
    def focused(self):
        return self._focused

    @focused.setter
    def focused(self, view):
        self._focused = view
        if view is not None and view.sheet_id():
            self._front = view
    def active_panel(self): return self._shown
    def active_sheet(self):
        view = self.active_view()
        return view.sheet() if view is not None and view.sheet_id() else None
    def create_output_panel(self, name, unlisted=False):
        panel = self._panels.get(name)
        if panel is None:
            panel = self._panels[name] = FakeView(self)
        return panel
    def show_input_panel(self, *a): return FakeView(self)
    def settings(self): return self._settings
    def active_view(self):
        if self.answers_widget and self._focused is not None:
            return self._focused
        front = self._front
        if front is None or all(v.id() != front.id() for v in self._views):
            front = self._views[-1] if self._views else None
        return front
    def run_command(self, name, args=None):
        if name == "show_panel":
            self._shown = args["panel"]
        elif name == "hide_panel":
            self._shown = None
    # What reached this window's status bar (matches.post: Find All's line).
    posted = []
    def status_message(self, text): self.posted.append(text)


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


def fake_start(query, flags=None, page=None, place=None):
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
    # As the rig read one on 4215: the caret at the end, nothing selected.
    the_widget.sel().clear()
    the_widget.sel().add(sublime.Region(len(initial)))
    asked.append((caption, initial, done, change, cancel, the_widget))
    # Sublime focuses the input panel when it opens. On 4213
    # window.active_view() then still answers the tab in front (find fix
    # R1; answers_widget, the OLD model, the WIDGET); either way
    # hand_focus_back() tells "the panel has the focus" from "the reader has
    # gone to another tab". Without this the old model answered with the
    # last tab in the window and the prompt looked as though the reader had
    # always moved away.
    window.focused = the_widget
    # What Sublime does inside this show, before it returns (M1-O inside:
    # the replaced showing's on_cancel).
    while INSIDE_SHOW:
        INSIDE_SHOW.pop(0)()
    return the_widget
INSIDE_SHOW = []
window.show_input_panel = fake_input

v.start_search = fake_start
v.step_search = lambda d, place=None: native.append(("step", d)) or ""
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
check("and his query keeps its caret at the end: his next letter goes on it",
      [(r.a, r.b) for r in widget.sel()] == [(5, 5)],
      repr([(r.a, r.b) for r in widget.sel()]))
# Sublime's panel opens with the query unselected, and a character typed went
# on the end of it (the rig, 4215). The prompt selects it itself.
prompt.reopen()
check("ctrl+f in the prompt selects the query, so typing asks anew",
      [(r.a, r.b) for r in widget.sel()] == [(0, 5)],
      repr([(r.a, r.b) for r in widget.sel()]))
prompt.open(view, v)
check("and so does opening the prompt on the search there is",
      the_widget._text == "Größe"
      and [(r.a, r.b) for r in widget.sel()] == [(0, 5)],
      repr((the_widget._text, [(r.a, r.b) for r in widget.sel()])))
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
# K4 (xplat-fix part 1, section A): the caption and the modes report name
# this platform's keys -- on macOS super+alt+, as its keymap binds them.
with sublime.on_platform("darwin"):
    P.PdfPaneFindToggleCommand(asked[-1][5]).run(None, flag="regex")
    mac_on = asked[-1][0]
    P.PdfPaneFindToggleCommand(asked[-1][5]).run(None, flag="regex")
    mac_off = asked[-1][0]
    mac_report = F.options_report(window).splitlines()
linux_report = F.options_report(window).splitlines()
check("K4 (macOS) the caption names super+alt+r/c/w",
      mac_on == "Find in PDF [regex]  (super+alt+r/c/w):"
      and mac_off == "Find in PDF  (super+alt+r/c/w):", repr((mac_on, mac_off)))
check("K4 (macOS) the modes report names super+alt+r, +c and +w",
      "  read them. In the prompt they are super+alt+r, super+alt+c and "
      "super+alt+w," in mac_report and "  before a key was pressed, and "
      "super+alt+r could not clear it." in mac_report, repr(mac_report))
# S3 (xplat-fix part 1, section 0): the system's name the probe report
# gives is renderer's native_place -- one writer of the place names. The
# fake sets sublime.platform() too, and the pin proves the one source.
named = {}
for platform in ("win32", "darwin", "linux"):
    with sublime.on_platform(platform):
        named[platform] = (F._os_name(), F.R.native_place())
real_place = F.R.native_place
F.R.native_place = lambda: "a place only native_place names"
try:
    pinned = F._os_name()
finally:
    F.R.native_place = real_place
check("S3 _os_name() is native_place() under each platform, and is read "
      "from it",
      named == {"win32": ("Windows", "Windows"), "darwin": ("macOS", "macOS"),
                "linux": ("Linux", "Linux")}
      and pinned == "a place only native_place names", repr((named, pinned)))
check("K4 (Linux) the modes report names alt+r, alt+c and alt+w",
      "  read them. In the prompt they are alt+r, alt+c and alt+w,"
      in linux_report and "  before a key was pressed, and alt+r could not "
      "clear it." in linux_report, repr(linux_report))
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

# C7 (find fix D8): the same two escapes on the OLD model, a build whose
# active_view() answers the focused widget -- hand_focus_back's views() test
# is what tells the prompt's field from another tab there. Revert: the
# views() test -- escape in the prompt leaves the focus in the field.
window.answers_widget = True
prompt.open(view, v, "old model")
asked[-1][4]()                                  # escape, in the prompt
check("C7 old model: escape in the prompt gives the tab back the focus",
      same(window.focused, view), "focused=%r" % (window.focused,))
window._views.append(other)
prompt.open(view, v, "old model, elsewhere")
window.focused = other                          # the reader clicked away
asked[-1][4]()                                  # escape, in the other tab
check("C7 old model: escape in another tab does not steal the focus",
      same(window.focused, other), "focused=%r" % (window.focused,))
window._views.remove(other)
window.focused = view
window.answers_widget = False

# B4 (attack-behaviour B4; the dev rig's K0 arm 4, v38): another input panel
# -- a note, Go to page -- replaces the prompt, and the prompt's on_cancel
# comes after that panel's show returned, active_panel() already "input".
# focus_view would take the keyboard from that live panel while it stays
# drawn, so none is asked for; the search is still cleared. Revert: the
# active_panel test dropped from cancelled (the PDF tab is focused).
prompt.open(view, v, "b4")
late_cancel = asked[-1][4]
window._shown = "input"                         # the note panel is up...
window.focused = the_widget                     # ...its field has the keys
focus_asked = []
window.focus_view = lambda target: (focus_asked.append(target),
                                    FakeWindow.focus_view(window, target))
del cleared[:]
late_cancel()
del window.focus_view
check("B4 a late cancel under another input panel: no focus_view, the "
      "keyboard stays in that panel, the search cleared",
      focus_asked == [] and same(window.focused, the_widget)
      and cleared == [True],
      "focus_view=%r focused=%r cleared=%r" % (focus_asked, window.focused,
                                               cleared))
window._shown = None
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
# M1: a showing's late on_cancel never acts on a newer showing; Find All
# closes the prompt only once a list took the slot (le-m1 design rev 3)
# ======================================================================
# What the rig measured (le-rig M1, le-rig3 S0 and D, le-rig5; 4215 and
# 4213): a show from a tab while the prompt is up REPLACES the showing --
# the old showing's on_cancel comes about 3 ms after the new show returned,
# active_panel() "input" -- and a re-show from the field (a mode key, ctrl+f
# there) KEEPS the first: Sublime calls the first showing back at the later
# real close and never the re-show's. A row here calls exactly the on_cancel
# Sublime called, by its showing's index in `asked`; the fake calls none by
# itself but in the *inside* rows. `window._shown` stands for
# active_panel(). Revert: findui.py as at 438c9b4.
m1_prompt = prompt                      # the section's own, put back after
m1_prompt.open_panel = False
m1_prompt.release()
m1_b = FakeView(window)                 # tab B, a view of the same Viewer
window._views.append(m1_b)
V.VIEWERS[m1_b.id()] = v
m1_place = v.place
v.place = lambda target: m1_place(view)     # B reads A's place: one document
m1_layout = v.layout
m1_focus = []                           # every focus_view asked for


def m1_focus_view(target):
    m1_focus.append(target)
    FakeWindow.focus_view(window, target)


window.focus_view = m1_focus_view
M1_REFUSED = "PdfPane: the list could not start (the probe's refusal)"
M1_PANEL = "output.Find All (PdfPane)"
M1_LIST = {"show": True, "inside": None}
m1_listings = []


def m1_list(window_, view_, viewer_):
    """matches.open as it ends: the window's last list forgotten, then
    either a list shown -- its panel in the input panel's slot, recorded as
    _shown records it -- or a refusal's line and nothing recorded
    (again()'s refusal, list_refusal, list_open with no subscription)."""
    F.matches._OPENED.pop(window_.id(), None)
    m1_listings.append(view_.id())
    if not M1_LIST["show"]:
        return M1_REFUSED
    window_._shown = M1_PANEL
    inside, M1_LIST["inside"] = M1_LIST["inside"], None
    if inside is not None:
        inside()                        # FA-inside: a cancel inside the show
    F.matches._OPENED[window_.id()] = "probe-list"
    return 'PdfPane: Find All "%s" -- the list is in the panel below' % (
        viewer_.search.query,)


def m1_start(query, flags=None, page=None, place=None):
    """start_search's answers that decide Find All's branches, as
    Viewer.start_search gives them: a blank query clears the search and says
    nothing; a pattern that will not compile says so and leaves the search
    standing; else a new search."""
    native.append(("search", query, flags))
    flags = flags or T.PLAIN
    if flags.regex:
        if not query:
            v.search = None
            return ""
        try:
            T.compile_query(query, flags)
        except T.BadPattern:
            return "PdfPane: %s is not a regular expression" % query
    elif not T.squash(query):
        v.search = None
        return ""
    v.search = Session(query, flags)
    return ""


F.matches.open = m1_list
v.start_search = m1_start


def m1_reset(regex=False):
    """A fresh prompt for one row: nothing up, nothing searched, the focus on
    tab A, no panel."""
    old = F.bar_for(window)
    if old is not None:
        old.open_panel = False
        old.release()
    F._BARS.pop(window.id(), None)
    F._state(window).options = T.Flags(regex=True) if regex else T.PLAIN
    F.matches._OPENED.pop(window.id(), None)
    M1_LIST["show"], M1_LIST["inside"] = True, None
    v.search = None
    v.last_query = None
    v.layout = m1_layout
    window._shown = None
    window.focused = view
    del asked[:], native[:], cleared[:], m1_focus[:], window.posted[:]
    del m1_listings[:], INSIDE_SHOW[:]
    return F.bar_for(window, create=True)


def m1_elapse(ms):
    """The editor's loop for `ms`: every timer due by then, earliest first,
    the clock moving to each. settle() never ends here, and drain_delayed()
    runs every re-arming timer the sections above left queued: the real
    Viewer's own timers re-arm."""
    end = sublime._now[0] + ms
    for _ in range(1000):
        sublime.drain()
        due = [timer for timer in sublime._delayed if timer[0] <= end]
        if not due:
            break
        timer = min(due)
        sublime._delayed.remove(timer)
        sublime._now[0] = max(sublime._now[0], timer[0])
        timer[2]()
    else:
        raise RuntimeError("m1_elapse(%d): a timer loop" % ms)
    sublime._now[0] = max(sublime._now[0], end)


def m1_type(text):
    """Typing: the held showing's on_change, then the coalescing delay."""
    the_widget._text = text
    asked[0][3](text)
    m1_elapse(F.TYPE_MS)


def m1_marked():
    return the_widget.settings().get("pdf_pane_find_prompt") is True


def m1_up(bar):
    """The prompt up and working: open, owning the field, its mark on."""
    return bar.open_panel and F.prompt_owning(the_widget) is bar \
        and m1_marked()


def m1_state(bar):
    return "open=%r owns=%r mark=%r shown=%r listed=%r cleared=%r " \
           "focus_view=%d target=%r" % (
               bar.open_panel, F.prompt_owning(the_widget) is bar,
               m1_marked(), bar.shown, bar.listed, cleared, len(m1_focus),
               bar.target_id)


def m1_walks(bar):
    """Enter (the prompt's binding): a step ran, the prompt stays open."""
    del native[:]
    P.PdfPaneFindStepCommand(the_widget).run(None, forward=True)
    return ("step", 1) in native and bar.open_panel


def m1_searches(bar):
    """Typing "the" after: a search for it ran."""
    del native[:]
    m1_type("the")
    return any(n[:2] == ("search", "the") for n in native) \
        and bar.open_panel


def m1_acted(bar, tab):
    """A cancel that acted: cleared, the mark off, nothing owns the field,
    the focus back on `tab`."""
    return cleared == [True] and not bar.open_panel and not m1_marked() \
        and F.prompt_owning(the_widget) is None and same(window.focused, tab)


# -- M1-O: ctrl+f on another tab while the prompt is up ---------------------
for where in ("after", "inside", "own tab"):
    bar = m1_reset()
    bar.open(view, v, "the")
    m1_type("the")
    m1_tab = view if where == "own tab" else m1_b
    window.focused = m1_tab             # the reader clicked the tab
    held = asked[0][4]
    if where == "inside":
        INSIDE_SHOW.append(held)        # Sublime calls it inside the show
    window._shown = "input"             # the new showing is up
    bar.open(m1_tab, v)
    if where != "inside":
        held()                          # ~3 ms after the show returned
    check("M1-O %s: the replaced showing's late cancel leaves the new one "
          "up" % where,
          m1_up(bar) and cleared == [] and m1_focus == []
          and bar.target_id == m1_tab.id(), m1_state(bar))
    check("M1-O %s: enter walks, the prompt stays" % where, m1_walks(bar),
          repr(native))
    check("M1-O %s: typing searches" % where, m1_searches(bar), repr(native))
    if where == "after":
        window._shown = None
        asked[-1][4]()                  # Escape: the new showing's
        check("M1-O then Escape: acted, the focus back on B",
              m1_acted(bar, m1_b), m1_state(bar))

# -- M1-T / M1-R: a re-show from the field, then a close --------------------
for name, reshow in (("T", lambda: P.PdfPaneFindToggleCommand(
                         the_widget).run(None, flag="case")),
                     ("R", lambda: P.PdfPaneFindRefocusCommand(
                         the_widget).run(None))):
    bar = m1_reset()
    bar.open(view, v, "the")
    m1_type("the")
    reshow()
    window._shown = None                # Escape
    asked[0][4]()                       # the held (first) showing's
    check("M1-%s esc: the held showing's cancel acts" % name,
          len(asked) == 2 and m1_acted(bar, view), m1_state(bar))

bar = m1_reset()
bar.open(view, v, "the")
m1_type("the")
P.PdfPaneFindToggleCommand(the_widget).run(None, flag="case")
window._shown = "find"                  # Sublime's find panel replaced it
asked[0][4]()
check("M1-T find: acted, the focus handed back as today",
      m1_acted(bar, view), m1_state(bar))

# Another input panel replaces the prompt after a mode key: its cancel
# carries the current number and acts, with no focus_view (B4). Go to page
# is PdfPane's, through host; a foreign one is window.show_input_panel.
went = []
for name, focus_on in (("goto", "field"), ("foreign", "field"),
                       ("foreign", "tab")):
    bar = m1_reset()
    bar.open(view, v, "the")
    m1_type("the")
    P.PdfPaneFindToggleCommand(the_widget).run(None, flag="case")
    if focus_on == "tab":
        window.focused = view
    del went[:]
    if name == "goto":
        F.sublime.show_input_panel(window, "Go to page (1-4):", "1",
                                   lambda t: went.append(t), None, None)
    else:
        window.show_input_panel("New Name:", "x", lambda t: went.append(t),
                                None, None)
    window._shown = "input"
    asked[0][4]()                       # the prompt's held showing
    focused_before = window.focused
    check("M1-T %s (focus on the %s): acted, no focus_view (B4)"
          % (name, focus_on),
          cleared == [True] and not bar.open_panel and not m1_marked()
          and F.prompt_owning(the_widget) is None and m1_focus == []
          and same(focused_before, the_widget), m1_state(bar))
    del native[:]
    the_widget._text = "3"
    P.PdfPaneFindStepCommand(the_widget).run(None, forward=True)
    check("M1-T %s (focus on the %s): that panel's enter walks no PDF"
          % (name, focus_on), native == [], repr(native))
window._shown = None

# -- M1-T then O: a mode key, then ctrl+f on another tab ---------------------
bar = m1_reset()
bar.open(view, v, "the")
m1_type("the")
P.PdfPaneFindToggleCommand(the_widget).run(None, flag="case")
window.focused = m1_b
window._shown = "input"
bar.open(m1_b, v)
asked[0][4]()                           # the held showing, replaced
check("M1-T then O: the held showing's late cancel leaves the new one up",
      m1_up(bar) and cleared == [] and m1_focus == [], m1_state(bar))
window._shown = None
asked[-1][4]()                          # Escape: the new showing's
check("M1-T then O, Escape: acted", m1_acted(bar, m1_b), m1_state(bar))

# -- M1-TF: a mode key, then Find All lists -----------------------------------
bar = m1_reset()
bar.open(view, v, "the")
m1_type("the")
P.PdfPaneFindToggleCommand(the_widget).run(None, flag="case")
P.PdfPaneMenuFindCommand(the_widget).run(None, do="all")
asked[0][4]()                           # the list's panel up: its late cancel
check("M1-TF: the list's late cancel is the held showing's, == listed, "
      "ignored", bar.shown == 1 and bar.listed == 1 and cleared == []
      and m1_listings == [view.id()] and v.search is not None,
      m1_state(bar))

# -- M1-kept esc: a model of direction (ii) ----------------------------------
# A show numbered new that Sublime KEPT: the held showing is older than
# `shown`, and an Escape (active_panel() None) must still act.
bar = m1_reset()
bar.open(view, v, "the")
m1_type("the")
window.focused = m1_b
bar.open(m1_b, v)
window._shown = None
asked[0][4]()                           # held: the first
check("M1-kept esc: an older showing's Escape acts (active_panel None)",
      m1_acted(bar, m1_b), m1_state(bar))

# -- FA-keep: Find All that lists nothing keeps the prompt up and working ----
# His decision 2026-12-15, "Keep it working (Recommended)". Each case once
# plain, once with a mode key (alt+c) first.


def fa_empty():
    m1_type("the")
    m1_type("")


def fa_blank():
    m1_type("   ")


def fa_rx_alone():
    m1_type("the(")


def fa_rx_standing():
    m1_type("the")
    m1_type("the(")


def fa_refused():
    m1_type("the")
    M1_LIST["show"] = False


def fa_unloaded():
    m1_type("the")              # its layout goes after the mode key: a
                                # mode key's search reads the layout


RX_LINE = "PdfPane: the( is not a regular expression"
FA_CASES = (("the field emptied", False, fa_empty, F.FIND_ALL_FIRST),
            ("three spaces", False, fa_blank, F.FIND_ALL_FIRST),
            ("the( with no search standing", True, fa_rx_alone, RX_LINE),
            ("the( with the standing", True, fa_rx_standing, RX_LINE),
            ("the, the list refused", False, fa_refused, M1_REFUSED),
            ("nothing loaded", False, fa_unloaded, "PdfPane: nothing loaded"))
for label, regex, setup, line in FA_CASES:
    for mode in (False, True):
        name = "FA-keep %s%s" % (label, " +alt+c" if mode else "")
        bar = m1_reset(regex=regex)
        bar.open(view, v, "")
        setup()
        if mode:
            P.PdfPaneFindToggleCommand(the_widget).run(None, flag="case")
        if setup is fa_unloaded:
            v.layout = None
        del window.posted[:]
        P.PdfPaneMenuFindCommand(the_widget).run(None, do="all")
        check("%s: its line posted" % name, window.posted[-1:] == [line],
              repr(window.posted))
        check("%s: the prompt kept, listed unchanged" % name,
              m1_up(bar) and bar.listed is None and bar.shown == 1,
              m1_state(bar))
        if label != "nothing loaded":
            check("%s: typing searches" % name, m1_searches(bar),
                  repr(native))
            check("%s: enter walks, the prompt stays" % name, m1_walks(bar),
                  repr(native))
        v.layout = m1_layout
        window._shown = None
        asked[0][4]()                   # Escape: the held showing's
        check("%s: Escape acts" % name, m1_acted(bar, view), m1_state(bar))

# From the palette (the focus on the tab), and from another tab: Find All
# through _find_all, on tabs on the prompt.
F._FALLBACK[view.id()] = "the probe's"
F._FALLBACK[m1_b.id()] = "the probe's"
for name, m1_tab in (("palette", view), ("other tab", m1_b)):
    bar = m1_reset()
    bar.open(view, v, "")
    fa_empty()
    window.focused = m1_tab             # the reader clicked the tab
    P.PdfPaneFindAllCommand(m1_tab).run(None)
    check("FA-keep %s: the prompt kept, listed unchanged, its target %s"
          % (name, "A" if m1_tab is view else "B"),
          m1_up(bar) and bar.listed is None and bar.target_id == m1_tab.id()
          and window.posted[-1:] == [F.FIND_ALL_FIRST], m1_state(bar))
    check("FA-keep %s: the focus left on the tab" % name,
          m1_focus == [] and same(window.focused, m1_tab), m1_state(bar))
F._FALLBACK.pop(view.id(), None)
F._FALLBACK.pop(m1_b.id(), None)

# -- FA-list: a list takes the slot, the prompt closes ----------------------
for mode in (False, True):
    name = "FA-list%s" % (" +alt+c" if mode else "")
    bar = m1_reset()
    bar.open(view, v, "")
    m1_type("the")
    if mode:
        P.PdfPaneFindToggleCommand(the_widget).run(None, flag="case")
    P.PdfPaneMenuFindCommand(the_widget).run(None, do="all")
    check("%s: the prompt closed, listed the held showing" % name,
          not bar.open_panel and not m1_marked()
          and F.prompt_owning(the_widget) is None and bar.listed == 1
          and m1_listings == [view.id()], m1_state(bar))
    asked[0][4]()                       # the list's panel up: the late cancel
    check("%s: the late cancel filtered" % name,
          cleared == [] and v.search is not None, m1_state(bar))

# -- FA-inside: the cancel comes inside the list's show ----------------------
bar = m1_reset()
bar.open(view, v, "")
m1_type("the")
M1_LIST["inside"] = asked[0][4]
P.PdfPaneMenuFindCommand(the_widget).run(None, do="all")
check("FA-inside: a cancel inside the list's show is ignored, the list's "
      "search kept, the prompt closed after",
      cleared == [] and v.search is not None and v.search.query == "the"
      and not bar.open_panel and F.prompt_owning(the_widget) is None
      and bar.listed == 1, m1_state(bar))

# -- M1-listed newer: Find All listed, then the prompt opened again ---------
bar = m1_reset()
bar.open(view, v, "")
m1_type("the")
P.PdfPaneMenuFindCommand(the_widget).run(None, do="all")
window._shown = None
window.focused = view
bar.open(view, v)                       # showing 2, from the tab
asked[-1][4]()                          # its Escape
check("M1-listed newer: the next showing's Escape acts",
      bar.listed == 1 and bar.shown == 2 and m1_acted(bar, view),
      m1_state(bar))

# Put the section's fixture back.
m1_reset()
F._BARS[window.id()] = m1_prompt
F._state(window).options = T.PLAIN
F.matches.open = _stub_list
v.start_search = fake_start
del v.place
del window.focus_view
window._views.remove(m1_b)
V.VIEWERS.pop(m1_b.id(), None)
window.focused = view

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

# -- L-1: a find key on a PdfPane tab with no loaded document ---------------
# says the TAB's own line, in a clone too; never "still loading" on a tab
# that will not load until he acts.
lw = Window()
locked_tab = BufferView()
locked_tab._window = lw
lw._views.append(locked_tab)
locked_path = os.path.join(os.environ.get("TMPDIR") or "/tmp", "locked l1.pdf")
with open(locked_path, "wb") as fh:
    fh.write(b"%PDF-1.4\n%%EOF\n")
for key in ("pdf_pane", "pdf_pane_view"):
    locked_tab.settings().set(key, True)
locked_tab.settings().set("pdf_pane_path", locked_path)
V.say_locked(locked_tab, locked_path)
LOCKED = ("PdfPane: locked l1.pdf needs a password -- PdfPane: Reload asks "
          "for it")
locked_clone = locked_tab.clone()
locked_clone._window = lw
lw._views.append(locked_clone)
for label, pressed in (("the tab", locked_tab), ("its clone", locked_clone)):
    BAR.clear()
    P.PdfPaneFindNextCommand(pressed).run(None, forward=True, from_key=True)
    check("L-1 F3 on a locked tab (%s): the tab's own line" % label,
          STATUS[-1:] == [LOCKED], repr(STATUS[-1:]))
    BAR.clear()
    P.PdfPaneFindFirstCommand(pressed).run(None)
    check("L-1 alt+F3 on a locked tab (%s): the tab's own line, not silent"
          % label, STATUS[-1:] == [LOCKED], repr(STATUS[-1:]))
lw_field = Widget(lw, "lorem")
BAR.clear()
P.PdfPaneFindFirstWindowCommand(lw).run()
P.PdfPaneFindFirstCommand(lw_field).run(None)
check("L-1 alt+F3 from the find field with no target stays silent",
      STATUS == [], repr(STATUS))
V._locked.discard(locked_tab.id())
# A Viewer still loading: start()'s own line, which names the file (its
# worker not run: the row is the line).


class _NoThread(object):
    def __init__(self, *args, **kwargs): pass
    def start(self): pass


loading_tab = BufferView()
loading_tab._window = lw
lw._views.append(loading_tab)
for key in ("pdf_pane", "pdf_pane_view"):
    loading_tab.settings().set(key, True)
loading_tab.settings().set("pdf_pane_path", locked_path)
loading = V.Viewer(loading_tab, locked_path, FakeBackend())
V.VIEWERS[loading_tab.id()] = loading
_real_thread = V.threading.Thread
V.threading.Thread = _NoThread
try:
    loading.start()
finally:
    V.threading.Thread = _real_thread
BAR.clear()
P.PdfPaneFindNextCommand(loading_tab).run(None, forward=True, from_key=True)
check("L-1 F3 on a Viewer with no layout: 'PdfPane: loading x.pdf...'",
      loading.layout is None
      and STATUS[-1:] == ["PdfPane: loading locked l1.pdf..."],
      repr(STATUS[-1:]))
V.VIEWERS.pop(loading_tab.id(), None)
os.remove(locked_path)
# Review F1: a load in progress AFTER a failure line -- unlocked (the
# password's answer), reloaded (a kept tab), the missing file back (Q-ACT):
# the failure's line on the tab, then a new Viewer's start(), its load
# thread not run (attach's own route is matches_probe L7 (e); this fake
# window has no theme for its prepare_view). F3 and alt+F3, on the tab and a
# clone, say the load's line, never the old one. Revert: the err line first.


def _kept_line(view, path):
    """_kept's other failure, as it writes it."""
    view.set_status("pdfpane_err", (
        "PdfPane: could not open %s -- see the console; "
        "PdfPane: Reload tries again") % os.path.basename(path))


for label, failure in (("unlocked", V.say_locked), ("reloaded", _kept_line),
                       ("missing back", V.say_missing)):
    fw = Window()
    again = BufferView()
    again._window = fw
    fw._views.append(again)
    for key in ("pdf_pane", "pdf_pane_view"):
        again.settings().set(key, True)
    again_path = os.path.join(os.environ.get("TMPDIR") or "/tmp",
                              "%s f1.pdf" % label)
    with open(again_path, "wb") as fh:
        fh.write(b"%PDF-1.4\n%%EOF\n")
    again.settings().set("pdf_pane_path", again_path)
    with contextlib.redirect_stdout(io.StringIO()):
        failure(again, again_path)
    old = again.get_status("pdfpane_err")
    V._locked.discard(again.id())       # the unlock's answer drops it
    again_v = V.Viewer(again, again_path, FakeBackend())
    V.VIEWERS[again.id()] = again_v
    V.threading.Thread = _NoThread
    try:
        again_v.start()
    finally:
        V.threading.Thread = _real_thread
    # Since batch 2 item 2 (rule 2-a) the load's start erases the old line:
    # checked, then said again by hand (a line on the tab during the load),
    # so the keys' order is still pinned.
    check("F1 %s, then loading: the load's start erased the old line (2-a)"
          % label, bool(old) and again.get_status("pdfpane_err") == "",
          repr(again.get_status("pdfpane_err")))
    again.set_status("pdfpane_err", old)
    again_clone = again.clone()
    again_clone._window = fw
    fw._views.append(again_clone)
    want = "PdfPane: loading %s f1.pdf..." % label
    for where, pressed in (("the tab", again), ("a clone", again_clone)):
        for key, press in (
                ("F3", lambda: P.PdfPaneFindNextCommand(pressed).run(
                    None, forward=True, from_key=True)),
                ("alt+F3", lambda: P.PdfPaneFindFirstCommand(pressed).run(
                    None))):
            BAR.clear()
            press()
            check("F1 %s, then loading, %s: %s says the load's line"
                  % (label, where, key),
                  again_v.layout is None and bool(old)
                  and again.get_status("pdfpane_err") == old
                  and STATUS[-1:] == [want], repr(STATUS[-1:]))
    V.VIEWERS.pop(again.id(), None)
    os.remove(again_path)

# -- L-1's ctrl+f half: the shipped find keys pass `from_key`; on a PdfPane
# tab or clone with no loaded document the press is enabled and says the
# tab's line (loading first, e0f314c); with a document, ctrl+f as before;
# never on a view that is no PdfPane tab's. Whether a KEPT tab's clone
# carries setting.pdf_pane_view, so that the binding reaches it at all, is
# RIG-2 (b): the clone's press runs with the tab's binding's args.


def _find_binding(key, view, platform="Linux"):
    """The shipped binding `key` reaches in `view` by its setting contexts
    (the last matching one wins), or None: Sublime's own."""
    path = os.path.join(os.path.dirname(os.path.realpath(V.__file__)),
                        os.pardir, "Default (%s).sublime-keymap" % platform)
    text = open(path, encoding="utf-8").read()
    text = re.sub(r"^\s*//.*$", "", text, flags=re.M)
    text = re.sub(r",(\s*[\]}])", r"\1", text)
    found = None
    for binding in json.loads(text):
        if binding["keys"] != [key]:
            continue
        if all(c["key"].startswith("setting.") and view.settings().get(
                c["key"][len("setting."):]) == c.get("operand", True)
               for c in binding.get("context", [])):
            found = binding
    return found


kw = Window()
kept_tab = BufferView()
kept_tab._window = kw
kw._views.append(kept_tab)
kept_path = os.path.join(os.environ.get("TMPDIR") or "/tmp", "locked kf.pdf")
with open(kept_path, "wb") as fh:
    fh.write(b"%PDF-1.4\n%%EOF\n")
for key in ("pdf_pane", "pdf_pane_view"):
    kept_tab.settings().set(key, True)
kept_tab.settings().set("pdf_pane_path", kept_path)
V.say_locked(kept_tab, kept_path)
kept_clone = kept_tab.clone()
kept_clone._window = kw
kw._views.append(kept_clone)
KF_LOCKED = ("PdfPane: locked kf.pdf needs a password -- PdfPane: Reload "
             "asks for it")
for platform, find_keys in (("Linux", ("ctrl+f", "ctrl+i", "ctrl+shift+i")),
                            ("OSX", ("super+f", "super+i", "super+shift+i"))):
    for key in find_keys:
        binding = _find_binding(key, kept_tab, platform)
        args = dict(binding.get("args") or {}) if binding else {}
        for where, pressed in (("the tab", kept_tab), ("a clone", kept_clone)):
            command = P.PdfPaneFindCommand(pressed)
            enabled = command.is_enabled(**args)
            BAR.clear()
            if enabled:
                command.run(None, **args)
            check("L-1 %s (%s) on a locked tab, %s: enabled, the tab's line"
                  % (key, platform, where),
                  binding is not None
                  and binding["command"] == "pdf_pane_find" and enabled
                  and STATUS[-1:] == [KF_LOCKED],
                  repr((binding and binding.get("args"), enabled,
                        STATUS[-1:])))
check("L-1 the palette's Find in document on a locked tab stays greyed",
      not P.PdfPaneFindCommand(kept_tab).is_enabled()
      and not P.PdfPaneFindCommand(kept_tab).is_visible())
V._locked.discard(kept_tab.id())
# A load in progress after the failure line: the load's line (e0f314c).
kept_v = V.Viewer(kept_tab, kept_path, FakeBackend())
V.VIEWERS[kept_tab.id()] = kept_v
V.threading.Thread = _NoThread
try:
    kept_v.start()
finally:
    V.threading.Thread = _real_thread
args = dict(_find_binding("ctrl+f", kept_tab)["args"])
for where, pressed in (("the tab", kept_tab), ("a clone", kept_clone)):
    BAR.clear()
    command = P.PdfPaneFindCommand(pressed)
    if command.is_enabled(**args):
        command.run(None, **args)
    check("L-1 ctrl+f while it loads again, %s: the load's line, not the "
          "old one" % where,
          STATUS[-1:] == ["PdfPane: loading locked kf.pdf..."],
          repr(STATUS[-1:]))
V.VIEWERS.pop(kept_tab.id(), None)
os.remove(kept_path)
# An ordinary file: no binding of ours reaches it, and the command is not
# enabled there even with the key's args -- its ctrl+f is Sublime's.
plain = BufferView()
plain._window = kw
kw._views.append(plain)
BAR.clear()
check("L-1 ctrl+f in an ordinary file: Sublime's (no binding of ours, the "
      "command disabled with from_key)",
      _find_binding("ctrl+f", plain) is None
      and not P.PdfPaneFindCommand(plain).is_enabled(from_key=True)
      and STATUS == [], repr(STATUS))
# A loaded tab: ctrl+f with the key's args opens find, as it always did.
s = Scene(open_panel=False)
s.view.settings().set("pdf_pane_view", True)    # a loaded tab carries it
args = dict(_find_binding("ctrl+f", s.view)["args"])
command = P.PdfPaneFindCommand(s.view)
shows = s.window.commands.count("show_panel")
if command.is_enabled(**args):
    command.run(None, **args)
check("L-1 ctrl+f with the key's args on a loaded tab opens find, as before",
      s.window.commands.count("show_panel") == shows + 1
      and s.window.panel == "find", repr(s.window.panel))

check("W0-c's re-dispatch: no show_panel the hook rewrote was answered "
      "again (part B's no loop)", not REDISPATCH_ANSWERED,
      repr(REDISPATCH_ANSWERED[:3]))
check("pwfocus: T1 and F's field ran here -- view_kind answered a kind",
      sum(1 for kind in KINDS if kind is not None) > 0,
      "%d answers, %d kinds" % (len(KINDS),
                                sum(1 for kind in KINDS if kind is not None)))

print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)

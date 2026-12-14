"""An idle PDF tab stops costing (#4, the idle-lazy design, sections 3 and 5):
rows I1-I14.

Each tick reads once which views are open and which buffers are in sight
(S); a Viewer polls fully only while its buffer is in sight or was at the
tick before (P1), while a laid-out place waits for its landing (P2) or while
its regeometry window is open (P3). A hidden laid-out Viewer gets the slow
beat: the buffer's shape and the disk tick, every 0.7 s. A full poll reads
the tab's is_valid() and buffer_is_ours() once (R), and each place's
viewport extent once (round 2's C2); the tick's settings come from a cache
emptied at every change of PdfPane's settings (C1), and the slow beat takes
the tab's validity from S (C3).

The views are window_probe's (a view laid out by its phantoms), counted:
every call PdfPane's own code makes on a view, a window, a sheet, a buffer,
a settings object or sublime.windows / active_window / load_settings --
what the editor answers through sublime_api (design 1's trace) -- and
nothing the fake makes of itself. A call counts against the Viewer whose
turn of the tick (poll, or beat) made it; S's are the tick's own.

The windows are this probe's (FakeWindow): one group, the selected sheet is
"in sight", the active sheet "in front". The editor's catch-all window of
the harness lists nothing here, so a view the probe drops from its window
is closed without a hook.

Every row runs on the base (6e9c01b, no #4) too: I1 and I2 are red there,
the PINs green. I12-I14 are red on a6a4c87 (the sighted poll before round
2's cuts) too.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 idle_probe.py
"""
import bisect
import collections
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
# window_probe's fakes, its rows left out (as the attack probes take them).
_src = open(os.path.join(HERE, "window_probe.py")).read()
_src = _src[:_src.index("# =========================================="
                        "=========================== P1/P2")]
exec(compile(_src, "window_probe_head", "exec"))

import buffer_view  # noqa: E402

FAIL = []           # this probe's own (window_probe's head made one too)


def check(label, ok, detail=""):
    print("%-72s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


# -------------------------------------------------------------- the counter

TOTAL = collections.Counter()       # turn -> calls
BY_NAME = collections.Counter()     # (turn, name) -> calls
TURN = [None]                       # whose turn of the tick, or "S"


def _from_pdfpane(depth):
    name = sys._getframe(depth).f_globals.get("__name__", "")
    return name.startswith("PdfPane.")


WHERE = collections.Counter()       # with PDFPANE_IDLE_WHERE: call sites


def _note(name):
    turn = TURN[0]
    if turn is None:
        return
    TOTAL[turn] += 1
    BY_NAME[(turn, name)] += 1
    if os.environ.get("PDFPANE_IDLE_WHERE"):
        frames, depth = [], 3
        while len(frames) < 3:
            try:
                frame = sys._getframe(depth)
            except ValueError:
                break
            if frame.f_globals.get("__name__", "").startswith("PdfPane."):
                frames.append(frame.f_code.co_name)
            depth += 1
        WHERE[(turn, name, " < ".join(frames))] += 1


def counted(fn, name):
    def call(*args, **kwargs):
        if _from_pdfpane(2):
            _note(name)
        return fn(*args, **kwargs)
    return call


#: A view's calls that are no sublime_api call in the editor: id() is a
#: plain attribute, settings() a cached object (its get/set are counted).
FREE = {"id", "settings"}


class CountedSettings(sublime._Settings):
    def get(self, key, default=None):
        if _from_pdfpane(2):
            _note("settings_get")
        return dict.get(self, key, default)

    def set(self, key, value):
        if _from_pdfpane(2):
            _note("settings_set")
        self[key] = value

    def erase(self, key):
        if _from_pdfpane(2):
            _note("settings_erase")
        self.pop(key, None)

    def has(self, key):
        if _from_pdfpane(2):
            _note("settings_has")
        return key in self


class CView(WView):
    """window_probe's WView, each call of PdfPane's on it counted."""

    def __init__(self, buffer=None):
        WView.__init__(self, buffer)
        self._s = CountedSettings()

    def __getattribute__(self, name):
        value = WView.__getattribute__(self, name)
        if name.startswith("_") or name in FREE or not callable(value):
            return value
        return counted(value, name)

    def clone(self):
        clone = CView(self.store)
        clone.line_px = self.line_px
        clone.tail_px = self.tail_px
        return clone


_real_buffer_views = buffer_view.Buffer.views


def _buffer_views(self):
    if _from_pdfpane(2):
        _note("buffer_views")
    return _real_buffer_views(self)


buffer_view.Buffer.views = _buffer_views
for _name in ("windows", "active_window"):
    setattr(sublime, _name, counted(getattr(sublime, _name), _name))
for _name in list(sublime._settings):
    sublime._settings[_name] = CountedSettings(sublime._settings[_name])
_real_load = sublime.load_settings


def _load_settings(name):
    if _from_pdfpane(2):
        _note("load_settings")
    found = sublime._settings.get(name)
    if not isinstance(found, CountedSettings):
        sublime._settings[name] = CountedSettings(found or {})
    return _real_load(name)


sublime.load_settings = _load_settings


class FakeSheet:
    def __init__(self, view):
        self._view = view

    def id(self):
        return self._view.id()

    def view(self):
        if _from_pdfpane(2):
            _note("sheet_view")
        return sublime.fresh(self._view)

    def is_transient(self):
        return False


class FakeWindow:
    """One window, one group: `tabs` in order, `selected` the sheets in
    sight, `front` the active one."""

    def __init__(self):
        self.tabs = []
        self.selected = []
        self.front = None

    def __getattribute__(self, name):
        value = object.__getattribute__(self, name)
        if name.startswith("_") or name in ("id", "tabs", "selected",
                                            "front", "show") \
                or not callable(value):
            return value
        return counted(value, "window_" + name)

    def id(self):
        return 7

    def views(self, include_transient=False):
        return [sublime.fresh(v) for v in self.tabs]

    def num_groups(self):
        return 1

    def selected_sheets_in_group(self, group):
        return [FakeSheet(v) for v in self.selected] if group == 0 else []

    def get_view_index(self, view):
        ids = [v.id() for v in self.tabs]
        return (0, ids.index(view.id())) if view.id() in ids else (-1, -1)

    def active_sheet(self):
        return FakeSheet(self.front) if self.front is not None else None

    def active_view(self):
        return sublime.fresh(self.front)

    def active_group(self):
        return 0

    def focus_view(self, view):
        self.show(view)

    def show(self, *views):
        """These views in sight, the first in front (the probe's own act:
        uncounted)."""
        targets = [v for t in views for v in self.tabs if v.id() == t.id()]
        self.selected = targets
        self.front = targets[0] if targets else None


WINDOW = FakeWindow()
sublime._windows[:] = [WINDOW]


# ------------------------------------------------------------ the tabs

class Partial(CView):
    """A view Sublime has not laid out whole yet while `partial`: its extent
    a fraction of the document (fresh-open landings, FS-1/2/3)."""

    partial = False

    def layout_extent(self):
        whole = CView.layout_extent(self)
        return (whole[0], 2000.0) if self.partial else whole


MADE = []          # the files this probe wrote, removed at its end


def tab(n, page=None, cls=CView, name="tab"):
    """A laid-out Viewer through the real _loaded, its file real (so the disk
    tick reads a claim), in WINDOW and nowhere else. Returns (v, view)."""
    sublime._pending[:] = []
    path = os.path.join(os.environ.get("TMPDIR") or "/tmp",
                        "idle %s %d.pdf" % (name, len(WINDOW.tabs)))
    with open(path, "wb") as out:
        out.write(b"%PDF-1.4\n" + b"x" * 100 + b"\n%%EOF\n")
    MADE.append(path)
    view = cls()
    sublime._made[:] = []           # only WINDOW lists it
    view._window = WINDOW
    WINDOW.tabs.append(view)
    if page is not None:
        view._s["pdf_pane_page"] = page
    v = V.Viewer(view, path, FakeBackend(n))
    V.VIEWERS[view.id()] = v
    st = os.stat(path)
    v._loaded(v.generation, [Box() for _ in range(n)], "", None, False,
              None, None, V._state_of(st), st)
    sublime.drain()
    return v, view


def run_tick(n=1):
    """n ticks of the real _tick, CLOCK moving 0.12 s each, the UI thread's
    work run after each; every Viewer's turn counted on its own."""
    for _ in range(n):
        CLOCK[0] += 0.12
        TURN[0] = "S"
        try:
            V._tick()
        finally:
            TURN[0] = None
        del sublime._delayed[:]     # the tick's own re-post
        sublime.drain()


def _turn(method_name):
    real = getattr(V.Viewer, method_name)

    def turn(self, *args, **kwargs):
        outer = TURN[0]
        if outer == "S" or outer is None:
            TURN[0] = self.view.id()
        try:
            return real(self, *args, **kwargs)
        finally:
            TURN[0] = outer
    turn.__name__ = real.__name__
    setattr(V.Viewer, method_name, turn)


_turn("poll")
if hasattr(V.Viewer, "beat"):
    _turn("beat")


def reset():
    for v in list(V.VIEWERS.values()):
        try:
            v.close()
        except Exception:
            pass
    V.VIEWERS.clear()
    WINDOW.tabs[:] = []
    WINDOW.show()
    sublime._pending[:] = []
    del sublime._delayed[:]
    if hasattr(V, "_seen_before"):
        V._seen_before = frozenset()
    TOTAL.clear()
    BY_NAME.clear()


def page_at(v, view):
    place = v.place(view)
    return v.layout.anchor_from(place.to_layout(view.y))[0] + 1


# ===================================================================== I1/I2
tabs = [tab(40, page=3) for _ in range(10)]
front = tabs[-1][1]
WINDOW.show(front)
run_tick(4)                         # settled: laid, adopted, first reads
TOTAL.clear()
BY_NAME.clear()
TICKS = 12
run_tick(TICKS)
hidden = [view.id() for _v, view in tabs[:-1]]
per_hidden = [TOTAL[i] / float(TICKS) for i in hidden]
hidden_calls = collections.Counter()
for (turn, name), count in BY_NAME.items():
    if turn in hidden:
        hidden_calls[name] += count
check("I1 9 hidden tabs: <= 1 API call each per tick (12 ticks)",
      max(per_hidden) <= 1.0,
      "per tick %s; the nine's calls in %d ticks: %s" % (
          ", ".join("%.2f" % x for x in per_hidden), TICKS,
          ", ".join("%s %d" % kv for kv in sorted(hidden_calls.items()))))
in_sight = TOTAL[front.id()] / float(TICKS)
# Round 2's cuts (C1-C3) took the still tick from 19 to 13 calls; the bound
# left one for headroom (the review's V-5). The reload-place design's R1
# tests the tab's rows too, once a poll by its memo rule M (15 calls; 37
# without M): the bound is 15.
check("I2 the in-sight tab's still tick: <= 15 API calls",
      in_sight <= 15.0, "%.1f a tick; S %.1f a tick" % (
          in_sight, TOTAL["S"] / float(TICKS)))
# I12 (C1): the tick's three settings come from a cache, emptied by every
# change of PdfPane's settings: no still tick reads a PdfPane setting --
# no load_settings by any turn, S's included.
reads = sum(count for (turn, name), count in BY_NAME.items()
            if name == "load_settings")
check("I12 the still ticks read no PdfPane setting (C1)", reads == 0,
      "load_settings %d in %d ticks (every turn, S's included)"
      % (reads, TICKS))
# I13 (C2): the in-sight tab's viewport extent is read once a poll, shared
# by the refit check, read_visible and window_wanted.
extents = BY_NAME[(front.id(), "viewport_extent")] / float(TICKS)
check("I13 the in-sight tab's poll reads its viewport extent once (C2)",
      extents == 1.0, "%.1f a tick" % extents)
# I14 (C3): a hidden tab's slow beat takes its validity from S (its view
# listed) and still reads the buffer's size.
valids = sum(BY_NAME[(i, "is_valid")] for i in hidden)
sizes = [BY_NAME[(i, "size")] for i in hidden]
check("I14 a hidden tab's slow beat asks no is_valid; its size is read (C3)",
      valids == 0 and min(sizes) >= 1,
      "is_valid %d, sizes %r in %d ticks" % (valids, sizes, TICKS))
print("   the in-sight tab's calls a tick: %s" % ", ".join(
    "%s %.1f" % (name, count / float(TICKS)) for (turn, name), count
    in sorted(BY_NAME.items(), key=lambda kv: -kv[1])
    if turn == front.id()))
print("   one hidden tab's calls over %d ticks: %s" % (TICKS, ", ".join(
    "%s %d" % (name, count) for (turn, name), count in BY_NAME.items()
    if turn == hidden[0])))
for (turn, name, where), count in sorted(WHERE.items(), key=str):
    if turn == front.id():
        print("   where: %-22s %5.1f  %s" % (name, count / float(TICKS), where))


def tick_repost():
    """One tick of the real _tick: the delay it re-posts itself with (ms),
    or None."""
    CLOCK[0] += 0.12
    before = len(sublime._delayed)
    V._tick()
    # By name: the tick's own re-post names the module's _tick of the
    # generation that runs it, not this probe's binding.
    posted = [due - sublime._now[0] for due, _order, fn in
              sublime._delayed[before:]
              if getattr(fn, "__name__", "") == "_tick"]
    del sublime._delayed[:]
    sublime.drain()
    return posted[-1] if posted else None


# I12's other half: an edit of poll_ms takes effect at the tick after the
# change event (pdfpane._settings_changed runs forget_tick_settings, pinned
# by test_wiring's test_c1), and not before it -- the cache is what is read.
PDFPANE_SETTINGS = V.settings()
PDFPANE_SETTINGS["poll_ms"] = 300        # the edit (dict-level: uncounted)
try:
    still = tick_repost()
    forget = getattr(V, "forget_tick_settings", None)
    if forget is not None:
        forget()                         # the change event's call
    after = tick_repost()
finally:
    PDFPANE_SETTINGS.pop("poll_ms", None)
    if getattr(V, "forget_tick_settings", None) is not None:
        V.forget_tick_settings()
check("I12 poll_ms edited: the cache holds until the change event, the next "
      "tick then waits 300 ms", still == 120 and after == 300,
      "re-posted %r ms before the event, %r after" % (still, after))


# ======================================================================== I3
reset()
(a, a_view), (b, b_view) = tab(60, page=1), tab(60, page=1)
clone = a_view.clone()
clone._window = WINDOW
WINDOW.tabs.append(clone)
sublime._made[:] = []
clone._s["pdf_pane_page"] = 1
WINDOW.show(b_view, clone)          # A's tab hidden, its clone in sight
run_tick(4)
place = a.place(clone)
clone.set_viewport_position((0.0, clone.y + 4000.0), False)    # a wheel
run_tick(1)
check("I3 PIN a clone in sight: its hidden tab's Viewer reads the clone's "
      "scroll", place is not None and place.last_position is not None
      and abs(place.last_position[1] - clone.y) < 0.5,
      "noted %r, the clone at %.1f" % (
          place.last_position if place else None, clone.y))


# ======================================================================== I4
reset()
(a, a_view), (b, b_view) = tab(60, page=1), tab(60, page=1)
WINDOW.show(a_view)
run_tick(3)
a_view.set_viewport_position((0.0, a_view.y + 5000.0), False)  # a wheel
WINDOW.show(b_view)                  # hidden before the next tick
run_tick(1)
check("I4 PIN scrolled, then hidden before the next tick: the leaving tick "
      "records the scroll",
      a.tab_place.last_position is not None
      and abs(a.tab_place.last_position[1] - a_view.y) < 0.5,
      "noted %r, the view at %.1f" % (a.tab_place.last_position, a_view.y))


# ======================================================================== I5
reset()
(a, a_view), (b, b_view) = tab(30, page=1), tab(30, page=1)
WINDOW.show(b_view)
run_tick(3)
a.last_stat = CLOCK[0]                # a beat just ran
a_view.set_read_only(False)
a_view.run_command("pdf_pane_replace", {"text": "%PDF-1.4 the bytes"})
ours = [a.buffer_is_ours()]
for i in range(7):
    run_tick(1)
    ours.append(a.buffer_is_ours())
check("I5 PIN a hidden tab's buffer clobbered: repaired within 7 ticks",
      ours[0] is False and ours[-1] is True,
      "ours by tick %s" % ours)


# ======================================================================== I6
reset()
(a, a_view), (b, b_view) = tab(30, page=1), tab(30, page=1)
WINDOW.show(b_view)
run_tick(3)
a.last_stat = CLOCK[0]
decided = []
real_decide = a.decide
a.decide = lambda *args, **kw: decided.append(args) or real_decide(*args,
                                                                   **kw)
with open(a.path, "ab") as out:
    out.write(b"% a build appends\n%%EOF\n")
os.utime(a.path, (CLOCK[0] + 5, CLOCK[0] + 5))
for i in range(7):
    run_tick(1)
    if decided:
        break
check("I6 PIN a hidden tab's file changed: decide posted within 7 ticks",
      bool(decided), "after %d tick(s)" % (i + 1))


# ======================================================================== I7
reset()
(a, a_view), (b, b_view) = tab(30, page=1), tab(30, page=1)
WINDOW.show(b_view)
run_tick(2)                          # A hidden for two ticks
handed = []
a._hand_on = lambda: handed.append(True)
WINDOW.tabs.remove(a_view)           # Close Selected: no hook, still valid
run_tick(1)
check("I7 PIN hidden two ticks, then closed with no hook: the hand-over "
      "within one tick", bool(handed) and a._handing,
      "handed %r, _handing %r" % (handed, a._handing))


# ======================================================================== I8
reset()
(b, b_view) = tab(30, page=1)
a, a_view = None, None
sublime._pending[:] = []
path = os.path.join(os.environ.get("TMPDIR") or "/tmp", "idle fresh.pdf")
with open(path, "wb") as out:
    out.write(b"%PDF-1.4\n%%EOF\n")
MADE.append(path)
a_view = Partial()
a_view.partial = True
sublime._made[:] = []
a_view._window = WINDOW
WINDOW.tabs.append(a_view)
a = V.Viewer(a_view, path, FakeBackend(120))
V.VIEWERS[a_view.id()] = a
WINDOW.show(b_view)                  # the fresh tab hidden at once
st = os.stat(path)
a._loaded(a.generation, [Box() for _ in range(120)], "", None, False, None,
          None, V._state_of(st), st)
sublime.drain()
a.tab_place.goto(80)                 # a jump into it, parked
run_tick(2)
laid_before = a.tab_place.laid
a_view.partial = False               # Sublime has laid it out whole
run_tick(3)
check("I8 PIN a jump into a hidden fresh tab lands",
      not laid_before and a.tab_place.laid
      and page_at(a, a_view) == 80,
      "laid %r -> %r, at p.%d" % (laid_before, a.tab_place.laid,
                                   page_at(a, a_view)))


# ======================================================================== I9
reset()
(a, a_view), (b, b_view) = tab(30, page=1), tab(30, page=1)
WINDOW.show(a_view)
run_tick(3)


class Tally:
    counting = True


class Session:
    query = "x"
    flags = None

    def tally(self, *args):
        return Tally()


a.backend.supports_stext = True
a.search = Session()
with a.text_cond:
    a._count_want = [4, 5]           # a read asked for, not taken
WINDOW.show(b_view)                   # leaves sight (and the front)
run_tick(1)
check("I9 PIN a front tab with a count read wanted leaves sight: the "
      "leaving tick withdraws it",
      a._count_want == [] and a._count_paused,
      "want %r, paused %r" % (a._count_want, a._count_paused))
a.search = None


# ======================================================================= I10
reset()
v, view = tab(338, page=100)
WINDOW.show(view)
run_tick(3)
start = page_at(v, view)
v.last_layout = None
v.layout.chrome += 3.0               # the adoption will move (AP-1)
real_extent = view.layout_extent
state = {"moved": False}


def extent_with_a_move():
    if not state["moved"]:
        state["moved"] = True        # the UI thread's callback, mid-poll
        v.tab_place.goto(start + 20)
    return real_extent()


view.layout_extent = extent_with_a_move
v.last_stat = CLOCK[0] + 1e9
run_tick(1)
del view.layout_extent
check("I10 PIN a move of ours inside the poll, before the adoption's "
      "anchors: the view stays on the move",
      state["moved"] and page_at(v, view) == start + 20,
      "p.%d -> p.%d (want p.%d)" % (start, page_at(v, view), start + 20))


# ======================================================================= I11
def true_page(view):
    view.viewport_position()
    tops = view._tops()
    return bisect.bisect_right(tops, view.y) - 1 + 1


def set_header(gap, size):
    """His two settings, read as a change of them reads them (077 rev 4:
    each Viewer draws from the settings pair, not from _HEADER)."""
    V.settings().set("page_gap", gap)
    V.settings().set("page_title_size", size)
    return V.header_from_settings()


reset()
(a, a_view), (b, b_view) = tab(338, page=200), tab(30, page=1)
WINDOW.show(a_view)
run_tick(3)
WINDOW.show(b_view)
run_tick(3)                          # A hidden
header = V._HEADER_SET[0]
set_header(60, header[1])
try:
    a.regap(V.current_header(), CLOCK[0])
    sublime.drain()
    run_tick(3)
    out = V.carry_out()
    anchor = a_view._s.get("pdf_pane_anchor")
    # Not vacuous (077 rev 4): the tab really draws the 60-px gap -- a
    # Viewer that ignored his settings would see no change and return.
    drawn_60 = (a.header()[0], "padding-top:%dpx" % (60 - header[1] - 3)
                in a.html(199))
finally:
    set_header(*header)
truth = true_page(a_view)
check("I11 PIN a regap with the tab hidden: carry_out's place is the "
      "reader's", anchor is not None and anchor[0] + 1 == truth
      and anchor[1] < 0.1,
      "anchor %r, the reader on p.%d" % (anchor, truth))
check("I11 the regap drew the 60-px gap (the row is not vacuous)",
      drawn_60 == (60, True), repr(drawn_60))

reset()
for made in set(MADE):
    try:
        os.remove(made)
    except OSError:
        pass
print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)

"""The restart spot: each view's pdf_pane_anchor kept current while reading
(the restart-spot design rev 2.1, 2026-12-11; his "ok, then write on rest").

Each view's resume point -- [page, fraction, h], what pdf_pane_anchor holds --
is written when the view comes to rest (two equal consecutive readings by the
poll that already runs), and by the slow beat for a hidden view moved by a
move of ours, so a restart lands every view (the tab and each clone) at its
exact reading point instead of its page's top (vhB box 502). Rows RS-1 to
RS-13 of the design's section 5.1 (RS-9 is status_probe's).

The views are window_probe's (a view laid out by its phantoms) with their
settings logged: every set PdfPane makes, per view and key. The poll is the
real Viewer.poll / beat, the clock a fake one. A restart is a new buffer whose
views carry the old views' settings (what Sublime's session keeps), through
the real _loaded. Names the build adds are read with getattr, so every row
also runs (red) on master.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 restspot_probe.py
"""
import contextlib
import io
import math
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
# window_probe's fakes, its rows left out (as idle_probe takes them).
_src = open(os.path.join(HERE, "window_probe.py")).read()
_src = _src[:_src.index("# =========================================="
                        "=========================== P1/P2")]
exec(compile(_src, "window_probe_head", "exec"))

from PdfPane.core import synctex  # noqa: E402

FAIL = []           # this probe's own (window_probe's head made one too)
KEY = "pdf_pane_anchor"


def check(label, ok, detail=""):
    print("%-74s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


def row(name):
    """A row's body, run at once: a raise is its FAIL (master lacks the
    build's names), never the end of the probe."""
    def run(body):
        try:
            body()
        except Exception:
            traceback.print_exc()
            check("%s raised" % name, False)
        return body
    return run


# -------------------------------------------------------------- the views

SETS = []           # (view id, key, value): every settings set PdfPane made


class LogSettings(sublime._Settings):
    owner = None

    def set(self, key, value):
        SETS.append((self.owner, key, value))
        sublime._Settings.set(self, key, value)


class SView(WView):
    """window_probe's WView with its settings logged, and `partial`: not
    laid out whole yet (the extent a prefix: fresh-open landings)."""

    partial = False

    def __init__(self, buffer=None):
        WView.__init__(self, buffer)
        self._s = LogSettings()
        self._s.owner = self.id()

    def clone(self):
        clone = SView(self.store)
        clone.line_px = self.line_px
        clone.tail_px = self.tail_px
        return clone

    def layout_extent(self):
        whole = WView.layout_extent(self)
        return (whole[0], 2000.0) if self.partial else whole


def sets(view, since=0, key=KEY):
    return [value for owner, k, value in SETS[since:]
            if owner == view.id() and k == key]


def resume_point(place):
    """Where `place` stands, as pdf_pane_anchor holds it (point_left on
    master)."""
    get = getattr(place, "resume_point", None) or place.point_left
    return get()


N = 40


def scene(page=None, anchor=None, clone=False, clone_page=None,
          clone_anchor=None, partial=False, zoom=None, keys=None,
          clone_keys=None, n=N):
    """A Viewer through the real _loaded on an SView: the session's keys on
    the tab (`page`, `anchor`, `zoom`, or `keys` whole) and on a clone.
    Returns (v, view, clone or None). The disk tick is not this probe's."""
    sublime._pending[:] = []
    del sublime._delayed[:]
    view = SView()
    view.partial = partial
    for key, value in (keys or {}).items():
        dict.__setitem__(view._s, key, value)
    if page is not None:
        dict.__setitem__(view._s, "pdf_pane_page", page)
    if anchor is not None:
        dict.__setitem__(view._s, KEY, anchor)
    if zoom is not None:
        dict.__setitem__(view._s, "pdf_pane_zoom", zoom)
    other = None
    if clone or clone_page is not None or clone_anchor is not None \
            or clone_keys is not None:
        other = view.clone()
        other.partial = partial
        for key, value in (clone_keys or {}).items():
            dict.__setitem__(other._s, key, value)
        if clone_page is not None:
            dict.__setitem__(other._s, "pdf_pane_page", clone_page)
        if clone_anchor is not None:
            dict.__setitem__(other._s, KEY, clone_anchor)
    v = V.Viewer(view, PDF, FakeBackend(n))
    V.VIEWERS[view.id()] = v
    v._tick_disk = lambda: None
    v._loaded(v.generation, [Box() for _ in range(n)], "", None, False,
              None, None)
    sublime.drain()
    return v, view, other


def restart(v, views, n=N):
    """Sublime's restart: the old Viewer gone, a new buffer whose views
    carry the old views' settings (the session), loaded by _loaded."""
    v.close()
    sublime.drain()
    tab = views[0]
    return scene(keys=dict(tab._s), clone=len(views) > 1,
                 clone_keys=dict(views[1]._s) if len(views) > 1 else None,
                 n=n)


def tick(v, n=1):
    """n full polls, each 0.12 s on the fake clock, then the UI queue."""
    for _ in range(n):
        CLOCK[0] += 0.12
        v.poll()
        sublime.drain()


def beat(v, seen_now, seen_before, views):
    """One tick's turn of `v` from S's reading: the buffer in sight now
    (`seen_now`) and at the tick before (`seen_before`)."""
    CLOCK[0] += 0.12
    key = v._shared_key
    v.beat({view.id() for view in views},
           frozenset([key]) if seen_now else frozenset(),
           frozenset([key]) if seen_before else frozenset())
    sublime.drain()


def slow_beat(v, views):
    """A hidden tick past the slow beat's 0.7 s clock."""
    v.last_stat = CLOCK[0] - 1.0
    beat(v, False, False, views)


def wheel(view, dy):
    """Sublime scrolls the view (his wheel): no move of ours."""
    view.set_viewport_position((view.x, view.y + dy), False)


def settled(**kwargs):
    """A scene read to rest: its first rest written, the view still."""
    v, view, other = scene(**kwargs)
    tick(v, 4)
    return v, view, other


def y_of(v, page, fraction):
    return v.layout.position_from_anchor(page, fraction)


def landed_y(v, view):
    """The Layout y this view's place is at: its stored place (owed or
    laid, set_viewport_y noted it), else -- nothing placed it -- the
    view's own y."""
    place = v.place(view)
    if place.last_anchor is None:
        return place.to_layout(view.y)
    return v.layout.position_from_anchor(*place.last_anchor)


def parse():
    return getattr(V, "parse_resume_point", None)


# ===================================================================== RS-1
@row("RS-1")
def _():
    v, view, _ = settled(page=5)
    p = v.tab_place
    mark = len(SETS)
    for _ in range(10):
        wheel(view, 37.0)
        tick(v)
    moving = len(sets(view, mark))
    tick(v)
    once = sets(view, mark)
    tick(v, 10)
    after = sets(view, mark)
    check("RS-1 10 ticks moved by Sublime: 0 resume point writes",
          moving == 0, "%d" % moving)
    check("RS-1 one still tick: exactly 1 write, the view's resume point",
          len(once) == 1 and once[0] == resume_point(p),
          "%r vs %r" % (once, resume_point(p)))
    check("RS-1 10 more still ticks: no more writes", len(after) == 1,
          "%d" % len(after))
    # The held key: our own moves, one before each tick.
    mark = len(SETS)
    for _ in range(10):
        p.step_page(1)
        tick(v)
    held = len(sets(view, mark))
    tick(v)
    released = sets(view, mark)
    tick(v, 5)
    later = sets(view, mark)
    check("RS-1 held key (a step before each of 10 ticks): 0 writes",
          held == 0, "%d" % held)
    check("RS-1 the tick after the release: 1 write, its page's top",
          len(released) == 1 and released[0] == resume_point(p)
          and released[0][0] == p.current_page(), repr(released))
    check("RS-1 more unpressed ticks: no more", len(later) == 1,
          "%d" % len(later))


# ===================================================================== RS-2
@row("RS-2")
def _():
    v, view, _ = settled(page=5)
    p = v.tab_place
    mark = len(SETS)
    p.step_page(1)
    by_key = len(sets(view, mark))
    tick(v)
    first = len(sets(view, mark))
    tick(v)
    second = sets(view, mark)
    top = v.layout.anchor_from(v.layout.page_top(5))
    check("RS-2 the key itself writes no resume point", by_key == 0,
          "%d" % by_key)
    check("RS-2 tick 1 after a key: 0 writes", first == 0, "%d" % first)
    check("RS-2 tick 2: the new page's top point",
          len(second) == 1 and second[0][0] == 5
          and abs(second[0][1] - round(top[1], 5)) < 1e-9, repr(second))


# ===================================================================== RS-3
def arm(label, gate_on, gate_off, gated_ticks=3, lift_ticks=3, scene_kw=None,
        on_view=None):
    """A rested view, moved by Sublime and read once (no rest); then
    `gated_ticks` ticks with the gate on -> 0 writes; the gate lifted, the
    next `lift_ticks` -> 1 write (the instrument sees what it reports
    absent)."""
    v, view, other = settled(**(scene_kw or {}))
    target = view if on_view is None else on_view(view, other)
    wheel(target, 150.0)
    tick(v)
    mark = len(SETS)
    gate_on(v, view, other)
    tick(v, gated_ticks)
    gated = len(sets(target, mark))
    gate_off(v, view, other)
    mark = len(SETS)
    tick(v, lift_ticks)
    lifted = sets(target, mark)
    place = v.place(target)
    check("RS-3 %s: 0 writes; lifted: 1, the true point" % label,
          gated == 0 and len(lifted) == 1
          and lifted[0] == resume_point(place),
          "gated %d, lifted %r (now %r)" % (gated, lifted,
                                            resume_point(place)))
    return v, view, other


@row("RS-3 unlaid")
def _():
    v, view, _ = scene(partial=True)
    for _ in range(3):
        wheel(view, 100.0)
        tick(v)
    mark = len(SETS)
    tick(v, 3)
    gated = len(sets(view, mark))
    view.partial = False
    tick(v, 4)
    lifted = sets(view, mark)
    check("RS-3 unlaid (a partial layout): 0 writes; laid: 1, the true point",
          gated == 0 and len(lifted) == 1
          and lifted[0] == resume_point(v.tab_place),
          "gated %d, lifted %r" % (gated, lifted))


@row("RS-3 owed")
def _():
    v, view, _ = scene(partial=True)
    tick(v, 2)
    p = v.tab_place
    p.goto(20)
    mark = len(SETS)
    tick(v, 3)
    gated = len(sets(view, mark))
    owed = p.owed is not None
    view.partial = False
    tick(v, 4)
    lifted = sets(view, mark)
    check("RS-3 owed (a goto parked in the wait): 0 writes; landed: p. 20's",
          owed and gated == 0 and len(lifted) == 1 and lifted[0][0] == 19
          and lifted[0] == resume_point(p),
          "owed %s, gated %d, lifted %r" % (owed, gated, lifted))


def _buffer_off(v, view, other):
    v.buffer_is_ours = lambda: False
    v.ensure_buffer = lambda: None


def _buffer_on(v, view, other):
    del v.buffer_is_ours
    del v.ensure_buffer
    v._repairing = False


row("RS-3 buffer")(lambda: arm("buffer not ours", _buffer_off, _buffer_on))


def _waits_on(v, view, other):
    v.tab_place.landing_waits = lambda: True


def _waits_off(v, view, other):
    del v.tab_place.landing_waits


row("RS-3 landing_waits")(lambda: arm("a landing waits (Sublime's find)",
                                      _waits_on, _waits_off))


class _Window(object):
    """Holds the font tick's regeometry window open at every tick."""
    on = True


def _window_on(v, view, other):
    real = v.poll

    def poll(*args, **kwargs):
        if _Window.on:
            v._regeometry_since = CLOCK[0]
        return real(*args, **kwargs)
    v.poll = poll
    _Window.on = True


def _window_off(v, view, other):
    _Window.on = False
    v._regeometry_since = None
    del v.poll


row("RS-3 regeometry")(lambda: arm("the font tick's window open",
                                   _window_on, _window_off))


@row("RS-3 font second read")
def _():
    # A6: the re-layout lands after the notes, before the extent's second
    # look at the height: the tick that would rest is the font tick.
    def font_on(v, view, other):
        real = view.layout_extent

        def extent():
            view.line_px = 20.0             # his font, edited (BS-4)
            del view.layout_extent
            return real()
        view.layout_extent = extent

    def font_off(v, view, other):
        CLOCK[0] += V.REGEOMETRY_S + 1.0    # the window closes
    v, view, _ = arm("the font tick's second read opens the window after "
                     "the notes (A6)", font_on, font_off, gated_ticks=1,
                     lift_ticks=6)


# The notes' read of a view, whoever makes it: reader_position on master,
# the notes themselves since the reload-place design (R1: the rows asked
# after the read, so the notes read the viewport in _poll_laid). The hooks
# below fire at that read, shape-free.
_NOTES_READ = ("reader_position", "_poll_laid")


@row("RS-3 torn")
def _():
    def torn_on(v, view, other):
        real = other.viewport_position

        def position():
            if sys._getframe(1).f_code.co_name in _NOTES_READ:
                del other.viewport_position
                # A push on the UI thread inside the clone's read (V-7).
                v._window = (v._window[0] + 1,) + v._window[1:]
            return real()
        other.viewport_position = position

    arm("a clone's rows torn by a push", torn_on, lambda *a: None,
        gated_ticks=1, scene_kw=dict(clone=True, page=5, clone_page=12),
        on_view=lambda view, other: other)


@row("RS-3 move during read")
def _():
    def move_on(v, view, other):
        real = view.viewport_position

        def position():
            if sys._getframe(1).f_code.co_name in _NOTES_READ:
                del view.viewport_position
                here = real()
                v.tab_place.scroll_by(40.0)   # a key's, on the UI thread
                return here
            return real()
        view.viewport_position = position

    arm("a move of ours during the read", move_on, lambda *a: None,
        gated_ticks=1)


def _after_status(v, act):
    """`act` once, inside this Viewer's next update_status: after the notes,
    before the write (the end of _poll_laid)."""
    real = v.update_status

    def update_status():
        del v.update_status
        act()
        return real()
    v.update_status = update_status


@row("RS-3 move between notes and write")
def _():
    arm("a move of ours between the notes and the write (A2)",
        lambda v, view, other: _after_status(
            v, lambda: v.tab_place.scroll_by(40.0)),
        lambda *a: None, gated_ticks=1)


@row("RS-3 closed")
def _():
    def close_on(v, view, other):
        def closing():
            v._closed = True
        _after_status(v, closing)

    def close_off(v, view, other):
        v._closed = False
    arm("a Viewer closed inside the tick (C4)", close_on, close_off,
        gated_ticks=1)


@row("RS-3 asleep")
def _():
    v, view, _ = settled(page=5)
    v.wake = lambda *a, **k: None
    wheel(view, 150.0)
    beat(v, True, True, [view])
    mark = len(SETS)
    v.asleep = ("probe", None)
    for _ in range(3):
        beat(v, True, True, [view])
    gated = len(sets(view, mark))
    v.asleep = None
    for _ in range(3):
        beat(v, True, True, [view])
    lifted = sets(view, mark)
    check("RS-3 asleep: 0 writes; awake: 1, the true point",
          gated == 0 and len(lifted) == 1
          and lifted[0] == resume_point(v.tab_place),
          "gated %d, lifted %r" % (gated, lifted))


@row("RS-3b torn then still")
def _():
    # Amendment 4: a dropped reading (torn rows) is not a _last_reading: the
    # tick after it, the view unmoved, is no rest yet (one more tick is).
    v, view, other = settled(clone=True, page=5, clone_page=12)
    wheel(other, 150.0)
    real = other.viewport_position

    def position():
        if sys._getframe(1).f_code.co_name in _NOTES_READ:
            del other.viewport_position
            v._window = (v._window[0] + 1,) + v._window[1:]
        return real()
    other.viewport_position = position
    mark = len(SETS)
    tick(v)                     # the torn tick: its reading dropped
    tick(v)                     # first stored reading after the wheel
    first = len(sets(other, mark))
    tick(v)
    second = len(sets(other, mark))
    check("RS-3b a torn tick's reading is no rest's first half (amendment 4)",
          first == 0 and second == 1, "%d, %d" % (first, second))


# ===================================================================== RS-4
@row("RS-4")
def _():
    v, view, _ = settled(page=5)
    views = [view]
    for _ in range(3):
        beat(v, True, True, views)
    wheel(view, 230.0)                  # on the last tick in sight
    mark = len(SETS)
    beat(v, False, True, views)         # P1: the full poll after it left
    at_leaving = len(sets(view, mark))
    slow_beat(v, views)
    once = sets(view, mark)
    for _ in range(4):
        slow_beat(v, views)
    later = sets(view, mark)
    want = resume_point(v.tab_place)
    check("RS-4 the tick after it left sight (its reading moved): 0 writes",
          at_leaving == 0, "%d" % at_leaving)
    check("RS-4 the slow beat past 0.7 s writes the final point once",
          len(once) == 1 and once[0] == want, "%r vs %r" % (once, want))
    check("RS-4 more slow beats: no more writes", len(later) == 1,
          "%d" % len(later))


# ===================================================================== RS-5
@row("RS-5")
def _():
    v, view, other = settled(page=5, clone_page=12)
    wheel(view, 333.0)
    wheel(other, 517.0)
    tick(v, 3)
    tab_key, clone_key = view._s.get(KEY), other._s.get(KEY)
    check("RS-5 tab and clone at rest: each view's own resume point",
          tab_key == resume_point(v.tab_place)
          and clone_key == resume_point(v.place(other))
          and tab_key is not None and clone_key is not None
          and tab_key[0] != clone_key[0], "%r / %r" % (tab_key, clone_key))
    ys = (view.y, other.y)
    nv, nview, nother = restart(v, [view, other])
    tick(nv, 3)
    check("RS-5 a restart: each view lands at its own exact point (1 px)",
          abs(nview.y - ys[0]) <= 1.0 and abs(nother.y - ys[1]) <= 1.0,
          "tab %.1f (was %.1f), clone %.1f (was %.1f)"
          % (nview.y, ys[0], nother.y, ys[1]))


# ===================================================================== RS-6
@row("RS-6 pure")
def _():
    rule = parse()
    check("RS-6 the parser exists (parse_resume_point)", rule is not None)
    if rule is None:
        return
    exact = [
        ("valid + agreeing", [2, 0.4, 0.5], 3, (2, 0.4, 0.5)),
        ("no page key", [2, 0.4, 0.5], None, (2, 0.4, 0.5)),
        ("length 2", [2, 0.4], 3, (2, 0.4, None)),
        ("h None", [2, 0.4, None], 3, (2, 0.4, None)),
        ("a tuple", (2, 0.4, 0.5), 3, (2, 0.4, 0.5)),
        ("fraction 1.0", [2, 1.0, 0.5], 3, (2, 1.0, 0.5)),
        ("fraction 0 (an int)", [2, 0, 0.5], 3, (2, 0.0, 0.5)),
        ("fraction 1.3 on the last page", [N - 1, 1.3, 0.5], N,
         (N - 1, 1.3, 0.5)),
    ]
    for label, value, page_key, want in exact:
        try:
            got = rule(value, page_key, N)
        except Exception as e:
            got = e
        check("RS-6 exact: %s" % label, got == want, repr(got))
    rejected = [
        ("the page key disagrees", [2, 0.4, 0.5], 7),
        ("page out of range (the PDF shortened)", [N + 9, 0.4, 0.5], N + 10),
        ("fraction 1.3 on another page", [2, 1.3, 0.5], 3),
        ("fraction NaN", [2, float("nan"), 0.5], 3),
        ("fraction inf", [2, float("inf"), 0.5], 3),
        ("fraction -0.1", [2, -0.1, 0.5], 3),
        ("fraction a string", [2, "0.4", 0.5], 3),
        ("fraction a bool", [2, True, 0.5], 3),
        ("fraction 10**400 on the last page", [N - 1, 10 ** 400, 0.5], N),
        ("page a bool", [True, 0.4, 0.5], 2),
        ("page a float string", ["2", 0.4, 0.5], 3),
        ("page a float", [2.0, 0.4, 0.5], 3),
        ("page negative", [-1, 0.4, 0.5], None),
        ("page 10**30", [10 ** 30, 0.4, 0.5], None),
        ("length 1", [2], 3),
        ("length 4", [2, 0.4, 0.5, 1], 3),
        ("a dict", {"0": 2, "1": 0.4}, 3),
        ("a dict of length 2", {0: 2, 1: 0.4}, 3),
        ("a str of length 2", "ab", 3),
        ("a nested list", [[2], [0.4]], 3),
        ("None", None, 3),
        ("h NaN", [2, 0.4, float("nan")], 3),
        ("h a string", [2, 0.4, "x"], 3),
        ("h a bool", [2, 0.4, False], 3),
    ]
    for label, value, page_key in rejected:
        try:
            got = rule(value, page_key, N)
        except Exception as e:
            got = e
        check("RS-6 page rule: %s" % label, got is None, repr(got))


@row("RS-6 loaded")
def _():
    def tab_y(**kwargs):
        v, view, _ = scene(**kwargs)
        return v, landed_y(v, view)

    v, y = tab_y(page=3, anchor=[2, 0.4, 0.5])
    check("RS-6 _loaded: valid + agreeing -> the exact point",
          abs(y - y_of(v, 2, 0.4)) < 0.1, "%.1f vs %.1f" % (y, y_of(v, 2, 0.4)))
    v, y = tab_y(page=7, anchor=[2, 0.4, 0.5])
    check("RS-6 _loaded: the page key disagrees -> p. 7's top",
          abs(y - v.layout.page_top(6)) < 0.1, "%.1f" % y)
    v, y = tab_y(anchor=[2, 0.4, 0.5])
    check("RS-6 _loaded: no page key + a valid anchor -> exact (nav_probe's "
          "reload arm)", abs(y - y_of(v, 2, 0.4)) < 0.1, "%.1f" % y)
    v, y = tab_y(page=3, anchor=[2, 1.0, 0.5])
    check("RS-6 _loaded: fraction 1.0 -> the next page's offset (0.1 px)",
          abs(y - v.layout.offsets()[3]) <= 0.1, "%.2f vs %.2f"
          % (y, v.layout.offsets()[3]))
    v, y = tab_y(page=N + 10, anchor=[N + 9, 0.4, 0.5])
    check("RS-6 _loaded: the PDF shortened -> the page rule (page 1)",
          abs(y - 0.0) < 0.1, "%.1f" % y)
    # One page-key reader (amendment 3): a hand-edited "3" is page 3 for
    # the page rule as for the agreement.
    v, y = tab_y(page="3", anchor=[2, 0.4, 0.5])
    check("RS-6 _loaded: a hand-edited page key \"3\" agrees with page 2's "
          "anchor -> exact", abs(y - y_of(v, 2, 0.4)) < 0.1, "%.1f" % y)
    v, y = tab_y(page="7", anchor=[2, 0.4, 0.5])
    check("RS-6 _loaded: a hand-edited \"7\" disagrees -> p. 7's top",
          abs(y - v.layout.page_top(6)) < 0.1, "%.1f" % y)
    for label, value in (("a dict", {"a": 1, "b": 2}),
                         ("a str of length 2", "ab"),
                         ("a nested list", [[2], [0.4]]),
                         ("fraction NaN", [2, float("nan"), 0.5])):
        try:
            v, y = tab_y(page=3, anchor=value)
            ok = abs(y - v.layout.page_top(2)) < 0.1
            got = "%.1f" % y
        except Exception as e:
            ok, got = False, repr(e)
        check("RS-6 _loaded: %s -> p. 3's top, nothing raised" % label, ok,
              got)
    # A clone takes the same rule from its own keys.
    v, view, other = scene(page=5, clone_page=3, clone_anchor=[2, 0.4, 0.5])
    y = landed_y(v, other)
    check("RS-6 _loaded: a clone's own valid pair -> its exact point",
          abs(y - y_of(v, 2, 0.4)) < 0.1, "%.1f vs %.1f" % (y, y_of(v, 2, 0.4)))


# ===================================================================== RS-7
@row("RS-7")
def _():
    v, view, _ = scene(page=8, anchor=[7, 0.37, 0.5])
    first = landed_y(v, view)
    nv, nview, _ = restart(v, [view])
    second = landed_y(nv, nview)
    check("RS-7 a restart after a restart (no poll between): the same exact "
          "point", abs(first - y_of(v, 7, 0.37)) < 0.1
          and abs(second - first) < 0.1, "%.1f then %.1f" % (first, second))


# ===================================================================== RS-8
@row("RS-8")
def _():
    v, view, _ = settled(page=2, zoom=0.6)
    record = synctex.ViewRecord(19, 100.0, 300.0, 72.0, 300.0, 450.0, 10.0)
    v._forward_done("/x/main.tex", 12, [record], None, None, False, 0)
    sublime.drain()
    tick(v, 3)
    y = view.y
    on = v.layout.anchor_from(y)
    # The band is a third down the VIEW: its top mid-page, no page's top.
    tops = [v.layout.page_top(i) for i in range(N)]
    mid = min(abs(y - top) for top in tops) > 20.0
    nv, nview, _ = restart(v, [view])
    tick(nv, 3)
    check("RS-8 (box 502) a band a third down p. 19 at zoom 0.6: the restart "
          "lands at its y", mid and on[0] in (17, 18)
          and abs(nview.y - y) <= 1.0 and v.zoom == 0.6,
          "was %.1f (p. %d, %.3f), now %.1f" % (y, on[0] + 1, on[1], nview.y))


# ===================================================================== RS-10
@row("RS-10")
def _():
    path = PDF
    view = SView()
    view.store.text = "%PDF-1.5 the bytes Sublime read\n"
    view.store.starts = None
    for key, value in (("pdf_pane", True), ("pdf_pane_path", path),
                       ("pdf_pane_page", 3), (KEY, [2, 0.4, 0.5])):
        dict.__setitem__(view._s, key, value)
    took = []

    def take(old, where, keys=None):
        took.append(dict(keys or {}))
        return None
    real = V.with_backend_for, V.judge_restored, V.keep_dirty
    V.with_backend_for = lambda *a, **k: None
    V.judge_restored = lambda *a, **k: False
    V.keep_dirty = lambda *a, **k: None
    try:
        V.loaded_keyed(view, take)
    finally:
        V.with_backend_for, V.judge_restored, V.keep_dirty = real
    keys = took[0] if took else {}
    check("RS-10 the keyed take: the new tab's keys hold the view's pair",
          keys.get("pdf_pane_page") == 3 and keys.get(KEY) == [2, 0.4, 0.5],
          repr(keys and {k: keys.get(k) for k in ("pdf_pane_page", KEY)}))
    v, nview, _ = scene(keys=keys)
    y = landed_y(v, nview)
    check("RS-10 ... and the new tab lands at the exact point, not p. 3's top",
          abs(y - y_of(v, 2, 0.4)) < 0.1, "%.1f vs %.1f" % (y, y_of(v, 2, 0.4)))
    # The hand-over: an heir with its own resume point keeps it.
    original, heir = SView(), SView()
    for key, value in (("pdf_pane_page", 9), (KEY, [8, 0.2, 0.5])):
        dict.__setitem__(original._s, key, value)
    for key, value in (("pdf_pane_page", 3), (KEY, [2, 0.4, 0.5])):
        dict.__setitem__(heir._s, key, value)
    V._give_keys(heir, path, original.settings(), None)
    check("RS-10 a hand-over: the heir keeps its own resume point and page",
          heir._s.get(KEY) == [2, 0.4, 0.5]
          and heir._s.get("pdf_pane_page") == 3,
          repr((heir._s.get(KEY), heir._s.get("pdf_pane_page"))))


# ===================================================================== RS-11
@row("RS-11")
def _():
    v, view, _ = settled(page=5)
    views = [view]
    p = v.tab_place
    beat(v, False, True, views)         # it left sight, read once more
    slow_beat(v, views)
    # A same-page jump of ours (a settle, a band in the background).
    mark = len(SETS)
    p.scroll_by(90.0)
    slow_beat(v, views)
    jump = sets(view, mark)
    slow_beat(v, views)
    slow_beat(v, views)
    jump_after = sets(view, mark)
    check("RS-11 a hidden jump of ours: the slow beat writes it, once",
          len(jump) == 1 and jump[0] == resume_point(p)
          and len(jump_after) == 1, "%r, then %d" % (jump, len(jump_after)))
    # An unchanged hidden place costs one comparison: no view is asked
    # (amendment 2: no extent read while its stored place is the one its
    # last write came from).
    asked = []
    real_extent = view.viewport_extent
    view.viewport_extent = lambda: asked.append(1) or real_extent()
    try:
        for _ in range(3):
            slow_beat(v, views)
    finally:
        del view.viewport_extent
    check("RS-11 an unchanged hidden place: 3 slow beats ask no extent",
          not asked, "%d extent reads" % len(asked))
    # Escape's put_back after a preview, the panel closed by another tab.
    before = p.reader_position()
    p.goto(30, remember=False, keep_place=False)
    p.put_back(before)
    mark = len(SETS)
    p.put_back((before[0], before[1] + 55.0))
    slow_beat(v, views)
    back = sets(view, mark)
    check("RS-11 a hidden put_back: the slow beat writes it, once",
          len(back) == 1 and back[0] == resume_point(p), repr(back))
    # An owed place is skipped (X-HIDDEN-OWED); a state set here: the slow
    # beat meets a laid place only (an owed one is unlaid, P2's).
    p.scroll_by(70.0)
    p.owed = True
    mark = len(SETS)
    slow_beat(v, views)
    owed = len(sets(view, mark))
    p.owed = None
    slow_beat(v, views)
    lifted = len(sets(view, mark))
    check("RS-11 an owed hidden place: 0 writes (1 once not owed)",
          owed == 0 and lifted == 1, "%d, %d" % (owed, lifted))


# ===================================================================== RS-12
@row("RS-12")
def _():
    # A plugin reload's start over page lines already laid: the tab place
    # qualifies at once. An adoption's anchors captured by an async poll
    # BEFORE the placement (the count then), restored after it.
    sublime._pending[:] = []
    view = SView()
    for key, value in (("pdf_pane_page", 21), (KEY, [20, 0.45, 0.5])):
        dict.__setitem__(view._s, key, value)
    v = V.Viewer(view, PDF, FakeBackend(N))
    V.VIEWERS[view.id()] = v
    v._tick_disk = lambda: None
    captured = []
    real = v.apply_phantoms

    def apply_phantoms(*args, **kwargs):
        out = real(*args, **kwargs)
        if not captured:
            captured.extend((place, place.destinations,
                             place.reader_anchor())
                            for place in v.live_places())
        return out
    v.apply_phantoms = apply_phantoms
    v._loaded(v.generation, [Box() for _ in range(N)], "", None, False,
              None, None)
    del v.apply_phantoms
    placed = view.y
    laid = v.tab_place.laid
    for place, count, anchor in captured:
        place.hold_anchor(anchor, count)
    v.restore_anchor()                  # the adoption's restore (moved)
    sublime.drain()
    check("RS-12 laid at _loaded: an adoption captured before the placement "
          "keeps it", laid and abs(placed - y_of(v, 20, 0.45)) < 1.0
          and abs(view.y - placed) < 1.0,
          "laid %s, placed %.1f (want %.1f), now %.1f"
          % (laid, placed, y_of(v, 20, 0.45), view.y))


# ===================================================================== RS-13
@row("RS-13 taken_place")
def _():
    v, view, other = scene(partial=True, clone=True, page=40)
    tick(v, 2)
    cp = v.place(other)
    fresh = not cp.laid and cp.last_anchor is None
    V._give_keys(other, PDF, view.settings(), v)     # on_pre_close's order
    mark = len(SETS)
    v.taken_place(other)
    check("RS-13 taken_place on a clone with nothing to leave: no anchor, no "
          "page written; the heir keeps _give_keys' page",
          fresh and not sets(other, mark)
          and not sets(other, mark, "pdf_pane_page")
          and other._s.get(KEY) is None and other._s.get("pdf_pane_page") == 40,
          "fresh %s, sets %r, keys %r" % (
              fresh, [s for s in SETS[mark:] if s[0] == other.id()],
              (other._s.get(KEY), other._s.get("pdf_pane_page"))))


@row("RS-13 carry_out")
def _():
    for old in list(V.VIEWERS.values()):
        try:
            old.close()
        except Exception:
            pass
    V.VIEWERS.clear()
    view = SView()
    dict.__setitem__(view._s, KEY, [4, 0.25, 0.5])
    v = V.Viewer(view, PDF, FakeBackend(N))       # its load failed: no layout
    V.VIEWERS[view.id()] = v
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        V.carry_out()
    said = [line for line in out.getvalue().splitlines()
            if "could not keep the place" in line]
    check("RS-13 carry_out over a failed load: no line, its key untouched",
          not said and view._s.get(KEY) == [4, 0.25, 0.5],
          repr((said, view._s.get(KEY))))
    V.VIEWERS.clear()


@row("RS-13 carry_out clones")
def _():
    # A plugin reload keeps every view's exact point: the clone's too (call
    # 4), each on its own view, the pair.
    v, view, other = settled(page=5, clone_page=12)
    wheel(view, 210.0)
    wheel(other, 340.0)
    tick(v, 1)          # the poll within 120 ms stores the wheels (R2)
    for old in list(V.VIEWERS.values()):
        if old is not v:
            old.close()
    V.carry_out()
    tab_pair = (view._s.get(KEY), view._s.get("pdf_pane_page"))
    clone_pair = (other._s.get(KEY), other._s.get("pdf_pane_page"))
    check("RS-13 carry_out writes each live place's pair on its own view",
          tab_pair[0] == resume_point(v.tab_place)
          and clone_pair[0] == resume_point(v.place(other))
          and tab_pair[1] == tab_pair[0][0] + 1
          and clone_pair[1] == clone_pair[0][0] + 1,
          "%r / %r" % (tab_pair, clone_pair))
    ys = (view.y, other.y)
    nv, nview, nother = restart(v, [view, other])
    tick(nv, 3)
    check("RS-13 ... and a reload lands the clone at its point too (call 4)",
          abs(nview.y - ys[0]) <= 1.0 and abs(nother.y - ys[1]) <= 1.0,
          "tab %.1f (was %.1f), clone %.1f (was %.1f)"
          % (nview.y, ys[0], nother.y, ys[1]))
    V.VIEWERS.clear()


@row("RS-13b carry_out the last tick's")
def _():
    # R2's price, X-UNLOAD-LASTTICK (the reload-place design, 8): carry_out
    # hands on each place's STORED reading, so a wheel after the last poll
    # tick before the unload (<= 120 ms) is not carried -- the view lands on
    # the reading before it. Revert: carry_out computes the pair now (R2
    # out), and the wheel's is carried.
    v, view, other = settled(page=5, clone_page=12)
    stored = [v.place(x).resume_point_of(v.place(x).last_anchor,
                                         v.place(x).last_position[0])
              for x in (view, other)]
    wheel(view, 210.0)
    wheel(other, 340.0)
    now = [resume_point(v.place(x)) for x in (view, other)]
    for old in list(V.VIEWERS.values()):
        if old is not v:
            old.close()
    V.carry_out()
    carried = [view._s.get(KEY), other._s.get(KEY)]
    check("RS-13b a wheel after the last tick: carry_out carries the stored "
          "reading, not the wheel's (X-UNLOAD-LASTTICK)",
          carried == stored and stored != now
          and [view._s.get("pdf_pane_page"), other._s.get("pdf_pane_page")]
          == [p[0] + 1 for p in stored],
          "carried %r, stored %r, the wheel's %r" % (carried, stored, now))
    V.VIEWERS.clear()


def _page_of(v, view):
    """The page at the top of `view`, read off its own y in `v`'s Layout."""
    place = v.place(view)
    return v.layout.anchor_from(
        place.to_layout(view.viewport_position()[1]))[0] + 1


def _stale_tick_reload(order, clone):
    """A plugin reload whose dying generation's tick runs on (the stale
    tick, rig run 20261213-020912: 'Page 55 / 20000' on a tab 31 ms after
    plugin_unloaded's end): carry_out's hand-over, the detach's erase
    (boot._to_plain_text -- Sublime lays the views out by their rows),
    the Viewer's close, and two beats of the old _tick, which captured
    the Viewer before the shutdown: between the erase and the close
    (`order` "erase") or after the close ("close"). Then the next
    generation loads on the SAME views (a plugin reload keeps them).
    Returns (pages before, pairs handed, pairs after the old beats, the
    place writes and page lines of the old generation after the hand-over,
    pages landed)."""
    for old in list(V.VIEWERS.values()):
        try:
            old.close()
        except Exception:
            pass
    V.VIEWERS.clear()
    v, view, other = settled(page=20, clone_page=30 if clone else None)
    views = [view] + ([other] if other else [])
    before = [_page_of(v, x) for x in views]
    lines = []
    for x in views:
        def logged(key, text, x=x, real=x.set_status):
            lines.append((x.id(), key, text))
            real(key, text)
        x.set_status = logged
    remembered = []
    real_remember = V.remember_page
    V.remember_page = lambda path, page: (remembered.append(page),
                                          real_remember(path, page))
    try:
        V.carry_out()
        handed = [(x._s.get(KEY), x._s.get("pdf_pane_page")) for x in views]
        mark, said = len(SETS), len(lines)
        view.erase_phantoms(v.ps.key)
        for x in views:
            x.viewport_position()

        def old_beats():
            live = {x.id() for x in views}
            for _ in range(2):
                CLOCK[0] += 0.12
                v.beat(live, frozenset([v._shared_key]),
                       frozenset([v._shared_key]))
            sublime.drain()
        if order == "erase":
            old_beats()
        v.close()
        if order == "close":
            old_beats()
        sublime.drain()
        stale = [(x._s.get(KEY), x._s.get("pdf_pane_page")) for x in views]
        writes = [s for s in SETS[mark:]
                  if s[1] in (KEY, "pdf_pane_page")] + [
                      ("remember_page", page) for page in remembered]
        page_lines = [s for s in lines[said:]
                      if s[1] == "pdfpane" and s[2].startswith("Page ")]
    finally:
        V.remember_page = real_remember
        for x in views:
            del x.set_status
    V.VIEWERS.clear()
    sublime._pending[:] = []
    del sublime._delayed[:]
    nv = V.Viewer(view, PDF, FakeBackend(N))
    V.VIEWERS[view.id()] = nv
    nv._tick_disk = lambda: None
    nv._loaded(nv.generation, [Box() for _ in range(N)], "", None, False,
               None, None)
    sublime.drain()
    tick(nv, 4)
    landed = [_page_of(nv, x) for x in views]
    nv.close()
    V.VIEWERS.clear()
    return before, handed, stale, writes + page_lines, landed


def _stale_tick_rows(order):
    for clone in (False, True):
        name = "RS-13 stale tick %s %s" % (
            "before close" if order == "erase" else "after close",
            "with clone" if clone else "alone")
        before, handed, stale, written, landed = _stale_tick_reload(order,
                                                                    clone)
        check("%s: the pairs handed stand" % name,
              stale == handed and all(pair[1] == page for pair, page
                                      in zip(handed, before)),
              "handed %r, after the old beats %r" % (handed, stale))
        check("%s: no place write, no page line" % name, not written,
              repr(written))
        check("%s: the reload lands each view on its page" % name,
              landed == before, "%r -> %r" % (before, landed))


@row("RS-13 stale tick before close")
def _():
    _stale_tick_rows("erase")


@row("RS-13 stale tick after close")
def _():
    _stale_tick_rows("close")


print()
print("restspot_probe: %d failing" % len(FAIL))
for label in FAIL:
    print("  FAIL", label)
sys.exit(1 if FAIL else 0)

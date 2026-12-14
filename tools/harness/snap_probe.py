"""A tab keeps its reading place across a package reload: the reload-place
design rev 4.1 (2026-12-14), its section 9's rows, headless.

R1: a view's y is a reading of where the reader is only if its rows are the
pages' -- the tab's as a clone's -- tested after the y was read; otherwise
the stored reading is (last_anchor, last_position). M: inside a poll, one
fresh rows test per place, after the notes' read; the tab's readers that
store or show take that read. R2: carry_out hands on each place's STORED
reading.

The fixture is Sublime's Enable shape as the rig measured it (v36): once
PdfPane's phantoms are out of a view's layout, Sublime lays it out by its
LINES (`LinesView.lines`) and parks it on its plain-text pixel (`park`: a
move of Sublime's, no write of ours); the rows come back with the pixel
kept; with `sticky`, Sublime moves the view once more, at the next phantom
change, to its kept line's top plus the px into it in page rows (the rig's
page 448). A write served while the rows are lines is CLAMPED to the lines'
extent less the viewport (#8: 22,775 on pgfmanual, 12 of 12). `order` puts
the renderer-arm reload's hold inside the lines window (`inside`) or after
the rows' return (`after`, `after_tick`); MIDTICKS polls run between the
rows' return and the reload's restore. Every row runs on fakes whose rows are
the pushed phantoms' (window_probe's WView, restspot_probe's SView), never on
a fake that answers rows from the Viewer's own Layout. The views sit at page
400 (the tab) and 900 (a clone) of 1321, as on the rig.

Rows (each with its revert in docs/PLAN.md's reload-place entry):
  CP-1   ERASE_FIRST: phantoms dropped before carry_out -> pair and landing
         400 / 900
  CP-1b  GAP_TICK: CP-1 plus a poll tick before carry_out -> pair 400 / 900
  CP-2   JUMP_FIRST: the tab at its row y, phantoms laid -> pair 400
  CP-3   a laid tab, lines on, parked, ticks -> keys, anchor, page, bar kept;
         the stored anchor's block still drawn
  CP-4   the reload's hold inside the lines window -> ends 400 / 900, nothing
         stored from the lines
  CP-4b  PIN (3.1, zip half): the hold after the rows' return -> 7 / 14
  CP-5   the rows go lines at the notes' read -> the note dropped whole
  CP-6   lines on, PgDn and goto in the tab -> last_anchor follows each
  CP-6b  PIN (X-LINES-KEY): CP-6, then the rows back -> the clamp's page 20
  CP-8   PIN (3.1, folder half): no reload -> 7 / 14; sticky 448 / 960
  MEMO   the snap inside one poll after the notes -> key, page, bar 400
  MEMO-CLONE  a clone's rows lines between the notes and read_visible -> 900
  X-MEMO-MOVE  PIN (declared): a move of ours inside a poll, after the notes'
         read -> the old page named for one tick, healed by the next
  CP-15  PIN (F5): the UI thread's rows tests: PgDn, zoom, a wheel's redraw

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 snap_probe.py
"""
import bisect
import os
import sys
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
# restspot_probe's fakes and helpers (SView, scene, settled, tick, wheel),
# its rows left out.
_src = open(os.path.join(HERE, "restspot_probe.py")).read()
_src = _src[:_src.index("# ====================================="
                        "================================ RS-1")]
exec(compile(_src, "restspot_head", "exec"))

NP, TAB_PAGE, CLONE_PAGE = 1321, 400, 900
MIDTICKS = 3            # CP-4's polls between the rows' return and the restore


class LinesView(SView):
    """An SView Sublime can lay out by its LINES (`lines`): every line
    line_px, whatever phantom it carries -- the layout while PdfPane's pages
    are out of it (R-ATK1). `sticky`: Sublime's kept (top line, px into it)
    from the lines period, applied at the next phantom change once the rows
    are back (the tab's second move, 448); a write of ours while the rows
    are the pages' replaces it (a write after the snap sticks, 29 of 29)."""

    lines = False
    sticky = None

    def _stamp(self):
        return SView._stamp(self) + (self.lines,)

    def line_heights(self):
        heights = SView.line_heights(self)
        return [self.line_px] * len(heights) if self.lines else heights

    def clone(self):
        clone = LinesView(self.store)
        clone.line_px = self.line_px
        clone.tail_px = self.tail_px
        return clone

    def set_viewport_position(self, p, animate=True):
        if self.lines:
            # The clamp (#8): a write served while the rows are lines lands
            # at most at the lines' extent less the viewport.
            top = max(0.0, self.layout_extent()[1]
                      - self.viewport_extent()[1])
            p = (p[0], min(float(p[1]), top))
        else:
            self.sticky = None
        SView.set_viewport_position(self, p, animate)

    def _seen(self):
        for view in self.store._views:
            if isinstance(view, LinesView) and view.sticky is not None \
                    and not view.lines:
                view._anchored, view.sticky = view.sticky, None
        SView._seen(self)


def page_of(v, view):
    """The page at `view`'s top, read off its own y in `v`'s Layout."""
    place = v.place(view)
    return v.layout.anchor_from(
        place.to_layout(view.viewport_position()[1]))[0] + 1


def park(view, y):
    """Sublime moves the view to `y` (no write of ours)."""
    view._anchored = None
    view.y = float(y)


def plain_of(view):
    """(the pixel Sublime parks `view` on while it lays it out by its lines,
    the (line, px) pair it keeps there): Sublime keeps the view's top line
    and the px into it when the pages go, which in lines is this pixel; at
    the snap it keeps that pixel's own line and px (the rig: 1-based line
    401 + 4 px for the tab's 7,204)."""
    tops = view._tops()
    line = bisect.bisect_right(tops, view.y) - 1
    y = line * view.line_px + (view.y - tops[line])
    kept = int(y // view.line_px)
    return y, (kept, y - kept * view.line_px)


def snap_now(view, sticky=False):
    """Sublime's Enable snap: the view laid out by its lines, parked on its
    plain-text pixel."""
    y, pair = plain_of(view)
    view.lines = True
    park(view, y)
    if sticky:
        view.sticky = pair


def drain_threads(v):
    """The reload worker's run and its delivery: at least 1 s, and on while
    `v`'s reload is still reading or a place still holds its anchor (up to
    15 s more: a loaded machine slows the worker, never the row's end)."""
    for _ in range(50):
        time.sleep(0.02)
        sublime.drain()
    end = time.time() + 15.0
    while time.time() < end and (
            isinstance(v._reload_hold, tuple)
            or any(place.anchor for place in v.live_places())):
        time.sleep(0.02)
        sublime.drain()


def clear():
    for old in list(V.VIEWERS.values()):
        try:
            old.close()
        except Exception:
            pass
    V.VIEWERS.clear()
    sublime._pending[:] = []
    del sublime._delayed[:]


def fresh_scene(with_clone):
    """A laid tab at page 400 (and a clone at 900) of 1321, read to rest."""
    clear()
    view = LinesView()
    dict.__setitem__(view._s, "pdf_pane_page", TAB_PAGE)
    other = None
    if with_clone:
        other = view.clone()
        dict.__setitem__(other._s, "pdf_pane_page", CLONE_PAGE)
    v = V.Viewer(view, PDF, FakeBackend(NP))
    V.VIEWERS[view.id()] = v
    v._tick_disk = lambda: None
    v._loaded(v.generation, [Box() for _ in range(NP)], "", None, False,
              None, None)
    sublime.drain()
    tick(v, 4)
    return v, view, other


def keys(views):
    return [x._s.get("pdf_pane_page") for x in views]


def bar_page(view):
    """The page the bar names on `view`, or None."""
    text = view.get_status("pdfpane") or ""
    if not text.startswith("Page "):
        return None
    return int(text.split()[1])


def stored_pages(v, views):
    return [v.place(x).last_anchor[0] + 1
            if v.place(x).last_anchor else None for x in views]


def blocks(v):
    return sorted(v._window[1]) if getattr(v, "_window", None) else None


def state(v, view):
    place = v.place(view)
    return dict(key=view._s.get("pdf_pane_page"),
                anchor=place.last_anchor and place.last_anchor[0] + 1,
                pos=place.last_position and round(place.last_position[1]),
                visible=place.visible[0] + 1, y=round(view.y),
                bar=bar_page(view),
                last=V.remembered_page(PDF) if place.tab else None)


def label(with_clone):
    return "with a clone" if with_clone else "alone"


# ============================================================== the reload
def enable_scene(with_clone, order, sticky, reload, midticks=0):
    """The Enable shape: carry_out, the detach's erase, every view parked
    on its plain-text pixel; the new generation's _loaded places them; then
    Sublime's lines window (each view parked on that pixel again, laid out
    by its lines), the renderer-arm reload's hold `order`-wise, the rows
    back with the pixel kept, `midticks` polls, the restore, six polls.
    Returns (before, in the window {keys, stored, bar, at_hold: the pages
    Sublime has the views on when a hold after the rows' return comes},
    after, keys, bar)."""
    v, view, other = fresh_scene(with_clone)
    views = [view] + ([other] if other else [])
    before = [page_of(v, x) for x in views]
    plain = [plain_of(x) for x in views]
    V.carry_out()
    view.erase_phantoms(v.ps.key)
    for x, (y, _pair) in zip(views, plain):
        park(x, y)
    v.close()
    sublime.drain()
    V.VIEWERS.clear()
    sublime._pending[:] = []
    del sublime._delayed[:]
    nv = V.Viewer(view, PDF, FakeBackend(NP))
    V.VIEWERS[view.id()] = nv
    nv._tick_disk = lambda: None
    nv._loaded(nv.generation, [Box() for _ in range(NP)], "", None, False,
               None, None)
    sublime.drain()
    tick(nv, 1)
    for x, (y, pair) in zip(views, plain):
        x.lines = True
        park(x, y)
        if sticky:
            x.sticky = pair
    tick(nv, 1)
    window = dict(keys=keys(views), stored=stored_pages(nv, views),
                  bar=bar_page(view))
    if reload and order == "inside":
        nv.reload()
    for x in views:
        x.lines = False
    if reload and order == "after_tick":
        tick(nv, 1)
    mid = []
    for _ in range(midticks):
        tick(nv, 1)
        mid.append((keys(views), [page_of(nv, x) for x in views]))
    if reload and order in ("after", "after_tick"):
        window["at_hold"] = [page_of(nv, x) for x in views]
        nv.reload()
    if reload:
        drain_threads(nv)
    tick(nv, 6)
    after = [page_of(nv, x) for x in views]
    print("  %-12s order=%s sticky=%s reload=%s: before %r, in the window "
          "%r, mid (keys, pages) %r, after %r, keys %r, bar %r"
          % (label(with_clone), order, sticky, reload, before, window, mid,
             after, keys(views), bar_page(view)))
    return before, window, after, keys(views), bar_page(view)


def unload_scene(with_clone, erase_first=False, gap_tick=False,
                 jump_first=False):
    """A plugin reload whose unload follows Package Control's syntax reset
    (the rig: the reset moves the views to their lines pixel 14.5-88.9 ms
    before carry_out): `erase_first` the phantoms dropped before carry_out,
    the views moved by Sublime's rule; `gap_tick` a poll tick in that gap
    (its push lays the rows again under the parked pixel); `jump_first` the
    tab moved to its row-based y with the phantoms kept. Then carry_out,
    the detach's erase, the close, and the next generation's load on the
    SAME views. Returns (before, the pairs' pages, landed)."""
    clear()
    v, view, other = settled(page=TAB_PAGE,
                             clone_page=CLONE_PAGE if with_clone else None,
                             n=NP)
    tick(v, 4)
    views = [view] + ([other] if other else [])
    before = [page_of(v, x) for x in views]
    if jump_first:
        view.set_viewport_position(
            (view.x, (TAB_PAGE - 1) * view.line_px + 4.0), False)
    if erase_first:
        view.erase_phantoms(v.ps.key)
        for x in views:
            x.viewport_position()
    if gap_tick:
        tick(v, 1)
    V.carry_out()
    pairs = [x._s.get("pdf_pane_page") for x in views]
    anchors = [x._s.get(KEY) for x in views]
    view.erase_phantoms(v.ps.key)
    for x in views:
        x.viewport_position()
    v.close()
    sublime.drain()
    V.VIEWERS.clear()
    sublime._pending[:] = []
    del sublime._delayed[:]
    nv = V.Viewer(view, PDF, FakeBackend(NP))
    V.VIEWERS[view.id()] = nv
    nv._tick_disk = lambda: None
    nv._loaded(nv.generation, [Box() for _ in range(NP)], "", None, False,
               None, None)
    sublime.drain()
    tick(nv, 8)
    landed = [page_of(nv, x) for x in views]
    print("  %-12s before %r, carried %r (%r), landed %r"
          % (label(with_clone), before, pairs, anchors, landed))
    return before, pairs, landed


# =================================================================== CP-1
for wc in (False, True):
    @row("CP-1 %s" % label(wc))
    def _():
        b, pairs, landed = unload_scene(wc, erase_first=True)
        check("CP-1 (ERASE_FIRST) %s: the pair carried and the landing "
              "%s" % (label(wc), "400 / 900" if wc else "400"),
              pairs == b and landed == b, "%r -> %r, %r" % (b, pairs, landed))

# ================================================================== CP-1b
for wc in (False, True):
    @row("CP-1b %s" % label(wc))
    def _():
        b, pairs, landed = unload_scene(wc, erase_first=True, gap_tick=True)
        check("CP-1b (GAP_TICK) %s: a tick before carry_out, the pair "
              "carried and the landing as before" % label(wc),
              pairs == b and landed == b, "%r -> %r, %r" % (b, pairs, landed))

# =================================================================== CP-2
for wc in (False, True):
    @row("CP-2 %s" % label(wc))
    def _():
        b, pairs, landed = unload_scene(wc, jump_first=True)
        check("CP-2 (JUMP_FIRST) %s: the tab's pair %d, landed there"
              % (label(wc), TAB_PAGE), pairs[0] == b[0] and landed == b,
              "%r -> %r, %r" % (b, pairs, landed))


# =================================================================== CP-3
@row("CP-3")
def _():
    v, view, _ = fresh_scene(False)
    s0, b0 = state(v, view), blocks(v)
    snap_now(view)
    tick(v, 3)
    s1, b1 = state(v, view), blocks(v)
    print("  CP-3 before %r blocks %r\n  CP-3 in the window %r blocks %r"
          % (s0, b0, s1, b1))
    check("CP-3 a laid tab over lines rows: key, anchor, document's page "
          "and bar as before the window",
          [s1[k] for k in ("key", "anchor", "last", "bar")]
          == [s0[k] for k in ("key", "anchor", "last", "bar")], "%r" % (s1,))
    check("CP-3 the stored anchor's block still drawn",
          b0 is not None and set(b0) <= set(b1), "%r -> %r" % (b0, b1))


# =================================================================== CP-4
for wc in (False, True):
    for sticky in (False, True):
        @row("CP-4 %s sticky=%s" % (label(wc), sticky))
        def _():
            b, window, after, k, bar = enable_scene(wc, "inside", sticky,
                                                    True, MIDTICKS)
            check("CP-4 %s sticky=%s: in the window no key, stored page or "
                  "page line from the lines" % (label(wc), sticky),
                  window["keys"] == b and window["stored"] == b
                  and window["bar"] == b[0], "%r" % (window,))
            check("CP-4 %s sticky=%s: the hold inside the window, the "
                  "restore ends %s" % (label(wc), sticky,
                                       "400 / 900" if wc else "400"),
                  after == b and k == b and bar == b[0],
                  "%r -> %r, keys %r, bar %r" % (b, after, k, bar))

# ================================================================== CP-4b
# The hold after the rows' return holds the place Sublime has the views on
# then, which is then a true reading, and the restore lands them there:
# 7 / 14 (the snap), or -- with `sticky` and a tick before the hold, which
# lets Sublime's second move come first -- 448 / 960, CP-8's end.
for order in ("after", "after_tick"):
    for wc in (False, True):
        for sticky in (False, True):
            @row("CP-4b %s %s sticky=%s" % (order, label(wc), sticky))
            def _():
                b, window, after, k, bar = enable_scene(wc, order, sticky,
                                                        True)
                want = ([448, 960] if sticky and order == "after_tick"
                        else [7, 14])[:len(b)]
                check("CP-4b PIN hold %s, %s sticky=%s: Sublime's place "
                      "at the hold stands (%s), keys and bar name it"
                      % (order, label(wc), sticky,
                         " / ".join(map(str, want))),
                      window["at_hold"] == want and after == want
                      and k == after and bar == after[0],
                      "at the hold %r, %r, keys %r, bar %r"
                      % (window["at_hold"], after, k, bar))


# =================================================================== CP-5
def notes_read_hook(view, act):
    """At `view`'s first viewport read by the poll's notes (whoever makes
    it: reader_position on master, _poll_laid under R1), Sublime moves it
    first (`act`): the rows go lines under the read."""
    real = view.viewport_position

    def position():
        if sys._getframe(1).f_code.co_name in ("reader_position",
                                               "_poll_laid"):
            del view.viewport_position
            act()
        return real()
    view.viewport_position = position


for wc in (False, True):
    @row("CP-5 %s" % ("the clone" if wc else "the tab"))
    def _():
        v, view, other = fresh_scene(wc)
        target = other if wc else view
        s0 = state(v, target)
        notes_read_hook(target, lambda: snap_now(target))
        CLOCK[0] += 0.12
        v.poll()
        sublime.drain()
        s1 = state(v, target)
        check("CP-5 %s: rows lines at the notes' read -> the note dropped "
              "whole (position and anchor kept)"
              % ("the clone" if wc else "the tab"),
              (s1["pos"], s1["anchor"]) == (s0["pos"], s0["anchor"]),
              "%r -> %r" % (s0, s1))


# ============================================================ CP-6, CP-6b
@row("CP-6")
def _():
    v, view, _ = fresh_scene(False)
    p = v.tab_place
    layout = v.layout
    snap_now(view)
    tick(v, 1)
    p.step_page(1)                       # PgDn
    sublime.drain()
    pgdn = (p.last_anchor, layout.anchor_from(p.last_position[1]), view.y)
    p.goto(600)
    sublime.drain()
    goto = (p.last_anchor, layout.anchor_from(p.last_position[1]), view.y)
    clamp = max(0.0, view.layout_extent()[1] - view.viewport_extent()[1])
    print("  CP-6 PgDn (stored, of the destination, y) %r\n"
          "  CP-6 goto 600 %r; the lines' clamp %r" % (pgdn, goto, clamp))
    check("CP-6 lines on, PgDn: last_anchor is the destination's (page %d)"
          % (TAB_PAGE + 1), pgdn[0] == pgdn[1]
          and pgdn[0][0] + 1 == TAB_PAGE + 1, "%r" % (pgdn,))
    check("CP-6 ... and the goto: last_anchor is page 600's",
          goto[0] == goto[1] and goto[0][0] + 1 == 600, "%r" % (goto,))
    # CP-6b, a pin of X-LINES-KEY: the write was clamped to the lines'
    # extent less the viewport; the rows come back with the view there,
    # and that is read as true: the clamp's page, key and bar naming it.
    view.lines = False
    tick(v, 6)
    s = state(v, view)
    print("  CP-6b rows back, rest %r" % (s,))
    check("CP-6b PIN the goto clamped to the lines' extent less the "
          "viewport (%.0f)" % clamp, goto[2] == clamp, "%r" % (goto[2],))
    check("CP-6b PIN rows back: the tab rests on the clamp's page (20), "
          "key and bar naming it",
          s["visible"] == 20 and s["key"] == 20 and s["bar"] == 20,
          "%r" % (s,))


# =================================================================== CP-8
for wc in (False, True):
    for sticky in (False, True):
        @row("CP-8 %s sticky=%s" % (label(wc), sticky))
        def _():
            b, window, after, k, bar = enable_scene(wc, "inside", sticky,
                                                    False)
            want = ([448, 960] if sticky else [7, 14])[:len(b)]
            check("CP-8 PIN no reload, %s sticky=%s: Sublime's place stands "
                  "(%s), keys and bar name it"
                  % (label(wc), sticky, " / ".join(map(str, want))),
                  window["keys"] == b and after == want and k == after
                  and bar == after[0],
                  "window %r, %r, keys %r, bar %r" % (window, after, k, bar))


# =========================================================== MEMO (A1 tab)
def stack_names(depth=12):
    names = []
    frame = sys._getframe(2)
    while frame is not None and len(names) < depth:
        names.append(frame.f_code.co_name)
        frame = frame.f_back
    return names


def later_read(names):
    """A read of the poll's after the notes': the bar, the wanted pages."""
    return names[0] != "_poll_laid" and (
        "update_status" in names or "sync_wanted" in names
        or "read_visible" in names or "clone_range" in names)


@row("MEMO")
def _():
    # The snap at a later read of the same poll (read_visible, the bar):
    # its readers that store or show take the notes' read (M).
    v, view, _ = fresh_scene(False)
    s0 = state(v, view)
    real = view.viewport_position

    def position():
        if later_read(stack_names()):
            del view.viewport_position
            snap_now(view)
        return real()
    view.viewport_position = position
    CLOCK[0] += 0.12
    v.poll()
    sublime.drain()
    s1 = state(v, view)
    print("  MEMO before %r after the poll %r" % (s0, s1))
    check("MEMO the snap at a later read of the poll: key, document's page, "
          "bar and shown page 400",
          [s1[k] for k in ("key", "last", "bar", "visible")]
          == [TAB_PAGE] * 4, "%r -> %r" % (s0, s1))


@row("MEMO A1")
def _():
    # A1: the snap between the notes' rows test and read_visible.
    v, view, _ = fresh_scene(False)
    place = v.tab_place
    real = V.Place.read_visible
    fired = []

    def hooked(self):
        if self is place and not fired:
            fired.append(True)
            snap_now(view)
        return real(self)
    V.Place.read_visible = hooked
    try:
        tick(v, 1)
    finally:
        V.Place.read_visible = real
    s1 = state(v, view)
    tick(v, 2)
    s2 = state(v, view)
    print("  MEMO A1 after the poll %r, two lines ticks later %r" % (s1, s2))
    check("MEMO A1 the snap inside one poll: key, document's page and bar "
          "400, and after two more lines ticks",
          [s1[k] for k in ("key", "last", "bar")] == [TAB_PAGE] * 3
          and [s2[k] for k in ("key", "last", "bar")] == [TAB_PAGE] * 3,
          "%r, %r" % (s1, s2))


@row("MEMO-CLONE")
def _():
    # A clone's rows go lines between the notes and read_visible (NO-CLONE3
    # F2's shape): its after-tests there are fresh.
    v, view, other = fresh_scene(True)
    s0 = state(v, other)
    flipped = []

    def flip():
        flipped.append(True)
        snap_now(other)
    real = other.viewport_position

    def position():
        if not flipped and later_read(stack_names()):
            del other.viewport_position
            flip()
        return real()
    other.viewport_position = position
    real_tt = other.text_to_layout

    def text_to_layout(point):
        # clone_range reads rows, not the viewport: the snap at its first
        # row read too.
        if not flipped and later_read(stack_names()):
            flip()
        return real_tt(point)
    other.text_to_layout = text_to_layout
    CLOCK[0] += 0.12
    v.poll()
    sublime.drain()
    s1 = state(v, other)
    print("  MEMO-CLONE flipped %s, before %r after the poll %r"
          % (bool(flipped), s0, s1))
    check("MEMO-CLONE a clone's rows lines after the notes: its key and "
          "shown page 900", flipped and s1["key"] == CLONE_PAGE
          and s1["visible"] == CLONE_PAGE, "%r -> %r" % (s0, s1))


@row("MEMO-CLONE A1c")
def _():
    v, view, other = fresh_scene(True)
    place = v.place(other)
    real = V.Place.read_visible
    fired = []

    def hooked(self):
        if self is place and not fired:
            fired.append(True)
            snap_now(other)
        return real(self)
    V.Place.read_visible = hooked
    try:
        tick(v, 1)
    finally:
        V.Place.read_visible = real
    s1 = state(v, other)
    tick(v, 2)
    s2 = state(v, other)
    print("  MEMO-CLONE A1c after the poll %r, two lines ticks later %r"
          % (s1, s2))
    check("MEMO-CLONE A1c the snap inside one poll: the clone's key 900, "
          "and after two more lines ticks",
          s1["key"] == CLONE_PAGE and s2["key"] == CLONE_PAGE,
          "%r, %r" % (s1, s2))


# =========================================================== X-MEMO-MOVE
# Declared (class 3, the reload-place design's 8; the coordinator's call
# under his severity rule): a move of ours on the UI thread that lands
# between the poll's notes read and its sync_wanted leaves read_visible's
# memo read on the page the notes read, for one tick: the bar, the page
# key, the document's page and the shown range name the old page while
# the anchor is the move's; the next tick (<= 120 ms) heals it. Master
# re-read the viewport there. A PIN of today's one-tick behaviour (the
# review's race_probe), not a pass row.
for name, act, dest in (("PgDn", lambda v, p: p.step_page(1), TAB_PAGE + 1),
                        ("goto 600", lambda v, p: p.goto(600), 600)):
    @row("X-MEMO-MOVE %s" % name)
    def _():
        v, view, _ = fresh_scene(False)
        p = v.tab_place
        fired = []
        real = view.layout_extent

        def extent():
            # the poll's extent read, after its notes: the move runs on
            # another thread meanwhile (the UI thread's).
            if not fired and sys._getframe(1).f_code.co_name == "_poll_laid":
                fired.append(True)
                mover = threading.Thread(target=act, args=(v, p))
                mover.start()
                mover.join()
            return real()
        view.layout_extent = extent
        CLOCK[0] += 0.12
        v.poll()
        sublime.drain()
        s1 = state(v, view)
        del view.layout_extent
        tick(v, 1)
        s2 = state(v, view)
        print("  X-MEMO-MOVE %s: after the poll %r, the next tick %r"
              % (name, s1, s2))
        check("X-MEMO-MOVE PIN %s inside the poll: for one tick the key, bar, "
              "document's page and shown page name %d, the anchor %d; the "
              "next tick all %d" % (name, TAB_PAGE, dest, dest),
              fired and s1["anchor"] == dest
              and [s1[k] for k in ("key", "bar", "last", "visible")]
              == [TAB_PAGE] * 4
              and [s2[k] for k in ("key", "bar", "last", "visible",
                                   "anchor")] == [dest] * 5,
              "%r, %r" % (s1, s2))


# ================================================================== CP-15
@row("CP-15")
def _():
    # A pin of R1's cost on the UI thread (F5): each fresh rows test reads
    # the last line's row (_line_top) once.
    count = [0]
    real_top = V._line_top

    def counted(view, line):
        count[0] += 1
        return real_top(view, line)

    def measure(act):
        clear()
        v, view, _ = fresh_scene(False)
        count[0] = 0
        V._line_top = counted
        try:
            act(v, view)
        finally:
            V._line_top = real_top
        return count[0]

    def one_tick(v, view):
        wheel(view, 500.0)
        CLOCK[0] += 0.12
        v.poll()
    costs = dict(
        pgdn=measure(lambda v, view: v.tab_place.step_page(1)),
        zoom=measure(lambda v, view: v.set_zoom(1.25)),
        redraw=measure(lambda v, view: (wheel(view, 30000.0),
                                        v._redraw_window())),
        poll=measure(one_tick))
    print("  CP-15 rows tests: %r" % (costs,))
    check("CP-15 PIN the tab's rows tests: PgDn <= 8, zoom <= 10, a wheel's "
          "redraw <= 2, a poll <= 1", costs["pgdn"] <= 8 and costs["zoom"] <= 10
          and costs["redraw"] <= 2 and costs["poll"] <= 1, "%r" % (costs,))


clear()
print()
print("snap_probe: %d failing" % len(FAIL))
for name in FAIL:
    print("  FAIL", name)
sys.exit(1 if FAIL else 0)

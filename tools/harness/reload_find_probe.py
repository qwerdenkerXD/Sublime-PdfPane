"""D1b (design round 2 with its spec check's edits): after a reload, F3
goes on from the old match's place -- past it when its page is unchanged
(SAME), from that page's first match when it changed (CHANGED; shift+F3:
its last), from the first page when the page is gone (shift+F3: the last);
on a long document, until the index reaches the next match, it may answer
out of order and says "(skipped N pages that were not indexed yet)" (his
decision (b) to A2, 2026-11-24: no wait). The Viewer-level rows F-*; the
session's own rules are tests/test_pdftext.py's TestTheWalkAfterAReload.

The real core/viewer.py, findui.py, matches.py and pdfpane.py on
find_line_probe's reload scene (matches_probe's fake Sublime, a
GeometryBackend whose `needles` and `n` swapped between reloads are a
rebuild; a page's hits are equal across versions exactly when its count
is -- the real-Hit list compare is U3d's). F3 and shift+F3 go through
findui.act; line_is_true after every step. The search's start page is put
where master's walk (no place) answers differently, so each behaviour row
fails with the place reverted. Guards (F-escape-before, F-escape-after,
F-new-query, F-no-cursor) pin what stays.

Every row runs RUNS times (3: stateful rows, the house rule).

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && PYTHONDONTWRITEBYTECODE=1 python3 reload_find_probe.py [ROW ...]
"""
import os
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
ONLY_ROWS = set(sys.argv[1:])
sys.argv = sys.argv[:1]
import sublime
import find_line_probe as FL
from find_line_probe import (check, settle, pump, field, at_row, clone_of,
                             reload_scene, walked, key_of, invariant, MP, F,
                             P, V, R)
from PdfPane.core import pdftext

RUNS = int(os.environ.get("RELOAD_FIND_RUNS", "3"))
ROWS = []
LINE = "PdfPane: 'needle' -- "

# 0-based page -> needles: p.2, p.8 twice, p.9, p.11 of 14. The start page
# p.10: master's F3 from it answers p.11, its shift+F3 p.9 -- never the
# place's answer below.
V1 = {1: 1, 7: 2, 8: 1, 10: 1}
N1 = 14
START = 10


def with_(needles, changes):
    """A version of `needles`: {page: count} changed, a count 0 removed."""
    out = dict(needles)
    out.update(changes)
    return dict((p, n) for p, n in out.items() if n)


def row(name):
    def register(function):
        ROWS.append((name, function))
        return function
    return register


def scene(needles=V1, n_pages=N1, start=START):
    """A tab whose search will start on page `start` (1-based)."""
    s = reload_scene(needles, n_pages)
    s.v.tab_place.goto(start, remember=False)
    return s


def answered(s):
    return (not F._state(s.window).queue
            and not F._state(s.window).drain_armed
            and s.v._pending_step is None)


def press(s, verb="next", timeout=30):
    """F3 ("next") or shift+F3 ("prev") as findui sends it; the key after."""
    F.act(s.window, verb)
    settle(s.v, lambda: answered(s), timeout)
    return key_of(s.view)


def at(page, i, n=None):
    """The current-match line for 1-based page and match."""
    return LINE + "page %d, match %d%s on that page" % (
        page, i, "" if n is None else " of %d" % n)


def land(s, page, i, verb="next"):
    """Walked from the start page to (page, i), 1-based, over the complete
    index (so no step answers out of order)."""
    walked(s)
    settle(s.v, lambda: s.v.index_state == "complete", 60)
    for _ in range(12):
        if s.v.search.cursor == (page - 1, i - 1):
            return True
        press(s, verb)
    check("landed on page %d, match %d" % (page, i), False,
          repr((s.v.search.cursor, key_of(s.view))))
    return False


def reload_as(s, needles=None, n_pages=None, wait=True):
    """A rebuild: the backend's next version, then the Viewer's reload."""
    if needles is not None:
        s.backend.needles = dict(needles)
    if n_pages is not None:
        s.backend.n = n_pages
    s.v.reload()
    if wait:
        settle(s.v, lambda: s.v.disk[0] != "reloading"
               and s.v.index_state == "complete", 30)


def expect(label, s, line):
    got = key_of(s.view)
    check(label, got == line, "got %r, wanted %r" % (got, line))
    invariant(label, s.v)


def reload_then(label, versions, start=START, n_pages=N1,
                land_at=(8, 1), land_verb="next", presses=()):
    """The common row: land, reload as `versions` ((needles, n) each), then
    each (verb, wanted line) pressed in turn; a fresh scene per call."""
    s = scene(versions[0][0], n_pages, start)
    try:
        if not land(s, land_at[0], land_at[1], land_verb):
            return
        for needles, n in versions[1:]:
            reload_as(s, needles, n)
        check("%s: the line gone after the reload, no cursor" % label,
              key_of(s.view) == "" and s.v.search.cursor is None,
              repr((key_of(s.view), s.v.search.cursor)))
        for k, (verb, wanted) in enumerate(presses):
            press(s, verb)
            expect("%s: %s #%d" % (label, verb, k + 1), s, wanted)
    finally:
        s.close()


# ----------------------------------------------------------------------

@row("F-same")
def _():
    """Case 1: the same bytes again: F3 goes past the old match, shift+F3
    before it. Master: p.11 / p.9 from the start page."""
    reload_then("F-same F3", [(V1, N1), (V1, N1)],
                presses=[("next", at(8, 2, 2))])
    reload_then("F-same shift+F3", [(V1, N1), (V1, N1)],
                presses=[("prev", at(2, 1, 1))])


@row("F-fixed")
def _():
    """Case 3: p.8's old match removed, one left: F3 p.8's first."""
    reload_then("F-fixed", [(V1, N1), (with_(V1, {7: 1}), N1)],
                presses=[("next", at(8, 1, 1))])


@row("F-fixed2")
def _():
    """A1: at p.8 match 2 of 4, two fixed: F3 p.8 match 1 of 2 (round 1's
    ordinal mapping answered 2 of 2, a skip)."""
    v1 = with_(V1, {7: 4})
    reload_then("F-fixed2", [(v1, N1), (with_(V1, {7: 2}), N1)],
                land_at=(8, 2), presses=[("next", at(8, 1, 2))])


@row("F-added")
def _():
    """Case 4: p.8 gained a match after the old one: F3 p.8 match 1 of 3
    (the old match again, X-D1B-REPEAT), then 2 of 3."""
    reload_then("F-added", [(V1, N1), (with_(V1, {7: 3}), N1)],
                presses=[("next", at(8, 1, 3)), ("next", at(8, 2, 3))])


@row("F-fewer")
def _():
    """Case 5: at p.8 match 2 of 2, one left: F3 and shift+F3 both p.8's
    one match."""
    for verb in ("next", "prev"):
        reload_then("F-fewer %s" % verb,
                    [(V1, N1), (with_(V1, {7: 1}), N1)], land_at=(8, 2),
                    presses=[(verb, at(8, 1, 1))])


@row("F-none-here")
def _():
    """Case 6: no match on p.8 now: F3 the next page with one (p.9),
    shift+F3 the previous (p.2)."""
    v2 = with_(V1, {7: 0})
    reload_then("F-none-here F3", [(V1, N1), (v2, N1)],
                presses=[("next", at(9, 1, 1))])
    reload_then("F-none-here shift+F3", [(V1, N1), (v2, N1)],
                presses=[("prev", at(2, 1, 1))])


@row("F-gone")
def _():
    """Case 7 (spec check finding 3): start p.3, at p.8; the new version
    has 5 pages, needles on p.1 and p.5 (twice): F3 p.1's (master, and the
    last page as the place: p.5's first), shift+F3 p.5's last (master:
    p.1's)."""
    v2 = {0: 1, 4: 2}
    reload_then("F-gone F3", [(V1, N1), (v2, 5)], start=3,
                presses=[("next", at(1, 1, 1))])
    reload_then("F-gone shift+F3", [(V1, N1), (v2, 5)], start=3,
                presses=[("prev", at(5, 2, 2))])


@row("F-nomatch")
def _():
    """Case 8: the query matches nothing now: "no match"; the place stays,
    so a reload bringing the matches back goes on from it (master: p.11)."""
    s = scene()
    try:
        if not land(s, 8, 1):
            return
        reload_as(s, {})
        line = press(s, "next")
        check("F-nomatch: no match", "no match for 'needle'" in line,
              repr(line))
        invariant("F-nomatch", s.v)
        reload_as(s, V1)
        press(s, "next")
        expect("F-nomatch: the matches back, from the place", s,
               at(8, 2, 2))
    finally:
        s.close()


def parked_scene(needles):
    """H-reload's gated-XML shape: a needle on every one of 20 pages, p.8
    twice; XML of p.9 on gated. Start p.1, walked to p.8 match 2 of 2, a
    forward step parked on p.9's XML. Master lands on p.1 after a reload."""
    s = scene(needles, 20, 1)
    gate = threading.Event()
    real_stext = s.backend.stext

    def stext(path, pages, form="json", *a, **k):
        if form == "xml" and min(pages) >= 9 and not gate.is_set():
            gate.wait(20)
        return real_stext(path, pages, form, *a, **k)
    s.backend.stext = stext
    return s, gate


@row("F-park")
def _():
    """Case 9: a step parked across the reload walks from the place: SAME
    -> the next needle after p.8's second (p.9), CHANGED (p.8 now three)
    -> p.8's first. Master: p.1 both."""
    every = dict((p, 1) for p in range(20))
    every[7] = 2
    for arm, version, wanted in (("same", every, at(9, 1, 1)),
                                 ("changed", with_(every, {7: 3}),
                                  at(8, 1, 3))):
        s, gate = parked_scene(every)
        try:
            if not land(s, 8, 2):
                continue
            s.v.step_search(1, s.v.tab_place)
            parked = settle(s.v, lambda: s.v._pending_step is not None
                            and "searching" in key_of(s.view), 5)
            check("F-park-%s: a step parked on p.9's XML" % arm, parked,
                  repr((s.v._pending_step, key_of(s.view))))
            reload_as(s, version, wait=False)
            gate.set()
            ok = True
            for _ in range(300):
                sublime.drain()
                MP.kick(s.v)
                ok = invariant("F-park-%s, a drain" % arm, s.v) and ok
                if s.v._pending_step is None and s.v.disk[0] != "reloading" \
                        and FL.CURRENT.match(key_of(s.view)):
                    break
                pump(s.v, 0.02)
            expect("F-park-%s: the parked step's landing" % arm, s, wanted)
        finally:
            gate.set()
            s.close()


@row("F-twice")
def _():
    """Case 10: two reloads, no landing between (p.8 changed in version 2,
    back in version 3): SAME against version 1 -> p.8 match 2 of 2."""
    reload_then("F-twice", [(V1, N1), (with_(V1, {7: 3}), N1), (V1, N1)],
                presses=[("next", at(8, 2, 2))])


@row("F-failed-good")
def _():
    """Case 12: a reload whose geometry read fails, then a good one: F3
    during the failure says the failed line; after the good one, from the
    place."""
    s = scene()
    real = s.backend.geometry

    def failing(*a, **k):
        raise R.RendererError("the reload fails on purpose")
    try:
        if not land(s, 8, 1):
            return
        s.backend.geometry = failing
        s.v.reload()
        settle(s.v, lambda: s.v.disk[0] != "reloading", 20)
        line = press(s, "next")
        check("F-failed-good: F3 after the failed reload says it",
              s.v.search.cursor is None and not FL.CURRENT.match(line),
              repr((s.v.disk, line)))
        invariant("F-failed-good failed", s.v)
        s.backend.geometry = real
        reload_as(s)
        press(s, "next")
        expect("F-failed-good: after the good reload, from the place", s,
               at(8, 2, 2))
    finally:
        s.close()


@row("F-list-putback")
def _():
    """Cases 13, R5: after the reload Find All on the same query (the
    session and its place kept), a row previewed (the cursor its), Escape
    in the list puts back no match: F3 from the place."""
    s = scene()
    try:
        if not land(s, 8, 1):
            return
        reload_as(s)
        s.find_all()
        lst = s.lst()
        s.focus(s.panel())
        at_row(s, 0)
        check("F-list-putback: the preview set the cursor",
              s.v.search.cursor == (lst.rows[0].page, lst.rows[0].ordinal),
              repr(s.v.search.cursor))
        lst.escape()
        sublime.drain()
        check("F-list-putback: Escape put back no match",
              s.v.search.cursor is None, repr(s.v.search.cursor))
        s.focus(s.view)
        press(s, "next")
        expect("F-list-putback: F3 from the place", s, at(8, 2, 2))
    finally:
        s.close()


@row("F-clone")
def _():
    """Case 14: F3 in a clone after the reload walks from the place and is
    revealed in the clone (2.6b)."""
    s = scene()
    clone = None
    try:
        if not land(s, 8, 1):
            return
        clone = clone_of(s.window, s.view, group=1)
        place = s.v.place(clone)
        place.goto(1, remember=False)
        reload_as(s)
        clone_y, tab_y = clone.viewport_position()[1], \
            s.view.viewport_position()[1]
        s.focus(clone)
        press(s, "next")
        expect("F-clone: from the place", s, at(8, 2, 2))
        check("F-clone: revealed in the clone, the tab not moved",
              clone.viewport_position()[1] != clone_y
              and s.view.viewport_position()[1] == tab_y,
              repr((clone_y, clone.viewport_position(), tab_y,
                    s.view.viewport_position())))
    finally:
        if clone is not None:
            s.window.remove(clone)
        s.close()


@row("F-index-first")
def _():
    """S2 / R4: 200 pages, the start page in chunk 0 (p.10), the old match
    in chunk 1 (p.100), the reader scrolled to chunk 2 (p.150) before the
    reload; F3 at once, parked across it: the first index chunk read after
    the reload is chunk 1, the one the walk waits on (master: chunk 0)."""
    s = scene({99: 2, 149: 1}, 200, 10)
    try:
        if not land(s, 100, 1):
            return
        settle(s.v, lambda: s.v.index_state == "complete", 30)
        s.v.tab_place.goto(150, remember=False)
        del s.backend.reads[:]
        reload_as(s, wait=False)
        F.act(s.window, "next")
        settle(s.v, lambda: s.v.disk[0] != "reloading"
               and answered(s) and s.v.index_state == "complete", 30)
        chunks = [(a, b) for form, a, b in s.backend.reads if form == "json"]
        check("F-index-first: chunk 1 read first", chunks[:1] == [(64, 127)],
              repr(chunks))
        expect("F-index-first: the landing", s, at(100, 2, 2))
    finally:
        s.close()


def wrap_arm(label, needles, land_at, verb, wanted, after, at_once):
    """X-D1B-WRAP pinned (his (b)): 200 pages, each index chunk slow; F3
    after a reload answers from P's own chunk, out of order, with the
    true note; once the index is complete the presses come back over P."""
    s = scene(needles, 200, 1)
    s.backend.delay = 0.25
    try:
        if not land(s, land_at[0], land_at[1], verb):
            return
        settle(s.v, lambda: s.v.index_state == "complete", 60)
        P_ = s.v.search.cursor[0]
        reload_as(s, wait=False)
        if not at_once:
            settle(s.v, lambda: s.v.disk[0] != "reloading", 20)
        F.act(s.window, verb)
        settle(s.v, lambda: answered(s) and s.v.disk[0] != "reloading"
               and s.v.search.cursor is not None, 30)
        session = s.v.search
        hit = session.cursor[0]
        d = 1 if verb == "next" else -1
        n = session.n_pages
        walk = [(P_ + d * k) % n for k in range(1, n)]
        between = walk[:walk.index(hit)] if hit in walk else []
        unread = len([p for p in between if p not in session.indexed])
        expect("%s: the answer" % label, s, wanted)
        check("%s: N is the unread pages passed" % label,
              "(skipped %d pages that were not indexed yet)" % unread
              in key_of(s.view), repr((unread, key_of(s.view))))
        settle(s.v, lambda: s.v.index_state == "complete", 60)
        for k, line in enumerate(after):
            press(s, verb)
            expect("%s: then #%d" % (label, k + 1), s, line)
    finally:
        s.close()


@row("F-wrap")
def _():
    """X-D1B-WRAP: forward needles p.70, p.100 (2), p.170: at p.100 match 2
    of 2, reload, F3 -> p.70 with "(skipped 136 pages ...)", then p.100's
    two, then p.170. Backward (p.30, p.100 (2), p.120) from match 1 of 2 ->
    p.120 with the note, then p.100's two, then p.30. Pressed at once (a
    step parked across the reload) and after the landing. Red on a wait
    for the index (a change of his (b)) and with the place reverted."""
    note = "  (skipped 136 pages that were not indexed yet)"
    for when, at_once in (("at once", True), ("landed", False)):
        wrap_arm("F-wrap forward, %s" % when, {69: 1, 99: 2, 169: 1},
                 (100, 2), "next", at(70, 1, 1) + note,
                 [at(100, 1, 2), at(100, 2, 2), at(170, 1, 1)], at_once)
        wrap_arm("F-wrap backward, %s" % when, {29: 1, 99: 2, 119: 1},
                 (100, 1), "prev", at(120, 1, 1) + note,
                 [at(100, 2, 2), at(100, 1, 2), at(30, 1, 1)], at_once)


# -- guards: green on every revert of the place, by design --------------

def escaped(s):
    """Escape in the tab (pdf_pane_find_clear): the search gone."""
    P.PdfPaneFindClearCommand(s.view).run(None)
    sublime.drain()


@row("F-escape-before")
def _():
    """Case 16: Escape before the reload: no session; F3 finds the field's
    query again from the reader's page (p.8): its first match."""
    s = scene()
    try:
        if not land(s, 8, 1):
            return
        escaped(s)
        reload_as(s)
        press(s, "next")
        expect("F-escape-before", s, at(8, 1, 2))
    finally:
        s.close()


@row("F-escape-after")
def _():
    """Case 17, R5 (spec check finding 8): Escape AFTER the reload: the
    place goes with the session -- F3 finds the field's query from the
    reader's page (p.8's first, not the place's next); Find All Under
    after the reload: a new search from page 1 (p.2's)."""
    s = scene()
    try:
        if not land(s, 8, 1):
            return
        reload_as(s)
        escaped(s)
        check("F-escape-after: no session", s.v.search is None,
              repr(s.v.search))
        press(s, "next")
        expect("F-escape-after: F3", s, at(8, 1, 2))
    finally:
        s.close()
    s = scene()
    try:
        if not land(s, 8, 1):
            return
        reload_as(s)
        press(s, "first")
        expect("F-escape-after: Find All Under", s, at(2, 1, 1))
    finally:
        s.close()


@row("F-new-query")
def _():
    """Case 18: a toggle after the reload (case sensitivity): a new session
    from the reader's page (p.8's first match)."""
    s = scene()
    try:
        if not land(s, 8, 1):
            return
        reload_as(s)
        F._state(s.window).options = pdftext.Flags(case=True)
        press(s, "next")
        check("F-new-query: a new session", s.v.search.flags.case,
              repr(s.v.search.flags))
        expect("F-new-query", s, at(8, 1, 2))
    finally:
        F._state(s.window).options = pdftext.PLAIN
        s.close()


@row("F-no-cursor")
def _():
    """Case 19: no current match at the reload (a list's put-back to no
    match before it, no place held): F3 from the start page (p.11)."""
    s = scene()
    try:
        if not land(s, 8, 1):
            return
        s.find_all()
        lst = s.lst()
        s.v.preview_put_back(lst.token, s.v.search, None)
        lst.retire(destroy=True)
        reload_as(s)
        s.focus(s.view)
        press(s, "next")
        expect("F-no-cursor", s, at(11, 1, 1))
    finally:
        s.close()


def run():
    rows = [(name, function) for name, function in ROWS
            if not ONLY_ROWS or name in ONLY_ROWS]
    for attempt in range(RUNS):
        print("== run %d" % (attempt + 1))
        for name, function in rows:
            try:
                function()
            except Exception as e:
                import traceback
                traceback.print_exc()
                check("%s raised" % name, False, repr(e))
    MP.run([])                          # the summary, TMP removed, exit


if __name__ == "__main__":
    run()

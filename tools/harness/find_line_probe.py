"""The stale find line (stale-find design, 'Round 2 -- build spec' with the
spec check's amendments, R2.4's headless rows): the find key `pdfpane_find`
says the search's current match with the count, in listing's form ("match K
of M (page N)", "... of at least M so far", "page N, match i of n on that page;
at least F in all so far"), its K and M checked against the fixture's needles,
derived from the session's cursor by Viewer._set_cursor and only there; a
progress line stands only while a step is pending; an event line expires
after FIND_STATUS_MS unless something was written since; no transient copy
of a search's line but the prompt's for a key the reader cannot see; and a
new Viewer starts with no find line. Rows H-word, H-unread, H-move, H-top,
H-clone, H-esc, H-copy, H-prompt, H-toggle, H-early, H-timer, H-expire,
H-live, H-reload, H-index-reload, H-index-short, H-follow-note, H-list-new,
H-list-pending, H-preview, H-nonlive, H-heir, H-carried, H-subplus,
H-strict (the invariant's vacuity controls). H-stuck
is savenet_probe's STUCK_ERASED rows, unchanged. `find_line_probe.py H-word
H-move` runs those rows.

The invariant line_is_true(viewer) is checked after every step, on every
live place:
  (i)   a current-match line names cursor page + 1 (and ordinal + 1 and the
        session's n for that page where its form says them), and its K, M
        and "at least" are true against the fixture's own needles
        (_count_wrong);
  (ii)  no find line says "this page" or "here";
  (iii) a progress line stands only while a step is pending;
  (iv)  a current-match line stands only while a search and its cursor do.

The real core/viewer.py, findui.py, matches.py and pdfpane.py, on
matches_probe's fake Sublime (its window, PDF tabs, panel and keymap, as
the find-all rig measured them) -- the same fakes the attack's probes
(stale-find/atk-probes) reproduced F1 and F2 on. Unreal here: pixels; a
clone's own width (a Split View clone lays out as the tab).

Every row runs RUNS times (3: stateful rows, the house rule).

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && PYTHONDONTWRITEBYTECODE=1 python3 find_line_probe.py [ROW ...]
"""
import os
import re
import sys
import threading
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
ONLY_ROWS = set(sys.argv[1:])
sys.argv = sys.argv[:1]                 # matches_probe reads its own rows
import sublime
import matches_probe as MP
from matches_probe import (check, settle, pump, field, at_row, unwrap,
                           clone_of, done_closing, Scene, FakeBackend, Box,
                           GeometryBackend)
from buffer_view import BAR, BufferView
import PdfPane.core.viewer as V
import PdfPane.core.findui as F
import PdfPane.core.pdfpane as P
from PdfPane.core import pdftext
from PdfPane.core import renderer as R

KEY = V.FIND_STATUS_KEY
RUNS = int(os.environ.get("FIND_LINE_RUNS", "3"))
ROWS = []

# The current-match line in every form listing.count_words says (count design
# rev 2, section 2; COUNT_FORM "short" or "long"), and the unread-page form:
#   'q' -- match K of [at least ]M[ on the pages that could be read][ so far]
#          (page P)                         -- short
#          ; page P, I of N on that page    -- long
#   'q' -- page P, match I of N on that page; [at least ]F in all[...]
#   'q' -- page P, match I on that page     -- a page not read yet
# CURRENT.match(text) answers one object for all of them: group("page"),
# group("i") and group("n") where the form says them, group("k"), ("m"),
# ("least"), ("rd") where it counts. Moved to listing's forms after the
# count's attack (surfaces F4): the old regex matched none of the new line,
# so (i) and (iv) were blind to it.
_K_FORM = re.compile(
    r"^PdfPane: (?P<q>'.*') -- match (?P<k>[\d,]+) of (?P<least>at least )?"
    r"(?P<m>[\d,]+)(?P<rd> on the pages that could be read)?"
    r"(?P<sofar> so far)?(?: \(page (?P<page>\d+)\)|; page (?P<lpage>\d+), "
    r"(?P<li>\d+) of (?P<ln>\d+) on that page)")
_NO_K_FORM = re.compile(
    r"^PdfPane: (?P<q>'.*') -- page (?P<page>\d+), match (?P<i>\d+)"
    r"(?: of (?P<n>\d+))? on (?:that|this) page"
    r"(?:; (?P<least>at least )?(?P<f>[\d,]+) in all(?P<rd> on the pages "
    r"that could be read)?(?P<sofar> so far)?)?")


class _Current:
    """CURRENT: one match() over every form of the current-match line."""

    class Match:
        def __init__(self, m, counted):
            self._m, self.counted = m, counted

        def group(self, name):
            d = self._m.groupdict()
            if name == "page":
                return d.get("page") or d.get("lpage")
            if name == "i":
                return d.get("i") or d.get("li")
            if name == "n":
                return d.get("n") or d.get("ln")
            return d.get(name)

    def match(self, text):
        m = _K_FORM.match(text or "")
        if m:
            return self.Match(m, True)
        m = _NO_K_FORM.match(text or "")
        return self.Match(m, False) if m else None


CURRENT = _Current()


def only_match(page):
    """The line of a search whose one match is on `page` (1-based), every
    page known: in listing's form, whichever COUNT_FORM is."""
    from PdfPane.core import listing
    return "PdfPane: 'needle' -- " + listing.count_words(
        pdftext.Tally(1, 1, 1, False, False), page - 1, 0, 1)


def names(text, page):
    """Is `text` a current-match line naming `page` (1-based)?"""
    match = CURRENT.match(text)
    return match is not None and int(match.group("page")) == page
PROGRESS = ("PdfPane: searching", "could not be read together",
            "searching the rest", "search stopped at page")


def row(name):
    def register(function):
        ROWS.append((name, function))
        return function
    return register


def key_of(view):
    return unwrap(view)._st.get(KEY) or ""


def line_is_true(v):
    """(ok, detail): the invariant on every live place of `v`."""
    session = v.search
    cursor = session.cursor if session is not None else None
    for place in v.live_places():
        text = key_of(place.view)
        if not text:
            continue
        match = CURRENT.match(text)
        rest = text.replace(match.group("q"), "", 1) if match else text
        if re.search(r"\bthis page\b|\bhere\b", rest):
            return False, "(ii) %r" % text
        if any(mark in text for mark in PROGRESS) \
                and v._pending_step is None:
            return False, "(iii) %r with nothing pending" % text
        if match:
            if cursor is None:
                return False, "(iv) %r with cursor None" % text
            page = int(match.group("page"))
            if page != cursor[0] + 1:
                return False, "(i) %r names page %d, cursor %s" % (
                    text, page, cursor)
            if match.group("i") is not None \
                    and int(match.group("i")) != cursor[1] + 1:
                return False, "(i) %r names match %s, cursor %s" % (
                    text, match.group("i"), cursor)
            hits = session.resolved.get(cursor[0])
            if hits and match.group("n") is not None \
                    and int(match.group("n")) != len(hits):
                return False, "(i) %r: n is not %d" % (text, len(hits))
            wrong = _count_wrong(v, match, cursor)
            if wrong:
                return False, wrong
    return True, repr([key_of(p.view) for p in v.live_places()])


def _number(text):
    return int(text.replace(",", ""))


def _count_wrong(v, match, cursor):
    """K and M against the fixture's own needles (FakeBackend.needles:
    page -> how many times it says "needle"), independent of the session:
    K = the matches on the pages before the cursor's + its ordinal + 1; a
    total M (no "at least") = all of them on the pages that could be read;
    an "at least" never more. None when true, or when the backend has no
    needles or the search is not a plain "needle" (attack surfaces F4's
    oracle)."""
    needles = getattr(v.backend, "needles", None)
    session = v.search
    if needles is None or session.query != "needle" or session.flags.regex:
        return None
    n = v.n_pages()
    unreadable = set(v.unreadable_pages) | set(session.failed)
    truth = {p: c for p, c in needles.items()
             if 0 <= p < n and p not in unreadable}
    total = sum(truth.values())
    if match.counted:
        k = _number(match.group("k"))
        want_k = sum(c for p, c in truth.items() if p < cursor[0]) \
            + cursor[1] + 1
        if k != want_k:
            return "(K) %r: K is not %d (cursor %s)" % (
                match._m.string, want_k, cursor)
        m = _number(match.group("m"))
        if not match.group("least") and m != total:
            return "(M) %r: M is not %d" % (match._m.string, total)
        if match.group("least") and m > total:
            return "(M) %r: at least %d > %d" % (match._m.string, m, total)
    elif match.group("f") is not None:
        f = _number(match.group("f"))
        if (match.group("least") and f > total) or (
                not match.group("least") and f != total):
            return "(F) %r: %d against %d" % (match._m.string, f, total)
    return None


def invariant(label, v):
    ok, detail = line_is_true(v)
    check("%s: line_is_true" % label, ok, detail)
    return ok


def fire_timers():
    """The delayed timers fired once each (FIND_STATUS_MS's among them),
    then what they queued."""
    sublime.drain_delayed()
    sublime.drain()


def walked(s, query="needle"):
    """The find field's query walked to its first match, as F3/Enter does
    (findui.act 'next' -> _perform -> start_search, step_search)."""
    field(s.window, query)
    F.act(s.window, "next")
    settle(s.v, lambda: not F._state(s.window).queue
           and not F._state(s.window).drain_armed, 5)
    settle(s.v, lambda: s.v._pending_step is None
           and s.v.search is not None and s.v.search.cursor is not None, 20)


def search_lines():
    """The transient messages that carry a search's line."""
    return [m for m in BAR.messages
            if m and (CURRENT.match(m) or "no match for" in m
                      or any(mark in m for mark in PROGRESS))]


# ----------------------------------------------------------------------

@row("H-word")
def _():
    """Routes 1, 2: a hit on p.15 says the count's line naming page 15
    (listing.count_words: "match 1 of 1 (page 15)" in the short form).
    Revert: the old format string ("on this page")."""
    s = Scene(needles={14: 1}, n_pages=40, press=False)
    try:
        walked(s)
        check("H-word the key", key_of(s.view) == only_match(15),
              repr(key_of(s.view)))
        invariant("H-word", s.v)
    finally:
        s.close()


@row("H-unread")
def _():
    """Route 2b: a live follow onto a page the session has not read says
    "page N, match k on that page" (review 3's construction, R3-2b).
    Revert: 9580's old string."""
    s = Scene(needles={1: 1, 3: 1, 5: 3, 8: 1})
    try:
        lst = s.lst()
        target = [r for r in lst.rows if r.page == 5][1]
        s.v.search.resolved.pop(5, None)      # not read by this session
        s.focus(s.panel())
        at_row(s, lst.rows.index(target))
        invariant("H-unread the preview", s.v)
        line = s.v.follow_hit(s.v.tab_place, lst.token, target,
                              lst.identity.query)
        check("H-unread the follow's line, on the key and returned",
              line == key_of(s.view) ==
              "PdfPane: 'needle' -- page 6, match 2 on that page",
              repr((line, key_of(s.view))))
        invariant("H-unread", s.v)
    finally:
        s.close()


@row("H-move")
def _():
    """Routes 3, 4: after a hit, no move touches the line, and it stays
    true: goto, PageDown, Back, Forward, a link, the outline, a forward
    search's reveal, a scroll. Revert: the old wording -- (ii) fails at
    the first move (and at the hit)."""
    s = Scene(needles={14: 1}, n_pages=60, press=False)
    try:
        walked(s)
        v, place = s.v, s.v.tab_place
        line = key_of(s.view)
        invariant("H-move at the hit", v)
        v.links_by_page[place.current_page()] = [
            types.SimpleNamespace(target=44, uri=None)]
        moves = (
            ("goto 40", lambda: place.goto(40)),
            ("PageDown x3", lambda: place.step_page(3)),
            ("Back", place.go_back),
            ("Forward", place.go_forward),
            ("a link", lambda: v._follow_link(place.current_page(), 0,
                                              place)),
            ("the outline", lambda: (place.push_history(
                place.reader_anchor()), place.goto(30, remember=False))),
            ("a forward search's reveal",
             lambda: v.reveal_rect(49, (0.0, 400.0, 50.0, 412.0))),
            ("a scroll", lambda: place.scroll_by(900.0)),
        )
        for name, move in moves:
            if name == "a link":
                v.links_by_page[place.current_page()] = [
                    types.SimpleNamespace(target=44, uri=None)]
            before = place.current_page()
            move()
            settle(v, lambda: False, 0.05)
            check("H-move %s: the key unchanged" % name,
                  key_of(s.view) == line,
                  "%r (page %d -> %d)" % (key_of(s.view), before + 1,
                                           place.current_page() + 1))
            invariant("H-move %s (now page %d)"
                      % (name, place.current_page() + 1), v)
    finally:
        s.close()


@row("H-top")
def _():
    """Route 1b: a match whose chrome + y is less than a third of the
    viewport (the fake's hits sit at their page's top, as a heading at 80 %
    did on the rig): at the hit the place's current page is N-1, and the
    line is true; the same for a step in a clone. Revert: the old wording
    ((ii) fails at the hit)."""
    s = Scene(needles={14: 1, 20: 1}, n_pages=40, press=False)
    clone = None
    try:
        walked(s)
        v = s.v
        check("H-top the tab at the hit: current page is not the match's",
              v.tab_place.current_page() != v.search.cursor[0],
              "current %d, cursor %s" % (v.tab_place.current_page() + 1,
                                         v.search.cursor))
        invariant("H-top the tab at the hit", v)
        clone = clone_of(s.window, s.view, group=1)
        place = v.place(clone)
        check("H-top a clone has its place", place is not None, "")
        v.step_search(1, place)
        settle(v, lambda: v._pending_step is None, 5)
        check("H-top the clone at its hit: current page is not the match's",
              place.current_page() != v.search.cursor[0]
              and v.search.cursor[0] == 20,
              "current %d, cursor %s" % (place.current_page() + 1,
                                         v.search.cursor))
        invariant("H-top the clone at the hit", v)
    finally:
        if clone is not None:
            s.window.remove(clone)
        s.close()


@row("H-clone")
def _():
    """Routes 11, 12: tab + clone place; a step in the clone; the tab moved
    to p.40: the line true on both. Revert: the old wording."""
    s = Scene(needles={14: 1}, n_pages=60, press=False)
    clone = None
    try:
        clone = clone_of(s.window, s.view, group=1)
        v = s.v
        place = v.place(clone)
        field(s.window, "needle")
        v.start_search("needle", place=place)
        settle(v, lambda: v._pending_step is None
               and v.search.cursor is not None, 20)
        v.tab_place.goto(40)
        settle(v, lambda: False, 0.05)
        check("H-clone the line on both views",
              key_of(s.view) == key_of(clone) == only_match(15),
              repr((key_of(s.view), key_of(clone))))
        invariant("H-clone", v)
    finally:
        if clone is not None:
            s.window.remove(clone)
        s.close()


@row("H-esc")
def _():
    """Route 6: a hit from the panel (findui._perform), then Escape -- in
    the panel (hide_panel cancel) and in the tab (pdf_pane_find_clear):
    the key gone, and no transient copy of the line was ever posted.
    Revert: the _perform copy put back."""
    for how in ("the panel", "the tab"):
        s = Scene(needles={14: 1}, n_pages=40, press=False)
        try:
            BAR.clear()
            walked(s)
            line = key_of(s.view)
            if how == "the panel":
                s.window.panel = "find"
                F._panel_closing(s.window, {"cancel": True})
            else:
                P.PdfPaneFindClearCommand(s.view).run(None)
            sublime.drain()
            check("H-esc in %s: the key gone, no copy posted" % how,
                  line and key_of(s.view) == "" and search_lines() == []
                  and not BAR.reads(line, s.view),
                  repr((line, key_of(s.view), BAR.messages)))
            invariant("H-esc in %s" % how, s.v)
        finally:
            s.close()


@row("H-copy")
def _():
    """Route 23: F3 through findui (act 'next') posts no search line; the
    key holds it; with a landing's note set, the note IS posted. Revert:
    the copy put back."""
    s = Scene(needles={1: 1, 5: 2}, n_pages=12, press=False)
    try:
        BAR.clear()
        walked(s)
        F.act(s.window, "next")
        settle(s.v, lambda: s.v._pending_step is None, 5)
        check("H-copy no search line posted, the key holds it",
              search_lines() == [] and BAR.reads(key_of(s.view), s.view)
              and CURRENT.match(key_of(s.view)),
              repr((BAR.messages, key_of(s.view))))
        note = "PdfPane: a planted landing note"
        F._state(s.window).note = note
        F.act(s.window, "next")
        settle(s.v, lambda: s.v._pending_step is None, 5)
        check("H-copy a landing's note is posted", note in
              BAR.messages and search_lines() == [], repr(BAR.messages))
        invariant("H-copy", s.v)
    finally:
        s.close()


def prompt_scene(needles=None, n_pages=40):
    """A Scene whose tab uses the fallback prompt: findui.Prompt on the
    window, opened on the tab through the real show_input_panel route."""
    s = Scene(needles=needles or {14: 1, 20: 2}, n_pages=n_pages,
              press=False)
    prompt = F.Prompt(s.window)
    prompt.open(s.view, s.v, "needle", typing=True)
    s.window.focus_view(s.view)
    return s, prompt


def other_view(s):
    """A view of another buffer, brought to the front by a click (RM-away:
    the prompt stays open, and window.active_view() is that view)."""
    other = BufferView()
    s.window.add(other)
    s.window.focus_view(other)
    return other


@row("H-prompt")
def _():
    """Routes 23, 23b: the prompt's walk, enter, typing, the toggle's
    re-search, done -- with the PDF in front no copy (the key shows it);
    with another view in front a copy of the line the step returned
    (_post_if_key_unseen, RM-away). Reverts: one copy put back (PDF in
    front); the helper's condition inverted (both)."""
    def presses(prompt, s):
        return (                        # enter first: walk needs a search
            ("enter", lambda: prompt.step(True)),
            ("walk (F3)", lambda: prompt.walk(s.view, s.v)),
            ("typing", lambda: (prompt.typed("needle"), fire_timers())),
            ("the toggle's re-search", lambda: prompt.toggle("case")),
            ("done", lambda: prompt.done("needle")),
        )
    for front in ("the PDF", "another view"):
        s, prompt = prompt_scene()
        other = None
        try:
            if front == "another view":
                other = other_view(s)
            for name, press in presses(prompt, s):
                if not prompt.open_panel:
                    prompt.open(s.view, s.v, "needle", typing=True)
                if front == "another view":
                    s.window.focus_view(other)
                else:
                    s.window.focus_view(s.view)
                del BAR.messages[:]
                press()
                settle(s.v, lambda: s.v._pending_step is None, 5)
                copies = search_lines()
                if front == "the PDF":
                    check("H-prompt %s, the PDF in front: no copy, the key "
                          "holds the line" % name, copies == []
                          and key_of(s.view) != "",
                          repr((BAR.messages, key_of(s.view))))
                else:
                    check("H-prompt %s, another view in front: the copy "
                          "posted" % name, len(copies) >= 1,
                          repr(BAR.messages))
                invariant("H-prompt %s, %s in front" % (name, front), s.v)
        finally:
            if other is not None:
                s.window.remove(other)
            s.close()


@row("H-toggle")
def _():
    """F10: the prompt's toggle with a query, the PDF in front: the last
    message is the mode line, not the re-search's copy. Revert: the 2484
    copy put back."""
    s, prompt = prompt_scene()
    try:
        walked(s)
        del BAR.messages[:]
        prompt.toggle("case")
        settle(s.v, lambda: s.v._pending_step is None, 5)
        check("H-toggle the mode line stays the last message",
              BAR.messages[-1:] == ["PdfPane: case sensitivity ON"],
              repr(BAR.messages))
        F._state(s.window).options = pdftext.PLAIN
    finally:
        s.close()


@row("H-early")
def _():
    """start_search's two early answers on the key, as event lines: nothing
    loaded, and a backend without structured text. Revert: the plain
    return (visible nowhere once the copy is gone)."""
    s = Scene(press=False)
    try:
        layout, s.v.layout = s.v.layout, None
        line = s.v.start_search("needle")
        check("H-early nothing loaded: on the key",
              line == "PdfPane: nothing loaded"
              and BAR.reads(line, s.view)
              and key_of(s.view) == line, repr(key_of(s.view)))
        s.v.layout = layout
        fire_timers()
        s.backend.supports_stext = False
        line = s.v.start_search("needle")
        check("H-early no structured text: on the key",
              "cannot locate text" in line and key_of(s.view) == line,
              repr(key_of(s.view)))
        fire_timers()
        check("H-early and it goes after FIND_STATUS_MS",
              key_of(s.view) == "", repr(key_of(s.view)))
    finally:
        s.close()


@row("H-timer")
def _():
    """Route 8: an event line (ctrl+h's), then a walk line before its timer
    fires: the walk line stands. Revert: no gen bump in
    _set_search_status."""
    s = Scene(needles={14: 1}, n_pages=40, press=False)
    try:
        s.v.set_find_status("PdfPane: this is a reader; nothing to replace")
        walked(s)
        line = key_of(s.view)
        fire_timers()
        check("H-timer the walk line stands after the event's timer",
              CURRENT.match(line) and key_of(s.view) == line,
              repr((line, key_of(s.view))))
        invariant("H-timer", s.v)
    finally:
        s.close()


@row("H-expire")
def _():
    """Route 9: a walk line, an event line over it; the event's timer: no
    find line (no restore). Revert: clear_find_status says the search's
    line again."""
    s = Scene(needles={14: 1}, n_pages=40, press=False)
    try:
        walked(s)
        s.v.set_find_status("PdfPane: this is a reader; nothing to replace")
        fire_timers()
        check("H-expire no find line after the event's timer",
              key_of(s.view) == "", repr(key_of(s.view)))
        invariant("H-expire", s.v)
    finally:
        s.close()


@row("H-live")
def _():
    """F6: a Viewer closed with an event timer queued, and a new Viewer on
    the view with its own line: the old timer leaves that line alone
    (attack A2's construction). Revert: no _live() in clear_find_status."""
    window = MP.FakeWindow()
    backend = FakeBackend({1: 2, 3: 1})
    view, old = MP.fake_tab(window, 12, backend, name="h-live.pdf")
    new = None
    try:
        old.set_find_status("PdfPane: this is a reader; nothing to replace")
        old.close()
        new = V.Viewer(view, old.path, backend)
        V.VIEWERS[view.id()] = new
        new.layout = old.layout
        new._claim(os.stat(new.path))   # its own claim, as a load's
        new._set_search_status("PdfPane: the new Viewer's line")
        fire_timers()
        check("H-live the new Viewer's line stands",
              key_of(view) == "PdfPane: the new Viewer's line",
              repr(key_of(view)))
    finally:
        done_closing(old, *([new] if new is not None else []))
        window.remove(view)


def reload_scene(needles, n_pages):
    s = Scene(needles=needles, n_pages=n_pages, press=False)
    backend = GeometryBackend(needles, n_pages)
    s.v.backend = s.backend = backend
    return s


@row("H-reload")
def _():
    """Routes 10, 10b: a hit, then a reload: the key gone, (iv) holds. A
    step parked across the reload (sfm-park's shape: a walk waiting for an
    unread page's XML): its progress line said again by _resume_step, then
    the walk's answer; (iii) at every drain. Revert: no _set_cursor(None)
    in _drop_text."""
    s = reload_scene({14: 1}, 40)
    try:
        walked(s)
        s.v.reload()
        check("H-reload the key gone at the reload's start",
              key_of(s.view) == "" and s.v.search.cursor is None,
              repr((key_of(s.view), s.v.search.cursor)))
        invariant("H-reload at the start", s.v)
        settle(s.v, lambda: s.v.disk[0] != "reloading"
               and s.v.index_state == "complete", 20)
        invariant("H-reload after it", s.v)
    finally:
        s.close()
    needles = dict((p, 1) for p in range(20))
    s = reload_scene(needles, 20)
    gate = threading.Event()
    real_stext = s.backend.stext

    def stext(path, pages, form="json", *a, **k):
        if form == "xml" and min(pages) >= 9 and not gate.is_set():
            gate.wait(20)
        return real_stext(path, pages, form, *a, **k)
    s.backend.stext = stext
    try:
        walked(s)
        for _ in range(7):
            s.v.step_search(1, s.v.tab_place)
            settle(s.v, lambda: s.v._pending_step is None, 5)
        s.v.step_search(1, s.v.tab_place)
        parked = settle(s.v, lambda: s.v._pending_step is not None
                        and "searching" in key_of(s.view), 5)
        check("H-reload a step parked on an unread page",
              parked, repr((s.v._pending_step, key_of(s.view))))
        said = []
        real_say = s.v._set_search_status
        s.v._set_search_status = lambda text: said.append(
            (text, s.v._pending_step)) or real_say(text)
        s.v.reload()
        gate.set()
        ok = True
        for _ in range(200):
            sublime.drain()
            MP.kick(s.v)
            ok = invariant("H-reload parked, a drain", s.v) and ok
            if s.v._pending_step is None and CURRENT.match(key_of(s.view)):
                break
            pump(s.v, 0.02)
        check("H-reload parked: the progress line said again, then the "
              "walk's answer", any("searching" in text and pending
                                   is not None for text, pending in said)
              and CURRENT.match(key_of(s.view) or "") is not None
              and s.v._pending_step is None, repr((said, key_of(s.view))))
    finally:
        gate.set()
        s.close()


@row("H-index-reload")
def _():
    """Route 10 with no search (review RV-2): the index fails ("could not
    index the text"), then a reload whose index succeeds: the old
    version's line is gone. Revert: no erase in _drop_text when there is
    no search."""
    class FailingIndex(GeometryBackend):
        fail = True

        def stext(self, path, pages, form="json", *a, **k):
            if form == "json" and self.fail:
                raise RuntimeError("boom")
            return GeometryBackend.stext(self, path, pages, form, *a, **k)
    needles = {1: 2, 3: 1, 5: 3, 8: 1}
    s = Scene(needles=needles, n_pages=12, press=False)
    s.v.backend = s.backend = FailingIndex(needles, 12)
    try:
        s.v.index_state = "absent"
        s.v._begin_index()
        settle(s.v, lambda: s.v.index_state == "failed", 10)
        pump(s.v, 0.1)
        before = key_of(s.view)
        s.backend.fail = False
        s.v.reload()
        settle(s.v, lambda: s.v.disk[0] != "reloading"
               and s.v.index_state == "complete", 20)
        pump(s.v, 0.1)
        # Triage 094 (a): the line says what to do, and the check below
        # that it is true. Revert: _deliver_index's line without it.
        check("H-index-reload the failed index's line names its remedy",
              before == "PdfPane: could not index the text (boom) -- "
              "PdfPane: Reload indexes again", repr(before))
        check("H-index-reload the failed index's line gone after a good "
              "reload", "could not index the text" in before
              and s.v.search is None and key_of(s.view) == "",
              repr((before, key_of(s.view), s.v.index_state)))
        invariant("H-index-reload", s.v)
    finally:
        s.close()


@row("H-index-short")
def _():
    """H-index-reload's twin for the index's other failure: a chunk that
    comes back short (one page fewer than asked) says "text index came
    back short for pages 1-12 -- PdfPane: Reload indexes again", and a
    reload whose index succeeds takes the line down: the remedy is true.
    Revert: _deliver_index's short line without INDEX_AGAIN."""
    class ShortIndex(GeometryBackend):
        short = True

        def stext(self, path, pages, form="json", *a, **k):
            if form == "json" and self.short:
                pages = pages[:-1]
            return GeometryBackend.stext(self, path, pages, form, *a, **k)
    needles = {1: 2, 3: 1, 5: 3, 8: 1}
    s = Scene(needles=needles, n_pages=12, press=False)
    s.v.backend = s.backend = ShortIndex(needles, 12)
    try:
        s.v.index_state = "absent"
        s.v._begin_index()
        settle(s.v, lambda: s.v.index_state == "failed", 10)
        pump(s.v, 0.1)
        before = key_of(s.view)
        s.backend.short = False
        s.v.reload()
        settle(s.v, lambda: s.v.disk[0] != "reloading"
               and s.v.index_state == "complete", 20)
        pump(s.v, 0.1)
        check("H-index-short the short index's line names its remedy",
              before == "PdfPane: text index came back short for pages "
              "1-12 -- PdfPane: Reload indexes again", repr(before))
        check("H-index-short and a good reload indexes again, the line gone",
              s.v.index_state == "complete" and key_of(s.view) == "",
              repr((before, key_of(s.view), s.v.index_state)))
        invariant("H-index-short", s.v)
    finally:
        s.close()


@row("H-follow-note")
def _():
    """Visible change 12 (review RV-1): the walk's skipped-pages count left
    on the session, then a live row followed: the follow's line carries no
    "(skipped N pages ...)". Revert: follow_hit passes
    session.unread_passed."""
    s = Scene(press=False)
    try:
        walked(s)
        s.v.search.unread_passed = 3        # as a last advance leaves it
        s.find_all()
        lst = s.lst()
        line = s.v.follow_hit(s.v.tab_place, lst.token, lst.rows[3],
                              lst.identity.query)
        check("H-follow-note no skipped note on a follow",
              CURRENT.match(line or "") and "skipped" not in line
              and line == key_of(s.view), repr(line))
        invariant("H-follow-note", s.v)
    finally:
        s.close()


@row("H-list-new")
def _():
    """Route 19 (attack F1, atk_probe3's scene): the index complete for
    'hay', the field 'needle', Find All, every timer run: no progress line
    with nothing pending. Revert: no re-derive in list_open."""
    s = Scene(press=False)
    try:
        field(s.window, "hay")
        F.act(s.window, "next")
        settle(s.v, lambda: s.v.index_state == "complete"
               and s.v._pending_step is None, 20)
        field(s.window, "needle")
        s.find_all()
        pump(s.v, 0.3)
        fire_timers()
        check("H-list-new no 'searching' line once the list is up",
              s.finished() and "searching" not in key_of(s.view)
              and s.v._pending_step is None,
              repr((key_of(s.view), s.v._pending_step)))
        invariant("H-list-new", s.v)
    finally:
        field(s.window, "needle")
        s.close()


@row("H-list-pending")
def _():
    """Route 22: a step pending (F3 waiting for an unread page), then Find
    All on the same query: the key is the cursor's line. Revert: no
    re-derive in list_open."""
    needles = dict((p, 1) for p in range(20))
    s = Scene(needles=needles, n_pages=20, press=False)
    gate = threading.Event()
    real_stext = s.backend.stext

    def stext(path, pages, form="json", *a, **k):
        if form == "xml" and min(pages) >= 9 and not gate.is_set():
            gate.wait(20)
        return real_stext(path, pages, form, *a, **k)
    s.backend.stext = stext
    try:
        walked(s)
        for _ in range(7):
            s.v.step_search(1, s.v.tab_place)
            settle(s.v, lambda: s.v._pending_step is None, 5)
        cursor = s.v.search.cursor
        s.v.step_search(1, s.v.tab_place)
        parked = settle(s.v, lambda: s.v._pending_step is not None
                        and "searching" in key_of(s.view), 5)
        F.act(s.window, "all")
        settle(s.v, lambda: not F._state(s.window).queue
               and not F._state(s.window).drain_armed, 5)
        check("H-list-pending the cursor's line replaces 'searching'",
              parked and s.v._pending_step is None
              and s.v.search.cursor == cursor
              and names(key_of(s.view), cursor[0] + 1),
              repr((parked, cursor, key_of(s.view))))
        invariant("H-list-pending", s.v)
    finally:
        gate.set()
        s.close()


@row("H-preview")
def _():
    """Routes 20, 21 (attack F2, atk_probe4's scene): walk to p.2, Find All
    (the live search), the list's caret to rows 2, 4, 1: the line follows
    it; Escape in the list puts back the walk's match and its line; a
    put-back to no match erases it. Revert: preview_hit /
    preview_put_back assigning the cursor directly."""
    s = Scene(press=False)
    try:
        walked(s)
        walk_cursor, walk_line = s.v.search.cursor, key_of(s.view)
        s.find_all()
        lst = s.lst()
        s.focus(s.panel())
        for index in (2, 4, 1):
            at_row(s, index)
            r = lst.rows[index]
            check("H-preview row %d: the cursor and the line follow it"
                  % index, s.v.search.cursor == (r.page, r.ordinal)
                  and names(key_of(s.view), r.page + 1),
                  repr((s.v.search.cursor,
                                           key_of(s.view))))
            invariant("H-preview row %d" % index, s.v)
        lst.escape()
        sublime.drain()
        check("H-preview Escape in the list: the walk's match and line back",
              s.v.search.cursor == walk_cursor
              and key_of(s.view) == walk_line,
              repr((s.v.search.cursor, key_of(s.view), walk_line)))
        invariant("H-preview after Escape", s.v)
        s.v.preview_put_back(lst.token, s.v.search, None)
        check("H-preview a put-back to no match: no line",
              s.v.search.cursor is None and key_of(s.view) == "",
              repr(key_of(s.view)))
        invariant("H-preview put back to None", s.v)
    finally:
        s.close()


@row("H-nonlive")
def _():
    """Route 16: the search cleared, a row of the list (no longer live)
    followed: its line, gone after FIND_STATUS_MS. Revert:
    _set_search_status in follow_hit's non-live branch."""
    s = Scene()
    try:
        lst = s.lst()
        s.v.clear_search()
        line = s.v.follow_hit(s.v.tab_place, lst.token, lst.rows[0],
                              lst.identity.query)
        check("H-nonlive the follow's line on the key",
              line == key_of(s.view) and "(the list)" in line
              and "the search was cleared" in line, repr(key_of(s.view)))
        invariant("H-nonlive", s.v)
        fire_timers()
        check("H-nonlive gone after FIND_STATUS_MS", key_of(s.view) == "",
              repr(key_of(s.view)))
    finally:
        s.close()


def found_with_clone(s):
    """A hit in the tab, and a clone place of it holding the line too."""
    clone = clone_of(s.window, s.view, group=1)
    s.v.place(clone)
    walked(s)
    return clone


@row("H-heir")
def _():
    """Route 14: a find in the tab, a clone place; the tab closes and the
    clone is adopted by a new Viewer (its start): the clone's key is gone.
    Revert: no birth erase."""
    s = reload_scene({14: 1}, 40)
    clone, heir = None, None
    try:
        clone = found_with_clone(s)
        held = key_of(clone)
        s.v.close()
        s.window.remove(s.view)
        clone.settings().set("pdf_pane", True)
        clone.settings().set("pdf_pane_path", s.v.path)
        heir = V.Viewer(clone, s.v.path, s.backend)
        V.VIEWERS[clone.id()] = heir
        heir.start()
        check("H-heir the clone's line gone at the heir's birth",
              CURRENT.match(held) and key_of(clone) == "",
              repr((held, key_of(clone))))
        settle(heir, lambda: heir.layout is not None, 5)
    finally:
        if heir is not None:
            done_closing(heir)
            V.VIEWERS.pop(clone.id(), None)
        if clone is not None:
            s.window.remove(clone)
        s.close()


@row("H-carried")
def _():
    """Route 15 by the carried start (C-5', SUB+'s route: a reload's boxes
    carried, _start_carried, which returns before _end_old_lines): a view
    whose key holds a line, a new Viewer started carried: the key gone.
    Revert: the birth erase moved into _end_old_lines."""
    s = reload_scene({14: 1}, 40)
    new = None
    try:
        walked(s)
        held = key_of(s.view)
        s.v.close()
        new = V.Viewer(s.view, s.v.path, s.backend)
        V.VIEWERS[s.view.id()] = new
        new.start(carried={"boxes": [[600, 800]] * 40})
        check("H-carried the line gone at a carried start",
              CURRENT.match(held) and new.layout is not None
              and key_of(s.view) == "", repr((held, key_of(s.view))))
    finally:
        if new is not None:
            done_closing(new)
        s.close()


@row("H-subplus")
def _():
    """Route 15 by a load (a re-run whose carry has no boxes: the file is
    read): the old Viewer closed as the old generation lets go, a new one
    on the same view starts: the key gone. Revert: no birth erase."""
    s = reload_scene({14: 1}, 40)
    new = None
    try:
        walked(s)
        held = key_of(s.view)
        s.v.close()
        new = V.Viewer(s.view, s.v.path, s.backend)
        V.VIEWERS[s.view.id()] = new
        new.start()
        check("H-subplus the line gone at the new Viewer's birth",
              CURRENT.match(held) and key_of(s.view) == "",
              repr((held, key_of(s.view))))
        settle(new, lambda: new.layout is not None, 5)
    finally:
        if new is not None:
            done_closing(new)
        s.close()


@row("H-strict")
def _():
    """The invariant can fail (the count's attack, surfaces F4: the old
    CURRENT matched none of the count's line, so line_is_true passed it
    blind). Each planted key must make line_is_true False: a count line with
    no cursor, one naming another page, a wrong K, a wrong total, an "at
    least" over the needles, and the no-K form naming another match. The
    walked line itself must pass."""
    s = Scene(needles={3: 2, 14: 1}, n_pages=20, press=False)
    try:
        walked(s)
        v = s.v
        settle(v, lambda: v.search.cursor == (3, 0), 5)
        ok_walked, detail = line_is_true(v)
        check("H-strict the walked line passes", ok_walked
              and CURRENT.match(key_of(s.view)) is not None, detail)
        planted = [
            ("no cursor", None, "PdfPane: 'needle' -- match 1 of 3 (page 4)"),
            ("another page", (3, 0),
             "PdfPane: 'needle' -- match 1 of 3 (page 15)"),
            ("a wrong K", (3, 0), "PdfPane: 'needle' -- match 2 of 3 "
             "(page 4)"),
            ("a wrong total", (3, 0), "PdfPane: 'needle' -- match 1 of 4 "
             "(page 4)"),
            ("an 'at least' over", (3, 0), "PdfPane: 'needle' -- match 1 "
             "of at least 5 so far (page 4)"),
            ("the long form's ordinal", (3, 0), "PdfPane: 'needle' -- match "
             "1 of 3; page 4, 2 of 2 on that page"),
            ("the no-K form's ordinal", (3, 0), "PdfPane: 'needle' -- page "
             "4, match 2 of 2 on that page; at least 2 in all so far"),
            ("the no-K form's 'at least'", (3, 0), "PdfPane: 'needle' -- "
             "page 4, match 1 of 2 on that page; at least 9 in all so far"),
        ]
        cursor = v.search.cursor
        for label, at, text in planted:
            v.search.cursor = at
            for place in v.live_places():
                place.set_status(KEY, text)
            ok, detail = line_is_true(v)
            check("H-strict %s: line_is_true is False" % label, not ok,
                  "%r -> %s" % (text, detail))
        v.search.cursor = cursor
        v._set_cursor(cursor)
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

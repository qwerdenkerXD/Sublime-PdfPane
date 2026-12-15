"""Putting the view back after Sublime's own find has moved it.

Sublime centres the line it found (docs/PLAN.md, item 1, step 0, item 1),
and under B' that is the find panel's host line: at fit-width a page is
taller than the viewport, so the host is usually off screen and every
landing of the panel's find scrolls away from the page the reader is on.
Clearing the query moves the view too, without any landing (item 2). So
after every event of PdfPane's while the panel is open, the view is put
back where the reader was -- or wherever PdfPane's own search has revealed
a hit since.

What step 0 measured, and what this class holds:

  1. Set at +0 ms, check at +16 ms, and set once more if the check finds it
     lost. At +0 ms alone about half of the sets did not take; waiting 16 or
     50 ms took every time but painted the jump (*"They flicker"*).
  2. Every event of ours restores, not only a landing: the caller calls
     begin() for each.
  3. Per event, never per time window: each begin() takes a new generation,
     and an older event's timers do nothing (round 17f, fixed in 17g).
  4. While a restore is pending, nothing reads the view as the reader's
     position: `target` is what the viewer's poll and every keystroke read
     instead (round 17h). A restore is resolved once a check sees it held.

No `sublime` import: the view is read and written, and the timers set,
through the three callables given, so the rules are tested with a clock
that can be faked (tests/test_viewport.py).
"""

SET_MS = 0
CHECK_MS = 16

# A viewport position is a pair of floats that Sublime may round; half a
# pixel is no visible difference, and a lost set is a whole scroll away.
TOLERANCE = 0.5

# At the document's end a target is clamped to an estimate of the last
# position the view can take, from the extents. The view's real bottom can
# sit a little above it, and a view stopped there has held its target.
#
# Measured 2026-09-23 in a portable 4213 (../PdfPane-Rig, ANSWERS.md): the
# furthest y the view takes IS layout_extent - viewport_extent, to 0.0 px, at
# five zooms and with a horizontal scrollbar present -- the scrollbar costs
# exactly 15 px of viewport_extent()[1], so the extents already account for
# it. The scrollbar reason this comment used to give was wrong.
#
# What is left for the slack is rounding, and extents that moved under a
# target computed before a zoom; neither has been measured, so the 32 stays
# until one of them is. Sideways there is no slack to match this: the
# furthest x is layout - viewport PLUS a constant 17 (viewer.SIDE_SLACK for
# the 17, and where its users are), and an API set past it reads back at it:
# 1631.0 at zoom 2.0 and 2313.0 at 3.5, a 1751 px viewport (dev rig v35,
# docs/PLAN.md v35-F2). Nothing here reads it.
BOTTOM_SLACK = 32.0


class ViewportRestore:
    """One view's pending restore, or none.

    `read()` answers the view's (x, y), `write((x, y))` sets it, and
    `schedule(fn, delay_ms)` runs `fn` later -- sublime.set_timeout in the
    viewer. `failed(target, seen)` is told when the one retry did not hold
    either AND the view is back where Sublime's find had put it: Sublime
    undoing our set, twice. Step 0 never saw that happen, which is why the
    edge-cases step takes it as a sign that the model of Sublime's find has
    stopped being true. A view that is anywhere else was moved by something
    else -- the reader's wheel, a zoom, a reload -- and says nothing about
    Sublime's find (review of step 6, R1). "Where Sublime's find had put it"
    is, vertically, the position it scrolled to, or the same centring on the
    line holding the selection NOW -- a step since may have moved the decoys
    to another page, and Sublime re-shows the selection (review of step 6,
    B3); across, nothing (v35-F2, _undone). `bottom()`, when given, answers
    the last y the view can take, read when a check runs. `current_line()`,
    when given, answers the layout y Sublime's find scrolls to for the line
    holding the selection now -- an inline page's line is page-tall and
    its text sits at the bottom, so the viewer gives the line's BOTTOM
    (Place.host_line_bottom; inline pages, C3) -- or None.
    """

    def __init__(self, read, write, schedule, failed=None, bottom=None,
                 current_line=None):
        self._read = read
        self._write = write
        self._schedule = schedule
        self._bottom = bottom
        self._current_line = current_line
        self.failed = failed
        self.generation = 0
        # The position a pending restore puts back, or None when none is
        # pending. Read, never written, by everything but this class.
        self.target = None
        # Where Sublime's find had put the view, for the pending restore;
        # None for an event of ours that no find of Sublime's moved -- a
        # keystroke, a stray -- whose lost retry is never reported.
        self.displaced = None
        # How far above its found line Sublime's find put the view: its own
        # centring, read off the landing rather than guessed.
        self._centring = None
        # Whether the landing says anything in y at all (_at_an_end).
        self._y_evidence = False

    def begin(self, target, displaced=None, line=None):
        """An event of ours: put the view back at `target`. `displaced` is
        where Sublime's find had put the view, when a landing tells, and
        `line` the layout y of the line it found."""
        self.displaced = None if displaced is None else \
            (float(displaced[0]), float(displaced[1]))
        # A landing at the top or at the document's end says nothing in y:
        # the view stops there whatever asked for it -- Sublime's centring,
        # clamped, or the reader's Home key or a wheel fling -- and a
        # centring read off a clamped position is not Sublime's (review of
        # step 6, round 3). Across, nothing counts at all: see _undone.
        self._y_evidence = displaced is not None \
            and not self._at_an_end(float(displaced[1]))
        self._centring = float(displaced[1]) - float(line) \
            if self._y_evidence and line is not None else None
        self.generation += 1
        generation = self.generation
        self.target = (float(target[0]), float(target[1]))
        self._schedule(lambda: self._set(generation), SET_MS)
        self._schedule(lambda: self._check(generation, False), CHECK_MS)

    def follow(self, target):
        """PdfPane scrolled on purpose while a restore is pending: put back
        THAT. The revealed hit, rather than the view from before the event."""
        if self.target is not None:
            self.target = (float(target[0]), float(target[1]))

    def _set(self, generation):
        if generation == self.generation and self.target is not None:
            self._write(self.target)

    def _check(self, generation, retried):
        if generation != self.generation or self.target is None:
            return                      # a newer event owns the view now
        if self._held():
            self.target = None
            return
        if not retried:
            self._write(self.target)
            self._schedule(lambda: self._check(generation, True), CHECK_MS)
            return
        # Resolved before it is judged: nothing in _undone may leave a stale
        # target behind for reader_position() -- current_line() reads the
        # layout, and can raise (review of step 6, round 4).
        target, self.target = self.target, None
        seen = self._read()
        undone = self._undone(seen, target)
        if self.failed is not None and undone:
            self.failed(target, seen)

    def _undone(self, seen, target):
        """Is the view back where Sublime's find shows it -- Sublime undoing
        our set -- rather than moved there by anything else?"""
        if self.displaced is None:
            return False                # no find of Sublime's moved it
        y = float(seen[1])
        # Across carries no evidence (v35-F2): the find's x is past the
        # furthest x the refolded view holds, and a set to it reads back at
        # the right end -- where the reader's own sideways scroll stops too,
        # and an end says nothing (round 3's rule, across). Where Sublime's
        # own undo would put x is unmeasured.
        if not self._y_evidence or self._held_y(y, target[1]):
            return False
        if abs(y - self.displaced[1]) <= TOLERANCE:
            return True
        line = self._current_line() if self._current_line is not None \
            and self._centring is not None else None
        if line is None:
            return False
        shown = float(line) + self._centring
        # A centring the top or the end would clamp says nothing either: the
        # view stopped there could be the reader's own fling (round 3).
        if self._at_an_end(shown):
            return False
        return abs(y - shown) <= TOLERANCE

    def _at_an_end(self, y):
        """Is `y` at the top, or within BOTTOM_SLACK of the last y the
        view can take (or past either)? Where the view stops whatever asked
        for it."""
        if y <= TOLERANCE:
            return True
        return self._bottom is not None \
            and y >= self._bottom() - BOTTOM_SLACK

    def _held(self):
        seen = self._read()
        x, y = self.target
        if abs(float(seen[0]) - x) > TOLERANCE:
            return False
        return self._held_y(float(seen[1]), y)

    def _held_y(self, seen_y, y):
        if abs(seen_y - y) <= TOLERANCE:
            return True
        if self._bottom is None:
            return False
        # The target clamped with the extents read NOW, not with those the
        # reveal estimated from: a view stopped short of its target, at the
        # bottom, has held it. Otherwise every restore on the last page
        # would read as lost, the edge-cases step's fallback signal. Short
        # of it only: a view BELOW its target was not stopped by the end of
        # the document (review of 2026-09-13, X4).
        bottom = self._bottom()
        return bottom - BOTTOM_SLACK <= seen_y < y

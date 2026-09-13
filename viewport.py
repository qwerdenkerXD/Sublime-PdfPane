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
# sit a little above it -- a horizontal scrollbar, rounding, extents that
# moved with a zoom -- and a view stopped there has held its target. How
# much a little is was never measured: a scrollbar is some 15 px at 100 %,
# so twice that (review of 2026-09-13; docs/VERIFY.md, section 10).
BOTTOM_SLACK = 32.0


class ViewportRestore:
    """One view's pending restore, or none.

    `read()` answers the view's (x, y), `write((x, y))` sets it, and
    `schedule(fn, delay_ms)` runs `fn` later -- sublime.set_timeout in the
    viewer. `failed(target, seen)` is told when the one retry did not hold
    either; step 0 never saw that happen, which is why the self-check of the
    edge-cases step takes it as a sign that the model of Sublime's find has
    stopped being true. `bottom()`, when given, answers the last y the view
    can take, read when a check runs.
    """

    def __init__(self, read, write, schedule, failed=None, bottom=None):
        self._read = read
        self._write = write
        self._schedule = schedule
        self._bottom = bottom
        self.failed = failed
        self.generation = 0
        # The position a pending restore puts back, or None when none is
        # pending. Read, never written, by everything but this class.
        self.target = None

    def begin(self, target):
        """An event of ours: put the view back at `target`."""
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
        target, self.target = self.target, None
        if self.failed is not None:
            self.failed(target, self._read())

    def _held(self):
        seen = self._read()
        x, y = self.target
        if abs(float(seen[0]) - x) > TOLERANCE:
            return False
        if abs(float(seen[1]) - y) <= TOLERANCE:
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
        return bottom - BOTTOM_SLACK <= float(seen[1]) < y

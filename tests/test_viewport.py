"""Tests for viewport.py -- the view put back after Sublime's find moved it.

Each test is one of step 0's four rules (docs/PLAN.md, item 1, step 0,
items 1-4), run on a clock that is advanced by hand and a view whose sets
can be told to go missing, which is what item 1 measured about half of the
+0 ms sets doing.
"""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "core"))

from viewport import BOTTOM_SLACK, CHECK_MS, ViewportRestore


class Clock:
    """sublime.set_timeout, with time advanced by the test."""

    def __init__(self):
        self.now = 0
        self.timers = []                # (due, order, fn)
        self.order = 0

    def schedule(self, fn, delay):
        self.order += 1
        self.timers.append((self.now + delay, self.order, fn))

    def advance(self, ms):
        end = self.now + ms
        for _ in range(1000):           # bounded: a timer may set another
            due = sorted(t for t in self.timers if t[0] <= end)
            if not due:
                break
            timer = due[0]
            self.timers.remove(timer)
            self.now = timer[0]
            timer[2]()
        self.now = end


class View:
    """A viewport. `lose` sets in a row do not take (step 0, item 1)."""

    def __init__(self, position):
        self.position = position
        self.lose = 0
        self.writes = []

    def read(self):
        return self.position

    def write(self, position):
        self.writes.append(position)
        if self.lose:
            self.lose -= 1
            return
        self.position = position


def restore(view, clock, failed=None):
    return ViewportRestore(view.read, view.write, clock.schedule, failed)


class TestSetCheckAndSetOnceMore(unittest.TestCase):
    """Item 1: set at +0 ms, check at +16, set once more if lost."""

    def test_set_at_zero_and_resolved_when_the_check_sees_it_held(self):
        view, clock = View((0.0, 5000.0)), Clock()
        r = restore(view, clock)
        r.begin((0.0, 1200.0))
        self.assertEqual(view.writes, [], "nothing before the tick")
        clock.advance(0)
        self.assertEqual(view.writes, [(0.0, 1200.0)])
        self.assertEqual(r.target, (0.0, 1200.0), "pending until checked")
        clock.advance(CHECK_MS)
        self.assertIsNone(r.target)
        self.assertEqual(view.writes, [(0.0, 1200.0)], "held: no second set")

    def test_a_lost_set_is_set_once_more_at_the_check(self):
        view, clock = View((0.0, 5000.0)), Clock()
        view.lose = 1
        r = restore(view, clock)
        r.begin((0.0, 1200.0))
        clock.advance(CHECK_MS - 1)
        self.assertEqual(view.position, (0.0, 5000.0), "the +0 set was lost")
        clock.advance(1)
        self.assertEqual(view.position, (0.0, 1200.0))
        self.assertEqual(len(view.writes), 2)
        self.assertIsNotNone(r.target, "resolved only once a check sees it")
        clock.advance(CHECK_MS)
        self.assertIsNone(r.target)

    def test_a_retry_that_is_lost_too_is_reported_and_not_retried_again(self):
        view, clock = View((0.0, 5000.0)), Clock()
        view.lose = 5
        told = []
        r = restore(view, clock, lambda target, seen: told.append((target,
                                                                  seen)))
        r.begin((0.0, 1200.0), (0.0, 5000.0))   # where Sublime's find put it
        clock.advance(10 * CHECK_MS)
        self.assertEqual(len(view.writes), 2, "set, and once more")
        self.assertEqual(told, [((0.0, 1200.0), (0.0, 5000.0))])
        self.assertIsNone(r.target)

    def test_a_position_within_half_a_pixel_has_held(self):
        view, clock = View((0.0, 5000.0)), Clock()
        r = restore(view, clock)
        r.begin((0.0, 1200.0))
        clock.advance(0)
        view.position = (0.0, 1200.4)       # Sublime rounding
        clock.advance(CHECK_MS)
        self.assertIsNone(r.target)
        self.assertEqual(len(view.writes), 1)


class TestEveryEventOfOurs(unittest.TestCase):
    """Item 2: every event restores, one after another. The class takes any
    number of begin()s; that each event of the wiring calls it is held by
    tools/harness/findui_probe.py."""

    def test_events_one_after_another_each_restore(self):
        view, clock = View((0.0, 0.0)), Clock()
        r = restore(view, clock)
        for y in (100.0, 200.0, 300.0):
            view.position = (0.0, 9999.0)   # Sublime's scroll to the host
            r.begin((0.0, y))
            clock.advance(2 * CHECK_MS)
            self.assertEqual(view.position, (0.0, y))
            self.assertIsNone(r.target)


class TestPerEventNeverPerTimeWindow(unittest.TestCase):
    """Item 3: an older restore's bookkeeping must not touch a newer one
    (round 17f: it suppressed it; fixed in 17g)."""

    def test_an_older_check_neither_resolves_nor_overwrites_a_newer_one(self):
        view, clock = View((0.0, 5000.0)), Clock()
        r = restore(view, clock)
        r.begin((0.0, 100.0))
        clock.advance(0)
        clock.advance(CHECK_MS - 4)
        view.position = (0.0, 5000.0)       # the next landing scrolls away
        r.begin((0.0, 200.0))
        view.lose = 1                       # and its +0 set is lost
        clock.advance(4)                    # the OLD check comes due
        self.assertEqual(r.target, (0.0, 200.0),
                         "the old event's check resolved the new one")
        self.assertNotIn((0.0, 100.0), view.writes[1:],
                         "the old event set its target again")
        clock.advance(CHECK_MS)             # the new check: set once more
        clock.advance(CHECK_MS)
        self.assertEqual(view.position, (0.0, 200.0))
        self.assertIsNone(r.target)

    def test_an_older_retry_does_not_give_up_on_a_newer_event(self):
        view, clock = View((0.0, 5000.0)), Clock()
        told = []
        r = restore(view, clock, lambda target, seen: told.append(target))
        view.lose = 1
        r.begin((0.0, 100.0))               # its +0 set is lost...
        clock.advance(CHECK_MS)             # ...so the check sets it again
        clock.advance(CHECK_MS - 4)
        view.position = (0.0, 5000.0)       # the next landing scrolls away
        view.lose = 1
        r.begin((0.0, 200.0))               # and its +0 set is lost too
        clock.advance(4)                    # the OLD retry's check comes due
        self.assertEqual(r.target, (0.0, 200.0),
                         "the old event's retry gave up on the new one")
        self.assertEqual(told, [])
        clock.advance(2 * CHECK_MS)
        self.assertEqual(view.position, (0.0, 200.0))
        self.assertIsNone(r.target)


class TestNothingReadsTheViewWhilePending(unittest.TestCase):
    """Item 4: while a restore is pending, its target is where the reader
    is; resolved once a check sees it held (round 17h)."""

    def test_the_target_is_there_until_the_check_and_gone_after(self):
        view, clock = View((0.0, 5000.0)), Clock()
        r = restore(view, clock)
        self.assertIsNone(r.target)
        r.begin((0.0, 1200.0))
        self.assertEqual(r.target, (0.0, 1200.0),
                         "before the +0 set: the view is still displaced")
        clock.advance(CHECK_MS)
        self.assertIsNone(r.target)

    def test_our_own_reveal_while_pending_is_what_is_put_back(self):
        view, clock = View((0.0, 5000.0)), Clock()
        r = restore(view, clock)
        r.begin((0.0, 1200.0))
        clock.advance(0)
        r.follow((0.0, 7000.0))             # act revealed a hit
        view.position = (0.0, 7000.0)
        clock.advance(CHECK_MS)
        self.assertEqual(view.position, (0.0, 7000.0))
        self.assertIsNone(r.target)

    def test_and_follow_starts_nothing_when_none_is_pending(self):
        view, clock = View((0.0, 0.0)), Clock()
        r = restore(view, clock)
        r.follow((0.0, 7000.0))
        self.assertIsNone(r.target)
        clock.advance(10 * CHECK_MS)
        self.assertEqual(view.writes, [])


class StopsShort(View):
    """A view whose last position is a few px above the estimate."""

    def __init__(self, position, stop):
        View.__init__(self, position)
        self.stop = stop

    def write(self, position):
        View.write(self, (position[0], min(position[1], self.stop)))


class TestTheDocumentsEnd(unittest.TestCase):
    """A target clamped at the bottom by an estimate from the extents holds
    where the view really stops -- checked against the extents read at the
    check, so a zoom since the reveal changes nothing (review of
    2026-09-13). Otherwise every restore on the last page is "lost"."""

    def test_the_view_stopping_short_of_the_estimate_has_held(self):
        view, clock, told = StopsShort((0.0, 0.0), 997.0), Clock(), []
        r = ViewportRestore(view.read, view.write, clock.schedule,
                            lambda target, seen: told.append(target),
                            bottom=lambda: 1000.0)
        r.begin((0.0, 1000.0))
        clock.advance(3 * CHECK_MS)
        self.assertIsNone(r.target)
        self.assertEqual(told, [])
        self.assertEqual(len(view.writes), 1, "held: no second set")

    def test_the_bottom_is_the_one_read_at_the_check(self):
        view, clock, told = StopsShort((0.0, 0.0), 997.0), Clock(), []
        bottom = [5000.0]
        r = ViewportRestore(view.read, view.write, clock.schedule,
                            lambda target, seen: told.append(target),
                            bottom=lambda: bottom[0])
        r.begin((0.0, 1400.0))
        bottom[0] = 1000.0                  # a zoom out, since the reveal
        clock.advance(3 * CHECK_MS)
        self.assertEqual(told, [])
        self.assertIsNone(r.target)

    def test_but_a_view_left_elsewhere_is_lost(self):
        view, clock, told = View((0.0, 500.0)), Clock(), []
        view.lose = 5
        r = ViewportRestore(view.read, view.write, clock.schedule,
                            lambda target, seen: told.append(target),
                            bottom=lambda: 1000.0)
        r.begin((0.0, 1000.0), (0.0, 500.0))
        clock.advance(3 * CHECK_MS)
        self.assertEqual(told, [(0.0, 1000.0)])

    def test_nor_does_the_slack_reach_above_the_bottom(self):
        view, clock, told = StopsShort((0.0, 0.0), 1000.0 - 3 * BOTTOM_SLACK), \
            Clock(), []
        r = ViewportRestore(view.read, view.write, clock.schedule,
                            lambda target, seen: told.append(target),
                            bottom=lambda: 1000.0)
        r.begin((0.0, 1000.0), (0.0, 1000.0 - 3 * BOTTOM_SLACK))
        clock.advance(3 * CHECK_MS)
        self.assertEqual(len(told), 1)


class TestNotBelowItsTarget(unittest.TestCase):
    """The slack is for a view the end of the document stopped SHORT of its
    target. One below its target -- a target 20 px above the bottom, the
    view left at the bottom by Sublime's find -- has not held it (review of
    2026-09-13, X4). Lost, so set once more -- and not reported: a landing
    at the document's end carries no evidence in y (review of step 6,
    round 3)."""

    def test_a_view_below_its_target_is_lost(self):
        view, clock, told = View((0.0, 1000.0)), Clock(), []
        view.lose = 5                       # the sets never take
        r = ViewportRestore(view.read, view.write, clock.schedule,
                            lambda target, seen: told.append(target),
                            bottom=lambda: 1000.0)
        r.begin((0.0, 980.0), (0.0, 1000.0))
        clock.advance(3 * CHECK_MS)
        self.assertEqual(len(view.writes), 2, "not held: set once more")
        self.assertEqual(told, [])


class TestOnlySublimeIsASignal(unittest.TestCase):
    """A lost retry is reported only when the view is back where Sublime's
    find had put it -- Sublime undoing our set. Anything else moved it: the
    reader's wheel, a zoom, a reload (review of step 6, R1)."""

    def test_the_view_back_where_the_find_put_it_is_reported(self):
        view, clock, told = View((0.0, 5000.0)), Clock(), []
        view.lose = 5
        r = restore(view, clock, lambda target, seen: told.append(seen))
        r.begin((0.0, 1200.0), (0.0, 5000.0))
        clock.advance(3 * CHECK_MS)
        self.assertEqual(told, [(0.0, 5000.0)])

    def test_a_view_moved_elsewhere_meanwhile_is_not(self):
        view, clock, told = View((0.0, 5000.0)), Clock(), []
        view.lose = 5
        r = restore(view, clock, lambda target, seen: told.append(seen))
        r.begin((0.0, 1200.0), (0.0, 5000.0))
        clock.advance(0)
        view.position = (0.0, 5120.0)       # a wheel notch
        clock.advance(CHECK_MS)             # lost: the retry is written...
        view.position = (0.0, 5240.0)       # ...and another notch
        clock.advance(2 * CHECK_MS)
        self.assertEqual(told, [])
        self.assertIsNone(r.target)

    def test_an_event_no_find_moved_is_never_reported(self):
        view, clock, told = View((0.0, 5000.0)), Clock(), []
        view.lose = 5                       # a keystroke, a stray
        r = restore(view, clock, lambda target, seen: told.append(seen))
        r.begin((0.0, 1200.0))
        clock.advance(3 * CHECK_MS)
        self.assertEqual(told, [])
        self.assertIsNone(r.target)


class TestWhereSublimeShowsTheSelection(unittest.TestCase):
    """"Where Sublime's find had put the view" also means: the same centring
    on the line holding the selection NOW -- a step may have moved the
    decoys to another page since (review of step 6, B3). The centring is
    read off the landing, never guessed. Across, the x it scrolled to is
    no evidence (v35-F2; B4 inverted)."""

    def restore(self, view, clock, told, line):
        return ViewportRestore(view.read, view.write, clock.schedule,
                               lambda target, seen: told.append(seen),
                               current_line=lambda: line[0])

    def test_back_at_the_centring_on_the_current_line_is_reported(self):
        view, clock, told, line = View((0.0, 9000.0)), Clock(), [], [3400.0]
        view.lose = 5
        r = self.restore(view, clock, told, line)
        r.begin((0.0, 1200.0), (0.0, 3000.0), 3400.0)   # 400 above its line
        line[0] = 9400.0                    # the decoys moved to a later page
        clock.advance(3 * CHECK_MS)
        self.assertEqual(told, [(0.0, 9000.0)])

    def test_the_line_is_the_one_read_at_the_check(self):
        view, clock, told, line = View((0.0, 9000.0)), Clock(), [], [3400.0]
        view.lose = 5
        r = self.restore(view, clock, told, line)
        r.begin((0.0, 1200.0), (0.0, 3000.0), 3400.0)
        clock.advance(3 * CHECK_MS)         # the line never moved: 3000 only
        self.assertEqual(told, [])

    def test_across_back_where_the_find_scrolled_is_not_reported(self):
        view, clock, told, line = View((250.0, 1200.0)), Clock(), [], [None]
        view.lose = 5                       # y is where we want it, x is not
        r = self.restore(view, clock, told, line)
        r.begin((0.0, 1200.0), (250.0, 3000.0))
        clock.advance(3 * CHECK_MS)
        self.assertEqual(told, [])
        self.assertIsNone(r.target)

    def test_but_the_readers_own_horizontal_scroll_is_not(self):
        view, clock, told, line = View((250.0, 1200.0)), Clock(), [], [None]
        view.lose = 5
        r = self.restore(view, clock, told, line)
        r.begin((0.0, 1200.0), (250.0, 3000.0))
        clock.advance(0)
        view.position = (400.0, 1200.0)     # zoomed above fit, scrolled across
        clock.advance(CHECK_MS)
        view.position = (550.0, 1200.0)
        clock.advance(2 * CHECK_MS)
        self.assertEqual(told, [])


class TestTheEndsCarryNoEvidenceInY(unittest.TestCase):
    """At the top or the document's end the view stops whatever asked for it
    -- Sublime's centring, clamped, or the reader's Home key or a wheel
    fling -- so a landing there says nothing in y, and neither does a
    centring the ends would clamp (review of step 6, round 3). x carries no
    evidence anywhere (v35-F2)."""

    BOTTOM = 12 * 1100.0 - 800.0

    def restore(self, view, clock, told, line):
        return ViewportRestore(view.read, view.write, clock.schedule,
                               lambda target, seen: told.append(seen),
                               bottom=lambda: self.BOTTOM,
                               current_line=lambda: line[0])

    def test_a_landing_clamped_at_the_top(self):
        view, clock, told, line = View((0.0, 0.0)), Clock(), [], [0.0]
        view.lose = 5                       # the view stays at the top
        r = self.restore(view, clock, told, line)
        r.begin((0.0, 5000.0), (0.0, 0.0), 0.0)
        line[0] = 9 * 1100.0                # the step moved the decoys
        clock.advance(3 * CHECK_MS)
        self.assertEqual(told, [])

    def test_a_landing_clamped_at_the_bottom(self):
        view, clock, told, line = View((0.0, self.BOTTOM)), Clock(), [], \
            [11 * 1100.0]
        view.lose = 5                       # the view stays at the end
        r = self.restore(view, clock, told, line)
        r.begin((0.0, 5000.0), (0.0, self.BOTTOM), 11 * 1100.0)
        line[0] = 3 * 1100.0
        clock.advance(3 * CHECK_MS)
        self.assertEqual(told, [])

    def test_a_wheel_fling_to_the_end(self):
        view, clock, told, line = View((0.0, self.BOTTOM)), Clock(), [], \
            [11 * 1100.0]
        r = self.restore(view, clock, told, line)
        r.begin((0.0, 5000.0), (0.0, self.BOTTOM), 11 * 1100.0)
        clock.advance(0)                    # our set takes: the view at 5000
        view.position = (0.0, self.BOTTOM - 2000.0)     # a fling...
        clock.advance(CHECK_MS)             # lost: the retry fights it
        view.position = (0.0, self.BOTTOM)  # ...that reaches the end
        clock.advance(2 * CHECK_MS)
        self.assertEqual(told, [])

    def test_a_centring_the_end_would_clamp(self):
        view, clock, told, line = View((0.0, self.BOTTOM)), Clock(), [], \
            [4400.0]
        view.lose = 5
        r = self.restore(view, clock, told, line)
        r.begin((0.0, 5000.0), (0.0, 4000.0), 4400.0)  # unclamped: 400 above
        line[0] = 13000.0                   # 400 above it is past the end
        clock.advance(3 * CHECK_MS)
        self.assertEqual(told, [])

    def test_home_after_the_decoys_moved_to_the_first_page(self):
        view, clock, told, line = View((0.0, 3000.0)), Clock(), [], [3400.0]
        r = self.restore(view, clock, told, line)
        r.begin((0.0, 5000.0), (0.0, 3000.0), 3400.0)   # 400 above its line
        line[0] = 400.0                     # the centring on it: exactly 0
        clock.advance(0)                    # our set takes
        view.position = (0.0, 0.0)          # the reader's Home...
        view.lose = 5                       # ...which our retry loses to
        clock.advance(3 * CHECK_MS)
        self.assertEqual(told, [])

    def test_end_with_the_centring_exactly_at_the_bottom(self):
        view, clock, told, line = View((0.0, 3000.0)), Clock(), [], [3400.0]
        r = self.restore(view, clock, told, line)
        r.begin((0.0, 5000.0), (0.0, 3000.0), 3400.0)
        line[0] = self.BOTTOM + 400.0       # the centring on it: the bottom
        clock.advance(0)
        view.position = (0.0, self.BOTTOM)  # the reader's End
        view.lose = 5
        clock.advance(3 * CHECK_MS)
        self.assertEqual(told, [])

    def test_nor_across_a_clamped_landing(self):
        view, clock, told, line = View((250.0, 5000.0)), Clock(), [], [0.0]
        view.lose = 5                       # y where we want it, x is not
        r = self.restore(view, clock, told, line)
        r.begin((0.0, 5000.0), (250.0, 0.0), 0.0)
        clock.advance(3 * CHECK_MS)
        self.assertEqual(told, [])


class ClampsAcross(View):
    """A view that holds no x past the furthest one, as the dev rig read it:
    a set of Sublime's find x read back 1631.0 (v35, zoom 2.0)."""

    FURTHEST = 1631.0

    def write(self, position):
        View.write(self, (min(position[0], self.FURTHEST), position[1]))


class TestAcrossCarriesNoEvidence(unittest.TestCase):
    """v35-F2, on the dev rig's own numbers (run 20261213-194930-f8-4215,
    b8-plant-x.json and B8-BASE): Sublime's find put the view at x 3159.74,
    past the furthest x the refolded view holds, so a set to it reads back
    at the right end -- where the reader's own sideways scroll stops too.
    x says nothing; y still does."""

    FIND = (3159.7412109375, 8964.0)        # the landing, read at once
    TARGET = (788.0, 10506.0)
    LINE = 9430.0
    BOTTOM = 325374.0 - 950.0               # layout - viewport, in y

    def run_planted(self, target, planted):
        """The restore's two checks each find the view at `planted(view)`,
        as the rig's plants set it by the API just before each."""
        view, clock, told = ClampsAcross(self.TARGET), Clock(), []
        r = ViewportRestore(view.read, view.write, clock.schedule,
                            lambda target, seen: told.append(seen),
                            bottom=lambda: self.BOTTOM,
                            current_line=lambda: self.LINE)
        r.begin(target, self.FIND, self.LINE)
        clock.advance(0)                    # our set takes
        view.write(planted(view))
        clock.advance(CHECK_MS)             # lost: the retry
        view.write(planted(view))
        clock.advance(2 * CHECK_MS)
        return r, told

    def test_the_finds_x_planted_back_is_no_signal(self):
        r, told = self.run_planted(
            self.TARGET, lambda view: (self.FIND[0], view.position[1]))
        self.assertEqual(told, [])
        self.assertIsNone(r.target)

    def test_the_finds_y_planted_back_is_the_signal(self):
        r, told = self.run_planted(
            (788.0, 10506.333333333334),
            lambda view: (view.position[0], self.FIND[1]))
        self.assertEqual(told, [(788.0, 8964.0)])

    def test_both_planted_back_is_the_signal(self):
        r, told = self.run_planted(self.TARGET, lambda view: self.FIND)
        self.assertEqual(told, [(ClampsAcross.FURTHEST, 8964.0)])


class TestAFailingCheckLeavesNothingPending(unittest.TestCase):
    """current_line() reads the layout and can raise; the restore is
    resolved before that, so reader_position() never keeps a stale target
    (review of step 6, round 4)."""

    def test_a_raising_current_line_leaves_no_target(self):
        view, clock = View((0.0, 9000.0)), Clock()
        view.lose = 5

        def line():
            raise IndexError("a host page past the layout")
        r = ViewportRestore(view.read, view.write, clock.schedule,
                            lambda target, seen: None, current_line=line)
        r.begin((0.0, 1200.0), (0.0, 3000.0), 3400.0)
        with self.assertRaises(IndexError):
            clock.advance(3 * CHECK_MS)
        self.assertIsNone(r.target)


if __name__ == "__main__":
    unittest.main()

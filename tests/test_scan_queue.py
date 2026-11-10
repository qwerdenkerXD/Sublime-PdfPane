"""Copy > Image's scan, scheduled: core/pictures.py's ScanQueue, the take
rule of design v4.1 10.1 and what a job's end does, headless.

The Viewer holds one queue under its text_cond and feeds it (S4's probe,
tools/harness/picture_scan_probe.py, runs it there with the real viewer);
here the queue is fed by hand, with a clock of the test's own, so each rule
is seen without a thread or a timer. Pages are 0-based, as the Viewer has
them.
"""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "core"))

import pictures                                 # noqa: E402
from layout import next_index_chunk             # noqa: E402
from pictures import ON_SCREEN, IDLE, ScanQueue, Stopped    # noqa: E402

CHUNK = 64          # viewer.INDEX_CHUNK


def scanned(page):
    return pictures.Scanned(page + 1, (0, 0, 612, 792), [], [])


def queue(n_pages, visible, prefetch=2, index="complete", indexed=None):
    """A queue for an n-page document, `visible` (first, last) on screen,
    its window `prefetch` pages either side; the index complete by
    default, or `indexed` the pages delivered so far."""
    q = ScanQueue(CHUNK)
    q.n_pages = n_pages
    show(q, visible, prefetch)
    q.index = index
    if index == "complete":
        q.indexed = set(range(n_pages))
    elif indexed:
        q.indexed = set(indexed)
    return q


def show(q, visible, prefetch=2):
    first, last = visible
    q.on_screen = frozenset(range(first, last + 1))
    window = range(max(0, first - prefetch), min(q.n_pages, last + prefetch + 1))
    q.order = sorted(window, key=lambda p: (p not in q.on_screen, p))


def answer_all(q, job):
    """The job ran to its end and every page has records."""
    return q.answered(job, {page: scanned(page) for page in job.pages})


class TestTheGrain(unittest.TestCase):
    """Row 4.17 (X2, Y1a): the index complete, pgfmanual's 1,321 pages, the
    open at p. 1 and 20 one-page steps: exactly two jobs, the screen job and
    the rest of 1-64; paging on to p. 70, a third job (65-128, idle) at the
    turn whose window first reaches p. 65. A chunk with no wanted page is
    never scanned."""

    def test_two_jobs_for_twenty_steps_then_one_per_chunk_reached(self):
        q = queue(1321, (0, 1))
        jobs = []

        def drain(now):
            while True:
                job = q.take(now, idle=True)
                if job is None or len(jobs) > 100:
                    return
                jobs.append((top, job))
                answer_all(q, job)
        for top in range(0, 21):
            show(q, (top, top + 1))
            drain(0.0)
        self.assertEqual(len(jobs), 2, jobs)
        self.assertTrue(jobs[0][1].screen)
        self.assertEqual(jobs[0][1].pages, [0, 1])
        self.assertEqual(sorted(jobs[1][1].pages), list(range(2, 64)))
        for top in range(21, 70):
            show(q, (top, top + 1))
            drain(0.0)
        self.assertEqual(len(jobs), 3, jobs)
        at, third = jobs[2]
        self.assertEqual(third.kind, IDLE)
        self.assertEqual(sorted(third.pages), list(range(64, 128)))
        self.assertEqual(at + 1 + 2, 64)        # the window's last page
        self.assertFalse(any(page >= 128 for _at, job in jobs
                             for page in job.pages))


class TestTheScreenJob(unittest.TestCase):
    """10.1, Z1: at most one screen job per chunk per index delivery while
    the index builds, once per chunk after; the rest job is never split
    again and puts the pages now on screen first."""

    def test_once_per_delivery_while_building(self):
        q = queue(1321, (0, 1), index="building", indexed=range(64))
        q.deliveries = 1
        first = q.take(0.0, idle=False)
        self.assertTrue(first.screen)
        answer_all(q, first)
        show(q, (2, 3))                         # a turn, same interval
        rest = q.take(0.0, idle=False)
        self.assertFalse(rest.screen)
        self.assertEqual(rest.pages[:2], [2, 3])
        self.assertEqual(sorted(rest.pages), list(range(2, 64)))

    def test_a_turn_during_the_rest_job_gets_no_second_screen_job(self):
        q = queue(1321, (0, 1), index="building", indexed=range(64))
        q.deliveries = 1
        answer_all(q, q.take(0.0, idle=False))
        rest = q.take(0.0, idle=False)
        # it yields after four pages; the index builds
        q.answered(rest, {p: scanned(p) for p in rest.pages[:4]})
        show(q, (20, 21))
        self.assertIsNone(q.take(0.0, idle=False))     # waits (4.26)
        q.index_delivered(range(64, 128))
        again = q.take(0.0, idle=False)
        self.assertTrue(again.screen, again)            # the new interval's
        self.assertEqual(again.pages, [20, 21])
        answer_all(q, again)
        self.assertFalse(q.take(0.0, idle=False).screen)

    def test_once_per_chunk_after_the_index(self):
        q = queue(200, (0, 1))
        answer_all(q, q.take(0.0, idle=True))
        rest = q.take(0.0, idle=True)
        q.answered(rest, {rest.pages[0]: scanned(rest.pages[0])})  # yields
        show(q, (30, 31))
        later = q.take(0.0, idle=True)
        self.assertFalse(later.screen)
        self.assertEqual(later.pages[:2], [30, 31])

    def test_all_or_none_on_screen_is_one_job(self):
        q = queue(2, (0, 1))
        job = q.take(0.0, idle=True)
        self.assertFalse(job.screen)
        self.assertEqual(job.pages, [0, 1])


class TestTheKind(unittest.TestCase):
    """10.1: a job is on-screen when its chunk holds a page on screen, idle
    otherwise, decided at the take; an on-screen one is taken while the
    index builds (ahead of further index chunks), an idle one never."""

    def test_on_screen_while_building_idle_only_after(self):
        q = queue(300, (62, 63), index="building",
                  indexed=range(128))
        q.deliveries = 2
        job = q.take(0.0, idle=False)
        self.assertEqual(job.kind, ON_SCREEN)
        answer_all(q, job)
        while True:
            job = q.take(0.0, idle=False)
            if job is None:
                break
            self.assertEqual(job.kind, ON_SCREEN)
            self.assertTrue(all(p < 64 for p in job.pages))
            answer_all(q, job)
        idle = q.take(0.0, idle=True)
        self.assertEqual(idle.kind, IDLE)
        self.assertEqual(sorted(idle.pages), list(range(64, 128)))


class TestEligible(unittest.TestCase):
    """10.1's eligible pages: delivered by the index (or the index failed),
    not failed by the render (row 4.25), not scanned, FAILED or in flight,
    past their retry time."""

    def test_only_what_the_index_delivered(self):
        # The view on chunk 1, which the index has not delivered yet.
        q = queue(200, (70, 71), index="building", indexed=range(64))
        self.assertIsNone(q.take(0.0, idle=False))
        self.assertIsNone(q.take(0.0, idle=True))
        q.index_delivered(range(64, 128))
        self.assertEqual(q.take(0.0, idle=False).pages, [70, 71])

    def test_past_a_failed_index_everything_is_idle_work(self):
        # Row 4.24's second half: the index failed at chunk 1.
        q = queue(200, (70, 71), index="failed", indexed=range(64))
        job = q.take(0.0, idle=True)
        self.assertTrue(job.screen)
        self.assertEqual(job.pages, [70, 71])

    def test_a_page_the_render_failed_is_left_out(self):
        # Row 4.25 (uV9).
        q = queue(10, (0, 1))
        q.render_failed = frozenset([4])
        job = q.take(0.0, idle=True)
        answer_all(q, job)
        rest = q.take(0.0, idle=True)
        self.assertNotIn(4, rest.pages)
        answer_all(q, rest)
        self.assertIsNone(q.take(0.0, idle=True))
        self.assertNotIn(4, q.states)

    def test_one_job_at_a_time(self):
        q = queue(10, (0, 1))
        q.take(0.0, idle=True)
        self.assertIsNone(q.take(0.0, idle=True))


class TestTheFallback(unittest.TestCase):
    """Row 4.15 (T5, X8): a chunk job of 8 pages that crashes whenever page
    5 is in it: 8 one-page jobs, 7 scanned, page 5 FAILED, never batched
    again; while an index builds, no solo of a page off screen starts.
    Row 3.23's other half: a one-page job's kill is that page FAILED, with
    no retry."""

    def run_out(self, q, idle=True, now=0.0):
        jobs = []
        while True:
            job = q.take(now, idle)
            if job is None:
                return jobs
            if len(jobs) > 100:
                self.fail("it runs forever: %r" % jobs[:12])
            jobs.append(job)
            if 4 in job.pages:
                q.stopped(job, Stopped.CRASH, "exited with status 9", now)
            else:
                answer_all(q, job)

    def test_eight_one_page_jobs(self):
        q = queue(8, (0, 7))                    # all eight on screen
        jobs = self.run_out(q)
        self.assertEqual(jobs[0].pages, list(range(8)))
        self.assertEqual(sorted(job.pages for job in jobs[1:]),
                         [[p] for p in range(8)])
        self.assertIsInstance(q.states[4], pictures.Failed)
        self.assertEqual(q.states[4].reason, "exited with status 9")
        self.assertEqual(sum(isinstance(s, pictures.Scanned)
                             for s in q.states.values()), 7)
        self.assertNotIn(4, q.retry)

    def test_while_the_index_builds_no_solo_off_screen_starts(self):
        q = queue(8, (0, 1), index="building", indexed=range(8))
        q.deliveries = 1
        jobs = self.run_out(q, idle=False)
        self.assertEqual([job.screen for job in jobs], [True, False])
        self.assertEqual(q.solo, set(range(2, 8)))
        self.assertIsNone(q.take(0.0, idle=False))
        show(q, (5, 6))                 # a solo's page comes on screen
        shown = q.take(0.0, idle=False)
        self.assertEqual((shown.pages, shown.kind, shown.chunk),
                         ([5], ON_SCREEN, None))
        answer_all(q, shown)
        show(q, (0, 1))
        later = q.take(0.0, idle=True)
        self.assertEqual((later.kind, later.chunk), (IDLE, None))

    def test_a_cancelled_solo_stays_a_solo(self):
        # The review's F5: a pre-empted solo goes back as a solo.
        q = queue(8, (0, 7))
        q.stopped(q.take(0.0, idle=True), Stopped.CRASH, "boom", 0.0)
        solo = q.take(0.0, idle=True)
        q.stopped(solo, Stopped.CANCEL, "cancelled", 0.0)
        again = q.take(0.0, idle=True)
        self.assertEqual(again.pages, solo.pages)
        self.assertIsNone(again.chunk)


class TestTheMachineStops(unittest.TestCase):
    """Row 4.18 (M1, C31): a LAUNCH stop is retried after SCAN_RETRY, not
    before, as one job; nothing is FAILED."""

    def test_retried_after_five_seconds_as_one_job(self):
        q = queue(10, (0, 9))
        job = q.take(100.0, idle=True)
        self.assertEqual(q.stopped(job, Stopped.LAUNCH, "OSError: x", 100.0),
                         [])
        self.assertIsNone(q.take(100.0 + pictures.SCAN_RETRY - 0.01, True))
        again = q.take(100.0 + pictures.SCAN_RETRY, idle=True)
        self.assertEqual(again.pages, job.pages)
        self.assertEqual(q.states, {})


class TestAYieldWaitsForTheIndex(unittest.TestCase):
    """Row 4.26 (Y4): a rest job that yielded while the index builds is
    taken again only after the next index chunk's delivery; with the index
    complete, at once."""

    def test_while_building(self):
        q = queue(1321, (0, 1), index="building", indexed=range(64))
        q.deliveries = 1
        answer_all(q, q.take(0.0, idle=False))
        rest = q.take(0.0, idle=False)
        q.answered(rest, {p: scanned(p) for p in rest.pages[:10]})
        self.assertIsNone(q.take(0.0, idle=False))
        q.index_delivered(range(64, 128))
        self.assertEqual(q.take(0.0, idle=False).pages[0], rest.pages[10])

    def test_after_the_index(self):
        q = queue(100, (0, 63))
        job = q.take(0.0, idle=True)
        q.answered(job, {p: scanned(p) for p in job.pages[:10]})
        self.assertEqual(q.take(0.0, idle=True).pages[0], 10)


class TestReleases(unittest.TestCase):
    """M2, and the review's F6: every end releases the job's pages, and an
    earlier doc_gen's job releases nothing of this one's."""

    def test_a_stale_delivery_frees_nothing(self):
        q = queue(10, (0, 9))
        old = q.take(0.0, idle=True)
        q.forget()                              # _drop_text
        q.index_delivered(range(10))            # the new doc_gen's index
        new = q.take(0.0, idle=True)
        self.assertIsNotNone(new)
        q.release(old)
        self.assertIs(q.running, new)
        self.assertIsNone(q.take(0.0, idle=True))


# ------------------------------------------------- row 4.29, the attack's
# model (copy-image/attack-v41s10-v6/tools/sim.py, as v7's sim7.py states
# round 7) driven against the real take rule: one text worker, index
# chunks and scan jobs one at a time; a process costs F, a page p, an index
# chunk I; a job stops at the first page boundary past the 3 s slice. The
# reader turns a page every T s, 20 turns, from chunk 0's landing.

SLICE = 3.0


def paging(F, p, I, n_pages, T=0.4, turns=20, view=2, prefetch=2):
    """Every process started before the index is complete: (the job,
    whether it yielded, when it started, the screen job's interval it was
    taken in)."""
    q = ScanQueue(CHUNK)
    q.n_pages = n_pages
    q.index = "building"
    read = set()
    turn_at = [T * (k + 1) for k in range(turns)]
    now = 0.0

    def land(chunk):
        read.add(chunk)
        q.index_delivered(range(chunk * CHUNK,
                                min(n_pages, (chunk + 1) * CHUNK)))
        if len(read) * CHUNK >= n_pages:
            q.index = "complete"
    land(0)                                     # the arm's start
    started = []
    while q.index == "building":
        top = min(n_pages - view, sum(1 for t in turn_at if t <= now))
        show(q, (top, top + view - 1), prefetch)
        interval = q.interval()
        job = q.take(now, idle=False)
        if job is None:
            chunk = next_index_chunk(n_pages, CHUNK, read,
                                     [(top, top + view - 1)], None)
            now += I
            land(chunk)
            continue
        done, spent = [], F
        for page in job.pages:
            if done and spent > SLICE:
                break
            spent += p
            done.append(page)
        now += spent
        started.append((job, len(done) < len(job.pages), now - spent,
                        interval))
        q.answered(job, {page: scanned(page) for page in done})
    return started


class TestPagingDuringTheIndex(unittest.TestCase):
    """Row 4.29 (Z1, W6): scan processes before index complete <= one
    screen job per chunk per index delivery, plus one rest job and its
    slices; a screen job never starts while another job of its chunk runs
    (one worker: never between a rest job's slices either). The JPX
    stand-in's rest job yields: 2 screen jobs and 15 slices (attack v7 e1)
    at most."""

    CASES = (
        # label, F, p, I, n_pages (sim7.py's measured costs)
        ("pgfmanual natively", 0.55, 0.005, 1.0, 1321),
        ("pgfmanual through wsl.exe", 0.90, 0.005, 1.35, 1321),
        ("the logo thesis", 0.15, 0.022, 0.13, 320),
        ("a small paper", 0.40, 0.002, 0.40, 12),
        ("the JPX stand-in", 0.05, 0.80, 44.6, 1321),
    )

    def test_the_bound(self):
        for label, F, p, I, n in self.CASES:
            started = paging(F, p, I, n)
            by_chunk = {}
            for job, yielded, _at, interval in started:
                by_chunk.setdefault(job.chunk, []).append(
                    (job, yielded, interval))
            for chunk, jobs in by_chunk.items():
                intervals = [i for job, _y, i in jobs if job.screen]
                self.assertEqual(len(intervals), len(set(intervals)),
                                 (label, chunk, jobs))
                rests = [y for job, y, _i in jobs if not job.screen]
                # every rest job after the first is its slice: it follows
                # a yield of the one before
                self.assertTrue(all(rests[:-1]), (label, chunk, jobs))
            if label == "the JPX stand-in":
                screens = sum(job.screen for job, _y, _a, _i in started)
                self.assertLessEqual(screens, 2, started)
                self.assertLessEqual(len(started) - screens, 16, started)

    def test_a_turn_inside_a_scanned_chunk_starts_nothing(self):
        started = paging(0.55, 0.005, 1.0, 1321)
        self.assertLessEqual(len(started), 3, started)


if __name__ == "__main__":
    unittest.main()

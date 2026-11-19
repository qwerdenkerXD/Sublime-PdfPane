"""The loading line's count (his decision 2026-11-19, option A; design
~/.claude-scratch/pdfpane/loading/design.md): "PdfPane: loading x.pdf --
3,200 of 10,368 pages read", from the geometry read's output as it comes.

The renderer's side: the parser and its throttle (renderer.LoadProgress),
MuPdfBackend.geometry(progress=) through _Started.collect's wait, Poppler
unchanged, and every other run waiting exactly as before. The Viewer's side
(the generation and landing guards, every view of the buffer, a failed
load) is savenet_probe's row 267.
"""

import os
import random
import shutil
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "core"))

import renderer as R                                    # noqa: E402

from bigpdf import big_pdf                              # noqa: E402

FIXTURES = os.path.join(HERE, "fixtures")


def _discover(name):
    only = [s for s in os.environ.get("PDFPANE_TEST_BACKENDS", "").split(",")
            if s.strip()]
    if only and name not in only:
        return None
    try:
        return R.detect_backend(name)
    except R.RendererError:
        return None


MUPDF = _discover("mupdf")
POPPLER = _discover("poppler")


def stream(pages=1200):
    """A geometry script's output for `pages` pages, as mutool prints it."""
    lines = ["PAGES %d" % pages] + [
        "P %d 0 0 612 792 0 0 612 792 0 0 612 792 0" % (i + 1)
        for i in range(pages)]
    return ("\n".join(lines) + "\n").encode()


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class TestTheCount(unittest.TestCase):
    """l1: the count from a stream split anywhere."""

    def counts(self, pieces, total):
        progress = R.LoadProgress(lambda done, total: None)
        seen = []
        for piece in pieces:
            got = progress.feed(piece)
            if got is not None:
                seen.append(got)
        for done, said_total in seen:
            self.assertEqual(said_total, total)
            self.assertLessEqual(done, total)
        dones = [done for done, _total in seen]
        self.assertEqual(dones, sorted(dones), "the count went back")
        return dones

    def test_l1_split_at_every_byte(self):
        """l1: fed one byte at a time, every count is a whole line's page
        number, none before PAGES, never backwards, never above the
        total. Revert: the cut last line parsed (a "P 1" out of "P 1024"
        reads 1 after 1023: a backwards count)."""
        data = stream(1200)
        dones = self.counts([data[i:i + 1] for i in range(len(data))], 1200)
        self.assertEqual(dones[-1], 1200)
        # Each count is a page whose line had ended when it was counted.
        self.assertEqual(sorted(set(dones)), list(range(0, 1201)))

    def test_l1_split_at_random_points(self):
        data = stream(1200)
        rng = random.Random(20261119)
        for _ in range(20):
            cuts = sorted(rng.sample(range(1, len(data)), 40))
            pieces = [data[a:b] for a, b in
                      zip([0] + cuts, cuts + [len(data)])]
            self.assertEqual(self.counts(pieces, 1200)[-1], 1200)

    def test_nothing_before_pages(self):
        progress = R.LoadProgress(lambda done, total: None)
        self.assertIsNone(progress.feed(b"P 3 0 0 1 1\nP 4 0 0 1 1\n"))
        self.assertEqual(progress.feed(b"PAGES 9\nP 5 0 0 1 1\n"), (5, 9))
        self.assertEqual(progress.feed(b"P 12 0 0 1 1\n"), (9, 9))  # min
        self.assertEqual(progress.feed(b"P 2 0 0 1 1\n"), (9, 9))   # max
        self.assertEqual(progress.feed(b"P 7 0 0\r\n"), (9, 9))


class TestTheThrottle(unittest.TestCase):
    """l2: at most one post every 250 ms, each with a new count."""

    def test_l2_150_blocks_in_a_second(self):
        """l2: 150 blocks of the stream over 1 s: at most 5 posts, each a
        new count. Revert: a post per block."""
        clock = Clock()
        posts = []
        progress = R.LoadProgress(lambda done, total: posts.append(done),
                                  clock=clock)
        data = stream(10000)
        size = -(-len(data) // 150)
        for i in range(150):
            clock.now = i / 150.0
            progress(data[i * size:(i + 1) * size])
        self.assertLessEqual(len(posts), 5)
        self.assertGreaterEqual(len(posts), 2)
        self.assertEqual(len(set(posts)), len(posts))
        self.assertEqual(posts, sorted(posts))

    def test_no_post_without_a_new_count(self):
        clock = Clock()
        posts = []
        progress = R.LoadProgress(lambda done, total: posts.append(done),
                                  clock=clock)
        progress(b"PAGES 9\nP 1 0\n")
        clock.now = 1.0
        progress(b"P 1 0\n")
        clock.now = 2.0
        progress(b"P 2 0")                         # cut: not counted yet
        self.assertEqual(posts, [1])
        clock.now = 3.0
        progress(b"\n")
        self.assertEqual(posts, [1, 2])


@unittest.skipIf(MUPDF is None, "needs mutool")
class TestTheRead(unittest.TestCase):
    """l7: the real mutool on a generated 20,000-page PDF."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="pdfpane loading ")
        cls.pdf = big_pdf(os.path.join(cls.dir, "the 20,000 pages.pdf"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, True)

    def test_l7_counts_while_it_reads(self):
        """l7: through MuPdfBackend.geometry with a recording progress: at
        least two counts before the end, the last at most the total, the
        boxes those of a read without it. Revert: collect ignoring
        progress (one count or none)."""
        seen = []
        progress = R.LoadProgress(lambda done, total: seen.append(
            (done, total)), every=0)
        boxes = MUPDF.geometry(self.pdf, progress=progress)
        plain = MUPDF.geometry(self.pdf)
        self.assertEqual(len(boxes), 20000)
        self.assertEqual(boxes, plain)
        self.assertGreaterEqual(len({done for done, _t in seen}), 2, seen)
        self.assertTrue(all(total == 20000 and done <= total
                            for done, total in seen), seen[-3:])
        self.assertLess(seen[0][0], 20000)


@unittest.skipIf(POPPLER is None, "needs poppler")
class TestPoppler(unittest.TestCase):
    """l5 (pin): pdfinfo prints its boxes at its end: Poppler's geometry
    takes `progress` and never calls it -- its tab says "loading x.pdf..."
    throughout, never a count."""

    def test_l5_never_a_count(self):
        seen = []
        pdf = os.path.join(FIXTURES, "outline.pdf")
        boxes = POPPLER.geometry(pdf, progress=lambda data: seen.append(data))
        self.assertEqual(seen, [])
        self.assertEqual(boxes, POPPLER.geometry(pdf))


class Counting(threading.Event):
    """An Event that counts its waits."""

    def __init__(self):
        threading.Event.__init__(self)
        self.waits = 0

    def wait(self, timeout=None):
        self.waits += 1
        return threading.Event.wait(self, timeout)


class TestEveryOtherRunUnchanged(unittest.TestCase):
    """l9: a run with no progress waits exactly as before -- one
    wake.wait, never the growth loop -- and gives the same bytes."""

    TOOL = ("import sys\nfor i in range(200):\n"
            "    sys.stdout.write('x' * 4096); sys.stdout.flush()\n")

    def started(self):
        started = R._Started([sys.executable, "-c", self.TOOL])
        started.grew = Counting()
        return started

    def test_l9_no_progress_no_growth_loop(self):
        """l9: without progress collect never waits on `grew`; with it, it
        does, and the bytes are the same. Revert: the progress loop for
        every run."""
        started = self.started()
        rc, plain, _err, how, _stuck = started.collect(30)
        self.assertEqual((rc, how, started.grew.waits), (0, None, 0))
        pieces = []
        started = self.started()
        rc, counted, _err, how, _stuck = started.collect(
            30, progress=pieces.append)
        self.assertEqual((rc, how), (0, None))
        self.assertGreater(started.grew.waits, 0)
        self.assertEqual(counted, plain)
        self.assertEqual(b"".join(pieces), counted[:len(b"".join(pieces))])

    @unittest.skipIf(MUPDF is None, "needs mutool")
    def test_l9_a_render_and_run_raw_unchanged(self):
        """l9: a large render through run_bytes, and run_raw, give the
        bytes a plain read of the same command gives."""
        import subprocess
        argv = MUPDF.argv("mutool", "draw", "-q", "-F", "png", "-o", "-",
                          "-w", "1600",
                          os.path.join(FIXTURES, "rotated-and-large.pdf"), "1")
        plain = subprocess.run(argv, capture_output=True, timeout=60).stdout
        self.assertEqual(R.run_bytes(argv, timeout=60)[1], plain)
        self.assertEqual(R.run_raw(argv, timeout=60)[1], plain)

    def test_a_progress_that_raises_stops_alone(self):
        started = self.started()

        def broken(data):
            raise ValueError("on purpose")
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()) as said:
            rc, out, _err, how, _stuck = started.collect(30, progress=broken)
        self.assertEqual((rc, how, len(out)), (0, None, 200 * 4096))
        self.assertEqual(said.getvalue().count("progress of"), 1)


if __name__ == "__main__":
    unittest.main()

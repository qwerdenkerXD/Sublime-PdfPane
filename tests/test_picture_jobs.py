"""Copy > Image's scan job with the real mutool: what bounds one job
(design v4.1 10.1, rows 3.21-3.30 and 3.33) -- the slice, the JPX reopen
and its count, the placement guard, the layer test's keys -- and that the
scan walks no text (10.11).

The stand-ins are made at test time (picture_stand_ins.py). Where a row says
"as the build's", the reference is the build's own script at 5bea892
(tests/fixtures/scan-build-5bea892.js), its R lines -- the text runs 10.11
removed -- taken out. A variant of the product's script changes one `var`
line, as the rows' own words say ("the tests set them, as LAZY").
"""

import os
import re
import shutil
import statistics
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "core"))

import pictures                         # noqa: E402
import renderer                         # noqa: E402
import picture_stand_ins as S           # noqa: E402
from test_pictures import PAGE, PICTURES                 # noqa: E402
from test_renderer import MUPDF, needs_mupdf             # noqa: E402

needs_jpx = unittest.skipIf(S.jpx_encoder() is None,
                            "Pillow cannot write JPEG 2000 here")
MB = 1024 * 1024
ALL_PAGES = sorted(PAGE.values())


def product(**values):
    return S.setting(renderer._PICTURES_JS, **values)


#: The product's script with no slice: a row about something else must not
#: see a job end at 3 s on a loaded machine.
WHOLE = dict(SLICE_MS="1e15")


def lines(text):
    return text.splitlines() if text else []


class _Folder(unittest.TestCase):
    """A folder of the test's own for the stand-ins and the jobs' files."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="picture jobs ")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def job(self, script, pdf, pages, password=""):
        """(VmPeak bytes, stdout, stderr, rc, the job's file or None)."""
        return S.scan_peak(MUPDF, script, pdf, pages, self.dir, password)


@needs_mupdf
class TestGcMayBeMissing(_Folder):
    """Row 3.21: gc() per page is guarded -- a mutool whose JS has no gc
    still answers every page."""

    def test_the_script_without_gc_answers(self):
        script = "var gc = undefined;\n" + product(**WHOLE)
        text = self.job(script, PICTURES, [1, 2, 3])[4]
        self.assertIsNotNone(pictures.parse_job(text, [1, 2, 3]), text)


@needs_mupdf
@needs_jpx
class TestTheReopenBoundsAJob(_Folder):
    """Row 3.22: the JPX stand-in, 16 pages in one job, holds no more than
    its one-page job plus HELD_MAX plus 25 MB, and its records are the 16
    one-page jobs' byte for byte (no reopen: ~544 MB)."""

    def test_sixteen_pages_in_one_job(self):
        pdf = S.jpx_book(self.dir, 16)
        pages = list(range(1, 17))
        whole = product(**WHOLE)
        one_peak, _o, _e, _rc, _t = self.job(whole, pdf, [1])
        peak, out, err, rc, text = self.job(whole, pdf, pages)
        self.assertIsNotNone(pictures.parse_job(text, pages), err)
        self.assertLessEqual(peak, one_peak + 64 * MB + 25 * MB,
                             "%d MB against one page's %d MB"
                             % (peak // MB, one_peak // MB))
        alone = "".join(self.job(whole, pdf, [n])[4][:-len("D\n")]
                        for n in pages) + "D\n"
        self.assertEqual(text, alone)


@needs_mupdf
class TestThePlacementGuard(_Folder):
    """Row 3.25 (T1, X6e; restated by 10.12): a page past PLACEMENTS_MAX
    placements is exactly `E <n> crowded`, read from the flag, not the
    message; the job's VmPeak stays within the index's for that page
    + 25 MB for T1's tiled page and for unmasked full-page placements, and
    + 45 MB for masked ones (J10: +37.1 -- a soft mask is drawn as a mask
    group with a nested image draw, garbage until the page's gc()); the
    job's other page answers."""

    def check(self, pdf, over=25):
        peak, out, err, rc, text = self.job(product(**WHOLE), pdf, [1, 2])
        self.assertEqual(lines(text)[0], "E 1 crowded", text[:200])
        states = pictures.parse_job(text, [1, 2])
        self.assertIsInstance(states[0], pictures.Failed)
        self.assertEqual(states[0].reason, "crowded")
        self.assertIsInstance(states[1], pictures.Scanned)
        index = S.index_peak(MUPDF, pdf, [1])
        self.assertLessEqual(peak, index + over * MB, "%d MB against the "
                             "index's %d MB" % (peak // MB, index // MB))

    def test_t1_s_page(self):
        self.check(S.placements(self.dir))

    def test_full_page_placements(self):
        self.check(S.placements(self.dir, full_page=True))

    def test_masked_full_page_placements(self):
        self.check(S.placements(self.dir, full_page=True, masked=True), 45)


@needs_mupdf
class TestTheLayerTestIsKeyed(_Folder):
    """Row 3.27 (Y3): the keyed layer test gives the build's records -- at
    1,000 masked icons and on the three layer pages, p. 1's
    `L 100 592 300 592 300 692 100 692 ...` among them -- and 4,800 masked
    icons take no more than 3x 2,400 (medians of 3; the build's loop over
    every earlier placement: ~4.4x). The key's revert: looking only under
    the new quad's first corner -> no `L` on p. 1. (Changing which corner
    is stored cannot go red: the lookup reads all four corners' keys.)"""

    def test_the_build_s_records(self):
        build = S.build_js()
        for pdf, pages in ((S.masked_icons(self.dir, 1000), [1]),
                           (S.layer_pages(self.dir), [1, 2, 3])):
            ours = self.job(product(**WHOLE), pdf, pages)[4]
            theirs = S.without_runs(self.job(build, pdf, pages)[4])
            self.assertEqual(ours, theirs, os.path.basename(pdf))
        layered = [line for line in lines(ours) if line.startswith("L ")]
        self.assertEqual(len(layered), 3, ours)
        self.assertTrue(layered[0].startswith(
            "L 100 592 300 592 300 692 100 692 "), layered[0])

    def test_doubling_the_icons_at_most_triples_the_time(self):
        def median(count):
            pdf = S.masked_icons(self.dir, count)
            took = []
            for _ in range(3):
                start = time.monotonic()
                text = self.job(product(**WHOLE), pdf, [1])[4]
                took.append(time.monotonic() - start)
                self.assertIsNotNone(pictures.parse_job(text, [1]))
            return statistics.median(took)
        small, large = median(2400), median(4800)
        self.assertLessEqual(large, 3 * small,
                             "%.2f s against %.2f s" % (large, small))


def reopens(out):
    return [int(n) for n in re.findall(r"^REOPEN (\d+)$", out, re.M)]


def visits(out):
    return [int(n) for n in re.findall(r"^VISITS \d+ (\d+)$", out, re.M)]


@needs_mupdf
class TestWhatTheReopenCounts(_Folder):
    """Row 3.28 (Y7, Z4, Z5): the reopen counts the JPX pixels a page's
    resources name -- each object once per open, forms, patterns, soft mask
    groups and an image's /SMask followed -- and nothing else. Counted by
    TRACE's REOPEN lines."""

    TRACED = dict(WHOLE, TRACE="true")

    def run_traced(self, pdf, pages):
        peak, out, err, rc, text = self.job(product(**self.TRACED), pdf,
                                            pages)
        self.assertIsNotNone(pictures.parse_job(text, pages), err)
        return peak, out

    def test_no_reopen_without_jpx(self):
        for pdf, count in ((S.jpeg_book(self.dir, MUPDF), 16),
                           (S.header_pages(self.dir), 20)):
            out = self.run_traced(pdf, list(range(1, count + 1)))[1]
            self.assertEqual(reopens(out), [], os.path.basename(pdf))

    @needs_jpx
    def test_one_jpx_object_on_every_page_is_counted_once(self):
        out = self.run_traced(S.one_jpx_everywhere(self.dir),
                              list(range(1, 17)))[1]
        self.assertEqual(reopens(out), [])

    @needs_jpx
    def test_the_stand_in_reopens_every_second_page(self):
        out = self.run_traced(S.jpx_book(self.dir, 16),
                              list(range(1, 17)))[1]
        self.assertEqual(reopens(out), list(range(3, 17, 2)))

    @needs_jpx
    def test_every_road_to_a_jpx_is_followed(self):
        for road in ("pattern", "group", "smask"):
            peak, out = self.run_traced(S.jpx_book(self.dir, 8, road),
                                        list(range(1, 9)))
            self.assertEqual(reopens(out), [3, 5, 7], road)
            self.assertLessEqual(peak, 230 * MB,
                                 "%s: %d MB" % (road, peak // MB))

    def test_forms_sharing_the_page_s_resources_are_walked_once(self):
        pdf = S.shared_forms(self.dir)
        out = self.run_traced(pdf, [1, 2, 3, 4])[1]
        counted = visits(out)
        self.assertEqual(len(counted), 4)
        self.assertLessEqual(max(counted), 100, counted)
        build = S.without_runs(self.job(S.build_js(), pdf, [1, 2, 3, 4])[4])
        self.assertEqual(self.job(product(**WHOLE), pdf, [1, 2, 3, 4])[4],
                         build)


@needs_mupdf
class TestTheSlice(_Folder):
    """Row 3.29: with SLICE_MS 0 a 3-page job scans its first page anyway,
    then yields: page 1's records, `Y 2 slice`, D. (-1, not 0: a first page
    read within the clock's own millisecond is not past 0 ms, and the row
    would hang on the machine's speed.)"""

    def test_the_first_page_is_always_scanned(self):
        text = self.job(product(SLICE_MS="-1"), PICTURES, [1, 2, 3])[4]
        got = lines(text)
        self.assertTrue(got[0].startswith("P 1 "), text)
        self.assertEqual(got[-2:], ["Y 2 slice", "D"])
        self.assertEqual([state.page for state in
                          pictures.parse_job(text, [1, 2, 3])], [1])


@needs_mupdf
class TestTheSliceCountsForwardSteps(_Folder):
    """Row 3.29b (10.12): a scripted clock -- 0.5 s a page, and a step back
    of 2 s inside page 3, as the VM's clock steps -- over a 20-page job:
    the job yields at `Y 9` after 8 pages, the step's page counting 0
    (Date.now() - t0 would yield at `Y 12` after 11)."""

    CLOCK = ("(function () { var k = -1; return function () { k++; "
             "return 500 * k - (k >= 3 ? 2000 : 0); }; })()")

    def test_a_backward_step_counts_nothing(self):
        pages = list(range(1, 21))
        text = self.job(product(CLOCK=self.CLOCK), PICTURES, pages)[4]
        got = lines(text)
        self.assertEqual(got[-2:], ["Y 9 slice", "D"], got[-3:])
        self.assertEqual(len(pictures.parse_job(text, pages)), 8)


@needs_mupdf
@needs_jpx
class TestAFailedReopenIsAYield(_Folder):
    """Row 3.30: HELD_MAX 0 on the JPX stand-in, the reopen pointed at a
    missing path: page 1 is answered, then `Y 2 reopen ...` and D -- no E,
    because the reopen is not the page's fault."""

    def test_the_job_yields(self):
        pdf = S.jpx_book(self.dir, 3)
        script = product(HELD_MAX="0", REOPEN='"%s"' % os.path.join(
            self.dir, "no such file.pdf").replace("\\", "/"), **WHOLE)
        got = lines(self.job(script, pdf, [1, 2, 3])[4])
        self.assertTrue(got[0].startswith("P 1 "), got[:3])
        self.assertTrue(got[-2].startswith("Y 2 reopen "), got[-3:])
        self.assertEqual(got[-1], "D")
        self.assertFalse([line for line in got if line.startswith("E ")])


@needs_mupdf
class TestNoTextIsWalked(_Folder):
    """Row 3.33 (10.11): the records are the build's with its R lines taken
    out, byte for byte, on pictures.pdf (whose build records hold R lines)
    and on the scan stand-ins; and a scan's text, visible or an invisible
    OCR layer, changes nothing. The wiring half is test_wiring's."""

    def test_pictures_pdf(self):
        ours = self.job(product(**WHOLE), PICTURES, ALL_PAGES)[4]
        build = self.job(S.build_js(), PICTURES, ALL_PAGES)[4]
        self.assertEqual(sum(line.startswith("R ") for line in lines(build)),
                         288)
        self.assertEqual(ours, S.without_runs(build))

    def test_the_scan_stand_ins(self):
        pages = [1, 2, 3, 4]
        visible = S.scan_stand_in(self.dir, MUPDF, True)
        hidden = S.scan_stand_in(self.dir, MUPDF, False)
        ours = self.job(product(**WHOLE), visible, pages)[4]
        build = self.job(S.build_js(), visible, pages)[4]
        self.assertGreater(build.count("\nR "), 0)
        self.assertEqual(ours, S.without_runs(build))
        self.assertEqual(self.job(product(**WHOLE), hidden, pages)[4], ours)


if __name__ == "__main__":
    unittest.main()

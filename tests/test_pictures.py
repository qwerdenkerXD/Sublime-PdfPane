"""Copy > Image's scan, the pure half: core/pictures.py, and the fixtures it
is tested on (tests/fixtures/build-picture-fixtures.py).

The fixtures come first, because every later row stands on them: a case
that drifted from its builder would test a document nobody can rebuild.
"""

import importlib.util
import math
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURES = os.path.join(HERE, "fixtures")
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "core"))

import pictures


def load_builder():
    """build-picture-fixtures.py as a module (its name has hyphens): the
    page of each case is read from its PAGE, never written twice."""
    path = os.path.join(FIXTURES, "build-picture-fixtures.py")
    spec = importlib.util.spec_from_file_location("build_picture_fixtures",
                                                  path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


BUILDER = load_builder()
PAGE = BUILDER.PAGE
PICTURES = os.path.join(FIXTURES, "pictures.pdf")
SLOW = os.path.join(FIXTURES, "slow.pdf")
DEEPARR = os.path.join(FIXTURES, "deeparr.pdf")
PICTURE_FIXTURES = [PICTURES, SLOW, DEEPARR]


class TestPictureFixtures(unittest.TestCase):
    """Row 1.1: the committed fixtures are what their builder writes, byte
    for byte. A builder edited without a rebuild, or a fixture edited by
    hand, fails here."""

    def test_a_rebuild_writes_the_committed_bytes(self):
        folder = tempfile.mkdtemp(prefix="picture fixtures ")
        try:
            built = BUILDER.build_all(folder)
            self.assertEqual(sorted(built), sorted(
                os.path.basename(p) for p in PICTURE_FIXTURES))
            for path in PICTURE_FIXTURES:
                name = os.path.basename(path)
                with open(os.path.join(folder, name), "rb") as f:
                    rebuilt = f.read()
                with open(path, "rb") as f:
                    committed = f.read()
                self.assertTrue(rebuilt == committed,
                                "%s: the rebuild differs from the committed "
                                "file (%d against %d bytes)"
                                % (name, len(rebuilt), len(committed)))
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def test_every_case_has_its_own_page(self):
        pages = sorted(PAGE.values())
        self.assertEqual(pages, list(range(1, len(pages) + 1)))


class TestTheMarkedPage(unittest.TestCase):
    """Row 1.3: page 1's image under saved marks -- a highlight, a note, a
    FreeText and an image stamp -- each drawn from its own appearance, as
    mutool reads them: in the page's display list with its annotations and
    nowhere else."""

    def test_its_marks_are_drawn_with_the_annotations_only(self):
        from test_renderer import MUPDF
        if MUPDF is None:
            self.skipTest("mutool not available")
        import renderer
        script = renderer._OPEN_JS + r"""
var page = doc.loadPage(%d);
function count(list) {
	var c = { image: 0, path: 0, text: 0 };
	list.run({ fillImage: function () { c.image++; },
	           fillPath: function () { c.path++; },
	           fillText: function () { c.text++; } }, Matrix.identity);
	return c.image + " " + c.path + " " + c.text;
}
print(page.getAnnotations().map(function (a) { return a.getType(); }).join(" "));
print("without " + count(page.toDisplayList(false)));
print("with " + count(page.toDisplayList(true)));
""" % (PAGE["marked"] - 1)
        rc, out, err = MUPDF._run_js(script, PICTURES)
        self.assertEqual(out.split("\n")[:3], [
            "Highlight Text FreeText Stamp", "without 1 0 0", "with 2 2 1"],
            err)


# ------------------------------------------------- records, written as the
# scan writes them, from the fixture's own geometry: PDF space (y up) into
# page space (y down) is y -> 792 - y.

H = BUILDER.PAGE_H


def to_page(points):
    return [(x, H - y) for x, y in points]


def placed(a, b, c, d, e, f):
    """The device matrix of a PDF `cm` on an upright page."""
    return (a, -b, c, -d, e, H - f)


def corners(m):
    a, b, c, d, e, f = m
    return [(e, f), (a + e, b + f), (a + c + e, b + d + f), (c + e, d + f)]


def bbox(points):
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return (min(xs), min(ys), max(xs), max(ys))


def fmt(values):
    return " ".join("%.4f" % v for v in values)


def circle(cx, cy, r, steps=64, reverse=False):
    """A flattened circle in page space, centre given in PDF space."""
    turn = -1 if reverse else 1
    return [(cx + r * math.cos(turn * 2 * math.pi * k / steps),
             H - cy - r * math.sin(turn * 2 * math.pi * k / steps))
            for k in range(steps)]


def record(page, images=(), layers=(), bounds=(0, 0, 612, 792)):
    """images: (matrix, clips); clips: [(rule, [ring points...])];
    layers: [corner points]. The box is cut by each clip's box, as the
    scan cuts it."""
    lines = ["P %d %s" % (page, fmt(bounds))]
    for z, (m, clips) in enumerate(images):
        box = list(bbox(corners(m)))
        box = [max(box[0], bounds[0]), max(box[1], bounds[1]),
               min(box[2], bounds[2]), min(box[3], bounds[3])]
        for _rule, rings in clips:
            cb = bbox([p for ring in rings for p in ring])
            box = [max(box[0], cb[0]), max(box[1], cb[1]),
                   min(box[2], cb[2]), min(box[3], cb[3])]
        lines.append("I %d 64 48 %s 0 1 %s" % (z, fmt(m), fmt(box)))
        for k, (rule, rings) in enumerate(clips):
            for ring in rings:
                lines.append("C %d %d %s 0 %s" % (
                    z, k, rule, fmt([v for p in ring for v in p])))
    for quad in layers:
        lines.append("L %s %s" % (fmt([v for p in quad for v in p]),
                                  fmt(bbox(quad))))
    return "\n".join(lines) + "\n"


def job(*blocks):
    """A job's file: its pages' blocks, in order, then D."""
    return "".join(blocks) + "D\n"


def state_of(text, page):
    """The state a one-page job of `text`, page `page`'s block, gives it."""
    states = pictures.parse_job(job(text), [page])
    assert states and isinstance(states[0], pictures.Scanned), states
    return states[0]


def shown(text, page, x, y):
    """Does the gate offer Image at (x, y): the placement's z, or None."""
    hit = pictures.picture_at(state_of(text, page), x, y)
    return None if hit is None else hit.z


class TestRecordParser(unittest.TestCase):
    """Row 2.1: a job's file answers only when it is complete: it ends with
    D. A cut file, an empty one, one without D answer for no page of the
    job (C33)."""

    PAGES = [1, 2, 3]
    TEXT = job(record(1, [(placed(256, 0, 0, 192, 100, 500), [])]),
               "E 2 Error: exception stack overflow!\n", record(3))

    def test_a_complete_job_answers_for_each_page(self):
        first, second, third = pictures.parse_job(self.TEXT, self.PAGES)
        self.assertEqual(first.placements[0].size, (64, 48))
        self.assertIsInstance(second, pictures.Failed)
        self.assertEqual(second.reason, "exception stack overflow!")
        self.assertEqual((third.page, third.placements), (3, ()))

    def test_a_cut_file_is_no_answer(self):
        for cut in range(1, len(self.TEXT)):
            self.assertIsNone(pictures.parse_job(self.TEXT[:-cut],
                                                 self.PAGES), cut)

    def test_an_empty_file_is_no_answer(self):
        self.assertIsNone(pictures.parse_job("", self.PAGES))

    def test_without_its_d_it_is_no_answer(self):
        self.assertIsNone(pictures.parse_job(self.TEXT[:-len("D\n")]
                                             + "\n", self.PAGES))


class TestTheJobsPages(unittest.TestCase):
    """Row 2.2: the file's pages are exactly the job's, in order; anything
    else answers for none of them (W5)."""

    def test_another_job_s_file_is_no_answer(self):
        text = job(record(1), record(2))
        self.assertIsNone(pictures.parse_job(text, [2, 1]))
        self.assertIsNone(pictures.parse_job(text, [1]))
        self.assertIsNone(pictures.parse_job(text, [1, 2, 3]))
        self.assertIsNone(pictures.parse_job(text, [1, 3]))
        self.assertEqual([s.page for s in pictures.parse_job(text, [1, 2])],
                         [1, 2])

    def test_lines_before_any_page_are_no_answer(self):
        self.assertIsNone(pictures.parse_job("R 0 1 2 3 4\n" + job(record(1)),
                                             [1]))

    def test_it_is_read_from_the_job_s_own_folder(self):
        folder = tempfile.mkdtemp(prefix="records ")
        self.addCleanup(shutil.rmtree, folder, True)
        self.assertIsNone(pictures.read_job(folder, [1]))
        with open(os.path.join(folder, pictures.JOB_RECORD), "w",
                  newline="") as f:
            f.write(job(record(1)))
        self.assertEqual([s.page for s in pictures.read_job(folder, [1])],
                         [1])


class TestAYield(unittest.TestCase):
    """Row 2.3 (design v4.1 10.6): a job that yielded before page n -- its
    slice ran out, or a reopen failed -- is taken only if its P and E lines
    answer exactly the job's pages before n, in order, and n is the job's
    next page. Anything else answers for no page of the job."""

    PAGES = [4, 5, 6, 7]

    def test_the_pages_before_n_are_answered(self):
        text = job(record(4), "E 5 Error: exception stack overflow!\n",
                   "Y 6 slice\n")
        states = pictures.parse_job(text, self.PAGES)
        self.assertEqual(len(states), 2)
        self.assertEqual(states[0].page, 4)
        self.assertIsInstance(states[1], pictures.Failed)

    def test_a_failed_reopen_is_a_yield_too(self):
        text = job(record(4), "Y 5 reopen Error: cannot open document\n")
        self.assertEqual([s.page for s in pictures.parse_job(text,
                                                             self.PAGES)],
                         [4])

    def test_n_must_be_the_job_s_next_page(self):
        for n in (4, 6, 7, 8, 3):
            text = job(record(4), "Y %d slice\n" % n)
            self.assertIsNone(pictures.parse_job(text, self.PAGES), n)

    def test_a_yield_with_no_page_before_it_is_no_answer(self):
        self.assertIsNone(pictures.parse_job(job("Y 4 slice\n"),
                                             self.PAGES))

    def test_nothing_but_d_after_it(self):
        text = job(record(4), "Y 5 slice\n", record(5))
        self.assertIsNone(pictures.parse_job(text, self.PAGES))

    def test_no_yield_after_the_last_page(self):
        text = job(record(4), record(5), record(6), record(7), "Y 8 slice\n")
        self.assertIsNone(pictures.parse_job(text, self.PAGES))

    def test_a_cut_yield_is_no_answer(self):
        text = job(record(4), "Y 5 slice\n")
        for cut in range(1, len(text)):
            self.assertIsNone(pictures.parse_job(text[:-cut], self.PAGES),
                              cut)


class TestThePointTest(unittest.TestCase):
    """Row 2.3: exact, per fixture case. Each case's numbers are the
    builder's (build-picture-fixtures.py)."""

    def test_upright(self):
        text = record(1, [(placed(256, 0, 0, 192, 100, 500), [])])
        self.assertEqual(shown(text, 1, 200, 200), 0)
        self.assertIsNone(shown(text, 1, 90, 200))
        self.assertIsNone(shown(text, 1, 200, 95))

    def test_the_turned_image_s_blank_corners_offer_nothing(self):
        c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
        m = placed(256 * c, 256 * s, -192 * s, 192 * c, 250, 350)
        text = record(PAGE["30 degrees"], [(m, [])])
        box = bbox(corners(m))
        # The corner of the box below-left of the turned image's lower left
        # corner (250, 442): inside the box, outside the image.
        self.assertTrue(box[0] < 160 and box[3] > 440)
        self.assertIsNone(shown(text, PAGE["30 degrees"], box[0] + 3,
                                box[3] - 3))
        centre = [sum(p[i] for p in corners(m)) / 4 for i in (0, 1)]
        self.assertEqual(shown(text, PAGE["30 degrees"], *centre), 0)

    def test_outside_the_circle_offers_nothing(self):
        m = placed(200, 0, 0, 200, 100, 500)
        text = record(PAGE["circle and ellipse"],
                      [(m, [("n", [circle(200, 600, 80)])])])
        page = PAGE["circle and ellipse"]
        self.assertEqual(shown(text, page, 200, H - 600), 0)
        # In the image's square, in the circle's box, outside the circle.
        self.assertIsNone(shown(text, page, 125, H - 675))
        self.assertEqual(shown(text, page, 145, H - 655), 0)

    def test_the_lens_is_both_clips(self):
        m = placed(300, 0, 0, 200, 110, 150)
        text = record(PAGE["even-odd and lens"], [(m, [
            ("n", [circle(220, 250, 80)]), ("n", [circle(300, 250, 80)])])])
        page = PAGE["even-odd and lens"]
        self.assertEqual(shown(text, page, 260, H - 250), 0)
        self.assertIsNone(shown(text, page, 160, H - 250))
        self.assertIsNone(shown(text, page, 360, H - 250))

    def test_the_crescents_are_even_odd(self):
        m = placed(300, 0, 0, 200, 110, 500)
        text = record(PAGE["even-odd and lens"], [(m, [
            ("e", [circle(220, 600, 80), circle(300, 600, 80)])])])
        page = PAGE["even-odd and lens"]
        self.assertIsNone(shown(text, page, 260, H - 600))
        self.assertEqual(shown(text, page, 160, H - 600), 0)
        self.assertEqual(shown(text, page, 360, H - 600), 0)

    def test_off_the_page_offers_nothing(self):
        text = record(PAGE["off page"], [(placed(200, 0, 0, 150, -36, 600),
                                          [])])
        self.assertIsNone(shown(text, PAGE["off page"], -10, H - 650))
        self.assertEqual(shown(text, PAGE["off page"], 10, H - 650), 0)

    def test_the_topmost_image_wins(self):
        text = record(PAGE["overlap"], [
            (placed(250, 0, 0, 180, 100, 420), []),
            (placed(250, 0, 0, 180, 250, 320), [])])
        page = PAGE["overlap"]
        self.assertEqual(shown(text, page, 300, H - 450), 1)
        self.assertEqual(shown(text, page, 150, H - 580), 0)


def square(x0, y0, x1, y1, reverse=False):
    points = to_page([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
    return points[::-1] if reverse else points


class TestDonuts(unittest.TestCase):
    """Row 2.4: one winding number per clip, summed over all its rings, then
    the clip's rule (W9). Per-ring OR gets every hole wrong."""

    PAGE_ = PAGE["donuts"]

    def donut(self, rule, reverse, dx=0, dy=0):
        m = placed(200, 0, 0, 200, 100 + dx, 100 + dy)
        return record(self.PAGE_, [(m, [(rule, [
            square(100 + dx, 100 + dy, 300 + dx, 300 + dy),
            square(150 + dx, 150 + dy, 250 + dx, 250 + dy, reverse)])])])

    def test_even_odd_has_a_hole(self):
        text = self.donut("e", False)
        self.assertIsNone(shown(text, self.PAGE_, 200, H - 200))
        self.assertEqual(shown(text, self.PAGE_, 120, H - 200), 0)

    def test_non_zero_with_the_inner_ring_reversed_has_a_hole(self):
        text = self.donut("n", True, 0, 300)
        self.assertIsNone(shown(text, self.PAGE_, 200, H - 500))
        self.assertEqual(shown(text, self.PAGE_, 120, H - 500), 0)

    def test_non_zero_with_the_inner_ring_the_same_way_is_whole(self):
        text = self.donut("n", False, 250, 150)
        self.assertEqual(shown(text, self.PAGE_, 450, H - 350), 0)
        self.assertEqual(shown(text, self.PAGE_, 370, H - 350), 0)


class TestImageIsOfferedOverText(unittest.TestCase):
    """Rows 2.5 and 2.6 since his decision of 2026-11-10 (design v4.1
    10.11): "Copy/Image should not block Copy/Text and vice versa". The
    records carry no text, and the point test answers the picture under a
    label and under an OCR layer's words alike, where Q11 (b) hid it."""

    def test_over_a_label_and_beside_it(self):
        page = PAGE["label"]
        m = placed(300, 0, 0, 200, 100, 450)
        text = record(page, [(m, [])])
        self.assertEqual(shown(text, page, 170, H - 545), 0)    # "the sun"
        self.assertEqual(shown(text, page, 300, H - 600), 0)

    def test_over_ocr_words_and_a_visible_footer(self):
        page = PAGE["ocr footer"]
        m = placed(612, 0, 0, 792, 0, 0)
        text = record(page, [(m, [])])
        self.assertEqual(shown(text, page, 70, H - 738), 0)     # an OCR word
        self.assertEqual(shown(text, page, 100, H - 32), 0)     # the footer

    def test_an_r_line_is_no_longer_a_record(self):
        """10.11: the R line left the format; a file holding one is
        malformed, so the job is unanswered, as any malformed file."""
        text = record(page=1) + "R 0 1 2 3 4\n"
        self.assertIsNone(pictures.parse_job(job(text), [1]))


class TestLayers(unittest.TestCase):
    """Row 2.7: wherever a layer covers the point, no picture (C19)."""

    def test_a_masked_full_page_foreground_hides_image_everywhere(self):
        page = PAGE["mrc smask"]
        full = placed(612, 0, 0, 792, 0, 0)
        text = record(page, [(full, []), (full, [])],
                      layers=[corners(full)])
        for x, y in ((450, 150), (100, 400), (600, 780)):
            self.assertIsNone(shown(text, page, x, y), (x, y))

    def test_a_strip_stencil_hides_only_where_it_lies(self):
        page = PAGE["mrc strip"]
        photo = placed(400, 0, 0, 320, 100, 300)
        strip = corners(placed(300, 0, 0, 50, 150, 430))
        text = record(page, [(photo, [])], layers=[strip])
        self.assertIsNone(shown(text, page, 200, H - 455))
        self.assertEqual(shown(text, page, 200, H - 350), 0)


if __name__ == "__main__":
    unittest.main()

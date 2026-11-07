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
    """Row 1.3: page 1's image under saved marks -- a highlight, a note and
    a FreeText -- each drawn from its own appearance, as mutool reads them:
    in the page's display list with its annotations and nowhere else."""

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
            "Highlight Text FreeText", "without 1 0 0", "with 1 2 1"], err)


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
    """images: (matrix, clips, runs); clips: [(rule, [ring points...])];
    layers: [corner points]. The box is cut by each clip's box, as the
    scan cuts it."""
    lines = ["P %d %s" % (page, fmt(bounds))]
    for z, (m, clips, runs) in enumerate(images):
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
        for run in runs:
            lines.append("R %d %s" % (z, fmt(run)))
    for quad in layers:
        lines.append("L %s %s" % (fmt([v for p in quad for v in p]),
                                  fmt(bbox(quad))))
    return "\n".join(lines + ["."]) + "\n"


def state_of(text, page):
    state = pictures.parse(text, page)
    assert isinstance(state, pictures.Scanned), state
    return state


def shown(text, page, x, y):
    """Does the gate offer Image at (x, y): the placement's z, or None."""
    hit = pictures.image_at(state_of(text, page), x, y)
    return None if hit is None else hit.z


class TestRecordParser(unittest.TestCase):
    """Row 2.1: only a complete record answers for its page (W5, W12)."""

    TEXT = record(1, [(placed(256, 0, 0, 192, 100, 500), [], [])])

    def test_a_complete_record_answers(self):
        state = pictures.parse(self.TEXT, 1)
        self.assertIsInstance(state, pictures.Scanned)
        self.assertEqual(len(state.placements), 1)
        self.assertEqual(state.placements[0].size, (64, 48))

    def test_a_cut_tail_is_no_answer(self):
        for cut in (1, 2, len(self.TEXT) // 2):
            self.assertIsNone(pictures.parse(self.TEXT[:-cut], 1), cut)

    def test_an_empty_file_is_no_answer(self):
        self.assertIsNone(pictures.parse("", 1))

    def test_a_record_naming_another_page_is_no_answer(self):
        self.assertIsNone(pictures.parse(self.TEXT, 2))
        self.assertIsNone(pictures.parse("E 1 boom\n", 2))

    def test_an_error_line_is_a_failed_page(self):
        state = pictures.parse("E 3 Error: exception stack overflow!\n", 3)
        self.assertIsInstance(state, pictures.Failed)
        self.assertEqual(state.reason, "exception stack overflow!")
        self.assertIsNone(pictures.parse("E 3 Error: exception", 3))

    def test_a_page_with_no_image_is_scanned_and_empty(self):
        state = pictures.parse("P 4 0 0 612 792\n.\n", 4)
        self.assertEqual(state.placements, ())


class TestTheTodoPrefix(unittest.TestCase):
    """Row 2.2: a fetch's answers are its pages in order, up to the first
    without a complete record in that fetch's own folder."""

    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="records ")
        self.addCleanup(shutil.rmtree, self.folder, True)

    def write(self, page, text):
        with open(os.path.join(self.folder, pictures.record_name(page)),
                  "w", newline="") as f:
            f.write(text)

    def test_the_answers_stop_at_the_first_unanswered_page(self):
        self.write(1, record(1))
        self.write(3, record(3))
        states = pictures.read_answers(self.folder, [1, 2, 3])
        self.assertEqual([s.page for s in states], [1])

    def test_in_the_order_asked(self):
        self.write(5, record(5))
        self.write(2, record(2))
        self.assertEqual([s.page for s in pictures.read_answers(
            self.folder, [5, 2])], [5, 2])
        self.assertEqual(pictures.read_answers(self.folder, [4, 5]), [])

    def test_a_file_under_the_wrong_name_answers_nothing(self):
        # Page 1's record under page 2's name: the fetch for [2] reads it,
        # and must not take it (W5's trap).
        self.write(2, record(1))
        self.assertEqual(pictures.read_answers(self.folder, [2]), [])

    def test_an_error_page_counts_and_the_next_is_read(self):
        self.write(1, "E 1 boom\n")
        self.write(2, record(2))
        states = pictures.read_answers(self.folder, [1, 2])
        self.assertIsInstance(states[0], pictures.Failed)
        self.assertEqual(states[1].page, 2)


class TestThePointTest(unittest.TestCase):
    """Row 2.3: exact, per fixture case. Each case's numbers are the
    builder's (build-picture-fixtures.py)."""

    def test_upright(self):
        text = record(1, [(placed(256, 0, 0, 192, 100, 500), [], [])])
        self.assertEqual(shown(text, 1, 200, 200), 0)
        self.assertIsNone(shown(text, 1, 90, 200))
        self.assertIsNone(shown(text, 1, 200, 95))

    def test_the_turned_image_s_blank_corners_offer_nothing(self):
        c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
        m = placed(256 * c, 256 * s, -192 * s, 192 * c, 250, 350)
        text = record(PAGE["30 degrees"], [(m, [], [])])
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
                      [(m, [("n", [circle(200, 600, 80)])], [])])
        page = PAGE["circle and ellipse"]
        self.assertEqual(shown(text, page, 200, H - 600), 0)
        # In the image's square, in the circle's box, outside the circle.
        self.assertIsNone(shown(text, page, 125, H - 675))
        self.assertEqual(shown(text, page, 145, H - 655), 0)

    def test_the_lens_is_both_clips(self):
        m = placed(300, 0, 0, 200, 110, 150)
        text = record(PAGE["even-odd and lens"], [(m, [
            ("n", [circle(220, 250, 80)]), ("n", [circle(300, 250, 80)])],
            [])])
        page = PAGE["even-odd and lens"]
        self.assertEqual(shown(text, page, 260, H - 250), 0)
        self.assertIsNone(shown(text, page, 160, H - 250))
        self.assertIsNone(shown(text, page, 360, H - 250))

    def test_the_crescents_are_even_odd(self):
        m = placed(300, 0, 0, 200, 110, 500)
        text = record(PAGE["even-odd and lens"], [(m, [
            ("e", [circle(220, 600, 80), circle(300, 600, 80)])], [])])
        page = PAGE["even-odd and lens"]
        self.assertIsNone(shown(text, page, 260, H - 600))
        self.assertEqual(shown(text, page, 160, H - 600), 0)
        self.assertEqual(shown(text, page, 360, H - 600), 0)

    def test_off_the_page_offers_nothing(self):
        text = record(PAGE["off page"], [(placed(200, 0, 0, 150, -36, 600),
                                          [], [])])
        self.assertIsNone(shown(text, PAGE["off page"], -10, H - 650))
        self.assertEqual(shown(text, PAGE["off page"], 10, H - 650), 0)

    def test_the_topmost_image_wins(self):
        text = record(PAGE["overlap"], [
            (placed(250, 0, 0, 180, 100, 420), [], []),
            (placed(250, 0, 0, 180, 250, 320), [], [])])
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
            square(150 + dx, 150 + dy, 250 + dx, 250 + dy, reverse)])], [])])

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


class TestOffVisibleText(unittest.TestCase):
    """Rows 2.5 and 2.6: Q11 (b), through the text gate's own span_at and
    SNAP, against the visible runs the scan recorded on the image."""

    def test_a_label_hides_image_and_beside_it_shows(self):
        page = PAGE["label"]
        m = placed(300, 0, 0, 200, 100, 450)
        label = (150, H - 554, 205, H - 537)    # "the sun", 14 pt
        text = record(page, [(m, [], [label])])
        self.assertIsNone(shown(text, page, 170, H - 545))
        # Within the snap below it: still text.
        self.assertIsNone(shown(text, page, 170, label[3] + 0.5 * 17))
        self.assertEqual(shown(text, page, 170, label[3] + 0.7 * 17), 0)
        self.assertEqual(shown(text, page, 300, H - 600), 0)

    def test_ocr_words_offer_image_when_only_a_footer_is_visible(self):
        """The scan records visible text only (fillText, alpha > 0): the
        invisible OCR layer is not among the runs, so a visible footer line
        leaves Image over every OCR word (V4). Fed every line of the page,
        as text_near would be, the words hide it."""
        page = PAGE["ocr footer"]
        m = placed(612, 0, 0, 792, 0, 0)
        footer = (72, H - 37, 400, H - 28)
        ocr_word = (50, H - 744, 90, H - 733)
        visible_only = record(page, [(m, [], [footer])])
        self.assertEqual(shown(visible_only, page, 70, H - 738), 0)
        self.assertIsNone(shown(visible_only, page, 100, H - 32))
        every_line = record(page, [(m, [], [footer, ocr_word])])
        self.assertIsNone(shown(every_line, page, 70, H - 738))


class TestLayers(unittest.TestCase):
    """Row 2.7: wherever a layer covers the point, no picture (C19)."""

    def test_a_masked_full_page_foreground_hides_image_everywhere(self):
        page = PAGE["mrc smask"]
        full = placed(612, 0, 0, 792, 0, 0)
        text = record(page, [(full, [], []), (full, [], [])],
                      layers=[corners(full)])
        for x, y in ((450, 150), (100, 400), (600, 780)):
            self.assertIsNone(shown(text, page, x, y), (x, y))

    def test_a_strip_stencil_hides_only_where_it_lies(self):
        page = PAGE["mrc strip"]
        photo = placed(400, 0, 0, 320, 100, 300)
        strip = corners(placed(300, 0, 0, 50, 150, 430))
        text = record(page, [(photo, [], [])], layers=[strip])
        self.assertIsNone(shown(text, page, 200, H - 455))
        self.assertEqual(shown(text, page, 200, H - 350), 0)


if __name__ == "__main__":
    unittest.main()

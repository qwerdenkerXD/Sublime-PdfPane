"""Copy > Image's scan with the real mutool: renderer._PICTURES_JS and
MuPdfBackend.pictures (design v4.1 on v4, S3, with v4.1 8).

Every truth here is the fixture's own: build-picture-fixtures.py says where
each image is put and how it is cut, and test_pictures.py reads the same
PAGE. Where the truth is what the page SHOWS, it is read off a render of
the page, never off the scan (the instrument must be able to see what it
reports absent).
"""

import os
import re
import resource
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "core"))

import pdftext
import pictures
import renderer
from test_pictures import PAGE, PICTURES, SLOW, DEEPARR, BUILDER
from test_renderer import MUPDF, decode_rgb_png, needs_mupdf

H = BUILDER.PAGE_H
ALL_PAGES = sorted(PAGE.values())


def scratch():
    return tempfile.mkdtemp(prefix="picture scan ")


def encrypted(src, folder, user, owner):
    """An aes-128 copy of `src` in `folder` (mutool clean, as
    export_probe.py makes them)."""
    path = os.path.join(folder, "locked.pdf")
    renderer.run(MUPDF.argv("mutool", "clean", "-E", "aes-128", "-U", user,
                            "-O", owner, MUPDF.path(src), MUPDF.path(path)))
    return path


def raw_records(pdf, pages, script=None, password=None):
    """(rc, stdout, stderr, the job's file or None) of one run of the scan
    script -- the product's, or a variant of it -- into a folder of ours."""
    folder = scratch()
    try:
        rc, out, err = MUPDF._run_js(script or renderer._PICTURES_JS, pdf,
                                     [MUPDF.path(folder)] + list(pages),
                                     password=password)
        path = os.path.join(folder, pictures.JOB_RECORD)
        text = None
        if os.path.exists(path):
            with open(path, encoding="utf-8", newline="") as f:
                text = f.read()
        return rc, out, err, text
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def states_of(pdf, pages, script=None):
    """{page: state} of one job of the script, as parse_job reads it."""
    states = pictures.parse_job(raw_records(pdf, pages, script)[3], pages)
    assert states is not None, "no answer for %r" % (pages,)
    return dict(zip(pages, states))


def variant(old, new):
    """_PICTURES_JS with one line changed; the line must be there once."""
    script = renderer._PICTURES_JS
    assert script.count(old) == 1, old
    return script.replace(old, new)


class _Scanned(unittest.TestCase):
    """The whole of pictures.pdf, scanned once by the product."""

    @classmethod
    def setUpClass(cls):
        cls.states = MUPDF.pictures(PICTURES, ALL_PAGES) if MUPDF else {}

    def state(self, name):
        state = self.states[PAGE[name]]
        self.assertIsInstance(state, pictures.Scanned, name)
        return state

    def assertBox(self, box, expected, tol=0.5):
        self.assertEqual(len(box), 4)
        for got, want in zip(box, expected):
            self.assertLessEqual(abs(got - want), tol,
                                 "box %r, expected %r" % (box, expected))


@needs_mupdf
class TestWhereTheImagesAre(_Scanned):
    """Rows 3.1-3.4: boxes to half a point (A3), the page and the masks
    (A5), the soft mask's placeholder (V5), the group alphas (V2)."""

    def test_every_page_answers(self):
        self.assertEqual(sorted(self.states), ALL_PAGES)

    def test_clipped_boxes_are_walked_not_bounded(self):
        # 3.1: getBounds overstates these by up to 10 pt (A3).
        self.assertBox(self.state("axis clip").placements[0].box,
                       (150, H - 620, 270, H - 520))
        circle, ellipse = self.state("circle and ellipse").placements
        self.assertBox(circle.box, (120, H - 680, 280, H - 520))
        self.assertBox(self.state("upright").placements[0].box,
                       (100, H - 692, 356, H - 500))

    def test_off_the_page_is_cut_to_the_page(self):
        # 3.2: no page clip in the display list (A5).
        self.assertBox(self.state("off page").placements[0].box,
                       (0, H - 750, 164, H - 600))

    def test_an_image_inside_a_mask_definition_is_no_placement(self):
        # 3.2: but it is counted, so the copy finds the other at z 1 (W8).
        placements = self.state("mask definition").placements
        self.assertEqual([p.z for p in placements], [1])
        self.assertBox(placements[0].box, (300, H - 350, 500, H - 200))

    def test_a_soft_mask_s_popclip_pops_its_placeholder(self):
        # 3.3: clip A, a soft-masked group, then the image in A (V5).
        self.assertBox(self.state("mask then clip").placements[0].box,
                       (100, H - 300, 300, H - 100))

    def test_group_alphas(self):
        # 3.4: the group's alpha is beginGroup's fifth argument (V2).
        half, whole, faded = self.state("group alpha").placements
        self.assertEqual((half.group_alpha, whole.group_alpha,
                          faded.group_alpha), (0.5, 1.0, 1.0))
        self.assertEqual((half.alpha_cheap, whole.alpha_cheap,
                          faded.alpha_cheap), (True, False, True))

    def test_what_can_have_alpha_without_a_decode(self):
        smask, keyed, masked, decoded, onebit, indexed, cmyk, jpx = \
            self.state("formats").placements
        self.assertTrue(smask.alpha_cheap and keyed.alpha_cheap
                        and masked.alpha_cheap)
        for p in (decoded, onebit, indexed, cmyk):
            self.assertFalse(p.alpha_cheap, p)
        # The stated gap (design v3 2.5): a JPX with alpha reads opaque
        # here; the copy decodes it.
        self.assertFalse(jpx.alpha_cheap)

    def test_the_turned_and_rotated_pages(self):
        self.assertBox(self.state("rotate 90").placements[0].box,
                       (500, 100, 692, 356))
        self.assertBox(self.state("turned 90").placements[0].box,
                       (150, H - 600, 342, H - 344))


def render_page(page, width=612):
    """(w, h, rows of (r, g, b)) of a page of pictures.pdf at 1 px per pt."""
    png = MUPDF.render(PICTURES, [page], width, page_count=len(PAGE))[page]
    return decode_rgb_png(png)


@needs_mupdf
class TestTheScanAgreesWithThePage(_Scanned):
    """Row 2.3 against the page itself: at every point of a grid, the point
    test answers an image exactly where the render shows one (its pixels
    are never paper white) -- the clip cases, cut to a margin of the edge
    for the 0.1 pt flattening and the anti-aliasing."""

    CASES = ("axis clip", "30 degrees", "rotated clip", "circle and ellipse",
             "even-odd and lens", "donuts", "upright", "turned 90")

    def test_every_clip_case(self):
        for name in self.CASES:
            state = self.state(name)
            width, height, rows = render_page(PAGE[name])
            wrong = []
            for y in range(2, height - 2, 4):
                for x in range(2, width - 2, 4):
                    painted = [tuple(rows[y + dy][x + dx]) != (255, 255, 255)
                               for dx in (-2, 0, 2) for dy in (-2, 0, 2)]
                    if all(painted) == any(painted):    # not at an edge
                        hit = pictures.picture_at(state, x + 0.5, y + 0.5)
                        if (hit is not None) != painted[4]:
                            wrong.append((x, y))
            self.assertEqual(wrong, [], "%s: %d points disagree, e.g. %r"
                             % (name, len(wrong), wrong[:5]))


@needs_mupdf
class TestLazyHandlers(unittest.TestCase):
    """Row 3.5: handlers armed at the page's first image give the records
    armed ones give, and a page with no image makes no text call (A4)."""

    def test_lazy_equals_eager(self):
        lazy = raw_records(PICTURES, ALL_PAGES)[3]
        eager = raw_records(PICTURES, ALL_PAGES,
                            variant("var LAZY = true;", "var LAZY = false;"))[3]
        self.assertIsNotNone(pictures.parse_job(lazy, ALL_PAGES))
        self.assertEqual(lazy, eager)

    def test_a_vector_only_page_makes_no_text_call(self):
        page = PAGE["vector only"]
        counted = variant("var TRACE = false;", "var TRACE = true;")
        out = raw_records(PICTURES, [page], counted)[1]
        self.assertIn("N %d fillText 0" % page, out)
        eager = counted.replace("var LAZY = true;", "var LAZY = false;")
        calls = re.search(r"N %d fillText (\d+)" % page,
                          raw_records(PICTURES, [page], eager)[1])
        self.assertGreater(int(calls.group(1)), 0)


@needs_mupdf
class TestVisibleText(_Scanned):
    """Rows 3.6 and 3.7: visible text is fillText with alpha > 0 (V4, V7),
    drawn on the image or, for an image that can have alpha, before it in
    its box -- counted with the same z (W8)."""

    def runs(self, name):
        return [p.runs for p in self.state(name).placements]

    def test_an_invisible_ocr_layer_is_not_text(self):
        self.assertEqual(self.runs("ocr"), [[]])
        self.assertEqual(self.runs("alpha-0 text"), [[]])

    def test_but_the_visible_footer_is(self):
        runs = self.runs("ocr footer")[0]
        self.assertEqual(len(runs), 4)
        self.assertLess(abs(runs[1] - (H - 30 - 7 * 0.8)), 0.5)

    def test_text_drawn_before_a_transparent_watermark(self):
        for name in ("watermark", "logo watermark"):
            runs = self.runs(name)[0]
            self.assertEqual(len(runs) // 4, 10, name)
            # Each line whole: from the text's left edge across the box.
            self.assertTrue(all(abs(runs[k] - 100) < 0.5
                                for k in range(0, len(runs), 4)), name)

    def test_the_label_and_the_body_text(self):
        self.assertEqual(len(self.runs("label")[0]) // 4, 1)
        # pdfTeX's words, set apart by TJ offsets: a run per word.
        self.assertEqual(len(self.runs("body text")[0]) // 4, 25 * 8)


@needs_mupdf
class TestAHandlerThatThrows(unittest.TestCase):
    """Row 3.8: an error in any handler makes its page an error, with no
    partial records, and the next page is scanned (W8)."""

    def test_the_page_says_so(self):
        label, upright = PAGE["label"], PAGE["upright"]
        script = variant("\t\tcalls++;\n",
                         "\t\tcalls++;\n\t\tif (n == %d) null.boom();\n"
                         % label)
        states = states_of(PICTURES, [label, upright], script)
        self.assertIsInstance(states[label], pictures.Failed)
        self.assertTrue(states[label].reason.startswith("handler fillText: "),
                        states[label].reason)
        self.assertIsInstance(states[upright], pictures.Scanned)


def verdicts(boxes, points):
    """span_at's verdict, text or not, at each point -- against the boxes
    near enough to decide it: a box further than twice the tallest box's
    height scores above SNAP, whatever it is. The boxes are kept in cells of
    that size, and a point asks its own cell and the eight around it."""
    reach = 2 * max(boxes[k + 3] - boxes[k + 1]
                    for k in range(0, len(boxes), 4))
    cells = {}
    for k in range(0, len(boxes), 4):
        x0, y0, x1, y1 = boxes[k:k + 4]
        for cx in range(int((x0 - reach) // reach), int((x1 + reach) // reach) + 1):
            for cy in range(int((y0 - reach) // reach),
                            int((y1 + reach) // reach) + 1):
                cells.setdefault((cx, cy), []).append(k)
    out = []
    for x, y in points:
        near = []
        for k in cells.get((int(x // reach), int(y // reach)), ()):
            near.extend(boxes[k:k + 4])
        out.append(pdftext.span_at(near, x, y) is not None)
    return out


def probe_points(boxes):
    """Where a run and its glyphs could disagree: around every glyph box,
    at and beside the snap's edge, over its ends and over the gap to its
    neighbour."""
    points = []
    for k in range(0, len(boxes), 4):
        x0, y0, x1, y1 = boxes[k:k + 4]
        h = y1 - y0
        for fx in (0.0, 0.5, 1.0):
            x = x0 + fx * (x1 - x0)
            for f in (0.5, 0.58, 0.59, 0.6, 0.61, 0.7):
                points.append((x, y0 - f * h))
                points.append((x, y1 + f * h))
        for f in (0.1, 0.3, 0.59, 0.61):
            points.append((x1 + f * h, (y0 + y1) / 2))
        # Over the gap after it, where a run's edge is straight and the
        # glyphs' snap is two rounded corners.
        for fx in (0.05, 0.1, 0.15, 0.2, 0.3):
            for f in (0.55, 0.58, 0.59, 0.6):
                points.append((x1 + fx * h, y0 - f * h))
                points.append((x1 + fx * h, y1 + f * h))
    return points


@needs_mupdf
class TestRunsAreGlyphs(unittest.TestCase):
    """Row 3.9: the runs give span_at the verdicts the glyphs give (W6),
    and the letterhead's records stay small."""

    def test_the_same_verdicts(self):
        glyphs = variant("if (run && Math.abs(run[1] - b[1]) < 0.01",
                         "if (false && run && Math.abs(run[1] - b[1]) < 0.01")
        for name in ("label", "body text", "letterhead", "watermark"):
            page = PAGE[name]
            as_runs = states_of(PICTURES, [page])[page].placements[-1].runs
            as_glyphs = states_of(PICTURES, [page],
                                  glyphs)[page].placements[-1].runs
            self.assertGreater(len(as_glyphs), len(as_runs), name)
            points = probe_points(as_glyphs)
            self.assertEqual(verdicts(as_runs, points),
                             verdicts(as_glyphs, points), name)

    def test_the_letterhead_s_records_are_under_2_kb(self):
        text = raw_records(PICTURES, [PAGE["letterhead"]])[3]
        self.assertLess(len(text.encode("utf-8")), 2048)


@needs_mupdf
class TestLayers(_Scanned):
    """Row 3.10: each MRC shape is a layer (C19, W1, W2)."""

    def test_the_masked_foregrounds(self):
        for name in ("mrc smask", "mrc mask"):
            state = self.state(name)
            self.assertEqual(len(state.layers), 1, name)
            self.assertIsNone(pictures.picture_at(state, 450, 150), name)

    def test_the_stencils_on_a_photo(self):
        strip = self.state("mrc strip")
        self.assertIsNone(pictures.picture_at(strip, 200, H - 455))
        self.assertIsNotNone(pictures.picture_at(strip, 200, H - 350))
        self.assertIsNone(pictures.picture_at(self.state("mrc page"),
                                              300, H - 180))

    def test_a_stencil_logo_on_paper_is_no_layer(self):
        self.assertEqual(self.state("logo watermark").layers, ())


class KillsOnStart:
    """A runner that SIGKILLs the real scan as soon as it has started -- no
    clock decides anything (W7) -- and reports the run as `report`: the
    process's own return code (None), a timeout, or an rc of its choosing.
    Every call's pages are kept."""

    def __init__(self, report=None):
        self.report = report
        self.calls = []

    def run(self, argv, timeout=120):
        folder = next(a for a in argv
                      if os.path.basename(a).startswith(renderer.SCAN_PREFIX))
        self.calls.append([int(a) for a in argv[argv.index(folder) + 1:]])
        process = subprocess.Popen(argv, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE)
        process.kill()
        out, err = process.communicate()
        if self.report == "timeout":
            return -1, b"", renderer._timeout_said(timeout, argv)
        if self.report is not None:
            return self.report, b"", ""
        return process.returncode, out, renderer._decode(err)


@needs_mupdf
class TestStops(unittest.TestCase):
    """Rows 3.11-3.13b: the real scan, real kills, no clock. A job that
    does not end with its D answers for no page, and says how it stopped
    (design v4.1 8)."""

    def stopped(self, pages, runner=None, backend=None):
        found = (backend or MUPDF).pictures(SLOW, pages, runner=runner)
        self.assertIsInstance(found, pictures.Stopped)
        return found

    def test_a_job_killed_at_its_start_answers_nothing(self):
        # 3.11
        runner = KillsOnStart()
        found = self.stopped([1, 2, 3], runner)
        self.assertEqual(runner.calls, [[1, 2, 3]])
        self.assertEqual(found.kind, pictures.Stopped.CRASH)

    def test_a_one_page_job_killed_is_a_crash(self):
        # 3.12
        found = self.stopped([2], KillsOnStart())
        self.assertEqual(found.kind, pictures.Stopped.CRASH)
        self.assertIn("signal 9", found.reason)

    def test_a_one_page_job_out_of_clock_is_a_timeout(self):
        # 3.13
        found = self.stopped([2], KillsOnStart("timeout"))
        self.assertEqual(found.kind, pictures.Stopped.TIMEOUT)

    def test_a_tool_that_does_not_start_is_a_launch_failure(self):
        # 3.13b (M1): through run(), and through a KillableRunner
        broken = renderer.MuPdfBackend({"mutool": renderer.ToolSpec(
            "mutool", ["/nonexistent/mutool"], "native", "1.23.10")})
        for runner in (None, renderer.KillableRunner()):
            found = self.stopped([1], runner, broken)
            self.assertEqual(found.kind, pictures.Stopped.LAUNCH, runner)
            self.assertTrue(found.machine_s)

    def test_a_kill_reported_as_9_or_15_is_the_machine_s(self):
        # M1: wsl.exe reports SIGKILL as 9 and SIGTERM as 15
        for rc in (9, 15):
            found = self.stopped([1], KillsOnStart(rc))
            self.assertEqual(found.kind, pictures.Stopped.KILLED, rc)
            self.assertTrue(found.machine_s)
        self.assertFalse(self.stopped([1], KillsOnStart(137)).machine_s)

    def test_a_cancel_is_a_stop_of_its_own(self):
        runner = renderer.KillableRunner()
        runner.cancel()
        found = self.stopped([1], runner)
        self.assertEqual(found.kind, pictures.Stopped.CANCEL)

    def test_a_job_s_answer_is_never_an_earlier_job_s(self):
        # W5: the same page asked again, and stopped this time
        self.assertIsInstance(MUPDF.pictures(PICTURES, [1])[1],
                              pictures.Scanned)
        found = MUPDF.pictures(PICTURES, [1], runner=KillsOnStart())
        self.assertIsInstance(found, pictures.Stopped)

    def test_the_folder_goes_with_the_job(self):
        before = set(os.listdir(renderer.scratch_folder()))
        self.stopped([1, 2], KillsOnStart())
        MUPDF.pictures(PICTURES, [1])
        self.assertEqual(set(os.listdir(renderer.scratch_folder())) - before,
                         set())

    def test_a_page_mutool_refuses_is_its_own_error(self):
        # 3.14: deeparr.pdf p. 2's stack overflow, between two that scan.
        found = MUPDF.pictures(DEEPARR, [1, 2, 3])
        self.assertIsInstance(found[1], pictures.Scanned)
        self.assertIsInstance(found[2], pictures.Failed)
        self.assertIn("stack overflow", found[2].reason)
        self.assertIsInstance(found[3], pictures.Scanned)


@needs_mupdf
class TestEncrypted(unittest.TestCase):
    """Row 3.15: the password reaches the scan (W3)."""

    def test_with_and_without_its_password(self):
        folder = scratch()
        try:
            locked = encrypted(PICTURES, folder, "secret", "owner")
            found = MUPDF.pictures(locked, [1], password="secret")
            self.assertEqual(len(found[1].placements), 1)
            with self.assertRaises(renderer.PasswordRequired):
                MUPDF.pictures(locked, [1])
        finally:
            shutil.rmtree(folder, ignore_errors=True)


_RSS_CHILD = r"""
import resource, sys
sys.path.insert(0, %(core)r)
import renderer
backend = renderer.detect_backend("mupdf")
found = backend.pictures(%(pdf)r, list(range(1, 31)))
assert len(found) == 30 and all(len(s.placements) == 1
                                for s in found.values()), found
print(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)
"""

_JPEGS_JS = r"""
for (var i = 1; i < scriptArgs.length; i++) {
	var pix = new Pixmap(ColorSpace.DeviceRGB, [0, 0, 4000, 3000], false);
	pix.clear(20 + i * 7);
	pix.saveAsJPEG(scriptArgs[0] + "/j" + scriptArgs[i] + ".jpg", 75);
}
"""


def large_jpegs(folder, count=30):
    """A PDF of `count` pages, each one distinct 4000 x 3000 JPEG, made at
    test time (V3's measurement: 79 ms and 88 MB without a decode, 1.14 GB
    with one)."""
    MUPDF._run_js(_JPEGS_JS, None, [MUPDF.path(folder)]
                  + [str(n) for n in range(1, count + 1)])
    pdf = BUILDER.Pdf()
    for n in range(1, count + 1):
        with open(os.path.join(folder, "j%d.jpg" % n), "rb") as f:
            jpeg = pdf.stream(b"/Type/XObject/Subtype/Image/Width 4000"
                              b"/Height 3000/ColorSpace/DeviceRGB"
                              b"/BitsPerComponent 8/Filter/DCTDecode",
                              f.read(), deflate=False)
        pdf.page(b"q 600 0 0 450 6 170 cm /J Do Q",
                 b"<</XObject<</J %d 0 R>>>>" % jpeg)
    path = os.path.join(folder, "jpegs.pdf")
    pdf.save(path)
    return path


@needs_mupdf
@unittest.skipIf(os.name == "nt", "ru_maxrss is POSIX")
class TestNothingIsDecoded(unittest.TestCase):
    """Row 3.16: the scan decodes no image (V3), measured in a fresh Python
    child, whose RUSAGE_CHILDREN holds only its own mutool (W12)."""

    def test_peak_rss_under_200_mb(self):
        folder = scratch()
        try:
            pdf = large_jpegs(folder)
            done = subprocess.run(
                [sys.executable, "-c", _RSS_CHILD % {
                    "core": os.path.join(os.path.dirname(HERE), "core"),
                    "pdf": pdf}], capture_output=True, text=True,
                timeout=300)
            self.assertEqual(done.returncode, 0, done.stderr)
            peak_kb = int(done.stdout.split()[-1])
            self.assertLess(peak_kb, 200 * 1024, "%d MB" % (peak_kb // 1024))
        finally:
            shutil.rmtree(folder, ignore_errors=True)


@needs_mupdf
class TestMutoolQuirksPinned(unittest.TestCase):
    """Row 3.18's runs: what the scan is built around, on 1.23.10."""

    def test_page_run_gets_no_callbacks_and_the_display_list_does(self):
        script = renderer._OPEN_JS + r"""
var page = doc.loadPage(0), n = 0, m = 0;
var count = { fillImage: function () { n++; } };
page.run(count, Matrix.identity);
page.toDisplayList(false).run({ fillImage: function () { m++; } }, Matrix.identity);
print("page.run " + n + " list " + m);
"""
        rc, out, err = MUPDF._run_js(script, PICTURES)
        self.assertIn("page.run 0 list 1", out)

    def test_a_begintile_handler_breaks_mutool_on_the_tile_page(self):
        script = renderer._OPEN_JS + r"""
doc.loadPage(%d).toDisplayList(false).run({ beginTile: function () { return 0; },
	fillImage: function () {} }, Matrix.identity);
print("survived");
""" % (PAGE["tiles"] - 1)
        rc, out, err = MUPDF._run_js(script, PICTURES)
        self.assertNotIn("survived", out)
        self.assertNotEqual(rc, 0)
        # And the scan, which never defines it, reads the page.
        found = MUPDF.pictures(PICTURES, [PAGE["tiles"]])
        self.assertIsInstance(found[PAGE["tiles"]], pictures.Scanned)


_FREE_TEXT_JS = renderer._OPEN_JS + r"""
var page = doc.loadPage(0);
var note = page.createAnnotation("FreeText");
note.setRect([120, 150, 320, 200]);
note.setContents("a note typed over the photo");
note.update();
saveIncremental();
"""


@needs_mupdf
class TestMarksAreNotTheContent(unittest.TestCase):
    """Row 3.20, built first (design v4.1 8): the scan reads the page
    without its annotations (toDisplayList(false)), so a page's records are
    the same bytes before and after marks are written over its image (U1,
    C32) -- branch A, and flush_pending re-stamps every record (S8).

    PdfPane's own marks -- a highlight, a note -- paint no image and no
    text, so they leave the records alone however the page is read
    (measured: equal with annotations read, too). The fixture's marked page
    adds a FreeText over the same image, whose text is visible text on the
    image when annotations are read: that is what tells the two apart."""

    def test_our_own_marks_written_over_the_image(self):
        folder = scratch()
        try:
            path = os.path.join(folder, "marked.pdf")
            shutil.copy(PICTURES, path)
            before = raw_records(path, [1])[3]
            MUPDF.write_annotations(path, [
                renderer.PageAnnotation(0, "Highlight",
                                        [(120.0, 150.0, 300.0, 170.0)]),
                renderer.PageAnnotation(0, "Text",
                                        [(200.0, 200.0, 220.0, 220.0)],
                                        "a note on the photo")])
            self.assertEqual(len([a for a in MUPDF.annotations(path)
                                  if a.page == 0]), 2)
            self.assertEqual(raw_records(path, [1])[3], before)
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def test_the_marked_page_reads_as_its_unmarked_twin(self):
        marked = PAGE["marked"]
        plain = raw_records(PICTURES, [PAGE["upright"]])[3]
        under_marks = raw_records(PICTURES, [marked])[3]
        self.assertIsNotNone(plain)
        self.assertEqual(under_marks.replace("P %d " % marked, "P 1 ", 1),
                         plain)


if __name__ == "__main__":
    unittest.main()

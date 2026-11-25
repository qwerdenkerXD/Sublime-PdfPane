"""Printing's renderer half, with the real tools (T2, T4, T5, T6, T7a).

printing.py runs a print job inside the plugin host, where this suite cannot
go; everything it asks of the tools is here in renderer.py and is driven
below in the job's own order -- copy, prepare_print (the print rules and the
permission), geometry, print_chunk -- against tests/fixtures/print/, which
tests/fixtures/build-print-fixtures.py writes:

    annot-flags.pdf  red = Print flag, green = no flags, blue = NoView|Print
    links.pdf        two Link borders with no /F; links-f4.pdf with /F 4
    fid.pdf          p1 overprint, p2 K-only, p3 hairlines, p4 layers, p5 CMYK
    userunit.pdf     /UserUnit 10
    noprint.pdf      AES-256, printing not allowed

What "the same paper" means is counted the way tools/print/colours.py
counts it: pixels clearly red, green or blue.
"""

import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "core"))
sys.path.insert(0, os.path.join(HERE, "fixtures"))

import printout
import renderer as R
from test_renderer import (INHERITED, MUPDF, MUPDF_WHY, POPPLER, POPPLER_WHY,
                           decode_rgb_png, make_hybrid)
from mkpdf import build

PRINT_FIXTURES = os.path.join(HERE, "fixtures", "print")
VERIFY = os.path.join(HERE, "fixtures", "verify.pdf")

needs_mupdf = unittest.skipIf(MUPDF is None,
                              "mutool not available: %s" % MUPDF_WHY)
needs_poppler = unittest.skipIf(
    POPPLER is None or not POPPLER.can_print(),
    "poppler with pdftocairo not available: %s"
    % (POPPLER_WHY or "no pdftocairo"))


def fixture(name):
    return os.path.join(PRINT_FIXTURES, name)


def image_png(path):
    """A printed page as PNG bytes: a Poppler page already is one; a MuPDF
    JPEG is decoded by MuPDF itself, pixel for pixel."""
    if path.endswith(".png"):
        with open(path, "rb") as f:
            return f.read()
    fd, js = tempfile.mkstemp(suffix=".js")
    with os.fdopen(fd, "w") as f:
        f.write("new Image(scriptArgs[0]).toPixmap()"
                ".saveAsPNG(scriptArgs[1]);\n")
    out = path + ".decoded.png"
    try:
        subprocess.run(["mutool", "run", js, path, out], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        with open(out, "rb") as f:
            return f.read()
    finally:
        os.unlink(js)
        if os.path.exists(out):
            os.unlink(out)


def colours(png):
    """(red, green, blue) pixel counts, as tools/print/colours.py counts."""
    _w, _h, rows = decode_rgb_png(png)
    red = green = blue = 0
    for row in rows:
        for r, g, b in row:
            if r > 180 and g < 90 and b < 90:
                red += 1
            if b > 180 and r < 90 and g < 90:
                blue += 1
            if g > 120 and r < 90 and b < 90:
                green += 1
    return red, green, blue


class PrintRun:
    """One print job's renderer half, in the job's order, in a temp dir."""

    def __init__(self, backend, pdf, password=None):
        self.backend = backend
        self.dir = tempfile.mkdtemp(prefix="pdfpane-print-test-")
        self.source = os.path.join(self.dir, "source.pdf")
        shutil.copyfile(pdf, self.source)
        self.password = password
        self.runner = R.KillableRunner()
        self.may_print = backend.prepare_print(self.runner, self.source,
                                               password)
        self.boxes = backend.geometry(self.source, password)
        self.reasons = {}

    def draw(self, pages, dpi=72.0):
        scaled = [(p, dpi, 1) for p in pages]
        for k, (c_dpi, chunk, _px) in enumerate(R.print_chunks(
                scaled, contiguous=self.backend.name == "poppler")):
            self.reasons.update(self.backend.print_chunk(
                self.runner, self.source, self.dir, chunk, c_dpi,
                self.password, key=k))
        return self

    def image(self, page):
        return os.path.join(self.dir, "page-%04d.%s"
                            % (page, self.backend.print_ext))

    def colours(self, page):
        return colours(image_png(self.image(page)))

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)


class _Runs(unittest.TestCase):

    def run_print(self, backend, pdf, pages=(1,), dpi=72.0, password=None):
        run = PrintRun(backend, pdf, password).draw(list(pages), dpi)
        self.addCleanup(run.close)
        return run


# ------------------------------------------------------------------- T2

class TestPrintScale(unittest.TestCase):
    """T2: the area cap, the side cap, A4 untouched, degenerate boxes."""

    def test_a4_is_300_dpi_untouched(self):
        self.assertEqual(R.print_scale(595.276, 841.89), (300.0, 2481, 3508))

    def test_the_area_cap(self):
        for w, h in ((612, 20000), (2384, 3370), (14400, 14400),
                     (3370.39, 4767.87)):
            dpi, wp, hp = R.print_scale(w, h)
            self.assertLess(dpi, 300)
            self.assertLessEqual((wp + 1) * (hp + 1), R.MAX_RASTER_PIXELS)
            # And it is the largest such dpi, to the hundredth.
            up = dpi + 0.01
            self.assertGreater((R._print_px(w, up) + 1) *
                               (R._print_px(h, up) + 1),
                               R.MAX_RASTER_PIXELS, (w, h))

    def test_the_side_cap(self):
        dpi, wp, hp = R.print_scale(10, 300000)
        self.assertLessEqual(hp + 1, R.MAX_PRINT_SIDE)
        self.assertGreater(R._print_px(300000, dpi + 0.01) + 1,
                           R.MAX_PRINT_SIDE)
        self.assertLessEqual(wp * hp, R.MAX_RASTER_PIXELS)

    def test_degenerate_boxes(self):
        for w, h in ((0, 100), (100, 0), (-5, 100), (0, 0)):
            self.assertEqual(R.print_scale(w, h), (300.0, 0, 0))

    def test_the_pixels_are_the_tools_own(self):
        # The arithmetic above is only worth something if the tools agree.
        for backend in (MUPDF, POPPLER):
            if backend is None:
                continue
            with self.subTest(backend=backend.name):
                run = PrintRun(backend, VERIFY)
                try:
                    run.draw([19], dpi=287.37)
                    png = image_png(run.image(19))
                    size = struct.unpack(">II", png[16:24])
                    box = run.boxes[18]
                    self.assertEqual(size, (R._print_px(box.w_pt, 287.37),
                                            R._print_px(box.h_pt, 287.37)))
                finally:
                    run.close()

    @needs_mupdf
    def test_a_capped_page_stays_inside_the_bound_when_drawn(self):
        folder = tempfile.mkdtemp(prefix="pdfpane-print-test-")
        self.addCleanup(shutil.rmtree, folder, True)
        pdf = os.path.join(folder, "tall.pdf")
        build(pdf, [dict(media="0 0 612 20000",
                         content="0 0 1 rg 0 0 612 20000 re f")])
        dpi, wp, hp = R.print_scale(612, 20000)
        out = os.path.join(folder, "p.pnm")
        subprocess.run(["mutool", "draw", "-q", "-c", "rgb", "-r",
                        R.dpi_arg(dpi), "-o", out, pdf, "1"], check=True,
                       stderr=subprocess.DEVNULL)
        with open(out, "rb") as f:
            m = re.match(rb"P6\s+(\d+)\s+(\d+)", f.read(32))
        drawn = int(m.group(1)), int(m.group(2))
        self.assertEqual(drawn, (wp, hp))
        self.assertLessEqual(drawn[0] * drawn[1], R.MAX_RASTER_PIXELS)


class TestChunks(unittest.TestCase):

    def test_four_pages_and_34_mpx_at_one_dpi(self):
        a4 = 2481 * 3508
        scaled = [(p, 300.0, a4) for p in range(1, 8)]
        self.assertEqual([c[1] for c in R.print_chunks(scaled)],
                         [[1, 2, 3], [4, 5, 6], [7]])
        small = [(p, 300.0, 1000) for p in range(1, 10)]
        self.assertEqual([c[1] for c in R.print_chunks(small)],
                         [[1, 2, 3, 4], [5, 6, 7, 8], [9]])
        mixed = [(1, 300.0, 1000), (2, 150.0, 1000), (3, 150.0, 1000)]
        self.assertEqual([c[1] for c in R.print_chunks(mixed)],
                         [[1], [2, 3]])

    def test_poppler_cuts_at_every_gap(self):
        scaled = [(p, 300.0, 1000) for p in (1, 3, 7, 8, 9)]
        self.assertEqual([c[1] for c in R.print_chunks(scaled, True)],
                         [[1], [3], [7, 8, 9]])
        self.assertEqual([c[1] for c in R.print_chunks(scaled)],
                         [[1, 3, 7, 8], [9]])

    def test_a_page_bigger_than_a_chunk_is_its_own(self):
        scaled = [(1, 300.0, 1000), (2, 100.0, 40000000), (3, 300.0, 1000)]
        self.assertEqual([c[1] for c in R.print_chunks(scaled)],
                         [[1], [2], [3]])

    def test_the_memory_budget(self):
        self.assertTrue(R.may_start([], 40000000))      # alone, always
        self.assertTrue(R.may_start([], 90000000))
        self.assertFalse(R.may_start([20000000], 40000000))
        self.assertTrue(R.may_start([10000000, 20000000], 20000000))
        self.assertFalse(R.may_start([10000000, 20000000], 20000001))

    def test_the_range_thresholds(self):
        # His decision, 2026-10-16, from the dev rig's J6: the prompt asks
        # for more than this many pages.
        self.assertEqual(R.MuPdfBackend.print_threshold, 30)
        self.assertEqual(R.PopplerBackend.print_threshold, 15)

    def test_the_timeout(self):
        self.assertEqual(R.chunk_timeout(0), 120.0)
        self.assertEqual(R.chunk_timeout(10000000), 150.0)


# ------------------------------------------------------------------- T4

class TestSamePaperOnBothBackends(_Runs):
    """T4: the print rules give the same paper on both backends."""

    def backends(self):
        return [b for b in (MUPDF, POPPLER)
                if b is not None and b.can_print()]

    def test_annotation_flags(self):
        # red has the Print flag, green none, blue NoView|Print: on paper
        # red and blue, never green.
        for backend in self.backends():
            with self.subTest(backend=backend.name):
                red, green, blue = self.run_print(
                    backend, fixture("annot-flags.pdf")).colours(1)
                self.assertGreater(red, 3000)
                self.assertEqual(green, 0)
                self.assertGreater(blue, 3000)

    def test_links_without_a_print_flag_leave_no_border(self):
        for backend in self.backends():
            with self.subTest(backend=backend.name):
                red, _g, blue = self.run_print(
                    backend, fixture("links.pdf")).colours(1)
                self.assertEqual((red, blue), (0, 0))

    @needs_mupdf
    def test_mupdf_overprint_shows_green(self):
        _r, green, _b = self.run_print(MUPDF, fixture("fid.pdf")).colours(1)
        self.assertGreater(green, 5000)

    @needs_mupdf
    def test_mupdf_hairlines_have_a_solid_core(self):
        # fid.pdf p3: lines of 0, 0.05, 0.1, 0.25 and 0.5 pt at 300 dpi.
        # Without -l 1.5 the four thinnest come out 187, 170, 118 and 67
        # at their darkest -- grey dots on paper. With it, 0, 0, 0 and 16.
        run = self.run_print(MUPDF, fixture("fid.pdf"), pages=[3], dpi=300)
        _w, h, rows = decode_rgb_png(image_png(run.image(3)))
        darkest = []
        for i in range(4):
            y = h - int(round((30 + 35 * i) * 300 / 72.0))
            band = rows[max(0, y - 6):y + 6]
            darkest.append(min(min(px) for row in band
                               for px in row[100:1100]))
        self.assertEqual(darkest[:3], [0, 0, 0], darkest)
        self.assertLessEqual(darkest[3], 32, darkest)

    @needs_mupdf
    def test_mupdf_layers_follow_the_print_state(self):
        # p4: red is PrintState OFF (ViewState ON), blue the reverse.
        red, _g, blue = self.run_print(MUPDF, fixture("fid.pdf"),
                                       pages=[4]).colours(4)
        self.assertEqual(red, 0)
        self.assertGreater(blue, 10000)

    @needs_mupdf
    def test_mupdf_reads_the_user_unit(self):
        run = self.run_print(MUPDF, fixture("userunit.pdf"))
        self.assertEqual((run.boxes[0].w_pt, run.boxes[0].h_pt),
                         (1000.0, 500.0))

    # Poppler's residues (README, R3), pinned so a change is noticed.

    @needs_poppler
    def test_poppler_prints_a_printable_links_border(self):
        red, _g, blue = self.run_print(POPPLER,
                                       fixture("links-f4.pdf")).colours(1)
        self.assertGreater(red, 100)
        self.assertGreater(blue, 100)

    @needs_mupdf
    def test_and_mupdf_does_not(self):
        red, _g, blue = self.run_print(MUPDF,
                                       fixture("links-f4.pdf")).colours(1)
        self.assertEqual((red, blue), (0, 0))

    @needs_poppler
    def test_poppler_ignores_the_user_unit(self):
        run = self.run_print(POPPLER, fixture("userunit.pdf"))
        self.assertEqual((run.boxes[0].w_pt, run.boxes[0].h_pt),
                         (100.0, 50.0))

    @needs_poppler
    def test_poppler_layers_ignore_the_print_state(self):
        red, _g, blue = self.run_print(POPPLER, fixture("fid.pdf"),
                                       pages=[4]).colours(4)
        self.assertGreater(red, 10000)
        self.assertGreater(blue, 10000)


# ------------------------------------------------------------------- T5

def _show(path, what, password=None):
    argv = ["mutool", "show"] + (["-p", password] if password else []) + [
        path, what]
    return subprocess.run(argv, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL).stdout.decode("latin-1")


def _pixels72(path, pages, folder):
    """{page: (IHDR, pixels)} at 72 dpi, from one draw. The pixels are the
    PNG's IDAT decompressed: rows with their filter bytes, equal for equal
    images since the same mutool writes both."""
    os.makedirs(folder, exist_ok=True)
    subprocess.run(["mutool", "draw", "-q", "-r", "72", "-o",
                    os.path.join(folder, "p-%d.png"), path,
                    R.page_spec(pages)], stderr=subprocess.DEVNULL)
    found = {}
    for page in pages:
        with open(os.path.join(folder, "p-%d.png" % page), "rb") as f:
            raw = f.read()
        header, idat, i = b"", b"", 8
        while i < len(raw):
            length = struct.unpack(">I", raw[i:i + 4])[0]
            tag, body = raw[i + 4:i + 8], raw[i + 8:i + 8 + length]
            if tag == b"IHDR":
                header = body
            elif tag == b"IDAT":
                idat += body
            i += 12 + length
        found[page] = (header, zlib.decompress(idat))
    return found


@needs_mupdf
class TestBakingThePrintRules(unittest.TestCase):
    """T5: what baking changes, and what it must leave alone."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="pdfpane-print-test-")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def baked(self, src, password=None):
        copy = os.path.join(self.dir, "source.pdf")
        shutil.copyfile(src, copy)
        self.assertEqual(MUPDF.prepare_print(R.KillableRunner(), copy,
                                             password), copy)
        return copy

    def test_every_other_page_renders_pixel_identical(self):
        copy = self.baked(VERIFY)
        pages = [p for p in range(1, 71) if p != 69]   # 69: undrawable
        before = _pixels72(VERIFY, pages, os.path.join(self.dir, "a"))
        after = _pixels72(copy, pages, os.path.join(self.dir, "b"))
        for page in pages:
            self.assertEqual(before[page], after[page],
                             "verify.pdf page %d" % page)
        fid = self.baked(fixture("fid.pdf"))
        before = _pixels72(fixture("fid.pdf"), [1, 2, 3, 4, 5],
                           os.path.join(self.dir, "c"))
        after = _pixels72(fid, [1, 2, 3, 4, 5], os.path.join(self.dir, "d"))
        for page in (1, 2, 3, 5):
            self.assertEqual(before[page], after[page], "fid.pdf page %d"
                             % page)
        # And the instrument can see a difference: page 4's layers moved.
        self.assertNotEqual(before[4], after[4])

    def test_the_original_bytes_stay_at_the_head(self):
        copy = self.baked(fixture("annot-flags.pdf"))
        with open(fixture("annot-flags.pdf"), "rb") as f:
            original = f.read()
        with open(copy, "rb") as f:
            self.assertEqual(f.read(len(original)), original)

    def test_encryption_is_kept(self):
        locked = os.path.join(self.dir, "locked.pdf")
        subprocess.run(["mutool", "clean", "-E", "aes-256", "-U", "user",
                        "-O", "owner", fixture("annot-flags.pdf"), locked],
                       check=True, stderr=subprocess.DEVNULL)
        copy = self.baked(locked, password="user")
        info = subprocess.run(["pdfinfo", copy], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE)
        self.assertNotEqual(info.returncode, 0)        # needs the password
        self.assertIn("/Encrypt", _show(copy, "trailer", "user"))
        # And the rules took: green is now Hidden.
        run = PrintRun(MUPDF, copy, password="user").draw([1])
        try:
            red, green, blue = run.colours(1)
        finally:
            run.close()
        self.assertEqual(green, 0)
        self.assertGreater(red, 3000)

    def test_only_the_print_auto_state_goes_and_every_annotation_as_stays(
            self):
        src = os.path.join(self.dir, "states.pdf")
        ocg = {1000: "<< /Type /OCG /Name (a) /Usage << /Print << "
                     "/PrintState /OFF >> >> >>",
               1001: "<< /Type /Annot /Subtype /Widget /FT /Btn /Rect "
                     "[20 20 60 60] /F 4 /AS /On /AP << /N << /On 1003 0 R "
                     "/Off 1003 0 R >> >> >>",
               1002: "<< /Type /Annot /Subtype /Widget /FT /Btn /Rect "
                     "[80 20 120 60] /F 0 /AS /Off /AP << /N << /On 1003 0 R "
                     "/Off 1003 0 R >> >> >>",
               1003: "<< /Type /XObject /Subtype /Form /BBox [0 0 40 40] "
                     "/Length 0 >>\nstream\n\nendstream"}
        cat = ("/OCProperties << /OCGs [1000 0 R] /D << /AS [ << /Event "
               "/Print /OCGs [1000 0 R] /Category [/Print] >> ] >> >>")
        build(src, [dict(media="0 0 200 100", extra="/Annots [1001 0 R "
                         "1002 0 R]", content="")], ocg, cat)
        copy = self.baked(src)
        self.assertIn("/AS", _show(src, "trailer/Root/OCProperties/D"))
        self.assertNotIn("/AS", _show(copy, "trailer/Root/OCProperties/D"))
        self.assertIn("/OFF", _show(copy, "trailer/Root/OCProperties/D"))
        self.assertIn("/AS /On", _show(copy, "1001"))
        self.assertIn("/AS /Off", _show(copy, "1002"))
        # The flags moved, as the rules say: 1002 had no Print flag.
        self.assertRegex(_show(copy, "1002"), r"/F 2\b")
        self.assertRegex(_show(copy, "1001"), r"/F 4\b")

    def test_a_hybrid_copy_keeps_what_earlier_saves_wrote(self):
        """The bake is an incremental save too, so on a hybrid-reference
        file it hid whatever earlier saves had written that it did not
        rewrite itself (test_renderer's TestHybridReferenceFiles): here
        page 1's /Annots array, which lists the reader's saved note. The
        manual's links carry no Print flag, so the bake does save."""
        src = make_hybrid(INHERITED, os.path.join(self.dir, "hybrid.pdf"))
        MUPDF.write_annotations(src, [R.PageAnnotation(
            0, "Text", [(100.0, 100.0, 118.0, 118.0)], "saved before")])
        copy = self.baked(src)
        self.assertGreater(os.path.getsize(copy), os.path.getsize(src),
                           "the bake saved nothing, so tested nothing")
        self.assertIn("saved before", [a.contents for a in
                                       MUPDF.annotations(copy)
                                       if a.page == 0])

    def test_a_document_that_refuses_printing_is_refused(self):
        copy = os.path.join(self.dir, "source.pdf")
        shutil.copyfile(fixture("noprint.pdf"), copy)
        self.assertIsNone(MUPDF.prepare_print(R.KillableRunner(), copy))
        with open(fixture("noprint.pdf"), "rb") as a, open(copy, "rb") as b:
            self.assertEqual(a.read(), b.read())        # and left alone

    @needs_poppler
    def test_poppler_refuses_it_too(self):
        self.assertIsNone(POPPLER.prepare_print(R.KillableRunner(),
                                                fixture("noprint.pdf")))
        self.assertEqual(POPPLER.prepare_print(R.KillableRunner(),
                                               fixture("annot-flags.pdf")),
                         fixture("annot-flags.pdf"))


# The print's flags read: every Link annotation's /F, 0 for none.
_LINK_FLAGS_JS = r"""
var doc = Document.openDocument(scriptArgs[0]);
for (var i = 0; i < doc.countPages(); i++) {
	var an = doc.findPage(i).get("Annots");
	if (!an || !an.isArray()) continue;
	for (var k = 0; k < an.length; k++) {
		var a = an.get(k), f = a.get("F");
		if (a.get("Subtype").asName() === "Link")
			print(f.isNumber() ? f.valueOf() : 0);
	}
}
"""

HYPERREF_MERGE = os.path.join(HERE, "fixtures", "eof",
                              "pdfunite-hyperref+hyperref.pdf")


def link_flags(pdf, folder):
    """Every Link annotation's /F in `pdf` (_LINK_FLAGS_JS, written to
    `folder`), read by the real mutool."""
    js = os.path.join(folder, "flags.js")
    with open(js, "w") as f:
        f.write(_LINK_FLAGS_JS)
    run = subprocess.run(["mutool", "run", js, pdf], capture_output=True,
                         text=True)
    return [int(word) for word in run.stdout.split()]


@needs_mupdf
class TestARepairedCopyIsWrittenWhole(unittest.TestCase):
    """C-L8: mutool refuses every incremental save onto a file it had to
    repair, and a pdfunite merge of hyperref PDFs is one whose links (no
    /F) the print rules must hide. The print's copy is then written whole
    to the `full` it names -- the bake's and the marks' -- and only on that
    refusal. Reverts: _SAVE_COPY_JS's fallback removed (the repaired cases
    raise); the fallback always on (the unrepaired case writes `full`)."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="pdfpane-print-test-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.full = os.path.join(self.dir, printout.REWRITTEN)

    def copy_of(self, src):
        copy = os.path.join(self.dir, printout.SOURCE)
        shutil.copyfile(src, copy)
        return copy

    def link_flags(self, pdf):
        return link_flags(pdf, self.dir)

    def same_bytes(self, a, b):
        with open(a, "rb") as fa, open(b, "rb") as fb:
            return fa.read() == fb.read()

    def test_the_bake_writes_a_repaired_copy_whole(self):
        copy = self.copy_of(HYPERREF_MERGE)
        self.assertEqual(MUPDF.prepare_print(R.KillableRunner(), copy,
                                             full=self.full), self.full)
        self.assertTrue(self.same_bytes(copy, HYPERREF_MERGE))  # refused
        flags = self.link_flags(self.full)
        self.assertEqual(len(flags), 6)
        self.assertTrue(all(f & 2 for f in flags), flags)
        run = subprocess.run(["mutool", "pages", self.full],
                             capture_output=True, text=True)
        self.assertNotIn("repair", run.stderr)          # whole, not appended

    def test_without_full_it_is_refused_as_before(self):
        copy = self.copy_of(HYPERREF_MERGE)
        with self.assertRaises(R.RendererError):
            MUPDF.prepare_print(R.KillableRunner(), copy)
        self.assertTrue(self.same_bytes(copy, HYPERREF_MERGE))

    def test_an_unrepaired_copy_is_appended_to_as_before(self):
        copy = self.copy_of(fixture("links.pdf"))
        self.assertEqual(MUPDF.prepare_print(R.KillableRunner(), copy,
                                             full=self.full), copy)
        self.assertFalse(os.path.exists(self.full))
        with open(fixture("links.pdf"), "rb") as a, open(copy, "rb") as b:
            original, baked = a.read(), b.read()
        self.assertTrue(len(baked) > len(original)
                        and baked.startswith(original))
        self.assertTrue(all(f & 2 for f in self.link_flags(copy)))

    def test_the_marks_write_a_repaired_copy_whole(self):
        copy = self.copy_of(HYPERREF_MERGE)
        mark = R.PageAnnotation(0, "Highlight", [(20.0, 20.0, 280.0, 40.0)],
                                "", (1.0, 1.0, 0.0))
        done = MUPDF.apply_annotations(copy, additions=[mark],
                                       runner=R.KillableRunner(), w1=False,
                                       full=self.full)
        self.assertEqual(done.saved_to, self.full)
        self.assertEqual(len(done.added), 1)
        self.assertEqual([r.kind for r in done.records], ["Highlight"])
        self.assertTrue(self.same_bytes(copy, HYPERREF_MERGE))
        self.assertEqual([a.kind for a in MUPDF.annotations(self.full)
                          if a.kind == "Highlight"], ["Highlight"])
        # ... and the print rules then append to the whole copy.
        self.assertEqual(MUPDF.prepare_print(R.KillableRunner(), self.full),
                         self.full)
        self.assertTrue(all(f & 2 for f in self.link_flags(self.full)))

    def test_a_save_without_full_is_refused_as_before(self):
        copy = self.copy_of(HYPERREF_MERGE)
        mark = R.PageAnnotation(0, "Highlight", [(20.0, 20.0, 280.0, 40.0)],
                                "", (1.0, 1.0, 0.0))
        with self.assertRaises(R.RepairedFile):
            MUPDF.apply_annotations(copy, additions=[mark])
        self.assertTrue(self.same_bytes(copy, HYPERREF_MERGE))
        self.assertFalse(os.path.exists(self.full))

    def test_an_unrepaired_save_appends_with_full_named(self):
        copy = self.copy_of(fixture("links.pdf"))
        mark = R.PageAnnotation(0, "Highlight", [(20.0, 20.0, 280.0, 40.0)],
                                "", (1.0, 1.0, 0.0))
        done = MUPDF.apply_annotations(copy, additions=[mark],
                                       runner=R.KillableRunner(), w1=False,
                                       full=self.full)
        self.assertIsNone(done.saved_to)
        self.assertFalse(os.path.exists(self.full))
        with open(fixture("links.pdf"), "rb") as a, open(copy, "rb") as b:
            self.assertTrue(b.read().startswith(a.read()))


# A mutool that writes as a Windows mutool.exe does (1.28.5, measured on
# the dev rig 2026-11-25): every line of stdout and stderr ends "\r\n". It
# runs its argv -- the real mutool -- and passes its exit status on.
CRLF_MUTOOL = r"""#!/usr/bin/env python3
import subprocess, sys
run = subprocess.run(sys.argv[1:], capture_output=True)
sys.stdout.buffer.write(run.stdout.replace(b"\n", b"\r\n"))
sys.stderr.buffer.write(run.stderr.replace(b"\n", b"\r\n"))
sys.exit(run.returncode)
"""


def crlf_mupdf(folder, renderer=R):
    """A native MuPdfBackend whose mutool writes CRLF (CRLF_MUTOOL), of
    `renderer` -- a harness probe passes its own module, PdfPane.core's, so
    that what the backend raises is what printing catches."""
    stand_in = os.path.join(folder, "mutool-crlf")
    with open(stand_in, "w") as f:
        f.write(CRLF_MUTOOL)
    os.chmod(stand_in, 0o755)
    spec = MUPDF.tools["mutool"]
    return renderer.MuPdfBackend({"mutool": renderer.ToolSpec(
        "mutool", [stand_in] + list(spec.argv), spec.mode, spec.version)})


@needs_mupdf
class TestMutoolWritesCrlf(unittest.TestCase):
    """A Windows mutool.exe ends its lines "\r\n" (rig, 2026-11-25): every
    native print failed -- prepare_print's "^PRINT 1$" never matched before
    the "\r" -- a clean PDF's too. The tool's text is decoded in one place,
    _decode, which turns "\r\n" into "\n" for every reader. Revert: that
    line removed (the print rows raise, or say nothing is allowed)."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="pdfpane-print-test-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.crlf = crlf_mupdf(self.dir)
        self.full = os.path.join(self.dir, printout.REWRITTEN)

    def copy_of(self, src):
        copy = os.path.join(self.dir, printout.SOURCE)
        shutil.copyfile(src, copy)
        return copy

    def test_the_stand_in_writes_crlf(self):
        run = subprocess.run(self.crlf.argv("mutool", "-v"),
                             capture_output=True)
        self.assertIn(b"\r\n", run.stdout + run.stderr)

    def test_decode_reads_crlf_as_lf(self):
        self.assertEqual(R._decode(b"PRINT 1\r\nFULL\r\nBAKED 6 0\r\n"),
                         "PRINT 1\nFULL\nBAKED 6 0\n")
        self.assertEqual(R._decode("x\r\ny\r\n".encode("utf-16-le")),
                         "x\ny\n")
        self.assertEqual(R._decode(b"a\rb\n"), "a\rb\n")  # a lone CR stays

    def test_a_clean_copy_is_baked(self):
        copy = self.copy_of(fixture("links.pdf"))
        self.assertEqual(self.crlf.prepare_print(R.KillableRunner(), copy),
                         copy)
        flags = link_flags(copy, self.dir)
        self.assertTrue(flags and all(f & 2 for f in flags), flags)

    def test_a_repaired_copy_is_written_whole(self):
        copy = self.copy_of(HYPERREF_MERGE)
        self.assertEqual(self.crlf.prepare_print(R.KillableRunner(), copy,
                                                 full=self.full), self.full)
        flags = link_flags(self.full, self.dir)
        self.assertTrue(len(flags) == 6 and all(f & 2 for f in flags), flags)

    def test_a_no_print_copy_is_refused_as_one(self):
        copy = self.copy_of(fixture("noprint.pdf"))
        self.assertIsNone(self.crlf.prepare_print(R.KillableRunner(), copy))

    def test_the_marks_write_whole_too(self):
        copy = self.copy_of(HYPERREF_MERGE)
        mark = R.PageAnnotation(0, "Highlight", [(20.0, 20.0, 280.0, 40.0)],
                                "", (1.0, 1.0, 0.0))
        done = self.crlf.apply_annotations(
            copy, additions=[mark], runner=R.KillableRunner(), w1=False,
            full=self.full)
        self.assertEqual((done.saved_to, len(done.added)), (self.full, 1))

    def test_the_geometry_reads_the_same(self):
        self.assertEqual(self.crlf.geometry(fixture("links.pdf")),
                         MUPDF.geometry(fixture("links.pdf")))


class TestBeside(unittest.TestCase):
    """The whole copy's path, beside the chain's (C-L8)."""

    def test_a_plain_path(self):
        self.assertEqual(R.beside("/a/b/source.pdf", "rewritten.pdf"),
                         "/a/b/rewritten.pdf")

    def test_a_scratch_copy_stays_one(self):
        copy = R.ScratchCopy("/host/tmp/job/source.pdf",
                             "/tmp/job/source.pdf")
        whole = R.beside(copy, "rewritten.pdf")
        self.assertIsInstance(whole, R.ScratchCopy)
        self.assertEqual(whole, "/host/tmp/job/rewritten.pdf")
        self.assertEqual(whole.tool_path, "/tmp/job/rewritten.pdf")

    def test_a_windows_scratch_copy(self):
        copy = R.ScratchCopy("\\\\wsl.localhost\\Ubuntu\\tmp\\job\\"
                             "source.pdf", "/tmp/job/source.pdf")
        whole = R.beside(copy, "rewritten.pdf")
        self.assertEqual((whole, whole.tool_path), (
            "\\\\wsl.localhost\\Ubuntu\\tmp\\job\\rewritten.pdf",
            "/tmp/job/rewritten.pdf"))


# ------------------------------------------------------------------- T6

def _jpeg_sampling(path):
    """(SOF marker, [(component, sampling)]) of a JPEG."""
    with open(path, "rb") as f:
        data = f.read()
    i = 2
    while i < len(data):
        marker = data[i + 1]
        length = struct.unpack(">H", data[i + 2:i + 4])[0]
        if marker in (0xC0, 0xC1, 0xC2):
            count = data[i + 9]
            return marker, [(data[i + 10 + 3 * k], data[i + 11 + 3 * k])
                            for k in range(count)]
        i += 2 + length
    return None, []


class _Truncating(R.KillableRunner):
    """A runner whose JPEG step leaves every .part cut short, as a full
    disk does."""

    def __init__(self, folder):
        R.KillableRunner.__init__(self)
        self.folder = folder

    def run(self, argv, timeout=120):
        result = R.KillableRunner.run(self, argv, timeout)
        for name in os.listdir(self.folder):
            if name.endswith(".part"):
                path = os.path.join(self.folder, name)
                with open(path, "r+b") as f:
                    f.truncate(os.path.getsize(path) // 2)
        return result


class TestWhatAChunkLeaves(_Runs):
    """T6: the image types, the end markers, and no intermediate left."""

    @needs_mupdf
    def test_a_mupdf_page_is_a_444_jpeg(self):
        run = self.run_print(MUPDF, VERIFY, pages=[1, 2])
        marker, comps = _jpeg_sampling(run.image(1))
        self.assertIn(marker, (0xC0, 0xC2))
        self.assertEqual([s for _c, s in comps], [0x11, 0x11, 0x11])
        self.assertTrue(R.jpeg_complete(run.image(1)))

    @needs_poppler
    def test_the_sampling_reader_can_see_420(self):
        # The control for the check above: pdftoppm -jpeg is 4:2:0, which
        # smears coloured text, and is why Poppler's pages are PNG.
        run = PrintRun(POPPLER, VERIFY)
        self.addCleanup(run.close)
        stem = os.path.join(run.dir, "control")
        subprocess.run(["pdftoppm", "-jpeg", "-r", "30", "-f", "1", "-l", "1",
                        "-singlefile", VERIFY, stem], check=True)
        _marker, comps = _jpeg_sampling(stem + ".jpg")
        self.assertEqual([s for _c, s in comps], [0x22, 0x11, 0x11])

    @needs_poppler
    def test_a_poppler_page_is_a_whole_png(self):
        run = self.run_print(POPPLER, VERIFY, pages=[1, 2])
        with open(run.image(1), "rb") as f:
            self.assertEqual(f.read(8), b"\x89PNG\r\n\x1a\n")
        self.assertTrue(R.png_complete(run.image(1)))

    def test_nothing_but_the_pages_is_left(self):
        for backend in (MUPDF, POPPLER):
            if backend is None or not backend.can_print():
                continue
            with self.subTest(backend=backend.name):
                run = self.run_print(backend, VERIFY, pages=[1, 2, 3, 5])
                left = sorted(os.listdir(run.dir))
                ext = backend.print_ext
                self.assertEqual(left, ["page-0001.%s" % ext,
                                        "page-0002.%s" % ext,
                                        "page-0003.%s" % ext,
                                        "page-0005.%s" % ext, "source.pdf"])

    @needs_mupdf
    def test_a_page_mutool_refuses_is_a_reason_and_no_file(self):
        run = self.run_print(MUPDF, VERIFY, pages=[68, 69, 70])
        self.assertEqual(list(run.reasons), [69])
        self.assertIn("too many separations", run.reasons[69])
        self.assertFalse(os.path.exists(run.image(69)))
        self.assertTrue(os.path.exists(run.image(70)))
        self.assertNotIn("page-0069.pnm", os.listdir(run.dir))

    @needs_mupdf
    def test_a_truncated_part_is_refused(self):
        run = PrintRun(MUPDF, VERIFY)
        self.addCleanup(run.close)
        runner = _Truncating(run.dir)
        with self.assertRaises(R.PrintFailed):
            MUPDF.print_chunk(runner, run.source, run.dir, [1, 2], 72.0)
        self.assertFalse([n for n in os.listdir(run.dir)
                          if n.endswith(".jpg") or n.endswith(".pnm")])

    @needs_poppler
    def test_poppler_too(self):
        run = PrintRun(POPPLER, VERIFY)
        self.addCleanup(run.close)

        class Cut(R.KillableRunner):
            def run(self, argv, timeout=120):
                result = R.KillableRunner.run(self, argv, timeout)
                if "pdftoppm" in os.path.basename(argv[0]):
                    for name in os.listdir(run.dir):
                        if name.endswith(".png"):
                            path = os.path.join(run.dir, name)
                            with open(path, "r+b") as f:
                                f.truncate(os.path.getsize(path) - 6)
                return result

        reasons = POPPLER.print_chunk(Cut(), run.source, run.dir, [1, 2],
                                      72.0)
        # A PNG pdftoppm left without its IEND is drawn again; when the
        # retry is cut too, the page is not drawn and nothing is left.
        self.assertEqual(sorted(reasons), [1, 2])
        self.assertEqual(sorted(os.listdir(run.dir)), ["source.pdf"])

    def test_a_write_error_is_a_job_failure(self):
        self.assertTrue(R._write_error("error: cannot write file: No space "
                                       "left on device"))
        self.assertFalse(R._write_error("error: too many separations"))


# ------------------------------------------------------------------ R10

class _Recording(R.KillableRunner):
    def __init__(self):
        R.KillableRunner.__init__(self)
        self.argvs = []

    def run(self, argv, timeout=120):
        self.argvs.append(list(argv))
        return R.KillableRunner.run(self, argv, timeout)


@needs_mupdf
class TestThePnmsStayOnWslsSide(unittest.TestCase):
    """R10: through wsl.exe the PNMs go to a folder of the job's own under
    WSL's /tmp, not over 9p into the job folder; only the JPEGs come back.

    Here a stand-in wsl.exe runs its command natively -- a WSL-mode
    backend whose /tmp is this machine's, which is also what print_scratch
    takes the host path to be off Windows."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="pdfpane-print-test-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        fake = os.path.join(self.dir, "wsl.exe")
        with open(fake, "w") as f:
            f.write('#!/bin/sh\n[ "$1" = "-e" ] && shift\nexec "$@"\n')
        os.chmod(fake, 0o755)
        spec = MUPDF.tools["mutool"]
        self.wsl = R.MuPdfBackend({"mutool": R.ToolSpec(
            "mutool", [fake, "-e"] + list(spec.argv), "wsl", spec.version)})
        self.name = os.path.basename(tempfile.mkdtemp(
            prefix="pdfpane-print-", dir=self.dir))
        self.tool = "/tmp/" + self.name
        self.addCleanup(shutil.rmtree, self.tool, True)

    def test_natively_there_is_none(self):
        self.assertIsNone(MUPDF.print_scratch(R.KillableRunner(), self.name))
        if POPPLER is not None:
            self.assertIsNone(POPPLER.print_scratch(R.KillableRunner(),
                                                    self.name))

    def test_through_wsl_it_is_the_jobs_own_folder_in_tmp(self):
        scratch = self.wsl.print_scratch(R.KillableRunner(), self.name)
        self.assertEqual(scratch[:2], (self.tool, self.tool))
        self.assertIsInstance(scratch[2], int)
        self.assertEqual(os.stat(self.tool).st_mode & 0o777, 0o700)
        self.assertIsInstance(self.wsl.scratch_free(R.KillableRunner(),
                                                    scratch), int)

    def test_the_pnms_are_written_and_read_there_and_only_jpegs_come_back(
            self):
        run = PrintRun(MUPDF, VERIFY)
        self.addCleanup(run.close)
        scratch = self.wsl.print_scratch(R.KillableRunner(), self.name)
        runner = _Recording()
        reasons = self.wsl.print_chunk(runner, run.source, run.dir, [1, 2],
                                       72.0, scratch=scratch)
        self.assertEqual(reasons, {})
        draw = [a for a in runner.argvs if "draw" in a][0]
        self.assertEqual(draw[draw.index("-o") + 1],
                         self.tool + "/page-%04d.pnm")
        jpeg = [a for a in runner.argvs if "run" in a][0]
        self.assertEqual(jpeg[-5:-3], [self.tool, run.dir])
        self.assertEqual(sorted(os.listdir(run.dir)),
                         ["page-0001.jpg", "page-0002.jpg", "source.pdf"])
        self.assertEqual(os.listdir(self.tool), [])      # each chunk's own
        self.assertTrue(R.jpeg_complete(run.image(1)))

    def test_and_cleared_as_the_job_folder_is(self):
        scratch = self.wsl.print_scratch(R.KillableRunner(), self.name)
        with open(os.path.join(self.tool, "page-0001.pnm"), "w") as f:
            f.write("x")
        self.assertFalse(printout.clear_scratch(scratch[1], "pdfpane-print-x"))
        self.assertTrue(os.path.isdir(self.tool))       # not its name
        self.assertTrue(printout.clear_scratch(scratch[1], self.name))
        self.assertFalse(os.path.exists(self.tool))

    def test_the_chain_gets_its_own_copy_there(self):
        """W-7: the print chain's copy of the job's source, made by `cp` on
        WSL's side through the job's runner; None when it cannot be made."""
        run = PrintRun(MUPDF, VERIFY)
        self.addCleanup(run.close)
        scratch = self.wsl.print_scratch(R.KillableRunner(), self.name)
        runner = _Recording()
        chain = self.wsl.print_copy(runner, run.source, scratch)
        self.assertEqual(chain, self.tool + "/source.pdf")
        with open(chain, "rb") as a, open(run.source, "rb") as b:
            self.assertEqual(a.read(), b.read())
        self.assertIn("cp", runner.argvs[0])
        os.unlink(chain)
        self.assertIsNone(self.wsl.print_copy(
            runner, run.source, (self.tool + "/missing", self.tool, None)))
        self.assertIsNone(MUPDF.print_copy(runner, run.source, scratch))

    def test_a_failed_copy_leaves_nothing_there(self):
        """R3-6 (L2): a cp that fails part way: its partial source.pdf is
        removed, so it does not hold the room the pages need."""
        run = PrintRun(MUPDF, VERIFY)
        self.addCleanup(run.close)
        scratch = self.wsl.print_scratch(R.KillableRunner(), self.name)

        class Partial(R.KillableRunner):
            def run(self, argv, timeout=120):
                if "cp" in argv:
                    with open(argv[-1], "wb") as f:
                        f.write(b"%PDF-1.7 partial")
                    return 1, b"", "cp: error writing: No space left"
                return R.KillableRunner.run(self, argv, timeout)
        self.assertIsNone(self.wsl.print_copy(Partial(), run.source,
                                              scratch))
        self.assertEqual(os.listdir(self.tool), [])

    def test_with_no_tmp_to_be_had_there_is_none(self):
        os.makedirs(self.tool)              # taken: mkdir fails
        self.assertIsNone(self.wsl.print_scratch(R.KillableRunner(),
                                                 self.name))


# ------------------------------------------------------------------ P3

class TestAWriteFailureSaysSoPlainly(unittest.TestCase):
    """P3: a tool that cannot write its output is a PrintFailed with plain
    words for the reader and the tool's own text kept for the console, on
    either backend."""

    class Says(R.KillableRunner):
        def __init__(self, err):
            R.KillableRunner.__init__(self)
            self.err = err

        def run(self, argv, timeout=120):
            return 1, b"", self.err

    def check(self, backend, err):
        run = PrintRun(backend, VERIFY)
        self.addCleanup(run.close)
        with self.assertRaises(R.PrintFailed) as caught:
            backend.print_chunk(self.Says(err), run.source, run.dir, [1, 2],
                                72.0)
        self.assertEqual(caught.exception.words, R.PRINT_WRITE)
        self.assertIn(err.strip().split(":")[-1].strip(),
                      caught.exception.detail)

    @needs_mupdf
    def test_mupdf(self):
        self.check(MUPDF, "error: cannot write file: No space left on "
                          "device\n")

    @needs_poppler
    def test_poppler(self):
        self.check(POPPLER, "libpng error: Write Error\n")

    def test_a_tool_that_will_not_start(self):
        with self.assertRaises(R.PrintFailed) as caught:
            R.KillableRunner().run(["/nonexistent/pdfpane-no-such-tool"])
        self.assertEqual(caught.exception.words,
                         "pdfpane-no-such-tool would not start")
        self.assertIn("FileNotFoundError", caught.exception.detail)


# ------------------------------------------------------------------ T7a

def _render30(pdf, page, out):
    subprocess.run(["pdftoppm", "-q", "-r", "30", "-cropbox", "-png", "-f",
                    str(page), "-l", str(page), "-singlefile", pdf, out],
                   check=True)
    with open(out + ".png", "rb") as f:
        return decode_rgb_png(f.read())


def _delta(a, b):
    (wa, ha, ra), (wb, hb, rb) = a, b
    total = count = 0
    for y in range(min(ha, hb)):
        for x in range(min(wa, wb)):
            total += sum(abs(p - q) for p, q in zip(ra[y][x], rb[y][x]))
            count += 3
    return total / float(count)


@needs_poppler
class TestPopplerPutsEachPageOnItsSheet(_Runs):
    """T7a: a range with gaps; every image is ITS page."""

    def test_1_3_7_to_9(self):
        chosen = [1, 3, 7, 8, 9]
        run = self.run_print(POPPLER, VERIFY, pages=chosen, dpi=30)
        self.assertEqual(run.reasons, {})
        refs = dict((p, _render30(VERIFY, p, os.path.join(run.dir, "r%d" % p)))
                    for p in range(1, 11))
        for page in chosen:
            with open(run.image(page), "rb") as f:
                got = decode_rgb_png(f.read())
            own = _delta(got, refs[page])
            for other in (page - 1, page + 1):
                if other in refs and other != page:
                    self.assertLess(own, _delta(got, refs[other]),
                                    "page %d against %d" % (page, other))


if __name__ == "__main__":
    unittest.main()

"""Tests for renderer.py against the real fixtures. python3 tests/run.py

renderer.py never imports sublime, so every one of these runs headless --
including the ones that actually spawn mutool and pdftoppm. The subprocess
tests are the point: the bugs this file exists to catch (an inherited page
box read as 612x792, a rotated page rendered 1036 px wide, a truncated file
reported as healthy) are all invisible to a pure unit test.

Ground truth, measured from the fixtures themselves:

    slides.pdf              4 pages, 960 x 540 pt
    inherited-box.pdf      21 pages, 595 x 842 pt, MediaBox inherited from /Pages
    rotated-and-large.pdf 338 pages, 612 x 792 pt; page 112 carries /Rotate 90
    outline.pdf             3 pages, 4-deep bookmark tree (source: outline.tex)
    truncated.pdf           a 39 KB head of slides.pdf -- deliberately corrupt
"""

import ast
import base64
import os
import struct
import sys
import unittest
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from renderer import (Backend, DamagedDocument, MuPdfBackend, PageBox,
                      PopplerBackend, RendererError, clamp_pages,
                      contiguous_runs, detect_backend, encode_png, find_tool,
                      page_spec, parse_color, png_size, run, run_bytes,
                      solid_png, split_pngs, timed_out, translucent_png,
                      win_to_wsl, wsl_to_win)

FIXTURES = os.path.join(HERE, "fixtures")

SLIDES = os.path.join(FIXTURES, "slides.pdf")
INHERITED = os.path.join(FIXTURES, "inherited-box.pdf")
ROTATED = os.path.join(FIXTURES, "rotated-and-large.pdf")
OUTLINE = os.path.join(FIXTURES, "outline.pdf")
TRUNCATED = os.path.join(FIXTURES, "truncated.pdf")

PAGE_COUNTS = {SLIDES: 4, INHERITED: 21, ROTATED: 338, OUTLINE: 3}

# Page 112 of rotated-and-large.pdf is the /Rotate 90 page: its rendered box
# is the swapped one, and asking for 800 px wide must give 800x619, not the
# 1036x800 pdftoppm produces when -scale-dimension-before-rotation is dropped.
ROTATED_PAGE = 112
UPRIGHT_PAGE = 113

# pdfinfo prints page boxes rounded to two decimals, so 595.276 pt comes back
# as 595.28. Backend equivalence is therefore a tolerance, not an identity --
# a twentieth of a point is far below anything that can move a pixel.
BOX_TOL = 0.05


# The plan's verification step asks for a run forcing each backend in turn;
# this is how. PDFPANE_TEST_BACKENDS=mupdf skips everything poppler-only and
# says so, which is also the only way to exercise the skip path on a machine
# where both tools are installed.
_ONLY = [s for s in os.environ.get("PDFPANE_TEST_BACKENDS", "").split(",")
         if s.strip()]


def _discover(preference):
    """(Backend, None) or (None, why-not). Called once, at import."""
    if _ONLY and preference not in _ONLY:
        return None, ("disabled by PDFPANE_TEST_BACKENDS=%s"
                      % ",".join(_ONLY))
    try:
        return detect_backend(preference), None
    except RendererError as e:
        return None, str(e).splitlines()[0]


MUPDF, MUPDF_WHY = _discover("mupdf")
POPPLER, POPPLER_WHY = _discover("poppler")

BACKENDS = [b for b in (MUPDF, POPPLER) if b is not None]

needs_mupdf = unittest.skipIf(
    MUPDF is None, "mutool not available: %s" % MUPDF_WHY)
needs_poppler = unittest.skipIf(
    POPPLER is None, "poppler not available: %s" % POPPLER_WHY)
needs_both = unittest.skipIf(
    len(BACKENDS) < 2,
    "backend equivalence needs both: mupdf=%s poppler=%s"
    % (MUPDF is not None, POPPLER is not None))


def decode_data_url(url):
    prefix = "data:image/png;base64,"
    assert url.startswith(prefix), url[:40]
    return base64.b64decode(url[len(prefix):])


# --------------------------------------------------------------- purity

class TestModuleIsPure(unittest.TestCase):
    """renderer.py and layout.py must stay importable without Sublime.

    run.py checks this too, before it imports anything, so a breakage
    produces an actionable message rather than an ImportError traceback.
    This is the belt to that braces: it fails inside the suite as well.
    """

    def imports_of(self, path):
        with open(path, "r", encoding="utf-8") as f:
            tree = ast.parse(f.read(), path)
        names = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names += [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names.append(node.module)
        return names

    def test_no_sublime_import(self):
        root = os.path.dirname(HERE)
        for name in ("renderer.py", "layout.py"):
            for mod in self.imports_of(os.path.join(root, name)):
                self.assertFalse(
                    mod == "sublime" or mod.startswith("sublime."),
                    "%s imports %s -- it must stay headless" % (name, mod))

    def test_sublime_is_not_loaded(self):
        self.assertNotIn("sublime", sys.modules)


# ----------------------------------------------------------- translation

class TestWinToWsl(unittest.TestCase):

    def test_drive_letter(self):
        self.assertEqual(win_to_wsl(r"C:\Users\x\a.pdf"), "/mnt/c/Users/x/a.pdf")
        self.assertEqual(win_to_wsl(r"D:\a b\c.pdf"), "/mnt/d/a b/c.pdf")

    def test_drive_letter_with_forward_slashes(self):
        self.assertEqual(win_to_wsl("C:/Users/x/a.pdf"), "/mnt/c/Users/x/a.pdf")

    def test_wsl_unc_forms(self):
        """A user who writes LaTeX inside WSL sees these on day one."""
        self.assertEqual(win_to_wsl(r"\\wsl$\Ubuntu\home\x\a.pdf"),
                         "/home/x/a.pdf")
        self.assertEqual(win_to_wsl(r"\\wsl.localhost\Ubuntu-22.04\home\x\a.pdf"),
                         "/home/x/a.pdf")
        self.assertEqual(win_to_wsl(r"\\WSL$\Ubuntu\etc\hosts"), "/etc/hosts")
        self.assertEqual(win_to_wsl(r"\\wsl$\Ubuntu"), "/")

    def test_long_path_prefix_is_stripped(self):
        self.assertEqual(win_to_wsl(r"\\?\C:\very\long\a.pdf"),
                         "/mnt/c/very/long/a.pdf")

    def test_posix_passthrough(self):
        for p in ("/home/x/a.pdf", "/mnt/c/Users/x/a.pdf", "/"):
            self.assertEqual(win_to_wsl(p), p)

    def test_real_unc_is_refused_with_advice(self):
        """WSL cannot see an unmounted share; saying so beats handing mutool
        a path it will reject."""
        for p in (r"\\server\share\a.pdf", r"\\?\UNC\server\share\a.pdf"):
            with self.assertRaises(RendererError):
                win_to_wsl(p)


class TestWslToWin(unittest.TestCase):

    def test_mnt_becomes_a_drive(self):
        self.assertEqual(wsl_to_win("/mnt/c/Users/x/a.tex"), r"C:\Users\x\a.tex")
        self.assertEqual(wsl_to_win("/mnt/d"), "D:\\")

    def test_distro_path_needs_a_distro(self):
        self.assertEqual(wsl_to_win("/home/x/a.tex", "Ubuntu"),
                         r"\\wsl.localhost\Ubuntu\home\x\a.tex")
        with self.assertRaises(RendererError):
            wsl_to_win("/home/x/a.tex")

    def test_windows_paths_pass_through(self):
        self.assertEqual(wsl_to_win(r"C:\Users\x\a.tex"), r"C:\Users\x\a.tex")
        self.assertEqual(wsl_to_win(r"\\?\C:\x\y.tex"), r"C:\x\y.tex")


class TestRoundTrip(unittest.TestCase):

    WIN = [r"C:\Users\x\a.pdf", r"D:\a b\c.pdf", r"C:\x"]
    POSIX = ["/mnt/c/Users/x/a.pdf", "/mnt/d/a b/c.pdf", "/home/x/a.tex"]

    def test_win_to_wsl_to_win(self):
        for p in self.WIN:
            self.assertEqual(wsl_to_win(win_to_wsl(p)), p)

    def test_wsl_to_win_to_wsl(self):
        for p in self.POSIX:
            self.assertEqual(win_to_wsl(wsl_to_win(p, "Ubuntu")), p)

    def test_long_prefix_normalises_on_the_way_back(self):
        self.assertEqual(wsl_to_win(win_to_wsl(r"\\?\C:\very\long\a.pdf")),
                         r"C:\very\long\a.pdf")


# ------------------------------------------------------------ page specs

class TestPageSpecs(unittest.TestCase):

    def test_contiguous_runs(self):
        self.assertEqual(contiguous_runs([1, 2, 3, 7, 8]), [(1, 3), (7, 8)])
        self.assertEqual(contiguous_runs([]), [])
        self.assertEqual(contiguous_runs([5]), [(5, 5)])
        self.assertEqual(contiguous_runs([4, 6]), [(4, 4), (6, 6)])

    def test_runs_sort_and_deduplicate(self):
        self.assertEqual(contiguous_runs([3, 1, 2, 2, 9]), [(1, 3), (9, 9)])

    def test_page_spec(self):
        self.assertEqual(page_spec([1, 2, 3, 7]), "1-3,7")
        self.assertEqual(page_spec([5]), "5")
        self.assertEqual(page_spec([]), "")
        self.assertEqual(page_spec([2, 1, 10, 11, 12]), "1-2,10-12")

    def test_clamp_drops_out_of_range(self):
        """mutool draw file.pdf 3-999 on a 4-page file renders 3 and 4 and
        says nothing, so the guard has to be here."""
        self.assertEqual(clamp_pages([0, 1, 3, 999], 4), [1, 3])
        self.assertEqual(clamp_pages([-2, 0]), [])
        self.assertEqual(clamp_pages([3, 1, 1, 2]), [1, 2, 3])


# ---------------------------------------------------------- PNG plumbing

class TestColor(unittest.TestCase):

    def test_hex_forms(self):
        self.assertEqual(parse_color("#303841"), (48, 56, 65))
        self.assertEqual(parse_color("303841"), (48, 56, 65))
        self.assertEqual(parse_color("#fff"), (255, 255, 255))
        self.assertEqual(parse_color("  #000  "), (0, 0, 0))

    def test_alpha_is_dropped_not_treated_as_garbage(self):
        """view.style() normalises to #RRGGBB *or* #RRGGBBAA.

        Falling back on the eight-digit form would make every scheme that
        carries alpha look dark, and the viewer would invert a light theme.
        """
        self.assertEqual(parse_color("#303841ff"), (48, 56, 65))
        self.assertEqual(parse_color("#ffffff00"), (255, 255, 255))
        self.assertEqual(parse_color("#fff8"), (255, 255, 255))

    def test_sequences(self):
        self.assertEqual(parse_color([1, 2, 3]), (1, 2, 3))
        self.assertEqual(parse_color((10, 20, 30, 40)), (10, 20, 30))

    def test_garbage_falls_back(self):
        for bad in ("", "not a colour", "#12345", None, 7, []):
            self.assertEqual(parse_color(bad), (48, 56, 65))
        self.assertEqual(parse_color("nope", (1, 2, 3)), (1, 2, 3))


class TestSolidPng(unittest.TestCase):
    """The placeholder is what keeps the document height constant while only
    a window of pages is resident, so it has to be a PNG minihtml accepts."""

    def test_is_a_valid_1x1_png(self):
        raw = decode_data_url(solid_png((48, 56, 65)))
        self.assertTrue(raw.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(png_size(raw), (1, 1))
        self.assertTrue(raw.endswith(b"IEND\xae\x42\x60\x82"))

    def test_carries_the_requested_colour(self):
        for rgb in ((48, 56, 65), (0, 0, 0), (255, 255, 255)):
            raw = decode_data_url(solid_png(rgb))
            start = raw.index(b"IDAT") + 4
            length = struct.unpack(">I", raw[start - 8:start - 4])[0]
            self.assertEqual(zlib.decompress(raw[start:start + length]),
                             bytes([0]) + bytes(rgb))

    def test_chunk_crcs_are_right(self):
        raw = decode_data_url(solid_png((12, 34, 56)))
        pos = 8
        seen = []
        while pos < len(raw):
            length = struct.unpack(">I", raw[pos:pos + 4])[0]
            tag = raw[pos + 4:pos + 8]
            body = raw[pos + 8:pos + 8 + length]
            crc = struct.unpack(">I", raw[pos + 8 + length:pos + 12 + length])[0]
            self.assertEqual(crc, zlib.crc32(tag + body) & 0xFFFFFFFF, tag)
            seen.append(tag)
            pos += 12 + length
        self.assertEqual(seen, [b"IHDR", b"IDAT", b"IEND"])


class TestEncodePng(unittest.TestCase):

    def test_round_trips_exactly(self):
        blob = b"\x89PNG\r\n\x1a\n" + os.urandom(64)
        self.assertEqual(decode_data_url(encode_png(blob)), blob)

    def test_prefix_is_the_one_minihtml_accepts(self):
        self.assertTrue(encode_png(b"x").startswith("data:image/png;base64,"))


class TestPngSize(unittest.TestCase):

    def test_rejects_non_png(self):
        for bad in (b"", b"GIF89a" + b"\0" * 40, b"\x89PNG\r\n\x1a\n"):
            with self.assertRaises(RendererError):
                png_size(bad)

    @needs_mupdf
    def test_reads_a_real_render(self):
        pngs = MUPDF.render(SLIDES, [1], 800, page_count=4)
        self.assertEqual(png_size(pngs[1]), (800, 450))     # 800 * 540/960


class TestSplitPngs(unittest.TestCase):

    def test_splits_a_concatenated_stream(self):
        a = decode_data_url(solid_png((1, 2, 3)))
        b = decode_data_url(solid_png((4, 5, 6)))
        self.assertEqual(split_pngs(a + b), [a, b])
        self.assertEqual(split_pngs(b""), [])

    def test_a_truncated_tail_is_dropped_not_guessed(self):
        a = decode_data_url(solid_png((1, 2, 3)))
        self.assertEqual(split_pngs(a + a[:20]), [a])

    @needs_mupdf
    def test_a_real_batch_splits_into_whole_pages(self):
        pngs = MUPDF.render(SLIDES, [1, 2, 3, 4], 400, page_count=4)
        self.assertEqual(sorted(pngs), [1, 2, 3, 4])
        for n in pngs:
            self.assertEqual(png_size(pngs[n]), (400, 225))


# ------------------------------------------------------------- discovery

class TestFindTool(unittest.TestCase):

    @needs_mupdf
    def test_finds_mutool_with_a_version(self):
        spec = find_tool("mutool")
        self.assertIsNotNone(spec)
        self.assertEqual(spec.name, "mutool")
        self.assertIn(spec.mode, ("native", "wsl"))
        self.assertTrue(spec.version.startswith("mutool "))
        self.assertTrue(spec.argv)

    def test_a_timeout_is_marked_as_one(self):
        """A batch that ran out of clock must not be retried page by page.

        The retry costs one timeout per page of the only render thread --
        thirteen minutes for a batch of six -- and cannot succeed, because
        whatever hung will hang again.
        """
        rc, out, err = run_bytes(["sleep", "5"], timeout=0.2)
        self.assertTrue(timed_out(err), err)
        self.assertFalse(timed_out(""))
        self.assertFalse(timed_out("mutool: cannot open document"))

    def test_a_nonexistent_tool_is_not_found(self):
        self.assertIsNone(find_tool("pdfpane-no-such-tool",
                                    probe_login_shell=False))

    def test_an_override_that_is_not_the_tool_is_rejected(self):
        """rc == 0 is not enough: `wsl.exe -e mutool` prints
        'execvpe(mutool) failed' -- which contains 'mutool' -- and that is
        how the prototype's actionable not-found message became unreachable."""
        self.assertIsNone(find_tool("mutool", override_path="/bin/echo"))

    @needs_mupdf
    def test_override_path_is_honoured(self):
        spec = find_tool("mutool")
        if spec.mode != "native":
            self.skipTest("mutool runs through WSL; there is no native path")
        spec2 = find_tool("mutool", override_path=spec.argv[0])
        self.assertIsNotNone(spec2)
        self.assertEqual(spec2.argv, [spec.argv[0]])

    def test_detect_backend_reports_actionably_when_nothing_exists(self):
        with self.assertRaises(RendererError) as cm:
            detect_backend("mupdf", overrides={"mutool": "/bin/echo"})
        message = str(cm.exception)
        self.assertIn("mupdf", message)
        self.assertRegex(message, r"install|brew|apt|dnf|pacman|PATH")


# -------------------------------------------------------------- geometry

class TestGeometry(unittest.TestCase):

    def check_counts(self, backend):
        for pdf, count in sorted(PAGE_COUNTS.items()):
            self.assertEqual(len(backend.geometry(pdf)), count,
                             os.path.basename(pdf))

    @needs_mupdf
    def test_page_counts_mupdf(self):
        self.check_counts(MUPDF)

    @needs_poppler
    def test_page_counts_poppler(self):
        self.check_counts(POPPLER)

    def check_inherited(self, backend):
        """THE regression. When a page inherits /MediaBox from /Pages,
        `mutool pages` emits an empty <page> element and the prototype's
        parser then defaulted the whole document to 612x792 -- silently, on
        every dvipdfm-produced LaTeX PDF. Assert the numbers, not the shape."""
        boxes = backend.geometry(INHERITED)
        self.assertEqual(len(boxes), 21)
        for i, box in enumerate(boxes):
            self.assertAlmostEqual(box.w_pt, 595.0, delta=BOX_TOL,
                                   msg="page %d width" % (i + 1))
            self.assertAlmostEqual(box.h_pt, 842.0, delta=BOX_TOL,
                                   msg="page %d height" % (i + 1))
            self.assertNotEqual((round(box.w_pt), round(box.h_pt)), (612, 792))

    @needs_mupdf
    def test_inherited_box_mupdf(self):
        self.check_inherited(MUPDF)

    @needs_poppler
    def test_inherited_box_poppler(self):
        self.check_inherited(POPPLER)

    @needs_mupdf
    def test_mutool_pages_really_does_lose_the_inherited_box(self):
        """Pin the premise the JS probe exists for. If a future mutool starts
        resolving inheritance in `mutool pages`, this fails and we can
        reconsider -- rather than carrying the workaround forever on faith."""
        rc, out, err = run(MUPDF.argv("mutool", "pages",
                                      MUPDF.path(INHERITED)))
        self.assertEqual(rc, 0)
        self.assertIn('<page pagenum="1">', out)
        self.assertNotIn("MediaBox", out)

    @needs_mupdf
    def test_slides_geometry(self):
        for box in MUPDF.geometry(SLIDES):
            self.assertEqual((box.w_pt, box.h_pt), (960.0, 540.0))

    @needs_mupdf
    def test_rotated_page_reports_the_swapped_box(self):
        boxes = MUPDF.geometry(ROTATED)
        self.assertEqual((boxes[0].w_pt, boxes[0].h_pt), (612.0, 792.0))
        self.assertEqual((boxes[ROTATED_PAGE - 1].w_pt,
                          boxes[ROTATED_PAGE - 1].h_pt), (792.0, 612.0))
        self.assertEqual((boxes[UPRIGHT_PAGE - 1].w_pt,
                          boxes[UPRIGHT_PAGE - 1].h_pt), (612.0, 792.0))

    @needs_mupdf
    def test_cropbox_origin_is_reported(self):
        """M4 needs it: synctex coordinates are MediaBox-relative."""
        for box in MUPDF.geometry(SLIDES):
            self.assertIsInstance(box, PageBox)
            self.assertEqual((box.ox_pt, box.oy_pt), (0.0, 0.0))


# --------------------------------------------------------- damaged input

class TestDamagedDocument(unittest.TestCase):

    def check(self, backend):
        """mutool repairs a truncated file and reports a plausible page
        count, so a backend that does not raise here hands the viewer four
        phantom pages of a document that has one and a bit."""
        with self.assertRaises(DamagedDocument):
            backend.geometry(TRUNCATED)

    @needs_mupdf
    def test_truncated_mupdf(self):
        self.check(MUPDF)

    @needs_poppler
    def test_truncated_poppler(self):
        self.check(POPPLER)

    @needs_mupdf
    def test_the_repaired_geometry_is_still_offered_to_the_caller(self):
        """Damaged is not always a dead end -- the exception carries what was
        recovered so the viewer can offer 'open anyway'."""
        try:
            MUPDF.geometry(TRUNCATED)
        except DamagedDocument as e:
            self.assertTrue(e.boxes)
            self.assertIsInstance(e.recoverable, bool)
        else:
            self.fail("truncated.pdf did not raise")

    def test_a_missing_file_is_an_error_not_an_empty_document(self):
        missing = os.path.join(FIXTURES, "pdfpane-no-such-file.pdf")
        for backend in BACKENDS:
            with self.assertRaises(RendererError, msg=backend.name):
                backend.geometry(missing)


# ---------------------------------------------------------------- render

class TestRender(unittest.TestCase):

    def check_width(self, backend, pdf, page, width, expect):
        pngs = backend.render(pdf, [page], width,
                              page_count=PAGE_COUNTS.get(pdf))
        self.assertIn(page, pngs, "%s produced no page %d" % (backend.name, page))
        self.assertEqual(png_size(pngs[page]), expect,
                         "%s %s page %d at width %d"
                         % (backend.name, os.path.basename(pdf), page, width))

    @needs_mupdf
    def test_normal_page_mupdf(self):
        self.check_width(MUPDF, SLIDES, 1, 800, (800, 450))
        self.check_width(MUPDF, SLIDES, 1, 613, (613, 345))

    @needs_poppler
    def test_normal_page_poppler(self):
        self.check_width(POPPLER, SLIDES, 1, 800, (800, 450))
        self.check_width(POPPLER, SLIDES, 1, 613, (613, 345))

    @needs_mupdf
    def test_rotated_page_mupdf(self):
        self.check_width(MUPDF, ROTATED, ROTATED_PAGE, 800, (800, 619))

    @needs_poppler
    def test_rotated_page_poppler(self):
        """Without -scale-dimension-before-rotation this comes back 1036x800,
        and the phantom's reserved box no longer matches the image."""
        self.check_width(POPPLER, ROTATED, ROTATED_PAGE, 800, (800, 619))

    def test_requested_width_is_the_ihdr_width_everywhere(self):
        for backend in BACKENDS:
            for pdf, page in ((SLIDES, 1), (ROTATED, ROTATED_PAGE),
                              (ROTATED, UPRIGHT_PAGE), (INHERITED, 7)):
                pngs = backend.render(pdf, [page], 512,
                                      page_count=PAGE_COUNTS[pdf])
                self.assertEqual(png_size(pngs[page])[0], 512,
                                 "%s %s page %d"
                                 % (backend.name, os.path.basename(pdf), page))

    def test_a_batch_comes_back_keyed_by_page(self):
        for backend in BACKENDS:
            pngs = backend.render(ROTATED, [110, 111, 112, 200], 300,
                                  page_count=338)
            self.assertEqual(sorted(pngs), [110, 111, 112, 200])
            # 300 * 612/792 = 231.8 and 300 * 792/612 = 388.2; both backends
            # round the same way, which is itself worth pinning.
            self.assertEqual(png_size(pngs[112]), (300, 232))   # the rotated one
            self.assertEqual(png_size(pngs[111]), (300, 389))

    def test_out_of_range_pages_are_dropped_not_rendered(self):
        """mutool renders page 4 when asked for page 999 of a 4-page file, so
        an out-of-range request must never reach it."""
        for backend in BACKENDS:
            pngs = backend.render(SLIDES, [3, 999], 200, page_count=4)
            self.assertEqual(sorted(pngs), [3], backend.name)
            self.assertEqual(backend.render(SLIDES, [0, 99], 200, page_count=4),
                             {})

    @needs_mupdf
    def test_invert_keeps_the_geometry(self):
        """Dark mode is an exact per-channel inversion, not a re-layout."""
        plain = MUPDF.render(SLIDES, [1], 400, page_count=4)[1]
        dark = MUPDF.render(SLIDES, [1], 400, invert=True, page_count=4)[1]
        self.assertEqual(png_size(plain), png_size(dark))
        self.assertNotEqual(plain, dark)

    @needs_poppler
    def test_poppler_refuses_to_pretend_it_can_invert(self):
        self.assertFalse(POPPLER.supports_invert)
        with self.assertRaises(RendererError):
            POPPLER.render(SLIDES, [1], 400, invert=True, page_count=4)


# ---------------------------------------------------- backend equivalence

class TestBackendEquivalence(unittest.TestCase):
    """Both backends must rasterise the same box at the same size. This is
    the test that catches -cropbox or -scale-dimension-before-rotation being
    dropped from the pdftoppm invocation."""

    @needs_both
    def test_geometry_agrees_on_slides(self):
        a, b = MUPDF.geometry(SLIDES), POPPLER.geometry(SLIDES)
        self.assertEqual(len(a), len(b))
        for i, (x, y) in enumerate(zip(a, b)):
            self.assertAlmostEqual(x.w_pt, y.w_pt, delta=BOX_TOL, msg="page %d" % i)
            self.assertAlmostEqual(x.h_pt, y.h_pt, delta=BOX_TOL, msg="page %d" % i)

    @needs_both
    def test_geometry_agrees_on_the_rotated_page(self):
        a = MUPDF.geometry(ROTATED)[ROTATED_PAGE - 1]
        b = POPPLER.geometry(ROTATED)[ROTATED_PAGE - 1]
        self.assertAlmostEqual(a.w_pt, b.w_pt, delta=BOX_TOL)
        self.assertAlmostEqual(a.h_pt, b.h_pt, delta=BOX_TOL)
        self.assertAlmostEqual(a.w_pt, 792.0, delta=BOX_TOL)
        self.assertAlmostEqual(a.h_pt, 612.0, delta=BOX_TOL)

    @needs_both
    def test_geometry_agrees_on_the_inherited_box(self):
        a, b = MUPDF.geometry(INHERITED), POPPLER.geometry(INHERITED)
        for i, (x, y) in enumerate(zip(a, b)):
            self.assertAlmostEqual(x.w_pt, y.w_pt, delta=BOX_TOL, msg="page %d" % i)
            self.assertAlmostEqual(x.h_pt, y.h_pt, delta=BOX_TOL, msg="page %d" % i)

    @needs_both
    def test_rendered_pixels_agree(self):
        for pdf, pages, width in ((SLIDES, [1, 2, 3, 4], 800),
                                  (ROTATED, [ROTATED_PAGE, UPRIGHT_PAGE], 800)):
            a = MUPDF.render(pdf, pages, width, page_count=PAGE_COUNTS[pdf])
            b = POPPLER.render(pdf, pages, width, page_count=PAGE_COUNTS[pdf])
            self.assertEqual(sorted(a), sorted(b))
            for n in pages:
                self.assertEqual(png_size(a[n]), png_size(b[n]),
                                 "%s page %d" % (os.path.basename(pdf), n))

    @needs_both
    def test_the_rotated_and_upright_pages_are_genuinely_different_shapes(self):
        """Guards the test above from passing because both backends are
        equally wrong -- 800x619 and 800x1036 are not interchangeable."""
        for backend in BACKENDS:
            pngs = backend.render(ROTATED, [ROTATED_PAGE, UPRIGHT_PAGE], 800,
                                  page_count=338)
            self.assertEqual(png_size(pngs[ROTATED_PAGE]), (800, 619),
                             backend.name)
            self.assertEqual(png_size(pngs[UPRIGHT_PAGE]), (800, 1036),
                             backend.name)


# ------------------------------------------------------------------ text

class TestText(unittest.TestCase):
    """One ranged call for the whole batch: one subprocess per page at
    ~130 ms of spawn overhead is two minutes for a 1000-page index."""

    HEADINGS = {1: "TECHNIQUES", 2: "FIRST RUN", 3: "SECOND RUN",
                4: "THIRD RUN"}

    def check(self, backend):
        pages = backend.text(SLIDES, [1, 2, 3, 4], page_count=4)
        self.assertEqual(sorted(pages), [1, 2, 3, 4])
        for n, heading in sorted(self.HEADINGS.items()):
            self.assertTrue(pages[n].strip(),
                            "%s returned empty text for page %d"
                            % (backend.name, n))
            self.assertIn(heading, pages[n],
                          "%s page %d does not look like page %d"
                          % (backend.name, n, n))

    @needs_mupdf
    def test_batched_mupdf(self):
        self.check(MUPDF)

    @needs_poppler
    def test_batched_poppler(self):
        self.check(POPPLER)

    def test_a_subset_stays_keyed_to_the_right_pages(self):
        """The \\f split is positional, so a gap in the request is exactly
        where page 3's text ends up filed under page 2."""
        for backend in BACKENDS:
            pages = backend.text(SLIDES, [2, 4], page_count=4)
            self.assertEqual(sorted(pages), [2, 4])
            self.assertIn("FIRST RUN", pages[2], backend.name)
            self.assertIn("THIRD RUN", pages[4], backend.name)

    def test_no_pages_requested_costs_no_subprocess(self):
        for backend in BACKENDS:
            self.assertEqual(backend.text(SLIDES, [], page_count=4), {})


# --------------------------------------------------------------- outline

class TestOutline(unittest.TestCase):

    # tests/fixtures/outline.tex, built with hyperref bookmarksdepth=4.
    # The depth sequence is the assertion that matters: the prototype took
    # depth from line.count("|") on `mutool show outline` output, which
    # writes that marker exactly once per line, so every outline was flat.
    EXPECTED = [
        (0, "Alpha", 1),
        (1, "Alpha One", 1),
        (2, "Alpha One A", 1),
        (1, "Alpha Two", 1),          # back up a level, mid-tree
        (0, "Beta", 2),
        (1, "Beta One", 2),
        (0, "Gamma", 3),
        (1, "Gamma One", 3),
        (2, "Gamma One A", 3),
        (3, "Gamma One A i", 3),
    ]

    @needs_mupdf
    def test_depths_titles_and_pages(self):
        self.assertTrue(MUPDF.supports_outline)
        self.assertEqual(MUPDF.outline(OUTLINE), self.EXPECTED)

    @needs_mupdf
    def test_the_depth_sequence_is_not_flat(self):
        depths = [d for d, _, _ in MUPDF.outline(OUTLINE)]
        self.assertEqual(depths, [0, 1, 2, 1, 0, 1, 0, 1, 2, 3])
        self.assertGreater(max(depths), 0, "outline came back flat")

    @needs_mupdf
    def test_named_destinations_resolve(self):
        """hyperref emits #nameddest=..., i.e. every LaTeX PDF. The prototype
        matched only '#page=N', so those outlines came back empty."""
        entries = MUPDF.outline(INHERITED)
        self.assertGreaterEqual(len(entries), 40)
        self.assertEqual(sorted(set(d for d, _, _ in entries)), [0, 1])
        for depth, title, page in entries:
            self.assertTrue(title)
            self.assertTrue(1 <= page <= 21, "%r -> page %d" % (title, page))

    @needs_mupdf
    def test_deeply_nested_outline(self):
        """pstricks-doc nests parts under sections -- malformed, but real.
        We report what the document says rather than flattening it."""
        depths = [d for d, _, _ in MUPDF.outline(ROTATED)]
        self.assertGreater(max(depths), 2)

    @needs_mupdf
    def test_a_document_with_a_flat_outline_still_works(self):
        entries = MUPDF.outline(SLIDES)
        self.assertEqual([(d, p) for d, _, p in entries],
                         [(0, 1), (0, 2), (0, 3), (0, 4)])

    @needs_poppler
    def test_poppler_says_it_cannot_and_returns_nothing(self):
        """poppler-utils ships no outline dumper, so the sidebar has to ask
        rather than assume."""
        self.assertFalse(POPPLER.supports_outline)
        self.assertEqual(POPPLER.outline(OUTLINE), [])


# --------------------------------------------------------------- fixtures

class TestFixturesArePresent(unittest.TestCase):
    """A missing fixture must fail here, not turn every real test into a
    confusing subprocess error."""

    def test_all_fixtures_exist(self):
        for pdf in list(PAGE_COUNTS) + [TRUNCATED]:
            self.assertTrue(os.path.isfile(pdf), pdf)

    def test_truncated_is_a_prefix_of_slides(self):
        with open(TRUNCATED, "rb") as f:
            head = f.read()
        with open(SLIDES, "rb") as f:
            whole = f.read(len(head) + 1)
        self.assertTrue(whole.startswith(head))
        self.assertLess(len(head), os.path.getsize(SLIDES))


if __name__ == "__main__":
    unittest.main(verbosity=2)


class TestTranslucentPng(unittest.TestCase):
    """A band that loads but paints nothing is the failure this guards.

    It is the same silent class as display:block on an <img>: the box is
    reserved, the layout looks right, and no pixels arrive. So the bytes are
    asserted rather than the fact that a decoder accepted them.
    """

    def raw(self, url):
        return decode_data_url(url)

    def test_header_declares_rgba(self):
        raw = self.raw(translucent_png((255, 224, 0, 96)))
        self.assertEqual(raw[:8], b"\x89PNG\r\n\x1a\n")
        width, height, depth, ctype = struct.unpack(">IIBB", raw[16:26])
        self.assertEqual((width, height, depth, ctype), (1, 1, 8, 6))

    def test_solid_png_is_still_rgb(self):
        """If solid_png ever grew an alpha channel the placeholder would stop
        holding the document height opaquely."""
        self.assertEqual(struct.unpack(">B", self.raw(solid_png((1, 2, 3)))[25:26])[0], 2)

    def test_pixel_carries_the_alpha_it_was_given(self):
        raw = self.raw(translucent_png((255, 224, 0, 96)))
        i = raw.find(b"IDAT")
        length = struct.unpack(">I", raw[i - 4:i])[0]
        self.assertEqual(zlib.decompress(raw[i + 4:i + 4 + length]),
                         b"\x00\xff\xe0\x00\x60")

    def test_transparent_and_opaque_differ(self):
        self.assertNotEqual(translucent_png((255, 224, 0, 0)),
                            translucent_png((255, 224, 0, 255)))

    def test_png_size_round_trips(self):
        self.assertEqual(png_size(self.raw(translucent_png((1, 2, 3, 4)))),
                         (1, 1))


class TestStextCapability(unittest.TestCase):

    def test_the_base_backend_declares_no_stext(self):
        self.assertFalse(Backend.supports_stext)
        self.assertIsNone(Backend.stext(None, "x.pdf", [1]))

    def test_mupdf_declares_stext_and_poppler_does_not(self):
        """Search has to refuse before spending a subprocess, so the answer
        must be readable off the class."""
        self.assertTrue(MuPdfBackend.supports_stext)
        self.assertFalse(PopplerBackend.supports_stext)


class TestLinks(unittest.TestCase):
    """Link rectangles, and the named-destination trap.

    Every cross-reference in a LaTeX PDF is a named destination
    (#nameddest=...), and mutool's resolveLink returns -1 for all of them if
    it is handed the Link object instead of the URI string. Getting that
    wrong yields links that all look external and none of which go anywhere
    -- which is exactly the bug the outline probe had before it was fixed,
    so these tests assert the resolution, not just the count.
    """

    @needs_mupdf
    def test_named_destinations_resolve_to_pages(self):
        links = MUPDF.links(INHERITED)
        self.assertTrue(links, "the DVI manual is full of cross-references")
        named = [l for l in links if l.uri.startswith("#nameddest=")]
        self.assertTrue(named)
        self.assertTrue(all(l.target is not None for l in named),
                        "a named destination resolved to no page: the URI "
                        "string form of resolveLink is what resolves these")

    @needs_mupdf
    def test_targets_are_zero_based_pages_inside_the_document(self):
        for link in MUPDF.links(INHERITED):
            if link.target is not None:
                self.assertGreaterEqual(link.target, 0)
                self.assertLess(link.target, PAGE_COUNTS[INHERITED])

    @needs_mupdf
    def test_boxes_are_inside_the_rendered_page(self):
        """Same coordinate space as the structured text, which is what lets
        one scale factor place both a highlight and a hotspot."""
        boxes = MUPDF.geometry(INHERITED)
        for link in MUPDF.links(INHERITED):
            box = boxes[link.page]
            x0, y0, x1, y1 = link.box
            self.assertGreaterEqual(x0, -1.0)
            self.assertGreaterEqual(y0, -1.0)
            self.assertLessEqual(x1, box.w_pt + 1.0)
            self.assertLessEqual(y1, box.h_pt + 1.0)
            self.assertLess(x0, x1)
            self.assertLess(y0, y1)

    @needs_mupdf
    def test_a_document_without_links_is_empty_not_an_error(self):
        self.assertEqual(MUPDF.links(OUTLINE), [])

    def test_the_base_backend_has_no_links(self):
        self.assertEqual(Backend.links(None, "x.pdf"), [])

    @needs_poppler
    def test_poppler_has_no_links(self):
        """poppler-utils ships no link dumper, so the feature degrades
        rather than failing."""
        self.assertEqual(POPPLER.links(INHERITED), [])


def decode_rgb_png(raw):
    """Minimal 8-bit RGB PNG decoder: (width, height, rows of (r,g,b)).

    Written out rather than skipped because the whole point of the tinted
    render is *which colours come out*, and asserting on file size or a
    header would test everything except that.
    """
    width = height = None
    idat = b""
    i = 8
    while i < len(raw):
        length = struct.unpack(">I", raw[i:i + 4])[0]
        tag = raw[i + 4:i + 8]
        data = raw[i + 8:i + 8 + length]
        if tag == b"IHDR":
            width, height, depth, ctype = struct.unpack(">IIBB", data[:10])
            assert depth == 8 and ctype == 2, (depth, ctype)
        elif tag == b"IDAT":
            idat += data
        i += 12 + length
    flat = zlib.decompress(idat)
    stride = width * 3
    rows, previous = [], bytearray(stride)
    pos = 0
    for _y in range(height):
        filt = flat[pos]
        line = bytearray(flat[pos + 1:pos + 1 + stride])
        pos += 1 + stride
        for x in range(stride):
            a = line[x - 3] if x >= 3 else 0
            b = previous[x]
            c = previous[x - 3] if x >= 3 else 0
            if filt == 1:
                line[x] = (line[x] + a) & 0xFF
            elif filt == 2:
                line[x] = (line[x] + b) & 0xFF
            elif filt == 3:
                line[x] = (line[x] + (a + b) // 2) & 0xFF
            elif filt == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[x] = (line[x] + pr) & 0xFF
        rows.append([tuple(line[x:x + 3]) for x in range(0, stride, 3)])
        previous = line
    return width, height, rows


@needs_mupdf
class TestRenderTinted(unittest.TestCase):
    """Scheme-matched dark mode: what colours actually come out.

    The property that matters is polarity independence. A page on white paper
    and a slide already on a dark background must BOTH end up with the
    editor's background behind them -- a fixed mapping turns the second one
    light, which is exactly the bug this feature was redesigned around.
    """

    INK = 0xd8dee9          # Mariana foreground
    PAPER = 0x303841        # Mariana background

    def dominant(self, pdf, page):
        """The page's most common colour -- its background.

        Not a corner pixel: mutool antialiases the page edge, so pixel (2,2)
        of a white page comes back around (68,76,85) rather than the
        background it is a hair away from. The modal colour is what "the
        paper" means.
        """
        got = MUPDF.render_tinted(pdf, [page], 120, self.INK, self.PAPER,
                                  page_count=PAGE_COUNTS[pdf])
        self.assertIn(page, got)
        _w, _h, rows = decode_rgb_png(got[page])
        counts = {}
        for row in rows:
            for pixel in row:
                counts[pixel] = counts.get(pixel, 0) + 1
        return max(counts, key=counts.get)

    def near_background(self, colour):
        """Is this colour the editor's background rather than its ink?

        Not an equality: tint is a linear map from the source's black and
        white points, so only a page whose paper is *pure* white lands on the
        background exactly. slides.pdf's background is (30,30,30), which maps
        to (68,76,85) -- close to the editor background, nowhere near its
        foreground. That is the property worth asserting.
        """
        background = (0x30, 0x38, 0x41)
        foreground = (0xd8, 0xde, 0xe9)
        to_bg = sum(abs(colour[i] - background[i]) for i in range(3))
        to_fg = sum(abs(colour[i] - foreground[i]) for i in range(3))
        return to_bg < to_fg, to_bg, to_fg

    def test_a_white_page_lands_on_the_scheme_background(self):
        colour = self.dominant(INHERITED, 1)
        near, to_bg, to_fg = self.near_background(colour)
        self.assertTrue(near, "white paper gave %s" % (colour,))
        self.assertLess(to_bg, 30, "white paper gave %s, wanted about "
                                   "(48,56,65)" % (colour,))

    def test_a_coloured_diagram_keeps_its_hue(self):
        """The property this pipeline exists for.

        A plain tint maps black and white onto two colours and complements
        everything between them, so a yellow curve comes out blue -- measured
        at 177 degrees of hue shift. invertLuminance flips light and dark
        without touching hue, which is what a reader notices on any document
        with figures.
        """
        import colorsys

        def hue(pixel):
            return colorsys.rgb_to_hsv(*[v / 255.0 for v in pixel])[0] * 360

        page = 11                       # the most colourful of the first 80
        plain = MUPDF.render(ROTATED, [page], 400,
                             page_count=PAGE_COUNTS[ROTATED])[page]
        w, h, before = decode_rgb_png(plain)
        spread, at = 0, None
        for y in range(0, h, 2):
            for x in range(0, w, 2):
                r, g, b = before[y][x]
                if max(r, g, b) - min(r, g, b) > spread:
                    spread, at = max(r, g, b) - min(r, g, b), (x, y)
        self.assertIsNotNone(at, "no colour on the fixture page")
        self.assertGreater(spread, 60, "fixture page is not colourful enough")

        got = MUPDF.render_tinted(ROTATED, [page], 400, self.INK, self.PAPER,
                                  page_count=PAGE_COUNTS[ROTATED])[page]
        _w, _h, after = decode_rgb_png(got)
        x, y = at
        shift = abs(hue(after[y][x]) - hue(before[y][x]))
        shift = min(shift, 360 - shift)
        self.assertLess(shift, 45,
                        "%s became %s: %.0f degrees of hue shift, which is "
                        "the complement a plain inversion gives"
                        % (before[y][x], after[y][x], shift))

    def test_an_already_dark_page_stays_dark(self):
        """The bug this feature was redesigned around: a fixed mapping turns
        a dark slide deck into a light one."""
        colour = self.dominant(SLIDES, 1)
        near, to_bg, to_fg = self.near_background(colour)
        self.assertTrue(near, "slide background %s is nearer the editor "
                              "foreground (%d) than its background (%d)"
                              % (colour, to_fg, to_bg))

    def test_both_polarities_end_up_on_the_dark_side(self):
        for pdf, page in ((INHERITED, 1), (SLIDES, 1)):
            colour = self.dominant(pdf, page)
            self.assertTrue(self.near_background(colour)[0],
                            "%s page %d gave %s"
                            % (os.path.basename(pdf), page, colour))

    def test_a_rotated_page_is_tinted_like_any_other(self):
        got = MUPDF.render_tinted(ROTATED, [ROTATED_PAGE], 120, self.INK,
                                  self.PAPER, page_count=PAGE_COUNTS[ROTATED])
        w, h, rows = decode_rgb_png(got[ROTATED_PAGE])
        self.assertGreater(w, h, "page 112 is the landscape one")
        counts = {}
        for row in rows:
            for pixel in row:
                counts[pixel] = counts.get(pixel, 0) + 1
        self.assertTrue(self.near_background(max(counts, key=counts.get))[0])

    def test_a_batch_comes_back_whole(self):
        got = MUPDF.render_tinted(SLIDES, [1, 2, 3, 4], 120, self.INK,
                                  self.PAPER, page_count=4)
        self.assertEqual(sorted(got), [1, 2, 3, 4])

    def test_pages_outside_the_document_are_dropped(self):
        got = MUPDF.render_tinted(SLIDES, [1, 99], 120, self.INK, self.PAPER,
                                  page_count=4)
        self.assertEqual(sorted(got), [1])

    def test_no_temp_directory_survives_the_call(self):
        import glob, tempfile as tf
        before = set(glob.glob(os.path.join(tf.gettempdir(), "pdfpane-tint-*")))
        MUPDF.render_tinted(SLIDES, [1], 120, self.INK, self.PAPER, page_count=4)
        after = set(glob.glob(os.path.join(tf.gettempdir(), "pdfpane-tint-*")))
        self.assertEqual(after - before, set())

    def test_poppler_declines_rather_than_pretending(self):
        self.assertFalse(PopplerBackend.supports_tint)
        self.assertIsNone(Backend.render_tinted(None, "x.pdf", [1], 100, 0, 0))

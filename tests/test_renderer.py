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
    verify.pdf             one case per page; verify.json says which page is
                            which, read back out of the PDF by its build script
"""

import ast
import base64
import contextlib
import hashlib
import io
import json
import ntpath
import os
import re
import shutil
import signal
import subprocess
import struct
import sys
import tempfile
import time
import unittest
import zlib
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.join(os.path.dirname(HERE), "core")
sys.path.insert(0, CORE)
sys.path.insert(0, HERE)

# Before renderer is imported, and whether or not tests/run.py runs this
# module: no row here may run a real clipboard tool or login shell.
import clipboard_guard_arm  # noqa: E402
clipboard_guard_arm.arm()

from renderer import (MAX_RASTER_PIXELS, Backend, DamagedDocument,
                      MuPdfBackend, PageBox, PasswordRequired, PopplerBackend,
                      PageAnnotation, RendererError, WrongPassword,
                      bounded_width,
                      clamp_pages, contiguous_runs, detect_backend, encode_png,
                      find_tool, normalise_rotate, page_spec, parse_color,
                      png_size, raster_height_cap, run, run_bytes, solid_png,
                      split_pngs, timed_out, translucent_png, win_to_wsl,
                      wsl_to_win)
from platforms import on_platform
import renderer
import pdftext
from layout import Layout, render_px
import planted_spin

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


# ------------------------------------------------------- built-here fixtures

# The geometry and cost findings need pages no real document in tests/fixtures
# has: a CropBox larger than its MediaBox, a /Rotate of 45, a page 20000 pt
# tall. Four more checked-in binaries would be four more files nobody can read
# in a diff, so they are built from the source below, where every rectangle is
# visible. Both tools accept these: they are plain PDF 1.7 with a real xref.

BUILT = None            # a temp dir, made by setUpModule


def setUpModule():
    global BUILT
    BUILT = tempfile.mkdtemp(prefix="pdfpane-tests-")


def tearDownModule():
    shutil.rmtree(BUILT, ignore_errors=True)


def _rect(box):
    return " ".join("%g" % v for v in box)


def build_pdf(name, media, crop=None, rot=None):
    """A one-page PDF with the boxes asked for. Returns its path."""
    body = (b"BT /F1 24 Tf 40 60 Td (PdfPane) Tj ET\n"
            b"0 0 1 rg 20 20 200 200 re f\n")
    page = "<< /Type /Page /Parent 2 0 R /MediaBox [%s]" % _rect(media)
    if crop is not None:
        page += " /CropBox [%s]" % _rect(crop)
    if rot is not None:
        page += " /Rotate %d" % rot
    page += " /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>"
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
            page.encode("ascii"),
            b"<< /Length %d >>\nstream\n" % len(body) + body + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, obj in enumerate(objs):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % (i + 1) + obj + b"\nendobj\n"
    start = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += (b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (len(objs) + 1, start))
    path = os.path.join(BUILT, name)
    with open(path, "wb") as f:
        f.write(bytes(out))
    return path


def break_the_xref(src, name):
    """A byte-for-byte copy of `src` with its startxref offset overwritten.

    Nothing else changes -- every object is intact and the file still ends
    %%EOF -- so this is the ordinary damage that makes mutool rebuild the
    xref and then read the document perfectly.
    """
    data = open(src, "rb").read()
    m = re.compile(rb"startxref\s*(\d+)").search(data, data.rfind(b"startxref"))
    assert m, src
    path = os.path.join(BUILT, name)
    with open(path, "wb") as f:
        f.write(data[:m.start(1)] + b"9" * len(m.group(1)) + data[m.end(1):])
    return path


def encrypt(src, name, user, owner):
    """An aes-128 copy of `src`, or None if mutool declined to make one.

    mutool is the only encryptor on the machine, so the poppler password
    tests depend on it too -- which is a skip, not a failure, on a box that
    has only poppler.
    """
    if MUPDF is None:
        return None
    path = os.path.join(BUILT, name)
    run(MUPDF.argv("mutool", "clean", "-E", "aes-128", "-U", user,
                   "-O", owner, MUPDF.path(src), MUPDF.path(path)))
    return path if os.path.exists(path) else None


def make_hybrid(src, dst):
    """Write `src`, a PDF with one classic xref table, to `dst` as a
    hybrid-reference file laid out the way Word lays out slides.pdf: a
    cross-reference stream listing every object, then an update section
    whose trailer names that stream with /XRefStm and whose /Prev is the
    original table. Nothing is hidden in an object stream, which changes
    nothing a reader resolves: what matters is that the stream lists the
    pages, and Word's lists every object too.
    """
    data = open(src, "rb").read()
    start = int(re.findall(rb"startxref\s+(\d+)", data)[-1])
    assert data[start:start + 4] == b"xref", "%s has no xref table" % src
    tail = data.find(b"trailer", start)
    words = data[start + 4:tail].split()
    rows, i = {}, 0
    while i < len(words):
        first, count = int(words[i]), int(words[i + 1])
        i += 2
        for num in range(first, first + count):
            rows[num] = (int(words[i]), int(words[i + 1]), words[i + 2])
            i += 3
    trailer = data[tail:data.find(b"startxref", tail)]
    size = int(re.search(rb"/Size\s+(\d+)", trailer).group(1))
    refs = b" ".join(m.group(0) for m in re.finditer(
        rb"/(?:Root|Info)\s+\d+\s+\d+\s+R", trailer))
    out = bytearray(data if data.endswith(b"\n") else data + b"\n")
    stream_at = len(out)
    rows[size] = (stream_at, 0, b"n")       # the stream lists itself
    packed = zlib.compress(b"".join(
        struct.pack(">BIH", 1 if kind == b"n" else 0, offset, min(gen, 65535))
        for offset, gen, kind in (rows[n] for n in range(size + 1))))
    out += (b"%d 0 obj\n<< /Type /XRef /Size %d /W [1 4 2] %s"
            b" /Filter /FlateDecode /Length %d >>\nstream\r\n"
            % (size, size + 1, refs, len(packed)))
    out += packed + b"\r\nendstream\nendobj\n"
    update_at = len(out)
    out += (b"xref\n%d 1\n%010d 00000 n\r\ntrailer\n<< /Size %d %s"
            b" /Prev %d /XRefStm %d >>\nstartxref\n%d\n%%%%EOF\n"
            % (size, stream_at, size + 1, refs, start, stream_at,
               update_at))
    with open(dst, "wb") as f:
        f.write(bytes(out))
    return dst


def last_section(pdf):
    """The bytes from the newest xref section on: its table and trailer,
    or its cross-reference stream's dictionary."""
    with open(pdf, "rb") as fh:
        data = fh.read()
    return data[int(re.findall(rb"startxref\s+(\d+)", data)[-1]):]


def raster_size(backend, pdf, page=1, width=300, **kw):
    """(w, h) of what this backend actually rasterises. The ground truth
    every geometry assertion below is checked against."""
    got = backend.render(pdf, [page], width, **kw)
    assert page in got, "%s rendered nothing for %s" % (backend.name, pdf)
    return png_size(got[page])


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
        root = CORE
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
        self.assertIsNone(find_tool("pdfpane-no-such-tool"))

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

    def test_the_declared_size_is_the_pngs_size(self):
        """Layout.page_size is the <img> box a page is declared at; a box a
        row short of its PNG makes minihtml squeeze the page by that row
        (verify.pdf p. 1 at 1809: 2558 declared, 2559 drawn, before
        layout.drawn_px). Portrait, landscape and /Rotate 90 boxes at widths
        whose exact heights fall below, at and above .5, plain and tinted."""
        cases = ((SLIDES, [1]), (ROTATED, [1, 111, 112, 113]),
                 (INHERITED, [1, 7]), (VERIFY, [1, 17]))
        for backend in BACKENDS:
            for pdf, pages in cases:
                boxes = backend.geometry(pdf)
                lay = Layout(boxes)
                for width in (300, 613, 1000, 1809):
                    lay.set_width(width)
                    runs = [backend.render(pdf, pages, width,
                                           page_count=len(boxes))]
                    if backend.supports_tint:
                        runs.append(backend.render_tinted(
                            pdf, pages, width, 0x000000, 0xffffff,
                            page_count=len(boxes)))
                    for pngs in runs:
                        for page, png in pngs.items():
                            self.assertEqual(
                                png_size(png), lay.page_size(page - 1),
                                "%s %s page %d at width %d"
                                % (backend.name, os.path.basename(pdf),
                                   page, width))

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


# ------------------------------------------------- 077 rows: exact dims

def one_page_pdf(path, media, crop=None, rotate=0):
    """A one-page PDF of a hostile box: a cross over the MediaBox."""
    content = ("0 0 0 RG 2 w %g %g m %g %g l S %g %g m %g %g l S"
               % (media[0], media[1], media[2], media[3],
                  media[0], media[3], media[2], media[1])).encode()
    page = "<< /Type /Page /Parent 2 0 R /MediaBox [%s] %s %s " \
        "/Contents 4 0 R >>" % (
            " ".join("%g" % v for v in media),
            ("/CropBox [%s]" % " ".join("%g" % v for v in crop))
            if crop else "", ("/Rotate %d" % rotate) if rotate else "")
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>", page.encode(),
            b"<< /Length %d >>\nstream\n" % len(content) + content
            + b"\nendstream"]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += (b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (len(objs) + 1, xref))
    with open(path, "wb") as f:
        f.write(out)


#: The design's hostile boxes (design-rows.md §6): X-ROW-FLOAT's, a 4:3 box
#: pdfinfo rounds, an offset and an inset CropBox, /Rotate 270 and 90, a
#: square (X-ROW-POPPLER's).
HOSTILE = {"odd.pdf": ([0, 0, 433.13, 611.97], None, 0),
           "beamer.pdf": ([0, 0, 362.835, 272.126], None, 0),
           "crop-offset.pdf": ([0, 0, 612, 792], [37.3, 51.7, 571.1, 760.9],
                               0),
           "rot270.pdf": ([0, 0, 595.276, 841.89], None, 270),
           "rot90-crop.pdf": ([0, 0, 612, 792], [20.5, 30.25, 600, 780], 90),
           "square.pdf": ([0, 0, 600, 600], None, 0)}
#: Each scale with a width on its grid; his real 125 / 150 % fits first.
SCALED = ((1.25, 1424), (1.25, 612), (1.5, 1168), (1.5, 802), (1.75, 1000),
          (2.0, 613))


class TestExactRows(unittest.TestCase):
    """077 rows (design-rows.md rev 2): at a display scale every page is
    drawn at exactly its box's device px, raster_dims, on every path."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="exact rows ")    # a space
        cls.hostile = []
        for name, (media, crop, rotate) in sorted(HOSTILE.items()):
            path = os.path.join(cls.tmp, name)
            one_page_pdf(path, media, crop, rotate)
            cls.hostile.append((path, [1]))
        cls.tall = os.path.join(cls.tmp, "tall.pdf")
        one_page_pdf(cls.tall, [0, 0, 612, 20000])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def runs(self, backend, pdf, pages, width, dims, count):
        """The plain render and, where there is one, the tinted."""
        got = [backend.render(pdf, pages, width, page_count=count,
                              dims=dims)]
        if backend.supports_tint:
            got.append(backend.render_tinted(pdf, pages, width, 0x000000,
                                             0xffffff, page_count=count,
                                             dims=dims))
        return got

    def test_every_page_is_drawn_at_exactly_its_box(self):
        """The PNG is (W s, H s) -- page_size times the scale -- for every
        fixture page and hostile box, on mutool's draw and tint and on
        pdftoppm; each mixed-size call (verify's A4, landscape, rotated and
        narrow pages together) groups by size."""
        cases = [(SLIDES, [1]), (ROTATED, [1, 111, 112]),
                 (VERIFY, [1, 17, 18, 19]), (INHERITED, [1])] + self.hostile
        for backend in BACKENDS:
            for pdf, pages in cases:
                boxes = backend.geometry(pdf)
                lay = Layout(boxes)
                for scale, width in SCALED:
                    lay.set_width(width, scale)
                    dims = {n: renderer.raster_dims(width, scale,
                                                    boxes[n - 1])
                            for n in pages}
                    for pngs in self.runs(backend, pdf, pages,
                                          render_px(width, scale), dims,
                                          len(boxes)):
                        self.assertEqual(sorted(pngs), pages)
                        for n, png in pngs.items():
                            w, h = lay.page_size(n - 1)
                            label = "%s %s p%d at %d x %.2f" % (
                                backend.name, os.path.basename(pdf), n,
                                width, scale)
                            self.assertEqual(dims[n], (w * scale, h * scale),
                                             label)
                            self.assertEqual(png_size(png), dims[n], label)

    def test_without_dims_every_call_is_masters(self):
        """No dims (1.0, a box not read): master's argv and the tint
        script's page arguments, unchanged."""
        if MUPDF is not None:
            plain = MUPDF._draw_argv(VERIFY, "1-3", 1424, True, "pw",
                                     MAX_RASTER_PIXELS)
            self.assertEqual(
                plain[plain.index("draw"):],
                ["draw", "-o", "-", "-F", "png", "-w", "1424", "-h",
                 str(MAX_RASTER_PIXELS // 1424), "-I", "-p", "pw",
                 MUPDF.path(VERIFY), "1-3"])
            sized = MUPDF._draw_argv(VERIFY, "1", 1424, False, None,
                                     MAX_RASTER_PIXELS, (1780, 2515))
            self.assertEqual(
                sized[sized.index("draw"):],
                ["draw", "-o", "-", "-F", "png", "-w", "1780", "-h", "2515",
                 "-f", MUPDF.path(VERIFY), "1"])
            seen = []

            def run_js(script, pdf, args, password=None):
                seen.append(list(args))
                return 0, "", ""
            with mock.patch.object(MUPDF, "_run_js", run_js):
                MUPDF.render_tinted(VERIFY, [1, 2], 1424, 0, 0xffffff,
                                    page_count=70)
                MUPDF.render_tinted(VERIFY, [1, 2], 1780, 0, 0xffffff,
                                    page_count=70,
                                    dims={1: (1780, 2515)})
            self.assertEqual(seen[0][8:], ["1", "2"])
            self.assertEqual(seen[1][8:], ["1:1780:2515", "2"])
        if POPPLER is not None:
            plain = POPPLER._draw_argv(VERIFY, 1, 3, 1424, None)
            self.assertEqual(plain[plain.index("-scale-to-y") + 1], "-1")
            sized = POPPLER._draw_argv(VERIFY, 1, 1, 1780, None, 2515)
            self.assertEqual(sized[sized.index("-scale-to-y") + 1], "2515")
            self.assertEqual(sized.count("-scale-to-y"), 1)

    def test_raster_dims(self):
        """None at 1.0 and for a box not read; the box times the scale;
        past the bound only when bounded_width really cuts the width."""
        box = renderer.PageBox(595.276, 841.89)
        self.assertIsNone(renderer.raster_dims(1424, 1.0, box))
        self.assertIsNone(renderer.raster_dims(
            1424, 1.25, renderer.PageBox(500.0, 0.0)))
        self.assertEqual(renderer.raster_dims(1424, 1.25, box), (1780, 2515))
        self.assertEqual(renderer.raster_dims(1168, 1.5, box), (1752, 2478))
        tall = renderer.PageBox(612.0, 20000.0)
        wb, hb = renderer.raster_dims(1424, 2.0, tall)
        self.assertEqual((wb, hb), (1106, 36144))
        self.assertLessEqual(wb * hb, MAX_RASTER_PIXELS)
        # The attack's a1 A1-3 / a2 F5: a box a little over the bound whose
        # width bounded_width does not cut is drawn exact, not short.
        edge = renderer.PageBox(600.0, 1523.3719)
        self.assertEqual(renderer.bounded_width(3969, 600.0, 1523.3719),
                         3969)
        self.assertEqual(renderer.raster_dims(2268, 1.75, edge),
                         (3969, 10080))

    def test_past_the_bound_every_path_draws_the_bound_exactly(self):
        """R4: a 612 x 20000 pt page at 2.0 and a 1424-unit fit is drawn
        1106 x 36144 on every path -- master's draw path drew 430 x 14044
        under its fit-within -h."""
        for backend in BACKENDS:
            box = backend.geometry(self.tall)[0]
            dims = {1: renderer.raster_dims(1424, 2.0, box)}
            self.assertEqual(dims[1], (1106, 36144))
            for pngs in self.runs(backend, self.tall, [1], 2848, dims, 1):
                self.assertEqual(png_size(pngs[1]), (1106, 36144),
                                 backend.name)

    @needs_poppler
    def test_a_box_poppler_did_not_read_draws_as_before(self):
        """The attack's A1-5: degen.pdf p. 2 is 500 x 0.0001 pt; pdfinfo
        says 0.00, so the box is not read and the page is drawn without
        dims, as master drew it (dims 500 x 500 made pdftoppm refuse it)."""
        degen = os.path.join(FIXTURES, "degen.pdf")
        boxes = POPPLER.geometry(degen)
        self.assertIsNone(renderer.raster_dims(1000, 1.25, boxes[1]))
        pngs = POPPLER.render(degen, [2], 1250, page_count=len(boxes),
                              dims={})
        self.assertIn(2, pngs)

    @needs_mupdf
    def test_a_band_sits_on_its_ink(self):
        """The attack's a3 §0, the page maps' y_ratio: verify p. 1 at 125 %
        and a 1424-unit fit is drawn 2515 rows for its exact 2517.43; the
        page number at its foot moves up 2 device rows, and Layout.y_at --
        the map every band, hit and jump goes through -- moves with it.
        Measured against the same page drawn uniform at 1780 px: the ink
        sits where the map says to within a row, as it does uniform."""
        x0, y0, x1 = 295.641, 737.96249, 298.6737   # stext bbox, mutool
        boxes = MUPDF.geometry(VERIFY)
        lay = Layout(boxes)
        lay.set_width(1424, 1.25)
        dims = renderer.raster_dims(1424, 1.25, boxes[0])
        exact = MUPDF.render(VERIFY, [1], 1780, page_count=len(boxes),
                             dims={1: dims})[1]
        uniform = MUPDF.render(VERIFY, [1], 1780, page_count=len(boxes))[1]

        def ink_top(png):
            """The first row in the page's last fifth with ink in the page
            number's columns: decoded a row at a time (a whole decode of
            two 4.5 Mpx pages as tuples is ~1 GB)."""
            w, h = png_size(png)
            cols = range(int(x0 * w / boxes[0].w_pt) - 2,
                         int(x1 * w / boxes[0].w_pt) + 3)
            for r, line in png_rows(png):
                if r >= int(h * 0.8) and any(
                        sum(line[3 * c:3 * c + 3]) < 384 for c in cols):
                    return r
            return None
        top = lay.offsets()[0] + lay.chrome
        mapped = (lay.y_at(0, y0) - top) * 1.25          # device rows
        uniform_mapped = y0 * 1780 / boxes[0].w_pt
        drift = (ink_top(exact) - mapped) \
            - (ink_top(uniform) - uniform_mapped)
        self.assertEqual(png_size(exact), (1780, 2515))
        self.assertLessEqual(abs(drift), 1.0, drift)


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
        self.assertEqual([e[:3] for e in MUPDF.outline(OUTLINE)[0]], self.EXPECTED)

    @needs_mupdf
    def test_the_depth_sequence_is_not_flat(self):
        depths = [d for d, _, _, _ in MUPDF.outline(OUTLINE)[0]]
        self.assertEqual(depths, [0, 1, 2, 1, 0, 1, 0, 1, 2, 3])
        self.assertGreater(max(depths), 0, "outline came back flat")

    @needs_mupdf
    def test_named_destinations_resolve(self):
        """hyperref emits #nameddest=..., i.e. every LaTeX PDF. The prototype
        matched only '#page=N', so those outlines came back empty."""
        entries = MUPDF.outline(INHERITED)[0]
        self.assertGreaterEqual(len(entries), 40)
        self.assertEqual(sorted(set(d for d, _, _, _ in entries)), [0, 1])
        for depth, title, page, _spot in entries:
            self.assertTrue(title)
            self.assertTrue(1 <= page <= 21, "%r -> page %d" % (title, page))

    @needs_mupdf
    def test_deeply_nested_outline(self):
        """pstricks-doc nests parts under sections -- malformed, but real.
        We report what the document says rather than flattening it."""
        depths = [d for d, _, _, _ in MUPDF.outline(ROTATED)[0]]
        self.assertGreater(max(depths), 2)

    @needs_mupdf
    def test_a_document_with_a_flat_outline_still_works(self):
        entries = MUPDF.outline(SLIDES)[0]
        self.assertEqual([(d, p) for d, _, p, _ in entries],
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

    def test_and_copy_image_s(self):
        """Row 1.2: Copy > Image's, built by build-picture-fixtures.py, and
        the one input it does not make."""
        for name in ("pictures.pdf", "slow.pdf", "deeparr.pdf",
                     "pictures-alpha.jp2"):
            self.assertTrue(os.path.isfile(os.path.join(FIXTURES, name)),
                            name)

    def test_truncated_is_a_prefix_of_slides(self):
        with open(TRUNCATED, "rb") as f:
            head = f.read()
        with open(SLIDES, "rb") as f:
            whole = f.read(len(head) + 1)
        self.assertTrue(whole.startswith(head))
        self.assertLess(len(head), os.path.getsize(SLIDES))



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

    #: One link line as _LINKS_JS prints it: page 0, its box, page 2.
    K_LINE = "K\t0\t10\t20\t30\t40\t2\t-\t-\t#nameddest=a\n"

    def _faking_run_js(self, answer):
        """MUPDF._run_js answering `answer`, (rc, stdout, stderr), for the
        rest of the test."""
        if "_run_js" not in vars(MUPDF):
            self.addCleanup(delattr, MUPDF, "_run_js")
        MUPDF._run_js = lambda *a, **kw: answer

    @needs_mupdf
    def test_a_cut_read_raises_and_says_why(self):
        """Triage 018 (c), as annotations() since 9c19ffe: a run cut by its
        timeout, or by a throw or a crash after page 1's links, was read
        as the file's whole answer -- the tab kept the pages before the
        cut as all its links. Revert: links() without its rc/timeout
        check."""
        for rc, err, said in (
                (-1, "TIMED OUT after 120s: mutool", "timed out after 120s"),
                (1, "Error: planted\n", "Error: planted"),
                (-11, "", "killed by signal 11")):
            self._faking_run_js((rc, self.K_LINE, err))
            with self.assertRaises(RendererError) as caught:
                MUPDF.links("/some where/x.pdf")
            self.assertEqual(str(caught.exception), "x.pdf: " + said,
                             (rc, err))

    @needs_mupdf
    def test_a_clean_read_is_believed(self):
        """The control: rc 0, a warning on stderr: the links as printed."""
        self._faking_run_js((
            0, self.K_LINE, "warning: ICC support is not available\n"))
        self.assertEqual([(l.page, l.box, l.target, l.uri)
                          for l in MUPDF.links("x.pdf")],
                         [(0, (10.0, 20.0, 30.0, 40.0), 2, "#nameddest=a")])

    def test_the_base_backend_has_no_links(self):
        self.assertEqual(Backend.links(None, "x.pdf"), [])

    @needs_poppler
    def test_poppler_has_no_links(self):
        """poppler-utils ships no link dumper, so the feature degrades
        rather than failing."""
        self.assertEqual(POPPLER.links(INHERITED), [])


class TestAnnotations(unittest.TestCase):
    """The annotations a file already carries.

    `inherited-box.pdf` turned out to have one all along -- a `/Text` note
    on page 6, put there by whoever built the DVI manual -- so this reads a
    real document's real annotation rather than one the suite wrote for
    itself. The write side is fixture-built, because no shipped fixture has
    a text-markup annotation and that is the kind with more than one rect.
    """

    @needs_mupdf
    def test_a_real_document_reports_its_annotation(self):
        found = MUPDF.annotations(INHERITED)
        self.assertEqual(len(found), 1, "the DVI manual has one /Text note")
        note = found[0]
        self.assertEqual(note.page, 5)
        self.assertEqual(note.kind, "Text")
        self.assertEqual(len(note.rects), 1)
        self.assertTrue(note.contents, "it carries text")

    def copy(self, name="inherited-box.pdf"):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        dst = os.path.join(tmp, name)
        shutil.copy(os.path.join(HERE, "fixtures", name), dst)
        return dst

    @needs_mupdf
    def test_a_note_keeps_its_line_breaks(self):
        """The transport is tab-separated lines, so the contents travel as
        JSON. The first version flattened [\\r\\n\\t]+ to spaces, which
        destroyed the breaks of every note in every document -- and then
        made every edit and removal of such a note fail to match, because
        what was compared was not what was in the file. Found on a thesis
        whose reviewer notes carry three, six and eleven breaks."""
        pdf = self.copy()
        note = "first line\nsecond line\n\nafter a blank one\twith a tab"
        MUPDF.write_annotations(pdf, [PageAnnotation(
            0, "Text", [(100.0, 100.0, 118.0, 118.0)], note)])
        found = [a for a in MUPDF.annotations(pdf)
                 if a.kind == "Text" and "first line" in a.contents]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].contents, note)
        self.assertEqual(found[0].contents.count("\n"), 3)

    @needs_mupdf
    def test_an_annotation_carries_its_author_and_date(self):
        """Who made a mark, and when -- the /T and /M entries.

        Not read at all until 2026-08-28, which is why a thesis carrying a
        reviewer's name under all 69 of its notes showed none of them. The
        fixture's own note has an empty /T, so a test that only read that
        one would pass whether or not the field was transported: this puts
        a real name and a real date in and reads them back.

        MEASURED against mutool 1.23.10: getAuthor() answers with a string
        and getModificationDate() with a Date OBJECT, not the
        "D:20240820190655-06'00'" the file stores.
        """
        pdf = self.copy()
        script = os.path.join(os.path.dirname(pdf), "sign.js")
        with open(script, "w") as fh:
            fh.write("""
var doc = Document.openDocument(scriptArgs[0]);
var page = doc.loadPage(0);
var a = page.createAnnotation('Text');
a.setRect([50, 50, 74, 74]);
a.setContents("a note with a name on it");
a.setAuthor("R. Marginal");
a.setModificationDate(new Date(Date.UTC(2024, 7, 20, 19, 6, 55)));
a.update();
doc.save(scriptArgs[0], 'incremental');
""")
        subprocess.run(MUPDF.argv("mutool", "run", MUPDF.path(script),
                                  MUPDF.path(pdf)), capture_output=True)
        found = [a for a in MUPDF.annotations(pdf)
                 if "a name on it" in a.contents]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].author, "R. Marginal")
        self.assertTrue(found[0].when.startswith("2024-08-20"),
                        "date came back as %r" % found[0].when)
        self.assertEqual(found[0].byline(), "R. Marginal, 20 Aug 2024")

    @needs_mupdf
    def test_a_mark_we_make_is_dated_and_optionally_signed(self):
        """mutool sets NEITHER on its own -- measured 2026-08-28, a mark
        PdfPane wrote came back with no /T and no /M at all, so the reader's
        own notes were the only ones in their own panel with no byline.

        The date always: it is a fact, and every other producer writes one.
        The name only when asked for, and an empty author writes no key
        rather than the word "anonymous", which other readers would show as
        if it were somebody's name.
        """
        pdf = self.copy()
        MUPDF.write_annotations(pdf, [PageAnnotation(
            0, "Text", [(100.0, 100.0, 118.0, 118.0)], "signed")],
            author="R. Marginal")
        MUPDF.write_annotations(pdf, [PageAnnotation(
            0, "Text", [(140.0, 140.0, 158.0, 158.0)], "unsigned")])
        by = {a.contents: a for a in MUPDF.annotations(pdf)}
        self.assertEqual(by["signed"].author, "R. Marginal")
        self.assertEqual(by["unsigned"].author, "",
                         "an unset author writes no name at all")
        for contents in ("signed", "unsigned"):
            self.assertTrue(by[contents].when,
                            "%s carries no date" % contents)

    @needs_mupdf
    def test_editing_can_keep_or_claim_the_provenance(self):
        """Whose the note is after somebody else edits its text.

        `claim` False is the default and the reason is that provenance is
        the thing you cannot get back: a claimed note has silently lost who
        raised the point. The "Edited by" line the keep path leaves in the
        text is the viewer's business, not this module's.
        """
        pdf = self.copy()
        # Dated 2020 on purpose. Writing it now and claiming it a
        # millisecond later lands both in the same second -- /M has
        # one-second resolution -- and the test would pass whether or not
        # the date moved at all.
        script = os.path.join(os.path.dirname(pdf), "old.js")
        with open(script, "w") as fh:
            fh.write("""
var doc = Document.openDocument(scriptArgs[0]);
var page = doc.loadPage(0);
var a = page.createAnnotation('Text');
a.setRect([100, 100, 118, 118]);
a.setContents("theirs");
a.setAuthor("R. Marginal");
a.setModificationDate(new Date(Date.UTC(2020, 0, 2, 3, 4, 5)));
a.update();
doc.save(scriptArgs[0], 'incremental');
""")
        subprocess.run(MUPDF.argv("mutool", "run", MUPDF.path(script),
                                  MUPDF.path(pdf)), capture_output=True)
        original = [a for a in MUPDF.annotations(pdf)
                    if a.contents == "theirs"][0]
        self.assertTrue(original.when.startswith("2020-01-02"),
                        "fixture date did not take: %r" % original.when)

        MUPDF.update_annotations(pdf, [(original, "theirs, fixed")],
                                 author="Someone Else", claim=False)
        kept = [a for a in MUPDF.annotations(pdf)
                if a.contents == "theirs, fixed"][0]
        self.assertEqual(kept.author, "R. Marginal",
                         "keep must not take the note from its author")
        self.assertEqual(kept.when, original.when, "nor re-date it")

        MUPDF.update_annotations(pdf, [(kept, "now mine")],
                                 author="Someone Else", claim=True)
        claimed = [a for a in MUPDF.annotations(pdf)
                   if a.contents == "now mine"][0]
        self.assertEqual(claimed.author, "Someone Else")
        self.assertNotEqual(claimed.when, original.when,
                            "claim means the date moves too")

    @needs_mupdf
    def test_an_annotation_without_a_date_says_nothing(self):
        """A missing /M reads back at the epoch, so the guard is a real
        one: without it every unsigned note in every document would claim
        to have been written in 1970."""
        found = [a for a in MUPDF.annotations(INHERITED)]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].author, "", "the fixture signs nothing")
        self.assertEqual(found[0].when, "", "the epoch is not a date")
        self.assertEqual(found[0].byline(), "")

    @needs_mupdf
    def test_a_note_with_breaks_can_still_be_matched(self):
        """Which is the half that was silently broken: edit and remove
        identify an annotation by its contents, so a flattened read made
        both no-ops on exactly the notes people write."""
        pdf = self.copy()
        note = "line one\nline two"
        MUPDF.write_annotations(pdf, [PageAnnotation(
            0, "Text", [(200.0, 200.0, 218.0, 218.0)], note)])
        mark = [a for a in MUPDF.annotations(pdf)
                if a.contents == note][0]
        self.assertEqual(MUPDF.update_annotations(pdf, [(mark, "changed")]),
                         1, "a note with a break could not be matched")
        mark.contents = "changed"
        self.assertEqual(MUPDF.delete_annotations(pdf, [mark]), 1)

    @needs_mupdf
    def test_a_document_with_none_says_so(self):
        self.assertEqual(MUPDF.annotations(OUTLINE), [])

    def test_the_base_backend_has_no_annotations(self):
        self.assertEqual(Backend.annotations(None, "x.pdf"), [])

    @needs_poppler
    def test_poppler_has_none_either(self):
        """It renders them into the page image and cannot be asked what
        they are, which is how every other capability declines here."""
        self.assertEqual(POPPLER.annotations(INHERITED), [])

    def test_the_capability_flags_agree_with_the_methods(self):
        self.assertFalse(Backend.supports_annotations)
        self.assertTrue(MuPdfBackend.supports_annotations)
        self.assertFalse(PopplerBackend.supports_annotations)

    @needs_mupdf
    def test_the_rects_are_in_the_space_the_text_is_in(self):
        """The one that would have shipped wrong.

        `getBounds()` answers for every kind where `getRect()` throws on a
        Highlight, so it is the obvious uniform accessor -- and on a page
        with /Rotate it reports a box the annotation is not in. Measured
        2026-08-27: a highlight written at [152.7, 41.6, 162.7, 186.0] read
        back from getBounds() as [118.7, 32.6, 196.7, 195.0], while its
        quads round-tripped exactly. So the parser must read quads, then
        rect, and never bounds.
        """
        import subprocess
        from pdftext import parse_xml
        tmp = tempfile.mkdtemp()
        try:
            for name in ("cropped", "rotated"):
                src = os.path.join(HERE, "fixtures", "synctex", name + ".pdf")
                if not os.path.exists(src):
                    continue
                pdf = os.path.join(tmp, name + ".pdf")
                shutil.copy(src, pdf)
                page = parse_xml(MUPDF.stext(pdf, [1], "xml"))[0]
                box = page.lines[0].box
                script = os.path.join(tmp, "w.js")
                with open(script, "w") as fh:
                    fh.write(
                        "var d = Document.openDocument(scriptArgs[0]);\n"
                        "var p = d.loadPage(0);\n"
                        "var b = scriptArgs[1].split(' ').map(Number);\n"
                        "var a = p.createAnnotation('Highlight');\n"
                        "a.setQuadPoints([[b[0],b[1],b[2],b[1],"
                        "b[0],b[3],b[2],b[3]]]);\n"
                        "a.update();\n"
                        "d.save(scriptArgs[0], 'incremental');\n")
                subprocess.run(
                    MUPDF.argv("mutool", "run", MUPDF.path(script),
                               MUPDF.path(pdf),
                               " ".join(str(v) for v in box)),
                    capture_output=True)
                found = [a for a in MUPDF.annotations(pdf)
                         if a.kind == "Highlight"]
                self.assertEqual(len(found), 1, name)
                got = found[0].rects[0]
                for i, (a, b) in enumerate(zip(got, box)):
                    self.assertAlmostEqual(
                        a, b, delta=1.0,
                        msg="%s: rect %d is %.1f, the text is at %.1f"
                            % (name, i, a, b))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class _Nameless:
    """Just enough of a Backend to call the base method: its constructor
    wants a tools dict, and none of that is what this test is about."""
    name = "stub"


class TestWritingAnnotations(unittest.TestCase):
    """The only thing in this package that changes a reader's file.

    Every test here works on a copy, and the first one is the reason the
    feature is defensible at all: an incremental save appends, so the
    document that was there is still there, byte for byte, at the head of
    the file.
    """

    def copy(self, name="inherited-box.pdf"):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        dst = os.path.join(tmp, name)
        shutil.copy(os.path.join(HERE, "fixtures", name), dst)
        return dst

    @needs_mupdf
    def test_the_original_bytes_survive_at_the_head_of_the_file(self):
        pdf = self.copy()
        with open(pdf, "rb") as fh:
            before = fh.read()
        MUPDF.write_annotations(pdf, [PageAnnotation(
            0, "Highlight", [(108.0, 106.0, 337.0, 128.0)], "a note")])
        with open(pdf, "rb") as fh:
            after = fh.read()
        self.assertGreater(len(after), len(before), "it appended nothing")
        self.assertEqual(after[:len(before)], before,
                         "an incremental save must not rewrite the document")

    @needs_mupdf
    def test_what_was_written_reads_back(self):
        pdf = self.copy()
        rect = (108.0, 106.0, 337.0, 128.0)
        MUPDF.write_annotations(pdf, [PageAnnotation(
            0, "Highlight", [rect], "written by the suite", (1.0, 1.0, 0.0))])
        found = [a for a in MUPDF.annotations(pdf) if a.kind == "Highlight"]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].contents, "written by the suite")
        self.assertEqual(found[0].page, 0)
        for got, want in zip(found[0].rects[0], rect):
            self.assertAlmostEqual(got, want, delta=0.5)
        self.assertEqual(tuple(round(c) for c in found[0].colour),
                         (1, 1, 0))

    @needs_mupdf
    def test_a_markup_annotation_keeps_one_rect_per_line(self):
        pdf = self.copy()
        rects = [(108.0, 106.0, 337.0, 128.0),
                 (108.0, 130.0, 300.0, 150.0)]
        MUPDF.write_annotations(pdf, [PageAnnotation(
            0, "Highlight", rects, "two lines")])
        found = [a for a in MUPDF.annotations(pdf)
                 if a.contents == "two lines"]
        self.assertEqual(len(found), 1)
        self.assertEqual(len(found[0].rects), 2,
                         "a highlight over two lines is two quads, not one "
                         "box swallowing the margin between them")

    @needs_mupdf
    def test_a_non_markup_kind_goes_in_as_a_rect(self):
        """Highlight and friends carry QuadPoints; a Square carries a Rect,
        and createAnnotation refuses the wrong one."""
        pdf = self.copy()
        MUPDF.write_annotations(pdf, [PageAnnotation(
            0, "Square", [(100.0, 400.0, 200.0, 440.0)], "a box")])
        found = [a for a in MUPDF.annotations(pdf) if a.contents == "a box"]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].kind, "Square")

    @needs_mupdf
    def test_it_round_trips_on_a_rotated_page(self):
        """The page that catches a coordinate mistake: /Rotate 90 with a
        CropBox inset into A4. Written at the stext box of a line, it has to
        read back on that line."""
        src = os.path.join(HERE, "fixtures", "synctex", "rotated.pdf")
        if not os.path.exists(src):
            self.skipTest("no rotated fixture")
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        pdf = os.path.join(tmp, "rotated.pdf")
        shutil.copy(src, pdf)
        from pdftext import parse_xml
        box = parse_xml(MUPDF.stext(pdf, [1], "xml"))[0].lines[0].box
        MUPDF.write_annotations(pdf, [PageAnnotation(
            0, "Highlight", [box], "on a rotated page")])
        found = [a for a in MUPDF.annotations(pdf)
                 if a.contents == "on a rotated page"]
        self.assertEqual(len(found), 1)
        for got, want in zip(found[0].rects[0], box):
            self.assertAlmostEqual(
                got, want, delta=1.0,
                msg="written at %s, read back at %s"
                    % ([round(v, 1) for v in box],
                       [round(v, 1) for v in found[0].rects[0]]))

    @needs_mupdf
    def test_writing_nothing_touches_nothing(self):
        pdf = self.copy()
        with open(pdf, "rb") as fh:
            before = fh.read()
        self.assertEqual(MUPDF.write_annotations(pdf, []), 0)
        self.assertEqual(MUPDF.write_annotations(
            pdf, [PageAnnotation(0, "Highlight", [], "no rects")]), 0)
        with open(pdf, "rb") as fh:
            self.assertEqual(fh.read(), before)

    def test_a_backend_that_cannot_write_says_so(self):
        """Raises rather than returning 0. A write that silently does
        nothing loses whatever the reader had pending."""
        with self.assertRaises(RendererError):
            Backend.write_annotations(
                _Nameless(), "x.pdf",
                [PageAnnotation(0, "Highlight", [(0, 0, 1, 1)], "")])


@needs_mupdf
class TestHybridReferenceFiles(unittest.TestCase):
    """A save must not hide what an earlier save wrote.

    slides.pdf is a hybrid-reference file, Word's: its last trailer has
    /XRefStm, naming a cross-reference stream that lists every object, the
    pages included. ISO 32000-1 7.5.8.4: a reader that does not find an
    object in a section's table "shall proceed to a cross-reference stream
    specified by the XRefStm entry before looking in the previous
    cross-reference section". mutool 1.23.10 copied that /XRefStm into
    every trailer it appended (MuPDF bug 707559, fixed in 1.24.0), so each
    new section claimed the ORIGINAL stream as its own, and whatever an
    earlier save had rewritten -- a page, an /Annots array, a note --
    resolved to the original again unless the newest save rewrote it too.
    Measured 2026-10-20 at d823ccd: a save that only edited a note's text
    took every note PdfPane had added out of that page, for mutool and
    poppler alike, with every script reporting success.

    Each step is one script and one incremental section, as write_pending
    runs them. On slides.pdf; on inherited-box.pdf made hybrid by
    make_hybrid, whose pages list their annotations through an indirect
    /Annots array -- the case a fix that rewrote only the page would miss
    (measured: it does); and on the two controls, which are not hybrid.
    """

    HYBRIDS = ("slides", "inherited-hybrid")
    CONTROLS = ("inherited-box", "verify")

    def copy(self, name):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        dst = os.path.join(tmp, name + ".pdf")
        if name == "inherited-hybrid":
            return make_hybrid(INHERITED, dst)
        shutil.copy(os.path.join(FIXTURES, name + ".pdf"), dst)
        return dst

    def notes(self, pdf, page=0):
        return sorted(a.contents for a in MUPDF.annotations(pdf)
                      if a.page == page and a.kind == "Text")

    def one(self, pdf, text, page=0):
        found = [a for a in MUPDF.annotations(pdf)
                 if a.page == page and a.contents == text]
        self.assertEqual(len(found), 1, "%r is not in the file, which has %r"
                         % (text, self.notes(pdf, page)))
        return found[0]

    def saved(self, name):
        """A copy of `name` with two notes on page 1, from one save."""
        pdf = self.copy(name)
        MUPDF.write_annotations(pdf, [
            PageAnnotation(0, "Text", [(100.0, 100.0, 118.0, 118.0)],
                           "note one", (1.0, 1.0, 0.0)),
            PageAnnotation(0, "Text", [(100.0, 200.0, 118.0, 218.0)],
                           "note two", (1.0, 1.0, 0.0))])
        self.assertEqual(self.notes(pdf), ["note one", "note two"], name)
        return pdf

    def edit(self, pdf, old, new):
        self.assertEqual(MUPDF.update_annotations(
            pdf, [(self.one(pdf, old), new)], claim=True), 1)

    def delete(self, pdf, old):
        self.assertEqual(MUPDF.delete_annotations(pdf, [self.one(pdf, old)]),
                         1)

    def after_a_save(self, steps, want):
        for name in self.HYBRIDS + self.CONTROLS:
            with self.subTest(name):
                pdf = self.saved(name)
                for step in steps:
                    step(pdf)
                self.assertEqual(self.notes(pdf), want)

    def test_the_fixtures_are_what_they_claim(self):
        """Without this every test below could pass on files no reader
        resolves through a stream at all."""
        for name in self.HYBRIDS:
            self.assertIn(b"/XRefStm", last_section(self.copy(name)), name)
        for name in self.CONTROLS:
            self.assertNotIn(b"/XRefStm", last_section(self.copy(name)),
                             name)
        built = self.copy("inherited-hybrid")
        self.assertEqual(MUPDF.geometry(built), MUPDF.geometry(INHERITED))
        self.assertEqual([a.contents for a in MUPDF.annotations(built)],
                         [a.contents for a in MUPDF.annotations(INHERITED)])

    def test_an_edit_alone_after_a_save(self):
        """R9b's smallest case, which lost both notes."""
        self.after_a_save(
            [lambda pdf: self.edit(pdf, "note two", "two, edited")],
            ["note one", "two, edited"])

    def test_a_delete_then_an_edit(self):
        """write_pending's own order inside one save."""
        self.after_a_save(
            [lambda pdf: self.delete(pdf, "note one"),
             lambda pdf: self.edit(pdf, "note two", "two, edited")],
            ["two, edited"])

    def test_an_edit_then_a_delete(self):
        """The edit lost the notes, so the delete found nothing to take."""
        self.after_a_save(
            [lambda pdf: self.edit(pdf, "note two", "two, edited"),
             lambda pdf: self.delete(pdf, "note one")],
            ["two, edited"])

    def test_two_saves_in_a_row_each_editing(self):
        self.after_a_save(
            [lambda pdf: self.edit(pdf, "note two", "two, edited"),
             lambda pdf: self.edit(pdf, "two, edited", "two, again")],
            ["note one", "two, again"])

    def test_the_documents_own_note_stays_edited_after_a_later_save(self):
        """The manual's /Text note on page 6 is listed in the original
        stream. An edit rewrites it, and a later save on another page must
        not bring the old text back: no rewriting of pages covers this."""
        pdf = self.copy("inherited-hybrid")
        theirs = [a for a in MUPDF.annotations(pdf) if a.page == 5][0]
        self.assertEqual(MUPDF.update_annotations(
            pdf, [(theirs, "theirs, fixed")], claim=True), 1)
        MUPDF.write_annotations(pdf, [PageAnnotation(
            0, "Highlight", [(108.0, 106.0, 337.0, 128.0)], "elsewhere")])
        self.assertEqual(self.notes(pdf, 5), ["theirs, fixed"])

    def test_no_appended_trailer_names_the_original_stream(self):
        """The construction itself: a section PdfPane appends is a table
        with no stream of its own, so its trailer names none -- and the
        file's own stream is still reached through /Prev."""
        pdf = self.saved("slides")
        self.edit(pdf, "note two", "two, edited")
        with open(SLIDES, "rb") as fh:
            original = len(fh.read())
        with open(pdf, "rb") as fh:
            appended = fh.read()[original:]
        self.assertEqual(appended.count(b"trailer"), 2, "two saves")
        self.assertEqual(appended.count(b"/XRefStm"), 0,
                         "an appended trailer names the original stream")
        self.assertEqual(MUPDF.geometry(pdf), MUPDF.geometry(SLIDES))

    @needs_poppler
    def test_poppler_reads_the_same_page(self):
        """A second reader, resolving by the same rule. After the edit the
        page draws exactly as it did after the save that made the notes --
        an edit changes their text, not their icons -- and not as the
        original, which is what the lost page drew."""
        original = POPPLER.render(SLIDES, [1], 400, page_count=4)[1]
        pdf = self.saved("slides")
        noted = POPPLER.render(pdf, [1], 400, page_count=4)[1]
        self.edit(pdf, "note two", "two, edited")
        edited = POPPLER.render(pdf, [1], 400, page_count=4)[1]
        self.assertNotEqual(noted, original, "poppler draws the notes")
        self.assertEqual(edited, noted)


def png_rows(raw):
    """(y, row bytes) of an 8-bit RGB PNG, one row at a time: the same
    unfiltering as decode_rgb_png, holding two rows."""
    width = None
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
    previous = bytearray(stride)
    pos = 0
    for y in range(height):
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
        yield y, line
        previous = line


def decode_rgb_png(raw):
    """Minimal 8-bit RGB PNG decoder: (width, height, rows of (r,g,b)).

    Written out rather than skipped because the whole point of the tinted
    render is *which colours come out*, and asserting on file size or a
    header would test everything except that.
    """
    width, height = png_size(raw)
    rows = [[tuple(line[x:x + 3]) for x in range(0, width * 3, 3)]
            for _y, line in png_rows(raw)]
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
        import glob

        def folders():
            return set(glob.glob(os.path.join(
                renderer.scratch_folder(), renderer.TINT_PREFIX + "*")))
        before = folders()
        MUPDF.render_tinted(SLIDES, [1], 120, self.INK, self.PAPER, page_count=4)
        self.assertEqual(folders() - before, set())

    def test_its_folder_is_made_in_the_scratch_folder(self):
        """So a process that ends inside the call leaves it to the sweep."""
        seen = []
        real = MUPDF._run_js

        def spy(script, pdf, args=(), **kwargs):
            seen.append(args[1])
            self.assertTrue(os.path.isdir(args[1]))
            return real(script, pdf, args, **kwargs)
        MUPDF._run_js = spy
        try:
            got = MUPDF.render_tinted(SLIDES, [1], 120, self.INK, self.PAPER,
                                      page_count=4)
        finally:
            del MUPDF._run_js
        self.assertEqual(sorted(got), [1])
        self.assertEqual(len(seen), 1)
        self.assertEqual(os.path.dirname(seen[0]),
                         MUPDF.path(renderer.scratch_folder()))
        self.assertRegex(os.path.basename(seen[0]),
                         renderer._TINT_NAME.pattern)

    def test_poppler_declines_rather_than_pretending(self):
        self.assertFalse(PopplerBackend.supports_tint)
        self.assertIsNone(Backend.render_tinted(None, "x.pdf", [1], 100, 0, 0))


def _hue_shifts(before, after):
    """Circular hue shift, in degrees, of every pixel saturated in the plain
    render (s > 0.5, v > 0.3) whose tinted pixel still has a hue (s >= 0.1).
    A pixel that came out grey has no hue to compare and is left out."""
    import colorsys

    def hsv(p):
        return colorsys.rgb_to_hsv(*[v / 255.0 for v in p])
    shifts = []
    for y in range(0, len(before), 2):
        for x in range(0, len(before[0]), 2):
            h, s, v = hsv(before[y][x])
            if s > 0.5 and v > 0.3:
                h2, s2, _v2 = hsv(after[y][x])
                if s2 >= 0.1:
                    d = abs(h - h2) * 360
                    shifts.append(min(d, 360 - d))
    return shifts


@needs_mupdf
class TestRenderTintedLight(unittest.TestCase):
    """The scheme appearance on a LIGHT scheme (W4; before hue rev2 it was
    invert on + invert_style "scheme").

    The tint runs from the darker of ink and paper to the lighter, and a page
    is flipped only when its background is on the other side from the
    paper. Before, a light scheme got tint(paper, ink) -- a map that runs
    downhill in every channel -- after a luminance flip, so every hue came
    out complemented: verify.pdf's yellow highlight (255,229,0) as
    (179,201,253) on Breakers, 170 degrees.
    """

    # (name, ink, paper): near three shipped light schemes' pairs --
    # Breakers and Sixteen as scheme_fixture.py names them, Solarized
    # (Light) with its base0 ink -- the last the most strongly tinted.
    SCHEMES = (("Breakers", 0x333333, 0xfcfdfd),
               ("Sixteen", 0x474b4f, 0xf5f5f5),
               ("Solarized (Light)", 0x657b83, 0xfdf6e3))

    def renders(self, pdf, page, ink, paper, count, width=400):
        plain = MUPDF.render(pdf, [page], width, page_count=count)[page]
        tinted = MUPDF.render_tinted(pdf, [page], width, ink, paper,
                                     page_count=count)[page]
        return decode_rgb_png(plain)[2], decode_rgb_png(tinted)[2]

    def assert_hues_kept(self, pdf, page, count, at_least):
        for name, ink, paper in self.SCHEMES:
            before, after = self.renders(pdf, page, ink, paper, count)
            shifts = _hue_shifts(before, after)
            self.assertGreaterEqual(len(shifts), at_least,
                                    "%s: the fixture lost its colour" % name)
            mean = sum(shifts) / len(shifts)
            # Measured 0-4 degrees on these pages (hue/design.md); the
            # complement is 155-180.
            self.assertLess(mean, 20, "%s %s p%d: mean hue shift %.0f "
                            "degrees" % (name, os.path.basename(pdf), page,
                                         mean))
            self.assertEqual([d for d in shifts if d > 90], [],
                             "%s: some hues were complemented" % name)

    @staticmethod
    def rgb(c):
        return ((c >> 16) & 255, (c >> 8) & 255, c & 255)

    def lands_on_paper(self, pdf, page, count):
        for name, ink, paper in self.SCHEMES:
            _before, after = self.renders(pdf, page, ink, paper, count, 120)
            counts = {}
            for row in after:
                for px in row:
                    counts[px] = counts.get(px, 0) + 1
            got = max(counts, key=counts.get)
            to_paper = sum(abs(a - b) for a, b in zip(got, self.rgb(paper)))
            to_ink = sum(abs(a - b) for a, b in zip(got, self.rgb(ink)))
            self.assertLess(to_paper, to_ink, "%s %s p%d: background %s "
                            "is nearer the ink" % (name,
                                                   os.path.basename(pdf),
                                                   page, got))
            yield name, got, to_paper

    def test_a_yellow_highlight_stays_yellow(self):
        self.assert_hues_kept(VERIFY, 16, 70, 100)

    def test_a_coloured_diagram_keeps_its_hue(self):
        self.assert_hues_kept(ROTATED, 11, PAGE_COUNTS[ROTATED], 100)

    def test_a_white_page_lands_on_the_scheme_background(self):
        """Not flipped: white goes to the paper itself, within the
        antialiasing of the page edge."""
        for name, got, to_paper in self.lands_on_paper(INHERITED, 1, 21):
            self.assertLess(to_paper, 12, "%s: %s" % (name, got))

    def test_a_dark_slide_lands_on_the_scheme_background(self):
        """Flipped, as a light page is on a dark scheme: its background
        lands on the editor's (slides.pdf's (30,30,30) is not pure black,
        so it lands near the paper, not on it: (232,232,232) on Breakers,
        62 from it, as (68,76,85) is 60 from Mariana's)."""
        for name, got, to_paper in self.lands_on_paper(SLIDES, 2, 4):
            self.assertLess(to_paper, 80, "%s: %s" % (name, got))

    def test_a_dark_slide_keeps_its_green(self):
        self.assert_hues_kept(SLIDES, 2, 4, 100)


@needs_mupdf
class TestAppearanceValues(unittest.TestCase):
    """page_appearance's five values on a light and a dark scheme (hue
    design rev4): what resolve_appearance draws and what comes out, on
    verify.pdf p16 (its yellow highlight)."""

    SCHEMES = {"Breakers": ((0xfc, 0xfd, 0xfd), (0x33, 0x33, 0x33)),
               "Mariana": ((0x30, 0x38, 0x41), (0xd8, 0xde, 0xe9))}
    DRAWN = {("original", "Breakers"): "original",
             ("original", "Mariana"): "original",
             ("scheme", "Breakers"): "scheme", ("scheme", "Mariana"): "scheme",
             ("readable", "Breakers"): "readable",
             ("readable", "Mariana"): "readable",
             ("invert", "Breakers"): "invert", ("invert", "Mariana"): "invert",
             ("auto", "Breakers"): "original", ("auto", "Mariana"): "readable"}

    @classmethod
    def setUpClass(cls):
        cls.plain = MUPDF.render(VERIFY, [16], 400, page_count=70)[16]
        cls.inverted = MUPDF.render(VERIFY, [16], 400, invert=True,
                                    page_count=70)[16]

    def draw(self, value, scheme):
        paper, ink = self.SCHEMES[scheme]
        drawn, why = renderer.resolve_appearance(value, paper, ink, MUPDF)
        self.assertIsNone(why)
        if drawn in ("scheme", "readable"):
            png = MUPDF.render_tinted(
                VERIFY, [16], 400, (ink[0] << 16) | (ink[1] << 8) | ink[2],
                (paper[0] << 16) | (paper[1] << 8) | paper[2],
                page_count=70, readable=drawn == "readable")[16]
        else:
            png = MUPDF.render(VERIFY, [16], 400, invert=drawn == "invert",
                               page_count=70)[16]
        return drawn, png

    def modal(self, png):
        counts = {}
        for row in decode_rgb_png(png)[2]:
            for px in row:
                counts[px] = counts.get(px, 0) + 1
        return max(counts, key=counts.get)

    def test_each_value_draws_what_the_rule_says(self):
        for (value, scheme), want in sorted(self.DRAWN.items()):
            drawn, _png = self.draw(value, scheme)
            self.assertEqual(drawn, want, "%s on %s" % (value, scheme))

    def test_original_is_the_page_as_made(self):
        for scheme in self.SCHEMES:
            for value in ("original",) + (("auto",) if scheme == "Breakers"
                                          else ()):
                self.assertEqual(self.draw(value, scheme)[1], self.plain,
                                 "%s on %s" % (value, scheme))

    def test_invert_is_the_plain_inversion(self):
        """Its promise: every colour inverted -- the highlight complemented,
        the paper black -- on either scheme."""
        for scheme in self.SCHEMES:
            png = self.draw("invert", scheme)[1]
            self.assertEqual(png, self.inverted)
            self.assertEqual(self.modal(png), (0, 0, 0))
            shifts = _hue_shifts(decode_rgb_png(self.plain)[2],
                                 decode_rgb_png(png)[2])
            self.assertGreater(min(shifts), 90, scheme)

    def test_scheme_takes_the_paper_and_keeps_the_hues(self):
        for scheme, (paper, ink) in self.SCHEMES.items():
            png = self.draw("scheme", scheme)[1]
            got = self.modal(png)
            self.assertLess(sum(abs(a - b) for a, b in zip(got, paper)),
                            sum(abs(a - b) for a, b in zip(got, ink)),
                            "%s: background %s" % (scheme, got))
            shifts = _hue_shifts(decode_rgb_png(self.plain)[2],
                                 decode_rgb_png(png)[2])
            self.assertLess(sum(shifts) / len(shifts), 20, scheme)
            self.assertEqual([d for d in shifts if d > 90], [], scheme)

    def test_auto_on_a_dark_scheme_is_readable(self):
        self.assertEqual(self.draw("auto", "Mariana")[1],
                         self.draw("readable", "Mariana")[1])

    def test_readable_keeps_a_white_text_page_where_scheme_puts_it(self):
        """verify p16's text reads above 4.5 on either scheme's own side, so
        readable draws it as scheme does, byte for byte."""
        for scheme in self.SCHEMES:
            self.assertEqual(self.draw("readable", scheme)[1],
                             self.draw("scheme", scheme)[1], scheme)

    def test_a_backend_that_only_draws_draws_the_original(self):
        for value in ("scheme", "readable", "invert", "auto"):
            drawn, why = renderer.resolve_appearance(
                value, (0x30, 0x38, 0x41), (0xd8, 0xde, 0xe9), PopplerBackend)
            self.assertEqual(drawn, "original", value)
            self.assertIsNotNone(why, value)
        self.assertEqual(renderer.resolve_appearance(
            "auto", (0xfc, 0xfd, 0xfd), (0x33, 0x33, 0x33), PopplerBackend),
            ("original", None))

    def test_auto_on_constructed_schemes(self):
        """Where light_paper and master's mean < 110 disagree (rule attack):
        a grey editor with black ink is light, a grey one with white ink
        dark. Pinned: each was measured the better answer."""
        self.assertEqual(renderer.resolve_appearance(
            "auto", (100, 100, 100), (0, 0, 0), MUPDF), ("original", None))
        self.assertEqual(renderer.resolve_appearance(
            "auto", (120, 120, 120), (255, 255, 255), MUPDF), ("readable", None))

    def test_light_paper_is_the_pair_order(self):
        self.assertTrue(renderer.light_paper((252, 253, 253), (51, 51, 51)))
        self.assertFalse(renderer.light_paper((48, 56, 65), (216, 222, 233)))
        self.assertFalse(renderer.light_paper((90, 90, 90), (90, 90, 90)),
                         "a tie is dark paper: today's path")


def build_coloured(name, pages):
    """Pages of one background colour each with an ink bar across them and
    eight lines of Helvetica in the ink: [(bg, ink)], 0-255 tuples (the
    text is what "readable" judges, hue rev5). The cases where the green channel
    and luma disagree about the side (hue rev3, F1)."""
    sys.path.insert(0, os.path.join(HERE, "fixtures"))
    import mkpdf

    def col(c):
        return "%.4f %.4f %.4f" % tuple(v / 255.0 for v in c)
    text = "".join("BT /F1 18 Tf %%s rg 60 %d Td (Body text line %d of the page) Tj ET\n"
                   % (600 - 30 * k, k) for k in range(8))
    mkpdf.build(os.path.join(BUILT, name), [
        {"media": "0 0 612 792",
         "res": "/Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >>",
         "content": "%s rg 0 0 612 792 re f %s rg 60 300 480 40 re f\n" % (col(bg), col(ink))
                    + text.replace("%s", col(ink))} for bg, ink in pages])
    return os.path.join(BUILT, name)


def _luma(p):
    return 0.2126 * p[0] + 0.7152 * p[1] + 0.0722 * p[2]


def build_ruled(name):
    """A white page of US wide ruling, 32 black 1 pt lines 24.75 pt apart,
    each at a grid cell's centre (792 / 32 = 24.75): the rule attack's
    R1 page, which centred grid points read as all ink."""
    sys.path.insert(0, os.path.join(HERE, "fixtures"))
    import mkpdf
    lines = "".join("0 0 0 RG 1 w 0 %.3f m 612 %.3f l S\n"
                    % (792 - 12.375 - 24.75 * k, 792 - 12.375 - 24.75 * k)
                    for k in range(32))
    mkpdf.build(os.path.join(BUILT, name),
                [{"media": "0 0 612 792", "content": lines}])
    return os.path.join(BUILT, name)


@needs_mupdf
class TestSchemeAndReadable(unittest.TestCase):
    """The two tinted appearances side by side (hue design rev4-rev5, his
    decisions 2026-11-28): "scheme" puts every page's dominant tone on the
    scheme's paper; "readable" leaves that side where the page's text
    (stext) reads below 4.5:1 and reads at least 1.2 times better there. On the
    rule attack's coloured pages, a white page and a dark slide, on
    Mariana, Monokai and Breakers."""

    PAGES = {"coral": ((255, 127, 80), (0, 0, 0)),
             "magenta": ((255, 100, 255), (0, 0, 0)),
             "teal": ((0, 128, 128), (255, 255, 255)),
             "forest": ((34, 139, 34), (255, 255, 255))}
    SCHEMES = {"Mariana": (0x303841, 0xd8dee9), "Monokai": (0x272822, 0xf8f8f2),
               "Breakers": (0xfcfdfd, 0x333333)}
    LIGHT = {"Breakers"}
    # readable's side, measured (hue design rev5, section 2.3): True = the
    # page lands light
    READABLE_LIGHT = {
        ("coral", "Mariana"): True, ("magenta", "Mariana"): True,
        ("teal", "Mariana"): True, ("forest", "Mariana"): True,
        ("coral", "Monokai"): True, ("magenta", "Monokai"): True,
        ("teal", "Monokai"): True, ("forest", "Monokai"): True,
        ("coral", "Breakers"): True, ("magenta", "Breakers"): True,
        ("teal", "Breakers"): True, ("forest", "Breakers"): True,
        ("white", "Mariana"): False, ("white", "Monokai"): False,
        ("white", "Breakers"): True,
        ("slide", "Mariana"): False, ("slide", "Monokai"): False,
        ("slide", "Breakers"): False}

    @classmethod
    def setUpClass(cls):
        names = sorted(cls.PAGES)
        cls.pdf = build_coloured("sides.pdf", [cls.PAGES[n] for n in names])
        cls.where = {n: (cls.pdf, i + 1, len(names)) for i, n in enumerate(names)}
        cls.where["white"] = (VERIFY, 16, 70)
        cls.where["slide"] = (SLIDES, 1, 4)

    def light_side(self, scheme, bg):
        """Did the page's background land nearer the pair's lighter end?
        (A mid-tone background lands mid-tone on either side.)"""
        ends = sorted(_luma(renderer._rgb(c)) for c in self.SCHEMES[scheme])
        return abs(_luma(bg) - ends[1]) < abs(_luma(bg) - ends[0])

    def landed(self, name, scheme, readable):
        pdf, page, count = self.where[name]
        paper, ink = self.SCHEMES[scheme]
        got = MUPDF.render_tinted(pdf, [page], 300, ink, paper,
                                  page_count=count, readable=readable)[page]
        rows = decode_rgb_png(got)[2]
        counts = {}
        for row in rows:
            for px in row:
                counts[px] = counts.get(px, 0) + 1
        return max(counts, key=counts.get)

    def test_scheme_puts_every_page_on_the_paper(self):
        for scheme in self.SCHEMES:
            for name in self.where:
                bg = self.landed(name, scheme, False)
                self.assertEqual(self.light_side(scheme, bg), scheme in self.LIGHT,
                                 "%s on %s: %s" % (name, scheme, bg))

    def test_readable_takes_the_side_that_reads(self):
        for (name, scheme), light in sorted(self.READABLE_LIGHT.items()):
            bg = self.landed(name, scheme, True)
            self.assertEqual(self.light_side(scheme, bg), light,
                             "%s on %s: %s" % (name, scheme, bg))


@needs_mupdf
class TestReadableLeavesTextPagesAlone(unittest.TestCase):
    """readable judges the contrast only where the page's text is (his,
    2026-11-28; hue rev5): each run of one colour in a stext line, its ink
    against the paper inside its characters' quads, the median weighted by
    characters. A page with no text that shows never leaves scheme's side,
    and the other side must read at least 1.2 times better: without that
    margin 12 pages on Low Contrast Light and 15 on Solarized Dark changed
    side on a per cent or two (1.85 against 1.84)."""

    # rotated-and-large p1 carries a 57 pt pale grey watermark of twenty
    # letters across its body: weighted by characters it does not outvote
    # the body (weighted by glyph area it did, and the page turned dark).
    CASES = [("Breakers", 0xfcfdfd, 0x333333, ROTATED, 1, PAGE_COUNTS[ROTATED]),
             ("Solarized Light", 0xfdf6e3, 0x586e75, ROTATED, 1, PAGE_COUNTS[ROTATED]),
             ("Breakers", 0xfcfdfd, 0x333333, os.path.join(FIXTURES, "verify.pdf"), 10, 70),
             ("Breakers", 0xfcfdfd, 0x333333, INHERITED, 4, 21)]
    NO_TEXT = [(os.path.join(FIXTURES, "pictures.pdf"), page, 33) for page in (2, 5, 6, 10)]

    def same(self, paper, ink, pdf, page, count):
        strict = MUPDF.render_tinted(pdf, [page], 600, ink, paper,
                                     page_count=count)[page]
        readable = MUPDF.render_tinted(pdf, [page], 600, ink, paper,
                                       page_count=count, readable=True)[page]
        return readable == strict

    def test_white_text_pages_stay_where_scheme_puts_them(self):
        for name, paper, ink, pdf, page, count in self.CASES:
            self.assertTrue(self.same(paper, ink, pdf, page, count), "%s p%d on %s"
                            % (os.path.basename(pdf), page, name))

    def test_a_small_gain_does_not_change_side(self):
        """The 1.2 margin: on Solarized Light the dark slides' text reads a
        little better kept dark (p1 2.15 against 1.90, p2 3.46 against
        3.32), not 1.2 times better, so they land light as scheme puts
        them."""
        for page in (1, 2):
            self.assertTrue(self.same(0xfdf6e3, 0x586e75, SLIDES, page, 4),
                            "slides p%d on Solarized Light" % page)

    FONTS = ("/Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"
             " /F2 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >> >>")

    def readable_line(self, pdf, page, count, paper=0xfcfdfd, ink=0x333333):
        """readable's bytes and its T line for one page: the verdict's
        numbers, then the characters walked and sampled (the last two)."""
        lines, real = [], MUPDF._run_js
        def spy(script, *args, **kwargs):
            rc, out, err = real(script, *args, **kwargs)
            text = out.decode("utf-8", "replace") if isinstance(out, bytes) else out
            lines.extend(l for l in text.splitlines() if l.startswith("T "))
            return rc, out, err
        with mock.patch.object(MUPDF, "_run_js", spy):
            got = MUPDF.render_tinted(pdf, [page], 600, ink, paper, page_count=count,
                                      readable=True)
        return got.get(page), lines[-1].split() if lines else None

    def test_a_page_number_alone_is_not_the_pages_text(self):
        """A grey page (138) whose body is drawn as shapes, not text, and a
        white page number "12": two characters that show, under the twenty
        that make text, so the page keeps scheme's side (atk5 F5, p7: it
        had turned dark on Breakers). Its twin, the same page with a white
        footer of twenty-odd characters, does switch, so the row can fail."""
        import mkpdf
        bars = "".join("0 0 0 rg 60 %d 480 9 re f\n" % (700 - 24 * k) for k in range(20))
        grey = "0.541 0.541 0.541 rg 0 0 612 792 re f\n"
        def white(text):
            return "BT /F1 10 Tf 1 1 1 rg 300 40 Td (%s) Tj ET\n" % text
        pdf = os.path.join(BUILT, "page-number.pdf")
        mkpdf.build(pdf, [{"media": "0 0 612 792", "res": self.FONTS, "content": grey + bars + white("12")},
                          {"media": "0 0 612 792", "res": self.FONTS,
                           "content": grey + bars + white("Page 12 of 300, a running footer")}])
        self.assertTrue(self.same(0xfcfdfd, 0x333333, pdf, 1, 2), "shapes and a page number")
        self.assertFalse(self.same(0xfcfdfd, 0x333333, pdf, 2, 2),
                         "the footer twin must switch, or the first half proves nothing")

    def test_bold_display_text_shows(self):
        """40 pt Helvetica-Bold "MWMW": five fixed points in each quad all
        missed a stroke and the page counted as no text (atk5 p33). Every
        pixel of the quad's box is looked at now: on a mid-grey page the
        black text is judged and readable switches."""
        import mkpdf
        text = "".join("BT /F2 40 Tf 0 0 0 rg 60 %d Td (MWMWMWMW) Tj ET\n" % (650 - 60 * k)
                       for k in range(4))
        pdf = os.path.join(BUILT, "bold-display.pdf")
        mkpdf.build(pdf, [{"media": "0 0 612 792", "res": self.FONTS,
                           "content": "0.45 0.45 0.45 rg 0 0 612 792 re f\n" + text}])
        self.assertFalse(self.same(0xfcfdfd, 0x333333, pdf, 1, 1))

    def test_the_walk_and_the_sample_are_bounded(self):
        """At most 1500 characters walked and 200 sampled a page, also when
        every line is its own colour (atk5 F3: each run's first character
        was always picked, 4000 on such a page)."""
        import mkpdf
        lines = "".join("BT /F1 4 Tf %.3f 0 0 rg 20 %d Td (ab) Tj ET\n" % ((k % 97) / 97.0, 780 - (k % 190) * 4)
                        for k in range(4000))
        pdf = os.path.join(BUILT, "many-colours.pdf")
        mkpdf.build(pdf, [{"media": "0 0 612 792", "res": self.FONTS,
                           "content": "0.45 0.45 0.45 rg 0 0 612 792 re f\n" + lines}])
        got, t = self.readable_line(pdf, 1, 1)
        self.assertIsNotNone(got)
        self.assertLessEqual(int(t[-2]), 1500, t)
        self.assertLessEqual(int(t[-1]), 200, t)

    def test_reading_the_text_costs_little_memory(self):
        """A page of 200 000 invisible characters (an OCR layer gone
        wrong): readable draws it, as scheme does, and its mutool peaks at
        most 48 MB above scheme's. MuPDF's own stext is about 90 bytes a
        character (18 MB here); before the bound the walk kept every
        character's quad in JS, 622 MB for a million (atk5 F2)."""
        if sys.platform == "win32" or MUPDF.argv("mutool")[0].lower().endswith(".exe"):
            self.skipTest("a Windows mutool's memory is not this process's child's")
        import mkpdf
        row = "x" * 100
        text = "".join("BT 3 Tr /F1 3 Tf 10 %d Td (%s) Tj ET\n" % (780 - (k % 250) * 3, row)
                       for k in range(2000))
        pdf = os.path.join(BUILT, "invisible-200k.pdf")
        mkpdf.build(pdf, [{"media": "0 0 612 792", "res": self.FONTS,
                           "content": "0.45 0.45 0.45 rg 0 0 612 792 re f\n" + text}])
        child = ("import os, resource, sys; sys.path.insert(0, %r); import renderer as R\n"
                 "B = R.detect_backend('mupdf')\n"
                 "a = B.render_tinted(%r, [1], 600, 0x333333, 0xfcfdfd, page_count=1)\n"
                 "s = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss\n"
                 "b = B.render_tinted(%r, [1], 600, 0x333333, 0xfcfdfd, page_count=1, readable=True)\n"
                 "r = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss\n"
                 "print(s // 1024, r // 1024, a.get(1) == b.get(1), 1 in b)\n"
                 % (os.path.join(os.path.dirname(HERE), "core"), pdf, pdf))
        out = subprocess.run([sys.executable, "-c", child], capture_output=True, text=True,
                             timeout=300)
        scheme_mb, readable_mb, same, drawn = out.stdout.split()
        self.assertEqual((same, drawn), ("True", "True"), out.stderr[-300:])
        self.assertLessEqual(int(readable_mb), int(scheme_mb) + 48, out.stdout)

    def test_text_that_does_not_show_is_not_judged(self):
        """An OCR layer (Tr 3) is in stext but not on the page: a mid-grey
        page whose only text is invisible keeps scheme's side, where a
        visible copy of that text in black would read better turned."""
        import mkpdf
        def page(mode):
            return {"media": "0 0 612 792",
                    "res": "/Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >>",
                    "content": "0.5 0.5 0.5 rg 0 0 612 792 re f\n" + "".join(
                        "BT %d Tr /F1 18 Tf 0 0 0 rg 60 %d Td (An OCR layer, line %d) Tj ET\n"
                        % (mode, 700 - 30 * k, k) for k in range(15))}
        pdf = os.path.join(BUILT, "ocr-layer.pdf")
        mkpdf.build(pdf, [page(3), page(0)])
        hidden = MUPDF.render_tinted(pdf, [1], 600, 0x333333, 0xfcfdfd, page_count=2)[1]
        self.assertEqual(MUPDF.render_tinted(pdf, [1], 600, 0x333333, 0xfcfdfd, page_count=2,
                                             readable=True)[1], hidden)
        shown = MUPDF.render_tinted(pdf, [2], 600, 0x333333, 0xfcfdfd, page_count=2)[2]
        self.assertNotEqual(MUPDF.render_tinted(pdf, [2], 600, 0x333333, 0xfcfdfd, page_count=2,
                                                readable=True)[2], shown,
                            "the visible copy must switch, or the first half proves nothing")

    def test_a_page_with_no_text_keeps_schemes_side(self):
        """pictures.pdf's white pages with a mid-tone picture and no text
        (the owner's five-whites sheet): readable left them dark in rev4."""
        for pdf, page, count in self.NO_TEXT:
            self.assertTrue(self.same(0xfcfdfd, 0x333333, pdf, page, count),
                            "pictures p%d on Breakers" % page)


def build_dark_photo(name, iw=306, base=22, spread=15, seed=7):
    """A full-page photograph that is mostly one dark tone with spread
    noise and a bright moon, `iw` image pixels wide: the rule attack's
    near-threshold page (atk3 R2), whose share sat near 55 % and moved with
    MuPDF's image scaling at every width on the reading raster."""
    import random
    import zlib
    rnd = random.Random(seed)
    ih = int(iw * 792 / 612)
    raw = bytearray()
    for y in range(ih):
        for x in range(iw):
            g = max(0, min(255, base + rnd.randint(-spread, spread) + (y * 10) // ih))
            if (x - iw * 0.6) ** 2 + (y - ih * 0.4) ** 2 < (iw * 0.12) ** 2:
                raw += bytes((240, 200, 60))
            else:
                raw += bytes((g, g, min(255, g + 8)))
    data = zlib.compress(bytes(raw))
    sys.path.insert(0, os.path.join(HERE, "fixtures"))
    import mkpdf
    image = ("<< /Type /XObject /Subtype /Image /Width %d /Height %d "
             "/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode "
             "/Length %d >>\nstream\n" % (iw, ih, len(data))).encode() + data + b"\nendstream"
    mkpdf.build(os.path.join(BUILT, name),
                [{"media": "0 0 612 792", "content": "q 612 0 0 792 0 0 cm /Im1 Do Q",
                  "res": "/XObject << /Im1 1000 0 R >>"}], extra_objs={1000: image})
    return os.path.join(BUILT, name)


def build_png(rows, ctype=2, depth=8, interlace=0, filters=None):
    """A PNG of `rows` (lists of pixels, 3 or 4 channels), each row's filter
    byte from `filters` (default 0) -- written as given, not encoded: a
    filter byte other than 0 is what matters to png_paper, not its maths."""
    height, width = len(rows), len(rows[0])
    raw = b"".join(bytes([(filters or [0] * height)[y]])
                   + b"".join(bytes(px) for px in row)
                   for y, row in enumerate(rows))

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, depth,
                                         ctype, 0, 0, interlace))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


class TestPngPaper(unittest.TestCase):
    """renderer.png_paper: the paper a raster shows, which picks its marks'
    bands (PLAN "The marks' bands follow the paper each page landed on").
    The mean of the modal bucket of a 24 x 32 grid, read from rows MuPDF
    writes unfiltered; None where that cannot be read."""

    def page(self, top, body, share=0.3, width=48, height=64, alpha=False):
        """`top` over the first `share` of the rows, `body` below."""
        def px(c):
            return tuple(c) + ((255,) if alpha else ())
        return [[px(top if y < share * height else body)] * width
                for y in range(height)]

    def test_the_modal_colour_not_the_first_row(self):
        """A dark header over a white body is a white page."""
        png = build_png(self.page((20, 20, 20), (255, 255, 255)))
        self.assertEqual(renderer.png_paper(png), (255, 255, 255))
        png = build_png(self.page((250, 250, 250), (30, 34, 40), share=0.2))
        self.assertEqual(renderer.png_paper(png), (30, 34, 40))

    def test_the_mean_of_the_modal_bucket(self):
        """Two near colours in one bucket (16 levels a channel) count as
        one, and come back as their mean."""
        # The grid's columns on a 48 px row are 1, 3, 5, ...: every other
        # one of them on 240.
        rows = [[(240, 240, 240) if x % 4 == 1 else (242, 242, 242)
                 for x in range(48)] for _y in range(64)]
        self.assertEqual(renderer.png_paper(build_png(rows)), (241, 241, 241))

    def test_rgba_reads_its_colour(self):
        png = build_png(self.page((0, 0, 0), (10, 200, 30), alpha=True), ctype=6)
        self.assertEqual(renderer.png_paper(png), (10, 200, 30))

    def test_what_it_cannot_read_cheaply_is_none(self):
        rows = self.page((0, 0, 0), (255, 255, 255))
        filtered = build_png(rows, filters=[1] * len(rows))
        self.assertIsNone(renderer.png_paper(filtered))
        self.assertIsNone(renderer.png_paper(build_png(rows, interlace=1)))
        grey = build_png([[(255,)] * 8] * 8, ctype=0)
        self.assertIsNone(renderer.png_paper(grey))
        whole = build_png(rows)
        self.assertIsNone(renderer.png_paper(whole[:len(whole) // 2]))
        self.assertIsNone(renderer.png_paper(b"not a png"))

    def test_a_piece_at_a_time_reads_the_same(self):
        """The stream is inflated a piece at a time: a piece of 7 bytes, so
        rows straddle pieces, gives what one piece gives."""
        png = build_png(self.page((20, 20, 20), (200, 210, 220), share=0.6,
                                  width=97, height=131))
        whole = renderer.png_paper(png)
        with mock.patch.object(renderer, "_PNG_PIECE", 7), \
                mock.patch.object(renderer, "_PNG_FEED", 7):
            self.assertEqual(renderer.png_paper(png), whole)
        self.assertEqual(whole, (20, 20, 20))

    def test_memory_is_bounded_whatever_the_size(self):
        """MuPDF writes a raster as one IDAT. Fed whole, every piece taken
        out copied the rest of it (the review's F2: twice the PNG at its
        peak, 92 MB on a 45.6 MB one). A 6.6 MB one-IDAT PNG of rows that
        barely compress (16 rows of noise repeated, 4.5 KB each) is read under
        2 MB at its peak, the PNG itself not counted."""
        import random
        import tracemalloc
        rng = random.Random(1)
        width, height = 1500, 2000
        noise = [bytes([0]) + bytes(rng.randrange(200, 256)
                                    for _ in range(width * 3))
                 for _ in range(16)]

        def chunk(tag, data):
            return (struct.pack(">I", len(data)) + tag + data
                    + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))
        png = (b"\x89PNG\r\n\x1a\n"
               + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2,
                                            0, 0, 0))
               + chunk(b"IDAT", zlib.compress(
                   b"".join(noise[y % 16] for y in range(height)), 1))
               + chunk(b"IEND", b""))
        self.assertGreater(len(png), 6 * 1000 * 1000)
        tracemalloc.start()
        try:
            got = renderer.png_paper(png)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertIsNotNone(got)
        self.assertLess(peak, 2 * 1000 * 1000, "peak %.1f MB" % (peak / 1e6))

    @needs_mupdf
    def test_mupdf_rasters(self):
        """Every route MuPDF draws by -- mutool draw, -I, the tint script --
        and the paper each page landed on."""
        white = MUPDF.render(VERIFY, [16], 300, page_count=70)[16]
        slide = MUPDF.render(SLIDES, [1], 300, page_count=4)[1]
        inverted = MUPDF.render(VERIFY, [16], 300, invert=True, page_count=70)[16]
        tinted = MUPDF.render_tinted(SLIDES, [1], 300, 0x333333, 0xfcfdfd,
                                     page_count=4)[1]
        self.assertEqual(renderer.png_paper(white), (255, 255, 255))
        self.assertLess(sum(renderer.png_paper(slide)) / 3.0, 128)
        self.assertEqual(renderer.png_paper(inverted), (0, 0, 0))
        # A dark slide lands light on Breakers (scheme): flipped, then tinted
        self.assertGreaterEqual(sum(renderer.png_paper(tinted)) / 3.0, 128)


@needs_mupdf
class TestOneVerdictAtEveryWidth(unittest.TestCase):
    """The side is read on a fixed 400 px verdict raster (hue rev4, rule
    R2, his decision): one verdict at every zoom, by construction. And on
    a jittered grid (R1): the ruled page reads white, not as ink."""

    def flipped(self, pdf, page, count, width, paper=0x303841, ink=0xd8dee9):
        plain = decode_rgb_png(MUPDF.render(pdf, [page], width,
                                            page_count=count)[page])[2]
        tinted = decode_rgb_png(MUPDF.render_tinted(
            pdf, [page], width, ink, paper, page_count=count)[page])[2]
        xs = [_luma(plain[y][x]) for y in range(0, len(plain), 4)
              for x in range(0, len(plain[0]), 4)]
        ys = [_luma(tinted[y][x]) for y in range(0, len(plain), 4)
              for x in range(0, len(plain[0]), 4)]
        mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
        return sum((a - mx) * (b - my) for a, b in zip(xs, ys)) < 0

    def test_one_verdict_at_every_width(self):
        pdf = os.path.join(FIXTURES, "pictures.pdf")
        seen = {w: self.flipped(pdf, 27, 33, w)
                for w in (300, 600, 800, 1000, 1400)}
        self.assertEqual(len(set(seen.values())), 1, "flipped by width: %s"
                         % seen)

    def test_a_near_threshold_photograph_gets_one_verdict(self):
        pdf = build_dark_photo("darkphoto.pdf")
        seen = {w: self.flipped(pdf, 1, 1, w, 0xfcfdfd, 0x333333)
                for w in (400, 650, 1000, 1250, 1600)}
        self.assertEqual(len(set(seen.values())), 1, "flipped by width: %s"
                         % seen)

    def test_a_ruled_white_page_is_darkened_on_a_dark_scheme(self):
        pdf = build_ruled("ruled.pdf")
        for w in (600, 1000, 1500):
            self.assertTrue(self.flipped(pdf, 1, 1, w), "kept bright at %d px" % w)


# ------------------------------------------- nothing outlives the process

# mutool spends this long inside a script that only waits, so a test can end
# the process around it while the call is in flight; mutool then ends on its
# own (and the test kills its session anyway). A planted spin (planted_spin):
# a J10 step of either direction moves it by at most a reading's cap.
_BUSY_JS = planted_spin.spin(3000) + '\nprint("done");\n'

# A child process with its own temp folder: the backend found, then `body`.
_CHILD = r"""
import os, sys, threading, time
sys.path.insert(0, %(root)r)
import renderer
backend = renderer.detect_backend("mupdf")

def scripts():
    folder = renderer.scratch_folder()
    return [n for n in os.listdir(folder) if n.endswith(".js")]

def in_flight():
    for _ in range(500):
        if scripts():
            return True
        time.sleep(0.01)
    return False
%(body)s
"""


class TestNothingOutlivesTheProcess(unittest.TestCase):
    """mutool's scripts and the tint pages live in a folder per process
    (renderer.scratch_folder), held by an OS lock while the process lives.

    Each call used to make its own temp file and remove it in a `finally`,
    which never runs when the process ends with the call in flight: a
    daemon worker still in mutool when Python exits (nav_probe's links job,
    twin_probe's geometry, measured 2026-10-16) or a killed run. Each left
    a pdfpane-*.js in the temp folder for good -- 23 of them in his Windows
    temp folder, 18 of them the links script.

    These processes are plain Python, where atexit runs; the plugin host
    runs none (tools/harness/exit_probe.py holds on_exit there).
    """

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="scratch-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def child(self, body):
        """Start `body` in a child whose temp folder is self.tmp, in a
        session of its own so that kill() takes its mutool too."""
        code = _CHILD % {"root": CORE, "body": body}
        p = subprocess.Popen([sys.executable, "-c", code],
                             env=dict(os.environ, TMPDIR=self.tmp),
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             start_new_session=True)
        self.addCleanup(self.kill, p)
        return p

    def kill(self, p):
        try:
            os.killpg(p.pid, 9)
        except OSError:
            pass
        p.communicate()

    @staticmethod
    def session_gone(pgid, bound=10.0):
        """Wait until no process of the session `pgid` is left (a signal 0
        to its group finds none); False if one still is after `bound` s."""
        deadline = time.monotonic() + bound
        while True:
            try:
                os.killpg(pgid, 0)
            except ProcessLookupError:
                return True
            if time.monotonic() > deadline:
                return False
            time.sleep(0.005)

    def left(self):
        """What the temp folder holds: {name: sorted entries or None}."""
        found = {}
        for name in sorted(os.listdir(self.tmp)):
            path = os.path.join(self.tmp, name)
            found[name] = (sorted(os.listdir(path)) if os.path.isdir(path)
                           else None)
        return found

    def dead_folder(self, name="pdfpane-mutool-deadbeef", entries=(),
                    lock=True):
        folder = os.path.join(self.tmp, name)
        os.mkdir(folder)
        for entry in list(entries) + ([renderer.SCRATCH_LOCK] if lock else []):
            path = os.path.join(folder, entry)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write("x")
        return folder

    @needs_mupdf
    @unittest.skipIf(os.name == "nt", "POSIX sessions and signals")
    def test_a_killed_run_leaves_its_folder_to_the_next_sweep(self):
        p = self.child("""
threading.Thread(target=lambda: backend._run_js(%r, None, timeout=20),
                 daemon=True).start()
print("in flight" if in_flight() else "never started", flush=True)
time.sleep(30)
""" % _BUSY_JS)
        self.assertEqual(p.stdout.readline().strip(), b"in flight")
        os.killpg(p.pid, 9)
        p.wait()
        # p.wait() reaps only the leader. A process of the session can
        # outlive it by a moment: the kill can land while the worker forks
        # mutool, and a forked child not yet exec'd holds a copy of the
        # lock's descriptor until its own exit ends (flakes finding #1,
        # 2026-12-01). The sweep is the NEXT process's, so it comes after
        # the whole session is gone: wait for that, bounded.
        self.assertTrue(self.session_gone(p.pid), "the killed session lives")
        # The instrument could see a leftover: the kill landed in flight.
        left = self.left()
        self.assertEqual(len(left), 1, left)
        (name, entries), = left.items()
        self.assertRegex(name, renderer._SCRATCH_NAME.pattern)
        self.assertEqual(len(entries), 2, entries)
        self.assertIn(renderer.SCRATCH_LOCK, entries)
        self.assertRegex([e for e in entries if e.endswith(".js")][0],
                         renderer._SCRIPT_NAME.pattern)
        renderer.sweep_scratch(self.tmp)
        self.assertEqual(self.left(), {})

    @needs_mupdf
    @unittest.skipIf(os.name == "nt", "POSIX sessions")
    def test_a_daemon_worker_in_mutool_at_exit_leaves_nothing(self):
        p = self.child("""
threading.Thread(target=lambda: backend._run_js(%r, None, timeout=20),
                 daemon=True).start()
print("in flight" if in_flight() else "never started", flush=True)
""" % _BUSY_JS)
        out, err = p.communicate(timeout=30)
        self.assertEqual(out.strip(), b"in flight", err)
        self.assertEqual(p.returncode, 0, err)
        self.assertEqual(self.left(), {})

    @needs_mupdf
    def test_a_normal_exit_removes_its_folder(self):
        p = self.child("""
rc, out, err = backend._run_js('print("ok")\\n', None, timeout=20)
print(out.strip(), os.path.isdir(renderer.scratch_folder()), flush=True)
""")
        out, err = p.communicate(timeout=30)
        self.assertEqual(out.strip(), b"ok True", err)
        self.assertEqual(self.left(), {})

    @needs_mupdf
    def test_a_call_a_worker_starts_after_the_exit_cleanup_makes_nothing(self):
        """A daemon worker goes on running while atexit runs, and may start
        a call after the folder went. Making a new folder then leaves it
        half made -- the interpreter stops the worker anywhere: nav_probe
        left an empty folder, one holding only its lock, or its lock and a
        script, in 4 runs out of 5 under an atexit hook (2026-10-16). The
        call ends the worker instead, silently, and makes nothing."""
        p = self.child("""
backend._run_js('print("ok")\\n', None, timeout=20)
renderer._drop_scratch(*renderer._scratch)          # what atexit runs
box = {}

def worker():
    try:
        backend._run_js('print("late")\\n', None, timeout=20)
        box["said"] = "the late call ran"
    except BaseException as e:
        box["said"] = type(e).__name__
        raise
thread = threading.Thread(target=worker)
thread.start()
thread.join()
print(box["said"], os.listdir(os.environ["TMPDIR"]), flush=True)
""")
        out, err = p.communicate(timeout=30)
        self.assertEqual(p.returncode, 0, err)
        self.assertEqual(out.strip(), b"SystemExit []")
        self.assertEqual(err, b"")                  # a thread ends silently
        self.assertEqual(self.left(), {})

    def test_the_exit_s_cleanup_waits_for_a_file_being_made(self):
        """A file is made under the guard the exit's cleanup takes, so it
        is never made in a folder that cleanup has just removed."""
        p = self.child("""
import tempfile
inside, go = threading.Event(), threading.Event()
made = []

def make(folder):
    inside.set()
    go.wait(5)
    made.append(tempfile.mkstemp(prefix="script-", suffix=".js",
                                 dir=folder)[1])
    return made[-1]
maker = threading.Thread(target=renderer._in_scratch, args=(make,))
maker.start()
inside.wait(5)
dropper = threading.Thread(target=renderer._drop_scratch,
                           args=renderer._scratch)
dropper.start()
time.sleep(0.3)
waited = dropper.is_alive()
go.set()
maker.join(); dropper.join()
print(waited, len(made), os.listdir(os.environ["TMPDIR"]), flush=True)
""")
        out, err = p.communicate(timeout=30)
        self.assertEqual(out.strip(), b"True 1 []", err)
        self.assertEqual(self.left(), {})

    # A process starting another (any thread, any tool) forks first, and
    # the child holds a copy of every open file until it execs -- the flock
    # with it. A forked sleeper that never execs stands in for that child,
    # its window made long (the daemon-worker test's flake, 2026-11-23).
    _SLEEPER = """
def sleeper():
    pid = os.fork()
    if pid == 0:
        time.sleep(10)
        os._exit(0)
    return pid

def outcome(pid):
    alive = os.waitpid(pid, os.WNOHANG) == (0, 0)
    left = os.listdir(os.environ["TMPDIR"])
    os.kill(pid, 9)
    os.waitpid(pid, 0)
    return alive, left
"""

    def forks_inside_the_sweep(self):
        """A sleeper forked as the sweep looks at its first entry -- once
        the sweep holds the folder's lock."""
        return self._SLEEPER + """
real_ours, pids = renderer._ours, []

def forks(path, entry):
    if not pids:
        pids.append(sleeper())
    return real_ours(path, entry)
renderer._ours = forks
"""

    @unittest.skipIf(os.name == "nt", "fork")
    def test_a_spawn_begun_before_the_exit_s_cleanup_leaves_nothing(self):
        """The owner never takes its own lock a second time: the child's
        copy of it would refuse that take, and the folder would keep its
        lock and the script in flight."""
        p = self.child(self._SLEEPER + """
folder = renderer.scratch_folder()
open(os.path.join(folder, "script-abcd1234.js"), "w").close()
pid = sleeper()
renderer._drop_scratch(*renderer._scratch)
print(*outcome(pid), flush=True)
""")
        out, err = p.communicate(timeout=30)
        self.assertEqual(p.returncode, 0, err)
        self.assertEqual(out.strip(), b"True []", err)
        self.assertEqual(self.left(), {})

    @unittest.skipIf(os.name == "nt", "fork")
    def test_a_spawn_begun_inside_the_exit_s_cleanup_leaves_nothing(self):
        """Nor once the sweep holds it: the lock file is unlinked while
        held, never let go and taken again."""
        p = self.child(self.forks_inside_the_sweep() + """
folder = renderer.scratch_folder()
open(os.path.join(folder, "script-abcd1234.js"), "w").close()
renderer._drop_scratch(*renderer._scratch)
print(len(pids), *outcome(pids[0]), flush=True)
""")
        out, err = p.communicate(timeout=30)
        self.assertEqual(p.returncode, 0, err)
        self.assertEqual(out.strip(), b"1 True []", err)
        self.assertEqual(self.left(), {})

    @unittest.skipIf(os.name == "nt", "fork")
    def test_a_spawn_begun_inside_a_sweep_of_a_dead_folder_leaves_nothing(self):
        """The same for any sweep: a dead process's folder goes whole.
        Planted by the child, after its start's own sweep."""
        p = self.child(self.forks_inside_the_sweep() + """
renderer.scratch_folder()
dead = os.path.join(os.environ["TMPDIR"], "pdfpane-mutool-deadbeef")
os.mkdir(dead)
for name in (renderer.SCRATCH_LOCK, "script-abcd1234.js"):
    open(os.path.join(dead, name), "w").close()
renderer._drop_scratch(*renderer._scratch)       # its own folder first
renderer.sweep_scratch(os.environ["TMPDIR"])
print(len(pids), *outcome(pids[0]), flush=True)
""")
        out, err = p.communicate(timeout=30)
        self.assertEqual(p.returncode, 0, err)
        self.assertEqual(out.strip(), b"1 True []", err)
        self.assertEqual(self.left(), {})

    def test_an_own_lock_that_is_not_the_file_at_its_path_is_let_go(self):
        """Handed a lock that is no longer the file at the lock's path, the
        sweep lets it go and is an ordinary one: a file there that someone
        holds keeps the folder."""
        folder, held = renderer._hold_scratch(self.tmp)
        self.addCleanup(held.close)
        lock = os.path.join(folder, renderer.SCRATCH_LOCK)
        os.unlink(lock)
        theirs = renderer.printout.hold_lock(lock)          # another open
        self.addCleanup(theirs.close)
        self.assertFalse(renderer._sweep_one(folder, held))
        self.assertTrue(held.closed)
        self.assertEqual(self.left(), {os.path.basename(folder):
                                       [renderer.SCRATCH_LOCK]})
        theirs.close()
        self.assertTrue(renderer._sweep_one(folder))
        self.assertEqual(self.left(), {})

    def test_the_lock_goes_while_held_on_posix_let_go_first_on_windows(self):
        """POSIX: unlinked while held, so no second take. Windows (faked:
        `nt`): let go first, then printout.remove_dead_lock, as before --
        an open file cannot be unlinked there."""
        real = renderer.printout.remove_dead_lock
        for nt in (False, True):
            folder, held = renderer._hold_scratch(self.tmp)
            self.addCleanup(held.close)
            lock = os.path.join(folder, renderer.SCRATCH_LOCK)
            open(os.path.join(folder, "script-abcd1234.js"), "w").close()
            seen = []

            def spy(path, nt=None):
                seen.append((path, nt, held.closed, os.path.exists(path)))
                return real(path)               # this platform's unlink
            renderer.printout.remove_dead_lock = spy
            try:
                self.assertTrue(renderer._sweep_one(folder, held, nt=nt))
            finally:
                renderer.printout.remove_dead_lock = real
            self.assertTrue(held.closed, nt)
            self.assertEqual(seen, [(lock, True, True, True)] if nt else [])
            self.assertEqual(self.left(), {}, nt)

    def gone_after_listing(self, folder, script):
        """os.listdir as the sweep sees it while a worker ends: `folder`
        listed, then `script` removed -- by the worker's own unlink at its
        call's end (_run_js) -- before the sweep's lstat reaches it."""
        real = os.listdir

        def listed_then_gone(path):
            names = real(path)
            if path == folder and os.path.exists(script):
                os.unlink(script)
            return names
        os.listdir = listed_then_gone
        self.addCleanup(setattr, os, "listdir", real)
        return real

    def test_a_script_removed_between_listing_and_lstat_counts_as_ours(self):
        """Class 3 (2026-12-09): a worker removing its script-*.js after the
        sweep listed the folder. The vanished entry is ours, with nothing
        left to remove: the folder goes with its owner.lock -- the exit's
        sweep (its own held lock) and a dead folder's alike. A stranger
        beside it still keeps the folder."""
        folder, held = renderer._hold_scratch(self.tmp)
        self.addCleanup(held.close)
        script = os.path.join(folder, "script-abcd1234.js")
        open(script, "w").close()
        real = self.gone_after_listing(folder, script)
        self.assertTrue(renderer._sweep_one(folder, held))
        self.assertTrue(held.closed)
        self.assertFalse(os.path.exists(script))    # the fake did remove it
        self.assertEqual(self.left(), {})
        os.listdir = real
        dead = self.dead_folder(entries=["script-abcd1234.js"])
        self.gone_after_listing(dead, os.path.join(dead, "script-abcd1234.js"))
        renderer.sweep_scratch(self.tmp)
        self.assertEqual(self.left(), {})
        os.listdir = real
        kept = self.dead_folder("pdfpane-mutool-keptby00",
                                entries=["script-abcd1234.js", "notes.txt"])
        self.gone_after_listing(kept, os.path.join(kept, "script-abcd1234.js"))
        renderer.sweep_scratch(self.tmp)
        self.assertEqual(self.left(), {"pdfpane-mutool-keptby00": sorted([
            renderer.SCRATCH_LOCK, "notes.txt"])})

    def fake_os(self, name, fake):
        """os.`name` replaced by fake(real, *args) for this test."""
        real = getattr(os, name)
        setattr(os, name, lambda *args: fake(real, *args))
        self.addCleanup(setattr, os, name, real)

    def test_a_page_folder_removed_before_its_listing_counts_as_ours(self):
        """The same race, one level down (2026-12-09): a worker's _rmtree
        takes a tint folder between the sweep's lstat of it and its listing.
        The dead folder goes whole."""
        dead = self.dead_folder(entries=["tint-abcd1234/p1.png",
                                         "script-abcd1234.js"])
        tint = os.path.join(dead, "tint-abcd1234")

        def removed_first(real, path):
            if path == tint and os.path.isdir(tint):
                shutil.rmtree(tint)         # the worker, just before
            return real(path)
        self.fake_os("listdir", removed_first)
        renderer.sweep_scratch(self.tmp)
        self.assertEqual(self.left(), {})

    def test_a_page_removed_before_its_lstat_counts_as_ours(self):
        """A page of a tint folder gone between the folder's listing and
        the page's lstat: left out, the rest removed, the folder goes."""
        dead = self.dead_folder(entries=["tint-abcd1234/p1.png",
                                         "tint-abcd1234/p12.png"])
        tint = os.path.join(dead, "tint-abcd1234")
        self.gone_after_listing(tint, os.path.join(tint, "p1.png"))
        renderer.sweep_scratch(self.tmp)
        self.assertEqual(self.left(), {})

    def test_a_page_folder_already_gone_at_its_rmdir_counts_as_removed(self):
        """The sweep emptied a tint folder and a worker's _rmtree removed it
        before the sweep's own rmdir: removed, and the dead folder goes."""
        dead = self.dead_folder(entries=["tint-abcd1234/p1.png"])
        tint = os.path.join(dead, "tint-abcd1234")

        def removed_first(real, path):
            if path == tint and os.path.isdir(tint):
                real(tint)                  # the worker, just before
            return real(path)
        self.fake_os("rmdir", removed_first)
        renderer.sweep_scratch(self.tmp)
        self.assertEqual(self.left(), {})

    def made_again_after_lstat(self, path):
        """os.lstat as the sweep meets it when `path` vanishes just before
        its lstat and is made again (new bytes) just after."""
        state = []

        def gone_then_back(real, at, *args):
            if at == path and not state:
                state.append(1)
                os.unlink(path)
                try:
                    return real(at, *args)
                finally:
                    with open(path, "w") as f:
                        f.write("NEW")
            return real(at, *args)
        self.fake_os("lstat", gone_then_back)

    def read_left(self, folder, entry):
        """What `entry` in `folder` holds now, None when it is gone."""
        try:
            with open(os.path.join(folder, entry)) as f:
                return f.read()
        except FileNotFoundError:
            return None

    def test_a_script_made_again_after_its_lstat_is_never_removed(self):
        """A vanished entry counts as ours with NOTHING to remove: a name
        made again at its path is not the sweep's to take (review of
        85cf627, its RB: the vanished script planned for unlink)."""
        dead = self.dead_folder(entries=["script-abcd1234.js"])
        self.made_again_after_lstat(os.path.join(dead, "script-abcd1234.js"))
        renderer.sweep_scratch(self.tmp)
        self.assertEqual(self.read_left(dead, "script-abcd1234.js"), "NEW")

    def test_a_page_made_again_after_its_lstat_is_never_removed(self):
        """The same for a page (its RC: the vanished page appended); the
        page folder, no longer empty, keeps the dead folder and its lock."""
        dead = self.dead_folder(entries=["tint-abcd1234/p1.png",
                                         "tint-abcd1234/p2.png"])
        self.made_again_after_lstat(
            os.path.join(dead, "tint-abcd1234", "p1.png"))
        renderer.sweep_scratch(self.tmp)
        self.assertEqual(self.read_left(dead, "tint-abcd1234/p1.png"), "NEW")
        self.assertTrue(os.path.exists(os.path.join(
            dead, renderer.SCRATCH_LOCK)))

    def test_only_a_page_folder_gone_counts_as_removed_at_its_rmdir(self):
        """A page folder refilled before the sweep's rmdir (ENOTEMPTY) is
        no removal: the sweep stops there, the page and the lock stay
        (its RA: _rmdir_gone catching every OSError)."""
        dead = self.dead_folder(entries=["tint-abcd1234/p1.png"])
        tint = os.path.join(dead, "tint-abcd1234")

        def refilled_first(real, path):
            if path == tint and not os.path.exists(
                    os.path.join(tint, "p9.png")):
                with open(os.path.join(tint, "p9.png"), "w") as f:
                    f.write("NEW")
            return real(path)
        self.fake_os("rmdir", refilled_first)
        renderer.sweep_scratch(self.tmp)
        self.assertEqual(self.read_left(dead, "tint-abcd1234/p9.png"), "NEW")
        self.assertTrue(os.path.exists(os.path.join(
            dead, renderer.SCRATCH_LOCK)))

    def test_any_other_lstat_error_keeps_the_folder_whole(self):
        """Only FileNotFoundError reads as vanished: any other lstat error
        on an entry keeps the folder, its entries and its lock (its RD:
        every lstat OSError read as _VANISHED)."""
        dead = self.dead_folder(entries=["script-abcd1234.js"])
        script = os.path.join(dead, "script-abcd1234.js")

        def denied(real, path, *args):
            if path == script:
                raise PermissionError(13, "denied (the test)", path)
            return real(path, *args)
        self.fake_os("lstat", denied)
        renderer.sweep_scratch(self.tmp)
        self.assertEqual(sorted(os.listdir(dead)),
                         sorted([renderer.SCRATCH_LOCK, "script-abcd1234.js"]))

    def test_a_live_folder_is_never_swept(self):
        folder, held = renderer._hold_scratch(self.tmp)
        self.addCleanup(held.close)
        script = os.path.join(folder, "script-abcd1234.js")
        open(script, "w").close()
        renderer.sweep_scratch(self.tmp)                    # this process
        self.assertTrue(os.path.exists(script))
        subprocess.run([sys.executable, "-c",               # another one
                        "import sys; sys.path.insert(0, %r); import renderer;"
                        "renderer.sweep_scratch(%r)"
                        % (CORE, self.tmp)], check=True)
        self.assertTrue(os.path.exists(script))
        held.close()
        renderer.sweep_scratch(self.tmp)
        self.assertEqual(self.left(), {})

    def test_a_dead_folder_goes_whole(self):
        self.dead_folder(entries=["script-abcd1234.js", "tint-abcd1234/p1.png",
                                  "tint-abcd1234/p12.png", "tint-x_yz0987/"
                                  "p3.png"])
        self.dead_folder("pdfpane-mutool-nolock00", lock=False,
                         entries=["script-zzzz9999.js"])
        os.mkdir(os.path.join(self.tmp, "pdfpane-mutool-empty000"))
        renderer.sweep_scratch(self.tmp)
        self.assertEqual(self.left(), {})

    def test_a_dead_scan_folder_goes_whole(self):
        """The picture scan's job folders (W5), with their records."""
        self.dead_folder(entries=["scan-abcd1234/job.rec",
                                  "scan-x_yz0987/job.rec"])
        renderer.sweep_scratch(self.tmp)
        self.assertEqual(self.left(), {})

    def test_but_never_a_scan_folder_holding_anything_else(self):
        for k, stranger in enumerate(("p1.png", "p1.rec", "notes.txt")):
            folder = self.dead_folder(
                "pdfpane-mutool-inscan%02d" % k, entries=[
                    "scan-abcd1234/job.rec", "scan-abcd1234/" + stranger])
            renderer.sweep_scratch(self.tmp)
            self.assertTrue(os.path.exists(os.path.join(
                folder, "scan-abcd1234", "job.rec")), stranger)

    def test_a_dead_copy_folder_goes_whole(self):
        """Row 5.22 (copy-image 10.15, R4): a Copy > Image job's folder of
        only its three names goes with the dead scratch folder."""
        self.dead_folder(entries=["copy-abcd1234/image.png",
                                  "copy-abcd1234/image.pam",
                                  "copy-abcd1234/tool.err",
                                  "copy-x_yz0987/image.png"])
        renderer.sweep_scratch(self.tmp)
        self.assertEqual(self.left(), {})

    def test_but_never_a_copy_folder_holding_anything_else(self):
        """Row 5.22: a fourth file keeps the whole scratch folder."""
        for k, stranger in enumerate(("image.png.tmp", "job.rec", "p1.png",
                                      "tool.out", "notes.txt")):
            folder = self.dead_folder(
                "pdfpane-mutool-incopy%02d" % k, entries=[
                    "copy-abcd1234/image.png", "copy-abcd1234/tool.err",
                    "copy-abcd1234/" + stranger])
            renderer.sweep_scratch(self.tmp)
            self.assertTrue(os.path.exists(os.path.join(
                folder, "copy-abcd1234", stranger)), stranger)
            self.assertTrue(os.path.exists(os.path.join(
                folder, "copy-abcd1234", "image.png")), stranger)

    def test_only_our_own_names_go_and_never_through_a_link(self):
        outside = os.path.join(self.tmp, "outside")
        os.mkdir(outside)
        victim = os.path.join(outside, "script-abcd1234.js")
        open(victim, "w").close()
        stranger = self.dead_folder("pdfpane-mutool-stranger", entries=[
            "script-abcd1234.js", "notes.txt"])
        in_tint = self.dead_folder("pdfpane-mutool-intint00", entries=[
            "script-abcd1234.js", "tint-abcd1234/p1.png",
            "tint-abcd1234/notes.txt"])
        linked = self.dead_folder("pdfpane-mutool-linkfile",
                                  entries=["script-abcd1234.js"])
        os.symlink(victim, os.path.join(linked, "script-efgh5678.js"))
        os.symlink(outside, os.path.join(self.tmp, "pdfpane-mutool-linkdir0"))
        not_ours = ["pdfpane-mutool-toolongname", "pdfpane-abcd1234.js",
                    "pdfpane-tint-abcd1234"]
        for name in not_ours:
            self.dead_folder(name, entries=["script-abcd1234.js"])
        before = self.left()
        renderer.sweep_scratch(self.tmp)
        self.assertEqual(self.left(), before)
        self.assertTrue(os.path.exists(victim))
        self.assertTrue(os.path.exists(os.path.join(stranger,
                                                    "script-abcd1234.js")))
        self.assertTrue(os.path.exists(os.path.join(in_tint, "tint-abcd1234",
                                                    "p1.png")))

    def test_a_sweep_before_the_lock_is_taken_makes_the_folder_anew(self):
        """A sweep in the moment between mkdtemp and the lock reads the
        folder as a dead one's and takes it."""
        real = renderer.printout.hold_lock
        calls = []

        def swept_first(path, *args, **kwargs):
            calls.append(path)
            if len(calls) == 1:
                renderer.sweep_scratch(self.tmp)
            return real(path, *args, **kwargs)
        renderer.printout.hold_lock = swept_first
        try:
            folder, held = renderer._hold_scratch(self.tmp)
        finally:
            renderer.printout.hold_lock = real
        self.addCleanup(held.close)
        self.assertEqual(len(calls), 2)
        self.assertEqual(list(self.left()), [os.path.basename(folder)])
        self.assertTrue(renderer._holds(folder, held))

    def test_a_lock_file_replaced_under_the_lock_makes_the_folder_anew(self):
        """A sweep that took the lock file between its opening and its lock
        and removed it: the lock held is then on no file at that path."""
        real = renderer.printout.hold_lock
        calls = []

        def replaced(path, *args, **kwargs):
            f = real(path, *args, **kwargs)
            calls.append(path)
            if len(calls) == 1:
                os.unlink(path)
                open(path, "w").close()
            return f
        renderer.printout.hold_lock = replaced
        try:
            folder, held = renderer._hold_scratch(self.tmp)
        finally:
            renderer.printout.hold_lock = real
        self.addCleanup(held.close)
        self.assertEqual(len(calls), 2)
        self.assertTrue(renderer._holds(folder, held))

    @needs_mupdf
    def test_a_lost_folder_is_made_anew(self):
        p = self.child("""
first = renderer.scratch_folder()
import shutil; shutil.rmtree(first)
second = renderer.scratch_folder()
rc, out, err = backend._run_js('print("ok")\\n', None, timeout=20)
print(first != second, os.path.isdir(second), out.strip(), flush=True)
""")
        out, err = p.communicate(timeout=30)
        self.assertEqual(out.strip(), b"True True ok", err)
        self.assertEqual(self.left(), {})


# --------------------------------------------------- the raster pixel bound

class TestRasterAreaBoundIsArithmeticallyRight(unittest.TestCase):
    """The pure half. See MAX_RASTER_PIXELS for where the number came from."""

    def test_an_ordinary_page_at_the_width_cap_is_untouched(self):
        """A4, US Letter and a 16:9 slide at 4000 px wide -- the widest the
        default max_raster_width allows -- must all come back unchanged, or
        the bound is not a safety net, it is a downgrade."""
        for name, (w_pt, h_pt) in (("A4", (595.28, 841.89)),
                                   ("Letter", (612, 792)),
                                   ("16:9 slide", (960, 540))):
            self.assertEqual(bounded_width(4000, w_pt, h_pt), 4000, name)
            self.assertLess(4000 * 4000 * h_pt / w_pt, MAX_RASTER_PIXELS, name)

    def test_the_page_that_motivated_it_is_cut_down(self):
        """612 x 20000 pt at 4000 px wide is 4000x130719 -- 523 Mpx, measured
        at 10.1 s and 3.0 GB of mutool RSS for one page."""
        self.assertGreater(4000 * (4000 * 20000 / 612), 500e6)
        got = bounded_width(4000, 612, 20000)
        self.assertLess(got, 4000)
        self.assertLessEqual(got * got * 20000 / 612, MAX_RASTER_PIXELS)

    def test_the_bound_is_the_largest_width_that_fits(self):
        """Not merely under the cap: two pixels wider must break it, or the
        bound is quietly costing resolution it did not have to. Measured
        against the raster a tool really produces, which rounds the height
        up -- the closed form that ignored that overshot by 5080 pixels."""
        def pixels(width):
            return width * -(-width * h_pt // w_pt)

        for w_pt, h_pt in ((612, 20000), (200, 5000), (100, 900)):
            got = bounded_width(4000, w_pt, h_pt)
            self.assertLessEqual(pixels(got), MAX_RASTER_PIXELS)
            self.assertGreater(pixels(got + 2), MAX_RASTER_PIXELS)

    def test_a_degenerate_box_does_not_divide_by_zero(self):
        """A CropBox that lies entirely outside the MediaBox gives poppler a
        0 x 0 page (measured), and that reaches this function."""
        self.assertEqual(bounded_width(800, 0, 0), 800)
        self.assertEqual(bounded_width(800, 612, 0), 800)
        self.assertEqual(bounded_width(0, 612, 792), 1)

    def test_the_height_cap_is_the_conservative_form_of_the_same_bound(self):
        """mutool gets a box rather than a width, so width x cap is the
        guarantee -- never above the bound, and never below it either, which
        would shrink pages that fit."""
        for width in (120, 800, 4000):
            cap = raster_height_cap(width)
            self.assertLessEqual(width * cap, MAX_RASTER_PIXELS)
            self.assertGreater(width * (cap + 1), MAX_RASTER_PIXELS)

    def test_the_height_cap_clears_every_ordinary_page(self):
        for width in (800, 2000, 4000):
            for w_pt, h_pt in ((595.28, 841.89), (612, 792), (960, 540)):
                self.assertGreater(raster_height_cap(width),
                                   width * h_pt / w_pt)


class TestRasterAreaBoundHolds(unittest.TestCase):
    """The half that spends subprocesses. max_pixels is passed explicitly and
    small, so these run in tenths of a second instead of the seconds the real
    40 Mpx cap costs -- what is under test is the mechanism, not the number.
    """

    LIMIT = 2000000

    def setUp(self):
        self.tall = build_pdf("tall.pdf", (0, 0, 612, 20000))
        self.a4 = build_pdf("a4.pdf", (0, 0, 595, 842))

    def check_bounded(self, backend):
        w, h = raster_size(backend, self.tall, width=4000,
                           max_pixels=self.LIMIT)
        self.assertLessEqual(w * h, self.LIMIT,
                             "%s produced %dx%d = %.1f Mpx"
                             % (backend.name, w, h, w * h / 1e6))
        # And it is still a picture of the page, not a stripe: the aspect
        # ratio has to survive, which is the trap in both tools' flags (-f
        # for mutool, -scale-to-x with -scale-to-y for pdftoppm). Within a
        # tenth, not exactly: mutool's fit-within box leaves this page 16 px
        # wide, where one pixel of rounding is 4% of the aspect ratio.
        aspect = 20000 / 612.0
        self.assertAlmostEqual(h / float(w), aspect, delta=aspect / 10.0,
                               msg="%s gave %dx%d" % (backend.name, w, h))

    @needs_mupdf
    def test_a_tall_page_is_bounded_mupdf(self):
        self.check_bounded(MUPDF)

    @needs_poppler
    def test_a_tall_page_is_bounded_poppler(self):
        self.check_bounded(POPPLER)

    def check_untouched(self, backend):
        """The other half of the promise: a page that fits is not resized."""
        plain = raster_size(backend, self.a4, width=800, max_pixels=0)
        bounded = raster_size(backend, self.a4, width=800)
        self.assertEqual(plain, bounded, backend.name)
        self.assertEqual(bounded[0], 800)

    @needs_mupdf
    def test_an_ordinary_page_is_untouched_mupdf(self):
        self.check_untouched(MUPDF)

    @needs_poppler
    def test_an_ordinary_page_is_untouched_poppler(self):
        self.check_untouched(POPPLER)

    @needs_mupdf
    def test_the_bound_off_really_does_produce_the_huge_raster(self):
        """Pin the premise. Without a bound, a 20000 pt page at a modest 600
        px wide is already 12.5 Mpx; the 4000 px the settings allow is 523."""
        w, h = raster_size(MUPDF, self.tall, width=600, max_pixels=0)
        self.assertEqual(w, 600)
        self.assertGreater(w * h, 10000000)

    @needs_mupdf
    def test_the_tint_path_is_bounded_too(self):
        """render_tinted rasterises through a different code path (a JS
        toPixmap, not mutool draw), so it needs its own bound and its own
        test -- and it can be exact, because the JS has the page box."""
        got = MUPDF.render_tinted(self.tall, [1], 4000, 0x202020, 0xdddddd,
                                  max_pixels=self.LIMIT)
        w, h = png_size(got[1])
        self.assertLessEqual(w * h, self.LIMIT, "%dx%d" % (w, h))
        self.assertGreater(w * h, self.LIMIT * 0.8,
                           "the exact bound should be nearly filled")

    @needs_mupdf
    def test_one_tall_page_does_not_shrink_the_ordinary_pages_beside_it(self):
        """A batch is not one raster. Poppler groups the batch by the width
        each page can afford for exactly this reason; mutool's fit-within box
        gives it for free."""
        for backend in BACKENDS:
            got = backend.render(self.a4, [1], 4000, max_pixels=self.LIMIT)
            self.assertLess(png_size(got[1])[0] * png_size(got[1])[1],
                            self.LIMIT + 1)


# ------------------------------------------------- CropBox against MediaBox

class TestCropBoxOutsideTheMediaBox(unittest.TestCase):
    """PDF 1.7 14.11.2 says the CropBox is intersected with the MediaBox.
    Poppler obeys and MuPDF does not, so there is no single right answer --
    only "agrees with the rasteriser you are about to call"."""

    def setUp(self):
        self.bigger = build_pdf("crop-bigger.pdf", (0, 0, 612, 792),
                                crop=(-100, -100, 800, 1000))
        self.inset = build_pdf("crop-inset.pdf", (0, 0, 612, 792),
                               crop=(50, 50, 562, 742))

    def check_agrees_with_the_raster(self, backend, pdf):
        box = backend.geometry(pdf)[0]
        w, h = raster_size(backend, pdf, width=300)
        self.assertAlmostEqual(h / float(w), box.h_pt / box.w_pt, delta=0.01,
                               msg="%s says %s but rasterised %dx%d"
                                   % (backend.name, box, w, h))

    @needs_mupdf
    def test_geometry_agrees_with_mutool(self):
        self.check_agrees_with_the_raster(MUPDF, self.bigger)
        self.check_agrees_with_the_raster(MUPDF, self.inset)

    @needs_poppler
    def test_geometry_agrees_with_pdftoppm(self):
        self.check_agrees_with_the_raster(POPPLER, self.bigger)
        self.check_agrees_with_the_raster(POPPLER, self.inset)

    @needs_mupdf
    def test_mutool_really_does_not_clip_the_cropbox(self):
        """Pin the premise, so a future mutool that starts obeying the spec
        fails here rather than silently moving every synctex band."""
        w, h = raster_size(MUPDF, self.bigger, width=300)
        self.assertAlmostEqual(h / float(w), 1100 / 900.0, delta=0.01,
                               msg="mutool gave %dx%d; 300x389 would mean it "
                                   "had clipped to the MediaBox" % (w, h))

    @needs_poppler
    def test_poppler_really_does_clip_the_cropbox(self):
        w, h = raster_size(POPPLER, self.bigger, width=300)
        self.assertAlmostEqual(h / float(w), 792 / 612.0, delta=0.01,
                               msg="pdftoppm gave %dx%d; 300x367 would mean "
                                   "it had kept the whole CropBox" % (w, h))

    @needs_mupdf
    def test_the_origin_is_the_unclipped_cropbox_for_mupdf(self):
        """The offset is what synctex lands on. A clipped CropBox put it
        100 pt right and 208 pt down from where mutool starts drawing."""
        box = MUPDF.geometry(self.bigger)[0]
        self.assertAlmostEqual(box.ox_pt, -100.0, delta=0.01)
        self.assertAlmostEqual(box.oy_pt, 792 - 1000.0, delta=0.01)

    def test_an_inset_cropbox_is_unchanged_by_any_of_this(self):
        """The ordinary case -- a trimmed preprint -- must not move."""
        for backend in BACKENDS:
            box = backend.geometry(self.inset)[0]
            self.assertAlmostEqual(box.w_pt, 512.0, delta=BOX_TOL)
            self.assertAlmostEqual(box.h_pt, 692.0, delta=BOX_TOL)
            self.assertAlmostEqual(box.ox_pt, 50.0, delta=BOX_TOL)
            self.assertAlmostEqual(box.oy_pt, 50.0, delta=BOX_TOL)


# ----------------------------------------------- /Rotate that is not legal

class TestRotateNormalisation(unittest.TestCase):

    def test_the_legal_values_are_identities(self):
        for value in (0, 90, 180, 270):
            for snap in (True, False):
                self.assertEqual(normalise_rotate(value, snap), value)

    def test_negative_and_over_turned_values_fold(self):
        for value, want in ((-90, 270), (-180, 180), (-450, 270), (360, 0),
                            (450, 90), (720, 0), (1080, 0)):
            for snap in (True, False):
                self.assertEqual(normalise_rotate(value, snap), want,
                                 "%d snap=%s" % (value, snap))

    def test_mupdf_snaps_to_the_nearest_quarter_turn(self):
        """Measured, one 612x792 pt file per value rendered 300 px wide:
        45 and 100 came back 300x232 (the landscape box, so 90) and 30 came
        back 300x389 (upright, so 0)."""
        for value, want in ((45, 90), (100, 90), (30, 0), (135, 180),
                            (350, 0), (200, 180)):
            self.assertEqual(normalise_rotate(value, True), want, value)

    def test_poppler_throws_an_illegal_value_away(self):
        """Measured on the same files: 45, 100 and 30 all came back 300x389,
        which is the unrotated page."""
        for value in (45, 100, 30, 135, 350, 1):
            self.assertEqual(normalise_rotate(value, False), 0, value)

    def test_the_result_is_always_something_a_rasteriser_can_do(self):
        for value in range(-800, 800, 7):
            for snap in (True, False):
                self.assertIn(normalise_rotate(value, snap),
                              (0, 90, 180, 270), "%d snap=%s" % (value, snap))


class TestRotateAgainstTheRasteriser(unittest.TestCase):
    """The point of normalising: PageBox.rot must mean what the rasteriser
    did, because synctex rotates a record by it and nothing else checks."""

    def check(self, backend, value):
        pdf = build_pdf("rot%d.pdf" % (value + 1000), (0, 0, 612, 792),
                        rot=value)
        box = backend.geometry(pdf)[0]
        self.assertIn(box.rot, (0, 90, 180, 270),
                      "%s reported /Rotate %d as %d"
                      % (backend.name, value, box.rot))
        w, h = raster_size(backend, pdf, width=300)
        # The rendered box and the raster must be the same shape, and rot
        # must be the turn that gets you from 612x792 to that shape.
        self.assertAlmostEqual(h / float(w), box.h_pt / box.w_pt, delta=0.01,
                               msg="%s: box %s, raster %dx%d"
                                   % (backend.name, box, w, h))
        turned = box.rot in (90, 270)
        self.assertEqual(turned, w > h,
                         "%s: rot=%d but the raster is %dx%d"
                         % (backend.name, box.rot, w, h))

    @needs_mupdf
    def test_mupdf(self):
        for value in (0, 45, 90, 100, 30, 180, 270, 450, -90):
            self.check(MUPDF, value)

    @needs_poppler
    def test_poppler(self):
        for value in (0, 45, 90, 100, 30, 180, 270, 450, -90):
            self.check(POPPLER, value)


# ---------------------------------------------- a repaired reading, and the
#                                                 strict %%EOF rule (EOF)

EOF_FIXTURES = os.path.join(FIXTURES, "eof")


def _eof_fixture(name):
    return os.path.join(EOF_FIXTURES, name)


def _variant(src, name, tail=b"", cut=None):
    """A copy of `src` in BUILT, `tail` appended, or its last `cut` bytes
    dropped first."""
    with open(src, "rb") as f:
        data = f.read()
    if cut:
        data = data[:-cut]
    path = os.path.join(BUILT, name)
    with open(path, "wb") as f:
        f.write(data + tail)
    return path


def _repo_pdfs():
    """Every committed PDF outside tests/fixtures/eof/ (the EOF set names
    its own)."""
    found = []
    for folder, dirs, files in os.walk(FIXTURES):
        dirs[:] = [d for d in dirs if os.path.join(folder, d) != EOF_FIXTURES]
        found += [os.path.join(folder, f) for f in files
                  if f.endswith(".pdf")]
    return sorted(found)


class TestARepairedReadingIsNeverHealthy(unittest.TestCase):
    """EOF 1.4: mutool rebuilds the xref of plenty of readable PDFs --
    anything whose startxref offset is stale -- and the geometry is then
    the healthy file's. That is not damage of the layout, but it is not
    nothing: mutool refuses every incremental save onto such a file. The
    verdict says what was observed, and the tab opens."""

    @needs_mupdf
    def test_only_the_truncated_fixture_makes_mutool_repair(self):
        """Which of the shipped fixtures actually trip the signature. If a
        healthy one starts to, the verdict below is doing real work and this
        says so out loud."""
        repaired = []
        for pdf in sorted(PAGE_COUNTS) + [TRUNCATED]:
            _rc, _out, err = run(MUPDF.argv("mutool", "pages",
                                            MUPDF.path(pdf)))
            if renderer._REPAIR_RE.search(err):
                repaired.append(os.path.basename(pdf))
        self.assertEqual(repaired, ["truncated.pdf"])

    @needs_mupdf
    def test_a_broken_xref_alone_is_a_recoverable_repaired_reading(self):
        """The stale startxref: a recoverable DamagedDocument whose boxes
        are the healthy file's, its text the fact and nothing else."""
        for src in (SLIDES, INHERITED, OUTLINE):
            name = os.path.basename(src)
            broken = break_the_xref(src, "badxref-" + name)
            _rc, _out, err = run(MUPDF.argv("mutool", "pages",
                                            MUPDF.path(broken)))
            self.assertTrue(renderer._REPAIR_RE.search(err),
                            "%s did not make mutool repair" % name)
            with self.assertRaises(DamagedDocument) as caught:
                MUPDF.geometry(broken)
            e = caught.exception
            self.assertTrue(e.recoverable and e.repaired, name)
            self.assertFalse(e.no_eof, name)
            self.assertEqual(str(e), "badxref-%s: mutool had to repair it to "
                             "read it" % name)
            self.assertEqual([b.as_tuple() for b in e.boxes],
                             [b.as_tuple() for b in MUPDF.geometry(src)],
                             "%s: the repaired geometry differs" % name)

    @needs_mupdf
    def test_a_truncated_file_is_still_damage(self):
        """The other side of the same judgement. truncated.pdf is a 39 KB
        head of slides.pdf: mutool repairs it into four plausible pages of a
        document that has one and a bit, and `mutool pages` agrees with the
        count -- so its line says both facts: no %%EOF, and the repair."""
        self.assertTrue(MUPDF._pages_agree(TRUNCATED, 4),
                        "the page count check no longer catches this")
        with self.assertRaises(DamagedDocument) as caught:
            MUPDF.geometry(TRUNCATED)
        self.assertEqual(str(caught.exception), "truncated.pdf does not end "
                         "with %%EOF, and mutool had to repair it to read it")


class TestTheEofRule(unittest.TestCase):
    """EOF 1.1: a file on disk is a complete PDF when its bytes END with
    %%EOF, followed only by PDF whitespace (ISO 32000-1 7.2.2's six bytes);
    None when it cannot be read now."""

    def test_u1_true(self):
        """U1, True: every committed PDF but truncated.pdf; whitespace
        tails (2,000 SP, 4,096 NUL, 30 KB NUL, CR LF FF HT); a marker split
        across the 4 KiB block's edge. Reverts: a 1,024-byte window (the
        2,000 SP and 4,096 NUL rows); no split read (the split row)."""
        pdfs = [p for p in _repo_pdfs() if p != TRUNCATED]
        self.assertGreater(len(pdfs), 15)
        for pdf in pdfs:
            self.assertIs(renderer.ends_with_eof(pdf), True, pdf)
        for name in ("base.pdf", "rev1.pdf", "rev2.pdf", "outline+mark.pdf",
                     "verify+note-nines.pdf", "verify+nul.pdf",
                     "pdfunite-verify+note.pdf"):
            self.assertIs(renderer.ends_with_eof(_eof_fixture(name)), True,
                          name)
        for tail in (b" " * 2000, b"\x00" * 4096, b"\x00" * 30000,
                     b"\r\n\x0c\t\x00 "):
            path = _variant(OUTLINE, "u1-tail.pdf", tail)
            self.assertIs(renderer.ends_with_eof(path), True, tail[:4])
        # outline.pdf ends "%%EOF\n": its LF dropped, the block's first 3
        # bytes are the marker's last 3.
        path = _variant(OUTLINE, "u1-split.pdf",
                        b" " * (renderer.EOF_SCAN_BLOCK - 3), cut=1)
        with open(path, "rb") as f:
            data = f.read()
        self.assertEqual(data[-renderer.EOF_SCAN_BLOCK:][:3], b"EOF")
        self.assertIs(renderer.ends_with_eof(path), True)

    @needs_mupdf
    def test_u1_true_for_mutool_clean_l(self):
        """U1, True: a linearized rewrite (mutool clean -l)."""
        path = os.path.join(BUILT, "u1-clean-l.pdf")
        rc, _out, err = run(MUPDF.argv("mutool", "clean", "-l",
                                       MUPDF.path(OUTLINE), MUPDF.path(path)))
        self.assertEqual(rc, 0, err)
        self.assertIs(renderer.ends_with_eof(path), True)

    def test_u1_false(self):
        """U1, False: truncated.pdf, 20 bytes of junk, ^Z, a comment, %EOF,
        %%eof, %%EO, no marker at all, more than 1 MiB of NUL, an empty
        file, and the EOF set's cut and leftover files. Reverts: the 2 KB
        "in" test (junk20, ^Z, the comment, the cuts); no 1 MiB bound (the
        1 MiB + 4 KiB row)."""
        self.assertIs(renderer.ends_with_eof(TRUNCATED), False)
        for name in ("rev2-cut75.pdf", "outline+mark-cut30.pdf",
                     "outline+mark-cut60.pdf", "outline+mark-cut90.pdf",
                     "luatex-midbuild.pdf", "lualatex-fatal-leftover.pdf"):
            self.assertIs(renderer.ends_with_eof(_eof_fixture(name)), False,
                          name)
        for label, tail, cut in (
                ("junk20", b"0123456789abcdefghij", None),
                ("ctrl-z", b"\x1a", None),
                ("comment", b"% a comment\n", None),
                ("%EOF", b"%EOF\n", 6),
                ("%%eof", b"%%eof\n", 6),
                ("%%EO", b"%%EO\n", 6),
                ("no marker", b"startxref\n99\n", 6),
                ("1 MiB + 4 KiB NUL", b"\x00" * ((1 << 20) + 4096), None)):
            path = _variant(OUTLINE, "u1-false.pdf", tail, cut)
            self.assertIs(renderer.ends_with_eof(path), False, label)
        empty = _variant(OUTLINE, "u1-empty.pdf", cut=os.path.getsize(OUTLINE))
        self.assertEqual(os.path.getsize(empty), 0)
        self.assertIs(renderer.ends_with_eof(empty), False)
        with open(OUTLINE, "rb") as f:
            self.assertTrue(f.read().endswith(b"%%EOF\n"))

    def test_u1_none(self):
        """U1, None: a missing file, and one that cannot be read."""
        self.assertIsNone(renderer.ends_with_eof(
            os.path.join(BUILT, "pdfpane-no-such-file.pdf")))
        if os.name != "posix" or os.geteuid() == 0:
            self.skipTest("chmod 0 is no bar here")
        path = _variant(OUTLINE, "u1-unreadable.pdf")
        os.chmod(path, 0)
        try:
            self.assertIsNone(renderer.ends_with_eof(path))
        finally:
            os.chmod(path, 0o644)

    def test_u1b_at_most_three_reads(self):
        """U1b: 900 KiB of NUL after the marker costs at most 3 reads (the
        last block, the rest of the limit in one, the marker). Revert: a
        4 KiB loop -- 225 reads."""
        path = _variant(OUTLINE, "u1b.pdf", b"\x00" * (900 * 1024))
        reads = []
        real_open = open

        class Counted:
            def __init__(self, f):
                self.f = f

            def __enter__(self):
                self.f.__enter__()
                return self

            def __exit__(self, *exc):
                return self.f.__exit__(*exc)

            def read(self, *a):
                reads.append(a)
                return self.f.read(*a)

            def __getattr__(self, name):
                return getattr(self.f, name)

        with mock.patch("builtins.open",
                        lambda *a, **k: Counted(real_open(*a, **k))):
            self.assertIs(renderer.ends_with_eof(path), True)
        self.assertLessEqual(len(reads), 3, len(reads))


@needs_mupdf
class TestTheGeometryVerdictOnEof(unittest.TestCase):
    """EOF 1.4's verdict and load lines, on real mutool."""

    def verdict(self, path):
        try:
            return MUPDF.geometry(path)
        except DamagedDocument as e:
            return e

    def test_u2_repaired_is_the_fact_only(self):
        """U2: a repaired reading that ends with %%EOF raises with
        `repaired`, recoverable, the healthy boxes, and exactly the fact:
        outline + 4,096 NUL; a stale startxref on outline, slides and
        inherited-box; the pdfunite output; verify + 1 note, stale. Reverts:
        "agree and %%EOF -> healthy" (rev 1); any clause appended to the
        line."""
        cases = [(_variant(OUTLINE, "u2-nul.pdf", b"\x00" * 4096), OUTLINE),
                 (_eof_fixture("pdfunite-verify+note.pdf"), None),
                 (_eof_fixture("verify+note-nines.pdf"), None),
                 (_eof_fixture("verify+nul.pdf"), None)]
        cases += [(break_the_xref(src, "u2-stale-" + os.path.basename(src)),
                   src) for src in (OUTLINE, SLIDES, INHERITED)]
        for path, healthy in cases:
            name = os.path.basename(path)
            e = self.verdict(path)
            self.assertIsInstance(e, DamagedDocument, name)
            self.assertTrue(e.repaired and e.recoverable, name)
            self.assertFalse(e.no_eof, name)
            self.assertEqual(str(e), "%s: mutool had to repair it to read it"
                             % name)
            if healthy:
                self.assertEqual(e.boxes, MUPDF.geometry(healthy), name)

    def test_u2_cut_and_repaired_keeps_both_facts(self):
        """U2: the 3-note append cut at 75 % -- no %%EOF, and repaired --
        says exactly both facts (C27), "%%EOF" rendered. Revert: "%%EOF" in
        a %-formatted source literal ("%EOF")."""
        e = self.verdict(_eof_fixture("rev2-cut75.pdf"))
        self.assertIsInstance(e, DamagedDocument)
        self.assertTrue(e.repaired)
        self.assertFalse(e.no_eof)
        self.assertEqual(str(e), "rev2-cut75.pdf does not end with %%EOF, "
                         "and mutool had to repair it to read it")
        self.assertEqual(len(str(e).replace("rev2-cut75.pdf",
                                            "thesis.pdf")), 74)

    def test_u2_no_eof_unrepaired(self):
        """U2: not repaired, no %%EOF -- junk20, ^Z, and the 882-byte mark
        cut at 264, 529 and 793 bytes: `no_eof`, recoverable, the boxes
        mutool read (the previous revision's), the line naming both causes.
        Revert: branch 2 dropped (healthy)."""
        healthy = MUPDF.geometry(OUTLINE)
        mark = os.path.getsize(_eof_fixture("outline+mark.pdf")) \
            - os.path.getsize(OUTLINE)
        self.assertEqual(mark, 882)
        cases = [_variant(OUTLINE, "u2-junk20.pdf", b"0123456789abcdefghij"),
                 _variant(OUTLINE, "u2-ctrlz.pdf", b"\x1a")]
        for percent, at in ((30, 264), (60, 529), (90, 793)):
            path = _eof_fixture("outline+mark-cut%d.pdf" % percent)
            self.assertEqual(os.path.getsize(path) - os.path.getsize(OUTLINE),
                             at)
            cases.append(path)
        for path in cases:
            name = os.path.basename(path)
            e = self.verdict(path)
            self.assertIsInstance(e, DamagedDocument, name)
            self.assertTrue(e.no_eof and e.recoverable, name)
            self.assertFalse(e.repaired, name)
            self.assertEqual(str(e), "%s does not end with %%%%EOF: it may "
                             "be cut short or have bytes after its end"
                             % name)
            self.assertEqual(e.boxes, healthy, name)
        self.assertEqual(len("thesis.pdf does not end with %%EOF: it may be "
                             "cut short or have bytes after its end"), 83)

    def test_u2b_pages_that_disagree_stop_the_open_and_say_so(self):
        """U2b: a repaired reading whose page tree disagrees with itself is
        not recoverable, and its line names that cause. Revert: the suffix
        dropped."""
        path = break_the_xref(OUTLINE, "u2b-stale-outline.pdf")
        with mock.patch.object(MuPdfBackend, "_pages_agree",
                               lambda self, *a, **k: False):
            e = self.verdict(path)
        self.assertIsInstance(e, DamagedDocument)
        self.assertFalse(e.recoverable)
        self.assertEqual(str(e), "u2b-stale-outline.pdf: mutool had to "
                         "repair it to read it -- the pages mutool found do "
                         "not match its page count")

    def test_u3_the_44_cut_points(self):
        """U3: every cut point of the 3-note append (rev1 -> rev2): the
        rule's answer is the one computed from where the cut falls (only
        whitespace past the old %%EOF, or the append's own marker whole),
        3 complete, and no cut that is not complete reads healthy.
        Reverts: the 2 KB rule (44 of 44 complete); "repaired + agree ->
        healthy, whatever the end" (the long cuts healthy)."""
        before = os.path.getsize(_eof_fixture("rev1.pdf"))
        with open(_eof_fixture("rev2.pdf"), "rb") as f:
            data = f.read()
        n = len(data) - before
        self.assertGreater(n, 1700)
        own_marker = data.rindex(b"%%EOF") + 5
        step = max(1, n // 40)
        points = sorted(set(list(range(1, n, step)) + [n - 8, n - 1, n]))
        self.assertEqual(len(points), 44)
        path = os.path.join(BUILT, "u3-cut.pdf")
        complete, healthy = [], []
        for k in points:
            with open(path, "wb") as f:
                f.write(data[:before + k])
            expect = (data[before:before + k].strip(renderer.PDF_WHITESPACE)
                      == b"" or before + k >= own_marker)
            self.assertIs(renderer.ends_with_eof(path), expect, k)
            if expect:
                complete.append(k)
                continue
            if not isinstance(self.verdict(path), DamagedDocument):
                healthy.append(k)
        self.assertEqual(len(complete), 3, complete)
        self.assertEqual(healthy, [])

    def test_u6_resume_short_opens_a_recoverable_document(self):
        """U6 (E4 F4): text and stext of verify.pdf + ^Z (no %%EOF, read
        unrepaired) over its unreadable page: _resume_short's opens() takes
        the recoverable DamagedDocument as "opens", so the reads go on.
        Revert: opens() unwrapped (they raise)."""
        path = _variant(VERIFY, "u6 verify z.pdf", b"\x1a")
        e = self.verdict(path)
        self.assertTrue(isinstance(e, DamagedDocument) and e.no_eof)
        for pages in ([69], list(range(60, 71)), [69, 70]):
            got = MUPDF.text(path, pages, page_count=70)
            self.assertEqual(sorted(got), sorted(pages))
            self.assertTrue(MUPDF.stext(path, pages, page_count=70))


@needs_mupdf
class TestTheRepairedRefusal(unittest.TestCase):
    """U5 (EOF 3.1): mutool refuses an incremental save onto a file it had
    to repair; the save raises RepairedFile -- `save_cause` "repaired", a
    Said with mutool's sentence -- in place and through W1, and nothing is
    written. Reverts: no regex (a plain RendererError); the regex on the
    error's text (cut at 200 characters, so mutool's sentence is not in it
    on W1)."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="pdfpane eof refusal ")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def cases(self):
        stale = break_the_xref(OUTLINE, "u5-stale-outline.pdf")
        nul = _variant(OUTLINE, "u5-nul-outline.pdf", b"\x00" * 4096)
        for src in (stale, nul, _eof_fixture("rev2-cut75.pdf"),
                    _eof_fixture("pdfunite-verify+note.pdf")):
            path = os.path.join(self.dir, "a case " + os.path.basename(src))
            shutil.copyfile(src, path)
            yield path

    def refused(self, backend, path):
        before = os.path.getsize(path)
        with self.assertRaises(renderer.RendererError) as caught:
            backend.apply_annotations(path, additions=[PageAnnotation(
                0, "Text", [(100.0, 100.0, 118.0, 118.0)], "u5",
                (1.0, 1.0, 0.0))])
        e = caught.exception
        name = os.path.basename(path)
        self.assertEqual(getattr(e, "save_cause", None), "repaired", name)
        self.assertIsInstance(e, renderer.Said, name)
        self.assertEqual(str(e), "mutool refused to add to %s: \"Can't do "
                         "incremental writes on a repaired file\" -- nothing "
                         "was written" % name)
        self.assertEqual(e.brief, "mutool refused to add to %s" % name)
        self.assertEqual(os.path.getsize(path), before, name)

    def test_u5_in_place(self):
        for path in self.cases():
            self.refused(MUPDF, path)

    def test_u5_through_w1(self):
        """W1 forced: its stand-in wsl.exe and held handle (TestW1's)."""
        TestW1.setUp(self)
        for path in self.cases():
            self.refused(self.w1, path)

    def test_u5_a_copy_names_the_tab_s_file(self):
        """Save As's form (spec check 4 finding 1): named by the tab's
        file, never by PdfPane's temp copy."""
        e = renderer._repaired_file("/x/thesis.pdf", copy=True)
        self.assertEqual(e.save_cause, "repaired")
        self.assertEqual(e.brief, "mutool refused to add to a copy of "
                         "thesis.pdf")
        self.assertIn("a copy of thesis.pdf: \"Can't do incremental writes",
                      str(e))


# ---------------------------------------------------------- encrypted PDFs

class TestPasswords(unittest.TestCase):
    """The backend half of encryption support. Asking the user for the
    password is the viewer's job; this is the interface it calls."""

    USER = "s3cret"
    OWNER = "own3r"

    def setUp(self):
        self.plain = build_pdf("to-encrypt.pdf", (0, 0, 612, 792))
        self.enc = encrypt(self.plain, "encrypted.pdf", self.USER, self.OWNER)
        if not self.enc:
            self.skipTest("mutool could not build an encrypted fixture")

    def check_locked(self, backend, call):
        """No password at all is PasswordRequired; a wrong one is
        WrongPassword. Neither tool can tell us which: mutool prints `cannot
        authenticate password` and pdfinfo `Incorrect password` in both
        cases, so the distinction is drawn from whether we supplied one."""
        with self.assertRaises(PasswordRequired):
            call(backend, None)
        with self.assertRaises(WrongPassword):
            call(backend, "not-the-password")
        self.assertTrue(issubclass(WrongPassword, PasswordRequired))

    def geometry_call(self, backend, password):
        return backend.geometry(self.enc, password)

    def render_call(self, backend, password):
        return backend.render(self.enc, [1], 200, password=password)

    def text_call(self, backend, password):
        return backend.text(self.enc, [1], password=password)

    def test_geometry(self):
        for backend in BACKENDS:
            self.check_locked(backend, self.geometry_call)
            box = backend.geometry(self.enc, self.USER)[0]
            self.assertAlmostEqual(box.w_pt, 612.0, delta=BOX_TOL)

    def test_render(self):
        for backend in BACKENDS:
            self.check_locked(backend, self.render_call)
            got = backend.render(self.enc, [1], 200, password=self.USER)
            self.assertEqual(png_size(got[1])[0], 200, backend.name)

    def test_text(self):
        for backend in BACKENDS:
            self.check_locked(backend, self.text_call)
            got = backend.text(self.enc, [1], password=self.USER)
            self.assertIn("PdfPane", got[1], backend.name)

    def test_either_password_opens_the_document(self):
        """mutool's -p takes either; poppler keeps them apart -- measured,
        `pdfinfo -upw <owner>` is refused and `-opw <owner>` works -- so the
        one password we are given goes into both flags."""
        for backend in BACKENDS:
            for password in (self.USER, self.OWNER):
                boxes = backend.geometry(self.enc, password)
                self.assertEqual(len(boxes), 1,
                                 "%s rejected %r" % (backend.name, password))

    @needs_mupdf
    def test_the_javascript_paths_take_it_too(self):
        """geometry, outline, links and the tint renderer all go through
        `mutool run`, which does not have -p: the password is an argument to
        the script, and a wrong one has to be caught on stdout rather than
        stderr."""
        for call in (lambda pw: MUPDF.outline(self.enc, password=pw),
                     lambda pw: MUPDF.links(self.enc, password=pw),
                     lambda pw: MUPDF.render_tinted(self.enc, [1], 200,
                                                    0x202020, 0xdddddd,
                                                    password=pw)):
            with self.assertRaises(PasswordRequired):
                call(None)
            with self.assertRaises(WrongPassword):
                call("not-the-password")
            call(self.USER)             # and it must not raise
        got = MUPDF.render_tinted(self.enc, [1], 200, 0x202020, 0xdddddd,
                                  password=self.USER)
        self.assertEqual(png_size(got[1])[0], 200)

    @needs_mupdf
    def test_stext_takes_it(self):
        with self.assertRaises(PasswordRequired):
            MUPDF.stext(self.enc, [1])
        self.assertIn("PdfPane", MUPDF.stext(self.enc, [1],
                                             password=self.USER))

    def test_an_unencrypted_document_ignores_a_password(self):
        """The viewer will hold one for the tab and pass it on every call,
        including after a recompile that dropped the encryption."""
        for backend in BACKENDS:
            boxes = backend.geometry(self.plain, "irrelevant")
            self.assertEqual(len(boxes), 1, backend.name)
            got = backend.render(self.plain, [1], 100, password="irrelevant")
            self.assertIn(1, got, backend.name)


class ReloadedClassIdentity(unittest.TestCase):
    """Why an encrypted PDF opened without ever asking for a password.

    From the console, 2026-08-26:

        PdfPane: ... looks encrypted -- probing the renderer
        PdfPane: ...: the probe failed for another reason
                 (... is encrypted and needs a password); opening
                 without a password

    That message comes from `except Exception` in pdfpane._check_password,
    which sits AFTER `except PasswordRequired` -- and the exception it
    caught is a PasswordRequired, raised at renderer.py:705 with that exact
    wording. An exception got past a clause naming its own class, which
    happens for one reason: two class objects, one source.

    Sublime reloads plugin modules one at a time
    (sublime_plugin.reload_plugin -> importlib.reload, measured in
    Lib/python38/sublime_plugin.py on build 4200). importlib.reload
    re-executes the module in its EXISTING namespace, so:

      - `from .renderer import PasswordRequired` in another module keeps
        the class object it bound at ITS import, which is now the previous
        one;
      - a function defined before the reload still resolves globals through
        the module dict that reload has just refilled, so it raises the NEW
        class.

    Which is precisely a raise the other module cannot catch. It needs no
    editing to reach a user: Package Control replaces a package's files on
    upgrade and Sublime reloads them, in an order nobody controls, while a
    tab holds a live Viewer and a backend.

    The fix is to catch through the module -- `renderer.PasswordRequired` --
    because the module OBJECT survives reload and its attributes do not go
    stale. This test is the reproduction; test_wiring asserts the fix.
    """

    def _private_copy(self):
        """renderer.py loaded again under a private name, plus the callable
        that reloads it.

        Private so that reloading cannot disturb the copy the rest of the
        suite imported. The reload is `exec_module` on the module that is
        already there, which is what importlib.reload does once it has
        re-found the spec -- and re-finding it is the only part that needs
        the module to be on sys.path, which a private copy is not.
        """
        import importlib.util
        name = "renderer_reload_probe"
        path = os.path.join(CORE, "renderer.py")
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        self.addCleanup(sys.modules.pop, name, None)
        spec.loader.exec_module(module)
        return module, lambda: spec.loader.exec_module(module)

    def test_a_from_import_goes_stale_across_a_reload(self):
        module, reload_it = self._private_copy()
        stale = module.PasswordRequired          # what `from x import y` holds
        raise_for_stderr = module._raise_for_stderr
        reload_it()

        self.assertIsNot(stale, module.PasswordRequired,
                         "reload did not make a new class -- the whole "
                         "mechanism rests on it")

        # The pre-reload function raises the POST-reload class: it looks
        # PasswordRequired up in the module dict, and reload refilled it.
        try:
            raise_for_stderr("error: cannot authenticate password", "x.pdf")
        except stale:                            # `except PasswordRequired`
            self.fail("the stale class caught it; there would be no bug")
        except module.PasswordRequired as e:     # `except renderer.Password...`
            self.assertIn("needs a password", str(e))
        else:
            self.fail("nothing was raised")

    def test_wrong_password_stays_a_subclass_after_a_reload(self):
        """The prompt's "wrong password, try again" hangs on the subclass
        relation, which must survive the same reload."""
        module, reload_it = self._private_copy()
        reload_it()
        self.assertTrue(issubclass(module.WrongPassword,
                                   module.PasswordRequired))
        with self.assertRaises(module.PasswordRequired):
            module._raise_for_stderr("incorrect password", "x.pdf",
                                     password="nope")


class TestResumeShort(unittest.TestCase):
    """renderer._resume_short with a fake mutool that stops AT a bad page
    and hands over every page before it -- the rules, without a PDF. The
    timeout rule in particular has no fixture that could trigger it."""

    @staticmethod
    def count(out):
        return len(out.split(",")) if out else 0

    def fake(self, bad=()):
        calls = []

        def fetch(todo):
            calls.append(list(todo))
            got = []
            for page in todo:
                if page in bad:
                    break
                got.append(page)
            return ",".join(str(p) for p in got), ""
        return fetch, calls

    def test_a_clean_batch_is_one_call(self):
        fetch, calls = self.fake()
        parts, unreadable = renderer._resume_short(
            [1, 2, 3], fetch, self.count, lambda: None)
        self.assertEqual((calls, unreadable), ([[1, 2, 3]], []))

    def test_it_skips_the_page_it_stopped_at_and_resumes_after_it(self):
        fetch, calls = self.fake(bad={2})
        parts, unreadable = renderer._resume_short(
            [1, 2, 3, 4], fetch, self.count, lambda: None)
        self.assertEqual(unreadable, [2])
        self.assertEqual(calls, [[1, 2, 3, 4], [3, 4]])
        self.assertEqual([pages for pages, _ in parts], [[1], [3, 4]])

    def test_two_bad_pages_in_a_row(self):
        fetch, calls = self.fake(bad={2, 3})
        parts, unreadable = renderer._resume_short(
            [1, 2, 3, 4], fetch, self.count, lambda: None)
        self.assertEqual(unreadable, [2, 3])
        self.assertEqual([pages for pages, _ in parts], [[1], [], [4]])

    def test_a_call_that_ran_out_of_clock_is_not_resumed(self):
        """Every later page would time out the same way."""
        def fetch(todo):
            return "1", "TIMED OUT after 120 s"
        with self.assertRaises(renderer.RendererError):
            renderer._resume_short([1, 2, 3], fetch, self.count,
                                   lambda: None)

    def test_no_progress_asks_the_document_once(self):
        asked = []
        fetch, calls = self.fake(bad={1, 2})
        renderer._resume_short([1, 2, 3], fetch, self.count,
                               lambda: asked.append(True))
        self.assertEqual(asked, [True])

    def test_a_document_that_does_not_open_ends_it_at_once(self):
        fetch, calls = self.fake(bad={1, 2, 3})

        def opens():
            raise renderer.DamagedDocument("no objects found")
        with self.assertRaises(renderer.RendererError):
            renderer._resume_short([1, 2, 3], fetch, self.count, opens)
        self.assertEqual(len(calls), 1)


def json_objects(value):
    """How many JSON objects a decoded document holds: the number of times
    pdftext.load_json's hook must run on it."""
    if isinstance(value, dict):
        return 1 + sum(json_objects(v) for v in value.values())
    if isinstance(value, list):
        return sum(json_objects(v) for v in value)
    return 0


class TestTheCountHandsTheGilOver(unittest.TestCase):
    """stext's page count and the resumed join parse the whole stext.json
    too, so their decode runs pdftext._hand_over, which hands the GIL to
    the UI thread once per object: the join through pdftext.load_json, the
    count through pdftext._hollow since parse-stall's round 2 (T10 below)
    (pdftext's TestParsesHandTheGilOver has the parse's rows). Revert
    either decode to plain json.loads and its row sees 0 calls."""

    def calls(self, run):
        seen = []

        def hook(obj):
            seen.append(1)
            return obj
        with mock.patch.object(pdftext, "_hand_over", hook):
            run()
        return len(seen)

    @needs_mupdf
    def test_the_count_parses_through_load_json(self):
        out = MUPDF.stext(SLIDES, [1, 2, 3, 4], "json", page_count=4)
        objects = json_objects(json.loads(out))
        self.assertGreater(objects, 100)        # the instrument has a range
        self.assertEqual(
            self.calls(lambda: self.assertEqual(
                renderer._json_page_count(out), 4)), objects)

    @needs_mupdf
    def test_the_join_parses_through_load_json(self):
        out = MUPDF.stext(SLIDES, [1, 2, 3, 4], "json", page_count=4)
        objects = json_objects(json.loads(out))
        self.assertEqual(
            self.calls(lambda: renderer._join_json([([1, 2, 3, 4], out)], [])),
            objects)


class TestTheCountHollows(unittest.TestCase):
    """T10 (parse-stall round 2, design-2.md, section 3): the count decodes
    with pdftext._hollow, which keeps every object's keys but drops its
    values unless it holds "pages" -- the count reads only len() and
    .get("pages") -- so a chunk's ~52 k dicts die young instead of feeding
    the worker's full GC passes. Revert the count to load_json and _hollow
    is never called; a hook that keeps the values fails the hollowness.
    (Not gc.is_tracked: on 3.14 every dict is tracked.)"""

    @needs_mupdf
    def test_t10_every_page_is_hollow_and_keeps_its_keys(self):
        out = MUPDF.stext(SLIDES, [1, 2, 3, 4], "json", page_count=4)
        raw = json.loads(out)
        doc = json.loads(out, object_hook=pdftext._hollow)
        self.assertEqual(len(doc["pages"]), 4)
        for raw_page, page in zip(raw["pages"], doc["pages"]):
            self.assertTrue(raw_page.get("blocks"))  # there was something
            self.assertEqual(list(page), list(raw_page))
            self.assertTrue(all(v is None for v in page.values()), page)

    @needs_mupdf
    def test_t10_the_count_decodes_with_hollow(self):
        out = MUPDF.stext(SLIDES, [1, 2, 3, 4], "json", page_count=4)
        objects = json_objects(json.loads(out))
        real = pdftext._hollow
        seen = []

        def hook(obj):
            seen.append(1)
            return real(obj)
        with mock.patch.object(pdftext, "_hollow", hook):
            self.assertEqual(renderer._json_page_count(out), 4)
        self.assertEqual(len(seen), objects)


# ------------------------------------------------ why a page did not come back

import absurd_width

_REFUSAL_SURE, _REFUSAL_WHY = absurd_width.refusal_guaranteed(
    MUPDF.mode if MUPDF else "native")


class TestFailureReason(unittest.TestCase):
    """renderer.failure_reason, and render() carrying it out of the single-
    page fallback, where a page that fails is the only place its tool's
    stderr is still in hand."""

    def test_mutool_s_reason_is_the_line_before_its_generic_one(self):
        err = ("warning: ICC support is not available\n"
               "error: too many separations\n"
               "error: cannot draw 'tests/fixtures/verify.pdf'\n")
        self.assertEqual(renderer.failure_reason(1, err),
                         "too many separations")

    def test_a_timeout_reads_as_a_timeout(self):
        self.assertEqual(renderer.failure_reason(
            -1, "TIMED OUT after 120s: mutool"), "timed out after 120s")
        self.assertEqual(renderer.failure_reason(
            -1, "TIMED OUT after 0.5s: wsl.exe"), "timed out after 0.5s")

    def test_warnings_alone_are_no_reason(self):
        self.assertIsNone(renderer.failure_reason(
            0, "warning: ICC support is not available\n"))
        self.assertIsNone(renderer.failure_reason(0, ""))
        self.assertIsNone(renderer.failure_reason(0, None))
        self.assertIsNone(renderer.failure_reason(
            0, "Syntax Warning (1234): something odd\n"))

    def test_poppler_s_error_is_kept_as_it_wrote_it(self):
        err = ("Syntax Warning (12): odd\n"
               "I/O Error: Couldn't open file 'x.pdf': No such file.\n")
        self.assertEqual(renderer.failure_reason(1, err),
                         "I/O Error: Couldn't open file 'x.pdf': No such file.")

    def test_several_lines_are_said_once_each(self):
        err = "error: bad a\nerror: bad b\nerror: bad a\n"
        self.assertEqual(renderer.failure_reason(1, err), "bad a | bad b")

    def test_a_reason_s_lines_are_not_joined_like_page_groups(self):
        """"; " separates page groups in the console line, so one reason
        of several lines must not use it."""
        self.assertNotIn("; ", renderer.failure_reason(
            1, "error: bad a\nerror: bad b\n"))

    def test_a_silent_death_is_described_by_how_it_ended(self):
        self.assertEqual(renderer.failure_reason(-11, ""),
                         "killed by signal 11")
        self.assertEqual(renderer.failure_reason(3, "warning: x\n"),
                         "exited with status 3")

    def test_a_death_is_said_first_whatever_else_was_said(self):
        """An OOM-killed pdftoppm on a messy page must not read as the
        syntax error it printed on the way: the kill comes first, where the
        console's 100-character cut cannot reach it."""
        long_line = "Syntax Error (1234): Illegal character " + "x" * 300
        got = renderer.failure_reason(-9, long_line + "\n")
        self.assertTrue(got.startswith("killed by signal 9 | Syntax Error"),
                        got)
        # 128 + N is a signal death through a shell or wsl.exe; a Windows
        # crash is 0xC0000005 and kin. Both come first too.
        self.assertEqual(renderer.failure_reason(137, "error: bad a\n"),
                         "exited with status 137 | bad a")
        self.assertEqual(renderer.failure_reason(3221225477, "error: a\n"),
                         "ended with status 0xC0000005, a crash | a")

    # -- winstatus (a): a native Windows exit status in hex, as the probes
    # say it (_status_said), never the decimal 3221225477.

    def test_ws_a_a_native_windows_status_reads_in_hex(self):
        """WS-a: a native run ending with an NTSTATUS error (bit 28 clear)
        is "ended with status 0x…, <name>", the name as the probes give it,
        bare for an unnamed one; first, before any line. Reverts: run_ending
        without its status branch (the decimal); the hex not 0x%08X."""
        for rc, said in ((0xC0000005, "0xC0000005, a crash"),
                         (0xC0000135, "0xC0000135, a missing DLL"),
                         (0xC0000409, "0xC0000409, a crash"),
                         (0xC000007B, "0xC000007B"),
                         (0xC0000000, "0xC0000000"),
                         (0xE0434352, "0xE0434352")):
            with self.subTest(rc=hex(rc)):
                want = "ended with status " + said
                self.assertEqual(renderer.run_ending(rc, ""), want)
                self.assertEqual(renderer.run_ending(rc, "error: a\n"), want)
                self.assertEqual(renderer.failure_reason(rc, ""), want)
                self.assertEqual(renderer.failure_reason(rc, None), want)
                self.assertEqual(
                    renderer.failure_reason(rc, "warning: x\nerror: a\n"
                                            "error: b\n"),
                    want + " | a | b")
                self.assertEqual(renderer.status_ending(rc), want)

    def test_ws_a_every_other_ending_is_unchanged(self):
        """WS-a's other side, byte for byte as before: signals, statuses 1,
        3, 255, a status with bit 28 set (a program's own exit(-n)) and one
        past the range, a timeout, a launch failure, a clean exit; and
        through wsl.exe a Windows status is wsl.exe's own, in decimal
        (X-WSL-STATUS). Revert: the status branch without its `not wsl`
        gate (the wsl rows red)."""
        for rc, want in ((-9, "killed by signal 9"),
                         (-11, "killed by signal 11"),
                         (1, "exited with status 1"),
                         (3, "exited with status 3"),
                         (255, "exited with status 255"),
                         (0xD0000001, "exited with status 3489660929"),
                         (0xFFFFFFFF, "exited with status 4294967295"),
                         (0xBFFFFFFF, "exited with status 3221225471"),
                         (0x100000005, "exited with status 4294967301"),
                         (0, None)):
            with self.subTest(rc=rc):
                self.assertEqual(renderer.run_ending(rc, ""), want)
                self.assertEqual(renderer.failure_reason(rc, ""), want)
        self.assertEqual(renderer.failure_reason(1, "error: bad a\n"),
                         "bad a")
        self.assertEqual(renderer.failure_reason(255, "error: bad a\n"),
                         "exited with status 255 | bad a")
        self.assertEqual(renderer.run_ending(-1, "TIMED OUT after 120s: m"),
                         "timed out after 120s")
        err = "FileNotFoundError: [Errno 2] No such file or directory: 'x'"
        self.assertEqual(renderer.run_ending(-1, err), err)
        for rc in (0xC0000005, 0xC0000135, 0xC000007B):
            with self.subTest(wsl=hex(rc)):
                self.assertEqual(renderer.run_ending(rc, "", wsl=True),
                                 "exited with status %d" % rc)
                self.assertEqual(renderer.failure_reason(rc, "", wsl=True),
                                 "exited with status %d" % rc)
                self.assertEqual(
                    renderer.failure_reason(rc, "error: a\n", wsl=True),
                    "a (exit %d)" % rc)

    def test_ws_a_the_routes_built_from_it_say_it_too(self):
        """WS-a's routes: a native render's page reason, a native tint
        page the script never named, and a print's write failure
        (PRINT_WRITE) all carry the hex words; the same render through
        wsl.exe keeps the decimal. Revert: run_ending without its status
        branch."""
        want = "ended with status 0xC0000005, a crash"
        native = MuPdfBackend({"mutool": renderer.ToolSpec(
            "mutool", ["mutool"], "native", "mutool 1.23")})
        self._faking_run_bytes([(0xC0000005, b"", "")])
        got = native.render(SLIDES, [2], 200, page_count=4)
        self.assertEqual(got.reasons, {2: want})
        wsl_mupdf = MuPdfBackend({"mutool": renderer.ToolSpec(
            "mutool", ["mutool"], "wsl", "mutool 1.23")})
        wsl_mupdf.path = lambda p: p
        got = wsl_mupdf.render(SLIDES, [2], 200, page_count=4)
        self.assertEqual(got.reasons, {2: "exited with status 3221225477"})
        native._run_js = lambda *a, **kw: (0xC0000135, "", "")
        got = native.render_tinted(SLIDES, [1], 120, 0, 0, page_count=4)
        self.assertEqual(got.reasons,
                         {1: "ended with status 0xC0000135, a missing DLL"})

        class Runner:
            def run(self, argv, timeout=None):
                return 0xC0000005, "", "error: cannot write 'x.pnm'\n"
        with self.assertRaises(renderer.PrintFailed) as caught:
            renderer._print_run(Runner(), ["mutool"], 10, False)
        self.assertEqual(caught.exception.words, renderer.PRINT_WRITE)
        self.assertEqual(caught.exception.detail,
                         want + " | cannot write 'x.pnm'")
        with self.assertRaises(renderer.PrintFailed) as caught:
            renderer._print_run(Runner(), ["mutool"], 10, True)
        self.assertEqual(caught.exception.detail,
                         "cannot write 'x.pnm' (exit 3221225477)")

    def test_a_deliberate_exit_lets_its_line_speak(self):
        """mutool exits 1 for every page it refuses; the status says
        nothing the line does not."""
        self.assertEqual(renderer.failure_reason(1, "error: bad a\n"),
                         "bad a")
        self.assertEqual(renderer.failure_reason(127, "error: bad a\n"),
                         "bad a")

    # -- through wsl.exe, whose status is not a signal's. Measured with
    # PowerShell's $LASTEXITCODE: `kill -9 $$` comes back as 9, -15 as 15,
    # and only a core-dumping signal as 128 + N (SEGV 139).

    def test_through_wsl_a_kill_shows_beside_the_line_it_interrupted(self):
        """An OOM kill (9) or a SIGTERM (15) must not pass for the line the
        tool printed on its way out."""
        for rc in (9, 15):
            self.assertEqual(
                renderer.failure_reason(rc, "Syntax Error: bad\n", wsl=True,
                                        refusals=(1, 2, 3, 99)),
                "Syntax Error: bad (exit %d)" % rc)
            self.assertEqual(
                renderer.failure_reason(rc, "error: too many separations\n"
                                        "error: cannot draw 'x.pdf'\n",
                                        wsl=True),
                "too many separations (exit %d)" % rc)

    def test_through_wsl_a_silent_kill_is_a_status_not_a_signal(self):
        for rc in (9, 15, 139):
            self.assertEqual(renderer.failure_reason(rc, "", wsl=True),
                             "exited with status %d" % rc)
            self.assertEqual(renderer.run_ending(rc, "", wsl=True),
                             "exited with status %d" % rc)
        # Windows hands back an unsigned status, so a negative one cannot
        # come through wsl.exe -- but if it ever did, it is not a signal.
        self.assertEqual(renderer.run_ending(-9, "", wsl=True),
                         "exited with status -9")

    def test_through_wsl_the_tool_s_own_refusal_adds_nothing(self):
        self.assertEqual(renderer.failure_reason(
            1, "error: too many separations\n", wsl=True), "too many separations")
        for rc in (1, 2, 3, 99):
            self.assertEqual(renderer.failure_reason(
                rc, "I/O Error: Couldn't open file 'x.pdf'\n", wsl=True,
                refusals=(1, 2, 3, 99)), "I/O Error: Couldn't open file 'x.pdf'")

    def test_through_wsl_a_core_dump_is_a_status_beside_the_line(self):
        """139 is SIGSEGV dumping core -- but through wsl.exe it is only a
        number, said after the line rather than before it as a signal."""
        self.assertEqual(renderer.failure_reason(
            139, "Syntax Error: bad\n", wsl=True, refusals=(1, 2, 3, 99)),
            "Syntax Error: bad (exit 139)")

    def test_natively_the_signal_naming_is_unchanged(self):
        self.assertEqual(renderer.failure_reason(-9, "Syntax Error: bad\n"),
                         "killed by signal 9 | Syntax Error: bad")
        self.assertEqual(renderer.failure_reason(1, "error: bad\n"), "bad")
        self.assertEqual(renderer.failure_reason(9, "error: bad\n"), "bad")

    def test_the_backend_says_which_route_it_took(self):
        """render() passes its own route and refusals, so a WSL-routed
        mutool's kill shows; the fake run stands in for wsl.exe."""
        self._faking_run_bytes([(9, b"", "error: too many separations\n")])
        wsl_mupdf = MuPdfBackend({"mutool": renderer.ToolSpec(
            "mutool", ["mutool"], "wsl", "mutool 1.23")})
        wsl_mupdf.path = lambda p: p
        got = wsl_mupdf.render(SLIDES, [2], 200, page_count=4)
        self.assertEqual(got.reasons, {2: "too many separations (exit 9)"})
        # mutool's own refusal status, 1, is the line's and adds nothing.
        self._faking_run_bytes([(1, b"", "error: too many separations\n")])
        got = wsl_mupdf.render(SLIDES, [2], 200, page_count=4)
        self.assertEqual(got.reasons, {2: "too many separations"})
        native = MuPdfBackend({"mutool": renderer.ToolSpec(
            "mutool", ["mutool"], "native", "mutool 1.23")})
        got = native.render(SLIDES, [2], 200, page_count=4)
        self.assertEqual(got.reasons, {2: "too many separations"})

    def test_poppler_through_wsl_knows_its_own_statuses(self):
        """pdftoppm's documented 1, 2, 3 and 99 are its verdicts; a 9 is
        not one of them."""
        wsl_poppler = PopplerBackend({"pdftoppm": renderer.ToolSpec(
            "pdftoppm", ["pdftoppm"], "wsl", "pdftoppm 24")})
        wsl_poppler.path = lambda p: p
        for rc, want in ((99, "Syntax Error: bad"),
                         (9, "Syntax Error: bad (exit 9)")):
            self._faking_run_bytes([(rc, b"", "Syntax Error: bad\n")])
            got = wsl_poppler.render(SLIDES, [1], 200, page_count=4,
                                     max_pixels=0)
            self.assertEqual(got.reasons, {1: want}, rc)

    def test_the_tint_path_takes_its_route_too(self):
        """A page the script never mentioned gets the run's ending -- never
        a signal's name through wsl.exe."""
        wsl_mupdf = MuPdfBackend({"mutool": renderer.ToolSpec(
            "mutool", ["mutool"], "wsl", "mutool 1.23")})
        wsl_mupdf.path = lambda p: p
        wsl_mupdf._run_js = lambda *a, **kw: (-9, "", "")
        got = wsl_mupdf.render_tinted(SLIDES, [1], 120, 0, 0, page_count=4)
        self.assertEqual(got.reasons, {1: "exited with status -9"})

    def test_a_tool_that_never_started_is_not_a_signal(self):
        """run_bytes reports an OSError as rc -1 -- which is not SIGHUP."""
        err = "FileNotFoundError: [Errno 2] No such file or directory: 'x'"
        self.assertEqual(renderer.failure_reason(-1, err), err)
        self.assertEqual(renderer.run_ending(-1, err), err)

    def _faking_run_bytes(self, answers):
        """Replace run_bytes for the rest of the test with one that hands
        out `answers` in turn and repeats the last."""
        real = renderer.run_bytes
        calls = []

        def fake(argv, timeout=120):
            calls.append(argv)
            return answers[min(len(calls), len(answers)) - 1]

        renderer.run_bytes = fake
        self.addCleanup(setattr, renderer, "run_bytes", real)
        return calls

    @needs_mupdf
    def test_a_page_that_times_out_alone_says_so(self):
        """The batch came back short without timing out, so render falls
        back to one call per page -- and that call runs out of clock."""
        calls = self._faking_run_bytes([
            (1, b"", "error: something else\n"),
            (-1, b"", "TIMED OUT after 120s: mutool")])
        got = MUPDF.render(SLIDES, [2], 200, page_count=4)
        self.assertEqual(len(calls), 2)
        self.assertEqual(dict(got), {})
        self.assertEqual(got.reasons, {2: "timed out after 120s"})

    @needs_poppler
    def test_poppler_s_fallback_carries_its_reasons_out(self):
        """PopplerBackend.render gathers its runs into one answer; the
        reasons of every run's fallback have to survive that."""
        self._faking_run_bytes([(1, b"", "Syntax Error: bad page\n")])
        got = POPPLER.render(SLIDES, [1, 2, 4], 200, page_count=4,
                             max_pixels=0)
        self.assertEqual(dict(got), {})
        self.assertEqual(got.reasons, {1: "Syntax Error: bad page",
                                       2: "Syntax Error: bad page",
                                       4: "Syntax Error: bad page"})

    # -- the tinted path: the script says why on stdout, "E <page> <error>"

    @needs_mupdf
    @unittest.skipUnless(_REFUSAL_SURE, _REFUSAL_WHY)
    def test_the_tint_script_s_own_error_is_the_reason(self):
        """A real failure of the JS path, from real mutool (absurd_width.py
        says what and where): its E line, with its stack trace and the
        "Error: " prefix left behind."""
        got = MUPDF.render_tinted(SLIDES, [1], absurd_width.ABSURD_WIDTH,
                                  0xd8dee9, 0x303841, page_count=4,
                                  max_pixels=0)
        self.assertEqual(dict(got), {})
        reason = got.reasons.get(1, "")
        self.assertRegex(reason, absurd_width.MALLOC_REFUSED)
        self.assertFalse(reason.startswith("Error"), reason)
        self.assertNotIn("\tat ", reason)

    def test_the_absurd_width_runs_only_where_refusal_is_sure(self):
        """Never on a Mac, never where overcommit promises everything, never
        where the setting cannot be read, never through wsl.exe (the WSL
        kernel allocates, under the distro's overcommit); on Windows with a
        native mutool, always."""
        import builtins
        real_open, real_platform = builtins.open, absurd_width.sys.platform
        self.addCleanup(setattr, absurd_width.sys, "platform", real_platform)
        self.addCleanup(setattr, builtins, "open", real_open)

        def reading(mode):
            def fake_open(path, *a, **kw):
                if path == "/proc/sys/vm/overcommit_memory":
                    if mode is None:
                        raise OSError("no /proc here")
                    return io.StringIO(mode + "\n")
                return real_open(path, *a, **kw)
            return fake_open

        for platform, mode, route, sure in (
                ("linux", "0", "native", True),
                ("linux", "2", "native", True),
                ("linux", "1", "native", False),
                ("linux", None, "native", False),
                ("darwin", "0", "native", False),
                ("freebsd14", "0", "native", False),
                ("win32", None, "native", True),
                ("win32", None, "wsl", False),
                ("linux", "0", "wsl", False)):
            absurd_width.sys.platform = platform
            builtins.open = reading(mode)
            got, why = absurd_width.refusal_guaranteed(route)
            builtins.open = real_open
            self.assertEqual(got, sure, (platform, mode, route, why))
            self.assertEqual(bool(why), not sure, (platform, mode, route))

    def test_either_malloc_wording_is_recognised(self):
        for said in ("malloc of 6750000000000 bytes failed",
                     "malloc (6750000000000 bytes) failed"):
            self.assertRegex(said, absurd_width.MALLOC_REFUSED)
        self.assertNotRegex("too many separations",
                            absurd_width.MALLOC_REFUSED)

    def _faking_run_js(self, answer):
        """Replace MUPDF._run_js for the rest of the test with one that
        always answers `answer`, (rc, stdout, stderr)."""
        if "_run_js" not in vars(MUPDF):                # once per test
            self.addCleanup(delattr, MUPDF, "_run_js")  # back to the method
        MUPDF._run_js = lambda *a, **kw: answer

    @needs_mupdf
    def test_each_tint_error_names_its_own_page(self):
        """The first line of what was thrown, per page; a named error class
        keeps its name, a plain Error loses the prefix as mutool's "error: "
        does; a page the script said nothing about has no reason when the
        run itself ended well -- stderr is not pinned on it."""
        self._faking_run_js((
            0,
            "E 1 Error: cannot open file 'p1.png': No such file\n"
            "\tat Pixmap.saveAsPNG (native)\n"
            "\tat /tmp/pdfpane-x.js:74\n"
            "E 2 TypeError: page.getBounds is not a function\n"
            "\tat /tmp/pdfpane-x.js:12\n",
            "error: something about another page\n"))
        got = MUPDF.render_tinted(SLIDES, [1, 2, 3], 120, 0, 0,
                                  page_count=4)
        self.assertEqual(dict(got), {})
        self.assertEqual(got.reasons, {
            1: "cannot open file 'p1.png': No such file",
            2: "TypeError: page.getBounds is not a function"})

    @needs_mupdf
    def test_a_tint_run_that_times_out_says_so_for_every_page(self):
        self._faking_run_js((-1, "", "TIMED OUT after 120s: mutool"))
        got = MUPDF.render_tinted(SLIDES, [1, 2], 120, 0, 0, page_count=4)
        self.assertEqual(got.reasons, {1: "timed out after 120s",
                                       2: "timed out after 120s"})

    @needs_mupdf
    def test_a_tint_run_that_dies_blames_only_the_pages_it_left_unsaid(self):
        self._faking_run_js((-11, "E 1 Error: bad page\n", ""))
        got = MUPDF.render_tinted(SLIDES, [1, 2], 120, 0, 0, page_count=4)
        self.assertEqual(got.reasons, {1: "bad page",
                                       2: "killed by signal 11"})

    @needs_mupdf
    def test_a_dying_tint_run_pins_no_stderr_on_a_page_it_left_unsaid(self):
        """Its stderr may be about any page -- here page 1's -- so page 2
        gets how the run ended and nothing else, whether it was killed or
        exited."""
        for rc, ending in ((-9, "killed by signal 9"),
                           (1, "exited with status 1")):
            self._faking_run_js((rc, "E 1 Error: bad page\n",
                                 "error: about page 1\n"))
            got = MUPDF.render_tinted(SLIDES, [1, 2], 120, 0, 0,
                                      page_count=4)
            self.assertEqual(got.reasons, {1: "bad page", 2: ending}, rc)


# ------------------------------------------------------ the verify fixture

VERIFY = os.path.join(FIXTURES, "verify.pdf")


def verify_manifest():
    """verify.json. build-verify-fixture.py reads it back out of verify.pdf
    rather than writing it from the source, so it is the document's own
    account of itself: a case that moves page moves here too."""
    with open(os.path.join(FIXTURES, "verify.json"), encoding="utf-8") as f:
        return json.load(f)


class TestVerifyFixture(unittest.TestCase):
    """verify.pdf, and the one page in it that mutool cannot draw.

    That page declares 65 /Separation colour spaces. MuPDF keeps 64 per
    page and `mutool draw` counts them before drawing anything, so it
    refuses the page -- "too many separations" -- in every output format,
    while the document opens with the right page count and the pages on
    either side draw. It is the only way found to get that: fifteen kinds of
    damage were tried first and mutool drew a page for every one.
    """

    @classmethod
    def setUpClass(cls):
        cls.manifest = verify_manifest()
        cls.pages = cls.manifest["pages"]
        cls.failed = cls.manifest["failed_page"]

    def batch(self):
        """Two pages before the failed one and one after it, so the page
        the batch loses -- and the fallback has to win back -- is there."""
        return [self.failed - 2, self.failed - 1, self.failed,
                self.failed + 1]

    def test_the_manifest_has_what_these_tests_rely_on(self):
        self.assertTrue(os.path.isfile(VERIFY))
        self.assertGreater(self.pages, self.manifest["index_chunk"],
                           "the text index reads 64 pages at a time, and "
                           "the fixture has to span two chunks")
        self.assertTrue(1 < self.failed < self.pages,
                        "the failed page needs a drawable page on each side")

    def check_page_count(self, backend):
        self.assertEqual(len(backend.geometry(VERIFY)), self.pages,
                         backend.name)

    @needs_mupdf
    def test_it_opens_with_the_manifest_page_count_mupdf(self):
        self.check_page_count(MUPDF)

    @needs_poppler
    def test_it_opens_with_the_manifest_page_count_poppler(self):
        self.check_page_count(POPPLER)

    @needs_mupdf
    def test_mutool_really_abandons_the_batch_at_the_failed_page(self):
        """Pin the premise. One `mutool draw` over the batch stops at the
        failed page, so the page after it never arrives -- without this,
        the test below would pass just as well if nothing failed at all."""
        rc, out, err = run_bytes(MUPDF._draw_argv(
            VERIFY, page_spec(self.batch()), 200, False, None,
            MAX_RASTER_PIXELS))
        self.assertEqual(len(split_pngs(out)), 2, err)
        self.assertIn("too many separations", err)

    @needs_mupdf
    def test_a_batch_over_the_failed_page_returns_every_other_page(self):
        """The single-page fallback, headless for the first time: the batch
        comes back short, render retries one page at a time and keeps what
        works -- every requested page except the one mutool refuses, each
        under its own number."""
        got = MUPDF.render(VERIFY, self.batch(), 200, page_count=self.pages)
        self.assertEqual(sorted(got),
                         [p for p in self.batch() if p != self.failed])
        after = self.failed + 1
        alone = MUPDF.render(VERIFY, [after], 200, page_count=self.pages)
        self.assertEqual(got[after], alone[after],
                         "the page after the failed one came back as some "
                         "other page's image")

    @needs_mupdf
    def test_the_refused_page_comes_back_with_mutool_s_reason(self):
        """What the console says about the page: mutool's own words, with
        its ICC warning, its "error: " prefix and its closing "cannot draw
        'verify.pdf'" left out -- and only for the page that failed."""
        got = MUPDF.render(VERIFY, self.batch(), 200, page_count=self.pages)
        self.assertEqual(got.reasons, {self.failed: "too many separations"})

    @needs_mupdf
    def test_the_tinted_renderer_draws_the_page_mutool_draw_refuses(self):
        """The other half of the same finding. render_tinted rasterises
        through the JS toPixmap, which never counts separations, so this
        page draws in scheme-matched dark mode and fails in plain mode.
        Whether a page has "failed" depends on which mode asked."""
        got = MUPDF.render_tinted(VERIFY, [self.failed], 120, 0xd8dee9,
                                  0x303841, page_count=self.pages)
        self.assertIn(self.failed, got)

    @needs_mupdf
    def test_structured_text_resumes_after_the_failed_page_json(self):
        """What the index reads. mutool stops AT the page it cannot handle
        and hands over every page before it, so the first page missing is
        the unreadable one: stext leaves it empty and marked in its own
        slot, and resumes after it. Until 2026-09-11 this test pinned the
        defect instead -- the chunk came back short, the index called that
        a failure, and search was off for the whole of verify.pdf."""
        first = self.manifest["index_chunk"] + 1
        chunk = list(range(first, self.pages + 1))
        pages = pdftext.parse_json(
            MUPDF.stext(VERIFY, chunk, "json", page_count=self.pages))
        self.assertEqual(len(pages), len(chunk))
        failed = pages[self.failed - first]
        self.assertTrue(failed.unreadable)
        self.assertEqual(failed.lines, [])
        after = pages[self.failed + 1 - first]
        self.assertFalse(after.unreadable)
        self.assertTrue(after.lines, "the page after the failed one")
        self.assertEqual(sum(1 for p in pages if p.unreadable), 1)

    @needs_mupdf
    def test_structured_text_resumes_after_the_failed_page_xml(self):
        """What a search's hits and Copy read -- and the page numbers have
        to pair with the parsed pages, or _read_hits refuses the batch."""
        raw = MUPDF.stext(VERIFY, self.batch(), "xml", page_count=self.pages)
        pages = pdftext.parse_xml(raw)
        self.assertEqual(pdftext.page_numbers(raw), self.batch())
        self.assertEqual([p.unreadable for p in pages],
                         [n == self.failed for n in self.batch()])
        alone = pdftext.parse_xml(MUPDF.stext(
            VERIFY, [self.failed + 1], "xml", page_count=self.pages))[0]
        self.assertEqual([l.text for l in pages[-1].lines],
                         [l.text for l in alone.lines])

    @needs_mupdf
    def test_a_file_name_holding_page_is_not_a_page(self):
        """mutool writes the path it was given into the XML unescaped. A
        name holding "<page" was counted as a page, so the batch around the
        failed page lost the page after it and named the wrong one
        unreadable, and _join_xml cut the name in as a page of its own."""
        tmp = tempfile.mkdtemp(prefix="pdfpane-test-")
        self.addCleanup(shutil.rmtree, tmp, True)
        path = os.path.join(tmp, 'x<page id="page9">.pdf')
        try:
            shutil.copyfile(VERIFY, path)
        except OSError:
            self.skipTest("this file system refuses < and \" in a name")
        raw = MUPDF.stext(path, self.batch(), "xml", page_count=self.pages)
        self.assertEqual(pdftext.page_numbers(raw), self.batch())
        self.assertEqual([p.unreadable for p in pdftext.parse_xml(raw)],
                         [n == self.failed for n in self.batch()])

    @needs_mupdf
    def test_plain_text_resumes_after_the_failed_page(self):
        """Extract text and "All text on this page". The page after the
        failed one used to be lost; it now reads as it does alone."""
        got = MUPDF.text(VERIFY, self.batch(), page_count=self.pages)
        self.assertEqual(sorted(got), self.batch())
        self.assertEqual(got[self.failed], "")
        after = self.failed + 1
        alone = MUPDF.text(VERIFY, [after], page_count=self.pages)[after]
        self.assertTrue(alone.strip())
        # Exactly as inside one uninterrupted call, where every page after
        # the first starts with the newline that followed its form feed --
        # so a page reads the same whether or not a bad page came first.
        self.assertEqual(got[after], "\n" + alone)

    @needs_mupdf
    def test_a_batch_that_starts_at_the_failed_page(self):
        """Nothing at all comes back for it -- plain text writes nothing
        before a page -- which is exactly what a whole call failing looks
        like. The document is asked whether it opens; it does, so only the
        page is lost."""
        batch = [self.failed, self.failed + 1]
        for form, parse in (("json", pdftext.parse_json),
                            ("xml", pdftext.parse_xml)):
            pages = parse(MUPDF.stext(VERIFY, batch, form,
                                      page_count=self.pages))
            self.assertEqual([p.unreadable for p in pages], [True, False],
                             form)
            self.assertTrue(pages[1].lines, form)
        got = MUPDF.text(VERIFY, batch, page_count=self.pages)
        self.assertEqual(got[self.failed], "")
        self.assertTrue(got[self.failed + 1].strip())

    @needs_mupdf
    def test_a_document_that_does_not_open_still_fails_as_a_whole(self):
        """The robustness half: a broken DOCUMENT must not be mistaken for
        a run of broken pages -- that would be a call per page, each one
        called unreadable for a reason that has nothing to do with it."""
        junk = os.path.join(tempfile.mkdtemp(prefix="pdfpane-test-"),
                            "junk.pdf")
        try:
            with open(junk, "wb") as f:
                f.write(b"this is not a PDF at all\n" * 20)
            with self.assertRaises(renderer.RendererError):
                MUPDF.text(junk, [1, 2, 3], page_count=3)
            with self.assertRaises(renderer.RendererError):
                MUPDF.stext(junk, [1, 2, 3], "json", page_count=3)
        finally:
            shutil.rmtree(os.path.dirname(junk), ignore_errors=True)

    @needs_mupdf
    def test_a_range_without_a_failed_page_is_passed_through_untouched(self):
        """The ordinary case pays nothing: one call, and its output exactly
        as mutool wrote it, with no re-serialising."""
        spec = "1-%d" % (self.failed - 1)
        for form, fmt in (("json", "stext.json"), ("xml", "stext")):
            raw = subprocess.run(
                ["mutool", "draw", "-o", "-", "-F", fmt, VERIFY, spec],
                capture_output=True).stdout.decode("utf-8")
            got = MUPDF.stext(VERIFY, range(1, self.failed), form,
                              page_count=self.pages)
            self.assertEqual(got, raw, form)


class TestOneRunFlush(unittest.TestCase):
    """The flush's one mutool run (design 14.23.15.3, 14.23.17.18 A; step
    12a): removals, edits and additions, each removal or edit by its object
    number on its page and validated against the record it was made
    against, one incremental save, and the saved file read afresh by the
    same readMark. And one parser for every script's output (M12)."""

    WRITABLE = ("slides.pdf", "inherited-box.pdf", "outline.pdf",
                "photograph.pdf", "rotated-and-large.pdf", "scanned.pdf",
                "verify.pdf", "synctex/main.pdf", "synctex/cropped.pdf",
                "synctex/rotated.pdf", "print/annot-flags.pdf",
                "print/fid.pdf", "print/links.pdf", "print/links-f4.pdf",
                "print/userunit.pdf")

    def copy(self, name="slides.pdf"):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        dst = os.path.join(tmp, os.path.basename(name))
        shutil.copy(os.path.join(FIXTURES, name), dst)
        return dst

    def sha(self, pdf):
        import hashlib
        with open(pdf, "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()

    @staticmethod
    def note(page, y, text, colour=(1.0, 1.0, 0.0)):
        return PageAnnotation(page, "Text", [(100.0, y, 118.0, y + 18.0)],
                              text, colour)

    def read(self, pdf):
        return [(a.page, a.kind, a.contents, len(a.rects))
                for a in MUPDF.annotations(pdf)]

    def notes_of(self, pdf, text):
        return [a for a in MUPDF.annotations(pdf) if a.contents == text]

    @needs_mupdf
    def test_one_run_equals_three_on_the_fixtures(self):
        """A18: the merged script's result against the three runs', by
        annotation and contents: a removal, an edit and an addition."""
        for name in self.WRITABLE:
            with self.subTest(name):
                one, three = self.copy(name), self.copy(name)
                for pdf in (one, three):
                    MUPDF.write_annotations(pdf, [
                        self.note(0, 100.0, "to remove"),
                        self.note(0, 200.0, "to edit")])
                gone, edited = (self.notes_of(one, "to remove")[0],
                                self.notes_of(one, "to edit")[0])
                MUPDF.apply_annotations(
                    one, removals=[(gone, gone.contents)],
                    edits=[(edited, "edited", edited.contents)],
                    additions=[self.note(0, 300.0, "added")])
                gone, edited = (self.notes_of(three, "to remove")[0],
                                self.notes_of(three, "to edit")[0])
                MUPDF.delete_annotations(three, [gone])
                MUPDF.update_annotations(
                    three, [(self.notes_of(three, "to edit")[0], "edited")])
                MUPDF.write_annotations(three, [self.note(0, 300.0, "added")])
                self.assertEqual(sorted(self.read(one)),
                                 sorted(self.read(three)))
                self.assertTrue({"edited", "added"} <= {
                    a.contents for a in MUPDF.annotations(one)})

    @needs_mupdf
    def test_a_raise_inside_the_run_writes_nothing(self):
        """All or nothing: a removal before an addition that raises -- the
        sha unchanged, no SAVED, an error."""
        pdf = self.copy()
        MUPDF.write_annotations(pdf, [self.note(0, 100.0, "stays")])
        before = self.sha(pdf)
        stays = self.notes_of(pdf, "stays")[0]
        with self.assertRaises(RendererError):
            MUPDF.apply_annotations(
                pdf, removals=[(stays, stays.contents)],
                additions=[PageAnnotation(0, "NoSuchKind",
                                          [(1.0, 1.0, 9.0, 9.0)], "")])
        self.assertEqual(self.sha(pdf), before)

    @needs_mupdf
    def test_a_hybrid_reference_pdf_keeps_its_edited_note(self):
        """slides.pdf (Word's /XRefStm): an edit alone in the run keeps
        every note (R9b, saveIncremental)."""
        pdf = self.copy("slides.pdf")
        MUPDF.write_annotations(pdf, [self.note(0, 100.0, "first"),
                                      self.note(0, 200.0, "second")])
        second = self.notes_of(pdf, "second")[0]
        MUPDF.apply_annotations(pdf, edits=[(second, "second, edited",
                                             second.contents)])
        self.assertEqual(sorted(a.contents for a in MUPDF.annotations(pdf)
                                if a.kind == "Text"),
                         ["first", "second, edited"])

    @needs_mupdf
    def test_a_removal_of_b_never_deletes_a(self):
        """A29, round 1's measured bug: a two-line highlight A whose first
        line is B's one line. Master's key deleted A; the number deletes
        B."""
        pdf = self.copy()
        line = (72.0, 72.0, 200.0, 90.0)
        MUPDF.write_annotations(pdf, [
            PageAnnotation(0, "Highlight", [line, (72.0, 92.0, 150.0, 110.0)],
                           "", (1.0, 1.0, 0.0)),
            PageAnnotation(0, "Highlight", [line], "", (1.0, 1.0, 0.0))])
        marks = MUPDF.annotations(pdf)
        b = [a for a in marks if len(a.rects) == 1][0]
        done = MUPDF.apply_annotations(pdf, removals=[(b, b.contents)])
        self.assertEqual(done.removed, {0: 1})
        left = MUPDF.annotations(pdf)
        self.assertEqual([len(a.rects) for a in left], [2])

    @needs_mupdf
    def test_a_note_holding_a_carriage_return_is_found(self):
        """A29: mupdf reads "\\r" as "\\n"; the base is compared through
        one function on both sides, so the note is edited and removed."""
        pdf = self.copy()
        MUPDF.write_annotations(pdf, [self.note(0, 100.0, "one\rtwo")])
        note = [a for a in MUPDF.annotations(pdf) if a.kind == "Text"][0]
        self.assertEqual(note.contents, "one\ntwo")
        done = MUPDF.apply_annotations(pdf, edits=[(note, "three",
                                                    note.contents)])
        self.assertEqual(done.changed, {0})
        note = self.notes_of(pdf, "three")[0]
        done = MUPDF.apply_annotations(pdf, removals=[(note, note.contents)])
        self.assertEqual(done.removed, {0: 1})
        self.assertFalse(self.notes_of(pdf, "three"))

    @needs_mupdf
    def test_m12_line_separators_in_a_note_are_read_whole(self):
        """Row 193 (K1, a shipped bug): U+2028, U+2029 and U+0085 stay in
        the note, which is then edited and removed (CHANGED 1, REMOVED 1).
        splitlines() truncated every one."""
        for char in (" ", " ", "\u0085"):
            with self.subTest(hex(ord(char))):
                pdf = self.copy()
                text = "first line%ssecond line" % char
                MUPDF.write_annotations(pdf, [self.note(0, 100.0, text)])
                note = self.notes_of(pdf, text)
                self.assertEqual(len(note), 1, [a.contents for a in
                                                MUPDF.annotations(pdf)])
                done = MUPDF.apply_annotations(pdf, edits=[(
                    note[0], "edited" + char, note[0].contents)])
                self.assertEqual(done.changed, {0})
                note = self.notes_of(pdf, "edited" + char)
                self.assertEqual(len(note), 1)
                done = MUPDF.apply_annotations(pdf, removals=[(
                    note[0], note[0].contents)])
                self.assertEqual(done.removed, {0: 1})

    @needs_mupdf
    def test_a_note_outside_the_bmp_is_edited_and_removed(self):
        """Review F2 (shipped since the first edit): a note or an author
        holding a character outside the BMP -- an emoji, CJK Extension B
        -- is edited and removed. The spec's ASCII JSON spells it as a
        surrogate pair, which MuJS's JSON.parse kept as two characters, so
        the base never matched and every edit and removal was orphaned."""
        for text, author in (("ok \U0001F600 note", ""),
                             ("\U00020000 and \U0001F44D", ""),
                             ("a colleague's note", "\U0001F600 colleague")):
            with self.subTest(ascii(text + author)):
                pdf = self.copy()
                MUPDF.write_annotations(pdf, [self.note(0, 100.0, text)],
                                        author=author)
                note = self.notes_of(pdf, text)
                self.assertEqual(len(note), 1, [a.contents for a in
                                                MUPDF.annotations(pdf)])
                done = MUPDF.apply_annotations(pdf, edits=[(
                    note[0], "edited \U0001F600", note[0].contents)])
                self.assertEqual((done.changed, done.orphans), ({0}, []))
                note = self.notes_of(pdf, "edited \U0001F600")
                self.assertEqual(len(note), 1)
                done = MUPDF.apply_annotations(pdf, removals=[(
                    note[0], note[0].contents)])
                self.assertEqual((done.removed, done.orphans), ({0: 1}, []))
                self.assertFalse([a for a in MUPDF.annotations(pdf)
                                  if a.kind == "Text"])

    @needs_mupdf
    def test_a_thousand_additions_and_removals_in_one_flush(self):
        """Review round 2, N1: the spec as an object literal capped one
        flush at 505 marks (MuJS: "jump address integer overflow", every
        save refused). As a string JSON.parse reads, 1,000 additions and
        then 1,000 removals each go in one run, their texts exact."""
        pdf = self.copy()
        adds = [PageAnnotation(0, "Highlight", [(10.0 + i % 50,
                                                10.0 + i // 50 * 5,
                                                20.0 + i % 50,
                                                14.0 + i // 50 * 5)],
                               '"%d" \\ \u2028 \U0001F600 */ /*SPEC*/null' % i,
                               (1.0, 1.0, 0.0)) for i in range(1000)]
        done = MUPDF.apply_annotations(pdf, additions=adds)
        read = MUPDF.annotations(pdf)
        self.assertEqual((len(done.added), len(read)), (1000, 1000))
        self.assertEqual(sorted(a.contents for a in read),
                         sorted(renderer.savenet.note_text(a.contents)
                                for a in adds))
        done = MUPDF.apply_annotations(
            pdf, removals=[(a, a.contents) for a in read])
        self.assertEqual((len(done.removed), done.orphans), (1000, []))
        self.assertEqual(MUPDF.annotations(pdf), [])

    def test_every_reader_of_a_script_goes_through_the_parser(self):
        """M12: no MuPdfBackend method that runs a script splits its
        output with splitlines(); the JS's tolerance is savenet's."""
        import inspect
        source = inspect.getsource(MuPdfBackend)
        self.assertNotIn("out.splitlines()", source)
        self.assertNotIn("_decode(out).splitlines()", inspect.getsource(
            MuPdfBackend.annotations))
        self.assertIn("< %r;" % renderer.savenet.NEAR_PT, renderer._FLUSH_JS)
        self.assertIn("readMark", renderer._ANNOTS_JS)
        self.assertEqual(renderer._FLUSH_JS.count("function readMark"), 1)

    def test_the_one_parser(self):
        """M12: "\\n" alone splits, one trailing "\\r" goes."""
        self.assertEqual(renderer._script_lines("a b\r\nc\u0085d\n"),
                         ["a b", "c\u0085d", ""])

    def duplicate(self, pdf, to_page):
        """Page 1's last /Annots entry, its indirect object, put into
        `to_page`'s /Annots again (o7's two shapes)."""
        script = renderer._OPEN_JS + r'''
var p0 = doc.findPage(0), p1 = doc.findPage(%d);
var a0 = p0.get("Annots");
var ref = a0.get(a0.length - 1);
var a1 = p1.get("Annots");
if (!a1 || !a1.isArray()) {
	a1 = doc.newArray();
	a1.push(ref);
	p1.put("Annots", a1);          /* a new array is put once filled */
} else {
	a1.push(ref);
}
saveIncremental();
print("OK");
''' % to_page
        rc, out, err = MUPDF._run_js(script, pdf)
        self.assertIn("OK", out, err)

    @needs_mupdf
    def test_m8_one_object_twice_on_one_page_is_one_mark(self):
        """Row 185: read once; a removal deletes every entry of the
        number on the page, so the highlight is gone after the save."""
        pdf = self.copy()
        MUPDF.write_annotations(pdf, [PageAnnotation(
            0, "Highlight", [(72.0, 72.0, 200.0, 90.0)], "", (1.0, 1.0, 0.0))])
        self.duplicate(pdf, 0)
        marks = MUPDF.annotations(pdf)
        self.assertEqual(len(marks), 1)
        done = MUPDF.apply_annotations(pdf, removals=[(marks[0], "")])
        self.assertEqual(done.removed, {0: 2})
        self.assertEqual(MUPDF.annotations(pdf), [])

    @needs_mupdf
    def test_m8_one_object_on_two_pages_is_two_marks(self):
        """Row 185: a removal on page 2 leaves page 1's entry."""
        pdf = self.copy()
        MUPDF.write_annotations(pdf, [PageAnnotation(
            0, "Highlight", [(72.0, 72.0, 200.0, 90.0)], "", (1.0, 1.0, 0.0))])
        self.duplicate(pdf, 1)
        marks = MUPDF.annotations(pdf)
        self.assertEqual(sorted(a.page for a in marks), [0, 1])
        self.assertEqual(len({a.obj for a in marks}), 1)
        second = [a for a in marks if a.page == 1][0]
        MUPDF.apply_annotations(pdf, removals=[(second, "")])
        self.assertEqual([a.page for a in MUPDF.annotations(pdf)], [0])

    @needs_mupdf
    def test_k2_another_record_under_the_number_is_not_removed(self):
        """Row 194's script half (M3, K2): his yellow highlight's record
        sent with the number that now names a colleague's green twin --
        orphaned "another", the green one kept. Its own record removes
        it: the validation is what decides."""
        pdf = self.copy()
        rect = (72.0, 72.0, 200.0, 90.0)
        MUPDF.write_annotations(pdf, [PageAnnotation(
            0, "Highlight", [rect], "", (1.0, 1.0, 0.0))], author="him")
        MUPDF.write_annotations(pdf, [PageAnnotation(
            0, "Highlight", [rect], "", (0.0, 1.0, 0.0))],
            author="a colleague")
        yellow, green = MUPDF.annotations(pdf)
        stale = PageAnnotation(0, "Highlight", list(yellow.rects), "",
                               yellow.colour, yellow.author, yellow.when,
                               green.obj, yellow.record)
        done = MUPDF.apply_annotations(pdf, removals=[(stale, "")])
        self.assertEqual(done.orphans, [("remove", 0, "another")])
        self.assertEqual([a.author for a in MUPDF.annotations(pdf)],
                         ["him", "a colleague"])
        done = MUPDF.apply_annotations(pdf, removals=[(green, "")])
        self.assertEqual(done.removed, {0: 1})

    @needs_mupdf
    def test_an_edit_whose_base_changed_is_orphaned(self):
        """M5: another program edited the note since: nothing changed."""
        pdf = self.copy()
        MUPDF.write_annotations(pdf, [self.note(0, 100.0, "theirs")])
        note = self.notes_of(pdf, "theirs")[0]
        done = MUPDF.apply_annotations(pdf, edits=[(note, "mine", "old")])
        self.assertEqual(done.orphans, [("edit", 0, "edited")])
        self.assertTrue(self.notes_of(pdf, "theirs"))

    @needs_mupdf
    def test_k3_an_addition_whose_page_is_gone_is_orphaned(self):
        """K3: "Page not found" aborted the whole run; now that addition is
        orphaned and the others are written."""
        pdf = self.copy()
        done = MUPDF.apply_annotations(pdf, additions=[
            self.note(99, 100.0, "nowhere"), self.note(0, 100.0, "here")])
        self.assertEqual(done.orphans, [("add", 0, "page")])
        self.assertEqual(list(done.added), [1])
        self.assertTrue(self.notes_of(pdf, "here"))

    @needs_mupdf
    def test_m4_the_fresh_records_equal_the_next_read(self):
        """A30's file half: what the run prints of every object it edited
        or added is what the next annotations() reads."""
        for name in ("slides.pdf", "print/userunit.pdf", "verify.pdf"):
            with self.subTest(name):
                pdf = self.copy(name)
                MUPDF.write_annotations(pdf, [self.note(0, 100.0, "old")])
                old = self.notes_of(pdf, "old")[0]
                done = MUPDF.apply_annotations(
                    pdf, edits=[(old, "new", old.contents)],
                    additions=[self.note(0, 300.0, "added"),
                               PageAnnotation(0, "Highlight",
                                              [(72.0, 72.0, 200.0, 90.0)],
                                              "", (1.0, 1.0, 0.0))])
                read = {(a.page, a.obj): a for a in MUPDF.annotations(pdf)}
                self.assertEqual(len(done.records), 3)
                for rec in done.records:
                    now = read[(rec.page, rec.obj)]
                    self.assertEqual(
                        (rec.kind, rec.rects, rec.contents, rec.colour,
                         rec.author, rec.when, rec.record),
                        (now.kind, now.rects, now.contents, now.colour,
                         now.author, now.when, now.record))

    @needs_mupdf
    def test_a30_the_booking_is_read_from_the_file_on_disk(self):
        """A30, the fresh open (review F4): the records the run prints come
        from the file opened again after its save, not from the document
        in memory. Here the save is planted to write nothing: the file
        still holds "old" and no addition, and so do the records -- the
        in-memory document would say "new" and "added"."""
        pdf = self.copy()
        MUPDF.write_annotations(pdf, [self.note(0, 100.0, "old")])
        old = self.notes_of(pdf, "old")[0]
        from unittest import mock
        saving = 'doc.save(scriptArgs[0], "incremental");'
        self.assertEqual(renderer._FLUSH_JS.count(saving), 1)
        with mock.patch.object(renderer, "_FLUSH_JS",
                               renderer._FLUSH_JS.replace(saving, "")):
            done = MUPDF.apply_annotations(
                pdf, edits=[(old, "new", old.contents)],
                additions=[self.note(0, 300.0, "added")])
        self.assertEqual([(r.obj, r.contents) for r in done.records],
                         [(old.obj, "old")])
        self.assertEqual([a.contents for a in MUPDF.annotations(pdf)],
                         ["old"])

    @needs_mupdf
    def test_m1_the_number_not_the_position(self):
        """verify.pdf page 16: /Annots holds Links and Popups that
        getAnnotations() skips (o5). Each mark removed by its number takes
        exactly itself out."""
        src = self.copy("verify.pdf")
        marks = [a for a in MUPDF.annotations(src) if a.page == 15]
        self.assertTrue(marks)
        self.assertEqual(len({a.obj for a in marks}), len(marks))
        for mark in marks:
            with self.subTest(mark.obj):
                pdf = self.copy("verify.pdf")
                done = MUPDF.apply_annotations(pdf, removals=[(mark,
                                                               mark.contents)])
                self.assertEqual(done.removed, {0: 1})
                left = [(a.kind, a.contents) for a in MUPDF.annotations(pdf)
                        if a.page == 15]
                want = [(a.kind, a.contents) for a in marks if a is not mark]
                self.assertEqual(left, want)


def _alive(pid):
    """Is `pid` a process that has not exited (a zombie counts as gone)?"""
    try:
        with open("/proc/%d/stat" % pid) as f:
            return f.read().rsplit(") ", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return False


class _Held:
    """A stand-in for savenet.hold_for_append off Windows: the file opened
    r+b, the calls on it recorded, one hold per path at a time (a second
    W1 run on the file fails as Windows' share mode would), and a planted
    raise at a named call."""

    HELD = set()

    def __init__(self, path, fail_at=None, partial=False):
        if path in _Held.HELD:
            raise PermissionError(13, "sharing violation", path)
        self.path, self.fail_at, self.partial = path, fail_at, partial
        self.f = open(path, "r+b", buffering=0)
        self.calls = []
        _Held.HELD.add(path)

    def fileno(self):
        return self.f.fileno()

    def _call(self, name, *args):
        self.calls.append((name,) + args[:1])
        if name == self.fail_at:
            if name == "write" and self.partial:
                self.f.write(bytes(args[0][:100]))
            raise OSError(28, "planted (the test): %s" % name)
        return getattr(self.f, name)(*args)

    def seek(self, *a): return self._call("seek", *a)
    def read(self, n): return self._call("read", n)
    def write(self, b): return self._call("write", b)
    def flush(self): return self._call("flush")
    def truncate(self, n): return self._call("truncate", n)

    def close(self):
        _Held.HELD.discard(self.path)
        self.f.close()
        if self.fail_at == "close":
            raise OSError(5, "planted (the test): close")


@needs_mupdf
class TestW1(unittest.TestCase):
    """Step 14, W1 (design 14.23.14.1, A26): a /mnt/<letter> PDF in wsl mode
    flushed on a WSL-local copy and its tail appended on the held handle.
    Here a stand-in wsl.exe runs the script natively -- WSL's side is this
    machine's -- and _Held stands in for Windows' deny-write handle."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="pdfpane-w1-test-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.bin = os.path.join(self.dir, "bin")
        os.mkdir(self.bin)
        # WSL's temp folder, where the script's copy goes: a folder of this
        # test's, gone with it, never the real /tmp -- a run killed past
        # its trap (t12's SIGKILL) leaves its copy there (015, 002 S2).
        self.wsl_tmp = os.path.join(self.dir, "wsl tmp")
        os.mkdir(self.wsl_tmp)
        tmpdir = mock.patch.dict(os.environ, {"TMPDIR": self.wsl_tmp})
        tmpdir.start()
        self.addCleanup(tmpdir.stop)
        fake = os.path.join(self.dir, "wsl.exe")
        with open(fake, "w") as f:
            f.write('#!/bin/sh\n[ "$1" = "-e" ] && shift\n'
                    'PATH="%s:$PATH" exec "$@"\n' % self.bin)
        os.chmod(fake, 0o755)
        spec = MUPDF.tools["mutool"]
        self.mutool = os.path.basename(spec.argv[-1])
        self.real = shutil.which(spec.argv[-1]) or spec.argv[-1]
        self.w1 = renderer.MuPdfBackend({"mutool": renderer.ToolSpec(
            "mutool", [fake, "-e"] + list(spec.argv), "wsl", spec.version)})
        self.w1.w1_applies = lambda pdf: True
        self.holds = []

        def hold(path, **kw):
            held = _Held(path, **self.hold_kw)
            self.holds.append(held)
            return held
        self.hold_kw = {}
        self.w1.hold_for_append = hold
        self.addCleanup(_Held.HELD.clear)

    def plant(self, name, body):
        """A command of WSL's side replaced for this test (PATH first)."""
        path = os.path.join(self.bin, name)
        with open(path, "w") as f:
            f.write("#!/bin/sh\n" + body + "\n")
        os.chmod(path, 0o755)

    def copy(self, name="outline.pdf"):
        dst = os.path.join(self.dir, "a case " + os.path.basename(name))
        shutil.copy(os.path.join(FIXTURES, name), dst)
        return dst

    @staticmethod
    def read(pdf):
        with open(pdf, "rb") as f:
            return f.read()

    @staticmethod
    def note(text="w1", y=100.0):
        return PageAnnotation(0, "Text", [(100.0, y, 118.0, y + 18.0)], text,
                              (1.0, 1.0, 0.0))

    def notes(self, pdf):
        return [a.contents for a in MUPDF.annotations(pdf)
                if a.kind == "Text"]

    def test_an_append(self):
        pdf = self.copy()
        before = self.read(pdf)
        done = self.w1.apply_annotations(pdf, additions=[self.note()])
        after = self.read(pdf)
        self.assertEqual((done.added, done.in_place_fallback), ({0: 81},
                                                                False))
        self.assertEqual(after[:len(before)], before)
        self.assertGreater(len(after), len(before))
        self.assertEqual(self.notes(pdf), ["w1"])
        calls = self.holds[0].calls
        self.assertEqual(calls[0], ("seek", 0))       # the head's hash first
        self.assertEqual([c[0] for c in calls[-3:]], ["seek", "write", "flush"])
        self.assertEqual(calls[-3], ("seek", len(before)))
        self.assertEqual({c[0] for c in calls[1:-3]}, {"read"})
        self.assertFalse(_Held.HELD)            # released

    def test_a_raise_after_the_write_began_cuts_the_handle_back(self):
        """The file's sha equal to the one before; the truncate on the
        held handle, never by path (a foreign writer's bytes past L are
        not ours to cut)."""
        pdf = self.copy()
        before = self.read(pdf)
        self.hold_kw = {"fail_at": "write", "partial": True}
        real = os.truncate
        by_path = []
        os.truncate = lambda *a: by_path.append(a) or real(*a)
        try:
            with self.assertRaises(OSError):
                self.w1.apply_annotations(pdf, additions=[self.note()])
        finally:
            os.truncate = real
        self.assertEqual(self.read(pdf), before)
        self.assertIn(("truncate", len(before)), self.holds[0].calls)
        self.assertEqual(by_path, [])

    def test_the_tail_goes_at_l_on_the_held_handle(self):
        """A byte another writer got onto the end before the append (the
        hold's job is to stop it; here it is planted past the hold): the
        tail goes at L on the handle, over it, and the file reads; at EOF
        by path it would follow the foreign byte, and the file would not."""
        pdf = self.copy()
        before = self.read(pdf)
        real_fstat = os.fstat
        calls = []

        def fstat(fd):
            st = real_fstat(fd)
            if self.holds and fd == self.holds[0].fileno():
                calls.append(fd)
                if len(calls) == 2:         # the check before the append
                    with open(pdf, "ab") as f:
                        f.write(b"X")
            return st
        os.fstat = fstat
        try:
            self.w1.apply_annotations(pdf, additions=[self.note()])
        finally:
            os.fstat = real_fstat
        after = self.read(pdf)
        self.assertEqual(after[:len(before)], before)
        self.assertNotEqual(after[len(before):len(before) + 1], b"X")
        self.assertEqual(self.notes(pdf), ["w1"])

    def test_the_identity_is_taken_before_the_copy_in(self):
        """A same-size rewrite of the file between the hold and the script
        (planted past the hold): the handle's mtime, taken before, is not
        the script's -- refused, nothing appended."""
        pdf = self.copy()
        real = self.w1._run_w1

        def run(*a, real=real):
            with open(pdf, "r+b") as f:
                f.seek(20)
                byte = f.read(1)
                f.seek(20)
                f.write(bytes([byte[0] ^ 1]))
            st = os.stat(pdf)
            os.utime(pdf, ns=(st.st_atime_ns, st.st_mtime_ns + 10 ** 9))
            return real(*a)
        self.w1._run_w1 = run
        changed = self.read(pdf)
        with self.assertRaises(RendererError):
            self.w1.apply_annotations(pdf, additions=[self.note()])
        self.assertEqual(len(self.read(pdf)), len(changed))

    def test_a_raise_before_the_write_truncates_nothing(self):
        pdf = self.copy()
        before = self.read(pdf)
        self.hold_kw = {"fail_at": "seek"}
        with self.assertRaises(OSError):
            self.w1.apply_annotations(pdf, additions=[self.note()])
        self.assertEqual(self.read(pdf), before)
        self.assertNotIn("truncate", [c[0] for c in self.holds[0].calls])

    def test_a_held_file_refuses_and_runs_nothing(self):
        """Another writer's handle (or a second W1 run) on the file: the
        hold cannot be had, the save raises (its refusal finds "held"),
        and no script ran."""
        pdf = self.copy()
        before = self.read(pdf)
        _Held.HELD.add(pdf)
        self.plant("sh", "echo ran > %s/ran; exit 1" % self.dir)
        with self.assertRaises(PermissionError):
            self.w1.apply_annotations(pdf, additions=[self.note()])
        self.assertEqual(self.read(pdf), before)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "ran")))

    def test_73_and_74_refuse_with_nothing_written(self):
        """73: mutool did not save -- it failed ("did not save"), or with
        its ENOSPC line (WSL's temp folder full, X-W1-TMPFULL) NoRoom, the
        save net's "noroom wsl"; or its report has no SAVED; 74: a result
        that is not an append (a byte of the copy's head changed). Revert:
        the ENOSPC read (ENOSPC: "did not save")."""
        for case, body, said, cause in (
                ("failed", 'echo "Error: planted" >&2; exit 1',
                 "did not save", None),
                ("ENOSPC", 'echo "Error: cannot fwrite: No space left on '
                 'device" >&2; exit 1', "had no room", "noroom wsl"),
                ("no SAVED", '"%s" "$@" | grep -v "^SAVED$"' % self.real,
                 "did not save", None),
                ("not an append", '"%s" "$@"; rc=$?; printf X | dd '
                 'of="$3" bs=1 seek=10 conv=notrunc status=none; exit $rc'
                 % self.real, "was not an append", None)):
            with self.subTest(case):
                pdf = self.copy()
                before = self.read(pdf)
                self.plant(self.mutool, body)
                with self.assertRaises(RendererError) as caught:
                    self.w1.apply_annotations(pdf, additions=[self.note()])
                self.assertIn(said, str(caught.exception))
                self.assertEqual(
                    getattr(caught.exception, "save_cause", None), cause)
                self.assertEqual(self.read(pdf), before)

    def test_the_report_never_goes_to_a_file(self):
        """X-W1-TMPFULL (review F1): mutool's report reaches the script
        through a pipe, never a file of WSL's temp folder, where a full
        folder cut it with exit 0 or left a gap in it. A planted mutool
        refuses a stdout that is a regular file. A note with U+00E9, an
        emoji and trailing newlines comes back whole (the shell's `echo .`
        guard is not what this pins: the bytes were exact without it, the
        W1 review's round 2). Revert: the report back in "$f.out"."""
        text = "caf\u00e9 \U0001F600\n\n"
        pdf = self.copy()
        self.plant(self.mutool, '[ -f /proc/self/fd/1 ] && { echo "stdout '
                   'is a file" >&2; exit 1; }\nexec "%s" "$@"' % self.real)
        done = self.w1.apply_annotations(pdf, additions=[self.note(text)])
        self.assertEqual([r.contents for r in done.records], [text])
        self.assertEqual(self.notes(pdf), [text])

    def test_71_falls_back_in_place(self):
        """A copy-in that fails (a planted cat read error): today's
        in-place write, flagged for the line."""
        for case, body in (
                ("a short copy", 'head -c 1000 -- "$2"; echo "cat: '
                 'Input/output error" >&2; exit 1'),
                ("every byte, then a failure", '/bin/cat "$@"; echo "cat: '
                 'Input/output error" >&2; exit 1')):
            with self.subTest(case):
                pdf = self.copy()
                before = self.read(pdf)
                self.plant("cat", body)
                done = self.w1.apply_annotations(pdf,
                                                 additions=[self.note()])
                self.assertTrue(done.in_place_fallback)
                self.assertEqual(self.notes(pdf), ["w1"])
                self.assertEqual(self.read(pdf)[:len(before)], before)

    def test_a_failed_mktemp_removes_nothing_where_it_ran(self):
        """TMPDIR unwritable: 71, the in-place write, and the working
        directory's .out, .bad and -.out all still there."""
        pdf = self.copy()
        here = os.path.join(self.dir, "cwd")
        locked = os.path.join(self.dir, "locked")
        os.mkdir(here)
        os.mkdir(locked, 0o555)
        for name in (".out", ".bad", "-.out"):
            open(os.path.join(here, name), "w").close()
        old_cwd, old_tmp = os.getcwd(), os.environ.get("TMPDIR")
        os.chdir(here)
        os.environ["TMPDIR"] = locked
        try:
            done = self.w1.apply_annotations(pdf, additions=[self.note()])
        finally:
            os.chdir(old_cwd)
            if old_tmp is None:
                del os.environ["TMPDIR"]
            else:
                os.environ["TMPDIR"] = old_tmp
            os.chmod(locked, 0o755)
        self.assertTrue(done.in_place_fallback)
        self.assertEqual(sorted(os.listdir(here)), ["-.out", ".bad", ".out"])

    def test_a_wrong_password_reaches_the_prompt(self):
        """73's frame carries mutool's BADPASSWORD: WrongPassword, not
        "other"."""
        pdf = encrypt(os.path.join(FIXTURES, "outline.pdf"),
                      "w1-encrypted.pdf", "user", "owner")
        if pdf is None:
            self.skipTest("mutool made no encrypted copy")
        copy = os.path.join(self.dir, "a case locked.pdf")
        shutil.copy(pdf, copy)
        with self.assertRaises(renderer.WrongPassword):
            self.w1.apply_annotations(copy, additions=[self.note()],
                                      password="not it")
        done = self.w1.apply_annotations(copy, additions=[self.note()],
                                         password="user")
        self.assertEqual(len(done.added), 1)

    def test_a_thousand_marks_through_w1(self):
        pdf = self.copy()
        adds = [PageAnnotation(0, "Highlight",
                               [(10.0 + i % 50, 10.0 + i // 50 * 5,
                                 20.0 + i % 50, 14.0 + i // 50 * 5)],
                               "%d \U0001F600" % i, (1.0, 1.0, 0.0))
                for i in range(1000)]
        done = self.w1.apply_annotations(pdf, additions=adds)
        self.assertEqual(len(done.added), 1000)
        self.assertEqual(len(MUPDF.annotations(pdf)), 1000)

    def test_a_tail_that_does_not_match_its_header_is_refused(self):
        for case in ("a byte changed", "a byte short"):
            with self.subTest(case):
                pdf = self.copy()
                before = self.read(pdf)
                real = self.w1._run_w1

                def run(*a, real=real, case=case):
                    rc, blob, err = real(*a)
                    if case == "a byte changed":
                        blob = blob[:-10] + bytes([blob[-10] ^ 1]) + blob[-9:]
                    else:
                        blob = blob[:-1]
                    return rc, blob, err
                self.w1._run_w1 = run
                try:
                    with self.assertRaises(RendererError):
                        self.w1.apply_annotations(pdf,
                                                  additions=[self.note()])
                finally:
                    del self.w1._run_w1
                self.assertEqual(self.read(pdf), before)

    def test_nothing_raises_after_the_fsync(self):
        """A raise in the close after a durable append: the counts come
        back, and the mark is in the file once."""
        pdf = self.copy()
        self.hold_kw = {"fail_at": "close"}
        done = self.w1.apply_annotations(pdf, additions=[self.note()])
        self.assertEqual(len(done.added), 1)
        self.assertEqual(self.notes(pdf), ["w1"])

    def frame_of(self, pdf):
        """The script alone on `pdf` (one addition): its frame's rc."""
        spec = {"remove": [], "edit": [], "add": [{
            "page": 0, "kind": "Text", "quads": False,
            "rects": [[100.0, 100.0, 118.0, 118.0]], "colour": [1, 1, 0],
            "contents": "w1", "author": ""}]}
        script = renderer._FLUSH_JS.replace(
            "/*SPEC*/null", "JSON.parse(%s)" % json.dumps(json.dumps(spec)), 1)
        rc, blob, err = self.w1._run_w1(script, pdf, os.path.getsize(pdf),
                                        "", None)
        frame = renderer._w1_frame(blob)
        return frame[0] if frame else None

    def hang(self, pdf, seconds):
        """A planted mutool that sleeps `seconds`: it writes the copy's path
        (its $3) to the file self.copy_witness, and its pid. A kill of sh
        leaves it and the script's `$( )` subshell running; the cleanup
        kills both by pid -- each checked first to be this test's (a shell
        whose arguments name `pdf`, and the sleep only under such a shell).
        Returns the cleanup, for a row to call."""
        witness = os.path.join(self.dir, "hung copy")
        pidfile = os.path.join(self.dir, "hung pid")
        self.copy_witness = witness
        self.plant(self.mutool, 'printf %%s "$3" > "%s"; echo $$ > "%s"; '
                   'exec sleep %s' % (witness, pidfile, seconds))

        def stop_the_tree():
            try:
                with open(pidfile) as f:
                    hung = int(f.read())
            except (OSError, ValueError):
                return
            tree = []
            try:
                with open("/proc/%d/stat" % hung) as f:
                    parent = int(f.read().rsplit(") ", 1)[1].split()[1])
                with open("/proc/%d/cmdline" % parent, "rb") as f:
                    if os.fsencode(pdf) not in f.read().split(b"\0"):
                        return              # not this test's: kill nothing
                tree.append(parent)
                with open("/proc/%d/cmdline" % hung, "rb") as f:
                    if f.read().split(b"\0")[0] == b"sleep":
                        tree.append(hung)
            except (OSError, ValueError, IndexError):
                pass
            for pid in tree:
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and any(
                    _alive(pid) for pid in tree):
                time.sleep(0.02)
        self.addCleanup(stop_the_tree)
        return stop_the_tree

    def test_a_native_kill_leaves_nothing_in_the_real_tmp(self):
        """015, 002 S2: natively a timeout kills sh with SIGKILL, so its EXIT
        trap never removes the copy. The test's own TMPDIR takes it: the
        copy the killed run made (its exact name, from the planted mutool)
        is in self.wsl_tmp and not in /tmp, and goes with the test's
        folder. Revert: setUp's TMPDIR -- the copy lands in /tmp (removed
        here by that exact name)."""
        pdf = self.copy()
        self.hang(pdf, 6)
        with mock.patch.object(renderer.savenet, "FLUSH_TIMEOUT", 1), \
                mock.patch.object(renderer, "STOP_GRACE", 1.0), \
                contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(renderer.TimedOut):
                self.w1.apply_annotations(pdf, additions=[self.note()])
        with open(self.copy_witness) as f:
            copy = f.read()
        name = os.path.basename(copy)
        in_real_tmp = os.path.join("/tmp", name)
        if os.path.dirname(copy) == "/tmp":
            self.addCleanup(lambda: os.path.exists(copy) and os.unlink(copy))
        self.assertTrue(name.startswith("pdfpane-w1."), name)
        self.assertTrue(os.path.exists(copy))           # the kill left it
        self.assertEqual(os.path.dirname(copy), self.wsl_tmp)
        self.assertFalse(os.path.exists(in_real_tmp))

    def test_t12_a_timeout_is_timed_out_at_flush_timeout(self):
        """R2-1 t12: W1's run is bounded by FLUSH_TIMEOUT, not a 120 of its
        own, and its timeout is TimedOut with nothing written -- only
        Python appends the tail, after the checks. Revert: W1's hardcoded
        120 (the planted mutool then ends by itself, unsaved: "did not
        save")."""
        pdf = self.copy()
        before = self.read(pdf)
        self.hang(pdf, 6)
        start = time.monotonic()
        with mock.patch.object(renderer.savenet, "FLUSH_TIMEOUT", 1), \
                mock.patch.object(renderer, "STOP_GRACE", 1.0), \
                contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(renderer.TimedOut) as raised:
                self.w1.apply_annotations(pdf, additions=[self.note()])
        self.assertLess(time.monotonic() - start, 1 + 1.0 + 2)
        self.assertTrue(raised.exception.nothing_written)
        self.assertEqual(str(raised.exception), "TIMED OUT after 1s: mutool")
        self.assertEqual(self.read(pdf), before)
        self.assertFalse(_Held.HELD)

    def test_the_hang_cleanup_kills_only_this_tests_tree(self):
        """hang()'s cleanup kills the recorded pid only under a parent whose
        arguments name this test's PDF (post-hoc review F1): an unrelated
        `sleep` at the recorded pid -- a child of the runner -- survives;
        a `sleep` under a shell naming the PDF dies with that shell.
        Revert: the sleep check alone -- the unrelated sleep is killed."""
        pdf = self.copy()
        stop_the_tree = self.hang(pdf, 6)
        pidfile = os.path.join(self.dir, "hung pid")
        self.addCleanup(lambda: os.path.exists(pidfile) and os.unlink(pidfile))
        planted = []

        def reap():
            for p in planted:
                if p.poll() is None:
                    p.kill()
                p.wait()
        self.addCleanup(reap)

        def record(pid):
            with open(pidfile, "w") as f:
                f.write("%d\n" % pid)

        with self.subTest("an unrelated sleep"):
            unrelated = subprocess.Popen(["sleep", "300"])
            planted.append(unrelated)
            record(unrelated.pid)
            stop_the_tree()
            self.assertTrue(_alive(unrelated.pid))
        with self.subTest("a sleep under a shell naming the PDF"):
            shell = subprocess.Popen(["sh", "-c", 'sleep 300; :', "sh", pdf])
            planted.append(shell)
            children = "/proc/%d/task/%d/children" % (shell.pid, shell.pid)
            deadline = time.monotonic() + 5
            kids = []
            while not kids and time.monotonic() < deadline:
                with open(children) as f:
                    kids = [int(k) for k in f.read().split()]
                time.sleep(0.02)
            self.assertEqual(len(kids), 1)
            sleep = kids[0]

            def stop_the_sleep():
                try:
                    with open("/proc/%d/cmdline" % sleep, "rb") as f:
                        if f.read() == b"sleep\x00300\x00" and _alive(sleep):
                            os.kill(sleep, signal.SIGKILL)
                except OSError:
                    pass
            self.addCleanup(stop_the_sleep)
            record(sleep)
            stop_the_tree()
            self.assertFalse(_alive(sleep))
            self.assertIsNotNone(shell.wait(5))

    def test_the_script_refuses_on_each_of_its_own_checks(self):
        """Review round 3, R3-4: the script's own checks, each alone --
        Windows' checks behind them would hide a missing one. 73 for a
        mutool that failed and for no SAVED; 71 for tee failing after every
        byte (its marker), and for a copy one byte long (the count)."""
        for case, name, body, want in (
                ("mutool failed", self.mutool, "exit 1", 73),
                ("no SAVED", self.mutool,
                 '"%s" "$@" | grep -v "^SAVED$"' % self.real, 73),
                ("tee fails after every byte", "tee",
                 '/usr/bin/tee "$@"; exit 1', 71),
                ("a byte too many", "cat",
                 '/bin/cat "$@"; printf X', 71)):
            with self.subTest(case):
                pdf = self.copy()
                self.plant(name, body)
                self.assertEqual(self.frame_of(pdf), want)
                os.unlink(os.path.join(self.bin, name))

    def test_a_frame_that_is_not_whole_is_none(self):
        """W-8: the header, its seven fields (h0 the last, step 14b), and
        a body of exactly the stated lengths; anything else is no frame."""
        good = b"PDFPANE-W1 0 3 2 ab 10 1.5 cd\nOUTTL"
        self.assertEqual(renderer._w1_frame(good)[:3], (0, b"OUT", b"TL"))
        self.assertEqual(renderer._w1_frame(good)[6], "cd")
        self.assertIsNone(renderer._w1_frame(
            b"PDFPANE-W1 71 0 0 ab - - -\n")[6])
        for blob in (good + b"X", good[:-1],
                     b"PDFPANE-W1 0 3 2 ab 10 1.5\nOUTTL",
                     b"W1 0 3 2 ab 10 1.5 cd\nOUTTL",
                     b"PDFPANE-W1 0 3 2 ab 10 1.5 cd"):
            self.assertIsNone(renderer._w1_frame(blob), blob)

    def test_a_pre_1970_mtime_parses_with_its_sign(self):
        """R3-5: -1.5 s is -1,500,000,000 ns, not -0.5 s."""
        frame = renderer._w1_frame(b"PDFPANE-W1 71 0 0 ab 10 -1.500000000 -\n")
        self.assertEqual(frame[5], -1500000000)
        frame = renderer._w1_frame(b"PDFPANE-W1 71 0 0 ab 10 -0.250000000 -\n")
        self.assertEqual(frame[5], -250000000)

    def test_a_write_that_takes_nothing_raises_and_cuts_back(self):
        """R3-5: write() answering 0 raises -- no loop on the UI thread --
        and the file is cut back to L on the handle."""
        pdf = self.copy()
        before = self.read(pdf)
        real_hold = self.w1.hold_for_append

        def hold(path, **kw):
            held = real_hold(path)
            held.write = lambda b: 0
            return held
        self.w1.hold_for_append = hold
        with self.assertRaises(OSError):
            self.w1.apply_annotations(pdf, additions=[self.note()])
        self.assertEqual(self.read(pdf), before)

    def test_a_failed_fsync_after_the_cut_back_says_so(self):
        """R3-5: the cut-back succeeded and only its fsync failed: the line
        says the file is cut back, not that it could not be."""
        pdf = self.copy()
        self.hold_kw = {"fail_at": "write", "partial": True}
        real = os.fsync

        def fsync(fd):
            if self.holds and not self.holds[-1].f.closed \
                    and fd == self.holds[-1].fileno():
                raise OSError(5, "planted (the test): fsync")
            return real(fd)
        os.fsync = fsync
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                with self.assertRaises(OSError):
                    self.w1.apply_annotations(pdf, additions=[self.note()])
        finally:
            os.fsync = real
        self.assertIn("is cut back to its", out.getvalue())
        self.assertNotIn("could not cut", out.getvalue())

    def test_no_fallback_when_the_hold_would_not_close(self):
        """R3-5: after 71, a hold that raises at its close may still deny
        the in-place write: refused, nothing written."""
        pdf = self.copy()
        before = self.read(pdf)
        self.hold_kw = {"fail_at": "close"}
        self.plant("cat", 'head -c 1000 -- "$2"; exit 1')
        with self.assertRaises(RendererError):
            self.w1.apply_annotations(pdf, additions=[self.note()])
        self.assertEqual(self.read(pdf), before)

    def test_each_windows_check_refuses_alone(self):
        """R3-4: the size the script reports, the handle's identity at the
        re-check, and the mtime -- each refused alone, nothing written: the
        script copying another same-size file (its tool path named another)
        gives the right size but another mtime."""
        for case in ("another size", "another identity", "another file"):
            with self.subTest(case):
                pdf = self.copy()
                before = self.read(pdf)
                undo = []
                if case == "another size":
                    real = self.w1._run_w1

                    def run(*a, real=real):
                        rc, blob, err = real(*a)
                        head, _nl, body = blob.partition(b"\n")
                        f = head.split(b" ")
                        f[5] = str(int(f[5]) + 1).encode()
                        return rc, b" ".join(f) + b"\n" + body, err
                    self.w1._run_w1 = run
                    undo.append(lambda: delattr(self.w1, "_run_w1"))
                elif case == "another identity":
                    real_fstat = os.fstat
                    seen = []

                    def fstat(fd):
                        st = real_fstat(fd)
                        if self.holds and not self.holds[-1].f.closed \
                                and fd == self.holds[-1].fileno():
                            seen.append(fd)
                            if len(seen) == 2:
                                return os.stat_result(
                                    (st.st_mode, st.st_ino + 1) + tuple(st)[2:])
                        return st
                    os.fstat = fstat
                    undo.append(lambda: setattr(os, "fstat", real_fstat))
                else:
                    other = os.path.join(self.dir, "another file.pdf")
                    shutil.copy(pdf, other)
                    st = os.stat(other)
                    os.utime(other, ns=(st.st_atime_ns,
                                        st.st_mtime_ns + 7 * 10 ** 9))
                    real_path = self.w1.path
                    self.w1.path = (lambda p, real=real_path:
                                    real(other) if p == pdf else real(p))
                    undo.append(lambda: delattr(self.w1, "path"))
                try:
                    with self.assertRaises(RendererError):
                        self.w1.apply_annotations(pdf,
                                                  additions=[self.note()])
                finally:
                    for u in undo:
                        u()
                self.assertEqual(self.read(pdf), before)

    def test_a_copy_of_another_head_is_refused(self):
        """Step 14b (R3-3): WSL's copy-in read bytes that are not the held
        file's -- a stale read through the mount, planted as the tool path
        naming a file of the same size and the same mtime with one byte of
        its head changed. Size, mtime and the handle's identity all pass;
        the head hashed through the held handle against the frame's h0
        refuses it, nothing appended."""
        pdf = self.copy()
        before = self.read(pdf)
        other = os.path.join(self.dir, "a stale head.pdf")
        stale = bytearray(before)
        stale[10] ^= 0x01               # a byte of the binary comment line
        with open(other, "wb") as f:
            f.write(bytes(stale))
        st = os.stat(pdf)
        os.utime(other, ns=(st.st_atime_ns, st.st_mtime_ns))
        real_path = self.w1.path
        self.w1.path = (lambda p, real=real_path:
                        real(other) if p == pdf else real(p))
        try:
            with self.assertRaises(RendererError) as caught:
                self.w1.apply_annotations(pdf, additions=[self.note()])
        finally:
            del self.w1.path
        self.assertIn("was not the file's own bytes", str(caught.exception))
        self.assertEqual(self.read(pdf), before)
        self.assertNotIn("write", [c[0] for c in self.holds[0].calls])

    def test_the_head_is_hashed_through_the_held_handle(self):
        """Step 14b: the first L bytes are read on the held handle, in
        reads of at most W1_HASH_CHUNK, and the PDF is never opened by its
        path on Windows' side (a 5 MB file: several reads)."""
        pdf = self.copy("rotated-and-large.pdf")
        length = os.path.getsize(pdf)
        opened = []
        real_open = open

        def spy(path, *a, **k):
            if isinstance(path, str) and os.path.abspath(path) == pdf:
                opened.append(path)
            return real_open(path, *a, **k)
        renderer.open = spy
        try:
            self.w1.apply_annotations(pdf, additions=[self.note()])
        finally:
            del renderer.open
        reads = [c[1] for c in self.holds[0].calls if c[0] == "read"]
        self.assertEqual(self.holds[0].calls[0], ("seek", 0))
        self.assertGreater(len(reads), 1)
        self.assertTrue(all(n <= renderer.W1_HASH_CHUNK for n in reads))
        self.assertEqual(sum(reads), length)
        self.assertEqual(opened, [])

    def test_the_append_is_fsynced_on_the_handle(self):
        """R3-4: after the write, os.fsync of the held handle."""
        pdf = self.copy()
        real = os.fsync

        def fsync(fd):
            if self.holds and not self.holds[0].f.closed \
                    and fd == self.holds[0].fileno():
                self.holds[0].calls.append(("fsync",))
            return real(fd)
        os.fsync = fsync
        try:
            self.w1.apply_annotations(pdf, additions=[self.note()])
        finally:
            os.fsync = real
        names = [c[0] for c in self.holds[0].calls]
        self.assertEqual(names[names.index("write"):], ["write", "flush",
                                                         "fsync"])

    def test_w1_off_keeps_the_in_place_write(self):
        """R3-4: `w1` False (the print's chain) never takes W1 -- no hold,
        no script -- even for a file W1 would take."""
        pdf = self.copy()
        done = self.w1.apply_annotations(pdf, additions=[self.note()],
                                         w1=False)
        self.assertEqual((self.holds, len(done.added)), ([], 1))

    def test_the_trigger(self):
        """W-6: wsl mode, a drive-letter path, a tool path under /mnt/x."""
        t = renderer.w1_trigger
        self.assertTrue(t("wsl", "C:\\Users\\x\\thesis.pdf"))
        self.assertTrue(t("wsl", "\\\\?\\D:\\long\\thesis.pdf"))
        for mode, path in (
                ("native", "C:\\Users\\x\\thesis.pdf"),
                ("wsl", "\\\\wsl.localhost\\Ubuntu\\home\\x\\a.pdf"),
                ("wsl", "\\\\wsl$\\Ubuntu\\mnt\\c\\a.pdf"),
                ("wsl", "\\\\server\\share\\a.pdf"),
                ("wsl", "/home/x/a.pdf"), ("wsl", "")):
            self.assertFalse(t(mode, path), (mode, path))

    def test_the_fixtures_and_an_encrypted_one_through_w1(self):
        """The 15 writable fixtures plus aes-128, each flushed through W1 as
        through today's path: the same marks, and the file an append."""
        names = list(TestOneRunFlush.WRITABLE)
        for name in names + ["aes-128"]:
            with self.subTest(name):
                if name == "aes-128":
                    made = encrypt(os.path.join(FIXTURES, "outline.pdf"),
                                   "w1-aes.pdf", "u", "o")
                    if made is None:
                        continue
                    pdf, password = os.path.join(self.dir, "aes.pdf"), "u"
                    shutil.copy(made, pdf)
                else:
                    pdf, password = self.copy(name), None
                plain = os.path.join(self.dir, "plain " +
                                     os.path.basename(pdf))
                shutil.copy(pdf, plain)
                before = self.read(pdf)
                self.w1.apply_annotations(pdf, additions=[self.note()],
                                          password=password)
                MUPDF.apply_annotations(plain, additions=[self.note()],
                                        password=password)
                self.assertEqual(self.read(pdf)[:len(before)], before)
                read = lambda p: sorted(
                    (a.page, a.kind, a.contents) for a in
                    MUPDF.annotations(p, password=password))
                self.assertEqual(read(pdf), read(plain))



# ------------------------------------------------ the section drop, Part 1
#
# The outline read in the geometry's own mutool run (the design's 'Part 1 --
# build spec', P1-1): the open and the reload land with their outline, and
# the walk never fails or taints the geometry. Rows p1-p7 and p15; the
# viewer's rows are tools/harness/section_probe.py.

def _geometry_lines(out):
    """A geometry run's lines other than its P lines, the empty one after
    the last newline left out."""
    return [line for line in renderer._script_lines(out)
            if line and not line.startswith("P ")]


class _Runs:
    """renderer.run_bytes, recorded and, for the walk's own run (its last
    argument "1"), rewritten by `walk_run(rc, out, err)`."""

    def __init__(self, walk_run):
        self.walk_run = walk_run
        self.argvs = []
        self.real = renderer.run_bytes

    def __call__(self, argv, timeout=120, until_eof=False, grace=None,
                 **kw):
        self.argvs.append(list(argv))
        if argv[-1] == "1":
            return self.walk_run(*self.real(argv, timeout, until_eof, grace,
                                            **kw))
        return self.real(argv, timeout, until_eof, grace, **kw)

    def walks(self):
        return sum(1 for argv in self.argvs if argv[-1] == "1")

    def scripts(self):
        """The `mutool run` calls, not `mutool pages` (_pages_agree)."""
        return sum(1 for argv in self.argvs if "run" in argv)


@needs_mupdf
class TestGeometryOutline(unittest.TestCase):
    """geometry_outline(): the boxes as geometry() reads them, and the
    outline as outline() reads it, from one run."""

    def test_p1_one_run_gives_both(self):
        """p1: on outline.pdf, verify.pdf and an aes-128 copy of outline.pdf
        (with its password) the boxes are geometry()'s, the entries
        outline()'s, and the run said REPAIRED 0 and OUTLINE-END."""
        locked = encrypt(OUTLINE, "p1-aes.pdf", "user", "owner")
        cases = [(OUTLINE, None), (VERIFY, None)]
        if locked:
            cases.append((locked, "user"))
        for pdf, password in cases:
            with self.subTest(os.path.basename(pdf)):
                boxes, entries = MUPDF.geometry_outline(pdf, password)
                self.assertEqual(boxes, MUPDF.geometry(pdf, password))
                self.assertEqual(entries, MUPDF.outline(pdf, password))
                self.assertTrue(entries[0])
                rc, out, err = MUPDF._run_js(renderer._GEOMETRY_JS, pdf,
                                             password=password, args=("1",))
                said = _geometry_lines(out)
                self.assertIn("REPAIRED 0", said)
                self.assertEqual(said[-1], "OUTLINE-END")
        self.assertIsNotNone(locked, "mutool made no aes-128 copy")

    def test_p2_a_crash_in_the_walk_rereads_the_geometry(self):
        """p2: rc 139 and stdout cut at a 4,096-byte boundary inside the P
        lines (a native crash: a pipe's block-buffered stdout loses its
        tail): the boxes come from geometry() run again, the entries are
        None, and nothing says the document is damaged."""
        def crashed(rc, out, err):
            self.assertIn(b"OUTLINE-END", out)
            cut = out[:4096]
            self.assertNotIn(b"REPAIRED", cut)      # inside the P lines
            return 139, cut, err
        runs = _Runs(crashed)
        with mock.patch.object(renderer, "run_bytes", runs):
            boxes, entries = MUPDF.geometry_outline(VERIFY)
        self.assertEqual(boxes, MUPDF.geometry(VERIFY))
        self.assertIsNone(entries)
        self.assertEqual((runs.walks(), len(runs.argvs)), (1, 2))

    def test_p3_a_timeout_is_not_run_again(self):
        """p3: a timeout fails as geometry() does today -- no re-run: the
        walk's budget bounds it, so the timeout is the geometry's own."""
        runs = _Runs(lambda rc, out, err:
                     (-1, b"", "TIMED OUT after 120s: mutool"))
        with mock.patch.object(renderer, "run_bytes", runs):
            with self.assertRaises(DamagedDocument) as caught:
                MUPDF.geometry_outline(OUTLINE)
        self.assertIn("TIMED OUT", str(caught.exception))
        self.assertEqual(len(runs.argvs), 1)

    def test_p4_a_repair_line_and_the_repaired_flag(self):
        """p4: stderr says mutool repaired. With REPAIRED 0 the walk did
        it, after the pages were read clean: no warning, no second opinion.
        With REPAIRED 1, the verdict on a repaired reading (the second
        opinion asked): a recoverable DamagedDocument with the healthy
        boxes and the walk's outline on it (EOF 1.4). With no REPAIRED line
        at all: geometry() run again."""
        repair = "warning: repairing PDF document\n"
        expected = MUPDF.geometry(OUTLINE)
        for flag, agreed, runs_made in (("0", 0, 1), ("1", 1, 1),
                                        (None, 0, 2)):
            with self.subTest(flag=flag):
                def walked(rc, out, err, flag=flag):
                    self.assertIn(b"REPAIRED 0\n", out)
                    if flag is None:
                        out = out.replace(b"REPAIRED 0\n", b"")
                    else:
                        out = out.replace(b"REPAIRED 0\n",
                                          b"REPAIRED %s\n" % flag.encode())
                    return rc, out, err + repair
                runs = _Runs(walked)
                agree = []
                real_agree = MuPdfBackend._pages_agree

                def second_opinion(backend, *a, **k):
                    agree.append(a)
                    return real_agree(backend, *a, **k)
                with mock.patch.object(renderer, "run_bytes", runs), \
                        mock.patch.object(MuPdfBackend, "_pages_agree",
                                          second_opinion):
                    try:
                        boxes, entries = MUPDF.geometry_outline(OUTLINE)
                    except DamagedDocument as e:
                        self.assertEqual(flag, "1")
                        self.assertTrue(e.repaired and e.recoverable)
                        self.assertEqual(str(e), "outline.pdf: mutool had "
                                         "to repair it to read it")
                        boxes, entries = e.boxes, e.outline
                    else:
                        self.assertNotEqual(flag, "1")
                self.assertEqual(boxes, expected)
                self.assertEqual(len(agree), agreed)
                self.assertEqual(runs.scripts(), runs_made)
                self.assertEqual(entries is None, flag is None)

    _HEAD = ("PAGES 2\n"
             "P 1 0 0 612 792 0 0 612 792 0 0 612 792 0\n"
             "P 2 0 0 612 792 0 0 612 792 0 0 612 792 0\n"
             "REPAIRED 0\n"
             "O 0 0 it - - One\n"
             "O 1 -1 it - - Unresolved\n"
             "O 0 1 it - - Two\n")

    def _streamed(self, out):
        backend = object.__new__(MuPdfBackend)
        calls = []

        def run_js(script, pdf, args=(), **kw):
            calls.append(tuple(args))
            return 0, out, ""
        backend._run_js = run_js
        return backend, calls

    def test_p5_entries_only_after_outline_end(self):
        """p5: synthetic streams. geometry_outline's outline only when the
        walk said OUTLINE-END: after OUTLINE-FAILED, OUTLINE-CUT or with no
        marker it is None, the boxes kept. outline() reads each stream with
        the same one reader (outlines of damaged PDFs: an unresolved item
        is a hole, Unresolved's [1, 2))."""
        read = [(0, "One", 1, None), (0, "Two", 2, None)]
        for end, want in (("OUTLINE-END\n", read),
                          ("OUTLINE-FAILED\n", None),
                          ("OUTLINE-CUT\n", None),
                          ("", None)):
            out = self._HEAD + end
            with self.subTest(end=end.strip() or "no marker"):
                backend, calls = self._streamed(out)
                boxes, outline = backend.geometry_outline("/x.pdf")
                self.assertEqual(len(boxes), 2)
                self.assertEqual(outline and outline[0], want)
                if outline is not None:
                    self.assertEqual(outline[1].holes, ((1, 2),))
                # No marker at all is a crash: geometry() alone again.
                self.assertEqual(calls, [("1",)] if end else [("1",), ()])
                backend, calls = self._streamed(out)
                self.assertEqual(
                    backend.outline("/x.pdf"),
                    renderer._read_outline(renderer._script_lines(out)))

    def test_p6_the_walk_has_a_budget(self):
        """p6: a walk that would run ~10 s (400 entries, 25 ms each to
        resolve) is cut at WALK_BUDGET_S: OUTLINE-CUT, inside the budget
        plus a second, the boxes kept and the entries None."""
        expected = MUPDF.geometry(OUTLINE)
        budget = int(renderer.WALK_BUDGET_S * 1000)
        call = 'walkOutline(doc, %d);' % budget
        self.assertEqual(renderer._GEOMETRY_JS.count(call), 1)
        slow = r"""
var slowDoc = {
	loadOutline: function () {
		var items = [];
		for (var i = 0; i < 400; i++) items.push({title: "E" + i, uri: "#page=1"});
		return items;
	},
	resolveLink: function (u) {
		var spun = stopwatch();         // the script's own, counted time (J10)
		while (spun() < 25) { }
		return 0;
	}
};
"""
        outs = []
        real = MUPDF._run_js

        def run_js(*a, **k):
            got = real(*a, **k)
            outs.append(got[1])
            return got
        with mock.patch.object(renderer, "_GEOMETRY_JS",
                               slow + renderer._GEOMETRY_JS.replace(
                                   call, "walkOutline(slowDoc, %d);" % budget)), \
                mock.patch.object(MUPDF, "_run_js", run_js):
            began = time.monotonic()
            boxes, entries = MUPDF.geometry_outline(OUTLINE)
            took = time.monotonic() - began
        self.assertEqual(boxes, expected)
        self.assertIsNone(entries)
        self.assertEqual(_geometry_lines(outs[0])[-1], "OUTLINE-CUT")
        self.assertLess(took, renderer.WALK_BUDGET_S + 1.0)
        self.assertEqual(len(outs), 1)

    # A clock past any deadline from its second reading on: every budgeted
    # walk is cut at its first entry, and the geometry run's skip check (its
    # second reading) finds the run long past WALK_SKIP_S.
    _LATE = ("var lateClock = 0;\n"
             "Date.now = function () { return (lateClock++) * 1e9; };\n")
    # The same once the walk begins (the geometry run's call to it sets
    # `walking`), 0 before: the skip check, however often its clock is read,
    # finds no time gone, so the geometry run walks, and its budget cuts it.
    _LATE_WALK = ("var lateClock = 0, walking = false;\n"
                  "Date.now = function () {\n"
                  "\treturn walking ? (++lateClock) * 1e9 : 0;\n"
                  "};\n")

    def late_walk(self):
        """_GEOMETRY_JS under _LATE_WALK, its walk call setting `walking`."""
        call = "walkOutline(doc, %d);" % int(renderer.WALK_BUDGET_S * 1000)
        self.assertEqual(renderer._GEOMETRY_JS.count(call), 1)
        return self._LATE_WALK + renderer._GEOMETRY_JS.replace(
            call, "{ walking = true; %s }" % call)

    def test_p6_the_worker_walk_has_no_budget(self):
        """p6 (the review's F1): the worker's outline() walks with no
        deadline, as master's did -- with a clock past every deadline it
        still returns all of verify.pdf's 39 entries. The same clock cuts
        the geometry run's walk (so it does reach the scripts)."""
        whole = MUPDF.outline(VERIFY)
        self.assertEqual(len(whole[0]), 39)
        with mock.patch.object(renderer, "_OUTLINE_JS",
                               self._LATE + renderer._OUTLINE_JS):
            self.assertEqual(MUPDF.outline(VERIFY), whole)
        with mock.patch.object(renderer, "_GEOMETRY_JS", self.late_walk()):
            boxes, entries = MUPDF.geometry_outline(VERIFY)
            rc, out, err = MUPDF._run_js(renderer._GEOMETRY_JS, VERIFY,
                                         args=("1",))
        self.assertIsNone(entries)
        self.assertEqual(_geometry_lines(out)[-1], "OUTLINE-CUT")
        self.assertEqual(boxes, MUPDF.geometry(VERIFY))

    def test_p6_a_slow_read_skips_the_walk(self):
        """p6 (the rig's SD-4b): a geometry run already past WALK_SKIP_S
        when its pages are read skips the walk -- loadOutline() before the
        first item cannot be interrupted, 7.7 s over 9p on big20k --
        and says OUTLINE-SKIPPED: no O line, no entries (the worker reads the
        outline, once), the boxes kept, no re-run. A clock past the
        threshold from its second reading stands in for the slow drive."""
        runs = []
        real = MUPDF._run_js

        def run_js(*a, **k):
            got = real(*a, **k)
            runs.append(got[1])
            return got
        with mock.patch.object(renderer, "_GEOMETRY_JS",
                               self._LATE + renderer._GEOMETRY_JS), \
                mock.patch.object(MUPDF, "_run_js", run_js):
            boxes, entries = MUPDF.geometry_outline(VERIFY)
        said = _geometry_lines(runs[0])
        self.assertEqual(said[-1], "OUTLINE-SKIPPED")
        self.assertFalse([line for line in said if line.startswith("O ")])
        self.assertIsNone(entries)
        self.assertEqual(len(runs), 1)
        self.assertEqual(boxes, MUPDF.geometry(VERIFY))

    def test_p6_a_backward_step_does_not_lengthen_the_walk(self):
        """J10 in the walk: a scripted clock -- 100 ms an entry from the
        walk's loadOutline on, 0 before, and a step back of 2.5 s at the
        20th entry, as the VM's clock steps -- over a 400-entry outline
        that resolves at once: the walk is cut after 51 entries, 5 s of
        counted time, the step's entry counting 0 (no step: 50). Revert (a
        deadline, Date.now() + budget): 75, the budget plus the step."""
        budget = int(renderer.WALK_BUDGET_S * 1000)
        call = "walkOutline(doc, %d);" % budget
        self.assertEqual(renderer._GEOMETRY_JS.count(call), 1)
        self.assertEqual(budget, 5000)
        stepped = r"""
var walking = false, entries = 0;
Date.now = function () {
	if (!walking) return 0;
	entries++;
	return 100 * entries - (entries >= 20 ? 2500 : 0);
};
var quickDoc = {
	loadOutline: function () {
		walking = true;
		var items = [];
		for (var i = 0; i < 400; i++) items.push({title: "E" + i, uri: "#page=1"});
		return items;
	},
	resolveLink: function (u) { return 0; }
};
"""
        script = stepped + renderer._GEOMETRY_JS.replace(
            call, "walkOutline(quickDoc, %d);" % budget)
        rc, out, err = MUPDF._run_js(script, OUTLINE, args=("1",))
        said = _geometry_lines(out)
        self.assertEqual(said[-1], "OUTLINE-CUT", err)
        self.assertEqual(len([line for line in said if line.startswith("O ")]),
                         51)

    def test_p6_a_backward_step_does_not_hide_a_slow_read(self):
        """J10 in the skip check: a scripted clock that reads 0 before the
        open, 1.5 s after it, 4 s after the first page and then 1.5 s again
        (a step back of 2.5 s) -- a read 4 s long by counted time whose
        clock says 1.5 s at the check: OUTLINE-SKIPPED, no O line. Revert
        (Date.now() - geometryBegan): 1.5 s, under WALK_SKIP_S, so it
        walks."""
        self.assertEqual(int(renderer.WALK_SKIP_S * 1000), 3000)
        stepped = r"""
var readings = 0;
Date.now = function () {
	var k = readings++;
	return k === 0 ? 0 : k === 2 ? 4000 : 1500;
};
"""
        rc, out, err = MUPDF._run_js(stepped + renderer._GEOMETRY_JS, VERIFY,
                                     args=("1",))
        said = _geometry_lines(out)
        self.assertEqual(said[-1], "OUTLINE-SKIPPED", err)
        self.assertFalse([line for line in said if line.startswith("O ")])

    def test_p6_every_script_clock_is_counted_time(self):
        """J10's sweep (DRY): `function stopwatch` once in renderer.py, in
        _FORWARD_TIME_JS, which the three scripts that measure time splice
        once each; and no script of renderer.py reads Date.now() outside
        it. Revert: any deadline or difference read from Date.now()."""
        with open(os.path.join(CORE, "renderer.py"), encoding="utf-8") as fh:
            source = fh.read()
        self.assertEqual(source.count("function stopwatch"), 1)
        fragment = renderer._FORWARD_TIME_JS
        for script in (renderer._GEOMETRY_JS, renderer._OUTLINE_JS,
                       renderer._PICTURES_JS):
            self.assertEqual(script.count(fragment), 1)
        scripts = {name: value for name, value in vars(renderer).items()
                   if name.endswith("_JS") and isinstance(value, str)}
        self.assertGreater(len(scripts), 10)
        for name, script in scripts.items():
            self.assertNotIn("Date.now", script.replace(fragment, ""), name)

    def test_p7_the_count_reads_only_p_lines(self):
        """p7: LoadProgress on the new stream, split at every byte, counts
        exactly as on today's stream; no REPAIRED, O or OUTLINE-* line is
        ever counted."""
        rc, out, err = MUPDF._run_js(renderer._GEOMETRY_JS, VERIFY,
                                     args=("1",))
        new = out.encode("utf-8")
        today = b"".join(line + b"\n" for line in new.split(b"\n")
                         if line.startswith((b"PAGES", b"P ")))
        self.assertIn(b"\nO ", new)
        self.assertIn(b"OUTLINE-END", new)

        def final(pieces):
            progress = renderer.LoadProgress(lambda done, total: None,
                                             every=0)
            got = None
            for piece in pieces:
                got = progress.feed(piece) or got
            return got
        want = final([today])
        self.assertEqual(want, (70, 70))
        for i in range(len(new) + 1):
            self.assertEqual(final([new[:i], new[i:]]), want, i)
        # Cut after page 20: whatever follows that is not a P line counts
        # for nothing.
        lines = new.split(b"\n")
        p20 = lines.index(next(l for l in lines if l.startswith(b"P 20 ")))
        tail = [l for l in lines if l.startswith((b"REPAIRED", b"O ",
                                                  b"OUTLINE"))]
        self.assertGreater(len(tail), 10)
        stream = b"\n".join(lines[:p20 + 1] + tail) + b"\n"
        self.assertEqual(final([stream]), (20, 70))

    def test_p15_one_walk_one_verdict(self):
        """p15 (DRY): `function walkOutline` once in the source, spliced
        into both scripts and into no save script; the save walk _WALK_JS
        as it was at 3408fb7 but for its Page held in `pg` (class-1 (A),
        2026-11-25), its marks only (isMark, hidden-marks rev 3b,
        2026-11-26) and the page's transform handed to readMark (R-RECT,
        2026-12-04); geometry() is geometry_outline(walk=False)'s boxes, by
        source and on the fixtures."""
        with open(os.path.join(CORE, "renderer.py"), encoding="utf-8") as fh:
            source = fh.read()
        self.assertEqual(source.count("function walkOutline"), 1)
        for script in (renderer._GEOMETRY_JS, renderer._OUTLINE_JS):
            self.assertIn("function walkOutline", script)
        for script in (renderer._RECORDS_JS, renderer._FLUSH_JS):
            self.assertNotIn("walkOutline", script)
        import hashlib
        self.assertEqual(
            hashlib.sha256(renderer._WALK_JS.encode("utf-8")).hexdigest(),
            "ffae5d3546bae6f65547cd03602ab75c78221710ee9e4100afb4c12ba469097f")
        import ast
        tree = ast.parse(source)
        mupdf = next(n for n in tree.body if isinstance(n, ast.ClassDef)
                     and n.name == "MuPdfBackend")
        geometry = next(n for n in mupdf.body
                        if isinstance(n, ast.FunctionDef)
                        and n.name == "geometry")
        body = [n for n in geometry.body
                if not (isinstance(n, ast.Expr)
                        and isinstance(n.value, ast.Constant))]
        self.assertEqual(
            [ast.unparse(n) for n in body],
            ["return self.geometry_outline(pdf, password, progress, "
             "walk=False)[0]"])
        self.assertNotIn("geometry_outline", [
            n.name for c in tree.body if isinstance(c, ast.ClassDef)
            and c.name in ("Backend", "PopplerBackend")
            for n in c.body if isinstance(n, ast.FunctionDef)])
        for pdf in (OUTLINE, VERIFY, SLIDES, INHERITED, ROTATED):
            with self.subTest(os.path.basename(pdf)):
                self.assertEqual(
                    MUPDF.geometry(pdf),
                    MUPDF.geometry_outline(pdf, walk=False)[0])



# ------------------------------------------------- explicit tool paths
#
# The settings' *_path keys (toolpath/design.md, Round 2): on Windows a path
# inside WSL runs there; off Windows a Windows path is refused before any
# probe; every refusal line true. Rows tp1-tp6 and tp10; tp4's viewer half
# and tp7 are tools/harness/toolpath_probe.py, tp8-tp9 test_wiring.

# WSL's stderr for a file it could not run, as the rig captured it from
# Windows (toolpath/f2/cap-raw.txt, base64 decoded), and its version answer.
_EXECVPE_MISSING = (b"<3>WSL (3961526 - Relay) ERROR: CreateProcessCommon:881: "
                    b"execvpe(/usr/bin/nope) failed: No such file or "
                    b"directory\n")
_EXECVPE_DENIED = (b"<3>WSL (3961545 - Relay) ERROR: CreateProcessCommon:881: "
                   b"execvpe(/etc/hostname) failed: Permission denied\n")
_VSOCK = b"<3>WSL (2710715 - ) ERROR: UtilAcceptVsock:281: accept4 failed 110\n"
_VERSION = b"mutool version 1.23.10\n"
_NOT_FOUND = (None, b"", b"", "could not be started: FileNotFoundError: x")


def _in_world(path, folders=()):
    """F-seam (xplat-fix part 2, F.3 item 12): is `path` one a faked world
    may look at on the disk -- under the temp folder (the rows' own) or
    one of `folders`, or not an absolute host path at all (a Windows
    path's text)? A host file -- the host's /usr/bin/mutool, a home's
    ~/.local/bin -- is not."""
    path = str(path)
    if not path.startswith("/"):
        return True
    roots = [os.path.realpath(tempfile.gettempdir())] + [
        os.path.realpath(folder) for folder in folders]
    real = os.path.realpath(path)
    return any(real == root or real.startswith(root.rstrip("/") + "/")
               for root in roots)


def _seam_isfile(real_isfile, answered=lambda path: None, folders=()):
    """A world's os.path.isfile: `answered(path)` decides when it says
    True or False; else a path in the world is read for real, and any
    other raises -- no faked world touches a host file (F-seam)."""
    def isfile(path):
        said = answered(path)
        if said is not None:
            return said
        if _in_world(path, folders):
            return real_isfile(path)
        raise AssertionError("F-seam: a faked world looked at the host's "
                             "%r" % (path,))
    return isfile


def _world_dirs(platform_name, name):
    """A faked world's candidate folders: the constant's, never expanded
    (a home's ~/.local/bin is never read)."""
    return list(renderer._CANDIDATE_DIRS.get(platform_name, []))


class _Answers:
    """renderer.run_raw, faked: each `argv` (with its -v) answered as
    given, every other one as a program that is not there; every call
    recorded."""

    def __init__(self, answers):
        self.answers = {tuple(k): v for k, v in answers}
        self.calls = []

    def __call__(self, argv, timeout=120):
        self.calls.append(list(argv))
        return self.answers.get(tuple(argv), _NOT_FOUND)


@contextlib.contextmanager
def _on(platform_name, answers=(), release=None):
    """sys.platform as `platform_name`, run_raw answering `answers`,
    platform.release() as given; yields (runs, lines, asks of WSL's
    default distribution -- the tool map's cross step's spawn)."""
    runs = _Answers(answers)
    lines = io.StringIO()
    asked = []
    # The spawn's walk sees what run_raw answers as there, and nothing else:
    # a program it answers as not there (FileNotFoundError) is on no PATH --
    # never the host's own (WSL hands the Windows PATH to Linux), since a
    # seen file's FileNotFoundError is a launch error (the review of
    # 172929e, F1).
    seen = {tuple(argv[:-1]) for argv, answer in answers
            if answer is not _NOT_FOUND and argv[-1:] == ["-v"]}
    # The same for the candidate folders: a tool file there that run_raw
    # does not answer is not there (a FileNotFoundError of a file isfile
    # saw is a launch error too).
    real_isfile = os.path.isfile
    candidates = {os.path.join(folder, name)
                  for folders in renderer._CANDIDATE_DIRS.values()
                  for folder in folders
                  for name in ("mutool", "pdftoppm", "pdfinfo", "pdftotext",
                               "pdftocairo", "synctex")}

    def answered(path):
        if path in candidates:
            return (path,) in seen
        return None
    # The host's search seams faked too (F-seam): the candidate folders the
    # constant's, the walk none -- spawn_sees answers from `seen`.
    patches = [mock.patch.object(sys, "platform", platform_name),
               mock.patch.object(renderer, "run_raw", runs),
               mock.patch.object(renderer, "spawn_sees",
                                 lambda exe: exe if (exe,) in seen else None),
               mock.patch.object(renderer, "_candidate_dirs", _world_dirs),
               mock.patch.object(renderer, "_exec_path", lambda name: []),
               mock.patch.object(renderer.os.path, "isfile",
                                 _seam_isfile(real_isfile, answered))]
    if release is not None:
        patches.append(mock.patch.object(renderer.platform, "release",
                                         lambda: release))
    with contextlib.ExitStack() as stack:
        for patch in patches:
            stack.enter_context(patch)
        stack.enter_context(contextlib.redirect_stdout(lines))
        yield runs, lines, asked
        asked.extend(1 for argv in runs.calls
                     if argv[:3] == ["wsl.exe", "-e", "/bin/sh"])


#: The tool map: every WSL argv names its distribution (R-VALUE).
_UBUNTU = "Ubuntu-24.04"
_WSL_MUTOOL = (["wsl.exe", "-d", _UBUNTU, "-e", "/usr/bin/mutool", "-v"],
               (0, b"", _VERSION, None))
#: The remedy of a set path that does not work, by platform: on Windows the
#: tool map's R-AUTO may go on to the other side's tool, so no promise.
#: On Windows the remedy names the palette command (the tool map's R-TEXT,
#: "entry wrong"; the command arrives in step 6).
_FIX_WIN = " Fix or clear that setting (PdfPane: Choose the tools\u2026)."


class TestToolPaths(unittest.TestCase):
    """find_tool with an explicit path, on every platform."""

    def test_tp1_a_wsl_path_on_windows_runs_inside_wsl(self):
        """tp1, under the tool map: on Windows "/usr/bin/mutool" as a
        distribution's entry is probed as `wsl.exe -d <it> -e
        /usr/bin/mutool -v` -- the only argv that answers here -- and its
        version is read from stderr, where the rig saw mutool print it."""
        with _on("win32", [_WSL_MUTOOL]) as (runs, lines, asked):
            spec = find_tool("mutool", override_path="/usr/bin/mutool",
                             distro=_UBUNTU)
        self.assertIsNotNone(spec, lines.getvalue())
        self.assertEqual((spec.argv, spec.mode, spec.distro),
                         (_WSL_MUTOOL[0][:-1], "wsl", _UBUNTU))
        self.assertEqual(runs.calls, [_WSL_MUTOOL[0]])
        self.assertEqual(lines.getvalue(), "")

    def test_tp2_a_unc_path_runs_in_its_distribution(self):
        """tp2, under the tool map: \\wsl.localhost and //wsl.localhost
        paths run in the distribution they name (-d, whose case WSL
        ignores), asking no default distribution; the spec's distribution
        is its argv's."""
        for path, named in (
                (r"\\wsl.localhost\Ubuntu-24.04\usr\bin\mutool", _UBUNTU),
                ("//wsl.localhost/ubuntu-24.04/usr/bin/mutool",
                 "ubuntu-24.04")):
            with self.subTest(path=path):
                argv = ["wsl.exe", "-d", named, "-e", "/usr/bin/mutool"]
                with _on("win32", [(argv + ["-v"], _WSL_MUTOOL[1])]) as \
                        (runs, lines, asked):
                    spec = find_tool("mutool", override_path=path)
                self.assertIsNotNone(spec, lines.getvalue())
                self.assertEqual(spec.argv, argv)
                self.assertEqual(spec.distro, named)
                self.assertEqual(asked, [])

    def test_tp3_why_a_wsl_path_did_not_answer(self):
        """tp3, through detect_backend (_gather, no caller's report): each
        failure says what is true -- the file WSL could not run (its own
        reason; a reason other than "not there" reads as a native launch
        error does, Re-check R2), WSL not started (a vsock line on stderr:
        `failed`, no remedy), WSL's own UTF-16 diagnostic on stdout
        (`wsl_said`: WSL's words, no remedy), or a program that ran and is
        not mutool -- each naming the distribution it ran in (the tool
        map's -d). The whole line, each (R3-10a)."""
        utf16 = "The Windows Subsystem for Linux has not been enabled." \
            .encode("utf-16-le")
        nope = r"\\wsl.localhost\Ubuntu\usr\bin\nope"
        argv = ["wsl.exe", "-d", "Ubuntu", "-e", "/usr/bin/nope", "-v"]
        subject = "PdfPane: mutool_path is set to %r, " % nope
        for answer, line in (
                ((1, b"", _EXECVPE_MISSING, None),
                 subject + "a path inside WSL; WSL could not run it in "
                 "Ubuntu: No such file or directory." + _FIX_WIN),
                ((1, b"", _EXECVPE_DENIED, None),
                 subject + "a path inside WSL, which could not be started "
                 "(WSL: Permission denied)." + _FIX_WIN),
                ((1, b"", _VSOCK, None),
                 subject + "a path inside WSL, but WSL could not be started: "
                 "<3>WSL (2710715 - ) ERROR: UtilAcceptVsock:281: accept4 "
                 "failed 110."),
                ((1, utf16, b"", None),
                 subject + "and WSL could not be asked for it: The Windows "
                 "Subsystem for Linux has not been enabled."),
                ((0, b"", b"something else\n", None),
                 subject + "a path inside WSL, which runs in Ubuntu, but is "
                 "not mutool." + _FIX_WIN)):
            with self.subTest(line=line[48:100]):
                with _on("win32", [(argv, answer)]) as (runs, lines, asked):
                    with self.assertRaises(RendererError):
                        detect_backend("mupdf", overrides={"mutool": nope})
                self.assertEqual(lines.getvalue(), line + "\n")

    def test_tp4_siblings_on_the_overrides_side(self):
        """tp4: on Windows a WSL pdftoppm_path's siblings are derived inside
        WSL -- a UNC path translated first -- with os.path as ntpath, and
        nothing looked for: isfile and every spawn would raise."""
        def never(*a, **k):
            raise AssertionError("touched: %r" % (a,))
        fake_os = mock.Mock(wraps=os)
        fake_os.path = mock.Mock(wraps=ntpath)
        fake_os.path.isfile = never
        names = ("pdfinfo", "pdftotext", "pdftocairo")
        unc = "//wsl.localhost/Ubuntu-24.04/opt/pdfpane-nowhere/"
        # The tool map (the review's F2): a WSL UNC's siblings keep its
        # spelling, so each still names its distribution; a bare /R (a
        # distribution's map entry) stays inside WSL as before.
        for pdftoppm, folder in (
                ("/opt/pdfpane-nowhere/pdftoppm", "/opt/pdfpane-nowhere/"),
                (unc + "pdftoppm", unc),
                (unc.replace("/", "\\") + "pdftoppm",
                 unc.replace("/", "\\"))):
            with self.subTest(pdftoppm=pdftoppm):
                with mock.patch.object(sys, "platform", "win32"), \
                        mock.patch.object(renderer, "os", fake_os), \
                        mock.patch.object(renderer, "run_raw", never), \
                        mock.patch.object(renderer, "run", never):
                    got = renderer.sibling_paths(pdftoppm, names)
                self.assertEqual(got, {n: folder + n for n in names})

    def test_tp4b_a_derived_sibling_is_said_under_pdftoppm_path(self):
        """tp4b: a failing derived pdfinfo is said as what it is -- pdfinfo,
        beside pdftoppm_path -- never under a pdfinfo_path that does not
        exist; a missing optional pdftocairo says nothing."""
        written = "/usr/bin/pdftoppm"
        overrides = {
            name: renderer.ToolPath(path, "wsl_pdftoppm_paths", written,
                                    entry=_UBUNTU)
            for name, path in (("pdftoppm", written),
                               ("pdfinfo", "/usr/bin/pdfinfo"),
                               ("pdftotext", "/usr/bin/pdftotext"),
                               ("pdftocairo", "/usr/bin/pdftocairo"))}
        overrides["pdftoppm"] = renderer.ToolPath(
            written, "wsl_pdftoppm_paths", entry=_UBUNTU)
        ok = (0, b"", b"pdftoppm version 24.02.0\n", None)
        with _on("win32", [(["wsl.exe", "-d", _UBUNTU, "-e", written, "-v"],
                            ok)]) as (runs, lines, asked):
            self.assertIsNone(renderer._gather(renderer._POPPLER_TOOLS,
                                               overrides, distro=_UBUNTU))
        self.assertIn("PdfPane: pdfinfo, beside wsl_pdftoppm_paths' "
                      "Ubuntu-24.04 entry ('/usr/bin/pdftoppm'), is "
                      "'/usr/bin/pdfinfo', a path inside WSL",
                      lines.getvalue())
        self.assertNotIn("pdfinfo_path", lines.getvalue())
        backend = mock.Mock(mode="wsl", tools={})
        with _on("win32") as (runs, lines, asked):
            renderer._add_optional(backend, ["pdftocairo"], overrides,
                                   distro=_UBUNTU)
        self.assertEqual(lines.getvalue(), "")
        self.assertEqual(backend.tools, {})

    def test_tp5_a_windows_path_off_windows(self):
        """tp5: on macOS, Linux and Linux inside WSL a drive path or a UNC
        path is refused before any probe, each platform with its own
        line."""
        for platform_name, release, said in (
                ("darwin", None, "Sublime runs on macOS here: give mutool's "
                 "path on this Mac (e.g. /opt/homebrew/bin/mutool)"),
                ("linux", "6.8.0-generic", "Sublime runs on Linux here: give "
                 "mutool's path on this system (e.g. /usr/bin/mutool)"),
                ("linux", "6.18.58.1-microsoft-standard-WSL2", "Sublime runs "
                 "inside WSL here, where a Windows program cannot open "
                 "PdfPane's paths: give mutool's path inside WSL (e.g. "
                 "/usr/bin/mutool)")):
            for path in (r"C:\x\mutool.exe", r"\\server\share\mutool"):
                with self.subTest(platform=platform_name, release=release,
                                  path=path):
                    with _on(platform_name, release=release or "0") as \
                            (runs, lines, asked):
                        spec = find_tool("mutool", override_path=path)
                    self.assertIsNone(spec)
                    self.assertEqual(runs.calls, [])
                    self.assertIn("a Windows path; " + said,
                                  lines.getvalue())

    def test_tp6_a_windows_program_given_as_a_root_path(self):
        """tp6: on Windows "/mnt/c/Tools/mutool.exe" is a Windows program
        seen from WSL -- refused, with its Windows path, no probe; a
        drive-relative "/Program Files/MuPDF/mutool.exe" is probed natively,
        as before."""
        with _on("win32") as (runs, lines, asked):
            self.assertIsNone(find_tool(
                "mutool", override_path="/mnt/c/Tools/mutool.exe"))
        self.assertEqual(runs.calls, [])
        self.assertIn("a Windows program seen from WSL; give its Windows "
                      r"path: C:\Tools\mutool.exe", lines.getvalue())
        native = "/Program Files/MuPDF/mutool.exe"
        with _on("win32", [([native, "-v"], (0, b"", _VERSION, None))]) as \
                (runs, lines, asked):
            spec = find_tool("mutool", override_path=native)
        self.assertIsNotNone(spec, lines.getvalue())
        self.assertEqual((spec.argv, spec.mode), ([native], "native"))

    def test_tp11_wsl_exe_not_started_said_once(self):
        """tp11 (C3-1): a launch error of wsl.exe itself is said once, as
        run_raw's OSError -- never "could not be started: could not be
        started"."""
        denied = (None, b"", b"", "could not be started: PermissionError: "
                  "[WinError 5] Access is denied")
        for answers, said in (
                ([(_WSL_MUTOOL[0], denied)],
                 "PermissionError: [WinError 5] Access is denied"),
                ((), "FileNotFoundError: x")):
            with self.subTest(said=said):
                with _on("win32", answers) as (runs, lines, asked):
                    self.assertIsNone(find_tool(
                        "mutool", override_path="/usr/bin/mutool",
                        distro=_UBUNTU))
                self.assertEqual(lines.getvalue().count("could not be "
                                                        "started"), 1)
                # wsl.exe's own launch error is a failure, said with no
                # remedy; wsl.exe not there is a refusal (R3-10a, F6 b).
                end = "." if said.startswith("Permission") else "." + \
                    _FIX_WIN
                self.assertEqual(
                    lines.getvalue(),
                    "PdfPane: mutool_path is set to '/usr/bin/mutool', a "
                    "path inside WSL, but WSL could not be started: %s%s\n"
                    % (said, end))

    def test_tp12_a_killed_probe_is_no_claim_about_the_file(self):
        """tp12 (C3-3): a probe stopped by a kill through wsl.exe -- its 9
        or 15 -- is said as that, never as "does not run as mutool", and is
        a failure in the report (asked again), not "no such tool". A native
        kill (rc < 0) is the set path's to fix since xplat-fix part 2 (its
        call 1, option A of question 2, a deliberate flip): "which could
        not be used (it ended by SIGKILL before it answered)", the remedy,
        the KILLED Reason in the report."""
        with _on("linux", [(["/opt/x/mutool", "-v"], (-9, b"", b"", None))],
                 release="6.8.0-generic") as (runs, lines, asked):
            report = []
            self.assertIsNone(find_tool("mutool",
                                        override_path="/opt/x/mutool",
                                        report=report))
        self.assertEqual(lines.getvalue(), (
            "PdfPane: mutool_path is set to '/opt/x/mutool', which could not "
            "be used (it ended by SIGKILL before it answered). Fix or clear "
            "that setting (PdfPane: Choose the tools…); PdfPane will not fall "
            "back to a different mutool.\n"))
        self.assertEqual(report, ["ended by SIGKILL before it answered"])
        self.assertEqual((report[0].killed, report[0].stage), (9, "run"))
        wsl = "/usr/bin/mutool"
        for platform_name, path, argv, rc, said, distro in (
                ("win32", wsl, _WSL_MUTOOL[0], 9,
                 "a path inside WSL, whose probe ended with exit 9 before it "
                 "answered, which is how WSL reports a kill", _UBUNTU),
                ("win32", wsl, _WSL_MUTOOL[0], 15,
                 "a path inside WSL, whose probe ended with exit 15 before "
                 "it answered, which is how WSL reports a kill", _UBUNTU)):
            with self.subTest(platform=platform_name, rc=rc):
                report = []
                with _on(platform_name, [(argv, (rc, b"", b"", None))],
                         release="6.8.0-generic") as (runs, lines, asked):
                    self.assertIsNone(find_tool("mutool", override_path=path,
                                                report=report,
                                                distro=distro))
                # A failure: said with no remedy, asked again (R3-10a).
                self.assertEqual(lines.getvalue(),
                                 "PdfPane: mutool_path is set to %r, %s.\n"
                                 % (path, said))
                self.assertNotIn("Fix or clear", lines.getvalue())
                self.assertNotIn("does not run as", lines.getvalue())
                self.assertEqual(report, ["exited with code %d" % rc])

    def test_tp13_a_long_prefix_wsl_unc_path(self):
        r"""tp13 (C3-4): \\?\UNC\wsl.localhost\... and \\?\UNC\wsl$\...
        are WSL UNC paths: they run inside the distribution they name (-d,
        the tool map), and their siblings are derived there with nothing
        looked for."""
        def never(*a, **k):
            raise AssertionError("touched: %r" % (a,))
        for path, named in (
                (r"\\?\UNC\wsl.localhost\Ubuntu-24.04\usr\bin\mutool",
                 _UBUNTU),
                (r"\\?\UNC\wsl$\ubuntu-24.04\usr\bin\mutool", "ubuntu-24.04")):
            with self.subTest(path=path):
                with mock.patch.object(sys, "platform", "win32"):
                    self.assertTrue(renderer.is_wsl_override(path))
                argv = ["wsl.exe", "-d", named, "-e", "/usr/bin/mutool"]
                with _on("win32", [(argv + ["-v"], _WSL_MUTOOL[1])]) as \
                        (runs, lines, asked):
                    spec = find_tool("mutool", override_path=path)
                self.assertIsNotNone(spec, lines.getvalue())
                self.assertEqual((spec.argv, spec.mode, spec.distro),
                                 (argv, "wsl", named))
                self.assertEqual(asked, [])
                with mock.patch.object(sys, "platform", "win32"), \
                        mock.patch.object(renderer.os.path, "isfile", never):
                    self.assertEqual(
                        renderer.sibling_paths(path, ("pdfinfo",)),
                        {"pdfinfo": path[:-len("mutool")] + "pdfinfo"})

    def test_tp10_native_paths_as_before(self):
        """tp10 (a pin): a native path on each platform is probed as itself
        and found native; one that does not answer prints today's line --
        on Windows without its promise of no fallback (the tool map's
        R-AUTO)."""
        for platform_name, path in (("win32", r"C:\Tools\mutool.exe"),
                                    ("win32", "mutool.exe"),
                                    ("linux", "/usr/local/bin/mutool"),
                                    ("darwin", "/opt/homebrew/bin/mutool")):
            with self.subTest(platform=platform_name, path=path):
                with _on(platform_name, [([path, "-v"],
                                          (0, b"", _VERSION, None))],
                         release="6.8.0-generic") as (runs, lines, asked):
                    spec = find_tool("mutool", override_path=path)
                self.assertEqual((spec.argv, spec.mode), ([path], "native"))
                with _on(platform_name, release="6.8.0-generic") as \
                        (runs, lines, asked):
                    self.assertIsNone(find_tool("mutool", override_path=path))
                fix = _FIX_WIN if platform_name == "win32" else \
                    _fix("mutool")
                self.assertEqual(
                    lines.getvalue(),
                    "PdfPane: mutool_path is set to %r, which does not run "
                    "as mutool.%s\n" % (path, fix))



# ----------------------------------------------- tool trouble on every surface
#
# What kept a tool from being used, carried from the probe (synctex-status
# design.md, Round 3, R3-10): the kinds of a probe's reasons, the trouble
# entries and their lines, the composed no-renderer text, the timeouts and
# the bare-name WSL candidate (Q3). Rows tp16, tp17, tp19, tp21-tp23 and
# q3a-q3e; the viewer's and the surfaces' rows are
# tools/harness/tool_trouble_probe.py, tp20 and tp24-tp25 test_wiring.
#
# WSL's answers are the captured bytes: the execvpe line of a file WSL does
# not have (synctex-status/capture, `wsl.exe -e pdfpane-no-such-tool -v`,
# rc 1). The capture was made through interop from inside WSL; the same
# bare-name line from Windows is expected, not measured (the toolpath rig
# measured that shape for path forms from Windows). The no-distribution
# diagnostic is tests/fixtures/wsl-nodistro.stdout at rc 4294967295 (his
# machine's bytes); that a bare-name probe with no default distribution
# prints the same class of UTF-16 diagnostic is assumed, not measured
# (R3-11: making it would touch his distributions).

_NODISTRO = (4294967295,
             open(os.path.join(FIXTURES, "wsl-nodistro.stdout"), "rb").read(),
             b"", None)
_NODISTRO_SAID = ("Es ist keine Distribution mit dem angegebenen Namen "
                  "vorhanden (WSL_E_DISTRO_NOT_FOUND)")
_TIMEOUT = (-1, b"", b"", "timed out")
def _fix(name):
    """The remedy of a set path that does not work, off Windows (V2, xplat-
    fix part 1): the palette command for the tools it chooses (mutool and
    synctex), then no fallback."""
    choose = " (PdfPane: Choose the tools\u2026)" \
        if name in ("mutool", "synctex") else ""
    return (" Fix or clear that setting%s; PdfPane will not fall back to a "
            "different %s." % (choose, name))


def wsl_absent(name):
    """`wsl.exe -e <name> -v` for a tool WSL does not have: the captured
    answer, the name put in (R3-10, F8). Passed explicitly by the rows
    that mean "WSL present, the tool absent"; _on's default stays wsl.exe
    itself absent (Re-check R4)."""
    return (1, b"", b"<3>WSL (778773 - Relay) ERROR: CreateProcessCommon:881: "
            b"execvpe(%s) failed: No such file or directory\n"
            % name.encode(), None)


def _wsl(name, distro="Debian"):
    """A tool's -v probe inside WSL's `distro` (the tool map's -d)."""
    return ["wsl.exe", "-d", distro, "-e", name, "-v"]


def _plain(entries):
    """Every field of every entry a plain str or None."""
    return all(type(field) in (str, type(None))
               for entry in entries for field in entry)


class TestToolTrouble(unittest.TestCase):
    """The trouble entries and every line made from them, headless. WSL
    rows run in a named distribution (the tool map: Debian's entry, or a
    \\\\wsl.localhost path)."""

    def _entries(self, platform_name, override, answers=(), release=None,
                 name="mutool", distro=None):
        """find_tool for `override` on `platform_name` (`distro`: as that
        distribution's entry): (spec, trouble, report, console)."""
        trouble, report = [], []
        with _on(platform_name, answers, release=release or "6.8.0-generic") \
                as (runs, lines, asked):
            spec = find_tool(name, override_path=override, report=report,
                             trouble=trouble, distro=distro)
        return spec, trouble, report, lines.getvalue()

    def assertEntry(self, got, name, setting, written, line, kind):
        spec, trouble, report, console = got
        self.assertIsNone(spec)
        self.assertEqual(trouble, [(name, setting, written, line, kind)])
        self.assertTrue(_plain(trouble), trouble)
        self.assertEqual(console, line + "\n")
        for old in ("install", "not found", 'set "synctex_path"',
                    "NOT FOUND", "Searched", "killed by signal",
                    "could not be started: timed out"):
            self.assertNotIn(old, line)
        if kind not in ("refused", "unstartable"):
            self.assertNotIn("Fix or clear", line)
        if kind in ("wsl_said", "file"):
            for old in ("did not answer", "may be installed", "estart",
                        "looks again"):
                self.assertNotIn(old, line)

    def test_tp16_refused(self):
        """tp16 `refused`: A (a missing native file), N (a program that is
        not the tool), R (a Windows path off Windows), the WSL execvpe
        "No such file", and wsl.exe itself absent (F6 b): no failure in
        the probe's own reasons, so the state is absent and the line ends
        with the remedy."""
        nope, true = "/usr/bin/nope", "/opt/x/true"
        fix = _fix("mutool")
        for label, got, path, why, end in (
                ("A", self._entries("linux", nope), nope,
                 "which does not run as mutool", fix),
                ("N", self._entries("linux", true,
                                    [([true, "-v"], (0, b"", b"", None))]),
                 true, "which does not run as mutool", fix),
                ("R", self._entries("linux", "C:\\tools\\mutool.exe"),
                 "C:\\tools\\mutool.exe",
                 "a Windows path; Sublime runs on Linux here: give mutool's "
                 "path on this system (e.g. /usr/bin/mutool)", fix),
                ("WSL execvpe", self._entries(
                    "win32", nope, [(_wsl(nope), (1, b"", _EXECVPE_MISSING,
                                                  None))], distro="Debian"),
                 nope, "a path inside WSL; WSL could not run it in Debian: "
                 "No such file or directory", _FIX_WIN),
                ("wsl.exe absent", self._entries("win32", nope,
                                                 distro="Debian"), nope,
                 "a path inside WSL, but WSL could not be started: "
                 "FileNotFoundError: x", _FIX_WIN)):
            with self.subTest(label):
                self.assertEntry(got, "mutool", "mutool_path", path,
                                 "PdfPane: mutool_path is set to %r, %s.%s"
                                 % (path, why, end), "refused")
                self.assertEqual([r for r in got[2] if renderer.is_failure(r)],
                                 [], "absent, as today")

    def test_tp16_failed(self):
        """tp16 `failed`: WSL not started (vsock), a timeout at rc -1, and a
        wsl.exe launch error through a WSL path: a failure, asked again,
        said with no remedy."""
        nope = "/usr/bin/nope"
        denied = (None, b"", b"", "could not be started: PermissionError: "
                  "[WinError 5] Access is denied")
        for label, got, path, why in (
                ("vsock", self._entries("win32", nope,
                                        [(_wsl(nope), (1, b"", _VSOCK, None))],
                                        distro="Debian"),
                 nope, "a path inside WSL, but WSL could not be started: "
                 "<3>WSL (2710715 - ) ERROR: UtilAcceptVsock:281: accept4 "
                 "failed 110"),
                ("timeout", self._entries("linux", "/opt/x/mutool",
                                          [(["/opt/x/mutool", "-v"],
                                            _TIMEOUT)]),
                 "/opt/x/mutool", "and PdfPane stopped its probe after 20 s"),
                ("wsl.exe launch error", self._entries(
                    "win32", "/usr/bin/mutool",
                    [(_wsl("/usr/bin/mutool"), denied)], distro="Debian"),
                 "/usr/bin/mutool",
                 "a path inside WSL, but WSL could not be started: "
                 "PermissionError: [WinError 5] Access is denied")):
            with self.subTest(label):
                self.assertEntry(got, "mutool", "mutool_path", path,
                                 "PdfPane: mutool_path is set to %r, %s."
                                 % (path, why), "failed")
                self.assertTrue(any(renderer.is_failure(r) for r in got[2]))

    def test_tp16_unstartable_a_folder_on_both_sides(self):
        """tp16 `unstartable` (Re-check R2): a folder given as mutool_path.
        Natively it is the real launch error (PermissionError, Errno 13,
        as the re-check measured; nothing faked): the state stays failed,
        as today. Through WSL, execvpe's "Permission denied": the state
        stays absent, as today. Both lines end with the remedy, and both
        short forms are `mutool_path could not be started`."""
        trouble, report = [], []
        lines = io.StringIO()
        with mock.patch.object(sys, "platform", "linux"), \
                contextlib.redirect_stdout(lines):
            spec = find_tool("mutool", override_path="/usr/bin",
                             report=report, trouble=trouble)
        native = ("PdfPane: mutool_path is set to '/usr/bin', which could not "
                  "be started (PermissionError: [Errno 13] Permission denied: "
                  "'/usr/bin')." + _fix("mutool"))
        self.assertEntry((spec, trouble, report, lines.getvalue()), "mutool",
                         "mutool_path", "/usr/bin", native, "unstartable")
        self.assertEqual(report, ["could not be started"], "failed, as today")
        self.assertEqual(renderer.tool_trouble(trouble),
                         "mutool_path could not be started")
        denied = (1, b"", _EXECVPE_DENIED.replace(b"/etc/hostname",
                                                  b"/usr/bin"), None)
        got = self._entries("win32", "/usr/bin", [(_wsl("/usr/bin"), denied)],
                            distro="Debian")
        self.assertEntry(got, "mutool", "mutool_path", "/usr/bin",
                         "PdfPane: mutool_path is set to '/usr/bin', a path "
                         "inside WSL, which could not be started (WSL: "
                         "Permission denied)." + _FIX_WIN,
                         "unstartable")
        self.assertEqual(got[2], [], "absent, as today")
        self.assertEqual(renderer.tool_trouble(got[1]),
                         "mutool_path could not be started")

    def test_tp16_wsl_said(self):
        """tp16 `wsl_said`: WSL's own UTF-16 diagnostic for a set path, on
        the path's own probe -- a distribution's entry, and a
        \\\\wsl.localhost path naming its distribution (the tool map: no ask
        of a default): WSL's uncut first line with its code, no remedy, no
        "did not answer"."""
        nope = "/usr/bin/nope"
        got = self._entries("win32", nope, [(_wsl(nope), _NODISTRO)],
                            distro="Debian")
        self.assertEntry(got, "mutool", "mutool_path", nope,
                         "PdfPane: mutool_path is set to '/usr/bin/nope', and "
                         "WSL could not be asked for it: %s." % _NODISTRO_SAID,
                         "wsl_said")
        unc = "\\\\wsl.localhost\\Ubuntu\\usr\\bin\\mutool"
        got = self._entries("win32", unc, [(_wsl("/usr/bin/mutool", "Ubuntu"),
                                            _NODISTRO)])
        self.assertEntry(got, "mutool", "mutool_path", unc,
                         "PdfPane: mutool_path is set to %r, and WSL could "
                         "not be asked for it: %s." % (unc, _NODISTRO_SAID),
                         "wsl_said")
        self.assertNotIn("did not answer", got[3])

    def test_tp16_none(self):
        """tp16: a found override, and a quiet one (an optional tool),
        append nothing."""
        spec, trouble, report, console = self._entries(
            "win32", "/usr/bin/mutool", [_WSL_MUTOOL], distro=_UBUNTU)
        self.assertIsNotNone(spec)
        self.assertEqual(trouble, [])
        trouble = []
        with _on("linux", release="6.8.0-generic") as (runs, lines, asked):
            self.assertIsNone(find_tool("pdftocairo",
                                        override_path="/opt/x/pdftocairo",
                                        quiet=True, trouble=trouble))
        self.assertEqual((trouble, lines.getvalue()), ([], ""))

    def _error(self, platform_name, preference="auto", overrides=None,
               answers=()):
        """detect_backend's RendererError text and its trouble."""
        trouble = []
        with _on(platform_name, answers, release="6.8.0-generic") as \
                (runs, lines, asked):
            with self.assertRaises(RendererError) as raised:
                detect_backend(preference, overrides, trouble)
        return str(raised.exception), trouble

    def _resolve(self, plan, answers=()):
        """renderer.resolve's error text and trouble, on Windows (the tool
        map: a distribution's own side and the other one)."""
        with _on("win32", answers) as (runs, lines, asked):
            found = renderer.resolve(plan)
        return found.error, list(found.trouble)

    def test_tp17_the_composed_text(self):
        """tp17: the no-renderer text is the entries' lines, a blank line,
        the requested line, then the help (R3-6), whole-text. The win32 U
        row names its world: wsl.exe absent, so every argv answers
        FileNotFound -- byte-identical to today's. With the captured
        execvpe in a Debian PDF's own search, the tool map's R-TEXT on
        Windows (step 5): the places looked in, each with its verdict,
        then each verdict's remedy -- the entries' lines are the same
        verdicts, not repeated (knowingly changed from step 4's
        _INSTALL_HELP_WSL)."""
        # No verdicts (detect_backend alone): his "Generic + README", the
        # same on every OS (xplat-fix part 1 §E).
        win_help = renderer.GENERIC_INSTALL
        text, trouble = self._error("win32")
        self.assertEqual((text, trouble), (win_help, []))
        text, trouble = self._resolve(
            {"distro": "Debian", "own": {}, "cross": {}},
            [(_wsl(name), wsl_absent(name))
             for name in ("mutool", "pdftoppm", "pdfinfo", "pdftotext")])
        # Each place's absent tools said once (xplat-fix part 1 §E).
        self.assertEqual(text, (
            "No mutool or pdftoppm on Debian's PATH (as `wsl -e` sees it); no "
            "mutool or pdftoppm on the PATH Sublime started with.\nInstall "
            "mutool inside Debian (see PdfPane's README), "
            "then restart Sublime. Install mutool for Windows (see PdfPane's "
            "README), then restart Sublime. To choose a mutool PdfPane did "
            "not find: PdfPane: Choose the tools\u2026."))
        self.assertEqual([entry[4] for entry in trouble], ["file", "file"])
        help_text = renderer.GENERIC_INSTALL
        nope = {"mutool": "/usr/bin/nope"}
        refused = ("mutool_path is set to '/usr/bin/nope', which does not run "
                   "as mutool." + _fix("mutool"))
        text, trouble = self._error("linux", overrides=nope)
        self.assertEqual(text, refused + "\n\n" + help_text)
        failed = ("mutool_path is set to '/usr/bin/nope', and PdfPane stopped "
                  "its probe after 20 s.")
        for preference, answers, first in (
                ("mupdf", (), refused),
                ("mupdf", [(["/usr/bin/nope", "-v"], _TIMEOUT)], failed)):
            with self.subTest(first=first[:50]):
                text, trouble = self._error("linux", preference, nope, answers)
                self.assertEqual(text, first + '\n\nThe mupdf backend was '
                                 'requested ("backend": "mupdf").\n\n'
                                 + help_text)
                self.assertNotIn("is not installed", text)
        # On Windows the requested preference is said as what was looked
        # for, true whatever was found (R-TEXT, step 5).
        text, trouble = self._resolve(
            {"preference": "mupdf", "distro": "Debian", "own": {},
             "cross": {}}, [(_wsl("mutool"), wsl_absent("mutool"))])
        self.assertEqual(text, (
            '"backend" is "mupdf", so PdfPane looked for mutool only.\n'
            "No mutool on Debian's PATH (as `wsl -e` sees it); no mutool on "
            "the PATH Sublime started with.\nInstall mutool inside Debian "
            "(see PdfPane's README), then restart Sublime. Install mutool "
            "for Windows (see PdfPane's README), then restart Sublime. To "
            "choose a mutool PdfPane did not find: PdfPane: Choose the "
            "tools\u2026."))
        text, trouble = self._resolve(
            {"preference": "mupdf", "distro": None, "own": {}, "maps": {}},
            [(["wsl.exe", "-e", "/bin/sh", "-c",
               "echo $WSL_DISTRO_NAME; command -v mutool"], _NODISTRO)])
        self.assertEqual(text, (
            '"backend" is "mupdf", so PdfPane looked for mutool only.\n'
            "No mutool on the PATH Sublime started with; WSL could not run "
            "it: %s.\nInstall mutool for Windows (see PdfPane's README), "
            "then restart Sublime. To choose a mutool PdfPane did not find: "
            "PdfPane: Choose the tools\u2026." % _NODISTRO_SAID))

    def test_tp19_timeouts(self):
        """tp19: a probe PdfPane's own timeout stopped (rc -1, natively and
        through wsl.exe) is said as that -- never "killed by signal" or
        "could not be started: timed out"; the reports are unchanged."""
        for platform_name, path, argv, line, distro in (
                ("linux", "/opt/x/mutool", ["/opt/x/mutool", "-v"],
                 "PdfPane: mutool_path is set to '/opt/x/mutool', and PdfPane "
                 "stopped its probe after 20 s.", None),
                ("win32", "/usr/bin/mutool", _wsl("/usr/bin/mutool"),
                 "PdfPane: mutool_path is set to '/usr/bin/mutool', a path "
                 "inside WSL, and PdfPane stopped its probe after 20 s.",
                 "Debian")):
            with self.subTest(platform=platform_name):
                spec, trouble, report, console = self._entries(
                    platform_name, path, [(argv, _TIMEOUT)], distro=distro)
                self.assertEqual(console, line + "\n")
                self.assertEqual(report, ["timed out"])
                self.assertEqual(report[0].after, 20)

    def test_tp21_search_entries(self):
        """tp21: a search (nothing set) that failed or that WSL answered
        has its entry: a timeout in Debian's search `failed` (it may be
        installed), wsl-nodistro `wsl_said` (WSL's words; no "did not
        answer", "may be installed" or restart). An override that fails
        has exactly one entry, its own -- vsock and UTF-16 alike (F13)."""
        text, trouble = self._resolve(
            {"distro": "Debian", "own": {}, "cross": {}},
            [(_wsl("mutool"), _TIMEOUT)])
        line = ("PdfPane: mutool did not answer when PdfPane looked for it "
                "(PdfPane stopped its probe after 20 s); it may be installed.")
        self.assertEqual(trouble, [("mutool", None, None, line, "failed")])
        self.assertTrue(_plain(trouble))
        # The text on Windows is R-TEXT's (step 5): the failed place, its
        # words and its remedy.
        self.assertTrue(text.startswith(
            "Debian could not be asked: PdfPane stopped its probe after "
            "20 s.\nRestart Sublime to ask again."), text)
        text, trouble = self._resolve(
            {"distro": "Debian", "own": {}, "cross": {}},
            [(_wsl(name), _NODISTRO) for name in ("mutool", "pdftoppm")])
        line = ("PdfPane: no mutool on Debian's PATH answered, and WSL could "
                "not be asked for it: %s." % _NODISTRO_SAID)
        self.assertEqual(trouble[0], ("mutool", None, None, line, "wsl_said"))
        for old in ("did not answer", "may be installed", "estart",
                    "looks again", "vorhanden. ("):
            self.assertNotIn(old, line)
        nope = r"\\wsl.localhost\Debian\usr\bin\nope"
        for answer in ((1, b"", _VSOCK, None), _NODISTRO):
            with self.subTest(answer=answer[1][:8] or answer[2][:8]):
                text, trouble = self._error(
                    "win32", "mupdf", {"mutool": nope},
                    [(_wsl("/usr/bin/nope"), answer)])
                self.assertEqual(len(trouble), 1, trouble)
                self.assertEqual(trouble[0][1], "mutool_path")

    def test_tp22_the_short_forms(self):
        """tp22: tool_trouble for every kind, and the "; " join; a
        `wsl_said` or `file` search says nothing (decision 1)."""
        def entry(name, setting, kind):
            return (name, setting, "x" if setting else None, "PdfPane: x", kind)
        for got, want in (
                ([entry("mutool", "mutool_path", "refused")],
                 "mutool_path does not work"),
                ([entry("mutool", "mutool_path", "failed")],
                 "mutool_path did not answer"),
                ([entry("mutool", "mutool_path", "unstartable")],
                 "mutool_path could not be started"),
                ([entry("mutool", "mutool_path", "wsl_said")],
                 "WSL could not be asked for mutool_path"),
                ([entry("mutool", None, "failed")], "mutool did not answer"),
                ([entry("mutool", None, "unusable")],
                 "mutool failed its JavaScript check"),
                ([entry("mutool", "mutool_path", "unusable")],
                 "mutool_path failed its JavaScript check"),
                ([entry("mutool", None, "wsl_said")], ""),
                ([entry("mutool", None, "file")], ""),
                ([entry("mutool", "mutool_path", "refused"),
                  entry("pdftoppm", None, "failed")],
                 "mutool_path does not work; pdftoppm did not answer"),
                ([entry("mutool", None, "file"),
                  entry("pdfinfo", "pdftoppm_path", "refused")],
                 "pdftoppm_path does not work"),
                ([], "")):
            with self.subTest(want=want):
                self.assertEqual(renderer.tool_trouble(got), want)

    def test_tp23_a_mutool_that_fails_its_javascript_check(self):
        """tp23: a mutool that answers `-v` and fails `run` (a real script),
        unset and set, is not used: its entry is `unusable`, its short
        form "failed its JavaScript check". A `run` that times out gives
        the same entry, its line whole-text (F12, Re-check R7)."""
        folder = tempfile.mkdtemp(prefix="no js ")
        try:
            fake = os.path.join(folder, "mutool")
            with open(fake, "w") as f:
                f.write("#!/bin/sh\nif [ \"$1\" = -v ]; then echo 'mutool "
                        "version 1.23.10' >&2; exit 0; fi\necho 'unknown "
                        "command: run' >&2\nexit 1\n")
            os.chmod(fake, 0o755)
            line = ("PdfPane: ignoring a mutool that failed its JavaScript "
                    "check: unknown command: run")
            for overrides, setting in ((None, None),
                                       ({"mutool": fake}, "mutool_path")):
                with self.subTest(setting=setting):
                    trouble, out = [], io.StringIO()
                    path = os.environ["PATH"]
                    with mock.patch.dict(os.environ,
                                         {"PATH": folder + os.pathsep + path}), \
                            contextlib.redirect_stdout(out):
                        with self.assertRaises(RendererError) as raised:
                            detect_backend("mupdf", overrides, trouble)
                    self.assertEqual(trouble, [(
                        "mutool", setting, fake if setting else None, line,
                        "unusable")])
                    self.assertTrue(_plain(trouble))
                    self.assertEqual(out.getvalue(), line + "\n")
                    self.assertEqual(
                        renderer.tool_trouble(trouble),
                        "%s failed its JavaScript check"
                        % (setting or "mutool"))
                    self.assertEqual(str(raised.exception), (
                        line[len("PdfPane: "):] + '\n\nThe mupdf backend was '
                        'requested ("backend": "mupdf").\n\n'
                        + renderer.GENERIC_INSTALL))
                    for old in ("no JavaScript", "without JavaScript"):
                        self.assertNotIn(old, out.getvalue())
        finally:
            shutil.rmtree(folder, ignore_errors=True)
        said = renderer._timeout_said(20, ["mutool"])
        trouble, out = [], io.StringIO()
        with _on("linux", [(["mutool", "-v"], (0, b"", _VERSION, None))],
                 release="6.8.0-generic"), \
                mock.patch.object(renderer.MuPdfBackend, "_run_js",
                                  lambda *a, **k: (-1, "", said)), \
                contextlib.redirect_stdout(out):
            with self.assertRaises(RendererError):
                detect_backend("mupdf", None, trouble)
        line = ("PdfPane: ignoring a mutool that failed its JavaScript check: "
                + said.splitlines()[0])
        self.assertEqual(trouble, [("mutool", None, None, line, "unusable")])

    def _search(self, platform_name, answers, distro=None):
        """find_tool's search for synctex (nothing set): its report."""
        report = []
        with _on(platform_name, answers, release="6.8.0-generic"):
            self.assertIsNone(find_tool("synctex", report=report,
                                        distro=distro))
        return report

    # Q3 (decided): only find_tool's bare-name WSL candidate -- now a
    # distribution's own search, `wsl.exe -d <it> -e <name>` -- reads WSL's
    # stderr, when it ended by itself with rc != 0 and nothing on stdout.

    def test_q3a_a_vsock_line_is_a_failure(self):
        """q3a: WSL not started (its vsock ERROR line) on the bare name is
        a failure: asked again."""
        report = self._search("win32", [(_wsl("synctex"),
                                         (1, b"", _VSOCK, None))], "Debian")
        self.assertEqual(report, ["<3>WSL (2710715 - ) ERROR: "
                                  "UtilAcceptVsock:281: accept4 failed 110"])
        self.assertEqual(renderer.reason_kind(report[0]), "failed")

    def test_q3b_the_captured_execvpe_is_a_file(self):
        """q3b: the captured execvpe line is a `file` reason: no failure,
        so absent (the probe's state half is tool_trouble_probe's q3b)."""
        report = self._search("win32", [(_wsl("synctex"),
                                         wsl_absent("synctex"))], "Debian")
        self.assertEqual(report, ["WSL could not run synctex in Debian: No "
                                  "such file or directory"])
        self.assertEqual(renderer.reason_kind(report[0]), "file")
        self.assertFalse(renderer.is_failure(report[0]))

    def test_q3c_permission_denied_is_a_file_too(self):
        """q3c: execvpe with any errno is the file's, not WSL's."""
        denied = _EXECVPE_DENIED.replace(b"/etc/hostname", b"synctex")
        report = self._search("win32", [(_wsl("synctex"),
                                         (1, b"", denied, None))], "Debian")
        self.assertEqual(report, ["WSL could not run synctex in Debian: "
                                  "Permission denied"])
        self.assertEqual(renderer.reason_kind(report[0]), "file")

    def test_q3d_no_wsl_line_says_nothing(self):
        """q3d: rc 1 with no WSL line: nothing (absent, as before)."""
        self.assertEqual(self._search("win32", [(_wsl("synctex"),
                                                 (1, b"", b"no such thing\n",
                                                  None))], "Debian"), [])

    def test_q3f_nothing_read_when_the_tool_printed(self):
        """q3f (review F4, V17): the bare-name candidate printed on stdout,
        so the tool ran and its stderr is its own: not read, whatever it
        says."""
        self.assertEqual(self._search("win32", [(_wsl("synctex"),
                                                 (1, b"usage: synctex\n",
                                                  _VSOCK, None))], "Debian"),
                         [])

    def test_f2_a_unc_path_with_wsl_exe_unstartable(self):
        """review F2: a \\\\wsl.localhost path while wsl.exe itself is not
        there says the launch error, never "timed out"; under the tool map
        no default distribution is asked first, so the path's own probe
        says it (as tp16's "wsl.exe absent")."""
        unc = "\\\\wsl.localhost\\Ubuntu\\usr\\bin\\mutool"
        got = self._entries("win32", unc)
        line = ("PdfPane: mutool_path is set to %r, a path inside WSL, but "
                "WSL could not be started: FileNotFoundError: x.%s"
                % (unc, _FIX_WIN))
        self.assertEntry(got, "mutool", "mutool_path", unc, line, "refused")
        self.assertNotIn("timed out", got[3])

    def test_f3_a_program_on_path_that_did_not_answer(self):
        """review F3: on win32 a `mutool` on PATH that ran and did not
        answer as mutool -- a non-zero exit, or rc 0 with no version -- and
        WSL's default distribution has none: the line claims no absence
        from PATH."""
        for label, answer in (("rc 1", (1, b"", b"", None)),
                              ("rc 0, another program",
                               (0, b"usage: mutool foo\n", b"", None))):
            with self.subTest(label):
                text, trouble = self._resolve(
                    {"preference": "mupdf", "distro": None, "own": {},
                     "maps": {}},
                    [(["mutool", "-v"], answer),
                     (["wsl.exe", "-e", "/bin/sh", "-c",
                       "echo $WSL_DISTRO_NAME; command -v mutool"],
                      (1, b"Ubuntu\n", b"", None))])
                self.assertEqual(trouble[0][renderer.ENTRY_LINE],
                                 "PdfPane: no mutool on PATH answered, and "
                                 "WSL's default distribution, Ubuntu, has "
                                 "none on its PATH.")
                self.assertNotIn("not found", text)

    def test_q3e_a_native_candidate_reads_no_stderr(self):
        """q3e: a NATIVE candidate with the vsock bytes: nothing
        (_probe_failure reads no stderr, review 11's F3)."""
        self.assertEqual(self._search("linux", [(["synctex", "-v"],
                                                 (1, b"", _VSOCK, None))]), [])



# ----------------------------------------- outlines of damaged PDFs (Part 2)
#
# The reader of the walk's lines (~/.claude-scratch/pdfpane/outline-trust/
# design.md, 'Round 3 -- build spec', B-1/B-2): withhold the section where
# the walk shows the outline is damaged, show the file's resolved
# destinations everywhere else. Rows ot1-ot6; the viewer's and the panel's
# (ot4's row, ot7, ot8, ot10, ot11) are tools/harness/outline_probe.py.

sys.path.insert(0, FIXTURES)
import outline_cases                    # noqa: E402  (tests/fixtures)

# Every generated case as both reads gave it on mutool 1.23.10: (the kept
# entries' titles in outline order, cut_from, holes, why), or None (the walk
# threw: "failed").
_OUTLINE_READS = {
    'A_clean': (['Item one', 'Item two', 'Item three'], None, (), None),
    'B_hdr_broken': (['Item one'], 1, (), 'breaks'),
    'C_offset_stale': (['Item one', 'Item two', 'Item three'], None, (), None),
    'D_no_title': (['Item one', '', 'Item three'], None, (), None),
    'E1_title_empty': (['Item one', '', 'Item three'], None, (), None),
    'E2_title_name': (['Item one', '', 'Item three'], None, (), None),
    'E3_title_num': (['Item one', '', 'Item three'], None, (), None),
    'E4_title_utf16': (['Item one', 'Äß', 'Item three'], None, (), None),
    'E5_title_indirect': (['Item one', 'Indirect two', 'Item three'], None, (), None),
    'E6_title_ref_free': (['Item one', '', 'Item three'], None, (), None),
    'E7_title_ref_lost': (['Item one', '', 'Item three'], None, (), None),
    'E8_title_null': (['Item one', '', 'Item three'], None, (), None),
    'F2_next_self': ([], 1, (), 'loops'),
    'F_next_cycle': ([], 1, (), 'loops'),
    'G_first_cycle': ([], 1, (), 'loops'),
    'H1_last_mismatch': (['Item one', 'Item two', 'Item three'], None, (), None),
    'H2_count_wrong': (['Item one', 'Item two', 'Item three'], None, (), None),
    'H3_prev_wrong': (['Item one', 'Item two', 'Item three'], None, (), None),
    'H4_parent_wrong': (['Item one', 'Item two', 'Item three'], None, (), None),
    'I1_next_free': (['Item one'], 1, (), 'breaks'),
    'I2_next_beyond': (['Item one'], 1, (), 'breaks'),
    'I3_first_free': ([], 1, (), 'breaks'),
    'J_next_int': (['Item one'], 1, (), 'breaks'),
    'K0_named_clean': (['Item one', 'Item two', 'Item three'], None, (), None),
    'K1_nametree_lost': ([], None, ((1, None), (1, None), (1, None)), None),
    'K2_nametree_stale': (['Item one', 'Item two', 'Item three'], None, (), None),
    'K3_dest_indirect_stale': (['Item one', 'Item two', 'Item three'], None, (), None),
    'K4_dest_indirect_lost': (['Item one', 'Item three'], None, ((1, 3),), None),
    'K5_action_stale': (['Item one', 'Item two', 'Item three'], None, (), None),
    # outline-foreign: an entry whose explicit destination is a page object
    # outside the page tree (M2, q18, q19), a dangling reference (q05) or a
    # lost page object mupdf cannot place (L1) has no row and no hole -- a
    # nameless span instead (rule 3b; his D3, "Name nothing there").
    'L1_page2_lost': (['Item one', 'Item three'], None, (), None),
    'L2_page2_stale': (['Item one', 'Item two', 'Item three'], None, (), None),
    'M1_uri_item': (['Item one', 'Item three'], None, (), None),
    'M2_dest_not_in_tree': (['Item one', 'Item three'], None, (), None),
    'M3_dangling_named': (['Item one', 'Item three'], None, ((1, 3),), None),
    'M4_label_only': (['Item one', 'Item three'], None, ((1, 3),), None),
    'M5_no_title_no_dest': (['Item one', 'Item three'], None, ((1, 3),), None),
    'N1_prerepaired_hdr': (['Item one'], 1, (), 'breaks'),
    'N2_prerepaired_nametree_lost': ([], None, ((1, None), (1, None), (1, None)), None),
    'O0_nested_clean': (['Ch1', '1.1', '1.2', '1.3', 'Ch2'], None, (), None),
    'O2_nested_first_lost': (['Ch1'], 1, (), 'breaks'),
    'O3_nested_last_child_lost': (['Ch1', '1.1'], 2, (), 'breaks'),
    'O_nested_break': (['Ch1', '1.1'], 2, (), 'breaks'),
    'f1_page1_xyz': (['Item one', 'Item two', 'Item three'], None, (), None),
    'f2_orphan_parent': (['Item one', 'Item three'], None, (), None),
    'f3_slow_foreign': (['Item one'], None, (), None),
    'f4_slow_links': (['Item one'], None, (), None),
    'f5_all_foreign': ([], None, (), None),
    'f6_null_target': (['one', 'two', 'four', 'five'], None, (), None),
    'f7_real_target': (['one', 'two', 'four', 'five'], None, (), None),
    'f8_real_zero': (['Item one', 'Item two', 'Item three'], None, (), None),
    'f9_deleted_page': (['Item one', 'Item three'], None, (), None),
    'f10_deleted_inside': (['Ch1', 'Ch3', 'Ch4'], None, (), None),
    'f11_same_page': (['Ch1', 'Ch3', 'Ch4'], None, (), None),
    'f12_out_of_order': (['Late', 'Early'], None, (), None),
    'f13_two_in_a_row': (['Ch1', 'Ch4'], None, (), None),
    'f14_foreign_parent': (['Ch1', 'c1', 'c2'], None, (), None),
    'f15_first_foreign': (['Ch2', 'Ch3'], None, (), None),
    'f16_last_foreign': (['Ch1', 'Ch2'], None, (), None),
    'f17_titles': (['Ch1', 'Ch3', '3.1'], None, (), None),
    'f18_named_deleted': (['Ch1', 'Ch3', 'Ch4'], None, (), None),
    'b1_lost_depth2': (['Ch1', '1.1'], 3, (), 'breaks'),
    'b2_hole_depth2': (['Ch1', '1.1', '1.1.2', '1.2', 'Ch2'], None, ((3, 7),), None),
    'b3_hole_parent_children': (['Ch1', 'Ch2', 'Ch3', 'Ch4'], None, ((1, 10),), None),
    'b4_hole_last_child': (['Ch1', '1.1', 'Ch2'], None, ((3, 20),), None),
    'b5_children_same_page': (['Ch1', '1.1'], 5, (), 'breaks'),
    'b6_hole_children_all_holes': (['Ch1', 'Ch3', 'Ch4'], None, ((1, 15), (1, 15)), None),
    'b7_hole_then_ooo': (['Ch1', 'Ch2', 'Wrong', 'Ch3'], None, ((1, 10),), None),
    'b8_lost_parent_first': (['Ch1', '1.1', 'Ch2'], 10, (), 'breaks'),
    'c1_cut_after_forward': (['Ch1', 'Appendix'], 50, (), 'breaks'),
    'g4_two_defects': (['Ch1', 'Ch2', 'X', 'Ch3'], None, ((20, 200),), None),
    'q01_uri_empty': (['one', 'two', 'four', 'five'], None, (), None),
    'q02_dest_emptyarr': (['one', 'two', 'four', 'five'], None, ((2, 4),), None),
    'q03_dest_null': (['one', 'two', 'four', 'five'], None, ((2, 4),), None),
    'q04_dest_number': (['one', 'two', 'four', 'five'], None, ((2, 4),), None),
    'q05_dest_dangling_ref': (['one', 'two', 'four', 'five'], None, (), None),
    'q06_dest_int_page_inrange': (['one', 'two', 'MID', 'four', 'five'], None, (), None),
    'q07_dest_int_page_out': None,
    'q08_named_next': (['one', 'two', 'four', 'five'], None, ((2, 4),), None),
    'q09_goto_nosuch': (['one', 'two', 'four', 'five'], None, ((2, 4),), None),
    'q10_dest_name_nodests': (['one', 'two', 'four', 'five'], None, ((2, 4),), None),
    'q11_gotor_p0': (['one', 'two', 'four', 'five'], None, (), None),
    # q12, q22: a /URI (#page=N) action is mupdf's file://#page=N, internal
    # by _DEST_JS's isInternal (precise jumps J9): q12's MID is listed (p.3),
    # q22's points past the end (page 40 of 5): a hole.
    'q12_uri_hash': (['one', 'two', 'MID', 'four', 'five'], None, (), None),
    'q13_launch': (['one', 'two', 'four', 'five'], None, (), None),
    'q14_gotor_p4': (['one', 'two', 'four', 'five'], None, (), None),
    'q15_uri_relative': (['one', 'two', 'four', 'five'], None, (), None),
    'q16_none': (['one', 'two', 'four', 'five'], None, ((2, 4),), None),
    'q17_js': (['one', 'two', 'four', 'five'], None, ((2, 4),), None),
    'q18_dest_to_pages_node': (['one', 'two', 'four', 'five'], None, (), None),
    'q19_dest_to_catalog': (['one', 'two', 'four', 'five'], None, (), None),
    'q20_gotoe': (['one', 'two', 'four', 'five'], None, ((2, 4),), None),
    'q21_gotor_p40': (['one', 'two', 'four', 'five'], None, (), None),
    'q22_launch_uri_page': (['one', 'two', 'four', 'five'], None, ((2, 4),), None),
    'q23_gotor_named': (['one', 'two', 'four', 'five'], None, (), None),
    'q24_dest_int_neg': None,
    'r1_appendix_first': (['Appendix A', 'Ch1', 'Ch2', 'Ch3', 'Appendix B'], None, (), None),
    'r2_backcover_second': (['Cover', 'Back cover', 'Contents', 'Ch1', 'Ch2'], None, (), None),
    'r3_titlepage_last': (['Ch1', 'Ch2', 'Ch3', 'Title page'], None, ((30, None),), None),
    'r4_contents_back': (['Contents', 'Ch1', '1.1', 'Ch2', 'Back to contents', '2.1', 'Ch3'], None, (), None),
    'r5_index_first_children': (['Index', 'A', 'B', 'Ch1', 'Ch2'], None, (), None),
    'r6_parent_after_children': (['Part I', 'Ch1', 'Ch2', 'Part II', 'Ch3'], None, (), None),
    'xcut_web_then_break': ([], 1, (), 'breaks'),
}


def _read(lines):
    return renderer._read_outline(lines + ["OUTLINE-END"])


def _sections(entries, gaps, pages):
    return [(renderer.section_of(entries, gaps, page) or (0, None))[1]
            for page in range(1, pages + 1)]


@needs_mupdf
class TestOutlineTrust(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.mkdtemp(prefix="outline cases ")
        cls.cases = outline_cases.write_all(cls.folder)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.folder, ignore_errors=True)

    def test_ot1_every_case_through_both_paths(self):
        """ot1: every generated case gives the same (entries, gaps) through
        outline() and geometry_outline(), and the read its shape calls for:
        no gaps on the healthy ones; "" for a title mutool has not (D, E*);
        a cut at the last kept page in outline order (B, I*, J, O*, b1, b5,
        b8, c1); holes (K1, K4, M3, M4); "loops" (F, F2, G); x items skipped
        at any page (q11, q13, q14, q21, q23); entries to a page object
        outside the page tree have no row and no hole, a span instead (M2,
        q05, q18, q19, L1, f2-f17: outline-foreign rule 3b); q12 and q22
        internal (file://#page=N, precise jumps J9)."""
        self.assertEqual(sorted(self.cases), sorted(_OUTLINE_READS))
        repaired = []
        for name, path in sorted(self.cases.items()):
            with self.subTest(name):
                worker = MUPDF.outline(path)
                try:
                    boxes, landed = MUPDF.geometry_outline(path)
                except DamagedDocument as e:
                    # A case mutool repairs at load (EOF 1.4): a recoverable
                    # verdict, and the walk's outline travels on it.
                    self.assertTrue(e.repaired and e.recoverable, name)
                    repaired.append(name)
                    landed = e.outline
                self.assertEqual(worker, landed)
                want = _OUTLINE_READS[name]
                if want is None:
                    self.assertIsNone(worker)
                    continue
                entries, gaps = worker
                self.assertEqual(([t for _d, t, _p, _s in entries], gaps.cut_from,
                                  gaps.holes, gaps.why), want)
        self.assertEqual(repaired, ["L1_page2_lost", "L2_page2_stale",
                                    "N1_prerepaired_hdr",
                                    "N2_prerepaired_nametree_lost",
                                    "f3_slow_foreign", "f4_slow_links"])
        # q05's MID (a dangling 99 0 R) has no row, and p.3 -- the page after
        # "two"'s, up to "four" -- names nothing (outline-foreign F1b, rule
        # 3b; was: kept at "p. 1", out of the index).
        entries, gaps = MUPDF.outline(self.cases["q05_dest_dangling_ref"])
        self.assertNotIn("MID", [t for _d, t, _p, _s in entries])
        self.assertEqual(_sections(entries, gaps, 5),
                         ["one", "two", None, "four", "five"])

    def test_ot1r_his_rotated_and_large(self):
        """ot1r: rotated-and-large (his fixture, 338 pages, 150 entries out
        of page order): the section on every page is the destination-sorted
        read's, and the entries -- the panel's rows -- are the walk's own
        outline order, depths unchanged."""
        entries, gaps = MUPDF.outline(ROTATED)
        rc, out, err = MUPDF._run_js(renderer._OUTLINE_JS, ROTATED)
        walked = []
        for line in renderer._script_lines(out):
            if line.startswith("O "):
                f = line.split(" ", 6)
                if int(f[2]) >= 0 and f[3][0] != "x":
                    walked.append((int(f[1]), f[6].strip(), int(f[2]) + 1))
        self.assertEqual(len(entries), 150)
        self.assertEqual([e[:3] for e in entries], walked)
        ordered = sorted(enumerate(entries), key=lambda pair: pair[1][2])
        for page in range(1, 339):
            at = [entry for _at, entry in ordered if entry[2] <= page]
            with self.subTest(page=page):
                self.assertEqual(renderer.section_of(entries, gaps, page),
                                 at[-1] if at else None)

    def test_ot2_the_cut(self):
        """ot2: a cut -- the last O line the marker -- is unknown from the
        last kept entry's page on, taken in OUTLINE order: a monotone prefix
        cut at p.5; an unsorted prefix ending on a backward entry (Ch1 p.3,
        Ch2 p.10, "Back to contents" p.2) cuts at p.2, not at its largest."""
        entries, gaps = _read(["O 0 0 it - - A", "O 0 2 it - - B", "O 0 4 it - - C",
                               "O 0 -1 n- - - undefined"])
        self.assertEqual((gaps.cut_from, gaps.why), (5, "breaks"))
        self.assertEqual(_sections(entries, gaps, 6),
                         ["A", "A", "B", "B", None, None])
        entries, gaps = _read(["O 0 2 it - - Ch1", "O 0 9 it - - Ch2",
                               "O 1 1 it - - Back to contents",
                               "O 1 -1 n- - - undefined"])
        self.assertEqual(gaps.cut_from, 2)
        self.assertEqual(_sections(entries, gaps, 3), [None, None, None])

    def test_ot3_a_hole(self):
        """ot3: an item that did not resolve between p.3 and p.7: pages 3-6
        name no section."""
        entries, gaps = _read(["O 0 2 it - - A", "O 0 -1 it - - Lost", "O 0 6 it - - B"])
        self.assertEqual(gaps.holes, ((3, 7),))
        self.assertEqual(_sections(entries, gaps, 8),
                         [None, None, None, None, None, None, "B", "B"])

    def test_ot4_the_page1_hole(self):
        """ot4: an entry resolved to page 1 after a later one -- a page-1
        bookmark placed late, or one the raw check could not read -- is kept,
        out of the index, a hole between its neighbours. r3_titlepage_last
        (Ch1 p.3, Ch2 p.15, Ch3 p.30, "Title page" p.1 last): pp.1-2 and
        pp.30-40 name nothing (was q05, whose MID is now skipped:
        outline-foreign). p1last (real pdflatex + bookmark, its walk's
        lines): 0 wrong, 5 blank against its true headings. Revert: rule 5
        dropped -- pp.1-2 "Title page", pp.30-40 "Ch3"."""
        entries, gaps = MUPDF.outline(self.cases["r3_titlepage_last"])
        self.assertEqual(entries[3], (0, "Title page", 1, None))
        self.assertEqual(_sections(entries, gaps, 40),
                         [None] * 2 + ["Ch1"] * 12 + ["Ch2"] * 15
                         + [None] * 11)
        entries, gaps = _read(["O 0 2 it - - One", "O 0 7 it - - Two",
                               "O 0 12 it - - Three", "O 0 17 it - - Notes",
                               "O 0 0 it - - Title page"])
        truth = [(1, "Title page"), (3, "One"), (8, "Two"), (13, "Three"),
                 (18, "Notes")]
        wrong = blank = 0
        for page, shown in enumerate(_sections(entries, gaps, 20), 1):
            true = [t for p, t in truth if p <= page][-1]
            if shown is None:
                blank += 1
            elif shown != true:
                wrong += 1
        self.assertEqual((wrong, blank), (0, 5))

    def test_ot5_a_marker_that_is_not_last(self):
        """ot5: the marker's shape mid-list is a real title-less item: with
        a page an entry titled "", without one a hole -- never a cut."""
        entries, gaps = _read(["O 0 0 it - - A", "O 0 1 n- - - undefined",
                               "O 0 2 it - - C"])
        self.assertEqual(([t for _d, t, _p, _s in entries], gaps.cut_from),
                         (["A", "", "C"], None))
        entries, gaps = _read(["O 0 0 it - - A", "O 0 -1 n- - - undefined",
                               "O 0 2 it - - C"])
        self.assertEqual(([t for _d, t, _p, _s in entries], gaps.cut_from,
                          gaps.holes), (["A", "C"], None, ((1, 3),)))

    def test_ot6_a_real_title_undefined(self):
        """ot6: a real title "undefined" is kept: the walk marks a missing
        title with -, never by its text."""
        entries, gaps = _read(["O 0 0 it - - undefined", "O 0 1 it - - B"])
        self.assertEqual(([t for _d, t, _p, _s in entries], gaps.cut_from),
                         (["undefined", "B"], None))



# ------------------------------------------------------------ the tool map
#
# Design rev 10.1 (~/.claude-scratch/pdfpane/tool-map/design.md), step 4,
# the core: each PDF uses its location's tools, every WSL argv names its
# distribution, and F15's refusals are gone. Headless rows on renderer:
# win32 faked, run_raw answering each argv as given (every other one a
# program that is not there), mutool's JavaScript check answered at
# _run_js. Names no machine has (Debian-T, Ubuntu-T). The viewer's rows are
# tools/harness/toolmap_probe.py; the save's, savenet_probe's T14.

_DEB = "Debian-T"
_UBU = "Ubuntu-T"
_DEB_DOC = "\\\\wsl.localhost\\Debian-T\\home\\u\\a.pdf"


def _dd(distro, *rest):
    """A WSL argv as the tool map makes it: `wsl.exe -d <distro> -e ...`."""
    return ["wsl.exe", "-d", distro, "-e"] + list(rest)


def _sh(name):
    """The cross step's one spawn in WSL's default distribution."""
    return ["wsl.exe", "-e", "/bin/sh", "-c",
            "echo $WSL_DISTRO_NAME; command -v %s" % name]


def _names(distro, path):
    """That spawn's answer: the distribution, then its path ('' none)."""
    if path:
        return (0, ("%s\n%s\n" % (distro, path)).encode(), b"", None)
    return (1, ("%s\n" % distro).encode(), b"", None)


_OK = (0, b"", _VERSION, None)
_POPPLER_OK = {name: (0, b"", ("%s version 24.02.0\n" % name).encode(), None)
               for name in ("pdftoppm", "pdfinfo", "pdftotext",
                            "pdftocairo")}
#: wsl.exe's own UTF-16 diagnostics: the two attack7 measured
#: (wsl_diag_probe), his machine's WSL_E_DISTRO_NOT_FOUND (the fixture), and
#: one that is not on the whitelist (W5).
_NO_DISTROS = (4294967295, (
    "Windows Subsystem for Linux has no installed distributions.\r\n"
    "Distributions can be installed by visiting the Microsoft Store:\r\n"
    "https://aka.ms/wslstore\r\nError code: Wsl/Service/CreateInstance/"
    "GetDefaultDistro/WSL_E_DEFAULT_DISTRO_NOT_FOUND\r\n").encode(
        "utf-16-le"), b"", None)
_NOT_INSTALLED = (4294967295, (
    "Windows Subsystem for Linux is not installed. You can install by "
    "running 'wsl.exe --install'.\r\nFor more information please visit "
    "https://aka.ms/wslinstall\r\n").encode("utf-16-le"), b"", None)
_UNEXPECTED = (4294967295, (
    "Catastrophic failure\r\nError code: Wsl/Service/E_UNEXPECTED\r\n"
    ).encode("utf-16-le"), b"", None)


def _poppler(prefix):
    """Every Poppler tool answering at `prefix` + [name] (+ -v)."""
    return [(prefix(name) + ["-v"], answer)
            for name, answer in _POPPLER_OK.items()]


def _native(name):
    return [name]


class TestToolMap(unittest.TestCase):
    """The tool map's renderer half: R-VALUE, R-CAND, R-CROSS, R-AUTO,
    R-VERDICT, R-GUARD and `-d` in every WSL argv."""

    def resolve(self, plan, answers=(), js_ok=True, platform_name="win32"):
        """renderer.resolve(plan) in a faked world: (resolution, runs,
        console)."""
        runs = _Answers(answers)
        js = (0, "ok\n", "") if js_ok else (1, "", "unknown command: run")
        out = io.StringIO()
        real_isfile = os.path.isfile
        with tempfile.TemporaryDirectory(prefix="pdfpane home ") as home, \
                _no_profile(home), \
                mock.patch.object(sys, "platform", platform_name), \
                mock.patch.object(renderer, "run_raw", runs), \
                mock.patch.object(renderer.MuPdfBackend, "_run_js",
                                  lambda *a, **k: js), \
                mock.patch.object(renderer, "_candidate_dirs", _world_dirs), \
                mock.patch.object(renderer, "_exec_path", lambda name: []), \
                mock.patch.object(renderer.os.path, "isfile", _seam_isfile(
                    real_isfile, lambda path: False if os.path.dirname(path)
                    in _world_dirs(sys.platform, "") else None)), \
                contextlib.redirect_stdout(out):
            resolution = renderer.resolve(plan)
        return resolution, runs.calls, out.getvalue()

    @staticmethod
    def argv(resolution, name="mutool"):
        backend = resolution.backend
        return backend.tools[name].argv if backend is not None else None

    # -- R-LOC

    def test_rloc_a_location_is_pure(self):
        """R-LOC: \\\\wsl.localhost\\X\\..., \\\\wsl$\\X\\..., either slash,
        behind \\\\?\\UNC\\, any case -> X (casefold, as spelled); a drive, a
        share and every path off Windows -> this system's own side; no
        spawn, no file touched. Revert: location() keying by the name as
        spelled (a second spelling a second location)."""
        def never(*a, **k):
            raise AssertionError("touched: %r" % (a,))
        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch.object(renderer, "run_raw", never), \
                mock.patch.object(renderer.os.path, "isfile", never):
            for path in (_DEB_DOC, "\\\\wsl$\\Debian-T\\a.pdf",
                         "//wsl.localhost/debian-t/a.pdf",
                         "\\\\?\\UNC\\wsl.localhost\\DEBIAN-T\\a.pdf"):
                with self.subTest(path=path):
                    self.assertEqual(renderer.location(path)[0], "debian-t")
            for path in ("C:\\x\\a.pdf", "\\\\server\\share\\a.pdf",
                         "\\\\?\\C:\\x\\a.pdf", ""):
                with self.subTest(path=path):
                    self.assertEqual(renderer.location(path),
                                     (renderer.NATIVE, ""))
            self.assertTrue(renderer.on_share("\\\\server\\share\\a.pdf"))
            # The review's F9: Windows reads \\?\UNC\ in any case, and
            # //server/share is a share too.
            self.assertEqual(renderer.location(
                "\\\\?\\unc\\wsl.localhost\\Debian-T\\a.pdf")[0],
                "debian-t")
            self.assertTrue(renderer.on_share("//server/share/a.pdf"))
            self.assertFalse(renderer.on_share(_DEB_DOC))
            self.assertFalse(renderer.on_share("C:\\x\\a.pdf"))
        with mock.patch.object(sys, "platform", "linux"):
            self.assertEqual(renderer.location(_DEB_DOC),
                             (renderer.NATIVE, ""))

    # -- R-VALUE (T15)

    def test_t15_every_value_shape_in_every_map(self):
        """T15: R-VALUE's table, each cell, for mutool, pdftoppm and
        synctex: the native side's `*_path` (distro None) and X's map
        entry (distro X). A Windows path runs natively on both; a
        \\\\wsl.localhost\\Y path runs in Y for Windows PDFs, in X when
        Y = X (any case), and is refused when Y != X; a bare /R is refused
        for Windows PDFs and runs in X for X's; "windows" or "wsl:Debian"
        is a missing program, never a keyword. Revert: _override_tool
        without its Y != X refusal (Ubuntu-T's tool runs for Debian-T's
        PDFs)."""
        unc = "\\\\wsl.localhost\\%s\\opt\\t\\%s"
        for name in ("mutool", "pdftoppm", "synctex"):
            ok = _OK if name == "mutool" else (0, b"", (
                "%s version 1.5\n" % name).encode(), None)
            exe = "C:\\Tools\\%s.exe" % name
            for distro, value, argv, refused in (
                    (None, exe, [exe], None),
                    (_DEB, exe, [exe], None),
                    (None, unc % (_UBU, name), _dd(_UBU, "/opt/t/" + name),
                     None),
                    (_DEB, unc % ("debian-t", name),
                     _dd("debian-t", "/opt/t/" + name), None),
                    (_DEB, unc % (_UBU, name), None,
                     "which names a %s inside WSL's Ubuntu-T, which cannot "
                     "read Debian-T's files" % name),
                    (None, "/opt/t/" + name, None,
                     "a path inside WSL that names no distribution: give "
                     "it as \\\\wsl.localhost\\<distribution>\\opt\\t\\"
                     + name),
                    (_DEB, "/opt/t/" + name, _dd(_DEB, "/opt/t/" + name),
                     None),
                    (None, "windows", None, "which does not run as " + name),
                    (_DEB, "wsl:Debian", None,
                     "which does not run as " + name)):
                with self.subTest(name=name, distro=distro, value=value):
                    answers = [(argv + ["-v"], ok)] if argv else []
                    runs = _Answers(answers)
                    out = io.StringIO()
                    with mock.patch.object(sys, "platform", "win32"), \
                            mock.patch.object(renderer, "run_raw", runs), \
                            contextlib.redirect_stdout(out):
                        spec = find_tool(name, override_path=value,
                                         distro=distro)
                    if argv is not None:
                        self.assertIsNotNone(spec, out.getvalue())
                        self.assertEqual(spec.argv, argv)
                        self.assertEqual(runs.calls, [argv + ["-v"]])
                    else:
                        self.assertIsNone(spec)
                        self.assertIn(refused, out.getvalue())
                        if "names" in refused:
                            self.assertEqual(runs.calls, [])

    def test_t15_a_map_entry_is_named_as_one(self):
        """T15: a map entry's refusal names the map and its entry, never
        "mutool_path"; its spec records where it came from. Revert:
        setting_label without the entry (the line says "wsl_mutool_paths
        is set to")."""
        value = renderer.ToolPath("/opt/x", "wsl_mutool_paths", entry="Debian")
        trouble = []
        runs = _Answers([(_dd("Debian", "/opt/x", "-v"),
                          (1, b"", _EXECVPE_MISSING, None))])
        out = io.StringIO()
        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch.object(renderer, "run_raw", runs), \
                contextlib.redirect_stdout(out):
            self.assertIsNone(find_tool("mutool", override_path=value,
                                        trouble=trouble, distro="Debian"))
        self.assertEqual(
            out.getvalue(),
            "PdfPane: wsl_mutool_paths' Debian entry is set to '/opt/x', a "
            "path inside WSL; WSL could not run it in Debian: No such file "
            "or directory." + _FIX_WIN + "\n")
        self.assertEqual(trouble[0][renderer.ENTRY_SETTING],
                         "wsl_mutool_paths' Debian entry")
        self.assertEqual(renderer.tool_trouble(trouble),
                         "wsl_mutool_paths' Debian entry does not work")

    # -- T1, T13: -d in every document run; R-GUARD

    @staticmethod
    def debian_mupdf():
        return MuPdfBackend({"mutool": renderer.ToolSpec(
            "mutool", _dd(_DEB, "mutool"), "wsl", "mutool 1.23.10")})

    def document_runs(self, backend, pdf):
        """Every document call of `backend` naming `pdf`, made with
        run_bytes recorded: (the runs, the exceptions raised)."""
        runs, raised = [], []
        out = tempfile.mkdtemp(prefix="pdfpane-toolmap-test-")
        self.addCleanup(shutil.rmtree, out, True)

        def run_bytes(argv, timeout=120, until_eof=False, grace=None, **kw):
            runs.append(list(argv))
            return 1, b"", "error: fake run"

        class Runner:
            def run(self, argv, timeout=120):
                runs.append(list(argv))
                return 1, b"", "error: fake run"
        runner = Runner()
        note = PageAnnotation(0, "Text", [(100.0, 100.0, 118.0, 118.0)],
                              "t1", (1.0, 1.0, 0.0))
        calls = [
            lambda: backend.geometry(pdf),
            lambda: backend.render(pdf, [1], 100, page_count=1),
            lambda: backend.render_tinted(pdf, [1], 100, 0, 0xFFFFFF,
                                          page_count=1),
            lambda: backend.text(pdf, [1], page_count=1),
            lambda: backend.stext(pdf, [1], page_count=1),
            lambda: backend.outline(pdf),
            lambda: backend.links(pdf),
            lambda: backend.annotations(pdf),
            lambda: backend.apply_annotations(pdf, additions=[note],
                                              w1=False),
            lambda: backend.prepare_print(runner, pdf),
            lambda: backend.print_chunk(runner, pdf, out, [1], 100),
            lambda: backend.print_scratch(runner, "pdfpane-print-1"),
        ]
        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch.object(renderer, "run_raw", _Answers([])), \
                mock.patch.object(renderer, "run_bytes", run_bytes):
            for call in calls:
                try:
                    call()
                except Exception as e:
                    raised.append(e)
        return runs, raised

    def test_t1_every_wsl_run_names_its_distribution(self):
        """T1: a Debian-T tool, a Debian-T document in six spellings: every
        document call, print's scratch (sh, its echo), copy and removal,
        and W1's sh run as `wsl.exe -d Debian-T -e ...` and hand the tool
        the path inside Debian-T; nothing asks WSL's default distribution
        (T2's renderer half: no printenv, no $WSL_DISTRO_NAME spawn of
        discovery's). Revert: _wsl_prefix without the argv's -d
        (`["wsl.exe", "-e"]`: print's and W1's runs go to the default)."""
        backend = self.debian_mupdf()
        for pdf in (_DEB_DOC, "\\\\wsl$\\Debian-T\\home\\u\\a.pdf",
                    "//wsl.localhost/Debian-T/home/u/a.pdf",
                    "\\\\?\\UNC\\wsl.localhost\\Debian-T\\home\\u\\a.pdf",
                    "\\\\wsl.localhost\\debian-t\\home\\u\\a.pdf",
                    "\\\\WSL.LOCALHOST\\DEBIAN-T\\home\\u\\a.pdf"):
            with self.subTest(pdf=pdf):
                runs, raised = self.document_runs(backend, pdf)
                self.assertTrue(runs)
                for argv in runs:
                    self.assertEqual(argv[:4], _dd(_DEB), argv)
                naming = [argv for argv in runs if "/home/u/a.pdf" in argv]
                self.assertTrue(naming)
                self.assertFalse(any("printenv" in argv
                                     or "WSL_DISTRO_NAME" in " ".join(argv)
                                     and "mkdir" not in " ".join(argv)
                                     for argv in runs), runs)
        # W1's own sh, through the caller's runner.
        seen = []

        class Runner:
            def run(self, argv, timeout=120):
                seen.append(list(argv))
                return 1, b"", ""
        with mock.patch.object(sys, "platform", "win32"):
            backend._run_w1("// js", "C:\\x\\a.pdf", 10, None, Runner())
        self.assertEqual(seen[0][:5], _dd(_DEB, "sh"))

    def test_t13_a_pdf_of_another_distribution_is_a_bug_line(self):
        """T13 (R-GUARD): a Debian-T tool handed an Ubuntu-T document --
        which R-LOC and R-VALUE make unreachable -- raises its bug line
        before any run: no run names it. A drive path and the tool's own
        distribution pass. Revert: doc_path without the distribution
        compare (the run goes to Debian-T with Ubuntu-T's path)."""
        backend = self.debian_mupdf()
        other = "\\\\wsl.localhost\\Ubuntu-T\\home\\u\\b.pdf"
        runs, raised = self.document_runs(backend, other)
        self.assertEqual([argv for argv in runs if "/home/u/b.pdf" in argv],
                         [])
        self.assertTrue(raised)
        self.assertTrue(all(
            str(e) == "PdfPane handed a file of Ubuntu-T to the mutool in "
            "Debian-T -- a PdfPane bug, nothing was run" for e in raised
            if "handed" in str(e)))
        self.assertIn("PdfPane handed a file of Ubuntu-T", " ".join(
            str(e) for e in raised))
        with mock.patch.object(sys, "platform", "win32"):
            self.assertEqual(backend.path("C:\\x\\a.pdf"), "/mnt/c/x/a.pdf")
            self.assertEqual(backend.path(_DEB_DOC), "/home/u/a.pdf")

    # -- R-CAND, R-CROSS, R-AUTO, R-VERDICT

    def test_t4_a_distribution_is_looked_up_in_itself(self):
        """T4: a Debian-T PDF's lookup probes `-d Debian-T` -- its PATH as
        `wsl -e` sees it -- and finds its mutool, probing nothing native and
        no default distribution; a Windows PDF's never names Debian-T.
        Revert: wsl_argv without -d (`wsl.exe -e mutool`, the default
        distribution's PATH)."""
        found, runs, _ = self.resolve(
            {"distro": _DEB, "own": {}, "cross": {}},
            [(_dd(_DEB, "mutool", "-v"), _OK)])
        self.assertEqual(self.argv(found), _dd(_DEB, "mutool"))
        self.assertEqual(runs, [_dd(_DEB, "mutool", "-v")])
        self.assertEqual(found.verdicts,
                         [(_DEB, "mutool", "found", "", "", "", "")])
        _windows, runs, _ = self.resolve(
            {"distro": None, "own": {}, "maps": {}},
            [(["mutool", "-v"], _OK)])
        self.assertFalse(any(_DEB in argv for argv in runs))

    def test_t4_a_failed_distribution_stops_its_lookup(self):
        """T4 and W6: a wsl.exe diagnostic at a Debian-T PDF's own step --
        WSL_E_DISTRO_NOT_FOUND, his machine's bytes -- is `failed`, whatever
        the code: nothing else is probed (no Poppler in Debian-T, no
        Windows tool: A4, X's files are unreachable while X fails) and no
        backend; the words are WSL's. Revert: resolve without its X break
        (the Windows mutool is taken for Debian-T's PDFs)."""
        found, runs, _ = self.resolve(
            {"distro": _DEB, "own": {}, "cross": {}},
            [(_dd(_DEB, "mutool", "-v"), _NODISTRO), (["mutool", "-v"], _OK)])
        self.assertIsNone(found.backend)
        self.assertEqual(runs, [_dd(_DEB, "mutool", "-v")])
        self.assertEqual(found.verdicts[0][:3], (_DEB, "mutool", "failed"))
        self.assertIn(_NODISTRO_SAID, found.error)

    def test_t26_a_windows_pdf_crosses_to_the_default_distribution(self):
        """T26'' (R-CROSS): no Windows mutool; the one spawn in WSL's
        default distribution names Ubuntu-T and /usr/bin/mutool; the drive
        PDF's tool is `wsl.exe -d Ubuntu-T -e /usr/bin/mutool`, found by its
        -v and its JavaScript check; the location's key will read
        Ubuntu-T's entries. Revert: _from_default_distro's probe without
        -d (`["wsl.exe", "-e", path]`)."""
        found, runs, _ = self.resolve(
            {"distro": None, "own": {}, "maps": {}},
            [(_sh("mutool"), _names(_UBU, "/usr/bin/mutool")),
             (_dd(_UBU, "/usr/bin/mutool", "-v"), _OK)])
        self.assertEqual(self.argv(found), _dd(_UBU, "/usr/bin/mutool"))
        self.assertEqual(found.distro, _UBU)
        self.assertEqual(runs, [["mutool", "-v"], _sh("mutool"),
                                _dd(_UBU, "/usr/bin/mutool", "-v"),
                                ["pdftoppm", "-v"]])
        self.assertEqual([v[:3] for v in found.verdicts],
                         [("Windows", "mutool", "absent"),
                          (_UBU, "mutool", "found"),
                          ("Windows", "pdftoppm", "absent")])

    def test_t47a_a_windows_entry_of_the_default_is_not_crossed_to(self):
        """T47(a), C3: the default distribution Ubuntu-T's wsl_mutool_paths
        entry is a Windows path -- Ubuntu-T's pin for its own PDFs: for a
        drive PDF it is skipped, never run as -d Ubuntu-T -e C:\\..., and
        D's PATH is the candidate (the coordinator's call, round 2; the
        review's F8). Revert: _from_default_distro taking the entry as it
        is (the Windows path run inside Ubuntu-T)."""
        exe = "C:\\Tools\\mutool.exe"
        found, runs, _ = self.resolve(
            {"distro": None, "own": {},
             "maps": {"ubuntu-t": (_UBU, {"mutool": exe})}},
            [(_sh("mutool"), _names(_UBU, "/usr/bin/mutool")),
             (_dd(_UBU, "/usr/bin/mutool", "-v"), _OK)])
        self.assertEqual(self.argv(found), _dd(_UBU, "/usr/bin/mutool"))
        self.assertFalse(any(exe in argv for argv in runs), runs)

    def test_t47a_a_wsl_entry_of_the_default_is_its_candidate(self):
        """R-CROSS: the default's WSL-path entry is its own-side
        candidate, run with -d (and the `command -v` answer is not)."""
        found, runs, _ = self.resolve(
            {"distro": None, "own": {},
             "maps": {"ubuntu-t": ("ubuntu-T", {"mutool": "/opt/m/mutool"})}},
            [(_sh("mutool"), _names(_UBU, "/usr/bin/mutool")),
             (_dd(_UBU, "/opt/m/mutool", "-v"), _OK)])
        self.assertEqual(self.argv(found), _dd(_UBU, "/opt/m/mutool"))
        self.assertEqual(found.backend.tools["mutool"].setting,
                         "wsl_mutool_paths' ubuntu-T entry")

    def test_t47d_a_failed_windows_mutool_goes_on_to_wsl(self):
        """T47(d): the native mutool timed out (failed) on Windows: the
        cross step still runs -- the WSL tool can reach the drive file --
        and its mutool is taken. Revert: resolve breaking on every own
        failure (the X rule for Windows too)."""
        found, runs, _ = self.resolve(
            {"distro": None, "own": {}, "maps": {}},
            [(["mutool", "-v"], _TIMEOUT),
             (_sh("mutool"), _names(_UBU, "/usr/bin/mutool")),
             (_dd(_UBU, "/usr/bin/mutool", "-v"), _OK)])
        self.assertEqual(self.argv(found), _dd(_UBU, "/usr/bin/mutool"))
        self.assertEqual(found.verdicts[0][:3], ("Windows", "mutool",
                                                 "failed"))

    def test_t39_one_hop(self):
        """T39 (one hop): a Debian-T PDF with no mutool of its own crosses
        to Windows' own side only (its native candidates), never to WSL's
        default distribution; a Windows PDF crosses to the default's own
        side only, never back to Windows. Revert: resolve's X cross through
        _from_default_distro (a Debian-T PDF given Ubuntu-T's mutool)."""
        found, runs, _ = self.resolve(
            {"distro": _DEB, "own": {}, "cross": {}},
            [(_dd(_DEB, "mutool", "-v"), wsl_absent("mutool")),
             (["mutool", "-v"], _OK),
             (_sh("mutool"), _names(_UBU, "/usr/bin/mutool")),
             (_dd(_UBU, "/usr/bin/mutool", "-v"), _OK)])
        self.assertEqual(self.argv(found), ["mutool"])
        self.assertFalse(any("/bin/sh" in argv for argv in runs))
        found, runs, _ = self.resolve(
            {"distro": None, "own": {}, "maps": {}},
            [(_sh("mutool"), _names(_UBU, "")),
             (_sh("pdftoppm"), _names(_UBU, ""))])
        self.assertIsNone(found.backend)
        self.assertEqual(runs.count(["mutool", "-v"]), 1)

    def test_t41_a_wrong_entry_falls_back(self):
        """T41, R-AUTO: wsl_mutool_paths {"Debian-T": "/opt/x"} that does
        not run, a Windows mutool found: Debian-T's PDFs open with the
        Windows mutool; the entry's line names it (entry wrong, which
        counts as absent for the fallback). Revert: _entry_verdict calling
        a refused entry `failed` (no fallback)."""
        entry = renderer.ToolPath("/opt/x", "wsl_mutool_paths", entry=_DEB)
        found, runs, out = self.resolve(
            {"distro": _DEB, "own": {"mutool": entry}, "cross": {}},
            [(_dd(_DEB, "/opt/x", "-v"), (1, b"", _EXECVPE_MISSING, None)),
             (["mutool", "-v"], _OK)])
        self.assertEqual(self.argv(found), ["mutool"])
        self.assertEqual(found.verdicts[0][:3], (_DEB, "mutool",
                                                 "entry wrong"))
        self.assertIn("wsl_mutool_paths' Debian-T entry is set to '/opt/x'",
                      out)

    def test_r10_the_definite_wsl_answers(self):
        """R10 (W5): the cross step's spawn answered by wsl.exe itself --
        no installed distribution (WSL_E_DEFAULT_DISTRO_NOT_FOUND), not
        installed (aka.ms/wslinstall) -> `WSL unavailable`, a definite "no
        tool there"; any other diagnostic (E_UNEXPECTED) and a timeout ->
        `failed`. Either way a Windows Poppler follows (his Q1). Revert:
        wsl_unavailable taking every diagnostic (E_UNEXPECTED unavailable)."""
        for answer, verdict in ((_NO_DISTROS, "WSL unavailable"),
                                (_NOT_INSTALLED, "WSL unavailable"),
                                (_UNEXPECTED, "failed"),
                                (_TIMEOUT, "failed")):
            with self.subTest(verdict=verdict, answer=answer[1][:16]):
                found, runs, _ = self.resolve(
                    {"distro": None, "own": {}, "maps": {}},
                    [(_sh("mutool"), answer)] + _poppler(_native))
                self.assertEqual(found.verdicts[1][:3],
                                 ("WSL's default distribution", "mutool",
                                  verdict))
                self.assertEqual(found.backend.name, "poppler")
                self.assertEqual(found.backend.mode, "native")

    def test_t58_a_share_is_not_crossed_to(self):
        """T58 (RL4): a Windows PDF on a network share is not offered WSL's
        tool: with only the default distribution's mutool and a Windows
        Poppler, the drive PDFs' answer is WSL's mutool and the share's is
        the Poppler; with no Poppler the share's is no backend, its text
        saying why. Revert: resolve leaving `share` unset after the
        cross."""
        answers = [(_sh("mutool"), _names(_UBU, "/usr/bin/mutool")),
                   (_dd(_UBU, "/usr/bin/mutool", "-v"), _OK)]
        found, _runs, _ = self.resolve(
            {"distro": None, "own": {}, "maps": {}},
            answers + _poppler(_native))
        self.assertEqual(found.backend.mode, "wsl")
        self.assertIsNotNone(found.share)
        self.assertEqual(found.share[0].name, "poppler")
        found, _runs, _ = self.resolve(
            {"distro": None, "own": {}, "maps": {}}, answers)
        self.assertIsNone(found.share[0])
        # Its text names a Windows tool only (the review's F8; R-TEXT's
        # "not looked: WSL cannot reach" since step 5): never WSL's
        # install, which cannot serve a share.
        self.assertIn(renderer.WSL_CANNOT_REACH, found.share[1])
        self.assertIn("Install mutool for Windows", found.share[1])
        self.assertNotIn("inside Ubuntu", found.share[1])
        found, _runs, _ = self.resolve(
            {"distro": None, "own": {}, "maps": {}},
            [(["mutool", "-v"], _OK)])
        self.assertIsNone(found.share)

    def test_t12_off_windows_as_before(self):
        """T12: off Windows there is no other side: resolve's runs are
        detect_backend's -- the bare names, nothing through wsl.exe -- and
        a WSL-shaped value is refused as a Windows path, as before. Revert:
        resolve's `windows` true everywhere (a Linux Sublime spawns
        wsl.exe)."""
        for platform_name in ("linux", "darwin"):
            with self.subTest(platform=platform_name):
                found, runs, _ = self.resolve(
                    {"distro": None, "own": {}}, [],
                    platform_name=platform_name)
                self.assertIsNone(found.backend)
                self.assertEqual(runs, [["mutool", "-v"],
                                        ["pdftoppm", "-v"]])
                self.assertIsNone(found.share)

    def test_t19_synctex_follows_the_same_rule(self):
        """T19'' (H4): a drive PDF with no Windows synctex uses the default
        distribution's, found by the one spawn, run with -d Ubuntu-T,
        silently; a Debian-T PDF with none in Debian-T uses the Windows
        one; one that failed in Debian-T does not. Revert:
        resolve_synctex's Windows cross without -d."""
        spec, report, trouble, named = self._synctex(
            {"distro": None, "own": None, "maps": {}},
            [(_sh("synctex"), _names(_UBU, "/usr/bin/synctex")),
             (_dd(_UBU, "/usr/bin/synctex", "-v"),
              (0, b"This is SyncTeX command line utility, version 1.5\n",
               b"", None))])
        self.assertEqual(spec.argv, _dd(_UBU, "/usr/bin/synctex"))
        self.assertEqual(named, _UBU)
        version = (0, b"This is SyncTeX command line utility, version 1.5\n",
                   b"", None)
        spec, report, trouble, named = self._synctex(
            {"distro": _DEB, "own": None, "cross": None},
            [(_dd(_DEB, "synctex", "-v"), wsl_absent("synctex")),
             (["synctex", "-v"], version)])
        self.assertEqual(spec.argv, ["synctex"])
        spec, report, trouble, named = self._synctex(
            {"distro": _DEB, "own": None, "cross": None},
            [(_dd(_DEB, "synctex", "-v"), _NODISTRO),
             (["synctex", "-v"], version)])
        self.assertIsNone(spec)
        self.assertTrue(any(renderer.is_failure(r) for r in report))

    def _synctex(self, plan, answers):
        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch.object(renderer, "run_raw", _Answers(answers)), \
                contextlib.redirect_stdout(io.StringIO()):
            return renderer.resolve_synctex(plan)

    # -- round 2: the review's findings and its green reverts

    def test_m12_a_value_naming_a_gone_distribution_is_wrong(self):
        """M12 (cand F5): mutool_path names WSL's Gone, and WSL says so
        (WSL_E_DISTRO_NOT_FOUND, his machine's bytes): the entry is wrong,
        never "failed"; the same bytes at a distribution's own step are
        failed (W6). Revert: _entry_verdict without its
        WSL_E_DISTRO_NOT_FOUND test."""
        entry = renderer.ToolPath("\\\\wsl.localhost\\Gone\\usr\\bin\\mutool",
                                  "mutool_path")
        found, runs, _ = self.resolve(
            {"preference": "mupdf", "distro": None, "own": {"mutool": entry},
             "maps": {}}, [(_dd("Gone", "/usr/bin/mutool", "-v"),
                            _NODISTRO)])
        self.assertEqual(found.verdicts[0][:3], ("Windows", "mutool",
                                                 "entry wrong"))
        own = renderer.ToolPath("/usr/bin/mutool", "wsl_mutool_paths",
                                entry=_DEB)
        found, runs, _ = self.resolve(
            {"preference": "mupdf", "distro": _DEB, "own": {"mutool": own},
             "cross": {}}, [(_dd(_DEB, "/usr/bin/mutool", "-v"), _NODISTRO)])
        self.assertEqual(found.verdicts[0][:3], (_DEB, "mutool", "failed"))

    def test_m13_a_javascript_check_that_timed_out_is_failed(self):
        """M13 (R-VERDICT): a mutool whose JavaScript check timed out (rc
        -1) is failed -- unknown -- never unusable. Revert: js_ran always
        True."""
        runs = _Answers([(["mutool", "-v"], _OK)])
        out = io.StringIO()
        said = renderer._timeout_said(20, ["mutool"])
        with mock.patch.object(sys, "platform", "linux"), \
                mock.patch.object(renderer, "run_raw", runs), \
                mock.patch.object(renderer.MuPdfBackend, "_run_js",
                                  lambda *a, **k: (-1, "", said)), \
                mock.patch.object(renderer.os.path, "isfile",
                                  lambda path: False), \
                contextlib.redirect_stdout(out):
            found = renderer.resolve({"preference": "mupdf", "distro": None,
                                      "own": {}})
        # This system's place is named on every OS (xplat-fix part 1 §D).
        self.assertEqual(found.verdicts[0][:3], ("Linux", "mutool", "failed"))
        self.assertEqual(found.verdicts[0][0], renderer.native_place())

    def test_f2_a_unc_pdftoppm_path_and_its_siblings(self):
        """F2 (a regression the review found): pdftoppm_path =
        \\\\wsl.localhost\\Debian-T\\usr\\bin\\pdftoppm, "backend": "poppler",
        on Windows: its siblings are derived beside it in the same spelling,
        so every Poppler tool runs in Debian-T (-d) -- as master ran them
        in the default -- and no line says it names no distribution.
        Revert: sibling_paths without its WSL UNC branch (the bare
        /usr/bin/pdfinfo refused)."""
        unc = "\\\\wsl.localhost\\Debian-T\\usr\\bin\\pdftoppm"
        own = {"pdftoppm": renderer.ToolPath(unc, "pdftoppm_path")}
        with mock.patch.object(sys, "platform", "win32"):
            for name, path in renderer.sibling_paths(
                    unc, ("pdfinfo", "pdftotext", "pdftocairo")).items():
                own[name] = renderer.ToolPath(path, "pdftoppm_path", unc)
        answers = [(_dd("Debian-T", "/usr/bin/" + name, "-v"), answer)
                   for name, answer in _POPPLER_OK.items()]
        found, runs, out = self.resolve(
            {"preference": "poppler", "distro": None, "own": own,
             "maps": {}}, answers)
        self.assertIsNotNone(found.backend, out)
        self.assertEqual(sorted(t.argv[:4] == _dd(_DEB)
                                for t in found.backend.tools.values()),
                         [True] * len(found.backend.tools))
        self.assertNotIn("names no distribution", out)

    def test_rg1_wsl_translate_notices_are_no_tools_words(self):
        """RG1 (MEASURED by the coordinator, rg1/README.txt): wsl.exe run
        from a folder, or with a Windows PATH entry, inside another
        distribution writes "wsl: Failed to translate '...'" to stderr and
        still exits 0. No classification reads it: a tool found answers
        found, a file WSL has not stays absent (execvpe), the cross step's
        spawn names D, and a failing run's reason is the tool's own line,
        never the notice. Revert: without_wsl_notices returning the stderr
        as it is."""
        notices = (b"wsl: Failed to translate '\\\\wsl.localhost\\Ubuntu-24.04"
                   b"\\home\\franz\\rg1'\nwsl: Failed to translate '\\\\"
                   b"wsl.localhost\\Ubuntu-24.04\\usr\\bins'\n")
        found, runs, out = self.resolve(
            {"distro": _DEB, "own": {}, "cross": {}},
            [(_dd(_DEB, "mutool", "-v"), (0, b"", notices + _VERSION, None))])
        self.assertEqual(self.argv(found), _dd(_DEB, "mutool"))
        report = []
        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch.object(renderer, "run_raw", _Answers([
                    (_dd(_DEB, "synctex", "-v"),
                     (1, b"", notices + _EXECVPE_MISSING, None)),
                    (_sh("mutool"),
                     (0, b"Debian-T\n/usr/bin/mutool\n", notices, None))])):
            self.assertIsNone(find_tool("synctex", report=report,
                                        distro=_DEB))
            named = renderer.default_distro_tool("mutool")
        self.assertEqual([renderer.reason_kind(r) for r in report], ["file"])
        self.assertEqual(named, (_DEB, "/usr/bin/mutool"))
        # The readers that decode stderr themselves (the re-review): the
        # console detail of a WSL search's reason, the `-v` probe's version
        # read, and the cross step's NOT_NAMED detail carry no notice.
        self.assertNotIn("Failed to translate", report[0].detail)
        asked = []
        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch.object(renderer, "run_raw", _Answers([
                    (_sh("mutool"), (2, b"??\n", notices, None))])):
            renderer.default_distro_tool("mutool", report=asked)
        self.assertNotIn("Failed to translate", asked[0].detail)
        folder = tempfile.mkdtemp(prefix="wsl notices ")
        self.addCleanup(shutil.rmtree, folder, True)
        stand_in = os.path.join(folder, "wsl.exe")
        said = os.path.join(folder, "notices")
        with open(said, "wb") as f:
            f.write(notices)
        with open(stand_in, "w") as f:
            f.write("#!/bin/sh\ncat '%s' >&2\necho 'error: cannot draw "
                    "page 3' >&2\nexit 1\n" % said)
        os.chmod(stand_in, 0o755)
        rc, _out, err = renderer.run_bytes([stand_in, "-d", _DEB, "-e",
                                            "mutool"], timeout=20)
        self.assertNotIn("Failed to translate", err)
        self.assertEqual(renderer.failure_reason(rc, err, wsl=True),
                         "cannot draw page 3")

    def test_t21_f15_is_gone(self):
        """T21 (F15 retired, H1): no OtherDistro, no default-distribution
        cache, no ask of it but the cross step's spawn, no check_document,
        no S1/S1m/S2 writer. A pin (green on its revert's absence)."""
        for name in ("OtherDistro", "wsl_distro", "default_distro",
                     "forget_default", "_default", "wsl_doc_path",
                     "other_distro_said", "drive_path_said",
                     "distro_unasked_said"):
            self.assertFalse(hasattr(renderer, name), name)
        self.assertFalse(hasattr(renderer.Backend, "check_document"))



class _Spec:
    """A backend as tool_notice reads it: its name, mode and tools."""

    def __init__(self, name, mode, tools):
        self.name, self.mode, self.tools = name, mode, tools


_WIN_MUTOOL = _Spec("mupdf", "native", {"mutool": renderer.ToolSpec(
    "mutool", ["mutool"], "native", "mutool 1.28.5")})
_UBU_MUTOOL = _Spec("mupdf", "wsl", {"mutool": renderer.ToolSpec(
    "mutool", renderer.wsl_argv("Ubuntu-24.04", "/usr/bin/mutool"), "wsl",
    "mutool 1.23.10")})
_POPPLER_WIN = _Spec("poppler", "native", {"pdftoppm": renderer.ToolSpec(
    "pdftoppm", ["pdftoppm"], "native", "pdftoppm 24.02.0")})


class TestToolTexts(unittest.TestCase):
    """The tool map's texts (design rev 10.1, build-order step 5: rev 8 §4
    with rev 9's remedies; R-TEXT). Each box text pinned word for word
    against the design; every figure traced to its measurement (T42');
    R-TEXT's phrases per verdict list (T44); the remedies by verdict
    (T57); (c)'s console text on Windows; off Windows nothing new. The
    boxes' showing is notice_probe's."""

    def notice(self, home, backend, verdicts):
        with mock.patch.object(sys, "platform", "win32"):
            return renderer.tool_notice(home, backend, verdicts)

    def test_t42_the_figures_and_their_sources(self):
        """T42': the a1 and a2 middle paragraphs, word for word as the
        design gives them (rev 8 §4); each figure is its measurement's
        (renderer's comment names each: perf P6 rig 4215 -- verify
        0.18-0.19 s, pgfmanual 1,321 pages 9.7 MB 2.34-2.39 s, pad50
        5.42-5.45 s, big20k 9.6-9.9 s). A reading clause names no figure
        at all: the cost follows the page tree, not the size, and drifts
        (perf5 2026-12-08: a 20,000-page PDF's new page 4.14 s on
        2026-12-03, 5.9 s now; its first view 11.9-15.5 s), so it says
        what grows, not by how much. A search is not one step: the index
        is lazy (pdftext.advance answers PENDING until an indexed hit lies
        ahead), so a "no match" or Find All's count waits for the whole
        PDF's text, ~31-38 min on 20,000 pages cross-side -- both boxes
        say a search can take many minutes. W1's figures (rig 2026-12-08,
        the triage's OPEN-W1T, idle, n=3: 50 MB 1.07-1.10 s, 200 MB
        3.88-4.03 s) carry their date in the text, and this row pins only
        that they do -- not that they are current. B's paragraph is POPPLER_LOST
        itself (DRY). Revert: a figure in a reading clause, the search
        clause dropped or back to "each find step", or the W1 clause
        without its date."""
        self.assertEqual(renderer.A1_COST, (
            "Small PDFs save as fast with it (0.2 s for a 70-page PDF). "
            "Large ones save slower, because their saves cross the WSL "
            "bridge and Sublime waits for them: 2.3 s for a 1,300-page, "
            "10 MB PDF, 5.4 s for a 50 MB one, 10 s for a 20,000-page one. "
            "Reading is about as fast for short PDFs, but slows as the page "
            "count grows: very long ones (many thousands of pages) wait "
            "several seconds for each new page and word copy, longer for the "
            "first page, and a search can take many minutes while PdfPane "
            "reads the whole PDF's text."))
        self.assertEqual(renderer.A2_COST, (
            "Each save copies the PDF into WSL and back, and Sublime waits "
            "for it: about 1 s for a 50 MB PDF and 4 s for 200 MB (measured "
            "2026-12-08). Short PDFs read quickly, but reading slows as the "
            "page count grows: very long ones (many thousands of pages) wait "
            "several seconds for each new page and word copy, longer for the "
            "first page, and a search can take many minutes while PdfPane "
            "reads the whole PDF's text."))
        self.assertTrue(renderer.A2_W1_SAVES.endswith(
            "(measured 2026-12-08)"))
        self.assertIn(renderer.A2_W1_SAVES, renderer.A2_COST)
        for text in (renderer.A1_COST, renderer.A2_COST):
            self.assertIn("a search can take many minutes while PdfPane "
                          "reads the whole PDF's text.", text)
            self.assertNotIn("find step", text)
            for sentence in re.split(r"(?<=\.) (?=[A-Z])", text):
                if "read" in sentence.lower():
                    self.assertNotRegex(sentence, r"\d")
        self.assertEqual(renderer.B_COST, (
            "Without mutool PdfPane cannot do searching, links, annotations, "
            "the outline, the scheme, readable and invert appearances, "
            "SyncTeX, and cannot make or save marks."))
        self.assertEqual(renderer.POPPLER_LOST, (
            "searching", "links", "annotations", "the outline",
            "the scheme, readable and invert appearances", "SyncTeX"))

    def test_t44_texts_name_only_the_places_looked_in(self):
        """T44 (R-TEXT): for each verdict list the box and the bar name
        exactly the places in the list with their verdicts -- never
        "anywhere", never "in WSL" for a place not named -- a failed place
        as "could not be asked", never "no mutool"; a found place says
        nothing; no wsl.exe at all names no place. Revert: write `failed`
        as absent."""
        # Windows' texts (xplat-fix part 1: this system's place is native_place()).
        with on_platform("win32"):
            absent_deb = ("Debian", "mutool", renderer.ABSENT, "", "")
            cases = (
                ("Debian", _WIN_MUTOOL, [absent_deb, ("Windows", "mutool",
                                                      renderer.FOUND, "", "")],
                 "a1", ["Debian's PATH"], ["Windows' PATH", "anywhere"]),
                ("Windows", _POPPLER_WIN, [
                    ("Windows", "mutool", renderer.ABSENT, "", ""),
                    ("Ubuntu", "mutool", renderer.ABSENT, "", ""),
                    ("Windows", "pdftoppm", renderer.FOUND, "", "")],
                 "b", ["the PATH Sublime started with", "the PATH of Ubuntu"],
                 ["anywhere", "in WSL"]),
                ("Windows", _POPPLER_WIN, [
                    ("Windows", "mutool", renderer.ABSENT, "", ""),
                    (renderer.DEFAULT_DISTRO, "mutool", renderer.FAILED,
                     "PdfPane stopped its probe after 10 s", "")],
                 "b\u2032", ["WSL's default distribution could not be asked: "
                             "PdfPane stopped its probe after 10 s"],
                 ["no mutool in WSL", "anywhere"]),
                ("Windows", _POPPLER_WIN, [
                    ("Windows", "mutool", renderer.ABSENT, "", ""),
                    (renderer.DEFAULT_DISTRO, "mutool", renderer.ABSENT, "", "")],
                 "b", ["the PATH Sublime started with"],
                 ["WSL", "anywhere"]),
                ("Debian", _WIN_MUTOOL, [
                    ("Debian", "mutool", renderer.UNUSABLE,
                     "ignoring a mutool that failed its JavaScript check: no "
                     "output", "/usr/bin/mutool"),
                    ("Windows", "mutool", renderer.FOUND, "", "")],
                 "a1", ["Debian has a mutool (/usr/bin/mutool) that failed its "
                        "JavaScript check: no output"], ["no mutool"]))
            for home, backend, verdicts, kind, said, never in cases:
                with self.subTest(kind=kind, said=said[0]):
                    notice = self.notice(home, backend, verdicts)
                    self.assertEqual(notice.kind, kind)
                    text = notice.box("a.pdf") + "\n" + notice.bar("a.pdf")
                    for part in said:
                        self.assertIn(part, text)
                    for part in never:
                        self.assertNotIn(part, text)

    def test_t57_remedies_by_verdict(self):
        """T57: rev 9's remedy per verdict, never per place alone: absent
        in X -- install inside X, then restart Sublime; absent on Windows
        and WSL unavailable -- install for Windows, then restart Sublime
        (no WSL advice); entry wrong -- fix or clear it with the palette
        command; unusable -- replace it or choose another; failed --
        restart Sublime to ask again. Every install remedy points to the
        README (his "Generic + README"). Revert: the remedy by place."""
        # Windows' texts (xplat-fix part 1: this system's place is native_place()).
        with on_platform("win32"):
            remedy = renderer.verdict_remedy
            for entry, home, want in (
                    (("Debian", "mutool", renderer.ABSENT, "", ""), "Debian",
                     "Install mutool inside Debian (see PdfPane's README), then "
                     "restart Sublime."),
                    (("Windows", "mutool", renderer.ABSENT, "", ""), "Windows",
                     "Install mutool for Windows (see PdfPane's README), then "
                     "restart Sublime."),
                    ((renderer.DEFAULT_DISTRO, "mutool", renderer.UNAVAILABLE,
                      "no distributions", ""), "Windows",
                     "Install mutool for Windows (see PdfPane's README), then "
                     "restart Sublime."),
                    (("Debian", "mutool", renderer.ENTRY_WRONG, "x",
                      "wsl_mutool_paths' Debian entry"), "Debian",
                     "Fix or clear wsl_mutool_paths' Debian entry (PdfPane: "
                     "Choose the tools\u2026)."),
                    (("Windows", "mutool", renderer.UNUSABLE, "x",
                      "C:\\Tools\\mutool.exe"), "Windows",
                     "Replace C:\\Tools\\mutool.exe, or choose another mutool "
                     "(PdfPane: Choose the tools\u2026)."),
                    (("Ubuntu", "mutool", renderer.FAILED, "x", ""), "Windows",
                     "Restart Sublime to ask again."),
                    (("Ubuntu", "mutool", renderer.ABSENT, "", ""), "Windows",
                     "Install mutool inside Ubuntu (see PdfPane's README), then "
                     "restart Sublime."),
                    (("Windows", "pdftoppm", renderer.ABSENT, "", ""), "Windows",
                     None)):
                with self.subTest(entry=entry[:3]):
                    self.assertEqual(remedy(entry, home), want)

    def test_the_boxes_words(self):
        """The b box (WSL unavailable on a Windows PDF, rev 8 §4 with rev
        9's remedy) and b' (his Q1: Poppler for now; rev 9: "restart
        Sublime to ask again"), whole; b' is never noted, b is; a2 after a
        Windows mutool that did not answer is not noted either (R-AUTO's
        row)."""
        # Windows' texts (xplat-fix part 1: this system's place is native_place()).
        with on_platform("win32"):
            said = ("Windows Subsystem for Linux has no installed distributions "
                    "(WSL_E_DEFAULT_DISTRO_NOT_FOUND)")
            b = self.notice("Windows", _POPPLER_WIN, [
                ("Windows", "mutool", renderer.ABSENT, "", ""),
                (renderer.DEFAULT_DISTRO, "mutool", renderer.UNAVAILABLE, said,
                 "")])
            self.assertEqual(b.box("a.pdf"), (
                "a.pdf opened view only, with Poppler. No mutool on the PATH "
                "Sublime started with; WSL could not run it: %s.\n\nWithout "
                "mutool PdfPane cannot do searching, links, annotations, the "
                "outline, the scheme, readable and invert appearances, SyncTeX, "
                "and cannot make or save marks.\n\nInstall mutool for Windows "
                "(see PdfPane's README), then restart Sublime. To choose a mutool "
                "PdfPane did not find: PdfPane: Choose the tools\u2026." % said))
            self.assertEqual(b.bar("a.pdf"), (
                "a.pdf: view only (Poppler) -- no mutool on the PATH Sublime "
                "started with; WSL could not run it"))
            self.assertTrue(b.noted)
            failed = self.notice("Windows", _POPPLER_WIN, [
                ("Windows", "mutool", renderer.ABSENT, "", ""),
                ("Ubuntu", "mutool", renderer.FAILED,
                 "PdfPane stopped its probe after 10 s", "")])
            self.assertEqual(failed.box("a.pdf"), (
                "a.pdf opened view only, with Poppler, for now. No mutool on the "
                "PATH Sublime started with; Ubuntu (WSL's default distribution) "
                "could not be asked: PdfPane stopped its probe after 10 s. "
                "Install mutool for Windows (see PdfPane's README), then "
                "restart Sublime. Restart Sublime to ask again.\n\nTo choose "
                "a mutool PdfPane did not find: PdfPane: Choose the "
                "tools\u2026."))
            self.assertFalse(failed.noted)
            a2 = self.notice("Windows", _UBU_MUTOOL, [
                ("Windows", "mutool", renderer.FAILED,
                 "PdfPane stopped its probe after 20 s", ""),
                ("Ubuntu-24.04", "mutool", renderer.FOUND, "", "")])
            self.assertEqual(a2.kind, "a2")
            self.assertFalse(a2.noted)
            self.assertTrue(a2.box("a.pdf").endswith(
                "\n\nRestart Sublime to ask again. To choose another mutool: "
                "PdfPane: Choose the tools\u2026."))

    def test_which_tabs_have_a_notice(self):
        """R-AUTO's rows: a tool of the PDF's own side, a "poppler" setting
        (no mutool looked for), a tab whose tool the verdicts do not
        describe, and off Windows a mutool of the other side (a1, a2 are
        WSL's): no notice. Off Windows a Poppler tab whose mutool lookup was
        definite: box b (xplat-fix part 1, V5). Reverts: the win32 gate
        back in tool_notice (the b arm red); the mupdf branch's gate
        dropped (the a1 arm red)."""
        own = [("Debian", "mutool", renderer.FOUND, "", "")]
        self.assertIsNone(self.notice("Debian", _WIN_MUTOOL, own))
        self.assertIsNone(self.notice("Windows", _POPPLER_WIN, [
            ("Windows", "pdftoppm", renderer.FOUND, "", "")]))
        self.assertIsNone(self.notice("Windows", _WIN_MUTOOL, [
            ("Windows", "mutool", renderer.ABSENT, "", "")]))
        with mock.patch.object(sys, "platform", "linux"):
            self.assertIsNone(renderer.tool_notice(
                "Debian", _WIN_MUTOOL, [("Debian", "mutool",
                                         renderer.ABSENT, "", "")]))
            b = renderer.tool_notice("Linux", _POPPLER_WIN, [
                ("Linux", "mutool", renderer.ABSENT, "", ""),
                ("Linux", "pdftoppm", renderer.FOUND, "", "")])
            self.assertEqual(getattr(b, "kind", None), "b")

    def test_c_the_no_renderer_text_on_every_os(self):
        """(c) on every OS (R-TEXT; xplat-fix part 1 §E): the places looked
        in with their verdicts -- each place's absent tools said once, at
        its first absent verdict, joined by " or " -- then the remedies
        (computed on the unmerged list) and the palette command; a network
        share's text says WSL cannot reach it and gives no WSL remedy (RL4,
        F8). Reverts: the win32 gate (the Linux rows red); the merge dropped
        (every row red); consecutive verdicts merged only (the Windows row
        red)."""
        verdicts = [("Windows", "mutool", renderer.ABSENT, "", ""),
                    ("Ubuntu", "mutool", renderer.ABSENT, "", ""),
                    ("Windows", "pdftoppm", renderer.ABSENT, "", ""),
                    ("Ubuntu", "pdftoppm", renderer.ABSENT, "", "")]
        with on_platform("win32"):
            text = renderer._no_backend_text("auto", [], None,
                                             verdicts=verdicts)
            share = renderer._no_backend_text("auto", [], None, share=True,
                                              verdicts=verdicts)
        self.assertEqual(text, (
            "No mutool or pdftoppm on the PATH Sublime started with; no "
            "mutool or pdftoppm on the PATH of Ubuntu, WSL's default "
            "distribution (as `wsl -e` sees it).\nInstall mutool for Windows "
            "(see PdfPane's README), then restart Sublime. Install mutool "
            "inside Ubuntu (see PdfPane's README), then restart Sublime. To "
            "choose a mutool PdfPane did not find: PdfPane: Choose the "
            "tools\u2026."))
        self.assertEqual(share, (
            "No mutool or pdftoppm on the PATH Sublime started with; WSL "
            "cannot reach a PDF on a network share.\nInstall mutool for "
            "Windows (see PdfPane's README), then restart Sublime. To choose "
            "a mutool PdfPane did not find: PdfPane: Choose the tools\u2026."))
        unfound = ("To choose a mutool PdfPane did not find: PdfPane: Choose "
                   "the tools\u2026.")
        for platform_name, place, folders in (
                ("linux", "Linux", "/usr/local/bin, /usr/bin, /bin, "
                 "/home/linuxbrew/.linuxbrew/bin or ~/.local/bin"),
                ("darwin", "macOS", "/opt/homebrew/bin, /usr/local/bin, "
                 "/opt/local/bin or /usr/bin")):
            with on_platform(platform_name):
                text = renderer._no_backend_text("auto", [], verdicts=[
                    (place, "mutool", renderer.ABSENT, "", "", ""),
                    (place, "pdftoppm", renderer.ABSENT, "", "", "")])
                wrong = renderer._no_backend_text("auto", [], verdicts=[
                    (place, "mutool", renderer.ENTRY_WRONG,
                     "mutool_path is set to '/x', which does not run as "
                     "mutool. Fix or clear that setting (PdfPane: Choose the "
                     "tools\u2026); PdfPane will not fall back to a "
                     "different mutool.", "mutool_path", "/x"),
                    (place, "pdftoppm", renderer.ABSENT, "", "", "")])
            with self.subTest(platform=platform_name):
                self.assertEqual(text, (
                    "No mutool or pdftoppm on the PATH Sublime started with "
                    "or in %s.\nInstall mutool (see PdfPane's README), then "
                    "restart Sublime. %s" % (folders, unfound)))
                self.assertEqual(wrong, (
                    "mutool_path is set to '/x', which does not run as "
                    "mutool; no pdftoppm on the PATH Sublime started with or "
                    "in %s.\nFix or clear mutool_path (PdfPane: Choose the "
                    "tools\u2026)." % folders))

    def test_a_place_s_tool_is_never_windows_s(self):
        """His text names Windows' tool "the Windows mutool", never
        "Windows's mutool" (the coordinator, round 2): an unusable searched
        mutool's remedy and bar form, on Windows and in the default
        distribution; a distribution's tool keeps its possessive."""
        # The Windows texts, under win32 (xplat-fix part 1: the native
        # place is native_place(), "Windows" on Windows only).
        with on_platform("win32"):
            for place, want in (
                    ("Windows", "the Windows mutool"),
                    (renderer.DEFAULT_DISTRO,
                     "the mutool of WSL's default distribution"),
                    ("Debian", "Debian's mutool")):
                entry = (place, "mutool", renderer.UNUSABLE, "x: no output", "")
                with self.subTest(place=place):
                    self.assertEqual(
                        renderer.verdict_remedy(entry, "Windows"),
                        "Replace %s, or choose another mutool (PdfPane: Choose "
                        "the tools\u2026)." % want)
                    self.assertEqual(renderer.verdict_short(entry, "Windows"),
                                     "%s failed its JavaScript check" % want)
            entry = ("Windows", "pdftoppm", renderer.UNUSABLE, "x", "")
            self.assertEqual(renderer.verdict_remedy(entry, "Windows"),
                             "Replace the Windows pdftoppm.")

    def test_poppler_s_entries_name_no_palette_command(self):
        """The re-review's R2-1 and R2-2 (F1's twins): the palette chooses
        mutool and synctex only (his "Leave it out"), so on Windows a wrong
        pdftoppm_path -- and a Poppler sibling beside it -- is "Fix or
        clear that setting." on its own line and "Fix or clear
        pdftoppm_path." in (c)'s remedies, while mutool_path and
        synctex_path name the palette command. Reverts: the palette for
        every tool in override_line; `if name != "mutool"` dropped in
        verdict_remedy."""
        with mock.patch.object(sys, "platform", "win32"):
            lines = {name: renderer.override_line(
                name, "C:\\p\\%s.exe" % name,
                "which does not run as %s" % name)
                for name in ("mutool", "synctex", "pdftoppm", "pdfinfo")}
        for name in ("mutool", "synctex"):
            self.assertTrue(lines[name].endswith(
                ". Fix or clear that setting (PdfPane: Choose the tools"
                "\u2026)."), lines[name])
        for name in ("pdftoppm", "pdfinfo"):
            self.assertTrue(lines[name].endswith(
                ". Fix or clear that setting."), lines[name])
        self.assertEqual(renderer.verdict_remedy(
            ("Windows", "pdftoppm", renderer.ENTRY_WRONG, "x",
             "pdftoppm_path", "C:\\p\\pdftoppm.exe"), "Windows"),
            "Fix or clear pdftoppm_path.")
        with mock.patch.object(sys, "platform", "win32"):
            text = renderer._no_backend_text("auto", [], verdicts=[
                ("Windows", "mutool", renderer.ABSENT, "", "", ""),
                ("Windows", "pdftoppm", renderer.ENTRY_WRONG,
                 "pdftoppm_path is set to 'C:\\p\\pdftoppm.exe', which "
                 "does not run as pdftoppm. Fix or clear that setting.",
                 "pdftoppm_path", "C:\\p\\pdftoppm.exe")])
        self.assertIn("Fix or clear pdftoppm_path. ", text)
        self.assertNotIn("Fix or clear pdftoppm_path (", text)
        # V2 (xplat-fix part 1): off Windows too the palette chooses mutool
        # and synctex only; a Poppler tool's line names no palette command.
        with mock.patch.object(sys, "platform", "linux"):
            lines = {name: renderer.override_line(
                name, "/p/%s" % name, "which does not run as %s" % name)
                for name in ("mutool", "synctex", "pdftoppm", "pdfinfo")}
        for name in ("mutool", "synctex"):
            self.assertTrue(lines[name].endswith(
                ". Fix or clear that setting (PdfPane: Choose the tools"
                "\u2026); PdfPane will not fall back to a different %s."
                % name), lines[name])
        for name in ("pdftoppm", "pdfinfo"):
            self.assertTrue(lines[name].endswith(
                ". Fix or clear that setting; PdfPane will not fall back to "
                "a different %s." % name), lines[name])

    def resolved(self, plan, answers):
        """renderer.resolve in TestToolMap's faked world (Windows)."""
        return TestToolMap.resolve(self, plan, answers)[0]

    def test_f1_c_under_poppler_advises_poppler(self):
        """The review's F1 (class 1, its resolve_texts.py case 7): under
        "backend": "poppler" with no Poppler anywhere, (c) advises Poppler
        or the setting -- never a mutool, which "poppler" never uses.
        Revert: the palette sentence whatever the preference."""
        want = ('"backend" is "poppler", so PdfPane looked for Poppler '
                "only.\n%s\nInstall Poppler (see PdfPane's README), then "
                'restart Sublime; or set "backend" to "auto".')
        found = self.resolved(
            {"preference": "poppler", "distro": None, "own": {},
             "cross": {}, "maps": {}},
            [(_sh("pdftoppm"), _names(_UBUNTU, ""))])
        self.assertEqual(found.error, want % (
            "No pdftoppm on the PATH Sublime started with; no pdftoppm on "
            "the PATH of Ubuntu-24.04, WSL's default distribution (as `wsl "
            "-e` sees it)."))
        found = self.resolved({"preference": "poppler", "distro": "Debian",
                               "own": {}, "cross": {}}, [])
        self.assertEqual(found.error, want % (
            "No pdftoppm on Debian's PATH (as `wsl -e` sees it); no "
            "pdftoppm on the PATH Sublime started with."))
        self.assertNotIn("mutool", found.error)

    def test_f2_a_failed_entry_says_its_own_line(self):
        """The review's F2: a set entry that did not answer (mutool_path
        timing out, WSL's default distribution's mutool found: a2) is said
        once, by its own line -- not its name twice and a doubled full
        stop. Revert: "<setting> could not be asked: <its line>"."""
        found = self.resolved(
            {"preference": "auto", "distro": None, "own": {
                "mutool": renderer.ToolPath("C:\\x\\mutool.exe",
                                            "mutool_path")},
             "cross": {}, "maps": {}},
            [(["C:\\x\\mutool.exe", "-v"], _TIMEOUT),
             (_sh("mutool"), _names(_UBUNTU, "/usr/bin/mutool")),
             (_dd(_UBUNTU, "/usr/bin/mutool", "-v"), _OK)])
        notice = self.notice("Windows", found.backend, found.verdicts)
        self.assertEqual(notice.box("a.pdf").split("\n\n")[0], (
            "a.pdf is on Windows. mutool_path is set to %r, and PdfPane "
            "stopped its probe after 20 s, so PdfPane opened the PDF with "
            "Ubuntu-24.04's mutool (%s), WSL's default distribution."
            % ("C:\\x\\mutool.exe",
               found.backend.tools["mutool"].version.split()[-1])))
        self.assertFalse(notice.noted)

    def test_f3_the_note_keys_a_verdict_by_its_entry_not_its_words(self):
        """The review's F3 (rev 7 R-BOX's key: the entry's setting and
        value): a wrong entry's verdict is keyed by (place, verdict,
        setting, value), so a reworded PdfPane line shows no box again,
        and another value does. Revert: the key by the verdict's words."""
        found = self.resolved(
            {"preference": "auto", "distro": None, "own": {
                "mutool": renderer.ToolPath("C:\\x\\mutool.exe",
                                            "mutool_path")},
             "cross": {}, "maps": {}},
            [(_sh("mutool"), _names(_UBUNTU, "/usr/bin/mutool")),
             (_dd(_UBUNTU, "/usr/bin/mutool", "-v"), _OK)])
        notice = self.notice("Windows", found.backend, found.verdicts)
        self.assertEqual(notice.key[4:], [
            ["Windows", "entry wrong", "mutool_path", "C:\\x\\mutool.exe"],
            [_UBUNTU, "found", "", ""]])
        reworded = [tuple(v[:3]) + ("another wording",) + tuple(v[4:])
                    for v in found.verdicts]
        self.assertEqual(self.notice("Windows", found.backend,
                                     reworded).key, notice.key)
        moved = [tuple(v[:5]) + ("C:\\y\\mutool.exe",)
                 if v[2] == "entry wrong" else v for v in found.verdicts]
        self.assertNotEqual(self.notice("Windows", found.backend,
                                        moved).key, notice.key)

    def test_an_entry_line_names_the_palette_command_on_every_os(self):
        """R-TEXT's "entry wrong" remedy on the entry's own console line
        names the palette command on every OS (V2, xplat-fix part 1); off
        Windows it keeps its promise of no fallback after it. Revert: the
        old if/else (the palette on Windows only)."""
        with mock.patch.object(sys, "platform", "win32"):
            line = renderer.override_line("mutool", "C:\\x\\mutool.exe",
                                          "which does not run as mutool")
        self.assertTrue(line.endswith(
            ". Fix or clear that setting (PdfPane: Choose the tools\u2026)."))
        for platform_name in ("linux", "darwin"):
            with mock.patch.object(sys, "platform", platform_name):
                line = renderer.override_line("mutool", "/x/mutool",
                                              "which does not run as mutool")
            self.assertEqual(
                line, "PdfPane: mutool_path is set to '/x/mutool', which "
                "does not run as mutool. Fix or clear that setting (PdfPane: "
                "Choose the tools\u2026); PdfPane will not fall back to a "
                "different mutool.")


@unittest.skipUnless(os.name == "posix" and shutil.which("sh"),
                     "the scratch scripts run in a POSIX sh")
class TestNativeSearch(unittest.TestCase):
    """Section 0 of xplat-fix part 1: the one search source. S1 the
    table per platform; S2 the DRY pin (both phrases read
    _CANDIDATE_DIRS); native_place per platform. Revert: the folders
    dropped (S1 linux and darwin red)."""

    TABLE = {
        "win32": ("the PATH Sublime started with",
                  "no mutool on the PATH Sublime started with", "Windows"),
        # Linux's user prefixes since xplat-fix part 2 (L.2b).
        "linux": ("the PATH Sublime started with, then /usr/local/bin, "
                  "/usr/bin, /bin, /home/linuxbrew/.linuxbrew/bin and "
                  "~/.local/bin",
                  "no mutool on the PATH Sublime started with or in "
                  "/usr/local/bin, /usr/bin, /bin, /home/linuxbrew/.linuxbrew/"
                  "bin or ~/.local/bin", "Linux"),
        "darwin": ("the PATH Sublime started with, then /opt/homebrew/bin, "
                   "/usr/local/bin, /opt/local/bin and /usr/bin",
                   "no mutool on the PATH Sublime started with or in "
                   "/opt/homebrew/bin, /usr/local/bin, /opt/local/bin or "
                   "/usr/bin", "macOS"),
        # No folders known: as Windows.
        "freebsd14": ("the PATH Sublime started with",
                      "no mutool on the PATH Sublime started with", "Linux"),
    }

    def test_s1_the_table_per_platform(self):
        for platform_name, (order, absent, place) in self.TABLE.items():
            with self.subTest(platform=platform_name), \
                    on_platform(platform_name):
                self.assertEqual(renderer.native_search_order(), order)
                self.assertEqual(renderer.native_absent("mutool"), absent)
                self.assertEqual(renderer.native_place(), place)
        with on_platform("linux"):
            self.assertEqual(
                renderer.native_absent("mutool or pdftoppm"),
                "no mutool or pdftoppm on the PATH Sublime started with or in "
                "/usr/local/bin, /usr/bin, /bin, /home/linuxbrew/.linuxbrew/bin "
                "or ~/.local/bin")

    def test_s2_both_phrases_read_the_candidate_folders(self):
        with on_platform("linux"), mock.patch.dict(
                renderer._CANDIDATE_DIRS, {"linux": ["/x"]}):
            self.assertEqual(renderer.native_search_order(),
                             "the PATH Sublime started with, then /x")
            self.assertEqual(renderer.native_absent("mutool"),
                             "no mutool on the PATH Sublime started with or "
                             "in /x")


class TestOffWindowsTexts(unittest.TestCase):
    """Section D of xplat-fix part 1 (V5): off Windows this system's place
    is named by its OS (native_place) in today's templates -- absent as the
    search's own folders, its short form "no mutool found", its remedy
    "Install mutool (see PdfPane's README)" -- and its tool is "mutool",
    never "the Windows mutool". Revert: verdict_remedy keyed on WINDOWS
    (the absent remedy names "inside Linux")."""

    FOLDERS = {"linux": "/usr/local/bin, /usr/bin, /bin, "
                         "/home/linuxbrew/.linuxbrew/bin or ~/.local/bin",
               "darwin": "/opt/homebrew/bin, /usr/local/bin, /opt/local/bin "
                         "or /usr/bin"}

    def test_each_verdict_on_linux_and_macos(self):
        choose = "PdfPane: Choose the tools…"
        for platform_name, place in (("linux", "Linux"), ("darwin", "macOS")):
            line = ("mutool_path is set to '/x/mutool', which does not run as "
                    "mutool. Fix or clear that setting (%s); PdfPane will not "
                    "fall back to a different mutool." % choose)
            rows = (
                ((place, "mutool", renderer.ABSENT, "", "", ""),
                 "no mutool on the PATH Sublime started with or in %s"
                 % self.FOLDERS[platform_name],
                 "no mutool found",
                 "Install mutool (see PdfPane's README), then restart "
                 "Sublime."),
                ((place, "mutool", renderer.UNUSABLE,
                  "ignoring a mutool that failed its JavaScript check: no "
                  "output", "/usr/bin/mutool", "/usr/bin/mutool"),
                 "%s has a mutool (/usr/bin/mutool) that failed its "
                 "JavaScript check: no output" % place,
                 "mutool failed its JavaScript check",
                 "Replace /usr/bin/mutool, or choose another mutool (%s)."
                 % choose),
                ((place, "mutool", renderer.ENTRY_WRONG, line, "mutool_path",
                  "/x/mutool"),
                 "mutool_path is set to '/x/mutool', which does not run as "
                 "mutool", "mutool_path does not work",
                 "Fix or clear mutool_path (%s)." % choose),
                ((place, "mutool", renderer.FAILED,
                  "PdfPane stopped its probe after 20 s", "", ""),
                 "%s could not be asked: PdfPane stopped its probe after 20 s"
                 % place, "%s could not be asked" % place,
                 "Restart Sublime to ask again."))
            with on_platform(platform_name):
                self.assertEqual(renderer.native_place(), place)
                self.assertEqual(renderer._tool_of(place, "mutool"), "mutool")
                for entry, phrase, short, remedy in rows:
                    with self.subTest(platform=platform_name,
                                      verdict=entry[2]):
                        self.assertEqual(
                            renderer.verdict_phrase(entry, place), phrase)
                        self.assertEqual(
                            renderer.verdict_short(entry, place), short)
                        self.assertEqual(
                            renderer.verdict_remedy(entry, place), remedy)
        with on_platform("win32"):
            self.assertEqual(renderer._tool_of("Windows", "mutool"),
                             "the Windows mutool")

    def test_xp_v5r_resolve_names_the_native_place(self):
        """XP-V5r: resolve off Windows (run_raw and isfile faked, no login
        shell asked: no real tool runs, the host's /usr/bin/mutool is never
        reached) names this system's place native_place() in every verdict,
        and the notice built from them is box b. Revert: own_place "" off
        Windows."""
        answers = [([name, "-v"], answer) for name, answer in
                   _POPPLER_OK.items()]
        found, runs, _ = TestToolMap.resolve(
            self, {"distro": None, "own": {}}, answers, platform_name="linux")
        self.assertEqual([v[:3] for v in found.verdicts],
                         [("Linux", "mutool", "absent"),
                          ("Linux", "pdftoppm", "found")])
        with on_platform("linux"):
            self.assertTrue(all(v[0] == renderer.native_place()
                                for v in found.verdicts))
            notice = renderer.tool_notice(renderer.native_place(),
                                          found.backend, found.verdicts)
        self.assertEqual(getattr(notice, "kind", None), "b")

    def test_xp_v5k_the_note_s_version_slot(self):
        """XP-V5k: box b's note key holds '' where a1's holds the tool's
        version: b names no Poppler version, so an upgrade in place is the
        same Poppler (his "once per place and tool ever"). Revert: the
        version back in b's key."""
        with on_platform("linux"):
            b = renderer.tool_notice("Linux", _POPPLER_WIN, [
                ("Linux", "mutool", renderer.ABSENT, "", ""),
                ("Linux", "pdftoppm", renderer.FOUND, "", "")])
        self.assertEqual(b.key[:4], ["linux", "b", "", ""])
        with on_platform("win32"):
            a1 = renderer.tool_notice("Debian", _WIN_MUTOOL, [
                ("Debian", "mutool", renderer.ABSENT, "", ""),
                ("Windows", "mutool", renderer.FOUND, "", "")])
        self.assertEqual(a1.key[:4], ["debian", "a1", "", "mutool 1.28.5"])


#: A Windows launch error as run_raw words it (the real text of WinError 5).
_WIN_LAUNCH = (None, b"", b"", "could not be started: PermissionError: "
               "[WinError 5] Access is denied")
_WIN_DENIED = "PermissionError: [WinError 5] Access is denied"
_FAKE_POPPLER = "#!/bin/sh\necho '%s version 24.02.0' >&2\n"


class TestUnstartable(unittest.TestCase):
    """D0 of xplat-fix part 1: UNSTARTABLE, a native tool that could not be
    started. A native search whose missing tool's own reasons are all
    launch errors -- a file the spawn's walk reaches (spawn_sees) that
    could not start -- is not "could not be asked ... Restart Sublime to
    ask again" (a restart cannot help) but "PdfPane could not start
    <tool> (<the launch text>)", "Fix what keeps <tool> from starting,
    then restart Sublime.", box b noted once per launch text. A bare-name
    launch error with no file seen is no failure: absent. Rows U-win,
    U-linux (a, a2, b), U-trouble, U-mixed, U-cross (a, b), XP-PN's
    unstartable arm and U-walk-dir (v32-W1E: a folder named like the tool
    earlier on the walk, X-WALK-DIR)."""

    @contextlib.contextmanager
    def faked(self, platform_name, answers, process_folders=None):
        """sys.platform, run_raw answering `answers`, mutool's JavaScript
        check passing, HOME, ENV, BASH_ENV and ZDOTDIR an empty folder's
        (_no_profile; no login shell is asked); on Windows the
        CreateProcess walk's folders as given. Yields the runs."""
        runs = _Answers(answers)
        with contextlib.ExitStack() as stack:
            stack.enter_context(_no_profile(stack.enter_context(
                tempfile.TemporaryDirectory(prefix="pdfpane home "))))
            stack.enter_context(mock.patch.object(sys, "platform",
                                                  platform_name))
            stack.enter_context(mock.patch.object(renderer, "run_raw", runs))
            stack.enter_context(mock.patch.object(
                renderer.MuPdfBackend, "_run_js",
                lambda *a, **k: (0, "ok\n", "")))
            if process_folders is not None:
                stack.enter_context(mock.patch.object(
                    renderer, "_create_process_folders",
                    lambda name: list(process_folders)))
            # The host's search seams (F-seam): the walk the rows' PATH or
            # process folders; any other host file raises. Its rows set
            # the candidate folders themselves (_CANDIDATE_DIRS), so no
            # _candidate_dirs fake: one would change nothing here.
            stack.enter_context(mock.patch.object(
                renderer, "_exec_path", lambda name: list(process_folders or ())
                if sys.platform == "win32" else os.get_exec_path()))
            stack.enter_context(mock.patch.object(
                renderer.os.path, "isfile", _seam_isfile(os.path.isfile)))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            yield runs.calls

    def folder(self, files=()):
        """A temp folder holding `files` {name: (bytes, mode)}."""
        path = tempfile.mkdtemp(prefix="pdfpane unstartable ")
        self.addCleanup(shutil.rmtree, path, True)
        for name, (data, mode) in dict(files).items():
            with open(os.path.join(path, name), "wb") as f:
                f.write(data)
            os.chmod(os.path.join(path, name), mode)
        return path

    def test_u_win(self):
        """U-win: a native launch error on Windows with mutool.exe seen by
        the walk: the verdict, its phrase, short and named remedy; a2's
        lead, remedy and bar. With the walk's folder empty the same text
        gives absent. Reverts: _attempt's branch removed (FAILED); the
        walk dropped (the empty arm red); the tool unnamed ("it")."""
        seen = self.folder({"mutool.exe": (b"MZ", 0o644)})
        answers = [(["mutool", "-v"], _WIN_LAUNCH),
                   (_sh("mutool"), _names(_UBU, "/usr/bin/mutool")),
                   (_dd(_UBU, "/usr/bin/mutool", "-v"), _OK)]
        with self.faked("win32", answers, [seen]):
            found = renderer.resolve({"distro": None, "own": {}, "maps": {}})
            own = renderer._verdict(found.verdicts[0])
            self.assertEqual(own, ("Windows", "mutool", "unstartable",
                                   _WIN_DENIED, "", _WIN_DENIED, "start"))
            self.assertEqual(renderer.verdict_phrase(own, "Windows"),
                             "PdfPane could not start the Windows mutool "
                             "(%s)" % _WIN_DENIED)
            self.assertEqual(renderer.verdict_short(own, "Windows"),
                             "the Windows mutool could not be started")
            self.assertEqual(renderer.verdict_remedy(own, "Windows"),
                             "Fix what keeps the Windows mutool from "
                             "starting, then restart Sublime.")
            notice = renderer.tool_notice("Windows", found.backend,
                                          found.verdicts)
            self.assertEqual((notice.kind, notice.noted), ("a2", True))
            box = notice.box("a.pdf")
            self.assertTrue(box.startswith(
                "a.pdf is on Windows. PdfPane could not start the Windows "
                "mutool (%s), so PdfPane opened the PDF with Ubuntu-T's mutool "
                "(1.23.10), WSL's default distribution.\n\n" % _WIN_DENIED),
                box)
            self.assertTrue(box.endswith(
                "\n\nFix what keeps the Windows mutool from starting, then "
                "restart Sublime. To choose another mutool: PdfPane: Choose "
                "the tools…."), box)
            self.assertEqual(notice.bar("a.pdf"), (
                "a.pdf: Ubuntu-T's mutool (the Windows mutool could not be "
                "started; slower saves of large PDFs)"))
        with self.faked("win32", answers, [self.folder()]):
            found = renderer.resolve({"distro": None, "own": {}, "maps": {}})
            own = renderer._verdict(found.verdicts[0])
            self.assertEqual(own[:3], ("Windows", "mutool", "absent"))
            self.assertEqual(renderer.verdict_phrase(own, "Windows"),
                             "no mutool on the PATH Sublime started with")

    def test_u_walk_dir_a_folder_named_like_the_tool(self):
        """U-walk-dir (v32-W1E, X-WALK-DIR): on Windows a FOLDER mutool.exe
        earlier on the walk stops CreateProcess (WinError 5), and
        spawn_sees skips it. With a file mutool.exe later on the walk the
        launch error is a Windows mutool's that could not start
        (UNSTARTABLE); with none the tool is absent. Both true. Reverts:
        spawn_sees stopping at the folder with None (the first arm
        absent); stopping there and returning the folder (the second arm
        unstartable)."""
        dir_a = self.folder()
        os.mkdir(os.path.join(dir_a, "mutool.exe"))
        file_b = self.folder({"mutool.exe": (b"MZ", 0o644)})
        answers = [(["mutool", "-v"], _WIN_LAUNCH),
                   (_sh("mutool"), _names(_UBU, "/usr/bin/mutool")),
                   (_dd(_UBU, "/usr/bin/mutool", "-v"), _OK)]
        with self.subTest("[A, B]"), \
                self.faked("win32", answers, [dir_a, file_b]):
            self.assertEqual(renderer.spawn_sees("mutool"),
                             os.path.join(file_b, "mutool.exe"))
            found = renderer.resolve({"distro": None, "own": {}, "maps": {}})
            own = renderer._verdict(found.verdicts[0])
            self.assertEqual(own, ("Windows", "mutool", "unstartable",
                                   _WIN_DENIED, "", _WIN_DENIED, "start"))
            self.assertEqual(renderer.verdict_phrase(own, "Windows"),
                             "PdfPane could not start the Windows mutool "
                             "(%s)" % _WIN_DENIED)
        with self.subTest("[A]"), self.faked("win32", answers, [dir_a]):
            self.assertIsNone(renderer.spawn_sees("mutool"))
            found = renderer.resolve({"distro": None, "own": {}, "maps": {}})
            own = renderer._verdict(found.verdicts[0])
            self.assertEqual(own, ("Windows", "mutool", "absent", "", "", "",
                                   ""))
            self.assertEqual(renderer.verdict_phrase(own, "Windows"),
                             "no mutool on the PATH Sublime started with")

    @contextlib.contextmanager
    def linux_path(self, *folders):
        """Linux, the PATH as `folders` alone and no candidate folders: the
        host's own tools are never reached."""
        with on_platform("linux"), \
                mock.patch.dict(os.environ,
                                {"PATH": os.pathsep.join(folders)}), \
                mock.patch.dict(renderer._CANDIDATE_DIRS, {"linux": []}), \
                contextlib.redirect_stdout(io.StringIO()):
            yield

    def poppler_files(self):
        return {name: ((_FAKE_POPPLER % name).encode(), 0o755)
                for name in ("pdftoppm", "pdfinfo", "pdftotext")}

    B_LINUX = (
        "a.pdf opened view only, with Poppler. PdfPane could not start mutool "
        "(PermissionError: [Errno 13] Permission denied: 'mutool').\n\n"
        "Without mutool PdfPane cannot do searching, links, annotations, the "
        "outline, the scheme, readable and invert appearances, SyncTeX, and "
        "cannot make or save marks.\n\nFix what keeps mutool from starting, "
        "then restart Sublime. To choose a mutool PdfPane did not find: "
        "PdfPane: Choose the tools….")

    def test_u_linux_a_and_u_trouble(self):
        """U-linux arm a, real spawns: a mode-644 mutool alone on the PATH,
        a Poppler that answers: unstartable, box b's text and bar, noted.
        U-trouble, the same run's trouble list: the entry's kind, its line
        with the prefix once, tool_trouble's short form; control: a timeout
        instead is "own_failed" (xplat-fix part 2: a native search's). Reverts: the branch removed; _gather passing
        native=False (U-trouble red); the tool unnamed."""
        files = self.poppler_files()
        files["mutool"] = (b"#!/bin/sh\necho 'mutool version 1.0' >&2\n",
                           0o644)
        path = self.folder(files)
        with self.linux_path(path):
            found = renderer.resolve({"distro": None, "own": {}})
            denied = "PermissionError: [Errno 13] Permission denied: 'mutool'"
            self.assertEqual(renderer._verdict(found.verdicts[0]), (
                "Linux", "mutool", "unstartable", denied, "", denied,
                "start"))
            notice = renderer.tool_notice("Linux", found.backend,
                                          found.verdicts)
            self.assertEqual((notice.kind, notice.noted), ("b", True))
            self.assertEqual(notice.box("a.pdf"), self.B_LINUX)
            self.assertEqual(notice.bar("a.pdf"), (
                "a.pdf: view only (Poppler) -- mutool could not be started"))
            mutool = [e for e in found.trouble if e[0] == "mutool"]
            self.assertEqual([e[renderer.ENTRY_KIND] for e in mutool],
                             ["unstartable"])
            self.assertEqual(mutool[0][renderer.ENTRY_LINE],
                             "PdfPane: could not start mutool (%s)." % denied)
            self.assertEqual(renderer.tool_trouble(mutool),
                             "mutool could not be started")
        with self.linux_path(self.folder()), \
                mock.patch.object(renderer, "run_raw",
                                  _Answers([(["mutool", "-v"], _TIMEOUT)])):
            found = renderer.resolve({"distro": None, "own": {}})
        self.assertEqual([e[renderer.ENTRY_KIND] for e in found.trouble
                          if e[0] == "mutool"], ["own_failed"])

    def test_u_linux_a2_once_per_launch_error(self):
        """U-linux arm a2 (attack-d0 6): two real runs give equal note keys,
        so a landing after a restart, the note kept, shows no box; an ELF
        with a bad header (ENOEXEC) is another launch text, another key:
        one box. The note's rule is box_said's: a key shown once is never
        shown again. Revert: the launch text out of the key (the ENOEXEC
        arm red)."""
        files = self.poppler_files()
        files["mutool"] = (b"#!/bin/sh\n", 0o644)
        path = self.folder(files)

        def key():
            found = renderer.resolve({"distro": None, "own": {}})
            notice = renderer.tool_notice("Linux", found.backend,
                                          found.verdicts)
            return json.dumps(notice.key), found.verdicts[0]
        with self.linux_path(path):
            first, _ = key()
            noted = {first}
            second, _ = key()
            self.assertEqual(second, first)
            self.assertIn(second, noted)            # after a restart: no box
            with open(os.path.join(path, "mutool"), "wb") as f:
                f.write(b"\x7fELF\x02\x01\x01" + b"\0" * 9 + b"\x02\x00")
            os.chmod(os.path.join(path, "mutool"), 0o755)
            third, verdict = key()
        self.assertEqual(verdict[2:4], (
            "unstartable", "OSError: [Errno 8] Exec format error: 'mutool'"))
        self.assertNotIn(third, noted)              # one box

    def test_u_linux_b_an_unreadable_path_folder_is_no_tool(self):
        """U-linux arm b (attack-d0 1): a mode-000 folder first on the
        PATH, no mutool anywhere: the bare name's launch error has the very
        text of a mode-644 mutool, but the walk sees no file -- absent, the
        absent box, a note keyed "absent". Root enters any folder, so the
        row skips there. Revert: the walk dropped (every launch error
        counts: unstartable)."""
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("root enters a mode-000 folder")
        locked = self.folder()
        os.chmod(locked, 0)
        self.addCleanup(os.chmod, locked, 0o755)
        poppler = self.folder(self.poppler_files())
        with self.linux_path(locked, poppler):
            found = renderer.resolve({"distro": None, "own": {}})
            self.assertEqual(found.verdicts[0][:3], ("Linux", "mutool",
                                                     "absent"))
            notice = renderer.tool_notice("Linux", found.backend,
                                          found.verdicts)
            self.assertEqual(notice.box("a.pdf").split("\n\n")[0], (
                "a.pdf opened view only, with Poppler. No mutool on the PATH "
                "Sublime started with."))
            self.assertTrue(notice.box("a.pdf").endswith(
                "\n\nInstall mutool (see PdfPane's README), then restart "
                "Sublime. To choose a mutool PdfPane did not find: PdfPane: "
                "Choose the tools…."))
            self.assertEqual(notice.key[4:], [["Linux", "absent", "", ""]])

    def test_u_linux_c_a_missing_interpreter(self):
        """U-linux arm c (the review of 172929e, F1), real spawns: an
        executable mutool on the PATH whose #! names a missing program
        raises FileNotFoundError like a missing file -- but the walk sees
        the file, so it is unstartable with that launch text, never "no
        mutool ... Install mutool"; a mutool not there at all stays absent.
        Revert: FileNotFoundError always "not there" (arm c absent)."""
        files = self.poppler_files()
        files["mutool"] = (b"#!/nonexistent/interpreter\n", 0o755)
        path = self.folder(files)
        with self.linux_path(path):
            found = renderer.resolve({"distro": None, "own": {}})
            own = renderer._verdict(found.verdicts[0])
            missing = ("FileNotFoundError: [Errno 2] No such file or "
                       "directory: 'mutool'")
            # N2's hint in the words (xplat-fix part 2, F.2), never in the
            # key's value.
            self.assertEqual(own, ("Linux", "mutool", "unstartable",
                                   missing + _HINT, "", missing, "start"))
            notice = renderer.tool_notice("Linux", found.backend,
                                          found.verdicts)
            self.assertIn("PdfPane could not start mutool (%s%s)"
                          % (missing, _HINT), notice.box("a.pdf"))
            self.assertNotIn("Install mutool", notice.box("a.pdf"))
        with self.linux_path(self.folder(self.poppler_files())):
            found = renderer.resolve({"distro": None, "own": {}})
        self.assertEqual(found.verdicts[0][:3], ("Linux", "mutool", "absent"))

    def test_u_linux_d_a_candidate_with_a_missing_interpreter(self):
        """U-linux arm d (the review of 172929e, the candidate-folder twin
        of arm c), real files and spawns: the PATH holds no mutool, a
        candidate folder holds an executable mutool whose #! names a
        missing program -- isfile saw it, its probe raises
        FileNotFoundError: unstartable, the launch text naming its path,
        never "no mutool ... Install mutool". Revert: the candidate's
        FileNotFoundError not reported (absent)."""
        candidate = self.folder({"mutool": (b"#!/nonexistent/interpreter\n",
                                            0o755)})
        path = self.folder(self.poppler_files())
        exe = os.path.join(candidate, "mutool")
        with self.linux_path(path), mock.patch.dict(
                renderer._CANDIDATE_DIRS, {"linux": [candidate]}):
            found = renderer.resolve({"distro": None, "own": {}})
            own = renderer._verdict(found.verdicts[0])
            missing = ("FileNotFoundError: [Errno 2] No such file or "
                       "directory: %r" % exe)
            self.assertEqual(own, ("Linux", "mutool", "unstartable",
                                   missing + _HINT, "", missing, "start"))
            box = renderer.tool_notice("Linux", found.backend,
                                       found.verdicts).box("a.pdf")
            self.assertIn("PdfPane could not start mutool (%s%s)"
                          % (missing, _HINT), box)
            self.assertNotIn("Install mutool", box)

    def test_u_mixed(self):
        """U-mixed (attack-d0 8): the bare name's launch error, then a
        candidate whose -v times out: failed, its words the timeout's (the
        cause a restart can help), b' and "Restart Sublime to ask again".
        Revert: FAILED's words from failures[0] (the launch error)."""
        on_path = self.folder({"mutool": (b"#!/bin/sh\n", 0o644)})
        candidate = self.folder({"mutool": (b"#!/bin/sh\n", 0o755)})
        answers = [(["mutool", "-v"], (
            None, b"", b"", "could not be started: PermissionError: [Errno 13] "
            "Permission denied: 'mutool'")),
            ([os.path.join(candidate, "mutool"), "-v"], _TIMEOUT)]
        answers += [([name, "-v"], answer)
                    for name, answer in _POPPLER_OK.items()]
        with self.faked("linux", answers), \
                mock.patch.dict(os.environ, {"PATH": on_path}), \
                mock.patch.dict(renderer._CANDIDATE_DIRS,
                                {"linux": [candidate]}):
            found = renderer.resolve({"distro": None, "own": {}})
            own = renderer._verdict(found.verdicts[0])
            self.assertEqual(own[:4], (
                "Linux", "mutool", "failed",
                "PdfPane stopped its probe of mutool after 20 s"))
            notice = renderer.tool_notice("Linux", found.backend,
                                          found.verdicts)
            self.assertEqual((notice.kind, notice.noted), ("b′", False))
            self.assertEqual(notice.box("a.pdf"), (
                "a.pdf opened view only, with Poppler, for now. PdfPane "
                "stopped its probe of mutool after 20 s. Restart Sublime to "
                "ask again.\n\nTo choose a mutool PdfPane did not find: "
                "PdfPane: Choose the tools…."))

    def test_u_cross(self):
        """U-cross (attack-d0 4): a PDF inside Debian-T, its mutool absent;
        the Windows cross step -- a native search too -- meets a launch
        error the walk sees: unstartable, so arm a's box b for Debian-T
        carries the Windows phrase and remedy, and the clause (the mutool
        entries' short form, viewer's mutool_why) names the Windows mutool.
        Arm b: Debian-T's Poppler absent too, so Windows' Poppler is asked
        (unstartable sets no cross_failed). Reverts: the branch removed;
        the short form apart from _cannot_start (bare "mutool"); cross_failed
        set on UNSTARTABLE (arm b red)."""
        seen = self.folder({"mutool.exe": (b"MZ", 0o644)})
        plan = {"distro": _DEB, "own": {}, "cross": {}}
        mutool = [(_dd(_DEB, "mutool", "-v"), wsl_absent("mutool")),
                  (["mutool", "-v"], _WIN_LAUNCH)]
        poppler = [(_dd(_DEB, name, "-v"), answer)
                   for name, answer in _POPPLER_OK.items()]
        with self.faked("win32", mutool + poppler, [seen]):
            found = renderer.resolve(plan)
            self.assertEqual([renderer._verdict(v)[:3]
                              for v in found.verdicts], [
                (_DEB, "mutool", "absent"),
                ("Windows", "mutool", "unstartable"),
                (_DEB, "pdftoppm", "found")])
            notice = renderer.tool_notice(_DEB, found.backend, found.verdicts)
            self.assertEqual(notice.kind, "b")
            box = notice.box("a.pdf")
            self.assertIn("PdfPane could not start the Windows mutool (%s)"
                          % _WIN_DENIED, box)
            self.assertIn("Fix what keeps the Windows mutool from starting, "
                          "then restart Sublime.", box)
            self.assertEqual(renderer.tool_trouble(
                [e for e in found.trouble if e[0] == "mutool"]),
                "the Windows mutool could not be started")
        absent = [(_dd(_DEB, name, "-v"), wsl_absent(name))
                  for name in ("pdftoppm", "pdfinfo", "pdftotext")]
        with self.faked("win32", mutool + absent, [seen]) as runs:
            found = renderer.resolve(plan)
        self.assertIn(["pdftoppm", "-v"], runs)

    def test_xp_pn_an_unstartable_poppler_sibling(self):
        """XP-PN's unstartable arm (attack-d0 7): pdftoppm answers (after its
        bare name timed out) and a mode-644 pdfinfo is on the PATH: decided
        over pdfinfo's own reasons, unstartable, named by it -- `about`
        "pdfinfo". Revert: deciding over the whole report (the timeout
        makes it failed)."""
        on_path = self.folder({"pdfinfo": (b"#!/bin/sh\n", 0o644)})
        candidate = self.folder({"pdftoppm": (b"#!/bin/sh\n", 0o755)})
        denied = ("PermissionError: [Errno 13] Permission denied: "
                  "'pdfinfo'")
        answers = [(["pdftoppm", "-v"], _TIMEOUT),
                   ([os.path.join(candidate, "pdftoppm"), "-v"],
                    _POPPLER_OK["pdftoppm"]),
                   (["pdfinfo", "-v"], (None, b"", b"",
                                        "could not be started: " + denied))]
        with self.faked("linux", answers), \
                mock.patch.dict(os.environ, {"PATH": on_path}), \
                mock.patch.dict(renderer._CANDIDATE_DIRS,
                                {"linux": [candidate]}):
            found = renderer.resolve({"distro": None, "own": {}})
            poppler = renderer._verdict(found.verdicts[1])
            self.assertEqual(poppler, ("Linux", "pdftoppm", "unstartable",
                                       denied, "pdfinfo", denied, "start"))
            self.assertEqual(renderer.verdict_phrase(poppler, "Linux"),
                             "PdfPane could not start pdfinfo (%s)" % denied)


#: xplat-fix part 2, section F: a native tool's fake scripts (LC_ALL=C).
_MUTOOL_OK = ('#!/bin/sh\nif [ "$1" = -v ]; then echo "mutool version 1.24.0" '
              '>&2; exit 0; fi\necho ok\n')
_SLEEPER = "#!/bin/sh\nexec /bin/sleep 2\n"
_KILLED = "#!/bin/sh\nkill -KILL $$\n"
_POPPLER_SCRIPT = '#!/bin/sh\necho "%s version 24.02.0" >&2\n'
#: The compiler F-x7 builds its ELF with, found before a row's PATH is
#: a temp folder.
_GCC = shutil.which("gcc")
_GCC_ENV = dict(os.environ)
#: N2's hint, as the texts say it (F.2).
_HINT = ("; the file is there, but its #! interpreter or loader may be "
         "missing, or its #! line may end in a carriage return")


#: F.10's rows (F-nt...): WSL's default distribution has mutool, and the
#: words of W2's missing-DLL status.
_NT_D = [(_sh("mutool"), _names(_UBU, "/usr/bin/mutool")),
         (_dd(_UBU, "/usr/bin/mutool", "-v"), _OK)]
_NT_DLL = ("ended with status 0xC0000135, a missing DLL, before it "
           "answered")


class TestNativeFailed(unittest.TestCase):
    """Section F of xplat-fix part 2: what failed at the native place, with
    real spawns on this Linux host under linux. A kill, exit 126/127 off
    Windows and a version printed then a kill are permanent, stage "run"
    -- "PdfPane could not use mutool (it ended by SIGKILL before it
    answered)", box b noted (option A); a timeout is retryable, its words
    naming the tool; a search names no file. Every spawn runs with
    LC_ALL=C; the PATH Sublime started with is a temp folder whose path has
    a space; the candidate folders are the rows' (_candidate_dirs), the
    host's /usr/bin/mutool never reached; PROBE_TIMEOUT 0.5.

    On Windows (F.10) a native exit status 0xC0000000–0xFFFFFFFF with bit
    28 clear (an NTSTATUS error) is permanent too, "it ended with status
    0x… before it answered": rows F-nt, F-nt-names, F-nt-edges,
    F-nt-set, F-nt-ver, F-nt-tail, F-nt-b, F-nt-wsl, F-nt-pop and
    F-nt-norend, in a faked win32 world (_on), no spawn."""

    def setUp(self):
        self.path_dir = self.folder("pdfpane native failed ")
        # #! interpreters live where a path has no space (F-e6 tests one).
        self.interp_dir = self.folder("pdfpane-interp-")
        self.cands = []
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(on_platform("linux"))
        stack.enter_context(mock.patch.dict(os.environ, {
            "PATH": self.path_dir, "LC_ALL": "C"}))
        stack.enter_context(mock.patch.object(renderer, "PROBE_TIMEOUT",
                                              0.5))
        stack.enter_context(mock.patch.object(
            renderer, "_candidate_dirs", lambda platform_name, name:
            list(self.cands)))

    def folder(self, prefix):
        path = tempfile.mkdtemp(prefix=prefix)
        self.addCleanup(shutil.rmtree, path, True)
        return path

    def tool(self, folder, name, script, mode=0o755):
        path = os.path.join(folder, name)
        with open(path, "w", newline="") as f:
            f.write(script)
        os.chmod(path, mode)
        return path

    def poppler(self, folder=None):
        for name in ("pdftoppm", "pdfinfo", "pdftotext"):
            self.tool(folder or self.path_dir, name, _POPPLER_SCRIPT % name)

    def look(self, plan=None):
        """resolve() of this system's side: (resolution, console)."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            found = renderer.resolve(plan or {"distro": None, "own": {}})
        return found, out.getvalue()

    def own(self, found):
        return renderer._verdict(found.verdicts[0])

    def phrase(self, found):
        return renderer.verdict_phrase(self.own(found), "Linux")

    def counter(self, folder, name="mutool", then="exec /bin/sleep 2"):
        """A mutool that counts its runs in a file of its own."""
        count = os.path.join(self.interp_dir, "runs of %s" % name)
        self.tool(folder, name, '#!/bin/sh\necho x >> "%s"\n%s\n'
                  % (count, then))
        return count

    @staticmethod
    def runs(count):
        try:
            with open(count) as f:
                return len(f.read().split())
        except OSError:
            return 0

    def test_f_a_a_mode_644_mutool_on_the_path(self):
        """F-a: part 1's text, no path; the key's verdict fields part 1's."""
        self.tool(self.path_dir, "mutool", _MUTOOL_OK, 0o644)
        self.poppler()
        found, _ = self.look()
        launch = "PermissionError: [Errno 13] Permission denied: 'mutool'"
        self.assertEqual(self.own(found), ("Linux", "mutool", "unstartable",
                                           launch, "", launch, "start"))
        self.assertEqual(self.phrase(found),
                         "PdfPane could not start mutool (%s)" % launch)
        notice = renderer.tool_notice("Linux", found.backend,
                                      found.verdicts)
        self.assertEqual(notice.key[4:], [["Linux", "unstartable", "",
                                           launch]])

    def test_f_b_a_mode_644_mutool_in_a_candidate_folder(self):
        """F-b: Python's own launch text names the absolute argv."""
        cand = self.folder("pdfpane cand ")
        self.cands = [cand]
        self.tool(cand, "mutool", _MUTOOL_OK, 0o644)
        self.poppler()
        found, _ = self.look()
        self.assertEqual(self.phrase(found),
                         "PdfPane could not start mutool (PermissionError: "
                         "[Errno 13] Permission denied: %r)"
                         % os.path.join(cand, "mutool"))

    def test_f_c_a_hanging_mutool(self):
        """F-c: FAILED, the tool named, never a place or a path; b′ and its
        bar; the trouble line today's, kind "own_failed"; its short form.
        Three runs, never noted."""
        self.tool(self.path_dir, "mutool", _SLEEPER)
        self.poppler()
        for _ in range(3):
            found, _ = self.look()
            self.assertEqual(self.own(found)[2:], (
                "failed", "PdfPane stopped its probe of mutool after 0.5 s",
                "", "", ""))
            self.assertEqual(self.phrase(found),
                             "PdfPane stopped its probe of mutool after 0.5 s")
            notice = renderer.tool_notice("Linux", found.backend,
                                          found.verdicts)
            self.assertEqual((notice.kind, notice.noted), ("b′", False))
            self.assertEqual(notice.bar("a.pdf"),
                             "a.pdf: view only (Poppler) for now -- mutool "
                             "did not answer -- restart Sublime to ask again")
            self.assertEqual(found.trouble, [(
                "mutool", None, None, "PdfPane: mutool did not answer when "
                "PdfPane looked for it (PdfPane stopped its probe after "
                "0.5 s); it may be installed.", "own_failed")])
            self.assertEqual(renderer.tool_trouble(found.trouble),
                             "mutool did not answer")

    def test_f_same_perm_one_launch_text(self):
        """F-same-perm: a candidate folder twice (a link), its mutool mode
        644: probed once, one launch text (the one dedupe rule)."""
        a = self.folder("pdfpane same ")
        b = os.path.join(self.folder("pdfpane link "), "b")
        os.symlink(a, b)
        self.cands = [a, b]
        self.tool(a, "mutool", _MUTOOL_OK, 0o644)
        report = []
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertIsNone(renderer.find_tool("mutool", report=report))
        self.assertEqual([getattr(r, "launch", None) for r in report],
                         ["PermissionError: [Errno 13] Permission denied: %r"
                          % os.path.join(a, "mutool")])

    def test_f_same_tmo_the_second_chance(self):
        """F-same-tmo: the same, its mutool a counting sleeper: probed
        twice -- a timeout keeps the second chance."""
        a = self.folder("pdfpane same ")
        b = os.path.join(self.folder("pdfpane link "), "b")
        os.symlink(a, b)
        self.cands = [a, b]
        count = self.counter(a)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertIsNone(renderer.find_tool("mutool", report=[]))
        self.assertEqual(self.runs(count), 2)

    def test_f_d_a_killed_mutool(self):
        """F-d: UNSTARTABLE, "could not use", its short form and remedy;
        the key's words without a tail; noted. Three runs, equal keys."""
        self.tool(self.path_dir, "mutool", _KILLED)
        self.poppler()
        keys = []
        for _ in range(3):
            found, _ = self.look()
            own = self.own(found)
            self.assertEqual(own, (
                "Linux", "mutool", "unstartable",
                "it ended by SIGKILL before it answered", "",
                "ended by SIGKILL before it answered", "run"))
            self.assertEqual(self.phrase(found),
                             "PdfPane could not use mutool (it ended by "
                             "SIGKILL before it answered)")
            self.assertEqual(renderer.verdict_short(own, "Linux"),
                             "mutool could not be used")
            self.assertEqual(renderer.verdict_remedy(own, "Linux"),
                             "Fix what keeps mutool from working, then "
                             "restart Sublime.")
            self.assertEqual(found.trouble, [(
                "mutool", None, None, "PdfPane: could not use mutool (it "
                "ended by SIGKILL before it answered).", "broken")])
            self.assertEqual(renderer.tool_trouble(found.trouble),
                             "mutool could not be used")
            notice = renderer.tool_notice("Linux", found.backend,
                                          found.verdicts)
            self.assertEqual((notice.kind, notice.noted), ("b", True))
            keys.append(notice.key)
        self.assertEqual(keys[0], keys[1])
        self.assertEqual(keys[1], keys[2])

    def test_f_d2_a_killed_set_path(self):
        """F-d2: the set path is wrong (ENTRY_WRONG), "which could not be
        used", its remedy; box b, noted."""
        path = self.tool(self.path_dir, "mutool", _KILLED)
        self.poppler()
        found, console = self.look({"distro": None, "own": {
            "mutool": renderer.ToolPath(path, "mutool_path")}})
        line = ("mutool_path is set to %r, which could not be used (it ended "
                "by SIGKILL before it answered). Fix or clear that setting "
                "(PdfPane: Choose the tools…); PdfPane will not fall back to "
                "a different mutool." % path)
        self.assertEqual(self.own(found)[2:4], ("entry wrong", line))
        self.assertIn("PdfPane: " + line, console)
        self.assertEqual(found.trouble[0][renderer.ENTRY_KIND], "broken")
        notice = renderer.tool_notice("Linux", found.backend, found.verdicts)
        self.assertEqual((notice.kind, notice.noted), ("b", True))

    def test_f_d3_a_version_then_a_kill(self):
        """F-d3: "it printed its version, then ended by SIGSEGV"."""
        self.tool(self.path_dir, "mutool", '#!/bin/sh\necho "mutool version '
                  '1.24.0" >&2\nkill -SEGV $$\n')
        self.poppler()
        found, _ = self.look()
        self.assertEqual(self.phrase(found),
                         "PdfPane could not use mutool (it printed its "
                         "version, then ended by SIGSEGV)")
        self.assertEqual(self.own(found)[5],
                         "printed its version, then ended by SIGSEGV")

    def test_f_d4_a_long_dyld_line(self):
        """F-d4: a 130-character line, the library last, then SIGABRT: the
        phrase holds the whole line; the key has no tail."""
        line = ("dyld[4242]: Library not loaded: /opt/homebrew/opt/jbig2/"
                "lib/libjbig2dec.dylib, referenced from mutool, reason: "
                "libjbig2dec.0.dylib")
        self.assertEqual(len(line), 130)
        self.tool(self.path_dir, "mutool", "#!/bin/sh\necho '%s' >&2\n"
                  "kill -ABRT $$\n" % line)
        self.poppler()
        found, _ = self.look()
        self.assertEqual(self.phrase(found),
                         "PdfPane could not use mutool (it ended by SIGABRT "
                         "before it answered: %s)" % line)
        self.assertEqual(self.own(found)[5],
                         "ended by SIGABRT before it answered")

    def test_f_e_a_missing_interpreter(self):
        """F-e, F-e2, F-e6: an executable whose #! names a missing
        interpreter -- a plain missing one, a CR after /bin/sh, and one in
        a folder whose path has a space (the kernel reads up to it): N2's
        hint in full; the key without it."""
        spaced = self.folder("pdfpane spaced interp ")
        launch = "FileNotFoundError: [Errno 2] No such file or directory: " \
            "'mutool'"
        # The kernel reads the #! token up to the space: prove that it
        # names nothing (the instrument could see absence).
        self.assertFalse(os.path.exists(spaced.split(" ")[0]))
        for script in ("#!/nonexistent/sh\n", "#!/bin/sh\r\necho x\r\n",
                       "#!%s/python\n" % spaced):
            with self.subTest(script=script):
                self.tool(self.path_dir, "mutool", script)
                self.poppler()
                found, _ = self.look()
                self.assertEqual(self.phrase(found),
                                 "PdfPane could not start mutool (%s%s)"
                                 % (launch, _HINT))
                self.assertEqual(self.own(found)[5], launch)
                self.assertEqual(found.trouble[0][3],
                                 "PdfPane: could not start mutool (%s%s)."
                                 % (launch, _HINT))

    def test_f_e_win_no_hint_on_windows(self):
        """F-e-win: win32, a FileNotFoundError, the walk seeing
        mutool.exe: no hint."""
        launch = "FileNotFoundError: [WinError 2] The system cannot find " \
            "the file specified"
        with _on("win32", [(["mutool", "-v"], (
                None, b"", b"", "could not be started: " + launch))]) as \
                (runs, lines, asked), \
                mock.patch.object(renderer, "spawn_sees",
                                  lambda exe: "C:\\x\\mutool.exe"):
            found = renderer.resolve({"distro": None, "own": {},
                                      "maps": {}})
            phrase = renderer.verdict_phrase(found.verdicts[0], "Windows")
        self.assertEqual(phrase, "PdfPane could not start the Windows mutool "
                                 "(%s)" % launch)

    def test_f_x_exit_127_and_126(self):
        """F-x, F-x1, F-x4, F-x5, F-x6: a tool that started and exited 127
        or 126 off Windows is "could not use", the tail its cause line --
        the first stderr line that is not the version, escaped."""
        rows = (
            ("#!/usr/bin/env nonexistent-xyz\n",
             "it exited with code 127: /usr/bin/env: 'nonexistent-xyz': No "
             "such file or directory", "exited with code 127"),
            ("#!/bin/sh\nnonexistent_cmd_xyz\n",
             "it exited with code 127: %s: 2: nonexistent_cmd_xyz: not found"
             % os.path.join(self.path_dir, "mutool"), "exited with code 127"),
            # A pyenv-like shim: the cause is its first line.
            ("#!/bin/sh\necho 'pyenv: mutool: command not found' >&2\n"
             "echo >&2\necho \"The 'mutool' command exists in these Python "
             "versions:\" >&2\necho '  3.11.4' >&2\necho >&2\necho \"Note: "
             "See 'pyenv help global' for tips.\" >&2\nexit 127\n",
             "it exited with code 127: pyenv: mutool: command not found",
             "exited with code 127"),
            # A version line, then a missing command: the cause follows it.
            ("#!/bin/sh\necho 'mutool version 1.24.0' >&2\n"
             "nonexistent_cmd_xyz\n",
             "it exited with code 127: %s: 3: nonexistent_cmd_xyz: not found"
             % os.path.join(self.path_dir, "mutool"), "exited with code 127"),
            # A CRLF env wrapper: env's own line shows the \r.
            ("#!/usr/bin/env sh\r\necho x\r\n",
             "it exited with code 127: /usr/bin/env: 'sh\\r': No such file "
             "or directory", "exited with code 127"),
            # An asdf-like shim exiting 126.
            ("#!/bin/sh\necho 'No version is set for command mutool' >&2\n"
             "exit 126\n",
             "it exited with code 126: No version is set for command mutool",
             "exited with code 126"),
            # bash prints a raw CR in mid-line: escaped.
            ("#!/bin/bash \r\necho x\r\n",
             "it exited with code 127: /bin/bash: \\r: No such file or "
             "directory", "exited with code 127"))
        for script, words, key in rows:
            with self.subTest(script=script[:30]):
                self.tool(self.path_dir, "mutool", script)
                self.poppler()
                found, _ = self.look()
                self.assertEqual(self.own(found)[2:], (
                    "unstartable", words, "", key, "run"))
                self.assertEqual(self.phrase(found),
                                 "PdfPane could not use mutool (%s)" % words)

    @unittest.skipUnless(_GCC, "F-x7 needs gcc")
    def test_f_x7_a_shared_library_removed(self):
        """F-x7: an ELF linked to a .so the row removes: rc 127, the
        library's name in the phrase."""
        build = self.folder("pdfpane-elf-")
        lib = os.path.join(build, "libpdfpanegone.so")
        with open(os.path.join(build, "lib.c"), "w") as f:
            f.write("int pdfpane_gone(void) { return 0; }\n")
        with open(os.path.join(build, "main.c"), "w") as f:
            f.write("int pdfpane_gone(void);\nint main(void) "
                    "{ return pdfpane_gone(); }\n")
        exe = os.path.join(self.path_dir, "mutool")
        subprocess.run([_GCC, "-shared", "-fPIC", "-o", lib,
                        os.path.join(build, "lib.c")], check=True,
                       env=_GCC_ENV)
        subprocess.run([_GCC, "-o", exe, os.path.join(build, "main.c"),
                        "-L" + build, "-lpdfpanegone", "-Wl,-rpath," + build],
                       check=True, env=_GCC_ENV)
        os.unlink(lib)
        self.poppler()
        found, _ = self.look()
        self.assertEqual(self.own(found)[5], "exited with code 127")
        self.assertIn("libpdfpanegone.so: cannot open shared object file",
                      self.phrase(found))

    def test_f_x2_any_other_exit_is_not_this_tool(self):
        """F-x2: a script that exits 2: ABSENT, as today."""
        self.tool(self.path_dir, "mutool", "#!/bin/sh\nexit 2\n")
        self.poppler()
        found, _ = self.look()
        self.assertEqual(self.own(found)[2], "absent")

    def test_f_x3_exit_127_as_a_set_path(self):
        """F-x3: F-x as mutool_path: ENTRY_WRONG, "which could not be
        used"."""
        path = self.tool(self.path_dir, "mutool",
                         "#!/usr/bin/env nonexistent-xyz\n")
        self.poppler()
        found, _ = self.look({"distro": None, "own": {
            "mutool": renderer.ToolPath(path, "mutool_path")}})
        self.assertEqual(self.own(found)[2], "entry wrong")
        self.assertTrue(self.own(found)[3].startswith(
            "mutool_path is set to %r, which could not be used (it exited "
            "with code 127: /usr/bin/env: 'nonexistent-xyz': No such file or "
            "directory). Fix or clear" % path), self.own(found)[3])

    def test_f_mixstage_the_first_permanent_failure(self):
        """F-mixstage: [the bare name killed; a 644 file in a candidate
        folder], and the reverse: the first permanent failure's words."""
        cand = self.folder("pdfpane cand ")
        self.cands = [cand]
        self.poppler()
        self.tool(self.path_dir, "mutool", _KILLED)
        self.tool(cand, "mutool", _MUTOOL_OK, 0o644)
        found, _ = self.look()
        self.assertEqual(self.phrase(found), "PdfPane could not use mutool "
                         "(it ended by SIGKILL before it answered)")
        self.tool(self.path_dir, "mutool", _MUTOOL_OK, 0o644)
        self.tool(cand, "mutool", _KILLED)
        found, _ = self.look()
        self.assertEqual(self.phrase(found), "PdfPane could not start mutool "
                         "(PermissionError: [Errno 13] Permission denied: "
                         "'mutool')")

    def test_f_js_a_check_that_did_not_complete(self):
        """F-js: a found mutool whose JavaScript check returns rc -1:
        FAILED, "PdfPane's JavaScript check of mutool failed to complete
        (...)", no path, ever; stage "js"."""
        self.tool(self.path_dir, "mutool", _MUTOOL_OK)
        self.poppler()
        with mock.patch.object(renderer.MuPdfBackend, "_run_js",
                               lambda *a, **k: (-1, "", "TIMED OUT after "
                                                "20s")):
            found, _ = self.look()
        own = self.own(found)
        self.assertEqual(own[2:], ("failed", "TIMED OUT after 20s", "", "",
                                   "js"))
        self.assertEqual(self.phrase(found), "PdfPane's JavaScript check of "
                         "mutool failed to complete (TIMED OUT after 20s)")
        self.assertEqual(renderer.verdict_short(own, "Linux"),
                         "mutool did not answer")

    def test_f_js_x_a_wsl_place_s_check_is_unchanged(self):
        """F-js-x: win32, a PDF inside X whose mutool's check did not
        complete: X's FAILED byte for byte as before (W-8: the new template
        is the native place's only)."""
        answers = [(_dd(_DEB, "mutool", "-v"), _OK)]
        with _on("win32", answers) as (runs, lines, asked), \
                mock.patch.object(renderer.MuPdfBackend, "_run_js",
                                  lambda *a, **k: (-1, "", "TIMED OUT after "
                                                   "20s")):
            found = renderer.resolve({"distro": _DEB, "own": {},
                                      "cross": {}})
            own = renderer._verdict(found.verdicts[0])
            phrase = renderer.verdict_phrase(own, _DEB)
        words = ("ignoring a mutool that failed its JavaScript check: TIMED "
                 "OUT after 20s")
        self.assertEqual(own, (_DEB, "mutool", "failed", words, "", "", ""))
        self.assertEqual(phrase, "%s could not be asked: %s" % (_DEB, words))

    def test_f_own_a_found_tool_s_failure_decides_nothing(self):
        """F-own: a bare pdftoppm times out, the candidate's is found,
        pdfinfo is missing: ABSENT, naming pdfinfo."""
        cand = self.folder("pdfpane cand ")
        self.cands = [cand]
        self.tool(self.path_dir, "pdftoppm", _SLEEPER)
        self.tool(cand, "pdftoppm", _POPPLER_SCRIPT % "pdftoppm")
        found, _ = self.look({"distro": None, "own": {},
                              "preference": "poppler"})
        self.assertEqual(renderer._verdict(found.verdicts[0])[2:5],
                         ("absent", "", "pdfinfo"))

    def test_f_wslsaid_a_native_probe_answering_utf16(self):
        """F-wslsaid: a native probe whose stdout is UTF-16 (a shim that
        forwards to wsl.exe): FAILED with reason_words, as today."""
        said = "Es gibt keine Distribution.".encode("utf-16-le")
        with _on("linux", [(["mutool", "-v"], (1, said, b"", None))]) as \
                (runs, lines, asked), \
                mock.patch.object(renderer, "_candidate_dirs",
                                  lambda p, n: []):
            found = renderer.resolve({"distro": None, "own": {}})
        own = renderer._verdict(found.verdicts[0])
        self.assertEqual(own[2:4], ("failed", "Es gibt keine Distribution"))
        self.assertEqual(renderer.verdict_phrase(own, "Linux"),
                         "Linux could not be asked: Es gibt keine "
                         "Distribution")

    def test_f_sig_signal_names(self):
        self.assertEqual(renderer._signal_name(9), "SIGKILL")
        self.assertEqual(renderer._signal_name(6), "SIGABRT")
        self.assertEqual(renderer._signal_name(999), "signal 999")

    def test_f_x_win_127_on_windows_is_not_this_tool(self):
        """F-x-win: win32, a native 127: ABSENT, as today."""
        with _on("win32", [(["mutool", "-v"], (127, b"", b"x", None))]) as \
                (runs, lines, asked):
            found = renderer.resolve({"distro": None, "own": {},
                                      "maps": {}})
        self.assertEqual(renderer._verdict(found.verdicts[0])[2], "absent")

    def test_f_x_wsl_127_through_wsl_exe(self):
        """F-x-wsl: win32; D's wsl.exe probe exits 127 with a guest stderr:
        today's verdict, byte for byte."""
        answers = [(_sh("mutool"), _names(_UBU, "/usr/bin/mutool")),
                   (_dd(_UBU, "/usr/bin/mutool", "-v"),
                    (127, b"", b"/usr/bin/env: 'x': No such file", None))]
        with _on("win32", answers) as (runs, lines, asked):
            found = renderer.resolve({"distro": None, "own": {},
                                      "maps": {}})
        self.assertEqual(renderer._verdict(found.verdicts[1]),
                         (_UBU, "mutool", "absent", "", "", "", ""))
        # A negative rc through wsl.exe is never read as a native kill.
        answers[1] = (_dd(_UBU, "/usr/bin/mutool", "-v"),
                      (-9, b"", b"", None))
        with _on("win32", answers) as (runs, lines, asked):
            found = renderer.resolve({"distro": None, "own": {},
                                      "maps": {}})
        self.assertEqual(renderer._verdict(found.verdicts[1]),
                         (_UBU, "mutool", "failed", "exited with code -9",
                          "", "", ""))

    # ---- F.10: a native Windows exit status is "could not use" (step (e))

    def nt(self, answers, plan=None):
        """F.10's world: win32, run_raw answering `answers`, mutool's
        JavaScript check passing (as F-win): what resolve() says, each
        surface read inside the world."""
        with _on("win32", answers) as (runs, lines, asked), \
                mock.patch.object(renderer.MuPdfBackend, "_run_js",
                                  lambda *a, **k: (0, "ok\n", "")):
            found = renderer.resolve(plan or {"distro": None, "own": {},
                                              "maps": {}})
            own = renderer._verdict(found.verdicts[0])
            notice = renderer.tool_notice("Windows", found.backend,
                                          found.verdicts)
            return dict(
                found=found, own=own,
                phrase=renderer.verdict_phrase(own, "Windows"),
                short=renderer.verdict_short(own, "Windows"),
                remedy=renderer.verdict_remedy(own, "Windows"),
                trouble=renderer.tool_trouble(found.trouble),
                entries=[tuple(e) for e in found.trouble],
                kinds=[e[renderer.ENTRY_KIND] for e in found.trouble],
                notice=notice, box=notice and notice.box("a.pdf"),
                bar=notice and notice.bar("a.pdf"),
                key=notice and getattr(notice, "key", None),
                console=lines.getvalue())

    def test_f_nt_a_windows_status_is_could_not_use(self):
        """F-nt (F.10): win32, the native mutool's -v ends 0xC0000135 (a
        missing DLL, W2): UNSTARTABLE stage "run", "could not use", never
        "Install mutool for Windows"; a2 noted, its key the status words;
        three runs, equal keys. The raw Reason's fields: `status`, no
        `killed` or `exited`, permanent. Reverts: F.10's branch removed;
        `status` not in _permanent; the status stored in `killed` or
        `exited`; the name table dropped."""
        keys = []
        for _ in range(3):
            got = self.nt([(["mutool", "-v"], (0xC0000135, b"", b"", None))]
                          + _NT_D)
            self.assertEqual(got["own"], (
                "Windows", "mutool", "unstartable", "it " + _NT_DLL, "",
                _NT_DLL, "run"))
            self.assertEqual(got["phrase"], "PdfPane could not use the "
                             "Windows mutool (it %s)" % _NT_DLL)
            self.assertEqual(got["short"],
                             "the Windows mutool could not be used")
            self.assertEqual(got["remedy"], "Fix what keeps the Windows "
                             "mutool from working, then restart Sublime.")
            self.assertEqual(got["kinds"], ["broken"])
            self.assertEqual(got["entries"], [(
                "mutool", None, None, "PdfPane: could not use the Windows "
                "mutool (it %s)." % _NT_DLL, "broken")])
            self.assertEqual(got["trouble"],
                             "the Windows mutool could not be used")
            notice = got["notice"]
            self.assertEqual((notice.kind, notice.noted), ("a2", True))
            self.assertTrue(got["box"].startswith(
                "a.pdf is on Windows. PdfPane could not use the Windows "
                "mutool (it %s), so PdfPane opened the PDF with Ubuntu-T's "
                "mutool (1.23.10), WSL's default distribution.\n\n"
                % _NT_DLL), got["box"])
            self.assertTrue(got["box"].endswith(
                "\n\nFix what keeps the Windows mutool from working, then "
                "restart Sublime. To choose another mutool: PdfPane: Choose "
                "the tools\u2026."), got["box"])
            self.assertNotIn("Install mutool for Windows", got["box"])
            self.assertEqual(got["bar"], (
                "a.pdf: Ubuntu-T's mutool (the Windows mutool could not be "
                "used; slower saves of large PDFs)"))
            self.assertEqual(got["key"][4],
                             ["Windows", "unstartable", "", _NT_DLL])
            keys.append(got["key"])
        self.assertEqual(keys[0], keys[1])
        self.assertEqual(keys[1], keys[2])
        with on_platform("win32"):      # only Windows produces a status
            reason = renderer._probe_failure(0xC0000135, b"", b"", None, 20,
                                             name="mutool", native=True)
        self.assertEqual(reason.stage, "run")
        self.assertEqual(reason.status, 0xC0000135)
        self.assertIsNone(reason.killed)
        self.assertIsNone(reason.exited)
        self.assertTrue(renderer._permanent(reason))

    def test_f_nt_names_the_status_words(self):
        """F-nt-names: the hex as 0x and eight upper-case digits; W2's three
        statuses named, every other one bare (0xC000007B too). Reverts: the
        name table dropped; 0xC000007B named; the hex not 0x%08X."""
        for rc, words in (
                (0xC0000135, "ended with status 0xC0000135, a missing DLL, "
                             "before it answered"),
                (0xC0000005, "ended with status 0xC0000005, a crash, before "
                             "it answered"),
                (0xC0000409, "ended with status 0xC0000409, a crash, before "
                             "it answered"),
                (0xC000007B, "ended with status 0xC000007B before it "
                             "answered"),
                (0xC0000017, "ended with status 0xC0000017 before it "
                             "answered")):
            with self.subTest("0x%08X" % rc):
                own = self.nt([(["mutool", "-v"], (rc, b"", b"", None))]
                              + _NT_D)["own"]
                self.assertEqual((own[3], own[5]), ("it " + words, words))

    def test_f_nt_edges_the_ntstatus_error_range(self):
        """F-nt-edges: 0xC0000000 <= rc <= 0xFFFFFFFF with bit 28 clear is a
        status (0xC0000000 and 0xE0434352, shown bare); bit 28 set (a
        program's own exit(-n): 0xFFFFFFFE, 0xD0000000, 0xFFFFFFFF), a
        warning (0x80000003), 0xBFFFFFFF and rc 1 (taskkill /F, X-WIN-KILL)
        stay "not this tool": absent. Reverts: bit 28 not tested; the lower
        bound 0x80000000; only top digit C; the hex not 0x%08X."""
        for rc in (0xC0000000, 0xE0434352):
            with self.subTest("0x%08X" % rc):
                own = self.nt([(["mutool", "-v"], (rc, b"", b"", None))]
                              + _NT_D)["own"]
                words = "ended with status 0x%08X before it answered" % rc
                self.assertEqual(own, ("Windows", "mutool", "unstartable",
                                       "it " + words, "", words, "run"))
        for rc in (0xFFFFFFFE, 0xD0000000, 0xBFFFFFFF, 0x80000003,
                   0xFFFFFFFF, 1):
            with self.subTest("0x%08X" % rc):
                own = self.nt([(["mutool", "-v"], (rc, b"", b"", None))]
                              + _NT_D)["own"]
                self.assertEqual(own, ("Windows", "mutool", "absent", "", "",
                                       "", ""))

    def test_f_nt_set_a_set_path_that_ends_with_a_status(self):
        """F-nt-set: a set mutool_path whose -v ends 0xC0000135: ENTRY_WRONG,
        "which could not be used (it ended with status ...)", kind "broken",
        on Windows no fall-back clause; a2 noted. Revert: F.10's branch
        removed ("which does not run as mutool", "refused")."""
        path = "C:\\x\\mutool.exe"
        line = ("PdfPane: mutool_path is set to %r, which could not be used "
                "(it %s).%s" % (path, _NT_DLL, _FIX_WIN))
        got = self.nt([([path, "-v"], (0xC0000135, b"", b"", None))] + _NT_D,
                      {"distro": None, "maps": {}, "own": {
                          "mutool": renderer.ToolPath(path, "mutool_path")}})
        self.assertEqual(got["own"], (
            "Windows", "mutool", "entry wrong", line[len("PdfPane: "):],
            "mutool_path", path, ""))
        self.assertEqual(got["console"].count(line), 1, got["console"])
        self.assertEqual(got["kinds"], ["broken"])
        self.assertEqual([e[renderer.ENTRY_LINE] for e in
                          got["found"].trouble], [line])
        self.assertEqual(got["trouble"], "mutool_path does not work")
        self.assertEqual((got["notice"].kind, got["notice"].noted),
                         ("a2", True))
        self.assertTrue(got["box"].startswith(
            "a.pdf is on Windows. mutool_path is set to %r, which could not "
            "be used (it %s), so PdfPane opened the PDF with Ubuntu-T's "
            "mutool (1.23.10), WSL's default distribution.\n\n"
            % (path, _NT_DLL)), got["box"])
        self.assertEqual(got["remedy"],
                         "Fix or clear mutool_path (PdfPane: Choose the "
                         "tools\u2026).")

    def test_f_nt_ver_a_version_then_a_status(self):
        """F-nt-ver (T11's twin): the version printed, then 0xC0000005:
        "it printed its version, then ended with status 0xC0000005, a
        crash"; the Reason keeps `status`, no `killed`; the console's
        stderr account. Reverts: the T11 extension dropped; the status
        stored in `killed` or `exited`."""
        words = "printed its version, then ended with status 0xC0000005, " \
            "a crash"
        answer = (0xC0000005, b"", b"mutool version 1.28.5\n", None)
        got = self.nt([(["mutool", "-v"], answer)] + _NT_D)
        self.assertEqual((got["own"][3], got["own"][5]),
                         ("it " + words, words))
        self.assertEqual(got["console"], "PdfPane: mutool (mutool) %s; what "
                         "it wrote to stderr:\n  mutool version 1.28.5\n"
                         % words)
        report = []
        with _on("win32", [(["mutool", "-v"], answer)]):
            renderer._version_of("mutool", ["mutool"], report=report)
        self.assertEqual(report, [words])
        self.assertEqual(report[0].status, 0xC0000005)
        self.assertIsNone(report[0].killed)

    def test_f_nt_tail_the_stderr_tail_in_the_text_not_the_key(self):
        """F-nt-tail: a status with a stderr line: the phrase quotes it, the
        key's words do not. Reverts: a status without its tail; the tail in
        the key."""
        got = self.nt([(["mutool", "-v"], (0xC0000005, b"",
                                           b"warning: something\n", None))]
                      + _NT_D)
        self.assertEqual(got["phrase"], "PdfPane could not use the Windows "
                         "mutool (it ended with status 0xC0000005, a crash, "
                         "before it answered: warning: something)")
        self.assertEqual(got["own"][5], "ended with status 0xC0000005, a "
                         "crash, before it answered")

    def test_f_nt_b_box_b_names_the_status(self):
        """F-nt-b: no WSL, native Poppler answers, the native mutool ends
        0xC0000135: box b, noted, "could not use", its remedy; the bar.
        Revert: F.10's branch removed ("No mutool on the PATH ...")."""
        answers = [(["mutool", "-v"], (0xC0000135, b"", b"", None))] + [
            ([name, "-v"], _POPPLER_OK[name])
            for name in ("pdftoppm", "pdfinfo", "pdftotext", "pdftocairo")]
        got = self.nt(answers)
        self.assertEqual((got["notice"].kind, got["notice"].noted),
                         ("b", True))
        self.assertEqual(got["box"], (
            "a.pdf opened view only, with Poppler. PdfPane could not use the "
            "Windows mutool (it %s).\n\nWithout mutool PdfPane cannot do "
            "searching, links, annotations, the outline, the scheme, "
            "readable and invert appearances, SyncTeX, and cannot make or "
            "save marks.\n\nFix what keeps the Windows mutool from working, "
            "then restart Sublime. To choose a mutool PdfPane did not find: "
            "PdfPane: Choose the tools\u2026." % _NT_DLL))
        self.assertEqual(got["bar"], "a.pdf: view only (Poppler) -- the "
                         "Windows mutool could not be used")

    def test_f_nt_wsl_a_status_through_wsl_exe_is_unchanged(self):
        """F-nt-wsl: through wsl.exe a status is wsl.exe's own, read as today
        (X-WSL-STATUS): (a) D's -v ending 0xC0000005 (a wsl.exe crash; this
        arm pins the `native` gate, not the text's truth) is D absent, no
        trouble; (b) the cross step's own spawn ending 0xC0000005 is D
        failed, "WSL did not name its default distribution". Revert:
        `native` dropped from F.10's condition ((a) red)."""
        got = self.nt([(_sh("mutool"), _names(_UBU, "/usr/bin/mutool")),
                       (_dd(_UBU, "/usr/bin/mutool", "-v"),
                        (0xC0000005, b"", b"", None))])
        verdicts = [renderer._verdict(v) for v in got["found"].verdicts]
        self.assertEqual(verdicts[0][:3], ("Windows", "mutool", "absent"))
        self.assertEqual(verdicts[1], (_UBU, "mutool", "absent", "", "", "",
                                       ""))
        self.assertEqual(got["entries"], [])
        got = self.nt([(_sh("mutool"), (0xC0000005, b"", b"", None))])
        verdicts = [renderer._verdict(v) for v in got["found"].verdicts]
        self.assertEqual(verdicts[1], (
            "WSL's default distribution", "mutool", "failed",
            "WSL did not name its default distribution", "", "", ""))
        self.assertEqual(got["kinds"], ["failed"])

    def test_f_nt_pop_a_poppler_sibling_that_ends_with_a_status(self):
        """F-nt-pop: "preference": "poppler", pdfinfo ends 0xC0000135, its
        siblings answer: the pdftoppm verdict about pdfinfo, "could not
        use the Windows pdfinfo", its remedy and trouble entry. Revert:
        F.10's branch removed."""
        answers = [(["pdftoppm", "-v"], _POPPLER_OK["pdftoppm"]),
                   (["pdfinfo", "-v"], (0xC0000135, b"", b"", None)),
                   (["pdftotext", "-v"], _POPPLER_OK["pdftotext"]),
                   (["pdftocairo", "-v"], _POPPLER_OK["pdftocairo"])]
        got = self.nt(answers, {"distro": None, "own": {}, "maps": {},
                                "preference": "poppler"})
        self.assertEqual(got["own"], (
            "Windows", "pdftoppm", "unstartable", "it " + _NT_DLL, "pdfinfo",
            _NT_DLL, "run"))
        self.assertEqual(got["phrase"], "PdfPane could not use the Windows "
                         "pdfinfo (it %s)" % _NT_DLL)
        self.assertEqual(got["short"],
                         "the Windows pdfinfo could not be used")
        self.assertEqual(got["remedy"], "Fix what keeps the Windows pdfinfo "
                         "from working, then restart Sublime.")
        self.assertEqual(got["entries"], [(
            "pdfinfo", None, None, "PdfPane: could not use the Windows "
            "pdfinfo (it %s)." % _NT_DLL, "broken")])

    # ---- winstatus (b), F6: a JavaScript check that ends with a status

    def js_check(self, mode, answer):
        """MuPdfBackend.usable() of a `mode` mutool whose check answers
        `answer` (rc, out, err): (usable, unusable_line, js_ran, console)."""
        backend = MuPdfBackend({"mutool": renderer.ToolSpec(
            "mutool", ["mutool"], mode, "mutool 1.28.5")})
        backend._run_js = lambda *a, **k: answer
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            usable = backend.usable()
        return (usable, getattr(backend, "unusable_line", None),
                getattr(backend, "js_ran", None), out.getvalue())

    def test_ws_b_a_native_check_that_ends_with_a_status(self):
        """WS-b (F6): a native check ending with an NTSTATUS error says the
        status, not "no output"; with a line beside it, the status first,
        then the line (REASON_SEP); unnamed bare. js_ran stays True.
        Revert: usable() without its status branch ("no output")."""
        head = "PdfPane: ignoring a mutool that failed its JavaScript check: "
        for answer, want in (
                ((0xC0000005, "", ""), "ended with status 0xC0000005, a crash"),
                ((0xC0000135, "", "  \n"),
                 "ended with status 0xC0000135, a missing DLL"),
                ((0xC000007B, "", ""), "ended with status 0xC000007B"),
                ((0xC0000409, "", "error: boom\nerror: more\n"),
                 "ended with status 0xC0000409, a crash | error: boom"),
                ((0xC0000005, "half\n", ""),
                 "ended with status 0xC0000005, a crash | half")):
            with self.subTest(answer=answer):
                usable, line, js_ran, console = self.js_check("native",
                                                              answer)
                self.assertFalse(usable)
                self.assertEqual(line, head + want)
                self.assertIs(js_ran, True)
                self.assertEqual(console, line + "\n")

    def test_ws_b_every_other_check_is_unchanged(self):
        """WS-b's other side, byte for byte as before: through wsl.exe a
        status is wsl.exe's own ("no output" / the line); a native rc 1, a
        bit-28-set status, a timeout. Revert: the status branch without its
        `mode != "wsl"` gate (the wsl rows red)."""
        head = "PdfPane: ignoring a mutool that failed its JavaScript check: "
        for mode, answer, want, ran in (
                ("wsl", (0xC0000005, "", ""), "no output", True),
                ("wsl", (0xC0000005, "", "error: boom\n"), "error: boom",
                 True),
                ("native", (1, "", ""), "no output", True),
                ("native", (1, "", "unknown command: run\n"),
                 "unknown command: run", True),
                ("native", (0xD0000001, "", ""), "no output", True),
                ("native", (3, "x\n", ""), "x", True),
                ("native", (-1, "", "TIMED OUT after 20s: mutool\nmore"),
                 "TIMED OUT after 20s: mutool", False)):
            with self.subTest(mode=mode, answer=answer):
                usable, line, js_ran, _ = self.js_check(mode, answer)
                self.assertFalse(usable)
                self.assertEqual(line, head + want)
                self.assertIs(js_ran, ran)

    def test_ws_b_the_tool_map_says_the_status(self):
        """WS-b's map: win32, the native mutool answers -v and its check
        ends 0xC0000005 with nothing written: UNUSABLE, "Windows has a
        mutool that failed its JavaScript check: ended with status
        0xC0000005, a crash" (a search names no file), its remedy
        unchanged; the trouble line and
        short form. WSL's default distribution's check, faked the same, is
        through wsl.exe: "no output", as before. Revert: usable() without
        its status branch."""
        answers = [(["mutool", "-v"], _OK)] + _NT_D
        with _on("win32", answers) as (runs, lines, asked), \
                mock.patch.object(renderer.MuPdfBackend, "_run_js",
                                  lambda *a, **k: (0xC0000005, "", "")):
            found = renderer.resolve({"distro": None, "own": {},
                                      "maps": {}})
            own = renderer._verdict(found.verdicts[0])
            wsl_own = renderer._verdict(found.verdicts[1])
            phrase = renderer.verdict_phrase(own, "Windows")
            remedy = renderer.verdict_remedy(own, "Windows")
            short = renderer.tool_trouble(found.trouble)
        words = ("ignoring a mutool that failed its JavaScript check: ended "
                 "with status 0xC0000005, a crash")
        self.assertEqual(own[:5], ("Windows", "mutool", "unusable", words,
                                   ""))
        self.assertEqual(phrase, "Windows has a mutool that failed its "
                         "JavaScript check: ended with status 0xC0000005, a "
                         "crash")
        self.assertEqual(remedy, "Replace the Windows mutool, or choose "
                         "another mutool (PdfPane: Choose the tools\u2026).")
        self.assertEqual(wsl_own[2:4], (
            "unusable", "ignoring a mutool that failed its JavaScript check: "
            "no output"))
        self.assertEqual([tuple(e)[3:] for e in found.trouble], [
            ("PdfPane: " + words, "unusable"),
            ("PdfPane: ignoring a mutool that failed its JavaScript check: "
             "no output", "unusable")])
        self.assertEqual(short, "mutool failed its JavaScript check")
        self.assertIn("PdfPane: " + words + "\n", lines.getvalue())

    def test_f_nt_norend_no_renderer_names_the_status(self):
        """F-nt-norend: review F3's world ("backend": "mupdf", WSL's default
        distribution has no mutool) with the native mutool ending
        0xC0000135: the no-renderer text says "could not use" and its
        remedy; the broken entry first, then F3's "file" entry, unchanged.
        Revert: F.10's branch removed (test_f3's text)."""
        got = self.nt([(["mutool", "-v"], (0xC0000135, b"", b"", None)),
                       (_sh("mutool"), (1, b"Ubuntu\n", b"", None))],
                      {"preference": "mupdf", "distro": None, "own": {},
                       "maps": {}})
        self.assertEqual(got["found"].error, (
            "\"backend\" is \"mupdf\", so PdfPane looked for mutool only.\n"
            "PdfPane could not use the Windows mutool (it %s); no mutool on "
            "the PATH of Ubuntu, WSL's default distribution (as `wsl -e` "
            "sees it).\nFix what keeps the Windows mutool from working, then "
            "restart Sublime. Install mutool inside Ubuntu (see PdfPane's "
            "README), then restart Sublime. To choose a mutool PdfPane did "
            "not find: PdfPane: Choose the tools\u2026." % _NT_DLL))
        self.assertEqual(got["entries"], [
            ("mutool", None, None, "PdfPane: could not use the Windows mutool "
             "(it %s)." % _NT_DLL, "broken"),
            ("mutool", None, None, "PdfPane: no mutool on PATH answered, and "
             "WSL's default distribution, Ubuntu, has none on its PATH.",
             "file")])

    def test_f_win_a_windows_mutool_that_did_not_answer(self):
        """F-win: win32, the native mutool times out (the walk faked, taking
        the name): a2's lead and bar name the Windows mutool; tool_trouble
        too. F-win-wsl: D's wsl.exe timeout beside it keeps kind
        "failed"."""
        answers = [(["mutool", "-v"], (-1, b"", b"", "timed out")),
                   (_sh("mutool"), _names(_UBUNTU, "/usr/bin/mutool")),
                   (_dd(_UBUNTU, "/usr/bin/mutool", "-v"), _OK)]
        with _on("win32", answers) as (runs, lines, asked), \
                mock.patch.object(renderer, "_create_process_folders",
                                  lambda name: []), \
                mock.patch.object(renderer.MuPdfBackend, "_run_js",
                                  lambda *a, **k: (0, "ok\n", "")):
            found = renderer.resolve({"distro": None, "own": {},
                                      "maps": {}})
            notice = renderer.tool_notice("Windows", found.backend,
                                          found.verdicts)
            box, bar = notice.box("a.pdf"), notice.bar("a.pdf")
            short = renderer.tool_trouble(found.trouble)
        self.assertTrue(box.startswith(
            "a.pdf is on Windows. PdfPane stopped its probe of the Windows "
            "mutool after 0.5 s, so PdfPane opened the PDF with %s's mutool "
            "(1.23.10), WSL's default distribution." % _UBUNTU), box)
        self.assertEqual(bar, "a.pdf: %s's mutool (the Windows mutool did "
                              "not answer; slower saves of large PDFs)"
                         % _UBUNTU)
        self.assertEqual(short, "the Windows mutool did not answer")
        # D's own ask (its `command -v`) timed out: master's search line,
        # kind "failed".
        answers = [(["mutool", "-v"], (-1, b"", b"", "timed out")),
                   (_sh("mutool"), (-1, b"", b"", "timed out"))]
        with _on("win32", answers) as (runs, lines, asked), \
                mock.patch.object(renderer, "_create_process_folders",
                                  lambda name: []):
            found = renderer.resolve({"distro": None, "own": {},
                                      "maps": {}, "preference": "mupdf"})
            short = renderer.tool_trouble(found.trouble)
        self.assertEqual(short, "the Windows mutool did not answer; mutool "
                                "did not answer")
        self.assertEqual([e[renderer.ENTRY_KIND] for e in found.trouble],
                         ["own_failed", "failed"])

    def test_f_set_tmo_a_set_path_that_did_not_answer(self):
        """F-set-tmo: a native mutool_path whose -v sleeps: kind "failed",
        today's line, tool_trouble "mutool_path did not answer"."""
        path = self.tool(self.path_dir, "mutool", _SLEEPER)
        self.poppler()
        found, _ = self.look({"distro": None, "own": {
            "mutool": renderer.ToolPath(path, "mutool_path")}})
        self.assertEqual(found.trouble[0][renderer.ENTRY_KIND], "failed")
        self.assertEqual(found.trouble[0][renderer.ENTRY_LINE],
                         "PdfPane: mutool_path is set to %r, and PdfPane "
                         "stopped its probe after 0.5 s." % path)
        self.assertEqual(renderer.tool_trouble(found.trouble),
                         "mutool_path did not answer")

    def test_f_detail_the_console_has_every_line(self):
        """F.2: a text quotes the tail; the console has the Reason's whole
        detail -- every stderr line, the pyenv shim's last included -- so
        X-TAIL-FIRST's escape is true. Revert: the detail always empty (no
        such line)."""
        self.tool(self.path_dir, "mutool", "#!/bin/sh\necho 'pyenv: mutool: "
                  "command not found' >&2\necho \"Note: See 'pyenv help "
                  "global' for tips.\" >&2\nexit 127\n")
        self.poppler()
        found, console = self.look()
        self.assertEqual(self.own(found)[3], "it exited with code 127: pyenv: "
                         "mutool: command not found")
        self.assertIn("PdfPane: mutool (mutool) exited with code 127; what it "
                      "wrote to stderr:\n  pyenv: mutool: command not found\n"
                      "  Note: See 'pyenv help global' for tips.\n", console)

    def test_f_tail_reads_through_decode(self):
        """The tail reads stderr through _decode: a UTF-16 stderr (a
        wsl.exe-style shim) is its words, not NULs escaped. Revert: a plain
        UTF-8 decode."""
        self.assertEqual(renderer._stderr_tail(
            "lib gone: x\r\n".encode("utf-16-le"), "mutool"), "lib gone: x")

    def test_permanent_failure_needs_a_native_stage(self):
        """permanent_failure: a launch error through wsl.exe (no stage) is
        not a native tool's permanent failure; with its stage it is.
        Revert: the stage check dropped."""
        self.assertFalse(renderer.permanent_failure(renderer.Reason(
            "could not be started", launch="OSError: x")))
        self.assertTrue(renderer.permanent_failure(renderer.Reason(
            "could not be started", launch="OSError: x", stage="start")))
        self.assertFalse(renderer.permanent_failure(renderer.Reason(
            "timed out", after=20)))

    def test_f_js_set_a_set_path_s_check_keeps_its_line(self):
        """A native mutool_path whose JavaScript check did not complete keeps
        today's FAILED: its own line, its setting as `about` (the new
        template is a search's only). Revert: the template for a set path
        too."""
        path = self.tool(self.path_dir, "mutool", _MUTOOL_OK)
        self.poppler()
        with mock.patch.object(renderer.MuPdfBackend, "_run_js",
                               lambda *a, **k: (-1, "", "TIMED OUT after "
                                                "20s")):
            found, _ = self.look({"distro": None, "own": {
                "mutool": renderer.ToolPath(path, "mutool_path")}})
        words = ("ignoring a mutool that failed its JavaScript check: TIMED "
                 "OUT after 20s")
        self.assertEqual(self.own(found)[2:], ("failed", words, "mutool_path",
                                               path, ""))
        self.assertEqual(self.phrase(found), words)

    def test_f_sibling_a_hanging_poppler_sibling_is_named(self):
        """A Poppler sibling that did not answer is the one the short form
        names: pdftoppm answers, pdfinfo hangs -- "pdfinfo did not answer".
        Revert: `about` left '' (the short form says pdftoppm)."""
        self.tool(self.path_dir, "pdftoppm", _POPPLER_SCRIPT % "pdftoppm")
        self.tool(self.path_dir, "pdfinfo", _SLEEPER)
        found, _ = self.look({"distro": None, "own": {},
                              "preference": "poppler"})
        own = self.own(found)
        self.assertEqual(own[2:5], (
            "failed", "PdfPane stopped its probe of pdfinfo after 0.5 s",
            "pdfinfo"))
        self.assertEqual(renderer.verdict_short(own, "Linux"),
                         "pdfinfo did not answer")
        self.assertEqual(self.phrase(found),
                         "PdfPane stopped its probe of pdfinfo after 0.5 s")

    def test_f_look_the_new_kinds_look_again(self):
        """F-look: look_again_said over one entry of each new kind."""
        for kind in ("own_failed", "broken"):
            self.assertTrue(renderer.look_again_said(
                [("mutool", None, None, "x", kind)]), kind)


class TestTheRemedies(unittest.TestCase):
    """F.2's _remedies: b′ says every verdict's remedy; UNAVAILABLE's
    "Install mutool for Windows" goes only when the native mutool verdict
    says one is there; b′'s layout is today's with one FAILED verdict. Rows
    F-mix, F-mix-a, F-mix2 .. F-mix5, F-bprime-layout."""

    UNAVAILABLE = ("WSL's default distribution", "mutool", "WSL unavailable",
                   "no distribution", "", "")

    def notice(self, verdicts, platform_name="win32", home="Windows"):
        with on_platform(platform_name):
            notice = renderer.tool_notice(home, _POPPLER_WIN, verdicts)
            return notice, notice.box("a.pdf")

    def test_f_mix_b_prime_says_every_remedy(self):
        own = ("Windows", "mutool", renderer.UNSTARTABLE, _WIN_DENIED, "",
               _WIN_DENIED, "start")
        d = (_UBU, "mutool", renderer.FAILED, "PdfPane stopped its probe "
             "after 20 s", "", "", "")
        notice, box = self.notice([own, d])
        self.assertEqual(notice.kind, "b′")
        self.assertTrue(box.endswith(
            "Fix what keeps the Windows mutool from starting, then restart "
            "Sublime. Restart Sublime to ask again.\n\n"
            + renderer.CHOOSE_UNFOUND), box)

    def test_f_mix_a_a_palette_remedy_needs_no_choose_line(self):
        own = ("Windows", "mutool", renderer.FAILED,
               "PdfPane stopped its probe of the Windows mutool after 20 s",
               "", "", "")
        d = (_UBU, "mutool", renderer.ENTRY_WRONG, "wsl_mutool_paths' x "
             "entry is set to '/x'", "wsl_mutool_paths' x entry", "/x", "")
        _notice, box = self.notice([own, d])
        self.assertNotIn(renderer.CHOOSE_UNFOUND, box)
        self.assertIn("Restart Sublime to ask again. Fix or clear "
                      "wsl_mutool_paths' x entry", box)

    def test_f_mix2_failed_and_unavailable(self):
        own = ("Windows", "mutool", renderer.FAILED,
               "PdfPane stopped its probe of the Windows mutool after 20 s",
               "", "", "")
        _notice, box = self.notice([own, self.UNAVAILABLE])
        self.assertTrue(box.endswith(
            "Restart Sublime to ask again.\n\n" + renderer.CHOOSE_UNFOUND),
            box)
        self.assertNotIn("Install mutool for Windows", box)

    def test_f_mix3_unstartable_and_unavailable(self):
        own = ("Windows", "mutool", renderer.UNSTARTABLE, _WIN_DENIED, "",
               _WIN_DENIED, "start")
        notice, box = self.notice([own, self.UNAVAILABLE])
        self.assertEqual(notice.kind, "b")
        self.assertNotIn("Install mutool for Windows", box)

    def test_f_mix4_entry_wrong_keeps_the_install_line(self):
        own = ("Windows", "mutool", renderer.ENTRY_WRONG,
               "mutool_path is set to 'C:\\x'", "mutool_path", "C:\\x", "")
        _notice, box = self.notice([own, self.UNAVAILABLE])
        self.assertIn("Install mutool for Windows", box)

    def test_f_mix5_unusable_drops_it(self):
        own = ("Windows", "mutool", renderer.UNUSABLE,
               "ignoring a mutool that failed its JavaScript check: x",
               "C:\\m\\mutool.exe", "C:\\m\\mutool.exe", "")
        _notice, box = self.notice([own, self.UNAVAILABLE])
        self.assertNotIn("Install mutool for Windows", box)

    def test_f_mix_no_renderer_text_too(self):
        """The no-renderer text takes _remedies as the boxes do."""
        own = ("Windows", "mutool", renderer.UNSTARTABLE, _WIN_DENIED, "",
               _WIN_DENIED, "start")
        with on_platform("win32"):
            _sentence, remedies = renderer.no_renderer_parts(
                "auto", [own, self.UNAVAILABLE], "Windows")
        self.assertNotIn("Install mutool for Windows", remedies)

    def test_f_bprime_layout_one_failed_verdict(self):
        """F-bprime-layout: b′'s last two paragraphs are today's."""
        own = ("Linux", "mutool", renderer.FAILED,
               "PdfPane stopped its probe of mutool after 20 s", "", "", "")
        _notice, box = self.notice([own], "linux", "Linux")
        self.assertTrue(box.endswith(" " + renderer.ASK_AGAIN + "\n\n"
                                     + renderer.CHOOSE_UNFOUND), box)
        self.assertEqual(box, "a.pdf opened view only, with Poppler, for now. "
                         "PdfPane stopped its probe of mutool after 20 s. "
                         "Restart Sublime to ask again.\n\n"
                         + renderer.CHOOSE_UNFOUND)


class TestTheWindowsWalk(unittest.TestCase):
    """Section W of xplat-fix part 2: _create_process_folders(name) by the
    OS's own rules, over a fake kernel32 (the real ctypes buffers): the
    image's folder first (GetModuleFileNameW), the current folder only when
    NeedCurrentDirectoryForExePathW(name) says so, the system folders from
    GetSystemDirectoryW and GetWindowsDirectoryW, then the PATH. Rows
    U-walk and U-walk-fallback."""

    class Kernel32:
        def __init__(self, image="C:\\img\\plugin_host.exe", need=False,
                     system="C:\\sys", windows="C:\\win", fail=()):
            self.image, self.need = image, need
            self.system, self.windows, self.fail = system, windows, fail
            self.asked = []

        def _answer(self, call, buffer, value):
            if call in self.fail:
                raise OSError("faked failure of %s" % call)
            buffer.value = value
            return len(value)

        def GetModuleFileNameW(self, module, buffer, size):
            return self._answer("GetModuleFileNameW", buffer, self.image)

        def NeedCurrentDirectoryForExePathW(self, name):
            self.asked.append(name)
            if "NeedCurrentDirectoryForExePathW" in self.fail:
                raise OSError("faked")
            return int(self.need)

        def GetSystemDirectoryW(self, buffer, size):
            return self._answer("GetSystemDirectoryW", buffer, self.system)

        def GetWindowsDirectoryW(self, buffer, size):
            return self._answer("GetWindowsDirectoryW", buffer, self.windows)

    def walk(self, kernel32, name="mutool.exe"):
        import ctypes
        out = io.StringIO()
        with mock.patch.object(renderer, "_walk_kernel32",
                               lambda: (ctypes, kernel32)), \
                mock.patch.dict(os.environ, {"PATH": "/p1", "SystemRoot":
                                             "C:\\ROOT"}), \
                contextlib.redirect_stdout(out):
            return renderer._create_process_folders(name), out.getvalue()

    def test_u_walk(self):
        kernel = self.Kernel32()
        folders, said = self.walk(kernel)
        self.assertEqual(folders, ["C:\\img", "C:\\sys",
                                   os.path.join("C:\\win", "System"),
                                   "C:\\win", "/p1"])
        self.assertEqual(kernel.asked, ["mutool.exe"])
        self.assertEqual(said, "")
        folders, _ = self.walk(self.Kernel32(need=True))
        self.assertEqual(folders[:2], ["C:\\img", os.getcwd()])
        self.assertNotIn(os.path.join("C:\\ROOT", "System32"), folders)

    def test_u_walk_fallback(self):
        """A failed read falls back, and says so once: the first walk one
        console line naming the call, the second none."""
        with mock.patch.object(renderer, "_walk_fell_back", []):
            kernel = self.Kernel32(fail=("GetModuleFileNameW",))
            folders, said = self.walk(kernel)
            self.assertEqual(folders[0], os.path.dirname(sys.executable))
            self.assertEqual(said.count("\n"), 1, said)
            self.assertTrue(said.startswith(
                "PdfPane: GetModuleFileNameW failed (OSError: faked failure "
                "of GetModuleFileNameW); the Windows tool search falls back "
                "to "), said)
            _folders, said = self.walk(kernel)
            self.assertEqual(said, "")
        with mock.patch.object(renderer, "_walk_fell_back", [True]):
            folders, _ = self.walk(self.Kernel32(
                fail=("GetSystemDirectoryW", "GetWindowsDirectoryW",
                      "NeedCurrentDirectoryForExePathW")))
        self.assertEqual(folders, ["C:\\img", os.getcwd(),
                                   os.path.join("C:\\ROOT", "System32"),
                                   os.path.join("C:\\ROOT", "System"),
                                   "C:\\ROOT", "/p1"])


def _no_profile(home):
    """HOME, ENV, BASH_ENV and ZDOTDIR the empty folder `home`'s, inside
    (a context manager), so a revert that lets a real login shell through
    reads no profile of his: the mapping's one writer."""
    return mock.patch.dict(os.environ, {
        "HOME": home, "ENV": os.path.join(home, ".shrc"),
        "BASH_ENV": os.path.join(home, ".bashrc"), "ZDOTDIR": home})


def _empty_profile(case, home):
    """For the rest of `case`: _no_profile(home) (the rows that could start
    a shell)."""
    patch = _no_profile(home)
    patch.start()
    case.addCleanup(patch.stop)


class TestTheCandidateFolders(unittest.TestCase):
    """L.2b of xplat-fix part 2: the candidate folders' one writer,
    _candidate_dirs -- Linux adds Homebrew's /home/linuxbrew/.linuxbrew/bin
    and ~/.local/bin (expanded at call time, spelled "~/.local/bin" by the
    texts), macOS adds /Library/TeX/texbin for synctex only. Rows CD-lx,
    CD-mac, CD-lb, CD-tex; no row asks a login shell (the guard's
    SHELL_REFUSED stays as it was). Reverts: linuxbrew or ~/.local/bin
    dropped (CD-lx, CD-lb red); texbin for every tool (CD-mac red);
    _folder_said writing the expanded home (CD-lx red)."""

    def setUp(self):
        import clipboard_guard
        self.refused = list(clipboard_guard.SHELL_REFUSED)
        self.addCleanup(lambda: self.assertEqual(
            clipboard_guard.SHELL_REFUSED, self.refused,
            "a login shell was asked"))
        self.home = tempfile.mkdtemp(prefix="pdfpane home ")
        self.addCleanup(shutil.rmtree, self.home, True)
        _empty_profile(self, self.home)

    def tool(self, folder, name, script):
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, name)
        with open(path, "w") as f:
            f.write(script)
        os.chmod(path, 0o755)
        return path

    def test_cd_lx_linux(self):
        with on_platform("linux"), mock.patch.dict(os.environ,
                                                   {"HOME": self.home}):
            self.assertEqual(renderer._candidate_dirs("linux", "mutool"), [
                "/usr/local/bin", "/usr/bin", "/bin",
                "/home/linuxbrew/.linuxbrew/bin",
                os.path.join(self.home, ".local/bin")])
            self.assertEqual(renderer.native_search_order("mutool"), (
                "the PATH Sublime started with, then /usr/local/bin, "
                "/usr/bin, /bin, /home/linuxbrew/.linuxbrew/bin and "
                "~/.local/bin"))
            self.assertEqual(renderer.native_absent("mutool"), (
                "no mutool on the PATH Sublime started with or in "
                "/usr/local/bin, /usr/bin, /bin, /home/linuxbrew/.linuxbrew/"
                "bin or ~/.local/bin"))
            self.assertEqual(renderer._candidate_dirs("linux", "synctex"),
                             renderer._candidate_dirs("linux", "mutool"))

    def test_cd_mac_texbin_for_synctex_only(self):
        with on_platform("darwin"):
            four = ["/opt/homebrew/bin", "/usr/local/bin", "/opt/local/bin",
                    "/usr/bin"]
            self.assertEqual(renderer._candidate_dirs("darwin", "mutool"),
                             four)
            self.assertEqual(renderer._candidate_dirs("darwin", "synctex"),
                             four + ["/Library/TeX/texbin"])
            self.assertNotIn("texbin", renderer.native_search_order("mutool"))
            self.assertTrue(renderer.native_search_order("synctex").endswith(
                "/usr/bin and /Library/TeX/texbin"))
            self.assertEqual(renderer._candidate_dirs("win32", "synctex"), [])

    def test_cd_lb_a_mutool_in_local_bin(self):
        """CD-lb: a mutool only in <home>/.local/bin, Sublime's PATH an
        empty folder, the system folders empty (the host's /usr/bin/mutool
        out of reach), the real _candidate_dirs: FOUND there, no shell."""
        empty = tempfile.mkdtemp(prefix="pdfpane empty ")
        self.addCleanup(shutil.rmtree, empty, True)
        local = os.path.join(self.home, ".local", "bin")
        exe = self.tool(local, "mutool", '#!/bin/sh\necho "mutool version '
                        '1.24.0" >&2\n')
        user = [folder for folder in renderer._CANDIDATE_DIRS["linux"]
                if folder not in ("/usr/local/bin", "/usr/bin", "/bin")]
        self.assertEqual(user, ["/home/linuxbrew/.linuxbrew/bin",
                                "~/.local/bin"])
        with on_platform("linux"), mock.patch.dict(os.environ, {
                "HOME": self.home, "PATH": empty}), \
                mock.patch.dict(renderer._CANDIDATE_DIRS,
                                {"linux": [empty, empty, empty] + user}), \
                contextlib.redirect_stdout(io.StringIO()):
            spec = renderer.find_tool("mutool", report=[])
        self.assertEqual(spec.argv, [exe])

    def test_cd_tex_synctex_in_texbin(self):
        """CD-tex: macOS, synctex only in texbin (the constant redirected to
        a temp folder, the other folders empty so the host's /usr/bin/
        synctex is out of reach), no login shell is asked (none exists):
        resolve_synctex FOUND there."""
        texbin = tempfile.mkdtemp(prefix="pdfpane texbin ")
        empty = tempfile.mkdtemp(prefix="pdfpane empty ")
        for folder in (texbin, empty):
            self.addCleanup(shutil.rmtree, folder, True)
        exe = self.tool(texbin, "synctex", "#!/bin/sh\necho 'This is SyncTeX "
                        "command line utility, version 1.5'\n")
        with on_platform("darwin"), mock.patch.dict(os.environ,
                                                    {"PATH": empty}), \
                mock.patch.object(renderer, "_TEXBIN", texbin), \
                mock.patch.dict(renderer._CANDIDATE_DIRS,
                                {"darwin": [empty]}), \
                contextlib.redirect_stdout(io.StringIO()):
            spec, report, _trouble, _named = renderer.resolve_synctex(
                {"distro": None, "own": None})
        self.assertEqual((spec.argv, report), ([exe], []))


class TestNoShellAsked(unittest.TestCase):
    """L.2a, L.7 and L.A of xplat-fix part 2: Linux, macOS, Windows and
    every WSL place ask no login shell, on every OS: each row runs with
    the guard, which refuses any `-l -c` argv; none is raised and none
    reached _Started. Rows L-lx-none, L-lx-synctex, L-win, L-wsl, LA-none,
    LA-synctex-none. Reverts: a login shell asked on linux (L-lx-none,
    L-lx-synctex raise ShellGuardRefused); master's darwin step restored
    (LA-none, LA-synctex-none raise ShellGuardRefused), also respelled
    `[shell, "-lc", cmd]` with no session (the same, through the widened
    guard; with master's guard, LA-none and LA-synctex-none's record of
    every _Started argv); the gate open on
    win32 (L-win); the distro branch falling through to the shell
    (L-wsl)."""

    def setUp(self):
        import clipboard_guard
        self.guard = clipboard_guard
        self.refused = list(clipboard_guard.SHELL_REFUSED)
        self.folder = tempfile.mkdtemp(prefix="pdfpane no shell ")
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.empty = tempfile.mkdtemp(prefix="pdfpane empty ")
        self.addCleanup(shutil.rmtree, self.empty, True)
        _empty_profile(self, self.empty)

    def assertNoShell(self):
        self.assertEqual(self.guard.SHELL_REFUSED, self.refused)

    def assertNoShellStarted(self):
        """No _Started argv inside native() named a shell at all, login or
        not (clipboard_guard.is_shell, any element); and the record saw the
        row's runs, so an empty one cannot pass for none."""
        self.assertTrue(self.started, "no _Started was recorded")
        self.assertEqual([argv for argv in self.started
                          if any(self.guard.is_shell(arg) for arg in argv)],
                         [])

    def native(self, platform_name):
        """`platform_name`, PATH the row's folder, the candidate folders
        the empty one; every _Started argv inside recorded in self.started
        (before the guard sees it)."""
        self.started = []
        guarded_init = renderer._Started.__init__

        def recorded(started, argv, *args, **kwargs):
            self.started.append(list(argv))
            guarded_init(started, argv, *args, **kwargs)
        stack = contextlib.ExitStack()
        stack.enter_context(mock.patch.object(renderer._Started, "__init__",
                                              recorded))
        stack.enter_context(on_platform(platform_name))
        stack.enter_context(mock.patch.dict(os.environ,
                                            {"PATH": self.folder}))
        stack.enter_context(mock.patch.object(
            renderer, "_candidate_dirs", lambda p, n: [self.empty]))
        stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        return stack

    def poppler(self):
        """The three Poppler scripts in the PATH folder."""
        for name in ("pdftoppm", "pdfinfo", "pdftotext"):
            path = os.path.join(self.folder, name)
            with open(path, "w") as f:
                f.write(_POPPLER_SCRIPT % name)
            os.chmod(path, 0o755)

    def test_l_lx_none(self):
        self.poppler()
        with self.native("linux"):
            found = renderer.resolve({"distro": None, "own": {}})
            notice = renderer.tool_notice("Linux", found.backend,
                                          found.verdicts)
            box = notice.box("a.pdf")
        self.assertEqual(renderer._verdict(found.verdicts[0])[2], "absent")
        self.assertTrue(box.startswith(
            "a.pdf opened view only, with Poppler. No mutool on the PATH "
            "Sublime started with or in %s.\n\n" % self.empty), box)
        self.assertNotIn("profile", box)
        self.assertNoShell()

    def test_l_lx_synctex(self):
        with self.native("linux"):
            spec, report, _t, _n = renderer.resolve_synctex(
                {"distro": None, "own": None})
        self.assertEqual((spec, report), (None, []))
        self.assertNoShell()

    def test_la_none(self):
        """LA-none: macOS, Poppler alone on the PATH, the candidate
        folders empty: mutool absent with no login shell asked (the guard
        refused none) and no shell started at all, and box b names only the
        places searched."""
        self.poppler()
        with self.native("darwin"):
            found = renderer.resolve({"distro": None, "own": {}})
            notice = renderer.tool_notice("macOS", found.backend,
                                          found.verdicts)
            box = notice.box("a.pdf")
        self.assertEqual(renderer._verdict(found.verdicts[0])[2], "absent")
        self.assertTrue(box.startswith(
            "a.pdf opened view only, with Poppler. No mutool on the PATH "
            "Sublime started with or in %s.\n\n" % self.empty), box)
        self.assertNotIn("profile", box)
        self.assertNotIn("login", box)
        self.assertNoShell()
        self.assertNoShellStarted()
        self.assertIn("pdftoppm", [argv[0] for argv in self.started])

    def test_la_synctex_none(self):
        """LA-synctex-none: macOS, nothing named synctex anywhere: none,
        with no login shell asked and no shell started at all."""
        with self.native("darwin"):
            spec, report, _t, _n = renderer.resolve_synctex(
                {"distro": None, "own": None})
        self.assertEqual((spec, report), (None, []))
        self.assertNoShell()
        self.assertNoShellStarted()

    def test_l_win(self):
        answers = [(_sh("mutool"), _names(_UBU, "/usr/bin/mutool")),
                   (_dd(_UBU, "/usr/bin/mutool", "-v"), _OK)]
        with _on("win32", answers) as (runs, lines, asked), \
                mock.patch.object(renderer.MuPdfBackend, "_run_js",
                                  lambda *a, **k: (0, "ok\n", "")):
            found = renderer.resolve({"distro": None, "own": {},
                                      "maps": {}})
        self.assertEqual(found.verdicts[1][2], "found")
        self.assertFalse([argv for argv in runs.calls
                          if argv[1:3] == ["-l", "-c"]])
        self.assertNoShell()

    def test_l_wsl(self):
        answers = [(_dd(_DEB, "mutool", "-v"), _OK)]
        with _on("win32", answers) as (runs, lines, asked), \
                mock.patch.object(renderer.MuPdfBackend, "_run_js",
                                  lambda *a, **k: (0, "ok\n", "")):
            found = renderer.resolve({"distro": _DEB, "own": {},
                                      "cross": {}})
        self.assertEqual(found.verdicts[0][2], "found")
        self.assertFalse([argv for argv in runs.calls
                          if argv[1:3] == ["-l", "-c"]])
        self.assertNoShell()


class TestPopplerName(unittest.TestCase):
    """XP-PN (X-POPPLER-NAME, xplat-fix part 1 §E): an absent Poppler
    verdict names the tool that is missing -- pdfinfo when pdftoppm
    answers -- through the verdict's `about` (its `name` stays pdftoppm,
    the merge's, the note's and the remedy's key); the Windows cross
    step's own Poppler loop names it the same way. Revert: `about` left ''
    (every arm says pdftoppm). Its unstartable arm is TestUnstartable's."""

    def test_linux_and_windows(self):
        answers = [(["pdftoppm", "-v"], _POPPLER_OK["pdftoppm"])]
        for platform_name, place, sentence in (
                ("linux", "Linux", "No mutool or pdfinfo on the PATH Sublime "
                 "started with or in /usr/local/bin, /usr/bin, /bin, "
                 "/home/linuxbrew/.linuxbrew/bin or ~/.local/bin."),
                ("win32", "Windows", "No mutool or pdfinfo on the PATH Sublime "
                 "started with.")):
            with self.subTest(platform=platform_name):
                plan = {"distro": None, "own": {}}
                if platform_name == "win32":
                    plan["maps"] = {}
                found, _runs, _ = TestToolMap.resolve(
                    self, plan, answers, platform_name=platform_name)
                poppler = renderer._verdict(
                    [v for v in found.verdicts if v[1] == "pdftoppm"][0])
                self.assertEqual(poppler[:5], (place, "pdftoppm", "absent",
                                               "", "pdfinfo"))
                with on_platform(platform_name):
                    self.assertEqual(
                        renderer.verdict_phrase(poppler, place).split(" on ")[0],
                        "no pdfinfo")
                self.assertEqual(found.error.split("\n")[0], sentence)

    def test_the_cross_step_names_its_missing_tool(self):
        found, _runs, _ = TestToolMap.resolve(self, {
            "distro": None, "own": {}, "maps": {}}, [
            (_sh("mutool"), _names(_UBU, "")),
            (_sh("pdftoppm"), _names(_UBU, "/usr/bin/pdftoppm")),
            (_dd(_UBU, "/usr/bin/pdftoppm", "-v"), _POPPLER_OK["pdftoppm"])])
        cross = renderer._verdict(found.verdicts[-1])
        self.assertEqual(cross[:5], (_UBU, "pdftoppm", "absent", "",
                                     "pdfinfo"))
        with on_platform("win32"):
            self.assertEqual(renderer.verdict_phrase(cross, "Windows"), (
                "no pdfinfo on the PATH of Ubuntu-T, WSL's default "
                "distribution (as `wsl -e` sees it)"))


class TestSaveAsScratchScripts(unittest.TestCase):
    """repaired-saveas WS-4: saveas_scratch, saveas_digest and saveas_clear's
    real sh scripts, run by the local sh with no wsl.exe, every
    "/tmp/pdfpane-saveas-" in their argv moved into a sandbox -- never the
    shared /tmp, where another build's sweep could meet the hostile name
    (the review's R1, its tools/scratch_sh.py). The sh's working directory
    is the sandbox's own (wsl.exe's, on Windows). Revert (R1): IFS emptied
    after the sweep -- the hostile "pdfpane-saveas-zz *" splits, its "*"
    globs in the working directory, and rm -rf takes victim-old."""

    class Fake:
        mode = "wsl"
        name = "mupdf"

        def _wsl_prefix(self):
            return []

        def path(self, p):
            return str(getattr(p, "tool_path", p))

    def setUp(self):
        # No space in the sandbox itself: it is pasted into the script's
        # own text (the sweep's glob), where /tmp has none. The source path
        # below has spaces, as his TEMP does.
        self.box = tempfile.mkdtemp(prefix="scratch-sh-")
        self.tmp = os.path.join(self.box, "wtmp") + "/"
        self.cwd = os.path.join(self.box, "cwd")
        os.makedirs(self.tmp)
        os.makedirs(self.cwd)
        real = renderer.run_bytes

        def run_bytes(argv, timeout=None, **kw):
            argv = [a.replace("/tmp/pdfpane-saveas-",
                              self.tmp + "pdfpane-saveas-") for a in argv]
            done = subprocess.run(argv, capture_output=True, cwd=self.cwd,
                                  timeout=timeout)
            return done.returncode, done.stdout, done.stderr.decode()
        renderer.run_bytes = run_bytes
        self.addCleanup(setattr, renderer, "run_bytes", real)
        self.addCleanup(shutil.rmtree, self.box, True)

    def aged(self, path, minutes):
        os.makedirs(path, exist_ok=True)
        when = time.time() - minutes * 60
        os.utime(path, (when, when))

    def local(self, tool):
        return str(tool).replace("/tmp/pdfpane-saveas-",
                                 self.tmp + "pdfpane-saveas-")

    def test_the_sweep_the_copy_the_digest_the_clear(self):
        fake = self.Fake()
        victim = os.path.join(self.cwd, "victim-old")
        self.aged(victim, 20)
        stale = self.tmp + "pdfpane-saveas-stale"
        fresh = self.tmp + "pdfpane-saveas-fresh"
        hostile = self.tmp + "pdfpane-saveas-zz *"
        self.aged(stale, 20)
        self.aged(fresh, 1)
        self.aged(hostile, 20)
        source_dir = os.path.join(self.box, "Franz-Eric Sill", "Temp [a]*")
        os.makedirs(source_dir)
        source = os.path.join(source_dir, "pdfpane-saveas-a b*.pdf")
        data = os.urandom(200000)
        with open(source, "wb") as fh:
            fh.write(data)
        copy = renderer.MuPdfBackend.saveas_scratch(fake, source)
        self.assertTrue(os.path.isdir(victim),
                        "rm -rf reached the sh's working directory")
        self.assertFalse(os.path.exists(stale))
        self.assertFalse(os.path.exists(hostile))
        self.assertTrue(os.path.isdir(fresh))
        with open(self.local(copy), "rb") as fh:
            self.assertEqual(fh.read(), data)
        self.assertEqual(renderer.MuPdfBackend.saveas_digest(fake, copy),
                         (len(data), hashlib.sha256(data).hexdigest()))
        folder = os.path.dirname(self.local(copy))
        with open(os.path.join(folder, "whole.pdf"), "wb") as fh:
            fh.write(b"x")
        self.assertTrue(renderer.MuPdfBackend.saveas_clear(fake, copy))
        self.assertFalse(os.path.exists(folder))

    def test_a_failed_copy_leaves_no_folder(self):
        fake = self.Fake()
        with self.assertRaises(renderer.ScratchUnavailable):
            renderer.MuPdfBackend.saveas_scratch(
                fake, os.path.join(self.box, "gone a.pdf"))
        self.assertEqual([n for n in os.listdir(self.tmp)
                          if n.startswith("pdfpane-saveas-")], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)

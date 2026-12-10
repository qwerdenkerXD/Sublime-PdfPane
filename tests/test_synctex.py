"""Tests for synctex.py. python3 tests/run.py synctex

Two halves. The first is arithmetic and parsing over fixed strings. The
second spawns the real `synctex` binary against tests/fixtures/synctex and
checks the predicted band against the PAGE'S ACTUAL PIXELS -- because the
failure this whole module exists to avoid (using `y`, the baseline, as the
box top) is 8 pt out, which is a plausible-looking band on a rendered page
and an obviously wrong one on an ink histogram.

The fixtures, built by pdflatex -synctex=1 from the .tex beside them:

    main.pdf      3 pages, A4, master + \\input{chapter} -- the multi-file case
    cropped.pdf   1 page,  CropBox [30 90 520 760] inset into an A4 MediaBox
    rotated.pdf   1 page,  the same CropBox plus /Rotate 90
"""

import os
import subprocess
import sys
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "core"))

import synctex
from renderer import PageBox, find_tool

FIXTURES = os.path.join(HERE, "fixtures", "synctex")
MAIN = os.path.join(FIXTURES, "main.pdf")
CHAPTER_TEX = os.path.join(FIXTURES, "chapter.tex")
MAIN_TEX = os.path.join(FIXTURES, "main.tex")
CROPPED = os.path.join(FIXTURES, "cropped.pdf")
CROPPED_TEX = os.path.join(FIXTURES, "cropped.tex")
ROTATED = os.path.join(FIXTURES, "rotated.pdf")
ROTATED_TEX = os.path.join(FIXTURES, "rotated.tex")

SYNCTEX = find_tool("synctex")
needs_synctex = unittest.skipIf(
    SYNCTEX is None, "synctex not available: forward and inverse search "
                     "cannot be verified")

try:
    from test_renderer import MUPDF, MUPDF_WHY, needs_mupdf
except ImportError:                                     # pragma: no cover
    MUPDF, MUPDF_WHY = None, "test_renderer did not import"
    needs_mupdf = unittest.skipIf(True, MUPDF_WHY)


# One real `view` result, kept verbatim. The banner line is part of it: it is
# printed on every invocation, including the failures, and a parser that
# assumes the first line is a record reads the version number as a field.
VIEW_OUT = """This is SyncTeX command line utility, version 1.5
SyncTeX result begin
Output:main.pdf
Page:2
x:94.527451
y:102.649696
h:70.866135
v:104.586876
W:453.543304
H:8.855677
before:
offset:-1
middle:
after:
SyncTeX result end
"""

# A \\section query. Two records, byte-identical -- drawing both stacks two
# bands on one line and suggests two targets where there is one.
VIEW_DUPLICATE = """This is SyncTeX command line utility, version 1.5
SyncTeX result begin
Output:main.pdf
Page:1
x:70.866135
y:80.828773
h:70.866135
v:83.618301
W:453.543304
H:12.752151
before:
offset:-1
middle:
after:
Output:main.pdf
Page:1
x:70.866135
y:80.828773
h:70.866135
v:83.618301
W:453.543304
H:12.752151
before:
offset:-1
middle:
after:
SyncTeX result end
"""

# A line broken across a page boundary: two genuinely different records.
VIEW_TWO_HITS = VIEW_DUPLICATE.replace("y:80.828773\nh:70.866135\n"
                                       "v:83.618301", "y:800.911560\n"
                                       "h:70.866135\nv:803.700928", 1)

EDIT_OUT = """This is SyncTeX command line utility, version 1.5
SyncTeX result begin
Output:main.pdf
Input:/home/u/doc/./chapter.tex
Line:7
Column:-1
Offset:0
Context:
SyncTeX result end
"""

# A missing .synctex.gz on the `view` side: exit 0, empty stderr, and stdout
# is the banner and nothing else. Byte-identical to "this line produced no
# output", which is why the viewer stats the sidecar itself.
VIEW_SILENT = "This is SyncTeX command line utility, version 1.5\n"

VIEW_NO_TAG = (VIEW_SILENT +
               "SyncTeX Warning: No tag for ../elsewhere/other.tex\n")


class TestParseView(unittest.TestCase):

    def test_one_record(self):
        records = synctex.parse_view(VIEW_OUT)
        self.assertEqual(len(records), 1)
        r = records[0]
        self.assertEqual(r.page, 2)
        self.assertAlmostEqual(r.v, 104.586876)
        self.assertAlmostEqual(r.H, 8.855677)
        self.assertAlmostEqual(r.W, 453.543304)

    def test_identical_records_collapse(self):
        self.assertEqual(len(synctex.parse_view(VIEW_DUPLICATE)), 1)

    def test_distinct_records_are_both_kept(self):
        records = synctex.parse_view(VIEW_TWO_HITS)
        self.assertEqual(len(records), 2)
        self.assertNotEqual(records[0].v, records[1].v)

    def test_banner_only_is_no_records(self):
        self.assertEqual(synctex.parse_view(VIEW_SILENT), [])

    def test_no_tag_is_reported(self):
        self.assertEqual(synctex.no_tag(VIEW_NO_TAG),
                         "../elsewhere/other.tex")
        self.assertIsNone(synctex.no_tag(VIEW_OUT))

    def test_error_line_comes_from_stderr(self):
        err = "SyncTeX ERROR: Bad -i argument\nusage: synctex ...\n"
        self.assertEqual(synctex.error_line(err),
                         "SyncTeX ERROR: Bad -i argument")
        self.assertIsNone(synctex.error_line(""))

    def test_truncated_record_is_dropped_not_guessed(self):
        cut = VIEW_OUT.split("v:")[0] + "SyncTeX result end\n"
        self.assertEqual(synctex.parse_view(cut), [])


class TestParseEdit(unittest.TestCase):

    def test_fields(self):
        records = synctex.parse_edit(EDIT_OUT)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].line, 7)
        self.assertEqual(records[0].column, -1)
        self.assertEqual(records[0].path, "/home/u/doc/./chapter.tex")

    def test_two_records(self):
        doubled = EDIT_OUT.replace(
            "Context:\nSyncTeX result end",
            "Context:\nInput:/home/u/doc/main.tex\nLine:3\nColumn:-1\n"
            "Offset:0\nContext:\nSyncTeX result end")
        records = synctex.parse_edit(doubled)
        self.assertEqual([r.line for r in records], [7, 3])


class TestTransform(unittest.TestCase):
    """The arithmetic, on boxes whose numbers are easy to check by hand."""

    PLAIN = PageBox(600.0, 800.0)
    INSET = PageBox(500.0, 700.0, ox_pt=30.0, oy_pt=40.0)

    def record(self, **kw):
        fields = dict(page=1, x=100.0, y=210.0, h=90.0, v=212.0, W=400.0,
                      H=12.0)
        fields.update(kw)
        return synctex.ViewRecord(**fields)

    def test_box_top_is_v_minus_H(self):
        # 1:1 scale, so points are pixels and the numbers are readable.
        rect = synctex.record_rect(self.record(), self.PLAIN, 600)
        self.assertEqual(rect, (90.0, 200.0, 400.0, 12.0))

    def test_scale_is_the_rendered_width(self):
        rect = synctex.record_rect(self.record(), self.PLAIN, 1200)
        self.assertEqual(rect, (180.0, 400.0, 800.0, 24.0))

    def test_y_ratio_stretches_the_band_down(self):
        """077 rows: the page drawn y_ratio taller (Layout.y_ratio)."""
        rect = synctex.record_rect(self.record(), self.PLAIN, 1200,
                                   y_ratio=1.01)
        self.assertEqual(rect[0], 180.0)
        self.assertEqual(rect[2], 800.0)
        self.assertAlmostEqual(rect[1], 404.0)
        self.assertAlmostEqual(rect[3], 24.24)

    def test_crop_offset_moves_the_band(self):
        rect = synctex.record_rect(self.record(), self.INSET, 500)
        # 30 pt of it is off the left of the crop, 40 pt off the top.
        self.assertEqual(rect, (60.0, 160.0, 400.0, 12.0))

    def test_degenerate_record_is_rejected_not_clamped(self):
        self.assertIsNone(synctex.record_rect(self.record(W=0.0, H=0.0),
                                              self.PLAIN, 600))

    def test_rotation_round_trips(self):
        for rot in (0, 90, 180, 270):
            box = PageBox(700.0 if rot % 180 == 90 else 500.0,
                          500.0 if rot % 180 == 90 else 700.0,
                          ox_pt=30.0, oy_pt=40.0, rot=rot)
            x, y = synctex.to_rendered(box, 123.0, 456.0)
            back = synctex.to_synctex(box, x, y)
            self.assertAlmostEqual(back[0], 123.0, places=6,
                                   msg="rot=%d x" % rot)
            self.assertAlmostEqual(back[1], 456.0, places=6,
                                   msg="rot=%d y" % rot)

    def test_each_rotation_maps_the_corner(self):
        """Where the crop box's top-left corner ends up, per angle.

        test_rotation_round_trips composes _rotate with _unrotate and is
        blind by construction to an error made consistently in both, which
        is exactly the mistake a future edit would make. This pins the
        absolute answer instead. Crop is 500 wide x 700 tall throughout; at
        90 and 270 the rendered box is the swap of that.
        """
        crop_w, crop_h = 500.0, 700.0
        for rot, corner in ((0, (0.0, 0.0)),
                            (90, (crop_h, 0.0)),
                            (180, (crop_w, crop_h)),
                            (270, (0.0, crop_w))):
            swap = rot % 180 == 90
            box = PageBox(crop_h if swap else crop_w,
                          crop_w if swap else crop_h, rot=rot)
            self.assertEqual(synctex.to_rendered(box, 0.0, 0.0), corner,
                             "rot=%d" % rot)

    def test_probe_point_is_the_midpoint(self):
        box = PageBox(500.0, 700.0, ox_pt=30.0, oy_pt=40.0)
        # Probing the origin resolves to the wrong file on the real fixture;
        # the midpoint does not.
        self.assertEqual(synctex.probe_point(box, 10.0, 20.0, 50.0, 40.0),
                         (60.0, 70.0))

    def test_probe_point_at_keeps_the_x_the_reader_pressed(self):
        """The whole gain of a click over a target: which word was meant.
        A merged row is a line of text wide, so taking its middle would
        throw away the one axis the press is informative on."""
        box = PageBox(500.0, 700.0, ox_pt=0.0, oy_pt=0.0)
        rect = (10.0, 20.0, 210.0, 40.0)
        self.assertEqual(synctex.probe_point_at(box, rect, 180.0, 22.0),
                         (180.0, 30.0))

    def test_probe_point_at_takes_the_row_middle_in_y(self):
        """Where in the line's height the press landed says nothing, and the
        middle is the value measured 9 of 9 on the fixtures."""
        box = PageBox(500.0, 700.0)
        rect = (10.0, 20.0, 210.0, 40.0)
        for y in (20.0, 25.0, 33.3, 40.0):
            self.assertEqual(
                synctex.probe_point_at(box, rect, 100.0, y)[1], 30.0)

    def test_probe_point_at_is_kept_off_the_left_edge(self):
        """Probing at the left edge resolved 2 of 9 fixture rows to the
        wrong FILE -- the margin there belongs to an enclosing box. A reader
        clicking the first letter of a line must not reopen that."""
        box = PageBox(500.0, 700.0)
        rect = (10.0, 20.0, 210.0, 40.0)
        self.assertEqual(synctex.probe_point_at(box, rect, 10.0, 30.0)[0],
                         11.0)
        self.assertEqual(synctex.probe_point_at(box, rect, -50.0, 30.0)[0],
                         11.0)
        self.assertEqual(synctex.probe_point_at(box, rect, 210.0, 30.0)[0],
                         209.0)

    def test_probe_point_at_cannot_invert_on_a_hairline_span(self):
        """A one-point-wide span -- a lone punctuation mark -- would have
        the two insets cross if the inset were fixed at 1 pt."""
        box = PageBox(500.0, 700.0)
        rect = (100.0, 20.0, 101.0, 40.0)
        x, y = synctex.probe_point_at(box, rect, 100.5, 30.0)
        self.assertGreaterEqual(x, 100.0)
        self.assertLessEqual(x, 101.0)
        self.assertEqual(y, 30.0)

    def test_probe_point_at_agrees_with_probe_point_in_the_middle(self):
        """The two must not disagree about the same press: a click in the
        centre of a span is the case the old rectangle-only path assumed for
        every press."""
        box = PageBox(500.0, 700.0, ox_pt=30.0, oy_pt=40.0)
        rect = (10.0, 20.0, 210.0, 40.0)
        middle = ((rect[0] + rect[2]) / 2.0, (rect[1] + rect[3]) / 2.0)
        self.assertEqual(synctex.probe_point_at(box, rect, *middle),
                         synctex.probe_point(box, *rect))


class TestArguments(unittest.TestCase):

    def test_view_argument_has_exactly_three_fields(self):
        arg = synctex.view_argument(12, 1, "/doc/main.tex")
        self.assertEqual(arg.count(":"), 2)
        self.assertTrue(arg.startswith("12:1:"))

    def test_view_argument_floors_at_line_one(self):
        # Sublime's rowcol() is 0-based; a caller that forgets the +1 must
        # not produce "0:..." , which synctex answers for anyway.
        self.assertTrue(synctex.view_argument(0, 0, "a.tex").startswith("1:"))

    def test_edit_argument_packs_one_element(self):
        arg = synctex.edit_argument(2, 106.150528, 114.604866, "/doc/main.pdf")
        self.assertTrue(arg.startswith("2:106.150528:114.604866:/doc/main.pdf"))


class TestPathsSurviveTheBoundary(unittest.TestCase):
    """What the arguments do to a path that has already been translated.

    This is the shape of a bug that shipped and looked exactly like "the
    feature does nothing": win_to_wsl() produced /mnt/c/Users/..., and
    view_argument's os.path.normpath -- ntpath.normpath, on Windows --
    turned it into \\mnt\\c\\Users\\..., for which synctex answers
    "No tag for" with exit 0.

    Testing it on Linux needs the Windows os.path, because posixpath leaves
    a POSIX path alone and the test would pass against the broken code.
    """

    def windows(self):
        """synctex.py, running as it would inside Sublime on Windows."""
        import ntpath
        return unittest.mock.patch.object(synctex.os, "path", ntpath)

    def test_a_translated_path_is_passed_through_unchanged(self):
        wsl = "/mnt/c/Users/Franz-Eric Sill/Documents/thesis/main.tex"
        with self.windows():
            self.assertEqual(synctex.view_argument(951, 1, wsl),
                             "951:1:" + wsl)

    def test_the_same_for_the_edit_argument(self):
        wsl = "/mnt/c/Users/x y/main.pdf"
        with self.windows():
            arg = synctex.edit_argument(2, 106.150528, 114.604866, wsl)
        self.assertTrue(arg.endswith(":" + wsl), arg)

    def test_a_windows_path_is_passed_through_too(self):
        # The native-synctex case: no translation happened, and the drive
        # letter's colon must not be mistaken for a field separator by
        # anything on our side.
        native = r"C:\Users\x y\main.tex"
        with self.windows():
            self.assertEqual(synctex.view_argument(12, 1, native),
                             "12:1:" + native)


class TestMagicComments(unittest.TestCase):

    def test_root_and_output_directory(self):
        text = ("% !TEX root = ../thesis.tex\n"
                "%!TEX output_directory = build\n"
                "\\section{x}\n")
        found = synctex.magic_comments(text)
        self.assertEqual(found["root"], "../thesis.tex")
        self.assertEqual(found["output_directory"], "build")

    def test_spelling_variants(self):
        for line in ("%!TEX root = a.tex", "% !TEX  root=a.tex",
                     "  % !tex root = a.tex", "%! TEX root = a.tex"):
            self.assertEqual(synctex.magic_comments(line).get("root"),
                             "a.tex", line)

    def test_only_the_head_of_the_file_is_read(self):
        text = "\n" * (synctex.MAGIC_LINES + 1) + "% !TEX root = a.tex\n"
        self.assertEqual(synctex.magic_comments(text), {})

    def test_resolve_is_relative_to_the_declaring_file(self):
        root, out = synctex.resolve_magic(
            "/doc/chapters/one.tex",
            "% !TEX root = ../thesis\n% !TEX output_directory = ../build\n")
        self.assertEqual(root, os.path.normpath("/doc/thesis.tex"))
        self.assertEqual(out, os.path.normpath("/doc/build"))


class TestPdfCandidates(unittest.TestCase):

    def test_order(self):
        names = synctex.pdf_candidates(
            "/doc/chapters/one.tex", root="/doc/thesis.tex",
            output_dir="/doc/build")
        self.assertEqual(names[0], os.path.normpath("/doc/build/thesis.pdf"))
        self.assertEqual(names[1], os.path.normpath("/doc/thesis.pdf"))
        self.assertIn(os.path.normpath("/doc/chapters/one.pdf"), names)

    def test_override_wins(self):
        names = synctex.pdf_candidates("/doc/one.tex", override="/x/y.pdf")
        self.assertEqual(names[0], os.path.normpath("/x/y.pdf"))

    def test_relative_override_is_relative_to_the_tex(self):
        # What anyone would put in a .sublime-project. Resolved against the
        # plugin host's working directory it finds nothing at all.
        names = synctex.pdf_candidates("/doc/src/one.tex",
                                       override="../build/main.pdf")
        self.assertEqual(names[0], os.path.normpath("/doc/build/main.pdf"))

    def test_single_file_document(self):
        self.assertEqual(synctex.pdf_candidates("/doc/one.tex"),
                         [os.path.normpath("/doc/one.pdf")])


class TestSidecarsAndStaleness(unittest.TestCase):

    def test_finds_the_fixture_sidecar(self):
        self.assertEqual(synctex.newest_sidecar(MAIN),
                         os.path.join(FIXTURES, "main.synctex.gz"))

    def test_absent_is_none_not_a_guess(self):
        self.assertIsNone(synctex.newest_sidecar(
            os.path.join(FIXTURES, "no-such.pdf")))


# ------------------------------------------------------------ rule R

STALE = os.path.join(HERE, "fixtures", "stale")
#: Each fixture build's page count (build-stale-fixtures.py).
PAGES = {"pdftex2": 2, "pdftex2b": 2, "pdftex3": 3, "luatex2": 2,
         "xetex2": 2, "dvi2": 2, "dvi2b": 2, "dvi3": 3, "xdv2": 2,
         "xdv2b": 2, "xdv3": 3, "empty": 1}
T = 1796053500 * 10 ** 9            # a build's time, ns
S = 10 ** 9


def shape(folder, pdf, sidecar=None, log=None, pdf_at=0.0, sidecar_at=0.0):
    """A folder as a matrix row left it: doc.pdf from build `pdf`, the
    sidecar from build `sidecar` (default the same), TeX's log from build
    `log` (None: no log -- `latexmk -c`, or a split's out folder), the
    PDF's and the sidecar's mtimes `pdf_at` / `sidecar_at` seconds after T.
    The path of the new doc.pdf."""
    import shutil
    sidecar = sidecar or pdf
    os.makedirs(folder, exist_ok=True)
    target = os.path.join(folder, "doc.pdf")
    shutil.copyfile(os.path.join(STALE, pdf, "doc.pdf"), target)
    side = os.path.join(folder, "doc.synctex.gz")
    shutil.copyfile(os.path.join(STALE, sidecar, "doc.synctex.gz"), side)
    if log is not None:
        shutil.copyfile(os.path.join(STALE, log, "doc.log"),
                        os.path.join(folder, "doc.log"))
    for path, at in ((target, pdf_at), (side, sidecar_at)):
        ns = T + int(round(at * S))
        os.utime(path, ns=(ns, ns))
    return target


def judged(pdf, pages):
    """Rule R as the Viewer runs it: the build claimed as the file is now,
    its facts read at the claim, the shown page count `pages`."""
    st = os.stat(pdf)
    claim = (st.st_mtime_ns, st.st_size)
    facts = synctex.build_facts(pdf, claim) or (None, None)
    return synctex.verdict(synctex.newest_sidecar(pdf), pages,
                           st.st_mtime_ns, *facts)


SURE, HEDGE, FRESH = "sure", "hedge", "fresh"


class TestRuleR(unittest.TestCase):
    """Rule R over real TeX Live 2023 builds (tests/fixtures/stale), mixed
    and stamped as each matrix row measured it (the judge's matrix,
    stale-slack/rethink-judge.md). The probe's stale_probe.py drives the
    same shapes through the lines; these are the rule's own rows."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.mkdtemp(prefix="rule r ")
        synctex._facts.clear()
        synctex._receipts.clear()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def case(self, name, want, words=None, pages=None, **how):
        pdf = shape(os.path.join(self.tmp, name), **how)
        stale, said, sure = judged(pdf, pages or PAGES[how["pdf"]])
        got = SURE if stale and sure else HEDGE if stale else FRESH
        self.assertEqual(got, want, "%s: %r" % (name, said))
        if words is not None:
            self.assertEqual(said, words, name)
        return said

    # F1, F2: fresh direct builds; a clock step cannot matter to a receipt
    def test_f1_fresh_direct_builds(self):
        for build in ("pdftex2", "luatex2", "empty"):
            self.case(build, FRESH, "TeX's log says it wrote this PDF",
                      pdf=build, log=build, sidecar_at=0.0003)

    def test_f1_a_receipt_reads_no_clock(self):
        # A backward step of 3.1 s (the largest seen), and an hour: the
        # receipt matches, so the gap is never read.
        for at in (-3.1, -3600.0):
            self.case("step %s" % at, FRESH, pdf="pdftex2", log="pdftex2",
                      sidecar_at=at)

    def test_f1_after_c_and_f2_xelatex_go_by_age(self):
        self.case("c", FRESH, pdf="pdftex2", sidecar_at=-3.1)
        self.case("xe", FRESH, pdf="xetex2", log="xetex2",
                  sidecar_at=0.031)
        self.case("xe step", FRESH, pdf="xetex2", log="xetex2",
                  sidecar_at=-3.1)
        self.case("c 5.5", HEDGE, "SyncTeX data may be from an earlier "
                  "build: 5 seconds older than the PDF", pdf="pdftex2",
                  sidecar_at=-5.5)

    # F3: a DVI route converts after its sidecar
    def test_f3_large_dvi_builds_are_fresh(self):
        for build, gap in (("dvi2", 7.81), ("dvi2", 15.7), ("dvi2", 59.0),
                           ("xdv2", 5.06)):
            self.case("%s %s" % (build, gap), FRESH, pdf=build, log=build,
                      pdf_at=gap)

    # F4: a DVI rebuild in flight -- the next build's sidecar beside the
    # old PDF (X-CONVERTING)
    def test_f4_in_flight(self):
        self.case("more", SURE, "SyncTeX data is from another build: 3 "
                  "pages, this PDF has 2", pdf="dvi2", sidecar="dvi3",
                  log="dvi3", sidecar_at=12.0)
        self.case("same", FRESH, pdf="dvi2", sidecar="dvi2b", log="dvi2b",
                  sidecar_at=12.0)

    # F5: the converter re-run alone, a minute later
    def test_f5_reconvert_is_a_hedge(self):
        self.case("reconv", HEDGE, "SyncTeX data may be from an earlier "
                  "build: 1 minute older than the PDF", pdf="dvi2",
                  log="dvi2", pdf_at=61.88)

    # S1: a PDF copied in beside another build's sidecar
    def test_s1_pdftex_over_a_dvi_build(self):
        # 1-4, the attacks' copies (copy-pdfdvi, s-copy, ccp, ccp-p):
        # pages differ, after `latexmk -c`.
        for at in (9.99, 8.0):
            self.case("pages %s" % at, SURE, "SyncTeX data is from another "
                      "build: 2 pages, this PDF has 3", pdf="pdftex3",
                      sidecar="dvi2", pdf_at=at)
        # 5, 6: the same pages, later and EARLIER than the sidecar
        for at in (7.0, -7.3):
            self.case("writer %s" % at, SURE, "SyncTeX data was made for a "
                      "DVI build; pdfTeX wrote this PDF", pdf="pdftex2",
                      sidecar="dvi2", log="dvi2", pdf_at=at)
        self.case("lua", SURE, "SyncTeX data was made for a DVI build; "
                  "LuaTeX wrote this PDF", pdf="luatex2", sidecar="xdv2",
                  pdf_at=3.0)

    def test_s1_a_converter_pdf_pulled_in(self):
        # 7: within 60 s, silent (declared X-STALE-QUICKPULL); 8: later, a
        # hedge.
        self.case("quick", FRESH, pdf="dvi2b", sidecar="dvi2", log="dvi2",
                  pdf_at=5.6)
        self.case("late", HEDGE, "SyncTeX data may be from an earlier "
                  "build: 1 minute older than the PDF", pdf="dvi2b",
                  sidecar="dvi2", log="dvi2", pdf_at=62.5)

    def test_s1_pdftex_over_pdftex(self):
        # 9: after `-c` (no log), past 5 s: the age hedge
        self.case("after c", HEDGE, "SyncTeX data may be from an earlier "
                  "build: 6 seconds older than the PDF", pdf="pdftex2b",
                  sidecar="pdftex2", pdf_at=6.8)
        # 10-14: the log kept: the receipt, at any age, earlier too
        for at in (0.68, 7.63, -7.63, 0.63):
            self.case("receipt %s" % at, HEDGE, synctex.MAY_NOT_BELONG,
                      pdf="pdftex2b", sidecar="pdftex2", log="pdftex2",
                      pdf_at=at)
        # and a copy SHORTER than TeX wrote
        self.case("short", HEDGE, synctex.MAY_NOT_BELONG, pdf="pdftex2",
                  sidecar="pdftex2b", log="pdftex2b", pdf_at=1.0)

    # S2: latexmk -auxdir != -outdir: no log beside the out folder's pair
    def test_s2_split(self):
        for at in (7.47, 10.72):
            self.case("pdf %s" % at, HEDGE, pdf="pdftex2b",
                      sidecar="pdftex2", pdf_at=at)
        for pdf, sidecar in (("pdftex3", "pdftex2"), ("dvi3", "dvi2"),
                             ("xdv3", "xdv2")):
            self.case("pages %s" % pdf, SURE, pdf=pdf, sidecar=sidecar,
                      pdf_at=8.0)
        # 20-23: the same pages within 60 s on a DVI route: silent
        # (declared X-STALE-AUXSPLIT)
        for pdf, sidecar, at in (("dvi2b", "dvi2", 8.0),
                                 ("dvi2b", "dvi2", 17.3),
                                 ("dvi2b", "dvi2", 15.15),
                                 ("xdv2b", "xdv2", 8.86)):
            self.case("same %s %s" % (pdf, at), FRESH, pdf=pdf,
                      sidecar=sidecar, pdf_at=at)

    # S3: an incremental save keeps the first B bytes
    def test_s3_an_incremental_append_keeps_the_receipt(self):
        pdf = shape(os.path.join(self.tmp, "saved"), pdf="pdftex2",
                    log="pdftex2")
        with open(pdf, "ab") as f:
            f.write(b"\n1 0 obj\n<< >>\nendobj\nstartxref\n0\n%%EOF\n")
        self.assertEqual(judged(pdf, 2)[0], False)
        self.assertEqual(synctex.build_facts(pdf, (
            os.stat(pdf).st_mtime_ns, os.stat(pdf).st_size))[1],
            synctex.MATCH)

    # A failed or partial read is never a verdict
    def test_partial_reads_say_nothing(self):
        import gzip
        pdf = shape(os.path.join(self.tmp, "cut"), pdf="pdftex2b",
                    sidecar="pdftex2", log="pdftex2", pdf_at=0.5)
        side = synctex.newest_sidecar(pdf)
        data = open(side, "rb").read()
        with open(side, "wb") as f:
            f.write(data[:len(data) // 2])          # a truncated gzip
        self.assertIsNone(synctex.sidecar_facts(side))
        self.assertEqual(judged(pdf, 3)[0], False)  # no pages line either
        self.assertIsNone(judged(pdf, 3)[2])        # nothing was judged
        with gzip.open(side, "wb") as f:
            f.write(b"SyncTeX Version:1\nOutput:pdf\nContent:\n")
        self.assertIsNone(synctex.sidecar_facts(side), "no sheet")
        # the claim moved: no receipt, so the age arm (0.5 s: nothing)
        self.assertIsNone(synctex.build_facts(pdf, (1, 2)))

    def test_the_first_b_bytes_end_exactly_as_tex_ends_them(self):
        """The review's F2: a copy one byte longer than the receipt -- its
        first B bytes end in "%%EOF", its byte B the final newline -- is
        not that PDF. pdfTeX and LuaTeX end their PDF in b"%%EOF\\n"
        (every fixture build, measured)."""
        for build in ("pdftex2", "pdftex2b", "pdftex3", "luatex2", "empty"):
            with open(os.path.join(STALE, build, "doc.pdf"), "rb") as f:
                self.assertTrue(f.read().endswith(b"%%EOF\n"), build)
        pdf = shape(os.path.join(self.tmp, "longer"), pdf="pdftex2",
                    log="pdftex2", pdf_at=0.5)
        data = open(pdf, "rb").read()
        with open(pdf, "wb") as f:
            f.write(data[:200] + b" " + data[200:])     # B + 1 bytes
        os.utime(pdf, ns=(T + S // 2, T + S // 2))
        self.assertEqual(judged(pdf, 2)[1], synctex.MAY_NOT_BELONG)

    def test_a_sidecar_replaced_during_its_read_is_no_verdict(self):
        """A rename over the sidecar while it is read (the next build's):
        nothing from that read, nothing cached; the next read reads the new
        file (the re-stat after the read)."""
        pdf = shape(os.path.join(self.tmp, "rename"), pdf="pdftex2",
                    log="pdftex2")
        side = synctex.newest_sidecar(pdf)
        real = synctex._read_facts

        def replaced(path):
            facts = real(path)
            new = side + ".new"
            import shutil
            shutil.copyfile(os.path.join(STALE, "pdftex3",
                                         "doc.synctex.gz"), new)
            os.utime(new, ns=(T + S, T + S))
            os.replace(new, side)
            return facts
        with unittest.mock.patch.object(synctex, "_read_facts", replaced):
            self.assertIsNone(synctex.sidecar_facts(side))
        self.assertNotIn(side, synctex._facts)
        self.assertEqual(synctex.sidecar_facts(side)[:2], ("pdf", 3))

    def test_the_receipt_is_a_whole_line_naming_this_pdf(self):
        folder = os.path.join(self.tmp, "logs")
        pdf = shape(folder, pdf="pdftex2", log="pdftex2")
        log = os.path.join(folder, "doc.log")
        size = os.path.getsize(pdf)
        for text, want in (
                ("Output written on doc.pdf (2 pages, %d bytes).\n", size),
                ("Output written on build/doc.pdf (2 pages, %d bytes).\n",
                 size),
                ('Output written on "doc.pdf" (2 pages, %d bytes).\n', size),
                # TeX's 79-column wrap: no receipt rather than half of one
                ("Output written on /a/long/path/doc.pdf (2 pages, %d byt\n"
                 "es).\n", None),
                ("Output written on other.pdf (2 pages, %d bytes).\n", None),
                ("Output written on doc.pdf (2 pages).\n", None),
                ("Output written on doc.dvi (2 pages, %d bytes).\n", None)):
            with open(log, "w") as f:
                f.write("junk\n" + (text % size if "%d" in text else text))
            os.utime(log, ns=(T + len(text), T + len(text)))
            self.assertEqual(synctex.log_receipt(pdf), want, text)

    def test_the_head_marks(self):
        marks = {name: synctex.head_mark(os.path.join(STALE, name,
                                                      "doc.pdf"))
                 for name in PAGES}
        self.assertEqual({n for n, m in marks.items() if m == "pdfTeX"},
                         {"pdftex2", "pdftex2b", "pdftex3", "empty"})
        self.assertEqual({n for n, m in marks.items() if m == "LuaTeX"},
                         {"luatex2"})
        self.assertIsNone(synctex.head_mark(os.path.join(self.tmp, "no")))

    def test_the_sidecar_is_read_once_per_version(self):
        """C1: one inflate per sidecar version, however many lookups."""
        pdf = shape(os.path.join(self.tmp, "c1"), pdf="pdftex2",
                    log="pdftex2")
        side = synctex.newest_sidecar(pdf)
        real, reads = synctex._read_facts, []

        def counted(path):
            reads.append(path)
            return real(path)
        with unittest.mock.patch.object(synctex, "_read_facts", counted):
            for _ in range(3):
                judged(pdf, 2)
            os.utime(side, ns=(T + S, T + S))       # a new version
            judged(pdf, 2)
        self.assertEqual(len(reads), 2)

    def test_the_last_sheet_across_chunks(self):
        """`{N` lines split by the inflate's chunks still give the last."""
        import gzip
        side = os.path.join(self.tmp, "big.synctex.gz")
        body = ["SyncTeX Version:1", "Output:dvi", "Content:"]
        for n in range(1, 400):
            body += ["{%d" % n, "x" * 4000, "}%d" % n]
        with gzip.open(side, "wb") as f:
            f.write(("\n".join(body + ["Postamble:"]) + "\n").encode())
        with unittest.mock.patch.object(synctex, "_CHUNK", 7001):
            self.assertEqual(synctex.sidecar_facts(side)[:2], ("dvi", 399))

    def test_the_words_of_every_form(self):
        said = "SyncTeX data is from another build: 3 pages, this PDF has 2"
        self.assertEqual(synctex.stale_words(synctex.NOTE, True, said),
                         "  (%s)" % said)
        self.assertEqual(synctex.stale_words(synctex.LIST, True, said),
                         "  (%s -- links may be off)" % said)
        self.assertEqual(synctex.stale_words(synctex.STATUS, True, said,
                                             True), "STALE: " + said)
        self.assertEqual(synctex.stale_words(synctex.STATUS, True, "x"),
                         "MAYBE STALE: x")
        self.assertEqual(synctex.stale_words(synctex.STATUS, False, "x"),
                         "fresh: x")
        self.assertEqual(synctex.stale_words(synctex.STATUS, False, "x",
                                             None), "not judged: x")
        self.assertEqual(synctex.stale_words(synctex.NOTE, False, said), "")
        self.assertIn("1 page,", synctex.verdict(
            shape(os.path.join(self.tmp, "one"), pdf="pdftex2",
                  sidecar="empty").replace("doc.pdf", "doc.synctex.gz"),
            2, T)[1])


class TestInputPath(unittest.TestCase):

    def test_existing_path_is_normalised(self):
        recorded = os.path.join(FIXTURES, ".", "chapter.tex")
        self.assertEqual(synctex.input_path(recorded, MAIN), CHAPTER_TEX)

    def test_moved_document_falls_back_to_the_pdf_directory(self):
        # The Input: field is the path recorded at build time and does not
        # follow a moved PDF.
        self.assertEqual(
            synctex.input_path("/somewhere/that/never/existed/chapter.tex",
                               MAIN),
            CHAPTER_TEX)

    def test_a_copied_project_opens_its_own_source(self):
        """Both files exist; the one beside this PDF is the one being read.

        A second checkout, a backup, a synced folder: the recorded path is
        the other copy's, and following it opens the right line of the wrong
        tree -- edits go somewhere that is never rebuilt, with nothing on
        screen to say so.
        """
        import shutil
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            for name in ("main.pdf", "main.synctex.gz", "chapter.tex"):
                shutil.copy(os.path.join(FIXTURES, name), d)
            copied = os.path.join(d, "main.pdf")
            # CHAPTER_TEX exists, and is what synctex would report.
            self.assertEqual(synctex.input_path(CHAPTER_TEX, copied),
                             os.path.join(d, "chapter.tex"))

    def test_an_out_of_tree_build_still_uses_the_recorded_path(self):
        # PDF in build/, sources beside it in the parent: no sibling exists,
        # so the recorded path is the only answer and must survive.
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            build = os.path.join(d, "build")
            os.mkdir(build)
            pdf = os.path.join(build, "main.pdf")
            open(pdf, "wb").close()
            self.assertEqual(synctex.input_path(CHAPTER_TEX, pdf),
                             CHAPTER_TEX)

    def test_unfindable_is_none(self):
        self.assertIsNone(synctex.input_path("/nope/nothing.tex", MAIN))


# ------------------------------------------------------- against the binary

def run_synctex(*args):
    argv = list(SYNCTEX.argv) + [str(a) for a in args]
    p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return (p.returncode, p.stdout.decode("utf-8", "replace"),
            p.stderr.decode("utf-8", "replace"))


def view(tex, line, pdf):
    rc, out, err = run_synctex("view", "-i",
                               synctex.view_argument(line, 1, tex),
                               "-o", pdf)
    return synctex.parse_view(out)


@needs_synctex
class TestAgainstTheBinary(unittest.TestCase):

    def test_forward_search_finds_the_right_page(self):
        # chapter.tex is \\input from main.tex after a \\clearpage, so this
        # is the multi-file case as well as the page one.
        self.assertEqual(view(CHAPTER_TEX, 5, MAIN)[0].page, 2)
        self.assertEqual(view(CHAPTER_TEX, 10, MAIN)[0].page, 3)
        self.assertEqual(view(MAIN_TEX, 12, MAIN)[0].page, 1)

    def test_a_section_query_returns_one_deduplicated_record(self):
        # \\section{Beta} is chapter.tex line 3, and synctex prints its
        # record twice.
        self.assertEqual(len(view(CHAPTER_TEX, 3, MAIN)), 1)

    def test_line_numbers_round_trip_with_no_offset(self):
        for tex, line in ((CHAPTER_TEX, 5), (CHAPTER_TEX, 10),
                          (MAIN_TEX, 12), (MAIN_TEX, 16)):
            record = view(tex, line, MAIN)[0]
            rc, out, err = run_synctex(
                "edit", "-o", synctex.edit_argument(record.page, record.x,
                                                    record.y, MAIN))
            hits = synctex.parse_edit(out)
            self.assertTrue(hits, "no edit record for %s:%d" % (tex, line))
            self.assertEqual(hits[0].line, line,
                             "%s:%d came back as %d" % (tex, line,
                                                        hits[0].line))
            self.assertEqual(synctex.input_path(hits[0].path, MAIN), tex)

    def test_an_unknown_file_is_reported_as_such(self):
        rc, out, err = run_synctex("view", "-i", "1:1:/nope/absent.tex",
                                   "-o", MAIN)
        self.assertEqual(synctex.parse_view(out), [])
        self.assertIsNotNone(synctex.no_tag(out))

    def test_a_missing_sidecar_is_silent_and_must_be_stat_ed(self):
        # The whole reason the viewer checks for the file itself: this is
        # exit 0, empty stderr, and a stdout that parses to nothing.
        rc, out, err = run_synctex("view", "-i",
                                   synctex.view_argument(1, 1, MAIN_TEX),
                                   "-o", os.path.join(FIXTURES, "absent.pdf"))
        self.assertEqual(synctex.parse_view(out), [])
        self.assertIsNone(synctex.newest_sidecar(
            os.path.join(FIXTURES, "absent.pdf")))


def pgm(pdf, page, width):
    """Render one page grey and return (w, h, pixels)."""
    argv = list(MUPDF.tools["mutool"].argv) + [
        "draw", "-F", "pgm", "-o", "-", "-w", str(width),
        MUPDF.path(pdf), str(page)]
    p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    magic, dims, _depth, pixels = p.stdout.split(b"\n", 3)
    assert magic == b"P5", magic
    w, h = (int(v) for v in dims.split())
    return w, h, pixels


def ink(pixels, w, h, x0, y0, x1, y1):
    """Count inked pixels in a rectangle, clipped to the raster."""
    x0, y0 = max(0, int(x0)), max(0, int(y0))
    x1, y1 = min(w, int(x1)), min(h, int(y1))
    total = 0
    for y in range(y0, y1):
        row = pixels[y * w:(y + 1) * w]
        total += sum(1 for x in range(x0, x1) if row[x] < 250)
    return total


def baseline_rule(record):
    """The same record read the wrong way: `y` as the box top.

    Kept as a function because every assertion below is only worth anything
    if it rejects this. It is not a strawman -- it is the rule the plan
    carried until the pixels were looked at, and it is 8 pt out, which is
    about one line.
    """
    return synctex.ViewRecord(record.page, record.x, record.y, record.h,
                              record.y + record.H, record.W, record.H)


@needs_synctex
@needs_mupdf
class TestBandLandsOnInk(unittest.TestCase):
    """The measurement, not the argument: predict the band, look at pixels.

    Two assertions per line. The band must contain ink, and the 4 px strip
    immediately above it must be clear -- 4 px because consecutive lines of
    the fixture's 10 pt text are ~13 px apart at this width, so the strip
    fits in the interline gap for a correct band and lands inside the glyphs
    for one that is a line-height low.

    Measured on all four upright cases: 0-3 inked pixels in that strip for
    `v - H`, and 356-808 for `y`.
    """

    WIDTH = 1600
    CLEAR = 8               # ink tolerated in the strip: antialiasing only

    def strip_above(self, pdf, page, rect):
        x, y, w, _h = rect
        raster_w, raster_h, pixels = pgm(pdf, page, self.WIDTH)
        return ink(pixels, raster_w, raster_h, x, y - 4, x + w, y)

    def check(self, pdf, tex, line, expect_page=None):
        records = view(tex, line, pdf)
        self.assertTrue(records, "no record for %s:%d" % (tex, line))
        record = records[0]
        if expect_page is not None:
            self.assertEqual(record.page, expect_page)
        box = MUPDF.geometry(pdf)[record.page - 1]
        rect = synctex.record_rect(record, box, self.WIDTH)
        self.assertIsNotNone(rect)
        x, y, w, h = rect
        raster_w, raster_h, pixels = pgm(pdf, record.page, self.WIDTH)
        self.assertGreater(ink(pixels, raster_w, raster_h, x, y, x + w, y + h),
                           0, "%s:%d predicted an empty band at %r"
                              % (os.path.basename(tex), line, rect))
        self.assertLessEqual(
            self.strip_above(pdf, record.page, rect), self.CLEAR,
            "%s:%d has ink directly above the band -- the band sits low, "
            "which is what reading y as the box top looks like"
            % (os.path.basename(tex), line))
        return record, box, rect

    def test_plain_page(self):
        self.check(MAIN, MAIN_TEX, 12, expect_page=1)
        self.check(MAIN, CHAPTER_TEX, 10, expect_page=3)

    def test_second_line_of_a_paragraph(self):
        # chapter.tex line 7 sits below line 5's paragraph, so the clear
        # strip is a real constraint here rather than a vacuous one.
        self.check(MAIN, CHAPTER_TEX, 7, expect_page=2)

    def test_inset_cropbox(self):
        # Without the CropBox offset this band is ~200 px too low: still on
        # the page, plausible, and wrong.
        self.check(CROPPED, CROPPED_TEX, 16)

    def test_the_baseline_rule_would_fail_this_test(self):
        """Guard the guard: the wrong rule must actually be caught here."""
        for pdf, tex, line in ((MAIN, MAIN_TEX, 12), (MAIN, CHAPTER_TEX, 7),
                               (CROPPED, CROPPED_TEX, 16)):
            record = view(tex, line, pdf)[0]
            box = MUPDF.geometry(pdf)[record.page - 1]
            rect = synctex.record_rect(baseline_rule(record), box, self.WIDTH)
            self.assertGreater(
                self.strip_above(pdf, record.page, rect), 100,
                "%s:%d -- the y-as-top band passes the ink check, so the "
                "check proves nothing" % (os.path.basename(tex), line))


@needs_synctex
@needs_mupdf
class TestRotatedPage(unittest.TestCase):
    """/Rotate 90, checked against its own unrotated twin.

    rotated.pdf and cropped.pdf hold the same typeset line with the same
    inset CropBox; only /Rotate differs, and synctex is blind to page
    attributes, so both queries below return byte-identical records. (Line 16
    is a different *source* line in each file -- the comment headers differ by
    one line -- but both resolve to the one line the CropBox leaves visible,
    which is what is being pinned.) So the rotated band must be exactly the
    unrotated band turned a quarter turn inside the crop box.
    That is stronger than an ink test on the rotated raster, where "the strip
    above the line" is a strip beside it and the interline gap is not where
    the check would look.
    """

    def test_identical_records(self):
        upright = view(CROPPED_TEX, 16, CROPPED)[0]
        rotated = view(ROTATED_TEX, 16, ROTATED)[0]
        self.assertEqual(upright.key()[1:], rotated.key()[1:])

    def test_band_is_the_upright_band_turned(self):
        upright = view(CROPPED_TEX, 16, CROPPED)[0]
        rotated = view(ROTATED_TEX, 16, ROTATED)[0]
        up_box = MUPDF.geometry(CROPPED)[0]
        rot_box = MUPDF.geometry(ROTATED)[0]
        self.assertEqual(rot_box.rot, 90)
        # One pixel per point on each, so the two rects are comparable.
        x, y, w, h = synctex.record_rect(upright, up_box, int(up_box.w_pt))
        got = synctex.record_rect(rotated, rot_box, int(rot_box.w_pt))
        expected = (up_box.h_pt - (y + h), x, h, w)
        for a, b in zip(got, expected):
            self.assertAlmostEqual(a, b, places=3)



# ===================================================== findpdf (design rev 3.1)
#
# Rows SL1-SL6 of ~/.claude-scratch/pdfpane/findpdf/design.md, section 16:
# the shared pass, rule L, the respelling and the map, rule O, the jump's
# argument and a main file's head. Fixtures are written here, in folders
# whose names have spaces; SL5's real synctex rows build their PDFs with
# pdflatex where it is installed. The revert that turns each red is in
# docs/PLAN.md's findpdf section.

import gzip
import ntpath
import posixpath
import shutil
import tempfile

PDFLATEX = shutil.which("pdflatex")


def write_sidecar(path, inputs, compressed=True, kind="pdf", sheets=2,
                  filler=0):
    """A sidecar with `inputs` ((tag, name) or raw bytes lines): the first
    before Content:, the rest mid-file between the sheets, as TeX writes an
    \\include's."""
    lines = [b"SyncTeX Version:1"]
    rest = []
    for i, item in enumerate(inputs):
        line = item if isinstance(item, bytes) else (
            "Input:%d:%s" % item).encode("utf-8")
        (lines if i == 0 else rest).append(line)
    lines += [b"Output:" + kind.encode(), b"Magnification:1000",
              b"Content:"]
    for n in range(1, sheets + 1):
        lines.append(b"{%d" % n)
        lines.append(b"x" * filler)
        if rest:
            lines.append(rest.pop(0))
        lines.append(b"}%d" % n)
    lines += rest + [b"Postamble:", b"Count:1"]
    data = b"\n".join(lines) + b"\n"
    opener = gzip.open if compressed else open
    with opener(path, "wb") as f:
        f.write(data)
    return path


class _Tmp(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="find pdf ")
        synctex._facts.clear()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        synctex._facts.clear()

    def touch(self, *parts):
        path = os.path.join(self.tmp, *parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write("x")
        return path


class TestSL1TheSharedPass(_Tmp):
    """SL1: rule R's one pass collects the Inputs too."""

    def test_mid_file_inputs_both_forms(self):
        for compressed, name in ((True, "a.synctex.gz"), (False,
                                                          "a.synctex")):
            side = write_sidecar(os.path.join(self.tmp, name), [
                (1, "/p q/./main.tex"), (2, "/usr/x/report.cls"),
                (9, "/p q/build/main.aux"), (12, "/p q/./chapters/ch1.tex")],
                compressed=compressed, sheets=3)
            inputs = synctex.sidecar_inputs(side)
            self.assertEqual(inputs.names, ((1, "/p q/./main.tex"),
                                            (12, "/p q/./chapters/ch1.tex")),
                             name)
            self.assertEqual((inputs.main, inputs.cwd),
                             ("/p q/./main.tex", "/p q"))
            self.assertEqual(synctex.sidecar_facts(side)[:2], ("pdf", 3))

    def test_a_line_across_the_chunk_boundary(self):
        side = write_sidecar(os.path.join(self.tmp, "b.synctex.gz"), [
            (1, "/r/./main.tex"), (7, "/r/./a long chapter name.tex")],
            filler=50)
        with unittest.mock.patch.object(synctex, "_CHUNK", 37):
            inputs = synctex.sidecar_inputs(side)
        self.assertIn((7, "/r/./a long chapter name.tex"), inputs.names)

    def test_truncated_and_moved_give_none(self):
        side = write_sidecar(os.path.join(self.tmp, "c.synctex.gz"), [
            (1, "/r/./main.tex")], filler=5000)
        with open(side, "rb") as f:
            data = f.read()
        with open(side, "wb") as f:
            f.write(data[:len(data) // 2])
        self.assertIsNone(synctex.sidecar_inputs(side))
        side = write_sidecar(os.path.join(self.tmp, "d.synctex.gz"), [
            (1, "/r/./main.tex")])
        real = synctex._read_facts

        def moved(path):
            found = real(path)
            os.utime(path, ns=(1, 1))
            return found
        with unittest.mock.patch.object(synctex, "_read_facts", moved):
            self.assertIsNone(synctex.sidecar_inputs(side))

    def test_one_gzip_open_serves_rule_r_and_the_look(self):
        side = write_sidecar(os.path.join(self.tmp, "e.synctex.gz"), [
            (1, "/r/./main.tex"), (5, "/r/./ch.tex")])
        opened = []
        real = gzip.open

        def counted(*args, **kwargs):
            opened.append(args[0])
            return real(*args, **kwargs)
        with unittest.mock.patch.object(synctex.gzip, "open", counted):
            self.assertEqual(synctex.sidecar_facts(side)[:2], ("pdf", 2))
            self.assertEqual(synctex.sidecar_inputs(side).names[-1],
                             (5, "/r/./ch.tex"))
            synctex.verdict(side, None, None)
        self.assertEqual(opened, [side])


def model(folders, fold):
    """A file system as listings: {folder: [names]}; `fold` its case rule.
    names_the_pdf's lexists and scandir answer from it."""
    def key(path):
        return path.casefold() if fold else path

    files = set()
    for folder, names in folders.items():
        for name in names:
            files.add(key(posixpath.join(folder, name)))
        files.add(key(folder))

    class _Entry:
        def __init__(self, name):
            self.name = name

    class _Listing(list):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def scandir(folder):
        for f, names in folders.items():
            if key(f) == key(folder):
                return _Listing(_Entry(n) for n in names)
        raise FileNotFoundError(folder)

    def lexists(path):
        return key(path) in files

    def names(a, b):
        from savenet import names_the_pdf
        return names_the_pdf(a, b, path=posixpath, scandir=scandir,
                             lexists=lexists)
    return names


def inputs_of(*names):
    return synctex.Inputs([(i + 1, n) for i, n in enumerate(names)],
                          main=names[0] if names else None)


class TestSL1SingleFlight(_Tmp):
    """C26: two askers of one version at once (the look and a forward
    search's rule R): one read, both answered by it."""

    def test_one_read_for_two_askers(self):
        import threading
        side = write_sidecar(os.path.join(self.tmp, "f.synctex.gz"), [
            (1, "/r/./main.tex"), (5, "/r/./ch.tex")])
        real, reads = synctex._read_facts, []
        inside, go = threading.Event(), threading.Event()

        def slow(path):
            reads.append(path)
            inside.set()
            go.wait(10)
            return real(path)
        got = []
        with unittest.mock.patch.object(synctex, "_read_facts", slow):
            first = threading.Thread(
                target=lambda: got.append(synctex.sidecar_inputs(side)))
            first.start()
            inside.wait(10)
            second = threading.Thread(
                target=lambda: got.append(synctex.sidecar_facts(side)))
            second.start()
            second.join(0.3)
            go.set()
            first.join(10)
            second.join(10)
        self.assertEqual(len(reads), 1)
        self.assertEqual(len(got), 2)
        self.assertTrue(all(g is not None for g in got))


class TestSL2RuleL(_Tmp):
    """SL2: exact identity only."""

    def test_dotdot_lists(self):
        tex = self.touch("rel", "shared", "s.tex")
        self.touch("rel", "doc", "main.tex")
        inputs = inputs_of(os.path.join(self.tmp, "rel", "doc", ".",
                                        "main.tex"),
                           os.path.join(self.tmp, "rel", "doc", "..",
                                        "shared", "s.tex"))
        self.assertEqual(synctex.input_lists(inputs, tex, "/x.synctex.gz",
                                             windows=False), synctex.LISTS)
        # Resolved by rule L itself (normpath), not left to the comparer.
        exact = lambda a, b: "exact" if a == b else "not"   # noqa: E731
        self.assertEqual(synctex.input_lists(inputs, tex, "/x.synctex.gz",
                                             windows=False, names=exact),
                         synctex.LISTS)

    def test_a_case_alias_lists_only_where_the_file_system_folds(self):
        inputs = inputs_of("/p/main.tex", "/p/chapters/Ch1.tex")
        folding = model({"/p": ["main.tex", "chapters"],
                         "/p/chapters": ["ch1.tex"]}, fold=True)
        self.assertEqual(synctex.input_lists(
            inputs, "/p/chapters/ch1.tex", "/s", posixpath, False,
            folding), synctex.LISTS)
        both = model({"/p": ["main.tex", "chapters"],
                      "/p/chapters": ["ch1.tex", "Ch1.tex"]}, fold=False)
        self.assertEqual(synctex.input_lists(
            inputs, "/p/chapters/ch1.tex", "/s", posixpath, False, both),
            synctex.NOT_LISTED)

    def test_a_relative_input_is_skipped(self):
        tex = self.touch("proj", "chapters", "ch1.tex")
        here = os.getcwd()
        os.chdir(os.path.join(self.tmp, "proj"))
        try:
            inputs = inputs_of("main.tex", "chapters/ch1.tex")
            self.assertEqual(synctex.input_lists(inputs, tex, "/s",
                                                 windows=False),
                             synctex.NOT_LISTED)
        finally:
            os.chdir(here)

    def test_a_moved_project_does_not_list(self):
        tex = self.touch("moved two", "chapters", "ch1.tex")
        inputs = inputs_of(os.path.join(self.tmp, "orig two", ".",
                                        "main.tex"),
                           os.path.join(self.tmp, "orig two", ".",
                                        "chapters", "ch1.tex"))
        self.assertEqual(synctex.input_lists(inputs, tex, "/s",
                                             windows=False),
                         synctex.NOT_LISTED)

    def test_folded_is_unknown(self):
        inputs = inputs_of("/p/main.tex", "/p/chapters/Ch1.tex")
        self.assertEqual(synctex.input_lists(
            inputs, "/p/chapters/ch1.tex", "/s", posixpath, False,
            lambda a, b: "folded"), synctex.UNKNOWN)
        self.assertEqual(synctex.input_lists(None, "/p/a.tex", "/s"),
                         synctex.UNKNOWN)


class TestSL3TheMapAndTheRespelling(unittest.TestCase):
    """SL3: input_host_path and respell, by Windows' rules (ntpath)."""

    def test_the_map(self):
        host = synctex.input_host_path
        self.assertEqual(host("/mnt/c/Users/a b/x.tex", r"C:\b\m.synctex.gz",
                              windows=True), r"C:\Users\a b\x.tex")
        self.assertEqual(host("C:/a b/x.tex", r"C:\b\m.synctex.gz",
                              windows=True), "C:/a b/x.tex")
        one = host("/home/u/t/ch.tex",
                   r"\\wsl.localhost\Ubuntu\home\u\t\m.synctex.gz",
                   windows=True)
        two = host("/home/u/t/ch.tex",
                   r"\\wsl$\ubuntu\home\u\t\m.synctex.gz", windows=True)
        self.assertEqual(synctex.host_normal(one, ntpath),
                         synctex.host_normal(two, ntpath))
        self.assertIsNone(host("/home/u/ch.tex", r"C:\b\m.synctex.gz",
                               windows=True))
        self.assertIsNone(host("chapters/ch.tex", r"C:\b\m.synctex.gz",
                               windows=True))

    def test_a_wsl_dollar_tex_is_its_localhost_tab(self):
        self.assertEqual(
            synctex.respell(r"\\wsl$\Ubuntu\home\u\ch.tex"),
            synctex.respell(r"\\wsl.localhost\Ubuntu\home\u\ch.tex"))
        self.assertEqual(synctex.respell(r"c:\x\a.tex"), r"C:\x\a.tex")

    def test_the_tex_is_respelled_too(self):
        """Respell only the Input, and the two WSL spellings read as two
        files (names_the_pdf compares the share's spelling)."""
        inputs = inputs_of("/home/u/t/./main.tex", "/home/u/t/./ch.tex")
        exact = lambda a, b: "exact" if a == b else "not"   # noqa: E731
        self.assertEqual(synctex.input_lists(
            inputs, r"\\wsl$\Ubuntu\home\u\t\ch.tex",
            r"\\wsl.localhost\Ubuntu\home\u\t\main.synctex.gz", ntpath,
            True, exact), synctex.LISTS)


class TestSL4RuleO(_Tmp):
    """SL4: the main file, absolute or not, gone only with proof."""

    def test_an_absolute_main_after_the_rename_is_gone(self):
        folder = os.path.join(self.tmp, "abs main")
        self.touch("abs main", "thesis.tex")
        inputs = synctex.Inputs([(1, os.path.join(folder, "main.tex"))],
                                main=os.path.join(folder, "main.tex"),
                                cwd=None)
        main = synctex.main_path(inputs, "/s", windows=False)
        self.assertEqual(main, os.path.join(folder, "main.tex"))
        self.assertEqual(synctex.main_state(main), synctex.GONE)

    def test_a_dot_main_is_gone_and_a_present_one_present(self):
        folder = os.path.join(self.tmp, "stale cap")
        self.touch("stale cap", "thesis.tex")
        inputs = synctex.Inputs([], main=folder + "/./main.tex",
                                cwd=folder)
        main = synctex.main_path(inputs, "/s", windows=False)
        self.assertEqual(synctex.main_state(main), synctex.GONE)
        inputs = synctex.Inputs([], main=folder + "/./thesis.tex",
                                cwd=folder)
        self.assertEqual(synctex.main_state(synctex.main_path(
            inputs, "/s", windows=False)), synctex.PRESENT)

    def test_a_relative_main_joins_the_working_folder(self):
        folder = os.path.join(self.tmp, "rel main")
        inputs = synctex.Inputs([(5, folder + "/./chapters/ch1.tex")],
                                main="main.tex", cwd=folder)
        self.assertEqual(synctex.main_path(inputs, "/s", windows=False),
                         os.path.join(folder, "main.tex"))
        inputs = synctex.Inputs([(5, folder + "/chapters/ch1.tex")],
                                main="main.tex", cwd=None)
        self.assertIsNone(synctex.main_path(inputs, "/s", windows=False))
        self.assertEqual(synctex.main_state(None), synctex.UNKNOWN)

    def test_an_unlistable_folder_is_unknown(self):
        main = os.path.join(self.tmp, "gone folder", "main.tex")
        self.assertEqual(synctex.main_state(main), synctex.UNKNOWN)

    def test_the_cwd_is_the_first_input_with_a_dot(self):
        side = write_sidecar(os.path.join(self.tmp, "w.synctex.gz"), [
            (1, "main.tex"), (2, "/usr/share/x.cls"),
            (3, "/w d/./sub/a.tex"), (4, "/other/./b.tex")])
        inputs = synctex.sidecar_inputs(side)
        self.assertEqual((inputs.main, inputs.cwd), ("main.tex", "/w d"))


def _build(folder, main_body, files):
    """pdflatex -synctex=1 in `folder` (made), the files written first."""
    os.makedirs(folder, exist_ok=True)
    for name, body in files.items():
        path = os.path.join(folder, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(body)
    with open(os.path.join(folder, "main.tex"), "w") as f:
        f.write(main_body)
    subprocess.run([PDFLATEX, "-synctex=1", "-interaction=nonstopmode",
                    "main.tex"], cwd=folder, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, timeout=120)
    return os.path.join(folder, "main.pdf")


@unittest.skipIf(PDFLATEX is None or SYNCTEX is None,
                 "pdflatex or synctex not available")
class TestSL5TheJumpsArgument(unittest.TestCase):
    """SL5: today's argument when it names an Input, else the first
    matching Input's literal; with the real synctex."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="jump pdf ")
        doc = "\\documentclass{article}\n\\begin{document}\n%s\n" \
              "\\end{document}\n"
        cls.rel = _build(os.path.join(cls.tmp, "rel", "doc"),
                         doc % "Main.\n\\input{../shared/s}",
                         {"../shared/s.tex": "Shared text.\n"})
        cls.twice = _build(os.path.join(cls.tmp, "twice dir"),
                           doc % "FIRST: \\input{sec}\n\\newpage\n"
                           "SECOND: \\input{./sub/../sec}",
                           {"sec.tex": "Section text.\n", "sub/x": ""})
        cls.thesis = _build(os.path.join(cls.tmp, "thesis dir"),
                            doc % "\\input{chapters/ch1}",
                            {"chapters/ch1.tex": "Chapter one.\n"})

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def spelling(self, pdf, tex):
        side = synctex.newest_sidecar(pdf)
        return synctex.jump_spelling(synctex.sidecar_inputs(side), tex, tex,
                                     side, windows=False)

    def page(self, pdf, name):
        out = run_synctex("view", "-i", "1:1:%s" % name, "-o", pdf)[1]
        if synctex.no_tag(out):
            return None
        records = synctex.parse_view(out)
        return records[0].page if records else None

    def test_the_thesis_keeps_todays_argument(self):
        tex = os.path.join(self.tmp, "thesis dir", "chapters", "ch1.tex")
        self.assertEqual(self.spelling(self.thesis, tex), tex)
        self.assertEqual(self.page(self.thesis, tex), 1)

    def test_a_dotdot_input_gets_its_literal_and_lands(self):
        tex = os.path.join(self.tmp, "rel", "shared", "s.tex")
        got = self.spelling(self.rel, tex)
        self.assertIn("/../shared/s.tex", got)
        self.assertIsNone(self.page(self.rel, tex))        # today: no tag
        self.assertEqual(self.page(self.rel, got), 1)

    def test_t2_keeps_todays_argument_and_page(self):
        tex = os.path.join(self.tmp, "twice dir", "sec.tex")
        self.assertEqual(self.spelling(self.twice, tex), tex)
        self.assertEqual(self.page(self.twice, tex), 1)

    def test_no_match_gives_todays(self):
        tex = os.path.join(self.tmp, "elsewhere", "x.tex")
        self.assertEqual(self.spelling(self.thesis, tex), tex)

    def test_a_case_alias_gets_its_literal_on_a_folding_model(self):
        inputs = inputs_of("/p/./main.tex", "/p/./chapters/Ch1.tex")
        folding = model({"/p": ["main.tex", "chapters"],
                         "/p/chapters": ["ch1.tex"]}, fold=True)
        self.assertEqual(synctex.jump_spelling(
            inputs, "/p/chapters/ch1.tex", "/p/chapters/ch1.tex", "/s",
            posixpath, False, folding), "/p/./chapters/Ch1.tex")


class TestSL6AMainFile(unittest.TestCase):
    """SL6: `\\documentclass` at a line's start in the first 4 KB, comment
    lines skipped."""

    def test_the_head(self):
        main = synctex.is_main_file
        self.assertTrue(main("\\documentclass{report}\n"))
        self.assertTrue(main("%% a header\n  \\documentclass[12pt,a4paper]"
                             "{article}\n"))
        self.assertFalse(main("% \\documentclass{article}\n\\chapter{x}"))
        self.assertFalse(main("%\\documentclass{article}\n"))
        self.assertFalse(main("\\chapter{One}\n"))
        self.assertFalse(main("%" * 4100 + "\n\\documentclass{article}"))
        self.assertFalse(main("x" * 4096 + "\n\\documentclass{article}"))


if __name__ == "__main__":
    unittest.main()

"""Precise jumps, the reads and the lookups (design rev 2.1,
~/.claude-scratch/pdfpane/precise-jumps/design.md §2-§6): rows J1-J8c, P1,
P2, S2, S7, S8, S9, S11, T1-T8. The viewer's rows are
tools/harness/jumps_probe.py. And outline-foreign's (design rev 2,
~/.claude-scratch/pdfpane/outline-foreign/design.md §6): F1-F6, F10, F12
(TestForeignOutline; generated tests/fixtures/outline_cases.py).

Every mutool row runs on both mutools: 1.23.10 on PATH, and 1.28.5 where
PDFPANE_MUTOOL_WIN names it (a row says so when it did not run there). The
fixtures are generated (tests/fixtures/dest_cases.py) into a folder whose
name has a space. Each docstring ends with its revert.
"""

import os
import shutil
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "core"))
sys.path.insert(0, os.path.join(HERE, "fixtures"))

import renderer as R                                    # noqa: E402
import dest_cases                                       # noqa: E402
import outline_cases                                    # noqa: E402
from test_undo_scripts import LOCAL, WIN                # noqa: E402

OUTLINE = os.path.join(HERE, "fixtures", "outline.pdf")
TOOLS = [("1.23.10", LOCAL)] + ([("1.28.5", WIN)] if WIN else [])
if WIN is None:
    print("test_jumps: PDFPANE_MUTOOL_WIN unset -- the mutool rows ran on "
          "1.23.10 only")
INF = float("inf")


def _read(lines):
    return R._read_outline(lines + ["OUTLINE-END"])


def by_title(entries):
    return {entry[1]: entry for entry in entries}


@unittest.skipIf(LOCAL is None, "no mutool")
class TestTheReads(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.mkdtemp(prefix="precise jumps ")
        cls.cases = dest_cases.write_all(cls.folder)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.folder, ignore_errors=True)

    def each(self):
        for name, backend in TOOLS:
            with self.subTest(mutool=name):
                yield backend

    def test_j1_spots_in_the_rendered_space(self):
        """J1: the O and K lines carry y and x in the page's rendered space:
        outline.pdf section.1 (124.8, 125.8); a CropBox page (28, 120),
        /Rotate 90 (600, 100), /Rotate 270 + CropBox (120, 440), an offset
        MediaBox (100, 192); FitH y 292, FitBH 342, FitV x 200 with no y.
        Revert: destOf prints "-" for y and x."""
        for backend in self.each():
            entries, _gaps = backend.outline(OUTLINE)
            self.assertEqual(entries[0], (0, "Alpha", 1, (124.8, 125.8)))
            got = by_title(backend.outline(self.cases["dests"])[0])
            for title, spot in (("named:crop_xyz", (28.0, 120.0)),
                                ("named:rot90_xyz", (600.0, 100.0)),
                                ("named:rot270crop_xyz", (120.0, 440.0)),
                                ("named:offset_xyz", (100.0, 192.0)),
                                ("named:fith", (None, 292.0)),
                                ("named:fitbh", (None, 342.0)),
                                ("named:fitv", (200.0, None))):
                self.assertEqual(got[title][3], spot, title)
            links = {l.uri: l for l in backend.links(self.cases["dests"])}
            self.assertEqual(links["#nameddest=rot90_xyz"].spot, (600.0, 100.0))
            self.assertEqual(links["#nameddest=rot90_xyz"].target, 2)

    def test_j2_null_parts_and_no_nan(self):
        """J2: XYZ null x -> (None, 192); null y -> (100, None); all null,
        [p /XYZ], Fit, FitB, FitH null -> no spot; no "NaN" token in any
        line. Revert: print t.y and t.x unguarded."""
        for backend in self.each():
            got = by_title(backend.outline(self.cases["dests"])[0])
            self.assertEqual(got["named:xyz_nullx"][3], (None, 192.0))
            self.assertEqual(got["named:xyz_nully"][3], (100.0, None))
            for title in ("named:xyz_allnull", "named:xyz_short", "named:fit",
                          "named:fitb", "named:fith_null"):
                self.assertIsNone(got[title][3], title)
            for script in (R._OUTLINE_JS, R._LINKS_JS):
                _rc, out, _err = backend._run_js(script, self.cases["dests"])
                self.assertNotIn("NaN", out.replace("zoom=nan", ""))

    def test_j3_fitr_has_no_spot(self):
        """J3: FitR -> no spot on both mutools (1.23.10 returns it
        untransformed: y 300 against 1.28.5's 292). Revert: FitR in
        DEST_TOP and DEST_LEFT."""
        for backend in self.each():
            got = by_title(backend.outline(self.cases["dests"])[0])
            self.assertEqual(got["named:fitr"][2], 1)
            self.assertIsNone(got["named:fitr"][3])

    def test_j4_a_mutool_without_resolvelinkdestination(self):
        """J4: doc.resolveLinkDestination = undefined spliced after the open:
        the pages are resolveLink's, every spot "-", rc 0. Revert: drop the
        catch's resolveLink fallback in destOf."""
        old = R._OUTLINE_JS.replace(
            "var locked = ", "doc.resolveLinkDestination = undefined;\n"
            "var locked = ", 1)
        self.assertNotEqual(old, R._OUTLINE_JS)
        for backend in self.each():
            rc, out, _err = backend._run_js(old, OUTLINE)
            self.assertEqual(rc, 0)
            entries, _gaps = R._read_outline(R._script_lines(out))
            self.assertEqual([e[2] for e in entries],
                             [1, 1, 1, 1, 2, 2, 3, 3, 3, 3])
            self.assertEqual([e[3] for e in entries], [None] * 10)

    def test_j5_gotor_and_launch_are_not_internal(self):
        """J5: a GoToR and a Launch link (file:other.pdf#page=1, which
        resolves to page 0 of THIS file) get no target and are not
        internal. Revert: isInternal true for any URI."""
        for backend in self.each():
            links = {l.uri: l for l in backend.links(self.cases["dests"])}
            for uri in ("file:other.pdf#page=1&zoom=nan,100,600",
                        "file:other.pdf#page=1"):
                self.assertIsNone(links[uri].target, uri)
                self.assertFalse(links[uri].internal, uri)
            self.assertFalse(links["https://example.org/x"].internal)

    def test_j6_a_uri_action_to_a_page_is_internal(self):
        """J6: /URI (#page=3) is mupdf's file://#page=3: the link goes to
        page 3, internal; the outline lists the item. Revert: isInternal
        "#" only."""
        for backend in self.each():
            links = {l.uri: l for l in backend.links(self.cases["dests"])}
            self.assertEqual(links["file://#page=3"].target, 2)
            self.assertTrue(links["file://#page=3"].internal)
            got = by_title(backend.outline(self.cases["dests"])[0])
            self.assertEqual(got["uri-hash"][2], 3)

    def test_j7_a_page_past_the_end(self):
        """J7: file://#page=40 in a 6-page file: the link has no target and
        is internal (it does not resolve); the outline item is a hole.
        Revert: drop destOf's p >= n."""
        for backend in self.each():
            links = {l.uri: l for l in backend.links(self.cases["dests"])}
            self.assertIsNone(links["file://#page=40"].target)
            self.assertTrue(links["file://#page=40"].internal)
            entries, gaps = backend.outline(self.cases["dests"])
            self.assertNotIn("uri-hash-past", by_title(entries))
            self.assertTrue(gaps.holes)

    def test_j8_foreign_page_objects_on_links(self):
        """J8, J8b: foreign.pdf -- the explicit /Dest, the GoTo /D, the named
        and the direct-dict destinations to a page object outside the page
        tree get no target (internal: "does not resolve"); the real page-0
        ones (explicit, named, [0 /Fit]) go to page 0; the leading JS link
        shifts nothing; on the /Rotate 90 page the foreign one has none,
        the real one page 0. Revert: destOf's foreign() answers False (the
        explicit ones say "Go to page 1" again). R11b: the foreign name again
        after the page-0 name answers its own cached verdict. Revert:
        namedForeign answers the last verdict it computed."""
        for backend in self.each():
            got = [(l.page, l.target, l.internal)
                   for l in backend.links(self.cases["foreign"])]
            self.assertEqual(got, [
                (0, None, True), (0, None, True), (0, 0, True), (0, 2, True),
                (0, None, True), (0, 0, True), (0, None, True),
                (0, None, True), (0, 0, True), (3, None, True),
                (3, 0, True)])

    def test_j8c_foreign_page_objects_in_the_outline(self):
        """J8c (outline-foreign F12): foreign.pdf's outline: the named and the
        explicit foreign items are skipped (his D3, "Skip it": no row, no
        hole); the named page-0 item keeps its spot; the explicit page-0 item,
        read raw and found to be page 1, gets its spot back (precise jumps'
        stopgap retired); the explicit page-2 item keeps its spot. Reverts:
        outlineForeign answers namedForeign only (the explicit foreign item
        is listed at p.1 again, without a spot); destOf reads false like
        null (the page-0 item loses its spot)."""
        for backend in self.each():
            entries, gaps = backend.outline(self.cases["foreign"])
            self.assertEqual(entries, [
                (0, "o-named-page0", 1, (72.0, 292.0)),
                (0, "o-explicit-page0", 1, (72.0, 192.0)),
                (0, "o-explicit-page2", 3, (72.0, 192.0))])
            self.assertEqual(gaps.holes, ())

    def test_j8d_the_outline_named_check(self):
        """J8c's named half: the named foreign item is skipped, not page 1.
        Revert: the walk's foreign() answers False."""
        for backend in self.each():
            entries, _gaps = backend.outline(self.cases["foreign"])
            self.assertNotIn("o-named-foreign", by_title(entries))

    def test_p1_unreadable_numbers(self):
        """P1: the 7-field O line; nan, inf and garbage read as None and the
        entry is kept; a title with spaces stays whole. Revert: float()
        without the finite check."""
        entries, _gaps = _read(["O 0 0 it nan inf A title with spaces",
                                "O 1 0 it 12.5 - B", "O 0 1 it x y C"])
        self.assertEqual(entries, [(0, "A title with spaces", 1, None),
                                   (1, "B", 1, (None, 12.5)),
                                   (0, "C", 2, None)])

    def test_p2_the_link_line(self):
        """P2: links() reads the 10-field K line into target, spot and
        internal. Revert: read the old field positions."""
        mupdf = R.MuPdfBackend.__new__(R.MuPdfBackend)
        mupdf.mode = "native"
        out = ("K\t0\t10\t20\t30\t40\t2\t125.8\t124.8\t#nameddest=a\n"
               "K\t0\t1\t2\t3\t4\t-1\t-\t-\t#nameddest=gone\n"
               "K\t1\t1\t2\t3\t4\tx\t-\t-\thttps://e.org/a\tb\n")
        mupdf._run_js = lambda *a, **k: (0, out, "")
        got = [(l.page, l.box, l.target, l.spot, l.internal, l.uri)
               for l in mupdf.links("x.pdf")]
        self.assertEqual(got, [
            (0, (10.0, 20.0, 30.0, 40.0), 2, (124.8, 125.8), True,
             "#nameddest=a"),
            (0, (1.0, 2.0, 3.0, 4.0), None, None, True, "#nameddest=gone"),
            (1, (1.0, 2.0, 3.0, 4.0), None, None, False,
             "https://e.org/a\tb")])

    def test_s8_a_hole_closes_at_a_point(self):
        """S8: holes.pdf (A p.1, Lost, B p.3 y 392, C p.3 y 592) on both
        mutools, and the same as synthetic lines: on p.3 a point above B
        is withheld, B's line and below name B, then C; pp.1-2 are withheld
        (the start is a whole page, as today); the titles of pp.1-3 show the
        number alone. Revert: the
        hole ends at the closing PAGE (hole_ends ignored)."""
        reads = [backend.outline(self.cases["holes"])
                 for _n, backend in TOOLS]
        reads.append(_read(["O 0 0 it 100 72 A", "O 0 -1 it - - Lost",
                            "O 0 2 it 392 72 B", "O 0 2 it 592 72 C"]))
        for entries, gaps in reads:
            self.assertEqual(gaps.holes, ((1, 3),))
            self.assertEqual(gaps.hole_ends, (392.0,))
            name = lambda page, y: (R.section_of(entries, gaps, page, y)
                                    or (0, None))[1]
            self.assertIsNone(name(1, 300.0))      # from A's whole page, as today
            self.assertIsNone(name(2, 300.0))
            self.assertIsNone(name(3, 200.0))
            self.assertEqual(name(3, 392.0), "B")
            self.assertEqual(name(3, 700.0), "C")
            self.assertEqual(R.page_title_heading(entries, gaps, 3), (None, 0))
            self.assertEqual(R.page_title_heading(entries, gaps, 1), (None, 0))

    def test_s9_the_cut(self):
        """S9's reader half: on or past cut_from nothing is named, at any y.
        Revert: withheld without the cut."""
        entries, gaps = _read(["O 0 0 it 100 - A", "O 0 2 it 300 - B",
                               "O 0 -1 n- - - undefined"])
        self.assertEqual(gaps.cut_from, 3)
        self.assertIsNone(R.section_of(entries, gaps, 3, 500.0))
        self.assertIsNone(R.section_of(entries, gaps, 4, 0.0))
        self.assertEqual(R.section_of(entries, gaps, 2, 0.0)[1], "A")


class TestTheLookups(unittest.TestCase):

    def test_s2_two_columns_outline_order(self):
        """S2: attack A's ieee.pdf page 1-2 outline (Alpha 130.6, Beta 602.4,
        Gamma 298.2 on p.1; Delta 47.0, Epsilon 367.2, Zeta 179.3, Eta 580.3
        on p.2): above Delta the line names Gamma -- p.1's outline-last --
        never Beta (p.1's lowest); at y 200 on p.2 Zeta. Revert: name the
        slot's own entry instead of its page's running best."""
        entries, gaps = _read([
            "O 0 0 it 130.6 - Alpha", "O 0 0 it 602.4 - Beta",
            "O 0 0 it 298.2 - Gamma", "O 0 1 it 47.0 - Delta",
            "O 0 1 it 367.2 - Epsilon", "O 0 1 it 179.3 - Zeta",
            "O 0 1 it 580.3 - Eta"])
        name = lambda page, y: R.section_of(entries, gaps, page, y)[1]
        self.assertEqual(name(2, 20.0), "Gamma")
        self.assertEqual(name(2, 200.0), "Zeta")
        self.assertEqual(name(2, INF), "Eta")
        self.assertEqual(name(1, INF), "Gamma")

    def test_s7_entries_without_a_y_and_the_header_chrome(self):
        """S7: an entry without a y sits at its page's top: every point on
        its page names it; with a y-entry on the same page it sorts first;
        a point inside the page's header chrome (y < 0) names the page
        before's. Revert: ykey inf for an entry without a y."""
        entries, gaps = _read(["O 0 0 it 300 - A", "O 0 1 it - - B",
                               "O 1 1 it 400 - B.1"])
        name = lambda page, y: R.section_of(entries, gaps, page, y)[1]
        self.assertEqual(name(2, 0.0), "B")
        self.assertEqual(name(2, 399.0), "B")
        self.assertEqual(name(2, 400.0), "B.1")
        self.assertEqual(name(2, -5.0), "A")

    def test_s11_the_lookup_is_a_bisect(self):
        """S11's reader half: 20,000 entries, 10,000 lookups, mean under
        50 us (measured ~5 us). Revert: a linear scan of the index (~8 ms a
        lookup)."""
        lines = ["O %d %d it %.1f - E%d" % (k % 3, k // 10, (k % 10) * 70.0, k)
                 for k in range(20000)]
        entries, gaps = _read(lines)
        start = time.perf_counter()
        for k in range(10000):
            R.section_index(gaps, (k * 7) % 2000 + 1, (k % 800) * 1.0)
        mean_us = (time.perf_counter() - start) / 10000 * 1e6
        self.assertLess(mean_us, 50.0, "%.1f us" % mean_us)

    def test_t1_titles_by_rank(self):
        """T1: outline.pdf's titles (depths 0-3): p.1 Alpha (+3), p.2 Beta
        (+1), p.3 Gamma (+3); a book's part page names the part, a chapter
        page its chapter (+1). Revert: page_title_heading names the page's
        last entry (today's)."""
        entries = [(0, "Alpha", 1, None), (1, "Alpha One", 1, None),
                   (2, "Alpha One A", 1, None), (1, "Alpha Two", 1, None),
                   (0, "Beta", 2, None), (1, "Beta One", 2, None),
                   (0, "Gamma", 3, None), (1, "Gamma One", 3, None),
                   (2, "Gamma One A", 3, None), (3, "Gamma One A i", 3, None)]
        gaps = R.clean_gaps(entries)
        got = [(R.page_title_heading(entries, gaps, p)[0][1],
                R.page_title_heading(entries, gaps, p)[1]) for p in (1, 2, 3)]
        self.assertEqual(got, [("Alpha", 3), ("Beta", 1), ("Gamma", 3)])
        book = [(0, "Preface", 3, (None, 123.9)),
                (0, "I First Part", 5, (None, 288.3)),
                (1, "First Chapter", 7, (None, 123.9)),
                (2, "First Section", 7, (None, 535.8))]
        gaps = R.clean_gaps(book)
        self.assertEqual(R.page_title_heading(book, gaps, 5)[0][1],
                         "I First Part")
        self.assertEqual((R.page_title_heading(book, gaps, 7)[0][1],
                          R.page_title_heading(book, gaps, 7)[1]),
                         ("First Chapter", 1))

    def test_t2_a_deeper_heading_first_does_not_win(self):
        """T2: a page with 1.1.1 [2] first, then 2 [0]: names 2 (+1).
        Revert: the page's first entry in outline order, depth ignored."""
        entries = [(0, "1", 1, None), (2, "1.1.1", 4, (None, 100.0)),
                   (0, "2", 4, (None, 400.0))]
        gaps = R.clean_gaps(entries)
        head, count = R.page_title_heading(entries, gaps, 4)
        self.assertEqual((head[1], count), ("2", 1))

    def test_t3_a_tie_takes_the_first_in_outline_order(self):
        """T3: depth-0 entries listed out of y order (two columns): the
        first in OUTLINE order, not the topmost. Revert: the topmost by y."""
        entries = [(0, "Alpha", 1, (None, 130.6)), (0, "Beta", 1, (None, 602.4)),
                   (0, "Gamma", 1, (None, 298.2)), (0, "Delta", 2, (None, 300.0)),
                   (0, "Epsilon", 2, (None, 40.0))]
        gaps = R.clean_gaps(entries)
        self.assertEqual(R.page_title_heading(entries, gaps, 1), (entries[0], 2))
        self.assertEqual(R.page_title_heading(entries, gaps, 2), (entries[3], 1))

    def test_t4_the_count_text(self):
        """T4: overlay.title_text: " (+N)" after the heading, none for 0; a
        long heading is cut, the count never. Revert: the count always (a
        " (+0)"), or the count inside the cut."""
        sys.path.insert(0, os.path.join(os.path.dirname(HERE), "core"))
        import overlay
        self.assertEqual(overlay.title_text(2, 9, "Alpha", 80, 3)[0],
                         "page 3 of 9" + overlay.TITLE_SEPARATOR + "Alpha (+3)")
        self.assertEqual(overlay.title_text(2, 9, "Alpha", 80, 0)[0],
                         "page 3 of 9" + overlay.TITLE_SEPARATOR + "Alpha")
        cut, whole = overlay.title_text(2, 9, "A very long heading " * 6, 40, 2)
        self.assertTrue(cut.endswith("… (+2)") or cut.endswith(" (+2)"),
                        cut)
        self.assertTrue(whole.endswith(" (+2)"), whole)
        self.assertLess(len(cut), len(whole))

    def test_t6_entries_without_a_y_rank_like_any(self):
        """T6: entries without a y (Fit, beamer's y 0) rank and count like
        any. Revert: skip entries without a spot."""
        entries = [(1, "Sub", 2, None), (0, "Top", 2, None), (1, "Other", 2,
                                                              (None, 300.0))]
        gaps = R.clean_gaps(entries)
        self.assertEqual(R.page_title_heading(entries, gaps, 2),
                         (entries[1], 2))

    def test_t5_a_page_where_no_heading_starts(self):
        """T5: a page with no entry names the section continuing from
        before -- today's answer (the latest earlier page's outline-last),
        no count; before the first entry nothing. Revert: the number
        alone on such pages."""
        entries = [(0, "A", 2, None), (1, "A.1", 2, None), (0, "B", 5, None)]
        gaps = R.clean_gaps(entries)
        self.assertEqual(R.page_title_heading(entries, gaps, 1), (None, 0))
        self.assertEqual(R.page_title_heading(entries, gaps, 3), (entries[1], 0))
        self.assertEqual(R.page_title_heading(entries, gaps, 6), (entries[2], 0))

    def test_t7_holes_and_the_cut_on_titles(self):
        """T7: every page a hole touches -- from the last kept entry's page
        (whole pages, as today) to its closing page included -- and every
        page on or past the cut: (None, 0); p.5, between them, continues B. Revert: titles asking
        withheld with y = inf (the closing page named)."""
        entries, gaps = _read(["O 0 0 it 100 - A", "O 0 -1 it - - Lost",
                               "O 0 3 it 50 - B", "O 0 5 it 90 - C",
                               "O 0 -1 n- - - undefined"])
        got = [R.page_title_heading(entries, gaps, p) for p in range(1, 8)]
        self.assertEqual([g[0][1] if g[0] else None for g in got],
                         [None, None, None, None, "B", None, None])

    def test_t8_page1_hole_entries_neither_named_nor_counted(self):
        """T8: an entry resolved to page 1 after a later one (out of the
        index): not named, not counted on page 1. Revert: rank over the
        entries instead of the index slots."""
        entries, gaps = _read(["O 0 0 it 100 - Title", "O 0 4 it 100 - Ch1",
                               "O 0 0 it 300 - Late"])
        self.assertEqual(R.page_title_heading(entries, gaps, 1),
                         (entries[0], 0))



# The splice F6 puts before the script's body: loadOutline() wrapped, its
# second item renamed ("title") or moved one level down ("depth"), so the
# raw walk's item at that position no longer pairs with it.
_UNPAIR = """
var realLoad = doc.loadOutline;
doc.loadOutline = function () {
	var items = realLoad.call(doc);
	if (@MODE@ == "depth") { items[1].down = [items[2]]; items.splice(2, 1); }
	else items[1].title = "Renamed";
	return items;
};
"""


@unittest.skipIf(LOCAL is None, "no mutool")
class TestForeignOutline(unittest.TestCase):
    """outline-foreign: an outline entry whose destination mupdf resolves to
    page 1 is checked against its raw destination; a page object outside
    the page tree (or a null, or a page index other than 0) is skipped like
    an x item (his D3, "Skip it")."""

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.mkdtemp(prefix="outline foreign ")
        cls.cases = outline_cases.write_all(cls.folder)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.folder, ignore_errors=True)

    def each(self):
        for name, backend in TOOLS:
            with self.subTest(mutool=name):
                yield backend

    def read(self, backend, name):
        try:
            return backend.outline(self.cases[name])
        except R.DamagedDocument as e:              # repaired at load
            return e.outline

    def test_f1_foreign_entries_are_skipped(self):
        """F1: M2 (a /Page not in /Kids), q18 (the /Pages node), q19 (the
        catalog), q05 (a dangling 99 0 R), L1 (a lost page object), f2 (a
        foreign /Page with its own orphan /Parent), f5 (all three foreign),
        f6 ([null ...]), f7 ([1.0 ...]), f9 (a deleted page that kept
        /Parent 2 0 R): no row, no hole, on both mutools. Revert:
        outlineForeign answers namedForeign only (M2 lists "Item two" at
        p.1 again; f6 and f7 too under their own reverts: foreignDest without
        none(target) / with isNumber -> false)."""
        want = {
            "M2_dest_not_in_tree": [("Item one", 1), ("Item three", 3)],
            "L1_page2_lost": [("Item one", 1), ("Item three", 3)],
            "q05_dest_dangling_ref": [("one", 1), ("two", 2), ("four", 4), ("five", 5)],
            "q18_dest_to_pages_node": [("one", 1), ("two", 2), ("four", 4), ("five", 5)],
            "q19_dest_to_catalog": [("one", 1), ("two", 2), ("four", 4), ("five", 5)],
            "f2_orphan_parent": [("Item one", 1), ("Item three", 3)],
            "f5_all_foreign": [],
            "f6_null_target": [("one", 1), ("two", 2), ("four", 4), ("five", 5)],
            "f7_real_target": [("one", 1), ("two", 2), ("four", 4), ("five", 5)],
            "f9_deleted_page": [("Item one", 1), ("Item three", 3)],
        }
        for backend in self.each():
            for name, rows in sorted(want.items()):
                entries, gaps = self.read(backend, name)
                self.assertEqual([(t, p) for _d, t, p, _s in entries], rows, name)
                self.assertEqual(gaps.holes, (), name)
                self.assertTrue(gaps.printed, name)

    def test_f2_a_real_page1_entry_keeps_its_spot(self):
        """F2, F12's outline half: f1's explicit /XYZ to the real page 1
        lands at (10, 100) on both mutools (was: page 1, no spot); f8's
        [0.0 ...] is page 1 (its spot is mupdf's, declared X-OF-REALZERO).
        Revert: destOf reads false like null (no spot for f1)."""
        for backend in self.each():
            entries, _gaps = self.read(backend, "f1_page1_xyz")
            self.assertEqual(entries[0], (0, "Item one", 1, (10.0, 100.0)))
            entries, _gaps = self.read(backend, "f8_real_zero")
            self.assertEqual(entries[0][:3], (0, "Item one", 1))

    def test_f3_f4_an_unmappable_page_tree(self):
        """F3, F4: f2 (a mapped tree: findPageNumber -1) and f3 (page 3's
        object lost: mupdf's slow lookup answers 0 for the foreign page
        object, and page 3's lost object reads foreign too, declared
        X-OF-UNPLACED): only "Item one" is listed. Revert: foreignDest
        without the first-page check (f3 lists "Item two" at p.1)."""
        for backend in self.each():
            entries, _gaps = self.read(backend, "f3_slow_foreign")
            self.assertEqual([(t, p) for _d, t, p, _s in entries],
                             [("Item one", 1)])

    def test_f5_links_in_an_unmappable_tree(self):
        """F5: f4's links (the tree unmappable): to the foreign page, to the
        real page 1, [null ...], [2.0 ...] -> does not resolve, page 0 with
        its spot, does not resolve, does not resolve. Reverts: foreignDest
        without the first-page check (the first goes to page 0); without
        none(target) (the third); isNumber -> false (the fourth)."""
        for backend in self.each():
            got = [(l.target, l.spot, l.internal)
                   for l in backend.links(self.cases["f4_slow_links"])]
            self.assertEqual(got, [(None, None, True), (0, (0.0, 100.0), True),
                                   (None, None, True), (None, None, True)])

    def test_f6_an_unpaired_item_keeps_todays_read(self):
        """F6: loadOutline's item renamed (M2, "title") or moved one level
        down (q18, "depth") no longer pairs with the raw item at its
        position: it keeps page 1 without a spot, as before this change.
        Reverts: outlineForeign without the title test (M2's renamed entry
        is skipped), without the depth test (q18's moved MID is skipped)."""
        body = "if (locked) {"
        for mode, name, renamed in (("title", "M2_dest_not_in_tree", "Renamed"),
                                    ("depth", "q18_dest_to_pages_node", "MID")):
            script = R._OUTLINE_JS.replace(
                body, _UNPAIR.replace("@MODE@", repr(mode)) + body, 1)
            for _label, backend in TOOLS:
                with self.subTest(mode=mode, mutool=_label):
                    rc, out, _err = backend._run_js(script, self.cases[name])
                    entries, _gaps = R._read_outline(R._script_lines(out))
                    self.assertIn(renamed, by_title(entries))
                    self.assertEqual(by_title(entries)[renamed][2:], (1, None))

    def test_f9_the_bar_after_a_skip(self):
        """F9's reader half (D3): f9's deleted page -- "Item one" p.1, the
        deleted "Item two", "Item three" p.3: pp.1-2 name "Item one" (the
        section before it), p.3 "Item three"; page 2's title is the section
        continuing. Revert: the walk prints the foreign entry as a hole
        (kind i, page -1): pp.1-2 name nothing."""
        for backend in self.each():
            entries, gaps = self.read(backend, "f9_deleted_page")
            names = [(R.section_of(entries, gaps, p) or (0, None))[1]
                     for p in (1, 2, 3)]
            self.assertEqual(names, ["Item one", "Item one", "Item three"])
            self.assertEqual(R.page_title_heading(entries, gaps, 2)[0][1],
                             "Item one")

    def test_f10_the_cost_of_the_raw_check(self):
        """F10 (WSL mutool only: the Windows one reads a WSL temp folder over
        \\wsl.localhost, 6-8 s either way, MEASURED): 2,000 pages, 20,000
        explicit entries, every one to a foreign page object (each asks the
        raw check) against the same outline to real pages 2.. (none asks):
        the outline read costs at most 1 s more (MEASURED +0.3-0.5 s).
        Revert: the raw walk restarts from the first item at every ask."""
        timed = {}
        for foreign in (False, True):
            path = os.path.join(self.folder, "big-%d.pdf" % foreign)
            outline_cases.big_explicit(path, 2000, 20000, foreign)
            best = None
            for _ in range(2):
                began = time.monotonic()
                entries, _gaps = LOCAL.outline(path)
                took = time.monotonic() - began
                best = took if best is None else min(best, took)
            self.assertEqual(len(entries), 0 if foreign else 20000)
            timed[foreign] = best
        self.assertLess(timed[True], timed[False] + 1.0, timed)


if __name__ == "__main__":
    unittest.main()

"""Tests for overlay.py -- the exact markup a page phantom is made of.

These assert strings, which is usually a smell and is the point here. The
overlay construct has four separate ways to look correct and paint nothing
or push the page, and every one of them was reached at least once while it
was being measured in the real editor:

    <img> tags are inline           -> a band lands beside the page
    display:block on an <img>       -> reserves its box, paints nothing
    position:relative alone         -> keeps its space, page grows by 60 px
    inline <img> descender space    -> page grows once there are hundreds

None of those is visible to a test that only checks "the src appears". So
the row style is pinned character for character, and a change to it has to
be deliberate enough to update this file.
"""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "core"))

import overlay
from overlay import (BODY_OPEN, band_row, clamp_bands, page_body,
                     header, shorten, text_width, tightened_scale,
                     title_columns, title_text)

PAGE = "data:image/png;base64,PAGE"
BAND = "data:image/png;base64,BAND"


class TestPageBody(unittest.TestCase):

    def test_a_page_with_no_bands_is_one_wrapped_img(self):
        got = page_body(PAGE, 800, 1000)
        self.assertEqual(
            got,
            '<body id="pdfpane" style="margin:0; padding:0;">'
            '<div><img src="%s" width="800" height="1000"></div>'
            '</body>' % PAGE)

    def test_the_page_img_never_carries_style(self):
        """display:block on an <img> reserves its box and paints nothing on
        ST 4200, so nothing may ever style these images."""
        got = page_body(PAGE, 800, 1000, bands=[(10, 20, 30, 40, BAND)])
        for fragment in got.split("<img")[1:]:
            attrs = fragment.split(">")[0]
            self.assertNotIn("style", attrs)

    def test_a_band_is_lifted_by_the_distance_from_the_page_bottom(self):
        got = page_body(PAGE, 200, 1000, bands=[(0, 400, 50, 12, BAND)])
        self.assertIn("top:-600px;", got)          # 1000 - 400
        self.assertIn("margin-bottom:-12px;", got)

    def test_every_row_collapses_its_line_box(self):
        """Without this the descender space under an inline <img> grows the
        page once there are hundreds of bands."""
        got = page_body(PAGE, 200, 1000, bands=[(0, 10, 5, 5, BAND)])
        self.assertIn("line-height:0;", got)
        self.assertIn("font-size:0;", got)

    def test_bands_do_not_accumulate_offsets(self):
        """Each row gives back its own space, so every row's origin is the
        page bottom and the lifts are independent of each other."""
        got = page_body(PAGE, 200, 500, bands=[(0, 100, 9, 9, BAND),
                                               (0, 200, 9, 9, BAND),
                                               (0, 300, 9, 9, BAND)])
        for want in ("top:-400px;", "top:-300px;", "top:-200px;"):
            self.assertIn(want, got)

    def test_horizontal_offset_uses_padding_left(self):
        got = page_body(PAGE, 200, 500, bands=[(37, 100, 9, 9, BAND)])
        self.assertIn("padding-left:37px;", got)

    def test_pad_left_shifts_page_and_bands_together(self):
        """Centring moves the page, so a band at page-x 10 has to move with
        it or the highlight slides off the word."""
        got = page_body(PAGE, 200, 500, bands=[(10, 100, 9, 9, BAND)],
                        pad_left=60)
        self.assertIn('<div style="padding-left:60px;"><img src="%s"' % PAGE,
                      got)
        self.assertIn("padding-left:70px;", got)

    def test_no_pad_means_no_padding_attribute_on_the_page(self):
        self.assertIn("<div><img", page_body(PAGE, 200, 500, pad_left=0))

    def test_href_of_wraps_only_the_bands_it_names(self):
        bands = [(0, 10, 5, 5, BAND), (0, 20, 5, 5, BAND)]
        got = page_body(PAGE, 200, 500, bands=bands,
                        href_of=lambda i, b: "pdfpane:link/3/%d" % i if i else None)
        self.assertEqual(got.count("<a href="), 1)
        self.assertIn('<a href="pdfpane:link/3/1">', got)

    def test_href_targets_stay_path_shaped(self):
        """'?' is rewritten to '/' in transit, so a query string silently
        becomes a different target."""
        got = page_body(PAGE, 200, 500, bands=[(0, 1, 2, 2, BAND)],
                        href_of=lambda i, b: "pdfpane:goto/7")
        self.assertNotIn("?", got)


class TestBandRow(unittest.TestCase):

    def test_row_is_self_contained(self):
        got = band_row(5, 10, 20, 30, BAND, page_height=100)
        self.assertEqual(
            got,
            '<div style="line-height:0; font-size:0; position:relative; '
            'top:-90px; margin-bottom:-30px; padding-left:5px;">'
            '<img src="%s" width="20" height="30"></div>' % BAND)


class TestClampBands(unittest.TestCase):

    def test_a_band_inside_the_page_is_untouched(self):
        bands = [(10, 20, 30, 40, BAND)]
        self.assertEqual(clamp_bands(bands, 800, 1000), bands)

    def test_a_band_running_off_the_right_edge_is_cropped(self):
        self.assertEqual(clamp_bands([(790, 0, 50, 10, BAND)], 800, 1000),
                         [(790, 0, 10, 10, BAND)])

    def test_a_band_running_off_the_bottom_is_cropped(self):
        self.assertEqual(clamp_bands([(0, 995, 10, 50, BAND)], 800, 1000),
                         [(0, 995, 10, 5, BAND)])

    def test_a_negative_origin_is_cropped_not_shifted(self):
        """Shifting would move the highlight off the word it marks."""
        self.assertEqual(clamp_bands([(-10, -5, 30, 20, BAND)], 800, 1000),
                         [(0, 0, 20, 15, BAND)])

    def test_a_band_entirely_outside_is_dropped(self):
        self.assertEqual(clamp_bands([(900, 0, 10, 10, BAND)], 800, 1000), [])
        self.assertEqual(clamp_bands([(0, 1200, 10, 10, BAND)], 800, 1000), [])

    def test_degenerate_bands_are_dropped(self):
        self.assertEqual(clamp_bands([(0, 0, 0, 10, BAND),
                                      (0, 0, 10, 0, BAND)], 800, 1000), [])

    def test_clamping_is_what_keeps_a_stale_rect_from_pushing_the_page(self):
        """A rect computed at 1600 px and applied at 800 must not widen the
        row -- padding-left plus width has to stay inside the page box."""
        bands = clamp_bands([(1500, 10, 60, 12, BAND)], 800, 1000)
        self.assertEqual(bands, [])
        wide = clamp_bands([(700, 10, 600, 12, BAND)], 800, 1000)
        self.assertEqual(wide, [(700, 10, 100, 12, BAND)])
        x, _y, w, _h, _s = wide[0]
        self.assertLessEqual(x + w, 800)


class TestPageEdge(unittest.TestCase):
    """The hairline that bounds a page, where the paper does not.

    A page is a div and an img and nothing else, which is right while the
    paper contrasts with what is behind it -- and exactly wrong in
    scheme-matched dark mode, where the paper IS the editor background and
    page, gap and surround are one colour.
    """

    LINE = "data:image/png;base64,EDGE"

    def test_four_hairlines_bound_the_page(self):
        got = overlay.edge_bands(400, 600, self.LINE)
        self.assertEqual(len(got), 4)
        self.assertEqual([b[:4] for b in got],
                         [(0, 0, 400, 1),        # top
                          (0, 599, 400, 1),      # bottom
                          (0, 0, 1, 600),        # left
                          (399, 0, 1, 600)])     # right
        self.assertTrue(all(b[4] == self.LINE for b in got))

    def test_no_edge_asked_for_is_no_edge_drawn(self):
        self.assertEqual(overlay.edge_bands(400, 600, None), [])
        html = overlay.page_body("data:png", 400, 600)
        self.assertEqual(html.count("<img"), 1, "the page and nothing else")

    def test_a_page_too_small_to_bound_is_left_alone(self):
        self.assertEqual(overlay.edge_bands(2, 600, self.LINE), [])

    def test_the_edge_does_not_move_the_bands_it_precedes(self):
        """The bug this was written for. The first version prepended the
        hairlines to `bands`, and href_of/title_of are indexed by POSITION
        -- so every link target and every tooltip on the page moved by
        four. Nothing failed: a page with the wrong tooltips still
        renders."""
        bands = [(10, 10, 20, 5, "data:a"), (10, 30, 20, 5, "data:b")]
        html = overlay.page_body(
            "data:png", 400, 600, bands=bands, edge=self.LINE,
            href_of=lambda i, b: "subl:href%d" % i,
            title_of=lambda i, b: "title%d" % i)
        self.assertIn('href="subl:href0"', html)
        self.assertIn('href="subl:href1"', html)
        self.assertNotIn("href2", html, "an index ran past the caller's bands")
        self.assertEqual(html.count(self.LINE), 4)
        # And the hairlines come first, so a mark reaching the page edge is
        # drawn over ours rather than under it.
        self.assertLess(html.index(self.LINE), html.index("data:a"))

    def test_the_edge_is_padded_with_the_page(self):
        html = overlay.page_body("data:png", 400, 600, edge=self.LINE,
                                 pad_left=60)
        self.assertNotIn("padding-left:0px", html)
        # Four: the page div, and the three rules whose x is 0 -- top,
        # bottom and left. The right-hand rule is at x = width - 1, so it
        # carries pad_left + 399.
        self.assertEqual(html.count("padding-left:60px"), 4)
        self.assertIn("padding-left:459px", html, "the right-hand rule")


class TestTheHeader(unittest.TestCase):
    """Row ib1's markup half and ib2's arithmetic: the header is exactly the
    gap -- the space its padding-top, the title's row (t + 3) its CSS
    `height`, measured exact (rig RI-2') -- the title at its bottom."""

    def test_the_default_is_his(self):
        self.assertEqual((overlay.DEFAULT_PAGE_GAP, overlay.DEFAULT_TITLE_SIZE),
                         (22, 11))
        got = header(22, 11, "page 3 of 338", 60)
        for part in ("padding-top:8px;", "height:14px;", "font-size:11px;",
                     "line-height:12px;", "padding-left:60px;"):
            self.assertIn(part, got)

    def test_padding_and_height_make_the_gap(self):
        import re
        for gap in range(overlay.PAGE_GAP_MIN, overlay.PAGE_GAP_MAX + 1):
            for size in range(0, overlay.TITLE_SIZE_MAX + 1):
                drawn_gap, t = overlay.effective_header(gap, size)
                got = header(drawn_gap, t, "x")
                pad = int(re.search(r"padding-top:(\d+)px", got).group(1))
                height = re.search(r"height:(\d+)px", got)
                total = pad + (int(height.group(1)) if height else 0)
                self.assertEqual(total, drawn_gap, (gap, size, got))
                self.assertGreaterEqual(pad, 0, (gap, size))
                if t:
                    self.assertIn("font-size:%dpx;" % t, got)
                    self.assertIn("line-height:%dpx;" % (t + 1), got)
                    self.assertEqual(int(height.group(1)), t + 3)
                else:
                    self.assertEqual(got, '<div style="padding-top:%dpx; '
                                     'font-size:0;"></div>' % drawn_gap)

    def test_the_title_shrinks_to_its_gap_and_hides_only_below_4(self):
        """His "if a user can't read it, he makes it taller": no floor."""
        self.assertEqual(overlay.effective_header(9, 11), (9, 6))
        self.assertEqual(overlay.effective_header(4, 11), (4, 1))
        self.assertEqual(overlay.effective_header(3, 11), (3, 0))
        self.assertEqual(overlay.effective_header(22, 0), (22, 0))
        self.assertEqual(overlay.effective_header(250, 40), (100, 24))
        self.assertEqual(overlay.effective_header(-5, -3), (2, 0))

    def test_the_old_title_row_is_gone(self):
        for name in ("page_title", "TITLE_ROW", "TITLE_LINE_HEIGHT",
                     "TITLE_PADDING_TOP", "title_metrics", "TITLE_ROWS",
                     "TITLE_MIN_PX"):
            self.assertFalse(hasattr(overlay, name), name)


class TestTheDrawnHeader(unittest.TestCase):
    """077 rev 4 (his "this is fine"): at a display scale whose pixel step
    is above 1 the gap is drawn at the nearest multiple of the step, ties
    up, so the header is whole device px (the rig's rule H5); the title
    keeps its size and its place, shrunk only to fit the drawn gap."""

    def test_the_drawn_gap_per_step(self):
        cases = [
            # (gap, size, step) -> (drawn gap, title)
            ((22, 11, 4), (24, 11)),    # 125 / 175 %: the default
            ((22, 11, 2), (22, 11)),    # 150 %
            ((22, 11, 1), (22, 11)),    # 100 / 200 %
            ((23, 11, 4), (24, 11)),
            ((25, 11, 4), (24, 11)),
            ((23, 11, 2), (24, 11)),    # 11.5 steps: a tie, up
            ((2, 11, 4), (4, 1)),       # at least one step; a 1-px title
            ((14, 11, 4), (16, 11)),    # the 1.0 gap fits the title exactly
            ((13, 11, 4), (12, 9)),     # rounded down: the title shrinks
            ((25, 22, 4), (24, 21)),
            ((22, 11, 5), (20, 11)),    # 120 / 140 / 160 / 180 %: down
            ((100, 11, 8), (96, 11)),   # never past PAGE_GAP_MAX
            ((100, 11, 4), (100, 11)),
            ((250, 11, 4), (100, 11)),  # his gap clamped first
            ((-5, 11, 2), (2, 0)),      # no room for a title
        ]
        for (gap, size, step), want in cases:
            self.assertEqual(overlay.drawn_header(gap, size, step), want,
                             (gap, size, step))

    def test_every_drawn_gap_is_on_its_step_and_within_the_range(self):
        for step in (2, 3, 4, 5, 8):
            for gap in range(-5, 260):
                drawn, title = overlay.drawn_header(gap, 11, step)
                self.assertEqual(drawn % step, 0, (gap, step))
                self.assertLessEqual(drawn, overlay.PAGE_GAP_MAX)
                self.assertGreaterEqual(drawn, step)
                clamped = min(max(gap, overlay.PAGE_GAP_MIN),
                              overlay.PAGE_GAP_MAX)
                # Within half a step of his, but at the floor (one step)
                # and the ceiling (the largest on-grid value <= the max).
                if step < drawn != step * (overlay.PAGE_GAP_MAX // step):
                    self.assertLessEqual(abs(drawn - clamped), step / 2.0,
                                         (gap, step, drawn))

    def test_at_step_one_it_is_the_effective_header(self):
        """100 % and 200 %: his pair exactly as before 077 rev 4."""
        for gap in range(-5, 251):
            for size in range(-3, 41):
                self.assertEqual(overlay.drawn_header(gap, size, 1),
                                 overlay.effective_header(gap, size),
                                 (gap, size))

    def test_the_drawn_header_html_is_the_drawn_gap(self):
        """22 / 11 at 125 %: padding 10 over the same 14-px title row."""
        html = overlay.header(*overlay.drawn_header(22, 11, 4),
                              text="page 1 of 2")
        self.assertIn("padding-top:10px;", html)
        self.assertIn("height:14px;", html)


class TestEveryTextIsInPx(unittest.TestCase):
    """Row fo11: every text the overlay puts in a PdfPane body sits under a
    px font-size -- the title's px, the bands' font-size:0 -- and the page
    itself is images only. An em or an inherited size would follow the
    view's font (the shield's, or his own) and move the gap."""

    def text_holders(self, body):
        """Each element's style that directly holds text (not a tag)."""
        import re
        return re.findall(r'<div[^>]*style="([^"]*)"[^>]*>([^<]+)</div>', body)

    def test_a_titled_page_with_bands(self):
        head = header(22, 11, u"page 3 of 338 · 2.1 Methods", 60,
                      whole=u"page 3 of 338 · 2.1 Methods, whole")
        body = page_body(PAGE, 800, 1000, bands=[(10, 10, 50, 5, BAND)],
                         pad_left=60, edge=BAND, head=head,
                         href_of=lambda i, b: "subl:x",
                         title_of=lambda i, b: "a note")
        held = self.text_holders(body)
        self.assertEqual(len(held), 1, body)
        self.assertIn("font-size:11px;", held[0][0])
        for style in __import__("re").findall(r'style="([^"]*)"', body):
            if "font-size" not in style:
                # Only the body itself and the page's padding div: no text.
                self.assertIn(style, ("margin:0; padding:0;",
                                      "padding-left:60px;"), style)
            else:
                self.assertRegex(style, r"font-size:(\d+px|0);")


class TestTitleText(unittest.TestCase):
    """What a title says, and where it is cut.

    The title row in the page's block never wraps: it runs on and widens
    the layout, which past the viewport is a horizontal scrollbar under
    every page (the fold's rig, RW). So it is cut to the paper, and only
    its section is ever cut.
    """

    HEAD = u"page 3 of 338 · "

    def test_no_section_is_the_number_alone(self):
        self.assertEqual(title_text(2, 338, "", 100), ("page 3 of 338", None))

    def test_a_section_that_fits_is_whole_and_has_no_tooltip(self):
        self.assertEqual(title_text(2, 338, "2.1 Methods", 100),
                         (self.HEAD + "2.1 Methods", None))

    def test_a_long_section_is_cut_at_a_word_and_kept_whole_beside(self):
        section = "Results of the second experiment and what they mean"
        got, whole = title_text(2, 338, section, 40)
        self.assertEqual(got, self.HEAD + u"Results of the second…")
        self.assertEqual(whole, self.HEAD + section)
        self.assertLessEqual(text_width(got), 40)

    def test_the_number_is_never_cut(self):
        got, whole = title_text(337, 338, "Appendix", 5)
        self.assertTrue(got.startswith(u"page 338 of 338 · "), got)
        self.assertEqual(whole, u"page 338 of 338 · Appendix")

    def test_a_wide_character_counts_two(self):
        """Eight CJK characters are sixteen columns, not eight. Counted as
        eight, a Japanese section ran twice as far as its budget."""
        latin = "abcdefghij"
        cjk = u"日本語の章題です"
        cols = len(self.HEAD) + 10
        self.assertEqual(title_text(2, 338, latin, cols),
                         (self.HEAD + latin, None))
        got, whole = title_text(2, 338, cjk, cols)
        self.assertEqual(whole, self.HEAD + cjk)
        self.assertEqual(got, self.HEAD + cjk[:4] + u"…")
        self.assertLessEqual(text_width(got), cols)

    def test_the_status_bar_cut_is_the_one_it_always_was(self):
        """viewer._shorten moved here and learned to count widths; with
        `len`, which the status bar passes, what it gives changed in one
        case only, on purpose: the next test."""
        self.assertEqual(shorten("Selection of the Method for Everything", 20),
                         u"Selection of the…")
        self.assertEqual(shorten("Supercalifragilisticexpialidocious", 10),
                         u"Supercalif…")
        self.assertEqual(shorten("short", 44), "short")

    def test_a_word_ending_exactly_at_the_budget_is_kept(self):
        """The budget ends right after a word, on the space: that word fits
        whole and stays. Going back to the last space dropped it, in the
        status bar and in the titles alike (2026-09-13)."""
        self.assertEqual(shorten("Selection of the Method", 16),
                         u"Selection of the…")
        section = "2.1 Estimation of the parameters under uncertainty"
        got, whole = title_text(2, 338, section, len(self.HEAD) + 33)
        self.assertEqual(got, self.HEAD + u"2.1 Estimation of the parameters…")
        self.assertEqual(whole, self.HEAD + section)

    def test_the_budget_is_the_paper_over_six_point_one_px(self):
        self.assertEqual(title_columns(800), 131)           # 800 / 6.1
        self.assertEqual(title_columns(800, scale=2.0), 65)

    def test_ib16_a_smaller_title_holds_more_columns(self):
        """Row ib16: the 6.1 px a character, measured at 11 px, scaled by
        the size drawn (page_title_size)."""
        self.assertGreater(title_columns(800, size=9), title_columns(800))
        self.assertEqual(title_columns(800, size=22), 65)


class TestTightenedScale(unittest.TestCase):
    """What poll() does when a title is seen running past its page."""

    def test_one_reading_corrects_by_the_overflow_it_saw(self):
        self.assertAlmostEqual(tightened_scale(1.0, 1200, 800), 1.5)
        self.assertAlmostEqual(tightened_scale(1.0, 801, 800), 1.1)

    def test_a_reading_that_never_improves_stops_at_the_bound(self):
        """A width the titles cannot explain must not cut them forever,
        nor re-push the page set eight times a second."""
        scale, steps = 1.0, 0
        while True:
            tighter = tightened_scale(scale, 1000, 800)
            if tighter is None:
                break
            self.assertGreater(tighter, scale)
            scale, steps = tighter, steps + 1
            self.assertLess(steps, 20, "tightening did not stop")
        self.assertEqual(scale, overlay.TITLE_SCALE_MAX)


class TestHeaderMarkup(unittest.TestCase):
    """The header: one div, on the editor's background, at the head of the
    page's own body (inline pages, 2026-11-20)."""

    def test_the_whole_markup(self):
        self.assertEqual(
            header(22, 11, "page 3 of 338", 60),
            '<div style="padding-top:8px; height:14px; font-size:11px; '
            'line-height:12px; padding-left:60px; '
            'color:color(var(--foreground) a(0.5));">page 3 of 338</div>')

    def test_the_document_s_text_is_escaped(self):
        got = header(22, 11, u"page 1 of 2 · <b>R&D</b>")
        self.assertIn("&lt;b&gt;R&amp;D&lt;/b&gt;", got)
        self.assertNotIn("<b>", got)

    def test_no_tooltip_unless_it_was_cut(self):
        self.assertNotIn("title=", header(22, 11, "page 3 of 338"))

    def test_the_tooltip_is_on_the_header_s_own_div(self):
        got = header(22, 11, u"page 3 of 338 · Res…",
                     whole=u'page 3 of 338 · Results "so" & more')
        self.assertTrue(got.startswith(
            u'<div title="page 3 of 338 · Results '
            u'&quot;so&quot; &amp; more" style="'), got)
        self.assertEqual(got.count("<div"), 1)
        self.assertEqual(got.count("title="), 1)


class TestTheHeaderHeadsThePage(unittest.TestCase):
    """Row ib1's markup half: the body is BODY_OPEN, the header, the page
    div, then the bands; no header, the body of before."""

    def test_the_order(self):
        head = header(22, 11, "page 3 of 338", 60)
        body = page_body(PAGE, 800, 1000, bands=[(10, 10, 50, 5, BAND)],
                         pad_left=60, head=head)
        page_div = '<div style="padding-left:60px;"><img src="%s"' % PAGE
        self.assertTrue(body.startswith(BODY_OPEN + head + page_div), body)
        self.assertLess(body.index(page_div), body.index(BAND))
        self.assertTrue(body.endswith("</body>"))

    def test_the_bands_do_not_move_with_the_head(self):
        """Every band is lifted from the bottom of the page box, so the
        header above the page moves none of them."""
        args = dict(bands=[(10, 10, 50, 5, BAND)], pad_left=60, edge=BAND)
        plain = page_body(PAGE, 800, 1000, **args)
        head = header(22, 11, "page 3 of 338", 60)
        titled = page_body(PAGE, 800, 1000, head=head, **args)
        self.assertEqual(titled, plain.replace(BODY_OPEN, BODY_OPEN + head, 1))

    def test_without_a_head_the_body_carries_no_title(self):
        body = page_body(PAGE, 800, 1000, pad_left=60)
        for mark in ("font-size:1", "var(--foreground)", "page "):
            self.assertNotIn(mark, body)


class TestModuleIsPure(unittest.TestCase):

    def test_no_sublime(self):
        self.assertFalse(hasattr(overlay, "sublime"))
        self.assertNotIn("sublime", sys.modules)


if __name__ == "__main__":
    unittest.main()


class TestBubble(unittest.TestCase):
    """H8 (the better undo, design rev 4 8.4): the bubble's rows, in the
    form the rig measured exact (RQ6): band images for the box, one lifted
    row per text line."""

    FILL, EDGE = "data:image/png;base64,FILL", "data:image/png;base64,EDGE"

    def rows(self, text, rect=(40, 14, 58, 32), w=600, h=800, size=11):
        return overlay.bubble_rows(text, rect, w, h, size, self.FILL,
                                   self.EDGE)

    def box(self, html):
        """The fill's (x, top lift, height, width)."""
        import re
        m = re.search(r'top:-(\d+)px; margin-bottom:-(\d+)px; '
                      r'padding-left:(\d+)px;"><img src="%s" width="(\d+)" '
                      r'height="(\d+)">' % self.FILL, html)
        return tuple(int(v) for v in m.groups())

    def test_one_to_four_lines_are_24_38_52_66_by_290(self):
        for n, want in ((1, 24), (2, 38), (3, 52), (4, 66)):
            text = "\n".join(["line %d" % i for i in range(n)])
            html, cut = self.rows(text)
            lift, margin, x, w, h = self.box(html)
            self.assertEqual((w, h, margin), (290, want, want))
            self.assertEqual(lift, 800 - 14)
            self.assertFalse(cut)
            self.assertEqual(html.count("color:var(--foreground)"), n)

    def test_each_text_row_is_lifted_exactly(self):
        html, _cut = self.rows("one\ntwo")
        self.assertIn('<div style="position:relative; top:-781px; '
                      'margin-bottom:-14px; padding-left:69px; height:14px; '
                      'font-size:11px; line-height:14px; '
                      'color:var(--foreground);">one</div>', html)
        self.assertIn('top:-767px; margin-bottom:-14px; padding-left:69px;',
                      html)
        # The four hairlines, each its own band row.
        self.assertEqual(html.count(self.EDGE), 4)
        self.assertNotIn("<br>", html)

    def test_right_of_the_note_else_left_and_clamped(self):
        html, _ = self.rows("x", rect=(40, 14, 58, 32))
        self.assertEqual(self.box(html)[2], 64)
        html, _ = self.rows("x", rect=(500, 14, 518, 32))
        self.assertEqual(self.box(html)[2], 500 - 6 - 290)
        html, _ = self.rows("x", rect=(100, 790, 118, 808), w=300)
        lift, _m, x, _w, h = self.box(html)
        self.assertEqual(x, 0)
        self.assertEqual(800 - lift + h, 800)    # clamped to the bottom

    def test_too_small_a_page_has_no_bubble(self):
        self.assertEqual(self.rows("x", w=69), (None, False))
        self.assertIsNotNone(self.rows("x", w=70)[0])
        self.assertEqual(self.rows("x", h=23), (None, False))
        self.assertIsNotNone(self.rows("x", h=24)[0])
        # The inner width follows a narrow page.
        html, _ = self.rows("x", w=200)
        self.assertEqual(self.box(html)[3], 200 - 18 + 10)

    def test_four_lines_at_most_and_an_ellipsis(self):
        text = "\n".join("line %d" % i for i in range(9))
        html, cut = self.rows(text)
        self.assertTrue(cut)
        self.assertEqual(html.count("color:var(--foreground)"), 4)
        self.assertIn("line 3…</div>", html)
        long_word = "w" * 400
        lines, cut = overlay.bubble_lines(long_word, 45)
        self.assertTrue(cut)
        self.assertTrue(all(overlay.text_width(l) <= 45 for l in lines))

    def test_cjk_counts_double(self):
        lines, _cut = overlay.bubble_lines("漢" * 30, 20)
        self.assertEqual([overlay.text_width(l) for l in lines[:1]], [20])

    def test_escaped_and_no_text(self):
        html, _ = self.rows("<b>&")
        self.assertIn(">&lt;b&gt;&amp;</div>", html)
        html, _ = self.rows("  ")
        self.assertIn(">(no text)</div>", html)

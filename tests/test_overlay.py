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
sys.path.insert(0, os.path.dirname(HERE))

import overlay
from overlay import band_row, centre_pad, clamp_bands, page_body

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


class TestCentrePad(unittest.TestCase):

    def test_centres_a_narrow_page(self):
        self.assertEqual(centre_pad(400, 1000), 300)

    def test_zero_when_the_page_fills_the_viewport(self):
        self.assertEqual(centre_pad(1000, 1000), 0)

    def test_zero_when_zoomed_past_fit_width(self):
        """Horizontal scrolling already works; centring must not fight it."""
        self.assertEqual(centre_pad(2800, 1412), 0)

    def test_margin_is_taken_off_the_room_available(self):
        self.assertEqual(centre_pad(400, 1000, margin=100), 250)

    def test_never_pushes_the_page_past_the_viewport(self):
        for page in range(10, 1400, 37):
            pad = centre_pad(page, 1412, margin=28)
            self.assertLessEqual(pad + page, 1412)


class TestModuleIsPure(unittest.TestCase):

    def test_no_sublime(self):
        self.assertFalse(hasattr(overlay, "sublime"))
        self.assertNotIn("sublime", sys.modules)


if __name__ == "__main__":
    unittest.main()

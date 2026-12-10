"""Unit tests for layout.py. Pure stdlib: python3 tests/test_layout.py

layout.py never imports sublime, so all of this runs headless. The page boxes
below mirror the verified fixtures in tests/fixtures, including the rotated
page in rotated-and-large.pdf, whose rendered box is the swapped one.
"""

import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "core"))

from layout import (Layout, MAX_CHROME, chunk_key, drawn_px, dropped_for_budget,
                    nearest_range, next_index_chunk, page_priority,
                    pixel_step, render_px, declared_height)


class PageBox(object):
    """Stand-in for renderer.PageBox -- layout.py only reads w_pt/h_pt, and
    depending on renderer.py here would drag subprocess probing into a pure
    unit test."""

    def __init__(self, w_pt, h_pt, ox_pt=0.0, oy_pt=0.0):
        self.w_pt = w_pt
        self.h_pt = h_pt
        self.ox_pt = ox_pt
        self.oy_pt = oy_pt


def boxes(*sizes):
    return [PageBox(w, h) for (w, h) in sizes]


# Ground truth measured from the fixtures.
SLIDES = boxes(*[(960.0, 540.0)] * 4)
INHERITED = boxes(*[(595.0, 842.0)] * 21)
ROTATED = boxes(*[(612.0, 792.0)] * 338)
ROTATED[111] = PageBox(792.0, 612.0)        # page 112 carries /Rotate 90
# The two font-free fixtures. Both boxes read the same from mutool and from
# pdftoppm; 256x192 pt is the smallest page in the corpus.
SCANNED = boxes(*[(595.0, 842.0)] * 2)
PHOTOGRAPH = boxes(*[(256.0, 192.0)] * 2)
SINGLE = boxes((612.0, 792.0))
MIXED = boxes((612.0, 792.0), (960.0, 540.0), (595.0, 842.0),
              (792.0, 612.0), (200.0, 2000.0))

DOCS = {"slides": SLIDES, "inherited": INHERITED, "rotated": ROTATED,
        "scanned": SCANNED, "photograph": PHOTOGRAPH,
        "single": SINGLE, "mixed": MIXED}


class TestSizing(unittest.TestCase):

    def test_aspect_and_1to1_mapping(self):
        lay = Layout(SLIDES)
        lay.set_width(800)
        self.assertEqual(lay.page_size(0), (800, 450))       # 800 * 540/960

    def test_rotated_page_uses_rendered_box(self):
        lay = Layout(ROTATED)
        lay.set_width(612)
        self.assertEqual(lay.page_size(0), (612, 792))
        self.assertEqual(lay.page_size(111), (612, 473))     # 612 * 612/792

    def test_heights_round_up_as_the_rasterisers_do(self):
        """mutool and pdftoppm draw ceil(exact - 0.001) rows; the declared
        height must be that, or minihtml squeezes the PNG by a row."""
        lay = Layout(boxes((595.276, 841.89), (612.0, 792.0), (960.0, 540.0)))
        lay.set_width(1809)
        self.assertEqual(lay.page_size(0), (1809, 2559))     # 2558.44
        lay.set_width(1000)
        self.assertEqual(lay.page_size(1), (1000, 1295))     # 1294.12
        self.assertEqual(lay.page_size(2), (1000, 563))      # 562.5
        lay.set_width(800)
        self.assertEqual(lay.page_size(2), (800, 450))       # exact: no row more
        self.assertEqual(drawn_px(450.0009), 450)            # float noise
        self.assertEqual(drawn_px(450.002), 451)

    def test_scale_one_is_the_rule_before_077(self):
        """At display scale 1.0 every declared size is drawn_px's, exactly
        as before 077 -- whether the scale is left out or given -- for every
        fixture's boxes at 400 widths."""
        for name, doc in sorted(DOCS.items()):
            lay, given = Layout(doc), Layout(doc)
            for width in range(600, 2000, 7):
                lay.set_width(width)
                given.set_width(width, 1.0)
                for i in range(min(lay.n_pages(), 8)):
                    w_pt, h_pt = doc[i].w_pt, doc[i].h_pt
                    want = (width, max(1, drawn_px(width * h_pt / w_pt)))
                    self.assertEqual(lay.page_size(i), want, (name, width))
                    self.assertEqual(given.page_size(i), want, (name, width))

    def test_the_heights_at_a_scale_are_on_the_grid(self):
        """077 rows: at a display scale the declared height is the multiple
        of pixel_step nearest the exact height E (at least one step), so
        H x s is a whole number of device px -- the rows the renderer is
        asked for (renderer.raster_dims) -- and the stretch is at most half
        a step; a page thinner than half a step (aspect < st / (2W)) is one
        step tall (X-DPI-STRIP)."""
        for scale in (1.25, 1.5, 1.75, 2.0):
            step = pixel_step(scale)
            for name in ("inherited", "rotated", "slides", "mixed"):
                doc = DOCS[name]
                lay = Layout(doc)
                for width in range(800, 1600, step):
                    lay.set_width(width, scale)
                    for i in range(min(lay.n_pages(), 6)):
                        exact = width * doc[i].h_pt / doc[i].w_pt
                        w, h = lay.page_size(i)
                        label = (scale, name, width, i)
                        self.assertEqual(w, width)
                        self.assertEqual(h % step, 0, label)
                        self.assertEqual(h * scale, int(h * scale), label)
                        self.assertLessEqual(abs(h - exact), step / 2.0,
                                             label)
                        self.assertEqual(h, declared_height(
                            width, scale, doc[i].h_pt / doc[i].w_pt))
        lay = Layout(boxes((14400.0, 15.0)))       # a strip: E 1.48 at 1424
        lay.set_width(1424, 1.25)
        self.assertEqual(lay.page_size(0), (1424, 4))

    def test_his_real_scales_measured_pages(self):
        """verify.pdf p. 1 at his real 125 and 150 % widths (1424, 1168):
        E 2013.94 and 1651.88 -> 2012 (503 steps of 4) and 1652, drawn at
        exactly 1780 x 2515 and 1752 x 2478."""
        lay = Layout(boxes((595.276, 841.89)))
        lay.set_width(1424, 1.25)
        self.assertEqual(lay.page_size(0), (1424, 2012))
        lay.set_width(1168, 1.5)
        self.assertEqual(lay.page_size(0), (1168, 1652))

    def test_a_scale_change_alone_lays_out_again(self):
        lay = Layout(boxes((595.276, 841.89)) * 3)
        lay.set_width(1000, 1.0)
        before = (lay.page_size(0), lay.total_height())
        self.assertEqual(before[0], (1000, 1415))           # 1414.29, up
        lay.set_width(1000, 1.25)      # nearest multiple of 4: 1416
        self.assertEqual(lay.page_size(0), (1000, 1416))
        self.assertNotEqual(lay.total_height(), before[1])
        self.assertEqual(lay.scale, 1.25)

    def test_y_ratio_is_the_declared_over_the_exact_height(self):
        """k = H / E at a scale, so the maps follow the page drawn at H rows;
        exactly 1.0 at 1.0 (H / E there would ADD an offset: drawn_px's
        extra row is padding, the ink uniform; the attack's trap 1) and for
        a box that was not read."""
        lay = Layout(boxes((595.276, 841.89), (0.0, 0.0), (960.0, 540.0)))
        lay.set_width(1424, 1.0)
        self.assertEqual([lay.y_ratio(i) for i in range(3)], [1.0] * 3)
        lay.set_width(1424, 1.25)
        exact = 1424 * 841.89 / 595.276
        self.assertAlmostEqual(lay.y_ratio(0), 2012 / exact, places=12)
        self.assertNotEqual(lay.y_ratio(0), 1.0)
        self.assertEqual(lay.y_ratio(1), 1.0)       # not read: as before
        self.assertAlmostEqual(lay.y_ratio(2), 800 / (1424 * 0.5625))  # E 801
        sx, sy = lay.page_scale(0)
        self.assertAlmostEqual(sx, 1424 / 595.276)
        self.assertAlmostEqual(sy, sx * lay.y_ratio(0))

    def test_y_at_and_point_pt_round_trip_with_the_stretch(self):
        """The page's foot in points lands at the box's foot (H, not E),
        and a press there reads back the same point: y_at and point_pt are
        one map, y_ratio in both directions. Without k the foot would land
        1.94 units above the box's end at 125 %."""
        lay = Layout(boxes((595.276, 841.89), (612.0, 792.0)), chrome=22.0)
        for scale, width in ((1.25, 1424), (1.5, 1168), (1.75, 1000),
                             (2.0, 613), (1.0, 1427)):
            lay.set_width(width, scale)
            for page in (0, 1):
                top = lay.offsets()[page] + lay.chrome
                h_pt = lay.boxes[page].h_pt
                h = lay.page_size(page)[1]
                foot = lay.y_at(page, h_pt)
                if scale != 1.0:
                    self.assertAlmostEqual(foot - top, h, places=6)
                for y_pt in (0.0, 100.0, 421.0, h_pt * 0.9, h_pt - 0.5):
                    y = lay.y_at(page, y_pt)
                    got = lay.point_pt(30.0, y, 0.0)
                    self.assertEqual(got[0], page)
                    self.assertAlmostEqual(got[2], y_pt, places=6,
                                           msg=(scale, width, page, y_pt))
                    self.assertAlmostEqual(got[1], 30.0 * lay.boxes[page]
                                           .w_pt / width, places=9)
        lay.set_width(1424, 1.25)
        exact = 1424 * 841.89 / 595.276
        self.assertAlmostEqual(lay.y_at(0, 841.89) - lay.chrome,
                               exact * (2012 / exact), places=6)

    def test_pixel_step_and_render_px(self):
        self.assertEqual([pixel_step(s) for s in
                          (1.0, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0, 1.125)],
                         [1, 4, 2, 4, 1, 2, 1, 8])
        self.assertEqual(pixel_step(1.1), 1)   # none within 8 units
        for scale in (1.0, 1.25, 1.5, 1.75, 2.0):
            step = pixel_step(scale)
            for width in range(0, 400, step):
                self.assertEqual(render_px(width, scale), width * scale)
        self.assertEqual(render_px(1169, 1.5), 1754)        # 1753.5, up
        self.assertEqual(render_px(1427, 1.0), 1427)

    def test_width_is_clamped_and_heights_stay_positive(self):
        lay = Layout(MIXED)
        lay.set_width(0)
        self.assertEqual(lay.page_size(0)[0], 1)
        for i in range(lay.n_pages()):
            self.assertGreaterEqual(lay.page_size(i)[1], 1)

    def test_degenerate_box_does_not_divide_by_zero(self):
        lay = Layout([PageBox(0.0, 0.0)])
        lay.set_width(500)
        self.assertEqual(lay.page_size(0), (500, 500))

    def test_set_width_invalidates_offsets(self):
        lay = Layout(SLIDES)
        lay.set_width(800)
        before = lay.total_height()
        lay.set_width(1600)
        self.assertAlmostEqual(lay.total_height(),
                               2 * (before - 4 * lay.chrome) + 4 * lay.chrome)


class TestOffsets(unittest.TestCase):

    def test_cumulative_and_total(self):
        lay = Layout(SLIDES, chrome=24.0)
        lay.set_width(960)
        self.assertEqual(lay.offsets(), [0.0, 564.0, 1128.0, 1692.0])
        self.assertEqual(lay.total_height(), 2256.0)

    def test_single_page(self):
        lay = Layout(SINGLE, chrome=24.0)
        lay.set_width(612)
        self.assertEqual(lay.offsets(), [0.0])
        self.assertEqual(lay.total_height(), 816.0)

    def test_mixed_sizes_accumulate_per_page(self):
        lay = Layout(MIXED, chrome=24.0)
        lay.set_width(600)
        heights = [lay.page_size(i)[1] for i in range(lay.n_pages())]
        expect, y = [], 0.0
        for h in heights:
            expect.append(y)
            y += 24.0 + h
        self.assertEqual(lay.offsets(), expect)
        self.assertEqual(lay.total_height(), y)

    def test_offsets_are_cached(self):
        lay = Layout(ROTATED)
        lay.set_width(800)
        self.assertIs(lay.offsets(), lay.offsets())

    def test_empty_document(self):
        lay = Layout([])
        self.assertEqual(lay.offsets(), [])
        self.assertEqual(lay.total_height(), 0.0)
        self.assertEqual(lay.visible_range(0, 900), (0, -1))
        self.assertEqual(lay.window(0, -1, 3), [])
        self.assertEqual(lay.anchor_from(120.0), (0, 0.0))
        self.assertEqual(lay.position_from_anchor(0, 0.5), 0.0)


class TestPageTop(unittest.TestCase):
    """Scrolling to a page must land INSIDE it, not on its edge.

    offsets[i] is the boundary between page i-1 and page i. Landing there
    and then reading the page back out of the viewport is a ratchet: any
    downward drift answers i-1, that gets remembered, and the next open
    starts one page lower. It was reported as "it decrements by one each
    time I reopen".
    """

    def lay(self):
        lay = Layout(MIXED, chrome=24.0)
        lay.set_width(600)
        return lay

    def test_the_page_reads_back_as_itself(self):
        lay = self.lay()
        for i in range(lay.n_pages()):
            first, _last = lay.visible_range(lay.page_top(i), 700.0)
            self.assertEqual(first, i, "page %d" % i)

    def test_it_survives_a_recalibration(self):
        # The drift that actually happens: chrome is an estimate, the first
        # real layout_extent() reading corrects it, and every offset after
        # page 0 moves. A viewport parked on offsets[i] is then in page i-1.
        lay = self.lay()
        tops = [lay.page_top(i) for i in range(lay.n_pages())]
        edges = list(lay.offsets())
        measured = lay.total_height() + 0.6 * lay.n_pages()
        self.assertNotEqual(lay.calibrate(measured), 24.0)
        moved = [i for i in range(1, lay.n_pages())
                 if lay.visible_range(edges[i], 700.0)[0] != i]
        self.assertTrue(moved, "the boundary has to drift, or there is "
                               "nothing here to be robust against")
        for i in range(lay.n_pages()):
            self.assertEqual(lay.visible_range(tops[i], 700.0)[0], i,
                             "page %d after recalibration" % i)

    def test_page_zero_is_the_top_of_the_document(self):
        self.assertEqual(self.lay().page_top(0), 0.0)

    def test_out_of_range_is_clamped(self):
        lay = self.lay()
        self.assertEqual(lay.page_top(9999), lay.page_top(lay.n_pages() - 1))


class TestCalibrate(unittest.TestCase):

    def test_recovers_real_chrome(self):
        lay = Layout(INHERITED, chrome=24.0)
        lay.set_width(700)
        h = lay.page_size(0)[1]
        measured = 21 * (26.5 + h)              # what the view would report
        self.assertAlmostEqual(lay.calibrate(measured), 26.5)
        self.assertAlmostEqual(lay.total_height(), measured)

    def test_calibration_does_not_disturb_page_heights(self):
        lay = Layout(MIXED, chrome=24.0)
        lay.set_width(640)
        before = [lay.page_size(i) for i in range(lay.n_pages())]
        lay.calibrate(lay.total_height() + 5 * 3.0)
        self.assertEqual([lay.page_size(i) for i in range(lay.n_pages())],
                         before)
        self.assertAlmostEqual(lay.chrome, 27.0)

    def test_unsettled_readings_are_ignored(self):
        lay = Layout(SLIDES, chrome=24.0)
        lay.set_width(800)
        pages = sum(lay.page_size(i)[1] for i in range(4))
        for bogus in (0, -100, None, 1.0, pages - 1.0,
                      pages + 4 * (MAX_CHROME + 1)):
            self.assertEqual(lay.calibrate(bogus), 24.0)
        self.assertEqual(lay.chrome, 24.0)

    def test_empty_document_calibration_is_a_noop(self):
        lay = Layout([], chrome=24.0)
        self.assertEqual(lay.calibrate(500.0), 24.0)


class TestVisibleRange(unittest.TestCase):

    def reference(self, lay, top, height):
        """Every page whose box overlaps [top, top + height)."""
        offsets = lay.offsets()
        bottom = top + height
        return [i for i in range(lay.n_pages())
                if offsets[i] < bottom and offsets[i] + lay.page_span(i) > top]

    def check(self, lay, top, height):
        first, last = lay.visible_range(top, height)
        self.assertLessEqual(first, last, "first > last at y=%r" % (top,))
        self.assertTrue(0 <= first < lay.n_pages())
        self.assertTrue(0 <= last < lay.n_pages())
        expect = self.reference(lay, top, height)
        if expect:
            self.assertEqual((first, last), (expect[0], expect[-1]),
                             "y=%r h=%r" % (top, height))
            self.assertEqual(list(range(first, last + 1)), expect)
        return first, last

    def test_matches_reference_over_many_positions(self):
        rng = random.Random(20260817)
        for name, doc in DOCS.items():
            for width in (120, 613, 800, 1440, 4000):
                lay = Layout(doc, chrome=24.0)
                lay.set_width(width)
                total = lay.total_height()
                offsets = lay.offsets()
                probes = [0.0, total - 1.0, total / 2.0]
                probes += list(offsets[:4])
                probes += [o - 0.5 for o in offsets[:4]]
                probes += [o + 0.5 for o in offsets[:4]]
                probes += [rng.uniform(0.0, max(1.0, total)) for _ in range(60)]
                for top in probes:
                    for vh in (0.0, 1.0, 200.0, 900.0, 5000.0):
                        if top < 0:
                            continue
                        self.check(lay, top, vh)

    def test_page_taller_than_viewport(self):
        lay = Layout(INHERITED, chrome=24.0)
        lay.set_width(1200)                     # 1200x1698 pages, tall
        first, last = lay.visible_range(lay.offsets()[3] + 100.0, 900.0)
        self.assertEqual((first, last), (3, 3))

    def test_boundaries(self):
        lay = Layout(SLIDES, chrome=24.0)
        lay.set_width(960)                      # spans 564 each
        self.assertEqual(lay.visible_range(0.0, 564.0), (0, 0))
        self.assertEqual(lay.visible_range(0.0, 565.0), (0, 1))
        self.assertEqual(lay.visible_range(564.0, 1.0), (1, 1))
        self.assertEqual(lay.visible_range(563.0, 2.0), (0, 1))
        self.assertEqual(lay.visible_range(0.0, 100000.0), (0, 3))

    def test_zero_height_viewport_still_names_a_page(self):
        lay = Layout(SLIDES, chrome=24.0)
        lay.set_width(960)
        self.assertEqual(lay.visible_range(600.0, 0.0), (1, 1))

    def test_overscroll_clamps_both_ends(self):
        lay = Layout(SLIDES, chrome=24.0)
        lay.set_width(960)
        self.assertEqual(lay.visible_range(-500.0, 300.0), (0, 0))
        self.assertEqual(lay.visible_range(-500.0, 900.0), (0, 0))
        self.assertEqual(lay.visible_range(1e9, 900.0), (3, 3))
        self.assertEqual(lay.visible_range(lay.total_height(), 900.0), (3, 3))

    def test_single_page_document_is_always_page_zero(self):
        lay = Layout(SINGLE, chrome=24.0)
        lay.set_width(800)
        for top in (-10.0, 0.0, 5.0, 500.0, 1e6):
            self.assertEqual(lay.visible_range(top, 700.0), (0, 0))


class TestWindow(unittest.TestCase):

    def test_prefetch_and_clamping(self):
        lay = Layout(ROTATED, chrome=24.0)
        lay.set_width(800)
        self.assertEqual(lay.window(10, 12, 2), [8, 9, 10, 11, 12, 13, 14])
        self.assertEqual(lay.window(0, 1, 3), [0, 1, 2, 3, 4])
        self.assertEqual(lay.window(336, 337, 3), [333, 334, 335, 336, 337])
        self.assertEqual(lay.window(5, 5, 0), [5])
        self.assertEqual(lay.window(5, 5, -4), [5])

    def test_window_of_an_empty_range(self):
        lay = Layout(SLIDES)
        lay.set_width(800)
        self.assertEqual(lay.window(0, -1, 2), [])

    def test_window_never_leaves_the_document(self):
        lay = Layout(SINGLE)
        lay.set_width(800)
        self.assertEqual(lay.window(0, 0, 50), [0])


class TestAnchor(unittest.TestCase):

    def round_trip_error(self, lay, y):
        page, frac = lay.anchor_from(y)
        self.assertTrue(0 <= page < lay.n_pages())
        return abs(lay.position_from_anchor(page, frac) - y)

    def test_round_trip_over_widths_and_documents(self):
        rng = random.Random(4107)
        worst = 0.0
        for name, doc in DOCS.items():
            for width in (120, 613, 800, 1440, 4000):
                lay = Layout(doc, chrome=24.0)
                lay.set_width(width)
                total = lay.total_height()
                probes = [0.0, total, total / 3.0]
                probes += list(lay.offsets()[:5])
                probes += [o + 0.25 for o in lay.offsets()[:5]]
                probes += [rng.uniform(0.0, total) for _ in range(200)]
                for y in probes:
                    worst = max(worst, self.round_trip_error(lay, y))
        # Floating point, not algebra: assert the error is far below one
        # layout unit rather than pretending fl(o + (y-o)/s*s) == y exactly.
        self.assertLess(worst, 1e-9, "worst round-trip error %r" % worst)

    def test_round_trip_after_calibration(self):
        lay = Layout(MIXED, chrome=24.0)
        lay.set_width(900)
        lay.calibrate(lay.total_height() + 5 * 2.75)
        for y in (0.0, 13.0, 501.5, lay.total_height() - 3.0):
            self.assertLess(self.round_trip_error(lay, y), 1e-9)

    def test_overscroll_round_trips_too(self):
        lay = Layout(SLIDES, chrome=24.0)
        lay.set_width(960)
        for y in (-250.0, -0.5, lay.total_height() + 400.0):
            page, frac = lay.anchor_from(y)
            self.assertAlmostEqual(lay.position_from_anchor(page, frac), y,
                                   places=9)

    def test_fraction_is_within_its_page(self):
        lay = Layout(MIXED, chrome=24.0)
        lay.set_width(700)
        offsets = lay.offsets()
        for i in range(lay.n_pages()):
            page, frac = lay.anchor_from(offsets[i] + 1.0)
            self.assertEqual(page, i)
            self.assertTrue(0.0 <= frac < 1.0)

    def test_anchor_survives_a_width_change(self):
        """Zoom keeps you on the same spot of the same page."""
        lay = Layout(MIXED, chrome=24.0)
        lay.set_width(700)
        y = lay.offsets()[3] + 0.5 * lay.page_span(3)
        page, frac = lay.anchor_from(y)
        self.assertEqual(page, 3)
        lay.set_width(1400)
        y2 = lay.position_from_anchor(page, frac)
        page2, frac2 = lay.anchor_from(y2)
        self.assertEqual(page2, 3)
        self.assertAlmostEqual(frac2, frac, places=9)

    def test_page_index_is_clamped_when_the_document_shrank(self):
        lay = Layout(SLIDES, chrome=24.0)
        lay.set_width(960)
        y = lay.position_from_anchor(99, 0.5)   # a recompile dropped pages
        self.assertAlmostEqual(y, lay.offsets()[3] + 0.5 * lay.page_span(3))
        self.assertAlmostEqual(lay.position_from_anchor(-4, 0.0), 0.0)


class TestEvict(unittest.TestCase):
    """dropped_for_budget, evict's rule (K1); also row L-a of the budget's
    rule (PLAN "The budget holds the prefetch")."""

    def test_no_op_under_budget(self):
        resident = dict((p, 100 * 1024) for p in range(10))
        self.assertEqual(
            dropped_for_budget(resident, [(4, 5)], 2 * 1024 * 1024), [])

    def test_drops_farthest_first_until_it_fits(self):
        resident = dict((p, 1000) for p in range(20))       # 20 KB resident
        dropped = dropped_for_budget(resident, [(10, 11)], 15000)
        # Distances from [10, 11]: 0 is 10 back, 19 is 8 ahead, so the tail
        # only starts losing pages once the head is down to the same distance.
        self.assertEqual(dropped, [0, 1, 2, 19, 3])
        remaining = sum(v for p, v in resident.items() if p not in dropped)
        self.assertLessEqual(remaining, 15000)

    def test_never_drops_a_visible_page(self):
        resident = dict((p, 900 * 1024) for p in range(30, 40))
        dropped = dropped_for_budget(resident, [(33, 36)],
                                     1024)              # absurdly tight
        self.assertEqual(sorted(dropped), [30, 31, 32, 37, 38, 39])
        for page in range(33, 37):
            self.assertNotIn(page, dropped)

    def test_visible_alone_over_budget_drops_nothing(self):
        resident = {5: 4 * 1024 * 1024, 6: 4 * 1024 * 1024}
        self.assertEqual(dropped_for_budget(resident, [(5, 6)], 1024), [])

    def test_a_scanned_page_evicts_more_than_a_vector_one(self):
        """Byte-budgeted, not count-based: one heavy page can free the budget
        where several light ones could not."""
        heavy = {0: 8 * 1024 * 1024, 4: 20 * 1024, 5: 20 * 1024,
                 6: 20 * 1024, 7: 20 * 1024}
        self.assertEqual(
            dropped_for_budget(heavy, [(5, 6)], 1024 * 1024), [0])

    def test_ties_prefer_dropping_pages_behind_the_viewport(self):
        resident = {8: 1000, 12: 1000, 10: 1000}
        self.assertEqual(
            dropped_for_budget(resident, [(10, 10)], 1500), [8, 12])

    def test_budget_of_zero_clears_everything_off_screen(self):
        resident = dict((p, 500) for p in range(6))
        self.assertEqual(sorted(dropped_for_budget(resident, [(2, 3)], 0)),
                         [0, 1, 4, 5])


class TestBudgetFit(unittest.TestCase):
    """The budget's rule (PLAN "The budget holds the prefetch"): K2 asks a
    page only if dropped_for_budget would keep it, a page never drawn
    charged 1 byte. L-a is TestEvict above; these are L-b to L-d."""

    def test_l_b_budget_zero_drops_every_page_off_screen(self):
        """Budget 0: no page costs 0 bytes, so even a candidate charged 1
        byte is dropped -- nothing off screen is asked -- and with no range
        on screen everything goes."""
        charges = dict((p, 1) for p in range(10))
        self.assertEqual(sorted(dropped_for_budget(charges, [(4, 5)], 0)),
                         [0, 1, 2, 3, 6, 7, 8, 9])
        self.assertEqual(sorted(dropped_for_budget(charges, [], 0)),
                         list(range(10)))

    def test_l_c_a_far_resident_page_goes_before_a_near_candidate(self):
        """A page the reader moved away from makes room for the window:
        the 1-byte candidate next to the screen is kept, the far resident
        page dropped."""
        charges = {0: 1000, 10: 500, 11: 1}
        self.assertEqual(dropped_for_budget(charges, [(10, 10)], 1500), [0])

    def test_l_d_raising_a_charge_never_keeps_a_dropped_page(self):
        """K1 is monotonic, which is what makes K2 true (a lower bound
        drops a subset) and evict's first pass safe: 500 seeded cases."""
        rng = random.Random(20261124)
        for case in range(500):
            pages = rng.sample(range(40), rng.randint(1, 14))
            charges = dict((p, rng.randint(1, 1000)) for p in pages)
            first = rng.randint(0, 39)
            ranges = [(first, first + rng.randint(0, 2))]
            if rng.random() < 0.5:
                other = rng.randint(0, 39)
                ranges.append((other, other))
            budget = rng.randint(0, sum(charges.values()))
            before = set(dropped_for_budget(charges, ranges, budget))
            raised = dict(charges)
            page = rng.choice(pages)
            raised[page] += rng.randint(1, 1000)
            after = set(dropped_for_budget(raised, ranges, budget))
            self.assertLessEqual(before, after,
                                 (case, charges, ranges, budget, page))


class TestLargeDocument(unittest.TestCase):
    """The 10,000-page target: offsets must be one O(N) sweep, and lookups
    must not walk the list."""

    def setUp(self):
        self.lay = Layout(boxes(*[(612.0, 792.0)] * 10000), chrome=24.0)
        self.lay.set_width(1000)

    def test_offsets_are_consistent_end_to_end(self):
        offsets = self.lay.offsets()
        span = self.lay.page_span(0)
        self.assertEqual(len(offsets), 10000)
        self.assertAlmostEqual(offsets[-1], 9999 * span)
        self.assertAlmostEqual(self.lay.total_height(), 10000 * span)

    def test_lookup_deep_in_the_document(self):
        span = self.lay.page_span(0)
        y = 7321 * span + 10.0
        self.assertEqual(self.lay.visible_range(y, 900.0)[0], 7321)
        page, frac = self.lay.anchor_from(y)
        self.assertEqual(page, 7321)
        self.assertAlmostEqual(self.lay.position_from_anchor(page, frac), y,
                               places=6)


class TestPointAt(unittest.TestCase):
    """The arithmetic a click lands on.

    A press on a page reports window coordinates; the viewer converts them
    with View.window_to_layout and hands the result here. Everything the
    annotation and inverse-search work does with a click starts from this
    function, so it is tested against the inverse -- page_top() -- rather
    than against numbers typed out by hand, which would only prove that two
    transcriptions agree.
    """

    def layout(self):
        lay = Layout(boxes((600, 800), (600, 800), (300, 800)), chrome=24.0)
        lay.set_width(600)
        return lay

    def test_the_top_of_every_page_is_that_page(self):
        lay = self.layout()
        for i in range(lay.n_pages()):
            got = lay.point_at(0, lay.offsets()[i] + lay.chrome)
            self.assertIsNotNone(got, "page %d" % i)
            page, _x, y = got
            self.assertEqual(page, i)
            self.assertAlmostEqual(y, 0.0, places=6)

    def test_page_top_round_trips_for_every_page_but_the_first(self):
        # page_top(0) is 0.0 by contract -- the top of the document is not a
        # boundary -- so it lands in page 0's chrome and not on the image.
        lay = self.layout()
        for i in range(1, lay.n_pages()):
            got = lay.point_at(0, lay.page_top(i))
            self.assertIsNotNone(got, "page %d" % i)
            self.assertEqual(got[0], i)
            self.assertAlmostEqual(got[2], 0.0, places=6)

    def test_a_point_in_the_chrome_is_on_no_page(self):
        lay = self.layout()
        for i in range(1, lay.n_pages()):
            top = lay.offsets()[i]
            self.assertIsNone(lay.point_at(0, top))            # the line
            self.assertIsNone(lay.point_at(0, top + lay.chrome - 0.5))

    def test_above_the_first_page_and_past_the_last(self):
        lay = self.layout()
        self.assertIsNone(lay.point_at(0, -1.0))
        self.assertIsNone(lay.point_at(0, lay.total_height()))
        self.assertIsNone(lay.point_at(0, lay.total_height() + 500))

    def test_beside_the_paper_is_on_no_page(self):
        lay = self.layout()
        inside = lay.offsets()[1] + lay.chrome + 10
        width = lay.page_size(1)[0]
        self.assertIsNotNone(lay.point_at(0, inside))
        self.assertIsNotNone(lay.point_at(width - 1, inside))
        self.assertIsNone(lay.point_at(width, inside))
        self.assertIsNone(lay.point_at(-1, inside))

    def test_centring_offset_comes_off_x(self):
        """The viewer shifts the image and every band by the same padding,
        so a click has to be shifted back by it before it means anything."""
        lay = self.layout()
        inside = lay.offsets()[1] + lay.chrome + 10
        self.assertEqual(lay.point_at(120, inside, pad_left=100)[1], 20.0)
        # Left of the padded page is off the paper, not at x=0.
        self.assertIsNone(lay.point_at(99, inside, pad_left=100))

    def test_the_narrow_last_page_is_narrower_to_click_too(self):
        """A page of a different aspect is laid out at the same width here,
        so this guards the day that stops being true rather than today."""
        lay = self.layout()
        inside = lay.offsets()[2] + lay.chrome + 10
        width = lay.page_size(2)[0]
        self.assertIsNotNone(lay.point_at(width - 1, inside))
        self.assertIsNone(lay.point_at(width, inside))

    def test_every_y_in_the_document_is_either_a_page_or_chrome(self):
        """Swept, not sampled: an off-by-one at a boundary is exactly the
        bug this function would have, and it would show as a click landing
        on the page above."""
        lay = self.layout()
        step = 0.5
        y = 0.0
        seen = set()
        while y < lay.total_height():
            got = lay.point_at(0, y)
            if got is not None:
                page, _x, y_px = got
                seen.add(page)
                self.assertGreaterEqual(y_px, 0.0)
                self.assertLess(y_px, lay._page_heights()[page])
                # and it agrees with the page anchor_from would name
                self.assertEqual(page, lay.anchor_from(y)[0])
            y += step
        self.assertEqual(seen, set(range(lay.n_pages())))


class TestPointPt(unittest.TestCase):
    """The same click, in the units the content is in.

    point_at answers in image pixels; spans, hits, links and annotations are
    all in stext points. point_pt is that one division, and it is checked
    against pdftext.scale_rects -- the function that does the multiplication
    on the way out -- rather than against arithmetic written twice. If the
    two ever disagree, a highlight is drawn somewhere other than where the
    click that asked for it landed, and nothing else in the package would
    say so.
    """

    def layout(self, width=900):
        lay = Layout(boxes((612, 792), (612, 792), (306, 792)), chrome=24.0)
        lay.set_width(width)
        return lay

    def test_a_rect_drawn_from_a_point_contains_that_point(self):
        import pdftext
        lay = self.layout()
        for page in range(lay.n_pages()):
            top = lay.offsets()[page] + lay.chrome
            for dx, dy in ((0.0, 0.0), (3.0, 11.0), (250.0, 400.0)):
                x_px = min(dx, lay.page_size(page)[0] - 1)
                y_px = min(dy, lay._page_heights()[page] - 1)
                got = lay.point_pt(x_px, top + y_px)
                self.assertIsNotNone(got, "page %d" % page)
                p, x_pt, y_pt = got
                self.assertEqual(p, page)
                # Round-trip through the exporting side, as a 1x1 rect.
                back = pdftext.scale_rects(
                    [(x_pt, y_pt, x_pt + 1.0, y_pt + 1.0)],
                    lay.boxes[page].w_pt, lay.page_size(page)[0])[0]
                self.assertAlmostEqual(back[0], round(x_px), delta=1)
                self.assertAlmostEqual(back[1], round(y_px), delta=1)

    def test_it_is_points_not_pixels_when_the_two_differ(self):
        """The width is deliberately not the page's own, which is the case
        that would pass unnoticed if the division were dropped: at 612 px
        the factor is 1.0 and a missing scale looks correct."""
        lay = self.layout(width=1224)                 # exactly 2x
        top = lay.offsets()[0] + lay.chrome
        page, x_pt, y_pt = lay.point_pt(400.0, top + 200.0)
        self.assertEqual(page, 0)
        self.assertAlmostEqual(x_pt, 200.0, places=4)
        self.assertAlmostEqual(y_pt, 100.0, places=4)

    def test_the_bottom_right_of_a_page_is_the_page_box(self):
        lay = self.layout()
        for page in range(lay.n_pages()):
            w_px, h_px = lay.page_size(page)
            top = lay.offsets()[page] + lay.chrome
            _p, x_pt, y_pt = lay.point_pt(w_px - 0.001, top + h_px - 0.001)
            self.assertAlmostEqual(x_pt, lay.boxes[page].w_pt, delta=0.05)
            self.assertAlmostEqual(y_pt, lay.boxes[page].h_pt, delta=0.5)

    def test_it_declines_everywhere_point_at_declines(self):
        lay = self.layout()
        self.assertIsNone(lay.point_pt(0, -1.0))
        self.assertIsNone(lay.point_pt(0, lay.total_height()))
        self.assertIsNone(lay.point_pt(0, lay.offsets()[1]))       # chrome
        self.assertIsNone(lay.point_pt(-1, lay.offsets()[1] + lay.chrome + 5))

    def test_a_degenerate_page_has_no_factor_and_says_so(self):
        """Rather than dividing by zero or inventing a coordinate no glyph
        has. A zero-width box reaches here from a malformed PDF, which the
        fixtures already carry one of."""
        lay = Layout(boxes((0, 792), (612, 792)), chrome=24.0)
        lay.set_width(600)
        self.assertIsNone(lay.point_pt(0, lay.offsets()[0] + lay.chrome + 5))
        self.assertIsNotNone(
            lay.point_pt(0, lay.offsets()[1] + lay.chrome + 5))

    def test_the_centring_pad_still_comes_off_first(self):
        lay = self.layout(width=1224)
        top = lay.offsets()[0] + lay.chrome
        self.assertAlmostEqual(
            lay.point_pt(500.0, top + 10.0, pad_left=100.0)[1],
            200.0, places=4)



def index_order(n_pages, ranges, size=64, read=()):
    """Every chunk in the order the index would read it, with nothing else
    changing on screen."""
    read, order = set(read), []
    while True:
        chunk = next_index_chunk(n_pages, size, read, ranges)
        if chunk is None:
            return order
        order.append(chunk)
        read.add(chunk)


class TestIndexOrder(unittest.TestCase):
    """The text index reads the chunk on screen first (index-order design
    v2, rows L1-L8): his decision to Q-E, 2026-11-09. On pgfmanual opened at
    p. 900 the page's line boxes then come after one chunk, not fifteen.
    Pages are 0-based here: p. 900 is 899, its chunk 897-960 is 14."""

    def test_L1_the_chunk_on_screen_first(self):
        self.assertEqual(next_index_chunk(1300, 64, set(), [(899, 900)]), 14)

    def test_L2_then_below_nearest_first_then_above(self):
        self.assertEqual(index_order(1300, [(899, 900)]),
                         [14, 15, 16, 17, 18, 19, 20,
                          13, 12, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1, 0])

    def test_L3_every_view_on_screen_comes_first_the_lower_page_first(self):
        """A clone at p. 100 beside the tab at p. 900."""
        order = index_order(1300, [(899, 900), (99, 99)])
        self.assertEqual(order[:2], [1, 14])

    def test_L4_a_waiting_find_is_served_first(self):
        # A backward walk parked on p. 896 once 897-960 is read.
        self.assertEqual(next_index_chunk(1300, 64, {14}, [(899, 900)],
                                          waiting=895), 13)
        # A page whose chunk is already read gives way to the screen.
        self.assertEqual(next_index_chunk(1300, 64, {14}, [(899, 900)],
                                          waiting=899), 15)

    def test_L4_a_waiting_page_outside_the_document_is_ignored(self):
        """A1: a page from before a reload that shortened the document."""
        self.assertEqual(next_index_chunk(21, 64, set(), [(20, 20)],
                                          waiting=64), 0)
        self.assertEqual(next_index_chunk(21, 64, set(), [(20, 20)],
                                          waiting=-1), 0)

    def test_L5_no_ranges_yet_is_page_one_upward(self):
        self.assertEqual(index_order(300, []), [0, 1, 2, 3, 4])
        self.assertEqual(index_order(300, None), [0, 1, 2, 3, 4])

    def test_L5_every_chunk_read_is_none(self):
        self.assertIsNone(next_index_chunk(130, 64, {0, 1, 2}, [(0, 1)]))
        self.assertIsNone(next_index_chunk(0, 64, set(), [(0, 0)]))

    def test_L6_page_priority_is_the_renders_own(self):
        """sync_wanted's nested `priority`, as it stood before the move."""
        def old_priority(page, ranges):
            distance, below = nearest_range(page, ranges)
            if distance == 0:
                return (0, page)
            return (1 if below else 2, distance)

        range_sets = ([(10, 12)], [(10, 12), (30, 31)], [(5, 20), (15, 25)],
                      [(0, 0)], [(39, 39), (0, 3)], [(17, 17), (21, 21)])
        for ranges in range_sets:
            for page in range(40):
                self.assertEqual(page_priority(page, ranges),
                                 old_priority(page, ranges),
                                 (page, ranges))
        # And what it says, so a swap of below and above cannot hide
        # behind a reference that swapped with it.
        self.assertEqual(page_priority(11, [(10, 12)]), (0, 11))
        self.assertEqual(page_priority(14, [(10, 12)]), (1, 2))
        self.assertEqual(page_priority(7, [(10, 12)]), (2, 3))

    def test_L8_chunk_key_is_the_best_page_in_closed_form(self):
        """B9: the minimum over the chunk's pages, without visiting them."""
        range_sets = (
            [(10, 12)],                         # one view
            [(3, 4), (40, 41)],                 # two
            [(5, 20), (15, 25)],                # overlapping
            [(9, 9), (21, 21)],                 # a gap with an exact midpoint
            [(0, 0)], [(47, 47)], [(23, 24), (2, 2), (44, 46)])
        for size in (4, 5, 8):
            for ranges in range_sets:
                for lo in range(0, 48, size):
                    hi = min(lo + size, 48) - 1
                    brute = min(page_priority(p, ranges)
                                for p in range(lo, hi + 1))
                    self.assertEqual(chunk_key(lo, hi, ranges), brute,
                                     (lo, hi, ranges))

    def test_L8_the_midpoint_tie_counts_as_above(self):
        """Pages 13-17 between views ending at 9 and starting at 21: p. 15
        is 6 from either, and nearest_range calls that above, so the chunk
        13-17's best page is 13 (below, 4) -- and 15-17 is above by 4."""
        self.assertEqual(chunk_key(13, 17, [(9, 9), (21, 21)]), (1, 4))
        self.assertEqual(chunk_key(15, 17, [(9, 9), (21, 21)]), (2, 4))

    def test_L8_random_documents_agree_with_the_brute_force(self):
        rng = random.Random(20261109)
        for _ in range(1500):
            n_pages = rng.randint(1, 120)
            ranges = []
            for _ in range(rng.randint(1, 3)):
                first = rng.randint(0, n_pages - 1)
                ranges.append((first, min(n_pages - 1,
                                          first + rng.randint(0, 3))))
            size = rng.choice((4, 8, 64))
            lo = rng.randrange(0, n_pages, size)
            hi = min(lo + size, n_pages) - 1
            self.assertEqual(chunk_key(lo, hi, ranges),
                             min(page_priority(p, ranges)
                                 for p in range(lo, hi + 1)),
                             (lo, hi, ranges))

    def test_L7_a_view_not_laid_yet_says_nothing_about_the_screen(self):
        """A7: an unlaid clone's place answers (0, -1)."""
        self.assertEqual(index_order(1300, [(899, 900), (0, -1)]),
                         index_order(1300, [(899, 900)]))
        self.assertEqual(index_order(300, [(0, -1)]), [0, 1, 2, 3, 4])


class TestTheGapsRange(unittest.TestCase):
    """Row ib3 (inline pages): at the top of page_gap's range, calibrate's
    reading (the gap + 1/n, rig RI-3) is still one Layout.settled takes, on
    one page and on a thousand: at 200 it was refused."""

    def test_the_top_gap_is_settled(self):
        import overlay
        gap = overlay.PAGE_GAP_MAX
        for n in (1, 1000):
            layout = Layout(boxes(*[(595, 842)] * n), chrome=gap)
            layout.set_width(800)
            measured = sum(layout._page_heights()) + n * gap + 1
            self.assertTrue(layout.settled(measured), (gap, n))


if __name__ == "__main__":
    unittest.main(verbosity=2)

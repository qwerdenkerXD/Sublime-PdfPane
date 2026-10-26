"""What dark mode does to a photograph, measured rather than assumed.

renderer.py cannot ask a page whether it is paper or a picture, so its
tinted render decides per page from one number: the modal band of a coarse
luminance histogram of the page it just rasterised. Band >= 8 of 15 means
"this is a light page", and the page is luminance-inverted before both
colours are mapped on. That rule is right for the thing it was written for
-- measured below, a text page and a dark slide sit at bands 15 and 1, with
91% and 92% of the samples in that one band -- and it has never been asked
about a page that is a photograph, where there is no such band.

`photograph.pdf` is that page: one continuous-tone scene at two exposures,
full bleed, no paper anywhere. Its modal bands hold 18% and 34% of the
samples, so the rule is deciding on a plurality of a third rather than on a
landslide, and the two exposures fall on opposite sides of the threshold.

**What that cost, until the rule was fixed.** Page 2 is lifted, its modal
band is 10, and dark mode therefore luminance-inverted it: the sun came out
at (57,63,65) against (253,250,236) in the plain render, and the whole frame
was a photographic negative. Page 1 of the same scene, being darker, was
left alone -- one scene, two exposures, opposite ways up.

These tests were written as characterisation tests, pinning that behaviour
rather than endorsing it, and naming the fix: require a landslide rather
than a plurality. The corpus separates cleanly -- 18% and 34% for the
photographs against 81% to 100% for every document page -- so `_TINT_JS`
now asks for 55% before it flips anything, and the two tests that pinned
the defect assert its absence instead.

The rule itself is duplicated in `predicted_flip` below, which is normally
how a test stops testing anything. It does not here, because every case
asserts the duplicate against what actually came out of MuPDF: seven pages,
both polarities. A duplicate that drifts from _TINT_JS fails on the first
of them.
"""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "core"))
sys.path.insert(0, HERE)

from test_renderer import (INHERITED, OUTLINE, ROTATED, SLIDES, PAGE_COUNTS,
                           MUPDF, decode_rgb_png, needs_mupdf)

SCANNED = os.path.join(HERE, "fixtures", "scanned.pdf")
PHOTOGRAPH = os.path.join(HERE, "fixtures", "photograph.pdf")

COUNTS = dict(PAGE_COUNTS)
COUNTS[SCANNED] = 2
COUNTS[PHOTOGRAPH] = 2

INK = 0xd8dee9                  # Mariana foreground, as in test_renderer
PAPER = 0x303841                # Mariana background

WIDTH = 400                     # the rule reads a fixed 24 px grid of the
                                # rasterised page, so the width it is asked
                                # at is part of the input: 400 px is 17x24
                                # samples on A4, mid-range for a pane


def luminance(pixel):
    return 0.2126 * pixel[0] + 0.7152 * pixel[1] + 0.0722 * pixel[2]


@needs_mupdf
class TestPhotographicPolarity(unittest.TestCase):

    def renders(self, pdf, page):
        """(plain rows, tinted rows, w, h) for one page, both at WIDTH."""
        count = COUNTS[pdf]
        plain = MUPDF.render(pdf, [page], WIDTH, page_count=count)[page]
        tinted = MUPDF.render_tinted(pdf, [page], WIDTH, INK, PAPER,
                                     page_count=count)[page]
        w, h, before = decode_rgb_png(plain)
        _w, _h, after = decode_rgb_png(tinted)
        return before, after, w, h

    def predicted_flip(self, before, w, h):
        """_TINT_JS's rule, on the same pixels it would see.

        STEP 24, sixteen bands of the green channel, first maximum wins the
        tie -- all three details matter, and all three are asserted against
        the real output by every test that calls this.
        """
        hist = [0] * 16
        total = 0
        for y in range(0, h, 24):
            for x in range(0, w, 24):
                hist[before[y][x][1] // 16] += 1
                total += 1
        modal = 0
        for k in range(1, 16):
            if hist[k] > hist[modal]:
                modal = k
        share = hist[modal] / float(total)
        # The rule as _TINT_JS states it: a light page is flipped only when
        # its modal band is a LANDSLIDE. A photograph has no background, so
        # its largest band is a third of the page and it is left alone --
        # deciding on a plurality turned a sunlit scene into a negative.
        return modal, share, modal >= 8 and share >= 0.55

    def polarity(self, before, after, w, h):
        """+1 if the tinted page tracks the original's light and dark, -1 if
        it is the negative of it.

        Correlation rather than a pixel or two: tint is a per-channel linear
        map, so no single pixel proves which way the page went, and a page
        with a bright figure on it has bright and dark pixels either way.
        Measured on the seven pages below it lands within 0.04 of +-1 --
        0.967 on the colourful figure page, where tint being per-channel
        stops it being a pure luminance map, and 0.999 or better on the
        other six -- so the sign is nowhere a close call.
        """
        xs, ys = [], []
        for y in range(0, h, 3):
            for x in range(0, w, 3):
                xs.append(luminance(before[y][x]))
                ys.append(luminance(after[y][x]))
        n = len(xs)
        mx, my = sum(xs) / n, sum(ys) / n
        sx = sum((v - mx) ** 2 for v in xs) ** 0.5
        sy = sum((v - my) ** 2 for v in ys) ** 0.5
        self.assertGreater(sx * sy, 0.0, "a flat page proves nothing")
        return sum((p - mx) * (q - my)
                   for p, q in zip(xs, ys)) / (sx * sy)

    def check(self, pdf, page):
        before, after, w, h = self.renders(pdf, page)
        modal, share, flip = self.predicted_flip(before, w, h)
        got = self.polarity(before, after, w, h)
        self.assertGreater(abs(got), 0.9,
                           "%s page %d: polarity %+.3f is neither"
                           % (os.path.basename(pdf), page, got))
        self.assertEqual(got < 0, flip,
                         "%s page %d: modal band %d predicts %s, MuPDF gave "
                         "polarity %+.3f -- the rule copied into this test "
                         "no longer matches _TINT_JS"
                         % (os.path.basename(pdf), page, modal,
                            "a flip" if flip else "no flip", got))
        return modal, share, got

    # -- the documents the rule was written for ---------------------------

    def test_a_text_page_is_a_landslide_and_is_flipped(self):
        for pdf, page in ((INHERITED, 1), (OUTLINE, 1), (SCANNED, 1),
                          (ROTATED, 11)):
            modal, share, got = self.check(pdf, page)
            self.assertEqual(modal, 15, os.path.basename(pdf))
            self.assertGreater(share, 0.75,
                               "%s: modal band holds only %.0f%%"
                               % (os.path.basename(pdf), 100 * share))
            self.assertLess(got, 0, os.path.basename(pdf))

    def test_a_dark_slide_is_a_landslide_and_is_left_alone(self):
        modal, share, got = self.check(SLIDES, 1)
        self.assertEqual(modal, 1)
        self.assertGreater(share, 0.75)
        self.assertGreater(got, 0)

    # -- the page it was not written for ----------------------------------

    def test_a_photograph_has_no_band_to_decide_on(self):
        """The premise of everything below. Both exposures are decided by a
        plurality of about a third, against 81-100% for every document
        fixture: whatever the rule answers here, it is not answering it from
        evidence of the kind it was designed around."""
        for page in (1, 2):
            before, _after, w, h = self.renders(PHOTOGRAPH, page)
            modal, share, _flip = self.predicted_flip(before, w, h)
            self.assertLess(share, 0.5,
                            "page %d: band %d holds %.0f%%, which is a "
                            "landslide after all -- the fixture stopped "
                            "being a photograph"
                            % (page, modal, 100 * share))

    def test_a_dusk_photograph_survives_dark_mode(self):
        """Page 1 sits at band 5, below the threshold, and is left alone --
        which for a photograph is the right answer, reached for the wrong
        reason."""
        modal, _share, got = self.check(PHOTOGRAPH, 1)
        self.assertLess(modal, 8)
        self.assertGreater(got, 0)

    def test_a_lifted_photograph_is_left_alone(self):
        """The defect this file was written to pin, now fixed.

        Page 2 is page 1's scene at a brighter exposure. Its modal band is
        10 -- over the light/dark threshold -- so the old rule inverted it:
        the sun went from (253,250,236) to (57,63,65) and the whole frame
        read as a negative, with no way for a reader to ask for it not to.

        The rule now requires the modal band to be a landslide rather than
        merely the largest, and 34% is not one. The page keeps its polarity.
        """
        modal, share, got = self.check(PHOTOGRAPH, 2)
        self.assertGreaterEqual(modal, 8)
        self.assertLess(share, 0.55,
                        "the fixture stopped being photographic: %.0f%% of "
                        "its samples now sit in one band" % (100 * share))
        self.assertGreater(got, 0,
                           "a photograph with no dominant background came "
                           "out inverted again")

    def test_the_two_exposures_of_one_scene_agree(self):
        """The sharpest form of it: one scene at two exposures used to come
        out opposite ways up, with nothing changed but the light. Neither is
        flipped now, so they agree."""
        _m1, _s1, first = self.check(PHOTOGRAPH, 1)
        _m2, _s2, second = self.check(PHOTOGRAPH, 2)
        self.assertGreater(first * second, 0.5,
                           "expected the same polarity for both exposures, "
                           "got %+.3f and %+.3f" % (first, second))


if __name__ == "__main__":
    unittest.main(verbosity=2)

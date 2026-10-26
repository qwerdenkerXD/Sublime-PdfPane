"""The minihtml a page phantom is made of, and nothing else.

Nothing here imports sublime and nothing here runs a subprocess, so the
markup that the whole reader depends on is testable headlessly, character by
character.

This module exists because the construct below was got wrong three times
before it was got right, each time in a way that measured fine:

  - `<img>` is inline, so two adjacent ones sit SIDE BY SIDE. A band beside
    the page is the same phantom height as a band on top of it.
  - `display:block` on an `<img>` reserves the declared box and paints
    nothing at all on ST 4200. The images here therefore carry no style; the
    row `<div>` does all the work.
  - `position:relative` keeps the element's space in flow, so a band without
    the matching negative `margin-bottom` pushes the page taller.
  - An inline `<img>` sits on the text baseline and keeps descender space its
    negative margin does not cancel. Invisible for one band, and a page that
    visibly grows at eight hundred, so every row collapses its line box.

Geometry. Rows come after the page, so a row's flow origin is the bottom of
the page box. A band whose top belongs at page-y `y` is therefore lifted by
`height - y`. Its own `margin-bottom` gives back exactly the space it took,
which leaves the next row's origin at the bottom of the page as well -- so N
bands compose without any arithmetic between them.

All coordinates are image pixels, which map 1:1 to layout units here.

The page's title is the other phantom on the page's line -- see
`page_title` at the end of this file. It is here rather than in layout.py
because it has no geometry: an inline phantom costs its line no height
(measured 2026-09-12), so nothing in Layout ever sees it. What it has is
markup, a font size and a length, and all three are decided here.
"""

import math
import unicodedata

# Measured in ST 4200: padding-left, `left:` and a transparent spacer image
# all offset a band by the same amount and all cost nothing. padding-left
# wins on bytes -- `left:` is the same string length but a spacer needs a
# second <img> and its own data: URL on every band, which at 800 bands is
# tens of kilobytes of html per page.
_ROW = ("line-height:0; font-size:0; position:relative; "
        "top:-%dpx; margin-bottom:-%dpx; padding-left:%dpx;")

BODY_OPEN = '<body id="pdfpane" style="margin:0; padding:0;">'


def clamp_bands(bands, width, height):
    """Drop or crop bands that do not fit the page box.

    A rect computed at a stale width, or from a quad mutool produced for a
    page that has since been re-laid out, would otherwise widen the row and
    push the page. Cropping is silent on purpose: the alternative is a
    highlight that moves the document.
    """
    out = []
    for x, y, w, h, src in bands:
        x, y = int(x), int(y)
        w, h = int(w), int(h)
        if w <= 0 or h <= 0:
            continue
        if x >= width or y >= height:
            continue
        if x < 0:
            w += x
            x = 0
        if y < 0:
            h += y
            y = 0
        w = min(w, width - x)
        h = min(h, height - y)
        if w <= 0 or h <= 0:
            continue
        out.append((x, y, w, h, src))
    return out


def escape(value):
    """The document's own text, escaped for a minihtml text node."""
    return (str(value).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))


def attr(value):
    """One attribute value, quoted for minihtml.

    Band sources are generated and hrefs are built from integers, but a
    `title` carries the document's own text, and a PDF is allowed to contain
    a quotation mark.
    """
    return escape(value).replace('"', "&quot;")


def band_row(x, y, w, h, src, page_height, href=None, pad_left=0, title=None):
    """One band, as a row that costs no layout width and no layout height.

    An `<a href>` is where the hand pointer appears, and there is no way to
    separate the two: minihtml has one function that hit-tests a point,
    walks up for an `<a>` and looks for an `href`, and the mouse handler and
    the cursor callback are its only two callers. So the hand and the click
    are one fact -- which means a hand is never paid for nothing, and the
    only way to control where it appears is to control where an anchor is.
    (`cursor` is not a minihtml property at all. An earlier note here said
    it was honoured on a bare `<a>` and ignored inside this construct;
    neither half was true, and the arrow it explained was the pointer being
    off the band.)

    `title` is one of the seven attributes minihtml interns, and it raises
    Sublime's own tooltip after a short dwell. **On the outermost element,
    which is the anchor when there is one.** Section 16D measured a tooltip
    on an `<a title>` and on a bare `<img title>`; the first thing built on
    that put the title on an `<img>` INSIDE an `<a>`, and no tooltip
    appeared in a real tab -- so a title on an element the anchor wraps is
    not the same fact as a title on an element that stands alone. Section
    16G puts all four placements on one page, the shipped row first.
    """
    label = ' title="%s"' % attr(title) if title else ""
    img = '<img src="%s" width="%d" height="%d"%s>' % (
        src, w, h, "" if href else label)
    if href:
        # '?' is rewritten to '/' in transit, so a caller must already have
        # built a path-shaped target. Nothing is escaped here beyond what
        # minihtml needs, because the caller owns the scheme.
        img = '<a href="%s"%s>%s</a>' % (href, label, img)
    return ('<div style="%s">%s</div>'
            % (_ROW % (page_height - y, h, pad_left + x), img))


def edge_bands(width, height, src):
    """The four hairlines that bound a page, as ordinary bands.

    A page had no edge of any kind: the markup is a div and an img, and
    nothing else. That is fine while the paper contrasts with what is
    behind it -- and it is exactly wrong when it does not, which is the
    case scheme-matched dark mode creates by design. There the paper IS the
    editor background, so page, gap and surround are one colour and nothing
    says where one page stops and the next starts.

    Bands rather than a border property, because a page is an `<img>` and
    the row `<div>` does all the work here -- see the module docstring. One
    pixel each, so four of them cost about 1 KB of html against a measured
    budget of 800 bands per page.
    """
    w, h = int(width), int(height)
    if w < 3 or h < 3 or not src:
        return []
    return [(0, 0, w, 1, src),                  # top
            (0, h - 1, w, 1, src),              # bottom
            (0, 0, 1, h, src),                  # left
            (w - 1, 0, 1, h, src)]              # right


def page_body(src, width, height, bands=(), pad_left=0, href_of=None,
              title_of=None, edge=None):
    """The complete phantom body for one page.

    `bands` are (x, y, w, h, src) in image pixels, already scaled and
    already clamped. `pad_left` shifts the page and every band together,
    which is how a narrow page is centred -- `text-align:center` is a
    measured no-op here, because LAYOUT_BLOCK shrink-wraps to the image.

    `href_of(index, band)` returns a link target for a band, or None, and
    `title_of(index, band)` a tooltip. Callbacks rather than further tuple
    fields so that the common case -- search highlights, which are neither
    clickable nor labelled -- costs nothing.

    `edge` is a 1x1 data URL for the page's own border, or None where the
    paper already contrasts with what is behind it. It goes FIRST, so a
    highlight that reaches the edge of the page is drawn over the hairline
    rather than under it: the mark is the reader's, the hairline is ours.
    """
    pad_left = max(0, int(pad_left))
    parts = [BODY_OPEN]
    page_style = ' style="padding-left:%dpx;"' % pad_left if pad_left else ""
    parts.append('<div%s><img src="%s" width="%d" height="%d"></div>'
                 % (page_style, src, int(width), int(height)))
    # BEFORE the caller's bands, and NOT through the enumerate below. The
    # first version prepended these to `bands`, which shifted every index
    # by four -- and href_of/title_of are indexed by position, so every
    # link target and every tooltip on the page moved to the wrong band.
    # Nothing failed: the suite exercised page_body without an edge, and a
    # page with the wrong tooltips still renders.
    for x, y, w, h, band_src in edge_bands(width, height, edge):
        parts.append(band_row(x, y, w, h, band_src, int(height), None,
                              pad_left, None))
    for i, band in enumerate(bands):
        x, y, w, h, band_src = band
        href = href_of(i, band) if href_of is not None else None
        title = title_of(i, band) if title_of is not None else None
        parts.append(band_row(x, y, w, h, band_src, int(height), href,
                              pad_left, title))
    parts.append("</body>")
    return "".join(parts)


def centre_pad(page_width, viewport_width, margin=0):
    """Left padding that centres a page, or 0 when it does not fit.

    Never enough to push the page past the viewport: a horizontal scrollbar
    appearing because of centring would be a bug, not a feature. Zoomed past
    fit-width the page is wider than the viewport and the answer is 0, which
    leaves the existing horizontal scrolling alone.
    """
    room = float(viewport_width) - float(margin) - float(page_width)
    if room <= 0:
        return 0
    return int(room / 2.0)


# -- the page title ---------------------------------------------------------
#
# "page 3 of 338 · 2.1 Methods", in an INLINE phantom on the page's own line,
# which is empty since 2026-09-13. Every number below is from the rounds of
# 2026-09-12 in his editor (docs/PLAN.md, item 1, step 0, items 13 to 18).

# How tall a one-row title is, by its font size in px. It does not follow the
# editor's font: an 11 px row was 13.5 px at line heights 13, 18 and 23 alike.
# Nor the script: Latin, Greek, Cyrillic, CJK, emoji, math, Arabic, Hebrew,
# Thai and Devanagari all measured 13.5 at 11 px (round 18c).
TITLE_ROWS = ((9, 10.5), (10, 12.0), (11, 13.5), (12, 14.5))

# His pick, over 13 px: the same place in the strip without growing the line.
TITLE_PX = 11

# Round 18d: a title of about 320 characters ran 1971 px wide at 11 px.
TITLE_CHAR_PX = 6.1

# How far a title's characters may be taken to be wider than measured before
# poll() stops tightening. Past double, a reading the titles cannot explain
# is not theirs to fix, and cutting further would only empty them.
TITLE_SCALE_MAX = 2.0

TITLE_SEPARATOR = u" \u00b7 "

_TITLE = ('<div%s style="font-size:%dpx; padding-top:%dpx; padding-left:%dpx; '
          'color:color(var(--foreground) a(0.5));">%s</div>')


def title_metrics(line_height):
    """(font px, padding-top px) for a title on a line this tall.

    11 px, or the largest measured size below it whose row fits the line,
    and padding that puts the row at the bottom of the strip -- the
    largest `padding-top` that keeps the line's height is exactly
    `floor(line_height - row)`: 4 px at 18 and 9 px at 23, predicted and
    measured alike, and each pixel more adds one to the line (round 18b).

    Below the table no row fits, and 9 px with no padding grows the line.
    It grows the same on every page, which is what calibrate() absorbs.
    """
    rows = dict(TITLE_ROWS)
    fitting = [px for px, row in TITLE_ROWS
               if px <= TITLE_PX and row <= line_height]
    if not fitting:
        return TITLE_ROWS[0][0], 0
    px = max(fitting)
    return px, int(math.floor(line_height - rows[px]))


def text_width(text):
    """Columns `text` takes, a wide or full-width East Asian character two."""
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
               for ch in text)


def shorten(text, cols, width=len):
    """`text`, cut at a word boundary if it is wider than `cols`.

    `width` measures a string in columns: `len` for the status bar, whose
    section this was written for, and `text_width` for a page title. The
    ellipsis goes after the `cols` and is not counted in them.
    """
    if width(text) <= cols:
        return text
    kept = used = 0
    for ch in text:
        used += width(ch)
        if used > cols:
            break
        kept += 1
    head = text[:kept]
    if text[kept:kept + 1] == " ":
        # The cut lands exactly where a word ends, so the head is whole
        # words already. Going back to the last space here dropped a word
        # that fitted -- in the status bar since it was first written, and
        # found in the page titles on 2026-09-13.
        return head + "…"
    cut = head.rsplit(" ", 1)[0]
    return (cut if width(cut) >= cols // 2 else head) + "…"


def title_columns(width_px, font_px, scale=1.0):
    """How many columns of title fit across `width_px` of paper.

    An estimate, and only that: 6.1 px per character was measured for
    Latin words at 11 px, and it is scaled linearly to the font size in
    use. `scale` is what poll() has had to tighten it by -- see
    `tightened_scale`.
    """
    per_char = TITLE_CHAR_PX * font_px / float(TITLE_PX) * scale
    return int(width_px / per_char)


def title_text(page, n_pages, section, cols):
    """(title, whole) for the 0-based `page`, cut to `cols` columns.

    `section` is the outline title the page is in, stripped, or "" for a
    page before the first entry and a document without an outline. `whole`
    is the uncut title when the section had to be cut, and None otherwise.

    Only the SECTION is cut. An inline title does not wrap -- it runs on
    and widens the layout, which past the viewport is a horizontal
    scrollbar under every page (round 18d) -- but "page 3 of 338 · " is what
    the reader looks there for, so it stays whole even where it alone is
    too wide.
    """
    number = "page %d of %d" % (page + 1, n_pages)
    if not section:
        return number, None
    head = number + TITLE_SEPARATOR
    room = cols - text_width(head)
    if text_width(section) <= room:
        return head + section, None
    return head + shorten(section, room - 1, text_width), head + section


def tightened_scale(scale, title_px, page_px):
    """The next per-character scale after a title ran `title_px` wide over
    paper `page_px` wide, or None when it may not tighten any further.

    Every title was cut to fit the paper by the old estimate, so the one
    that overflowed is at least `title_px / page_px` times wider than it
    was taken to be. At least a tenth more each time and never past
    TITLE_SCALE_MAX, so a run of readings converges in a handful of steps
    and then stops, whatever they say.
    """
    if scale >= TITLE_SCALE_MAX or page_px <= 0:
        return None
    return min(TITLE_SCALE_MAX, scale * max(float(title_px) / page_px, 1.1))


def page_title(text, font_px, padding_top, pad_left=0, whole=None):
    """The complete phantom body for one page's title.

    One `div` on the editor's background, not on the paper, so the
    scheme's own foreground is right in dark mode and under tinting;
    `color(var(--foreground) a(0.5))` renders in a view phantom (round 18).
    `pad_left` is the page's centring pad, so the title starts where the
    paper does.

    `whole` is the uncut title, as a tooltip, and it goes on the OUTERMOST
    element -- the placement `band_row`'s docstring records as the one
    that shows. A `title` on a `div` has not been measured; `docs/VERIFY.md`
    asks.
    """
    label = ' title="%s"' % attr(whole) if whole else ""
    return "".join([BODY_OPEN,
                    _TITLE % (label, int(font_px), int(padding_top),
                              max(0, int(pad_left)), escape(text)),
                    "</body>"])

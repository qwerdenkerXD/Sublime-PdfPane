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
"""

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


def attr(value):
    """One attribute value, quoted for minihtml.

    Band sources are generated and hrefs are built from integers, but a
    `title` carries the document's own text, and a PDF is allowed to contain
    a quotation mark.
    """
    return (str(value).replace("&", "&amp;").replace('"', "&quot;")
            .replace("<", "&lt;").replace(">", "&gt;"))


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

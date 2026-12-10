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

Each page is ONE inline phantom on its own line (inline pages,
2026-11-20): its body is the header -- the whole gap above the page, the
title at its bottom -- then the page. `header` at the end of this file is
the one place the gap's arithmetic lives: its height is exactly the gap
(CSS `height`, measured exact), which is the per-page chrome the viewer's
adoption reads off a drawn run of rows (_adopt_geometry), the same on every
page. What a title has here is markup, a font
size and a length, and all three are decided in this file.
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
    case the scheme appearance creates by design. There the paper IS the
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
              title_of=None, edge=None, head=None):
    """The complete phantom body for one page.

    `head` is the page's header (`header`: the gap, its title at the
    bottom), or None. It goes right after BODY_OPEN, before the page's
    div: every band is lifted from the bottom of the page box
    (`band_row`), so a row above the page moves none of them.

    `bands` are (x, y, w, h, src) in image pixels, already scaled and
    already clamped. `pad_left` shifts the page and every band together,
    which is how a narrow page is centred -- `text-align:center` is a
    measured no-op here: the phantom shrink-wraps to its content.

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
    if head:
        parts.append(head)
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


# -- the page title and the gap above the page ---------------------------
#
# "page 3 of 338 · 2.1 Methods", at the bottom of the gap above its page
# (inline pages, 2026-11-20; docs/PLAN.md). His two settings, page_gap and
# page_title_size, set the gap and the title's font size; the defaults are
# his (2026-11-20): "go inline, 8px gap", "font size, 11 by default" -- an
# 8 px space over an 11 px title's 14 px row, 22 in all.

DEFAULT_PAGE_GAP = 22
DEFAULT_TITLE_SIZE = 11

# The gap's range (px). 100 keeps the chrome a reading takes (the gap, or
# calibrate's gap + 1/n) at half of layout.MAX_CHROME -- at 200 it was
# refused (rig RI-3); 2 keeps
# page_top's margin, where a gap of 0 lands a Page Down or a reopen one page
# short by Sublime's rounding (attack-inline A8).
PAGE_GAP_MIN, PAGE_GAP_MAX = 2, 100

# The title's font size's ceiling (px): the span measured exact (RI-2',
# 6-24). There is no floor below it (his "if a user can't read it, he makes
# it taller"): a title shrinks to fit its gap, and hides only when even 1 px
# cannot fit.
TITLE_SIZE_MAX = 24

# A title of t px sits in a row of exactly t + 3 px: the header's CSS
# `height` is exact and content-box (RI-2': pitch - image == t + 3 at every
# t from 6 to 24), `line-height` t + 1 only places the glyphs in it.
TITLE_ROW_EXTRA = 3

# Round 18d: a title of about 320 characters ran 1971 px wide at 11 px.
TITLE_CHAR_PX = 6.1
# The size TITLE_CHAR_PX was measured at; title_columns scales from it.
TITLE_CHAR_AT = 11

# How far a title's characters may be taken to be wider than measured before
# poll() stops tightening. Past double, a reading the titles cannot explain
# is not theirs to fix, and cutting further would only empty them.
TITLE_SCALE_MAX = 2.0

TITLE_SEPARATOR = u" \u00b7 "

_HEADER = ('<div%s style="padding-top:%dpx; height:%dpx; font-size:%dpx; '
           'line-height:%dpx; padding-left:%dpx; '
           'color:color(var(--foreground) a(0.5));">%s</div>')
_BARE_HEADER = '<div style="padding-top:%dpx; font-size:0;"></div>'


def effective_header(gap, size):
    """(gap, title size) as drawn, from his two settings' integers: the gap
    clamped to PAGE_GAP_MIN..PAGE_GAP_MAX, the size to 0..TITLE_SIZE_MAX;
    the title SHRINKS to fit its gap (a row of t + 3 at most the gap), and
    is 0 -- no title -- for a size of 0 or when not even 1 px fits (a gap
    under 4)."""
    gap = min(max(int(gap), PAGE_GAP_MIN), PAGE_GAP_MAX)
    size = min(max(int(size), 0), TITLE_SIZE_MAX)
    title = min(size, gap - TITLE_ROW_EXTRA)
    return gap, title if title >= 1 else 0


def drawn_header(gap, size, step):
    """(gap, title size) as drawn at a display scale whose pixel step is
    `step` (077 rev 4, his "this is fine"): `effective_header`'s pair, its
    gap -- above step 1 -- at the multiple of `step` nearest his, ties up,
    at least one step and at most the largest multiple of it within
    PAGE_GAP_MAX, so the header is whole device px (the rig's rule H5: a
    page is drawn 1:1 only when its header gap is). The title keeps its
    size and its place above the page, shrunk only to fit the drawn gap.
    At step 1 exactly `effective_header` (100 %, 200 %)."""
    if step <= 1:
        return effective_header(gap, size)
    gap = min(max(int(gap), PAGE_GAP_MIN), PAGE_GAP_MAX)
    size = min(max(int(size), 0), TITLE_SIZE_MAX)
    drawn = max(step, step * int(math.floor(gap / float(step) + 0.5)))
    if drawn > PAGE_GAP_MAX:
        drawn = step * (PAGE_GAP_MAX // step)
    title = min(size, drawn - TITLE_ROW_EXTRA)
    return drawn, title if title >= 1 else 0


def header(gap, title_px, text="", pad_left=0, whole=None):
    """The header of one page: a `div` for `page_body`'s `head`, exactly
    `gap` px tall, the title -- `text`, `title_px` px -- at its bottom,
    directly above its page, at any gap (RI-2' (b)). `title_px` 0: no
    title, the gap alone (`padding-top`, measured exact for 0-200, RI-3).

    On the editor's background, not on the paper, so the scheme's own
    foreground is right in the invert and scheme appearances;
    `color(var(--foreground) a(0.5))` renders in a view phantom (round 18).
    `pad_left` is the page's html pad, so the title starts where the paper
    does. Its size is pinned in px, never in em.

    `whole` is the uncut title, as a tooltip, on the header's own div. The
    rig cannot show a tooltip (the fold's RF-7, its control included), so
    whether it shows is his eye's to say."""
    if not title_px:
        return _BARE_HEADER % int(gap)
    row = int(title_px) + TITLE_ROW_EXTRA
    label = ' title="%s"' % attr(whole) if whole else ""
    return _HEADER % (label, int(gap) - row, row, int(title_px),
                      int(title_px) + 1, max(0, int(pad_left)), escape(text))


# -- the spacer: a block of pages drawn as one phantom ----------------------
#
# The drawn window (docs/PLAN.md, "The drawn window (prototype)"): only the
# pages near sight carry their own phantom; every other block of pages is
# ONE inline phantom on the block's first line, `px` tall, and its other
# lines carry nothing. The body id is its own, so nothing that looks for a
# page's body takes a spacer for one.

SPACER_OPEN = '<body id="pdfpane-spacer" style="margin:0; padding:0;">'
_SPACER = '<div style="padding-top:%spx; font-size:0;"></div>'


def px_text(px):
    """A px length as minihtml reads it: an integer bare, a fraction with
    at most three places (whether minihtml keeps one is rig fact F2)."""
    value = float(px)
    if value == int(value):
        return "%d" % int(value)
    return ("%.3f" % value).rstrip("0").rstrip(".")


def spacer(px):
    """An empty spacer `px` tall: the bare header's construct (padding-top
    with no font, measured exact for the gap, RI-3), alone."""
    return SPACER_OPEN + _SPACER % px_text(max(0.0, float(px))) + "</body>"


def spacer_sheets(px, head, head_px, src, width, heights, pad_left=0):
    """A spacer `px` tall that shows its block's placeholder sheets, as the
    drawn pages would, top down: each page its header `head` (`head_px`
    tall, the bare gap: no title) and the sheet `src` at `width` x its
    height in `heights`, in page order. Cut at `px`: the sheet that reaches
    it is drawn shorter, and the rest of the block -- its bare lines below,
    about a page -- shows the background. One string per distinct height,
    so a block of like pages costs a join."""
    left = max(0.0, float(px))
    style = ' style="padding-left:%dpx;"' % pad_left if pad_left else ""
    sheet = '<div%s><img src="%s" width="%d" height="%%d"></div>' % (
        style, src, int(width))
    made = {}
    parts = [SPACER_OPEN]
    for height in heights:
        if left <= 0 or head_px > left:
            break
        left -= head_px
        shown = int(min(float(height), left))
        if shown <= 0:
            left += head_px
            break
        part = made.get(shown)
        if part is None:
            part = made[shown] = head + sheet % shown
        parts.append(part)
        left -= shown
    if left > 0:
        parts.append(_SPACER % px_text(left))
    parts.append("</body>")
    return "".join(parts)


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


def title_columns(width_px, scale=1.0, size=DEFAULT_TITLE_SIZE):
    """How many columns of a `size` px title fit across `width_px` of
    paper.

    An estimate, and only that: 6.1 px per character was measured for
    Latin words at 11 px, and it is scaled linearly to the size drawn.
    `scale` is what poll() has had to tighten it by -- see
    `tightened_scale`.
    """
    per_char = TITLE_CHAR_PX * size / float(TITLE_CHAR_AT) * scale
    return int(width_px / per_char)


def title_text(page, n_pages, section, cols, more=0):
    """(title, whole) for the 0-based `page`, cut to `cols` columns.

    `section` is the outline title the page names, stripped, or "" for a
    page before the first entry and a document without an outline; `more`
    the other headings starting on the page, said " (+N)" after it. `whole`
    is the uncut title when the section had to be cut, and None otherwise.

    Only the SECTION is cut. The title does not wrap -- it runs on and
    widens the layout, which past the viewport is a horizontal scrollbar
    under every page (round 18d; the fold's rig, RW) -- but "page 3 of
    338 · " is what the reader looks there for, so it stays whole even
    where it alone is too wide.
    """
    number = "page %d of %d" % (page + 1, n_pages)
    # The other headings starting on the page (precise jumps §5, his "plus
    # your additional count"): never cut, like the number; none when 0.
    count = " (+%d)" % more if more > 0 else ""
    if not section:
        return number, None
    head = number + TITLE_SEPARATOR
    room = cols - text_width(head) - text_width(count)
    if text_width(section) <= room:
        return head + section + count, None
    return (head + shorten(section, room - 1, text_width) + count,
            head + section + count)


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


# -- the bubble (the better undo, design rev 4 8.4; D5) ---------------------
#
# A note-text move shows its text beside the note, in the page phantom: the
# box as BAND IMAGES -- one fill of the tab scheme's background and four
# 1 px hairlines of its foreground at 35 % -- each in its own lifted row as
# band_row lifts a band, then each text line in a lifted row of its own.
# No CSS box and no <br>: MEASURED on the rig (RQ6, 4215), a div's
# background and border are not drawn over the page, lines after a <br> are
# not drawn at all, and a content-box height grew the page by 10 px; this
# form drew 290 x 24/38/52/66 px for 1-4 lines at 11 px exactly, at a
# layout cost of 0 px.

BUBBLE_WIDTH = 280          # the inner width at most
BUBBLE_GAP = 6              # beside the note's rect
BUBBLE_PAD = 4
BUBBLE_BORDER = 1
BUBBLE_LINES = 4
BUBBLE_MIN_PAGE = 60        # + the padding and border: narrower, no bubble
NO_TEXT = "(no text)"
_TEXT_ROW = ('<div style="position:relative; top:-%dpx; margin-bottom:-%dpx; '
             'padding-left:%dpx; height:%dpx; font-size:%dpx; line-height:%dpx;'
             ' color:var(--foreground);">%s</div>')


def bubble_lines(text, cols, most=BUBBLE_LINES):
    """`text` in at most `most` lines of `cols` columns (text_width: a wide
    character two), its own line breaks kept; a longer text ends its last
    line with "\u2026". (lines, cut)."""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    if not text.strip():
        return [NO_TEXT], False
    cols = max(1, cols)
    lines = []
    for paragraph in text.split("\n"):
        line = ""
        for word in paragraph.split():
            while text_width(word) > cols:
                if line:
                    lines.append(line)
                    line = ""
                kept = used = 0
                for ch in word:
                    used += text_width(ch)
                    if used > cols:
                        break
                    kept += 1
                head = word[:max(1, kept)]
                lines.append(head)
                word = word[len(head):]
            if not word:
                continue
            trial = (line + " " + word) if line else word
            if text_width(trial) <= cols:
                line = trial
            else:
                lines.append(line)
                line = word
        if line or not paragraph.strip():
            lines.append(line)
    while lines and not lines[-1].strip():
        lines.pop()
    cut = len(lines) > most
    if cut:
        lines = lines[:most]
        last = lines[-1]
        while last and text_width(last) + 1 > cols:
            last = last[:-1]
        lines[-1] = last.rstrip() + "\u2026"
    return lines, cut


def bubble_rows(text, rect, page_w, page_h, size=DEFAULT_TITLE_SIZE,
                fill=None, edge=None, pad_left=0):
    """The bubble's rows for a page phantom, beside the note's `rect`
    (x0, y0, x1, y1 in the page image's pixels): (html, cut), or (None,
    False) where the page box is too small for one (narrower than
    BUBBLE_MIN_PAGE + 10 px or lower than a one-line box). `size` is
    page_title_size; `fill` and `edge` the band images of the tab scheme's
    background and of its foreground at 35 %. `cut`: the text did not fit
    its 4 lines."""
    row = size + TITLE_ROW_EXTRA
    frame = 2 * (BUBBLE_PAD + BUBBLE_BORDER)
    page_w, page_h = int(page_w), int(page_h)
    if page_w < BUBBLE_MIN_PAGE + frame or page_h < row + frame:
        return None, False
    inner = min(BUBBLE_WIDTH, page_w - 18)
    lines, cut = bubble_lines(text, title_columns(inner, 1.0, size))
    # As many lines as the page's height holds.
    while len(lines) > 1 and len(lines) * row + frame > page_h:
        lines = lines[:-1]
        lines[-1] = lines[-1].rstrip("\u2026").rstrip() + "\u2026"
        cut = True
    w, h = inner + frame, len(lines) * row + frame
    x0, y0, x1, _y1 = (int(round(v)) for v in rect)
    x = x1 + BUBBLE_GAP
    if x + w > page_w:
        x = x0 - BUBBLE_GAP - w
    x = max(0, min(x, page_w - w))
    y = max(0, min(y0, page_h - h))
    parts = []
    if fill:
        parts.append(band_row(x, y, w, h, fill, page_h, None, pad_left))
    if edge:
        for bx, by, bw, bh in ((x, y, w, 1), (x, y + h - 1, w, 1),
                               (x, y, 1, h), (x + w - 1, y, 1, h)):
            parts.append(band_row(bx, by, bw, bh, edge, page_h, None,
                                  pad_left))
    inset = BUBBLE_BORDER + BUBBLE_PAD
    for i, line in enumerate(lines):
        top = y + inset + i * row
        parts.append(_TEXT_ROW % (page_h - top, row,
                                  max(0, int(pad_left)) + x + inset, row,
                                  size, row, escape(line)))
    return "".join(parts), cut

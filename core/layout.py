"""Pure layout arithmetic for PdfPane: where each page sits in layout space,
which pages the viewport touches, and which rasters are worth keeping.

Nothing here imports sublime. This is the part of the viewer that can
actually be wrong -- in the prototype it was tangled into viewer.py and could
only be exercised by scrolling a real window.

The model follows the buffer shape: one line per page, each line carrying an
INLINE phantom holding the page's header and image (inline pages,
2026-11-20): the line grows to exactly its content (rig I1). Two measured
facts drive it: image pixels map 1:1 to layout units (ST 4200), and every
page costs the same chrome on top of its image -- its header, exactly
page_gap px (overlay.header; 22 by default). So a page occupies chrome +
image_height and offsets accumulate:

    offset[i + 1] = offset[i] + chrome + height[i]

and the document's one extra pixel is the `tail` after the last page's line.

The prototype instead called view.text_to_layout() once per page on every
layout change -- O(N) API calls, which does not survive the 10,000-page
target. The chrome a Layout is built with is the header's height (24 where
no header is known). The viewer corrects it from the view's own rows: a
drawn run of pages and the tail after the last line (adopt), or -- while
every line of the buffer is a page's -- one whole layout_extent() reading
over the pages (calibrate, the tail spread into the chrome). The drawn
window (only the pages near sight carry a phantom) never divides the whole
extent by the pages: its bare lines would carry their error into every
page's chrome.

Page indices are 0-BASED everywhere in this module; renderer.py speaks
1-based page numbers. Convert at the boundary, never in here.
"""

import bisect
import math

# A per-page chrome outside this range means the caller measured a layout that
# had not settled (or a buffer that is not one line per page), so it is
# refused -- by calibrate() and by the viewer's reading of the rows (adopt) --
# rather than poisoning every offset in the document.
MAX_CHROME = 200.0

# How far a whole layout_extent()[1] reading may lie from the Layout's own
# height and still describe the whole document (settled): the drawn window's
# whole-document test (docs/PLAN.md, "The drawn window (prototype)"). Every
# block boundary sits within half a px of its Layout offset, and the
# document's one extra pixel is the Layout's `tail`.
SETTLED_PX = 2.0

# The most a document's tail -- what Sublime lays out after the last page's
# line, its one extra pixel (rig RI-3) -- may be read as: a reading past it
# is no tail, and is not taken.
MAX_TAIL = 50.0

# How far below a whole pixel an exact length may fall and still be drawn as
# that pixel: MuPDF's fz_round_rect, ceilf(x - 0.001f).
RASTER_SLACK = 0.001


def drawn_px(exact_px):
    """The pixels a rasteriser draws for an exact length of `exact_px`.

    Both tools round UP (measured: mutool 1.23.10 `draw -w` and its JS
    toPixmap, and pdftoppm 24.02 `-scale-to-x W -scale-to-y -1`: an A4 page
    1809 px wide, 2558.44 px exact, is drawn 2559 rows tall), so the size a
    page is declared at has to be this, not round(): a declared box one row
    short of its PNG makes minihtml squeeze every page by that row.
    renderer's print sizes use the same rule."""
    return max(0, int(math.ceil(exact_px - RASTER_SLACK)))


# Display scaling (077). Sublime's layout units, and an <img>'s declared
# width and height, are DIPs; a raster shown 1:1 on a display scaled by s has
# s device pixels per DIP. A scale needs no pixel_step past this many DIPs
# (1.125, 9/8, is the finest Windows' own steps reach).
MAX_PIXEL_STEP = 8


def pixel_step(scale):
    """The fewest layout units that are whole device pixels at `scale`
    (077): 1 at 100 / 200 %, 2 at 150 %, 4 at 125 / 175 %; 1 when none up
    to MAX_PIXEL_STEP is. A length that is a multiple of it starts and ends
    on a device pixel, so a raster drawn there is drawn 1:1 instead of half
    a pixel off (measured, the dev rig 2026-11-29 and his real 125 / 150 %
    2026-12-10: a half-pixel offset costs a 1-px pattern its contrast and a
    hard edge one pixel)."""
    for step in range(1, MAX_PIXEL_STEP + 1):
        if abs(step * scale - round(step * scale)) < 1e-3:
            return step
    return 1


def render_px(width, scale):
    """The device pixels a `width` DIPs wide page is rasterised at, on a
    display of `scale` (077): one formula for the Viewer's render_width and
    the Layout's heights, so the rows a page is declared at follow the
    raster the worker asks for. Exactly `width` at scale 1.0."""
    return int(math.floor(width * scale + 0.5))


def box_read(box):
    """Was the page's box read: a width and a height above 0? A box that
    was not (a degenerate or unreadable page, or Poppler's two decimals
    reading a 0.0001-pt height as 0.00) lays out square (page_aspect) and
    is drawn as before 077, without dims (077 rows, A1-5)."""
    return float(box.w_pt) > 0 and float(box.h_pt) > 0


def page_aspect(box):
    """A page box's height over its width. A degenerate box would otherwise
    divide by zero; falling back to square keeps the document navigable
    instead of crashing."""
    w_pt, h_pt = float(box.w_pt), float(box.h_pt)
    return (h_pt / w_pt) if (w_pt > 0 and h_pt > 0) else 1.0


def declared_height(width, scale, aspect):
    """The <img> height, in layout units, of a page of `aspect` laid
    `width` units wide on a display of `scale`.

    At 1.0 drawn_px() of the exact height, the rows the rasteriser draws
    (rowshort; unchanged by 077). At a scale the multiple of
    pixel_step(scale) nearest the exact height E (at least one step), so
    the box is a whole number of device pixels, and the renderer draws the
    page at exactly that many rows (077 rows: `raster_dims`, his "ok, B"):
    a vertical stretch of at most step / (2 E) -- 0.1 % for A4 at a
    1424-unit fit at 125 % -- which the page maps follow (Layout.y_ratio).
    A page thinner than half a step is drawn one step tall (X-DPI-STRIP)."""
    if scale == 1.0:
        return max(1, drawn_px(width * aspect))
    step = pixel_step(scale)
    return max(step, step * int(math.floor(width * aspect / step + 0.5)))


def nearest_range(page, ranges):
    """(distance, below) from `page` to the closest of `ranges`: distance 0
    inside one; below 1 past a range's last page, 0 before its first."""
    return min(((0, 0) if first <= page <= last else
                (first - page, 0) if page < first else (page - last, 1))
               for first, last in ranges)


def dropped_for_budget(resident_bytes, ranges, budget_bytes):
    """Pages to drop so the resident rasters fit `budget_bytes`.

    Byte-budgeted rather than count-based: the prototype kept 16 pages on
    an assumed ~100 KB each, which is ~2.5x low for vector text and far
    lower still for a scanned page.

    `ranges`: every (first, last) on screen -- the tab's, and each clone's
    of its buffer (design 2.6, G-a). A page inside any of them is never
    dropped -- it is on screen, would blank out, and would be re-requested
    immediately. So the result can still exceed the budget; that is the
    honest outcome.
    """
    ranges = [(first, last) for first, last in ranges if last >= first] \
        or [(0, -1)]
    total = sum(resident_bytes.values())
    if total <= budget_bytes:
        return []

    def rank(page):
        # Farthest from the nearest viewport goes first. On a tie, drop
        # the page behind it: scrolling forward is the common case.
        distance, below = nearest_range(page, ranges)
        return (-distance, below, page)

    candidates = [p for p in resident_bytes
                  if not any(first <= p <= last for first, last in ranges)]
    candidates.sort(key=rank)

    dropped = []
    for page in candidates:
        if total <= budget_bytes:
            break
        total -= resident_bytes[page]
        dropped.append(page)
    return dropped


def page_priority(page, ranges):
    """The render's order for `page`, smallest first: `(0, page)` on screen
    in any of `ranges`, `(1, d)` d pages below a view, `(2, d)` d pages above
    one -- scrolling forward is the common case. Shared by the render's
    wanted list and the text index's pick (`chunk_key`), so the two follow
    the same screen."""
    distance, below = nearest_range(page, ranges)
    if distance == 0:
        return (0, page)
    return (1 if below else 2, distance)


def chunk_key(lo, hi, ranges):
    """The best `page_priority` over the pages `lo..hi`, in closed form:
    O(ranges), not O(pages x ranges), because the index's pick runs on the
    UI thread at every delivery and at every scroll tick while it builds.

    A chunk a range overlaps is on screen, keyed by its first page on
    screen. Otherwise every range lies wholly before `lo` or wholly after
    `hi`, and a page in the gap counts as below the nearest end before it
    only while that end is STRICTLY nearer than the next start
    (`nearest_range` breaks a tie toward above). As the page grows it
    switches from below to above at most once, so the chunk's best page is
    `lo` when `lo` is below, and `hi` otherwise."""
    on_screen = [max(lo, first) for first, last in ranges
                 if first <= hi and last >= lo]
    if on_screen:
        return (0, min(on_screen))
    ends_before = [last for first, last in ranges if last < lo]
    starts_after = [first for first, last in ranges if first > hi]
    if ends_before:
        below = lo - max(ends_before)
        if not starts_after or below < min(starts_after) - lo:
            return (1, below)
    return (2, min(starts_after) - hi)


def next_index_chunk(n_pages, size, read, ranges, waiting=None):
    """The text index's next chunk: a chunk number not in `read`, or None
    when every chunk of `n_pages` (in chunks of `size`, aligned) is read.

    1. `waiting`, the first page a find step still waits on, if it lies in
       the document and its chunk is unread: the walk is served first.
    2./3. Else the unread chunk with the best `chunk_key`: the chunks on
       screen in any view (the lower page first), then those below a view,
       nearest first, then those above, nearest first.

    A range with `last < first` is a view not laid yet (a clone's
    `(0, -1)`) and says nothing about the screen, so it is dropped; with
    none left the order is page 1 upward, as before there was a screen."""
    ranges = [(first, last) for first, last in (ranges or [])
              if last >= first] or [(0, 0)]
    n_chunks = (n_pages + size - 1) // size
    if waiting is not None and 0 <= waiting < n_pages \
            and waiting // size not in read:
        return waiting // size
    best = None
    for chunk in range(n_chunks):
        if chunk in read:
            continue
        key = chunk_key(chunk * size, min(chunk * size + size, n_pages) - 1,
                        ranges)
        if best is None or key < best[0]:
            best = (key, chunk)
    return None if best is None else best[1]


class Layout:

    def __init__(self, boxes, chrome=24.0):
        """boxes: renderer PageBox objects, in page order (only .w_pt/.h_pt
        are read here; the rendered box already has rotation applied)."""
        self.boxes = list(boxes)
        self.chrome = float(chrome)
        self.width = 800.0          # placeholder; the viewer calls set_width
        # The display scale the pages are rasterised for (077): their
        # rasters are render_px(width, scale) device px wide; 1.0 is a
        # raster as wide as the layout.
        self.scale = 1.0
        self._offsets = None        # cumulative y per page, computed on demand
        self._heights = None        # page image heights in px, same indexing
        self._ratios = None         # y_ratio per page, with _heights
        self._total = 0.0           # filled in with _offsets
        # What Sublime lays out after the last page's line: the document's
        # one extra pixel, at its END (the drawn window: never spread over
        # the pages, so no page's offset depends on how many are drawn).
        # 0 until a reading of the rows says otherwise (adopt).
        self.tail = 0.0

    def n_pages(self):
        return len(self.boxes)

    # -- sizing ------------------------------------------------------------

    def set_width(self, width_px, scale=1.0):
        """Set the pages' width in layout units, and the display scale their
        rasters are drawn for (077). Everything vertical follows."""
        width = max(1.0, float(width_px))
        scale = float(scale)
        if width != self.width or scale != self.scale:
            self.width = width
            self.scale = scale
            self._invalidate()

    def _invalidate(self):
        self._offsets = None
        self._heights = None
        self._ratios = None

    def page_size(self, i):
        """(w_px, h_px) of page i's image. Integers: these become the <img>
        width/height attributes, in layout units (DIPs). At scale 1.0 they
        are the PNG's own size: the height is drawn_px(), the tools'
        rounding. At a scale the PNG is drawn at exactly these times the
        scale (declared_height(), renderer.raster_dims)."""
        return int(self.width), self._page_heights()[i]

    def _page_heights(self):
        if self._heights is None:
            self._heights = [declared_height(self.width, self.scale,
                                             page_aspect(box))
                             for box in self.boxes]
            self._ratios = None
        return self._heights

    def y_ratio(self, i):
        """k: how much taller page i is drawn than its width's own scale
        says -- its declared height over its exact one (077 rows: the
        raster is drawn at exactly the box's rows, stretched by at most
        step / (2 E)). Every map between the page's points and the layout
        multiplies y by it on the way out and divides on the way in
        (page_scale), so a band sits on its ink.

        Exactly 1.0 at scale 1.0 (the ink is uniform there and drawn_px's
        extra row is padding: H / E would ADD an offset, the attack's trap
        1) and for a box that was not read (drawn as before 077)."""
        if self._ratios is None:
            heights = self._page_heights()
            if self.scale == 1.0:
                self._ratios = [1.0] * len(heights)
            else:
                self._ratios = [
                    (h / (self.width * page_aspect(box)))
                    if box_read(box) else 1.0
                    for box, h in zip(self.boxes, heights)]
        return self._ratios[i]

    def page_scale(self, i):
        """(sx, sy): layout units per point of page i's box across and
        down -- the one factor every map from the page's points to the
        layout uses, `y_ratio` included -- or None for a page whose width
        is zero in either space (no factor)."""
        w_px = float(self.page_size(i)[0])
        w_pt = float(self.boxes[i].w_pt)
        if w_px <= 0.0 or w_pt <= 0.0:
            return None
        sx = w_px / w_pt
        return sx, sx * self.y_ratio(i)

    def page_span(self, i):
        """Total layout units page i occupies, chrome included."""
        return self.chrome + self._page_heights()[i]

    # -- offsets -----------------------------------------------------------

    def offsets(self):
        """Layout y of each page's line, cumulative. O(N) once, then cached."""
        if self._offsets is None:
            offsets = []
            y = 0.0
            for h in self._page_heights():
                offsets.append(y)
                y += self.chrome + h
            self._offsets = offsets
            self._total = y
        return self._offsets

    def page_top(self, i):
        """Layout y to scroll to for page i: the top of its IMAGE.

        Not offsets[i], which is the top of the page's LINE and therefore the
        boundary between two pages -- and landing on a boundary is landing
        one rounding error above the page you asked for. It happens: chrome
        is an estimate until the viewer corrects it from the first real
        reading (the rows of a drawn run, adopt; or the whole extent while
        no line is bare, calibrate), every offset after page 0 moves when it
        does, and a viewport parked exactly on offsets[i] is then inside
        page i-1. Reopening a document remembered one page less each time,
        every time, because the remembered page is read back from the
        viewport that was restored from it.

        offsets[i] + chrome is a whole page height away from either
        boundary, which absorbs both the rounding and the recalibration.
        Page 0 stays at 0.0: the top of the document is not a boundary.
        """
        if i <= 0:
            return 0.0
        return self.offsets()[min(i, self.n_pages() - 1)] + self.chrome

    def lines_end(self):
        """Where the last page's line ends: every page's span, no tail."""
        self.offsets()
        return self._total

    def total_height(self):
        """The whole document as Sublime lays it out: the pages' lines and
        the tail after them."""
        return self.lines_end() + self.tail

    def _chrome_of(self, measured_total_height):
        """The per-page chrome one real layout_extent()[1] reading implies,
        or None when it is nonsensical: a reading taken before the layout
        has settled (or of a buffer that is not one line per page)."""
        n = self.n_pages()
        if n == 0 or not measured_total_height or measured_total_height <= 0:
            return None
        pages = float(sum(self._page_heights()))
        chrome = (float(measured_total_height) - pages) / n
        if chrome < 0.0 or chrome > MAX_CHROME:
            return None
        return chrome

    def settled(self, measured_total_height):
        """Does one real layout_extent()[1] reading describe the whole
        document? Sublime lays a long buffer's lines out over seconds after
        it is written (find-all v3.18's rig R-1: pgfmanual's 1,321 pages
        measured 1,180 px at the load's on_ready, the whole 1,557,460 px ~2
        s later); a scroll before then is clamped to the part laid out.

        The drawn window (docs/PLAN.md): a whole-document test, the reading
        within SETTLED_PX of this Layout's height. Not a per-page chrome
        range any more: with blocks of pages drawn as spacers, a chrome
        read off the whole extent would divide every bare line's error by
        the few pages drawn (attack RW-1)."""
        if not measured_total_height or measured_total_height <= 0:
            return False
        return abs(float(measured_total_height) - self.total_height()) \
            <= SETTLED_PX

    def calibrate(self, measured_total_height):
        """Correct `chrome` from one real layout_extent()[1] reading of a
        document every page of which is drawn: the reading spread over the
        pages, the tail with it (0).

        Returns the chrome now in use. A reading taken before the layout has
        settled implies a nonsensical per-page chrome, so it is ignored.
        Only exact while no line of the buffer is bare: the viewer reads the
        chrome off its rows otherwise (adopt).
        """
        chrome = self._chrome_of(measured_total_height)
        if chrome is None:
            return self.chrome
        if chrome != self.chrome or self.tail:
            self.chrome = chrome
            self.tail = 0.0
            self._offsets = None            # heights are unaffected by chrome
        return self.chrome

    def adopt(self, chrome=None, tail=None):
        """Take a chrome and a tail read off the view's own rows (the drawn
        window): the per-page chrome of a drawn run of pages, and what lies
        after the last page's line. None keeps the one in use. True if
        either moved."""
        moved = False
        if chrome is not None and float(chrome) != self.chrome:
            self.chrome = float(chrome)
            self._offsets = None
            moved = True
        if tail is not None and float(tail) != self.tail:
            self.tail = float(tail)
            moved = True
        return moved

    # -- viewport ----------------------------------------------------------

    def visible_range(self, viewport_y, viewport_h):
        """Inclusive 0-based (first, last) of the pages the viewport touches.

        A page taller than the viewport is the normal case when zoomed, and
        then first == last. Returns (0, -1) for an empty document, so
        range(first, last + 1) is empty rather than wrong.
        """
        n = self.n_pages()
        if n == 0:
            return 0, -1
        offsets = self.offsets()
        top = float(viewport_y)
        bottom = top + max(0.0, float(viewport_h))

        # offsets[first] <= top < offsets[first + 1]
        first = bisect.bisect_right(offsets, top) - 1
        first = min(max(first, 0), n - 1)
        # last page that starts before the viewport ends; a page starting
        # exactly at `bottom` has zero overlap and does not count.
        last = bisect.bisect_left(offsets, bottom) - 1
        last = min(max(last, first), n - 1)
        return first, last

    def window(self, first, last, prefetch):
        """Pages that should be resident for a visible range, ascending.

        Priority is the caller's business: this is the set, not the order.
        """
        n = self.n_pages()
        if n == 0 or last < first:
            return []
        prefetch = max(0, int(prefetch))
        lo = max(0, first - prefetch)
        hi = min(n - 1, last + prefetch)
        return list(range(lo, hi + 1))

    # -- anchoring ---------------------------------------------------------

    def anchor_from(self, viewport_y):
        """(page, fraction) for a viewport y, so zoom and reflow feel stable.

        The fraction spans chrome + image, not just the image, so every y maps
        into exactly one page and the round trip through
        position_from_anchor() is exact. The prototype divided by the image
        height alone, which made the gap between pages ambiguous.
        """
        n = self.n_pages()
        if n == 0:
            return 0, 0.0
        offsets = self.offsets()
        y = float(viewport_y)
        page = bisect.bisect_right(offsets, y) - 1
        page = min(max(page, 0), n - 1)
        # Deliberately unclamped: overscroll above the first page or past the
        # last one stays representable, and so round-trips.
        return page, (y - offsets[page]) / self.page_span(page)

    def point_at(self, x, y, pad_left=0.0):
        """Which page a layout point is on, and where inside its image.

        Returns `(page, x_px, y_px)` measured from the top-left corner of
        the page's IMAGE, or None when the point is not on a page at all --
        above the first, past the last, in the chrome between two, or left
        or right of the paper. "Nothing is there" is an answer a caller
        needs: a click on the margin must not be snapped onto a page.

        The units are image pixels, which map 1:1 to layout units here
        (measured at M2, slope 1.0000), so no scaling happens on the way in.
        Turning `y_px` into stext points is the caller's business and is one
        division by `page_size(page)[0] / boxes[page].w_pt` -- the same
        factor `pdftext.scale_rects` multiplies by on the way out.

        `pad_left` is where the paper starts across the layout -- the
        viewer's `paper_left()`, its html pad plus the INLINE_LEFT an inline
        page is drawn at -- so it has to come off x before the result means
        anything.

        This is the inverse of what the bands do, and it is the arithmetic a
        click lands on -- THE route: on 2026-08-26 Sublime's own text_point
        named the same page (page 17), but an inline page's line is
        page-tall, and low in it Sublime's text row names the NEXT line
        (rig I7, row 2 at 98 % of page 2). This Layout is right there too.
        """
        n = self.n_pages()
        if n == 0:
            return None
        offsets = self.offsets()
        y = float(y)
        if y < offsets[0] or y >= self.total_height():
            return None
        page = bisect.bisect_right(offsets, y) - 1
        page = min(max(page, 0), n - 1)
        # The page's header (the gap) is at the top of its line and the
        # chrome is its height, so the image starts `chrome` into the page's
        # span -- the same relation page_top() scrolls to.
        y_px = y - (offsets[page] + self.chrome)
        height = self._page_heights()[page]
        if y_px < 0.0 or y_px >= height:
            return None                     # between two pages
        x_px = float(x) - float(pad_left)
        if x_px < 0.0 or x_px >= self.page_size(page)[0]:
            return None                     # beside the paper
        return page, x_px, y_px

    def point_pt(self, x, y, pad_left=0.0):
        """Which page a layout point is on, and where inside it in STEXT
        units -- the space `pdftext` works in, and the one mupdf's annotation
        API turned out to take unchanged.

        `point_at` answers in image pixels; everything that knows about the
        content of a page -- spans, hits, links, annotations -- is in points.
        This is that one division, in one place, so no caller has to know the
        factor: `page_size(page)[0] / boxes[page].w_pt`, which is exactly
        what `pdftext.scale_rects` multiplies by on the way out.

        Returns None wherever `point_at` does, plus the degenerate page whose
        width is zero in one space or the other -- there is no factor then,
        and inventing one would place a click on a coordinate no glyph has.
        """
        hit = self.point_at(x, y, pad_left)
        if hit is None:
            return None
        page, x_px, y_px = hit
        scale = self.page_scale(page)
        if scale is None:
            return None
        return page, x_px / scale[0], y_px / scale[1]

    def y_at(self, page, y_pt):
        """The layout y of a point `y_pt` down page `page` (stext units, the
        rendered box's space): the inverse of point_pt's y. None for a page
        whose width is zero in either space -- no factor (point_pt's guard).
        The forward search's band, a search hit and a precise jump all land
        through it."""
        scale = self.page_scale(page)
        if scale is None:
            return None
        return self.offsets()[page] + self.chrome + float(y_pt) * scale[1]

    def position_from_anchor(self, page, fraction):
        """Inverse of anchor_from(). Clamps only the page index, which can be
        out of range after a recompile drops pages."""
        n = self.n_pages()
        if n == 0:
            return 0.0
        offsets = self.offsets()
        page = min(max(int(page), 0), n - 1)
        return offsets[page] + float(fraction) * self.page_span(page)

"""077: page rasters at the display's pixels, shown at the layout width.

On a scaled display (Windows 125 / 150 %) Sublime's layout units and an
<img>'s declared width are DIPs, so a raster as wide as its declared width
is stretched by the scale and blurred. The fix draws the raster at
`render_width` = width x the display scale device pixels and still declares
`width` (Layout.page_size); the width and the pad are on the device grid
(layout.pixel_step), so the page box starts and ends on whole device pixels
(step B, measured pixel-exact at his real 125 and 150 %, 2026-12-10).

This probe drives the real Viewer, its worker, its poll and the real export
command, against a fake backend that records each width it is asked for and
against the real MuPDF backend (mutool on PATH) on verify.pdf. The scale is
set through V.read_scale (the one reader apply_width and the poll share);
the stub's platform is Linux, so without it the scale is ui_scale alone.
The Windows reading itself (GetDpiForWindow) runs against a fake user32.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && PYTHONDONTWRITEBYTECODE=1 python3 dpi_probe.py
"""
import base64
import bisect
import contextlib
import io
import os
import re
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
from buffer_view import BufferView, RealPhantom, LAID
from phantom_layout import PhantomView
import PdfPane.core.viewer as V
import PdfPane.core.pdfpane as P
from PdfPane.core.layout import Layout, drawn_px, pixel_step
from PdfPane.core.renderer import detect_backend, png_size

sublime.Phantom = RealPhantom
FIX = os.path.join(os.path.realpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "PdfPane")), "tests",
    "fixtures")
VERIFY = os.path.join(FIX, "verify.pdf")
FAIL = []
#: The scale V.read_scale answers while the probe holds it; None = "cannot
#: be read now".
SCALE = [1.0]
REAL_READ = V.read_scale
REAL_FIT_ROOM = V.fit_room
SCALES = (1.25, 1.5, 1.75, 2.0)
ABSENT = "absent"               # a render call without the dims keyword
A4 = 841.89 / 595.276


def check(label, ok, detail=""):
    print("%-72s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    sys.stdout.flush()
    if not ok:
        FAIL.append(label)


class PageBox:
    def __init__(self, w_pt=595.276, h_pt=841.89):
        self.w_pt, self.h_pt = w_pt, h_pt


class WidthBackend:
    """A PNG-shaped answer per page; records every width asked for."""
    name = "mupdf"
    supports_invert = supports_tint = supports_links = supports_stext = True
    supports_pictures = False
    speed_factor = 1.0
    render_tinted = None

    def __init__(self):
        self.widths = []
        self.calls = []         # (pages, width, the dims keyword or ABSENT)

    def render(self, path, pages, width, invert=False, page_count=None,
               password=None, **kwargs):
        self.widths.append(width)
        self.calls.append((list(pages), width, kwargs.get("dims", ABSENT)))
        return {page: b"\x89PNG\r\n\x1a\n" + b"\0" * 64 for page in pages}


class Place:
    """A view on pages 1-2, reading."""
    anchor = last_anchor = None
    viewer = None

    def read_visible(self):
        return (0, 1)

    def reads(self):
        return True

    def reader_position(self):
        return (0.0, 0.0)

    def to_layout(self, y):
        return y

    def viewport_extent(self):
        return self.viewer.view.viewport_extent()

    def viewport_position(self):
        return (0.0, 0.0)

    def __getattr__(self, name):
        return lambda *a, **k: None


def viewer_at(scale, fit=800):
    """A loaded Viewer over six A4 pages at display scale `scale`, its fit
    room `fit` DIPs, its worker started."""
    SCALE[0] = scale
    view = BufferView()
    backend = WidthBackend()
    v = V.Viewer(view, "/tmp/dpi.pdf", backend)
    V.VIEWERS[view.id()] = v
    v.layout = Layout([PageBox() for _ in range(6)], chrome=24.0)
    V.fit_room = lambda view, fit=fit: fit
    v._complete_on_disk = lambda: False
    v.update_status = lambda: None
    v.sync_text = lambda: None
    v.clones = lambda: []
    place = Place()
    place.viewer = v
    v.live_places = lambda: [place]
    v.apply_width()
    v.write_buffer()
    v.apply_phantoms()
    v._ensure_worker()
    return v, backend


def pump(v, rounds=60):
    for _ in range(rounds):
        v.sync_wanted()
        time.sleep(0.004)
        sublime.drain()


printed = io.StringIO()


def drain_for(seconds):
    end = time.time() + seconds
    while time.time() < end:
        with contextlib.redirect_stdout(printed):
            sublime.drain()
        time.sleep(0.01)


def tick(v, seconds=0.1):
    """One poll of the real Viewer, then its UI callbacks."""
    with contextlib.redirect_stdout(printed):
        v.poll()
    drain_for(seconds)


def cached_png(v, page):
    url = v.cache.get(page)
    if not url:
        return None
    return base64.b64decode(url.split(",", 1)[1])


# ---------------------------------------------------------------- the reading
#
# H0: off Windows the scale is ui_scale alone, read once per plugin load.
prefs = sublime.load_settings("Preferences.sublime-settings")


def ui_reading(value):
    """read_scale off Windows with Preferences' ui_scale `value` (None:
    unset), the once-per-load memo emptied first."""
    del V._UI_SCALE[:]
    if value is None:
        prefs.erase("ui_scale")
    else:
        prefs.set("ui_scale", value)
    try:
        return REAL_READ(BufferView())
    finally:
        prefs.erase("ui_scale")
        del V._UI_SCALE[:]


check("H0 off Windows, no ui_scale: 1.0", ui_reading(None) == 1.0)
check("H0 off Windows, ui_scale 0 (auto): 1.0", ui_reading(0) == 1.0)
check("H0 off Windows, ui_scale 1.5: 1.5", ui_reading(1.5) == 1.5)
check("H0 off Windows, ui_scale -2 or \"big\": 1.0",
      (ui_reading(-2), ui_reading("big")) == (1.0, 1.0))
check("H0 off Windows, ui_scale 9: clamped to 4.0", ui_reading(9) == 4.0)
check("H0 off Windows, ui_scale 0.2: clamped to 0.5", ui_reading(0.2) == 0.5)
del V._UI_SCALE[:]
prefs.set("ui_scale", 1.5)
first = REAL_READ(BufferView())
prefs.set("ui_scale", 2.0)
again = REAL_READ(BufferView())
prefs.erase("ui_scale")
del V._UI_SCALE[:]
check("H0b ui_scale is read once per plugin load (Sublime applies it at a "
      "start)", (first, again) == (1.5, 1.5), repr((first, again)))


# H0w: the Windows reading -- the window's DPI over 96 times ui_scale; any
# failure is no reading (read_scale None).
class FakeUser32:
    def __init__(self, dpi):
        self.dpi = dpi
        self.asked = []

    def GetDpiForWindow(self, hwnd):
        self.asked.append(hwnd)
        if isinstance(self.dpi, Exception):
            raise self.dpi
        return self.dpi


class OldUser32:
    """A Windows before 10 1607: no GetDpiForWindow at all."""


class FakeWindow:
    def __init__(self, hwnd):
        self._hwnd = hwnd

    def hwnd(self):
        if isinstance(self._hwnd, Exception):
            raise self._hwnd
        return self._hwnd


class WindowView:
    def __init__(self, window):
        self._window = window

    def window(self):
        return self._window


@contextlib.contextmanager
def on_windows(user32):
    platform, saved = sublime.platform, list(V._USER32)
    sublime.platform = lambda: "windows"
    V._USER32[:] = [(None, user32)]
    try:
        yield
    finally:
        sublime.platform = platform
        V._USER32[:] = saved


def windows_reading(dpi, window=FakeWindow(0x1234), ui=None, user32=None):
    """read_scale on 'Windows' with a user32 answering `dpi` and
    Preferences' ui_scale `ui`."""
    del V._UI_SCALE[:]
    if ui is not None:
        prefs.set("ui_scale", ui)
    try:
        with on_windows(user32 if user32 is not None else FakeUser32(dpi)):
            view = WindowView(window)
            return REAL_READ(view)
    finally:
        prefs.erase("ui_scale")
        del V._UI_SCALE[:]


check("H0w Windows at 96 dpi: 1.0", windows_reading(96) == 1.0)
check("H0w Windows at 120 dpi: 1.25", windows_reading(120) == 1.25)
check("H0w Windows at 144 dpi: 1.5", windows_reading(144) == 1.5)
check("H0w Windows at 144 dpi with ui_scale 1.5: 2.25",
      windows_reading(144, ui=1.5) == 2.25)
check("H0w Windows at 960 dpi: clamped to 4.0",
      windows_reading(960) == 4.0)
for label, kwargs in (
        ("no window", {"window": None}),
        ("hwnd 0", {"window": FakeWindow(0)}),
        ("hwnd() raises", {"window": FakeWindow(AttributeError("hwnd"))}),
        ("GetDpiForWindow answers 0", {}),
        ("GetDpiForWindow raises", {"dpi": OSError("denied")}),
        ("no GetDpiForWindow (old Windows)", {"user32": OldUser32()})):
    dpi = kwargs.pop("dpi", 0)
    got = windows_reading(dpi, **kwargs)
    check("H0w %s: no reading (None)" % label, got is None, repr(got))
user32 = FakeUser32(120)
with on_windows(user32):
    V.read_scale(WindowView(FakeWindow(0xBEEF)))
check("H0w the DPI is asked of the window's own hwnd",
      user32.asked == [0xBEEF], repr(user32.asked))


V.read_scale = lambda view: SCALE[0]
try:
    # -------------------------------------------------------- scale 1.0
    # H1: at scale 1 nothing changes: the raster is as wide as the layout,
    # the declared heights are drawn_px's (master's), the pad is master's.
    v, b = viewer_at(1.0)
    pump(v)
    check("H1 scale 1.0: width 800, render_width 800, the backend asked 800",
          v.width == 800 and v.render_width == 800 and set(b.widths) == {800},
          repr((v.width, v.render_width, sorted(set(b.widths)))))
    check("H1b scale 1.0: every render call is master's (no dims keyword, "
          "one call a batch)", b.calls and all(d == ABSENT for _p, _w, d
                                              in b.calls),
          repr(b.calls[:2]))
    check("H1 scale 1.0: every page declared 800 x drawn_px (master's)",
          all(v.layout.page_size(i) == (800, drawn_px(800 * A4))
              for i in range(6)), repr(v.layout.page_size(0)))
    for fit in (1427, 1169, 1001, 777):
        v, b = viewer_at(1.0, fit=fit)
        check("H1 scale 1.0: a %d-DIP fit is laid %d (no snap)" % (fit, fit),
              v.width == fit and v.render_width == fit,
              repr((v.width, v.render_width)))
    v.view.em_width = lambda: 8.25
    pads, master = [], []
    for vw in range(1500, 1540):
        v.view.viewport_extent = lambda vw=vw: (float(vw), 800.0)
        pads.append(v.centre_pad(1000))
        left, right, _ = V.fit_box(vw, 8.25, 28)
        master.append(max(0, int(left + (right - left - 1000) / 2.0
                                 - V.INLINE_LEFT)))
    check("H1 scale 1.0: centre_pad is master's for 40 viewports",
          pads == master, repr(pads[:6]))

    # ---------------------------------------------------------- scale 1.5
    # H2: at 1.5 the layout stays in DIPs and the raster is 1.5 x as wide.
    v, b = viewer_at(1.5)
    pump(v)
    w, h = v.layout.page_size(0)
    html = v.html(0)
    check("H2 scale 1.5: layout width 800 DIP, render_width 1200",
          (v.width, v.render_width, w) == (800, 1200, 800),
          repr((v.width, v.render_width, w)))
    check("H2 the backend is asked for 1200 px only", set(b.widths) == {1200},
          repr(sorted(set(b.widths))))
    check("H2 each page at exactly its box, 1200 x %d (077 rows)"
          % (h * 1.5), b.calls and all(
              d != ABSENT and all(size == (1200, h * 1.5)
                                  for size in d.values())
              for _p, _w, d in b.calls), repr(b.calls[:2]))
    check("H2 the page's <img> still declares 800 x %d" % h,
          ('width="800" height="%d"' % h) in html)
    check("H2 the delivered raster is cached", 0 in v.cache)

    # H3: a delivery made at the old raster width is stale after a rescale.
    v, b = viewer_at(1.0)
    pump(v)
    SCALE[0] = 1.25
    v.invalidate(stretch=True)
    gen = v.generation
    v.cache.pop(3, None)
    v.deliver(gen, 800, v.invert, v.tint, [3],
              {3: "data:image/png;base64,AA"}, None)
    check("H3 after 1.0 -> 1.25: a raster delivered at 800 px is stale",
          3 not in v.cache, repr(v.render_width))
    v.deliver(gen, 1000, v.invert, v.tint, [3],
              {3: "data:image/png;base64,AA"}, None, sizes={
                  3: v.raster_dims(3)})
    check("H3 and one at 1000 px (800 x 1.25) at its box is kept",
          3 in v.cache)

    # H11: the torn read (the attack's a2 F1): apply_width writes the scale,
    # width and layout outside `cond`, so a batch can carry the new
    # generation and width with the old sizes; such a page is stale --
    # neither kept nor failed -- and asked again.
    v, b = viewer_at(1.25, fit=1427)
    pump(v)
    gen = v.generation
    for page, old in ((2, (1780, 2520)), (4, None)):
        v.cache.pop(page, None)
        v.failed.discard(page)
        v.deliver(gen, v.render_width, v.invert, v.tint, [page],
                  {page: "data:image/png;base64,AA"}, None,
                  sizes={page: old})
        check("H11 a page drawn at %r for a %r box is dropped, not failed"
              % (old, v.raster_dims(page)),
              page not in v.cache and page not in v.failed,
              repr((page in v.cache, page in v.failed)))
    v.deliver(gen, v.render_width, v.invert, v.tint, [2],
              {2: "data:image/png;base64,AA"}, None,
              sizes={2: v.raster_dims(2)})
    check("H11 and drawn at its box it is kept", 2 in v.cache)
    v.deliver(gen, v.render_width, v.invert, v.tint, [5],
              {5: "data:image/png;base64,AA"}, None)
    check("H11 a delivery from scale 1.0 (no sizes) after a rescale is "
          "dropped", 5 not in v.cache)

    # H12: mixed sizes (the attack's a2 F2): one call per size, in batch
    # order, each delivered as it ends.
    boxes = [PageBox(), PageBox(841.89, 595.276), PageBox(),
             PageBox(362.835, 272.126)]
    SCALE[0] = 1.25
    view = BufferView()
    mixed = WidthBackend()
    v = V.Viewer(view, "/tmp/dpi.pdf", mixed)
    V.VIEWERS[view.id()] = v
    v.layout = Layout(boxes, chrome=24.0)
    V.fit_room = lambda view: 1000
    v._complete_on_disk = lambda: False
    v.update_status = lambda: None
    v.sync_text = lambda: None
    v.clones = lambda: []
    place = Place()
    place.viewer = v
    place.read_visible = lambda: (0, 3)
    v.live_places = lambda: [place]
    v.apply_width()
    v.write_buffer()
    v.apply_phantoms()
    deliveries = []
    deliver = v.deliver

    def counted(*args, **kwargs):
        deliveries.append(list(args[4]))
        return deliver(*args, **kwargs)
    v.deliver = counted
    v._ensure_worker()
    pump(v)
    sizes = [sorted(set(d.values())) for _p, _w, d in mixed.calls]
    check("H12 a 4-page batch of 3 sizes is 3 calls, each one size, the "
          "first page's first", [p for p, _w, _d in mixed.calls]
          == [[1, 3], [2], [4]] and all(len(x) == 1 for x in sizes),
          repr([(p, d) for p, _w, d in mixed.calls]))
    check("H12 and 3 deliveries, each its own group's",
          deliveries[:3] == [[0, 2], [1], [3]], repr(deliveries))
    check("H12 every page cached", sorted(v.cache) == [0, 1, 2, 3],
          repr(sorted(v.cache)))

    # H13: the viewer's own map sites use k (the re-review's F1): at 1.25
    # and a 1424-unit fit an A4 page is declared 2012 for its exact 2013.94,
    # so a site that maps y by the width's factor lands up to ~1.9 units
    # off at the page's foot. Each site against Layout.y_at / point_pt.
    v, b = viewer_at(1.25, fit=1427)
    pump(v)
    lay = v.layout
    top = lay.offsets()[0] + lay.chrome
    w_pt = lay.boxes[0].w_pt
    check("H13 the page is drawn at other rows than its width says (H != E)",
          lay.page_size(0) == (1424, 2012) and lay.y_ratio(0) != 1.0,
          repr((lay.page_size(0), lay.y_ratio(0))))
    foot = (300.0, 790.0, 340.0, 805.0)            # a rect near the foot
    v.flash = (0, foot)
    v._html.pop(0, None)
    bands, _hrefs, _titles = v.page_bands(0, *lay.page_size(0))
    want = lay.y_at(0, foot[1] - 0.5) - top        # the band's 0.5-pt pad
    check("H13 page_bands: a band at the foot starts where y_at says",
          bands and abs(bands[0][1] - want) <= 0.75,
          repr((bands[:1], round(want, 2))))
    v.flash = None
    place = Place()
    place.viewer = v
    place.third_down = lambda y: y
    got = v._match_position(place, 0, w_pt, [foot])[1]
    check("H13 _match_position: a match at the foot lands where y_at says",
          abs(got - lay.y_at(0, foot[1])) <= 0.75,
          repr((got, round(lay.y_at(0, foot[1]), 2))))
    bottom = lay.y_at(0, foot[3])
    v.tab_place.viewport_position = lambda: (0.0, bottom - 400.0)
    v.view.viewport_extent = lambda: (900.0, 400.0 + 0.6)
    check("H13 _in_sight: a rect whose y_at bottom is 0.6 above the "
          "viewport's is in sight", v._in_sight(0, foot) is True)
    v.view.viewport_extent = lambda: (900.0, 400.0 - 0.6)
    check("H13 _in_sight: and 0.6 below it is not", v._in_sight(0, foot)
          is False)
    vy = lay.y_at(0, 700.0)
    v.tab_place.viewport_position = lambda: (0.0, vy)
    v.view.viewport_extent = lambda: (900.0, 400.0)
    seen = v.visible_slice(0)
    back = lay.point_pt(10.0, vy, 0.0)[2]
    check("H13 visible_slice: its top is point_pt's of the viewport's top",
          seen is not None and abs(seen[0] - back) < 1e-6,
          repr((seen, back)))
    px = v._page_px(0, foot)
    check("H13 _page_px (the bubble): the rect's y is y_at's",
          abs(px[1] - (lay.y_at(0, foot[1]) - top)) < 1e-6
          and abs(px[3] - (lay.y_at(0, foot[3]) - top)) < 1e-6, repr(px))
    reader = V.Place(v, v.view, True)
    view_top = lay.y_at(0, 760.0) - 300.0 / 3.0 - reader.BAND_SLACK
    reader._read_point(view_top, 300.0)
    back = lay.point_pt(10.0, view_top + 100.0 + reader.BAND_SLACK, 0.0)
    check("H13 Place._read_point: the reading point is point_pt's",
          reader.reading[0] == 1 and abs(reader.reading[1] - back[2]) < 1e-6
          and abs(reader.reading[1] - 760.0) < 1e-6,
          repr((reader.reading, back)))

    # H4: max_raster_width bounds the raster in device pixels (call 3).
    V.settings().set("max_raster_width", 1500)
    v, b = viewer_at(1.5, fit=800)
    v.zoom = 4.0
    v.apply_width()
    check("H4 zoom 4 at 1.5, max_raster_width 1500: render 1500, layout 1000",
          (v.render_width, v.width) == (1500, 1000),
          repr((v.width, v.render_width)))
    v, b = viewer_at(1.25, fit=800)
    v.zoom = 4.0
    v.apply_width()
    check("H4 zoom 4 at 1.25, max_raster_width 1500: render <= 1500, on the "
          "grid", v.render_width <= 1500 and v.width % 4 == 0
          and v.render_width == v.width * 1.25,
          repr((v.width, v.render_width)))
    V.settings().erase("max_raster_width")

    # H5: export writes the page at the pixels it has on the screen (call 2).
    v, b = viewer_at(1.5)
    pump(v)
    del b.widths[:]
    out_dir = tempfile.mkdtemp(prefix="dpi probe ")
    out = os.path.join(out_dir, "export.png")
    v.place = lambda view: type("P", (), {"current_page": lambda s: 0})()
    v.disk_allows = lambda what: True
    v.read_refused = lambda: False
    P.PdfPaneExportPngCommand(v.view).run(None, path=out)
    deadline = time.time() + 5
    while time.time() < deadline and not os.path.exists(out):
        time.sleep(0.02)
        sublime.drain()
    check("H5 export at 1.5 renders 1200 px (render_width) at the page's "
          "exact box, as the screen's", b.widths[-1:] == [1200]
          and b.calls[-1][2] == {1: v.raster_dims(0)},
          repr(b.calls[-1:]))
    shutil.rmtree(out_dir, ignore_errors=True)

    # ---------------------------------------------------- the device grid
    # H6: pixel_step; at each scale the width and every pad + INLINE_LEFT
    # are on it, so the page box starts and ends on whole device px.
    check("H6 pixel_step: 1.0->1, 1.25->4, 1.5->2, 1.75->4, 2.0->1",
          [pixel_step(x) for x in (1.0, 1.25, 1.5, 1.75, 2.0)]
          == [1, 4, 2, 4, 1])
    v, b = viewer_at(1.25, fit=1427)
    check("H6 at 1.25 a 1427-DIP fit is laid 1424 wide, render_width 1780",
          (v.width, v.render_width) == (1424, 1780),
          repr((v.width, v.render_width)))
    v, b = viewer_at(1.5, fit=1169.6)
    check("H6 at 1.5 his real 1169-DIP fit is laid 1168, render_width 1752 "
          "(step A drew 1753.5 for 1754)", (v.width, v.render_width)
          == (1168, 1752), repr((v.width, v.render_width)))
    for scale in SCALES:
        step = pixel_step(scale)
        widths, pads = [], []
        for fit in range(1000, 1040):
            v, b = viewer_at(scale, fit=fit + 0.3)
            widths.append((v.width, v.render_width))
            v.view.em_width = lambda: 8.247
            for vw in (1517.6, 1520.0, 1601.3, 1735.9):
                v.view.viewport_extent = lambda vw=vw: (vw, 800.0)
                pads.append(v.centre_pad(v.width))
        check("H6 at %.2f every width is a multiple of %d, its raster whole "
              "device px, less than %d DIP under the fit"
              % (scale, step, step),
              all(w % step == 0 and r == w * scale and fit - w < step
                  for (w, r), fit in zip(widths, range(1000, 1040))),
              repr(widths[:3]))
        check("H6 at %.2f every centre_pad + INLINE_LEFT is a multiple of %d"
              % (scale, step),
              all((p + V.INLINE_LEFT) % step == 0 for p in pads),
              repr(sorted(set(pads))[:6]))

    # H8: the box is drawn exactly (077 rows): the rows asked are the
    # declared height times the scale, a whole number, for 400 fits per
    # scale; master's drawn_px heights and no dims at 1.0.
    for scale in (1.0,) + SCALES:
        bad = []
        for fit in range(900, 1300):
            v, b = viewer_at(scale, fit=fit)
            w, h = v.layout.page_size(0)
            dims = v.raster_dims(0)
            want = None if scale == 1.0 else (w * scale, h * scale)
            if dims != want or (scale == 1.0
                                and h != drawn_px(v.render_width * A4)):
                bad.append((fit, w, h, dims))
        check("H8 at %.2f every fit's box is the raster asked (400 fits)"
              % scale, not bad, repr(bad[:3]))

    # H10: fit height and fit page still fit at a scale (rowshort's "always
    # fits", ui_probe's room - 1 <= h <= room at 1.0): the width cut to the
    # grid after the zoom, and the grid height, made a fitted page up to 4
    # units taller than the room at 125 % before height_fit.
    shapes = (("A4", 595.276, 841.89), ("Letter", 612.0, 792.0),
              ("A4 landscape", 841.89, 595.276), ("Beamer", 362.835, 272.126))
    for scale in (1.0,) + SCALES:
        step = pixel_step(scale)
        over, short, n = [], [], 0
        for name, w_pt, h_pt in shapes:
            for fit in range(700, 1500, 37):
                for vh in range(420, 1100, 29):
                    SCALE[0] = scale
                    view = BufferView()
                    view.viewport_extent = lambda vh=vh: (900.0, float(vh))
                    v = V.Viewer(view, "/tmp/dpi.pdf", WidthBackend())
                    V.VIEWERS[view.id()] = v
                    v.layout = Layout([PageBox(w_pt, h_pt)
                                       for _ in range(3)], chrome=24.0)
                    V.fit_room = lambda view, fit=fit: fit
                    v.apply_width()
                    v.write_buffer()
                    for mode in ("height", "page"):
                        v.zoom = 1.0
                        v.apply_width()
                        zoom = P.PdfPaneZoomCommand(view)._fit(v, mode)
                        v.zoom = max(0.1, min(zoom, 8.0))
                        v.apply_width()
                        h = v.layout.page_size(0)[1]
                        room = vh - v.layout.chrome
                        n += 1
                        if h > room:
                            over.append((name, fit, vh, mode, h, room))
                        # Fit page of a landscape page is capped by the
                        # width: only a height fit's lower bound is fixed.
                        # A grid width and a grid height (077 rows): the
                        # declared 7 units short at 125 / 175 % (X-DPI-FIT,
                        # the attack's F7); elsewhere a width step's
                        # height plus a height step.
                        floor = (room - 7.0 if scale in (1.25, 1.75) else
                                 room - step * h_pt / w_pt - step - 1.5)
                        if mode == "height" and h < floor \
                                and v.width > 120:
                            short.append((name, fit, vh, h, room))
                    V.VIEWERS.pop(view.id(), None)
        check("H10 at %.2f fit height and fit page never overflow the room "
              "(%d fits)" % (scale, n), not over, repr(over[:3]))
        check("H10 at %.2f fit height fills it to within its declared shortfall"
              % scale, not short, repr(short[:3]))

    # ------------------------------------------- the real poll and mutool
    # H7: a scale change while running is read at the poll and refits with
    # the same cooldown; a reading of None is no change. The real backend.
    V.fit_room = REAL_FIT_ROOM
    REAL = detect_backend("mupdf")

    class Recording:
        def __init__(self, real):
            self.real = real
            self.widths = []

        def __getattr__(self, name):
            return getattr(self.real, name)

        def render(self, pdf, pages, width, **kwargs):
            self.widths.append(width)
            return self.real.render(pdf, pages, width, **kwargs)

    tmp = tempfile.mkdtemp(prefix="dpi probe ")      # a space, on purpose
    doc = os.path.join(tmp, "the document.pdf")
    shutil.copyfile(VERIFY, doc)
    SCALE[0] = 1.0
    backend = Recording(REAL)
    view = BufferView()
    view.extent = LAID
    # An 811-DIP fit (a 903-DIP viewport at em 8.25): off every grid but
    # 2.0's, so each rescale's width is cut to its step.
    extent = view.viewport_extent()
    view.viewport_extent = lambda: (903.0, extent[1])
    v = V.Viewer(view, doc, backend)
    V.VIEWERS[view.id()] = v
    v.start()
    deadline = time.time() + 30
    while v.layout is None and time.time() < deadline:
        drain_for(0.05)
    for _ in range(10):
        tick(v)
    check("H7 the tab opens at 1.0: render_width = width",
          v.scale == 1.0 and v.render_width == v.width and 0 in v.cache,
          repr((v.scale, v.width, v.render_width)))
    png = cached_png(v, 0)
    check("H7 at 1.0 page 1's PNG is the declared size (master's rule)",
          png is not None and png_size(png) == v.layout.page_size(0),
          repr((png and png_size(png), v.layout.page_size(0))))
    width_before = v.width
    check("H7 at 1.0 the fit is 811 DIP, off the grid", width_before == 811,
          repr(width_before))
    for scale in SCALES:
        SCALE[0] = scale
        v.last_refit = 0.0
        for _ in range(15):
            tick(v)
        step = pixel_step(scale)
        w, h = v.layout.page_size(0)
        png = cached_png(v, 0)
        got = png_size(png) if png else None
        check("H7 -> %.2f: refit at the poll, width %d on the grid, the "
              "backend asked %d" % (scale, v.width, v.render_width),
              v.scale == scale and v.width % step == 0
              and width_before - v.width < step
              and backend.widths[-1:] == [v.render_width],
              repr((v.scale, v.width, backend.widths[-3:])))
        check("H7 -> %.2f: page 1's PNG is %r, the layout %dx%d DIP"
              % (scale, got, w, h),
              got is not None and got[0] == v.render_width == w * scale
              and got[1] == h * scale)
    # The cooldown: a change within 0.3 s of a refit waits for it.
    SCALE[0] = 1.25
    v.last_refit = 0.0
    tick(v)
    check("H7 back to 1.25", v.scale == 1.25, repr(v.scale))
    SCALE[0] = 1.5
    v.last_refit = time.time()
    tick(v, 0.05)
    held = v.scale
    time.sleep(0.35)
    tick(v)
    check("H7 a change inside the refit's cooldown waits for it, then "
          "refits", (held, v.scale) == (1.25, 1.5), repr((held, v.scale)))
    for _ in range(10):
        tick(v)
    # No reading: no change, whatever the scale was.
    SCALE[0] = None
    v.last_refit = 0.0
    renders_before = len(backend.widths)
    for _ in range(5):
        tick(v)
    check("H7 a scale that cannot be read now refits nothing",
          v.scale == 1.5 and v.render_width == v.width * 1.5
          and len(backend.widths) == renders_before,
          repr((v.scale, v.width, v.render_width,
                backend.widths[renders_before:])))
    # And the same scale again: no refit, no render.
    SCALE[0] = 1.5
    for _ in range(5):
        tick(v)
    check("H7 the same scale each tick renders nothing again",
          len(backend.widths) == renders_before,
          repr(backend.widths[renders_before:]))

    # H5r: export with the real backend at 1.25 writes render_width px.
    SCALE[0] = 1.25
    v.last_refit = 0.0
    for _ in range(10):
        tick(v)
    target = os.path.join(tmp, "export at 1.25.png")
    messages = []
    status = sublime.status_message
    sublime.status_message = messages.append
    try:
        P.PdfPaneExportPngCommand(v.view).run(None, path=target)
        deadline = time.time() + 30
        while time.time() < deadline and not (
                messages and not messages[-1].endswith("...")):
            drain_for(0.05)
    finally:
        sublime.status_message = status
    written = b""
    if os.path.exists(target):
        with open(target, "rb") as f:
            written = f.read()
    shown = cached_png(v, 0)
    check("H5r the real export at 1.25 is the screen's raster byte for byte "
          "(%d px wide, render_width, its exact box)" % v.render_width,
          bool(written) and written == shown)
    check("H5r the real export at 1.25 is %d px wide (render_width), the "
          "screen's PNG's size" % v.render_width,
          bool(written) and shown is not None
          and png_size(written) == png_size(shown)
          and png_size(written)[0] == v.render_width,
          repr((png_size(written) if written else None, messages[-1:])))
    v.close()
    V.VIEWERS.pop(view.id(), None)
    shutil.rmtree(tmp, ignore_errors=True)

    # H9: a failure to read the scale at apply_width gives 1.0 before any
    # reading (master's), and the last scale read after one (his Q2).
    SCALE[0] = None
    v, b = viewer_at(None, fit=1427)
    check("H9 apply_width with no reading ever: scale 1.0, width 1427 = "
          "render", (v.scale, v.width, v.render_width) == (1.0, 1427, 1427),
          repr((v.scale, v.width, v.render_width)))
    SCALE[0] = 1.25
    v.apply_width()
    SCALE[0] = None
    v.apply_width()
    check("H9 after a reading of 1.25, a refit with no reading keeps 1.25 "
          "(no render at 1.0 and back)",
          (v.scale, v.width, v.render_width) == (1.25, 1424, 1780),
          repr((v.scale, v.width, v.render_width)))
    # ------------------------------------- 077 rev 4: the drawn gap
    # The header gap on the grid (the rig's rule H5: a page is 1:1 only
    # when its header gap is whole device px). Through the real load
    # (_loaded) on a view laid out by its phantoms (PhantomView, WView).
    def set_header(gap, size):
        V.settings().set("page_gap", gap)
        V.settings().set("page_title_size", size)
        return V.header_from_settings()

    class LoadBackend(WidthBackend):
        """What the real load asks of a backend (window_probe's)."""
        supports_outline = True
        supports_links = supports_annotations = supports_stext = False

        def outline(self, pdf, password=None):
            return []

        def render(self, *args, **kwargs):
            return {}                   # no rasters: the layout is the row

    def loaded(scale, boxes, cls=PhantomView):
        SCALE[0] = scale
        view = cls()
        v = V.Viewer(view, "/tmp/dpi rows.pdf", LoadBackend())
        V.VIEWERS[view.id()] = v
        v._loaded(v.generation, boxes, "", None, False, None, None)
        sublime.drain()
        return v, view

    set_header(22, 11)
    for scale, want in ((1.0, (8, 14)), (1.25, (10, 14)), (1.5, (8, 14)),
                        (1.75, (10, 14)), (2.0, (8, 14))):
        v, view = loaded(scale, [PageBox() for _ in range(3)])
        body = v.html(0)
        pad = re.search(r"padding-top:(\d+)px; height:(\d+)px", body)
        got = (int(pad.group(1)), int(pad.group(2))) if pad else None
        check("H14 gap 22 at %.2f: the page's header is padding %d over a "
              "%d-px title row (drawn gap %d)" % (scale, want[0], want[1],
                                                  sum(want)),
              got == want and v.header()[0] == sum(want), repr(got))
        v.close()
        V.VIEWERS.pop(view.id(), None)

    MIXED = [PageBox(), PageBox(841.89, 595.276), PageBox(960.0, 540.0),
             PageBox(419.53, 595.276), PageBox(612.0, 792.0)] * 8
    for scale in (1.25, 1.5, 1.75):
        step = pixel_step(scale)
        v, view = loaded(scale, MIXED)
        seeded = [o for o in v.layout.offsets() if o % step]
        tops = view._tops()
        lines = [(tops[i + 1] - tops[i]) * scale for i in range(len(MIXED))]
        check("H18 a tab loaded at %.2f seeds its Layout with the drawn gap "
              "(%d): every offset on the %d grid" % (scale, v.header()[0],
                                                     step),
              v.layout.chrome == v.header()[0] and not seeded,
              repr((v.layout.chrome, seeded[:3])))
        check("H15 at %.2f every page line of a mixed document (A4, "
              "landscape, 16:9, narrow, Letter) is whole device px"
              % scale, all(x == int(x) for x in lines)
              and all(t % step == 0 for t in tops[:len(MIXED) + 1]),
              repr([x for x in lines if x != int(x)][:3]))
        v.close()
        V.VIEWERS.pop(view.id(), None)

    # H17: a rescale 1.0 -> 1.25 with the tab open: the gap 22 -> 24, and
    # the reader stays on its page and offset (the attack's a1 F4: regap's
    # steps after apply_width moved it). On a view that keeps its top page
    # line and the px into it across a change of the phantoms, as Sublime
    # was measured to (window_probe's WView, rig F4/F6).
    class WView(PhantomView):
        def __init__(self, buffer=None):
            PhantomView.__init__(self, buffer)
            self._anchored = None

        def _page_line(self, line):
            starts = self.line_starts()
            store = self.store.phantoms
            for phantom_id, point in store.at.items():
                info = store.info.get(phantom_id)
                if info is not None and 'id="pdfpane"' in info[1] \
                        and bisect.bisect_right(starts, point) - 1 == line:
                    return True
            return False

        def _seen(self):
            for each in self.store._views:
                if isinstance(each, WView) and each._anchored is None:
                    tops = each._tops()
                    line = max(0, min(len(tops) - 2, bisect.bisect_right(
                        tops, each.y) - 1))
                    each._anchored = (line, each.y - tops[line]) \
                        if each._page_line(line) else "pixel"
            PhantomView._seen(self)

        def viewport_position(self):
            if self._anchored is not None:
                anchored, self._anchored = self._anchored, None
                if anchored != "pixel":
                    line, into = anchored
                    tops = self._tops()
                    self.y = max(0.0, tops[min(line, len(tops) - 1)] + into)
            return (self.x, self.y)

        def set_viewport_position(self, p, animate=True):
            self._anchored = None
            PhantomView.set_viewport_position(self, p, animate)

        def window_to_layout(self, point):
            x, y = self.viewport_position()
            return (point[0] + x, point[1] + y)

    def reading(view):
        """(page, how far down its line, as a fraction): the reader's place
        by the fake's own rows -- a fraction, since the page is laid at a
        new width on the 1.25 grid (811 -> 808) and a new gap."""
        tops = view._tops()
        y = view.viewport_position()[1]
        line = max(0, bisect.bisect_right(tops, y) - 1)
        return line + 1, (y - tops[line]) / (tops[line + 1] - tops[line])

    def poll(v, n):
        for _ in range(n):
            v.last_stat = time.time() + 1e9
            with contextlib.redirect_stdout(printed):
                v.poll()
            drain_for(0.02)

    for n, page, into in ((300, 200, 900), (300, 40, 1500),
                          (2000, 1500, 700)):
        v, view = loaded(1.0, [PageBox() for _ in range(n)], WView)
        poll(v, 6)
        y = view._tops()[page - 1] + into
        v.tab_place._scroll_to((view.viewport_position()[0], y))
        poll(v, 8)
        before = reading(view)
        SCALE[0] = 1.25
        v.last_refit = 0.0
        poll(v, 12)
        after = reading(view)
        span = view._tops()[after[0]] - view._tops()[after[0] - 1]
        check("H17 1.0 -> 1.25 at p.%d: the gap %d -> %d, the reader on the "
              "same page, within a unit of the same place in it"
              % (before[0], 22, v.header()[0]),
              v.scale == 1.25 and v.header()[0] == 24
              and after[0] == before[0]
              and abs(after[1] - before[1]) * span <= 1.0,
              repr((before, after, span)))
        v.close()
        V.VIEWERS.pop(view.id(), None)
    set_header(22, 11)
finally:
    V.read_scale = REAL_READ
    V.fit_room = REAL_FIT_ROOM

print()
print("FAILED: %s" % FAIL if FAIL else "all passed")
sys.exit(1 if FAIL else 0)

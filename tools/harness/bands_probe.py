"""The marks' bands on the paper each page actually landed on (PLAN "The
marks' bands follow the page's paper"; hue design Q4).

The bands -- the search hits, the cursor's hit, the pending marks (green
new, red removing) and the flash -- are translucent washes tuned for one
side of the scale: LIGHT_PAPER_BANDS for a light paper, DARK_PAPER_BANDS
for a dark one. The rule: a page's bands are the palette of the paper its
SHEET shows -- its raster's own landed paper (the tint script's verdict, or
the plain render's assumed paper), a stretched raster's from the render that
drew it, the failed sheet's and the placeholder's own colour. Per page: under
"readable" two pages of one document land on different sides.

Driven through the real render worker and deliver(), on the real MuPDF
backend, for every page_appearance value on Breakers (light) and Mariana
(dark). The paper a page landed on is read from the raster itself (its
modal colour, decoded), never from what the code believes; each page's
bands are what page_bands emits for it. The instrument is proved able to
see a mismatch: under readable each scheme must land pages on both sides.

  bands-0  readable lands pages on both sides on each scheme (the instrument)
  bands-1  each page's bands are the palette of the paper it landed on
  bands-2  every kind is painted, and on a near-grey paper each band's
           CIEDE2000 against it is within 10 % of its palette's promise:
           the weakest it has today (master's pick) on a grey paper of its
           own side
  bands-3  the placeholder and the failed sheet: their own colour's palette
  bands-4  a stretched raster keeps the palette of the render that drew it
  bands-5  a page landed again takes its new paper's palette: after an
           appearance change (stretched and not), a zoom and a reload
  bands-6  a raster whose pixels cannot be read (a filtered PNG) takes its
           render's assumed paper, not the page's earlier one

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 bands_probe.py
"""
import base64
import contextlib
import io
import math
import os
import shutil
import sys
import tempfile
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import PdfPane.core.viewer as V
import PdfPane.core.renderer as R
from PdfPane.core.layout import Layout
from PdfPane.core.renderer import PageAnnotation
from appearance_fixture import appear
from pages_fixture import Session
import interop

REPO = os.path.realpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "PdfPane"))
FIX = os.path.join(REPO, "tests", "fixtures")
SLIDES = os.path.join(FIX, "slides.pdf")
sys.path.append(os.path.join(REPO, "tests"))       # appended: no shadowing
sys.path.append(FIX)
from test_renderer import decode_rgb_png
import mkpdf

FAIL = []


def check(label, ok, detail=""):
    print("%-72s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


SCHEMES = {"Breakers": ("#fcfdfd", "#333333"),
           "Mariana": ("#303841", "#d8dee9")}
# A mid-grey paper (mean 140, light) whose failed sheet (112) is dark: the
# one case where the failed sheet and the placeholder are on two sides.
MID = {"Mid": ("#8c8c8c", "#101010")}
WIDTH = 200                                         # px; the decode is Python


class Box:
    def __init__(self):
        self.w_pt, self.h_pt = 612.0, 792.0


class FakeView(sublime.ViewPhantoms):  # the buffer's phantoms (harness)
    def __init__(self, ident, scheme):
        self._id = ident
        self._s = sublime._Settings()
        self._st = {}
        self.y = 0.0
        bg, fg = dict(SCHEMES, **MID)[scheme]
        self._style = {"background": bg, "foreground": fg}

    def line_height(self): return 18.0
    def id(self): return self._id
    def is_valid(self): return True
    def window(self): return None
    def viewport_position(self): return (0.0, self.y)
    def em_width(self): return 8.25
    def viewport_extent(self): return (900.0, 800.0)
    def layout_extent(self): return (900.0, 300000.0)
    def set_viewport_position(self, p, a): self.y = p[1]
    def text_point(self, r, c): return r
    def settings(self): return self._s
    def style(self): return dict(self._style)
    def size(self): return 0
    def set_read_only(self, ro): pass
    def run_command(self, n, a=None): pass
    def set_status(self, k, v): self._st[k] = v
    def get_status(self, k): return self._st.get(k, "")
    def erase_status(self, k): self._st.pop(k, None)


# ------------------------------------------------------------- the pages
#
# One built document of a page's background and its text's colour each
# (test_renderer.build_coloured's shape), and slides.pdf. Measured sides
# (TestSchemeAndReadable): under readable a white page lands dark on Mariana
# and light on Breakers, coral and teal land light on both, and slides p1
# stays dark on Breakers.
SIDES = [((255, 255, 255), (0, 0, 0)),              # white
         ((255, 127, 80), (0, 0, 0)),               # coral
         ((0, 128, 128), (255, 255, 255))]          # teal
BUILT = tempfile.mkdtemp(prefix="pdfpane bands ")


def build_sides(pages=SIDES, name="sides.pdf"):
    def col(c):
        return "%.4f %.4f %.4f" % tuple(v / 255.0 for v in c)
    text = "".join("BT /F1 18 Tf %%s rg 60 %d Td (Body text line %d of the page) Tj ET\n"
                   % (600 - 30 * k, k) for k in range(8))
    path = os.path.join(BUILT, name)
    mkpdf.build(path, [
        {"media": "0 0 612 792",
         "res": "/Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >>",
         "content": "%s rg 0 0 612 792 re f %s rg 60 300 480 40 re f\n" % (col(bg), col(ink))
                    + text.replace("%s", col(ink))} for bg, ink in pages])
    return path


# path, page count, the pages drawn (0-based)
DOCS = {"sides": (build_sides(), len(SIDES), range(len(SIDES))),
        "slides": (SLIDES, 4, range(4)),
        # Pictures p16, text over a grey picture: kept white on a dark scheme
        # under readable (his Q5), so it lands on Mariana's ink colour.
        "pictures": (os.path.join(FIX, "pictures.pdf"), 33, [15])}


# ------------------------------------------------------------- colour

def lab(c):
    def lin(v):
        v /= 255.0
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = [lin(x) for x in c]
    x = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883
    f = lambda t: t ** (1 / 3.0) if t > 0.008856 else 7.787 * t + 16 / 116.0
    return (116 * f(y) - 16, 500 * (f(x) - f(y)), 200 * (f(y) - f(z)))


def de2000(c1, c2):
    """CIEDE2000 between two sRGB colours."""
    (L1, a1, b1), (L2, a2, b2) = lab(c1), lab(c2)
    C1, C2 = math.hypot(a1, b1), math.hypot(a2, b2)
    cb = (C1 + C2) / 2
    G = 0.5 * (1 - math.sqrt(cb ** 7 / (cb ** 7 + 25.0 ** 7)))
    a1p, a2p = (1 + G) * a1, (1 + G) * a2
    C1p, C2p = math.hypot(a1p, b1), math.hypot(a2p, b2)
    h1 = math.degrees(math.atan2(b1, a1p)) % 360
    h2 = math.degrees(math.atan2(b2, a2p)) % 360
    dL, dC = L2 - L1, C2p - C1p
    if C1p * C2p == 0:
        dh = 0
    elif abs(h2 - h1) <= 180:
        dh = h2 - h1
    else:
        dh = h2 - h1 - 360 if h2 > h1 else h2 - h1 + 360
    dH = 2 * math.sqrt(C1p * C2p) * math.sin(math.radians(dh / 2))
    Lb, Cb = (L1 + L2) / 2, (C1p + C2p) / 2
    if C1p * C2p == 0:
        hb = h1 + h2
    elif abs(h1 - h2) <= 180:
        hb = (h1 + h2) / 2
    else:
        hb = (h1 + h2 + 360) / 2 if h1 + h2 < 360 else (h1 + h2 - 360) / 2
    T = (1 - 0.17 * math.cos(math.radians(hb - 30))
         + 0.24 * math.cos(math.radians(2 * hb))
         + 0.32 * math.cos(math.radians(3 * hb + 6))
         - 0.20 * math.cos(math.radians(4 * hb - 63)))
    dth = 30 * math.exp(-((hb - 275) / 25) ** 2)
    Rc = 2 * math.sqrt(Cb ** 7 / (Cb ** 7 + 25.0 ** 7))
    Sl = 1 + 0.015 * (Lb - 50) ** 2 / math.sqrt(20 + (Lb - 50) ** 2)
    Sc, Sh = 1 + 0.045 * Cb, 1 + 0.015 * Cb * T
    Rt = -math.sin(math.radians(2 * dth)) * Rc
    return math.sqrt((dL / Sl) ** 2 + (dC / Sc) ** 2 + (dH / Sh) ** 2
                     + Rt * (dC / Sc) * (dH / Sh))


def rgba_of(url):
    """The colour a translucent band's data URL paints: its one pixel."""
    raw = base64.b64decode(url.split(",", 1)[1])
    i, idat, ctype = 8, b"", None
    import struct
    import zlib
    while i < len(raw):
        n, tag = struct.unpack(">I4s", raw[i:i + 8])
        if tag == b"IHDR":
            ctype = raw[i + 8 + 9]
        elif tag == b"IDAT":
            idat += raw[i + 8:i + 8 + n]
        i += 12 + n
    flat = zlib.decompress(idat)
    if ctype != 6:
        raise ValueError("a band is RGBA, this is colour type %r" % ctype)
    return tuple(flat[1:5])


def over(band, paper):
    a = band[3] / 255.0
    return tuple(a * band[k] + (1 - a) * paper[k] for k in range(3))


def contrast(url, paper):
    return de2000(paper, over(rgba_of(url), paper))


KINDS = ("all", "current", "pending", "removing", "flash")
PALETTES = {"light": V.LIGHT_PAPER_BANDS, "dark": V.DARK_PAPER_BANDS}


def master_side(drawn):
    """The palette master 382cdc7 picks for a tab drawn `drawn`: dark for
    every appearance but the original (refresh_placeholder's
    `band_palette(self.appearance != ORIGINAL)`)."""
    return "light" if drawn == V.ORIGINAL else "dark"


def promise(rows):
    """What each palette promises today on the side it is tuned for: per
    kind, its weakest contrast on the near-grey papers this run's pages
    landed on where master's pick was already that side (white for the
    light washes; black, Mariana's papers and a dark slide kept dark on
    Breakers for the dark ones)."""
    got = {}
    for _v, _s, _d, _p, drawn, paper, side, _g, _k in rows:
        if grey(paper) and master_side(drawn) == side:
            for k in KINDS:
                c = contrast(PALETTES[side][k], paper)
                got.setdefault(side, {})[k] = min(
                    got.get(side, {}).get(k, c), c)
    return got


# A band "meets" the promise within 10 % of it: the paper a page lands on is
# not always one of the papers the promise was measured on (a flipped slide
# lands on 232 grey). On master the other side's palette sits at 0.76 (the
# dark hits on Breakers' paper) and 0.82 (the light removing band on a dark
# slide). A band under it passes only where the other palette is under it
# by more on the same paper (the flash on Mariana's blue-grey ink colour):
# no pick can do better there, and the line says so.
MEETS = 0.9


def grey(rgb):
    """A near-grey paper, where the promise is measured: on a coloured one a
    wash of a near hue is weak whichever palette is picked (the red
    removing band on coral, 0.3 for both), so it would measure the page."""
    return max(rgb) - min(rgb) <= 40


def light(rgb):
    return sum(rgb) / 3.0 >= 128          # _page_edge's and _failed_paper's


def palette_name(srcs):
    """"light", "dark", or what the srcs are when they are neither."""
    if srcs and all(s in V.LIGHT_PAPER_BANDS.values() for s in srcs):
        return "light"
    if srcs and all(s in V.DARK_PAPER_BANDS.values() for s in srcs):
        return "dark"
    return "mixed %r" % (sorted(set(s[-12:] for s in srcs)),)


def landed_paper(url):
    """The raster's modal colour: the paper the page actually shows."""
    _w, _h, rows = decode_rgb_png(base64.b64decode(url.split(",", 1)[1]))
    counts = {}
    for row in rows:
        for px in row:
            counts[px] = counts.get(px, 0) + 1
    return max(counts, key=counts.get)


# ------------------------------------------------------------- driving

def run_batch(v, pages, timeout=60.0):
    """The worker draws exactly `pages` (0-based) as one batch; wait for it
    to land (render_fail_probe's)."""
    with v.cond:
        v.wanted = list(pages)
        v.cap = len(pages)
        v.tab_place.visible = (min(pages), max(pages))
        v._ranges = [v.tab_place.visible]
        v._wake = True
        v.cond.notify()
    v._ensure_worker()
    printed = io.StringIO()
    deadline = time.time() + timeout
    while time.time() < deadline:
        with contextlib.redirect_stdout(printed):
            sublime.drain()
        with v.cond:
            done = (all(p in v.cache or p in v.failed for p in pages)
                    and not v.inflight)
        if done:
            with contextlib.redirect_stdout(printed):
                sublime.drain()
            break
        time.sleep(0.02)
    return printed.getvalue()


def stop(v):
    with v.cond:
        v._stopped = True
        v.cond.notify()


def carry_every_band(v, page):
    """The flash, two hits (one the cursor's) and a pending add and remove
    on `page`: one band of each kind."""
    v.flash = (page, (40.0, 60.0, 300.0, 72.0))

    v.search = Session()
    v.search.cursor = (page, 1)
    v.text_rects[page] = (612.0, [[(50.0, 100.0, 120.0, 112.0)],
                                  [(50.0, 130.0, 120.0, 142.0)]])
    add = PageAnnotation(page, "Highlight", [(70.0, 400.0, 240.0, 412.0)], obj=0)
    add.serial = "bands-%d" % page
    gone = PageAnnotation(page, "Square", [(70.0, 430.0, 240.0, 442.0)],
                          contents="old", obj=40 + page)
    v.pending = [V.PendingMark("add", add),
                 V.PendingMark("remove", gone, base="old")]


def bands_of(v, page):
    """{kind: src} of the painted bands page_bands emits for `page`."""
    carry_every_band(v, page)
    w, h = v.layout.page_size(page)
    bands, _hrefs, _titles = v.page_bands(page, w, h)
    srcs = [b[-1] for b in bands]
    v.flash = None
    v.pending = []
    v.text_rects.pop(page, None)
    v.search = None
    return srcs


def kinds_of(srcs):
    """{kind: src}, the kind named by whichever palette holds the src."""
    got = {}
    for s in srcs:
        for pal in (V.LIGHT_PAPER_BANDS, V.DARK_PAPER_BANDS):
            for k, url in pal.items():
                if url == s:
                    got[k] = s
    return got


def viewer(doc, scheme, ident, backend=None):
    pdf, n, _drawn = DOCS[doc]
    v = V.Viewer(FakeView(ident, scheme), pdf, backend or REAL)
    v.layout = Layout([Box() for _ in range(n)], chrome=24.0)
    v.layout.set_width(WIDTH)
    v.width = WIDTH
    return v


def win_mupdf():
    """mutool.exe 1.28.5 through interop, or None when PDFPANE_MUTOOL_WIN is
    unset (savenet_probe's): only path() differs, a Windows path."""
    exe = os.environ.get("PDFPANE_MUTOOL_WIN")
    if not exe:
        return None

    class WinMuPdf(R.MuPdfBackend):
        def path(self, p):
            return R.subprocess.check_output(["wslpath", "-w", str(p)],
                                             text=True).strip()
    return WinMuPdf({"mutool": R.ToolSpec("mutool", [exe], "native",
                                          "1.28.5")})


REAL = R.detect_backend("mupdf")
VALUES = R.APPEARANCES
ident = [100]
CASES = []                      # every backend's page cases, for the total


def page_cases(backend, tag):
    """bands-0..bands-2 on `backend`: every value, scheme and page."""
    table, sides_seen = [], {}
    for value in VALUES:
        for scheme in SCHEMES:
            for doc in DOCS:
                ident[0] += 1
                v = viewer(doc, scheme, ident[0], backend)
                drawn = appear(v, value)
                pages = list(DOCS[doc][2])
                printed = run_batch(v, pages)
                for page in pages:
                    url = v.cache.get(page)
                    if url is None and tag == "1.28.5" \
                            and interop.carries(printed):
                        # The page's render failed of WSL's interop (its
                        # console line says so): the arm did not run.
                        stop(v)
                        raise RuntimeError("p%d: %s" % (page + 1,
                                                        printed.strip()))
                    if url is None:
                        check("%s %s/%s/%s p%d: drawn" % (tag, value, scheme,
                                                          doc, page + 1),
                              False, "failed" if page in v.failed else "missing")
                        continue
                    paper = landed_paper(url)
                    side = "light" if light(paper) else "dark"
                    srcs = bands_of(v, page)
                    if drawn == V.READABLE:
                        sides_seen.setdefault(scheme, set()).add(side)
                    table.append((value, scheme, doc, page + 1, drawn, paper,
                                  side, palette_name(srcs), kinds_of(srcs)))
                stop(v)

    promised = promise(table)
    print("\n%s -- the promise (CIEDE2000): %r" % (tag, {
        side: {k: round(c, 1) for k, c in sorted(kinds.items())}
        for side, kinds in sorted(promised.items())}))
    print("value     scheme    doc     page drawn     landed paper     side  "
          "bands  match  contrast (share of the promise, the least band)")
    for value, scheme, doc, page, drawn, paper, side, got, kinds in table:
        shares = {k: contrast(src, paper) / promised[side][k]
                  for k, src in kinds.items()}
        # The band the other palette would have painted, beside the one
        # emitted.
        others = {k: contrast(V.LIGHT_PAPER_BANDS[k]
                              if src == V.DARK_PAPER_BANDS[k]
                              else V.DARK_PAPER_BANDS[k], paper)
                  / promised[side][k] for k, src in kinds.items()}
        least = min(shares, key=shares.get) if shares else None
        print("%-9s %-9s %-7s p%-3d %-9s %-16s %-5s %-6s %-6s %s %.2f"
              % (value, scheme, doc, page, drawn, paper, side, got[:6],
                 got == side, least, shares.get(least, float("nan"))))
        label = "%s %s on %s, %s p%d" % (tag, value, scheme, doc, page)
        check("bands-1 %s: the bands are the landed paper's (%s)"
              % (label, side), got == side, "%s on %s %r" % (got, side, paper))
        check("bands-2 %s: every kind painted" % label,
              sorted(kinds) == sorted(KINDS), repr(sorted(kinds)))
        if grey(paper):
            short = sorted(k for k in shares if shares[k] < MEETS)
            check("bands-2 %s: every band meets %.0f %% of its side's "
                  "promise, or no pick does" % (label, 100 * MEETS),
                  all(shares[k] >= others[k] for k in short),
                  "%s %.2f" % (least, shares.get(least, 0)))
            for k in short:
                print("  short: %s %.2f of the promise, the palette not "
                      "picked %.2f" % (k, shares[k], others[k]))

    check("bands-0 %s the instrument can see a mismatch: readable lands "
          "pages on both sides on each scheme" % tag,
          all(sides_seen.get(s) == {"light", "dark"} for s in SCHEMES),
          repr(sides_seen))
    CASES.extend(table)


INTEROP_DOWN = []


def win_arm_raised(error):
    """The 1.28.5 arm raised `error`: NOT RUN (interop down) when it carries
    WSL's interop signature (tools/harness/interop.py), else a FAIL."""
    if interop.down(error):
        print("1.28.5: NOT RUN (interop down) %r" % (error,))
        INTEROP_DOWN.append("1.28.5")
        return
    check("1.28.5 ran to its end", False, repr(error))


def interop_control():
    """The rule's positive control, through win_arm_raised and out of the
    log's sight: another error FAILs, interop's is NOT RUN. Its own line
    says "skipped": the gate counts every line with the words NOT RUN."""
    seen = []
    for error in (RuntimeError("p1: PdfPane: could not render page 1: "
                               "mutool: error: cannot open document"),
                  RuntimeError("p1: PdfPane: could not render page 1: "
                               + interop.SEEN)):
        failed, skipped = len(FAIL), len(INTEROP_DOWN)
        with contextlib.redirect_stdout(io.StringIO()):
            win_arm_raised(error)
        seen.append(("fail" if len(FAIL) > failed else "")
                    + ("skipped" if len(INTEROP_DOWN) > skipped else ""))
        del FAIL[failed:]
        del INTEROP_DOWN[skipped:]
    check("[instrument] interop's rule: the 1.28.5 arm's other error FAILs, "
          "only interop's signature is skipped", seen == ["fail", "skipped"],
          repr(seen))


page_cases(REAL, "1.23.10")
WIN = win_mupdf()
if WIN is None:
    print("1.28.5: NOT RUN (no PDFPANE_MUTOOL_WIN)")
else:
    try:
        page_cases(WIN, "1.28.5")
    except Exception as e:
        traceback.print_exc()
        win_arm_raised(e)
interop_control()


# ------------------------------------------------- the sheets without a page

def sheet_row(value, scheme, kind):
    """The bands on the placeholder or the failed sheet: that sheet's own
    colour decides, which is the scheme's paper on a tinted tab."""
    ident[0] += 1
    v = viewer("sides", scheme, ident[0])
    appear(v, value)
    if kind == V.SHEET_FAILED:
        v.failed.add(0)
        v._html.pop(0, None)
    if v.sheet(0)[1] != kind:
        raise RuntimeError("page 1 is on %r, not %r" % (v.sheet(0), kind))
    rgb = landed_paper_of_sheet(v, kind)
    side = "light" if light(rgb) else "dark"
    got = palette_name(bands_of(v, 0))
    check("bands-3 %s on %s, the %s sheet %r: the bands are its (%s)"
          % (value, scheme, kind, rgb, side), got == side, got)
    v.close()


def landed_paper_of_sheet(v, kind):
    url = v.placeholder if kind == V.SHEET_PLACEHOLDER else v.failed_paper
    raw = base64.b64decode(url.split(",", 1)[1])
    return decode_rgb_png(raw)[2][0][0]


for value in VALUES:
    for scheme in list(SCHEMES) + list(MID):
        for kind in (V.SHEET_PLACEHOLDER, V.SHEET_FAILED):
            sheet_row(value, scheme, kind)


# ------------------------------------------------- a stretched raster

# A choice keeps the pages in view up, stretched, until the new look lands
# (invalidate(stretch=True)): the stretched raster still shows the paper of
# the render that drew it, and its bands are that paper's -- not the new
# appearance's, which no page shows yet.
def stretched_row(scheme, before, after):
    ident[0] += 1
    v = viewer("sides", scheme, ident[0])
    appear(v, before)
    run_batch(v, [0])
    stop(v)
    url = v.cache.get(0)
    paper = landed_paper(url)
    side = "light" if light(paper) else "dark"
    appear(v, after)
    v._ranges = [(0, 0)]
    v.invalidate(stretch=True)
    kind = v.sheet(0)[1]
    got = palette_name(bands_of(v, 0))
    check("bands-4 %s -> %s on %s, the stretched raster (%s): its own "
          "render's bands" % (before, after, scheme, side),
          kind == V.SHEET_STRETCHED and got == side, "%s %s" % (kind, got))
    v.close()


stretched_row("Mariana", V.SCHEME, V.ORIGINAL)      # a dark page, light next
stretched_row("Breakers", V.ORIGINAL, V.INVERT)     # a light page, dark next


# A new scheme under the same appearance moves only the tint, and since his
# decision of 2026-12-12 ("Changing the appearance should behave like
# changing color schemes": both in one step, no blank) it keeps the pages in
# view up the same way, through the real restyle(): the old raster, with
# its own render's bands, until the new one lands -- not the new paper's
# placeholder (before it, every raster was dropped).
def tint_stretched_row(value, before, after):
    ident[0] += 1
    v = viewer("sides", before, ident[0])
    appear(v, value)
    run_batch(v, [0])
    stop(v)
    url = v.cache.get(0)
    side = "light" if light(landed_paper(url)) else "dark"
    tint = v.tint
    v._ranges = [(0, 0)]
    bg, fg = SCHEMES[after]
    v.view._style = {"background": bg, "foreground": fg}
    acted = v.restyle()
    src, kind = v.sheet(0)
    got = palette_name(bands_of(v, 0))
    check("bands-4 %s, %s -> %s, a new tint: the old raster stays (%s), "
          "its own render's bands" % (value, before, after, side),
          acted and v.appearance == value and v.tint != tint
          and kind == V.SHEET_STRETCHED and src == url and got == side,
          "%s %s, %s, tint moved %s" % (acted, kind, got, v.tint != tint))
    v.close()


tint_stretched_row(V.SCHEME, "Mariana", "Breakers")     # dark paper, light next
tint_stretched_row(V.READABLE, "Breakers", "Mariana")


# ------------------------------------------------- a page landed again
#
# Every appearance change, zoom, refit and reload lands pages again: the new
# raster's paper replaces the old one's (deliver), whatever it was.

def restart(v):
    """The worker again, after stop(): _ensure_worker never restarts a
    finished thread (the review's hostile.py)."""
    v._stopped = False
    if v.worker is not None:
        v.worker.join(10)
    v.worker = None


def shown_side(v, page):
    """The side of the paper the page's sheet shows, from its pixels."""
    url = v.sheet(page)[0]
    return "light" if light(landed_paper(url)) else "dark"


def landed_again(label, v, pages=(0, 1, 2)):
    for page in pages:
        got = palette_name(bands_of(v, page))
        want = shown_side(v, page)
        check("bands-5 %s, p%d %s: its paper's bands (%s)"
              % (label, page + 1, v.sheet(page)[1], want),
              got == want and v.sheet(page)[1] == V.SHEET_RASTER,
              "%s, %r" % (got, v.papers.get(page)))


def relanding(scheme):
    ident[0] += 1
    v = viewer("sides", scheme, ident[0])
    appear(v, V.ORIGINAL)
    run_batch(v, [0, 1, 2])
    stop(v)
    # An appearance chosen: the pages in view stretched, then landed again.
    appear(v, V.INVERT)
    v._ranges = [(0, 2)]
    v.invalidate(stretch=True)
    restart(v)
    run_batch(v, [0, 1, 2])
    stop(v)
    landed_again("%s original -> invert, stretched" % scheme, v)
    # A zoom: stretched and landed again, on pages landed twice before.
    v.set_zoom(1.25)
    restart(v)
    run_batch(v, [0, 1, 2])
    stop(v)
    landed_again("%s invert, then a zoom" % scheme, v)
    # An appearance chosen with every raster dropped (invalidate without
    # stretch: no caller drops them all since a new tint stretches too,
    # 2026-12-12; kept as the drop's own row).
    appear(v, V.ORIGINAL)
    v.invalidate()
    restart(v)
    run_batch(v, [0, 1, 2])
    stop(v)
    landed_again("%s invert -> original, dropped" % scheme, v)
    v.close()


def reloading(scheme):
    """The file replaced by the same pages in reverse: p1 white -> teal."""
    ident[0] += 1
    path = os.path.join(BUILT, "reloaded %s.pdf" % scheme)
    shutil.copyfile(DOCS["sides"][0], path)
    DOCS["reloaded"] = (path, len(SIDES), range(len(SIDES)))
    v = viewer("reloaded", scheme, ident[0])
    appear(v, V.ORIGINAL)
    run_batch(v, [0, 1, 2])
    stop(v)
    before = [shown_side(v, page) for page in range(3)]
    shutil.copyfile(build_sides(list(reversed(SIDES)), "reversed.pdf"), path)
    v.reload()
    deadline = time.time() + 30
    while time.time() < deadline and v.disk[0] == V.declined.RELOADING:
        with contextlib.redirect_stdout(io.StringIO()):
            sublime.drain()
        time.sleep(0.02)
    restart(v)
    run_batch(v, [0, 1, 2])
    stop(v)
    after = [shown_side(v, page) for page in range(3)]
    check("bands-5 %s reload: the pages' sides moved (%s -> %s)"
          % (scheme, before, after), before != after)
    landed_again("%s reload of the pages in reverse" % scheme, v)
    v.close()


for scheme in SCHEMES:
    relanding(scheme)
    reloading(scheme)


# ------------------------------------------------- a raster it cannot read

def png_of(rows, filt):
    """An RGB PNG of `rows`, every row's filter byte `filt` (1 is Sub, whose
    stored bytes are each pixel less the one before)."""
    import struct
    import zlib
    raw = b""
    for row in rows:
        line = b"".join(bytes(px) for px in row)
        if filt == 1:
            line = bytes((line[k] - (line[k - 3] if k >= 3 else 0)) & 255
                         for k in range(len(line)))
        raw += bytes([filt]) + line

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", len(rows[0]), len(rows),
                                         8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


class Unreadable:
    """Draws a black page, readable, when inverted, and a white one whose
    rows are filtered (png_paper gives None, as on Poppler) when not."""
    name = "mupdf"
    supports_invert = supports_tint = supports_links = supports_stext = True
    supports_pictures = False
    speed_factor = 1.0
    BLACK = png_of([[(0, 0, 0)] * 8] * 8, 0)
    WHITE = png_of([[(255, 255, 255)] * 8] * 8, 1)

    def render(self, pdf, pages, width, invert=False, page_count=None,
               password=None, max_pixels=R.MAX_RASTER_PIXELS):
        got = R.Rendered()
        for n in pages:
            got[n] = self.BLACK if invert else self.WHITE
        return got


def unreadable_row():
    ident[0] += 1
    v = V.Viewer(FakeView(ident[0], "Mariana"), DOCS["sides"][0], Unreadable())
    v.layout = Layout([Box() for _ in range(3)], chrome=24.0)
    v.layout.set_width(WIDTH)
    v.width = WIDTH
    appear(v, V.INVERT)
    run_batch(v, [0])
    stop(v)
    first = v.papers.get(0)
    appear(v, V.ORIGINAL)
    v.invalidate()
    restart(v)
    run_batch(v, [0])
    stop(v)
    read = R.png_paper(Unreadable.WHITE)
    got = palette_name(bands_of(v, 0))
    check("bands-6 a filtered PNG after a dark one: png_paper None, the "
          "original's PAPER recorded, the light bands",
          first == (0, 0, 0) and read is None and v.papers.get(0) == V.PAPER
          and got == "light",
          "first %r, read %r, recorded %r, %s"
          % (first, read, v.papers.get(0), got))
    v.close()


unreadable_row()

shutil.rmtree(BUILT, True)
mism = [r for r in CASES if r[7] != r[6]]
print("\n%d page cases, %d with the bands of the other side" % (len(CASES), len(mism)))
if INTEROP_DOWN:
    print("NOT RUN (interop down): the 1.28.5 arm")
print("\n%d failed" % len(FAIL) if FAIL else "\nall passed")
sys.exit(1 if FAIL else 0)

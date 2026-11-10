#!/usr/bin/env python3
"""Rebuild pictures.pdf, slow.pdf and deeparr.pdf, Copy > Image's fixtures.

    python3 tests/fixtures/build-picture-fixtures.py

Written by hand, as build-image-fixtures.py writes its two, and for its
reasons: a rebuild is byte-identical (no converter stamps a date here), and
nothing but python3 and mutool is needed. The one input that is not made
here is pictures-alpha.jp2, a 64 x 48 JPX with an alpha channel (its least
alpha 60): nothing in python3 or mutool writes JPEG 2000, so it is committed
as it is.

pictures.pdf holds one case per page, named in PAGE below; the tests read
the page numbers from there, so a page is moved in one place. What each
case is for is said beside it. Every image keeps its samples away from pure
white, so that a render of a page tells an image from the paper.

slow.pdf     three pages; page 2 is three million 0.1 pt rectangles, whose
             display list takes seconds to build (exp3, measured 1.1 to
             3.8 s alone). The scan's real stops are tested on it: killed on
             state, never on a clock (attack-v3 W7).
deeparr.pdf  three pages; page 2's content is an array nested 200,000 deep,
             which mutool refuses with a catchable "exception stack
             overflow" from toDisplayList (exp3): a page the scan reports
             as its own error, between two that scan.
"""

import os
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
JPX = os.path.join(HERE, "pictures-alpha.jp2")

# The cases of pictures.pdf, by page (1-based).
PAGE = {
    "upright": 1,           # one image, upright
    "axis clip": 2,         # an axis-aligned clip cuts it
    "rotate 90": 3,         # the page carries /Rotate 90
    "30 degrees": 4,        # the image turned 30 degrees
    "rotated clip": 5,      # an upright image, a clip turned 30 degrees
    "circle and ellipse": 6,
    "even-odd and lens": 7,  # two circles even-odd; two circles nested
    "off page": 8,          # the image hangs off the left edge
    "mask definition": 9,   # an image inside a soft mask's definition
    "mask then clip": 10,   # a soft-masked group, then an image in a clip (V5)
    "group alpha": 11,      # groups painted at alpha 0.5 and 1 (V2)
    "fading": 12,           # a luminosity fading over a photo (V12)
    "formats": 13,          # SMask, colour key, /Mask, Decode, 1-bit, ...
    "overlap": 14,          # two images, one over the other
    "label": 15,            # a text label on a photo
    "body text": 16,        # TeX-like body text (no space glyphs) on a texture
    "ocr": 17,              # a scan with an invisible text layer
    "ocr footer": 18,       # the same with one visible footer line (V4)
    "alpha-0 text": 19,     # text drawn at fill alpha 0 over a scan (V7)
    "watermark": 20,        # text, then a transparent watermark over it (V7)
    "logo watermark": 21,   # a stencil logo, text, a watermark (W8)
    "twice": 22,            # one image object placed twice
    "tiles": 23,            # one hundred tiling-pattern fills (A1)
    "mrc smask": 24,        # MRC: a full-page foreground with an SMask (W1)
    "mrc mask": 25,         # MRC: the foreground's mask a stencil (W1)
    "mrc strip": 26,        # a strip stencil on a photo (W2)
    "mrc page": 27,         # a page-size stencil over a small photo (W2)
    "donuts": 28,           # three donut clips (W9)
    "letterhead": 29,       # a full-page image under ~4,400 glyphs (W6)
    "vector only": 30,      # paths and text, no image (A4)
    "text clip": 31,        # images seen through text: modes 7 and 5
    "turned 90": 32,        # an image placed turned a quarter turn
    "marked": 33,           # page 1's image under saved marks: a highlight,
                            # a note, a FreeText typed over it and an image
                            # stamp (U1)
}

PAGE_W, PAGE_H = 612, 792


# ------------------------------------------------------------ the PDF file

class Pdf:
    """Objects, streams and pages, written with a real xref (a fixture that
    only works because mutool repaired it tests nothing; see
    build-image-fixtures.py)."""

    def __init__(self):
        self.objs = []
        self.pages = []

    def add(self, body):
        self.objs.append(body)
        return len(self.objs)

    def stream(self, entries, data, deflate=True):
        if deflate:
            data = zlib.compress(data, 9)
            entries += b"/Filter/FlateDecode"
        return self.add(b"<<" + entries + b"/Length %d>>stream\n" % len(data)
                        + data + b"\nendstream")

    def page(self, content, resources=b"<<>>", extra=b""):
        self.pages.append((self.stream(b"", content), resources, extra))

    def save(self, path):
        pages_id = len(self.objs) + len(self.pages) + 1
        kids = [self.add(b"<</Type/Page/Parent %d 0 R/MediaBox[0 0 %d %d]"
                         b"/Resources " % (pages_id, PAGE_W, PAGE_H) + res
                         + b"/Contents %d 0 R" % content + extra + b">>")
                for content, res, extra in self.pages]
        self.add(b"<</Type/Pages/Kids[" + b" ".join(b"%d 0 R" % k for k in kids)
                 + b"]/Count %d>>" % len(kids))
        catalog = self.add(b"<</Type/Catalog/Pages %d 0 R>>" % pages_id)
        out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
        offsets = []
        for number, body in enumerate(self.objs, 1):
            offsets.append(len(out))
            out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
        start = len(out)
        out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(self.objs) + 1)
        out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
        out += (b"trailer\n<</Size %d/Root %d 0 R>>\nstartxref\n%d\n%%%%EOF\n"
                % (len(self.objs) + 1, catalog, start))
        with open(path, "wb") as f:
            f.write(bytes(out))
        return len(out)


def image(pdf, w, h, samples, space=b"/DeviceRGB", bpc=8, extra=b""):
    return pdf.stream(b"/Type/XObject/Subtype/Image/Width %d/Height %d"
                      b"/ColorSpace%s/BitsPerComponent %d" % (w, h, space, bpc)
                      + extra, samples)


def stencil_bits(w, h, painted):
    """An /ImageMask's samples: 0 paints (the default /Decode [0 1])."""
    row = (w + 7) // 8
    out = bytearray()
    for y in range(h):
        line = bytearray(row)
        for x in range(w):
            if not painted(x, y):
                line[x // 8] |= 0x80 >> (x % 8)
        out += line
    return bytes(out)


def stencil(pdf, w, h, painted, extra=b""):
    return pdf.stream(b"/Type/XObject/Subtype/Image/Width %d/Height %d"
                      b"/ImageMask true/BitsPerComponent 1" % (w, h) + extra,
                      stencil_bits(w, h, painted))


def num(value):
    text = ("%.4f" % value).rstrip("0").rstrip(".")
    return (text or "0").encode("ascii")


def cm(a, b, c, d, e, f):
    return b" ".join(num(v) for v in (a, b, c, d, e, f)) + b" cm "


def rect_path(x, y, w, h):
    return b"%s %s %s %s re " % (num(x), num(y), num(w), num(h))


# A circle as four Bezier arcs, the usual kappa; `turn` rotates an ellipse.
KAPPA = 0.5522847498


def ellipse_path(cx, cy, rx, ry, turn=0.0, reverse=False):
    import math
    cos, sin = math.cos(math.radians(turn)), math.sin(math.radians(turn))

    def at(u, v):
        x, y = u * rx, v * ry
        return (cx + x * cos - y * sin, cy + x * sin + y * cos)
    k = KAPPA
    arcs = [((1, k), (k, 1), (0, 1)), ((-k, 1), (-1, k), (-1, 0)),
            ((-1, -k), (-k, -1), (0, -1)), ((k, -1), (1, -k), (1, 0))]
    if reverse:
        arcs = [((1, -k), (k, -1), (0, -1)), ((-k, -1), (-1, -k), (-1, 0)),
                ((-1, k), (-k, 1), (0, 1)), ((k, 1), (1, k), (1, 0))]
    out = b"%s %s m " % tuple(num(v) for v in at(1, 0))
    for arc in arcs:
        for u, v in arc:
            out += b"%s %s " % tuple(num(c) for c in at(u, v))
        out += b"c "
    return out + b"h "


def polygon_path(points):
    out = b"%s %s m " % (num(points[0][0]), num(points[0][1]))
    for x, y in points[1:]:
        out += b"%s %s l " % (num(x), num(y))
    return out + b"h "


def turned_rect(cx, cy, w, h, degrees):
    import math
    cos, sin = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    corners = [(-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)]
    return [(cx + x * cos - y * sin, cy + x * sin + y * cos) for x, y in corners]


def text_lines(x, y, size, leading, lines, render=0, font=b"/F1"):
    out = b"BT %s %s Tf %s TL %d Tr %s %s Td " % (
        font, num(size), num(leading), render, num(x), num(y))
    for line in lines:
        out += b"(" + line + b") Tj T* "
    return out + b"ET "


HELVETICA = b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"


# ------------------------------------------------------------- the images

def photo_samples(w, h):
    """An asymmetric photograph: ramps, and a yellow marker in its top-left
    corner, so a flip or a turn of any copy shows."""
    out = bytearray()
    for y in range(h):
        for x in range(w):
            if x < w // 8 and y < h // 8:
                out += bytes((240, 220, 20))
            else:
                out += bytes((30 + x * 180 // w, 40 + y * 170 // h,
                              120 + ((x * 7 + y * 3) % 40)))
    return bytes(out)


def texture_samples(w, h):
    return bytes(150 + ((x * 5 + y * 11) % 60)
                 for y in range(h) for x in range(w))


def scan_samples(w, h):
    """A page scan: grey paper and darker bars where its text lines are."""
    out = bytearray()
    for y in range(h):
        line = 7 < y < h - 12 and (y - 8) % 5 < 2
        for x in range(w):
            out.append(60 if line and 12 < x < w - 12 and x % 7 < 5 else 225)
    return bytes(out)


LOREM = (b"Lorem ipsum dolor sit amet consectetur adipiscing elit sed do "
         b"eiusmod tempor incididunt ut labore et dolore magna aliqua").split()


def lorem_line(k, words=8):
    return b" ".join(LOREM[(k + i) % len(LOREM)] for i in range(words))


# ---------------------------------------------------------- pictures.pdf

def build_pictures(path):
    pdf = Pdf()
    photo = image(pdf, 64, 48, photo_samples(64, 48))
    texture = image(pdf, 32, 32, texture_samples(32, 32), b"/DeviceGray")
    font = pdf.add(HELVETICA)
    plain = b"<</XObject<</Ph %d 0 R>>/Font<</F1 %d 0 R>>>>" % (photo, font)

    def photo_at(a, b, c, d, e, f):
        return b"q " + cm(a, b, c, d, e, f) + b"/Ph Do Q "

    # 1 upright; 2 an axis-aligned clip
    pdf.page(photo_at(256, 0, 0, 192, 100, 500), plain)
    pdf.page(b"q " + rect_path(150, 520, 120, 100) + b"W n "
             + photo_at(256, 0, 0, 192, 100, 500) + b"Q ", plain)
    # 3 a /Rotate 90 page
    pdf.page(photo_at(256, 0, 0, 192, 100, 500), plain, b"/Rotate 90")
    # 4 turned 30 degrees about its own corner
    import math
    c30, s30 = math.cos(math.radians(30)), math.sin(math.radians(30))
    pdf.page(photo_at(256 * c30, 256 * s30, -192 * s30, 192 * c30, 250, 350),
             plain)
    # 5 an upright image, a clip turned 30 degrees about its centre
    pdf.page(b"q " + polygon_path(turned_rect(228, 596, 180, 110, 30))
             + b"W n " + photo_at(256, 0, 0, 192, 100, 500) + b"Q ", plain)
    # 6 a circle clip, and an ellipse turned 20 degrees
    pdf.page(b"q " + ellipse_path(200, 600, 80, 80) + b"W n "
             + photo_at(200, 0, 0, 200, 100, 500) + b"Q "
             + b"q " + ellipse_path(380, 250, 120, 60, 20) + b"W n "
             + photo_at(280, 0, 0, 180, 240, 160) + b"Q ", plain)
    # 7 two overlapping circles, even-odd (the crescents); and nested (the lens)
    pdf.page(b"q " + ellipse_path(220, 600, 80, 80) + ellipse_path(300, 600, 80, 80)
             + b"W* n " + photo_at(300, 0, 0, 200, 110, 500) + b"Q "
             + b"q " + ellipse_path(220, 250, 80, 80) + b"W n "
             + ellipse_path(300, 250, 80, 80) + b"W n "
             + photo_at(300, 0, 0, 200, 110, 150) + b"Q ", plain)
    # 8 hanging off the left edge
    pdf.page(photo_at(200, 0, 0, 150, -36, 600), plain)
    # 9 an image inside a soft mask's definition, and an ordinary one
    mask_form = pdf.stream(
        b"/Type/XObject/Subtype/Form/BBox[0 0 612 792]"
        b"/Group<</S/Transparency/CS/DeviceGray>>"
        b"/Resources<</XObject<</Ph %d 0 R>>>>" % photo,
        b"0 g 0 0 612 792 re f q 200 0 0 200 100 500 cm /Ph Do Q")
    mask_gs = pdf.add(b"<</Type/ExtGState/SMask<</S/Luminosity/G %d 0 R>>>>"
                      % mask_form)
    pdf.page(b"q /GM gs 0 0 1 rg 100 500 200 200 re f Q "
             + photo_at(200, 0, 0, 150, 300, 200),
             b"<</XObject<</Ph %d 0 R>>/ExtGState<</GM %d 0 R>>>>"
             % (photo, mask_gs))
    # 10 clip A, a soft-masked group inside it, then a 400 pt image in A (V5)
    disc_form = pdf.stream(
        b"/Type/XObject/Subtype/Form/BBox[0 0 612 792]"
        b"/Group<</S/Transparency/CS/DeviceGray>>",
        b"0 g 0 0 612 792 re f 1 g 0 0 50 50 re f")
    disc_gs = pdf.add(b"<</Type/ExtGState/SMask<</S/Luminosity/G %d 0 R>>>>"
                      % disc_form)
    pdf.page(b"q 100 100 200 200 re W n q /GS1 gs 0 0 1 rg 0 0 40 40 re f Q "
             + photo_at(400, 0, 0, 400, 0, 0) + b"Q ",
             b"<</XObject<</Ph %d 0 R>>/ExtGState<</GS1 %d 0 R>>>>"
             % (photo, disc_gs))
    # 11 a transparency group painted at alpha 0.5, the same at 1, and an
    # image painted at alpha 0.5 itself
    group = pdf.stream(b"/Type/XObject/Subtype/Form/BBox[0 0 200 150]"
                       b"/Group<</S/Transparency>>"
                       b"/Resources<</XObject<</Ph %d 0 R>>>>" % photo,
                       b"q 200 0 0 150 0 0 cm /Ph Do Q")
    half = pdf.add(b"<</Type/ExtGState/ca 0.5/CA 0.5>>")
    pdf.page(b"q /Half gs 1 0 0 1 80 520 cm /Gr Do Q "
             b"q 1 0 0 1 330 520 cm /Gr Do Q "
             b"q /Half gs " + cm(200, 0, 0, 150, 80, 200) + b"/Ph Do Q ",
             b"<</XObject<</Ph %d 0 R/Gr %d 0 R>>/ExtGState<</Half %d 0 R>>>>"
             % (photo, group, half))
    # 12 a fading: a luminosity mask, white at the top to black at the bottom
    shading = pdf.add(b"<</ShadingType 2/ColorSpace/DeviceGray"
                      b"/Coords[0 692 0 500]/Function<</FunctionType 2"
                      b"/Domain[0 1]/C0[1]/C1[0]/N 1>>/Extend[true true]>>")
    fade_form = pdf.stream(
        b"/Type/XObject/Subtype/Form/BBox[0 0 612 792]"
        b"/Group<</S/Transparency/CS/DeviceGray>>"
        b"/Resources<</Shading<</Sh %d 0 R>>>>" % shading,
        b"/Sh sh")
    fade_gs = pdf.add(b"<</Type/ExtGState/SMask<</S/Luminosity/G %d 0 R>>>>"
                      % fade_form)
    pdf.page(b"q /Fade gs " + cm(256, 0, 0, 192, 100, 500) + b"/Ph Do Q ",
             b"<</XObject<</Ph %d 0 R>>/ExtGState<</Fade %d 0 R>>>>"
             % (photo, fade_gs))
    # 13 the pixel formats, one 100 pt cell each
    rgb16 = bytes(v for y in range(16) for x in range(16)
                  for v in ((255, 0, 0) if (x + y) % 3 == 0
                            else (20 + x * 12, 60 + y * 10, 90)))
    ramp = image(pdf, 16, 16, bytes(30 + x * 14 for y in range(16)
                                   for x in range(16)), b"/DeviceGray")
    smask = image(pdf, 16, 16, rgb16, extra=b"/SMask %d 0 R" % ramp)
    keyed = image(pdf, 16, 16, rgb16, extra=b"/Mask[250 255 0 5 0 5]")
    mask = stencil(pdf, 16, 16, lambda x, y: (x // 4 + y // 4) % 2 == 0)
    masked = image(pdf, 16, 16, bytes(40 + x * 10 for y in range(16)
                                      for x in range(16)), b"/DeviceGray",
                   extra=b"/Mask %d 0 R" % mask)
    decoded = image(pdf, 16, 16, rgb16, extra=b"/Decode[1 0 1 0 1 0]")
    onebit = image(pdf, 16, 16, bytes((0xAA if y % 2 else 0x55)
                                      for y in range(16) for _ in range(2)),
                   b"/DeviceGray", bpc=1, extra=b"/Decode[0 0.9]")
    indexed = image(pdf, 16, 16, bytes((x // 4) for y in range(16)
                                       for x in range(16)),
                    b"[/Indexed/DeviceRGB 3<1E3C6EC8501EA0A028F0C83C>]")
    cmyk = image(pdf, 16, 16, bytes(v for y in range(16) for x in range(16)
                                    for v in (x * 12, y * 12, 60, 20)),
                 b"/DeviceCMYK")
    with open(JPX, "rb") as f:
        jpx = pdf.stream(b"/Type/XObject/Subtype/Image/Width 64/Height 48"
                         b"/BitsPerComponent 8/SMaskInData 1"
                         b"/Filter/JPXDecode", f.read(), deflate=False)
    cells = [b"/A", b"/B", b"/C", b"/D", b"/E", b"/F", b"/G", b"/J"]
    content = b""
    for k, name in enumerate(cells):
        x, y = 70 + (k % 4) * 125, 560 - (k // 4) * 160
        content += b"q " + cm(100, 0, 0, 100, x, y) + name + b" Do Q "
    pdf.page(content, b"<</XObject<</A %d 0 R/B %d 0 R/C %d 0 R/D %d 0 R"
             b"/E %d 0 R/F %d 0 R/G %d 0 R/J %d 0 R>>>>"
             % (smask, keyed, masked, decoded, onebit, indexed, cmyk, jpx))
    # 14 two images, the second over the first
    pdf.page(photo_at(250, 0, 0, 180, 100, 420)
             + b"q " + cm(250, 0, 0, 180, 250, 320) + b"/Tx Do Q ",
             b"<</XObject<</Ph %d 0 R/Tx %d 0 R>>>>" % (photo, texture))
    # 15 a label on a photo
    pdf.page(photo_at(300, 0, 0, 200, 100, 450)
             + b"0.1 g BT /F1 14 Tf 150 540 Td (the sun) Tj ET ", plain)
    # 16 TeX-like body text on a texture: words set apart by TJ offsets, no
    # space glyph between them, as pdfTeX writes them
    body = b"0.1 g BT /F1 10 Tf 12 TL 90 680 Td "
    for k in range(25):
        words = lorem_line(k).split()
        body += b"[" + b" -333 ".join(b"(" + w + b")" for w in words) + b"] TJ T* "
    pdf.page(b"q " + cm(460, 0, 0, 340, 76, 360) + b"/Tx Do Q " + body + b"ET ",
             b"<</XObject<</Tx %d 0 R>>/Font<</F1 %d 0 R>>>>" % (texture, font))
    # 17-19 a scan, with its text layer invisible (mode 3), plus a visible
    # footer, and drawn at fill alpha 0
    scan = image(pdf, 153, 198, scan_samples(153, 198), b"/DeviceGray")
    zero = pdf.add(b"<</Type/ExtGState/ca 0>>")
    scan_res = (b"<</XObject<</Sc %d 0 R>>/ExtGState<</Z %d 0 R>>"
                b"/Font<</F1 %d 0 R>>>>" % (scan, zero, font))
    scanned = b"q 612 0 0 792 0 0 cm /Sc Do Q "
    ocr = [lorem_line(k, 9) for k in range(38)]
    footer = (b"0.1 g BT /F1 7 Tf 0 Tr 72 30 Td (This content downloaded "
              b"from 192.0.2.1 on Mon, 01 Jan 2024 00:00:00 UTC) Tj ET ")
    pdf.page(scanned + text_lines(50, 740, 11, 19.5, ocr, render=3), scan_res)
    pdf.page(scanned + text_lines(50, 740, 11, 19.5, ocr, render=3) + footer,
             scan_res)
    pdf.page(scanned + b"q /Z gs " + text_lines(50, 740, 11, 19.5, ocr)
             + b"Q ", scan_res)
    # 20 body text, then a transparent watermark over it; 21 the same after a
    # stencil logo (attack-v3's v3.pdf p. 5)
    tint = image(pdf, 64, 64, bytes([90]) * 4096, b"/DeviceGray")
    mark = image(pdf, 64, 64, bytes((200, 0, 0)) * 4096,
                 extra=b"/SMask %d 0 R" % tint)
    logo = stencil(pdf, 64, 64,
                   lambda x, y: (x - 32) ** 2 + (y - 32) ** 2 < 900)
    mark_res = (b"<</XObject<</Wm %d 0 R/Lg %d 0 R>>/Font<</F1 %d 0 R>>>>"
                % (mark, logo, font))
    sentence = [b"Body text under a watermark, drawn before it."] * 10
    watermark = b"q " + cm(300, 0, 0, 150, 90, 470) + b"/Wm Do Q "
    pdf.page(b"0 g " + text_lines(100, 600, 10, 12, sentence) + watermark,
             mark_res)
    pdf.page(b"0 g q " + cm(50, 0, 0, 50, 40, 700) + b"/Lg Do Q "
             + text_lines(100, 600, 10, 12, sentence) + watermark, mark_res)
    # 22 one image object placed twice
    pdf.page(photo_at(200, 0, 0, 150, 100, 500)
             + photo_at(100, 0, 0, 75, 100, 200), plain)
    # 23 one hundred tiling-pattern fills, each cell holding a small image:
    # more than the 64 tile calls after which a JS beginTile handler breaks
    # mutool (attack-mechanism A1)
    small = image(pdf, 4, 4, bytes(range(0, 240, 15)), b"/DeviceGray")
    pattern = pdf.stream(b"/Type/Pattern/PatternType 1/PaintType 1"
                         b"/TilingType 1/BBox[0 0 20 20]/XStep 20/YStep 20"
                         b"/Resources<</XObject<</I %d 0 R>>>>" % small,
                         b"q 10 0 0 10 5 5 cm /I Do Q 0 0 1 rg 0 0 3 3 re f")
    fills = b"/Pattern cs /P0 scn "
    for k in range(100):
        fills += rect_path(50 + (k % 10) * 50, 150 + (k // 10) * 50, 40, 40) \
            + b"f "
    pdf.page(fills, b"<</Pattern<</P0 %d 0 R>>>>" % pattern)
    # 24, 25 MRC as archive-pdf-tools writes it: a low-resolution background
    # (paper and a photo square), then a full-page foreground carrying the
    # text in its SMask, or in a stencil /Mask (attack-v3 W1)
    bw, bh = 128, 165

    def background(x, y):
        u, v = x / bw, y / bh
        if 0.55 <= u <= 0.9 and 0.1 <= v <= 0.4:
            return bytes(((int(u * 900) & 127) + 60, (int(v * 700) & 127) + 50, 90))
        return bytes((240, 236, 225))
    back = image(pdf, bw, bh, b"".join(background(x, y) for y in range(bh)
                                       for x in range(bw)))
    fw, fh = 306, 396

    def text_bar(x, y):
        return x < fw * 0.5 and 20 < y < fh - 20 and (y % 12) < 5 and (x % 9) < 7
    ink = bytes((20, 30, 120)) * (fw * fh)
    alpha = image(pdf, fw, fh, bytes(250 if text_bar(x, y) else 0
                                     for y in range(fh) for x in range(fw)),
                  b"/DeviceGray")
    front1 = image(pdf, fw, fh, ink, extra=b"/SMask %d 0 R" % alpha)
    front_mask = stencil(pdf, fw, fh, text_bar)
    front2 = image(pdf, fw, fh, ink, extra=b"/Mask %d 0 R" % front_mask)
    layered = b"q 612 0 0 792 0 0 cm /Bg Do Q q 612 0 0 792 0 0 cm /Fg Do Q "
    pdf.page(layered, b"<</XObject<</Bg %d 0 R/Fg %d 0 R>>>>" % (back, front1))
    pdf.page(layered, b"<</XObject<</Bg %d 0 R/Fg %d 0 R>>>>" % (back, front2))
    # 26 a small high-resolution stencil on a big photo; 27 a page-size
    # stencil over a small photo (attack-v3 W2)
    strip = stencil(pdf, 600, 100, lambda x, y: 20 < y < 80 and x % 40 < 25)
    pdf.page(photo_at(400, 0, 0, 320, 100, 300)
             + b"0 g q " + cm(300, 0, 0, 50, 150, 430) + b"/St Do Q ",
             b"<</XObject<</Ph %d 0 R/St %d 0 R>>>>" % (photo, strip))
    sheet = stencil(pdf, 612, 792, lambda x, y: 40 < y < 752 and y % 24 < 10
                    and x % 9 < 7 and not (150 < x < 500 and 550 < y < 750))
    pdf.page(photo_at(200, 0, 0, 160, 206, 100)
             + b"0 g q 612 0 0 792 0 0 cm /St Do Q ",
             b"<</XObject<</Ph %d 0 R/St %d 0 R>>>>" % (photo, sheet))
    # 28 donuts: even-odd; non-zero with the inner ring reversed; non-zero
    # with it the same way (the last is a full square)
    def ring(x0, y0, x1, y1, reverse=False):
        points = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        return polygon_path(points[::-1] if reverse else points)

    def donut(dx, dy, op, reverse):
        return (b"q " + ring(100 + dx, 100 + dy, 300 + dx, 300 + dy)
                + ring(150 + dx, 150 + dy, 250 + dx, 250 + dy, reverse) + op
                + b" n " + photo_at(200, 0, 0, 200, 100 + dx, 100 + dy) + b"Q ")
    pdf.page(donut(0, 0, b"W*", False) + donut(0, 300, b"W", True)
             + donut(250, 150, b"W", False), plain)
    # 29 a letterhead: a full-page image under 66 lines of Helvetica,
    # spaces and all (attack-v3's bgtext.pdf)
    paper = image(pdf, 85, 110, bytes(((x * 3) % 200) + 30 for y in range(110)
                                      for x in range(85 * 3)))
    fox = b"The quick brown fox jumps over the lazy dog and keeps running on."
    pdf.page(b"q 612 0 0 792 0 0 cm /Pa Do Q 0 g "
             + text_lines(50, 750, 9, 11, [fox] * 66),
             b"<</XObject<</Pa %d 0 R>>/Font<</F1 %d 0 R>>>>" % (paper, font))
    # 30 vector only: filled and stroked paths, and text, no image
    vector = b"0.2 0.4 0.8 rg 100 500 200 150 re f 1 0 0 RG 2 w 100 300 m " \
             b"400 450 l S " + ellipse_path(450, 600, 60, 40) + b"0 1 0 rg f "
    pdf.page(vector + b"0 g " + text_lines(100, 250, 12, 14,
                                            [lorem_line(k) for k in range(6)]),
             b"<</Font<</F1 %d 0 R>>>>" % font)
    # 31 an image seen through text: clipped by mode 7 (clip), and by mode 5
    # (stroke and clip)
    pdf.page(b"q BT /F1 72 Tf 7 Tr 90 560 Td (CLIP) Tj ET "
             + photo_at(400, 0, 0, 160, 80, 530) + b"Q "
             + b"q 0 G 1 w BT /F1 72 Tf 5 Tr 90 260 Td (CLIP) Tj ET "
             + photo_at(400, 0, 0, 160, 80, 230) + b"Q ", plain)
    # 32 placed turned a quarter turn (its top to the right)
    pdf.page(photo_at(0, -256, 192, 0, 150, 600), plain)
    # 33 page 1 again, with marks saved over its image, each with its own
    # appearance (as a save leaves them): a highlight (multiplied yellow),
    # a sticky note, a FreeText and an image stamp. The first two are
    # PdfPane's own kinds and paint no text and no image; the third paints
    # text on the image; the fourth paints a picture, which is what tells a
    # scan that reads the marks from one that does not -- since the scan
    # walks no text (design v4.1 10.11), the FreeText alone cannot
    multiply = pdf.add(b"<</Type/ExtGState/BM/Multiply>>")
    highlight = pdf.stream(
        b"/Type/XObject/Subtype/Form/BBox[118 618 302 644]"
        b"/Resources<</ExtGState<</M %d 0 R>>>>" % multiply,
        b"/M gs 1 1 0 rg 120 622 180 18 re f")
    note = pdf.stream(b"/Type/XObject/Subtype/Form/BBox[200 570 220 590]",
                      b"1 1 0 rg 200 570 20 20 re f 0 G 1 w "
                      b"203 576 m 217 576 l 203 582 m 217 582 l S")
    typed = pdf.stream(b"/Type/XObject/Subtype/Form/BBox[120 520 330 545]"
                       b"/Resources<</Font<</F1 %d 0 R>>>>" % font,
                       b"BT /F1 12 Tf 0 g 124 528 Td (typed over the photo) "
                       b"Tj ET")
    stamp = pdf.stream(b"/Type/XObject/Subtype/Form/BBox[250 600 314 648]"
                       b"/Resources<</XObject<</Ph %d 0 R>>>>" % photo,
                       b"q 64 0 0 48 250 600 cm /Ph Do Q")
    marks = [
        pdf.add(b"<</Type/Annot/Subtype/Highlight/Rect[118 618 302 644]"
                b"/QuadPoints[120 640 300 640 120 622 300 622]/C[1 1 0]/F 4"
                b"/AP<</N %d 0 R>>>>" % highlight),
        pdf.add(b"<</Type/Annot/Subtype/Text/Rect[200 570 220 590]"
                b"/Contents(a note on the photo)/C[1 1 0]/F 28/Name/Note"
                b"/AP<</N %d 0 R>>>>" % note),
        pdf.add(b"<</Type/Annot/Subtype/FreeText/Rect[120 520 330 545]"
                b"/Contents(typed over the photo)/DA(/Helv 12 Tf 0 g)/F 4"
                b"/AP<</N %d 0 R>>>>" % typed),
        pdf.add(b"<</Type/Annot/Subtype/Stamp/Rect[250 600 314 648]/F 4"
                b"/AP<</N %d 0 R>>>>" % stamp)]
    pdf.page(photo_at(256, 0, 0, 192, 100, 500), plain,
             b"/Annots[" + b" ".join(b"%d 0 R" % m for m in marks) + b"]")
    return pdf.save(path)


# -------------------------------------------------------- the stop pages

def build_slow(path):
    pdf = Pdf()
    pdf.page(b"0 0 1 rg 10 10 50 50 re f")
    pdf.page(b"0 0 0 rg\n" + b"1 1 0.1 0.1 re f\n" * 3000000)
    pdf.page(b"1 0 0 rg 10 10 50 50 re f")
    return pdf.save(path)


def build_deeparr(path):
    pdf = Pdf()
    pdf.page(b"0 0 1 rg 10 10 50 50 re f")
    pdf.page(b"[" * 200000 + b"]" * 200000 + b" pop 0 0 10 10 re f")
    pdf.page(b"1 0 0 rg 10 10 50 50 re f")
    return pdf.save(path)


BUILDS = (("pictures.pdf", build_pictures), ("slow.pdf", build_slow),
          ("deeparr.pdf", build_deeparr))


def build_all(folder):
    """Every fixture into `folder`; {name: size}."""
    return {name: build(os.path.join(folder, name)) for name, build in BUILDS}


if __name__ == "__main__":
    folder = sys.argv[1] if len(sys.argv) > 1 else HERE
    for name, size in sorted(build_all(folder).items()):
        print("%s  %d bytes" % (name, size))

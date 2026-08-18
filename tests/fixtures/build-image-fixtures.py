#!/usr/bin/env python3
"""Rebuild scanned.pdf and photograph.pdf, the two fixtures with no font.

    python3 tests/fixtures/build-image-fixtures.py

Both are written out by hand rather than by a converter. Three converters
were tried on the same image, and every one of them does produce a PDF with
no font in it -- the reasons are the other two. A rebuild has to be
byte-identical, and pdflatex and ImageMagick both stamp a /CreationDate, so
theirs never is; and these files ship in the repository, where the same
single page came out at 96 KB from pdflatex, 104 KB from ImageMagick and
577 KB from `mutool convert`, against 54 KB for both pages of
photograph.pdf below. This script needs python3 and mutool and nothing else,
and rerunning it leaves both files unchanged.

scanned.pdf     Two pages of inherited-box.pdf rasterised at 60 dpi and drawn
                back as full-page DeviceGray images -- a scan. Readable, and
                completely opaque to a text extractor, which is the "this PDF
                has no text layer (probably scanned)" path in viewer.py.

photograph.pdf  Two exposures of one continuous-tone scene, full bleed, no
                paper anywhere. Page 1 is dusk and page 2 is the same frame
                lifted. Neither has the light or dark landslide that
                renderer.py's dark-mode polarity rule looks for, and the two
                land on opposite sides of its threshold -- see the histograms
                this script prints, and TestPhotographicPolarity.

No grain is added, which is the one thing about these that looks like an
oversight. It was tried: +-1 of 8-bit noise takes photograph.pdf from
55,538 bytes to 96,681, and +-7 to 137,342. Nothing the tests measure moved
for it -- both pages keep their modal band (5 and 10, 4 and 10 at +-7),
their modal share to within 2 points, and their polarity -- because the
rule reads a sparse grid of a rescaled pixmap and the tonal spread that
matters comes from the ramps. 80 KB for a texture no measurement can see is
not a trade this repository makes.
"""

import os
import re
import subprocess
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))


# ------------------------------------------------------------- the PDF file

def write_pdf(path, pages):
    """`pages` is [(w_pt, h_pt, image dict extras, samples)] -> a PDF.

    Objects are 1 = catalog, 2 = pages, then three per page. Written with a
    real xref because mutool repairs a broken one silently (that is what
    truncated.pdf is for), and a fixture that only works because it was
    repaired is not testing what it says it is.
    """
    objs = {}
    kids = []
    for i, (w_pt, h_pt, extras, samples) in enumerate(pages):
        page_id = 3 + 3 * i
        content_id, image_id = page_id + 1, page_id + 2
        kids.append(page_id)
        # /Resources carries an /XObject and nothing else. The absence of a
        # /Font key is the property both fixtures exist to have, and
        # test_pdftext.py asserts it against the bytes of the file.
        objs[page_id] = (
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 %s %s]"
            b"/Resources<</XObject<</Im0 %d 0 R>>>>/Contents %d 0 R>>"
            % (_num(w_pt), _num(h_pt), image_id, content_id))
        objs[content_id] = _stream(
            b"", b"q %s 0 0 %s 0 0 cm /Im0 Do Q\n" % (_num(w_pt), _num(h_pt)))
        objs[image_id] = _stream(extras, samples)

    objs[1] = b"<</Type/Catalog/Pages 2 0 R>>"
    objs[2] = (b"<</Type/Pages/Count %d/Kids[%s]>>"
               % (len(kids), b" ".join(b"%d 0 R" % k for k in kids)))

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = {}
    for num in sorted(objs):
        offsets[num] = len(out)
        out += b"%d 0 obj\n" % num + objs[num] + b"\nendobj\n"
    start = len(out)
    high = max(objs) + 1
    out += b"xref\n0 %d\n0000000000 65535 f \n" % high
    for num in range(1, high):
        out += b"%010d 00000 n \n" % offsets[num]
    out += (b"trailer\n<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n"
            % (high, start))
    with open(path, "wb") as f:
        f.write(bytes(out))
    return len(out)


def _num(value):
    text = ("%.4f" % value).rstrip("0").rstrip(".")
    return (text or "0").encode("ascii")


def _stream(extras, data):
    body = zlib.compress(data, 9)
    return (b"<<" + extras + b"/Filter/FlateDecode/Length %d>>\nstream\n"
            % len(body)) + body + b"\nendstream"


def _image_dict(w, h, space):
    return (b"/Type/XObject/Subtype/Image/Width %d/Height %d"
            b"/ColorSpace/%s/BitsPerComponent 8" % (w, h, space))


# ----------------------------------------------------------------- the scan

def build_scanned(path):
    pages = []
    for page in (1, 2):
        # 496 px across A4 is 60 dpi -- still readable, and a quarter of the
        # bytes of 120 dpi. Every fixture ships in the repository, so its
        # resolution is a size argument as much as a fidelity one.
        w, h, gray = _render_pgm(os.path.join(HERE, "inherited-box.pdf"),
                                 page, 496)
        pages.append((595.0, 842.0, _image_dict(w, h, b"DeviceGray"), gray))
    return write_pdf(path, pages)


def _render_pgm(pdf, page, width):
    out = subprocess.check_output(
        ["mutool", "draw", "-o", "-", "-F", "pgm", "-w", str(width),
         pdf, str(page)], stderr=subprocess.DEVNULL)
    m = re.match(rb"P5\s+(\d+)\s+(\d+)\s+(\d+)\s", out)
    return int(m.group(1)), int(m.group(2)), out[m.end():]


# ----------------------------------------------------------- the photograph

W, H = 256, 192                 # drawn 1 px per pt, so the page is 256x192


def build_photograph(path):
    """One scene at two exposures, full bleed.

    Synthetic rather than a real photograph because the repository would
    otherwise have to carry someone's licence, and because the property under
    test is the shape of the luminance histogram -- easier to aim at than to
    find. `lift` is a highlight-lifting curve, the flat end of a print.
    """
    pages = []
    for lift in (1.0, 0.45):
        rows = _scene(lift)
        pages.append((float(W), float(H), _image_dict(W, H, b"DeviceRGB"),
                      rows))
    size = write_pdf(path, pages)
    for i, (_w, _h, _extras, rows) in enumerate(pages):
        _report_histogram(i + 1, rows)
    return size


def _scene(lift):
    rows = bytearray()
    for y in range(H):
        v = y / (H - 1.0)
        for x in range(W):
            u = x / (W - 1.0)
            if v < 0.52:                        # sky: deep at the top, hazy
                t = v / 0.52                    # at the horizon
                r, g, b = 26 + 150 * t, 48 + 156 * t, 96 + 140 * t
                d = ((u - 0.72) ** 2 + (t - 0.30) ** 2) ** 0.5
                if d < 0.16:                    # the sun
                    r, g, b = 252, 246, 214
                elif d < 0.34:                  # and its glow
                    k = (0.34 - d) / 0.18
                    r, g, b = r + 90 * k, g + 78 * k, b + 40 * k
            elif v < 0.66:                      # ridge against pale haze
                t = (v - 0.52) / 0.14
                if t < 0.35 + 0.30 * _wave(u, 3.0):
                    r, g, b = 168 + 24 * u, 176 + 18 * u, 178
                else:
                    r, g, b = 96 - 30 * t, 108 - 28 * t, 104 - 24 * t
            else:                               # ploughed foreground
                t = (v - 0.66) / 0.34
                k = _wave(u * 2.0 + t, 5.0)
                r = 62 - 34 * t + 40 * k
                g = 70 - 38 * t + 44 * k
                b = 44 - 26 * t + 30 * k
            if lift != 1.0:
                r, g, b = (255 - (255 - r) * lift, 255 - (255 - g) * lift,
                           255 - (255 - b) * lift)
            rows += bytes((_clamp(r), _clamp(g), _clamp(b)))
    return bytes(rows)


def _wave(u, freq):
    """A band-limited wiggle in [0,1]. No `random` and no `math`: the file
    has to come out byte-identical wherever it is rebuilt."""
    total = 0.0
    for k, amp in ((1.0, 0.5), (2.3, 0.3), (5.1, 0.2)):
        p = (u * freq * k) % 1.0
        total += amp * (1.0 - abs(2.0 * p - 1.0))
    return total


def _clamp(v):
    return 0 if v < 0 else (255 if v > 255 else int(v))


def _report_histogram(page, rows):
    """The claim about the histograms, produced rather than asserted."""
    hist = [0] * 16
    for i in range(1, len(rows), 3):
        hist[rows[i] // 16] += 1        # green: the channel the rule reads
    total = sum(hist)
    modal = max(range(16), key=lambda k: hist[k])
    print("  page %d: modal band %d of 15, holding %.0f%% of the pixels"
          % (page, modal, 100.0 * hist[modal] / total))
    print("    " + " ".join("%d:%.0f%%" % (k, 100.0 * n / total)
                            for k, n in enumerate(hist) if n * 200 > total))


if __name__ == "__main__":
    for name, build in (("scanned.pdf", build_scanned),
                        ("photograph.pdf", build_photograph)):
        print("%s  %d bytes" % (name, build(os.path.join(HERE, name))))

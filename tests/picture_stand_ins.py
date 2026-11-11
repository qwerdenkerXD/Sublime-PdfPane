"""Copy > Image's stand-ins, made at test time (design v4.1 10.6, rows 1.5 and
1.6): documents too large to commit, or shaped to one rule of the scan's job
loop -- the placement guard, the layer test's keys, the JPX reopen and its
count, the slice. Each is written into a folder the caller owns, with the
picture builder's Pdf (a real xref).

The JPX stand-ins need Pillow with JPEG 2000 (mutool decodes JPX but cannot
write it): `jpx_encoder()` says whether it is there, and their rows skip
without it. One encode serves every page of a book: each page gets its own
image OBJECT, which is what MuPDF's store keeps decoded, so the memory a book
costs is the one it would cost with distinct pictures.

Where a generator is the attack's, it says which (copy-image/attack-*).
"""

import io
import os
import re
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "core"))

from test_pictures import BUILDER       # noqa: E402

Pdf = BUILDER.Pdf

#: A 300 dpi letter page, the JPX book's (mkjpxn.py 2550 3300).
SCAN_W, SCAN_H = 2550, 3300

#: The build's scan script at 5bea892, byte for byte (the attacks' build.js):
#: the reference the rows that say "as the build's" compare with.
BUILD_JS = os.path.join(HERE, "fixtures", "scan-build-5bea892.js")


def setting(script, **values):
    """The scan script with `var NAME = ...;` set to each value, once each:
    the job loop's knobs (SLICE_MS, HELD_MAX, PLACEMENTS_MAX, REOPEN,
    TRACE, LAZY), which the tests set as the rows say."""
    for name, value in values.items():
        pattern = r"var %s = [^;]*;" % name
        assert len(re.findall(pattern, script)) == 1, name
        script = re.sub(pattern, "var %s = %s;" % (name, value), script)
    return script


def unsliced(script):
    """The script with no slice: a row about something else must not see a
    job end at 3 s on a loaded machine."""
    return setting(script, SLICE_MS="1e15")


def scan_all(backend, pdf, pages, **kwargs):
    """{page: state} for every page, asked again from the first page a job
    yielded at, as the viewer asks: a slice is not a stop."""
    states, todo = {}, list(pages)
    while todo:
        found = backend.pictures(pdf, todo, **kwargs)
        assert isinstance(found, dict) and found, found
        states.update(found)
        todo = [page for page in todo if page not in found]
    return states


def build_js():
    with open(BUILD_JS, encoding="utf-8") as f:
        return f.read()


def without_runs(text):
    """A job file of the build's with its R lines (10.11's text runs) gone."""
    return "".join(line for line in text.splitlines(True)
                   if not line.startswith("R "))


def small_rgb(pdf, extra=b""):
    data = bytes(v for y in range(8) for x in range(8)
                 for v in (x * 30 % 256, y * 30 % 256, 128))
    return BUILDER.image(pdf, 8, 8, data, extra=extra)


def small_masked(pdf):
    """An 8 x 8 RGB icon with an 8 x 8 SMask, as every writer embeds a PNG
    with alpha (attack v4's mkmasked.py)."""
    mask = BUILDER.image(pdf, 8, 8, bytes(range(0, 256, 4)), b"/DeviceGray")
    return small_rgb(pdf, b"/SMask %d 0 R" % mask)


def save(pdf, folder, name):
    path = os.path.join(folder, name)
    pdf.save(path)
    return path


# ------------------------------------------------------ the placement guard

def placements(folder, count=100000, full_page=False, masked=False):
    """Row 1.5: page 1 draws one 8 x 8 image `count` times, each at its own
    place (T1's mkmany.py), or each over the whole page (e11's) -- with an
    SMask when `masked`, as J10's mkfullpage.py made it; page 2 draws it
    once. T1's page is past the guard; page 2 must still answer."""
    pdf = Pdf()
    im = small_masked(pdf) if masked else small_rgb(pdf)
    if full_page:
        ops = b"q 572 0 0 752 20 20 cm /Im Do Q\n" * count
    else:
        ops = b"".join(b"q 1 0 0 1 %d %d cm /Im Do Q\n"
                       % (20 + (i % 570), 20 + (i // 570) % 750)
                       for i in range(count))
    resources = b"<</XObject<</Im %d 0 R>>>>" % im
    pdf.page(ops, resources)
    pdf.page(b"q 200 0 0 150 100 500 cm /Im Do Q", resources)
    return save(pdf, folder, "placements-%d%s%s.pdf"
                % (count, "-full" if full_page else "",
                   "-masked" if masked else ""))


# ----------------------------------------------------------- the layer test

def masked_icons(folder, count):
    """Row 1.6: one page of `count` masked 8 x 8 icons, 6 pt each, each at
    its own place (attack v4's mkmasked.py N 1)."""
    pdf = Pdf()
    icon = small_masked(pdf)
    ops = b"".join(b"q 6 0 0 6 %d %d cm /Im Do Q\n"
                   % (20 + (i % 95) * 6, 20 + ((i // 95) % 125) * 6)
                   for i in range(count))
    pdf.page(ops, b"<</XObject<</Im %d 0 R>>>>" % icon)
    return save(pdf, folder, "icons-%d.pdf" % count)


def layer_pages(folder):
    """Row 1.6: attack v5's three layer pages (pdf/layer/p1-p3.txt): a
    0.4 pt rule drawn before a masked picture on its bottom edge, the same on
    its top edge, and a near-duplicate of the masked picture over itself."""
    pdf = Pdf()
    rule = BUILDER.image(pdf, 4, 4, bytes([90, 90, 90]) * 16)
    pic = small_masked(pdf)
    resources = b"<</XObject<</Rule %d 0 R/Pic %d 0 R>>>>" % (rule, pic)
    pdf.page(b"q 200 0 0 0.4 100 100 cm /Rule Do Q "
             b"q 200 0 0 100 100 100 cm /Pic Do Q", resources)
    pdf.page(b"q 200 0 0 0.4 100 199.7 cm /Rule Do Q "
             b"q 200 0 0 100 100 100 cm /Pic Do Q", resources)
    pdf.page(b"q 200 0 0 100 100 100 cm /Pic Do Q "
             b"q 200 0 0 100 100.3 100.2 cm /Pic Do Q", resources)
    return save(pdf, folder, "layers.pdf")


# ------------------------------------------------------------- the reopen

def jpx_encoder():
    """Pillow's JPEG 2000 writer, or None."""
    try:
        from PIL import Image, features
    except ImportError:
        return None
    return Image if features.check("jpg_2000") else None


_ENCODED = {}


def jp2(width, height, mode="RGB"):
    """One JPX of a turned gradient (mkjpxn.py's picture), encoded once per
    size and mode."""
    key = (width, height, mode)
    if key not in _ENCODED:
        Image = jpx_encoder()
        picture = Image.linear_gradient("L").rotate(37).resize(
            (width, height))
        if mode == "RGB":
            picture = picture.convert("RGB")
        out = io.BytesIO()
        picture.save(out, "JPEG2000", quality_mode="rates",
                     quality_layers=[40])
        _ENCODED[key] = out.getvalue()
    return _ENCODED[key]


def jpx_object(pdf, width=SCAN_W, height=SCAN_H, mode="RGB"):
    space = b"/DeviceRGB" if mode == "RGB" else b"/DeviceGray"
    return pdf.stream(b"/Type/XObject/Subtype/Image/Width %d/Height %d"
                      b"/ColorSpace%s/BitsPerComponent 8/Filter/JPXDecode"
                      % (width, height, space), jp2(width, height, mode),
                      deflate=False)


def jpx_book(folder, pages=16, road="xobject"):
    """Rows 1.6 and 3.22, 3.28, 3.30: `pages` pages, each its own 2550 x 3300
    JPX (mkjpxn.py 2550 3300 N), reached by one road (attack v6's mkfix.py
    jpxbooks): "xobject" a page XObject (the stand-in), "pattern" a tiling
    pattern's resources, "group" an ExtGState soft mask's group, "smask" a
    small Flate image whose own /SMask is the JPX."""
    pdf = Pdf()
    for _ in range(pages):
        if road == "smask":
            big = jpx_object(pdf, mode="L")
            im = small_rgb(pdf, b"/SMask %d 0 R" % big)
            pdf.page(b"q 512 0 0 692 50 50 cm /Im Do Q",
                     b"<</XObject<</Im %d 0 R>>>>" % im)
            continue
        big = jpx_object(pdf)
        if road == "xobject":
            pdf.page(b"q 512 0 0 692 50 50 cm /Im Do Q",
                     b"<</XObject<</Im %d 0 R>>>>" % big)
        elif road == "pattern":
            pattern = pdf.stream(
                b"/Type/Pattern/PatternType 1/PaintType 1/TilingType 1"
                b"/BBox[0 0 512 692]/XStep 512/YStep 692"
                b"/Resources<</XObject<</Im %d 0 R>>>>" % big,
                b"q 512 0 0 692 0 0 cm /Im Do Q")
            pdf.page(b"/Pattern cs /P0 scn 50 50 512 692 re f",
                     b"<</Pattern<</P0 %d 0 R>>>>" % pattern)
        elif road == "group":
            group = pdf.stream(
                b"/Type/XObject/Subtype/Form/BBox[0 0 612 792]"
                b"/Group<</S/Transparency/CS/DeviceRGB>>"
                b"/Resources<</XObject<</Im %d 0 R>>>>" % big,
                b"q 512 0 0 692 50 50 cm /Im Do Q")
            state = pdf.add(b"<</Type/ExtGState/SMask<</Type/Mask"
                            b"/S/Luminosity/G %d 0 R>>>>" % group)
            pdf.page(b"q /GS gs 0.2 0.4 0.6 rg 50 50 512 692 re f Q",
                     b"<</ExtGState<</GS %d 0 R>>>>" % state)
        else:
            raise ValueError(road)
    return save(pdf, folder, "jpx-%s-%d.pdf" % (road, pages))


def one_jpx_everywhere(folder, pages=16):
    """Row 1.6: one 2550 x 3300 JPX object drawn on every page. It is
    decoded once per open, so it is counted once per open (`seen`)."""
    pdf = Pdf()
    big = jpx_object(pdf)
    for _ in range(pages):
        pdf.page(b"q 512 0 0 692 50 50 cm /Im Do Q",
                 b"<</XObject<</Im %d 0 R>>>>" % big)
    return save(pdf, folder, "jpx-shared.pdf")


_JPEG_JS = r"""
var pix = new Pixmap(ColorSpace.DeviceRGB, [0, 0, %d, %d], false);
pix.clear(200);
pix.saveAsJPEG(scriptArgs[0], 60);
"""


def jpeg(folder, backend, width=SCAN_W, height=SCAN_H):
    """A baseline JPEG of a 300 dpi page, written by mutool."""
    path = os.path.join(folder, "scan-%dx%d.jpg" % (width, height))
    if not os.path.exists(path):
        backend._run_js(_JPEG_JS % (width, height), None,
                        [backend.path(path)])
    with open(path, "rb") as f:
        return f.read()


def jpeg_object(pdf, data, width=SCAN_W, height=SCAN_H):
    return pdf.stream(b"/Type/XObject/Subtype/Image/Width %d/Height %d"
                      b"/ColorSpace/DeviceRGB/BitsPerComponent 8"
                      b"/Filter/DCTDecode" % (width, height), data,
                      deflate=False)


def jpeg_book(folder, backend, pages=16):
    """Row 1.6: `pages` pages, each its own 2550 x 3300 JPEG object (the
    shape of a JPEG-scanned book, mkdctn.py). DCT is not decoded by the
    scan's device, so it costs no reopen."""
    data = jpeg(folder, backend)
    pdf = Pdf()
    for _ in range(pages):
        im = jpeg_object(pdf, data)
        pdf.page(b"q 512 0 0 692 50 50 cm /Im Do Q",
                 b"<</XObject<</Im %d 0 R>>>>" % im)
    return save(pdf, folder, "jpeg-book.pdf")


BODY = (b"BT /F1 11 Tf %d %d Td (The quick brown fox jumps over the lazy "
        b"dog, again and again.) Tj ET\n")


def body_lines(top, bottom, left=72, step=14):
    return b"".join(BODY % (left, y) for y in range(top, bottom, -step))


def header_pages(folder, pages=20):
    """Row 1.6: a picture in the top band (a thesis's logo) and body text
    below, in a base-14 font; no JPX, so no reopen."""
    pdf = Pdf()
    im = small_rgb(pdf)
    font = pdf.add(BUILDER.HELVETICA)
    resources = b"<</XObject<</Im %d 0 R>>/Font<</F1 %d 0 R>>>>" % (im, font)
    for _ in range(pages):
        pdf.page(b"q 400 0 0 60 100 690 cm /Im Do Q\n"
                 + body_lines(640, 100), resources)
    return save(pdf, folder, "header-pages.pdf")


def shared_forms(folder, forms=4, pages=4):
    """Row 1.6: attack v6's shared-N.pdf. One resource dictionary shared by
    every page and every form; it names N forms (each drawing a small Flate
    image) and the image, and each page draws the first form. Without forms
    in `seen` the count walks it ~437,000 times a page at N = 4."""
    pdf = Pdf()
    shared = len(pdf.objs) + 1
    pdf.add(b"")                        # reserved: the shared dictionary
    im = small_rgb(pdf)
    names = [pdf.stream(b"/Type/XObject/Subtype/Form/BBox[0 0 1 1]"
                        b"/Resources %d 0 R" % shared,
                        b"q 1 0 0 1 0 0 cm /Im Do Q") for _ in range(forms)]
    font = pdf.add(BUILDER.HELVETICA)
    pdf.objs[shared - 1] = (
        b"<</XObject<</Im %d 0 R " % im
        + b" ".join(b"/F%d %d 0 R" % (k, f) for k, f in enumerate(names))
        + b">>/Font<</F1 %d 0 R>>>>" % font)
    for _ in range(pages):
        pdf.page(b"q 100 0 0 100 100 600 cm /F0 Do Q\n"
                 + body_lines(560, 100), b"%d 0 R" % shared)
    return save(pdf, folder, "shared-%d.pdf" % forms)


# ------------------------------------------------------ the scan stand-ins

def scan_stand_in(folder, backend, visible, pages=4):
    """Row 1.6 (10.11's rows): `pages` pages, each a full-page 2550 x 3300
    JPEG scan with ~4,300 glyphs of text over it -- invisible (`3 Tr`, an
    OCR layer) or visible: the two must give the scan the same records."""
    data = jpeg(folder, backend)
    pdf = Pdf()
    font = pdf.add(BUILDER.HELVETICA)
    mode = b"0 Tr " if visible else b"3 Tr "
    for _ in range(pages):
        im = jpeg_object(pdf, data)
        lines = b"".join(
            b"BT " + mode + b"/F1 9 Tf 36 %d Td (%s) Tj ET\n"
            % (y, b"word " * 14) for y in range(760, 30, -12))
        pdf.page(b"q 612 0 0 792 0 0 cm /Im Do Q\n" + lines,
                 b"<</XObject<</Im %d 0 R>>/Font<</F1 %d 0 R>>>>"
                 % (im, font))
    return save(pdf, folder, "scan-%s.pdf"
                % ("visible" if visible else "ocr"))


# -------------------------------------------------------------- measuring

def peak(argv, timeout=600):
    """(VmPeak in bytes, stdout, stderr, rc) of a fresh child: its
    /proc/<pid>/status read every 2 ms until it exits (attack v7's peak.py;
    VmPeak only grows, so the last read is the peak less <= 2 ms)."""
    p = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out, err = [], []
    readers = [threading.Thread(target=lambda f=f, sink=sink: sink.append(
        f.read()), daemon=True) for f, sink in ((p.stdout, out),
                                                (p.stderr, err))]
    for reader in readers:
        reader.start()
    best, end = 0, time.monotonic() + timeout
    while p.poll() is None:
        if time.monotonic() > end:
            p.kill()
            break
        try:
            with open("/proc/%d/status" % p.pid) as f:
                for line in f:
                    if line.startswith("VmPeak:"):
                        best = max(best, int(line.split()[1]) * 1024)
        except OSError:
            pass
        time.sleep(0.002)
    p.wait()
    for reader in readers:
        reader.join(10)
    p.stdout.close()
    p.stderr.close()
    return (best, b"".join(out).decode("utf-8", "replace"),
            b"".join(err).decode("utf-8", "replace"), p.returncode)


def index_peak(backend, pdf, pages):
    """VmPeak of the index's own run on `pages` (MuPdfBackend.stext's
    `mutool draw -F stext.json`)."""
    spec = ",".join(str(p) for p in pages)
    return peak(backend.argv("mutool", "draw", "-o", "-", "-F", "stext.json",
                             backend.path(pdf), spec))[0]


def scan_peak(backend, script, pdf, pages, folder, password=""):
    """peak() of one scan job run as MuPdfBackend._run_js runs it, the
    script `script`, its record file into `folder`; and the file's text."""
    js = os.path.join(folder, "job-script.js")
    with open(js, "w", encoding="utf-8") as f:
        f.write(script)
    record = os.path.join(folder, "job.rec")
    if os.path.exists(record):
        os.remove(record)
    found = peak(backend.argv("mutool", "run", backend.path(js),
                              backend.path(pdf), password,
                              backend.path(folder),
                              *[str(p) for p in pages]))
    text = None
    if os.path.exists(record):
        with open(record, encoding="utf-8", newline="") as f:
            text = f.read()
    return found + (text,)

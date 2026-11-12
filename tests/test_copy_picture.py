"""Copy > Image's paint with the real mutool: renderer._COPY_JS and
MuPdfBackend.copy_picture (design v4 S7, rows 7.1-7.12; v4.1 2.3 and 10.11).

Every truth here is the fixture's own: build-picture-fixtures.py's
photo_samples() makes the photograph's pixels and says where each page puts
it, and the scan's own records are what each copy is asked for, as the job
will ask (the scan and the copy agree on z, W8). Where the truth is how the
page SHOWS a picture, it is computed from the placement's matrix here,
never read off the copy.
"""

import os
import shutil
import struct
import sys
import tempfile
import unittest
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "core"))

import pictures
import renderer
from test_pictures import PAGE, PICTURES, BUILDER
from test_renderer import MUPDF, needs_mupdf

PHOTO_W, PHOTO_H = 64, 48
PHOTO = BUILDER.photo_samples(PHOTO_W, PHOTO_H)
YELLOW = (240, 220, 20)                 # the photo's top-left marker


def photo_rows():
    stride = PHOTO_W * 3
    return [PHOTO[y * stride:(y + 1) * stride] for y in range(PHOTO_H)]


def decode_png(raw):
    """(width, height, channels, rows): an 8-bit PNG, RGB or RGBA, every
    filter type -- MuPDF's writer uses filter 0, an encoder choice."""
    assert raw[:8] == b"\x89PNG\r\n\x1a\n"
    pos, idat, head = 8, b"", None
    while pos < len(raw):
        length = struct.unpack(">I", raw[pos:pos + 4])[0]
        tag, body = raw[pos + 4:pos + 8], raw[pos + 8:pos + 8 + length]
        if tag == b"IHDR":
            head = struct.unpack(">IIBB", body[:10])
        elif tag == b"IDAT":
            idat += body
        pos += 12 + length
    width, height, depth, kind = head
    assert depth == 8, depth
    channels = {2: 3, 6: 4}[kind]
    flat, stride = zlib.decompress(idat), width * channels
    rows, previous, at = [], bytearray(stride), 0
    for _y in range(height):
        kind_of_row, line = flat[at], bytearray(flat[at + 1:at + 1 + stride])
        at += 1 + stride
        for x in range(stride):
            a = line[x - channels] if x >= channels else 0
            b = previous[x]
            c = previous[x - channels] if x >= channels else 0
            if kind_of_row == 1:
                line[x] = (line[x] + a) & 0xFF
            elif kind_of_row == 2:
                line[x] = (line[x] + b) & 0xFF
            elif kind_of_row == 3:
                line[x] = (line[x] + (a + b) // 2) & 0xFF
            elif kind_of_row == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[x] = (line[x] + (a if pa <= pb and pa <= pc else
                                      b if pb <= pc else c)) & 0xFF
        rows.append(bytes(line))
        previous = line
    return width, height, channels, rows


def read_pam(path):
    """(width, height, depth, rows) of a PAM."""
    with open(path, "rb") as f:
        data = f.read()
    head, body = data.split(b"ENDHDR\n", 1)
    fields = dict(line.split(b" ", 1) for line in head.split(b"\n")[1:]
                  if b" " in line)
    width, height = int(fields[b"WIDTH"]), int(fields[b"HEIGHT"])
    depth = int(fields[b"DEPTH"])
    stride = width * depth
    return width, height, depth, [body[y * stride:(y + 1) * stride]
                                  for y in range(height)]


def rgb_of(rows):
    return [bytes(v for i, v in enumerate(row) if i % 4 != 3) for row in rows]


def alpha_of(rows):
    return [row[3::4] for row in rows]


def as_shown(matrix, w=PHOTO_W, h=PHOTO_H, samples=PHOTO):
    """The photograph as the page shows it under an axis-aligned `matrix`
    (a quarter turn or none): each source pixel's centre placed by the
    matrix, the rows read top-down and the columns left to right."""
    a, b, c, d, e, f = matrix
    where = {}
    for j in range(h):
        for i in range(w):
            u, v = (i + 0.5) / w, (j + 0.5) / h
            where[(round(a * u + c * v + e, 3), round(b * u + d * v + f, 3))] \
                = samples[(j * w + i) * 3:(j * w + i) * 3 + 3]
    xs = sorted({x for x, _ in where})
    ys = sorted({y for _, y in where})
    return [b"".join(where[(x, y)] for x in xs) for y in ys]


_STATES = {}


def scanned(page):
    """The real scan's state of a page of pictures.pdf, once per run."""
    if page not in _STATES:
        _STATES[page] = MUPDF.pictures(PICTURES, [page])[page]
    return _STATES[page]


def placement(page, z=None):
    placements = scanned(page).placements
    return placements[0] if z is None else next(p for p in placements
                                                if p.z == z)


class Copy:
    """One copy_picture of a placement, read back and released."""

    def __init__(self, page, z=None, pdf=PICTURES, **kwargs):
        self.placement = placement(page, z)
        copied = MUPDF.copy_picture(pdf, page, self.placement, **kwargs)
        try:
            with open(copied.png, "rb") as f:
                self.width, self.height, self.channels, self.rows = \
                    decode_png(f.read())
            self.pam = read_pam(copied.pam)
            self.size, self.scaled = copied.size, copied.scaled
            self.folder = copied.folder
        finally:
            copied.release()
        self.rgb, self.alpha = rgb_of(self.rows), alpha_of(self.rows)

    def opaque_share(self):
        return sum(v == 255 for row in self.alpha for v in row) / float(
            self.width * self.height)


def copy_folders():
    return [name for name in os.listdir(renderer.scratch_folder())
            if name.startswith(renderer.COPY_PREFIX)]


def made(name, content, resources=None, extra=b""):
    """A one-page PDF made here with the fixture builder's own writer: the
    photograph as /Ph, the page's `content`, and any more resources
    (`resources` builds them, given the Pdf and the photo's object). Its
    path, in a folder of its own."""
    pdf = BUILDER.Pdf()
    photo = BUILDER.image(pdf, PHOTO_W, PHOTO_H, PHOTO)
    more = resources(pdf, photo) if resources else b""
    pdf.page(content, b"<</XObject<</Ph %d 0 R>>%s>>" % (photo, more), extra)
    folder = tempfile.mkdtemp(prefix="made copy ")
    path = os.path.join(folder, name)
    pdf.save(path)
    return path


def placement_of(path, z=0, page=1):
    state = MUPDF.pictures(path, [page])[page]
    return next(p for p in state.placements if p.z == z)


class MadeCopy(Copy):
    """A Copy of a page made here."""

    def __init__(self, path, z=0, **kwargs):
        self.placement = placement_of(path, z)
        copied = MUPDF.copy_picture(path, 1, self.placement, **kwargs)
        try:
            with open(copied.png, "rb") as f:
                self.width, self.height, self.channels, self.rows = \
                    decode_png(f.read())
            self.pam = read_pam(copied.pam)
            self.size, self.scaled = copied.size, copied.scaled
        finally:
            copied.release()
            shutil.rmtree(os.path.dirname(path), True)
        self.rgb, self.alpha = rgb_of(self.rows), alpha_of(self.rows)


@needs_mupdf
class TestAsStored(unittest.TestCase):
    """Row 7.1: bit-exact -- upright; a quarter turn as the page shows it
    (the /Rotate 90 page, and an image placed turned); 30 degrees as
    stored. And 7.12 (10.11, his decision): over the label page the
    photo's own pixels, bit-exact, with no glyph of the label in them."""

    def test_upright(self):
        copy = Copy(PAGE["upright"])
        self.assertEqual((copy.width, copy.height), (PHOTO_W, PHOTO_H))
        self.assertEqual(copy.rgb, photo_rows())
        self.assertEqual({v for row in copy.alpha for v in row}, {255})

    def test_a_quarter_turn_as_shown(self):
        for page in (PAGE["rotate 90"], PAGE["turned 90"]):
            copy = Copy(page)
            shown = as_shown(copy.placement.matrix)
            self.assertEqual((copy.width, copy.height),
                             (len(shown[0]) // 3, len(shown)), page)
            self.assertEqual(copy.rgb, shown, page)
            self.assertNotEqual(shown, photo_rows())    # it is turned

    def test_thirty_degrees_as_stored(self):
        copy = Copy(PAGE["30 degrees"])
        self.assertEqual(copy.rgb, photo_rows())

    def test_the_label_is_not_in_it(self):
        """7.12: the label "the sun" is text in front of the photo; the
        copy is the photo as stored."""
        copy = Copy(PAGE["label"])
        self.assertEqual(copy.rgb, photo_rows())
        self.assertEqual({v for row in copy.alpha for v in row}, {255})


@needs_mupdf
class TestClipsAndAlpha(unittest.TestCase):
    """Rows 7.2-7.5: the clip stack replayed (a circle: transparent
    outside, exact inside); alpha x group alpha (V2: a group at 0.5 ->
    127/128, at 1 -> opaque, the image itself at 0.5); a soft mask still
    open re-issued (V12: the fading, RGB within 2 where alpha >= 100); and
    V5's placeholder: after a soft-masked group the image keeps its own
    clip."""

    def offset_in_photo(self, copy):
        """Where the copy's box sits in the photo's grid: the offset at
        which every opaque pixel is the photo's own."""
        rows = photo_rows()
        for dy in range(PHOTO_H - copy.height + 1):
            for dx in range(PHOTO_W - copy.width + 1):
                if all(copy.rgb[y][3 * x:3 * x + 3]
                       == rows[y + dy][3 * (x + dx):3 * (x + dx) + 3]
                       for y in range(copy.height) for x in range(copy.width)
                       if copy.alpha[y][x] == 255):
                    return dx, dy
        return None

    def test_a_circle(self):
        copy = Copy(PAGE["circle and ellipse"], 0)
        self.assertLess(copy.width * copy.height, PHOTO_W * PHOTO_H)
        corners = [copy.alpha[0][0], copy.alpha[0][-1], copy.alpha[-1][0],
                   copy.alpha[-1][-1]]
        self.assertEqual(corners, [0, 0, 0, 0])
        self.assertGreater(copy.opaque_share(), 0.5)
        self.assertIsNotNone(self.offset_in_photo(copy))    # exact inside

    def test_a_rotated_rectangle(self):
        copy = Copy(PAGE["rotated clip"])
        self.assertEqual(min(copy.alpha[0][0], copy.alpha[-1][-1]), 0)
        self.assertIsNotNone(self.offset_in_photo(copy))

    def test_group_alpha(self):
        page = PAGE["group alpha"]
        half, whole, itself = (Copy(page, z) for z in (0, 1, 2))
        self.assertLessEqual({v for row in half.alpha for v in row},
                             {127, 128})
        self.assertEqual({v for row in whole.alpha for v in row}, {255})
        self.assertLessEqual({v for row in itself.alpha for v in row},
                             {127, 128})
        self.assertEqual(whole.rgb, photo_rows())

    def test_the_fading(self):
        copy = Copy(PAGE["fading"])
        top = max(copy.alpha[0])
        bottom = max(copy.alpha[-1])
        self.assertGreaterEqual(top, 250)
        self.assertLessEqual(bottom, 5)
        rows = photo_rows()
        worst = max(abs(copy.rgb[y][i] - rows[y][i])
                    for y in range(copy.height) for i in range(PHOTO_W * 3)
                    if copy.alpha[y][i // 3] >= 100)
        self.assertLessEqual(worst, 2)

    def test_v5_the_image_keeps_its_clip(self):
        """Page 10: clip A, a soft-masked group inside it, then a 400 pt
        image in A. The mask's own popClip takes the placeholder, so A
        stands: the copy is A's quarter of the grid, every pixel opaque and
        the photo's own (the design's 25.8 % opaque was measured with no
        box cut, on another fixture; here A is a quarter)."""
        copy = Copy(PAGE["mask then clip"])
        self.assertEqual((copy.width, copy.height),
                         (PHOTO_W // 2, PHOTO_H // 2))
        self.assertEqual(copy.opaque_share(), 1.0)
        self.assertIsNotNone(self.offset_in_photo(copy))


@needs_mupdf
class TestMoreAsShown(unittest.TestCase):
    """Review 8's F4 rows. C (C10): a mirrored placement and one turned
    180 degrees are copied as the page shows them. U: on a clipped copy the
    size the job's line says is the PNG's and the PAM's own. L: a fading
    whose group's BBox is tight -- the picture's top two thirds: its mask
    is re-issued with the group's rectangle moved into the grid (a
    full-page BBox would cover the grid moved or not), so below the BBox
    the mask is its backdrop (black: clear), above it the fading."""

    def test_mirrored_and_turned_over(self):
        for label, matrix in (("mirror", (-256, 0, 0, 192, 356, 500)),
                              ("180", (-256, 0, 0, -192, 356, 692))):
            copy = MadeCopy(made(label + ".pdf", b"q " + BUILDER.cm(*matrix)
                                 + b"/Ph Do Q "))
            shown = as_shown(copy.placement.matrix)
            self.assertNotEqual(shown, photo_rows(), label)
            self.assertEqual(copy.rgb, shown, label)

    def test_the_size_said_is_the_outputs(self):
        for page, z in ((PAGE["axis clip"], 0),
                        (PAGE["circle and ellipse"], 0)):
            copy = Copy(page, z)
            self.assertLess(copy.size[0] * copy.size[1], PHOTO_W * PHOTO_H)
            self.assertEqual(copy.size, (copy.width, copy.height), page)
            self.assertEqual(copy.pam[:2], copy.size, page)

    @staticmethod
    def tight_fading(pdf, _photo):
        shading = (b"<</ShadingType 2/ColorSpace/DeviceGray"
                   b"/Coords[0 500 0 692]/Function<</FunctionType 2"
                   b"/Domain[0 1]/C0[0]/C1[1]/N 1>>/Extend[true true]>>")
        group = pdf.stream(
            b"/Type/XObject/Subtype/Form/BBox[100 564 356 692]"
            b"/Group<</S/Transparency/CS/DeviceGray>>"
            b"/Resources<</Shading<</S " + shading + b">>>>", b"/S sh")
        state = pdf.add(b"<</Type/ExtGState/SMask<</S/Luminosity"
                        b"/G %d 0 R>>>>" % group)
        return b"/ExtGState<</M %d 0 R>>" % state

    def test_the_mask_s_own_rectangle_is_moved(self):
        """Review 9's T4. MuPDF 1.23 hands the copy a soft mask's
        beginMask with an unbounded rectangle, so moving it into the grid
        changes nothing there -- but it is page space, as every recorded
        call's geometry is, and a MuPDF that bounds it by the group would
        lose the mask unmoved. So the run is made to record the bound one
        (the BBox in page space): the copy must come out the same."""
        content = (b"q /M gs " + BUILDER.cm(256, 0, 0, 192, 100, 500)
                   + b"/Ph Do Q ")
        unbounded = MadeCopy(made("tight fading.pdf", content,
                                  self.tight_fading))
        anchor = "\tvar found = target();\n"
        self.assertEqual(renderer._COPY_JS.count(anchor), 1)
        bounded = renderer._COPY_JS.replace(anchor, anchor + (
            "\tif (found) for (var i = 0; i < found.stack.length; i++)\n"
            "\t\tif (found.stack[i][0] == \"mask\")\n"
            "\t\t\tfound.stack[i][1].begin[1][0] = [100, 100, 356, 228];\n"))
        real = renderer._COPY_JS
        renderer._COPY_JS = bounded
        try:
            copy = MadeCopy(made("tight fading.pdf", content,
                                 self.tight_fading))
        finally:
            renderer._COPY_JS = real
        self.assertEqual((copy.alpha, copy.rgb),
                         (unbounded.alpha, unbounded.rgb))

    def test_a_tight_mask(self):
        def fading(pdf, _photo):
            shading = (b"<</ShadingType 2/ColorSpace/DeviceGray"
                       b"/Coords[0 500 0 692]/Function<</FunctionType 2"
                       b"/Domain[0 1]/C0[0]/C1[1]/N 1>>/Extend[true true]>>")
            group = pdf.stream(
                b"/Type/XObject/Subtype/Form/BBox[100 564 356 692]"
                b"/Group<</S/Transparency/CS/DeviceGray>>"
                b"/Resources<</Shading<</S " + shading + b">>>>", b"/S sh")
            state = pdf.add(b"<</Type/ExtGState/SMask<</S/Luminosity"
                            b"/G %d 0 R>>>>" % group)
            return b"/ExtGState<</M %d 0 R>>" % state
        copy = MadeCopy(made("tight fading.pdf", b"q /M gs "
                             + BUILDER.cm(256, 0, 0, 192, 100, 500)
                             + b"/Ph Do Q ", fading))
        self.assertGreaterEqual(min(copy.alpha[0]), 250)
        below = PHOTO_H * 2 // 3 + 1                # past the BBox's foot
        self.assertEqual({v for row in copy.alpha[below:] for v in row}, {0})
        self.assertGreater(min(copy.alpha[below - 3]), 50)
        column = [row[PHOTO_W // 2] for row in copy.alpha]
        self.assertEqual(column, sorted(column, reverse=True))
        rows = photo_rows()
        worst = max(abs(copy.rgb[y][i] - rows[y][i])
                    for y in range(copy.height) for i in range(PHOTO_W * 3)
                    if copy.alpha[y][i // 3] >= 100)
        self.assertLessEqual(worst, 2)


@needs_mupdf
class TestAnAlphaMask(unittest.TestCase):
    """Review 8's F1: a picture under an /S /Alpha soft mask -- a group
    painting a rectangle at alpha 0.6 over the photo's lower-left quarter
    -- is offered, and copies: the mask's beginMask comes with no colour
    space, which the copy must give it. 0.6 x 255 = 153 there, 0 outside,
    the photo's own pixels under it within 2 (MuPDF keeps them
    premultiplied, so a straight PNG rounds them back: up to 255/153)."""

    def test_it_copies(self):
        def mask(pdf, _photo):
            group = pdf.stream(
                b"/Type/XObject/Subtype/Form/BBox[0 0 612 792]"
                b"/Group<</S/Transparency>>"
                b"/Resources<</ExtGState<</H<</ca 0.6>>>>>>",
                b"/H gs 0 0 1 rg 100 500 128 96 re f")
            state = pdf.add(b"<</Type/ExtGState/SMask<</S/Alpha/G %d 0 R>>>>"
                            % group)
            return b"/ExtGState<</M %d 0 R>>" % state
        copy = MadeCopy(made("alpha mask.pdf", b"q /M gs "
                             + BUILDER.cm(256, 0, 0, 192, 100, 500)
                             + b"/Ph Do Q ", mask))
        rows = photo_rows()
        for y in range(PHOTO_H):
            for x in range(PHOTO_W):
                inside = x < PHOTO_W // 2 and y >= PHOTO_H // 2
                self.assertEqual(copy.alpha[y][x], 153 if inside else 0,
                                 (x, y))
                if inside:
                    self.assertLessEqual(max(
                        abs(a - b) for a, b in zip(
                            copy.rgb[y][3 * x:3 * x + 3],
                            rows[y][3 * x:3 * x + 3])), 2, (x, y))


@needs_mupdf
class TestTheTwoOutputs(unittest.TestCase):
    """Rows 7.6 and 7.7 (QN, his form of 2026-11-07: "PNG first + bitmap on
    white"; v4.1 2.3): for every picture a PNG with its alpha, top-down,
    and a PAM painted onto white, bottom-up (V11), on the asymmetric photo;
    the PNG's alpha right for a colour key, a JPX alpha, an SMask, an
    opacity and a clip; and a PNG for an opaque picture too."""

    def test_the_png_top_down_and_the_pam_bottom_up(self):
        copy = Copy(PAGE["upright"])
        width, height, depth, rows = copy.pam
        self.assertEqual((width, height, depth), (PHOTO_W, PHOTO_H, 3))
        self.assertEqual(tuple(copy.rgb[0][:3]), YELLOW)
        self.assertEqual(tuple(rows[-1][:3]), YELLOW)
        self.assertNotEqual(tuple(rows[0][:3]), YELLOW)
        self.assertEqual(rows[::-1], copy.rgb)

    def test_the_pam_is_on_white(self):
        copy = Copy(PAGE["circle and ellipse"], 0)
        rows = copy.pam[3][::-1]                    # top-down, as the PNG
        self.assertEqual(rows[0][:3], b"\xff\xff\xff")      # a clear corner
        for y in range(copy.height):
            for x in range(copy.width):
                if copy.alpha[y][x] == 255:
                    self.assertEqual(rows[y][3 * x:3 * x + 3],
                                     copy.rgb[y][3 * x:3 * x + 3])

    def test_the_bitmap_is_the_png_on_white(self):
        """Review 8's F2: the bitmap is the very paint the PNG holds, laid
        onto white -- never a second paint: exact where the PNG is opaque
        or clear, within 1 where it is partly transparent (the PNG's alpha
        is straight, MuPDF's premultiplied)."""
        for page, z in ((PAGE["circle and ellipse"], 0), (PAGE["fading"], 0),
                        (PAGE["rotated clip"], 0), (PAGE["formats"], 1),
                        (PAGE["group alpha"], 0)):
            copy = Copy(page, z)
            width, height, _depth, rows = copy.pam
            self.assertEqual((width, height), (copy.width, copy.height))
            rows = rows[::-1]                       # top-down, as the PNG
            for y in range(copy.height):
                for x in range(copy.width):
                    a = copy.alpha[y][x]
                    for k in range(3):
                        v = copy.rgb[y][3 * x + k]
                        want = (v * a + 255 * (255 - a) + 127) // 255
                        got = rows[y][3 * x + k]
                        self.assertLessEqual(
                            abs(got - want), 0 if a in (0, 255) else 1,
                            (page, z, x, y, k, a, v, got))

    def test_an_opaque_picture_has_its_png_too(self):
        copy = Copy(PAGE["upright"])
        self.assertEqual(copy.channels, 4)

    def test_the_alpha_of_each_kind(self):
        formats = PAGE["formats"]
        smask, keyed, jpx = (Copy(formats, z) for z in (0, 1, 7))
        self.assertGreater(len({v for row in smask.alpha for v in row}), 8)
        self.assertEqual({v for row in keyed.alpha for v in row}, {0, 255})
        self.assertLess(min(v for row in jpx.alpha for v in row), 255)
        opacity = Copy(PAGE["group alpha"], 2)
        self.assertLessEqual({v for row in opacity.alpha for v in row},
                             {127, 128})
        for page in (PAGE["circle and ellipse"], PAGE["rotated clip"]):
            clipped = Copy(page)
            self.assertIn(0, {v for row in clipped.alpha for v in row}, page)
        keyed_pam = keyed.pam[3][::-1]
        for y in range(keyed.height):
            for x in range(keyed.width):
                if keyed.alpha[y][x] == 0:
                    self.assertEqual(keyed_pam[y][3 * x:3 * x + 3],
                                     b"\xff\xff\xff")


@needs_mupdf
class TestTheRecordCheck(unittest.TestCase):
    """Row 7.8 (B1, V10): the run refuses unless image z is there with the
    record's size and matrix: PictureChanged, and no folder left."""

    def refused(self, **change):
        real = placement(PAGE["upright"])
        record = pictures.Placement(
            change.get("z", real.z), change.get("size", real.size),
            change.get("matrix", real.matrix), real.alpha_cheap,
            real.group_alpha, real.box)
        before = copy_folders()
        with self.assertRaises(renderer.PictureChanged) as caught:
            MUPDF.copy_picture(PICTURES, PAGE["upright"], record)
        self.assertEqual(copy_folders(), before)
        return str(caught.exception)

    def test_another_z(self):
        self.assertIn("no image 3", self.refused(z=3))

    def test_another_size(self):
        self.assertIn("is 64 x 48", self.refused(size=(65, 48)))

    def test_another_place(self):
        moved = list(placement(PAGE["upright"]).matrix)
        moved[4] += 5.0
        self.assertIn("moved", self.refused(matrix=tuple(moved)))


@needs_mupdf
class TestTheBound(unittest.TestCase):
    """Row 7.9: above the bound (here made small: 1000 px against the
    photo's 3072) the grid is scaled to fit it, and the run says both; the
    scratch folder holds no copy folder afterwards."""

    def test_scaled(self):
        copy = Copy(PAGE["upright"], max_pixels=1000)
        self.assertEqual(copy.scaled, (PHOTO_W, PHOTO_H))
        self.assertEqual(copy.size, (copy.width, copy.height))
        self.assertLessEqual(copy.width * copy.height, 1000)
        self.assertEqual((copy.width, copy.height), (36, 27))
        self.assertEqual(copy.pam[:2], (36, 27))
        self.assertEqual(copy_folders(), [])

    def test_the_bound_is_the_box_s(self):
        """Review 8's F3: the bound is on what is allocated, the clip's box,
        and "from" is that box unscaled. Page 2's clip leaves 31 x 25 of
        the photo's 64 x 48: under a bound of 1000 it is not scaled at all;
        under 400 it is, from 31 x 25 -- never from the whole 64 x 48."""
        whole = Copy(PAGE["axis clip"], max_pixels=1000)
        self.assertEqual((whole.size, whole.scaled), ((31, 25), None))
        cut = Copy(PAGE["axis clip"], max_pixels=400)
        self.assertEqual(cut.scaled, (31, 25))
        self.assertLessEqual(cut.size[0] * cut.size[1], 400)
        self.assertEqual(cut.size, (cut.width, cut.height))
        self.assertEqual(cut.pam[:2], cut.size)

    def test_not_scaled_below_it(self):
        copy = Copy(PAGE["upright"])
        self.assertIsNone(copy.scaled)
        self.assertEqual(copy.size, (PHOTO_W, PHOTO_H))

    def test_its_folder_is_its_own_until_released(self):
        copied = MUPDF.copy_picture(PICTURES, PAGE["upright"],
                                    placement(PAGE["upright"]))
        try:
            self.assertEqual(os.path.dirname(copied.folder),
                             renderer.scratch_folder())
            self.assertRegex(os.path.basename(copied.folder),
                             renderer._COPY_NAME.pattern)
            self.assertEqual(sorted(os.listdir(copied.folder)),
                             [renderer.COPY_PAM, renderer.COPY_PNG])
        finally:
            copied.release()
        self.assertFalse(os.path.exists(copied.folder))
        self.assertEqual(copy_folders(), [])


@needs_mupdf
class TestEveryPicture(unittest.TestCase):
    """Row 7.10 (W8): every picture of the fixture that the gate can offer
    -- every placement the scan records with a box that holds a point --
    copies: the scan and the copy count z alike. Page 23's images live in
    tiling patterns (v4 4.6: version 2); their boxes are empty, so they are
    never offered, and the copy refuses them rather than fail."""

    def test_all_of_them(self):
        pages = sorted(PAGE.values())
        states = MUPDF.pictures(PICTURES, pages)
        copied, refused = 0, []
        for page in pages:
            state = states[page]
            self.assertIsInstance(state, pictures.Scanned, page)
            for p in state.placements:
                offered = p.box[0] < p.box[2] and p.box[1] < p.box[3]
                try:
                    MUPDF.copy_picture(PICTURES, page, p).release()
                    copied += 1
                except renderer.PictureChanged:
                    refused.append((page, p.z, offered))
        self.assertEqual([r for r in refused if r[2]], [])
        self.assertTrue(all(page == PAGE["tiles"] for page, _z, _o in refused),
                        refused)
        self.assertGreater(copied, 40)
        self.assertEqual(copy_folders(), [])


@needs_mupdf
class TestARepeatingPattern(unittest.TestCase):
    """Review 10's F8: a picture repeated as a tiling pattern is scanned as
    one placement, the pattern's first tile: Image is offered over that
    tile only, and copies the picture as stored; with that tile outside the
    filled area, nowhere. README says so: one tile at most."""

    @staticmethod
    def pattern_page(name, origin):
        def resources(pdf, photo):
            pattern = pdf.stream(
                b"/Type/Pattern/PatternType 1/PaintType 1/TilingType 1"
                b"/BBox[0 0 64 48]/XStep 64/YStep 48/Matrix[1 0 0 1 %d %d]"
                b"/Resources<</XObject<</Ph %d 0 R>>>>" % (origin + (photo,)),
                b"q 64 0 0 48 0 0 cm /Ph Do Q")
            return b"/Pattern<</P %d 0 R>>" % pattern
        # The fill: 300 x 200 pt at (100, 100), many tiles.
        return made(name, b"/Pattern cs /P scn 100 100 300 200 re f ",
                    resources)

    @staticmethod
    def offered(path):
        state = MUPDF.pictures(path, [1])[1]
        return state, [(x, y) for x in range(96, 404, 4)
                       for y in range(488, 696, 4)    # the fill, top-down
                       if pictures.picture_at(state, x, y) is not None]

    def test_the_first_tile_only(self):
        path = self.pattern_page("pattern.pdf", (150, 150))
        state, hits = self.offered(path)
        self.assertEqual(len(state.placements), 1)
        # The tile at (150, 150) up, 64 x 48: (150, 594)-(214, 642) down.
        self.assertTrue(hits)
        self.assertTrue(all(150 <= x <= 214 and 594 <= y <= 642
                            for x, y in hits), hits)
        copy = MadeCopy(path)
        self.assertEqual(copy.rgb, photo_rows())

    def test_none_when_that_tile_is_not_shown(self):
        path = self.pattern_page("pattern out.pdf", (500, 500))
        self.addCleanup(shutil.rmtree, os.path.dirname(path), True)
        self.assertEqual(self.offered(path)[1], [])

    def test_the_readme_says_so(self):
        with open(os.path.join(os.path.dirname(HERE), "README.md"),
                  encoding="utf-8") as f:
            text = " ".join(f.read().split())
        self.assertIn("A picture repeated as a pattern offers Image on one "
                      "tile at most.", text)
        self.assertNotIn("repeating pattern", text)


@needs_mupdf
class TestLocked(unittest.TestCase):
    """Row 7.11: an encrypted copy, with its password: the same picture;
    without one: PasswordRequired, and no folder left."""

    def test_with_and_without_its_password(self):
        folder = tempfile.mkdtemp(prefix="locked copy ")
        self.addCleanup(shutil.rmtree, folder, True)
        path = os.path.join(folder, "locked.pdf")
        renderer.run(MUPDF.argv("mutool", "clean", "-E", "aes-128", "-U",
                                "swordfish", "-O", "owner",
                                MUPDF.path(PICTURES), MUPDF.path(path)))
        copy = Copy(PAGE["upright"], pdf=path, password="swordfish")
        self.assertEqual(copy.rgb, photo_rows())
        with self.assertRaises(renderer.PasswordRequired):
            MUPDF.copy_picture(path, PAGE["upright"],
                               placement(PAGE["upright"]))
        self.assertEqual(copy_folders(), [])


if __name__ == "__main__":
    unittest.main()

"""R-RECT: a mark's record lives in the PDF's own space, the same whichever
mutool reads or writes it (docs/PLAN.md, "A mark's record lives in the PDF's
own space").

The tab books every pending removal and edit against the record it read the
mark as, and the flush script orphans an op whose mark no longer fits it.
mutool 1.23.10 and 1.28.5 give a mark's rect differently -- 1.28.5's
getRect() takes /RD off every boxed kind, the two synthesize a mark without
/AP differently, and where a CropBox reaches past its MediaBox their page
transforms differ -- so when the mutool changed between the read and the
save (an upgrade, the Windows tool against the WSL one, pending marks
restored after a restart), the flush said "changed by another program" and
wrote none of those ops, and an addition was written in the other tool's
page. Now every record carries its place, the file's own /Rect or quads,
which is what it is matched by and what an addition is written from; the
rects are each tool's own, for drawing.

Tool A reads, tool B writes: A and B the two mutools, both directions, each
mixed save beside B's own save of the same ops made on B's own read (the
control). Every row on every fixture below.

  RT1  K-READ   both tools read the file alike: the same marks, each the
                same record (same_record) and text; every coordinate finite
  RT2  K-OPS    B's save of ops made on A's read does what the control does,
                and the control wrote with no orphan
  RT3  K-BOOK   every record the mixed save booked fits A's and B's next read
  RT4  K-AFTER  A's and B's reads of the saved file agree, as RT1
  RT5  K-KEEP   every mark the save did not touch reads after it as before,
                on A and on B
  RT6  K-HEAD   the original bytes are the head of the saved file
  RT7  R-FIT    a session's ops made on A's read, through the mirror
                (mark_to_item, JSON, mark_from_item), fit B's read
  RT8  R-FLUSH  B's write_pending of those restored ops does what its
                write_pending of the same ops made on B's read does, with no
                orphan
  RT9  the instrument: a rect moved by 1 pt fails same_record; an op made
       against a doctored record is orphaned by B's script; with A == B
       every row above is green on both tools
  RT10 the rule itself, on each tool (1.23.10 without PDFPANE_MUTOOL_WIN
       too): every mark of the hand-written fixtures has the place its
       /Rect or quad has as written -- the first four entries, an indirect
       one resolved, any other 0; a kind outside BOXED without quads reads
       nothing, and 3D and RichMedia are marks on both. The rects (each
       tool's own page, for drawing) are not pinned.
  RT11 additions across tools: tool A's tab makes a Highlight and a Text
       on every page of `addx` (plain, rotated, /UserUnit, offset and the
       crop pages) through Viewer.add_pending; tool B's tab takes them
       back from the mirror (_load_pending) and writes them
       (write_pending). B draws each on its own page (its place through
       PAGE_CTM for B), and the Highlight's /QuadPoints in the file --
       read by the probe's own raw dump, never readMark -- are where he
       made it on A's page, through A's transform, and the Text's /Rect
       (its icon sized by the writer) holds the centre of where he made it;
       the same when B writes them straight from A's tab, no restore
       between (a save whose tool is not the tab's) (PAGE_CTM: from the
       page's boxes, /Rotate and /UserUnit; where the CropBox reaches past
       the MediaBox, 1.28.5's cut to it)

  RT12 mirror items from before places (no "place"), on the tool that
       read them: every edit and removal written, none orphaned
  RT13 the files neither tool adds to (V1's repaired and cut fixtures, his
       Q-B: "every mark kind, and the repaired and cut fixtures"): B's
       save of ops made on A's read is refused as the control is --
       RepairedFile, cause "repaired" -- and the file is left as it was.
       Under the Save As switch the copy of such a PDF is refused by the
       Windows mutool with the same line as by the tab's own.
Also: RT7 restores on B's tab (_load_pending, then B's read through
_deliver_annots: no op hidden, each drawn where B draws its mark); RT10
pins the one band R-RECT draws itself (3D and RichMedia on 1.23.10); RT11
checks the hand-over's boxes keep their transforms.

RT5 and RT6 are guards, not pins: they compare one tool's save with itself,
so they are green on master and on every one-line revert of R-RECT.

The ops: remove all, edit all (keep), edit all (claim), edit the first mark
of each page (the rest untouched: RT5's arm), add a Highlight and a Text.

The fixtures, made here (hand-written, so no mutool update() touched a
dictionary, but for kinds and rot, which mupdf's own createAnnotation and
update() wrote on 1.23.10):
  verify, outline+mark  the repo's
  repaired, cut  the repo's eof/pdfunite-verify+note.pdf (pdfunite's,
           which mutool repairs) and eof/rev2-cut75.pdf (cut short): RT1
           and RT13 only, since both tools refuse to add to them
  kinds    15 marks of 13 kinds made by mutool (a Circle whose /AP was
           taken away, a Text without /AP)
  rot      a page rotated 90: a Square /RD [1 2 3 4], a Circle /RD [6 6 6 6]
  rrect    8 page shapes (/Rotate 0-270, /UserUnit 2, offset MediaBox and
           CropBox, and mixes), each 14 marks: /RD asymmetric, larger than
           the rect, negative, short, a number, null, a string, indirect;
           a reversed /Rect, a FreeText with /RD, no /AP with /RD and /BS;
           a Highlight
  crop     rrect's marks on 5 pages whose CropBox reaches past the MediaBox
           (the review's F1): at the left and top, at the right and bottom,
           each also rotated, and a Letter MediaBox with an A4 CropBox
  nord     Square, Circle, FreeText, Stamp, Text WITHOUT /RD, with and
           without /AP, /BS and /Border, on /Rotate 0 and 90
  nord-oc  nord with /OCProperties: the layered (hidden-marks) path
  indirect a Square whose /Rect is an indirect array, one whose /Rect holds
           an indirect number (attack RR-2: NaN), both with /RD
  every    each of 28 subtypes, own /AP or none, /RD or none, /BS 4, on a
           plain page and on /Rotate 90 /UserUnit 2 with an offset CropBox
  icons    Text, FileAttachment, Sound, Stamp, Caret without /AP at 10, 18,
           20, 24 and 40 pt (a 20 pt sticky note: 1.23.10 an 18 pt icon,
           1.28.5 20 pt); an unknown and a missing /Subtype
  shapes   malformed /Rects with /RD: five numbers, a name, a null, three
           numbers, an array in it (read as mupdf reads them: an entry that
           is not a number is 0), a number, none (getRect()'s empty rect)

The 1.28.5 tool is the mutool.exe PDFPANE_MUTOOL_WIN names, through interop;
unset, every row prints NOT RUN (never a PASS) and only RT9's 1.23.10 half
runs. A 1.28.5 call that fails of WSL's interop (interop.py) makes its
fixture's rows NOT RUN (interop down).

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && PYTHONDONTWRITEBYTECODE=1 PDFPANE_MUTOOL_WIN=... \\
        python3 rrect_probe.py [fixture ...]
"""
import contextlib
import hashlib
import io
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime  # noqa: F401 -- the harness stub
import interop
import PdfPane.core.renderer as R
import PdfPane.core.savenet as S
import PdfPane.core.viewer as V

HERE = os.path.dirname(os.path.abspath(__file__))
FIXT = os.path.join(HERE, "PdfPane", "tests", "fixtures")
ROOT = tempfile.mkdtemp(prefix="rrect probe ")
FAIL = []
NOT_RUN = []
INTEROP_DOWN = []


def say(*args):
    print(*args, flush=True)


def check(name, ok, detail=""):
    say("%s %s %s" % (name, "PASS" if ok else "FAIL", detail if not ok
                      else ""))
    if not ok:
        FAIL.append(name)
    return ok


# ---------------------------------------------------------------- the tools

def win_mupdf():
    """mutool.exe 1.28.5 through interop (savenet_probe's), or None when
    PDFPANE_MUTOOL_WIN is unset."""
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
TOOLS = {"1.23.10": REAL}


# ------------------------------------------------------------- the fixtures

def write_pdf(path, pages, catalog_extra="", extra=None):
    """A PDF of `pages` [(page dict entries, [annotation dict bodies,
    each with %(ap)s for its /AP reference or not])], objects numbered
    from 1; `extra` {number: body} adds fixed-number objects."""
    objs, counter = {}, [0]

    def new(body):
        counter[0] += 1
        while counter[0] in (extra or {}):
            counter[0] += 1
        objs[counter[0]] = body
        return counter[0]
    catalog, kids = new(None), new(None)
    page_ids = []
    for entries, annots in pages:
        ids = []
        for body, form in annots:
            ap = ""
            if form is not None:
                w, h, stream = form
                ap = " /AP << /N %d 0 R >>" % new(
                    b"<< /Type /XObject /Subtype /Form /BBox [0 0 %g %g] "
                    b"/Length %d >>\nstream\n%s\nendstream"
                    % (w, h, len(stream), stream))
            ids.append(new((body % {"ap": ap}).encode("latin-1")))
        content = new(b"<< /Length 0 >>\nstream\n\nendstream")
        page_ids.append(new((
            "<< /Type /Page /Parent %d 0 R %s /Contents %d 0 R "
            "/Annots [%s] >>" % (kids, entries, content,
                                 " ".join("%d 0 R" % a for a in ids))
        ).encode()))
    objs[catalog] = ("<< /Type /Catalog /Pages %d 0 R%s >>"
                     % (kids, catalog_extra)).encode()
    objs[kids] = ("<< /Type /Pages /Count %d /Kids [%s] >>" % (
        len(page_ids), " ".join("%d 0 R" % p for p in page_ids))).encode()
    objs.update(extra or {})
    out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    offsets = {}
    for number in sorted(objs):
        offsets[number] = len(out)
        out += b"%d 0 obj\n%s\nendobj\n" % (number, objs[number])
    size = max(objs) + 1
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % size
    for number in range(1, size):
        out += (b"%010d 00000 n \n" % offsets[number] if number in offsets
                else b"0000000000 65535 f \n")
    out += (b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (size, catalog, xref))
    with open(path, "wb") as fh:
        fh.write(out)
    return path


def box_form(rect, colour=b"1 0 0"):
    """An own /AP: a stroked box the size of `rect`."""
    w, h = abs(rect[2] - rect[0]), abs(rect[3] - rect[1])
    return (w, h, b"%s RG 1 w 0.5 0.5 %g %g re S" % (colour, max(w - 1, 1),
                                                       max(h - 1, 1)))


def annot(subtype, rect, contents, form, extra="", who="Other Producer"):
    """An annotation's body and its /AP form (or None). `rect` is a tuple of
    entries, a number or the text of one each, or a string: the /Rect's
    value as it is written, or None for no /Rect."""
    head = "/Subtype /%s " % subtype if subtype else ""
    if isinstance(rect, str):
        value = "/Rect %s " % rect
    elif rect is None:
        value = ""
    else:
        value = "/Rect [%s] " % " ".join(v if isinstance(v, str) else "%g" % v
                                         for v in rect)
    return ("<< /Type /Annot %s%s/C [0 0 1] /T (%s) /Contents (%s) "
            "/M (D:20261203120000Z)%%(ap)s %s >>"
            % (head, value, who, contents, extra), form)


RRECT_PAGES = [
    ("r0", "/MediaBox [0 0 612 792]"),
    ("r90", "/MediaBox [0 0 612 792] /Rotate 90"),
    ("r180", "/MediaBox [0 0 612 792] /Rotate 180"),
    ("r270", "/MediaBox [0 0 612 792] /Rotate 270"),
    ("uu2", "/MediaBox [0 0 612 792] /UserUnit 2"),
    ("offset", "/MediaBox [100 200 712 992] /CropBox [150 250 600 900]"),
    ("r90off", "/MediaBox [100 200 712 992] /CropBox [150 250 600 900] "
               "/Rotate 90"),
    ("r270uu", "/MediaBox [0 0 612 792] /Rotate 270 /UserUnit 2"),
]
# A CropBox reaching past the MediaBox (the review's F1): 1.28.5 cuts it to
# the MediaBox, 1.23.10 does not, so the two tools' pages differ.
CROP_PAGES = [
    ("cropLT", "/MediaBox [0 0 612 792] /CropBox [-40 0 612 842]"),
    ("cropRB", "/MediaBox [0 0 612 792] /CropBox [0 -30 660 792]"),
    ("cropLT90", "/MediaBox [0 0 612 792] /CropBox [-40 0 612 842] "
                 "/Rotate 90"),
    ("cropRB270", "/MediaBox [0 0 612 792] /CropBox [0 -30 660 792] "
                  "/Rotate 270"),
    ("a4crop", "/MediaBox [0 0 612 792] /CropBox [0 0 595 842]"),
]
RRECT_MARKS = [
    ("sq-rd-asym-ap", "Square", (300, 300, 400, 360), "/RD [1 2 3 4]", True,
     ""),
    ("sq-rd-half-noap", "Square", (300, 400, 400, 460),
     "/RD [0.5 0.5 0.5 0.5]", False, ""),
    ("sq-rd-big-ap", "Square", (300, 500, 400, 560), "/RD [60 40 60 40]",
     True, ""),
    ("sq-rd-neg-ap", "Square", (200, 300, 280, 360), "/RD [-3 -3 -3 -3]",
     True, ""),
    ("ci-rd-len2", "Circle", (200, 400, 280, 460), "/RD [1 2]", True, ""),
    ("ci-rd-num", "Circle", (200, 500, 280, 560), "/RD 5", True, ""),
    ("ci-rd-null", "Circle", (200, 600, 280, 660), "/RD null", True, ""),
    ("sq-nord-noap", "Square", (100, 300, 180, 360), "", False,
     "/BS << /W 6 >>"),
    ("sq-rd-indirect", "Square", (100, 400, 180, 460), "/RD 999 0 R", True,
     ""),
    ("ft-rd", "FreeText", (100, 500, 180, 560), "/RD [2 2 2 2]", True,
     "/DA (/Helv 10 Tf 0 g)"),
    ("sq-rd-reversed", "Square", (180, 660, 100, 600), "/RD [1 1 1 1]", True,
     ""),
    ("sq-rd-str", "Square", (300, 600, 400, 660), "/RD (abc)", True, ""),
    ("ci-rd-noap-w6", "Circle", (300, 680, 400, 740), "/RD [3 3 3 3]", False,
     "/BS << /W 6 >>"),
    ("hl-quads", "Highlight", (100, 200, 180, 240), "", True,
     "/QuadPoints [100 240 180 240 100 200 180 200]"),
]


def make_rrect(path, page_shapes=RRECT_PAGES):
    pages = [(entries, [annot(sub, rect, "%s %s" % (pname, name),
                              box_form(rect) if ap else None,
                              "%s %s" % (rd, extra), who="Attacker")
                        for name, sub, rect, rd, ap, extra in RRECT_MARKS])
             for pname, entries in page_shapes]
    return write_pdf(path, pages, extra={999: b"[1 1 1 1]"})


NORD_MARKS = [
    ("sq-ap-default", "Square", (300, 300, 400, 360), True, ""),
    ("sq-ap-bs1", "Square", (300, 400, 400, 460), True, "/BS << /W 1 >>"),
    ("sq-ap-bs6", "Square", (300, 500, 400, 560), True, "/BS << /W 6 >>"),
    ("sq-ap-border3", "Square", (300, 600, 400, 660), True,
     "/Border [0 0 3]"),
    ("sq-noap-default", "Square", (100, 300, 180, 360), False, ""),
    ("sq-noap-bs1", "Square", (100, 400, 180, 460), False, "/BS << /W 1 >>"),
    ("ci-noap-bs2", "Circle", (100, 500, 180, 560), False, "/BS << /W 2 >>"),
    ("ci-ap-bs2", "Circle", (100, 600, 180, 660), True, "/BS << /W 2 >>"),
    ("ft-ap", "FreeText", (420, 300, 560, 340), True,
     "/DA (/Helv 10 Tf 0 g)"),
    ("ft-noap", "FreeText", (420, 400, 560, 440), False,
     "/DA (/Helv 10 Tf 0 g)"),
    ("st-ap", "Stamp", (420, 500, 560, 540), True, "/Name /Approved"),
    ("tx-ap", "Text", (420, 600, 438, 618), True, ""),
    ("sq-ap-bs0", "Square", (420, 680, 560, 740), True, "/BS << /W 0 >>"),
]


def make_nord(path, layered=False):
    pages = [(entries, [annot(sub, rect, "%s %s" % (pname, name),
                              box_form(rect, b"0 0 1") if ap else None, extra)
                        for name, sub, rect, ap, extra in NORD_MARKS]
              if pname != "blank" else [])
             for pname, entries in (("r0", "/MediaBox [0 0 612 792]"),
                                    ("r90", "/MediaBox [0 0 612 792] "
                                            "/Rotate 90"),
                                    ("blank", "/MediaBox [0 0 612 792]"))]
    return write_pdf(path, pages, catalog_extra=(
        " /OCProperties << /OCGs [] /D << /Order [] >> >>" if layered
        else ""))


def make_indirect(path):
    rect = (100, 600, 200, 660)
    pages = [("/MediaBox [0 0 612 792]", [
        annot("Square", "801 0 R", "an indirect rect", box_form(rect),
              "/RD [1 1 1 1]"),
        annot("Square", (100, "802 0 R", 200, 560), "an indirect number",
              box_form((100, 500, 200, 560)), "/RD [1 1 1 1]"),
        annot("Square", (300, 500, 400, 560), "a plain neighbour",
              box_form((300, 500, 400, 560)), "/RD [1 1 1 1]")])]
    return write_pdf(path, pages, extra={801: b"[100 600 200 660]",
                                         802: b"500"})


EVERY_KINDS = ["Text", "FreeText", "Square", "Circle", "Stamp", "Caret",
               "FileAttachment", "Sound", "Redact", "Line", "Ink", "Polygon",
               "PolyLine", "Highlight", "Underline", "Squiggly", "StrikeOut",
               "Popup", "Movie", "Screen", "PrinterMark", "TrapNet",
               "Watermark", "3D", "RichMedia", "Projection", "Widget", "Link"]


def make_every(path):
    pages = []
    for pname, entries in (("p0", "/MediaBox [0 0 612 792]"),
                           ("p1", "/MediaBox [0 0 612 792] /CropBox "
                                  "[20 30 600 780] /Rotate 90 /UserUnit 2")):
        annots, y = [], 20
        for kind in EVERY_KINDS:
            for ap in (True, False):
                for rd in ("", "/RD [2 3 4 5]"):
                    x = 20 + (len(annots) % 4) * 140
                    if len(annots) % 4 == 0 and annots:
                        y += 6
                    r = (x, y, x + 100, y + 5)
                    extra = {
                        "Line": "/L [%g %g %g %g]" % r,
                        "Ink": "/InkList [[%g %g %g %g]]" % r,
                        "Polygon": "/Vertices [%g %g %g %g %g %g]"
                                   % (r + (r[0], r[3])),
                        "PolyLine": "/Vertices [%g %g %g %g %g %g]"
                                    % (r + (r[0], r[3])),
                        "FreeText": "/DA (/Helv 10 Tf 0 g)",
                        "Widget": "/FT /Btn"}.get(kind, "")
                    if kind in ("Highlight", "Underline", "Squiggly",
                                "StrikeOut"):
                        extra = "/QuadPoints [%g %g %g %g %g %g %g %g]" % (
                            r[0], r[3], r[2], r[3], r[0], r[1], r[2], r[1])
                    annots.append(annot(
                        kind, r, "%s %s %s %s" % (
                            pname, kind, "ap" if ap else "noap",
                            "rd" if rd else "nord"),
                        box_form(r, b"0 0 1") if ap else None,
                        "/BS << /W 4 >> %s %s" % (rd, extra)))
        pages.append((entries, annots))
    return write_pdf(path, pages)


ICON_KINDS = ["Text", "FileAttachment", "Sound", "Stamp", "Caret"]


def make_icons(path):
    annots = [annot("Foo", (20, 700, 60, 720), "unknown subtype",
                    box_form((20, 700, 60, 720))),
              annot("", (80, 700, 120, 720), "no subtype", None)]
    for size in (10, 18, 20, 24, 40):
        for column, kind in enumerate(ICON_KINDS):
            x, y = 20 + 100 * column, 100 + size * 3
            annots.append(annot(kind, (x, y, x + size, y + size),
                                "%s no /AP %d pt" % (kind, size), None))
    return write_pdf(path, [("/MediaBox [0 0 612 792]", annots)])


def make_shapes(path):
    """Malformed /Rects, each with /RD (where 1.28.5's getRect() differs):
    read as mupdf reads them on both tools."""
    form, rd = box_form((0, 0, 100, 60)), "/RD [1 1 1 1]"
    pages = [("/MediaBox [0 0 612 792] /Rotate 90", [
        annot("Square", (100, 600, 200, 660, 7), "five numbers", form, rd),
        annot("Square", "[300 /Foo 400 660]", "a name in it", form, rd),
        annot("Square", "[100 null 400 560]", "a null in it", form, rd),
        annot("Square", (100, 400, 200), "three numbers", form, rd),
        annot("Square", "[801 0 R]", "an array in it", form, rd),
        annot("Square", "5", "a number for a rect", form, rd),
        annot("Square", None, "no rect", form, rd),
        annot("Text", (300, 400, 320, 420), "a plain note",
              box_form((0, 0, 20, 20)), rd)])]
    return write_pdf(path, pages, extra={801: b"[100 600 200 660]"})


# Each hand-written page's transform, PDF space to the page's (y down, the
# corner of its box at 0, 0), from its boxes, /Rotate and /UserUnit by hand
# -- an independent copy, never read from the code or a tool: the box is the
# CropBox, on 1.28.5 cut to the MediaBox (a CropBox reaching past it:
# MEASURED, the review's F1); for box (x0, y0, x1, y1) and /UserUnit u,
# /Rotate 0 is (u, 0, 0, -u, -u x0, u y1), 90 (0, u, u, 0, -u y0, -u x0),
# 180 (-u, 0, 0, u, u x1, -u y0), 270 (0, -u, -u, 0, u y1, u x1). A value
# that is a dict is per tool.
PAGE_CTM = {
    "r0": (1, 0, 0, -1, 0, 792), "r90": (0, 1, 1, 0, 0, 0),
    "r180": (-1, 0, 0, 1, 612, 0), "r270": (0, -1, -1, 0, 792, 612),
    "uu2": (2, 0, 0, -2, 0, 1584), "offset": (1, 0, 0, -1, -150, 900),
    "r90off": (0, 1, 1, 0, -250, -150), "r270uu": (0, -2, -2, 0, 1584, 1224),
    "cropLT": {"1.23.10": (1, 0, 0, -1, 40, 842),
               "1.28.5": (1, 0, 0, -1, 0, 792)},
    "cropRB": (1, 0, 0, -1, 0, 792),
    "cropLT90": {"1.23.10": (0, 1, 1, 0, 0, 40),
                 "1.28.5": (0, 1, 1, 0, 0, 0)},
    "cropRB270": {"1.23.10": (0, -1, -1, 0, 792, 660),
                  "1.28.5": (0, -1, -1, 0, 792, 612)},
    "a4crop": {"1.23.10": (1, 0, 0, -1, 0, 842),
               "1.28.5": (1, 0, 0, -1, 0, 792)},
    "every p1": (0, 2, 2, 0, -60, -40),
}
BOXED = ("Text", "FreeText", "Square", "Circle", "Stamp", "Caret",
         "FileAttachment", "Sound", "Redact", "Movie", "3D", "RichMedia")
MARKUP = ("Highlight", "Underline", "Squiggly", "StrikeOut")
def page_ctm(pname, version):
    ctm = PAGE_CTM[pname]
    return ctm[version] if isinstance(ctm, dict) else ctm


def normal(entries):
    """A /Rect's entries as mupdf reads them: the first four, a missing
    one 0, the corners normalized."""
    v = (list(entries) + [0, 0, 0, 0])[:4]
    return (min(v[0], v[2]), min(v[1], v[3]), max(v[0], v[2]),
            max(v[1], v[3]))


def through(entries, ctm):
    """A /Rect's entries (normal) through `ctm`, as readMark gives it."""
    v = normal(entries)
    points = [(v[0], v[1]), (v[2], v[1]), (v[0], v[3]), (v[2], v[3])]
    xs = [ctm[0] * x + ctm[2] * y + ctm[4] for x, y in points]
    ys = [ctm[1] * x + ctm[3] * y + ctm[5] for x, y in points]
    return (min(xs), min(ys), max(xs), max(ys))


def expected(name):
    """{contents: its place (normal), or None for a mark that reads no
    rect} of a hand-written fixture, or None for a fixture RT10 does not
    cover. The place is the PDF's own space: the same on every tool."""
    if name in ("rrect", "crop"):
        return {"%s %s" % (pname, mark): normal(rect)
                for pname, _e in (RRECT_PAGES if name == "rrect"
                                  else CROP_PAGES)
                for mark, _s, rect, _rd, _ap, _x in RRECT_MARKS}
    if name in ("nord", "nord-oc"):
        return {"%s %s" % (pname, mark): normal(rect)
                for pname in ("r0", "r90")
                for mark, _s, rect, _ap, _x in NORD_MARKS}
    if name == "indirect":
        return {"an indirect rect": normal((100, 600, 200, 660)),
                "an indirect number": normal((100, 500, 200, 560)),
                "a plain neighbour": normal((300, 500, 400, 560))}
    if name == "shapes":
        return {"five numbers": normal((100, 600, 200, 660)),
                "a name in it": normal((300, 0, 400, 660)),
                "a null in it": normal((100, 0, 400, 560)),
                "three numbers": normal((100, 400, 200)),
                "an array in it": normal(()),
                "a number for a rect": (0, 0, 0, 0),
                "no rect": (0, 0, 0, 0),
                "a plain note": normal((300, 400, 320, 420))}
    if name == "icons":
        want = {"unknown subtype": None, "no subtype": None}
        for size in (10, 18, 20, 24, 40):
            for column, kind in enumerate(ICON_KINDS):
                x, y = 20 + 100 * column, 100 + size * 3
                want["%s no /AP %d pt" % (kind, size)] = normal(
                    (x, y, x + size, y + size))
        return want
    if name == "every":
        want = {}
        for pname in ("p0", "p1"):
            count, top = 0, 20
            for kind in EVERY_KINDS:
                for ap in ("ap", "noap"):
                    for rd in ("nord", "rd"):
                        x = 20 + (count % 4) * 140
                        if count % 4 == 0 and count:
                            top += 6
                        count += 1
                        want["%s %s %s %s" % (pname, kind, ap, rd)] = (
                            normal((x, top, x + 100, top + 5))
                            if kind in BOXED or kind in MARKUP else None)
        return want
    return None


def rule_rows(name, version, marks):
    """RT10 on one tool's read of fixture `name`: the places, and which
    marks there are -- never the rects, which are each tool's own page."""
    want = expected(name)
    if want is None:
        return
    got = {a.contents: a for a in marks.values()}
    bad = []
    for contents, place in want.items():
        annot_ = got.get(contents)
        if place is None:
            if annot_ is not None:
                bad.append((contents, "read", annot_.rects))
            continue
        # getattr: a code base without places fails here, not raises.
        places = getattr(annot_, "place", None) or ()
        if annot_ is None or len(annot_.rects) != 1 or len(places) != 1 \
                or any(abs(x - y) > 1e-3 for x, y in zip(places[0], place)):
            bad.append((contents, annot_ and places, place))
    check("RT10 %s on %s: every mark has its /Rect's or quad's place, as "
          "written (%d marks)" % (name, version, len(want)), not bad,
          repr(bad[:4]))
    if name == "every" and version == "1.23.10":
        # The one band R-RECT draws itself: 3D and RichMedia, which
        # getRect() refuses on 1.23.10, at their place through the page.
        off = []
        for contents, place in want.items():
            annot_ = got.get(contents)
            if contents.split()[1] not in ("3D", "RichMedia") \
                    or annot_ is None:
                continue
            ctm = PAGE_CTM["r0" if contents.startswith("p0") else "every p1"]
            if len(annot_.rects) != 1 or any(
                    abs(x - y) > 1e-3
                    for x, y in zip(annot_.rects[0], through(place, ctm))):
                off.append((contents, annot_.rects))
        check("RT10 every on 1.23.10: 3D and RichMedia are drawn at their "
              "/Rect through the page's transform", not off and len(
                  [c for c in want if c.split()[1] in ("3D", "RichMedia")])
              == 16, repr(off[:3]))


# ------------------------------------------- RT11: additions across tools

# The file's raw annotations, by an instrument of the probe's own (never
# readMark): page, subtype, contents, /Rect and /QuadPoints as written.
RAW_JS = r"""
var d = Document.openDocument(scriptArgs[0]);
for (var i = 0; i < d.countPages(); i++) {
	var arr = d.findPage(i).get("Annots");
	if (!arr || !arr.isArray()) continue;
	for (var j = 0; j < arr.length; j++) {
		var o = arr.get(j).resolve();
		var q = o.get("QuadPoints"), r = o.get("Rect");
		print("RAW\t" + i + "\t" + o.get("Subtype") + "\t" +
		      JSON.stringify(String(o.get("Contents"))) + "\t" +
		      (r ? r.toString() : "") + "\t" + (q ? q.toString() : ""));
	}
}
"""


def raw_marks(pdf):
    """[(page, subtype, contents, rect numbers, quad numbers)] of `pdf`."""
    rc, out, err = REAL._run_js(RAW_JS, pdf)
    if rc != 0:
        raise RuntimeError("raw dump: %r %r" % (rc, err[-300:]))
    got = []
    for line in out.splitlines():
        if line.startswith("RAW\t"):
            _t, page, sub, contents, rect, quads = line.split("\t", 5)
            numbers = [[float(v) for v in t.strip("[]").split()] if t.strip()
                       else [] for t in (rect, quads)]
            got.append((int(page), sub.lstrip("/"), json.loads(contents),
                        numbers[0], numbers[1]))
    return got


ADD_PAGES = [p for p in RRECT_PAGES if p[0] in ("r0", "r90", "uu2", "offset")] \
    + CROP_PAGES
HIGHLIGHT_AT = (100.0, 100.0, 200.0, 130.0)     # on the page he sees
NOTE_AT = (300.0, 300.0, 318.0, 318.0)


def to_place(rect, ctm):
    """The probe's own inverse: a page rect back through `ctm`."""
    a, b, c, d, e, f = ctm
    det = a * d - b * c
    points = [(rect[0], rect[1]), (rect[2], rect[1]), (rect[0], rect[3]),
              (rect[2], rect[3])]
    xs = [(d * (x - e) - c * (y - f)) / det for x, y in points]
    ys = [(-b * (x - e) + a * (y - f)) / det for x, y in points]
    return (min(xs), min(ys), max(xs), max(ys))


def tab(tool, pdf):
    """A Viewer of `pdf` under `tool`, laid out by that tool's geometry."""
    from PdfPane.core.layout import Layout
    from buffer_view import BufferView      # the harness's tab view

    class Tab(BufferView):
        """A tab with its file and the scratch flag (save_text_probe's)."""

        def __init__(self, path):
            BufferView.__init__(self)
            self.path, self.scratch = path, True

        def file_name(self):
            return self.path

        def name(self):
            return os.path.basename(self.path)

        def set_scratch(self, flag):
            self.scratch = flag

        def is_scratch(self):
            return self.scratch

        def is_dirty(self):
            return not self.scratch
    viewer = V.Viewer(Tab(pdf), pdf, tool)
    viewer.layout = Layout(tool.geometry(pdf), chrome=24.0)
    return viewer


def addition_rows(a_version, b_version, pdf):
    """RT11: tool A's tab makes a Highlight and a Text on every page; tool
    B's tab takes them back from the mirror (_load_pending) and writes
    them (write_pending)."""
    made = tab(TOOLS[a_version], pdf)
    for page in range(len(ADD_PAGES)):
        made.add_pending(R.PageAnnotation(page, "Highlight", [HIGHLIGHT_AT],
                                          "", (1.0, 0.8, 0.0)))
        made.add_pending(R.PageAnnotation(page, "Text", [NOTE_AT],
                                          "note p%d" % page, (1.0, 1.0, 0.0)))
    items = json.loads(json.dumps(made.view.settings().get("pdf_pane_pending")))
    written = os.path.join(ROOT, "work", "added.pdf")
    shutil.copy(pdf, written)
    taken = tab(TOOLS[b_version], written)
    taken.view.settings().set("pdf_pane_pending", items)
    taken._load_pending()
    tag = "made on %s, written by %s" % (a_version, b_version)
    drawn = []
    for mark in taken.pending:
        pname = ADD_PAGES[mark.annot.page][0]
        at = HIGHLIGHT_AT if mark.annot.kind == "Highlight" else NOTE_AT
        want = through(to_place(at, page_ctm(pname, a_version)),
                       page_ctm(pname, b_version))
        if any(abs(x - y) > 1e-3 for x, y in zip(mark.annot.rects[0], want)):
            drawn.append((pname, mark.annot.kind, mark.annot.rects[0], want))
    check("RT11 %s: B draws each restored addition on its own page" % tag,
          len(taken.pending) == 2 * len(ADD_PAGES) and not drawn,
          repr((len(taken.pending), drawn[:3])))
    V.write_pending(TOOLS[b_version], written, None, taken.pending,
                    "RT Tester", "keep", w1=False)
    bad = placed_as_made(written, a_version)
    check("RT11 %s: each Highlight's /QuadPoints are where he made it, in "
          "the PDF's own space, and each Text's /Rect holds its centre"
          % tag, not bad, repr(bad[:3]))
    # The same marks written by B straight from A's tab, no restore between
    # (a save whose tool is not the tab's): only their places can say
    # where he made them, since their rects are A's page.
    direct = os.path.join(ROOT, "work", "direct.pdf")
    shutil.copy(pdf, direct)
    V.write_pending(TOOLS[b_version], direct, None, made.pending,
                    "RT Tester", "keep", w1=False)
    bad = placed_as_made(direct, a_version)
    check("RT11 %s, from A's tab: each mark is where he made it" % tag,
          not bad, repr(bad[:3]))


def placed_as_made(written, a_version):
    """What of the additions in `written` (one Highlight and one Text a
    page, made on A's page) is not where he made them."""
    raw = raw_marks(written)
    bad = []
    for page, (pname, _e) in enumerate(ADD_PAGES):
        want = to_place(HIGHLIGHT_AT, page_ctm(pname, a_version))
        quads = [q for p, sub, _c, _r, q in raw
                 if p == page and sub == "Highlight"]
        got = (min(quads[0][0::2]), min(quads[0][1::2]), max(quads[0][0::2]),
               max(quads[0][1::2])) if len(quads) == 1 else None
        if got is None or any(abs(x - y) > 1e-3 for x, y in zip(got, want)):
            bad.append((pname, "Highlight", got, want))
        # A Text's icon is sized by the tool that writes it (row 1580: by
        # /UserUnit; 1.23.10 and 1.28.5 differently), as in any save: its
        # /Rect holds the centre of where he made it.
        made_at = to_place(NOTE_AT, page_ctm(pname, a_version))
        centre = ((made_at[0] + made_at[2]) / 2, (made_at[1] + made_at[3]) / 2)
        rects = [normal(r) for p, sub, _c, r, _q in raw
                 if p == page and sub == "Text"]
        if len(rects) != 1 or not (
                rects[0][0] <= centre[0] <= rects[0][2]
                and rects[0][1] <= centre[1] <= rects[0][3]):
            bad.append((pname, "Text", rects, centre))
    return bad


def blank(path):
    return write_pdf(path, [("/MediaBox [0 0 612 792]", [])])


MKKINDS_JS = r"""
var doc = Document.openDocument(scriptArgs[0]);
var page = doc.loadPage(0);
function fin(a, col, who, text, noap) {
  a.setColor(col); a.setAuthor(who); a.setContents(text);
  a.update();
  if (noap) a.getObject().delete("AP");
}
var q = function (x, y) { return [x, y + 12, x + 80, y + 12, x, y, x + 80, y]; };
var a;
a = page.createAnnotation("Underline"); a.setQuadPoints([q(72, 700)]); fin(a, [0, 0, 1], "U. Nder", "an underline");
a = page.createAnnotation("StrikeOut"); a.setQuadPoints([q(72, 680)]); fin(a, [1, 0, 0], "S. Trike", "a strike");
a = page.createAnnotation("Squiggly"); a.setQuadPoints([q(72, 660)]); fin(a, [0.5], "Grey Person", "a grey squiggle");
a = page.createAnnotation("Highlight"); a.setQuadPoints([q(72, 640), q(72, 625)]); fin(a, [0, 1, 1, 0], "C. Myk", "two-line cmyk highlight");
a = page.createAnnotation("Square"); a.setRect([300, 600, 360, 640]); fin(a, [0, 0.5, 0], "Sq", "a square");
a = page.createAnnotation("Circle"); a.setRect([380, 600, 440, 640]); fin(a, [0.2, 0.2, 0.8], "Ci", "a circle", true);
a = page.createAnnotation("Line"); a.setLine([300, 560], [440, 580]); fin(a, [0, 0, 0], "Li", "a line");
a = page.createAnnotation("Ink"); a.setInkList([[[300, 500], [320, 520], [340, 505]]]); fin(a, [1, 0, 1], "In", "an ink stroke");
a = page.createAnnotation("FreeText"); a.setRect([72, 500, 250, 530]); a.setDefaultAppearance("Helv", 12, [0]); fin(a, [1, 1, 1], "Fr", "free text here");
a = page.createAnnotation("Stamp"); a.setRect([300, 420, 420, 470]); a.setIcon("Approved"); fin(a, [1, 0, 0], "St", "approved");
a = page.createAnnotation("Text"); a.setRect([480, 700, 498, 718]); fin(a, [1, 1, 0], "No AP", "a note without appearance", true);
a = page.createAnnotation("Polygon"); a.setVertices([[300, 380], [360, 400], [330, 350]]); fin(a, [0, 0.6, 0.6], "Po", "a polygon");
a = page.createAnnotation("Text"); a.setRect([480, 660, 498, 678]); fin(a, [1, 1, 0], "Ünï cødé ✓", "unicode: Grüße — ✓ 漢字");
doc.save(scriptArgs[1], "incremental");
print("OK");
"""

MKROT_JS = r"""
var doc = Document.openDocument(scriptArgs[0]);
doc.findPage(0).put("Rotate", 90);
var page = doc.loadPage(0);
var a = page.createAnnotation("Square"); a.setRect([100, 100, 200, 160]); a.setColor([1, 0, 0]); a.setAuthor("Rot"); a.setContents("rotated square"); a.update();
a.getObject().put("RD", [1, 2, 3, 4]);
var b = page.createAnnotation("Circle"); b.setRect([250, 120, 330, 200]); b.setColor([0, 0, 1]); b.setAuthor("Rot"); b.setContents("rotated circle"); b.update();
b.getObject().put("RD", [6, 6, 6, 6]);
doc.save(scriptArgs[1], "incremental");
print("OK");
"""


def by_mutool(path, script):
    """`path` made by 1.23.10's own createAnnotation and update() on a
    blank page (the incremental save onto a copy of it)."""
    folder = os.path.dirname(path)
    js = os.path.join(folder, os.path.basename(path) + ".js")
    with open(js, "w", encoding="utf-8") as fh:
        fh.write(script)
    base = blank(path + ".blank.pdf")
    shutil.copy(base, path)
    subprocess.run(REAL.argv("mutool", "run", js, base, path),
                   capture_output=True, timeout=120, check=True)
    return path


def fixtures():
    folder = os.path.join(ROOT, "fixtures")
    os.makedirs(folder)

    def at(name):
        return os.path.join(folder, name + ".pdf")
    return {
        "verify": os.path.join(FIXT, "verify.pdf"),
        "outline+mark": os.path.join(FIXT, "eof", "outline+mark.pdf"),
        "repaired": os.path.join(FIXT, "eof", "pdfunite-verify+note.pdf"),
        "cut": os.path.join(FIXT, "eof", "rev2-cut75.pdf"),
        "kinds": by_mutool(at("kinds"), MKKINDS_JS),
        "rot": by_mutool(at("rot"), MKROT_JS),
        "rrect": make_rrect(at("rrect")),
        "crop": make_rrect(at("crop"), CROP_PAGES),
        "nord": make_nord(at("nord")),
        "nord-oc": make_nord(at("nord-oc"), layered=True),
        "indirect": make_indirect(at("indirect")),
        "every": make_every(at("every")),
        "icons": make_icons(at("icons")),
        "shapes": make_shapes(at("shapes")),
    }


# ----------------------------------------------------------------- the rows

def read(tool, pdf):
    got = tool.annotations(pdf)
    if isinstance(got, dict):
        got = [a for marks in got.values() for a in (marks or [])]
    return {(a.page, a.obj): a for a in got if a.obj}


def same(a, b):
    return (V.same_record(a, b)
            and S.note_text(a.contents) == S.note_text(b.contents))


def finite(marks):
    return all(math.isfinite(v) for a in marks.values() for r in a.rects
               for v in r)


def differ(x, y):
    """The keys whose marks two reads do not agree on."""
    return sorted(k for k in set(x) | set(y)
                  if k not in x or k not in y or not same(x[k], y[k]))


def shown(marks, keys):
    return [(k, marks.get(k) and (marks[k].kind, marks[k].rects))
            for k in keys[:3]]


def opsets(marks):
    """(name, apply_annotations keywords, the keys it touches)."""
    every = list(marks.values())
    yield "remove all", dict(removals=[(a, a.contents or "")
                                       for a in every]), set(marks)
    yield "edit all, keep", dict(edits=[
        (a, (a.contents or "") + " -- edited", a.contents or "")
        for a in every]), set(marks)
    yield "edit all, claim", dict(edits=[
        (a, "claimed text", a.contents or "") for a in every],
        claim=True), set(marks)
    first = {}
    for key in sorted(marks):
        first.setdefault(key[0], key)
    yield "edit the first of each page", dict(edits=[
        (marks[k], (marks[k].contents or "") + " -- one", marks[k].contents
         or "") for k in first.values()]), set(first.values())
    page = min(a.page for a in every) if every else 0
    yield "add 2", dict(additions=[
        R.PageAnnotation(page, "Highlight", [(72.0, 72.0, 200.0, 90.0)], "",
                         (1.0, 0.8, 0.0)),
        R.PageAnnotation(page, "Text", [(300.0, 100.0, 318.0, 118.0)],
                         "a new note", (1.0, 1.0, 0.0))]), set()


def outcome(done):
    if isinstance(done, BaseException):
        return ("raised", type(done).__name__)
    return ("wrote", sorted(done.removed), sorted(done.changed),
            len(done.added), sorted(map(str, done.orphans)))


def save(tool, src, ops, name):
    path = os.path.join(ROOT, "work", name)
    shutil.copy(src, path)
    try:
        done = tool.apply_annotations(path, author="RT Tester", **ops)
    except R.RendererError as error:
        if interop.down(error):
            raise
        done = error
    return path, done


def sha(path, size=None):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read() if size is None
                              else fh.read(size)).hexdigest()


def pending(marks, opname):
    """The tab's ops on its read (restore_probe): a removal or a note edit
    of every mark, with its base."""
    made = []
    for annot_ in marks.values():
        base = S.note_text(annot_.contents)
        if opname == "remove all":
            made.append(V.PendingMark("remove", annot_, base=base))
        else:
            made.append(V.PendingMark("note", annot_, (annot_.contents or "")
                                      + " -- edited", base=base))
    return made


def through_the_mirror(made):
    """The session boundary: the mirror's plain form, through JSON (as the
    view's settings keep it), and back."""
    stored = json.loads(json.dumps([V.mark_to_item(m) for m in made]))
    return [V.mark_from_item(item) for item in stored]


def write(tool, src, marks, name):
    path = os.path.join(ROOT, "work", name)
    shutil.copy(src, path)
    try:
        done = V.write_pending(tool, path, None, marks, "RT Tester", "keep",
                               w1=False)[3]
    except R.RendererError as error:
        if interop.down(error):
            raise
        return ("raised", type(error).__name__)
    return ("wrote", sorted(done.removed), sorted(done.changed),
            sorted(map(str, done.orphans)))


def rows(name, src, a_version, b_version, reads):
    """RT2-RT8 for tool A reading and tool B writing `src`."""
    tool_a, tool_b = TOOLS[a_version], TOOLS[b_version]
    read_a, read_b = reads[a_version], reads[b_version]
    size = os.path.getsize(src)
    direction = "%s / read %s, write %s" % (name, a_version, b_version)
    for opname, ops, touched in opsets(read_a):
        control_ops = {n: o for n, o, _t in opsets(read_b)}[opname]
        tag = "%s / %s" % (direction, opname)
        mixed_path, mixed = save(tool_b, src, ops, "mixed.pdf")
        _c, control = save(tool_b, src, control_ops, "control.pdf")
        got, want = outcome(mixed), outcome(control)
        say("   %s: mixed %s | control %s" % (tag, got, want))
        check("RT2 %s: K-OPS" % tag, got == want and want[0] == "wrote"
              and not want[-1], repr((got, want)))
        if isinstance(mixed, BaseException):
            continue
        check("RT6 %s: K-HEAD" % tag, sha(mixed_path, size) == sha(src))
        after_a, after_b = read(tool_a, mixed_path), read(tool_b, mixed_path)
        bad = differ(after_a, after_b)
        check("RT4 %s: K-AFTER" % tag, not bad and finite(after_a),
              repr(shown(after_a, bad) + shown(after_b, bad)))
        booked = {(r.page, r.obj): r for r in mixed.records}
        for who, after in (("A", after_a), ("B", after_b)):
            bad = [k for k, r in booked.items()
                   if k not in after or not same(r, after[k])]
            check("RT3 %s: K-BOOK, %s's next read" % (tag, who), not bad,
                  repr([(k, booked[k].rects, after.get(k) and after[k].rects)
                        for k in bad[:3]]))
            before = reads[a_version if who == "A" else b_version]
            kept = [k for k in before if k not in touched]
            bad = [k for k in kept if k not in after
                   or not same(before[k], after[k])]
            check("RT5 %s: K-KEEP, %s reads the %d untouched marks as "
                  "before" % (tag, who, len(kept)), not bad,
                  repr([(k, before[k].rects, after.get(k)
                         and after[k].rects) for k in bad[:3]]))
    for opname in ("remove all", "edit all"):
        tag = "%s / restored %s" % (direction, opname)
        restored = through_the_mirror(pending(read_a, opname))
        unfit = [(m.annot.page, m.annot.obj) for m in restored
                 if (m.annot.page, m.annot.obj) not in read_b
                 or not V.same_record(m.annot,
                                      read_b[(m.annot.page, m.annot.obj)])]
        check("RT7 %s: R-FIT" % tag, not unfit, repr(unfit[:4]))
        # The same on B's tab: the mirror restored (_load_pending), then
        # B's read lands (_deliver_annots, whose _validate_marks hides an op
        # that does not fit): no op hidden, each drawn where B draws its mark.
        tab_b = tab(tool_b, src)
        tab_b.view.settings().set("pdf_pane_pending", json.loads(json.dumps(
            [V.mark_to_item(m) for m in pending(read_a, opname)])))
        tab_b._load_pending()
        tab_b._deliver_annots(list(read_b.values()), None)
        hidden = [(m.annot.page, m.annot.obj) for m in tab_b.pending
                  if m.stale]
        drawn = [(m.annot.page, m.annot.obj) for m in tab_b.pending
                 if not m.stale and (m.annot.page, m.annot.obj) in read_b
                 and m.annot.rects != read_b[(m.annot.page,
                                               m.annot.obj)].rects]
        check("RT7 %s, on B's tab: no op hidden, each drawn where B draws "
              "its mark" % tag, len(tab_b.pending) == len(read_a)
              and not hidden and not drawn,
              repr((len(tab_b.pending), hidden[:3], drawn[:3])))
        got = write(tool_b, src, restored, "mixed.pdf")
        want = write(tool_b, src, pending(read_b, opname), "control.pdf")
        say("   %s: B's flush %s | control %s" % (tag, got, want))
        check("RT8 %s: R-FLUSH" % tag, got == want and want[0] == "wrote"
              and not want[-1], repr((got, want)))


def legacy_rows(name, src, version, marks):
    """RT12: mirror items from before places (no "place"), on the tool that
    read them: every edit and removal written, nothing orphaned (they are
    matched by their rects, as on master)."""
    for opname in ("remove all", "edit all"):
        items = json.loads(json.dumps([V.mark_to_item(m)
                                       for m in pending(marks, opname)]))
        for item in items:
            item.pop("place", None)
        got = write(TOOLS[version], src,
                    [V.mark_from_item(item) for item in items], "legacy.pdf")
        check("RT12 %s on %s / %s from before places: all written, no "
              "orphan" % (name, version, opname), got[0] == "wrote"
              and not got[-1] and len(got[1]) + len(got[2]) == len(marks),
              repr(got))


#: V1's fixtures that both mutools refuse to add to: RT1 and RT13 only.
REFUSED = ("repaired", "cut")


def refusal(done):
    """What a refused save raised: its class and its save cause."""
    if isinstance(done, BaseException):
        return (type(done).__name__, getattr(done, "save_cause", None))
    return ("wrote",)


def refused_rows(name, src, a_version, b_version, reads):
    """RT13 for tool A reading and tool B writing `src`, a file neither
    tool adds to: the mixed save is refused as the control is."""
    tool_b = TOOLS[b_version]
    read_a, read_b = reads[a_version], reads[b_version]
    for opname, ops, _t in opsets(read_a):
        control_ops = {n: o for n, o, _t in opsets(read_b)}[opname]
        tag = "%s / read %s, write %s / %s" % (name, a_version, b_version,
                                               opname)
        mixed_path, mixed = save(tool_b, src, ops, "mixed.pdf")
        control_path, control = save(tool_b, src, control_ops,
                                     "control.pdf")
        got, want = refusal(mixed), refusal(control)
        say("   %s: mixed %s | control %s" % (tag, got, want))
        check("RT13 %s: refused as the control is, RepairedFile, cause "
              "'repaired'; the file as it was" % tag,
              got == want == ("RepairedFile", "repaired")
              and sha(mixed_path) == sha(control_path) == sha(src),
              repr((got, want)))


def fixture_rows(name, src):
    reads = {version: read(tool, src) for version, tool in TOOLS.items()}
    say("== %s: %s" % (name, ", ".join("%s %d marks" % (v, len(m))
                                        for v, m in reads.items())))
    if name in REFUSED:
        bad = differ(reads["1.23.10"], reads["1.28.5"])
        check("RT1 %s: K-READ" % name, not bad and all(
            finite(m) for m in reads.values()) and all(reads.values()),
            repr(shown(reads["1.23.10"], bad) + shown(reads["1.28.5"], bad)))
        for a_version, b_version in (("1.23.10", "1.28.5"),
                                     ("1.28.5", "1.23.10")):
            refused_rows(name, src, a_version, b_version, reads)
        return
    for version, marks in reads.items():
        rule_rows(name, version, marks)
        legacy_rows(name, src, version, marks)
    bad = differ(reads["1.23.10"], reads["1.28.5"])
    check("RT1 %s: K-READ" % name, not bad and all(
        finite(m) for m in reads.values()),
        repr(shown(reads["1.23.10"], bad) + shown(reads["1.28.5"], bad)))
    for a_version, b_version in (("1.23.10", "1.28.5"),
                                 ("1.28.5", "1.23.10")):
        rows(name, src, a_version, b_version, reads)


def controls(fixture_paths, versions):
    """RT9: the instrument sees a difference, and the same tool on both
    sides is green."""
    src = fixture_paths["verify"]
    marks = read(REAL, src)
    first = next(iter(marks.values()))
    moved = R.PageAnnotation(first.page, first.kind,
                             [(r[0] + 1.0, r[1], r[2], r[3])
                              for r in first.rects],
                             first.contents, first.colour, first.author,
                             first.when, obj=first.obj, record=first.record)
    check("RT9 [instrument] a rect moved by 1 pt fails same_record",
          not V.same_record(first, moved))
    for version in versions:
        doctored = R.PageAnnotation(
            first.page, first.kind, first.rects, first.contents,
            first.colour, first.author, first.when, obj=first.obj,
            record=(first.record[0], "Someone Else", first.record[2]))
        _p, done = save(TOOLS[version], src, dict(
            removals=[(doctored, first.contents or "")]), "doctored.pdf")
        check("RT9 [instrument] an op against a doctored record is "
              "orphaned by %s" % version, not isinstance(done, BaseException)
              and not done.removed and bool(done.orphans), outcome(done))
        failed = len(FAIL)
        for name in ("kinds", "nord", "rrect"):
            same_src = fixture_paths[name]
            reads = {version: read(TOOLS[version], same_src)}
            with contextlib.redirect_stdout(io.StringIO()):
                rows(name, same_src, version, version, reads)
        mine = FAIL[failed:]
        del FAIL[failed:]
        check("RT9 [instrument] with %s on both sides every row is green "
              "(kinds, nord, rrect)" % version, not mine, repr(mine[:3]))


def additions(versions):
    """RT11 for every pair of `versions` (A makes, B writes); a pair
    needing the absent 1.28.5 prints NOT RUN."""
    pdf = write_pdf(os.path.join(ROOT, "addx.pdf"),
                    [(entries, []) for _n, entries in ADD_PAGES])
    for version in versions:
        # The hand-over's boxes (_CARRY, through JSON, PageBox(*row) as the
        # carried load builds them) keep each page's transform: after a
        # plugin reload a new addition still gets its place.
        laid = tab(TOOLS[version], pdf)
        boxes_of = dict(V._CARRY)["boxes"]
        carried = [R.PageBox(*row)
                   for row in json.loads(json.dumps(boxes_of(laid)))]
        check("RT11 the hand-over's pages on %s keep their transforms"
              % version, [b.ctm for b in carried]
              == [b.ctm for b in laid.layout.boxes]
              and all(b.ctm for b in carried),
              repr([b.ctm for b in carried][:3]))
    for a_version in ("1.23.10", "1.28.5"):
        for b_version in ("1.23.10", "1.28.5"):
            tag = "made on %s, written by %s" % (a_version, b_version)
            if a_version not in versions or b_version not in versions:
                say("RT11 %s: NOT RUN (no mutool 1.28.5; PDFPANE_MUTOOL_WIN "
                    "unset)" % tag)
                NOT_RUN.append("RT11 " + tag)
                continue
            failed = len(FAIL)
            try:
                addition_rows(a_version, b_version, pdf)
            except Exception as error:
                if interop.down(error):
                    del FAIL[failed:]
                    say("RT11 %s: NOT RUN (interop down) %r" % (tag, error))
                    INTEROP_DOWN.append("RT11 " + tag)
                else:
                    traceback.print_exc()
                    check("RT11 %s ran to its end" % tag, False, repr(error))


def main():
    os.makedirs(os.path.join(ROOT, "work"))
    paths = fixtures()
    wanted = [a for a in sys.argv[1:] if a in paths]
    win = win_mupdf()
    say("1.23.10: %r" % (REAL.tools.get("mutool"),))
    if win is None:
        for name in paths:
            if not wanted or name in wanted:
                say("RT1-RT8 %s: NOT RUN (no mutool 1.28.5; "
                    "PDFPANE_MUTOOL_WIN unset)" % name)
                NOT_RUN.append(name)
                if name in REFUSED:
                    continue
                marks = read(REAL, paths[name])
                rule_rows(name, "1.23.10", marks)
                legacy_rows(name, paths[name], "1.23.10", marks)
        controls(paths, ["1.23.10"])
        additions(["1.23.10"])
    else:
        TOOLS["1.28.5"] = win
        for name, src in paths.items():
            if wanted and name not in wanted:
                continue
            failed = len(FAIL)
            try:
                fixture_rows(name, src)
            except Exception as error:
                if interop.down(error):
                    del FAIL[failed:]
                    say("RT1-RT8 %s: NOT RUN (interop down) %r"
                        % (name, error))
                    INTEROP_DOWN.append(name)
                else:
                    traceback.print_exc()
                    check("RT %s ran to its end" % name, False, repr(error))
        try:
            controls(paths, ["1.23.10", "1.28.5"])
        except Exception as error:
            if not interop.down(error):
                raise
            say("RT9 1.28.5: NOT RUN (interop down) %r" % (error,))
            INTEROP_DOWN.append("RT9")
        additions(["1.23.10", "1.28.5"])
    say()
    if NOT_RUN:
        say("NOT RUN (no mutool 1.28.5; PDFPANE_MUTOOL_WIN unset): %d "
            "row set(s): %s" % (len(NOT_RUN), ", ".join(NOT_RUN)))
    if INTEROP_DOWN:
        say("NOT RUN (interop down): %s" % ", ".join(INTEROP_DOWN))
    say("RESULT: %s" % ("PASS" if not FAIL else "FAIL -- %d: %s" % (
        len(FAIL), "; ".join(FAIL))))
    return 1 if FAIL else 0


if __name__ == "__main__":
    try:
        code = main()
    finally:
        shutil.rmtree(ROOT, ignore_errors=True)
    sys.exit(code)

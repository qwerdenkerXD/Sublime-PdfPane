"""Generated destination fixtures for the precise-jumps rows (design rev 2.1,
~/.claude-scratch/pdfpane/precise-jumps/design.md; measured on both mutools,
probe/lin-*.txt and win-*.txt there).

    dests.pdf       6 pages: plain, CropBox, /Rotate 90, 180, 270+crop, an
                    offset MediaBox; every destination type in a name tree,
                    one link and one outline item per target (a blue cross
                    at PDF (100,600) and (300,300) on each page)
    dests-dict.pdf  the same names in a PDF 1.1 catalog /Dests dictionary
    foreign.pdf     links and outline items whose destinations name a page
                    object outside the page tree (pdfunite's case), on an
                    upright and a /Rotate 90 page, beside real page-0 ones

write_all(folder) writes them and returns {name: path}.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mkpdf                                    # noqa: E402


def _mark(x, y, label):
    # a 4 pt cross at (x, y) and the label's baseline at (x+3, y-10)
    return ("0 0 1 RG 0.5 w %g %g m %g %g l S %g %g m %g %g l S BT /F1 9 Tf "
            "%g %g Td (%s) Tj ET\n" % (x - 4, y, x + 4, y, x, y - 4, x, y + 4,
                                       x + 3, y - 10, label))


def dests(path, dict_mode=False):
    FONT = {900: "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"}
    RES = "/Font << /F1 900 0 R >>"
    mark = _mark

    pages = [
        {"media": "0 0 612 792"},                                     # 0 plain
        {"media": "0 0 612 792", "extra": "/CropBox [72 144 540 720]"},  # 1 cropped
        {"media": "0 0 612 792", "extra": "/Rotate 90"},              # 2
        {"media": "0 0 612 792", "extra": "/Rotate 180"},             # 3
        {"media": "0 0 612 792", "extra": "/Rotate 270 /CropBox [72 144 540 720]"},  # 4
        {"media": "100 200 712 992"},                                  # 5 offset origin
    ]
    for i, pg in enumerate(pages):
        pg["res"] = RES
        ox, oy = (100, 200) if i == 5 else (0, 0)
        pg["content"] = mark(100 + ox, 600 + oy, "P%d@100,600" % i) + mark(300 + ox, 300 + oy, "P%d@300,300" % i)
    P = [3 + 2 * i for i in range(len(pages))]   # page object numbers

    def ref(i):
        return "%d 0 R" % P[i]

    dests = {
        "xyz_full": "[%s /XYZ 100 600 2]" % ref(0),
        "xyz_nullzoom": "[%s /XYZ 100 600 null]" % ref(0),
        "xyz_zoom0": "[%s /XYZ 100 600 0]" % ref(0),
        "xyz_nullx": "[%s /XYZ null 600 null]" % ref(0),
        "xyz_nully": "[%s /XYZ 100 null null]" % ref(0),
        "xyz_allnull": "[%s /XYZ null null null]" % ref(0),
        "xyz_short": "[%s /XYZ]" % ref(0),
        "xyz_above": "[%s /XYZ 100 900 null]" % ref(0),
        "xyz_below": "[%s /XYZ 100 -50 null]" % ref(0),
        "fit": "[%s /Fit]" % ref(0),
        "fith": "[%s /FitH 500]" % ref(0),
        "fith_null": "[%s /FitH null]" % ref(0),
        "fitv": "[%s /FitV 200]" % ref(0),
        "fitr": "[%s /FitR 100 300 400 500]" % ref(0),
        "fitb": "[%s /FitB]" % ref(0),
        "fitbh": "[%s /FitBH 450]" % ref(0),
        "fitbv": "[%s /FitBV 150]" % ref(0),
        "bogus_type": "[%s /Foo 1 2]" % ref(0),
        "intpage": "[2 /XYZ 100 600 null]",
        "crop_xyz": "[%s /XYZ 100 600 null]" % ref(1),
        "crop_above": "[%s /XYZ 50 750 null]" % ref(1),
        "crop_below": "[%s /XYZ 600 100 null]" % ref(1),
        "crop_fith": "[%s /FitH 600]" % ref(1),
        "rot90_xyz": "[%s /XYZ 100 600 null]" % ref(2),
        "rot90_fith": "[%s /FitH 600]" % ref(2),
        "rot90_fitv": "[%s /FitV 100]" % ref(2),
        "rot180_xyz": "[%s /XYZ 100 600 null]" % ref(3),
        "rot270crop_xyz": "[%s /XYZ 100 600 null]" % ref(4),
        "offset_xyz": "[%s /XYZ 200 800 null]" % ref(5),
        "dictform": "<< /D [%s /XYZ 100 600 null] >>" % ref(0),
    }
    names = sorted(dests)
    extra = dict(FONT)
    num = 1000
    name_tree = []
    for name in names:
        extra[num] = dests[name]
        name_tree.append("(%s) %d 0 R" % (name, num))
        num += 1
    extra[num] = "<< /Names [%s] >>" % " ".join(name_tree)
    dests_tree = num; num += 1
    # old-style catalog /Dests: one name only reachable there
    extra[num] = "<< /olddict [%s /XYZ 300 300 null] >>" % ref(3)
    old = num; num += 1

    # link targets: (label, action-or-dest text)
    targets = [("named:" + n, "/Dest (%s)" % n) for n in names]
    targets += [
        ("nameobj:olddict", "/Dest /olddict"),
        ("goto-string:fith", "/A << /S /GoTo /D (fith) >>"),
        ("explicit:rot90", "/Dest [%s /XYZ 100 600 null]" % ref(2)),
        ("explicit:fitr1", "/Dest [%s /FitR 100 300 400 500]" % ref(1)),
        ("dangling", "/Dest (no.such.dest)"),
        ("uri", "/A << /S /URI /URI (https://example.org/x) >>"),
        ("uri-hash", "/A << /S /URI /URI (#page=3) >>"),
        ("uri-hash-past", "/A << /S /URI /URI (#page=40) >>"),
        ("gotor", "/A << /S /GoToR /F (other.pdf) /D [0 /XYZ 100 600 null] >>"),
        ("gotor-named", "/A << /S /GoToR /F (other.pdf) /D (sec.1) >>"),
        ("launch", "/A << /S /Launch /F (other.pdf) >>"),
        ("named-next", "/A << /S /Named /N /NextPage >>"),
        ("javascript", "/A << /S /JavaScript /JS (app.alert(1)) >>"),
        ("noaction", ""),
    ]
    annots = []
    for k, (label, body) in enumerate(targets):
        y = 780 - k * 16
        extra[num] = "<< /Type /Annot /Subtype /Link /Rect [20 %d 60 %d] /Border [0 0 0] %s /Contents (%s) >>" % (y - 12, y, body, label)
        annots.append(num); num += 1
    pages[0]["extra"] = pages[0].get("extra", "") + " /Annots [%s]" % " ".join("%d 0 R" % a for a in annots)

    # outline: one flat list, same targets
    first = num
    items = []
    for k, (label, body) in enumerate(targets):
        items.append(num); num += 1
    outlines = num; num += 1
    for k, (label, body) in enumerate(targets):
        links = "/Parent %d 0 R" % outlines
        if k > 0: links += " /Prev %d 0 R" % items[k - 1]
        if k < len(items) - 1: links += " /Next %d 0 R" % items[k + 1]
        extra[items[k]] = "<< /Title (%s) %s %s >>" % (label, links, body)
    extra[outlines] = "<< /Type /Outlines /First %d 0 R /Last %d 0 R /Count %d >>" % (items[0], items[-1], len(items))
    if dict_mode:
        # PDF 1.1: every name in the catalog's /Dests dictionary
        extra[old] = "<< %s /olddict [%s /XYZ 300 300 null] >>" % (" ".join("/%s %d 0 R" % (n, 1000 + i) for i, n in enumerate(names)), ref(3))
        cat = "/Dests %d 0 R /Outlines %d 0 R" % (old, outlines)
    else:
        cat = "/Names << /Dests %d 0 R >> /Outlines %d 0 R" % (dests_tree, outlines)
    mkpdf.build(path, pages, extra, catalog_extra=cat)


def foreign(path):
    FONT = {900: "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"}
    pages = [{"media": "0 0 612 792", "res": "/Font << /F1 900 0 R >>",
              "content": "BT /F1 12 Tf 72 700 Td (page %d) Tj ET" % i} for i in range(4)]
    pages[3]["extra"] = "/Rotate 90"
    P = [3, 5, 7, 9]
    extra = dict(FONT)
    # 950: a page object NOT in /Kids (what pdfunite leaves behind); 951 its contents
    extra[951] = "<< /Length 0 >>\nstream\n\nendstream"
    extra[950] = "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 951 0 R >>"
    targets = [
        ("explicit-foreign-dest", "/Dest [950 0 R /XYZ 72 600 null]"),
        ("explicit-foreign-goto", "/A << /S /GoTo /D [950 0 R /FitH 500] >>"),
        ("explicit-page0", "/Dest [3 0 R /XYZ 72 600 null]"),
        ("explicit-page2", "/Dest [7 0 R /XYZ 72 600 null]"),
        ("named-foreign", "/Dest (nf)"),
        ("named-page0", "/Dest (n0)"),
        # The same name again after a different one: the cached verdict is
        # the name's own (review R11b).
        ("named-foreign-again", "/Dest (nf)"),
        ("explicit-foreign-direct-dict", "/Dest [<< /Type /Page >> /Fit]"),
        ("explicit-int0", "/Dest [0 /Fit]"),
    ]
    extra[960] = "<< /Names [(n0) [3 0 R /XYZ 72 500 null] (nf) [950 0 R /XYZ 72 500 null]] >>"
    annots = []
    num = 1000
    for k, (label, body) in enumerate(targets):
        y = 760 - k * 30
        # a rotated-free page; rects in PDF space
        extra[num] = "<< /Type /Annot /Subtype /Link /Rect [300 %d 400 %d] /Border [0 0 0] %s /Contents (%s) >>" % (y - 20, y, body, label)
        annots.append(num); num += 1
    # a JS link first, which getLinks skips, to break any index pairing
    extra[num] = "<< /Type /Annot /Subtype /Link /Rect [20 20 40 40] /A << /S /JavaScript /JS (1) >> >>"
    annots.insert(0, num); num += 1
    pages[0]["extra"] = "/Annots [%s]" % " ".join("%d 0 R" % a for a in annots)
    # page 3 (/Rotate 90): one foreign and one real explicit link, to test the rect transform
    rot = []
    for k, body in enumerate(("/Dest [950 0 R /XYZ 72 600 null]", "/Dest [3 0 R /XYZ 72 600 null]")):
        extra[num] = "<< /Type /Annot /Subtype /Link /Rect [100 %d 300 %d] /Border [0 0 0] %s >>" % (500 - 40 * k, 520 - 40 * k, body)
        rot.append(num); num += 1
    pages[3]["extra"] += " /Annots [%s]" % " ".join("%d 0 R" % a for a in rot)
    # the outline (J8c): named foreign, named page 0, explicit foreign, explicit page 0, explicit page 2
    items = [("o-named-foreign", "/Dest (nf)"), ("o-named-page0", "/Dest (n0)"),
             ("o-explicit-foreign", "/Dest [950 0 R /XYZ 72 600 null]"),
             ("o-explicit-page0", "/Dest [3 0 R /XYZ 72 600 null]"),
             ("o-explicit-page2", "/Dest [7 0 R /XYZ 72 600 null]")]
    first = num; outl = num + len(items)
    for k, (t, body) in enumerate(items):
        links = "/Parent %d 0 R" % outl
        if k: links += " /Prev %d 0 R" % (first + k - 1)
        if k < len(items) - 1: links += " /Next %d 0 R" % (first + k + 1)
        extra[first + k] = "<< /Title (%s) %s %s >>" % (t, links, body)
    extra[outl] = "<< /Type /Outlines /First %d 0 R /Last %d 0 R /Count %d >>" % (first, first + len(items) - 1, len(items))
    mkpdf.build(path, pages, extra, catalog_extra="/Names << /Dests 960 0 R >> /Outlines %d 0 R" % outl)


def holes(path):
    """3 pages; the outline: A (p.1, XYZ top 692 -> y 100), Lost (a dangling
    name: a hole), B (p.3, XYZ top 400 -> y 392), C (p.3, y 592): the hole
    closes on p.3 at B's point (design rev 2.1 §4.3)."""
    font = {900: "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"}
    pages = [{"media": "0 0 612 792", "res": "/Font << /F1 900 0 R >>",
              "content": "BT /F1 12 Tf 72 700 Td (page %d) Tj ET" % i}
             for i in range(3)]
    items = [("A", "/Dest [3 0 R /XYZ 72 692 null]"),
             ("Lost", "/Dest (nosuch)"),
             ("B", "/Dest [7 0 R /XYZ 72 400 null]"),
             ("C", "/Dest [7 0 R /XYZ 72 200 null]")]
    extra = dict(font)
    first, outl = 1000, 1000 + len(items)
    for k, (title, body) in enumerate(items):
        links = "/Parent %d 0 R" % outl
        if k:
            links += " /Prev %d 0 R" % (first + k - 1)
        if k < len(items) - 1:
            links += " /Next %d 0 R" % (first + k + 1)
        extra[first + k] = "<< /Title (%s) %s %s >>" % (title, links, body)
    extra[outl] = ("<< /Type /Outlines /First %d 0 R /Last %d 0 R /Count %d >>"
                   % (first, first + len(items) - 1, len(items)))
    extra[990] = "<< /Names [(other) [3 0 R /Fit]] >>"
    mkpdf.build(path, pages, extra, catalog_extra=(
        "/Names << /Dests 990 0 R >> /Outlines %d 0 R" % outl))


def write_all(folder):
    paths = {name: os.path.join(folder, name + ".pdf")
             for name in ("dests", "dests-dict", "foreign", "holes")}
    holes(paths["holes"])
    dests(paths["dests"])
    dests(paths["dests-dict"], dict_mode=True)
    foreign(paths["foreign"])
    return paths

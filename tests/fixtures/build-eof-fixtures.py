#!/usr/bin/env python3
"""Rebuild the derived fixtures of tests/fixtures/eof/: the strict %%EOF rule
and what mutool does with a cut or repaired file (docs/PLAN.md, "EOF: one
rule for a complete PDF on disk").

    python3 tests/fixtures/build-eof-fixtures.py

Needs mutool only (1.23.10 measured); every annotation's date is fixed, so
a rerun gives the same bytes -- but for outline+mark.pdf and its 90 % cut:
mutool writes a fresh second /ID into an xref-stream file's append (its
length is fixed, so every size and cut point stays). The derived files:

base.pdf                 `mutool create`: one page of text.
rev1.pdf                 base.pdf + 1 note (an incremental save).
rev2.pdf                 rev1.pdf + a 3-note append (one incremental save,
                         longer than mutool's 1 KB startxref window).
rev2-cut75.pdf           rev2.pdf cut at 75 % of that append: no %%EOF at
                         its end, and mutool has to repair it (the previous
                         startxref lies farther back than 1,024 bytes).
outline+mark.pdf         outline.pdf + one mark (a note): an 882-byte append.
outline+mark-cut30.pdf   ... cut at 30, 60 and 90 % of that append (264, 529
outline+mark-cut60.pdf   and 793 bytes of it): no %%EOF at the end, and
outline+mark-cut90.pdf   mutool reads each without a repair, at the previous
                         revision (its startxref is within the last 1 KB).
verify+note-nines.pdf    verify.pdf + 1 note, its last startxref offset
                         overwritten with nines: ends with %%EOF, and mutool
                         has to repair it to read it.
verify+nul.pdf           verify.pdf + 4,096 NUL: ends with %%EOF after PDF
                         whitespace, and its startxref is past mutool's 1 KB
                         window, so mutool repairs it.

Committed as captured bytes, which this script does not touch (no
pdfunite, TeX or gs is needed at test time):

pdfunite-verify+note.pdf      pdfunite (poppler 24.02.0) of verify.pdf + 1
                              note: 70 pages, 6 annotations; ends with
                              %%EOF, and mutool repairs it (its trailer's
                              /Size is too small, poppler bug 106758).
pdfunite-outline+outline.pdf  pdfunite of outline.pdf twice: 6 pages, no
                              annotations; ends with %%EOF, repaired (the
                              print row's: nothing to bake).
pdfunite-hyperref+hyperref.pdf  pdfunite of hyperref.tex's PDF twice
                              (pdflatex, TeX Live 2023, SOURCE_DATE_EPOCH
                              1764057600; poppler 24.02.0): 4 pages, 6 link
                              annotations, none with /F -- so the print
                              rules hide each, and that write is a save
                              mutool refuses incrementally (C-L8); ends
                              with %%EOF, repaired.
luatex-midbuild.pdf           a LuaTeX run's PDF sampled mid-build: no
                              %%EOF.
lualatex-fatal-leftover.pdf   what a LuaLaTeX fatal error left: 13,043
                              bytes, no %%EOF, no pages.
lazy-p3obj-plus4.pdf          a 3-page file whose page 3 object's offset is
lazy-p3content-plus4.pdf      off by 4 (or its content stream's): mutool
                              repairs lazily, when it reaches that object --
                              a save of a mark on page 1 works.
verify-cutxref.pdf            verify.pdf cut at 115,811 of its 116,061
                              bytes, just before its last update's xref
                              stream: that update's plain objects are there,
                              its startxref is not; mutool repairs it, and
                              1.23.10 reads 5 annotations where 1.28.5 reads
                              13 (repaired-saveas WS-8: objects after the
                              first %%EOF; the attack's F2/F3).
lin+nul.pdf                   `mutool clean -l` of verify.pdf (linearized)
                              plus 4,096 NUL: repaired, a first-page %%EOF,
                              and no object after the second (WS-8's
                              linearized skip; the attack's F3).

The build checks the property each file is here for, so a mutool that
reads them differently fails here, not in a test that has quietly stopped
testing anything.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "eof")
OUTLINE = os.path.join(HERE, "outline.pdf")
VERIFY = os.path.join(HERE, "verify.pdf")

PAGE = b"%%MediaBox 0 0 300 300\nBT /F1 12 Tf 50 150 Td (hello) Tj ET\n"

# One incremental save of Text notes: (page, [x0, y0, x1, y1] in mutool's
# page space, y down, contents) each; the date fixed, so the bytes are the same every
# run.
NOTES_JS = r"""
var doc = Document.openDocument(scriptArgs[0]);
var spec = JSON.parse(scriptArgs[1]);
for (var i = 0; i < spec.length; i++) {
	var page = doc.loadPage(spec[i][0]);
	var a = page.createAnnotation("Text");
	a.setRect(spec[i][1]);
	a.setContents(spec[i][2]);
	a.setColor([1, 1, 0]);
	a.setModificationDate(new Date(Date.UTC(2026, 10, 25, 7, 33, 21)));
	a.update();
}
doc.save(scriptArgs[0], "incremental");
"""

REPAIR = re.compile(r"trying to repair broken xref|repairing PDF document",
                    re.I)


def mutool(*args):
    run = subprocess.run(["mutool"] + list(args), capture_output=True)
    if run.returncode != 0:
        sys.exit("mutool %s failed: %s" % (" ".join(args), run.stderr))
    return run.stderr.decode("utf-8", "replace")


def notes(path, spec):
    import json
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as fh:
        fh.write(NOTES_JS)
    try:
        mutool("run", fh.name, path, json.dumps(spec))
    finally:
        os.unlink(fh.name)


def ends_with_eof(path):
    with open(path, "rb") as fh:
        data = fh.read()
    return data.rstrip(b"\x00\t\n\x0c\r ").endswith(b"%%EOF")


def repairs(path):
    return bool(REPAIR.search(mutool("pages", path)))


def write(path, data):
    with open(path, "wb") as fh:
        fh.write(data)


def read(path):
    with open(path, "rb") as fh:
        return fh.read()


def need(ok, what):
    if not ok:
        sys.exit("build-eof-fixtures: %s" % what)


def cut(source, before, fraction, path):
    """`source` cut `fraction` of the way through the append it made onto
    a file of `before` bytes."""
    data = read(source)
    write(path, data[:before + int((len(data) - before) * fraction)])


def main():
    os.makedirs(OUT, exist_ok=True)
    at = lambda name: os.path.join(OUT, name)  # noqa: E731

    # The mutool create chain.
    with tempfile.TemporaryDirectory() as work:
        page = os.path.join(work, "page.txt")
        write(page, PAGE)
        mutool("create", "-o", at("base.pdf"), page)
    shutil.copyfile(at("base.pdf"), at("rev1.pdf"))
    notes(at("rev1.pdf"), [[0, [20, 260, 38, 278], "the first note"]])
    shutil.copyfile(at("rev1.pdf"), at("rev2.pdf"))
    notes(at("rev2.pdf"), [[0, [60, 260, 78, 278], "a second note"],
                           [0, [100, 260, 118, 278], "a third note"],
                           [0, [140, 260, 158, 278], "a fourth note"]])
    before = os.path.getsize(at("rev1.pdf"))
    cut(at("rev2.pdf"), before, 0.75, at("rev2-cut75.pdf"))

    # outline.pdf + one mark, and its cuts.
    shutil.copyfile(OUTLINE, at("outline+mark.pdf"))
    notes(at("outline+mark.pdf"),
          [[0, [100, 100, 118, 118], "x" * 40]])
    for percent in (30, 60, 90):
        cut(at("outline+mark.pdf"), os.path.getsize(OUTLINE),
            percent / 100.0, at("outline+mark-cut%d.pdf" % percent))

    # verify.pdf + 1 note, its startxref stale; verify.pdf + 4,096 NUL.
    shutil.copyfile(VERIFY, at("verify+note-nines.pdf"))
    notes(at("verify+note-nines.pdf"),
          [[0, [100, 700, 118, 718], "a note"]])
    data = read(at("verify+note-nines.pdf"))
    found = list(re.finditer(rb"startxref\s+(\d+)", data))
    need(found, "verify+note has no startxref")
    digits = found[-1].span(1)
    write(at("verify+note-nines.pdf"), data[:digits[0]]
          + b"9" * (digits[1] - digits[0]) + data[digits[1]:])
    write(at("verify+nul.pdf"), read(VERIFY) + b"\x00" * 4096)

    # The properties each file is here for.
    for name in ("base.pdf", "rev1.pdf", "rev2.pdf", "outline+mark.pdf"):
        need(ends_with_eof(at(name)) and not repairs(at(name)),
             "%s should end with %%EOF and read without a repair" % name)
    need(os.path.getsize(at("rev2.pdf")) - before > 1024 * 4 // 3,
         "the 3-note append should be long enough that its 75 % cut is "
         "past mutool's 1 KB window")
    need(not ends_with_eof(at("rev2-cut75.pdf"))
         and repairs(at("rev2-cut75.pdf")),
         "rev2-cut75.pdf should not end with %%EOF, and mutool repair it")
    for percent in (30, 60, 90):
        name = "outline+mark-cut%d.pdf" % percent
        need(not ends_with_eof(at(name)) and not repairs(at(name)),
             "%s should not end with %%EOF, and read without a repair"
             % name)
    for name in ("verify+note-nines.pdf", "verify+nul.pdf",
                 "pdfunite-verify+note.pdf", "pdfunite-outline+outline.pdf",
                 "pdfunite-hyperref+hyperref.pdf"):
        need(ends_with_eof(at(name)) and repairs(at(name)),
             "%s should end with %%EOF, and mutool repair it" % name)
    for name in ("luatex-midbuild.pdf", "lualatex-fatal-leftover.pdf"):
        need(not ends_with_eof(at(name)), "%s should not end with %%EOF"
             % name)
    mark = os.path.getsize(at("outline+mark.pdf")) - os.path.getsize(OUTLINE)
    need(mark == 882, "the outline mark's append should be the 882 bytes "
         "the rows name (its cuts at 264, 529 and 793)")
    print("built; the outline mark's append is %d bytes, the 3-note "
          "append %d" % (mark, os.path.getsize(at("rev2.pdf")) - before))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Rebuild verify.pdf and verify.json, the fixture with one case per page,
and verify-recompiled.pdf, its recompile (build_recompiled).

    python3 tests/fixtures/build-verify-fixture.py

Needs pdflatex and mutool, and rerunning it leaves both files unchanged.

verify.tex      The source: every page and every outline entry. Read it
                first -- the cases are named there, and each named
                destination is the key verify.json files the case under.
verify.pdf      pdflatex's output, plus annotations added by mutool.
verify.json     Read back out of the finished PDF: page count, case -> page,
                the outline, page labels, odd page boxes, links and
                annotations. Nothing in it is typed by hand, so it cannot
                drift from the document it describes.

Why pdflatex this time, when build-image-fixtures.py refused it: the
objection was the /CreationDate it stamps, which makes a rebuild differ
every time. \\pdfinfoomitdate, an empty \\pdftrailerid and a pinned
SOURCE_DATE_EPOCH remove every clock from the build; measured, two builds
are byte-identical. What pdflatex gives in return is the text this fixture
is about -- real fonts, real ligatures, real list layout, an outline,
page labels and links -- none of which is worth hand-writing.

Why the annotations are added afterwards by mutool: they need appearance
streams, and mupdf builds those itself on update(). The author (/T) and the
date (/M) are fixed below rather than left to the clock, and mutool writes
no /ID and no date of its own, so this step is deterministic too. It is an
incremental save, so pdflatex's file is still byte-for-byte at the head of
verify.pdf -- the same shape as a document a reader has annotated.

The failed page is the reason the fixture exists: page 69 declares 65
/Separation colour spaces and uses none of them. MuPDF keeps at most 64 per
page, and `mutool draw` collects them before drawing anything, so it
refuses that page in every output format ("too many separations") while
the document opens with the right page count and every other page draws.
Fifteen kinds of corruption were tried first -- bad filters, no MediaBox, a
missing content stream, a non-page in the page tree, absurd sizes -- and
mutool drew a page for every one of them. The build checks the property
below, so a mupdf that grows more room fails here, not in a test that has
quietly stopped testing anything.
"""

import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from urllib.parse import unquote

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(HERE, "verify.tex")
PDF = os.path.join(HERE, "verify.pdf")
MANIFEST = os.path.join(HERE, "verify.json")
RECOMPILED = os.path.join(HERE, "verify-recompiled.pdf")

INDEX_CHUNK = 64        # viewer.INDEX_CHUNK; viewer.py cannot be imported
                        # outside Sublime, so the number is repeated here
EPOCH = "1704067200"    # 2024-01-01T00:00:00Z, for anything that asks
A4 = (595.28, 841.89)


# ------------------------------------------------------------- annotations

# Found by the text they sit on or beside, so moving a paragraph in
# verify.tex moves its note with it. Text notes go in the right margin.
MARGIN_X = 520
LONG_NOTE = (
    "This is the long note. It is here to find out what happens to a note "
    "that is far longer than a tooltip can sensibly show: whether the "
    "viewer cuts it, wraps it, scrolls it or lets it run off the edge of "
    "the editor. It says nothing in particular, and says it at length, so "
    "that its length is the only thing about it worth looking at. The "
    "survey notes from the two-column page would do as well, but a note "
    "written for the purpose keeps the fixture honest about what it is "
    "testing. By this sentence it has passed four hundred characters, and "
    "a few more sentences will take it comfortably past six hundred, "
    "which is the length at which the design question was first asked. "
    "Here is one more, and here is the last one, which ends the note.")
ANNOTATIONS = [
    {"kind": "Highlight", "find": "saffron", "author": "R. Marginal",
     "date": [2024, 8, 20, 19, 6, 55], "colour": [1, 0.9, 0],
     "contents": "A highlight over one word."},
    {"kind": "Text", "find": "short sticky note", "author": "R. Marginal",
     "date": [2024, 8, 21, 9, 30, 0], "colour": [1, 0.9, 0],
     "contents": "A short note."},
    {"kind": "Text", "find": "six hundred characters",
     "author": "A. Reviewer", "date": [2024, 9, 2, 14, 15, 0],
     "colour": [0.6, 0.8, 1], "contents": LONG_NOTE},
    {"kind": "Text", "find": "runs over several lines",
     "author": "R. Marginal", "date": [2024, 9, 3, 8, 0, 0],
     "colour": [1, 0.9, 0],
     "contents": "First line\nSecond line\n\nAfter a blank line\n"
                 "\tAnd one indented with a tab"},
    {"kind": "Highlight", "find": "a link with a highlight on top",
     "author": "A. Reviewer", "date": [2024, 9, 4, 17, 45, 0],
     "colour": [1, 0.9, 0],
     "contents": "This highlight lies on top of a link. Which tooltip "
                 "wins?"},
]

_ANNOTATE_JS = r"""
var doc = Document.openDocument(scriptArgs[0]);
var spec = JSON.parse(scriptArgs[1]);
for (var i = 0; i < spec.length; i++) {
	var s = spec[i];
	var page = doc.loadPage(s.page);
	var hits = page.search(s.find);
	if (hits.length !== 1)
		throw new Error("'" + s.find + "' is on page " + (s.page + 1) + " " +
		                hits.length + " times, not once");
	var a = page.createAnnotation(s.kind);
	if (s.kind === "Highlight") {
		a.setQuadPoints(hits[0]);
	} else {
		var top = hits[0][0][1];
		a.setRect([s.x, top - 4, s.x + 20, top + 16]);
	}
	var d = s.date;
	a.setColor(s.colour);
	a.setContents(s.contents);
	a.setAuthor(s.author);
	a.setModificationDate(new Date(Date.UTC(d[0], d[1] - 1, d[2],
	                                        d[3], d[4], d[5])));
	a.update();
}
doc.save(scriptArgs[0], "incremental");
print("SAVED " + spec.length);
"""


# ---------------------------------------------------------------- manifest

_READ_JS = r"""
/* get() answers a missing key with a JS null, not a PDF null object --
 * measured on mutool 1.23.10 -- so both have to be read as "absent". */
function absent(o) { return o === null || o === undefined || o.isNull(); }
function name(o) { return absent(o) ? "" : String(o.asName()); }
function num(o, dflt) { return absent(o) ? dflt : o.asNumber(); }
var doc = Document.openDocument(scriptArgs[0]);
var n = doc.countPages();
print("PAGES\t" + n);
function walk(items, depth) {
	for (var i = 0; i < items.length; i++) {
		var it = items[i];
		var p = -1;
		try { p = doc.resolveLink(it.uri); } catch (e) { }
		print("O\t" + depth + "\t" + p + "\t" + it.uri + "\t" + it.title);
		if (it.down) walk(it.down, depth + 1);
	}
}
walk(doc.loadOutline() || [], 0);
var labels = doc.getTrailer().get("Root").get("PageLabels");
if (!absent(labels)) {
	var nums = labels.get("Nums");
	for (var j = 0; j + 1 < nums.length; j += 2) {
		var d = nums.get(j + 1);
		print("L\t" + nums.get(j).asNumber() + "\t" + name(d.get("S")) +
		      "\t" + num(d.get("St"), 1));
	}
}
for (var i = 0; i < n; i++) {
	var page = doc.loadPage(i);
	var b = page.getBounds();
	print("G\t" + i + "\t" + (b[2] - b[0]) + "\t" + (b[3] - b[1]) + "\t" +
	      num(page.getObject().getInheritable("Rotate"), 0));
	var links = page.getLinks();
	for (var j = 0; j < links.length; j++) {
		var uri = String(links[j].getURI());
		var p = -1;
		try { p = doc.resolveLink(uri); } catch (e) { }
		print("K\t" + i + "\t" + p + "\t" + links[j].getBounds().join(",") +
		      "\t" + uri);
	}
	var annots = page.getAnnotations();
	for (var j = 0; j < annots.length; j++) {
		var a = annots[j];
		var box;
		try {
			var q = a.getQuadPoints()[0];
			box = [q[0], q[1], q[6], q[7]];
		} catch (e) { box = a.getRect(); }
		print("A\t" + i + "\t" + a.getType() + "\t" + box.join(",") + "\t" +
		      JSON.stringify(a.getAuthor()) + "\t" +
		      JSON.stringify(String(a.getContents())));
	}
}
"""


def read_back(pdf):
    """Everything verify.json says, taken from the PDF rather than the
    source. Keys come from the outline's named destinations, which hyperref
    writes as "<key>.<level>"."""
    out = _mutool_js(_READ_JS, [pdf])
    manifest = {"pages": 0, "cases": {}, "outline": [], "labels": [],
                "geometry": {}, "links": [], "annotations": []}
    for line in out.splitlines():
        f = line.split("\t")
        if f[0] == "PAGES":
            manifest["pages"] = int(f[1])
        elif f[0] == "O":
            depth, page, uri, title = int(f[1]), int(f[2]) + 1, f[3], f[4]
            m = re.match(r"#nameddest=(.+)\.\d+$", unquote(uri))
            if not m or page < 1:
                raise SystemExit("outline entry %r does not resolve (%s)"
                                 % (title, uri))
            key = m.group(1)
            if key in manifest["cases"]:
                raise SystemExit("two outline entries are keyed %r" % key)
            manifest["cases"][key] = page
            manifest["outline"].append([depth, page, key, title])
        elif f[0] == "L":
            manifest["labels"].append({"first_page": int(f[1]) + 1,
                                       "style": f[2], "start": int(f[3])})
        elif f[0] == "G":
            w, h, rot = round(float(f[2]), 2), round(float(f[3]), 2), int(f[4])
            if (w, h, rot) != A4 + (0,):
                manifest["geometry"][str(int(f[1]) + 1)] = [w, h, rot]
        elif f[0] == "K":
            target = int(f[2])
            manifest["links"].append({
                "page": int(f[1]) + 1,
                "target": target + 1 if target >= 0 else None,
                "rect": _box(f[3]), "uri": f[4]})
        elif f[0] == "A":
            contents = json.loads(f[5])
            manifest["annotations"].append({
                "page": int(f[1]) + 1, "kind": f[2], "rect": _box(f[3]),
                "author": json.loads(f[4]), "chars": len(contents),
                "line_breaks": contents.count("\n")})
    manifest["failed_page"] = manifest["cases"].get("failed-page")
    manifest["index_chunk"] = INDEX_CHUNK
    return manifest


def _box(text):
    return [round(float(v), 1) for v in text.split(",")]


# ------------------------------------------------------------------ figure

def write_figure(path):
    """A bar chart with no words on it: five flat bars on pale paper.

    Flat colour so it deflates to almost nothing; a photograph would be the
    same test at fifty times the size."""
    w, h = 240, 150
    paper, axis = (244, 241, 232), (60, 60, 60)
    bars = [(30, 62, (70, 110, 170)), (100, 90, (200, 120, 60)),
            (60, 118, (90, 150, 90)), (120, 146, (170, 70, 90)),
            (85, 174, (120, 100, 160))]
    rows = bytearray()
    for y in range(h):
        rows.append(0)
        for x in range(w):
            colour = paper
            if y == 130 and 20 <= x < 220:
                colour = axis
            for height, left, fill in bars:
                if left <= x < left + 22 and 130 - height <= y < 130:
                    colour = fill
            rows += bytes(colour)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n"
                + _chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                + _chunk(b"IDAT", zlib.compress(bytes(rows), 9))
                + _chunk(b"IEND", b""))


def _chunk(tag, data):
    return (struct.pack(">I", len(data)) + tag + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))


# ------------------------------------------------------------------- build

def _mutool_js(script, args):
    fd, path = tempfile.mkstemp(suffix=".js", prefix="pdfpane-verify-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(script)
        p = subprocess.run(["mutool", "run", path] + list(args),
                           capture_output=True)
    finally:
        os.unlink(path)
    if p.returncode != 0:
        raise SystemExit("mutool run failed: %s"
                         % p.stderr.decode("utf-8", "replace").strip())
    return p.stdout.decode("utf-8")


def pdflatex(build):
    """Twice: hyperref writes the outline from the first run's .out file."""
    env = dict(os.environ, SOURCE_DATE_EPOCH=EPOCH, FORCE_SOURCE_DATE="1")
    for _ in range(2):
        p = subprocess.run(["pdflatex", "-interaction=nonstopmode",
                            "-halt-on-error", "verify.tex"],
                           cwd=build, env=env, capture_output=True)
        if p.returncode != 0:
            raise SystemExit(p.stdout.decode("utf-8", "replace")[-3000:])
    return os.path.join(build, "verify.pdf")


def annotate(pdf, page):
    spec = [dict(a, page=page - 1, x=MARGIN_X) for a in ANNOTATIONS]
    out = _mutool_js(_ANNOTATE_JS, [pdf, json.dumps(spec)])
    if "SAVED %d" % len(spec) not in out:
        raise SystemExit("mutool did not save the annotations: %r" % out)


def draws(pdf, page):
    p = subprocess.run(["mutool", "draw", "-o", "-", "-F", "png", "-w", "100",
                        pdf, str(page)], capture_output=True)
    return p.stdout.startswith(b"\x89PNG")


def check(pdf, manifest):
    """The properties the fixture exists to have. A build that loses one
    is refused rather than written."""
    pages, failed = manifest["pages"], manifest["failed_page"]
    if pages <= INDEX_CHUNK:
        raise SystemExit("%d pages is one index chunk; it must be two" % pages)
    if not failed or not INDEX_CHUNK < failed < pages:
        raise SystemExit("the failed page is %r; it must sit in the second "
                         "index chunk with a page after it" % failed)
    for page, want in ((failed - 1, True), (failed, False),
                       (failed + 1, True)):
        if draws(pdf, page) != want:
            raise SystemExit("mutool %s page %d"
                             % ("cannot draw" if want else "draws", page))
    p = subprocess.run(["mutool", "pages", pdf], capture_output=True)
    if re.search(rb"repair", p.stderr, re.I):
        raise SystemExit("mutool had to repair verify.pdf")


def build():
    workdir = tempfile.mkdtemp(prefix="pdfpane-verify-")
    try:
        shutil.copyfile(SOURCE, os.path.join(workdir, "verify.tex"))
        write_figure(os.path.join(workdir, "verify-figure.png"))
        pdf = pdflatex(workdir)
        annotate(pdf, read_back(pdf)["cases"]["annotations"])
        manifest = read_back(pdf)
        check(pdf, manifest)
        shutil.copyfile(pdf, PDF)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    with open(MANIFEST, "w", encoding="utf-8", newline="\n") as f:
        json.dump(manifest, f, indent=1, sort_keys=True)
        f.write("\n")
    return manifest


# The padding loop of verify.tex, and the page it stops at in the recompile.
PADDING = r"\ifnum\value{page}<67 \repeat"
PADDING_RECOMPILED = r"\ifnum\value{page}<57 \repeat"


def build_recompiled():
    """verify-recompiled.pdf: verify.tex recompiled after an edit, as a
    reader's PDF is copied over by a build -- the padding loop cut from page
    67 to 57 (60 pages; pages 1-58 hold the same text), pdflatex's output
    with no annotations, as a real recompile gives. Its page objects are
    renumbered against verify.pdf's (p.16 is 268 0 R there, 264 0 R here;
    verify.pdf's p.21, 295 0 R, is p.22 here) and the numbers of
    verify.pdf's notes are free: the undo's relink check over a recompile
    (savenet_probe rows 9921, 9922; the dev rig's RQ7, 2026-12-12)."""
    workdir = tempfile.mkdtemp(prefix="pdfpane-verify-")
    try:
        with open(SOURCE, encoding="utf-8") as f:
            source = f.read()
        if source.count(PADDING) != 1:
            raise SystemExit("verify.tex's padding loop is not %r" % PADDING)
        with open(os.path.join(workdir, "verify.tex"), "w",
                  encoding="utf-8", newline="\n") as f:
            f.write(source.replace(PADDING, PADDING_RECOMPILED))
        write_figure(os.path.join(workdir, "verify-figure.png"))
        shutil.copyfile(pdflatex(workdir), RECOMPILED)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


if __name__ == "__main__":
    manifest = build()
    build_recompiled()
    with open(PDF, "rb") as f:
        data = f.read()
    print("verify.pdf  %d bytes  %d pages  failed page %d  sha256 %s"
          % (len(data), manifest["pages"], manifest["failed_page"],
             hashlib.sha256(data).hexdigest()))
    with open(RECOMPILED, "rb") as f:
        data = f.read()
    print("verify-recompiled.pdf  %d bytes  sha256 %s"
          % (len(data), hashlib.sha256(data).hexdigest()))
    sys.exit(0)

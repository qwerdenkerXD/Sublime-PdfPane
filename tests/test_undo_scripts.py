"""The better undo's file side (design rev 4, section 3) against real
mutool: the SNAPSHOT form and its canonical bytes in JS and Python (H7's
JS half), PRIOR and SNAP, the UNLINK RECORD and the relink by exact
identity (3.3, 3.4), the restore (3.5), the read's U, S and R lines (5.1),
the reply check at the flush (5.6), the one /Annots pass, the existing
array kept, a generation-1 object.

1.23.10 is the mutool on PATH; 1.28.5 runs where PDFPANE_MUTOOL_WIN names
it (through interop), else its cases are skipped and say so. The fixtures
are written here, every object visible in this file."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "core"))

import history as H
import renderer as R

try:
    LOCAL = R.detect_backend("mupdf")
except R.RendererError:
    LOCAL = None


def windows():
    exe = os.environ.get("PDFPANE_MUTOOL_WIN")
    if not exe or not os.path.exists(exe):
        return None

    class WinMuPdf(R.MuPdfBackend):
        def path(self, p):
            return subprocess.check_output(["wslpath", "-w", str(p)],
                                           text=True).strip()
    return WinMuPdf({"mutool": R.ToolSpec("mutool", [exe], "native",
                                          "1.28.5")})


WIN = windows()
TOOLS = [("1.23.10", LOCAL)] + ([("1.28.5", WIN)] if WIN else [])


def write_pdf(path, objects, root=1, trailer=""):
    """A PDF of `objects` {number: body bytes, or (gen, body)}."""
    out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    offsets = {}
    for number in sorted(objects):
        body = objects[number]
        gen, body = body if isinstance(body, tuple) else (0, body)
        offsets[number] = (len(out), gen)
        out += b"%d %d obj\n%s\nendobj\n" % (number, gen, body)
    size = max(objects) + 1
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % size
    for number in range(1, size):
        if number in offsets:
            out += b"%010d %05d n \n" % offsets[number]
        else:
            out += b"0000000000 65535 f \n"
    out += (b"trailer\n<< /Size %d /Root %d 0 R %s>>\nstartxref\n%d\n%%%%EOF\n"
            % (size, root, trailer.encode(), xref))
    with open(path, "wb") as fh:
        fh.write(out)


def note(n_popup=None, contents=b"(hello)", extra=b""):
    popup = b" /Popup %d 0 R" % n_popup if n_popup else b""
    return (b"<< /Type /Annot /Subtype /Text /Rect [50 300 68 318] "
            b"/Contents " + contents + b" /T (Ann) /M (D:20240101000000Z) "
            b"/C [1 1 0]" + popup + extra + b" >>")


def fixture(path, annots=(4, 5, 6, 7), gen1=False, annots_ref=False,
            extra_pages=0, freetext=False):
    """Page 3 holds /Annots [annots]: 4 a Text with Popup 5, 6 a Highlight
    (or a FreeText with /Rect [-10 20 200 80] and /RC), 7 a reply to 4."""
    objs = {1: b"<< /Type /Catalog /Pages 2 0 R >>"}
    kids = [3] + [20 + k for k in range(extra_pages)]
    objs[2] = (b"<< /Type /Pages /Count %d /Kids [%s] >>"
               % (len(kids), b" ".join(b"%d 0 R" % k for k in kids)))
    refs = b" ".join(b"%d %d R" % (a, 1 if gen1 and a == 4 else 0)
                     for a in annots)
    if annots_ref:
        objs[10] = b"[" + refs + b"]"
        annots_entry = b"/Annots 10 0 R"
    else:
        annots_entry = b"/Annots [" + refs + b"]"
    objs[3] = (b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 400] "
               b"/Contents 9 0 R " + annots_entry + b" >>")
    objs[4] = (1, note(5)) if gen1 else note(5)
    objs[5] = (b"<< /Type /Annot /Subtype /Popup /Parent 4 %d R "
               b"/Rect [70 300 170 360] /Open false >>" % (1 if gen1 else 0))
    if freetext:
        objs[6] = (b"<< /Type /Annot /Subtype /FreeText /Rect [-10 20 200 80] "
                   b"/Contents (callout) /DA (/Helv 12 Tf 0 g) "
                   b"/RC (<p>callout</p>) /T (Ann) >>")
    else:
        objs[6] = (b"<< /Type /Annot /Subtype /Highlight /Rect [40 100 140 114] "
                   b"/QuadPoints [40 114 140 114 40 100 140 100] /C [1 1 0] "
                   b"/Contents () /T (Ann) >>")
    objs[7] = (b"<< /Type /Annot /Subtype /Text /Rect [90 300 108 318] "
               b"/Contents (a reply) /IRT 4 %d R >>" % (1 if gen1 else 0))
    objs[9] = b"<< /Length 0 >>\nstream\n\nendstream"
    for k in range(extra_pages):
        objs[20 + k] = (b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 400]"
                        b" /Contents 9 0 R >>")
    write_pdf(path, objs)


def read(backend, path):
    """{object: its PageAnnotation} as the file reads now."""
    return {a.obj: a for a in backend.annotations(path)}


def run_js(backend, script, pdf):
    rc, out, err = backend._run_js(script, pdf)
    return R._script_lines(out), err


def record_of(done, index, snap):
    """The UNLINK RECORD a removal's report gives (3.3), as relinks take
    it."""
    u = done.unlinked[index]
    return {"page": u["page"], "pref": u["pref"],
            "ref": {"n": snap["mark"]["ref"]["n"], "g": u["gen"]},
            "entries": u["entries"], "snap": snap, "digest": False,
            "others": u["others"], "seq": index + 1,
            "popup": (snap["popup"] or {}).get("ref")}


@unittest.skipIf(LOCAL is None, "mutool not available")
class TestUndoScripts(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="pdfpane-undo-")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def pdf(self, name="t.pdf", **kw):
        path = os.path.join(self.dir, name)
        fixture(path, **kw)
        return path

    def m(self, backend, path, obj):
        return read(backend, path)[obj]

    def each_tool(self):
        for name, backend in TOOLS:
            with self.subTest(tool=name):
                yield name, backend

    def test_canon_bytes_are_one_in_js_and_python(self):
        """H7's JS half: canonJSON of every fixture capture is history's
        canon_json, byte for byte, on each tool."""
        script = R._OPEN_JS + R._SER_JS + r"""
for (var n = 4; n <= 7; n++) {
	var c = capture(doc, n, n === 4 && doc.newIndirect(4, 0).resolve().get(
		"Popup") ? 0 : 0);
	print("C\t" + n + "\t" + JSON.stringify(c.cap) + "\t" +
	      canonJSON(c.cap));
}
print("Z\t" + canonJSON({t: "n", s: "-0"}));
"""
        for name, backend in self.each_tool():
            for kw in ({}, {"freetext": True}):
                path = self.pdf(**kw)
                lines, err = run_js(backend, script, path)
                caps = [l.split("\t") for l in lines if l.startswith("C\t")]
                self.assertEqual(len(caps), 4, err)
                for _c, n, raw, canonical in caps:
                    self.assertEqual(H.canon_json(json.loads(raw)),
                                     canonical, (name, n))
                self.assertIn('Z\t{"s":"0","t":"n"}', lines)

    def test_remove_then_relink_gives_the_same_object_back(self):
        for name, backend in self.each_tool():
            path = self.pdf(annots=(4, 5, 6))
            done = backend.apply_annotations(
                path, removals=[(self.m(backend, path, 4), "hello")])
            self.assertEqual(done.removed, {0: 1})
            cap, text = done.prior[("remove", 0)]
            self.assertEqual(text, "hello")
            self.assertEqual(cap["popup"]["ref"], {"n": 5, "g": 0})
            u = done.unlinked[0]
            self.assertEqual(u["entries"], [[0, 4, 0], [1, 5, 0]])
            rec = record_of(done, 0, cap)
            # The read checks it as a relink would: ok.
            marks, checked = backend.annotations(
                path, check={"u": [rec], "s": []})
            self.assertEqual(checked.u, {4: "ok"})
            self.assertTrue(checked.complete)
            back = backend.apply_annotations(path, relinks=[(rec, None)])
            self.assertEqual(back.relinked, {0})
            self.assertEqual(back.passes, 1)
            g, snap, _text = back.snaps[4]
            self.assertTrue(H.same_capture(snap, cap), name)
            lines, _err = run_js(backend, R._OPEN_JS + r"""
print("A\t" + doc.findPage(0).get("Annots").toString());
""", path)
            self.assertIn("A\t[4 0 R 5 0 R 6 0 R]", lines)

    def test_a_relink_is_refused_when_the_mark_changed_or_moved(self):
        for name, backend in self.each_tool():
            path = self.pdf(annots=(4, 5, 6))
            done = backend.apply_annotations(
                path, removals=[(self.m(backend, path, 4), "hello")])
            rec = record_of(done, 0, done.prior[("remove", 0)][0])
            # Another program edits the unlinked object's /Contents.
            lines, _ = run_js(backend, R._OPEN_JS + r"""
doc.newIndirect(4, 0).resolve().put("Contents", doc.newString("theirs"));
saveIncremental(); print("ok");
""", path)
            _m, checked = backend.annotations(
                path, check={"u": [rec], "s": []})
            self.assertEqual(checked.u, {4: "changed Contents"})
            back = backend.apply_annotations(path, relinks=[(rec, None)])
            self.assertEqual(back.orphans, [("relink", 0, "changed")])
            self.assertEqual(back.orphan_keys, {("relink", 0): ["Contents"]})
            self.assertEqual(back.relinked, set())

    def test_linked_elsewhere_and_a_page_moved(self):
        for name, backend in self.each_tool():
            path = self.pdf(extra_pages=1, annots=(4, 5, 6))
            done = backend.apply_annotations(
                path, removals=[(self.m(backend, path, 4), "hello")])
            rec = record_of(done, 0, done.prior[("remove", 0)][0])
            run_js(backend, R._OPEN_JS + r"""
var p = doc.findPage(1); var a = doc.newArray(); a.push(doc.newIndirect(4, 0));
p.put("Annots", a); saveIncremental();
""", path)
            _m, checked = backend.annotations(
                path, check={"u": [rec], "s": []})
            self.assertEqual(checked.u, {4: "linked"})
            path2 = self.pdf("p.pdf", annots=(4, 5, 6))
            done = backend.apply_annotations(
                path2, removals=[(self.m(backend, path2, 4), "hello")])
            rec = record_of(done, 0, done.prior[("remove", 0)][0])
            # Its page object at no index of the file (object 99 is no
            # page), the note there as taken out: "nopage".
            rec2 = dict(rec, page=0, pref={"n": 99, "g": 0})
            _m, checked = backend.annotations(
                path2, check={"u": [rec2], "s": []})
            self.assertEqual(checked.u, {4: "nopage"})
            # A page inserted before it: its page object is page 2 now.
            run_js(backend, R._OPEN_JS + r"""
doc.insertPage(0, doc.addPage([0, 0, 300, 400], 0, null, ""));
saveIncremental();
""", path2)
            _m, checked = backend.annotations(
                path2, check={"u": [rec], "s": []})
            self.assertEqual(checked.u, {4: "page"})
            back = backend.apply_annotations(path2, relinks=[(rec, None)])
            self.assertEqual(back.orphans, [("relink", 0, "page")])

    def test_a_recompile_takes_the_note_not_its_page(self):
        """The dev rig's RQ7: a recompile copied over the file renumbers
        every page object and holds no note. Its page is there (a new
        object at the same index), the note is not: "gone", never "page"
        (its page did not move), also where the old page's number is
        another page now or the note's number another object; the flush
        orphans it "gone" too."""
        for name, backend in self.each_tool():
            path = self.pdf(annots=(4, 5, 6))
            done = backend.apply_annotations(
                path, removals=[(self.m(backend, path, 4), "hello")])
            rec = record_of(done, 0, done.prior[("remove", 0)][0])
            self.assertEqual(rec["pref"], {"n": 3, "g": 0})
            write_pdf(path, {
                1: b"<< /Type /Catalog /Pages 2 0 R >>",
                2: b"<< /Type /Pages /Count 1 /Kids [8 0 R] >>",
                8: (b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 400] "
                    b"/Contents 9 0 R >>"),
                9: b"<< /Length 0 >>\nstream\n\nendstream"})
            _m, checked = backend.annotations(
                path, check={"u": [rec], "s": []})
            self.assertEqual(checked.u, {4: "gone"}, name)
            back = backend.apply_annotations(path, relinks=[(rec, None)])
            self.assertEqual(back.orphans, [("relink", 0, "gone")], name)
            # The rebuild gives the old page's number to ANOTHER page, and
            # the note's number to a font or a Link annotation: still
            # "gone" -- the mark's own checks come first (the review of
            # a218b64: k2.pdf's p.22 is verify.pdf's p.21 object 295).
            for obj4 in (None,
                         b"<< /Type /Font /Subtype /Type1 /BaseFont "
                         b"/Helvetica >>",
                         b"<< /Type /Annot /Subtype /Link /Rect [0 0 10 10] "
                         b"/Border [0 0 0] >>"):
                objs = {
                    1: b"<< /Type /Catalog /Pages 2 0 R >>",
                    2: b"<< /Type /Pages /Count 2 /Kids [8 0 R 3 0 R] >>",
                    3: (b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 "
                        b"400] /Contents 9 0 R >>"),
                    8: (b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 "
                        b"400] /Contents 9 0 R%s >>"
                        % (b" /Annots [4 0 R]" if obj4 and b"Link" in obj4
                           else b"")),
                    9: b"<< /Length 0 >>\nstream\n\nendstream"}
                if obj4:
                    objs[4] = obj4
                write_pdf(path, objs)
                _m, checked = backend.annotations(
                    path, check={"u": [rec], "s": []})
                self.assertEqual(checked.u, {4: "gone"}, (name, obj4))
                back = backend.apply_annotations(path,
                                                 relinks=[(rec, None)])
                self.assertEqual(back.orphans, [("relink", 0, "gone")],
                                 (name, obj4))

    def test_edit_then_restore_is_canonical_for_a_freetext(self):
        for name, backend in self.each_tool():
            path = self.pdf(freetext=True)
            ft = self.m(backend, path, 6)
            # The edit's base snapshot: what a read-back would hold.
            lines, _ = run_js(backend, R._OPEN_JS + R._SER_JS + r"""
print("C\t" + JSON.stringify(capture(doc, 6, 0).cap));
""", path)
            base = json.loads([l for l in lines if l.startswith("C\t")][0][2:])
            done = backend.apply_annotations(
                path, edits=[(ft, "changed", "callout", base)])
            self.assertEqual(done.changed, {0}, done.orphans)
            prior, _t = done.prior[("edit", 0)]
            self.assertTrue(H.same_capture(prior, base))
            _g, after, text = done.snaps[6]
            self.assertEqual(text, "changed")
            back = backend.apply_annotations(
                path, restores=[(ft, after, prior)])
            self.assertEqual(back.restored, {0}, back.orphans)
            _g, restored, text = back.snaps[6]
            self.assertTrue(H.same_capture(restored, prior),
                            H.differing_keys(restored, prior))
            self.assertEqual(text, "callout")
            rect = restored["mark"]["dict"]["v"]["Rect"]["v"][0]["s"]
            self.assertEqual(rect, "-10")

    def test_a_restore_over_a_changed_mark_is_orphaned(self):
        for name, backend in self.each_tool():
            path = self.pdf()
            lines, _ = run_js(backend, R._OPEN_JS + R._SER_JS + r"""
print("C\t" + JSON.stringify(capture(doc, 4, 0).cap));
""", path)
            base = json.loads([l for l in lines if l.startswith("C\t")][0][2:])
            target = json.loads(json.dumps(base))
            target["mark"]["dict"]["v"]["Contents"]["h"] = "6f6c64"
            run_js(backend, R._OPEN_JS + r"""
doc.newIndirect(4, 0).resolve().put("Contents", doc.newString("theirs"));
saveIncremental();
""", path)
            done = backend.apply_annotations(
                path, restores=[(self.m(backend, path, 4), base, target)])
            self.assertEqual(done.orphans, [("restore", 0, "edited")])

    def test_the_read_checks_snapshots_and_replies(self):
        for name, backend in self.each_tool():
            path = self.pdf()
            lines, _ = run_js(backend, R._OPEN_JS + R._SER_JS + r"""
print("C\t" + JSON.stringify(capture(doc, 6, 0).cap));
""", path)
            snap = json.loads([l for l in lines if l.startswith("C\t")][0][2:])
            marks, checked = backend.annotations(
                path, check={"u": [], "s": [{"n": 6, "g": 0, "snap": snap},
                                            {"n": 44, "g": 0,
                                             "snap": snap}]})
            self.assertEqual(checked.s, {6: "same", 44: "gone"})
            self.assertIn((7, 4, "mark"), checked.replies)
            run_js(backend, R._OPEN_JS + r"""
doc.newIndirect(6, 0).resolve().put("Contents", doc.newString("x"));
saveIncremental();
""", path)
            _m, checked = backend.annotations(
                path, check={"u": [], "s": [{"n": 6, "g": 0, "snap": snap}]})
            self.assertEqual(checked.s, {6: "differs Contents"})
            self.assertIn(6, checked.scap)

    def test_a_removal_with_a_reply_is_orphaned_unless_the_reply_goes(self):
        for name, backend in self.each_tool():
            path = self.pdf()
            done = backend.apply_annotations(
                path, removals=[(self.m(backend, path, 4), "hello")])
            self.assertEqual(done.orphans, [("remove", 0, "replies")])
            self.assertEqual(done.removed, {})
            done = backend.apply_annotations(
                path, removals=[(self.m(backend, path, 4), "hello"),
                                (self.m(backend, path, 7), "a reply")])
            self.assertEqual(done.removed, {0: 1, 1: 1}, done.orphans)

    def test_an_indirect_annots_array_is_kept(self):
        for name, backend in self.each_tool():
            path = self.pdf(annots_ref=True)
            done = backend.apply_annotations(
                path, removals=[(self.m(backend, path, 6), "")])
            rec = record_of(done, 0, done.prior[("remove", 0)][0])
            backend.apply_annotations(path, relinks=[(rec, None)])
            lines, _ = run_js(backend, R._OPEN_JS + r"""
var a = doc.findPage(0).get("Annots");
print("A\t" + a.isIndirect() + "\t" + a.toString() + "\t" +
      doc.newIndirect(10, 0).resolve().toString());
""", path)
            row = [l for l in lines if l.startswith("A\t")][0].split("\t")
            self.assertEqual(row[1], "true", name)
            self.assertEqual(row[3], "[4 0 R 5 0 R 6 0 R 7 0 R]")

    def test_a_generation_one_mark_is_relinked_as_5_1_r(self):
        for name, backend in self.each_tool():
            path = self.pdf("g.pdf", gen1=True, annots=(6, 4, 5))
            done = backend.apply_annotations(
                path, removals=[(self.m(backend, path, 4), "hello")])
            self.assertEqual(done.unlinked[0]["gen"], 1, done.orphans)
            rec = record_of(done, 0, done.prior[("remove", 0)][0])
            self.assertEqual(rec["ref"], {"n": 4, "g": 1})
            backend.apply_annotations(path, relinks=[(rec, None)])
            lines, _ = run_js(backend, R._OPEN_JS + r"""
print("A\t" + doc.findPage(0).get("Annots").toString());
""", path)
            self.assertIn("A\t[6 0 R 4 1 R 5 0 R]", lines)

    def test_twelve_relinks_one_pass_in_reverse_sequence(self):
        for name, backend in self.each_tool():
            path = os.path.join(self.dir, "twelve.pdf")
            objs = {1: b"<< /Type /Catalog /Pages 2 0 R >>",
                    2: b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
                    9: b"<< /Length 0 >>\nstream\n\nendstream"}
            nums = list(range(30, 42))
            for k, n in enumerate(nums):
                objs[n] = (b"<< /Type /Annot /Subtype /Square /Rect [%d 10 %d 20]"
                           b" /C [1 0 0] >>" % (10 * k, 10 * k + 8))
            objs[3] = (b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 400] "
                       b"/Contents 9 0 R /Annots [%s] >>"
                       % b" ".join(b"%d 0 R" % n for n in nums))
            write_pdf(path, objs)
            records = []
            for seq, n in enumerate(nums):
                a = self.m(backend, path, n)
                done = backend.apply_annotations(path, removals=[(a, "")])
                rec = record_of(done, 0, done.prior[("remove", 0)][0])
                rec["seq"] = seq + 1
                records.append(rec)
            back = backend.apply_annotations(
                path, relinks=[(r, None) for r in records])
            self.assertEqual(back.relinked, set(range(12)))
            self.assertEqual(back.passes, 1)
            lines, _ = run_js(backend, R._OPEN_JS + r"""
print("A\t" + doc.findPage(0).get("Annots").toString());
""", path)
            self.assertIn("A\t[%s]" % " ".join("%d 0 R" % n for n in nums),
                          lines)

    def test_a_negative_integer_survives_a_restore(self):
        """H7/R-ar: the rebuild is parseInt's; Number("-5") is NaN on
        1.23.10 and its newInteger 0."""
        self.assertIn("newInteger(parseInt(x.s, 10))", R._SER_JS)
        for name, backend in self.each_tool():
            lines, _ = run_js(backend, R._OPEN_JS + R._SER_JS + r"""
print("N\t" + rebuild({t: "n", s: "-5"}).toString() + "\t" +
      rebuild({t: "n", s: "-.25"}).toString());
""", self.pdf())
            self.assertTrue("N\t-5\t-.25" in lines or "N\t-5\t-0.25" in lines,
                            lines)


if __name__ == "__main__":
    unittest.main()

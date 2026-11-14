"""Search through the stext XML mutool does not write as XML: the rows of
the xml-fix (2026-11-14), end to end.

mutool 1.23.10 writes the path it was given, and every font's name, into
its stext XML unescaped, and writes a character XML forbids as a reference
all the same. Each made every page of a document unparseable, and a search
then found nothing on it. Here a real tab opens each case through the real
start(), the real workers and the real MuPDF backend, searches it (the walk
and then Find All's list, which replaced the count in find-all step 3), and
has to say what it says on the same pages set plainly: the same lines, the
same hits, no page unreadable.

  N1-N7  a copy of slides.pdf under an odd name, in a folder whose name has
         a space and an "&": &, & and ", <page, ', a space, non-ASCII, and
         a plain name in a folder named "R&D". The control is "plain.pdf"
         in a plain folder.
  N8     verify.pdf named with "<page", where page 69 is the one mutool
         stops at: the same pages read, the same one unreadable.
  F1     a font whose /BaseFont is "A&B"C<D" (mkpdf.mapped_glyph).
  F2     a font whose name holds `" size="9">`, a line end and "<&".
  G1-G4  a glyph mapped to U+FFFF, U+FFFE, a lone surrogate, and U+0001
         U+FFFF: "needle" is found once, on page 2, its band where it is
         with a plain "A"; and the line as Copy hands it over, U+FFFD and
         all, finds its own page too.
  X1-X3  page 2's XML read fails (a timeout, XML that does not parse, a
         page number that does not pair): the walk's "no match" and the
         list's name page 2 (viewer._unreadable_note, listing.status).

Revert pdftext.well_formed (parse_xml back to ET.fromstring(data)) and
N1-N8, F1 and G1-G4 fail; revert the squash() change alone and G1-G4's
copied-line rows fail; the renderer's page count and _join_xml back to
the raw output, and N8 fails.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 xml_names_probe.py
"""
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
from buffer_view import BufferView, RealPhantom
import PdfPane.core.viewer as V
import PdfPane.core.renderer as R
from PdfPane.core import listing, pdftext

sublime.Phantom = RealPhantom
FIX = os.path.join(os.path.realpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "PdfPane")), "tests",
    "fixtures")
sys.path.insert(0, FIX)
import mkpdf

SLIDES = os.path.join(FIX, "slides.pdf")
VERIFY = os.path.join(FIX, "verify.pdf")
QUERY = "Parallelization"
FAIL = []
ROOT = tempfile.mkdtemp(prefix="xml names probe ")
REAL = R.detect_backend("mupdf")


def check(label, ok, detail=""):
    print("%-66s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


def settle(until, timeout=30.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        sublime.drain()
        if until():
            return True
        time.sleep(0.01)
    sublime.drain()
    return until()


class Tab(BufferView):
    def __init__(self, path):
        BufferView.__init__(self)
        self.path = path

    def file_name(self): return self.path
    def set_name(self, name): pass
    def name(self): return os.path.basename(self.path)
    def set_scratch(self, flag): pass
    def is_scratch(self): return True
    def erase_phantoms(self, key): pass
    def assign_syntax(self, syntax): pass


def open_tab(path, backend=REAL):
    view = Tab(path)
    view.extent = (900.0, 60000.0)
    view.settings().set("pdf_pane", True)
    view.settings().set("pdf_pane_path", path)
    view.settings().set("pdf_pane_view", True)
    v = V.Viewer(view, path, backend)
    V.VIEWERS[view.id()] = v
    v.start()
    if not settle(lambda: v.layout is not None):
        raise RuntimeError("load: %s" % path)
    settle(lambda: v.index_state == "complete")
    return view, v


class Sink(listing.Holder):
    """Find All's list, as the Viewer's driver feeds it: its last line."""

    def __init__(self):
        self.last = None

    def list_rows(self, rows):
        pass

    def list_status(self, status):
        self.last = status

    def finished(self):
        return self.last is not None and self.last.state in ("done",
                                                            "capped")


def find_all(v):
    """Find All's list of the live search, read to its end: its line."""
    sink = Sink()
    v.list_open("xml names", sink)
    settle(sink.finished)
    return sink.last.line if sink.last is not None else None


def search(v, query):
    """The walk, then Find All's list: ("walk | list" lines, {page: hits},
    failed)."""
    v.start_search(query, page=0)
    settle(lambda: v._pending_step is None)
    walk = v.view._st.get("pdfpane_find")
    listed = find_all(v)
    session = v.search
    return ("%s | %s" % (walk, listed),
            {page: hits for page, hits in session.resolved.items() if hits},
            sorted(session.failed | set(v.unreadable_pages)))


def close(v):
    try:
        v.close()
    except Exception:
        pass
    V.VIEWERS.clear()
    sublime.drain()


def place(folder, name, source=SLIDES):
    folder = os.path.join(ROOT, folder)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name)
    shutil.copyfile(source, path)
    return path


def run_names():
    view, v = open_tab(place("plain", "plain.pdf"))
    expected = search(v, QUERY)
    close(v)
    check("N0 the control: found, nothing unreadable",
          "match" in (expected[0] or "") and expected[1] and not expected[2],
          repr(expected[0]))
    for row, folder, name in (
            ("N1", "odd R&D x", "Q&A.pdf"),
            ("N2", "odd R&D x", 'a & "b".pdf'),
            ("N3", "odd R&D x", 'x<page id="page9">.pdf'),
            ("N4", "odd R&D x", "it's.pdf"),
            ("N5", "odd R&D x", "a b.pdf"),
            ("N6", "odd R&D x", "Größe – naïve.pdf"),
            ("N7", "R&D", "plain.pdf")):
        view, v = open_tab(place(folder, name))
        got = search(v, QUERY)
        close(v)
        check("%s %r: as the control" % (row, os.path.join(folder, name)),
              got == expected, repr(got[0]) + (
                  "" if got == expected else " unreadable %r" % (got[2],)))

    # Around the page mutool stops at: the count, and the cut, of resumed
    # batches (renderer._join_xml) read past the name too. The index never
    # proposes the unreadable page, so the walk alone never reads a batch
    # holding it; the visible pages' batch does, through _read_hits.
    def around_69(v):
        try:
            read = v._read_hits([66, 67, 68, 69], "the")
        except Exception as e:
            return repr(e)
        return {page: (len(hits), rects)
                for page, (_width, hits, rects, *_snippets) in read.items()}

    view, v = open_tab(place("plain", "verify.pdf", VERIFY))
    expected = search(v, "the")
    expected_batch = around_69(v)
    close(v)
    check("N8 the control: verify.pdf's page 69 alone unreadable",
          expected[2] == [68] and expected[1], repr(expected[0]))
    check("N8 the control: pages 67-70 read in one batch",
          isinstance(expected_batch, dict)
          and sorted(expected_batch) == [66, 67, 68, 69]
          and expected_batch[68][0] == 0,
          repr(sorted(expected_batch))[:60])
    view, v = open_tab(place("odd R&D x", 'x<page id="page9">.pdf', VERIFY))
    got = search(v, "the")
    got_batch = around_69(v)
    close(v)
    check("N8 verify.pdf as 'x<page id=\"page9\">.pdf': as the control",
          got == expected, repr(got[0]) + (
              "" if got == expected else " unreadable %r" % (got[2],)))
    check("N8 ... and pages 67-70 read in one batch as the control",
          got_batch == expected_batch, repr(got_batch)[:60])


def mapped(name, utf16_hex, base_font="/Helvetica"):
    folder = os.path.join(ROOT, "glyphs and fonts")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name)
    mkpdf.mapped_glyph(path, utf16_hex, base_font)
    return path


def bands(v, query):
    """The bands of the hits on page 2, as _read_hits makes them."""
    return v._read_hits([1], query)[1][2]


def run_glyphs():
    view, v = open_tab(mapped("plain A.pdf", "0041"))
    plain = search(v, "needle")
    plain_rects = bands(v, "here")
    close(v)
    check("G0 the control: 'needle' once, on page 2",
          plain[1].keys() == {1} and len(plain[1][1]) == 1 and not plain[2],
          repr(plain[0]))

    view, v = open_tab(mapped("font.pdf", "0041", "/A#26B#22C#3CD"))
    got = search(v, "needle")
    close(v)
    check("F1 a font named 'A&B\"C<D': as the control", got == plain,
          repr(got[0]))

    # The name holds mutool's own end of the tag and a line end: the cut
    # runs to the end a <char> follows.
    view, v = open_tab(mapped("font2.pdf", "0041",
                              "/X#22#20size#3D#229#22#3E#0A#3C#26"))
    got = search(v, "needle")
    close(v)
    check("F2 a font named 'X\" size=\"9\">\\n<&': as the control",
          got == plain, repr(got[0]))

    for row, utf16_hex in (("G1", "FFFF"), ("G2", "FFFE"), ("G3", "D800"),
                           ("G4", "0001FFFF")):
        view, v = open_tab(mapped("glyph %s.pdf" % utf16_hex, utf16_hex))
        got = search(v, "needle")
        check("%s U+%s: 'needle' found as the control" % (row, utf16_hex),
              got == plain, repr(got[0]))
        try:
            rects = bands(v, "here")
        except Exception as e:
            rects = repr(e)
        check("%s U+%s: the band on 'here' where the control has it"
              % (row, utf16_hex), rects == plain_rects, repr(rects)[:60])
        try:
            raw = REAL.stext(v.path, [2], "xml")
            line = pdftext.parse_xml(raw)[0].lines[0].text
        except Exception as e:
            line = None
            check("%s U+%s: the line parses" % (row, utf16_hex), False,
                  repr(e))
        if line is not None:
            copied = pdftext.for_export(line)
            got = search(v, copied)
            check("%s U+%s: the copied line %r finds its page"
                  % (row, utf16_hex, copied),
                  got[1].keys() == {1} and len(got[1][1]) == 1
                  and not got[2], repr(got[0]))
        close(v)


class FailingXml:
    """The real backend, except that every XML read holding page 2 fails
    the way `mode` says: mutool's timeout, XML that does not parse, or a
    page whose number does not pair (_read_hits refuses the batch)."""

    def __init__(self, real, mode):
        self.real, self.mode = real, mode

    def stext(self, pdf, pages, form="json", page_count=None, password=None):
        pages = list(pages)
        if form == "xml" and 2 in pages:
            if self.mode == "timeout":
                raise R.RendererError("mutool timed out after 120 s")
            if self.mode == "parse":
                return ('<document>\n<page id="page2" width="612" '
                        'height="792">\n<block>&</block>\n</page>\n'
                        '</document>\n')
            return ('<document>\n<page width="612" height="792">\n'
                    '</page>\n</document>\n')
        return self.real.stext(pdf, pages, form, page_count=page_count,
                               password=password)

    def __getattr__(self, name):
        return getattr(self.real, name)


def run_failed_reads():
    """X1-X3: a candidate page whose XML read fails. Its hit is lost, and
    the walk's last line and the list's have to say which page that was,
    as they say it for a page the index could not read. Revert: the note
    reads unreadable_pages alone, and both lines say a bare "no match"."""
    path = mapped("failing.pdf", "0041")
    for row, mode in (("X1", "timeout"), ("X2", "parse"), ("X3", "pairing")):
        view, v = open_tab(path, FailingXml(REAL, mode))
        v.start_search("needle", page=0)
        settle(lambda: v._pending_step is None)
        walk = view._st.get("pdfpane_find") or ""
        listed = find_all(v) or ""
        failed = sorted(v.search.failed)
        close(v)
        check("%s %s: page 2 failed, its hit lost" % (row, mode),
              failed == [1], repr(failed))
        for kind, line, said in (("walk", walk, "no match for 'needle'"),
                                 ("list", listed,
                                  'no match for "needle" in this document')):
            check("%s %s: the %s's line names page 2" % (row, mode, kind),
                  said in line
                  and "page 2's text could not be read" in line, repr(line))


try:
    for part in (run_names, run_glyphs, run_failed_reads):
        try:
            part()
        except Exception as e:
            import traceback
            traceback.print_exc()
            check("%s ran to its end" % part.__name__, False, repr(e))
            for viewer in list(V.VIEWERS.values()):
                close(viewer)
finally:
    shutil.rmtree(ROOT, ignore_errors=True)
print()
print("FAILED: %s" % FAIL if FAIL else "all passed")
sys.exit(1 if FAIL else 0)

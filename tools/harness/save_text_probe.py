"""Our own save of a mark that draws text: the text read of the version
before goes (the count's attack, truth 1b, 2026-11-30).

mupdf draws a FreeText's appearance from its text, and `mutool draw -F
stext` includes that text. So a save that adds, removes or edits one
(flush's `stat(by_save=True, text_kept=False)`) leaves a page whose text is
another one. Before the fix the index kept the old probes and the search kept
the pages it had read: a new search for the new word said "no match", and F3
stopped on a deleted match. Now the save runs the reload's text half
(Viewer._forget_text) and reads the index again (_text_changed).

The fixtures are made here, by `mutool run`, from the repo's verify.pdf: a
FreeText "zebra" on pages 1-11 and 60 (v1); the same without page 3's (v2);
the same with page 60's reading "quagga" (v3). The save is the flush's own
call, `stat(by_save=True, text_kept=...)`, on the file's new bytes (as
matches_probe's rows make it).

  ST1  a new search for the edited word finds it (master: "no match")
  ST2  F3 after a save that removed page 3's FreeText never stops on page 3
       (master: it does -- the walk's read page kept its hit)
  ST3  with no search, the save itself reads the index again (as a reload)
  ST4  a save that keeps the text (a highlight) reads nothing again
  ST5  the REAL path (the review's F1): page 60's FreeText edited to
       "quagga" and page 3's removed through note_annotation /
       remove_annotation, then flush_pending -- which decides text_kept
       from the marks' kinds and writes with mutool run, no hand-called
       stat(). F3 for "zebra" never stops on page 3 or 60; the count's
       total is the saved file's; a new search finds "quagga" on page 60
  ST6  the real path for a highlight: no text read again, the session,
       cursor and line kept

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && PYTHONDONTWRITEBYTECODE=1 python3 save_text_probe.py
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
from buffer_view import BufferView, RealPhantom, LAID
import PdfPane.core.viewer as V
from PdfPane.core import pdftext as T
from PdfPane.core import renderer as R
from PdfPane.core.renderer import detect_backend

sublime.Phantom = RealPhantom


class _Sheet:
    def __init__(self, view):
        self._view = view

    def view(self):
        return self._view


class _Window:
    """The active window, its front sheet FRONT[0] (the count's in-front
    test asks only that)."""
    def id(self):
        return 9

    def active_sheet(self):
        return _Sheet(FRONT[0])


FRONT = [None]
sublime.active_window = lambda: _Window()


class Tab(BufferView):
    """A tab with its file, as disk_probe's and the review's e2e_save's:
    the flush reads file_name() and the scratch flag and retargets."""

    def __init__(self, path=None, buffer=None):
        BufferView.__init__(self, buffer)
        self.path, self.scratch, self.dirty = path, True, False

    def file_name(self):
        return self.path

    def retarget(self, name):
        self.path = name

    def set_name(self, name):
        pass

    def name(self):
        return os.path.basename(self.path or "")

    def set_scratch(self, flag):
        self.scratch = flag

    def is_scratch(self):
        return self.scratch

    def is_dirty(self):
        return self.dirty or not self.scratch

    def assign_syntax(self, syntax):
        pass

    def run_command(self, name, args=None):
        if name == "pdf_pane_touch":
            return None
        return BufferView.run_command(self, name, args)
FIX = os.path.join(os.path.realpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "PdfPane")), "tests",
    "fixtures")
VERIFY = os.path.join(FIX, "verify.pdf")
RUNS = int(os.environ.get("SAVE_TEXT_RUNS", "3"))
FAIL = []

FREETEXT_JS = """var doc = new PDFDocument(scriptArgs[0]);
for (var i = 2; i < scriptArgs.length; i++) {
  var spec = scriptArgs[i].split(":");
  var page = doc.loadPage(parseInt(spec[0]));
  var a = page.createAnnotation("FreeText");
  a.setRect([100, 100, 400, 140]);
  a.setContents(spec[1]);
  a.update();
  page.update();
}
doc.save(scriptArgs[1], "");
"""


def check(label, ok, detail=""):
    print("%-66s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    sys.stdout.flush()
    if not ok:
        FAIL.append(label)


def kick(v):
    with v.text_cond:
        v._text_wake = True
        v.text_cond.notify()


def settle(v, until, timeout=60.0, step=0.01):
    deadline = time.time() + timeout
    while time.time() < deadline:
        sublime.drain()
        if until():
            return True
        kick(v)
        time.sleep(step)
    sublime.drain()
    return until()


def freetexts(tmp, name, marks):
    """verify.pdf with a FreeText per (0-based page, text)."""
    script = os.path.join(tmp, "freetext.js")
    with open(script, "w") as f:
        f.write(FREETEXT_JS)
    out = os.path.join(tmp, name)
    subprocess.run(["mutool", "run", script, VERIFY, out]
                   + ["%d:%s" % mark for mark in marks], check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return out


class Reads:
    """The backend's stext, counting the index's reads and the XML's."""

    def __init__(self, backend):
        self.real = backend.stext
        self.json = self.xml = 0
        backend.stext = self

    def __call__(self, path, pages, form="json", **kw):
        if form == "json":
            self.json += 1
        else:
            self.xml += 1
        return self.real(path, pages, form, **kw)


def open_tab(path, backend):
    view = BufferView()
    view.extent = LAID
    v = V.Viewer(view, path, backend)
    V.VIEWERS[view.id()] = v
    v.start()
    return v


def open_file_tab(path, backend):
    """A keyed tab with its file, in front, its marks read (the real save
    path needs them)."""
    view = Tab(path)
    view.extent = LAID
    view.settings().set("pdf_pane", True)
    view.settings().set("pdf_pane_view", True)
    view.settings().set("pdf_pane_path", path)
    v = V.Viewer(view, path, backend)
    V.VIEWERS[view.id()] = v
    FRONT[0] = view
    v.start()
    settle(v, lambda: v.layout is not None and v.index_state == "complete"
           and v.annots_state == "ready", 120)
    return v


def tally(v):
    return v.search.tally(v.unreadable_pages, v.index_state != "failed")


def brute(path, query):
    """Every page's XML, search_page: the saved file's own count."""
    backend = detect_backend("mupdf")
    n = len(backend.geometry(path))
    total = 0
    for lo in range(1, n + 1, 16):
        pages = list(range(lo, min(n, lo + 15) + 1))
        raw = backend.stext(path, pages, "xml", page_count=n)
        for number, page in zip(T.page_numbers(raw), T.parse_xml(raw)):
            total += len(T.search_page(page, query, number - 1, T.PLAIN))
    return total


def freetext_on(v, page):
    return [a for a in v.annots_by_page.get(page, ())
            if a.kind == "FreeText"]


def own_save(v, doc, src, text_kept):
    """Our own save: the file now `src`'s bytes, and the flush's claim of
    it (flush: `self.stat(by_save=True, text_kept=...)`)."""
    shutil.copyfile(src, doc)
    st = os.stat(doc)
    os.utime(doc, ns=(st.st_atime_ns, st.st_mtime_ns + 2 * 10 ** 9))
    v.stat(by_save=True, text_kept=text_kept)


tmp = tempfile.mkdtemp(prefix="save text probe ")       # a space, on purpose
try:
    zebra = [(p, "zebra") for p in list(range(11)) + [59]]
    V1 = freetexts(tmp, "v1.pdf", zebra)
    V2 = freetexts(tmp, "v2.pdf", [m for m in zebra if m[0] != 2])
    V3 = freetexts(tmp, "v3.pdf", [m if m[0] != 59 else (59, "quagga")
                                   for m in zebra])
    for run in range(1, RUNS + 1):
        tag = "(run %d)" % run
        # ------------------------------------------------------------ ST1
        mupdf = detect_backend("mupdf")
        doc = os.path.join(tmp, "the doc.pdf")
        shutil.copyfile(V1, doc)
        v = open_tab(doc, mupdf)
        settle(v, lambda: v.layout is not None
               and v.index_state == "complete")
        own_save(v, doc, V3, False)
        v.start_search("quagga", T.PLAIN, page=0)
        settle(v, lambda: v._pending_step is None, 60)
        cursor = v.search.cursor if v.search is not None else None
        check("ST1 %s a new search for the edited word finds it" % tag,
              cursor is not None and cursor[0] == 59,
              "cursor %s, line %r" % (cursor, v.view.get_status(
                  V.FIND_STATUS_KEY)))
        v.close()

        # ------------------------------------------------------------ ST3
        # No search: the index (the right-click menu's text test, inverse
        # search's boxes) is read again by the save itself, as a reload
        # reads it for every document.
        mupdf = detect_backend("mupdf")
        reads = Reads(mupdf)
        shutil.copyfile(V1, doc)
        v = open_tab(doc, mupdf)
        settle(v, lambda: v.layout is not None
               and v.index_state == "complete")
        before = reads.json
        own_save(v, doc, V3, False)
        ok = settle(v, lambda: v.index_state == "complete"
                    and reads.json > before, 60)
        page60 = v.index_probes.get(59) or ()
        check("ST3 %s with no search, the save reads the index again" % tag,
              ok and v.search is None and 59 in v.line_boxes
              and any("quagga" in probe for probe in page60),
              "%d chunk reads after the save, state %s, page 60 %s" % (
                  reads.json - before, v.index_state,
                  [p for p in page60 if "gga" in p or "zebra" in p]))
        v.close()

        # ------------------------------------------------------------ ST2
        mupdf = detect_backend("mupdf")
        shutil.copyfile(V1, doc)
        v = open_tab(doc, mupdf)
        settle(v, lambda: v.layout is not None
               and v.index_state == "complete")
        v.start_search("zebra", T.PLAIN, page=0)
        settle(v, lambda: v._pending_step is None
               and v.search.cursor is not None, 60)
        read_before = sorted(v.search.resolved)
        own_save(v, doc, V2, False)
        visited = []
        for _ in range(12):
            v.step_search(1)
            settle(v, lambda: v._pending_step is None, 60)
            if v.search.cursor is not None:
                visited.append(v.search.cursor[0])
        check("ST2 %s F3 after the FreeText's removal never stops on its page"
              % tag, 2 in read_before and 2 not in visited and 59 in visited,
              "read before the save %s; F3 visited %s" % (
                  read_before[:9], visited))
        v.close()

        # ------------------------------------------------------------ ST4
        mupdf = detect_backend("mupdf")
        reads = Reads(mupdf)
        shutil.copyfile(V1, doc)
        v = open_tab(doc, mupdf)
        settle(v, lambda: v.layout is not None
               and v.index_state == "complete")
        v.start_search("zebra", T.PLAIN, page=0)
        settle(v, lambda: v._pending_step is None, 60)
        before, probes = reads.json, v.index_probes
        cursor = v.search.cursor
        own_save(v, doc, V1, True)
        settle(v, lambda: False, 1.0)
        check("ST4 %s a save that keeps the text reads nothing again" % tag,
              reads.json == before and v.index_probes is probes
              and v.index_state == "complete"
              and v.search.cursor == cursor,
              "%d chunk reads, state %s, cursor %s" % (
                  reads.json - before, v.index_state, v.search.cursor))
        v.close()

        # ------------------------------------------------------- ST5, ST6
        mupdf = detect_backend("mupdf")
        doc = os.path.join(tmp, "the real doc.pdf")
        shutil.copyfile(V1, doc)
        v = open_file_tab(doc, mupdf)
        v.start_search("zebra", T.PLAIN, page=0)
        settle(v, lambda: v._pending_step is None
               and not tally(v).counting, 60)
        for _ in range(12):             # the walk reads every page it stops on
            v.step_search(1)
            settle(v, lambda: v._pending_step is None, 30)
        read = 2 in v.search.resolved and 59 in v.search.resolved
        ft60, ft3 = freetext_on(v, 59), freetext_on(v, 2)
        ops = (len(ft60) == 1 and len(ft3) == 1
               and v.note_annotation(ft60[0], "quagga") is not None
               and v.remove_annotation(ft3[0]) is not None)
        written = v.flush_pending()
        truth = brute(doc, "zebra")
        settle(v, lambda: v.index_state == "complete"
               and v._pending_step is None, 60)
        visited = []
        for _ in range(14):
            v.step_search(1)
            settle(v, lambda: v._pending_step is None, 30)
            if v.search.cursor is not None:
                visited.append(v.search.cursor[0])
        settle(v, lambda: not tally(v).counting, 60)
        total = tally(v).total
        check("ST5 %s the real save: F3 never on page 3 or 60, the total "
              "the saved file's" % tag,
              read and ops and written and visited and 2 not in visited
              and 59 not in visited and total == truth,
              "read before %s, ops %s, written %s; visited %s; total %s, "
              "brute %d" % (read, ops, written, visited, total, truth))
        v.start_search("quagga", T.PLAIN, page=0)
        settle(v, lambda: v._pending_step is None
               and not tally(v).counting, 60)
        cursor = v.search.cursor
        check("ST5 %s the real save: a new search finds 'quagga' on page 60"
              % tag, cursor is not None and cursor[0] == 59
              and tally(v).total == 1,
              "cursor %s, %r" % (cursor, v.view.get_status(
                  V.FIND_STATUS_KEY)))
        # ST6: a highlight through the same path keeps everything
        v.start_search("zebra", T.PLAIN, page=0)
        settle(v, lambda: v._pending_step is None
               and not tally(v).counting, 60)
        reads = Reads(mupdf)
        probes, session, cursor = v.index_probes, v.search, v.search.cursor
        line = v.view.get_status(V.FIND_STATUS_KEY)
        v.add_pending(R.PageAnnotation(
            0, "Highlight", [(72.0, 72.0, 200.0, 90.0)], "",
            V.HIGHLIGHT_COLOUR))
        written = v.flush_pending()
        settle(v, lambda: False, 1.5)
        check("ST6 %s the real path, a highlight: no text read again, the "
              "search kept" % tag,
              written == 1 and reads.json == 0 and reads.xml == 0
              and v.index_probes is probes and v.search is session
              and session.cursor == cursor
              and v.view.get_status(V.FIND_STATUS_KEY) == line,
              "written %s, json %d, xml %d" % (written, reads.json,
                                                reads.xml))
        v.close()
finally:
    shutil.rmtree(tmp)

print()
print("FAILED: %s" % FAIL if FAIL else "all passed")
sys.exit(1 if FAIL else 0)

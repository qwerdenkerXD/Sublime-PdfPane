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
from PdfPane.core.renderer import detect_backend

sublime.Phantom = RealPhantom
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
    """The backend's stext, counting the index's reads."""

    def __init__(self, backend):
        self.real = backend.stext
        self.json = 0
        backend.stext = self

    def __call__(self, path, pages, form="json", **kw):
        if form == "json":
            self.json += 1
        return self.real(path, pages, form, **kw)


def open_tab(path, backend):
    view = BufferView()
    view.extent = LAID
    v = V.Viewer(view, path, backend)
    V.VIEWERS[view.id()] = v
    v.start()
    return v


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
finally:
    shutil.rmtree(tmp)

print()
print("FAILED: %s" % FAIL if FAIL else "all passed")
sys.exit(1 if FAIL else 0)

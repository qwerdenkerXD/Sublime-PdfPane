"""Find All's source links through `\\include` (find-all design v3.9, row
S9): a `main.tex` that `\\include`s `chap.tex`, built here with
`pdflatex -synctex=1` in a folder whose name has a space, read by the REAL
MuPDF backend and searched by the real Viewer, listed by its list driver,
and a listed match on the chapter's page looked up by `source_of_hit`
through the REAL `synctex` binary. The link must name the chapter's file,
by its absolute path, at the match's line -- not `main.tex`, which a lookup
ignoring the record's own path would say. A missing pdflatex, mutool or
synctex FAILS the row; it never skips: a green run that read nothing would
say nothing. Only `sublime` is stubbed.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 include_probe.py
"""
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import PdfPane.core.viewer as V
from PdfPane.core import listing, pdftext
from PdfPane.core.layout import Layout
from PdfPane.core.renderer import detect_backend

FAILURES = []
MAIN = r"""\documentclass{article}
\begin{document}
Main page text before the chapter.
\include{chap}
Main text after.
\end{document}
"""
CHAP = r"""\section{Chapter}
First line of the anchor chapter.

Second paragraph with anchor again.
"""


def check(label, ok, detail=""):
    print("%-64s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAILURES.append(label)


class FakeView(sublime.ViewPhantoms):  # the buffer's phantoms (harness)
    def __init__(self):
        self._status = {}
        self._settings = sublime._Settings()
        self._text = ""
        self.scroll = 0.0

    def id(self): return 1
    def buffer_id(self): return 901
    def is_valid(self): return True
    def window(self): return None
    def line_height(self): return 18.0
    def viewport_position(self): return (0.0, self.scroll)
    def em_width(self): return 8.25  # the shield's 11 (Consolas, rig RI-4)
    def viewport_extent(self): return (840.0, 900.0)
    def set_viewport_position(self, pos, animate=True): self.scroll = pos[1]
    def text_point(self, row, col): return row
    def set_status(self, k, v): self._status[k] = v
    def erase_status(self, k): self._status.pop(k, None)
    def settings(self): return self._settings
    def style(self): return {"background": "#303841", "foreground": "#d8dee9"}
    def size(self): return len(self._text)
    def set_read_only(self, flag): pass

    def run_command(self, name, args=None):
        if name == "pdf_pane_replace":
            self._text = args["text"]


class Sink(listing.Holder):
    """A list's sink, as core/matches.py is one: rows and the last status."""

    def __init__(self):
        self.rows = []
        self.last = None

    def list_rows(self, rows):
        self.rows.extend(rows)

    def list_status(self, status):
        self.last = status


def settle(v, until, timeout=30.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        with v.text_cond:
            v._text_wake = True
            v.text_cond.notify()
        sublime.drain()
        if until():
            return True
        time.sleep(0.01)
    sublime.drain()
    return until()


folder = tempfile.mkdtemp(prefix="include probe ")      # a space, on purpose
try:
    tools = {name: shutil.which(name) for name in ("pdflatex", "mutool",
                                                   "synctex")}
    check("pdflatex, mutool and synctex are here (a missing one fails)",
          all(tools.values()), repr(tools))
    if not all(tools.values()):
        raise SystemExit(1)
    with open(os.path.join(folder, "main.tex"), "w") as f:
        f.write(MAIN)
    with open(os.path.join(folder, "chap.tex"), "w") as f:
        f.write(CHAP)
    for _ in range(2):
        built = subprocess.run(
            ["pdflatex", "-synctex=1", "-interaction=nonstopmode",
             "main.tex"], cwd=folder, capture_output=True, text=True,
            timeout=120)
    pdf = os.path.join(folder, "main.pdf")
    check("the fixture built with SyncTeX", built.returncode == 0
          and os.path.isfile(pdf)
          and os.path.isfile(os.path.join(folder, "main.synctex.gz")),
          built.stdout[-200:] if built.returncode else "")

    backend = detect_backend("mupdf")
    view = FakeView()
    v = V.Viewer(view, pdf, backend)
    v.layout = Layout(backend.geometry(pdf), chrome=24.0)
    v.layout.set_width(800)
    v.width = 800
    v.write_buffer()
    v._claim(os.stat(pdf))
    check("its sidecar is usable", v.find_sidecar() is not None
          and v.sync_usable() and V.synctex_tool() is not None, "")
    v.start_search("anchor", pdftext.PLAIN)
    sink = Sink()
    sub, line = v.list_open("s9", sink)
    settle(v, lambda: sink.last is not None
           and sink.last.state == listing.DONE)
    chapter_pages = sorted({row.page for row in sink.rows})
    check("the list holds the chapter's matches", len(sink.rows) == 2
          and sink.last.state == listing.DONE, "rows on pages %s, %s"
          % (chapter_pages, sink.last and sink.last.line))
    answers = []
    done = threading.Event()

    def got(answer):
        answers.append(answer)
        done.set()
    for row in sink.rows:
        done.clear()
        why = v.source_of_hit("s9", row, got)
        if why is None:
            settle(v, done.is_set, 30)
    chap = os.path.join(folder, "chap.tex")
    check("each link names chap.tex by its absolute path, at its line",
          len(answers) == 2 and all(
              answer[0] == "source" and os.path.isabs(answer[1])
              and os.path.normpath(answer[1]) == os.path.normpath(chap)
              for answer in answers)
          and [answer[2] for answer in answers] == [2, 4], repr(answers))
    v.close()
except SystemExit:
    pass
finally:
    shutil.rmtree(folder, ignore_errors=True)

print()
print("FAILED: %s" % FAILURES if FAILURES else "all passed")
sys.exit(1 if FAILURES else 0)

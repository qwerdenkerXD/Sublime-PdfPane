"""Rule R end to end (docs/PLAN.md, "Rule R: content proves the SyncTeX
data is another build's"; his adoption 2026-11-30).

Every matrix row of the judge (stale-slack/rethink-judge.md: F1-F5, S1-S3,
C1) as a folder of REAL TeX Live 2023 builds (tests/fixtures/stale, mixed
and stamped as each row measured it), opened in a PDF tab of matches_probe's
fake Sublime, and read through the four places that say what the SyncTeX
data is worth:

  * forward search: the real _run_forward and _forward_done, synctex's run
    stubbed to an empty answer, so the line is "SyncTeX has nothing for
    doc.tex:1" plus the note;
  * inverse search: the real _lookup_source and _inverse_done;
  * Find All: the real list, its real lookups (source_of_hit), the header's
    note and the links' scope;
  * the SyncTeX check: the real PdfPaneSynctexStatusCommand._collect.

The rows use nothing the rule's code added, so the same file runs on master
e63522e (with this branch's harness) and says where the old rule lied. The
expected words are written out here, not taken from synctex.stale_words.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 stale_probe.py [ROW ...]
"""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import threading
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
from buffer_view import BufferView
import matches_probe as MP
from matches_probe import check, settle, pump, field, FakeWindow, FakeBackend
import PdfPane.core.viewer as V
import PdfPane.core.pdfpane as P
import PdfPane.core.findui as F
import PdfPane.core.matches as M

STALE = os.path.join(MP.FIX, "stale")
PAGES = {"pdftex2": 2, "pdftex2b": 2, "pdftex3": 3, "luatex2": 2,
         "xetex2": 2, "dvi2": 2, "dvi2b": 2, "dvi3": 3, "xdv2": 2,
         "xdv2b": 2, "xdv3": 3, "empty": 1}
T = 1796053500 * 10 ** 9
S = 10 ** 9
ROWS = []

FRESH = None
PAGES_LINE = "SyncTeX data is from another build: %s, this PDF has %d"
WRITER = "SyncTeX data was made for a DVI build; %s wrote this PDF"
RECEIPT = "SyncTeX data may not belong to this PDF"
AGE = "SyncTeX data may be from an earlier build: %s older than the PDF"


def row(name):
    def register(function):
        ROWS.append((name, function))
        return function
    return register


def sheets(n):
    return "%d page%s" % (n, "" if n == 1 else "s")


class TexTab(BufferView):
    def __init__(self, path):
        BufferView.__init__(self)
        self.path = path

    def file_name(self):
        return self.path

    def rowcol(self, point):
        return (self.text.count("\n", 0, point),
                point - (self.text.rfind("\n", 0, point) + 1))


class Case:
    """A folder as a matrix row left it, open in a PDF tab: doc.pdf from
    build `pdf`, the sidecar from `sidecar` (default the same), TeX's log
    from `log` (None: none -- `latexmk -c`, a split's out folder), the
    PDF's and the sidecar's mtimes `pdf_at` / `sidecar_at` seconds after
    T; `append`, bytes another program appended to the PDF. SyncTeX
    stubbed: an edit answers doc.tex:12, a view answers nothing."""

    def __init__(self, name, pdf, sidecar=None, log=None, pdf_at=0.0,
                 sidecar_at=0.0, window=None, append=None):
        self.folder = os.path.join(MP.TMP, "case %s" % name)
        shutil.rmtree(self.folder, ignore_errors=True)
        os.makedirs(self.folder)
        self.path = os.path.join(self.folder, "doc.pdf")
        sidecar = sidecar or pdf
        shutil.copyfile(os.path.join(STALE, pdf, "doc.pdf"), self.path)
        self.sidecar = os.path.join(self.folder, "doc.synctex.gz")
        shutil.copyfile(os.path.join(STALE, sidecar, "doc.synctex.gz"),
                        self.sidecar)
        if log is not None:
            shutil.copyfile(os.path.join(STALE, log, "doc.log"),
                            os.path.join(self.folder, "doc.log"))
        self.tex = os.path.join(self.folder, "doc.tex")
        shutil.copyfile(os.path.join(STALE, pdf, "doc.tex"), self.tex)
        if append is not None:               # another program's save
            with open(self.path, "ab") as f:
                f.write(append)
        for path, at in ((self.path, pdf_at), (self.sidecar, sidecar_at)):
            ns = T + int(round(at * S))
            os.utime(path, ns=(ns, ns))
        self.pages = PAGES[pdf]
        self.real = (V.synctex_tool, V.run_synctex)
        V.synctex_tool = lambda pdf=None: types.SimpleNamespace(mode="native",
                                                       argv=["synctex"])
        edit = ("SyncTeX result begin\nOutput:pdf\nInput:%s\nLine:12\n"
                "Column:-1\nSyncTeX result end\n" % self.tex)
        view = "SyncTeX result begin\nSyncTeX result end\n"
        V.run_synctex = lambda spec, args, timeout=20: (
            edit if args[0] == "edit" else view, "")
        self.window = window or FakeWindow()
        self.backend = FakeBackend({p: 1 for p in range(self.pages)})
        rel = os.path.relpath(self.path, MP.TMP)
        self.view, self.v = MP.fake_tab(self.window, self.pages,
                                        self.backend, name=rel)
        self.v.sync_usable = lambda: True
        self.v.find_sidecar()
        self.warm()

    def warm(self):
        """The load's warm-up, where the rule has one (master: none)."""
        warm = getattr(self.v, "warm_sync", None)
        if warm is None:
            return
        warm()
        settle(self.v, lambda: getattr(self.v, "shown_verdict", None)
               is not None, 3)

    def forward(self):
        v, lines = self.v, []
        real_post = v._post
        v._post = lambda gen, cb, on_stale=None, late_line=True, **k: cb()
        try:
            v._run_forward(v.doc_gen, self.tex, 1, 1, False)
        finally:
            v._post = real_post
        lines.append(self.view._st.get("pdfpane_sync") or "")
        return lines[-1]

    def inverse(self):
        found = self.v._lookup_source(0, 10.0, 10.0)
        self.v._inverse_done(*found[1:])
        return self.view._st.get("pdfpane_sync") or ""

    def find_all(self):
        self.window.focus_view(self.view)
        field(self.window, "needle")
        F.act(self.window, "all")
        lst = None
        for _ in range(400):
            M.tick()
            pump(self.v, 0.01)
            lst = M._LISTS.get(self.window.id())
            if lst is not None and lst.sources:
                break
        return lst

    def status(self):
        """The check run from the .tex (as F5 and B9 in matches_probe): it
        finds the open tab's Viewer by the one-document rule."""
        texts = []
        source = TexTab(self.tex)
        source.settings().set("pdf_pane_pdf", self.path)
        self.window.add(source, select=False)
        command = P.PdfPaneSynctexStatusCommand(self.window)
        command._show = texts.append
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                command._collect(source)
            sublime.drain()
        finally:
            self.window.remove(source)
        return [line.strip() for text in texts for line in text.splitlines()
                if line.strip().startswith(("STALE", "MAYBE STALE",
                                            "fresh", "not judged"))]

    def close(self):
        V.synctex_tool, V.run_synctex = self.real
        lst = M._LISTS.get(self.window.id())
        if lst is not None:
            lst.retire(destroy=True)
        MP.done_closing(self.v)
        self.window.remove(self.view)


def judge(label, case, words, sure=False):
    """The four places, against `words` (None: nothing said; else the
    sentence, `sure` for the STALE status, else MAYBE STALE)."""
    try:
        note = "" if words is None else "  (%s)" % words
        line = case.forward()
        check("%s forward search" % label,
              line == "PdfPane: SyncTeX has nothing for doc.tex:1" + note,
              repr(line))
        line = case.inverse()
        check("%s inverse search" % label,
              line == "PdfPane: doc.tex:12" + note, repr(line))
        lst = case.find_all()
        head = lst._head_text() if lst is not None else ""
        want_scope = M.LINK_SCOPE if words is None else M.LINK_DIM_SCOPE
        noted = "" if words is None else \
            "  (%s -- links may be off)" % words
        check("%s Find All's note and links" % label,
              lst is not None and lst.sources
              and head.endswith(noted) and ("SyncTeX" in head) == bool(words)
              and lst.link_scope == want_scope,
              repr((head, lst.link_scope if lst else None)))
        status = case.status()
        want = (["fresh: "] if words is None else
                ["%s: %s" % ("STALE" if sure else "MAYBE STALE", words)])
        check("%s the SyncTeX check" % label,
              len(status) == 1 and status[0].startswith(want[0])
              and (words is None or status == want), repr(status))
    finally:
        case.close()


# ----------------------------------------------------------------------
# F1-F5: fresh builds, and what time can only suggest
# ----------------------------------------------------------------------

@row("F1")
def _():
    """Fresh direct builds: pdflatex, lualatex, an empty page -- the
    receipt matches. A guard: master is fresh too."""
    for build in ("pdftex2", "luatex2", "empty"):
        judge("F1 %s fresh" % build,
              Case("f1 " + build, build, log=build, sidecar_at=0.0003),
              FRESH)


@row("F1-STEP")
def _():
    """A backward WSL clock step of 3.1 s (the largest seen) between the
    PDF and its sidecar: the receipt reads no clock, and after `-c` (no
    log) 3.1 s is inside the 5 s allowance. Red on master (2 s slack: "3
    seconds older -- rebuild it", a lie). Revert: the receipt arm off ->
    the log-kept half still fresh (age 3.1 < 5); the allowance 2 s -> red."""
    judge("F1-STEP receipt", Case("f1 step", "pdftex2", log="pdftex2",
                                  sidecar_at=-3.1), FRESH)
    judge("F1-STEP after -c", Case("f1 step c", "pdftex2",
                                   sidecar_at=-3.1), FRESH)


@row("F1-FOREIGN")
def _():
    """Another program's incremental save of a pdfTeX PDF, 10 minutes after
    the build (X-POSTPROCESS): the first B bytes still end in %%EOF, so the
    receipt says fresh, at any age. Red on master (a sure "10 minutes older
    -- rebuild it", a lie: the data fits). Revert: the receipt's match off
    -> the age hedge."""
    judge("F1-FOREIGN an incremental foreign save",
          Case("f1 foreign", "pdftex2", log="pdftex2", sidecar_at=-600.0,
               append=b"\n9 0 obj\n<< /Foreign true >>\nendobj\n%%EOF\n"),
          FRESH)


@row("F2")
def _():
    """xelatex: no byte count in its log, so the age arm: fresh at
    -0.031 s (a guard) and through a 3.1 s step (red on master)."""
    judge("F2 xelatex", Case("f2", "xetex2", log="xetex2",
                             sidecar_at=0.031), FRESH)
    judge("F2 xelatex, a step", Case("f2 step", "xetex2", log="xetex2",
                                     sidecar_at=-3.1), FRESH)


@row("F3")
def _():
    """A DVI route's converter writes the PDF after the sidecar: fresh at
    +7.81 s (the 969-page rebuild), +15.7 s (the largest fresh gap
    measured), +59 s, and -pdfxe at +5.06 s. Red on master ("7 seconds
    older -- rebuild it" on every large DVI build). Revert: AGE_HEDGE's
    dvi/xdv at 5 s -> red."""
    for build, gap in (("dvi2", 7.81), ("dvi2", 15.7), ("dvi2", 59.0),
                       ("xdv2", 5.06)):
        judge("F3 %s +%s s" % (build, gap),
              Case("f3 %s %s" % (build, gap), build, log=build,
                   pdf_at=gap), FRESH)


@row("F4")
def _():
    """A DVI rebuild in flight (X-CONVERTING): the next build's sidecar
    beside the old PDF. A changed page count says so, sure, with no
    "rebuild it" (his wording: true while it converts); the same page
    count says nothing (declared). Red on master: silent (the new sidecar
    is newer). Revert: the pages arm off -> red."""
    judge("F4 961 -> 969 shape", Case("f4 more", "dvi2", sidecar="dvi3",
                                      log="dvi3", sidecar_at=12.0),
          PAGES_LINE % (sheets(3), 2), sure=True)
    judge("F4 the same pages", Case("f4 same", "dvi2", sidecar="dvi2b",
                                    log="dvi2b", sidecar_at=12.0), FRESH)


@row("F5")
def _():
    """The converter re-run alone, 61.88 s after its TeX pass: a true
    hedge with its age. Red on master (a sure "1 minute older -- rebuild
    it"). Revert: the age arm sure -> red (STALE)."""
    judge("F5 reconvert", Case("f5", "dvi2", log="dvi2", pdf_at=61.88),
          AGE % "1 minute")


# ----------------------------------------------------------------------
# S1: a PDF copied in; S2: latexmk's -auxdir/-outdir split
# ----------------------------------------------------------------------

@row("S1-ATTACKS")
def _():
    """The attacks' copies (copy-pdfdvi, s-copy, review ccp and ccp-p): a
    pdfTeX PDF of other pages over a DVI build after `latexmk -c`, cp
    (+9.99 s) and cp -p (+8 s): the pages line, sure. Red on master
    ("9 seconds older -- rebuild it"). Revert: the pages arm off -> the
    writer line, red."""
    for how, at in (("cp", 9.99), ("cp -p", 8.0)):
        judge("S1 %s" % how, Case("s1 " + how, "pdftex3", sidecar="dvi2",
                                  pdf_at=at),
              PAGES_LINE % (sheets(2), 3), sure=True)


@row("S1-WRITER")
def _():
    """#5, #6: a pdfTeX PDF of the same pages over a -pdfdvi build, newer
    (+7.0 s) and EARLIER (-7.3 s, cp -p of an earlier build); and a LuaTeX
    PDF over a -pdfxe build. The writer line, sure. Red on master (the
    earlier copy silent; the others "older -- rebuild it"). Revert: the
    writer arm off -> red."""
    for at in (7.0, -7.3):
        judge("S1 writer %+.1f s" % at,
              Case("s1 writer %s" % at, "pdftex2", sidecar="dvi2",
                   log="dvi2", pdf_at=at), WRITER % "pdfTeX", sure=True)
    judge("S1 writer LuaTeX", Case("s1 writer lua", "luatex2",
                                   sidecar="xdv2", pdf_at=3.0),
          WRITER % "LuaTeX", sure=True)


@row("S1-PULLED")
def _():
    """#7: a converter's PDF of the same pages pulled in within 60 s:
    silent (X-STALE-QUICKPULL, declared -- master's 2 s clock flagged it,
    the clock that lies on F3). #8: 62.5 s: the age hedge. Revert: the
    dvi allowance 5 s -> #7 hedges and F3 goes red."""
    judge("S1 #7 pulled quickly (declared)",
          Case("s1 pulled", "dvi2b", sidecar="dvi2", log="dvi2",
               pdf_at=5.6), FRESH)
    judge("S1 #8 pulled late", Case("s1 pulled late", "dvi2b",
                                    sidecar="dvi2", log="dvi2",
                                    pdf_at=62.5), AGE % "1 minute")


@row("S1-PDFTEX")
def _():
    """#9: pdfTeX over pdfTeX after `-c` (no log), +6.8 s: the age hedge.
    #10-#14: the log kept -- the receipt's hedge at +0.68, +7.63, -7.63
    (cp -p of an EARLIER build), +0.63 s. Red on master (#10, #13, #14
    silent; #9, #11, #12 a sure "older -- rebuild it"). Revert: the receipt
    arm off -> #10, #13, #14 silent."""
    judge("S1 #9 after -c", Case("s1 9", "pdftex2b", sidecar="pdftex2",
                                 pdf_at=6.8), AGE % "6 seconds")
    for n, at in ((10, 0.68), (11, 7.63), (13, -7.63), (14, 0.63)):
        judge("S1 #%d receipt %+.2f s" % (n, at),
              Case("s1 %d" % n, "pdftex2b", sidecar="pdftex2",
                   log="pdftex2", pdf_at=at), RECEIPT)


@row("S2")
def _():
    """latexmk -auxdir != -outdir: no log beside the pair in out/. A
    no-synctex -pdf rebuild of the same pages: the age hedge (7.47, 10.72
    s); pages changed on every route: sure; -pdfdvi/-pdfxe with the same
    pages: silent (X-STALE-AUXSPLIT, declared). Red on master: the
    sure "older -- rebuild it"."""
    judge("S2 -pdf +7.47 s", Case("s2 7", "pdftex2b", sidecar="pdftex2",
                                  pdf_at=7.47), AGE % "7 seconds")
    judge("S2 -pdf +10.72 s", Case("s2 10", "pdftex2b", sidecar="pdftex2",
                                   pdf_at=10.72), AGE % "10 seconds")
    for pdf, sidecar in (("pdftex3", "pdftex2"), ("dvi3", "dvi2"),
                         ("xdv3", "xdv2")):
        judge("S2 pages %s" % pdf, Case("s2 " + pdf, pdf, sidecar=sidecar,
                                        pdf_at=8.0),
              PAGES_LINE % (sheets(2), 3), sure=True)
    judge("S2 -pdfdvi same pages (declared)",
          Case("s2 dvi", "dvi2b", sidecar="dvi2", pdf_at=17.3), FRESH)
    judge("S2 -pdfxe same pages (declared)",
          Case("s2 xdv", "xdv2b", sidecar="xdv2", pdf_at=8.86), FRESH)


# ----------------------------------------------------------------------
# S3: PdfPane's own saves
# ----------------------------------------------------------------------

def mutool_save(path, how):
    """A real mutool save of one note, as PdfPane's own save writes one:
    `incremental` (the append PdfPane makes) or a full rewrite."""
    script = ("var d = Document.openDocument(%s); var p = d.loadPage(0);"
              "var a = p.createAnnotation('Text'); a.setRect([10,10,30,30]);"
              "a.update(); d.save(%s, %s);"
              % (json.dumps(path), json.dumps(path),
                 json.dumps("incremental" if how == "incremental"
                            else "garbage")))
    js = path + ".js"
    with open(js, "w") as f:
        f.write(script)
    try:
        subprocess.run(["mutool", "run", js], check=True, timeout=60,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    finally:
        os.remove(js)


@row("S3")
def _():
    """Our own save: a real mutool incremental save of a note, claimed as
    our save, 33 minutes on -- fresh (a guard: master compares the kept
    built_ns too). A full save in the session keeps the build's facts
    read at its claim: fresh. Reopened after the full save, the facts are
    read again from MuPDF's bytes: the receipt's hedge (X-OWN-FULL-SAVE,
    declared; only a repaired file is saved whole). Revert: the facts
    re-read at every claim -> the session's full save hedges."""
    for how in ("incremental", "full"):
        case = Case("s3 " + how, "pdftex2", log="pdftex2")
        try:
            case.forward()                  # the facts read at the claim
            mutool_save(case.path, how)
            later = T + 33 * 60 * S
            os.utime(case.path, ns=(later, later))
            case.v._claim(os.stat(case.path), by_save=True)
            line = case.forward()
            check("S3 %s save, the same session: fresh" % how,
                  line == "PdfPane: SyncTeX has nothing for doc.tex:1",
                  repr(line))
        finally:
            case.close()
    case = Case("s3 reopen", "pdftex2", log="pdftex2")
    path = case.path
    case.close()
    mutool_save(path, "full")
    view, v = MP.fake_tab(FakeWindow(), 2, FakeBackend(),
                          name=os.path.relpath(path, MP.TMP))
    try:
        found = v._lookup_source(0, 10.0, 10.0)
        check("S3 a full save, reopened: the receipt's hedge (declared)",
              found[4] is True and (found[5] == RECEIPT
                                    if isinstance(found[5], str) else False),
              repr(found[4:]))
    finally:
        MP.done_closing(v)


# ----------------------------------------------------------------------
# C1, the reload, the warm-up
# ----------------------------------------------------------------------

# ----------------------------------------------------------------------
# A new build under the open tab (the review's F1: Viewer._new_build)
# ----------------------------------------------------------------------

def rebuilt(case, pdf=None, sidecar=None, log=None, at=0.0):
    """Files replaced under the open tab as a build or a copy leaves them
    (from fixture builds), stamped `at` seconds after T, then the reload's
    own steps: the claim (not our save), find_sidecar, the warm-up (the
    review's rvw_probe.py)."""
    for build, leaf in ((pdf, "doc.pdf"), (sidecar, "doc.synctex.gz"),
                        (log, "doc.log")):
        if build is not None:
            shutil.copyfile(os.path.join(STALE, build, leaf),
                            os.path.join(case.folder, leaf))
    ns = T + int(round(at * S))
    os.utime(case.path, ns=(ns, ns))
    if sidecar is not None:
        os.utime(case.sidecar, ns=(ns, ns))
    v = case.v
    v._claim(os.stat(case.path))
    v.find_sidecar()
    seq = getattr(v, "_build_seq", None)
    case.warm()
    if seq is not None:
        settle(v, lambda: v.shown_verdict is not None
               and v.shown_verdict[0] == seq, 3)


NONE = "PdfPane: SyncTeX has nothing for doc.tex:1"


@row("NB-REBUILD")
def _():
    """A copy-in on screen (S1 #10's receipt hedge), then a real rebuild in
    place, the tab open: the PDF that fits the log and sidecar reads fresh.
    Revert: _new_build's body `pass` -> the copy-in's MISMATCH kept, a false
    hedge."""
    case = Case("nb rebuild", "pdftex2b", sidecar="pdftex2", log="pdftex2",
                pdf_at=0.68)
    try:
        first = case.forward()
        rebuilt(case, pdf="pdftex2", sidecar="pdftex2", at=30.0)
        line = case.forward()
        check("NB-REBUILD a copy-in hedged, then a rebuild: fresh",
              first == NONE + "  (%s)" % RECEIPT and line == NONE,
              repr((first, line)))
    finally:
        case.close()


@row("NB-COPYIN")
def _():
    """A fresh pair on screen (its MATCH read), then a pdfTeX PDF of the
    same pages copied over it, the tab open: the receipt's hedge. Revert:
    _new_build's body `pass` -> the fresh build's MATCH kept, silent."""
    case = Case("nb copyin", "pdftex2", log="pdftex2")
    try:
        first = case.forward()
        rebuilt(case, pdf="pdftex2b", at=0.68)
        line = case.forward()
        check("NB-COPYIN fresh, then a same-page copy-in: the hedge",
              first == NONE and line == NONE + "  (%s)" % RECEIPT,
              repr((first, line)))
    finally:
        case.close()


@row("NB-WRITER")
def _():
    """A -pdfdvi pair on screen (a converter's mark read), then a pdfTeX PDF
    of the same pages copied in, the tab open: the writer line. Revert:
    _new_build's body `pass` -> the converter's mark kept, silent."""
    case = Case("nb writer", "dvi2", log="dvi2")
    try:
        first = case.forward()
        rebuilt(case, pdf="pdftex2", at=7.0)
        line = case.forward()
        check("NB-WRITER a DVI pair, then a pdfTeX copy: the writer line",
              first == NONE and line == NONE + "  (%s)" % (WRITER % "pdfTeX"),
              repr((first, line)))
    finally:
        case.close()


@row("C1")
def _():
    """No file read on the UI thread: Find All's list opens, draws its
    link scope and words its note from the worker's last verdict and the
    answer's own sentence. Every os.stat and open of the case's files on
    the main thread is counted while the list opens and answers (the
    lookups' own worker reads are not). Red on master (_link_scope's
    staleness stats the sidecar and the PDF there)."""
    case = Case("c1", "pdftex3", sidecar="dvi2", pdf_at=9.0)
    main = threading.main_thread()
    seen = []
    real_stat, real_open = os.stat, open
    import builtins

    def stat(path, *a, **k):
        if threading.current_thread() is main \
                and str(path).startswith(case.folder):
            seen.append(("stat", os.path.basename(str(path))))
        return real_stat(path, *a, **k)

    def opened(path, *a, **k):
        if threading.current_thread() is main \
                and str(path).startswith(case.folder):
            seen.append(("open", os.path.basename(str(path))))
        return real_open(path, *a, **k)
    try:
        os.stat, builtins.open = stat, opened
        try:
            lst = case.find_all()
        finally:
            os.stat, builtins.open = real_stat, real_open
        reads = [s for s in seen if s[1].startswith("doc.")
                 and not s[1].endswith(".tex")]
        check("C1 Find All's list on the UI thread: no read of the PDF, "
              "the sidecar or the log", reads == [] and lst is not None
              and lst.link_scope == M.LINK_DIM_SCOPE, repr(seen))
    finally:
        case.close()


@row("RELOAD")
def _():
    """A Find All list survives a plugin reload: its stale note (a plain
    str), its dim scope and its answers' (stale, said) carried as plain
    data through _require_plain and JSON, the header the same after.
    Red on master: the note's words."""
    case = Case("reload", "pdftex3", sidecar="dvi2", pdf_at=9.0)
    want = "  (%s -- links may be off)" % (PAGES_LINE % (sheets(2), 3))
    try:
        lst = case.find_all()
        before = lst._head_text()
        data = V._require_plain(M.carry_out(), "matches")
        M.shutdown()
        case.v.list_close(lst.token)
        case.v.list_close("panel:%d" % case.window.id())
        M.carry_in(json.loads(json.dumps(data)))
        M.tick()
        new = M._LISTS.get(case.window.id())
        answers = list(new.sources.values()) if new is not None else []
        check("RELOAD the carried list keeps its note, scope and answers",
              new is not None and new is not lst
              and before.endswith(want) and new._head_text() == before
              and new.link_scope == M.LINK_DIM_SCOPE
              and answers and all(type(a[4]) is bool for a in answers)
              and all(a[5] == PAGES_LINE % (sheets(2), 3)
                      for a in answers if len(a) > 5)
              and len(answers[0]) == 6,
              repr((before, new._head_text() if new else None, answers)))
    finally:
        case.close()


@row("FIRST")
def _():
    """A list made before the worker's first verdict (a rebuild's re-list
    runs before the reload's warm-up): its first stale answer dims the
    links -- none was drawn yet -- and words the note. Revert: the scope
    kept from the list's opening -> plain links."""
    case = Case("first", "pdftex3", sidecar="dvi2", pdf_at=9.0)
    try:
        if hasattr(case.v, "shown_verdict"):
            case.v.shown_verdict = None     # no verdict in yet
        lst = case.find_all()
        check("FIRST a stale first answer dims the links",
              lst is not None and lst.link_scope == M.LINK_DIM_SCOPE
              and lst._head_text().endswith(
                  "  (%s -- links may be off)"
                  % (PAGES_LINE % (sheets(2), 3))),
              repr((lst.link_scope, lst._head_text()) if lst else None))
    finally:
        case.close()


@row("WARM")
def _():
    """The build's facts are read at its claim and kept with it (the
    load's warm-up): a pdfTeX PDF copied in beside another build's pair
    (S1 #10's receipt hedge); then a rebuild starts and rewrites the log,
    no receipt in it yet, the copied PDF still on screen -- the kept
    receipt still hedges, at the first search too. Red on master (silent:
    0.68 s). Reverts: no warm-up, or the facts not kept -> no receipt,
    the age 0.68 s, silent."""
    case = Case("warm", "pdftex2b", sidecar="pdftex2", log="pdftex2",
                pdf_at=0.68)
    try:
        # Nothing asked yet: only the load's warm-up has read the build.
        with open(os.path.join(case.folder, "doc.log"), "w") as f:
            f.write("This is pdfTeX, Version 3.141592653-2.6-1.40.25\n")
        line = case.forward()
        again = case.forward()
        want = "PdfPane: SyncTeX has nothing for doc.tex:1  (%s)" % RECEIPT
        check("WARM the next build's log half written: the kept receipt",
              line == want and again == want, repr((line, again)))
    finally:
        case.close()


if __name__ == "__main__":
    MP.run(ROWS)

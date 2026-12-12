"""The declined-reload rule's readers, decider and declined state: the rows
of changed-on-disk/design.md (v9 amended; v5 and v4 where it says "as v5")
that do not run through a save -- D1-D5 (and F3's D1s), D9, D10, D12, D13, D15-D18, D20,
D21, D23, D30; M1 (triage 094 (c)). The save path's rows are in savenet_probe.py (rows 300 + N
are DN there), on the save net's model.

Against the real viewer.py, its real render and text workers and the real
MuPDF backend, wrapped to count each call and to hold one in flight; a
buffer that is really the tab's (buffer_view.py); copies of the fixtures in
a folder whose name has a space. Poll's tick is driven by hand (`tick`),
and set_timeout's queue is drained by hand, so every interleaving a row
names is the one that runs. Each label begins with its row; each row says
the revert that must fail it, and the run's own revert table is in the
build report.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 disk_probe.py [D1 D9 ...]
"""
import collections
import io
import os
import shutil
import sys
import tempfile
import threading
import time
import types
import contextlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
from buffer_view import BufferView, RealPhantom, LAID
import PdfPane.core.viewer as V
import PdfPane.core.pdfpane as P
import PdfPane.core.printing as PR
import PdfPane.core.renderer as R
from PdfPane.core import declined

sublime.Phantom = RealPhantom
FIX = os.path.join(os.path.realpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "PdfPane")), "tests",
    "fixtures")
VERIFY = os.path.join(FIX, "verify.pdf")
SLIDES = os.path.join(FIX, "slides.pdf")
OUTLINE = os.path.join(FIX, "outline.pdf")
FAIL = []
ROOT = tempfile.mkdtemp(prefix="disk probe ")



# The better undo (12.3): `made` and `unfit` read through the history.
def made_of(v):
    """The marks PdfPane made and wrote that the file holds and the tab
    shows."""
    return [e for e in v.history.table.values() if e.mid.startswith("s:")
            and e.file["k"] == "linked" and e.shown is not None]


def unfit_of(v):
    return [e for e in v.history.table.values() if not e.fits]

def check(label, ok, detail=""):
    print("%-72s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


# ------------------------------------------------------------- the backend

class Counting:
    """The real MuPDF backend: every read counted by kind, one call of a
    kind held in flight on request (`hold`), and a step run inside a call,
    before its read (`during`)."""

    KINDS = ("render", "stext", "text", "links", "annotations", "outline",
             "pictures", "geometry")

    def __init__(self, real):
        self.real = real
        self.calls = collections.Counter()
        self.holds = {}
        self.during = {}
        self.after = {}             # kind -> held AFTER the real read

    def hold_after(self, kind):
        """The next call of `kind` reads, then waits: a read in flight
        whose bytes are the file as it was."""
        entered, release = threading.Event(), threading.Event()
        self.after[kind] = (entered, release)
        return entered, release

    def _after(self, kind, result):
        held = self.after.pop(kind, None)
        if held is not None:
            held[0].set()
            held[1].wait(30)
        return result

    def hold(self, kind, skip=0):
        """The next call of `kind` after `skip` more is held in flight."""
        entered, release = threading.Event(), threading.Event()
        self.holds[kind] = [entered, release, skip]
        return entered, release

    def _gate(self, kind):
        self.calls[kind] += 1
        held = self.holds.get(kind)
        if held is not None and held[2] > 0:
            held[2] -= 1
            held = None
        elif held is not None:
            del self.holds[kind]
        if held is not None:
            held[0].set()
            held[1].wait(30)
        step = self.during.pop(kind, None)
        if step is not None:
            step()

    def render(self, *a, **k):
        self._gate("render")
        return self._after("render", self.real.render(*a, **k))

    def render_tinted(self, *a, **k):
        self._gate("render")
        return self.real.render_tinted(*a, **k)

    def stext(self, *a, **k):
        self._gate("stext")
        return self.real.stext(*a, **k)

    def text(self, *a, **k):
        self._gate("text")
        return self.real.text(*a, **k)

    def links(self, *a, **k):
        self._gate("links")
        return self.real.links(*a, **k)

    def annotations(self, *a, **k):
        self._gate("annotations")
        return self.real.annotations(*a, **k)

    def outline(self, *a, **k):
        self._gate("outline")
        return self.real.outline(*a, **k)

    def geometry(self, *a, **k):
        self._gate("geometry")
        return self.real.geometry(*a, **k)

    def pictures(self, *a, **k):
        """Copy > Image's scan (F3): a read like the others."""
        self._gate("pictures")
        return self.real.pictures(*a, **k)

    def __getattr__(self, name):
        return getattr(self.real, name)

    def reads(self):
        return sum(self.calls[k] for k in self.KINDS if k != "geometry")


REAL = R.detect_backend("mupdf")


# ------------------------------------------------------------- the editor

def settle(until, timeout=30.0):
    """Drain until `until()` holds: workers and threads run meanwhile."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        sublime.drain()
        if until():
            return True
        time.sleep(0.01)
    sublime.drain()
    return until()


def pump(seconds=0.3):
    """The editor idle for a moment: deliveries land."""
    deadline = time.time() + seconds
    while time.time() < deadline:
        sublime.drain()
        time.sleep(0.01)


def tick(v):
    """Poll's tick, due now (every 0.7 s), and the decide it posts."""
    v.last_stat = 0.0
    v.poll()
    sublime.drain()


def copy_of(name, source=VERIFY):
    folder = tempfile.mkdtemp(prefix="a case ", dir=ROOT)
    path = os.path.join(folder, name)
    shutil.copy(source, path)
    return path


def replaced(path, source=OUTLINE):
    """Another program writes the PDF (a build): another file, a later
    mtime."""
    stamp = os.path.getmtime(path) + 30
    temp = path + ".new"
    shutil.copyfile(source, temp)
    os.utime(temp, (stamp, stamp))
    os.replace(temp, path)


def put_back(path, source, claim):
    """The claimed file put back, its (mtime_ns, size) as claimed."""
    shutil.copyfile(source, path)
    os.utime(path, ns=(claim[0], claim[0]))


class Tab(BufferView):
    """A PdfPane tab: a BufferView that names its file and has Sublime's
    scratch flag; dirty when not scratch (a mark made it so) or when a row
    says so."""

    def __init__(self, path=None, buffer=None):
        BufferView.__init__(self, buffer)
        self.path = path
        self.scratch = True

    def file_name(self): return self.path
    def retarget(self, name): self.path = name
    def set_name(self, name): pass
    def name(self): return os.path.basename(self.path or "")
    def set_scratch(self, flag): self.scratch = flag
    def is_scratch(self): return self.scratch
    def is_dirty(self): return self.dirty or not self.scratch

    def clone(self):
        return Tab(None, self.store)

    def assign_syntax(self, syntax): pass

    def run_command(self, name, args=None):
        if name == "pdf_pane_touch":
            return None             # a change Sublime counts: dirty already
        return BufferView.run_command(self, name, args)


def open_tab(path, backend=None, dirty=False):
    """A PdfPane tab on `path`, opened by the real start(), laid out and its
    first pages drawn. (view, viewer, backend)."""
    backend = backend or Counting(REAL)
    view = Tab(path)
    view.extent = LAID
    view.dirty = dirty
    view.settings().set("pdf_pane", True)
    view.settings().set("pdf_pane_path", path)
    view.settings().set("pdf_pane_view", True)
    v = V.Viewer(view, path, backend)
    V.VIEWERS[view.id()] = v
    v.start()
    if not settle(lambda: v.layout is not None):
        raise RuntimeError("load: %s" % path)
    settle(lambda: 0 in v.cache and v.links_state != "reading"
           and v.annots_state != "reading" and v.outline_state != "reading",
           10)
    pump(0.2)
    return view, v, backend


def rasters(v):
    """Every page drawn, finished or stretched, and its data."""
    with v.cond:
        kept = dict(v.stale)
        kept.update(v.cache)
    return kept


def mark(v, page=0):
    v.add_pending(R.PageAnnotation(
        page, "Highlight", [(72.0, 72.0, 200.0, 90.0)], "",
        V.HIGHLIGHT_COLOUR))


@contextlib.contextmanager
def setting(key, value):
    s = V.settings()
    had, old = key in s, s.get(key)
    s.set(key, value)
    try:
        yield
    finally:
        if had:
            s.set(key, old)
        else:
            s.erase(key)


@contextlib.contextmanager
def dialogs(answers=()):
    """sublime.ok_cancel_dialog recorded: (text,) per call, answered from
    `answers` in order (True: Reload), else Cancel."""
    shown = []
    queue = list(answers)
    real = sublime.ok_cancel_dialog

    def dialog(text, ok_title="", title=""):
        shown.append(text)
        return queue.pop(0) if queue else False
    sublime.ok_cancel_dialog = dialog
    try:
        yield shown
    finally:
        sublime.ok_cancel_dialog = real


def said(view):
    return view._st.get("pdfpane_disk")


def warnings_in(fn):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        fn()
    text = out.getvalue()
    sys.stdout.write(text)
    return text.count("your marks may have moved or gone")


ROWS = collections.OrderedDict()


def row(name):
    """A row registered under its name; a name taken twice is refused at
    import, so a row can never replace another in silence."""
    if name in ROWS:
        raise ValueError("disk_probe: row %r is defined twice" % (name,))

    def register(fn):
        ROWS[name] = fn
        return fn
    return register


def close(*viewers):
    for v in viewers:
        try:
            v.close()
        except Exception:
            pass


# ------------------------------------------------------------------ rows

@row("D1")
def _():
    """reload off; the file replaced; scroll and zoom for 3 s: changed,
    the line on the tab and on a clone, 0 render or stext calls, the drawn
    pages kept. Revert: the state test removed from _next_batch."""
    with setting("reload_on_change", False):
        path = copy_of("d1.pdf")
        view, v, backend = open_tab(path)
        clone = view.clone()
        clone.row_tops = LAID              # laid out, as the tab
        v.place(clone)
        drawn = rasters(v)
        replaced(path)
        tick(v)
        check("D1 changed", v.disk[0] == declined.CHANGED, repr(v.disk))
        check("D1 the line on the tab and on the clone",
              said(view) == declined.disk_line(path)
              and said(clone) == declined.disk_line(path),
              repr((said(view), said(clone))))
        check("D1 the setting on both",
              view.settings().get("pdf_pane_disk_changed") is True
              and clone.settings().get("pdf_pane_disk_changed") is True)
        before = backend.reads()
        deadline = time.time() + 3.0
        zoom = 1.0
        while time.time() < deadline:
            zoom = 1.5 if zoom == 1.0 else 1.0
            v.set_zoom(zoom)
            view.set_viewport_position((0.0, view.y + 900.0))
            tick(v)
            pump(0.1)
        check("D1 no read in 3 s of scrolling and zooming",
              backend.reads() == before,
              repr(dict(backend.calls)))
        check("D1 every drawn page kept, stretched",
              set(rasters(v)) == set(drawn)
              and all(rasters(v)[p] == drawn[p] for p in drawn),
              repr((sorted(drawn), sorted(rasters(v)))))
        close(v)


@row("D1s")
def _():
    """F3: scan work left at the edge. verify.pdf (70 pages, longer than
    one 64-page scan chunk), reload off, the second scan job held; the file
    replaced -> `changed`; then released: no further scan call while
    `changed`. Revert: the gate bypass (_next_text_job takes a scan while
    reads are closed) -> red; without "pictures" in KINDS, green under the
    revert too -- the entry is what sees it."""
    with setting("reload_on_change", False):
        path = copy_of("d1s.pdf")
        backend = Counting(REAL)
        entered, release = backend.hold("pictures", skip=1)
        try:
            view, v, backend = open_tab(path, backend)
            check("D1s the second scan job is held",
                  entered.wait(30), repr(dict(backend.calls)))
            replaced(path)
            tick(v)
            check("D1s changed", v.disk[0] == declined.CHANGED, repr(v.disk))
        finally:
            release.set()
        pump(0.3)
        before = backend.reads()
        deadline = time.time() + 1.0
        while time.time() < deadline:
            tick(v)
            pump(0.1)
        check("D1s no further read (pictures counted) while changed",
              backend.reads() == before and v.disk[0] == declined.CHANGED,
              repr(dict(backend.calls)))
        close(v)


@row("D2")
def _():
    """The file replaced while a batch renders: the batch thrown away,
    `paused` set, one tick decides; no raster of the new file cached.
    Revert: deliver's state compare removed."""
    with setting("reload_on_change", False):
        path = copy_of("d2.pdf")
        view, v, backend = open_tab(path)
        entered, release = backend.hold("render")
        backend.during["render"] = lambda: replaced(path, SLIDES)
        with v.cond:
            v.cache.pop(0, None)
            v._html.pop(0, None)
        v.sync_wanted()
        check("D2 a batch in flight", entered.wait(10))
        release.set()
        settle(lambda: 0 not in v.inflight)
        pump(0.3)
        check("D2 thrown away: page 1 not cached, reads paused",
              0 not in v.cache and v.paused and not v.reads_open,
              repr((0 in v.cache, v.paused)))
        check("D2 no state change until the tick",
              v.disk[0] == declined.CLAIMED, repr(v.disk))
        tick(v)
        check("D2 one tick decides: changed, unpaused",
              v.disk[0] == declined.CHANGED and not v.paused, repr(v.disk))
        close(v)


@row("D3")
def _():
    """A render in flight at ctrl+s (vF5): thrown away by claim_gen, asked
    again, and the next raster carries the saved mark. Revert: claim_gen
    not compared in deliver."""
    path = copy_of("d3.pdf")
    view, v, backend = open_tab(path)
    before = v.cache.get(0)
    mark(v)
    # The render has READ the file before the save, and is still in flight.
    entered, release = backend.hold_after("render")
    with v.cond:
        v.cache.pop(0, None)
        v._html.pop(0, None)
    v.sync_wanted()
    check("D3 a render in flight", entered.wait(10))
    renders = backend.calls["render"]
    # ctrl+s's flush, synchronous on the UI thread, while it renders.
    written = v.flush_pending()
    release.set()
    settle(lambda: 0 in v.cache and backend.calls["render"] > renders, 20)
    fresh = V.encode_png(REAL.render(path, [1], v.width,
                                     page_count=v.n_pages())[1])
    check("D3 the mark written", written == 1)
    check("D3 asked again: the next raster is the saved file's, with the "
          "mark", v.cache.get(0) == fresh and v.cache.get(0) != before,
          "same as the saved file: %s" % (v.cache.get(0) == fresh))
    close(v)


@row("D4")
def _():
    """V2 made real: a links pass and an outline pass in flight, ctrl+s
    runs flush_pending synchronously, the deliveries run after it: links
    and outline arrive within one delivery after the save. Revert: the
    immediate re-ask removed (links_state stays absent)."""
    path = copy_of("d4.pdf")
    view, v, backend = open_tab(path)
    mark(v)
    links_in, links_go = backend.hold("links")
    v.links_state = "absent"
    v.start_links()
    check("D4 the links pass in flight", links_in.wait(10))
    # The worker holds the links job; the outline queued behind it.
    v.outline_state = "absent"
    v.start_outline()
    v.flush_pending()
    links_go.set()
    settle(lambda: v.links_state == "ready" and v.outline_state == "ready",
           20)
    check("D4 links and outline arrive after the save",
          v.links_state == "ready" and v.outline_state == "ready",
          repr((v.links_state, v.outline_state)))
    close(v)


@row("D5")
def _():
    """tF6: a render's mismatch while the file is being written changes no
    state; only the tick decides, and an incomplete file is writing, never
    changed. Revert: a reader calling decide."""
    path = copy_of("d5.pdf")
    view, v, backend = open_tab(path)
    with open(VERIFY, "rb") as fh:
        whole = fh.read()

    def half():
        with open(path, "wb") as fh:
            fh.write(whole[:len(whole) // 2])
    entered, release = backend.hold("render")
    backend.during["render"] = half
    with v.cond:
        v.cache.pop(0, None)
    v.sync_wanted()
    entered.wait(10)
    release.set()
    settle(lambda: 0 not in v.inflight)
    pump(0.3)
    check("D5 the reader paused and decided nothing",
          v.paused and v.disk[0] == declined.CLAIMED, repr(v.disk))
    tick(v)
    check("D5 the tick: writing, no line", v.disk[0] == declined.WRITING
          and said(view) is None, repr((v.disk, said(view))))
    close(v)


@row("D9")
def _():
    """vF7, mF2 b: reload off, A -> X -> A -> X, and a delete and restore
    twice: each change enters its state, each A is claimed again and draws.
    Revert: `seen` not set on a put-back."""
    with setting("reload_on_change", False):
        path = copy_of("d9.pdf")
        view, v, backend = open_tab(path)
        claim = v.claim
        states = []
        for step in ("X", "A", "X", "A", "gone", "A", "gone", "A"):
            if step == "X":
                replaced(path)
            elif step == "A":
                put_back(path, VERIFY, claim)
            else:
                os.remove(path)
            tick(v)
            states.append(v.disk[0])
        check("D9 every change its state, every put-back claimed",
              states == ["changed", "claimed", "changed", "claimed", "gone",
                         "claimed", "gone", "claimed"], repr(states))
        renders = backend.calls["render"]
        with v.cond:
            v.cache.clear()
            v._html.clear()
        v.sync_wanted()
        settle(lambda: 0 in v.cache, 10)
        check("D9 the put-back draws", backend.calls["render"] > renders)
        close(v)


@row("D10")
def _():
    """mF2 a: a reload whose read takes long, and a second build during
    it: one more reload after it, and it ends claimed on the second build.
    Revert: a reload started during `reloading`."""
    path = copy_of("d10.pdf")
    view, v, backend = open_tab(path)
    reloads = []
    real = v.reload
    v.reload = lambda: (reloads.append(v.disk[0]), real())
    entered, release = backend.hold("geometry")
    replaced(path, OUTLINE)
    tick(v)
    check("D10 the first reload reads", entered.wait(10))
    replaced(path, SLIDES)              # the second build, during it
    tick(v)
    tick(v)
    release.set()
    settle(lambda: v.disk[0] == declined.CLAIMED)
    tick(v)
    settle(lambda: v.disk[0] == declined.CLAIMED
           and v.claim == V.file_state(path))
    tick(v)
    check("D10 two reloads, the second for the second build; claimed",
          len(reloads) == 2 and v.claim == V.file_state(path)
          and v.disk[0] == declined.CLAIMED,
          repr((reloads, v.disk)))
    close(v)


@row("D12")
def _():
    """R1: a finished PDF without %%EOF near its end replaces the claim:
    writing, no line, nothing read; PdfPane: Reload reads it as it is."""
    path = copy_of("d12.pdf")
    view, v, backend = open_tab(path)
    with open(SLIDES, "rb") as fh:
        data = fh.read()
    cut = data[:-4096] + data[-4096:].replace(b"%%EOF", b"% EOF")
    with open(path, "wb") as fh:
        fh.write(cut)
    os.utime(path, (time.time() + 60, time.time() + 60))
    before = backend.reads()
    tick(v)
    tick(v)
    pump(0.2)
    check("D12 writing, no line, nothing read",
          v.disk[0] == declined.WRITING and said(view) is None
          and backend.reads() == before, repr((v.disk, said(view))))
    v.reload()
    settle(lambda: v.disk[0] == declined.CLAIMED)
    check("D12 PdfPane: Reload reads it as it is",
          v.claim == V.file_state(path) and v.n_pages() == 4,
          repr((v.disk, v.n_pages())))
    close(v)


@row("D13")
def _():
    """Explicit actions in changed, writing and reloading (the dialog
    stubbed): the dialog in changed only, its marks sentence with marks;
    Cancel reads nothing; Reload runs reload() once and not the action.
    Revert: the dialog skipped."""
    with setting("reload_on_change", False):
        path = copy_of("d13.pdf")
        view, v, backend = open_tab(path)
        replaced(path)
        tick(v)
        reloads = []
        real = v.reload
        v.reload = lambda: (reloads.append(1), real())
        before = backend.reads()
        with dialogs() as shown:
            for verb in ("copy text", "highlight text", "extract text",
                         "export a page", "print", "show this line",
                         "look up the source"):
                check("D13 %s in changed: not run" % verb,
                      not v.disk_allows(verb))
            v.copy_page_text(0)
        check("D13 the dialog each time, no marks sentence",
              len(shown) == 7 and all(declined.MARKS_SENTENCE not in t
                                      for t in shown), repr(len(shown)))
        pump(0.3)
        check("D13 Cancel reads nothing, reloads nothing",
              backend.reads() == before and not reloads,
              repr(dict(backend.calls)))
        mark(v)
        with dialogs([True]) as shown:
            v.disk_allows("copy text")
        check("D13 with marks, the marks sentence; Reload: one reload",
              shown and declined.MARKS_SENTENCE in shown[0]
              and len(reloads) == 1, repr(reloads))
        settle(lambda: v.disk[0] == declined.CLAIMED)
        # writing and reloading: their lines, no dialog.
        with open(VERIFY, "rb") as fh:
            whole = fh.read()
        with open(path, "wb") as fh:
            fh.write(whole[:len(whole) // 2])
        tick(v)
        with dialogs() as shown:
            allowed = v.disk_allows("copy text")
        line = view._st.get("pdfpane_sync")
        check("D13 writing: its line, no dialog",
              not allowed and not shown
              and line == declined.writing_line(path), repr(line))
        entered, release = backend.hold("geometry")
        shutil.copy(VERIFY, path)
        real()
        entered.wait(10)
        with dialogs() as shown:
            allowed = v.disk_allows("copy text")
        line = view._st.get("pdfpane_sync")
        release.set()
        check("D13 reloading: its line, no dialog",
              not allowed and not shown
              and line == declined.reloading_line(path), repr(line))
        settle(lambda: v.disk[0] == declined.CLAIMED)
        close(v)


@row("D15")
def _():
    """The one warning (0.5, A7, V1): (a) a reload of a changed file with
    pending marks; (b) with written marks only; (c) no marks; (d) a reload
    of the unchanged file; (e) a restart whose stored identity is not the
    file; (f) three passes with the same marks; (g) a mark added between
    builds; (h) a hand-over in changed with pending marks; (i) a rebuild
    that wiped the written marks, then a second; (j) a restart, a
    hand-over, an adoption over an unchanged file with pending marks; (k)
    the renderer arm's reload with pending marks."""
    path = copy_of("d15.pdf")
    view, v, backend = open_tab(path)

    def build(source=OUTLINE):
        """A rebuild, read: a marked tab is declined (B), and Reload --
        Sublime's box's, or ours -- reads it."""
        replaced(path, source)
        tick(v)
        if v.disk[0] == declined.CHANGED:
            v.reload()
        settle(lambda: v.disk[0] == declined.CLAIMED
               and v.claim == V.file_state(path))
        pump(0.2)

    mark(v)
    check("D15 (a) a changed file, pending marks: once",
          warnings_in(build) == 1)
    check("D15 (f) the next passes with the same marks: none",
          warnings_in(build) == 0 and warnings_in(
              lambda: build(VERIFY)) == 0)
    mark(v, 1)
    check("D15 (g) a mark added between builds: again",
          warnings_in(build) == 1)
    check("D15 (d) a reload of the unchanged file: none",
          warnings_in(lambda: (v.reload(), settle(
              lambda: v.disk[0] == declined.CLAIMED), pump(0.2))) == 0)
    v.drop_pending()
    check("D15 (c) no marks: none", warnings_in(build) == 0)
    # (b): marks written, none pending.
    mark(v)
    v.flush_pending()
    settle(lambda: v.annots_state == "ready")
    view.settings().erase("pdf_pane_warned")
    check("D15 (b) written marks only: once",
          not v.pending and made_of(v) and warnings_in(build) == 1)
    # (i): that rebuild wiped them (another file); a mark made and taken
    # back since (it clears the once-flag, and leaves nothing pending);
    # a second rebuild.
    settle(lambda: v.annots_state == "ready")
    pump(0.3)
    mark(v, 2)
    v.drop_pending()
    check("D15 (i) the written marks gone: none at the next rebuild",
          warnings_in(lambda: build(VERIFY)) == 0,
          repr((len(made_of(v)), len(unfit_of(v)))))
    # (k): the renderer arm over the unchanged file, with marks pending.
    mark(v)
    view.settings().erase("pdf_pane_warned")
    v._renderer_stale = True
    check("D15 (k) the renderer arm's reload: none",
          warnings_in(lambda: (tick(v), settle(
              lambda: not v._renderer_stale
              and v.disk[0] == declined.CLAIMED), pump(0.2))) == 0)
    close(v)

    # (e), (j): a new Viewer of the tab, its stored identity and mirror.
    def restart(change):
        view2 = Tab(path)
        view2.extent = LAID
        for key in ("pdf_pane", "pdf_pane_path", "pdf_pane_view",
                    "pdf_pane_identity", "pdf_pane_pending"):
            view2.settings().set(key, view.settings().get(key))
        if change:
            replaced(path)
        v2 = V.Viewer(view2, path, Counting(REAL))
        V.VIEWERS[view2.id()] = v2

        def go():
            v2.start()
            settle(lambda: v2.layout is not None)
            pump(0.2)
        n = warnings_in(go)
        close(v2)
        return n
    check("D15 (j) a restart over the unchanged file, pending marks: none",
          restart(False) == 0)
    check("D15 (e) a restart, the stored identity not the file: once",
          restart(True) == 1)
    # (h) a hand-over in changed with pending marks.
    path_h = copy_of("d15h.pdf")
    with setting("reload_on_change", False):
        view_h, v_h, _b = open_tab(path_h)
        mark(v_h)
        replaced(path_h)
        tick(v_h)
        heir = view_h.clone()
        heir.row_tops = LAID              # laid out, as the tab
        sublime.made(heir)

        def hand():
            V._backend = Counting(REAL)     # what attach builds the heir with
            P.PdfPaneListener().on_pre_close(view_h)
            view_h.close()
            new = V.for_view(heir)
            settle(lambda: new is not None and new.layout is not None)
            pump(0.2)
            close(new)
        check("D15 (h) a hand-over in changed, pending marks: once",
              warnings_in(hand) == 1)
        close(v_h)


@row("M1")
def _():
    """Triage 094 (c), the marks-ux attack's M1 (master 9b0c399, class 1):
    marks PdfPane has just saved are wiped by the next build, and no line
    says so. Its settle (design v4 and v5 0.5, his decision 2026-11-08:
    "just warn that annotations may move (not how many)"): a highlight
    written into the file, none pending, then a build that rewrites the
    file without it -> the one warning, on the console and the window's
    bar, once; the file without the mark; a second build says nothing
    more. Plant: _marks_to_warn counting pending marks only (master's
    silence)."""
    path = copy_of("m1.pdf")
    view, v, backend = open_tab(path)
    bar = []
    window = sublime.active_window

    class Bar(object):
        """The window's bar, recorded (the tab has no window here)."""
        def status_message(self, text):
            bar.append(text)

        def __getattr__(self, name):
            return getattr(window(), name)
    sublime.active_window = Bar
    try:
        own = len(REAL.annotations(path))   # verify.pdf's own notes
        mark(v, 3)
        v.flush_pending()
        settle(lambda: v.annots_state == "ready" and not v.pending)
        pump(0.2)
        written = len(REAL.annotations(path))
        # Read before the build wipes it (the history follows the file).
        planted = len(made_of(v))

        def build():
            replaced(path, VERIFY)          # the build: no marks in it
            tick(v)
            if v.disk[0] == declined.CHANGED:
                v.reload()
            settle(lambda: v.disk[0] == declined.CLAIMED
                   and v.claim == V.file_state(path))
            pump(0.3)
        first = warnings_in(build)
        line = declined.warning_line(path)
        check("M1 the plant: the highlight written, none pending",
              written == own + 1 and not v.pending and planted == 1,
              repr((own, written, len(v.pending), planted)))
        check("M1 a build wipes the saved highlight: the one warning, "
              "console and bar, once",
              first == 1 and bar.count(line) == 1
              and len(REAL.annotations(path)) == own,
              repr((first, bar, len(REAL.annotations(path)))))
        check("M1 and the next build says nothing more",
              warnings_in(build) == 0 and bar.count(line) == 1, repr(bar))
    finally:
        sublime.active_window = window
        close(v)


@row("D16")
def _():
    """Export and Print in the race, and with his own save during the job:
    each refused with its own true line, nothing written; Print's compare
    passes on an unchanged file. Revert: Print's float _stamp kept."""
    path = copy_of("d16.pdf")
    view, v, backend = open_tab(path)
    out = os.path.join(os.path.dirname(path), "page.png")
    command = P.PdfPaneExportPngCommand(view)
    lines = []
    real_message = sublime.status_message
    sublime.status_message = lambda m: lines.append(m)
    try:
        backend.during["render"] = lambda: replaced(path)
        command._export(v, 1, out)
        settle(lambda: lines and "export" not in lines[-1].lower()
               or len(lines) > 1, 20)
        check("D16 Export in the race: not written, its line",
              not os.path.exists(out)
              and declined.job_moved_line(path, "exported") in lines,
              repr(lines))
    finally:
        sublime.status_message = real_message
    close(v)
    # Print's copy, through the job's own _copy.
    path = copy_of("d16p.pdf")
    view, v, backend = open_tab(path)

    def job():
        folder = tempfile.mkdtemp(prefix="a print ", dir=ROOT)
        j = PR.Job(name="d16p.pdf", path=path, password=None,
                   backend=REAL, pages=[1], marks=[], author="",
                   edit_mode="keep", browser=None, window=None, pixels=1,
                   viewer=v)
        j.folder = folder
        return j

    def refused(j):
        try:
            j._copy()
        except PR._Refused as e:
            return str(e)
        return None
    check("D16 Print, the file unchanged: its compare passes",
          refused(job()) is None)
    j = job()
    replaced(path)
    check("D16 Print in the race: refused with its line",
          refused(j) == declined.job_moved_line(path, "printed"),
          repr(refused(j)))
    put_back(path, VERIFY, v.claim)
    j = job()
    mark(v)
    v.flush_pending()
    check("D16 Print, his save during the job: its own line",
          refused(j) == declined.job_saved_line(path, "printed", "print"),
          repr(refused(j)))
    close(v)


@row("D17")
def _():
    """Control: a clean tab, reload on, an ordinary build: one reload, as
    today; no line."""
    path = copy_of("d17.pdf")
    view, v, backend = open_tab(path)
    reloads = []
    real = v.reload
    v.reload = lambda: (reloads.append(1), real())
    replaced(path)
    tick(v)
    settle(lambda: v.disk[0] == declined.CLAIMED
           and v.claim == V.file_state(path))
    tick(v)
    check("D17 one reload, claimed, no line",
          len(reloads) == 1 and v.disk[0] == declined.CLAIMED
          and said(view) is None, repr((reloads, v.disk, said(view))))
    close(v)


@row("D18")
def _():
    """A3: poll and readers during and after our own save: no state
    change, no line, no warning. A tick posted before the save runs after
    it. Revert: claim_gen ignored by decide."""
    path = copy_of("d18.pdf")
    view, v, backend = open_tab(path)
    V.settings().set("reload_on_change", False)
    mark(v)
    v._pause()                          # a reader's pause: the tick posts
    v._tick_disk()                      # decide(now, ..., old claim_gen)
    posted = len(sublime._pending)
    n = warnings_in(lambda: v.flush_pending())
    sublime.drain()                     # the stale decide runs now
    check("D18 the stale decide changed nothing",
          v.disk[0] == declined.CLAIMED and said(view) is None,
          repr((v.disk, said(view))))
    for _ in range(4):
        tick(v)
        pump(0.1)
    check("D18 the tick posted its decide before the save", posted >= 1,
          repr(posted))
    check("D18 after our own save: claimed, no line, no warning",
          v.disk[0] == declined.CLAIMED and said(view) is None and n == 0
          and v.claim == V.file_state(path), repr(v.disk))
    V.settings().erase("reload_on_change")
    close(v)


@row("D20")
def _():
    """A5: a one-shot of each kind thrown away by an outside change says
    its "nothing was ..." line and leaves no held line; forward search
    during a build repeats once after the reload. Revert: the drop without
    an end."""
    with setting("reload_on_change", False):
        for kind, run, word in (
                ("copy", lambda v: v.copy_page_text(0), "copied"),
                ("highlight", lambda v: v.highlight_at(
                    300.0, v.layout.offsets()[0] + v.layout.chrome + 100.0),
                 "highlighted")):
            path = copy_of("d20%s.pdf" % kind)
            view, v, backend = open_tab(path)
            backend.during["text" if kind == "copy" else "stext"] = \
                lambda: replaced(path)
            run(v)
            settle(lambda: view._st.get("pdfpane_sync")
                   == declined.oneshot_line(path, word), 10)
            check("D20 %s: its line, no held line" % kind,
                  view._st.get("pdfpane_sync")
                  == declined.oneshot_line(path, word) and v.paused,
                  repr(view._st.get("pdfpane_sync")))
            close(v)
    # Forward search during a build: master's on_stale, kept.
    path = copy_of("d20f.pdf")
    view, v, backend = open_tab(path)
    runs = []
    go = threading.Event()
    real_tool, real_run = V.synctex_tool, V.run_synctex
    V.synctex_tool = lambda pdf=None: types.SimpleNamespace(
        mode="native", argv=["synctex"])
    V.run_synctex = lambda spec, args, timeout=20: (
        runs.append(1), go.wait(10), ("", None))[2]
    real_sidecar = V.synctex.newest_sidecar
    V.synctex.newest_sidecar = lambda pdf: pdf + ".synctex.gz"
    real_stale = V.synctex.verdict
    V.synctex.verdict = lambda *a, **k: (False, "", False)
    try:
        v.forward_search(os.path.join(ROOT, "main.tex"), 3)
        settle(lambda: runs, 5)
        replaced(path)
        tick(v)                         # reload on: the build reloads
        go.set()
        settle(lambda: v.disk[0] == declined.CLAIMED
               and v.claim == V.file_state(path))
        settle(lambda: len(runs) >= 2, 5)
        pump(0.3)
        check("D20 forward search during a build: once more after it",
              len(runs) == 2, repr(runs))
    finally:
        V.synctex_tool, V.run_synctex = real_tool, real_run
        V.synctex.newest_sidecar = real_sidecar
        V.synctex.verdict = real_stale
    close(v)


@row("D21")
def _():
    """A6: Find in changed: "search stopped at page k" where it would read;
    the hits it holds still step; after a put-back the walk finishes.
    Revert: no line (the walk parks silently)."""
    with setting("reload_on_change", False):
        path = copy_of("d21.pdf")
        view, v, backend = open_tab(path)
        settle(lambda: v.index_state == "complete", 30)
        claim = v.claim
        replaced(path)
        tick(v)
        text = v.start_search("the", page=0)
        check("D21 changed: the stopped line",
              "search stopped at page" in (text or ""), repr(text))
        put_back(path, VERIFY, claim)
        tick(v)
        settle(lambda: v._pending_step is None, 20)
        found = view._st.get("pdfpane_find") or ""
        check("D21 after the put-back the walk finishes",
              v._pending_step is None and "match" in found, repr(found))
        close(v)


@row("D23")
def _():
    """A clone made during the state has the line and the setting.
    Revert: written only at state changes."""
    with setting("reload_on_change", False):
        path = copy_of("d23.pdf")
        view, v, backend = open_tab(path)
        replaced(path)
        tick(v)
        clone = view.clone()
        clone.row_tops = LAID              # laid out, as the tab
        v.sync_wanted()                 # its Place, as the tab's poll makes
        check("D23 the clone's line and setting",
              said(clone) == declined.disk_line(path)
              and clone.settings().get("pdf_pane_disk_changed") is True,
              repr(said(clone)))
        close(v)


@row("D30")
def _():
    """W10: a claim_gen drop of an index chunk, of XML pages, and of the
    links: restarted at once through the waking starters; a drop outside
    claimed goes into rearm and runs at the edge. Revert: _index_want set
    with no wake (the index sleeps)."""
    path = copy_of("d30.pdf")
    view, v, backend = open_tab(path)
    settle(lambda: v.index_state == "complete", 30)
    # An index chunk in flight at our own save.
    v.index_state = "absent"
    entered, release = backend.hold("stext")
    v.start_index()
    entered.wait(10)
    mark(v)
    v.flush_pending()
    release.set()
    settle(lambda: v.index_state == "complete", 30)
    check("D30 the index chunk read again after our save: complete",
          v.index_state == "complete", repr(v.index_state))
    # XML pages of a walk in flight at our own save.
    entered, release = backend.hold("stext")
    v.start_search("the", page=0)
    entered.wait(10)
    mark(v, 1)
    v.flush_pending()
    release.set()
    settle(lambda: v._pending_step is None, 20)
    check("D30 the walk's XML read again: it lands",
          v._pending_step is None
          and "match" in (view._st.get("pdfpane_find") or ""),
          repr(view._st.get("pdfpane_find")))
    # Links dropped outside claimed (paused): rearm, run at the edge.
    entered, release = backend.hold("links")
    v.links_state = "absent"
    v.start_links()
    entered.wait(10)
    claim = v.claim
    backend.during["links"] = None
    replaced(path)
    release.set()
    settle(lambda: v.links_state == "absent", 10)
    check("D30 links dropped while the file moved: absent, in rearm",
          "links" in v.rearm and v.paused, repr((v.links_state, v.rearm)))
    put_back(path, VERIFY, claim)
    tick(v)
    settle(lambda: v.links_state == "ready", 20)
    check("D30 at the edge into claimed: read", v.links_state == "ready",
          repr(v.links_state))
    close(v)


@row("X1")
def _():
    """The review's X1 (F1): a forward search pressed while a build's reload
    reads the geometry runs once the reload lands -- master's on_stale, kept
    (v5 0.2) -- never refused. As PdfPaneForwardSearchCommand.ready asks:
    disk_allows with its rerun, then forward_search. Revert: refused in
    reloading (synctex never runs)."""
    path = copy_of("x1.pdf")
    view, v, backend = open_tab(path)
    runs = []
    real_tool, real_run = V.synctex_tool, V.run_synctex
    V.synctex_tool = lambda pdf=None: types.SimpleNamespace(mode="native",
                                                   argv=["synctex"])
    V.run_synctex = lambda spec, args, timeout=20: (runs.append(1),
                                                    ("", None))[1]
    real_sidecar = V.synctex.newest_sidecar
    V.synctex.newest_sidecar = lambda pdf: pdf + ".synctex.gz"
    real_stale = V.synctex.verdict
    V.synctex.verdict = lambda *a, **k: (False, "", False)
    tex = os.path.join(ROOT, "main.tex")
    try:
        entered, release = backend.hold("geometry")
        replaced(path)
        tick(v)                     # a clean tab, reload on: the reload
        check("X1 the build's reload reads", entered.wait(10))
        if v.disk_allows("show this line", again=False,
                         rerun=lambda: v.forward_search(tex, 3, loud=True)):
            v.forward_search(tex, 3, loud=True)
        release.set()
        settle(lambda: v.disk[0] == declined.CLAIMED
               and v.claim == V.file_state(path), 20)
        settle(lambda: runs, 5)
        pump(0.3)
        check("X1 forward search pressed during the reload runs once",
              len(runs) == 1, repr((runs, view._st.get("pdfpane_sync"))))
    finally:
        V.synctex_tool, V.run_synctex = real_tool, real_run
        V.synctex.newest_sidecar = real_sidecar
        V.synctex.verdict = real_stale
    close(v)



@row("P14")
def _():
    """The section drop, Part 1 (P1-2, A5): the viewer asks the backend's
    CLASS for geometry_outline, so this probe's Counting -- which forwards
    every other name to the real backend by __getattr__ -- keeps its
    geometry gate: the open and a reload read through geometry(), counted,
    and the outline comes from the worker. Revert: an instance getattr
    (the real geometry_outline reached through __getattr__, the gate and
    its count bypassed)."""
    path = copy_of("p14.pdf")
    view, v, backend = open_tab(path)
    opened = backend.calls["geometry"]
    v.reload()
    settle(lambda: v.disk[0] == declined.CLAIMED and v._reload_hold is None,
           20)
    settle(lambda: v.outline_state == "ready", 10)
    check("P14 the open and a reload read through Counting's geometry gate",
          (opened, backend.calls["geometry"]) == (1, 2),
          repr((opened, dict(backend.calls))))
    check("P14 ... and the outline through the worker",
          backend.calls["outline"] >= 1 and v.outline,
          repr(backend.calls["outline"]))
    close(v)

# ------------------------------------------- the kept forward search (N1, N2)

class _Fwd:
    """The review's (round 2): synctex faked, every run recorded with its
    line; _forward_done counted on the viewer, with the state the tab is in
    when it lands."""

    def __init__(self, v):
        self.v = v
        self.runs = []
        self.dones = []
        self.real = (V.synctex_tool, V.run_synctex, V.synctex.newest_sidecar,
                     V.synctex.verdict)

        def run(spec, args, timeout=20):
            self.runs.append(int(args[2].split(":")[0]))
            return ("", None)
        V.synctex_tool = lambda pdf=None: types.SimpleNamespace(mode="native",
                                                       argv=["synctex"])
        V.run_synctex = run
        V.synctex.newest_sidecar = lambda pdf: pdf + ".synctex.gz"
        V.synctex.verdict = lambda *a, **k: (False, "", False)
        real_done = v._forward_done

        def done(tex_path, line, *rest):
            self.dones.append((line, v.disk[0], v.claim == V.file_state(
                v.path)))
            return real_done(tex_path, line, *rest)
        v._forward_done = done

    def press(self, line):
        """As PdfPaneForwardSearchCommand.ready asks."""
        v = self.v
        tex = os.path.join(ROOT, "main.tex")
        if v.disk_allows("show this line", again=False,
                         rerun=lambda: v.forward_search(tex, line,
                                                        loud=True)):
            v.forward_search(tex, line, loud=True)

    def lines(self):
        return [d[0] for d in self.dones]

    def restore(self):
        (V.synctex_tool, V.run_synctex, V.synctex.newest_sidecar,
         V.synctex.verdict) = self.real


def _truncate(path, source=OUTLINE):
    """A build half way through writing the PDF: no %%EOF at its end, a
    later mtime."""
    with open(source, "rb") as fh:
        data = fh.read()
    with open(path, "wb") as fh:
        fh.write(data[:len(data) // 2])
    stamp = time.time() + 60
    os.utime(path, (stamp, stamp))


def _writing_then(path, v, f, line=3):
    """A build writing the PDF, a press for `line` kept: the state the row
    goes on from."""
    _truncate(path)
    tick(v)
    check("the build writes: writing", v.disk[0] == declined.WRITING,
          repr(v.disk))
    f.press(line)


@row("Y1")
def _():
    """The review's Y1 (round 2): pressed twice during the reload (lines 3,
    then 7): one run, the latest press's line, after the reload lands.
    Revert: every press kept (append)."""
    path = copy_of("y1.pdf")
    view, v, backend = open_tab(path)
    f = _Fwd(v)
    try:
        entered, release = backend.hold("geometry")
        replaced(path)
        tick(v)
        check("Y1 reloading", entered.wait(10)
              and v.disk[0] == declined.RELOADING, repr(v.disk))
        f.press(3)
        f.press(7)
        release.set()
        settle(lambda: v.disk[0] == declined.CLAIMED
               and v.claim == V.file_state(path), 20)
        settle(lambda: f.dones, 5)
        pump(0.5)
        check("Y1 one run, line 7, claimed when it lands",
              f.runs == [7] and f.lines() == [7]
              and all(d[1] == "claimed" and d[2] for d in f.dones),
              repr((f.runs, f.dones)))
    finally:
        f.restore()
    close(v)


@row("Y5")
def _():
    """The review's Y5 (N1): pressed while a build writes the PDF, a tab
    with marks; the build completes and the tab asks first, so `changed`, no
    reload (the press dropped, Y5d). Then he presses again (line 7) and
    answers the dialog's Reload: only that press runs, once. Reverts: the
    press kept into `changed` and the answer adding to it, together."""
    with setting("reload_on_change", True):
        path = copy_of("y5.pdf")
        view, v, backend = open_tab(path)
        mark(v)
        f = _Fwd(v)
        try:
            _writing_then(path, v, f, 3)
            replaced(path, OUTLINE)     # the build completes
            tick(v)
            tick(v)
            pump(0.3)
            check("Y5 changed, nothing ran",
                  v.disk[0] == declined.CHANGED and not f.runs,
                  repr((v.disk, f.runs, len(v._after_reload))))
            with dialogs([True]) as shown:
                f.press(7)
            settle(lambda: v.disk[0] == declined.CLAIMED, 20)
            settle(lambda: f.dones, 5)
            pump(0.8)
            check("Y5 one run, the latest press (7)",
                  f.runs == [7] and f.lines() == [7] and len(shown) == 1,
                  repr((f.runs, f.lines(), shown)))
        finally:
            f.restore()
        close(v)


@row("Y6")
def _():
    """The review's Y6 (N1): as Y5 up to `changed`, no second press; then
    the Copy dialog's Reload. The press made during the build does not run
    at it. Reverts: the press kept into `changed` and the answer adding
    to it, together (either alone holds it; Y6b pins the answer)."""
    with setting("reload_on_change", True):
        path = copy_of("y6.pdf")
        view, v, backend = open_tab(path)
        mark(v)
        f = _Fwd(v)
        try:
            _writing_then(path, v, f, 3)
            replaced(path, OUTLINE)
            tick(v)
            tick(v)
            pump(0.3)
            check("Y6 changed", v.disk[0] == declined.CHANGED, repr(v.disk))
            with dialogs([True]) as shown:
                v.disk_allows("copy text")
            settle(lambda: v.disk[0] == declined.CLAIMED, 20)
            pump(0.8)
            check("Y6 the Copy dialog's Reload runs no forward search",
                  len(shown) == 1 and not f.runs, repr((f.runs, shown)))
        finally:
            f.restore()
        close(v)


@row("Y5d")
def _():
    """A press kept while a build writes the PDF, a tab with marks; the
    build completes and the tab asks first, so `changed`: the press is
    dropped -- no dialog, no run -- and the held line says so. Then
    PdfPane: Reload (the command) runs nothing either, and the reload's
    `claimed` erases the line. Reverts: the press kept (the command's
    Reload runs it); the line not told."""
    with setting("reload_on_change", True):
        path = copy_of("y5d.pdf")
        view, v, backend = open_tab(path)
        mark(v)
        f = _Fwd(v)
        try:
            _writing_then(path, v, f, 3)
            with dialogs() as shown:
                replaced(path, OUTLINE)     # the build completes
                tick(v)
                tick(v)
                pump(0.3)
            check("Y5d changed: dropped -- no dialog, no run, nothing kept, "
                  "the held line says so",
                  v.disk[0] == declined.CHANGED and not shown
                  and not f.runs and not v._after_reload
                  and said(view) == declined.press_dropped_line(
                      declined.disk_line(path), declined.CHANGED),
                  repr((v.disk, shown, f.runs, len(v._after_reload),
                        said(view))))
            P.PdfPaneReloadCommand(view).run(None)
            settle(lambda: v.disk[0] == declined.CLAIMED
                   and v.claim == V.file_state(path), 20)
            pump(0.8)
            check("Y5d the command's Reload runs no forward search; the "
                  "line gone", not f.runs and said(view) is None,
                  repr((f.runs, v.disk[0], said(view))))
        finally:
            f.restore()
        close(v)


@row("Y5g")
def _():
    """A press kept while a build writes, and the build deletes the PDF:
    `gone`. The press is dropped -- no dialog, no run, nothing kept -- and
    the gone line says so. Revert: the line not told."""
    path = copy_of("y5g.pdf")
    view, v, backend = open_tab(path)
    f = _Fwd(v)
    try:
        _writing_then(path, v, f, 3)
        with dialogs() as shown:
            os.remove(path)
            tick(v)
            pump(0.3)
        check("Y5g gone: dropped -- no dialog, no run, nothing kept, the "
              "gone line says so",
              v.disk[0] == declined.GONE and not shown and not f.runs
              and not v._after_reload
              and said(view) == declined.press_dropped_line(
                  declined.gone_line(path), declined.GONE),
              repr((v.disk, shown, f.runs, len(v._after_reload),
                    said(view))))
    finally:
        f.restore()
    close(v)


@row("Y5p")
def _():
    """A press kept while a build writes, and the file is put back as the
    tab read it: `claimed`, no reload. The press runs now, once. Revert:
    the press kept (it would run at some later reload)."""
    path = copy_of("y5p.pdf")
    st = os.stat(path)
    with open(path, "rb") as fh:
        original = fh.read()
    view, v, backend = open_tab(path)
    f = _Fwd(v)
    try:
        _writing_then(path, v, f, 3)
        with open(path, "wb") as fh:
            fh.write(original)
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
        tick(v)
        settle(lambda: f.dones, 5)
        pump(0.3)
        check("Y5p put back: claimed, one run, line 3, nothing kept",
              v.disk[0] == declined.CLAIMED and f.runs == [3]
              and f.lines() == [3] and not v._after_reload,
              repr((v.disk, f.runs, f.dones, len(v._after_reload))))
    finally:
        f.restore()
    close(v)


@row("Y6b")
def _():
    """The dialog's answer replaces what is kept, never adds (N1): a press
    kept on a `changed` tab -- planted: the drop at the entry into
    `changed` (Y5d) leaves none there, so this pins the answer alone --
    does not run at the Copy dialog's Reload. Revert: the answer
    appends."""
    with setting("reload_on_change", True):
        path = copy_of("y6b.pdf")
        view, v, backend = open_tab(path)
        mark(v)
        f = _Fwd(v)
        try:
            replaced(path, OUTLINE)
            tick(v)
            check("Y6b changed (marks)", v.disk[0] == declined.CHANGED,
                  repr(v.disk))
            tex = os.path.join(ROOT, "main.tex")
            v._after_reload = [lambda: v.forward_search(tex, 3, loud=True)]
            with dialogs([True]) as shown:
                v.disk_allows("copy text")
            settle(lambda: v.disk[0] == declined.CLAIMED, 20)
            pump(0.8)
            check("Y6b the Copy dialog's Reload runs no kept press",
                  len(shown) == 1 and not f.runs, repr((f.runs, shown)))
        finally:
            f.restore()
        close(v)


class _SrcView:
    """The .tex the command runs in."""

    def __init__(self, path, window):
        self.path, self.win, self._s = path, window, sublime._Settings()
        self._status = {}

    def file_name(self): return self.path
    def sel(self): return [sublime.Region(0)]
    def rowcol(self, point): return (2, 0)
    def substr(self, region): return ""
    def size(self): return 0
    def settings(self): return self._s
    def window(self): return self.win
    def is_valid(self): return True
    def id(self): return 99001
    # A real view's status keys: the command writes its forward line here
    # (the forward line on the .tex, 2026-11-23).
    def set_status(self, key, text): self._status[key] = text
    def erase_status(self, key): self._status.pop(key, None)
    def get_status(self, key): return self._status.get(key, "")


class _Win:
    def __init__(self, views):
        self._views, self.focused = views, []

    def id(self): return 99002
    def views(self, include_transient=False): return list(self._views)
    def focus_view(self, view): self.focused.append(view)
    def status_message(self, text): pass
    def active_view(self): return self.focused[-1] if self.focused else None
    # One group, its selection the view in front: what _open_pdf's
    # focus_keeping_selection asks (084).
    def num_groups(self): return 1

    def get_view_index(self, view):
        ids = [other.id() for other in self._views]
        return (0, ids.index(view.id())) if view.id() in ids else (-1, -1)

    def selected_sheets_in_group(self, group):
        front = self.active_view()
        return [front.sheet()] if front is not None and group == 0 else []


@row("Y9")
def _():
    """The review's Y9 (N2), the real command (keep_focus true, the
    default), the PDF in the same window: claimed, the focus ends in the
    .tex (master); pressed during the reload, and pressed in `changed` and
    answered Reload, it runs once after the reload lands and the focus
    ends in the .tex too. Revert: the kept routes give no focus back."""
    with setting("reload_on_change", True):
        path = copy_of("y9.pdf")
        view, v, backend = open_tab(path)
        win = _Win([view])
        view._window = win
        src = _SrcView(os.path.join(ROOT, "main.tex"), win)
        real_resolve = V.resolve_pdf
        V.resolve_pdf = lambda window, tex, head, override: path
        # He presses in the .tex's window, so it is Sublime's active one:
        # the landing refocus asks (openinpdf fix round F2), and the
        # harness's active_window() answers the first window any probe
        # registered, which _Win never is.
        real_active = sublime.active_window
        sublime.active_window = lambda: win
        f = _Fwd(v)

        def focus():
            return [type(x).__name__ for x in win.focused]
        try:
            P.PdfPaneForwardSearchCommand(src).run(None, line=3)
            settle(lambda: f.dones, 5)
            pump(0.3)
            check("Y9 claimed: ran, the focus back in the .tex",
                  f.runs == [3] and win.focused and win.focused[-1] is src,
                  repr((f.runs, focus())))
            del f.runs[:], f.dones[:], win.focused[:]
            entered, release = backend.hold("geometry")
            replaced(path)
            tick(v)
            check("Y9 reloading", entered.wait(10), repr(v.disk))
            P.PdfPaneForwardSearchCommand(src).run(None, line=5)
            pump(0.2)
            release.set()
            settle(lambda: v.disk[0] == declined.CLAIMED
                   and v.claim == V.file_state(path), 20)
            settle(lambda: f.dones, 5)
            pump(0.5)
            check("Y9 during the reload: ran once, the focus back in the "
                  ".tex", f.runs == [5] and win.focused
                  and win.focused[-1] is src, repr((f.runs, focus())))
            del f.runs[:], f.dones[:], win.focused[:]
            mark(v)
            replaced(path, OUTLINE)
            tick(v)
            check("Y9 changed (marks)", v.disk[0] == declined.CHANGED,
                  repr(v.disk))
            with dialogs([True]) as shown:
                P.PdfPaneForwardSearchCommand(src).run(None, line=6)
                settle(lambda: v.disk[0] == declined.CLAIMED
                       and v.claim == V.file_state(path), 20)
                settle(lambda: f.dones, 5)
                pump(0.5)
            check("Y9 changed, the dialog's Reload: ran once, the focus "
                  "back in the .tex", len(shown) == 1 and f.runs == [6]
                  and win.focused and win.focused[-1] is src,
                  repr((shown, f.runs, focus())))
        finally:
            V.resolve_pdf = real_resolve
            sublime.active_window = real_active
            f.restore()
        close(v)


# ------------------------------------------------ the README's routes (N5)

@row("Z1")
def _():
    """The review's Z1, INVERTED by F1 (his "ok", 2026-11-20; spec row f8):
    Sublime's reload_file_on_change set false by him (every PdfPane tab
    carries it false now), a tab WITH unsaved marks: the tab asks first,
    so CHANGED -- the declined line, the marks pending, nothing reloaded.
    Revert: master's Z1 (asks reading reload_file_on_change: reloaded in
    place under his marks)."""
    with setting("reload_on_change", True):
        path = copy_of("z1.pdf")
        view, v, backend = open_tab(path)
        view.settings().set("reload_file_on_change", False)
        mark(v)
        claim = v.claim
        replaced(path)
        tick(v)
        settle(lambda: v.disk[0] != declined.RELOADING, 20)
        pump(0.3)
        check("Z1 (f8) marks, reload_file_on_change off: CHANGED, the "
              "declined line, the marks pending, nothing reloaded",
              v.disk[0] == declined.CHANGED and v.claim == claim
              and said(view) == declined.disk_line(path)
              and len(v.pending) == 1,
              repr((v.disk[0], v.claim == claim, said(view),
                    len(v.pending))))
        close(v)


@row("Z2")
def _():
    """The review's Z2: PdfPane's reload_on_change off, a clean tab,
    Sublime on: not reloaded -- the declined state, its line."""
    with setting("reload_on_change", False):
        path = copy_of("z2.pdf")
        view, v, backend = open_tab(path)
        replaced(path)
        tick(v)
        settle(lambda: v.disk[0] != declined.RELOADING, 20)
        pump(0.3)
        check("Z2 clean, reload_on_change off: changed, its line",
              v.disk[0] == declined.CHANGED
              and said(view) == declined.disk_line(path),
              repr((v.disk[0], said(view))))
        close(v)


# ------------------------------------- EOF: the strict rule and the tiers
#
# docs/PLAN.md, "EOF": a file is complete when it ENDS with %%EOF
# (renderer.ends_with_eof, tri-state); WRITING's tiers -- writing, quiet
# (no change seen for WRITING_QUIET_S, its line held), stopped (the file as
# PdfPane's own stopped save left it), unread (it changed and could not be
# read). The tiers' clock is V._mono, moved here by SKEW. Each row names
# the revert that fails it.

EOF_FIX = os.path.join(FIX, "eof")
_REAL_MONO = getattr(V, "_mono", time.monotonic)
SKEW = [0.0]
V._mono = lambda: _REAL_MONO() + SKEW[0]


def _eof(name):
    return os.path.join(EOF_FIX, name)


def _cut_file(path, source=SLIDES):
    """A build's half-written PDF: no %%EOF at its end (the last 4 KB's
    markers broken), a later mtime."""
    with open(source, "rb") as fh:
        data = fh.read()
    cut = data[:-4096] + data[-4096:].replace(b"%%EOF", b"% EOF")
    with open(path, "wb") as fh:
        fh.write(cut)
    os.utime(path, (time.time() + 60, time.time() + 60))


def _skewed(fn):
    """A row run with the tiers' clock reset before and after."""
    def run():
        SKEW[0] = 0.0
        try:
            fn()
        finally:
            SKEW[0] = 0.0
    run.__doc__ = fn.__doc__
    return run


def _stopped_tab(name):
    """A tab whose own save ran out of time and left the file cut: the
    stopped tier, its save line set as on_pre_save sets it."""
    path = copy_of(name)
    view, v, backend = open_tab(path)
    mark(v)
    real_wp = V.write_pending

    def timed_out(backend_, target, *a, **k):
        with open(target, "ab") as fh:
            fh.write(b"\n12 0 obj\n<< /Type /Annot /Subtype /Highlight "
                     b"/Rect [")
        raise R.TimedOut("ran out of time (planted)")
    V.write_pending = timed_out
    reason = None
    try:
        try:
            v.flush_pending()
        except R.TimedOut as e:
            reason = e.save_reason
    finally:
        V.write_pending = real_wp
    V.set_save_status(view, "may be damaged", os.path.basename(path))
    tick(v)
    return path, view, v, reason


def _sync(view):
    return view._st.get("pdfpane_sync")


@row("EOF-TEXTS")
def _():
    """The four tier lines as rendered: %%EOF (not "%EOF"), no " yet", no
    "try again", no Reload. Revert: any tier's text pinned (U7 pins each
    exactly)."""
    for tier in ("writing", "quiet", "stopped", "unread"):
        text = declined.writing_line("/x/thesis.pdf", tier)
        check("EOF-TEXTS %s (%d chars): %%%%EOF rendered, no 'yet', no "
              "'try again', no Reload" % (tier, len(text)),
              ("%%EOF" in text or tier == "unread")
              and "%EOF" not in text.replace("%%EOF", "")
              and " yet" not in text and "try again" not in text
              and "Reload" not in text, text)


@row("EOF-T1")
@_skewed
def _():
    """E2 T1: a forward search pressed in WRITING is kept silently in the
    writing and the quiet tiers, the latest replacing the earlier; the
    QUIET line is held at +31 s with no suffix; Reload runs the latest
    press only. Revert: the quiet edge removed from _tick_disk (no line
    held)."""
    path = copy_of("t1.pdf")
    view, v, backend = open_tab(path)
    f = _Fwd(v)
    try:
        _cut_file(path)
        tick(v)
        f.press(3)
        check("EOF-T1 writing tier: the press kept, nothing said",
              v._writing_tier() == "writing" and len(v._after_reload) == 1
              and said(view) is None and _sync(view) is None,
              repr((said(view), _sync(view))))
        SKEW[0] = 31.0
        tick(v)
        sublime.drain()
        check("EOF-T1 +31 s: the quiet line held, no forward-search suffix",
              said(view) == declined.writing_line(path, "quiet"),
              repr(said(view)))
        f.press(5)
        check("EOF-T1 a press in quiet: kept silently, replacing",
              len(v._after_reload) == 1 and _sync(view) is None
              and said(view) == declined.writing_line(path, "quiet"),
              repr((_sync(view), said(view))))
        v.reload()
        settle(lambda: v.disk[0] == declined.CLAIMED, 20)
        pump(0.8)
        check("EOF-T1 Reload runs the latest press only", f.runs == [5],
              repr(f.runs))
    finally:
        f.restore()
    close(v)


@row("EOF-T1S")
@_skewed
def _():
    """The stopped tier keeps a press silently too. Revert: the press
    dropped in the stopped tier."""
    path, view, v, reason = _stopped_tab("t1s.pdf")
    f = _Fwd(v)
    try:
        f.press(7)
        check("EOF-T1S stopped tier: the press kept silently, no suffix",
              v._writing_tier() == "stopped" and len(v._after_reload) == 1
              and _sync(view) is None, repr((v._writing_tier(),
                                              _sync(view))))
    finally:
        f.restore()
    close(v)


@row("EOF-T3")
@_skewed
def _():
    """Spec check 1's T3: the stopped line follows the save line. No disk
    line while the save line says "may be damaged", still none at +31 s
    (the quiet edge spent), and right after the Discard -- no tick -- the
    STOPPED line. Revert: _resay_writing a no-op."""
    path, view, v, reason = _stopped_tab("t3.pdf")
    check("EOF-T3 stopped tier; the save line holds it, no disk line",
          reason == "may be damaged" and v._writing_tier() == "stopped"
          and said(view) is None, repr((reason, said(view))))
    SKEW[0] = 31.0
    tick(v)
    sublime.drain()
    check("EOF-T3 +31 s, the save line still holding: still no disk line",
          said(view) is None, repr(said(view)))
    v.drop_pending()
    sublime.drain()
    check("EOF-T3 right after the Discard (no tick): the stopped line held",
          said(view) == declined.writing_line(path, "stopped")
          and not view._st.get(V.SAVE_STATUS), repr(said(view)))
    close(v)


@row("EOF-T3B")
@_skewed
def _():
    """A second ctrl+s replaces the save line with "no eof" (as
    _failed_cause gives in WRITING): the stopped line is held at once.
    Revert: _resay_writing a no-op."""
    path, view, v, reason = _stopped_tab("t3b.pdf")
    SKEW[0] = 31.0
    tick(v)
    sublime.drain()
    V.set_save_status(view, "no eof", os.path.basename(path))
    sublime.drain()
    check("EOF-T3B the save line replaced: the stopped line is held",
          said(view) == declined.writing_line(path, "stopped"),
          repr(said(view)))
    close(v)


@row("EOF-T4")
@_skewed
def _():
    """E2 T4: a carried claim does not restart the quiet clock. Revert:
    `_seen_at` stamped in _enter."""
    path = copy_of("t4.pdf")
    view, v, backend = open_tab(path)
    _cut_file(path)
    tick(v)
    SKEW[0] = 600.0
    tick(v)
    sublime.drain()
    before = said(view)
    v._claim_carried(v.claim_gen, v.claim, v.disk[0])
    tick(v)
    sublime.drain()
    check("EOF-T4 after the carried claim: still quiet, the line held",
          before == declined.writing_line(path, "quiet")
          and v._writing_tier() == "quiet" and said(view) == before,
          repr((v._writing_tier(), said(view))))
    close(v)


@row("EOF-T5")
@_skewed
def _():
    """E2 T5 / C4: the renderer arm on a claimed file without %%EOF reads
    no tail: it re-reads the claimed file once (1 geometry read), then
    nothing per tick. Revert: master's stale branch (a tail read per
    tick)."""
    path = copy_of("t5.pdf")
    _cut_file(path)
    view, v, backend = open_tab(path)
    check("EOF-T5 the open: the no-%%EOF warning",
          "does not end with %%EOF" in v.warning and v._warning_no_eof,
          repr(v.warning))
    v._renderer_stale = True
    reads = [0]
    real_cod = v._complete_on_disk
    v._complete_on_disk = lambda: (reads.__setitem__(0, reads[0] + 1),
                                   real_cod())[1]
    geo = backend.calls["geometry"]
    for _ in range(10):
        tick(v)
        settle(lambda: v.disk[0] == declined.CLAIMED, 10)
    pump(0.3)
    check("EOF-T5 10 ticks: no tail read, the arm reloaded once and ended",
          reads[0] == 0 and not v._renderer_stale
          and backend.calls["geometry"] - geo == 1,
          repr((reads[0], v._renderer_stale,
                backend.calls["geometry"] - geo)))
    close(v)


@row("EOF-N1")
@_skewed
def _():
    """E4 N1: an unreadable moment is no verdict -- no decide, nothing
    cached; once readable, the next tick reads and reloads. Revert: the
    tick caches None as False."""
    path = copy_of("n1.pdf", OUTLINE)
    view, v, backend = open_tab(path)
    replaced(path, VERIFY)
    os.chmod(path, 0)
    try:
        tick(v)
        state1 = v.disk[0]
        cached = v._complete_seen
    finally:
        os.chmod(path, 0o644)
    for _ in range(3):
        tick(v)
        settle(lambda: v.disk[0] == declined.CLAIMED
               and v.claim == V.file_state(path), 10)
    check("EOF-N1 unreadable: no decide, nothing cached; readable: reloaded",
          state1 == declined.CLAIMED and cached[0] != V.file_state(path)
          and v.disk[0] == declined.CLAIMED
          and v.claim == V.file_state(path), repr((state1, cached, v.disk)))
    close(v)


@row("EOF-N3")
@_skewed
def _():
    """E4 N3: a Save As with marks of a no-%%EOF file clears the warning
    once the copy ends with %%EOF. Revert: the clear removed."""
    path = copy_of("n3 doc.pdf", _eof("outline+mark-cut30.pdf"))
    view, v, backend = open_tab(path)
    had = v.warning
    mark(v)
    into = os.path.join(os.path.dirname(path), "n3 copy.pdf")
    v.flush_pending(into=into)
    sublime.drain()
    check("EOF-N3 the copy ends with %%EOF; the warning is gone",
          "does not end with %%EOF" in had and R.ends_with_eof(into)
          and v.warning == "" and not v._warning_no_eof,
          repr((had[:40], v.warning)))
    close(v)


@row("EOF-N4")
@_skewed
def _():
    """E4 N4: under the write-nothing warning every WRITING reply is the
    warning's own line, and no quiet line is held. Revert: the tier
    replies under OVERWRITTEN."""
    path = copy_of("n4.pdf")
    view, v, backend = open_tab(path)
    with open(path, "w") as fh:
        fh.write("page one text\npage two text\n")
    os.utime(path, (time.time() + 60, time.time() + 60))
    said_line = "PdfPane: n4.pdf was overwritten -- planted warning line"
    V.say_overwritten(view, said_line)
    tick(v)
    allowed = v.disk_allows("copy text")
    check("EOF-N4 copy text: the warning's own line",
          not allowed and v.disk[0] == declined.WRITING
          and _sync(view) == said_line, repr(_sync(view)))
    SKEW[0] = 31.0
    tick(v)
    sublime.drain()
    check("EOF-N4 +31 s: no quiet line held under the warning",
          said(view) is None, repr(said(view)))
    close(v)


@row("EOF-F4")
@_skewed
def _():
    """E5 F4: the held QUIET line goes when the file changes and cannot be
    read; the reply is the unread line; Find All's facts read "unread".
    Reverts: the F4 re-say; the unread tier; Find All's override."""
    path = copy_of("f4.pdf")
    view, v, backend = open_tab(path)
    _cut_file(path)
    tick(v)
    SKEW[0] = 31.0
    tick(v)
    sublime.drain()
    held = said(view)
    _cut_file(path, OUTLINE)
    os.chmod(path, 0)
    try:
        SKEW[0] = 40.0
        tick(v)
        sublime.drain()
        after = said(view)
        reply = v.state_reply(declined.WRITING)
        list_reads = v._list_facts().reads
    finally:
        os.chmod(path, 0o644)
    check("EOF-F4 the quiet line held, then gone once the file changed",
          held == declined.writing_line(path, "quiet") and after is None,
          repr((held, after)))
    check("EOF-F4 the reply about the unread bytes says only that they "
          "could not be read", reply == declined.writing_line(path, "unread"),
          repr(reply))
    check("EOF-F4 Find All's waiting line says unread, not 'does not end "
          "with %%EOF'", list_reads == "unread", repr(list_reads))
    close(v)


@row("EOF-DECIDE-NONE")
def _():
    """decide(now, None, gen) changes nothing. Revert: `or complete is
    None` dropped from decide's guard."""
    path = copy_of("dn.pdf")
    view, v, backend = open_tab(path)
    before = v.disk
    replaced(path, OUTLINE)
    v.decide(V.file_state(path), None, v.claim_gen)
    check("EOF-DECIDE-NONE decide(None): state and seen unchanged",
          v.disk == before, repr((before, v.disk)))
    close(v)


@row("EOF-CARRY")
def _():
    """The load's warning and its no-%%EOF flag cross a plugin reload: the
    real carry_out -> a new Viewer's _start_carried. Revert: the _CARRY
    entries."""
    path = copy_of("carry.pdf", _eof("outline+mark-cut30.pdf"))
    view, v, backend = open_tab(path)
    had, flag = v.warning, v._warning_no_eof
    carry = V.carry_out()[view.id()]
    close(v)
    view2 = Tab(path)
    view2.extent = LAID
    for key in ("pdf_pane", "pdf_pane_path", "pdf_pane_view"):
        view2.settings().set(key, view.settings().get(key))
    v2 = V.Viewer(view2, path, Counting(REAL))
    V.VIEWERS[view2.id()] = v2
    v2.start(carried=carry)
    settle(lambda: v2.layout is not None, 30)
    check("EOF-CARRY the warning and its no-%%EOF flag survive a plugin "
          "reload", had and v2.warning == had and v2._warning_no_eof == flag
          is True, repr((had[:40], v2.warning[:40], v2._warning_no_eof)))
    close(v2)


@row("EOF-2")
@_skewed
def _():
    """A cut in the first KB of an append (outline + one mark, cut at 30 %):
    mutool reads it unrepaired. Written over an open tab: WRITING, not
    read; PdfPane: Reload lands with the no-%%EOF line; a mark and a save
    write it, the file ends with %%EOF, and the line is gone. Reverts:
    branch 2 dropped (no line at the landing); the clear removed (the line
    stays)."""
    path = copy_of("eof2.pdf", OUTLINE)
    view, v, backend = open_tab(path)
    replaced(path, _eof("outline+mark-cut30.pdf"))
    tick(v)
    check("EOF-2 the cut written over the tab: WRITING, not read",
          v.disk[0] == declined.WRITING and v.claim != V.file_state(path),
          repr(v.disk))
    v.reload()
    settle(lambda: v.disk[0] == declined.CLAIMED
           and v.claim == V.file_state(path), 20)
    landed = v.warning
    check("EOF-2 Reload lands with the no-%%EOF line",
          landed == "eof2.pdf does not end with %%EOF: it may be cut short "
          "or have bytes after its end" and v._warning_no_eof,
          repr(landed))
    mark(v)
    v.flush_pending()
    sublime.drain()
    check("EOF-2 the save wrote: the file ends with %%EOF, the line gone",
          not v.pending and R.ends_with_eof(path) is True
          and v.warning == "" and not v._warning_no_eof,
          repr((len(v.pending), v.warning)))
    close(v)


def _build(path, data, steps, fraction=1.0):
    """A build writing `data` over `path` in `steps` chunks up to
    `fraction` of it: each chunk a later mtime, none ending with %%EOF."""
    for i in range(1, steps + 1):
        cut = data[:int(len(data) * fraction * i / (steps + 1))]
        with open(path, "wb") as fh:
            fh.write(cut)
        stamp = os.path.getmtime(path) + 2
        os.utime(path, (stamp, stamp))
        yield i


@row("EOF-4")
@_skewed
def _():
    """A real build: the file grows each tick, without %%EOF, for 40 s of
    the tiers' clock, then is whole -- no held line, the writing reply
    throughout, then the poll reloads it with no warning. Control: a 31 s
    pause mid-build holds the QUIET line, and the completion erases it.
    Revert: `_seen_at` taken only at the first sight (not at each change):
    the quiet line during the build."""
    with open(SLIDES, "rb") as fh:
        whole = fh.read()
    path = copy_of("eof4.pdf", OUTLINE)
    view, v, backend = open_tab(path)
    held, replies = [], set()
    for i in _build(path, whole, 20):
        SKEW[0] = 2.0 * i
        tick(v)
        sublime.drain()
        held.append(said(view))
        replies.add(v.state_reply(declined.WRITING))
    check("EOF-4 40 s of growth: no held line, the writing reply throughout",
          v.disk[0] == declined.WRITING and held == [None] * 20
          and replies == {declined.writing_line(path, "writing")},
          repr((v.disk[0], set(held), replies)))
    replaced(path, SLIDES)
    tick(v)
    settle(lambda: v.disk[0] == declined.CLAIMED
           and v.claim == V.file_state(path), 20)
    check("EOF-4 whole: reloaded by the poll, no warning, no line",
          v.claim == V.file_state(path) and v.warning == ""
          and said(view) is None, repr((v.disk, v.warning, said(view))))
    close(v)
    SKEW[0] = 0.0
    path = copy_of("eof4 pause.pdf", OUTLINE)
    view, v, backend = open_tab(path)
    for i in _build(path, whole, 5, 0.5):
        SKEW[0] = 2.0 * i
        tick(v)
    SKEW[0] += 31.0
    tick(v)
    sublime.drain()
    paused = said(view)
    replaced(path, SLIDES)
    tick(v)
    settle(lambda: v.disk[0] == declined.CLAIMED
           and v.claim == V.file_state(path), 20)
    pump(0.2)
    check("EOF-4 control: a 31 s pause holds QUIET; the completion reloads "
          "and erases it", paused == declined.writing_line(path, "quiet")
          and v.claim == V.file_state(path) and said(view) is None,
          repr((paused, v.disk, said(view))))
    close(v)


@row("EOF-9")
@_skewed
def _():
    """The write-nothing warning's clear reads the strict rule: page text
    over the PDF whose last 2 KB hold "%%EOF" as text, not at its end --
    a tick keeps the warning; the PDF back, a tick clears it. Revert: the
    2 KB rule (the warning cleared by the text)."""
    path = copy_of("eof9.pdf")
    view, v, backend = open_tab(path)
    with open(path, "w") as fh:
        fh.write("page one text\nit ends with %%EOF, says the manual\n"
                 "page two text\n")
    os.utime(path, (time.time() + 60, time.time() + 60))
    said_line = "PdfPane: eof9.pdf was overwritten -- planted warning line"
    V.say_overwritten(view, said_line)
    tick(v)
    sublime.drain()
    kept = view.get_status(V.OVERWRITTEN)
    replaced(path, VERIFY)
    tick(v)
    settle(lambda: v.disk[0] != declined.RELOADING, 20)
    pump(0.2)
    check("EOF-9 page text with %%EOF inside: the warning stays; the PDF "
          "back: it goes", kept == said_line
          and not view.get_status(V.OVERWRITTEN),
          repr((kept, view.get_status(V.OVERWRITTEN))))
    close(v)


@row("EOF-11")
@_skewed
def _():
    """Controls: every committed complete output -- the fixtures but
    truncated.pdf, and the EOF set's mutool create chain and outline +
    mark -- opens with no warning, and written over an open tab each is
    reloaded by the poll by itself (pdfunite's, and the other repaired
    ones, warn by design: U2). Revert: the rule without its whitespace (a
    file ending "%%EOF\n" read as not complete)."""
    names = sorted(f for f in os.listdir(FIX) if f.endswith(".pdf")
                   and f != "truncated.pdf")
    outputs = [os.path.join(FIX, f) for f in names] + [
        _eof(f) for f in ("base.pdf", "rev1.pdf", "rev2.pdf",
                          "outline+mark.pdf")]
    opened, reloaded = [], []
    for source in outputs:
        name = os.path.basename(source)
        path = copy_of(name, source)
        view, v, backend = open_tab(path)
        if v.warning:
            opened.append((name, v.warning))
        close(v)
        V.VIEWERS.clear()
        path = copy_of("over " + name, OUTLINE)
        view, v, backend = open_tab(path)
        replaced(path, source)
        tick(v)
        settle(lambda: v.disk[0] == declined.CLAIMED
               and v.claim == V.file_state(path), 30)
        if v.claim != V.file_state(path) or v.warning:
            reloaded.append((name, v.disk[0], v.warning))
        close(v)
        V.VIEWERS.clear()
    check("EOF-11 %d committed outputs: each opens with no warning"
          % len(outputs), not opened, repr(opened))
    check("EOF-11 each written over an open tab: reloaded by the poll, no "
          "warning", not reloaded, repr(reloaded))


@row("EOF-STOPPED-DROPPED")
@_skewed
def _():
    """`_stopped_at` goes at a real landing, never at a dropped answer: a
    reload whose answer is dropped (a stale generation) keeps the stopped
    tier; a landing ends it. Revert: the clear above the dropped-answer
    return."""
    path, view, v, reason = _stopped_tab("stopdrop.pdf")
    stopped = v._stopped_at
    v._reloaded(v.doc_gen - 1, None, None, "", None)
    sublime.drain()
    kept = v._stopped_at
    v.reload()
    settle(lambda: v.disk[0] == declined.CLAIMED
           and v.claim == V.file_state(path), 20)
    check("EOF-STOPPED-DROPPED a dropped answer keeps the stopped tier; a "
          "landing ends it", stopped is not None and kept == stopped
          and v._stopped_at is None, repr((stopped, kept, v._stopped_at)))
    close(v)


@row("ANNOTS-QUEUED")
def _():
    """The 2026-11-09 race (triage 092; open since without a positive
    control): the open's annotation read, still queued when a reload's
    _drop_text runs, was taken under the new doc_gen and landed before
    _reloaded with the old layout -- a pending note on page 3 checked
    against the old page count, and _reloaded's start_annots declining
    ("ready"): the note stayed shown on a 1-page file. slides.pdf (4
    pages), its links read held so the annotation read stays queued; a note
    on page 3; the file replaced by a 1-page PDF; PdfPane: Reload with its
    geometry read held; the links released. `_drop_text` still leaves
    `_annots_want` set; the edge into `reloading` drops it (_reads_closed,
    R3b: "annots" into rearm), no read is taken while the reload reads, and
    after the landing ONE read, of the new file, hides the note. Reverts
    (2026-12-09, arms of this row): R3b's loop alone -> red on the drop
    only (the reads gate takes nothing); R3b's loop and the reads gate in
    _next_text_job -> the read is taken while the reload reads (red on the
    drop, the read and the count), _text_kept drops it, the note hidden;
    those two and _text_kept on the annotation delivery -> the race itself,
    red on every check after the first: the stale read lands "ready" on 4
    pages, _reloaded starts none, and the note stays shown. The reads gate
    or _text_kept alone, or both: green (R3b has dropped the read)."""
    folder = tempfile.mkdtemp(prefix="a case ", dir=ROOT)
    path = os.path.join(folder, "annq.pdf")
    shutil.copy(SLIDES, path)
    one = os.path.join(FIX, "synctex", "rotated.pdf")      # 1 page
    backend = Counting(REAL)
    links_in, links_go = backend.hold("links")
    view = Tab(path)
    view.extent = LAID
    view.settings().set("pdf_pane", True)
    view.settings().set("pdf_pane_path", path)
    view.settings().set("pdf_pane_view", True)
    v = V.Viewer(view, path, backend)
    V.VIEWERS[view.id()] = v
    geo_go = None
    try:
        v.start()
        settle(lambda: v.layout is not None)
        check("ANNOTS-QUEUED the open's links read held, the annotation read "
              "queued behind it", links_in.wait(10) and v._annots_want
              and backend.calls["annotations"] == 0,
              repr((v._annots_want, dict(backend.calls))))
        v.note_at(2, 100.0, 100.0, "on page 3")
        replaced(path, one)
        geo_in, geo_go = backend.hold("geometry")
        v.reload()
        check("ANNOTS-QUEUED the edge into reloading drops the queued read "
              "(R3b)", not v._annots_want and "annots" in v.rearm
              and v.annots_state == "absent",
              repr((v._annots_want, sorted(v.rearm), v.annots_state)))
        geo_in.wait(10)
        links_go.set()
        pump(1.0)                   # the worker free while the reload reads
        check("ANNOTS-QUEUED no annotation read while the reload reads",
              backend.calls["annotations"] == 0
              and v.annots_state == "absent" and v.n_pages() == 4,
              repr((dict(backend.calls), v.annots_state, v.n_pages())))
        before = backend.calls["annotations"]
        geo_go.set()
        settle(lambda: v.disk[0] == declined.CLAIMED and v.n_pages() == 1
               and v.annots_state == "ready", 20)
        pump(0.5)
        notes = [e for e in v.history.table.values() if e.page == 2]
        check("ANNOTS-QUEUED one annotation read, taken after the landing",
              v.n_pages() == 1 and v.annots_state == "ready" and before == 0
              and backend.calls["annotations"] == 1,
              repr((before, v.n_pages(), v.annots_state,
                    dict(backend.calls))))
        check("ANNOTS-QUEUED the page-3 note hidden on the 1-page file",
              len(notes) == 1 and not notes[0].fits
              and [m.stale for m in v.pending] == [True],
              repr(([(e.page, e.fits) for e in notes],
                    [m.stale for m in v.pending])))
    finally:
        links_go.set()
        if geo_go is not None:
            geo_go.set()
    close(v)


@row("Y10")
def _():
    """His decision 2026-12-12 ("Stay in the .tex"): the real command on
    real file states, a press REFUSED -- reads paused while the PDF changes
    on disk (the rig's vhH box 7), the file gone, and `changed` with the
    dialog answered Cancel: never run, the focus ends in the .tex (master:
    on the PDF), and the refusal's line on the .tex's bar (Cancel: none)
    as on the PDF's. Reverts: the refused route's refocus dropped;
    disk_allows' telling of the .tex dropped."""
    with setting("reload_on_change", True):
        path = copy_of("y10.pdf")
        view, v, backend = open_tab(path)
        win = _Win([view])
        view._window = win
        src = _SrcView(os.path.join(ROOT, "main.tex"), win)
        real_resolve = V.resolve_pdf
        V.resolve_pdf = lambda window, tex, head, override: path
        # He presses in the .tex's window, Sublime's active one (as Y9).
        real_active = sublime.active_window
        sublime.active_window = lambda: win
        f = _Fwd(v)

        def press(line):
            del f.runs[:], f.dones[:], win.focused[:]
            P.PdfPaneForwardSearchCommand(src).run(None, line=line)
            pump(0.3)
            return (f.runs, [type(x).__name__ for x in win.focused],
                    src.get_status(V.FORWARD_STATUS_KEY),
                    view.get_status("pdfpane_sync"))
        try:
            v._pause()
            want = declined.paused_line(path)
            got = press(7)
            check("Y10 paused (changing on disk): not run, the focus ends "
                  "in the .tex, the line on its bar and the PDF's",
                  v.reading_state() == "paused" and got[0] == []
                  and win.focused and win.focused[-1] is src
                  and got[2] == want and got[3] == want, repr(got))
            tick(v)                     # the decide: claimed again
            moved = path + ".away"
            os.replace(path, moved)
            tick(v)
            want = declined.gone_line(path)
            got = press(8)
            check("Y10 gone: not run, the focus ends in the .tex, the line "
                  "on its bar and the PDF's",
                  v.disk[0] == declined.GONE and got[0] == []
                  and win.focused and win.focused[-1] is src
                  and got[2] == want and got[3] == want, repr(got))
            os.replace(moved, path)
            tick(v)
            settle(lambda: v.disk[0] == declined.CLAIMED, 10)
            mark(v)
            replaced(path, OUTLINE)
            tick(v)
            with dialogs([False]) as shown:
                got = press(9)
            check("Y10 changed, the dialog's Cancel: asked once, not run, "
                  "the focus ends in the .tex, no line on its bar",
                  v.disk[0] == declined.CHANGED and len(shown) == 1
                  and got[0] == [] and win.focused
                  and win.focused[-1] is src and got[2] == "",
                  repr((len(shown),) + got))
        finally:
            V.resolve_pdf = real_resolve
            sublime.active_window = real_active
            f.restore()
        close(v)


# ------------------------------------------------------------------- run

wanted = [a for a in sys.argv[1:] if a in ROWS]
try:
    for name, fn in ROWS.items():
        if wanted and name not in wanted:
            continue
        try:
            fn()
        except Exception as e:
            import traceback
            traceback.print_exc()
            check("%s ran to its end" % name, False, repr(e))
        for viewer in list(V.VIEWERS.values()):
            close(viewer)
        V.VIEWERS.clear()
        sublime.drain()
finally:
    shutil.rmtree(ROOT, ignore_errors=True)
print()
print("FAILED: %s" % FAIL if FAIL else "all passed")
sys.exit(1 if FAIL else 0)

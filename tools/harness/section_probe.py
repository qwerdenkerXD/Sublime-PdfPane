"""The section drop, Part 1 (section/design.md 'Part 1 -- build spec',
P1-2): the outline read with the geometry, installed at the landing, the old
one kept through a reload's read. Rows p8-p13 and p16-p18; the renderer's
rows are tests/test_renderer.py's TestGeometryOutline, p14 is disk_probe's.

Against the real viewer.py and its workers, and the real MuPDF backend
behind `Outlined`: a class that HAS geometry_outline (the primary path --
the other probes' stand-ins have none, and test the fallback), every read
counted, one held in flight on request, and the read's outline rewritten
on request (a section renamed or moved, an entry gone). A buffer that is
really the tab's (buffer_view.py); copies of the fixtures in a folder whose
name has a space. Each label begins with its row; each row names the revert
that must fail it.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 section_probe.py
"""
import collections
import os
import shutil
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
from buffer_view import BufferView, RealPhantom, LAID
import PdfPane.core.viewer as V
import PdfPane.core.pdfpane as P
import PdfPane.core.renderer as R

sublime.Phantom = RealPhantom
FIX = os.path.join(os.path.realpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "PdfPane")), "tests",
    "fixtures")
OUTLINE = os.path.join(FIX, "outline.pdf")
VERIFY = os.path.join(FIX, "verify.pdf")
ROOT = tempfile.mkdtemp(prefix="section probe ")
FAIL = []
# The rebuild's line would take the page line's place past 2 s (X-SD-LINE);
# the holds below are shorter, and this keeps the bar the page line's.
V.REBUILD_LINE_S = 600.0


def check(label, ok, detail=""):
    print("%-72s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


class Outlined:
    """The real MuPDF backend, with geometry_outline on its CLASS: reads
    counted by kind; `hold(kind)` keeps the next such call in flight until
    `release(kind)`; `rewrite(entries)` changes what the read's outline
    says; `fail` makes the next geometry read raise."""

    def __init__(self, real):
        self.real = real
        self.calls = collections.Counter()
        self.holds = {}
        self.rewrite = None
        self.fail = None

    def hold(self, kind):
        self.holds[kind] = (threading.Event(), threading.Event())
        return self.holds[kind][0]

    def release(self, kind):
        self.holds.pop(kind)[1].set()

    def _gate(self, kind):
        self.calls[kind] += 1
        held = self.holds.get(kind)
        if held is not None and not held[0].is_set():
            held[0].set()
            held[1].wait(30)

    def geometry_outline(self, pdf, password=None, progress=None, walk=True):
        self._gate("geometry_outline")
        if self.fail is not None:
            fail, self.fail = self.fail, None
            raise fail
        boxes, read = self.real.geometry_outline(pdf, password, progress,
                                                 walk)
        if self.rewrite is not None:
            # The rewrite says what the entries are (or None: no outline
            # came with the read); its outline is read clean.
            entries = self.rewrite(read[0] if read is not None else None)
            read = None if entries is None else (entries,
                                                 R.clean_gaps(entries))
        return boxes, read

    def geometry(self, *a, **k):
        self._gate("geometry")
        return self.real.geometry(*a, **k)

    def outline(self, *a, **k):
        self._gate("outline")
        return self.real.outline(*a, **k)

    def __getattr__(self, name):
        return getattr(self.real, name)


class Plain:
    """A backend whose class has no geometry_outline (Poppler, every older
    stand-in), forwarding the rest -- the real one's geometry_outline
    included -- by __getattr__."""

    def __init__(self, real, outlines=True):
        self.real = real
        self.calls = collections.Counter()
        self.supports_outline = outlines

    def geometry(self, *a, **k):
        self.calls["geometry"] += 1
        return self.real.geometry(*a, **k)

    def __getattr__(self, name):
        if name == "geometry_outline":
            self.calls["geometry_outline"] += 1
        return getattr(self.real, name)


REAL = R.detect_backend("mupdf")


def settle(until, timeout=30.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        sublime.drain()
        if until():
            return True
        time.sleep(0.01)
    sublime.drain()
    return until()


def pump(seconds=0.3):
    deadline = time.time() + seconds
    while time.time() < deadline:
        sublime.drain()
        time.sleep(0.01)


class Tab(BufferView):
    def __init__(self, path=None, buffer=None):
        BufferView.__init__(self, buffer)
        self.path = path
        self.scratch = True
        self.statuses = []

    def file_name(self): return self.path
    def retarget(self, name): self.path = name
    def set_name(self, name): pass
    def name(self): return os.path.basename(self.path or "")
    def set_scratch(self, flag): self.scratch = flag
    def is_scratch(self): return self.scratch
    def is_dirty(self): return self.dirty or not self.scratch
    def assign_syntax(self, syntax): pass

    def set_status(self, key, value):
        if key == "pdfpane":
            self.statuses.append(value)
        return BufferView.set_status(self, key, value)


def copy_of(source, name):
    folder = tempfile.mkdtemp(prefix="a case ", dir=ROOT)
    path = os.path.join(folder, name)
    shutil.copy(source, path)
    return path


def open_tab(path, backend, carried=None, wait=True):
    view = Tab(path)
    view.extent = LAID
    view.dirty = False
    view.settings().set("pdf_pane", True)
    view.settings().set("pdf_pane_path", path)
    view.settings().set("pdf_pane_view", True)
    v = V.Viewer(view, path, backend)
    V.VIEWERS[view.id()] = v
    v.start(carried=carried)
    if not settle(lambda: v.layout is not None):
        raise RuntimeError("load: %s" % path)
    if wait:
        settle(lambda: v.outline_state not in ("absent", "reading")
               and v.links_state != "reading", 10)
    pump(0.2)
    return view, v


def landed(v):
    return settle(lambda: v.disk[0] != V.declined.RELOADING
                  and v._reload_hold is None, 30)


def section(line):
    return line.split("§", 1)[1].strip() if "§" in line else None


def renamed(entries):
    return [(depth, "Renamed " + title) + tuple(rest)
            for depth, title, *rest in entries]


# ------------------------------------------------------------------ p11

pushes = []
real_apply = V.Viewer.apply_phantoms


def recording_apply(self, *blocks, **reflow):
    pushes.append((self.outline_state, len(self.outline),
                   self.outline[0][1] if self.outline else None))
    return real_apply(self, *blocks, **reflow)


V.Viewer.apply_phantoms = recording_apply
backend = Outlined(REAL)
path = copy_of(OUTLINE, "fresh open.pdf")
view, v = open_tab(path, backend)
V.Viewer.apply_phantoms = real_apply
check("p11 a fresh open: the outline is installed before the first push",
      pushes and pushes[0][:2] == ("ready", len(v.outline)) and v.outline,
      repr(pushes[:2]))
check("p11 ... read with the geometry, no worker read, no second delivery",
      backend.calls["geometry_outline"] == 1 and backend.calls["outline"] == 0
      and backend.calls["geometry"] == 0, repr(dict(backend.calls)))

# The review's F3: a document with no outline. The read's [] equals the
# fresh Viewer's [], and the state is "ready" all the same -- no worker read
# follows the landing.
backend = Outlined(REAL)
path = copy_of(os.path.join(FIX, "scanned.pdf"), "no outline.pdf")
view, v = open_tab(path, backend)
pump(0.5)
check("p11 a fresh open of a PDF with no outline: \"ready\", no worker read",
      v.outline == [] and v.outline_state == "ready"
      and backend.calls["outline"] == 0, repr((v.outline_state,
                                               dict(backend.calls))))

# ------------------------------------------------------------- p8, p18

backend = Outlined(REAL)
path = copy_of(OUTLINE, "a rebuild.pdf")
view, v = open_tab(path, backend)
first = v.outline
v.tab_place._status_line = None
v.update_status()
section_before = section(view.statuses[-1])
started = backend.hold("geometry_outline")
del view.statuses[:]
v.reload()
started.wait(10)
v.tab_place._status_line = None
v.update_status()
during = (v.outline is first, v.outline_state, section(view.statuses[-1]))
backend.release("geometry_outline")
landed(v)
check("p8 the reload's read: the old outline, its state and the bar's "
      "section stay", during == (True, "ready", section_before)
      and section_before, repr((during, section_before)))
check("p8 ... equal entries at the landing: the SAME object, no title "
      "memo dropped", v.outline is first and v._title_outline is v._titles_key()
      and v.outline_state == "ready", repr(v.outline_state))
check("p8 ... and no worker read of the outline",
      backend.calls["outline"] == 0, repr(dict(backend.calls)))

# The renamed section, the same page count: the old name to the landing,
# the new from its first push and its first bar write (p18).
pushes[:] = []
landing = []
real_reloaded = V.Viewer._reloaded


def watching_reloaded(self, *a, **k):
    landing.append((len(view.statuses), len(pushes)))
    return real_reloaded(self, *a, **k)


V.Viewer._reloaded = watching_reloaded
V.Viewer.apply_phantoms = recording_apply
backend.rewrite = renamed
started = backend.hold("geometry_outline")
del view.statuses[:]
v.tab_place._status_line = None
v.reload()
started.wait(10)
v.tab_place._status_line = None
v.update_status()
backend.release("geometry_outline")
landed(v)
V.Viewer._reloaded = real_reloaded
V.Viewer.apply_phantoms = real_apply
writes = list(view.statuses)
cut, first_push = landing[0] if landing else (0, 0)
check("p8 a renamed section: the new entries before the landing's first "
      "push", len(pushes) > first_push
      and pushes[first_push][0] == "ready"
      and (pushes[first_push][2] or "").startswith("Renamed ")
      and all(not (p[2] or "").startswith("Renamed ")
              for p in pushes[:first_push]),
      repr((first_push, pushes)))
check("p18 the bar: the section in every write from the reload's start "
      "to after the landing", writes and all(section(w) for w in writes),
      repr(writes))
check("p18 ... the old section through the read, the new from the "
      "landing's first write", cut and writes[:cut]
      and all(section(w) == section_before for w in writes[:cut])
      and section(writes[cut]) == "Renamed " + section_before,
      repr((cut, writes)))

# ------------------------------------------------------------------ p9

# A want queued and a read in flight before the reload: the landing's
# install clears the want, and the read's late delivery leaves the
# "ready" outline alone.
backend = Outlined(REAL)
path = copy_of(OUTLINE, "a want.pdf")
view, v = open_tab(path, backend)
installed = v.outline
delivered = []
real_deliver = V.Viewer._deliver_outline


def counting_deliver(self, *a, **k):
    delivered.append(a)
    return real_deliver(self, *a, **k)


V.Viewer._deliver_outline = counting_deliver
reading = backend.hold("outline")
with v.text_cond:
    v._outline_want = True
    v._text_wake = True
    v.text_cond.notify()
reading.wait(10)
with v.text_cond:
    v._outline_want = True              # and one more queued behind it
v.reload()
landed(v)
backend.release("outline")
pump(1.0)
V.Viewer._deliver_outline = real_deliver
check("p9 a want and a read from before the reload: one read, no delivery "
      "after the landing", backend.calls["outline"] == 1 and not delivered,
      repr((dict(backend.calls), len(delivered))))
check("p9 ... and the state stays \"ready\", the outline the landing's",
      v.outline_state == "ready" and v.outline is installed,
      repr(v.outline_state))

# A read taken under this doc_gen, then an install (a landing's), then the
# read's delivery: dropped by the outline generation alone.
delivered[:] = []
V.Viewer._deliver_outline = counting_deliver
reading = backend.hold("outline")
with v.text_cond:
    v._outline_want = True
    v._text_wake = True
    v.text_cond.notify()
reading.wait(10)
v._install_outline(renamed(v.outline))
now = v.outline
backend.release("outline")
pump(1.0)
V.Viewer._deliver_outline = real_deliver
check("p9 a read taken before an install is dropped at its delivery",
      not delivered and v.outline is now and v.outline_state == "ready",
      repr((len(delivered), v.outline_state)))

# ----------------------------------------------------------------- p10

backend = Outlined(REAL)
path = copy_of(OUTLINE, "no entries.pdf")
view, v = open_tab(path, backend)
before = v.outline
titled = v.title(0)
asked = []
real_start_outline = V.Viewer.start_outline


def recording_start_outline(self):
    asked.append((list(self.outline), self.outline_state))
    return real_start_outline(self)


V.Viewer.start_outline = recording_start_outline
backend.rewrite = lambda entries: None
reading = backend.hold("outline")
v.reload()
landed(v)
V.Viewer.start_outline = real_start_outline
check("p10 no entries came with the read: [], \"absent\", and the worker "
      "asked", asked[:1] == [([], "absent")] and v.outline_state == "reading"
      and reading.wait(10), repr((asked, v.outline_state)))
# The review's F2: an emptied outline takes the section off the titles --
# a new list, so the title memo (keyed on its identity) is dropped.
check("p10 ... and the titles lose their section until the worker's read",
      "Alpha" in (titled or "") and v.outline is not before
      and "Alpha" not in (v.title(0) or ""),
      repr((titled, v.title(0))))
backend.release("outline")
settle(lambda: v.outline_state == "ready", 10)

# ----------------------------------------------------------------- p12

backend = Outlined(REAL)
path = copy_of(OUTLINE, "a failed reload.pdf")
view, v = open_tab(path, backend)
kept = v.outline
backend.fail = R.DamagedDocument("no pages found in it")
v.reload()
settle(lambda: v._reload_hold == "failed", 30)
check("p12 a failed reload keeps the outline with the layout it keeps",
      v.outline is kept and kept and v.outline_state == "ready",
      repr((v._reload_hold, v.outline_state)))

# ----------------------------------------------------------------- p13

backend = Outlined(REAL)
path = copy_of(OUTLINE, "carried.pdf")
reading = backend.hold("outline")
# The carry's stamp, as carry_out writes it: without one the tab claims
# nothing and is `gone`, where no read starts (its kinds wait in `rearm`,
# unverified-design R3a) -- an unreal carry.
carried = {"boxes": [list(box.as_tuple()) for box in REAL.geometry(path)],
           "stamp": list(V.file_state(path))}
view, v = open_tab(path, backend, carried=carried, wait=False)
check("p13 the carried start: no read, the outline asked of the worker",
      backend.calls["geometry_outline"] == 0
      and v.outline_state == "reading"
      and (v._outline_want or reading.is_set()),
      repr((dict(backend.calls), v.outline_state, v._outline_want)))
backend.release("outline")
settle(lambda: v.outline_state == "ready", 10)

plain = Plain(REAL, outlines=False)
path = copy_of(OUTLINE, "poppler.pdf")
view, v = open_tab(path, plain)
check("p13 a backend whose class has no geometry_outline: geometry(), and "
      "\"unsupported\"", plain.calls["geometry"] == 1
      and plain.calls["geometry_outline"] == 0
      and v.outline_state == "unsupported", repr((dict(plain.calls),
                                                  v.outline_state)))

# ----------------------------------------------------------------- p16

panels = []
said = []
real_panel, real_said = P.sublime.show_quick_panel, P.sublime.status_message
P.sublime.show_quick_panel = lambda window, items, *a, **k: panels.append(
    (sublime.checked_quick_panel(items, *a, **k), a))
P.sublime.status_message = lambda text: said.append(text)
try:
    backend = Outlined(REAL)
    path = copy_of(VERIFY, "a panel.pdf")
    view, v = open_tab(path, backend)
    old = list(v.outline)
    # Opened during the read, picked after the landing: the sections moved
    # (each entry two pages on), one is gone.
    gone = len(old) // 2
    backend.rewrite = lambda entries: [
        (d, t, min(p + 2, v.n_pages())) + tuple(rest)
        for i, (d, t, p, *rest) in enumerate(entries) if i != gone]
    started = backend.hold("geometry_outline")
    v.reload()
    started.wait(10)
    P.PdfPaneOutlineCommand(view).run(None)
    shown = panels[-1] if panels else None
    opened_at = v.view.viewport_position()[1]
    back_before = len(v.tab_place.back)
    backend.release("geometry_outline")
    landed(v)
    pick = 1 if gone != 1 else 2
    previewed_at = None
    if shown is not None:
        chosen, previewed = shown[1][0], shown[1][3]
        # The review's F4: a preview moves the view; then Enter on an entry
        # the new outline lost is a cancel -- the reader put back where he
        # was when the panel opened, nothing pushed on Back.
        previewed(pick)
        sublime.drain()
        previewed_at = v.view.viewport_position()[1]
        previewed(gone)
        chosen(gone)
        sublime.drain()
    check("p16 an entry the new outline lost: picked, it is a cancel",
          previewed_at is not None and previewed_at != opened_at
          and v.view.viewport_position()[1] == opened_at
          and len(v.tab_place.back) == back_before,
          repr((opened_at, previewed_at, v.view.viewport_position()[1],
                back_before, len(v.tab_place.back))))
    if shown is not None:
        chosen(pick)
        sublime.drain()
    page = v.tab_place.current_page() + 1
    want = min(old[pick][2] + 2, v.n_pages())
    check("p16 the panel opened in a read, picked after the landing: the NEW "
          "outline's page", shown is not None and len(shown[0]) == len(old)
          and page == want and want != old[pick][2],
          repr((page, want, old[pick][2])))

    # The review's F5: the same length -- each entry two pages on, none
    # gone -- and one (depth, title) twice: the index finds the pick's own
    # entry, where a lookup by (depth, title) alone would take the first.
    source = REAL.outline(VERIFY)[0]
    pages_now = v.n_pages()
    a, b = next((a, b) for a in range(len(source))
                for b in range(a + 1, len(source))
                if source[a][0] == source[b][0]
                and source[a][2] != source[b][2]
                and source[b][2] + 2 <= pages_now)

    def doubled(entries, shift=0):
        return [(d, "Exercises" if i in (a, b) else t,
                 min(p + shift, pages_now)) + tuple(rest)
                for i, (d, t, p, *rest) in enumerate(entries)]
    backend = Outlined(REAL)
    backend.rewrite = doubled
    path = copy_of(VERIFY, "a twice.pdf")
    view, v = open_tab(path, backend)
    backend.rewrite = lambda entries: doubled(entries, 2)
    started = backend.hold("geometry_outline")
    v.reload()
    started.wait(10)
    P.PdfPaneOutlineCommand(view).run(None)
    shown = panels[-1]
    backend.release("geometry_outline")
    landed(v)
    shown[1][0](b)
    sublime.drain()
    page = v.tab_place.current_page() + 1
    check("p16 the same length: the pick's own entry by its index, a title "
          "twice", page == source[b][2] + 2 and source[a][2] != source[b][2],
          repr((a, b, page, source[a][2], source[b][2])))

    # ------------------------------------------------------------- p17
    # Both of the command's checks go through _outline_unavailable: a
    # state it answers for reaches run and the wait alike.
    real_unavailable = P._outline_unavailable
    P._outline_unavailable = lambda viewer: viewer.outline_state in (
        "failed", "unsupported", "gone for this row")
    # Said as what it is (outlines of damaged PDFs, B-4: outline_sentence).
    unread = "PdfPane: the outline of %s could not be read" \
        % os.path.basename(v.path)
    try:
        v.outline_state = "gone for this row"
        said[:] = []
        P.PdfPaneOutlineCommand(view).run(None)
        check("p17 run: a state the helper names is told at once",
              said == [unread], repr(said))
        v.outline_state = "reading"
        said[:] = []
        P.PdfPaneOutlineCommand(view).run(None)
        v.outline_state = "gone for this row"
        # The timers due, one by one, until the wait has spoken (other
        # tabs' timers may come first). It looks every 50 ms: ended by the
        # state, at its next look; a wait blind to the state would say the
        # same line only when its 40 looks ran out, 2 s on the fake clock.
        began = sublime._now[0]
        for _ in range(200):
            if len(said) > 1 or not sublime.drain_delayed(1):
                break
            sublime.drain()
        waited = sublime._now[0] - began
        check("p17 _wait: the same state ends the wait at its next look",
              said == ["PdfPane: reading the outline...", unread]
              and waited <= 100, repr((said, waited)))
        v.outline_state = "failed"
        said[:] = []
        P.PdfPaneOutlineCommand(view).run(None)
        check("p17 ... and \"failed\" through run",
              said == [unread], repr(said))
    finally:
        P._outline_unavailable = real_unavailable
        v.outline_state = "ready"
finally:
    P.sublime.show_quick_panel = real_panel
    P.sublime.status_message = real_said

for viewer in list(V.VIEWERS.values()):
    viewer.close()
sublime.drain()
shutil.rmtree(ROOT, ignore_errors=True)
print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)

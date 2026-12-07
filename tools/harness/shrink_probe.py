"""A PDF replaced by a SHORTER one says nothing about the pages it lost.

Seen on the rig (D1b, 'Seen beside the boxes'; master 84a73af, 8 of 8): the
63-page short.pdf copied over by short5.pdf (5 pages), the reader on page 8 (this probe
models it with 8 pages copied over by 5), and after
the reload the bar said "PdfPane: could not render page 8", then "could not
render pages 6, 7, 9, 10" -- pages the file no longer has -- and showed
"Page 8 / 5" for ~14 ms. A lying message (his severity rule: class 1).

Why: through the read the poll keeps writing `wanted` from the old layout
(the reader's pages 6-8), and _reloaded opens the reads (_claim, the edge
into `claimed`, wakes the render worker) before its own sync_wanted writes
the new layout's set. In the editor every API call between the two is a
round trip that lets the worker run, so the worker took the old pages, asked
mutool for them with the new page count, and every one came back missing --
reported as a failure of the document. And _reloaded's update_status ran
before that sync_wanted re-read the view's range, so the bar named the old
topmost page over the new count.

The interleaving: the harness's sublime is pure Python and never lets go of
the GIL inside an API call, so the worker would only rarely get in between.
`EDITOR` arms make the worker take its batch at the reads edge before the UI
thread goes on -- the editor's order, 8 of 8 on the rig. `NATURAL` arms do
not force it (there the bar's "Page 8 / 5" is deterministic, the renders are
a race the harness rarely loses).

Real mutool, real fixtures made here with `mutool merge` from verify.pdf
(pages 1-8, 1-5, and 65-69 whose last page mutool refuses: "too many
separations"), a real buffer (buffer_view.py), the real poll, reload and
render worker. The read is held until the poll has run during it, as a read
of any size lets it.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 shrink_probe.py
"""
import contextlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
from buffer_view import BufferView, RealPhantom, LAID, BAR
import PdfPane.core.viewer as V
from PdfPane.core.renderer import detect_backend

sublime.Phantom = RealPhantom
FIX = os.path.join(os.path.realpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "PdfPane")), "tests", "fixtures")
VERIFY = os.path.join(FIX, "verify.pdf")
FAIL = []
PAGE_RE = re.compile(r"Page (\d+) / (\d+)")


def check(label, ok, detail=""):
    print("%-66s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


class Recording:
    """The real backend, every render call kept: (pages, page_count). A
    batch whose first page is in `hold` waits for `release` -- a render in
    flight across the reload."""

    def __init__(self, real):
        self.real = real
        self.calls = []
        self.hold = set()
        self.release = threading.Event()
        self.holding = threading.Event()

    def __getattr__(self, name):
        return getattr(self.real, name)

    def render(self, pdf, pages, width, **kwargs):
        pages = list(pages)
        self.calls.append((pages, kwargs.get("page_count")))
        if self.hold and set(pages) & self.hold:
            self.hold = set()
            self.holding.set()
            self.release.wait(30)
        return self.real.render(pdf, pages, width, **kwargs)


tmp = tempfile.mkdtemp(prefix="shrink probe ")         # a space, on purpose
EIGHT = os.path.join(tmp, "eight.pdf")
FIVE = os.path.join(tmp, "five.pdf")
FIVE_BAD = os.path.join(tmp, "five, the last refused.pdf")
for out, pages in ((EIGHT, "1-8"), (FIVE, "1-5"), (FIVE_BAD, "65-69")):
    subprocess.check_call(["mutool", "merge", "-o", out, VERIFY, pages])
REAL = detect_backend("mupdf")
check("the fixtures have 8, 5 and 5 pages",
      [len(REAL.geometry(p)) for p in (EIGHT, FIVE, FIVE_BAD)] == [8, 5, 5])

printed = io.StringIO()


def pump(seconds):
    end = time.time() + seconds
    while time.time() < end:
        with contextlib.redirect_stdout(printed):
            sublime.drain()
        time.sleep(0.01)


def tick(v, seconds=0.1):
    v.last_stat = 0.0                   # its file check is due
    with contextlib.redirect_stdout(printed):
        v.poll()
    pump(seconds)


def shrink(replacement, editor, inflight=False):
    """Open the 8 pages on page 8, copy `replacement` over the file, let
    the reload land and the renders settle. Returns what was seen after
    the copy-over: (viewer, backend calls, bar writes, console lines)."""
    doc = os.path.join(tmp, "the document.pdf")
    shutil.copyfile(EIGHT, doc)
    os.utime(doc, (time.time() - 3600,) * 2)
    backend = Recording(REAL)
    if inflight:
        backend.hold = {8}              # page 8's batch, held in flight
    view = BufferView()
    view.extent = LAID
    v = V.Viewer(view, doc, backend)
    V.VIEWERS[view.id()] = v
    v.start()
    deadline = time.time() + 30
    while v.layout is None and time.time() < deadline:
        pump(0.05)
    pump(0.5)
    place = v.tab_place
    view.set_viewport_position((0, place.from_layout(v.layout.page_top(7))))
    for _ in range(8):
        tick(v)
        if inflight and backend.holding.is_set():
            break
    if place.visible[0] != 7:
        raise RuntimeError("not on page 8: %r" % (place.visible,))

    # The read waits until the poll has run during it (a read takes time).
    hold_read, reading = threading.Event(), threading.Event()
    read = v._read_geometry

    def held_read(counted):
        reading.set()
        hold_read.wait(30)
        return read(counted)
    v._read_geometry = held_read
    if editor:
        resumed = v._reads_resumed

        def worker_first():
            # The editor's order: the worker, woken at the reads edge,
            # takes its batch before the UI thread's next API call returns.
            resumed()
            end = time.time() + 2
            while time.time() < end:
                with v.cond:
                    if v.inflight or not v._wake:
                        break
                time.sleep(0.001)
        v._reads_resumed = worker_first

    bar_mark, call_mark = len(BAR.log), len(backend.calls)
    console_mark = len(printed.getvalue())
    shutil.copyfile(replacement, doc)   # a copy-over: same inode, new bytes
    tick(v, 0.05)
    if not reading.wait(10):
        raise RuntimeError("no reload started")
    for _ in range(3):                  # the poll during the read
        tick(v)
    hold_read.set()
    deadline = time.time() + 30
    while v.n_pages() != 5 and time.time() < deadline:
        tick(v, 0.05)
    if inflight:
        backend.release.set()           # the old layout's batch lands now
    for _ in range(12):
        tick(v)
    seen = (v, backend.calls[call_mark:], BAR.log[bar_mark:],
            printed.getvalue()[console_mark:].splitlines())
    # The pages drawn, read before the close: close() drops the rasters
    # (perf2 item 2, Viewer._drop_stores).
    v.drawn = sorted(v.cache)
    v.close()
    V.VIEWERS.pop(view.id(), None)
    return seen


def said_failures(bar, console):
    return ([t for w, t in bar if w == "set_status/pdfpane_err"
             and "could not render" in t],
            [l for l in console if "could not render" in l])


def bar_pages(bar):
    return [tuple(int(x) for x in PAGE_RE.search(t).groups())
            for w, t in bar if w == "set_status/pdfpane"
            and PAGE_RE.search(t)]


try:
    for label, editor, runs in (("editor's order", True, 3),
                                ("natural order", False, 2)):
        for run in range(runs):
            v, calls, bar, console = shrink(FIVE, editor)
            name = "%s, run %d" % (label, run + 1)
            on_bar, in_console = said_failures(bar, console)
            check("%s: the tab shows the new 5 pages" % name,
                  v.n_pages() == 5, "%d" % v.n_pages())
            check("%s: no 'could not render' on the bar" % name,
                  not on_bar, repr(on_bar))
            check("%s: none in the console" % name,
                  not in_console, repr(in_console))
            past = [c for c in calls if any(p > c[1] for p in c[0])]
            check("%s: no render asked past the new end" % name,
                  not past, repr(past))
            check("%s: no page past the end is marked failed" % name,
                  all(p < 5 for p in v.failed), repr(sorted(v.failed)))
            shown = bar_pages(bar)
            check("%s: the bar never names a page past the count" % name,
                  shown and all(page <= count for page, count in shown),
                  repr(shown))
            check("%s: the bar ends on Page 5 / 5" % name,
                  shown and shown[-1] == (5, 5), repr(shown[-1:]))
            check("%s: and the new file's pages are drawn" % name,
                  {3, 4} <= set(v.drawn), repr(v.drawn))

    # A batch of the old layout in flight across the reload (page 8, held
    # in the tool until the landing): its answer is stale, and silent.
    v, calls, bar, console = shrink(FIVE, True, inflight=True)
    on_bar, in_console = said_failures(bar, console)
    check("in flight across the reload: nothing said",
          not on_bar and not in_console, repr((on_bar, in_console)))
    check("in flight across the reload: page 8 not failed",
          all(p < 5 for p in v.failed), repr(sorted(v.failed)))

    # The control: a page of the NEW file that really fails still says so.
    # The reader lands on the last page, 5, which mutool refuses.
    v, calls, bar, console = shrink(FIVE_BAD, True)
    on_bar, in_console = said_failures(bar, console)
    real_bar = "PdfPane: could not render page 5"
    real_console = real_bar + ": too many separations"
    check("control: a page that really fails is said on the bar",
          real_bar in on_bar, repr(on_bar))
    check("control: and in the console, with mutool's reason",
          real_console in in_console, repr(in_console))
    check("control: and nothing else is said",
          set(on_bar) == {real_bar} and set(in_console) == {real_console},
          repr((on_bar, in_console)))
    check("control: it is failed, and nothing past the end",
          v.failed == {4}, repr(sorted(v.failed)))
    shown = bar_pages(bar)
    check("control: the bar says the page could not be drawn",
          any(w == "set_status/pdfpane" and t.startswith("Page 5 / 5")
              and "this page could not be drawn" in t for w, t in bar),
          repr(shown[-1:]))
finally:
    V.shutdown()
    shutil.rmtree(tmp, ignore_errors=True)

print()
print("FAILED: %s" % FAIL if FAIL else "all passed")
sys.exit(1 if FAIL else 0)

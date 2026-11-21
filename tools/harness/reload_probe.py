"""A PDF replaced on disk reloads, whichever way its mtime moved.

poll() reloads when the file's mtime differs from the one the tab claimed.
Until 2026-10-19 it asked for a NEWER one (`>`), while the render worker's
delivery has always treated any change as stale (`!=`). So a PDF replaced
by a copy that keeps an older mtime -- `cp -p`, `rsync -t`, unzip or tar,
Explorer's copy-and-replace -- was never reloaded: the tab kept the old
page count and laid the new file's rasters into it. (`git checkout` is not
one of them: it writes the current time.)

Driven through the real poll(), the real reload and the real MuPDF backend,
on a buffer that is really the tab's (buffer_view.py). The document is
slides.pdf (4 pages); the replacement is verify.pdf, whose page count
differs, so the tab's page count says which file it is showing. os.utime
sets every mtime, so nothing depends on the clock between two writes.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 reload_probe.py
"""
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
from buffer_view import BufferView, RealPhantom, LAID
import PdfPane.core.viewer as V
from PdfPane.core.renderer import detect_backend

sublime.Phantom = RealPhantom
FIX = os.path.join(os.path.realpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "PdfPane")), "tests", "fixtures")
FAIL = []


def check(label, ok, detail=""):
    print("%-64s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


def settle(v, until, timeout=30.0):
    """Drain until `until()` holds: the load's geometry is a thread."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        sublime.drain()
        if until():
            return True
        time.sleep(0.02)
    return False


def tick(v):
    """One poll() whose file check is due (it runs at most every 0.7 s),
    and the timers it queued. Answers whether it scheduled a reload."""
    reloads[0] = landed[0] = 0
    v.last_stat = 0.0
    v.poll()
    sublime.drain()
    return reloads[0] > 0


def reloaded(v):
    """Wait for the reload in flight to land (or 30 s), so that the next
    write cannot reach its geometry() call. True when one landed; False at
    once when the last tick scheduled none."""
    return reloads[0] > 0 and settle(v, lambda: landed[0] > 0)


def replace(path, src, mtime):
    """Put `src`'s bytes at `path` with the given mtime, as `cp -p` does."""
    shutil.copyfile(src, path)
    os.utime(path, (mtime, mtime))


backend = detect_backend("mupdf")
SLIDES = os.path.join(FIX, "slides.pdf")
VERIFY = os.path.join(FIX, "verify.pdf")
N_SLIDES = len(backend.geometry(SLIDES))
N_VERIFY = len(backend.geometry(VERIFY))
check("the two fixtures' page counts differ", N_SLIDES != N_VERIFY,
      "%d and %d" % (N_SLIDES, N_VERIFY))

tmp = tempfile.mkdtemp(prefix="reload probe ")       # a space, on purpose
doc = os.path.join(tmp, "the document.pdf")
NOW = time.time()
OPENED = NOW - 3600.0                   # the file the tab opens
OLDER = NOW - 86400.0                   # a copy that kept an older mtime
NEWER = NOW - 60.0

reloads = [0]                           # reloads poll() scheduled
landed = [0]                            # their answers, landed in the tab
try:
    replace(doc, SLIDES, OPENED)
    view = BufferView()
    view.extent = LAID
    v = V.Viewer(view, doc, backend)
    V.VIEWERS[view.id()] = v
    real_reload = v.reload

    def counted():
        reloads[0] += 1
        real_reload()
    v.reload = counted                  # poll() schedules self.reload
    real_reloaded = v._reloaded

    def answered(*args, **kwargs):
        landed[0] += 1
        real_reloaded(*args, **kwargs)
    v._reloaded = answered              # reload()'s thread calls it

    v.start()
    check("the tab opens the document",
          settle(v, lambda: v.layout is not None)
          and v.n_pages() == N_SLIDES,
          "%s pages" % (v.n_pages() if v.layout else None))
    # The claim is (mtime_ns, size), taken just before the read (the
    # declined-reload rule, 0.1).
    check("and claims the file", v.claim == V.file_state(doc),
          "%r vs %r" % (v.claim, V.file_state(doc)))
    for _ in range(3):                  # a rewrite to follow, a first reading
        tick(v)

    # Nothing changed: no reload. Without this a poll that reloads on
    # every tick would pass everything below.
    check("an unchanged file is not reloaded", not tick(v))

    # THE CASE: replaced by a copy whose mtime is older than the tab's.
    replace(doc, VERIFY, OLDER)
    check("a copy with an OLDER mtime is reloaded", tick(v),
          "claimed %r, file %r" % (v.claim, V.file_state(doc)))
    check("and the tab shows the new file",
          reloaded(v) and v.n_pages() == N_VERIFY,
          "%d pages, the copy has %d" % (v.n_pages(), N_VERIFY))
    check("and claims the copy", v.claim == V.file_state(doc),
          "%r vs %r" % (v.claim, V.file_state(doc)))
    check("and the next poll does not reload it again", not tick(v))

    # A newer one, as a LaTeX build writes: reloaded as it always was.
    replace(doc, SLIDES, NEWER)
    check("a NEWER file is reloaded", tick(v))
    check("and the tab shows it",
          reloaded(v) and v.n_pages() == N_SLIDES,
          "%d pages" % v.n_pages())
    check("and the next poll does not reload it again", not tick(v))

    # Half written with an older mtime: deferred until it is whole, as a
    # newer one is (_complete_on_disk), then reloaded.
    with open(VERIFY, "rb") as f:
        whole = f.read()
    with open(doc, "wb") as f:
        f.write(whole[:len(whole) // 2])
    os.utime(doc, (OLDER, OLDER))
    check("a half-written older file waits for its %%EOF", not tick(v))
    replace(doc, VERIFY, OLDER)
    check("and reloads once it is whole", tick(v))
    check("and the tab shows it",
          reloaded(v) and v.n_pages() == N_VERIFY,
          "%d pages" % v.n_pages())

    v.close()
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print()
print("FAILED: %s" % FAIL if FAIL else "all passed")
sys.exit(1 if FAIL else 0)

"""Copy > Image's scan, scheduled (design v4.1 on v4, S4): the text worker's
pictures job, against the real viewer.py, on savenet_probe's model of
Sublime with the real MuPDF backend, on copies of pictures.pdf (whose
images the real scan finds) in folders whose names have spaces. The
model's own rows are not run here: it is read up to its run section, as
native_probe.py reads it.

Where a row needs a backend that does something the real one cannot be
made to do on demand -- raise, stop on one page, wait -- it replaces
`pictures` on the model's backend for that row only, and says so. Each
such stand-in answers with the real scan's records, or with the real
pictures.Stopped a real stop gives, and a wait is a real process run
through the job's own KillableRunner, killable as mutool is.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 picture_scan_probe.py [ROW ...]

ROW is a row of S4, 4.ROW: 1-16 (4.16 added by the build, see its row),
the S4 follow-up's 19-24, 26 and 28 (design v4.1 10.6; 19 and 21 with
the declined-reload rule), 31-32 (10.12), 34-35: review 2's scenarios F
and G; 36: the scan killed at the edge out of reads-open (batch1 S-1); and 512-513, S5's rows 5.12 and 5.13 (10.14; 5.14 is
route_default_probe.py). Rows
4.15, 4.17, 4.18, 4.25, 4.26 and 4.29 have their take rule's half
headless, in tests/test_scan_queue.py; here is what only the real viewer
can show.
"""
import contextlib
import os
import shutil
import sys
import threading
import time
import traceback

_MODEL = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                      "savenet_probe.py")
with open(_MODEL, encoding="utf-8") as _fh:
    _SOURCE = _fh.read().split(
        "# ------------------------------------------------------------------- run\n")[0]
exec(compile(_SOURCE, _MODEL, "exec"))
ROWS.clear()

import PdfPane.core.pictures as pictures        # noqa: E402
from PdfPane.core import listing                # noqa: E402
import subprocess                               # noqa: E402

PICTURES = os.path.join(REPO, "tests", "fixtures", "pictures.pdf")
SLOW = os.path.join(REPO, "tests", "fixtures", "slow.pdf")
# What another program writes over the tab's file in rows 4.5 and 4.14:
# three pages of text, no image, quick to scan.
PLAIN = os.path.join(REPO, "tests", "fixtures", "outline.pdf")
SETTINGS = sublime.load_settings("PdfPane.sublime-settings")


# ------------------------------------------------------------------ helpers

class Calls:
    """The backend's pictures(), recorded: each job's pages (1-based) and
    how it answered. `stand_in`, if given, answers in its place."""

    def __init__(self, stand_in=None):
        self.jobs = []
        self.answers = []
        self.stand_in = stand_in

    def __call__(self, pdf, pages, **kwargs):
        self.jobs.append(list(pages))
        if self.stand_in is not None:
            found = self.stand_in(pdf, list(pages), **kwargs)
        else:
            found = REAL.pictures(pdf, pages, **kwargs)
        self.answers.append(found)
        return found

    def cancelled(self):
        return [found for found in self.answers
                if isinstance(found, pictures.Stopped)
                and found.kind == pictures.Stopped.CANCEL]

    def asked(self, page):
        """How many jobs asked for `page` (1-based)."""
        return sum(page in job for job in self.jobs)


@contextlib.contextmanager
def scanning(stand_in=None):
    calls = Calls(stand_in)
    BACKEND.pictures = calls
    try:
        yield calls
    finally:
        del BACKEND.pictures


def opened(name, source=PICTURES):
    path = copy_of(name, source)
    view, viewer = open_tab(path)
    return path, view, viewer


def scanned(viewer, page, seconds=30):
    """Wait until `page` (0-based) has a state, draining the deliveries."""
    return wait_for(lambda: page in viewer.pictures, seconds)


def poll_tick(viewer):
    """One poll() whose file check is due, and the timers it queued."""
    viewer.last_stat = 0.0
    viewer.poll()
    run_for(200)


def replace_file(path, source, later=10):
    """Another program writes `source`'s bytes over `path`, a new mtime."""
    shutil.copyfile(source, path)
    stamp = time.time() + later
    os.utime(path, (stamp, stamp))


def touch(path, later=10):
    stamp = time.time() + later
    os.utime(path, (stamp, stamp))


def reloaded(viewer, gen, seconds=30):
    """Poll until a reload past doc_gen `gen` has landed: _drop_text left
    the links absent, and _reloaded asked for them again."""
    deadline = time.time() + seconds
    while time.time() < deadline:
        poll_tick(viewer)
        if viewer.doc_gen > gen and viewer.links_state != "absent":
            return True
        time.sleep(0.02)
    return False


def records_of(pdf, pages, **kwargs):
    """The real scan's answer, for a stand-in to give."""
    return REAL.pictures(pdf, pages, **kwargs)


class Jobs:
    """_next_text_job, instrumented on one viewer: every job it hands out,
    with what was queued and whether the index was building then. A scan
    job's entry also keeps its pictures.Job (kind, chunk, pages)."""

    def __init__(self, viewer):
        self.viewer = viewer
        self.seen = []
        self.scans = []
        self.indexes = []           # (first page of the chunk, when taken)
        real = viewer._next_text_job

        def noted():
            interactive = bool(viewer._xml_solo or viewer._xml_urgent)
            opening = bool(viewer._links_want or viewer._annots_want
                           or viewer._outline_want)
            queued = bool(interactive or opening
                          or viewer._index_want is not None
                          or viewer._xml_want)
            busy = viewer._index_busy
            job = real()
            if job is not None:
                self.seen.append((job[0], busy, queued, time.monotonic()))
                if job[0] == "pictures":
                    self.scans.append((job[1], busy, interactive, opening,
                                       time.monotonic()))
                elif job[0] == "index":
                    self.indexes.append((job[1], time.monotonic()))
            return job
        viewer._next_text_job = noted

    def kinds(self):
        return [kind for kind, _busy, _queued, _at in self.seen]

    def labels(self):
        """Each job as a short word: index, links, ..., and a scan job as
        screen/rest/solo with its kind."""
        out, scans = [], iter(self.scans)
        for kind, _b, _q, _at in self.seen:
            if kind != "pictures":
                out.append(kind)
                continue
            job = next(scans)[0]
            out.append("%s-%s" % ("solo" if job.chunk is None else
                                  "screen" if job.screen else "rest",
                                  job.kind))
        return out


def settled(viewer, seconds=30):
    """Until the text worker has nothing in flight or wanted for the scan."""
    def idle():
        with viewer.text_cond:
            return viewer._scan.running is None \
                and not viewer._scan.waiting(time.monotonic()) \
                and viewer._index_want is None \
                and viewer.index_state != "building"
    return wait_for(idle, seconds)


def made(name, *argv):
    """A document made at probe time with mutool, in a folder of its own
    (spaces in its name)."""
    path = os.path.join(folder(), name)
    subprocess.run(["mutool"] + [a.replace("{out}", path) for a in argv],
                   check=True, capture_output=True)
    return path


def pages_of(source, count, name):
    """`count` pages of pictures.pdf over and over (mutool merge)."""
    copies = []
    while len(copies) * 33 < count:
        copies.append(source)
    path = made(name, "merge", "-o", "{out}", *copies)
    if len(copies) * 33 > count:
        cut = made("cut " + name, "merge", "-o", "{out}", path,
                   "1-%d" % count)
        shutil.move(cut, path)
    return path


def scroll_to(viewer, view, page):
    view.y = viewer.layout.offsets()[page]
    poll_tick(viewer)


# -------------------------------------------------------------------- rows

@row(1)
def _():
    # 4.1 a zoom is no rescan: the records are in points (v4 3.3).
    with scanning() as calls:
        path, view, viewer = opened("a zoom.pdf")
        check("row 4.1 page 1 scanned", scanned(viewer, 0)
              and isinstance(viewer.pictures[0], pictures.Scanned),
              repr(viewer.pictures.get(0)))
        settled(viewer)
        before = calls.asked(1)
        viewer.set_zoom(1.6)
        for _ in range(5):
            poll_tick(viewer)
        settled(viewer)
        check("row 4.1 a zoom: page 1 not asked again", calls.asked(1) == before
              and 0 in viewer.pictures, "asked %d -> %d" % (before,
                                                           calls.asked(1)))


@row(2)
def _():
    # 4.2 a reload is a rescan.
    with scanning() as calls:
        path, view, viewer = opened("a reload.pdf")
        scanned(viewer, 0)
        settled(viewer)
        before, gen = calls.asked(1), viewer.doc_gen
        touch(path)
        check("row 4.2 the file changed: reloaded", reloaded(viewer, gen))
        check("row 4.2 and page 1 scanned again",
              wait_for(lambda: calls.asked(1) > before and 0 in viewer.pictures),
              "asked %d -> %d" % (before, calls.asked(1)))


@row(3)
def _():
    # 4.3 a far clone's page is scanned: the tab on page 1, its clone on the
    # last page. Revert: the scan keyed to the tab's range.
    with scanning() as calls:
        path, view, viewer = opened("a far clone.pdf")
        other = clone(view)
        L.on_activated(other)
        L.on_clone(other)
        WIN.focus_view(view)
        far = viewer.n_pages() - 1
        other.y = viewer.layout.offsets()[far]
        poll_tick(viewer)
        check("row 4.3 the clone shows the last page, the tab the first",
              viewer.place(other).visible[0] <= far <= viewer.place(
                  other).visible[1] and viewer.tab_place.visible[0] == 0,
              repr((viewer.tab_place.visible, viewer.place(other).visible)))
        check("row 4.3 the far clone's page is scanned", scanned(viewer, far)
              and isinstance(viewer.pictures[far], pictures.Scanned),
              "jobs %r" % calls.jobs)


@row(4)
def _():
    # 4.4 a scan that raises is not run again in that doc_gen (a stand-in
    # that raises, as a document's own refusal does), and is after a reload.
    def refuses(pdf, pages, **kwargs):
        raise R.RendererError("the probe's refusal")
    with scanning(refuses) as calls:
        path, view, viewer = opened("a refusal.pdf")
        scanned(viewer, 0)
        check("row 4.4 the page failed, with why",
              isinstance(viewer.pictures.get(0), pictures.Failed)
              and "refusal" in viewer.pictures[0].reason,
              repr(viewer.pictures.get(0)))
        asked = calls.asked(1)
        for _ in range(20):
            poll_tick(viewer)
        settled(viewer)
        check("row 4.4 not asked again over 20 polls", calls.asked(1) == asked,
              "%d -> %d" % (asked, calls.asked(1)))
        gen = viewer.doc_gen
        touch(path)
        reloaded(viewer, gen)
        check("row 4.4 asked again after a reload",
              wait_for(lambda: calls.asked(1) > asked), repr(calls.jobs))


@row(5)
def _():
    # 4.5 the file replaced during the scan: its records are dropped, the
    # pages stay absent, and are scanned after the reload. The stand-in
    # holds the job until the file is replaced, then answers with the
    # records of the file as the job began.
    gate = threading.Event()
    first = []

    def held(pdf, pages, **kwargs):
        found = records_of(pdf, pages, **kwargs)
        if not first:
            first.append(pages)
            gate.wait(20)
        return found
    with scanning(held) as calls:
        SETTINGS.set("reload_on_change", False)
        try:
            path, view, viewer = opened("a swap.pdf")
            check("row 4.5 the first job is in flight",
                  wait_for(lambda: first, 20), repr(calls.jobs))
            replace_file(path, PLAIN)
            gate.set()
            wait_for(lambda: viewer._scan.running is None
                     or not set(viewer._scan.running.pages).intersection(
                         [p - 1 for p in first[0]]), 20)
            # Its pages may be scanned again from the new file at once
            # (row 4.14); none from the old one stays.
            stale = [p - 1 for p in first[0]
                     if isinstance(viewer.pictures.get(p - 1),
                                   pictures.Scanned)
                     and viewer.pictures[p - 1].placements]
            check("row 4.5 the old file's records are dropped", not stale,
                  repr(stale))
        finally:
            SETTINGS.set("reload_on_change", True)
        gen = viewer.doc_gen
        touch(path)
        check("row 4.5 reloaded", reloaded(viewer, gen))
        check("row 4.5 and scanned from the file as it is",
              scanned(viewer, 0) and isinstance(viewer.pictures[0],
                                                pictures.Scanned)
              and not viewer.pictures[0].placements,
              repr(viewer.pictures.get(0)))


@row(6)
def _():
    # 4.6 an interactive find goes ahead of a queued scan. (Its second half
    # in v4, a scan ahead of the next index chunk, is reversed by C30:
    # row 9.)
    with scanning():
        path, view, viewer = opened("a find first.pdf")
        settled(viewer)
        jobs = Jobs(viewer)
        # Both queued at one moment: two pages to scan again, and a find.
        with viewer.text_cond:
            viewer.pictures.pop(0, None)
            viewer.pictures.pop(1, None)
            viewer.start_search("Body")
        wait_for(lambda: "xml" in jobs.kinds() and 0 in viewer.pictures, 20)
        kinds = jobs.kinds()
        check("row 4.6 the find's job before the scan job",
              "xml" in kinds and "pictures" in kinds
              and kinds.index("xml") < kinds.index("pictures"), repr(kinds))


@row(7)
def _():
    # 4.7 (and 4.25 on the real viewer) a page the render could not draw
    # is left out of its chunk's jobs. The open's own read-back can clear
    # the render's failed set (a rebuild), so it is set again before every
    # tick, and the row checks it held.
    with scanning() as calls:
        path, view, viewer = opened("a render failure.pdf")
        settled(viewer)
        run_for(500)
        settled(viewer)
        with viewer.text_cond:
            viewer.pictures.pop(1, None)
        held = True
        for _ in range(8):
            with viewer.cond:
                viewer.failed.add(1)
            poll_tick(viewer)
            held = held and 1 in viewer.failed
        settled(viewer)
        check("row 4.7 page 2 failed to render: not scanned",
              1 not in viewer.pictures and held,
              repr((viewer.pictures.get(1), held)))


@row(8)
def _():
    # 4.8 lock order: text_cond is never taken while self.cond is held.
    held = threading.local()
    broken = []

    class Tracked:
        def __init__(self, name, real):
            self.name, self.real = name, real

        def __enter__(self):
            if self.name == "text" and getattr(held, "render", 0):
                broken.append("".join(traceback.format_stack(limit=6)))
            self.real.__enter__()
            setattr(held, self.name, getattr(held, self.name, 0) + 1)
            return self

        def __exit__(self, *exc):
            setattr(held, self.name, getattr(held, self.name) - 1)
            return self.real.__exit__(*exc)

        def __getattr__(self, attr):
            return getattr(self.real, attr)

    with scanning():
        path, view, viewer = opened("a lock order.pdf")
        viewer.cond = Tracked("render", viewer.cond)
        viewer.text_cond = Tracked("text", viewer.text_cond)
        gen = viewer.doc_gen
        for step in range(3):
            viewer.set_zoom(1.0 + 0.3 * step)
            viewer.start_search("Body")
            for _ in range(3):
                poll_tick(viewer)
        touch(path)
        reloaded(viewer, gen)
        settled(viewer)
        viewer.close()
        check("row 4.8 text_cond never taken under self.cond", not broken,
              broken[0] if broken else "")


@row(9)
def _():
    # 4.9, as 10.1 has it: an idle scan job is never taken while the index
    # builds, nor while any other text job is queued; an on-screen one goes
    # ahead of index chunks only, never ahead of a find or the open's
    # reads. At the open and over two recompiles (a reload re-reads the
    # index for every document, master's M-R1).
    big = pages_of(PICTURES, 165, "recompiles.pdf")
    SETTINGS.set("prefetch_pages", 66)      # the window reaches chunk 1
    V.forget_tick_settings()   # the settings' change event (C1)
    try:
        _row_9(big)
    finally:
        SETTINGS.erase("prefetch_pages")
        V.forget_tick_settings()   # the settings' change event (C1)


def _row_9(big):
    with scanning() as calls:
        path, view, viewer = opened("a recompile.pdf", big)
        jobs = Jobs(viewer)
        viewer.start_search("Body")
        for k in range(2):
            gen = viewer.doc_gen
            touch(path, 10 + k)
            reloaded(viewer, gen)
            settled(viewer)
        # Nor in the moments before a load or a reload has queued what it
        # reads: a job taken then is killed by them, a process for nothing.
        check("row 4.9 no scan job killed by the open's or a reload's own "
              "jobs", not calls.cancelled(), repr(calls.answers))
        wrong = [(job, busy, interactive, opening)
                 for job, busy, interactive, opening, _at in jobs.scans
                 if interactive or opening
                 or (job.kind == pictures.IDLE and busy)]
        check("row 4.9 the index was built and the pages scanned",
              "index" in jobs.kinds() and "pictures" in jobs.kinds(),
              repr(jobs.labels()))
        check("row 4.9 idle jobs were among them",
              any(job.kind == pictures.IDLE for job, *_rest in jobs.scans),
              repr(jobs.labels()))
        check("row 4.9 no idle scan job with the index building, none ahead "
              "of a find or the open's reads", not wrong, repr(wrong))


@row(10)
def _():
    # 4.10 a find queued while a scan job runs kills it at once; its pages
    # are scanned later, not failed. The stand-in's job is a real process
    # of 2 s, run through the job's own runner.
    started = []

    def two_seconds(pdf, pages, runner=None, **kwargs):
        started.append(time.monotonic())
        try:
            runner.run(["sleep", "2"])
        except R.PrintCancelled:
            return pictures.Stopped(pictures.Stopped.CANCEL, "cancelled")
        return records_of(pdf, pages, **kwargs)
    with scanning(two_seconds) as calls:
        path, view, viewer = opened("a find kills.pdf")
        jobs = Jobs(viewer)
        check("row 4.10 a scan job running", wait_for(lambda: started, 20))
        time.sleep(0.2)
        asked = time.monotonic()
        viewer.start_search("Body")
        wait_for(lambda: "xml" in jobs.kinds(), 20)
        took = [at for kind, _b, _q, at in jobs.seen if kind == "xml"]
        delay = (took[0] - asked) if took else None
        check("row 4.10 the find's job starts within 50 ms",
              delay is not None and delay < 0.05, "%r s" % delay)
        first = calls.jobs[0]
        settled(viewer, 40)
        check("row 4.10 the killed job's pages scanned later, not failed",
              all(isinstance(viewer.pictures.get(p - 1), pictures.Scanned)
                  for p in first), repr([viewer.pictures.get(p - 1)
                                         for p in first]))


def mutool_running(viewer, page, seconds=30):
    """The mutool of the scan job that has `page` (0-based), once it runs."""
    deadline = time.time() + seconds
    while time.time() < deadline:
        sublime.drain()
        with viewer.text_cond:
            runner, job = viewer._scan_runner, viewer._scan.running
            procs = list(runner.procs) if runner is not None \
                and job is not None and page in job.pages else []
        if procs:
            return procs[0]
        time.sleep(0.01)
    return None


@row(11)
def _():
    # 4.11 _drop_text and close() kill the running scan's mutool: slow.pdf's
    # page 2, seconds of display list, with the real scan.
    for how in ("_drop_text", "close"):
        with scanning():
            path, view, viewer = opened("a kill by %s.pdf" % how, SLOW)
            proc = mutool_running(viewer, 1)
            # A run of the runner is the landed killable core's _Started;
            # its process is .p (killable/design.md).
            check("row 4.11 (%s) the scan's mutool runs" % how,
                  proc is not None and proc.p.poll() is None)
            if proc is None:
                continue
            getattr(viewer, how)()
            deadline = time.time() + 2
            while proc.p.poll() is None and time.time() < deadline:
                time.sleep(0.01)
            check("row 4.11 (%s) and is gone at once" % how,
                  proc.p.poll() is not None, "pid %d" % proc.p.pid)
            run_for(200)


@row(12)
def _():
    # 4.12 the tool cannot be started, once: the pages are not failed, and
    # are scanned 5 s later. The stand-in's first job is the real backend
    # with its tool path pointing at a missing binary.
    broken = R.MuPdfBackend({"mutool": R.ToolSpec(
        "mutool", ["/nonexistent/mutool"], "native", "1.23.10")})
    stopped = []

    def once_missing(pdf, pages, **kwargs):
        if not stopped:
            found = broken.pictures(pdf, pages, **kwargs)
            if found.kind != pictures.Stopped.CANCEL:   # a find came first
                stopped.append((time.monotonic(), pages, found))
            return found
        return records_of(pdf, pages, **kwargs)
    with scanning(once_missing) as calls:
        path, view, viewer = opened("a missing tool.pdf")
        check("row 4.12 the first job could not start",
              wait_for(lambda: stopped, 20)
              and isinstance(stopped[0][2], pictures.Stopped)
              and stopped[0][2].kind == pictures.Stopped.LAUNCH,
              repr(stopped))
        at, pages, _found = stopped[0]
        first = pages[0] - 1
        run_for(200)
        check("row 4.12 its pages are not failed",
              not isinstance(viewer.pictures.get(first), pictures.Failed),
              repr(viewer.pictures.get(first)))
        deadline = time.time() + 15
        while first not in viewer.pictures and time.time() < deadline:
            poll_tick(viewer)
            time.sleep(0.05)
        again = [k for k, job in enumerate(calls.jobs) if k and pages[0] in job]
        check("row 4.12 scanned again, 5 s or more later",
              isinstance(viewer.pictures.get(first), pictures.Scanned)
              and time.monotonic() - at >= 5.0, repr((again,
                                                      viewer.pictures.get(first))))


@row(13)
def _():
    # 4.13 a reload during a scan job: the same pages are scanned in the new
    # doc_gen. The stand-in holds the first job until the reload landed.
    gate = threading.Event()
    first = []

    def held(pdf, pages, **kwargs):
        if not first:
            first.append(pages)
            gate.wait(20)
        return records_of(pdf, pages, **kwargs)
    with scanning(held) as calls:
        path, view, viewer = opened("a reload mid job.pdf")
        check("row 4.13 a job in flight", wait_for(lambda: first, 20))
        gen = viewer.doc_gen
        touch(path)
        check("row 4.13 reloaded meanwhile", reloaded(viewer, gen))
        gate.set()
        page = first[0][0] - 1
        deadline = time.time() + 20
        while page not in viewer.pictures and time.time() < deadline:
            poll_tick(viewer)
        check("row 4.13 its pages scanned in the new doc_gen",
              isinstance(viewer.pictures.get(page), pictures.Scanned)
              and calls.asked(page + 1) >= 2, repr(calls.jobs))


@row(14)
def _():
    # 4.14, the put-back variant (round 3; attack v2 V5): reload_on_change
    # false, the file replaced during a job, then the original put back --
    # same inode, size and mtime_ns -- with no Reload. The delivery's
    # bracket drops the job, its pages go back, and they are scanned again
    # from the original. Revert: no release on that road -> never again.
    gate = threading.Event()
    first = []

    def held(pdf, pages, **kwargs):
        found = records_of(pdf, pages, **kwargs)
        if not first:
            first.append(pages)
            gate.wait(20)
        return found
    SETTINGS.set("reload_on_change", False)
    try:
        with scanning(held) as calls:
            path, view, viewer = opened("no reload.pdf")
            wait_for(lambda: first, 20)
            st0 = os.stat(path)
            with open(path, "rb") as fh:
                original = fh.read()
            replace_file(path, PLAIN)
            gate.set()
            page = first[0][0] - 1
            wait_for(lambda: viewer._scan.running is None
                     or page not in viewer._scan.running.pages, 20)
            run_for(200)
            dropped = page not in viewer.pictures
            with open(path, "wb") as fh:        # the same inode
                fh.write(original)
            os.utime(path, ns=(st0.st_atime_ns, st0.st_mtime_ns))
            deadline = time.time() + 20
            while time.time() < deadline and not (
                    isinstance(viewer.pictures.get(page), pictures.Scanned)):
                poll_tick(viewer)
            state = viewer.pictures.get(page)
            check("row 4.14 the job over the swap was dropped", dropped,
                  repr(viewer.pictures.get(page)))
            check("row 4.14 its pages released and scanned again",
                  calls.asked(page + 1) >= 2 and isinstance(
                      state, pictures.Scanned), repr(calls.jobs))
            check("row 4.14 from the file as it is now, the original",
                  isinstance(state, pictures.Scanned)
                  and state.version == viewer.version
                  and state.version[1] == V.file_state(path),
                  repr(state))
    finally:
        SETTINGS.set("reload_on_change", True)


@row(15)
def _():
    # 4.15 on the real viewer: an 8-page document whose chunk job stops
    # whenever page 5 is in it -- the job that held it, then each of its
    # pages alone, once; every other page scanned, page 5 failed, said once;
    # none batched again. (No page off screen while an index builds: the
    # headless half, test_scan_queue.)
    def stops_on_5(pdf, pages, **kwargs):
        if 5 in pages:
            return pictures.Stopped(pictures.Stopped.CRASH,
                                    "killed by signal 11")
        return records_of(pdf, pages, **kwargs)
    eight = made("eight pages.pdf", "merge", "-o", "{out}", PICTURES, "1-8")
    with scanning(stops_on_5) as calls:
        path, view, viewer = opened("stops on 5.pdf", eight)
        settled(viewer, 40)
        batch = [job for job in calls.jobs if 5 in job]
        first = batch[0] if batch else []
        check("row 4.15 a job of several pages held page 5",
              len(first) > 1, repr(calls.jobs))
        after = calls.jobs[calls.jobs.index(first) + 1:] if first else []
        singles = [job for job in after if set(job) & set(first)]
        check("row 4.15 then each of them alone, once",
              sorted(singles) == sorted([p] for p in first),
              repr(calls.jobs))
        states = [viewer.pictures.get(p) for p in range(8)]
        check("row 4.15 seven scanned, page 5 failed",
              [type(s).__name__ for s in states].count("Scanned") == 7
              and isinstance(viewer.pictures.get(4), pictures.Failed),
              repr(states))


@row(16)
def _():
    # 4.16 (added) the moment between a text job and its delivery is not
    # idle either: a find's batch that fails is asked again one page at a
    # time by its delivery, and a scan job taken before it lands would be
    # killed by it. The stand-in for stext fails any XML batch of several
    # pages, as a page mutool cannot parse makes it fail (hits_probe's).
    real_stext = REAL.stext

    def one_by_one(path, pages, form="json", **kwargs):
        if form == "xml" and len(pages) > 1:
            raise R.RendererError("mutool: cannot parse page %d" % pages[0])
        return real_stext(path, pages, form, **kwargs)
    BACKEND.stext = one_by_one
    try:
        with scanning() as calls:
            path, view, viewer = opened("a failed batch.pdf")
            settled(viewer)
            jobs = Jobs(viewer)
            with viewer.text_cond:
                viewer.pictures.pop(0, None)
                viewer.pictures.pop(1, None)
                viewer.start_search("Body")
            wait_for(lambda: jobs.kinds().count("xml") >= 2
                     and 0 in viewer.pictures, 30)
            settled(viewer)
            check("row 4.16 the batch failed and was asked page by page",
                  jobs.kinds().count("xml") >= 3, repr(jobs.kinds()))
            check("row 4.16 no scan job killed by the delivery's own work",
                  not calls.cancelled(), repr(calls.answers))
    finally:
        del BACKEND.stext


sys.path.insert(0, os.path.join(REPO, "tests"))


def header_doc(name, pages=20):
    """picture_stand_ins' header pages: a logo in the top band and body
    text below on every page (rows 4.23 and 4.28)."""
    import picture_stand_ins as S
    return S.header_pages(folder(), pages)


def holding(seconds, started=None):
    """A stand-in whose job is a real process of `seconds`, run through the
    job's own runner, then the real records (row 4.10's): killable as
    mutool is. `started` gets each job's runner."""
    def stand_in(pdf, pages, runner=None, **kwargs):
        if started is not None:
            started.append(runner)
        try:
            runner.run(["sleep", str(seconds)])
        except R.PrintCancelled:
            return pictures.Stopped(pictures.Stopped.CANCEL, "cancelled")
        return records_of(pdf, pages, runner=runner, **kwargs)
    return stand_in


@row(20)
def _():
    # 4.20 a stop on a file swapped during the job: its pages are asked
    # again -- once the tab claims the new file -- neither FAILED nor split
    # (the review's F4). Revert: the stop booked -> FAILED, or the job
    # split into solos.
    gate = threading.Event()
    first = []

    def stops_over_the_swap(pdf, pages, **kwargs):
        if not first:
            first.append(pages)
            gate.wait(20)
            return pictures.Stopped(pictures.Stopped.CRASH,
                                    "exited with status 1")
        return records_of(pdf, pages, **kwargs)
    SETTINGS.set("reload_on_change", False)
    try:
        with scanning(stops_over_the_swap) as calls:
            path, view, viewer = opened("swapped mid stop.pdf")
            wait_for(lambda: first, 20)
            replace_file(path, PLAIN)
            gate.set()
            pages = [p - 1 for p in first[0]]
            wait_for(lambda: viewer._scan.running is None
                     or not set(pages) & set(viewer._scan.running.pages), 20)
            run_for(200)
            check("row 4.20 not FAILED, not split",
                  not any(isinstance(viewer.pictures.get(p), pictures.Failed)
                          for p in pages)
                  and not set(pages) & viewer._scan.solo,
                  repr(([viewer.pictures.get(p) for p in pages],
                        viewer._scan.solo)))
            # The swapped file is not the claim (review 2's F1): nothing is
            # asked of it until the tab claims it, here by PdfPane: Reload.
            viewer.reload()
            deadline = time.time() + 20
            while time.time() < deadline and not isinstance(
                    viewer.pictures.get(pages[0]), pictures.Scanned):
                poll_tick(viewer)
            check("row 4.20 asked again after the Reload, and scanned",
                  calls.asked(pages[0] + 1) >= 2
                  and isinstance(viewer.pictures.get(pages[0]),
                                 pictures.Scanned), repr(calls.jobs))
    finally:
        SETTINGS.set("reload_on_change", True)


@row(22)
def _():
    # 4.22 during an index build (a recompile), the chunk holding the page
    # on screen is scanned right after its own index chunk -- its screen
    # job, then its rest job -- and before the next index chunk; a wanted
    # chunk with no page on screen only after the index. 165 pages, the
    # view at the end of chunk 1, its prefetch reaching into chunk 2.
    big = pages_of(PICTURES, 165, "chunks.pdf")
    with scanning() as calls:
        path, view, viewer = opened("chunks 4.22.pdf", big)
        settled(viewer, 60)
        scroll_to(viewer, view, 125)
        first, last = viewer.tab_place.visible
        SETTINGS.set("prefetch_pages", max(1, 128 - last))
        V.forget_tick_settings()   # the settings' change event (C1)
        try:
            poll_tick(viewer)
            settled(viewer, 60)
            check("row 4.22 the view in chunk 1, its window into chunk 2",
                  first >= 64 and last < 128, repr((first, last)))
            jobs = Jobs(viewer)
            gen = viewer.doc_gen
            touch(path)
            reloaded(viewer, gen)
            settled(viewer, 60)
            seen = [(kind, job) for kind, job in zip(
                jobs.kinds(), _scan_jobs(jobs))]
            order = jobs.labels()
            index_at = [k for k, kind in enumerate(order) if kind == "index"]
            scans = [(k, job) for k, (kind, job) in enumerate(seen)
                     if kind == "pictures"]
            on_chunk_1 = [(k, job) for k, job in scans if job.chunk == 1
                          or (job.chunk is None and 64 <= job.pages[0] < 128)]
            check("row 4.22 chunk 1's screen job, then its rest job, right "
                  "after its own index chunk and before the next",
                  len(index_at) >= 2 and len(on_chunk_1) >= 2
                  and on_chunk_1[0][1].screen
                  and not on_chunk_1[1][1].screen
                  and index_at[0] < on_chunk_1[0][0] < on_chunk_1[1][0]
                  < index_at[1], repr(order))
            later = [(k, job) for k, job in scans if job.chunk == 2]
            check("row 4.22 chunk 2 (no page on screen) only after the index",
                  later and later[0][1].kind == pictures.IDLE
                  and later[0][0] > index_at[-1], repr(order))
        finally:
            SETTINGS.erase("prefetch_pages")
            V.forget_tick_settings()   # the settings' change event (C1)


def _scan_jobs(jobs):
    """jobs.seen, with each scan job's pictures.Job (None for the rest)."""
    scans = iter(jobs.scans)
    return [next(scans)[0] if kind == "pictures" else None
            for kind, _b, _q, _at in jobs.seen]


@row(23)
def _():
    # 4.23 (uV6, uV12) the on-screen job survives the index, start_annots
    # after a save, the links, the outline and _xml_want; it is killed by
    # an interactive find, _drop_text and close(); an idle one by any of
    # them. During a Find All of ~40 batches a waiting on-screen job starts
    # once at most (it waits for every owed delivery).
    def queue_each(viewer, view):
        yield "the index", viewer._begin_index
        def annots():
            viewer.annots_state = "absent"
            viewer.start_annots()
        yield "start_annots after a save", annots
        def links():
            viewer.links_state = "absent"
            viewer.start_links()
        yield "the links", links
        def outline():
            viewer.outline_state = "absent"
            viewer.start_outline()
        yield "the outline", outline
        def want():
            with viewer.text_cond:
                viewer._xml_want.append(0)
                viewer._preempt_scan()
                viewer._text_wake = True
                viewer.text_cond.notify()
        yield "_xml_want", want

    def running_job(viewer, started, count):
        wait_for(lambda: len(started) > count
                 and viewer._scan.running is not None, 20)
        return started[-1] if len(started) > count else None

    def why(viewer):
        """What the take saw, when no job started."""
        with viewer.text_cond:
            q = viewer._scan
            return ("running %r waiting %r reading %r owed %r offered %r "
                    "claimed %r index %r busy %r states0 %r"
                    % (q.running, q.waiting(time.monotonic()),
                       viewer._scan_reading, viewer._deliveries_owed,
                       viewer._scan_offered, viewer._scan_claimed(),
                       viewer.index_state, viewer._index_busy,
                       q.states.get(0)))

    started = []
    with scanning(holding(3, started)):
        path, view, viewer = opened("kill table.pdf")
        for what, fn in queue_each(viewer, view):
            settled(viewer, 40)
            count = len(started)
            with viewer.text_cond:
                viewer.pictures.pop(0, None)
            poll_tick(viewer)
            runner = running_job(viewer, started, count)
            kind = viewer._scan.running.kind if runner else None
            fn()
            time.sleep(0.1)
            check("row 4.23 an on-screen job survives %s" % what,
                  runner is not None and kind == pictures.ON_SCREEN
                  and not runner.cancelled, repr((kind, runner))
                  if runner else why(viewer))
        for what in ("an interactive find", "_drop_text", "close()"):
            settled(viewer, 40)
            count = len(started)
            with viewer.text_cond:
                viewer.pictures.pop(0, None)
            poll_tick(viewer)
            runner = running_job(viewer, started, count)
            if what == "an interactive find":
                viewer.start_search("Body")
            elif what == "_drop_text":
                viewer._drop_text()
            else:
                viewer.close()
            check("row 4.23 an on-screen job is killed by %s" % what,
                  runner is not None and runner.cancelled, repr(runner))
            if what == "_drop_text":
                gen = viewer.doc_gen
                touch(path)
                reloaded(viewer, gen)
    # idle: a page of chunk 1 with no page of it on screen
    big = pages_of(PICTURES, 100, "idle kills.pdf")
    started = []
    with scanning(holding(3, started)):
        path, view, viewer = opened("idle kill table.pdf", big)
        SETTINGS.set("prefetch_pages", 70)
        V.forget_tick_settings()   # the settings' change event (C1)
        try:
            for what, fn in queue_each(viewer, view):
                settled(viewer, 60)
                count = len(started)
                with viewer.text_cond:
                    viewer.pictures.pop(70, None)
                poll_tick(viewer)
                runner = running_job(viewer, started, count)
                kind = viewer._scan.running.kind if runner else None
                fn()
                time.sleep(0.1)
                check("row 4.23 an idle job is killed by %s" % what,
                      runner is not None and kind == pictures.IDLE
                      and runner.cancelled, repr((kind, runner))
                      if runner else why(viewer))
        finally:
            SETTINGS.erase("prefetch_pages")
            V.forget_tick_settings()   # the settings' change event (C1)
    # Find All over 320 pages with the word on every page.
    many = made("many.pdf", "merge", "-o", "{out}",
                *([header_doc("header.pdf")] * 16))
    started = []
    with scanning(holding(0.5, started)):
        path, view, viewer = opened("find all.pdf", many)
        settled(viewer, 90)
        jobs = Jobs(viewer)
        viewer.start_search("fox")
        with viewer.text_cond:
            viewer.pictures.pop(0, None)
            viewer.pictures.pop(1, None)
        before = len(started)
        said = []

        class Sink(listing.Holder):
            def list_rows(self, rows):
                pass

            def list_status(self, status):
                said.append(status.state)
        viewer.list_open("scan", Sink())
        deadline = time.time() + 120
        while time.time() < deadline and "done" not in said:
            sublime.drain()
            time.sleep(0.01)
        batches = jobs.kinds().count("xml")
        check("row 4.23 Find All read its batches", batches >= 30,
              "%d batches" % batches)
        # The list's XML (find-all step 3) kills no on-screen job, as the
        # count's urgent queue did once: the two popped pages' jobs each
        # run once to their end. The owed-delivery wait's revert is ~38.
        check("row 4.23 during them the on-screen job is never killed, each "
              "page's started once at most", len(started) - before <= 2
              and not any(r.cancelled for r in started[before:]),
              "%d starts in %d batches, cancelled %s"
              % (len(started) - before, batches,
                 [r.cancelled for r in started[before:]]))


@row(24)
def _():
    # 4.24 (rewritten, Q-R, 10.11): a reload of a PDF with neither SyncTeX
    # nor a search: the index runs (master's M-R1), and the page on screen
    # is scanned right after its index chunk, never before it. After a
    # failed index chunk, its pages and the later ones are scanned as idle
    # work.
    with scanning() as calls:
        path, view, viewer = opened("plain reload.pdf")
        settled(viewer)
        jobs = Jobs(viewer)
        gen = viewer.doc_gen
        touch(path)
        reloaded(viewer, gen)
        settled(viewer)
        order = jobs.kinds()
        check("row 4.24 the reload re-read the index, then scanned",
              "index" in order and "pictures" in order
              and order.index("index") < order.index("pictures")
              and viewer.index_state == "complete", repr(jobs.labels()))
    # A turn, mid-build, into a chunk not indexed yet: its screen job waits
    # for that chunk's index. After a recompile the index reads chunk 0 (on
    # screen) and is then held on chunk 1 until the turn to p. 201 is made;
    # chunk 1's delivery picks chunk 3, and nothing is owed then, so only
    # the eligible rule keeps chunk 3's scan behind its index chunk.
    real_stext = REAL.stext
    gate, armed = threading.Event(), threading.Event()

    def held(path, pages, form="json", **kwargs):
        if form == "json" and pages[0] == 65 and armed.is_set():
            gate.wait(30)
        return real_stext(path, pages, form, **kwargs)
    big = pages_of(PICTURES, 260, "mid build.pdf")
    BACKEND.stext = held
    try:
        with scanning() as calls:
            path, view, viewer = opened("mid build 4.24.pdf", big)
            settled(viewer, 60)
            armed.set()
            gen = viewer.doc_gen
            touch(path)
            reloaded(viewer, gen)
            check("row 4.24 the index is held on chunk 1",
                  wait_for(lambda: viewer._index_taken == (64, 127), 30),
                  repr(viewer._index_taken))
            jobs = Jobs(viewer)
            scroll_to(viewer, view, 200)
            gate.set()
            settled(viewer, 60)
            indexed_at = [t for lo, t in jobs.indexes if lo == 192]
            scanned_at = [at for job, _b, _i, _o, at in jobs.scans
                          if any(192 <= p < 256 for p in job.pages)]
            check("row 4.24 the chunk turned to is scanned only after its "
                  "own index chunk", indexed_at and scanned_at
                  and indexed_at[0] < scanned_at[0],
                  repr((jobs.labels(), indexed_at[:1], scanned_at[:1])))
    finally:
        gate.set()
        del BACKEND.stext
    # A failed index chunk: chunk 1 of 165 pages cannot be read.

    def chunk_1_fails(path, pages, form="json", **kwargs):
        if form == "json" and 65 in pages:
            raise R.RendererError("mutool: cannot read page 65")
        return real_stext(path, pages, form, **kwargs)
    big = pages_of(PICTURES, 165, "failed chunk.pdf")
    BACKEND.stext = chunk_1_fails
    try:
        with scanning() as calls:
            path, view, viewer = opened("failed chunk 4.24.pdf", big)
            settled(viewer, 60)
            scroll_to(viewer, view, 100)
            settled(viewer, 60)
            check("row 4.24 the index failed at chunk 1",
                  viewer.index_state == "failed", viewer.index_state)
            check("row 4.24 and the pages past it are scanned",
                  wait_for(lambda: isinstance(viewer.pictures.get(100),
                                              pictures.Scanned), 30),
                  repr(viewer.pictures.get(100)))
    finally:
        del BACKEND.stext


@row(26)
def _():
    # 4.26 the viewer's half: a rest job that yields while the index builds
    # (a stand-in answering its first two pages) is not taken again until
    # the next index chunk's delivery, and that index chunk starts within
    # 50 ms of the yield's delivery (its booking, on the worker).
    yields, armed = [], []

    def yields_while_building(pdf, pages, **kwargs):
        found = records_of(pdf, pages, **kwargs)
        if armed and len(pages) > 2 and not yields:
            yields.append(pages)
            return {p: found[p] for p in pages[:2]}
        return found
    big = pages_of(PICTURES, 165, "yields.pdf")
    with scanning(yields_while_building) as calls:
        path, view, viewer = opened("yields 4.26.pdf", big)
        settled(viewer, 60)
        jobs = Jobs(viewer)
        delivered = []
        real = viewer._book_scan

        def noted(job, payload, error, *version_after):
            said = real(job, payload, error, *version_after)
            delivered.append((time.monotonic(), job[1]))
            return said
        viewer._book_scan = noted
        armed.append(True)
        gen = viewer.doc_gen
        touch(path)
        reloaded(viewer, gen)
        settled(viewer, 60)
        if not yields:
            check("row 4.26 a rest job yielded while the index built", False,
                  repr(jobs.labels()))
        else:
            at = [t for t, job in delivered if job.pages == [
                p - 1 for p in yields[0]]][0]
            after = [(kind, t) for kind, _b, _q, t in jobs.seen if t > at]
            check("row 4.26 the next job after the yield is an index chunk",
                  after and after[0][0] == "index", repr(jobs.labels()))
            check("row 4.26 within 50 ms of the yield's delivery",
                  after and after[0][1] - at < 0.05,
                  "%r s" % (after[0][1] - at if after else None))


@row(28)
def _():
    # 4.28 (Z6) the header-picture pages, a recompile at p. 10 (the real
    # backend answers in order): p. 10's records land before the rest
    # job's D -- in the screen job of its own. Revert: one job for the
    # chunk -> p. 10 only with the rest's D.
    doc = header_doc("header 4.28.pdf")
    with scanning() as calls:
        path, view, viewer = opened("recompile at 10.pdf", doc)
        settled(viewer)
        scroll_to(viewer, view, 9)
        settled(viewer)
        landed = []
        real = viewer._book_scan

        def noted(job, payload, error, *version_after):
            said = real(job, payload, error, *version_after)
            landed.append((list(job[1].pages), 9 in viewer.pictures))
            return said
        viewer._book_scan = noted
        gen = viewer.doc_gen
        touch(path)
        reloaded(viewer, gen)
        settled(viewer)
        rest = [k for k, (pages, _has) in enumerate(landed) if len(pages) > 4]
        has_10 = [k for k, (_pages, has) in enumerate(landed) if has]
        check("row 4.28 p. 10's records before the rest job's D",
              rest and has_10 and has_10[0] < rest[0], repr(landed))


@row(19)
def _():
    # 4.19 (design v4.1 10.3, Y5, Z8; after the declined-reload rule
    # landed): the scan follows the rule's state, one park only.
    #   * the file renamed away (`gone`): no scan job; renamed back (the
    #     claim again) -> `claimed` -> scanned;
    #   * a `cp -p` of the same bytes over it (a new inode, the same
    #     mtime_ns and size): `claimed`, so scanned with no park, its
    #     records carrying the version;
    #   * `paused` (a reader saw the file move): no scan job until poll's
    #     next decide clears it.
    # Revert: a second park on the four-field identity -> the cp -p case
    # parked until PdfPane: Reload.
    with scanning() as calls:
        path, view, viewer = opened("renamed away.pdf")
        settled(viewer)
        away = path + ".away"
        os.rename(path, away)
        poll_tick(viewer)
        asked = len(calls.jobs)
        with viewer.text_cond:
            viewer.pictures.pop(0, None)
        for _ in range(6):
            poll_tick(viewer)
            time.sleep(0.05)
        check("row 4.19 gone: no scan job",
              viewer.disk[0] == V.declined.GONE and len(calls.jobs) == asked
              and 0 not in viewer.pictures,
              repr((viewer.disk[0], calls.jobs[asked:])))
        os.rename(away, path)
        poll_tick(viewer)
        check("row 4.19 back: claimed and scanned",
              viewer.disk[0] == V.declined.CLAIMED and scanned(viewer, 0)
              and isinstance(viewer.pictures[0], pictures.Scanned),
              repr((viewer.disk[0], viewer.pictures.get(0))))
        settled(viewer)
        # cp -p: the same bytes, a new inode, the same mtime_ns and size
        copy = path + ".copy"
        shutil.copy2(path, copy)
        before = os.stat(path)
        os.replace(copy, path)
        after = os.stat(path)
        check("row 4.19 cp -p: a new inode, the same (mtime_ns, size)",
              after.st_ino != before.st_ino
              and V.file_state(path) == viewer.claim,
              repr((before.st_ino, after.st_ino, V.file_state(path),
                    viewer.claim)))
        with viewer.text_cond:
            viewer.pictures.pop(0, None)
        poll_tick(viewer)
        state = viewer.pictures.get(0) if scanned(viewer, 0, 20) else None
        check("row 4.19 cp -p: claimed, scanned with no park, the version "
              "on its records", isinstance(state, pictures.Scanned)
              and state.version == viewer.version
              and viewer.disk[0] == V.declined.CLAIMED,
              repr((viewer.disk[0], state,
                    getattr(state, "version", None), viewer.version)))
        settled(viewer)
        # paused: no job until the next decide
        viewer._pause()
        asked = len(calls.jobs)
        with viewer.text_cond:
            viewer.pictures.pop(0, None)
        viewer.sync_wanted()
        run_for(300)
        time.sleep(0.3)
        run_for(100)
        check("row 4.19 paused: no scan job",
              len(calls.jobs) == asked and 0 not in viewer.pictures,
              repr(calls.jobs[asked:]))
        poll_tick(viewer)
        check("row 4.19 the next decide clears it: scanned",
              not viewer.paused and scanned(viewer, 0, 20),
              repr((viewer.paused, viewer.pictures.get(0))))


@row(21)
def _():
    # 4.21 (after the declined-reload rule landed): a build writing the
    # tab's file -- a new mtime, no %%EOF yet -- is the rule's `writing`
    # state: no scan process, nothing booked, no FAILED page, no line; once
    # complete, poll's decide reloads, and the pages are scanned. Revert:
    # the scan gated on its own stat, not the rule's state -> a scan
    # process on the half-written file.
    said = []
    with scanning() as calls:
        path, view, viewer = opened("being written.pdf")
        settled(viewer)
        real_said = viewer._scan_said
        viewer._scan_said = lambda page, reason: (
            said.append((page, reason)), real_said(page, reason))
        with open(path, "rb") as fh:
            whole = fh.read()
        gen = viewer.doc_gen
        with open(path, "wb") as fh:            # the writer's first pass
            fh.write(whole[:len(whole) // 2])
        touch(path)
        poll_tick(viewer)
        asked = len(calls.jobs)
        with viewer.text_cond:
            viewer.pictures.pop(0, None)
            viewer.pictures.pop(1, None)
        for _ in range(10):
            poll_tick(viewer)
            time.sleep(0.05)
        check("row 4.21 writing: no scan job",
              viewer.disk[0] == V.declined.WRITING
              and len(calls.jobs) == asked and viewer.doc_gen == gen
              and not viewer._scan_claimed(),
              repr((viewer.disk[0], calls.jobs[asked:],
                    viewer.doc_gen - gen)))
        check("row 4.21 and nothing booked",
              0 not in viewer.pictures and 1 not in viewer.pictures,
              repr((viewer.pictures.get(0), viewer.pictures.get(1))))
        with open(path, "wb") as fh:            # the build ends
            fh.write(whole)
        touch(path, 20)
        check("row 4.21 complete: claimed, reloaded", reloaded(viewer, gen))
        check("row 4.21 and scanned", scanned(viewer, 0)
              and isinstance(viewer.pictures[0], pictures.Scanned),
              repr(viewer.pictures.get(0)))
        settled(viewer)
        check("row 4.21 no FAILED page and no line",
              not said and not any(isinstance(state, pictures.Failed)
                                   for state in viewer.pictures.values()),
              repr(said[:3]))


@row(31)
def _():
    # 4.31 (design v4.1 10.12, J10 arm iii): an index chunk's delivery with
    # a slow tail -- 300 ms after it queued the next chunk -- and the chunk
    # on screen just landed: its screen job starts before the next index
    # chunk, 20 runs of 20; and no index chunk is ever taken while a
    # delivery is owed. Revert: the index taken while a delivery is owed ->
    # the next index chunk first (J10: 27 of 27 with a slow tail).
    big = pages_of(PICTURES, 165, "slow tail.pdf")
    with scanning():
        path, view, viewer = opened("slow tail 4.31.pdf", big)
        settled(viewer, 60)
        real = viewer._deliver_index

        def slow_tail(lo, hi, pages, error):
            real(lo, hi, pages, error)
            time.sleep(0.3)
        viewer._deliver_index = slow_tail
        owed_at_index = []
        take = viewer._next_text_job

        def noted():
            owed = viewer._deliveries_owed
            job = take()
            if job is not None and job[0] == "index" and owed:
                owed_at_index.append((job[1], owed))
            return job
        viewer._next_text_job = noted
        wrong = []
        for run in range(20):
            jobs = Jobs(viewer)
            gen = viewer.doc_gen
            touch(path, 10 + run)
            reloaded(viewer, gen)
            settled(viewer, 60)
            order = jobs.labels()
            index_at = [k for k, kind in enumerate(order) if kind == "index"]
            screen_at = [k for k, kind in enumerate(order)
                         if kind.startswith("screen")]
            if not (len(index_at) >= 2 and screen_at
                    and index_at[0] < screen_at[0] < index_at[1]):
                wrong.append((run, order))
            viewer._next_text_job = noted       # Jobs wrapped it again
        check("row 4.31 the screen job before the next index chunk, 20 of 20",
              not wrong, repr(wrong[:2]))
        check("row 4.31 no index chunk taken while a delivery is owed",
              not owed_at_index, repr(owed_at_index[:5]))


@row(32)
def _():
    # 4.32 (design v4.1 10.12, R32): a crowded page, then a reload of the
    # same bytes: the page is scanned again in the new doc_gen, FAILED as
    # crowded again, and its console line said once in that doc_gen. A pin:
    # _scan_said's docstring said it would not rescan; the code is right.
    import picture_stand_ins as S
    crowded = S.placements(folder())
    said = {}
    with scanning() as calls:
        path, view, viewer = opened("crowded 4.32.pdf", crowded)
        real = viewer._scan_said

        def counted(page, reason):
            key = (viewer.doc_gen, page, reason)
            said[key] = said.get(key, 0) + 1
            real(page, reason)
        viewer._scan_said = counted
        scanned(viewer, 0, 60)
        settled(viewer, 60)
        first = viewer.pictures.get(0)
        check("row 4.32 the page is crowded",
              isinstance(first, pictures.Failed) and first.reason == "crowded",
              repr(first))
        asked, gen = calls.asked(1), viewer.doc_gen
        viewer.reload()
        check("row 4.32 a reload of the same bytes",
              wait_for(lambda: viewer.doc_gen > gen
                       and viewer.disk[0] == V.declined.CLAIMED, 30))
        scanned(viewer, 0, 60)
        settled(viewer, 60)
        again = viewer.pictures.get(0)
        check("row 4.32 scanned again in the new doc_gen, crowded again",
              calls.asked(1) > asked and isinstance(again, pictures.Failed)
              and again.reason == "crowded", repr((calls.jobs, again)))
        lines = {k: n for k, n in said.items() if k[1] == 0}
        check("row 4.32 its line said once in each doc_gen",
              lines and all(n == 1 for n in lines.values())
              and any(k[0] > gen for k in lines), repr(lines))


@contextlib.contextmanager
def route_is(answer):
    """The harness's clipboard route set to `answer` for one row, the
    predicate's cache emptied before and after (design v4.1 10.14)."""
    sublime.ROUTE[0] = answer
    del V._ROUTE[:]
    try:
        yield
    finally:
        sublime.ROUTE[0] = sublime.FakeRoute()
        del V._ROUTE[:]


def read_pictures_counted(viewer, count):
    real = viewer._read_pictures

    def counted(*args, **kwargs):
        count.append(args)
        return real(*args, **kwargs)
    viewer._read_pictures = counted


def opened_ready(viewer):
    return (viewer.links_state, viewer.annots_state, viewer.outline_state,
            viewer.index_state)


READY = ("ready", "ready", "ready", "complete")


@row(512)
def _():
    # 5.12 (design v4.1 10.14, review 2's F3): route() None -- the harness's
    # switch, a fake, never a real clipboard -- on pictures.pdf and on
    # pgfmanual: an open, a scroll through 20 pages a turn at a time, then
    # a recompile: 0 scan jobs, no scan mutool; links, annotations, the
    # outline and the index complete as with the route present. Revert:
    # the offer gated on supports_pictures alone (F3) -> scan jobs.
    pgf = "/usr/share/texlive/texmf-dist/doc/generic/pgf/pgfmanual.pdf"
    documents = [("route none.pdf", PICTURES)]
    if os.path.exists(pgf):
        documents.append(("route none pgfmanual.pdf", pgf))
    else:
        print("row 5.12: no pgfmanual here; pictures.pdf only")
    for name, source in documents:
        jobs = []
        with route_is(None), scanning() as calls:
            path, view, viewer = opened(name, source)
            read_pictures_counted(viewer, jobs)
            settled(viewer, 180)
            check("row 5.12 (%s) the open's reads complete" % name,
                  wait_for(lambda: opened_ready(viewer) == READY, 180),
                  repr(opened_ready(viewer)))
            for step in range(1, 21):
                scroll_to(viewer, view, step)
            settled(viewer, 180)
            gen = viewer.doc_gen
            touch(path)
            check("row 5.12 (%s) a recompile reloads" % name,
                  reloaded(viewer, gen, 120))
            check("row 5.12 (%s) and its reads complete again" % name,
                  wait_for(lambda: opened_ready(viewer) == READY, 180),
                  repr(opened_ready(viewer)))
            settled(viewer, 180)
            check("row 5.12 (%s) 0 scan jobs" % name,
                  not calls.jobs and not jobs and not viewer.pictures,
                  repr((calls.jobs[:3], len(jobs), len(viewer.pictures))))


@row(513)
def _():
    # 5.13 (design v4.1 10.14, G1, class 1 by consequence): route() raises
    # on its first call (OSError, then AttributeError), on an open of
    # pictures.pdf with a pending mark carried in: the open completes --
    # links, annotations and outline ready, the index complete,
    # _load_pending ran (the mark back) -- with 0 scan jobs; poll ticks for
    # 2 s with no "poll failed"; route() called once (cached). Reverts: the
    # predicate not total -> the open's reads absent, no mark, a "poll
    # failed" line every tick; not cached -> route() called every tick.
    import io
    item = {"op": "add", "text": None, "page": 0, "kind": "Highlight",
            "rects": [[72.0, 72.0, 200.0, 90.0]], "contents": "",
            "colour": [1.0, 0.9, 0.0], "serial": "a-carried-mark"}
    for error in (OSError("route(): the probe's raise"),
                  AttributeError("route(): no such function")):
        asked = []

        def raising(error=error):
            asked.append(1)
            raise error
        real_new_file = WIN.new_file

        def carried(flags=0):
            view = real_new_file(flags)
            view.settings().set("pdf_pane_pending", [dict(item)])
            return view
        WIN.new_file = carried
        try:
            with route_is(raising), scanning() as calls:
                path, view, viewer = opened("route raises %s.pdf"
                                            % type(error).__name__)
                WIN.new_file = real_new_file
                tag = "row 5.13 (%s)" % type(error).__name__
                check(tag + " the open's reads complete",
                      wait_for(lambda: opened_ready(viewer) == READY, 60),
                      repr(opened_ready(viewer)))
                check(tag + " the carried mark is back (its dot)",
                      len(viewer.pending) == 1 and view.is_dirty(),
                      repr((viewer.pending, view.is_dirty())))
                said = io.StringIO()
                with contextlib.redirect_stdout(said):
                    for _ in range(20):
                        viewer.last_stat = 0.0
                        V._tick()
                        run_for(100)
                        time.sleep(0.1)
                check(tag + " 2 s of ticks, no \"poll failed\"",
                      "poll failed" not in said.getvalue(),
                      said.getvalue()[:300])
                check(tag + " 0 scan jobs", not calls.jobs, repr(calls.jobs))
                check(tag + " route() called once (cached)", len(asked) == 1,
                      "%d calls" % len(asked))
        finally:
            WIN.new_file = real_new_file


@row(34)
def _():
    # Review 2's scenario F (its F1): reload_on_change false, the file
    # rewritten by another program after a scan. The rule's tick declares
    # the tab `changed` (the declined state): no scan job is offered there,
    # so no scan process runs on the new file and nothing of it is booked
    # (10.3). After PdfPane: Reload the pages are scanned from the file as
    # it is. Revert: the scan not gated on the rule's state -> a scan
    # process on the file the tab does not show.
    SETTINGS.set("reload_on_change", False)
    try:
        with scanning() as calls:
            path, view, viewer = opened("rewritten behind.pdf")
            settled(viewer)
            claim = viewer.version
            with open(path, "ab") as fh:        # another program appends
                fh.write(b"\n% rewritten\n" + b"x" * 1000)
            touch(path)
            asked = len(calls.jobs)
            with viewer.text_cond:
                viewer.pictures.pop(0, None)
                viewer.pictures.pop(1, None)
            for _ in range(10):
                poll_tick(viewer)
                time.sleep(0.05)
            run_for(200)
            kept = [(page, state.version) for page, state
                    in viewer.pictures.items()
                    if getattr(state, "version", claim) != claim]
            check("row 4.34 nothing booked from a file the tab does not show",
                  not kept and 0 not in viewer.pictures,
                  repr((kept[:3], viewer.pictures.get(0))))
            check("row 4.34 and no scan process ran on it",
                  len(calls.jobs) == asked, repr(calls.jobs[asked:]))
            gen = viewer.doc_gen
            viewer.reload()
            check("row 4.34 after a Reload: scanned from the file as it is",
                  wait_for(lambda: viewer.doc_gen > gen and isinstance(
                      viewer.pictures.get(0), pictures.Scanned), 30)
                  and viewer.pictures[0].version == viewer.version
                  and viewer.version[1] == V.file_state(path),
                  repr(viewer.pictures.get(0)))
    finally:
        SETTINGS.set("reload_on_change", True)


@row(35)
def _():
    # Review 2's scenario G (its F2): the text worker dies inside a scan
    # job (a BaseException out of pictures(), once). The next text request
    # restarts the worker, and the scan goes on: the dead job's pages go
    # back. Revert: the restart leaves the job "running" -> nothing is
    # scanned again in the doc_gen.
    died = []

    def dies_once(pdf, pages, **kwargs):
        if not died:
            died.append(pages)
            raise SystemExit("the text worker dies in a scan job")
        return records_of(pdf, pages, **kwargs)
    with scanning(dies_once) as calls:
        path, view, viewer = opened("worker dies.pdf")
        check("row 4.35 the worker died in a scan job",
              wait_for(lambda: died and not viewer.text_worker.is_alive(), 30),
              repr(died))
        page = died[0][0] - 1 if died else 0
        viewer.start_search("Body")         # _ensure_text_worker restarts it
        check("row 4.35 the worker is back",
              wait_for(lambda: viewer.text_worker.is_alive(), 10))
        check("row 4.35 and the dead job's pages are scanned",
              wait_for(lambda: isinstance(viewer.pictures.get(page),
                                          pictures.Scanned), 30),
              repr((viewer._scan.running, viewer.pictures.get(page))))


# ------------------------------------------------ 4.36: the scan at the edge

class Held:
    """Review 3's: the first job is held -- a real `sleep` through the
    job's runner, so a kill reaches it as it reaches mutool -- until `go`;
    then the real records of the file as it is then."""

    def __init__(self):
        self.started = threading.Event()
        self.go = threading.Event()
        self.held = []
        self.outcome = []

    def __call__(self, pdf, pages, runner=None, **kwargs):
        if not self.held:
            self.held.append(list(pages))
            self.started.set()
            while not self.go.is_set():
                try:
                    runner.run(["sleep", "0.05"])
                except R.PrintCancelled:
                    self.outcome.append("cancelled")
                    return pictures.Stopped(pictures.Stopped.CANCEL,
                                            "cancelled")
            found = REAL.pictures(pdf, pages, runner=runner, **kwargs)
            self.outcome.append(found)
            return found
        return REAL.pictures(pdf, pages, runner=runner, **kwargs)


def hook_said(viewer):
    said = []
    real = viewer._scan_said
    viewer._scan_said = lambda page, reason: (said.append((page, reason)),
                                              real(page, reason))
    return said


def failed_pages(viewer):
    return [p for p, s in viewer.pictures.items()
            if isinstance(s, pictures.Failed)]


def all_scanned_under(viewer, pages, seconds=30):
    """Every page in `pages` holds a Scanned record of the current version
    (poll's ticks meanwhile)."""
    deadline = time.time() + seconds
    while time.time() < deadline:
        poll_tick(viewer)
        if all(isinstance(viewer.pictures.get(p), pictures.Scanned)
               and viewer.pictures[p].version == viewer.version
               for p in pages):
            return True
    return False


def wait_running_not(viewer, pages, seconds=20):
    return wait_for(lambda: viewer._scan.running is None
                    or not set(pages) & set(viewer._scan.running.pages),
                    seconds)


@contextlib.contextmanager
def held_scan(name, reload_on_change=True):
    """A tab whose first scan job is held (Held), and that job's pages;
    `go` set on the way out, whatever the arm did."""
    held = Held()
    SETTINGS.set("reload_on_change", reload_on_change)
    try:
        with scanning(held) as calls:
            path, view, viewer = opened(name)
            said = hook_said(viewer)
            started = wait_for(held.started.is_set, 30)
            pages = [p - 1 for p in held.held[0]] if held.held else []
            yield held, calls, path, view, viewer, said, started, pages
    finally:
        held.go.set()
        SETTINGS.set("reload_on_change", True)


def killed_at_edge(label, held, viewer, said, pages):
    """The edge's checks: the held job cancelled BEFORE `go` (within 2 s);
    then its pages back unscanned -- not FAILED, nothing said, none kept."""
    wait_for(lambda: held.outcome, 2)
    cancelled = held.outcome[:1] == ["cancelled"] and not held.go.is_set()
    held.go.set()
    wait_for(lambda: held.outcome, 20)
    wait_running_not(viewer, pages)
    run_for(200)
    check("row 4.36 %s: the held job cancelled at the edge, before go"
          % label, cancelled, repr(held.outcome[:1]))
    check("row 4.36 %s: its pages back unscanned -- none kept, none FAILED, "
          "nothing said" % label,
          not any(p in viewer.pictures for p in pages)
          and not failed_pages(viewer) and not said,
          repr(([viewer.pictures.get(p) for p in pages][:3], said[:2])))


# (h)'s recording: every _reads_closed of the row, with whether the calling
# thread held the Viewer's `cond` (the order is text_cond -> cond) and
# text_cond, and on which thread.
CLOSED_CALLS = []


@row(36)
def _():
    # 4.36 (batch1 S-1; review3 F2, his "yes" 2026-11-17): on the edge out
    # of reads-open -- _enter's and _pause's -- the running scan job is
    # killed; only the scan. Reverts in the build report.
    real_closed = V.Viewer._reads_closed

    def recorded(self):
        CLOSED_CALLS.append((threading.current_thread().name,
                             self.cond._is_owned(),
                             self.text_cond._is_owned()))
        return real_closed(self)
    V.Viewer._reads_closed = recorded
    try:
        _row_36()
    finally:
        V.Viewer._reads_closed = real_closed


def _row_36():
    # (a) a build starts writing (no %%EOF): `writing`; then (f) it ends.
    with held_scan("e36 a writing.pdf") as (held, calls, path, view, viewer,
                                            said, started, pages):
        check("row 4.36 (a) a scan job is held", started and pages)
        gen0 = viewer.doc_gen
        with open(path, "rb") as fh:
            whole = fh.read()
        with open(path, "wb") as fh:
            fh.write(whole[:len(whole) // 2])
        touch(path)
        poll_tick(viewer)
        check("row 4.36 (a) writing", viewer.disk[0] == V.declined.WRITING,
              repr(viewer.disk))
        killed_at_edge("(a)", held, viewer, said, pages)
        # (f) the build completes: reloaded, claimed, and the released
        # pages scanned under the new version, none FAILED, nothing said.
        with open(path, "wb") as fh:
            fh.write(whole)
        touch(path, 20)
        check("row 4.36 (f) the build complete: reloaded",
              reloaded(viewer, gen0))
        check("row 4.36 (f) the released pages scanned under the new "
              "version, none FAILED, nothing said",
              all_scanned_under(viewer, pages, 40)
              and not failed_pages(viewer) and not said,
              repr(([viewer.pictures.get(p) for p in pages][:3], said[:2])))
        viewer.close()
    # (b) reload_on_change off, the file replaced: `changed`.
    with held_scan("e36 b changed.pdf", reload_on_change=False) as (
            held, calls, path, view, viewer, said, started, pages):
        check("row 4.36 (b) a scan job is held", started and pages)
        replace_file(path, PLAIN)
        poll_tick(viewer)
        check("row 4.36 (b) changed", viewer.disk[0] == V.declined.CHANGED,
              repr(viewer.disk))
        killed_at_edge("(b)", held, viewer, said, pages)
        viewer.close()
    # (c) a reader saw the file move under the same claim_gen: _pause (as
    # a render's delivery does, `dropped == "moved"`), no tick yet.
    with held_scan("e36 c paused.pdf") as (held, calls, path, view, viewer,
                                           said, started, pages):
        check("row 4.36 (c) a scan job is held", started and pages)
        touch(path)
        viewer._pause()
        check("row 4.36 (c) paused, still claimed",
              viewer.paused and viewer.disk[0] == V.declined.CLAIMED,
              repr((viewer.paused, viewer.disk)))
        killed_at_edge("(c)", held, viewer, said, pages)
        viewer.close()
    # (d) the file deleted: `gone`.
    with held_scan("e36 d gone.pdf") as (held, calls, path, view, viewer,
                                         said, started, pages):
        check("row 4.36 (d) a scan job is held", started and pages)
        os.remove(path)
        poll_tick(viewer)
        check("row 4.36 (d) gone", viewer.disk[0] == V.declined.GONE,
              repr(viewer.disk))
        killed_at_edge("(d)", held, viewer, said, pages)
        viewer.close()
    # (e) our own save mid-scan (claimed -> claimed): no edge, no kill.
    with held_scan("e36 e own save.pdf") as (held, calls, path, view, viewer,
                                             said, started, pages):
        check("row 4.36 (e) a scan job is held", started and pages)
        v0 = viewer.version
        before = annots(path)
        safety = threading.Timer(15, held.go.set)
        safety.start()
        mark(viewer)
        ctrl_s(view)
        run_for(500)
        saved = annots(path) == before + 1 and viewer.version[0] > v0[0]
        check("row 4.36 (e) our save landed while the job was held, reads "
              "open, the job NOT cancelled",
              saved and not held.go.is_set() and not held.outcome
              and viewer.reads_open and not viewer.paused
              and viewer.disk[0] == V.declined.CLAIMED,
              repr((saved, held.go.is_set(), held.outcome[:1],
                    viewer.reads_open, viewer.disk)))
        held.go.set()
        safety.cancel()
        wait_for(lambda: held.outcome, 20)
        check("row 4.36 (e) ... it ran to its answer",
              held.outcome[:1] != ["cancelled"] and bool(held.outcome),
              repr(type(held.outcome[0]).__name__ if held.outcome else None))
        viewer.close()
    # (g) an index chunk in flight at the edge runs to its end: its read
    # done, its answer held, then returned; the edge touches nothing of the
    # text's (doc_gen, the index state).
    index = {"read": threading.Event(), "go": threading.Event(), "out": []}

    def held_index(pdf, pages, fmt, **kwargs):
        if fmt != "json" or index["read"].is_set():
            return REAL.stext(pdf, pages, fmt, **kwargs)
        out = REAL.stext(pdf, pages, fmt, **kwargs)
        index["read"].set()
        index["go"].wait(20)
        index["out"].append(out)
        return out
    BACKEND.stext = held_index
    try:
        with scanning():
            path, view, viewer = opened("e36 g index.pdf")
            check("row 4.36 (g) an index chunk read and held",
                  wait_for(index["read"].is_set, 30))
            gen0, state0 = viewer.doc_gen, viewer.index_state
            with open(path, "rb") as fh:
                whole = fh.read()
            with open(path, "wb") as fh:
                fh.write(whole[:len(whole) // 2])
            touch(path)
            poll_tick(viewer)
            check("row 4.36 (g) writing; the chunk still in flight, the "
                  "text untouched",
                  viewer.disk[0] == V.declined.WRITING and not index["out"]
                  and viewer.doc_gen == gen0
                  and viewer.index_state == state0 == "building",
                  repr((viewer.disk[0], index["out"][:1], viewer.doc_gen,
                        gen0, viewer.index_state, state0)))
            index["go"].set()
            wait_for(lambda: index["out"], 10)
            run_for(300)
            check("row 4.36 (g) the chunk ran to its end (its answer "
                  "returned), doc_gen unchanged",
                  bool(index["out"]) and isinstance(index["out"][0], str)
                  and index["out"][0] and viewer.doc_gen == gen0,
                  repr((bool(index["out"]), viewer.doc_gen, gen0)))
            viewer.close()
    finally:
        index["go"].set()
        del BACKEND.stext
    # (h) the job ends on a moved file before any tick: _book_scan's own
    # _pause closes reads on the text thread with text_cond held (an RLock:
    # no deadlock; its runner already gone, so a no-op). No other reader may
    # see the move first (review round 2: under load a render's deliver on
    # the main thread saw the new file and closed reads before the job
    # booked): the renders in flight landed, no new one starts for the arm,
    # the index complete -- then the move.
    with held_scan("e36 h book.pdf") as (held, calls, path, view, viewer,
                                         said, started, pages):
        check("row 4.36 (h) a scan job is held", started and pages)
        viewer._next_batch = lambda: []     # no render starts for the arm
        quiet = wait_for(lambda: not viewer.inflight
                         and viewer.index_state == "complete", 30)
        run_for(200)                        # their deliveries land
        check("row 4.36 (h) quiet before the move: no render in flight, the "
              "index complete, reads open",
              quiet and not viewer.inflight and viewer.reads_open,
              repr((sorted(viewer.inflight), viewer.index_state,
                    viewer.reads_open)))
        n = len(CLOSED_CALLS)
        replace_file(path, PLAIN)
        held.go.set()
        wait_for(lambda: held.outcome, 20)
        check("row 4.36 (h) the job's own booking paused reads (no tick)",
              wait_for(lambda: viewer.paused, 10)
              and viewer.disk[0] == V.declined.CLAIMED,
              repr((viewer.paused, viewer.disk)))
        booked = [c for c in CLOSED_CALLS[n:] if c[2]]
        check("row 4.36 (h) ... through _reads_closed with text_cond held "
              "(re-entered)", bool(booked), repr(CLOSED_CALLS[n:]))
        free = viewer.text_cond.acquire(timeout=5)
        if free:
            viewer.text_cond.release()
        check("row 4.36 (h) no deadlock: text_cond free again, the text "
              "worker alive", free and viewer.text_worker.is_alive())
        del viewer._next_batch              # renders as before
        viewer.close()
    check("row 4.36 (h) no caller of _reads_closed held self.cond "
          "(text_cond -> cond)",
          len(CLOSED_CALLS) >= 5 and not any(c[1] for c in CLOSED_CALLS),
          repr(CLOSED_CALLS))


# ------------------------------------------------------------------------ run

wanted = [int(a) for a in sys.argv[1:] if a.isdigit()]
for number in sorted(ROWS):
    if wanted and number not in wanted:
        continue
    fn, runs = ROWS[number]
    reset()
    try:
        fn()
    except Exception as e:
        traceback.print_exc()
        check("row %s ran to its end" % (
            "5.%d" % (number - 500) if number > 500 else "4.%d" % number),
            False, repr(e))
    for viewer in list(V.VIEWERS.values()):
        viewer.close()
print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)

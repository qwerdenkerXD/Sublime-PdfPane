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

ROW is 1-16, for rows 4.1-4.16 (4.16 added by the build, see its row).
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
    with what was queued and whether the index was building then."""

    def __init__(self, viewer):
        self.viewer = viewer
        self.seen = []
        real = viewer._next_text_job

        def noted():
            queued = bool(viewer._xml_solo or viewer._xml_urgent
                          or viewer._links_want or viewer._annots_want
                          or viewer._outline_want
                          or viewer._index_want is not None
                          or viewer._xml_want)
            busy = viewer._index_busy
            job = real()
            if job is not None:
                self.seen.append((job[0], busy, queued, time.monotonic()))
            return job
        viewer._next_text_job = noted

    def kinds(self):
        return [kind for kind, _busy, _queued, _at in self.seen]


def settled(viewer, seconds=30):
    """Until the text worker has nothing in flight or wanted for the scan."""
    def idle():
        with viewer.text_cond:
            return not viewer._scan_inflight and not viewer._scan_solo \
                and not viewer._scan_pages() and viewer._index_want is None \
                and viewer.index_state != "building"
    return wait_for(idle, seconds)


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
            wait_for(lambda: not viewer._scan_inflight.intersection(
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
    # 4.7 a page the render could not draw is not scanned.
    with scanning() as calls:
        path, view, viewer = opened("a render failure.pdf")
        settled(viewer)
        with viewer.cond:
            viewer.failed.add(1)
        viewer.pictures.pop(1, None)
        poll_tick(viewer)
        settled(viewer)
        check("row 4.7 page 2 failed to render: not scanned",
              1 not in viewer.pictures, repr(viewer.pictures.get(1)))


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
    # 4.9 a scan job is never taken while the index builds, nor while any
    # other text job is queued: at the open, and over a recompile (with a
    # search on, so the index is built again).
    with scanning() as calls:
        path, view, viewer = opened("a recompile.pdf")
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
        wrong = [(kind, busy, queued) for kind, busy, queued, _at in jobs.seen
                 if kind == "pictures" and (busy or queued)]
        check("row 4.9 the index was built and the pages scanned",
              "index" in jobs.kinds() and "pictures" in jobs.kinds(),
              repr(jobs.kinds()))
        check("row 4.9 no scan job with the index building or a job queued",
              not wrong, repr(wrong))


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
            runner = viewer._scan_runner
            procs = list(runner.procs) if runner is not None \
                and page in viewer._scan_inflight else []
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
    # 4.14 reload_on_change false, the file replaced during a job: the
    # delivery's same_file drops it, its pages go back and are scanned
    # again -- from the file as it is now.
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
            replace_file(path, PLAIN)
            gate.set()
            page = first[0][0] - 1
            deadline = time.time() + 20
            while time.time() < deadline and not (
                    isinstance(viewer.pictures.get(page), pictures.Scanned)):
                poll_tick(viewer)
            state = viewer.pictures.get(page)
            check("row 4.14 its pages released and scanned again",
                  calls.asked(page + 1) >= 2 and isinstance(
                      state, pictures.Scanned), repr(calls.jobs))
            check("row 4.14 from the file as it is now",
                  isinstance(state, pictures.Scanned)
                  and not state.placements and R.savenet.same_file(
                      state.identity, os.stat(path)), repr(state))
    finally:
        SETTINGS.set("reload_on_change", True)


@row(15)
def _():
    # 4.15 a job of eight pages that stops on page 5, every time: eight
    # one-page jobs, seven pages scanned, page 5 failed, none batched again.
    def stops_on_5(pdf, pages, **kwargs):
        if 5 in pages:
            return pictures.Stopped(pictures.Stopped.CRASH,
                                    "killed by signal 11")
        return records_of(pdf, pages, **kwargs)
    SETTINGS.set("prefetch_pages", 8)
    try:
        with scanning(stops_on_5) as calls:
            path, view, viewer = opened("stops on 5.pdf")
            settled(viewer, 40)
            batch = [job for job in calls.jobs if 5 in job]
            first = batch[0] if batch else []
            check("row 4.15 the first job held eight pages, page 5 among them",
                  len(first) == 8, repr(calls.jobs))
            after = calls.jobs[calls.jobs.index(first) + 1:] if first else []
            singles = [job for job in after if set(job) & set(first)]
            check("row 4.15 then each of them alone, once",
                  sorted(singles) == sorted([p] for p in first),
                  repr(calls.jobs))
            states = [viewer.pictures.get(p - 1) for p in first]
            check("row 4.15 seven scanned, page 5 failed",
                  [type(s).__name__ for s in states].count("Scanned") == 7
                  and isinstance(viewer.pictures.get(4), pictures.Failed),
                  repr(states))
    finally:
        SETTINGS.erase("prefetch_pages")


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
        check("row 4.%d ran to its end" % number, False, repr(e))
    for viewer in list(V.VIEWERS.values()):
        viewer.close()
print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)

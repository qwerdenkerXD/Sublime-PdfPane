"""Where the pictures on a page are: the scan's records, read, and the point
test Copy > Image is gated on (design v4.1 on v4, sections 4.1-4.3).

Pure: no Sublime, so every rule here is tested headless (tests/run.py's
PURE_MODULES). The records are written by renderer.py's _PICTURES_JS, one
file per job, and this module is the only reader of them.

A job's file, in page space (top-left origin, y down, the display list's
space under the identity matrix, which is stext's), its pages one after
the other in the order the job asked for them:

    P <n> <x0> <y0> <x1> <y1>          a page and its bounds, then its lines:
    I <z> <w> <h> <a b c d e f> <alpha> <group alpha> <box>
                                       a raster placement: z is the ordinal
                                       of fillImage calls, its pixel size,
                                       its matrix, whether it can have
                                       alpha without a decode (1/0), the
                                       alpha of the groups around it, and
                                       its box: its parallelogram's, cut to
                                       the page and to every clip's box
    C <z> <k> <rule> <half> <x y ...>  one ring of the k-th clip in force on
                                       image z; rule n (non-zero), e
                                       (even-odd) or s (a stroke: the band
                                       `half` either side of the line)
    L <x y x y x y x y> <box>          a layer (a stencil drawn on an
                                       earlier image, or a masked image
                                       coinciding with one): its corners,
                                       and its box
    E <n> <what was thrown>            in place of a page the script threw on
                                       (`E <n> crowded`: past the placement
                                       guard, T1)
    ...
    Y <n> <why>                        the job yielded before page n: its
                                       slice ran out, or a reopen failed
                                       (design v4.1 10.1); n and the pages
                                       after it are not answered
    D                                  the job is complete

The file is saved once, at the job's end (C33: a save over 9p costs per
file, not per byte). One without its D, an empty one, or one whose pages
are not exactly the job's, in order -- or, before a Y, exactly the job's
pages before n -- answers for none of them: the whole job is unanswered, as
if mutool had stopped before its first page. Any other line (the R line of
the text runs, gone with 10.11, included) makes the file malformed.
"""

import os


# The one file a job writes, in the job's own folder (W5).
JOB_RECORD = "job.rec"


class Clip:
    """One clip in force on a placement: its rings, and how they count."""

    __slots__ = ("rule", "half_width", "rings")

    NONZERO, EVENODD, STROKE = "n", "e", "s"

    def __init__(self, rule, half_width=0.0):
        self.rule = rule
        self.half_width = half_width
        self.rings = []             # each a flat [x, y, x, y, ...]

    def holds(self, x, y):
        if self.rule == Clip.STROKE:
            return any(_near_line(ring, x, y, self.half_width)
                       for ring in self.rings)
        winding = sum(_winding(ring, x, y) for ring in self.rings)
        if self.rule == Clip.EVENODD:
            return winding % 2 != 0
        return winding != 0


class Placement:
    """One image as the page paints it."""

    __slots__ = ("z", "size", "matrix", "alpha_cheap", "group_alpha", "box",
                 "clips")

    def __init__(self, z, size, matrix, alpha_cheap, group_alpha, box):
        self.z = z
        self.size = size            # (width, height) in pixels
        self.matrix = matrix        # (a, b, c, d, e, f): unit square -> page
        self.alpha_cheap = alpha_cheap
        self.group_alpha = group_alpha
        self.box = box              # (x0, y0, x1, y1)
        self.clips = []

    def shows(self, x, y):
        """Is (x, y) a point of this image as the page shows it: in its box,
        in its parallelogram and inside every clip (W9: each clip's winding
        summed over all its rings)?"""
        return (_in_box(self.box, x, y) and _in_unit(self.matrix, x, y)
                and all(clip.holds(x, y) for clip in self.clips))

    def __repr__(self):
        return "Placement(z=%d, %dx%d, box=%r)" % ((self.z,) + self.size
                                                   + (self.box,))


class Layer:
    """A layer over an image (design v4 4.1, C19): Image is hidden at every
    point it covers."""

    __slots__ = ("corners", "box")

    def __init__(self, corners, box):
        self.corners = corners      # flat x, y of its four corners
        self.box = box

    def covers(self, x, y):
        return _in_box(self.box, x, y) and _winding(self.corners, x, y) != 0


class Scanned:
    """A page the scan answered: its placements in z order and its layers.
    `version` is the declined-reload rule's (claim_gen, claim) the job read
    it under (design v4.1 10.3, Z8), set by whoever books the job."""

    __slots__ = ("page", "bounds", "placements", "layers", "version")

    def __init__(self, page, bounds, placements, layers):
        self.page = page            # 1-based, as the record names it
        self.bounds = bounds
        self.placements = tuple(placements)
        self.layers = tuple(layers)
        self.version = None

    def __repr__(self):
        return "Scanned(page %d, %d placement(s), %d layer(s))" % (
            self.page, len(self.placements), len(self.layers))


class Failed:
    """A page the scan could not read, and why: the script's own error, a
    page that stopped mutool, a page that timed out alone. Not retried until
    the document changes (design v4 4.2, W3)."""

    __slots__ = ("reason", "version")

    def __init__(self, reason):
        self.reason = reason
        self.version = None

    def __repr__(self):
        return "Failed(%r)" % self.reason


class Stopped:
    """A job that ended without its D: no page of it is answered. `kind`
    says how (design v4.1 10.1, 10.2): a LAUNCH -- the tool did not start,
    wsl.exe could not start it, no scratch folder -- is the machine's, and
    the job is tried again later; a CRASH (a kill reported as 9 or 15
    included: R15) or a TIMEOUT of a job of several pages is split into
    one-page jobs, and of a one-page job fails that page; a CANCEL puts
    its pages back."""

    __slots__ = ("kind", "reason")

    CRASH, TIMEOUT, LAUNCH, CANCEL = "crash", "timeout", "launch", "cancel"

    def __init__(self, kind, reason):
        self.kind = kind
        self.reason = reason

    @property
    def machine_s(self):
        return self.kind == Stopped.LAUNCH

    def __repr__(self):
        return "Stopped(%s: %r)" % (self.kind, self.reason)


# ------------------------------------------------------------ the records

def parse_job(text, todo):
    """The states the job's file `text` gives the pages `todo`, in order --
    Scanned or Failed each -- or None when it is no answer for the job.

    A job that yielded (`Y n`) answers for the pages before n only, so the
    list is shorter than `todo`: n must be the job's next page, and at
    least one page must come before it -- the script scans its first page
    whatever its clock says, so a yield with none is no answer (row 2.3)."""
    if not text or not text.endswith("\nD\n"):
        return None
    lines = text[:-len("D\n")].split("\n")[:-1]
    states, current, yielded = [], None, False
    try:
        for k, line in enumerate(lines):
            kind = line[:1]
            if kind == "Y":
                if (k != len(lines) - 1 or not states
                        or len(states) == len(todo)
                        or int(line.split(" ", 2)[1]) != todo[len(states)]):
                    return None
                yielded = True
                break
            if kind in ("P", "E"):
                if len(states) == len(todo):
                    return None
                page = todo[len(states)]
                if int(line.split(" ", 2)[1]) != page:
                    return None
                if kind == "E":
                    reason = (line.split(" ", 2) + [""])[2].strip()
                    if reason.startswith("Error: "):
                        reason = reason[len("Error: "):]
                    states.append(Failed(reason or
                                         "the scan stopped on this page"))
                    current = None
                else:
                    fields = line.split()
                    current = _Reading(page, [float(v) for v in fields[2:6]])
                    states.append(current)
            elif current is None:
                return None
            else:
                current.add(line)
        if len(states) != len(todo) and not yielded:
            return None
        return [state.done() if isinstance(state, _Reading) else state
                for state in states]
    except (ValueError, IndexError, KeyError):
        return None


class _Reading:
    """A page's lines as they are read, made a Scanned at the end."""

    def __init__(self, page, bounds):
        self.page = page
        self.bounds = tuple(bounds)
        self.placements = {}
        self.layers = []

    def add(self, line):
        fields = line.split(" ")
        kind = fields[0]
        if kind == "I":
            z = int(fields[1])
            self.placements[z] = Placement(
                z, (int(fields[2]), int(fields[3])),
                tuple(float(v) for v in fields[4:10]),
                fields[10] == "1", float(fields[11]),
                tuple(float(v) for v in fields[12:16]))
        elif kind == "C":
            placement = self.placements[int(fields[1])]
            k = int(fields[2])
            while len(placement.clips) <= k:
                placement.clips.append(None)
            if placement.clips[k] is None:
                placement.clips[k] = Clip(fields[3], float(fields[4]))
            placement.clips[k].rings.append([float(v) for v in fields[5:]])
        elif kind == "L":
            self.layers.append(Layer([float(v) for v in fields[1:9]],
                                     tuple(float(v) for v in fields[9:13])))
        else:
            raise ValueError(line)

    def done(self):
        placements = [self.placements[z] for z in sorted(self.placements)]
        if any(clip is None for p in placements for clip in p.clips):
            raise ValueError("a clip with no ring")
        return Scanned(self.page, self.bounds, placements, self.layers)


def read_job(folder, todo):
    """parse_job of the job's file in `folder`, its own folder (W5)."""
    try:
        with open(os.path.join(folder, JOB_RECORD), encoding="utf-8",
                  errors="replace", newline="") as f:
            text = f.read()
    except OSError:
        return None
    return parse_job(text, todo)


# --------------------------------------------------------- the point test

def picture_at(state, x, y):
    """The placement a press at (x, y) means on a scanned page, or None:
    the topmost image the page shows there, whatever its alpha there (C25,
    the browser's rule) -- unless a layer covers the point (C19). Text in
    front of it does not matter: Image and the text entries do not block
    each other (design v4.1 10.11, his decision of 2026-11-10)."""
    if not isinstance(state, Scanned):
        return None
    if any(layer.covers(x, y) for layer in state.layers):
        return None
    for placement in reversed(state.placements):
        if placement.shows(x, y):
            return placement
    return None


def _in_box(box, x, y):
    return box[0] <= x <= box[2] and box[1] <= y <= box[3]


def _in_unit(m, x, y):
    """Is (x, y) inside the image of the unit square under m?"""
    a, b, c, d, e, f = m
    det = a * d - b * c
    if det == 0:
        return False
    x, y = x - e, y - f
    u = (x * d - y * c) / det
    v = (y * a - x * b) / det
    return 0.0 <= u <= 1.0 and 0.0 <= v <= 1.0


def _winding(ring, x, y):
    """The winding number of the closed ring (flat x, y, ...) about (x, y)."""
    count = len(ring) // 2
    winding = 0
    for i in range(count):
        x0, y0 = ring[2 * i], ring[2 * i + 1]
        j = (i + 1) % count
        x1, y1 = ring[2 * j], ring[2 * j + 1]
        side = (x1 - x0) * (y - y0) - (x - x0) * (y1 - y0)
        if y0 <= y:
            if y1 > y and side > 0:
                winding += 1
        elif y1 <= y and side < 0:
            winding -= 1
    return winding


def _near_line(ring, x, y, half):
    """Is (x, y) within `half` of the polyline (flat x, y, ...)?"""
    points = len(ring) // 2
    if points == 1:
        return (ring[0] - x) ** 2 + (ring[1] - y) ** 2 <= half * half
    for i in range(points - 1):
        x0, y0, x1, y1 = ring[2 * i:2 * i + 4]
        dx, dy = x1 - x0, y1 - y0
        length = dx * dx + dy * dy
        t = 0.0 if not length else max(0.0, min(1.0, (
            (x - x0) * dx + (y - y0) * dy) / length))
        px, py = x0 + t * dx - x, y0 + t * dy - y
        if px * px + py * py <= half * half:
            return True
    return False


# -------------------------------------------------------------- the queue
#
# Which scan job the text worker takes next, and what its end does (design
# v4.1 10.1). Pure, as the rest of this module: the Viewer owns one queue,
# reads and writes it only with its text_cond held, and tells it what
# changed -- the wanted pages, the index's deliveries, the render's failed
# pages. So the take rule is tested headless, and row 4.29 drives the real
# one through the attack's model of a paging reader.

#: How long the pages of a job the machine stopped -- a tool that did not
#: start -- wait before they are asked again (M1, C31).
SCAN_RETRY = 5.0

#: A job's kind, decided when it is taken: ON_SCREEN when its chunk holds a
#: page on screen in some view (a fallback solo: when its own page is on
#: screen), else IDLE. An on-screen job goes ahead of further index chunks
#: and is killed only by an interactive find, a reload and close(); an idle
#: job runs only when nothing else is queued and is killed by anything.
ON_SCREEN, IDLE = "on-screen", "idle"


class Job:
    """One scan job as the queue handed it out: its pages (0-based, in the
    order asked: those on screen first), its kind, its index chunk (None
    for a fallback solo) and whether it is the chunk's screen job."""

    __slots__ = ("pages", "kind", "chunk", "screen")

    def __init__(self, pages, kind, chunk, screen=False):
        self.pages = pages
        self.kind = kind
        self.chunk = chunk
        self.screen = screen

    def __repr__(self):
        return "Job(%s%s, chunk %s, pages %s)" % (
            self.kind, " screen" if self.screen else "", self.chunk,
            [p + 1 for p in self.pages])


class ScanQueue:
    """The scan's state for one document and its take rule (10.1).

    The grain is the index's: a job holds pages of one INDEX_CHUNK range.
    A chunk is wanted when it holds a page of some view's window (the pages
    on screen and the prefetch, `order`). Its eligible pages are those its
    index chunk has delivered -- or every page, once the index failed --
    that the render did not fail, that are not scanned, FAILED or in flight,
    whose retry time has passed, and that are not the fallback's solos.

    * The screen job: the eligible pages on screen, taken first, at most
      once per chunk per index delivery while the index builds, and once
      per chunk for the rest of the doc_gen after it.
    * The rest job: every other eligible page of the chunk -- and after the
      screen job in that interval, all of them -- never split again, its
      pages on screen first at each take, then in page order. All or none
      on screen: one job.
    * A job of a chunk that yielded while the index builds waits for the
      next index delivery, so the index waits at most one screen job and one
      slice per index chunk.
    * The fallback's solos (a job that stopped with no answer) are one page
      each, before their chunk's jobs, each of its own page's kind.
    """

    def __init__(self, chunk):
        self.chunk = chunk
        self.n_pages = 0
        self.order = []                 # the wanted pages, best first
        self.on_screen = frozenset()    # in any view
        self.render_failed = frozenset()
        self.index = "absent"           # the Viewer's index_state
        self.forget()

    def forget(self):
        """A new doc_gen: nothing the old document's scan knew is kept."""
        self.states = {}                # page -> Scanned | Failed
        self.indexed = set()            # pages their index chunk delivered
        self.deliveries = 0             # index chunks delivered
        self.solo = set()               # sticky: one page per job
        self.retry = {}                 # page -> monotonic time
        self.screen_at = {}             # chunk -> interval of its screen job
        self.yield_at = {}              # chunk -> deliveries at its yield
        self.running = None             # the Job taken, not ended yet

    # -- the take ----------------------------------------------------------

    def interval(self):
        """What "once per" counts in for the screen job: each index
        delivery while the index builds, the doc_gen's rest after it."""
        return self.deliveries if self.index == "building" else "done"

    def eligible(self, page, now):
        return ((page in self.indexed or self.index == "failed")
                and page not in self.render_failed
                and page not in self.states
                and (self.running is None or page not in self.running.pages)
                and self.retry.get(page, 0.0) <= now)

    def wanted_chunks(self):
        chunks = []
        for page in self.order:
            chunk = page // self.chunk
            if chunk not in chunks:
                chunks.append(chunk)
        return chunks

    def take(self, now, idle, peek=False):
        """The next job, or None; taken (in flight) unless `peek`.

        `idle`: the text worker has nothing else to do and the index is not
        building (C30), so a job of either kind may be taken. Otherwise
        only an on-screen one, which the worker takes ahead of the next
        index chunk (QC). One job at a time: none while one runs."""
        if self.running is not None:
            return None
        building = self.index == "building"
        for chunk in self.wanted_chunks():
            pages = range(chunk * self.chunk,
                          min(self.n_pages, (chunk + 1) * self.chunk))
            shown = [p for p in pages if p in self.on_screen]
            ordered = shown + [p for p in pages if p not in self.on_screen]
            for page in ordered:
                if page in self.solo and self.eligible(page, now):
                    kind = ON_SCREEN if page in self.on_screen else IDLE
                    if kind == ON_SCREEN or idle:
                        return self._hand(Job([page], kind, None), peek)
            if not (shown or idle):
                continue
            if building and self.yield_at.get(chunk) == self.deliveries:
                continue
            rest = [p for p in ordered
                    if p not in self.solo and self.eligible(p, now)]
            if not rest:
                continue
            kind = ON_SCREEN if shown else IDLE
            screen = [p for p in rest if p in self.on_screen]
            if (screen and len(screen) < len(rest)
                    and self.screen_at.get(chunk) != self.interval()):
                if not peek:
                    self.screen_at[chunk] = self.interval()
                return self._hand(Job(screen, kind, chunk, True), peek)
            return self._hand(Job(rest, kind, chunk), peek)
        return None

    def waiting(self, now, idle=True):
        """Would take() hand out a job now?"""
        return self.take(now, idle, peek=True) is not None

    def _hand(self, job, peek):
        if not peek:
            self.running = job
        return job

    # -- what a job's end does ---------------------------------------------

    def release(self, job):
        """The job is out of flight, whatever it answered (M2). A job of an
        earlier doc_gen releases nothing of this one's (the review's F6)."""
        if self.running is job:
            self.running = None

    def answered(self, job, states):
        """The job's answer, {page: Scanned or Failed}: every page of it,
        or those before its yield. Returns [(page, reason)] for the pages
        that failed by their own E, to be said once."""
        self.release(job)
        failed = []
        for page, state in states.items():
            self.states[page] = state
            if isinstance(state, Failed):
                failed.append((page, state.reason))
        if (len(states) < len(job.pages) and job.chunk is not None
                and self.index == "building"):
            self.yield_at[job.chunk] = self.deliveries
        return failed

    def stopped(self, job, kind, reason, now):
        """A job that left no answer (Stopped's kinds). Returns the pages
        made FAILED, as answered() does."""
        self.release(job)
        if kind == Stopped.CANCEL:
            return []
        if kind == Stopped.LAUNCH:
            for page in job.pages:
                self.retry[page] = now + SCAN_RETRY
            return []
        if len(job.pages) > 1:
            self.solo.update(job.pages)
            return []
        return self.fail(job.pages, reason)

    def fail(self, pages, reason):
        """`pages` FAILED for the doc_gen: the document's own stop (W3), or
        a one-page job's."""
        for page in pages:
            self.states[page] = Failed(reason)
        return [(page, reason) for page in pages]

    def index_delivered(self, pages):
        """An index chunk landed with these pages' line boxes."""
        self.indexed.update(pages)
        self.deliveries += 1

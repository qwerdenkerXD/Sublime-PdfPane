"""The budget holds the prefetch (S1): a window page the budget cannot hold is
not rendered at all.

Seen on the dev rig (S1, 16 live runs on 4215 and 4213, master 12aef6d): the
window is the pages on screen in any view plus prefetch_pages on each side;
evict dropped resident pages farthest first until the charge fit
cache_budget_mb, and _next_batch asked for every window page not cached --
so a window page the budget could not hold was rendered, dropped in the same
delivery and asked again, for as long as the tab was open. pgfmanual at 0:
~0.8 core of mutool, 43 renders of the same 2 pages a minute; verify.pdf 185;
scan500 in a Split View clone at zoom 2.0 at the then-shipped 64 MB: 6 pages
18 times a minute, the UI held 41-82 ms a delivery. Invisible while idle.

The rule (docs/PLAN.md, "The budget holds the prefetch (S1)"): K1 keep --
evict drops resident pages off screen farthest first until the charges fit,
a charge being the bytes a page retains (sys.getsizeof of its URL and its
memo html, the memo built first); K2 ask -- _next_batch renders a window
page only if K1 would keep it were it rendered now, a page never drawn
charged 1 byte; K3 forget -- a page's remembered charge (`charged`) goes
when its raster can differ.

The real Viewer, its worker thread, sync_wanted / _next_batch / deliver /
evict / apply_phantoms / restyle / invalidate; fakes: a backend returning
PNGs sized so the data URL has S1's measured length, counting renders per
page; places with fixed ranges; the harness `sublime`. A poll is
`sync_wanted(); sleep 4 ms; drain()`; a row settles 80 polls and measures
the next 150. "Fits": the bytes every cached page retains, its html as the
push builds it, are within the budget, or only pages on screen are cached.
B19, A1's sweep reduced, runs in a process of its own (it patches
budget_bytes): `python3 budget_probe.py b19`.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && PYTHONDONTWRITEBYTECODE=1 python3 budget_probe.py
"""
import collections
import os
import random
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
from buffer_view import API, BufferView
import PdfPane.core.viewer as V
from PdfPane.core.layout import Layout, dropped_for_budget, nearest_range

MB = 1024 * 1024
URL_PREFIX = len("data:image/png;base64,")
#: The data URL's length at delivery, pgfmanual at fit width (S1's EVICT
#: lines), cycled; scan500 at zoom 2 in half width (S1's clone run); slides.
PGF_URL = [696166, 180774, 365454, 236341]
SCAN_URL = 11738706
SLIDE_URL = 90000
FIT_WIDTH = 800
FAIL = []


def check(label, ok, detail=""):
    print("%-66s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    sys.stdout.flush()
    if not ok:
        FAIL.append(label)


def pgf(page, width):
    return PGF_URL[page % 4] * width // FIT_WIDTH


def scan(page, width):
    return SCAN_URL * width // FIT_WIDTH


def slides(page, width):
    return SLIDE_URL


class PageBox:
    def __init__(self):
        self.w_pt, self.h_pt = 595.0, 842.0


class SizedBackend:
    """Returns a PNG for each page sized so its data URL is
    `url_bytes(page, width)` long, and counts the renders of each page."""
    name = "mupdf"
    supports_invert = supports_tint = supports_links = supports_stext = True
    supports_pictures = False
    speed_factor = 1.0
    render_tinted = None

    def __init__(self, url_bytes):
        self.url_bytes = url_bytes
        self.renders = collections.Counter()

    def render(self, path, pages, width, invert=False, page_count=None,
               password=None):
        out = {}
        for page in pages:
            self.renders[page - 1] += 1
            base64_chars = self.url_bytes(page - 1, width) - URL_PREFIX
            out[page] = b"\0" * (base64_chars * 3 // 4)
        return out


class FixedPlace:
    """A view whose range is `ranges[index]` of a list the row changes."""

    def __init__(self, ranges, index):
        self.ranges = ranges
        self.index = index

    def read_visible(self):
        if self.index < len(self.ranges[0]):
            return self.ranges[0][self.index]
        return (0, -1)

    # Where its reader is, as the drawn window asks a place (2026-12-02):
    # the top of its range's first page, no anchor held, a reading.
    anchor = last_anchor = None
    viewer = None

    def reads(self):
        return True

    def reader_position(self):
        first = max(0, self.read_visible()[0])
        return (0.0, self.viewer.layout.offsets()[first])

    def to_layout(self, y):
        return y

    def viewport_extent(self):
        return self.viewer.view.viewport_extent()

    def __getattr__(self, name):
        return lambda *args, **kwargs: None


def open_viewer(n_pages, url_bytes, ranges, budget_mb):
    """A loaded Viewer over `n_pages` pages, its views on `ranges` (a list
    the row may replace through the returned holder), cache_budget_mb set
    to `budget_mb` (None: the setting erased, the default)."""
    if budget_mb is None:
        V.settings().erase("cache_budget_mb")
        V.forget_tick_settings()   # the settings' change event (C1)
    else:
        V.settings().set("cache_budget_mb", budget_mb)
        V.forget_tick_settings()   # the settings' change event (C1)
    view = BufferView()
    backend = SizedBackend(url_bytes)
    viewer = V.Viewer(view, "/tmp/budget.pdf", backend)
    V.VIEWERS[view.id()] = viewer
    viewer.layout = Layout([PageBox() for _ in range(n_pages)], chrome=24.0)
    viewer.layout.set_width(FIT_WIDTH)
    viewer.width = FIT_WIDTH
    holder = [ranges]
    viewer._complete_on_disk = lambda: False
    viewer.update_status = lambda: None
    viewer.sync_text = lambda: None
    viewer.write_buffer()
    viewer.apply_phantoms()
    viewer.clones = lambda: []
    def places():
        made = [FixedPlace(holder, i) for i in range(len(holder[0]))]
        for place in made:
            place.viewer = viewer
        return made
    viewer.live_places = places
    viewer._ensure_worker()
    return viewer, backend, holder


def polls(viewer, count, each=None):
    for i in range(count):
        if each:
            each(i)
        viewer.sync_wanted()
        time.sleep(0.004)
        sublime.drain()


def renders(backend):
    return sum(backend.renders.values())


def settle_then_measure(viewer, backend, settle=80, measure=150):
    """Renders in the `measure` polls after `settle` polls."""
    polls(viewer, settle)
    before = renders(backend)
    polls(viewer, measure)
    return renders(backend) - before


def retained(viewer):
    """What each cached page retains now, in bytes, its memo as the push
    builds it."""
    return {page: sys.getsizeof(viewer.cache[page])
            + sys.getsizeof(viewer.html(page)) for page in viewer.cache}


def fits(viewer, budget_bytes, on_screen):
    charges = retained(viewer)
    return (sum(charges.values()) <= budget_bytes
            or set(viewer.cache) <= on_screen,
            {page: round(c / MB, 2) for page, c in sorted(charges.items())})


def with_capped_bands(viewer):
    """A3's fixture: every raster page carries 500 hit bands
    (MAX_HIT_BANDS), and _hits_capped is filled as the cap fills it."""
    real = V.Viewer.page_bands
    pixel = ("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAf"
             "FcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")

    def bands(page, width, height):
        if viewer.sheet(page)[1] != V.SHEET_RASTER:
            return real(viewer, page, width, height)
        viewer._hits_capped[page] = (500, 900)
        return ([(10 + (k % 20) * 30, 10 + (k // 20) * 40, 25, 12, pixel)
                 for k in range(500)], [None] * 500, [None] * 500)
    viewer.page_bands = bands
    viewer._titles.clear()
    viewer._html.clear()
    viewer.apply_phantoms()


# -- timings: evict and the push, and B16's bound ---------------------------

TIMES = collections.defaultdict(list)
#: evict's time on every delivery whose whole batch K1 dropped (B16).
DROPPED_BATCH_EVICT_MS = []


def _timed(name):
    original = getattr(V.Viewer, name)

    def timed(self, *args, **kwargs):
        start = time.perf_counter()
        try:
            return original(self, *args, **kwargs)
        finally:
            TIMES[name].append((time.perf_counter() - start) * 1000)
    setattr(V.Viewer, name, timed)


def _watch_dropped_batches():
    original = V.Viewer.deliver

    def deliver(self, gen, width, invert, tint, batch, data, *args, **kw):
        evicts = len(TIMES["evict"])
        out = original(self, gen, width, invert, tint, batch, data,
                       *args, **kw)
        if len(TIMES["evict"]) > evicts and data \
                and not any(page in self.cache for page in data):
            DROPPED_BATCH_EVICT_MS.append(TIMES["evict"][-1])
        return out
    V.Viewer.deliver = deliver


def rounded(times, places=1):
    return [round(t, places) for t in times]


# -- B19: A1's sweep, reduced (its own process) -----------------------------

def sweep_b19():
    """pgf and mixed sizes, prefetch 4, two views 3, 5 and 295 pages apart,
    budgets at every rank-prefix boundary of the window: S1 no render in any
    measure window, S2 every page an all-knowing K1 keeps is drawn, S3b no
    kept set over the budget in bytes (or on-screen only)."""
    budget = [0]
    V.budget_bytes = lambda: budget[0]
    V.settings().set("prefetch_pages", 4)
    V.forget_tick_settings()   # the settings' change event (C1)
    prefetch = 4
    rng = random.Random(7)
    mixed_url = [rng.randint(60000, 1500000) for _ in range(2000)]

    def mixed(page, width):
        return mixed_url[page] * width // FIT_WIDTH
    #: getsizeof's header, one per str (url, html), and the markup.
    markup_estimate = 260 + 2 * 49

    looping, starved, over_budget = [], [], []
    tried = 0
    start = time.monotonic()
    for size_name, url_bytes in (("pgf", pgf), ("mixed", mixed)):
        for range_name, ranges in (("two d3", [(5, 5), (8, 8)]),
                                   ("two d5", [(5, 5), (10, 10)]),
                                   ("two far", [(5, 5), (300, 300)])):
            window = sorted(set().union(*(
                range(max(0, first - prefetch), last + prefetch + 1)
                for first, last in ranges)))
            on_screen = {page for first, last in ranges
                         for page in range(first, last + 1)}
            off_screen = sorted(
                (p for p in window if p not in on_screen),
                key=lambda p: (nearest_range(p, ranges)[0],
                               not nearest_range(p, ranges)[1], p))
            # Budgets at every rank-prefix boundary with the real post-push
            # charge 2u + m, and with this page fresh (2u), -1 / exact.
            full = sum(2 * url_bytes(p, FIT_WIDTH) + markup_estimate
                       for p in on_screen)
            budgets = {0, max(0, full - 1)}
            for page in off_screen:
                full += 2 * url_bytes(page, FIT_WIDTH) + markup_estimate
                for candidate in (full - 1, full, full - markup_estimate):
                    budgets.add(max(0, candidate))
            for budget_bytes in sorted(budgets):
                budget[0] = budget_bytes
                tried += 1
                viewer, backend, _holder = open_viewer(
                    2000, url_bytes, ranges, 64)
                polls(viewer, 50)
                before = renders(backend)
                polls(viewer, 70)
                loop = renders(backend) - before
                tag = (size_name, range_name, budget[0])
                # The oracle: K1 over the window, every page charged what
                # it retains after its push (the markup measured on a
                # cached page: constant here, no bands).
                some = next(iter(viewer.cache), None)
                markup = (sys.getsizeof(viewer.html(some))
                          - sys.getsizeof(viewer.cache[some])
                          if some is not None else 0)
                oracle = {p: 2 * (url_bytes(p, FIT_WIDTH) + 49) + markup
                          for p in window}
                keep = set(window) - set(dropped_for_budget(
                    oracle, ranges, budget[0]))
                have = set(viewer.cache)
                if loop:
                    looping.append((tag, loop, dict(backend.renders)))
                if keep - have:
                    starved.append((tag, sorted(keep - have), sorted(have)))
                total = sum(retained(viewer).values())
                if total > budget[0] and not have <= on_screen:
                    over_budget.append((tag, sorted(have),
                                        total - budget[0]))
                viewer.close()
    V.settings().erase("prefetch_pages")
    V.forget_tick_settings()   # the settings' change event (C1)
    print("B19-S1 %s configs %d, looping %d %s" % (
        "PASS" if not looping else "FAIL", tried, len(looping),
        looping[:3]))
    print("B19-S2 %s starved %d %s" % (
        "PASS" if not starved else "FAIL", len(starved), starved[:4]))
    print("B19-S3b %s over %d %s; %.0f s" % (
        "PASS" if not over_budget else "FAIL", len(over_budget),
        over_budget[:4], time.monotonic() - start))


if sys.argv[1:] == ["b19"]:
    try:
        sweep_b19()
    finally:
        V.shutdown()
    sys.exit(0)


for _name in ("evict", "apply_phantoms"):
    _timed(_name)
_watch_dropped_batches()

try:
    # B1, B13: budget 0, pgf, page 1 on screen.
    v, be, box = open_viewer(1321, pgf, [(0, 0)], 0)
    polls(v, 80)
    before = renders(be)
    pushes = len(TIMES["apply_phantoms"])
    adds = API.get("add_phantom", 0)
    polls(v, 150)
    loop = renders(be) - before
    check("B1 budget 0 @p.1: 0 renders in measure, only p.1, cache [0]",
          loop == 0 and dict(be.renders) == {0: 1} and sorted(v.cache) == [0],
          "renders %d, per page %s, cache %s"
          % (loop, dict(be.renders), sorted(v.cache)))
    check("B13 B1's measure: 0 apply_phantoms, 0 add_phantom",
          len(TIMES["apply_phantoms"]) == pushes
          and API.get("add_phantom", 0) == adds,
          "apply_phantoms %d add_phantom %d"
          % (len(TIMES["apply_phantoms"]) - pushes,
             API.get("add_phantom", 0) - adds))
    # B2: then page 7.
    box[0] = [(6, 6)]
    loop = settle_then_measure(v, be)
    check("B2 then p.7: 0 in measure, renders {0: 1, 6: 1}, cache [6]",
          loop == 0 and dict(be.renders) == {0: 1, 6: 1}
          and sorted(v.cache) == [6],
          "renders %d, per page %s, cache %s"
          % (loop, dict(be.renders), sorted(v.cache)))
    v.close()

    # B3, B8: 1 MB.
    v, be, box = open_viewer(1321, pgf, [(0, 0)], 1)
    loop = settle_then_measure(v, be)
    check("B3 1 MB @p.1: 0 in measure, no page twice, cache [0]",
          loop == 0 and max(be.renders.values()) == 1
          and sorted(v.cache) == [0],
          "renders %d, per page %s, cache %s"
          % (loop, dict(be.renders), sorted(v.cache)))
    for page in range(1, 7):
        box[0] = [(page, page)]
        polls(v, 30)
    loop = settle_then_measure(v, be)
    check("B8 1 MB walk p.2..p.7: 0 in measure, <= 2 a page, cache [6]",
          loop == 0 and max(be.renders.values()) <= 2
          and sorted(v.cache) == [6],
          "renders %d, per page %s, cache %s"
          % (loop, dict(sorted(be.renders.items())), sorted(v.cache)))
    v.close()

    # B4: the live loop case, scan pages in a clone at 64 set explicitly.
    v, be, box = open_viewer(500, scan, [(0, 0), (199, 199)], 64)
    del TIMES["evict"][:], TIMES["apply_phantoms"][:]
    loop = settle_then_measure(v, be, settle=60, measure=100)
    check("B4 64, scan, clone [(0,0),(199,199)]: 0 in measure, [0, 199]",
          loop == 0 and sorted(v.cache) == [0, 199],
          "renders %d, per page %s, cache %s"
          % (loop, dict(be.renders), sorted(v.cache)))
    print("   B16 (report) scan deliveries: evict ms %s; push ms %s"
          % (rounded(TIMES["evict"]), rounded(TIMES["apply_phantoms"])))
    v.close()

    # B4c: the same at the default (128).
    v, be, box = open_viewer(500, scan, [(0, 0), (199, 199)], None)
    loop = settle_then_measure(v, be, settle=60, measure=100)
    ok, charges = fits(v, 128 * MB, {0, 199})
    check("B4c the default, same: 0, [0, 1, 198, 199, 200], fits",
          loop == 0 and sorted(v.cache) == [0, 1, 198, 199, 200] and ok,
          "renders %d, cache %s, MiB %s" % (loop, sorted(v.cache), charges))
    v.close()

    # B5: control, the default, pgf.
    v, be, box = open_viewer(1321, pgf, [(0, 0)], None)
    del TIMES["evict"][:], TIMES["apply_phantoms"][:]
    loop = settle_then_measure(v, be)
    check("B5 control, the default, pgf: [0,1,2] once each, kept, 0 after",
          loop == 0 and dict(be.renders) == {0: 1, 1: 1, 2: 1}
          and sorted(v.cache) == [0, 1, 2],
          "renders %d, per page %s, cache %s"
          % (loop, dict(be.renders), sorted(v.cache)))
    print("   B16 (report) pgf deliveries: evict ms %s; push ms %s"
          % (rounded(TIMES["evict"], 2), rounded(TIMES["apply_phantoms"], 2)))
    v.close()

    # B6: control, 0, slides, all 4 on screen.
    v, be, box = open_viewer(4, slides, [(0, 3)], 0)
    loop = settle_then_measure(v, be)
    check("B6 control, 0, slides all on screen: each once, 0 after",
          loop == 0 and dict(be.renders) == {0: 1, 1: 1, 2: 1, 3: 1},
          "renders %d, per page %s" % (loop, dict(be.renders)))
    v.close()

    # B7: 0 settled, then the setting erased (the default).
    v, be, box = open_viewer(1321, pgf, [(0, 0)], 0)
    polls(v, 80)
    V.settings().erase("cache_budget_mb")
    V.forget_tick_settings()   # the settings' change event (C1)
    polls(v, 5)
    check("B7 0 settled, then the default: [0,1,2] within 5 polls",
          set(v.cache) == {0, 1, 2},
          "cache %s, renders %s" % (sorted(v.cache), dict(be.renders)))
    v.close()

    # B9: 3 MB, p.11; a jump to p.501; back.
    v, be, box = open_viewer(1321, pgf, [(10, 10)], 3)
    polls(v, 80)
    first = sorted(v.cache)
    box[0] = [(500, 500)]
    polls(v, 80)
    box[0] = [(10, 10)]
    polls(v, 80)
    back = sorted(v.cache)
    check("B9 3 MB p.11, jump to p.501, back: the same window near p.11",
          first == [9, 10, 11, 12] and [p for p in back if p < 100] == first,
          "first %s, back %s" % (first, back))
    v.close()

    # B10: 1 MB settled, then a raster drop at a quarter width.
    v, be, box = open_viewer(1321, pgf, [(0, 0)], 1)
    polls(v, 80)
    remembered = {page: charge for page, charge in v.charged.items()
                  if page not in v.cache}
    v.layout.set_width(FIT_WIDTH // 4)
    v.width = FIT_WIDTH // 4
    v._drop_rasters()
    polls(v, 80)
    check("B10 1 MB, a raster drop at a quarter width: [0, 1, 2] kept",
          sorted(v.cache) == [0, 1, 2],
          "remembered before %s, cache after %s"
          % (remembered, sorted(v.cache)))
    v.close()

    # B11: 0, settled at p.6; a scroll to p.7; the real zoom before its
    # delivery.
    v, be, box = open_viewer(1321, pgf, [(5, 5)], 0)
    polls(v, 80)
    box[0] = [(6, 6)]
    v.sync_wanted()
    v.target_width = lambda: 1000
    v.invalidate(stretch=True)
    be.renders.clear()
    polls(v, 80)
    after_zoom = dict(be.renders)
    be.renders.clear()
    polls(v, 150)
    check("B11 0, a zoom after a scroll: p.6 stretched, never asked again",
          v.sheet(5)[1] == V.SHEET_STRETCHED and 5 not in after_zoom
          and not be.renders,
          "renders after the zoom %s, in measure %s, sheets %s"
          % (after_zoom, dict(be.renders),
             {p: v.sheet(p)[1] for p in (4, 5, 6, 7)}))
    v.close()

    # B17, B15: 3 MB, 500 hit bands a raster page.
    v, be, box = open_viewer(1321, lambda page, width: 500000, [(0, 0)], 3)
    with_capped_bands(v)
    polls(v, 80)
    ok, charges = fits(v, 3 * MB, {0})
    check("B17 3 MB, 500 bands a page, settled: the kept set fits",
          ok, "cache %s, MiB %s" % (sorted(v.cache), charges))
    settled = dict(be.renders)
    for _ in range(4):
        v.restyle()
        polls(v, 30)
    check("B15 4 activations with capped hits: 0 renders",
          dict(be.renders) == settled,
          "before %s, after %s" % (settled, dict(be.renders)))
    v.close()

    # B18: 2 MiB, an en dash in every page header (the html is stored at
    # two bytes a character).
    v, be, box = open_viewer(1321, pgf, [(0, 0)], 2)
    v.title = lambda index: "Part I – Tutorials"
    v._html.clear()
    v.apply_phantoms()
    polls(v, 80)
    ok, charges = fits(v, 2 * MB, {0})
    check("B18 2 MiB, an en dash in every header: fits in bytes",
          ok, "cache %s, MiB %s" % (sorted(v.cache), charges))
    v.close()

    # B14: 15 s of a save's raster drop against K2 on the worker, at a
    # forced switch interval.
    errors = []
    excepthook = threading.excepthook
    threading.excepthook = lambda args: errors.append(repr(args.exc_value))
    v, be, box = open_viewer(1321, pgf, [(0, 0)], 1)
    polls(v, 80)
    url = v.cache[0]
    stop = time.monotonic() + 15

    def waker():
        while time.monotonic() < stop and v.worker.is_alive():
            with v.cond:
                v._wake = True
                v.cond.notify()
    switch = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    waking = threading.Thread(target=waker, daemon=True)
    waking.start()
    drops = 0
    try:
        while time.monotonic() < stop and v.worker.is_alive():
            with v.cond:
                for page in range(600, 640):
                    v.cache[page] = url
            v._drop_saved_rasters(range(600, 640))
            drops += 1
        waking.join()
    finally:
        sys.setswitchinterval(switch)
        threading.excepthook = excepthook
    alive = v.worker.is_alive()
    box[0] = [(50, 50)]
    polls(v, 50)
    check("B14 15 s of save drops against K2: worker alive, p.51 drawn",
          alive and 50 in v.cache,
          "alive %s, drops %d, errors %s, p.51 cached %s"
          % (alive, drops, errors[:1], 50 in v.cache))
    v.close()

    # B16: evict on every delivery whose whole batch K1 dropped.
    check("B16 a delivery whose whole batch K1 drops: evict <= 1 ms",
          bool(DROPPED_BATCH_EVICT_MS)
          and max(DROPPED_BATCH_EVICT_MS) <= 1.0,
          "evict ms %s" % rounded(DROPPED_BATCH_EVICT_MS, 2))
    V.settings().erase("cache_budget_mb")
    V.forget_tick_settings()   # the settings' change event (C1)

    # B19: A1's sweep, reduced, in its own process.
    sweep = subprocess.run(
        [sys.executable, os.path.abspath(__file__), "b19"],
        capture_output=True, text=True, timeout=800)
    lines = [line for line in sweep.stdout.splitlines()
             if line.startswith("B19-")]
    verdicts = {line.split()[0]: line.split()[1] for line in lines}
    check("B19 the sweep: no loop, no starvation, within the budget",
          sweep.returncode == 0
          and verdicts == {"B19-S1": "PASS", "B19-S2": "PASS",
                           "B19-S3b": "PASS"},
          " | ".join(line[:160] for line in lines)
          or (sweep.stdout + sweep.stderr)[-400:])
finally:
    V.settings().erase("cache_budget_mb")
    V.forget_tick_settings()   # the settings' change event (C1)
    V.shutdown()

print()
print("FAILED: %s" % FAIL if FAIL else "all passed")
sys.exit(1 if FAIL else 0)

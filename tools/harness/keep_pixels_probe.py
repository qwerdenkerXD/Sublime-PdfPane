"""Keep the old pages (his decision 2026-12-01): a recompile shows the
previous build's page images until each new one lands, instead of blank
pages. Design: ~/.claude-scratch/pdfpane/keep-pixels/design.md.

Driven through the real poll(), reload() and _reloaded(), the real MuPDF
backend and a buffer that is really the tab's (buffer_view.py). The
documents are four pdflatex builds of one ~300-page article
(keep-pixels/fx/gen.py): A; B, a paragraph added in section 2 (same page
count, every later page shifted); C, A with one landscape page (a box that
changes); D, A plus eleven pages. KP_FIX names their folder.

What is "on screen" is read off the buffer's phantoms after every push
(apply_phantoms), page by page in the reader's range: the placeholder, a
raster of the build before the recompile ("old"), or a raster of the new
one ("new"). The time is wall time, headless: the render is real mutool,
the push is the harness's, never Sublime's.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && KP_FIX=... python3 keep_pixels_probe.py
"""
import os
import re
import shutil
import subprocess
import sys
import threading
import tempfile
import time
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
from buffer_view import BufferView, RealPhantom, LAID, BAR
import PdfPane.core.viewer as V
import PdfPane.core.pdfpane as P
from PdfPane.core.renderer import detect_backend, PageAnnotation

sublime.Phantom = RealPhantom
FAIL = []
PREVIOUS = getattr(V, "SHEET_PREVIOUS", None)       # None on the base


def check(label, ok, detail=""):
    print("%-70s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


def settle(until, timeout=30.0, step=0.002):
    deadline = time.time() + timeout
    while time.time() < deadline:
        sublime.drain()
        if until():
            return True
        time.sleep(step)
    return False


backend = detect_backend("mupdf")
tmp = tempfile.mkdtemp(prefix="keep pixels ")       # a space, on purpose
doc = os.path.join(tmp, "the build.pdf")
# The four builds: KP_FIX names a folder holding them, else they are built
# here by tests/fixtures/build-keep-pixels-fixtures.py (pdflatex; ~30 s).
FIX = os.environ.get("KP_FIX")
if not FIX:
    if shutil.which("pdflatex") is None:
        print("NOT RUN: no pdflatex to build the fixtures, and no KP_FIX")
        shutil.rmtree(tmp, ignore_errors=True)
        sys.exit(0)
    FIX = os.path.join(tmp, "fixtures")
    builder = os.path.join(os.path.realpath(os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "PdfPane")), "tests",
        "fixtures", "build-keep-pixels-fixtures.py")
    subprocess.run([sys.executable, builder, FIX], check=True)
A, B, C, D = (os.path.join(FIX, n + ".pdf") for n in "ABCD")
CLOCK = [time.time() - 3600.0]


def replace(src):
    """`src`'s bytes at the tab's path, a newer mtime, as a build writes."""
    CLOCK[0] += 10.0
    shutil.copyfile(src, doc)
    os.utime(doc, (CLOCK[0], CLOCK[0]))


KEPT = [[]]                 # the pages the last landing kept
IMG = re.compile(r'<img src="([^"]+)" width')


class Screen:
    """Every push, as the buffer's phantoms show the reader's pages."""

    def __init__(self, v):
        self.v = v
        self.frames = []        # (t, {page: (kind, html)})
        self.old = set()        # the data: URLs of the build before
        self.costs = []         # (t, seconds, phantoms added) per push
        real = v.apply_phantoms

        def recorded(*args, **kwargs):
            # A mover's own push passes the blocks it draws (draw_for).
            adds = sublime.API["add_phantom"]
            t = time.monotonic()
            real(*args, **kwargs)
            self.costs.append((t, time.monotonic() - t,
                               sublime.API["add_phantom"] - adds))
            self.record()
        v.apply_phantoms = recorded

    def mark_old(self):
        with self.v.cond:
            self.old = set(self.v.cache.values()) | set(self.v.stale.values())
            self.old |= set(getattr(self.v, "previous", {}).values())

    def shown(self, page):
        v = self.v
        point = v.view.text_point(page, 0)
        got = [c for at, c in v.view.phantoms_of("pdfpane") if at == point]
        if len(got) != 1:
            return ("none", "")
        html = got[0]
        srcs = IMG.findall(html)
        src = srcs[0] if srcs else ""
        if src == v.placeholder:
            return ("placeholder", html)
        if src in self.old:
            return ("old", html)
        if src == v.failed_paper:
            return ("failed", html)
        return ("new", html)

    def record(self):
        pages = sorted(self.v._on_screen()) if self.v.layout else []
        self.frames.append((time.monotonic(),
                            {p: self.shown(p) for p in pages}))

    def since(self, t0):
        return [(t, f) for t, f in self.frames if t >= t0]


def open_at(path, page):
    replace(path)
    view = BufferView()
    view.extent = LAID
    v = V.Viewer(view, doc, backend)
    V.VIEWERS[view.id()] = v
    landed = []
    real_reloaded = v._reloaded

    def answered(*args, **kwargs):
        landed.append(time.monotonic())
        real_reloaded(*args, **kwargs)
        # What the landing kept of the previous build (none on the base).
        KEPT[:] = [sorted(getattr(v, "previous", {}))]
    v._reloaded = answered
    v.start()
    settle(lambda: v.layout is not None)
    for _ in range(3):
        v.last_stat = 0.0
        v.poll()
        sublime.drain()
    v.tab_place.goto(page)
    screen = Screen(v)
    drawn(v)
    return v, screen, landed


def drawn(v, timeout=30.0):
    """Until every page in the reader's range shows a finished raster."""
    def done():
        v.sync_wanted()
        on = v._on_screen()
        return on and all(v.sheet(p)[0] is not None
                          and v.sheet(p)[1] == V.SHEET_RASTER for p in on)
    return settle(done, timeout)


def prefetched(v, timeout=30.0):
    """Until the pages either side of sight are drawn too."""
    def done():
        v.sync_wanted()
        near = {q for p in v._on_screen() for q in (p - 1, p + 1)
                if 0 <= q < v.n_pages()}
        with v.cond:
            return near <= set(v.cache)
    return settle(done, timeout)


def recompile(v, screen, landed, src, timeout=30.0):
    """Write `src` over the tab's file and poll until the reload landed
    and the pages in sight are drawn. (t of the write, t of the landing)."""
    screen.mark_old()
    del landed[:]
    replace(src)
    t_write = time.monotonic()
    v.last_stat = 0.0
    v.poll()
    settle(lambda: landed, timeout)
    ok = drawn(v, timeout)
    # The prefetch's batches too: their pushes are frames of their own.
    end = time.monotonic() + 1.0
    while time.monotonic() < end:
        v.sync_wanted()
        sublime.drain()
        time.sleep(0.002)
    return t_write, (landed[0] if landed else None), ok


def spans(frames, kind):
    """ms from the first frame where some page in sight shows `kind` to
    the first later frame where none does; 0 if none ever does."""
    start = None
    for t, f in frames:
        has = any(k == kind for k, _h in f.values())
        if has and start is None:
            start = t
        if not has and start is not None:
            return (t - start) * 1000.0
    return 0.0 if start is None else float("inf")


class Held:
    """backend.render held until release(): a slow page (a scan, a big
    figure, 4x zoom) or a busy machine, as the UI sees it."""

    def __init__(self):
        self.gate = threading.Event()
        self.real = backend.render

        def held(*args, **kwargs):
            self.gate.wait(60.0)
            return self.real(*args, **kwargs)
        backend.render = held

    def release(self):
        backend.render = self.real
        self.gate.set()


def fire(ms):
    """The delayed timers due within `ms` of the fake clock, in due order,
    with what they queue: the editor's loop over `ms` of wall time."""
    target = sublime._now[0] + ms
    while True:
        sublime.drain()
        due = [t for t in sublime._delayed if t[0] <= target]
        if not due:
            break
        timer = min(due)
        sublime._delayed.remove(timer)
        sublime._now[0] = max(sublime._now[0], timer[0])
        timer[2]()
    sublime._now[0] = target


def tick(v, times=1, wait=0.0):
    for _ in range(times):
        v.last_stat = 0.0
        v.poll()
        sublime.drain()
        if wait:
            time.sleep(wait)


def new_tint(v):
    """A new scheme on a tab in the scheme appearance, through the real
    restyle(): the tint moves, the appearance does not. The appearance is
    put on by hand first (refresh_placeholder, no redraw: what the pages
    show does not matter here, only which sheets stay). True if restyle
    acted on a moved tint. Since his decision of 2026-12-12 ("Changing the
    appearance should behave like changing color schemes": both in one
    step, no blank) the pages near sight are kept until the new ones land,
    the previous build's too; before it they were dropped."""
    if v.appearance != V.SCHEME:
        v.appearance = V.SCHEME
        v.refresh_placeholder({"background": "#303841",
                               "foreground": "#d8dee9"})
    before = v.tint
    real_sync, real_shown = V.sync_scheme, V.shown_appearance
    V.sync_scheme = lambda view: ("#fcfdfd", "#333333")
    V.shown_appearance = lambda: V.SCHEME
    try:
        acted = v.restyle()
    finally:
        V.sync_scheme, V.shown_appearance = real_sync, real_shown
    return (acted and v.appearance == V.SCHEME and before is not None
            and v.tint != before)


def land_held(v, screen, landed, src):
    """`src` over the file with the render held, until the reload landed:
    the page in sight is then the previous build's. The Held."""
    held = Held()
    screen.mark_old()
    del landed[:]
    replace(src)
    tick(v)
    settle(lambda: landed, 30.0)
    sublime.drain()
    return held


def menu_event(v, page, view=None):
    view = view or v.view
    top = v.layout.offsets()[page] + v.layout.chrome + 200.0
    view.window_to_layout = lambda p: (p[0], p[1]
                                       + view.viewport_position()[1])
    return {"x": v.paper_left() + 200.0,
            "y": top - view.viewport_position()[1]}


def menu(v, page):
    event = menu_event(v, page)
    row = P.PdfPaneIndexNoteCommand(v.view)
    return {"row": row.is_visible(event) and row.description(event),
            "Highlight": P.PdfPaneHighlightHereCommand(v.view).is_visible(
                event),
            "Copy Word": P.PdfPaneCopyCommand(v.view).is_visible("word",
                                                                 event)}


def flash_timers(v):
    """Pending delayed timers that are this Viewer's clear_flash (the
    review's helper, review/work/review_probe.py)."""
    def holds(fn, depth=0):
        if depth > 4:
            return False
        for cell in getattr(fn, "__closure__", None) or ():
            try:
                x = cell.cell_contents
            except ValueError:
                continue
            if x is v or (callable(x) and holds(x, depth + 1)):
                return True
        return False

    def names(fn, depth=0):
        got = set(getattr(getattr(fn, "__code__", None), "co_names", ()))
        if depth < 4:
            for cell in getattr(fn, "__closure__", None) or ():
                try:
                    x = cell.cell_contents
                except ValueError:
                    continue
                if callable(x):
                    got |= names(x, depth + 1)
        return got
    return [t for t in sublime._delayed
            if holds(t[2]) and "clear_flash" in names(t[2])]


def anchors(html):
    return html.count('<a href="')


def band_rows(v, html):
    """Band rows in a page body beyond the page's own edge hairline."""
    rows = html.count("<img") - 1               # the page's own image
    edge = len(V.overlay.edge_bands(1, 1, v.edge)) if v.edge else 0
    return rows - edge


def section_pages(v):
    return sorted(p for p, links in v.links_by_page.items() if links)


try:
    # -- 1. A rebuild of the same page count, the reader at page 150 ------
    v, screen, landed = open_at(A, 150)
    reader = sorted(v._on_screen())
    check("the tab opens A at page 150, its pages drawn",
          v.n_pages() > 250 and reader and reader[0] >= 147,
          "%d pages, in sight %s" % (v.n_pages(), reader))
    settle(lambda: v.links_by_page, 20.0)
    t_write, t_land, ok = recompile(v, screen, landed, B)
    after = screen.since(t_land or 0)
    kinds = [sorted({k for k, _h in f.values()}) for _t, f in after]
    blank_ms = spans(after, "placeholder")
    old_ms = spans(after, "old")
    print("  read %.0f ms; frames after the landing: %s"
          % (((t_land or t_write) - t_write) * 1000.0, kinds[:6]))
    check("K1 a rebuild never shows a page in sight blank",
          ok and blank_ms == 0.0, "blank %.0f ms" % blank_ms)
    check("K2 the page in sight shows the previous build, then the new",
          ok and old_ms > 0.0 and kinds and kinds[-1] == ["new"]
          and not set(getattr(v, "previous", {})) & v._on_screen(),
          "old %.0f ms, last %s, still kept %s"
          % (old_ms, kinds[-1] if kinds else None,
             sorted(getattr(v, "previous", {}))))
    olds = [(p, h) for _t, f in after for p, (k, h) in f.items()
            if k == "old"]
    check("K3 no anchor and no band over a page showing the previous build",
          all(anchors(h) == 0 and band_rows(v, h) == 0 for _p, h in olds),
          "%d old frames, anchors %s" % (
              len(olds), sorted({anchors(h) for _p, h in olds})))
    settle(lambda: any(v.links_by_page.get(p) for p in v._on_screen()),
           20.0)                        # the new build's links, read after
    linked = [p for p in sorted(v._on_screen()) if v.links_by_page.get(p)]
    check("K4 the new raster brings its link anchors",
          linked and all(anchors(screen.shown(p)[1]) > 0 for p in linked),
          "linked pages in sight %s" % linked)
    print("  MEASURED blank after the landing: %.0f ms; old shown: %.0f ms"
          % (blank_ms, old_ms))
    landing_push = [c for c in screen.costs if c[0] >= (t_land or 0)][:2]
    print("  MEASURED the landing's push and the next: %s (ms, phantoms "
          "added)" % [(round(c[1] * 1000.0, 1), c[2]) for c in landing_push])

    # -- 2. Timing over five rebuilds, A <-> B ------------------------------
    blanks, olds_ms, reads = [], [], []
    for k in range(5):
        t_write, t_land, ok = recompile(v, screen, landed, A if k % 2 == 0
                                        else B)
        after = screen.since(t_land or 0)
        blanks.append(spans(after, "placeholder"))
        olds_ms.append(spans(after, "old"))
        reads.append(((t_land or t_write) - t_write) * 1000.0)
    print("  MEASURED 5 rebuilds: read %s ms; blank %s ms; old %s ms"
          % ([round(x) for x in reads], [round(x) for x in blanks],
             [round(x) for x in olds_ms]))
    check("K5 five rebuilds: no blank frame in sight",
          all(b == 0.0 for b in blanks), "%s" % [round(b) for b in blanks])

    # -- 3. Memory: the kept rasters are the pages near sight only --------
    with v.cond:
        cached = len(v.cache)
    replace(A)
    screen.mark_old()
    del landed[:]
    v.last_stat = 0.0
    v.poll()
    settle(lambda: landed, 30.0)
    near = {q for p in v._on_screen() for q in (p - 1, p, p + 1)}
    kept = dict(getattr(v, "previous", {}))
    kept_bytes = sum(sys.getsizeof(u) for u in kept.values())
    print("  MEASURED at the landing: %d rasters were cached, %d kept "
          "(%s), %.2f MB of URLs" % (cached, len(kept), sorted(kept),
                                     kept_bytes / 1048576.0))
    check("K6 only the pages near sight are kept", set(kept) <= near,
          "kept %s, near %s" % (sorted(kept), sorted(near)))
    # Scrolled away before they land: dropped, and the new pages drawn.
    v.tab_place.goto(20)
    drawn(v)
    check("K7 a kept page scrolled away is dropped",
          not (set(getattr(v, "previous", {})) - near
               ) and not set(getattr(v, "previous", {})) & near,
          "previous now %s" % sorted(getattr(v, "previous", {})))
    v.tab_place.goto(150)
    drawn(v)

    # -- 4. Hostile: the press, the menu, the flash, the pending mark -----
    # The render is held, so the page in sight stays the previous build's
    # while the new build's links arrive: what is drawn over it then.
    gate = __import__("threading").Event()
    real_render = backend.render

    def held(*args, **kwargs):
        gate.wait(60.0)
        return real_render(*args, **kwargs)
    backend.render = held
    screen.mark_old()
    del landed[:]
    replace(B)
    v.last_stat = 0.0
    v.poll()
    settle(lambda: landed, 30.0)
    sublime.drain()
    page = sorted(v._on_screen())[0]
    settle(lambda: v.links_by_page.get(page), 20.0)
    v.apply_phantoms()
    is_old = PREVIOUS is not None and v.sheet(page)[1] == PREVIOUS
    check("H0 the page in sight is the previous build's, its new links in",
          is_old and bool(v.links_by_page.get(page)),
          "sheet %s, %d links" % (v.sheet(page)[1],
                                  len(v.links_by_page.get(page) or ())))
    kind, html = screen.shown(page)
    check("K3b its new links draw no anchor over it", kind == "old"
          and anchors(html) == 0 and band_rows(v, html) == 0,
          "shown %s, %d anchors" % (kind, anchors(html)))
    # The forward search's flash over it: held, not drawn on old pixels.
    rect = (100.0, 300.0, 400.0, 312.0)
    v.flash_at(page, rect)
    w, h = v.layout.page_size(page)
    bands, _hrefs, _titles = v.page_bands(page, w, h)
    flash_src = v.bands_for(page)["flash"]
    check("H1 the flash is not drawn over the previous build",
          not is_old or all(b[-1] != flash_src for b in bands),
          "%d bands" % len(bands))
    # A pending mark there: not drawn over the previous build either.
    mark = V.PendingMark("add", PageAnnotation(
        page, "Highlight", [(100.0, 400.0, 300.0, 412.0)], obj=None))
    v.pending.append(mark)
    v._html.pop(page, None)
    bands, _h, _t = v.page_bands(page, w, h)
    check("H2 a pending mark is not drawn over the previous build",
          not is_old or not bands, "%d bands" % len(bands))
    # A press there does nothing (the links are the new build's).
    followed = []
    real_follow = v._follow_link
    v._follow_link = lambda *a, **k: followed.append(a)
    link_pages = [p for p in v._on_screen() if v.links_by_page.get(p)]
    if link_pages and is_old:
        lp = link_pages[0]
        box = v.links_by_page[lp][0].box
        x = v.paper_left() + (box[0] + 2) * v.layout.page_size(lp)[0] \
            / v.layout.boxes[lp].w_pt
        y = v.layout.offsets()[lp] + v.layout.chrome + (box[1] + 2) \
            * v.layout.page_size(lp)[0] / v.layout.boxes[lp].w_pt
        v.click(x, y)
    check("H3 a press on a page showing the previous build follows no link",
          not followed, "followed %d" % len(followed))
    v._follow_link = real_follow
    # The menu: every point entry hidden, the first row says why.
    command = P.PdfPaneHighlightHereCommand(v.view)
    copy = P.PdfPaneCopyCommand(v.view)
    note_row = P.PdfPaneIndexNoteCommand(v.view)
    top = v.layout.offsets()[page] + v.layout.chrome + 200.0
    event = {"x": v.paper_left() + 200.0,
             "y": top - v.view.viewport_position()[1]}
    v.view.window_to_layout = lambda p: (p[0], p[1]
                                         + v.view.viewport_position()[1])
    shown = (command.is_visible(event), copy.is_visible("word", event),
             copy.is_visible("image", event),
             P.PdfPaneSourceHereCommand(v.view).is_visible(event),
             P.PdfPaneNoteHereCommand(v.view).is_visible(event))
    check("H4 the menu offers no point entry over the previous build",
          not is_old or not any(shown), "%s" % (shown,))
    # With the page indexed and scanned, so the row is shown for the
    # redraw alone, not for the index's "Indexing ..." too.
    waited = settle(lambda: not v.indexing(page)
                    and not v.scan_coming(page), 30.0)
    row = note_row.is_visible(event) and note_row.description(event)
    check("H5 its first row says the page is being redrawn",
          not is_old or (waited and row and row.startswith("Redrawing")),
          "%r (indexed and scanned: %s)" % (row, waited))
    # Planted, not made: any derivation since (the better undo) already
    # dropped it from the list.
    if mark in v.pending:
        v.pending.remove(mark)
    v._html.pop(page, None)
    v.flash = None
    backend.render = real_render
    gate.set()
    # Once drawn, the flash and the entries come back.
    drawn(v)
    shown_new = command.is_visible(event) or copy.is_visible("page", event)
    check("H6 once the new raster lands, the menu's entries are back",
          shown_new, "%s" % shown_new)
    # The flash over the previous build: held, then drawn with the new
    # raster, its clear timer re-armed then (its whole FLASH_MS seen).
    screen.mark_old()
    del landed[:]
    replace(A)
    v.last_stat = 0.0
    v.poll()
    settle(lambda: landed, 30.0)
    sublime.drain()
    held = PREVIOUS is not None and v.sheet(page)[1] == PREVIOUS
    v.flash_at(page, rect)
    gen_at = v.flash_gen
    drawn(v)
    w, h = v.layout.page_size(page)
    bands, _h, _t = v.page_bands(page, w, h)
    timers = [t for t in sublime._delayed if t[0] >= sublime._now[0]]
    check("H7 a held flash is drawn with the new raster, its timer re-armed",
          held and any(b[-1] == v.bands_for(page)["flash"] for b in bands)
          and v.flash_gen == gen_at + 1,
          "held %s, gen %d -> %d" % (held, gen_at, v.flash_gen))
    v.flash = None
    v._html.pop(page, None)
    # A zoom while the previous build shows: still the previous build's.
    screen.mark_old()
    del landed[:]
    replace(B)
    v.last_stat = 0.0
    v.poll()
    settle(lambda: landed, 30.0)
    sublime.drain()
    before = PREVIOUS is not None and v.sheet(page)[1] == PREVIOUS
    v.set_zoom(v.zoom * 1.25)
    sublime.drain()
    check("H8 a zoom keeps the previous build's page as the previous build",
          before and v.sheet(page)[1] == PREVIOUS
          and not v.page_bands(page, *v.layout.page_size(page))[0],
          "sheet %s" % v.sheet(page)[1])
    drawn(v)
    v.set_zoom(v.zoom / 1.25)
    drawn(v)
    prefetched(v)
    # The budget counts the previous build's rasters in their pages' slots:
    # at 0 MB only what is on screen stays.
    screen.mark_old()
    del landed[:]
    replace(A)
    v.last_stat = 0.0
    v.poll()
    settle(lambda: landed, 30.0)
    sublime.drain()
    kept_then = sorted(getattr(v, "previous", {}))
    real_budget = V.budget_bytes
    V.budget_bytes = lambda: 0
    try:
        v.evict()
    finally:
        V.budget_bytes = real_budget
    on = v._on_screen()
    check("K14 at a 0 MB budget the previous build keeps only what is in sight",
          len(kept_then) > len(on)
          and set(getattr(v, "previous", {})) <= on,
          "kept %s, after evict %s, in sight %s"
          % (kept_then, sorted(getattr(v, "previous", {})), sorted(on)))
    v.close()

    # -- 5. A box that changes: C's landscape page ------------------------
    boxes_a = backend.geometry(A)
    boxes_c = backend.geometry(C)
    turned = [i for i in range(min(len(boxes_a), len(boxes_c)))
              if boxes_a[i] != boxes_c[i]]
    check("the C build turns a page", bool(turned), "pages %s"
          % [t + 1 for t in turned[:3]])
    v, screen, landed = open_at(A, turned[0] + 1)
    prefetched(v)
    t_write, t_land, ok = recompile(v, screen, landed, C)
    after = screen.since(t_land or 0)
    wrong = [(p, k) for _t, f in after for p, (k, _h) in f.items()
             if p == turned[0] and k == "old"]
    check("K8 a page whose box changed never shows the previous pixels",
          ok and not wrong, "%d old frames on page %d" % (len(wrong),
                                                          turned[0] + 1))
    check("K9 its neighbours of the same box keep theirs",
          PREVIOUS is not None and turned[0] not in KEPT[0]
          and (turned[0] - 1 in KEPT[0] or turned[0] + 1 in KEPT[0]),
          "kept at the landing %s" % KEPT[0])
    v.close()

    # -- 6. Fewer pages: D (307) to A (296), the reader near the end ------
    v, screen, landed = open_at(D, 307)
    n_before = v.n_pages()
    t_write, t_land, ok = recompile(v, screen, landed, A)
    after = screen.since(t_land or 0)
    past = [p for p in getattr(v, "previous", {}) if p >= v.n_pages()]
    check("K10 a shorter build keeps no page past its end",
          ok and v.n_pages() < n_before and not past,
          "%d -> %d pages, past %s" % (n_before, v.n_pages(), past))
    # More pages: A (296) to D (307), the reader at its last page.
    t_write, t_land, ok = recompile(v, screen, landed, D)
    after = screen.since(t_land or 0)
    check("K11 a page new in this build is never kept",
          ok and v.n_pages() > 296 and not [p for p in KEPT[0] if p >= 296],
          "kept at the landing %s of %d pages" % (KEPT[0], v.n_pages()))
    v.close()

    # -- 6b. A page the new build cannot draw: the failed sheet ------------
    v, screen, landed = open_at(A, 150)
    page = sorted(v._on_screen())[0]
    real_render = backend.render
    refused = []

    def refusing(path, pages, *args, **kwargs):
        got = real_render(path, pages, *args, **kwargs)
        if page + 1 in got:
            refused.append(page)
            got = {k: png for k, png in got.items() if k != page + 1}
        return got
    backend.render = refusing
    try:
        t_write, t_land, _ok = recompile(v, screen, landed, B, timeout=5.0)
        settle(lambda: page in v.failed, 10.0)
    finally:
        backend.render = real_render
    check("K15 a page the new build cannot draw shows the failed sheet",
          refused and v.sheet(page)[1] == V.SHEET_FAILED
          and screen.shown(page)[0] == "failed",
          "refused %s, sheet %s, shown %s" % (refused, v.sheet(page)[1],
                                              screen.shown(page)[0]))
    v.close()

    # -- 7. A failed reload keeps nothing ----------------------------------
    v, screen, landed = open_at(A, 150)
    screen.mark_old()
    del landed[:]
    CLOCK[0] += 10.0
    with open(doc, "wb") as f:
        f.write(b"%PDF-1.4\nnot a document at all\n%%EOF\n")
    os.utime(doc, (CLOCK[0], CLOCK[0]))
    v.last_stat = 0.0
    v.poll()
    settle(lambda: landed, 30.0)
    sublime.drain()
    check("K12 a failed reload keeps no previous pixels",
          not getattr(v, "previous", {}),
          "previous %s, state %s" % (sorted(getattr(v, "previous", {})),
                                     v.disk[0]))
    v.close()

    # -- 8. A tint change while the previous build shows keeps it ---------
    # (his decision 2026-12-12: a new scheme swaps the pages in one step,
    # as a new appearance does; until then a tint dropped them)
    v, screen, landed = open_at(A, 150)
    held = land_held(v, screen, landed, B)
    sight = sorted(v._on_screen())
    had = dict(getattr(v, "previous", {}))
    tinted = new_tint(v)
    shown = {p: screen.shown(p)[0] for p in sight}
    check("K13 a new tint keeps the previous build's pixels near sight: no "
          "page in sight blank", tinted and had
          and sorted(getattr(v, "previous", {})) == sorted(had)
          and all(kind == "old" for kind in shown.values()),
          "tint moved %s, had %s, kept %s, shown %s" % (
              tinted, sorted(had), sorted(getattr(v, "previous", {})),
              shown))
    held.release()
    drawn(v)
    shown = {p: screen.shown(p)[0] for p in sorted(v._on_screen())}
    check("K13b then each new page lands over its old one: nothing kept",
          not getattr(v, "previous", {})
          and all(kind == "new" for kind in shown.values()),
          "kept %s, shown %s" % (sorted(getattr(v, "previous", {})), shown))
    v.close()
    # ===== rev 2: the attacks' rows (design rev 2, §6) =====================

    def half_write(src):
        """A build mid-write: `src`'s first half, no %%EOF yet."""
        CLOCK[0] += 10.0
        with open(src, "rb") as f:
            data = f.read()
        with open(doc, "wb") as f:
            f.write(data[:len(data) // 2])
        os.utime(doc, (CLOCK[0], CLOCK[0]))

    # -- 9. The next pass writes the PDF before the kept page is drawn ----
    v, screen, landed = open_at(A, 150)
    prefetched(v)
    page = sorted(v._on_screen())[0]
    held = land_held(v, screen, landed, B)
    half_write(A)
    tick(v, 5, 0.13)
    held.release()
    settle(lambda: not v.inflight, 10.0)
    tick(v, 3)
    state = v.disk[0]
    kind = v.sheet(page)[1]
    row = menu(v, page)["row"]
    event = menu_event(v, page)
    v.clear_sync_status()
    P.PdfPaneHighlightHereCommand(v.view).run(None, event=event)
    said = v.view.get_status("pdfpane_sync")
    note = v.sheet_note(page)
    check("W1 while the PDF on disk is not complete, a kept page's row says "
          "so", state == "writing" and kind == PREVIOUS
          and row == "Waiting … page 150: the PDF on disk is not complete",
          "%s, %s, %r" % (state, kind, row))
    check("W1b and a run there says the writing state's own line, as does "
          "Status's census line", said and said == v.state_reply("writing")
          and "waiting: the PDF on disk is not complete" in note,
          "%r / %r" % (said, note))
    del landed[:]
    replace(B)                              # the build ends
    tick(v, 5, 0.13)
    settle(lambda: landed, 30.0)
    ok = drawn(v)
    settle(lambda: not getattr(v, "previous", {}), 10.0)   # the neighbours
    check("A1w the build's end draws the page (no blank, no old after)",
          ok and screen.shown(page)[0] == "new"
          and not getattr(v, "previous", {}),
          "%s, kept %s" % (screen.shown(page)[0],
                           sorted(getattr(v, "previous", {}))))
    v.close()

    # -- 10. The reads stop for good: `changed` (his marks ask first) -----
    for variant in ("changed", "gone"):
        v, screen, landed = open_at(A, 150)
        page = sorted(v._on_screen())[0]
        held = land_held(v, screen, landed, B)
        if variant == "changed":
            v.view.settings().set("always_prompt_for_file_reload", True)
            replace(A)
        else:
            os.remove(doc)                  # pdfTeX's fatal error
        tick(v, 5, 0.13)
        held.release()
        settle(lambda: not v.inflight, 10.0)
        tick(v, 3)
        m = menu(v, page)
        name = "A1" if variant == "changed" else "G1"
        check("%s in `%s` no old picture, no Redrawing row, the entries "
              "offered" % (name, variant),
              v.disk[0] == variant and not getattr(v, "previous", {})
              and screen.shown(page)[0] == "placeholder"
              and not (m["row"] or "").startswith(("Redrawing", "Waiting"))
              and (m["Highlight"] or variant == "gone"),
              "%s, kept %s, shown %s, %s" % (
                  v.disk[0], sorted(getattr(v, "previous", {})),
                  screen.shown(page)[0], m))
        if variant == "gone":
            del landed[:]
            replace(B)                      # the next good build
            tick(v, 5, 0.13)
            settle(lambda: landed, 30.0)
            check("G1b the file back, the page is drawn", drawn(v)
                  and screen.shown(page)[0] == "new",
                  "%s %s" % (v.disk[0], screen.shown(page)[0]))
        v.close()

    # -- 11. A menu built over a drawn page, run after the landing (B1) ---
    v, screen, landed = open_at(A, 150)
    page = sorted(v._on_screen())[0]
    held = land_held(v, screen, landed, B)
    settle(lambda: v.links_by_page.get(page), 20.0)
    sublime.drain()
    box = v.links_by_page[page][0].box
    scale = v.layout.page_size(page)[0] / v.layout.boxes[page].w_pt
    v.view.window_to_layout = lambda p: (p[0], p[1]
                                         + v.view.viewport_position()[1])
    event = {"x": v.paper_left() + (box[0] + box[2]) / 2.0 * scale,
             "y": v.layout.offsets()[page] + v.layout.chrome
             + (box[1] + box[3]) / 2.0 * scale
             - v.view.viewport_position()[1],
             "modifier_keys": {}, "button": 2}
    said = {}
    for name, command, kwargs in (
            ("copy link", P.PdfPaneCopyCommand, {"unit": "link"}),
            ("copy word", P.PdfPaneCopyCommand, {"unit": "word"}),
            ("note here", P.PdfPaneNoteHereCommand, {}),
            ("highlight", P.PdfPaneHighlightHereCommand, {}),
            ("remove", P.PdfPaneRemoveHereCommand, {}),
            ("source", P.PdfPaneSourceHereCommand, {})):
        before = len(BAR.messages)
        # A run that acts (the base) makes a pending mark, and the mark
        # marks the view dirty: the harness's view has no set_scratch.
        v.view.set_scratch = lambda flag: None
        try:
            command(v.view).run(None, event=event, **kwargs)
            sublime.drain()
        except Exception as e:
            said[name] = "raised %r" % e
            continue
        new = BAR.messages[before:]
        said[name] = new[-1] if new else "(no message)"
    true = "page %d is being redrawn -- try again in a moment" % (page + 1)
    check("B1 every point entry's run there says the page is being redrawn",
          all(true in line for line in said.values()),
          "%s" % {k: w for k, w in said.items() if true not in w})
    held.release()
    drawn(v)
    v.close()

    # -- 12. The flash over a kept page whose render outlasts FLASH_MS ----
    v, screen, landed = open_at(A, 150)
    page = sorted(v._on_screen())[0]
    held = land_held(v, screen, landed, B)
    rect = (100.0, 300.0, 400.0, 312.0)
    v.flash_at(page, rect)
    fire(V.FLASH_MS + 100)                  # the render is slower
    still = v.flash is not None
    held.release()
    drawn(v)
    w, h = v.layout.page_size(page)
    drawn_flash = any(b[-1] == v.bands_for(page)["flash"]
                      for b in v.page_bands(page, w, h)[0])
    fire(V.FLASH_MS + 100)
    check("FLASH a flash held past FLASH_MS is drawn with the new raster, "
          "then cleared", still and drawn_flash and v.flash is None,
          "held %s, drawn %s, after %r" % (still, drawn_flash, v.flash))
    v.close()

    # -- 13. Copy > This page in a Split View clone, on a kept page -------
    v, screen, landed = open_at(A, 150)
    clone = v.view.clone()
    clone.extent = v.view.extent
    clone.row_tops = lambda r: v.layout.offsets()[r] \
        if r < v.n_pages() else v.layout.total_height()
    v.place(clone)                          # its place first: then where
    h = v.layout.page_size(120)[1]
    clone.set_viewport_position((0.0, v.layout.offsets()[120] + 0.6 * h))
    clone.window_to_layout = lambda p: (p[0], p[1]
                                        + clone.viewport_position()[1])
    v.place(clone).read_visible()
    v.sync_wanted()
    drawn(v)
    prefetched(v)
    settle(lambda: all(v.sheet(q)[1] == V.SHEET_RASTER
                       for q in (120, 121)), 20.0)
    held = land_held(v, screen, landed, B)
    v.sync_wanted()
    top = v.layout.offsets()[121] + v.layout.chrome + 100.0
    event = {"x": v.paper_left() + 200.0,
             "y": top - clone.viewport_position()[1]}
    command = P.PdfPaneCopyCommand(clone)
    command.tab = lambda: v.view            # no window: named here
    command.viewer = lambda: v
    target = command.page_read_here(v, event)
    check("C1 Copy > This page in a clone takes the kept page pressed",
          v.sheet(121)[1] == PREVIOUS and target == 121,
          "sheet %s, target %s" % (v.sheet(121)[1],
                                   None if target is None else target + 1))
    held.release()
    v.close()

    # -- 14. A tint during the geometry read; a push during it -------------
    for name in ("A2", "RD"):
        v, screen, landed = open_at(A, 150)
        prefetched(v)
        page = sorted(v._on_screen())[0]
        gate = threading.Event()
        real_geo = v._read_geometry

        def slow_geo(*args, **kwargs):
            gate.wait(60.0)
            return real_geo(*args, **kwargs)
        v._read_geometry = slow_geo
        held = Held()
        screen.mark_old()
        del landed[:]
        replace(B)
        tick(v)
        reading = v.disk[0]
        if name == "A2":
            had = sorted(getattr(v, "previous", {}))
            tinted = new_tint(v)
            check("A2 a tint during the read keeps the kept pages, shown "
                  "(his decision 2026-12-12)", tinted
                  and reading == "reloading" and had
                  and sorted(getattr(v, "previous", {})) == had
                  and screen.shown(page)[0] == "old",
                  "tint moved %s, %s, had %s, kept %s, shown %s" % (
                      tinted, reading, had,
                      sorted(getattr(v, "previous", {})),
                      screen.shown(page)[0]))
        else:
            v.apply_phantoms()              # an activation's push
            check("RD a push during the read shows the previous build",
                  reading == "reloading"
                  and screen.shown(page)[0] == "old",
                  "%s, shown %s" % (reading, screen.shown(page)[0]))
        gate.set()
        settle(lambda: landed, 30.0)
        held.release()
        drawn(v)
        v.close()

    # -- 15. A failed reload: the screen, not only the dict ---------------
    v, screen, landed = open_at(A, 150)
    page = sorted(v._on_screen())[0]
    screen.mark_old()
    del landed[:]
    CLOCK[0] += 10.0
    with open(doc, "wb") as f:
        f.write(b"%PDF-1.4\nnot a document at all\n%%EOF\n")
    os.utime(doc, (CLOCK[0], CLOCK[0]))
    tick(v)
    settle(lambda: landed, 30.0)
    sublime.drain()
    check("E1 after a failed reload the screen shows no old picture",
          screen.shown(page)[0] == "placeholder",
          "%s, sheet %s, shown %s" % (v.disk[0], v.sheet(page)[1],
                                      screen.shown(page)[0]))
    v.close()

    # -- 16. A Split View clone far away, the tab at p. 150 ----------------
    v, screen, landed = open_at(A, 150)
    clone = v.view.clone()
    clone.row_tops = LAID
    v.place(clone)
    v.sync_wanted()
    v.place(clone).goto(20)
    drawn(v)
    prefetched(v)
    t_write, t_land, ok = recompile(v, screen, landed, B)
    after = screen.since(t_land or 0)
    pages = sorted({p for _t, f in after for p in f})
    blank = [p for _t, f in after for p, (k, _h) in f.items()
             if k == "placeholder"]
    check("CL a clone's pages are kept too, and none goes blank",
          ok and PREVIOUS is not None and {19, 149} <= set(KEPT[0])
          and not blank and pages and {19, 149} <= set(pages),
          "kept %s, in sight %s, blank %s" % (KEPT[0], pages,
                                              sorted(set(blank))))
    v.close()
    # -- 17. No flash timer repeats (the review's F1, F2) -------------------
    v, screen, landed = open_at(A, 150)
    page = sorted(v._on_screen())[0]
    held = land_held(v, screen, landed, B)
    v.flash_at(page, (100.0, 300.0, 400.0, 312.0))
    v.close()
    held.release()
    time.sleep(0.5)
    sublime.drain()
    gens = []
    for _ in range(10):
        fire(V.FLASH_MS + 100)
        gens.append(v.flash_gen)
    pending = flash_timers(v)
    check("R1 a closed Viewer's held flash: gone, flash_gen stays, no timer",
          len(set(gens)) == 1 and not pending and v.flash is None,
          "flash_gen %s, pending %d, flash %r" % (gens, len(pending),
                                                  v.flash))
    sublime._delayed[:] = [t for t in sublime._delayed
                           if t not in pending]

    v, screen, landed = open_at(A, 150)
    prefetched(v)
    page = sorted(v._on_screen())[0]
    held = land_held(v, screen, landed, B)
    v.flash_at(page, (100.0, 300.0, 400.0, 312.0))
    half_write(B)
    tick(v, 5, 0.13)
    held.release()
    settle(lambda: not v.inflight, 10.0)
    tick(v, 3)
    g0 = v.flash_gen
    fire(60 * 1000)                         # a minute of the editor's clock
    ticks = v.flash_gen - g0
    check("R8 a flash held in `writing` ticks no timer and stays held",
          v.disk[0] == "writing" and v.sheet(page)[1] == PREVIOUS
          and ticks == 0 and v.flash is not None,
          "%s, %s, %d ticks in 60 s, flash %r" % (
              v.disk[0], v.sheet(page)[1], ticks, v.flash))
    del landed[:]
    replace(B)                              # the build ends
    tick(v, 5, 0.13)
    settle(lambda: landed, 30.0)
    drawn(v)
    w, h = v.layout.page_size(page)
    # The reload dropped the flash with the old text (_drop_text): the
    # forward search of the build's end would place a new one.
    check("R8b the build's end: the page drawn, nothing held, no timer",
          v.sheet(page)[1] == V.SHEET_RASTER and v.flash is None
          and not flash_timers(v),
          "sheet %s, flash %r, timers %d" % (v.sheet(page)[1], v.flash,
                                             len(flash_timers(v))))
    v.close()
    # -- 18. A held flash leaves with its page, never stands for good -------
    for way in ("scrolled away", "changed", "tint"):
        v, screen, landed = open_at(A, 150)
        prefetched(v)
        page = sorted(v._on_screen())[0]
        held = land_held(v, screen, landed, B)
        v.flash_at(page, (100.0, 300.0, 400.0, 312.0))
        fire(V.FLASH_MS + 100)              # its first timer: held, bare
        if way == "scrolled away":
            v.tab_place.goto(20)
            v.sync_wanted()
            v.evict()                       # before any delivery lands
            held.release()
            drawn(v)
        elif way == "changed":
            v.view.settings().set("always_prompt_for_file_reload", True)
            replace(A)
            tick(v, 5, 0.13)
            held.release()
            settle(lambda: not v.inflight, 10.0)
            tick(v, 3)
        else:
            # A new tint keeps the page (his decision 2026-12-12), so the
            # flash stays held and is drawn with the new page, as at a
            # landing (H7), then goes.
            tinted = new_tint(v)
            kept = (v.sheet(page)[1], v.flash is not None)
            held.release()
            drawn(v)
            check("R10t a new tint keeps the page and its held flash; the "
                  "flash comes with the new page", tinted
                  and kept == (PREVIOUS, True) and v.flash is not None
                  and v.sheet(page)[1] == V.SHEET_RASTER,
                  "tint moved %s, at the tint %s, then flash %r on %s" % (
                      tinted, kept, v.flash, v.sheet(page)[1]))
        fire(10 * V.FLASH_MS)
        check("R10 a held flash goes when its page leaves the previous build "
              "(%s)" % way, v.flash is None and not flash_timers(v)
              and v.sheet(page)[1] != PREVIOUS,
              "flash %r, timers %d, sheet %s" % (
                  v.flash, len(flash_timers(v)), v.sheet(page)[1]))
        v.close()
    # -- 19. A held flash on a page whose new render fails ------------------
    v, screen, landed = open_at(A, 150)
    page = sorted(v._on_screen())[0]
    held = land_held(v, screen, landed, B)
    v.flash_at(page, (100.0, 300.0, 400.0, 312.0))
    fire(V.FLASH_MS + 100)
    real = held.real

    def refusing(path, pages, *args, **kwargs):
        got = real(path, pages, *args, **kwargs)
        return {k: png for k, png in got.items() if k != page + 1}
    held.real = refusing
    held.release()
    backend.render = refusing
    settle(lambda: page in v.failed, 20.0)
    w, h = v.layout.page_size(page)
    shown_flash = any(b[-1] == v.bands_for(page)["flash"]
                      for b in v.page_bands(page, w, h)[0])
    fire(V.FLASH_MS + 100)
    backend.render = real
    check("R11 a held flash on a page that fails is shown on the failed "
          "sheet, then cleared", page in v.failed and shown_flash
          and v.flash is None,
          "failed %s, shown %s, flash %r" % (page in v.failed, shown_flash,
                                             v.flash))
    v.close()
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print()
print("FAILED: %s" % FAIL if FAIL else "all passed")
sys.exit(1 if FAIL else 0)

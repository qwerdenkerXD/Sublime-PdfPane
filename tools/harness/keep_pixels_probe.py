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
import sys
import tempfile
import time
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
from buffer_view import BufferView, RealPhantom, LAID
import PdfPane.core.viewer as V
import PdfPane.core.pdfpane as P
from PdfPane.core.renderer import detect_backend, PageAnnotation

sublime.Phantom = RealPhantom
FIX = os.environ.get("KP_FIX") or os.path.expanduser(
    "~/.claude-scratch/pdfpane/keep-pixels/fx")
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
A, B, C, D = (os.path.join(FIX, n + ".pdf") for n in "ABCD")
tmp = tempfile.mkdtemp(prefix="keep pixels ")       # a space, on purpose
doc = os.path.join(tmp, "the build.pdf")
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

        def recorded():
            adds = sublime.API["add_phantom"]
            t = time.monotonic()
            real()
            self.costs.append((t, time.monotonic() - t,
                               sublime.API["add_phantom"] - adds))
            self.record()
        v.apply_phantoms = recorded

    def mark_old(self):
        with self.v.cond:
            self.old = set(self.v.cache.values()) | set(self.v.stale.values())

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

    # -- 8. A tint change while the previous build shows drops it ---------
    v, screen, landed = open_at(A, 150)
    screen.mark_old()
    del landed[:]
    replace(B)
    v.last_stat = 0.0
    v.poll()
    settle(lambda: landed, 30.0)
    sublime.drain()
    had = dict(getattr(v, "previous", {}))
    v.invalidate()                      # what a new tint does (restyle)
    check("K13 a change of colour drops the previous build's pixels",
          not getattr(v, "previous", {}), "had %d" % len(had))
    v.close()
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print()
print("FAILED: %s" % FAIL if FAIL else "all passed")
sys.exit(1 if FAIL else 0)

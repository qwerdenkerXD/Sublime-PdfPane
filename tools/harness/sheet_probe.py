"""C6: a page's bands come with its picture (spec c6/design.md, rows
c6-1..c6-7, c6-9 and c6-10; c6-8 is tests/test_wiring.py).

The rule (his "6. ok" and "yes to both", 2026-11-24): the placeholder carries
only the flash, the click test's bands and the pending marks. Every other band
and anchor -- the hits, Find All's preview band, the annotations' and the
links' anchors -- comes with the page's sheet: a raster, a stretched raster or
the failed sheet (Viewer.sheet, Viewer.bands_held).

Over the harness's one fake of the buffer's phantoms (pages_fixture.make, as
trusted_probe). A page is put in a sheet by writing `cache`, `stale` or
`failed` and dropping its memo, as the product's writers do, or by the
writers themselves (deliver, evict, set_zoom, a page appearance, _drop_rasters,
flush_pending). The reads gate is closed through the product only:
`_enter(declined.WRITING, ...)` and `_pause()`, with `_next_batch()` proving
no raster can come.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 sheet_probe.py
"""
import contextlib
import io
import os
import re
import sys
import traceback
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import PdfPane.core.viewer as V
import PdfPane.core.pdfpane as P
from PdfPane.core import declined, listing, pdftext
from PdfPane.core.renderer import PageAnnotation
from pages_fixture import raster, make, Calls, Session, hits_on, memo_stale

FAIL = []


def check(label, ok, detail=""):
    print("%-72s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


PROBE_HREF = "pdfpane:probe/"
ANCHOR = '<a href="%s"' % V.CLICK_HREF
NOTE = "c6 annot note"


def put(v, page, kind):
    """Put `page` in sheet `kind`, its memo dropped as the writers do."""
    v.cache.pop(page, None)
    v.stale.pop(page, None)
    v.failed.discard(page)
    if kind == V.SHEET_RASTER:
        v.cache[page] = raster("R", page)
    elif kind == V.SHEET_STRETCHED:
        v.stale[page] = raster("S", page)
    elif kind == V.SHEET_FAILED:
        v.failed.add(page)
    v._html.pop(page, None)


def link_on(page, top=80.0):
    return types.SimpleNamespace(page=page, box=(60.0, top, 300.0, top + 16.0),
                                 target=5, uri=None)


def annot_on(page, obj=12):
    return PageAnnotation(page, "Text", [(70.0, 600.0, 200.0, 620.0)],
                          contents=NOTE, obj=obj)


def carry(v, pages, search=True):
    """Every page in `pages` carries 2 hits, an annotation with text and a
    link (the state page_bands reads, set as the deliveries leave it)."""
    if search:
        v.search = v.search or Session()
        for page in pages:
            v.text_rects[page] = (595.0, hits_on(page, 2, top=300.0))
    v.annots_by_page = dict(v.annots_by_page)
    v.links_by_page = dict(v.links_by_page)
    for page in pages:
        v.annots_by_page[page] = [annot_on(page, obj=12 + page)]
        v.links_by_page[page] = [link_on(page)]
    for page in pages:
        v._html.pop(page, None)


def kinds(v, page):
    """What page_bands gives `page`, by kind: src for the painted ones, href
    for the anchors, the title for the annotation / link split."""
    w, h = v.layout.page_size(page)
    bands, hrefs, titles = v.page_bands(page, w, h)
    found = {"flash": 0, "probe": 0, "hit": 0, "pending": 0, "annot": 0,
             "link": 0, "pending_titled": 0}
    for band, href, title in zip(bands, hrefs, titles):
        src = band[-1]
        if href and href.startswith(PROBE_HREF):
            found["probe"] += 1
        elif href == V.CLICK_HREF:
            found["annot" if NOTE in (title or "") else "link"] += 1
        elif src == v.bands["flash"]:
            found["flash"] += 1
        elif src in (v.bands["all"], v.bands["current"]):
            found["hit"] += 1
        elif src in (v.bands["pending"], v.bands["removing"]):
            found["pending"] += 1
            if title and ("not saved yet" in title or "REMOVED" in title
                          or "edited note" in title):
                found["pending_titled"] += 1
    return found


def anchors(v, page):
    """(CLICK_HREF anchors, probe anchors) in the page's html now."""
    v._html.pop(page, None)
    html = v.html(page)
    return html.count(ANCHOR), html.count('<a href="%s' % PROBE_HREF)


def pushed(v, page):
    """The shared fake's content at the page's line: what is on screen."""
    point = v.view.text_point(page, 0)
    got = [content for at, content in v.view.phantoms_of("pdfpane")
           if at == point]
    return got[0] if len(got) == 1 else None


def hit_bands(html):
    return html.count(V.LIGHT_PAPER_BANDS["all"]) + html.count(
        V.LIGHT_PAPER_BANDS["current"])


def row(label, body):
    try:
        body()
    except Exception:
        check(label + ": ran", False, traceback.format_exc().splitlines()[-1])
        traceback.print_exc()


# -- c6-1 the matrix --------------------------------------------------------
# Pages 0-3: raster / stretched / failed / placeholder, each carrying every
# kind. Reverts: the `held` test removed; each exemption removed in turn
# (flash, probe, pending); `failed` treated as held.

def c6_1():
    v = make(8, resident=0)
    for page, kind in enumerate((V.SHEET_RASTER, V.SHEET_STRETCHED,
                                 V.SHEET_FAILED, V.SHEET_PLACEHOLDER)):
        put(v, page, kind)
    carry(v, range(4))
    for page in range(4):
        add = PageAnnotation(page, "Highlight", [(70.0, 400.0, 240.0, 412.0)],
                             obj=0)
        add.serial = "c6-%d" % page
        gone = PageAnnotation(page, "Square", [(70.0, 430.0, 240.0, 442.0)],
                              contents="old square", obj=40 + page)
        noted = PageAnnotation(page, "Text", [(70.0, 460.0, 90.0, 480.0)],
                               contents="old note", obj=50 + page)
        v.pending.extend([V.PendingMark("add", add),
                          V.PendingMark("remove", gone, base="old square"),
                          V.PendingMark("note", noted, text="new note",
                                        base="old note")])
    names = ["raster", "stretched", "failed", "placeholder"]
    for page in range(4):
        # The single ones -- the flash, the probe, the preview, the cursor --
        # all on this page for this pass.
        v.flash = (page, (40.0, 60.0, 300.0, 72.0))
        v.probe = (page, [((150.0, 250.0, 450.0, 280.0), "probe")])
        v._previewed = ("c6-list", page, 595.0, [(60.0, 500.0, 220.0, 512.0)])
        v.search.cursor = (page, 1)
        got = kinds(v, page)
        click, probe = anchors(v, page)
        sheet = v.sheet(page)[1]
        if page == 3:
            ok = (got == {"flash": 1, "probe": 1, "hit": 0, "pending": 3,
                          "annot": 0, "link": 0, "pending_titled": 3}
                  and click == 0 and probe == 1)
            what = ("only the flash, the probe band with its anchor and the "
                    "three marks; 0 hits, 0 CLICK_HREF")
        else:
            ok = (got == {"flash": 1, "probe": 1, "hit": 3, "pending": 3,
                          "annot": 1, "link": 1, "pending_titled": 3}
                  and click == 2 and probe == 1)
            what = "every kind, as master"
        check("c6-1 %s page: %s" % (names[page], what),
              ok and sheet == names[page],
              "sheet %s, %r, anchors %d, probe anchors %d"
              % (sheet, got, click, probe))
    v.close()


row("c6-1", c6_1)


# -- c6-2 with the raster's push --------------------------------------------
# A placeholder page with hits and a link gets its raster through deliver():
# in that same push its phantom carries the bands and the anchor; the push is
# trusted, 1 add and 1 erase. Revert: deliver's _html.pop(page).

def c6_2():
    v = make(12, resident=4)
    page = 6
    carry(v, [page])
    v.apply_phantoms()
    before = pushed(v, page)
    calls = Calls()
    v.deliver(v.generation, v.width, v.invert, v.tint, [page],
              {page: raster("D", page)}, None)
    got = calls()
    after = pushed(v, page)
    check("c6-2 before its raster: the placeholder bare (0 bands, 0 anchors)",
          before is not None and hit_bands(before) == 0
          and before.count(ANCHOR) == 0,
          "hits %d, anchors %d" % (hit_bands(before or ""),
                                   (before or "").count(ANCHOR)))
    check("c6-2 the raster's push carries the hit bands and the anchors",
          after is not None and raster("D", page) in after
          and hit_bands(after) == 2 and after.count(ANCHOR) == 2,
          "hits %d, anchors %d" % (hit_bands(after or ""),
                                   (after or "").count(ANCHOR)))
    check("c6-2 that push is trusted: the canary alone, 1 add, 1 erase",
          got["queries"] == [1] and got["add_phantom"] == 1
          and got["erase"] == 1 and got["update"] == 0, repr(got))
    v.close()


row("c6-2", c6_2)


# -- c6-3 gone with the eviction --------------------------------------------
# A raster page with hits and a link is evicted (budget 0, outside _ranges):
# the next push draws it bare. The same for a stretched page. Reverts: evict's
# memo pops, one at a time.

def evict(v):
    V.settings().set("cache_budget_mb", 0)
    V.forget_tick_settings()   # the settings' change event (C1)
    try:
        v.evict()
    finally:
        V.settings().erase("cache_budget_mb")
        V.forget_tick_settings()   # the settings' change event (C1)


def c6_3():
    v = make(12, resident=0)
    v.tab_place.visible = (0, 1)
    v._ranges = [(0, 1)]
    put(v, 0, V.SHEET_RASTER)
    put(v, 6, V.SHEET_RASTER)
    put(v, 8, V.SHEET_STRETCHED)
    carry(v, [6, 8])
    v.apply_phantoms()
    full = [pushed(v, p) for p in (6, 8)]
    evict(v)
    v.apply_phantoms()
    for page, was, name in zip((6, 8), full, ("raster", "stretched")):
        now = pushed(v, page)
        check("c6-3 a %s page evicted: drawn bare at the next push" % name,
              hit_bands(was) == 2 and was.count(ANCHOR) == 2
              and v.sheet(page)[1] == V.SHEET_PLACEHOLDER
              and now is not None and hit_bands(now) == 0
              and now.count(ANCHOR) == 0,
              "sheet %s, before %d/%d, after %d/%d"
              % (v.sheet(page)[1], hit_bands(was), was.count(ANCHOR),
                 hit_bands(now or ""), (now or "").count(ANCHOR)))
    v.close()


row("c6-3", c6_3)


# -- c6-4 a zoom keeps them -------------------------------------------------
# set_zoom with pages 0-3 resident, visible (0, 1): 0-2 stretched with their
# bands at the new size, 3 a placeholder drawn bare. Then the reads gate
# closed through the product (_enter WRITING; a second arm _pause): every
# drawn page keeps its bands (_all_rasters), a failed page goes bare (8.1's
# declared P-F2 half). Reverts: stretched treated as held; the gate closed by
# a bare `reads_open = False` (the row must not pass for a state that cannot
# occur: reading_state() is asserted).

def band_x(v, page):
    w, h = v.layout.page_size(page)
    bands = v.page_bands(page, w, h)[0]
    hits = [b for b in bands if b[-1] in (v.bands["all"], v.bands["current"])]
    return w, (hits[0][0], hits[0][2]) if hits else None


def c6_4_open():
    v = make(8, resident=4)
    v.tab_place.visible = (0, 1)
    v._ranges = [(0, 1)]
    carry(v, range(4))
    v.apply_phantoms()
    before = {p: band_x(v, p) for p in range(4)}
    v.set_zoom(1.5)
    sheets = [v.sheet(p)[1] for p in range(4)]
    after = {p: band_x(v, p) for p in range(4)}
    scaled = True
    for page in range(3):
        (w0, x0), (w1, x1) = before[page], after[page]
        ratio = float(w1) / w0
        scaled = scaled and x0 is not None and x1 is not None and w1 != w0 \
            and abs(x1[0] - x0[0] * ratio) <= 2 and abs(x1[1] - x0[1] * ratio) <= 2
    shown = [pushed(v, p) for p in range(4)]
    check("c6-4 zoom, reads open: pages 0-2 stretched keep their bands, "
          "scaled to the new width",
          sheets[:3] == [V.SHEET_STRETCHED] * 3 and scaled
          and all(hit_bands(s) == 2 and s.count(ANCHOR) == 2
                  for s in shown[:3]),
          "sheets %s, before %s, after %s" % (sheets, before, after))
    check("c6-4 zoom, reads open: page 3 is a placeholder, drawn bare",
          sheets[3] == V.SHEET_PLACEHOLDER and hit_bands(shown[3]) == 0
          and shown[3].count(ANCHOR) == 0,
          "sheet %s, hits %d, anchors %d" % (sheets[3], hit_bands(shown[3]),
                                             shown[3].count(ANCHOR)))
    v.close()


def close_gate(v, how):
    if how == "writing":
        v._enter(declined.WRITING, v.disk[1])
    else:
        v._pause()


def no_raster_can_come(v, page):
    """The gate is closed through the product: the state says so, and the
    page wanted is not batched."""
    v.wanted[:] = [page]
    with v.cond:
        batch = v._next_batch()
    return batch == [] and v.reading_state() is not None, \
        "reading_state %r, batch %r" % (v.reading_state(), batch)


def c6_4_closed(how):
    v = make(8, resident=4)
    v.tab_place.visible = (0, 1)
    v._ranges = [(0, 1)]
    put(v, 4, V.SHEET_FAILED)
    carry(v, range(5))
    v.apply_phantoms()
    close_gate(v, how)
    closed, detail = no_raster_can_come(v, 5)
    check("c6-4 (%s) the gate is closed: no raster can come" % how, closed,
          detail)
    v.set_zoom(1.5)
    sheets = [v.sheet(p)[1] for p in range(5)]
    shown = [pushed(v, p) for p in range(5)]
    check("c6-4 (%s) zoom with reads closed: every drawn page stretched, "
          "keeping its bands" % how,
          sheets[:4] == [V.SHEET_STRETCHED] * 4
          and all(hit_bands(s) == 2 and s.count(ANCHOR) == 2
                  for s in shown[:4]),
          "sheets %s, hits %s" % (sheets, [hit_bands(s) for s in shown]))
    check("c6-4 (%s) and the failed page goes bare (declared, 8.1)" % how,
          sheets[4] == V.SHEET_PLACEHOLDER and hit_bands(shown[4]) == 0
          and shown[4].count(ANCHOR) == 0,
          "sheet %s, hits %d, anchors %d" % (sheets[4], hit_bands(shown[4]),
                                             shown[4].count(ANCHOR)))
    v.close()


row("c6-4 open", c6_4_open)
row("c6-4 writing", lambda: c6_4_closed("writing"))
row("c6-4 paused", lambda: c6_4_closed("paused"))


# -- c6-5 the memo audit ----------------------------------------------------
# The fixture's pages carry hits, links and annotations; after each sheet
# writer every memo equals a fresh build. Reverts (spot): evict's stale
# branch, the `lost` loop, click_test's old-page repaint.

def save_marks(v):
    """flush_pending as a plain save runs it, the file's half faked: the
    write answers that nothing was booked, and the read-back is not started.
    What runs is its own pop of the saved pages' rasters."""
    real = V.write_pending
    done = types.SimpleNamespace(records=[], changed=set(), added={},
                                 removed=set(),
                                 sent={"remove": [], "edit": [], "add": []})
    V.write_pending = lambda *a, **k: (len(v.pending), [], [], done)
    v.backend.check_document = lambda target: None
    v._check_tool = lambda: None        # the tool's half too (R-TOOLSAVE)
    v.stat = lambda **k: None
    v.start_annots = lambda: None
    v._orphan = lambda done: None
    v.view.set_scratch = lambda flag: None
    try:
        return v.flush_pending()
    finally:
        V.write_pending = real


def c6_5():
    v = make(16, resident=12)
    v.tab_place.visible = (0, 3)
    v._ranges = [(0, 3)]
    carry(v, range(16))
    v.apply_phantoms()
    mark = PageAnnotation(2, "Highlight", [(70.0, 400.0, 240.0, 412.0)], obj=0)
    mark.serial = "c6-5"

    def deliver_raster(v):
        v.deliver(v.generation, v.width, v.invert, v.tint, [13],
                  {13: raster("D", 13)}, None)

    def deliver_lost(v):
        v.deliver(v.generation, v.width, v.invert, v.tint, [14], {}, None)

    def evict_raster(v):
        evict(v)

    def evict_stretched(v):
        v.stale[9] = raster("S", 9)
        v._html.pop(9, None)
        v.apply_phantoms()
        evict(v)

    def flush(v):
        put(v, 2, V.SHEET_RASTER)
        v.pending.append(V.PendingMark("add", mark))
        v.apply_phantoms()
        written = save_marks(v)
        if written != 1 or v.pending or 2 in v.cache:
            raise AssertionError("flush_pending did not reach its pop: "
                                 "%r, pending %r" % (written, v.pending))

    def click_a(v):
        v.tab_place.visible = (1, 3)
        v.click_test()

    def click_b(v):
        v.tab_place.visible = (2, 3)
        v.click_test()

    def appearance_invert(v):
        """The page appearance "invert", through the setting (hue rev3)."""
        V.settings().set(V.APPEARANCE_SETTING, "invert")
        try:
            v.restyle()
        finally:
            V.settings().erase(V.APPEARANCE_SETTING)

    writers = [("deliver (raster)", deliver_raster),
               ("deliver (lost)", deliver_lost),
               ("evict (raster)", evict_raster),
               ("evict (stretched)", evict_stretched),
               ("set_zoom", lambda v: v.set_zoom(1.25)),
               ("a page appearance", appearance_invert),
               ("_drop_rasters", lambda v: v._drop_rasters()),
               ("flush_pending's pop", flush),
               ("click_test on page A", click_a),
               ("click_test on page B", click_b)]
    for name, writer in writers:
        before = {p: v.sheet(p)[1] for p in range(16)}
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                writer(v)
            sublime.drain()
            v.apply_phantoms()
            stale = memo_stale(v)
            error = None
        except Exception:
            stale, error = None, traceback.format_exc().splitlines()[-1]
        moved = sorted(p for p in range(16) if v.sheet(p)[1] != before[p])
        check("c6-5 after %s: every memo == a fresh build" % name,
              error is None and stale == [],
              error or "stale %s, sheets moved %s" % (stale, moved[:8]))
    v.close()


row("c6-5", c6_5)


# -- c6-6 the links push ----------------------------------------------------
# 1,321 pages, 12 resident; _deliver_links gives 1,212 pages links, 10 of
# them resident: the push redraws exactly those 10. Revert: the `held` test
# (master redraws 1,212).

def c6_6():
    v = make(1321, resident=12)
    linked = [p for p in range(1321) if p not in (3, 7)][:1212]
    resident = [p for p in linked if p in v.cache]
    calls = Calls()
    v._deliver_links([link_on(p) for p in linked], None)
    got = calls()
    check("c6-6 1,212 pages get links, %d resident: %d adds, %d erases, the "
          "canary the only query" % (len(resident), len(resident),
                                     len(resident)),
          len(linked) == 1212 and len(resident) == 10
          and got["add_phantom"] == 10 and got["erase"] == 10
          and got["queries"] == [1] and got["update"] == 0, repr(got))
    v.close()


row("c6-6", c6_6)


# -- c6-7 the cap note ------------------------------------------------------
# A placeholder page with 600 hits, delivered through _deliver_hits; a find
# step lands on it: the cap's note in listing's form (cap_note: "(at most 500
# of that page's 600 marked)" in the short form). The same with the gate
# closed through the product; reopened, the raster arrives: 500 bands, the
# line unchanged. Reverts: _cursor_line reading _hits_capped; the old words.

def CAP(hits):
    return listing.cap_note(V.MAX_HIT_BANDS, hits)


def deliver_hits(v, page, count):
    v._deliver_hits([page], {page: (595.0, list(range(count)),
                                    hits_on(page, count, top=40.0, step=1.2),
                                    None)}, None)


def step_onto(v, page, ordinal):
    """A find step, as the walk makes it: the line, then the repaint."""
    line = v._set_cursor((page, ordinal))
    v.reveal_hit(page, ordinal)
    return line


def c6_7(how):
    v = make(12, resident=4)
    v.search = pdftext.SearchSession("node", 12)
    page = 8
    deliver_hits(v, page, 600)
    if how:
        close_gate(v, how)
        closed, detail = no_raster_can_come(v, page)
        check("c6-7 (%s) the gate is closed: no raster can come" % how,
              closed, detail)
    line = step_onto(v, page, 3)
    shown = pushed(v, page)
    check("c6-7 %s a find step onto a placeholder with 600 hits: the line "
          "ends with the cap" % (how or "open:"),
          line.endswith(CAP(600)) and v.sheet(page)[1] == V.SHEET_PLACEHOLDER
          and hit_bands(shown) == 0, "%r, %d bands up" % (line,
                                                          hit_bands(shown)))
    if how:
        v._enter(declined.CLAIMED, v.disk[1])
        v.wanted[:] = [page]
        with v.cond:
            batch = v._next_batch()
            v.inflight.discard(page)
        check("c6-7 (%s) reopened: the page is batched again" % how,
              batch == [page], repr(batch))
    v.deliver(v.generation, v.width, v.invert, v.tint, [page],
              {page: raster("D", page)}, None)
    shown = pushed(v, page)
    check("c6-7 %s the raster arrives: %d hit bands drawn, the line "
          "unchanged" % (how or "open:", V.MAX_HIT_BANDS),
          hit_bands(shown) == V.MAX_HIT_BANDS and v._cursor_line() == line,
          "%d bands, %r" % (hit_bands(shown), v._cursor_line()))
    v.close()


def c6_7_more():
    v = make(12, resident=12)
    v.search = pdftext.SearchSession("node", 12)
    deliver_hits(v, 2, 600)
    deliver_hits(v, 5, 400)
    line = step_onto(v, 2, 0)
    check("c6-7 the same words on a raster page", line.endswith(CAP(600)),
          line)
    line = step_onto(v, 5, 0)
    check("c6-7 a page with 400 hits gets no note",
          "marked)" not in line
          and ("(page 6)" in line or "page 6," in line),
          line)
    v.close()


row("c6-7 open", lambda: c6_7(None))
row("c6-7 writing", lambda: c6_7("writing"))
row("c6-7 paused", lambda: c6_7("paused"))
row("c6-7 more", c6_7_more)


# -- c6-9 the self-check line -----------------------------------------------
# The line PdfPaneSynctexStatusCommand._collect builds, driven against the
# harness Viewer. Revert: `page in viewer.cache` in the code the command runs
# (stretched says "no raster yet").

LINE = re.compile(r"page (\d+)\s+(\d+) anchor\(s\) on screen.*?of the page"
                  r"(.*)$")


def c6_9():
    v = make(8, resident=0)
    v.tab_place.visible = (0, 4)
    v._ranges = [(0, 4)]
    for page, kind in enumerate((V.SHEET_RASTER, V.SHEET_STRETCHED,
                                 V.SHEET_FAILED)):
        put(v, page, kind)
    carry(v, [0, 1, 2, 3], search=False)
    v.apply_phantoms()
    v.sync_usable = lambda: True
    v.view.is_scratch = lambda: False
    texts = []
    command = P.PdfPaneSynctexStatusCommand(sublime.active_window())
    command._show = texts.append
    with contextlib.redirect_stdout(io.StringIO()):
        command._collect(v.view)
    sublime.drain()
    said = {}
    for text in texts:
        for line in text.splitlines():
            got = LINE.search(line)
            if got:
                said[int(got.group(1)) - 1] = (int(got.group(2)),
                                               got.group(3))
    want = {0: (2, ""), 1: (2, ""), 2: (2, "  (failed)"),
            3: (0, "  (no raster yet -- links and notes come with it)"),
            4: (0, "  (no raster yet)")}
    check("c6-9 the self-check: raster and stretched say nothing, failed "
          "'(failed)', held pages what is to come",
          said == want, repr(said))
    v.close()


row("c6-9", c6_9)


# -- c6-10 the click test on a placeholder ----------------------------------
# The current page is a placeholder with hits, a link and an annotation:
# click_test's bands and their anchors at once, no CLICK_HREF and no hit band;
# the raster brings those in the same push. A second click_test on another
# page rebuilds the first without probe bands. Reverts: the probe exemption;
# click_test's old-page repaint.

def c6_10():
    v = make(12, resident=0)
    v.tab_place.visible = (0, 1)
    v._ranges = [(0, 1)]
    carry(v, [0, 5])
    v.apply_phantoms()
    with contextlib.redirect_stdout(io.StringIO()):
        v.click_test()
    shown = pushed(v, 0)
    check("c6-10 click_test on a placeholder: its band and anchor at once, "
          "no link/annotation anchor, no hit band",
          v.sheet(0)[1] == V.SHEET_PLACEHOLDER
          and shown.count('<a href="%s0/0"' % PROBE_HREF) == 1
          and shown.count(ANCHOR) == 0 and hit_bands(shown) == 0,
          "probe %d, anchors %d, hits %d"
          % (shown.count(PROBE_HREF), shown.count(ANCHOR),
             hit_bands(shown)))
    v.deliver(v.generation, v.width, v.invert, v.tint, [0],
              {0: raster("D", 0)}, None)
    shown = pushed(v, 0)
    check("c6-10 its raster arrives: the anchors and hit bands join in that "
          "push, the probe band kept",
          shown.count(ANCHOR) == 2 and hit_bands(shown) == 2
          and shown.count(PROBE_HREF) == 1,
          "probe %d, anchors %d, hits %d"
          % (shown.count(PROBE_HREF), shown.count(ANCHOR),
             hit_bands(shown)))
    v.tab_place.visible = (5, 6)
    v._ranges = [(5, 6)]
    with contextlib.redirect_stdout(io.StringIO()):
        v.click_test()
    first, second = pushed(v, 0), pushed(v, 5)
    check("c6-10 a second click_test on another page: the first rebuilt "
          "without any probe band",
          first.count(PROBE_HREF) == 0 and v._html[0].count(PROBE_HREF) == 0
          and second.count('<a href="%s5/0"' % PROBE_HREF) == 1,
          "first %d, second %d" % (first.count(PROBE_HREF),
                                   second.count(PROBE_HREF)))
    v.close()


row("c6-10", c6_10)


print()
print("RESULT: %s" % ("PASS" if not FAIL else "FAIL -- " + ", ".join(FAIL)))
sys.exit(1 if FAIL else 0)

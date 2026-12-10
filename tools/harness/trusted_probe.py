"""apply_phantoms' trusted path, the bulk, the close by key, and the
activation that keeps the memo (the apply_phantoms CPU fix, Round 2 B-1..B-7,
2026-11-23): rows ap1-ap3, ap5-ap9, ap6b-ap6d, ap8b, ap11 and ap12.

Over the harness's one fake of the BUFFER's phantoms (sublime.ViewPhantoms
via buffer_view.BufferView: an id is the buffer's, erase_phantoms is
buffer-wide, an edit moves the phantoms) and Sublime's own PhantomSet. A
push's queries are counted by id (sublime.QUERIES): the trusted path asks
ONE id, the last page's (the canary), and never calls PhantomSet.update;
the full path is PhantomSet.update, its one query of every id.

CHECK (`drawn`), per SLOT since the drawn window (2026-12-02; it was per
page while every page was a phantom): the slots cover every page exactly
once, in order -- a drawn page, or a spacer for its whole block -- and the
buffer holds exactly one phantom of the key "pdfpane" per slot, at its line
start read from the buffer now (a spacer's: its block's first line),
holding the pushed html, which is the page's html for a page and the
spacer of its pushed height for a spacer.

ap12 is the differential: a MASTER Viewer (43c4175's apply_phantoms, close,
_erase_through_the_buffer and refresh_placeholder, kept below as source) and
the build's, driven through one script, each over a buffer of its own; after
every step the multiset {(point, content)} of the key's phantoms is the same
in both. What a page shows is master's.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 trusted_probe.py
"""
import os
import sys
import textwrap
import traceback
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import PdfPane.core.viewer as V
from PdfPane.core.renderer import PageAnnotation
from pages_fixture import (raster, make, change, Calls, Session, hits_on,
                           memo_stale)

FAIL = []


def check(label, ok, detail=""):
    print("%-70s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


def shown(view, key="pdfpane"):
    """[(point, content)] of the key's phantoms in the buffer, sorted."""
    return view.phantoms_of(key)


def pages_of(v, slot):
    """The pages a slot stands for: its page, or its spacer's block."""
    if slot[0] == "page":
        return [slot[1]]
    first = slot[1] * V.DRAW_BLOCK
    return list(range(first, min(v.n_pages(), first + V.DRAW_BLOCK)))


def drawn(v):
    """CHECK: the slots cover the pages once, in order; one phantom of the
    key per slot, at its line start, holding the pushed html (== the page's
    html, or the spacer of its pushed height)."""
    n = v.n_pages()
    slots = v._slots
    if v._pushed is None or slots is None or len(v._pushed) != len(slots):
        return False, "nothing pushed"
    covered = [page for slot in slots for page in pages_of(v, slot)]
    if covered != list(range(n)):
        return False, "the slots cover %d of %d pages" % (len(covered), n)
    want = sorted((v.view.text_point(pages_of(v, slot)[0], 0), html)
                  for slot, html in zip(slots, v._pushed))
    got = shown(v.view)
    same = all(html == (v.html(slot[1]) if slot[0] == "page" else
                        spacer_of(v, slot[1]))
               for slot, html in zip(slots, v._pushed))
    return got == want and same, "%d of the key for %d slots (%d pages)%s" % (
        len(got), len(slots), n, "" if same else ", pushed != html")


def spacer_of(v, k):
    """Block k's spacer at its pushed height, built afresh: its sheets
    (SPACER_SHEETS) or the empty one."""
    px = v._spacer_px[k]
    return v._block_sheets(k, px) if V.SPACER_SHEETS else V.overlay.spacer(px)


def page_slots(v):
    """(record index, page) of every drawn page."""
    return [(j, slot[1]) for j, slot in enumerate(v._slots)
            if slot[0] == "page"]


def ids_ok(v):
    record = v.page_record()
    return record is not None and all(p.id is not None for p in record)


def watch_eraser(v):
    """What each call of the eraser returned, on v.erased."""
    real = v._erase_through_the_buffer
    v.erased = []

    def eraser():
        answer = real()
        v.erased.append(answer)
        return answer
    v._erase_through_the_buffer = eraser


def raising_add(view, at):
    """view.add_phantom raising at its `at`-th call from now (0-based)."""
    real = view.add_phantom
    count = [0]

    def add(*args, **kwargs):
        count[0] += 1
        if count[0] - 1 == at:
            raise RuntimeError("add_phantom raised (probe)")
        return real(*args, **kwargs)
    view.add_phantom = add
    return lambda: view.__dict__.pop("add_phantom", None)


def other_width(v, width=700):
    """apply_width to `width`: every page's size moves."""
    v.target_width = lambda: width
    v.apply_width()


# -- ap1: a delivery takes the trusted path ---------------------------------
# Revert Part 1 (no trusted path): the push queries every id.

for n in (338, 1000):
    v = make(n)
    calls = Calls()
    change(v, 5)
    v.apply_phantoms()
    got = calls()
    check("ap1 %d pages, one page delivered: the canary alone, 1 add, 1 erase"
          % n, got["queries"] == [1] and got["add_phantom"] == 1
          and got["erase"] == 1 and got["update"] == 0
          and got["erase_phantoms"] == 0, repr(got))
    ok, detail = drawn(v)
    check("ap1 %d pages: every page at its point, holding its html" % n, ok,
          detail)

# -- ap2: rebuilt identical draws nothing -----------------------------------
# Revert: the `!=` after `is` (every page differs: n adds).

v = make(338)
calls = Calls()
v._html.clear()
v.apply_phantoms()
got = calls()
check("ap2 every memo rebuilt identical: the canary alone, nothing drawn",
      got["queries"] == [1] and got["add_phantom"] == 0 and got["erase"] == 0
      and got["erase_phantoms"] == 0 and got["update"] == 0, repr(got))
# Per drawn page (the drawn window): the first block is drawn, the rest
# are spacers, whose memo is not the page's.
check("ap2 and _pushed is the new list",
      all(v._pushed[j] is v._html[i] for j, i in page_slots(v))
      and len(page_slots(v)) == V.DRAW_BLOCK)

# -- ap3: a rewrite takes the full path, the next delivery the trusted ------

v = make(338)
v.write_buffer()
calls = Calls()
v.apply_phantoms()
got = calls()
# One query of every SLOT's id (every page's while each page was one).
check("ap3 write_buffer then a push: the full path (one query of every slot)",
      got["update"] == 1 and got["queries"] == [len(v._slots)]
      and len(v._slots) < 338,
      "%r, adds %d" % (got["queries"], got["add_phantom"]))
ok, detail = drawn(v)
check("ap3 and every page at its point", ok, detail)
calls = Calls()
change(v, 7)
v.apply_phantoms()
got = calls()
check("ap3 the next delivery is trusted again",
      got["queries"] == [1] and got["update"] == 0, repr(got))
ok, detail = drawn(v)
check("ap3 and every page at its point", ok, detail)

# -- ap5: the eraser run for another Viewer of the buffer -------------------
# A twin (two Viewers on one buffer, which NO-TWIN keeps out; savenet row 246
# makes one the same way): one erases the key through the buffer, the other
# must push every page again. Revert: the eraser's `other._pushed = None`.

a = make(40)
b = make(40, view=a.view.clone())
calls = Calls()
a._erase_through_the_buffer()
sublime.drain()
got = calls()
ok, detail = drawn(b)
check("ap5 the other Viewer pushes every page again (the full path)",
      ok and got["update"] == 1 and 40 in got["queries"],
      "%s, %r adds %d" % (detail, got["queries"], got["add_phantom"]))
a.close(), b.close()

# -- ap6: the record one short of n -----------------------------------------
# The FIRST entry removed (and its phantom erased), so the canary on the
# last page still holds and only the length check stops the trusted diff.
# Revert: the length check (the diff runs on a shifted record).

v = make(338)
record = v.page_record()
first = record.pop(0)
v.view.phantom_store().at.pop(first.id, None)
v.view.phantom_store().info.pop(first.id, None)
calls = Calls()
change(v, 9)
try:
    v.apply_phantoms()
    raised = None
except Exception as error:
    raised = error
got = calls()
check("ap6 a record one short (the first entry gone): the full path",
      raised is None and got["update"] == 1, "%r %r" % (raised, got))
ok, detail = drawn(v)
check("ap6 and every page at its point", ok, detail)

# -- ap6b / ap6c: a drop or a collapse behind the Viewer --------------------
# Every phantom of the key erased (ap6b), or moved to point 0 (ap6c, what
# Sublime's read does with 20,000 up), the size kept; one page delivered.
# Revert: the canary (_last_page_holds always True) -> 1 of 338.

for label, act in (
        ("ap6b every phantom of the key erased behind the Viewer",
         lambda store, pid: (store.at.pop(pid, None),
                             store.info.pop(pid, None))),
        ("ap6c every phantom of the key collapsed to point 0",
         lambda store, pid: store.at.__setitem__(pid, 0))):
    v = make(338)
    store = v.view.phantom_store()
    for pid in [i for i, info in store.info.items() if info[0] == "pdfpane"]:
        act(store, pid)
    change(v, 7)
    v.apply_phantoms()
    ok, detail = drawn(v)
    check(label + ": one delivery puts all back", ok, detail)

# -- ap6d: a PhantomSet without a list `phantoms` (INV-5) -------------------
# Revert: the accessor's type check (the trusted path writes into a tuple).


class TupleSet(sublime.PhantomSet):
    """A build whose set keeps its phantoms in a tuple."""

    def update(self, new):
        sublime.PhantomSet.update(self, new)
        self.phantoms = tuple(self.phantoms)


class HiddenSet(sublime.PhantomSet):
    """A build whose set has no attribute `phantoms` at all."""

    def __init__(self, view, key):
        self.__dict__["_held"] = []
        self.view, self.key = view, key

    def __getattribute__(self, name):
        if name == "phantoms":
            raise AttributeError(name)
        return object.__getattribute__(self, name)

    def update(self, new):
        real = sublime.PhantomSet(self.view, self.key)
        real.phantoms = self.__dict__["_held"]
        real.update(new)
        self.__dict__["_held"] = real.phantoms


for kind in (TupleSet, HiddenSet):
    v = make(30, write=False)
    v.ps = kind(v.view, "pdfpane")
    v.write_buffer()
    raised = []
    paths = []
    for page in (None, 3, 4):
        if page is not None:
            change(v, page)
        calls = Calls()
        try:
            v.apply_phantoms()
        except Exception as error:
            raised.append(repr(error))
        got = calls()
        paths.append("full" if got["update"] == 1 else
                     "trusted" if got["queries"] == [1] else "none")
    ok, detail = drawn(v)
    check("ap6d %s: every push the full path, nothing raised"
          % kind.__name__, paths == ["full"] * 3 and not raised and ok,
          "%s %s %s" % (paths, raised, detail))
    held = v.ps.__dict__.get("_held") if kind is HiddenSet else v.ps.phantoms
    held_before = (held, len(held))
    watch_eraser(v)
    calls = Calls()
    v.close()
    got = calls()
    held = v.ps.__dict__.get("_held") if kind is HiddenSet else v.ps.phantoms
    check("ap6d %s: close makes ONE erase_phantoms, the set left untouched"
          % kind.__name__, got["erase_phantoms"] == 1
          and (held, len(held)) == held_before and not shown(v.view),
          "%r, left %d" % (got, len(shown(v.view))))
    check("ap6d %s: the self-check's count reads 0" % kind.__name__,
          len(v.page_record() or ()) == 0)

# -- ap6e: the canary's empty reply (S8) -------------------------------------
# What query_phantoms answers through an orphan's dead view is unmeasured;
# an empty (or short) reply holds nothing: the push takes the full path and
# raises nothing (review F2). Revert: the canary's exactly-one-region test
# (regions[0] of an empty reply raises).

v = make(30)
v.view.query_phantoms = lambda ids: []
calls = Calls()
change(v, 4)
try:
    v.apply_phantoms()
    raised = None
except Exception as error:
    raised = repr(error)
got = calls()
v.view.__dict__.pop("query_phantoms", None)
ok, detail = drawn(v)
check("ap6e the canary's reply is empty: no raise, the full path",
      raised is None and got["update"] == 1 and ok,
      "%s update=%d %s" % (raised, got["update"], detail))
v.close()

# -- ap7: every page changed: the bulk --------------------------------------
# The view in the editor's window (sublime.made), which live_views reads, so
# the eraser finds it (S12). Revert Part 3a: n erases by id.

v = make(338)
watch_eraser(v)
calls = Calls()
other_width(v)
v.apply_phantoms()
got = calls()
# Every slot changed: the drawn pages and the spacers, whose heights the
# width moves (338 adds while every page was a phantom).
check("ap7 apply_width: 1 erase_phantoms, a slot's add each, 0 by id, canary",
      got["erase_phantoms"] == 1 and got["add_phantom"] == len(v._slots)
      and got["erase"] == 0 and got["queries"] == [1] and got["update"] == 0,
      repr(got))
check("ap7 the eraser returned True (path bulk)", v.erased == [True],
      repr(v.erased))
ok, detail = drawn(v)
check("ap7 and every page at its point", ok, detail)

# -- ap8: close by the key --------------------------------------------------
# Revert Part 3b: close by id (a query, n erases).

v = make(60)
watch_eraser(v)
calls = Calls()
v.close()
got = calls()
check("ap8 close, the tab live: 1 erase_phantoms, no query, no erase by id",
      got["erase_phantoms"] == 1 and got["queries"] == [] and got["erase"] == 0
      and v.erased == [True], "%r %r" % (got, v.erased))
check("ap8 and the record empty, nothing of the key left",
      v.page_record() == [] and not shown(v.view),
      "record %d, left %d" % (len(v.page_record()), len(shown(v.view))))

v = make(60)
heir_view = v.view.clone()
v.view.close()                  # the tab gone from every window; its clone
watch_eraser(v)                 # stays (on_pre_close is past)
calls = Calls()
v.close()
got = calls()
check("ap8 close, the tab gone, a clone live: 1 erase through the clone",
      got["erase_phantoms"] == 1 and got["queries"] == [] and got["erase"] == 0
      and v.erased == [True] and not shown(heir_view),
      "%r %r left %d" % (got, v.erased, len(shown(heir_view))))
calls = Calls()
heir = make(60, view=heir_view)
got = calls()
ok, detail = drawn(heir)
check("ap8 then the heir's first push: the full path, every page once",
      ok and got["update"] == 1 and got["add_phantom"] == 60,
      "%s %r" % (detail, got))
heir.close()

# -- ap8b: an add that raises half-way --------------------------------------
# In a bulk (every page) and in a per-page push, at the first, a middle and
# the last add: the next push leaves exactly n at their points, and no id
# None in the record. Revert: the record written after the loop.

N8 = 40
for road in ("bulk", "per page"):
    for k in (0, "middle", "last"):
        v = make(N8)
        if road == "bulk":
            other_width(v)
            adds = N8
        else:
            for page in (3, 10, 20, 30, N8 - 1):
                change(v, page)
            adds = 5
        at = {0: 0, "middle": adds // 2, "last": adds - 1}[k]
        disarm = raising_add(v.view, at)
        try:
            v.apply_phantoms()
            raised = False
        except RuntimeError:
            raised = True
        disarm()
        change(v, 1, "C")
        v.apply_phantoms()
        ok, detail = drawn(v)
        check("ap8b %s, the add #%d raises: the next push heals" % (road, at),
              raised and ok and ids_ok(v), "raised %s, %s" % (raised, detail))

# -- ap9: an activation keeps the memo (C5) ---------------------------------
# Revert C5: restyle drops every memo whatever moved.

v = make(50)
v.refresh_placeholder()
v.apply_phantoms()
memo = dict(v._html)
calls = Calls()
v.restyle()
v.restyle()
got = calls()
kept = sum(1 for i, h in memo.items() if v._html.get(i) is h)
check("ap9 two restyles, the same style: every memo kept, nothing pushed",
      kept == len(memo) == 50 and got["update"] == 0 and not got["queries"],
      "kept %d of %d, %r" % (kept, len(memo), got))
v.view.style = lambda: {"background": "#fafafa", "foreground": "#000000"}
v.restyle()
check("ap9 a light scheme (the edge moves): every memo dropped",
      not v._html and v.edge is not None,
      "memo %d, edge %s" % (len(v._html), v.edge is not None))
v.apply_phantoms()
v.view.style = lambda: {"background": "#303841", "foreground": "#d8dee9"}
v.restyle()
v.apply_phantoms()
memo = dict(v._html)
V.settings().set(V.APPEARANCE_SETTING, "scheme")   # placeholder and bands move
v.restyle()
check("ap9 the scheme appearance: placeholder and bands move, every memo "
      "dropped", v.appearance == "scheme"
      and not any(v._html.get(i) is h for i, h in memo.items()),
      "appearance %s, memo %d" % (v.appearance, len(v._html)))
V.settings().erase(V.APPEARANCE_SETTING)
v.restyle()


# -- ap11: the memo audit ---------------------------------------------------
# Master's activation dropped every memo, a net under any writer that forgot
# its own drop; C5 takes the net away. After each writer of what a page's
# html reads, every memo entry equals a fresh build. Revert: one writer's
# memo drop removed (apply_width's clear; flash_at's repaint).


def links(v):
    link = types.SimpleNamespace(page=2, box=(60.0, 80.0, 300.0, 96.0),
                                 target=5, uri=None)
    v._deliver_links([link], None)


def hits(v):
    v.search = v.search or Session()
    v._deliver_hits([4], {4: (595.0, 3, hits_on(4, 3), None)}, None)


def annots(v):
    annot = PageAnnotation(6, "Text", [(70.0, 90.0, 200.0, 110.0)],
                           contents="a note", obj=12)
    v._deliver_annots([annot], None)


def flash(v):
    v.flash_at(1, (40.0, 60.0, 300.0, 80.0))


def unflash(v):
    v.clear_flash()


def deliver(v):
    v.deliver(v.generation, v.width, v.invert, v.tint, [8, 9],
              {8: raster("D", 8)}, None)        # 9 lost: failed


def evict(v):
    V.settings().set("cache_budget_mb", 0)
    V.forget_tick_settings()   # the settings' change event (C1)
    try:
        v.evict()
    finally:
        V.settings().erase("cache_budget_mb")
        V.forget_tick_settings()   # the settings' change event (C1)


def restyle_same(v):
    v.restyle()


def restyle_light(v):
    v.view.style = lambda: {"background": "#fafafa", "foreground": "#000000"}
    v.restyle()


def restyle_dark(v):
    v.view.style = lambda: {"background": "#303841", "foreground": "#d8dee9"}
    v.restyle()


def invert_on(v):
    V.settings().set(V.APPEARANCE_SETTING, "invert")    # through the setting
    v.restyle()


def invert_off(v):
    V.settings().set(V.APPEARANCE_SETTING, "original")
    v.restyle()


def width(v):
    other_width(v, 760 if v.width != 760 else 720)


def outline(v):
    v.deliver_text(v.doc_gen, v.search_gen, ("outline", v._outline_gen),
                   [(1, "2.1 Methods", 3)], None)


HEADER = V._HEADER_SET[0]       # (gap, title size) as shipped


def set_header(gap, size):
    """His two settings, read as a change of them reads them (077 rev 4:
    each Viewer draws from the settings pair, not from _HEADER)."""
    V.settings().set("page_gap", gap)
    V.settings().set("page_title_size", size)
    return V.header_from_settings()


def regap(v):
    """His title size two smaller (the header is every Viewer's)."""
    set_header(HEADER[0], HEADER[1] - 2)
    v.regap(V.current_header(), 0.0)


def regap_back(v):
    set_header(*HEADER)
    v.regap(V.current_header(), 0.0)


def tighten(v):
    v.view.extent = (v.paper_left() + v.layout.page_size(0)[0] + 400,
                     v.layout.total_height())
    v._tighten_titles()
    v.view.extent = None


def drop_rasters(v):
    v._drop_rasters()


def marked(page, serial):
    """An unsaved highlight on `page` (a pending mark's annotation)."""
    annot = PageAnnotation(page, "Highlight", [(70.0, 300.0, 240.0, 320.0)],
                           obj=0)
    annot.serial = serial
    return V.PendingMark("add", annot)


def quiet_scratch(v):
    v.view.set_scratch = lambda flag: None


def load_pending(v):
    """_loaded's restore of the unsaved marks, after its first push: a mark
    on page 2 in the tab's settings (review F1)."""
    quiet_scratch(v)
    v.view.settings().set("pdf_pane_pending",
                          [V.mark_to_item(marked(2, "restored"))])
    v._load_pending()


def mark_push(v):
    # A mark made: an act of the history (the better undo; no `_push`).
    quiet_scratch(v)
    v.add_pending(marked(5, "made").annot)


def mark_undo(v):
    v.undo_mark()


def mark_redo(v):
    v.redo_mark()


def probe_band(v):
    """click_test's probe band on the current page."""
    v.click_test()


def preview(v):
    """Find All's preview band of a row (page 7)."""
    v.search = v.search or Session()
    row = types.SimpleNamespace(page=7, width_pt=595.0, ordinal=0,
                                rects=[(60.0, 200.0, 220.0, 214.0)])
    v.preview_hit(v.tab_place, "probe-list", row)


def cursor_move(v):
    v.search = v.search or Session()
    v.text_rects[4] = (595.0, hits_on(4, 3))
    v.search.cursor = (4, 1)
    v.reveal_hit(4, 1)


def preview_end(v):
    v.preview_clear("probe-list")


# The sheet writers (evict, a page appearance, a reload's _drop_rasters) run after
# the band writers: a page's hits, preview band, annotations and links come
# with its sheet (C6), so a band writer aimed at a page they left on the
# placeholder draws nothing, and its row could not see a memo left behind.
# That case has its own check below.
WRITERS = [("deliver", deliver), ("links", links),
           ("hits", hits), ("annots", annots), ("flash", flash),
           ("clear_flash", unflash), ("restyle same", restyle_same),
           ("restyle light", restyle_light), ("restyle dark", restyle_dark),
           ("apply_width", width), ("the outline", outline),
           ("regap (title size)", regap), ("regap back", regap_back),
           ("_tighten_titles", tighten),
           ("_load_pending (restored marks)", load_pending),
           ("a mark made (_push)", mark_push), ("undo_mark", mark_undo),
           ("redo_mark", mark_redo), ("click_test's probe band", probe_band),
           ("preview_hit", preview), ("preview_clear", preview_end),
           ("reveal_hit (the cursor moves)", cursor_move),
           ("evict", evict),
           ("appearance invert", invert_on), ("appearance original", invert_off),
           ("a reload's _drop_rasters", drop_rasters)]

# The writers that must change what some page shows (so a row of theirs
# could see a memo left behind): the review's F1 additions among them.
DRAWS = {"deliver", "links", "hits", "annots", "flash", "clear_flash",
         "restyle light", "appearance invert", "apply_width", "the outline",
         "regap (title size)", "_load_pending (restored marks)",
         "a mark made (_push)", "undo_mark", "redo_mark",
         "click_test's probe band", "preview_hit",
         "reveal_hit (the cursor moves)", "preview_clear"}
v = make(16)
for name, writer in WRITERS:
    before = list(v._pushed or ())
    try:
        writer(v)
        sublime.drain()
        v.apply_phantoms()
        stale = memo_stale(v)
        error = None
    except Exception:
        stale, error = None, traceback.format_exc().splitlines()[-1]
    moved = [i for i, (a, b) in enumerate(zip(before, v._pushed or ()))
             if a != b]
    check("ap11 after %s: every memo == a fresh build" % name,
          error is None and stale == [] and (moved or name not in DRAWS),
          error or "stale %s, pages redrawn %s" % (stale, moved[:6]))
# After the sheet writers every page is on its way (the placeholder): a band
# writer there draws nothing, and every memo is still a fresh build (C6).
held = [p for p in (10, 11) if v.sheet(p)[1] == V.SHEET_PLACEHOLDER]
before = list(v._pushed or ())
v._deliver_hits([10], {10: (595.0, 2, hits_on(10, 2, top=300.0), None)},
                None)
v._deliver_links([types.SimpleNamespace(page=11, box=(60.0, 80.0, 300.0,
                                                      96.0),
                                        target=5, uri=None)], None)
sublime.drain()
v.apply_phantoms()
moved = [i for i, (a, b) in enumerate(zip(before, v._pushed or ()))
         if a != b]
stale = memo_stale(v)
check("ap11 a band writer on a placeholder page draws nothing",
      held == [10, 11] and moved == [] and stale == []
      and 10 in v.text_rects and v.links_by_page.get(11),
      "held %s, stale %s, pages redrawn %s" % (held, stale, moved[:6]))
set_header(*HEADER)
v.close()

# -- ap12: what a page shows is master's ------------------------------------
# One script, a master Viewer (43c4175's four functions) and the build's,
# each on its own buffer; after every step the multiset {(point, content)}
# of the key's phantoms is the same. Red under: a C5 tuple member removed
# (edge); the capped-hit carve-out (S7) removed; one writer's memo drop
# spot-reverted (master's activation heals it, the build's does not).

#: 43c4175's four functions, verbatim (core/viewer.py of master 43c4175):
#: the master arm of ap12, kept here rather than imported from a second
#: checkout (the harness loads one PdfPane package).
MASTER_SOURCE = r'''
    def close(self):
        # The delivery gates first (round-2 F5'): every queued delivery
        # asks _closed or a generation, so none pushes onto a closed
        # Viewer once these are set. deliver and deliver_text ask both: a
        # worker that wakes between the bumps below and _stopped /
        # _text_stopped (set at the end) takes a job under the NEW
        # generation or doc_gen, and its delivery passed that alone -- the
        # closed Viewer's page then went into the place store after close
        # (nav_probe's reopen arm, 4 runs in 40), and a find walk's late
        # hits scrolled the view.
        VIEWERS.pop(self.view.id(), None)
        self._closed = True
        self.generation += 1
        self.doc_gen += 1
        # Find All's lists: handed to the clone that inherits the document,
        # or told the PDF closed (find-all 4.5.4, L22) -- the lists parked
        # for this Viewer as an heir too, when it closes before its load
        # took them (review 2, F2). An heir whose load fails is closed here
        # too: finish_hand_over's on_error ends in _kept (review 3, r45).
        try:
            self._lists_unparked()
            self._lists_closing()
        except Exception:
            traceback.print_exc()
        # Then what Sublime itself calls back into, each on its own, so no
        # raise below can leave it up: the phantoms (their on_navigate) and
        # the tab's settings callback, the scheme record and, once its
        # window has no PDF tab, the window's reading (box 25).
        try:
            self.ps.update([])
        except Exception:
            pass                    # the view is already gone; nothing to clear
        # Phantoms belong to the buffer (rig "Phantoms across views", 3/3): a
        # set bound to a view gone from every window reaches none of them, so
        # an heir's Viewer would lay every page a second time (rig "Master:
        # orphan phantoms": the extent doubled, a mark on another page). So
        # they go by this set's key through a view of the buffer still open,
        # before an heir pushes -- every road to one closes this Viewer first.
        if not live(self.view):
            self._erase_through_the_buffer()
        # The phantoms are gone, so the record of what was pushed must go
        # with them, or apply_phantoms would compare against a list that is
        # no longer up and skip a push it now owes.
        self._pushed = None
        try:
            _unwatch_tab(self.view)
        except Exception:
            traceback.print_exc()
        if not any(other.id() != self.view.id() and other.is_valid()
                   for other in buffer_views(self.view)):
            _PANELS.pop(self._shared_key, None)
        # The buffer's record goes with its last Viewer: a clone still open
        # keeps it, host line and all.
        # A copy: close() is reachable from the async thread, and a dict
        # changing size under an iteration would raise before the workers
        # below are told to stop (review of the clone fix).
        if not any(other._shared_key == self._shared_key
                   for other in list(VIEWERS.values())):
            _SHARED.pop(self._shared_key, None)
        save_places()
        # Two sequential blocks, never nested. The text delivery runs on the
        # UI thread and goes text_cond -> self.cond (it repaints, which
        # evicts); nesting the other way round here would be the other half
        # of an ABBA deadlock, and close() is reachable from both the UI
        # thread and the async one.
        with self.cond:
            self._stopped = True
            self.cond.notify_all()
        with self.text_cond:
            self._text_stopped = True
            self._preempt_scan(any_kind=True)   # its mutool too (M6)
            self.text_cond.notify_all()
        # And its copy job, if it holds the one slot: nothing is written for
        # a Viewer that is gone (design v4 3.7).
        _drop_copy_job(self)
    def _erase_through_the_buffer(self):
        """erase_phantoms is buffer-wide (measured), so this Viewer's key
        goes from every view of its buffer, through one still open. Another
        Viewer of the same buffer loses its pages with it, and pushes them
        again."""
        try:
            survivors = live_views(self._shared_key)
            if not survivors:
                return
            survivors[0].erase_phantoms(self.ps.key)
            for other in list(VIEWERS.values()):
                if other is not self and other._shared_key == self._shared_key:
                    other._pushed = None
                    sublime.set_timeout(other.apply_phantoms, 0)
        except Exception:
            traceback.print_exc()
    def refresh_placeholder(self, style=None):
        """Rebuild the 1x1 stretched placeholder.

        Inversion is an exact per-channel inversion in the renderer, so a
        white page comes back black; a theme-coloured placeholder would then
        flash a light rectangle into a black document every time a page is
        evicted. Hence: rebuilt on every toggle, not set once at load.

        The rule is one sentence: **a page arriving should change its
        content, never its colour.** So the placeholder is whatever the
        page will be when it lands, which is a different answer in each of
        the three modes -- and getting it wrong is not a subtle defect. On
        a dark scheme with the shipped `invert: "off"` this used to paint
        the editor background, so every page flashed dark-to-white as it
        arrived and collapsed back into a dark hole when it was evicted
        behind the reader.
        """
        if style is None:
            style = self._tab_style()
        background = parse_color(style.get("background"))
        self.tint = self._tint_colours(style)
        if self.tint is not None:
            # Scheme-matched dark mode: paper becomes the editor background,
            # so that is what a page not yet resident must show. A black
            # placeholder here would flash a hole in the document.
            rgb = background
        elif self.invert:
            rgb = (0, 0, 0)
        else:
            rgb = PAPER
        self.placeholder = solid_png(rgb)
        # The failed sheet moves with it, and for the same reason: `rgb` is
        # what a page will be when it lands, so it is also what a page that
        # never lands has to be told apart FROM.
        self.failed_paper = solid_png(_failed_paper(rgb))
        # And whether the page needs an edge at all, which is the same
        # question one step on: `rgb` IS the paper, and `background` is
        # what surrounds it. Where they are close the page has no visible
        # boundary -- scheme-matched dark mode makes them IDENTICAL by
        # design, and a white page on a light scheme comes near it -- and
        # the hairline is the only thing that says where a page stops.
        # Where they contrast, the boundary is already obvious and a border
        # would be decoration.
        self.edge = _page_edge(rgb, background)
        # The marks go with it: `invert` decides whether the page they lie
        # on is dark, and a wash tuned for white paper disappears into one
        # that is not. Rebuilt here because this is already the one place
        # that knows, and it already drops the memo the bands are baked
        # into.
        self.bands = band_palette(self.invert)
        self._html.clear()          # placeholders are baked into the html
    def apply_phantoms(self):
        if self._closed:                # a closed Viewer writes nothing (C4)
            return
        # Never the one-point state (inline pages, R2-8): over a buffer that
        # is not one line per page every phantom would sit at one point,
        # side by side on one line -- a 9-12 s layout on big20k, and a
        # re-added page moved to the row's end (rig D3, D4). Nobody makes
        # that state today (RI-7); this keeps it out by construction, and
        # the repair's own push lays the pages once the buffer is ours.
        if not self.buffer_is_ours():
            return
        # The pad is a property of the layout and the window, not of a page,
        # but html() is memoised per page -- so computing it per page let one
        # document hold pages built with two different pads, visibly ragged
        # after a resize that did not change the raster width. Settled once
        # here, and a change drops every memo.
        pad = self.centre_pad(self.layout.page_size(0)[0]) if self.n_pages() \
            else 0
        if pad != self._pad:
            self._pad = pad
            self._html.clear()
        n = self.n_pages()
        # Everything a header is made of: the page count, the paper's
        # width, the pad, the per-character estimate, the gap and the
        # title's size as drawn (current_header, his two settings), and the
        # outline -- never the line's height: the header's px are pinned.
        # Compared here, where the pad has just been settled, and the title
        # memo dropped whole when any of it moved, rather than by each
        # writer remembering to -- the outline arrives long after the pages,
        # and _deliver_outline dropped no memo, which was right only while
        # nothing drawn came from the outline. The outline is compared by
        # identity: it is replaced, never edited. The page bodies carry the
        # titles, so _html goes in the same statement: one clear site.
        paper = self.layout.page_size(0)[0] if n else 0
        # A tightened estimate belongs to the paper and the header it was
        # tightened against, and it only ever tightens: kept across a zoom,
        # one reading taken mid-zoom cut every title for the rest of the
        # session. Reset here, one bad reading costs one zoom level at most
        # (and one header change, attack-inline A7).
        header = current_header()
        if self._title_inputs is not None \
                and (paper, header) != (self._title_inputs[1],
                                        self._title_inputs[4]):
            self._title_scale = 1.0
        inputs = (n, paper, pad, self._title_scale, header)
        if inputs != self._title_inputs \
                or self._title_outline is None \
                or self.outline is not self._title_outline[0] \
                or self.outline_gaps is not self._title_outline[1]:
            self._titles.clear(), self._html.clear()
            self._title_inputs = inputs
            # The outline and its gaps, held: a section moves with either.
            self._title_outline = (self.outline, self.outline_gaps)
        # PhantomSet.update() diffs on (region, content, layout, on_navigate)
        # and only calls add_phantom for a tuple it has not seen, so a
        # delivery that changes one page really does redraw one page.
        # Measured against Sublime's own algorithm (Lib/python33/sublime.py,
        # ST 4200, copied into phantom_probe.py) over a 338-page document:
        # one page whose html actually changed costs exactly 1 add_phantom
        # and 1 erase_phantom_by_id, and a page whose memo was merely dropped
        # and rebuilt identical costs neither. The diff is not the problem
        # and is left alone.
        #
        # What is left is the O(pages) that is paid whatever the diff then
        # decides: one text_point() per page to build the list, and one
        # query_phantoms() carrying every id, three to five times a second
        # while scrolling. On the Python side alone that is 0.47 ms per call
        # at 338 pages and 1.64 ms at 1000; the API crossings are on top and
        # cannot be measured from the harness, which is the reason to cut
        # them rather than to argue about them. From 2026-09-13 to the fold
        # (2026-11-20) a title phantom beside every page doubled the list (a
        # push that redrew one page measured 0.9 ms at 338 pages, 2.6 at
        # 782 and 3.3 at 1000); the title is now the first row of the
        # page's own phantom, and the list is one per page again.
        #
        # Two cuts, both of which change nothing about what is drawn:
        #
        #  * the text points are cached. They move when the buffer is
        #    rewritten, and view.size() is the one cheap question that
        #    notices -- including the external reload rebuild_buffer() exists
        #    for, which no flag of ours would have seen. And they move when
        #    the host line is spliced, which _splice() shifts in place,
        #    keeping the size in step, so the find panel's keystrokes cost
        #    no text_point() and no push.
        #  * a push whose content list is the same objects as the one already
        #    up is skipped. html() is memoised, so unchanged pages come back
        #    identical; PhantomSet would reach the same verdict after paying
        #    for it. Identity, not equality: comparing 338 phantoms of 200 KB
        #    each costs more than the push it would save. A title that
        #    changed alone -- the outline arriving -- is a new body: the
        #    input check above dropped _html with the titles.
        if not self._points_fresh():
            self._points = [self.view.text_point(i, 0) for i in range(n)]
            self._points_size = self.view.size()
            self._points_generation = self._shared.generation
            self._pushed = None     # the regions moved; nothing is reusable
        # One per page, at the page line's start: the page's body -- its
        # header, then the page -- INLINE (inline pages, 2026-11-20): the
        # line grows to exactly its content, so the gap is the header alone
        # (rig I1, I2), and the line has no text height of its own to add.
        htmls = [self.html(i) for i in range(n)]
        if self._pushed is not None and len(self._pushed) == len(htmls) \
                and all(a is b for a, b in zip(self._pushed, htmls)):
            return
        phantoms = []
        for i in range(n):
            pt = self._points[i]
            # on_navigate is passed on every rebuild. A bound method compares
            # and hashes equal to itself, so PhantomSet's diff still sees an
            # unchanged phantom and does not redraw a page that has not
            # changed.
            phantoms.append(sublime.Phantom(sublime.Region(pt, pt),
                                            htmls[i],
                                            sublime.LAYOUT_INLINE,
                                            self._navigate))
        self.ps.update(phantoms)
        self._pushed = htmls
'''

_MASTER_NS = {}
exec(compile("class MasterViewer(Viewer):\n" + MASTER_SOURCE,
             "<43c4175 Viewer: apply_phantoms, close, "
             "_erase_through_the_buffer, refresh_placeholder>", "exec"),
     V.__dict__, _MASTER_NS)
MasterViewer = _MASTER_NS["MasterViewer"]
_master_refresh = MasterViewer.refresh_placeholder
_master_apply = MasterViewer.apply_phantoms


def _master_apply_phantoms(self, extra=(), reflow=False):
    """43c4175's apply_phantoms, which draws every page: the build's movers
    pass it the blocks they want drawn (draw_for), and master has none to
    want."""
    return _master_apply(self)


MasterViewer.apply_phantoms = _master_apply_phantoms


def _refresh_with_the_paper(self, style=None):
    """43c4175's refresh_placeholder, then the tab's paper the build's
    page_bands reads (Viewer.paper, the bands' per-page paper): this arm
    runs the build's page_bands, and a raster with no paper of its own --
    the fixture's, put in `cache` by hand -- falls back to it. Without it
    the arm's stretched pages under invert kept the light washes 43c4175
    never painted there (band_palette(self.invert))."""
    _master_refresh(self, style)
    self.paper = V.assumed_paper(self.tint, self.invert)


MasterViewer.refresh_placeholder = _refresh_with_the_paper


def scroll(v, y):
    v.view.set_viewport_position((0.0, y), False)


def capped(v):
    """A page with more hits than MAX_HIT_BANDS: the bands kept are those
    nearest the viewport, at build time."""
    v.search = v.search or Session()
    count = V.MAX_HIT_BANDS + 300
    v.text_rects[3] = (595.0, hits_on(3, count, top=10.0, step=0.9))
    v.repaint_pages([3])


def to_page_3_bottom(v):
    offsets = v.layout.offsets()
    scroll(v, offsets[3] + v.layout.page_size(3)[1] * 0.8)


def splice(v):
    v.set_suffix(2, "qlorem ipsum")


def splice_clear(v):
    v.clear_suffix()


def rewrite(v):
    v.write_buffer()


def one_delivery(v):
    """A raster delivered for the next page round: the push every step
    after a writer gets."""
    v._delivery = getattr(v, "_delivery", 0) + 1
    page = 10 + v._delivery % 5
    v.deliver(v.generation, v.width, v.invert, v.tint, [page],
              {page: raster("E%d" % v._delivery, page)}, None)


def raise_first_add(v):
    """ap8b's raise, at the first add of a per-page push (both arms leave
    the same pages: neither had added anything)."""
    change(v, 12, "R")
    disarm = raising_add(v.view, 0)
    try:
        v.apply_phantoms()
    except RuntimeError:
        pass
    disarm()


SCRIPT = [("first push", lambda v: None), ("a delivery", one_delivery),
          ("a splice (the host line)", splice), ("a delivery", one_delivery),
          ("the host line cleared", splice_clear),
          ("a rewrite", rewrite), ("a delivery", one_delivery),
          ("a bulk (apply_width)", width)]
for name, writer in WRITERS:
    SCRIPT.append((name, writer))
    SCRIPT.append(("  then a delivery", one_delivery))
    SCRIPT.append(("  then an activation", restyle_same))
    SCRIPT.append(("  then a delivery", one_delivery))
SCRIPT += [("a page with %d hits" % (V.MAX_HIT_BANDS + 300), capped),
           ("the viewport moved down page 4", to_page_3_bottom),
           ("a delivery", one_delivery), ("an activation", restyle_same),
           ("a delivery", one_delivery),
           ("ap8b's raise at the first add", raise_first_add),
           ("a delivery", one_delivery)]

arms = []
for cls in (MasterViewer, V.Viewer):
    arm = make(16, cls=cls)
    arm.view.set_viewport_position((0.0, 0.0), False)
    arms.append(arm)
master, build = arms
differ = []
errors = []
for step, (name, act) in enumerate(SCRIPT):
    for arm in arms:
        try:
            act(arm)
            sublime.drain()
            if not arm._closed:
                arm.apply_phantoms()
        except Exception:
            errors.append("%d %s: %s" % (step, name,
                                         traceback.format_exc()
                                         .splitlines()[-1]))
    if shown(master.view) != shown(build.view):
        differ.append("%d %s" % (step, name))
set_header(*HEADER)
check("ap12 %d steps: after every one the key's phantoms are master's"
      % len(SCRIPT), not differ and not errors,
      "differ at %s; errors %s" % (differ[:4], errors[:3]))
for arm in arms:
    watch_eraser(arm)
    arm.close()
check("ap12 closed: nothing of the key left in either buffer",
      not shown(master.view) and not shown(build.view))

# The other ap8b raises cannot leave both arms equal, and the build is the
# better one (questions.md Q-IMPL-1, the review's q1_probe): an add raising
# after k > 0 adds leaves master's k new phantoms in no record, so master
# shows those pages twice for good; a bulk's first add raising leaves the
# build blank until the next push (declared, PLAN.md), master the old pages.
# So after the healing push: CHECK on the build (each page once, at its
# point, with its html), and every (point, content) the build shows is one
# master shows too; master's surplus is printed, not asserted.
for road, at in (("per page", 2), ("per page", 4), ("bulk", 0), ("bulk", 8),
                 ("bulk", 15)):
    pair = [make(16, cls=cls) for cls in (MasterViewer, V.Viewer)]
    raised = []
    for arm in pair:
        if road == "bulk":
            other_width(arm)
        else:
            for page in (3, 6, 9, 12, 15):
                change(arm, page, "K")
        disarm = raising_add(arm.view, at)
        try:
            arm.apply_phantoms()
        except RuntimeError:
            raised.append(True)
        disarm()
        change(arm, 1, "H")             # the healing push: a delivery
        arm.apply_phantoms()
    master_up, build_up = shown(pair[0].view), shown(pair[1].view)
    ok, detail = drawn(pair[1])
    surplus = len(master_up) - len(build_up)
    check("ap12 %s, the add #%d raises: after the next push the build shows "
          "each page once, all of them master's" % (road, at),
          raised == [True, True] and ok
          and set(build_up) <= set(master_up),
          "%s; master shows %d (%d surplus, %d pairs only master shows)"
          % (detail, len(master_up), surplus,
             len(set(master_up) - set(build_up))))
    for arm in pair:
        arm.close()

print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)

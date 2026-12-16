"""The host line: step 2 of the native find plan (docs/PLAN.md, item 1).

One page line at a time holds a space and a folded suffix for Sublime's own
find panel to land on. set_suffix() lays it, replaces it and moves it,
clear_suffix() takes it away, and nothing calls either until the wiring
step. What has to hold, against a buffer that moves phantoms and folds the
way the editor was measured moving them (buffer_view.py):

  * the shape: one line is " " + suffix, every other line is empty;
  * the fold equals the suffix after EVERY splice -- Sublime's replace moves
    a fold's start (round 19), so a missing refold shows here;
  * no fold starts at or covers a phantom's point, or it hides the title and
    the page (round 18, item 14);
  * the cached points, shifted rather than rebuilt, equal a fresh
    text_point() list, and `_pushed` survives: a keystroke calls no
    text_point() and pushes nothing, and the next real push keeps every
    phantom Sublime moved (round 19: kept all, added 0, erased 0);
  * buffer_is_ours() is exact in every state of ours; a foreign edit is not
    ours, and Edit > Undo from the menu is repaired with the host reset;
  * pdf_pane_splice refuses a region outside the buffer.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 suffix_probe.py
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import buffer_view
from buffer_view import API, BufferView, RealPhantom, RealPhantomSet
import PdfPane.core.viewer as V
from PdfPane.core.layout import Layout

sublime.Phantom = RealPhantom
FAIL = []


def check(label, ok, detail=""):
    print("%-64s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


class Box:
    def __init__(self):
        self.w_pt, self.h_pt = 595.0, 842.0


class FakeBackend:
    name = "mupdf"
    supports_invert = supports_tint = supports_links = supports_stext = True
    speed_factor = 1.0


def make(n, clone_of=None):
    """A Viewer on a fresh buffer of n empty page lines -- or, given
    `clone_of`, on a second view of that Viewer's buffer: a clone."""
    view = clone_of.view.clone() if clone_of is not None else BufferView()
    v = V.Viewer(view, "/tmp/x.pdf", FakeBackend())
    V.VIEWERS[view.id()] = v
    v.ps = RealPhantomSet(view, "pdfpane")
    v.layout = Layout([Box() for _ in range(n)], chrome=24.0)
    v.layout.set_width(800)
    v.width = 800
    v.tab_place.visible = (0, 3)
    v._ranges = [v.tab_place.visible]
    # poll() is driven below for its buffer check alone: no reload (it never
    # reloads a file it does not see whole, whatever its mtime), no render
    # scheduling, no status bar.
    v._complete_on_disk = lambda: False
    v.sync_wanted = v.update_status = lambda: None
    if clone_of is None:
        v.write_buffer()
    v.apply_phantoms()
    return v


def expected_lines(n, host):
    lines = [""] * n
    if host is not None:
        lines[host[0]] = " " + host[1]
    return lines


def phantom_points(v):
    """Where the view has each page's phantom now (one a page, its title
    the first row: the fold, 2026-11-20)."""
    at = v.view.phantom_at
    ps = v.ps.phantoms
    return [at[ps[i].id] for i in range(v.n_pages())]


def folds(v):
    return [(r.a, r.b) for r in v.view.folded_regions()]


# -- first, that the fake does what the editor did -------------------------
#
# Round 19: a suffix at (3, 42), folded, replaced by a text sharing its
# first six characters, was left with its fold at (9, 42). A fake that kept
# the fold would let every refold check below pass with the refold gone.

fake = BufferView()
fake.text = "\n\n qlorem" + "A" * 33 + "\n\n"
fake.fold(sublime.Region(3, 42))
fake.replace(None, sublime.Region(3, 42), "qlorem" + "B" * 33)
check("the fake reproduces round 19: the fold at (3, 42) goes to (9, 42)",
      fake.folds == [[9, 42]], repr(fake.folds))
fake.set_read_only(True)
fake.replace(None, sublime.Region(0, 0), "x")
check("and a read-only view refuses an edit, so the toggle is tested",
      fake.text.startswith("\n\n qlorem") and fake.refused_edits == 1)

# -- the host line through set, replace, move and clear --------------------
#
# Six pages, laid out like round 19. Every operation is followed by the same
# questions, and each question is one check over all of them, so a failure
# names the property and the detail names the step.

N = 6
v = make(N)
view = v.view
pushed = v._pushed
sel_before = list(view.selection)
calls_before = dict(view.calls)
API_before = dict(API)

LONG = "qlorem ipsum dolor sit amet, consectetu"
steps = [
    ("lay on page 3", lambda: v.set_suffix(2, LONG), (2, LONG)),
    ("same length, one character new",
     lambda: v.set_suffix(2, LONG[:-1] + "U"), (2, LONG[:-1] + "U")),
    ("typed shorter", lambda: v.set_suffix(2, "qlorem ipsum"),
     (2, "qlorem ipsum")),
    ("typed on", lambda: v.set_suffix(2, "qlorem ipsum d"),
     (2, "qlorem ipsum d")),
    ("nothing in common", lambda: v.set_suffix(2, "xyz"), (2, "xyz")),
    ("moved down to page 5", lambda: v.set_suffix(4, "qlorem"),
     (4, "qlorem")),
    ("moved up to page 2", lambda: v.set_suffix(1, "qlorem ipsum"),
     (1, "qlorem ipsum")),
    ("moved to the last page", lambda: v.set_suffix(5, "last page"),
     (5, "last page")),
    ("moved to the first page", lambda: v.set_suffix(0, "first"),
     (0, "first")),
    ("cleared", lambda: v.clear_suffix(), None),
    ("laid again on page 4", lambda: v.set_suffix(3, "again"),
     (3, "again")),
    ("an empty suffix", lambda: v.set_suffix(3, ""), None),
    ("cleared with nothing laid", lambda: v.clear_suffix(), None),
]

bad = {k: [] for k in ("shape", "returned", "fold", "hidden", "points",
                       "phantoms", "ours", "pushed", "readonly", "host")}
for label, act, host in steps:
    returned = act()
    region = v.suffix_region()
    want_region = None
    if host is not None:
        start = view.line_starts()[host[0]]
        want_region = (start + 1, start + 1 + len(host[1]))
    if view.lines() != expected_lines(N, host):
        bad["shape"].append(label)
    if (returned is None) != (host is None) or (
            returned is not None and (returned.a, returned.b) != want_region):
        bad["returned"].append(label)
    if (None if region is None else (region.a, region.b)) != want_region:
        bad["host"].append(label)
    if folds(v) != ([want_region] if want_region else []):
        bad["fold"].append("%s: %r" % (label, folds(v)))
    if view.hidden_phantoms():
        bad["hidden"].append(label)
    if v._points != view.line_starts():
        bad["points"].append(label)
    if phantom_points(v) != list(view.line_starts()):
        bad["phantoms"].append(label)
    if not v.buffer_is_ours():
        bad["ours"].append(label)
    if v._pushed is not pushed:
        bad["pushed"].append(label)
    if not view.read_only:
        bad["readonly"].append(label)

check("the host line is a space and the suffix, every other line empty",
      not bad["shape"], ", ".join(bad["shape"]))
check("set_suffix returns the suffix's region, None when it cleared",
      not bad["returned"], ", ".join(bad["returned"]))
check("suffix_region says where the suffix is, None when there is none",
      not bad["host"], ", ".join(bad["host"]))
check("the fold is exactly the suffix after every splice, none after a clear",
      not bad["fold"], "; ".join(bad["fold"]))
check("no fold starts at or covers a phantom's point (item 14)",
      not bad["hidden"], ", ".join(bad["hidden"]))
check("the shifted points equal a fresh text_point list",
      not bad["points"], ", ".join(bad["points"]))
check("both phantoms of every page stay at its line start (item 19)",
      not bad["phantoms"], ", ".join(bad["phantoms"]))
check("buffer_is_ours in every state of ours", not bad["ours"],
      ", ".join(bad["ours"]))
check("_pushed is kept through every splice", not bad["pushed"],
      ", ".join(bad["pushed"]))
check("and the tab is read-only again after every splice",
      not bad["readonly"], ", ".join(bad["readonly"]))

spent = {k: view.calls.get(k, 0) - calls_before.get(k, 0)
         for k in ("text_point", "sel", "run_command", "fold", "unfold")}
check("no text_point call in any of it", spent["text_point"] == 0,
      "%d calls" % spent["text_point"])
check("no phantom push in any of it",
      API["query_phantoms"] == API_before["query_phantoms"]
      and API["add_phantom"] == API_before["add_phantom"])
check("and the selection is left alone",
      spent["sel"] == 0 and list(view.selection) == sel_before,
      "%d sel() calls" % spent["sel"])

for k in API:
    API[k] = 0
v.apply_phantoms()
check("the next apply_phantoms calls nothing and pushes nothing",
      API["text_point"] == 0 and API["query_phantoms"] == 0,
      "text_point=%d query=%d" % (API["text_point"], API["query_phantoms"]))

# And when something does make it push -- here every memo dropped, so every
# html comes back an equal string but a new object -- Sublime's diff must
# find each phantom where the cache says it is. Round 19: kept all 12 (two
# a page then), added 0, erased 0; one a page since the fold (2026-11-20).
v.set_suffix(2, "qlorem")
v._html.clear(), v._titles.clear()
for k in API:
    API[k] = 0
v.apply_phantoms()
# The push is the trusted path (the apply_phantoms CPU fix, 2026-11-23):
# `_pushed` held through the splices, so no PhantomSet diff and no query of
# every id -- the canary's one id, the last page's, is where _splice's
# shifted points say.
check("a push after the splices keeps every phantom Sublime moved",
      API["query_phantoms"] == 1 and API["add_phantom"] == 0
      and API["erase"] == 0 and API["text_point"] == 0,
      "query=%d add=%d erase=%d text_point=%d"
      % (API["query_phantoms"], API["add_phantom"], API["erase"],
         API["text_point"]))

# Row ap4: the host line laid (page 3), then a page after it delivered: the
# trusted path -- the canary alone, that page redrawn -- and every phantom
# at its page's point read from the buffer now (no re-add of the pages after
# the host line). Revert: _splice's point shift (the points refresh, and the
# push takes the full path).
v.set_suffix(2, "qlorem ipsum dolor")    # a splice, its push not yet made
queries = len(sublime.QUERIES)
for k in API:
    API[k] = 0
v.cache[4] = "data:image/png;base64,ap4"
v._html.pop(4, None)
v.apply_phantoms()
asked = sublime.QUERIES[queries:]
check("ap4 a delivery with the host line laid: trusted, that page alone",
      asked == [1] and API["update"] == 0 and API["add_phantom"] == 1
      and API["erase"] == 1 and API["text_point"] == 0,
      "queries %r update=%d add=%d erase=%d text_point=%d"
      % (asked, API["update"], API["add_phantom"], API["erase"],
         API["text_point"]))
check("ap4 and every phantom at its shifted page point",
      phantom_points(v) == [view.text_point(i, 0) for i in range(N)]
      and v.view.phantoms_of("pdfpane")
      == sorted((view.text_point(i, 0), v._pushed[i]) for i in range(N)),
      "%r" % phantom_points(v))

# -- X1: a re-lay on the host's own line (F-OPT) ---------------------------
#
# INFERRED from landings (rule S; the start itself is never seen): Sublime
# takes its find start from the selection when the field changes -- our
# park, inside the old suffix -- and moves it through our edits like any
# point. The re-lay inserts the new text after the old and then erases the
# old, so such a point ends on the suffix's first character, s, whether the
# query grew or shrank. A view's named points stand in for it here
# (buffer_view.py). Red under one in-place splice: the point stays inside,
# or is carried into the new text.

xv = make(N)
x1 = []
for first, second in (("qlorem", "qlorem ipsum dolor"),
                      ("qlorem ipsum dolor", "qlorem")):
    for offset in range(len(first)):
        xv.set_suffix(2, first)
        xv.view.points["inside"] = xv.suffix_region().begin() + offset
        xv.set_suffix(2, second)
        s = xv.suffix_region().begin()
        if xv.view.points["inside"] != s:
            x1.append("%r -> %r at +%d: %d, s %d"
                      % (first, second, offset, xv.view.points["inside"], s))
check("X1 a re-lay on its own line leaves a point inside the old suffix at s",
      not x1, "%d off: %s" % (len(x1), "; ".join(x1[:3])))

# X4: the fake's fidelity at an insertion point. le-rig8 S0-D6: with Wrap
# off, a first letter after the field was emptied, and a toggle after an
# opening away from the host, made no landing where a start left at the
# insertion point predicts one; INFERRED, Sublime pushes such a point past
# the inserted text. BufferView's named points follow that; a point at an
# erase's start stays.
xv = make(N)
xv.set_suffix(2, "qlorem")
erase_start = xv.line_start(2)
xv.view.points["erase start"] = erase_start
xv.view.points["insertion"] = xv.line_start(4)
region = xv.set_suffix(4, "abc")    # the old host emptied, " abc" at L
check("X4 a point where the host move inserts is pushed past the new text; "
      "one at the erase's start stays",
      xv.view.points["insertion"] == region.end()
      and xv.view.points["erase start"] == erase_start,
      "%r (end %d), %r (%d)" % (xv.view.points["insertion"], region.end(),
                                xv.view.points["erase start"], erase_start))

# -- what is not ours ------------------------------------------------------

text = view.text
view.set_read_only(False)
view.replace(None, sublime.Region(0, 0), "x")      # a foreign edit
view.set_read_only(True)
check("a foreign edit is not ours", not v.buffer_is_ours())
for k in API:
    API[k] = 0
v.apply_phantoms()
# Inline pages (R2-8): over a buffer that is not ours apply_phantoms pushes
# nothing at all -- never the one-point state; the repair's own push lays the
# pages once the buffer is ours again (it used to rebuild the points here).
check("and the size check still catches it: nothing is pushed over it",
      API["text_point"] == 0 and API["query_phantoms"] == 0,
      "text_point=%d query=%d" % (API["text_point"], API["query_phantoms"]))
view.set_read_only(False)
view.replace(None, sublime.Region(0, 1), "")
view.set_read_only(True)
view.set_read_only(False)
view.replace(None, sublime.Region(view.line_starts()[2] + 3,
                                  view.line_starts()[2] + 4), "")
view.set_read_only(True)
check("nor is a host line that lost a character", not v.buffer_is_ours())
view.set_read_only(False)
view.replace(None, sublime.Region(0, view.size()), text)
view.set_read_only(True)
v.apply_phantoms()
check("and with it put back, it is ours again", v.buffer_is_ours())

# -- write_buffer starts clean ---------------------------------------------

v.set_suffix(2, "abc")
v.write_buffer()
v.apply_phantoms()
check("write_buffer resets the host",
      v._host is None and v.suffix_region() is None)
check("and leaves every line empty, ours, with no fold anywhere",
      view.lines() == expected_lines(N, None) and v.buffer_is_ours()
      and folds(v) == [], repr(folds(v)))
v.set_suffix(3, "def")
check("and the next set_suffix lays a line of its own, nothing deleted",
      view.lines() == expected_lines(N, (3, "def"))
      and folds(v) == [(view.line_starts()[3] + 1,
                        view.line_starts()[3] + 4)],
      repr(view.lines()))

# -- pdf_pane_splice -------------------------------------------------------

text = view.text
refused = []
for a, b in ((0, view.size() + 1), (-1, 0), (3, 2), (view.size() + 1,
                                                    view.size() + 1)):
    view.run_command("pdf_pane_splice", {"a": a, "b": b, "text": "x"})
    if view.text != text:
        refused.append((a, b))
        view.text = text
check("pdf_pane_splice refuses a region outside the buffer",
      not refused, "went through: %r" % refused)
check("and leaves the tab read-only when it refuses", view.read_only)
view.run_command("pdf_pane_splice", {"a": view.size(), "b": view.size(),
                                     "text": ""})
view.run_command("pdf_pane_splice", {"a": 0, "b": 0, "text": "y"})
check("and takes a region inside it, the end included",
      view.text == "y" + text and view.read_only)
v.write_buffer()
v.apply_phantoms()

# -- Edit > Undo from the menu ---------------------------------------------
#
# Unmeasured on 4213, so taken to reach no hook; it can take a splice
# back. buffer_is_ours() is what notices: poll() schedules the repair, and
# the rewrite resets the host. A re-lay on the host's own line is two
# splices (F-OPT: the new text inserted after the old, then the old
# erased), so one undo takes back the erase and leaves both texts.

v.set_suffix(2, "qlorem")
v.set_suffix(2, "qlorem ipsum")
view.undo()
check("an undone splice is not ours", not v.buffer_is_ours(),
      repr(view.lines()[2]))
v.poll()
check("poll() spots it and writes nothing itself",
      v._repairing is True and view.lines()[2] == " qloremqlorem ipsum",
      repr(view.lines()[2]))
sublime.drain()
check("and the repair resets the host",
      v._host is None and v.suffix_region() is None
      and v._repairing is False)
check("to empty lines, ours, with no fold left to hide a page",
      view.lines() == expected_lines(N, None) and v.buffer_is_ours()
      and folds(v) == [] and not view.hidden_phantoms(), repr(folds(v)))
check("and every phantom back on its line start",
      phantom_points(v) == list(view.line_starts())
      and v._points == view.line_starts())

# An undone re-lay of the SAME length keeps the size, so the size alone
# never noticed it: the fold was left at the end of the line, part of the
# suffix unfolded, and _host believed a text that was not there (found in
# review, 2026-09-13). The re-lay is two splices (F-OPT), and one undo takes
# back only the erase, which changes the size; two undos take back both
# and leave the old text, of the same length, where _host names the new.
# Whether Sublime's own undo takes back one of them or both is unmeasured:
# Edit > Undo never reaches a PdfPane tab's buffer, so both shapes are kept
# (this row and undone_then's below).

v = make(N)
view = v.view
v.set_suffix(2, "qlorem")
v.set_suffix(2, "qlorex")
size = view.size()
view.undo()
view.undo()
check("an undone re-lay of the same length is not ours either",
      not v.buffer_is_ours() and view.lines()[2] == " qlorem"
      and view.size() == size, "%r %d" % (view.lines()[2], view.size()))
v.poll()
sublime.drain()
check("and its repair resets the host, with no fold left or page hidden",
      v._host is None and view.lines() == expected_lines(N, None)
      and folds(v) == [] and not view.hidden_phantoms(), repr(folds(v)))

# -- a keystroke before the repair -----------------------------------------
#
# poll() notices a menu undo up to 125 ms later, and a keystroke can come
# first. The host line it computes from _host is then not there: at six
# pages the splice was refused and folded over anyway, hiding pages 4-6; at
# twenty the stale region lay inside the buffer and ate page lines. Both
# methods repair first. One undo takes back a re-lay's erase only (F-OPT:
# insert-then-erase), so the line holds the old text and the new; for "the
# same length" too, whose line is then longer.

def undone_then(n, first, second):
    v = make(n)
    v.set_suffix(2, first)
    v.set_suffix(2, second)
    v.view.undo()
    return v

def whole(v, host):
    """The shape, the fold and the phantoms all as they must be."""
    view = v.view
    want = []
    if host is not None:
        start = view.line_starts()[host[0]]
        want = [(start + 1, start + 1 + len(host[1]))]
    return (view.lines() == expected_lines(v.n_pages(), host)
            and folds(v) == want and not view.hidden_phantoms()
            and v.buffer_is_ours()
            and phantom_points(v) == list(view.line_starts()))

for label, n, first, second, typed in (
        ("a lengthening re-lay", 6, "qlorem", "qlorem ipsum",
         "qlorem ipsum d"),
        ("a lengthening re-lay, twenty pages", 20, "qlorem", "qlorem ipsum",
         "qlorem ipsum d"),
        ("a shortening re-lay", 6, "qlorem ipsum", "qlorem", "qlorem i"),
        ("a re-lay of the same length", 6, "qlorem", "qlorex", "qlorexy")):
    v = undone_then(n, first, second)
    region = v.set_suffix(2, typed)
    check("%s, its erase undone, then a keystroke: laid whole, nothing "
          "hidden" % label,
          whole(v, (2, typed)) and region is not None,
          "%r %r" % (v.view.lines()[2], folds(v)))

v = undone_then(20, "qlorem", "qlorem ipsum")
v.clear_suffix()
check("and clear_suffix before the repair leaves every page line",
      whole(v, None), "%d lines, folds %r" % (len(v.view.lines()), folds(v)))

# And a splice that does not take is never folded over. Nothing here makes
# one after the repair above, so the fake drops the command.
dropped = []
for label, act in (("on the same line", lambda v: v.set_suffix(2, "qlorem "
                                                               "ipsum")),
                   ("moving it", lambda v: v.set_suffix(4, "qlorem")),
                   ("clearing it", lambda v: v.clear_suffix())):
    v = make(N)
    v.set_suffix(2, "qlorem")
    v.view.dropped.add("pdf_pane_splice")
    returned = act(v)
    v.view.dropped.clear()
    if not (returned is None and v._host is None and whole(v, None)):
        dropped.append("%s: %r %r" % (label, v.view.lines(), folds(v)))
check("a splice that did not take: None, rewritten, nothing folded over",
      not dropped, "; ".join(dropped))

# -- clones: two views on one buffer, a Viewer each (point 7) --------------
#
# File > New View into File, or two views of one PDF restored after a
# restart: one buffer, one host line. Each Viewer used to take the other's
# suffix for a foreign buffer and rewrite it.

def polled(*viewers):
    """Every Viewer's poll, then whatever repair they queued."""
    for viewer in viewers:
        viewer.poll()
    sublime.drain()


def folds_of(viewer):
    return [(r.a, r.b) for r in viewer.view.folded_regions()]


# Twice: with folds the buffer's, and with folds each view's own, which is
# the reviewer's lean and unmeasured (docs/VERIFY.md, 8).
for per_view in (False, True):
    buffer_view.Buffer.per_view_folds = per_view
    mode = "(folds per view)" if per_view else "(folds per buffer)"
    a = make(N)
    b = make(N, clone_of=a)
    a.set_suffix(2, "qlorem ipsum")
    text = a.view.text
    polled(b, a)
    check("clones: A's suffix, then both polls: the buffer is left alone %s"
          % mode, a.view.text == text and a._host == (2, "qlorem ipsum")
          and a.buffer_is_ours() and b.buffer_is_ours(), repr(a.view.lines()))
    region = a.suffix_region()
    check("and clone B shows it folded too, hiding no phantom %s" % mode,
          folds_of(b) == [(region.a, region.b)] == folds_of(a)
          and not b.view.hidden_phantoms(), "%r %r" % (folds_of(a),
                                                      folds_of(b)))
    b.apply_phantoms()                  # B's line starts, cached now
    a.set_suffix(4, "qlorem ipsum")     # to another page, the size kept
    region_a, region_b = a.suffix_region(), b.suffix_region()
    check("clones: A moves it to another page, same size: B still reads it "
          "%s" % mode, b.buffer_is_ours() and region_b is not None
          and (region_b.a, region_b.b) == (region_a.a, region_a.b)
          and folds_of(b) == [(region_a.a, region_a.b)],
          "%r %r %r" % (region_a, region_b, folds_of(b)))
    for k in API:
        API[k] = 0
    b.apply_phantoms()
    check("and B's phantoms, moved with the edit, are kept where they are %s"
          % mode, API["add_phantom"] == 0 and API["erase"] == 0
          and phantom_points(b) == list(b.view.line_starts()),
          "add=%d erase=%d" % (API["add_phantom"], API["erase"]))
    a.clear_suffix()
    check("cleared: no fold left in either clone, no phantom hidden %s" % mode,
          folds_of(a) == [] and folds_of(b) == []
          and not a.view.hidden_phantoms() and not b.view.hidden_phantoms(),
          "%r %r" % (folds_of(a), folds_of(b)))
    a.set_suffix(4, "qlorem ipsum")
    b.view.undo()                       # Edit > Undo in B: shared history
    check("an undo in either clone is not ours for either %s" % mode,
          not a.buffer_is_ours() and not b.buffer_is_ours())
    rewrites = []
    for viewer in (a, b):
        viewer._rewrite_buffer = (
            lambda why, relay=False, real=viewer._rewrite_buffer:
            (rewrites.append(why), real(why, relay=relay))[1])
    polled(a, b)                        # both queue a repair
    check("and is repaired once, for both, to empty lines with no fold %s"
          % mode, len(rewrites) == 1 and a._host is None
          and a.buffer_is_ours() and b.buffer_is_ours()
          and a.view.lines() == expected_lines(N, None) and folds_of(a) == []
          and folds_of(b) == [], "%d rewrites %r" % (len(rewrites),
                                                     a.view.lines()))
    a.write_buffer()                    # a clean buffer, for what follows
    a.apply_phantoms()
    b.apply_phantoms()
    a.set_suffix(2, "x")
    a.view.set_read_only(False)
    a.view.replace(None, sublime.Region(0, a.view.size()),
                   "%PDF-1.7 not ours")
    a.view.set_read_only(True)
    polled(b, a)                        # B repairs; A finds it ours again
    check("clones: a buffer that is really foreign is still repaired %s"
          % mode, a.view.lines() == expected_lines(N, None) and a._host is None
          and a.buffer_is_ours() and b.buffer_is_ours()
          and folds_of(a) == [] and folds_of(b) == [], repr(a.view.lines()))
    polled(a)                           # A's next tick sees B's rewrite
    check("and the other clone's phantoms are back on their lines %s" % mode,
          phantom_points(a) == list(a.view.line_starts()),
          repr(phantom_points(a)[:3]))
    a.set_suffix(3, "qlorem")
    a.close()
    a.view.close()
    # A's close erases the key buffer-wide (it rests on NO-TWIN: one live
    # Viewer per buffer, which these two break on purpose) and queues B's
    # push of every page; a tick later, as in the editor, B's pages are up.
    sublime.drain()
    check("closing clone A: B keeps the host line, and it is B's buffer %s"
          % mode, b._host == (3, "qlorem") and b.buffer_is_ours())
    b.set_suffix(5, "qlorem")
    check("and B moves it like any tab of its own %s" % mode,
          whole(b, (5, "qlorem")), "%r %r" % (b.view.lines(), folds(b)))
    c = make(N, clone_of=b)             # a Viewer made later, as at restart
    check("and a Viewer made later for the buffer shares its host line %s"
          % mode, c.buffer_is_ours() and c._host == b._host, repr(c._host))
    b.close()
    c.close()
buffer_view.Buffer.per_view_folds = False

# -- what a keystroke costs, at 782 pages ----------------------------------
#
# The fake's own work -- moving 1564 phantoms in Python on every replace --
# is not the editor's, so it is timed apart and taken off.

v = make(782)
view = v.view
v.set_suffix(390, "q")
query = "qlorem ipsum dolor sit amet, consectetur"
texts = [query[:k] for k in range(1, len(query) + 1)]
texts += texts[::-1]
rounds = 5
for k in API:
    API[k] = 0
calls_before = dict(view.calls)
view.fake_seconds = 0.0
t = time.perf_counter()
for _ in range(rounds):
    for text in texts:
        v.set_suffix(390, text)
total = time.perf_counter() - t
presses = rounds * len(texts)
spent = {k: (view.calls.get(k, 0) - calls_before.get(k, 0)) / presses
         for k in ("text_point", "size", "run_command", "fold", "unfold")}
t = time.perf_counter()
for _ in range(presses):
    v.apply_phantoms()
after = time.perf_counter() - t
print()
print("782 pages, %d keystrokes on one host line:" % presses)
print("  set_suffix  %.3f ms each, of which the fake %.3f ms: %.3f ms ours"
      % (total / presses * 1000, view.fake_seconds / presses * 1000,
         (total - view.fake_seconds) / presses * 1000))
print("  per keystroke: %s" % ", ".join("%s %.0f" % kv
                                         for kv in sorted(spent.items())))
print("  apply_phantoms after it: %.3f ms" % (after / presses * 1000))
check("X2 a keystroke at 782 pages: two splices, one unfold, one fold, no "
      "text_point", spent["run_command"] == 2 and spent["unfold"] == 1
      and spent["fold"] == 1 and spent["text_point"] == 0
      and API["text_point"] == 0, repr(spent))
check("and no push", API["query_phantoms"] == 0 and API["add_phantom"] == 0)
check("and the points still true after %d of them" % presses,
      v._points == view.line_starts() and v.buffer_is_ours())

# Row ap0 (the apply_phantoms CPU fix, S1): the harness counts every push's
# queries by id (sublime.PUSHES): a trusted push makes no PhantomSet update
# and asks ONE id, the canary. This probe must have run at least one, or its
# rows proved nothing about the trusted path. Red under: the trusted path
# reverted; a fixture whose record ids are None (every canary False).
check("ap0 at least one push took the trusted path",
      sublime.PUSHES["trusted"] >= 1, repr(sublime.PUSHES))

print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)

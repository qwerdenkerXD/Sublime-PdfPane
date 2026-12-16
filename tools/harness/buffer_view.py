"""A view whose buffer is real text, and Sublime's own PhantomSet.

Until step 2 of the native find plan (docs/PLAN.md, item 1) a probe's
buffer was empty lines or nothing, so text_point(i, 0) could answer i and
no phantom ever had to move. The host line ends both: one page line holds
text, and Sublime moves phantoms and folds as that text changes. A fake that
moved them wrongly would pass or fail for the wrong reason -- one that kept
folds perfectly would never show a missing refold -- so this one moves them
the way the editor was measured moving them, and where nothing was measured
it takes the case that would hurt:

  * `replace` diffs: only what lies between the old and the new text's
    common prefix and common suffix changes. The prefix is round 19's
    (docs/PLAN.md, step 0, item 19); the suffix is unmeasured, and without
    it a whole-buffer write would drag every phantom after its first
    difference to that point, which no diff does.
  * A phantom at the change's start stays there, and one after the change
    moves by its length (item 19: "a phantom at an insertion or deletion
    point stays at the line start", 5 of 5).
  * A fold overlapping the change loses its start to the first changed
    character, and its end moves like any point. Round 19: a suffix at
    (3, 42) was left with its fold at (9, 42). A fold whose text is all
    deleted stays, EMPTY, at that point: unmeasured, and the hostile choice,
    because item 14 says a fold starting at a phantom's point hides the
    phantom.
  * `fold` merges with the folds it overlaps or touches (round 19: the
    refold "merged it back into one fold"), and `hidden_phantoms()` names
    every phantom a fold starts at or covers (item 14).
  * A read-only view refuses an edit, a plugin's included -- the reason
    write_buffer() and pdf_pane_splice lift it.
  * `run_command` runs the REAL TextCommand out of pdfpane.py against this
    view, so the command under test is the shipped one.
  * `undo()` is Edit > Undo from the menu as step 2 of the plan takes it:
    the last edit taken back, and no hook of PdfPane's told.
  * `find()` is View.find through tests/find_stand_in.py, the stand-in the
    decoder's own tests land with, with rule 6's quirk (LITERAL|WHOLEWORD
    finds nothing). UNREAL BY CONSTRUCTION: Python's `re`, not Sublime's
    engine, whose one check is in docs/VERIFY.md.
  * The selection moves through an edit like a phantom does (round 19
    measured that for phantoms and folds only).
  * The named `points` (a probe's stand-in for the points Sublime keeps
    itself: FakeFind's find start, and its last landing) move by rule S's
    map, INFERRED from the dev rig's landings (le-rig4, le-rig6, le-rig8;
    the points themselves are never seen), with a..b the edit's own region
    and delta its length change: a point before a stays, and so does one at
    a when the edit erases or replaces text (a < b); a point exactly at an
    insertion point (a == b) is pushed past the inserted text, which
    follows le-rig8 S0-D6 (a first letter and a toggle made no landing with
    Wrap off where a point left at the insertion point predicts one; the
    push is INFERRED from those no-landings); any other point goes to
    max(a, p + delta). So an in-place replace carries a point inside it by
    the length change, deep into the new text, and an erase sends it to
    the erase's start.
  * A change of the selection calls `selection.changed()`, once per
    clear() or add() and once per edit or fold that moved it: Sublime's
    on_selection_modified. When and how is unmeasured, so a probe can have
    it either way: during the call that caused it (the default, what the
    find wiring's busy flag assumes), or with `selection.late = N` that many
    ticks after the call -- two ticks put it after the timers queued in the
    same frame (review of 2026-09-13). Never re-entrant: an event raised while
    one is being handled is dropped, as the busy flag would drop it, so a
    wiring without the flag fails a check rather than recursing.
  * `fold()` moves a selection inside the folded region to the fold's end
    (rule 2 of the native find proposal), and does so even when that exact
    region is folded already: unmeasured, and the hostile choice.
  * Clones (`clone()`): two views on one `Buffer`, sharing the text, the
    folds and the undo history, each with its own selection, viewport,
    phantoms and points. An edit through either moves every view's
    selection, phantoms and points. Whether Sublime keeps folds per buffer
    or per view is unmeasured, so a probe can have either: shared (the
    default), where every view's selection inside a new fold goes to its
    end, or `Buffer.per_view_folds = True` before the buffer is made, where
    each view folds for itself. `buffer().views()` answers every view on
    the buffer, as fresh handles, as View.buffer().views() does.
  * The STATUS BAR is one surface (`StatusBar`, `BAR`): `status_message`,
    `view.set_status` and Sublime's own "N characters selected" all write
    to it, the way the editor does, so a check can ask what the reader can
    actually read rather than what the package tried to say.
  * With `extent` set, a scroll stops at the last position the view can
    take: `extent` less the viewport's height (`scroll_past_end` is off in
    a PdfPane tab), less `bottom_margin` -- a probe sets a few px there, so
    that code estimating the bottom from the extents is not simply told it
    was right. `extent = LAID` is the whole document as Sublime lays it out
    (laid_out.py: the Layout's height, read when asked), and clamps there;
    with no `extent` the view answers the same and clamps nowhere. A
    constant extent smaller than the document is a layout Sublime has not
    finished, and PdfPane waits for the rest (fresh-open landings).

`RealPhantomSet` is PhantomSet.update() copied out of `Lib/python33/sublime.py`
of ST 4200, moved from phantom_probe.py to here and on to the harness's
sublime.py (its PhantomSet), so that every probe shares one copy. Its three
sublime_api calls go to the view, as the real ones do, and are counted in
API by the view's side (sublime.ViewPhantoms). The phantoms are the
BUFFER's: one store per Buffer, whichever view an id came through.
"""
import importlib.util
import os
import time
import types

import sublime
import laid_out

#: BufferView.extent for a view Sublime has laid out whole (laid_out.py).
LAID = "laid out"


def _load_stand_in():
    """tests/find_stand_in.py, by path: tests/ is not a package, and putting
    it on sys.path would put the purity-checked suite beside this stub."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "PdfPane",
                        "tests", "find_stand_in.py")
    spec = importlib.util.spec_from_file_location("find_stand_in", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


STAND_IN = _load_stand_in()

# Sublime's own Phantom and PhantomSet, and the view's side of them, live in
# the harness's sublime.py since 2026-11-23: one fake of the buffer's
# phantoms that every probe's view shares. The names stay here for the
# probes that import them.
API = sublime.API
RealPhantom = sublime.Phantom
RealPhantomSet = sublime.PhantomSet
Phantoms = sublime.ViewPhantoms
_fake_time = sublime._fake_time


# -- a view with a real buffer ------------------------------------------------


def later(fn, ticks):
    """`fn` `ticks` turns of the event loop from now: one set_timeout hop
    each, so two land after the timers queued in this frame."""
    if ticks <= 1:
        sublime.set_timeout(fn, 0)
    else:
        sublime.set_timeout(lambda: later(fn, ticks - 1), 0)


class StatusBar:
    """Sublime's status bar: ONE surface, and PdfPane is not its only writer.

    Until 2026-09-23 the harness kept `sublime.status_message` in a list
    nothing could clear and `view.set_status` in a per-view dict, and
    `update_status` was stubbed out, so a message the editor paints over
    looked exactly like a message the reader reads. Three of the bugs of
    that day were messages nobody could see. The editor has one bar:

      * `status_message(text)` writes a transient line;
      * SUBLIME ITSELF writes over that line whenever the selection becomes
        non-empty -- "N characters selected" -- which is MEASURED, and is
        the fact viewer.write_buffer had to be taught ("279 characters
        selected for the life of the tab", viewer.py). It is modelled here
        as the hostile case: the transient line it covers does not come
        back when the selection collapses again;
      * `view.set_status(key, text)` keeps a KEYED part that composes
        beside the transient line and stays until it is erased -- which is
        why a message that has to survive a park belongs there.

    `showing` is the transient part, last writer wins. `keyed(view)` is
    that view's keys. `reads(text, view)` is the question a check asks: can
    the reader see this now? `log` is every write, newest last, each with
    the name of the writer, so a check can say WHO painted over what.
    """

    def __init__(self):
        self.showing = ""
        self.showing_writer = None
        self.messages = []              # every status_message, newest last
        self.log = []                   # (writer, text), newest last
        self._keys = {}                 # view id -> {key: text}

    def message(self, text):
        """sublime.status_message: the plugin's transient line."""
        self.messages.append(text)
        self.showing, self.showing_writer = text, "status_message"
        self.log.append(("status_message", text))

    def describe(self, view):
        """Sublime's own writer, on every selection change of `view`."""
        selected = sum(abs(r.b - r.a) for r in view.selection)
        if selected:
            self.showing = "%d characters selected" % selected
            self.showing_writer = "sublime"
            self.log.append(("sublime", self.showing))
        elif self.showing_writer == "sublime":
            self.showing, self.showing_writer = "", None
            self.log.append(("sublime", ""))

    def set_status(self, view, key, text):
        self._keys.setdefault(view.id(), {})[key] = text
        self.log.append(("set_status/%s" % key, text))

    def erase_status(self, view, key):
        self._keys.get(view.id(), {}).pop(key, None)
        self.log.append(("erase_status/%s" % key, ""))

    def keyed(self, view):
        return dict(self._keys.get(view.id(), {}))

    def reads(self, text, view=None):
        """Is `text` on the bar right now -- transient or keyed?"""
        if text == self.showing:
            return True
        return view is not None and text in self.keyed(view).values()

    def clear(self):
        self.showing, self.showing_writer = "", None
        del self.messages[:]
        del self.log[:]
        self._keys.clear()


BAR = StatusBar()
# One surface for the whole harness. A probe that wants only its own
# messages still reads BAR.messages (or replaces this, as twin_probe and
# save_probe do); a probe that asks what the READER sees asks BAR.reads().
sublime.status_message = BAR.message


class Selection(list):
    changed = None                      # on_selection_modified, when set
    late = 0                            # ticks to wait; 0: during the call
    owner = None                        # the view, for Sublime's describer
    _handling = False

    def clear(self):
        del self[:]
        self.tell()

    def add(self, region):
        self.append(region)
        self.tell()

    def tell(self):
        # Sublime's own writer first, and whether or not a plugin listens:
        # the bar is repainted by the editor, not by on_selection_modified.
        if self.owner is not None:
            BAR.describe(self.owner)
        if self.changed is None:
            return
        if self.late:
            later(self._deliver, self.late)
        else:
            self._deliver()

    def _deliver(self):
        if self._handling:
            return                      # never re-entrant (see the docstring)
        self._handling = True
        try:
            self.changed()
        finally:
            self._handling = False


class Buffer:
    """What the views of one buffer share (see the module's docstring)."""
    _ids = [1]
    per_view_folds = False              # a probe's choice, per new buffer

    def __init__(self):
        self.id = Buffer._ids[0]
        Buffer._ids[0] += 1
        self.per_view = Buffer.per_view_folds
        self.text = ""
        self.folds = []                 # [begin, end] pairs, when shared
        self.edits = []                 # (begin, end, old text), for undo()
        self.starts = None              # line starts of the text
        self._views = []                # the views on it, open ones only
        # Its phantoms, whichever view added them (sublime.PhantomStore).
        self.phantoms = sublime.PhantomStore()

    def views(self):
        return [sublime.fresh(view) for view in self._views]


def _shared(name):
    """An attribute of the view that is its buffer's."""
    return property(lambda self: getattr(self.store, name),
                    lambda self, value: setattr(self.store, name, value))


class BufferView(Phantoms):
    line_px = 18.0                      # round 18's line height
    extent = None                       # what layout_extent() answers
    bottom_margin = 0.0                 # see the module's docstring
    _view_ids = [1]                     # BufferView ids, one per view

    text = _shared("text")
    edits = _shared("edits")
    _starts = _shared("starts")

    @property
    def folds(self):
        return self._own_folds if self.store.per_view else self.store.folds

    @folds.setter
    def folds(self, value):
        if self.store.per_view:
            self._own_folds = value
        else:
            self.store.folds = value

    def _fold_holders(self):
        """The views whose folds an edit or a fold of this view touches:
        every view on the buffer when folds are the buffer's, else this
        one alone."""
        return [self] if self.store.per_view else list(self.store._views)

    def __init__(self, buffer=None):
        sublime.made(self)            # open in a window (15g: liveness)
        Phantoms.__init__(self)
        self._id = BufferView._view_ids[0]
        BufferView._view_ids[0] += 1
        self.store = buffer if buffer is not None else Buffer()
        self.store._views.append(self)
        self._own_folds = []
        self.valid = True
        self._window = None
        self.x = 0.0
        self.points = {}                # name -> point, moved by every edit
        self._s = sublime._Settings()
        self._st = {}
        self.read_only = False
        self.refused_edits = 0          # edits a read-only view turned away
        self.selection = Selection([sublime.Region(0)])
        self.selection.owner = self
        self.y = 0.0
        self.calls = {}                 # API name -> how often it was called
        # Commands that do nothing when run: a probe's way to make a splice
        # not take, which a buffer our own code has just checked never does.
        self.dropped = set()

    def clone(self):
        """A second view on this view's buffer: File > New View into File."""
        return BufferView(self.store)

    def close(self):
        """The view goes; its buffer stays with the views left on it."""
        self.valid = False
        if self in self.store._views:
            self.store._views.remove(self)

    def _count(self, name):
        self.calls[name] = self.calls.get(name, 0) + 1

    def phantom_store(self):
        """The buffer's phantoms: the same store from every view of it."""
        return self.store.phantoms

    # -- what every probe's view answers

    def id(self): return self._id
    def sheet_id(self):
        """A tab's id while its window lists it, as on 4213 (find fix D8,
        F2; pwfocus's view_kind); 0 once it is closed (RF-VK 2026-10-31) or
        its window no longer lists it. A view with no window of its own is
        listed by the editor's (sublime.made). Not modelled: 4213 still gives a
        closing tab its real id at on_close (RF-VK); this fake answers 0 once
        close_view has unlisted it -- no row reads it there (smalls review F-c1)."""
        if not self.valid:
            return 0
        window = self._window
        if window is None:
            return self._id
        listed = any(v.id() == self._id for v in window.views())
        return self._id if listed else 0
    def sheet(self):
        return types.SimpleNamespace(id=lambda: self._id, view=lambda: self,
                                     is_transient=lambda: False)
    def buffer_id(self): return self.store.id
    def buffer(self): return self.store
    def is_valid(self): return self.valid
    # Clean unless a probe says otherwise. (The declined-reload rule's B
    # once asked it; under F1 the tab asks first on its marks, asks_first.)
    dirty = False
    def is_dirty(self): return self.dirty
    def window(self): return self._window
    def file_name(self): return None      # a probe's tab names no file
    def line_height(self): return self.line_px
    def layout_extent(self):
        if self.extent is None or self.extent is LAID:
            return (900.0, laid_out.height(self))
        return self.extent
    def viewport_position(self): return (self.x, self.y)
    def em_width(self): return 8.25  # the shield's 11 (Consolas, rig RI-4)
    def viewport_extent(self): return (900.0, 800.0)

    def set_viewport_position(self, p, animate=True):
        y = max(0.0, float(p[1]))
        if self.extent is not None:
            y = min(y, max(0.0, self.layout_extent()[1]
                           - self.viewport_extent()[1] - self.bottom_margin))
        self.x, self.y = float(p[0]), y
    def settings(self): return self._s
    def style(self): return {"background": "#303841"}
    def set_status(self, k, v):
        self._st[k] = v
        BAR.set_status(self, k, v)

    def erase_status(self, k):
        self._st.pop(k, None)
        BAR.erase_status(self, k)

    def get_status(self, k):
        """View.get_status: "" for a key with no line, as Sublime's."""
        return self._st.get(k, "")
    def set_read_only(self, flag): self.read_only = flag
    def is_read_only(self): return self.read_only
    def is_loading(self): return False

    @_fake_time
    def sel(self):
        self._count("sel")
        return self.selection

    # -- the buffer

    @_fake_time
    def size(self):
        self._count("size")
        return len(self.text)

    def substr(self, region):
        return self.text[region.begin():region.end()]

    def lines(self):
        return self.text.split("\n")

    def line(self, point):
        """View.line of a point: its line, the newline excluded."""
        begin = self.text.rfind("\n", 0, point) + 1
        end = self.text.find("\n", point)
        return sublime.Region(begin, len(self.text) if end < 0 else end)

    def line_starts(self):
        """What text_point(i, 0) answers for every line, uncounted."""
        if self._starts is None:
            starts = [0]
            find = self.text.find
            at = find("\n")
            while at >= 0:
                starts.append(at + 1)
                at = find("\n", at + 1)
            self._starts = starts
        return self._starts

    # A line's top in this view's layout: `row_tops(row)` where a probe says
    # how its lines lay out (a clone's rows, the tab's Layout), `LAID` for a
    # clone laid out as the tab is (laid_out.py), else -- a view laid out
    # whole (`extent` None, LAID, or set to the Layout's whole height) --
    # its Layout's rows too, and only a view with a shorter extent of its
    # own (a layout not finished) has rows of line_px. A fake
    # that claims a laid-out extent over line-height rows is no view
    # Sublime makes (the reload-place design's fixture class, its 9.1).
    row_tops = None

    def _whole_extent(self):
        """Is the probe's own `extent` the Layout's whole height (a probe
        that sets the laid-out extent by hand: index_order, listing, reopen,
        focus_sel)? A shorter one is a layout not finished."""
        if not isinstance(self.extent, tuple):
            return False
        whole = laid_out.height(self)
        return bool(whole) and abs(self.extent[1] - whole) < 0.5

    def text_to_layout(self, point):
        starts = self.line_starts()
        row = 0
        while row + 1 < len(starts) and starts[row + 1] <= point:
            row += 1
        if self.row_tops is LAID or (self.row_tops is None and (
                self.extent is None or self.extent is LAID
                or self._whole_extent())):
            # Laid out whole: the pages' rows, as the extent says.
            return (0.0, laid_out.row_top(self, row, row * self.line_px))
        if self.row_tops is not None:
            return (0.0, self.row_tops(row))
        return (0.0, row * self.line_px)

    @_fake_time
    def text_point(self, row, col):
        self._count("text_point")
        API["text_point"] += 1
        starts = self.line_starts()
        return starts[min(max(row, 0), len(starts) - 1)] + col

    def run_command(self, name, args=None):
        self._count("run_command")
        if name in self.dropped:
            return
        from PdfPane.core import pdfpane
        command = getattr(pdfpane, "".join(
            word.title() for word in name.split("_")) + "Command")
        command(self).run(None, **(args or {}))

    @_fake_time
    def insert(self, edit, point, text):
        """pdf_pane_touch's half (save net v3.10): the real command runs."""
        self._count("insert")
        if self.read_only:
            self.refused_edits += 1
            return 0
        self._edit(point, point, text)
        return len(text)

    @_fake_time
    def erase(self, edit, region):
        self._count("erase")
        if self.read_only:
            self.refused_edits += 1
            return
        self._edit(region.begin(), region.end(), "")

    @_fake_time
    def replace(self, edit, region, text):
        self._count("replace")
        if self.read_only:
            self.refused_edits += 1
            return
        self._edit(region.begin(), region.end(), text)

    def undo(self):
        """Edit > Undo from the menu: the last edit, taken back."""
        begin, end, old = self.edits.pop()
        self._edit(begin, end, old, undoable=False)

    def _edit(self, a, b, text, undoable=True):
        old = self.text[a:b]
        prefix = 0
        limit = min(len(old), len(text))
        while prefix < limit and old[prefix] == text[prefix]:
            prefix += 1
        suffix = 0
        while suffix < limit - prefix \
                and old[len(old) - 1 - suffix] == text[len(text) - 1 - suffix]:
            suffix += 1
        start = a + prefix              # the first changed character
        old_end = b - suffix            # where the change ended in the old text
        delta = len(text) - len(old)
        if undoable:
            self.edits.append((a, a + len(text), old))
        self.text = self.text[:a] + text + self.text[b:]
        self._starts = None

        def moved(point):
            if point <= start:
                return point
            if point >= old_end:
                return point + delta
            return start

        def carried(point):
            # Rule S's map for the named points (the module's docstring):
            # the edit's own region, no diff.
            if point < a or (point == a and a < b):
                return point
            if point == a:
                return point + len(text)        # pushed (le-rig8 S0-D6)
            return max(a, point + delta)

        # The buffer's phantoms, once: every view of it shows them.
        at = self.store.phantoms.at
        for phantom_id, point in at.items():
            at[phantom_id] = moved(point)
        for view in list(self.store._views):
            for name, point in view.points.items():
                view.points[name] = carried(point)
            view._move_selection(moved)
        # Every view's folds when they are its own, the buffer's once.
        for view in ([self] if not self.store.per_view
                     else list(self.store._views)):
            folds = []
            for begin, end in view.folds:
                if end <= start:
                    folds.append([begin, end])
                elif begin >= old_end:
                    folds.append([begin + delta, end + delta])
                else:
                    # Round 19: the start goes to the first changed
                    # character, and the end moves like any point.
                    folds.append([start, moved(end)])
            view.folds = folds

    # -- folds

    @_fake_time
    def fold(self, region):
        self._count("fold")
        begin, end = region.begin(), region.end()
        if begin == end:
            return False
        self._to_fold_end(begin, end)
        if any(a <= begin and end <= b for a, b in self.folds):
            return False
        kept = []
        for a, b in self.folds:
            if b < begin or a > end:
                kept.append([a, b])
            else:
                begin, end = min(a, begin), max(b, end)
        kept.append([begin, end])
        self.folds = sorted(kept)
        return True

    def _to_fold_end(self, begin, end):
        """Rule 2: a point inside the folded region goes to its end, in
        every view the fold belongs to."""
        def moved(point):
            return end if begin < point < end else point
        for view in self._fold_holders():
            view._move_selection(moved)

    def _move_selection(self, moved):
        """Move this view's selection by `moved`, and tell if it moved. The
        same Region where nothing moved: a probe may compare them."""
        shifted = [region if (moved(region.a), moved(region.b))
                   == (region.a, region.b)
                   else sublime.Region(moved(region.a), moved(region.b))
                   for region in self.selection]
        if any(a is not b for a, b in zip(shifted, self.selection)):
            self.selection[:] = shifted
            self.selection.tell()

    @_fake_time
    def unfold(self, region):
        self._count("unfold")
        begin, end = region.begin(), region.end()
        gone = [f for f in self.folds
                if (f[0] < end and f[1] > begin)
                or (f[0] == f[1] and begin <= f[0] <= end)]
        self.folds = [f for f in self.folds if f not in gone]
        return [sublime.Region(a, b) for a, b in gone]

    def folded_regions(self):
        return [sublime.Region(a, b) for a, b in self.folds]

    # -- find

    def find(self, pattern, start, flags=0):
        """View.find, through the stand-in (see the module's docstring)."""
        F = sublime.FindFlags
        literal, whole_word = bool(flags & F.LITERAL), bool(flags & F.WHOLEWORD)
        if literal and whole_word:
            return sublime.Region(-1, -1)       # rule 6's quirk
        found = STAND_IN.search(self.text, pattern, start, literal,
                                bool(flags & F.IGNORECASE), whole_word,
                                bool(flags & F.REVERSE), bool(flags & F.WRAP))
        return sublime.Region(*found) if found else sublime.Region(-1, -1)

    def hidden_phantoms(self):
        """Phantoms a fold starts at or covers (step 0, item 14)."""
        return sorted(phantom_id
                      for phantom_id, point in self.phantom_at.items()
                      if any(a == point or a <= point < b
                             for a, b in self.folds))

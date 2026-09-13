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

`RealPhantomSet` is PhantomSet.update() copied out of `Lib/python33/sublime.py`
of ST 4200, moved here from phantom_probe.py so that two probes share one
copy. Its three sublime_api calls go to the view, as the real ones do, and
are counted in API.
"""
import time

import sublime

API = {"text_point": 0, "query_phantoms": 0, "add_phantom": 0, "erase": 0}


# -- Sublime's own Phantom/PhantomSet, from Lib/python33/sublime.py (4200).

class RealPhantom:
    def __init__(self, region, content, layout, on_navigate=None):
        self.region = region
        self.content = content
        self.layout = layout
        self.on_navigate = on_navigate
        self.id = None

    def to_tuple(self):
        return ((self.region.a, self.region.b), self.content, self.layout,
                self.on_navigate)


class RealPhantomSet:
    def __init__(self, view, key=""):
        self.view = view
        self.key = key
        self.phantoms = []

    def update(self, new_phantoms):
        new_phantoms = {p.to_tuple(): p for p in new_phantoms}
        # Where the view has moved each phantom to since it was put there:
        # the half of the diff that decides whether a phantom is kept.
        API["query_phantoms"] += len(self.phantoms)
        regions = self.view.query_phantoms([p.id for p in self.phantoms])
        for phantom, region in zip(self.phantoms, regions):
            phantom.region = region
        current = {p.to_tuple(): p for p in self.phantoms}
        for key, p in new_phantoms.items():
            try:
                p.id = current[key].id
            except KeyError:
                API["add_phantom"] += 1
                p.id = self.view.add_phantom(self.key, p.region, p.content,
                                             p.layout, p.on_navigate)
        new_ids = set([p.id for p in new_phantoms.values()])
        for p in self.phantoms:
            if p.id not in new_ids:
                API["erase"] += 1
                self.view.erase_phantom_by_id(p.id)
        self.phantoms = [p for p in new_phantoms.values()]


def _fake_time(method):
    """Charge the time spent in here to the fake, not to the viewer."""
    def timed(self, *args, **kwargs):
        start = time.perf_counter()
        try:
            return method(self, *args, **kwargs)
        finally:
            self.fake_seconds += time.perf_counter() - start
    return timed


class Phantoms:
    """The view's side of those three calls: where each phantom is now.

    Timed as the fake's, because they are: in the editor they are API calls
    whose cost the harness cannot see. Inside a timed apply_phantoms()
    query_phantoms builds a Region per phantom, and until these were taken
    off, one page redelivered at 338 pages read 1.1 ms against the 0.8 ms
    phantom_probe measured before the PhantomSet moved here.
    """

    def __init__(self):
        self.phantom_at = {}            # id -> point
        self._next_id = 0
        self.fake_seconds = 0.0

    @_fake_time
    def add_phantom(self, key, region, content, layout, on_navigate=None):
        self._next_id += 1
        self.phantom_at[self._next_id] = region.a
        return self._next_id

    @_fake_time
    def query_phantoms(self, ids):
        return [sublime.Region(self.phantom_at.get(i, -1)) for i in ids]

    @_fake_time
    def erase_phantom_by_id(self, phantom_id):
        self.phantom_at.pop(phantom_id, None)


# -- a view with a real buffer ------------------------------------------------


class Selection(list):
    def clear(self):
        del self[:]

    def add(self, region):
        self.append(region)


class BufferView(Phantoms):
    line_px = 18.0                      # round 18's line height
    extent = None                       # what layout_extent() answers

    def __init__(self):
        Phantoms.__init__(self)
        self._s = sublime._Settings()
        self._st = {}
        self.text = ""
        self.folds = []                 # [begin, end] pairs, in order
        self.read_only = False
        self.refused_edits = 0          # edits a read-only view turned away
        self.edits = []                 # (begin, end, old text), for undo()
        self.selection = Selection([sublime.Region(0)])
        self.y = 0.0
        self.calls = {}                 # API name -> how often it was called
        # Commands that do nothing when run: a probe's way to make a splice
        # not take, which a buffer our own code has just checked never does.
        self.dropped = set()
        self._starts = None             # line starts of self.text

    def _count(self, name):
        self.calls[name] = self.calls.get(name, 0) + 1

    # -- what every probe's view answers

    def id(self): return 1
    def is_valid(self): return True
    def window(self): return None
    def line_height(self): return self.line_px
    def layout_extent(self): return self.extent
    def viewport_position(self): return (0.0, self.y)
    def viewport_extent(self): return (900.0, 800.0)
    def set_viewport_position(self, p, animate=True): self.y = p[1]
    def settings(self): return self._s
    def style(self): return {"background": "#303841"}
    def set_status(self, k, v): self._st[k] = v
    def erase_status(self, k): self._st.pop(k, None)
    def set_read_only(self, flag): self.read_only = flag
    def is_read_only(self): return self.read_only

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
        from PdfPane import pdfpane
        command = getattr(pdfpane, "".join(
            word.title() for word in name.split("_")) + "Command")
        command(self).run(None, **(args or {}))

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

        for phantom_id, point in self.phantom_at.items():
            self.phantom_at[phantom_id] = moved(point)
        folds = []
        for begin, end in self.folds:
            if end <= start:
                folds.append([begin, end])
            elif begin >= old_end:
                folds.append([begin + delta, end + delta])
            else:
                # Round 19: the start goes to the first changed character,
                # and the end moves like any point.
                folds.append([start, moved(end)])
        self.folds = folds

    # -- folds

    @_fake_time
    def fold(self, region):
        self._count("fold")
        begin, end = region.begin(), region.end()
        if begin == end:
            return False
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

    def hidden_phantoms(self):
        """Phantoms a fold starts at or covers (step 0, item 14)."""
        return sorted(phantom_id
                      for phantom_id, point in self.phantom_at.items()
                      if any(a == point or a <= point < b
                             for a, b in self.folds))

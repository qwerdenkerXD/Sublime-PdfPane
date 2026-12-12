"""One ordered history of a tab's marks (the "better undo", design rev 4).

PURE: no sublime, no mutool, no clock. The Viewer feeds it what the file
says (reads, a save's report) and asks it what may move and what a line
says. Everything here is plain data, JSON-safe, so the same object crosses
a plugin reload, a Split View heir, a reopen and hot exit (9.4).

The model (design 1):

- A MARK is an annotation PdfPane made (id "s:<serial>") or one already in
  the file (id "o:<page>:<number>"). The MARK TABLE holds, per mark, what
  the FILE holds as last known (`file`) and what the tab SHOWS (`shown`):

      file:  {"k": "absent"}                 never written
             {"k": "linked", "snap": sid|None, "text": t}
             {"k": "unlinked", "u": UNLINK RECORD}
             {"k": "unknown", "was": file|None}
      shown: None (gone), or present(T):
             {"snap": sid}    a state the file held (a SNAPSHOT)
             {"intent": t}    typed, not yet written
             {"read": t}      the file's text where PdfPane has no snapshot

  `shown == file_shown(file)` is a SETTLED entry; otherwise it has a
  PENDING EFFECT (1.3), derived, never stored.
- The HISTORY: steps, a position `at`, a SAVE POINT `saved_at` (None:
  unreachable). A step holds, per mark it touches, (mark id, before,
  after) shown states. Undo applies `before`, redo `after`.
- The SNAPSHOT store: {sid: {"cap": capture, "text": decoded, "tool": t}};
  `sid` is the DIGEST of the capture's canonical JSON (3.2), so one state
  is stored once and a password PDF's session keeps only the sid (9.2).

The composer (8.1, 8.2) is here too, complete by construction: every
(direction x step kind x effect) and every refusal has its line.
"""

import copy
import hashlib
import json

try:
    from . import keys              # inside the package
except ImportError:
    import keys                     # the headless suite imports us bare

# -- the snapshot form and its one equality (3.2) -------------------------

def canon(x):
    """The canonical form of a captured PDF object: a number is its printed
    form only, "-0" mapped to "0"; everything else as it is (keys are
    sorted at the dump). The same rule as the scripts' `canon` (renderer's
    _SER_JS); a unit row pins that both give the same bytes."""
    if isinstance(x, dict):
        if x.get("t") == "n":
            s = str(x.get("s"))
            return {"t": "n", "s": "0" if s == "-0" else s}
        return {k: canon(v) for k, v in x.items()}
    if isinstance(x, list):
        return [canon(v) for v in x]
    return x


def canon_json(x):
    """The canonical JSON of a capture: canon, keys sorted, separators
    (",", ":"), every character as itself (ensure_ascii=False)."""
    return json.dumps(canon(x), sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False)


def digest(x):
    """SHA-256 of the canonical JSON in UTF-8, hex: a snapshot's id, and
    what a password PDF's session keeps in its place (9.2)."""
    return hashlib.sha256(canon_json(x).encode("utf-8")).hexdigest()


def same_capture(a, b):
    """EQUALITY (3.2): equal canonical JSON."""
    return canon_json(a) == canon_json(b)


# Numbers a tool cannot carry through (3.2): an integer past 2^31, a real of
# 1e15 or more, a subnormal real.
_SUBNORMAL = 1.1754943508222875e-38


def exotic_number(s):
    """Is the printed number `s` one a mutool cannot carry through?"""
    s = str(s)
    try:
        if "." not in s and "e" not in s.lower():
            return abs(int(s)) >= 2 ** 31
        v = float(s)
    except ValueError:
        return True
    return abs(v) >= 1e15 or (v != 0 and abs(v) < _SUBNORMAL)


def differing_keys(a, b):
    """The keys of two captured dictionaries' forms ({"t": "d", "v": {}})
    whose values differ, as "Key" or "Popup.Key"; each with whether the
    difference is ONLY in exotic numbers. [(key, exotic_only)]."""
    out = []

    def leaves_exotic(x, y):
        # True when every difference between x and y is a number pair one
        # of which is exotic.
        if canon(x) == canon(y):
            return True
        if isinstance(x, dict) and isinstance(y, dict):
            if x.get("t") == "n" and y.get("t") == "n":
                return exotic_number(x["s"]) or exotic_number(y["s"])
            if x.get("t") != y.get("t"):
                return False
            xv, yv = x.get("v"), y.get("v")
            if isinstance(xv, dict) and isinstance(yv, dict):
                if set(xv) != set(yv):
                    return False
                return all(leaves_exotic(xv[k], yv[k]) for k in xv)
            if isinstance(xv, list) and isinstance(yv, list):
                return len(xv) == len(yv) and all(
                    leaves_exotic(p, q) for p, q in zip(xv, yv))
        return False

    def walk(prefix, x, y):
        xv = (x or {}).get("v") or {}
        yv = (y or {}).get("v") or {}
        for key in sorted(set(xv) | set(yv)):
            if key not in xv or key not in yv:
                out.append((prefix + key, False))
            elif canon(xv[key]) != canon(yv[key]):
                out.append((prefix + key, leaves_exotic(xv[key], yv[key])))

    walk("", (a or {}).get("mark", {}).get("dict"),
         (b or {}).get("mark", {}).get("dict"))
    pa, pb = (a or {}).get("popup"), (b or {}).get("popup")
    if (pa is None) != (pb is None):
        out.append(("Popup", False))
    elif pa is not None:
        walk("Popup.", pa.get("dict"), pb.get("dict"))
    return out


# -- states ----------------------------------------------------------------

GONE = None
ABSENT = {"k": "absent"}


def snap_t(sid):
    return {"snap": sid}


def intent_t(text):
    return {"intent": text or ""}


def read_t(text):
    return {"read": text or ""}


def linked(sid, text):
    return {"k": "linked", "snap": sid, "text": text or ""}


def unlinked(record):
    return {"k": "unlinked", "u": record}


def unknown(was=None):
    return {"k": "unknown", "was": was}


def file_shown(file):
    """What a settled entry shows for its file state. A password PDF's
    restored session holds a read text as its digest ("text#", 9.2)."""
    if file["k"] == "linked":
        if file.get("snap"):
            return snap_t(file["snap"])
        if "text#" in file:
            return {"read#": file["text#"]}
        return read_t(file.get("text", ""))
    return GONE


def same_state(a, b):
    return a == b


EFFECTS = ("nothing", "add", "remove", "note", "restore", "relink",
           "relink+restore", "relink+note", "never")
#: The effects that write to a written mark (1.4.2's FILE RULES apply).
WRITE_EFFECTS = ("remove", "note", "restore", "relink", "relink+restore",
                 "relink+note")


def effect_of(file, shown):
    """The effect at the next save of an entry in this state (1.3)."""
    k = file["k"]
    if shown is GONE:
        return "remove" if k == "linked" else "nothing"
    if k == "absent":
        return "add"
    if k == "unknown":
        return "never"                  # 1.4.2 refuses every move to it
    if k == "linked":
        if "intent" in shown or "intent#" in shown:
            return "note"
        if "snap" in shown:
            return "nothing" if shown["snap"] == file.get("snap") \
                else "restore"
        # A read text: the state the file holds when PdfPane has no
        # snapshot of it. Anything else is a target PdfPane cannot write.
        return "nothing" if shown == file_shown(file) else "restore"
    # unlinked
    u = file["u"]
    if "intent" in shown or "intent#" in shown:
        return "relink+note"
    if "snap" in shown and shown["snap"] == u.get("snap"):
        return "relink"
    return "relink+restore"


# -- the mark table --------------------------------------------------------

class Entry:
    """One mark of the table (1.1). `item` is the mark as PdfPane draws and
    names it (the viewer's annot_to_item form). `fits`: the last read's
    verdict for an entry with something pending (hidden while False);
    `uv`: the last read's U verdict for an unlinked entry. `cause`: the
    clause the last rebase by a read or an orphan recorded ("other",
    "unsure", "page", "gone", "linked", "changed", "replies", None: no
    cause known)."""

    __slots__ = ("mid", "item", "file", "shown", "fits", "uv",
                 "unconfirmed", "cause", "obj", "gen")

    def __init__(self, mid, item, file=None, shown=GONE):
        self.mid = mid
        self.item = item
        self.file = file or dict(ABSENT)
        self.shown = shown
        self.fits = True
        self.uv = None
        self.unconfirmed = False
        self.cause = None
        self.obj = int((item or {}).get("obj") or 0)
        self.gen = 0

    @property
    def kind(self):
        return (self.item or {}).get("kind", "")

    @property
    def page(self):
        return int((self.item or {}).get("page", 0))

    def settled(self):
        return self.shown == file_shown(self.file)

    def effect(self):
        return "nothing" if self.settled() else effect_of(self.file,
                                                          self.shown)

    def to_json(self):
        return {"mid": self.mid, "item": self.item, "file": self.file,
                "shown": self.shown, "fits": self.fits, "uv": self.uv,
                "unconfirmed": self.unconfirmed, "cause": self.cause,
                "obj": self.obj, "gen": self.gen}

    @classmethod
    def from_json(cls, d):
        e = cls(d["mid"], d.get("item"), d.get("file"), d.get("shown"))
        e.fits = bool(d.get("fits", True))
        e.uv = d.get("uv")
        e.unconfirmed = bool(d.get("unconfirmed"))
        e.cause = d.get("cause")
        e.obj = int(d.get("obj") or 0)
        e.gen = int(d.get("gen") or 0)
        return e


def kind_word(kind):
    """K (8.1, C6): "note" for a Text mark, else the kind in lower case."""
    return "note" if kind == "Text" else (kind or "mark").lower()


# -- the history -----------------------------------------------------------

UNDO, REDO = "undo", "redo"

# The cap (9.3; C5): soft 500 steps or 256 KB of history JSON, hard 512 KB.
CAP_STEPS = 500
CAP_SOFT_BYTES = 256 * 1024
CAP_HARD_BYTES = 512 * 1024
# Written synchronously under this, coalesced on the async thread above
# (9.1; RQ5).
SYNC_BYTES = 64 * 1024

FORMAT = 1


class Move:
    """A planned move of one step: `changes` [(mid, from, to)], `refused`
    {mid: Refusal} after judge(); `kind` the step's; `index` the step."""

    def __init__(self, direction, index, kind, changes):
        self.direction = direction
        self.index = index
        self.kind = kind
        self.changes = changes
        self.refused = {}
        self.unsure = set()             # mids whose take-back is unsure

    def passing(self):
        return [c for c in self.changes if c[0] not in self.refused]


class Refusal:
    """Why one mark of a move may not move (8.2's causes): `cause` one of
    REFUSALS, `detail` the cause clause's key or the lock's line."""

    __slots__ = ("cause", "detail")

    def __init__(self, cause, detail=None):
        self.cause = cause
        self.detail = detail

    def __repr__(self):
        return "Refusal(%r, %r)" % (self.cause, self.detail)


REFUSALS = ("unknown", "changed since", "unfit", "relink", "over unknown", "replies",
            "replies hidden", "unconfirmed", "unsure redo", "locked",
            "no snapshot", "password restart", "freetext relink")


class Unknown:
    """Why a tab's marks are not known now (unverified-design 3; built by
    viewer.marks_unknown, the one classification): its `state` (the
    table's row), the `fact` it says, the `wait` of a held state (None: not
    held), the `remedy` an Enter's line names and the `undo_remedy` ctrl+z
    and ctrl+y name -- None where the remedy closes or reopens the tab,
    which drops the undo history."""

    __slots__ = ("state", "fact", "wait", "remedy", "undo_remedy")

    def __init__(self, state, fact, wait=None, remedy=None,
                 undo_remedy=None):
        self.state = state
        self.fact = fact
        self.wait = wait
        self.remedy = remedy
        self.undo_remedy = undo_remedy

    @property
    def held(self):
        return self.wait is not None

    def __repr__(self):
        return "Unknown(%r)" % self.state


#: unknown_line's acts besides UNDO and REDO.
NOTE = "note"


def unknown_line(unknown, act):
    """THE ONE builder of a line while the marks are not known
    (unverified-design 3): the note panel's Enter (NOTE) and ctrl+z /
    ctrl+y (UNDO, REDO). Held: "<fact> -- press Enter again <wait>" /
    "-- undo again <wait>"; not held: "<fact> -- your text is in the
    console[; <remedy>]" / "-- not undone[; <undo_remedy>]"."""
    if act == NOTE:
        if unknown.held:
            return "%s -- press Enter again %s" % (unknown.fact, unknown.wait)
        line = "%s -- your text is in the console" % unknown.fact
        remedy = unknown.remedy
    else:
        if unknown.held:
            return "%s -- %s again %s" % (
                unknown.fact, "undo" if act == UNDO else "redo",
                unknown.wait)
        line = "%s -- %s" % (unknown.fact, _done(act))
        remedy = unknown.undo_remedy
    return "%s; %s" % (line, remedy) if remedy else line


class Facts:
    """What the Viewer knows that the history does not, for the file rules
    (1.4.2). The defaults are a tab whose marks are read and fit."""

    #: None (verified), or an Unknown: why the marks are not known
    #: (5.1; unverified-design 3).
    unverified = None
    #: A password PDF whose memory-only parts are gone (D3, a restart).
    password_restart = False

    def locked(self, entry, op):
        """The file's lock refusing op ("remove" or "note") on the entry,
        as today's refusal() line, or None."""
        return None

    def replies(self, entry):
        """The counting replies of the entry's object (5.6): [(reply n,
        "mark" | "hidden")]."""
        return []


class History:

    def __init__(self, password=False):
        self.steps = []
        self.at = 0
        self.saved_at = 0
        self.table = {}
        self.snaps = {}
        # Own writes per object number (5.3): bumped by every own write.
        self.own = {}
        # What unsure saves SENT (5.4): {(mid, effect, json of target)}.
        self.sent_unsure = set()
        self.seq = 0                    # the unlink records' sequence
        self.password = password
        # Named lines (8.2): {(mid, effect): line generation}.
        self.named = {}

    # -- the snapshot store ----------------------------------------------

    def add_snap(self, cap, text="", tool=""):
        """Store a capture; its sid (the digest). A capture already held
        keeps its first text and tool."""
        sid = digest(cap)
        if sid not in self.snaps or self.snaps[sid].get("cap") is None:
            self.snaps[sid] = {"cap": cap, "text": text or "", "tool": tool}
        return sid

    def snap_cap(self, sid):
        held = self.snaps.get(sid)
        return held.get("cap") if held else None

    def snap_text(self, sid):
        held = self.snaps.get(sid)
        return (held or {}).get("text")

    def text_of_state(self, state):
        """The decoded text a shown state carries (for the bubble, the
        console, Discard's list, the hovers; 3.2), or None when the text is
        gone (a password PDF after a restart)."""
        if state is GONE:
            return None
        if "intent" in state:
            return state["intent"]
        if "read" in state:
            return state["read"]
        if "snap" in state:
            return self.snap_text(state["snap"])
        return None                     # a digest: gone since a restart

    # -- the table ---------------------------------------------------------

    def entry(self, mid):
        return self.table.get(mid)

    def track_file_mark(self, mid, item, text):
        """A mark already in the file, read: settled, linked with no
        snapshot (today's text is its base until a script captures it)."""
        e = self.table.get(mid)
        if e is None:
            e = Entry(mid, dict(item), linked(None, text), read_t(text))
            self.table[mid] = e
        return e

    def new_mark(self, mid, item):
        """A mark PdfPane makes: never written, not yet shown."""
        e = Entry(mid, dict(item), dict(ABSENT), GONE)
        self.table[mid] = e
        return e

    # -- steps -------------------------------------------------------------

    def act(self, kind, changes):
        """A step of his (1.2): `changes` [(mid, before, after)]. The redo
        branch goes; a save point in it goes with it. Returns the step."""
        if self.saved_at is not None and self.saved_at > self.at:
            self.saved_at = None
        del self.steps[self.at:]
        step = {"kind": kind, "marks": [[m, b, a] for m, b, a in changes]}
        for mid, _before, after in changes:
            self.table[mid].shown = after
        self.steps.append(step)
        self.at += 1
        self.collect()
        return step

    def discard(self):
        """Discard (6): one step sending every mark with a pending effect
        to its file state; the save point moves after it (B5). None when
        nothing is pending."""
        changes = [(e.mid, e.shown, file_shown(e.file))
                   for e in self.pending_entries()]
        if not changes:
            return None
        step = self.act("discard", changes)
        self.saved_at = self.at
        return step

    def can_undo(self):
        return self.at > 0

    def can_redo(self):
        return self.at < len(self.steps)

    def plan(self, direction):
        """The move ctrl+z or ctrl+y would make, or None at an end."""
        if direction == UNDO:
            if not self.can_undo():
                return None
            index = self.at - 1
            step = self.steps[index]
            changes = [(m, a, b) for m, b, a in step["marks"]]
        else:
            if not self.can_redo():
                return None
            index = self.at
            step = self.steps[index]
            changes = [(m, b, a) for m, b, a in step["marks"]]
        return Move(direction, index, step["kind"], changes)

    def judge(self, move, facts=None):
        """1.4's rules on each mark of `move`; fills move.refused (and
        move.unsure: a take-back of an op an unsure save sent)."""
        if move is None:
            return None
        facts = facts or Facts()
        for mid, start, to in move.changes:
            e = self.table.get(mid)
            refusal = self._judge_one(move, e, start, to, facts)
            if refusal is not None:
                move.refused[mid] = refusal
        return move

    def _judge_one(self, move, e, start, to, facts):
        if e is None:
            return Refusal("changed since", None)
        sent_unsure = self._unsure_key(e) in self.sent_unsure \
            if not e.settled() else False
        # 1.4.1: the state the step expects.
        if e.shown != start:
            if move.direction == REDO and self._redo_was_unsure(e, to):
                return Refusal("unsure redo")
            return Refusal("changed since", e.cause)
        if to is not GONE and e.file["k"] == "unknown":
            return Refusal("over unknown", e.cause)
        result = effect_of(e.file, to) if to != file_shown(e.file) \
            else "nothing"
        if sent_unsure and move.direction == UNDO:
            move.unsure.add(e.mid)
        if result == "add" and to is not None and "intent#" in to:
            return Refusal("password restart")
        if result not in WRITE_EFFECTS:
            return None
        # 1.4.2: the FILE RULES, for a write to a written mark.
        if facts.unverified:
            return Refusal("unknown", facts.unverified)
        if move.direction == REDO and self._redo_was_unsure(e, to) \
                and not e.fits:
            return Refusal("unsure redo")
        # A save of the mark never confirmed: said before any fit, which
        # PdfPane's own unconfirmed write may explain (AC8: no cause PdfPane
        # did not observe).
        if e.unconfirmed:
            return Refusal("unconfirmed")
        if result.startswith("relink"):
            if e.uv is not None and e.uv != "ok":
                return Refusal("relink", (e.uv, e.cause))
        elif not e.fits:
            return Refusal("unfit", e.cause)
        if to is not None and ("intent#" in to or "read#" in to):
            # A text a password PDF kept in memory only, gone with a
            # restart (D3).
            return Refusal("password restart")
        if result == "relink+note" and e.kind == "FreeText":
            # B9's limit reached by a move: mupdf draws a FreeText from its
            # text, and one run cannot redraw a mark it relinks (its page
            # keeps the annotation list it loaded before the relink,
            # MEASURED 1.23.10 and 1.28.5) -- the text would go in under
            # the old look (review F2).
            return Refusal("freetext relink")
        op = "remove" if result == "remove" else "note"
        line = facts.locked(e, op)
        if line:
            return Refusal("locked", line)
        if result in ("restore", "relink+restore"):
            sid = (to or {}).get("snap")
            if sid is None:
                return Refusal("no snapshot")
            if self.snap_cap(sid) is None:
                return Refusal("password restart" if sid in self.snaps
                               else "no snapshot")
        if result == "relink":
            u = e.file["u"]
            if self.snap_cap(u.get("snap")) is None and not facts \
                    .password_restart and u.get("snap") not in self.snaps:
                return Refusal("no snapshot")
        if result == "remove":
            replies = facts.replies(e)
            if replies:
                hidden = any(kind == "hidden" for _n, kind in replies)
                return Refusal("replies hidden" if hidden else "replies")
        return None

    def _unsure_key(self, e):
        return (e.mid, e.effect(), json.dumps(e.shown, sort_keys=True))

    def _redo_was_unsure(self, e, to):
        """Was the op a redo to `to` would make sent by an unsure save?"""
        if to == file_shown(e.file):
            return False
        key = (e.mid, effect_of(e.file, to), json.dumps(to, sort_keys=True))
        return key in self.sent_unsure

    def refusal_to_say(self, move):
        """(mid, Refusal) a refused move's line names: an Unknown first --
        a Discard refused whole for marks not known says so, never another
        mark's own cause (the review of 2fcb643, F8) -- else the first
        refused mark in the step's order."""
        refused = [(m, move.refused[m]) for m, _s, _t in move.changes
                   if m in move.refused]
        for mid, refusal in refused:
            if refusal.cause == "unknown":
                return mid, refusal
        return refused[0]

    def commit(self, move):
        """Apply a judged move. A single-mark step moves only when nothing
        refused it; a discard step moves per mark (1.4.3): the marks that
        refused leave the step. D9: a refused single step does not move,
        and `at` never passes a step without applying it. True if moved."""
        if move is None:
            return False
        if move.kind != "discard" and move.refused:
            return False
        if any(r.cause == "unknown" for r in move.refused.values()):
            # Not known now (unverified-design 8): a Discard step does not
            # move per mark over marks nobody could judge -- the marks
            # that refused would leave the step for good.
            return False
        step = self.steps[move.index]
        for mid, _start, to in move.passing():
            self.table[mid].shown = to
        if move.refused:
            step["marks"] = [m for m in step["marks"]
                             if m[0] not in move.refused]
        self.at = move.index if move.direction == UNDO else move.index + 1
        self.collect()
        return True

    # -- derivation (1.3) --------------------------------------------------

    def pending_entries(self):
        """The entries with a pending effect, in 1.3's order: marks no
        applied step touches first (by mark id), then by the latest applied
        step that touched the mark, then mark id."""
        latest = {}
        for i, step in enumerate(self.steps[:self.at]):
            for mid, _b, _a in step["marks"]:
                latest[mid] = i
        out = [e for e in self.table.values()
               if not e.settled() and e.effect() not in ("nothing",
                                                          "never")]
        out.sort(key=lambda e: (e.mid in latest, latest.get(e.mid, -1),
                                e.mid))
        return out

    def pending_count(self):
        return len(self.pending_entries())

    def untracked_count(self):
        """Pending entries no step holds: changes older than what the
        history keeps (the cap) or a bad mirror's -- what ctrl+z at the
        start cannot reach (8.2's start line with a count)."""
        used = {m[0] for step in self.steps for m in step["marks"]}
        return sum(1 for e in self.pending_entries() if e.mid not in used)

    # -- the dot (4) -------------------------------------------------------

    def dot(self):
        """The small key's value (4.1): {at, saved_at, pending}."""
        return {"at": self.at, "saved_at": self.saved_at,
                "pending": self.pending_count()}

    def wants_dot(self):
        return dot_wanted(self.dot())

    def saved(self):
        """A completed save, writing or not (4.3)."""
        self.saved_at = self.at

    # -- the file's answers (5.2, 5.3) -------------------------------------

    def rebase(self, mid, old, new):
        """Replace shown state `old` of `mid` by `new` in place: in every
        step holding it, and the entry's own (5.3)."""
        if old == new:
            return
        for step in self.steps:
            for m in step["marks"]:
                if m[0] != mid:
                    continue
                if m[1] == old:
                    m[1] = copy.deepcopy(new)
                if m[2] == old:
                    m[2] = copy.deepcopy(new)
        e = self.table.get(mid)
        if e is not None and e.shown == old:
            e.shown = copy.deepcopy(new)

    def bump_own(self, obj):
        """PdfPane wrote object `obj` (5.3)."""
        if obj:
            key = str(int(obj))
            self.own[key] = self.own.get(key, 0) + 1

    def own_count(self, obj):
        return self.own.get(str(int(obj or 0)), 0)

    def follow(self, e, file, cause):
        """A settled entry follows the file (5.2): file and shown become
        what the read shows; `cause` recorded."""
        e.file = file
        e.shown = file_shown(file)
        e.cause = cause
        e.fits = True

    def orphaned(self, e, cause, file=None):
        """An op the flush orphaned (5.3): file := what the report read,
        else unknown; shown the same, gone over unknown; its cause."""
        if file is None:
            file = unknown(e.file if e.file["k"] == "linked" else None) \
                if e.file["k"] != "absent" else dict(ABSENT)
        e.file = file
        e.shown = file_shown(file)
        e.cause = cause
        e.fits = True

    def unsure(self, entries):
        """A save that cannot tell (5.4): what it sent goes into the
        sent-unsure set; an op on a written mark leaves it `unconfirmed`.
        The file state does not move; the op stays pending."""
        for e in entries:
            self.sent_unsure.add(self._unsure_key(e))
            if e.file["k"] != "absent":
                e.unconfirmed = True

    # -- the cap (9.3) -----------------------------------------------------

    def collect(self):
        """Entries no step references and that are settled leave the
        table (9.3)."""
        used = {m[0] for step in self.steps for m in step["marks"]}
        for mid in [mid for mid, e in self.table.items()
                    if mid not in used and e.settled()]:
            del self.table[mid]
        held = set()
        for e in self.table.values():
            for state in (e.shown, file_shown(e.file)):
                if state and "snap" in state:
                    held.add(state["snap"])
            if e.file["k"] == "unlinked":
                held.add(e.file["u"].get("snap"))
            if e.file["k"] == "unknown" and e.file.get("was"):
                held.add(e.file["was"].get("snap"))
        for step in self.steps:
            for _m, b, a in step["marks"]:
                for state in (b, a):
                    if state and "snap" in state:
                        held.add(state["snap"])
        for sid in [s for s in self.snaps if s not in held]:
            del self.snaps[sid]

    def cap(self, size=None):
        """Past the soft cap the oldest steps go, shifting `at` and
        `saved_at`; a save point that would go becomes None (B11). `size`
        measures what the steps hold -- the steps and the snapshot store,
        the part dropping steps frees (steps_size; tests pass their own):
        the table's pending entries are the pending list's, which no cap
        may drop, so a dump they fill past the soft cap would otherwise
        cost every step and free nothing. Returns how many steps went."""
        size = size or steps_size
        went = 0
        while self.steps and (len(self.steps) > CAP_STEPS
                              or size(self) > CAP_SOFT_BYTES):
            self.steps.pop(0)
            went += 1
            self.at = max(0, self.at - 1)
            if self.saved_at is not None:
                self.saved_at = None if self.saved_at == 0 \
                    else self.saved_at - 1
        if went:
            self.collect()
        return went

    # -- persistence (9) ---------------------------------------------------

    def dump(self, memory_only=None):
        """The history key's value. A password PDF's (`password`) holds no
        snapshot and no text: the sids are their digests (9.2, B4)."""
        stripped = self.password if memory_only is None else memory_only
        snaps = {}
        for sid, held in self.snaps.items():
            snaps[sid] = ({"tool": held.get("tool", "")} if stripped
                          else dict(held))
        table = {}
        for mid, e in self.table.items():
            d = e.to_json()
            if stripped:
                # His typed text stays only where it is still to be
                # written (as pdf_pane_pending holds it, D3); a written one
                # is the document's text now.
                keep = not e.settled() and e.shown is not None and \
                    "intent" in e.shown
                d = _strip_texts(d, keep_intent=keep)
                if d.get("item"):
                    d["item"] = dict(d["item"], contents="")
            table[mid] = d
        steps = self.steps
        if stripped:
            # A typed text kept on its entry (pending) is kept where the
            # steps hold it too, so the states still compare equal.
            kept = {(mid, e.shown["intent"]) for mid, e in self.table.items()
                    if not e.settled() and e.shown is not None
                    and "intent" in e.shown}
            steps = [{"kind": s["kind"], "marks": [
                [m] + [state if state is not None and "intent" in state
                       and (m, state["intent"]) in kept
                       else _strip_texts(state) for state in (b, a)]
                for m, b, a in s["marks"]]} for s in steps]
        return {"format": FORMAT, "at": self.at, "saved_at": self.saved_at,
                "steps": steps, "table": table, "snaps": snaps,
                "own": dict(self.own),
                "unsure": sorted(list(k) for k in self.sent_unsure),
                "seq": self.seq, "password": self.password,
                "named": [[list(k) if isinstance(k, tuple) else k, v]
                          for k, v in self.named.items()]}

    @classmethod
    def load(cls, d):
        """dump()'s value back; raises ValueError on a bad one."""
        if not isinstance(d, dict) or d.get("format") != FORMAT:
            raise ValueError("not a history of format %d" % FORMAT)
        h = cls(password=bool(d.get("password")))
        h.steps = [{"kind": s["kind"],
                    "marks": [list(m) for m in s["marks"]]}
                   for s in d["steps"]]
        h.at = int(d["at"])
        saved = d.get("saved_at")
        h.saved_at = None if saved is None else int(saved)
        h.table = {mid: Entry.from_json(e)
                   for mid, e in d["table"].items()}
        h.snaps = {sid: dict(v) for sid, v in d.get("snaps", {}).items()}
        h.own = {str(k): int(v) for k, v in d.get("own", {}).items()}
        h.sent_unsure = {tuple(k) for k in d.get("unsure", [])}
        h.seq = int(d.get("seq", 0))
        h.named = {}
        for k, v in d.get("named", []):
            h.named[tuple(k) if isinstance(k, list) else k] = v
        if not 0 <= h.at <= len(h.steps):
            raise ValueError("position %d outside %d steps"
                             % (h.at, len(h.steps)))
        for step in h.steps:
            for mid, _b, _a in step["marks"]:
                if mid not in h.table:
                    raise ValueError("a step names %r, not in the table"
                                     % mid)
        return h


def text_digest(text):
    """A text's stand-in in a password PDF's session (9.2, B3)."""
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def _strip_texts(d, keep_intent=False):
    """A dump part without the document's texts: read texts, file texts
    and typed texts as digests ("read#", "text#", "intent#"); an entry's
    own typed text still to be written stays (`keep_intent`, D3)."""
    if isinstance(d, dict):
        out = {}
        for k, v in d.items():
            if k == "read" and isinstance(v, str):
                out["read#"] = text_digest(v)
            elif k == "text" and isinstance(v, str):
                out["text#"] = text_digest(v)
            elif k == "intent" and isinstance(v, str) and not keep_intent:
                out["intent#"] = text_digest(v)
            elif k == "item":
                out[k] = v
            else:
                out[k] = _strip_texts(v, keep_intent)
        return out
    if isinstance(d, list):
        return [_strip_texts(v, keep_intent) for v in d]
    return d


def steps_size(h):
    """The bytes of a history's steps and snapshot store, dumped (cap)."""
    return len(json.dumps(h.steps)) + len(json.dumps(h.snaps))


def dot_wanted(dot):
    """The ONE predicate of the dot (4.1), on the small key's value: the
    dot is wanted when the save point is unreachable, the position is not
    at it, or something is pending."""
    if not dot:
        return False
    return (dot.get("saved_at") is None or dot.get("at") != dot.get(
        "saved_at") or bool(dot.get("pending")))


def fingerprint(pending_items, dot):
    """The history key's FINGERPRINT (9.1): a digest of the pending mirror
    and of the dot key, as they were written with it."""
    blob = json.dumps([pending_items or [], dot or {}], sort_keys=True,
                      separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def fallback(ops, dot):
    """A BAD MIRROR's history (9.4): each pending op one step, in order;
    `ops` [(kind, mid, before, after, entry)] as the Viewer rebuilt them
    from pdf_pane_pending. `saved_at` None when the restored dot key
    wanted the dot (D7 kept), else 0."""
    h = History()
    for kind, mid, before, after, entry in ops:
        h.table[mid] = entry
        entry.shown = before
        h.act(kind, [(mid, before, after)])
    h.saved_at = None if dot_wanted(dot) else 0
    return h


# -- the composer (8.1, 8.2) ----------------------------------------------

HEADS = {
    (UNDO, "add"): "took back the {K}",
    (REDO, "add"): "put back the {K}",
    (UNDO, "remove"): "the {K} is back",
    (REDO, "remove"): "removed the {K} again",
    (UNDO, "note"): "took back the note's edit",
    (REDO, "note"): "put back the note's edit",
}
UNSURE_HEAD = "took back that change"

# The effect clause: the mark's state after the move (1.3).
EFFECT_CLAUSES = {
    "nothing present": "as saved in {X}",
    "nothing absent": "it was never saved",
    "nothing unlinked": "{X} does not have it",
    "nothing unknown": "PdfPane does not know what {X} holds of it",
    "add": "not saved yet",
    "remove": "removed from {X} on the next save",
    "note": "your text is written on the next save",
    "restore": "its earlier text goes back into {X} on the next save",
    "relink": "put back into {X} on the next save",
    "relink+restore": "put back into {X} with its earlier text on the next "
                      "save",
    "relink+note": "put back into {X} with your text on the next save",
    "unsure": "PdfPane cannot tell whether {X} already has it",
}
# A note step's REDO puts back the edit's text, the LATER one: the restore
# clauses say so (8.1's "its earlier text" is the undo's; on a redo it
# would not be true -- the build's wording, a class-1 fix).
REDO_NOTE_CLAUSES = {
    "restore": "its later text goes back into {X} on the next save",
    "relink+restore": "put back into {X} with its later text on the next "
                      "save",
}
#: Formatted at the read with this platform's keys (keys.name).
HINTS = {UNDO: "{redo} to redo", REDO: "{undo} to undo"}
NOTE_CONTINUES = "(the note continues; hover or click it)"

STEP_KINDS = ("add", "remove", "note")


def effect_key(file, shown):
    """The EFFECT clause's key for a mark in this state (8.1)."""
    effect = "nothing" if shown == file_shown(file) else effect_of(file,
                                                                    shown)
    if effect == "never":
        effect = "nothing"
    if effect != "nothing":
        return effect
    if shown is not GONE:
        return "nothing present"
    k = file["k"]
    return {"absent": "nothing absent", "unlinked": "nothing unlinked",
            "linked": "nothing unlinked", "unknown": "nothing unknown"}[k]


def move_line(direction, step_kind, kind, effect, name, unsure=False,
              continues=False):
    """The bar line of a move (8.1): `PdfPane: <head> -- <effect> --
    <hint>`; an unsure take-back's head and effect (5.4)."""
    if unsure:
        head, clause = UNSURE_HEAD, EFFECT_CLAUSES["unsure"]
    else:
        head = HEADS[(direction, step_kind)]
        clause = EFFECT_CLAUSES[effect]
        if direction == REDO and step_kind == "note":
            clause = REDO_NOTE_CLAUSES.get(effect, clause)
    line = "PdfPane: %s -- %s -- %s" % (
        head.format(K=kind_word(kind)), clause.format(X=name),
        HINTS[direction].format(redo=keys.name(keys.REDO),
                                undo=keys.name(keys.UNDO)))
    return line + (" " + NOTE_CONTINUES if continues else "")


def _done(direction):
    return "not undone" if direction == UNDO else "not redone"


CAUSE_KNOWN = "(it was changed by another program)"
CAUSE_UNKNOWN = "(it no longer reads as PdfPane left it)"
CAUSE_OWN = "(PdfPane's own earlier save may have changed it)"


def cause_clause(cause):
    """8.5: "(it was changed by another program)" only when PdfPane knows
    it (`cause` "other"); PdfPane's own unsure write keeps its own clause;
    else no cause."""
    if cause == "other":
        return CAUSE_KNOWN
    if cause == "unsure":
        return CAUSE_OWN
    return CAUSE_UNKNOWN


def cause_known(own_now, own_at, on_snapshot, same_tool, keys):
    """8.5's rule: is the cause "another program" (True) or not named?
    All must hold: no own write of the object since the compared state
    (`own_now == own_at`); the compare on the capturing tool, or across
    tools on a snapshot (`on_snapshot`); and a differing key other than
    exotic numbers (`keys` [(key, exotic_only)])."""
    if own_now != own_at:
        return False
    if not (same_tool or on_snapshot):
        return False
    return any(not exotic for _key, exotic in keys) if keys else True


# A relink's read verdict (renderer's unlinkVerdict) as its refusal names
# it. The mark's own checks come first ("gone", "changed"); then "page"
# only where its page object is a page at another index (it moved), and
# "nopage" where that object is no page of the file any more.
RELINK_CAUSES = {
    "page": "(its page is not where it was)",
    "nopage": "(the page it was on is gone from the file)",
    "gone": "(it is gone from the file)",
    "linked": "(it is linked elsewhere now)",
}

# An orphan's cause as its console line and a later step's refusal over
# it name it (5.3, 8.2: "was not written (<the orphan's cause>)").
ORPHAN_CAUSES = {
    "page": "its page is gone",
    "locked": "it is locked in the file",
    "unsure": "PdfPane's own earlier save may have changed it",
    "other": "changed by another program",
    "moved": "its page is not the page it was removed from",
    "gone": "it is gone from the file",
    "linked": "it is linked elsewhere in the file now",
    "changed": "it no longer reads as PdfPane left it",
    "replies": "it has replies in the file",
    "exotic": "it holds a number PdfPane cannot write back exactly"}


def refusal_line(direction, refusal, kind, name, again=None):
    """The bar line of a refused move (8.2): nothing moved."""
    K = kind_word(kind)
    done = _done(direction)
    c = refusal.cause
    if c == "unknown":
        return unknown_line(refusal.detail, direction)
    if c == "changed since" and refusal.detail == "password restart":
        # A password PDF's restore pending at the exit (9.2): its mark went
        # back to the file's state at the first read; its step says D3's.
        c = "password restart"
    if c == "changed since":
        return ("PdfPane: that %s changed since %s -- %s; older changes "
                "stay as they are" % (K, cause_clause(refusal.detail), done))
    if c == "unfit":
        return ("PdfPane: that %s no longer fits %s as it reads now %s -- %s"
                % (K, name, cause_clause(refusal.detail), done))
    if c == "relink":
        why, cause = refusal.detail if isinstance(refusal.detail, tuple) \
            else (refusal.detail, None)
        why = str(why or "")
        clause = cause_clause(cause) if why.startswith("changed") else \
            RELINK_CAUSES.get(why.split(" ")[0], CAUSE_UNKNOWN)
        return ("PdfPane: that %s is no longer in %s as PdfPane removed it "
                "%s -- not put back" % (K, name, clause))
    if c == "over unknown":
        return ("PdfPane: that %s was not written (%s) -- %s"
                % (K, ORPHAN_CAUSES.get(refusal.detail, "the save could not "
                                        "fit it to the file"), done))
    if c == "replies":
        return ("PdfPane: that %s has replies in %s -- not removed; remove "
                "its replies first" % (K, name))
    if c == "replies hidden":
        return ("PdfPane: that %s has a hidden reply in %s -- not removed "
                "(PdfPane cannot remove a hidden one)" % (K, name))
    if c == "unconfirmed":
        return ("PdfPane: a save of that mark in %s was never confirmed -- %s"
                % (name, done))
    if c == "unsure redo":
        return ("PdfPane: that change no longer fits %s as it reads now "
                "(PdfPane cannot tell whether its last save wrote it) -- not "
                "redone" % name)
    if c == "locked":
        return "%s -- %s" % (str(refusal.detail).split(" -- ")[0], done)
    if c == "no snapshot":
        return ("PdfPane: PdfPane never read back that note's earlier state "
                "from %s -- %s" % (name, done))
    if c == "freetext relink":
        return ("PdfPane: that %s cannot be put back with its later text "
                "(PdfPane cannot redraw a mark in the save that puts it "
                "back) -- %s" % (K, done))
    if c == "password restart":
        return ("PdfPane: %s needs a password, so its earlier note texts "
                "were kept in memory only and are gone since the restart -- "
                "%s" % (name, done))
    raise KeyError(c)


FREETEXT_RELINK = ("PdfPane: save first -- that note is put back on the "
                   "next save, and its text can be changed after")
NOTHING_TO_UNDO = "PdfPane: nothing to undo"
NOTHING_TO_REDO = "PdfPane: nothing to redo"


def start_line(pending):
    """ctrl+z at the history's start (8.2)."""
    if not pending:
        return NOTHING_TO_UNDO
    return ("PdfPane: nothing left to undo -- %d unsaved change(s) are "
            "older than what PdfPane keeps; Discard drops all unsaved "
            "changes" % pending)


# Discard's (6).
def discard_dialog(n):
    return ("Discard %d unsaved change(s)?\n\nThe document is not touched. "
            "%s brings back what still fits it." % (n, keys.name(keys.UNDO)))


def discard_line(n, name):
    return ("PdfPane: discarded %d unsaved change(s) -- %s brings back "
            "what still fits %s" % (n, keys.name(keys.UNDO), name))


def discard_undo_line(back, of, name):
    if back == of:
        return ("PdfPane: brought back %d unsaved change(s) -- %s to "
                "discard them again" % (back, keys.name(keys.REDO)))
    return ("PdfPane: brought back %d of %d -- the others no longer fit %s; "
            "the console lists them" % (back, of, name))


def discard_redo_line(n, name):
    return discard_line(n, name)


# The hover heads (8.2): what an unsaved change says on hover.
HOVER_HEADS = {
    "add": "{K} -- not saved yet, {save} to keep it",
    "remove": "{K} -- will be REMOVED on save",
    "note": "{K} -- edited note, not saved yet",
    "restore": "{K} -- its earlier text goes back on save",
    "relink": "{K} -- will be put back on save",
    "relink+restore": "{K} -- will be put back on save, with its earlier "
                      "text",
    "relink+note": "{K} -- will be put back on save, with your text",
}


def hover_head(effect, kind):
    return HOVER_HEADS[effect].format(K=kind, save=keys.name(keys.SAVE))


# The save's line (4.6).
def save_line(name, wrote=0, removed=0, put_back=0, restored=0):
    """Each effect written, zero counts left out; none: "already holds"."""
    parts = []
    if wrote:
        parts.append("wrote %d mark%s" % (wrote, "" if wrote == 1 else "s"))
    if removed:
        parts.append("removed %d" % removed)
    if put_back:
        parts.append("put back %d" % put_back)
    if restored:
        parts.append("restored %d note%s" % (restored,
                                             "" if restored == 1 else "s"))
    if not parts:
        return "PdfPane: %s already holds all of this -- nothing to write" \
            % name
    if not wrote and len(parts) == 1 and removed:
        return "PdfPane: removed %d mark%s from %s" % (
            removed, "" if removed == 1 else "s", name)
    return "PdfPane: %s into %s" % (", ".join(parts), name)


# The console line of a refused mark's texts (8.2): every text it holds.
def texts_line(kind, page, texts):
    seen = []
    for t in texts:
        if t is not None and t not in seen:
            seen.append(t)
    return ("PdfPane: %s on page %d holds: %s" % (
        kind, page + 1, " / ".join(json.dumps(t) for t in seen))
        if seen else "PdfPane: %s on page %d" % (kind, page + 1))

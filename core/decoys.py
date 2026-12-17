"""Where Sublime's own find landed, read back as what the reader pressed.

The find panel's buttons and toggles dispatch no command and report no state
(docs/PLAN.md, item 1). What they do is move the target view's selection. So
the page line holding the search carries a folded, invisible suffix of
decoys built from the query, and the LANDING of Sublime's find says which
button was pressed and with which options: design B', "the decoy line".

    <host space><prev set + sentinel><current set><next set>

Each set is the same list of variants, every variant twice in a row, each
copy after a two-space separator. The prev set ends with the sentinel: the
query twice, preceded by its regex witness twice when it has one, so every
option combination's last prev-set match is in the sentinel. The selection
is parked reversed over the current set. Find lands in the next set, Find
Prev in the sentinel, a toggle's re-search on the first copy of the first
prev-set variant that matches the new options, and Find All on everything.
A search going on from Sublime's own last hit (round 9) mostly lands on a
second copy, which no fresh search reaches. `View.find` reproduces every
real landing (rule 6), which is how the options are read back and how a
landing Sublime did not make is told apart (rule 10).

Searches going on from Sublime's last hit are still misread in a few
chains, all admitted (review of 2026-09-13); rounds 10 to 21 never showed
such a search again, and Decoded.continued lets the self-check log it:
  - Find going on three times from a toggle's landing ends on the next
    variant's first copy, where a toggle lands too; the stored options
    decide (see decide()).
  - Find, Find going on, Find Prev going on ends on a next-set first copy,
    where Find from the park lands: read as Find.
  - Find going on four times ends on the sentinel's last copy, where Find
    Prev from the park lands: read as Find Prev.
  - Find going on from the sentinel's last copy lands on the current set's
    first copy: read as a re-search, flagged as an anomaly.
  - Find Prev going on four times from the park (the sentinel's copies,
    then the last prev variant's second copy and its first) ends where a
    toggle to the stored options lands: read as a re-search.

Two things no layout can do:
  - A regex anchored with `^` or `$` never lands on the suffix, which sits
    in the middle of its line, so the buttons and toggles do nothing for it.
    Typing still searches: PdfPane's own search runs after the keystroke.
  - A query without regex metacharacters gets the same variants in regex
    mode as in literal mode, so the regex toggle can never be read from its
    landings. PdfPane keeps the stored mode, which for such a query folds
    (literal) and therefore finds at least what a regex of it would.

This module reads and decides only: no search, no scroll, no buffer edit,
and no `sublime` import. Every position in a Layout is RELATIVE to the
suffix's start, the character after the host space (step 2 lays " " + text
at the page line's start), so it does not care which line holds it. The
options state is not kept here either: decide() takes the stored options
in and hands the new ones out, and the wiring keeps one state per window.

Build 4149 and later only, the self-check's gate: `FindFlags.WHOLEWORD`,
`REVERSE` and `WRAP` are 4149, so the probe's whole-word fallback for older
builds is gone.
"""

import collections
import re
import warnings

# Python's own regex parser, for witness(). Its module moved: `re._parser`
# from Python 3.11, `sre_parse` before, which is Sublime's 3.8 plugin host.
# The new name first, because importing `sre_parse` on 3.11 and later warns
# that it is deprecated.
try:
    from re import _parser as _regex_parser
except ImportError:
    import sre_parse as _regex_parser

# Every area of the host line classify() can answer.
PREV = "prev set"
SENTINEL = "sentinel"
CURRENT = "current set"
NEXT = "next set"
HOST_SPACE = "host space"
NOWHERE = "nowhere"

SEPARATOR = "  "
COPIES = 2

# A key's window command, seen by the pre-hook before its landing (rule 7).
KEY_VERBS = {"find_next": "next", "find_prev": "prev", "find_all": "all"}

# The searches that start from our park or from rule 1's origin, each named
# by the verb it means; "next" and "prev" also go on from Sublime's last hit.
_FRESH = ("next", "prev", "research")
_CONTINUING = ("next", "prev")

_REGEX_META = set(".^$|?*+()[]{}\\")

# The letter a glued copy is wrapped in: the first one the query does not
# contain. It has to be a word character, or whole word would not skip the
# glued copy. With the query "q" and "q" as the glue, "qQq" put a
# case-sensitive `q` on the glue itself and the case toggle was never read
# (review of 2026-09-13).
_GLUE_LETTERS = "qzjxkvwybfgpmhdculnrtseaio0123456789_"

# The longest witness kept. The suffix holds a witness 26 times (four
# mutated variants in three sets, twice each, and the sentinel's two), and
# every keystroke splices the whole suffix, so a witness of 128 characters
# already adds some 3,500. That is far past anything typed into a find field;
# what goes beyond it is a repeat count (`a{10000000}` built 240 MB, review
# of 2026-09-13), and losing its witness only means the regex toggle cannot
# be read, so the stored mode stays.
MAX_WITNESS = 128

# What witness() puts where a pattern allows a class of characters. The
# three for \d, \w and \s are what the probe's walker put there.
_CATEGORY_WITNESS = {
    "CATEGORY_DIGIT": "5", "CATEGORY_NOT_DIGIT": "x",
    "CATEGORY_WORD": "w", "CATEGORY_NOT_WORD": "-",
    "CATEGORY_SPACE": " ", "CATEGORY_NOT_SPACE": "x",
}
# Tried in order where a pattern allows anything but some characters. The
# ones without case come first: with regex and any case, `[^A-Z]` excludes
# x as well as X, and a witness with x in it would never land (review of
# 2026-09-13). The space comes last, because a witness that ends in one runs
# into the separators.
_ANY_OTHER = "5-_#xa "

Variant = collections.namedtuple("Variant", "name text")

# One copy of a variant where layout() put it: [start, end) from the
# suffix's start, copy 1 or 2.
Placed = collections.namedtuple("Placed", "name text start end copy")

# A set's bounds run from its first copy's start to its last one's end; the
# separator in front of the first copy is outside them.
DecoySet = collections.namedtuple("DecoySet", "start end variants")

# The area, and inside a set the variant's name and which copy.
Where = collections.namedtuple("Where", "area name copy")

Decoded = collections.namedtuple(
    "Decoded",
    "verb flags stray anomaly reason predicted continued typed_park",
    defaults=(False,))
Decoded.__doc__ = """What one landing means.

    verb       "next", "prev", "all" or "research"; None when stray
    flags      the options to search with, a pdftext.Flags
    stray      Sublime's find did not put it there: refold, re-park, no act
    anomaly    a landing no rule predicts (the current set, but for a
               keystroke's own, see decide()): no fallback signal and no
               bar line; the wiring reads it again first, by showing the
               panel again when the find field holds the keyboard (R2),
               then acts on its verb, and traces it (findui.landed)
    reason     one line for the console
    predicted  for a typed landing, whether the typing starts (rule 1's
               origin, the last landing) reproduce it. False on the first
               typed landing after show_panel is the fallback's signal of
               a landing away from where rule 1 predicts it (step 6); on a
               later one it is only traced, because rule 1 predicts only
               the first typed landing. Where a later keystroke's search
               starts was measured as landings (rule A: le-rig6, 380 of
               380; le-rig8 S0-A on the suffix laid by insert-then-erase):
               INFERRED, at the suffix's first character.
               None when not typed, when no single landing was read (Find
               All), or for a typed landing in the current set (typed_park).
    continued  decoded as a search going on from Sublime's own last hit
               (round 9), not from our park: for the self-check's log, since
               rounds 10 to 21 never showed one again
    typed_park a keystroke's own landing in the current set, decoded as
               typed with no key's name behind it (_typed_in_park): no
               anomaly, and no start here reproduces it, so it says nothing
               about rule 1 either. Since the suffix is laid by insert-then-
               erase (F-OPT) none is expected. False everywhere else
"""


class Layout(collections.namedtuple("Layout", "query text prev current next")):
    """The suffix for one query: its text, and its three DecoySets.

    The prev set's last copies are the sentinel's.
    """
    __slots__ = ()

    @property
    def sentinel(self):
        """The sentinel's copies, in order; () with no decoys."""
        return tuple(placed for placed in self.prev.variants
                     if placed.name.endswith("sentinel"))


class FindCall(collections.namedtuple(
        "FindCall", "literal ignorecase whole_word reverse wrap")):
    """The flags of one `find(pattern, start, call)`, as plain booleans.

    The wiring maps each to its `sublime.FindFlags` bit by name, never by
    value: LITERAL, IGNORECASE, WHOLEWORD, REVERSE and WRAP, ORed together,
    NONE when all are off. `find` answers `(begin, end)` or None, so in
    PdfPane it is `view.find(pattern, start, those flags)` with a region
    whose `a` is below 0 turned into None -- and None, too, for a pattern
    its engine rejects, since that hypothesis cannot have landed anywhere.
    reproduce() never asks for literal and whole word together (rule 6).
    """
    __slots__ = ()


# The panel's three toggles, every combination: regex/literal, case, whole
# word. Direction and wrap are the start's business, so both are left off.
_TOGGLE_SETS = tuple(FindCall(literal, ignorecase, whole_word, False, True)
                     for literal in (False, True)
                     for ignorecase in (False, True)
                     for whole_word in (False, True))


def escape_regex(text):
    """The literal text as a regex for Sublime's engine."""
    return "".join("\\" + c if c in "\\.^$|?*+()[]{}" else c for c in text)


# ---------------------------------------------------------------- witnesses

def witness(query, accept=None):
    """A string the regex `query` matches and the literal one does not.

    Built by walking the tree Python's regex parser makes of the query:
    literals, `.`, classes (ranges, negation, `\\d \\w \\s` and their
    negations), repeats at their minimum count, groups, the first branch
    that gives one, anchors (nothing) and backreferences (the group's
    witness). Lookarounds and anything else give none. A repeat's minimum
    may leave nothing, so a second walk takes each repeat at least once.
    The walk stops as soon as the text would pass MAX_WITNESS characters.

    The witness is kept only if Python's `re` finds the regex in it with
    either case option, finds the literal query in it with neither, and it
    is one line with no NUL. Then `accept(pattern, text)`, when given, has
    the last word, because Python's engine is not Sublime's: it is called
    once, with the raw query and the witness, and a False or an exception
    rejects the witness (see variants()). None when there is no witness,
    and then the regex bit cannot be read from a landing: the stored one
    stands.

    Never raises. This runs in the plugin host's handler for every keystroke
    into the find field, where an exception drops the keystroke's decoys
    and prints a traceback; and the pattern is whatever the reader typed.
    The review of 2026-09-13 found MemoryError from a repeat count and
    RecursionError from deep nesting reaching the handler, so every
    exception from the parse, the walk and the checks means "no witness".
    Warnings are silenced for the same reason: `[[:alpha:]]` makes Python's
    parser warn four times per call, which would be console noise per
    keystroke in Sublime.
    """
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            text = _find_witness(query)
    except Exception:
        return None
    if text is None or accept is None:
        return text
    try:
        return text if accept(query, text) else None
    except Exception:
        return None


def _find_witness(query):
    parsed = _regex_parser.parse(query)
    for at_least_once in (False, True):
        text = _walk(parsed, {}, at_least_once, MAX_WITNESS)
        if text and _is_witness(query, text):
            return text
    return None


def _fits(text):
    """One line, and no NUL: what a suffix, and a buffer, can hold."""
    return text.splitlines() == [text] and "\x00" not in text


def _is_witness(query, text):
    if not _fits(text):
        return False
    literal = re.escape(query)
    return (all(re.search(query, text, flags) for flags in (0, re.IGNORECASE))
            and not any(re.search(literal, text, flags)
                        for flags in (0, re.IGNORECASE)))


def _walk(items, groups, at_least_once, budget):
    """The witness of a parsed (sub)pattern, or None; at most `budget` long."""
    out, length = [], 0
    for op, av in items:
        name = op.name
        room = budget - length
        if name == "LITERAL":
            part = chr(av)
        elif name == "NOT_LITERAL":
            part = next(c for c in _ANY_OTHER if ord(c) != av)
        elif name == "ANY":
            part = "x"
        elif name == "IN":
            part = _class_witness(av)
            if part is None:
                return None
        elif name in ("MAX_REPEAT", "MIN_REPEAT", "POSSESSIVE_REPEAT"):
            low, high, sub = av
            count = min(max(low, 1), high) if at_least_once else low
            part = ""
            if count:
                once = _walk(sub, groups, at_least_once, room)
                # Measured before it is multiplied: `a{4294967294}` would
                # otherwise build the string first.
                if once is None or len(once) * count > room:
                    return None
                part = once * count
        elif name == "SUBPATTERN":
            group, sub = av[0], av[-1]
            part = _walk(sub, groups, at_least_once, room)
            if part is None:
                return None
            if group is not None:
                groups[group] = part
        elif name == "BRANCH":
            for branch in av[1]:
                part = _walk(branch, groups, at_least_once, room)
                if part is not None:
                    break
            else:
                return None
        elif name == "AT":
            part = ""
        elif name == "GROUPREF":
            if av not in groups:
                return None
            part = groups[av]
        else:
            return None
        length += len(part)
        if length > budget:
            return None
        out.append(part)
    return "".join(out)


def _class_witness(items):
    """A character the class takes, or None. Its items in order, the first
    candidate that fits: `[\\na]` gives "a"."""
    if items and items[0][0].name == "NEGATE":
        for char in _ANY_OTHER:
            inside = _in_class(char, items[1:])
            if inside is None:
                return None
            if not inside:
                return char
        return None
    for op, av in items:
        for char in _item_candidates(op, av):
            if _fits(char):
                return char
    return None


def _item_candidates(op, av):
    if op.name == "LITERAL":
        return [chr(av)]
    if op.name == "RANGE":
        low, high = av
        return [chr(low)] + [c for c in _ANY_OTHER if low <= ord(c) <= high]
    if op.name == "CATEGORY" and av.name in _CATEGORY_WITNESS:
        return [_CATEGORY_WITNESS[av.name]]
    return []


def _in_class(char, items):
    """Is `char` in the class's items? None when an item is not understood."""
    for op, av in items:
        if op.name == "LITERAL":
            hit = char == chr(av)
        elif op.name == "RANGE":
            hit = av[0] <= ord(char) <= av[1]
        elif op.name == "CATEGORY":
            hit = _in_category(char, av.name)
            if hit is None:
                return None
        else:
            return None
        if hit:
            return True
    return False


def _in_category(char, name):
    test = {"DIGIT": str.isdecimal, "SPACE": str.isspace,
            "WORD": lambda c: c.isalnum() or c == "_"}
    kind = name[len("CATEGORY_"):]
    negated = kind.startswith("NOT_")
    kind = kind[len("NOT_"):] if negated else kind
    if kind not in test:
        return None
    return test[kind](char) != negated


# ------------------------------------------------------------------ decoys

def _flipped(text):
    """`text` in the other case, one character for one.

    A character whose other case is not a single character that swaps back
    stays as it is: "groß".swapcase() is "GROSS", one character longer, and
    a case-insensitive `groß` does not find it, so the flipped copies could
    not read the case toggle (review of 2026-09-13; `İ` and `ﬁ` likewise).
    """
    out = []
    for c in text:
        other = c.swapcase()
        out.append(other if len(other) == 1 and other.swapcase() == c else c)
    return "".join(out)


def _glue(texts):
    seen = "".join(texts).lower()
    for letter in _GLUE_LETTERS:
        if letter not in seen:
            return letter
    return _GLUE_LETTERS[0]     # a query holding every one: the probe's "q"


def _family(base, prefix, glue):
    # The order makes the first hit discriminate: whole word skips the
    # glued copies and case-sensitive the flipped ones, so each hypothesis
    # falls through to the first variant it accepts.
    flipped = _flipped(base)
    family = []
    if flipped != base:
        family.append(Variant(prefix + "flipped glued", glue + flipped + glue))
        family.append(Variant(prefix + "flipped", flipped))
    family.append(Variant(prefix + "glued", glue + base + glue))
    family.append(Variant(prefix + "exact", base))
    return family


def variants(query, accept=None):
    """The query's decoys, in the order that makes the first hit tell.

    A query with regex metacharacters gets a mutated family in front, built
    on its witness() (`a.c` -> `axc`), which only regex mode matches, so
    regex can be told from literal. An empty or multi-line query gets none:
    the suffix is one line (rule 8; round 9, a pasted multi-line query broke
    it). A query without metacharacters has no mutated family, so its regex
    toggle cannot be read (see the module's docstring).

    `accept(pattern, text) -> bool` is asked about the witness before the
    mutated family is built on it: once, with the raw query and the
    witness. A False, or an exception, drops the family. It is the hook for
    Sublime's own regex engine, which has no API but `view.find` on a
    buffer. Step 5 implements it with a hidden output panel: write `text`
    into the panel, run `view.find(pattern, 0)` in regex mode, and answer
    True only when the match covers the whole text. Writing into a panel
    can fail, which is why an exception counts as a rejection. The literal
    side needs no such check. None, the default, trusts Python's `re`.
    """
    if not query or "\n" in query:
        return []
    mutated = (witness(query, accept)
               if any(c in _REGEX_META for c in query) else None)
    glue = _glue([query, mutated or ""])
    found = _family(mutated, "mutated ", glue) if mutated else []
    return found + _family(query, "", glue)


def layout(query, accept=None):
    """The suffix text for `query`, and where each decoy sits in it.

    Every variant is laid twice in a row. A fresh search stops at a first
    copy; one that goes on from Sublime's last hit (round 9) starts right
    after a first copy and lands on the second, which matches whatever the
    first did. Round 10: a toggle's re-search runs forward and lands on the
    FIRST variant matching the new options, which reads them; Find Prev
    runs backward from the current set and lands on the LAST prev-set match.

    So the prev set ends with the sentinel, which every option combination
    matches: the query twice for literal mode, and before it the witness
    twice when there is one, for regex mode. A regex need not match its own
    text (`\\d+ px`, `colou?r`, `a\\.c`), and with the query alone Find Prev
    in regex mode landed on "mutated exact" in the prev set, where the next
    toggle's landing read as Find Prev going on (review of 2026-09-13). An
    empty `text` means no decoys. `accept` is variants()'s.
    """
    found = variants(query, accept)
    sentinel = []
    if found:
        mutated = [v.text for v in found if v.name == "mutated exact"]
        sentinel = [Variant("mutated sentinel", text) for text in mutated]
        sentinel.append(Variant("sentinel", query))
    pieces, pos, sets = [], 0, []
    for members in (found + sentinel, found, found):
        placed = []
        for variant in members:
            for copy in range(1, COPIES + 1):
                pieces.append(SEPARATOR)
                pos += len(SEPARATOR)
                placed.append(Placed(variant.name, variant.text,
                                     pos, pos + len(variant.text), copy))
                pieces.append(variant.text)
                pos += len(variant.text)
        sets.append(DecoySet(placed[0].start if placed else pos, pos,
                             tuple(placed)))
    return Layout(query, "".join(pieces), *sets)


def classify(layout, landing):
    """Where a landing (a, b), relative to the suffix's start, begins.

    A Where: the area, and inside a set the variant's name and its copy. A
    landing is placed by its first character, so a regex match running on
    past its variant still counts as that copy's. The separators are
    nowhere.
    """
    begin = min(landing)
    if begin == -1:
        return Where(HOST_SPACE, None, None)
    for area, decoys in ((PREV, layout.prev), (CURRENT, layout.current),
                         (NEXT, layout.next)):
        for placed in decoys.variants:
            if placed.start <= begin < placed.end:
                if placed in layout.sentinel:
                    area = SENTINEL
                return Where(area, placed.name, placed.copy)
    return Where(NOWHERE, None, None)


def starts(layout, suffix_start, origin=None, last_landing=None):
    """Where each kind of search starts, as {kind: [(point, reverse)]}.

    Absolute points; `suffix_start` is where the layout's 0 is in the
    buffer. Every start is one the probe measured Sublime using:
      next            Find, forward from the parked current set's larger end
      prev            Find Prev, backward from its smaller end
      prev end        backward from its larger end, onto the current set's
                      last copy: the Find menu's Find Previous from the
                      caret a closed panel leaves there, or In Selection's
                      Find Prev inside the park (review of 2026-09-13)
      research        a toggle's re-search: from rule 1's origin, or wrapped
                      from the current set's start or the buffer's start
      next on         round 9: Find going on from Sublime's own last hit,
      prev on         forward from its end or backward from its start
      typed           as-you-type: the first keystroke from rule 1's origin
                      tracked through our splices (step 0 item 9), and the
                      last landing's start, from which the same match grows
                      (round 2). A later keystroke's search starts at the
                      suffix's first character (INFERRED, rule A; measured
                      as landings, le-rig8 S0-A), where moved() keeps rule
                      1's origin through a re-lay on the host's own line
                      (insert-then-erase, F-OPT). While the suffix was
                      replaced in place, the later ones landed in the
                      current set (decide()), which no start here reproduces
    """
    current_start = suffix_start + layout.current.start
    current_end = suffix_start + layout.current.end
    found = {"next": [(current_end, False)],
             "prev": [(current_start, True)],
             "prev end": [(current_end, True)],
             "research": [(current_start, False), (0, False)],
             "next on": [], "prev on": [], "typed": []}
    if origin is not None:
        found["research"].insert(0, (origin, False))
        found["typed"].append((origin, False))
    if last_landing is not None:
        found["next on"].append((max(last_landing), False))
        found["prev on"].append((min(last_landing), True))
        found["typed"].append((min(last_landing), False))
    return found


def reproduce(find, query, landing, starts):
    """Every toggle combination with which `find` lands exactly on `landing`.

    `find(pattern, start, call)` is `view.find` in PdfPane and a stand-in in
    the tests (see FindCall). `starts` is a list of (point, reverse). The
    answer is a list of FindCall (literal, ignorecase, whole_word), each at
    most once, reverse and wrap left at their defaults.
    """
    begin, end = min(landing), max(landing)
    found = []
    for toggles, pattern, call in _hypotheses(query):
        for point, reverse in starts:
            got = find(pattern, point, call._replace(reverse=reverse))
            if got is not None and min(got) == begin and max(got) == end:
                found.append(toggles)
                break
    return found


def landings(find, query, starts):
    """Every (begin, end) `find` lands on from `starts`, under any toggles.

    Where a search of Sublime's own can land before it has: the wiring
    marks its calibration's find_next with them, so the landing is known
    for its own whenever it arrives (review of 2026-09-13).
    """
    found = set()
    for _toggles, pattern, call in _hypotheses(query):
        for point, reverse in starts:
            got = find(pattern, point, call._replace(reverse=reverse))
            if got is not None:
                found.add((min(got), max(got)))
    return found


def _hypotheses(query):
    """(toggles, pattern, call) for each of the eight toggle combinations."""
    for toggles in _TOGGLE_SETS:
        pattern, call = query, toggles
        if toggles.literal and toggles.whole_word:
            # Rule 6's quirk: LITERAL|WHOLEWORD in view.find matches nothing
            # at all (measured: (-1, -1) on a bare whole word), so literal
            # whole word runs as an escaped regex with WHOLEWORD.
            pattern = escape_regex(query)
            call = toggles._replace(literal=False)
        yield toggles, pattern, call


def _as_flags(stored, toggles):
    # pdftext.Flags counts case the other way: case=True is case-SENSITIVE.
    # Built from `stored` so this module needs no import of pdftext.
    return stored._replace(regex=not toggles.literal,
                           case=not toggles.ignorecase,
                           whole_word=toggles.whole_word)


def _toggles_changed(flags, stored):
    return sum(getattr(flags, name) != getattr(stored, name)
               for name in ("regex", "case", "whole_word"))


def _explained_by_stored(stored, reproduced):
    """Does one of the reproducing combinations leave every toggle alone?"""
    return any(not _toggles_changed(_as_flags(stored, toggles), stored)
               for toggles in reproduced)


def closest(stored, reproduced):
    """The reproducing options that change the fewest toggles, and a note.

    What the landing cannot tell stays as stored: for `123` every case
    reproduces, and the stored case is kept. The probe took the first
    combination in its list, which set regex on a toggle of case. When two
    or more are equally close, the landing cannot say which, and the stored
    options stand; that needs a set of reproducing combinations that is
    not a sub-cube of the eight, which no variant family has produced.
    """
    candidates = [_as_flags(stored, toggles) for toggles in reproduced]
    if not candidates:
        return stored, "nothing reproduces it, so the options stay"
    fewest = min(_toggles_changed(flags, stored) for flags in candidates)
    best = [flags for flags in candidates
            if _toggles_changed(flags, stored) == fewest]
    if len(best) > 1:
        return stored, ("%d combinations reproduce it equally, so the "
                        "options stay" % len(best))
    return best[0], ("options unchanged" if not fewest
                     else "options now %s" % _describe(best[0]))


def _describe(flags):
    return "/".join(("regex" if flags.regex else "literal",
                     "case" if flags.case else "any case",
                     "whole word" if flags.whole_word else "partial"))


def _fresh_kind(where):
    """The search from our park or the origin that lands in this area.

    By area only. The copies need no test here: a fresh search stops at a
    first copy, and Find Prev from the park at the sentinel's last match, so
    a landing no fresh search reproduces -- another second copy, an earlier
    sentinel copy -- is read by the search going on that does. A few chains
    going on still end where a fresh search lands too (the module's
    docstring lists them).
    """
    return {PREV: "research", SENTINEL: "prev", NEXT: "next",
            CURRENT: "research"}.get(where.area)


def decide(find, layout, suffix_start, selection, stored, command=None,
           typed=False, origin=None, last_landing=None, caret=False):
    """What the reader pressed, from where Sublime's find left `selection`.

    `selection` is the view's regions as (a, b) pairs, absolute.
    `suffix_start` is the absolute point of the layout's 0. `stored` is the
    window's options, a pdftext.Flags. `command` is the key's window
    command the pre-hook saw ("find_next", "find_prev" or "find_all"), and
    `typed` says a keystroke into the find field preceded the landing.
    `origin` is rule 1's origin, absolute, moved through our splices with
    moved(). `last_landing` is Sublime's last landing, absolute, for
    round 9's searches that go on from it and for typing's growing match
    (round 2). After a keystroke the wiring passes the keystroke's own
    landing there, moved through the re-lay. Sublime's own start after a
    keystroke is the suffix's first character (INFERRED, rule S; measured
    as landings, le-rig8 S0-A, 380 of 380), since the suffix on its own
    line is laid by insert-then-erase (F-OPT). While it was replaced in
    place, that start was carried into the current set, and every
    keystroke after the first landed there (the dev rig, 2026-11-13, 4213
    and 4215, job fa-isel). A typed landing there is still read as
    find-as-you-type's own: a re-search with the options kept, no anomaly,
    `predicted` None, and `typed_park` True (_typed_in_park).
    `caret` says the selection the search started from was a caret at the
    current set's end, what a closed panel leaves: a landing only "prev end"
    reproduces is then a plain step back, and In Selection's otherwise.
    Returns a Decoded.

    The handler's table, in the probe's order: a key's name decides the verb
    wherever it landed; several regions are Find All; a keystroke makes a
    re-search wherever it landed, and in the current set it is no anomaly;
    then the position decides, checked by which kinds of search reproduce
    the landing (rule 10).
    """
    if not layout.text or not selection:
        return _stray(stored, "no decoys laid" if not layout.text
                      else "no selection")
    landing = selection[0]
    where = classify(layout, (landing[0] - suffix_start,
                              landing[1] - suffix_start))
    kinds = starts(layout, suffix_start, origin, last_landing)

    def reproduced(kind):
        return reproduce(find, layout.query, landing, kinds[kind])

    if command is not None:
        verb = KEY_VERBS[command]
        why = "the %s command preceded it" % command
        if verb == "all":
            return Decoded(verb, stored, False, False, why, None, False)
        found = reproduced(verb)
        if verb == "prev" and not found and _from_end(where, reproduced):
            return _end_prev(stored, why, caret)
        going_on = [] if found else reproduced(verb + " on")
        return _read(verb, why, where, stored, found or going_on, None,
                     bool(going_on))
    if len(selection) > 1:
        if any(a == b for a, b in selection):
            # Find All selects matches, never a caret; the park plus a
            # ctrl+click caret (drag_select reaches a PDF tab) is a click.
            return _stray(stored, "%d regions, and one of them empty"
                          % len(selection))
        return Decoded("all", stored, False, False,
                       "%d regions: Find All" % len(selection), None, False)
    if typed:
        if where.area == CURRENT:
            return _typed_in_park(stored)
        from_typing = reproduced("typed")
        return _read("research", "right after a keystroke", where, stored,
                     from_typing or reproduced("research"),
                     bool(from_typing), False)

    # Decided by position alone. Rule 10, round 16: find always selects its
    # match, so an empty selection is a click.
    if landing[0] == landing[1]:
        return _stray(stored, "an empty selection; find always selects "
                              "its match")
    fresh = {kind: reproduced(kind) for kind in _FRESH}
    if not any(fresh.values()) and _from_end(where, reproduced):
        return _end_prev(stored, "the current set's last copy", caret)
    going_on = {verb: reproduced(verb + " on") for verb in _CONTINUING}
    if not any(fresh.values()) and not any(going_on.values()):
        # Rule 10, in any area: every real landing is reproduced by
        # View.find from some start (rule 6), so one that nothing reproduces
        # was not put there by Sublime's find. Round 16: a click in the gap
        # of the line holding the fold selected the whole folded suffix,
        # reversed, read as a toggle and jumped with the panel closed; round
        # 21's double- and triple-clicks across the fold begin on the host
        # space.
        return _stray(stored, "the %s, and nothing reproduces it" % where.area)
    expected = _fresh_kind(where)
    if expected is not None and fresh[expected]:
        verb, found, continued = expected, fresh[expected], False
        why = "the %s" % where.area
        if where.area == PREV:
            # What doubling leaves: toggle -> a first copy, Find going on ->
            # its second copy, Find going on again -> the next variant's
            # FIRST copy, where a toggle can land too (review of
            # 2026-09-13). The reading that changes no option wins: gone on
            # with the stored options, and not a re-search with them.
            searched_on = [verb for verb in _CONTINUING
                           if _explained_by_stored(stored, going_on[verb])]
            if len(searched_on) == 1 and \
                    not _explained_by_stored(stored, fresh["research"]):
                verb, continued = searched_on[0], True
                found = going_on[verb]
                why = ("the %s, gone on from Sublime's last landing with "
                       "the stored options" % where.area)
    else:
        # A second copy, an earlier sentinel copy, and a landing in no
        # variant at all -- a separator or the host space, for a query of
        # spaces or a regex that takes them in (`.*lorem`, `\s*lorem`) --
        # say what they were only by the search that makes them.
        verbs = [verb for verb in _FRESH
                 if fresh[verb] or going_on.get(verb)]
        if len(verbs) != 1:
            return _stray(stored, "the %s, reproduced as %s" % (
                where.area, " and ".join(verbs)))
        verb = verbs[0]
        found = fresh[verb] or going_on[verb]
        continued = not fresh[verb]
        why = "the %s, reproduced only as %s%s" % (
            where.area, verb, " going on from the last landing"
            if continued else "")
    return _read(verb, why, where, stored, found, None, continued)


def _read(verb, why, where, stored, reproduced, predicted, continued):
    """The Decoded for a verb, with the options its landing reads."""
    if where.area == CURRENT:
        # No rule predicts a landing here -- a keystroke's own never gets
        # here (_typed_in_park) -- and `predicted` stays whatever it was,
        # and the caller must not read this False as "not where the search
        # would have gone" (findui.landed). Measured on the suffix laid by
        # insert-then-erase (le-rig8 S0-A): after a keystroke's re-lay on
        # the host's own line, typed landings fall in the prev set (380 of
        # 380) and so do the toggles after them (76 of 76). A toggle after
        # a save's relay landed here, Wrap on and off (le-rig8 S0-SAVE(b),
        # S0-D7w, S0-D6(c), S0-D7); since fopt-save the relay shows the panel
        # again (findui's _Tab.rewritten), and a toggle seconds later still
        # landed here (le-rig17 R-SAVE, 4/4 on 4213 and 4215): the in-tick
        # re-show does not take the start back, one at ~+2.1 s after the
        # save does (le-rig18). Such a landing is read again by R2
        # (findui.landed): the panel shown again, whose calibration reads
        # the options, and then the verb (PLAN, F-OPT, the save).
        # What can still land here is a search whose start does not tell
        # the options apart: "In selection", which clamps the search to the
        # parked current set (round 21, step 0 item 24, for a toggle's
        # re-search; his 2026-09-23 run on 4213 found Find, Find Prev and
        # enter clamped the same way); a search going on from Sublime's
        # last hit (round 9); Find Prev from the current set's end; and the
        # one tick after a show_panel no hook sees (INFERRED). None can be
        # read for the options -- the decoder once read whole word and
        # regex from one, and the misread stuck for the session -- so a
        # landing here never writes them, whatever caused it; the wiring's
        # R2 has its own calibration read them instead, where the find
        # field holds the keyboard (findui.landed).
        return Decoded(verb, stored, False, True,
                       "%s; the current set, which no rule predicts, so "
                       "the options stay" % why, predicted, continued)
    flags, note = closest(stored, reproduced)
    return Decoded(verb, flags, False, False, "%s; %s" % (why, note),
                   predicted, continued)


def _typed_in_park(stored):
    """A keystroke's landing in the current set: find-as-you-type's own.

    Before F-OPT's fix, every keystroke after the first landed here,
    because the in-place replace of the suffix carried Sublime's start
    into the current set (INFERRED; the landings were measured on 4213 and
    4215, the dev rig, 2026-11-13, job fa-isel, again 2026-11-14,
    fa-isel2, and in le-rig6). Since the suffix is laid by insert-then-
    erase, none is expected to, and none did in le-rig8 S0-A (284 of 284
    later keystrokes read "options unchanged" in the prev set). If one
    comes, the landing cannot tell the option, and says nothing about rule
    1 either, so `predicted` is None rather than a False no start could
    have made True, and rule 1 is not spent on it (findui.landed). No
    anomaly: the search a keystroke makes is PdfPane's own coalesced
    re-search, which no selection constrains. With In Selection on, typing
    landed nowhere ("Unable to find ... in selection"). The options stay,
    as for every landing here (_read).
    """
    return Decoded("research", stored, False, False,
                   "right after a keystroke; a keystroke's landing in the "
                   "current set, which insert-then-erase does not expect; "
                   "the options stay", None, False, typed_park=True)


def _from_end(where, reproduced):
    """A current-set landing Find Previous makes backward from the current
    set's end ("prev end" in starts())."""
    return where.area == CURRENT and bool(reproduced("prev end"))


def _end_prev(stored, why, caret):
    """Find Previous backward from the current set's end: a step back, in
    the current set, so the options stay either way.

    From the caret a closed panel leaves there it is the Find menu's Find
    Previous, which a rule predicts: no anomaly. From the park it is In
    Selection's Find Prev searching inside the parked current set, which no
    rule predicts: flagged `anomaly`, read again by R2 and then acted on as
    decoded, and traced (findui.landed; review of 2026-09-13, X3). The
    landing is the same last copy; only where the search started tells
    them apart.
    """
    if caret:
        return Decoded("prev", stored, False, False,
                       "%s; Find Previous from a closed panel's caret, so "
                       "the options stay" % why, None, False)
    return Decoded("prev", stored, False, True,
                   "%s; Find Previous inside the parked current set -- In "
                   "Selection, which no rule predicts -- so the options "
                   "stay" % why, None, False)


def _stray(stored, reason):
    return Decoded(None, stored, True, False, reason, None, False)


def moved(point, a, b, length):
    """Where `point` goes when a..b is replaced by `length` characters.

    For rule 1's origin through our own splices. A point at the region's
    start stays there, an insertion included; one inside goes to the start;
    one at or after its end shifts. None stays None.

    Against rule S's map (INFERRED from the dev rig's landings; Sublime's
    own map is never seen): equal on every insertion and every erase, and
    PdfPane makes no in-place replace any more (F-OPT), where the two
    differ. Except one case: a point exactly at an insertion point.
    moved() keeps it there, while rule S as le-rig8 S0-D6 corrected it
    pushes it past the new text -- a first letter and a toggle made no
    landing with Wrap off where a point kept at the insertion point
    predicts one; the push is INFERRED from those no-landings. moved()
    follows rule 1's origin, which meets an insertion point only where
    set_suffix inserts at a line start (a host move, an opening away from
    the host, the first letter into an empty field); a wrap-on search lands
    the same from there as from past the suffix (only empty lines and the
    host space lie between, INFERRED) -- unless its regex can match a
    newline (`\\s`, `\\W`, `[^x]`), which can stop on an empty line first --
    and with Wrap off the rig made no landing there at all. So the
    difference is kept, not modelled. The other reading of a point at the
    start, pushed past the new text, reproduced the same landings in step 0
    item 9, so one was kept; S0-D6 is the rig's answer for Wrap off.
    """
    if point is None:
        return None
    if point > b or (point == b and b > a):
        return point + length - (b - a)
    if point > a:
        return a
    return point

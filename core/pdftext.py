"""What text is on a page, where it sits, and which parts of it match a query.

Nothing here imports sublime, and nothing here runs a subprocess: the backends
produce mutool's structured-text output and this module turns it into
positions. That split is deliberate -- matching and coordinate arithmetic is
the part that can be quietly wrong, and it is only testable because it is
pure.

Two forms of the same model, because they cost very differently:

  stext.json   ~1.5 KB/page, lines and their boxes, and **no page size**
  stext (XML)  ~7.5 KB/page, adds a quad per character, and the page size

So the whole document is indexed from JSON -- that is what answers "which
pages match, and how many hits are there" -- and the XML is fetched only for
the handful of pages actually on screen, where a hit has to become a rectangle
around the right word rather than the whole line.

Coordinates are in stext units, which are PDF points with /Rotate applied,
y increasing downward from the top of the page. Measured on mutool 1.23.10
across all 338 pages of the pstricks fixture, including its one landscape
page: the stext page box equals `geometry()`'s rendered box and equals the
aspect of what `mutool draw` rasterises. So a rect becomes image pixels by a
single scale factor -- there is no CropBox offset to apply and no rotation to
undo. If that ever stops holding, `scale_rects` is the one place to fix.
"""

import array
import collections
import json
import re
import sys
import threading
import time
import unicodedata
import xml.etree.ElementTree as ET

# The typographic ligatures proper: presentation forms a typesetter drew as
# one glyph, and never what the text SAYS. Copied text spells them out (see
# expand_ligatures) and search folds them.
TYPOGRAPHIC_LIGATURES = {
    "ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl",
    "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st",
}

# Characters that a reader expects to match their ASCII spelling, for
# SEARCH: the ligatures above, and letters that ARE letters -- "ß" is
# German, "æ" and "œ" are Danish and French -- but that a reader types as
# two. Folding those makes a search forgiving; copying them as anything else
# would be wrong, which is why they are not in the table above. Both expand
# to several characters, which is why folding has to carry an index map
# rather than being a plain str.translate.
_LIGATURES = dict(TYPOGRAPHIC_LIGATURES)
_LIGATURES.update({
    "Ĳ": "ij", "ĳ": "ij", "Æ": "ae", "æ": "ae",
    "Œ": "oe", "œ": "oe", "ß": "ss",
})

# One-for-one substitutions: typographic characters a LaTeX document is full
# of, which nobody types into a search box.
_SIMPLE = {
    "‘": "'", "’": "'", "‚": "'", "‛": "'",
    "“": '"', "”": '"', "„": '"', "‟": '"',
    "‐": "-", "‑": "-", "‒": "-", "–": "-",
    "—": "-", "―": "-", "−": "-",
    " ": " ", " ": " ", " ": " ", " ": " ",
    "​": "", "­": "",
}


# Standalone accents. A pdflatex document without fontenc encodes "ö" as an
# umlaut glyph followed by an "o", and mutool reports both -- so the text of
# the page really does contain U+00A8 where a reader sees none. Dropping them
# is what makes "Größe" match its own page.
_ACCENTS = "\u00a8\u00b4\u00b8\u02c6\u02c7\u02d8\u02d9\u02da\u02db" \
           "\u02dc\u02dd\u00af`^~"

# The dotless forms LaTeX uses under an accent, which a reader types as i/j.
_DOTLESS = {"\u0131": "i", "\u0237": "j"}

# The combining mark each standalone accent IS, for putting it back on its
# letter -- see for_export. Written out rather than derived from NFKD,
# because two of them have no compatibility decomposition at all: U+02C6 and
# U+02C7 are letters to Unicode, and NFKD hands them back unchanged.
#
# "`" is left out, and it is the one exclusion that protects anything.
# Measured 2026-09-23 on lmodern: OT1 sets BOTH the grave accent (\`a) and a
# literal backtick (\textasciigrave, \verb) as U+0060, so the string cannot
# tell "`a" from "`q`" and a copy has to hand over what the page says. The
# cost is that "`a" stays "`a" where every other accent composes.
#
# "^" and "~" are left out too, but they protect nothing: a document that
# reaches this function with a literal U+005E or U+007E in it was set with
# fontenc, and a fontenc document has no standalone accents to begin with.
# What an OT1 document sets a literal "^" and "~" as is _AMBIGUOUS_IN_OT1
# below.
_COMBINING = {
    "\u00a8": "\u0308",                 # diaeresis     ¨a -> ä
    "\u00af": "\u0304",                 # macron        ¯a -> ā
    "\u00b4": "\u0301",                 # acute         ´e -> é
    "\u00b8": "\u0327",                 # cedilla       ¸c -> ç
    "\u02c7": "\u030c",                 # caron         ˇs -> š
    "\u02d8": "\u0306",                 # breve         ˘a -> ă
    "\u02d9": "\u0307",                 # dot above     ˙z -> ż
    "\u02da": "\u030a",                 # ring above    ˚a -> å
    "\u02db": "\u0328",                 # ogonek        ˛a -> ą
    "\u02dd": "\u030b",                 # double acute  ˝o -> ő
}

# And the two that are NOT composed -- his decision, 2026-09-23: "drop it".
# A plausible wrong word reads as real and a detached accent does not, so
# "˜user/notes" survives and "ˆıle" keeps its accent standing.
#
# Measured 2026-09-23 on lmodern: an OT1
# document sets a literal "^" and "~" as U+02C6 and U+02DC -- the accents'
# own code points -- and so does \verb, and so does \lstinline. A T1
# document sets them as ASCII, but a T1 document has no standalone accent to
# confuse them with. So in the one encoding this whole function is for, the
# string cannot tell an accent from a literal, and either answer loses
# something real:
#
#   composing them:  ˆıle -> île and ˜nombre -> ñombre,
#                             but ˜user/notes -> ũser/notes
#   leaving them standing:    ˜user/notes intact, but ˆıle and
#                             ˜nombre stay as the page spells them
#
# We leave them standing (his decision).
#
# Adding `_COMBINING.update(_AMBIGUOUS_IN_OT1)` back is the whole of the other
# answer; TestTheTwoAmbiguousAccents pins whichever is live, so the flip costs
# that one line here and one branch there.
#
# What would end the trade is the page's own geometry: an accent's box overlaps
# its letter's and a spacing tilde's does not. That belongs where the structured
# text is read, not here, because it moves every hit offset with it -- the
# follow-up after item 5 in docs/PLAN.md.
_AMBIGUOUS_IN_OT1 = {
    "\u02c6": "\u0302",                 # circumflex    ˆı -> î
    "\u02dc": "\u0303",                 # small tilde   ˜n -> ñ
}

# A diaeresis, however the page spells it: composed into the letter (NFKD
# gives U+0308 back), decomposed already, or standing alone in front of the
# letter the way a pdflatex document without fontenc writes it.
_UMLAUT = re.compile("[\u00e4\u00f6\u00fc\u00c4\u00d6\u00dc"
                     "\u0308\u00a8]")

# The "e" of a German digraph, for the index filter only -- see squash().
_DIGRAPH_E = re.compile("(?<=[aou])e")

_SPELL_OUT = str.maketrans(TYPOGRAPHIC_LIGATURES)


def expand_ligatures(text):
    """`text` with its typographic ligatures spelled out, and nothing else.

    For text that leaves PdfPane: the clipboard, an extracted page. Not
    fold() -- that is for matching, and would also turn "Straße" into
    "Strasse" and a typographic quote into a straight one, which nobody
    copying a quotation wants.

    Measured 2026-09-11 on a page whose font maps its ligature glyphs to
    U+FB01 and U+FB02: MuPDF spells them out by itself in every form the
    renderer reads (even with `-O preserve-ligatures`), but Poppler's
    pdftotext hands over "deﬁned the ﬂow". So on the Poppler backend "All
    text on this page" and Extract text pasted ligatures, and this is what
    makes every backend agree -- including one that changes its mind.

    for_export() is what the two exits actually call: this is the ligature
    half of it, kept separate because its table is also search's.
    """
    return text.translate(_SPELL_OUT)


def for_export(text):
    """`text` as the page reads it: what goes to the clipboard, or to a
    scratch buffer of extracted text.

    Everything that leaves PdfPane as text goes through here -- viewer's
    _copy_done, which is the one door every Copy unit and the status echo
    share, and PdfPaneExtractTextCommand. Three steps, in this order:

    1. The ligatures, spelled out; see expand_ligatures.
    2. A standalone accent put back on the letter after it.
    3. NFC, which finishes step 2 and also composes a backend that handed
       the accent over already decomposed.

    Step 2 is the one this function was added for. Measured 2026-09-23 on
    mutool 1.23.10: a pdflatex page whose text was NOT set with fontenc
    carries the accent as its own character, U+00A8 DIAERESIS rather than a
    combining mark, BEFORE the letter it belongs to -- "Gr¨oße", "na¨ıve",
    "¨Uber" -- and at stext level the two characters share one quad. That
    is the page's real text, so a copy pasted "Gr¨oße" where the reader saw
    "Größe". Accent-then-letter is the only order measured: lmodern,
    Computer Modern, Times and Palatino all emit it, and the reverse order
    an older comment here claimed was never reproduced in any probe.

    Every accent pdflatex has behaves this way, not only the umlaut -- see
    _COMBINING -- and the letter under one is often a dotless i or j, which
    _DOTLESS turns back into the letter a reader means.

    Three rules this must not break:

    NFC, never NFKC. NFKC asks what a character MEANS, which is
    search's question and not this one: it would take U+00BD apart
    into "1/2", U+00B2 into a plain "2", U+2026 into three full
    stops, and a lone U+00A8 into a space and a combining mark. This
    is a quotation, not a search key.

    NFC is not free either, and the scope is worth naming: 1120 code
    points are not their own NFC (measured against Python 3.14.7's
    Unicode tables), so step 3 moves more than accents -- 1002 CJK
    compatibility ideographs, the Greek oxia letters to their tonos
    spellings, U+2126 OHM SIGN to a Greek capital omega, U+212A KELVIN
    SIGN to "K", U+212B ANGSTROM SIGN to "Å". All of that is canonical
    equivalence: nothing renders differently and nothing changes what the
    text says. 85 of the 1120 go the other way and stay apart -- the
    Devanagari, Bengali and Gurmukhi nukta letters, and U+0344 -- because
    their composed form is excluded from composition by Unicode itself,
    not by anything here.

    An accent that composes with nothing is left exactly as it was. "¨z"
    and "5´ end" have no precomposed letter behind them, and emitting a
    bare combining mark instead would be worse than the input: invisible,
    unsearchable, and it would land on whatever character precedes it.
    "Composes" means "composes into a LETTER", which is not the same as
    "composes into one character": a swept comparison over every code
    point found three pairs that make a single non-letter, all of them
    from the acute, and the worst is U+00B4 + U+0308 -> U+0385 GREEK
    DIALYTIKA TONOS. An accent set on top of another accent is exactly
    how a page produces that pair, so "´¨o" has to come out "´ö" and
    never "΅o": a Greek symbol in the middle of a German word, which also
    folds to a stray space and so stops the page finding itself.
    """
    text = expand_ligatures(text)
    out = []
    i, n = 0, len(text)
    while i < n:
        mark = _COMBINING.get(text[i])
        if mark is not None and i + 1 < n:
            base = _DOTLESS.get(text[i + 1], text[i + 1])
            composed = unicodedata.normalize("NFC", base + mark)
            if len(composed) == 1 \
                    and unicodedata.category(composed).startswith("L"):
                out.append(composed)
                i += 2
                continue
        out.append(text[i])
        i += 1
    return unicodedata.normalize("NFC", "".join(out))


def fold(text, digraph=False, lower=True):
    """(folded, index_map) for case- and typography-insensitive matching.

    index_map[i] is the index in `text` that produced folded[i]. A ligature
    contributes several folded characters that all map back to the one source
    character, which is what lets a match on "fi" highlight the glyph that
    carries it.

    Diacritics are removed, both kinds, and that is not a nicety: a German or
    French document is otherwise unsearchable in every spelling of its own
    words. mutool reports accented text two different ways depending on the
    document's encoding -- as a composed character (U+00F6), or as a
    standalone accent glyph BEFORE the base letter -- and a reader types
    a third thing ("Grosse" for "Größe"). Folding to NFKD, dropping the
    combining marks and dropping the standalone accents makes all three the
    same string. The index_map contract survives because a dropped mark
    contributes nothing and a decomposed letter maps every piece back to the
    one source character.

    Which side the standalone accent sits on, measured rather than assumed:
    mutool 1.23.10 over a pdflatex document built without fontenc, in
    lmodern, Computer Modern, Times and Palatino, puts the accent BEFORE
    its letter in all four -- "Gr¨oße", "G¨anse", "na¨ıve" (2026-09-23).
    A comment here used to say the two orders were both real output for the
    same construct; no probe ever reproduced the second, and for_export
    composes the measured order only. Form A below drops the mark whichever
    side it is on, so nothing here depends on the answer.

    `digraph` writes an umlaut the other way German does when one cannot be
    typed -- "oe" for ö, "ae" for ä, "ue" for ü -- instead of dropping the
    mark. It is the SECOND form of both the query and the line, never a
    replacement for the first, and search_page compares like with like: form
    A finds "Größe" for a reader who typed "Grösse" or "Grosse", form B
    finds it for one who typed "Groesse", and a page that spells it out as
    "Groesse" is found by every one of those spellings through the same two
    passes.

    Two forms rather than one collapsed form, because collapsing is not
    reversible in a language: fold "oe" to "o" everywhere and "poem" becomes
    "pom", and a search for "que" matches the q of every "quantum". Form B
    changes nothing on a line with no umlaut in it, so it can only ever add
    the hits it is for.

    `lower` is off for a case-sensitive search. Everything else this does is
    typography rather than case -- a ligature is still two letters and an
    umlaut is still an umlaut -- so only the one call changes.
    """
    out = []
    index_map = []
    pending = False                     # a standalone accent, applies next
    for i, ch in enumerate(text):
        rep = _LIGATURES.get(ch)
        if rep is None:
            rep = _SIMPLE.get(ch)
        if rep is None:
            rep = _DOTLESS.get(ch)
        if rep is None:
            if ch in _ACCENTS:
                # Measured, the accent comes BEFORE its letter -- "Gr¨oße"
                # -- which is the `pending` branch below. Form B keeps
                # looking the other way as well: it costs one comparison,
                # and a query the reader typed is not mutool's output and
                # may hold anything. Form A drops the mark either way, so
                # neither order matters to it.
                if digraph and ch == "\u00a8":
                    if out and out[-1] in "aou":
                        out.append("e")
                        index_map.append(i)
                    else:
                        pending = True
                continue                # a mark a reader never typed
            rep = ch
        rep = unicodedata.normalize("NFKD", rep.lower() if lower else rep)
        for c in rep:
            if unicodedata.combining(c):
                if digraph and c == "\u0308" and out and out[-1] in "aou":
                    out.append("e")
                    index_map.append(i)
                continue
            out.append(c)
            index_map.append(i)
            if pending:
                if c in "aou":
                    out.append("e")
                    index_map.append(i)
                pending = False
    return "".join(out), index_map


class Line:
    """One run of text with a box, and optionally a box per character."""

    __slots__ = ("text", "box", "chars")

    def __init__(self, text, box, chars=None):
        self.text = text
        self.box = box                  # (x0, y0, x1, y1) in stext units
        self.chars = chars              # per-character boxes, or None

    def __repr__(self):
        return "Line(%r, %r)" % (self.text, self.box)


class Page:
    """The lines of one page, and the page box they are positioned in."""

    __slots__ = ("lines", "width", "height", "probes", "spans", "blocks",
                 "unreadable")

    def __init__(self, lines, width=None, height=None, probes=None,
                 spans=None, blocks=None, unreadable=False):
        self.lines = lines
        self.width = width              # None from the JSON form
        self.height = height
        self.probes = probes            # squashed haystacks; see parse_json
        # The boxes mutool itself reported, before _merge_spans joined them
        # into rows. Search wants the merged rows; a per-line click target
        # wants these, because merging is deliberately over-inclusive and
        # every point it gains costs horizontal resolution -- and on a
        # SyncTeX document the horizontal position is what decides which
        # source line a typeset row came from.
        self.spans = spans
        # (start, end) index ranges into `lines`, one per stext block --
        # which is as close to a paragraph as a PDF has. Both parsers walk
        # blocks already, for reasons that have nothing to do with this:
        # the JSON one because merging rows across blocks broke twenty-two
        # searches to fix one, the XML one because joining across a block
        # would match text the JSON index can never propose. Keeping the
        # boundary they were both being careful about costs one list.
        #
        # None means the page was built without them -- older callers and
        # the odd hand-made Page in a test. `paragraph_at` then answers
        # with the single row, which is the same text "Line" would give:
        # smaller than the truth, never different from it.
        self.blocks = blocks
        # A page mutool stopped at: empty, and in its own slot so the pages
        # after it keep their numbers. The renderer marks it; the index
        # records it, so a search can say which page it could not read.
        self.unreadable = unreadable

    def text(self):
        return "\n".join(line.text for line in self.lines)


class Hit:
    """A match: which line, and the character span within it."""

    __slots__ = ("page", "line", "start", "end")

    def __init__(self, page, line, start, end):
        self.page = page                # 0-based page index
        self.line = line                # 0-based index into Page.lines
        self.start = start              # source character offsets, [start, end)
        self.end = end

    def __eq__(self, other):
        return (isinstance(other, Hit) and
                (self.page, self.line, self.start, self.end) ==
                (other.page, other.line, other.start, other.end))

    def __repr__(self):
        return "Hit(p%d, l%d, %d:%d)" % (self.page, self.line,
                                         self.start, self.end)


# ------------------------------------------------------------------ parsing

_WHITESPACE = re.compile(r"\s+")

# The characters XML forbids (see well_formed), and the run of U+FFFD that
# squash() makes of them.
_NOT_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_STAND_INS = re.compile("\ufffd{2,}")


def squash(text, digraph=False):
    """Folded, with all whitespace removed. For the index only.

    mutool's JSON drops the space at a span boundary that its XML keeps, so
    "3) is a point" arrives as "3)" and "is a point" and rejoins as
    "3)is a point". Comparing without whitespace at all costs the index
    nothing -- it is a filter, and ignoring spaces can only widen it -- and
    removed 3 of 10 measured misses.

    And a character XML forbids is U+FFFD here, with every run of U+FFFD
    one. The XML has U+FFFD wherever mutool wrote such a character (see
    well_formed), but the JSON keeps it: U+FFFF as itself, a control as
    itself, and a lone surrogate as three bytes that decode to three U+FFFD.
    Without this, a query holding the U+FFFD that Copy hands over from that
    line missed its own page. Making one of a run keeps the filter a
    filter: a run inside the query is inside a run of the line, so the
    query's single U+FFFD lands inside the line's.

    `digraph` is fold()'s second form, and the filter needs it for the same
    reason the exact pass does -- see probe_forms().
    """
    folded = _NOT_XML.sub("\ufffd", fold(text, digraph=digraph)[0])
    return _STAND_INS.sub("\ufffd", _WHITESPACE.sub("", folded))


def probe_forms(text):
    """The haystack forms of one line: one string, or two if it has umlauts.

    A collapsing rule would be cheaper -- fold every "oe" down to "o" and
    one probe covers both spellings -- and it is wrong, because a substring
    filter cannot survive a transformation that depends on context. "ue. In"
    collapses to "u. In", while the probe "e. In " taken from the same text
    collapses to itself, and the substring relation the whole index rests on
    is gone. Measured: 12 of 15,322 probes in the sweep stopped matching,
    and a probe that stops matching is a page the reader cannot search.
    """
    plain = squash(text)
    if not _UMLAUT.search(text):
        return (plain,)
    other = squash(text, digraph=True)
    return (plain,) if other == plain else (plain, other)


def needle_forms(query):
    """The forms of a query to try against probe_forms(). Empty if unusable."""
    plain = squash(query)
    if not plain:
        return ()
    other = squash(query, digraph=True)
    return (plain,) if other == plain else (plain, other)


def _in_reading_order(spans):
    """Span texts joined top-to-bottom, left-to-right."""
    ordered = sorted(spans, key=lambda s: ((s.box[1] + s.box[3]) / 2.0, s.box[0]))
    return "".join(s.text for s in ordered)


def _box_from_json(bbox):
    x = float(bbox.get("x", 0.0))
    y = float(bbox.get("y", 0.0))
    return (x, y, x + float(bbox.get("w", 0.0)), y + float(bbox.get("h", 0.0)))


def _same_row(row, span_range):
    """Does a span belong to the row whose spans span `row` vertically?

    Half the shorter extent must overlap. "Any overlap at all" looks safer
    for an over-inclusive index and is not: it swallowed the following line
    too, and sorting the combined spans by x interleaved the two, so
    "inclusion of MetaPost" came out as "inclusion of" + the next line +
    "MetaPost". Over-merging along a row only ever adds text; over-merging
    across rows destroys the adjacency the search depends on.
    """
    lo, hi = row
    y0, y1 = span_range
    overlap = min(hi, y1) - max(lo, y0)
    shorter = min(hi - lo, y1 - y0)
    return overlap > 0 and overlap >= 0.5 * shorter


def _merge_spans(spans):
    """JSON's `lines` are style runs; join the ones sharing a row.

    **This does not reproduce XML's lines, and must not be relied on to.**
    JSON splits at every font change, so "X1" arrives as "X" and "1" and a
    query spanning the change would be missed; but XML also splits a row
    where the horizontal gap is wide, keeping "Parallelization Experiment"
    apart from the page number "1" on the same baseline. Reconstructing that
    rule from JSON alone reached 52 of 56 fixture pages and no further, so
    it is not reconstructed at all.

    Instead this joins every span sharing a row, gap or no gap, which can
    only ever produce *more* text than XML would put on one line. That makes
    the index over-inclusive: it may propose a page whose exact search finds
    nothing, and it cannot miss a page that XML would match. False positives
    cost one page of XML; false negatives would lose a result silently.
    """
    # Sweep in reading order, and hold each row to the *intersection* of the
    # vertical extents already in it. Two weaker rules were tried and both
    # broke on this page of the DVI manual: testing against whichever row
    # opened first made the result depend on mutool's emit order, and
    # testing against the previous span let one tall glyph bridge two lines
    # -- a bullet 18 units high overlaps both the line it introduces and the
    # one below, so the sweep chained them and sorting by x interleaved the
    # two lines' words. An intersection cannot chain: absorbing the bullet
    # narrows the row rather than widening it.
    spans = sorted(spans, key=lambda s: ((s.box[1] + s.box[3]) / 2.0, s.box[0]))
    rows = []
    for span in spans:
        extent = (span.box[1], span.box[3])
        if rows and _same_row(rows[-1][1], extent):
            rows[-1][0].append(span)
            rows[-1][1] = (max(rows[-1][1][0], extent[0]),
                           min(rows[-1][1][1], extent[1]))
        else:
            rows.append([[span], extent])
    out = []
    for row, _extent in rows:
        row.sort(key=lambda s: s.box[0])
        boxes = [s.box for s in row]
        out.append(Line("".join(s.text for s in row),
                        (min(b[0] for b in boxes), min(b[1] for b in boxes),
                         max(b[2] for b in boxes), max(b[3] for b in boxes))))
    return out


# ------------------------------------------- the parse steps aside for the UI
#
# A sublime_api call gives the GIL up, and a parsing worker waiting for it
# takes it; the UI thread then waits a whole switch interval (5 ms) to get it
# back -- per call. A UI callback making 20 calls took ~130 ms beside a parse
# (the convoy: Stream 5 measured 5-22 ms per call in the plugin host). So at
# its hand-over points the worker checks, every YIELD_EVERY of its time,
# whether one of the UI threads is inside Python -- running a callback, or
# waiting in an API call for the GIL back -- and if one is, sleeps
# YIELD_SLEEP: sleeping, it cannot take the GIL back before that thread has
# it. Between callbacks the plugin host's main and async threads run no
# Python and have no frame, so an idle UI costs only the check (<= 2 %).
# Measured in a model of the host (C-made UI threads): a 20-call poll 126-140
# -> 10 ms at its median, an API call 5.5 -> 0.08 ms. The design:
# ~/.claude-scratch/pdfpane/parse-stall/design-2.md, section 2.

# The threads a parse steps aside for, by id: a thread the host made outside
# `threading` is a new Dummy object in every callback, so only its ident is
# stable. The main thread from the start; the async thread from viewer._tick
# (defer_to). Replaced, never mutated in place, so a reader needs no lock.
_DEFER_TO = frozenset((threading.main_thread().ident,))

YIELD_EVERY = 0.001     # s of worker time between two checks

# What stepping aside sleeps. It must really WAIT: time.sleep(1e-4) waits
# 0.53 ms in the plugin host, which covers a whole short callback. Never
# sleep(0): on Windows it releases the GIL without waiting (0.4 us, measured
# in the host), the worker takes it straight back, and since that counts as
# a switch the waiting UI thread never even asks for it again -- the model's
# 20-call poll went from 130 ms to 500-800 ms.
YIELD_SLEEP = 0.0001

_clock = time.perf_counter
_next_check = 0.0

# The JSON hook steps aside every this many objects: the hook runs once per
# object, and a check per object would cost more than the parse it guards.
OBJECTS_PER_CHECK = 64
_objects_left = OBJECTS_PER_CHECK


def defer_to(thread_id):
    """Parses on other threads step aside while `thread_id` runs Python.
    viewer._tick registers Sublime's async thread with its own ident."""
    global _DEFER_TO
    if thread_id not in _DEFER_TO:
        _DEFER_TO = _DEFER_TO | {thread_id}


def courtesy():
    """A hand-over point (see above): at most one check per YIELD_EVERY, and
    a sleep only while a thread of _DEFER_TO is inside Python. On a
    deferred-to thread itself it never sleeps. It only ever sleeps, so no
    result depends on it."""
    global _next_check
    now = _clock()
    if now < _next_check:
        return
    defer = _DEFER_TO
    if threading.get_ident() not in defer:
        frames = sys._current_frames()
        busy = any(t in frames for t in defer)
        # The frames hold this one: kept, they made a cycle at every check,
        # and with it the parse's frames -- its chunk, its pages, its
        # Viewer -- alive until a collection (perf2 item 2).
        del frames
        if busy:
            time.sleep(YIELD_SLEEP)
    _next_check = _clock() + YIELD_EVERY


def _hand_over(obj):
    """The C JSON scanner calls this once per JSON object. Entering Python
    code is where the interpreter checks whether another thread asked for
    the GIL, so a 3 MB chunk no longer holds it for its whole ~75 ms: the
    UI thread's callbacks run between two objects (measured: worst wait
    ~25 ms instead of ~170 ms). Every OBJECTS_PER_CHECK objects it is also
    a courtesy point. Returning the object unchanged keeps the result
    exactly json.loads'."""
    global _objects_left
    _objects_left -= 1
    if _objects_left <= 0:
        _objects_left = OBJECTS_PER_CHECK
        courtesy()
    return obj


# ------------------------------------- fewer objects alive for the worker's GC
#
# Everything a decode builds is alive until the parse is done, so each index
# chunk pushed ~52 k dicts (on 3.14 every dict is GC-tracked) into the old
# generation, and the full collections that followed ran on the worker,
# holding the GIL 32-37 ms each, 16-19 per job in the plugin host. These two
# object_hooks let what the parse never reads die young: gen-2 passes 6 -> 3
# and ~60 % shorter in the model, results identical (design-2.md, section 3).
# Neither changes a process-wide setting: gc.freeze, thresholds and
# setswitchinterval are one value for every package in the host.

def _hollow(obj):
    """The page count's object_hook (renderer._json_page_count): every
    object without a "pages" key keeps its keys and drops its values, so
    what it held dies the moment its parent is complete. The count reads
    only len() and .get("pages"), which answer as before."""
    _hand_over(obj)
    return obj if "pages" in obj else dict.fromkeys(obj)


class TextBlock(dict):
    """A text block as parse_json reads it: every key of the block but
    "lines", and `spans`, the (text, box) of each line with a text. Anything
    reading it as a plain dict (it was a page, say) finds what it found
    before, but "lines"."""
    __slots__ = ("spans",)


def _text_block(obj):
    """parse_json's object_hook: a dict whose "type" is "text" -- parse_json's
    own test for a text block -- becomes a TextBlock, so its line dicts die
    young. On anything odd it returns the dict unchanged, and parse_json
    meets it, and raises on it, exactly as before."""
    _hand_over(obj)
    if obj.get("type") != "text":
        return obj
    try:
        spans = []
        for line in obj.get("lines", []):
            text = line.get("text", "")
            if text:
                spans.append((text, _box_from_json(line.get("bbox", {}))))
    except Exception:
        return obj
    block = TextBlock((k, v) for k, v in obj.items() if k != "lines")
    block.spans = tuple(spans)
    return block


def load_json(text):
    """json.loads of mutool's stext.json, with the GIL handed over as it goes.

    WHY: a single C call holds the GIL for its whole run, and a plain
    json.loads is one C call -- ~23 ms per MB, 73 ms on a 64-page chunk of
    pgfmanual (3.1 MB) -- so every Sublime callback arriving meanwhile
    (scrolling, typing) waited for its rest: 50-170 ms stalls, about two per
    index chunk (the count's parse and parse_json's). The pure-Python work
    around it never stalls (the interpreter hands over every 5 ms), so the
    fix is only to break the C call: the object_hook is a hand-over point
    per object. Measured on 46 index chunks, CPython 3.14 (3.12): worst gap
    beside it 27.5 ms (31.7) instead of 170 ms (87), cost -0.5 % (+0.7 %),
    i.e. noise; the result field-identical, malformed input raising the
    same error. The design: ~/.claude-scratch/pdfpane/parse-stall/design.md.
    """
    return json.loads(text, object_hook=_hand_over)


def parse_json(data):
    """mutool `-F stext.json` -> [Page]. Cheap, line-level, no page size.

    ~10x smaller than the XML form and ~14x faster to parse (6.7 MB / 2.3 s
    against 68 MB / 6.3 s for a 338-page manual), which is why the
    whole-document index is built from this and the XML is fetched only for
    pages being drawn.

    The page objects carry no page number, so the caller maps array index to
    page itself -- that is why the whole requested range has to be parsed in
    order rather than looked up.
    """
    if isinstance(data, bytes):
        data = data.decode("utf-8", "replace")
    # load_json's hand-over, and each text block compacted as it is decoded
    # (_text_block), so its line dicts never reach the old GC generation.
    doc = json.loads(data, object_hook=_text_block)
    pages = doc.get("pages", []) if isinstance(doc, dict) else doc
    out = []
    for page in pages:
        # Rows are built per block, not per page. Merging every block's spans
        # into shared rows was tried, to catch a query spanning two axis
        # labels of one plot: over 55,048 probes on 228 fixture pages it
        # fixed that case and broke twenty-two others, 10 misses becoming 32.
        lines = []
        probes = []
        page_spans = []
        blocks = []
        for block in page.get("blocks", []):
            courtesy()
            if block.get("type") != "text":
                continue                # an image block has no text to match
            if type(block) is TextBlock:
                spans = [Line(text, box) for text, box in block.spans]
            else:               # a block _text_block found odd: as it came
                spans = []
                for line in block.get("lines", []):
                    text = line.get("text", "")
                    if text:
                        spans.append(Line(text, _box_from_json(line.get("bbox", {}))))
            if not spans:
                continue
            page_spans.extend(spans)
            rows = _merge_spans(spans)
            blocks.append((len(lines), len(lines) + len(rows)))
            lines.extend(rows)
            probes.extend(squash(row.text) for row in rows)
            # Two supersets, because row grouping cannot be made to agree
            # with mutool's own line building (see _merge_spans): the block's
            # whole text in reading order, and below, the page's. A query
            # that spans a boundary the rows got wrong is still found in one
            # of these. They only ever add candidates.
            probes.append(squash(_in_reading_order(spans)))
        if page_spans:
            # Both forms, and only here. The page's whole text in reading
            # order already contains every row contiguously, so one extra
            # string per page covers the umlaut spellings that the row
            # probes would otherwise need one extra string each for -- and
            # in a German document that is most rows.
            probes.extend(probe_forms(_in_reading_order(page_spans)))
        out.append(Page(lines, probes=[p for p in probes if p],
                        spans=[s.box for s in page_spans], blocks=blocks,
                        unreadable=bool(page.get("unreadable"))))
    return out


def span_boxes(page):
    """The unmerged text boxes of a page, packed flat as 32-bit floats.

    Packed because the viewer keeps one of these per page for the life of the
    tab. Measured on the 338-page fixture (14,775 rows): Python tuples of
    four floats cost 186 bytes a span, an array('f') 19 -- which is about a
    tenth of what the probe strings already cost, so retaining the geometry
    is effectively free. A single-precision float carries a page coordinate
    to four decimal places, which is three more than a pixel needs.

    The caller reads them four at a time; see viewer.page_bands.
    """
    boxes = page.spans if page.spans is not None else [l.box
                                                       for l in page.lines]
    flat = array.array("f")
    for box in boxes:
        flat.extend(box)
    return flat


# How far outside a span a press may land and still be taken as that span,
# in units of the span's own height. Relative rather than absolute because
# the spans of a math display are a fraction of the height of body text and
# the gaps between them scale with them: one absolute tolerance would either
# swallow a neighbouring row of 9pt text or leave a display equation as
# unclickable as it is today.
#
# 0.6 is a little over half a line: it closes the gap between two spans that
# a reader sees as touching, and stops short of the next row of a paragraph,
# whose baselines are a whole leading apart -- 0.41 char-heights and up, the
# same separation _same_baseline is built on.
SNAP = 0.6


def span_at(boxes, x, y, snap=SNAP):
    """Which span of a page a point in stext units landed on, or None.

    `boxes` is one flat array from span_boxes(). Inside a span wins
    outright; otherwise the nearest span within `snap` of its own height is
    taken; otherwise nothing was pressed, which is an answer -- blank paper,
    a margin and a figure are not text and must not be snapped onto one.

    This is what a click point can do and a drawn target never could. A
    hotspot is a rectangle that must not touch its neighbour --

        # No padding: a hotspot grown by half a point would reach into the
        # line below it and take its clicks.      -- viewer.page_bands

    -- so the space between two spans has to stay dead, which in a display
    equation is most of the area. Distance is resolved here, in Python,
    against a point that is already exact, so nothing has to be grown and
    nothing is stolen: overlapping candidates are ranked, not fought over.

    Normalised by each candidate's own height rather than compared raw, so a
    subscript beside a fraction competes with the fraction on equal terms
    instead of losing to it for being small.
    """
    best = None
    best_score = None
    for k in range(len(boxes) // 4):
        x0, y0, x1, y1 = boxes[k * 4:k * 4 + 4]
        dx = x0 - x if x < x0 else (x - x1 if x > x1 else 0.0)
        dy = y0 - y if y < y0 else (y - y1 if y > y1 else 0.0)
        if dx == 0.0 and dy == 0.0:
            return k                        # inside; nothing beats it
        height = max(1e-6, y1 - y0)
        score = (dx * dx + dy * dy) ** 0.5 / height
        if best_score is None or score < best_score:
            best, best_score = k, score
    if best_score is not None and best_score <= snap:
        return best
    return None


# Anchored to the attribute, not to the string "page<digits>" anywhere in the
# blob. mutool's XML opens with <document name="..."> carrying the file's own
# path, so the loose form matched the DOCUMENT before it matched any page:
# a PDF under a directory called "page12" or named "page3.pdf" mapped every
# parsed page to the wrong number, and search answered "no match" for text
# that was plainly on the page.
_PAGE_ID = re.compile(r'<page\b[^>]*\bid="page(\d+)"')

# And the path is written WITHOUT escaping, as is every font's name: mutool
# 1.23.10 prints both with a bare %s. So a PDF called "Q&A.pdf", or any PDF
# in a folder called "R&D", or any page set in a font a PDF names "A&B",
# was not XML at all -- every page failed to parse, and search called them
# unreadable and found nothing on them. Neither name is read by anything
# here, so both are cut out before the parse rather than repaired: there is
# no reliable repair of a string whose closing quote may be inside it.
#
# The path runs to the `">` that ends its line, because mutool ends the tag
# with a newline and the rest of the document is escaped text -- so only a
# file name holding `">` and then a newline can still break it, which no
# Windows file name can.
#
# A font's name runs to its `" size="N">` at the end of a line that a <char>
# follows, because mutool opens a font only for the character it writes next
# (measured on mutool 1.23.10: every <font> in the fixtures). Unlike a path,
# a font's name is the PDF's to choose on every system, any byte but NUL, so
# a crafted one holding `" size="1">`, a newline and "<char" can still break
# its page; that page then reads as one whose text could not be read, and
# the search says so (viewer._unreadable_note). The font keeps its size.
# The suite holds the cut to the fixtures' output: it removes the names and
# not one element.
_DOCUMENT_NAME = re.compile(r'<document name=".*?">(?=\r?\n)', re.S)
_FONT_NAME = re.compile(
    r'<font name=".*?" size="([^"]*)">(?=\r?\n<char\b)', re.S)


def without_names(data):
    """mutool's stext XML with the document's and the fonts' names cut out,
    the two strings it does not escape. Everything else is unchanged."""
    data = _DOCUMENT_NAME.sub("<document>", data, count=1)
    return _FONT_NAME.sub(r'<font size="\1">', data)


# XML 1.0 forbids some characters even as a reference, and mutool writes
# every character outside printable ASCII as one: a glyph a font maps to
# U+FFFF came out as "&#xffff;" and the whole page failed to parse, while
# the JSON index read it -- so a search through it said "no match" with
# nothing about the page. Measured on mutool 1.23.10: U+FFFE, U+FFFF, a lone
# surrogate, and a C0 control inside a multi-character mapping all reach
# the XML this way.
#
# Each becomes U+FFFD, one character for one: the char element keeps its
# quad, so Line.text and Line.chars stay one-to-one and every hit offset and
# rect after it is where it was. Dropping it would leave a box with no
# character and shift every highlight after it on the line. The index holds
# a different character at that spot, which squash() makes not matter.
#
# The hex references are matched only when forbidden, because mutool writes
# every non-ASCII character as one. Measured 2026-11-14 on eight pages of
# rotated-and-large.pdf with their letters made CJK references (1.5 MB,
# 7,513 of them, parse_xml ~75 ms): a callback for every reference took
# 9.9 ms, this 4.8 ms. The ranges, after any leading zeros:
# 0-8, B, C, E-1F (one or two digits), D800-DFFF, FFFE, FFFF, and anything
# past 10FFFF. mutool never writes a decimal one; those are judged one by
# one. The suite holds the pattern to _is_xml_char at every code point.
_FORBIDDEN_REF = re.compile(
    r"&#(?:[xX]0*(?:[0-8bcefBCEF]|1[0-9a-fA-F]|[dD][89a-fA-F][0-9a-fA-F]{2}"
    r"|[fF]{3}[eEfF]|(?:1[1-9a-fA-F]|[2-9a-fA-F][0-9a-fA-F])[0-9a-fA-F]{4}"
    r"|[1-9a-fA-F][0-9a-fA-F]{6,})|([0-9]+));")


def _is_xml_char(code):
    return (code in (0x9, 0xA, 0xD) or 0x20 <= code <= 0xD7FF
            or 0xE000 <= code <= 0xFFFD or 0x10000 <= code <= 0x10FFFF)


def _stand_in(match):
    decimal = match.group(1)
    if decimal is not None and _is_xml_char(int(decimal)):
        return match.group(0)
    return "&#xfffd;"


def well_formed(data):
    """mutool's stext XML as a parser will take it: without_names, and each
    character reference XML forbids made U+FFFD. Nothing parse_xml reads
    changes in a document that was well-formed already."""
    return _FORBIDDEN_REF.sub(_stand_in, without_names(data))


def _box_from_quad(quad):
    """A char quad is four corners; rotated text makes them non-axis-aligned,
    so take the bounding box rather than assuming corner order."""
    nums = [float(v) for v in quad.split()]
    xs = nums[0::2]
    ys = nums[1::2]
    return (min(xs), min(ys), max(xs), max(ys))


# How wide a gap may be and still be a word space, as a multiple of the line
# height. mutool splits a visual row into several <line> elements wherever it
# sees a gap it thinks is significant, and the split is invisible to a reader
# -- so a phrase across one was unfindable, including in every numbered
# heading, where LaTeX puts the number in a box of its own.
#
# Measured across the fixtures, gap / line height:
#
#   0.70 - 0.85   an ordinary space between sentences on one line
#   1.12 - 1.15   a LaTeX section number and its title ("1" + "Alpha")
#   1.75 - 2.32   the two cells of a description list ("-o filename" + "Set")
#   7.8  - 15.6   table columns, and a footer's left and right ends
#
# 1.5 sits in the empty band between the second group and the third. Above
# it, joining two runs would invent phrases that span a table's columns.
MERGE_GAP = 1.5


def _baseline(line):
    """A run's baseline, as the median of its characters' bottom edges.

    The median rather than the box: one tall glyph or one descender stretches
    a run's bounding box by a third of its height, and comparing boxes then
    reports two wrapped lines of a paragraph as one row -- which is how the
    first version of this merge fused a bullet with the line beneath it.
    """
    bottoms = sorted(c[3] for c in (line.chars or ()))
    if not bottoms:
        return line.box[3]
    return bottoms[len(bottoms) // 2]


def _char_height(line):
    heights = sorted(c[3] - c[1] for c in (line.chars or ()))
    if not heights:
        return max(1e-6, line.box[3] - line.box[1])
    return max(1e-6, heights[len(heights) // 2])


def _same_baseline(a, b):
    """Do two runs sit on one line of text, as a reader would see it?

    Measured on the fixtures: runs of one visual row share a baseline to
    within a fifth of a character height (a section number and its title
    differ by 0.00), while consecutive wrapped lines of a paragraph differ by
    a whole leading -- 0.41 and up in units of character height.
    """
    return abs(_baseline(a) - _baseline(b)) <= 0.3 * min(_char_height(a),
                                                         _char_height(b))


def _merge_row(lines):
    """Join runs on one visual row that a reader would read as one line.

    The joined line keeps a box per character, because that is what places a
    highlight -- and it gains one for the space it inserts, spanning the gap
    itself, so a match that covers the space is drawn over the gap the reader
    can see.
    """
    lines = sorted(lines, key=lambda line: line.box[0])
    out = [lines[0]]
    for line in lines[1:]:
        last = out[-1]
        height = max(1e-6, last.box[3] - last.box[1])
        gap = line.box[0] - last.box[2]
        if gap > MERGE_GAP * height or not _same_baseline(last, line):
            out.append(line)
            continue
        space = (last.box[2], min(last.box[1], line.box[1]),
                 line.box[0], max(last.box[3], line.box[3]))
        chars = list(last.chars or []) + [space] + list(line.chars or [])
        box = (min(last.box[0], line.box[0]), min(last.box[1], line.box[1]),
               max(last.box[2], line.box[2]), max(last.box[3], line.box[3]))
        out[-1] = Line(last.text + " " + line.text, box, chars)
    return out


def _rows_of(lines):
    """Group lines that share a visual row, in reading order."""
    rows = []
    for line in lines:
        for row in rows:
            if _same_baseline(row[0], line):
                row.append(line)
                break
        else:
            rows.append([line])
    return rows


# How much XML expat reads per call. A call holds the GIL; at ~20 ms per MB,
# 64K characters is ~1.5 ms, and the loop between two feeds is where another
# thread may take it. Piece size costs nothing measurable (16K-1M: within noise).
XML_PIECE = 1 << 16


class Stopped(Exception):
    """A parse its caller asked to stop (parse_xml's `stop`): the count's
    read, which every other text job comes before."""


def _xml_tree(text, stop=None):
    """ET.fromstring(text), fed to expat in XML_PIECE pieces: the same parser,
    the same tree, the same ParseError (expat counts lines across feeds).

    WHY: a single C call holds the GIL for its whole run, and ET.fromstring
    is one -- ~20 ms per MB, 90 ms on an 8-page batch of pgfmanual (4.5 MB)
    -- so a Sublime callback arriving meanwhile waited for its rest (up to
    120 ms beside the worker's XML path). Between two feeds the interpreter
    may hand the GIL over. Measured on 18 XML batches, CPython 3.14 (3.12):
    worst gap beside it 25 ms (24) instead of 120 ms (126), cost -2.6 %
    (+1.7 %), i.e. noise; the tree identical, malformed input raising the
    same error. The design: ~/.claude-scratch/pdfpane/parse-stall/design.md.
    """
    parser = ET.XMLParser(target=ET.TreeBuilder())
    for at in range(0, len(text), XML_PIECE):
        parser.feed(text[at:at + XML_PIECE])
        courtesy()
        if stop is not None and stop():
            raise Stopped()
    return parser.close()


def parse_xml(data, stop=None):
    """mutool `-F stext` -> [Page] with a box per character and a page size.

    Returned in document order, same as parse_json. The `id` attribute holds
    the real page number ("page112"), which the caller may need when only a
    subset was requested.
    """
    if isinstance(data, bytes):
        data = data.decode("utf-8", "replace")
    root = _xml_tree(well_formed(data), stop)
    pages = []
    for page_el in root.iter("page"):
        if stop is not None and stop():
            raise Stopped()
        merged = []
        blocks = []
        # PER BLOCK, and that boundary is load-bearing. mutool's <line> is a
        # run rather than a line, so a phrase spanning two of them was
        # unfindable even though a reader sees one line -- but the JSON index
        # only ever joins runs within a block, and it decides which pages are
        # worth fetching XML for. Joining across a block here would let the
        # XML match text the index will never propose, which is a search that
        # skips a page it can see. The suite asserts that invariant directly.
        for block_el in page_el.iter("block"):
            courtesy()
            lines = []
            for line_el in block_el.iter("line"):
                chars = []
                text = []
                for char_el in line_el.iter("char"):
                    quad = char_el.get("quad")
                    if quad is None:
                        continue
                    text.append(char_el.get("c", ""))
                    chars.append(_box_from_quad(quad))
                if not chars:
                    continue
                box = (min(c[0] for c in chars), min(c[1] for c in chars),
                       max(c[2] for c in chars), max(c[3] for c in chars))
                lines.append(Line("".join(text), box, chars))
            start = len(merged)
            for row in _rows_of(lines):
                merged.extend(_merge_row(row))
            if len(merged) > start:
                blocks.append((start, len(merged)))
        pages.append(Page(merged,
                          float(page_el.get("width", 0.0) or 0.0),
                          float(page_el.get("height", 0.0) or 0.0),
                          blocks=blocks,
                          unreadable=page_el.get("unreadable") == "1"))
    return pages


def page_numbers(data):
    """The 1-based page numbers an XML stext blob covers, in order.

    Callers pair these with parse_xml's pages positionally, so a count that
    disagrees with the parse is not a detail -- it silently shifts every
    page's text onto its neighbour. Better to return nothing and let the
    caller treat the batch as unreadable.
    """
    if isinstance(data, bytes):
        data = data.decode("utf-8", "replace")
    return [int(m.group(1)) for m in _PAGE_ID.finditer(without_names(data))]


# ---------------------------------------------------------------- searching

# What the find panel's toggles mean here. A value object rather than three
# arguments, because it travels from the panel through the viewer and the
# session to every page, and because a session has to be able to tell that
# the flags changed -- retyping the same query with "regex" newly on is a
# different search.
Flags = collections.namedtuple("Flags", "regex case whole_word")
Flags.__new__.__defaults__ = (False, False, False)
PLAIN = Flags()


class BadPattern(ValueError):
    """A regular expression the reader typed that will not compile."""


def compile_query(query, flags=PLAIN):
    """The regex form of a query, or None when matching is literal.

    Regex matches the RAW line text, not the folded form. Folding is for a
    reader who types "Grosse" and means "Größe"; someone writing `Gr.+e` is
    working at the level of the characters themselves, and folding the
    pattern would rewrite their character classes underneath them. So this
    is the one mode where what is on the page is what is matched.
    """
    if not flags.regex:
        return None
    pattern = query
    if flags.whole_word:
        pattern = r"\b(?:%s)\b" % pattern
    try:
        return re.compile(pattern, 0 if flags.case else re.IGNORECASE)
    except re.error as e:
        raise BadPattern(str(e))


def _is_word(ch):
    return ch.isalnum() or ch == "_"


def _whole(text, start, end):
    """Is text[start:end] bounded by non-word characters?"""
    if start > 0 and _is_word(text[start - 1]):
        return False
    return not (end < len(text) and _is_word(text[end]))


def search_page(page, query, page_index=0, flags=PLAIN):
    """Every occurrence of `query` in `page`, as Hits with source offsets.

    Matching is per line. A phrase broken across a line ending is not found,
    which is what every PDF reader does: mutool's lines are visual runs, so
    "the end" and "of it" on two lines are not adjacent in any useful sense.
    """
    if flags.regex:
        return _search_regex(page, query, page_index, flags)
    folded_query, _ = fold(query, lower=not flags.case)
    if not folded_query:
        return []
    # The umlaut-as-digraph form of the query, matched against the same form
    # of the line -- see fold(). Skipped, per line, when it would be the same
    # comparison twice, which is every line of a document without umlauts.
    digraph_query, _ = fold(query, digraph=True, lower=not flags.case)
    same_query = digraph_query == folded_query
    hits = []
    for i, line in enumerate(page.lines):
        found = set()
        for form, needle in ((False, folded_query), (True, digraph_query)):
            if form and same_query and not _UMLAUT.search(line.text):
                continue
            folded, index_map = fold(line.text, digraph=form,
                                     lower=not flags.case)
            start = folded.find(needle)
            while start != -1:
                end = start + len(needle)
                if flags.whole_word and not _whole(folded, start, end):
                    start = folded.find(needle, start + 1)
                    continue
                # Map back to source offsets. end - 1 is the last folded
                # character that is part of the match, and its source
                # character is the last one to highlight.
                found.add((index_map[start], index_map[end - 1] + 1))
                start = folded.find(needle, start + 1)
        # Both forms answer the same occurrence whenever the reader typed the
        # spelling the page uses, so the same span must not become two hits
        # for find-next to walk through twice.
        for begin, end in sorted(found):
            hits.append(Hit(page_index, i, begin, end))
    return hits


def _search_regex(page, query, page_index, flags):
    """A regular expression over the raw text, line by line.

    No index_map: the offsets a regex reports are already source offsets,
    which is the other half of matching the raw text rather than the folded
    form. An empty match is skipped rather than looped on -- `a*` matches
    nothing at every position, and a band on nothing is not a hit.
    """
    try:
        pattern = compile_query(query, flags)
    except BadPattern:
        return []
    hits = []
    for i, line in enumerate(page.lines):
        for m in pattern.finditer(line.text):
            if m.end() > m.start():
                hits.append(Hit(page_index, i, m.start(), m.end()))
    return hits


def probes_of(page):
    """The haystacks for one parsed page, for a caller that retains them."""
    if page.probes is not None:
        return tuple(page.probes)
    out = []
    for line in page.lines:
        out.extend(probe_forms(line.text))
    return tuple(out)


def candidate_pages(pages, query, first_page=0, flags=PLAIN):
    """Pages that might contain `query`, from the cheap JSON index.

    Deliberately not a hit count. The index joins spans more freely than
    mutool's own line building does (see _merge_spans), so it can propose a
    page whose exact search finds nothing -- but it cannot miss one. The
    caller walks these in reading order and asks XML for the truth, which is
    also why there is no global "N of M" up front: producing one would mean
    fetching XML for every candidate page, and for a query like "e" that is
    the whole document.
    """
    if flags.regex:
        # No substring to filter on, so every page that has any text is a
        # candidate. That is the honest answer and it is the slow one: the
        # filter exists to avoid fetching the structured text of every page,
        # and a regex costs exactly that. Widening is the only direction a
        # filter may be wrong in.
        return [first_page + offset for offset, page in enumerate(pages)
                if page.lines]
    needles = needle_forms(query)
    if not needles:
        return []
    out = []
    for offset, page in enumerate(pages):
        haystacks = (page.probes if page.probes is not None
                     else probes_of(page))
        if any(needle in haystack
               for haystack in haystacks for needle in needles):
            out.append(first_page + offset)
    return out


# What counts as the edge of a word. Not str.split(): a highlight the
# reader asked for by pointing at "Grosse," should cover the word and not
# the comma, and should not stop inside "co-operate" either.
WORD_BREAK = " \t\n\u00a0\u2002\u2003\u2009"
WORD_TRIM = ".,;:!?\u2019'\")]}\u201d\u00b7"


def line_at(page, x, y, snap=SNAP):
    """The whole line under a point, as (text, box), or None.

    `word_at`'s first half, stopped before it goes looking for characters:
    the same nearest-line rule, so pointing at a word and pointing at the
    line it sits in reach the same row. Separate rather than a flag on
    `word_at` because a line needs no character boxes at all -- it answers
    on the JSON parse as well as the XML one, and reads the same on a page
    whose glyph boxes mupdf could not give.
    """
    best = _nearest_line(page, x, y, snap)
    return (best.text, tuple(best.box)) if best is not None else None


def _nearest_line(page, x, y, snap):
    """The line a point belongs to: inside wins, else nearest within snap."""
    index = _nearest_index(page, x, y, snap)
    return page.lines[index] if index is not None else None


def _nearest_index(page, x, y, snap):
    """Which line a point belongs to, by index, or None.

    Distance is normalised by the line's OWN height, the way `span_at`
    does it, so a caption in small type does not lose a press to a heading
    twice its size sitting further away.

    By index rather than by object because a sentence and a paragraph both
    need to know WHERE in the page the row sits, to find the block around
    it. Searching the list for the row again would work and would also be
    the one place a duplicate line could send the answer elsewhere.
    """
    if not page.lines:
        return None
    best, best_score = None, None
    for index, line in enumerate(page.lines):
        x0, y0, x1, y1 = line.box
        dy = y0 - y if y < y0 else (y - y1 if y > y1 else 0.0)
        dx = x0 - x if x < x0 else (x - x1 if x > x1 else 0.0)
        if dx == 0.0 and dy == 0.0:
            return index
        height = max(1e-6, y1 - y0)
        score = (dx * dx + dy * dy) ** 0.5 / height
        if best_score is None or score < best_score:
            best, best_score = index, score
    if best is None or (best_score or 0.0) > snap:
        return None
    return best


# A line ending in one of these, with the next row starting in lower case,
# was broken by the typesetter rather than written that way.
HYPHENS = "-\u00ad\u2010\u2011"


def join_rows(rows):
    """Rows -> (flowing text, where each row's text starts in it).

    A PDF has no paragraphs, only rows that happen to sit under each other,
    so anything longer than a line has to be put back together here.

    THE HYPHEN RULE, and why it is this one: a row ending in a hyphen runs
    straight into the next with no space, and the hyphen itself goes only if
    the next row starts in LOWER CASE -- which means the typesetter put it
    there. In German that is close to exact in both directions:
    "Zusammen-/setzung" rejoins as one word because `setzung` is lower case,
    and "E-/Mail" keeps its hyphen because `Mail` is a noun and so
    capitalised. It is his language and his documents, so it is the case
    worth being right about.

    The offsets are what make a sentence findable: a press lands on a
    character of one row, and the sentence around it is a span of the joined
    string.
    """
    out = []
    offsets = []
    total = 0
    for row in rows:
        text = row.text
        if out:
            previous = out[-1]
            if previous and previous[-1] in HYPHENS:
                # NO SPACE either way -- a row ending in a hyphen continues
                # into the next one, and only the hyphen itself is in
                # question. Joining with a space gave "E- Mail", which the
                # suite caught the first time this ran.
                if text[:1].islower():
                    out[-1] = previous[:-1]
                    total -= 1
            else:
                out.append(" ")
                total += 1
        offsets.append(total)
        out.append(text)
        total += len(text)
    return "".join(out), offsets


# Enough of a sentence end to be useful, and no attempt at more. Everything
# about this is a heuristic; the tests say what it does and does not do.
TERMINATORS = ".!?\u2026"
_CLOSERS = "\"'\u201d\u2019)]\u00bb"
# Abbreviations that end in a full stop and are routinely followed by a
# capital, which is otherwise exactly what a sentence boundary looks like.
# Short on purpose: a longer list is a bigger thing to be wrong about, and
# a missed boundary costs one sentence too many, never a wrong one.
ABBREVIATIONS = frozenset((
    "dr", "prof", "mr", "mrs", "ms", "st", "nr", "bd", "hrsg", "vgl",
    "ca", "bzw", "ggf", "usw", "etc", "abb", "tab", "kap", "jh", "sog",
))

# A list item's MARKER, which is where a list without full stops needs a
# sentence boundary it has no punctuation for -- reported from a real thesis
# on 2026-09-11, where Sentence handed over several items at once. Two shapes,
# and neither is a list of glyphs, because bullet glyphs vary:
#
#   * one character that is neither a letter nor a digit, which is how "•",
#     "◦", "▪", "–", "*" and a symbol font's private-use bullet all arrive.
#     It may be glued to the item: `_merge_spans` joins a row's runs with
#     nothing between them, and a bullet is usually a run of its own. Quotes,
#     brackets and punctuation are excluded, because prose rows start with
#     them.
#   * an enumerator -- "1.", "2)", "(3)", "a)", "(b)", "iv." -- then a space.
#     A single letter counts only with a bracket: "z. B." and "S. 12" start
#     rows of German prose, and would otherwise be list items.
#
# Neither is trusted on its own: see `_item_starts`.
_NOT_MARKERS = TERMINATORS + _CLOSERS + "\"'„“‘«([{,;:"
_ENUMERATOR = re.compile(
    r"(?:\(?\d{1,3}[.)]|\(?[a-zA-Z]\)|\(?[ivxlcIVXLC]{2,6}[.)])\s")


def _marker(text):
    """The list marker a row starts with -- a glyph, or "enumerator" -- or
    None."""
    body = text.lstrip()
    if not body:
        return None
    if _ENUMERATOR.match(body):
        return "enumerator"
    first = body[0]
    if first.isalnum() or first in _NOT_MARKERS:
        return None
    return first


def _item_starts(rows):
    """Indices of the rows of one block that begin a list item.

    A block is a list only when some marker starts at least TWO of its rows:
    a list has several items, and a prose row that happens to begin with a
    dash -- "– und dann", wrapped there by the typesetter -- has no sibling.
    Once it is a list, every row with a marker counts, so a nested list's
    single sub-item ("• Oben", "– darunter", "• Oben zwei") is still an item
    of its own.
    """
    marks = [_marker(row.text) for row in rows]
    counts = {}
    for mark in marks:
        if mark is not None:
            counts[mark] = counts.get(mark, 0) + 1
    if not any(count >= 2 for count in counts.values()):
        return []
    return [index for index, mark in enumerate(marks) if mark is not None]


def _without_bullet(text):
    """`text` without a leading bullet glyph. An enumerator stays: "3." is
    part of what the item says, and a "•" is decoration."""
    mark = _marker(text)
    if mark is None or mark == "enumerator":
        return text
    return text.lstrip()[1:].lstrip()


def _starts_sentence(text, stop, nxt):
    """Is the terminator at `stop` a real end, with `nxt` the next word?"""
    if not text[nxt:nxt + 1].isupper():
        # A new sentence starts with a capital. Requiring one costs the
        # rare sentence opening with a numeral and saves every "Abb. 3",
        # "S. 12" and "Kapitel 2." in a German thesis.
        return False
    if stop and text[stop - 1].isdigit():
        return False                    # "3." -- an ordinal or a list item
    word = []
    index = stop - 1
    while index >= 0 and (text[index].isalpha() or text[index] in HYPHENS):
        word.append(text[index])
        index -= 1
    word = "".join(reversed(word))
    if len(word) == 1:
        # An initial, and in German also half of "z. B." and "u. a.".
        return False
    return word.lower() not in ABBREVIATIONS


def _sentences(text):
    """The sentences of one stretch of text, by punctuation alone. See
    sentences()."""
    out = []
    start = 0
    index = 0
    size = len(text)
    while index < size:
        if text[index] in TERMINATORS:
            stop = index + 1
            while stop < size and text[stop] in _CLOSERS:
                stop += 1
            nxt = stop
            while nxt < size and text[nxt].isspace():
                nxt += 1
            if nxt > stop and _starts_sentence(text, index, nxt):
                out.append((start, stop))
                start = nxt
                index = nxt
                continue
        index += 1
    if start < size:
        out.append((start, size))
    return out



def sentences(text, cuts=()):
    """(start, end) for each sentence in `text`. Never empty for non-empty.

    `cuts` are offsets where a sentence starts whatever the punctuation
    says: the first character of a list item. The text between two cuts is
    split by the ordinary rule, so an item with sentences of its own keeps
    them. With no cuts this is exactly the punctuation rule, span for span.
    """
    size = len(text)
    bounds = sorted({0, size} | {cut for cut in cuts if 0 < cut < size})
    out = []
    for lo, hi in zip(bounds, bounds[1:]):
        if hi < size:
            # The join's space before the next item belongs to neither.
            while hi > lo and text[hi - 1].isspace():
                hi -= 1
        out.extend((lo + a, lo + b) for a, b in _sentences(text[lo:hi]))
    return out

def _block_range(page, index):
    """The (start, end) of the block holding line `index`.

    Falls back to the row itself when a page carries no block ranges, which
    is smaller than the truth and never different from it -- see Page.
    """
    for start, end in (page.blocks or ()):
        if start <= index < end:
            return start, end
    return index, index + 1


def _union(rows):
    return (min(r.box[0] for r in rows), min(r.box[1] for r in rows),
            max(r.box[2] for r in rows), max(r.box[3] for r in rows))


def _char_index(line, x):
    """Which character of a row a press landed on. 0 without glyph boxes."""
    chars = line.chars
    if not chars:
        return 0
    best, best_gap = 0, None
    for index, box in enumerate(chars):
        if box[0] <= x <= box[2]:
            return index
        gap = box[0] - x if x < box[0] else x - box[2]
        if best_gap is None or gap < best_gap:
            best, best_gap = index, gap
    return best


def paragraph_at(page, x, y, snap=SNAP):
    """The whole block under a point, as (text, box), or None.

    A block is what a PDF has instead of a paragraph: mutool's own grouping,
    which both parsers were already careful to keep intact for reasons of
    their own. It is not always what a reader would call a paragraph -- a
    two-column page can put a whole column in one block, and a heading is
    usually its own -- but it is a real structure in the file rather than a
    guess made from whitespace.
    """
    index = _nearest_index(page, x, y, snap)
    if index is None:
        return None
    start, end = _block_range(page, index)
    rows = page.lines[start:end]
    text, _offsets = join_rows(rows)
    return (text, _union(rows)) if text.strip() else None


def sentence_at(page, x, y, snap=SNAP):
    """The sentence under a point, as (text, box), or None.

    The block around the row is rejoined, the press is turned into an offset
    in that string, and the sentence containing the offset is the answer --
    so a sentence that runs over three rows, or over a hyphen the typesetter
    inserted, comes back whole. The box covers only the rows the sentence
    actually touches.

    Where a page carries no glyph boxes the press resolves to the START of
    its row, which puts it in the sentence that row begins in. That is the
    same degradation `word_at` already has, and for the same reason.

    A LIST without full stops has no punctuation to split on, so each item's
    first row starts a sentence of its own -- see `_item_starts` -- and a
    bullet in front of it is left out of the answer. Without that, a press
    on one item handed over the whole list under an entry saying "Sentence".
    """
    index = _nearest_index(page, x, y, snap)
    if index is None:
        return None
    start, end = _block_range(page, index)
    rows = page.lines[start:end]
    text, offsets = join_rows(rows)
    if not text.strip():
        return None
    items = {offsets[row] for row in _item_starts(rows)}
    at = offsets[index - start] + _char_index(page.lines[index], x)
    for first, last in sentences(text, items):
        if first <= at < last:
            touched = [row for row_index, row in enumerate(rows)
                       if offsets[row_index] < last
                       and (offsets[row_index + 1]
                            if row_index + 1 < len(offsets)
                            else len(text)) > first]
            body = text[first:last].strip()
            if first in items:
                body = _without_bullet(body)
            return (body, _union(touched or rows)) if body else None
    return None


def word_at(page, x, y, snap=SNAP):
    """The word under a point, as (text, (x0, y0, x1, y1)), or None.

    The point is in stext units, which is the space a press already arrives
    in. Used to turn "the reader pointed here" into a rectangle worth
    writing a highlight over, so it answers with the geometry of the word
    rather than of the line: a highlight over a whole row when someone
    pointed at one word is not what they asked for.

    Character boxes are the only way to do this and they are not free --
    `Line.chars` comes from the XML text, which the viewer reads per page
    and drops. So this takes a parsed page and does no work of its own.

    `snap` reaches the nearest line the way `span_at` does, because a press
    lands where a reader aims and the gap between two lines belongs to
    whichever is nearer.
    """
    if not page.lines:
        return None
    best, best_score = None, None
    for line in page.lines:
        x0, y0, x1, y1 = line.box
        dy = y0 - y if y < y0 else (y - y1 if y > y1 else 0.0)
        dx = x0 - x if x < x0 else (x - x1 if x > x1 else 0.0)
        if dx == 0.0 and dy == 0.0:
            best, best_score = line, 0.0
            break
        height = max(1e-6, y1 - y0)
        score = (dx * dx + dy * dy) ** 0.5 / height
        if best_score is None or score < best_score:
            best, best_score = line, score
    if best is None or (best_score or 0.0) > snap:
        return None
    if not best.chars or len(best.chars) != len(best.text):
        # Nothing finer than the line is available; a caller that wanted a
        # word gets the line and can say so, rather than a wrong word.
        return (best.text, tuple(best.box))
    # The character the point is on, or the nearest one on that line.
    index, closest = None, None
    for i, (cx0, _cy0, cx1, _cy1) in enumerate(best.chars):
        if cx0 <= x <= cx1:
            index = i
            break
        gap = cx0 - x if x < cx0 else x - cx1
        if closest is None or gap < closest[0]:
            closest = (gap, i)
    if index is None:
        index = closest[1] if closest else 0
    if best.text[index] in WORD_BREAK:
        return None                     # the space between two words
    start = index
    while start > 0 and best.text[start - 1] not in WORD_BREAK:
        start -= 1
    end = index + 1
    while end < len(best.text) and best.text[end] not in WORD_BREAK:
        end += 1
    # Punctuation hanging off either side is not part of the word a reader
    # pointed at, unless it is all they pointed at.
    while end - 1 > index and best.text[end - 1] in WORD_TRIM:
        end -= 1
    while start < index and best.text[start] in WORD_TRIM:
        start += 1
    boxes = best.chars[start:end]
    if not boxes:
        return None
    return (best.text[start:end],
            (min(b[0] for b in boxes), min(b[1] for b in boxes),
             max(b[2] for b in boxes), max(b[3] for b in boxes)))


def hit_rects(page, hit):
    """Boxes covering a hit, in stext units.

    One rect per run of characters on the same baseline: a hit inside one line
    is normally a single rect, but mutool's `line` can wrap around a column
    edge, and a rect spanning that gap would paint over the space between
    columns. Characters are merged while they stay on the same row and do not
    jump backwards.
    """
    line = page.lines[hit.line]
    if not line.chars:
        return [line.box]
    chars = line.chars[hit.start:hit.end]
    if not chars:
        return []
    rects = []
    cur = list(chars[0])
    for box in chars[1:]:
        same_row = abs(box[1] - cur[1]) <= (cur[3] - cur[1]) * 0.5
        forward = box[0] >= cur[0] - 0.5
        if same_row and forward:
            cur[0] = min(cur[0], box[0])
            cur[1] = min(cur[1], box[1])
            cur[2] = max(cur[2], box[2])
            cur[3] = max(cur[3], box[3])
        else:
            rects.append(tuple(cur))
            cur = list(box)
    rects.append(tuple(cur))
    return rects


def scale_rects(rects, page_width, target_width_px, pad=0.0, y_ratio=1.0):
    """stext units -> image pixels, as integer (x, y, w, h) tuples.

    `page_width` is the stext/geometry page width -- the two were measured
    equal on every fixture page, rotated ones included -- so one factor does
    the whole job across. Down it is times `y_ratio`, the page's
    Layout.y_ratio: at a display scale the page is drawn that much taller
    than its width's own scale (077 rows); 1.0 everywhere else. `pad` grows
    each rect in stext units, which is how a highlight gets a little air
    around the glyphs instead of clipping them.
    """
    if not page_width or page_width <= 0:
        return []
    scale = float(target_width_px) / float(page_width)
    down = scale * y_ratio
    out = []
    for x0, y0, x1, y1 in rects:
        x0, y0 = (x0 - pad) * scale, (y0 - pad) * down
        x1, y1 = (x1 + pad) * scale, (y1 + pad) * down
        x, y = int(round(x0)), int(round(y0))
        out.append((x, y, max(1, int(round(x1)) - x), max(1, int(round(y1)) - y)))
    return out


# ------------------------------------------------------------ Find All rows

# The numbers are pgfmanual's, whose 79,335 lines (mutool 1.23.10) have a
# median of 29 characters, a 90th percentile of 101 and a longest of 125: most
# lines fit whole, a short one says too little on its own, and 90 leaves a
# panel row room for its page label and its source link.
SNIPPET_WIDTH = 90      # characters of text, not counting a cut's "…"
#: ... and beside a link column, which takes 26 of the row (find-all 7).
SNIPPET_LINKED = 80
SNIPPET_BEFORE = 30     # at most this much of it before the match
SNIPPET_SHORT = 40      # a line shorter than this borrows its neighbours
SNIPPET_REACH = 2 * SNIPPET_WIDTH   # the first window either side
ELLIPSIS = "\u2026"


def snippet(page, hit, width=SNIPPET_WIDTH):
    """A match as one row of text: (text, start, end), where text[start:end]
    is the match as it reads, so an outline drawn over that span covers
    exactly the match.

    The text is the match's own line. A line under SNIPPET_SHORT characters
    borrows the row before it and the row after it, only from its own stext
    block -- a heading never borrows the paragraph under it -- joined by
    join_rows, so a word the typesetter hyphenated across the rows reads
    whole. The row after is not borrowed when joining would take away a
    hyphen the match itself covers: then the line keeps its hyphen, which is
    the page's text. Every run of whitespace becomes one space, so a row has
    no newline and no tab in it. A match edge that falls between a letter
    and its accent moves out to take both.

    The part before the match, the match and the part after it go through
    for_export separately. Exporting the joined text once and outlining the
    raw offsets would put the outline off by one character for every
    ligature spelled out or accent put back before the match. The cut comes
    after the export, so the limits count what the row shows: a row longer
    than `width` characters (SNIPPET_WIDTH, or SNIPPET_LINKED beside a link
    column) is cut to that, with at most
    SNIPPET_BEFORE of them before the match, each cut made at a space where
    one is in reach, and a "…" at a cut end. The match is never cut: a match
    longer than SNIPPET_WIDTH is the whole row, longer than the limit.
    """
    line = page.lines[hit.line].text
    first, last = hit.line, hit.line + 1
    if len(line) < SNIPPET_SHORT:
        block_start, block_end = _block_range(page, hit.line)
        first = max(block_start, first - 1)
        last = min(block_end, last + 1)
    text, offsets = join_rows(page.lines[first:last])
    start = offsets[hit.line - first] + hit.start
    end = start + (hit.end - hit.start)
    if last > hit.line + 1 and text[start:end] != line[hit.start:hit.end]:
        # The join dropped the hyphen the match ends on.
        last -= 1
        text, offsets = join_rows(page.lines[first:last])
    # An edge never parts a letter from its accent: the export would put the
    # two together, and a row reading "¨Uber" outlined as "Uber" shows
    # neither the page nor the match. The outline takes the pair.
    while start > 0 and _one_glyph(text, start - 1):
        start -= 1
    while end < len(text) and _one_glyph(text, end - 1):
        end += 1
    before = _side(text[:start], near_end=True).lstrip()
    match = for_export(_WHITESPACE.sub(" ", text[start:end]))
    after = _side(text[end:], near_end=False).rstrip()
    # A run of whitespace across the match's edge is one space, the match's.
    if match[:1] == " " and before[-1:] == " ":
        before = before[:-1]
    if match[-1:] == " " and after[:1] == " ":
        after = after[1:]

    head = tail = ""
    if len(before) + len(match) + len(after) > width:
        room = max(0, min(SNIPPET_BEFORE, width - len(match)))
        if len(before) > room:
            cut = len(before) - room
            kept = before[cut:]
            if before[cut - 1] != " ":
                space = kept.find(" ")      # start at the next word
                if space != -1:
                    kept = kept[space + 1:]
            before, head = kept, ELLIPSIS
        room = max(0, width - len(before) - len(match))
        if len(after) > room:
            kept = after[:room]
            if after[room] != " ":
                space = kept.rfind(" ")     # end with the last whole word
                if space != -1:
                    kept = kept[:space]
            after, tail = kept.rstrip(), ELLIPSIS
    start = len(head) + len(before)
    return head + before + match + after + tail, start, start + len(match)


def _side(text, near_end):
    """One side of a match as the row shows it: each whitespace run one
    space, through for_export -- of `text` only the part nearest the match,
    its end (`near_end`) or its start, while that part is enough.

    Only that much can show, and the export walks its text a character at
    a time: a line of thousands of characters with a match every few was
    exported whole for every match on it. So a window of SNIPPET_REACH
    characters is taken, and doubled while what it exports is too short
    for a row and it does not hold the whole side yet. Counting the window
    in exported characters, not in the characters it starts as, is the
    point: whitespace collapses, and NFC can make one letter of three
    (decomposed text with two marks a letter), so a window counted before
    the export could come out shorter than the row and with its cut inside
    a letter. The row reads one character past what it keeps, and the
    window's far end may part one letter from its marks, hence the two
    over SNIPPET_WIDTH.
    """
    window = SNIPPET_REACH
    while True:
        part = text[-window:] if near_end else text[:window]
        side = for_export(_WHITESPACE.sub(" ", part))
        if len(part) == len(text) or len(side) >= SNIPPET_WIDTH + 2:
            return side
        window *= 2


def _one_glyph(text, index):
    """Do text[index] and the character after it read as one letter?

    A combining mark belongs to the character before it, and a standalone
    accent to the letter after it when for_export composes the two.
    """
    following = text[index + 1:index + 2]
    if not following:
        return False
    if unicodedata.combining(following):
        return True
    return text[index] in _COMBINING and \
        len(for_export(text[index] + following)) == 1


# ---------------------------------------------------------------- navigation

# advance() outcomes.
HIT = "hit"             # (HIT, page, hit_index)
NEED = "need"           # (NEED, page) -- fetch this page's XML and come back
PENDING = "pending"     # (PENDING, indexed, total) -- index incomplete
NONE = "none"           # (NONE,) -- searched everything, nothing there

# The count (~/.claude-scratch/pdfpane/count/design.md rev 2): what the find
# line may say about every match of the search, never more than is true. The
# count is of the pages that could be read (his answer, 2026-11-30): a page
# whose text could not be read -- the index's, the XML's, or a page the failed
# index never reached -- holds nothing the walk can stop at, as for the walk.
#   found    -- matches on the pages known so far: a lower bound, always
#               true, because a page is counted from the same XML and the
#               same search_page the walk stops on;
#   total    -- found, once no page is still to come (every page known or
#               unreadable): the walk's whole cycle -- else None;
#   ordinal  -- the cursor's match in page order, 1-based, once no page
#               before the cursor's is still to come -- else None;
#   counting -- some page is still to come: the line's "so far";
#   partial  -- some page could not be read: a total is "on the pages that
#               could be read", with its note.
#: count_of's answer for a page whose text could not be read in this version.
UNREADABLE = "unreadable"
Tally = collections.namedtuple("Tally",
                               "found total ordinal counting partial")


class SearchSession:
    """Where the search cursor is, and which page to look at next.

    Pure and synchronous: it never fetches anything. `advance` returns NEED
    when it wants a page's exact hits, the caller fetches them off-thread and
    calls `record_page`, then calls `advance` again. That makes the whole
    navigation policy -- ordering, wrapping, exhaustion, incompleteness --
    testable without a viewer, a thread or a subprocess.

    PENDING is the outcome that matters most. The index is built in the
    background and takes seconds on a large document, so a search issued
    before it completes has no candidates yet. Answering NONE there would
    report "no matches" on a document full of them, and it is a lie the user
    cannot distinguish from the truth. NONE may only be returned once every
    page is indexed and every candidate is resolved.

    Pages are 0-based throughout.
    """

    def __init__(self, query, n_pages, start_page=0, flags=PLAIN):
        self.query = query
        self.flags = flags
        self.n_pages = max(0, int(n_pages))
        self.start_page = min(max(0, int(start_page)), max(0, self.n_pages - 1))
        self.indexed = set()        # pages whose index chunk has arrived
        self.candidates = set()     # pages the filter proposes
        self.resolved = {}          # page -> [Hit], empty meaning "looked, none"
        self.failed = set()         # pages whose text could not be read
        # page -> how many matches, for candidates read by the count only
        # (no rects, no Hit objects kept: a count of "e" over 1,321 pages is
        # millions of hits). A page in `resolved` is never in here: its
        # hits are the one source (record_page drops the count).
        self.counted = {}
        self.cursor = None          # (page, index into resolved[page])
        # The current match as it was when the document was reloaded (D1b):
        # (page, ordinal, that page's hits as read -- None if it was never
        # read). Set by forget(), consulted by the walk only while the
        # cursor is None, gone with the session.
        self.old_match = None
        # How many pages not indexed yet the last HIT passed on its way, so
        # the status line can say the answer came from beyond them. 0 after
        # any other outcome. Not `skipped`: that name is D-4's skipped views.
        self.unread_passed = 0

    # -- feeding it ------------------------------------------------------

    def add_index_chunk(self, pages, first_page):
        """Absorb one chunk of the JSON index.

        Only the chunk is scanned, never the whole accumulated index: the
        alternative rescans a growing haystack once per chunk, which is
        quadratic in the number of chunks and lands on the UI thread.
        """
        for offset in range(len(pages)):
            self.indexed.add(first_page + offset)
        for page in candidate_pages(pages, self.query, first_page,
                                    self.flags):
            self.candidates.add(page)

    def absorb(self, probes_by_page):
        """Feed a retained index: {page: (probe, ...)}.

        The index belongs to the document, not to a query, so the caller
        keeps it and hands it to each new session. Deriving candidates for a
        second query is a substring scan over strings already in memory --
        no subprocess, no parse -- which is the difference between a second
        search being instant and being impossible.

        Returns the pages it made candidates that were not candidates
        before: the Viewer asks for the bands of those on screen (an index
        chunk landing after the render of the page it proposes).
        """
        if self.flags.regex:
            proposed = probes_by_page
        else:
            needles = needle_forms(self.query)
            proposed = [page for page, probes in probes_by_page.items()
                        if any(needle in probe
                               for probe in probes for needle in needles)]
        self.indexed.update(probes_by_page)
        gained = set(proposed) - self.candidates
        self.candidates |= gained
        return gained

    def record_page(self, page, hits):
        """Exact hits for a page, from the authoritative XML.

        An empty list is a real answer, not a failure: the index is
        deliberately over-inclusive, so a proposed page with no hits is
        normal and must be remembered, or it is asked for again forever.
        """
        self.resolved[page] = list(hits)
        self.counted.pop(page, None)
        self.failed.discard(page)

    def record_count(self, page, n):
        """The count's answer for a candidate page: its number of matches,
        from the same XML read and search_page as record_page's hits. Kept
        only while the page has no hits recorded, which win. A page with
        none is recorded as read with none (record_page's []): the walk and
        a list then never read it again, as for any false candidate."""
        if page in self.resolved or page in self.failed:
            return
        if n:
            self.counted[page] = int(n)
        else:
            self.record_page(page, [])

    def mark_failed(self, page):
        """A page whose text could not be read. Never asked for again.

        The backend contract is that a page which fails once fails the same
        way every time, and the raster path already learned that lesson.
        """
        self.failed.add(page)
        self.resolved.pop(page, None)
        self.counted.pop(page, None)

    def forget(self):
        """Drop everything derived from the document, keeping the query and
        the current match as `old_match` (D1b R1): with a cursor, its page,
        its ordinal and a copy of that page's hits as read, so the walk
        after the reload goes on from it (advance, first_unread). With no
        cursor the old match held stays as it is: two reloads with no
        landing between keep the first one's."""
        if self.cursor is not None:
            page, ordinal = self.cursor
            old_hits = self.resolved.get(page)
            self.old_match = (page, ordinal,
                              list(old_hits) if old_hits is not None
                              else None)
        self.indexed.clear()
        self.candidates.clear()
        self.resolved.clear()
        self.counted.clear()
        self.failed.clear()
        self.cursor = None

    # -- asking it -------------------------------------------------------

    def index_complete(self):
        return len(self.indexed) >= self.n_pages

    def current(self):
        """The hit under the cursor, or None."""
        if self.cursor is None:
            return None
        page, i = self.cursor
        hits = self.resolved.get(page) or []
        if 0 <= i < len(hits):
            return hits[i]
        return None

    def _page_order(self, direction, first):
        """Every page once, from `first`, wrapping."""
        if self.n_pages <= 0:
            return []
        return [(first + direction * step) % self.n_pages
                for step in range(self.n_pages)]

    def advance(self, direction=1):
        """Move the cursor to the next hit, or say what is needed first.

        A hit beats an incomplete index: the walk passes pages not indexed
        yet and answers from an indexed page beyond them, counting them in
        `unread_passed`.

        With no cursor the walk starts from the old match after a
        reload (_walk_from_old_match), else from start_page."""
        self.unread_passed = 0
        if self.n_pages <= 0 or not squash(self.query):
            return (NONE,)

        # Another hit on the page already under the cursor?
        if self.cursor is not None:
            page, i = self.cursor
            if page in self.candidates and page not in self.failed \
                    and self.resolved.get(page) is None:
                # A cursor on a candidate page not read in this version --
                # a list row previewed after a same-bytes reload: its hits
                # first, or the walk left the rest of the page unseen
                # (D1b attack A5, triage 042).
                return (NEED, page)
            hits = self.resolved.get(page) or []
            nxt = i + direction
            if 0 <= nxt < len(hits):
                self.cursor = (page, nxt)
                return (HIT, page, nxt)
            start = (page + direction) % self.n_pages
            order = self._page_order(direction, start)
        elif self.old_match is not None:
            outcome, order = self._walk_from_old_match(direction)
            if outcome is not None:
                return outcome
        else:
            order = self._page_order(direction, self.start_page)

        waiting = False
        unread_passed = 0
        for page in order:
            if page in self.failed:
                continue
            if page not in self.candidates:
                # Not proposed *yet*. An unindexed page may still become a
                # candidate, so it cannot be dismissed -- only deferred.
                if page not in self.indexed:
                    waiting = True
                    unread_passed += 1
                continue
            hits = self.resolved.get(page)
            if hits is None:
                return (NEED, page)
            if not hits:
                continue                # over-inclusive candidate, looked, none
            i = 0 if direction > 0 else len(hits) - 1
            self.cursor = (page, i)
            self.unread_passed = unread_passed
            return (HIT, page, i)

        if waiting or not self.index_complete():
            return (PENDING, len(self.indexed), self.n_pages)
        return (NONE,)

    def _first_page_past_the_end(self, direction):
        """Where a walk starts when the old match's page is past the new
        end: the first page forward, the last page backward -- as Sublime
        clamps a selection to the end of a shorter buffer."""
        return 0 if direction > 0 else max(0, self.n_pages - 1)

    def _walk_from_old_match(self, direction):
        """The walk with no cursor after a reload (D1b R3), from the old
        match's page P: (outcome, None) when it answers at once, else
        (None, the page order to walk).

        - P past the new end: from the first page forward, the last page
          backward (_first_page_past_the_end).
        - P not a candidate now, failed, or not indexed yet: P as a start
          page -- a failed P is never asked for.
        - P a candidate: its hits read first (NEED), then compared with the
          old ones. SAME (equal, and the ordinal inside them): the cursor's
          own walk from (P, ordinal). CHANGED (anything else, unknown old
          hits included): P walked as an ordinary page, first -- forward
          its first match, backward its last -- so nothing on it is passed
          (A1); matches seen before the reload may show again.
        """
        page, ordinal, old_hits = self.old_match
        if page >= self.n_pages:
            return None, self._page_order(
                direction, self._first_page_past_the_end(direction))
        if page not in self.candidates or page in self.failed:
            return None, self._page_order(direction, page)
        hits = self.resolved.get(page)
        if hits is None:
            return (NEED, page), None
        if old_hits is not None and ordinal < len(old_hits) \
                and hits == old_hits:
            nxt = ordinal + direction
            if 0 <= nxt < len(hits):
                self.cursor = (page, nxt)
                return (HIT, page, nxt), None
            # P visited once more, last and ordinarily, as from a cursor.
            return None, self._page_order(
                direction, (page + direction) % self.n_pages)
        return None, self._page_order(direction, page)

    def first_unread(self, direction=1):
        """The first page not indexed yet in walk order -- from the cursor's
        next page; with no cursor from the old match's page after a reload
        (D1b R4; the first or last page when it is past the new end), else
        from start_page; wrapping -- or None when every page is. What a step
        left outstanding waits on, so the index can read it next."""
        if self.cursor is not None:
            first = (self.cursor[0] + direction) % max(1, self.n_pages)
        elif self.old_match is not None:
            first = self.old_match[0]
            if first >= self.n_pages:
                first = self._first_page_past_the_end(direction)
        else:
            first = self.start_page
        for page in self._page_order(direction, first):
            if page not in self.indexed:
                return page
        return None

    def unresolved_candidates(self, direction, first, limit):
        """The next few candidate pages with no answer yet, in walk order.

        Fetching these in one call is what keeps a long run of
        over-inclusive candidates from costing one subprocess each: a
        measured query proposed 204 pages of which 183 had no real hits,
        with 45 false ones in a row.
        """
        out = []
        for page in self._page_order(direction, first):
            if len(out) >= limit:
                break
            if (page in self.candidates and page not in self.failed
                    and page not in self.resolved):
                out.append(page)
        return out

    # -- the count --------------------------------------------------------

    def count_of(self, page, unreadable=(), index_open=True):
        """How many matches the walk stops at on `page`; UNREADABLE for a
        page whose text could not be read in this version -- the index's
        (`unreadable`), the XML's (`failed`), or not indexed while the index
        can index no more (`index_open` False: it failed); None while it is
        still to come -- not indexed yet, or a candidate not read yet. A page
        the index proposes nothing for is 0 -- the filter can widen, never
        miss (candidate_pages)."""
        if page in self.failed or page in unreadable:
            return UNREADABLE
        hits = self.resolved.get(page)
        if page not in self.indexed:
            # A page read before its index chunk landed (a list's preview
            # after a reload, a hand-made session) is known by its hits:
            # the filter cannot miss it once it is indexed.
            if hits is not None:
                return len(hits)
            return None if index_open else UNREADABLE
        if page not in self.candidates:
            return 0
        if hits is not None:
            return len(hits)
        return self.counted.get(page)

    def tally(self, unreadable=(), index_open=True):
        """The count as far as it goes (Tally above). `unreadable`: the
        pages the index could not read; `index_open`: the index may still
        index more pages (False once it failed). O(n_pages): one pass, made
        only when the line is said."""
        found = 0
        to_come_before = False          # a page before the cursor's to come
        to_come = False
        partial = False
        cursor_page = self.cursor[0] if self.cursor is not None else None
        before = 0
        for page in range(self.n_pages):
            if page == cursor_page:
                to_come_before = to_come
                before = found
            n = self.count_of(page, unreadable, index_open)
            if n is None:
                to_come = True
            elif n is UNREADABLE:
                partial = True
            else:
                found += n
        ordinal = None
        if cursor_page is not None and not to_come_before \
                and self.current() is not None:
            ordinal = before + self.cursor[1] + 1
        return Tally(found, None if to_come else found, ordinal, to_come,
                     partial)

    def count_batch(self, cost, budget, max_pages, busy=()):
        """The count's next read: candidate pages in page order that are
        indexed, readable as far as is known, and not counted, resolved or
        `busy` (queued or in flight elsewhere), up to `budget` of
        `cost(page)` (its XML's estimated size) and `max_pages` -- at least
        one page. [] when there is nothing to count."""
        out, spent = [], 0
        for page in range(self.n_pages):
            if page not in self.candidates or page in self.failed \
                    or page in self.resolved or page in self.counted \
                    or page in busy:
                continue
            price = cost(page)
            if out and (spent + price > budget or len(out) >= max_pages):
                break
            out.append(page)
            spent += price
        return out

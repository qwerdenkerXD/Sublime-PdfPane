"""Find All's parts that need no editor: what a list has read, how far it
may show rows, and what its status says.

The design is `find-all/design.md` (v3.7): identity is 0.1, the status 0.3,
subscriptions 0.4, the frontier and the cap 6.2-6.4. The Viewer's list
driver (core/viewer.py) runs these against its search session and its
text worker; core/matches.py draws what they return. Nothing here reads a
file or a view, so tests/test_listing.py runs every rule headless.

  * **Row** -- one match as a list keeps it: its page, its ordinal on the
    page, its rectangles in stext units with the page's stext width, and
    its snippet (pdftext.snippet) with the match's span in it. The list
    keeps its own copy, so a row previews and follows whatever the search
    is now (0.2).
  * **Identity** -- what a list read: the PDF's buffer (the same PDF),
    its path (a label only) and claim,
    the build's time, the Viewer and its doc_gen, the session's search_gen,
    the query and its flags. One immutable value in one slot on the list
    (`Holder`), which every reader reads and only `Holder.move_identity`
    replaces. Three tests use it: rows_valid, live and same_list (0.1).
  * **Subscription** -- one list's progress: its frontier (the first page
    not listed), its count, and how it ended or stopped. It has no identity
    of its own: it reads its sink's.
  * **advance** -- rows from the frontier up to the first page not
    settled; **needed** -- the pages the list's XML queue reads next.
  * **status** -- the header's state and the full status line, one function
    of the subscription and the Viewer's facts, so every edge says the same
    thing (0.3).
"""

import collections

#: The most rows a list reads before it stops: at the end of the page
#: where the rows reach it, so the line can give the real count (6.3).
CAP = 10000

Row = collections.namedtuple(
    "Row", "page ordinal width_pt rects text start end")
Row.__doc__ = """One match as a list keeps it. `start` and `end` are Python
code-point offsets into `text`: core/matches.py turns them into the
outline's region, which is right because Sublime's points count a
character outside the BMP (U+1D400's math letters) as one, as Python does
(measured on the dev rig 2026-12-11; docs/VERIFY.md's Answered) -- the one
place this data depends on it."""

Identity = collections.namedtuple(
    "Identity", "buffer path claim built viewer doc_gen search_gen query "
    "flags")
Identity.__doc__ = """What a list read (0.1), one immutable value.
`buffer` the PDF's buffer id, which is "the same PDF"; `path` for labels
only; `claim` the (mtime_ns, size) the rows describe; `built` the build's
time in ns, which the links' `(build of ...)` says, None with no claim;
`viewer` the Viewer object itself (a Viewer handed over to a clone is a new
object whose doc_gen starts again, so only the object tells); its
`doc_gen`; the session's `search_gen`; `query` and `flags`."""


class Holder:
    """The one slot a list's identity lives in (0.1): `identity`, set only
    by `_set_identity`, at creation and through `move_identity`. Everything
    else reads it, the list's subscription included."""

    identity = None

    def _set_identity(self, value):
        """The one assignment (0.1, ID-10): creation and every move."""
        self.identity = value

    def _mirror(self, value):
        """Where a form that keeps a copy of the identity outside memory
        writes it -- the results tab's view setting (3b). Before the slot,
        so a raise here leaves the old value in both (I10). The panel
        keeps none."""

    def move_identity(self, **changes):
        """The one way a list's identity moves (0.1's nine movers): the
        new value built, the mirror written, then the slot assigned, which
        cannot raise (I10)."""
        value = self.identity._replace(**changes)
        self._mirror(value)
        self._set_identity(value)

# How a list ended, for good (final) ...
DONE = "done"
CAPPED = "capped"
# ... and why one stopped that a Find All of the same list continues.
SEARCH_CHANGED = "the search changed"
SEARCH_CLEARED = "the search was cleared"
REPLACED = "another list took its place"
MOVED = "the PDF moved to its other view"
RELOADED = "PdfPane was reloaded"
#: A list that reached a page the failed index could not read (review 2,
#: F5): not reading any more, and a reload of the file goes on with it.
INDEX_FAILED = "the index failed"
# Why a list's rows no longer describe an open PDF (0.1's rows valid).
CHANGED = "changed"
CLOSED = "closed"
# The Split View clone it was handed to could not open it -- a load error,
# a locked file -- or found it missing, its tab still open (E10K: never
# "closed" while a tab of it is open).
UNOPENED = "unopened"
MISSING = "missing"
#: The tool map's R-REOPEN closed the PDF's tab and opened it again with
#: the tool now set for its place: its lists are told so, never "closed"
#: (the PDF is open) and never "moved" (no view took them over).
REOPENED = "reopened"
#: Every cause gone_status takes.
GONE = (CHANGED, CLOSED, UNOPENED, MISSING, REOPENED)

# The header's state words (0.3).
READING = "reading"
WAITING = "waiting"
STOPPED = "stopped"
#: ... and while the list waits on the text index (6.2, v3.10 B1).
INDEX_WAIT = "waiting for the index"


def rows_valid(identity, claim):
    """The PDF's Viewer holds the claim the list read: its rows still
    describe the file on screen."""
    return claim is not None and identity.claim == claim


def live(identity, viewer, claim):
    """Rows valid, and the Viewer, its doc_gen and its search_gen the ones
    the list read: only then does a preview set the search's cursor (0.2).
    `viewer` is the Viewer asked, None when there is none."""
    return (viewer is not None and identity.viewer is viewer
            and viewer.search is not None
            and identity.doc_gen == viewer.doc_gen
            and identity.search_gen == viewer.search_gen
            and rows_valid(identity, claim))


def same_list(identity, buffer, claim, query, flags):
    """Find All's reuse: rows valid, the same buffer -- the same PDF, which
    a rename, a Save As, a case adopt, a hand-over and a plugin reload all
    keep, and a path does not (v3.7, ID-3) -- query and flags."""
    return (rows_valid(identity, claim) and identity.buffer == buffer
            and identity.query == query and identity.flags == flags)


class Subscription:
    """One list's progress through the session it reads. Mutable, and
    touched on the UI thread only. Its identity is its sink's (0.1)."""

    __slots__ = ("token", "sink", "frontier", "count", "pages", "final",
                 "stopped", "said")

    def __init__(self, token, sink, frontier=0, count=0, pages=0):
        self.token = token
        self.sink = sink
        self.frontier = frontier    # the first page not listed, 0-based
        self.count = count          # rows listed
        self.pages = pages          # pages with at least one row
        self.final = None           # DONE or CAPPED
        self.stopped = None         # a cause above, for a stop that is not
        self.said = None            # the last Status given to the sink

    @property
    def identity(self):
        """The list's one slot: no copy here (0.1, review 5)."""
        return self.sink.identity

    @property
    def reading(self):
        return self.final is None and self.stopped is None


def settled(session, page, store):
    """Is `page` settled for a list (6.2): indexed, and not a candidate,
    failed, or read with its rows in `store` (a page read without them --
    by a walk, before any list -- is read again for the list)."""
    if page not in session.indexed:
        return False
    if page in session.failed or page not in session.candidates:
        return True
    hits = session.resolved.get(page)
    if hits is None:
        return False
    return not hits or page in store


def advance(sub, session, store, cap=None):
    """The rows from `sub`'s frontier up to the first page not settled, in
    page order, and the subscription moved past them. `store` holds, per
    page read for a list, (width_pt, rects per hit, snippet per hit).

    A page is never half listed: the cap stops at the end of the page whose
    rows reach it (6.3). The frontier reaching the last page is DONE."""
    cap = CAP if cap is None else cap
    rows = []
    page = sub.frontier
    while sub.reading and page < session.n_pages \
            and settled(session, page, store):
        hits = None
        if page in session.candidates and page not in session.failed:
            hits = session.resolved.get(page)
        if hits:
            width_pt, rects, snippets = store[page]
            for ordinal, _hit in enumerate(hits):
                text, start, end = snippets[ordinal]
                rows.append(Row(page, ordinal, width_pt,
                                tuple(tuple(r) for r in rects[ordinal]),
                                text, start, end))
            sub.count += len(hits)
            sub.pages += 1
        page += 1
        sub.frontier = page
        if sub.count >= cap:
            sub.final = CAPPED
    if sub.reading and sub.frontier >= session.n_pages:
        sub.final = DONE
    return rows


def needed(session, frontier, store, limit):
    """The next pages a list's XML queue reads, in page order: candidates
    from `frontier` on with no answer yet, or answered with matches but
    without their rows. Up to the first page not indexed, which the
    frontier cannot pass anyway."""
    out = []
    for page in range(frontier, session.n_pages):
        if len(out) >= limit or page not in session.indexed:
            break
        if page not in session.candidates or page in session.failed:
            continue
        hits = session.resolved.get(page)
        if hits is None or (hits and page not in store):
            out.append(page)
    return out


def unreadable_note(pages):
    """What a search admits to about pages whose text could not be read,
    `pages` 0-based. Bounded, because it shares one line with the answer:
    one page is named, up to three are listed, beyond that only the count.
    "" for none."""
    pages = sorted(page + 1 for page in pages)
    if not pages:
        return ""
    if len(pages) == 1:
        return "  (page %d's text could not be read)" % pages[0]
    if len(pages) <= 3:
        listed = [str(page) for page in pages]
        return ("  (the text of pages %s and %s could not be read)"
                % (", ".join(listed[:-1]), listed[-1]))
    return "  (the text of %d pages could not be read)" % len(pages)


def _count(n, one, many):
    return "{:,} {}".format(n, one if n == 1 else many)


#: The find line's count, in ONE place (count design rev 2, section 2): the
#: wording is his to choose, and either form drops in here. "long" keeps the
#: page's own "3 of 7"; "short" gives the page alone, which every view of the
#: buffer shows (the line is said on all of them).
COUNT_FORM = "short"
_COUNT_FORMS = {
    # K known: (the total's words, the page's words)
    "long": ("match {k} of {m}", "; page {p}, {i} of {n} on that page"),
    "short": ("match {k} of {m}", " (page {p})"),
}
#: The band cap's note for each form: "them" needs the page's own count
#: before it.
_CAP_NOTES = {
    "long": "  (at most {cap} of them marked)",
    "short": "  (at most {cap} of that page's {n} marked)",
}


def _n(value):
    return "{:,}".format(value)


def count_words(tally, page, ordinal, on_page, form=None):
    """The find line's current match with the count (count design rev 2,
    section 2): `tally` a pdftext.Tally, `page` and `ordinal` 0-based,
    `on_page` the matches on that page. With COUNT_FORM "short":

      match 412 of 2,880 (page 900)
      match 412 of at least 1,960 so far (page 900)
      match 90 of 91 on the pages that could be read (page 70)
      page 900, match 3 of 7 on that page; at least 1,204 in all so far

    "so far" while a page is still to come; "on the pages that could be
    read" on a total some page's text is missing from (the caller adds the
    note naming them). Every number is true when said and stays true for
    the version: a lower bound only grows, a total is final."""
    total_words, page_words = _COUNT_FORMS[form or COUNT_FORM]
    here = page_words.format(p=page + 1, i=ordinal + 1, n=on_page)
    if tally.ordinal is not None:
        if tally.total is not None:
            m = _n(tally.total) + (" on the pages that could be read"
                                   if tally.partial else "")
        else:
            m = "at least %s so far" % _n(tally.found)
        return total_words.format(k=_n(tally.ordinal), m=m) + here
    tail = ("%s in all so far" % _n(tally.found) if tally.total is None
            else "%s in all on the pages that could be read" % _n(tally.total)
            if tally.partial else "%s in all" % _n(tally.total))
    if tally.total is None:
        tail = "at least " + tail
    return "page %d, match %d of %d on that page; %s" % (
        page + 1, ordinal + 1, on_page, tail)


def unindexed_note(unindexed):
    """A readable total's note for the pages a failed index never read
    (pdftext.count_of's UNREADABLE for them): "" for none."""
    if not unindexed:
        return ""
    return "  (%s not indexed: the text index failed)" % (
        "1 page was" if unindexed == 1 else "%s pages were" % _n(unindexed))


def cap_note(cap, on_page, form=None):
    """The band cap's note after the count's words (viewer MAX_HIT_BANDS)."""
    return _CAP_NOTES[form or COUNT_FORM].format(cap=cap, n=_n(on_page))


def _listed(sub, n_pages):
    """`listed pages 1–339 of 1321, 2,880 matches`."""
    if sub.frontier <= 0:
        return "no page of %s listed yet" % "{:,}".format(n_pages)
    return "listed pages 1–%s of %s, %s" % (
        "{:,}".format(sub.frontier), "{:,}".format(n_pages),
        _count(sub.count, "match", "matches"))


def _base(path):
    return path.replace("\\", "/").rsplit("/", 1)[-1] if path else ""


Facts = collections.namedtuple(
    "Facts", "path n_pages reads index index_error has_text unreadable "
    "index_failed_at indexed reading_now")
Facts.__new__.__defaults__ = (None, 0, frozenset())
Facts.__doc__ = """What the Viewer knows when a status is said:
`reads` its reading_state() (None, "changed", "writing", "reloading",
"gone" or "paused"), `index` its index_state, `index_error` why the index
failed, `has_text` whether any page has text, `unreadable` the 0-based
pages whose text could not be read (the index's and the XML's),
`index_failed_at` the 0-based (first, last) pages of the chunk the index
failed on, when it did; `indexed` how many pages the session has indexed
(len(session.indexed), never chunks x 64, which ends past n_pages), and
`reading_now` the 0-based pages whose XML is being read now: queued in
_xml_want, _xml_urgent or _xml_solo, or in flight (6.2, v3.12 C76)."""

Status = collections.namedtuple(
    "Status", "state header line valid frontier count pages")
Status.__doc__ = """What a list says: `state` one of READING, WAITING,
STOPPED, DONE, CAPPED, or a cause of GONE; `header` the phantom after the
header's text; `line` the full status line under the last row; `valid`
whether the rows still describe an open PDF."""


def status(sub, session, facts):
    """The one function every edge says a list's status with (0.3).

    `session` is the search session the subscription reads, or None when
    the Viewer has none (a list carried to an heir). The note on pages
    that could not be read goes on every line whose listed range holds
    one (6.4)."""
    n_pages = facts.n_pages
    query = sub.identity.query
    listed_note = unreadable_note(p for p in facts.unreadable
                                  if p < sub.frontier)

    def made(state, header, line, valid=True):
        return Status(state, header, line, valid, sub.frontier, sub.count,
                      sub.pages)

    if sub.final == DONE:
        if sub.count == 0:
            if facts.index == "complete" and not facts.has_text \
                    and not facts.unreadable:
                return made(DONE, "no text layer",
                            "no text layer (probably scanned), so it cannot "
                            "be searched")
            return made(DONE, "no match",
                        'no match for "%s" in this document%s'
                        % (query, listed_note))
        summary = "%s on %s" % (_count(sub.count, "match", "matches"),
                                _count(sub.pages, "page", "pages"))
        return made(DONE, summary, summary + listed_note)
    if sub.final == CAPPED:
        return made(CAPPED, STOPPED,
                    "stopped after page %s of %s at %s (the limit is %s) -- "
                    "a longer query narrows it%s"
                    % ("{:,}".format(sub.frontier), "{:,}".format(n_pages),
                       _count(sub.count, "match", "matches"),
                       "{:,}".format(CAP), listed_note))
    at = sub.frontier + 1
    # "listed pages 1–339 of 1,321, 2,880 matches so far"; before any page,
    # "no page of 1,321 listed yet" stands alone (review 2, F4).
    so_far = " so far" if sub.frontier > 0 else ""
    if sub.stopped == INDEX_FAILED:
        return made(STOPPED, STOPPED, "stopped at page %d: %s -- %s%s"
                    % (at, _index_failure(facts), _listed(sub, n_pages),
                       listed_note))
    if sub.stopped is not None:
        return made(STOPPED, STOPPED,
                    'stopped at page %d: %s -- %s%s -- search "%s" and Find '
                    "All again to finish it"
                    % (at, sub.stopped, _listed(sub, n_pages), listed_note,
                       query))
    name = _base(facts.path)
    reads = facts.reads
    if reads == "changed":
        return made(STOPPED, STOPPED,
                    "%s changed on disk -- listing stopped at page %d of %d; "
                    "PdfPane: Reload reads it again%s"
                    % (name, at, n_pages, listed_note))
    if reads is not None:
        why = {"writing": "%s on disk does not end with %%%%EOF",
               "unread": "%s changed on disk and could not be read just now",
               "reloading": "%s is being read again",
               "gone": "%s is no longer on disk",
               "paused": "%s is changing on disk"}.get(reads, "%s is busy")
        return made(WAITING, WAITING,
                    "%s -- listing waits at page %d of %d%s"
                    % (why % name, at, n_pages, listed_note))
    if session is None:
        return made(STOPPED, STOPPED,
                    'stopped at page %d -- %s%s -- search "%s" and Find All '
                    "again to finish it"
                    % (at, _listed(sub, n_pages), listed_note, query))
    if facts.index == "failed":
        if sub.frontier not in session.indexed:
            return made(STOPPED, STOPPED, "stopped at page %d: %s -- %s%s"
                        % (at, _index_failure(facts), _listed(sub, n_pages),
                           listed_note))
        # The list is behind the index, so it still lists the pages up to
        # the first one the index could not read, and says where it stops.
        gap = next((page for page in range(sub.frontier, n_pages)
                    if page not in session.indexed), None)
        if gap is not None:
            return made(READING, READING,
                        "reading -- %s%s%s; %s, so the list stops at page %d"
                        % (_listed(sub, n_pages), so_far, listed_note,
                           _index_failure(facts), gap + 1))
    if facts.index == "building" and sub.frontier < n_pages \
            and sub.frontier not in facts.reading_now:
        # The list waits on the index (6.2, B1; C76): its frontier is
        # unindexed or its XML queued below the index chunks. The count is
        # part of the line, so each chunk's re-say writes a new one and the
        # line moves; any reading list says it, a second one on the Viewer
        # too, whose frontier XML is never queued.
        return made(READING, INDEX_WAIT,
                    "reading -- waiting for the text index: %s of %s pages "
                    "indexed; %s%s%s"
                    % ("{:,}".format(facts.indexed),
                       "{:,}".format(n_pages), _listed(sub, n_pages), so_far,
                       listed_note))
    return made(READING, READING,
                "reading -- %s%s%s"
                % (_listed(sub, n_pages), so_far, listed_note))


def _index_failure(facts):
    """Why a failed index stops a list: the chunk it could not read, when
    the Viewer knows it -- the page a list stops at can lie far before it,
    and is not itself broken (review 2, F4)."""
    why = facts.index_error or "no data"
    if facts.index_failed_at is None:
        return "the text could not be indexed (%s)" % why
    first, last = facts.index_failed_at
    return ("the index stopped at pages %d–%d, whose text could not be read "
            "(%s)" % (first + 1, last + 1, why))


def gone_status(sub, cause):
    """A list whose rows no longer describe an open PDF: the PDF `CHANGED`
    (a reload or hand-over bringing another claim), was `CLOSED`, or its
    clone's load left it `UNOPENED` or `MISSING` (E10K).
    core/matches.py re-lists a panel and freezes a tab on it (Q2)."""
    if cause == CHANGED:
        line = "the PDF changed -- its rows describe the version read before"
    elif cause == REOPENED:
        line = ("the PDF was reopened with another tool -- Find All again "
                "to list it")
    else:
        line = "the PDF %s -- its rows describe the version it showed" % {
            CLOSED: "was closed", UNOPENED: "could not be opened",
            MISSING: "went missing"}[cause]
    return Status(cause, STOPPED, line, False, sub.frontier, sub.count,
                  sub.pages)


def follow_line(query, page, now):
    """A follow on a list that is not live (0.2): the list's own line.
    `page` 0-based; `now` the query the find panel searches, or None when
    the search was cleared."""
    tail = ("the search was cleared" if now is None else
            'the find panel now searches "%s"' % now)
    return 'PdfPane: "%s" (the list) -- page %d; %s' % (query, page + 1, tail)

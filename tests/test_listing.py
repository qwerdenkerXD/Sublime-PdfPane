"""Tests for listing.py: Find All's frontier, identity and status lines.

Each rule against a real pdftext.SearchSession fed by hand, so the order in
which the index and the XML arrive is the test's to choose: out of order,
with gaps, failed, capped. The Viewer's half -- the queue, the worker, the
edges -- is tools/harness/listing_probe.py's.
"""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "core"))

import listing
import pdftext
from listing import Holder, Identity, Subscription


def hit(page, ordinal):
    return pdftext.Hit(page, 0, ordinal * 4, ordinal * 4 + 3)


class Doc:
    """A session over `n` pages whose index proposes `candidates`, read in
    the order a test chooses, with a store of rows as _deliver_hits keeps
    them."""

    def __init__(self, n, candidates, query="anchor"):
        self.session = pdftext.SearchSession(query, n)
        self.candidates = set(candidates)
        self.store = {}

    def index(self, *pages):
        for page in pages:
            self.session.indexed.add(page)
            if page in self.candidates:
                self.session.candidates.add(page)

    def index_all(self):
        self.index(*range(self.session.n_pages))

    def read(self, page, n_hits, with_rows=True):
        hits = [hit(page, k) for k in range(n_hits)]
        self.session.record_page(page, hits)
        if with_rows and hits:
            self.store[page] = (600.0, [[(k, 0, k + 1, 1)] for k in
                                        range(n_hits)],
                                [("row %d.%d" % (page, k), 0, 3)
                                 for k in range(n_hits)])


def sub_for(query="anchor", frontier=0, count=0, pages=0):
    sink = Holder()
    sink._set_identity(Identity(7, "/tmp/a doc.pdf", (1, 2), 1, None, 0, 1,
                                query, pdftext.PLAIN))
    return Subscription("panel 1", sink, frontier, count, pages)


def facts(n, reads=None, index="complete", error=None, has_text=True,
          unreadable=(), indexed=0, reading_now=()):
    return listing.Facts("/tmp/a doc.pdf", n, reads, index, error, has_text,
                         set(unreadable), None, indexed,
                         frozenset(reading_now))


class TestTheFrontier(unittest.TestCase):
    """L5: rows only up to the first page not settled, in page order;
    "so far" counts the rows shown; the end equals a cold full read."""

    def test_an_out_of_order_chunk_shows_no_row_past_the_frontier(self):
        doc = Doc(30, {2, 12, 25})
        sub = sub_for()
        doc.index(*range(10, 20))           # the screen's chunk first
        doc.read(12, 2)
        self.assertEqual(listing.advance(sub, doc.session, doc.store), [])
        self.assertEqual(sub.frontier, 0)
        doc.index(*range(0, 10))
        self.assertEqual(listing.advance(sub, doc.session, doc.store), [])
        self.assertEqual(sub.frontier, 2, "page 3 is a candidate not read")
        doc.read(2, 1)
        rows = listing.advance(sub, doc.session, doc.store)
        self.assertEqual([(r.page, r.ordinal) for r in rows],
                         [(2, 0), (12, 0), (12, 1)])
        self.assertEqual(sub.frontier, 20, "page 21 is not indexed")
        self.assertEqual((sub.count, sub.pages), (3, 2))
        self.assertIsNone(sub.final)

    def test_the_end_equals_a_cold_full_read(self):
        candidates = {0, 3, 4, 9, 17, 29}
        hits = {0: 1, 3: 0, 4: 3, 9: 2, 17: 1, 29: 4}

        def full():
            doc = Doc(30, candidates)
            doc.index_all()
            for page, n in hits.items():
                doc.read(page, n)
            sub = sub_for()
            return listing.advance(sub, doc.session, doc.store), sub

        cold, cold_sub = full()
        doc = Doc(30, candidates)
        sub = sub_for()
        got = []
        for chunk in (range(20, 30), range(0, 10), range(10, 20)):
            doc.index(*chunk)
            got += listing.advance(sub, doc.session, doc.store)
            for page in sorted(hits, reverse=True):
                if page in doc.session.indexed and \
                        page not in doc.session.resolved:
                    doc.read(page, hits[page])
                    got += listing.advance(sub, doc.session, doc.store)
        self.assertEqual(got, cold)
        self.assertEqual(sub.final, listing.DONE)
        self.assertEqual((sub.count, sub.pages),
                         (cold_sub.count, cold_sub.pages))
        self.assertEqual([r.page for r in got], sorted(r.page for r in got))

    def test_a_page_read_without_its_rows_is_read_again(self):
        """A walk read the page before any list: its hits are known and
        its snippets are not, so the frontier waits and needed() asks."""
        doc = Doc(5, {1})
        doc.index_all()
        doc.read(1, 2, with_rows=False)
        sub = sub_for()
        self.assertEqual(listing.advance(sub, doc.session, doc.store), [])
        self.assertEqual(sub.frontier, 1)
        self.assertEqual(listing.needed(doc.session, 1, doc.store, 8), [1])
        doc.read(1, 2)
        self.assertEqual(len(listing.advance(sub, doc.session, doc.store)),
                         2)

    def test_a_failed_page_and_an_unproposed_page_are_settled(self):
        doc = Doc(4, {1, 2})
        doc.index_all()
        doc.session.mark_failed(1)
        doc.read(2, 1)
        sub = sub_for()
        rows = listing.advance(sub, doc.session, doc.store)
        self.assertEqual([r.page for r in rows], [2])
        self.assertEqual(sub.final, listing.DONE)

    def test_needed_stops_at_the_first_page_not_indexed(self):
        doc = Doc(30, {1, 5, 15, 25})
        doc.index(*range(0, 10))
        doc.index(*range(20, 30))
        self.assertEqual(listing.needed(doc.session, 0, doc.store, 8), [1, 5])
        self.assertEqual(listing.needed(doc.session, 0, doc.store, 1), [1])

    def test_a_row_carries_its_own_data(self):
        doc = Doc(3, {1})
        doc.index_all()
        doc.read(1, 2)
        rows = listing.advance(sub_for(), doc.session, doc.store)
        self.assertEqual(rows[1], listing.Row(1, 1, 600.0, ((1, 0, 2, 1),),
                                              "row 1.1", 0, 3))


class TestTheCap(unittest.TestCase):
    """L10: the cap stops at the end of the page whose rows reach it; the
    line gives the real count; it is final."""

    def test_the_page_that_reaches_the_cap_is_listed_whole(self):
        doc = Doc(10, set(range(10)))
        doc.index_all()
        for page in range(10):
            doc.read(page, 4)
        sub = sub_for()
        rows = listing.advance(sub, doc.session, doc.store, cap=10)
        self.assertEqual(len(rows), 12, "pages 1-3 whole")
        self.assertEqual((sub.final, sub.frontier, sub.count),
                         (listing.CAPPED, 3, 12))
        self.assertEqual(listing.advance(sub, doc.session, doc.store,
                                         cap=10), [])
        line = listing.status(sub, doc.session, facts(10)).line
        self.assertIn("stopped after page 3 of 10 at 12 matches", line)
        self.assertIn("(the limit is 10,000)", line)

    def test_the_real_cap(self):
        self.assertEqual(listing.CAP, 10000)


class TestIdentity(unittest.TestCase):
    """0.1's three tests."""

    class Viewer:
        def __init__(self):
            self.search, self.doc_gen, self.search_gen = object(), 4, 7

    def identity(self, viewer, **kw):
        fields = dict(buffer=7, path="/p/a.pdf", claim=(10, 20), built=10,
                      viewer=viewer, doc_gen=4, search_gen=7, query="anchor",
                      flags=pdftext.PLAIN)
        fields.update(kw)
        return Identity(**fields)

    def test_rows_valid_is_the_claim(self):
        self.assertTrue(listing.rows_valid(self.identity(None), (10, 20)))
        self.assertFalse(listing.rows_valid(self.identity(None), (10, 21)))
        self.assertFalse(listing.rows_valid(self.identity(None), None))

    def test_live_needs_the_object_both_stamps_and_the_claim(self):
        viewer = self.Viewer()
        ident = self.identity(viewer)
        self.assertTrue(listing.live(ident, viewer, (10, 20)))
        self.assertFalse(listing.live(ident, self.Viewer(), (10, 20)),
                         "an heir is a new object")
        for change in (dict(doc_gen=5), dict(search_gen=8)):
            self.assertFalse(listing.live(self.identity(viewer, **change),
                                          viewer, (10, 20)), change)
        self.assertFalse(listing.live(ident, viewer, (11, 20)))
        viewer.search = None
        self.assertFalse(listing.live(ident, viewer, (10, 20)))

    def test_the_same_list(self):
        """Rows valid, the same buffer, query and flags; the path is a
        label (v3.7, ID-3): another spelling of it is the same list."""
        ident = self.identity(None)
        self.assertTrue(listing.same_list(ident, 7, (10, 20),
                                          "anchor", pdftext.PLAIN))
        self.assertTrue(listing.same_list(
            ident._replace(path="/P/A.pdf"), 7, (10, 20), "anchor",
            pdftext.PLAIN))
        regex = pdftext.Flags(regex=True)
        for args in ((8, (10, 20), "anchor", pdftext.PLAIN),
                     (7, (1, 2), "anchor", pdftext.PLAIN),
                     (7, (10, 20), "anchors", pdftext.PLAIN),
                     (7, (10, 20), "anchor", regex)):
            self.assertFalse(listing.same_list(ident, *args), args)


class TestOneSlot(unittest.TestCase):
    """0.1 (v3.6, v3.7): a list's identity in one slot, which its
    subscription reads, moved only by move_identity: the new value built,
    the mirror written first, then the slot (I2, I10)."""

    def holder(self, mirror=None):
        holder = Holder()
        holder._set_identity(Identity(7, "/p/a.pdf", (10, 20), 10, None, 4,
                                      7, "anchor", pdftext.PLAIN))
        if mirror is not None:
            holder._mirror = mirror
        return holder

    def test_the_subscription_reads_its_sink(self):
        holder = self.holder()
        sub = Subscription("panel 1", holder)
        holder.move_identity(claim=(11, 20))
        self.assertIs(sub.identity, holder.identity)
        self.assertNotIn("identity", Subscription.__slots__)

    def test_a_move_writes_the_mirror_first_then_the_slot(self):
        seen = []
        holder = self.holder()
        holder._mirror = lambda value: seen.append(
            (value.claim, holder.identity.claim))
        holder.move_identity(claim=(11, 20))
        self.assertEqual(seen, [((11, 20), (10, 20))],
                         "the mirror is written while the slot still holds "
                         "the old value")
        self.assertEqual(holder.identity.claim, (11, 20))

    def test_a_move_that_raises_leaves_the_old_value(self):
        def broken(value):
            raise OSError("the mirror could not be written")
        holder = self.holder(broken)
        before = holder.identity
        with self.assertRaises(OSError):
            holder.move_identity(claim=(11, 20))
        self.assertIs(holder.identity, before)
        holder = self.holder()
        before = holder.identity
        with self.assertRaises((TypeError, ValueError)):
            holder.move_identity(no_such_field=1)
        self.assertIs(holder.identity, before)

    def test_a_move_keeps_every_field_it_does_not_name(self):
        holder = self.holder()
        before = holder.identity
        holder.move_identity(viewer=object(), doc_gen=9, search_gen=None)
        for field in ("buffer", "path", "claim", "built", "query", "flags"):
            self.assertEqual(getattr(holder.identity, field),
                             getattr(before, field), field)


class TestTheStatus(unittest.TestCase):
    """0.3: one function of the list and the Viewer's facts."""

    def done(self, n, counts, unreadable=(), has_text=True, query="anchor"):
        doc = Doc(n, set(counts), query)
        doc.index_all()
        for page, k in counts.items():
            doc.read(page, k)
        sub = sub_for(query)
        listing.advance(sub, doc.session, doc.store)
        return listing.status(sub, doc.session,
                              facts(n, unreadable=unreadable,
                                    has_text=has_text))

    def test_reading_says_so_far(self):
        doc = Doc(1321, {5})
        doc.index(*range(0, 339))
        doc.read(5, 2)
        sub = sub_for()
        listing.advance(sub, doc.session, doc.store)
        status = listing.status(sub, doc.session, facts(
            1321, index="building", indexed=len(doc.session.indexed)))
        self.assertEqual(status.state, listing.READING)
        self.assertEqual(status.header, listing.INDEX_WAIT)
        self.assertEqual(status.line, "reading -- waiting for the text "
                         "index: 339 of 1,321 pages indexed; listed pages "
                         "1–339 of 1,321, 2 matches so far")
        doc.index(339)
        # Its XML being read now: the list waits on that, not the index.
        status = listing.status(sub, doc.session, facts(
            1321, index="building", indexed=340, reading_now={339}))
        self.assertEqual(status.header, listing.READING)
        self.assertEqual(status.line, "reading -- listed pages 1–339 of "
                         "1,321, 2 matches so far")

    def test_the_index_wait_moves_and_ends(self):
        """P1 (v3.12): the waiting line carries the index count, so each
        chunk's re-say is a new line; never above n_pages; once the index
        is complete the line is the ordinary one."""
        doc = Doc(1321, {5})
        sub = sub_for()
        lines = [listing.status(sub, doc.session, facts(
            1321, index="building", indexed=n)).line
            for n in (64, 640, 1320)]
        self.assertEqual(len(set(lines)), 3)
        self.assertIn("640 of 1,321 pages indexed", lines[1])
        done = listing.status(sub, doc.session, facts(1321, indexed=1321))
        self.assertEqual(done.line, "reading -- no page of 1,321 listed yet")

    def test_nothing_listed_yet(self):
        doc = Doc(10, {0})
        sub = sub_for()
        status = listing.status(sub, doc.session, facts(10, index="building"))
        # Review 2, F4: not "no page listed yet, of 10 so far".
        self.assertEqual(status.line, "reading -- waiting for the text "
                         "index: 0 of 10 pages indexed; no page of 10 listed "
                         "yet")
        self.assertNotIn("1–0", status.line)

    def test_done(self):
        status = self.done(9, {0: 1, 4: 3})
        self.assertEqual(status.state, listing.DONE)
        self.assertEqual(status.header, "4 matches on 2 pages")
        self.assertEqual(self.done(9, {4: 1}).header, "1 match on 1 page")

    def test_zero_matches_in_this_document_with_the_note(self):
        """L4: the zero line names the document, and the note goes on it
        whenever a page's text could not be read."""
        status = self.done(9, {}, query="xyzzy")
        self.assertEqual(status.line, 'no match for "xyzzy" in this document')
        status = self.done(9, {}, unreadable=(6,), query="xyzzy")
        self.assertEqual(status.line, 'no match for "xyzzy" in this document'
                         "  (page 7's text could not be read)")

    def test_scanned(self):
        status = self.done(2, {}, has_text=False)
        self.assertEqual(status.line, "no text layer (probably scanned), so "
                         "it cannot be searched")
        # A document whose pages mutool stopped at has no text either, and
        # "probably scanned" would be a wrong answer about it.
        status = self.done(2, {}, has_text=False, unreadable=(0, 1))
        self.assertTrue(status.line.startswith("no match"), status.line)

    def test_the_note_only_over_the_listed_range(self):
        """L21: a page whose text could not be read is named on a status
        whose listed range holds it, and not before."""
        doc = Doc(20, {2})
        doc.index(*range(10))
        doc.read(2, 1)
        sub = sub_for()
        listing.advance(sub, doc.session, doc.store)
        self.assertEqual(sub.frontier, 10)
        line = listing.status(sub, doc.session,
                              facts(20, index="building",
                                    unreadable={4, 15})).line
        self.assertIn("(page 5's text could not be read)", line)
        self.assertNotIn("16", line)
        self.assertEqual(listing.unreadable_note({1, 2}),
                         "  (the text of pages 2 and 3 could not be read)")
        self.assertEqual(listing.unreadable_note({1, 2, 3}),
                         "  (the text of pages 2, 3 and 4 could not be read)")
        self.assertEqual(listing.unreadable_note(range(5)),
                         "  (the text of 5 pages could not be read)")

    def test_the_index_failing_stops_the_list_with_its_reason(self):
        """L20: the stopped line at the failure, the rows kept."""
        doc = Doc(100, {3})
        doc.index(*range(50))
        doc.read(3, 1)
        sub = sub_for()
        listing.advance(sub, doc.session, doc.store)
        status = listing.status(sub, doc.session,
                                facts(100, index="failed",
                                      error="mutool timed out"))
        self.assertEqual(status.state, listing.STOPPED)
        self.assertEqual(status.line, "stopped at page 51: the text could not "
                         "be indexed (mutool timed out) -- listed pages "
                         "1–50 of 100, 1 match")

    def test_the_index_failing_names_the_chunk_it_stopped_at(self):
        """Review 2, F4: the page a list stops at can lie far before the
        chunk the index failed on, and is not broken itself: the line says
        where the index stopped. A list stopped there (F5) says the same,
        and no way on that cannot work."""
        doc = Doc(640, {3})
        doc.index(*range(64))
        doc.read(3, 1)
        sub = sub_for()
        listing.advance(sub, doc.session, doc.store)
        failed = facts(640, index="failed", error="chunk 193-256 failed")
        failed = failed._replace(index_failed_at=(192, 255))
        line = "stopped at page 65: the index stopped at pages 193–256, " \
            "whose text could not be read (chunk 193-256 failed) -- " \
            "listed pages 1–64 of 640, 1 match"
        self.assertEqual(listing.status(sub, doc.session, failed).line, line)
        sub.stopped = listing.INDEX_FAILED
        self.assertEqual(listing.status(sub, doc.session, failed).line, line)
        self.assertFalse(sub.reading)

    def test_an_index_failing_ahead_of_the_frontier_says_where_it_stops(self):
        """The list is behind the index: at the failure it still lists the
        pages before the gap, and says where it will stop."""
        doc = Doc(100, {3, 70})
        doc.index(*range(50))
        sub = sub_for()
        listing.advance(sub, doc.session, doc.store)
        self.assertEqual(sub.frontier, 3)
        status = listing.status(sub, doc.session,
                                facts(100, index="failed", error="boom"))
        self.assertEqual(status.state, listing.READING)
        self.assertEqual(status.line, "reading -- listed pages 1\u20133 of "
                         "100, 0 matches so far; the text could not be "
                         "indexed (boom), so the list stops at page 51")
        # With the chunk the index failed on (review 2, F4).
        status = listing.status(sub, doc.session, facts(
            100, index="failed", error="boom")._replace(
                index_failed_at=(64, 99)))
        self.assertEqual(status.line, "reading -- listed pages 1\u20133 of "
                         "100, 0 matches so far; the index stopped at pages "
                         "65\u2013100, whose text could not be read (boom), "
                         "so the list stops at page 51")

    def test_the_reads_states(self):
        """L8: each reads state's own line, where the list stands."""
        doc = Doc(1321, {5})
        doc.index(*range(339))
        doc.read(5, 1)
        sub = sub_for()
        listing.advance(sub, doc.session, doc.store)
        lines = {}
        for reads in ("changed", "writing", "reloading", "gone", "paused"):
            status = listing.status(sub, doc.session,
                                    facts(1321, reads=reads))
            lines[reads] = status
            self.assertIn("page 340 of 1321", status.line, reads)
            self.assertIn("a doc.pdf", status.line, reads)
        self.assertEqual(lines["changed"].line,
                         "a doc.pdf changed on disk -- listing stopped at "
                         "page 340 of 1321; PdfPane: Reload reads it again")
        self.assertEqual(lines["changed"].state, listing.STOPPED)
        for reads in ("writing", "reloading", "gone", "paused"):
            self.assertEqual(lines[reads].state, listing.WAITING, reads)
        # A finished list is finished whatever the file does.
        doc.index_all()
        listing.advance(sub, doc.session, doc.store)
        self.assertEqual(listing.status(sub, doc.session,
                                        facts(1321, reads="changed")).state,
                         listing.DONE)

    def test_u7_the_writing_and_unread_waits_as_rendered(self):
        """EOF U7: the writing wait renders %%EOF (master's literal gave
        "%EOF") and names no Reload; the unread wait makes no %%EOF claim
        about bytes PdfPane could not read."""
        doc = Doc(1321, {5})
        doc.index(*range(339))
        doc.read(5, 1)
        sub = sub_for()
        listing.advance(sub, doc.session, doc.store)
        writing = listing.status(sub, doc.session, facts(1321,
                                                         reads="writing"))
        self.assertEqual(writing.line, "a doc.pdf on disk does not end with "
                         "%%EOF -- listing waits at page 340 of 1321")
        unread = listing.status(sub, doc.session, facts(1321,
                                                        reads="unread"))
        self.assertEqual(unread.line, "a doc.pdf changed on disk and could "
                         "not be read just now -- listing waits at page 340 "
                         "of 1321")
        for status in (writing, unread):
            self.assertEqual(status.state, listing.WAITING)
            self.assertNotIn("Reload", status.line)

    def test_a_stop_says_why_and_the_way_on(self):
        """L12: a new query, a toggle or the search cleared stops a list
        still reading with its own line; Find All of it again goes on."""
        doc = Doc(1321, {5})
        doc.index(*range(339))
        doc.read(5, 2)
        sub = sub_for()
        listing.advance(sub, doc.session, doc.store)
        for cause in (listing.SEARCH_CHANGED, listing.SEARCH_CLEARED,
                      listing.REPLACED, listing.MOVED):
            sub.stopped = cause
            status = listing.status(sub, None, facts(1321))
            self.assertEqual(status.state, listing.STOPPED)
            self.assertEqual(status.line, 'stopped at page 340: %s -- listed '
                             'pages 1–339 of 1,321, 2 matches -- search '
                             '"anchor" and Find All again to finish it'
                             % cause)
        self.assertFalse(sub.reading)

    def test_gone(self):
        sub = sub_for()
        for cause in (listing.CHANGED, listing.CLOSED):
            status = listing.gone_status(sub, cause)
            self.assertFalse(status.valid)
            self.assertEqual(status.state, cause)

    def test_the_follow_line_of_a_list_that_is_not_live(self):
        self.assertEqual(listing.follow_line("anchor", 125, "foo"),
                         'PdfPane: "anchor" (the list) -- page 126; the find '
                         'panel now searches "foo"')
        self.assertEqual(listing.follow_line("anchor", 125, None),
                         'PdfPane: "anchor" (the list) -- page 126; the '
                         'search was cleared')


if __name__ == "__main__":
    unittest.main()

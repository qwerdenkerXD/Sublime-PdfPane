"""Tests for history.py -- the one ordered history of a tab's marks (the
"better undo", design rev 4, rows H1-H7; H8 is overlay.bubble_rows, in
test_overlay.py).

Pure: no Sublime, no mutool. A "save" here settles what the history says
is pending the way a flush that wrote everything would (`write_all`), so
the dot's predicate can be walked through native's sequences."""

import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "core"))

import history as H
from platforms import on_platform
from history import (GONE, UNDO, REDO, History, Facts, intent_t, read_t,
                     snap_t, linked, unlinked, unknown)


def cap(n, text, extra=None):
    """A capture of mark object `n` whose /Contents is `text`."""
    d = {"Type": {"t": "name", "v": "Annot"},
         "Subtype": {"t": "name", "v": "Text"},
         "Contents": {"t": "s", "h": text.encode("utf-8").hex()},
         "Rect": {"t": "a", "v": [{"t": "n", "s": "10"}, {"t": "n", "s": "-5"},
                                  {"t": "n", "s": "28.5"},
                                  {"t": "n", "s": "13"}]}}
    d.update(extra or {})
    return {"mark": {"ref": {"n": n, "g": 0}, "dict": {"t": "d", "v": d}},
            "popup": None}


def item(kind="Highlight", page=0, contents="", obj=0):
    return {"page": page, "kind": kind, "rects": [[1, 2, 3, 4]],
            "contents": contents, "obj": obj}


def add(h, mid, kind="Highlight", text=""):
    h.new_mark(mid, item(kind, contents=text))
    return h.act("add", [(mid, GONE, intent_t(text))])


def write_all(h):
    """A save that wrote every pending effect, read back exactly: each
    entry's file becomes what it shows (a written add or note a snapshot,
    a removal an unlink record), and the save point moves."""
    for e in h.pending_entries():
        effect = e.effect()
        if effect == "remove":
            old = H.file_shown(e.file)
            sid = h.add_snap(cap(e.obj or 9, "removed %s" % e.mid))
            h.rebase(e.mid, old, snap_t(sid))
            h.seq += 1
            e.file = unlinked({"page": 0, "pref": {"n": 3, "g": 0},
                               "entries": [[0, e.obj or 9, 0]], "snap": sid,
                               "others": [], "seq": h.seq, "tool": "t"})
        else:
            old = e.shown
            text = h.text_of_state(old) or ""
            sid = old["snap"] if "snap" in old else h.add_snap(
                cap(e.obj or 9, text), text, "t")
            h.rebase(e.mid, old, snap_t(sid))
            e.file = linked(sid, text)
    h.saved()


def dirty(h):
    return h.wants_dot()


class H1Steps(unittest.TestCase):

    def test_an_act_is_one_step_and_undo_redo_walk_it(self):
        h = History()
        add(h, "s:a")
        add(h, "s:b")
        self.assertEqual((h.at, len(h.steps)), (2, 2))
        self.assertTrue(h.commit(h.judge(h.plan(UNDO))))
        self.assertIs(h.table["s:b"].shown, GONE)
        self.assertEqual([e.mid for e in h.pending_entries()], ["s:a"])
        self.assertTrue(h.commit(h.judge(h.plan(REDO))))
        self.assertEqual(h.table["s:b"].shown, intent_t(""))

    def test_a_new_step_drops_the_redo_branch_and_a_save_point_in_it(self):
        h = History()
        add(h, "s:a")
        add(h, "s:b")
        write_all(h)
        self.assertEqual(h.saved_at, 2)
        h.commit(h.judge(h.plan(UNDO)))
        h.commit(h.judge(h.plan(UNDO)))
        add(h, "s:c")
        self.assertEqual(len(h.steps), 1)
        self.assertIsNone(h.saved_at)
        self.assertIsNone(h.plan(REDO))

    def test_a_save_keeps_the_redo_branch(self):
        h = History()
        add(h, "s:a")
        add(h, "s:b")
        h.commit(h.judge(h.plan(UNDO)))
        write_all(h)
        self.assertIsNotNone(h.plan(REDO))
        self.assertTrue(h.commit(h.judge(h.plan(REDO))))
        self.assertEqual(h.pending_entries()[0].effect(), "add")

    def test_consistency_refuses_changed_since_and_blocks_older_steps(self):
        h = History()
        add(h, "s:a", "Text", "one")
        add(h, "s:b", "Text", "two")
        write_all(h)
        # Another program changes b: the read settles it to their text.
        b = h.table["s:b"]
        h.follow(b, linked(None, "theirs"), "other")
        move = h.judge(h.plan(UNDO))
        self.assertEqual(move.refused["s:b"].cause, "changed since")
        self.assertEqual(move.refused["s:b"].detail, "other")
        self.assertFalse(h.commit(move))
        # D9: the older step behind it is not reached; the key repeats.
        self.assertEqual(h.at, 2)
        again = h.judge(h.plan(UNDO))
        self.assertEqual(again.index, 1)
        self.assertFalse(h.commit(again))

    def test_file_rules_only_for_moves_that_write(self):
        h = History()
        add(h, "s:a")
        facts = Facts()
        facts.unverified = H.Unknown("3", "PdfPane: n.pdf's marks are "
                                     "still being read", wait="in a moment")
        # Undo of a pending add writes nothing: always moves.
        self.assertTrue(h.commit(h.judge(h.plan(UNDO), facts)))
        self.assertTrue(h.commit(h.judge(h.plan(REDO), facts)))
        write_all(h)
        # Undo of a saved add removes: judged, refused while unverified.
        move = h.judge(h.plan(UNDO), facts)
        self.assertEqual(move.refused["s:a"].cause, "unknown")
        self.assertIs(move.refused["s:a"].detail, facts.unverified)
        self.assertTrue(h.commit(h.judge(h.plan(UNDO))))

    def test_a_pending_removal_of_a_saved_mark_moves_back_when_unfit(self):
        h = History()
        h.track_file_mark("o:0:5", item("Text", contents="x", obj=5), "x")
        h.act("remove", [("o:0:5", read_t("x"), GONE)])
        h.table["o:0:5"].fits = False      # another program changed it
        self.assertTrue(h.commit(h.judge(h.plan(UNDO))))
        self.assertTrue(h.table["o:0:5"].settled())

    def test_present_over_unknown_is_refused(self):
        h = History()
        add(h, "s:a", "Text", "n")
        write_all(h)
        h.commit(h.judge(h.plan(UNDO)))
        e = h.table["s:a"]
        h.orphaned(e, "page")
        self.assertEqual(e.file["k"], "unknown")
        self.assertIs(e.shown, GONE)
        move = h.judge(h.plan(REDO))
        self.assertEqual(move.refused["s:a"].cause, "over unknown")
        self.assertEqual(move.refused["s:a"].detail, "page")
        self.assertEqual(H.effect_key(e.file, e.shown), "nothing unknown")

    def test_over_unknown_names_the_orphans_cause(self):
        """8.2: "was not written (<the orphan's cause>)" -- every cause an
        orphan records has its clause (review F9)."""
        for cause, clause in (("other", "changed by another program"),
                              ("unsure", "PdfPane's own earlier save may "
                                         "have changed it"),
                              ("exotic", "it holds a number PdfPane cannot "
                                         "write back exactly"),
                              ("moved", "its page is not the page it was "
                                        "removed from")):
            self.assertEqual(H.refusal_line(
                REDO, H.Refusal("over unknown", cause), "Text", "x.pdf"),
                "PdfPane: that note was not written (%s) -- not redone"
                % clause)

    def test_a_freetext_relink_with_a_later_text_is_refused(self):
        """B9's limit reached by a move (review F2): a FreeText removed
        after a pending edit and saved; its undo would be relink+note,
        which one run cannot redraw -- refused, and it blocks."""
        h = History()
        h.track_file_mark("o:0:5", item("FreeText", contents="x", obj=5),
                          "x")
        h.table["o:0:5"].obj = 5
        h.act("note", [("o:0:5", read_t("x"), intent_t("y"))])
        h.act("remove", [("o:0:5", intent_t("y"), GONE)])
        write_all(h)
        self.assertEqual(h.table["o:0:5"].file["k"], "unlinked")
        move = h.judge(h.plan(UNDO))
        self.assertEqual(move.refused["o:0:5"].cause, "freetext relink")
        self.assertFalse(h.commit(move))
        self.assertEqual(H.refusal_line(UNDO, move.refused["o:0:5"],
                                        "FreeText", "x.pdf"),
                         "PdfPane: that freetext cannot be put back with its "
                         "later text (PdfPane cannot redraw a mark in the "
                         "save that puts it back) -- not undone")
        h.table["o:0:5"].item["kind"] = "Text"
        self.assertTrue(h.commit(h.judge(h.plan(UNDO))))

    def test_the_unsure_take_back_moves_and_its_redo_refuses_once_unfit(self):
        h = History()
        h.track_file_mark("o:0:5", item("Text", contents="x", obj=5), "x")
        h.act("note", [("o:0:5", read_t("x"), intent_t("y"))])
        e = h.table["o:0:5"]
        h.unsure([e])
        self.assertTrue(e.unconfirmed)
        move = h.judge(h.plan(UNDO))
        self.assertIn("o:0:5", move.unsure)
        self.assertTrue(h.commit(move))
        e.fits = False                  # the op it would send no longer fits
        move = h.judge(h.plan(REDO))
        self.assertEqual(move.refused["o:0:5"].cause, "unsure redo")

    def test_discard_undo_moves_per_mark_and_lists_the_rest(self):
        h = History()
        add(h, "s:a")
        h.track_file_mark("o:0:5", item("Text", contents="x", obj=5), "x")
        h.act("remove", [("o:0:5", read_t("x"), GONE)])
        h.discard()
        self.assertFalse(h.wants_dot())
        facts = Facts()
        facts.locked = lambda e, op: "PdfPane: that note is locked -- x"
        move = h.judge(h.plan(UNDO), facts)
        self.assertEqual(set(move.refused), {"o:0:5"})
        self.assertTrue(h.commit(move))
        self.assertEqual(h.at, 2)
        self.assertEqual([m[0] for m in h.steps[2]["marks"]], ["s:a"])
        self.assertEqual(h.table["s:a"].effect(), "add")

    def test_discard_undo_is_refused_whole_while_the_marks_are_unknown(self):
        """unverified-design 8 (the attack's B3, a data loss on master): a
        Discard's undo while the marks are not known refuses the WHOLE
        step -- `at` stays, the step keeps its marks -- where it used to
        move with none passing and drop the discarded changes for good.
        Read again, the same undo brings the removal back."""
        h = History()
        h.track_file_mark("o:0:5", item("Text", contents="x", obj=5), "x")
        h.act("remove", [("o:0:5", read_t("x"), GONE)])
        h.discard()
        facts = Facts()
        facts.unverified = H.Unknown("5", "PdfPane: n.pdf's marks could not "
                                     "be read", remedy="PdfPane: Reload "
                                     "tries again", undo_remedy="PdfPane: "
                                     "Reload tries again")
        move = h.judge(h.plan(UNDO), facts)
        self.assertEqual(len(move.passing()), 0)
        self.assertFalse(h.commit(move))
        self.assertEqual(h.at, 2)
        self.assertEqual([m[0] for m in h.steps[1]["marks"]], ["o:0:5"])
        self.assertEqual(
            H.refusal_line(UNDO, move.refused["o:0:5"], "Text", "n.pdf"),
            "PdfPane: n.pdf's marks could not be read -- not undone; "
            "PdfPane: Reload tries again")
        again = h.judge(h.plan(UNDO), Facts())
        self.assertTrue(h.commit(again))
        self.assertEqual(h.at, 1)
        self.assertEqual(h.table["o:0:5"].effect(), "remove")

    def test_a_discard_refused_whole_names_the_unknown(self):
        """The review of 2fcb643, F8: a Discard refused whole because the
        marks are not known names that refusal -- never another mark's own
        cause, which did not stop the step. Revert: refusal_to_say taking
        the first refused mark."""
        h = History()
        h.track_file_mark("o:0:5", item("Text", contents="x", obj=5), "x")
        h.act("remove", [("o:0:5", read_t("x"), GONE)])
        h.track_file_mark("o:0:6", item("Text", contents="y", obj=6), "y")
        h.act("remove", [("o:0:6", read_t("y"), GONE)])
        h.discard()
        # The first mark changed since (its own cause), the second unknown.
        h.table["o:0:5"].shown = read_t("x changed")
        unknown = H.Unknown("3", "PdfPane: n.pdf's marks are still being "
                            "read", wait="in a moment")
        facts = Facts()
        facts.unverified = unknown
        move = h.judge(h.plan(UNDO), facts)
        causes = {mid: r.cause for mid, r in move.refused.items()}
        self.assertEqual(causes, {"o:0:5": "changed since",
                                  "o:0:6": "unknown"})
        self.assertFalse(h.commit(move))
        mid, refusal = h.refusal_to_say(move)
        self.assertEqual((mid, refusal.cause), ("o:0:6", "unknown"))

    def test_unknown_line_every_shape(self):
        """unverified-design 3: unknown_line is the one builder -- held and
        not held, each act, a remedy only where given (undo_remedy apart
        from remedy: a remedy that closes the tab is not offered on
        ctrl+z)."""
        held = H.Unknown("2", "PdfPane: n.pdf's marks are still being read",
                         wait="in a moment")
        self.assertEqual(H.unknown_line(held, H.NOTE),
                         "PdfPane: n.pdf's marks are still being read -- "
                         "press Enter again in a moment")
        self.assertEqual(H.unknown_line(held, UNDO),
                         "PdfPane: n.pdf's marks are still being read -- "
                         "undo again in a moment")
        self.assertEqual(H.unknown_line(held, REDO),
                         "PdfPane: n.pdf's marks are still being read -- "
                         "redo again in a moment")
        gone = H.Unknown("9b", "PdfPane: n.pdf needs a password now",
                         remedy="close this tab and open n.pdf again")
        self.assertEqual(H.unknown_line(gone, H.NOTE),
                         "PdfPane: n.pdf needs a password now -- your text "
                         "is in the console; close this tab and open n.pdf "
                         "again")
        self.assertEqual(H.unknown_line(gone, UNDO),
                         "PdfPane: n.pdf needs a password now -- not undone")
        self.assertEqual(H.unknown_line(gone, REDO),
                         "PdfPane: n.pdf needs a password now -- not redone")
        bare = H.Unknown("11", "PdfPane: n.pdf is no longer on disk")
        self.assertEqual(H.unknown_line(bare, H.NOTE),
                         "PdfPane: n.pdf is no longer on disk -- your text "
                         "is in the console")
        self.assertFalse(bare.held)

    def test_a_removal_with_a_counting_reply_is_refused(self):
        h = History()
        add(h, "s:a", "Text", "parent")
        write_all(h)
        facts = Facts()
        facts.replies = lambda e: [(12, "mark")]
        move = h.judge(h.plan(UNDO), facts)
        self.assertEqual(move.refused["s:a"].cause, "replies")
        facts.replies = lambda e: [(12, "mark"), (13, "hidden")]
        move = h.judge(h.plan(UNDO), facts)
        self.assertEqual(move.refused["s:a"].cause, "replies hidden")

    def test_no_earlier_snapshot_refuses_a_restore(self):
        h = History()
        h.track_file_mark("o:0:5", item("Text", contents="x", obj=5), "x")
        h.act("note", [("o:0:5", read_t("x"), intent_t("y"))])
        e = h.table["o:0:5"]
        # Written; its PRIOR never arrived: the read text stays the before.
        sid = h.add_snap(cap(5, "y"), "y")
        h.rebase("o:0:5", intent_t("y"), snap_t(sid))
        e.file = linked(sid, "y")
        move = h.judge(h.plan(UNDO))
        self.assertEqual(move.refused["o:0:5"].cause, "no snapshot")

    def test_unconfirmed_refuses_a_write(self):
        h = History()
        add(h, "s:a", "Text", "n")
        write_all(h)
        h.table["s:a"].unconfirmed = True
        move = h.judge(h.plan(UNDO))
        self.assertEqual(move.refused["s:a"].cause, "unconfirmed")


class H2Derivation(unittest.TestCase):

    def table_row(self, file, shown):
        return H.effect_of(file, shown)

    def test_the_table_of_1_3(self):
        h = History()
        s1 = h.add_snap(cap(5, "one"), "one")
        s2 = h.add_snap(cap(5, "two"), "two")
        u = {"snap": s1, "page": 0, "entries": [[0, 5, 0]], "seq": 1}
        A = H.ABSENT
        cases = [
            (A, intent_t("t"), "add"),
            (A, GONE, "nothing"),
            (unlinked(u), GONE, "nothing"),
            (unknown(), GONE, "nothing"),
            (linked(s1, "one"), GONE, "remove"),
            (linked(s1, "one"), snap_t(s2), "restore"),
            (linked(s1, "one"), intent_t("x"), "note"),
            (linked(s1, "one"), snap_t(s1), "nothing"),
            (unlinked(u), snap_t(s1), "relink"),
            (unlinked(u), snap_t(s2), "relink+restore"),
            (unlinked(u), intent_t("x"), "relink+note"),
            (unknown(), intent_t("x"), "never"),
            (linked(None, "x"), read_t("x"), "nothing"),
        ]
        for file, shown, want in cases:
            self.assertEqual(self.table_row(file, shown), want,
                             (file, shown))

    def test_pending_order_untouched_first_then_latest_step(self):
        h = History()
        add(h, "s:b")
        add(h, "s:a")
        add(h, "s:c")
        # An untouched pending entry (a fallback's mark no step holds).
        e = h.new_mark("s:z", item())
        e.shown = intent_t("")
        # A later step touches b again.
        h.act("note", [("s:b", intent_t(""), intent_t("x"))])
        self.assertEqual([e.mid for e in h.pending_entries()],
                         ["s:z", "s:a", "s:c", "s:b"])


class H3Dot(unittest.TestCase):
    """Native's S01-S16, E01-E13, R04-R08 (findings.md, the rig's
    undo-native-core/more), transcribed onto marks: a typed run is an
    add, ctrl+s a save, Revert Discard, redo_or_repeat's repeat a new
    add."""

    def test_s01_to_s16(self):
        h = History()
        add(h, "s:A")
        add(h, "s:B")
        h.commit(h.judge(h.plan(UNDO)))
        h.commit(h.judge(h.plan(UNDO)))
        self.assertFalse(dirty(h))      # back at the opened text
        y = lambda: h.commit(h.judge(h.plan(REDO)))
        z = lambda: h.commit(h.judge(h.plan(UNDO)))
        y(); self.assertTrue(dirty(h))                      # S01
        y(); self.assertTrue(dirty(h))                      # S02
        self.assertFalse(y()); self.assertTrue(dirty(h))    # S03
        write_all(h); self.assertFalse(dirty(h))            # S04
        z(); self.assertTrue(dirty(h))                      # S05
        y(); self.assertFalse(dirty(h))                     # S06
        z(); self.assertTrue(dirty(h))                      # S07
        write_all(h); self.assertFalse(dirty(h))            # S08
        y(); self.assertTrue(dirty(h))                      # S09
        z(); self.assertFalse(dirty(h))                     # S10
        z(); self.assertTrue(dirty(h))                      # S11
        self.assertFalse(z()); self.assertTrue(dirty(h))    # S12
        write_all(h); self.assertFalse(dirty(h))            # S13
        y(); self.assertTrue(dirty(h))                      # S14
        y(); self.assertTrue(dirty(h))                      # S15
        self.assertFalse(y()); self.assertTrue(dirty(h))    # S16
        # E01-E13 continue from here.
        z(); self.assertTrue(dirty(h))                      # E01
        z(); self.assertFalse(dirty(h))                     # E02
        add(h, "s:X"); self.assertTrue(dirty(h))            # E03
        self.assertFalse(y()); self.assertTrue(dirty(h))    # E04
        add(h, "s:X2"); self.assertTrue(dirty(h))           # E05 (repeat)
        z(); self.assertTrue(dirty(h))                      # E06
        z(); self.assertFalse(dirty(h))                     # E07
        self.assertFalse(z()); self.assertFalse(dirty(h))   # E08
        self.assertFalse(z()); self.assertFalse(dirty(h))   # E09
        y(); self.assertTrue(dirty(h))                      # E10
        y(); self.assertTrue(dirty(h))                      # E11
        self.assertFalse(y()); self.assertTrue(dirty(h))    # E12
        self.assertFalse(y()); self.assertTrue(dirty(h))    # E13

    def test_r04_to_r08_discard_is_revert(self):
        h = History()
        add(h, "s:A")
        write_all(h)                                        # R02
        add(h, "s:B"); self.assertTrue(dirty(h))            # R03
        h.discard(); self.assertFalse(dirty(h))             # R04
        z = lambda: h.commit(h.judge(h.plan(UNDO)))
        y = lambda: h.commit(h.judge(h.plan(REDO)))
        z(); self.assertTrue(dirty(h))                      # R05
        z(); self.assertTrue(dirty(h))                      # R06
        y(); self.assertTrue(dirty(h))                      # R07
        y(); self.assertFalse(dirty(h))                     # R08

    def test_a_save_with_nothing_to_write_moves_the_save_point(self):
        # 1628's case: add + remove -> dirty, nothing to write.
        h = History()
        add(h, "s:A")
        h.act("remove", [("s:A", intent_t(""), GONE)])
        self.assertEqual(h.pending_count(), 0)
        self.assertTrue(dirty(h))
        h.saved()                            # the no-write save
        self.assertFalse(dirty(h))
        h.commit(h.judge(h.plan(UNDO)))
        self.assertTrue(dirty(h))

    def test_the_cap_passes_the_save_point_b11(self):
        h = History()
        for i in range(H.CAP_STEPS + 1):
            add(h, "s:%04d" % i)
        self.assertEqual(h.saved_at, 0)
        went = h.cap(size=lambda _h: 0)
        self.assertEqual(went, 1)
        self.assertIsNone(h.saved_at)
        self.assertEqual(h.at, H.CAP_STEPS)
        self.assertTrue(dirty(h))
        # The mark the dropped step added is pending and no step holds it:
        # the start line counts it (8.2).
        self.assertEqual(h.untracked_count(), 1)
        while h.commit(h.judge(h.plan(UNDO))):
            pass
        self.assertEqual(h.at, 0)
        self.assertIn("1 unsaved change(s) are older",
                      H.start_line(h.untracked_count()))

    def test_the_cap_by_size_shifts_a_reachable_save_point(self):
        h = History()
        for i in range(10):
            add(h, "s:%d" % i)
        write_all(h)
        add(h, "s:x")
        sizes = iter([H.CAP_SOFT_BYTES + 1] * 3 + [0] * 99)
        went = h.cap(size=lambda _h: next(sizes))
        self.assertEqual(went, 3)
        self.assertEqual((h.at, h.saved_at), (8, 7))

    def test_the_bad_mirror_fallback_keeps_the_dot(self):
        e = H.Entry("s:a", item())
        ops = [("add", "s:a", GONE, intent_t(""), e)]
        h = H.fallback(ops, {"at": 3, "saved_at": 3, "pending": 1})
        self.assertIsNone(h.saved_at)
        self.assertTrue(dirty(h))
        # A dirty-with-nothing tab's restored dot key, no ops: dot kept.
        h = H.fallback([], {"at": 2, "saved_at": 0, "pending": 0})
        self.assertTrue(dirty(h))
        h = H.fallback([], {"at": 0, "saved_at": 0, "pending": 0})
        self.assertFalse(dirty(h))
        self.assertEqual(h.saved_at, 0)


class H4Composer(unittest.TestCase):

    def test_every_direction_kind_and_effect_has_a_line(self):
        for direction in (UNDO, REDO):
            for kind in H.STEP_KINDS:
                for effect in H.EFFECT_CLAUSES:
                    line = H.move_line(direction, kind, "Highlight", effect,
                                       "x.pdf")
                    self.assertTrue(line.startswith("PdfPane: "))
                    self.assertEqual(line.count(" -- "), 2, line)
                    self.assertNotIn("{", line)
            line = H.move_line(direction, "note", "Text", "note", "x.pdf",
                               unsure=True)
            self.assertIn("PdfPane cannot tell whether x.pdf", line)

    def test_the_heads_of_8_1(self):
        self.assertEqual(
            H.move_line(UNDO, "add", "Highlight", "nothing absent", "x.pdf"),
            "PdfPane: took back the highlight -- it was never saved -- "
            "ctrl+y to redo")
        self.assertEqual(
            H.move_line(REDO, "remove", "Text", "remove", "x.pdf"),
            "PdfPane: removed the note again -- removed from x.pdf on the "
            "next save -- ctrl+z to undo")
        self.assertEqual(
            H.move_line(UNDO, "note", "Text", "restore", "x.pdf",
                        continues=True),
            "PdfPane: took back the note's edit -- its earlier text goes "
            "back into x.pdf on the next save -- ctrl+y to redo "
            + H.NOTE_CONTINUES)
        self.assertEqual(
            H.move_line(UNDO, "note", "Text", "note", "x.pdf", unsure=True),
            "PdfPane: took back that change -- PdfPane cannot tell whether "
            "x.pdf already has it -- ctrl+y to redo")

    def test_a_redo_of_a_saved_edit_says_its_later_text(self):
        """A note step's redo restores the edit's own text, the later one:
        never "its earlier text" (a lying line, fixed)."""
        self.assertEqual(
            H.move_line(REDO, "note", "Text", "restore", "x.pdf"),
            "PdfPane: put back the note's edit -- its later text goes back "
            "into x.pdf on the next save -- ctrl+z to undo")
        self.assertIn("with its later text", H.move_line(
            REDO, "note", "Text", "relink+restore", "x.pdf"))
        self.assertIn("its earlier text", H.move_line(
            UNDO, "note", "Text", "restore", "x.pdf"))

    def test_every_refusal_has_a_line(self):
        for cause in H.REFUSALS:
            for direction in (UNDO, REDO):
                detail = {"locked": "PdfPane: that note is locked in x.pdf "
                                    "-- not changed",
                          "relink": "page",
                          "unknown": H.Unknown("F", "PdfPane: x.pdf's marks "
                                               "are not read")}.get(cause)
                line = H.refusal_line(direction, H.Refusal(cause, detail),
                                      "Text", "x.pdf")
                self.assertTrue(line.startswith("PdfPane: "), line)
        self.assertEqual(
            H.refusal_line(UNDO, H.Refusal("unconfirmed"), "Text", "x.pdf"),
            "PdfPane: a save of that mark in x.pdf was never confirmed -- "
            "not undone")
        self.assertTrue(H.refusal_line(REDO, H.Refusal("unsure redo"), "Text",
                                       "x.pdf").endswith("-- not redone"))
        self.assertTrue(H.refusal_line(
            UNDO, H.Refusal("locked", "PdfPane: that note is locked in x "
                            "-- not changed"), "Text", "x").endswith(
            "locked in x -- not undone"))

    def test_a_relink_refusal_names_what_the_read_found(self):
        """The read's relink verdict picks the clause: a page that moved
        is not one that is gone, and a recompile's "gone" names the note
        (the dev rig's RQ7)."""
        for verdict, clause in (
                ("page", "(its page is not where it was)"),
                ("nopage", "(the page it was on is gone from the file)"),
                ("gone", "(it is gone from the file)"),
                ("linked", "(it is linked elsewhere now)")):
            self.assertEqual(
                H.refusal_line(UNDO, H.Refusal("relink", (verdict, None)),
                               "Text", "k.pdf"),
                "PdfPane: that note is no longer in k.pdf as PdfPane "
                "removed it %s -- not put back" % clause)

    def test_the_start_line_with_a_count(self):
        self.assertEqual(H.start_line(0), "PdfPane: nothing to undo")
        self.assertIn("3 unsaved change(s) are older than what PdfPane keeps",
                      H.start_line(3))

    def test_hover_heads_for_every_effect(self):
        for effect in ("add", "remove", "note", "restore", "relink",
                       "relink+restore", "relink+note"):
            self.assertTrue(H.hover_head(effect, "Text").startswith(
                "Text -- "))
        self.assertEqual(H.hover_head("remove", "Ink"),
                         "Ink -- will be REMOVED on save")

    def test_the_cause_rule_of_8_5(self):
        keys = [("Contents", False)]
        self.assertTrue(H.cause_known(2, 2, True, True, keys))
        # An own write of the object since: no cause.
        self.assertFalse(H.cause_known(3, 2, True, True, keys))
        # Across tools on a text-only base: no cause.
        self.assertFalse(H.cause_known(2, 2, False, False, keys))
        self.assertTrue(H.cause_known(2, 2, True, False, keys))
        # Exotic numbers only: no cause.
        self.assertFalse(H.cause_known(2, 2, True, True, [("Rect", True)]))
        self.assertEqual(H.cause_clause("other"), H.CAUSE_KNOWN)
        self.assertEqual(H.cause_clause(None), H.CAUSE_UNKNOWN)

    def test_the_save_line_names_each_effect(self):
        self.assertEqual(H.save_line("x.pdf", wrote=2, removed=1, put_back=1,
                                     restored=1),
                         "PdfPane: wrote 2 marks, removed 1, put back 1, "
                         "restored 1 note into x.pdf")
        self.assertEqual(H.save_line("x.pdf"),
                         "PdfPane: x.pdf already holds all of this -- "
                         "nothing to write")
        self.assertEqual(H.save_line("x.pdf", removed=1),
                         "PdfPane: removed 1 mark from x.pdf")

    def test_discard_lines(self):
        self.assertEqual(H.discard_undo_line(2, 2, "x.pdf"),
                         "PdfPane: brought back 2 unsaved change(s) -- "
                         "ctrl+y to discard them again")
        self.assertEqual(H.discard_undo_line(0, 3, "x.pdf"),
                         "PdfPane: brought back 0 of 3 -- the others no "
                         "longer fit x.pdf; the console lists them")


class H5Answers(unittest.TestCase):

    def test_rebase_in_place_reaches_every_step(self):
        h = History()
        add(h, "s:a", "Text", "one")
        h.act("note", [("s:a", intent_t("one"), intent_t("two"))])
        sid = h.add_snap(cap(5, "two"), "two")
        h.rebase("s:a", intent_t("two"), snap_t(sid))
        self.assertEqual(h.steps[1]["marks"][0][2], snap_t(sid))
        self.assertEqual(h.table["s:a"].shown, snap_t(sid))
        self.assertEqual(h.steps[0]["marks"][0][2], intent_t("one"))

    def test_settle_on_read_with_cause(self):
        h = History()
        h.track_file_mark("o:0:5", item("Text", obj=5), "x")
        e = h.table["o:0:5"]
        h.follow(e, linked(None, "theirs"), "other")
        self.assertEqual(e.shown, read_t("theirs"))
        self.assertEqual(e.cause, "other")
        self.assertTrue(e.settled())

    def test_an_orphan_goes_to_unknown_and_shows_gone(self):
        h = History()
        h.track_file_mark("o:0:5", item("Text", obj=5), "x")
        h.act("note", [("o:0:5", read_t("x"), intent_t("y"))])
        e = h.table["o:0:5"]
        h.orphaned(e, "changed")
        self.assertEqual(e.file["k"], "unknown")
        self.assertIs(e.shown, GONE)
        self.assertEqual(h.pending_count(), 0)
        # The step that expects intent y is refused, changed since.
        move = h.judge(h.plan(UNDO))
        self.assertEqual(move.refused["o:0:5"].cause, "changed since")

    def test_the_sent_unsure_set_and_unconfirmed_on_the_entry(self):
        h = History()
        add(h, "s:a")
        a = h.table["s:a"]
        h.unsure([a])
        self.assertFalse(a.unconfirmed)     # never written: no record
        self.assertEqual(len(h.sent_unsure), 1)
        self.assertEqual(h.pending_count(), 1)


class H6Keys(unittest.TestCase):

    def history(self):
        h = History()
        add(h, "s:a", "Text", "one")
        write_all(h)
        h.act("note", [("s:a", h.table["s:a"].shown, intent_t("two"))])
        h.table["s:a"].unconfirmed = True
        h.table["s:a"].cause = "other"
        h.bump_own(5)
        h.unsure([h.table["s:a"]])
        return h

    def test_a_round_trip(self):
        h = self.history()
        back = History.load(json.loads(json.dumps(h.dump())))
        self.assertEqual(back.dump(), h.dump())
        self.assertTrue(back.table["s:a"].unconfirmed)
        self.assertEqual(back.table["s:a"].cause, "other")
        self.assertEqual(back.own, {"5": 1})
        self.assertEqual(back.sent_unsure, h.sent_unsure)

    def test_snapshots_are_stored_once(self):
        h = History()
        a = h.add_snap(cap(5, "x"), "x")
        b = h.add_snap(json.loads(json.dumps(cap(5, "x"))), "x")
        self.assertEqual(a, b)
        self.assertEqual(len(h.snaps), 1)

    def test_a_bad_dump_raises(self):
        for bad in (None, {}, {"format": 99}, dict(History().dump(), at=5)):
            with self.assertRaises((ValueError, KeyError, TypeError)):
                History.load(bad)

    def test_the_fingerprint_moves_with_pending_and_dot(self):
        a = H.fingerprint([{"op": "add"}], {"at": 1, "saved_at": 0,
                                            "pending": 1})
        self.assertNotEqual(a, H.fingerprint([], {"at": 1, "saved_at": 0,
                                                  "pending": 1}))
        self.assertNotEqual(a, H.fingerprint([{"op": "add"}],
                                             {"at": 2, "saved_at": 0,
                                              "pending": 1}))

    def test_a_password_pdf_keeps_no_text_and_no_snapshot(self):
        h = self.history()
        h.password = True
        h.track_file_mark("o:0:7", item("Text", contents="secret", obj=7),
                          "secret")
        h.act("remove", [("o:0:7", read_t("secret"), GONE)])
        blob = json.dumps(h.dump())
        self.assertNotIn("secret", blob)
        self.assertNotIn(cap(9, "one")["mark"]["dict"]["v"]["Contents"]["h"],
                         blob)
        self.assertIn('"two"', blob)        # his typed intent stays (D3)
        back = History.load(json.loads(blob))
        # The texts are gone; the digests stand in.
        self.assertIsNone(back.snap_cap(back.table["s:a"].file["snap"]))
        self.assertTrue(back.table["o:0:7"].file["k"] == "linked")
        self.assertFalse(back.table["o:0:7"].settled())
        self.assertEqual(back.table["o:0:7"].effect(), "remove")

    def test_the_digest_bytes(self):
        x = {"b": {"t": "n", "s": "-0"}, "a": {"t": "s", "h": "c3a4"},
             "n": {"t": "name", "v": "Ä"}}
        text = '{"a":{"h":"c3a4","t":"s"},"b":{"s":"0","t":"n"},' \
               '"n":{"t":"name","v":"Ä"}}'
        self.assertEqual(H.canon_json(x), text)
        import hashlib
        self.assertEqual(H.digest(x),
                         hashlib.sha256(text.encode("utf-8")).hexdigest())


class H7Form(unittest.TestCase):

    def test_numbers_by_printed_form_only(self):
        a = {"t": "n", "s": "208.24984741210938"}
        back = json.loads(json.dumps(a))
        self.assertTrue(H.same_capture(a, back))
        self.assertFalse(H.same_capture(a, {"t": "n",
                                            "s": "208.24984741210936"}))

    def test_minus_zero_is_zero(self):
        self.assertTrue(H.same_capture({"t": "n", "s": "-0"},
                                       {"t": "n", "s": "0"}))

    def test_exotic_numbers(self):
        for s in ("2147483648", "-2147483649", "1e+15", "1000000000000000.0",
                  "1e-40"):
            self.assertTrue(H.exotic_number(s), s)
        for s in ("0", "-5", "2147483647", "690.1235", "-.25"):
            self.assertFalse(H.exotic_number(s), s)

    def test_differing_keys_say_when_only_exotic_numbers_differ(self):
        a = cap(5, "x")
        b = cap(5, "x")
        b["mark"]["dict"]["v"]["Rect"]["v"][0] = {"t": "n",
                                                  "s": "1e+15"}
        self.assertEqual(H.differing_keys(a, b), [("Rect", True)])
        c = cap(5, "y")
        self.assertEqual(H.differing_keys(a, c), [("Contents", False)])

class H9PlatformKeys(unittest.TestCase):
    """K4 (xplat-fix part 1, section A): the history's lines name this
    platform's keys (keys.name), on macOS super+, elsewhere as before."""

    TEXTS = {
        "linux": ("ctrl+y to redo", "ctrl+z to undo",
                  "Discard 2 unsaved change(s)?\n\nThe document is not "
                  "touched. ctrl+z brings back what still fits it.",
                  "PdfPane: discarded 2 unsaved change(s) -- ctrl+z brings "
                  "back what still fits a.pdf",
                  "PdfPane: brought back 2 unsaved change(s) -- ctrl+y to "
                  "discard them again",
                  "Highlight -- not saved yet, ctrl+s to keep it"),
        "darwin": ("super+y to redo", "super+z to undo",
                   "Discard 2 unsaved change(s)?\n\nThe document is not "
                   "touched. super+z brings back what still fits it.",
                   "PdfPane: discarded 2 unsaved change(s) -- super+z brings "
                   "back what still fits a.pdf",
                   "PdfPane: brought back 2 unsaved change(s) -- super+y to "
                   "discard them again",
                   "Highlight -- not saved yet, super+s to keep it"),
    }

    def test_each_site_under_each_platform(self):
        for platform, texts in self.TEXTS.items():
            with on_platform(platform), self.subTest(platform=platform):
                undo = H.move_line(UNDO, "add", "Highlight", "add", "a.pdf")
                redo = H.move_line(REDO, "add", "Highlight", "add", "a.pdf")
                self.assertTrue(undo.endswith(" -- " + texts[0]), undo)
                self.assertTrue(redo.endswith(" -- " + texts[1]), redo)
                self.assertEqual(H.discard_dialog(2), texts[2])
                self.assertEqual(H.discard_line(2, "a.pdf"), texts[3])
                self.assertEqual(H.discard_undo_line(2, 2, "a.pdf"), texts[4])
                self.assertEqual(H.hover_head("add", "Highlight"), texts[5])


if __name__ == "__main__":
    unittest.main()

"""Tests for decoys.py -- reading Sublime's find back from where it landed.

The expected landings come from the probe's measured rules (docs/PLAN.md
item 1 and the brainstorm's "rules it rests on"): a toggle's re-search lands
on the first copy of the first prev-set variant matching the new options
(round 10), Find Prev in the sentinel, Find in the next set, "In selection"
in the current set (round 21), a search going on from Sublime's own last
hit on a second copy (round 9), and double- and triple-clicks across the
fold begin on the host space (round 21). The positions are worked out by
hand from the layout, not taken from the code under test.

The landings are made by a stand-in for Sublime's find, and that stand-in is
an unreal fixture by construction: Python's `re` in place of Sublime's
engine. It tests the decoder's logic only. The real engine was measured by
the probe, and gets one editor check after the wiring step.
"""

import os
import re
import subprocess
import sys
import tracemalloc
import unittest
import warnings

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "core"))

import decoys
from decoys import (CURRENT, HOST_SPACE, NEXT, NOWHERE, PREV, SENTINEL,
                    FindCall, classify, closest, decide, layout, moved,
                    reproduce, starts, variants, witness)
from pdftext import Flags, PLAIN

PAGES = 5
HOST = 2

# Every combination of the panel's three toggles, as pdftext.Flags.
EVERY_OPTION = [Flags(regex, case, whole_word) for regex in (False, True)
                for case in (False, True) for whole_word in (False, True)]

# Regexes that do not match their own text: in regex mode their sentinel is
# the witness (review of 2026-09-13).
SELF_MISSING = (r"\d+ px", "colou?r", r"a\.c")


# The stand-in for Sublime's find, shared with the harness's BufferView.
from find_stand_in import search, view_find


class Scene:
    """A PdfPane buffer: empty page lines, one holding " " + the suffix."""

    def __init__(self, query, pages=PAGES, host=HOST):
        self.layout = layout(query)
        lines = [""] * pages
        lines[host] = " " + self.layout.text
        self.buffer = "\n".join(lines)
        self.line_start = host              # one newline per page before it
        self.suffix_start = host + 1        # after the host space
        self.suffix_end = self.suffix_start + len(self.layout.text)
        self.find = view_find(self.buffer)

    def at(self, placed):
        return (self.suffix_start + placed.start, self.suffix_start + placed.end)

    @property
    def current_start(self):
        return self.suffix_start + self.layout.current.start

    @property
    def current_end(self):
        return self.suffix_start + self.layout.current.end

    def lands(self, flags, start, reverse=False):
        """Where the panel's search with these options lands."""
        return search(self.buffer, self.layout.query, start, not flags.regex,
                      not flags.case, flags.whole_word, reverse)

    def where(self, landing):
        return classify(self.layout, (landing[0] - self.suffix_start,
                                      landing[1] - self.suffix_start))

    def decide(self, selection, stored, **kwargs):
        kwargs.setdefault("origin", self.suffix_start)       # rule 1
        return decide(self.find, self.layout, self.suffix_start, selection,
                      stored, **kwargs)


def pairs(found):
    return [(v.name, v.text) for v in found]


def toggles(literal, ignorecase, whole_word):
    return FindCall(literal, ignorecase, whole_word, False, True)


# The four ways Sublime can search a query with letters, and the first
# prev-set variant each accepts (round 10): whole word skips glued copies,
# case-sensitive skips flipped ones.
FIRST_PREV_HIT = [
    (Flags(case=False, whole_word=False), "flipped glued"),
    (Flags(case=False, whole_word=True), "flipped"),
    (Flags(case=True, whole_word=False), "glued"),
    (Flags(case=True, whole_word=True), "exact"),
]


def _bits_shown(query):
    """The options the query's decoys can show: whole word always, case
    with a flipped family, regex with a mutated one (the known limit:
    without metacharacters regex and literal lay the same variants)."""
    names = [v.name for v in variants(query)]
    return (["whole_word"]
            + (["case"] if any(n.startswith(("flipped", "mutated flipped"))
                               for n in names) else [])
            + (["regex"] if any(n.startswith("mutated") for n in names)
               else []))


class TestVariants(unittest.TestCase):

    def test_mixed_case_in_the_order_that_discriminates(self):
        self.assertEqual(pairs(variants("Lorem")),
                         [("flipped glued", "qlOREMq"), ("flipped", "lOREM"),
                          ("glued", "qLoremq"), ("exact", "Lorem")])

    def test_a_query_with_no_case_has_no_flipped_copies(self):
        self.assertEqual(pairs(variants("123")),
                         [("glued", "q123q"), ("exact", "123")])

    def test_regex_metacharacters_put_a_mutated_family_in_front(self):
        """Only regex mode matches `axc` for `a.c`, and it comes first, so
        the first hit tells regex from literal."""
        self.assertEqual(pairs(variants("a.c")),
                         [("mutated flipped glued", "qAXCq"),
                          ("mutated flipped", "AXC"),
                          ("mutated glued", "qaxcq"),
                          ("mutated exact", "axc"),
                          ("flipped glued", "qA.Cq"), ("flipped", "A.C"),
                          ("glued", "qa.cq"), ("exact", "a.c")])

    def test_a_pattern_with_no_witness_gets_the_literal_family_only(self):
        """`a(` is no regex at all, so the regex bit cannot be read from a
        landing and the stored one stands (the brainstorm's "Open")."""
        self.assertEqual(pairs(variants("a(")),
                         [("flipped glued", "qA(q"), ("flipped", "A("),
                          ("glued", "qa(q"), ("exact", "a(")])

    def test_a_space(self):
        self.assertEqual(pairs(variants(" ")), [("glued", "q q"), ("exact", " ")])

    def test_a_case_flip_never_changes_the_length(self):
        """"groß".swapcase() is "GROSS", which a case-insensitive `groß`
        does not find; ß has no one-character other case, so it stays."""
        self.assertEqual(pairs(variants("groß")),
                         [("flipped glued", "qGROßq"), ("flipped", "GROß"),
                          ("glued", "qgroßq"), ("exact", "groß")])
        self.assertEqual(variants("ﬁx")[1], ("flipped", "ﬁX"))

    def test_the_glue_is_a_letter_the_query_does_not_contain(self):
        self.assertEqual(pairs(variants("q")),
                         [("flipped glued", "zQz"), ("flipped", "Q"),
                          ("glued", "zqz"), ("exact", "q")])
        self.assertEqual(variants("Quiz")[2], ("glued", "jQuizj"))
        # The mutated form counts too: q, z and j are taken by the query,
        # and the mutated "qzxj" takes x.
        self.assertEqual(variants("qz.j")[0], ("mutated flipped glued", "kQZXJk"))

    def test_an_empty_or_multi_line_query_gets_no_decoys(self):
        """Rule 8: the suffix is one line."""
        self.assertEqual(variants(""), [])
        self.assertEqual(variants("lorem\nipsum"), [])


class TestWitness(unittest.TestCase):

    def test_the_review_s_and_the_plan_s_cases(self):
        for query, want in (("a.c", "axc"), (r"\d+ px", "5 px"),
                            ("[^0-9]x", "-x"), ("(ab)+c", "abc"),
                            (r"\W", "-"), ("a|b", "a"), (r"(a)\1", "aa"),
                            ("a(?=b)", None), ("(", None), ("a(", None)):
            self.assertEqual(witness(query), want, query)

    def test_what_the_probe_s_walker_got_right_is_kept(self):
        for query, old in (("a.c", "axc"), (r"\d+", "5"), ("a|b", "a"),
                           ("[a-z]x", "ax"), (r"\s", " "), (r"\w+", "w")):
            self.assertEqual(witness(query), old, query)

    def test_what_the_probe_s_walker_got_wrong(self):
        """It dropped a count (`x{2}y` -> "xy", which the regex does not
        match) and kept `\\W`'s letter ("W", which `\\W` does not match)."""
        self.assertEqual(witness("x{2}y"), "xxy")
        self.assertEqual(witness(r"\W"), "-")

    def test_the_first_branch_that_gives_one(self):
        """`a|b` is a class to Python's parser; these are real branches."""
        self.assertEqual(witness("ab|cd"), "ab")
        self.assertEqual(witness("(?:x|yz)w"), "xw")

    def test_a_lookaround_gives_none(self):
        """Even one that a witness walked past it would satisfy."""
        self.assertIsNone(witness(r"a(?=\w*)"))
        self.assertIsNone(witness("a(?!b)"))

    def test_a_repeat_that_leaves_nothing_is_taken_once(self):
        self.assertEqual(witness("x*y"), "y")
        self.assertEqual(witness("a*"), "a")

    def test_negated_classes_prefer_characters_without_case(self):
        """With regex and any case, `[^A-Z]` excludes x as well as X, and
        "5x" never landed (review of 2026-09-13)."""
        self.assertEqual(witness(r"\d[^A-Z]"), "55")
        self.assertEqual(witness("[^x]"), "5")
        self.assertEqual(witness("[^xa5]b"), "-b")
        # Word characters but x: a negated category inside a negated class.
        self.assertEqual(witness(r"[^\Wx]"), "5")

    def test_the_regex_must_match_under_either_case(self):
        self.assertFalse(decoys._is_witness(r"\d[^A-Z]", "5x"))
        self.assertTrue(decoys._is_witness(r"\d[^A-Z]", "55"))

    def test_the_literal_query_under_either_case_disqualifies_a_text(self):
        """`a.` matches "ax" in "A.ax", and the literal `a.` is there only
        ignoring case."""
        self.assertFalse(decoys._is_witness("a.", "A.ax"))
        self.assertTrue(decoys._is_witness("a.", "ax"))

    def test_a_class_tries_its_items_until_one_fits(self):
        self.assertEqual(witness(r"[\na]"), "a")
        self.assertEqual(witness(r"[\x00-\x7f]"), "5")

    def test_a_witness_is_one_line_without_nul(self):
        """Every character `str.splitlines()` splits at, and NUL."""
        for query in (r"a\nb", r"a\rb", r"a\x0bb", r"a\x0cb", r"a\x1cb",
                      r"a\x85b", r"a b", r"a b", r"a\x00b"):
            self.assertIsNone(witness(query), query)

    def test_a_witness_is_capped(self):
        self.assertEqual(len(witness("a{128}")), decoys.MAX_WITNESS)
        self.assertIsNone(witness("a{129}"))
        self.assertIsNone(witness("x" * 130 + "."))
        self.assertIsNone(witness("(?:(?:a{1000}){1000}){100}"))

    def test_the_walk_stops_before_it_builds_a_long_text(self):
        """`a{10000000}` built a 240 MB suffix; the walk must refuse it
        before it multiplies, not measure it afterwards."""
        tracemalloc.start()
        try:
            self.assertIsNone(witness("a{10000000}"))
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 1000000)

    def test_it_never_raises(self):
        """Deep nesting from a deep stack raised RecursionError in the
        second parse, inside re.search (review of 2026-09-13)."""
        deep = "(" * 400 + "a" + ")" * 400

        def called_from(depth):
            return called_from(depth - 1) if depth else witness(deep)
        self.assertIsNone(called_from(900))

    def test_no_warning_reaches_the_console(self):
        """`[[:alpha:]]` makes the parser warn four times per call, and
        `a(?i)b` warns on 3.8; per keystroke, in Sublime's console."""
        re.purge()
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            witness("[[:alpha:]]x")
            witness("a(?i)b")
        self.assertEqual(caught, [])

    def test_accept_has_the_last_word_and_is_asked_once(self):
        asked = []

        def accept(pattern, text):
            asked.append((pattern, text))
            return False
        self.assertIsNone(witness("a.c", accept))
        self.assertEqual(asked, [("a.c", "axc")])
        self.assertEqual(witness("a.c", lambda pattern, text: True), "axc")
        del asked[:]
        layout("a.c", accept)
        self.assertEqual(asked, [("a.c", "axc")])

    def test_a_raising_accept_is_a_rejection(self):
        def accept(pattern, text):
            raise RuntimeError("the panel could not be written")
        self.assertIsNone(witness("a.c", accept))
        self.assertNotIn("mutated exact", [v.name for v in variants("a.c", accept)])

    def test_a_rejected_witness_drops_the_mutated_family(self):
        def reject(pattern, text):
            return False
        names = [v.name for v in variants("a.c", reject)]
        self.assertEqual(names, ["flipped glued", "flipped", "glued", "exact"])
        rejected = layout("a.c", reject)
        self.assertNotIn("axc", rejected.text)
        self.assertNotIn("mutated sentinel", [p.name for p in rejected.sentinel])
        self.assertIn("axc", layout("a.c").text)

    def test_the_parser_imports_without_a_warning(self):
        """Sublime's console would show a deprecation warning from
        `sre_parse` on a new Python; the import tries `re._parser` first."""
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        proc = subprocess.run([sys.executable, "-W", "error", "-c", "import decoys"],
                              cwd=os.path.join(ROOT, "core"), env=env,
                              capture_output=True, text=True,
                              timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)


class TestLayout(unittest.TestCase):

    def test_the_suffix_text(self):
        pairs_ = "  qlOREMq  qlOREMq  lOREM  lOREM  qLoremq  qLoremq  Lorem  Lorem"
        self.assertEqual(layout("Lorem").text,
                         pairs_ + "  Lorem  Lorem"          # prev + sentinel
                         + pairs_                           # current
                         + pairs_)                          # next

    def test_every_position(self):
        got = layout("Lorem")
        self.assertEqual(
            [(p.name, p.start, p.end, p.copy) for p in got.prev.variants],
            [("flipped glued", 2, 9, 1), ("flipped glued", 11, 18, 2),
             ("flipped", 20, 25, 1), ("flipped", 27, 32, 2),
             ("glued", 34, 41, 1), ("glued", 43, 50, 2),
             ("exact", 52, 57, 1), ("exact", 59, 64, 2),
             ("sentinel", 66, 71, 1), ("sentinel", 73, 78, 2)])
        self.assertEqual([(p.start, p.end) for p in got.current.variants],
                         [(80, 87), (89, 96), (98, 103), (105, 110),
                          (112, 119), (121, 128), (130, 135), (137, 142)])
        self.assertEqual([(p.start, p.end) for p in got.next.variants],
                         [(144, 151), (153, 160), (162, 167), (169, 174),
                          (176, 183), (185, 192), (194, 199), (201, 206)])
        self.assertEqual((got.prev.start, got.prev.end), (2, 78))
        self.assertEqual((got.current.start, got.current.end), (80, 142))
        self.assertEqual((got.next.start, got.next.end), (144, 206))

    def test_every_variant_is_laid_twice_in_a_row(self):
        for query in ("Lorem", "a.c", "123", " "):
            got = layout(query)
            for decoy_set in (got.prev, got.current, got.next):
                copies = decoy_set.variants
                self.assertEqual(len(copies) % 2, 0)
                for first, second in zip(copies[::2], copies[1::2]):
                    self.assertEqual((first.name, first.text, first.copy),
                                     (second.name, second.text, 1))
                    self.assertEqual(second.copy, 2)
                    self.assertEqual(second.start, first.end + len(decoys.SEPARATOR))

    def test_each_position_holds_its_variant(self):
        for query in ("Lorem", "a.c", "123", " "):
            got = layout(query)
            for decoy_set in (got.prev, got.current, got.next):
                for placed in decoy_set.variants:
                    self.assertEqual(got.text[placed.start:placed.end],
                                     placed.text, (query, placed))

    def test_the_sentinel_is_the_query_twice_at_the_end_of_the_prev_set(self):
        got = layout("Lorem")
        self.assertEqual(got.sentinel, got.prev.variants[-2:])
        self.assertEqual([(p.name, p.text, p.copy) for p in got.sentinel],
                         [("sentinel", "Lorem", 1), ("sentinel", "Lorem", 2)])

    def test_a_regex_s_sentinel_has_its_witness_twice_in_front(self):
        got = layout("a.c")
        self.assertEqual(got.sentinel, got.prev.variants[-4:])
        self.assertEqual([(p.name, p.text, p.copy) for p in got.sentinel],
                         [("mutated sentinel", "axc", 1),
                          ("mutated sentinel", "axc", 2),
                          ("sentinel", "a.c", 1), ("sentinel", "a.c", 2)])
        self.assertEqual(len(got.current.variants), len(got.prev.variants) - 4)
        self.assertNotIn("sentinel", [p.name for p in got.next.variants])

    def test_no_decoys_is_an_empty_suffix(self):
        for query in ("", "a\nb"):
            got = layout(query)
            self.assertEqual(got.text, "")
            self.assertEqual(got.sentinel, ())
            self.assertEqual(got.current.variants, ())


class TestClassify(unittest.TestCase):

    def setUp(self):
        self.layout = layout("Lorem")

    def where(self, a, b):
        return classify(self.layout, (a, b))

    def test_every_prev_variant_copy_and_the_sentinel(self):
        self.assertEqual(self.where(2, 9), (PREV, "flipped glued", 1))
        self.assertEqual(self.where(3, 8), (PREV, "flipped glued", 1))
        self.assertEqual(self.where(11, 18), (PREV, "flipped glued", 2))
        self.assertEqual(self.where(20, 25), (PREV, "flipped", 1))
        self.assertEqual(self.where(34, 41), (PREV, "glued", 1))
        self.assertEqual(self.where(63, 64), (PREV, "exact", 2))
        self.assertEqual(self.where(66, 71), (SENTINEL, "sentinel", 1))
        self.assertEqual(self.where(73, 78), (SENTINEL, "sentinel", 2))

    def test_a_witness_copy_in_the_sentinel_is_the_sentinel(self):
        got = layout("a.c")
        first = got.sentinel[0]
        self.assertEqual(classify(got, (first.start, first.end)),
                         (SENTINEL, "mutated sentinel", 1))

    def test_the_current_and_next_sets(self):
        self.assertEqual(self.where(80, 87), (CURRENT, "flipped glued", 1))
        self.assertEqual(self.where(141, 142), (CURRENT, "exact", 2))
        self.assertEqual(self.where(144, 151), (NEXT, "flipped glued", 1))
        self.assertEqual(self.where(201, 206), (NEXT, "exact", 2))

    def test_a_reversed_landing_is_placed_by_its_first_character(self):
        self.assertEqual(self.where(78, 73), (SENTINEL, "sentinel", 2))
        self.assertEqual(self.where(52, 90), (PREV, "exact", 1))

    def test_the_host_space(self):
        self.assertEqual(self.where(-1, 0), (HOST_SPACE, None, None))
        self.assertEqual(self.where(206, -1), (HOST_SPACE, None, None))

    def test_the_separators_and_beyond_are_nowhere(self):
        for begin in (0, 1, 9, 10, 18, 19, 64, 65, 71, 72, 78, 79, 142, 143,
                      206, 207, -2):
            self.assertEqual(self.where(begin, begin + 1), (NOWHERE, None, None),
                             begin)


class TestTheStandIn(unittest.TestCase):
    """The fixture's own fidelity, where it copies a measured quirk."""

    def test_literal_with_whole_word_matches_nothing(self):
        find = view_find("  lorem  ")
        self.assertIsNone(find("lorem", 0, FindCall(True, True, True, False, True)))
        self.assertEqual(find("lorem", 0, FindCall(False, True, True, False, True)),
                         (2, 7))

    def test_reverse_and_wrap(self):
        find = view_find("ab ab ab")
        self.assertEqual(find("ab", 5, FindCall(True, False, False, True, True)), (3, 5))
        self.assertEqual(find("ab", 1, FindCall(True, False, False, True, True)), (6, 8))
        self.assertIsNone(find("ab", 1, FindCall(True, False, False, True, False)))
        self.assertEqual(find("ab", 7, FindCall(True, False, False, False, True)), (0, 2))


class TestReproduce(unittest.TestCase):

    def test_a_toggle_s_landing_names_the_combinations_that_make_it(self):
        scene = Scene("Lorem")
        landing = scene.lands(Flags(case=True), scene.suffix_start)
        self.assertEqual(scene.where(landing), (PREV, "glued", 1))
        got = reproduce(scene.find, "Lorem", landing, [(scene.suffix_start, False)])
        # Case-sensitive and partial; regex or literal cannot be told for a
        # query with no metacharacters.
        self.assertEqual(got, [toggles(False, False, False), toggles(True, False, False)])

    def test_literal_whole_word_runs_as_an_escaped_regex(self):
        """Rule 6's quirk. Only literal, any case and whole word land on
        `A.C`: regex hits the mutated family, partial the glued copy."""
        scene = Scene("a.c")
        landing = scene.lands(Flags(regex=False, case=False, whole_word=True),
                              scene.suffix_start)
        self.assertEqual(scene.where(landing), (PREV, "flipped", 1))
        self.assertEqual(reproduce(scene.find, "a.c", landing,
                                   [(scene.suffix_start, False)]),
                         [toggles(True, True, True)])

    def test_a_region_no_search_makes_is_reproduced_by_nothing(self):
        scene = Scene("Lorem")
        every = [start for kind in starts(scene.layout, scene.suffix_start,
                                          scene.suffix_start).values()
                 for start in kind]
        self.assertEqual(reproduce(scene.find, "Lorem",
                                   (scene.current_start, scene.current_end),
                                   every), [])


class TestStarts(unittest.TestCase):

    def test_the_measured_starts(self):
        got = starts(layout("Lorem"), 3, origin=3, last_landing=(24, 31))
        self.assertEqual(got, {
            "next": [(145, False)],                   # current set's end
            "prev": [(83, True)],                     # its start, backward
            "prev end": [(145, True)],                # its end, backward
            "research": [(3, False), (83, False), (0, False)],
            "next on": [(31, False)],                 # round 9
            "prev on": [(24, True)],
            "typed": [(3, False), (24, False)],       # origin; last landing
        })

    def test_without_an_origin_or_a_last_landing(self):
        got = starts(layout("Lorem"), 3)
        self.assertEqual(got["typed"], [])
        self.assertEqual(got["next on"], [])
        self.assertEqual(got["research"], [(83, False), (0, False)])


class TestClosedPanelFindPrev(unittest.TestCase):
    """The Find menu's Find Previous with the panel closed: the caret sits
    at the current set's end, and the search lands on its last copy. It is
    a step back, and it lands in the current set, so the options stay
    (review of 2026-09-13; it used to be read as a stray every time)."""

    def test_it_decodes_as_prev_and_keeps_the_options(self):
        scene = Scene("Lorem")
        stored = Flags(case=True)
        landing = scene.lands(PLAIN, scene.current_end, reverse=True)
        self.assertEqual(scene.where(landing).area, CURRENT)
        got = decide(scene.find, scene.layout, scene.suffix_start,
                     [landing], stored, caret=True)
        self.assertEqual(got.verb, "prev")
        self.assertFalse(got.stray)
        self.assertEqual(got.flags, stored)
        # And no anomaly: step 6 reads those as "In selection".
        self.assertFalse(got.anomaly)

    def test_and_so_from_a_key_s_find_prev(self):
        scene = Scene("Lorem")
        landing = scene.lands(PLAIN, scene.current_end, reverse=True)
        got = decide(scene.find, scene.layout, scene.suffix_start,
                     [landing], PLAIN, command="find_prev", caret=True)
        self.assertEqual((got.verb, got.anomaly), ("prev", False))

    def test_in_selection_find_prev_from_the_park_stays_an_anomaly(self):
        """With the park up, In Selection's Find Prev searches backward
        inside the current set and lands on its LAST copy -- where the
        closed panel's caret search lands too. Only the caret tells them
        apart (review of 2026-09-13, X3)."""
        scene = Scene("Lorem")
        stored = Flags(case=True)
        last = scene.lands(PLAIN, scene.current_end, reverse=True)
        self.assertEqual(scene.where(last).area, CURRENT)
        for command in ("find_prev", None):
            got = decide(scene.find, scene.layout, scene.suffix_start,
                         [last], stored, command=command)
            self.assertEqual((got.verb, got.anomaly, got.flags),
                             ("prev", True, stored), "%s: %r" % (command, got))

    def test_the_last_copies_of_every_variant_alike(self):
        """Not only the last copy of all: each variant's second copy in the
        current set, reached backward from the end under the options that
        stop there, reads the same -- a plain step from a caret, In
        Selection's from the park."""
        scene = Scene("Lorem")
        for flags in EVERY_OPTION:
            landing = scene.lands(flags, scene.current_end, reverse=True)
            if landing is None or scene.where(landing).area != CURRENT:
                continue
            with_caret = decide(scene.find, scene.layout, scene.suffix_start,
                                [landing], flags, caret=True)
            from_park = decide(scene.find, scene.layout, scene.suffix_start,
                               [landing], flags)
            self.assertEqual((with_caret.verb, with_caret.anomaly),
                             ("prev", False), "%r: %r" % (flags, with_caret))
            self.assertEqual((from_park.verb, from_park.anomaly),
                             ("prev", True), "%r: %r" % (flags, from_park))

    def test_but_a_current_set_landing_it_does_not_make_is_an_anomaly(self):
        """In selection lands on the current set's FIRST copies (round
        21); the caret's search never does."""
        scene = Scene("Lorem")
        first = scene.at(scene.layout.current.variants[0])
        got = decide(scene.find, scene.layout, scene.suffix_start, [first],
                     PLAIN, typed=False)
        self.assertTrue(got.anomaly or got.stray, got)


class TestLandings(unittest.TestCase):

    def test_find_from_the_park_lands_in_the_next_set_whatever_the_toggles(
            self):
        scene = Scene("Lorem")
        found = decoys.landings(scene.find, "Lorem",
                                [(scene.current_end, False)])
        self.assertTrue(found)
        for landing in found:
            self.assertEqual(scene.where(landing).area, NEXT)
        # One per toggle set that tells the variants apart: the flipped,
        # glued and exact first copies.
        self.assertIn(scene.lands(PLAIN, scene.current_end), found)
        self.assertIn(scene.lands(Flags(case=True, whole_word=True),
                                  scene.current_end), found)


class TestClosest(unittest.TestCase):

    def test_a_case_toggle_leaves_regex_alone(self):
        """The probe took the first reproducing combination, and its list
        starts with regex: a case toggle switched regex on."""
        got, _ = closest(PLAIN, [toggles(False, False, False),
                                 toggles(True, False, False)])
        self.assertEqual(got, Flags(regex=False, case=True, whole_word=False))

    def test_what_the_landing_cannot_tell_stays(self):
        """`123` has no case: whole word on reads, case stays as stored."""
        scene = Scene("123")
        landing = scene.lands(Flags(case=True, whole_word=True), scene.suffix_start)
        self.assertEqual(scene.where(landing), (PREV, "exact", 1))
        found = reproduce(scene.find, "123", landing, [(scene.suffix_start, False)])
        self.assertEqual(len(found), 4)
        for stored_case in (True, False):
            got, _ = closest(Flags(case=stored_case), found)
            self.assertEqual(got, Flags(regex=False, case=stored_case,
                                        whole_word=True))

    def test_equally_close_combinations_keep_the_stored_options(self):
        stored = Flags(regex=False, case=False, whole_word=False)
        got, note = closest(stored, [toggles(False, True, False),   # regex on
                                     toggles(True, False, False)])  # case on
        self.assertEqual(got, stored)
        self.assertIn("equally", note)

    def test_nothing_reproduced_keeps_the_stored_options(self):
        stored = Flags(regex=True)
        self.assertEqual(closest(stored, [])[0], stored)


class TestDecide(unittest.TestCase):
    """The handler's table, row by row, in the probe's order."""

    def setUp(self):
        self.scene = Scene("Lorem")

    def test_a_toggle_from_every_start_reads_its_options(self):
        """D1 (F-OPT, design rev 2.3 section 7). Round 10: a toggle's
        re-search lands on the first prev-set variant matching the new
        options. Its start, INFERRED from the dev rig's landings (rule S):
        the suffix's first character after a keystroke's re-lay on the
        host's own line; an earlier line's start after the host moved on;
        past the suffix's end after it moved back (Wrap on). Rule 1's origin
        is the same point in each (the wiring's moved()). Every stored
        state, every flip, ON and OFF, with the `last_landing` the wiring
        would pass: the keystroke's prev-set landing, or the Find button's
        next-set landing. Every bit the query's family can show is read;
        regex for a query without metacharacters is the known limit and is
        not asserted. `q` is the glue letter's own query, `groß` has a
        letter with no one-character other case (review of 2026-09-13)."""
        for query in ("Lorem", "q", "groß", "the", "t.e", "a.c", "colou?r",
                      r"\d+ px"):
            scene = Scene(query)
            shows = _bits_shown(query)
            for stored in EVERY_OPTION:
                for flag in ("case", "whole_word", "regex"):
                    new = stored._replace(**{flag: not getattr(stored, flag)})
                    for start in (scene.suffix_start, scene.line_start - 1,
                                  scene.suffix_end + 1):
                        landing = scene.lands(new, start)
                        if start == scene.suffix_start and not new.regex \
                                and query in ("Lorem", "q", "groß"):
                            name = dict((f, n) for f, n in FIRST_PREV_HIT)[
                                new._replace(regex=False)]
                            self.assertEqual(scene.where(landing),
                                             (PREV, name, 1), query)
                        for last in (scene.lands(stored, scene.suffix_start),
                                     scene.lands(stored, scene.current_end)):
                            got = scene.decide([landing], stored, origin=start,
                                               last_landing=last)
                            why = (query, stored, flag, start, last, got.reason)
                            self.assertEqual((got.verb, got.stray, got.anomaly),
                                             ("research", False, False), why)
                            for bit in shows:
                                self.assertEqual(getattr(got.flags, bit),
                                                 getattr(new, bit), why)

    def test_a_start_carried_into_the_current_set_cannot_tell_whole_word(self):
        """D2, a characterization (F-OPT): why the start has to leave the
        suffix. For `the` laid in place after `th`, the start le-rig6's
        landings imply (rule A, INFERRED: `th`'s park begin carried by the
        length change, rel 76) is inside the current set, and whole word ON
        and all off land on the same span from it; from the suffix's first
        character they do not. A layout change that makes this fail takes
        P1's reason away: look at the design again."""
        scene = Scene("the")
        carried = scene.suffix_start + 76
        self.assertEqual(scene.where((carried, carried + 1)).area, CURRENT)
        self.assertEqual(scene.lands(Flags(whole_word=True), carried),
                         scene.lands(PLAIN, carried))
        self.assertNotEqual(scene.lands(Flags(whole_word=True),
                                        scene.suffix_start),
                            scene.lands(PLAIN, scene.suffix_start))

    def test_find_prev_lands_on_the_sentinel_s_last_copy(self):
        scene = self.scene
        for stored, _ in FIRST_PREV_HIT:
            landing = scene.lands(stored, scene.current_start, reverse=True)
            self.assertEqual(scene.where(landing), (SENTINEL, "sentinel", 2))
            got = scene.decide([landing], stored)
            self.assertEqual((got.verb, got.flags, got.stray, got.continued),
                             ("prev", stored, False, False))

    def test_find_lands_in_the_next_set_and_reads_the_options(self):
        """What the calibration landing rests on: a Find reads them too."""
        scene = self.scene
        truth = Flags(case=True, whole_word=True)
        landing = scene.lands(truth, scene.current_end)
        self.assertEqual(scene.where(landing), (NEXT, "exact", 1))
        for command in (None, "find_next"):
            got = scene.decide([landing], PLAIN, command=command)
            self.assertEqual((got.verb, got.flags, got.stray, got.continued),
                             ("next", truth, False, False))

    def test_a_key_decides_the_verb_wherever_it_landed(self):
        scene = self.scene
        in_prev = scene.at(scene.layout.prev.variants[0])
        in_next = scene.at(scene.layout.next.variants[0])
        self.assertEqual(scene.decide([in_prev], PLAIN, command="find_next").verb, "next")
        self.assertEqual(scene.decide([in_next], PLAIN, command="find_prev").verb, "prev")
        self.assertEqual(scene.decide([in_next], PLAIN, command="find_all").verb, "all")
        self.assertEqual(scene.decide([in_next], PLAIN, command="find_prev",
                                      typed=True).verb, "prev")

    def test_several_regions_are_find_all(self):
        scene = self.scene
        regions = [scene.at(p) for p in scene.layout.next.variants]
        stored = Flags(regex=True, case=True)
        for typed in (False, True):
            got = scene.decide(regions, stored, typed=typed)
            self.assertEqual((got.verb, got.flags, got.stray), ("all", stored, False))

    def test_a_keystroke_makes_a_research_wherever_it_landed(self):
        scene = self.scene
        in_next = scene.at(scene.layout.next.variants[4])
        sentinel = scene.at(scene.layout.sentinel[0])
        for landing in (in_next, sentinel):
            got = scene.decide([landing], PLAIN, typed=True)
            self.assertEqual((got.verb, got.stray, got.continued),
                             ("research", False, False))

    def test_a_typed_landing_from_a_given_previous_hit_keeps_the_options(self):
        """Step 0 item 9, round 2: the same match grows from the last
        landing's start. From the origin alone this landing would read case
        and whole word, which nobody set.

        The last landing is GIVEN here, not produced: after a keystroke the
        wiring passes its own landing moved through the re-lay, and a later
        keystroke starts at the suffix's first character (INFERRED, rule S;
        le-rig8 S0-A). Kept: decide() still takes the "typed" start from
        the last landing, and this pins what it reads from there."""
        scene = self.scene
        previous = scene.at(scene.layout.prev.variants[6])     # prev "exact", 1
        landing = scene.lands(PLAIN, previous[0])
        self.assertEqual(landing, previous)
        got = scene.decide([landing], PLAIN, typed=True, last_landing=previous)
        self.assertEqual((got.verb, got.flags), ("research", PLAIN))

    def test_a_key_s_landing_going_on_from_sublime_s_last_landing(self):
        """Round 9, with a key's name: the verb comes from the name, and the
        options from the search going on from the last landing."""
        scene = self.scene
        last = scene.at(scene.layout.prev.variants[0])
        landing = scene.lands(PLAIN, last[1])
        self.assertEqual(scene.where(landing), (PREV, "flipped glued", 2))
        got = scene.decide([landing], Flags(case=True), command="find_next",
                           last_landing=last)
        self.assertEqual((got.verb, got.flags, got.continued), ("next", PLAIN, True))

    def test_a_key_s_landing_asks_the_going_on_starts_once(self):
        """Eight finds from the park, eight going on; not sixteen going on."""
        scene = self.scene
        last = scene.at(scene.layout.prev.variants[0])
        landing = scene.lands(PLAIN, last[1])
        calls = []

        def counting(pattern, start, call):
            calls.append(start)
            return scene.find(pattern, start, call)
        decide(counting, scene.layout, scene.suffix_start, [landing], PLAIN,
               command="find_next", origin=scene.suffix_start, last_landing=last)
        self.assertEqual(len(calls), 16)

    def test_a_landing_in_the_current_set_never_writes_the_options(self):
        """What can land in the current set is a search whose start does not
        tell the options apart. Measured: this row's own case, round 21
        (step 0 item 24): with In selection on, a toggle's re-search stays
        inside the parked current set. Also round 9's searches going on,
        and Find Prev from the current set's end. A toggle after a save's
        relay landed here too (le-rig8 S0-SAVE(b), S0-D7w); since fopt-save the
        relay shows the panel again, which takes the start back (INFERRED;
        the rig's R-SAVE measures it; PLAN, F-OPT, the save). It
        reproduces, so it is handled as a re-search
        and flagged -- and the options stay, even though the landing would
        read case-sensitive. Since the suffix is laid by insert-then-erase
        a keystroke's landing is not expected here (le-rig8 S0-A)."""
        scene = self.scene
        landing = scene.lands(Flags(case=True), scene.current_start)
        self.assertEqual(scene.where(landing), (CURRENT, "glued", 1))
        for extra in ({}, {"typed": True}, {"command": "find_next"}):
            got = scene.decide([landing], PLAIN, **extra)
            self.assertEqual(got.flags, PLAIN, extra)
            self.assertFalse(got.stray, extra)
        self.assertEqual(scene.decide([landing], PLAIN).verb, "research")

    def test_a_press_landing_in_the_current_set_is_an_anomaly(self):
        """A toggle's re-search, a button or a key's find kept inside the
        park: what the wiring says "In selection" on (2026-09-23)."""
        scene = self.scene
        landing = scene.lands(Flags(case=True), scene.current_start)
        for extra in ({}, {"command": "find_next"},
                      {"command": "find_next", "typed": True}):
            got = scene.decide([landing], PLAIN, **extra)
            self.assertEqual((got.anomaly, got.typed_park), (True, False),
                             extra)

    def test_a_keystroke_s_landing_in_the_current_set_is_no_anomaly(self):
        """While the suffix was replaced in place, every keystroke after the
        first landed in the current set with In Selection off -- the second
        copy of a variant as well as the first (the dev rig, 2026-11-13,
        4213 and 4215) -- and the bar said "the search stayed inside the
        selection" on every query of two letters or more. Since it is laid
        by insert-then-erase none is expected there (le-rig8 S0-A), and
        this row is kept as the guard's: a keystroke's landing there is
        find-as-you-type's own, a re-search, the options kept, no anomaly,
        and no start that could predict it (`predicted` None, which tells
        the wiring rule 1 cannot judge it)."""
        scene = self.scene
        for placed in scene.layout.current.variants:
            landing = scene.at(placed)
            for stored in (PLAIN, Flags(case=True), Flags(whole_word=True)):
                got = scene.decide([landing], stored, typed=True,
                                   origin=scene.suffix_start,
                                   last_landing=(scene.suffix_start,
                                                 scene.suffix_start))
                self.assertEqual(
                    (got.verb, got.flags, got.stray, got.anomaly,
                     got.predicted, got.continued, got.typed_park),
                    ("research", stored, False, False, None, False, True),
                    (placed, stored))

    def test_a_keystroke_s_landing_elsewhere_is_read_as_before(self):
        """Only the current set changed: a typed landing in the prev set
        still reads the options and says whether rule 1 predicts it."""
        scene = self.scene
        landing = scene.lands(Flags(case=True), scene.suffix_start)
        self.assertEqual(scene.where(landing)[0], PREV)
        got = scene.decide([landing], PLAIN, typed=True,
                           origin=scene.suffix_start)
        self.assertEqual((got.verb, got.flags, got.anomaly, got.predicted,
                          got.typed_park),
                         ("research", Flags(case=True), False, True, False))

    def test_a_space_on_the_host_space_tells_no_options(self):
        """What is left of rule 9: a re-search from the buffer's start
        reaches the host space. For a space every combination lands there,
        so the stored options stand."""
        scene = Scene(" ")
        stored = Flags(regex=True, whole_word=True)
        landing = scene.lands(stored, 0)
        self.assertEqual(landing, (scene.line_start, scene.suffix_start))
        self.assertEqual(scene.where(landing), (HOST_SPACE, None, None))
        got = scene.decide([landing], stored)
        self.assertEqual((got.verb, got.flags, got.stray, got.anomaly),
                         ("research", stored, False, False))

    def test_a_regex_on_the_host_space_reads_the_options(self):
        """Not only a space query gets there: regex `.` from the buffer's
        start matches the host space, and literal `.` does not, so the
        landing reads regex (the old "every toggle agrees" guard kept it
        literal; review of 2026-09-13)."""
        scene = Scene(".")
        landing = scene.lands(Flags(regex=True), 0)
        self.assertEqual(scene.where(landing), (HOST_SPACE, None, None))
        got = scene.decide([landing], PLAIN)
        self.assertEqual((got.verb, got.flags, got.stray),
                         ("research", Flags(regex=True), False))

    def test_outside_the_decoys_is_stray(self):
        scene = self.scene
        separator = (scene.suffix_start, scene.suffix_start + 1)
        got = scene.decide([separator], PLAIN)
        self.assertEqual((got.verb, got.stray), (None, True))

    def test_no_decoys_decide_nothing(self):
        """Not even a key: with no suffix, nothing Sublime did can be read."""
        scene = Scene("")
        self.assertTrue(scene.decide([(2, 3)], PLAIN, command="find_next").stray)

    def test_a_keystroke_with_no_origin_reads_from_the_research_starts(self):
        """The probe's fallback: with neither rule 1's origin nor a previous
        hit, a typed landing is read like a toggle's."""
        scene = self.scene
        truth = Flags(case=True, whole_word=True)
        landing = scene.lands(truth, 0)
        got = scene.decide([landing], PLAIN, typed=True, origin=None)
        self.assertEqual((got.verb, got.flags), ("research", truth))


class TestRegexMode(unittest.TestCase):
    """A regex need not match its own text; the sentinel's witness copies
    keep Find Prev in the sentinel (review of 2026-09-13)."""

    def test_every_combination_s_last_prev_set_match_is_in_the_sentinel(self):
        for query in ("Lorem", "123", "q", "groß", "a.c") + SELF_MISSING:
            scene = Scene(query)
            for options in EVERY_OPTION:
                landing = scene.lands(options, scene.current_start, reverse=True)
                self.assertEqual(scene.where(landing).area, SENTINEL,
                                 (query, options))

    def test_find_prev_then_a_toggle(self):
        """Find Prev landed on "mutated exact" copy 2, and whole word on
        then landed on its copy 1, which Find Prev going on made too: the
        toggle was read as `prev`, the options unchanged."""
        for query in SELF_MISSING:
            scene = Scene(query)
            for stored in (Flags(regex=True), Flags(regex=True, case=True),
                           Flags(regex=True, whole_word=True)):
                found = scene.lands(stored, scene.current_start, reverse=True)
                got = scene.decide([found], stored)
                self.assertEqual((scene.where(found).area, got.verb, got.continued),
                                 (SENTINEL, "prev", False), (query, stored))
                toggled = stored._replace(whole_word=not stored.whole_word)
                landing = scene.lands(toggled, scene.suffix_start)
                got = scene.decide([landing], stored, last_landing=found)
                self.assertEqual((got.verb, got.flags, got.continued),
                                 ("research", toggled, False), (query, stored))


class TestNoVariant(unittest.TestCase):
    """A landing that begins in no variant says what it was only by the
    kind of search that makes it (review of 2026-09-13)."""

    def test_a_query_of_spaces_decodes_every_button(self):
        for query in (" ", "  "):
            scene = Scene(query)
            for verb, start, reverse in (("research", scene.suffix_start, False),
                                         ("next", scene.current_end, False),
                                         ("prev", scene.current_start, True)):
                landing = scene.lands(PLAIN, start, reverse)
                self.assertEqual(scene.where(landing).area, NOWHERE, (query, verb))
                got = scene.decide([landing], PLAIN)
                self.assertEqual((got.verb, got.stray), (verb, False), (query, verb))

    def test_a_regex_that_takes_in_a_separator_reads_its_options(self):
        for query, new in ((".*lorem", Flags(regex=True)),
                           (r"\s*lorem", Flags(regex=True, whole_word=True))):
            scene = Scene(query)
            landing = scene.lands(new, scene.suffix_start)
            self.assertEqual(scene.where(landing).area, NOWHERE, query)
            got = scene.decide([landing], PLAIN)
            self.assertEqual((got.verb, got.flags, got.stray),
                             ("research", new, False), query)

    def test_a_separator_landing_two_kinds_of_search_make_is_stray(self):
        """After a landing on the host space, Find going on from its end and
        a toggle from the origin both land on the first separator."""
        scene = Scene(" ")
        landing = (scene.suffix_start, scene.suffix_start + 1)
        got = scene.decide([landing], PLAIN,
                           last_landing=(scene.line_start, scene.suffix_start))
        self.assertEqual((got.verb, got.stray), (None, True))


class TestButtonsGoingOn(unittest.TestCase):
    """Round 9: Find and Find Prev sometimes go on from Sublime's own last
    landing. A button sends no name, so these are decided by position: a
    second copy only such a search reaches (his doubling, 2026-09-13)."""

    def setUp(self):
        self.scene = Scene("Lorem")

    def test_find_after_a_toggle_s_landing(self):
        scene = self.scene
        toggled = scene.lands(PLAIN, scene.suffix_start)
        self.assertEqual(scene.where(toggled), (PREV, "flipped glued", 1))
        found = scene.lands(PLAIN, toggled[1])
        self.assertEqual(scene.where(found), (PREV, "flipped glued", 2))
        got = scene.decide([found], PLAIN, last_landing=toggled)
        self.assertEqual((got.verb, got.flags, got.stray, got.continued),
                         ("next", PLAIN, False, True))

    def test_find_prev_three_times(self):
        scene = self.scene
        first = scene.lands(PLAIN, scene.current_start, reverse=True)
        self.assertEqual(scene.where(first), (SENTINEL, "sentinel", 2))
        got = scene.decide([first], PLAIN)
        self.assertEqual((got.verb, got.continued), ("prev", False))
        second = scene.lands(PLAIN, first[0], reverse=True)
        self.assertEqual(scene.where(second), (SENTINEL, "sentinel", 1))
        third = scene.lands(PLAIN, second[0], reverse=True)
        self.assertEqual(scene.where(third), (PREV, "exact", 2))
        for landing, last in ((second, first), (third, second)):
            got = scene.decide([landing], PLAIN, last_landing=last)
            self.assertEqual((got.verb, got.flags, got.stray, got.continued),
                             ("prev", PLAIN, False, True), landing)

    def test_find_going_on_onto_the_sentinel_s_first_copy(self):
        """The prev set's last variant, then Find going on: the sentinel's
        FIRST copy is Find, where its last is Find Prev."""
        scene = self.scene
        last = scene.at(scene.layout.prev.variants[7])          # exact, 2
        landing = scene.lands(PLAIN, last[1])
        self.assertEqual(scene.where(landing), (SENTINEL, "sentinel", 1))
        got = scene.decide([landing], PLAIN, last_landing=last)
        self.assertEqual((got.verb, got.continued), ("next", True))

    def test_whole_word_on_right_after_a_toggle_s_landing_is_a_toggle(self):
        """Without the doubling, Find going on from "flipped glued" landed
        on "flipped", exactly where this toggle lands."""
        scene = self.scene
        toggled = scene.lands(PLAIN, scene.suffix_start)
        landing = scene.lands(Flags(whole_word=True), scene.suffix_start)
        got = scene.decide([landing], PLAIN, last_landing=toggled)
        self.assertEqual((got.verb, got.flags, got.continued),
                         ("research", Flags(whole_word=True), False))

    def test_a_toggle_after_a_landing_is_still_a_toggle(self):
        scene = self.scene
        toggled = scene.lands(PLAIN, scene.suffix_start)
        landing = scene.lands(Flags(case=True), scene.suffix_start)
        got = scene.decide([landing], PLAIN, last_landing=toggled)
        self.assertEqual((got.verb, got.flags), ("research", Flags(case=True)))

    def test_the_three_press_chain_goes_on(self):
        """Toggle -> a first copy, Find going on -> its second copy, Find
        going on again -> the next variant's FIRST copy, where a toggle can
        land too. The stored options explain it as Find, not as a toggle."""
        scene = self.scene
        toggled = scene.lands(PLAIN, scene.suffix_start)
        second = scene.lands(PLAIN, toggled[1])
        third = scene.lands(PLAIN, second[1])
        self.assertEqual(scene.where(third), (PREV, "flipped", 1))
        got = scene.decide([third], PLAIN, last_landing=second)
        self.assertEqual((got.verb, got.flags, got.continued), ("next", PLAIN, True))

    def test_a_re_search_with_the_stored_options_stays_a_toggle(self):
        """When the stored options explain the landing both ways, the
        table's own reading stands. The last landing is given, to make
        the two coincide."""
        scene = self.scene
        landing = scene.lands(PLAIN, scene.suffix_start)
        got = scene.decide([landing], PLAIN,
                           last_landing=(scene.line_start, scene.suffix_start))
        self.assertEqual((got.verb, got.flags, got.continued),
                         ("research", PLAIN, False))

    def test_whole_word_on_after_the_chain_s_second_press_reads_as_find(self):
        """An admitted residual, pinned so a change to it is deliberate:
        after a landing on a SECOND copy, this landing is a whole-word
        toggle from the origin AND Find going on with the stored options.
        The reading that changes no option wins, so the toggle is missed
        until the next landing reads the options again."""
        scene = self.scene
        toggled = scene.lands(PLAIN, scene.suffix_start)
        second = scene.lands(PLAIN, toggled[1])
        landing = scene.lands(Flags(whole_word=True), scene.suffix_start)
        got = scene.decide([landing], PLAIN, last_landing=second)
        self.assertEqual((got.verb, got.flags, got.continued), ("next", PLAIN, True))

    def test_the_sentinel_s_last_copy_is_find_prev_even_after_its_first(self):
        """An admitted residual, pinned: Find going on from the sentinel's
        first copy lands on its last, where Find Prev from the park lands.
        The table's reading, Find Prev, stands."""
        scene = self.scene
        first, last = scene.layout.sentinel
        landing = scene.lands(PLAIN, scene.at(first)[1])
        self.assertEqual(landing, scene.at(last))
        got = scene.decide([landing], PLAIN, last_landing=scene.at(first))
        self.assertEqual((got.verb, got.continued), ("prev", False))

    def test_find_prev_four_times_reads_as_a_toggle(self):
        """An admitted residual, pinned: with case and whole word stored,
        Find Prev going on through the sentinel's copies and the last
        variant's second copy ends on its first, where a toggle to the
        stored options lands. Read as a re-search."""
        scene = self.scene
        stored = Flags(case=True, whole_word=True)
        last = None
        for _ in range(4):
            landing = scene.lands(stored, scene.current_start if last is None
                                  else last[0], reverse=True)
            got = scene.decide([landing], stored, last_landing=last)
            last = landing
        self.assertEqual(scene.where(landing), (PREV, "exact", 1))
        self.assertEqual((got.verb, got.continued), ("research", False))

    def test_find_going_on_from_the_sentinel_s_last_copy(self):
        """An admitted residual, pinned: it lands on the current set's
        first copy, read as a re-search and flagged."""
        scene = self.scene
        last = scene.at(scene.layout.sentinel[-1])
        landing = scene.lands(PLAIN, last[1])
        self.assertEqual(scene.where(landing), (CURRENT, "flipped glued", 1))
        got = scene.decide([landing], PLAIN, last_landing=last)
        self.assertEqual((got.verb, got.anomaly), ("research", True))


class TestSeveralRegions(unittest.TestCase):

    def test_an_empty_region_among_several_is_a_click(self):
        """Find All selects matches, never a caret: the park plus a
        ctrl+click caret, or two carets, act on nothing."""
        scene = Scene("Lorem")
        park = (scene.current_end, scene.current_start)
        for selection in ([park, (5, 5)], [(5, 5), (9, 9)]):
            got = scene.decide(selection, PLAIN)
            self.assertEqual((got.verb, got.stray), (None, True), selection)


class TestPredicted(unittest.TestCase):
    """Step 6's second fallback signal: a typed landing away from where
    rule 1 predicts it."""

    def setUp(self):
        self.scene = Scene("Lorem")
        self.landing = self.scene.lands(Flags(case=True), 0)

    def test_none_when_not_typed(self):
        self.assertIsNone(self.scene.decide([self.landing], PLAIN).predicted)
        regions = [self.scene.at(p) for p in self.scene.layout.next.variants]
        self.assertIsNone(self.scene.decide(regions, PLAIN, typed=True).predicted)

    def test_true_from_rule_1_s_origin(self):
        got = self.scene.decide([self.landing], PLAIN, typed=True)
        self.assertEqual((got.predicted, got.flags), (True, Flags(case=True)))

    def test_false_when_only_the_research_starts_make_it(self):
        scene = self.scene
        for origin in (scene.current_end, None):
            got = scene.decide([self.landing], PLAIN, typed=True, origin=origin)
            self.assertEqual((got.verb, got.predicted, got.flags),
                             ("research", False, Flags(case=True)), origin)


class TestRule10(unittest.TestCase):

    def setUp(self):
        self.scene = Scene("Lorem")

    def test_an_empty_selection_is_never_a_landing(self):
        scene = self.scene
        for placed in (scene.layout.next.variants[0], scene.layout.sentinel[0],
                       scene.layout.prev.variants[2]):
            point = scene.at(placed)[0] + 1
            got = scene.decide([(point, point)], PLAIN)
            self.assertEqual((got.verb, got.stray, got.flags), (None, True, PLAIN))

    def test_an_empty_selection_is_stray_even_if_a_search_would_make_it(self):
        """The stand-in skips empty matches; a regex like `x*` in Sublime's
        engine might not. Rule 10 does not rest on that: find selects its
        match, so a caret is a click whatever `find` answers."""
        scene = self.scene
        point = scene.at(scene.layout.next.variants[0])[0]
        got = decide(lambda pattern, start, call: (point, point), scene.layout,
                     scene.suffix_start, [(point, point)], PLAIN)
        self.assertEqual((got.verb, got.stray), (None, True))

    def test_a_key_or_a_keystroke_is_not_a_click(self):
        """The probe's order: the verb then rests on the name or the
        keystroke, not on the position."""
        scene = self.scene
        point = scene.at(scene.layout.next.variants[0])[0]
        self.assertEqual(scene.decide([(point, point)], PLAIN,
                                      command="find_next").verb, "next")
        self.assertEqual(scene.decide([(point, point)], PLAIN, typed=True).verb,
                         "research")

    def test_a_click_across_the_fold_is_stray(self):
        """Round 21: a double-click selected from the line's start to the
        fold's end, a triple-click the whole line. Both begin on the host
        space, and no search makes either."""
        scene = self.scene
        for selection in ((scene.line_start, scene.suffix_end),
                          (scene.suffix_end, scene.line_start),
                          (scene.line_start, scene.suffix_end + 1)):
            self.assertEqual(scene.where(selection), (HOST_SPACE, None, None))
            got = scene.decide([selection], PLAIN)
            self.assertEqual((got.verb, got.stray), (None, True), selection)

    def test_an_unreproducible_current_set_landing_is_stray(self):
        scene = self.scene
        got = scene.decide([(scene.current_start, scene.current_end)], PLAIN)
        self.assertEqual((got.verb, got.stray, got.anomaly), (None, True, False))

    def test_every_area_needs_reproduction_without_a_key(self):
        """Rule 10 as PLAN.md writes it, for any area: a selection over the
        whole next set, or the whole prev set, is made by no search. With a
        key's name, the verb does not rest on the position."""
        scene = self.scene
        whole_next = (scene.suffix_start + scene.layout.next.start,
                      scene.suffix_end)
        whole_prev = (scene.suffix_start + scene.layout.prev.start,
                      scene.suffix_start + scene.layout.prev.end)
        for selection in (whole_next, whole_prev):
            got = scene.decide([selection], Flags(regex=True))
            self.assertEqual((got.verb, got.stray), (None, True), selection)
        got = scene.decide([whole_next], Flags(regex=True), command="find_next")
        self.assertEqual((got.verb, got.flags, got.stray),
                         ("next", Flags(regex=True), False))


class TestOrigin(unittest.TestCase):

    def test_a_point_through_a_replace(self):
        self.assertEqual(moved(5, 10, 20, 3), 5)            # before
        self.assertEqual(moved(10, 10, 20, 3), 10)          # at the start: stays
        self.assertEqual(moved(15, 10, 20, 3), 10)          # inside
        self.assertEqual(moved(20, 10, 20, 3), 13)          # at the end
        self.assertEqual(moved(25, 10, 20, 3), 18)          # after

    def test_a_point_at_an_insertion_stays_before_it(self):
        self.assertEqual(moved(10, 10, 10, 4), 10)
        self.assertEqual(moved(11, 10, 10, 4), 15)

    def test_none_stays_none(self):
        self.assertIsNone(moved(None, 0, 5, 2))

    def test_moved_against_rule_s_on_every_insertion_and_erase(self):
        """D3 (F-OPT). PdfPane's edits are insertions and erases only: the
        suffix on its own line is laid by inserting the new text after the
        old and erasing the old. moved() equals rule S's map -- INFERRED
        from the dev rig's landings; Sublime's own map is never seen -- on
        every one of them, but at one case: a point exactly at an insertion
        point. moved() keeps it there on purpose (decoys.moved); rule S, as
        le-rig8 S0-D6 corrected it, pushes it past the new text (INFERRED
        from S0-D6's no-landings with Wrap off). That point is rule 1's
        origin at a line start where set_suffix inserts, from which a
        wrap-on search lands as from past the suffix (INFERRED), so no
        wrap-on reading changes. And moved() is not the in-place map: `th`'s
        park (91, 53), carried by the length change into `the`'s suffix,
        goes to (117, 79), where le-rig6's landings put it; moved() sends
        it to the suffix's start."""
        def rule_s(p, a, b, length):
            if p < a or (p == a and a < b):
                return p
            if p == a:
                return p + length               # pushed (S0-D6, INFERRED)
            return max(a, p + length - (b - a))
        for a in range(10):
            for b in range(a, 10):
                for length in (range(1, 8) if a == b else (0,)):
                    for p in range(20):
                        got = moved(p, a, b, length)
                        if p == a == b:
                            self.assertEqual(got, p)
                            self.assertEqual(rule_s(p, a, b, length),
                                             p + length)
                        else:
                            self.assertEqual(got, rule_s(p, a, b, length),
                                             (p, a, b, length))
        th, the = Scene("th"), Scene("the")
        park = (th.current_end, th.current_start)
        self.assertEqual(park, (91, 53))
        a, b, length = th.suffix_start, th.suffix_end, len(the.layout.text)
        self.assertEqual(tuple(rule_s(p, a, b, length) for p in park),
                         (117, 79))
        self.assertEqual(tuple(moved(p, a, b, length) for p in park), (a, a))

    def test_a_keystroke_leaves_the_origin_at_the_suffix_start(self):
        old, new = layout("Lor"), layout("Lorem")
        suffix_start = HOST + 1
        self.assertEqual(moved(suffix_start, suffix_start,
                               suffix_start + len(old.text), len(new.text)),
                         suffix_start)

    def test_the_tracked_origin_reproduces_after_a_page_move(self):
        """Step 0 item 9: the first keystroke after the host moved is
        reproduced from rule 1's origin, tracked through both splices."""
        for old_host, new_host in ((1, 3), (3, 1)):
            before = Scene("Lorem", host=old_host)
            origin = before.suffix_start
            # Step 2's move: the old host's space and suffix go, then
            # " " + text goes in at the new line's start.
            origin = moved(origin, before.line_start, before.suffix_end, 0)
            after = Scene("Lorem", host=new_host)
            origin = moved(origin, after.line_start, after.line_start,
                           1 + len(after.layout.text))
            # The old host line's start, shifted by the insert when the new
            # host line comes before it.
            self.assertEqual(origin, old_host + (0 if new_host > old_host
                                                 else 1 + len(after.layout.text)))
            truth = Flags(case=True, whole_word=True)
            landing = after.lands(truth, origin)
            self.assertEqual(after.where(landing), (PREV, "exact", 1))
            got = after.decide([landing], PLAIN, typed=True, origin=origin)
            self.assertEqual((got.verb, got.flags), ("research", truth))


class TestAfterAKeystroke(unittest.TestCase):
    """F-OPT, D4 and D4b: a keystroke's landing from the suffix's first
    character -- where its search starts once the suffix on its own line is
    laid by insert-then-erase (INFERRED, rule S; measured as landings,
    le-rig8 S0-A) -- reads the panel's options. The routes are a Backspace,
    a mid-word deletion, a same-length change and a paste, each giving the
    query the decoys are laid for; rule 1's origin is that character too
    (moved() keeps it there through the re-lay), and the last landing,
    moved through the re-lay's erase, collapses onto it."""

    QUERIES = ("the", "The", "and", "xyz", "ab", "t.e")

    def finals(self):
        for query in self.QUERIES:
            for final in (query[:-1], query[:1] + query[2:],
                          query[:-1] + ("z" if query[-1] != "z" else "y"),
                          query):
                if final:
                    yield query, final

    def typed(self, final, panel, stored):
        scene = Scene(final)
        s = scene.suffix_start
        landing = scene.lands(panel, s)
        return scene.decide([landing], stored, typed=True, origin=s,
                            last_landing=(s, s))

    def test_with_the_options_stored_it_keeps_them(self):
        """D4: stored == panel. Before F-OPT a deletion of `the`, `The` or
        `and` read case + whole word that nobody set (le-rig4, le-rig6)."""
        for query, final in self.finals():
            for panel in EVERY_OPTION:
                got = self.typed(final, panel, panel)
                self.assertEqual((got.verb, got.stray, got.flags),
                                 ("research", False, panel),
                                 (query, final, panel, got.reason))

    def test_with_other_options_stored_it_reads_the_panel_s(self):
        """D4b: stored != panel, so the next keystroke reads the panel's
        options (section 5 of the design). Every bit the query's family can
        show is read; the bits it cannot show are excluded: regex for every
        final query without metacharacters (`the`, `th`, `te`, `thz`, `The`,
        `Th`, `Te`, `Thz`, `and`, `an`, `ad`, `anz`, `xyz`, `xy`, `xz`,
        `xyy`, `ab`, `a`, `az`, and `t.e`'s mid-word deletion `te`), the
        known limit."""
        for query, final in self.finals():
            shows = _bits_shown(final)
            for panel in EVERY_OPTION:
                for stored in EVERY_OPTION:
                    if stored == panel:
                        continue
                    got = self.typed(final, panel, stored)
                    why = (query, final, panel, stored, got.reason)
                    self.assertEqual((got.verb, got.stray),
                                     ("research", False), why)
                    for bit in shows:
                        self.assertEqual(getattr(got.flags, bit),
                                         getattr(panel, bit), why)


class TestPurity(unittest.TestCase):

    def test_no_sublime_and_no_pdftext_import(self):
        """The options come back through `stored._replace`, so decoys.py
        needs no import from the package at all: it imports the same in
        the plugin host as here."""
        with open(decoys.__file__, encoding="utf-8") as handle:
            source = handle.read()
        self.assertNotIn("import sublime", source)
        self.assertNotIn("pdftext", [line.split()[1] for line in source.splitlines()
                                     if line.startswith(("import ", "from "))])


if __name__ == "__main__":
    unittest.main()

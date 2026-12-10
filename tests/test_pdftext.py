"""Tests for pdftext.py: the text model, matching, and rect arithmetic.

Half of these are pure and half spawn mutool against the fixtures, for the
same reason test_renderer.py does: the failures worth catching are the ones
where the parse is fine and the *coordinates* are wrong, and no synthetic
blob can tell you that a highlight lands on the right glyph of a /Rotate 90
page.

The cross-check that matters most is test_json_and_xml_agree. The design
takes hit counts from the cheap JSON index and rectangles from the XML, on
the assumption that both enumerate the same lines in the same order. If
mutool ever stops guaranteeing that, every highlight silently moves to the
wrong line while the count stays right.
"""

import array
import collections
import json
import os
import re
import sys
import threading
import time
import unittest
import unicodedata
import xml.etree.ElementTree as ET
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "core"))
sys.path.insert(0, os.path.join(HERE, "fixtures"))

import pdftext
from pdftext import (BadPattern, Flags, Hit, Line, Page, candidate_pages,
                     compile_query, fold, for_export, hit_rects,
                     page_numbers, parse_json, parse_xml, scale_rects,
                     search_page)
from test_renderer import (INHERITED, OUTLINE, ROTATED,
                           ROTATED_PAGE, SLIDES, TRUNCATED, UPRIGHT_PAGE,
                           MUPDF, POPPLER, VERIFY, decode_rgb_png,
                           json_objects, needs_mupdf, needs_poppler,
                           verify_manifest)

# The two fixtures with no font in them, kept here rather than in
# test_renderer.py because the text model is the only thing that reads them:
# both are built by tests/fixtures/build-image-fixtures.py.
SCANNED = os.path.join(HERE, "fixtures", "scanned.pdf")
PHOTOGRAPH = os.path.join(HERE, "fixtures", "photograph.pdf")
PICTURES = os.path.join(HERE, "fixtures", "pictures.pdf")


class TestFold(unittest.TestCase):

    def test_case_and_index_map_are_one_to_one(self):
        folded, index_map = fold("AbC")
        self.assertEqual(folded, "abc")
        self.assertEqual(index_map, [0, 1, 2])

    def test_ligature_expands_and_maps_back_to_one_glyph(self):
        """A search for "fi" must highlight the single glyph carrying it."""
        folded, index_map = fold("ﬁne")
        self.assertEqual(folded, "fine")
        self.assertEqual(index_map, [0, 0, 1, 2])

    def test_typographic_characters_match_what_people_type(self):
        self.assertEqual(fold("don’t")[0], "don't")
        self.assertEqual(fold("a—b")[0], "a-b")
        self.assertEqual(fold("“q”")[0], '"q"')

    def test_soft_hyphen_disappears_without_shifting_the_map(self):
        folded, index_map = fold("co­op")
        self.assertEqual(folded, "coop")
        self.assertEqual([index_map[i] for i in range(4)], [0, 1, 3, 4])

    def test_empty(self):
        self.assertEqual(fold(""), ("", []))



class TestExpandLigatures(unittest.TestCase):
    """What copied text does with a ligature: spells it out, and touches
    nothing else. Search folds far more, which is right for matching and
    wrong for a quotation."""

    def test_every_typographic_ligature_is_spelled_out(self):
        self.assertEqual(pdftext.expand_ligatures("ﬀ ﬁ ﬂ ﬃ ﬄ ﬅ ﬆ"),
                         "ff fi fl ffi ffl st st")

    def test_in_a_word_it_reads_as_the_word(self):
        self.assertEqual(
            pdftext.expand_ligatures("deﬁned the ﬂow, oﬃcially"),
            "defined the flow, officially")

    def test_letters_that_are_letters_stay(self):
        """"ß" is German, "æ" and "œ" are Danish and French. Search folds
        them so a reader can type two letters; a copy must not."""
        for word in ("Straße", "Æble", "cœur", "ĳs", "Œuvre"):
            self.assertEqual(pdftext.expand_ligatures(word), word)

    def test_typography_stays_too(self):
        """A copied quotation keeps its quotes and its dashes."""
        text = "„Zitat“ – ‘quote’ — end"
        self.assertEqual(pdftext.expand_ligatures(text), text)

    def test_search_still_folds_all_of_them(self):
        """The copy table was split out of search's, and search must have
        lost nothing in the split."""
        self.assertEqual(pdftext.fold("ﬁ ß æ")[0], "fi ss ae")


def composing_the_ambiguous_pair():
    """Is U+02C6/U+02DC composed today? See pdftext._AMBIGUOUS_IN_OT1 and
    TestTheTwoAmbiguousAccents. Every test that would otherwise have to be
    edited when that one line in pdftext.py changes asks this instead, so
    flipping the answer costs exactly that line and nothing here."""
    return all(ch in pdftext._COMBINING
               for ch in pdftext._AMBIGUOUS_IN_OT1)


class TestCopiedTextIsComposed(unittest.TestCase):
    """What a reader pastes has to be what the page shows.

    Reported from the editor: copying "Größe" out of a PDF pasted
    "Gr¨oße". The backend splits it, not PdfPane -- a pdflatex page set
    without fontenc has no composed "ö" glyph, so TeX draws U+00A8 and then
    "o", and that really is the page's text. Measured 2026-09-23 on mutool
    1.23.10, in lmodern, Computer Modern, Times and Palatino: the accent
    comes BEFORE its letter in all four, and at stext level the two
    characters share one quad. Poppler's pdftotext 24.02.0 reads the same
    page as the base letter followed by a COMBINING mark.

    It is not only the umlaut. Every accent pdflatex has behaves this way,
    and the letter under one is often a dotless i.

    Copy is the only exit that was wrong: search folds the accents away on
    both sides already, a page title and the outline come from the PDF's
    own strings, and a decoy line is built from the reader's query. The
    last test here is the guard on that -- it fails if composing the copy
    half ever moves the search half.
    """

    # The bug as reported, and as mutool hands it over.
    MUTOOL_OT1 = "Die Gr¨oße der Maße in F¨ußen. G¨anse, ¨Uber, ¨Apfel."
    # The same page through Poppler: composed on the wire or not, the
    # combining mark comes after its letter.
    POPPLER_OT1 = "Die Größe der Maße in Füßen. " \
                  "Gänse, Über, Äpfel."
    # What the reader sees, and what the clipboard has to end up with.
    COMPOSED = "Die Größe der Maße in Füßen. Gänse, Über, Äpfel."

    def test_the_three_spellings_really_are_three(self):
        """Pin the premise, because it is invisible.

        All three constants above LOOK the same in an editor and in a
        traceback: a combining U+0308 after its letter renders as the
        umlaut it is. A tool that normalised this file -- or a paste
        through something that composes -- would collapse two of them into
        the third and leave every test below passing on nothing.
        """
        self.assertIn("¨", self.MUTOOL_OT1)        # standalone
        self.assertIn("̈", self.POPPLER_OT1)       # combining
        self.assertNotIn("¨", self.POPPLER_OT1)
        self.assertNotIn("̈", self.COMPOSED)
        self.assertNotIn("¨", self.COMPOSED)
        self.assertEqual(len({self.MUTOOL_OT1, self.POPPLER_OT1,
                              self.COMPOSED}), 3)

    def test_the_standalone_accent_goes_back_on_its_letter(self):
        self.assertEqual(for_export(self.MUTOOL_OT1), self.COMPOSED)

    def test_the_decomposed_spelling_composes(self):
        """The other backend's spelling of the same page. NFC does this
        one; step 2 leaves it alone because U+0308 is not U+00A8."""
        self.assertEqual(for_export(self.POPPLER_OT1), self.COMPOSED)

    def test_text_that_is_already_composed_is_untouched(self):
        self.assertEqual(for_export(self.COMPOSED), self.COMPOSED)

    def test_every_accent_pdflatex_emits_is_put_back(self):
        """The ten settled accents, from the OT1 probe of 2026-09-23,
        plus the ogonek -- which OT1 cannot set (\\k is undefined
        there) and which only this test covers.

        Two accents are NOT here. "`a" is absent because OT1 sets the
        grave and a literal backtick as the same U+0060. U+02C6 and
        U+02DC are absent because the answer for them is an open
        choice, and TestTheTwoAmbiguousAccents holds both sides of it.
        """
        self.assertEqual(
            for_export("caf´e na¨ıve Fran¸cois, "
                       "ˇs ¯a ˙z ˘a ˝o ˚a ˛a"),
            "café naïve François, š ā ż ă ő å ą")

    def test_the_table_covers_every_accent_search_drops(self):
        """_ACCENTS is search's list and _COMBINING is copy's. An accent
        added to the first and forgotten in the second would be dropped by
        search and pasted raw, which is the bug this fixes, one character
        at a time. The two of _AMBIGUOUS_IN_OT1 are the exception, and only
        because there is an open question about them -- see
        TestTheTwoAmbiguousAccents."""
        missing = {ch for ch in pdftext._ACCENTS
                   if ord(ch) > 127 and ch not in pdftext._COMBINING}
        self.assertLessEqual(missing, set(pdftext._AMBIGUOUS_IN_OT1),
                             "an accent search drops is not composed, and "
                             "is not one of the two the choice is open on")

    def test_the_backtick_is_the_one_exclusion_that_protects_anything(self):
        """Measured 2026-09-23, lmodern: OT1 sets the grave accent (\\`a)
        and a literal backtick (\\textasciigrave, and \\verb) as the SAME
        character, U+0060. Nothing in the string can tell them apart, so a
        copy hands over what the page says and "`a" does not compose. That
        is the cost of the protection, and it is the one accent that has
        it."""
        self.assertIn("`", pdftext._ACCENTS)
        self.assertNotIn("`", pdftext._COMBINING)
        self.assertEqual(for_export("`q` and `a"), "`q` and `a")

    def test_the_ascii_caret_and_tilde_protect_nothing_known_limitation(self):
        """Pinned, not endorsed -- and the pin is the point, because the
        comment this replaced claimed a protection that does not exist.

        Leaving U+005E and U+007E out of the table reads like it keeps a
        path or an exponent safe. It does not. Measured 2026-09-23 on
        lmodern: a document that puts a literal "^" or "~" on the page in
        OT1 -- the one encoding with standalone accents in it -- sets them
        as U+02C6 and U+02DC, the accents' own code points, and so do
        \\verb and \\lstinline. A T1 document does set real ASCII, and a T1
        document has no standalone accent to confuse it with. So these two
        exclusions cost nothing and buy nothing. The ASCII assertion
        below carries a settled accent as well, because on its own
        it would pass for the identity function too.
        """
        for ch in "^~":
            self.assertIn(ch, pdftext._ACCENTS)
            self.assertNotIn(ch, pdftext._COMBINING)
        # Not vacuous: a settled accent in the same string still
        # composes, so the identity function fails this line.
        self.assertEqual(for_export("a^b ~c x~y \u00a8o"),
                         "a^b ~c x~y \u00f6")
        # And here is the limitation itself, which holds under EITHER
        # answer to the open question about U+02DC: what the author
        # typed as "~user/notes" never comes back as "~user/notes".
        # Composed it is a plausible-looking wrong word; uncomposed it
        # is a visibly odd one. TestTheTwoAmbiguousAccents says which
        # one is live.
        self.assertNotEqual(for_export("\u02dcuser/notes"),
                            "~user/notes")

    def test_an_accent_that_composes_with_nothing_is_left_alone(self):
        for text in ("¨", "¨ a", "¨z", "˛q", "5´ end", "x¯2",
                     "na¨", "caf´", "ˇ ¯ ˚"):
            self.assertEqual(for_export(text), text, repr(text))

    def test_an_accent_on_an_accent_never_makes_a_non_letter(self):
        """A single character is not the same thing as a letter.

        "\u00b4\u00a8o" is an acute set on a diaeresis set on an "o", which
        is what \\\'{\\"o} puts on the page. U+00B4 + U+0308 composes to one
        character -- U+0385 GREEK DIALYTIKA TONOS, a MODIFIER SYMBOL -- so
        a length test alone dropped a Greek symbol into the middle of a
        German word, and it folds to a stray space, which breaks the guard
        at the end of this class. A sweep over every code point in Unicode
        found three such pairs, all from the acute; requiring a letter
        rules out all three.

        The outer accent is then left standing, which is the honest
        answer: a page that stacks two accents has no precomposed letter
        to offer, and the inner one still composes.
        """
        for text, want in (("\u00b4\u00a8o", "\u00b4\u00f6"),
                           ("\u00a8\u00b4e", "\u00a8\u00e9"),
                           ("\u02c7\u02d8a", "\u02c7\u0103"),
                           ("Gr\u00b4\u00a8o\u00dfe",
                            "Gr\u00b4\u00f6\u00dfe")):
            got = for_export(text)
            self.assertEqual(got, want, repr(text))
            self.assertNotIn("\u0385", got)
            for ch in got:
                if ch not in pdftext._COMBINING:
                    self.assertFalse(
                        unicodedata.category(ch) == "Sk"
                        and ch not in "`^~",
                        "%r made a modifier symbol: %r" % (text, got))

    def test_a_bare_combining_mark_is_never_emitted(self):
        """The failure mode worth naming: an accent turned into its
        combining form and left there is invisible, unsearchable, and it
        lands on whatever character happens to precede it -- worse than the
        input it replaced. Every accent, against every base that has no
        precomposed letter behind it."""
        for accent, mark in pdftext._COMBINING.items():
            for base in ("", " ", "q", "7", "-", "\n"):
                got = for_export(accent + base)
                self.assertNotIn(mark, got,
                                 "%r + %r -> %r" % (accent, base, got))
                self.assertEqual(got, accent + base,
                                 "%r + %r" % (accent, base))

    def test_the_ligature_table_still_runs_and_nfc_does_not_undo_it(self):
        self.assertEqual(for_export("deﬁned the ﬂow"), "defined the flow")
        # NFKC would have taken all of these apart as well; NFC must not.
        self.assertEqual(for_export("½ x² … – “q”"), "½ x² … – “q”")
        # And a letter that IS a letter still survives a copy.
        for word in ("Straße", "Æble", "cœur", "ĳs"):
            self.assertEqual(for_export(word), word)

    def test_search_still_finds_every_spelling(self):
        """The guard between the two halves. fold() already drops the
        accent on both sides, so composing the copy cannot change what is
        found -- in either form, for every spelling of the page."""
        for text in (self.MUTOOL_OT1, self.POPPLER_OT1, self.COMPOSED,
                     "Gr¨oße", "G¨anse", "Ga¨nse", "caf´e", "Fran¸cois",
                     # accent on accent, which used to make U+0385 and
                     # fold to a stray space
                     "´¨o", "Gr´¨oße", "ˇ˘a"):
            for digraph in (False, True):
                self.assertEqual(fold(text, digraph=digraph)[0],
                                 fold(for_export(text), digraph=digraph)[0],
                                 "%r digraph=%s" % (text, digraph))

    def test_the_one_spelling_the_guard_does_not_hold_for_yet(self):
        """Found by the test above, and it is search's half that is wrong.

        fold()'s digraph form looks BACKWARDS as well as forwards for the
        letter a standalone diaeresis belongs to, on the strength of a
        comment claiming both orders were real pdflatex output. The
        2026-09-23 measurement says only accent-then-letter is, and
        "na¨ıve" is what it costs: the "a" in front of the accent takes the
        digraph "e" that was meant for the letter behind it, so form B
        offers "naeive" for a French word that has no German digraph in it.
        It can only ADD hits, which is why nobody noticed.

        Pinned, not endorsed. Dropping the backward branch is a change to
        the search half and a rule of its own; when it is made, this test
        is the one to delete and "na¨ıve" joins the list above.
        """
        self.assertEqual(fold("na¨ıve", digraph=True)[0], "naeive")
        self.assertEqual(fold("naïve", digraph=True)[0], "naive")
        self.assertEqual(for_export("na¨ıve"), "naïve")
        # Form A, which every search runs first and which decides whether
        # a page is a candidate at all, is indifferent as it should be.
        self.assertEqual(fold("na¨ıve")[0], fold(for_export("na¨ıve"))[0])

    def test_the_other_spelling_the_guard_does_not_hold_for_yet(self):
        """The second break, same family as the one above, also search's.

        "\u00af\u00e6" -- a macron on an "ae" -- is real Old English, and it
        composes to U+01E3 LATIN SMALL LETTER AE WITH MACRON. fold() looks
        _LIGATURES up BEFORE it normalises (pdftext.py, the head of its
        loop), so the precomposed letter never reaches the "\u00e6" -> "ae"
        entry: NFKD gives it back as "\u00e6" plus a mark, the mark is dropped,
        and a raw "\u00e6" lands in the folded haystack where "ae" should be.

        What that costs a reader: copy the word out of the page, paste it
        into find, and the page no longer finds itself. It is a rule in
        the search half -- fold the composed letter too, or normalise
        before the table -- so it is pinned here, not fixed here.
        """
        self.assertEqual(for_export("\u00af\u00e6"), "\u01e3")
        self.assertEqual(fold("\u00e6")[0], "ae")          # the table runs
        self.assertEqual(fold("\u01e3")[0], "\u00e6")       # and is skipped
        for text in ("\u00af\u00e6r", "sc\u00af\u00e6ft"):
            self.assertNotEqual(fold(text)[0], fold(for_export(text))[0],
                                "%r: the guard now holds, so delete this "
                                "test and add it to the list above" % text)


class TestTheTwoAmbiguousAccents(unittest.TestCase):
    """U+02C6 and U+02DC, where the answer is a decision and not a fact.

    Measured 2026-09-23 on lmodern: an OT1 document sets a literal "^" and
    "~" as U+02C6 and U+02DC -- the accents' own code points -- and so do
    \\verb and \\lstinline. A T1 document sets real ASCII, but a T1
    document has no standalone accent to confuse them with. So in the one
    encoding this fix is for, the string cannot tell the accent from the
    literal, and both answers lose something a reader would notice:

      composing them, as today
          "ˆıle" -> "île" and "Se˜nor" -> "Señor",
          but "˜user/notes" -> "ũser/notes"
      leaving them standing
          "˜user/notes" intact, but the other two stay as the page
          spells them

    Whichever is chosen, this class asserts the whole of it: the change is
    the `_COMBINING.update(_AMBIGUOUS_IN_OT1)` line in pdftext.py and the
    branch below, and nothing else in the suite.

    The escapes below are deliberate. A literal U+02DC and a literal "~"
    are the same shape in most fonts, and this whole question is about
    telling them apart.
    """

    def test_the_pair_moves_together(self):
        """Half of the pair is the worst answer: the circumflex composing
        while the tilde does not is a rule nobody could state."""
        inside = [ch for ch in pdftext._AMBIGUOUS_IN_OT1
                  if ch in pdftext._COMBINING]
        self.assertIn(len(inside), (0, len(pdftext._AMBIGUOUS_IN_OT1)),
                      "only one of the two is composed")

    def test_whichever_answer_is_live_is_the_whole_answer(self):
        if composing_the_ambiguous_pair():
            self.assertEqual(for_export("\u02c6\u0131le"), "\u00eele")
            self.assertEqual(for_export("Se\u02dcnor"), "Se\u00f1or")
            self.assertEqual(for_export("\u02dcnombre"), "\u00f1ombre")
            # And this is the price, in full view.
            self.assertEqual(for_export("\u02dcuser/notes"),
                             "\u0169ser/notes")
        else:
            for text in ("\u02c6\u0131le", "Se\u02dcnor", "\u02dcnombre",
                         "\u02dcuser/notes"):
                self.assertEqual(for_export(text), text, repr(text))
        # Either way: no letter behind the accent, no change at all.
        self.assertEqual(for_export("x\u02c62"), "x\u02c62")
        self.assertEqual(for_export("\u02dcdir"), "\u02dcdir")

    def test_the_other_ten_are_not_part_of_the_question(self):
        """Nothing about the open choice may move an accent that has no
        literal spelling of its own."""
        settled = [ch for ch in pdftext._COMBINING
                   if ch not in pdftext._AMBIGUOUS_IN_OT1]
        self.assertEqual(len(settled), 10)
        self.assertEqual(for_export("Die Gr\u00a8o\u00dfe"),
                         "Die Gr\u00f6\u00dfe")
        self.assertEqual(for_export("caf\u00b4e"), "caf\u00e9")
        self.assertEqual(
            for_export("\u02c7s \u00afa \u02d9z \u02d8a "
                       "\u02ddo \u02daa \u02dba"),
            "\u0161 \u0101 \u017c \u0103 \u0151 \u00e5 \u0105")


class TestCopiedTextAgainstTheFixture(unittest.TestCase):
    """The same thing against a real page, because the spelling under test
    is the backend's and not this suite's.

    verify.pdf page "standalone-accents" is set in a group that drops back
    to OT1 -- everything else in the corpus uses [T1]{fontenc} and so has a
    composed glyph for every accented letter, which is why no fixture here
    carried a standalone accent until 2026-09-23. That is the same blind
    spot that hid the ligature bug.
    """

    @classmethod
    def setUpClass(cls):
        manifest = verify_manifest()
        cls.page = manifest["cases"]["standalone-accents"]
        cls.pages = manifest["pages"]

    def lines(self, backend):
        text = backend.text(VERIFY, [self.page],
                            page_count=self.pages)[self.page]
        return [l for l in text.splitlines() if l.strip()]

    # The eleven OT1 can set, written out rather than read from
    # pdftext._COMBINING: a premise that consults the table it is there to
    # guard would go quiet the moment the table lost an entry.
    ON_THE_PAGE = ("¨", "¯", "´", "¸", "ˆ",
                   "ˇ", "˘", "˙", "˚", "˜",
                   "˝")

    @needs_mupdf
    def test_the_page_really_carries_standalone_accents(self):
        """Pin the premise. Without this the tests below would pass just as
        well against a page that never had the defect on it."""
        text = "".join(self.lines(MUPDF))
        missing = [ch for ch in self.ON_THE_PAGE if ch not in text]
        self.assertEqual(missing, [], "the OT1 page lost an accent")
        self.assertIn("Gr¨o", text)
        self.assertIn("na¨ıve", text)

    @needs_mupdf
    def test_the_page_copies_as_it_reads(self):
        got = [for_export(line) for line in self.lines(MUPDF)]
        wanted = ["Die Größe der Maße in Füßen.",
                  "Gänse, Über, Äpfel, naïve.",
                  "café", "François",
                  "š", "ā", "ż", "ă", "ő", "å"]
        # The page carries one word for each of the two accents the
        # choice is open on, and they follow whatever is chosen.
        wanted += (["Se\u00f1or", "\u00eele"]
                   if composing_the_ambiguous_pair()
                   else ["Se\u02dcnor", "\u02c6\u0131le"])
        for want in wanted:
            self.assertIn(want, got, "%r not in %r" % (want, got))
        # Every accent this build undertakes to compose is gone.
        undertaken = [ch for ch in self.ON_THE_PAGE
                      if ch in pdftext._COMBINING]
        left = [ch for line in got for ch in line if ch in undertaken]
        self.assertEqual(left, [], "an accent survived the copy")

    @needs_poppler
    def test_the_other_backend_needs_the_same_page_composed(self):
        """pdftotext reads the same page as base + combining mark, and
        keeps the "fl" of "pdflatex" as U+FB02 where MuPDF does not. Both
        are for_export's job, and one function has to cover both."""
        lines = self.lines(POPPLER)
        raw = "".join(lines)
        self.assertIn("̈", raw, "poppler stopped decomposing")
        self.assertIn("ﬂ", raw, "poppler stopped keeping ligatures")
        got = [for_export(line) for line in lines]
        for want in ("Die Größe der Maße in Füßen.", "pdflatex"):
            self.assertIn(want, "\n".join(got))

    @needs_poppler
    def test_what_poppler_still_leaves_decomposed_and_why(self):
        """Pinned rather than endorsed, so the gap is visible.

        Poppler writes "naïve" as U+0131 DOTLESS I plus U+0308, and there
        is no precomposed letter for that pair, so NFC leaves it as two
        characters: the clipboard shows the right thing and a byte
        comparison with MuPDF's "naïve" fails. Fixing it means a rule --
        "a dotless i carrying a combining mark is an i" -- and a rule is
        designed before it is implemented. Change this test then, not
        before.
        """
        got = "\n".join(for_export(l) for l in self.lines(POPPLER))
        self.assertIn("naı̈ve", got)
        self.assertNotIn("naïve", got)

class TestSearch(unittest.TestCase):

    def page(self, *texts):
        return Page([Line(t, (0.0, 10.0 * i, 100.0, 10.0 * i + 8.0))
                     for i, t in enumerate(texts)])

    def test_finds_every_occurrence_including_overlapping_starts(self):
        hits = search_page(self.page("aaa"), "aa")
        self.assertEqual([(h.start, h.end) for h in hits], [(0, 2), (1, 3)])

    def test_matches_are_case_insensitive(self):
        hits = search_page(self.page("The Cat"), "cat")
        self.assertEqual([(h.start, h.end) for h in hits], [(4, 7)])

    def test_hit_carries_line_and_page_index(self):
        hits = search_page(self.page("no", "yes here"), "here", page_index=7)
        self.assertEqual(hits, [Hit(7, 1, 4, 8)])

    def test_ligature_hit_spans_the_source_glyph(self):
        hits = search_page(self.page("ﬁnd"), "find")
        self.assertEqual([(h.start, h.end) for h in hits], [(0, 3)])

    def test_a_phrase_across_a_line_ending_is_not_found(self):
        """Documented behaviour, not an oversight: mutool's lines are visual
        runs, so text on two lines is not adjacent in any useful sense."""
        self.assertEqual(search_page(self.page("the end", "of it"),
                                     "end of"), [])

    def test_empty_query_finds_nothing(self):
        self.assertEqual(search_page(self.page("anything"), ""), [])

    def test_candidate_pages_lists_each_page_once(self):
        pages = [self.page("a b a"), self.page("nothing"), self.page("a")]
        self.assertEqual(candidate_pages(pages, "a"), [0, 2])

    def test_candidate_pages_offsets_by_the_first_page(self):
        self.assertEqual(candidate_pages([self.page("x")], "x", first_page=41),
                         [41])


class TestHitRects(unittest.TestCase):

    def line_with_chars(self, text, boxes):
        return Page([Line(text, boxes[0], boxes)])

    def test_a_run_on_one_baseline_merges_to_one_rect(self):
        boxes = [(0.0, 0.0, 10.0, 12.0), (10.0, 0.0, 20.0, 12.0),
                 (20.0, 0.0, 30.0, 12.0)]
        page = self.line_with_chars("abc", boxes)
        rects = hit_rects(page, Hit(0, 0, 0, 3))
        self.assertEqual(rects, [(0.0, 0.0, 30.0, 12.0)])

    def test_a_backwards_jump_starts_a_new_rect(self):
        """A wrapped run must not paint across the gap between columns."""
        boxes = [(200.0, 0.0, 210.0, 12.0), (210.0, 0.0, 220.0, 12.0),
                 (10.0, 40.0, 20.0, 52.0)]
        page = self.line_with_chars("abc", boxes)
        rects = hit_rects(page, Hit(0, 0, 0, 3))
        self.assertEqual(rects, [(200.0, 0.0, 220.0, 12.0),
                                 (10.0, 40.0, 20.0, 52.0)])

    def test_falls_back_to_the_line_box_without_char_data(self):
        page = Page([Line("abc", (1.0, 2.0, 3.0, 4.0))])
        self.assertEqual(hit_rects(page, Hit(0, 0, 0, 3)), [(1.0, 2.0, 3.0, 4.0)])

    def test_covers_only_the_matched_span(self):
        boxes = [(0.0, 0.0, 10.0, 12.0), (10.0, 0.0, 20.0, 12.0),
                 (20.0, 0.0, 30.0, 12.0)]
        page = self.line_with_chars("abc", boxes)
        self.assertEqual(hit_rects(page, Hit(0, 0, 1, 2)),
                         [(10.0, 0.0, 20.0, 12.0)])


class TestScaleRects(unittest.TestCase):

    def test_scales_by_the_page_width(self):
        # 600 pt page shown 1200 px wide: everything doubles.
        self.assertEqual(scale_rects([(10.0, 20.0, 30.0, 40.0)], 600.0, 1200),
                         [(20, 40, 40, 40)])

    def test_padding_grows_the_rect_in_stext_units(self):
        got = scale_rects([(10.0, 20.0, 30.0, 40.0)], 600.0, 1200, pad=1.0)
        self.assertEqual(got, [(18, 38, 44, 44)])

    def test_a_degenerate_rect_still_has_a_visible_size(self):
        got = scale_rects([(10.0, 20.0, 10.0, 20.0)], 600.0, 600)
        self.assertEqual(got, [(10, 20, 1, 1)])

    def test_y_ratio_stretches_down_only(self):
        """077 rows: a page drawn y_ratio taller than its width's scale has
        its bands that much lower and taller, never wider."""
        got = scale_rects([(10.0, 200.0, 30.0, 400.0)], 600.0, 1200,
                          y_ratio=1.01)
        self.assertEqual(got, [(20, 404, 40, 404)])
        self.assertEqual(scale_rects([(10.0, 200.0, 30.0, 400.0)], 600.0,
                                     1200, y_ratio=1.0),
                         scale_rects([(10.0, 200.0, 30.0, 400.0)], 600.0,
                                     1200))

    def test_no_page_width_yields_nothing_rather_than_dividing_by_zero(self):
        self.assertEqual(scale_rects([(0.0, 0.0, 1.0, 1.0)], 0.0, 800), [])


class TestParseJson(unittest.TestCase):

    def test_image_blocks_are_skipped(self):
        data = ('{"pages":[{"blocks":['
                '{"type":"image","bbox":{"x":0,"y":0,"w":9,"h":9}},'
                '{"type":"text","bbox":{"x":1,"y":2,"w":3,"h":4},'
                '"lines":[{"bbox":{"x":1,"y":2,"w":3,"h":4},"text":"hi"}]}'
                ']}]}')
        pages = parse_json(data)
        self.assertEqual(len(pages), 1)
        self.assertEqual([l.text for l in pages[0].lines], ["hi"])
        self.assertEqual(pages[0].lines[0].box, (1.0, 2.0, 4.0, 6.0))

    def test_a_page_with_no_text_is_still_a_page(self):
        """Page indices are positional, so dropping an empty page would shift
        every later page's number by one."""
        pages = parse_json('{"pages":[{"blocks":[]},{"blocks":[]}]}')
        self.assertEqual(len(pages), 2)
        self.assertEqual(pages[0].lines, [])


class TestParseXml(unittest.TestCase):

    XML = ('<document><page id="page3" width="200" height="100"><block>'
           '<line><char quad="0 0 10 0 0 12 10 12" c="h"/>'
           '<char quad="10 0 20 0 10 12 20 12" c="i"/></line>'
           '</block></page></document>')

    def test_chars_become_boxes_and_text(self):
        pages = parse_xml(self.XML)
        self.assertEqual(len(pages), 1)
        line = pages[0].lines[0]
        self.assertEqual(line.text, "hi")
        self.assertEqual(line.chars, [(0.0, 0.0, 10.0, 12.0),
                                      (10.0, 0.0, 20.0, 12.0)])
        self.assertEqual(line.box, (0.0, 0.0, 20.0, 12.0))

    def test_page_size_is_read(self):
        page = parse_xml(self.XML)[0]
        self.assertEqual((page.width, page.height), (200.0, 100.0))

    def test_a_rotated_quad_becomes_its_bounding_box(self):
        """Corner order is not guaranteed once text is rotated, so the box
        comes from min/max rather than from quad[0] and quad[6]."""
        xml = ('<document><page id="page1" width="10" height="10"><block>'
               '<line><char quad="30 5 30 15 20 5 20 15" c="r"/></line>'
               '</block></page></document>')
        self.assertEqual(parse_xml(xml)[0].lines[0].chars,
                         [(20.0, 5.0, 30.0, 15.0)])

    def test_page_numbers_are_the_real_ones(self):
        self.assertEqual(page_numbers(self.XML), [3])

    def test_the_document_name_is_not_a_page(self):
        """mutool opens with <document name="..."> carrying the file's path.

        A PDF under a directory called "page12", or named "page3.pdf", used
        to contribute its own number first and shift every page's text onto
        a neighbour -- so every query answered "no match" for text that was
        plainly there.
        """
        named = self.XML.replace(
            "<document>",
            '<document name="/home/u/page12/report page7.pdf">')
        self.assertEqual(page_numbers(named), [3])

    def test_a_char_that_looks_like_a_page_id_is_not_one(self):
        text = ('<document><page id="page5" width="10" height="10">'
                '<block><line><char quad="0 0 1 0 0 1 1 1" c="page9"/>'
                '</line></block></page></document>')
        self.assertEqual(page_numbers(text), [5])


def PLAIN_HOOK(obj):
    """An object_hook that changes nothing: with it json.loads is plain
    json.loads, the one-call decode T3 and T4 compare against (parse_json
    decodes with _text_block since parse-stall's round 2)."""
    return obj


class TestParsesHandTheGilOver(unittest.TestCase):
    """The worker's two parses no longer stall the UI thread (parse-stall,
    2026-11-16). A single C call holds the GIL for its whole run, and a
    plain json.loads or ET.fromstring of one stext chunk was one: 70-110 ms
    in which no Sublime callback could run. The JSON object_hook
    (_hand_over) and _xml_tree's pieces are the points where the interpreter hands the GIL
    over. T1 and T2 prove the mechanism is in the path (revert either and
    its row fails); T3 and T4 guard that nothing else changed, and pass on
    the revert by design. The timing itself is parse_stall_probe.py's."""

    # Each fixture whole, except rotated-and-large's first 8 of 338 pages.
    # verify.pdf's page 69 is one mutool stops at, so its JSON comes through
    # renderer._join_json.
    CASES = ((VERIFY, 70), (SLIDES, 4), (PICTURES, 33), (INHERITED, 21),
             (ROTATED, 8), (OUTLINE, 3), (TRUNCATED, 4))
    SMALL = (SLIDES, OUTLINE, TRUNCATED)        # also read in 7-char pieces
    _outputs = {}

    @classmethod
    def output(cls, pdf, pages, form):
        key = (pdf, form)
        if key not in cls._outputs:
            count = 338 if pdf == ROTATED else pages
            cls._outputs[key] = MUPDF.stext(pdf, list(range(1, pages + 1)),
                                            form, page_count=count)
        return cls._outputs[key]

    @staticmethod
    def dump(pages):
        return [([(l.text, l.box, l.chars) for l in p.lines], p.width,
                 p.height, p.probes, p.spans, p.blocks, p.unreadable)
                for p in pages]

    @staticmethod
    def outcome(parse, text):
        try:
            parse(text)
        except Exception as e:
            return type(e), str(e)
        return None

    def test_t1_xml_reaches_expat_in_pieces(self):
        """Revert _xml_tree to ET.fromstring and expat gets one feed of the
        whole text."""
        base = ET.XMLParser
        feeds = []

        class Recording(base):
            def feed(self, data):
                feeds.append(len(data))
                return base.feed(self, data)

        rows = ["row %d: Größe & weite – %s" % (n, "x" * 30)
                for n in range(150)]
        lines = []
        for y, row in enumerate(rows):
            chars = "".join(
                '<char quad="%d %d %d %d %d %d %d %d" x="0" y="0" c="%s"/>'
                % (x, 20 * y, x + 1, 20 * y, x, 20 * y + 9, x + 1,
                   20 * y + 9, {"&": "&amp;"}.get(c, c))
                for x, c in enumerate(row))
            lines.append('<line bbox="0 0 1 1">%s</line>' % chars)
        text = ('<document name="a.pdf">\n<page id="page1" width="900" '
                'height="3000"><block>%s</block></page></document>\n'
                % "".join(lines))
        self.assertGreater(len(text), 3 * pdftext.XML_PIECE)
        with mock.patch.object(ET, "XMLParser", Recording):
            pages = parse_xml(text)
        self.assertEqual([l.text for l in pages[0].lines], rows)
        self.assertGreaterEqual(len(feeds), 3, feeds)
        self.assertLessEqual(max(feeds), pdftext.XML_PIECE, feeds)

    @needs_mupdf
    def test_t2_the_json_parse_hands_over_at_every_object(self):
        """Revert parse_json's decode to plain json.loads and the hook is
        never called (since round 2 it runs inside _text_block)."""
        out = self.output(SLIDES, 4, "json")
        objects = json_objects(json.loads(out))
        self.assertGreater(objects, 100)        # the instrument has a range
        seen = []

        def hook(obj):
            seen.append(1)
            return obj
        with mock.patch.object(pdftext, "_hand_over", hook):
            self.assertEqual(len(parse_json(out)), 4)
        self.assertEqual(len(seen), objects)

    @needs_mupdf
    def test_t3_every_fixture_parses_as_before(self):
        """Every Page field equal to the one-call parses': json.loads, and
        expat fed the whole text at once (and in 7-character pieces on the
        small ones, a boundary inside tags, references and multi-byte
        characters)."""
        for pdf, pages in self.CASES:
            name = os.path.basename(pdf)
            js, xml = (self.output(pdf, pages, "json"),
                       self.output(pdf, pages, "xml"))
            got_json, got_xml = self.dump(parse_json(js)), self.dump(
                parse_xml(xml))
            self.assertEqual(len(got_xml), pages, name)
            with mock.patch.object(pdftext, "load_json", json.loads), \
                    mock.patch.object(pdftext, "_text_block", PLAIN_HOOK), \
                    mock.patch.object(pdftext, "XML_PIECE", 10 ** 9):
                self.assertEqual(got_json, self.dump(parse_json(js)), name)
                self.assertEqual(got_xml, self.dump(parse_xml(xml)), name)
            if pdf in self.SMALL:
                with mock.patch.object(pdftext, "XML_PIECE", 7):
                    self.assertEqual(got_xml, self.dump(parse_xml(xml)),
                                     name + " in 7-character pieces")

    @needs_mupdf
    def test_t4_a_cut_output_raises_as_before(self):
        """The type and message of the error, which reach the status line
        through _run_text, equal plain json.loads' and ET.fromstring's."""
        for pdf, pages in self.CASES:
            for form, parse in (("json", parse_json), ("xml", parse_xml)):
                text = self.output(pdf, pages, form)
                for at in (len(text) // 3, len(text) // 2 + 1, len(text) - 9):
                    where = "%s %s cut at %d" % (os.path.basename(pdf), form,
                                                 at)
                    got = self.outcome(parse, text[:at])
                    with mock.patch.object(pdftext, "load_json",
                                           json.loads), \
                            mock.patch.object(pdftext, "_text_block",
                                              PLAIN_HOOK), \
                            mock.patch.object(pdftext, "_xml_tree",
                                              ET.fromstring):
                        plain = self.outcome(parse, text[:at])
                    self.assertIsNotNone(plain, where)
                    self.assertEqual(got, plain, where)


def _ids(ids):
    """A stand-in for sys._current_frames(): the given thread ids in Python."""
    return lambda: dict.fromkeys(ids)


class TestTheParseStepsAside(unittest.TestCase):
    """Round 2 of parse-stall (design-2.md, sections 2 and 6): a sublime_api
    call gives the GIL up and the parsing worker takes it, so the UI thread
    waited a whole switch interval per call -- the convoy. At its hand-over
    points the worker checks, every YIELD_EVERY, whether a thread it defers
    to is inside Python, and if so sleeps YIELD_SLEEP. T5 holds the gate,
    T6 the points, T9 that no result changes (it passes on the revert too,
    by design). T7 and T8 are hits_probe.py's (viewer._read_hits, _tick);
    the timing is parse_convoy_probe.py's (P2)."""

    OTHER = -7                  # a thread id no thread has

    def gate(self, steps, in_python, defer):
        """courtesy() once at each of the fake clock's 0, 1, ... steps-1,
        with YIELD_EVERY 4 of it -> (what it slept, frame reads)."""
        now = [0.0]
        slept, reads = [], []
        frames = _ids(in_python)

        def current_frames():
            reads.append(1)
            return frames()
        with mock.patch.object(pdftext, "_clock", lambda: now[0]), \
                mock.patch.object(pdftext, "YIELD_EVERY", 4.0), \
                mock.patch.object(pdftext, "_next_check", 0.0), \
                mock.patch.object(pdftext, "_DEFER_TO", frozenset(defer)), \
                mock.patch.object(pdftext, "sys", mock.Mock(
                    _current_frames=current_frames)), \
                mock.patch.object(pdftext, "time",
                                  mock.Mock(sleep=slept.append)):
            for step in range(steps):
                now[0] = float(step)
                pdftext.courtesy()
        return slept, len(reads)

    def test_t5_the_shipped_values(self):
        """It must really wait: sleep(0) releases the GIL without waiting on
        Windows, and the model's UI then starved (500-800 ms a poll)."""
        self.assertEqual(pdftext.YIELD_SLEEP, 0.0001)
        self.assertGreater(pdftext.YIELD_SLEEP, 0)
        self.assertEqual(pdftext.YIELD_EVERY, 0.001)
        self.assertEqual(pdftext.OBJECTS_PER_CHECK, 64)
        self.assertIn(threading.main_thread().ident, pdftext._DEFER_TO)

    def test_t5a_nothing_in_python_nothing_slept(self):
        slept, reads = self.gate(40, (), (self.OTHER,))
        self.assertEqual(slept, [])
        self.assertEqual(reads, 10)             # it did look, ten times

    def test_t5b_one_sleep_per_period_while_a_ui_thread_is_in_python(self):
        slept, reads = self.gate(40, (self.OTHER,), (self.OTHER,))
        self.assertEqual(slept, [pdftext.YIELD_SLEEP] * 10)
        self.assertEqual(reads, 10)

    def test_t5c_a_deferred_to_thread_never_sleeps(self):
        me = threading.get_ident()
        slept, reads = self.gate(40, (self.OTHER, me), (self.OTHER, me))
        self.assertEqual(slept, [])
        self.assertEqual(reads, 0)

    def test_t5d_inside_a_period_the_frames_are_not_even_read(self):
        slept, reads = self.gate(4, (self.OTHER,), (self.OTHER,))
        self.assertEqual((len(slept), reads), (1, 1))
        slept, reads = self.gate(5, (self.OTHER,), (self.OTHER,))
        self.assertEqual((len(slept), reads), (2, 2))

    def test_t10_a_check_leaves_no_cycle(self):
        """perf2 item 2: the frames a check reads include the checking
        frame itself, and kept in the local its closure reads they made a
        cycle at every check -- holding the parse's frames, its decoded
        chunk, its pages and its Viewer until a collection (measured
        headless: a chunk and its pages alive after the close,
        close_memory_probe M2). A check leaves no garbage for the
        collector. Revert: courtesy() without its `del frames`."""
        import gc
        done = []
        saved = pdftext._next_check

        def check():
            pdftext._next_check = 0.0
            pdftext.courtesy()              # main thread deferred to: reads
            done.append(1)
        gc.collect()
        gc.disable()
        try:
            thread = threading.Thread(target=check)
            thread.start()
            thread.join()
            found = gc.collect()
        finally:
            gc.enable()
            pdftext._next_check = saved
        self.assertEqual(done, [1])
        self.assertEqual(found, 0, "a check left cyclic garbage")

    def test_t5_defer_to_replaces_the_set_once(self):
        with mock.patch.object(pdftext, "_DEFER_TO", frozenset((1,))):
            before = pdftext._DEFER_TO
            pdftext.defer_to(2)
            after = pdftext._DEFER_TO
            pdftext.defer_to(2)
            self.assertEqual((before, after), ({1}, {1, 2}))
            self.assertIsNot(after, before)     # a reader's copy stays whole
            self.assertIs(pdftext._DEFER_TO, after)

    @staticmethod
    def counted(run):
        """How often run() reaches pdftext.courtesy, the hook's object
        counter starting full."""
        calls = []
        with mock.patch.object(pdftext, "courtesy",
                               lambda: calls.append(1)), \
                mock.patch.object(pdftext, "_objects_left",
                                  pdftext.OBJECTS_PER_CHECK):
            run()
        return len(calls)

    @needs_mupdf
    def test_t6_the_json_points(self):
        """The hook every OBJECTS_PER_CHECK objects; parse_json once per
        block on top. Revert either point and its count is short."""
        out = TestParsesHandTheGilOver.output(VERIFY, 70, "json")
        doc = json.loads(out)
        objects = json_objects(doc)
        blocks = sum(len(page.get("blocks", [])) for page in doc["pages"])
        texts = sum(block.get("type") == "text" for page in doc["pages"]
                    for block in page.get("blocks", []))
        self.assertGreater(objects // pdftext.OBJECTS_PER_CHECK, 10)
        self.assertGreater(texts, 100)          # the instrument has a range
        self.assertEqual(self.counted(lambda: pdftext.load_json(out)),
                         objects // pdftext.OBJECTS_PER_CHECK)
        calls = self.counted(lambda: parse_json(out))
        self.assertGreaterEqual(calls, texts)
        self.assertEqual(calls, objects // pdftext.OBJECTS_PER_CHECK + blocks)

    def test_t6_the_xml_points(self):
        """_xml_tree once per feed; parse_xml once per block on top."""
        text = ('<document><page id="page1" width="9" height="9">%s</page>'
                '</document>' % ('<block><line><char quad="0 0 1 0 0 1 1 1"'
                                 ' x="0" y="0" c="a"/></line></block>' * 3000))
        feeds = len(range(0, len(text), pdftext.XML_PIECE))
        self.assertGreaterEqual(feeds, 3)
        self.assertEqual(self.counted(lambda: pdftext._xml_tree(text)), feeds)
        self.assertEqual(self.counted(lambda: parse_xml(text)), feeds + 3000)

    @needs_mupdf
    def test_t9_a_parse_that_steps_aside_reads_the_same(self):
        """Every check sleeps (YIELD_EVERY 0, the main thread deferred to
        and in Python, in join): the count and both parses on a worker equal
        the parses that never step aside, and it did sleep. Guards forever;
        passes on the revert too, by design."""
        import renderer
        slept = []

        def sleep(seconds):
            slept.append(seconds)
            time.sleep(seconds)

        def on_worker(run):
            box = {}
            worker = threading.Thread(target=lambda: box.update(got=run()))
            worker.start()
            worker.join()
            return box["got"]
        dump = TestParsesHandTheGilOver.dump
        for pdf, pages in TestParsesHandTheGilOver.CASES:
            name = os.path.basename(pdf)
            js = TestParsesHandTheGilOver.output(pdf, pages, "json")
            xml = TestParsesHandTheGilOver.output(pdf, pages, "xml")

            def run():
                return (renderer._json_page_count(js), dump(parse_json(js)),
                        dump(parse_xml(xml)))
            with mock.patch.object(pdftext, "_DEFER_TO", frozenset()):
                apart = on_worker(run)
            before = len(slept)
            with mock.patch.object(pdftext, "_DEFER_TO", frozenset(
                    (threading.main_thread().ident,))), \
                    mock.patch.object(pdftext, "YIELD_EVERY", 0.0), \
                    mock.patch.object(pdftext, "time",
                                      mock.Mock(sleep=sleep)):
                aside = on_worker(run)
            self.assertEqual(aside, apart, name)
            self.assertGreater(len(slept), before, name + " never slept")


class TestTextBlocksAndTheHollowCount(unittest.TestCase):
    """Round 2 of parse-stall (design-2.md, section 3): the worker's own
    allocations triggered the full GC passes, 32-37 ms each with the GIL
    held, because everything a decode built stayed alive until the parse
    ended. parse_json decodes with _text_block, so a text block's line
    dicts die young (T11); the count decodes with _hollow (test_renderer's
    T10). T12 guards that both give the outcome they gave with the plain
    hand-over hook, on fixtures, malformed variants and odd shapes; it
    passes on the revert too, by design."""

    @needs_mupdf
    def test_t11_parse_json_decodes_with_text_block(self):
        """Once per object. Revert to load_json and it is never called."""
        out = TestParsesHandTheGilOver.output(VERIFY, 70, "json")
        objects = json_objects(json.loads(out))
        real = pdftext._text_block
        seen = []

        def hook(obj):
            seen.append(1)
            return real(obj)
        with mock.patch.object(pdftext, "_text_block", hook):
            self.assertEqual(len(parse_json(out)), 70)
        self.assertEqual(len(seen), objects)

    @needs_mupdf
    def test_t11_a_text_block_keeps_all_but_its_lines(self):
        """Every key but "lines" kept, and spans: the (text, box) of each
        line with a text, what parse_json read from the lines."""
        out = TestParsesHandTheGilOver.output(VERIFY, 70, "json")
        raw = json.loads(out)
        got = json.loads(out, object_hook=pdftext._text_block)
        texts = 0
        for raw_page, page in zip(raw["pages"], got["pages"]):
            for raw_block, block in zip(raw_page["blocks"], page["blocks"]):
                if raw_block.get("type") != "text":
                    self.assertIs(type(block), dict)
                    self.assertEqual(block, raw_block)
                    continue
                texts += 1
                self.assertIs(type(block), pdftext.TextBlock)
                self.assertNotIn("lines", block)
                self.assertEqual(dict(block), {
                    k: v for k, v in raw_block.items() if k != "lines"})
                self.assertEqual(block.spans, tuple(
                    (line["text"], pdftext._box_from_json(
                        line.get("bbox", {})))
                    for line in raw_block.get("lines", [])
                    if line.get("text", "")))
        self.assertGreater(texts, 100)

    def test_t11_an_odd_block_comes_back_as_it_came(self):
        for odd in ({"type": "text", "lines": [{"text": "x",
                                                "bbox": {"x": "seven"}}]},
                    {"type": "text", "lines": [[1, 2]]},
                    {"type": "text", "lines": {"a": 1}}):
            self.assertIs(pdftext._text_block(odd), odd)

    # ident3's hand-made shapes (design-2.md, section 3): the cases a hook
    # that reads dicts by their keys could get wrong.
    L = {"wmode": 0, "bbox": {"x": 1, "y": 2, "w": 3, "h": 4},
         "font": {"name": "F"}, "x": 1, "y": 2, "text": "ab"}
    ODD = {
        "line without text": {"pages": [{"blocks": [
            {"type": "text", "lines": [{"bbox": L["bbox"]}, L]}]}]},
        "empty text": {"pages": [{"blocks": [
            {"type": "text", "lines": [dict(L, text="")]}]}]},
        "text a number": {"pages": [{"blocks": [
            {"type": "text", "lines": [dict(L, text=5)]}]}]},
        "no bbox": {"pages": [{"blocks": [
            {"type": "text", "lines": [{"text": "x"}]}]}]},
        "bbox partial": {"pages": [{"blocks": [
            {"type": "text", "lines": [dict(L, bbox={"x": 7})]}]}]},
        "bbox strings": {"pages": [{"blocks": [
            {"type": "text", "lines": [dict(L, bbox={"x": "7",
                                                     "y": "1e1"})]}]}]},
        "bbox bad string": {"pages": [{"blocks": [
            {"type": "text", "lines": [dict(L, bbox={"x": "seven"})]}]}]},
        "lines a dict": {"pages": [{"blocks": [
            {"type": "text", "lines": {"a": 1}}]}]},
        "lines missing": {"pages": [{"blocks": [{"type": "text"}]}]},
        "line a list": {"pages": [{"blocks": [
            {"type": "text", "lines": [[1, 2]]}]}]},
        "image block": {"pages": [{"blocks": [
            {"type": "image", "bbox": L["bbox"]},
            {"type": "text", "lines": [L]}]}]},
        "type text nested in a font": {"pages": [{"blocks": [
            {"type": "text", "lines": [dict(L, font={"type": "text"})]}]}]},
        "type text as a page": {"pages": [{"type": "text", "blocks": [
            {"type": "text", "lines": [L]}]}]},
        "type text top level": {"type": "text", "pages": [{"blocks": [
            {"type": "text", "lines": [L]}]}]},
        "top-level list": [{"blocks": [{"type": "text", "lines": [L]}]}],
        "pages key in a line": {"pages": [{"blocks": [
            {"type": "text", "lines": [dict(L, pages=[1, 2])]}]}]},
        "unreadable page": {"pages": [
            {"blocks": [], "unreadable": True},
            {"blocks": [{"type": "text", "lines": [L]}]}]},
        "pages not a list": {"pages": {"blocks": []}},
        "no pages": {"file": "x"},
        "scalar": 5,
    }

    @staticmethod
    def outcome(run, text):
        try:
            got = run(text)
        except Exception as e:
            return ("raise", type(e), str(e))
        if isinstance(got, list):
            got = TestParsesHandTheGilOver.dump(got)
        return ("ok", got)

    def both(self, text, where):
        """The count and parse_json, against themselves with the plain
        hand-over hook in place of _hollow and _text_block."""
        import renderer
        for run in (renderer._json_page_count, parse_json):
            got = self.outcome(run, text)
            with mock.patch.object(pdftext, "_hollow", pdftext._hand_over), \
                    mock.patch.object(pdftext, "_text_block",
                                      pdftext._hand_over):
                plain = self.outcome(run, text)
            self.assertEqual(got, plain, "%s, %s" % (where, run.__name__))

    def test_t12_odd_shapes_read_as_with_the_plain_hook(self):
        self.assertEqual(len(self.ODD), 20)
        for label, shape in self.ODD.items():
            self.both(json.dumps(shape), label)

    @needs_mupdf
    def test_t12_fixtures_and_their_malformed_variants(self):
        """Each fixture whole, cut at 7 random points, a byte flipped,
        doubled, and a stray bracket (ident3's variants)."""
        import random
        rnd = random.Random(1116)
        for pdf, pages in TestParsesHandTheGilOver.CASES:
            name = os.path.basename(pdf)
            text = TestParsesHandTheGilOver.output(pdf, pages, "json")
            mid = len(text) // 2
            variants = [("whole", text)] + [
                ("cut", text[:rnd.randrange(1, len(text))])
                for _ in range(7)] + [
                ("flip", text[:mid] + "\x01" + text[mid + 1:]),
                ("doubled", text + text),
                ("bracket", text[:mid] + "}" + text[mid:])]
            for vname, variant in variants:
                self.both(variant, "%s %s" % (name, vname))


class TestWhatMutoolDoesNotEscape(unittest.TestCase):
    """mutool 1.23.10's stext XML is not always XML, and parse_xml took
    every page of such a document for unreadable: search found nothing on
    it. Two causes: the path and the fonts' names are written unescaped,
    and a character XML forbids is written as a reference all the same.
    Each test here fails with a ParseError under a revert of
    pdftext.well_formed (or without_names, for page_numbers)."""

    BODY = ('<page id="page1" width="200" height="100">\n<block>\n<line>\n'
            '<font name="%s" size="12">\n'
            '<char quad="0 0 10 0 0 12 10 12" x="0" y="10" c="h"/>\n'
            '<char quad="10 0 20 0 10 12 20 12" x="10" y="10" c="%s"/>\n'
            '<char quad="20 0 30 0 20 12 30 12" x="20" y="10" c="!"/>\n'
            '</font>\n</line>\n</block>\n</page>\n')

    def doc(self, name="a.pdf", font="Helvetica", c="i", newline="\n"):
        text = ('<?xml version="1.0"?>\n<document name="%s">\n' % name
                + self.BODY % (font, c) + "</document>\n")
        return text.replace("\n", newline)

    def read(self, data):
        page = parse_xml(data)[0]
        line = page.lines[0]
        self.assertEqual(len(line.text), len(line.chars))
        return line.text

    def test_a_path_with_markup_in_it(self):
        for name in ("Q&A.pdf", 'a & "b".pdf', 'x<page id="page9">.pdf',
                     "it's.pdf", "a b.pdf", "Größe – naïve.pdf",
                     "/home/u/R&D/<draft>.pdf", 'nl\n<page id="page7">.pdf',
                     "a\">b.pdf", "&#xffff;.pdf",
                     # `">` inside the name, then markup: the path runs to
                     # the `">` that ends the LINE, not the first one.
                     'x">y&z.pdf', 'd">/a&b.pdf', 'x">y"<z.pdf'):
            data = self.doc(name)
            self.assertEqual(self.read(data), "hi!", repr(name))
            self.assertEqual(page_numbers(data), [1], repr(name))

    def test_a_windows_path(self):
        """The name is the path mutool was given: a Windows mutool gets the
        Windows path, and through WSL it is the /mnt/c one. Neither can
        hold < or ", but either can hold & -- in the file's name or in any
        folder above it. Windows line ends too, should mutool write them."""
        for name in (r"C:\Users\Some One\R&D\Q&A.pdf",
                     r"\\server\share\Tom & Jerry's\x.pdf",
                     "/mnt/c/Users/Some One/R&D/Größe & Co's.pdf"):
            for newline in ("\n", "\r\n"):
                data = self.doc(name, newline=newline)
                self.assertEqual(self.read(data), "hi!", repr(name))
                self.assertEqual(page_numbers(data), [1], repr(name))

    def test_a_font_name_with_markup_in_it(self):
        """A font's name comes from the PDF, so the PDF's author chose it;
        mutool writes it unescaped too (measured on a /BaseFont of
        /A#26B#22C#3CD, see TestBrokenTextLayersAgainstMutool)."""
        for font in ('A&B"C<D', "AT&T", 'X" size="9', "two\nlines",
                     '<page id="page4">',
                     # A newline in the name, then markup: the cut has to
                     # cross lines.
                     "A\nB&C", 'A">\n<x&y',
                     # The size attribute and a line end inside the name:
                     # the cut runs to the one a <char> follows.
                     'X" size="9">\n<&', 'X" size="9">\n</font>\n&'):
            data = self.doc(font=font)
            self.assertEqual(self.read(data), "hi!", repr(font))
            self.assertEqual(page_numbers(data), [1], repr(font))

    def test_a_forbidden_reference_is_one_stand_in(self):
        """One character for one, so the char keeps its box and the "!"
        after it keeps its own: Line.text and Line.chars stay one-to-one."""
        for ref in ("&#xffff;", "&#xfffe;", "&#xd800;", "&#xdfff;",
                    "&#x1;", "&#x0;", "&#x8;", "&#xb;", "&#xc;", "&#xe;",
                    "&#x1f;", "&#x110000;", "&#XFFFF;", "&#x0000ffff;",
                    "&#65535;", "&#0;", "&#55296;"):
            self.assertEqual(self.read(self.doc(c=ref)), "h\ufffd!", ref)

    def test_an_allowed_reference_is_left_alone(self):
        for ref, char in (("&#x9;", "\t"), ("&#xa;", "\n"), ("&#xd;", "\r"),
                          ("&#x20;", " "), ("&#x7f;", "\x7f"),
                          ("&#x80;", "\x80"), ("&#xd7ff;", "\ud7ff"),
                          ("&#xe000;", "\ue000"), ("&#xfdd0;", "\ufdd0"),
                          ("&#xfffd;", "\ufffd"), ("&#x1f600;", "😀"),
                          ("&#x1ffff;", "\U0001ffff"),
                          ("&#x10ffff;", "\U0010ffff"), ("&#233;", "é"),
                          ("&amp;", "&"), ("&quot;", '"'), ("&lt;", "<"),
                          ("&gt;", ">"), ("&apos;", "'")):
            self.assertEqual(self.read(self.doc(c=ref)), "h%s!" % char, ref)

    def test_the_pattern_is_the_rule_at_every_code_point(self):
        """_FORBIDDEN_REF matches the hex references XML forbids, so that
        the ones it allows -- every non-ASCII character mutool writes --
        cost no callback. Held to _is_xml_char, which is XML 1.0's Char
        production, at every code point and past the end."""
        pattern = pdftext._FORBIDDEN_REF
        wrong = []
        for code in list(range(0x110000)) + [0x110000, 0x10FFFFF, 0xFFFFFFF]:
            forbidden = not pdftext._is_xml_char(code)
            forms = ["&#x%x;" % code]
            if code % 7 == 0 or code < 0x100 or forbidden:
                forms += ["&#X%X;" % code, "&#x000%x;" % code]
            for form in forms:
                if bool(pattern.fullmatch(form)) != forbidden:
                    wrong.append(form)
        self.assertEqual(wrong[:10], [])
        self.assertFalse(pdftext._is_xml_char(0xFFFF))
        self.assertTrue(pdftext._is_xml_char(0x10FFFF))

    def test_what_the_crafted_font_name_still_breaks(self):
        """The one name the cut cannot tell from mutool's own markup -- see
        _FONT_NAME. Pinned so that the limit is the one the comment names;
        the page reads as unreadable, and the search says so."""
        import xml.etree.ElementTree as ET
        with self.assertRaises(ET.ParseError):
            parse_xml(self.doc(font='X" size="9">\n<char &'))

    def test_an_escaped_reference_is_text(self):
        """"&amp;#xffff;" is the text "&#xffff;", which XML allows."""
        data = self.doc(c="&amp;#xffff;")
        self.assertEqual(parse_xml(data)[0].lines[0].text, "h&#xffff;!")

    def test_a_document_without_names_is_untouched(self):
        """_join_xml's form, and every hand-built document in this suite."""
        data = TestParseXml.XML
        self.assertEqual(pdftext.well_formed(data), data)
        self.assertEqual(pdftext.without_names(data), data)


@needs_mupdf
class TestBrokenTextLayersAgainstMutool(unittest.TestCase):
    """The same, end to end through the real backend: real files under the
    names, real fonts with the broken maps (tests/fixtures/mkpdf.py's
    mapped_glyph). Names Windows cannot hold are skipped where the file
    system refuses them."""

    NAMES = ("Q&A.pdf", 'a & "b".pdf', 'x<page id="page9">.pdf',
             "it's.pdf", "a b.pdf", "Größe – naïve.pdf")

    def setUp(self):
        import shutil
        import tempfile
        self.tmp = tempfile.mkdtemp(prefix="pdfpane names R&D ")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def copy(self, source, name):
        import shutil
        path = os.path.join(self.tmp, name)
        try:
            shutil.copyfile(source, path)
        except OSError:
            return None
        return path

    def lines(self, pages):
        return [[(l.text, l.box, l.chars) for l in p.lines] + [p.blocks]
                + [(p.width, p.height, p.unreadable)] for p in pages]

    def test_the_cut_takes_the_names_and_nothing_else(self):
        """A cut that ran past a name's end would take characters with it,
        silently: here, on mutool's own output for every fixture page read,
        it is exactly a removal of each name attribute, and every element
        is still there."""
        import re
        fixtures = os.path.join(HERE, "fixtures")
        for name, pages in (("slides.pdf", [1, 2, 3, 4]),
                            ("inherited-box.pdf", list(range(1, 22))),
                            ("rotated-and-large.pdf", list(range(105, 120))),
                            ("verify.pdf", list(range(1, 69))),
                            ("pictures.pdf", list(range(1, 34)))):
            raw = MUPDF.stext(os.path.join(fixtures, name), pages, "xml",
                              page_count=max(pages))
            expected = re.sub(r'<font name="[^"<>&]*" size=', "<font size=",
                              re.sub(r'<document name="[^"<>&]*">',
                                     "<document>", raw))
            self.assertEqual(pdftext.without_names(raw), expected, name)
            self.assertEqual(pdftext.well_formed(raw), expected, name)
            self.assertGreater(raw.count("<font name="), 0, name)

    def test_odd_file_names_read_as_the_plain_one(self):
        control = os.path.join(HERE, "fixtures", "slides.pdf")
        wanted = [1, 2, 3, 4]
        expected = parse_xml(MUPDF.stext(control, wanted, "xml"))
        hits = [len(search_page(p, "Parallelization", i))
                for i, p in enumerate(expected)]
        self.assertEqual(sum(hits), 4)
        word = pdftext.word_at(expected[1], 200.0, 60.0)
        tried = 0
        for name in self.NAMES:
            path = self.copy(control, name)
            if path is None:
                continue
            tried += 1
            raw = MUPDF.stext(path, wanted, "xml")
            got = parse_xml(raw)
            self.assertEqual(self.lines(got), self.lines(expected), name)
            self.assertEqual(page_numbers(raw), wanted, name)
            self.assertEqual([len(search_page(p, "Parallelization", i))
                              for i, p in enumerate(got)], hits, name)
            self.assertEqual(pdftext.word_at(got[1], 200.0, 60.0), word,
                             name)
            self.assertEqual(
                candidate_pages(parse_json(MUPDF.stext(path, wanted,
                                                       "json")),
                                "Parallelization"), [0, 1, 2, 3], name)
        self.assertGreaterEqual(tried, 4)

    def mapped(self, utf16_hex, base_font="/Helvetica"):
        import mkpdf
        path = os.path.join(self.tmp, "mapped %s.pdf" % utf16_hex)
        mkpdf.mapped_glyph(path, utf16_hex, base_font)
        return (parse_json(MUPDF.stext(path, [1, 2, 3], "json")),
                parse_xml(MUPDF.stext(path, [1, 2, 3], "xml")))

    def test_a_font_name_with_markup_in_it(self):
        _index, pages = self.mapped("0041", "/A#26B#22C#3CD")
        self.assertEqual([l.text for l in pages[1].lines],
                         ["needle A here"])

    # Each map, and what mutool 1.23.10 puts in the XML for it.
    BROKEN = (("FFFF", "&#xffff;"), ("FFFE", "&#xfffe;"),
              ("D800", "&#xd800;"), ("0001FFFF", "&#x1;"))

    def test_a_glyph_xml_cannot_hold_reads_as_a_stand_in(self):
        """The page parses, the glyph is U+FFFD (two of them for the
        two-character map), and every hit keeps the box it has on the
        same page set with an ordinary "A"."""
        _index, plain = self.mapped("0041")
        here = hit_rects(plain[1], search_page(plain[1], "here", 1)[0])
        for utf16_hex, written in self.BROKEN:
            path = os.path.join(self.tmp, "mapped %s.pdf" % utf16_hex)
            _index, pages = self.mapped(utf16_hex)
            with open(path, "rb"):
                pass
            self.assertIn(written, MUPDF.stext(path, [2], "xml"), utf16_hex)
            line = pages[1].lines[0]
            stand_ins = 2 if utf16_hex == "0001FFFF" else 1
            self.assertEqual(line.text,
                             "needle " + "\ufffd" * stand_ins + " here",
                             utf16_hex)
            self.assertEqual(len(line.text), len(line.chars))
            self.assertEqual([len(search_page(p, "needle", i))
                              for i, p in enumerate(pages)], [0, 1, 0],
                             utf16_hex)
            hit = search_page(pages[1], "here", 1)[0]
            self.assertEqual(hit_rects(pages[1], hit), here, utf16_hex)

    def test_the_index_proposes_what_the_stand_in_matches(self):
        """The index reads the JSON, which keeps the character (U+FFFF as
        itself, a control as itself, a lone surrogate as three U+FFFD), so
        the text Copy hands over from the line -- with its U+FFFD -- missed
        its own page and the search said "no match". Every slice of the
        line across the stand-in must make page 2 a candidate."""
        for utf16_hex, _written in self.BROKEN:
            index, pages = self.mapped(utf16_hex)
            text = for_export(pages[1].lines[0].text)
            at = text.index("\ufffd")
            for start in range(0, at + 1):
                for end in range(at + 1, len(text) + 1):
                    query = text[start:end]
                    if not query.strip("\ufffd "):
                        continue
                    self.assertEqual(candidate_pages(index, query), [1],
                                     "%s: %r" % (utf16_hex, query))
                    self.assertTrue(search_page(pages[1], query, 1),
                                    "%s: %r" % (utf16_hex, query))
            self.assertEqual(candidate_pages(index, "\ufffd"), [1],
                             utf16_hex)


class TestTheIndexAndTheStandIn(unittest.TestCase):
    """squash(), pure: what the index makes of the characters XML forbids."""

    def test_a_forbidden_character_is_the_stand_in(self):
        for char in ("\uffff", "\ufffe", "\ud800", "\x01", "\x0b", "\x1f"):
            self.assertEqual(pdftext.squash("a%sb" % char), "a\ufffdb",
                             repr(char))

    def test_a_run_of_them_is_one(self):
        self.assertEqual(pdftext.squash("a\ufffd\ufffd\ufffdb"), "a\ufffdb")
        self.assertEqual(pdftext.squash("a\x01\uffff b"), "a\ufffdb")
        self.assertEqual(pdftext.squash("a\ufffd \ufffd b"), "a\ufffdb")

    def test_the_filter_still_only_widens(self):
        """A substring of a line stays a substring of it, squashed: the
        property candidate_pages rests on."""
        line = "x\ufffd\ufffdy \x01\uffffz\ufffd"
        for start in range(len(line)):
            for end in range(start + 1, len(line) + 1):
                needle = pdftext.squash(line[start:end])
                self.assertIn(needle, pdftext.squash(line),
                              repr(line[start:end]))

    def test_ordinary_text_is_as_it_was(self):
        self.assertEqual(pdftext.squash("Größe  und  Weite"), "grosseundweite")


@needs_mupdf
class TestAgainstFixtures(unittest.TestCase):
    """The parts that only a real document can be wrong about."""

    def index(self, pdf, pages):
        return parse_json(MUPDF.stext(pdf, pages, "json"))

    def boxes(self, pdf, pages):
        return parse_xml(MUPDF.stext(pdf, pages, "xml"))

    def test_the_index_never_misses_a_page_xml_would_match(self):
        """The one property the whole search design rests on.

        The JSON index only decides which pages are worth fetching XML for,
        so it is allowed to over-propose and forbidden to miss. Every string
        that exists on an XML line must make its page a candidate -- if this
        fails, a search silently skips a page that visibly contains the
        text. Reconstructing XML's exact lines from JSON was tried first and
        reached 52 of 56 fixture pages, which is why the design asks for
        this weaker property instead of that stronger one.
        """
        for pdf, pages in ((SLIDES, [1, 2, 3, 4]),
                           (INHERITED, [1, 2, 3, 4, 5]),
                           (ROTATED, [110, 111, 112, 113])):
            js = self.index(pdf, pages)
            xml = self.boxes(pdf, pages)
            self.assertEqual(len(js), len(xml))
            for offset, (index_page, xml_page) in enumerate(zip(js, xml)):
                for line in xml_page.lines:
                    text = line.text.strip()
                    if len(text) < 4:
                        continue        # too short to be a meaningful probe
                    # A slice from the middle, so the probe crosses whatever
                    # span boundaries the line happens to contain.
                    start = max(0, len(text) // 2 - 3)
                    probe = text[start:start + 6]
                    self.assertEqual(
                        candidate_pages([index_page], probe), [0],
                        "%s page %d: index misses %r from line %r"
                        % (os.path.basename(pdf), pages[offset], probe,
                           line.text))

    # Two pages of the pstricks manual defeat the index: their headings are
    # set along a curve, so the glyphs' boxes have no reading order that
    # reproduces the line mutool builds from them. Named rather than
    # tolerated as a rate, so that a regression anywhere else still fails.
    KNOWN_UNINDEXABLE = {149, 162}

    def test_the_index_misses_nothing_across_a_wide_sweep(self):
        """The systematic version of the test above.

        Every 5th 6-character window of every XML line on 60 pages, which is
        how the three-tier filter was arrived at: rows alone missed 10 of
        55,048 probes, adding the block concatenation left 3, and whitespace
        insensitivity accounts for the rest.
        """
        checked = 0
        misses = []
        for pdf, pages in ((SLIDES, [1, 2, 3, 4]),
                           (INHERITED, list(range(1, 22))),
                           (ROTATED, list(range(140, 175)))):
            js = self.index(pdf, pages)
            xml = self.boxes(pdf, pages)
            for offset, (index_page, xml_page) in enumerate(zip(js, xml)):
                if pages[offset] in self.KNOWN_UNINDEXABLE:
                    continue
                for line in xml_page.lines:
                    text = line.text.strip()
                    if len(text) < 4:
                        continue
                    for start in range(0, max(1, len(text) - 6), 5):
                        probe = text[start:start + 6]
                        if not pdftext.squash(probe):
                            continue
                        checked += 1
                        if candidate_pages([index_page], probe) != [0]:
                            misses.append((os.path.basename(pdf),
                                           pages[offset], probe, line.text))
        self.assertGreater(checked, 5000, "sweep did not actually run")
        self.assertEqual(misses, [], "%d of %d probes missed" % (len(misses),
                                                                 checked))

    def test_the_known_unindexable_pages_are_still_the_only_ones(self):
        """If mutool starts handling curved headings differently, the
        exclusion above becomes a lie that hides real misses."""
        page = self.boxes(ROTATED, [162])[0]
        index = self.index(ROTATED, [162])[0]
        probes = [l.text.strip()[:6] for l in page.lines
                  if len(l.text.strip()) >= 6]
        self.assertTrue(any(candidate_pages([index], p) != [0] for p in probes),
                        "page 162 now indexes cleanly; drop it from "
                        "KNOWN_UNINDEXABLE rather than leaving it excluded")

    def test_page_box_matches_geometry_even_when_rotated(self):
        """The whole coordinate story rests on this: one scale factor, no
        CropBox offset, no rotation to undo."""
        geom = MUPDF.geometry(ROTATED)
        for page in (UPRIGHT_PAGE, ROTATED_PAGE):
            got = self.boxes(ROTATED, [page])[0]
            box = geom[page - 1]
            self.assertAlmostEqual(got.width, box.w_pt, places=1)
            self.assertAlmostEqual(got.height, box.h_pt, places=1)

    def test_rotated_page_is_landscape(self):
        """Guards the fixture itself: if page 112 ever stops being the
        rotated one, the test above proves nothing."""
        self.assertGreater(self.boxes(ROTATED, [ROTATED_PAGE])[0].width,
                           self.boxes(ROTATED, [UPRIGHT_PAGE])[0].width)

    def test_highlights_land_inside_the_page(self):
        for page_no in (UPRIGHT_PAGE, ROTATED_PAGE):
            with self.subTest(page=page_no):
                page = self.boxes(ROTATED, [page_no])[0]
                # Query drawn from the page itself: a fixed word would make
                # this test silently vacuous the day the fixture changes.
                words = [w for line in page.lines for w in line.text.split()
                         if len(w) >= 3]
                self.assertTrue(words, "fixture page has no text to place")
                hits = search_page(page, words[len(words) // 2])
                self.assertTrue(hits)
                width_px = 800
                height_px = int(round(width_px * page.height / page.width))
                for hit in hits:
                    for x, y, w, h in scale_rects(hit_rects(page, hit),
                                                  page.width, width_px):
                        self.assertGreaterEqual(x, 0)
                        self.assertGreaterEqual(y, 0)
                        self.assertLessEqual(x + w, width_px + 1)
                        self.assertLessEqual(y + h, height_px + 1)

    def test_a_hit_is_narrower_than_its_line(self):
        """The point of using char quads at all: a one-word match must not
        paint the whole line."""
        page = self.boxes(SLIDES, [1])[0]
        target = None
        for i, line in enumerate(page.lines):
            if len(line.text.split()) > 1:
                target = (i, line.text.split()[0])
                break
        self.assertIsNotNone(target, "no multi-word line in the fixture")
        i, word = target
        hits = [h for h in search_page(page, word) if h.line == i]
        self.assertTrue(hits)
        rects = hit_rects(page, hits[0])
        span = max(r[2] for r in rects) - min(r[0] for r in rects)
        line_span = page.lines[i].box[2] - page.lines[i].box[0]
        self.assertLess(span, line_span)

    def test_stext_is_not_offered_by_a_backend_that_cannot_do_it(self):
        from renderer import Backend
        self.assertIsNone(Backend.stext(None, "x.pdf", [1]))



class TestSearchSession(unittest.TestCase):
    """The navigation policy, including the answers it must refuse to give.

    Three independent reviewers of an earlier design flagged the same
    blocker: a search issued before the background index finishes has no
    candidates, and answering "no matches" there is a lie the user cannot
    tell from the truth. PENDING exists for that, and most of these tests
    are about when it -- and not NONE -- has to come back.
    """

    def session(self, n_pages=5, query="x", start=0):
        return pdftext.SearchSession(query, n_pages, start)

    def index_all(self, s, candidates=()):
        s.indexed = set(range(s.n_pages))
        s.candidates = set(candidates)

    def hit(self, page, n=1):
        return [Hit(page, 0, i, i + 1) for i in range(n)]

    # -- the pending contract --------------------------------------------

    def test_pending_before_anything_is_indexed(self):
        s = self.session()
        self.assertEqual(s.advance(), (pdftext.PENDING, 0, 5))

    def test_pending_while_the_index_is_partial_and_nothing_found_yet(self):
        s = self.session()
        s.add_index_chunk([Page([Line("nothing", (0, 0, 1, 1))])], 0)
        self.assertEqual(s.advance(), (pdftext.PENDING, 1, 5))

    def test_none_only_once_every_page_is_indexed(self):
        s = self.session()
        self.index_all(s)
        self.assertEqual(s.advance(), (pdftext.NONE,))

    def test_a_hit_beats_an_incomplete_index(self):
        """Finding something is always better than reporting progress."""
        s = self.session()
        s.indexed = {0, 1}
        s.candidates = {1}
        s.record_page(1, self.hit(1))
        self.assertEqual(s.advance(), (pdftext.HIT, 1, 0))

    def test_pending_when_all_known_candidates_are_exhausted(self):
        """An unindexed page may still turn out to match, so an exhausted
        candidate list is not the end of the search."""
        s = self.session()
        s.indexed = {0, 1}
        s.candidates = {1}
        s.record_page(1, [])
        self.assertEqual(s.advance(), (pdftext.PENDING, 2, 5))

    # -- walking ----------------------------------------------------------

    def test_need_asks_for_the_first_unresolved_candidate(self):
        s = self.session()
        self.index_all(s, [3])
        self.assertEqual(s.advance(), (pdftext.NEED, 3))

    def test_walk_starts_at_the_page_being_read(self):
        s = self.session(start=2)
        self.index_all(s, [0, 4])
        self.assertEqual(s.advance(), (pdftext.NEED, 4))

    def test_walk_wraps_to_the_start(self):
        s = self.session(start=3)
        self.index_all(s, [1])
        self.assertEqual(s.advance(), (pdftext.NEED, 1))

    def test_backwards_walks_the_other_way(self):
        s = self.session(start=3)
        self.index_all(s, [1, 4])
        self.assertEqual(s.advance(-1), (pdftext.NEED, 1))

    def test_several_hits_on_one_page_are_stepped_through(self):
        s = self.session()
        self.index_all(s, [2])
        s.record_page(2, self.hit(2, 3))
        self.assertEqual(s.advance(), (pdftext.HIT, 2, 0))
        self.assertEqual(s.advance(), (pdftext.HIT, 2, 1))
        self.assertEqual(s.advance(), (pdftext.HIT, 2, 2))

    def test_stepping_past_the_last_hit_moves_to_the_next_page(self):
        s = self.session()
        self.index_all(s, [1, 3])
        s.record_page(1, self.hit(1))
        s.record_page(3, self.hit(3))
        self.assertEqual(s.advance(), (pdftext.HIT, 1, 0))
        self.assertEqual(s.advance(), (pdftext.HIT, 3, 0))

    def test_backwards_enters_a_page_at_its_last_hit(self):
        s = self.session(start=4)
        self.index_all(s, [2])
        s.record_page(2, self.hit(2, 3))
        self.assertEqual(s.advance(-1), (pdftext.HIT, 2, 2))
        self.assertEqual(s.advance(-1), (pdftext.HIT, 2, 1))

    def test_a_single_hit_wraps_back_to_itself(self):
        s = self.session()
        self.index_all(s, [2])
        s.record_page(2, self.hit(2))
        self.assertEqual(s.advance(), (pdftext.HIT, 2, 0))
        self.assertEqual(s.advance(), (pdftext.HIT, 2, 0))

    # -- the things that must not be asked for twice ---------------------

    def test_a_candidate_with_no_real_hits_is_never_asked_for_again(self):
        """The index is deliberately over-inclusive, so this is the normal
        case, not an error. Re-asking costs a subprocess every poll tick."""
        s = self.session()
        self.index_all(s, [1])
        self.assertEqual(s.advance(), (pdftext.NEED, 1))
        s.record_page(1, [])
        self.assertEqual(s.advance(), (pdftext.NONE,))

    def test_a_failed_page_is_skipped_not_retried(self):
        s = self.session()
        self.index_all(s, [1, 3])
        s.mark_failed(1)
        s.record_page(3, self.hit(3))
        self.assertEqual(s.advance(), (pdftext.HIT, 3, 0))

    def test_every_candidate_failing_still_terminates(self):
        s = self.session()
        self.index_all(s, [1, 2])
        s.mark_failed(1)
        s.mark_failed(2)
        self.assertEqual(s.advance(), (pdftext.NONE,))

    # -- batching ---------------------------------------------------------

    def test_unresolved_candidates_come_back_in_walk_order(self):
        """One measured query proposed 204 pages of which 183 had no hits,
        45 of them consecutive -- one subprocess each is seconds of
        silence."""
        s = self.session(n_pages=10)
        self.index_all(s, [1, 4, 7, 9])
        self.assertEqual(s.unresolved_candidates(1, 4, 3), [4, 7, 9])

    def test_unresolved_candidates_skip_what_is_already_known(self):
        s = self.session(n_pages=10)
        self.index_all(s, [1, 4, 7])
        s.record_page(4, [])
        s.mark_failed(7)
        self.assertEqual(s.unresolved_candidates(1, 0, 5), [1])

    # -- edges ------------------------------------------------------------

    def test_an_empty_query_finds_nothing_and_does_not_wait(self):
        s = self.session(query="   ")
        self.assertEqual(s.advance(), (pdftext.NONE,))

    def test_an_empty_document_finds_nothing(self):
        self.assertEqual(self.session(n_pages=0).advance(), (pdftext.NONE,))

    def test_start_page_is_clamped_into_the_document(self):
        self.assertEqual(pdftext.SearchSession("x", 3, 99).start_page, 2)

    def test_forget_drops_the_document_but_keeps_the_query(self):
        s = self.session()
        self.index_all(s, [1])
        s.record_page(1, self.hit(1))
        s.advance()
        s.forget()
        self.assertEqual(s.query, "x")
        self.assertIsNone(s.cursor)
        self.assertEqual(s.advance(), (pdftext.PENDING, 0, 5))

    def test_current_survives_a_page_being_re_recorded_shorter(self):
        """A reload can shrink a page's hits under the cursor."""
        s = self.session()
        self.index_all(s, [1])
        s.record_page(1, self.hit(1, 3))
        s.advance()
        s.advance()
        s.record_page(1, self.hit(1, 1))
        self.assertIsNone(s.current())

    def test_add_index_chunk_maps_offsets_from_first_page(self):
        s = self.session(n_pages=10, query="find")
        pages = [Page([Line("nothing", (0, 0, 1, 1))], probes=["nothing"]),
                 Page([Line("findme", (0, 0, 1, 1))], probes=["findme"])]
        s.add_index_chunk(pages, 6)
        self.assertEqual(s.candidates, {7})
        self.assertEqual(s.indexed, {6, 7})


class TestTheWalkAndTheIndexOrder(unittest.TestCase):
    """The index reads the chunk on screen first (index-order design v2,
    rows P1-P3), and the walk stays master's: a hit beats an incomplete
    index (his decision to Q1, 2026-11-09: (b)). What changes is that the
    walk counts the pages not indexed yet that it passed, so the status line
    can say so, and says which page it waits on, so the index reads it
    next."""

    def hit(self, page, n=1):
        return [Hit(page, 0, i, i + 1) for i in range(n)]

    def test_P1_a_hit_beyond_unread_pages_counts_them(self):
        """Reader on p. 101 of 256, pages 1-64 indexed, a match on p. 4:
        the walk passes the 156 unread pages 101-256 to answer it."""
        s = pdftext.SearchSession("x", 256, 100)
        s.indexed = set(range(64))
        s.candidates = {3}
        s.record_page(3, self.hit(3))
        self.assertEqual(s.advance(), (pdftext.HIT, 3, 0))
        self.assertEqual(s.unread_passed, 156)

    def test_P2_none_passed_inside_the_indexed_run(self):
        """test_a_hit_beats_an_incomplete_index's own case: page 0 is
        passed, but it is indexed."""
        s = pdftext.SearchSession("x", 5, 0)
        s.indexed = {0, 1}
        s.candidates = {1}
        s.record_page(1, self.hit(1))
        self.assertEqual(s.advance(), (pdftext.HIT, 1, 0))
        self.assertEqual(s.unread_passed, 0)

    def test_P2_the_next_hit_on_the_cursors_page_passes_none(self):
        s = pdftext.SearchSession("x", 10, 6)
        s.indexed = {0, 1, 2}
        s.candidates = {1}
        s.record_page(1, self.hit(1, 2))
        self.assertEqual(s.advance(), (pdftext.HIT, 1, 0))
        self.assertEqual(s.unread_passed, 4)        # pages 7-10 passed
        self.assertEqual(s.advance(), (pdftext.HIT, 1, 1))
        self.assertEqual(s.unread_passed, 0)

    def test_P2_any_other_outcome_passes_none(self):
        s = pdftext.SearchSession("x", 10, 6)
        s.indexed = {0, 1, 2}
        s.candidates = {1}
        s.record_page(1, self.hit(1))
        s.advance()
        s.record_page(1, [])
        s.cursor = None
        self.assertEqual(s.advance()[0], pdftext.PENDING)
        self.assertEqual(s.unread_passed, 0)

    def test_P3_first_unread_from_start_page_and_wrapping(self):
        s = pdftext.SearchSession("x", 10, 6)
        s.indexed = {6, 7}
        self.assertEqual(s.first_unread(1), 8)
        self.assertEqual(s.first_unread(-1), 5)
        s.indexed = {6, 7, 8, 9}
        self.assertEqual(s.first_unread(1), 0)      # wraps past the end
        s.indexed = {0, 1, 2, 3, 4, 5, 6}
        self.assertEqual(s.first_unread(-1), 9)     # and past the start
        s.indexed = set(range(10))
        self.assertIsNone(s.first_unread(1))
        self.assertIsNone(s.first_unread(-1))

    def test_P3_first_unread_from_the_cursors_next_page(self):
        s = pdftext.SearchSession("x", 10, 0)
        s.indexed = {2, 3, 4}
        s.candidates = {3}
        s.record_page(3, self.hit(3))
        s.cursor = (3, 0)
        self.assertEqual(s.first_unread(1), 5)
        self.assertEqual(s.first_unread(-1), 1)
        s.indexed = set(range(10)) - {3}
        self.assertEqual(s.first_unread(1), 3)      # its own page, last

    def test_P3_first_unread_follows_a_reload_that_shortened_the_file(self):
        """A1: a step taken in the reload's geometry read, on verify.pdf
        (70 pages) at p. 66; the file is now 21 pages. _reloaded sets
        n_pages and clamps start_page, and the walk's first unread page is
        the new document's, computed then, not stored at the step."""
        s = pdftext.SearchSession("the", 70, 65)
        s.forget()
        self.assertEqual(s.advance(), (pdftext.PENDING, 0, 70))
        s.n_pages = 21
        s.start_page = min(s.start_page, s.n_pages - 1)
        s.forget()
        self.assertEqual(s.first_unread(1), 20)

    def test_P3_an_empty_document_waits_on_nothing(self):
        self.assertIsNone(pdftext.SearchSession("x", 0).first_unread(1))


class TestTheWalkAfterAReload(unittest.TestCase):
    """D1b (design round 2, his decision 2026-11-22 "ok, b"): after a
    reload F3 goes on from the old match's page, found again -- not from
    the search's start page. forget() keeps the old match (page, ordinal,
    the page's hits as read); the walk with no cursor starts from it: SAME
    (the page's hits equal, the ordinal inside them) is the cursor's own
    walk; CHANGED walks the page as an ordinary page, first (A1); a page
    past the new end walks from the first page (shift+F3: the last).

    Pages and ordinals 0-based. Every row puts the search's start page
    where master's walk (no place) answers elsewhere, so each fails with
    the place reverted; U7 and U13 are guards of what stays."""

    START = 8                           # master's walks start here

    def hits(self, page, spans):
        """A page's hits, one per span start, in order (ordinal = index)."""
        return [Hit(page, 0, start, start + 1) for start in spans]

    def session(self, n_pages=10):
        return pdftext.SearchSession("x", n_pages, self.START)

    def version(self, s, pages, n_pages=None, read=True, unindexed=()):
        """A document version, as a reload's index brings it: `pages`
        {page: [span, ...]} its candidates, read when `read`; the page
        count changed (and start_page clamped) as _reloaded does."""
        if n_pages is not None:
            s.n_pages = n_pages
            s.start_page = min(s.start_page, max(0, n_pages - 1))
        s.indexed = set(range(s.n_pages)) - set(unindexed)
        s.candidates = set(pages)
        if read:
            for page, spans in pages.items():
                s.record_page(page, self.hits(page, spans))

    def reload(self, s, pages, **version):
        s.forget()
        self.version(s, pages, **version)

    def step(self, s, direction, pages, failed=(), bound=20):
        """One F3 (or shift+F3) as the Viewer drives it: every NEED answered
        from `pages`; a page in `failed` fails its read again (mark_failed),
        as the backend contract has it. A walk that keeps asking ends the
        row at `bound` NEEDs."""
        for _ in range(bound):
            outcome = s.advance(direction)
            if outcome[0] != pdftext.NEED:
                return outcome
            page = outcome[1]
            if page in failed:
                s.mark_failed(page)
            else:
                s.record_page(page, self.hits(page, pages.get(page, [])))
        self.fail("the walk asked for a page %d times" % bound)

    V1 = {2: [1], 4: [1, 5, 9], 7: [3]}

    def test_U1_forget_with_a_cursor_keeps_the_old_match(self):
        s = self.session()
        self.version(s, self.V1)
        s.cursor = (4, 1)
        read = s.resolved[4]
        s.forget()
        self.assertEqual(s.old_match, (4, 1, self.hits(4, [1, 5, 9])))
        self.assertIsNot(s.old_match[2], read)
        self.assertIsNone(s.cursor)
        self.assertEqual(s.advance(), (pdftext.PENDING, 0, 10))

    def test_U2_same_goes_on_past_the_old_match(self):
        """Master from the start page: forward p.2's, backward p.7's."""
        for cursor, direction, answer in (((4, 1), 1, (4, 2)),
                                          ((4, 1), -1, (4, 0)),
                                          ((4, 2), 1, (7, 0)),
                                          ((4, 0), -1, (2, 0))):
            s = self.session()
            self.version(s, self.V1)
            s.cursor = cursor
            self.reload(s, self.V1)
            self.assertEqual(self.step(s, direction, self.V1),
                             (pdftext.HIT,) + answer, (cursor, direction))

    def test_U3_changed_walks_the_page_from_its_first_match(self):
        new = {2: [1], 4: [1, 5, 7, 9], 7: [3]}
        for direction, answer in ((1, (4, 0)), (-1, (4, 3))):
            s = self.session()
            self.version(s, self.V1)
            s.cursor = (4, 1)
            self.reload(s, new)
            self.assertEqual(self.step(s, direction, new),
                             (pdftext.HIT,) + answer, direction)

    def test_U3b_a_fix_or_a_reflow_passes_nothing_on_the_page(self):
        """A1's S1: P "A B C D", cursor B; A and B fixed, P "C D": C. S3, a
        reflow: P "A B", cursor B; A and B pushed onto P-1, C up from P+1:
        C."""
        old = {2: [1], 4: [10, 20, 30, 40], 7: [3]}
        new = {2: [1], 4: [30, 40], 7: [3]}
        s = self.session()
        self.version(s, old)
        s.cursor = (4, 1)
        self.reload(s, new)
        self.assertEqual(self.step(s, 1, new), (pdftext.HIT, 4, 0))
        self.assertEqual(s.current(), Hit(4, 0, 30, 31))
        old = {3: [5], 4: [10, 20], 5: [30]}
        new = {3: [5, 50, 60], 4: [1], 5: []}
        s = self.session()
        self.version(s, old)
        s.cursor = (4, 1)
        self.reload(s, new)
        self.assertEqual(self.step(s, 1, new), (pdftext.HIT, 4, 0))

    def test_U3c_shift_f3_on_a_page_with_a_match_added_above(self):
        """A4: P "A B", cursor B; P "new A B": shift+F3 B, A, new --
        nothing on P passed (C1b, the mirror of A1)."""
        s = self.session()
        self.version(s, {2: [1], 4: [20, 30]})
        s.cursor = (4, 1)
        new = {2: [1], 4: [5, 25, 35]}
        self.reload(s, new)
        self.assertEqual([self.step(s, -1, new) for _ in range(4)],
                         [(pdftext.HIT, 4, 2), (pdftext.HIT, 4, 1),
                          (pdftext.HIT, 4, 0), (pdftext.HIT, 2, 0)])

    def test_U3d_the_same_count_with_a_span_moved_is_changed(self):
        """Spec check finding 1: SAME is the hit LISTS equal, not their
        counts. P "A B", cursor A; A fixed and a match added after B: P
        "B X", the same count -- F3 lands on B, not X."""
        s = self.session()
        self.version(s, {2: [1], 7: [2, 10], 9: [4]})
        s.cursor = (7, 0)
        new = {2: [1], 7: [2, 20], 9: [4]}
        self.reload(s, new)
        self.assertEqual(self.step(s, 1, new), (pdftext.HIT, 7, 0))

    def test_U4_fewer_matches_than_the_ordinal(self):
        new = {2: [1], 4: [1, 5], 7: [3]}
        for direction, answer in ((1, (4, 0)), (-1, (4, 1))):
            s = self.session()
            self.version(s, self.V1)
            s.cursor = (4, 2)
            self.reload(s, new)
            self.assertEqual(self.step(s, direction, new),
                             (pdftext.HIT,) + answer, direction)

    def test_U4b_an_ordinal_past_the_old_list_is_changed(self):
        """Spec check finding 9: a cursor's ordinal past its page's list as
        read (a live row of an older list previewed on a re-read page) is
        not SAME even when the lists are equal: the page is walked from
        its first match (shift+F3: its last), never left at once."""
        for direction, answer in ((1, (4, 0)), (-1, (4, 1))):
            s = self.session()
            self.version(s, {2: [1], 4: [1, 5], 7: [3]})
            s.cursor = (4, 3)
            self.reload(s, {2: [1], 4: [1, 5], 7: [3]})
            self.assertEqual(self.step(s, direction, {}),
                             (pdftext.HIT,) + answer, direction)

    def test_U4c_a_cursor_on_a_page_not_read_yet_reads_it_first(self):
        """Triage 042 (D1b attack A5): a reload of the same bytes, then a
        list row previewed -- the cursor on a candidate page whose hits
        this version has not read. F3 asks for the page first and goes on
        to its next match, shift+F3 to its previous one; it skipped the
        rest of the page. A failed page is never asked for. Revert: the
        cursor's walk without its NEED."""
        for cursor, direction, answer in (((4, 0), 1, (4, 1)),
                                          ((4, 2), -1, (4, 1))):
            s = self.session()
            self.version(s, self.V1)
            self.reload(s, self.V1, read=False)
            s.cursor = cursor               # the preview's
            self.assertEqual(s.advance(direction), (pdftext.NEED, 4))
            self.assertEqual(self.step(s, direction, self.V1),
                             (pdftext.HIT,) + answer, (cursor, direction))
        s = self.session()
        self.version(s, self.V1)
        self.reload(s, self.V1, read=False)
        s.mark_failed(4)
        s.cursor = (4, 0)
        self.assertEqual(self.step(s, 1, self.V1), (pdftext.HIT, 7, 0))

    def test_U5_the_page_no_candidate_now(self):
        new = {2: [1], 7: [3]}
        for direction, answer in ((1, (7, 0)), (-1, (2, 0))):
            s = self.session()
            self.version(s, self.V1)
            s.cursor = (4, 0)
            self.reload(s, new)
            self.assertEqual(self.step(s, direction, new),
                             (pdftext.HIT,) + answer, direction)

    def test_U6_the_page_past_the_new_end(self):
        """10 pages -> 5, the new last page holding matches: forward from
        the first page (not the last page's), backward the last page's.
        Master: from the clamped start page (3 here)."""
        new = {1: [3], 4: [2, 6]}
        for direction, answer in ((1, (1, 0)), (-1, (4, 1))):
            s = pdftext.SearchSession("x", 10, 3)
            self.version(s, {8: [1]})
            s.cursor = (8, 0)
            self.reload(s, new, n_pages=5)
            self.assertEqual(self.step(s, direction, new),
                             (pdftext.HIT,) + answer, direction)

    def test_U7_nothing_anywhere_is_none_and_the_old_match_stays(self):
        """Guard: a query that matches nothing now says so; a later reload
        may bring matches back."""
        s = self.session()
        self.version(s, self.V1)
        s.cursor = (4, 1)
        self.reload(s, {})
        self.assertEqual(self.step(s, 1, {}), (pdftext.NONE,))
        self.assertEqual(s.old_match[:2], (4, 1))

    def test_U8_two_reloads_with_no_landing_keep_the_first_old_match(self):
        s = self.session()
        self.version(s, self.V1)
        s.cursor = (4, 1)
        self.reload(s, {2: [1], 4: [1, 5], 7: [3]})
        self.reload(s, self.V1)
        self.assertEqual(s.old_match, (4, 1, self.hits(4, [1, 5, 9])))
        self.assertEqual(self.step(s, 1, self.V1), (pdftext.HIT, 4, 2))

    def test_U9_a_landing_between_two_reloads_moves_the_old_match(self):
        s = self.session()
        self.version(s, self.V1)
        s.cursor = (4, 1)
        self.reload(s, self.V1)
        self.assertEqual(self.step(s, 1, self.V1), (pdftext.HIT, 4, 2))
        self.reload(s, self.V1)
        self.assertEqual(s.old_match[:2], (4, 2))
        self.assertEqual(self.step(s, 1, self.V1), (pdftext.HIT, 7, 0))

    def test_U10_the_page_unread_is_asked_first_unindexed_is_passed(self):
        for direction in (1, -1):
            s = self.session()
            self.version(s, self.V1)
            s.cursor = (4, 1)
            self.reload(s, self.V1, read=False)
            self.assertEqual(s.advance(direction), (pdftext.NEED, 4))
        s = self.session()
        self.version(s, self.V1)
        s.cursor = (4, 1)
        new = {2: [1], 7: [3]}
        self.reload(s, new, unindexed=(4, 5))
        self.assertEqual(self.step(s, 1, new), (pdftext.HIT, 7, 0))
        self.assertEqual(s.unread_passed, 2)

    def test_U11_first_unread_starts_at_the_old_match(self):
        s = self.session()
        self.version(s, self.V1)
        s.cursor = (4, 1)
        s.forget()
        self.assertEqual((s.first_unread(1), s.first_unread(-1)), (4, 4))
        s.indexed = {4}
        self.assertEqual((s.first_unread(1), s.first_unread(-1)), (5, 3))
        s = pdftext.SearchSession("x", 10, 2)
        self.version(s, {8: [1]})
        s.cursor = (8, 0)
        s.forget()
        s.n_pages = 5
        self.assertEqual((s.first_unread(1), s.first_unread(-1)), (0, 4))

    def test_U12_the_only_match_on_the_page_wraps_onto_itself(self):
        only = {4: [5]}
        for direction in (1, -1):
            s = self.session()
            self.version(s, only)
            s.cursor = (4, 0)
            self.reload(s, only)
            self.assertEqual(self.step(s, direction, only),
                             (pdftext.HIT, 4, 0), direction)

    def test_U13_no_cursor_and_no_old_match_is_the_start_page(self):
        """Guard: as today (pins test_P3_first_unread_follows_a_reload_
        that_shortened_the_file's premise)."""
        s = self.session()
        self.version(s, self.V1)
        self.reload(s, self.V1)
        self.assertIsNone(s.old_match)
        self.assertEqual(self.step(s, 1, self.V1), (pdftext.HIT, 2, 0))
        self.assertEqual(s.first_unread(1), None)

    def test_U14_the_old_page_never_read_is_changed(self):
        """The cursor on a page the session had not read (X-A5's form):
        old hits unknown, never SAME."""
        s = self.session()
        self.version(s, self.V1)
        del s.resolved[4]
        s.cursor = (4, 2)
        self.reload(s, self.V1)
        self.assertIsNone(s.old_match[2])
        self.assertEqual(self.step(s, 1, self.V1), (pdftext.HIT, 4, 0))

    def test_U15_the_page_failed_after_the_reload_is_never_asked(self):
        """Spec check finding 2: P's text fails after the reload: the walk
        goes on to the next candidate (shift+F3: the previous); asking for
        P again would park F3 under "searching page P..." for a read that
        never happens."""
        for direction, answer in ((1, (7, 0)), (-1, (2, 0))):
            s = self.session()
            self.version(s, self.V1)
            s.cursor = (4, 1)
            self.reload(s, self.V1, read=False)
            self.assertEqual(self.step(s, direction, self.V1, failed={4}),
                             (pdftext.HIT,) + answer, direction)


class TestAbsorbRetainedIndex(unittest.TestCase):
    """The index belongs to the document, not to a query.

    Keeping it only inside a SearchSession meant the second search in a tab
    started from nothing: it created a fresh session, found no indexed
    pages, returned PENDING and parked forever with no job outstanding to
    wake it -- while the index it needed had just been discarded with the
    previous session. Reproduced by driving the real viewer with Sublime
    stubbed; absorb() is what makes a new query derive its candidates from
    strings already in memory.
    """

    def probes(self):
        return {0: ("alphabeta",), 1: ("betagamma",), 2: ("betagamma",)}

    def test_absorb_marks_pages_indexed(self):
        s = pdftext.SearchSession("alpha", 3)
        s.absorb(self.probes())
        self.assertEqual(s.indexed, {0, 1, 2})
        self.assertTrue(s.index_complete())

    def test_a_second_query_finds_its_own_candidates(self):
        first = pdftext.SearchSession("alpha", 3)
        first.absorb(self.probes())
        self.assertEqual(first.candidates, {0})
        second = pdftext.SearchSession("gamma", 3)
        second.absorb(self.probes())
        self.assertEqual(second.candidates, {1, 2})

    def test_an_absorbed_session_answers_instead_of_waiting(self):
        """The exact failure: PENDING with nothing outstanding to resume."""
        s = pdftext.SearchSession("nowhere", 3)
        s.absorb(self.probes())
        self.assertEqual(s.advance(), (pdftext.NONE,))

    def test_absorb_is_whitespace_insensitive_like_the_index(self):
        s = pdftext.SearchSession("alpha beta", 1)
        s.absorb({0: ("alphabeta",)})
        self.assertEqual(s.candidates, {0})

    def test_absorb_returns_only_the_pages_it_newly_proposes(self):
        """What _deliver_index asks bands for (reload-bands): a page that
        was a candidate already, or is none, is not in it."""
        s = pdftext.SearchSession("gamma", 3)
        self.assertEqual(s.absorb({0: ("alphabeta",), 1: ("betagamma",)}),
                         {1})
        self.assertEqual(s.absorb({1: ("betagamma",), 2: ("betagamma",)}),
                         {2})
        self.assertEqual(s.candidates, {1, 2})
        regex = pdftext.SearchSession("g.mma", 3, flags=pdftext.Flags(
            regex=True))
        self.assertEqual(regex.absorb({0: ("alphabeta",)}), {0})
        self.assertEqual(regex.absorb({0: ("alphabeta",), 1: ("x",)}), {1})

    def test_probes_of_prefers_the_precomputed_haystacks(self):
        page = Page([Line("ignored", (0, 0, 1, 1))], probes=["kept"])
        self.assertEqual(pdftext.probes_of(page), ("kept",))

    def test_probes_of_falls_back_to_the_lines(self):
        page = Page([Line("Some Text", (0, 0, 1, 1))])
        self.assertEqual(pdftext.probes_of(page), ("sometext",))

    def test_a_page_with_no_text_contributes_no_haystack(self):
        """How a scanned PDF is recognised: every page indexes to nothing."""
        self.assertEqual(pdftext.probes_of(Page([])), ())


class TestDiacritics(unittest.TestCase):
    """A German or French document has to be searchable in its own words.

    mutool reports accented text two ways depending on the document's
    encoding -- composed (U+00F6), or a standalone accent glyph followed by
    the base letter, which is what pdflatex emits without fontenc -- and a
    reader types a third thing.
    """

    def test_every_spelling_folds_together(self):
        for text in ("Größe", "Grösse", "Grosse", "GRÖSSE"):
            self.assertEqual(fold(text)[0], "grosse", text)

    def test_a_standalone_accent_is_dropped(self):
        # "G¨anse" is what an unencoded pdflatex page really contains:
        # measured 2026-09-23, the accent comes before its letter, in all
        # four fonts probed. "Ga¨nse" is kept here anyway -- a query is not
        # mutool's output, and dropping the mark whichever side it fell on
        # is what makes fold() indifferent to the order at all.
        self.assertEqual(fold("G¨anse")[0], "ganse")
        self.assertEqual(fold("Ga¨nse")[0], "ganse")
        self.assertEqual(fold("Gänse")[0], "ganse")

    def test_the_index_map_still_names_a_source_character(self):
        for text in ("café", "Größe", "ﬁn"):
            folded, index_map = fold(text)
            self.assertEqual(len(folded), len(index_map), text)
            self.assertTrue(all(0 <= i < len(text) for i in index_map), text)

    def test_a_dropped_accent_costs_no_position(self):
        # The accent contributes nothing, so the letters after it still map
        # to themselves and a highlight lands on the right glyph.
        folded, index_map = fold("a¨b")
        self.assertEqual(folded, "ab")
        self.assertEqual(index_map, [0, 2])


class TestUmlautDigraphs(unittest.TestCase):
    """"Groesse" is how German writes "Größe" where an umlaut cannot be typed.

    fold()'s first form drops the mark, so "Größe", "Grösse" and "Grosse"
    already meet at "grosse" -- but "Groesse" does not, and neither does a
    query for "Größe" against a page that spells it out. The second form is
    for those, and the two are compared like with like: a form that only
    ever ADDS hits on a line with an umlaut in it cannot invent one anywhere
    else, which a collapsing rule ("oe" -> "o" everywhere) would.
    """

    def page(self, *lines):
        return Page([Line(text, (0.0, 0.0, 10.0, 10.0)) for text in lines])

    def found(self, page, query):
        return [page.lines[hit.line].text[hit.start:hit.end]
                for hit in search_page(page, query)]

    def test_the_digraph_spelling_finds_the_umlaut(self):
        page = self.page("Die Größe der Sache")
        self.assertEqual(self.found(page, "Groesse"), ["Größe"])

    def test_the_umlaut_finds_the_digraph_spelling(self):
        page = self.page("Die Groesse der Sache")
        self.assertEqual(self.found(page, "Größe"), ["Groesse"])

    def test_every_spelling_still_finds_the_umlaut(self):
        page = self.page("Die Größe der Sache")
        for query in ("Größe", "Grösse", "Grosse", "Groesse", "GROESSE"):
            self.assertEqual(self.found(page, query), ["Größe"], query)

    def test_one_occurrence_is_one_hit(self):
        # Both forms answer "Grösse" on a page that spells it "Größe", and
        # find-next must not walk the same band twice.
        page = self.page("Die Größe der Sache")
        self.assertEqual(len(search_page(page, "Grösse")), 1)

    def test_a_standalone_accent_on_either_side_of_its_letter(self):
        for text in ("Gr¨oße", "Ga¨nse"):
            self.assertIn("e", fold(text, digraph=True)[0], text)
        self.assertEqual(fold("Gr¨oße", digraph=True)[0], "groesse")
        self.assertEqual(fold("Ga¨nse", digraph=True)[0], "gaense")

    def test_english_words_are_not_collapsed(self):
        # The reason this is two forms and not one. Under a collapsing rule
        # "poem" and "pom" are the same word and "que" matches the q of
        # every "quantum".
        page = self.page("a poem about pom", "a question of quantum")
        self.assertEqual(self.found(page, "poem"), ["poem"])
        self.assertEqual(self.found(page, "pom"), ["pom"])
        self.assertEqual(self.found(page, "quantum"), ["quantum"])

    def test_the_index_filter_proposes_the_page_for_both_spellings(self):
        page = self.page("Die Größe der Sache")
        for query in ("Größe", "Grosse", "Groesse"):
            self.assertEqual(candidate_pages([page], query), [0], query)

    def test_the_filter_survives_a_probe_that_straddles_a_digraph(self):
        # A collapsing rule broke exactly this: "ue. In" collapses to
        # "u. In" while the probe taken from it collapses to itself, and the
        # substring relation the index rests on is gone.
        page = self.page("rotate followed by a value. In the case of it")
        self.assertEqual(candidate_pages([page], "e. In "), [0])


class TestFindFlags(unittest.TestCase):
    """The find panel's toggles, which have to mean something or come off.

    A control that is on and changes nothing is the failure this milestone
    exists to avoid, and it is worse than a control that says it cannot.
    """

    def page(self, *lines):
        return Page([Line(text, (0.0, 0.0, 10.0, 10.0)) for text in lines])

    def found(self, page, query, **kw):
        return [page.lines[hit.line].text[hit.start:hit.end]
                for hit in search_page(page, query, flags=Flags(**kw))]

    SAMPLE = ("The Grosse Größe of grossest things", "a GROSSE shout")

    def test_case_insensitive_is_still_the_default(self):
        page = self.page(*self.SAMPLE)
        self.assertEqual(self.found(page, "grosse"),
                         ["Grosse", "Größe", "grosse", "GROSSE"])

    def test_case_sensitive_keeps_the_typography_folding(self):
        # Case is case; a ligature is still two letters and an umlaut is
        # still an umlaut, so "Grosse" must still find "Größe".
        page = self.page(*self.SAMPLE)
        self.assertEqual(self.found(page, "Grosse", case=True),
                         ["Grosse", "Größe"])
        self.assertEqual(self.found(page, "grosse", case=True), ["grosse"])

    def test_whole_word_drops_the_substring_match(self):
        page = self.page(*self.SAMPLE)
        self.assertEqual(self.found(page, "grosse", whole_word=True),
                         ["Grosse", "Größe", "GROSSE"])

    def test_regex_matches_the_raw_text_not_the_folded_form(self):
        # The one mode where what is on the page is what is matched:
        # someone writing a pattern is working at the level of characters,
        # and folding the pattern would rewrite their character classes.
        page = self.page(*self.SAMPLE)
        self.assertEqual(self.found(page, "Gr.+?e", regex=True, case=True),
                         ["Grosse", "Größe"])
        # The sharp form of it. A literal "Grosse" finds "Größe", because
        # folding is what that mode is for; the same characters as a pattern
        # do not, because "ö" and "ß" are on the page and "o" and "s" are
        # not. Both are right, and they are right for different reasons.
        self.assertIn("Größe", self.found(page, "Grosse"))
        self.assertNotIn("Größe", self.found(page, "Grosse", regex=True))
        self.assertIn("Größe", self.found(page, "Gr[oö][sß]+e", regex=True))

    def test_regex_and_whole_word_together(self):
        page = self.page(*self.SAMPLE)
        self.assertEqual(self.found(page, "gross", regex=True,
                                    whole_word=True), [])
        self.assertEqual(self.found(page, "grosse", regex=True,
                                    whole_word=True), ["Grosse", "GROSSE"])

    def test_an_empty_regex_match_is_not_a_hit(self):
        # "a*" matches nothing at every position, and a band on nothing is
        # a band the reader cannot see and cannot walk past.
        page = self.page("bbb")
        self.assertEqual(search_page(page, "a*", flags=Flags(regex=True)), [])

    def test_a_pattern_that_will_not_compile_says_so(self):
        with self.assertRaises(BadPattern):
            compile_query("(unclosed", Flags(regex=True))
        # And never raises out of a search, which runs on a worker thread.
        self.assertEqual(search_page(self.page("x"), "(unclosed",
                                     flags=Flags(regex=True)), [])

    def test_literal_matching_compiles_nothing(self):
        self.assertIsNone(compile_query("Gr.+e", Flags()))

    def test_the_filter_may_only_widen(self):
        # Case and whole-word are filtered out by the exact pass, never by
        # the index -- squash() is case-insensitive and knows no word
        # boundaries, and both of those are widenings.
        page = self.page(*self.SAMPLE)
        page.probes = list(pdftext.probes_of(page))
        for kw in ({}, {"case": True}, {"whole_word": True}):
            self.assertEqual(
                candidate_pages([page], "Grosse", flags=Flags(**kw)), [0], kw)

    def test_a_regex_makes_every_page_with_text_a_candidate(self):
        # There is no substring to filter on. Slow and honest: a filter may
        # only ever be wrong by proposing too much.
        pages = [self.page("nothing like it"), self.page(), self.page("x")]
        self.assertEqual(candidate_pages(pages, "Gr.+e",
                                         flags=Flags(regex=True)), [0, 2])


class TestRowMerging(unittest.TestCase):
    """mutool's <line> is a run, not a line of text.

    It splits a visual row wherever it sees a gap it considers significant --
    including the space between a section number and its title -- so a phrase
    spanning the split was unfindable although a reader sees one line.
    """

    def row(self, *runs):
        """XML for one block whose runs sit on a shared baseline."""
        lines = []
        for text, x0, y0 in runs:
            chars = "".join(
                '<char quad="%g %g %g %g %g %g %g %g" c="%s"/>'
                % (x0 + i * 6, y0, x0 + i * 6 + 6, y0,
                   x0 + i * 6, y0 + 10, x0 + i * 6 + 6, y0 + 10,
                   {"&": "&amp;", "<": "&lt;", '"': "&quot;"}.get(c, c))
                for i, c in enumerate(text))
            lines.append("<line>%s</line>" % chars)
        return ('<document><page id="page1" width="600" height="800">'
                '<block>%s</block></page></document>' % "".join(lines))

    def test_a_small_gap_is_a_word_space(self):
        # "1" then "Alpha", 11 px apart on a 10 px line: 1.1 line heights,
        # which is what a LaTeX section number measures on the fixtures.
        page = parse_xml(self.row(("1", 100, 100), ("Alpha", 117, 100)))[0]
        self.assertEqual([l.text for l in page.lines], ["1 Alpha"])
        self.assertEqual(len(search_page(page, "1 Alpha")), 1)

    def test_the_inserted_space_can_be_highlighted(self):
        page = parse_xml(self.row(("1", 100, 100), ("Alpha", 117, 100)))[0]
        rects = hit_rects(page, search_page(page, "1 Alpha")[0])
        self.assertTrue(rects)
        self.assertLessEqual(rects[0][0], 100.0)
        self.assertGreaterEqual(rects[0][2], 147.0)

    def test_a_wide_gap_is_a_column(self):
        # Two table cells. Joining them invents phrases that span a table.
        page = parse_xml(self.row(("Option", 100, 100),
                                  ("Description", 200, 100)))[0]
        self.assertEqual([l.text for l in page.lines],
                         ["Option", "Description"])
        self.assertEqual(search_page(page, "Option Description"), [])

    def test_two_wrapped_lines_are_not_one_row(self):
        # The bug the first version of this shipped: a run whose bounding box
        # is stretched by one tall glyph overlapped the line beneath it by
        # 59%, and a bullet was joined to the paragraph line under it.
        page = parse_xml(self.row(("first", 100, 100),
                                  ("second", 100, 113)))[0]
        self.assertEqual([l.text for l in page.lines], ["first", "second"])


@needs_mupdf
class TestTextFreeDocument(unittest.TestCase):
    """The "no text layer (probably scanned)" path, end to end.

    viewer.py distinguishes two answers a reader cannot otherwise tell
    apart: "no match for 'foo'" and "this PDF cannot be searched at all".
    It decides with one line -- `if probes: self.has_text = True` over every
    indexed page -- so the whole path is `mutool -F stext.json`, parse_json,
    probes_of, and nothing else. Every step of it is checked below, with a
    document that really has no font.

    Every assertion here is a negative, which is the failure mode that
    passes by accident: a stext call that returned an error page, a parse
    that dropped everything, or a query that was empty would all produce the
    same green. So each test that requires nothing of the scan requires the
    opposite of a fixture that does have text, through the same call.
    """

    def index(self, pdf, pages):
        return parse_json(MUPDF.stext(pdf, pages, "json"))

    def has_text(self, pages):
        """viewer.py's rule, copied: any page with any probe on it."""
        return any(pdftext.probes_of(page) for page in pages)

    def test_the_fixtures_really_carry_no_font(self):
        """The fixture's whole claim. mutool would extract text from an
        invisible OCR layer as happily as from a visible one, so 'no text
        came out' is only evidence if there was no font to begin with."""
        for pdf in (SCANNED, PHOTOGRAPH):
            with open(pdf, "rb") as f:
                raw = f.read()
            self.assertNotIn(b"/Font", raw, os.path.basename(pdf))
            self.assertNotIn(b"/Type/Font", raw, os.path.basename(pdf))

    def test_the_scan_is_a_page_of_text_and_not_a_blank_sheet(self):
        """A fixture that was white paper would satisfy every other test
        here while testing nothing. Measured at the fixture's own 496 px:
        5.9% of page 1 and 7.6% of page 2 are ink."""
        for page, expect in ((1, 0.059), (2, 0.076)):
            png = MUPDF.render(SCANNED, [page], 496, page_count=2)[page]
            w, h, rows = decode_rgb_png(png)
            ink = sum(1 for row in rows for px in row if px[1] < 200)
            self.assertAlmostEqual(ink / float(w * h), expect, places=2,
                                   msg="page %d" % page)

    def test_no_probes_on_any_page(self):
        pages = self.index(SCANNED, [1, 2])
        self.assertEqual(len(pages), 2)
        for page in pages:
            self.assertEqual(pdftext.probes_of(page), ())
            self.assertEqual(page.lines, [])

    def test_a_page_that_does_have_text_produces_probes(self):
        """The control. Without it the test above is satisfied by a broken
        stext call as well as by a scan."""
        pages = self.index(INHERITED, [1, 2])
        self.assertTrue(all(pdftext.probes_of(page) for page in pages))

    def test_no_query_makes_any_page_a_candidate(self):
        pages = self.index(SCANNED, [1, 2])
        for query in ("the", "a", "1", "Introduction", "e"):
            self.assertEqual(candidate_pages(pages, query), [],
                             "%r found a candidate on a scan" % query)

    def test_searching_a_scanned_page_directly_finds_nothing(self):
        for page in self.index(SCANNED, [1, 2]):
            self.assertEqual(search_page(page, "the"), [])

    def test_has_text_is_false_for_the_whole_document(self):
        """The value the status line is derived from."""
        self.assertFalse(self.has_text(self.index(SCANNED, [1, 2])))
        self.assertFalse(self.has_text(self.index(PHOTOGRAPH, [1, 2])))
        self.assertTrue(self.has_text(self.index(INHERITED, [1, 2])))

    def test_the_search_session_says_none_rather_than_pending(self):
        """The distinction the whole SearchSession exists for. Once every
        page is in, a text-free document has to reach NONE -- the viewer
        only reaches its "no text layer" message after `advance` stops
        saying PENDING."""
        session = pdftext.SearchSession("anything", 2)
        session.add_index_chunk(self.index(SCANNED, [1, 2]), 0)
        self.assertEqual(session.advance(), (pdftext.NONE,))

    def test_the_xml_form_still_yields_a_page_with_a_box(self):
        """The visible-page path, which is a different parser. A scanned
        page still has to lay out and still has to accept a click, so
        parse_xml must return a Page with the page size on it rather than
        nothing at all."""
        pages = parse_xml(MUPDF.stext(SCANNED, [1], "xml"))
        self.assertEqual(len(pages), 1)
        self.assertEqual((pages[0].width, pages[0].height), (595.0, 842.0))
        self.assertEqual(pages[0].lines, [])
        self.assertEqual(pdftext.span_boxes(pages[0]).tolist(), [])

    def test_page_numbers_still_agree_with_the_parse(self):
        """A count that disagrees shifts every page's text onto its
        neighbour, so the empty case has to hold it too."""
        data = MUPDF.stext(SCANNED, [1, 2], "xml")
        self.assertEqual(page_numbers(data), [1, 2])
        self.assertEqual(len(parse_xml(data)), 2)


class TestSpanAt(unittest.TestCase):
    """The hit test a click point makes possible.

    A drawn hotspot is a rectangle that must not touch its neighbour, so the
    space between two spans has to stay dead -- which in a display equation
    is most of the area. A point has no such constraint: overlap and
    proximity are resolved here, in arithmetic, against coordinates that are
    already exact.
    """

    def flat(self, *rects):
        out = array.array("f")
        for rect in rects:
            out.extend(rect)
        return out

    def test_inside_a_span_is_that_span(self):
        boxes = self.flat((10, 10, 50, 20), (10, 25, 50, 35))
        self.assertEqual(pdftext.span_at(boxes, 30, 15), 0)
        self.assertEqual(pdftext.span_at(boxes, 30, 30), 1)

    def test_the_corners_and_edges_are_inside(self):
        boxes = self.flat((10, 10, 50, 20))
        for x, y in ((10, 10), (50, 10), (10, 20), (50, 20), (10, 15)):
            self.assertEqual(pdftext.span_at(boxes, x, y), 0, (x, y))

    def test_the_gap_between_two_rows_snaps_to_the_nearer(self):
        """The bug this closes: two spans of an equation a point apart, with
        the point between them belonging to neither."""
        boxes = self.flat((10, 10, 50, 20), (10, 25, 50, 35))
        self.assertEqual(pdftext.span_at(boxes, 30, 21), 0)
        self.assertEqual(pdftext.span_at(boxes, 30, 24), 1)

    def test_far_from_everything_is_nothing_at_all(self):
        """Blank paper, a margin and a figure are not text. Snapping them
        onto the nearest line would make every press somewhere, which is
        worse than a press that does nothing: the reader cannot tell a
        wrong answer from a right one."""
        boxes = self.flat((10, 10, 50, 20))
        self.assertIsNone(pdftext.span_at(boxes, 30, 400))
        self.assertIsNone(pdftext.span_at(boxes, 400, 15))
        self.assertIsNone(pdftext.span_at(self.flat(), 30, 15))

    def test_the_tolerance_is_the_span_own_height(self):
        boxes = self.flat((10, 100, 50, 110))          # 10 pt tall
        # 0.6 of 10 pt = 6 pt of reach, in any direction.
        self.assertEqual(pdftext.span_at(boxes, 30, 115), 0)
        self.assertEqual(pdftext.span_at(boxes, 30, 115.9), 0)
        self.assertIsNone(pdftext.span_at(boxes, 30, 116.5))
        self.assertEqual(pdftext.span_at(boxes, 55, 105), 0)
        self.assertIsNone(pdftext.span_at(boxes, 57, 105))

    def test_a_small_span_is_not_beaten_for_being_small(self):
        """A subscript beside a fraction: raw distance would hand every
        near-miss to the taller neighbour, because a big box is a shorter
        walk from more places. Each candidate is scored in units of its own
        height instead."""
        big = (10.0, 100.0, 50.0, 130.0)               # 30 pt tall
        small = (52.0, 118.0, 58.0, 124.0)             # 6 pt, to its right
        boxes = self.flat(big, small)
        # 1.5 pt to the right of the small one: a quarter of its height, and
        # well within reach of the big one in raw points.
        self.assertEqual(pdftext.span_at(boxes, 59.5, 121.0), 1)

    def test_two_wrapped_lines_do_not_steal_each_other(self):
        """Consecutive lines of a paragraph are a whole leading apart --
        0.41 char-heights and up, the separation _same_baseline is built on
        -- so a press well inside one must never resolve to the other."""
        boxes = self.flat((72, 100, 500, 110), (72, 114, 500, 124))
        self.assertEqual(pdftext.span_at(boxes, 200, 101), 0)
        self.assertEqual(pdftext.span_at(boxes, 200, 123), 1)

    def test_a_degenerate_span_does_not_divide_by_zero(self):
        boxes = self.flat((10, 10, 50, 10))            # zero height
        self.assertEqual(pdftext.span_at(boxes, 30, 10), 0)
        self.assertIsNone(pdftext.span_at(boxes, 30, 12))

    @needs_mupdf
    def test_it_reads_a_real_page_the_way_the_bands_do(self):
        """Against span_boxes() itself rather than hand-packed rectangles:
        every span of a fixture page must be found at its own centre, by the
        index the bands would use."""
        page = parse_xml(MUPDF.stext(INHERITED, [1], "xml"))[0]
        boxes = pdftext.span_boxes(page)
        self.assertGreater(len(boxes) // 4, 3)
        for k in range(len(boxes) // 4):
            x0, y0, x1, y1 = boxes[k * 4:k * 4 + 4]
            got = pdftext.span_at(boxes, (x0 + x1) / 2.0, (y0 + y1) / 2.0)
            self.assertIsNotNone(got, "span %d" % k)
            # Not necessarily k: spans overlap, and the answer is "a span
            # covering this point", which is what a press means.
            gx0, gy0, gx1, gy1 = boxes[got * 4:got * 4 + 4]
            self.assertLessEqual(gx0, (x0 + x1) / 2.0 + 1e-3)
            self.assertGreaterEqual(gx1, (x0 + x1) / 2.0 - 1e-3)



class TestWordAt(unittest.TestCase):
    """The word under a point, which is what a highlight is written over.

    Line-level geometry is not enough: someone who points at one word and
    asks for a highlight has not asked for the row it sits in.
    """

    def page(self, text, top=100.0, height=10.0, left=100.0, advance=6.0):
        """One line whose characters are `advance` wide, so a coordinate
        maps to an index by arithmetic and the test says what it means."""
        chars = [(left + i * advance, top,
                  left + (i + 1) * advance, top + height)
                 for i in range(len(text))]
        box = (left, top, left + len(text) * advance, top + height)
        return Page([Line(text, box, chars)], width=612.0, height=792.0)

    def test_a_point_inside_a_word_gives_that_word(self):
        page = self.page("alpha beta gamma")
        # "beta" is characters 6..9, so 7.5 advances in is inside it.
        got = pdftext.word_at(page, 100.0 + 7.5 * 6.0, 105.0)
        self.assertEqual(got[0], "beta")
        self.assertAlmostEqual(got[1][0], 100.0 + 6 * 6.0, places=4)
        self.assertAlmostEqual(got[1][2], 100.0 + 10 * 6.0, places=4)

    def test_the_rect_is_the_word_not_the_line(self):
        page = self.page("alpha beta gamma")
        word = pdftext.word_at(page, 100.0 + 1.0 * 6.0, 105.0)[1]
        self.assertLess(word[2] - word[0], page.lines[0].box[2]
                        - page.lines[0].box[0])

    def test_the_space_between_two_words_is_neither(self):
        page = self.page("alpha beta")
        self.assertIsNone(pdftext.word_at(page, 100.0 + 5.5 * 6.0, 105.0))

    def test_trailing_punctuation_is_not_part_of_the_word(self):
        page = self.page("Grosse, weiter")
        got = pdftext.word_at(page, 100.0 + 2.0 * 6.0, 105.0)
        self.assertEqual(got[0], "Grosse")

    def test_but_a_hyphenated_word_is_one_word(self):
        page = self.page("co-operate now")
        self.assertEqual(pdftext.word_at(page, 100.0 + 1.0 * 6.0, 105.0)[0],
                         "co-operate")

    def test_a_point_beside_the_line_snaps_onto_it(self):
        """The same tolerance a press gets everywhere else: a reader aims,
        and just above a line is not nothing."""
        page = self.page("alpha beta")
        got = pdftext.word_at(page, 100.0 + 1.0 * 6.0, 96.0)
        self.assertEqual(got[0], "alpha")

    def test_but_far_away_is_nothing(self):
        page = self.page("alpha beta")
        self.assertIsNone(pdftext.word_at(page, 100.0, 400.0))
        self.assertIsNone(pdftext.word_at(page, 4000.0, 105.0))

    def test_a_line_with_no_char_boxes_answers_with_the_line(self):
        """parse_json builds lines without them, and a caller that asks
        anyway should get the line rather than a wrong word."""
        page = Page([Line("alpha beta", (100.0, 100.0, 200.0, 110.0), None)])
        got = pdftext.word_at(page, 150.0, 105.0)
        self.assertEqual(got, ("alpha beta", (100.0, 100.0, 200.0, 110.0)))

    def test_an_empty_page_has_no_words(self):
        self.assertIsNone(pdftext.word_at(Page([]), 100.0, 100.0))

    @needs_mupdf
    def test_against_a_real_page(self):
        page = parse_xml(MUPDF.stext(INHERITED, [1], "xml"))[0]
        line = page.lines[0]
        self.assertTrue(line.text.startswith("Dvipdfm"))
        left = line.box[0] + 2.0
        middle = (line.box[1] + line.box[3]) / 2.0
        got = pdftext.word_at(page, left, middle)
        self.assertEqual(got[0], "Dvipdfm")
        # And the rect really is on the word: inside the line's box, and
        # narrower than it.
        self.assertGreaterEqual(got[1][0], line.box[0] - 0.5)
        self.assertLess(got[1][2], line.box[2])


class TestUnreadableMarker(unittest.TestCase):
    """A page mutool stopped at comes back empty and marked, in its own
    slot, so the pages after it keep their numbers and the index can say
    which page it could not read."""

    def test_the_json_form_carries_it(self):
        data = ('{"pages": [{"blocks": [], "unreadable": true}, '
                '{"blocks": []}]}')
        self.assertEqual([p.unreadable for p in pdftext.parse_json(data)],
                         [True, False])

    def test_the_xml_form_carries_it_and_keeps_the_page_numbers(self):
        data = ('<document><page id="page1" width="0" height="0" '
                'unreadable="1"></page><page id="page2" width="10" '
                'height="10"></page></document>')
        self.assertEqual([p.unreadable for p in pdftext.parse_xml(data)],
                         [True, False])
        self.assertEqual(pdftext.page_numbers(data), [1, 2])

    def test_a_page_built_by_hand_is_readable(self):
        self.assertFalse(Page([]).unreadable)


if __name__ == "__main__":
    unittest.main()


class TestJoinRows(unittest.TestCase):
    """Rows back into flowing text. A PDF stores neither sentences nor
    paragraphs, so everything longer than a row is rebuilt here."""

    def rows(self, *texts):
        return [Line(t, (0.0, 10.0 * i, 100.0, 10.0 * i + 8.0), None)
                for i, t in enumerate(texts)]

    def test_rows_are_joined_with_one_space(self):
        text, _ = pdftext.join_rows(self.rows("the first row", "the second"))
        self.assertEqual(text, "the first row the second")

    def test_a_typeset_hyphen_goes(self):
        """Lower case after the break means the typesetter put it there."""
        text, _ = pdftext.join_rows(self.rows("Zusammen-", "setzung folgt"))
        self.assertEqual(text, "Zusammensetzung folgt")

    def test_a_real_hyphen_stays(self):
        """A capital after it means the hyphen belongs to the word -- which
        in German is most of them, every compound noun included."""
        text, _ = pdftext.join_rows(self.rows("E-", "Mail kam"))
        self.assertEqual(text, "E-Mail kam")

    def test_a_soft_hyphen_counts_too(self):
        text, _ = pdftext.join_rows(self.rows("Silben­", "trennung"))
        self.assertEqual(text, "Silbentrennung")

    def test_the_offsets_locate_each_row_in_the_joined_text(self):
        rows = self.rows("alpha", "beta", "gamma")
        text, offsets = pdftext.join_rows(rows)
        for row, offset in zip(rows, offsets):
            self.assertEqual(text[offset:offset + len(row.text)], row.text)

    def test_the_offsets_survive_a_dropped_hyphen(self):
        """The character removed has to come off every later offset, or a
        press lands one sentence away from where it was made."""
        rows = self.rows("Zusammen-", "setzung", "endet hier")
        text, offsets = pdftext.join_rows(rows)
        self.assertEqual(text[offsets[2]:], "endet hier")

    def test_no_rows_is_empty(self):
        self.assertEqual(pdftext.join_rows([]), ("", []))


class TestSentences(unittest.TestCase):
    """Where one sentence ends, which is a heuristic and says so."""

    def split(self, text):
        return [text[a:b] for a, b in pdftext.sentences(text)]

    def test_the_ordinary_case(self):
        self.assertEqual(self.split("One thing. Then another."),
                         ["One thing.", "Then another."])

    def test_question_and_exclamation_end_one_too(self):
        self.assertEqual(self.split("Really? Yes! Good."),
                         ["Really?", "Yes!", "Good."])

    def test_a_closing_quote_stays_with_its_sentence(self):
        self.assertEqual(self.split('He said "no." Then he left.'),
                         ['He said "no."', "Then he left."])

    def test_a_lower_case_start_is_not_a_new_sentence(self):
        """Which is what makes an abbreviation mid-sentence harmless."""
        self.assertEqual(self.split("siehe z.B. den Anhang."),
                         ["siehe z.B. den Anhang."])

    def test_an_ordinal_does_not_end_a_sentence(self):
        """German numbers its chapters this way and so do numbered lists."""
        self.assertEqual(self.split("Siehe 3. Kapitel dort."),
                         ["Siehe 3. Kapitel dort."])

    def test_nor_does_an_initial(self):
        self.assertEqual(self.split("Von F. Sill geschrieben."),
                         ["Von F. Sill geschrieben."])

    def test_nor_a_known_abbreviation(self):
        self.assertEqual(self.split("Wie Abb. Drei zeigt."),
                         ["Wie Abb. Drei zeigt."])
        self.assertEqual(self.split("Von Dr. Meier geprueft."),
                         ["Von Dr. Meier geprueft."])

    def test_a_sentence_with_no_terminator_is_still_a_sentence(self):
        self.assertEqual(self.split("no full stop here"),
                         ["no full stop here"])

    def test_empty_text_has_no_sentences(self):
        self.assertEqual(pdftext.sentences(""), [])

    def test_every_character_belongs_to_exactly_one_sentence(self):
        """No overlaps and no holes except the whitespace between them --
        `sentence_at` looks the press up by offset, so a hole is a press
        that finds nothing."""
        text = "One. Two! Three? Four"
        spans = pdftext.sentences(text)
        for (_a, b), (c, _d) in zip(spans, spans[1:]):
            self.assertLessEqual(b, c)
            self.assertEqual(text[b:c].strip(), "")
        self.assertEqual(spans[0][0], 0)
        self.assertEqual(spans[-1][1], len(text))


    def test_a_cut_starts_a_sentence_where_there_is_no_punctuation(self):
        """What a list item needs: a boundary with no full stop before it."""
        text = "erstes zweites"
        self.assertEqual([text[a:b] for a, b in pdftext.sentences(text, [7])],
                         ["erstes", "zweites"])

    def test_between_two_cuts_punctuation_still_splits(self):
        text = "Eins. Zwei drei vier"
        self.assertEqual([text[a:b] for a, b in pdftext.sentences(text, [11])],
                         ["Eins.", "Zwei", "drei vier"])

    def test_the_space_before_a_cut_belongs_to_neither_sentence(self):
        """join_rows puts one space before every row, so an item's sentence
        would otherwise end in it -- and "every character belongs to
        exactly one sentence" allows a hole only where it is whitespace."""
        self.assertEqual(pdftext.sentences("eins zwei", [5]),
                         [(0, 4), (5, 9)])

class TestSentenceAndParagraphAt(unittest.TestCase):
    """A press turned into a sentence or a block, which needs the block
    ranges both parsers now keep."""

    def block(self, *texts, **kw):
        """One block of rows, `advance` wide per character, stacked."""
        advance = kw.get("advance", 6.0)
        # `top` because two blocks must not be stacked on the same rows:
        # the first version of this fixture put both at y=100 and the
        # nearest-row rule quite correctly answered with the first one.
        left, top, height = 100.0, kw.get("top", 100.0), 10.0
        rows = []
        for index, text in enumerate(texts):
            y = top + index * (height + 2.0)
            chars = [(left + i * advance, y, left + (i + 1) * advance,
                      y + height) for i in range(len(text))]
            rows.append(Line(text, (left, y, left + len(text) * advance,
                                    y + height), chars))
        return rows

    def page(self, *blocks):
        lines, ranges = [], []
        for rows in blocks:
            ranges.append((len(lines), len(lines) + len(rows)))
            lines.extend(rows)
        return Page(lines, width=612.0, height=792.0, blocks=ranges)

    def at(self, page, row, column, advance=6.0):
        """A point on the given row, at the given character."""
        line = page.lines[row]
        return (100.0 + (column + 0.5) * advance,
                (line.box[1] + line.box[3]) / 2.0)

    def test_a_paragraph_is_the_whole_block(self):
        page = self.page(self.block("The first row of it,",
                                    "and the second row."))
        x, y = self.at(page, 0, 2)
        self.assertEqual(pdftext.paragraph_at(page, x, y)[0],
                         "The first row of it, and the second row.")

    def test_a_paragraph_stops_at_the_block_it_was_pressed_in(self):
        page = self.page(self.block("Block one here."),
                         self.block("Block two here.", top=300.0))
        x, y = self.at(page, 1, 2)
        self.assertEqual(pdftext.paragraph_at(page, x, y)[0],
                         "Block two here.")

    def test_a_sentence_spans_the_rows_it_needs(self):
        page = self.page(self.block("One short. A longer one that",
                                    "runs onto the next row."))
        x, y = self.at(page, 0, 14)         # inside "longer"
        self.assertEqual(pdftext.sentence_at(page, x, y)[0],
                         "A longer one that runs onto the next row.")

    def test_and_the_press_decides_which_sentence(self):
        page = self.page(self.block("One short. A longer one that",
                                    "runs onto the next row."))
        x, y = self.at(page, 0, 2)          # inside "One"
        self.assertEqual(pdftext.sentence_at(page, x, y)[0], "One short.")

    def test_a_press_on_the_second_row_finds_its_sentence(self):
        """The offset has to carry across the join, or the answer is
        whichever sentence the block happens to start with."""
        page = self.page(self.block("One short. A longer one that",
                                    "runs onto the next row. Then this."))
        x, y = self.at(page, 1, 26)         # inside "Then"
        self.assertEqual(pdftext.sentence_at(page, x, y)[0], "Then this.")

    def test_a_sentence_box_covers_only_the_rows_it_touches(self):
        page = self.page(self.block("One short.",
                                    "A second row.",
                                    "A third row."))
        x, y = self.at(page, 0, 2)
        box = pdftext.sentence_at(page, x, y)[1]
        self.assertLess(box[3], page.lines[2].box[1])

    def test_a_paragraph_box_covers_the_block(self):
        page = self.page(self.block("One short.", "A second row."))
        x, y = self.at(page, 0, 2)
        box = pdftext.paragraph_at(page, x, y)[1]
        self.assertGreaterEqual(box[3], page.lines[1].box[3])

    def test_off_the_text_is_nothing(self):
        page = self.page(self.block("Anything at all."))
        self.assertIsNone(pdftext.sentence_at(page, 100.0, 700.0))
        self.assertIsNone(pdftext.paragraph_at(page, 100.0, 700.0))

    def test_a_page_without_block_ranges_falls_back_to_the_row(self):
        """Smaller than the truth, never different from it."""
        rows = self.block("One row here.", "Another row here.")
        page = Page(rows, width=612.0, height=792.0)     # no blocks
        x, y = self.at(page, 0, 2)
        self.assertEqual(pdftext.paragraph_at(page, x, y)[0], "One row here.")

    # -- lists without full stops, reported from a real thesis 2026-09-11 --
    #
    # Sentence over an unpunctuated list handed over several items, bullets
    # included: with no terminator anywhere, the whole block was one
    # sentence. A list item's first row is now a boundary of its own.

    def sentence(self, page, row, column):
        x, y = self.at(page, row, column)
        found = pdftext.sentence_at(page, x, y)
        return found[0] if found else None

    def test_each_bullet_item_is_a_sentence_of_its_own(self):
        page = self.page(self.block("• Erster Punkt ohne Punkt",
                                    "• Zweiter Punkt",
                                    "• Dritter Punkt"))
        self.assertEqual(self.sentence(page, 1, 4), "Zweiter Punkt")

    def test_and_the_bullet_is_not_part_of_the_answer(self):
        """Decoration, not text: nobody pasting a sentence wants the "•"."""
        page = self.page(self.block("• eins", "• zwei"))
        self.assertEqual(self.sentence(page, 0, 3), "eins")

    def test_a_bullet_glued_to_its_item_counts_too(self):
        """_merge_spans joins a row's runs with nothing between them, and a
        bullet is usually a run of its own -- so it can arrive as "•Zwei"."""
        page = self.page(self.block("•Eins", "•Zwei", "•Drei"))
        self.assertEqual(self.sentence(page, 1, 2), "Zwei")

    def test_a_symbol_font_bullet_counts_too(self):
        """A private-use code point is what a symbol font's bullet often
        extracts as, and why this is not a list of glyphs."""
        page = self.page(self.block("\uf0b7 Eins", "\uf0b7 Zwei"))
        self.assertEqual(self.sentence(page, 1, 3), "Zwei")

    def test_an_item_that_wraps_keeps_both_its_rows(self):
        page = self.page(self.block("• Ein Punkt, der",
                                    "weitergeht",
                                    "• Der naechste"))
        self.assertEqual(self.sentence(page, 1, 2),
                         "Ein Punkt, der weitergeht")

    def test_an_item_with_sentences_of_its_own_keeps_them(self):
        page = self.page(self.block("• Erster Satz. Zweiter Satz",
                                    "• Der naechste"))
        self.assertEqual(self.sentence(page, 0, 16), "Zweiter Satz")

    def test_a_numbered_list_keeps_its_numbers(self):
        """"2." is part of what the item says, unlike a bullet."""
        page = self.page(self.block("1. Erstens ohne Punkt",
                                    "2. Zweitens",
                                    "3. Drittens"))
        self.assertEqual(self.sentence(page, 1, 4), "2. Zweitens")

    def test_a_lettered_list_needs_its_bracket(self):
        page = self.page(self.block("a) eins", "b) zwei", "c) drei"))
        self.assertEqual(self.sentence(page, 1, 3), "b) zwei")

    def test_z_b_at_the_start_of_two_rows_is_not_a_list(self):
        """Why a single letter needs a bracket: "z. B." and "S. 12" start
        rows of German prose all the time."""
        page = self.page(self.block("Wir nennen es",
                                    "z. B. so und",
                                    "z. B. anders."))
        self.assertEqual(self.sentence(page, 2, 8),
                         "Wir nennen es z. B. so und z. B. anders.")

    def test_one_dash_at_the_start_of_a_row_is_not_a_list(self):
        """The negative control: a spaced dash the typesetter wrapped to
        the start of a row has no sibling, and a list has several items."""
        page = self.page(self.block("Er kam spaet",
                                    "– und dann ging er."))
        self.assertEqual(self.sentence(page, 1, 4),
                         "Er kam spaet – und dann ging er.")

    def test_a_nested_single_sub_item_is_still_an_item(self):
        """Once a block is a list, every marker counts -- one "–" under two
        "•" is a sub-item, not prose."""
        page = self.page(self.block("• Oben", "– einzig darunter",
                                    "• Oben zwei"))
        self.assertEqual(self.sentence(page, 1, 4), "einzig darunter")

    def test_a_paragraph_over_a_list_is_still_the_whole_block(self):
        page = self.page(self.block("• eins", "• zwei"))
        x, y = self.at(page, 0, 3)
        self.assertEqual(pdftext.paragraph_at(page, x, y)[0], "• eins • zwei")

    @needs_mupdf
    def test_the_parsers_agree_on_where_the_blocks_are(self):
        """Both keep the boundary; a page's ranges must cover every row
        exactly once or a paragraph silently loses text."""
        for page in (parse_xml(MUPDF.stext(INHERITED, [1], "xml"))[0],
                     pdftext.parse_json(
                         MUPDF.stext(INHERITED, [1], "json"))[0]):
            self.assertTrue(page.blocks)
            covered = []
            for start, end in page.blocks:
                self.assertLess(start, end)
                covered.extend(range(start, end))
            self.assertEqual(covered, list(range(len(page.lines))))

    @needs_mupdf
    def test_against_a_real_page(self):
        page = parse_xml(MUPDF.stext(INHERITED, [1], "xml"))[0]
        line = page.lines[0]
        x = line.box[0] + 2.0
        y = (line.box[1] + line.box[3]) / 2.0
        word = pdftext.word_at(page, x, y)[0]
        for reader in (pdftext.sentence_at, pdftext.paragraph_at):
            got = reader(page, x, y)[0]
            self.assertIn(word, got)
            self.assertGreaterEqual(len(got), len(word))


# ------------------------------------------------------------ Find All rows

def _collapsed(text):
    """Every whitespace run as one space: the snippet's rule, said again."""
    return re.sub(r"\s+", " ", text)


class TestSnippet(unittest.TestCase):
    """A match as Find All's row: the text and where the outline goes.

    N1: the outline covers exactly the match as it reads. N2: a short line
    borrows from its own block, with join_rows' hyphen rule. N3: at most 90
    characters, whitespace collapsed, no newline. Built by hand here, so
    each rule has a page made to break it; TestSnippetAgainstTheFixtures
    runs the same checks over real pages.
    """

    def page(self, *blocks):
        """Blocks of rows -> a Page with their block ranges."""
        lines, ranges = [], []
        for rows in blocks:
            ranges.append((len(lines), len(lines) + len(rows)))
            for text in rows:
                y = 12.0 * len(lines)
                lines.append(Line(text, (0.0, y, 6.0 * len(text), y + 10.0)))
        return Page(lines, width=612.0, height=792.0, blocks=ranges)

    def rows(self, page, query, flags=pdftext.PLAIN):
        hits = search_page(page, query, 0, flags)
        self.assertTrue(hits, "the premise: %r is on the page" % query)
        return [pdftext.snippet(page, hit) for hit in hits]

    def only(self, page, query, flags=pdftext.PLAIN):
        rows = self.rows(page, query, flags)
        self.assertEqual(len(rows), 1, rows)
        return rows[0]

    def outlined(self, row):
        text, start, end = row
        return text[start:end]

    def body(self, row):
        """The row's text without a cut's "…" at either end."""
        text = row[0]
        if text.startswith(pdftext.ELLIPSIS):
            text = text[1:]
        if text.endswith(pdftext.ELLIPSIS):
            text = text[:-1]
        return text

    def before(self, row):
        text, start, _end = row
        return text[:start].lstrip(pdftext.ELLIPSIS)

    # --- N1: the outline is the match as it reads

    def test_the_outline_is_the_match_after_ligatures_before_it(self):
        """Ligatures spelled out before "the" move it right; outlining the
        raw offsets landed on "f t" and "not"."""
        page = self.page(["The \ufb01rst \ufb02ow of the \ufb01ne \ufb01eld "
                          "is not the last one we will see here today"])
        rows = self.rows(page, "the")
        self.assertEqual([self.outlined(r) for r in rows], ["The", "the",
                                                            "the"])
        for row in rows:
            self.assertEqual(row[0], "The first flow of the fine field is "
                             "not the last one we will see here today")

    def test_the_outline_is_the_match_after_accents_before_it(self):
        """The OT1 page's spelling: each accent put back is one character
        fewer before the match."""
        page = self.page(["Die Gr¨oße der Maße in "
                          "F¨ußen."])
        row = self.only(page, "maße")
        self.assertEqual(self.outlined(row), "Maße")
        self.assertEqual(row[0], "Die Größe der Maße in Füßen.")
        self.assertEqual(self.outlined(self.only(page, "füßen")), "Füßen")

    def test_a_match_that_is_itself_rewritten_is_outlined_whole(self):
        """One glyph on the page, two letters in the row: the outline
        covers both."""
        page = self.page(["the \ufb01eld"])
        row = self.only(page, "fi")
        self.assertEqual(self.outlined(row), "fi")
        self.assertEqual(row[0], "the field")

    def test_an_accent_in_front_of_the_match_goes_into_the_outline(self):
        """Search's hit for "über" on "¨Uber" starts at the U, after its
        accent. Exported apart, the row read "¨Uber" with "Uber" outlined:
        neither the page nor the word searched for."""
        page = self.page(["G¨anse, ¨Uber, ¨Apfel, na¨ıve."])
        for query, wanted in (("über", "Über"), ("uber", "Über"),
                              ("apfel", "Äpfel")):
            row = self.only(page, query)
            self.assertEqual(self.outlined(row), wanted)
            self.assertEqual(row[0], "Gänse, Über, Äpfel, naïve.")

    def test_a_combining_mark_stays_with_its_letter(self):
        """A backend that hands an accent over decomposed: a match ending
        on the base letter takes the mark after it, and NFC makes one
        character of the two."""
        page = self.page(["gegenu\u0308ber dru\u0308ben"])
        for row in self.rows(page, "u"):
            self.assertEqual(self.outlined(row), "ü")
            self.assertEqual(row[0], "gegenüber drüben")

    def test_an_accent_that_composes_with_nothing_is_left_alone(self):
        page = self.page(["5´ end and ¨z stay"])
        self.assertEqual(self.outlined(self.only(page, "end")), "end")
        row = self.only(page, "stay")
        self.assertEqual(row[0], "5´ end and ¨z stay")

    # --- N2: borrowing, from the block only

    def test_a_heading_does_not_borrow_the_paragraph_under_it(self):
        page = self.page(["Anchors"],
                         ["Every shape has anchors, and a node is placed",
                          "by one of them."])
        self.assertEqual(self.rows(page, "anchors")[0][0], "Anchors")

    def test_a_short_line_borrows_the_row_before_and_the_row_after(self):
        page = self.page(["row zero",
                          "the row before",
                          "short match",
                          "the row after",
                          "row four"])
        row = self.only(page, "match")
        self.assertEqual(row[0], "the row before short match the row after")
        self.assertEqual(self.outlined(row), "match")

    def test_at_the_block_edge_only_the_side_it_has(self):
        page = self.page(["first short", "second row"], ["other block"])
        self.assertEqual(self.only(page, "first")[0], "first short second row")
        self.assertEqual(self.only(page, "second")[0], "first short second row")
        self.assertEqual(self.only(page, "other")[0], "other block")

    def test_a_line_of_forty_borrows_nothing(self):
        line = "x" * 33 + " anchor"
        self.assertEqual(len(line), pdftext.SNIPPET_SHORT)
        page = self.page(["above it", line, "below it"])
        self.assertEqual(self.only(page, "anchor")[0], line)
        shorter = line[1:]
        page = self.page(["above it", shorter, "below it"])
        self.assertEqual(self.only(page, "anchor")[0],
                         "above it " + shorter + " below it")

    def test_a_word_hyphenated_across_the_rows_reads_whole(self):
        page = self.page(["Aliquam eget pu-", "rus sed diam"])
        row = self.only(page, "eget")
        self.assertEqual(row[0], "Aliquam eget purus sed diam")
        self.assertEqual(self.outlined(row), "eget")

    def test_a_real_hyphen_stays_in_the_row(self):
        page = self.page(["Fragen per E-", "Mail an uns"])
        self.assertEqual(self.only(page, "fragen")[0],
                         "Fragen per E-Mail an uns")

    def test_a_hyphen_the_match_covers_keeps_the_line_as_it_is(self):
        """Joined, "pu-" + "rus" is "purus", and the match "pu-" would be
        outlined as "pur". The row after is not borrowed instead."""
        page = self.page(["Aliquam eget pu-", "rus sed diam"])
        for query in ("pu-", "-"):
            row = self.only(page, query)
            self.assertEqual(row[0], "Aliquam eget pu-")
            self.assertEqual(self.outlined(row), query)

    def test_a_hyphen_at_a_line_end_that_borrowed_nothing_stays(self):
        line = "here, and it occurs nowhere else: the survey was extra-"
        self.assertGreaterEqual(len(line), pdftext.SNIPPET_SHORT)
        page = self.page([line, "ordinarily thorough."])
        self.assertEqual(self.only(page, "survey")[0], line)

    def test_a_page_without_block_ranges_borrows_nothing(self):
        page = Page([Line("above", (0, 0, 1, 1)), Line("short", (0, 0, 1, 1)),
                     Line("below", (0, 0, 1, 1))], blocks=None)
        self.assertEqual(self.only(page, "short")[0], "short")

    # --- N3: the length, the cut and the whitespace

    LONG = ("The \\node command gives you fine control over where nodes "
            "should be placed, what text they should use, and what they "
            "should look like")

    def test_a_long_line_is_cut_around_the_match_at_spaces(self):
        self.assertGreater(len(self.LONG), 120)
        row = self.only(self.page([self.LONG]), "placed")
        text, start, end = row
        self.assertTrue(text.startswith("…") and text.endswith("…"), text)
        self.assertLessEqual(len(self.body(row)), pdftext.SNIPPET_WIDTH)
        self.assertLessEqual(len(self.before(row)), pdftext.SNIPPET_BEFORE)
        self.assertEqual(self.outlined(row), "placed")
        # Both cuts fell at a space: what is kept starts and ends a word.
        kept = self.body(row)
        self.assertIn(" " + kept + " ", " " + self.LONG + " ")

    def test_a_match_at_the_line_start_has_no_cut_before_it(self):
        row = self.only(self.page([self.LONG]), "\\node")
        self.assertEqual(row[1], 4)
        self.assertTrue(row[0].startswith("The \\node command"))
        self.assertTrue(row[0].endswith("…"))
        self.assertLessEqual(len(self.body(row)), pdftext.SNIPPET_WIDTH)

    def test_a_match_at_the_line_end_has_no_cut_after_it(self):
        row = self.only(self.page([self.LONG]), "look like")
        self.assertTrue(row[0].endswith("look like"), row)
        self.assertEqual(row[2], len(row[0]))
        self.assertTrue(row[0].startswith("…"))
        self.assertLessEqual(len(self.before(row)), pdftext.SNIPPET_BEFORE)

    def test_several_matches_on_one_line_each_outline_their_own(self):
        line = "[parent anchor=east,child anchor=west,grow=east,"
        rows = self.rows(self.page([line]), "anchor")
        self.assertEqual(len(rows), 2)
        self.assertEqual([r[0] for r in rows], [line, line])
        self.assertEqual([r[1] for r in rows],
                         [line.index("anchor"), line.rindex("anchor")])
        for row in rows:
            self.assertEqual(self.outlined(row), "anchor")

    def test_many_matches_on_a_long_line_stay_in_bounds(self):
        rows = self.rows(self.page([self.LONG]), "e")
        self.assertGreater(len(rows), 10)
        for row in rows:
            self.assertEqual(self.outlined(row), "e")
            self.assertLessEqual(len(self.body(row)), pdftext.SNIPPET_WIDTH)
            self.assertLessEqual(len(self.before(row)),
                                 pdftext.SNIPPET_BEFORE)

    def test_whitespace_collapses_to_single_spaces(self):
        page = self.page(["a\tb  c\u00a0\u00a0d\u2003e  anchor \t f"])
        row = self.only(page, "anchor")
        self.assertEqual(row[0], "a b c d e anchor f")
        self.assertEqual(self.outlined(row), "anchor")

    def test_a_match_with_whitespace_in_it_collapses_the_same_way(self):
        page = self.page(["one  \t two\tthree"])
        row = self.only(page, r"one\s+two",
                        Flags(regex=True, case=False, whole_word=False))
        self.assertEqual(row[0], "one two three")
        self.assertEqual(self.outlined(row), "one two")

    def test_a_whitespace_run_across_the_match_edge_is_one_space(self):
        """The run is split between the parts; collapsed apart, the row
        read "lead  x" with two spaces, one of them outside the outline."""
        flags = Flags(regex=True, case=False, whole_word=False)
        page = self.page(["lead   \t  x   tail"])
        for query, outline in ((r"\s+x", " x"), (r"x\s+", "x "),
                               (r"\s+x\s+", " x "), (r" x", " x")):
            row = self.only(page, query, flags)
            self.assertEqual(row[0], "lead x tail", query)
            self.assertEqual(self.outlined(row), outline, query)

    def test_a_match_of_only_whitespace_is_one_outlined_space(self):
        flags = Flags(regex=True, case=False, whole_word=False)
        page = self.page(["left  \t right"])
        row = self.only(page, r"\s+", flags)
        self.assertEqual(row, ("left right", 4, 5))

    def test_no_row_holds_a_newline_or_a_tab(self):
        page = self.page(["short\t one", "next\nrow  here"])
        for row in self.rows(page, "one") + self.rows(page, "here"):
            for ch in "\n\t\r\x0b\x0c\u2028\u2029\x85":
                self.assertNotIn(ch, row[0])
            self.assertNotIn("  ", row[0])
            self.assertEqual(row[0], row[0].strip())

    def test_a_word_too_long_for_a_space_is_cut_hard(self):
        url = "https://example.org/" + "a" * 60 + "anchor" + "b" * 80
        row = self.only(self.page([url]), "anchor")
        self.assertEqual(len(self.before(row)), pdftext.SNIPPET_BEFORE)
        self.assertEqual(len(self.body(row)), pdftext.SNIPPET_WIDTH)
        self.assertEqual(self.outlined(row), "anchor")

    def test_a_long_match_leaves_less_room_before_it(self):
        line = ("word " * 10) + "start " + ("m" * 60) + " end " + "tail " * 6
        row = self.only(self.page([line]), "start " + "m" * 60 + " end")
        self.assertLessEqual(len(self.body(row)), pdftext.SNIPPET_WIDTH)
        self.assertEqual(self.outlined(row), "start " + "m" * 60 + " end")

    def test_a_match_longer_than_the_width_is_never_cut(self):
        """The one row longer than SNIPPET_WIDTH: an outline over part of
        the match would say it matched less than it did."""
        row = self.only(self.page([self.LONG]), r"gives.+look",
                        Flags(regex=True, case=False, whole_word=False))
        self.assertEqual(self.outlined(row),
                         self.LONG[self.LONG.index("gives"):
                                   self.LONG.rindex("look") + 4])
        self.assertGreater(len(self.outlined(row)), pdftext.SNIPPET_WIDTH)
        self.assertEqual(row[0], "…" + self.outlined(row) + "…")

    def test_non_latin_and_astral_characters_count_as_one_each(self):
        line = ("漢字の行 " * 8 + "\U0001d400\U0001d401 "
                "anchor \U0001f600 " + "αβγ " * 20)
        row = self.only(self.page([line]), "anchor")
        self.assertEqual(self.outlined(row), "anchor")
        self.assertLessEqual(len(self.body(row)), pdftext.SNIPPET_WIDTH)
        self.assertLessEqual(len(self.before(row)), pdftext.SNIPPET_BEFORE)
        self.assertIn("\U0001d400\U0001d401 anchor \U0001f600", row[0])

    def test_right_to_left_text_is_kept_in_logical_order(self):
        """The index holds a line's characters as mutool hands them over;
        the row keeps their order and only counts them."""
        hebrew = "שלום עולם"
        arabic = "مرحبا بالع" \
                 "الم"
        page = self.page([hebrew + ", " + arabic + " and some Latin"])
        for query in ("עולם",
                      "بالعالم"):
            row = self.only(page, query)
            self.assertEqual(self.outlined(row), query)
            self.assertEqual(row[0], hebrew + ", " + arabic +
                             " and some Latin")
        long_line = (hebrew + " ") * 12 + "סוף"
        row = self.only(self.page([long_line]), "סוף")
        self.assertTrue(row[0].startswith("…"))
        self.assertLessEqual(len(self.before(row)), pdftext.SNIPPET_BEFORE)

    VERY_LONG = ("Lorem ipsum dolor sit amet, consectetur adipiscing elit, "
                 "sed do eiusmod tempor ") * 125

    def test_a_very_long_line_keeps_every_row_in_bounds(self):
        page = self.page([self.VERY_LONG])
        rows = self.rows(page, "e")
        self.assertEqual(len(rows), 1000)
        for row in rows:
            self.assertEqual(self.outlined(row), "e")
            self.assertLessEqual(len(self.body(row)), pdftext.SNIPPET_WIDTH)
            self.assertLessEqual(len(self.before(row)), pdftext.SNIPPET_BEFORE)
        self.assertFalse(rows[0][0].startswith("…"))
        self.assertTrue(rows[0][0].endswith("…"))
        self.assertTrue(rows[500][0].startswith("…"))
        self.assertTrue(rows[500][0].endswith("…"))
        self.assertTrue(rows[-1][0].endswith("tempor"))
        # Cut at spaces, so every row is a run of whole words of the line.
        for row in rows[1:-1]:
            self.assertIn(" " + self.body(row) + " ", self.VERY_LONG)

    def unwindowed(self, page, hits):
        """The rows as they are with the whole line exported."""
        reach = pdftext.SNIPPET_REACH
        pdftext.SNIPPET_REACH = 10 ** 9
        try:
            return [pdftext.snippet(page, hit) for hit in hits]
        finally:
            pdftext.SNIPPET_REACH = reach

    def test_a_very_long_line_exports_only_what_can_show(self):
        """1,000 matches on a 10,000-character line took 1.5 s when each
        exported the whole line; only the reach around the match is, and
        the rows are the same."""
        seen = []
        real = pdftext.for_export

        def recording(text):
            seen.append(len(text))
            return real(text)

        page = self.page([self.VERY_LONG])
        hits = search_page(page, "e", 0)
        pdftext.for_export = recording
        try:
            rows = [pdftext.snippet(page, hit) for hit in hits]
        finally:
            pdftext.for_export = real
        self.assertLessEqual(max(seen), pdftext.SNIPPET_REACH)
        self.assertEqual(rows, self.unwindowed(page, hits))

    def test_a_long_run_of_whitespace_is_read_whole(self):
        """A window of nothing but spaces must not hide the word before it
        behind a cut it never needed."""
        for gap in (" " * 800, "\t \n" * 300, " " * 359, " " * 361):
            page = self.page(["start" + gap + "anchor" + gap + "end"])
            hits = search_page(page, "anchor", 0)
            self.assertEqual([pdftext.snippet(page, hit) for hit in hits],
                             [("start anchor end", 6, 12)])
            self.assertEqual(self.unwindowed(page, hits),
                             [("start anchor end", 6, 12)])

    def test_the_window_changes_no_row(self):
        """Lines just around the window's edges, words and whitespace
        mixed: every row is what exporting the whole line gives."""
        words = ("a\u00a8o word, lorem  \t ipsum \ufb01ne " * 40)
        for size in (170, 180, 181, 359, 360, 361, 720, len(words)):
            page = self.page([words[:size] + " anchor " + words[:size]])
            hits = search_page(page, "o", 0)
            self.assertEqual([pdftext.snippet(page, hit) for hit in hits],
                             self.unwindowed(page, hits), size)

    def test_a_window_of_decomposed_letters_grows_until_it_holds_a_row(self):
        """Review 1, F1: three code points a letter (a, U+0323, U+0302)
        export to one, so 180 of them made 60 characters: the row for
        "end" began with two bare marks and no cut, and the row for
        "start" ended in a letter without its circumflex."""
        letter = "a\u0323\u0302"
        self.assertEqual(len(for_export(letter)), 1)
        line = "start " + (letter * 100 + " ") * 4 + " end"
        page = self.page([line])
        for query in ("end", "start"):
            hits = search_page(page, query, 0)
            rows = [pdftext.snippet(page, hit) for hit in hits]
            self.assertEqual(rows, self.unwindowed(page, hits), query)
            for text, start, end in rows:
                self.assertFalse(unicodedata.combining(text[0]), query)
                self.assertEqual(for_export(text), text, query)
                self.assertEqual(text[start:end], query)
        row = self.only(page, "end")
        self.assertTrue(row[0].startswith("\u2026"), row)
        self.assertTrue(self.only(page, "start")[0].endswith("\u2026"))

    def test_a_line_of_spaced_letters_exports_a_window_not_the_line(self):
        """Review 1, F2: a window mostly whitespace fell back to squeezing
        the whole line, per hit: 15 s for the 10,000 hits of a 100,000-
        character line. The window doubles instead, as far as a row needs."""
        line = ("a" + " " * 9) * 10000 + "a"
        page = self.page([line])
        hits = search_page(page, "a", 0)
        squeezed = []
        real = pdftext._WHITESPACE

        class Counting:
            def sub(self, repl, text):
                squeezed.append(len(text))
                return real.sub(repl, text)
        pdftext._WHITESPACE = Counting()
        try:
            rows = [pdftext.snippet(page, hit) for hit in hits[::500]]
        finally:
            pdftext._WHITESPACE = real
        self.assertLessEqual(max(squeezed), 8 * pdftext.SNIPPET_REACH)
        self.assertEqual(rows, self.unwindowed(page, hits[::500]))

    def test_the_page_is_not_changed(self):
        page = self.page(["Aliquam eget pu-", "rus sed diam"])
        texts = [l.text for l in page.lines]
        self.rows(page, "eget")
        self.assertEqual([l.text for l in page.lines], texts)


def _assert_rows_hold(case, page, hits, where):
    """N1 and N3 for every hit on a real page: the outline reads as the
    match, the row reads as exported text, and it keeps the limits. Counts
    the rows that took each path, so a caller can prove the page reached
    them."""
    cut = pdftext.ELLIPSIS
    seen = collections.Counter()
    for hit in hits:
        text, start, end = pdftext.snippet(page, hit)
        raw = page.lines[hit.line].text[hit.start:hit.end]
        label = "%s %r: %r" % (where, hit, text)
        outline = text[start:end]
        # N1. A match edge beside an accent the export joins to it is the
        # one place the outline is wider than the raw hit.
        line = page.lines[hit.line].text
        accent = pdftext._COMBINING
        widened = (hit.start > 0 and line[hit.start - 1] in accent) \
            or unicodedata.combining(line[hit.start]) \
            or (hit.end < len(line) and (line[hit.end - 1] in accent or
                                         unicodedata.combining(line[hit.end])))
        seen["widened" if widened else "plain"] += 1
        if not widened:
            case.assertEqual(outline, for_export(_collapsed(raw)), label)
        case.assertIn(pdftext.fold(raw)[0], pdftext.fold(outline)[0], label)
        case.assertEqual(for_export(text), text, label)
        # N3.
        body = text[1:] if text.startswith(cut) else text
        body = body[:-1] if body.endswith(cut) else body
        if len(outline) <= pdftext.SNIPPET_WIDTH:
            case.assertLessEqual(len(body), pdftext.SNIPPET_WIDTH, label)
        if text.startswith(cut):
            case.assertLessEqual(len(text[1:start]), pdftext.SNIPPET_BEFORE,
                                 label)
        for ch in "\n\t\r":
            case.assertNotIn(ch, text, label)
        case.assertNotIn("  ", text, label)
        case.assertEqual(body, body.strip(), label)
        if body != text:
            seen["cut"] += 1
        if body not in for_export(_collapsed(line).strip()):
            seen["borrowed"] += 1
    return seen


@needs_mupdf
class TestSnippetAgainstTheFixtures(unittest.TestCase):
    """The rows of real pages: verify.pdf whole, for N1's queries and the
    pages made for hyphens, accents and blocks; pgfmanual's sample where it
    is installed."""

    QUERIES = ("the", "node", "e")

    @classmethod
    def setUpClass(cls):
        manifest = verify_manifest()
        cls.cases = manifest["cases"]
        count = manifest["pages"]
        raw = MUPDF.stext(VERIFY, list(range(1, count + 1)), "xml",
                          page_count=count)
        cls.pages = dict(zip(page_numbers(raw), parse_xml(raw)))

    def hits(self, number, query):
        return search_page(self.pages[number], query, number - 1)

    def test_every_row_of_verify_holds(self):
        seen = collections.Counter()
        for number, page in sorted(self.pages.items()):
            for query in self.QUERIES:
                seen += _assert_rows_hold(self, page, self.hits(number, query),
                                          "p. %d" % number)
        # The instrument reached every path it vouches for.
        self.assertGreater(seen["plain"], 500, seen)
        for path in ("widened", "cut", "borrowed"):
            self.assertGreater(seen[path], 0, seen)

    def test_the_accent_page_moves_the_outline(self):
        """Pin the premise: on this page the export shortens the text
        before a match, so outlining raw offsets would miss."""
        number = self.cases["standalone-accents"]
        page = self.pages[number]
        hits = self.hits(number, "maße")
        self.assertEqual(len(hits), 1)
        text, start, end = pdftext.snippet(page, hits[0])
        line = page.lines[hits[0].line].text
        self.assertLess(start, line.index("Ma"))
        self.assertEqual(text[start:end], "Maße")
        hits = self.hits(number, "über")
        self.assertEqual(len(hits), 1)
        self.assertEqual(self.outlined(page, hits[0]), "Über")

    def outlined(self, page, hit):
        text, start, end = pdftext.snippet(page, hit)
        return text[start:end]

    def test_the_word_hyphenated_across_a_row_reads_whole(self):
        number = self.cases["hyphen-search"]
        hits = self.hits(number, "thorough")
        self.assertEqual(len(hits), 1)
        text = pdftext.snippet(self.pages[number], hits[0])[0]
        self.assertIn("survey was extraordinarily thorough.", text)

    def test_a_heading_on_a_real_page_borrows_nothing(self):
        number = self.cases["sentences"]
        page = self.pages[number]
        hits = self.hits(number, "Nordufer")
        self.assertEqual(len(hits), 1)
        self.assertEqual(pdftext.snippet(page, hits[0])[0],
                         "Messung am Nordufer")
        # "hinaus" ends its block; the block under it is another paragraph.
        hits = self.hits(number, "hinaus")
        text = pdftext.snippet(page, hits[0])[0]
        self.assertTrue(text.endswith("hinaus"), text)
        self.assertNotIn("endet", text)

    PGFMANUAL = "/usr/share/doc/texlive-doc/generic/pgf/pgfmanual.pdf"

    @unittest.skipUnless(os.path.exists(PGFMANUAL),
                         "pgfmanual.pdf is not installed (texlive-doc)")
    def test_a_pgfmanual_sample_holds(self):
        raw = MUPDF.stext(self.PGFMANUAL, list(range(120, 131)), "xml")
        seen = collections.Counter()
        for number, page in zip(page_numbers(raw), parse_xml(raw)):
            for query in self.QUERIES + ("anchor",):
                hits = search_page(page, query, number - 1)
                seen += _assert_rows_hold(self, page, hits,
                                          "pgf p. %d" % number)
        self.assertGreater(seen["plain"], 3000, seen)
        for path in ("cut", "borrowed"):
            self.assertGreater(seen[path], 0, seen)

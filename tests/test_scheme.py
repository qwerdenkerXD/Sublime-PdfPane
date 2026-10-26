"""Tests for scheme.py -- the colour scheme a PdfPane tab wears.

The keys come from docs/PLAN.md, item 1, step 4, spelled out here rather
than read from scheme.HIDDEN: a key dropped from the module would otherwise
drop out of the test with it.
"""

import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "core"))

import scheme

MARIANA = ("#303841", "#d8dee9")
BREAKERS = ("#fcfdfd", "#333333")

# Step 4's list: what B' leaves on the host line, all the background.
PLANNED_HIDDEN = ["find_highlight", "find_highlight_foreground", "selection",
                  "selection_border", "inactive_selection",
                  "selection_foreground", "caret", "block_caret",
                  "highlight", "line_highlight", "invisibles", "misspelling",
                  "guide", "active_guide", "stack_guide"]


class TestGeneratedScheme(unittest.TestCase):

    def test_every_hiding_key_is_the_background(self):
        for bg, fg in (MARIANA, BREAKERS):
            colours = scheme.generate(bg, fg)["globals"]
            for key in PLANNED_HIDDEN:
                self.assertEqual(colours.get(key), bg, key)

    def test_the_fold_marker_is_always_the_background(self):
        """His rule, dark scheme or light."""
        for bg, fg in (MARIANA, BREAKERS):
            self.assertEqual(scheme.generate(bg, fg)["globals"]["fold_marker"],
                             bg)

    def test_background_and_foreground_are_the_readers(self):
        """What the placeholder, automatic inversion and _tint_colours read
        off the tab, so they must not be ours."""
        colours = scheme.generate(*MARIANA)["globals"]
        self.assertEqual((colours["background"], colours["foreground"]),
                         MARIANA)

    def test_and_nothing_else_is_set(self):
        """No key the plan did not name, and no `variables`: the title's
        `var(--foreground)` follows the scheme with no help (step 4)."""
        made = scheme.generate(*MARIANA)
        self.assertEqual(sorted(made), ["globals", "name", "rules"])
        self.assertEqual(
            sorted(made["globals"]),
            sorted(PLANNED_HIDDEN + ["background", "foreground",
                                     "fold_marker"]))

    def test_one_rule_hides_the_suffix(self):
        rules = scheme.generate(*BREAKERS)["rules"]
        self.assertEqual([(r["scope"], r["foreground"]) for r in rules],
                         [("meta.suffix.pdfpane", BREAKERS[0])])

    def test_the_text_is_that_scheme_and_always_the_same_text(self):
        """viewer.py compares the file on disk with this, so two calls with
        the same colours must not differ by a byte."""
        written = scheme.text(*MARIANA)
        self.assertEqual(json.loads(written), scheme.generate(*MARIANA))
        self.assertEqual(written, scheme.text(*MARIANA))


class TestFileName(unittest.TestCase):

    def test_named_by_both_colours(self):
        self.assertEqual(scheme.file_name(*MARIANA),
                         "Pages 303841 d8dee9.hidden-color-scheme")

    def test_a_different_pair_is_a_different_file(self):
        """Both halves count: the file holds the foreground too."""
        names = {scheme.file_name(*MARIANA), scheme.file_name(*BREAKERS),
                 scheme.file_name(MARIANA[0], BREAKERS[1]),
                 scheme.file_name(BREAKERS[0], MARIANA[1])}
        self.assertEqual(len(names), 4)

    def test_a_name_any_file_system_takes(self):
        name = scheme.file_name("#303841cc", "#d8dee9")
        self.assertFalse(set('<>:"/\\|?*#') & set(name), name)
        self.assertTrue(name.endswith(".hidden-color-scheme"))

    def test_hidden_from_the_scheme_picker(self):
        """UI: Select Color Scheme lists every `.sublime-color-scheme` and
        applies whichever is hovered to the reader's Preferences; ours
        would take the caret and the selection out of every view."""
        name = scheme.file_name(*MARIANA)
        self.assertFalse(name.endswith(".sublime-color-scheme"), name)


class TestSchemeKeys(unittest.TestCase):
    """The keys a window's scheme is made of (box 25), spelled out here: a
    key dropped from the module would otherwise drop out of the test."""

    def test_the_three_keys_in_order(self):
        self.assertEqual(scheme.SCHEME_KEYS,
                         ("color_scheme", "light_color_scheme",
                          "dark_color_scheme"))

    def test_the_three_names_are_those_keys(self):
        self.assertEqual((scheme.COLOR_SCHEME, scheme.LIGHT_COLOR_SCHEME,
                          scheme.DARK_COLOR_SCHEME), scheme.SCHEME_KEYS)


class TestProjectKeys(unittest.TestCase):
    """What a project's `settings` says about the scheme. A project null
    masks Preferences (PLAN item 1, step 4), so it is a value, not an
    absence."""

    def test_each_scheme_key_the_project_names_and_nothing_else(self):
        data = {"settings": {"color_scheme": "Monokai.sublime-color-scheme",
                             "dark_color_scheme": "Mariana.sublime-color-scheme",
                             "tab_size": 2},
                "folders": [{"path": "."}]}
        self.assertEqual(scheme.project_keys(data),
                         {"color_scheme": "Monokai.sublime-color-scheme",
                          "dark_color_scheme": "Mariana.sublime-color-scheme"})

    def test_a_null_is_kept(self):
        self.assertEqual(scheme.project_keys({"settings": {"color_scheme": None}}),
                         {"color_scheme": None})

    def test_auto_and_both_files(self):
        data = {"settings": {"color_scheme": "auto",
                             "light_color_scheme": "Breakers.sublime-color-scheme",
                             "dark_color_scheme": "Mariana.sublime-color-scheme"}}
        self.assertEqual(scheme.project_keys(data), data["settings"])

    def test_nothing_for_no_project_or_any_other_shape(self):
        for data in (None, {}, {"folders": []}, {"settings": None},
                     {"settings": []}, {"settings": "x"}, "x", [], 7,
                     {"settings": {"tab_size": 2}}):
            self.assertEqual(scheme.project_keys(data), {}, repr(data))


class TestColours(unittest.TestCase):

    def test_read_from_a_style(self):
        self.assertEqual(scheme.colours({"background": "#303841",
                                         "foreground": "#d8dee9",
                                         "caret": "#fac863"}), MARIANA)

    def test_one_colour_spelled_two_ways_is_one_colour(self):
        self.assertEqual(scheme.colours({"background": "#FCFDFD",
                                         "foreground": "#333333"}), BREAKERS)

    def test_with_alpha(self):
        self.assertEqual(scheme.colours({"background": "#303841ff",
                                         "foreground": "#d8dee9"}),
                         ("#303841ff", "#d8dee9"))

    def test_none_when_either_is_missing_or_unreadable(self):
        for style in ({"background": "#303841"}, {"foreground": "#d8dee9"},
                      {}, {"background": "#303841", "foreground": None},
                      {"background": "rgb(48, 56, 65)",
                       "foreground": "#d8dee9"},
                      {"background": "#333", "foreground": "#d8dee9"},
                      {"background": "#303841\n", "foreground": "#d8dee9"}):
            self.assertIsNone(scheme.colours(style), style)


if __name__ == "__main__":
    unittest.main()

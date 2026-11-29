"""The colour scheme a PdfPane tab wears, made from the reader's own.

Step 4 of the native find plan (docs/PLAN.md, item 1). Sublime's find panel
lands on a folded suffix on one page line (B'), and what Sublime paints
there has to be invisible: the match highlight around the folded match
(step 0, item 20), and in the frames where a toggle has unfolded the suffix,
the selection, the caret and the text itself (probe round 3). So every one
of those is the reader's background, and the scheme holds nothing but the
reader's two colours. That makes the whole file a function of two colours,
which is why it is written here, where no Sublime is needed to test it.

viewer.py reads the two colours (sync_scheme), writes the file into
Packages/User/PdfPane/ and puts it on the tab.
"""

import json
import re

# Everything Sublime might paint on the host line (item 20, round 3). Hiding
# a key that turns out not to matter costs nothing.
HIDDEN = ("find_highlight", "find_highlight_foreground",
          "selection", "selection_border", "inactive_selection",
          "selection_foreground",
          "caret", "block_caret", "highlight", "line_highlight",
          "invisibles", "misspelling",
          "guide", "active_guide", "stack_guide")

# The host line's scope, from `PdfPane Pages.sublime-syntax` (step 2).
SUFFIX_SCOPE = "meta.suffix.pdfpane"

# Hidden, not `.sublime-color-scheme`: UI: Select Color Scheme lists every
# resource of that type (Default/ui.py), and merely hovering one there sets
# the reader's Preferences to it -- an invisible caret, selection and find
# highlight in every view. `.hidden-color-scheme` is a scheme Sublime
# applies by path and never lists, which is also what Terminus writes.
EXTENSION = ".hidden-color-scheme"

_COLOUR = re.compile(r"#[0-9a-f]{6}(?:[0-9a-f]{2})?\Z")


def colours(style):
    """(background, foreground) out of a `view.style()` dict, or None.

    style() answers #rrggbb or #rrggbbaa. Lower-cased, because one colour
    spelled two ways would be two files that each look stale to the other.
    None when either is missing or anything else, since a scheme made from
    a colour we cannot read would paint the tab wrong.
    """
    pair = tuple(str(style.get(key) or "").lower()
                 for key in ("background", "foreground"))
    if all(_COLOUR.match(colour) for colour in pair):
        return pair
    return None


def generate(background, foreground):
    """The scheme for one pair of colours, as the dict its JSON holds.

    `background` and `foreground` are the reader's, so everything that reads
    them off the tab -- the placeholder, automatic inversion, the tinted
    scheme appearance, and the title's `var(--foreground)` -- still reads the
    reader's. Nothing else is set, so nothing else is the reader's.
    """
    globals_ = {"background": background, "foreground": foreground,
                # Always the background (his rule). Sublime draws the
                # ellipsis as fold_marker laid over the background and
                # then halved (item 23), so this leaves three dots at half
                # the background: faint on a dark scheme, a grey on a light
                # one. Only twice the background hides it, and only on a
                # dark scheme.
                "fold_marker": background}
    globals_.update((key, background) for key in HIDDEN)
    return {"name": "PdfPane Pages",
            "globals": globals_,
            "rules": [{"name": "The find panel's hidden suffix",
                       "scope": SUFFIX_SCOPE,
                       "foreground": background}]}


def text(background, foreground):
    """The file's contents. The same two colours always give the same text,
    which is how viewer.py tells a file that is right from one an older
    PdfPane wrote."""
    return json.dumps(generate(background, foreground), indent=4) + "\n"


def file_name(background, foreground):
    """The file for one pair: `Pages 303841 d8dee9.hidden-color-scheme`.

    Named by its colours. The plan has one `Pages.sublime-color-scheme` (or
    `Pages (light)` and `Pages (dark)`), which holds only while every window
    has the same scheme: a project with a scheme of its own in one window
    and a PDF tab in another would share one file, and each window's
    activation would rewrite it under the other's tab. A file per pair is
    right in every window at once, and never needs rewriting with other
    colours, since its name says what it holds.
    """
    return "Pages %s %s%s" % (background.lstrip("#"), foreground.lstrip("#"),
                              EXTENSION)


# The keys a window's scheme is made of, in this order (plain, light, dark).
SCHEME_KEYS = ("color_scheme", "light_color_scheme", "dark_color_scheme")
COLOR_SCHEME, LIGHT_COLOR_SCHEME, DARK_COLOR_SCHEME = SCHEME_KEYS


def project_keys(project_data):
    """{key: value} for each of SCHEME_KEYS that a project's `settings`
    names, null included (a project null masks Preferences, PLAN item 1
    step 4); {} for no project, no settings, or anything not a dict."""
    if not isinstance(project_data, dict):
        return {}
    settings = project_data.get("settings")
    if not isinstance(settings, dict):
        return {}
    return {key: settings[key] for key in SCHEME_KEYS if key in settings}

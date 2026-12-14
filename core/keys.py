"""The keys a line names, as this platform's keymap binds them: the one
writer (README: macOS uses super+ in place of ctrl+). Read at call time,
so a line names the keys of the platform it runs on.

Pure: no sublime import (tests/run.py's PURE_MODULES)."""
import sys

SAVE, SAVE_AS, UNDO, REDO, CONSOLE, TOGGLES, REGEX, CASE, WORD, \
    LINE_BREAK, SOURCE_CLICK = (
        "save", "save_as", "undo", "redo", "console", "toggles", "regex",
        "case", "word", "line_break", "source_click")
#: (Windows and Linux, macOS), as PdfPane's three keymaps bind them, and
#: Sublime's own Default keymaps for the console and the line break.
_NAMES = {
    SAVE: ("ctrl+s", "super+s"),
    SAVE_AS: ("ctrl+shift+s", "super+shift+s"),
    UNDO: ("ctrl+z", "super+z"),
    REDO: ("ctrl+y", "super+y"),
    # Sublime's own; its OSX keymap writes it ctrl+backquote.
    CONSOLE: ("ctrl+`", "ctrl+`"),
    TOGGLES: ("alt+r/c/w", "super+alt+r/c/w"),
    REGEX: ("alt+r", "super+alt+r"),
    CASE: ("alt+c", "super+alt+c"),
    WORD: ("alt+w", "super+alt+w"),
    # Sublime's own insert "\n" on Windows and Linux; on macOS PdfPane's OSX
    # keymap binds it while the note panel is open (part 2 §K).
    LINE_BREAK: ("shift+enter", "shift+enter"),
    # Example.sublime-mousemap's.
    SOURCE_CLICK: ("ctrl+right-click", "a right-click gesture"),
}


def name(key):
    """`key`'s name on this platform (sys.platform, read now)."""
    return _NAMES[key][sys.platform == "darwin"]

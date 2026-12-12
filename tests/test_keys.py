"""V4: one writer for a key's name (xplat-fix part 1, section A): keys.py
names each key as this platform's keymap binds it, and no other module of
core/ writes a key name.

  K1  keys.name() of every key under win32, linux and darwin;
  K2  an ast scan of core/*.py's str constants finds no key name outside
      keys.py (with an instrument arm: planted sources are caught);
  K3  the three repo keymaps bind SAVE, SAVE_AS, UNDO, REDO and the toggles
      under their platform's name (CONSOLE, LINE_BREAK and SOURCE_CLICK
      are Sublime's or Example's own, skipped by name).

K4's darwin arms are where each site is driven: test_history (HINTS,
discard_*, hover_head) and the harness probes."""

import ast
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "core"))

import keys                                       # noqa: E402
from platforms import on_platform                 # noqa: E402
from test_wiring import strip_comments            # noqa: E402

import json                                       # noqa: E402

#: A key name in a text: a modifier and its plus.
KEY_NAME = re.compile(r"(?i)\b(ctrl|alt|super|cmd|shift|option)\+")

EXPECTED = {
    # key: (win32, linux, darwin)
    keys.SAVE: ("ctrl+s", "ctrl+s", "super+s"),
    keys.SAVE_AS: ("ctrl+shift+s", "ctrl+shift+s", "super+shift+s"),
    keys.UNDO: ("ctrl+z", "ctrl+z", "super+z"),
    keys.REDO: ("ctrl+y", "ctrl+y", "super+y"),
    keys.CONSOLE: ("ctrl+`", "ctrl+`", "ctrl+`"),
    keys.TOGGLES: ("alt+r/c/w", "alt+r/c/w", "super+alt+r/c/w"),
    keys.REGEX: ("alt+r", "alt+r", "super+alt+r"),
    keys.CASE: ("alt+c", "alt+c", "super+alt+c"),
    keys.WORD: ("alt+w", "alt+w", "super+alt+w"),
    keys.LINE_BREAK: ("shift+enter", "shift+enter", "shift+enter"),
    keys.SOURCE_CLICK: ("ctrl+right-click", "ctrl+right-click",
                        "a right-click gesture"),
}


def key_names(source, name="<source>"):
    """(line, text) of every str constant of `source` that names a key:
    adjacent literals are one constant (the parser joins them), an
    f-string's literal parts are constants of their own; docstrings are
    left out."""
    tree = ast.parse(source, name)
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef,
                             ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(
                    first.value, ast.Constant) and isinstance(
                    first.value.value, str):
                docstrings.add(id(first.value))
    return [(node.lineno, node.value) for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
            and id(node) not in docstrings and KEY_NAME.search(node.value)]


class K1Names(unittest.TestCase):

    def test_every_key_on_every_platform(self):
        self.assertEqual(sorted(EXPECTED), sorted(keys._NAMES))
        for column, platform in enumerate(("win32", "linux", "darwin")):
            with on_platform(platform):
                for key, names in EXPECTED.items():
                    with self.subTest(platform=platform, key=key):
                        self.assertEqual(keys.name(key), names[column])


class K2OneWriter(unittest.TestCase):

    def test_the_scan_catches_what_is_planted(self):
        """The instrument: an f-string's part and two adjacent literals."""
        self.assertEqual(len(key_names('x = f"press ctrl+s {x}"\n')), 1)
        self.assertEqual(len(key_names('x = "ctrl" "+s"\n')), 1)
        self.assertEqual(key_names('"""ctrl+s in a docstring"""\n'), [])

    def test_no_key_name_outside_keys_py(self):
        core = os.path.join(ROOT, "core")
        found = []
        for name in sorted(os.listdir(core)):
            if not name.endswith(".py") or name == "keys.py":
                continue
            with open(os.path.join(core, name), encoding="utf-8") as f:
                found += ["%s:%d %r" % (name, line, text) for line, text in
                          key_names(f.read(), name)]
        self.assertEqual(found, [])


class K3Keymaps(unittest.TestCase):
    """Each name keys.py says is the one PdfPane's keymap binds."""

    BOUND = {keys.SAVE: ("pdf_pane_save_ask", {}),
             keys.SAVE_AS: ("pdf_pane_save_ask", {"as": True}),
             keys.UNDO: ("pdf_pane_undo_mark", {}),
             keys.REDO: ("pdf_pane_redo_mark", {}),
             keys.REGEX: ("pdf_pane_find_toggle", {"flag": "regex"}),
             keys.CASE: ("pdf_pane_find_toggle", {"flag": "case"}),
             keys.WORD: ("pdf_pane_find_toggle", {"flag": "whole_word"})}
    #: Sublime's own (the console, the line break) or Example's.
    SKIPPED = (keys.CONSOLE, keys.LINE_BREAK, keys.SOURCE_CLICK,
               keys.TOGGLES)

    def test_each_platform_s_keymap_binds_the_names(self):
        self.assertEqual(sorted(set(self.BOUND) | set(self.SKIPPED)),
                         sorted(keys._NAMES))
        for platform, keymap in (("win32", "Windows"), ("linux", "Linux"),
                                 ("darwin", "OSX")):
            with open(os.path.join(ROOT, "Default (%s).sublime-keymap"
                                   % keymap), encoding="utf-8") as f:
                bindings = json.loads(strip_comments(f.read()))
            with on_platform(platform):
                for key, (command, args) in self.BOUND.items():
                    with self.subTest(keymap=keymap, key=key):
                        name = keys.name(key)
                        self.assertTrue(any(
                            b.get("keys") == [name]
                            and b.get("command") == command
                            and all(b.get("args", {}).get(k) == v
                                    for k, v in args.items())
                            for b in bindings), (name, command, args))


if __name__ == "__main__":
    unittest.main()

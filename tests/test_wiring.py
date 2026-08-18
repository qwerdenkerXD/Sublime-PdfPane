"""Every command a menu, palette entry or key binding names must exist.

Written because four of them did not. A merge dropped
PdfPaneSyncSourceCommand, PdfPaneSyncCancelCommand, PdfPaneClickTestCommand
and PdfPaneSynctexStatusCommand out of pdfpane.py while the keymaps, the
palette and the README went on referring to them -- so ctrl+shift+j did
nothing at all, and "PdfPane: SyncTeX status" was a palette entry that
answered a bug report with silence. Sublime reports none of this: an unknown
command is a no-op, and a palette entry for one still appears.

This is a text test on purpose. pdfpane.py imports sublime and can never be
imported here, so the class names are read with `ast` instead -- which is
also why it is cheap enough to run on every commit.
"""

import ast
import json
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Where a command name can be written. Example.sublime-keymap is all comments
# by design, so it contributes nothing and is included anyway: the day
# someone uncomments an entry there, it should have to exist too.
WIRING = ["Default.sublime-commands",
          "Default (Linux).sublime-keymap",
          "Default (OSX).sublime-keymap",
          "Default (Windows).sublime-keymap",
          "Example.sublime-keymap",
          "Example.sublime-mousemap",
          "Main.sublime-menu",
          "Side Bar.sublime-menu",
          "Tab Context.sublime-menu"]

# Where a command class can be defined. Sublime registers them across every
# module of the package, which is why the self-check's command counts here.
MODULES = ["pdfpane.py", "viewer.py", "selfcheck.py"]

COMMAND_KEYS = ("command", "press_command", "release_command")


def strip_comments(text):
    """Sublime's JSON allows // comments. Strings may contain "//" too."""
    out, i, in_string, escaped = [], 0, False, False
    while i < len(text):
        c = text[i]
        if in_string:
            out.append(c)
            if escaped:
                escaped = False
            elif c == "\\":
                escaped = True
            elif c == '"':
                in_string = False
        elif c == '"':
            in_string = True
            out.append(c)
        elif c == "/" and text[i + 1:i + 2] == "/":
            while i < len(text) and text[i] != "\n":
                i += 1
            continue
        else:
            out.append(c)
        i += 1
    return "".join(out)


def commands_in(node, found):
    if isinstance(node, dict):
        for key, value in node.items():
            if key in COMMAND_KEYS and isinstance(value, str):
                found.add(value)
            commands_in(value, found)
    elif isinstance(node, list):
        for item in node:
            commands_in(item, found)
    return found


def command_name(class_name):
    """PdfPaneOpenCommand -> pdf_pane_open, as Sublime derives it."""
    stem = re.sub(r"Command$", "", class_name)
    return re.sub(r"(?<!^)(?=[A-Z])", "_", stem).lower()


def defined_commands():
    names = set()
    for module in MODULES:
        with open(os.path.join(ROOT, module), "r", encoding="utf-8") as f:
            tree = ast.parse(f.read(), module)
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and node.name.endswith("Command"):
                names.add(command_name(node.name))
    return names


class TestWiring(unittest.TestCase):

    def test_every_referenced_command_exists(self):
        defined = defined_commands()
        for name in WIRING:
            path = os.path.join(ROOT, name)
            with open(path, "r", encoding="utf-8") as f:
                data = json.loads(strip_comments(f.read()))
            for command in sorted(commands_in(data, set())):
                # Only ours: these files also name Sublime's own commands
                # (edit_settings, open_file) and those are not here to check.
                if not command.startswith("pdf_pane"):
                    continue
                self.assertIn(command, defined,
                              "%s names %s, which no module defines"
                              % (name, command))

    def test_the_class_name_rule_is_the_one_sublime_uses(self):
        self.assertEqual(command_name("PdfPaneOpenCommand"), "pdf_pane_open")
        self.assertEqual(command_name("PdfPaneSynctexStatusCommand"),
                         "pdf_pane_synctex_status")

    def test_the_commands_this_package_advertises_are_all_there(self):
        # The four that went missing, named so the failure says which.
        defined = defined_commands()
        for command in ("pdf_pane_sync_source", "pdf_pane_sync_cancel",
                        "pdf_pane_click_test", "pdf_pane_synctex_status"):
            self.assertIn(command, defined)


if __name__ == "__main__":
    unittest.main()

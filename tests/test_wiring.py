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
import textwrap
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORE = os.path.join(ROOT, "core")


def src(name):
    """A package file by name: a module is in core/, except boot.py, the
    package's one top-level module; everything else (the resources) and a
    path with its folder are under the package root."""
    if name.endswith(".py") and name != "boot.py" and "/" not in name:
        return os.path.join(CORE, name)
    return os.path.join(ROOT, name)


def rel(name):
    """`name` as tests/run.py lists it: its path from the package root."""
    return os.path.relpath(src(name), ROOT).replace(os.sep, "/")

# Where a command name can be written. Example.sublime-keymap is all comments
# by design, so it contributes nothing and is included anyway: the day
# someone uncomments an entry there, it should have to exist too.
WIRING = ["Default.sublime-commands",
          "Default (Linux).sublime-keymap",
          "Default (OSX).sublime-keymap",
          "Default (Windows).sublime-keymap",
          "Example.sublime-keymap",
          "Example.sublime-mousemap",
          "PdfPane Context.sublime-menu",
          "Widget Context.sublime-menu",
          "Context.sublime-menu",
          "Main.sublime-menu",
          "Side Bar.sublime-menu",
          "Tab Context.sublime-menu"]

# Where a command class can be defined. Sublime registers them across every
# module of the package; status.py defines none.
MODULES = ["pdfpane.py", "viewer.py", "printing.py"]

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
        with open(src(module), "r", encoding="utf-8") as f:
            tree = ast.parse(f.read(), module)
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and node.name.endswith("Command"):
                names.add(command_name(node.name))
    return names


class TestWiring(unittest.TestCase):

    def test_every_referenced_command_exists(self):
        defined = defined_commands()
        for name in WIRING:
            path = src(name)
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

    def test_every_command_the_modules_run_exists(self):
        """The same check for what the code runs by name. Sublime answers a
        run_command() for a command nobody defined by doing nothing, and
        says so nowhere -- and pdf_pane_splice, which every find keystroke
        will run, is named by no wiring file, only by viewer.py."""
        defined = defined_commands()
        modules = _package_modules()
        run = []
        for module in modules:
            with open(src(module), encoding="utf-8") as fh:
                tree = ast.parse(fh.read(), module)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) \
                        and isinstance(node.func, ast.Attribute) \
                        and node.func.attr == "run_command" and node.args \
                        and isinstance(node.args[0], ast.Constant) \
                        and isinstance(node.args[0].value, str) \
                        and node.args[0].value.startswith("pdf_pane"):
                    run.append((module, node.args[0].value))
        self.assertIn(("viewer.py", "pdf_pane_splice"), run)
        for module, command in run:
            self.assertIn(command, defined, "%s runs %s, which no module "
                          "defines" % (module, command))

    def test_the_class_name_rule_is_the_one_sublime_uses(self):
        self.assertEqual(command_name("PdfPaneOpenCommand"), "pdf_pane_open")
        self.assertEqual(command_name("PdfPaneChooseToolsCommand"),
                         "pdf_pane_choose_tools")

    def test_the_commands_this_package_advertises_are_all_there(self):
        # The four that went missing, named so the failure says which.
        defined = defined_commands()
        for command in ("pdf_pane_source_here", "pdf_pane_page_click",
                        "pdf_pane_status", "pdf_pane_report_bug"):
            self.assertIn(command, defined)


OS_KEYMAPS = ("Default (Linux).sublime-keymap",
              "Default (OSX).sublime-keymap",
              "Default (Windows).sublime-keymap")


def keymap(name):
    with open(src(name), "r", encoding="utf-8") as f:
        return json.loads(strip_comments(f.read()))


class TestEscapeClearsTheSearch(unittest.TestCase):
    """Escape in a PdfPane tab takes the highlights off.

    Lost for three weeks without a sound: 0182fa3 (2026-08-19) rewrote the
    escape entry into the alt+w binding while replacing the find panel with
    the prompt, and its message lists everything that came out except this.
    The command, its "Bound to escape" docstring, the context key it was
    gated on and the README row all stayed, so every piece of evidence but
    the keymap said it was there.
    """

    def test_every_os_keymap_binds_escape_to_clear_the_search(self):
        for name in OS_KEYMAPS:
            found = [b for b in keymap(name)
                     if b.get("keys") == ["escape"]
                     and b.get("command") == "pdf_pane_find_clear"]
            self.assertEqual(len(found), 1,
                             "%s: escape -> pdf_pane_find_clear" % name)
            context = dict((c["key"], c.get("operand", True))
                           for c in found[0].get("context", []))
            # Both gates. Without the second, escape is swallowed in every
            # PdfPane tab whether or not anything is highlighted.
            self.assertIs(context.get("setting.pdf_pane_view"), True, name)
            self.assertIs(context.get("pdfpane_searching"), True, name)

    #: A context key bound in some OS keymaps only, and which: only macOS's
    #: Default keymap lacks shift+enter's line break, so only PdfPane's OSX
    #: keymap binds the note panel's (part 2 §K).
    OS_ONLY_KEYS = {"pdfpane_note_panel": ("Default (OSX).sublime-keymap",)}

    def test_every_context_key_we_answer_is_bound_on_every_os(self):
        """A context key no binding uses is wiring whose other end is gone.

        The general form of the loss above: on_query_context went on
        answering `pdfpane_searching` for a binding that no longer existed.
        Every key answered is bound in every OS keymap, but a key of
        OS_ONLY_KEYS: that one in exactly its named keymaps and no other
        (only macOS's Default keymap lacks the note's line break).
        """
        source = open(src("pdfpane.py"), encoding="utf-8").read()
        tree = ast.parse(source)
        answered = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) \
                    and node.name == "on_query_context":
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Compare) \
                            and isinstance(sub.left, ast.Name) \
                            and sub.left.id == "key":
                        for const in sub.comparators:
                            value = getattr(const, "value",
                                            getattr(const, "s", None))
                            if isinstance(value, str):
                                answered.add(value)
        self.assertTrue(answered, "found no context key -- the scan is stale")
        self.assertLessEqual(set(self.OS_ONLY_KEYS), answered)
        for name in OS_KEYMAPS:
            used = set(c["key"] for b in keymap(name)
                       for c in b.get("context", []))
            self.assertEqual(answered - set(self.OS_ONLY_KEYS) - used, set(),
                             "%s binds nothing to these context keys" % name)
            for key, keymaps in self.OS_ONLY_KEYS.items():
                self.assertEqual(key in used, name in keymaps,
                                 "%s: %s is bound in %s only"
                                 % (name, key, keymaps))


class TestTheNotePanelsLineBreakOnMac(unittest.TestCase):
    """KB-mac (part 2 §K): on macOS shift+enter breaks the note's line in
    PdfPane's note panel, through one OSX keymap entry on the context key
    `pdfpane_note_panel`, placed after the find prompt's shift+enter (the
    later of two matching entries wins: the dev rig's K0 arm 3, v38). The
    Windows and Linux keymaps bind nothing to that key: Sublime's own do
    the line break there."""

    KEY = "pdfpane_note_panel"

    def test_the_osx_keymap_has_the_one_entry_after_the_prompts(self):
        bindings = keymap("Default (OSX).sublime-keymap")
        ours = [at for at, b in enumerate(bindings)
                if any(c.get("key") == self.KEY
                       for c in b.get("context", []))]
        self.assertEqual(len(ours), 1, ours)
        entry = bindings[ours[0]]
        self.assertEqual(entry.get("keys"), ["shift+enter"])
        self.assertEqual(entry.get("command"), "insert")
        self.assertEqual(entry.get("args"), {"characters": "\n"})
        self.assertEqual(entry.get("context"),
                         [{"key": self.KEY, "operand": True}])
        prompt = [at for at, b in enumerate(bindings)
                  if b.get("keys") == ["shift+enter"]
                  and {"key": "setting.pdf_pane_find_prompt",
                       "operand": True} in b.get("context", [])]
        self.assertEqual(len(prompt), 1, prompt)
        self.assertGreater(ours[0], prompt[0])

    def test_windows_and_linux_bind_nothing_to_it(self):
        for name in ("Default (Windows).sublime-keymap",
                     "Default (Linux).sublime-keymap"):
            self.assertEqual([b for b in keymap(name)
                              if any(c.get("key") == self.KEY
                                     for c in b.get("context", []))], [],
                             name)


class TestNoKeyInAPdfTabMovesACaret(unittest.TestCase):
    """Every plain navigation key in a PDF tab scrolls the PAGE.

    The reason is a jump he reported and the rig reproduced on 2026-09-23
    (../PdfPane-Rig, ANSWERS.md, "the arrow after it -- and WHICH arrow"):
    up, down, pageup, pagedown, home and end were all pdf_pane_scroll, but
    **left and right were bound to nothing**, so they reached Sublime's own
    `move` and walked the caret parked on the find panel's hidden line --
    pages away from the reader, who then got scrolled there to be shown it.

    A caret the reader cannot see must not be reachable by a bare key, so
    these are the eight, on every OS keymap. This does NOT cover the
    modified keys -- shift+arrow, ctrl+arrow, ctrl+home -- which still
    reach `move` and `move_to`; those are answered where the landing is
    read instead (findui._REVEALING_COMMANDS), because binding a key
    nobody asked for is a worse answer than reading the one they pressed.
    """

    #: key -> the args pdf_pane_scroll must carry. Sideways is the same
    #: command with "across", and the same 0.15 step as up and down.
    NAVIGATION = {
        "down": {"by": "viewport", "amount": 0.15},
        "up": {"by": "viewport", "amount": -0.15},
        "right": {"by": "viewport", "amount": 0.15, "across": True},
        "left": {"by": "viewport", "amount": -0.15, "across": True},
        # His key spec (2026-11-05): a page's top, not 0.92 of a screen.
        "pagedown": {"by": "page", "amount": 1},
        "pageup": {"by": "page", "amount": -1},
        "home": {"to": "start"},
        "end": {"to": "end"},
    }

    def test_the_space_bar_is_bound_as_a_blank(self):
        """NO-CLONE3, FINDING 3: "space" never fires for the key, on 4213
        and 4215, while a binding on " " does, and shift+space does."""
        for name in OS_KEYMAPS:
            self.assertFalse([b for b in keymap(name)
                              if b.get("keys") == ["space"]], name)
            found = [b for b in keymap(name) if b.get("keys") == [" "]]
            self.assertEqual(len(found), 1, name)
            self.assertEqual(found[0].get("command"), "pdf_pane_scroll", name)
            self.assertEqual(found[0].get("args"),
                             {"by": "viewport", "amount": 0.92}, name)
            self.assertEqual(found[0].get("context"),
                             [{"key": "setting.pdf_pane_view",
                               "operand": True}], name)

    def test_every_os_keymap_scrolls_with_all_eight(self):
        for name in OS_KEYMAPS:
            for key, args in self.NAVIGATION.items():
                found = [b for b in keymap(name) if b.get("keys") == [key]]
                self.assertEqual(len(found), 1, "%s: %s" % (name, key))
                self.assertEqual(found[0].get("command"), "pdf_pane_scroll",
                                 "%s: %s" % (name, key))
                self.assertEqual(found[0].get("args"), args,
                                 "%s: %s" % (name, key))

    def test_and_only_inside_a_pdf_tab(self):
        """The gate every binding in these files carries, and the whole of
        it: ONE entry per key, whose context is EXACTLY the PDF tab.

        Both halves are load-bearing and neither is decoration. Without the
        gate, left and right would stop working in every other buffer in
        the editor. Without "exactly", a second context key could appear
        beside it -- and the one that would hurt is the find field's
        (`panel_has_focus`, or the prompt's `setting.pdf_pane_find_prompt`),
        which would take left and right away from the query the reader is
        typing. A separate test for that field case was here until
        2026-09-23 and could not fail: the equality below already forbids
        every context but this one, and the count forbids a second entry
        that might carry another. It is folded in here instead of standing
        as a check that always passes.
        """
        for name in OS_KEYMAPS:
            for key in self.NAVIGATION:
                found = [b for b in keymap(name) if b.get("keys") == [key]]
                self.assertEqual(len(found), 1, "%s: %s" % (name, key))
                self.assertEqual(
                    found[0].get("context"),
                    [{"key": "setting.pdf_pane_view", "operand": True}],
                    "%s: %s" % (name, key))

    def test_the_scroll_command_takes_across(self):
        """The keymaps pass it; Sublime hands a binding's args straight to
        run(), so a parameter missing here is a TypeError on every press."""
        source = open(src("pdfpane.py"),
                      encoding="utf-8").read()
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.ClassDef) \
                    and node.name == "PdfPaneScrollCommand":
                run = dict((f.name, f) for f in node.body
                           if isinstance(f, ast.FunctionDef))["run"]
                params = set(a.arg for a in run.args.args)
                self.assertLessEqual({"by", "amount", "to", "across"},
                                     params)
                return
        self.fail("PdfPaneScrollCommand is gone")


class TestF3WalksInAPdfTab(unittest.TestCase):
    """f3 / shift+f3 walk the matches in a PdfPane tab, prompt open or not.

    Lost in 0182fa3 together with escape (above), while README went on
    promising "Find next / previous, anywhere". Restored with one change:
    the keys pass `from_key`, because Sublime consults is_enabled before a
    bound command, and the command's old answer -- False while nothing is
    searched -- handed f3 to Sublime's own find_next over the page numbers.
    """

    def command_methods(self):
        source = open(src("pdfpane.py"), encoding="utf-8").read()
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.ClassDef) \
                    and node.name == "PdfPaneFindNextCommand":
                return source, dict((f.name, f) for f in node.body
                                    if isinstance(f, ast.FunctionDef))
        self.fail("PdfPaneFindNextCommand is gone")

    def test_every_os_keymap_binds_the_pair_in_a_pdf_tab(self):
        for name in OS_KEYMAPS:
            for key, forward in (("f3", True), ("shift+f3", False)):
                found = [b for b in keymap(name)
                         if b.get("keys") == [key]
                         and b.get("command") == "pdf_pane_find_next"]
                self.assertEqual(len(found), 1, "%s: %s" % (name, key))
                self.assertEqual(found[0].get("args"),
                                 {"forward": forward, "from_key": True},
                                 "%s: %s" % (name, key))
                self.assertEqual(found[0].get("context"),
                                 [{"key": "setting.pdf_pane_view", "operand": True}],
                                 "%s: %s" % (name, key))

    def test_run_and_is_enabled_both_accept_every_argument_the_keys_pass(self):
        # Sublime hands the binding's args to is_enabled as well as run; a
        # parameter missing from either is a TypeError on every press.
        _, methods = self.command_methods()
        for method in ("run", "is_enabled"):
            params = set(a.arg for a in methods[method].args.args)
            self.assertLessEqual({"forward", "from_key"}, params, method)

    def test_a_key_is_enabled_with_nothing_searched(self):
        import textwrap
        source, methods = self.command_methods()
        code = textwrap.dedent(ast.get_source_segment(source,
                                                      methods["is_enabled"]))
        namespace = {}
        exec(code, namespace)
        is_enabled = namespace["is_enabled"]

        class NothingSearched:
            def viewer(self):
                return None
        tab = NothingSearched()
        self.assertIs(is_enabled(tab, forward=True, from_key=True), True)
        # And the palette's greying is kept: no key, no search, disabled.
        self.assertFalse(is_enabled(tab, forward=True))


class TestMenuCaptions(unittest.TestCase):
    """A menu entry that names what is under the pointer must NOT carry a
    static caption.

    Measured 2026-08-27, from the editor: "Add a note here" was shown over
    an annotation that plainly had a note, because a `"caption"` in the
    .sublime-menu wins over the command's description(). Sublime's own
    own Context.sublime-menu leaves it out for exactly this --
    open_context_url
    and toggle_inline_diff name what they found.

    This test exists because the failure is invisible from here: the entry
    works, it is simply always called the wrong thing.
    """

    #: Commands whose caption depends on what was right-clicked.
    DYNAMIC = ("pdf_pane_note_here", "pdf_pane_remove_here",
               "pdf_pane_drop_pending", "pdf_pane_highlight_here",
               "pdf_pane_index_note", "pdf_pane_forward_search")

    #: Every right-click menu. A PdfPane tab names the first through the
    #: `context_menu` view setting and gets it INSTEAD of Sublime's, so the
    #: page's entries live there; the find panel's are in the widget's; a
    #: .tex's one row merges into Sublime's own (openinpdf rev 3). Reading
    #: only one of them is how this test went vacuous when they were split:
    #: it iterated a file that no longer held a single DYNAMIC command and
    #: passed by having nothing to check.
    MENUS = ("PdfPane Context.sublime-menu",
             "Widget Context.sublime-menu",
             "Context.sublime-menu")

    def entries(self):
        found = []
        for name in self.MENUS:
            with open(src(name), encoding="utf-8") as fh:
                raw = re.sub(r"^\s*//.*$", "", fh.read(), flags=re.M)
            found.extend(self._flatten(json.loads(raw)))
        return found

    def _flatten(self, items):
        """Entries at every depth. A submenu's children are entries too --
        Copy holds four of them -- and a caption rule that stops at the top
        level would not see the ones most likely to get it wrong."""
        out = []
        for entry in items:
            if not isinstance(entry, dict):
                continue
            out.append(entry)
            out.extend(self._flatten(entry.get("children") or []))
        return out

    def test_every_copy_unit_is_reachable_and_every_entry_is_a_unit(self):
        """UNITS and the Copy submenu have to agree, in both directions.

        They are edited in two files and nothing else pairs them: a unit
        with no entry is a feature nobody can reach, and an entry naming a
        unit that was renamed is a menu item that does nothing. Both were
        one hand-edit away when sentence and paragraph were added.
        """
        source = open(src("pdfpane.py"), encoding="utf-8").read()
        block = re.search(r"UNITS = \((.*?)\)", source, re.S).group(1)
        units = set(re.findall(r'"([a-z]+)"', block))
        wired = set()
        for entry in self.entries():
            if entry.get("command") == "pdf_pane_copy":
                unit = (entry.get("args") or {}).get("unit")
                self.assertIsNotNone(unit, "a Copy entry with no unit")
                wired.add(unit)
        self.assertEqual(units - wired, set(), "units with no menu entry")
        self.assertEqual(wired - units, set(), "menu entries with no unit")

    def test_the_dynamic_entries_are_actually_in_a_menu(self):
        """The guard on the three below. Each of them iterates the entries
        it finds, so a menu file that stopped naming these commands would
        make all three pass by describing nothing."""
        named = {e.get("command") for e in self.entries()}
        for command in self.DYNAMIC:
            self.assertIn(command, named,
                          "%s is in no menu file, so the caption rules "
                          "below are testing nothing" % command)

    def test_a_dynamic_entry_has_no_static_caption(self):
        for entry in self.entries():
            if entry.get("command") in self.DYNAMIC:
                self.assertNotIn(
                    "caption", entry,
                    "%s names what was right-clicked, so a static caption "
                    "would hide its description()" % entry["command"])

    def test_and_every_such_command_defines_description(self):
        """Read with ast, like the rest of this file: the package cannot be
        imported here, and a command with no caption and no description()
        would show as an empty line in the menu."""
        with open(src("pdfpane.py"), encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), "pdfpane.py")
        described = set()
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            if any(isinstance(n, ast.FunctionDef) and n.name == "description"
                   for n in node.body):
                described.add(command_name(node.name))
        for command in self.DYNAMIC:
            self.assertIn(
                command, described,
                "%s has no caption in the menu, so description() is the "
                "only thing that can name it" % command)

    def test_the_others_still_carry_one(self):
        """An entry whose wording never changes keeps its caption: without
        one it would be named by a description() that does not exist, and
        show as an empty line."""
        fixed = [e for e in self.entries()
                 if e.get("command") and e["command"] not in self.DYNAMIC]
        self.assertTrue(fixed)
        for entry in fixed:
            self.assertIn("caption", entry, entry["command"])


class TestTheTexRow(unittest.TestCase):
    """The .tex's right-click row "Show this line in main.pdf" and forward
    search's other routes (openinpdf rev 3, ~/.claude-scratch/pdfpane/
    openinpdf/design.md, section 13: W1-W8). W1 is TestMenuCaptions' MENUS
    and DYNAMIC with test_wiring's WIRING; the rest are here."""

    CAPTION = (u"PdfPane: Forward search (LaTeX) \u2014 show this line in "
               u"the PDF")

    def menu(self):
        with open(src("Context.sublime-menu"), encoding="utf-8") as fh:
            return fh.read()

    def test_w1_the_menu_is_read(self):
        self.assertIn("Context.sublime-menu", WIRING)
        self.assertIn("Context.sublime-menu", TestMenuCaptions.MENUS)
        self.assertIn("pdf_pane_forward_search", TestMenuCaptions.DYNAMIC)

    def test_w2_the_entry_is_bare(self):
        self.assertEqual(json.loads(strip_comments(self.menu())),
                         [{"command": "pdf_pane_forward_search",
                           "args": {"in_menu": True}}])

    def test_w3_every_method_takes_every_argument(self):
        command = _defs(_tree("pdfpane.py"))
        self.assertIn("PdfPaneForwardSearchCommand.want_event", command)
        for name in ("run", "is_enabled", "is_visible", "description"):
            node = command["PdfPaneForwardSearchCommand." + name]
            args = [arg.arg for arg in node.args.args]
            for arg in ("event", "in_menu", "pdf", "line", "keep_focus"):
                self.assertIn(arg, args, "%s lacks %s" % (name, arg))

    def test_w4_one_no_position_sentence(self):
        sentence = _constant("pdfpane.py", "NO_POSITION")
        self.assertEqual(sentence, "PdfPane: that menu gave no position -- "
                         "this build cannot say which line was clicked")
        defs = _defs(_tree("pdfpane.py"))
        for name in ("PdfPaneForwardSearchCommand.run",
                     "PdfPaneSourceHereCommand.run"):
            self.assertIn("NO_POSITION", _code(defs[name]), name)
        # No copy of its words left anywhere else in code.
        for module in _package_modules():
            self.assertNotIn("cannot say which line was", "".join(
                text for _owner, text in _code_strings(_tree(module))
                if text != sentence), module)

    def test_w5_the_header_names_the_exception(self):
        header = self.menu()
        self.assertIn("SECOND SANCTIONED EXCEPTION", header)
        self.assertIn("M15", header)
        # Row 6's words are the key's for the refusal (R.tool_trouble, the
        # review's F1), so the header names their shape, not one setting.
        for reason in ("-- it has no SyncTeX data",
                       "-- synctex was not found",
                       "-- <the setting> does not work"):
            self.assertIn(reason, header)
        self.assertNotIn("the synctex_path setting does not work", header)

    def test_w6_the_palette_caption_and_its_quotes(self):
        with open(src("Default.sublime-commands"), encoding="utf-8") as fh:
            palette = json.loads(strip_comments(fh.read()))
        captions = [entry["caption"] for entry in palette
                    if entry.get("command") == "pdf_pane_forward_search"]
        self.assertEqual(captions, [self.CAPTION])
        for name in ("README.md", "messages/install.txt",
                     "PdfPane.sublime-settings"):
            with open(src(name), encoding="utf-8") as fh:
                text = fh.read()
            starts = [m.start() for m in
                      re.finditer(re.escape("PdfPane: Forward search"), text)]
            self.assertTrue(starts, "%s quotes it nowhere" % name)
            for at in starts:
                self.assertEqual(text[at:at + len(self.CAPTION)],
                                 self.CAPTION, name)

    def test_w7_the_gesture_runs_on_release(self):
        with open(src("Example.sublime-mousemap"), encoding="utf-8") as fh:
            entries = json.loads(strip_comments(fh.read()))
        forward = [entry for entry in entries
                   if "pdf_pane_forward_search" in commands_in(entry, set())]
        self.assertEqual(len(forward), 1)
        self.assertEqual(forward[0].get("command"), "pdf_pane_forward_search")
        self.assertNotIn("press_command", forward[0])
        self.assertNotIn("press_args", forward[0])

    def test_w8_the_dead_line_is_gone(self):
        for module in _package_modules():
            self.assertNotIn("save this file before searching forward",
                             _read(module), module)


class TestTheImageEntry(unittest.TestCase):
    """Row 6.1 (copy-image design v4 4.5, S6; v4.1 10.11's order): Copy >
    Image is the entry `pdf_pane_copy {"unit": "image"}` with the static
    caption Image, after the text entries and their separator, above Link
    address: Word, Line, Sentence, Paragraph, Note | Image, Link address,
    All text on this page. Every method the menu calls on the command
    takes `unit` and `event`, so the image's press reaches each of them.
    Row 6.2 is TestMenuCaptions' UNITS <-> submenu pin."""

    def copy_children(self):
        with open(src("PdfPane Context.sublime-menu"),
                  encoding="utf-8") as fh:
            menu = json.loads(strip_comments(fh.read()))
        return next(entry for entry in menu
                    if entry.get("id") == "pdfpane_copy_menu")["children"]

    def test_the_entry(self):
        children = self.copy_children()
        self.assertIn({"caption": "Image", "command": "pdf_pane_copy",
                       "args": {"unit": "image"}}, children)

    def test_its_place(self):
        self.assertEqual([entry["caption"] for entry in self.copy_children()],
                         ["Word", "Line", "Sentence", "Paragraph", "Note",
                          "-", "Image", "Link address",
                          "All text on this page"])

    def test_unit_and_event_in_every_signature(self):
        with open(src("pdfpane.py"), encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), "pdfpane.py")
        command = next(node for node in ast.walk(tree)
                       if isinstance(node, ast.ClassDef)
                       and command_name(node.name) == "pdf_pane_copy")
        methods = {node.name: [arg.arg for arg in node.args.args]
                   for node in command.body
                   if isinstance(node, ast.FunctionDef)}
        for name in ("is_visible", "is_enabled", "run"):
            self.assertIn(name, methods)
            self.assertIn("unit", methods[name], name)
            self.assertIn("event", methods[name], name)
        self.assertIn("want_event", methods)


class TestThePlatformWords(unittest.TestCase):
    """Row 9.1 (copy-image design v4.1 10.13, his requirement of 2026-11-11:
    "If we build something, but hide it for other platforms than we are
    using, it may never be noticed again that it's missing"): the README's
    Copy > Image section says, for macOS and for Linux, what the code and
    VERIFY say, both ways. Where clipboard.route() is a route -- asked with
    the platform, the session's variables and the tools patched so that one
    can exist -- the README calls the platform "untested so far", with the
    report pointer, while its VERIFY box (M9, M10) is open, and "tested"
    once it is gone; where there is no route, "not available yet", never
    untested. Every sentence of the section that names a platform is read,
    whatever its case (review 10's F7): an untested platform is never also
    called tested, not available, or not working anywhere in it."""

    PLATFORMS = (("darwin", "macOS", "M9"), ("linux", "Linux", "M10"))
    #: What no sentence naming a platform with a route and an open box says.
    NEVER_UNTESTED = (r"\btested\b", r"\bnot available\b",
                      r"\bdoes(?: not|n't) work\b",
                      r"\b(?:not|never|no longer)\s+untested\b")
    # The report's way in (status-report rev 3.1, section 4: README's
    # l. 1076-1080 rewritten).
    POINTER = ("please report it with *PdfPane: Report a bug*, and paste the "
               "PdfPane lines from the console")

    def section(self):
        """The README's Copy > Image section: from its heading (which may
        carry an explicit anchor) to the next heading."""
        text = _read("README.md")
        heading = re.search(r"(?m)^#{2,4} (?:<a name=\"[^\"]+\"></a>)?"
                            r"Copy \u25b8 Image\n", text)
        self.assertIsNotNone(heading, "README has no Copy \u25b8 Image heading")
        start = heading.start()
        end = text.index("\n#", start + 1)
        return " ".join(text[start:end].split())

    @staticmethod
    def sentences(text):
        return re.split(r"(?<=[.:;])\s+", text)

    def naming(self, name):
        """Every sentence of the section that names `name`, any case."""
        return [s for s in self.sentences(self.section())
                if re.search(r"\b%s\b" % re.escape(name), s, re.I)]

    @staticmethod
    def says(sentences, pattern):
        return [s for s in sentences if re.search(pattern, s, re.I)]

    def built(self, platform):
        import clipboard
        return clipboard.route_status(
            platform, which=lambda name: "/usr/bin/" + name,
            environ={"DISPLAY": ":0", "WAYLAND_DISPLAY": "wayland-0"})[0] \
            is not None

    def box_open(self, name):
        return any(line.startswith("- [ ]") and "(%s)" % name in line
                   for line in _read("docs/VERIFY.md").splitlines())

    def test_pinned_both_ways(self):
        windows = self.naming("Windows")
        self.assertTrue(self.says(windows, r"\btested\b"), windows)
        self.assertFalse(self.says(windows, "untested"), windows)
        for platform, name, box in self.PLATFORMS:
            named = self.naming(name)
            if not self.built(platform):
                self.assertTrue(self.says(named, "not available yet"), named)
                self.assertFalse(self.says(named, "untested"), named)
            elif self.box_open(box):
                self.assertTrue(self.says(named, r"\buntested so far\b"),
                                named)
                for never in self.NEVER_UNTESTED:
                    self.assertFalse(self.says(named, never), (never, named))
                self.assertIn(self.POINTER.lower(), self.section().lower())
            else:
                self.assertTrue(self.says(named, r"\btested\b"), named)
                self.assertFalse(self.says(named, "untested"), named)

    def test_what_each_platform_gets(self):
        """Review 10's F1: the formats a copy goes on as, said per platform
        as its route writes them -- Windows a PNG and a bitmap on white
        (CF_DIB), macOS a PNG and a TIFF (public.png, public.tiff), Linux a
        PNG only (image/png, the one type its tools are given)."""
        import clipboard
        parts = self.sentences(self.section())

        def said(name):
            found = [part for part in parts if name in part and "PNG" in part]
            self.assertEqual(len(found), 1, (name, found))
            return found[0]
        self.assertIn("bitmap on white", said("Windows"))
        self.assertIn("TIFF", said("macOS"))
        self.assertIn('"public.png"', clipboard._MACOS_JS)
        self.assertIn('"public.tiff"', clipboard._MACOS_JS)
        self.assertIn("a PNG only", said("Linux"))
        for tool in clipboard.LINUX_TOOLS.values():
            self.assertEqual([arg for arg in tool.argv if "/" in arg],
                             ["image/png"], tool)

    def test_the_instrument(self):
        """It reads what it pins: both platforms have a route since S5b,
        each platform is named in the section, a box is read as open only
        by its own name, and each word it forbids is seen where it stands
        and only there."""
        self.assertTrue(self.built("darwin") and self.built("linux"))
        for name in ("Windows", "macOS", "Linux"):
            self.assertTrue(self.naming(name), name)
        self.assertFalse(self.box_open("M99"))
        bad = ["It is also TESTED on Linux.", "On Linux it is not available "
               "yet.", "On Linux it does not work at all.", "On Linux it "
               "is not untested so far."]
        for sentence, never in zip(bad, self.NEVER_UNTESTED):
            self.assertTrue(self.says([sentence], never), never)
        good = "On macOS and Linux it is untested so far:"
        self.assertEqual([never for never in self.NEVER_UNTESTED
                          if self.says([good], never)], [])


class TestTheOpenList(unittest.TestCase):
    """docs/VERIFY.md is the open list only (his rule): a ticked box leaves
    it in the same turn, so none is ticked; and the header's counts are the
    open boxes', the dev rig's [dev rig] and his, each (review 10's F9 and
    review 11's C2: the dev rig's Copy > Image jobs, run, left the list).
    The frozen rig's [rig] tag is retired (2026-12-11): no box wears it."""

    def test_no_box_is_ticked(self):
        ticked = [line for line in _read("docs/VERIFY.md").splitlines()
                  if re.match(r"\s*- \[[xX]\]", line)]
        self.assertEqual(ticked, [])

    def test_no_box_wears_the_retired_rig_tag(self):
        boxes = [line for line in _read("docs/VERIFY.md").splitlines()
                 if line.startswith("- [ ]") and "[rig]" in line]
        self.assertEqual(boxes, [])

    def test_the_counts(self):
        text = _read("docs/VERIFY.md")
        said = re.search(r"\*\*(\d+) boxes are open\. The (\d+) marked "
                         r"\[dev rig\] are the dev rig's", text)
        self.assertIsNotNone(said)
        his = re.search(r"\*\*Yours: (\d+) boxes\*\*", text)
        self.assertIsNotNone(his)
        lines = text.splitlines()
        boxes = [line for line in lines if line.startswith("- [ ]")]
        rig = [line for line in boxes if line.startswith("- [ ] [dev rig]")]
        self.assertEqual(int(said.group(1)), len(boxes))
        self.assertEqual(int(said.group(2)), len(rig))
        self.assertEqual(int(his.group(1)), len(boxes) - len(rig))


class TestNoInstallCommand(unittest.TestCase):
    """XP-V6b (xplat-fix part 1 §E): his "Generic + README" -- no text
    PdfPane's code shows names an install command; the README has them.
    Revert: _INSTALL_HELP back (red, naming it)."""

    PATTERN = re.compile(r"\b(apt(-get)?|brew|dnf|yum|pacman|apk|zypper|port"
                         r"|winget|scoop|choco)\s+(install|add|-S)\b")

    def commands(self, source, name="<source>"):
        return ["%s:%d %r" % (name, node.lineno, node.value[:80])
                for node in ast.walk(ast.parse(source, name))
                if isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and self.PATTERN.search(node.value)]

    def test_the_scan_catches_a_planted_one(self):
        self.assertEqual(len(self.commands('x = "apt " "install x"\n')), 1)

    def test_no_install_command_in_core(self):
        found = []
        for name in _core_files():
            found += self.commands(_read("core/" + name), name)
        self.assertEqual(found, [])

    def test_xp_v6c_install_txt_s_commands_are_the_readme_s(self):
        """XP-V6c: each install command of messages/install.txt -- a line
        the pattern above matches, its text before any '#', stripped --
        occurs verbatim in README.md, so the two never disagree. Revert:
        install.txt's old `sudo pacman -S mupdf-tools` (red)."""
        readme = _read("README.md")
        commands = [line.split("#")[0].strip()
                    for line in _read("messages/install.txt").splitlines()
                    if self.PATTERN.search(line)]
        self.assertGreaterEqual(len(commands), 8)
        self.assertEqual([c for c in commands if c not in readme], [])


class TestTheIndexingRow(unittest.TestCase):
    """M-I2 (design v4.1 10.10): the "Indexing ... page N" row is the page
    menu's first entry, named by its description() (TestMenuCaptions holds
    that), and never enabled: it informs, and a click on it would do
    nothing while being drawn as if it acted. What it shows, and when, is
    the harness's indexing_probe.py."""

    def test_it_is_the_first_entry_with_no_caption(self):
        with open(src("PdfPane Context.sublime-menu"),
                  encoding="utf-8") as fh:
            menu = json.loads(strip_comments(fh.read()))
        self.assertEqual(menu[0], {"command": "pdf_pane_index_note"})

    def test_it_is_never_enabled(self):
        with open(src("pdfpane.py"), encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), "pdfpane.py")
        command = [node for node in ast.walk(tree)
                   if isinstance(node, ast.ClassDef)
                   and command_name(node.name) == "pdf_pane_index_note"]
        self.assertEqual(len(command), 1)
        enabled = [node for node in command[0].body
                   if isinstance(node, ast.FunctionDef)
                   and node.name == "is_enabled"]
        self.assertEqual(len(enabled), 1, "it inherits PdfPaneBase's")
        body = [node for node in enabled[0].body
                if not (isinstance(node, ast.Expr)
                        and isinstance(node.value, ast.Constant))]
        self.assertEqual(len(body), 1)
        self.assertIsInstance(body[0], ast.Return)
        self.assertIsInstance(body[0].value, ast.Constant)
        self.assertIs(body[0].value.value, False)


class TestNoteBreaks(unittest.TestCase):
    """A note's line breaks must survive the edit prompt.

    Three answers were tried. Collapsing the whitespace for display
    rewrote a multi-line note as one line the moment it was edited --
    silently, which is the worst kind. Escaping the breaks as \\n worked
    and taught the reader a notation for no reason. What the editor found
    is that the input panel's widget takes a REAL newline: shift+enter puts
    one in and it shows as a break.

    So the prompt is prefilled with the note as it is. This test holds the
    rule that made the first two versions wrong: nothing on the way in may
    flatten it.
    """

    def note_command(self):
        with open(src("pdfpane.py"), encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), "pdfpane.py")
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) \
                    and node.name == "PdfPaneNoteHereCommand":
                return ast.unparse(node)
        return ""

    def test_the_prompt_is_not_prefilled_with_flattened_text(self):
        source = self.note_command()
        self.assertTrue(source, "the note command is gone")
        self.assertNotIn("' '.join(existing.split())", source)
        self.assertNotIn('" ".join(existing.split())', source)
        self.assertIn("ask(window, existing)", source,
                      "the note goes into the prompt as it is")
        self.assertIn("sublime.show_input_panel(window, caption, initial",
                      source)

    def test_and_every_caption_says_how_to_type_one(self):
        """EVERY one. The prompt has two captions -- a new note and a note
        on something -- and the first version of this test looked for the
        phrase anywhere in the command, so it passed with one of them
        stripped."""
        source = self.note_command()
        # The key is keys.name's (xplat-fix part 1, section A: one writer of
        # a key's name), written into one fragment both captions carry.
        self.assertIn("brk = '(%s for a line break):' % keys.name("
                      "keys.LINE_BREAK)", source)
        captions = [caption for caption in (
            "'Note %s' % brk", "'Note on this %s %s' % (annot.kind.lower(), "
            "brk)") if caption in source]
        self.assertEqual(
            len(captions), 2,
            "both captions have to say it -- found %r" % (captions,))

    def test_the_escaping_experiment_is_gone(self):
        """It worked, and it was a notation invented for a widget that did
        not need one. Left in beside the real answer it would be two ways
        to do the same thing, one of them wrong."""
        with open(src("pdfpane.py"), encoding="utf-8") as fh:
            source = fh.read()
        self.assertNotIn("_escape_breaks", source)
        self.assertNotIn("_unescape_breaks", source)


class TestExceptionsSurviveAReload(unittest.TestCase):
    """No module may catch another module's exception by a bare name.

    Sublime reloads plugin modules one at a time, importlib.reload gives a
    module brand-new class objects in its existing namespace, and a name
    bound by `from .renderer import PasswordRequired` is then the PREVIOUS
    class -- while the code that raises, reading the reloaded module dict,
    raises the new one. `except PasswordRequired` stops catching
    PasswordRequired.

    It is not a developer-only hazard: Package Control replaces a package's
    files on upgrade and Sublime reloads them in an order nobody controls.
    An encrypted PDF opened without ever asking for a password because of
    it (console, 2026-08-26). tests/test_renderer.py reproduces the
    mechanism and tools/harness/lock_probe.py the symptom; this keeps the
    rule.

    Same-module catches are fine -- one namespace, one class -- so only
    names imported FROM another module of this package are checked.
    """

    OURS = ("renderer", "layout", "pdftext", "overlay", "synctex", "viewer",
            "findui", "pdfpane", "pictures", "clipboard", "listing")

    def _imported_names(self, tree):
        """{name: module} for `from .x import name` at any depth."""
        names = {}
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom):
                continue
            module = (node.module or "").split(".")[-1]
            if module not in self.OURS:
                continue
            for alias in node.names:
                names[alias.asname or alias.name] = module
        return names

    def _caught_names(self, tree):
        """Every bare Name used in an `except` clause."""
        caught = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.ExceptHandler) or node.type is None:
                continue
            parts = (node.type.elts if isinstance(node.type, ast.Tuple)
                     else [node.type])
            for part in parts:
                if isinstance(part, ast.Name):
                    caught.append((part.id, part.lineno))
        return caught

    def test_no_module_catches_another_module_s_class_by_name(self):
        for name in ("pdfpane.py", "viewer.py", "findui.py", "status.py",
                     "renderer.py", "pdftext.py", "layout.py", "overlay.py",
                     "synctex.py", "decoys.py", "pictures.py",
                     "clipboard.py", "listing.py"):
            path = src(name)
            with open(path, encoding="utf-8") as handle:
                tree = ast.parse(handle.read())
            imported = self._imported_names(tree)
            for caught, line in self._caught_names(tree):
                self.assertNotIn(
                    caught, imported,
                    "%s:%d catches %s, imported from %s. A reload of that "
                    "module makes this clause stop catching it -- name it "
                    "through the module instead (%s.%s)."
                    % (name, line, caught, imported.get(caught),
                       imported.get(caught), caught))


if __name__ == "__main__":
    unittest.main()


class TestPageSyntax(unittest.TestCase):
    """The syntax a PdfPane tab wears.

    It dimmed the page-number lines -- "  3 / 338", one per page -- until
    they went empty on 2026-09-13, when the number moved into a phantom.
    Now it scopes one line: the native find panel's host line, one space
    and a folded suffix (viewer.set_suffix; docs/PLAN.md, item 1, step 2).
    What has to hold: it ships, it is hidden, it is found rather than
    spelled, its rule takes the whole host line and no other, and it never
    spins on the empty lines every other page line is.

    These are file tests: viewer.py imports sublime and can never be
    imported here, so the assignment is read with `ast` like everything else
    in this module.
    """

    SYNTAX = "PdfPane Pages.sublime-syntax"

    def syntax_text(self):
        with open(src(self.SYNTAX), encoding="utf-8") as fh:
            return fh.read()

    def test_the_syntax_file_ships(self):
        self.assertTrue(os.path.exists(src(self.SYNTAX)),
                        "%s is what a PdfPane tab wears" % self.SYNTAX)

    def test_it_is_hidden(self):
        """Nobody should ever pick this for a file of their own, and an
        unhidden syntax is offered in the syntax menu and the palette."""
        self.assertRegex(self.syntax_text(), r"(?m)^hidden:\s*true\s*$")

    def test_the_bar_reads_pdf_and_nothing_else_moves(self):
        """The status bar shows the syntax's `name:` on every PDF tab, and
        no setting hides it per tab (docs/PLAN.md, X-BAR-SYNTAX), so the
        name is what a reader should read there: "PDF" (his decision,
        2026-11-29). Only the name: the file keeps its name, which is what
        find_resources, every saved session's `syntax` path and the
        shield's settings file are keyed on (Sublime matches a syntax's
        settings by the file's base name, measured on the dev rig), and
        the scope stays the one the mousemaps and the scheme select."""
        text = self.syntax_text()
        self.assertEqual(re.findall(r"(?m)^name:\s*(.*?)\s*$", text),
                         ["PDF"])
        self.assertEqual(re.findall(r"(?m)^scope:\s*(\S+)\s*$", text),
                         ["text.pdfpane"])
        self.assertEqual(self.SYNTAX, "PdfPane Pages.sublime-syntax")
        with open(src("viewer.py"), encoding="utf-8") as fh:
            self.assertIn('\nPAGE_SYNTAX = "PdfPane Pages.sublime-syntax"\n',
                          fh.read())

    def test_the_results_tab_reads_pdf_matches_and_nothing_else_moves(self):
        """Find All's results tab wears the matches syntax, and the bar
        shows its `name:` there as on a PDF tab: "PDF Matches" (his
        decision, 2026-12-01). Only the name, as for "PDF": the file name
        is what matches.SYNTAX finds and a saved session holds, and the
        scope is the one its rules and the schemes colour."""
        with open(src("PdfPane Matches.sublime-syntax"),
                  encoding="utf-8") as fh:
            text = fh.read()
        self.assertEqual(re.findall(r"(?m)^name:\s*(.*?)\s*$", text),
                         ["PDF Matches"])
        self.assertEqual(re.findall(r"(?m)^scope:\s*(\S+)\s*$", text),
                         ["text.pdfpane.matches"])
        self.assertRegex(text, r"(?m)^hidden:\s*true\s*$")
        with open(src("matches.py"), encoding="utf-8") as fh:
            self.assertIn('\nSYNTAX = "PdfPane Matches.sublime-syntax"\n',
                          fh.read())

    def rules(self):
        """(pattern, scope) for every match rule, in order."""
        rules = re.findall(r"(?m)^\s+- match:\s*'([^']+)'\s*\n\s+scope:\s*(\S+)",
                           self.syntax_text())
        self.assertTrue(rules, "no match rule in %s" % self.SYNTAX)
        return rules

    def test_no_rule_matches_an_empty_page_line(self):
        """write_buffer() writes nothing but empty lines, and a rule that
        matches the empty string -- `.*`, say -- matches it again at the
        end of every one of them and spins the syntax engine."""
        for rule, _scope in self.rules():
            self.assertIsNone(re.compile(rule).match(""), rule)

    def test_the_host_line_is_scoped_as_the_suffix(self):
        """All of it, space and suffix, by one rule: the generated scheme
        (scheme.py) colours `meta.suffix.pdfpane`, and whatever of the line
        a rule missed would keep the reader's foreground."""
        host = u" qlorem ipsum · Lorem, dolor"
        taken = [(scope, found.end()) for rule, scope in self.rules()
                 for found in [re.compile(rule).match(host)] if found]
        self.assertEqual(taken, [("meta.suffix.pdfpane", len(host))])

    def test_and_no_line_without_the_space(self):
        """set_suffix() writes the space first, always; a line that starts
        with anything else is not one it wrote."""
        for rule, _scope in self.rules():
            self.assertIsNone(re.compile(rule).match("qlorem"), rule)

    def test_viewer_finds_it_rather_than_spelling_the_path(self):
        """`Packages/PdfPane/...` is only right when the folder happens to
        be called PdfPane. It is here and under Package Control, and a
        clone with any other folder name would silently get a syntax that
        does not exist -- Sublime does not report an assign_syntax to
        nowhere."""
        with open(src("viewer.py"), encoding="utf-8") as fh:
            source = fh.read()
        self.assertIn("find_resources", source)
        self.assertIn("view.assign_syntax(page_syntax())", source)
        # Not a substring search over the file: the prose explaining why
        # this path is wrong necessarily contains the path. Only STRING
        # LITERALS count, and docstrings are prose too.
        tree = ast.parse(source, "viewer.py")
        prose = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef,
                                 ast.FunctionDef, ast.AsyncFunctionDef)):
                first = node.body[0] if node.body else None
                if isinstance(first, ast.Expr) \
                        and isinstance(first.value, ast.Constant) \
                        and isinstance(first.value.value, str):
                    prose.add(id(first.value))
        hardcoded = [n.value for n in ast.walk(tree)
                     if isinstance(n, ast.Constant)
                     and isinstance(n.value, str)
                     and id(n) not in prose
                     and n.value.startswith("Packages/PdfPane")]
        self.assertEqual(hardcoded, [],
                         "the folder name is the install's, not ours")

    def test_and_falls_back_to_plain_text(self):
        """A half-installed package should look like it did before this
        existed, not raise on every tab."""
        with open(src("viewer.py"), encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), "viewer.py")
        body = ""
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "page_syntax":
                body = ast.unparse(node)
        self.assertTrue(body, "page_syntax() is gone")
        self.assertIn("PLAIN_SYNTAX", body)
        self.assertIn("except Exception", body)


class TestGeneratedSchemeFiles(unittest.TestCase):
    """The colour scheme every PDF tab wears (docs/PLAN.md, item 1, step 4)
    is a file PdfPane writes into the reader's User folder. Two rules, read
    off viewer.py because it imports sublime: the folder is asked of
    Sublime, and nothing that handles the files deletes one -- a restored
    session's tabs point at them (step 6). scheme_probe.py runs the code."""

    def functions(self):
        with open(src("viewer.py"), encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), "viewer.py")
        return {node.name: node for node in ast.walk(tree)
                if isinstance(node, ast.FunctionDef)}

    def test_the_folder_comes_from_packages_path(self):
        body = ast.unparse(self.functions()["_scheme_file"])
        self.assertIn("sublime.packages_path()", body)
        for spelled in ("AppData", "Application Support", "sublime-text",
                        "Sublime Text"):
            self.assertNotIn(spelled, body)

    # Every name the scheme code in viewer.py is built from. A function
    # that uses one of them is scheme code, whatever it is called.
    SCHEME_NAMES = re.compile(r"\bscheme\.|\b_?scheme_|\bSCHEME_|"
                              r"\bsync_scheme\b|"
                              r"\breader_colours\b|\b_listed\b|"
                              r"\b_await_listing\b|\b_settle")

    def scheme_code(self):
        """(where, node) for scheme.py; for every function in viewer.py's
        colour-scheme section, from its banner to the `# NO quiet_view`
        note; for every other function whose name or body (docstring aside)
        uses the scheme code's names; and for every module function those
        call, however it is named."""
        with open(src("scheme.py"), encoding="utf-8") as fh:
            code = {"scheme.py": ast.parse(fh.read(), "scheme.py")}
        functions = self.functions()
        with open(src("viewer.py"), encoding="utf-8") as fh:
            lines = fh.read().splitlines()
        banner = [i for i, line in enumerate(lines, 1)
                  if line.startswith("# ---") and "colour scheme" in line]
        end = [i for i, line in enumerate(lines, 1)
               if line.startswith("# NO quiet_view")]
        self.assertEqual((len(banner), len(end)), (1, 1),
                         "the scheme section's two markers")

        def body(node):
            first = node.body[0] if node.body else None
            if isinstance(first, ast.Expr) \
                    and isinstance(first.value, ast.Constant):
                return node.body[1:]
            return node.body

        todo = [name for name, node in functions.items()
                if banner[0] < node.lineno < end[0]
                or self.SCHEME_NAMES.search(
                    name + "\n" + "\n".join(ast.unparse(n)
                                            for n in body(node)))]
        seen = set()
        while todo:
            name = todo.pop()
            if name in seen:
                continue
            seen.add(name)
            for node in ast.walk(functions[name]):
                if isinstance(node, ast.Call) \
                        and isinstance(node.func, ast.Name) \
                        and node.func.id in functions:
                    todo.append(node.func.id)
        code.update((name, functions[name]) for name in seen)
        return list(code.items())

    def test_nothing_in_the_scheme_code_deletes_a_file(self):
        code = dict(self.scheme_code())
        for needed in ("scheme.py", "sync_scheme", "_scheme_file",
                       "_await_listing", "restyle", "preferences_changed"):
            self.assertIn(needed, code, "the scan lost the scheme code")
        deleting = {"os.remove", "os.unlink", "os.rmdir", "os.removedirs",
                    "shutil.rmtree"}
        for where, tree in code.items():
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                called = ast.unparse(node.func)
                last = called.rsplit(".", 1)[-1]
                self.assertFalse(called in deleting
                                 or last in ("unlink", "rmtree", "rmdir"),
                                 "%s calls %s" % (where, called))

    def test_an_activation_hands_the_scheme_to_the_ui_thread(self):
        """on_activated_async runs off the UI thread, and the scheme code
        talks to Sublime and keeps module state with no lock: it hands
        restyle() over with set_timeout and never calls it itself."""
        with open(src("pdfpane.py"), encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), "pdfpane.py")
        hook = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)
                and n.name == "on_activated_async"]
        self.assertEqual(len(hook), 1)
        body = ast.unparse(hook[0])
        self.assertIn("sublime.set_timeout(viewer.restyle, 0)", body)
        self.assertNotIn("viewer.restyle()", body)
        # ensure_buffer writes to the view, which is UI-thread work too, and
        # the repair must come before the restyle.
        self.assertIn("sublime.set_timeout(viewer.ensure_buffer, 0)", body)
        self.assertNotIn("viewer.ensure_buffer()", body)
        self.assertLess(body.index("viewer.ensure_buffer, 0"),
                        body.index("viewer.restyle, 0"))
        with open(src("viewer.py"), encoding="utf-8") as fh:
            self.assertNotIn("_scheme_lock", fh.read())


class TestExtractSpellsOutLigatures(unittest.TestCase):
    """Extract text is text to copy from, so it goes through the same
    function as the clipboard: Poppler's pdftotext keeps "ﬁ" as it is
    (measured 2026-09-11), and a page set without fontenc hands its umlaut
    over as a standalone accent (measured 2026-09-23). pdfpane.py imports
    sublime, so this reads its source rather than running it."""

    def test_the_extracted_body_goes_through_for_export(self):
        with open(src("pdfpane.py"), encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), "pdfpane.py")
        body = ""
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) \
                    and node.name == "PdfPaneExtractTextCommand":
                body = ast.unparse(node)
        self.assertTrue(body, "the extract command is gone")
        self.assertIn("pdftext.for_export(", body)

    def test_the_clipboard_goes_through_it_too(self):
        """viewer._copy_done is the other exit, and the only one whose text
        a reader pastes. It imports sublime as well."""
        with open(src("viewer.py"), encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), "viewer.py")
        body = ""
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "_copy_done":
                body = ast.unparse(node)
        self.assertTrue(body, "_copy_done is gone")
        self.assertIn("pdftext.for_export(", body)
        self.assertNotIn("pdftext.expand_ligatures(", body)


def _package_modules():
    """Every module there is, by file name: boot.py and core/'s."""
    return sorted(["boot.py"] + [name for name in os.listdir(CORE)
                                 if name.endswith(".py")])


class TestOneEntryPointForFind(unittest.TestCase):
    """Every find action ends in findui.act (docs/PLAN.md, item 1, step 5).

    His condition for keeping the keys replaced: "having two paths means
    they must behave the same by construction. If F3 walks differently than
    'Find', it is a crucial inconsistency." So outside the prompt -- the
    fallback, which has no landings -- nothing calls the viewer's three
    search entry points but act's own body, and that body is reached only
    through act. viewer.py defines them and is left out.
    """

    # count_all went with Find All's list (find-all step 3, L17): Find All
    # is start_search and then the list, which reads the live search.
    SEARCH = ("start_search", "step_search")

    def tree(self, module):
        with open(src(module), encoding="utf-8") as f:
            return ast.parse(f.read(), module)

    def callers(self, module):
        """(the enclosing def/class names, the method) for every call."""
        found = []

        def walk(node, where):
            for child in ast.iter_child_nodes(node):
                here = where
                if isinstance(child, (ast.FunctionDef, ast.ClassDef)):
                    here = where + (child.name,)
                if isinstance(child, ast.Call) \
                        and isinstance(child.func, ast.Attribute) \
                        and child.func.attr in self.SEARCH:
                    found.append((here, child.func.attr))
                walk(child, here)
        walk(self.tree(module), ())
        return found

    def test_act_is_the_only_caller_outside_the_prompt(self):
        seen = []
        for module in _package_modules():
            if module == "viewer.py":
                continue
            for where, method in self.callers(module):
                seen.append((module, where[:1]))
                self.assertIn((module, where[:1]),
                              (("findui.py", ("_perform",)),
                               ("findui.py", ("Prompt",))),
                              "%s: %s calls %s" % (module, ".".join(where)
                                                   or "<module>", method))
        # And the scan still sees what it is meant to see.
        self.assertIn(("findui.py", ("_perform",)), seen)
        self.assertIn(("findui.py", ("Prompt",)), seen)

    def test_and_acts_body_is_reached_only_through_act(self):
        """_perform only from _drain, and _drain only from act: act is the
        way in, and the queue it keeps is the only way through."""
        tree = self.tree("findui.py")
        uses = {"_perform": [], "_drain": []}
        for func in ast.walk(tree):
            if not isinstance(func, ast.FunctionDef):
                continue
            for node in ast.walk(func):
                if isinstance(node, ast.Name) and node.id in uses:
                    uses[node.id].append(func.name)
        self.assertEqual(sorted(set(uses["_perform"])), ["_drain"])
        self.assertEqual(sorted(set(uses["_drain"])), ["act"])


class TestOneOpeningOfTheFindPanel(unittest.TestCase):
    """Wrap ON in PdfPane tabs (his decision 2026-12-16, "Turn wrap on"),
    C-1: every opening of Sublime's find panel PdfPane performs goes through
    findui.open_native, so `"wrap": True` there covers them all. A second
    show_panel for find anywhere in the package would open the panel
    without it. Read from the syntax tree, so a call broken across lines
    counts the same."""

    def find_openings(self):
        """(module, enclosing def, the dict's keys -> values) for every
        run_command("show_panel", {... "panel": "find" ...})."""
        found = []
        for module in _package_modules():
            with open(src(module), encoding="utf-8") as f:
                tree = ast.parse(f.read(), module)

            def walk(node, where):
                for child in ast.iter_child_nodes(node):
                    here = where
                    if isinstance(child, ast.FunctionDef):
                        here = child.name
                    if isinstance(child, ast.Call) \
                            and isinstance(child.func, ast.Attribute) \
                            and child.func.attr == "run_command" \
                            and len(child.args) >= 2 \
                            and isinstance(child.args[0], ast.Constant) \
                            and child.args[0].value == "show_panel" \
                            and isinstance(child.args[1], ast.Dict):
                        pairs = {k.value: getattr(v, "value", v)
                                 for k, v in zip(child.args[1].keys,
                                                 child.args[1].values)
                                 if isinstance(k, ast.Constant)}
                        if pairs.get("panel") == "find":
                            found.append((module, here, pairs))
                    walk(child, here)
            walk(tree, None)
        return found

    def test_open_native_is_the_one_and_it_asks_for_wrap(self):
        found = self.find_openings()
        self.assertEqual([(module, where) for module, where, _p in found],
                         [("findui.py", "open_native")], repr(found))
        self.assertIs(found[0][2].get("wrap"), True, repr(found))


class TestLintCoversEveryModule(unittest.TestCase):
    """findui.py was left out of the lint gate while it was being written
    against (step 3's hand-over). The general form: every module there is."""

    def test_every_module_of_the_package_is_linted(self):
        import run
        self.assertEqual(sorted(run.ALL_MODULES),
                         sorted(rel(name) for name in _package_modules()))


class TestNoFindUiSetting(unittest.TestCase):
    """The native panel is the find UI for every reader (his decision,
    2026-09-12): `find_ui` is gone, and nothing may read it."""

    def test_the_settings_file_has_none(self):
        with open(src("PdfPane.sublime-settings"),
                  encoding="utf-8") as f:
            settings = json.loads(strip_comments(f.read()))
        self.assertNotIn("find_ui", settings)

    def test_and_no_module_names_it(self):
        for module in _package_modules():
            with open(src(module), encoding="utf-8") as f:
                tree = ast.parse(f.read(), module)
            for node in ast.walk(tree):
                self.assertFalse(
                    isinstance(node, ast.Constant) and node.value == "find_ui",
                    "%s:%d names find_ui" % (module,
                                             getattr(node, "lineno", 0)))


class TestIncrementalFindOpensTheFindPanel(unittest.TestCase):
    """ctrl+i and shift+ctrl+i, and their macOS keys, in a PDF tab: the
    command ctrl+f runs, so there is one panel to support, not two
    (docs/PLAN.md, item 1, step 6)."""

    KEYS = {"Windows": ("ctrl+i", "ctrl+shift+i"),
            "Linux": ("ctrl+i", "ctrl+shift+i"),
            "OSX": ("super+i", "super+shift+i")}
    FIND = {"Windows": "ctrl+f", "Linux": "ctrl+f", "OSX": "super+f"}

    def bound(self, entries, key):
        return [e for e in entries if e.get("keys") == [key]
                and {"key": "setting.pdf_pane_view", "operand": True}
                in e.get("context", [])]

    def test_every_os_keymap_binds_them_to_what_its_find_key_runs(self):
        for os_name, keys in self.KEYS.items():
            entries = keymap("Default (%s).sublime-keymap" % os_name)
            find = self.bound(entries, self.FIND[os_name])
            self.assertEqual(len(find), 1, os_name)
            for key in keys:
                found = self.bound(entries, key)
                self.assertEqual(len(found), 1, "%s %s" % (os_name, key))
                self.assertEqual(found[0]["command"], find[0]["command"],
                                 "%s %s" % (os_name, key))
                self.assertEqual(found[0].get("args"), find[0].get("args"),
                                 "%s %s" % (os_name, key))


class TestTheFindKeyOnATabWithNoDocument(unittest.TestCase):
    """L-1's ctrl+f half: ctrl+f (super+f), and with it the incremental
    keys (the class above holds them to its args), pass `from_key`, so a
    press on a PdfPane tab with no loaded document is enabled and says why
    -- disabled, the rig measured the key doing nothing (RIG-2 (a)). The
    context stays setting.pdf_pane_view: an ordinary file's ctrl+f is
    Sublime's."""

    FIND = TestIncrementalFindOpensTheFindPanel.FIND

    def test_every_os_keymap_passes_from_key(self):
        for os_name, key in self.FIND.items():
            entries = keymap("Default (%s).sublime-keymap" % os_name)
            found = [e for e in entries if e.get("keys") == [key]
                     and e.get("command") == "pdf_pane_find"]
            self.assertEqual(len(found), 1, os_name)
            self.assertEqual(found[0].get("args"), {"from_key": True},
                             os_name)
            self.assertEqual(found[0].get("context"),
                             [{"key": "setting.pdf_pane_view",
                               "operand": True}], os_name)

    def test_run_is_enabled_and_is_visible_accept_what_the_key_passes(self):
        tree = _tree("pdfpane.py")
        methods = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) \
                    and node.name == "PdfPaneFindCommand":
                methods = dict((f.name, f) for f in node.body
                               if isinstance(f, ast.FunctionDef))
        for method in ("run", "is_enabled", "is_visible"):
            self.assertIn(method, methods)
            params = set(a.arg for a in methods[method].args.args)
            self.assertLessEqual({"query", "from_key"}, params, method)


class TestTryTheNativeFindPanelAgain(unittest.TestCase):
    """The palette entry that undoes a fallback to the prompt (step 6)."""

    def test_the_palette_offers_it(self):
        with open(src("Default.sublime-commands"),
                  encoding="utf-8") as f:
            entries = json.loads(strip_comments(f.read()))
        found = [e for e in entries
                 if e.get("caption") == "PdfPane: Try the native find panel "
                                        "again"]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["command"], "pdf_pane_find_native_again")


class TestDiscardIsInThePalette(unittest.TestCase):
    """The right-click menu's Discard is a palette row too (his "Discard
    yes", 2026-12-11): it acts on the tab, not on a clicked spot."""

    def test_the_palette_offers_it(self):
        with open(src("Default.sublime-commands"),
                  encoding="utf-8") as f:
            entries = json.loads(strip_comments(f.read()))
        found = [e for e in entries
                 if e.get("command") == "pdf_pane_drop_pending"]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["caption"],
                         "PdfPane: Discard unsaved changes")


class TestFindAllUnderSearchesFromTheFirstPage(unittest.TestCase):
    """Find All Under in a PDF tab runs F3's search from the first page (his
    decision (b), 2026-09-13): alt+f3 on Windows and Linux, ctrl+super+g on
    macOS, the key Sublime's own keymaps give find_all_under there."""

    KEYS = {"Windows": "alt+f3", "Linux": "alt+f3", "OSX": "ctrl+super+g"}

    def test_every_os_keymap_binds_it_in_a_pdf_tab(self):
        for os_name, key in self.KEYS.items():
            entries = keymap("Default (%s).sublime-keymap" % os_name)
            found = [e for e in entries if e.get("keys") == [key]
                     and {"key": "setting.pdf_pane_view", "operand": True}
                     in e.get("context", [])]
            self.assertEqual(len(found), 1, "%s %s" % (os_name, key))
            self.assertEqual(found[0]["command"], "pdf_pane_find_first",
                             "%s %s" % (os_name, key))


def _read(name):
    with open(src(name), encoding="utf-8") as f:
        return f.read()


def _constant(module, name):
    """A module-level string constant, read with ast: the modules import
    sublime and cannot be imported here."""
    for node in ast.parse(_read(module), module).body:
        if isinstance(node, ast.Assign) \
                and any(isinstance(t, ast.Name) and t.id == name
                        for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError("%s has no %s" % (module, name))


class TestTheDocsSayWhatTheFindPanelDoes(unittest.TestCase):
    """README and the install message, held to the code where they make a
    claim a reader acts on (docs/PLAN.md, item 1, step 7): a key that is
    bound, the build the find panel needs, and the messages quoted as the
    status bar shows them."""

    #: What a row of the keys table says when its keys work only with the
    #: focus in the find field rather than in the PDF tab.
    IN_THE_FIELD = "with the focus in the find field"

    #: Keys a row may claim in the field without a binding of ours: the
    #: panel's toggles, which Sublime's own keymap binds there. PdfPane
    #: binds alt+r/c/w only for its prompt (setting.pdf_pane_find_prompt),
    #: and that binding must not be what makes a row about the panel pass.
    SUBLIMES_OWN_IN_THE_FIELD = ("alt+r", "alt+c", "alt+w")

    def rows_of_the_table(self):
        """(keys, action) for every row of README's "Inside a PdfPane tab"
        table."""
        text = _read("README.md")
        lines = text[text.index("| Key | Action |"):].splitlines()[2:]
        rows = []
        for line in lines:
            if not line.startswith("|"):
                break
            cells = line.split("|")
            rows.append((re.findall(r"`([^`]+)`", cells[1]), cells[2]))
        self.assertGreater(sum(len(keys) for keys, _ in rows), 20,
                           "the table scan found too little")
        return rows

    def test_every_key_in_the_table_is_bound_where_its_row_says(self):
        """On Windows and Linux, whose keys the table names; macOS has a
        sentence of its own under it. A row about the PDF tab needs a
        binding gated on `setting.pdf_pane_view`; a row that says "with the
        focus in the find field" needs one gated on `panel_has_focus`, or
        is one of Sublime's own toggles there."""
        tab = {"key": "setting.pdf_pane_view", "operand": True}
        for os_name in ("Windows", "Linux"):
            entries = keymap("Default (%s).sublime-keymap" % os_name)
            for keys, action in self.rows_of_the_table():
                in_field = self.IN_THE_FIELD in action
                for key in keys:
                    # The table names the space bar; its binding is " "
                    # (NO-CLONE3, FINDING 3).
                    bound = " " if key == "space" else key
                    contexts = [e.get("context", []) for e in entries
                                if e.get("keys") == [bound]]
                    if in_field and key in self.SUBLIMES_OWN_IN_THE_FIELD:
                        continue
                    if in_field:
                        found = any(c.get("key") == "panel_has_focus"
                                    for context in contexts for c in context)
                    else:
                        found = any(tab in context for context in contexts)
                    self.assertTrue(found, "%s: README's keys table names %s "
                                    "%s, and no binding has it there"
                                    % (os_name, key, "in the find field"
                                       if in_field else "in a PDF tab"))

    def test_and_the_field_only_exemption_is_claimed_by_its_rows(self):
        """The exemption above holds only for a row that says so: alt+r in
        a row about the PDF tab would be a claim nothing binds."""
        for keys, action in self.rows_of_the_table():
            for key in keys:
                if key in self.SUBLIMES_OWN_IN_THE_FIELD:
                    self.assertIn(self.IN_THE_FIELD, action, key)

    def test_no_reader_needs_the_find_panel_s_build(self):
        """README (2026-12-16) and install.txt (2026-12-17) name no build
        for the find panel: the floor (MIN_BUILD, kept at 4213 by his
        decision 2026-12-17) is past NATIVE_BUILD, so the older-build
        prompt cannot arise for a reader. Lowering the floor below
        NATIVE_BUILD fails here: say the find panel's build again."""
        native = int(re.search(r"(?m)^NATIVE_BUILD = (\d+)$",
                               _read("findui.py")).group(1))
        floor = int(re.search(r"(?m)^MIN_BUILD = (\d+)$",
                              _read("pdfpane.py")).group(1))
        self.assertGreaterEqual(floor, native)

    #: How README spells each find-family panel that can be up when a PDF
    #: tab becomes the find panel's target.
    PANEL_WORDS = {"replace": "replace",
                   "incremental_find": "incremental find",
                   "find_in_files": "Find in Files"}

    #: The two promises the bullets make about such a panel. Held to
    #: `findui.FOREIGN_PANELS`, which decides which one is true, because
    #: the second is now UNCONDITIONAL (his call, 2026-09-23: *"find in
    #: files is not tab-only, so it should not be replaced"*) and a
    #: promise nothing checks is how the last stale sentence got here --
    #: the bullet it replaced had a "unless you opened it from the menu"
    #: escape clause and outlived the code that needed one.
    SWAPPED = "is swapped for the find panel when you click into a PDF tab"
    STAYS = "is never taken away"

    def panel_bullets(self):
        """The bullets of README's "What the panel offers ..." list, each
        flattened to one line."""
        text = _read("README.md")
        start = text.index("What the panel offers that means nothing")
        stop = text.index("**PdfPane's own find prompt**", start)
        bullets, current = [], None
        for line in text[start:stop].splitlines():
            if line.startswith("- "):
                if current is not None:
                    bullets.append(" ".join(current.split()))
                current = line[2:]
            elif current is not None and line.strip():
                current += " " + line.strip()
            elif current is not None:
                bullets.append(" ".join(current.split()))
                current = None
        if current is not None:
            bullets.append(" ".join(current.split()))
        self.assertGreater(len(bullets), 4, "the bullet scan found too little")
        return bullets

    def test_the_readme_names_exactly_the_panels_the_swap_takes_away(self):
        """One bullet says what a swap takes away, and it names the panels
        `findui.FOREIGN_PANELS` names -- no more, so a panel the reader is
        promised to keep cannot quietly be swapped, and no fewer, so one
        that IS swapped cannot go unmentioned."""
        foreign = _constant("findui.py", "FOREIGN_PANELS")
        swapped = [b for b in self.panel_bullets() if self.SWAPPED in b]
        self.assertEqual(len(swapped), 1,
                         "exactly one bullet says what a swap takes away")
        for panel, word in self.PANEL_WORDS.items():
            self.assertEqual(word in swapped[0], panel in foreign,
                             "README's swap bullet and findui.FOREIGN_PANELS "
                             "disagree about %s" % panel)

    def test_a_panel_the_swap_leaves_alone_is_promised_to_stay(self):
        """And the other half, which nothing held before: a panel findui
        does NOT swap needs a bullet promising it stays. Deleting that
        bullet used to leave the suite green."""
        foreign = _constant("findui.py", "FOREIGN_PANELS")
        bullets = self.panel_bullets()
        for panel, word in self.PANEL_WORDS.items():
            if panel in foreign:
                continue
            self.assertTrue([b for b in bullets
                             if self.STAYS in b and word in b],
                            "findui leaves %s alone and no README bullet "
                            "promises the reader it stays" % panel)

    QUOTED = (("pdfpane.py", "NOTHING_TO_REPLACE"),
              ("pdfpane.py", "SWAPPED_FOR_FIND"),
              ("pdfpane.py", "NOTHING_SELECTED"))

    def test_readme_quotes_the_messages_as_the_code_says_them(self):
        readme = " ".join(_read("README.md").split())
        for module, name in self.QUOTED:
            said = _constant(module, name)
            said = said[len("PdfPane: "):] if said.startswith("PdfPane: ") \
                else said
            self.assertIn(said, readme, "%s.%s" % (module, name))


class TestStatusNamesTheFindUi(unittest.TestCase):
    """"PdfPane: Status" says which find UI the PDF tabs use and why (step
    7); findui_probe.py runs status.find_ui. This holds that Status carries
    it, and Copy > Image's route (copy-image design v4 S9)."""

    def test_status_reports_it(self):
        code = _code(_defs(_tree("status.py"))["status_lines"])
        self.assertIn("find_ui(", code)
        self.assertIn("clipboard_lines(", code)


# ------------------------------------------------------------------ box 25

def _tree(name):
    return ast.parse(_read(name), name)


def _defs(tree):
    """{name: def} for the module's functions, and {"Class.method": def}
    for its methods."""
    found = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            found[node.name] = node
        elif isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, ast.FunctionDef):
                    found["%s.%s" % (node.name, item.name)] = item
    return found


def _code(node):
    """A def's source without its docstring."""
    body = node.body
    if body and isinstance(body[0], ast.Expr) \
            and isinstance(body[0].value, ast.Constant) \
            and isinstance(body[0].value.value, str):
        body = body[1:]
    return "\n".join(ast.unparse(statement) for statement in body)


def _refs(node):
    """Every name and attribute a node refers to."""
    out = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name):
            out.add(sub.id)
        elif isinstance(sub, ast.Attribute):
            out.add(sub.attr)
    return out


def _scheme_section():
    """viewer.py's colour-scheme section, banner to `# NO quiet_view`."""
    lines = _read("viewer.py").splitlines()
    start = [i for i, line in enumerate(lines)
             if line.startswith("# ---") and "colour scheme" in line]
    end = [i for i, line in enumerate(lines) if line.startswith("# NO quiet_view")]
    assert len(start) == len(end) == 1, "the scheme section's two markers"
    return start[0] + 1, end[0] + 1


def _viewer_constant(name):
    """A module-level constant of viewer.py, by its literal."""
    for node in _tree("viewer.py").body:
        if isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id == name
                for target in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError("viewer.py has no %s" % name)


# Sublime 4213's callback names, Lib/python314/sublime_plugin.py:43-97
# (all_callbacks). The headless tests have no 4213 sublime_plugin, so they
# are written out; a hook spelled otherwise is never called, and says so
# nowhere (box 25: on_post_move, not on_post_move_async).
CALLBACKS_4213 = {
    "on_init", "on_new", "on_clone", "on_load", "on_revert", "on_reload",
    "on_pre_close", "on_close", "on_pre_save", "on_post_save", "on_pre_move",
    "on_post_move", "on_modified", "on_selection_modified", "on_activated",
    "on_deactivated", "on_query_context", "on_query_completions", "on_hover",
    "on_text_command", "on_window_command", "on_post_text_command",
    "on_post_window_command", "on_modified_async",
    "on_selection_modified_async", "on_pre_save_async", "on_post_save_async",
    "on_post_move_async", "on_activated_async", "on_deactivated_async",
    "on_new_async", "on_load_async", "on_revert_async", "on_reload_async",
    "on_clone_async", "on_new_buffer", "on_new_buffer_async",
    "on_associate_buffer", "on_associate_buffer_async", "on_close_buffer",
    "on_close_buffer_async", "on_new_project", "on_new_project_async",
    "on_load_project", "on_load_project_async", "on_pre_save_project",
    "on_post_save_project", "on_post_save_project_async",
    "on_pre_close_project", "on_new_window", "on_new_window_async",
    "on_pre_close_window", "on_exit"}

# The project hooks: each hands one pass to the UI thread, and nothing else
# (on_post_move first ends its move bracket: V.moving_in).
PROJECT_HOOKS = ("on_load_project_async", "on_post_save_project_async",
                 "on_post_move")


class TestSchemeRoutes(unittest.TestCase):
    """Every route by which a window's scheme can change is named once, in
    viewer.SCHEME_ROUTES, with what wakes PdfPane for it and the probe
    checks that drive it (box 25, design v3 to v3.2). This holds the list
    against the code (both ways), the probes and docs/PLAN.md, so a route
    cannot be added, dropped or renamed in one place only."""

    ROUTES = _viewer_constant("SCHEME_ROUTES")

    def wakes(self):
        return {wake for _, wake, _ in self.ROUTES}

    def test_the_scheme_keys_are_spelled_once(self):
        """No string ending in color_scheme in scheme.py or the scheme
        section but the SCHEME_KEYS tuple; the code uses its three names."""
        start, end = _scheme_section()
        trees = [("scheme.py", _tree("scheme.py"))]
        section = "\n".join(_read("viewer.py").splitlines()[start - 1:end])
        trees.append(("viewer.py", ast.parse(section)))
        for where, tree in trees:
            keys_tuple = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Assign) and any(
                        isinstance(t, ast.Name) and t.id == "SCHEME_KEYS"
                        for t in node.targets):
                    keys_tuple = {id(c) for c in ast.walk(node.value)}
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                        and node.value.endswith("color_scheme"):
                    self.assertIn(id(node), keys_tuple,
                                  "%s spells %r" % (where, node.value))
        defs = _defs(_tree("viewer.py"))
        for name in ("_follow_project", "reader_colours", "sync_scheme"):
            refs = _refs(defs[name])
            self.assertTrue(refs & {"SCHEME_KEYS", "COLOR_SCHEME",
                                    "LIGHT_COLOR_SCHEME", "DARK_COLOR_SCHEME"},
                            name)

    def test_each_route_wakes_where_its_kind_says(self):
        pdfpane = _defs(_tree("pdfpane.py"))
        viewer = _defs(_tree("viewer.py"))
        listener = [node for node in _tree("pdfpane.py").body
                    if isinstance(node, ast.ClassDef)
                    and node.name == "PdfPaneListener"]
        self.assertEqual(len(listener), 1)
        self.assertIn("sublime_plugin.EventListener",
                      [ast.unparse(base) for base in listener[0].bases])
        for _, wake, _ in self.ROUTES:
            if wake.startswith("on_"):
                hook = pdfpane.get("PdfPaneListener." + wake)
                self.assertIsNotNone(hook, wake)
                body = _code(hook)
                if wake in PROJECT_HOOKS:
                    calls = [n for n in ast.walk(hook) if isinstance(n, ast.Call)
                             and ast.unparse(n.func) == "sublime.set_timeout"]
                    self.assertEqual(len(calls), 1, wake)
                    handed = calls[0].args
                    self.assertTrue(isinstance(handed[0], ast.Lambda)
                                    and "V.project_changed" in ast.unparse(handed[0].body)
                                    and ast.unparse(handed[1]) == "0", wake)
                    statements = [s for s in hook.body
                                  if not (isinstance(s, ast.Expr)
                                          and isinstance(s.value, ast.Constant))]
                    if wake == "on_post_move":
                        # V.moving_in(view) FIRST (drag-adopt): a raise
                        # later in the hook must not leave a MOVING entry.
                        self.assertEqual(ast.unparse(statements[0]),
                                         "V.moving_in(view)", wake)
                        statements = statements[1:]
                        self.assertTrue(len(statements) == 1
                                        and isinstance(statements[0], ast.If)
                                        and "V.viewer_of" in ast.unparse(statements[0].test)
                                        and len(statements[0].body) == 1, wake)
                    else:
                        self.assertEqual(len(statements), 1, wake)
                else:
                    self.assertIn("sublime.set_timeout(viewer.restyle, 0)", body, wake)
            elif wake == "preferences_changed":
                self.assertIn("add_on_change('pdfpane', V.preferences_changed)",
                              _code(pdfpane["plugin_loaded"]))
                self.assertIn("_settle_later", _refs(viewer[wake]))
            elif wake == "plugin_loaded":
                # Through rebuild_at_start (the tool map: off Windows
                # master's order, on Windows per tab).
                self.assertIn("rebuild_at_start",
                              _refs(pdfpane["plugin_loaded"]))
                self.assertIn("rebuild_views",
                              _refs(pdfpane["rebuild_at_start"]))
                # Through attach, rebuild_views' loop body since the save
                # net (a closing original's clone is attached the same way),
                # factored out as _rebuild_one (D-4''').
                self.assertIn("_rebuild_one", _refs(viewer["rebuild_views"]))
                self.assertIn("_attach_rebuilt", _refs(viewer["_rebuild_one"]))
                self.assertIn("attach", _refs(viewer["_attach_rebuilt"]))
                self.assertIn("prepare_view", _refs(viewer["attach"]))
            elif wake == "_tab_scheme_changed":
                body = _code(viewer["_watch_tab"])
                self.assertIn("settings.add_on_change(SCHEME_WATCH, lambda: "
                              "_tab_scheme_changed(view))", body)
                self.assertLess(body.index("clear_on_change(SCHEME_WATCH)"),
                                body.index("add_on_change(SCHEME_WATCH"))
            else:
                self.fail("a wake-up of no known kind: %s" % wake)

    # What moves the scheme, and the functions allowed to reach it besides
    # the wake-ups SCHEME_ROUTES names (design v3.2 check 3, with v3.5's
    # and v3.6's reading and gate).
    MOVERS = {"restyle_all", "restyle", "sync_scheme", "_settle_later",
              "project_changed", "_note_readings", "_tab_scheme_changed",
              "_read_after_own_file", "reader_colours",
              "_paper_from_tab_allowed"}
    SCHEME_INTERNAL = {"Viewer.restyle", "restyle_all", "project_changed",
                       "_settle", "_await_listing", "prepare_view",
                       "_settings_changed", "_scheme_settles", "_watch_tab",
                       "_read_after_own_file", "_paper_from_tab_allowed",
                       "sync_scheme", "_note_readings",
                       # The page appearance's own redraw (hue rev3): a
                       # preview or a choice restyles the tabs; not a
                       # colour-scheme route (appearance_probe drives both).
                       "preview_appearance", "choose_appearance"}

    def test_nothing_wakes_the_scheme_off_the_list(self):
        """Every reference to what moves the scheme, in every module of the
        package, sits in a wake-up SCHEME_ROUTES names or in a function on
        SCHEME_INTERNAL: nothing wakes the scheme off the list."""
        allowed = set(self.SCHEME_INTERNAL)
        for wake in self.wakes():
            allowed.add(("PdfPaneListener." + wake) if wake.startswith("on_")
                        else wake)
        seen = set()
        for module in _package_modules():
            tree = _tree(module)
            for node in tree.body:
                if not isinstance(node, (ast.FunctionDef, ast.ClassDef)):
                    self.assertFalse(_refs(node) & self.MOVERS,
                                     "%s, line %d" % (module, node.lineno))
            for name, node in _defs(tree).items():
                for used in _refs(node) & self.MOVERS:
                    seen.add(name)
                    self.assertIn(name, allowed,
                                  "%s: %s reaches %s" % (module, name, used))
        for name in ("PdfPaneListener.on_activated_async", "_settings_changed",
                     "preferences_changed", "_tab_scheme_changed"):
            self.assertIn(name, seen, "the scan lost %s" % name)

    def test_each_route_names_a_check_that_drives_it(self):
        """Each id a route names is the first word of a check's label in a
        scheme probe, and the function holding that check calls the route's
        own wake-up (the real listener method, the hook, prepare_view, or a
        set on a tab)."""
        labelled = {}
        for probe in ("scheme_probe.py", "scheme_follow_probe.py"):
            tree = _tree(os.path.join("tools", "harness", probe))

            def walk(node, holder):
                for child in ast.iter_child_nodes(node):
                    here = child if isinstance(child, ast.FunctionDef) else holder
                    if isinstance(child, ast.Call) and isinstance(child.func, ast.Name) \
                            and child.func.id == "check" and child.args:
                        label = child.args[0]
                        if isinstance(label, ast.BinOp):
                            label = label.left
                        if isinstance(label, ast.Constant) and isinstance(label.value, str):
                            labelled.setdefault(label.value.split()[0], []).append(here)
                    walk(child, here)
            walk(tree, None)
        evidence = {"preferences_changed": {"preferences_changed"},
                    "plugin_loaded": {"prepare_view"},
                    "_tab_scheme_changed": {"set", "picker_hover",
                                            "picker_confirm", "Picker"}}
        for _, wake, ids in self.ROUTES:
            if ids is None:
                continue
            for check_id in ids.split(", "):
                holders = labelled.get(check_id)
                self.assertTrue(holders, "no check is labelled %s" % check_id)
                wanted = evidence.get(wake, {wake})
                self.assertTrue(any(holder is not None and _refs(holder) & wanted
                                    for holder in holders),
                                "%s does not call %s" % (check_id, wake))

    def test_the_plan_lists_the_same_routes(self):
        plan = _read(os.path.join("docs", "PLAN.md"))
        start, end = "<!-- SCHEME_ROUTES -->", "<!-- /SCHEME_ROUTES -->"
        self.assertEqual((plan.count(start), plan.count(end)), (1, 1))
        table = plan[plan.index(start) + len(start):plan.index(end)]
        rows = []
        for line in table.strip().splitlines():
            cells = [cell.strip().strip("`") for cell in line.strip().strip("|").split("|")]
            if cells[0] in ("route", "") or set(cells[0]) <= set("- "):
                continue
            rows.append((cells[0], cells[1], None if cells[2] == "none" else cells[2]))
        self.assertEqual(rows, list(self.ROUTES))

    def test_every_hook_is_one_sublime_calls(self):
        listener = [node for node in _tree("pdfpane.py").body
                    if isinstance(node, ast.ClassDef)
                    and node.name == "PdfPaneListener"][0]
        hooks = [item.name for item in listener.body
                 if isinstance(item, ast.FunctionDef) and item.name.startswith("on_")]
        self.assertIn("on_post_move", hooks)
        for hook in hooks:
            self.assertIn(hook, CALLBACKS_4213)


class TestParkedListsFreezeAtTheBuffersClose(unittest.TestCase):
    """Find All's lists parked for a Viewer-less heir are told the PDF
    closed at its buffer's last close (E10), on every route: on_close
    where it fires, and on_close_buffer, which Close Selected Tabs fires
    though it fires no on_pre_close and no on_close (E10-CS, closesel rig,
    4215 + 4213). tab_probe's E10CS row drives both."""

    def setUp(self):
        self.listener = _defs(_tree("pdfpane.py"))
        self.viewer = _defs(_tree("viewer.py"))

    def test_the_buffer_close_hook_is_wired(self):
        hook = self.listener.get("PdfPaneListener.on_close_buffer")
        self.assertIsNotNone(hook, "PdfPaneListener.on_close_buffer")
        self.assertIn("on_close_buffer", CALLBACKS_4213)
        self.assertEqual([arg.arg for arg in hook.args.args],
                         ["self", "buffer"])
        guarded = [node for node in ast.walk(hook)
                   if isinstance(node, ast.Try)
                   and ast.unparse(node.body[0])
                   == "V.lists_parked_buffer_closed(buffer.id())"]
        self.assertEqual(len(guarded), 1)
        self.assertEqual(ast.unparse(guarded[0].handlers[0].type),
                         "Exception")

    def test_on_close_still_tells_them(self):
        self.assertIn("V.lists_parked_last_close(view)",
                      _code(self.listener["PdfPaneListener.on_close"]))

    def test_both_by_the_buffer_key(self):
        """The hook's buffer id names the parked entry as _buffer_key names
        a view's buffer (the rig: on_close_buffer's id() is the key's)."""
        self.assertEqual(_code(self.viewer["_buffer_key"]).splitlines()[-1],
                         "return ('buffer', buffer_id())")
        self.assertEqual(_code(self.viewer["lists_parked_buffer_closed"]),
                         "_lists_parked_gone(('buffer', buffer_id), "
                         "listing.CLOSED)")
        self.assertEqual(_code(self.viewer["lists_parked_closed"]),
                         "_lists_parked_gone(_buffer_key(view), "
                         "listing.CLOSED)")


class TestCloseSelectedRunsFindAllsClose(unittest.TestCase):
    """Close Selected Tabs fires no on_pre_close and no on_close (closesel
    rig, 4215 + 4213): the views it closed -- listed in its window at
    on_window_command, in no window at on_post_window_command -- get Find
    All's on_close handling there, by ids (Close Selected S1-S3; tab_probe's
    CS1-CS3 drive it)."""

    def setUp(self):
        self.pdfpane = _defs(_tree("pdfpane.py"))
        self.matches = _defs(_tree("matches.py"))

    def test_the_command_is_seen_before(self):
        code = _code(self.pdfpane["PdfPaneListener.on_window_command"])
        self.assertIn("if command_name == 'close_selected':\n"
                      "    _close_selected_seen(window)", code)

    def test_its_closed_views_get_view_gone_after(self):
        code = _code(self.pdfpane["PdfPaneListener.on_post_window_command"])
        self.assertIn("if command_name == 'close_selected':\n"
                      "    for view_id, buffer_id in "
                      "_close_selected_gone(window):\n"
                      "        try:\n"
                      "            matches.view_gone(view_id, buffer_id)\n"
                      "        except Exception:\n"
                      "            traceback.print_exc()", code)

    def test_closed_means_listed_nowhere(self):
        code = _code(self.pdfpane["_close_selected_gone"])
        self.assertIn("include_transient=True", code)
        self.assertIn("if pair[0] not in listed", code)
        self.assertNotIn("is_valid", code)

    def test_on_close_takes_the_same_path(self):
        self.assertIn("matches.view_closed(view)",
                      _code(self.pdfpane["PdfPaneListener.on_close"]))
        self.assertEqual(_code(self.matches["view_closed"]),
                         "view_gone(view.id(), view.buffer_id())")


class TestSchemeFollowsTheWindow(unittest.TestCase):
    """The rules of box 25 that the probes cannot see break, read off the
    code (designs v3.2 to v3.6.1, "wiring"); scheme_follow_probe.py runs
    the behaviour. Each test names the mutation it is there to catch."""

    @classmethod
    def setUpClass(cls):
        cls.defs = _defs(_tree("viewer.py"))

    def code(self, name):
        return _code(self.defs[name])

    def test_the_preferences_hook_reads_nothing(self):
        """S6: inside the set every inheriting view still answers the old
        scheme. Mutation: re-adding restyle_all()."""
        hook = self.defs["preferences_changed"]
        statements = [ast.unparse(s) for s in hook.body
                      if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant)
                              and isinstance(s.value.value, str))]
        self.assertEqual(statements, ["sublime.set_timeout(_note_readings, 0)",
                                      "_settle_later()"])

    def test_the_note_never_acts(self):
        """It names a candidate and nothing else. Mutation: restyle_all in
        its place."""
        refs = _refs(self.defs["_note_readings"])
        for acting in ("_scheme_settles", "sync_scheme", "restyle", "restyle_all",
                       "_scheme_file", "_put_on_tab", "set"):
            self.assertNotIn(acting, refs)

    def test_reader_colours_follows_the_project_before_any_style_read(self):
        """The panel takes the project's keys before it is read, and a light
        or dark panel pointed is never a move (QD ii). Mutation: `moved =
        True` on a point."""
        body = self.code("reader_colours")
        self.assertLess(body.index("_follow_project(window, first)"),
                        body.index(".style()"))
        assigned = [n for n in ast.walk(self.defs["reader_colours"])
                    if isinstance(n, (ast.Assign, ast.AugAssign))
                    and "moved" in [ast.unparse(t) for t in
                                    (n.targets if isinstance(n, ast.Assign) else [n.target])]]
        self.assertEqual(len(assigned), 1)

    def test_sync_scheme_acts_at_once_only_in_a_hook_pass(self):
        """S1a: a move acts at once only in a project hook's pass.
        Mutation: `at_once = moved` (v3.1's broad rule). The record comes
        before PdfPane's own set."""
        body = self.code("sync_scheme")
        self.assertIn("at_once = moved and window.id() in _scheme_woken", body)
        self.assertLess(body.index("_watch_tab(view, wanted)"),
                        body.index("_put_on_tab(view, wanted)"))

    def test_a_reading_is_forgotten_only_with_its_windows_last_tab(self):
        """S5: _scheme_settled is stored by subscript, read with .get, `in`
        or a loop, and deleted by name only in _forget_empty_windows: a
        forgotten reading makes the next one a first reading, acted on at
        once, a hover included. Mutation: HEAD's pop."""
        for module in _package_modules():
            for name, func in _defs(_tree(module)).items():
                parents = {}
                for node in ast.walk(func):
                    for child in ast.iter_child_nodes(node):
                        parents[child] = node
                for node in ast.walk(func):
                    if not (isinstance(node, ast.Name) and node.id == "_scheme_settled"):
                        continue
                    up = parents.get(node)
                    where = "%s: %s" % (module, name)
                    if isinstance(up, ast.Attribute):
                        self.assertEqual(up.attr, "get", where)
                    elif isinstance(up, ast.Subscript):
                        if isinstance(up.ctx, ast.Del):
                            self.assertEqual(name, "_forget_empty_windows", where)
                        else:
                            self.assertIsInstance(up.ctx, ast.Store, where)
                    elif isinstance(up, ast.Compare):
                        self.assertTrue(all(isinstance(op, (ast.In, ast.NotIn))
                                            for op in up.ops), where)
                    elif isinstance(up, ast.comprehension):
                        self.assertEqual(name, "_forget_empty_windows", where)
                    else:
                        self.fail("%s uses _scheme_settled as %s"
                                  % (where, type(up).__name__))
        self.assertIn("del _scheme_settled[window_id]",
                      self.code("_forget_empty_windows"))

    def test_the_woken_window_is_cleared_in_a_finally(self):
        """A hook pass that raised must not leave its window woken, or every
        later reading there would act at once. Mutation: no discard."""
        func = self.defs["project_changed"]
        adds = [n for n in ast.walk(func) if isinstance(n, ast.Call)
                and ast.unparse(n.func) == "_scheme_woken.add"]
        tries = [n for n in ast.walk(func) if isinstance(n, ast.Try)]
        self.assertEqual(len(adds), 1)
        self.assertEqual(len(tries), 1)
        self.assertIn("restyle_all(only=window.id())",
                      "\n".join(ast.unparse(s) for s in tries[0].body))
        self.assertEqual([ast.unparse(s) for s in tries[0].finalbody],
                         ["_scheme_woken.discard(window.id())"])
        everywhere = _read("viewer.py")
        self.assertEqual(everywhere.count("_scheme_woken.add("), 1)
        self.assertEqual(everywhere.count("_scheme_woken.discard("), 1)

    def test_one_setter_for_a_tabs_scheme_keys(self):
        """Every set of a scheme key on a tab is _put_on_tab's, so PdfPane's
        own sets are unheard; _follow_project and reader_colours set hidden
        panels. The flag gives back what it held. Mutations: a set loop of
        sync_scheme's own; `finally` assigning None (K6 runs it)."""
        keys = {"SCHEME_KEYS", "COLOR_SCHEME", "LIGHT_COLOR_SCHEME", "DARK_COLOR_SCHEME"}
        for name, func in self.defs.items():
            for node in ast.walk(func):
                if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and node.func.attr == "set" and node.args):
                    continue
                key = node.args[0]
                literal = isinstance(key, ast.Constant)
                if not literal and _refs(key) in ({"SAVE_OPEN"},
                                                  {"CAPTION_MARK"},
                                                  {"SAVE_AS_COPY"},
                                                  {"ASK_PENDING"},
                                                  {"declined", "SOFL"},
                                                  {"declined", "SOFL_HELD"},
                                                  {"APPEARANCE_SETTING"}):
                    continue                # SUB+'s marks (S-1, S-6), C-7,
                    #                         the mirrored ask (V9-4), our
                    #                         modal's hold (Call 21), the
                    #                         page appearance (PdfPane's own
                    #                         settings, not a tab's scheme)
                if literal and not str(key.value).endswith("color_scheme"):
                    continue
                if name == "write_tool_choice":
                    continue                # the palette's tool choice:
                    #                         PdfPane's own settings (a
                    #                         *_path, a wsl_*_paths map),
                    #                         not a tab's
                if not literal and not (_refs(key) & keys) \
                        and name in ("prepare_view", "_give_keys",
                                     "y_everywhere", "_open_kept"):
                    continue                # VIEW_SETTINGS and _HANDED, below
                    #                         (_open_kept: R-REOPEN's carry,
                    #                         _give_keys' keys, carry_of)
                self.assertIn(name, ("_put_on_tab", "_follow_project", "reader_colours"),
                              "%s sets %s" % (name, ast.unparse(key)))
        for constant in ("VIEW_SETTINGS", "_HANDED"):
            self.assertFalse(set(_viewer_constant(constant))
                             & {"color_scheme", "light_color_scheme", "dark_color_scheme"})
        put = self.defs["_put_on_tab"]
        stores = [n for n in ast.walk(_tree("viewer.py"))
                  if isinstance(n, ast.Name) and n.id == "_scheme_setting"
                  and isinstance(n.ctx, ast.Store)]
        in_put = [n for n in ast.walk(put)
                  if isinstance(n, ast.Name) and n.id == "_scheme_setting"
                  and isinstance(n.ctx, ast.Store)]
        self.assertEqual(len(stores), len(in_put) + 1)     # + its module default
        # Only this pins the `finally` itself: a behaviour pin (review 1's RV2)
        # needs a callback's exception to pass through set(), which the
        # harness fixture does and Sublime most likely does not.
        tries = [n for n in ast.walk(put) if isinstance(n, ast.Try)]
        self.assertEqual([ast.unparse(s) for s in tries[0].finalbody],
                         ["_scheme_setting = prior"])

    def test_the_markers_writers(self):
        """_scheme_foreign is written in four places only: the watcher's
        store, _put_on_tab's store or pop, the watcher's pop when the tab
        agrees again, and _unwatch_tab. Mutation: the agreeing pop deleted
        -- only this test sees it (box 25 v3.5, call 4)."""
        writes = {}
        for name, func in self.defs.items():
            for node in ast.walk(func):
                if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store) \
                        and ast.unparse(node.value) == "_scheme_foreign":
                    writes.setdefault(name, []).append("store")
                elif isinstance(node, ast.Call) \
                        and ast.unparse(node.func) == "_scheme_foreign.pop":
                    writes.setdefault(name, []).append("pop")
        self.assertEqual({name: sorted(kinds) for name, kinds in writes.items()},
                         {"_tab_scheme_changed": ["pop", "store"],
                          "_put_on_tab": ["pop", "store"],
                          "_unwatch_tab": ["pop"]})
        body = self.code("_tab_scheme_changed")
        self.assertLess(body.index("if not changed:"),
                        body.index("_scheme_foreign.pop(view.id(), None)"))

    def test_the_arm(self):
        """Where the watcher does not undo: one `if` whose test is `all` of
        PdfPane's files and the limit; its arm marks the tab read lately and
        queues two timers, the limit's end and the 0 ms reading; its else is
        the settle timer. Nothing read here. Mutations: `any` for `all`;
        the limit clause deleted."""
        func = self.defs["_tab_scheme_changed"]
        arms = [n for n in ast.walk(func) if isinstance(n, ast.If)
                and "_is_pages" in ast.unparse(n.test)]
        self.assertEqual(len(arms), 1)
        test = ast.unparse(arms[0].test)
        self.assertRegex(test, r"^all\(\(?_is_pages\(", test)
        self.assertIn("view.id() not in _scheme_read_lately", test)
        self.assertNotIn("window", test)
        arm = "\n".join(ast.unparse(s) for s in arms[0].body)
        self.assertIn("_scheme_read_lately.add(tab)", arm)
        self.assertIn("sublime.set_timeout(lambda: _scheme_read_lately.discard(tab), "
                      "SCHEME_SETTLE_MS)", arm)
        self.assertIn("sublime.set_timeout(lambda: _read_after_own_file(view), 0)", arm)
        self.assertEqual([ast.unparse(s) for s in arms[0].orelse], ["_settle_later()"])
        for read in ("style", "reader_colours", "sync_scheme", "restyle_all"):
            self.assertNotIn(read, _refs(func))

    def test_the_limit(self):
        """_scheme_read_lately is written in the arm only: an add, and a
        discard inside its timer. Mutation: the discard timer deleted
        (P41a and P41b run it)."""
        everywhere = _read("viewer.py")
        self.assertEqual(everywhere.count("_scheme_read_lately.add("), 1)
        self.assertEqual(everywhere.count("_scheme_read_lately.discard("), 1)
        self.assertNotIn("_scheme_read_lately.clear(", everywhere)
        self.assertIn("_scheme_read_lately.discard(", self.code("_tab_scheme_changed"))

    def test_the_reading(self):
        """The 0 ms reading: restyle_all when a reading can be taken, else
        the settle timer, in the two arms of one `if`."""
        func = self.defs["_read_after_own_file"]
        ifs = [n for n in func.body if isinstance(n, ast.If)]
        self.assertEqual(len(ifs), 1)
        self.assertIn("reader_colours(window) is not None", ast.unparse(ifs[0].test))
        self.assertEqual([ast.unparse(s) for s in ifs[0].body], ["restyle_all()"])
        self.assertEqual([ast.unparse(s) for s in ifs[0].orelse], ["_settle_later()"])
        self.assertEqual(_code(func).count("reader_colours("), 1)

    def test_one_prefix(self):
        """PdfPane's files are written and recognised by one prefix."""
        for name in ("_scheme_file", "_is_pages", "_paper_from_tab_allowed"):
            self.assertIn("SCHEME_RESOURCES", _refs(self.defs[name]), name)
        tree = _tree("viewer.py")
        docstrings = {id(node.body[0].value) for node in ast.walk(tree)
                      if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef))
                      and node.body and isinstance(node.body[0], ast.Expr)
                      and isinstance(node.body[0].value, ast.Constant)}
        spelled = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant)
                   and isinstance(n.value, str) and "User/PdfPane" in n.value
                   and id(n) not in docstrings]
        self.assertEqual(spelled, [], "spelled out: %r" % spelled)

    def test_the_close_order(self):
        """A tab's scheme record goes after its workers are told to stop,
        and a view already gone is no error. The pages go first: their erase
        (the one eraser, by the key) before the scheme record."""
        body = self.code("Viewer.close")
        self.assertLess(body.index("self._erase_through_the_buffer()"),
                        body.index("_unwatch_tab(self.view)"))
        unwatch = self.defs["_unwatch_tab"]
        guarded = [n for n in ast.walk(unwatch) if isinstance(n, ast.Try)
                   and "clear_on_change(SCHEME_WATCH)" in ast.unparse(n.body[0])]
        self.assertEqual(len(guarded), 1)
        self.assertEqual(ast.unparse(guarded[0].handlers[0].type), "Exception")
        self.assertIn("_unwatch_tab(view)", self.code("_open_failed"))

    def test_the_gate(self):
        """Every restyle goes through one check before it takes the pages'
        paper from the tab: restyle() calls _paper_from_tab_allowed once,
        when sync_scheme reports nothing, before any _tab_style read; nothing
        else calls it. Mutation: the call deleted."""
        func = self.defs["Viewer.restyle"]
        body = _code(func)
        self.assertEqual(body.count("_paper_from_tab_allowed(self.view)"), 1)
        self.assertIn("if worn is None and (not _paper_from_tab_allowed(self.view)):", body)
        self.assertLess(body.index("_paper_from_tab_allowed"), body.index("_tab_style()"))
        callers = [name for name, node in self.defs.items()
                   if "_paper_from_tab_allowed" in _refs(node)]
        self.assertEqual(callers, ["Viewer.restyle"])
        self.assertIn("_scheme_worn.get(view.id())", self.code("_paper_from_tab_allowed"))

    def test_the_give_up(self):
        """v3.6.1: a file given up on is recorded where the give-up happens
        -- a file that cannot be written, a listing poll that ran out -- and
        read only by the gate; the poll's give-up re-evaluates the pages
        once, before it stops waiting, so it starts no new poll."""
        writers = [name for name, node in self.defs.items()
                   if "_scheme_given_up" in _code(node) and name != "_paper_from_tab_allowed"]
        self.assertEqual(sorted(writers), ["_await_listing", "_scheme_file"])
        self.assertRegex(self.code("_scheme_file"),
                         r"_scheme_given_up\.add\(resource\)\s+return None")
        look = [n for n in ast.walk(self.defs["_await_listing"])
                if isinstance(n, ast.FunctionDef) and n.name == "look"][0]
        give_up = "\n".join(ast.unparse(s) for s in look.body[0].orelse[0].orelse)
        self.assertLess(give_up.index("_scheme_given_up.add(resource)"),
                        give_up.index("restyle_all()"))
        self.assertLess(give_up.index("restyle_all()"),
                        give_up.index("_scheme_waiting.discard(resource)"))
        self.assertIn("_scheme_given_up", self.code("_paper_from_tab_allowed"))


def _top_level(tree):
    """The statements a module runs at import, into `if` and `try` bodies,
    as load_module sees their bindings."""
    found = []
    pending = list(tree.body)
    while pending:
        node = pending.pop(0)
        found.append(node)
        if isinstance(node, ast.If):
            pending.extend(node.body + node.orelse)
        elif isinstance(node, ast.Try):
            pending.extend(node.body + node.orelse + node.finalbody)
            for handler in node.handlers:
                pending.extend(handler.body)
    return found


class TestPrintIsWiredAsTheSpecSays(unittest.TestCase):
    """Print (docs/PLAN.md, "Print: the pages, the way Sublime prints").

    Sublime registers every public TextCommand a module holds at import
    (sublime_plugin.load_module), and runs the LAST html_print registered.
    So what can break Print on every tab is visible in the source: a second
    html_print, one that can be disabled, or a foreign command class bound
    under a public name, which registers it a second time.
    """

    def html_prints(self):
        found = []
        for module in _package_modules():
            for node in ast.walk(_tree(module)):
                if isinstance(node, ast.ClassDef) \
                        and command_name(node.name) == "html_print":
                    found.append((module, node))
        return found

    def test_one_html_print(self):
        found = self.html_prints()
        self.assertEqual([m for m, _n in found], ["printing.py"])

    def test_defined_only_with_something_to_hand_on_to(self):
        tree = _tree("printing.py")
        guard = [node for node in _top_level(tree)
                 if isinstance(node, ast.If)
                 and any(isinstance(b, ast.ClassDef)
                         and b.name == "HtmlPrintCommand" for b in node.body)]
        self.assertEqual(len(guard), 1)
        self.assertEqual(ast.unparse(guard[0].test), "_delegate_exists()")
        self.assertEqual([ast.unparse(s) for s in guard[0].orelse],
                         ["globals().pop('HtmlPrintCommand', None)"])
        helper = [n for n in tree.body if isinstance(n, ast.FunctionDef)
                  and n.name == "_delegate_exists"][0]
        # The check sits in a try; an exception counts as nothing found.
        self.assertIsInstance(helper.body[0], ast.Try)
        self.assertIn("other_html_prints()", ast.unparse(helper))

    def test_it_can_never_be_disabled_or_asked_for_input(self):
        _module, node = self.html_prints()[0]
        methods = [b.name for b in node.body if isinstance(b, ast.FunctionDef)]
        self.assertEqual(methods, ["run"])
        for forbidden in ("is_enabled", "is_visible", "want_event", "input"):
            self.assertNotIn(forbidden, methods)

    def test_it_never_returns_early_on_too_old(self):
        self.assertNotIn("too_old", _read("printing.py"))

    def test_no_module_binds_a_command_class_it_did_not_define(self):
        for module in _package_modules():
            tree = _tree(module)
            defined = {n.name for n in ast.walk(tree)
                       if isinstance(n, ast.ClassDef)}
            for node in _top_level(tree):
                names = []
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    names = [a.asname or a.name for a in node.names]
                elif isinstance(node, ast.Assign):
                    names = [t.id for t in node.targets
                             if isinstance(t, ast.Name)]
                for name in names:
                    if name.startswith("_") or not name.endswith("Command"):
                        continue
                    self.assertIn(name, defined, "%s binds %s, a command "
                                  "class it does not define" % (module, name))

    def test_pdfpane_imports_printing_as_a_module_only(self):
        for node in _top_level(_tree("pdfpane.py")):
            if isinstance(node, ast.ImportFrom) and node.module \
                    and "printing" in node.module:
                self.fail("pdfpane.py imports names from printing")

    def test_the_removed_names_are_gone(self):
        pdfpane = _read("pdfpane.py")
        for gone in ("_PRINT_COMMANDS", "_print_instead",
                     "PdfPanePrintWindowCommand", "pdf_pane_print_window",
                     "PdfPanePrintCommand", "_lpr_done", "_fell_back",
                     "to_viewer", '"lpr"', '"print")'):
            self.assertNotIn(gone, pdfpane, gone)
        self.assertNotIn("to_viewer", _read("Default.sublime-commands"))

    def test_the_stale_sentences_are_corrected(self):
        stale = [
            ("pdfpane.py", "# The Edit menu will not come through here. A "
                           "menu dispatch does not reach\n# on_text_command"),
            ("pdfpane.py", "a menu dispatch is not a command dispatch it is "
                           "shown"),
            ("viewer.py", "route reaches no hook (see _UNDO_COMMANDS in "
                          "pdfpane.py)"),
            ("tools/harness/suffix_probe.py",
             "# It reaches no hook, and it can take a splice back."),
            ("docs/VERIFY.md", "A menu dispatch never reaches the hook"),
            ("README.md", "a command chosen from a menu reaches no package"),
        ]
        for name, sentence in stale:
            self.assertNotIn(sentence, _read(name), name)

    def test_pictures_is_pure(self):
        """Copy > Image's records and point test (design v4 2): headless,
        so every rule of the gate is tested without Sublime."""
        import run
        self.assertIn("core/pictures.py", run.PURE_MODULES)
        self.assertEqual(run.sublime_imports(src("pictures.py")), [])

    def test_history_is_pure(self):
        """The better undo's model and composer (design rev 4, 12.1):
        headless, so every rule of the history is tested without Sublime."""
        import run
        self.assertIn("core/history.py", run.PURE_MODULES)
        self.assertEqual(run.sublime_imports(src("history.py")), [])

    def test_listing_is_pure(self):
        """Find All's frontier, identity and status lines (find-all design
        v3.5, 0.1-0.4, 6): headless, so every rule is tested without
        Sublime."""
        import run
        self.assertIn("core/listing.py", run.PURE_MODULES)
        self.assertEqual(run.sublime_imports(src("listing.py")), [])

    def test_clipboard_is_pure(self):
        """Copy > Image's clipboard (design v4 S5): headless, so every rule
        of the route is tested on fakes, never a real clipboard."""
        import run
        self.assertIn("core/clipboard.py", run.PURE_MODULES)
        self.assertEqual(run.sublime_imports(src("clipboard.py")), [])

    def test_printout_is_pure(self):
        import run
        self.assertIn("core/printout.py", run.PURE_MODULES)
        self.assertEqual(run.sublime_imports(src("printout.py")), [])

    def test_the_cancel_menu_item_shows_only_during_a_job(self):
        menu = json.loads(strip_comments(_read("Main.sublime-menu")))
        items = [c for c in menu[0]["children"]
                 if c.get("command") == "pdf_pane_cancel_printing"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].get("args"), {"menu": True})
        palette = json.loads(strip_comments(_read("Default.sublime-commands")))
        rows = [r for r in palette
                if r.get("command") == "pdf_pane_cancel_printing"]
        self.assertEqual(rows, [{"caption": "PdfPane: Cancel printing",
                                 "command": "pdf_pane_cancel_printing"}])
        prints = [r for r in palette if r.get("command") == "pdf_pane_print"]
        self.assertEqual(prints, [{"caption": "PdfPane: Print",
                                   "command": "pdf_pane_print"}])

    def test_nothing_binds_ctrl_p(self):
        for name in OS_KEYMAPS:
            for binding in keymap(name):
                self.assertNotIn("ctrl+p", binding.get("keys", []), name)


class TestTheExitHook(unittest.TestCase):
    """Sublime's exit (exit cleanup, 2026-11-22; X1 of its rows): neither
    plugin_unloaded nor atexit runs then; the listeners' on_exit runs after
    the API is down (with hot_exit false, after every view's on_pre_close
    and on_close). What runs, in which order and under which guards is
    pinned here, and that only the exit closes the start gate (W1, E1);
    what it does is tools/harness/exit_probe.py's (X2-X9c)."""

    PDFPANE = _defs(_tree("pdfpane.py"))
    PRINTING = _defs(_tree("printing.py"))
    RENDERER = _defs(_tree("renderer.py"))
    BOOT = _defs(_tree("boot.py"))

    def code(self, defs, name):
        self.assertIn(name, defs, "%s is gone" % name)
        return _code(defs[name])

    def test_the_listener_runs_at_exit(self):
        self.assertEqual(self.code(self.PDFPANE, "PdfPaneListener.on_exit"),
                         "at_exit()")

    def test_printing_then_the_gate_then_g5_each_guarded(self):
        """W1: print cancelled first, then the start gate, then every
        reader ended (R-READ-END), then the sweep; each step guarded against
        BaseException."""
        self.assertEqual(self.code(self.PDFPANE, "at_exit"), "\n".join([
            "for step in (printing.at_exit, R.close_start_gate, "
            "R.end_readers, R.release_scratch):",
            "    try:",
            "        step()",
            "    except BaseException:",
            "        traceback.print_exc()"]))

    def test_only_the_exit_closes_the_start_gate(self):
        """W1: not at an unload, not at atexit (the host lives then, so
        every adopt ends by itself)."""
        for defs, name in ((self.BOOT, "plugin_unloaded"),
                           (self.PDFPANE, "plugin_unloaded"),
                           (self.RENDERER, "release_scratch"),
                           (self.RENDERER, "_drop_scratch")):
            self.assertNotIn("close_start_gate", _refs(defs[name]), name)
        callers = sorted((name, qualified)
                         for name in ["boot.py"] + _core_files()
                         for qualified, node in _defs(_tree(name)).items()
                         if "close_start_gate" in _refs(node))
        self.assertEqual(callers, [("pdfpane.py", "at_exit")])

    def test_a_live_job_is_ended_before_the_instance_lock_goes(self):
        self.assertEqual(self.code(self.PRINTING, "at_exit"), "\n".join([
            "job = _job",
            "if job is not None and job.thread is not None and "
            "job.thread.is_alive():",
            "    try:",
            "        job.end_at_exit()",
            "    except BaseException:",
            "        log_traceback('end_at_exit')",
            "quietly(_let_go_of_instance)"]))

    def test_the_instance_lock_goes_by_the_owner_s_own_let_go(self):
        """At an exit and an unload alike: the held lock goes into
        printout.let_go_own_lock, never closed and then taken again by
        remove_dead_lock (rm-print-disable's flake, 2026-12-13)."""
        self.assertEqual(self.code(self.PRINTING, "_let_go_of_instance"),
                         "\n".join([
                             "with _instance_guard:",
                             "    lock = _instance[1]",
                             "    _instance[:] = [None, None]",
                             "if lock is not None:",
                             "    printout.let_go_own_lock(lock)"]))

    def test_end_at_exit_kills_without_a_wait_and_writes_the_claim(self):
        self.assertEqual(self.code(self.PRINTING, "Job.end_at_exit"),
                         "\n".join(["self.cancel()",
                                    "self.runner.kill_all(0)",
                                    "if self.opened:",
                                    "    self._write_final()"]))

    def test_one_final_write_for_the_stop_and_the_exit(self):
        self.assertEqual(
            self.code(self.PRINTING, "Job._write_final"),
            "self._state(self.final, self.failure_words if self.final == "
            "'failed' else '')")
        stop = _code(self.PRINTING["Job._stop"]).splitlines()
        self.assertIn("    self._write_final()", stop)
        self.assertIn("self.failure_words = reason", stop)
        self.assertIn("self._claim(state)", stop)
        self.assertLess(stop.index("self.failure_words = reason"),
                        stop.index("self._claim(state)"))

    def test_the_state_is_written_whole_under_the_state_lock(self):
        body = self.PRINTING["Job._state"].body[1:]     # past the docstring
        self.assertEqual(len(body), 1)
        self.assertIsInstance(body[0], ast.With)
        self.assertEqual(ast.unparse(body[0].items[0].context_expr),
                         "self.state_lock")
        inside = "\n".join(ast.unparse(s) for s in body[0].body)
        self.assertIn("if st == 'running' and self.final is not None:",
                      inside)
        self.assertIn("printout.state(sorted(self.done), dict(self.failed), "
                      "self.total, st, reason)", inside)

    def test_a_kept_state_keeps_its_tmp(self):
        self.assertIn("if printout.STATE in keep:\n"
                      "        keep += (printout.STATE_TMP,)",
                      _code(self.PRINTING["Job._clear"]))

    def test_the_page_counts_as_opened_on_the_ui_thread(self):
        opener = [n for n in ast.walk(self.PRINTING["Job._open"])
                  if isinstance(n, ast.FunctionDef) and n.name == "open_it"]
        self.assertEqual(len(opener), 1)
        sets = [ast.unparse(n) for n in ast.walk(opener[0])
                if isinstance(n, ast.If)
                and ast.unparse(n.test) == "answer['ok']"]
        self.assertEqual(sets, ["if answer['ok']:\n    self.opened = True"])

    def test_the_marker_never_takes_the_instance_lock(self):
        calls = [ast.unparse(n) for n in ast.walk(self.PRINTING["Job._mark"])
                 if isinstance(n, ast.Call)
                 and ast.unparse(n.func) == "instance_id"]
        self.assertEqual(calls, ["instance_id(take=False)"])


class TestTheSaveNet(unittest.TestCase):
    """The save net's wiring pins (docs/PLAN.md, "The save net, stage 1").

    A modal in the save path is what a close dismissed along with the
    reader's marks (T7, T8), so none may be reachable from on_pre_save. The
    net keeps no timer (v3.14): every exit of a save is an event."""

    PDFPANE = _defs(_tree("pdfpane.py"))
    VIEWER = _defs(_tree("viewer.py"))

    def reachable(self, start):
        """Every def of pdfpane.py and viewer.py the def `start` (qualified,
        as _defs names it) can reach by name: a method by its attribute, a
        function by its name."""
        defs = {}
        for table in (self.PDFPANE, self.VIEWER):
            for qualified, node in table.items():
                defs.setdefault(qualified.rsplit(".", 1)[-1], []).append(node)
        seen = {start}
        defs[start] = [self.PDFPANE[start]]
        queue = list(_refs(self.PDFPANE[start]))
        while queue:
            name = queue.pop()
            if name in seen or name not in defs:
                continue
            seen.add(name)
            for node in defs[name]:
                queue.extend(_refs(node) - seen)
        return seen, defs

    def test_no_modal_on_the_save_path(self):
        seen, defs = self.reachable("PdfPaneListener.on_pre_save")
        self.assertIn("_refuse", seen)
        self.assertIn("follow_rename", seen)
        for name in seen:
            for node in defs[name]:
                self.assertNotIn("error_message", _refs(node), name)

    def test_and_ctrl_s_raises_none(self):
        seen, defs = self.reachable("PdfPaneRefuseSaveCommand.run")
        self.assertIn("set_save_status", seen)
        for name in seen:
            for node in defs[name]:
                self.assertNotIn("error_message", _refs(node), name)

    SAVE_CODE = ("PdfPaneListener.on_pre_save", "PdfPaneListener._open",
                 "PdfPaneListener._pre_save", "PdfPaneListener._protect",
                 "PdfPaneListener._fail_closed",
                 "PdfPaneListener._refuse", "PdfPaneListener._save_as_copy",
                 "PdfPaneListener._divert", "PdfPaneListener._undivert",
                 "PdfPaneListener.on_post_save", "PdfPaneListener._finish",
                 "PdfPaneListener._finish_save_as",
                 "PdfPaneListener._read_cause_again",
                 "PdfPaneListener.on_pre_close",
                 "PdfPaneListener.on_post_text_command",
                 "PdfPaneRefuseSaveCommand.run", "_not_ready")
    VIEWER_SAVE_CODE = ("follow_rename", "hand_over", "finish_hand_over",
                        "attach", "_kept", "unwritten", "set_save_status",
                        "clear_save_status", "save_reason", "buffer_views",
                        "writes_in_place",
                        "refresh_save_status", "keep_dirty", "reopen",
                        "may_close", "say_locked", "say_missing",
                        "loaded_keyed",
                        "retry_wanted", "retry_on_activation", "file_state",
                        "complete_on_disk", "_open_failed", "rebuild_views")

    def test_no_delayed_timer_in_the_save_code(self):
        """v3.14: _arm_undivert and _save_as_abandoned are gone; what is left
        of time is set_timeout(..., 0), which decides nothing (14.23.5)."""
        delayed = []
        for table, names in ((self.PDFPANE, self.SAVE_CODE),
                             (self.VIEWER, self.VIEWER_SAVE_CODE)):
            for name in names:
                for node in ast.walk(table[name]):
                    if isinstance(node, ast.Call) and ast.unparse(
                            node.func).endswith("set_timeout"):
                        if len(node.args) > 1 and ast.unparse(
                                node.args[1]) not in ("0",):
                            delayed.append((name, ast.unparse(node.args[1])))
        self.assertEqual(delayed, [])
        for gone in ("PdfPaneListener._arm_undivert",
                     "PdfPaneListener._save_as_abandoned"):
            self.assertNotIn(gone, self.PDFPANE)

    def test_every_save_that_cannot_write_the_marks_refuses(self):
        """v3.11: no close scope; on_pre_save refuses on every route."""
        pre = _code(self.PDFPANE["PdfPaneListener._pre_save"])
        self.assertNotIn("closing", pre)
        self.assertNotIn("_is_closing", "".join(
            _code(node) for name, node in self.PDFPANE.items()
            if name.startswith("PdfPaneListener.")))
        self.assertEqual(pre.count("self._refuse(view, path, reason, gap)"),
                         2)


    # -- save net v3.14, IX: the refusal fails at the PDF itself

    def test_the_own_path_only_under_a_checked_hold(self):
        """The hold before the check, the check before the retarget onto
        the PDF, and the PDF named only inside the check's branch; never
        for a Save As (C-5)."""
        node = self.PDFPANE["PdfPaneListener._refuse"]
        code = _code(node)
        self.assertLess(code.index("savenet.hold(path)"),
                        code.index("savenet.holds(path)"))
        self.assertLess(code.index("savenet.holds(path)"),
                        code.index("view.retarget(target)"))
        branches = [sub for sub in ast.walk(node) if isinstance(sub, ast.If)
                    and "savenet.holds(path)" in ast.unparse(sub.test)]
        self.assertEqual(len(branches), 1)
        self.assertIn("target, kind = (path, 'held')",
                      "\n".join(ast.unparse(x) for x in branches[0].body))
        self.assertEqual(code.count("target, kind = (path"), 1)
        save_as = _code(self.PDFPANE["PdfPaneListener._save_as_copy"])
        self.assertEqual(save_as.count("self._refuse("),
                         save_as.count("own=False"))

    def test_a_hold_is_released_by_its_save_and_never_by_an_unload(self):
        """The buffer's last on_post_save, never an unload (SUB+ S-3); _refuse
        and _protect only a hold whose check failed, before the PDF is named;
        nothing else, on_pre_close included (14.23.17.11). 15b's
        _denied_elsewhere is gone (F1-ii)."""
        releasing = {name for name, node in self.PDFPANE.items()
                     if "release" in _refs(node)}
        # Not plugin_unloaded (S-3, K-2: C-32's belt is gone): an unload
        # can come inside a save's gap, and closes no hold.
        self.assertEqual(releasing, {"PdfPaneListener._refuse",
                                     "PdfPaneListener._protect",
                                     "PdfPaneListener.on_post_save"})
        refuse = _code(self.PDFPANE["PdfPaneListener._refuse"])
        self.assertEqual(refuse.count("savenet.release("), 1)
        self.assertIn("savenet.release(handle)", refuse.split(
            "else:", 1)[1])

    def test_ctrl_s_is_synchronous_and_its_read_is_issued_again(self):
        """X (C-4 gone): `save` without "async", so its on_post_save runs
        inside the command; its read-back's Revert again at the command's
        on_post_text_command, where a Revert reads (P21). And quiet (his
        decision 2026-12-09, nobox route A): no "Unable to save" box on a
        refused ctrl+s -- pinned as the one argument passed."""
        run = _code(self.PDFPANE["PdfPaneRefuseSaveCommand.run"])
        self.assertIn("view.run_command('save', {'quiet': True})", run)
        self.assertEqual(run.count("run_command('save'"), 1)
        self.assertNotIn("async", run)
        post = _code(self.PDFPANE["PdfPaneListener.on_post_text_command"])
        self.assertIn("command_name == 'pdf_pane_refuse_save'", post)
        self.assertLess(post.index("V.read_back_in_flight(tab)"),
                        post.index("tab.run_command('revert')"))

    # -- save net v3.14, G': one record of a buffer's open saves

    def test_one_record_per_buffer_counted_by_every_pre_and_post(self):
        """_open counts every pre into the buffer's record, keyed by buffer
        id; on_post_save takes one off and finishes the record at the
        last, in a finally that releases every hold (G rule 6); the finish
        has that one caller."""
        opened = _code(self.PDFPANE["PdfPaneListener._open"])
        self.assertIn("V.SAVES.get(view.buffer_id())", opened)
        self.assertIn("gap.entries += 1", opened)
        post = self.PDFPANE["PdfPaneListener.on_post_save"]
        code = _code(post)
        self.assertLess(code.index("gap.entries -= 1"),
                        code.index("if gap.entries > 0:"))
        self.assertLess(code.index("del V.SAVES[view.buffer_id()]"),
                        code.index("self._finish("))
        tries = [sub for sub in post.body if isinstance(sub, ast.Try)]
        self.assertEqual(len(tries), 1)
        inner = tries[0].body[0]
        self.assertIsInstance(inner, ast.Try)
        self.assertIn("self._finish(", ast.unparse(inner.body[0]))
        self.assertIn("savenet.release(handle)",
                      "\n".join(ast.unparse(x) for x in inner.finalbody))
        # SUB+ S-1: the open-save mark goes LAST, after every release, the
        # decoy's unlink and the copy's discard, in an outer finally that no
        # raise in those skips (M-1), and a try of its own: a raise there
        # keeps no hold.
        self.assertEqual(len(tries[0].finalbody), 1)
        last = tries[0].finalbody[0]
        self.assertIsInstance(last, ast.Try)
        self.assertEqual([ast.unparse(x) for x in last.body],
                         ["V.erase_save_mark(keyed)"])
        self.assertTrue(last.handlers)
        finishing = {name for name, node in self.PDFPANE.items()
                     if "_finish" in _refs(node)}
        self.assertEqual(finishing, {"PdfPaneListener.on_post_save"})
        self.assertEqual({name for name, node in self.PDFPANE.items()
                          if "gap.entries" in _code(node)},
                         {"PdfPaneListener._open",
                          "PdfPaneListener.on_post_save",
                          # a stuck buffer's own record (SUB+ S-5)
                          "PdfPaneListener._stuck_save"})

    def test_the_lookups_compare_identities(self):
        """M10 (step 12b): no lookup of the mark lists compares objects by
        `is`; an op's base is the read record's contents, never text_of
        (M5, K5); the note's commit resolves its mark by identity and,
        with no tab left, reopens nothing (part B)."""
        for name in ("Viewer.text_of", "Viewer.note_annotation",
                     "Viewer.remove_annotation", "Viewer.is_pending",
                     "Viewer.marked_for_removal", "Viewer.annot_at",
                     "Viewer.resolve", "Viewer._pending_add"):
            code = _code(self.VIEWER[name])
            self.assertIsNone(re.search(r"\bis annot\b|\bannot is "
                                        r"(?!None|not None)", code), name)
        # The better undo (1.3): every op's base is the file state the
        # history holds -- a mark first met is tracked with the read
        # record's contents, never text_of.
        code = _code(self.VIEWER["Viewer._mid"])
        self.assertIn("savenet.note_text(annot.contents)", code)
        for name in ("Viewer.remove_annotation", "Viewer._mid",
                     "Viewer._op_of"):
            self.assertNotIn("self.text_of", _code(self.VIEWER[name]), name)
        run = self.PDFPANE["PdfPaneNoteHereCommand.run"]
        done = [n for n in ast.walk(run) if isinstance(n, ast.FunctionDef)
                and n.name == "done"][0]
        code = _code(done)
        self.assertIn("now.resolve(panel.key)", code)
        branch = [n for n in ast.walk(done) if isinstance(n, ast.If)
                  and ast.unparse(n.test) == "keyed is None"][0]
        self.assertNotIn("ask(", ast.unparse(branch))

    def test_one_mutool_run_per_flush(self):
        """B4, C-21 (step 12a): write_pending makes one run, and the three
        old writers are not its parts any more."""
        code = _code(self.VIEWER["write_pending"])
        self.assertEqual(code.count("backend.apply_annotations("), 1)
        for gone in ("write_annotations", "delete_annotations",
                     "update_annotations"):
            self.assertNotIn(gone, code)

    def test_every_save_clears_the_host_line_first(self):
        """C1 (round 3, step 8b): the keyed pre's work begins with the
        clear, relay marked; findui lays nothing while X holds; the relay
        runs at a read-back's end and at the finish."""
        pre = _code(self.PDFPANE["PdfPaneListener._pre_save"])
        self.assertLess(pre.index("viewer.clear_suffix(relay=True)"),
                        pre.index("self._pdf_of(view)"))
        findui = _defs(_tree("findui.py"))
        for name in ("_lay", "_ensure_suffix"):
            body = [n for n in findui[name].body if not (
                isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))]
            self.assertIn("V.reading_back(view)", ast.unparse(body[0]), name)
        self.assertEqual({name for table in (self.PDFPANE, self.VIEWER)
                          for name, node in table.items()
                          if "relay_host" in _refs(node)
                          and name != "relay_host"},
                         {"read_back_done", "PdfPaneListener.on_post_save"})
        post = _code(self.PDFPANE["PdfPaneListener.on_post_save"])
        self.assertLess(post.index("savenet.release(handle)"),
                        post.index("V.relay_host(keyed)"))

    def test_the_save_as_outcome_is_read_from_the_target(self):
        """C1, C2, C4: the refusal while the buffer is not page lines
        (the layout first), the text recorded after write_copy -- by
        on_pre_save's one capture after the pre's work (batch 1 item 1,
        D-1), which the finish reads -- the verdict only_page_lines, an
        unreadable target its own verdict, and no is_pdf_file labelling."""
        copy = _code(self.PDFPANE["PdfPaneListener._save_as_copy"])
        self.assertLess(copy.index("viewer.layout is None"),
                        copy.index("V.read_back_in_flight(view)"))
        self.assertLess(copy.index("V.read_back_in_flight(view)"),
                        copy.index("viewer.buffer_is_ours()"))
        self.assertLess(copy.index("viewer.buffer_is_ours()"),
                        copy.index("viewer.write_copy(made, sizes,"))
        self.assertLess(copy.index("viewer.write_copy(made, sizes,"),
                        copy.index("gap.save_as ="))
        self.assertNotIn("view.substr(", copy)
        pre = _code(self.PDFPANE["PdfPaneListener.on_pre_save"])
        self.assertLess(pre.index("self._pre_save(keyed, gap)"),
                        pre.index("self._capture(keyed, gap)"))
        self.assertLess(pre.index("self._fail_closed(keyed, gap)"),
                        pre.index("self._capture(keyed, gap)"))
        self.assertIn("view.substr(",
                      _code(self.PDFPANE["PdfPaneListener._capture"]))
        self.assertNotIn("text", _code(self.PDFPANE[
            "PdfPaneListener._save_as_copy"]).split("gap.save_as =")[1])
        self.assertIn("_not_ready(view, ours)", copy)
        finish = _code(self.PDFPANE["PdfPaneListener._finish_save_as"])
        self.assertIn("text, hexed = (gap.text, gap.hexed)", finish)
        self.assertLess(finish.index(
            "savenet.only_page_lines(target, text, hexed=hexed)"),
            finish.index("savenet.copy_over(made[0], target)"))
        self.assertIn("except OSError as e:", finish)
        self.assertNotIn("is_pdf_file", finish)
        # C-4, C-5: the one byte copy, `went_over` in the statement after
        # it, then the bookkeeping; nothing in the finish deletes the copy.
        self.assertLess(finish.index("savenet.copy_over(made[0], target)"),
                        finish.index("gap.went_over = True"))
        self.assertLess(finish.index("gap.went_over = True"),
                        finish.index("flush_pending("))
        for name in ("_finish_save_as", "_copy_not_over", "_save_as_left",
                     "_booking_failed"):
            body = _code(self.PDFPANE["PdfPaneListener." + name])
            self.assertNotIn("_discard_copy", body, name)
            self.assertNotIn("os.unlink(made", body, name)
        post = _code(self.PDFPANE["PdfPaneListener.on_post_save"])
        self.assertLess(post.index("if gap.went_over:"),
                        post.index("self._discard_copy(gap.save_as[2])"))
        self.assertEqual({name for name, node in self.PDFPANE.items()
                          if "_discard_copy" in _refs(node)
                          and not name.endswith("._discard_copy")},
                         {"PdfPaneListener.on_post_save"})

    def test_the_own_name_rule_at_its_five_sites(self):
        """14.23.17.18 D (step 8a): _pdf_of, _is_save_as, ctrl+s's rename
        check, prepare_view's retarget test and find_view ask
        savenet.names_the_pdf, the first and third through own_name, which
        adopts a confirmed spelling outside an open save record (N3). No
        normcase decides a save; remember_page's keys keep it (C-45)."""
        self.assertIn("V.own_name(view, name, path)",
                      _code(self.PDFPANE["PdfPaneListener._pdf_of"]))
        self.assertIn("V.own_name(view, name, ours)",
                      _code(self.PDFPANE["PdfPaneRefuseSaveCommand.run"]))
        self.assertIn("savenet.names_the_pdf(name, ours) == 'not'",
                      _code(self.PDFPANE["PdfPaneListener._is_save_as"]))
        self.assertIn("savenet.names_the_pdf(name, path) == 'not'",
                      _code(self.VIEWER["prepare_view"]))
        self.assertIn("savenet.names_the_pdf(path, shown) != 'not'",
                      _code(self.VIEWER["find_here"]))
        own = _code(self.VIEWER["own_name"])
        self.assertLess(own.index("not saving(view)"),
                        own.index("view.settings().set('pdf_pane_path', "
                                  "name)"))
        normcased = {name for table in (self.PDFPANE, self.VIEWER)
                     for name, node in table.items()
                     if "normcase" in _code(node)}
        # bar_text (P-1, batch 4) compares a kept copy's folder with TEMP
        # for the bar's wording only; it decides no save. So does
        # tool_gone_parts (R-TOOLSAVE (b), R-TOOLGONE; tool_gone_line's
        # words since unverified-design 6): a gone tool's path with the
        # setting now, for its remedy -- the save is refused already; and
        # _binary_of (R-FOUND): a tool's path, never a PDF's.
        self.assertEqual(normcased, {"remember_page", "remembered_page",
                                     "bar_text", "tool_gone_parts",
                                     "_binary_of"})

    def test_the_line_reads_its_cause_again_after_the_release(self):
        """14.23.17.1 (C-35): after the finally that releases every hold,
        never inside it; only for a refusal that found the PDF read-only,
        and "writable now" only when the re-read finds nothing."""
        post = self.PDFPANE["PdfPaneListener.on_post_save"]
        code = _code(post)
        tries = [sub for sub in ast.walk(post) if isinstance(sub, ast.Try)]
        self.assertNotIn("_read_cause_again", ast.unparse(tries[0]))
        self.assertLess(code.index("savenet.release(handle)"),
                        code.index("self._read_cause_again(keyed, gap)"))
        again = _code(self.PDFPANE["PdfPaneListener._read_cause_again"])
        self.assertIn("gap.reason != 'read-only'", again)
        self.assertIn("cause or 'writable now'", again)
        self.assertEqual({name for name, node in self.PDFPANE.items()
                          if "_read_cause_again" in _refs(node)},
                         {"PdfPaneListener.on_post_save"})

    def test_the_keyed_pre_does_the_work_and_a_later_one_only_protects(self):
        """C-36 and 14.23.17.3, amended by 15g (C-60, F7): the first pre
        does the work, as the keyed view (_keyed_for) -- a keyed view as
        itself, an unkeyed one for a live keyed view of its buffer or, with
        none, as itself adopted; while the work is open an unkeyed pre only
        counts and a keyed one only protects."""
        code = _code(self.PDFPANE["PdfPaneListener.on_pre_save"])
        self.assertIn("self._keyed_for(view, gap)", code)
        self.assertLess(code.index("if gap.keyed is not None:"),
                        code.index("gap.keyed = keyed.id()"))
        self.assertLess(code.index("gap.keyed = keyed.id()"),
                        code.index("self._pre_save(keyed, gap)"))
        keyed_for = _code(self.PDFPANE["PdfPaneListener._keyed_for"])
        for first, then in (("view.settings().get('pdf_pane_path')",
                             "if gap.keyed is not None:"),
                            ("if gap.keyed is not None:",
                             "V.live_keyed(view)"),
                            ("V.live_keyed(view)", "V.adopt(view, "
                             "attach_now=False)")):
            self.assertLess(keyed_for.index(first), keyed_for.index(then))
        protect = _code(self.PDFPANE["PdfPaneListener._protect"])
        for work in ("_divert", "_refuse", "_save_as_copy", "flush_pending",
                     "retarget"):
            self.assertNotIn(work, protect)

    def test_w1_appends_only_over_the_head_its_copy_read(self):
        """Step 14b (R3-3): W1's frame carries the copy-in's h0; before a
        byte is written, the first L bytes are hashed through the held
        handle -- never by path -- after the size, mtime and identity gate,
        and a mismatch refuses with its line."""
        defs = _defs(_tree("renderer.py"))
        source = open(src("renderer.py"), encoding="utf-8").read()
        self.assertIn('"${hh:--}"', source)
        self.assertIn('h0=$({ cat -- "$pdf"', source)
        sha = _code(defs["_held_head_sha"])
        self.assertIn("held.seek(0)", sha)
        self.assertIn("held.read(min(W1_HASH_CHUNK, left))", sha)
        self.assertNotIn("open(", sha)
        apply = _code(defs["MuPdfBackend._apply_w1"])
        for first, then in (("savenet.identity(now) != ident",
                             "_held_head_sha(held, length) != head"),
                            ("_held_head_sha(held, length) != head",
                             "self._flushed(0"),
                            ("_held_head_sha(held, length) != head",
                             "held.seek(length)")):
            self.assertLess(apply.index(first), apply.index(then))
        self.assertIn("was not the file's own bytes -- nothing written", apply)

    def test_no_belt_and_no_15e(self):
        """(C) C-8 and C-1: no snapshot, no put-back, no 15e alias check
        anywhere -- every Save As is the landed one, and a plain save's
        retargets are checked in its pre instead."""
        for gone in ("PdfPaneListener._snapshot", "PdfPaneListener._alias_landed",
                     "put_back"):
            self.assertNotIn(gone, self.PDFPANE)
        for gone in ("untouched", "on_local_fixed_volume"):
            self.assertNotIn(gone, _defs(_tree("savenet.py")))
        for name, node in self.PDFPANE.items():
            refs = _refs(node)
            self.assertNotIn("_rescue", refs, name)
            self.assertNotIn("RESCUE_LIMIT", refs, name)
            self.assertNotIn("alias", refs, name)

    def test_the_orphan_hands_over_before_its_is_valid_test(self):
        """15g, I2 (C-57, C-59; the attack's F1): the orphan's poll asks
        liveness FIRST, by the view's id, before the is_valid() test that
        would close it with the marks; its hand-over finds the survivors by
        the buffer key it keeps, never through its closed view; liveness is
        window membership, or a move bracket bounded by is_valid() used
        only as a closed signal (drag-adopt): live_views asks is_valid()
        only of a MOVING entry, before its _buffer_key, and live,
        live_keyed and orphan_of never ask it; every adoption re-tests on
        the UI thread (F9)."""
        poll = _code(self.VIEWER["Viewer.poll"])
        self.assertLess(poll.index("live(self.view)"),
                        poll.index("if not self.view.is_valid():"))
        self.assertIn("sublime.set_timeout(self._hand_on, 0)", poll)
        # #4: the tick's turn takes liveness off S, first, for every Viewer
        # (an asleep one, one on the slow beat), by the view's id alone.
        beat = _code(self.VIEWER["Viewer.beat"])
        self.assertLess(beat.index("if self.view.id() not in live_ids:"),
                        beat.index("if self.asleep:"))
        self.assertIn("sublime.set_timeout(self._hand_on, 0)", beat)
        hand = _code(self.VIEWER["Viewer._hand_on"])
        self.assertIn("live_views(self._shared_key)", hand)
        for asked in ("self.view.settings()", "self.view.buffer",
                      "buffer_views(self.view)"):
            self.assertNotIn(asked, hand)
        for name in ("live", "live_keyed", "orphan_of"):
            self.assertNotIn("is_valid", _code(self.VIEWER[name]), name)
        # live_views: is_valid() only on a MOVING entry, and before that
        # entry's buffer is read (a closed view's buffer is never asked).
        views = self.VIEWER["live_views"]
        asks = [n for n in ast.walk(views) if isinstance(n, ast.Call)
                and isinstance(n.func, ast.Attribute)
                and n.func.attr == "is_valid"]
        self.assertEqual(len(asks), 1)
        moving = [n for n in ast.walk(views)
                  if isinstance(n, ast.comprehension)
                  and "MOVING" in ast.unparse(n.iter)]
        self.assertEqual(len(moving), 1)
        self.assertIn(asks[0], list(ast.walk(moving[0])))
        test = ast.unparse(moving[0])
        self.assertLess(test.index("is_valid()"), test.index("_buffer_key("))
        # live() stays "listed": it never reads MOVING.
        self.assertNotIn("MOVING", _refs(self.VIEWER["live"]))
        adopt = _code(self.VIEWER["adopt"])
        self.assertLess(adopt.index("live_keyed(view) is not None"),
                        adopt.index("_give_keys("))

    def test_a_drag_opens_and_ends_a_move_bracket(self):
        """drag-adopt: on_pre_move's only statement puts the view in
        MOVING, and on_post_move's first takes it out (the order is pinned
        in TestSchemeRoutes), so a clone activated inside a drag's gap does
        not adopt the dragged tab's document."""
        pre = self.PDFPANE["PdfPaneListener.on_pre_move"]
        self.assertEqual(_code(pre), "V.moving_out(view)")

    def test_the_work_fails_closed(self):
        """G4: every raise in the work reaches _fail_closed, which names
        the PDF only after a checked hold (Y1), releases nothing, and ends
        at the T-child otherwise."""
        pre = self.PDFPANE["PdfPaneListener.on_pre_save"]
        tries = [sub for sub in ast.walk(pre) if isinstance(sub, ast.Try)]
        self.assertEqual(len(tries), 1)
        self.assertEqual(ast.unparse(tries[0].body[0]),
                         "self._pre_save(keyed, gap)")
        self.assertIn("self._fail_closed(keyed, gap)",
                      ast.unparse(tries[0].handlers[0]))
        self.assertFalse(tries[0].finalbody)
        closed = _code(self.PDFPANE["PdfPaneListener._fail_closed"])
        self.assertNotIn("release", closed)
        # The one naming of the PDF comes after a checked hold, and before
        # the T-child; a hold that cannot be had is the T-child, whatever
        # another program's handle denies (F1-ii: 15b declined).
        at = [i for i in range(len(closed))
              if closed.startswith("view.retarget(pdf)", i)]
        self.assertEqual(len(at), 1)
        self.assertIn("savenet.holds(pdf)", closed[:at[0]])
        self.assertLess(at[0], closed.index("view.retarget(self.REFUSAL)"))
        for name in ("PdfPaneListener._fail_closed", "PdfPaneListener._refuse"):
            code = _code(self.PDFPANE[name])
            self.assertNotIn("_denied_elsewhere", code, name)
            self.assertNotIn("snapped", code, name)
        self.assertNotIn("PdfPaneListener._denied_elsewhere", self.PDFPANE)
        self.assertNotIn("writes_denied", _defs(_tree("savenet.py")))

    # The save net's v3.14 lines (step 13): each said by the code whole,
    # as the design words it -- one string constant equal to the line, so
    # no word of it can change unseen (review F9) -- and, where README
    # quotes it, README's quote, with X for the target and thesis.pdf for
    # the PDF, inside the line and in README.
    LINES = (
        ("savenet.py", "PdfPane: %s is writable now -- save again to write "
         "your marks", "thesis.pdf is writable now -- save again to write "
         "your marks"),
        ("pdfpane.py", "PdfPane: the Save As did not create %s -- nothing was "
         "written there, and your marks are still unsaved",
         "the Save As did not create X -- nothing was written there"),
        ("pdfpane.py", "PdfPane: could not read %s to check the Save As%s "
         "-- PdfPane did not put the copy there; %s may hold the buffer "
         "behind the tab's pages, not a PDF, and your marks are still "
         "unsaved", None),
        ("pdfpane.py", "%s is not a PDF: it holds what the Save As left "
         "there -- PdfPane could not put the copy there", None),
        ("pdfpane.py", "%s holds an incomplete file -- do not rely on it",
         None),
        ("viewer.py", "PdfPane: %d of your change(s) no longer fit %s (it was "
         "changed by another program) -- they were not written; the console "
         "lists them", None),
        # The orphans of a save that cannot tell (orphan-unsure): all of
        # them, and a mix with another program's.
        ("viewer.py", "PdfPane: %d of your change(s) no longer fit %s "
         "(PdfPane's own earlier save may have changed it) -- they were not "
         "written; the console lists them", None),
        ("viewer.py", "PdfPane: %d of your change(s) no longer fit %s -- they "
         "were not written; the console lists them and why", None),
        ("history.py", "PdfPane's own earlier save may have changed it", None),
        ("printing.py", "PdfPane: %d of your unsaved change(s) were not added "
         "to the print -- they no longer fit %s:", None),
        ("viewer.py", "PdfPane: %d of your change(s) do not fit %s as it "
         "reads now -- hidden; a save tries them against the file and lists "
         "any that no longer fit", "do not fit thesis.pdf as it reads now"),
        # The note panel's Enter (2026-11-26): another program's change
        # writes nothing (his "never offer to overwrite"); PdfPane's own
        # unconfirmed one is offered; a different mark is left alone.
        ("pdfpane.py", "PdfPane: that note was changed or replaced by another "
         "program -- your text is in the console", None),
        ("pdfpane.py", "PdfPane: that note was changed or replaced, maybe by "
         "PdfPane's own earlier save -- enter writes your text over it, esc "
         "keeps it", None),
        ("pdfpane.py", "PdfPane: that note was moved, recoloured or replaced "
         "by another program -- your text is in the console", None),
        ("pdfpane.py", "PdfPane: that note was removed or hidden -- your "
         "text is in the console", None),
        # The locks the file sets (hidden-marks rev 3b, his decision
        # 2026-11-26: honour them; refused rows greyed with the reason).
        ("viewer.py", "PdfPane: that %s is read-only in the file -- it "
         "cannot be changed", None),
        ("viewer.py", "PdfPane: that %s is locked in the file -- it cannot "
         "be removed", None),
        ("viewer.py", "PdfPane: that note's text is locked in the file -- it "
         "cannot be edited", None),
        ("history.py", "it is locked in the file", None),
        ("viewer.py", "PdfPane: %d of your change(s) touch marks locked in %s "
         "-- they were not written; the console lists them", None),
        ("pdfpane.py", "PdfPane: %s is no longer open -- your note text is "
         "in the console", None),
        # The note panel's held line is history.unknown_line's (its words
        # pinned in test_history); its fact, declined's (unverified-design
        # 5), which Save As's line reads too.
        ("declined.py", "PdfPane: %s has not finished loading", None),
        ("pdfpane.py", "%s -- Save As again in a moment", None),
        ("pdfpane.py", "PdfPane: could not remove the save's temp file (%s)",
         None),
        ("viewer.py", "PdfPane: %s is being %s -- %s in a moment", None),
        # F1-iii's lines, by outcome (B46).
        # (C)'s C-8 and C-9 lines.
        # Their lines last since nobox (savenet's status_line, his decision
        # 2026-12-09), as G4's.
        ("savenet.py", "PdfPane: Sublime did not move this save to its temp "
         "file -- it was refused; save again", None),
        ("savenet.py", "PdfPane could not confirm where Sublime will write "
         "this save -- it may not be refused; check %s after it", None),
        ("savenet.py", "PdfPane: a save reached this tab under a name it does "
         "not recognise (%s) -- it was refused", None),
        ("savenet.py", "PdfPane: this save of %s was refused -- see the "
         "console", None),
        ("pdfpane.py", "PdfPane: could not take %s off this tab -- do not "
         "save it until PdfPane runs again", None),
        ("viewer.py", "PdfPane: WSL could not make the save's working copy "
         "-- saved in place (slow); the console says why",
         "WSL could not make the save's working copy -- saved in place "
         "(slow); the console says why"),
    )
    # F1 review: README no longer promises Sublime's "has been deleted,
    # save anyway?" box (unmeasured on a never-read buffer, a VERIFY box);
    # it says what F1 gives: the save fails, whatever box Sublime shows.
    README_SAYS = ("A save of a deleted PDF fails the same way, whatever box "
                   "Sublime shows for it",
                   "being read back -- mark again in a moment",
                   "*Overwrite* there makes the file writable but writes "
                   "nothing",
                   "cannot be removed or edited here")

    def test_no_line_claims_what_an_unread_file_holds(self):
        """Batch 4 (Q), Q-1 (q5): "something other than the tab's pages"
        -- said of whole PDFs never opened -- appears nowhere in core."""
        for name in _core_files():
            self.assertNotIn("something other than the tab", _read(name),
                             name)

    def test_the_new_lines_are_said_and_quoted(self):
        import re
        readme = " ".join(_read("README.md").split())
        for module, line, quote in self.LINES:
            said = [n.value for n in ast.walk(_tree(module))
                    if isinstance(n, ast.Constant) and n.value == line]
            self.assertTrue(said, "%s does not say %r" % (module, line))
            if quote is not None:
                self.assertIn(quote, readme)
                self.assertIn(re.sub(r"\bX\b", "%s", quote).replace(
                    "thesis.pdf", "%s"), line)
        for line in self.README_SAYS:
            self.assertIn(line, readme)
        self.assertNotIn("has been deleted, save anyway?", readme)
        # A24 (c): no sentence of README says Overwrite writes the marks
        # (the refuted "Overwrite ... saves your marks"), and the one that
        # names it says it writes nothing.
        overwrite = [sentence for sentence in re.split(r"(?<=[.!?]) ", readme)
                     if "Overwrite" in sentence]
        self.assertTrue(overwrite)
        for sentence in overwrite:
            self.assertNotRegex(sentence, r"Overwrite\*?[^.]*\b(saves|writes|"
                                r"keeps) (your|the) marks")
            self.assertIn("writes nothing", sentence)

    def test_attach_follows_a_rename_first(self):
        """Step 8c (14.23.17.18 L): attach asks follow_rename before it
        says "not there"; the identity is kept on the view and handed to an
        heir; follow_rename reads it when there is no Viewer."""
        attach = _code(self.VIEWER["attach"])
        # B4 (repaired-saveas §6): attach's follow is the one helper,
        # follow_moved, which the poll's tick asks too.
        self.assertLess(attach.index("follow_moved(view, path)"),
                        attach.index("say_missing(view, path)"))
        moved = _code(self.VIEWER["follow_moved"])
        self.assertLess(moved.index("follow_rename(view, name)"),
                        moved.index("name_tab(view, name)"))
        # The sentence's one home is NOT_READY (L-1), which say_missing reads;
        # its fact is declined's (unverified-design 5).
        self.assertIn("NOT_READY['missing']",
                      _code(self.VIEWER["say_missing"]))
        self.assertIn("is not there right now",
                      _constant("declined.py", "MISSING_FACT"))
        self.assertIn("V.name_tab(view, path)",
                      _code(self.PDFPANE["PdfPaneListener._undivert"]))
        self.assertIn("self._claim(_stat(self.path), by_save, text_kept)",
                      _code(self.VIEWER["Viewer.stat"]))
        self.assertIn("'pdf_pane_identity'",
                      _code(self.VIEWER["Viewer._claim"]))
        self.assertIn("view.settings().get('pdf_pane_identity')",
                      _code(self.VIEWER["follow_rename"]))
        self.assertIn("savenet.same_file(recorded, st)",
                      _code(self.VIEWER["follow_rename"]))
        handed = [n for n in _tree("viewer.py").body
                  if isinstance(n, ast.Assign)
                  and ast.unparse(n.targets[0]) == "_HANDED"][0]
        self.assertIn("pdf_pane_identity", ast.unparse(handed.value))

    def test_y_on_every_view_and_d12_after_the_own_name(self):
        """Step 9b: Y is put on every view of a keyed buffer by the hooks
        that make or meet a view, by plugin_loaded's sweep before the
        rebuild, and by the refusal a view without it took (A9); it asks the
        buffer, not the view (R28, F16), and only on Windows (F14). D-12
        lives in _save_as_copy alone -- after names_the_pdf called the
        spelling not the PDF -- and before anything else there."""
        callers = {name for table in (self.PDFPANE, self.VIEWER)
                   for name, node in table.items()
                   if "y_everywhere" in _refs(node) and name != "y_everywhere"}
        self.assertEqual(callers, {"prepare_view", "y_sweep",
                                   "PdfPaneListener.on_activated",
                                   "PdfPaneListener.on_clone",
                                   "PdfPaneListener._refuse",
                                   "PdfPaneListener._fail_closed",
                                   "adopt"})
        y = _code(self.VIEWER["y_everywhere"])
        self.assertIn("for other in views", y)
        self.assertIn("other.settings().get('pdf_pane_path')", y)
        self.assertLess(y.index("on_windows()"), y.index("set('atomic_save'"))
        loaded = _code(self.PDFPANE["plugin_loaded"])
        self.assertLess(loaded.index("V.y_sweep()"),
                        loaded.index("rebuild_at_start()"))
        # (C) C-1/C-3: D-12's refusal is gone -- nothing in pdfpane asks
        # same_identity, and the identity answers are C-2's, at the post,
        # and C-7's at the unload, for the wording only -- and Option S's
        # carry (batch 3 review S-1), for the wording only too.
        same = {name for name, node in self.PDFPANE.items()
                if "same_identity" in _refs(node)}
        self.assertEqual(same, set())
        asked = {name for name, node in self.PDFPANE.items()
                 if "identity_answer" in _refs(node)}
        self.assertEqual(asked, {"PdfPaneListener._finish_save_as",
                                 "_rest_save_as",
                                 "PdfPaneListener._another_file"})

    def test_ix_only_when_every_view_writes_in_place(self):
        """IX's precondition (step 9a; R5, P14's refuted arm): no hold is
        taken, in _refuse or in G4's _fail_closed, unless every view of the
        buffer reads atomic_save false; otherwise the T-child."""
        refuse = _code(self.PDFPANE["PdfPaneListener._refuse"])
        self.assertLess(refuse.index("V.writes_in_place(view)"),
                        refuse.index("savenet.hold(path)"))
        self.assertIn("savenet.hold(path) if in_place else None", refuse)
        closed = _code(self.PDFPANE["PdfPaneListener._fail_closed"])
        self.assertLess(closed.index("V.writes_in_place(view)"),
                        closed.index("savenet.hold(pdf)"))
        test = _code(self.VIEWER["writes_in_place"])
        self.assertIn("buffer_views(view)", test)
        self.assertIn("get('atomic_save') is False", test)

    def test_no_write_open_on_the_pdf_outside_w1(self):
        """C-8: with the belt gone, nothing in core/ opens a file for
        writing but these, none of them the PDF: the export's PNG, print's
        and the renderer's own temp files and scripts, the colour scheme, the cache store places.json and
        own-saves.json are written through (_cache_write, find-all 0.7),
        and savenet's two opens for update (why_unwritable's probe, W1's
        hold_for_append), and renderer's read_back into PdfPane's own TEMP
        file (repaired-saveas WS-4 step 4). A new one fails here."""
        found = set()
        for name in _core_files():
            def walk(node, stack, name=name):
                for child in ast.iter_child_nodes(node):
                    if isinstance(child, (ast.FunctionDef, ast.ClassDef)):
                        walk(child, stack + [child.name])
                        continue
                    if isinstance(child, ast.Call) and ast.unparse(
                            child.func) in ("open", "opener", "os.fdopen") \
                            and len(child.args) > 1 and isinstance(
                                child.args[1], ast.Constant) and any(
                                c in child.args[1].value for c in "wa+"):
                        found.add((name, ".".join(stack)))
                    walk(child, stack)
            walk(_tree(name), [])
        self.assertEqual(found, {
            ("pdfpane.py", "PdfPaneExportPngCommand._export.work"),
            ("printing.py", "Job._run"), ("printing.py", "Job._mark"),
            ("printing.py", "Job._copy"), ("printing.py", "Job._state"),
            ("renderer.py", "MuPdfBackend._run_js"),
            ("renderer.py", "MuPdfBackend._run_w1"),
            ("renderer.py", "read_back"),
            ("savenet.py", "why_unwritable"), ("savenet.py", "hold_for_append"),
            ("savenet.py", "hold_for_append.wrap"),
            ("viewer.py", "_scheme_file"),
            ("viewer.py", "_cache_write")})

    def test_the_extra_reads_happen_only_on_failure(self):
        """His condition (F-D/F-E, 2026-10-31): reading what the target and
        the PDF hold (savenet.holds_now) happens only where a Save As failed
        or was left -- _what_it_holds, from _copy_not_over and from the
        finish's not-landed branch, before the copy-over -- never on a
        normal save; the pre's size comes from PdfPane's own copy."""
        callers = {name for name, node in self.PDFPANE.items()
                   if "holds_now" in _refs(node)}
        self.assertEqual(callers, {"PdfPaneListener._what_it_holds"})
        asking = {name for name, node in self.PDFPANE.items()
                  if "_what_it_holds" in _refs(node)
                  and not name.endswith("._what_it_holds")}
        self.assertEqual(asking, {"PdfPaneListener._copy_not_over",
                                  "PdfPaneListener._finish_save_as"})
        # By the tree, not by the first index (R-1): exactly these calls,
        # each inside a failure branch -- the finish's unreadable target
        # (its `except OSError`), `if not landed:` and WS-7's race (a whole
        # copy whose target answers "same" at the post: never copied over,
        # repaired-saveas), and _copy_not_over's.
        for name, branches, count in (
                ("PdfPaneListener._finish_save_as",
                 ("not landed", "except OSError as e:",
                  "whole and answer == 'same'"), 3),
                ("PdfPaneListener._copy_not_over",
                 ("answer != 'different' and os.path.exists(target)",), 1)):
            func = self.PDFPANE[name]
            parents = {child: node for node in ast.walk(func)
                       for child in ast.iter_child_nodes(node)}
            calls = [node for node in ast.walk(func)
                     if isinstance(node, ast.Call)
                     and ast.unparse(node.func) == "self._what_it_holds"]
            self.assertEqual(len(calls), count, name)
            for node in calls:
                inside = False
                while node is not func:
                    node = parents[node]
                    if isinstance(node, ast.If) \
                            and ast.unparse(node.test) in branches:
                        inside = True
                    if isinstance(node, ast.ExceptHandler) and \
                            ast.unparse(node).startswith(
                                "except OSError as e:") and \
                            "except OSError as e:" in branches:
                        inside = True
                self.assertTrue(inside, "%s: _what_it_holds outside %r"
                                % (name, branches))
        write_copy = _code(self.VIEWER["Viewer.write_copy"])
        self.assertIn("sizes.append(os.path.getsize(into))", write_copy)
        for name in ("Viewer.flush_pending", "Viewer.write_copy"):
            self.assertNotIn("holds_now", _code(self.VIEWER[name]), name)

    def test_each_retarget_of_the_pre_is_checked_and_no_belt(self):
        """C-8 (the belt out): the divert's retarget checked by
        names_a_decoy right after it and before the flush, refused on a
        mismatch; every refusal's retarget confirmed (_confirm_refusal: one
        re-refusal, then a line); no snapshot in a plain save."""
        pre = _code(self.PDFPANE["PdfPaneListener._pre_save"])
        self.assertLess(pre.index("self._divert(view, path, gap)"),
                        pre.index("savenet.names_a_decoy(view.file_name() or '')"))
        self.assertLess(pre.index("savenet.names_a_decoy(view.file_name() or '')"),
                        pre.index("viewer.flush_pending()"))
        refuse = _code(self.PDFPANE["PdfPaneListener._refuse"])
        self.assertLess(refuse.index("view.retarget(target)"),
                        refuse.index("self._confirm_refusal(view, gap, path, "
                                     "target)"))
        closed = _code(self.PDFPANE["PdfPaneListener._fail_closed"])
        self.assertEqual(closed.count("self._confirm_refusal("), 2)
        took = _code(self.PDFPANE["PdfPaneListener._took"])
        self.assertIn("savenet.names_the_refusal(name)", took)
        self.assertIn("savenet.names_the_pdf(name, target) != 'not'", took)
        confirm = _code(self.PDFPANE["PdfPaneListener._confirm_refusal"])
        self.assertEqual(confirm.count("view.retarget("), 1)
        for name in ("PdfPaneListener._pre_save", "PdfPaneListener._refuse",
                     "PdfPaneListener._fail_closed", "PdfPaneListener._finish"):
            code = _code(self.PDFPANE[name])
            self.assertNotIn("_snapshot", code, name)
            self.assertNotIn("_rescue", code, name)
            self.assertNotIn("put_back", code, name)

    def test_on_pre_close_touches_no_open_save(self):
        """14.23.17.11: v3.12's jobs and C-30's, nothing else."""
        refs = _refs(self.PDFPANE["PdfPaneListener.on_pre_close"])
        for name in ("SAVES", "release", "_finish", "_undivert",
                     "_unlink_decoy", "_discard_copy", "retarget"):
            self.assertNotIn(name, refs)
        self.assertIn("read_back_closed", refs)

    def test_the_hand_over_finishes_inside_on_pre_close(self):
        """15f (A41): finish_hand_over is called in on_pre_close, guarded,
        never nested under the Viewer's test (F5); hand_over schedules
        nothing and skips a closed view (F1), which on_close records."""
        pre = self.PDFPANE["PdfPaneListener.on_pre_close"]
        calls = [n for n in ast.walk(pre) if isinstance(n, ast.Call)
                 and ast.unparse(n.func) == "V.finish_hand_over"]
        self.assertEqual(len(calls), 1)
        parents = {child: node for node in ast.walk(pre)
                   for child in ast.iter_child_nodes(node)}
        node, chain = calls[0], []
        while node in parents:
            node = parents[node]
            chain.append(node)
        self.assertTrue(any(isinstance(n, ast.Try) for n in chain))
        self.assertFalse(any(isinstance(n, ast.If)
                             and ast.unparse(n.test) == "viewer"
                             for n in chain))
        hand = _code(self.VIEWER["hand_over"])
        self.assertNotIn("set_timeout", hand)
        self.assertIn("not in CLOSED", hand)
        self.assertIn("V.CLOSED.add(view.id())",
                      _code(self.PDFPANE["PdfPaneListener.on_close"]))
        self.assertNotIn("_finish_hand_over", _read("viewer.py"))

    def test_winapi_is_imported_only_inside_the_hold(self):
        """The purity rule's twin: _winapi exists only on Windows, so a
        top-level import would break the headless suite (A22)."""
        importing = set()

        def walk(node, module, inside):
            for sub in ast.iter_child_nodes(node):
                if isinstance(sub, (ast.FunctionDef, ast.ClassDef)):
                    walk(sub, module, sub.name)
                    continue
                if (isinstance(sub, ast.Import) and any(
                        a.name == "_winapi" for a in sub.names)) or (
                        isinstance(sub, ast.ImportFrom)
                        and sub.module == "_winapi"):
                    importing.add((module, inside))
                walk(sub, module, inside)
        for module in _package_modules():
            walk(_tree(module), module, "<module>")
        self.assertEqual(importing, {("savenet.py", "hold"),
                                     ("savenet.py", "holds"),
                                     ("savenet.py", "release"),
                                     ("savenet.py", "hold_for_append"),
                                     # D-1 (batch 3 (d)): its probe asks
                                     # Windows as holds does.
                                     ("savenet.py", "why_unwritable")})


def _sync_refs(node):
    """Every name and attribute a node refers to on its own thread: not
    inside the callback a set_timeout hands to the UI thread."""
    out = set()

    def walk(sub):
        if isinstance(sub, ast.Call) and ast.unparse(sub.func).endswith(
                ("set_timeout", "set_timeout_async")):
            return
        if isinstance(sub, ast.Name):
            out.add(sub.id)
        elif isinstance(sub, ast.Attribute):
            out.add(sub.attr)
        for child in ast.iter_child_nodes(sub):
            walk(child)
    walk(node)
    return out


class TestTheKeptTab(unittest.TestCase):
    """The save net's kept tab (docs/PLAN.md, "The save net, stage 1", the
    kept tab; design v3.7.1 row 56): the wiring that keeps a keyed tab
    holding unwritten marks open, dirty and reopenable."""

    PDFPANE = _defs(_tree("pdfpane.py"))
    VIEWER = _defs(_tree("viewer.py"))

    # The closes that act on a view PdfPane never keyed, and why.
    UNKEYED_CLOSERS = {
        "_close_binary":
            "the view of a .pdf whose tab is elsewhere (N6): open_natively "
            "runs only on an unkeyed one, and adoptable is its guard",
        "drop_preview_clones":
            "Sublime's own preview of a buffer another view keeps: unkeyed, "
            "semi-transient, and clean, by its test",
        "reopen_now": "R-REOPEN's step 3: the tab's other views, unkeyed "
                      "(reopen_views), after its buffer is made scratch; "
                      "the tab itself closes as tab.close(closed), its "
                      "marks carried (carry_of) onto the tab it opens",
        "take_over": "a view of a .pdf it opens again as PdfPane's tab: "
                     "unkeyed and loading (no edit can be in it) or "
                     "adoptable, scratch first; keyed only from "
                     "loaded_keyed, clean, alone, holding the PDF's bytes, "
                     "its keys carried",
    }

    #: The removal pass (boot.py, the removal design 2.1(a)): its core has
    #: stopped, so no may_close can be asked; it closes a buffer only while
    #: every view of it left reads clean, re-checked before each close.
    CLEAN_CLOSERS = {
        "_close_clean": "the removal's clean buffers, unkeyed views first",
    }

    def everything(self):
        """{qualified: (module, def)} over the package."""
        found = {}
        for module in _package_modules():
            for name, node in _defs(_tree(module)).items():
                found[name] = (module, node)
        return found

    def callers(self, name):
        """The defs of pdfpane.py and viewer.py that refer to `name`."""
        return {qualified for table in (self.PDFPANE, self.VIEWER)
                for qualified, node in table.items()
                if name in _refs(node) and qualified.rsplit(".", 1)[-1]
                != name}

    def test_every_close_is_behind_may_close_or_on_an_unkeyed_view(self):
        """K2: PdfPane closes a tab only when it holds no unwritten mark."""
        closing = set()
        for name, (module, node) in self.everything().items():
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call) \
                        and isinstance(sub.func, ast.Attribute) \
                        and sub.func.attr == "close" \
                        and ast.unparse(sub.func.value).endswith("view"):
                    closing.add(name)
        # With arguments too (G-2): to_sublime's close(closed), asking
        # may_close itself, so no later caller goes round K2.
        self.assertIn("_open_failed", closing)
        self.assertIn("to_sublime", closing)
        self.assertIn("may_close", _refs(self.everything()["to_sublime"][1]))
        # pwfocus (his QF1): a cancel at a password prompt never closes.
        self.assertNotIn("_cancelled", closing)
        self.assertNotIn("say_missing", closing)
        self.assertNotIn("say_locked", closing)
        self.assertNotIn("kept_cancelled", self.everything())
        for name in sorted(closing):
            if name in self.UNKEYED_CLOSERS:
                continue
            if name in self.CLEAN_CLOSERS:
                # No Viewer to ask: a dirty re-check of every view left,
                # before each close (K0 makes any unwritten mark dirty).
                self.assertIn("_dirty", _refs(self.everything()[name][1]))
                continue
            self.assertIn("may_close", _refs(self.everything()[name][1]),
                          "%s closes a view without asking may_close" % name)
        self.assertEqual(set(self.CLEAN_CLOSERS) - closing, set(),
                         "an exemption for a close that is not there")
        self.assertEqual(set(self.UNKEYED_CLOSERS) - closing, set(),
                         "an exemption for a close that is not there")

    def test_no_save_line_write_from_the_poll(self):
        """K3a: poll() and update_status() write no save line, on their own
        thread or below it; only UI-thread work they hand on may."""
        writers = {"set_save_status", "refresh_save_status",
                   "clear_save_status", "SAVE_STATUS", "_save_pending",
                   "_refresh_save_status"}
        defs = {}
        for qualified, node in self.VIEWER.items():
            defs.setdefault(qualified.rsplit(".", 1)[-1], []).append(node)
        for start in ("Viewer.poll", "Viewer.update_status"):
            seen, queue = {start}, list(_sync_refs(self.VIEWER[start]))
            while queue:
                name = queue.pop()
                # Viewer.start is never called on the poll's thread: the
                # name reaches it only as a local (_page_lines' `start`) and
                # as Thread.start, and its carried build (SUB+ C-5') is the
                # UI thread's.
                if name in seen or name not in defs or name == "start":
                    continue
                seen.add(name)
                for node in defs[name]:
                    queue.extend(_sync_refs(node) - seen)
                self.assertNotIn(name, writers, "%s reaches %s" % (start,
                                                                  name))
            self.assertFalse(_sync_refs(self.VIEWER[start]) & writers, start)
        self.assertNotIn("Viewer._refresh_save_status", self.VIEWER)

    def test_rebuild_views_forgets_an_old_line_keeps_dirty_then_attaches(self):
        """K3d (C13 = B), K0, then the attach -- in that order: the body
        rebuild_views runs for each view, _rebuild_one (D-4''')."""
        self.assertIn("_rebuild_one(view)",
                      _code(self.VIEWER["rebuild_views"]))
        code = _code(self.VIEWER["_rebuild_one"])
        for needle in ("get_status(SAVE_STATUS)", "clear_save_status(",
                       "keep_dirty(", "_attach_rebuilt("):
            self.assertIn(needle, code)
        self.assertLess(code.index("get_status(SAVE_STATUS)"),
                        code.index("keep_dirty("))
        self.assertLess(code.index("keep_dirty("),
                        code.index("_attach_rebuilt("))
        # The attach itself, R-START 2.4's one place for a rebuilt tab.
        self.assertIn("attach(view, on_error=_open_failed, restored=True)",
                      _code(self.VIEWER["_attach_rebuilt"]))

    def test_k0_is_called_where_an_event_fires_on_a_kept_tab(self):
        """C17: on_post_save and a synchronous on_load reach K0, and
        _kept and rebuild_views call it (its body, _rebuild_one, D-4''');
        nothing else does -- no on_reload, on_revert or on_modified (none
        fires on a kept tab)."""
        self.assertEqual(self.callers("keep_dirty"), {
            # R-REOPEN's open (the tool map's K1): keyed, the marks, dirty
            # from the first instant of the new tab.
            "_open_kept",
            "PdfPaneListener._finish", "loaded_keyed", "_kept",
            "_rebuild_one", "read_back_done",     # v3.13: the read's end
            "PdfPaneListener._stuck_post",        # SUB+: K0 at a stuck post
            "rebuild_views"})                     # and on a tab C-9 skips
        self.assertEqual(self.callers("loaded_keyed"),
                         {"PdfPaneListener.on_load"})
        post = _code(self.PDFPANE["PdfPaneListener._finish"])
        self.assertLess(post.index("keep_dirty("), post.index("_undivert("))

    def test_keep_dirty_lifts_and_restores_read_only(self):
        """A PdfPane buffer is read-only (rig F-RO), and an edit on one is
        refused: K0's edit is made with it lifted, and put back after."""
        node = self.VIEWER["keep_dirty"]
        tries = [sub for sub in ast.walk(node) if isinstance(sub, ast.Try)]
        self.assertEqual(len(tries), 1)
        body = "\n".join(ast.unparse(x) for x in tries[0].body)
        final = "\n".join(ast.unparse(x) for x in tries[0].finalbody)
        self.assertIn("pdf_pane_replace", body)
        self.assertIn("set_read_only(was)", final)
        code = _code(node)
        self.assertLess(code.index("was = view.is_read_only()"),
                        code.index("view.set_read_only(False)"))
        self.assertLess(code.index("view.set_read_only(False)"),
                        code.index("pdf_pane_replace"))
        self.assertLess(code.index("if view.is_dirty():"),
                        code.index("pdf_pane_replace"))

    def test_tried_is_filled_at_attachs_entry_and_in_open_pdf(self):
        """E-2: every attempt counts, an early return's included."""
        body = self.VIEWER["attach"].body[1:]           # past the docstring
        # and past the makers' heads (G-1'', S-4: TestTheRetiredGeneration)
        while ast.unparse(body[0]).startswith(("if sublime.retired:",
                                               "if stuck(view):")):
            body = body[1:]
        self.assertEqual(ast.unparse(body[0]),
                         "path = view.settings().get('pdf_pane_path')")
        self.assertTrue(isinstance(body[1], ast.If)
                        and ast.unparse(body[1].body[0]) == "return None")
        self.assertEqual(ast.unparse(body[2]), "_tried.add(view.id())")
        self.assertIn("_tried.add(view.id())",
                      _code(self.VIEWER["_open_pdf"]))

    # -- save net v3.10/v3.11: Sublime's own decision (row 128)

    def test_the_judge_runs_at_plugin_loaded_and_at_on_load_only(self):
        """Every other first touch comes after one of the two."""
        self.assertEqual(self.callers("judge_restored"),
                         {"judge_all", "loaded_keyed"})
        self.assertEqual(self.callers("judge_all"), {"plugin_loaded"})

    def test_plugin_loaded_judges_before_discovery(self):
        body = _code(self.PDFPANE["plugin_loaded"])
        self.assertLess(body.index("V.judge_all()"),
                        body.index("rebuild_at_start()"))

    def test_loaded_keyed_judges_before_k0(self):
        body = _code(self.VIEWER["loaded_keyed"])
        self.assertLess(body.index("judge_restored(view)"),
                        body.index("keep_dirty(view)"))

    def test_a_tab_pdfpane_opens_is_seen(self):
        self.assertIn("seen", _refs(self.VIEWER["prepare_view"]))

    def test_k0_reaches_loaded_tabs_where_sublime_calls_a_buffer_saved(self):
        self.assertTrue({"Viewer.show_dot",
                         "PdfPaneListener._finish",
                         "PdfPaneListener._copy_not_over",
                         "PdfPaneListener._save_as_left",
                         "PdfPaneListener._booking_failed"}
                        <= self.callers("keep_marked_dirty"))

    def test_a_loading_tab_is_left_to_its_on_load(self):
        self.assertIn("is_loading", _refs(self.VIEWER["judge_restored"]))
        self.assertIn("is_loading", _refs(self.VIEWER["rebuild_views"]))

    # -- save net v3.12: the buffer's file state is the PDF's (box-diag)

    def test_sublime_reads_the_pdf_back_at_birth_and_after_a_completed_save(self):
        self.assertTrue({"_open_pdf", "PdfPaneListener._undivert",
                         "PdfPaneListener._finish_save_as"}
                        <= self.callers("read_back"))
        undivert = _code(self.PDFPANE["PdfPaneListener._undivert"])
        self.assertLess(undivert.index("if kind == 'refused'"),
                        undivert.index("V.read_back(view)"))

    def test_k0_waits_for_a_read_back(self):
        body = _code(self.VIEWER["keep_marked_dirty"])
        self.assertLess(body.index("reading_back(view)"),
                        body.index("view.set_scratch(False)"))

    # -- save net v3.13: a read ends at its bytes; the Save As copy first

    def test_the_read_back_ends_where_write_buffer_takes_its_bytes_out(self):
        """VI: no later read raises an event (a read-only buffer's later
        reads raise none, diag312); write_buffer asks before it writes, and
        ends it; the birth read also ends at its own on_load (v3.14). VI':
        the question is what PdfPane last wrote, not the layout now."""
        self.assertEqual(self.callers("read_back_done"),
                         {"Viewer.write_buffer", "PdfPaneListener.on_load"})
        self.assertIn("buffer_was_written", _refs(self.VIEWER["read_landed"]))
        self.assertNotIn("buffer_is_ours", _refs(self.VIEWER["read_landed"]))
        self.assertIn("self._shared.wrote = n",
                      _code(self.VIEWER["Viewer.write_buffer"]))
        body = _code(self.VIEWER["Viewer.write_buffer"])
        self.assertLess(body.index("read_landed(self.view)"),
                        body.index("pdf_pane_replace"))
        self.assertLess(body.index("pdf_pane_replace"),
                        body.index("read_back_done(self.view)"))

    def test_on_load_repairs_a_read_back_at_once(self):
        body = _code(self.PDFPANE["PdfPaneListener.on_load"])
        self.assertLess(body.index("V.read_back_in_flight(view)"),
                        body.index("viewer.ensure_buffer()"))
        self.assertLess(body.index("viewer.ensure_buffer()"),
                        body.index("V.read_back_done(view)"))
        self.assertLess(body.index("V.read_back_done(view)"),
                        body.index("V.loaded_keyed(view, take=take_over)"))

    def test_a_read_back_needs_a_viewer(self):
        for name in ("read_back", "read_back_in_flight"):
            self.assertIn("for_view", _refs(self.VIEWER[name]), name)
        body = _code(self.VIEWER["_open_pdf"])
        self.assertLess(body.index("VIEWERS[view.id()] = viewer"),
                        body.index("read_back(view)"))

    def test_the_save_as_copy_is_written_before_sublime_writes(self):
        """VIII: write_copy in on_pre_save, before the Save As is
        registered; on_post_save adopts only the finished copy."""
        body = _code(self.PDFPANE["PdfPaneListener._save_as_copy"])
        self.assertLess(body.index(".write_copy(made, sizes, whole=whole,"),
                        body.index("gap.save_as ="))
        finish = _code(self.PDFPANE["PdfPaneListener._finish_save_as"])
        self.assertEqual(finish.count("flush_pending("), 1)
        self.assertIn("flush_pending(into=target, made=made)", finish)

    def test_no_mark_command_runs_mid_read(self):
        for name in ("PdfPaneHighlightHereCommand", "PdfPaneRemoveHereCommand",
                     "PdfPaneUndoMarkCommand", "PdfPaneRedoMarkCommand",
                     "PdfPaneDropPendingCommand", "PdfPaneNoteHereCommand"):
            body = self.PDFPANE[name + ".run"].body
            first = [n for n in body if not (isinstance(n, ast.Expr)
                     and isinstance(getattr(n, "value", None), ast.Constant))][0]
            # In a clone the hold is the tab's (design 2.6a: Discard too).
            self.assertIn("V.reading_back(self.tab())", ast.unparse(first),
                          name)

    def test_the_tasks_after_a_command_ask_the_hold_too(self):
        """14.23.4 (step 10): the note's commit, found in its own task,
        re-finds its Viewer (C8) and asks the hold and the layout before it
        changes the list; each refusal gives the typed text back at the
        next tick (part B). _highlight_done asks the hold first."""
        run = self.PDFPANE["PdfPaneNoteHereCommand.run"]
        done = [n for n in ast.walk(run) if isinstance(n, ast.FunctionDef)
                and n.name == "done"][0]
        code = _code(done)
        for asked in ("self._keyed_now(buffer, full)",
                      "V.reading_back(keyed)",
                      "V.marks_unknown(keyed, now)"):
            for change in ("now.note_at(", "now.note_annotation("):
                self.assertLess(code.index(asked), code.index(change),
                                (asked, change))
        self.assertNotIn("viewer.", code)
        # And why the marks are not known (unverified-design 3: no Viewer,
        # no layout, a read coming or failed -- rows 12081, 12083): asked
        # before resolve could call a note in the file gone.
        for asked in ("V.reading_back(keyed)", "now.layout is None",
                      "V.marks_unknown(keyed, now)"):
            self.assertLess(code.index(asked),
                            code.index("now.resolve(panel.key)"))
        self.assertEqual(code.count("ask(window, typed)")
                         + code.count("ask(keyed.window() or window, typed)"),
                         3)              # held, not laid out, own
        # The same three: another program's change reopens nothing.
        self.assertEqual(code.count("sublime.set_timeout("), 3)
        # The same note is the same mark (kind, place, colour), and it is
        # unchanged when its text, author and date are the base's -- never
        # same_record, which put another mark under his number as "gone".
        self.assertIn("V.same_mark(base, mark)", code)
        self.assertIn("V.unchanged(base, mark, panel.contents)", code)
        self.assertNotIn("same_record", code)
        self.assertLess(code.index("V.same_mark(base, mark)"),
                        code.index("that note was removed or hidden"))
        # The offer only after PdfPane's own unconfirmed write, and only
        # for a change that write could have made.
        self.assertIn("panel.own_unconfirmed is not None", code)
        # ... and holds the text the panel has or the text that write
        # sent (the build review's F1, row 1587).
        self.assertIn("V.own_write_could_explain(base, mark, panel.contents, "
                      "panel.own_sent)", code)
        highlight = self.VIEWER["Viewer._highlight_done"].body
        self.assertIn("reading_back(self.view)", ast.unparse(highlight[0]))

    def test_retry_is_asked_only_from_on_activated_async(self):
        """K7: the file test runs off the UI thread, at an activation, and
        a synchronous on_activated reads no file."""
        self.assertEqual(self.callers("retry_on_activation"),
                         {"PdfPaneListener.on_activated_async"})
        self.assertEqual(self.callers("retry_wanted"),
                         {"retry_on_activation"})
        sync = _refs(self.PDFPANE["PdfPaneListener.on_activated"])
        self.assertFalse(sync & {"retry_on_activation", "retry_wanted",
                                 "file_state", "complete_on_disk", "open",
                                 "stat", "getsize", "isfile", "exists",
                                 "looks_encrypted", "reopen"}, sync)

    def test_reload_is_enabled_on_a_kept_tab(self):
        """K1: Reload holds for a Viewer, or a keyed tab with none, and
        reopens that one."""
        self.assertIn("PdfPaneReloadCommand.is_enabled", self.PDFPANE)
        enabled = _code(self.PDFPANE["PdfPaneReloadCommand.is_enabled"])
        self.assertIn("pdf_pane_path", enabled)
        self.assertIn("V.reopen(",
                      _code(self.PDFPANE["PdfPaneReloadCommand.run"]))
        self.assertIn("on_error=_kept", _code(self.VIEWER["reopen"]))

    def test_the_password_is_asked_in_place(self):
        """K2 (S3 = B, C18, E-9): prompt_password attaches the tab it is
        given and reopens nothing; `view` has no default."""
        node = self.PDFPANE["prompt_password"]
        self.assertNotIn("open_at", _refs(node))
        # pwfocus C3: it decides through _front, and the verdict attaches.
        self.assertIn("_front", _refs(node))
        self.assertIn("V.attach(view, password, unlockable=False, "
                      "on_error=V._kept)", _code(self.PDFPANE["_result"]))
        names = [a.arg for a in node.args.args]
        self.assertEqual(names[:3], ["window", "path", "view"])
        self.assertEqual(len(node.args.defaults), len(names) - 3)
        for name in ("open_at", "open_pdf", "_open_pdf"):
            table = self.PDFPANE if name == "open_at" else self.VIEWER
            self.assertNotIn("unlockable",
                             [a.arg for a in table[name].args.args], name)



# --------------------------------------------------------------------- SUB+
# boot.py and core/: one entry module, generations swapped whole
# (docs/PLAN.md; the design is SUB+, rerun/subplus.md section 18).

def _core_files():
    return sorted(name for name in os.listdir(CORE) if name.endswith(".py"))


def _functions(tree):
    return [n for n in ast.walk(tree)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]


class TestOneEntryModule(unittest.TestCase):
    """boot.py is the package's only plugin module: Sublime's loader imports
    and re-runs only top-level .py files, and never a file in core/ (rig
    M1, 2026-10-18). core/__init__ imports every core module, so the
    classes boot.py exports are all of them."""

    def test_boot_is_the_only_top_level_module(self):
        self.assertEqual(sorted(n for n in os.listdir(ROOT)
                                if n.endswith(".py")), ["boot.py"])

    def imports(self, name):
        out = set()
        for node in ast.walk(_tree(name)):
            if isinstance(node, ast.ImportFrom) and node.level == 1:
                if node.module:
                    out.add(node.module.split(".")[0] + ".py")
                else:
                    out.update(a.name + ".py" for a in node.names)
        return out

    def test_every_core_module_is_imported(self):
        """plugins() scans the modules a generation imported, so a module
        nothing imports would hold commands that are never registered
        (attack scope S-3)."""
        seen, todo = set(), ["__init__.py"]
        while todo:
            name = todo.pop()
            if name in seen or not os.path.exists(src(name)):
                continue
            seen.add(name)
            todo.extend(self.imports(name))
        self.assertEqual(sorted(set(_core_files()) - seen), [])
        self.assertIn("host.py", seen)

    def test_no_core_listener_needs_the_loaders_on_init(self):
        """load_module synthesizes on_init / on_new_buffer only for listeners
        whose module is the one loaded (plugin_module_for_obj): boot, never
        core. A listener in core/ that wanted them would never get them.
        Two exceptions, by design: the take-over's on_new_buffer (its design
        2.1 (1), R2) wants only the live event and Sublime start's replay
        (on_init(None)); a reload's replay never reaches it, and it needs
        none (a read in flight is taken at its on_load). And R-START's
        on_init (the coldstart design 2.1) wants only Sublime start's
        on_init(None), never a later load's: what a reload would hand it is
        refused by _at_start anyway."""
        for name in _core_files():
            for node in _functions(_tree(name)):
                if (name, node.name) in (("pdfpane.py", "on_new_buffer"),
                                         ("pdfpane.py", "on_init")):
                    continue
                self.assertNotIn(node.name, ("on_init", "on_new_buffer",
                                             "on_new_buffer_async"),
                                 "%s defines %s" % (name, node.name))
        defined = [node.name for node in _functions(_tree("pdfpane.py"))
                   if node.name in ("on_new_buffer", "on_init")]
        self.assertEqual(sorted(defined), ["on_init", "on_new_buffer"])


def _package_classes():
    """{class name: [its bases as written]} for every class the package
    defines, boot.py's and core/'s; a name defined twice has both lists."""
    found = {}
    for module in _package_modules():
        for node in ast.walk(_tree(module)):
            if isinstance(node, ast.ClassDef):
                found.setdefault(node.name, []).extend(node.bases)
    return found


def _ancestors(name, classes):
    """Every base `name` reaches: the package's classes by name, anything
    else (sublime_plugin's) as written."""
    reached, pending = set(), [name]
    while pending:
        for base in classes.get(pending.pop(), ()):
            text = ast.unparse(base)
            if isinstance(base, ast.Attribute) and base.attr in classes \
                    and not text.startswith("sublime_plugin."):
                text = base.attr
            if text not in reached:
                reached.add(text)
                if text in classes:
                    pending.append(text)
    return reached


class TestPdfPaneBaseIsNoCommand(unittest.TestCase):
    """PdfPaneBase is a mixin with no run(). Sublime's loader
    (sublime_plugin.load_module) registers every public subclass of a
    command base, whatever its name, and core.plugins() exports by the same
    rule: as a TextCommand it was a command "pdf_pane_base" that ran
    nothing, and Package Control's reviewer flagged it. Each command that
    uses it is (PdfPaneBase, sublime_plugin.TextCommand), the mixin first so
    its is_enabled / is_visible override TextCommand's."""

    def setUp(self):
        self.classes = _package_classes()

    def plugin_bases(self):
        """The base names core.plugins() exports subclasses of (_BASES)."""
        for node in _tree("__init__.py").body:
            if isinstance(node, ast.Assign) and any(
                    isinstance(t, ast.Name) and t.id == "_BASES"
                    for t in node.targets):
                return [n.value for n in ast.walk(node)
                        if isinstance(n, ast.Constant)
                        and isinstance(n.value, str)]
        self.fail("core/__init__.py has no _BASES")

    def test_the_mixin_is_no_command(self):
        bases = self.plugin_bases()
        self.assertIn("TextCommand", bases)
        self.assertIn("PdfPaneBase", self.classes)
        reached = _ancestors("PdfPaneBase", self.classes)
        for name in bases:
            for spelled in (name, "sublime_plugin." + name):
                self.assertNotIn(spelled, reached, "PdfPaneBase is a %s, "
                                 "so Sublime registers it as a command with "
                                 "no run()" % spelled)

    def test_every_command_using_it_is_a_text_command(self):
        heirs = sorted(name for name in self.classes
                       if "PdfPaneBase" in _ancestors(name, self.classes))
        self.assertIn("PdfPaneZoomCommand", heirs)
        for name in heirs:
            self.assertIn("sublime_plugin.TextCommand",
                          _ancestors(name, self.classes),
                          "%s uses PdfPaneBase but is no TextCommand, so "
                          "Sublime never registers it" % name)

    def test_the_mixin_comes_before_text_command(self):
        """Else TextCommand's is_enabled / is_visible would answer first."""
        direct = 0
        for name, bases in self.classes.items():
            texts = [ast.unparse(base) for base in bases]
            if "PdfPaneBase" not in texts:
                continue
            direct += 1
            mixin = texts.index("PdfPaneBase")
            for index, text in enumerate(texts):
                if index == mixin:
                    continue
                if text == "sublime_plugin.TextCommand" or (
                        text in self.classes and "sublime_plugin.TextCommand"
                        in _ancestors(text, self.classes)):
                    self.assertLess(mixin, index, "%s lists %s before "
                                    "PdfPaneBase" % (name, text))
        self.assertGreater(direct, 0)


class TestGenerationsStayApart(unittest.TestCase):
    """No core code may find a sibling through sys.modules: not by a lookup
    at call time, and not by a call-time relative import, which resolves
    its package there (judge J-1, J-8). A generation is imported and
    retired whole; a later one, or none, may stand in sys.modules."""

    #: The call-time sys.modules reads allowed: another package's module,
    #: and plugins(), which boot.py calls only while one generation is
    #: there.
    ALLOWED = {("printing.py", "Default.html_print"),
               ("__init__.py", "sys.modules.items()")}

    def test_no_call_time_relative_import(self):
        for name in _core_files():
            for fn in _functions(_tree(name)):
                for node in ast.walk(fn):
                    self.assertFalse(
                        isinstance(node, ast.ImportFrom) and node.level,
                        "%s: %s imports at call time (line %d)"
                        % (name, fn.name, getattr(node, "lineno", 0)))

    def test_no_call_time_sys_modules_lookup(self):
        for name in _core_files():
            lines = _read(name).splitlines()
            for fn in _functions(_tree(name)):
                for node in ast.walk(fn):
                    if not (isinstance(node, ast.Attribute)
                            and node.attr == "modules"
                            and isinstance(node.value, ast.Name)
                            and node.value.id == "sys"):
                        continue
                    line = lines[node.lineno - 1]
                    self.assertTrue(
                        any(f == name and key in line
                            for (f, key) in self.ALLOWED),
                        "%s: %s reads sys.modules (line %d)"
                        % (name, fn.name, node.lineno))

    def test_the_password_prompt_is_this_generations_own(self):
        """viewer reaches pdfpane's prompt_password through its own package
        object (judge J-1), never through sys.modules."""
        body = _code(_defs(_tree("viewer.py"))["_prompt_password"])
        self.assertIn("_package", body)
        self.assertNotIn("sys.modules", body)
        self.assertIn("_package = sys.modules[__package__]",
                      _read("viewer.py"))

    def test_no_python_side_reload(self):
        """reload_plugin from Python leaves Sublime's commands stale (rig
        M2): nothing in the package calls it."""
        for name in ["boot.py"] + _core_files():
            code = "\n".join(line for line in _read(name).splitlines()
                             if not line.lstrip().startswith("#"))
            self.assertNotIn("reload_plugin(", code, name)

    def test_no_reload_command(self):
        """His decision 2026-10-18: no user-facing reload of the code.
        boot.py defines no command but the .tex row's stand-in, which does
        nothing (openinpdf change 12: it hides the row while core did not
        import), and no command anywhere reloads code (PdfPane: Reload
        re-reads a PDF)."""
        boot = [n for n in ast.walk(_tree("boot.py"))
                if isinstance(n, ast.ClassDef)]
        commands = [n for n in boot if n.name.endswith("Command")]
        self.assertEqual([n.name for n in commands],
                         ["PdfPaneForwardSearchCommand"])
        runs = [item for item in commands[0].body
                if isinstance(item, ast.FunctionDef) and item.name == "run"]
        self.assertEqual(len(runs), 1)
        self.assertEqual([type(n).__name__ for n in runs[0].body], ["Pass"])
        stand_in = _defs(_tree("boot.py"))["_forward_stand_in"]
        self.assertTrue(stand_in.lineno < commands[0].lineno
                        <= stand_in.end_lineno, "defined in the stand-in")
        for name in ["boot.py"] + _core_files():
            for node in ast.walk(_tree(name)):
                if isinstance(node, ast.ClassDef):
                    self.assertNotIn("reload_code", command_name(node.name),
                                     "%s: %s" % (name, node.name))


class TestGatesRaiseByHand(unittest.TestCase):
    """The plugin host runs a rig `py` step with asserts disabled (rig M2'
    pilot, 2026-10-18): a gate written as `assert` never fails there. Every
    probe gate raises by hand."""

    def test_no_assert_in_the_harness(self):
        folder = os.path.join(ROOT, "tools", "harness")
        for name in sorted(os.listdir(folder)):
            if not name.endswith(".py"):
                continue
            with open(os.path.join(folder, name), encoding="utf-8") as fh:
                tree = ast.parse(fh.read(), name)
            found = [n.lineno for n in ast.walk(tree)
                     if isinstance(n, ast.Assert)]
            self.assertEqual(found, [], "%s asserts at %s" % (name, found))


def _panel_fakes_unchecked(name, text):
    """(fakes found, the unchecked ones as "name:line") for one harness
    file: every function or lambda put in place of show_quick_panel -- a
    def named (_)show_quick_panel, an assignment to an attribute or (in a
    class body) a name show_quick_panel, a setattr(..., "show_quick_panel",
    ...) -- that does not call checked_quick_panel. A name that holds the
    panel already in place (`real = X.show_quick_panel`, a getattr) is a
    restore, not a fake."""
    tree = ast.parse(text, name)
    defs = {n.name: n for n in ast.walk(tree)
            if isinstance(n, ast.FunctionDef)}

    def is_panel_read(value):
        return (isinstance(value, ast.Attribute)
                and value.attr == "show_quick_panel") or (
            isinstance(value, ast.Call) and isinstance(value.func, ast.Name)
            and value.func.id == "getattr" and len(value.args) >= 2
            and isinstance(value.args[1], ast.Constant)
            and value.args[1].value == "show_quick_panel")

    kept = set()
    for n in ast.walk(tree):
        if not isinstance(n, ast.Assign):
            continue
        pairs = [(t, n.value) for t in n.targets]
        if isinstance(n.value, ast.Tuple):
            pairs = [pair for t in n.targets if isinstance(t, ast.Tuple)
                     for pair in zip(t.elts, n.value.elts)]
        for target, value in pairs:
            if isinstance(target, ast.Name) and is_panel_read(value):
                kept.add(target.id)

    def is_panel_target(target):
        return (isinstance(target, ast.Attribute)
                and target.attr == "show_quick_panel") or (
            isinstance(target, ast.Name) and target.id == "show_quick_panel")

    fakes = []
    for n in ast.walk(tree):
        value = None
        if isinstance(n, ast.FunctionDef) \
                and n.name.lstrip("_") == "show_quick_panel":
            fakes.append((n.lineno, n))
            continue
        if isinstance(n, ast.Assign) and any(is_panel_target(t)
                                             for t in n.targets):
            value = n.value
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Name) \
                and n.func.id == "setattr" and len(n.args) == 3 \
                and isinstance(n.args[1], ast.Constant) \
                and n.args[1].value == "show_quick_panel":
            value = n.args[2]
        else:
            continue
        if isinstance(value, ast.Name) and value.id in kept \
                or is_panel_read(value):
            continue
        if isinstance(value, ast.Name):
            value = defs.get(value.id)
        fakes.append((n.lineno, value))
    fakes.sort(key=lambda fake: fake[0])
    unchecked = ["%s:%d" % (name, line) for line, fake in fakes
                 if fake is None or not any(
                     isinstance(c, ast.Call)
                     and isinstance(c.func, ast.Attribute)
                     and c.func.attr == "checked_quick_panel"
                     for c in ast.walk(fake))]
    return fakes, unchecked


def _checked_quick_panel():
    """tools/harness/sublime.py's checked_quick_panel and QuickPanelItem,
    run from their own source without importing the harness module (its
    import installs a meta-path finder and the clipboard guard)."""
    path = os.path.join(ROOT, "tools", "harness", "sublime.py")
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read(), path)
    wanted = {"KIND_ID_AMBIGUOUS", "KIND_AMBIGUOUS", "QuickPanelItem",
              "checked_quick_panel"}
    body = [n for n in tree.body
            if isinstance(n, (ast.FunctionDef, ast.ClassDef))
            and n.name in wanted or isinstance(n, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id in wanted
                for t in n.targets)]
    space = {}
    exec(compile(ast.Module(body=body, type_ignores=[]), path, "exec"),
         space)
    return space["checked_quick_panel"], space["QuickPanelItem"]


class TestHarnessPanelsRefuseAsSublime(unittest.TestCase):
    """v32-F1: fakes of show_quick_panel that took any row hid a
    no-renderer panel Sublime refused ('String required') on every OS.
    Every function or lambda the harness puts in place of show_quick_panel
    hands its rows to sublime.checked_quick_panel (tools/harness/sublime.py),
    which refuses what the host refuses."""

    def test_every_fake_panel_checks_its_rows(self):
        folder = os.path.join(ROOT, "tools", "harness")
        unchecked, files = [], set()
        for name in sorted(os.listdir(folder)):
            if not name.endswith(".py") or name == "sublime.py":
                continue
            with open(os.path.join(folder, name), encoding="utf-8") as fh:
                fakes, bad = _panel_fakes_unchecked(name, fh.read())
            unchecked += bad
            if fakes:
                files.add(name)
        self.assertEqual(unchecked, [])
        # The scan sees the fakes it guards (a scan that finds none passes).
        self.assertTrue({"native_probe.py", "tool_trouble_probe.py",
                         "findpdf_probe.py", "outline_probe.py",
                         "jumps_probe.py", "reopen_tool_probe.py"} <= files,
                        sorted(files))

    def test_the_scan_sees_each_kind_of_fake(self):
        """Planted: each way of putting a fake in place, unchecked, is
        found; checked, or a restore, is not."""
        planted = textwrap.dedent('''
            class W:
                show_quick_panel = lambda self, items, *a: None
            class V:
                def show_quick_panel(self, items, *a): pass
            def _show_quick_panel(self, items, *a): pass
            def quiet(window, items, *a): pass
            setattr(W, "show_quick_panel", lambda self, items, *a: None)
            setattr(W, "show_quick_panel", quiet)
            P.show_quick_panel = lambda window, items, *a: None
            P.show_quick_panel = quiet
            ''')
        _fakes, unchecked = _panel_fakes_unchecked("planted.py", planted)
        self.assertEqual(unchecked, ["planted.py:%d" % line
                                     for line in (3, 5, 6, 8, 9, 10, 11)])
        fine = textwrap.dedent('''
            real = P.show_quick_panel
            held = getattr(W, "show_quick_panel")
            class W:
                show_quick_panel = lambda self, items, *a: \\
                    sublime.checked_quick_panel(items, *a)
            def show_quick_panel(self, items, *a):
                sublime.checked_quick_panel(items, *a)
            setattr(W, "show_quick_panel", held)
            setattr(W, "show_quick_panel", getattr(V, "show_quick_panel"))
            P.show_quick_panel = real
            ''')
        fakes, unchecked = _panel_fakes_unchecked("fine.py", fine)
        self.assertEqual((len(fakes), unchecked), (2, []))

    def test_the_check_refuses_as_the_host(self):
        """checked_quick_panel itself: a row the host refuses raises, a row
        it takes comes back (measured on the rig only for annotation None;
        the rest inferred from sublime.py)."""
        check, Item = _checked_quick_panel()
        for label, items in (
                ("annotation None", [Item("t", ["d"], None)]),
                ("details None with an annotation",
                 [Item("t", None, "p. 1")]),
                ("a non-str detail", [Item("t", "d", "a", (0, "", None))])):
            with self.assertRaises(TypeError, msg=label) as caught:
                check(items, None)
            self.assertEqual(str(caught.exception), "String required", label)
        for label, items in (("a generator", (row for row in ["a"])),
                             ("a map", map(str, ["a"])),
                             ("an empty generator", (r for r in []))):
            with self.assertRaises(TypeError, msg=label):
                check(items, None)
        with self.assertRaises(TypeError):
            check([{"a": 1}], None)
        with self.assertRaises(TypeError):
            check(["a"], None, 0, -1, None, 5)
        rows = ["plain", ["trigger", "detail", "more"], ("t", "d"),
                Item("bare"), Item("t", ["d1", "d2"]), Item("t", "d", "p. 3"),
                Item("t", [], "", (6, "\u25b8", "Section"))]
        self.assertIs(check(rows, None, 0, 0, None, "where"), rows)
        self.assertEqual(check([], None), [])


class TestTheRefusalIsAtThePackageRoot(unittest.TestCase):
    """D-6': one REFUSAL, under the package root -- the shapes RC-B
    measured (a zip, a folder two levels short) are the root's, and
    core/pdfpane.py is one folder below it."""

    def test_one_definition_two_folders_up(self):
        found = []
        for name in _core_files():
            for node in ast.walk(_tree(name)):
                if isinstance(node, ast.Assign) and any(
                        isinstance(t, ast.Name) and t.id == "REFUSAL"
                        for t in node.targets):
                    found.append((name, ast.unparse(node.value)))
        self.assertEqual(found, [("pdfpane.py", "savenet.refusal_path("
                                  "os.path.dirname(os.path.dirname("
                                  "os.path.abspath(__file__))))")])


class TestHostIsTheOnlySublime(unittest.TestCase):
    """G-7: core/host.py is how core/ reaches Sublime, so that a stopped
    generation's late callbacks can be made inert in one place."""

    FIVE = ("findpdf.py", "findui.py", "matches.py", "pdfpane.py",
            "printing.py", "status.py", "viewer.py")

    def test_only_host_imports_sublime_in_core(self):
        import run
        for name in _core_files():
            if name != "host.py":
                self.assertEqual(run.sublime_imports(src(name)), [], name)
        self.assertNotEqual(run.sublime_imports(src("boot.py")), [],
                            "boot.py runs with no core: it imports sublime")

    def test_the_five_import_it_as_sublime(self):
        for name in _core_files():
            bound = [a.asname for node in _tree(name).body
                     if isinstance(node, ast.ImportFrom) and node.level == 1
                     and node.module is None
                     for a in node.names if a.name == "host"]
            self.assertEqual(bound, ["sublime"] if name in self.FIVE else [],
                             name)

    def test_no_panel_is_opened_past_it(self):
        for name in _core_files():
            if name == "host.py":
                continue
            code = "\n".join(line for line in _read(name).splitlines()
                             if not line.lstrip().startswith("#"))
            for method in ("show_input_panel", "show_quick_panel"):
                for match in re.finditer(r"([\w.()]*)\." + method + r"\(",
                                         code):
                    self.assertEqual(match.group(1), "sublime",
                                     "%s: %s" % (name, match.group(0)))

    def test_the_pure_modules_import_nothing_of_it(self):
        """The purity check reads ImportFrom.module, which is None for
        `from . import host`: so the names are read here too."""
        import run
        for path in run.PURE_MODULES:
            tree = _tree(os.path.basename(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    self.assertNotEqual(node.module, "host", path)
                    self.assertNotIn("host", [a.name for a in node.names],
                                     path)

    def test_it_binds_late(self):
        """Nothing of sublime is bound in host's own dict but its four
        wrappers: every other name is read from the module at access
        (__getattr__), so a probe's patch of sublime.status_message after
        the import reaches the code (rerun/subplus.md 18.12 F3)."""
        tree = _tree("host.py")
        for node in tree.body:
            self.assertFalse(isinstance(node, ast.ImportFrom)
                             and node.module == "sublime", ast.dump(node))
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "sublime":
                        self.assertEqual(alias.asname, "_sublime")
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                self.assertNotIn("_sublime", _refs(node), ast.unparse(node))
        public = sorted(n.name for n in tree.body
                        if isinstance(n, ast.FunctionDef)
                        and not n.name.startswith("_"))
        # The four wrappers, and say_late: the K-8 line, no name of
        # sublime's (its makers' belt says it too, G-1'').
        # And N5's two: window_status_message() for a window's
        # status_message, and last_posted(), which reads what it and
        # __getattr__'s status_message recorded. And stop_commands(): a
        # stopped generation's commands say STALE (F2), no name of
        # sublime's either. And the note panel's record (part 2 §K): its
        # token, written, closed and read; no name of sublime's.
        self.assertEqual(public, ["last_posted", "note_closed",
                                  "note_panel_open", "note_shown",
                                  "note_token", "say_late", "set_timeout",
                                  "set_timeout_async", "show_input_panel",
                                  "show_quick_panel", "stop_commands",
                                  "window_status_message"])
        getter = _defs(tree)["__getattr__"]
        self.assertIn("getattr(_sublime, name)", _code(getter))


def _statements(node):
    """A def's statements past its docstring."""
    body = node.body
    if body and isinstance(body[0], ast.Expr) \
            and isinstance(body[0].value, ast.Constant) \
            and isinstance(body[0].value.value, str):
        body = body[1:]
    return body


class TestTheRetiredGeneration(unittest.TestCase):
    """SUB+ step 3: a stopped generation does nothing (G-1'', G-2, G-3'',
    G-5, and the round-2 host fixes F1-F7, rerun/subplus.md 18.3)."""

    VIEWER = _defs(_tree("viewer.py"))
    PDFPANE = _defs(_tree("pdfpane.py"))
    BOOT = _defs(_tree("boot.py"))

    def test_shutdown_lets_the_prompts_go_then_retires_then_closes(self):
        """F1: the prompts' marks off the window's one input view before
        their own Escape goes inert; G-1'': retired before the Viewers
        close."""
        code = _code(self.VIEWER["shutdown"])
        self.assertLess(code.index("findui.release_all()"),
                        code.index("sublime.retired = True"))
        self.assertLess(code.index("sublime.retired = True"),
                        code.index("viewer.close()"))
        release = _code(_defs(_tree("findui.py"))["release_all"])
        self.assertIn("try:", release)

    def test_the_commands_stop_at_an_unload_only(self):
        """F2: Sublime still runs a Python-side reload's old command
        instances (M2), so the unload stops this generation's commands
        (STALE), after shutdown; a start that raised, which boot.py
        stops with shutdown alone, was no reload and says no STALE."""
        unload = _code(self.PDFPANE["plugin_unloaded"])
        self.assertLess(unload.index("V.shutdown()"),
                        unload.index("V.stop_commands()"))
        self.assertNotIn("stop_commands", _code(self.VIEWER["shutdown"]))
        self.assertNotIn("stop_commands", _read("boot.py"))
        stop = _code(self.VIEWER["stop_commands"])
        self.assertIn("sublime.stop_commands(stopped_commands())", stop)
        self.assertIn("_package.plugins()",
                      _code(self.VIEWER["stopped_commands"]))

    #: The edit helpers the live generation runs by name itself, which
    #: stop_commands leaves running (the modal-retired review's F1).
    GENERATION_FREE = ["PdfPaneMatchesFreezeCommand",
                       "PdfPaneMatchesWriteCommand", "PdfPaneReplaceCommand",
                       "PdfPaneSpliceCommand", "PdfPaneTouchCommand"]

    def test_which_commands_stop_and_which_run_on(self):
        """F1 of the modal-retired review: after a reload started from
        Python Sublime routes every name to the old instances, the edit
        helpers the NEW generation runs too; stopped, a rebuilt PDF was
        never rewritten (a loop, STALE unasked). A class marks itself
        `generation_free`; every other command class is stopped. Each
        class is listed here: a new command is a choice. A free class's
        run reads nothing of a generation: only its view, its arguments,
        sublime.Region and builtins."""
        stopped = [
            "PdfPaneCancelPrintingCommand",
            "PdfPaneChoosePdfCommand",
            "PdfPaneChooseToolsCommand",
            "PdfPaneCopyCommand",
            "PdfPaneDisableAutoOpenCommand",
            "PdfPaneDropPendingCommand",
            "PdfPaneExportPngCommand",
            "PdfPaneExtractTextCommand",
            "PdfPaneFindAllCommand",
            "PdfPaneFindClearCommand",
            "PdfPaneFindCommand",
            "PdfPaneFindFirstCommand",
            "PdfPaneFindFirstWindowCommand",
            "PdfPaneFindNativeAgainCommand",
            "PdfPaneFindNextCommand",
            "PdfPaneFindRefocusCommand",
            "PdfPaneFindStepCommand",
            "PdfPaneFindToggleCommand",
            "PdfPaneFindUnsupportedCommand",
            "PdfPaneFindUnsupportedWindowCommand",
            "PdfPaneForwardSearchCommand",
            "PdfPaneGoBackCommand",
            "PdfPaneGotoPageCommand",
            "PdfPaneHighlightHereCommand",
            "PdfPaneIgnoreCommand",
            "PdfPaneIndexNoteCommand",
            "PdfPaneMatchesEscapeCommand",
            "PdfPaneMatchesFollowCommand",
            "PdfPaneMatchesHandoffCommand",
            "PdfPaneMatchesOpenCommand",
            "PdfPaneMatchesPutBackCommand",
            "PdfPaneMenuFindCommand",
            "PdfPaneNoReplaceCommand",
            "PdfPaneNoteHereCommand",
            "PdfPaneOpenAsTextCommand",
            "PdfPaneOpenCommand",
            "PdfPaneOpenExternalCommand",
            "PdfPaneOutlineCommand",
            "PdfPanePageAppearanceCommand",
            "PdfPanePageClickCommand",
            "PdfPanePressCommand",
            "PdfPanePrintCommand",
            "PdfPaneRedoMarkCommand",
            "PdfPaneRefuseSaveCommand",
            "PdfPaneRefuseSaveWindowCommand",
            "PdfPaneReloadCommand",
            "PdfPaneRemoveHereCommand",
            "PdfPaneReopenWithToolCommand",
            "PdfPaneReportBugCommand",
            "PdfPaneSaveAskCommand",
            "PdfPaneScrollCommand",
            "PdfPaneSelectAppearanceCommand",
            "PdfPaneSourceHereCommand",
            "PdfPaneStatusCommand",
            "PdfPaneStepPageCommand",
            "PdfPaneUndoMarkCommand",
            "PdfPaneZoomCommand",
            "PdfPaneZoomWindowCommand",
        ]
        found = {}
        for name in _core_files():
            for node in _tree(name).body:
                if isinstance(node, ast.ClassDef) \
                        and node.name.endswith("Command") \
                        and not node.name.startswith("_"):
                    found[node.name] = node
        def marked(node):
            values = [ast.unparse(item.value) for item in node.body
                      if isinstance(item, ast.Assign)
                      and [ast.unparse(t) for t in item.targets]
                      == ["generation_free"]]
            return values[-1:] == ["True"]      # the class's last word
        free = sorted(name for name, node in found.items() if marked(node))
        self.assertEqual(free, self.GENERATION_FREE)
        self.assertEqual(sorted(set(found) - set(free)), stopped)
        allowed = {"self", "edit", "sublime", "Region", "view", "size",
                   "replace", "insert", "erase", "set_read_only", "print",
                   "sorted", "reverse", "point", "points", "text", "clear",
                   "span", "edits", "begin", "end", "run", "a", "b"}
        for name in free:
            run = next(item for item in found[name].body
                       if isinstance(item, ast.FunctionDef)
                       and item.name == "run")
            self.assertEqual(_refs(run) - allowed, set(), name)
        stop = _code(self.VIEWER["stopped_commands"])
        self.assertIn("not cls.__dict__.get('generation_free', False)", stop)
        self.assertIn("stopped_commands()",
                      _code(self.VIEWER["stop_commands"]))

    def test_the_makers_make_nothing_once_retired(self):
        """G-1'': the belt under host.py, for a direct call."""
        for name in ("attach", "adopt", "_open_pdf", "Viewer.start"):
            heads = [ast.unparse(n) for n in
                     _statements(self.VIEWER[name])[:2]]
            self.assertTrue(any(head.startswith(
                "if sublime.retired:\n    return made_late(")
                for head in heads), (name, heads))

    def test_a_closed_viewer_writes_nothing(self):
        """G-2 (C4): a _closed return heads every method that writes."""
        for name in ("apply_phantoms", "_save_pending", "reload",
                     "write_buffer", "ensure_buffer", "rebuild_buffer",
                     "restore_anchor", "_follow_rewrite"):
            head = ast.unparse(_statements(self.VIEWER["Viewer." + name])[0])
            self.assertTrue(head in ("if self._closed:\n    return",
                                     "if self._closed:\n    return False"),
                            (name, head))

    def test_close_sets_its_gates_first(self):
        """F5': the delivery gates, then the workers' stop (the exit
        sweep's E2: before anything that takes time), then what Sublime
        calls back into (the phantoms, the settings callback), each in its
        own try, then the rest."""
        body = [ast.unparse(n) for n in
                _statements(self.VIEWER["Viewer.close"])]
        self.assertEqual(body[:4], ["VIEWERS.pop(self.view.id(), None)",
                                    "self._closed = True",
                                    "self.generation += 1",
                                    "self.doc_gen += 1"])
        self.assertTrue(body[4].startswith("with self.cond:")
                        and "self._stopped = True" in body[4], body[4])
        self.assertTrue(body[5].startswith("with self.text_cond:")
                        and "self._text_stopped = True" in body[5], body[5])
        tries = [i for i, n in enumerate(_statements(
            self.VIEWER["Viewer.close"])) if isinstance(n, ast.Try)]
        erase = [i for i in tries
                 if "self._erase_through_the_buffer()" in body[i]]
        unwatch = [i for i in tries if "_unwatch_tab(self.view)" in body[i]]
        later = min(i for i, line in enumerate(body)
                    if "save_places()" in line)
        self.assertTrue(erase and unwatch and max(erase + unwatch) < later,
                        (erase, unwatch, later))

    def test_the_late_line_is_said_only_for_a_users_action(self):
        """F2 (b): the K-8 line at _post's deliveries and at a command's
        wait for discovery; no other timer passes late_line. _post says it
        by default, and the one caller that opts out is the index's
        re-pick, which answers nothing he pressed (index-order v2, B7)."""
        post = self.VIEWER["Viewer._post"]
        self.assertIn("late_line=late_line", _code(post))
        self.assertEqual(post.args.args[-1].arg, "late_line")
        self.assertIs(post.args.defaults[-1].value, True)
        quiet = [node for module in _package_modules()
                 for node in ast.walk(_tree(module))
                 if isinstance(node, ast.Call)
                 and ast.unparse(node.func) == "self._post"
                 and any(k.arg == "late_line" for k in node.keywords)]
        self.assertEqual([ast.unparse(node) for node in quiet], [
            "self._post(self.doc_gen, self._queue_index_chunk, "
            "late_line=False)"])
        # The tool map: every location's wait (with_backend_for and this
        # system's with_backend go through _with_state).
        self.assertIn("late_line=late_line",
                      _code(self.VIEWER["_with_state"]))
        self.assertIn("late_line=lambda: _a_command_waits(state)",
                      _code(self.VIEWER["_discover"]))
        passing = []
        for module in _package_modules():
            for node in ast.walk(_tree(module)):
                if isinstance(node, ast.Call) and any(
                        k.arg == "late_line" for k in node.keywords):
                    passing.append((module, ast.unparse(node.func)))
        self.assertEqual(sorted(passing), [
            ("pdfpane.py", "sublime.set_timeout"),   # unlock's answer (F6)
            ("pdfpane.py", "sublime.set_timeout"),   # the in-place verdict
            ("pdfpane.py", "sublime.set_timeout"),   # Copy as text's _show
            ("pdfpane.py", "sublime.set_timeout"),   # export: its own line
            ("viewer.py", "self._post"),             # the index's re-pick
            ("viewer.py", "sublime.set_timeout"),
            ("viewer.py", "sublime.set_timeout"),
            ("viewer.py", "sublime.set_timeout"),
            # Copy > Image's job (design v4 S8), its one timer (_copy_ui):
            # late, its held line down, then K-8 before the write, its own
            # line once the write began (8.8), or nothing (review 10's F5).
            ("viewer.py", "sublime.set_timeout")])

    def test_the_copy_jobs_ui_steps_go_through_one_timer(self):
        """Review 10's F5: every step of Copy > Image's job on the UI
        thread is queued by _copy_ui, whose late call takes the held line
        down -- so no step's timer of a stopped generation can leave it
        up. No other Viewer._copy_* function queues a timer."""
        timers = sorted({name for name, node in self.VIEWER.items()
                         if name.startswith("Viewer._copy")
                         for call in ast.walk(node)
                         if isinstance(call, ast.Call)
                         and ast.unparse(call.func).endswith("set_timeout")})
        self.assertEqual(timers, ["Viewer._copy_ui"])
        code = _code(self.VIEWER["Viewer._copy_ui"])
        self.assertIn("self._copy_take_down()", code)
        self.assertIn("late_line=stopped", code)

    def test_the_password_prompt_is_shown_only_from_a_verdict(self):
        """pwfocus C3: the in-place prompt is shown only by _show, reached
        only from a probe's verdict (_result); _show checks the slot's
        window, the front and the gate; every exit of _result empties what
        its ask holds (a finally)."""
        defs = _defs(_tree("pdfpane.py"))
        callers = {name for name, node in defs.items()
                   if any(isinstance(n, ast.Call)
                          and isinstance(n.func, ast.Name)
                          and n.func.id == "_show" for n in ast.walk(node))}
        self.assertEqual(callers, {"_result"})
        shows = [name for name, node in defs.items()
                 if any(isinstance(n, ast.Call) and ast.unparse(n.func) ==
                        "sublime.show_input_panel" for n in ast.walk(node))
                 and "Password for" in _code(node)]
        self.assertEqual(sorted(shows), ["_ask_password", "_show"])
        show = _code(defs["_show"])
        # The tab's own window or its clone's: _in_front reads either view
        # of the buffer in front (2.6c), where "its own window" was asked.
        for part in ("other.window().id() == window.id()",
                     "_in_front(view, window)", "_locked_now(view)",
                     "panel.startswith('output.')"):
            self.assertIn(part, show)
        self.assertIn("V.tab_of(front).id() == V.tab_of(view).id()",
                      _code(defs["_in_front"]))
        result = defs["_result"]
        tries = [n for n in ast.walk(result) if isinstance(n, ast.Try)]
        self.assertTrue(tries and tries[0].finalbody)
        body = _code(result)
        self.assertLess(body.index("latest = "), body.index("finally:"))

    def test_the_ask_follows_the_focus(self):
        """pwfocus C4: T1 in on_activated after findui's record; F's second
        clear in on_deactivated; T4 on hide_panel and show_panel; T3 in
        Reload before its "opening X again"; F's reader is findui's one
        record (no second tracker)."""
        on = _code(self.PDFPANE["PdfPaneListener.on_activated"])
        self.assertLess(on.index("findui.note_active(view)"),
                        on.index("_activated(view)"))
        self.assertIn("findui.note_inactive(view)",
                      _code(self.PDFPANE["PdfPaneListener.on_deactivated"]))
        post = _code(self.PDFPANE["PdfPaneListener.on_post_window_command"])
        self.assertIn("('hide_panel', 'show_panel')", post)
        reload = _code(self.PDFPANE["PdfPaneReloadCommand.run"])
        self.assertLess(reload.index("_explicit(self.view)"),
                        reload.index("opening %s again"))
        front = _code(self.PDFPANE["_front"])
        self.assertIn("findui.focused_widget(window)", front)
        self.assertIn("findui.forget_closed(live)", front)
        findui = _defs(_tree("findui.py"))
        self.assertIn("_note_widget(view, window)",
                      _code(findui["note_active"]))
        self.assertIn("sheet_id() == 0", _code(findui["view_kind"]))

    def test_the_open_route_on_a_found_tab(self):
        """pwfocus C5: R7 -- open_at takes the absolute path and looks for a
        tab first; a found one answers (no unlock), a locked one is his
        explicit act's (T3). L at its three sites. Pin #7: the forward
        search's ready returns at a found LOCKED tab with no Viewer BEFORE
        it gives the focus back to the .tex (it is asked there); a tab kept
        for another reason refuses the press, and the keyboard goes back
        (his decision 2026-12-12)."""
        open_at = _code(self.PDFPANE["open_at"])
        self.assertLess(open_at.index("os.path.abspath(path)"),
                        open_at.index("V.find_view(window, path)"))
        self.assertLess(open_at.index("V.find_view(window, path)"),
                        open_at.index("unlock(window, path"))
        self.assertIn("_explicit(found)", open_at)
        self.assertIn("V.say_own_line(view)", _code(self.PDFPANE["turn_to"]))
        self.assertIn("say_own_line(existing)",
                      _code(self.VIEWER["_open_pdf"]))
        ready = _code(self.PDFPANE["PdfPaneForwardSearchCommand._search_on"])
        self.assertLess(ready.index("if _locked_now(view):"),
                        ready.index("return V.say_own_line(view)"))
        self.assertLess(ready.index("return V.say_own_line(view)"),
                        ready.index("refocus()\n"))

    def test_the_note_record_goes_before_every_panel_shows(self):
        """KP-host (part 2 §K, rule 3): host.show_input_panel takes the
        window's note-panel record off in a statement of its own, before
        the first statement that shows a panel, so before both
        window.show_input_panel calls (the keep_text branch and the plain
        one). With test_no_panel_is_opened_past_it, every PdfPane input
        panel -- the find prompt (Prompt.open) among them -- removes it
        before it shows."""
        door = _defs(_tree("host.py"))["show_input_panel"]
        body = [node for node in door.body
                if not (isinstance(node, ast.Expr)
                        and isinstance(node.value, ast.Constant))]

        def shows(node):
            return any(isinstance(sub, ast.Call) and ast.unparse(sub.func)
                       == "window.show_input_panel"
                       for sub in ast.walk(node))
        self.assertEqual(sum(isinstance(sub, ast.Call) and ast.unparse(
            sub.func) == "window.show_input_panel"
            for sub in ast.walk(door)), 2)
        first_show = next(at for at, node in enumerate(body) if shows(node))
        removal = [at for at, node in enumerate(body)
                   if isinstance(node, ast.Expr) and ast.unparse(node)
                   == "_NOTE_PANELS.pop(window.id(), None)"]
        self.assertTrue(removal, "show_input_panel removes no note record")
        self.assertLess(removal[0], first_show)

    def test_only_the_note_panel_keeps_its_text(self):
        """G-3'': the note panel's text is printed after the stop; a
        password panel never prints what was typed."""
        keeping = []
        for module in _package_modules():
            for node in ast.walk(_tree(module)):
                if isinstance(node, ast.Call) and ast.unparse(
                        node.func) == "sublime.show_input_panel" and any(
                        k.arg == "keep_text" for k in node.keywords):
                    keeping.append(module)
        self.assertEqual(keeping, ["pdfpane.py"])
        run = _code(self.PDFPANE["PdfPaneNoteHereCommand.run"])
        self.assertIn("keep_text=True", run)
        # Its baseline is the note's saved text, never the panel's initial
        # text, which after a refused commit is what he typed (call 7).
        self.assertIn("baseline=panel.contents or ''", run)
        self.assertIn("if text == baseline:", _code(
            _defs(_tree("host.py"))["show_input_panel"]))

    def test_no_open_is_ever_half_begun(self):
        """Design 2.8: an adoption is one hook, so nothing is left to begin
        again at a load."""
        for name in ("reopen_dropped", "auto_open", "stays_closed",
                     "PdfPaneListener.on_load_async"):
            self.assertNotIn(name, self.PDFPANE)
        for name in ("opening", "opening_failed"):
            self.assertNotIn(name, self.VIEWER)
        for name in ("open_at", "unlock", "_check_password", "_ask_password"):
            self.assertNotIn("on_cancel", [
                arg.arg for arg in self.PDFPANE[name].args.args], name)

    def test_a_failed_start_is_stopped_and_a_dead_host_is_no_core(self):
        """F4: a start that raises is shut down; F7: a load over the
        stopped generation's host.py is a core that did not import; G-5:
        the scratch folder released at the stop, after HOOKED's."""
        loaded = _code(self.BOOT["plugin_loaded"])
        self.assertLess(loaded.index("_step(_core.viewer.shutdown)"),
                        loaded.rindex("_detach_all()"))
        imported = _code(self.BOOT["_import_core"])
        self.assertIn("if host.retired or host.GENERATION == getattr("
                      "_package(), DEAD, None):", imported)
        unloaded = _code(self.BOOT["plugin_unloaded"])
        self.assertLess(unloaded.index("module.plugin_unloaded"),
                        unloaded.index("release_scratch"))
        self.assertLess(unloaded.index("release_scratch"),
                        unloaded.index("DEAD"))
        self.assertLess(unloaded.index("DEAD"), unloaded.index("_core = None"))
        release = _code(_defs(_tree("renderer.py"))["release_scratch"])
        for part in ("atexit.unregister(_drop_scratch)", "_exiting = True",
                     "_drop_scratch(*mine)"):
            self.assertIn(part, release)

    def test_c7_the_copy_note_rides_with_the_mark(self):
        """(C) C-7: the unload names each open Save As's copy on its
        buffer's views, beside the mark; a clone heir takes it (_HANDED);
        it is erased with the mark; S-6's line reads it."""
        viewer = _defs(_tree("viewer.py"))
        pdfpane = _defs(_tree("pdfpane.py"))
        self.assertIn("pdf_pane_saveas_copy", _viewer_constant("_HANDED"))
        # F-C's call 4: the pointer to a kept copy rides with a clone heir.
        self.assertIn("pdf_pane_saveas_kept", _viewer_constant("_HANDED"))
        leave = _code(pdfpane["_leave_open_saves"])
        self.assertLess(leave.index("V.rest_mark(view"),
                        leave.index("_rest_save_as(view, gap)"))
        self.assertIn("V.rest_save_as_copy(", _code(pdfpane["_rest_save_as"]))
        for name in ("erase_save_mark", "save_mark"):
            self.assertIn("erase(SAVE_AS_COPY)", _code(viewer[name]), name)
        self.assertIn("save_as_copy(view)", _code(viewer["say_stuck"]))
        self.assertIn("note[:2] == mark[:2]", _code(viewer["save_as_copy"]))

    def test_w1s_hold_is_local_to_its_append(self):
        """G-5': nothing outside _apply_w1 keeps W1's held handle; (C)
        C-5's copy_over opens its own, closed in its finally."""
        found = []
        for module in _package_modules():
            for node in ast.walk(_tree(module)):
                if isinstance(node, ast.Call) and ast.unparse(
                        node.func).endswith("hold_for_append"):
                    found.append(module)
        self.assertEqual(sorted(found), ["renderer.py", "savenet.py"])
        copy_over = _code(_defs(_tree("savenet.py"))["copy_over"])
        self.assertIn("held = hold_for_append(target)", copy_over)
        self.assertIn("finally:\n        held.close()", copy_over)
        apply = _defs(_tree("renderer.py"))["MuPdfBackend._apply_w1"]
        assigns = [n for n in ast.walk(apply) if isinstance(n, ast.Assign)
                   and "hold_for_append" in ast.unparse(n.value)]
        self.assertEqual([ast.unparse(t) for n in assigns for t in n.targets],
                         ["held"])

class TestAStuckTab(unittest.TestCase):
    """SUB+ S-4 to S-6 under A''' (rerun/subplus.md 18.2, 18.12)."""

    VIEWER = _defs(_tree("viewer.py"))
    PDFPANE = _defs(_tree("pdfpane.py"))

    def test_each_maker_asks_stuck_first(self):
        """S-4, pinned at the heads (18.12 F10): attach (and so
        rebuild_views, reopen, loaded_keyed, finish_hand_over and the
        password's answer), adopt, adopt_survivor, retry_wanted and
        prepare_view."""
        for name in ("attach", "adopt", "retry_wanted", "prepare_view"):
            head = _statements(self.VIEWER[name])[0]
            self.assertTrue(isinstance(head, ast.If)
                            and ast.unparse(head.test) == "stuck(view)"
                            and isinstance(head.body[-1], ast.Return),
                            (name, ast.unparse(head)))
        # attach drops a stuck tab's carry (S-4: "its carry is dropped").
        self.assertIn("_carried.pop(view.id(), None)", ast.unparse(
            _statements(self.VIEWER["attach"])[0]))
        first = _statements(self.VIEWER["adopt_survivor"])[0]
        self.assertIsInstance(first, ast.Try)
        self.assertEqual(ast.unparse(first.body[0]),
                         "if view is None or stuck(view):\n    return False")

    def test_a_stuck_save_is_asked_about_before_open(self):
        """S-5: the stuck test first, so its record writes no mark."""
        body = _statements(self.PDFPANE["PdfPaneListener.on_pre_save"])
        self.assertEqual(ast.unparse(body[0]),
                         "if self._stuck_save(view):\n    return")
        stuck = _code(self.PDFPANE["PdfPaneListener._stuck_save"])
        self.assertNotIn("mark_save_open", stuck)
        # K-CAP: the retarget to REFUSAL, then S-6's line; no caption.
        self.assertLess(stuck.index("view.retarget(self.REFUSAL)"),
                        stuck.index("V.say_stuck(view)"))
        self.assertNotIn("set_name", stuck)
        self.assertNotIn("caption", stuck)

    def test_a_stuck_tab_is_told_by_its_line_only(self):
        """K-CAP (S-6, K8): say_stuck sets the status line only -- no
        caption, no caption mark, no retarget -- and STUCK_CAPTION is gone;
        the resting place is still read through pdfpane's one REFUSAL."""
        say = _code(self.VIEWER["say_stuck"])
        # P-1 (batch 4): the bar's text, the kept copy as %TEMP%\<leaf>.
        self.assertIn("other.set_status('pdfpane_err', bar)", say)
        for absent in ("set_name", "CAPTION_MARK", "retarget"):
            self.assertNotIn(absent, say, absent)
        self.assertEqual([a.arg for a in self.VIEWER["say_stuck"].args.args],
                         ["view"])
        for name in ("viewer.py", "pdfpane.py", "boot.py"):
            self.assertNotIn("STUCK_CAPTION", ast.unparse(_tree(name)), name)
        self.assertIn("listener = getattr(getattr(_package, 'pdfpane', None),"
                      " 'PdfPaneListener', None)",
                      _code(self.VIEWER["_refusal"]))

    def test_a_stuck_put_back_retargets_before_k0(self):
        """Both stuck routes (_put_back_stuck, the no-record post) end in
        _stuck_post, which retargets BEFORE K0: a dirty buffer retargeted
        onto an existing decoy raised C (RP-1 (b))."""
        post = _code(self.PDFPANE["PdfPaneListener._stuck_post"])
        self.assertLess(post.index("view.retarget(name)"),
                        post.index("V.keep_dirty(other)"))
        self.assertIn("self._stuck_post(view)",
                      _code(self.PDFPANE["PdfPaneListener._put_back_stuck"]))

    def test_the_put_back_is_the_marks_name_with_holds_as_a_belt(self):
        """S-5 (A'''): a plain retarget to the mark's resting name,
        never name_tab; holds() asked of exactly that string."""
        back = _code(self.PDFPANE["PdfPaneListener._stuck_post"])
        self.assertIn("view.retarget(name)", back)
        self.assertIn("if view.file_name() != name:", back)
        self.assertNotIn("name_tab", back)
        self.assertIn("self._stuck_post(view)",
                      _code(self.PDFPANE["PdfPaneListener._put_back_stuck"]))
        # Review F2 (a): the unload leaves a stuck record's mark as it is.
        self.assertIn("if gap is None or gap.kind == 'stuck':\n"
                      "            continue",
                      _code(self.PDFPANE["_leave_open_saves"]))
        self.assertIn("name = V.resting_place(view)", back)
        resting = _code(self.VIEWER["resting_place"])
        self.assertIn("name = resting_name(view)", resting)
        self.assertIn("savenet.holds(name)", resting)
        self.assertNotIn("own_name", resting)
        post = _code(self.PDFPANE["PdfPaneListener.on_post_save"])
        # D-4''' rule 5 by structure: the stuck post returns before
        # the adoption and the skipped views' attach (review F3).
        self.assertLess(post.index("if gap.kind == 'stuck':\n    return "
                                   "self._put_back_stuck(view)"),
                        post.index("self._attach_adopted"))
        self.assertLess(post.index("return self._put_back_stuck(view)"),
                        post.index("self._attach_skipped(gap)"))
        self.assertNotIn("gap.kind == 'stuck'",
                         _code(self.PDFPANE["PdfPaneListener._attach_skipped"]))

    def test_the_key_says_s6s_line_on_a_stuck_tab(self):
        """ctrl+s on a stuck tab starts no save (BX-6, S-6)."""
        body = _statements(self.PDFPANE["PdfPaneRefuseSaveCommand.run"])
        self.assertEqual(ast.unparse(body[1]),
                         "if V.stuck(view):\n"
                         "    return sublime.status_message(V.say_stuck(view))")

    def test_the_load_says_it_and_boots_give_back_leaves_it(self):
        """S-6 at the first meeting (F24): boot's give back, and
        rebuild_views' loop."""
        give = _code(_defs(_tree("boot.py"))["_give_back_group"])
        # Its one other step: a tab a removal left stuck gets its PDF's
        # name back as its caption (the removal review's F1; K-CAP: only
        # while nameless) -- no retarget, no record touched.
        self.assertTrue(give.startswith(
            "if _core.viewer.stuck(views[0]):\n"
            "    _core.viewer.say_stuck(views[0])\n"
            "    _each(views, _removed_caption_back)\n    return"), give[:120])
        self.assertEqual(_code(_defs(_tree("boot.py"))[
            "_removed_caption_back"]),
            "name = view.name()\nif name.endswith(REMOVED):\n"
            "    caption_if_nameless(view, name[:-len(REMOVED)])")
        self.assertIn("say_stuck(view)", _code(self.VIEWER["rebuild_views"]))


def _module_assign(module, name):
    """The value node assigned to `name` at `module`'s top level."""
    for node in _tree(module).body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == name
                for t in node.targets):
            return node.value
    raise KeyError(name)


class TestTheHandOff(unittest.TestCase):
    """SUB+ C-8 and C-13: the hand-over's shape is pinned against
    HANDOFF_FORMAT, so a change of it without a bump fails here; the marks
    cross in the mirror's one plain form; and the rules the carry rows
    test, at their sites."""

    VIEWER = _defs(_tree("viewer.py"))
    PDFPANE = _defs(_tree("pdfpane.py"))
    BOOT = _defs(_tree("boot.py"))
    #: The shape of each HANDOFF_FORMAT. Bump the number, and add its shape
    #: here, with any change of the carry's fields or of a mark's.
    SHAPES = {1: {
        "parts": ["views", "closed", "kept", "fallback", "reading",
                  "backend"],
        "tab": ["path", "undone", "made", "unfit", "boxes", "stamp",
                "password_needed", "renderer", "query", "flags"],
        "vouched": ["password"],
        "mark": ["page", "kind", "rects", "contents", "colour", "author",
                 "when", "obj", "record", "serial", "op", "text", "base",
                 "stale"]},
        # The declined-reload rule (v5 0.1, A4): the claim, its counter and
        # the state's name cross.
        2: {
        "parts": ["views", "closed", "kept", "fallback", "reading",
                  "backend"],
        "tab": ["path", "undone", "made", "unfit", "boxes", "stamp",
                "claim", "claim_gen", "disk",
                "password_needed", "renderer", "query", "flags"],
        "vouched": ["password"],
        "mark": ["page", "kind", "rects", "contents", "colour", "author",
                 "when", "obj", "record", "serial", "op", "text", "base",
                 "stale"]},
        # Find All's panel lists cross, every unload (find-all C34, L16);
        # and the build's time (find-all 0.1, ID-1).
        3: {
        "parts": ["views", "closed", "matches", "kept", "fallback",
                  "reading", "backend"],
        "tab": ["path", "undone", "made", "unfit", "boxes", "stamp",
                "claim", "claim_gen", "disk", "built",
                "password_needed", "renderer", "query", "flags"],
        "vouched": ["password"],
        "mark": ["page", "kind", "rects", "contents", "colour", "author",
                 "when", "obj", "record", "serial", "op", "text", "base",
                 "stale"]},
        # The load's warning and its no-%%EOF flag cross (EOF 1.4): the
        # carried start reads no geometry to say it again.
        4: {
        "parts": ["views", "closed", "matches", "kept", "fallback",
                  "reading", "backend"],
        "tab": ["path", "undone", "made", "unfit", "boxes", "stamp",
                "claim", "claim_gen", "disk", "built",
                "password_needed", "renderer", "warning", "no_eof", "query",
                "flags"],
        "vouched": ["password"],
        "mark": ["page", "kind", "rects", "contents", "colour", "author",
                 "when", "obj", "record", "serial", "op", "text", "base",
                 "stale"]},
        # What PdfPane never confirmed of its last save crosses (undo-edit):
        # the unconfirmed set, and a mark's `unsure` (an op a save that
        # cannot tell sent); ctrl+z claims nothing about it after a reload
        # either.
        5: {
        "parts": ["views", "closed", "matches", "kept", "fallback",
                  "reading", "backend"],
        "tab": ["path", "undone", "made", "unfit", "unconfirmed", "boxes",
                "stamp", "claim", "claim_gen", "disk", "built",
                "password_needed", "renderer", "warning", "no_eof", "query",
                "flags"],
        "vouched": ["password"],
        "mark": ["page", "kind", "rects", "contents", "colour", "author",
                 "when", "obj", "record", "serial", "op", "text", "base",
                 "stale", "unsure"]},
        # A mark's place crosses (R-RECT, the review's F1): a record is
        # matched by it, never by its rects, which are a mutool's page.
        6: {
        "parts": ["views", "closed", "matches", "kept", "fallback",
                  "reading", "backend"],
        "tab": ["path", "undone", "made", "unfit", "unconfirmed", "boxes",
                "stamp", "claim", "claim_gen", "disk", "built",
                "password_needed", "renderer", "warning", "no_eof", "query",
                "flags"],
        "vouched": ["password"],
        "mark": ["page", "kind", "rects", "contents", "colour", "author",
                 "when", "obj", "record", "place", "serial", "op", "text",
                 "base", "stale", "unsure"]},

        # The better undo (design rev 4, 9.4): the history crosses whole
        # ("history"; a password PDF's texts "history_mem", vouched only);
        # `undone`, `made`, `unfit`, `unconfirmed` live inside it. A mark
        # carries its history id.
        7: {
            "parts": ["views", "closed", "matches", "kept", "fallback",
                      "reading", "backend"],
            "tab": ["path", "history", "boxes", "stamp", "claim",
                    "claim_gen", "disk", "built", "password_needed",
                    "renderer", "warning", "no_eof", "query", "flags"],
            "vouched": ["password", "history_mem"],
            "mark": ["page", "kind", "rects", "contents", "colour",
                     "author", "when", "obj", "record", "place", "serial",
                     "op", "text", "base", "stale", "unsure", "mid"]}}

    def fields(self, name):
        return [ast.literal_eval(entry.elts[0])
                for entry in _module_assign("viewer.py", name).elts]

    def test_the_shape_is_its_number(self):
        number = ast.literal_eval(_module_assign("viewer.py",
                                                 "HANDOFF_FORMAT"))
        parts = [ast.literal_eval(node.elts[0])
                 for node in ast.walk(self.PDFPANE["carry_out"])
                 if isinstance(node, ast.Tuple) and node.elts
                 and isinstance(node.elts[0], ast.Constant)
                 and isinstance(node.elts[0].value, str)]
        returned = _statements(self.VIEWER["annot_to_item"])[-1].value
        updated = [k.arg for node in ast.walk(self.VIEWER["mark_to_item"])
                   if isinstance(node, ast.Call)
                   and ast.unparse(node.func) == "item.update"
                   for k in node.keywords]
        self.assertEqual({
            "parts": parts, "tab": self.fields("_CARRY"),
            "vouched": self.fields("_CARRY_VOUCHED"),
            "mark": [ast.literal_eval(k) for k in returned.keys] + updated},
            self.SHAPES[number])

    def test_the_mirror_and_the_carry_share_one_mark_form(self):
        """C-13 (DRY): pending_items and _load_pending, and the carry's
        undone and made."""
        self.assertIn("mark_to_item(m, ",
                      _code(self.VIEWER["Viewer.pending_items"]))
        # The better undo (9.4): a bad mirror's history is rebuilt from
        # the mirror's own form; the carry is the history's dump.
        self.assertIn("mark_from_item(item)",
                      _code(self.VIEWER["Viewer._history_from_items"]))
        carry = ast.unparse(_module_assign("viewer.py", "_CARRY"))
        self.assertIn("v.history.dump()", carry)
        take = _code(self.VIEWER["Viewer.take_carry"])
        self.assertIn("history.History.load", take)

    def test_the_password_only_across_a_vouched_reload(self):
        """His S-7 answer: never held while PdfPane is off -- not in this
        carry, nor in one still waiting."""
        out = _code(self.VIEWER["carry_out"])
        self.assertIn("_CARRY + (_CARRY_VOUCHED if vouched else ())", out)
        self.assertIn("carry.pop('password', None)", out)
        hand = _code(self.BOOT["_hand_over"])
        self.assertIn("elif not vouched:\n    _strip_passwords(waiting)", hand)
        self.assertIn("carry.pop('password', None)",
                      _code(self.BOOT["_strip_passwords"]))
        # Review F9: and at a load with no core, and at a failed start.
        loaded = _code(self.BOOT["plugin_loaded"])
        self.assertIn("_strip_passwords(_package().__dict__.get(HANDOFF))",
                      loaded)
        self.assertIn("_step(_core.viewer.drop_passwords)", loaded)
        start = _code(self.VIEWER["Viewer._start_carried"])
        self.assertIn("carried.get('password_needed') and self.password "
                      "is None", start)

    def test_a_waiting_hand_over_is_never_replaced(self):
        """L-10, and L-6: the second unload of a dict whose re-run raised
        has no core to hand over."""
        hand = _code(self.BOOT["_hand_over"])
        self.assertIn("waiting = package.__dict__.get(HANDOFF)", hand)
        self.assertIn("if waiting is None:", hand)
        unloaded = _code(self.BOOT["plugin_unloaded"])
        self.assertLess(unloaded.index("_hand_over(vouched)"),
                        unloaded.index("_detach_all"))
        self.assertIn("_core = None", unloaded)

    def test_the_maker_takes_its_carry(self):
        """C-9', C-10: attach takes the view's carry, the same document's
        only, and builds from it; rebuild_views retries no kept tab a
        vouched reload carried (C-9); a closed view's carry goes."""
        attach = _code(self.VIEWER["attach"])
        for part in ("carry = _carried.pop(view.id(), None)",
                     "if carry is not None and carry.get('path') != path:",
                     "viewer.take_carry(carry)", "carried=carry"):
            self.assertIn(part, attach)
        rebuild = _code(self.VIEWER["rebuild_views"])
        # Review F1: a kept tab is one the generation before tried and had
        # no Viewer for -- never read from whether its carry is waiting.
        self.assertIn("if view.id() in _tried_before and view.id() not in "
                      "_viewed_before:\n            keep_dirty(view)", rebuild)
        self.assertNotIn("not in _carried", rebuild)
        take = _code(self.VIEWER["take_kept"])
        self.assertIn("_tried_before.update(carry.get('tried', ()))", take)
        self.assertIn("_viewed_before.update(carry.get('viewed', ()))", take)
        self.assertIn("'viewed': sorted(set(VIEWERS) & open_now)",
                      _code(self.VIEWER["carry_kept"]))
        self.assertIn("V.drop_carry(view)",
                      _code(self.PDFPANE["PdfPaneListener.on_close"]))

    def test_the_carried_build_reads_nothing_and_marks_a_change(self):
        """C-5': the carried boxes, read again when renderer.py differs (the
        renderer arm); the declined-reload rule's carry (v5 0.1, A4): the
        claim, its counter and the state, so a file that is not the claim is
        decided by poll's tick like any change; and the build's time
        (find-all 0.1, ID-1)."""
        start = _code(self.VIEWER["Viewer._start_carried"])
        self.assertNotIn("geometry", start)
        for part in ("claim = stamp or carried.get('claim')",
                     "claim_gen = int(carried.get('claim_gen') or 0)",
                     "state = carried.get('disk')",
                     "built = _built_of_text(carried.get('built'))",
                     "carried=(claim_gen, claim, state, built)",
                     "RENDERER_STAMP is None",
                     "carried.get('renderer') != RENDERER_STAMP",
                     "self._renderer_stale = True"):
            self.assertIn(part, start)
        carried = _code(self.VIEWER["Viewer._claim_carried"])
        self.assertIn("if state == declined.CHANGED and claim is not None:",
                      carried)
        take = _code(self.VIEWER["take_backend"])
        self.assertIn("carry.get('renderer') != RENDERER_STAMP", take)


class TestTheDeclinedReloadRule(unittest.TestCase):
    """The declined-reload rule's pins (changed-on-disk/design.md, v9
    amended): D14 (ctrl+s's ask holds no save; the keymap; the setting
    erased at start), D25 (no modal on the save path but through the one
    posted name, its guards before its modal), V9-3 (one modal helper for
    every PdfPane modal)."""

    PDFPANE = _defs(_tree("pdfpane.py"))
    VIEWER = _defs(_tree("viewer.py"))
    MODALS = {"error_message", "ok_cancel_dialog", "yes_no_cancel_dialog",
              "message_dialog", "yes_no_dialog"}
    ASK = "ask_reload_after_save"
    #: The tool map's information box (R-BOX): a landing on the save path
    #: (a reload) may want one, and it is posted, never shown in a hook --
    #: the second posted name, pinned as the first is.
    BOX = "consider_boxes"
    #: The tool map's R-REOPEN, deferred to its save's last post (N4): gate
    #: (3) may ask (disk_allows), so it is posted at the post's end, never
    #: run in the hook -- the third posted name.
    REOPEN = "reopen_after_save"
    #: R-PICK's box, from the publish that answered its runs: posted.
    PICK = "_show_pick"

    def reachable(self, starts, barrier=()):
        """Every def of pdfpane.py and viewer.py the defs `starts`
        (qualified) can reach by name, stopping at the names in
        `barrier`."""
        defs = {}
        for table in (self.PDFPANE, self.VIEWER):
            for qualified, node in table.items():
                defs.setdefault(qualified.rsplit(".", 1)[-1], []).append(node)
        seen, queue = set(), []
        for start in starts:
            node = self.PDFPANE.get(start) or self.VIEWER.get(start)
            seen.add(start)
            defs[start] = [node]
            queue.extend(_refs(node))
        while queue:
            name = queue.pop()
            if name in seen or name in barrier or name not in defs:
                continue
            seen.add(name)
            for node in defs[name]:
                queue.extend(_refs(node) - seen)
        return seen, defs

    ROOTS = ("PdfPaneListener.on_pre_save", "PdfPaneListener.on_post_save",
             "PdfPaneListener.on_pre_close",
             "PdfPaneListener.on_text_command",
             "PdfPaneListener.on_window_command",
             "PdfPaneListener._refuse_save", "PdfPaneRefuseSaveCommand.run")

    def test_no_modal_on_the_save_path_but_the_one_posted_name(self):
        """D25 (1), widened to every modal and to the close hooks (W12):
        the walk reaches none, except through ask_reload_after_save."""
        seen, defs = self.reachable(self.ROOTS,
                                    barrier={self.ASK, self.BOX,
                                             self.REOPEN, self.PICK})
        self.assertIn("post_refused", seen)
        self.assertNotIn("pdfpane_modal", seen)
        for name in seen:
            for node in defs[name]:
                self.assertFalse(_refs(node) & self.MODALS,
                                 "%s: %s" % (name, _refs(node) & self.MODALS))
        # Without the barrier the one name is what reaches a modal: the
        # walk is able to see one (the instrument could see it).
        seen, _defs2 = self.reachable(self.ROOTS)
        self.assertIn("pdfpane_modal", seen)

    def test_the_name_is_referenced_only_as_a_posted_callback(self):
        """D25 (2): ask_reload_after_save is named only as the first
        argument of sublime.set_timeout, in a lambda, in the record's and
        the release's code; neither is reached from a pre or a command
        hook."""
        sites = []
        for name in ("viewer.py", "pdfpane.py"):
            tree = _tree(name)
            for func in _functions(tree):
                for call in ast.walk(func):
                    if not (isinstance(call, ast.Call)
                            and ast.unparse(call.func).endswith(
                                "set_timeout") and call.args
                            and isinstance(call.args[0], ast.Lambda)):
                        continue
                    if self.ASK in _refs(call.args[0]):
                        sites.append((name, func.name))
            total = sum(1 for node in ast.walk(tree)
                        if isinstance(node, ast.Name)
                        and node.id == self.ASK)
            posted = sum(1 for site in sites if site[0] == name)
            self.assertEqual(total, posted, "%s: %s named elsewhere"
                             % (name, self.ASK))
        self.assertEqual(sorted(sites), [("viewer.py", "post_refused"),
                                         ("viewer.py", "release_asks")])
        seen, _d = self.reachable(("PdfPaneListener.on_pre_save",
                                   "PdfPaneListener.on_text_command",
                                   "PdfPaneListener.on_window_command",
                                   "PdfPaneListener._refuse_save"),
                                  barrier={self.BOX})
        self.assertNotIn("post_refused", seen)
        self.assertNotIn("release_asks", seen)

    def test_the_box_is_referenced_only_as_a_posted_callback(self):
        """R-BOX: consider_boxes, the information box's only way to a modal,
        is named only as the first argument of sublime.set_timeout -- never
        called inside a hook (a pre, on_activated) -- and it reaches a
        modal only through pdfpane_modal."""
        posted, total = [], 0
        for name in ("viewer.py", "pdfpane.py"):
            tree = _tree(name)
            for func in _functions(tree):
                for call in ast.walk(func):
                    if (isinstance(call, ast.Call)
                            and ast.unparse(call.func).endswith(
                                "set_timeout") and call.args
                            and isinstance(call.args[0], ast.Name)
                            and call.args[0].id == self.BOX):
                        posted.append((name, func.name))
            total += sum(1 for node in ast.walk(tree)
                         if isinstance(node, ast.Name)
                         and node.id == self.BOX)
        self.assertEqual(total, len(posted))
        self.assertEqual(sorted(posted), [("viewer.py", "retry_boxes"),
                                          ("viewer.py", "want_box")])
        box = _code(self.VIEWER[self.BOX])
        self.assertIn("pdfpane_modal(viewer.view.buffer_id(), "
                      "sublime.message_dialog", box)
        self.assertFalse(_refs(self.VIEWER[self.BOX]) & (self.MODALS - {
            "message_dialog"}))
        self.assertIn("V.post_refused(keyed, gap.ours, gap.saving_as, "
                      "gap.lost or gap.deactivated)",
                      _code(self.PDFPANE["PdfPaneListener.on_post_save"]))

    def test_the_reopen_and_the_pick_box_are_posted_callbacks(self):
        """The tool map's step 6: reopen_after_save (R-REOPEN's deferral,
        N4) is named only as a lambda posted by sublime.set_timeout at the
        end of on_post_save, after erase_save_mark; _show_pick (R-PICK's
        box) only as one posted by _picks_due. Without the barrier the
        reopen's name is what reaches a modal from the save path: the walk
        can see it."""
        for name, posted_by in ((self.REOPEN, [
                ("pdfpane.py", "PdfPaneListener.on_post_save")]),
                (self.PICK, [("viewer.py", "_picks_due")])):
            sites, total = [], 0
            for module in ("viewer.py", "pdfpane.py"):
                tree = _tree(module)
                for qualified, func in _defs(tree).items():
                    for call in ast.walk(func):
                        if (isinstance(call, ast.Call)
                                and ast.unparse(call.func).endswith(
                                    "set_timeout") and call.args
                                and isinstance(call.args[0], ast.Lambda)
                                and name in _refs(call.args[0])):
                            sites.append((module, qualified))
                total += sum(1 for node in ast.walk(tree)
                             if isinstance(node, ast.Name)
                             and node.id == name)
            self.assertEqual(sorted(set(sites)), posted_by, name)
            self.assertEqual(total, len(sites), name)
        post = _code(self.PDFPANE["PdfPaneListener.on_post_save"])
        self.assertLess(post.index("V.erase_save_mark(keyed)"),
                        post.index("reopen_after_save(buffer_id)"))
        seen, _defs2 = self.reachable(self.ROOTS,
                                      barrier={self.ASK, self.BOX})
        self.assertIn(self.REOPEN, seen)

    def test_the_guards_come_before_the_modal(self):
        """D25 (3)."""
        ask = _code(self.VIEWER[self.ASK])
        modal = ask.index("pdfpane_modal(")
        for guard in ("record.claim_gen != viewer.claim_gen",
                      "file_state(viewer.path)", "unwritten(tab)",
                      "ASKS.place("):
            self.assertLess(ask.index(guard), modal, guard)
        self.assertEqual(ask.count("pdfpane_modal("), 1)

    def test_one_modal_helper_for_every_modal(self):
        """V9-3, Call 14: every ok_cancel_dialog, yes_no_cancel_dialog,
        message_dialog and error_message of PdfPane is pdfpane_modal's
        `fn`, so its frame marks every one."""
        found = []
        for name in ["boot.py"] + _core_files():
            tree = _tree(name)
            passed = set()
            for call in ast.walk(tree):
                if isinstance(call, ast.Call) and ast.unparse(
                        call.func).endswith("pdfpane_modal") \
                        and len(call.args) > 1:
                    passed.add(id(call.args[1]))
            for node in ast.walk(tree):
                if isinstance(node, ast.Attribute) \
                        and node.attr in self.MODALS:
                    found.append((name, node.attr, id(node) in passed))
        self.assertTrue(found)
        self.assertEqual([f for f in found if not f[2]], [])
        helper = _code(self.VIEWER["pdfpane_modal"])
        self.assertIn("ASKS.enter(about_buffer, reload_ask)", helper)
        self.assertIn("finally:\n    ASKS.leave()", helper)
        self.assertIn("release_asks()", helper)

    def test_every_caller_stops_when_its_box_outlived_the_generation(self):
        """F2: a plugin reload can come while our box is up (a main-thread
        timer runs inside it); then pdfpane_modal returns RETIRED before
        any `answer`, and every caller stops on it. Each call is one of:
        `answer=` given (never called once retired); the test of an
        `if not ...:` whose body is a lone return (RETIRED is falsy); a
        name assigned and tested `is RETIRED`, a lone return, at once; or
        a box whose result is dropped, after which nothing of its function
        runs but a bare return. A caller of any other shape fails here."""
        helper = _code(self.VIEWER["pdfpane_modal"])
        retired = helper.index("if sublime.retired:\n")
        self.assertLess(helper.index("result = fn(*args, **kwargs)"),
                        retired)
        self.assertLess(retired, helper.index("return RETIRED"))
        self.assertLess(helper.index("return RETIRED"),
                        helper.index("return answer(result)"))
        self.assertIn("if not sublime.retired:\n        try:\n"
                      "            release_asks()", helper)
        self.assertFalse(bool(self._retired_value()))

        def lone_return(body):
            return (len(body) == 1 and isinstance(body[0], ast.Return)
                    and (body[0].value is None
                         or isinstance(body[0].value, ast.Constant)))

        def nothing_after(statement, parents):
            node = statement
            while not isinstance(node, (ast.FunctionDef,
                                        ast.AsyncFunctionDef)):
                parent = parents[node]
                for field in ("body", "orelse", "finalbody"):
                    block = getattr(parent, field, None)
                    if isinstance(block, list) and node in block:
                        rest = block[block.index(node) + 1:]
                        if rest and not (lone_return(rest)
                                         and rest[0].value is None):
                            return False
                node = parent
            return True

        shapes = []
        for name in ["boot.py"] + _core_files():
            tree = _tree(name)
            parents = {child: node for node in ast.walk(tree)
                       for child in ast.iter_child_nodes(node)}
            for call in ast.walk(tree):
                if not (isinstance(call, ast.Call) and ast.unparse(
                        call.func).endswith("pdfpane_modal")):
                    continue
                where = parents[call]
                while not isinstance(where, ast.stmt):
                    where = parents[where]
                if any(k.arg == "answer" for k in call.keywords):
                    shape = "answer"
                elif (isinstance(where, ast.If)
                      and isinstance(where.test, ast.UnaryOp)
                      and isinstance(where.test.op, ast.Not)
                      and where.test.operand is call
                      and lone_return(where.body)):
                    shape = "if not"
                elif isinstance(where, ast.Assign):
                    block = next(getattr(parents[where], field)
                                 for field in ("body", "orelse")
                                 if where in getattr(parents[where], field,
                                                     []))
                    test = block[block.index(where) + 1]
                    shape = ("is RETIRED" if isinstance(test, ast.If)
                             and ast.unparse(test.test) == "%s is RETIRED"
                             % ast.unparse(where.targets[0])
                             and lone_return(test.body) else "other")
                elif isinstance(where, ast.Expr) \
                        and nothing_after(where, parents):
                    shape = "dropped"
                else:
                    shape = "other"
                shapes.append((name, shape, ast.unparse(call)[:60]))
        self.assertEqual([s for s in shapes if s[1] == "other"], [])
        # The callers, by shape: 9 in all (the instrument sees each kind).
        self.assertEqual(sorted((n, k) for n, k, _c in shapes), sorted([
            ("pdfpane.py", "if not"),       # the reopen ask
            ("pdfpane.py", "if not"),       # the pick box
            ("pdfpane.py", "answer"),       # ctrl+s's ask
            ("pdfpane.py", "if not"),       # Discard
            ("viewer.py", "answer"),        # an explicit action's ask
            ("viewer.py", "is RETIRED"),    # the link
            ("viewer.py", "dropped"),       # the SyncTeX error box
            ("viewer.py", "dropped"),       # the tool's information box
            ("viewer.py", "answer")]))      # the ask after a refused save

    def _retired_value(self):
        """RETIRED, built from viewer.py's own class (its __bool__)."""
        cls = next(node for node in _tree("viewer.py").body
                   if isinstance(node, ast.ClassDef)
                   and node.name == "_Retired")
        space = {}
        exec(compile(ast.Module(body=[cls], type_ignores=[]), "viewer.py",
                     "exec"), space)
        return space["_Retired"]()

    def test_ctrl_s_s_ask_holds_no_save(self):
        """D14: pdf_pane_save_ask reaches no save -- no save, no
        prompt_save_as, no pdf_pane_refuse_save, no flush, no copy."""
        run = self.PDFPANE["PdfPaneSaveAskCommand.run"]
        self.assertNotIn("run_command", _refs(run))
        seen, _d = self.reachable(("PdfPaneSaveAskCommand.run",),
                                  barrier={"reload", "release_asks"})
        for gone in ("flush_pending", "write_copy", "_save_as_copy",
                     "PdfPaneRefuseSaveCommand", "_pre_save"):
            self.assertNotIn(gone, seen)
        for node in ast.walk(run):
            if isinstance(node, ast.Constant) and isinstance(node.value,
                                                             str):
                self.assertNotIn(node.value, ("save", "prompt_save_as",
                                              "pdf_pane_refuse_save"))

    def test_the_keymap_asks_in_the_state_after_the_refusal(self):
        """D14, 1.2: both keys bound to pdf_pane_save_ask in the declined
        state, AFTER ctrl+s's pdf_pane_refuse_save (the later binding
        wins), on every OS (super on OSX)."""
        for name in OS_KEYMAPS:
            mod = "super" if "OSX" in name else "ctrl"
            bindings = keymap(name)
            refuse = [i for i, b in enumerate(bindings)
                      if b.get("command") == "pdf_pane_refuse_save"
                      and b.get("keys") == [mod + "+s"]]
            asks = [(i, b) for i, b in enumerate(bindings)
                    if b.get("command") == "pdf_pane_save_ask"]
            self.assertEqual(len(refuse), 1, name)
            self.assertEqual(sorted(b["keys"][0] for _i, b in asks),
                             sorted([mod + "+s", mod + "+shift+s"]), name)
            for i, b in asks:
                self.assertGreater(i, refuse[0], name)
                self.assertEqual(b.get("context"), [
                    {"key": "setting.pdf_pane_view", "operand": True},
                    {"key": "setting.pdf_pane_disk_changed",
                     "operand": True}], name)
                self.assertEqual(b.get("args"),
                                 {"as": True} if "shift" in b["keys"][0]
                                 else None, name)

    def test_the_setting_is_erased_at_a_viewers_birth(self):
        """D14, v4 0.4: a hot-exit-restored setting never outlives a
        restart; erased before a carried build sets it again."""
        start = _code(self.VIEWER["Viewer.start"])
        self.assertLess(start.index("settings.erase('pdf_pane_disk_changed')"),
                        start.index("self._start_carried("))

    def test_the_cause_is_read_at_every_pre(self):
        """1.5, V9-6: each pre decides for itself, his wins."""
        self.assertIn("caused = V.save_cause(view, type(self))\n"
                      "gap.ours = gap.ours and caused",
                      _code(self.PDFPANE["PdfPaneListener._open"]))


class TestTheCarryIsPlainByExactType(unittest.TestCase):
    """C-11': pdftext.Flags is a namedtuple, a tuple of a generation's own
    class, which an isinstance test lets through."""

    def test_require_plain_tests_types_exactly(self):
        node = _defs(_tree("viewer.py"))["_require_plain"]
        self.assertNotIn("isinstance", _refs(node))
        self.assertIn("type(value)", _code(node))


class TestNoNewTimers(unittest.TestCase):
    """His rule: no timers. The delayed set_timeout sites of 38ce9b6 (by file
    and delay) stand; SUB+ adds none, boot.py has none, and nothing starts
    a threading.Timer or polls."""

    #: 38ce9b6's, counted 2026-10-26 (host.py's wrappers pass a delay on).
    SITES = {("findui.py", "TYPE_MS"): 2, ("pdfpane.py", "50"): 1,
             ("printing.py", "1000"): 1, ("viewer.py", "50"): 1,
             ("viewer.py", "60"): 2, ("viewer.py", "FIND_STATUS_MS"): 1,
             ("viewer.py", "FLASH_MS"): 1,
             ("viewer.py", "SCHEME_LISTING_MS"): 2,
             ("viewer.py", "SCHEME_SETTLE_MS"): 2,
             # The second: the forward line's clear on the .tex
             # (2026-11-23), the PDF line's 6 s twin on another view.
             ("viewer.py", "SYNC_STATUS_MS"): 2,
             ("viewer.py", "max(20, tick_setting('poll_ms', 120))"): 1,
             # The rebuild start's threshold (2026-11-20): one timer per
             # rebuild, its delay his decision ("2s is ok"), the timer his
             # word ("the timer is fine here").
             ("viewer.py", "int(max(0, REBUILD_LINE_S) * 1000)"): 1}

    def delayed(self, name):
        found = {}
        for node in ast.walk(_tree(name)):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            called = func.attr if isinstance(func, ast.Attribute) \
                else getattr(func, "id", "")
            if called not in ("set_timeout", "set_timeout_async"):
                continue
            delay = node.args[1] if len(node.args) > 1 else next(
                (k.value for k in node.keywords if k.arg == "delay"), None)
            if delay is None or (isinstance(delay, ast.Constant)
                                 and delay.value == 0):
                continue
            key = (name, ast.unparse(delay))
            found[key] = found.get(key, 0) + 1
        return found

    def test_no_delayed_set_timeout_beyond_the_baseline(self):
        found = {}
        for name in _core_files():
            if name != "host.py":
                found.update(self.delayed(name))
        self.assertEqual(found, self.SITES)
        self.assertEqual(self.delayed("host.py"),
                         {("host.py", "delay"): 2})
        self.assertEqual(self.delayed("boot.py"), {})

    #: Every function or method that makes a timed wait -- `X.wait(t)` or
    #: `sleep(t)` -- and reaches, itself or through the file's own call
    #: graph (rearming's), a post to the UI thread (set_timeout,
    #: set_timeout_async, findpdf's _post): what a timer is, whatever its
    #: spelling (threading.Timer's run is `finished.wait(interval)`, then
    #: the call). Each is named here.
    WAIT_THEN_POST = {
        # THE ONE ALLOWED BOUNDED WAIT, his word (2026-12-08, review F-5):
        # "Allow it, named as an exception". findpdf's 5 s bound on a press
        # and on a pick's check (design findpdf rev 3.1, F2/F3): one shot,
        # ended by the answer, generation-guarded. It IS a timer.
        ("findpdf.py", "_watch"),
        # Not a timer: a print job's worker polls its wake event and opens
        # the result on the UI thread when the job ends.
        ("printing.py", "Job._open"),
        # Not a timer: the loading line's write is posted, then the worker
        # waits (LOADING_PAINT_WAIT at most, its sleep LOADING_PAINT_MS)
        # for that write to have painted.
        ("viewer.py", "Viewer._say_final"),
    }
    POSTS = {"set_timeout", "set_timeout_async", "_post"}
    #: Calls named `wait` that are no timed wait: findpdf.wait registers a
    #: press with the look (its bound is _watch's).
    NOT_WAITS = {("findpdf", "wait")}

    @staticmethod
    def call_graph(tree):
        """(defs, graph) of a module: {name: (node, class)} of its
        functions and methods, and {name: names it reaches} by the file's
        own calls (`self.X` in a class, a bare name at module level)."""
        defs = {}
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                defs[node.name] = (node, None)
            elif isinstance(node, ast.ClassDef):
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef,
                                         ast.AsyncFunctionDef)):
                        defs["%s.%s" % (node.name, item.name)] = (
                            item, node.name)

        def reached(node, cls):
            names = set()
            for sub in ast.walk(node):
                if isinstance(sub, ast.Attribute) and cls \
                        and isinstance(sub.value, ast.Name) \
                        and sub.value.id == "self":
                    names.add("%s.%s" % (cls, sub.attr))
                elif isinstance(sub, ast.Name):
                    names.add(sub.id)
            return names & set(defs)
        return defs, {key: reached(node, cls)
                      for key, (node, cls) in defs.items()}

    @staticmethod
    def _called(call):
        func = call.func
        return func.attr if isinstance(func, ast.Attribute) \
            else getattr(func, "id", "")

    def waits_then_posts(self, name, source=None):
        tree = ast.parse(source) if source is not None else _tree(name)
        defs, graph = self.call_graph(tree)
        calls = {key: [c for c in ast.walk(node) if isinstance(c, ast.Call)]
                 for key, (node, _cls) in defs.items()}
        posting = {key for key, found in calls.items()
                   if any(self._called(c) in self.POSTS for c in found)}

        def timed(call):
            func = call.func
            if isinstance(func, ast.Attribute) \
                    and isinstance(func.value, ast.Name) \
                    and (func.value.id, func.attr) in self.NOT_WAITS:
                return False
            return self._called(call) in ("wait", "sleep") \
                and bool(call.args or call.keywords)
        found = set()
        for key, made in calls.items():
            if not any(timed(c) for c in made):
                continue
            seen, stack = set(), [key]
            while stack:
                here = stack.pop()
                if here not in seen:
                    seen.add(here)
                    stack.extend(graph.get(here, ()))
            if seen & posting:
                found.add((name, key))
        return found

    def test_no_timer_but_the_named_ones(self):
        """No wait-then-post construct but those WAIT_THEN_POST names:
        findpdf's bound is the one allowed by his word (F-5)."""
        found = set()
        for name in _core_files():
            found |= self.waits_then_posts(name)
        self.assertEqual(found, self.WAIT_THEN_POST)
        for name in _core_files() + ["boot.py"]:
            self.assertNotIn("threading.Timer", _read(name), name)
            self.assertNotIn("import Timer", _read(name), name)
            self.assertNotIn("import sched", _read(name), name)

    def test_the_timer_pin_sees_a_timer(self):
        """The pin's own control (the re-check's T3, T4, T6): a sleep then
        a post; a timed wait whose post is a helper away; a wait with a
        keyword timeout; and a press registration, which is none."""
        source = textwrap.dedent('''
            def _post(callback):
                sublime.set_timeout(callback, 0)
            def slept():
                time.sleep(5)
                _post(done)
            def helper():
                _post(done)
            def waited(event):
                if not event.wait(5):
                    helper()
            def keyword(event):
                event.wait(timeout=5)
                sublime.set_timeout(done, 0)
            def pressed(press):
                findpdf.wait(press)
                _post(done)
            def done():
                pass
            ''')
        self.assertEqual(self.waits_then_posts("x.py", source),
                         {("x.py", "slept"), ("x.py", "waited"),
                          ("x.py", "keyword")})

    #: The delayed timers whose callback arms the same timer again, by
    #: (file, the function holding the site): each bounded or tied to a
    #: job that ends. A new one fails here until it is named.
    REARMING = {
        # A press waiting for the outline: `tries` counts down.
        ("pdfpane.py", "PdfPaneOutlineCommand._wait"),
        # A print job's progress line, once a second until its `final`.
        ("printing.py", "Job._progress"),
        # A forward search's reveal held: REVEAL_TRIES, then stops.
        ("viewer.py", "Viewer._hold_reveal"),
        # The poll (Sublime has no scroll event): one tick per poll_ms
        # while a PDF tab is open, ended when none is (ensure_ticking).
        ("viewer.py", "_tick"),
    }

    @staticmethod
    def rearming(name, source=None):
        """{(file, function)} of every delayed set_timeout whose callback
        reaches, through calls of the file's own functions and methods
        (`self.X` in a class, a bare name at module level), the function
        that holds the site: a timer that re-arms itself. keep-pixels'
        held flash re-armed so (clear_flash -> _arm_flash) and ticked for
        ever on a closed Viewer (its review's F1, F2)."""
        tree = ast.parse(source) if source is not None else _tree(name)
        defs = {}
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                defs[node.name] = (node, None)
            elif isinstance(node, ast.ClassDef):
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef,
                                         ast.AsyncFunctionDef)):
                        defs["%s.%s" % (node.name, item.name)] = (
                            item, node.name)

        def reached(node, cls):
            names = set()
            for sub in ast.walk(node):
                if isinstance(sub, ast.Attribute) and cls \
                        and isinstance(sub.value, ast.Name) \
                        and sub.value.id == "self":
                    names.add("%s.%s" % (cls, sub.attr))
                elif isinstance(sub, ast.Name):
                    names.add(sub.id)
            return names & set(defs)
        graph = {key: reached(node, cls) for key, (node, cls) in defs.items()}
        found = set()
        for key, (node, cls) in defs.items():
            for sub in ast.walk(node):
                if not isinstance(sub, ast.Call):
                    continue
                func = sub.func
                called = func.attr if isinstance(func, ast.Attribute) \
                    else getattr(func, "id", "")
                if called not in ("set_timeout", "set_timeout_async") \
                        or not sub.args:
                    continue
                delay = sub.args[1] if len(sub.args) > 1 else None
                if delay is None or (isinstance(delay, ast.Constant)
                                     and delay.value == 0):
                    continue
                seen, stack = set(), list(reached(sub.args[0], cls))
                while stack:
                    here = stack.pop()
                    if here not in seen:
                        seen.add(here)
                        stack.extend(graph.get(here, ()))
                if key in seen:
                    found.add((name, key))
        return found

    def test_no_timer_rearms_itself_beyond_the_named(self):
        found = set()
        for name in _core_files():
            found |= self.rearming(name)
        self.assertEqual(found, self.REARMING)

    def test_the_rearm_pin_sees_a_rearm(self):
        """The pin's own control: keep-pixels' first held flash, which
        re-armed through a helper, and a plain one-shot."""
        source = textwrap.dedent('''
            class Viewer:
                def _arm_flash(self):
                    sublime.set_timeout(lambda: self.clear_flash(1), 1400)
                def clear_flash(self, gen=None):
                    if self.bare(0):
                        return self._arm_flash()
                def once(self):
                    sublime.set_timeout(self.done, 50)
                def done(self):
                    pass
            ''')
        self.assertEqual(self.rearming("x.py", source),
                         {("x.py", "Viewer._arm_flash")})

    def test_no_timer_thread_and_no_poll_in_boot(self):
        for name in ["boot.py"] + _core_files():
            self.assertNotIn("Timer(", _read(name), name)
        tree = _tree("boot.py")
        self.assertFalse([n for n in ast.walk(tree)
                          if isinstance(n, ast.While)
                          and isinstance(n.test, ast.Constant)])
        self.assertNotIn("sleep", _refs(tree))


#: Every piece of module-level state in core/, every name rebound through
#: `global`, and every class-level container of a core class, with what a
#: reload does with it (SUB+ C-5, attack scope S-3(c), X-16): "restart"
#: starts as it does after a restart (the restart path handles it);
#: "constant" is never changed after import; "carried" rides boot.py's
#: hand-over to the next generation. A new one fails here until it is
#: classified.
STATE = {
    "decoys": {"KEY_VERBS": "constant", "_REGEX_META": "constant",
               "_CATEGORY_WITNESS": "constant"},
    # The last status message posted (N5): a new generation has posted
    # nothing, and a copy of the old one's is no longer its to take down.
    "host": {"_LAST_POSTED": "restart",
             # The note panel's record and its showings' tokens (part 2
             # §K): a new generation has shown no note panel.
             "_NOTE_PANELS": "restart", "_NOTE_TOKENS": "restart"},
    "findui": {"Prompt.NAMES": "constant", "Prompt.SETTINGS": "constant",
               "TRACE": "restart", "_ACTIVE": "restart", "_BARS": "restart",
               "_EVIDENCE": "carried", "_FALLBACK": "carried",
               "_FOCUS": "restart", "_OWED": "restart", "_STEP": "constant",
               "_TABS": "restart",
               "_TOGGLE_COMMANDS": "constant", "_TOGGLE_IGNORED": "constant",
               "_TOLD": "carried", "_WIDGETS": "restart",
               "_WINDOWS": "restart", "_vim": "restart"},
    # Find All's panel lists ride the hand-over (C34, L16); what a reload
    # handed this generation waits in _CARRIED for each list's Viewer.
    "matches": {"_LISTS": "carried", "_CARRIED": "carried",
                "_TABS": "carried", "_CARRIED_TABS": "carried",
                # In memory only (v3.12, 4.3, 4.5.2): a reload loses the
                # status message's record, the last list Find All showed,
                # and the one-tab record; the next open then just adds.
                "_TRANSIENTS": "restart", "_OPENED": "restart",
                "_PLACED": "restart", "PAUSED": "constant",
                # A freeze's cause by gone_status's (E10K).
                "_FROZE_BY": "constant"},
    "pdfpane": {"PdfPaneMenuFindCommand.DO": "constant",
                # findpdf's list annotations.
                "ANNOTATIONS": "constant",
                "_SLOT": "restart", "_CHECKING": "restart",
                # The tool map's step 6: a reopen deferred to its save's
                # last post, and a palette path being checked, are lost at a
                # plugin reload (declared X-REOPEN-RELOAD); the pick box's
                # left-out words are constant.
                "_DEFERRED": "restart", "_TOOL_CHECKS": "restart",
                "LEFT_OUT": "constant",
                "_declined": "restart",
                "PdfPaneListener.HOLDS": "constant",
                "_FIND_UNSUPPORTED": "constant", "_FONT_COMMANDS": "constant",
                "_MENU_TARGET": "restart", "_offered_disable": "restart",
                # The take-over (its design 2.2, 2.3): the views taken or
                # refused, the buffers born in a project command, the
                # windows inside one and those whose side bar has the
                # keyboard. A reload starts with none: a closed view is
                # never live, and the next event sets each again.
                "_taken": "restart", "_refused": "restart",
                "_wait_for_load": "restart", "_in_project_command": "restart",
                "_side_bar_has_keys": "restart",
                # R-START (coldstart design 2.1, 2.5): imported at Sublime's
                # start, ended by the first on_init -- a reload imports it
                # False (api_ready); inside PdfPane's own close, set and
                # restored within one call.
                "_at_start": "restart", "_closing_for_us": "restart",
                # Filled at a Close Selected's on_window_command and taken
                # at its post-command, inside one sync command: no reload
                # comes between.
                "_CLOSE_SELECTED": "restart",
                # The page appearance (hue rev3): the selector's rows; the
                # synctex settings the last callback saw.
                "APPEARANCE_ROWS": "constant", "_synctex_seen": "restart"},
    "pdftext": {"TYPOGRAPHIC_LIGATURES": "constant",
                "_AMBIGUOUS_IN_OT1": "constant", "_COMBINING": "constant",
                "_DOTLESS": "constant", "_LIGATURES": "constant",
                "_SIMPLE": "constant",
                # parse-stall round 2's courtesy: the threads a parse steps
                # aside for start as the main thread again, and _tick
                # registers the async one at its first poll; the next check
                # and the hook's object count start afresh.
                "_DEFER_TO": "restart", "_next_check": "restart",
                "_objects_left": "restart"},
    "clipboard": {"_OURS": "restart", "LINUX_TOOLS": "constant"},
    # The better undo (design rev 4): the composer's tables and the absent
    # file state, read only.
    "history": {"ABSENT": "constant", "EFFECT_CLAUSES": "constant",
                "HEADS": "constant", "HINTS": "constant",
                "HOVER_HEADS": "constant", "ORPHAN_CAUSES": "constant",
                "REDO_NOTE_CLAUSES": "constant",
                "RELINK_CAUSES": "constant"},
    # The find line's count wording (count design rev 2, section 2).
    "listing": {"_COUNT_FORMS": "constant", "_CAP_NOTES": "constant"},
    # The keys a line names (core/keys.py): the one table, read only.
    "keys": {"_NAMES": "constant"},
    "printing": {"READER_STATE": "constant", "_instance": "restart",
                 "_job": "restart", "_last_stamp": "restart",
                 "_running_folder": "restart"},
    "printout": {"BYTES_PER_PIXEL": "constant"},
    "renderer": {"PopplerBackend._DRAW_FLAGS": "constant",
                 "_CANDIDATE_DIRS": "constant", "_MUPDF_TOOLS": "constant",
                 "_POPPLER_PRINT_TOOLS": "constant",
                 "_POPPLER_TOOLS": "constant",
                 # F.10's names of W2's statuses (_status_said), read only.
                 "STATUS_NAMES": "constant",
                 "_VERSION_PATTERNS": "constant", "_exiting": "restart",
                 "_scratch": "restart",
                 # The exit's start gate (E1): a new generation's is open.
                 "_unresumed": "restart", "_gate_closed": "restart",
                 # R-READ-END: the readers in flight, and the exit's end of
                 # them; a new generation's Viewers read afresh.
                 "_LIVE_READERS": "restart", "_readers_over": "restart",
                 # R-TOOLGONE (b)'s launch observer: the generation's
                 # viewer sets it at its import.
                 "LAUNCH_OBSERVERS": "restart",
                 # The Windows walk's fallback said once (xplat-fix part 2,
                 # section W): a new generation says its first again.
                 "_walk_fell_back": "restart",
                 # WSL's default distribution as last asked (F15): a
                 # cache, asked again after a reload.
                 },
    "savenet": {"FOUND": "constant", "REMEDIES": "constant",
                "TARGET_REMEDIES": "constant", "SAVE_AS_SAID": "constant",
                "KEPT_HOLDS": "constant"},
    # Rule R's caches: a version's facts, read again after a reload.
    "synctex": {"AGE_HEDGE": "constant", "_facts": "restart",
                "_receipts": "restart",
                # The reads in flight (single flight per version, findpdf
                # 3.2): a new generation's readers start their own.
                "_flights": "restart"},
    # findpdf (design rev 3.1): the store's memory is read again from its
    # file, the looks and their waiting presses are this generation's,
    # and a retired generation posts nothing.
    "findpdf": {"_CHOICES": "restart", "_TEX": "restart",
                "_RETIRED": "restart"},
    "viewer": {"CLOSED": "carried", "DARK_PAPER_BANDS": "constant",
               # What save_places writes besides the places: findpdf's
               # touches, registered at that generation's import.
               "PLACES_HOOKS": "restart",
               # The better undo: a password PDF's history for an heir of
               # this process (taken at its first load), and an empty run's
               # `sent`.
               "_HEIR_MEMORY": "restart", "_NOTHING_SENT": "constant",
               # The text commands PdfPane runs on its own views: never
               # his action, so they leave the undo bubble (8.4).
               "_OWN_COMMANDS": "constant",
               # The page appearance (hue rev3): a new generation starts
               # with no preview, says an old key and an unknown value once
               # again, and reads the choice afresh; `_confirmed` is Enter's
               # mark between confirm() and run() (hue rev4, L10).
               "_previewed": "restart",
               "_seen_choice": "restart", "_said_appearance": "restart",
               "_said_old_keys": "restart", "_confirmed": "restart",
               "OWN_WRITE_LEAVES": "constant",
               "LIGHT_PAPER_BANDS": "constant",
               "SAVES": "restart", "_ROUTE": "restart",
               # The read numbers (one counter for every Viewer, so a note
               # panel's stamp compares in an heir's): a reload starts the
               # Viewers and the buffers' panels (_PANELS) afresh, and the
               # counter with them.
               "_ANNOTS_READS": "restart",
               "_COPY_SLOT": "restart", "_COPY_TOKENS": "restart",
               "VIEWERS": "restart", "VIEW_SETTINGS": "constant",
               "_PANELS": "restart", "_SHARED": "restart",
               # The views inside their move bracket (drag-adopt): a reload
               # inside a 16-126 ms bracket starts empty, as a restart does.
               "MOVING": "restart",
               # His page_gap / page_title_size as drawn: read again at
               # every plugin_loaded (header_from_settings).
               "_HEADER": "restart", "_HEADER_SAID": "restart",
               # His two settings themselves, clamped, each Viewer's own
               # pair drawn from them at its scale (077 rev 4).
               "_HEADER_SET": "restart",
               # The tick's settings as last read (#4's C1): emptied at
               # every change of them, read again at the next use.
               "_TICK_SETTINGS": "restart",
               "_backend": "carried", "_backend_error": "restart",
               "_discovery_key": "carried", "_discovery_started": "carried",
               # What discovery said beside its backend, published with it
               # and carried with it (tool trouble, R3-3).
               "_tool_trouble": "carried", "_published_key": "carried",
               "_looked_at": "carried", "_mutool_why": "carried",
               "_bar_trouble": "carried",
               # The tool map: this system's share answer, its verdicts and
               # the default distribution its cross step named, carried
               # with its backend; each WSL distribution's location, carried
               # (carry_backend); the map lines said once; the maps' names.
               "_share": "carried", "_verdicts": "carried",
               "_cross_distro": "carried", "_LOCATIONS": "carried",
               # The tool map's step 6: R-PICK's runs and its waiting picks
               # start afresh at a plugin reload (a box owed then is not
               # shown: declared X-PICK-RELOAD); R-TOOLGONE's launches are
               # seen again by the next launch, and the pre's stat.
               "_run_gen": "restart", "_published_gen": "restart",
               "_PICKS": "restart", "_LAUNCHES_GONE": "restart",
               "_MAP_SAID": "restart", "MAP_SETTINGS": "constant",
               # R-BOX (the tool map's step 5): the boxes waiting for their
               # moment (a reload's new Viewers want theirs again at their
               # landings, unless noted); the noted keys, read again from
               # the note file; this session's never-noted boxes (a plugin
               # reload forgets them: X-BOX-RELOAD); read_scale's user32,
               # loaded again; lines said once.
               "_BOX_PENDING": "restart", "_NOTED": "restart",
               "_SAID_THIS_SESSION": "restart", "_NOTE_SAID": "restart",
               "_USER32": "restart",
               # Preferences' ui_scale (077): read once per plugin load,
               # since Sublime applies it only at a start.
               "_UI_SCALE": "restart",
               # An asleep Viewer's backend before its location answered:
               # no tools, ever.
               "_Unanswered.tools": "constant",
               "_discovery_waiters": "restart", "_failed_at": "carried",
               # A kept tab's remedy, beside _failed_at (unverified-design 6).
               "_kept_remedy": "carried",
               "_hidden_panels": "restart", "_locked": "carried",
               # A posted "checking" copy to follow (N2): a reload ends
               # every check (heal_checking), so a new one starts empty.
               "_CHECKING_COPIED": "restart",
               "_places": "restart", "_places_dirty": "restart",
               "_CACHE_SAID": "restart",
               "_reading": "carried", "_scheme_candidate": "restart",
               "_scheme_checked": "restart", "_scheme_fired": "restart",
               "_scheme_foreign": "restart", "_scheme_gen": "restart",
               "_scheme_given_up": "restart", "_scheme_listed": "restart",
               "_scheme_read_lately": "restart", "_scheme_said": "restart",
               "_scheme_setting": "restart", "_scheme_settled": "restart",
               "_scheme_waiting": "restart", "_scheme_woken": "restart",
               "_scheme_worn": "restart",
               "_synctex_probed": "restart", "_synctex_spec": "restart",
               # The probe's failure and its guard (find-all v3.15): a
               # reload probes afresh.
               "_synctex_failed": "restart", "_synctex_probing": "restart",
               "_synctex_gen": "restart",
               "_synctex_last": "restart", "_synctex_refused": "restart",
               "_synctex_key": "restart",
               "_ticking": "restart", "_tried": "carried",
               # #4's S at the tick before (P1's leaving tick): a reload
               # starts empty, and its new places are unlaid (P2).
               "_seen_before": "restart",
               "_carried": "restart", "_tried_before": "restart",
               "_viewed_before": "restart",
               # The declined-reload rule's asks (1.5): the async thread's
               # id is read again at its first *_async event; the pending
               # asks cross in their view-setting mirror (V9-4).
               "_ASYNC": "restart",
               # Call 20's u_owed: a reload drops it, and the next U is his
               # (at most one ask more). Call 21's held views: put back at
               # plugin_loaded from what each view kept (SOFL_HELD).
               "U_OWED": "restart", "SOFL_VIEWS": "restart",
               # review4 E4: a generation's own unload under its box.
               "_UNLOADED": "restart",
               # Find All's lists waiting for a clone's Viewer: one
               # on_pre_close to the heir's load (3b carries the Lists).
               "_LIST_HEIRS": "restart",
               # L-1's lines for a tab with no loaded document.
               "NOT_READY": "constant",
               # A forward search's line on its .tex: erased at the stop,
               # nothing crosses.
               "_FORWARD": "restart", "_forward_gen": "restart"},
}


def _method_source(name, cls, method):
    """The source of `cls.method` in core/`name`."""
    text = _read(name)
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.ClassDef) and node.name == cls:
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name == method:
                    return ast.get_source_segment(text, item)
    raise AssertionError("no %s.%s in %s" % (cls, method, name))


class TestTheDotIsOnePredicate(unittest.TestCase):
    """The better undo (design rev 4, 4.1-4.2): the dot is wants_dot, on
    the small key every change writes; every save gate asks it but the
    reload gate (B1)."""

    def functions_with(self, name, needle):
        """The functions of core/`name` whose own lines (not a nested
        function's) hold `needle`."""
        text = _read(name)
        lines = text.split("\n")
        owner = {}
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.FunctionDef):
                for line in range(node.lineno, node.end_lineno + 1):
                    # The innermost function wins: walk is breadth-first.
                    owner[line] = node.name
        return {owner.get(i + 1) for i, line in enumerate(lines)
                if needle in line and not line.lstrip().startswith("#")}

    def test_a_keyed_tab_is_made_dirty_only_at_show_dot_and_the_key_sites(
            self):
        """set_scratch(False) on a keyed tab: K0 (keep_marked_dirty, which
        Viewer.show_dot calls) and the put-back's repair (keep_dirty); in
        pdfpane.py only Sublime's own binary view, which is not a PdfPane
        tab (4.2); and a Report a bug tab at its first edit, which is no
        keyed tab either (status-report rev 3.1, N1)."""
        self.assertEqual(self.functions_with("viewer.py",
                                             "set_scratch(False)"),
                         {"show_dot", "keep_dirty", "keep_marked_dirty"})
        self.assertEqual(self.functions_with("pdfpane.py",
                                             "set_scratch(False)"),
                         {"closed", "_report_typed_in"})
        self.assertIn("keep_marked_dirty(self.view)",
                      _method_source("viewer.py", "Viewer", "show_dot"))

    def test_both_save_gates_read_the_same_predicate(self):
        """The refuse command runs `save` when the dot is wanted, and the
        hook stands aside for exactly that, so the command's save is never
        refused back into itself (4.4)."""
        command = _method_source("pdfpane.py", "PdfPaneRefuseSaveCommand",
                                 "run")
        hook = _method_source("pdfpane.py", "PdfPaneListener",
                              "_refuse_save")
        self.assertIn("V.wants_dot(view)", command)
        self.assertIn("V.wants_dot(view)", hook)

    def test_the_reload_gate_stays_on_pending_marks(self):
        asks = _method_source("viewer.py", "Viewer", "asks_first")
        self.assertIn("unwritten(self.view)", asks)
        self.assertNotIn("wants_dot", asks.split('"""')[-1])


class TestEveryStateIsClassified(unittest.TestCase):

    MUTABLE_CALLS = ("dict", "list", "set", "defaultdict", "OrderedDict",
                     "deque", "Counter", "count")

    def found(self, name):
        tree = _tree(name)
        names = set()

        def visit(body, cls=None):
            for node in body:
                if isinstance(node, (ast.Assign, ast.AnnAssign)):
                    value = node.value
                    mutable = isinstance(value, (
                        ast.Dict, ast.List, ast.Set, ast.DictComp,
                        ast.ListComp, ast.SetComp)) or (
                        isinstance(value, ast.Call) and getattr(
                            value.func, "id", getattr(value.func, "attr", ""))
                        in self.MUTABLE_CALLS)
                    targets = (node.targets if isinstance(node, ast.Assign)
                               else [node.target])
                    for target in targets:
                        if mutable and isinstance(target, ast.Name):
                            names.add((cls + "." if cls else "") + target.id)
                elif isinstance(node, (ast.If, ast.Try, ast.With)):
                    visit(node.body, cls)
                    for handler in getattr(node, "handlers", []):
                        visit(handler.body, cls)
                    visit(getattr(node, "orelse", []), cls)
                    visit(getattr(node, "finalbody", []), cls)
                elif isinstance(node, ast.ClassDef):
                    visit(node.body, node.name)
        visit(tree.body)
        for node in ast.walk(tree):
            if isinstance(node, ast.Global):
                names.update(node.names)
            # The tool map: a module global written through a property
            # (viewer._module_slot, the native location's state) is module
            # state as a `global` statement's is.
            if isinstance(node, ast.Call) \
                    and getattr(node.func, "id", "") == "_module_slot" \
                    and node.args and isinstance(node.args[0], ast.Constant):
                names.add(node.args[0].value)
        return names

    def test_every_module_state_is_classified(self):
        for name in _core_files():
            have = self.found(name)
            listed = set(STATE.get(name[:-3], {}))
            self.assertEqual(sorted(have - listed), [],
                             "%s: state that no row of STATE classifies"
                             % name)
            self.assertEqual(sorted(listed - have), [],
                             "%s: STATE rows for state that is gone" % name)
        kinds = {kind for rows in STATE.values() for kind in rows.values()}
        self.assertLessEqual(kinds, {"restart", "constant", "carried"})

    def test_the_scan_sees_a_class_level_container(self):
        self.assertIn("PdfPaneMenuFindCommand.DO", self.found("pdfpane.py"))


class TestTheMarkAndTheDetach(unittest.TestCase):
    """SUB+ step 2: the open-save mark (S-1, S-2), the detach that leaves a
    marked buffer named (D-1', S-3), the give back (D-2', D-3), and the
    rebuild that leaves a saving buffer alone (D-4'')."""

    @staticmethod
    def constants(name):
        return {t.id: node.value for node in _tree(name).body
                if isinstance(node, ast.Assign)
                for t in node.targets if isinstance(t, ast.Name)}

    def test_boot_and_core_name_the_same_things(self):
        """boot.py runs with no core, so it holds its own copies; core
        cannot import boot (G-4). Pinned equal, one spelling each."""
        boot = self.constants("boot.py")
        viewer = self.constants("viewer.py")
        for name in ("DETACHED", "CAPTION_MARK", "SAVE_OPEN",
                     "PROCESS_TOKEN", "PHANTOM_KEY"):
            self.assertEqual(ast.literal_eval(boot[name]),
                             ast.literal_eval(viewer[name]), name)
        savenet = self.constants("savenet.py")
        for name in ("PDF_HEAD", "REFUSAL_FOLDER", "REFUSAL_LEAF",
                     "DECOY_PREFIX", "COPY_PREFIX"):
            self.assertEqual(ast.literal_eval(boot[name]),
                             ast.literal_eval(savenet[name]), name)

    def test_a_mark_is_two_or_three_strings_of_this_process_or_none(self):
        """F19 (b), as A''' amends it: [process, generation] or [process,
        generation, resting name]; anything else in the setting is no mark,
        and is erased where it is read -- in core and in boot alike. The
        test is one `and` of exactly these four, the process the last
        (review 2 R2-1: a `... or True` once passed a substring pin)."""
        for name, fn, token in (("viewer.py", "save_mark", "process_token()"),
                                ("boot.py", "_marked", "token")):
            node = _defs(_tree(name))[fn]
            tests = [sub.test for sub in ast.walk(node)
                     if isinstance(sub, ast.If)
                     and "type(mark) is list" in ast.unparse(sub.test)]
            self.assertEqual(len(tests), 1, name)
            self.assertIsInstance(tests[0], ast.BoolOp, name)
            self.assertIsInstance(tests[0].op, ast.And, name)
            self.assertEqual([ast.unparse(v) for v in tests[0].values], [
                "type(mark) is list", "len(mark) in (2, 3)",
                "all((type(part) is str for part in mark))",
                "mark[0] == %s" % token], name)
            self.assertIn("settings.erase(SAVE_OPEN)", _code(node), name)

    def test_the_post_finds_its_views_inside_a_try(self):
        """Review 2 R2-4: _attach_skipped's enumeration of the open views
        raising ends that step only, never the post after it."""
        node = _defs(_tree("pdfpane.py"))["PdfPaneListener._attach_skipped"]
        tries = [sub for sub in node.body if isinstance(sub, ast.Try)]
        self.assertTrue(any("open_now = " in ast.unparse(t.body[0])
                            for t in tries))

    def test_the_process_token_is_made_at_first_use(self):
        """F19 (d): never at an import (L-8; an import that fails is
        discarded), on Sublime's own sublime_plugin module."""
        for name in ("viewer.py", "boot.py"):
            tree = _tree(name)
            made = [node for node in ast.walk(tree)
                    if isinstance(node, ast.Call)
                    and ast.unparse(node.func).endswith(".setdefault")
                    and node.args and ast.unparse(node.args[0])
                    == "PROCESS_TOKEN"]
            self.assertTrue(made, name)
            inside = {id(n) for fn in _functions(tree) for n in ast.walk(fn)}
            for node in made:
                self.assertIn(id(node), inside, name)
                self.assertIn("sublime_plugin.__dict__",
                              ast.unparse(node.func))

    def test_the_mark_is_set_where_the_record_is_made(self):
        """S-1: at the record's first pre, in a try of its own, outside
        G4's try (the save's work)."""
        opened = self.PDFPANE["PdfPaneListener._open"]
        made = [node for node in ast.walk(opened) if isinstance(node, ast.If)
                and ast.unparse(node.test) == "gap is None"]
        self.assertEqual(len(made), 1)
        tries = [node for node in made[0].body if isinstance(node, ast.Try)]
        self.assertEqual([ast.unparse(x) for x in tries[0].body],
                         ["V.mark_save_open(view)"])
        self.assertTrue(tries[0].handlers)
        self.assertNotIn("mark_save_open",
                         _code(self.PDFPANE["PdfPaneListener._pre_save"]))

    def test_an_heir_takes_the_mark(self):
        self.assertIn("SAVE_OPEN", _refs(self.VIEWER["_give_keys"]))

    def test_nothing_retargets_a_saving_or_detached_tab(self):
        """D-4'': prepare_view's retarget waits for the save's post, and
        leaves a detached tab to boot.py's give back; rebuild_views passes
        a saving buffer by."""
        prepare = _code(self.VIEWER["prepare_view"])
        self.assertIn("and (not saving(view)) and (not s.get(DETACHED))",
                      prepare)
        self.assertLess(prepare.index("not saving(view)"),
                        prepare.index("view.retarget(path)"))
        self.assertIn("give_back_caption(view)", prepare)
        rebuild = _code(self.VIEWER["rebuild_views"])
        self.assertLess(rebuild.index("saving(view)"),
                        rebuild.index("_rebuild_one(view"))

    def test_the_detach_reaches_every_tab_and_leaves_a_marked_one_named(self):
        """D-1''': every view of every window, by buffer; an open save
        (M-1) decided before any retarget, which leaves it named."""
        boot = _defs(_tree("boot.py"))
        self.assertIn("include_transient=True", _code(boot["_groups"]))
        self.assertIn("view.buffer_id()", _code(boot["_groups"]))
        detach = _code(boot["_detach_group"])
        self.assertLess(detach.index("_facts(views)"),
                        detach.index("if saving:"))
        self.assertLess(detach.index("if saving:"),
                        detach.index("through.retarget('')"))

    def test_a_nameless_buffer_gets_the_caption_and_plain_text(self):
        """D-1''' step 3 (F-G): the branch for no name, which marks and
        retargets nothing, ends where every buffer ends: the off caption
        and Plain Text on every view."""
        node = _defs(_tree("boot.py"))["_detach_group"]
        tail = [ast.unparse(x) for x in node.body[-2:]]
        self.assertEqual(tail, [
            "_each(views, lambda view: caption_if_nameless(view, caption))",
            "_to_plain_text(views)"])
        named = [x for x in node.body if isinstance(x, ast.If)
                 and ast.unparse(x.test) == "name is not None"]
        self.assertEqual(len(named), 1)

    def test_s5_prime_rests_a_stuck_view_with_no_record(self):
        """S-5' (B44): its own loop, after the records' marks; only a stuck,
        named view with no record, at its PDF or a missing file and not at
        its resting place; one try per view, the name read again, S2's
        line."""
        park = self.PDFPANE["_leave_open_saves"]
        self.assertEqual(ast.unparse(park.body[-1]), "_rest_stuck_views()")
        rest = _code(self.PDFPANE["_rest_stuck_views"])
        order = [rest.index(part) for part in (
            "if view.buffer_id() in V.SAVES or not V.stuck(view):",
            "if name is None:", "place = V.resting_place(view)",
            "savenet.names_the_pdf(name, pdf) != 'not'",
            "if not at_pdf and os.path.exists(name):",
            "view.retarget(place)", "if view.file_name() != place:")]
        self.assertEqual(order, sorted(order))
        loop = next(n for n in ast.walk(self.PDFPANE["_rest_stuck_views"])
                    if isinstance(n, ast.For) and ast.unparse(n.target)
                    == "view")
        self.assertIsInstance(loop.body[0], ast.Try)
        self.assertEqual(len(loop.body), 1)
        self.assertIn("do not save it until PdfPane runs again", rest)

    def test_the_unload_marks_and_retargets_no_record(self):
        """First in pdfpane's plugin_unloaded, which every unload runs,
        vouched or not: the records' marks. S-9's 15b park is gone with 15b
        (F1-ii): no retarget of a view with a record (K-2), no caption."""
        unloaded = self.PDFPANE["plugin_unloaded"]
        first = unloaded.body[0]
        self.assertIsInstance(first, ast.Try)
        self.assertEqual([ast.unparse(x) for x in first.body],
                         ["_leave_open_saves()"])
        park = _code(self.PDFPANE["_leave_open_saves"])
        self.assertNotIn("retarget", park)
        self.assertNotIn("not gap.holds", park)
        self.assertNotIn("caption", park.lower())

    def test_k_cap(self):
        """K-CAP, his rule: set_name only on a view with no file name, through
        caption_if_nameless (boot.py's copy is pinned equal), a name that
        cannot be read counted as named; no set_name( anywhere else but a
        new_file view's own naming and the two landed captions at the post
        (name_tab, the Save As adopt: K2 measured no file state lost there,
        and they are load-bearing). give_back_caption goes through it;
        prepare_view gives the caption back before its retarget test."""
        viewer = _defs(_tree("viewer.py"))
        self.assertEqual([ast.unparse(n) for n in
                          _statements(viewer["caption_if_nameless"])], [
            "try:\n    if view.file_name() is not None:\n        return False"
            "\nexcept Exception:\n    return False",
            "view.set_name(text)", "return True"])
        allowed = {("boot.py", "caption_if_nameless"),
                   ("viewer.py", "caption_if_nameless"),
                   ("viewer.py", "_new_tab"),
                   # K-CAP's measured exception, at the post (K2).
                   ("viewer.py", "name_tab"),
                   ("viewer.py", "Viewer.flush_pending"),
                   ("pdfpane.py", "PdfPaneExtractTextCommand._show"),
                   # Report a bug's new tab (status-report rev 3.1, 2).
                   ("pdfpane.py", "PdfPaneReportBugCommand.run"),
                   }
        found = set()
        for name in ["boot.py"] + _core_files():
            def walk(node, stack):
                for child in ast.iter_child_nodes(node):
                    if isinstance(child, (ast.FunctionDef, ast.ClassDef)):
                        walk(child, stack + [child.name])
                        continue
                    if isinstance(child, ast.Call) and isinstance(
                            child.func, ast.Attribute) \
                            and child.func.attr == "set_name":
                        found.add((name, ".".join(stack)))
                    walk(child, stack)
            walk(_tree(name), [])
        self.assertEqual(found, allowed, found ^ allowed)
        self.assertIn("caption_if_nameless(view, os.path.basename(path))",
                      _code(viewer["give_back_caption"]))
        # The landed captions, each before its retarget.
        tab = _code(viewer["name_tab"])
        self.assertLess(tab.index("view.set_name(name)"),
                        tab.index("view.retarget(path)"))
        adopt = _code(viewer["Viewer.flush_pending"])
        self.assertLess(adopt.index("self.view.set_name(os.path.basename(into))"),
                        adopt.index("self.view.retarget(into)"))
        prepare = _code(viewer["prepare_view"])
        self.assertLess(prepare.index("give_back_caption(view)"),
                        prepare.index("name = view.file_name()"))
        # K7: D-3''s trailing caption give back stays, through the helper.
        self.assertIn("_each(views, _core.viewer.give_back_caption)",
                      _code(_defs(_tree("boot.py"))["_give_back_group"]))

    def test_the_resting_name_is_the_ledgers_and_written_first(self):
        """A''': at every unload, the resting name from this generation's
        own record, on every view; file_name() exactly for a held save, the
        decoy for a diverted one, REFUSAL for anything else."""
        park = _code(self.PDFPANE["_leave_open_saves"])
        self.assertIn("V.rest_mark(view, _resting_name(view, gap))", park)
        resting = [ast.unparse(n) for n in
                   _statements(self.PDFPANE["_resting_name"])]
        self.assertEqual(resting, [
            "if gap.kind == 'held' and gap.holds:\n    return view.file_name() or "
            "PdfPaneListener.REFUSAL",
            "if gap.kind == 'diverted' and gap.decoy:\n    return gap.decoy",
            "return PdfPaneListener.REFUSAL"])
        self.assertIn("for other in buffer_views(view):",
                      _code(self.VIEWER["rest_mark"]))

    @classmethod
    def setUpClass(cls):
        cls.PDFPANE = _defs(_tree("pdfpane.py"))
        cls.VIEWER = _defs(_tree("viewer.py"))


class TestTheSkippedViewsAreAttachedAtThePost(unittest.TestCase):
    """D-4''': rebuild_views records the views it passes by while their
    buffer saves; the record's last post attaches exactly those, after the
    finish, and never for a stopped generation."""

    def test_only_the_saving_branch_records(self):
        writes = []
        for name in _core_files():
            for fn in _functions(_tree(name)):
                for node in ast.walk(fn):
                    if isinstance(node, ast.Call) and ast.unparse(
                            node.func).endswith(".skipped.append"):
                        writes.append((name, fn.name))
                    if isinstance(node, ast.Assign) and any(
                            ast.unparse(t).endswith(".skipped")
                            for t in node.targets):
                        writes.append((name, fn.name, ast.unparse(node)))
        self.assertEqual(sorted(writes), [
            ("pdfpane.py", "__init__", "self.skipped = []"),
            ("viewer.py", "rebuild_views")])
        rebuild = _defs(_tree("viewer.py"))["rebuild_views"]
        branch = [node for node in ast.walk(rebuild)
                  if isinstance(node, ast.If)
                  and "saving(view)" in ast.unparse(node.test)]
        self.assertEqual(len(branch), 1)
        self.assertIn(".skipped.append(view.id())",
                      ast.unparse(branch[0].body[0]))
        loading = [node for node in ast.walk(rebuild)
                   if isinstance(node, ast.If)
                   and "is_loading()" in ast.unparse(node.test)]
        self.assertNotIn("skipped", ast.unparse(loading[0]))

    def test_the_post_attaches_after_the_finally(self):
        pdfpane = _defs(_tree("pdfpane.py"))
        post = pdfpane["PdfPaneListener.on_post_save"]
        lines = [ast.unparse(s) for s in post.body]
        finally_at = [i for i, s in enumerate(post.body)
                      if isinstance(s, ast.Try) and s.finalbody]
        self.assertEqual(len(finally_at), 1)
        attach_at = lines.index("self._attach_skipped(gap)")
        self.assertEqual(attach_at, finally_at[0] + 1)
        callers = {name for name, node in pdfpane.items()
                   if "_attach_skipped" in _refs(node)}
        self.assertEqual(callers, {"PdfPaneListener.on_post_save"})
        body = _code(pdfpane["PdfPaneListener._attach_skipped"])
        self.assertIn("V._rebuild_one(view)", body)
        self.assertIn("view_id == adopted", body)

    def test_its_first_statement_is_the_retired_test(self):
        node = _defs(_tree("pdfpane.py"))["PdfPaneListener._attach_skipped"]
        first = [s for s in node.body if not (
            isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))][0]
        self.assertEqual(ast.unparse(first), "if sublime.retired:\n    return")


def _copy_code(node):
    """A function's code as its copy must equal it: the docstring gone, and
    `savenet.x` read as `x` (boot.py holds savenet's names as its own)."""
    node = ast.parse(ast.unparse(node)).body[0]
    if node.body and isinstance(node.body[0], ast.Expr) \
            and isinstance(node.body[0].value, ast.Constant):
        node.body = node.body[1:]

    class Bare(ast.NodeTransformer):
        def visit_Attribute(self, sub):
            if isinstance(sub.value, ast.Name) and sub.value.id == "savenet":
                return ast.Name(id=sub.attr, ctx=sub.ctx)
            return self.generic_visit(sub)
    return ast.dump(Bare().visit(node))


class TestBootsCopiesAreTheGuards(unittest.TestCase):
    """M-1 and D-2' (attack-d1 F-A, F-F): with no core, boot.py answers as
    the save guard would, by copies of its tests, pinned equal here."""

    COPIES = {"fold_case": "savenet.py", "names_a_decoy": "savenet.py",
              "names_the_refusal": "savenet.py",
              "has_pdf_header": "savenet.py", "is_pdf_file": "savenet.py",
              "ours_by_content": "viewer.py", "_pdf_bytes_in": "viewer.py",
              "give_back_name": "pdfpane.py",
              "caption_if_nameless": "viewer.py"}

    def test_the_copies_equal_the_originals(self):
        boot = _defs(_tree("boot.py"))
        for name, home in sorted(self.COPIES.items()):
            self.assertEqual(_copy_code(boot[name]),
                             _copy_code(_defs(_tree(home))[name]), name)

    def test_the_live_core_is_asked_by_its_ledger(self):
        """M-1 with a live core: its pdfpane_buffer, and its ledger (or a
        dead generation's mark), never the mark alone."""
        facts = _code(_defs(_tree("pdfpane.py"))["buffer_facts"])
        self.assertIn("V.pdfpane_buffer(view)", facts)
        self.assertIn("V.saving(views[0]) or V.stuck(views[0])", facts)
        self.assertNotIn("save_mark", facts)
        boot = _code(_defs(_tree("boot.py"))["_facts"])
        self.assertIn("_core.pdfpane.buffer_facts(views)", boot)

    def test_the_give_back_names_before_it_retargets(self):
        """D-3''' in name_tab's order (the caption, then the name), and the
        marks erased only once the buffer is named again."""
        code = _code(_defs(_tree("boot.py"))["_give_back_group"])
        self.assertLess(code.index("caption_if_nameless(view, '')"),
                        code.index("owner.retarget(name)"))
        # K6: only a buffer nameless or named at its record is retargeted;
        # one saved as another file while off keeps it, its records gone.
        self.assertLess(code.index("if now is not None and now != name:"),
                        code.index("caption_if_nameless(view, '')"))
        self.assertLess(code.index("owner.file_name() == name"),
                        code.rindex("view.settings().erase(DETACHED)"))


class TestTheSurvivorWaitsForTheRead(unittest.TestCase):
    """C0a (A14): a view being read reads as ours_by_content's page lines
    (NO-HEX (f)), and is not adopted at an event; the save guard, which
    shares that test, keeps its reach."""

    VIEWER = _defs(_tree("viewer.py"))

    def test_the_read_is_tested_before_the_content(self):
        code = _code(self.VIEWER["adopt_survivor"])
        self.assertLess(code.index("view.is_loading()"),
                        code.index("ours_by_content(view)"))

    def test_the_guard_does_not_wait(self):
        for guard in ("ours_by_content", "pdfpane_buffer"):
            self.assertNotIn("is_loading", _refs(self.VIEWER[guard]))

    def test_the_line_claims_nothing_about_a_closed_tab(self):
        code = _code(self.VIEWER["adopt"])
        self.assertIn("is open in this tab now", code)
        self.assertNotIn("without a word", code)


class TestColdStart(unittest.TestCase):
    """R-START (~/.claude-scratch/pdfpane/coldstart/design.md rev 2.1): a
    PDF Sublime read before PdfPane loaded is taken at the start's on_init.
    W-1 ... W-10 of its section 8."""

    PANE = _defs(_tree("pdfpane.py"))
    VIEWER = _defs(_tree("viewer.py"))

    def _module_assign(self, name):
        for node in _tree("pdfpane.py").body:
            if isinstance(node, ast.Assign) and any(
                    isinstance(t, ast.Name) and t.id == name
                    for t in node.targets):
                return ast.unparse(node.value)
        return None

    def test_w1_the_start_is_an_import_before_api_ready(self):
        self.assertEqual(self._module_assign("_at_start"),
                         "not getattr(sublime_plugin, 'api_ready', True)")
        self.assertEqual(self._module_assign("_closing_for_us"), "False")

    def test_w2_on_init_only_hands_the_views_on(self):
        hook = self.PANE["PdfPaneListener.on_init"]
        self.assertEqual(_code(hook), "start_claims(views)")

    def test_w5_start_claims_once_sorted_and_posted(self):
        code = _code(self.PANE["start_claims"])
        at = [code.index(step) for step in (
            "if not _at_start or too_old():", "_at_start = False",
            "pdfs.sort(", "_in_front(view, view.window())",
            "V.in_sight(view)",
            "sublime.set_timeout(lambda view=view: claim(view, 'start'), 0)")]
        self.assertEqual(at, sorted(at))
        # Posted, never claimed inline.
        self.assertEqual(code.count("claim("), 1)
        self.assertIn("global _at_start", code)
        # One notion of "in front" (check-2 #3): no second _in_front.
        defined = [node.name for node in _functions(_tree("pdfpane.py"))
                   if node.name == "_in_front"]
        self.assertEqual(defined, ["_in_front"])

    def test_w4_m3_on_activation_before_the_promotion_only(self):
        code = _code(self.PANE["PdfPaneListener.on_activated"])
        self.assertLess(code.index("carry_declined(view)"),
                        code.index("preview_made_tab(view)"))
        self.assertNotIn("carry_declined",
                         _refs(self.PANE["PdfPaneListener.on_clone"]))
        sites = [name for name, node in self.PANE.items()
                 if "carry_declined" in _refs(node)]
        self.assertEqual(sites, ["PdfPaneListener.on_activated"])
        carry = _code(self.PANE["carry_declined"])
        self.assertLess(carry.index("get('pdf_pane_path')"),
                        carry.index("V.buffer_views(view)"))

    def test_w6_the_take_marks_and_attaches_by_attach_taken(self):
        code = _code(self.PANE["take_over"])
        self.assertIn("if keys is None:\n        new.settings().set(V.TAKEN, "
                      "True)", code)
        self.assertLess(code.index("new.settings().set(V.TAKEN, True)"),
                        code.index("V.prepare_view(new, path)"))
        self.assertLess(code.index("if restored and V._sleeps(new):"),
                        code.index("V.with_backend_for(path, lambda: "
                                   "attach_taken(new, password))"))
        self.assertIn("V.attach(new, password, on_error=_adoption_failed, "
                      "restored=True)", code)
        taken = _code(self.PANE["attach_taken"])
        at = [taken.index(step) for step in (
            "V.live(view)", "view.settings().get('pdf_pane_path')",
            "V.backend_for(path) is None", "_give_back(view, path",
            "V.report_no_backend(path)", "offer_disable_auto_open(",
            "V.attach(view, password, on_error=_adoption_failed, "
            "restored=restored, sleep=False)")]
        self.assertEqual(at, sorted(at))

    def test_w7_the_close_bracket(self):
        for name in ("take_over", "to_sublime"):
            self.assertIn("with _our_close():\n    view.close(closed)",
                          _code(self.PANE[name]), name)
        bracket = _code(self.PANE["_our_close"])
        at = [bracket.index(step) for step in (
            "was = _closing_for_us", "_closing_for_us = True", "yield",
            "_closing_for_us = was")]
        self.assertEqual(at, sorted(at))
        self.assertNotIn("_closing_for_us = False", bracket)
        activated = _code(self.PANE["PdfPaneListener.on_activated"])
        self.assertIn("if not _closing_for_us:\n    V.wake_buffer(view, "
                      "'activated', by_him=True)", activated)

    def test_w6b_the_take_records_the_identity(self):
        """F3: a never-landed tab's rename is followed (follow_rename reads
        pdf_pane_identity): the take records it with its mark."""
        code = _code(self.PANE["take_over"])
        self.assertLess(code.index("new.settings().set(V.TAKEN, True)"),
                        code.index("'pdf_pane_identity'"))
        self.assertIn("savenet.identity(os.stat(path))", code)

    def test_w8_a_taken_tab_wakes_and_rebuilds_by_the_take(self):
        woken = _code(self.VIEWER["Viewer._woken"])
        self.assertIn("taken(self.view, restored=self.restored and "
                      "(not by_him))", woken)
        self.assertIn("taken(view, restored=True)",
                      _code(self.VIEWER["_attach_rebuilt"]))
        self.assertLess(woken.index("_taken_attach(self.view)"),
                        woken.index("attach(self.view, on_error=_kept"))
        for name in ("_rebuild_one", "_rebuild_waited"):
            code = _code(self.VIEWER[name])
            self.assertIn("_attach_rebuilt(view)", code, name)
            self.assertNotIn("on_error=_open_failed", code, name)
        rebuilt = _code(self.VIEWER["_attach_rebuilt"])
        self.assertLess(rebuilt.index("taken is not None and (not "
                                      "_sleeps(view))"),
                        rebuilt.index("attach(view, on_error=_open_failed"))
        self.assertIn("getattr(getattr(_package, 'pdfpane', None), "
                      "'attach_taken', None)",
                      _code(self.VIEWER["_taken_attach"]))

    def test_w9_the_mark_goes_at_the_landing(self):
        code = _code(self.VIEWER["Viewer._loaded"])
        self.assertLess(code.index("self.layout = Layout("),
                        code.index("self.view.settings().erase(TAKEN)"))
        self.assertNotIn("pdf_pane_taken", ast.unparse(
            [n for n in _tree("viewer.py").body if isinstance(n, ast.Assign)
             and any(getattr(t, "id", "") == "_HANDED" for t in n.targets)
             ][0]))

    def test_w10_attach_has_no_wake_parameter(self):
        args = [a.arg for a in self.VIEWER["attach"].args.args
                + self.VIEWER["attach"].args.kwonlyargs]
        self.assertNotIn("wake", args)


class TestAdoptInPlace(unittest.TestCase):
    """C2 (design 2.1, 2.2, 2.3 of native opening), and the take-over that
    replaced C1's adoption in place (~/.claude-scratch/pdfpane/takeover/
    design.md rev 2; W1)."""

    PANE = _defs(_tree("pdfpane.py"))
    VIEWER = _defs(_tree("viewer.py"))

    def test_w1_the_adoption_in_place_is_gone(self):
        """W1: no blank and no adopt_loaded anywhere in the package."""
        for module in _core_files():
            names = {name.rsplit(".", 1)[-1]
                     for name in _defs(_tree(module))}
            self.assertNotIn("blank", names, module)
            self.assertNotIn("adopt_loaded", names, module)
            self.assertNotIn("adopt_loaded", _read(module), module)
        for module in _core_files():
            self.assertNotIn("V.blank(", _read(module), module)

    def test_w1_on_new_buffer_only_posts(self):
        """W1: the hook acts on a .pdf name only and only posts: no close is
        reachable inside it (it fires INSIDE open_file, design 2.1 (1))."""
        hook = _code(self.PANE["PdfPaneListener.on_new_buffer"])
        self.assertIn("new_buffer(buffer)", hook)
        code = _code(self.PANE["new_buffer"])
        self.assertLess(code.index("if not _is_pdf_name(name):"),
                        code.index("sublime.set_timeout("))
        self.assertIn("sublime.set_timeout(lambda: _arrived(buffer, "
                      "PLACE_TICKS), 0)", code)
        refs = _sync_refs(self.PANE["new_buffer"])
        for name in ("close", "claim", "take_over", "_arrived",
                     "_close_binary"):
            self.assertNotIn(name, refs, name)
        self.assertIn("name.lower().endswith('.pdf')",
                      _code(self.PANE["_is_pdf_name"]))

    def test_w1_placed_is_a_window_and_a_sheet(self):
        """R3: a transient sheet's index is -1, so "placed" never reads it."""
        code = _code(self.PANE["_arrived"])
        self.assertIn("view.window() is not None and view.sheet() is not "
                      "None", code)
        self.assertNotIn("get_view_index", code)
        self.assertIn("claim(placed[0], 'early')", code)

    def test_w1_take_over_marks_taken_and_scratch_before_the_close(self):
        code = _code(self.PANE["take_over"])
        at = [code.index(step) for step in (
            "window.get_view_index(view)", "V.hold_place([window])",
            "window.id() in _side_bar_has_keys", "_taken.add(view.id())",
            "view.set_scratch(True)", "view.close(closed)")]
        self.assertEqual(at, sorted(at))
        self.assertNotIn("pdf_pane_declined", code)       # R4: no mark
        closed = code[code.index("def closed"):code.index("view.close(closed)")]
        at = [closed.index(step) for step in (
            "V._new_tab(window, path, False, joins)",
            "V.prepare_view(new, path)", "V.put_in_place(",
            "reader.bring_to_front()", "window.run_command('focus_side_bar')")]
        self.assertEqual(at, sorted(at))
        # Attach last, after the placement (_sleeps reads where it is).
        self.assertLess(code.index("view.close(closed)"),
                        code.index("V.with_backend_for(path, lambda: "
                                   "attach_taken(new, password))"))
        for name in ("set_encoding", "read_back", "clear_undo_stack",
                     "blank", "set_name"):
            self.assertNotIn(name, _refs(self.PANE["take_over"]), name)

    def test_w1_activation_returns_after_a_promotion_take(self):
        """R7/F4: the rest of on_activated never runs on the closed view."""
        code = _code(self.PANE["PdfPaneListener.on_activated"])
        test = "if preview_made_tab(view) is not None and (not V.live(view)):"
        self.assertIn(test, code)
        self.assertLess(code.index(test), code.index("findui.note_active(view)"))
        self.assertLess(code.index(test), code.index("V.activated(view)"))
        self.assertIn("return claim(view, 'promoted')",
                      _code(self.PANE["preview_made_tab"]))

    def test_w1_the_side_bar_flag(self):
        """R6 (tk-sb2): set at focus_side_bar and a non-widget deactivation,
        cleared at an activation, read at take_over's hold."""
        self.assertIn("side_bar_keys(window, True)",
                      _code(self.PANE["PdfPaneListener.on_window_command"]))
        deactivated = _code(self.PANE["PdfPaneListener.on_deactivated"])
        self.assertIn("side_bar_keys(window, True)", deactivated)
        # Review F1: only while another view is in front.
        self.assertLess(deactivated.index(
            "if front is not None and front.id() != view.id():"),
            deactivated.index("side_bar_keys(window, True)"))
        activated = _code(self.PANE["PdfPaneListener.on_activated"])
        self.assertLess(activated.index("side_bar_keys("),
                        activated.index("preview_made_tab(view)"))

    def test_w1_rule_5_s_bracket(self):
        for hook, post in (("on_window_command", "False"),
                           ("on_post_window_command", "True")):
            self.assertIn("project_command(window, command_name, post=%s)"
                          % post, _code(self.PANE["PdfPaneListener." + hook]))

    def test_one_clear_undo_stack_in_the_package(self):
        sites = [(module, name) for module in _core_files()
                 for name, node in _defs(_tree(module)).items()
                 if "clear_undo_stack" in _refs(node)]
        # And Find All's panel, after each write of its own (find-all 0.5,
        # M3): undo cannot reach a read-only panel, and the cleared stack
        # is the insurance for the moment each write lifts read-only. The
        # take-over's tab is a new buffer, with no undo. And Status's
        # panel after its one write (status-report rev 3.1, 1.4), for the
        # same reason.
        self.assertEqual(sites, [("matches.py", "List._write"),
                                 ("pdfpane.py", "PdfPaneStatusCommand.run")])

    def test_the_rules_in_their_order(self):
        """claim keeps open_natively's order (2.2)."""
        code = _code(self.PANE["claim"])
        at = [code.index(step) for step in (
            "_is_pdf_name(name)", "not V.live(view)", "view.id() in _taken",
            "at == 'early' and (not loading)", "get('pdf_pane_path')",
            "sheet.is_transient()", "pdf_pane_declined", "auto_open_pdfs",
            "view.buffer_id() in _wait_for_load",
            "len(V.buffer_views(view)) > 1", "view.is_dirty()",
            "V.adoptable(view)",
            "at == 'start' and (not os.path.isfile(name))",
            "V.find_view(window, name)",
            "at != 'start' or _in_front(view, window)",
            "V.no_renderer_for(name)",
            "take_over(view, name, restored=at == 'start')")]
        self.assertEqual(at, sorted(at))
        self.assertEqual(_code(self.PANE["open_natively"]).count(
            "claim(view, 'load')"), 1)
        # M1 and M2 (the coldstart design 2.2, D1): the auto-open-off leave
        # and the reported no-renderer leave decline the view before their
        # return.
        auto = code[code.index("auto_open_pdfs"):]
        self.assertLess(auto.index("set('pdf_pane_declined', True)"),
                        auto.index("return None"))
        reported = code[code.index("V.report_no_backend(name)"):]
        self.assertLess(reported.index("set('pdf_pane_declined', True)"),
                        reported.index("return None"))

    def test_a_keyed_view_never_reaches_it(self):
        code = _code(self.PANE["PdfPaneListener.on_load"])
        self.assertLess(code.index("V.loaded_keyed(view, take=take_over)"),
                        code.index("open_natively(view)"))
        self.assertIn("view.settings().get('pdf_pane_path')", code)

    def test_the_keyed_take_s_gates_in_loaded_keyed_s_order(self):
        """2.4, F5: judge_restored, keep_dirty, the _tried gate, then the
        take only for a clean, alone, unstuck, unsaving view of the bytes."""
        code = _code(self.VIEWER["loaded_keyed"])
        at = [code.index(step) for step in (
            "judge_restored(view)", "keep_dirty(view)",
            "view.id() not in _tried", "read_from_file(view)",
            "not view.is_dirty()", "len(buffer_views(view)) == 1",
            "not stuck(view)", "not saving(view)",
            "take(view, path, keys=carry_of(view, None))")]
        self.assertEqual(at, sorted(at))
        take = _code(self.PANE["take_over"])
        self.assertLess(take.index("carried = V._carried.pop(view.id(), "
                                   "None)"), take.index("view.close(closed)"))
        self.assertIn("V._carried[new.id()] = carried", take)

    def test_failure_reads_live_never_is_valid(self):
        for name in ("_adoption_failed", "attach_taken"):
            refs = _refs(self.PANE[name])
            self.assertIn("live", refs, name)
            self.assertNotIn("is_valid", refs, name)
        self.assertNotIn("is_valid", _refs(self.PANE["take_over"]))

    def test_the_give_back_asks_the_widget_and_keeps_the_rule(self):
        code = _code(self.PANE["_give_back"])
        self.assertLess(code.index("findui.focused_widget"),
                        code.index("closer=to_sublime"))
        failed = _code(self.VIEWER["_open_failed"])
        self.assertLess(failed.index("may_close(view)"),
                        failed.index("closer(view, path)"))

    def test_the_reopen_is_inside_the_close(self):
        """NO-LONE: a reopen later than the callback loses a lone window."""
        code = _code(self.PANE["to_sublime"])
        self.assertLess(code.index("def closed"), code.index("view.close(closed)"))
        # Its own, whoever calls it: _open_failed's comes first only on that
        # road (review of C1, F3).
        self.assertLess(code.index("view.set_scratch(True)"),
                        code.index("view.close(closed)"))
        self.assertIn("window.open_file(path, 0, group)", code)
        self.assertNotIn("set_timeout", code)
        self.assertIn("pdf_pane_declined", code)

    def test_the_reads_of_a_give_back_are_in_their_order(self):
        """P5b-sel: the selection before the open; the place, the selection,
        the focus and the window after it, in that order."""
        code = _code(self.PANE["to_sublime"])
        at = [code.index(step) for step in (
            "window.get_view_index(view)", "window.active_view()",
            "sublime.active_window()", "window.selected_sheets_in_group(each)",
            "window.open_file(path, 0, group)",
            "window.set_view_index(reopened, group, index)",
            "window.select_sheets(", "window.focus_view(focus)",
            "reader.bring_to_front()")]
        self.assertEqual(at, sorted(at))
        self.assertNotIn("set_name", _refs(self.PANE["to_sublime"]))

    def test_the_entry_adopts_through_plain_view_only(self):
        """Design 2.4, option C: open_at untouched; only the entry adopts, the
        prompt first, the focus only in proceed, plain_view asked again. The
        take-over's callers: claim, the entry, loaded_keyed (passed in)."""
        callers = {name for name, node in self.PANE.items()
                   if "take_over" in _refs(node)
                   and name != "take_over"}
        self.assertEqual(callers, {"claim", "PdfPaneOpenCommand._open_named",
                                   "PdfPaneListener.on_load"})
        self.assertNotIn("take_over", _refs(self.PANE["open_at"]))
        code = _code(self.PANE["PdfPaneOpenCommand._open_named"])
        self.assertEqual(code.count("V.plain_view(window, name, closing)"), 2)
        self.assertLess(code.index("def proceed"),
                        code.index("V.focus_keeping_selection(window, plain)"))
        self.assertIn("unlock(window, name, proceed)", code)

    def test_plain_view_lists_no_transient_view_and_reads_a_name_first(self):
        code = _code(self.VIEWER["plain_view"])
        self.assertIn("window.views()", code)
        self.assertNotIn("include_transient", code)
        self.assertLess(code.index("shown"), code.index("names_the_pdf"))
        for test in ("adoptable(view, closing)", "not view.is_loading()",
                     "os.path.isfile(name)", "not no_renderer_for(name)",
                     "find_view(window, name) is None"):
            self.assertIn(test, code)

    def test_no_stays_closed_anywhere(self):
        for name in _core_files():
            self.assertNotIn("stays closed", _read(name), name)

    def test_the_entries_both_judge_by_the_table_at_the_run(self):
        """W1, W16: is_visible and run both read side_bar_entries, and to_sublime
        is reached only past it: a marked tab's cell is empty (design 2.5)."""
        for name in ("PdfPaneOpenAsTextCommand.run",
                     "PdfPaneOpenAsTextCommand.is_visible",
                     "PdfPaneOpenCommand.run", "PdfPaneOpenCommand.is_visible"):
            self.assertIn("side_bar_entries", _refs(self.PANE[name]), name)
        callers = {name for name, node in self.PANE.items()
                   if "to_sublime" in _refs(node) and name != "to_sublime"}
        self.assertEqual(callers, {"_give_back",
                                   "PdfPaneOpenAsTextCommand._as_text"})
        row = _code(self.PANE["side_bar_row"])
        self.assertLess(row.index("V.stuck(keyed)"), row.index("V.may_close(keyed)"))
        self.assertLess(row.index("V.may_close(keyed)"),
                        row.index("V.alone_on_buffer(keyed)"))
        self.assertIn("V.find_here(window, path)", row)
        self.assertNotIn("find_view", row)

    def test_the_entries_are_in_the_menus(self):
        sidebar = json.loads(re.sub(r"//.*", "", _read("Side Bar.sublime-menu")))
        self.assertEqual([e["caption"] for e in sidebar],
                         ["Open in PdfPane", "Open as Text"])
        self.assertIn('"PdfPane: Open as Text"',
                      _read("Default.sublime-commands"))

    def test_a_transient_sheet_is_asked_first_and_waits(self):
        """Design 2.7: before N2 and N3; its activation is the marked view's only,
        and runs the same rules; the tick marks it too (the take-over 2.1 (3))."""
        code = _code(self.PANE["claim"])
        self.assertLess(code.index("sheet.is_transient()"),
                        code.index("pdf_pane_declined"))
        self.assertLess(code.index("at == 'early' and (not loading)"),
                        code.index("set('pdf_pane_previewed', True)"))
        made = _code(self.PANE["preview_made_tab"])
        self.assertLess(made.index("get('pdf_pane_previewed')"),
                        made.index("erase('pdf_pane_previewed')"))
        self.assertLess(made.index("erase('pdf_pane_previewed')"),
                        made.index("os.path.isfile("))
        self.assertLess(made.index("os.path.isfile("),
                        made.index("return claim(view, 'promoted')"))
        self.assertIn("preview_made_tab(view)",
                      _code(self.PANE["PdfPaneListener.on_activated"]))


class TestAnHeirsPagesOnce(unittest.TestCase):
    """Phantoms belong to the buffer (rig "Phantoms across views"): a Viewer
    whose view is gone erases its key through a view still open, in close(),
    which every road to an heir passes (rig "Master: orphan phantoms")."""

    VIEWER = _defs(_tree("viewer.py"))

    def test_close_erases_through_the_buffer(self):
        """Close erases the pages by the key, through a view of the buffer
        still open, whether or not its own view is (the apply_phantoms CPU
        fix, B-6): the eraser's call is the first statement of its own try,
        under no condition, and the record empties after it."""
        close = self.VIEWER["Viewer.close"]
        code = _code(close)
        self.assertNotIn("self.ps.update(", code)
        self.assertNotIn("if not live(self.view):", code)
        tries = [n for n in _statements(close) if isinstance(n, ast.Try)
                 and "self._erase_through_the_buffer()" in ast.unparse(n)]
        self.assertEqual(len(tries), 1)
        self.assertEqual(ast.unparse(tries[0].body[0]),
                         "self._erase_through_the_buffer()")
        self.assertIn("del record[:]", ast.unparse(tries[0]))
        erase = _code(self.VIEWER["Viewer._erase_through_the_buffer"])
        self.assertIn("live_views(self._shared_key)", erase)
        self.assertIn("survivors[0].erase_phantoms(self.ps.key)", erase)
        self.assertNotIn("self.view.erase_phantoms", erase)

    def test_every_road_to_an_heir_closes_the_old_viewer_first(self):
        adopt = _code(self.VIEWER["adopt"])
        self.assertLess(adopt.index("orphan.close()"),
                        adopt.index("finish_hand_over(view, password, place)"))
        self.assertIn("viewer.close()", _code(self.VIEWER["shutdown"]))


class TestThePagesRecord(unittest.TestCase):
    """The apply_phantoms CPU fix (2026-11-23, row ap10): the trusted path
    leans on I1 and I2 (the comment at `_pushed` in Viewer.__init__). One
    eraser of the pages' key in core/, one reader of the set's record, the
    record never re-bound, and I1's writer list the code's, both ways."""

    VIEWER = _defs(_tree("viewer.py"))

    @staticmethod
    def _calls(name, attr):
        """Where `name` calls `.attr(...)`: [(def, unparsed call)]."""
        found = []
        for node in ast.walk(_tree(name)):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for call in ast.walk(node):
                    if isinstance(call, ast.Call) \
                            and isinstance(call.func, ast.Attribute) \
                            and call.func.attr == attr:
                        found.append((node.name, ast.unparse(call)))
        return found

    def test_one_eraser_of_the_key(self):
        """erase_phantoms is CALLED once in viewer.py, by the eraser, and
        once in boot.py (_to_plain_text) -- counted by the AST, since a
        docstring names it; never through self.view."""
        self.assertEqual(self._calls("viewer.py", "erase_phantoms"), [
            ("_erase_through_the_buffer",
             "survivors[0].erase_phantoms(self.ps.key)")])
        self.assertEqual([where for where, _ in
                          self._calls("boot.py", "erase_phantoms")],
                         ["_to_plain_text"])
        for module in _package_modules():
            self.assertNotIn("self.view.erase_phantoms", "\n".join(
                call for _, call in self._calls(module, "erase_phantoms")),
                module)
        # Its two callers: close, and the bulk in apply_phantoms.
        callers = sorted(name for name, node in self.VIEWER.items()
                         if "self._erase_through_the_buffer()"
                         in _code(node))
        self.assertEqual(callers, ["Viewer.apply_phantoms", "Viewer.close"])

    def test_one_reader_of_the_record(self):
        """Only Viewer.page_record reads the set's `phantoms` in core/ and
        boot.py (status.py's census through it); nothing assigns it."""
        readers = []
        for module in _package_modules():
            tree = _tree(module)
            for node in ast.walk(tree):
                if not isinstance(node, (ast.FunctionDef,
                                         ast.AsyncFunctionDef)):
                    continue
                for inner in ast.walk(node):
                    if isinstance(inner, ast.Attribute) \
                            and inner.attr == "phantoms" \
                            and ast.unparse(inner.value).endswith("ps"):
                        readers.append((module, node.name))
                    if isinstance(inner, ast.Call) \
                            and ast.unparse(inner.func) == "getattr" \
                            and len(inner.args) > 1 \
                            and isinstance(inner.args[1], ast.Constant) \
                            and inner.args[1].value == "phantoms":
                        readers.append((module, node.name))
                    if isinstance(inner, ast.Assign) and any(
                            ast.unparse(t).endswith("ps.phantoms")
                            for t in inner.targets):
                        readers.append((module, "ASSIGNED " + node.name))
        self.assertEqual(sorted(set(readers)), [("viewer.py", "page_record")])
        self.assertIn("type(record) is list",
                      _code(self.VIEWER["Viewer.page_record"]))
        self.assertEqual(_read("pdfpane.py").count(
            "viewer.page_record() or ()"), 0)
        self.assertEqual(_read("status.py").count(
            "viewer.page_record() or ()"), 2)

    def test_the_writers_of_i1(self):
        """I1's list of the code that sets `_pushed = None` names exactly
        the defs that do (Viewer.__init__'s first value excluded), and its
        buffer-wide erasers are exactly the two erase_phantoms callers."""
        writers = set()
        for name, node in self.VIEWER.items():
            if name == "Viewer.__init__":
                continue
            for inner in ast.walk(node):
                if isinstance(inner, ast.Assign) \
                        and isinstance(inner.value, ast.Constant) \
                        and inner.value.value is None \
                        and any(isinstance(t, ast.Attribute)
                                and t.attr == "_pushed"
                                for t in inner.targets):
                    writers.add(name.split(".")[-1])
        source = _read("viewer.py")
        comment = source[source.index("# I1 `_pushed is not None` means"):
                         source.index("# I2 after PhantomSet.update")]
        setters = comment[comment.index("those that set `_pushed = None`"):
                          comment.index("the buffer-wide erasers")]
        named = {word for word in re.findall(r"_?[a-z][a-z_]+", setters)
                 if "Viewer." + word in self.VIEWER}
        self.assertEqual(named, writers)
        self.assertEqual(writers, {"write_buffer", "apply_phantoms", "close",
                                   "_follow_rewrite",
                                   "_erase_through_the_buffer"})
        erasers = comment[comment.index("the buffer-wide erasers"):
                          comment.index("Every Sublime action")]
        self.assertIn("that eraser", erasers)
        self.assertIn("_to_plain_text", erasers)


class TestClones(unittest.TestCase):
    """C6 (design 2.6): a clone of a PdfPane tab has no Viewer and no phantoms
    of its own -- it shows the tab's, phantoms being the buffer's. The tab's
    poll reads its range and gives it its menu; the commands that can run
    there read the tab."""

    PANE = _defs(_tree("pdfpane.py"))
    VIEWER = _defs(_tree("viewer.py"))

    def test_one_set_of_pages_made_in_one_place(self):
        """A second set would lay every page twice: no PhantomSet and no
        add_phantom but the Viewer's own -- and Find
        All's list, whose phantoms go on its own panel and never on a view
        of a PDF (find-all 0.3, 8.2): every one of its add_phantom calls is
        on `panel` or `self.panel`."""
        made = []
        for folder in (ROOT, CORE):
            for name in sorted(os.listdir(folder)):
                if not name.endswith(".py"):
                    continue
                tree = ast.parse(_read(os.path.join(folder, name)), name)
                for scope in ast.walk(tree):
                    if not isinstance(scope, ast.ClassDef):
                        continue
                    for method in scope.body:
                        if isinstance(method, ast.FunctionDef):
                            for call in ast.walk(method):
                                if isinstance(call, ast.Attribute) and call.attr \
                                        in ("PhantomSet", "add_phantom"):
                                    made.append((name, scope.name, method.name))
                for call in ast.walk(tree):
                    if isinstance(call, ast.Attribute) and call.attr \
                            in ("PhantomSet", "add_phantom"):
                        made.append((name,))
        # The Viewer's own add_phantom: apply_phantoms' trusted path draws
        # the changed pages itself (the apply_phantoms CPU fix, B-2).
        self.assertEqual(sorted(set(made)), [
            ("matches.py",),
            ("matches.py", "List", "_foot"), ("matches.py", "List", "_say"),
            ("viewer.py",), ("viewer.py", "Viewer", "__init__"),
            ("viewer.py", "Viewer", "apply_phantoms")])
        on = {ast.unparse(node.func.value)
              for node in ast.walk(_tree("matches.py"))
              if isinstance(node, ast.Call)
              and isinstance(node.func, ast.Attribute)
              and node.func.attr == "add_phantom"}
        # The header and the foot: the only phantoms Find All draws now
        # that its links are text (v3.13).
        self.assertEqual(on, {"panel"})

    def test_attach_makes_no_second_live_viewer_of_a_buffer(self):
        code = _code(self.VIEWER["attach"])
        self.assertLess(code.index("_tried.add(view.id())"),
                        code.index("if _drawn_already(view):"))
        self.assertIn("other._shared_key == key and live(other.view)",
                      _code(self.VIEWER["_drawn_already"]))

    def test_every_view_wears_the_tabs_furniture(self):
        """F-DRESS: y_everywhere, the one writer of the keys' context, puts
        VIEW_SETTINGS -- the whole menu among them -- on every view of a
        keyed buffer, read before written; no key, no scratch. The poll
        writes no setting (F4's thread rule needs no timer then)."""
        dress = _code(self.VIEWER["y_everywhere"])
        self.assertIn("for key, value in VIEW_SETTINGS.items():", dress)
        self.assertIn("if own.get(key) != value:", dress)
        # Once per view (PT1): only while it lacks pdf_pane_view, set after.
        self.assertLess(dress.index("if own.get('pdf_pane_view') is not True:"),
                        dress.index("for key, value in VIEW_SETTINGS.items():"))
        self.assertLess(dress.index("for key, value in VIEW_SETTINGS.items():"),
                        dress.index("own.set('pdf_pane_view', True)"))
        for kept_out in ("pdf_pane_path", "set_scratch", "assign_syntax"):
            self.assertNotIn(kept_out + "'", dress.replace('"', "'")
                             .replace("get('pdf_pane_path')", ""))
        sync = self.VIEWER["Viewer.sync_wanted"]
        self.assertFalse([call for call in ast.walk(sync)
                          if isinstance(call, ast.Call)
                          and ast.unparse(call.func).endswith("settings().set")])
        self.assertFalse(os.path.exists(os.path.join(
            ROOT, "PdfPane Clone Context.sublime-menu")))

    def test_every_views_range_feeds_the_window_and_eviction(self):
        """G-a, 2.6b: `wanted`, its priority, the batch, eviction and the
        stale sweep take every live place's range, each read by its own
        rows; each place keeps its own `visible`."""
        sync = _code(self.VIEWER["Viewer.sync_wanted"])
        self.assertIn("ranges = [place.read_visible() for place in "
                      "self.live_places()]", sync)
        self.assertIn("page_priority(page, ranges)", sync)
        self.assertIn("self._ranges = ranges", sync)
        self.assertIn("self._ranges", _code(self.VIEWER["Viewer._next_batch"]))
        evict = _code(self.VIEWER["Viewer.evict"])
        self.assertIn("ranges = list(self._ranges)", evict)
        self.assertIn("dropped_for_budget(resident, ranges, budget)", evict)
        read = _code(self.VIEWER["Place.read_visible"])
        self.assertIn("self.viewer.clone_range(self.view)", read)

    def test_every_command_reads_the_tab_from_a_clone(self):
        """2.6a (reversing v4.0's N1 and N6, his decision 2026-11-05): in a
        clone every PdfPane command does what it does in the tab -- the
        buffer's state through the tab, the view's own through its place;
        in PdfPaneBase, so no command is left out. A clone of a tab not
        loaded offers nothing. Status answers for the tab (V.tab_of)."""
        self.assertIn("V.viewer_of(self.view)",
                      _code(self.PANE["PdfPaneBase.viewer"]))
        self.assertIn("V.tab_of(self.view)",
                      _code(self.PANE["PdfPaneBase.tab"]))
        tree = _tree("pdfpane.py")
        self.assertFalse([node.name for node in tree.body
                          if isinstance(node, ast.ClassDef)
                          and node.name == "_ReadsTheTab"])
        viewer_of = _code(self.VIEWER["viewer_of"])
        self.assertIn("live_keyed(view)", viewer_of)
        self.assertIn("viewer.layout is None", viewer_of)
        self.assertIn("V.tab_of(view)",
                      _code(_defs(_tree("status.py"))["subject_of"]))
        drop = _code(self.PANE["PdfPaneDropPendingCommand.run"])
        self.assertIn("V.reading_back(self.tab())", drop)
        self.assertIn("V.tab_of(self.view)",
                      _code(self.PANE["PdfPaneRefuseSaveCommand.run"]))

    def test_undo_and_zoom_in_a_clone_are_the_tabs(self):
        """G-c, G-d: one history, one zoom for the buffer."""
        self.assertIn("V.viewer_of(view)",
                      _code(self.PANE["PdfPaneListener._undo_instead"]))
        self.assertIn("V.viewer_of(view)",
                      _code(self.PANE["PdfPaneListener._zoom_instead"]))

    def test_a_clones_position_is_read_by_its_own_rows(self):
        """NO-CLONE2 (a) far: a clone's layout is its own. Every press goes
        through its view's place, which maps a clone's by its rows; its
        range is read by its rows, never by the tab's Layout. Since the
        drawn window (the review's V-2) the range reads both ends of the
        clone's viewport through from_clone -- its rows, spacer-aware --
        and only then asks the Layout which pages those Layout y's meet:
        nothing of the clone's own y reaches the Layout unmapped."""
        tree = _tree("pdfpane.py")
        converting = sorted(
            "%s.%s" % (cls.name, fn.name) for cls in tree.body
            if isinstance(cls, ast.ClassDef) for fn in cls.body
            if isinstance(fn, ast.FunctionDef)
            and "window_to_layout" in _refs(fn))
        self.assertEqual(converting, ["PdfPaneBase.raw_layout_point",
                                      "PdfPanePageClickCommand.clicked",
                                      "PdfPanePageClickCommand.run"])
        self.assertIn("place(self.view).window_to_layout(",
                      _code(self.PANE["PdfPaneBase.raw_layout_point"]))
        self.assertIn("self.raw_layout_point(event)",
                      _code(self.PANE["PdfPaneBase.layout_point"]))
        self.assertIn("from_clone", _refs(self.VIEWER["Place.window_to_layout"]))
        refs = _refs(self.VIEWER["Viewer.from_clone"])
        self.assertIn("_line_at", refs)
        self.assertNotIn("visible_range", refs)
        self.assertNotIn("point_pt", refs)
        # The range: each end of the clone's viewport through from_clone
        # (the clone's rows), then visible_range of those two alone.
        node = self.VIEWER["Viewer.clone_range"]
        refs = _refs(node)
        self.assertIn("from_clone", refs)
        self.assertNotIn("point_pt", refs)
        code = _code(node)
        self.assertIn("top = self.from_clone(clone, 0.0, top)[1]", code)
        self.assertIn("bottom = self.from_clone(clone, 0.0, bottom)[1]", code)
        calls = [ast.unparse(call) for call in ast.walk(node)
                 if isinstance(call, ast.Call)
                 and ast.unparse(call.func).endswith("visible_range")]
        self.assertEqual(calls, [
            "self.layout.visible_range(top, max(0.0, bottom - top))"])
        # And in that order: both ends mapped before the Layout is asked.
        lines = code.splitlines()
        at = [i for i, line in enumerate(lines) if "visible_range" in line]
        assert len(at) == 1
        self.assertTrue(all(
            any(want in line for line in lines[:at[0]]) for want in (
                "top = self.from_clone(", "bottom = self.from_clone(")))

    def test_the_previous_builds_gate_has_two_ways_round(self):
        """keep-pixels rev 2 (paths F5): `layout_point` raises Redrawing
        over a page still showing the previous build; the ungated point is
        read by `layout_point` itself and by `raw_page`, and `raw_page` only
        by what reads no point of the picture: the menu's row, Copy > This
        page's page, and the run's line. A new caller fails here until it
        is named."""
        tree = _tree("pdfpane.py")

        def callers(name):
            return sorted(
                "%s.%s" % (cls.name, fn.name) for cls in tree.body
                if isinstance(cls, ast.ClassDef) for fn in cls.body
                if isinstance(fn, ast.FunctionDef) and fn.name != name
                and name in _refs(fn))
        self.assertEqual(callers("raw_layout_point"),
                         ["PdfPaneBase.layout_point", "PdfPaneBase.raw_page"])
        self.assertEqual(callers("raw_page"),
                         ["PdfPaneBase.page_read_here",
                          "PdfPaneBase.said_redrawing",
                          "PdfPaneIndexNoteCommand._pressed_page"])
        # Every point entry's run says the previous build's line first
        # (truth F1): before the helpers that read Redrawing as "no
        # position".
        for name in ("PdfPaneHighlightHereCommand.run",
                     "PdfPaneNoteHereCommand.run",
                     "PdfPaneRemoveHereCommand.run",
                     "PdfPaneSourceHereCommand.run",
                     "PdfPaneCopyCommand.run"):
            self.assertIn("said_redrawing", _refs(self.PANE[name]), name)

    def test_a_page_press_acts_in_the_view_it_landed_in(self):
        """NO-CLONE2 on 78b53ff, F1, F2: a phantom's subl: command runs in
        the front view, so the press finds its view by its window point, in
        each group's views on screen: its selected sheets (side by side, Split
        View: rig fs-links 2026-11-17) and its active view; a clone's press is
        read by its own rows, takes the focus there, and a link moves the
        clone. No timers."""
        clicked = _code(self.PANE["PdfPanePageClickCommand.clicked"])
        self.assertIn("window.selected_sheets_in_group(group)", clicked)
        self.assertIn("window.active_view_in_group(group)", clicked)
        self.assertIn("view.window_to_layout(", clicked)
        self.assertIn("self.clicked(event) or self.view",
                      _code(self.PANE["PdfPanePageClickCommand.pressed"]))
        self.assertIn("self.pressed(event)",
                      _code(self.PANE["PdfPanePageClickCommand.is_enabled"]))
        run = _code(self.PANE["PdfPanePageClickCommand.run"])
        self.assertIn("place.window_to_layout((event['x'], event['y']))", run)
        self.assertIn("action, place)", run)
        self.assertIn("from_clone", _refs(self.VIEWER["Place.window_to_layout"]))
        self.assertIn("place.take_focus()", _code(self.VIEWER["Viewer.click"]))
        self.assertIn("(place or self.tab_place).goto(link.target + 1, "
                      "spot=spot, how=LINK_JUMP",
                      _code(self.VIEWER["Viewer._follow_link"]))
        for name in ("PdfPanePageClickCommand.clicked",
                     "PdfPanePageClickCommand.pressed",
                     "PdfPanePageClickCommand.run"):
            self.assertNotIn("set_timeout", _refs(self.PANE[name]), name)
        self.assertIn("to_clone", _refs(self.VIEWER["Place.from_layout"]))

    def test_a_clone_is_live_by_the_windows(self):
        code = _code(self.VIEWER["Viewer.clones"])
        self.assertIn("live(other)", code)
        self.assertNotIn("is_valid", code)



def _scoped(tree):
    """(node, the names of the classes and functions around it), for every
    node of `tree`."""
    stack = [(tree, ())]
    while stack:
        node, scope = stack.pop()
        yield node, scope
        if isinstance(node, (ast.ClassDef, ast.FunctionDef,
                             ast.AsyncFunctionDef)):
            scope = scope + (node.name,)
        for child in ast.iter_child_nodes(node):
            stack.append((child, scope))


def _core_trees():
    """{module: its ast} for boot.py and every module of core/."""
    import run
    trees = {}
    for name in run.ALL_MODULES:
        with open(os.path.join(ROOT, name), encoding="utf-8") as f:
            trees[name] = ast.parse(f.read(), name)
    return trees


def _receiver(call):
    """The name a method call is made on: `p` in p.wait(), `cond` in
    self.cond.wait()."""
    value = call.func.value
    if isinstance(value, ast.Name):
        return value.id
    if isinstance(value, ast.Attribute):
        return value.attr
    return ""


class TestEveryToolRunIsBounded(unittest.TestCase):
    """killable/design.md H10: every tool PdfPane waits for is started,
    waited for and killed by renderer._Started and nowhere else, so that no
    wait lacks a bound (J10: a second communicate() with none stalled a
    tab's text worker for good). The two exceptions are what never waits:
    the open / xdg-open hand-off of "Open in the default app" (row 5)."""

    STARTED = "_Started"
    HANDOFFS = ("open", "xdg-open")

    def outside(self, scope, name):
        return not (name == "core/renderer.py" and self.STARTED in scope)

    def handoff(self, call):
        args = call.args
        return (args and isinstance(args[0], ast.List) and args[0].elts
                and isinstance(args[0].elts[0], ast.Constant)
                and args[0].elts[0].value in self.HANDOFFS)

    def test_no_wait_but_the_cores(self):
        found = []
        for name, tree in _core_trees().items():
            handoffs = set()
            for node, scope in _scoped(tree):
                if isinstance(node, ast.Call) and self.handoff(node):
                    handoffs.add(id(node.func))
            for node, scope in _scoped(tree):
                where = "%s:%d" % (name, getattr(node, "lineno", 0))
                if isinstance(node, ast.Attribute):
                    if node.attr == "communicate":
                        found.append((where, "communicate"))
                    if (node.attr == "run"
                            and isinstance(node.value, ast.Name)
                            and node.value.id == "subprocess"):
                        found.append((where, "subprocess.run"))
                popen = ((isinstance(node, ast.Attribute)
                          and node.attr == "Popen")
                         or (isinstance(node, ast.Name)
                             and node.id == "Popen"))
                if (popen and self.outside(scope, name)
                        and id(node) not in handoffs):
                    found.append((where, "Popen"))
                if (isinstance(node, ast.Call)
                        and isinstance(node.func, ast.Attribute)
                        and node.func.attr in ("wait", "poll")
                        and self.outside(scope, name)):
                    receiver = _receiver(node)
                    if receiver in ("p", "proc", "process", "popen"):
                        found.append((where, "%s.%s" % (receiver,
                                                        node.func.attr)))
                    elif (node.func.attr == "wait" and not node.args
                          and not node.keywords
                          and not receiver.endswith("cond")):
                        found.append((where, "%s.wait()" % receiver))
        self.assertEqual(found, [])

    def test_the_in_place_save_alone_waits_for_its_writer(self):
        """until_eof (rule 5) is set at one call: apply_annotations' in-place
        _run_js. Everywhere else it is only passed through."""
        set_at = []
        for name, tree in _core_trees().items():
            for node, scope in _scoped(tree):
                if not isinstance(node, ast.Call):
                    continue
                for keyword in node.keywords:
                    if keyword.arg != "until_eof":
                        continue
                    if (isinstance(keyword.value, ast.Name)
                            and keyword.value.id == "until_eof"):
                        continue
                    set_at.append((name, scope[-1:], ast.unparse(node.func),
                                   ast.unparse(keyword.value)))
        self.assertEqual(set_at, [("core/renderer.py",
                                   ("apply_annotations",), "self._run_js",
                                   "True")])

    def test_the_in_place_save_alone_has_a_grace(self):
        """R2-1 R-C: the grace past the timeout is given at one call, the
        same one -- FLUSH_GRACE, read from the save's own report -- and
        only passed through everywhere else."""
        set_at = []
        for name, tree in _core_trees().items():
            for node, scope in _scoped(tree):
                if not isinstance(node, ast.Call):
                    continue
                for keyword in node.keywords:
                    if keyword.arg != "grace" or (
                            isinstance(keyword.value, ast.Name)
                            and keyword.value.id == "grace"):
                        continue
                    set_at.append((name, scope[-1:], ast.unparse(node.func),
                                   ast.unparse(keyword.value)))
        self.assertEqual(set_at, [("core/renderer.py",
                                   ("apply_annotations",), "self._run_js",
                                   "(savenet.FLUSH_GRACE, _appending)")])


class TestTheSessionPin(unittest.TestCase):
    """Row 5.18 (copy-image design v4.1 10.15 v3; G4, R3, W3): master's one
    core gains exactly one session user, and nothing can fool the count.
    Over boot.py and core/:
      * every _Started(...) call outside its class passes only argv
        positionally, with no * or **;
      * (R3a) the `session` keyword, in EVERY call whatever its func, is
        only the literal True, at exactly one site:
        clipboard._linux_route;
      * (R3b) every mention of _Started or _linux_route is a direct call's
        func -- no alias, subclass, getattr or value passed -- and neither
        name is a string, nor imported by name (`from renderer import
        _Started as Tool` would hide every use behind another name;
        review 6's C1);
      * _linux_route is called only in clipboard.py, by its bare name, with
        a literal key of LINUX_TOOLS;
      * (W3) neither _linux_route nor MacRoute takes a runner, and every
        _Started clipboard.py makes is only the receiver of its own
        .collect(...): never passed, returned or stored -- so no run of a
        clipboard tool can be stopped."""

    NAMES = ("_Started", "_linux_route")
    SITES = [("core/clipboard.py", "_linux_route")]

    def keys(self, tree):
        for node in tree.body:
            if (isinstance(node, ast.Assign) and any(
                    isinstance(target, ast.Name)
                    and target.id == "LINUX_TOOLS"
                    for target in node.targets)):
                return {key.value for key in node.value.keys}
        return set()

    def findings(self, trees):
        found, sites = [], []
        keys = self.keys(trees["core/clipboard.py"])
        for name, tree in trees.items():
            parents = {child: node for node in ast.walk(tree)
                       for child in ast.iter_child_nodes(node)}
            for node, scope in _scoped(tree):
                where = "%s:%d" % (name, getattr(node, "lineno", 0))
                named = (node.id if isinstance(node, ast.Name) else
                         node.attr if isinstance(node, ast.Attribute)
                         else None)
                if named in self.NAMES:
                    parent = parents.get(node)
                    if not (isinstance(parent, ast.Call)
                            and parent.func is node):
                        found.append((where, "a mention of %s that is not "
                                      "a call" % named))
                if (isinstance(node, ast.Constant)
                        and node.value in self.NAMES):
                    found.append((where, "%s as a string" % node.value))
                if isinstance(node, ast.ImportFrom):
                    for alias in node.names:
                        if alias.name in self.NAMES:
                            found.append((where, "%s imported by name"
                                          % alias.name))
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                        and (node.name == "_linux_route"
                             or scope[-1:] == ("MacRoute",)):
                    args = node.args
                    for arg in (args.posonlyargs + args.args + args.kwonlyargs
                                + [a for a in (args.vararg, args.kwarg) if a]):
                        if "run" in arg.arg:
                            found.append((where, "%s takes %s" % (
                                node.name, arg.arg)))
                if not isinstance(node, ast.Call):
                    continue
                for keyword in node.keywords:
                    if keyword.arg == "session":
                        sites.append((name, scope[-1] if scope else None))
                        if not (isinstance(keyword.value, ast.Constant)
                                and keyword.value.value is True):
                            found.append((where, "session not the literal "
                                          "True"))
                func = (node.func.id if isinstance(node.func, ast.Name) else
                        node.func.attr if isinstance(node.func, ast.Attribute)
                        else None)
                if func == "_Started" and "_Started" not in scope:
                    if (len(node.args) != 1
                            or isinstance(node.args[0], ast.Starred)
                            or any(k.arg is None for k in node.keywords)):
                        found.append((where, "_Started not given argv "
                                      "alone"))
                if func == "_Started" and name == "core/clipboard.py":
                    receiver = parents.get(node)
                    if not (isinstance(receiver, ast.Attribute)
                            and receiver.attr == "collect"
                            and isinstance(parents.get(receiver), ast.Call)
                            and parents[receiver].func is receiver):
                        found.append((where, "a _Started that is not only "
                                      "collected"))
                if func == "_linux_route":
                    if not (name == "core/clipboard.py"
                            and isinstance(node.func, ast.Name)):
                        found.append((where, "_linux_route called from "
                                      "elsewhere"))
                    if not (node.args and isinstance(node.args[0],
                                                     ast.Constant)
                            and node.args[0].value in keys):
                        found.append((where, "_linux_route's key not a "
                                      "literal of LINUX_TOOLS"))
        if sorted(sites) != self.SITES:
            found.append(("session sites", sorted(sites)))
        return found

    def test_the_pin(self):
        self.assertEqual(self.findings(_core_trees()), [])

    def test_an_import_by_name_is_caught(self):
        """Review 6's C1: `from renderer import _Started as Tool` -- every
        use of Tool is then a call of a name the pin does not know: a run
        stored and stopped, a third session site by position."""
        trees = _core_trees()
        trees["core/clipboard.py"] = ast.parse(
            ast.unparse(trees["core/clipboard.py"]) + """
from renderer import _Started as Tool
def _sneak(argv):
    t = Tool(argv, True)
    t.stop()
    return t.collect(1)
""", "core/clipboard.py")
        found = self.findings(trees)
        self.assertIn("_Started imported by name",
                      [what for _where, what in found], found)

    def test_the_keys_are_read(self):
        """The instrument sees what it guards: both tools' keys, and both
        literal calls."""
        trees = _core_trees()
        self.assertEqual(self.keys(trees["core/clipboard.py"]),
                         {"xclip", "wl-copy"})
        calls = [node.args[0].value for node in ast.walk(
            trees["core/clipboard.py"]) if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "_linux_route"]
        self.assertEqual(sorted(calls), ["wl-copy", "xclip"])


# Modules only Windows has; a module-level import of one breaks the import
# everywhere else.
_WINDOWS_ONLY = {"ctypes", "msvcrt", "_winapi", "winreg", "_overlapped",
                 "winsound", "nt"}


class TestThePackageImportsOnPython38(unittest.TestCase):
    """killable/design.md H12. Builds 4107-4200 load the package in their
    3.8 host to print its "too old" line, and boot.py imports all of core/
    there: every module must import on 3.8 -- off Windows too. No 3.8
    interpreter is at hand, so this is static: 3.8's grammar, no annotation
    that 3.8 cannot evaluate, and no Windows-only import that runs at
    import time (test_killable.TestTheLoad imports renderer with them
    unimportable)."""

    def test_the_grammar_is_38s(self):
        import run
        for name in run.ALL_MODULES:
            with open(os.path.join(ROOT, name), encoding="utf-8") as f:
                source = f.read()
            try:
                ast.parse(source, name, feature_version=(3, 8))
            except SyntaxError as e:
                self.fail("%s is not 3.8's: %s" % (name, e))

    def test_no_annotation_38_cannot_evaluate(self):
        """`X | Y` and `list[int]` parse on 3.8 and raise when a def is
        run, unless annotations are postponed."""
        found = []
        for name, tree in _core_trees().items():
            if any(isinstance(node, ast.ImportFrom)
                   and node.module == "__future__"
                   and any(a.name == "annotations" for a in node.names)
                   for node in tree.body):
                continue
            annotations = []
            for node in ast.walk(tree):
                if isinstance(node, ast.arg) and node.annotation:
                    annotations.append(node.annotation)
                elif isinstance(node, (ast.FunctionDef,
                                       ast.AsyncFunctionDef)) and node.returns:
                    annotations.append(node.returns)
                elif isinstance(node, ast.AnnAssign):
                    annotations.append(node.annotation)
            for annotation in annotations:
                for part in ast.walk(annotation):
                    if (isinstance(part, ast.BinOp)
                            and isinstance(part.op, ast.BitOr)):
                        found.append((name, part.lineno, "X | Y"))
                    if (isinstance(part, ast.Subscript)
                            and isinstance(part.value, ast.Name)
                            and part.value.id in ("list", "dict", "tuple",
                                                  "set", "frozenset",
                                                  "type")):
                        found.append((name, part.lineno, part.value.id))
        self.assertEqual(found, [])

    def test_no_windows_only_import_at_import_time(self):
        """Inside a function it runs only when called; at module or class
        level it runs at import."""
        found = []
        for name, tree in _core_trees().items():
            stack = [(tree, False)]
            while stack:
                node, in_function = stack.pop()
                stack.extend(
                    (child, in_function or isinstance(
                        node, (ast.FunctionDef, ast.AsyncFunctionDef,
                               ast.Lambda)))
                    for child in ast.iter_child_nodes(node))
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    names = [node.module] + [node.module + "." + a.name
                                             for a in node.names]
                else:
                    if (isinstance(node, ast.Attribute)
                            and node.attr == "wintypes"):
                        found.append((name, node.lineno, "wintypes"))
                    continue
                for module in names:
                    if "wintypes" in module.split("."):
                        found.append((name, node.lineno, module))
                    elif (module.split(".")[0] in _WINDOWS_ONLY
                          and not in_function):
                        found.append((name, node.lineno, module))
        self.assertEqual(found, [])

    def test_the_job_api_is_behind_the_platform(self):
        """renderer imports ctypes in _load_job_api and in the Windows
        walk's _walk_kernel32 (xplat-fix part 2, section W) only, each only
        after its first statement has left off Windows."""
        tree = _core_trees()["core/renderer.py"]
        imports = [scope for node, scope in _scoped(tree)
                   if isinstance(node, (ast.Import, ast.ImportFrom))
                   and any((a.name if isinstance(node, ast.Import)
                            else node.module or "").split(".")[0] == "ctypes"
                           for a in node.names)]
        self.assertEqual(sorted(imports), [("_load_job_api",),
                                           ("_walk_kernel32",)])
        for name, first in (
                ("_load_job_api", "if sys.platform != 'win32':\n"
                                  "    return None"),
                ("_walk_kernel32", "if sys.platform != 'win32':\n"
                                   "    raise OSError('kernel32 is Windows "
                                   "only')")):
            load = [node for node in tree.body
                    if isinstance(node, ast.FunctionDef)
                    and node.name == name][0]
            body = [s for s in load.body
                    if not (isinstance(s, ast.Expr)
                            and isinstance(s.value, ast.Constant))]
            self.assertEqual(ast.unparse(body[0]), first, name)


class TestProbeRowsAreUnique(unittest.TestCase):
    """A probe's rows sit in a dict by number or name, so a row defined
    twice replaced the earlier one in silence: four pwfocus rows stopped
    running and the run stayed green (review2 N3). No row is defined
    twice, and row() itself refuses a taken one."""

    PROBES = ("savenet_probe.py", "disk_probe.py")

    @staticmethod
    def _probe_tree(name):
        path = os.path.join(ROOT, "tools", "harness", name)
        with open(path, encoding="utf-8") as fh:
            return ast.parse(fh.read(), path)

    def test_no_row_is_defined_twice(self):
        for name in self.PROBES:
            seen, twice = set(), []
            for node in ast.walk(self._probe_tree(name)):
                if not isinstance(node, ast.FunctionDef):
                    continue
                for deco in node.decorator_list:
                    if (isinstance(deco, ast.Call)
                            and isinstance(deco.func, ast.Name)
                            and deco.func.id == "row" and deco.args
                            and isinstance(deco.args[0], ast.Constant)):
                        key = deco.args[0].value
                        if key in seen:
                            twice.append((key, deco.lineno))
                        seen.add(key)
            self.assertTrue(seen, name)
            self.assertEqual(twice, [], name)

    def test_row_refuses_a_taken_number(self):
        for name in self.PROBES:
            tree = self._probe_tree(name)
            found = [node for node in tree.body
                     if isinstance(node, ast.FunctionDef)
                     and node.name == "row"]
            self.assertEqual(len(found), 1, name)
            space = {"ROWS": {}}
            exec(compile(ast.Module(body=found, type_ignores=[]), name,
                         "exec"), space)
            space["row"](1)(lambda: None)
            with self.assertRaises(ValueError, msg=name):
                space["row"](1)(lambda: None)


class TestTheLandingNoteIsGone(unittest.TestCase):
    """The In selection line went with its branch (his "delete it",
    2026-12-01), and with it the only writer of findui's landing note: the
    note plumbing that carried it -- the window state's `note`, act()'s
    queue field, _perform's and _said_find_all's note branches -- is gone
    too (the decisions review's F5)."""

    def test_no_note_is_carried(self):
        source = _read("findui.py")
        self.assertNotIn("state.note", source)
        self.assertNotIn("self.note", source)
        defs = _defs(_tree("findui.py"))
        for name in ("_perform", "_said_find_all"):
            self.assertNotIn("note", [a.arg for a in defs[name].args.args],
                             name)
        self.assertIn("state.queue.append((verb, query))",
                      _code(defs["act"]))


class TestThePictureScan(unittest.TestCase):
    """Copy > Image's scan (design v4.1 on v4, rows 3.17 and 3.18): what its
    script must never hold, and the resume loop it must leave alone."""

    def scan_script(self):
        """Every string literal of renderer.py's _PICTURE_DEVICE_JS and
        _PICTURES_JS (the second is _OPEN_JS + the first + its own)."""
        texts = []
        for node in _tree("renderer.py").body:
            if isinstance(node, ast.Assign) and any(
                    isinstance(t, ast.Name) and t.id in (
                        "_PICTURE_DEVICE_JS", "_PICTURES_JS")
                    for t in node.targets):
                texts += [n.value for n in ast.walk(node.value)
                          if isinstance(n, ast.Constant)
                          and isinstance(n.value, str) and "\n" in n.value]
        self.assertEqual(len(texts), 2)
        return "\n".join(texts)

    def scan_own(self):
        """_PICTURES_JS's own part: what follows _PICTURE_DEVICE_JS."""
        for node in _tree("renderer.py").body:
            if isinstance(node, ast.Assign) and any(
                    isinstance(t, ast.Name) and t.id == "_PICTURES_JS"
                    for t in node.targets):
                texts = [n.value for n in ast.walk(node.value)
                         if isinstance(n, ast.Constant)
                         and isinstance(n.value, str) and "\n" in n.value]
                self.assertEqual(len(texts), 1)
                return texts[0]
        self.fail("no _PICTURES_JS")

    def test_the_scan_walks_no_text(self):
        """Row 3.33's wiring half (design v4.1 10.11): the scan's one pass
        hands the device no text handler, and there is no second pass."""
        own = self.scan_own()
        self.assertNotIn("text:", own)
        self.assertNotIn("glyphBoxes", own)
        self.assertEqual(own.count("pictureDevice("), 1)
        self.assertEqual(own.count(".run("), 1)

    def test_no_handler_that_breaks_mutool_and_no_decode(self):
        """beginTile and op_Do_form crash 1.23.10 (A1); toPixmap decodes,
        and a scan that decodes grows without bound (V3)."""
        script = self.scan_script()
        for name in ("beginTile", "op_Do_form", "toPixmap", "getSample"):
            self.assertNotIn(name, script)

    def test_the_page_is_read_from_its_display_list_without_its_marks(self):
        """Page.run draws nothing on 1.23.10, and the marks are not the
        page's content (U1, C32)."""
        script = self.scan_script()
        self.assertIn("page.toDisplayList(false)", script)
        self.assertNotIn("page.run(", script)
        self.assertEqual(script.count("toDisplayList("), 1)

    def test_resume_short_is_untouched_and_the_scan_does_not_use_it(self):
        """One record file per job (C33): a stopped job is split by the
        viewer, not resumed (row 3.17)."""
        defs = _defs(_tree("renderer.py"))
        self.assertEqual([a.arg for a in defs["_resume_short"].args.args],
                         ["wanted", "fetch", "count", "opens"])
        self.assertNotIn("_resume_short", _code(defs["MuPdfBackend.pictures"]))


class TestFindAllIsAList(unittest.TestCase):
    """Find All's list (find-all design v3.5, step 3; L17, L27, L28, T6,
    T7): the count is gone, its captions say what Find All does now, and
    the keys of the list are bound on the contexts the design names, in
    all three keymaps."""

    MAPS = ("Default (Linux).sublime-keymap",
            "Default (Windows).sublime-keymap",
            "Default (OSX).sublime-keymap")
    HANDOFF = {"Linux": ["ctrl+f", "ctrl+i", "ctrl+shift+i", "ctrl+h", "f3",
                         "shift+f3", "alt+f3"],
               "OSX": ["super+f", "super+i", "super+shift+i", "super+alt+f",
                       "f3", "shift+f3", "ctrl+super+g"]}

    @staticmethod
    def keymap(name):
        with open(src(name), encoding="utf-8") as f:
            return json.loads(strip_comments(f.read()))

    def test_no_count_command_is_left(self):
        """L17: no caption counts, and the Viewer has no count."""
        for name in os.listdir(ROOT):
            if name.endswith((".sublime-commands", ".sublime-menu")):
                self.assertNotIn("Count every match", _read(name), name)
        viewer = _defs(_tree("viewer.py"))
        for gone in ("Viewer.count_all", "Viewer._drive_count"):
            self.assertNotIn(gone, viewer)
        self.assertNotIn("_counting", _read("viewer.py"))

    def test_the_captions_say_list(self):
        with open(src("Default.sublime-commands"), encoding="utf-8") as f:
            palette = json.loads(strip_comments(f.read()))
        self.assertIn({"caption": "PdfPane: List every match (Find All)",
                       "command": "pdf_pane_find_all"}, palette)
        with open(src("Widget Context.sublime-menu"), encoding="utf-8") as f:
            menu = json.loads(strip_comments(f.read()))
        self.assertIn({"caption": "PdfPane: List every match",
                       "command": "pdf_pane_menu_find",
                       "args": {"do": "all"}}, menu)

    def test_the_list_keys_in_every_keymap(self):
        for name in self.MAPS:
            platform = name.split("(")[1].split(")")[0]
            bindings = self.keymap(name)

            def bound(command):
                return [b for b in bindings if b["command"] == command]
            follow = sorted(b["keys"][0]
                            for b in bound("pdf_pane_matches_follow"))
            self.assertEqual(follow, ["enter", "keypad_enter"], name)
            for b in bound("pdf_pane_matches_follow"):
                self.assertEqual(b["context"], [
                    {"key": "setting.pdf_pane_matches", "operand": True}])
            escape = bound("pdf_pane_matches_escape")
            # F2: the panel's Escape on the panel's own setting only.
            self.assertEqual([(b["keys"], b["context"]) for b in escape],
                             [(["escape"], [{"key":
                                             "setting.pdf_pane_matches_panel",
                                             "operand": True}])], name)
            handoff = bound("pdf_pane_matches_handoff")
            keys = self.HANDOFF["OSX" if platform == "OSX" else "Linux"]
            self.assertEqual([b["keys"][0] for b in handoff], keys, name)
            for b in handoff:
                self.assertEqual(b["context"], [
                    {"key": "setting.pdf_pane_matches_panel",
                     "operand": True}], name)
            clear = bound("pdf_pane_find_clear")
            self.assertEqual(len(clear), 1, name)
            self.assertIn({"key": "pdfpane_panel_shown", "operand": False},
                          clear[0]["context"], name)

    def test_the_handoff_runs_what_the_key_runs_in_a_tab(self):
        """C20: each handoff names the command its key has in a PDF tab
        (ctrl+h: the window command the replace panel is swapped for)."""
        for name in self.MAPS:
            bindings = self.keymap(name)
            in_tab = {b["keys"][0]: b["command"] for b in bindings
                      if b.get("context") == [{"key": "setting.pdf_pane_view",
                                               "operand": True}]}
            for b in bindings:
                if b["command"] != "pdf_pane_matches_handoff":
                    continue
                key, args = b["keys"][0], b["args"]
                if args.get("window"):
                    self.assertEqual(args["command"], "pdf_pane_no_replace")
                else:
                    self.assertEqual(args["command"], in_tab[key],
                                     "%s %s" % (name, key))


class TestF1NeverErasesTheSetting(unittest.TestCase):
    """F1 (his "ok", 2026-11-20; spec rows f6 and f12): every PdfPane buffer
    carries reload_file_on_change false, and nothing ever erases it -- an
    erase through any one view takes it off the whole buffer (measured, rig
    'F1 arms (2911739)' R-2, R-5) -- and nothing user-facing still says
    Sublime would ask: PdfPane's own ask decides."""

    FILES = ("boot.py", "pdfpane.py", "viewer.py", "declined.py",
             "savenet.py", "findui.py", "matches.py", "printing.py")

    def test_no_erase_of_the_setting(self):
        """f6's pin: no erase of reload_file_on_change anywhere (an erase at
        detach: R-2's erase arm)."""
        found = [name for name in self.FILES
                 if re.search(r"""erase\(\s*["']reload_file_on_change""",
                              _read(name))]
        self.assertEqual(found, [])

    def test_written_on_every_platform(self):
        """f1's pin by the text: y_everywhere writes it before atomic_save's
        Windows-only branch."""
        text = _read("viewer.py")
        body = text[text.index("def y_everywhere("):
                    text.index("def y_sweep(")]
        self.assertLess(body.index('"reload_file_on_change", False'),
                        body.index("if not on_windows():"))

    def test_f12_no_prose_says_sublime_would_ask(self):
        """f12: README and the settings file say what the tab does, not
        what Sublime would ask."""
        for name in ("README.md", "PdfPane.sublime-settings"):
            self.assertNotIn("Sublime would ask", _read(name), name)
        self.assertIn("unless the tab has unsaved marks, or",
                      _read("README.md"))
        self.assertIn("It does not when the tab has unsaved marks, or",
                      _read("PdfPane.sublime-settings"))


class TestOneSourceForIdentity(unittest.TestCase):
    """Find All's identity in one slot (find-all design v3.6, v3.7: 0.1,
    I8): in core/matches.py and core/listing.py nothing assigns a list's
    identity or a field of it but listing.Holder._set_identity; creation
    and every move go through it; matches.open's reuse test is List.same
    alone. viewer.py is out of scope on purpose: its own `self.identity`
    is the savenet file identity, another thing (ID-10)."""

    FIELDS = {"identity", "claim", "path", "query", "flags", "built",
              "buffer"}
    SETTER = "_set_identity"

    def assignments(self, name):
        """(owner, attribute) of every assignment to a field attribute in
        `name`, its owner the def it is in."""
        found = []

        def visit(node, owner):
            for child in ast.iter_child_nodes(node):
                inner = child.name if isinstance(
                    child, (ast.FunctionDef, ast.ClassDef)) else owner
                targets = []
                if isinstance(child, ast.Assign):
                    targets = child.targets
                elif isinstance(child, (ast.AugAssign, ast.AnnAssign)):
                    targets = [child.target]
                for target in targets:
                    for sub in ast.walk(target):
                        if isinstance(sub, ast.Attribute) \
                                and sub.attr in self.FIELDS:
                            found.append((owner, sub.attr))
                visit(child, inner)
        visit(_tree(name), None)
        return found

    def test_only_the_setter_assigns_identity(self):
        for name in ("matches.py", "listing.py"):
            stray = [hit for hit in self.assignments(name)
                     if hit != (self.SETTER, "identity")]
            self.assertEqual(stray, [], name)
        self.assertIn((self.SETTER, "identity"),
                      self.assignments("listing.py"))

    def test_creation_and_moves_go_through_the_setter(self):
        listing_defs = _defs(_tree("listing.py"))
        self.assertIn("self._set_identity(value)",
                      _code(listing_defs["Holder.move_identity"]))
        matches_defs = _defs(_tree("matches.py"))
        self.assertIn("self._set_identity(", _code(matches_defs["List._blank"]))
        self.assertIn("cls._blank(self, window, data)",
                      _code(matches_defs["List.carried"]))
        viewer_defs = _defs(_tree("viewer.py"))
        self.assertIn("sink._set_identity(",
                      _code(viewer_defs["Viewer.list_open"]))

    def test_open_reuses_by_same_alone(self):
        """matches.open's reuse test is held.same(...): no own path, query
        or flags pre-check in front of it (review 5)."""
        node = _defs(_tree("matches.py"))["open"]
        chains = []

        def visit(node, ifs):
            for child in ast.iter_child_nodes(node):
                if isinstance(child, ast.If):
                    if "held.same(" in ast.unparse(child.test):
                        chains.append(ifs + [child])
                    visit(child, ifs + [child])
                else:
                    visit(child, ifs)
        visit(node, [])
        self.assertEqual(len(chains), 1, "one reuse test")
        chain = chains[0]
        self.assertEqual(ast.unparse(chain[-1].test),
                         "held.same(viewer, session.query, session.flags)")
        for outer in chain[:-1]:
            refs = {sub.attr for sub in ast.walk(outer.test)
                    if isinstance(sub, ast.Attribute)}
            self.assertFalse(refs & {"path", "query", "flags", "claim",
                                     "buffer"}, ast.unparse(outer.test))

    def test_the_path_moves_in_one_place(self):
        """I15 (v3.7, ID-3): a Viewer's path is assigned in its __init__
        and in Viewer.set_path, nowhere else in viewer.py; follow_rename,
        Save As (flush_pending's `into`) and own_name's case adopt call
        set_path, which moves every list's path."""
        tree = _tree("viewer.py")
        owners = []

        def visit(node, owner):
            for child in ast.iter_child_nodes(node):
                inner = owner
                if isinstance(child, ast.ClassDef):
                    inner = child.name
                elif isinstance(child, ast.FunctionDef):
                    inner = "%s.%s" % (owner, child.name) if owner \
                        else child.name
                if isinstance(child, (ast.Assign, ast.AugAssign)):
                    targets = child.targets if isinstance(
                        child, ast.Assign) else [child.target]
                    for target in targets:
                        if isinstance(target, ast.Attribute) \
                                and target.attr == "path":
                            owners.append(owner)
                visit(child, inner)
        visit(tree, None)
        self.assertEqual(sorted(owners), ["Viewer.__init__",
                                          "Viewer.set_path"])
        defs = _defs(tree)
        self.assertIn("viewer.set_path(new)", _code(defs["follow_rename"]))
        self.assertIn("viewer.set_path(name)", _code(defs["own_name"]))
        self.assertIn("self.set_path(into)",
                      _code(defs["Viewer.flush_pending"]))
        self.assertIn("sub.sink.move_identity(path=new)",
                      _code(defs["Viewer.set_path"]))

    def test_rule_r_has_one_judge_and_one_wording(self):
        """Rule R (his, 2026-11-30; PLAN "Rule R"): one judge, one wording.
        synctex.verdict is called by the Viewer's sync_verdict alone;
        forward search, inverse search and Find All's lookups and the
        warm-up go through it; the build's time is the Viewer's built_ns
        (_shown_build) -- our own marks save is no build (S11, B13). Every line's words come from synctex.stale_words:
        no other module says "older than", "another build", "may not
        belong" or "rebuild it" about the data. The old rule is gone."""
        defs = _defs(_tree("viewer.py"))
        callers = []
        for name in ("viewer.py", "pdfpane.py", "matches.py"):
            def walk(node, stack, name=name):
                for child in ast.iter_child_nodes(node):
                    if isinstance(child, (ast.FunctionDef, ast.ClassDef)):
                        walk(child, stack + [child.name])
                        continue
                    if isinstance(child, ast.Call):
                        func = ast.unparse(child.func)
                        if func.endswith(("synctex.verdict",
                                          "sync_verdict")):
                            callers.append((name, ".".join(stack), func))
                    walk(child, stack)
            walk(_tree(name), [])
        self.assertEqual(sorted(callers), sorted([
            ("viewer.py", "Viewer.sync_verdict", "synctex.verdict"),
            ("viewer.py", "Viewer._run_forward", "self.sync_verdict"),
            ("viewer.py", "Viewer._lookup_source", "self.sync_verdict"),
            ("viewer.py", "Viewer.warm_sync.warm", "self.sync_verdict")]))
        self.assertIn("built_ns", _code(defs["Viewer._shown_build"]))
        for name in ("viewer.py", "pdfpane.py", "matches.py"):
            text = _read(name)
            for old in ("staleness(", "STALE_SLACK", "_duration("):
                self.assertNotIn(old, text, (name, old))
            words = "\n".join(value for _owner, value
                              in _code_strings(_tree(name)))
            for old in ("older than", "another build", "may not belong",
                        "DVI build", "rebuild it)", "links may be off"):
                self.assertNotIn(old, words, (name, old))
        self.assertEqual(_read("viewer.py").count("synctex.stale_words("), 2)
        self.assertEqual(_read("matches.py").count("synctex.stale_words("), 1)
        self.assertEqual(_read("pdfpane.py").count("synctex.stale_words("), 0)
        self.assertEqual(_read("status.py").count("synctex.stale_words("), 0)

    def test_rule_r_reads_no_file_on_the_ui_thread(self):
        """Rule R's UI-thread readers -- Find All's link scope and its note
        -- take the worker's last verdict and the answer's own sentence:
        no stat, no open, no synctex read there (C1)."""
        mdefs = _defs(_tree("matches.py"))
        vdefs = _defs(_tree("viewer.py"))
        for code in (_code(mdefs["_link_scope"]), _code(mdefs["_stale_note"]),
                     _code(vdefs["Viewer.shown_stale"])):
            for read in ("open(", "os.", "stat(", "newest_sidecar",
                         "sidecar_facts", "build_facts", "verdict("):
                self.assertNotIn(read, code)
        self.assertIn("viewer.shown_stale()", _code(mdefs["_link_scope"]))

    def test_own_saves_are_written_by_our_save_alone(self):
        """B6, B12 (v3.9, 0.7): the own-saves record is written at one
        place, Viewer._claim, under its by_save test, and at once (no
        timer); its reserved PDF-carried source is asked before the record
        (C64)."""
        calls = []
        for name in _core_files():
            def walk(node, stack, name=name):
                for child in ast.iter_child_nodes(node):
                    if isinstance(child, (ast.FunctionDef, ast.ClassDef)):
                        walk(child, stack + [child.name])
                        continue
                    if isinstance(child, ast.Call) and ast.unparse(
                            child.func).endswith("record_own_save"):
                        calls.append((name, ".".join(stack)))
                    walk(child, stack)
            walk(_tree(name), [])
        self.assertEqual(calls, [("viewer.py", "Viewer._claim")])
        defs = _defs(_tree("viewer.py"))
        claim = _code(defs["Viewer._claim"])
        self.assertIn("if by_save and st is not None and (self.built_ns is "
                      "not None):\n    record_own_save(self.path, st, "
                      "self.built_ns)", claim)
        self.assertNotIn("set_timeout", _code(defs["record_own_save"]))
        self.assertIn("unique=True", _code(defs["record_own_save"]))

    def test_the_own_saves_bound_is_places_bound(self):
        """Review 7's r7-16: the own-saves bound is 250 documents, the
        number places.json keeps (PLACES_MAX), pinned."""
        bound = _module_assign("viewer.py", "OWN_SAVES_MAX")
        self.assertEqual(ast.unparse(bound), "PLACES_MAX")
        self.assertEqual(ast.literal_eval(
            _module_assign("viewer.py", "PLACES_MAX")), 250)


class TestTheReopenFlag(unittest.TestCase):
    """find-all v3.18 (R5, Z24): the one new open parameter,
    `add_to_selection`, is off by default on open_at, open_pdf and
    _open_pdf; in core/ it is passed only to forward it (open_at to both its
    opens, open_pdf to _open_pdf, _open_pdf's own retry), and Find All's
    reopen of a closed PDF alone asks for it. Every other open reaches
    new_file with today's flags."""

    ROUTE = ("open_at", "open_pdf", "_open_pdf")

    def test_off_by_default(self):
        for module, name in (("pdfpane.py", "open_at"),
                             ("viewer.py", "open_pdf"),
                             ("viewer.py", "_open_pdf")):
            args = _defs(_tree(module))[name].args
            # _open_pdf's last is R-REOPEN's `keep` (the tool map's step 6),
            # None by default; add_to_selection is the one before it.
            last = -2 if name == "_open_pdf" else -1
            if name == "_open_pdf":
                self.assertEqual(args.args[-1].arg, "keep")
                self.assertIsNone(args.defaults[-1].value)
            self.assertEqual(args.args[last].arg, "add_to_selection", name)
            self.assertIs(args.defaults[last].value, False, name)

    def test_asked_once_and_forwarded_only(self):
        passed = []
        for module in _core_files():
            for where, node in _defs(_tree(module)).items():
                for call in ast.walk(node):
                    if not isinstance(call, ast.Call):
                        continue
                    func = call.func
                    callee = func.attr if isinstance(func, ast.Attribute) \
                        else getattr(func, "id", None)
                    if callee not in self.ROUTE:
                        continue
                    for keyword in call.keywords:
                        if keyword.arg == "add_to_selection":
                            passed.append((module, where, callee,
                                           ast.unparse(keyword.value)))
                    if callee == "_open_pdf" and len(call.args) >= 6:
                        passed.append((module, where, callee,
                                       ast.unparse(call.args[5])))
        self.assertEqual(sorted(passed), sorted([
            ("matches.py", "List._open", "open_at", "join"),
            # The forward search's join, every route (openinpdf rev 3,
            # 4.1): by where the PDF is, _join_wanted.
            ("pdfpane.py", "PdfPaneForwardSearchCommand._search_on",
             "open_at", "join"),
            ("pdfpane.py", "open_at", "open_pdf", "add_to_selection"),
            ("pdfpane.py", "open_at", "open_pdf", "add_to_selection"),
            # R-REOPEN (the tool map's step 6): the tab was one of two or
            # more selected sheets; its deferred open forwards it.
            ("pdfpane.py", "reopen_now", "_open_pdf", "joins"),
            ("viewer.py", "_open_kept", "_open_pdf", "add_to_selection"),
            ("viewer.py", "_open_pdf", "_open_pdf", "add_to_selection"),
            ("viewer.py", "open_pdf", "_open_pdf", "add_to_selection")]))

    def test_new_files_flags(self):
        # _new_tab: the one new_file of both opens, _open_pdf's and
        # R-REOPEN's _open_kept (the tool map's step 6).
        viewer = _defs(_tree("viewer.py"))
        body = _code(viewer["_new_tab"])
        self.assertIn("window.new_file(flags=(sublime.TRANSIENT if transient "
                      "else 0) | (sublime.ADD_TO_SELECTION if "
                      "add_to_selection else 0))", body)
        for name in ("_open_pdf", "_open_kept"):
            self.assertIn("_new_tab(window, path, transient, "
                          "add_to_selection)", _code(viewer[name]), name)


class TestTheFold(unittest.TestCase):
    """The fold (2026-11-20) and inline pages after it (freeze/inline-
    design.md, 'Round 3'): the file and source pins of rows fo2, fo9, fo10
    and, inline, ib9 (the shield, fo5's file) and ib10 (fo6 widened)."""

    SETTINGS = "PdfPane Pages.sublime-settings"

    def test_ib9_the_shield(self):
        """Row ib9: beside the syntax, the syntax's base name (how Sublime
        matches a syntax-specific file), exactly the PDF tabs' own font:
        size 11 in Consolas (S3; "" drew the titles serif and the gap a
        pixel larger: rig 'Inline build (a27780d)', RB-I1)."""
        syntax = TestPageSyntax.SYNTAX
        self.assertEqual(os.path.splitext(self.SETTINGS)[0],
                         os.path.splitext(syntax)[0])
        self.assertEqual(os.path.dirname(src(self.SETTINGS)),
                         os.path.dirname(src(syntax)))
        with open(src(self.SETTINGS), encoding="utf-8") as fh:
            self.assertEqual(json.loads(strip_comments(fh.read())),
                             {"font_size": 11, "font_face": "Consolas"})

    #: A write or an erase of font_size or font_face, any quoting, through
    #: any object.
    FONT_WRITE = re.compile(
        r"""\.(set|erase)\(\s*['"]font_(size|face)['"]""")

    def test_fo6_no_view_s_font_size_is_written_or_erased(self):
        """fo6, widened by ib10: the font comes from the shield alone. A
        write costs a full re-layout, identical writes included (0.1-0.15 s
        on big20k, rig RX); reads are allowed."""
        for name in ["boot.py"] + _core_files():
            for number, line in enumerate(_read(name).splitlines(), 1):
                self.assertIsNone(self.FONT_WRITE.search(line),
                                  "%s:%d %s" % (name, number, line.strip()))

    def test_fo6_the_pattern_sees_a_write(self):
        for line in ('own.set("font_size", 1)', "s.erase('font_size')",
                     'view.settings().set( "font_size", 11)',
                     'own.set("font_face", "Consolas")'):
            self.assertIsNotNone(self.FONT_WRITE.search(line), line)
        self.assertIsNone(self.FONT_WRITE.search('s.get("font_size")'))

    def test_fo2_no_title_reads_the_line_height(self):
        """The header's px are pinned (overlay.header): apply_phantoms,
        title and html read no line height."""
        viewer = _defs(_tree("viewer.py"))
        for name in ("Viewer.apply_phantoms", "Viewer.title", "Viewer.html"):
            self.assertNotIn("line_height(", _code(viewer[name]), name)
        self.assertIn("head=self.title(i)", _code(viewer["Viewer.html"]))

    def test_fo9_the_removed_paths(self):
        """Viewer's re-title on a line-height change and its record are
        gone (matches.py's own, unrelated `_retitle` stays)."""
        source = _read("viewer.py")
        self.assertNotIn("_retitle", source)
        self.assertNotIn("_title_line_height", source)
        self.assertIn("def _retitle(", _read("matches.py"))

    def test_fo10_the_scroll_keys_move_by_the_viewport(self):
        """pdf_pane_scroll moves by viewport fractions, unchanged at a 4 px
        line: no line height in the command or the move it calls."""
        run = _code(_defs(_tree("pdfpane.py"))["PdfPaneScrollCommand.run"])
        self.assertIn("place.scroll_by(float(amount) * "
                      "self.view.viewport_extent()[1])", run)
        self.assertNotIn("line_height", run)
        self.assertNotIn("line_height",
                         _code(_defs(_tree("viewer.py"))["Place.scroll_by"]))


class TestTheDetachErasesThePages(unittest.TestCase):
    """The fold's BS-5 (row fo7 (c) and its one rule): every Plain Text of
    the detach goes through _to_plain_text, which erases the pages under
    the Viewer's own key first; boot's key is core's."""

    def test_fo7c_one_key(self):
        boot = TestTheMarkAndTheDetach.constants("boot.py")
        viewer = TestTheMarkAndTheDetach.constants("viewer.py")
        self.assertEqual(ast.literal_eval(boot["PHANTOM_KEY"]),
                         ast.literal_eval(viewer["PHANTOM_KEY"]))
        self.assertIn("self.ps = sublime.PhantomSet(view, PHANTOM_KEY)",
                      _code(_defs(_tree("viewer.py"))["Viewer.__init__"]))

    def test_fo7_one_rule_the_erase_first(self):
        boot = _defs(_tree("boot.py"))
        helper = [ast.unparse(x) for x in boot["_to_plain_text"].body[1:]]
        self.assertEqual(len(helper), 2, helper)
        self.assertIn("views[0].erase_phantoms(PHANTOM_KEY)", helper[0])
        self.assertEqual(helper[1], "_each(views, lambda view: "
                                    "view.assign_syntax(PLAIN_TEXT))")
        source = _read("boot.py")
        self.assertEqual(source.count("assign_syntax(PLAIN_TEXT)"), 1)
        self.assertEqual(_code(boot["_detach_group"]).count(
            "_to_plain_text(views)"), 3)


class TestTheRebuildStart(unittest.TestCase):
    """The rebuild start (2026-11-20, his decision "2s is ok";
    loading/design.md, 'Rebuild start, round 2'): the pins of rows rs9,
    rs14 and rs15. The behaviour is savenet_probe row 270's."""

    VIEWER = _defs(_tree("viewer.py"))

    def test_rs15_one_string_stem(self):
        """start() and _say_rebuild write the one LOADING_LINE; the count
        and the final line share its stem; no inline literal of it."""
        constants = TestTheMarkAndTheDetach.constants("viewer.py")
        self.assertEqual(ast.literal_eval(constants["LOADING"]),
                         "PdfPane: loading %s")
        for name, tail in (("LOADING_LINE", "LOADING + '...'"),
                           ("LOADING_COUNT",
                            "LOADING + ' -- %s of %s pages read'"),
                           ("LOADING_DONE",
                            "LOADING_COUNT + '; laying them out...'")):
            self.assertEqual(ast.unparse(constants[name]), tail, name)
        for method in ("Viewer.start", "Viewer._say_rebuild"):
            self.assertIn("self._say_load(LOADING_LINE % os.path.basename("
                          "self.path))", _code(self.VIEWER[method]), method)
        literals = [n.value for n in ast.walk(_tree("viewer.py"))
                    if isinstance(n, ast.Constant) and isinstance(n.value, str)
                    and n.value.startswith("PdfPane: loading")]
        self.assertEqual(literals, ["PdfPane: loading %s"])

    def test_rs14_no_branch_on_the_threshold(self):
        """One code path for every value (0 included): REBUILD_LINE_S is
        read once, as the timer's delay in reload(), and nowhere else."""
        uses = [(name, ast.unparse(node)) for name, node in self.VIEWER.items()
                for node in ast.walk(node) if isinstance(node, ast.Name)
                and node.id == "REBUILD_LINE_S"]
        self.assertEqual([name for name, _ in uses], ["Viewer.reload"])
        self.assertIn("sublime.set_timeout(lambda: self._say_rebuild(gen, "
                      "ended), int(max(0, REBUILD_LINE_S) * 1000))",
                      _code(self.VIEWER["Viewer.reload"]))

    def test_rs9_a_kept_tab_s_reload_is_a_load(self):
        """A kept tab's Reload (no Viewer) is reopen -> attach -> start(),
        whose LOADING_LINE is immediate -- never the rebuild's threshold."""
        run = _code(_defs(_tree("pdfpane.py"))["PdfPaneReloadCommand.run"])
        self.assertLess(run.index("V.reopen(tab)"),
                        run.index("viewer.reload()"))
        start = _code(self.VIEWER["Viewer.start"])
        self.assertLess(start.index("self._say_load(LOADING_LINE"),
                        start.index("self._end_old_lines()"))
        self.assertNotIn("REBUILD_LINE_S", start)
        self.assertNotIn("_say_rebuild", start)


class TestToolPaths(unittest.TestCase):
    """Explicit tool paths (toolpath/design.md, Round 2): the pins beside
    test_renderer's TestToolPaths and toolpath_probe."""

    def test_tp8_one_test_one_regex_one_line(self):
        """tp8 (DRY): find_tool's override and the sibling rule ask the one
        is_wsl_override; one regex knows a WSL UNC path; every line of a
        path not used goes through override_line (override_refused before
        the tool-trouble rename, F17), whose remedy is written once; the
        viewer derives siblings only through sibling_paths."""
        renderer = _defs(_tree("renderer.py"))
        for user in ("_override_tool", "sibling_paths"):
            self.assertIn("is_wsl_override(", ast.unparse(renderer[user]),
                          user)
        source = _read("renderer.py")
        self.assertEqual(source.count("wsl\\.localhost"), 1)
        self.assertEqual(source.count("Fix or clear that setting"), 1)
        override = ast.unparse(renderer["_override_tool"])
        self.assertIn("line = override_line(", override)
        self.assertIn("print(line)", override)
        self.assertEqual(override.count("print("), 1)
        overrides = ast.unparse(_defs(_tree("viewer.py"))["_tool_overrides"])
        self.assertIn("R.sibling_paths(", overrides)
        self.assertNotIn("isfile", overrides)

    def test_tp9_the_settings_text(self):
        """tp9: the tool paths' comment promises no "vice versa" (a Windows
        tool from a Linux Sublime), and its \\\\wsl.localhost example is
        JSON as written -- pasted, Sublime parses it."""
        text = _read("PdfPane.sublime-settings")
        self.assertNotIn("vice versa", text)
        example = re.search(r'"(\\\\\\\\wsl\.localhost[^"]*)"', text)
        self.assertIsNotNone(example)
        self.assertEqual(json.loads('"%s"' % example.group(1)),
                         "\\\\wsl.localhost\\Ubuntu-24.04"
                         "\\usr\\bin\\mutool")


def _owned_strings(name):
    """Every str constant of core/`name` outside docstrings, with its owner:
    the def or class it is in ("Class.method", nested defs by the
    outermost), or the module-level name it is assigned to."""
    found = []

    def docstring(node):
        body = getattr(node, "body", None)
        if body and isinstance(body[0], ast.Expr) \
                and isinstance(body[0].value, ast.Constant) \
                and isinstance(body[0].value.value, str):
            return body[0]
        return None

    def walk(node, owner, skip):
        for child in ast.iter_child_nodes(node):
            if child is skip:
                continue
            here = owner
            if isinstance(child, (ast.FunctionDef, ast.ClassDef)):
                here = child.name if owner is None else (
                    "%s.%s" % (owner, child.name) if isinstance(
                        node, ast.ClassDef) else owner)
                walk(child, here, docstring(child))
                continue
            if owner is None and isinstance(child, ast.Assign):
                here = ",".join(t.id for t in child.targets
                                if isinstance(t, ast.Name))
            if isinstance(child, ast.Constant) and isinstance(child.value,
                                                              str):
                found.append((here, child.value))
            walk(child, here, None)
    tree = _tree(name)
    walk(tree, None, docstring(tree))
    return found


class TestToolTrouble(unittest.TestCase):
    """Tool trouble on every surface (synctex-status design.md, Round 3):
    the pins beside test_renderer's TestToolTrouble and
    tool_trouble_probe."""

    MODULES = sorted(n for n in os.listdir(CORE) if n.endswith(".py"))

    def test_tp20_each_phrase_has_one_writer(self):
        """tp20 (R3-2, F5, Re-check R9): each counted phrase is written in
        one string constant across core/, outside docstrings, by its one
        owner; the constants' own texts are pinned."""
        owned = [(module, owner, text) for module in self.MODULES
                 for owner, text in _owned_strings(module)]
        look_again = _constant("renderer.py", "LOOK_AGAIN")
        synctex_again = _constant("renderer.py", "SYNCTEX_LOOK_AGAIN")
        for phrase, owner in (
                ("does not work", "DOES_NOT_WORK"),
                ("did not answer", "DID_NOT_ANSWER"),
                ("Fix or clear that setting", "override_line"),
                (look_again, "LOOK_AGAIN"),
                (synctex_again, "SYNCTEX_LOOK_AGAIN"),
                ("WSL could not be asked for", "WSL_NOT_ASKED"),
                ("PdfPane stopped its probe after", "STOPPED_AFTER"),
                ("could not be started (", "override_line"),
                # review F7: each repeated phrase once, a constant and tails
                ("failed its JavaScript check", "JS_CHECK"),
                # _owned_strings reads single constants: the users'
                # ' -- ' is another constant (status-report rev 3.1, r3a2 #9).
                ('see "PdfPane: Status"', "SEE_STATUS"),
                ("PATH answered, and", "_search_entry"),
                ("backend was requested", "_no_backend_text"),
                ("printing with Poppler needs pdftocairo",
                 ("printing.py", "_NEEDS_PDFTOCAIRO")),
                ("which can only render pages",
                 ("viewer.py", "Viewer.announce_backend")),
                ("view only (", "VIEW_ONLY"),
                ("cannot read outlines", ("pdfpane.py", "outline_sentence"))):
            with self.subTest(phrase=phrase):
                writers = [(m, o) for m, o, text in owned if phrase in text]
                where = owner if isinstance(owner, tuple) else (
                    "renderer.py", owner)
                self.assertEqual(writers, [where])
        # "X could not be started" is one constant's, the second owner of
        # those words (R3-2's table): tool_trouble's for a set path, and
        # since xplat-fix D0 the UNSTARTABLE verdict's and search entry's
        # short form too (unstartable_short).
        self.assertEqual([(m, o) for m, o, text in owned
                          if text == "%s could not be started"],
                         [("renderer.py", "NOT_STARTED_SHORT")])
        self.assertEqual(look_again, 'PdfPane looks again when "backend", '
                         '"mutool_path" or "pdftoppm_path" changes, or at a '
                         'restart of Sublime.')
        self.assertEqual(synctex_again, "PdfPane looks for synctex again at "
                         'its next use after "synctex" or "synctex_path" '
                         "changes, or after a restart of Sublime.")
        for name, text in (("DID_NOT_ANSWER", "%s did not answer"),
                           ("WSL_NOT_ASKED", "WSL could not be asked for %s"),
                           ("STOPPED_AFTER",
                            "PdfPane stopped its probe after %g s")):
            self.assertEqual(_constant("renderer.py", name), text)

    def test_tp24_one_choice_each(self):
        """tp24: the four sites take their clause from backend_clause; Q3
        reads WSL's stderr through wsl_exec_failure; Find All's two absent
        pauses choose their cause through _pause_absent."""
        for module, name in (("viewer.py", "Viewer.announce_backend"),
                             ("pdfpane.py", "outline_sentence"),
                             ("printing.py", "start_print"),
                             ("status.py", "why_not")):
            with self.subTest(name):
                self.assertIn("backend_clause(",
                              _code(_defs(_tree(module))[name]))
        renderer = _defs(_tree("renderer.py"))
        self.assertIn("_wsl_search_reason(", _code(renderer["find_tool"]))
        self.assertIn("wsl_exec_failure(",
                      _code(renderer["_wsl_search_reason"]))
        matches = _defs(_tree("matches.py"))
        self.assertIn("self._pause_absent()", _code(matches["List._may_look"]))
        done = next(node for node in ast.walk(matches["List._ask"])
                    if isinstance(node, ast.FunctionDef)
                    and node.name == "done")
        self.assertIn("self._pause_absent()", _code(done))

    def test_tp25_the_readme_says_each_cause(self):
        """tp25 (F4, row 27), as the user README of 2026-12-16 words it:
        README no longer quotes Find All's pause for each synctex cause;
        the list's header says it, from matches.PAUSED. README promises
        that the header says why, where a path that does not run is said,
        and when PdfPane looks again."""
        readme = " ".join(_read("README.md")
                          .replace("`", "").replace("**", "").split())
        for sentence in (
                "when synctex cannot be used, the header says why and what "
                "to do.",
                "A path that does not run is said in the console, in "
                "PdfPane: Status, and wherever the missing tool is "
                "reported.",
                # The tool map: its maps feed the look too (R-LOOK).
                "PdfPane looks for mutool and Poppler again when backend "
                "or a tool path changes, and for synctex at its next use "
                "after synctex or a synctex path changes; a restart looks "
                "again for all."):
            self.assertIn(sentence, readme)


class TestOutlineTrust(unittest.TestCase):
    """Outlines of damaged PDFs (outline-trust/design.md, Round 3): the pin
    beside test_renderer's TestOutlineTrust and outline_probe."""

    def test_ot7_one_sentence_helper(self):
        """ot7 (DRY): the outline command's run, its wait and _show say
        what they say through outline_sentence, and no sentence about an
        outline that cannot be shown is written anywhere else."""
        defs = _defs(_tree("pdfpane.py"))
        sentence = ast.unparse(defs["outline_sentence"])
        for phrase in ("loops back on itself", "breaks off at its first entry",
                       "points to a page in this PDF", "has no outline",
                       "could not be read"):
            self.assertIn(phrase, sentence, phrase)
        for name in ("run", "_wait", "_show"):
            code = ast.unparse(defs["PdfPaneOutlineCommand." + name])
            self.assertIn("outline_sentence(viewer)", code, name)
            for phrase in ("has no outline", "could not be read",
                           "loops back"):
                self.assertNotIn(phrase, code, name)


class TestSectionDrop(unittest.TestCase):
    """The section drop, Part 1 (section/design.md 'Part 1 -- build spec'):
    the pins beside section_probe's and test_renderer's behaviour rows."""

    def test_p17_one_test_of_unavailability(self):
        """p17 (F9): the outline command's run and its wait test whether the
        outline will not come through ONE helper, and neither lists states
        of its own -- so a state added there reaches both."""
        defs = _defs(_tree("pdfpane.py"))
        self.assertIn("_outline_unavailable", defs)
        for name in ("run", "_wait"):
            code = ast.unparse(defs["PdfPaneOutlineCommand." + name])
            self.assertIn("_outline_unavailable(viewer)", code, name)
            for state in ("failed", "unsupported"):
                self.assertNotIn("'%s'" % state, code, name)

    def test_p14_the_gate_is_the_class(self):
        """p14 (A5): the read asks the backend's class for geometry_outline,
        as the progress count does, never the instance -- a stand-in that
        forwards names by __getattr__ keeps its geometry() and its gate."""
        code = ast.unparse(_defs(_tree("viewer.py"))["Viewer._read_geometry"])
        self.assertIn("getattr(type(self.backend), 'geometry_outline', None)",
                      code)
        self.assertNotIn("getattr(self.backend, 'geometry_outline'", code)


class TestInlinePages(unittest.TestCase):
    """Inline pages (2026-11-20; freeze/inline-design.md, 'Round 3 -- build
    spec'): the file and source pins of rows ib4 and ib6."""

    def test_ib4_the_defaults_are_one_pair(self):
        """The shipped settings and the README carry overlay's
        DEFAULT_PAGE_GAP and DEFAULT_TITLE_SIZE."""
        overlay = TestTheMarkAndTheDetach.constants("overlay.py")
        gap = ast.literal_eval(overlay["DEFAULT_PAGE_GAP"])
        size = ast.literal_eval(overlay["DEFAULT_TITLE_SIZE"])
        with open(src("PdfPane.sublime-settings"), encoding="utf-8") as fh:
            shipped = json.loads(strip_comments(fh.read()))
        self.assertEqual((shipped["page_gap"], shipped["page_title_size"]),
                         (gap, size))
        readme = " ".join(_read("README.md").split())
        self.assertIn("`page_gap` (%d by default" % gap, readme)
        self.assertIn("`page_title_size` (%d by default" % size, readme)

    def test_ib6_no_x_consumer_reaches_the_pad_but_through_paper_left(self):
        """Row ib6's pin: `_pad` is read only where the html is built
        (html, apply_phantoms, and a composite spacer's sheets and their
        memo key, the drawn window's) and in paper_left itself; every
        point_pt passes paper_left()."""
        for name in ("viewer.py", "pdfpane.py"):
            for fn, node in _defs(_tree(name)).items():
                code = _code(node)
                if fn in ("Viewer.paper_left", "Viewer.apply_phantoms",
                          "Viewer.html", "Viewer.__init__",
                          "Viewer._block_sheets", "Viewer._sheets_key"):
                    continue
                self.assertNotRegex(code, r"\b_pad\b", "%s %s" % (name, fn))
            source = _read(name)
            calls = source.count("point_pt(")
            through = len(re.findall(
                r"point_pt\(x, y, (?:self|viewer)\.paper_left\(\)\)", source))
            self.assertEqual(through, calls, name)

    # Every entry of build 4215's Default (<platform>).sublime-mousemap
    # whose press runs drag_select, in Default's order: (button, count,
    # modifiers, press_args), None where Default has no such key. Copied
    # from the 4215 package 2026-11-21, not computed from the product.
    _DRAGS_WINDOWS_LINUX = [
        ("button1", 1, None, None),
        ("button1", 1, ["ctrl"], {"additive": True}),
        ("button1", 1, ["alt"], {"subtractive": True}),
        ("button1", None, ["shift"], {"extend": True}),
        ("button1", None, ["shift", "ctrl"],
         {"additive": True, "extend": True}),
        ("button1", 2, None, {"by": "words"}),
        ("button1", 2, ["ctrl"], {"by": "words", "additive": True}),
        ("button1", 2, ["alt"], {"by": "words", "subtractive": True}),
        ("button1", 3, None, {"by": "lines"}),
        ("button1", 3, ["ctrl"], {"by": "lines", "additive": True}),
        ("button1", 3, ["alt"], {"by": "lines", "subtractive": True}),
        ("button1", None, ["alt", "shift"], {"by": "columns"}),
        ("button1", None, ["ctrl", "alt", "shift"],
         {"by": "columns", "additive": True}),
        ("button2", None, ["shift"], {"by": "columns"}),
        ("button2", None, ["shift", "ctrl"],
         {"by": "columns", "additive": True}),
        ("button2", None, ["shift", "alt"],
         {"by": "columns", "subtractive": True}),
    ]
    _DRAGS = {
        "Windows": _DRAGS_WINDOWS_LINUX + [
            ("button3", None, None, {"by": "columns"}),
            ("button3", None, ["ctrl"], {"by": "columns", "additive": True}),
            ("button3", None, ["alt"],
             {"by": "columns", "subtractive": True}),
            # Default's release command (expand_selection to the line) is
            # not carried: only the press is bound.
            ("button1", 1, ["button2"], None),
        ],
        "Linux": list(_DRAGS_WINDOWS_LINUX),
        "OSX": [
            ("button1", 1, None, None),
            ("button1", None, ["shift"], {"extend": True}),
            ("button1", 1, ["super"], {"additive": True}),
            ("button1", 1, ["shift", "super"], {"subtractive": True}),
            ("button1", 2, None, {"by": "words"}),
            ("button1", 2, ["super"], {"by": "words", "additive": True}),
            ("button1", 2, ["shift", "super"],
             {"by": "words", "subtractive": True}),
            ("button1", 3, None, {"by": "lines"}),
            ("button1", 3, ["super"], {"by": "lines", "additive": True}),
            ("button1", 3, ["shift", "super"],
             {"by": "lines", "subtractive": True}),
            ("button1", None, ["alt"], {"by": "columns"}),
            ("button1", None, ["alt", "super"],
             {"by": "columns", "additive": True}),
            ("button1", None, ["alt", "shift", "super"],
             {"by": "columns", "subtractive": True}),
            ("button3", None, None, {"by": "columns"}),
            ("button3", None, ["super"], {"by": "columns", "additive": True}),
            ("button3", None, ["shift", "super"],
             {"by": "columns", "subtractive": True}),
        ],
    }

    def test_ib12_the_press_is_blocked_by_the_mousemap(self):
        """Row ib12 (inline pages, S6 as decided: the rig's arm B2f, then the
        review's F1 and F2, then re-check R2-1): each platform's mousemap
        mirrors Sublime's own Default mousemap -- every entry whose press
        runs drag_select, with Default's button, count, modifiers and
        arguments, in Default's order -- bound to pdf_pane_press, each only
        in the page syntax's scope, not Find All's list
        (text.pdfpane.matches), whose clicks stay Sublime's and its own.
        Entries running other commands (Linux's middle-button paste, macOS's
        ctrl+click menu, the menus, the wheel, buttons 4 and up) are not
        bound."""
        context = [{"key": "selector", "operator": "equal",
                    "operand": "text.pdfpane - text.pdfpane.matches"}]
        for platform, drags in self._DRAGS.items():
            want = []
            for button, count, modifiers, press_args in drags:
                entry = {"button": button}
                if count is not None:
                    entry["count"] = count
                if modifiers is not None:
                    entry["modifiers"] = modifiers
                entry["press_command"] = "pdf_pane_press"
                if press_args is not None:
                    entry["press_args"] = press_args
                entry["context"] = context
                want.append(entry)
            name = "Default (%s).sublime-mousemap" % platform
            with open(src(name), encoding="utf-8") as fh:
                self.assertEqual(json.loads(strip_comments(fh.read())), want,
                                 name)
        self.assertIn("PdfPanePressCommand",
                      [n.name for n in _tree("pdfpane.py").body
                       if isinstance(n, ast.ClassDef)])

    def test_ib12_the_context_names_the_pages_alone(self):
        """F1: `text.pdfpane` alone also matched Find All's list (a scope
        selector matches by dotted prefix). The package's syntaxes under
        text.pdfpane are exactly the pages' and the list's, so the context
        `text.pdfpane - text.pdfpane.matches` names the pages alone."""
        scopes = {}
        for name in os.listdir(ROOT):
            if name.endswith(".sublime-syntax"):
                with open(src(name), encoding="utf-8") as fh:
                    found = re.search(r"(?m)^scope: (\S+)$", fh.read())
                scopes[name] = found.group(1)
        self.assertEqual(
            sorted(scope for scope in scopes.values()
                   if scope.split(".")[:2] == ["text", "pdfpane"]),
            ["text.pdfpane", "text.pdfpane.matches"])
        self.assertEqual(scopes["PdfPane Pages.sublime-syntax"],
                         "text.pdfpane")

    def test_ib12_no_put_back_is_left(self):
        """S6's first design (a viewport put-back around drag_select) is
        gone: the press never reaches drag_select."""
        source = _read("pdfpane.py") + _read("viewer.py")
        for gone in ("_press_seen", "_press_put_back", "press_viewport"):
            self.assertNotIn(gone, source)

    def test_f7_the_settings_reach_the_header(self):
        """The review's F7: plugin_loaded reads the header before any page
        is drawn, and every change of PdfPane's settings reads it again and
        redraws every open document, in that order."""
        pdfpane = _defs(_tree("pdfpane.py"))
        changed = [ast.unparse(x) for x in pdfpane["_settings_changed"].body]
        self.assertEqual(changed[:2], ["V.header_from_settings()",
                                       "V.regap_all()"])
        loaded = _code(pdfpane["plugin_loaded"])
        self.assertLess(loaded.index("V.header_from_settings()"),
                        loaded.index("V.carry_in"))

    def test_c1_a_settings_change_reaches_the_tick(self):
        """#4's C1: the tick's three settings are read through one cache
        (tick_setting), which every change of PdfPane's settings empties --
        in the one on_change PdfPane has on them, no second listener."""
        pdfpane = _defs(_tree("pdfpane.py"))
        changed = [ast.unparse(x) for x in pdfpane["_settings_changed"].body]
        self.assertIn("V.forget_tick_settings()", changed)
        source = _read("pdfpane.py")
        self.assertEqual(source.count("add_on_change(\"pdfpane\", "
                                      "_settings_changed)"), 1)
        viewer = _read("viewer.py")
        for key in ("poll_ms", "cache_budget_mb", "prefetch_pages"):
            self.assertEqual(viewer.count('_int_setting("%s"' % key), 0, key)
            self.assertEqual(viewer.count('tick_setting("%s"' % key), 1, key)


# ------------------------------------------------------ the stale find line

def _owned_nodes(tree):
    """(owner, node, parent) for every node of `tree`: owner is the
    module-level def or "Class.method" around it ("" at module level),
    nested defs and lambdas counting as their outer def's."""
    out = []

    def walk(node, owner, parent):
        out.append((owner, node, parent))
        for child in ast.iter_child_nodes(node):
            inner = owner
            if isinstance(node, ast.Module) and isinstance(
                    child, (ast.FunctionDef, ast.ClassDef)):
                inner = child.name
            elif isinstance(node, ast.ClassDef) and owner == node.name \
                    and isinstance(child, ast.FunctionDef):
                inner = "%s.%s" % (node.name, child.name)
            walk(child, inner, node)
    walk(tree, "", None)
    return out


def _docstrings(tree):
    """The ids of every docstring's Constant node in `tree`."""
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef,
                             ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) \
                    and isinstance(first.value, ast.Constant) \
                    and isinstance(first.value.value, str):
                found.add(id(first.value))
    return found


def _code_strings(tree):
    """(owner, text) of every string constant that is code, not a
    docstring (comments are not in the tree at all)."""
    skip = _docstrings(tree)
    return [(owner, node.value) for owner, node, _parent in _owned_nodes(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
            and id(node) not in skip]


def _called(node):
    """The name a Call calls: `f(...)` or `x.f(...)`, else None."""
    func = node.func
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return None


def _core_modules():
    return sorted(name for name in os.listdir(CORE) if name.endswith(".py"))


SEARCH_CALLS = ("start_search", "step_search")


def _search_copies(tree):
    """(owner, line) of every status_message whose argument carries what
    start_search or step_search returned, by a name assigned from one (or
    from such a name), a list it was appended to, or the call itself."""
    by_owner = {}
    for owner, node, _parent in _owned_nodes(tree):
        by_owner.setdefault(owner, []).append(node)
    found = []
    for owner, nodes in by_owner.items():
        tainted = set()

        def carries(expr):
            for sub in ast.walk(expr):
                if isinstance(sub, ast.Call) and _called(sub) in SEARCH_CALLS:
                    return True
                if isinstance(sub, ast.Name) and sub.id in tainted:
                    return True
            return False
        grown = True
        while grown:
            grown = False
            for node in nodes:
                targets, value = [], None
                if isinstance(node, (ast.Assign, ast.AnnAssign,
                                     ast.AugAssign)) and node.value:
                    targets = node.targets if isinstance(node, ast.Assign) \
                        else [node.target]
                    value = node.value
                elif isinstance(node, ast.Call) \
                        and isinstance(node.func, ast.Attribute) \
                        and node.func.attr in ("append", "extend", "insert") \
                        and isinstance(node.func.value, ast.Name):
                    targets, value = [node.func.value], node
                if value is None or not carries(value):
                    continue
                for target in targets:
                    for sub in ast.walk(target):
                        if isinstance(sub, ast.Name) \
                                and sub.id not in tainted:
                            tainted.add(sub.id)
                            grown = True
        for node in nodes:
            if isinstance(node, ast.Call) and _called(node) == \
                    "status_message" and any(carries(arg)
                                             for arg in node.args):
                found.append((owner, node.lineno))
    return found


class TestTheFindLineHasOneOwner(unittest.TestCase):
    """The stale find line (design 'Round 2', R2.1 and W-owner): the find
    key is written only by the two Viewer writers and erased only in them,
    the event timer, a Viewer's birth and STUCK_ERASED; the search's cursor
    is assigned on the Viewer only by _set_cursor, which says its line;
    findui posts no transient copy of a search's line but through
    _post_if_key_unseen; no find line says "on this page"."""

    WRITERS = {"Viewer._set_search_status", "Viewer.set_find_status"}
    ERASERS = WRITERS | {"Viewer.clear_find_status", "Viewer.start"}

    def key_uses(self, name):
        """(owner, how) for every FIND_STATUS_KEY a module refers to."""
        tree = _tree(name)
        uses = []
        for owner, node, parent in _owned_nodes(tree):
            named = (isinstance(node, ast.Name) and node.id ==
                     "FIND_STATUS_KEY") or (isinstance(node, ast.Attribute)
                                            and node.attr == "FIND_STATUS_KEY")
            if not named or isinstance(getattr(node, "ctx", None), ast.Store):
                continue
            if isinstance(parent, ast.Call) and node in parent.args:
                uses.append((owner, _called(parent)))
            elif isinstance(parent, ast.Tuple) and owner == "":
                uses.append((owner, "tuple"))
            else:
                uses.append((owner, type(parent).__name__))
        return uses

    def test_the_key_is_written_and_erased_only_by_its_owners(self):
        seen = set()
        for name in _core_modules():
            for owner, how in self.key_uses(name):
                seen.add((owner, how))
                if how in ("say", "set_status"):
                    self.assertIn(owner, self.WRITERS, (name, owner, how))
                elif how in ("unsay", "erase_status"):
                    self.assertIn(owner, self.ERASERS, (name, owner, how))
                else:
                    # STUCK_ERASED's tuple, at module level, is the only
                    # other use: stuck_clear erases it by that tuple. And
                    # Status's BAR_KEYS, which only reads it (status-report
                    # rev 3.1, 1.2).
                    self.assertIn((name, owner, how),
                                  (("viewer.py", "", "tuple"),
                                   ("status.py", "", "tuple")))
        # And both ways: each owner really does what it is listed for.
        for expected in (("Viewer._set_search_status", "say"),
                         ("Viewer._set_search_status", "unsay"),
                         ("Viewer.set_find_status", "say"),
                         ("Viewer.clear_find_status", "unsay"),
                         ("Viewer.start", "erase_status"),
                         ("", "tuple")):
            self.assertIn(expected, seen)
        stuck = _defs(_tree("viewer.py"))["stuck_clear"]
        self.assertIn("STUCK_ERASED", _code(stuck))

    def test_no_literal_key_name_in_code(self):
        pattern = re.compile(r"\bpdfpane_find\b")
        for name in _core_modules() + ["boot.py"]:
            for owner, text in _code_strings(_tree(name)):
                if pattern.search(text):
                    # The constant's own definition, and boot's copy in the
                    # removal's STATUS_KEYS (it erases them with no core;
                    # pinned equal by TestTheRemoval), and nothing else.
                    self.assertIn((name, owner, text),
                                  (("viewer.py", "", "pdfpane_find"),
                                   ("boot.py", "", "pdfpane_find")))

    def test_the_cursor_is_assigned_only_by_its_owner(self):
        found = []
        for name in _core_modules():
            if name == "pdftext.py":
                continue                # the model's own walk (R2.1)
            for owner, node, _parent in _owned_nodes(_tree(name)):
                targets = node.targets if isinstance(node, ast.Assign) \
                    else [node.target] if isinstance(
                        node, (ast.AugAssign, ast.AnnAssign)) else []
                for target in targets:
                    for sub in ast.walk(target):
                        if isinstance(sub, ast.Attribute) \
                                and sub.attr == "cursor":
                            found.append((name, owner))
        self.assertEqual(found, [("viewer.py", "Viewer._set_cursor")])

    def test_a_session_s_forget_goes_through_the_owner(self):
        forgets = 0
        by_owner = {}
        for owner, node, _parent in _owned_nodes(_tree("viewer.py")):
            by_owner.setdefault(owner, []).append(node)
        for owner, nodes in by_owner.items():
            for node in nodes:
                if not (isinstance(node, ast.Call)
                        and _called(node) == "forget"
                        and isinstance(node.func, ast.Attribute)):
                    continue
                receiver = ast.unparse(node.func.value)
                if receiver != "session" and not receiver.endswith("search"):
                    continue            # the scan's queue, not a session
                forgets += 1
                self.assertTrue(any(
                    isinstance(later, ast.Call)
                    and _called(later) == "_set_cursor"
                    and later.lineno > node.lineno for later in nodes),
                    "%s: %s.forget() with no _set_cursor after it"
                    % (owner, receiver))
        self.assertGreaterEqual(forgets, 1)

    def test_findui_posts_no_copy_of_a_search_line(self):
        self.assertEqual(_search_copies(_tree("findui.py")), [])
        # The prompt's answers go through the one helper (RM-away).
        calls = [owner for owner, node, _parent
                 in _owned_nodes(_tree("findui.py"))
                 if isinstance(node, ast.Call)
                 and _called(node) == "_post_if_key_unseen"]
        self.assertEqual(len(calls), 9, calls)

    def test_the_copy_finder_can_see_a_copy(self):
        """The instrument: each shape it must catch, caught."""
        for source in (
                "def f(v):\n m = v.step_search(1)\n"
                " if m:\n  sublime.status_message(m)\n",
                "def f(v):\n ms = []\n ms.append(v.start_search('q'))\n"
                " m = next((x for x in ms if x), '')\n"
                " sublime.status_message(m)\n",
                "def f(v):\n sublime.status_message(v.step_search(1))\n"):
            self.assertEqual(len(_search_copies(ast.parse(source))), 1,
                             source)
        self.assertEqual(_search_copies(ast.parse(
            "def f(v, note):\n v.step_search(1)\n"
            " sublime.status_message(note)\n")), [])

    def test_no_find_line_says_this_page(self):
        for owner, text in _code_strings(_tree("viewer.py")):
            self.assertNotIn("on this page", text, owner)

    def test_the_dead_sink_is_gone(self):
        for name in _core_modules():
            self.assertNotIn("status_sink", _read(name), name)


class TestToolMap(unittest.TestCase):
    """The tool map, step 4 (design rev 10.1): F15 retired (T21), every
    reader of "the" backend reading its PDF's location's (R-READERS, T22),
    and the settings saying the rule."""

    #: F15's sentences and causes, each gone with it (H1: per-instance
    #: tools in 1.0 replace F15's refusal).
    GONE = ("%s is inside WSL's %s, and %s: ",
            "PdfPane runs %s in your default WSL distribution",
            "is opened through WSL's %s",
            "PdfPane asks again next time", "in a WSL distribution other "
            "than your default", "which could not be asked for its default "
            "distribution", "Save As writes them to a copy on a Windows "
            "drive", "a mount of %s inside %s", "PdfPane runs %s in")

    def test_t21_f15_is_gone(self):
        """T21: no writer of S1/S1m/S2, no "distro" cause, no caller of a
        default-distribution cache, no `distro_cause`, no check_document,
        no keyword parser. Revert: any of them back."""
        owned = [(module, owner, text) for module in _core_files()
                 for owner, text in _owned_strings(module)]
        for fragment in self.GONE:
            with self.subTest(fragment):
                self.assertEqual([(m, o) for m, o, text in owned
                                  if fragment in text], [])
        for module in _core_files():
            source = _read(module)
            for name in ("distro_cause", "default_distro()", "wsl_distro(",
                         "check_document", "forget_default", "OtherDistro",
                         "wsl_doc_path", '"distro unasked"', '"wsl:'):
                self.assertNotIn(name, source, (module, name))
        self.assertNotIn('"distro":', _read("matches.py"))

    def test_t27_one_constant_one_writer(self):
        """T27 (R-SAVEAS-SWITCH, his Q-B): which mutool writes a Save As
        copy is ONE constant, read by copy_writer alone, and write_copy
        writes through what copy_writer names -- the tab's own tool only
        when it names that, or when the Windows mutool did not start. The
        shipped value: "windows", since T28 ran green (rrect_probe
        RT1-RT13). Revert: the tool read anywhere but the constant."""
        self.assertEqual(_constant("viewer.py", "SAVE_AS_COPY_TOOL"),
                         "windows")
        for module in _core_files():
            if module != "viewer.py":
                self.assertNotIn("SAVE_AS_COPY_TOOL", _read(module), module)
        viewer = _defs(_tree("viewer.py"))
        readers = [name for name, node in viewer.items()
                   if "SAVE_AS_COPY_TOOL" in _code(node)]
        self.assertEqual(readers, ["copy_writer"])
        code = _code(viewer["Viewer.write_copy"])
        self.assertIn("writer = copy_writer(self.backend, into)", code)
        self.assertEqual(code.count("write_pending("), 1, code)
        # `path`: the copy, or its WSL scratch copy (repaired-saveas WS-4).
        self.assertIn("write_pending(backend, path,", code)
        self.assertEqual(code.count("wrote = attempt("), 2, code)
        self.assertIn("wrote = attempt(writer)", code)
        self.assertIn("    if writer is self.backend:\n        self."
                      "tool_works()", code)

    def test_t22_every_reader_reads_its_pdfs_location(self):
        """T22 (R-READERS, RL7): the open, the adoption, the password
        probes, plain_view, reader_state and attach read their PDF's
        location's answer; "the" backend (V.backend(), _backend) is read
        only by the native location's own state (and the harness's seams).
        Revert: a reader back on V.backend()."""
        pane = _defs(_tree("pdfpane.py"))
        viewer = _defs(_tree("viewer.py"))
        for name in ("unlock", "_ask", "take_over", "attach_taken"):
            code = _code(pane[name])
            if name != "take_over":     # R-START 2.4: its attach_taken reads
                self.assertIn("V.backend_for(path)", code, name)
            if name != "attach_taken":  # ... once take_over's wait is over
                self.assertIn("V.with_backend_for(path,", code, name)
            self.assertNotIn("V.backend()", code, name)
        self.assertIn("V.no_renderer_for(name)",
                      _code(pane["claim"]))
        for name in ("_open_pdf", "attach"):
            code = _code(viewer[name])
            self.assertIn("backend_for(path)", code, name)
            self.assertIsNone(re.search(r"\b_backend\b", code), name)
        self.assertIn("Viewer(view, path, backend_for(path) or UNANSWERED)",
                      _code(viewer["_sleep"]))
        # reader_state wakes, then asks _reader_state (unverified-design 5:
        # marks_unknown asks it without the wake).
        self.assertIn("no_renderer_for(path)", _code(viewer["_reader_state"]))
        for module in _core_files():
            self.assertNotIn("V.backend()", _read(module), module)

    def test_the_settings_name_the_maps(self):
        """The settings file carries the three maps, empty, and no F15
        sentence (M18 gone with F15)."""
        text = _read("PdfPane.sublime-settings")
        for key in ("wsl_mutool_paths", "wsl_pdftoppm_paths",
                    "wsl_synctex_paths"):
            self.assertIn('"%s": {}' % key, text)
        for name in ("PdfPane.sublime-settings", "README.md"):
            self.assertNotIn("another WSL distribution than the default",
                             _read(name), name)


#: The sheet's collections (C6): what a page shows under its bands.
# What a page's sheet and its bands are read from: `papers` is the paper each
# raster landed on, which picks its bands' palette (Viewer.page_paper), so its
# writers drop the memo too.
_SHEET = ("cache", "stale", "failed", "papers", "previous")
_SHEET_WRITE_METHODS = {
    "pop", "clear", "update", "add", "discard", "setdefault", "popitem",
    "remove", "difference_update", "intersection_update",
    "symmetric_difference_update"}


def _self_attr(node, names):
    """`self.<name>` with name in `names`: the name, else None."""
    if isinstance(node, ast.Attribute) and node.attr in names \
            and isinstance(node.value, ast.Name) and node.value.id == "self":
        return node.attr
    return None


def _sheet_store(target):
    """The sheet collection a store target writes (`self.cache = ...`,
    `self.cache[k] = ...`, `del self.cache[k]`), else None."""
    if isinstance(target, ast.Subscript):
        target = target.value
    return _self_attr(target, _SHEET)


def _drops_memo(function):
    """Does `function` drop `self._html` (a pop or a clear, a del of an
    entry, or a rebinding)?"""
    for node in ast.walk(function):
        if isinstance(node, ast.Call) \
                and isinstance(node.func, ast.Attribute) \
                and node.func.attr in ("pop", "clear") \
                and _self_attr(node.func.value, ("_html",)):
            return True
        if isinstance(node, ast.Delete) and any(
                _self_attr(t.value if isinstance(t, ast.Subscript) else t,
                           ("_html",)) for t in node.targets):
            return True
        if isinstance(node, ast.Assign) and any(
                _self_attr(t, ("_html",)) for t in node.targets):
            return True
    return False


def _kept_after_drop(statement):
    """`self.stale = <x>` or `self.previous = <x>`, no call in <x>."""
    return (isinstance(statement, ast.Assign) and len(statement.targets) == 1
            and _self_attr(statement.targets[0],
                           ("stale", "previous")) is not None
            and not any(isinstance(n, ast.Call)
                        for n in ast.walk(statement.value)))


def _invalidate_form(block, index):
    """invalidate's form: `self.stale = <x>` and `self.previous = <x>`
    directly after a `self._drop_rasters()` statement in the same block,
    with no call between them (none in <x> either): the memo was just
    cleared whole (invalidate; reload keeps the previous build's)."""
    if index == 0 or not _kept_after_drop(block[index]):
        return False
    at = index - 1
    while at > 0 and _kept_after_drop(block[at]):
        at -= 1
    before = block[at]
    return (isinstance(before, ast.Expr) and isinstance(before.value, ast.Call)
            and _self_attr(before.value.func, ("_drop_rasters",)) is not None
            and not before.value.args and not before.value.keywords)


def _sheet_writes(source, klass="Viewer"):
    """{method: [(line, what)]} for every write of self.cache, self.stale or
    self.failed inside class `klass` (its __init__ exempt), each method that
    holds one, and [(method, line)] of the ones that drop no memo -- the
    named exception being invalidate's form. A local name bound to one of
    the three is a write too (an alias hides the writer)."""
    tree = ast.parse(source)
    writes, bare = {}, []
    for node in tree.body:
        if not (isinstance(node, ast.ClassDef) and node.name == klass):
            continue
        for item in node.body:
            if not isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                    or item.name == "__init__":
                continue
            found, excused = [], 0
            for sub in ast.walk(item):
                for field in ("body", "orelse", "finalbody"):
                    block = getattr(sub, field, None)
                    if isinstance(block, list):
                        excused += sum(1 for i in range(len(block))
                                       if _invalidate_form(block, i))
                if isinstance(sub, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                    targets = (sub.targets if isinstance(sub, ast.Assign)
                               else [sub.target])
                    for target in targets:
                        name = _sheet_store(target)
                        if name:
                            found.append((sub.lineno, "store " + name))
                    value = sub.value
                    if value is not None and _self_attr(value, _SHEET) \
                            and any(isinstance(t, (ast.Name, ast.Tuple,
                                                   ast.List))
                                    for t in targets):
                        found.append((sub.lineno, "alias of "
                                      + _self_attr(value, _SHEET)))
                elif isinstance(sub, ast.NamedExpr) \
                        and _self_attr(sub.value, _SHEET):
                    found.append((sub.lineno, "alias of "
                                  + _self_attr(sub.value, _SHEET)))
                elif isinstance(sub, ast.Delete):
                    for target in sub.targets:
                        name = _sheet_store(target)
                        if name:
                            found.append((sub.lineno, "del " + name))
                elif isinstance(sub, (ast.With, ast.AsyncWith)):
                    for with_item in sub.items:
                        if _self_attr(with_item.context_expr, _SHEET) \
                                and with_item.optional_vars is not None:
                            found.append((sub.lineno, "alias of " + _self_attr(
                                with_item.context_expr, _SHEET)))
                elif isinstance(sub, ast.Call) \
                        and isinstance(sub.func, ast.Attribute) \
                        and sub.func.attr in _SHEET_WRITE_METHODS:
                    name = _self_attr(sub.func.value, _SHEET)
                    if name:
                        found.append((sub.lineno,
                                      "%s.%s" % (name, sub.func.attr)))
            if not found:
                continue
            writes[item.name] = sorted(found)
            aliases = [f for f in found if f[1].startswith("alias")]
            if aliases or (not _drops_memo(item)
                           and excused < len(found)):
                bare.append((item.name, found[0][0]))
    return writes, bare


class TestTheSheetIsAMemoInput(unittest.TestCase):
    """C6 (spec c6/design.md, row c6-8): a page's bands come with its sheet,
    so the sheet is an input of the memo. (a) html and page_bands read none
    of self.cache, self.stale and self.failed: both go through sheet()
    (page_bands by bands_held). (b) Within class Viewer, every write of the
    three is in a function that drops `_html` in the same function, but
    invalidate's `self.stale = kept` right after `self._drop_rasters()`;
    the writers are pinned both ways, so a new one fails until listed.
    Attributes of other classes with these names are out of scope."""

    #: Every Viewer method that writes the sheet, and why it may.
    WRITERS = {
        "deliver": "a raster arrives; a page lost to the failed sheet",
        "evict": "a raster or a stretched raster dropped for the budget",
        "_drop_rasters": "every sheet goes: a reload, an invert, a tint",
        "_drop_saved_rasters": "a save drops the saved pages' rasters",
        "invalidate": "a zoom keeps the stretched pages, after "
                      "_drop_rasters",
        "reload": "keeps the previous build's rasters near sight, after "
                  "_drop_rasters",
        "_reloaded": "drops the previous build's rasters the new build "
                     "cannot keep",
        "_retire_previous": "the previous build's rasters go where nothing "
                            "redraws them: changed, gone, a failed reload",
        "_drop_stores": "close(): every raster goes with the closed "
                        "Viewer's stores (perf2 item 2)",
    }

    @classmethod
    def setUpClass(cls):
        cls.source = _read("viewer.py")
        cls.defs = _defs(ast.parse(cls.source))

    def test_c6_8a_html_and_page_bands_go_through_sheet(self):
        for name in ("Viewer.html", "Viewer.page_bands"):
            with self.subTest(name):
                node = self.defs[name]
                read = sorted({n.attr for n in ast.walk(node)
                               if _self_attr(n, _SHEET)})
                self.assertEqual(read, [], name)
        self.assertIn("sheet", _refs(self.defs["Viewer.html"]))
        self.assertIn("bands_held", _refs(self.defs["Viewer.page_bands"]))
        self.assertIn("sheet", _refs(self.defs["Viewer.bands_held"]))

    def test_c6_8b_every_writer_of_the_sheet_drops_the_memo(self):
        writes, bare = _sheet_writes(self.source)
        self.assertEqual(bare, [])
        self.assertEqual(sorted(writes), sorted(self.WRITERS),
                         "\n".join("%s: %s" % kv for kv in writes.items()))

    def test_c6_8_the_pin_sees_a_writer_without_a_drop(self):
        """The pin's own control: probe-local Viewer methods."""
        source = textwrap.dedent('''
            class Viewer:
                def __init__(self):
                    self.cache = {}
                def bad(self, page):
                    self.cache[page] = "x"
                def bad_aug(self, lost):
                    self.failed |= lost
                def bad_method(self, page):
                    self.stale.setdefault(page, "x")
                def bad_alias(self, page):
                    cache = self.cache
                    cache.pop(page, None)
                    self._html.pop(page, None)
                def bad_late(self):
                    self._drop_rasters()
                    self.apply_width()
                    self.stale = {}
                def good(self, page):
                    self.cache.pop(page, None)
                    self._html.pop(page, None)
                def good_form(self, kept):
                    self._drop_rasters()
                    self.stale = kept
            class Other:
                def ignored(self):
                    self.cache[1] = 2
            ''')
        writes, bare = _sheet_writes(source)
        self.assertEqual(sorted(name for name, _line in bare),
                         ["bad", "bad_alias", "bad_aug", "bad_late",
                          "bad_method"])
        self.assertEqual(sorted(writes),
                         ["bad", "bad_alias", "bad_aug", "bad_late",
                          "bad_method", "good", "good_form"])


def _is_cond(node):
    """`self.cond`, the render worker's lock."""
    return _self_attr(node, ("cond",)) is not None


def _lexical(function, visit, locked=False):
    """Call visit(node, locked) for every node of `function`, `locked` True
    inside a `with self.cond:` block (lexically: a def or lambda written
    there counts as inside)."""
    def walk(node, locked):
        visit(node, locked)
        if isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                walk(item, locked)
            inner = locked or any(_is_cond(item.context_expr)
                                  for item in node.items)
            for statement in node.body:
                walk(statement, inner)
            return
        for child in ast.iter_child_nodes(node):
            walk(child, locked)
    walk(function, locked)


def _attr_writes(function, name):
    """[(node, locked)] for every write of `self.<name>` in `function`: a
    store (`self.x = `, `self.x[k] = `, `self.x += `), a del of it or an
    entry, and a call of one of its writing methods."""
    found = []

    def target_hit(target):
        if isinstance(target, ast.Subscript):
            target = target.value
        return _self_attr(target, (name,)) is not None

    def visit(node, locked):
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = (node.targets if isinstance(node, ast.Assign)
                       else [node.target])
            if any(target_hit(t) for t in targets):
                found.append((node, locked))
        elif isinstance(node, ast.Delete):
            if any(target_hit(t) for t in node.targets):
                found.append((node, locked))
        elif isinstance(node, ast.Call) \
                and isinstance(node.func, ast.Attribute) \
                and node.func.attr in _SHEET_WRITE_METHODS \
                and _self_attr(node.func.value, (name,)):
            found.append((node, locked))
    _lexical(function, visit)
    return found


def _viewer_methods(source):
    """{name: def} of class Viewer's methods in `source`."""
    for node in ast.parse(source).body:
        if isinstance(node, ast.ClassDef) and node.name == "Viewer":
            return {item.name: item for item in node.body
                    if isinstance(item, (ast.FunctionDef,
                                         ast.AsyncFunctionDef))}
    return {}


def _unlocked_cache_writes(source):
    """[(method, line)] of every write of self.cache in class Viewer that
    is not inside a `with self.cond:` block, __init__'s `self.cache = {}`
    exempt."""
    bare = []
    for name, function in _viewer_methods(source).items():
        for node, locked in _attr_writes(function, "cache"):
            if locked:
                continue
            if name == "__init__" and isinstance(node, ast.Assign) \
                    and ast.unparse(node) == "self.cache = {}":
                continue
            bare.append((name, node.lineno))
    return bare


#: A call that reads the settings: none may run under the render cond.
_SETTINGS_READS = {"_int_setting", "settings", "budget_bytes",
                   "load_settings", "tick_setting"}


def _settings_reads_under_cond(source):
    """[(function, line, call)] of every settings read inside a `with
    self.cond:` block, anywhere in the module."""
    found = []
    for function in _functions(ast.parse(source)):
        def visit(node, locked, function=function):
            if not locked or not isinstance(node, ast.Call):
                return
            func = node.func
            called = (func.id if isinstance(func, ast.Name) else
                      func.attr if isinstance(func, ast.Attribute) else None)
            if called in _SETTINGS_READS:
                found.append((function.name, node.lineno,
                              ast.unparse(node)))
        _lexical(function, visit)
    return sorted(set(found))


class TestTheBudgetHoldsThePrefetch(unittest.TestCase):
    """The budget's rule (docs/PLAN.md, "The budget holds the prefetch
    (S1)"): K1 keep -- evict drops resident pages off screen farthest first
    until the charges fit; K2 ask -- _next_batch renders a window page only
    if K1 would keep it; K3 forget -- a page's remembered charge goes when
    its raster can differ. Pins W-a to W-h; the behaviour is
    tools/harness/budget_probe.py's."""

    @classmethod
    def setUpClass(cls):
        cls.source = _read("viewer.py")
        cls.methods = _viewer_methods(cls.source)

    def test_w_a_one_reader_of_the_setting(self):
        found = []
        for name in _core_files():
            tree = _tree(name)
            for function in _functions(tree):
                for node in ast.walk(function):
                    if isinstance(node, ast.Constant) \
                            and node.value == "cache_budget_mb":
                        found.append((name, function.name))
            found += [(name, None) for node in tree.body
                      if not isinstance(node, (ast.FunctionDef,
                                               ast.ClassDef))
                      for sub in ast.walk(node)
                      if isinstance(sub, ast.Constant)
                      and sub.value == "cache_budget_mb"]
        self.assertEqual(found, [("viewer.py", "budget_bytes")])

    def test_w_b_k2_asks_what_k1_keeps(self):
        batch = _code(self.methods["_next_batch"])
        self.assertIn("for p in set(missing) | self.inflight:", batch)
        self.assertIn("charges[p] = self.charged.get(p, 1)", batch)
        self.assertIn("dropped_for_budget(charges, self._ranges, "
                      "self.budget)", batch)
        self.assertLess(batch.index("missing = [p for p in self.wanted"),
                        batch.index("dropped_for_budget("))
        self.assertLess(batch.index("dropped_for_budget("),
                        batch.index("on_screen = "))
        # sync_wanted publishes the budget under the cond, read outside it.
        sync = self.methods["sync_wanted"]
        published, read = [], []

        def visit(node, locked):
            if isinstance(node, ast.Assign) \
                    and ast.unparse(node) == "self.budget = budget":
                published.append(locked)
            if isinstance(node, ast.Call) \
                    and ast.unparse(node) == "budget_bytes()":
                read.append(locked)
        _lexical(sync, visit)
        self.assertEqual((published, read), ([True], [False]))
        # evict builds the kept pages' memos between its two passes.
        evict = _code(self.methods["evict"])
        first = evict.index("dropped_for_budget(")
        built = evict.index("self.html(", first)
        self.assertGreater(evict.index("dropped_for_budget(", built), built)
        self.assertEqual(evict.count("dropped_for_budget("), 2)

    def test_w_c_the_writers_of_the_charges(self):
        writers = sorted(name for name, function in self.methods.items()
                         if _attr_writes(function, "charged"))
        self.assertEqual(writers, sorted([
            "__init__", "evict", "deliver", "_drop_rasters",
            "_drop_saved_rasters"]))

    def test_w_d_the_charges_are_no_sheet_input(self):
        for name in ("sheet", "html", "page_bands", "bands_held"):
            with self.subTest(name):
                read = [n for n in ast.walk(self.methods[name])
                        if _self_attr(n, ("charged",))]
                self.assertEqual(read, [], name)

    def test_w_e_a_page_whose_raster_goes_loses_its_charge(self):
        """Every pop of a page's raster pops its charge, except evict's:
        a page dropped for the budget keeps its charge, which is what K2
        reads."""
        popping = []
        for name, function in self.methods.items():
            cache_pops = [ast.unparse(node.args[0])
                          for node in ast.walk(function)
                          if isinstance(node, ast.Call)
                          and isinstance(node.func, ast.Attribute)
                          and node.func.attr == "pop" and node.args
                          and _self_attr(node.func.value, ("cache",))]
            if not cache_pops:
                continue
            popping.append(name)
            if name == "evict":
                continue
            charge_pops = [ast.unparse(node.args[0])
                           for node in ast.walk(function)
                           if isinstance(node, ast.Call)
                           and isinstance(node.func, ast.Attribute)
                           and node.func.attr == "pop" and node.args
                           and _self_attr(node.func.value, ("charged",))]
            self.assertEqual(sorted(cache_pops), sorted(charge_pops), name)
        self.assertEqual(sorted(popping), ["_drop_saved_rasters", "evict"])

    def test_w_f_every_write_of_the_cache_holds_the_cond(self):
        """K2 iterates the cache on the worker, under the cond."""
        self.assertEqual(_unlocked_cache_writes(self.source), [])

    def test_w_f_the_pin_sees_an_unlocked_write(self):
        """W-f's control: a planted unlocked pop, and revert R9."""
        source = textwrap.dedent('''
            class Viewer:
                def __init__(self):
                    self.cache = {}
                def good(self, page):
                    with self.cond:
                        self.cache.pop(page, None)
                def bad(self, page):
                    self.cache.pop(page, None)
                def bad_store(self, page, url):
                    with self.text_cond:
                        self.cache[page] = url
            ''')
        self.assertEqual([name for name, _line
                          in _unlocked_cache_writes(source)],
                         ["bad", "bad_store"])
        saved = textwrap.dedent('''
            class Viewer:
                def _drop_saved_rasters(self, pages):
                    for page in pages:
                        self.cache.pop(page, None)
                        self.charged.pop(page, None)
                        self._html.pop(page, None)
            ''')
        self.assertEqual([name for name, _line
                          in _unlocked_cache_writes(saved)],
                         ["_drop_saved_rasters"])

    def test_w_g_the_default_is_one_number(self):
        default = _constant("viewer.py", "DEFAULT_CACHE_BUDGET_MB")
        with open(src("PdfPane.sublime-settings"), encoding="utf-8") as fh:
            shipped = json.loads(strip_comments(fh.read()))
        self.assertEqual(shipped["cache_budget_mb"], default)
        readme = " ".join(_read("README.md").split())
        self.assertIn("`cache_budget_mb` (%d by default" % default, readme)

    def test_w_h_no_settings_read_under_the_cond(self):
        """The worker never touches the settings API, and the UI thread
        never holds the cond across one (a5 F1)."""
        self.assertEqual(_settings_reads_under_cond(self.source), [])

    def test_w_h_the_pin_sees_a_read_under_the_cond(self):
        """W-h's control: revision 2's `self.budget = budget_bytes()`
        under the lock."""
        source = textwrap.dedent('''
            class Viewer:
                def sync_wanted(self):
                    cap = self.batch_cap()
                    with self.cond:
                        self.cap = cap
                        self.budget = budget_bytes()
                def fine(self):
                    budget = budget_bytes()
                    with self.cond:
                        self.budget = budget
            ''')
        self.assertEqual([(name, call) for name, _line, call
                          in _settings_reads_under_cond(source)],
                         [("sync_wanted", "budget_bytes()")])


class TestToolTextsWiring(unittest.TestCase):
    """The tool map's texts (step 5), the pins on the code beside
    test_renderer's TestToolTexts."""

    PDFPANE = _defs(_tree("pdfpane.py"))
    VIEWER = _defs(_tree("viewer.py"))

    def test_t42_sublime_waits_is_true_of_the_save_route(self):
        """T42' (F14): boxes a1 and a2 say "Sublime waits" for a save. That
        is true while the write runs inside the pre: on_pre_save calls
        _pre_save, which calls flush_pending, synchronously (perf P6: the
        hold is the whole save). A save made asynchronous (save-async)
        turns this red, and the words must change with it."""
        self.assertIn("self._pre_save(keyed, gap)",
                      _code(self.PDFPANE["PdfPaneListener.on_pre_save"]))
        self.assertIn("written = viewer.flush_pending()",
                      _code(self.PDFPANE["PdfPaneListener._pre_save"]))
        texts = [text for owner, text in _owned_strings("renderer.py")
                 if "Sublime waits" in text]
        self.assertEqual(len(texts), 2, texts)

    def test_the_box_hook_is_in_the_landing(self):
        """R-BOX F5: the hook is in Viewer._loaded's success path, beside
        announce_backend, so every route that loads a Viewer reaches it;
        the bar line is backend_note's, before master's note."""
        loaded = _code(self.VIEWER["Viewer._loaded"])
        self.assertLess(loaded.index("self.announce_backend()"),
                        loaded.index("want_box(self)"))
        self.assertLess(loaded.index("if error:"),
                        loaded.index("want_box(self)"))
        note = _code(self.VIEWER["Viewer.backend_note"])
        self.assertLess(note.index("self.tool_notice"),
                        note.index("supports_stext"))


class TestTheUndoKeysAreBoundInAPdfTab(unittest.TestCase):
    """The undo rig (2026-12-07, P07, P10, P20, P24): ctrl+shift+z and
    ctrl+shift+u did nothing in a PdfPane tab and said nothing. Sublime
    runs a key's command only while it is enabled, and its redo and
    soft_redo are disabled there -- the buffer's own redo stack is empty
    -- so the key never reached PdfPaneListener's swap. Every undo and
    redo key of Sublime's Default keymap, per platform, is now bound to
    the command the swap gives its Sublime command, gated on
    setting.pdf_pane_view as every key of ours is."""

    #: Sublime's own Default (<platform>).sublime-keymap, read from
    #: Default.sublime-package of the dev rig's 4213 and 4215 (identical):
    #: each key and the command it runs there.
    SUBLIMES = {
        "Windows": {"ctrl+z": "undo", "ctrl+shift+z": "redo",
                    "ctrl+y": "redo_or_repeat", "ctrl+u": "soft_undo",
                    "ctrl+shift+u": "soft_redo"},
        "Linux": {"undo": "undo", "ctrl+z": "undo", "ctrl+shift+z": "redo",
                  "redo": "redo_or_repeat", "ctrl+y": "redo_or_repeat",
                  "ctrl+u": "soft_undo", "ctrl+shift+u": "soft_redo"},
        "OSX": {"super+z": "undo", "super+shift+z": "redo",
                "super+y": "redo_or_repeat", "super+u": "soft_undo",
                "super+shift+u": "soft_redo"},
    }

    def ours(self, sublimes):
        """The command the swap runs for Sublime's `sublimes`."""
        if sublimes in _constant("pdfpane.py", "_UNDO_COMMANDS"):
            return "pdf_pane_undo_mark"
        if sublimes in _constant("pdfpane.py", "_REDO_COMMANDS"):
            return "pdf_pane_redo_mark"
        self.fail("the swap does not take %s" % sublimes)

    def test_every_undo_and_redo_key_runs_ours_in_a_pdf_tab(self):
        tab = [{"key": "setting.pdf_pane_view", "operand": True}]
        for os_name, keys in self.SUBLIMES.items():
            entries = keymap("Default (%s).sublime-keymap" % os_name)
            for key, sublimes in keys.items():
                found = [e for e in entries if e.get("keys") == [key]]
                self.assertEqual(
                    [(e.get("command"), e.get("context")) for e in found],
                    [(self.ours(sublimes), tab)],
                    "%s: %s (Sublime's %s)" % (os_name, key, sublimes))

    def test_and_nothing_else_runs_them(self):
        """No other key of ours runs the mark history: the set is exactly
        Sublime's."""
        for os_name, keys in self.SUBLIMES.items():
            entries = keymap("Default (%s).sublime-keymap" % os_name)
            bound = sorted(e["keys"][0] for e in entries
                           if e.get("command") in ("pdf_pane_undo_mark",
                                                   "pdf_pane_redo_mark"))
            self.assertEqual(bound, sorted(keys), os_name)


class TestRepairedSaveAs(unittest.TestCase):
    """repaired-saveas (his decision 2026-12-08, "Save As writes a whole new
    file"): the wiring the rows cannot see."""

    PRINTING = _defs(_tree("printing.py"))
    VIEWER = _defs(_tree("viewer.py"))
    PDFPANE = _defs(_tree("pdfpane.py"))

    def test_s13_print_subject_asks_tab_of(self):
        """S13, B7: print_subject's owner lookup is the one V.tab_of -- the
        view itself when keyed, else its buffer's LIVE keyed view -- never
        its own scan of the buffer's views (which also found a view closed
        without a hook). Revert: the own scan back."""
        code = _code(self.PRINTING["print_subject"])
        self.assertIn("V.tab_of(view)", code)
        self.assertNotIn("buffer().views()", code)

    def test_ctrl_s_never_passes_full(self):
        """WS-2: ctrl+s keeps refusing a repaired file (his decision): the
        plain save's write_pending call in flush_pending passes no `full`,
        and the gate is asked by _save_as_copy alone."""
        calls = [node for node in ast.walk(self.VIEWER["Viewer.flush_pending"])
                 if isinstance(node, ast.Call)
                 and ast.unparse(node.func) == "write_pending"]
        self.assertEqual(len(calls), 1)
        self.assertNotIn("full", [k.arg for k in calls[0].keywords])
        callers = {name for name, node in self.PDFPANE.items()
                   if "whole_gate" in _refs(node)}
        self.assertEqual(callers, {"PdfPaneListener._save_as_copy"})


# ------------------------------------------- PdfPane: Status, Report a bug
#
# Design rev 3.1 (~/.claude-scratch/pdfpane/status-report/design-rev3.md),
# section 5.1: the wiring of the two commands that replace the self-check,
# the probes, the click test, the find diagnostics and SyncTeX status.

#: The commands that went, and the captions they had (design rev 2 4.1).
DROPPED_COMMANDS = (
    "pdf_pane_selfcheck", "pdf_pane_selfcheck_event", "pdf_pane_probe",
    "pdf_pane_probe_popup", "pdf_pane_probe_minimap",
    "pdf_pane_probe_panel_width", "pdf_pane_probe_panel_growth",
    "pdf_pane_context_probe", "pdf_pane_mouse_probe", "pdf_pane_click_test",
    "pdf_pane_find_diagnostics", "pdf_pane_synctex_status")
DROPPED_NAMES = ("Self-check", "SyncTeX status", "Find diagnostics",
                 "Click test", "Probe…", "Probe...")
#: Their bare forms in the docs, matched case-insensitively.
DROPPED_BARE = ("self-check", "selfcheck", "synctex status", "click test",
                "find diagnostics", "probe…", "probe...")


def _palette():
    with open(src("Default.sublime-commands"), encoding="utf-8") as f:
        return json.loads(strip_comments(f.read()))


def _wiring_files(suffixes):
    """Every resource of the package root ending in one of `suffixes`."""
    return sorted(name for name in os.listdir(ROOT)
                  if name.endswith(suffixes))


def _captions():
    """Every caption of every *.sublime-menu and *.sublime-commands."""
    found = []

    def walk(node):
        if isinstance(node, dict):
            caption = node.get("caption")
            if isinstance(caption, str):
                found.append(caption)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)
    for name in _wiring_files((".sublime-menu", ".sublime-commands")):
        walk(json.loads(strip_comments(_read(name))))
    return found


def _doc_text(name):
    """A doc's text with its Markdown emphasis and code marks taken out and
    its whitespace collapsed, so a phrase is found whatever wraps it."""
    return " ".join(re.sub(r"[`*_]", "", _read(name)).split())


class TestStatusAndReport(unittest.TestCase):

    def test_w1_the_palette_rows(self):
        """W1: the two rows run their commands, which exist; the native
        find panel's row and Clear search highlights stay as they were.
        Revert: drop the Status row."""
        rows = [(e.get("caption"), e.get("command"), e.get("args"))
                for e in _palette()]
        defined = defined_commands()
        for caption, command in (("PdfPane: Status", "pdf_pane_status"),
                                 ("PdfPane: Report a bug",
                                  "pdf_pane_report_bug")):
            with self.subTest(caption):
                self.assertIn((caption, command, None), rows)
                self.assertIn(command, defined)
        self.assertIn(("PdfPane: Try the native find panel again",
                       "pdf_pane_find_native_again", None), rows)
        self.assertIn(("PdfPane: Clear search highlights",
                       "pdf_pane_find_clear", None), rows)

    def test_w2_no_dangling_command(self):
        """W2: every wiring file there is -- read from the package root, so
        a mousemap is not left out as it was from the hand list -- names
        only commands that exist. Revert: `pdf_pane_click_test` planted in
        Default (Windows).sublime-mousemap."""
        derived = _wiring_files((".sublime-commands", ".sublime-keymap",
                                 ".sublime-mousemap", ".sublime-menu"))
        self.assertEqual(sorted(set(WIRING) - set(derived)), [])
        self.assertIn("Default (Windows).sublime-mousemap", derived)
        defined = defined_commands()
        for name in derived:
            data = json.loads(strip_comments(_read(name)))
            for command in sorted(commands_in(data, set())):
                if command.startswith("pdf_pane"):
                    with self.subTest(name=name, command=command):
                        self.assertIn(command, defined)

    def test_w3_the_dropped_are_gone(self):
        """W3: no dropped command or caption is left -- in core's string
        constants and boot.py, the commands and the prefixed captions; in
        every menu and palette caption, the bare names too; in README and
        the install message, the bare names whatever the Markdown around
        them. decoys.py's own "self-check" (the find model's check) is
        legal: core is held to the prefixed forms. Reverts: keep the Main
        menu's caption; keep README's "SyncTeX status, self-check"."""
        defined = defined_commands()
        for command in DROPPED_COMMANDS:
            with self.subTest(defined=command):
                self.assertNotIn(command, defined)
        prefixed = tuple("PdfPane: " + name for name in DROPPED_NAMES)
        commands = re.compile(r"\b(%s)\b" % "|".join(DROPPED_COMMANDS))
        for module in _core_modules() + ["../boot.py"]:
            name = "boot.py" if module == "../boot.py" else module
            for owner, text in _code_strings(_tree(name)):
                with self.subTest(module=name, owner=owner):
                    self.assertIsNone(commands.search(text), text)
                    self.assertFalse([p for p in prefixed if p in text],
                                     text)
        for caption in _captions():
            with self.subTest(caption=caption):
                folded = caption.lower()
                self.assertFalse([b for b in DROPPED_BARE if b in folded])
        for doc in ("README.md", "messages/install.txt"):
            folded = _doc_text(doc).lower()
            for bare in DROPPED_BARE:
                with self.subTest(doc=doc, bare=bare):
                    self.assertNotIn(bare, folded)

    #: (doc, X): a quote that names no caption, with its reason.
    QUOTE_EXCEPTIONS = {
        # It names both "Extract text of …" rows, which the palette finds
        # by these words.
        ("messages/install.txt", "Extract text"),
    }

    def test_w4_every_quoted_caption_exists(self):
        """W4: a caption quoted in core (`see "PdfPane: X"`, `Run "PdfPane:
        X"`) or in README and the install message (`**PdfPane: X**`,
        `*PdfPane: X*`, `"PdfPane: X"`) is a palette or menu caption, a
        caption's prefix ending in "…", or a pinned exception. A quote
        holding " -- " is a status-bar line, not a caption; no caption holds
        " -- ". Revert: README's `*PdfPane: Open*` back."""
        captions = set(_captions())
        self.assertFalse([c for c in captions if " -- " in c])

        def exists(where, said):
            said = " ".join(said.split())
            if " -- " in said or (where, said) in self.QUOTE_EXCEPTIONS:
                return True
            full = "PdfPane: " + said
            if full in captions:
                return True
            return said.endswith("…") and any(
                c.startswith(full[:-1]) for c in captions)
        core = re.compile(r'(?:see|Run) "PdfPane: ([^"]+)"')
        for module in _core_modules():
            for owner, text in _code_strings(_tree(module)):
                for said in core.findall(text):
                    with self.subTest(module=module, owner=owner, said=said):
                        self.assertTrue(exists(module, said))
        for doc in ("README.md", "messages/install.txt"):
            text = " ".join(_read(doc).split())
            bold = re.compile(r"\*\*PdfPane: (.+?)\*\*")
            quoted = []
            quoted += bold.findall(text)
            text = bold.sub("", text)
            quoted += re.findall(r"(?<![*\w])\*PdfPane: ([^*]+?)\*(?![*\w])",
                                 text)
            quoted += re.findall(r'"PdfPane: ([^"]+)"', text)
            self.assertTrue(quoted, doc)
            for said in quoted:
                with self.subTest(doc=doc, said=said):
                    self.assertTrue(exists(doc, said), said)

    def test_w11_one_synctex_setting(self):
        """W11: "set synctex_path" (quoted or not) is written only by
        viewer.synctex_setting; the places that name the setting to set
        ask it. Revert: `"...install it or set \\"synctex_path\\""` back in
        _sync_missing_tool."""
        for module in _core_modules():
            for owner, text in _code_strings(_tree(module)):
                if (module, owner) == ("viewer.py", "synctex_setting"):
                    continue
                with self.subTest(module=module, owner=owner):
                    self.assertNotIn('set "synctex_path"', text)
                    self.assertNotIn("set synctex_path", text)
        viewer = _defs(_tree("viewer.py"))
        matches = _defs(_tree("matches.py"))
        for name, node in (
                ("Viewer._sync_missing_tool",
                 viewer["Viewer._sync_missing_tool"]),
                ("synctex_binary_lines", viewer.get("synctex_binary_lines")),
                ("List._pause_absent", matches["List._pause_absent"]),
                ("List._pause_probe", matches["List._pause_probe"]),
                ("tex_elsewhere_said", viewer["tex_elsewhere_said"])):
            with self.subTest(name):
                self.assertIsNotNone(node, name)
                self.assertIn("synctex_setting(", _code(node))

    #: W5's calls: nothing Status or the Report runs may start a thread, a
    #: timer, a subprocess, a lookup or a probe, or touch a file.
    FORBIDDEN = {"Popen", "check_output", "Thread", "set_timeout",
                 "set_timeout_async", "stat", "listdir", "isfile", "isdir",
                 "exists", "getsize", "open", "synctex_probe", "run_synctex",
                 "run_look", "decide", "sidecars", "sync_verdict",
                 "with_backend", "with_backend_for", "discover_for",
                 "discover_backend", "reader_state"}

    def test_w5_status_starts_nothing(self):
        """W5: the two commands' run and every function of status.py but
        _version -- which runs only at the module's top level -- call
        nothing that starts work or reads a file. Reverts:
        V.synctex_probe(path) in synctex_lines; threading.Thread(...) in
        Status's run."""
        pane = _defs(_tree("pdfpane.py"))
        status = _tree("status.py")
        bodies = [("pdfpane.py", name, pane[name])
                  for name in ("PdfPaneStatusCommand.run",
                               "PdfPaneReportBugCommand.run")]
        bodies += [("status.py", name, node)
                   for name, node in _defs(status).items()
                   if name != "_version"]
        self.assertGreater(len(bodies), 10)
        for module, name, node in bodies:
            for call in ast.walk(node):
                if not isinstance(call, ast.Call):
                    continue
                called = _called(call)
                with self.subTest(where=(module, name, called)):
                    self.assertNotIn(called, self.FORBIDDEN)
                    if called == "run":
                        self.assertNotEqual(
                            ast.unparse(call.func), "subprocess.run")
        uses = [(owner, type(parent).__name__)
                for owner, node, parent in _owned_nodes(status)
                if isinstance(node, ast.Name) and node.id == "_version"]
        self.assertEqual(uses, [("", "Call")])
        self.assertIn("LOADED = _version()",
                      [ast.unparse(n) for n in status.body])

    #: Escape's other two bindings, as they were before le-escape: Find
    #: All's panel (K2) and a results tab's put-back (K3).
    OTHER_ESCAPES = [
        {"keys": ["escape"], "command": "pdf_pane_matches_escape",
         "context": [{"key": "setting.pdf_pane_matches_panel",
                      "operand": True}]},
        {"keys": ["escape"], "command": "pdf_pane_matches_put_back",
         "context": [{"key": "setting.pdf_pane_matches_tab", "operand": True},
                     {"key": "pdfpane_matches_anchor", "operand": True},
                     {"key": "panel_visible", "operand": False}]}]

    def test_w6_escape_closes_our_panels_first(self):
        """W6 (le-escape E1, E2): Escape's clear-the-search binding stands
        aside while one of PdfPane's own bottom panels -- Find All's list,
        Status, the annotation panel -- is shown, in every OS keymap, by
        one context key; the old two are gone and Escape's other bindings
        are as they were. The key is answered from one tuple built from
        the three panels' constants. Reverts: drop the clause from the OSX
        keymap (E1); ANNOT_PANEL out of the tuple (E2)."""
        for name in OS_KEYMAPS:
            escapes = [b for b in keymap(name) if b.get("keys") == ["escape"]]
            found = [b for b in escapes
                     if b.get("command") == "pdf_pane_find_clear"]
            self.assertEqual(len(found), 1, name)
            context = found[0]["context"]
            self.assertIn({"key": "pdfpane_panel_shown", "operand": False},
                          context, name)
            for gone in ("pdfpane_matches_shown", "pdfpane_status_shown"):
                self.assertNotIn(gone, [c["key"] for c in context], name)
            self.assertEqual([b for b in escapes if b is not found[0]],
                             self.OTHER_ESCAPES, name)
        query = _code(
            _defs(_tree("pdfpane.py"))["PdfPaneListener.on_query_context"])
        self.assertIn("'pdfpane_panel_shown'", query)
        self.assertIn("in OWN_PANELS", query)
        for gone in ("pdfpane_matches_shown", "pdfpane_status_shown"):
            self.assertNotIn(gone, query)
        self.assertEqual(
            ast.unparse(_module_assign("pdfpane.py", "OWN_PANELS")),
            "(matches.PANEL, 'output.' + status.PANEL, "
            "'output.' + V.ANNOT_PANEL)")

    def test_w7_the_find_log_says_what_it_counts(self):
        """W7: the find log's heading names no dropped command; its counts
        line says how many events it counts (len(TRACE), of at most
        TRACE_MAX); the trace's heading says how many it prints -- the
        last min(60, len(TRACE)) -- and prints TRACE[-60:]. Reverts: drop
        the kept-events line; len(TRACE) in the trace's heading."""
        node = _defs(_tree("findui.py"))["diagnostics"]
        code = _code(node)
        listed = next(n for n in ast.walk(node) if isinstance(n, ast.Assign)
                      and ast.unparse(n.targets[0]) == "lines")
        heading = listed.value.elts[0].value
        self.assertTrue(heading.startswith("PdfPane: "))
        self.assertFalse([d for d in DROPPED_NAMES + ("diagnostics",)
                          if d.lower() in heading.lower()], heading)
        self.assertIn("'  counts below are over the last %d events kept "
                      "(at most %d)' % (len(TRACE), TRACE_MAX)", code)
        self.assertIn("'  Trace, oldest first (the last %d):' % "
                      "min(60, len(TRACE))", code)
        self.assertIn("TRACE[-60:]", code)

    def test_w10_one_pointer_to_status(self):
        """W10: `see "PdfPane: Status"` is written once in core, as
        renderer.SEE_STATUS, and every pointer reads it; the no-data box
        points at nothing (Status has no SyncTeX-data part). Reverts: the
        literal inlined in printing.READER_STATE; `Run "PdfPane: Status" for
        the details.` back in the no-data box."""
        written = [(module, owner) for module in _core_modules()
                   for owner, text in _code_strings(_tree(module))
                   if 'see "PdfPane: Status"' in text]
        self.assertEqual(written, [("renderer.py", "")])
        self.assertEqual(_constant("renderer.py", "SEE_STATUS"),
                         'see "PdfPane: Status"')
        viewer = _tree("viewer.py")
        defs = _defs(viewer)
        for module, owner, node in (
                ("viewer.py", "NO_RENDERER_REMEDY",
                 _module_assign("viewer.py", "NO_RENDERER_REMEDY")),
                ("viewer.py", "_mutool_why_of", defs["_mutool_why_of"]),
                ("printing.py", "READER_STATE",
                 _module_assign("printing.py", "READER_STATE")),
                ("matches.py", "PAUSED",
                 _module_assign("matches.py", "PAUSED")),
                ("viewer.py", "Viewer._sync_missing_tool",
                 defs["Viewer._sync_missing_tool"])):
            with self.subTest(owner):
                self.assertIn("R.SEE_STATUS", ast.unparse(node))
        paused = ast.unparse(_module_assign("matches.py", "PAUSED"))
        self.assertEqual(paused.count("R.SEE_STATUS"), 2)
        no_data = defs["Viewer._sync_no_data"]
        for sub in ast.walk(no_data):
            if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                self.assertNotIn("PdfPane: Status", sub.value)

    def test_w12_the_guard_comes_first(self):
        """W12: both commands' run starts with the input-panel guard, an
        `if _input_panel_up(...)` that returns. Revert: delete Report a
        bug's guard."""
        pane = _defs(_tree("pdfpane.py"))
        for name in ("PdfPaneStatusCommand.run",
                     "PdfPaneReportBugCommand.run"):
            with self.subTest(name):
                body = pane[name].body
                if isinstance(body[0], ast.Expr) \
                        and isinstance(body[0].value, ast.Constant):
                    body = body[1:]
                first = body[0]
                self.assertIsInstance(first, ast.If)
                self.assertIn("_input_panel_up(", ast.unparse(first.test))
                self.assertIsInstance(first.body[-1], ast.Return)
        # One helper, shared with a press on an annotation (le-escape 5.4b):
        # it lives in viewer.py, which pdfpane imports.
        self.assertIn("window.active_panel() == 'input'",
                      _code(_defs(_tree("viewer.py"))["_input_panel_up"]))
        self.assertNotIn("_input_panel_up", pane)

    def test_w13_every_bar_key_is_listed(self):
        """W13: every key core sets on a view's status bar -- the first
        argument of each set_status( and .say(, a constant or a module
        constant; a parameter (Viewer.say, Place.set_status) is followed to
        its callers -- is in status.BAR_KEYS, status.TEX_BAR_KEYS or Find
        All's results tab's matches.TAB_STATUS, and every listed key is
        set somewhere. Revert: drop V.TOOL_GONE_STATUS from BAR_KEYS."""
        trees = {name: _tree(name) for name in _core_modules()}
        aliases = {}
        for name, tree in trees.items():
            aliases[name] = {}
            for node in tree.body:
                if isinstance(node, ast.ImportFrom) and node.level == 1 \
                        and node.module is None:
                    for alias in node.names:
                        aliases[name][alias.asname or alias.name] = \
                            alias.name + ".py"

        def module_value(module, constant):
            return value(module, _module_assign(module, constant), None)

        def value(module, node, klass):
            if isinstance(node, ast.Constant):
                return node.value
            if isinstance(node, ast.Name):
                return module_value(module, node.id)
            if isinstance(node, ast.Attribute) \
                    and isinstance(node.value, ast.Name):
                if node.value.id == "self" and klass is not None:
                    for item in klass.body:
                        if isinstance(item, ast.Assign) and [
                                ast.unparse(t) for t in item.targets] \
                                == [node.attr]:
                            return value(module, item.value, klass)
                target = aliases[module].get(node.value.id)
                if target is not None:
                    return module_value(target, node.attr)
            raise AssertionError("cannot read %s in %s"
                                 % (ast.unparse(node), module))

        passed_on = {("viewer.py", "Viewer.say"),
                     ("viewer.py", "Place.set_status")}
        keys = set()
        for module, tree in trees.items():
            for owner, node, _parent in _owned_nodes(tree):
                if not (isinstance(node, ast.Call)
                        and isinstance(node.func, ast.Attribute)
                        and node.func.attr in ("set_status", "say")
                        and node.args):
                    continue
                if (module, owner) in passed_on:
                    continue        # its callers are scanned instead
                klass = next((n for n in tree.body
                              if isinstance(n, ast.ClassDef)
                              and n.name == owner.split(".")[0]), None)
                keys.add(value(module, node.args[0], klass))
        listed = _module_assign("status.py", "BAR_KEYS")
        listed = {value("status.py", element, None)
                  for element in listed.args[0].args[0].elts}
        tex = {value("status.py", element, None) for element in
               _module_assign("status.py", "TEX_BAR_KEYS").elts}
        self.assertEqual(len(listed), 9)
        self.assertEqual(keys, listed | tex
                         | {module_value("matches.py", "TAB_STATUS")})

    def test_w14_one_synctex_decider(self):
        """W14: Status's synctex lines and its `because:` read a place's
        synctex cache through synctex_cache_state alone. Revert: why_not
        reading synctex_refusal( before the decider."""
        lines = _defs(_tree("viewer.py"))["synctex_binary_lines"]
        why = _defs(_tree("status.py"))["why_not"]
        for node in (lines, why):
            code = _code(node)
            with self.subTest(node.name):
                self.assertIn("synctex_cache_state(", code)
                for read in ("sync_failed", "sync_refused", "sync_probed",
                             "sync_probing", "synctex_failure(",
                             "synctex_refusal(", "synctex_known(",
                             "sync_absent"):
                    self.assertNotIn(read, code)


class TestTheRemoval(unittest.TestCase):
    """The removal design rev 4.2: boot.py's removal pass runs with no core
    too, so it holds its own copies of core's names -- pinned equal here --
    and its words, each written in one place; core's half is host.removed,
    the five listener hooks it gates, and the cache write it skips."""

    BOOT = _defs(_tree("boot.py"))

    @staticmethod
    def boot(name):
        return ast.literal_eval(_module_assign("boot.py", name))

    @staticmethod
    def core(module, name):
        """A core constant: a literal, or a tuple/str built of others."""
        node = _module_assign(module, name)
        try:
            return ast.literal_eval(node)
        except ValueError:
            raise AssertionError("%s.%s is not a literal" % (module, name))

    def resolve(self, node, module):
        """A status key's node in status.py's BAR_KEYS / TEX_BAR_KEYS."""
        if isinstance(node, ast.Constant):
            return node.value
        source = {"V": "viewer.py", "declined": "declined.py",
                  "findpdf": "findpdf.py"}[node.value.id]
        return self.core(source, node.attr)

    def test_the_status_keys_are_every_key_core_sets(self):
        """W13 proves BAR_KEYS + TEX_BAR_KEYS + matches.TAB_STATUS is every
        key core sets on a view; boot's STATUS_KEYS is exactly that."""
        bar = _module_assign("status.py", "BAR_KEYS").args[0].args[0].elts
        tex = _module_assign("status.py", "TEX_BAR_KEYS").elts
        keys = {self.resolve(node, "status.py") for node in bar + tex}
        keys.add(self.core("matches.py", "TAB_STATUS"))
        self.assertEqual(sorted(self.boot("STATUS_KEYS")), sorted(keys))

    def test_the_panels_are_every_panel_core_makes(self):
        scheme = self.core("viewer.py", "SCHEME_PANEL")
        self.assertEqual(sorted(self.boot("PANELS")), sorted([
            self.core("status.py", "PANEL"), self.core("matches.py", "NAME"),
            self.core("viewer.py", "ANNOT_PANEL"), scheme,
            scheme + "_light", scheme + "_dark",
            self.core("findui.py", "REGEX_PANEL")]))
        # The scheme panel's two by that spelling, and no other maker.
        self.assertIn('"%s_%s" % (SCHEME_PANEL, which)',
                      _read("viewer.py").replace("'", '"'))
        for name in _core_modules():
            for node in ast.walk(_tree(name)):
                if isinstance(node, ast.Call) and _called(node) in (
                        "create_output_panel", "hidden_panel"):
                    arg = node.args[-1] if _called(node) == "hidden_panel" \
                        else node.args[0]
                    self.assertIn(ast.unparse(arg), (
                        "status.PANEL", "NAME", "ANNOT_PANEL", "name",
                        "SCHEME_PANEL", "'%s_%s' % (SCHEME_PANEL, which)",
                        "REGEX_PANEL"), name)

    def test_the_scheme_files_and_keys(self):
        import scheme
        self.assertEqual(tuple(self.boot("SCHEME_FOLDER")),
                         self.core("viewer.py", "SCHEME_FOLDER"))
        self.assertEqual(self.boot("SCHEME_RESOURCES"), "/".join(
            ("Packages",) + self.boot("SCHEME_FOLDER")) + "/")
        self.assertEqual(self.boot("SCHEME_EXTENSION"), scheme.EXTENSION)
        self.assertEqual(tuple(self.boot("SCHEME_KEYS")), scheme.SCHEME_KEYS)
        self.assertIn('value.startswith(SCHEME_RESOURCES)',
                      _code(_defs(_tree("viewer.py"))["_is_pages"]))
        call = _module_assign("boot.py", "SCHEME_FILE")
        pattern = re.compile(ast.literal_eval(call.args[0]), re.IGNORECASE)
        self.assertEqual(ast.unparse(call.args[1]), "re.IGNORECASE")
        # Every name scheme.file_name gives, #rrggbb or #rrggbbaa (sc4-5).
        for pair in (("#303841", "#d8dee9"), ("#303841ff", "#d8dee9"),
                     ("#303841", "#d8dee980"), ("#303841ff", "#d8dee9ff")):
            name = scheme.file_name(*pair)
            self.assertTrue(pattern.match(name), name)
            self.assertTrue(scheme.colours({"background": pair[0],
                                            "foreground": pair[1]}))
        for his in ("Pages 303841 d8dee9.sublime-color-scheme",
                    "My Pages 303841 d8dee9.hidden-color-scheme",
                    "Pages 303841 d8dee9.hidden-color-scheme.bak",
                    "Pages 3038 d8dee9.hidden-color-scheme"):
            self.assertFalse(pattern.match(his), his)

    def test_the_cache_files_and_the_other_names(self):
        self.assertEqual(self.boot("CACHE_FILES"), (
            self.core("viewer.py", "PLACES_FILE"),
            self.core("viewer.py", "OWN_SAVES_FILE"),
            self.core("viewer.py", "NOTICES_FILE"),
            self.core("findpdf.py", "CHOICES_FILE")))
        self.assertIn('os.path.join(sublime.cache_path(), %r, name)'
                      % self.boot("CACHE_FOLDER"),
                      _code(_defs(_tree("viewer.py"))["_cache_file"]))
        self.assertEqual(self.boot("REPORT_WRITTEN"),
                         self.core("status.py", "REPORT_WRITTEN"))
        self.assertEqual(self.boot("RESULTS_TAB"),
                         self.core("viewer.py", "RESULTS_TAB_SETTING"))
        self.assertEqual(self.boot("SAVE_AS_KEPT"),
                         self.core("viewer.py", "SAVE_AS_KEPT"))
        menu = self.core("viewer.py", "VIEW_SETTINGS")
        self.assertEqual(self.boot("CONTEXT_MENU"),
                         ("context_menu", menu["context_menu"]))
        self.assertEqual(self.boot("WORD_WRAP"),
                         ("word_wrap", menu["word_wrap"]))
        self.assertIn("own.set(%r, items)" % self.boot("MIRROR"),
                      _code(_defs(_tree("viewer.py"))["Viewer._save_pending"]))

    def test_each_word_is_written_in_one_place(self):
        """The note's and lines' words live in boot.py, the late lines in
        host.py, and in no other file."""
        for phrase, home in (("has since been removed", "boot.py"),
                             ("PdfPane was removed while this tab held",
                              "boot.py"),
                             ("while PdfPane was removed", "boot.py"),
                             ("PdfPane removed -- see the console", "boot.py"),
                             ("PdfPane was removed meanwhile", "host.py")):
            for name in ["boot.py"] + _core_files():
                strings = [text for _owner, text in _code_strings(_tree(name))
                           if phrase in text]
                self.assertEqual(bool(strings), name == home,
                                 (phrase, name, strings))

    def test_five_hooks_return_at_once_after_a_removal(self):
        """2.1(a), C16': keyed to host.removed, never to `retired` (a start
        that raised keeps its activations); on_pre_close and on_close stay
        open, so CLOSED is recorded and the close order works."""
        pdfpane = _defs(_tree("pdfpane.py"))
        for hook in ("on_activated", "on_activated_async", "on_deactivated",
                     "on_deactivated_async", "on_close_buffer"):
            first = _statements(pdfpane["PdfPaneListener." + hook])[0]
            self.assertEqual(ast.unparse(first),
                             "if sublime.removed:\n    return", hook)
        for hook in ("on_pre_close", "on_close"):
            self.assertNotIn("removed",
                             _refs(pdfpane["PdfPaneListener." + hook]), hook)
        # No other hook of the listener reads it, and nothing in core
        # writes it: boot sets it, once, before the generation stops.
        readers = [name for name, node in pdfpane.items()
                   if "removed" in _refs(node)]
        self.assertEqual(sorted(readers), sorted(
            "PdfPaneListener." + hook for hook in (
                "on_activated", "on_activated_async", "on_deactivated",
                "on_deactivated_async", "on_close_buffer")))
        for name in _core_files():
            for node in ast.walk(_tree(name)):
                if isinstance(node, (ast.Assign, ast.AugAssign)):
                    targets = node.targets if isinstance(node, ast.Assign) \
                        else [node.target]
                    for target in targets:
                        self.assertNotEqual(ast.unparse(target),
                                            "sublime.removed", name)
        self.assertEqual(ast.literal_eval(_module_assign("host.py",
                                                         "removed")), None)
        self.assertIn("setattr(_host_of(core), 'removed', route)",
                      _code(self.BOOT["plugin_unloaded"]))

    def test_the_cache_write_is_skipped_on_the_event_route_only(self):
        """save_places, which shutdown and each Viewer's close call, writes
        nothing on Package Control's route, and is the only writer of the
        places and the hooks' batches."""
        code = _code(_defs(_tree("viewer.py"))["save_places"])
        self.assertTrue(code.startswith(
            "global _places_dirty\nif sublime.removed == 'event':\n"
            "    return\n"), code[:120])
        self.assertIn("save_places()",
                      _code(_defs(_tree("viewer.py"))["shutdown"]))
        writers = [name for name, node in _defs(_tree("viewer.py")).items()
                   if "PLACES_FILE" in _refs(node)
                   and "_cache_write" in _refs(node)]
        self.assertEqual(writers, ["save_places"])
        self.assertIn("if route == 'event' else 0",
                      _code(self.BOOT["_removal_pass"]))

    def test_the_late_lines_say_removed(self):
        code = _code(_defs(_tree("host.py"))["say_late"])
        self.assertIn("{LATE: REMOVED_LATE, LATE_NOTE: REMOVED_LATE_NOTE}",
                      code)
        self.assertNotIn("try again", self.core("host.py", "REMOVED_LATE"))
        self.assertNotIn("add it again",
                         self.core("host.py", "REMOVED_LATE_NOTE"))

    def test_the_order_of_the_unload(self):
        """Section 3: the route and the plan while core is live, no
        hand-over, today's detach, core's unloads, then the pass, then the
        forget; the managed fact before Package Control is asked."""
        code = _code(self.BOOT["plugin_unloaded"])
        order = ["_removal(vouched)", "_plan(core)", "_drop_handoff",
                 "_detach_all", "module.plugin_unloaded", "_removal_pass",
                 "_forget_generation"]
        self.assertEqual([code.index(part) for part in order],
                         sorted(code.index(part) for part in order))
        removal = _code(self.BOOT["_removal"])
        self.assertLess(removal.index("MANAGED_AT_LOAD"),
                        removal.index("pc_event"))
        self.assertIn("MANAGED_AT_LOAD and pc_event('remove')",
                      ast.unparse(_module_assign("boot.py", "REMOVE_AT_LOAD")))
        self.assertIn("sweep_now(keep_latest=False, take=False)",
                      _code(self.BOOT["_removal_pass"]))

"""core/host.py, run: the one module through which core/ reaches Sublime
(SUB+ G-7).

host.py imports only `sublime` and the standard library, so it runs here
over a stand-in `sublime` module put in sys.modules for the import and taken
out again: the rest of the suite stays headless.
"""

import importlib.util
import os
import sys
import types
import unittest

HOST = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))), "core", "host.py")


class _Window:
    def __init__(self):
        self.calls = []

    # A window has an id: show_input_panel takes the window's note-panel
    # record off by it (part 2 §K).
    def id(self):
        return 1

    def show_input_panel(self, *args):
        self.calls.append(("input", args))
        return "the input view"

    def show_quick_panel(self, *args, **kwargs):
        self.calls.append(("quick", args, kwargs))


def _load():
    """(host, the stand-in sublime): a fresh import of core/host.py."""
    fake = types.ModuleType("sublime")
    fake.later = []
    fake.set_timeout = lambda fn, delay=0: fake.later.append(fn)
    fake.set_timeout_async = lambda fn, delay=0: fake.later.append(fn)
    fake.said = []
    fake.status_message = fake.said.append
    fake.Region = object
    saved = sys.modules.get("sublime")
    sys.modules["sublime"] = fake
    try:
        spec = importlib.util.spec_from_file_location("host_under_test", HOST)
        host = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(host)
    finally:
        if saved is None:
            del sys.modules["sublime"]
        else:
            sys.modules["sublime"] = saved
    return host, fake


class TestHostBindsLate(unittest.TestCase):

    def test_a_name_patched_after_the_import_is_the_one_seen(self):
        host, fake = _load()
        said = []
        fake.status_message = said.append
        host.status_message("seen")
        self.assertEqual(said, ["seen"])
        self.assertIs(host.Region, object)

    def test_a_missing_name_is_an_attribute_error(self):
        host, _fake = _load()
        with self.assertRaises(AttributeError):
            host.no_such_function

    def test_each_import_is_its_own_generation(self):
        first, _fake = _load()
        second, _fake = _load()
        self.assertNotEqual(first.GENERATION, second.GENERATION)
        self.assertFalse(first.retired)


class TestARetiredGenerationRunsNothing(unittest.TestCase):

    def test_timers(self):
        host, fake = _load()
        ran = []
        host.set_timeout(lambda: ran.append("ui"), 10)
        host.set_timeout_async(lambda: ran.append("async"))
        fake.later[0]()
        self.assertEqual(ran, ["ui"])
        host.retired = True
        fake.later[1]()
        self.assertEqual(ran, ["ui"])

    def test_a_queued_callback_keeps_its_name(self):
        """The harness reads a queued timer by its name (scheme_probe P18)."""
        host, fake = _load()

        def _settle():
            pass
        host.set_timeout(_settle, 50)
        self.assertEqual(fake.later[0].__qualname__, _settle.__qualname__)

    def test_the_input_panels_three_callbacks(self):
        host, _fake = _load()
        window, ran = _Window(), []
        self.assertEqual(host.show_input_panel(
            window, "Caption:", "start", lambda t: ran.append(("done", t)),
            lambda t: ran.append(("change", t)),
            lambda: ran.append("cancel")), "the input view")
        caption, initial, done, change, cancel = window.calls[0][1]
        self.assertEqual((caption, initial), ("Caption:", "start"))
        done("a"), change("b"), cancel()
        self.assertEqual(ran, [("done", "a"), ("change", "b"), "cancel"])
        host.retired = True
        done("c"), change("d"), cancel()
        self.assertEqual(len(ran), 3)

    def test_none_stays_none(self):
        host, _fake = _load()
        window = _Window()
        host.show_input_panel(window, "Caption:", "", None, None, None)
        self.assertEqual(window.calls[0][1][2:], (None, None, None))

    def test_keep_text_gates_only_the_action(self):
        host, _fake = _load()
        window, ran = _Window(), []
        host.show_input_panel(window, "Note:", "", None,
                              lambda t: ran.append(t), None, keep_text=True)
        change = window.calls[0][1][3]
        change("typed")
        host.retired = True
        change("typed after")
        self.assertEqual(ran, ["typed"])

    def test_the_quick_panels_callbacks_and_its_other_arguments(self):
        """on_select, and on_highlight: a preview runs the code too
        (pdfpane.py's outline moves the page as it is browsed)."""
        host, _fake = _load()
        window, ran = _Window(), []
        host.show_quick_panel(window, ["a", "b"], lambda i: ran.append(i), 0,
                              1, lambda i: ran.append(("preview", i)))
        items, select, flags, start, highlight = window.calls[0][1]
        self.assertEqual((items, flags, start), (["a", "b"], 0, 1))
        select(0), highlight(1)
        host.retired = True
        select(1), highlight(0)
        self.assertEqual(ran, [0, ("preview", 1)])
        host.show_quick_panel(window, ["a"], lambda i: ran.append(i),
                              on_highlight=lambda i: ran.append(i))
        window.calls[1][2]["on_highlight"](0)
        self.assertEqual(ran, [0, ("preview", 1)])



class TestWhatALateCallSays(unittest.TestCase):
    """C-2's K-8 line, at a user action only (round-2 F2 (b)), and a note
    panel's text kept (G-3'', round-2 F3)."""

    def test_a_timer_is_silent_unless_it_carries_a_users_action(self):
        host, fake = _load()
        host.set_timeout(lambda: None)
        host.set_timeout(lambda: None, late_line=True)
        asked = []
        host.set_timeout_async(lambda: None,
                               late_line=lambda: asked.append(1) or False)
        host.retired = True
        fake.later[0]()
        self.assertEqual(fake.said, [])
        fake.later[1]()
        self.assertEqual(fake.said, [host.LATE])
        fake.later[2]()
        self.assertEqual((fake.said, asked), ([host.LATE], [1]))

    def test_a_stopped_commands_run_does_nothing_and_says_stale(self):
        """F2: Sublime keeps a Python-side reload's old command instances
        (M2); stop_commands makes their class's run say STALE, once per
        run, whatever it is handed, and run nothing of its own."""
        host, fake = _load()
        ran = []

        class Text(object):
            def __init__(self, view):
                self.view = view

            def run(self, edit, **args):
                ran.append(args)

        class Window(object):
            def run(self, **args):
                ran.append(args)
        text, window = Text("a view"), Window()
        host.stop_commands([Text, Window])
        self.assertIsNone(text.run("an edit", event={"x": 1}))
        window.run(path="b.pdf")
        self.assertEqual((ran, fake.said), ([], [host.STALE] * 2))
        self.assertTrue(host.STALE.startswith("PdfPane was reloaded "
                                              "meanwhile"))

    def test_a_panels_answer_says_it_and_its_escape_does_not(self):
        host, fake = _load()
        window = _Window()
        host.show_input_panel(window, "Page:", "", lambda t: None, None,
                              lambda: None)
        _caption, _initial, done, _change, cancel = window.calls[0][1]
        host.retired = True
        cancel()
        self.assertEqual(fake.said, [])
        done("5")
        self.assertEqual(fake.said, [host.LATE])

    def test_a_quick_panels_choice_says_it_and_nothing_else_does(self):
        host, fake = _load()
        window = _Window()
        host.show_quick_panel(window, ["a"], lambda i: None, 0, 0,
                              lambda i: None)
        _items, select, _flags, _start, highlight = window.calls[0][1]
        host.retired = True
        highlight(0), select(-1)
        self.assertEqual(fake.said, [])
        select(0)
        self.assertEqual(fake.said, [host.LATE])

    def test_a_note_panel_prints_what_was_typed_even_after_the_stop(self):
        import contextlib
        import io
        host, fake = _load()
        window = _Window()
        host.show_input_panel(window, "Note:", "old", lambda t: None, None,
                              None, keep_text=True)
        _caption, _initial, done, change, cancel = window.calls[0][1]
        change("old and")
        host.retired = True
        change("old and AFTER")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cancel()                    # Escape, or a new prompt replacing it
            done("old and AFTER again")
        self.assertIn('"old and AFTER"', out.getvalue())
        self.assertIn('"old and AFTER again"', out.getvalue())
        self.assertEqual(fake.said, [host.LATE_NOTE, host.LATE_NOTE])

    def test_a_note_panel_with_nothing_typed_loses_nothing(self):
        host, fake = _load()
        window = _Window()
        host.show_input_panel(window, "Note:", "old", lambda t: None, None,
                              None, keep_text=True, baseline="old")
        _caption, _initial, done, _change, cancel = window.calls[0][1]
        host.retired = True
        cancel()
        self.assertEqual(fake.said, [])
        done("old")
        self.assertEqual(fake.said, [host.LATE])

    def test_a_reopened_panel_prints_what_it_was_reopened_with(self):
        """A refused commit reopens the panel with his typed text as its
        initial text, which is nowhere else: an Escape after the stop
        prints it, the baseline being the note's saved text."""
        import contextlib
        import io
        host, fake = _load()
        window = _Window()
        host.show_input_panel(window, "Note:", "his typed words",
                              lambda t: None, None, None, keep_text=True,
                              baseline="")
        cancel = window.calls[0][1][4]
        host.retired = True
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cancel()
        self.assertIn('"his typed words"', out.getvalue())
        self.assertEqual(fake.said, [host.LATE_NOTE])

    def test_a_password_panel_never_prints_what_was_typed(self):
        import contextlib
        import io
        host, _fake = _load()
        window = _Window()
        host.show_input_panel(window, "Password:", "", lambda t: None, None,
                              None)
        done = window.calls[0][1][2]
        host.retired = True
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            done("secret")
        self.assertNotIn("secret", out.getvalue())


if __name__ == "__main__":
    unittest.main()

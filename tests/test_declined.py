"""The declined-reload rule's pure half (core/declined.py): poll's decide,
the lines, the cause of a refused save read from real call stacks, the
deactivations' FIFOs, and 1.5's show, pending, absorb and release.

The design is changed-on-disk/design.md (v9 amended); each test names the
row or finding it holds. The frames here are real: a function named
`pdfpane_modal` compiled into a module named "...core.viewer", a thread
parked in a `run_command` of a class in a module named "sublime" below an
`on_deactivated_async`, as Sublime's own stacks were measured (RJ16e).
"""

import threading
import types
import unittest
from unittest import mock

import declined


# -- real stacks --------------------------------------------------------------

def _module(name, source):
    """A module named `name` with `source` run in it: frames of its
    functions report that module name (f_globals['__name__'])."""
    module = types.ModuleType(name)
    exec(compile(source, "<%s>" % name, "exec"), module.__dict__)
    return module


#: Our marker, as core/viewer.py defines it: called with about_buffer.
VIEWER = _module("PdfPane.core.viewer", '''
def pdfpane_modal(about_buffer, fn, *args):
    return fn(*args)
''')

#: The same names in a module that is not ours: never the marker.
OTHER = _module("SomePackage.helpers", '''
def pdfpane_modal(about_buffer, fn, *args):
    return fn(*args)
''')

#: A reloaded generation: new code objects, the same names (V9-4).
RELOADED = _module("PdfPane.core.viewer", '''
def pdfpane_modal(about_buffer, fn, *args):
    return fn(*args)
''')

#: sublime.View, as the real module spells run_command.
SUBLIME = _module("sublime", '''
class View:
    def __init__(self, view_id, buffer_id):
        self.view_id, self._buffer = view_id, buffer_id
    def id(self):
        return self.view_id
    def buffer_id(self):
        return self._buffer
    def run_command(self, cmd, args=None):
        return RUN(self, cmd, args)
RUN = None
''')


class EventListener:
    pass


class ViewEventListener:
    pass


class SaveOnFocusLost(EventListener):
    """Default's save_on_focus_lost.py, its one handler."""

    def on_deactivated_async(self, view):
        view.run_command("save", {"quiet": True, "async": True})


class Wrapped(EventListener):
    """A saver with a wrapper between its handler and run_command: allowed
    (V9-2, `run_command('save')` at any depth below the handler)."""

    def on_deactivated_async(self, view):
        self.helper(view)

    def helper(self, view):
        view.run_command("save")


class WaitsInFileName(EventListener):
    """RJE16e's 73 false positives: the handler frozen in file_name(), no
    run_command('save') frame at all."""

    def on_deactivated_async(self, view):
        SUBLIME.RUN(view, "file_name", None)


class VelSaver(ViewEventListener):
    def __init__(self, view):
        self.view = view

    def on_deactivated_async(self):
        self.view.run_command("save")


class PdfPaneListener(EventListener):
    pass


def stack_here():
    import sys
    return sys._getframe(1)


class TestDecide(unittest.TestCase):
    """Poll's tick (0.3), its five steps in order."""

    CLAIM = (10, 100)

    def test_missing_is_gone(self):
        self.assertEqual(declined.decide(self.CLAIM, None, False, True,
                                         True), declined.GONE)

    def test_the_claim_again_is_claimed(self):
        """D9: a put-back."""
        self.assertEqual(declined.decide(self.CLAIM, (10, 100), True, True,
                                         True), declined.CLAIMED)

    def test_not_complete_is_writing_before_anything_else(self):
        """D12: no %%EOF -- writing, whatever the tab or the setting say."""
        for asks in (True, False):
            for reload in (True, False):
                self.assertEqual(declined.decide(
                    self.CLAIM, (11, 100), False, asks, reload),
                    declined.WRITING)

    def test_asks_first_decides_changed(self):
        """Q2 as of 2026-11-20 (F1): where the tab asks first (unsaved
        marks, or always_prompt_for_file_reload), PdfPane's ask decides."""
        self.assertEqual(declined.decide(self.CLAIM, (11, 100), True, True,
                                         True), declined.CHANGED)
        self.assertEqual(declined.decide(
            self.CLAIM, (11, 100), True, asks_first=True,
            reload_on_change=True), declined.CHANGED)

    def test_reload_on_change_reloads_otherwise_declined(self):
        """D1, D17."""
        self.assertEqual(declined.decide(self.CLAIM, (11, 100), True, False,
                                         True), declined.RELOAD)
        self.assertEqual(declined.decide(self.CLAIM, (11, 100), True, False,
                                         False), declined.CHANGED)

    def test_a_failed_file_is_not_retried(self):
        """0.3: failed_at keeps step 5 from retrying the file it failed
        on; a newer file is tried."""
        self.assertEqual(declined.decide(self.CLAIM, (11, 100), True, False,
                                         True, failed_at=(11, 100)),
                         declined.CHANGED)
        self.assertEqual(declined.decide(self.CLAIM, (12, 100), True, False,
                                         True, failed_at=(11, 100)),
                         declined.RELOAD)

    def test_size_alone_and_mtime_alone_each_change(self):
        """The change test is (mtime_ns, size) against the claim, no hash
        (L2 is the rewrite that keeps both)."""
        for now in ((10, 101), (11, 100)):
            self.assertEqual(declined.decide(self.CLAIM, now, True, False,
                                             False), declined.CHANGED)


class TestToldOnSource(unittest.TestCase):
    """The review of fwd-refuse, F1: a line of the PDF's tab told on the
    .tex names the PDF's tab, never "this tab" (which there is the .tex);
    file names are never rewritten."""

    PDF = "/w/main.pdf"

    def test_this_tab_names_the_pdfs_tab(self):
        said = declined.told_on_source(
            "PdfPane: main.pdf needs a password now -- close this tab and "
            "open main.pdf again", self.PDF)
        self.assertEqual(said, "PdfPane: main.pdf needs a password now -- "
                         "close main.pdf's tab and open main.pdf again")
        self.assertEqual(
            declined.told_on_source(declined.disk_line(self.PDF), self.PDF),
            "PdfPane: main.pdf changed on disk (its date or size) since "
            "main.pdf's tab read it -- PdfPane: Reload in main.pdf's tab "
            "reads it again")
        self.assertEqual(declined.told_on_source(
            "This tab's mutool cannot reach it", self.PDF),
            "main.pdf's tab's mutool cannot reach it")

    def test_reload_says_where_it_works(self):
        """PdfPane: Reload does nothing from the .tex (focus_sel_probe
        OPK12): every Reload remedy names the PDF's tab there."""
        pdf = self.PDF
        self.assertEqual(
            declined.told_on_source(declined.press_dropped_line(
                declined.disk_line(pdf), declined.CHANGED), pdf),
            "PdfPane: main.pdf changed on disk (its date or size) since "
            "main.pdf's tab read it -- PdfPane: Reload in main.pdf's tab "
            "reads it again -- the forward search was not run; Reload in "
            "main.pdf's tab, then search again")
        self.assertEqual(
            declined.told_on_source(declined.failed_line(pdf, "boom"), pdf),
            "PdfPane: main.pdf changed on disk and could not be read "
            "(boom) -- PdfPane: Reload in main.pdf's tab tries again")
        self.assertEqual(declined.told_on_source(
            "PdfPane: could not open main.pdf -- set mutool_path, then "
            "PdfPane: Reload", pdf),
            "PdfPane: could not open main.pdf -- set mutool_path, then "
            "PdfPane: Reload in main.pdf's tab")

    def test_names_are_kept(self):
        pdf = "/w/this tab.pdf"
        self.assertEqual(
            declined.told_on_source(declined.disk_head(pdf), pdf),
            "PdfPane: this tab.pdf changed on disk (its date or size) since "
            "this tab.pdf's tab read it")
        self.assertEqual(declined.told_on_source(
            "PdfPane: this tab.tex is not part of main.pdf", self.PDF,
            ("/w/this tab.tex", "this tab.tex")),
            "PdfPane: this tab.tex is not part of main.pdf")
        pdf = "/w/Reload.pdf"
        self.assertEqual(declined.told_on_source(
            "PdfPane: Reload.pdf is not there -- PdfPane: Reload when it "
            "is back", pdf),
            "PdfPane: Reload.pdf is not there -- PdfPane: Reload in "
            "Reload.pdf's tab when it is back")

    def test_what_it_puts_in_is_not_rewritten(self):
        """The re-review of 81ffc9e: one pass, so the PDF's name inside
        "x.pdf's tab" is never scanned again."""
        pdf = "/w/Reload.pdf"
        self.assertEqual(
            declined.told_on_source(declined.disk_line(pdf), pdf),
            "PdfPane: Reload.pdf changed on disk (its date or size) since "
            "Reload.pdf's tab read it -- PdfPane: Reload in Reload.pdf's "
            "tab reads it again")
        pdf = "/w/Reload notes.pdf"
        self.assertEqual(declined.told_on_source(
            "PdfPane: Reload notes.pdf needs a password now -- close this "
            "tab and open Reload notes.pdf again", pdf),
            "PdfPane: Reload notes.pdf needs a password now -- close Reload "
            "notes.pdf's tab and open Reload notes.pdf again")
        pdf = "/w/this tab.pdf"
        self.assertEqual(
            declined.told_on_source(declined.disk_line(pdf), pdf),
            "PdfPane: this tab.pdf changed on disk (its date or size) since "
            "this tab.pdf's tab read it -- PdfPane: Reload in this tab.pdf's "
            "tab reads it again")

    def test_nothing_else_changes(self):
        for line in ("PdfPane: main.pdf is no longer on disk", "",
                     "PdfPane: main.pdf is changing on disk -- try again "
                     "in a moment", "PdfPane: this tabular page",
                     "PdfPane: synthis tab", "PdfPane: after a reload",
                     "PdfPane: Reloaded main.pdf"):
            self.assertEqual(declined.told_on_source(line, self.PDF), line)
        self.assertEqual(declined.told_on_source("close this tab", None),
                         "close this tab")


class TestTheLines(unittest.TestCase):
    """The design's words, each said once here."""

    def test_the_held_line(self):
        self.assertEqual(
            declined.disk_line("/a/x.pdf"),
            "PdfPane: x.pdf changed on disk (its date or size) since this tab "
            "read it -- PdfPane: Reload reads it again")

    def test_the_failed_line_and_the_writing_reply(self):
        self.assertEqual(
            declined.failed_line("/a/x.pdf", "boom"),
            "PdfPane: x.pdf changed on disk and could not be read (boom) -- "
            "PdfPane: Reload tries again")
        self.assertEqual(declined.writing_line("/a/x.pdf"),
                         "PdfPane: x.pdf on disk does not end with %%EOF")

    def test_u7_the_writing_tiers_as_rendered(self):
        """EOF U7: the four tier lines as the bar shows them -- %%EOF
        rendered, the quiet one formatted from WRITING_QUIET_S, none with
        " yet", "try again" or a Reload; and the ask's unreadable answer.
        Reverts: a literal "30 s"; "%%EOF" in a %-formatted literal."""
        lines = {
            "writing": "PdfPane: thesis.pdf on disk does not end with %%EOF",
            "quiet": "PdfPane: thesis.pdf on disk does not end with %%EOF "
                     "and has not changed for 30 s -- it may be cut short "
                     "or have bytes after its end",
            "stopped": "PdfPane: thesis.pdf on disk does not end with %%EOF "
                       "ever since PdfPane stopped its save -- it may be "
                       "damaged",
            "unread": "PdfPane: thesis.pdf changed on disk and could not be "
                      "read just now",
        }
        lengths = {"writing": 51, "quiet": 131, "stopped": 108, "unread": 66}
        for tier, line in lines.items():
            said = declined.writing_line("/a/thesis.pdf", tier)
            self.assertEqual(said, line, tier)
            self.assertEqual(len(said), lengths[tier], tier)
            self.assertNotIn(" yet", said, tier)
            self.assertNotIn("try again", said, tier)
            self.assertNotIn("Reload", said, tier)
        self.assertEqual(declined.writing_line("/a/thesis.pdf"),
                         lines["writing"])
        with mock.patch.object(declined, "WRITING_QUIET_S", 45):
            self.assertIn("has not changed for 45 s -- ",
                          declined.writing_line("/a/thesis.pdf", "quiet"))
        said = declined.unreadable_line("/a/thesis.pdf")
        self.assertEqual(said, "PdfPane: thesis.pdf could not be read just "
                               "now -- it was not reloaded")
        self.assertEqual(len(said), 69)
        self.assertNotIn("try again", said)

    def test_the_dialog_says_marks_only_with_marks(self):
        """D13: {marks} one sentence, only with unsaved marks; forward search
        omits "Then ... again"."""
        with_marks = declined.action_text("x.pdf", "copy text", True)
        without = declined.action_text("x.pdf", "copy text", False)
        self.assertIn(declined.MARKS_SENTENCE, with_marks)
        self.assertNotIn("unsaved", without)
        self.assertTrue(without.endswith("Reload it now? Then copy text "
                                         "again."))
        forward = declined.action_text("x.pdf", "show this line", True,
                                       again=False)
        self.assertTrue(forward.endswith("Reload it now?"))

    def test_the_ask_after_a_refused_save(self):
        """1.3: one text for every route; Save As's own."""
        text = declined.refused_text("x.pdf", True)
        self.assertTrue(text.startswith(
            "x.pdf changed on disk (its date or size) since this tab read "
            "it, so your unsaved marks were not saved into it."))
        self.assertTrue(text.endswith("Reload it now? Then save again."))
        save_as = declined.refused_text("x.pdf", True, save_as=True)
        self.assertIn("so the copy was not made.", save_as)
        self.assertTrue(save_as.endswith("Then Save As again."))

    def test_the_warning(self):
        self.assertEqual(
            declined.warning_line("x.pdf"),
            "PdfPane: x.pdf changed on disk -- your marks may have moved or "
            "gone; check them")

    def test_export_and_print_lines(self):
        """D16: each refusal with its own true line."""
        self.assertEqual(
            declined.job_moved_line("x.pdf", "exported"),
            "PdfPane: x.pdf changed on disk while PdfPane exported it -- "
            "nothing was written. PdfPane: Reload reads it again")
        self.assertEqual(
            declined.job_saved_line("x.pdf", "printed", "print"),
            "PdfPane: x.pdf was saved while PdfPane printed it -- print "
            "again")

    def test_find_s_stopped_line(self):
        """D21."""
        self.assertEqual(
            declined.find_stopped_line("x.pdf", 3, 70),
            "PdfPane: x.pdf changed on disk -- search stopped at page 3 of "
            "70; PdfPane: Reload reads it again")


class TestTheMarker(unittest.TestCase):
    """1.5 (a)'s half: a frame named pdfpane_modal in a module whose name
    ends .core.viewer is on the stack, with its about_buffer (D33)."""

    def test_in_our_modal_with_its_buffer(self):
        found = VIEWER.pdfpane_modal(7, lambda: declined.in_our_modal(
            stack_here()))
        self.assertEqual(found, (True, 7))

    def test_not_in_a_modal(self):
        self.assertIsNone(declined.in_our_modal(stack_here()))

    def test_another_module_s_function_of_that_name_is_not_ours(self):
        """D33 (v): another plugin's dialog."""
        found = OTHER.pdfpane_modal(7, lambda: declined.in_our_modal(
            stack_here()))
        self.assertIsNone(found)

    def test_a_reloaded_module_s_marker_is_recognised(self):
        """D33 (iv), V9-4: by name, never by code object."""
        self.assertIsNot(RELOADED.pdfpane_modal.__code__,
                         VIEWER.pdfpane_modal.__code__)
        found = RELOADED.pdfpane_modal(9, lambda: declined.in_our_modal(
            stack_here()))
        self.assertEqual(found, (True, 9))

    def test_the_innermost_marker_answers(self):
        found = VIEWER.pdfpane_modal(1, lambda: VIEWER.pdfpane_modal(
            2, lambda: declined.in_our_modal(stack_here())))
        self.assertEqual(found, (True, 2))

    def test_a_bad_frame_reads_his(self):
        self.assertIsNone(declined.in_our_modal(object()))


class TestTheFocusLostSave(unittest.TestCase):
    """1.5 (b)'s frames on the async thread: signature 1, read from another
    thread with sys._current_frames, as the pre does (D34)."""

    def run_parked(self, listener, view, call=None):
        """`listener`'s on_deactivated_async on its own thread, parked
        inside whatever it calls through View.run_command; the classifier
        reads that thread's stack. Returns focus_lost_save's answer."""
        import sys
        parked, release = threading.Event(), threading.Event()

        def run(v, cmd, args):
            parked.set()
            release.wait(5)

        SUBLIME.RUN = run
        thread = threading.Thread(
            target=call or (lambda: listener.on_deactivated_async(view)))
        thread.start()
        try:
            self.assertTrue(parked.wait(5))
            top = sys._current_frames()[thread.ident]
            try:
                return declined.focus_lost_save(
                    top, SUBLIME.View, (EventListener, ViewEventListener))
            finally:
                del top
        finally:
            release.set()
            thread.join(5)

    def test_default_s_save(self):
        view = SUBLIME.View(3, 30)
        saver = SaveOnFocusLost()
        found = self.run_parked(saver, view)
        self.assertIs(found[0], view)
        self.assertIs(found[1], saver)
        # Its args: Default's save is quiet (Calls 18, 20).
        self.assertEqual(found[2], {"quiet": True, "async": True})

    def test_a_wrapper_between_is_allowed(self):
        """V9-2: adjacency is not required."""
        view = SUBLIME.View(3, 30)
        saver = Wrapped()
        self.assertIs(self.run_parked(saver, view)[1], saver)

    def test_no_save_frame_is_not_the_signature(self):
        """RJ16e's 73 false positives: Default waiting in file_name()."""
        self.assertIsNone(self.run_parked(WaitsInFileName(),
                                          SUBLIME.View(3, 30)))

    def test_a_view_event_listener(self):
        view = SUBLIME.View(3, 30)
        saver = VelSaver(view)
        found = self.run_parked(saver, view,
                                call=saver.on_deactivated_async)
        self.assertIs(found[1], saver)

    def test_a_run_command_of_another_command_is_not_a_save(self):
        view = SUBLIME.View(3, 30)

        class Builds(EventListener):
            def on_deactivated_async(self, v):
                v.run_command("build")

        self.assertIsNone(self.run_parked(Builds(), view))


class TestTheListenerPosition(unittest.TestCase):
    """V9-2: which deactivation a saver answers, by its place against
    PdfPane's in all_callbacks['on_deactivated_async']."""

    def test_a_saver_before_pdfpane_reads_the_head(self):
        default, ours = SaveOnFocusLost(), PdfPaneListener()
        self.assertFalse(declined.saver_after_ours(
            default, [default, ours], PdfPaneListener, ViewEventListener))

    def test_a_saver_after_pdfpane_reads_the_last_popped(self):
        """A User/ saver, a later package, Default reloaded after PdfPane."""
        user, ours = SaveOnFocusLost(), PdfPaneListener()
        self.assertTrue(declined.saver_after_ours(
            user, [ours, user], PdfPaneListener, ViewEventListener))

    def test_a_view_event_listener_always_runs_after(self):
        saver = VelSaver(None)
        self.assertTrue(declined.saver_after_ours(
            saver, [PdfPaneListener()], PdfPaneListener, ViewEventListener))

    def test_unknown_places_read_the_head(self):
        self.assertFalse(declined.saver_after_ours(
            SaveOnFocusLost(), [], PdfPaneListener, ViewEventListener))


class TestTheDeactivations(unittest.TestCase):
    """1.5 (b)'s FIFO per view, and V8-6."""

    def test_the_head_and_the_last_popped(self):
        fifo = declined.Deactivations()
        fifo.push(1, True)
        fifo.push(1, False)
        self.assertIs(declined.answered_tag(fifo, 1, False), True)
        fifo.pop(1)
        self.assertIs(declined.answered_tag(fifo, 1, True), True)
        self.assertIs(declined.answered_tag(fifo, 1, False), False)
        fifo.pop(1)
        self.assertIs(declined.answered_tag(fifo, 1, True), False)
        fifo.pop(1)
        self.assertIsNone(declined.answered_tag(fifo, 1, True))

    def test_dropped_at_on_close(self):
        """D37: the FIFO gone, no stale tags."""
        fifo = declined.Deactivations()
        fifo.push(1, True)
        fifo.drop(1)
        self.assertIsNone(fifo.head(1))
        self.assertEqual(fifo.views(), set())


class TestTheFocusLostHold(unittest.TestCase):
    """Call 21: what a held view keeps, and how it is put back."""

    class Settings(dict):
        def get(self, k, d=None):
            return dict.get(self, k, self.prefs.get(k, d))

        def set(self, k, v):
            self[k] = v

        def erase(self, k):
            self.pop(k, None)

    def settings(self, own=None, prefs=None):
        settings = self.Settings(own or {})
        settings.prefs = prefs or {}
        return settings

    def hold(self, settings):
        value = settings.get(declined.SOFL)
        settings.erase(declined.SOFL)
        settings.set(declined.SOFL_HELD,
                     declined.sofl_kept(value, settings.get(declined.SOFL)))
        settings.set(declined.SOFL, False)

    def test_its_own_value_comes_back(self):
        settings = self.settings({declined.SOFL: True})
        self.hold(settings)
        self.assertIs(settings.get(declined.SOFL), False)
        self.assertIs(declined.sofl_value(settings), True)
        self.assertTrue(declined.sofl_restore(settings))
        self.assertEqual(dict(settings), {declined.SOFL: True})

    def test_an_inherited_value_is_erased_back(self):
        settings = self.settings(prefs={declined.SOFL: True})
        self.hold(settings)
        self.assertIs(declined.sofl_value(settings), True)
        declined.sofl_restore(settings)
        self.assertEqual(dict(settings), {})
        self.assertIs(settings.get(declined.SOFL), True)

    def test_its_own_false_over_an_inherited_true_stays_its_own(self):
        settings = self.settings({declined.SOFL: False},
                                 {declined.SOFL: True})
        self.hold(settings)
        declined.sofl_restore(settings)
        self.assertEqual(dict(settings), {declined.SOFL: False})

    def test_a_view_never_held_is_left_alone(self):
        settings = self.settings({declined.SOFL: True})
        self.assertFalse(declined.sofl_restore(settings))
        self.assertEqual(dict(settings), {declined.SOFL: True})


class TestTheAsks(unittest.TestCase):
    """1.5's show, pending, absorb and release."""

    def record(self, buffer_id=10, view_id=1):
        return declined.Record(view_id, buffer_id, 3, "save")

    def asks(self):
        asks = declined.Asks()
        asks.activated(1)
        return asks

    def test_shown_when_nothing_holds_it(self):
        asks = self.asks()
        self.assertEqual(asks.place(self.record(), 100, False),
                         declined.SHOWN)

    def test_pending_while_focus_is_none(self):
        """D28: another program in front, or a box up."""
        asks = self.asks()
        asks.deactivated(1)
        self.assertEqual(asks.place(self.record(), 100, False),
                         declined.PENDING)
        self.assertIsNone(asks.release(lambda r: 100, lambda r: False))
        asks.activated(1)
        self.assertEqual(asks.release(lambda r: 100, lambda r: False),
                         self.record())

    def test_the_deactivation_of_another_view_keeps_focus(self):
        asks = self.asks()
        asks.deactivated(2)
        self.assertEqual(asks.focus, 1)

    def test_pending_under_a_close_scope_in_its_window_only(self):
        """D27, D32: per window."""
        asks = self.asks()
        asks.close_hook(100, "close")
        self.assertEqual(asks.place(self.record(), 100, False),
                         declined.PENDING)
        other = self.record(buffer_id=20)
        self.assertEqual(asks.place(other, 200, False), declined.SHOWN)
        self.assertTrue(asks.close_post(100, "close"))
        self.assertEqual(asks.release(lambda r: 100, lambda r: False),
                         self.record())

    def test_a_scope_ends_at_the_window_s_closing(self):
        """D32, F8."""
        asks = self.asks()
        asks.close_hook(100, "close_window")
        asks.window_closing(100)
        self.assertEqual(asks.place(self.record(), 100, False),
                         declined.SHOWN)

    def test_prompt_select_workspace_opens_no_scope(self):
        """F7."""
        asks = self.asks()
        asks.close_hook(100, "prompt_select_workspace")
        self.assertEqual(asks.scopes, {})

    def test_absorbed_under_a_reload_ask_of_its_buffer(self):
        """Call 15: under a Reload ask only."""
        asks = self.asks()
        asks.enter(10, reload_ask=True)
        self.assertEqual(asks.place(self.record(), 100, False),
                         declined.ABSORBED)
        asks.leave()
        asks.enter(10, reload_ask=False)            # Discard, a link
        self.assertEqual(asks.place(self.record(), 100, False),
                         declined.PENDING)

    def test_another_buffer_under_our_modal_is_pending(self):
        """V9-1: never stacked, shown after the return."""
        asks = self.asks()
        asks.enter(10, reload_ask=True)
        other = self.record(buffer_id=20)
        self.assertEqual(asks.place(other, 100, False), declined.PENDING)
        self.assertIsNone(asks.release(lambda r: 100, lambda r: False))
        asks.leave()
        self.assertEqual(asks.release(lambda r: 100, lambda r: False), other)

    def test_one_per_buffer_merging(self):
        asks = self.asks()
        asks.deactivated(1)
        first, second = self.record(view_id=1), self.record(view_id=2)
        asks.place(first, 100, False)
        asks.place(second, 100, False)
        self.assertEqual(list(asks.pending.values()), [second])

    def test_a_save_open_holds_it(self):
        """F4: the Ja save's pre opens a save of the buffer."""
        asks = self.asks()
        self.assertEqual(asks.place(self.record(), 100, True),
                         declined.PENDING)
        self.assertIsNone(asks.release(lambda r: 100, lambda r: True))
        self.assertEqual(asks.release(lambda r: 100, lambda r: False),
                         self.record())

    def test_oldest_first_one_at_a_time(self):
        """D29: never two at once."""
        asks = self.asks()
        asks.deactivated(1)
        a, b = self.record(buffer_id=10), self.record(buffer_id=20)
        asks.place(a, 100, False)
        asks.place(b, 100, False)
        asks.activated(1)
        self.assertEqual(asks.release(lambda r: 100, lambda r: False), a)
        asks.enter(10, reload_ask=True)
        self.assertIsNone(asks.release(lambda r: 100, lambda r: False))
        asks.leave()
        self.assertEqual(asks.release(lambda r: 100, lambda r: False), b)

    def test_a_focus_lost_record_waits_while_a_widget_has_the_focus(self):
        """D41, Call 18: an overlay or a panel's input in front."""
        asks = self.asks()
        asks.activated(90, widget=True)
        self.assertEqual(asks.focus, declined.WIDGET)
        lost = declined.Record(1, 10, 3, "save", True)
        self.assertEqual(asks.place(lost, 100, False), declined.PENDING)
        self.assertIsNone(asks.release(lambda r: 100, lambda r: False))
        asks.activated(1)
        self.assertEqual(asks.release(lambda r: 100, lambda r: False), lost)

    def test_an_explicit_record_is_not_held_by_a_widget(self):
        """D44, Call 18."""
        asks = self.asks()
        asks.activated(90, widget=True)
        self.assertEqual(asks.place(self.record(), 100, False),
                         declined.SHOWN)

    def test_a_deactivation_inside_a_panel_command_is_the_widget(self):
        """D44, Call 19: show_panel output.exec deactivates the find widget,
        and no activation follows."""
        asks = self.asks()
        asks.activated(90, widget=True)
        asks.close_hook(100, "show_panel")
        asks.deactivated(90, widget=True)
        self.assertEqual(asks.focus, declined.WIDGET)
        asks.close_post(100, "show_panel")
        self.assertEqual(asks.panels, set())
        asks.deactivated(90, widget=True)       # a box over the widget
        self.assertIsNone(asks.focus)

    def test_a_real_view_s_activation_ends_a_panel_command(self):
        """A post hook that never came (a rewritten command) does not leave
        every later deactivation read as a widget's."""
        asks = self.asks()
        asks.close_hook(100, "show_overlay")
        asks.activated(1)
        asks.deactivated(1)
        self.assertIsNone(asks.focus)

    def test_the_mirror_s_form(self):
        record = self.record()
        self.assertEqual(declined.record_of_items(
            declined.record_items(record)), record)
        self.assertIsNone(declined.record_of_items(None))
        self.assertIsNone(declined.record_of_items([1, 2]))
        lost = declined.Record(1, 10, 3, "save", True)
        self.assertEqual(declined.record_of_items(
            declined.record_items(lost)), lost)
        # A generation before the record kinds mirrored four: explicit.
        self.assertEqual(declined.record_of_items([1, 10, 3, "save"]),
                         declined.Record(1, 10, 3, "save", False))



class TestAToolsTextOnTheBar(unittest.TestCase):
    """Batch 3 (b), B-1: a tool's text is one line on the bar, PdfPane's
    sentence first; the rest goes to the console."""

    def test_one_short_line_in_parentheses(self):
        self.assertEqual(declined.reason("Syntax Error: bad xref"),
                         " (Syntax Error: bad xref)")
        self.assertEqual(declined.reason(OSError(13, "Permission denied")),
                         " ([Errno 13] Permission denied)")

    def test_a_message_less_exception_is_named_by_its_class(self):
        """Batch 4's fold-in (error_text's rule): never an empty bracket."""
        self.assertEqual(declined.reason(Exception()), " (Exception)")
        self.assertEqual(declined.reason(OSError()), " (OSError)")
        self.assertEqual(declined.reason(""), " -- see the console")

    def test_anything_else_points_at_the_console(self):
        for error in ("warning: trying to repair broken xref\nerror: x",
                      "a\rb", "x" * 101, "", None, "   "):
            self.assertEqual(declined.reason(error), " -- see the console",
                             repr(error))
        self.assertEqual(declined.reason("x" * 100), " (%s)" % ("x" * 100))

    def test_pdfpanes_own_sentence_passes_whole(self):
        """Review S-2: a `said` text (PdfPane's own words, renderer.Said)
        is not capped; the newline rule still holds for it."""
        own = declined.SaidText(
            "cannot use the UNC path \\\\server\\share\\papers\\k.pdf "
            "from WSL: map it to a drive letter, or copy the PDF somewhere "
            "local.")
        self.assertGreater(len(own), 100)
        self.assertEqual(declined.reason(own), " (%s)" % own)
        self.assertEqual(declined.reason(declined.SaidText("a\nb")),
                         " -- see the console")
        self.assertEqual(declined.reason(str(own)), " -- see the console")

        class Said(Exception):
            said = True
        text = declined.said_text(Said(str(own)))
        self.assertTrue(getattr(text, "said", False))
        self.assertEqual(text, str(own))
        self.assertFalse(getattr(declined.said_text(ValueError("x")), "said",
                                 False))

    def test_a_sentence_with_a_brief_shows_its_brief(self):
        """F15's sentences (his "shorter line", 2026-11-24): a `said`
        error with a `brief` shows the brief on the bar -- through said_text
        too, whose str() stays the whole sentence for the console; the
        newline rule holds for the brief. Revert: reason() or said_text
        ignoring `brief` (the bar carries the whole sentence)."""
        class Said(Exception):
            said = True
            brief = None
        whole = ("a.pdf is inside WSL's Debian, and PdfPane runs mutool in "
                 "your default WSL distribution, Ubuntu: " + "w" * 200)
        error = Said(whole)
        error.brief = "a.pdf is inside WSL's Debian -- see the console"
        self.assertEqual(declined.reason(error), " (%s)" % error.brief)
        text = declined.said_text(error)
        self.assertEqual(str(text), whole)
        self.assertEqual(text.brief, error.brief)
        self.assertEqual(declined.reason(text), " (%s)" % error.brief)
        self.assertEqual(declined.failed_line("/a/a.pdf", text),
                         "PdfPane: a.pdf changed on disk and could not be "
                         "read (%s) -- PdfPane: Reload tries again"
                         % error.brief)
        error.brief = "a\nb"
        self.assertEqual(declined.reason(error), " -- see the console")
        self.assertIsNone(declined.said_text(Said(whole)).brief)

    def test_the_failed_reload_line(self):
        self.assertEqual(
            declined.failed_line("/a/k.pdf", "warning: one\nwarning: two"),
            "PdfPane: k.pdf changed on disk and could not be read -- see the "
            "console; PdfPane: Reload tries again")
        self.assertEqual(
            declined.failed_line("/a/k.pdf", "damaged"),
            "PdfPane: k.pdf changed on disk and could not be read (damaged) "
            "-- PdfPane: Reload tries again")

    def test_the_unchanged_file_read_again_line_has_its_remedy(self):
        """Triage 029 (a): the claim branch's line, master's "could not
        read k.pdf again", with failed_line's remedy in both of its forms.
        Revert: again_line without the remedy."""
        self.assertEqual(
            declined.again_line("/a/k.pdf", "warning: one\nwarning: two"),
            "PdfPane: could not read k.pdf again -- see the console; "
            "PdfPane: Reload tries again")
        self.assertEqual(
            declined.again_line("/a/k.pdf", "damaged"),
            "PdfPane: could not read k.pdf again (damaged) -- PdfPane: "
            "Reload tries again")

    def test_a_said_sentence_keeps_the_reload_remedy(self):
        """The tool map retired F15 (H1), and with it X-F15-REMEDY's one
        exception: PdfPane's own sentence on a re-read line -- its bar
        form when it has one, raised or through said_text -- now always
        ends in "Reload tries again", true for every cause left. Revert:
        with_remedy dropping the remedy for a said sentence."""
        import renderer
        error = renderer.Said("mutool refused to add to a.pdf, which it "
                              "had to repair to read")
        error.brief = "mutool refused to add to a.pdf"
        for each in (error, declined.said_text(error)):
            self.assertEqual(declined.again_line("/w/a.pdf", each),
                             "PdfPane: could not read a.pdf again (%s) -- "
                             "PdfPane: Reload tries again" % error.brief)
            self.assertEqual(declined.failed_line("/w/a.pdf", each),
                             "PdfPane: a.pdf changed on disk and could not "
                             "be read (%s) -- PdfPane: Reload tries again"
                             % error.brief)

if __name__ == "__main__":
    unittest.main()

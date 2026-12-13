"""The page a print opens, the range prompt's rules, and the sweep (T1, T3, T21).

printout.py is pure, so all of it is tested here: what print.html holds
for a set of sheets, what state.js says, what the range prompt accepts and
how much disk it promises, the file: URL the browser is given, and which
folders the sweep may delete -- on real files, a symlink and a crashed job
among them.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import warnings
import pathlib

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.join(os.path.dirname(HERE), "core")
sys.path.insert(0, CORE)

import printout as P


A4 = (595.276, 841.89)
A4_LANDSCAPE = (841.89, 595.276)
A5 = (419.528, 595.276)


class TestThePage(unittest.TestCase):
    """T1: sheets, sizes, named pages, the title, the bar, the texts."""

    def setUp(self):
        self.sheets = [(1,) + A4, (17,) + A4_LANDSCAPE, (19,) + A5,
                       (20,) + A4]
        self.page = P.build("verify", self.sheets, "jpg")

    def test_one_sheet_per_chosen_page_with_its_document_number(self):
        found = re.findall(r'<div class="sheet" data-page="(\d+)"', self.page)
        self.assertEqual(found, ["1", "17", "19", "20"])

    def test_each_sheet_is_sized_in_points(self):
        self.assertIn('data-page="17" style="page: s1; width: 841.89pt; '
                      'height: 595.276pt;"', self.page)
        self.assertIn('data-page="19" style="page: s2; width: 419.528pt; '
                      'height: 595.276pt;"', self.page)

    def test_one_named_page_per_distinct_size_with_no_margin(self):
        named = re.findall(r"@page (s\d+) \{ size: ([\d.]+)pt ([\d.]+)pt; "
                           r"margin: 0; \}", self.page)
        self.assertEqual(named, [("s0", "595.276", "841.89"),
                                 ("s1", "841.89", "595.276"),
                                 ("s2", "419.528", "595.276")])
        # The fourth sheet is A4 again: it reuses s0, not a fourth rule.
        self.assertIn('data-page="20" style="page: s0;', self.page)
        self.assertIn("@page { margin: 0; }", self.page)

    def test_every_sheet_after_the_first_starts_a_page(self):
        self.assertIn(".sheet + .sheet { break-before: page; }", self.page)

    def test_the_title_is_the_stem_and_printout_escaped(self):
        page = P.build("a<b>&c", self.sheets, "jpg")
        self.assertIn("<title>a&lt;b&gt;&amp;c (printout)</title>", page)
        self.assertNotIn("a<b>", page)

    def test_the_bar_shows_on_screen_and_never_on_paper(self):
        self.assertIn('<div id="note">Preparing page 0 of 4\u2026</div>',
                      self.page)
        self.assertIn("@media print { #note { display: none; }", self.page)
        self.assertRegex(self.page, r"#note \{ position: sticky; top: 0;")
        self.assertIn("@media screen { body { background: #777; } .sheet "
                      "{ margin: 12px auto; box-shadow:", self.page)

    def test_the_texts_are_the_ones_promised(self):
        self.assertEqual(P.CANCELLED_TEXT,
                         "Printing was cancelled in Sublime Text.")
        self.assertEqual(P.FAILED_TEXT,
                         "PdfPane could not prepare these pages: ")
        self.assertEqual(P.CLEARED_TEXT, "These pages were cleared. Print "
                         "again from Sublime Text.")
        for text in (P.CANCELLED_TEXT, P.FAILED_TEXT, P.CLEARED_TEXT):
            self.assertIn('"%s"' % text, self.page)

    def test_a_failed_sheet_names_its_page(self):
        self.assertIn('data-missing="page 19 could not be drawn"', self.page)

    def test_an_image_is_asked_for_only_once_listed_done(self):
        # The src is set in pdfpanePrint's s.done loop and nowhere else, and
        # no <img> carries one in the markup.
        self.assertNotRegex(self.page, r"<img[^>]*src=")
        script = self.page.split("<script>", 1)[1]
        self.assertEqual(script.count("setAttribute('src'"), 1)
        self.assertIn("s.done.forEach", script)

    def test_print_is_called_only_on_done_with_every_sheet_loaded(self):
        script = self.page.split("<script>", 1)[1]
        self.assertEqual(script.count("window.print()"), 1)
        check = script.split("function check(s)", 1)[1].split("\n}\n", 1)[0]
        self.assertIn("s.state !== 'done'", check)
        self.assertIn("if (!loaded[order[i]]) return;", check)
        self.assertIn("window.print()", check)

    def test_state_js_is_polled_by_script_tag_every_300_ms(self):
        script = self.page.split("<script>", 1)[1]
        self.assertIn("el.src = 'state.js?' + (polls++);", script)
        self.assertIn("setTimeout(poll, 300)", script)
        self.assertIn("el.onerror", script)

    def test_the_image_type_follows_the_backend(self):
        self.assertIn('var EXT = "jpg"', self.page)
        self.assertIn('var EXT = "png"', P.build("x", self.sheets, "png"))

    def test_no_path_in_the_page_carries_the_document_name(self):
        page = P.build("thesis-final", self.sheets, "jpg")
        self.assertEqual(page.count("thesis-final"), 1)       # the title

    def test_page_files_are_named_by_document_page(self):
        self.assertEqual(P.page_file(7, "jpg"), "page-0007.jpg")
        self.assertEqual(P.page_file(12345, "png"), "page-12345.png")
        self.assertIn("while (s.length < 4) s = '0' + s;", self.page)


class TestStateJs(unittest.TestCase):

    def test_it_calls_the_page_with_the_job_s_state(self):
        text = P.state([1, 3], {7: "too many separations"}, 4, "running")
        self.assertTrue(text.startswith("pdfpanePrint({"))
        self.assertTrue(text.rstrip().endswith("});"))
        self.assertIn('"done": [1, 3]', text)
        self.assertIn('"failed": {"7": "too many separations"}', text)
        self.assertIn('"state": "running"', text)

    def test_a_failure_carries_its_reason(self):
        text = P.state([], {}, 4, "failed", "No space left on device")
        self.assertIn('"reason": "No space left on device"', text)


class TestTheRange(unittest.TestCase):
    """T1: what the range prompt accepts."""

    def test_the_forms(self):
        self.assertEqual(P.parse_pages("3", 10), [3])
        self.assertEqual(P.parse_pages("3-5", 10), [3, 4, 5])
        self.assertEqual(P.parse_pages("-5", 10), [1, 2, 3, 4, 5])
        self.assertEqual(P.parse_pages("7-", 10), [7, 8, 9, 10])
        self.assertEqual(P.parse_pages("1,3,7-9", 10), [1, 3, 7, 8, 9])
        self.assertEqual(P.parse_pages("all", 4), [1, 2, 3, 4])
        self.assertEqual(P.parse_pages(" ALL ", 4), [1, 2, 3, 4])

    def test_enter_on_an_emptied_field_is_all(self):
        self.assertEqual(P.parse_pages("", 3), [1, 2, 3])

    def test_spaces_overlaps_and_order_do_not_matter(self):
        self.assertEqual(P.parse_pages(" 9 , 1 - 3 , 2 ", 10), [1, 2, 3, 9])

    def test_what_is_refused(self):
        for bad in ("0", "11", "5-3", "3-11", "x", "1;2", "1,,2", "-",
                    "1-2-3", "3 4", "1.5", "all,3"):
            self.assertIsNone(P.parse_pages(bad, 10), bad)

    def test_the_hint(self):
        # A second ask names the page count: a range outside the document
        # is asked again, never clamped (his decision, 2026-10-16).
        self.assertEqual(P.RANGE_HINT % 338, "PdfPane: pages look like 3, "
                         "5-7 or all, from 1 to 338")

    def test_outside_the_document_is_asked_again_not_clamped(self):
        for bad in ("339", "300-339", "0-3", "0"):
            self.assertIsNone(P.parse_pages(bad, 338), bad)
        self.assertEqual(P.parse_pages("338", 338), [338])


class TestTheEstimate(unittest.TestCase):

    def test_a_typical_document_not_the_worst_page(self):
        # Measured: 0.081 B/px over the 338-page fixture, 219 MB.
        mb = 1024 * 1024
        self.assertEqual(P.estimate_mb(100 * mb, "jpg"), 10)
        self.assertEqual(P.estimate_mb(100 * mb, "png"), 5)
        a4 = 2481 * 3508
        self.assertLess(abs(P.estimate_mb(338 * a4, "jpg") - 219), 100)

    def test_it_rounds_up(self):
        self.assertEqual(P.estimate_mb(1, "jpg"), 1)
        self.assertEqual(P.estimate_mb(0, "png"), 0)


class TestPageUrl(unittest.TestCase):
    """T3: the file: URL survives the names a temp folder really has.

    printing.py hands the browser pathlib's as_uri of print.html, as
    Default's html_print does for its page. These pin what that makes of a
    space, a "#", a "%" and a user folder named Jürgen. Windows' own
    Path.as_uri cannot run here; PureWindowsPath's is the model of it,
    and the dev rig's J1 sees the real one.
    """

    WIN = (r"C:\Users\Jürgen Müller\AppData\Local\Temp"
           r"\pdfpane-print-a#b%c d\print.html")
    POSIX = "/home/jürgen müller/Downloads/pdfpane-print-a#b%c d/print.html"

    def test_posix(self):
        self.assertEqual(
            pathlib.Path(self.POSIX).as_uri(),
            "file:///home/j%C3%BCrgen%20m%C3%BCller/Downloads/"
            "pdfpane-print-a%23b%25c%20d/print.html")

    def test_windows(self):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            self.assertEqual(
                pathlib.PureWindowsPath(self.WIN).as_uri(),
                "file:///C:/Users/J%C3%BCrgen%20M%C3%BCller/AppData/Local/"
                "Temp/pdfpane-print-a%23b%25c%20d/print.html")
            self.assertEqual(pathlib.PureWindowsPath(
                r"\\server\share\Temp\print.html").as_uri(),
                "file://server/share/Temp/print.html")

    def test_printing_hands_the_browser_exactly_that(self):
        with open(os.path.join(CORE, "printing.py"),
                  encoding="utf-8") as f:
            source = f.read()
        self.assertEqual(source.count(".as_uri()"), 1)
        self.assertIn("url = pathlib.Path(self._at(printout.PAGE)).as_uri()",
                      source)


class TestSweepChoice(unittest.TestCase):
    """T1: which entries the sweep may take, decided on lstat alone."""

    class St:
        def __init__(self, mode, attrs=0):
            self.st_mode, self.st_mtime = mode, 0.0
            self.st_file_attributes = attrs

    DIR = 0o040755
    LINK = 0o120777

    def choose(self, name="pdfpane-print-abc", mode=DIR, record=(),
               running=None, attrs=0):
        return P.sweep_choice(name, self.St(mode, attrs),
                              {} if record == () else record, running)

    def test_a_job_folder_of_ours_whatever_its_age(self):
        self.assertTrue(self.choose())

    def test_every_condition_is_needed(self):
        self.assertFalse(self.choose(name="something-else"))
        self.assertFalse(self.choose(mode=self.LINK))
        self.assertFalse(self.choose(mode=0o100644))
        self.assertFalse(self.choose(attrs=0x400))         # a junction
        self.assertFalse(self.choose(record=None))         # no marker
        self.assertFalse(self.choose(running="pdfpane-print-abc"))

    def test_our_names(self):
        for name in ("print.html", "state.js", "state.tmp", "source.pdf",
                     "rewritten.pdf", "pdfpane-print.json", "page-0001.jpg",
                     "page-0001.png", "page-0001.part", "page-0001.pnm", "page-12345.jpg",
                     "chunk-3.pdf", "chunk-3-1.png", "chunk-12-04.png"):
            self.assertTrue(P.is_ours(name), name)
        for name in ("thesis.pdf", "page-1.jpg", "page-0001.jpeg",
                     "notes.txt", "chunk-x.pdf", "print.htm", "state.js.bak"):
            self.assertFalse(P.is_ours(name), name)


class TestSweepOnRealFiles(unittest.TestCase):
    """T21: the sweep on a real folder."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="pdfpane-sweep-")
        self.old = time.time() - 2 * 3600

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def job(self, name, files, marker=True, old=True, where=None):
        folder = os.path.join(where or self.root, name)
        os.makedirs(folder)
        for entry in files + ([P.MARKER] if marker else []):
            with open(os.path.join(folder, entry), "w") as f:
                f.write("x")
        if old:
            os.utime(folder, (self.old, self.old))
        return folder

    def test_a_crashed_job_goes(self):
        folder = self.job("pdfpane-print-crash", [
            "print.html", "state.js", "source.pdf", "page-0001.jpg",
            "page-0002.part", "page-0003.pnm", "chunk-1.pdf"])
        P.sweep_folder(self.root)
        self.assertFalse(os.path.exists(folder))

    def test_no_age_rule_a_new_one_goes_too(self):
        folder = self.job("pdfpane-print-young", ["print.html"], old=False)
        P.sweep_folder(self.root)
        self.assertFalse(os.path.exists(folder))

    ME = "0123456789abcdef"             # this instance, as the markers say

    def done(self, name, created, mtime=None, scratch=None):
        folder = self.job(name, ["print.html", "state.js", "page-0001.jpg"],
                          marker=False)
        with open(os.path.join(folder, P.MARKER), "w") as f:
            f.write(P.marker_text(created, "done", scratch, self.ME))
        if mtime is not None:
            os.utime(folder, (mtime, mtime))
        return folder

    def test_the_newest_done_job_stays_by_its_own_stamp_not_mtime(self):
        older = self.done("pdfpane-print-a", 100, mtime=time.time())
        newer = self.done("pdfpane-print-b", 200, mtime=self.old)
        crashed = self.job("pdfpane-print-c", ["print.html"])  # not done
        P.sweep_folder(self.root, keep_latest=True, instance=self.ME)
        self.assertFalse(os.path.exists(older))
        self.assertTrue(os.path.isfile(os.path.join(newer, "page-0001.jpg")))
        self.assertFalse(os.path.exists(crashed))

    def test_at_a_start_every_finished_one_goes(self):
        a = self.done("pdfpane-print-a", 100)
        b = self.done("pdfpane-print-b", 200)
        P.sweep_folder(self.root, keep_latest=False)
        self.assertFalse(os.path.exists(a) or os.path.exists(b))

    def test_the_running_job_stays_even_with_nothing_kept(self):
        folder = self.job("pdfpane-print-run", ["print.html"])
        P.sweep_folder(self.root, running="pdfpane-print-run",
                       keep_latest=False)
        self.assertTrue(os.path.isdir(folder))

    def wsl_side(self, name, files=("page-0001.pnm",)):
        """A WSL-side folder, as the job names it: tmp's child."""
        folder = os.path.join(self.root, "wsl", "tmp", name)
        os.makedirs(folder)
        for entry in files:
            with open(os.path.join(folder, entry), "w") as f:
                f.write("x")
        return folder

    def test_its_wsl_side_folder_goes_with_it(self):
        scratch = self.wsl_side("pdfpane-print-w")
        job = self.done("pdfpane-print-w", 1, scratch=scratch)
        P.sweep_folder(self.root, keep_latest=False)
        self.assertFalse(os.path.exists(scratch) or os.path.exists(job))

    def test_with_the_whole_copy_in_it_too(self):
        """C-L8: the chain's copy written whole there goes as well."""
        scratch = self.wsl_side("pdfpane-print-w", (
            "page-0001.pnm", P.SOURCE, P.REWRITTEN))
        job = self.done("pdfpane-print-w", 1, scratch=scratch)
        P.sweep_folder(self.root, keep_latest=False)
        self.assertFalse(os.path.exists(scratch) or os.path.exists(job))

    def test_a_wsl_side_folder_holding_anything_else_keeps_both(self):
        scratch = self.wsl_side("pdfpane-print-w", ("page-0001.pnm",
                                                    "notes.txt"))
        job = self.done("pdfpane-print-w", 1, scratch=scratch)
        lines = P.sweep_folder(self.root, keep_latest=False)
        self.assertTrue(os.path.isfile(os.path.join(scratch, "notes.txt")))
        self.assertTrue(os.path.isfile(os.path.join(job, P.MARKER)))
        self.assertEqual(len(lines), 1)

    def test_a_marker_naming_some_other_folder_is_not_obeyed(self):
        elsewhere = os.path.join(self.root, "precious")
        os.makedirs(elsewhere)
        with open(os.path.join(elsewhere, "page-0001.pnm"), "w") as f:
            f.write("keep")
        job = self.done("pdfpane-print-w", 1, scratch=elsewhere)
        P.sweep_folder(self.root, keep_latest=False)
        self.assertTrue(os.path.isfile(os.path.join(elsewhere,
                                                    "page-0001.pnm")))
        self.assertTrue(os.path.isfile(os.path.join(job, P.MARKER)))

    def test_a_wsl_side_link_is_not_entered(self):
        target = os.path.join(self.root, "target")
        os.makedirs(target)
        with open(os.path.join(target, "page-0001.pnm"), "w") as f:
            f.write("keep")
        tmp = os.path.join(self.root, "wsl", "tmp")
        os.makedirs(tmp)
        link = os.path.join(tmp, "pdfpane-print-w")
        os.symlink(target, link)
        job = self.done("pdfpane-print-w", 1, scratch=link)
        P.sweep_folder(self.root, keep_latest=False)
        self.assertTrue(os.path.isfile(os.path.join(target, "page-0001.pnm")))
        self.assertTrue(os.path.isfile(os.path.join(job, P.MARKER)))

    def test_the_running_job_stays(self):
        folder = self.job("pdfpane-print-run", ["print.html"])
        P.sweep_folder(self.root, running="pdfpane-print-run")
        self.assertTrue(os.path.isdir(folder))

    def test_one_without_our_marker_stays(self):
        folder = self.job("pdfpane-print-nomark", ["print.html"],
                          marker=False)
        P.sweep_folder(self.root)
        self.assertTrue(os.path.isfile(os.path.join(folder, "print.html")))

    def test_a_folder_holding_a_foreign_file_keeps_everything(self):
        folder = self.job("pdfpane-print-mixed", ["print.html",
                                                  "my-notes.txt"])
        lines = P.sweep_folder(self.root)
        for entry in ("print.html", "my-notes.txt", P.MARKER):
            self.assertTrue(os.path.isfile(os.path.join(folder, entry)),
                            entry)
        self.assertEqual(len(lines), 1)
        self.assertIn("my-notes.txt", lines[0])

    def test_a_symlink_named_like_a_job_is_not_entered(self):
        elsewhere = tempfile.mkdtemp(prefix="pdfpane-elsewhere-")
        try:
            target = self.job("target", ["print.html", "page-0001.jpg"],
                              where=elsewhere)
            link = os.path.join(self.root, "pdfpane-print-x")
            os.symlink(target, link)
            os.utime(link, (self.old, self.old), follow_symlinks=False)
            P.sweep_folder(self.root)
            for entry in ("print.html", "page-0001.jpg", P.MARKER):
                self.assertTrue(os.path.isfile(os.path.join(target, entry)),
                                entry)
            self.assertTrue(os.path.islink(link))
        finally:
            shutil.rmtree(elsewhere, ignore_errors=True)

    def test_a_symlinked_file_inside_is_foreign(self):
        elsewhere = tempfile.mkdtemp(prefix="pdfpane-elsewhere-")
        try:
            precious = os.path.join(elsewhere, "precious")
            with open(precious, "w") as f:
                f.write("keep")
            folder = self.job("pdfpane-print-trap", ["print.html"])
            os.symlink(precious, os.path.join(folder, "page-0001.jpg"))
            os.utime(folder, (self.old, self.old))
            P.sweep_folder(self.root)
            self.assertTrue(os.path.isfile(precious))
            self.assertTrue(os.path.isdir(folder))
        finally:
            shutil.rmtree(elsewhere, ignore_errors=True)

    def test_a_file_that_will_not_go_keeps_the_marker(self):
        # Windows: a file still open cannot be deleted. The marker stays,
        # so the folder is still ours for the next sweep, which takes it.
        folder = self.job("pdfpane-print-held", ["print.html",
                                                 "page-0001.jpg"])
        real = os.unlink

        def held(path, *a, **k):
            if os.path.basename(path) == "page-0001.jpg":
                raise PermissionError(13, "in use", path)
            return real(path, *a, **k)

        os.unlink = held
        try:
            P.sweep_folder(self.root)
        finally:
            os.unlink = real
        self.assertEqual(sorted(os.listdir(folder)),
                         ["page-0001.jpg", P.MARKER])
        os.utime(folder, (self.old, self.old))
        P.sweep_folder(self.root)
        self.assertFalse(os.path.exists(folder))

    def test_the_marker_goes_last(self):
        folder = self.job("pdfpane-print-order", ["print.html",
                                                  "page-0001.jpg"])
        removed = []
        real = os.unlink

        def unlink(path, *a, **k):
            removed.append(os.path.basename(path))
            return real(path, *a, **k)

        os.unlink = unlink
        try:
            P.sweep_folder(self.root)
        finally:
            os.unlink = real
        self.assertEqual(removed[-1], P.MARKER)
        self.assertFalse(os.path.exists(folder))

    def test_everything_else_in_the_folder_is_left_alone(self):
        with open(os.path.join(self.root, "pdfpane-print-file"), "w") as f:
            f.write("x")
        os.makedirs(os.path.join(self.root, "unrelated"))
        P.sweep_folder(self.root)
        self.assertTrue(os.path.isfile(os.path.join(self.root,
                                                    "pdfpane-print-file")))
        self.assertTrue(os.path.isdir(os.path.join(self.root, "unrelated")))

    def test_a_missing_folder_is_no_error(self):
        self.assertEqual(P.sweep_folder(os.path.join(self.root, "nope")), [])


class TestWhoseFolderItIs(unittest.TestCase):
    """G1: ownership by OS locks. An instance lock per Sublime, a job lock
    per running print; tools/harness/print_instances_probe.py does the same
    with two real processes and a SIGKILL."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="pdfpane-owners-")
        self.held = []

    def tearDown(self):
        for f in self.held:
            f.close()
        shutil.rmtree(self.root, ignore_errors=True)

    def instance(self):
        instance, f = P.hold_instance(self.root)
        self.held.append(f)
        return instance

    def job(self, name, instance, state="done", created=1, running=False):
        folder = os.path.join(self.root, name)
        os.makedirs(folder)
        if running:
            self.held.append(P.hold_lock(os.path.join(folder, P.JOB_LOCK)))
        with open(os.path.join(folder, "print.html"), "w") as f:
            f.write("x")
        with open(os.path.join(folder, P.MARKER), "w") as f:
            f.write(P.marker_text(created, state, None, instance))
        return folder

    def test_a_lock_is_exclusive_until_let_go(self):
        path = os.path.join(self.root, "x.lock")
        first = P.hold_lock(path)
        self.assertTrue(P.lock_held(path))
        with self.assertRaises(OSError):
            P.hold_lock(path)           # this process, another open
        first.close()
        self.assertFalse(P.lock_held(path))
        self.assertFalse(P.lock_held(os.path.join(self.root, "none.lock")))

    def test_an_instance_holds_its_own_lock_file(self):
        instance = self.instance()
        self.assertRegex(instance, r"^[0-9a-f]{16}$")
        self.assertTrue(P.lock_held(P.instance_lock_path(self.root,
                                                         instance)))

    def test_another_live_instance_s_folders_are_never_taken(self):
        me, other = self.instance(), self.instance()
        done = self.job("pdfpane-print-o1", other, created=1)
        newer = self.job("pdfpane-print-o2", other, created=2)
        running = self.job("pdfpane-print-o3", other, state="running",
                           running=True)
        P.sweep_folder(self.root, instance=me, keep_latest=False)
        for folder in (done, newer, running):
            self.assertTrue(os.path.isdir(folder), folder)

    def test_a_dead_instance_s_folders_all_go_and_its_lock_file(self):
        me = self.instance()
        dead, f = P.hold_instance(self.root)
        f.close()                       # as the OS does when it dies
        a = self.job("pdfpane-print-d1", dead, created=1)
        b = self.job("pdfpane-print-d2", dead, created=2)
        P.sweep_folder(self.root, instance=me, keep_latest=True)
        self.assertFalse(os.path.exists(a) or os.path.exists(b))
        self.assertFalse(os.path.exists(P.instance_lock_path(self.root,
                                                             dead)))
        self.assertTrue(os.path.exists(P.instance_lock_path(self.root, me)))

    def copy_holder(self, held):
        """A child holding a copy of `held`'s open file, as a tool's child
        does between its fork and its exec -- the window made long. Killed
        at the test's end."""
        child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            pass_fds=[held.fileno()])

        def kill():
            child.kill()
            child.wait()
        self.addCleanup(kill)
        return child

    @unittest.skipIf(os.name == "nt", "no fork: Windows handles are not "
                     "inherited")
    def test_the_owner_s_let_go_leaves_no_file_with_a_fork_in_flight(self):
        """rm-print-disable's flake (2026-12-13): a tool started in any
        thread while the instance lets go holds a copy of its lock until
        the child execs; a let-go then take again was refused, and the
        file stayed. The owner unlinks while it holds. Revert: POSIX lets
        go first, as Windows does -> the file stays."""
        instance, f = P.hold_instance(self.root)
        child = self.copy_holder(f)
        self.assertTrue(P.let_go_own_lock(f))
        self.assertTrue(f.closed)
        self.assertIsNone(child.poll())         # the copy is still held
        self.assertEqual(os.listdir(self.root), [])
        self.assertFalse(P._instance_alive(self.root, instance))

    def test_the_owner_s_let_go_posix_unlinks_held_windows_lets_go_first(self):
        """POSIX: unlinked while held, remove_dead_lock never runs. Windows
        (faked: `nt`): closed first, then remove_dead_lock with the file
        still in place -- an open file cannot be deleted there."""
        real = P.remove_dead_lock
        for nt in (False, True):
            instance, f = P.hold_instance(self.root)
            path = P.instance_lock_path(self.root, instance)
            seen = []

            def spy(path, nt=None):
                seen.append((path, nt, f.closed, os.path.exists(path)))
                return real(path)               # this platform's own
            P.remove_dead_lock = spy
            try:
                self.assertTrue(P.let_go_own_lock(f, nt=nt), nt)
            finally:
                P.remove_dead_lock = real
            self.assertTrue(f.closed, nt)
            self.assertEqual(seen, [(path, True, True, True)] if nt else [])
            self.assertEqual(os.listdir(self.root), [], nt)

    def test_the_owner_s_let_go_never_unlinks_a_file_it_does_not_hold(self):
        """A file at the lock's path that is not the held one -- someone
        else's, held -- stays; the owner's lock is closed all the same.
        Revert: no _is_at check -> their file unlinked."""
        instance, f = P.hold_instance(self.root)
        path = P.instance_lock_path(self.root, instance)
        os.unlink(path)
        theirs = P.hold_lock(path)
        self.held.append(theirs)
        self.assertFalse(P.let_go_own_lock(f))
        self.assertTrue(f.closed)
        self.assertTrue(P._is_at(path, theirs))
        self.assertTrue(P.lock_held(path))

    def test_a_marker_naming_no_instance_is_a_dead_one_s(self):
        me = self.instance()
        folder = self.job("pdfpane-print-n", None)
        P.sweep_folder(self.root, instance=me)
        self.assertFalse(os.path.exists(folder))

    def test_owning_no_lock_it_has_no_folders_of_its_own(self):
        # A load sweeps before any print took the instance lock: a marker
        # naming no instance is then a dead one's, never "ours".
        folder = self.job("pdfpane-print-x", None)
        P.sweep_folder(self.root, instance=None, keep_latest=True)
        self.assertFalse(os.path.exists(folder))

    def test_its_own_keep_the_newest_done(self):
        me = self.instance()
        old = self.job("pdfpane-print-m1", me, created=1)
        new = self.job("pdfpane-print-m2", me, created=2)
        P.sweep_folder(self.root, instance=me, keep_latest=True)
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.isdir(new))

    def test_a_held_job_lock_keeps_a_folder_whoever_it_says_it_is(self):
        me = self.instance()
        dead, f = P.hold_instance(self.root)
        f.close()
        running = self.job("pdfpane-print-r", dead, state="running",
                           running=True)
        own = self.job("pdfpane-print-r2", me, state="running", running=True)
        P.sweep_folder(self.root, instance=me, keep_latest=False)
        self.assertTrue(os.path.isdir(running) and os.path.isdir(own))

    def test_overall_is_one_line(self):
        # PER_INSTANCE = False: one newest finished print for every
        # instance together, other live instances' older ones taken.
        me, other = self.instance(), self.instance()
        theirs = self.job("pdfpane-print-t", other, created=1)
        newest = self.job("pdfpane-print-n", me, created=2)
        try:
            P.PER_INSTANCE = False
            P.sweep_folder(self.root, instance=me, keep_latest=True)
        finally:
            P.PER_INSTANCE = True
        self.assertFalse(os.path.exists(theirs))
        self.assertTrue(os.path.isdir(newest))

    def test_the_windows_branch_calls_msvcrt_on_the_first_byte(self):
        # What can run here of the Windows branch: that it is msvcrt's
        # non-blocking lock on byte 0, and that a refusal closes the file.
        # What only Windows shows -- a second handle refused, the lock gone
        # with the process, a held file that cannot be deleted -- is for
        # the dev rig.
        calls = []
        fake = type(sys)("msvcrt")
        fake.LK_NBLCK = 2

        def locking(fd, mode, nbytes):
            calls.append((os.lseek(fd, 0, os.SEEK_CUR), mode, nbytes))
            if len(calls) > 1:
                raise PermissionError(13, "locked")

        fake.locking = locking
        real = sys.modules.get("msvcrt")
        sys.modules["msvcrt"] = fake
        try:
            path = os.path.join(self.root, "w.lock")
            f = P.hold_lock(path, nt=True)
            with self.assertRaises(OSError):
                P.hold_lock(path, nt=True)
            f.close()
        finally:
            if real is None:
                del sys.modules["msvcrt"]
            else:
                sys.modules["msvcrt"] = real
        self.assertEqual(calls, [(0, 2, 1), (0, 2, 1)])


if __name__ == "__main__":
    unittest.main()

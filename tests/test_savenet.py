"""Tests for savenet.py -- the save net's rules that need no editor.

Rows 34, 38 and 57 of the save net's design (docs/PLAN.md, "The save net,
stage 1"): who a file is, why it cannot be written, where a refused save
is pointed and how it is held (v3.14, IX, with a fake _winapi), and the
status line's words. The rest of the net needs the
editor's hooks and is driven by tools/harness/savenet_probe.py.
"""

import os
import shutil
import stat
import sys
import tempfile
import unittest
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import savenet


def fake_stat(dev=1, ino=7, size=100, mtime_ns=5):
    return SimpleNamespace(st_dev=dev, st_ino=ino, st_size=size,
                           st_mtime_ns=mtime_ns)


def raising(winerror):
    """An opener that fails the way Windows does, with this winerror."""
    def opener(path, mode):
        error = OSError(13, "refused")
        error.winerror = winerror
        raise error
    return opener


class TestSameFile(unittest.TestCase):

    def test_equal(self):
        recorded = savenet.identity(fake_stat())
        self.assertTrue(savenet.same_file(recorded, fake_stat()))

    def test_another_inode_is_another_file(self):
        recorded = savenet.identity(fake_stat())
        self.assertFalse(savenet.same_file(recorded, fake_stat(ino=8)))

    def test_another_device_is_another_file(self):
        recorded = savenet.identity(fake_stat())
        self.assertFalse(savenet.same_file(recorded, fake_stat(dev=2)))

    def test_with_no_inode_size_and_mtime_decide(self):
        recorded = savenet.identity(fake_stat(ino=0))
        self.assertTrue(savenet.same_file(recorded, fake_stat(ino=0, dev=9)))
        self.assertTrue(savenet.same_file(savenet.identity(fake_stat()),
                                          fake_stat(ino=0)))

    def test_an_equal_size_with_another_mtime_is_another_file(self):
        recorded = savenet.identity(fake_stat(ino=0))
        self.assertFalse(savenet.same_file(recorded,
                                           fake_stat(ino=0, mtime_ns=6)))
        self.assertFalse(savenet.same_file(savenet.identity(fake_stat()),
                                           fake_stat(mtime_ns=6)))

    def test_nothing_recorded_matches_nothing(self):
        self.assertFalse(savenet.same_file(None, fake_stat()))

    def test_a_real_rename_keeps_the_identity(self):
        folder = tempfile.mkdtemp(prefix="savenet test ")
        try:
            old = os.path.join(folder, "thesis.pdf")
            new = os.path.join(folder, "thesis final.pdf")
            with open(old, "wb") as fh:
                fh.write(b"%PDF-1.4\n%%EOF\n")
            recorded = savenet.identity(os.stat(old))
            os.rename(old, new)
            self.assertTrue(savenet.same_file(recorded, os.stat(new)))
        finally:
            shutil.rmtree(folder)


class TestWhyUnwritable(unittest.TestCase):

    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="savenet test ")
        self.path = os.path.join(self.folder, "a document.pdf")
        with open(self.path, "wb") as fh:
            fh.write(b"%PDF-1.4\n%%EOF\n")

    def tearDown(self):
        os.chmod(self.path, 0o644)
        shutil.rmtree(self.folder)

    def test_writable(self):
        self.assertIsNone(savenet.why_unwritable(self.path))

    def test_missing_comes_before_anything_else(self):
        """A deleted document is not "read-only" (attack-stage1 M3)."""
        gone = os.path.join(self.folder, "gone.pdf")
        self.assertEqual(savenet.why_unwritable(
            gone, access=lambda p, m: False, opener=raising(32)), "missing")

    def test_read_only(self):
        os.chmod(self.path, stat.S_IRUSR | stat.S_IRGRP)
        if os.access(self.path, os.W_OK):
            self.skipTest("running as a user the permission bit does not stop")
        self.assertEqual(savenet.why_unwritable(self.path), "read-only")

    def test_read_only_by_the_access_test(self):
        self.assertEqual(savenet.why_unwritable(
            self.path, access=lambda p, m: False), "read-only")

    def test_held_by_another_program(self):
        self.assertEqual(savenet.why_unwritable(
            self.path, opener=raising(32)), "held")

    def test_locked_by_another_program(self):
        self.assertEqual(savenet.why_unwritable(
            self.path, opener=raising(33)), "held")

    def test_access_denied(self):
        self.assertEqual(savenet.why_unwritable(
            self.path, opener=raising(5)), "denied")

    def test_another_error_is_no_reason(self):
        self.assertIsNone(savenet.why_unwritable(
            self.path, opener=raising(None)))

    def test_it_writes_nothing(self):
        before = os.stat(self.path)
        with open(self.path, "rb") as fh:
            content = fh.read()
        savenet.why_unwritable(self.path)
        after = os.stat(self.path)
        with open(self.path, "rb") as fh:
            self.assertEqual(fh.read(), content)
        self.assertEqual(after.st_mtime_ns, before.st_mtime_ns)
        self.assertEqual(after.st_size, before.st_size)


class FakeCreateFile:
    """_winapi.CreateFile and CloseHandle, as IX calls them: every call
    recorded, the DELETE open answered as asked."""

    def __init__(self, check_error=None, hold_error=None):
        self.calls, self.closed = [], []
        self.check_error, self.hold_error = check_error, hold_error

    def create(self, path, access, share, security, disposition, flags,
               template):
        self.calls.append((path, access, share, disposition))
        error = self.check_error if access == savenet.DELETE \
            else self.hold_error
        if error is not None:
            raise error
        return 100 + len(self.calls)

    def close(self, handle):
        self.closed.append(handle)


def windows_error(winerror):
    error = OSError(13, "refused")
    error.winerror = winerror
    return error


class TestHold(unittest.TestCase):
    """IX (v3.14): the hold a refusal fails at, and its check."""

    def test_the_hold_reads_and_shares_reading_only(self):
        fake = FakeCreateFile()
        self.assertEqual(savenet.hold("c.pdf", create=fake.create), 101)
        self.assertEqual(fake.calls, [("c.pdf", savenet.GENERIC_READ,
                                       savenet.FILE_SHARE_READ,
                                       savenet.OPEN_EXISTING)])

    def test_a_hold_that_cannot_be_taken_is_none(self):
        fake = FakeCreateFile(hold_error=windows_error(32))
        self.assertIsNone(savenet.hold("c.pdf", create=fake.create))

    def test_the_check_is_a_delete_open_sharing_everything(self):
        fake = FakeCreateFile(check_error=windows_error(32))
        self.assertTrue(savenet.holds("c.pdf", create=fake.create,
                                      close=fake.close))
        self.assertEqual(fake.calls, [("c.pdf", savenet.DELETE,
                                       savenet.FILE_SHARE_ALL,
                                       savenet.OPEN_EXISTING)])
        self.assertEqual(fake.closed, [])

    def test_a_check_that_opens_does_not_check_and_closes_its_handle(self):
        """P16's refute row: a filesystem that ignores share modes."""
        fake = FakeCreateFile()
        self.assertFalse(savenet.holds("c.pdf", create=fake.create,
                                       close=fake.close))
        self.assertEqual(fake.closed, [101])

    def test_only_a_sharing_violation_checks(self):
        for code in (5, 33, None):
            fake = FakeCreateFile(check_error=windows_error(code))
            self.assertFalse(savenet.holds("c.pdf", create=fake.create,
                                           close=fake.close), code)

    def test_release_closes_and_none_is_no_hold(self):
        fake = FakeCreateFile()
        savenet.release(7, close=fake.close)
        savenet.release(None, close=fake.close)
        self.assertEqual(fake.closed, [7])

    @unittest.skipIf(os.name == "nt", "the platform answer off Windows")
    def test_no_hold_and_no_check_off_windows(self):
        """No share modes: every refusal takes the T-child (D-9)."""
        path = os.path.join(tempfile.mkdtemp(), "c.pdf")
        with open(path, "wb") as fh:
            fh.write(b"%PDF-1.4\n")
        self.assertIsNone(savenet.hold(path))
        self.assertFalse(savenet.holds(path))
        self.assertNotIn("_winapi", sys.modules)
        shutil.rmtree(os.path.dirname(path))


class TestRefusalPath(unittest.TestCase):

    def test_two_levels_under_the_package(self):
        package = os.path.join("C:", "Installed Packages",
                               "PdfPane.sublime-package")
        self.assertEqual(savenet.refusal_path(package), os.path.join(
            package, "pdfpane-not-saved", "not-saved"))

    def test_the_leaf_is_fixed(self):
        self.assertEqual(os.path.basename(savenet.refusal_path("x")),
                         "not-saved")


class TestStatusLine(unittest.TestCase):
    """The lines of the save net's v3.7.1 table (its 14.4), word for word:
    1 and 2 marks, the kept tab and a clone of it, with a loaded Viewer and
    without one (row 57; row 38 for the verb's agreement)."""

    # With a loaded Viewer: here and opened.
    TABLE = {
        "not open": "PdfPane: thesis.pdf is not open in this tab -- your 2 "
                    "marks are kept in it; PdfPane: Reload tries again",
        "loading": "PdfPane: thesis.pdf has not finished loading -- your 2 "
                   "marks are kept; save again in a moment",
        "read-only": "PdfPane: your 2 marks are not in thesis.pdf yet -- the "
                     "last save attempt found it read-only; clear that, then "
                     "save again",
        "held": "PdfPane: your 2 marks are not in thesis.pdf yet -- the last "
                "save attempt found it open in another program; close it "
                "there, then save again",
        "denied": "PdfPane: your 2 marks are not in thesis.pdf yet -- the "
                  "last save attempt found it locked by Windows (access "
                  "denied); save again when it can be written",
        "other": "PdfPane: your 2 marks are not in thesis.pdf yet -- the last "
                 "save attempt found it unwritable (see the console); save "
                 "again when it can be written",
        "missing": "PdfPane: your 2 marks are not in thesis.pdf yet -- the "
                   "last save attempt found it deleted or moved; save again "
                   "when it is back",
        "noroom": "PdfPane: the last save attempt found no room in the temp "
                  "folder -- nothing was written",
        "writable now": "PdfPane: thesis.pdf is writable now -- save again "
                        "to write your marks",
    }

    # With no loaded Viewer, on the kept tab: the remedy goes through
    # Reload, and each cause keeps its own step (E-8).
    NO_VIEWER = {
        "read-only": "PdfPane: your 2 marks are not in thesis.pdf yet -- the "
                     "last save attempt found it read-only; clear that, then "
                     "PdfPane: Reload and save again",
        "held": "PdfPane: your 2 marks are not in thesis.pdf yet -- the last "
                "save attempt found it open in another program; close it "
                "there, then PdfPane: Reload and save again",
        "denied": "PdfPane: your 2 marks are not in thesis.pdf yet -- the "
                  "last save attempt found it locked by Windows (access "
                  "denied); PdfPane: Reload, then save again when it can be "
                  "written",
        "other": "PdfPane: your 2 marks are not in thesis.pdf yet -- the last "
                 "save attempt found it unwritable (see the console); "
                 "PdfPane: Reload, then save again when it can be written",
        "missing": "PdfPane: your 2 marks are not in thesis.pdf yet -- the "
                   "last save attempt found it deleted or moved; PdfPane: "
                   "Reload when it is back, then save again",
    }

    def test_every_line_of_the_table(self):
        for reason, line in self.TABLE.items():
            self.assertEqual(savenet.status_line(reason, 2, "thesis.pdf"),
                             line, reason)

    def test_one_mark_is_kept(self):
        """Row 38: the verb agrees with the count, in every line that
        counts."""
        for reason in savenet.REASONS:
            if reason == "writable now":
                continue        # no count: the design's words (14.23.17.1)
            for opened in (True, False):
                one = savenet.status_line(reason, 1, "thesis.pdf",
                                          opened=opened)
                self.assertNotIn("marks", one, reason)
                self.assertNotIn("1 mark are", one, reason)
                if reason != "noroom":
                    self.assertIn("your 1 mark is ", one, reason)
                    self.assertIn("your 2 marks are ", savenet.status_line(
                        reason, 2, "thesis.pdf", opened=opened), reason)
        self.assertEqual(
            savenet.status_line("not open", 1, "thesis.pdf"),
            "PdfPane: thesis.pdf is not open in this tab -- your 1 mark is "
            "kept in it; PdfPane: Reload tries again")
        self.assertEqual(
            savenet.status_line("loading", 1, "thesis.pdf"),
            "PdfPane: thesis.pdf has not finished loading -- your 1 mark is "
            "kept; save again in a moment")
        self.assertEqual(
            savenet.status_line("held", 1, "thesis.pdf"),
            "PdfPane: your 1 mark is not in thesis.pdf yet -- the last save "
            "attempt found it open in another program; close it there, then "
            "save again")

    def test_the_out_of_scope_line(self):
        """A save that went on (outside a close) says what its attempt found,
        in the past tense, and claims nothing about the tab's dirtiness: no
        "may close without asking", no "still unsaved" (F6, K0)."""
        for reason in ("held", "read-only", "denied", "other", "missing"):
            for n in (1, 2):
                for here in (True, False):
                    for opened in (True, False):
                        line = savenet.status_line(reason, n, "thesis.pdf",
                                                   here, opened)
                        self.assertIn("-- the last save attempt found it ",
                                      line)
                        self.assertNotIn("close without asking", line)
                        self.assertNotIn("still unsaved", line)

    def test_and_on_a_clone_of_the_kept_tab(self):
        """The kept tab reads "this tab"; an unkeyed clone of it reads "its
        other tab", and every "PdfPane: Reload" there reads "in its other
        tab" -- "in that tab" for the "not open" line."""
        self.assertEqual(
            savenet.status_line("not open", 2, "thesis.pdf", here=False),
            "PdfPane: thesis.pdf is not open in its other tab -- your 2 marks "
            "are kept there; PdfPane: Reload in that tab tries again")
        self.assertEqual(
            savenet.status_line("not open", 1, "thesis.pdf", here=False),
            "PdfPane: thesis.pdf is not open in its other tab -- your 1 mark "
            "is kept there; PdfPane: Reload in that tab tries again")
        for reason, line in self.NO_VIEWER.items():
            on_clone = line.replace("PdfPane: Reload",
                                    "PdfPane: Reload in its other tab")
            self.assertEqual(savenet.status_line(
                reason, 2, "thesis.pdf", here=False, opened=False),
                on_clone, reason)
        for reason, line in self.TABLE.items():
            if reason != "not open":
                self.assertEqual(savenet.status_line(
                    reason, 2, "thesis.pdf", here=False), line, reason)

    def test_with_no_viewer_each_cause_keeps_its_own_step(self):
        """E-8 and the v3.7 attack's minor 5: a tab with no loaded Viewer
        needs PdfPane: Reload before a save can write, and the cause's own
        step stays in front of it."""
        for reason, line in self.NO_VIEWER.items():
            self.assertEqual(savenet.status_line(
                reason, 2, "thesis.pdf", opened=False), line, reason)
        for reason in ("not open", "loading", "noroom", "writable now"):
            self.assertEqual(savenet.status_line(
                reason, 2, "thesis.pdf", opened=False),
                self.TABLE[reason], reason)

    def test_an_unknown_reason_reads_as_other(self):
        self.assertEqual(savenet.status_line("unsaved", 2, "thesis.pdf"),
                         self.TABLE["other"])

    def test_every_reason_has_its_own_line(self):
        for here in (True, False):
            for opened in (True, False):
                lines = [savenet.status_line(r, 2, "x.pdf", here, opened)
                         for r in savenet.REASONS]
                self.assertEqual(len(set(lines)), len(savenet.REASONS))
                for line in lines:
                    self.assertTrue(line.startswith("PdfPane: "), line)

    def test_the_table_is_every_reason(self):
        self.assertEqual(sorted(self.TABLE), sorted(savenet.REASONS))
        self.assertEqual(sorted(savenet.FOUND), sorted(savenet.REMEDIES))


if __name__ == "__main__":
    unittest.main()

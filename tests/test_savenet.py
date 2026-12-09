"""Tests for savenet.py -- the save net's rules that need no editor.

Rows 34, 38 and 57 of the save net's design (docs/PLAN.md, "The save net,
stage 1"): who a file is, why it cannot be written, where a refused save
is pointed and how it is held (v3.14, IX, with a fake _winapi), and the
status line's words. The rest of the net needs the
editor's hooks and is driven by tools/harness/savenet_probe.py.
"""

import json
import os
import shutil
import stat
import sys
import tempfile
import unittest
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "core"))

import savenet


def fake_stat(dev=1, ino=7, size=100, mtime_ns=5):
    return SimpleNamespace(st_dev=dev, st_ino=ino, st_size=size,
                           st_mtime_ns=mtime_ns)


def raising(winerror):
    """_winapi.CreateFile failing the way Windows does, with this winerror
    (batch 3 D-1: why_unwritable's Windows path asks it, as holds does)."""
    def create(*args):
        error = OSError(13, "refused")
        error.winerror = winerror
        raise error
    return create


class TestOwnSaves(unittest.TestCase):
    """find-all rule 0.7: the own-saves record's rules (B3, B5). One record
    per document, the bound counting documents; a record matches the file
    only by the identity after our save, st_dev masked on Windows."""

    def test_the_bound_counts_documents(self):
        """B3 (a): document a saved once, then document b saved 1000 times:
        2 records, and a still matches [the attack's dedupe_probe]."""
        a = fake_stat(ino=10, size=100, mtime_ns=1000)
        records = savenet.own_save_upsert(
            [], savenet.own_save_record("/p/a.pdf", a, 1), 250, False)
        for n in range(1000):
            b = fake_stat(ino=20, size=200 + n, mtime_ns=2000 + n)
            records = savenet.own_save_upsert(
                records, savenet.own_save_record("/p/b.pdf", b, 2), 250,
                False)
        self.assertEqual(len(records), 2)
        self.assertEqual(savenet.own_save_build(records, a, False), 1)
        self.assertEqual(savenet.own_save_build(records, b, False), 2)

    def test_the_bound_drops_the_oldest_document(self):
        """B3 (b): 251 documents saved once each: 250, the oldest out."""
        records = []
        for n in range(251):
            st = fake_stat(ino=100 + n, mtime_ns=10 + n)
            records = savenet.own_save_upsert(
                records, savenet.own_save_record("/p/%d.pdf" % n, st, n),
                250, False)
        self.assertEqual(len(records), 250)
        self.assertEqual(records[0]["path"], "/p/1.pdf")
        self.assertEqual(records[-1]["path"], "/p/250.pdf")

    def test_a_second_spelling_of_one_file_replaces_its_record(self):
        """B3 (c): the same non-zero (dev, ino) under another path is the
        same document; with a zero dev or ino it is not."""
        first = fake_stat(dev=3, ino=40, mtime_ns=1)
        again = fake_stat(dev=3, ino=40, mtime_ns=2)
        records = savenet.own_save_upsert(
            [], savenet.own_save_record("/p/Thesis.pdf", first, 1), 250,
            False)
        records = savenet.own_save_upsert(
            records, savenet.own_save_record("/p/thesis.pdf", again, 2), 250,
            False)
        self.assertEqual([r["path"] for r in records], ["/p/thesis.pdf"])
        share = fake_stat(dev=3, ino=0, mtime_ns=3)
        records = savenet.own_save_upsert(
            records, savenet.own_save_record("/q/x.pdf", share, 3), 250,
            False)
        records = savenet.own_save_upsert(
            records, savenet.own_save_record("/q/y.pdf", share, 4), 250,
            False)
        self.assertEqual(len(records), 3, "st_ino 0 never joins two paths")

    def test_on_9p_the_path_is_what_makes_one_document(self):
        """Review 7's r7-13: st_dev 0 on 9p (his \\wsl.localhost case), so
        the (dev, ino) half of the one-document rule never fires there:
        the same path is what keeps one record per document."""
        records = []
        for n in range(3):
            st = fake_stat(dev=0, ino=900 + n, size=10 + n, mtime_ns=5 + n)
            records = savenet.own_save_upsert(
                records, savenet.own_save_record(r"\\wsl.localhost\U\a.pdf",
                                                 st, n), 250, True)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["built"], "2")

    def test_a_corrupt_or_foreign_file_loads_empty(self):
        """B3 (d), the rule half: anything that is not a record is dropped."""
        inf = float("inf")
        for loaded in (None, {}, "x", [1, {"after": ["1"], "built": "2",
                                           "path": "/p"}],
                       [{"after": ["1", "2", "3", "4"], "built": "x",
                         "path": "/p"}],
                       # Review 7, F-A: what json reads Infinity, NaN and
                       # 1e400 as, which int() overflows on.
                       [{"after": ["1", "2", "3", "4"], "built": inf,
                         "path": "/p"}],
                       [{"after": ["1", "2", inf, "4"], "built": "5",
                         "path": "/p"}],
                       [{"after": ["1", "2", "3", "4"], "built": float("nan"),
                         "path": "/p"}]):
            self.assertEqual(savenet.own_save_records(loaded), [], loaded)
        good = savenet.own_save_record("/p/a.pdf", fake_stat(), 5)
        self.assertEqual(savenet.own_save_records(
            json.loads(json.dumps([good, "junk"]))), [good])

    def test_9p_compares_all_four_fields(self):
        """B5: 9p gives st_dev 0 on both sides and a real st_ino: another
        ino with the same size and mtime is another file."""
        saved = fake_stat(dev=0, ino=555, size=10, mtime_ns=99)
        records = [savenet.own_save_record("/mnt/w/a.pdf", saved, 7)]
        self.assertEqual(savenet.own_save_build(records, saved, False), 7)
        self.assertIsNone(savenet.own_save_build(
            records, fake_stat(dev=0, ino=556, size=10, mtime_ns=99), False))

    def test_a_share_with_no_inode_matches_by_size_and_mtime(self):
        """B5: st_ino 0 (some SMB shares): size and mtime_ns decide."""
        saved = fake_stat(dev=9, ino=0, size=10, mtime_ns=99)
        records = [savenet.own_save_record("//s/a.pdf", saved, 7)]
        self.assertEqual(savenet.own_save_build(
            records, fake_stat(dev=9, ino=0, size=10, mtime_ns=99), False), 7)
        self.assertIsNone(savenet.own_save_build(
            records, fake_stat(dev=9, ino=0, size=11, mtime_ns=99), False))

    def test_windows_volume_serial_in_either_encoding(self):
        """B5: on Windows CPython gives st_dev in two encodings (F3); the
        low 32 bits match. Elsewhere st_dev is compared in full."""
        serial = 0x1234ABCD
        saved = fake_stat(dev=serial, ino=77, mtime_ns=5)
        other = fake_stat(dev=(0xFF << 32) | serial, ino=77, mtime_ns=5)
        records = [savenet.own_save_record("C:/a.pdf", saved, 3)]
        self.assertEqual(savenet.own_save_build(records, other, True), 3)
        self.assertIsNone(savenet.own_save_build(records, other, False))

    def test_big_numbers_survive_the_round_trip(self):
        """B5: a 128-bit st_ino and an st_mtime_ns past 2**53, through JSON
        as decimal strings, still match exactly."""
        saved = fake_stat(dev=5, ino=(1 << 127) + 3,
                          mtime_ns=1794691586554383678)
        records = json.loads(json.dumps(
            [savenet.own_save_record("/p/a.pdf", saved, 1794691586554383001)]))
        self.assertEqual(savenet.own_save_build(
            savenet.own_save_records(records), saved, False),
            1794691586554383001)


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

    def test_the_identity_as_text_keeps_every_digit(self):
        """Review F8: pdf_pane_identity is kept as strings, so a 128-bit
        st_ino (ReFS, a Dev Drive) and an st_mtime_ns beyond 2**53 come
        back exactly -- as JSON doubles they would not."""
        st = fake_stat(dev=2 ** 63 + 5, ino=2 ** 127 + 3,
                       mtime_ns=1792000000123456789)
        text = savenet.identity_text(savenet.identity(st))
        self.assertTrue(all(isinstance(n, str) for n in text))
        kept = json.loads(json.dumps(text))
        self.assertTrue(savenet.same_file(savenet.identity_of_text(kept), st))
        self.assertNotEqual(int(float(st.st_mtime_ns)), st.st_mtime_ns)

    def test_an_identity_setting_read_back(self):
        """An older build's ints read back as themselves; anything else
        is no identity, never a raise."""
        st = fake_stat()
        self.assertEqual(savenet.identity_of_text(list(savenet.identity(st))),
                         savenet.identity(st))
        for junk in (None, "", 5, ["a", "b", "c", "d"], ["1", "2", "3"],
                     [1.5, None, 2, 3]):
            self.assertIsNone(savenet.identity_of_text(junk), junk)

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
            gone, access=lambda p, m: False, create=raising(32)), "missing")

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
            self.path, create=raising(32)), "held")

    def test_locked_by_another_program(self):
        self.assertEqual(savenet.why_unwritable(
            self.path, create=raising(33)), "held")

    def test_access_denied(self):
        self.assertEqual(savenet.why_unwritable(
            self.path, create=raising(5)), "denied")

    def test_another_error_is_no_reason(self):
        self.assertIsNone(savenet.why_unwritable(
            self.path, create=raising(None)))

    def test_the_windows_probe_asks_for_read_write_sharing_all(self):
        """D-1 (d1): the Windows path's one open, released at once."""
        asked, closed = [], []

        def create(*args):
            asked.append(args[1:])
            return 41
        self.assertIsNone(savenet.why_unwritable(
            self.path, create=create, close=closed.append))
        self.assertEqual(asked, [(savenet.GENERIC_READ | savenet.GENERIC_WRITE,
                                  savenet.FILE_SHARE_ALL, 0,
                                  savenet.OPEN_EXISTING, 0, 0)])
        self.assertEqual(closed, [41])

    def test_the_built_in_open_never_says_held(self):
        """D-1 (d2), the honest stub: CPython's FileIO on Windows raises
        PermissionError(13) with winerror None for a held file and a
        read-only one alike -- the old stub, an opener raising with a
        winerror, passed where Windows never would. Through the opener no
        cause is claimed; "held" comes from `create` alone."""
        def file_io(path, mode):
            raise PermissionError(13, "Permission denied", path)
        self.assertIsNone(savenet.why_unwritable(self.path, opener=file_io))
        self.assertEqual(savenet.why_unwritable(
            self.path, opener=file_io, create=raising(32)), "held")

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

    def test_hold_for_append_writes_and_shares_reading_only(self):
        """W1's hold (W-4): read and write, sharing reading only, so no
        other writer opens the file while readers -- WSL's copy-in -- can;
        its handle wrapped as the file the append goes through."""
        fake = FakeCreateFile()
        held = savenet.hold_for_append("c.pdf", create=fake.create,
                                       wrap=lambda handle: ("file", handle))
        self.assertEqual(held, ("file", 101))
        self.assertEqual(fake.calls, [(
            "c.pdf", savenet.GENERIC_READ | savenet.GENERIC_WRITE,
            savenet.FILE_SHARE_READ, savenet.OPEN_EXISTING)])

    def test_hold_for_append_raises_when_it_cannot_be_had(self):
        """Another writer's handle, or a second W1 run: the save's "held"."""
        fake = FakeCreateFile(hold_error=windows_error(32))
        with self.assertRaises(OSError):
            savenet.hold_for_append("c.pdf", create=fake.create,
                                    wrap=lambda handle: handle)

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


def _upcase(text):
    """NTFS's upcase table, as near as one character to one goes: ß, whose
    Python upper is two characters, stays as it is."""
    return "".join(c.upper() if len(c.upper()) == 1 else c for c in text)


class Folder:
    """A model folder for names_the_pdf: its entries (a Folder, or None for
    a file), whether it tells case apart, whether it lists, and the 8.3
    names Windows answers for its long ones (never listed)."""

    def __init__(self, entries, sensitive=False, listable=True, short=None):
        self.entries = entries
        self.sensitive = sensitive
        self.listable = listable
        self.short = short or {}

    def find(self, part):
        """The entry `part` opens here, by this folder's rule, or KeyError."""
        if part in self.entries:
            return self.entries[part]
        if self.sensitive:
            raise KeyError(part)
        for name, entry in self.entries.items():
            if _upcase(name) == _upcase(part):
                return entry
        for alias, name in self.short.items():
            if _upcase(alias) == _upcase(part):
                return self.entries[name]
        raise KeyError(part)


class Disk:
    """A filesystem of model folders: the lexists and scandir names_the_pdf
    is given, on `path` (ntpath or posixpath); the drive (or UNC share) is
    matched case-insensitively, as Windows does."""

    def __init__(self, path, roots):
        self.path, self.roots, self.listed = path, roots, []

    def walk(self, name):
        parts = savenet._components(self.path.abspath(name), self.path)
        here = [r for d, r in self.roots.items()
                if d.upper() == parts[0].upper()][0]
        for part in parts[1:]:
            if not isinstance(here, Folder):
                raise KeyError(part)
            here = here.find(part)
        return here

    def lexists(self, name):
        try:
            self.walk(name)
            return True
        except KeyError:
            return False

    def scandir(self, name):
        self.listed.append(name)
        folder = self.walk(name)
        if not folder.listable:
            raise PermissionError(13, "Access is denied", name)
        entries = [SimpleNamespace(name=n) for n in folder.entries]

        class Listing(list):
            def __enter__(self): return self
            def __exit__(self, *exc): return False
        return Listing(entries)

    def ask(self, name, pdf):
        return savenet.names_the_pdf(name, pdf, path=self.path,
                                     scandir=self.scandir,
                                     lexists=self.lexists)


class TestSameIdentity(unittest.TestCase):
    """D-12's test (design 14.23.17.18 E): the low 32 bits of st_dev on
    Windows, the full st_ino, none zero; a stat that fails is "different"."""

    @staticmethod
    def stats(**table):
        def stat(name):
            if table[name] is None:
                raise PermissionError(13, "Permission denied", name)
            dev, ino = table[name]
            return SimpleNamespace(st_dev=dev, st_ino=ino)
        return stat

    def test_the_answer_says_unknown_where_no_stat_can_tell(self):
        """15e: a zero st_dev or st_ino (every 9p file, R34), or a stat that
        fails, is "unknown" -- same_identity reads it "different"."""
        ask = savenet.identity_answer
        self.assertEqual(ask("a", "b", self.stats(a=(7, 9), b=(7, 9)),
                             windows=False), "same")
        self.assertEqual(ask("a", "b", self.stats(a=(7, 9), b=(7, 10)),
                             windows=False), "different")
        for table in ({"a": (0, 9), "b": (0, 9)}, {"a": (7, 0), "b": (7, 9)},
                      {"a": None, "b": (7, 9)}):
            self.assertEqual(ask("a", "b", self.stats(**table),
                                 windows=False), "unknown", table)
            self.assertFalse(savenet.same_identity(
                "a", "b", self.stats(**table), windows=False))

    def ask(self, a, b, windows=True):
        return savenet.same_identity("a", "b", stat=self.stats(a=a, b=b),
                                     windows=windows)

    def test_one_file(self):
        self.assertTrue(self.ask((7, 9), (7, 9)))

    def test_two_files(self):
        self.assertFalse(self.ask((7, 9), (7, 10)))
        self.assertFalse(self.ask((7, 9), (8, 9)))

    def test_the_volume_serials_two_encodings(self):
        """F3: CPython's 64-bit VolumeSerialNumber and the handle path's
        32-bit one: equal in the low 32 bits."""
        self.assertTrue(self.ask((0x1234ABCD | (5 << 32), 9), (0x1234ABCD, 9)))
        self.assertFalse(self.ask((0x1234ABCD | (5 << 32), 9),
                                  (0x1234ABCD, 9), windows=False))

    def test_the_full_file_id(self):
        """c4: ReFS's 128-bit ids that share their low 64 bits are two
        files."""
        low = 0x00000000DEADBEEF
        self.assertFalse(self.ask((7, low | (1 << 64)), (7, low | (2 << 64))))

    def test_zero_is_no_answer(self):
        """R34: every 9p file has st_dev 0."""
        self.assertFalse(self.ask((0, 9), (0, 9)))
        self.assertFalse(self.ask((7, 0), (7, 0)))

    def test_a_stat_that_fails_is_different(self):
        r"""R34, R42: PermissionError 13 on a \\wsl.localhost\...\mnt\c
        spelling."""
        self.assertFalse(self.ask(None, (7, 9)))

    def test_on_this_filesystem(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        a, b = os.path.join(tmp, "a"), os.path.join(tmp, "b")
        open(a, "w").close()
        os.link(a, os.path.join(tmp, "link"))
        open(b, "w").close()
        self.assertTrue(savenet.same_identity(a, os.path.join(tmp, "link")))
        self.assertFalse(savenet.same_identity(a, b))


class TestNamesThePdf(unittest.TestCase):
    """Design 14.23.17.18 D, as round 3 left it (N1, N2): the fold gate,
    then the filesystem by exact names. Row 174 drives the callers."""

    import ntpath
    import posixpath

    def windows(self, papers, sensitive=False, listable=True, short=None):
        return Disk(self.ntpath, {"C:": Folder({"Users": Folder(
            {"papers": Folder(papers, sensitive, listable)},
            short=short)})})

    def test_the_exact_spelling_is_asked_nothing(self):
        disk = self.windows({"thesis.pdf": None})
        self.assertEqual(disk.ask(r"C:\Users\papers\thesis.pdf",
                                  r"C:\Users\papers\thesis.pdf"), "exact")
        self.assertEqual(disk.ask("C:/Users/papers/thesis.pdf",
                                  r"C:\Users\papers\thesis.pdf"), "exact")
        self.assertEqual(disk.listed, [])

    def test_a_case_spelling_in_a_folder_that_ignores_case(self):
        disk = self.windows({"thesis.pdf": None})
        pdf = r"C:\Users\papers\thesis.pdf"
        for name in (r"c:\Users\papers\thesis.pdf",
                     r"C:\Users\papers\Thesis.pdf",
                     r"C:\USERS\Papers\THESIS.PDF"):
            self.assertEqual(disk.ask(name, pdf), "same file", name)
        # The drive letter alone is not asked.
        disk.listed[:] = []
        disk.ask(r"c:\Users\papers\thesis.pdf", pdf)
        self.assertEqual(disk.listed, [])

    def test_two_files_in_a_folder_that_tells_case_apart(self):
        disk = self.windows({"thesis.pdf": None, "Thesis.pdf": None},
                            sensitive=True)
        self.assertEqual(disk.ask(r"C:\Users\papers\Thesis.pdf",
                                  r"C:\Users\papers\thesis.pdf"), "not")

    def test_a_rename_there_is_not_the_pdf(self):
        """Exactly one spelling exists: follow_rename's case (c5)."""
        disk = self.windows({"Thesis.pdf": None}, sensitive=True)
        self.assertEqual(disk.ask(r"C:\Users\papers\Thesis.pdf",
                                  r"C:\Users\papers\thesis.pdf"), "not")

    def test_neither_existing_is_folded(self):
        """A deleted PDF's own tab is still the PDF (T4): refused
        "missing", never a Save As."""
        disk = self.windows({})
        self.assertEqual(disk.ask(r"C:\Users\papers\Thesis.pdf",
                                  r"C:\Users\papers\thesis.pdf"), "folded")

    def test_a_folder_that_will_not_list_is_folded(self):
        disk = self.windows({"thesis.pdf": None}, listable=False)
        self.assertEqual(disk.ask(r"C:\Users\papers\Thesis.pdf",
                                  r"C:\Users\papers\thesis.pdf"), "folded")

    def test_another_name_is_not_asked(self):
        disk = self.windows({"thesis.pdf": None, "other.pdf": None})
        self.assertEqual(disk.ask(r"C:\Users\papers\other.pdf",
                                  r"C:\Users\papers\thesis.pdf"), "not")
        self.assertEqual(disk.ask(r"C:\Users\thesis.pdf",
                                  r"C:\Users\papers\thesis.pdf"), "not")
        self.assertEqual(disk.listed, [])

    def test_n2_short_names_final_sigma_and_the_dotless_i(self):
        """An 8.3 component in another case, σ against ς, ı against i: the
        gate lets each in, and no folder lists both exact names."""
        disk = Disk(self.ntpath, {"C:": Folder({"Users": Folder({
            "Long Folder Name": Folder({"thesis.pdf": None}),
            "ΟΔΟΣ": Folder({"diploma.pdf": None})},
            short={"LONGFO~1": "Long Folder Name"})})})
        self.assertEqual(disk.ask(r"C:\Users\longfo~1\thesis.pdf",
                                  r"C:\Users\LONGFO~1\thesis.pdf"),
                         "same file")
        self.assertEqual(disk.ask("C:\\Users\\οδος\\diploma.pdf",
                                  "C:\\Users\\ΟΔΟΣ\\diploma.pdf"),
                         "same file")
        self.assertEqual(disk.ask("C:\\Users\\ΟΔΟΣ\\d\u0131ploma.pdf",
                                  "C:\\Users\\ΟΔΟΣ\\diploma.pdf"),
                         "same file")

    def test_two_names_one_fold_both_listed_are_two_files(self):
        """ß and ss fold alike, and NTFS keeps them apart: the folder lists
        both exact names."""
        disk = self.windows({"Straße.pdf": None, "strasse.pdf": None})
        self.assertEqual(disk.ask("C:\\Users\\papers\\strasse.pdf",
                                  "C:\\Users\\papers\\Straße.pdf"), "not")

    def test_n1_posix_folders_that_ignore_case(self):
        """APFS's default, FAT, WSL's /mnt/c: posixpath.normcase is a no-op,
        and the gate is not it."""
        disk = Disk(self.posixpath, {"": Folder({"Users": Folder(
            {"thesis.pdf": None})})})
        self.assertEqual(disk.ask("/Users/Thesis.pdf", "/Users/thesis.pdf"),
                         "same file")
        sensitive = Disk(self.posixpath, {"": Folder({"home": Folder(
            {"thesis.pdf": None, "Thesis.pdf": None}, sensitive=True)})})
        self.assertEqual(sensitive.ask("/home/Thesis.pdf",
                                       "/home/thesis.pdf"), "not")

    def test_fold_case(self):
        self.assertEqual(savenet.fold_case("ΟΔΟΣ"), savenet.fold_case("οδος"))
        self.assertEqual(savenet.fold_case("d\u0131ploma"), "diploma")
        self.assertEqual(savenet.fold_case("\u017fein"), "sein")
        self.assertEqual(savenet.fold_case("Straße"), "strasse")


class TestOnlyPageLines(unittest.TestCase):
    """C2's rule (design 14.23.17.18 C), as a function of the target's
    bytes: Sublime's write of page lines in every shape it can take reads
    True, a document reads False, the read is bounded, and an unreadable
    target raises (the caller's own verdict). Row 175 drives the hooks."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir)

    def target(self, data):
        path = os.path.join(self.dir, "target")
        with open(path, "wb") as fh:
            fh.write(data)
        return path

    T = "\n" * 69                   # page lines, the host line cleared (C1)
    HOST = "\n" * 3 + " αβγδεζηθικλ" + "\n" * 66   # a host of 12 characters

    def test_the_bounds(self):
        self.assertEqual(savenet.page_line_bounds(self.T), (8 * 70 + 4, 4))
        self.assertEqual(savenet.page_line_bounds("")[1], 4)
        self.assertEqual(savenet.page_line_bounds(self.HOST)[1], 4 * 11 + 4)

    def test_every_shape_of_a_write_of_page_lines(self):
        for shape in (self.T.encode(), b"\xef\xbb\xbf" + self.T.encode(),
                      self.T.replace("\n", "\r\n").encode(),
                      self.T.replace("\n", "\r").encode(),
                      self.T.encode("utf-16"), b"\xfe\xff"
                      + self.T.encode("utf-16-be"),
                      self.T[:30].encode(), (self.T + "\n").encode()):
            self.assertTrue(savenet.only_page_lines(self.target(shape),
                                                    self.T), shape[:8])
        # A host line, as R36 wrote it in a legacy code page: one byte per
        # character outside the set, within 4 per character.
        self.assertTrue(savenet.only_page_lines(self.target(
            self.HOST.encode("cp1253")), self.HOST))
        self.assertTrue(savenet.only_page_lines(self.target(
            self.HOST.encode("utf-16")), self.HOST))

    def test_the_lower_bound(self):
        """(C) C-5: 0 B over several pages is not page lines -- a writer's
        truncate reads the same -- unless the tab is loaded as Hexadecimal
        (R37); over one page it is. Any byte is above the bound (F9: a
        prefix of Sublime's failed write)."""
        self.assertFalse(savenet.only_page_lines(self.target(b""), self.T))
        self.assertTrue(savenet.only_page_lines(self.target(b""), self.T,
                                                hexed=True))
        self.assertTrue(savenet.only_page_lines(self.target(b""), ""))
        self.assertTrue(savenet.only_page_lines(self.target(b"\n"), self.T))

    def test_holds_now(self):
        """(C) F-C: what a file holds, read: page lines, empty, untouched
        (the copy's first pre-size bytes), part of the copy, any other PDF,
        something else."""
        pdf = b"%PDF-1.7\n1 0 obj\n%%EOF\n"
        copy = os.path.join(self.dir, "copy.pdf")
        with open(copy, "wb") as fh:
            fh.write(pdf + b"2 0 obj appended\n%%EOF\n")

        def holds(data):
            return savenet.holds_now(self.target(data), self.T, copy,
                                     pre_size=len(pdf))
        self.assertEqual(holds(self.T.encode()), "page lines")
        self.assertEqual(holds(b""), "empty")
        self.assertEqual(holds(pdf), "untouched")
        self.assertEqual(holds(pdf[:10]), "part of the copy")
        self.assertEqual(holds(b"%PDF-1.5 someone else's half"), "a PDF")
        self.assertEqual(holds(b"their own bytes"), "something else")

    def test_holds_now_by_the_pre_size(self):
        """(C) F-E (the narrow review's holds_demo): an old PDF of two
        revisions, the copy a third. Untouched only at exactly the pre's
        size and bytes; a copy-over cut past any %%EOF, or inside the first
        revision, is part of the copy -- the %%EOF test comes after."""
        rev1 = b"%PDF-1.7\n" + b"1 0 obj <<>> endobj\n" * 200 + \
            b"trailer <<>>\n%%EOF\n"
        rev2 = b"2 0 obj <</Annot (saved mark)>> endobj\n" * 100 + \
            b"trailer <<>>\n%%EOF\n"
        rev3 = b"3 0 obj <</Annot (new mark)>> endobj\n" * 100 + \
            b"trailer <<>>\n%%EOF\n"
        copy = os.path.join(self.dir, "copy.pdf")
        with open(copy, "wb") as fh:
            fh.write(rev1 + rev2 + rev3)
        pre = len(rev1 + rev2)

        def holds(data):
            return savenet.holds_now(self.target(data), "\n" * 9, copy,
                                     pre_size=pre)
        self.assertEqual(holds(rev1 + rev2), "untouched")
        self.assertEqual(holds(rev1 + (rev2 + rev3)[:300]),
                         "part of the copy")
        self.assertEqual(holds(rev1[:2000]), "part of the copy")
        self.assertEqual(holds(rev1 + rev2 + rev3[:300]), "part of the copy")
        self.assertEqual(holds(b"%PDF-1.5 a newer build\n%%EOF\n"), "a PDF")

    def test_no_host_line_arms(self):
        """check-2 F2: a BOM is the +4; UTF-16's NULs are in the set; a
        one-page buffer is empty."""
        self.assertTrue(savenet.only_page_lines(self.target(
            b"\xef\xbb\xbf"), ""))
        self.assertTrue(savenet.only_page_lines(self.target(
            ("\n" * 4).encode("utf-16")), "\n" * 4))

    def test_a_document_is_not(self):
        with open(os.path.join(HERE, "fixtures", "print", "userunit.pdf"),
                  "rb") as fh:
            pdf = fh.read()
        self.assertFalse(savenet.only_page_lines(self.target(pdf), self.T))
        self.assertFalse(savenet.only_page_lines(self.target(
            self.T.encode() + b"TODO!"), self.T))
        self.assertFalse(savenet.only_page_lines(
            os.path.join(self.dir, "absent"), self.T))

    def test_tiny_no_document_targets_are_taken(self):
        """C3's declared residue: at most 4 bytes outside the set."""
        self.assertTrue(savenet.only_page_lines(self.target(b"TODO"), self.T))
        self.assertTrue(savenet.only_page_lines(self.target(
            b"\x00" * 300), self.T))

    def test_the_read_is_bounded(self):
        cap = savenet.page_line_bounds(self.T)[0]
        reads = []

        def opener(name, mode):
            fh = open(name, mode)
            real = fh.read
            fh.read = lambda n=-1: reads.append(n) or real(n)
            return fh
        big = self.target(b"\n" * (cap + 1))
        self.assertFalse(savenet.only_page_lines(big, self.T, opener=opener))
        self.assertEqual(reads, [])
        at_cap = self.target(b"\n" * cap)
        self.assertTrue(savenet.only_page_lines(at_cap, self.T,
                                                opener=opener))
        self.assertEqual(reads, [cap + 1])

    def test_an_unreadable_target_raises(self):
        def denied(*args, **kwargs):
            raise PermissionError(13, "denied")
        path = self.target(self.T.encode())
        with self.assertRaises(PermissionError):
            savenet.only_page_lines(path, self.T, stat=denied)
        with self.assertRaises(PermissionError):
            savenet.only_page_lines(path, self.T, opener=denied)

    def test_same_bytes(self):
        a, b = self.target(b"one"), os.path.join(self.dir, "b")
        with open(b, "wb") as fh:
            fh.write(b"one")
        self.assertTrue(savenet.same_bytes(a, b))
        with open(b, "wb") as fh:
            fh.write(b"two")
        self.assertFalse(savenet.same_bytes(a, b))
        self.assertFalse(savenet.same_bytes(a, os.path.join(self.dir, "x")))


class TestIsPdfFile(unittest.TestCase):
    """15g, I1's third route (design 14.23.17.19 I; the attack's F2, F3):
    a PDF by its extension, in any case, or a header in the first 1024
    bytes, in either case -- what mutool still opens. A missing .pdf is a
    PDF; a text file of page lines is not."""

    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)

    def write(self, name, data):
        path = os.path.join(self.folder, name)
        with open(path, "wb") as fh:
            fh.write(data)
        return path

    def test_by_the_extension_in_any_case_and_missing(self):
        for name in ("a.pdf", "b.PDF", "c.Pdf"):
            self.assertTrue(savenet.is_pdf_file(self.write(name, b"\n\n")))
        self.assertTrue(savenet.is_pdf_file(
            os.path.join(self.folder, "gone.pdf")))

    def test_by_a_header_within_1024_bytes(self):
        body = b"%PDF-1.7\n1 0 obj\n"
        for prefix in (b"", b"\xef\xbb\xbf", b"  \r\n",
                       b"\x1b%-12345X@PJL ENTER LANGUAGE=PDF\n",
                       b"<html>junk</html>\n"):
            self.assertTrue(savenet.is_pdf_file(
                self.write("x.bin", prefix + body)), prefix)
        self.assertTrue(savenet.is_pdf_file(self.write("y.bin", b"%pdf-1.4")))
        self.assertTrue(savenet.has_pdf_header(b" " * 1019 + b"%PDF-"))
        self.assertFalse(savenet.has_pdf_header(b" " * 1021 + b"%PDF-"))

    def test_not_page_lines_nothing_or_no_file(self):
        self.assertFalse(savenet.is_pdf_file(self.write("p.txt", b"\n" * 69)))
        self.assertFalse(savenet.is_pdf_file(
            os.path.join(self.folder, "gone.txt")))
        self.assertFalse(savenet.is_pdf_file(""))
        self.assertFalse(savenet.is_pdf_file(None))
        self.assertFalse(savenet.is_pdf_file(self.folder))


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
        # The refusals whose only lasting signal was the box (nobox, his
        # decision 2026-12-09), their own words, no count.
        "not moved": "PdfPane: Sublime did not move this save to its temp "
                     "file -- it was refused; save again",
        "unrecognised": "PdfPane: a save reached this tab under a name it "
                        "does not recognise (thesis.pdf) -- it was refused",
        "fail closed": "PdfPane: this save of thesis.pdf was refused -- see "
                       "the console",
        "unconfirmed": "PdfPane could not confirm where Sublime will write "
                       "this save -- it may not be refused; check thesis.pdf "
                       "after it",
        # Item P (unverified-design 7): no remedy while marks would be lost.
        "password now": "PdfPane: your 2 marks are not in thesis.pdf yet -- "
                        "thesis.pdf needs a password now",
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
        # X-W1-TMPFULL (F3): W1's save found no room in WSL's temp folder,
        # named apart from Windows' (the divert's "noroom").
        "noroom wsl": "PdfPane: your 2 marks are not in thesis.pdf yet -- the "
                      "last save attempt found no room in WSL's temp folder "
                      "(see the console); save again when it has room",
        "writable now": "PdfPane: thesis.pdf is writable now -- save again "
                        "to write your marks",
        # The declined-reload rule (design 2): the PDF is not the file the
        # tab read. No count, as its design says it; Reload works from a
        # clone too, and there is no "changed" without a Viewer.
        "changed": "PdfPane: thesis.pdf changed on disk since this tab read "
                   "it -- your marks were not written; PdfPane: Reload, then "
                   "save",
        # A Save As's own causes (batch 2 item 1): a target that did not
        # exist when the save began and is not there now, and PdfPane's own
        # TEMP copy failing -- neither "found" the target anything.
        "not left": "PdfPane: your 2 marks are not in thesis.pdf yet -- the "
                    "Save As left no file there; Save As again",
        "copy failed": "PdfPane: your 2 marks are not in thesis.pdf yet -- "
                       "PdfPane could not make its copy for the Save As (see "
                       "the console); Save As again",
        # 1c-1: a target PdfPane left as it is, one it could not read, and
        # our PDF's line when PdfPane's own bookkeeping raised.
        "left": "PdfPane: your 2 marks are not in thesis.pdf yet -- PdfPane "
                "left it as it is (see the console); Save As again",
        "unreadable": "PdfPane: your 2 marks are not in thesis.pdf yet -- "
                      "PdfPane could not read it to check the Save As (see "
                      "the console); Save As again",
        "booking": "PdfPane: your 2 marks are not in thesis.pdf yet -- "
                   "PdfPane could not finish updating the tab after the Save "
                   "As (see the console); save again",
        # Batch 3 F-1: the kept copy is the only remedy, and the save line
        # carries C-7's instruction (no count: it is about the file).
        "copy kept": "PdfPane: thesis.pdf holds this tab's page text -- your "
                     "annotated PDF is in C:\\T\\pdfpane-saveas-x.pdf: close "
                     "this tab without saving, copy that file over "
                     "thesis.pdf, then reopen it",
        # R2-1 R-C (t10): a timed-out in-place save, by what it left, in
        # the design's words.
        "timed out": "PdfPane: your 2 marks are not in thesis.pdf yet -- the "
                     "last save attempt timed out (the save took longer than "
                     "120 s); a save of this file may time out again -- your "
                     "marks are kept",
        "cannot tell": "PdfPane: cannot tell whether this save wrote your "
                       "marks -- they stay unsaved here; Reload shows what "
                       "thesis.pdf holds; if thesis.pdf already has this "
                       "save's marks, the context menu's \"Discard 2 unsaved "
                       "changes\" keeps the file's",
        "may be damaged": "PdfPane: the save was stopped while writing "
                          "thesis.pdf -- it may be damaged; your marks are "
                          "still unsaved",
        "gone": "PdfPane: your 2 marks are not in thesis.pdf yet -- they stay "
                "unsaved here",
        # EOF 3.1-3.2: our PDF's own causes, on ctrl+s and Save As alike.
        # "repaired" is the F15 bar line, mutool's sentence on the console,
        # and since his Q2 (2026-12-08, repaired-saveas L2) the remedy a
        # whole Save As proves; the other two name none.
        "repaired": "PdfPane: your 2 marks are not in thesis.pdf yet -- "
                    "mutool refused to write them; Save As writes them into "
                    "a new file",
        # Both worded as the attempt's finding: held until the marks are
        # written, they stay true when the file changes (review F2).
        "no eof": "PdfPane: your 2 marks are not in thesis.pdf yet -- at the "
                  "last save attempt thesis.pdf did not end with %%EOF",
        "unread": "PdfPane: your 2 marks are not in thesis.pdf yet -- at the "
                  "last save attempt thesis.pdf could not be read",
        # R-POPSAVE (SA6-4): a Poppler tab's marks, on ctrl+s and Save As
        # alike: no save can write them, so no "save again"; what can is on
        # the console (viewer.view_only_said).
        "tool": "PdfPane: your 2 marks are not in thesis.pdf yet -- the last "
                "save attempt found it drawn by poppler (view only), which "
                "cannot write annotations; your marks are kept (see the "
                "console)",
        # R-TOOLSAVE (b): the tab's mutool gone mid-session, found at the
        # save's pre; the tool and the act that keeps them on the console
        # (viewer.tool_gone_said).
        "tool gone": "PdfPane: your 2 marks are not in thesis.pdf yet -- the "
                     "last save attempt found the tab's mutool gone (see the "
                     "console); your marks are kept",
        # The tool map's core (the review's F1): a Save As into a place the
        # tab's WSL tool cannot reach, refused at its pre; said at the
        # target (below), its own form here for completeness.
        "tool reach": "PdfPane: your 2 marks are not in thesis.pdf yet -- "
                      "this tab's tool cannot write a file there (see the "
                      "console); your marks are kept",
    }
    COPY = "C:\\T\\pdfpane-saveas-x.pdf"

    # 1c-2: the found causes at a Save As's TARGET: every remedy a Save As.
    TARGET = {
        "held": "PdfPane: your 2 marks are not in copy.pdf yet -- the last "
                "save attempt found it open in another program; close it "
                "there, then Save As again",
        "read-only": "PdfPane: your 2 marks are not in copy.pdf yet -- the "
                     "last save attempt found it read-only; clear that, then "
                     "Save As again",
        "denied": "PdfPane: your 2 marks are not in copy.pdf yet -- the last "
                  "save attempt found it locked by Windows (access denied); "
                  "Save As again when it can be written",
        "other": "PdfPane: your 2 marks are not in copy.pdf yet -- the last "
                 "save attempt found it unwritable (see the console); Save "
                 "As again when it can be written",
        "missing": "PdfPane: your 2 marks are not in copy.pdf yet -- the last "
                   "save attempt found it deleted or moved; Save As again",
        "not left": "PdfPane: your 2 marks are not in copy.pdf yet -- the "
                    "Save As left no file there; Save As again",
        "copy failed": "PdfPane: your 2 marks are not in copy.pdf yet -- "
                       "PdfPane could not make its copy for the Save As (see "
                       "the console); Save As again",
        "left": "PdfPane: your 2 marks are not in copy.pdf yet -- PdfPane "
                "left it as it is (see the console); Save As again",
        "unreadable": "PdfPane: your 2 marks are not in copy.pdf yet -- "
                      "PdfPane could not read it to check the Save As (see "
                      "the console); Save As again",
        "tool reach": "PdfPane: your 2 marks are not in copy.pdf yet -- this "
                      "tab's tool cannot write a file there (see the "
                      "console); Save As again",
    }
    #: The reasons whose line names our PDF (never a target).
    OURS_ONLY = ("not open", "loading", "password now", "not moved",
                 "unrecognised", "fail closed", "unconfirmed", "noroom",
                 "noroom wsl",
                 "writable now", "changed",
                 "booking", "copy kept", "timed out", "cannot tell",
                 "may be damaged", "gone",
                 "repaired", "no eof", "unread", "tool",
                 "tool gone")

    # With no loaded Viewer, on the kept tab: the remedy goes through
    # Reload, and each cause keeps its own step (E-8).
    NO_VIEWER = {
        "noroom wsl": "PdfPane: your 2 marks are not in thesis.pdf yet -- the "
                      "last save attempt found no room in WSL's temp folder "
                      "(see the console); PdfPane: Reload, then save again "
                      "when it has room",
        "timed out": "PdfPane: your 2 marks are not in thesis.pdf yet -- the "
                     "last save attempt timed out (the save took longer than "
                     "120 s); a save of this file may time out again -- your "
                     "marks are kept; PdfPane: Reload opens it again",
        "cannot tell": "PdfPane: cannot tell whether this save wrote your "
                       "marks -- they stay unsaved here; Reload shows what "
                       "thesis.pdf holds; if thesis.pdf already has this "
                       "save's marks, the context menu's \"Discard 2 unsaved "
                       "changes\" keeps the file's; PdfPane: Reload opens it "
                       "again",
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
        "not left": "PdfPane: your 2 marks are not in thesis.pdf yet -- the "
                    "Save As left no file there; PdfPane: Reload, then Save "
                    "As again",
        "copy failed": "PdfPane: your 2 marks are not in thesis.pdf yet -- "
                       "PdfPane could not make its copy for the Save As (see "
                       "the console); PdfPane: Reload, then Save As again",
        "left": "PdfPane: your 2 marks are not in thesis.pdf yet -- PdfPane "
                "left it as it is (see the console); PdfPane: Reload, then "
                "Save As again",
        "unreadable": "PdfPane: your 2 marks are not in thesis.pdf yet -- "
                      "PdfPane could not read it to check the Save As (see "
                      "the console); PdfPane: Reload, then Save As again",
        "booking": "PdfPane: your 2 marks are not in thesis.pdf yet -- "
                   "PdfPane could not finish updating the tab after the Save "
                   "As (see the console); PdfPane: Reload, then save again",
    }

    def test_every_line_of_the_table(self):
        for reason, line in self.TABLE.items():
            self.assertEqual(savenet.status_line(
                reason, 2, "thesis.pdf", copy=self.COPY, holds="page lines"),
                line, reason)

    def test_the_last_save_as_line(self):
        """Batch 3 (c), Option S: both facts, and the target's remedy."""
        self.assertEqual(
            savenet.last_save_as_line("ro2.pdf", "read-only", "c2.pdf"),
            "PdfPane: the last Save As did not write ro2.pdf (read-only) -- "
            "this save wrote your marks into c2.pdf; to put them in ro2.pdf, "
            "clear that, then Save As again")
        self.assertEqual(
            savenet.last_save_as_line("copy.pdf", "not left", "c2.pdf"),
            "PdfPane: the last Save As did not write copy.pdf (the Save As "
            "left no file there) -- this save wrote your marks into c2.pdf; "
            "to put them in copy.pdf, Save As again")

    def test_t10_a_timed_out_saves_lines(self):
        """R2-1 t10: the four outcomes of a timed-out in-place save are
        reasons of their own, never FOUND's ("the last save attempt found
        it ..."), with the design's words, one "PdfPane: " prefix; "timed
        out" names FLUSH_TIMEOUT as it is. Never kept at a Save As target,
        so no Save As line has them. Revert: either reason put into
        FOUND."""
        for reason in ("timed out", "cannot tell", "may be damaged", "gone"):
            self.assertNotIn(reason, savenet.FOUND)
            self.assertIn(reason, savenet.REASONS)
            for here in (True, False):
                for opened in (True, False):
                    line = savenet.status_line(reason, 1, "x.pdf", here,
                                               opened)
                    self.assertNotIn("found it", line, reason)
                    self.assertNotIn("Save As", line, reason)
        self.assertEqual(
            savenet.status_line("timed out", 1, "x.pdf"),
            "PdfPane: your 1 mark is not in x.pdf yet -- the last save "
            "attempt timed out (the save took longer than 120 s); a save of "
            "this file may time out again -- your mark is kept")
        self.assertEqual(
            savenet.status_line("gone", 1, "x.pdf", opened=False),
            "PdfPane: your 1 mark is not in x.pdf yet -- they stay unsaved "
            "here")
        self.assertNotIn("Reload", savenet.status_line("gone", 2, "x.pdf",
                                                       opened=False))
        from unittest import mock
        with mock.patch.object(savenet, "FLUSH_TIMEOUT", 2):
            self.assertIn("(the save took longer than 2 s)",
                          savenet.status_line("timed out", 2, "x.pdf"))
        self.assertTrue(savenet.status_line("cannot tell", 1, "x.pdf")
                        .startswith("PdfPane: cannot tell whether "))

    def test_the_copy_kept_line(self):
        """F-1: what the named file holds, read by its path; the same line
        on the tab and a clone, with a Viewer or none; never a Save As."""
        for here in (True, False):
            for opened in (True, False):
                self.assertEqual(savenet.status_line(
                    "copy kept", 1, "thesis.pdf", here, opened,
                    copy=self.COPY, holds="page lines"),
                    self.TABLE["copy kept"])
        self.assertEqual(savenet.status_line(
            "copy kept", 1, "nd.pdf", copy=self.COPY,
            holds="part of the copy"),
            "PdfPane: nd.pdf holds part of PdfPane's copy, not a whole PDF -- "
            "your annotated PDF is in %s: close this tab without saving, "
            "copy that file over nd.pdf, then reopen it" % self.COPY)

    def test_one_mark_is_kept(self):
        """Row 38: the verb agrees with the count, in every line that
        counts."""
        for reason in savenet.REASONS:
            if reason in ("writable now", "changed", "copy kept",
                          "cannot tell", "may be damaged", "not moved",
                          "unrecognised", "fail closed", "unconfirmed"):
                continue        # no count: the designs' words (14.23.17.1;
                #                 changed-on-disk design 2; batch 3 F-1;
                #                 R2-1 R-C; the refusals nobox keeps
                #                 lasting, in the words they had)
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
                    reason, 2, "thesis.pdf", here=False, copy=self.COPY,
                    holds="page lines"), line, reason)

    def test_with_no_viewer_each_cause_keeps_its_own_step(self):
        """E-8 and the v3.7 attack's minor 5: a tab with no loaded Viewer
        needs PdfPane: Reload before a save can write, and the cause's own
        step stays in front of it."""
        for reason, line in self.NO_VIEWER.items():
            self.assertEqual(savenet.status_line(
                reason, 2, "thesis.pdf", opened=False), line, reason)
        for reason in ("not open", "loading", "noroom", "writable now",
                       "changed", "copy kept", "may be damaged", "gone",
                       "tool", "tool gone"):
            self.assertEqual(savenet.status_line(
                reason, 2, "thesis.pdf", opened=False, copy=self.COPY,
                holds="page lines"), self.TABLE[reason], reason)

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
                    # N9's line keeps the words it always had ("PdfPane
                    # could not confirm ...", nobox 2026-12-09).
                    self.assertTrue(line.startswith("PdfPane: ")
                                    or line.startswith("PdfPane could not "
                                                       "confirm"), line)

    def test_a_target_line_ends_with_save_as_again(self):
        """1c-2: every line naming a Save As target ends with "Save As
        again" (with a Viewer and without, on the tab and on a clone);
        every line naming our PDF never tells a Save As; each (reason, the
        file named) line is its own."""
        for reason, line in self.TARGET.items():
            self.assertEqual(savenet.status_line(
                reason, 2, "copy.pdf", target=True), line, reason)
        lines = []
        for here in (True, False):
            for opened in (True, False):
                for reason in self.TARGET:
                    line = savenet.status_line(reason, 1, "copy.pdf", here,
                                               opened, target=True)
                    self.assertTrue(line.endswith("Save As again")
                                    or line.endswith(
                                        "Save As again when it can be "
                                        "written"), line)
                    lines.append(line)
                for reason in savenet.REASONS:
                    if reason in savenet.SAVE_AS_SAID:
                        continue        # a target's, never ours
                    line = savenet.status_line(reason, 1, "thesis.pdf", here,
                                               opened)
                    self.assertNotIn("Save As again", line, reason)
                    lines.append(line)
                self.assertEqual(len(set(lines)), len(lines))
                lines = []
        self.assertEqual(sorted(self.TARGET),
                         sorted(set(savenet.REASONS) - set(self.OURS_ONLY)))

    def test_a_save_as_cause_says_nothing_was_found_there(self):
        """Batch 2 item 1: "not left" and "copy failed" never say the last
        save attempt "found" the target deleted, moved or unwritable."""
        for reason in ("not left", "copy failed"):
            for here in (True, False):
                for opened in (True, False):
                    line = savenet.status_line(reason, 1, "copy.pdf", here,
                                               opened)
                    self.assertNotIn("found it", line, reason)
                    self.assertIn("your 1 mark is not in copy.pdf yet", line)
                    self.assertTrue(line.endswith("Save As again"), line)

    def test_u7_the_eof_lines_are_one_line_everywhere(self):
        """EOF U7: "repaired", "no eof" and "unread" are the same line for
        1 and 2 marks' counts, on the tab and on a clone, with a Viewer and
        without -- no Reload, and no remedy (C21, C25) but "repaired"'s
        Save As, his Q2 (2026-12-08, repaired-saveas L2) -- and their
        lengths; "no eof" and "unread" say what the last save attempt
        found, never the file's present state (review F2). Reverts: the
        rev3 bar text (mutool's quote); L2's remedy dropped; the
        present-tense "changed on disk and does not end with %%EOF"."""
        one = {
            "repaired": "PdfPane: your 1 mark is not in thesis.pdf yet -- "
                        "mutool refused to write it; Save As writes it into "
                        "a new file",
            "no eof": "PdfPane: your 1 mark is not in thesis.pdf yet -- at "
                      "the last save attempt thesis.pdf did not end with "
                      "%%EOF",
            "unread": "PdfPane: your 1 mark is not in thesis.pdf yet -- at "
                      "the last save attempt thesis.pdf could not be read",
        }
        lengths = {("repaired", 1): 110, ("repaired", 2): 116,
                   ("no eof", 1): 107, ("no eof", 2): 109,
                   ("unread", 1): 102, ("unread", 2): 104}
        for reason in one:
            for n, want in ((1, one[reason]), (2, self.TABLE[reason])):
                for here in (True, False):
                    for opened in (True, False):
                        line = savenet.status_line(reason, n, "thesis.pdf",
                                                   here, opened)
                        self.assertEqual(line, want, (reason, n, here,
                                                      opened))
                self.assertEqual(len(want), lengths[(reason, n)],
                                 (reason, n))
                self.assertNotIn("Reload", want, reason)
                if reason == "repaired":
                    self.assertTrue(want.endswith(
                        "; Save As writes %s into a new file"
                        % ("it" if n == 1 else "them")), want)
                else:
                    self.assertNotIn("Save As", want, reason)
                self.assertNotIn("again", want, reason)
        self.assertNotIn("incremental", one["repaired"])
        for reason in ("no eof", "unread"):
            self.assertIn("-- at the last save attempt thesis.pdf ",
                          one[reason])
            self.assertNotIn("just now", one[reason])
            self.assertNotIn("does not end", one[reason])

    def test_the_table_is_every_reason(self):
        self.assertEqual(sorted(self.TABLE), sorted(savenet.REASONS))
        self.assertEqual(sorted(savenet.FOUND), sorted(savenet.REMEDIES))


EOF_FIX = os.path.join(HERE, "fixtures", "eof")


class TestLaterObjects(unittest.TestCase):
    """S16, WS-8 (his Q1, 2026-12-08: warn when the original has later
    updates a repair can miss): an object header after the first
    revision's %%EOF -- the second when /Linearized is in the first 1 KB.
    The design's table (repaired-saveas/q1/scan.py), on the seven
    fixtures, in one read and in pieces small enough to split every
    marker. Reverts: the startxref count (rev 1's Q1: misses
    verify-cutxref, false-alarms lin+nul); no linearized skip (lin+nul)."""

    TABLE = {"verify-cutxref.pdf": True, "verify+nul.pdf": True,
             "verify+note-nines.pdf": True, "rev2-cut75.pdf": True,
             "lin+nul.pdf": False, "pdfunite-verify+note.pdf": False,
             "pdfunite-hyperref+hyperref.pdf": False}

    def test_the_seven_fixtures(self):
        for name, want in self.TABLE.items():
            path = os.path.join(EOF_FIX, name)
            for chunk in (None, 7, 4096):
                self.assertEqual(savenet.later_objects(path, chunk), want,
                                 (name, chunk))

    def test_no_eof_at_all_is_false(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "x.pdf")
            with open(path, "wb") as fh:
                fh.write(b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n2 0 obj\n")
            self.assertFalse(savenet.later_objects(path))


class TestWholeGate(unittest.TestCase):
    """WS-2: a Save As writes its copy whole only for a target proven not
    to be the PDF: none there (FileNotFoundError from lstat only), or
    one that is not "same" and whose size or bytes differ from the byte
    copy. Reverts: os.path.exists back (a stat error reads "none"); the
    "same" check removed; the byte check removed."""

    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="whole gate ")
        self.pdf = os.path.join(self.folder, "x.pdf")
        with open(self.pdf, "wb") as fh:
            fh.write(b"%PDF-1.7\n" + b"x" * 100)
        self.copy = os.path.join(self.folder, "pdfpane-saveas-1.pdf")
        shutil.copyfile(self.pdf, self.copy)

    def tearDown(self):
        shutil.rmtree(self.folder, ignore_errors=True)

    def gate(self, target, **kw):
        return savenet.whole_gate(target, self.pdf, self.copy, **kw)

    def test_no_target(self):
        self.assertEqual(self.gate(os.path.join(self.folder, "y.pdf")),
                         (True, None))

    def test_a_stat_error_is_unreadable_never_none(self):
        def lstat(path):
            raise PermissionError(13, "Permission denied", path)
        self.assertEqual(self.gate(os.path.join(self.folder, "y.pdf"),
                                   lstat=lstat), (False, "unreadable"))

    def test_a_dangling_symlink_is_a_target(self):
        link = os.path.join(self.folder, "y.pdf")
        os.symlink(os.path.join(self.folder, "gone.pdf"), link)
        self.assertEqual(self.gate(link), (False, "unreadable"))

    def test_the_pdf_itself_and_a_hard_link(self):
        link = os.path.join(self.folder, "y.pdf")
        os.link(self.pdf, link)
        self.assertEqual(self.gate(self.pdf), (False, "same"))
        self.assertEqual(self.gate(link), (False, "same"))

    def test_the_bytes_decide_a_different_file(self):
        other = os.path.join(self.folder, "y.pdf")
        shutil.copyfile(self.pdf, other)
        self.assertEqual(self.gate(other), (False, "same bytes"))
        with open(other, "r+b") as fh:
            fh.seek(50)
            fh.write(b"y")
        self.assertEqual(self.gate(other), (True, None))
        with open(other, "ab") as fh:
            fh.write(b"more")
        self.assertEqual(self.gate(other), (True, None))


class TestSlowWholeTimeout(unittest.TestCase):
    """The coordinator's call (2026-12-08, in place of rev 2.1's declared
    X-SAVEAS-SLOW-TIMEOUT): the slow 9p whole write's timeout grows with
    the copy -- FLUSH_TIMEOUT plus 0.5 s per MiB, 2.5 x the measured
    ~0.2 s per MiB (40.5 s at 200 MiB) -- so a healthy run never times
    out; 120 s alone would at ~600 MiB."""

    def test_the_bound(self):
        mib = 1 << 20
        self.assertEqual(savenet.slow_whole_timeout(0),
                         savenet.FLUSH_TIMEOUT)
        self.assertEqual(savenet.slow_whole_timeout(200 * mib),
                         savenet.FLUSH_TIMEOUT + 100)
        for size_mib in (20, 200, 600, 2000):
            measured = 40.5 * size_mib / 200.0
            self.assertGreater(savenet.slow_whole_timeout(size_mib * mib),
                               2 * measured, size_mib)


if __name__ == "__main__":
    unittest.main()

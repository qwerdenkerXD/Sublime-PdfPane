"""R2-1: a save that runs out of time (docs/PLAN.md, "R2-1"), against the
real mutool and the real runner.

mutool's stdout to a pipe goes out in 4,096-byte blocks, and a kill
delivers only the blocks already out; the flush pads its report lines so
they get out at once (R-A), the runner reads its output as it comes and
gives an append under way FLUSH_GRACE past FLUSH_TIMEOUT (R-C), and a
report cut after SAVED is believed, the records it cut read once more
(R-B). The rows lower both bounds and plant a spin at a named point of the
script (its /*SPIN <point>*/ placeholders), on a generated 20,000-page PDF
(attack 2's mkbig.py) where the walk's cost matters.

The rows of the Viewer's side (the booking, the claim, the lines, the
poll after them) are savenet_probe's row 265.
"""

import contextlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "core"))

import renderer as R                                    # noqa: E402
import savenet                                          # noqa: E402
from renderer import PageAnnotation                    # noqa: E402
from bigpdf import big_pdf                               # noqa: E402
import planted_spin                                      # noqa: E402
from planted_spin import spin                           # noqa: E402

FIXTURES = os.path.join(HERE, "fixtures")
VERIFY = os.path.join(FIXTURES, "verify.pdf")

try:
    MUPDF = R.detect_backend("mupdf")
except R.RendererError:
    MUPDF = None
needs_mupdf = unittest.skipIf(MUPDF is None, "needs mutool")

#: How late a kill or an end may come past the moment a row expects it (s).
SLACK = 1.0
#: What a J10 forward step inside a planted spin may take off it (s): one
#: reading's cap (tests/planted_spin.py).
STEP_COST = planted_spin.READING_CAP_MS / 1e3


def filler(n):
    """A planted line of `n` - 1 dashes, which no reader parses: it moves
    where mutool's 4,096-byte blocks end in the lines after it."""
    return 'print(Array(%d).join("-"));' % n


@contextlib.contextmanager
def planted(timeout=None, grace=None, **spins):
    """The flush script with a spin at each named point (ms) -- or the JS
    given as a string -- and the two bounds lowered, for the length of the
    block."""
    script = R._FLUSH_JS
    for point, ms in spins.items():
        mark = "/*SPIN %s*/" % point
        assert script.count(mark) == 1, mark
        script = script.replace(mark, ms if isinstance(ms, str) else spin(ms))
    with contextlib.ExitStack() as stack:
        stack.enter_context(mock.patch.object(R, "_FLUSH_JS", script))
        if timeout is not None:
            stack.enter_context(mock.patch.object(
                savenet, "FLUSH_TIMEOUT", timeout))
        if grace is not None:
            stack.enter_context(mock.patch.object(
                savenet, "FLUSH_GRACE", grace))
        yield


class Runs:
    """R.run, recording each run's stdout and how long it took."""

    def __init__(self):
        self.real = R.run
        self.seen = []

    def __call__(self, argv, timeout=120, until_eof=False, grace=None):
        start = time.monotonic()
        rc, out, err = self.real(argv, timeout, until_eof, grace)
        self.seen.append((argv, out, err, time.monotonic() - start))
        return rc, out, err


def note(page, text, y=100.0):
    return PageAnnotation(page, "Text", [(100.0, y, 118.0, y + 18.0)], text,
                          (1.0, 1.0, 0.0))


@needs_mupdf
class _Flushes(unittest.TestCase):

    BIG = None

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="pdfpane timed save ")
        cls.BIG = big_pdf(os.path.join(cls.dir, "the 20,000 pages.pdf"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, True)

    def setUp(self):
        self.runs = Runs()
        patcher = mock.patch.object(R, "run", self.runs)
        patcher.start()
        self.addCleanup(patcher.stop)

    def copy(self, source=None, name="a case.pdf"):
        folder = tempfile.mkdtemp(dir=self.dir)
        path = os.path.join(folder, name)
        shutil.copy(source or self.BIG, path)
        return path

    @staticmethod
    def read(path):
        with open(path, "rb") as f:
            return f.read()

    def notes(self, path):
        return sorted(a.contents for a in MUPDF.annotations(path)
                      if a.kind == "Text")

    def flush(self, path, *args, **kwargs):
        """apply_annotations, quiet, and how long it took."""
        start = time.monotonic()
        with contextlib.redirect_stdout(io.StringIO()):
            done = MUPDF.apply_annotations(path, *args, **kwargs)
        return done, time.monotonic() - start

    def flush_out(self):
        """The flush run's stdout (the first run of the row)."""
        return self.runs.seen[0][1]


class TestTheReportGetsOut(_Flushes):
    """t1-t3 (R-A): the padded report, and the walk on the spec's pages."""

    def test_t1_a_kill_inside_the_walk(self):
        """t1: 30 notes, the kill inside the walk (planted long): SAVED and
        the 30 ADDED lines are delivered, and the flush is reported from
        them -- every note booked, with its record. Revert: the pads
        removed -- SAVED stays in mutool's buffer, and the run raises
        TimedOut (the Viewer's "cannot tell")."""
        path = self.copy()
        notes = [note(i * 600, "note %d" % i) for i in range(30)]
        with planted(timeout=2, walk=1500):
            done, took = self.flush(path, additions=notes)
        self.assertTrue(R.timed_out(self.runs.seen[0][2]))
        self.assertLess(took, 2 + SLACK + 2 + SLACK)
        self.assertEqual(sorted(done.added), list(range(30)))
        by_obj = {r.obj: r for r in done.records}
        self.assertEqual(sorted(by_obj[done.added[i]].contents
                                for i in range(30)),
                         sorted(n.contents for n in notes))
        self.assertEqual(self.notes(path), sorted(n.contents for n in notes))

    def test_t2_the_pad_is_built_once_by_join(self):
        """t2: every pad is Array(n + 1).join(" "), the 8,192-space one
        builds in at most 5 ms in mutool; no += loop builds one. Revert: a
        += loop (25-33 ms for 8,192 in MuJS, RIG-a(4))."""
        pads = re.findall(r"Array\((\d+)\)\.join\(\" \"\)", R._FLUSH_JS)
        self.assertEqual(pads, ["8193"])
        self.assertNotRegex(R._FLUSH_JS, r"PAD\s*\+=")
        self.assertEqual(R._FLUSH_JS.count("print(PAD);"), 3)
        build = R._FLUSH_JS[R._FLUSH_JS.index("var PAD"):]
        build = build[:build.index("\n")]
        probe = os.path.join(self.dir, "pad.js")
        with open(probe, "w") as f:
            f.write("%svar took = stopwatch();\n%s\nprint(took() + \" \" "
                    "+ PAD.length);\n" % (R._FORWARD_TIME_JS, build))
        out = subprocess.run(MUPDF.argv("mutool", "run", probe),
                             capture_output=True, timeout=60).stdout.split()
        self.assertEqual(out[1], b"8192")
        self.assertLessEqual(int(out[0]), 5)

    def test_t3_the_walk_is_the_specs_pages(self):
        """t3: the walk after the save visits the spec's pages and no
        other: its WALKED lines are the additions' and the edit's pages,
        and the pages the tab's read has the edited object on (M8). Revert:
        the full walk (20,000 WALKED lines)."""
        path = self.copy()
        done, _took = self.flush(path, additions=[note(5, "five"),
                                                  note(19999, "last")])
        edited = [a for a in MUPDF.annotations(path) if a.contents == "five"]
        self.runs.seen[:] = []
        done, _took = self.flush(
            path, edits=[(edited[0], "five, edited", "five")],
            additions=[note(100, "hundred")],
            read_pages={edited[0].obj: [5, 7000]})
        walked = re.findall(r"\nWALKED\t(\d+)", self.flush_out())
        self.assertEqual(sorted(int(p) for p in walked), [5, 100, 7000])
        self.assertEqual(done.changed, {0})
        self.assertEqual(sorted(r.contents for r in done.records),
                         ["five, edited", "hundred"])


class TestACutReport(_Flushes):
    """t4 and t15 (R-B): a report the timeout cut after SAVED."""

    def cut_run(self, path, count=6):
        """`count` notes on one page, a planted filler line before SAVED
        (3,204 dashes) that puts a block's end inside a record of the walk,
        and a spin after the page's records: the kill comes inside it, the
        cut falling inside a note's text (measured: the bytes before the
        cut fix its place). Few notes: mutool 1.23.10 died of SIGSEGV in
        the walk after 30 notes on one page when the script's path was long
        (10 did not; measured 2026-11-19), while the walk left its Page
        unheld (held since 2026-11-25, savenet_probe 1506)."""
        notes = [note(0, "note %d %s" % (i, "x" * 62), 100.0 + 2 * i)
                 for i in range(count)]
        with planted(timeout=1.5, saved=filler(3205), walk=3000):
            done, took = self.flush(path, additions=notes)
        return notes, done, took

    def test_t4_the_last_record_line_cut(self):
        """t4: the walk planted long after many records: the kill cuts the
        last line that came; it is dropped, never parsed as a record, and
        every note whose record did not come whole is read again on its
        page -- each booked with its own text. Revert: the cut line kept
        (its record parsed from the cut text)."""
        path = self.copy(VERIFY)
        notes, done, _took = self.cut_run(path)
        out = self.flush_out()
        err = self.runs.seen[0][2]
        self.assertTrue(R.timed_out(err))
        self.assertFalse(out.endswith("\n"), "the row needs a cut line")
        self.assertIn("\nSAVED\n", out)
        texts = {n.contents for n in notes}
        reported = R._parse_marks(R._report_lines(out, R.timed_out(err)))
        self.assertTrue(reported, "the row needs records in the report")
        self.assertLess(len(reported), len(notes))
        self.assertEqual([r.contents for r in reported
                          if r.contents not in texts], [])
        # The one read again: the cut records AND the lost SNAPs (the better
        # undo's R-B) in one run, not one each.
        self.assertEqual(len(self.runs.seen), 2)
        self.assertEqual(sorted(done.snaps), sorted(done.added.values()))
        by_obj = {r.obj: r.contents for r in done.records}
        self.assertEqual(sorted(by_obj[done.added[i]]
                                for i in range(len(notes))), sorted(texts))

    def test_t4_a_failed_read_books_nothing_cut(self):
        """t4 (b): the read again fails: the cut notes have no record (the
        booking takes them into neither `made` nor `booked`), the whole
        ones keep theirs; nothing raises -- the save was made."""
        path = self.copy(VERIFY)
        with mock.patch.object(R.MuPdfBackend, "_records_on",
                               lambda *a, **k: None):
            notes, done, _took = self.cut_run(path)
        self.assertEqual(len(done.added), len(notes))
        booked = {r.obj for r in done.records}
        self.assertTrue(booked and len(booked) < len(notes), booked)
        texts = {n.contents for n in notes}
        self.assertTrue(all(r.contents in texts for r in done.records))

    def test_a_crash_after_saved_is_a_cut_report(self):
        """R-B for a run that died after SAVED -- mutool 1.23.10 did, of
        SIGSEGV, in the walk after many long notes on one page while the
        walk left its Page unheld (held since 2026-11-25): SAVED and
        the op lines are believed, the cut line dropped, the records read
        again. Here a wrapper kills mutool with SIGSEGV inside the planted
        walk."""
        real = MUPDF.tools["mutool"].argv[-1]
        wrapper = os.path.join(self.dir, "crashing mutool.sh")
        with open(wrapper, "w") as f:
            f.write('#!/bin/sh\n"%s" "$@" &\npid=$!\nsleep 1.5\n'
                    'kill -SEGV $pid\nwait $pid\nexit $?\n' % real)
        os.chmod(wrapper, 0o755)
        crashing = R.MuPdfBackend({"mutool": R.ToolSpec(
            "mutool", [wrapper], "native", MUPDF.tools["mutool"].version)})
        path = self.copy(VERIFY)
        notes = [note(i // 6, "crash %d %s" % (i, "x" * 30), 100.0 + 2 * i)
                 for i in range(30)]
        with planted(walk=6000), contextlib.redirect_stdout(io.StringIO()):
            done = crashing.apply_annotations(path, additions=notes)
        _argv, out, err, _took = self.runs.seen[0]
        self.assertFalse(R.timed_out(err))
        self.assertIn("\nSAVED\n", out)
        self.assertEqual(len(done.added), 30)
        # The one read again: records and lost SNAPs in one run.
        self.assertEqual(len(self.runs.seen), 2)
        self.assertEqual(sorted(done.snaps), sorted(done.added.values()))
        self.assertEqual(sorted(r.contents for r in done.records),
                         sorted(n.contents for n in notes))

    def test_t15_the_grace_ends_at_saved(self):
        """t15: a spin before saveIncremental past the deadline, then a long
        planted walk: the kill comes right after SAVED -- the run takes
        about the deadline plus the spin, not the walk too -- and the cut
        report is booked (R-B). Revert: the grace waiting for the run's
        end."""
        path = self.copy()
        notes = [note(i * 700, "n%d" % i) for i in range(3)]
        with planted(timeout=1.5, grace=8, saving=3000, walk=6000):
            done, took = self.flush(path, additions=notes)
        run_took = self.runs.seen[0][3]
        self.assertGreater(run_took, 3.0 - STEP_COST)
        self.assertLess(run_took, 3.0 + 2 * SLACK)
        self.assertEqual(sorted(done.added), [0, 1, 2])
        self.assertEqual(sorted(r.contents for r in done.records),
                         ["n0", "n1", "n2"])
        self.assertEqual(self.notes(path), ["n0", "n1", "n2"])


class TestTheGrace(_Flushes):
    """t5-t7 (R-C): the deadline, and the bounded wait while appending."""

    def test_t5_saved_arrives_in_the_grace(self):
        """t5: a spin between SAVING and saveIncremental longer than
        FLUSH_TIMEOUT, shorter than it plus FLUSH_GRACE: SAVED arrives in
        the grace, and the flush is reported. Revert: no grace (the kill
        at the deadline: TimedOut, the file unchanged)."""
        path = self.copy()
        with planted(timeout=1.5, grace=5, saving=3000):
            done, took = self.flush(path, additions=[note(3, "graced")])
        self.assertEqual(sorted(done.added), [0])
        self.assertEqual([r.contents for r in done.records], ["graced"])
        self.assertGreater(took, 3.0 - STEP_COST)
        self.assertEqual(self.notes(path), ["graced"])

    def test_t6_the_grace_runs_out(self):
        """t6: the spin longer than both: killed at the grace's end, with
        the file unchanged, and TimedOut. Revert: no kill at the grace's
        end."""
        path = self.copy()
        before = self.read(path)
        with planted(timeout=1.5, grace=2, saving=8000):
            with self.assertRaises(R.TimedOut) as raised:
                self.flush(path, additions=[note(3, "too late")])
        took = self.runs.seen[0][3]
        self.assertGreater(took, 3.5)
        self.assertLess(took, 3.5 + SLACK)
        self.assertFalse(raised.exception.nothing_written)
        self.assertEqual(self.read(path), before)

    def test_t7_no_grace_without_saving(self):
        """t7: a spin in the ops longer than FLUSH_TIMEOUT: no SAVING, so
        the kill comes AT the deadline, with no grace; TimedOut. Revert:
        the grace without SAVING."""
        path = self.copy()
        before = self.read(path)
        with planted(timeout=1.5, grace=4, ops=8000):
            with self.assertRaises(R.TimedOut):
                self.flush(path, additions=[note(3, "never")])
        took = self.runs.seen[0][3]
        self.assertLess(took, 1.5 + SLACK)
        self.assertEqual(self.read(path), before)

    def test_t11_another_failure_is_not_a_timeout(self):
        """t11: a run that fails with no SAVED for another reason than its
        timeout (mutool: "Can't do incremental writes on a repaired file")
        raises a RendererError, never TimedOut -- here mutool's refusal
        of a file it had to repair, RepairedFile, whose `save_cause` is
        "repaired" (EOF 3.1). Revert: TimedOut for any run with no
        SAVED."""
        path = self.copy(VERIFY)
        data = self.read(path)
        found = re.compile(rb"startxref\s*(\d+)").search(
            data, data.rfind(b"startxref"))
        with open(path, "wb") as f:
            f.write(data[:found.start(1)] + b"9" * len(found.group(1))
                    + data[found.end(1):])
        with self.assertRaises(R.RendererError) as raised:
            self.flush(path, additions=[note(0, "repaired")])
        self.assertNotIsInstance(raised.exception, R.TimedOut)
        self.assertEqual(getattr(raised.exception, "save_cause", None),
                         "repaired")
        self.assertIn("Can't do incremental writes on a repaired file",
                      str(raised.exception))


class TestTheLiveReader(unittest.TestCase):
    """t14 ([A4] class 1): the runner reads a tool's output as it comes;
    stdout_whole() is true only at its end; a large render is the bytes
    a plain read gives."""

    @needs_mupdf
    def test_t14_saving_is_seen_while_the_run_spins(self):
        """t14: a script that prints SAVING and the pad, then spins: at
        +1 s the snapshot holds SAVING and stdout_whole() is False; at the
        end it is True, and the output whole. Reverts: one blocking read
        (nothing visible before the end); stdout_whole() as "some bytes
        came" (True mid-stream)."""
        folder = tempfile.mkdtemp(prefix="pdfpane live ")
        self.addCleanup(shutil.rmtree, folder, True)
        script = os.path.join(folder, "saving.js")
        with open(script, "w") as f:
            f.write('var PAD = Array(8193).join(" ");\nprint("SIZE\\t1");\n'
                    'print(PAD);\nprint("SAVING");\nprint(PAD);\n%s\n'
                    'print("SAVED");\n' % spin(2500))
        started = R._Started(MUPDF.argv("mutool", "run", script))
        time.sleep(1.0)
        now = started.stdout_now()
        whole_mid = started.stdout_whole()
        rc, out, _err, how, _stuck = started.collect(30)
        self.assertRegex(now, rb"\nSAVING\n")
        self.assertTrue(R._appending(now))
        self.assertFalse(whole_mid)
        self.assertTrue(started.stdout_whole())
        self.assertEqual((rc, how), (0, None))
        self.assertTrue(out.endswith(b"SAVED\n"))
        self.assertFalse(R._appending(out))

    @needs_mupdf
    def test_t14_a_large_render_is_unchanged(self):
        """t14: a 1,600-px render read by the live reader is byte for byte
        what a plain read of the same command gives (master's reader was
        one read to the end)."""
        argv = MUPDF.argv("mutool", "draw", "-q", "-F", "png", "-o", "-",
                          "-w", "1600",
                          os.path.join(FIXTURES, "rotated-and-large.pdf"), "1")
        rc, live, _err = R.run_bytes(argv, timeout=60)
        plain = subprocess.run(argv, capture_output=True, timeout=60).stdout
        self.assertEqual(rc, 0)
        self.assertGreater(len(live), 1 << 17)        # many reads' worth
        self.assertTrue(live.startswith(b"\x89PNG"))
        self.assertEqual(live, plain)

    def test_the_whole_line_match(self):
        """SAVING and SAVED match as whole lines only, "\\r\\n" too (a
        native mutool.exe in text mode), anywhere in the stream."""
        self.assertTrue(R._appending(b"SIZE\t1\n" + b" " * 8192
                                     + b"\nSAVING\r\n"))
        self.assertTrue(R._appending(b"SAVING\n"))
        self.assertFalse(R._appending(b"SIZE\t1\nSAVING"))     # not whole
        self.assertFalse(R._appending(b"\nSAVING\nx\nSAVED\r\n"))
        self.assertTrue(R._appending(b"\nSAVING\nSAVEDX\n"))
        self.assertFalse(R._appending(b"\nNOT SAVING\n"))


class TestThePlantedSpin(unittest.TestCase):
    """The rows' spin (tests/planted_spin.py) under a J10 step of the clock:
    a scripted step 200 ms into a 1,000 ms spin, each direction, moves the
    run's real length by at most a reading's cap. Revert: the cap off
    (READING_CAP_MS huge: the forward steps counted in full) -- the forward
    row ends after ~0.2 s."""

    def run_spin(self, js):
        """How long mutool runs `js` (s, monotonic)."""
        folder = tempfile.mkdtemp(prefix="pdfpane spin ")
        self.addCleanup(shutil.rmtree, folder, True)
        script = os.path.join(folder, "spin.js")
        with open(script, "w") as f:
            f.write(js + '\nprint("done");\n')
        start = time.monotonic()
        done = subprocess.run(MUPDF.argv("mutool", "run", script),
                              capture_output=True, timeout=60)
        took = time.monotonic() - start
        self.assertEqual((done.returncode, done.stdout.strip()), (0, b"done"),
                         done.stderr)
        return took

    def assertHeld(self, took):
        """The run held its 1,000 ms: no more skipped than the cap of the
        one reading the step falls in (50 ms) and then some, and no more
        than SLACK past it. A fixed bound, not one read from the cap: the
        revert's cap would excuse anything."""
        self.assertGreater(took, 0.9)
        self.assertLess(took, 1.0 + SLACK)

    @needs_mupdf
    def test_a_forward_step_ends_no_spin_early(self):
        self.assertHeld(self.run_spin(spin(1000, step=(200, 2900))))

    @needs_mupdf
    def test_a_backward_step_stretches_no_spin(self):
        self.assertHeld(self.run_spin(spin(1000, step=(200, -2900))))

    @needs_mupdf
    def test_no_step_holds_the_time_asked(self):
        self.assertHeld(self.run_spin(spin(1000)))

    def test_the_review_hook_scripts_every_spin(self):
        """PDFPANE_SPIN_STEP is `step` for every spin made while it is set
        (how a review injects a step into the rows' spins)."""
        with mock.patch.dict(os.environ, {"PDFPANE_SPIN_STEP": "200:2900"}):
            self.assertEqual(spin(6000), spin(6000, step=(200, 2900)))
        with mock.patch.dict(os.environ, {"PDFPANE_SPIN_STEP": ""}):
            self.assertNotIn("T0 >=", spin(6000))

    def test_a_spin_says_var_spun_once(self):
        """savenet_probe's row 1510 counts the spins planted in a script by
        "var spun"."""
        self.assertEqual(spin(10).count("var spun"), 1)
        self.assertEqual(spin(10, step=(1, 1)).count("var spun"), 1)


class TestTheGraceInTheRunner(unittest.TestCase):
    """The grace in _Started.collect itself, on a plain Python tool: it
    waits only while `appending` says so of the output so far, ends the
    moment that turns, and never outlasts its seconds."""

    TOOL = (r"import sys, time" "\n"
            r"sys.stdout.write('SAVING\n'); sys.stdout.flush()" "\n"
            r"time.sleep(%s)" "\n"
            r"sys.stdout.write(%r); sys.stdout.flush()" "\n"
            r"time.sleep(%s)" "\n")

    def collect(self, save, walk, timeout=0.5, grace=3.0, appending=None,
                saved="SAVED\n"):
        started = R._Started([sys.executable, "-c",
                              self.TOOL % (save, saved, walk)])
        start = time.monotonic()
        value = started.collect(timeout, grace=(grace,
                                                appending or R._appending))
        return value, time.monotonic() - start

    def test_saved_in_the_grace_ends_it(self):
        (rc, out, _err, how, _stuck), took = self.collect(1.5, 10)
        self.assertEqual((rc, how), (-1, "timeout"))
        self.assertIn(b"SAVED\n", out)
        self.assertGreater(took, 1.5)
        self.assertLess(took, 1.5 + SLACK)

    def test_an_end_in_the_grace_is_an_end(self):
        (rc, out, _err, how, _stuck), took = self.collect(1.0, 0, saved="")
        self.assertEqual((rc, how), (0, None))
        self.assertEqual(out, b"SAVING\n")
        self.assertLess(took, 1.0 + SLACK)

    def test_the_grace_is_bounded(self):
        (_rc, out, _err, how, _stuck), took = self.collect(20, 0, grace=1.5)
        self.assertEqual(how, "timeout")
        self.assertNotIn(b"SAVED", out)
        self.assertLess(took, 0.5 + 1.5 + SLACK)
        self.assertGreater(took, 0.5 + 1.5 - 0.1)

    def test_no_grace_when_not_appending(self):
        (_rc, _out, _err, how, _stuck), took = self.collect(
            20, 0, grace=5, appending=lambda out: False)
        self.assertEqual(how, "timeout")
        self.assertLess(took, 0.5 + SLACK)

    def test_a_stop_in_the_grace(self):
        started = R._Started([sys.executable, "-c",
                              self.TOOL % (20, "SAVED\n", 0)])
        threading.Timer(1.0, started.stop).start()
        start = time.monotonic()
        _rc, _out, _err, how, _stuck = started.collect(
            0.5, grace=(10, R._appending))
        self.assertEqual(how, "stopped")
        self.assertLess(time.monotonic() - start, 1.0 + SLACK)


if __name__ == "__main__":
    unittest.main()

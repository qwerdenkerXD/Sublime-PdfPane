"""Killable runs: no wait without a bound, and a kill of wsl.exe ends its tree.

The bug (J10): a kill of wsl.exe inside its start-up left a helper alive
with a dead parent, holding our inherited pipes, and the run then waited for
that pipe with no bound -- for good, on copy-image's text worker. Here the
holder is a `python3 -c` child's grandchild that keeps stdout and stderr;
each writes its pid to a file, and every test ends it by that pid.

The Windows half -- CREATE_SUSPENDED, the job, TerminateJobObject -- cannot
run here. Its order and its failures are checked against the real _JobApi
over a fake kernel32 and ntdll and a fake Popen; whether wsl.exe's tree
really lands in the job is the rig's (killable/design.md, R0 and R1).

Rows H1-H13 of killable/design.md section 8; H10 and H12 are in
test_wiring.py. Rows G1-G6 are the exit's start gate (E1, PLAN's "Sublime's
exit"): no wsl.exe left suspended when the plugin host dies at the exit;
W1 is test_wiring's TestTheExitHook, X9-X9c tools/harness/exit_probe.py.
The Windows fakes are tests/windows_fakes.py, shared with exit_probe.
"""

import contextlib
import ctypes
import io
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

CORE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))), "core")
sys.path.insert(0, CORE)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Before renderer is imported, and whether or not tests/run.py runs this
# module: no row here may run a real login shell (LS-guard).
import clipboard_guard_arm  # noqa: E402
clipboard_guard_arm.arm()

import renderer as R  # noqa: E402
import windows_fakes  # noqa: E402
from windows_fakes import (JOB, FakeDLL, FakePopen,  # noqa: E402
                           _Calls, fake_subprocess)

#: The grace the tests run with, so that a bounded give-up is quick to see.
GRACE = 0.5
#: What a loaded machine may add to any bound measured here.
SLACK = 1.5

# A tool that starts a holder of its output and then sleeps. argv: the
# folder for the pid files, "setsid" (the holder leaves the group: nothing
# a kill of ours reaches), "group" (it stays in it) or "none" (no holder),
# and how long the holder holds.
HOLDING = r'''
import os, sys, time
folder, mode, hold = sys.argv[1], sys.argv[2], float(sys.argv[3])

def mark(name):
    path = os.path.join(folder, name)
    with open(path + ".tmp", "w") as f:
        f.write(str(os.getpid()))
    os.rename(path + ".tmp", path)

mark("parent.pid")
if mode != "none" and os.fork() == 0:
    if mode == "setsid":
        os.setsid()
    mark("holder.pid")
    time.sleep(hold)
    os._exit(0)
time.sleep(60)
'''

# A wrapper whose grandchild appends to a file past the run's timeout: 20
# writes of 1000 bytes, 0.1 s apart, then "END" (design 4.5, A11).
APPENDING = r'''
import os, sys, time
folder, target = sys.argv[1], sys.argv[2]
with open(os.path.join(folder, "parent.pid"), "w") as f:
    f.write(str(os.getpid()))
if os.fork() == 0:
    with open(os.path.join(folder, "holder.pid"), "w") as f:
        f.write(str(os.getpid()))
    out = open(target, "ab")
    for i in range(20):
        out.write(b"x" * 1000)
        out.flush()
        time.sleep(0.1)
    out.write(b"END")
    out.close()
    os._exit(0)
time.sleep(60)
'''


def alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:                        # a zombie is not alive
        with open("/proc/%d/stat" % pid) as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return True


def bounded(fn, deadline):
    """fn() on a daemon thread, joined for `deadline` s: (returned, what it
    returned or raised, seconds taken)."""
    box = {}

    def go():
        start = time.monotonic()
        try:
            box["value"] = fn()
        except BaseException as e:
            box["value"] = e
        box["took"] = time.monotonic() - start
    thread = threading.Thread(target=go, daemon=True)
    thread.start()
    thread.join(deadline)
    return (not thread.is_alive(), box.get("value"),
            box.get("took", float("inf")))


class _Processes(unittest.TestCase):
    """Real children: each writes its pids into self.dir, and every one is
    killed by pid at the end of the test."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="killable-test-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.addCleanup(self.end_children)
        grace = R.STOP_GRACE
        R.STOP_GRACE = GRACE
        self.addCleanup(setattr, R, "STOP_GRACE", grace)

    def pid(self, name, wait=5.0):
        path = os.path.join(self.dir, name)
        end = time.monotonic() + wait
        while time.monotonic() < end:
            try:
                with open(path) as f:
                    return int(f.read())
            except (OSError, ValueError):
                time.sleep(0.01)
        self.fail("no %s within %g s" % (name, wait))

    def end_children(self):
        for name in ("holder.pid", "parent.pid"):
            try:
                with open(os.path.join(self.dir, name)) as f:
                    os.kill(int(f.read()), signal.SIGKILL)
            except (OSError, ValueError):
                pass

    def holding(self, mode, hold=30.0):
        return [sys.executable, "-c", HOLDING, self.dir, mode, str(hold)]

    def said(self, fn):
        """fn() with its console lines: (value, printed text)."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            value = fn()
        return value, out.getvalue()


class TestABoundedTimeout(_Processes):
    """H1: a holder that left the group outlives the kill; the run still
    gives up within its timeout plus the grace, and says which tool."""

    def check(self, call):
        timeout = 1.5
        done, value, took = bounded(lambda: self.said(
            lambda: call(self.holding("setsid"), timeout)),
            timeout + GRACE + SLACK + 5)
        self.assertTrue(done, "the run never returned")
        (rc, out, err), printed = value
        self.assertLess(took, timeout + GRACE + SLACK, took)
        self.assertGreaterEqual(took, timeout)
        self.assertEqual(rc, -1)
        self.assertFalse(out)
        self.assertTrue(R.timed_out(err), err)
        self.assertTrue(alive(self.pid("holder.pid")),
                        "the test needs a holder that outlived the kill")
        self.assertIn("(pid %d) was stopped, but something it started still "
                      "holds its output" % self.pid("parent.pid"), printed)
        self.assertEqual(printed.count("PdfPane:"), 1, printed)

    def test_run_bytes(self):
        self.check(lambda argv, timeout: R.run_bytes(argv, timeout))

    def test_run(self):
        self.check(lambda argv, timeout: R.run(argv, timeout))

    def test_a_killable_runner(self):
        self.check(lambda argv, timeout: R.KillableRunner().run(argv,
                                                                timeout))


class TestOnlyTheStartedProcessIsKilled(_Processes):
    """H2: natively the kill is what it was, the process PdfPane started: a
    wrapper's grandchild in its group outlives it, and the run returns
    within the grace, saying so."""

    def test_the_grandchild_survives_and_the_wait_is_bounded(self):
        timeout = 1.0
        done, value, took = bounded(lambda: self.said(
            lambda: R.run_bytes(self.holding("group"), timeout)),
            timeout + GRACE + SLACK + 5)
        self.assertTrue(done, "the run never returned")
        (rc, _out, err), printed = value
        self.assertTrue(R.timed_out(err), err)
        self.assertLess(took, timeout + GRACE + SLACK, took)
        self.assertFalse(alive(self.pid("parent.pid")))
        self.assertTrue(alive(self.pid("holder.pid")),
                        "a grandchild was killed: the kill reached the group")
        self.assertIn("still holds its output", printed)


class TestACancelWakesTheWaiter(_Processes):
    """H3: kill_all() ends a run at once -- PrintCancelled within the grace
    of the kill, not at the 120 s timeout -- even while a holder that left
    the group keeps the output open."""

    def test_a_cancel_with_an_escaped_holder(self):
        runner = R.KillableRunner()
        argv = self.holding("setsid")
        result = {}

        def go():
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    result["value"] = runner.run(argv, timeout=120)
            except BaseException as e:
                result["value"] = e
            result["at"] = time.monotonic()
        thread = threading.Thread(target=go, daemon=True)
        thread.start()
        self.pid("holder.pid")
        runner.cancel()
        start = time.monotonic()
        runner.kill_all(wait=0)
        self.assertLess(time.monotonic() - start, 0.5,
                        "kill_all(0) waited")
        thread.join(GRACE + SLACK + 5)
        self.assertFalse(thread.is_alive(), "the cancel never ended the run")
        self.assertIsInstance(result["value"], R.PrintCancelled)
        self.assertLess(result["at"] - start, GRACE + SLACK)

    def test_kill_all_waits_for_the_run_to_return(self):
        """kill_all(wait) returns once the run has returned (its `finished`),
        not when the process is reaped on the canceller's thread."""
        runner = R.KillableRunner()
        argv = self.holding("none")
        result = {}

        def go():
            try:
                result["value"] = runner.run(argv, timeout=120)
            except BaseException as e:
                result["value"] = e
        thread = threading.Thread(target=go, daemon=True)
        thread.start()
        parent = self.pid("parent.pid")
        runner.cancel()
        start = time.monotonic()
        runner.kill_all(wait=5)
        self.assertLess(time.monotonic() - start, GRACE + SLACK)
        self.assertFalse(alive(parent), "kill_all returned before the run")
        thread.join(5)
        self.assertIsInstance(result.get("value"), R.PrintCancelled)
        self.assertEqual(runner.procs, [])


class TestTheScanIsStoppedToo(_Processes):
    """B1 (killable/design.md, on branch copy-image after its rebase): the
    picture scan runs on the same runner, so a cancel of a scan whose output
    a holder keeps open answers Stopped(CANCEL) within the grace, as H3's
    PrintCancelled does -- never the 120 s timeout."""

    def test_a_stuck_scan_cancelled(self):
        import pictures
        backend = R.MuPdfBackend({"mutool": R.ToolSpec(
            "mutool", self.holding("setsid"), "native", "1.23.10")})
        runner = R.KillableRunner()
        pdf = os.path.join(self.dir, "any.pdf")
        result = {}

        def go():
            with contextlib.redirect_stdout(io.StringIO()):
                result["value"] = backend.pictures(pdf, [1, 2], runner=runner)
            result["at"] = time.monotonic()
        thread = threading.Thread(target=go, daemon=True)
        thread.start()
        self.pid("holder.pid")
        runner.cancel()
        start = time.monotonic()
        runner.kill_all(wait=0)
        thread.join(GRACE + SLACK + 5)
        self.assertFalse(thread.is_alive(), "the cancel never ended the scan")
        found = result["value"]
        self.assertIsInstance(found, pictures.Stopped)
        self.assertEqual(found.kind, pictures.Stopped.CANCEL)
        self.assertLess(result["at"] - start, GRACE + SLACK)


class TestTheNormalPath(_Processes):
    """H4: what a run gives back is unchanged -- 5 MB of stdout and 1 MB of
    stderr, exact, and the exit status."""

    def test_big_output_both_pipes(self):
        argv = [sys.executable, "-c",
                "import sys\n"
                "sys.stdout.buffer.write(b'a' * 5000000)\n"
                "sys.stdout.flush()\n"
                "sys.stderr.buffer.write(b'e' * 1000000)\n"
                "sys.exit(3)\n"]
        done, value, _took = bounded(lambda: R.run_bytes(argv, timeout=20),
                                     30)
        self.assertTrue(done)
        rc, out, err = value
        self.assertEqual(rc, 3)
        self.assertTrue(out == b"a" * 5000000, len(out))
        self.assertTrue(err == "e" * 1000000, len(err))

    def test_a_quick_tool(self):
        self.assertEqual(R.run([sys.executable, "-c", "print('hi')"]),
                         (0, "hi\n", ""))

    def test_a_tool_that_will_not_start(self):
        rc, out, err = R.run_bytes(["/nonexistent/pdfpane-no-such-tool"])
        self.assertEqual((rc, out), (-1, b""))
        self.assertTrue(err.startswith("FileNotFoundError: "), err)


class TestATimeoutIsNeverNone(_Processes):
    """H5: a plain sleeper times out at its timeout, dead and reaped, rc -1;
    and one that closed its output but outlived its timeout is a timeout
    too, never an rc of None (A8)."""

    def test_a_sleeper(self):
        started = R._Started(["sleep", "5"])
        start = time.monotonic()
        rc, out, err, how, stuck = started.collect(0.3)
        took = time.monotonic() - start
        self.assertEqual((rc, out, err, how, stuck),
                         (-1, b"", b"", "timeout", False))
        self.assertLess(took, 0.3 + SLACK)
        self.assertIsNotNone(started.p.returncode, "not reaped")
        self.assertFalse(alive(started.p.pid))

    def test_output_closed_but_still_running(self):
        started = R._Started([sys.executable, "-c",
                              "import os, time\nos.close(1)\nos.close(2)\n"
                              "time.sleep(30)\n"])
        start = time.monotonic()
        rc, _out, _err, how, stuck = started.collect(0.5)
        self.assertEqual((rc, how, stuck), (-1, "timeout", False))
        self.assertLess(time.monotonic() - start, 0.5 + GRACE + SLACK)
        self.assertIsNotNone(started.p.returncode, "not reaped")

    def test_through_run_bytes(self):
        rc, out, err = R.run_bytes(["sleep", "5"], timeout=0.3)
        self.assertEqual((rc, out), (-1, b""))
        self.assertEqual(err, "TIMED OUT after 0.3s: sleep")


# ------------------------------------------------- Windows, faked headless

def job_api(calls, **answers):
    """The real _JobApi (this file's renderer) over a fake kernel32 and
    ntdll."""
    return windows_fakes.job_api(R, calls, **answers)


class _Windows(unittest.TestCase):
    """_Started as on Windows: _ON_WINDOWS, a _JobApi over fake DLLs, and a
    fake Popen, all in one call log."""

    def setUp(self):
        self.calls = _Calls()
        self.eof = threading.Event()
        self.exits = threading.Event()
        self.addCleanup(self.eof.set)
        self.addCleanup(self.exits.set)
        self.popen = {}
        for name, value in (("_ON_WINDOWS", True), ("STOP_GRACE", GRACE)):
            self.addCleanup(setattr, R, name, getattr(R, name))
            setattr(R, name, value)
        self.addCleanup(setattr, R, "_JOBS", R._JOBS)
        R._JOBS = job_api(self.calls)
        self.addCleanup(setattr, R, "subprocess", R.subprocess)
        R.subprocess = fake_subprocess(self.make_popen)

    def make_popen(self, argv, **kw):
        options = dict(eof=self.eof, exits=self.exits)
        options.update(self.popen)
        options.update(kw)
        return FakePopen(self.calls, argv, **options)

    def jobs(self, **answers):
        R._JOBS = job_api(self.calls, **answers)

    def started(self, argv=("wsl.exe", "-e", "mutool")):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            started = R._Started(list(argv))
        return started, out.getvalue()

    def finish(self):
        self.exits.set()
        self.eof.set()


class TestTheWindowsSequence(_Windows):
    """H7: wsl.exe is created suspended, put in its job and only then let
    run; nothing else gets a job; every failure of the job API leaves the
    launch honest and the run bounded."""

    def test_wsl_exe_is_suspended_assigned_then_resumed(self):
        started, said = self.started()
        self.assertEqual(said, "")
        popen = self.calls[1]
        self.assertEqual(self.calls.names(),
                         ["CreateJobObjectW", "Popen",
                          "AssignProcessToJobObject", "NtResumeProcess"])
        self.assertTrue(popen[2] & R.CREATE_SUSPENDED, popen)
        self.assertEqual(self.calls[2][1:], (JOB, started.p._handle))
        self.assertEqual(self.calls[3][1:], (started.p._handle,))
        self.assertEqual(started.job, JOB)
        self.finish()
        rc, out, _err, how, stuck = started.collect(5)
        self.assertEqual((rc, out, how, stuck), (0, b"out", None, False))
        # A normal end: the job is closed, its members left to end alone.
        self.assertEqual(self.calls.names()[4:], ["CloseHandle"])

    def test_only_the_basename_decides(self):
        for argv0 in (r"C:\Windows\System32\wsl.exe",
                      r"C:\Program Files\WSL\wsl.exe",
                      r"C:\Users\x\AppData\Local\Microsoft\WindowsApps"
                      r"\WSL.EXE", "/mnt/c/Windows/System32/wsl.exe"):
            del self.calls[:]
            started, _said = self.started([argv0, "-e", "true"])
            self.assertEqual(started.job, JOB, argv0)
            self.assertTrue(self.calls[1][2] & R.CREATE_SUSPENDED, argv0)
            started.closed = True

    def test_a_native_tool_has_no_job(self):
        for argv0 in ("mutool", r"C:\Program Files\MuPDF\mutool.exe",
                      r"C:\tools\wsl.exe.cmd", "pdftoppm.exe",
                      r"C:\wsl.exe\mutool.exe"):
            del self.calls[:]
            started, said = self.started([argv0, "draw"])
            self.assertEqual(self.calls.names(), ["Popen"], argv0)
            self.assertFalse(self.calls[0][2] & R.CREATE_SUSPENDED, argv0)
            self.assertIsNone(started.job)
            self.assertEqual(said, "")
            started.closed = True

    def test_no_job_off_windows(self):
        R._ON_WINDOWS = False
        started, _said = self.started()
        self.assertEqual(self.calls.names(), ["Popen"])
        self.assertIsNone(started.job)

    def test_a_kill_is_the_jobs(self):
        started, _said = self.started()
        started.stop()
        self.assertEqual(self.calls.names()[4:], ["TerminateJobObject"])
        self.assertEqual(self.calls[4][1:], (JOB, 1))
        self.assertNotIn("p.kill", self.calls.names())
        self.finish()
        started.collect(5)

    def test_a_job_that_cannot_be_made(self):
        self.jobs(CreateJobObjectW=None)
        started, said = self.started()
        self.assertIn("cannot put wsl.exe in a Windows job here "
                      "(CreateJobObjectW: WinError", said)
        self.assertEqual(self.calls.names(), ["CreateJobObjectW", "Popen"])
        self.assertFalse(self.calls[1][2] & R.CREATE_SUSPENDED)
        self.assertIsNone(started.job)
        self.check_unjobbed_and_bounded(started)

    def test_an_assign_that_fails(self):
        self.jobs(AssignProcessToJobObject=0)
        started, said = self.started()
        self.assertIn("(AssignProcessToJobObject: WinError", said)
        self.assertEqual(said.count("\n"), 1, said)
        self.assertEqual(self.calls.names(),
                         ["CreateJobObjectW", "Popen",
                          "AssignProcessToJobObject", "NtResumeProcess",
                          "CloseHandle"])
        self.assertIsNone(started.job)
        self.check_unjobbed_and_bounded(started)

    def check_unjobbed_and_bounded(self, started):
        """Killed as before (the process itself), and bounded."""
        mark = len(self.calls)
        self.exits.set()        # it dies at the kill; its holder does not
        start = time.monotonic()
        with contextlib.redirect_stdout(io.StringIO()) as out:
            rc, _out, _err, how, stuck = started.collect(0.2)
        self.assertEqual((rc, how, stuck), (-1, "timeout", True))
        self.assertLess(time.monotonic() - start, 0.2 + GRACE + SLACK)
        self.assertEqual(set(self.calls.names()[mark:]), {"p.kill"})
        self.assertIn("still holds its output", out.getvalue())

    def test_an_assign_and_a_resume_that_fail(self):
        """Nothing would ever let it run: killed, and a launch failure."""
        self.jobs(AssignProcessToJobObject=0, NtResumeProcess=-1073741823)
        with self.assertRaises(OSError) as caught:
            self.started()
        self.assertIn("could not be resumed", str(caught.exception))
        self.assertEqual(self.calls.names()[-1], "p.kill")

    def test_a_resume_that_fails(self):
        self.jobs(NtResumeProcess=-1073741823)          # 0xC0000001
        with self.assertRaises(OSError) as caught:
            self.started()
        self.assertIn("NTSTATUS 0xC0000001", str(caught.exception))
        self.assertEqual(self.calls.names(),
                         ["CreateJobObjectW", "Popen",
                          "AssignProcessToJobObject", "NtResumeProcess",
                          "TerminateJobObject", "CloseHandle"])

    def test_a_resume_that_fails_is_a_launch_failure_to_callers(self):
        self.jobs(NtResumeProcess=-1073741823)
        with contextlib.redirect_stdout(io.StringIO()):
            rc, out, err = R.run_bytes(["wsl.exe", "-e", "mutool"],
                                       timeout=1)
        self.assertEqual((rc, out), (-1, b""))
        self.assertTrue(R._LAUNCH_FAILED_RE.match(err), err)
        self.assertEqual(R.run_ending(rc, err, wsl=True),
                         err.splitlines()[0])
        with self.assertRaises(R.PrintFailed) as caught, \
                contextlib.redirect_stdout(io.StringIO()):
            R.KillableRunner().run(["wsl.exe", "-e", "mutool"], timeout=1)
        self.assertEqual(caught.exception.words, "wsl.exe would not start")
        self.assertIn("OSError: wsl.exe could not be resumed",
                      caught.exception.detail)

    def test_a_popen_that_fails_closes_the_job(self):
        def refuse(argv, **kw):
            self.calls.append(("Popen", list(argv), kw["creationflags"]))
            raise FileNotFoundError(2, "No such file", argv[0])
        R.subprocess.Popen = refuse
        rc, _out, err = R.run_bytes(["wsl.exe", "-e", "mutool"])
        self.assertEqual(rc, -1)
        self.assertTrue(err.startswith("FileNotFoundError: "), err)
        self.assertEqual(self.calls.names(),
                         ["CreateJobObjectW", "Popen", "CloseHandle"])

    def test_no_job_api(self):
        R._JOBS = None
        started, said = self.started()
        self.assertEqual(said, "")
        self.assertEqual(self.calls.names(), ["Popen"])
        self.assertFalse(self.calls[0][2] & R.CREATE_SUSPENDED)
        self.check_unjobbed_and_bounded(started)


class TestTheFailedPipesAreClosed(_Windows):
    """A launch that fails after Popen leaves no pipe of ours open."""

    def test_resume_failure(self):
        made = []
        real = self.make_popen

        def keep(argv, **kw):
            made.append(real(argv, **kw))
            return made[-1]
        R.subprocess.Popen = keep
        self.jobs(NtResumeProcess=-1)
        with self.assertRaises(OSError):
            self.started()
        self.assertTrue(made[0].stdout.closed and made[0].stderr.closed)


class TestAFailedTerminate(_Windows):
    """F3: a TerminateJobObject that fails still kills wsl.exe itself, as
    every run was killed before the job."""

    def test_the_started_process_is_killed(self):
        self.jobs(TerminateJobObject=0)
        started, _said = self.started()
        started.stop()
        self.assertEqual(self.calls.names()[4:],
                         ["TerminateJobObject", "p.kill"])
        self.eof.set()
        self.assertEqual(started.collect(5)[3], "stopped")

    def test_a_terminate_that_works_kills_nothing_else(self):
        started, _said = self.started()
        started.stop()
        self.assertEqual(self.calls.names()[4:], ["TerminateJobObject"])
        self.finish()
        started.collect(5)


class TestStopAfterCloseIsANoOp(_Windows):
    """H6: once collect() has closed the job, its handle value may be
    another object's: a later stop() calls nothing. The fake reaps the
    process before the close, as collect does (A2)."""

    def test_after_a_normal_end(self):
        started, _said = self.started()
        self.finish()
        started.collect(5)
        self.assertIsNotNone(started.p.returncode)
        self.assertEqual(self.calls.names()[-1], "CloseHandle")
        mark = len(self.calls)
        started.stop()
        self.assertEqual(self.calls[mark:], [])

    def test_after_a_timeout(self):
        # Here the job's kill ends the tree, as R0 measured.
        self.jobs(TerminateJobObject=lambda *a: self.finish() or 1)
        started, _said = self.started()
        self.assertEqual(started.collect(0.2)[3], "timeout")
        self.assertIn("TerminateJobObject", self.calls.names())
        mark = len(self.calls)
        started.stop()
        started.stop()
        self.assertEqual(self.calls[mark:], [])


class TestTheSecondTerminate(_Windows):
    """H11: a root already reaped, its tree still holding the output: the
    job is terminated again when the grace runs out, and once more before
    its close -- no "reaped" gate on Windows (A2)."""

    def test_on_a_reaped_root(self):
        self.popen = {"reaped": True}
        started, _said = self.started()
        self.assertIsNotNone(started.p.returncode)
        start = time.monotonic()
        with contextlib.redirect_stdout(io.StringIO()) as out:
            rc, _out, _err, how, stuck = started.collect(0.2)
        self.assertLess(time.monotonic() - start, 0.2 + GRACE + SLACK)
        self.assertEqual((rc, how, stuck), (-1, "timeout", True))
        names = self.calls.names()[4:]
        self.assertEqual(names, ["TerminateJobObject", "TerminateJobObject",
                                 "TerminateJobObject", "CloseHandle"])
        self.assertIn("wsl.exe (pid 4242) was stopped", out.getvalue())

    def test_a_stop_on_a_reaped_root(self):
        self.popen = {"reaped": True}
        started, _said = self.started()
        started.stop()
        self.assertEqual(self.calls.names()[4:], ["TerminateJobObject"])
        self.eof.set()
        rc, _out, _err, how, _stuck = started.collect(5)
        self.assertEqual((rc, how), (-1, "stopped"))
        self.assertEqual(self.calls.names()[-2:],
                         ["TerminateJobObject", "CloseHandle"])


class TestTheSaveThroughWslIsBounded(_Windows):
    """H13's other half: `until_eof` waits without a bound only natively.
    Through wsl.exe the save is killed and bounded like any wsl run (WSL
    itself cuts its VM-side writer at the kill, design 4.5)."""

    def test_until_eof_through_wsl(self):
        started, _said = self.started()
        start = time.monotonic()
        with contextlib.redirect_stdout(io.StringIO()):
            done, value, _took = bounded(
                lambda: started.collect(0.2, until_eof=True),
                0.2 + GRACE + SLACK + 5)
        self.assertTrue(done, "a wsl.exe save waited without a bound")
        self.assertEqual(value[3:], ("timeout", True))
        self.assertLess(time.monotonic() - start, 0.2 + GRACE + SLACK)


class TestAStuckSaveSaysWhatItSaid(_Windows):
    """F1 through wsl.exe, where the save is bounded: what the save's stdout
    said stands once stdout was read to its end, even while something still
    holds its stderr past the grace (the stuck line says that). A stdout not
    read to its end says nothing, as before."""

    def held(self, held_pipe):
        whole = threading.Event()
        whole.set()
        if held_pipe == "stderr":
            self.popen = {"out_eof": whole, "out": b"SAVED\n"}
        else:                                   # stdout held, stderr whole
            self.popen = {"eof": whole, "out_eof": self.eof,
                          "out": b"SAVED\n"}
        with contextlib.redirect_stdout(io.StringIO()) as said:
            value = R.run_bytes(["wsl.exe", "-e", "mutool"], timeout=0.2,
                                until_eof=True)
        return value, said.getvalue()

    def test_stdout_whole_stderr_held(self):
        (rc, out, err), said = self.held("stderr")
        self.assertIn("still holds its output", said)
        self.assertEqual((rc, out), (-1, b"SAVED\n"))
        self.assertTrue(R.timed_out(err), err)

    def test_stdout_held(self):
        (rc, out, err), said = self.held("stdout")
        self.assertIn("still holds its output", said)
        self.assertEqual((rc, out), (-1, b""))
        self.assertEqual(err, "TIMED OUT after 0.2s: wsl.exe")


class _Gate(_Windows):
    """The start gate's rows (E1): _Windows' stand-ins, the gate's two names
    set clean here and reset only after every park is released and every
    thread of the row joined -- a worker's `finally` after the reset would
    leave the count at -1 for the next row."""

    def setUp(self):
        super().setUp()
        R._gate_closed = False
        R._unresumed = 0
        self.assertEqual((R._gate_closed, R._unresumed), (False, 0))
        # Registered first, so it runs last: after wind_down.
        self.addCleanup(self.reset_gate)
        self.parks, self.threads, self.taken = [], [], 0
        self.park_lock = threading.Lock()
        self.addCleanup(self.wind_down)

    def reset_gate(self):
        R._gate_closed = False
        R._unresumed = 0

    def wind_down(self):
        for _reached, release in self.parks:
            release.set()
        for thread in self.threads:
            thread.join(5)
            self.assertFalse(thread.is_alive(), "a row's thread lives on")

    def park(self):
        """The next AssignProcessToJobObject waits here, between the
        suspended Popen and NtResumeProcess: -> (reached, release)."""
        events = threading.Event(), threading.Event()
        self.parks.append(events)
        return events

    def assign(self, *args):
        with self.park_lock:
            parks = self.parks[self.taken:self.taken + 1]
            self.taken += len(parks)
        for reached, release in parks:
            reached.set()
            release.wait(10)
        return 1

    def parked_jobs(self, **answers):
        self.jobs(AssignProcessToJobObject=self.assign, **answers)

    def thread(self, fn):
        """fn() on a thread of the row: -> (thread, box); box["value"] is
        what it returned, box["raised"] what it raised."""
        box = {}

        def go():
            try:
                box["value"] = fn()
            except BaseException as e:
                box["raised"] = e
        thread = threading.Thread(target=go, daemon=True)
        self.threads.append(thread)
        thread.start()
        return thread, box

    def start_wsl(self):
        return self.thread(lambda: R._Started(["wsl.exe", "-e", "mutool"]))

    def closer(self, wait):
        """close_start_gate(wait) on a thread; its return goes into the
        call log, so that it is ordered against the resume."""
        def close():
            returned = R.close_start_gate(wait=wait)
            self.calls.append(("gate returned", returned))
            return returned
        return self.thread(close)


class TestTheStartGate(_Gate):
    """E1: from Sublime's exit on no wsl.exe is started suspended, and the
    exit waits, bounded, for every one between its CreateProcess and its
    resume. A park in the fake AssignProcessToJobObject sits exactly in that
    window, so every interleaving here is caused; only 'has not returned
    yet' is a wait (0.2 s)."""

    def test_g1_a_parked_start_is_resumed_before_the_gate_returns(self):
        reached, release = self.park()
        self.parked_jobs()
        worker, started = self.start_wsl()
        self.assertTrue(reached.wait(5), "the start never reached Assign")
        closer, gate = self.closer(5)
        closer.join(0.2)
        self.assertTrue(closer.is_alive(),
                        "the gate returned with a start still suspended")
        release.set()
        closer.join(5)
        worker.join(5)
        self.assertEqual(gate, {"value": True})
        names = self.calls.names()
        self.assertLess(names.index("NtResumeProcess"),
                        names.index("gate returned"), names)
        self.assertEqual(started["value"].job, JOB)
        self.assertEqual(R._unresumed, 0)

    def test_g1b_two_in_flight_both_resumed_first(self):
        first, second = self.park(), self.park()
        self.parked_jobs()
        workers = []
        for reached, _release in (first, second):
            workers.append(self.start_wsl()[0])
            self.assertTrue(reached.wait(5), "a start never reached Assign")
        closer, gate = self.closer(5)
        first[1].set()
        closer.join(0.2)
        self.assertTrue(closer.is_alive(),
                        "the gate returned after one of two resumes")
        second[1].set()
        closer.join(5)
        self.assertEqual(gate, {"value": True})
        names = self.calls.names()
        resumes = [i for i, name in enumerate(names)
                   if name == "NtResumeProcess"]
        self.assertEqual(len(resumes), 2, names)
        self.assertLess(max(resumes), names.index("gate returned"), names)
        for worker in workers:
            worker.join(5)

    def test_g1k_a_resume_that_fails_is_killed_before_the_gate_returns(self):
        reached, release = self.park()
        self.parked_jobs(NtResumeProcess=-1073741823)
        worker, started = self.start_wsl()
        self.assertTrue(reached.wait(5), "the start never reached Assign")
        closer, gate = self.closer(2)
        closer.join(0.2)
        self.assertTrue(closer.is_alive())
        release.set()
        closer.join(5)
        worker.join(5)
        self.assertEqual(gate, {"value": True})
        names = self.calls.names()
        self.assertLess(names.index("TerminateJobObject"),
                        names.index("gate returned"), names)
        self.assertIsInstance(started.get("raised"), OSError)
        self.assertIn("could not be resumed", str(started["raised"]))

    def test_g2_after_the_close_nothing_is_made(self):
        self.assertTrue(R.close_start_gate(wait=0))
        with self.assertRaises(SystemExit) as caught:
            R._Started(["wsl.exe", "-e", "mutool"])
        self.assertEqual(str(caught.exception),
                         "PdfPane: the process is exiting")
        self.assertEqual(self.calls, [])
        self.assertEqual(R._unresumed, 0)

    def test_g3_the_wait_is_bounded(self):
        reached, _release = self.park()        # released by wind_down
        self.parked_jobs()
        self.start_wsl()
        self.assertTrue(reached.wait(5), "the start never reached Assign")
        start = time.monotonic()
        closer, gate = self.closer(0.3)
        closer.join(2)
        self.assertFalse(closer.is_alive(), "the gate's wait has no bound")
        self.assertEqual(gate, {"value": False})
        self.assertLess(time.monotonic() - start, 0.3 + 0.5)

    def test_g4_a_refusal_says_nothing_false(self):
        hooked = []
        self.addCleanup(setattr, threading, "excepthook",
                        threading.excepthook)
        threading.excepthook = lambda args: hooked.append(args.exc_type)
        R.close_start_gate(wait=0)
        argv = ["wsl.exe", "-e", "mutool"]
        for label, call in (
                ("run_bytes", lambda: R.run_bytes(argv, timeout=1)),
                ("run_raw", lambda: R.run_raw(argv, timeout=1)),
                ("KillableRunner.run",
                 lambda: R.KillableRunner().run(argv, timeout=1))):
            del hooked[:]
            box = []
            thread = threading.Thread(target=lambda: box.append(call()),
                                      daemon=True)
            self.threads.append(thread)
            with contextlib.redirect_stdout(io.StringIO()) as out, \
                    contextlib.redirect_stderr(io.StringIO()) as err:
                thread.start()
                thread.join(5)
            self.assertFalse(thread.is_alive(), label)
            self.assertEqual(box, [], label)
            self.assertEqual((out.getvalue(), err.getvalue()), ("", ""),
                             label)
            self.assertEqual(hooked, [SystemExit], label)
        self.assertEqual(self.calls, [])

    def test_g5_no_gate_where_nothing_is_suspended(self):
        self.assertTrue(R.close_start_gate(wait=0))
        for label, argv, change in (
                ("off Windows", ["wsl.exe", "-e", "mutool"],
                 ("_ON_WINDOWS", False)),
                ("a native tool", [r"C:\MuPDF\mutool.exe", "draw"], None),
                ("no job API", ["wsl.exe", "-e", "mutool"], ("_JOBS", None))):
            saved = R._ON_WINDOWS, R._JOBS
            if change:
                setattr(R, *change)
            del self.calls[:]
            try:
                started, said = self.started(argv)
            finally:
                R._ON_WINDOWS, R._JOBS = saved
            self.assertEqual(self.calls.names(), ["Popen"], label)
            self.assertIsNone(started.job, label)
            self.assertEqual(said, "", label)
            started.closed = True
        start = time.monotonic()
        self.assertTrue(R.close_start_gate(wait=5))
        self.assertLess(time.monotonic() - start, 0.1)
        self.assertEqual(R._unresumed, 0)

    def test_g6_a_start_whose_popen_raises_leaves_no_count(self):
        def refuse(argv, **kw):
            self.calls.append(("Popen", list(argv), kw["creationflags"]))
            raise FileNotFoundError(2, "No such file", argv[0])
        R.subprocess.Popen = refuse
        rc, _out, err = R.run_bytes(["wsl.exe", "-e", "mutool"])
        self.assertEqual(rc, -1)
        self.assertTrue(err.startswith("FileNotFoundError: "), err)
        start = time.monotonic()
        self.assertTrue(R.close_start_gate(wait=0.5))
        self.assertLess(time.monotonic() - start, 0.1)


# A stand-in wsl.exe (a relay that hangs after mutool said SAVED): an orphan
# of it, out of its group and in no job, holds only stderr.
RELAY = r'''#!%(python)s
import os, sys, time
folder = %(folder)r
with open(os.path.join(folder, "parent.pid"), "w") as f:
    f.write(str(os.getpid()))
if os.fork() == 0:
    os.setsid()
    os.close(1)
    with open(os.path.join(folder, "holder.pid"), "w") as f:
        f.write(str(os.getpid()))
    time.sleep(30)
    os._exit(0)
time.sleep(0.2)
sys.stdout.write("SAVED\n")
sys.stdout.close()
time.sleep(60)
'''


class TestAWslSaveWithAnOrphanOnStderr(_Processes):
    """F1, the no-job case: a wsl-mode in-place save whose mutool said SAVED
    while an orphan of wsl.exe keeps only its stderr. The save is answered
    as made, and the stuck line is still said. Real processes; only the
    platform is Windows' by the switch, with no job API."""

    def test_saved_is_believed(self):
        for name, value in (("_ON_WINDOWS", True), ("_JOBS", None)):
            self.addCleanup(setattr, R, name, getattr(R, name))
            setattr(R, name, value)
        folder = os.path.join(self.dir, "stand in")
        os.mkdir(folder)
        relay = os.path.join(folder, "wsl.exe")
        with open(relay, "w") as f:
            f.write(RELAY % {"python": sys.executable, "folder": self.dir})
        os.chmod(relay, 0o755)
        backend = R.MuPdfBackend({"mutool": R.ToolSpec(
            "mutool", [relay, "-e", "mutool"], "wsl", "mutool 1.23.10")})
        real = R.run
        R.run = lambda argv, timeout=120, until_eof=False, grace=None: real(
            argv, 0.5, until_eof, grace)
        self.addCleanup(setattr, R, "run", real)
        pdf = os.path.join(self.dir, "a document.pdf")
        note = R.PageAnnotation(0, "Text", [(1.0, 1.0, 2.0, 2.0)], "x")
        start = time.monotonic()
        with contextlib.redirect_stdout(io.StringIO()) as said:
            done = backend.apply_annotations(pdf, additions=[note])
        self.assertIsInstance(done, R.Flushed)
        self.assertLess(time.monotonic() - start, 0.5 + GRACE + SLACK)
        self.assertIn("wsl.exe (pid %d) was stopped" % self.pid("parent.pid"),
                      said.getvalue())
        self.assertTrue(alive(self.pid("holder.pid")),
                        "the test needs the orphan still holding stderr")


class TestTheDeclarations(unittest.TestCase):
    """H8: every HANDLE is a c_void_p in and out, so a 64-bit handle is
    never cut to an int's 32 bits; the flags a c_uint32."""

    def test_argtypes_and_restypes(self):
        calls = _Calls()
        api = job_api(calls)
        k, nt = api.kernel32, api.ntdll
        handle = ctypes.c_void_p
        expected = {
            k.CreateJobObjectW: ([handle, ctypes.c_wchar_p], handle),
            k.AssignProcessToJobObject: ([handle, handle], ctypes.c_int),
            k.TerminateJobObject: ([handle, ctypes.c_uint32], ctypes.c_int),
            k.CloseHandle: ([handle], ctypes.c_int),
            nt.NtResumeProcess: ([handle], ctypes.c_int32),
        }
        for function, (argtypes, restype) in expected.items():
            self.assertEqual(getattr(function, "argtypes", None), argtypes,
                             function.name)
            self.assertIs(getattr(function, "restype", None), restype,
                          function.name)
        self.assertEqual(calls, [])

    def test_a_missing_function_fails_the_load(self):
        """ntdll without NtResumeProcess: _JobApi refuses, so the load says
        its line and no run gets a job."""
        calls = _Calls()
        with self.assertRaises(AttributeError):
            R._JobApi(ctypes, FakeDLL(calls, {
                "CreateJobObjectW": 1, "AssignProcessToJobObject": 1,
                "TerminateJobObject": 1, "CloseHandle": 1}),
                FakeDLL(calls, {}))


class TestTheLoad(unittest.TestCase):
    """The job API loads once at import, on Windows only; a load that fails
    says one line and leaves _JOBS None (tried in a child, with Windows
    stood in for)."""

    def child(self, before):
        code = ("import sys, subprocess, threading, tempfile, json, zlib, "
                "struct, hashlib, base64, atexit, signal, stat, ntpath\n"
                + before +
                "sys.path.insert(0, %r)\n"
                "import renderer\n"
                "print('JOBS', renderer._JOBS)\n" % CORE)
        done = subprocess.run([sys.executable, "-c", code],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=60)
        return done.returncode, done.stdout.decode(), done.stderr.decode()

    def test_off_windows_ctypes_is_never_touched(self):
        rc, out, err = self.child("sys.modules['ctypes'] = None\n"
                                  "sys.modules['msvcrt'] = None\n"
                                  "sys.modules['_winapi'] = None\n")
        self.assertEqual((rc, out), (0, "JOBS None\n"), err)

    def test_on_windows_without_ctypes(self):
        rc, out, err = self.child("sys.modules['ctypes'] = None\n"
                                  "sys.platform = 'win32'\n")
        self.assertEqual(rc, 0, err)
        self.assertEqual(out.splitlines()[-1], "JOBS None")
        self.assertIn("PdfPane: cannot put wsl.exe in a Windows job here "
                      "(ModuleNotFoundError", out)
        self.assertEqual(out.count("PdfPane:"), 1, out)

    def test_on_windows_without_windll(self):
        """Linux's ctypes has no WinDLL: a load that cannot find kernel32."""
        rc, out, err = self.child("sys.platform = 'win32'\n")
        self.assertEqual(rc, 0, err)
        self.assertIn("cannot put wsl.exe in a Windows job here "
                      "(AttributeError", out)
        self.assertEqual(out.splitlines()[-1], "JOBS None")


class TestTheLoginShell(_Processes):
    """H9: a session's run (`_Started(session=True)`, the mode the Linux
    clipboard route starts in): a holder that left the session does not
    hold its collect past the timeout and the grace; one in the group dies
    with it; and the group is never signalled once its leader is reaped
    (its id may be another group's by then)."""

    def shell(self, mode):
        """The holder shim's path (it ignores its argv)."""
        path = os.path.join(self.dir, "fake shell")
        with open(path, "w") as f:
            f.write("#!%s\nimport sys\nsys.argv[1:] = [%r, %r, '30']\n%s"
                    % (sys.executable, self.dir, mode, HOLDING))
        os.chmod(path, 0o755)
        return path

    def test_an_escaped_holder(self):
        path = self.shell("setsid")
        done, value, took = bounded(lambda: self.said(
            lambda: R._Started([path], session=True).collect(1.0)),
            1.0 + GRACE + SLACK + 5)
        self.assertTrue(done, "the session's collect never returned")
        (rc, _out, _err, how, stuck), _printed = value
        self.assertEqual((rc, how, stuck), (-1, "timeout", True))
        self.assertLess(took, 1.0 + GRACE + SLACK)
        self.assertTrue(alive(self.pid("holder.pid")))

    def test_a_holder_in_the_group_dies_with_it(self):
        path = self.shell("group")
        start = time.monotonic()
        rc, _out, _err, how, _stuck = R._Started(
            [path], session=True).collect(1.0)
        self.assertEqual((rc, how), (-1, "timeout"))
        self.assertLess(time.monotonic() - start, 1.0 + GRACE)
        holder = self.pid("holder.pid")
        end = time.monotonic() + 2
        while alive(holder) and time.monotonic() < end:
            time.sleep(0.02)
        self.assertFalse(alive(holder), "killpg did not take the group")

    def test_no_killpg_once_reaped(self):
        started = R._Started([sys.executable, "-c", "pass"], session=True)
        started.p.wait(10)
        sent = []
        real = R.os.killpg
        R.os.killpg = lambda *a: sent.append(a)
        try:
            with started.lock:
                started._kill()
        finally:
            R.os.killpg = real
        self.assertEqual(sent, [])
        started.collect(5)


class TestTheShellGuard(unittest.TestCase):
    """LS-guard (xplat-fix part 2, section 0S 4): clipboard_guard's one
    _Started wrapper refuses any argv whose [1:3] is ["-l", "-c"], and any
    shell (by its file name, anywhere in the argv) started with one of the
    login spellings it knows (its module docstring lists them, and the ones
    it lets through), unless the file name carries the fake shells' mark,
    with ShellGuardRefused -- not an OSError, so no `except OSError` in
    core/ can take it for a launch error -- and it does so in a renderer
    loaded again under a name of its own. Reverts: no guard (red); a
    guard on this module's attribute only (the reload arm red); master's
    ["-l", "-c"] rule alone (the spellings row red: the review of
    xplat-rest, finding 2)."""

    def setUp(self):
        import clipboard_guard
        self.guard = clipboard_guard
        self.refused = list(clipboard_guard.SHELL_REFUSED)
        self.addCleanup(self.restore)
        self.folder = tempfile.mkdtemp(prefix="shell guard ")
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.canary = os.path.join(self.folder, "it ran")
        # Should a revert let a real shell through, it reads an empty home's
        # profile, never his (HOME, ENV, BASH_ENV, ZDOTDIR).
        home = os.path.join(self.folder, "home")
        os.mkdir(home)
        patch = mock.patch.dict(os.environ, {
            "HOME": home, "ENV": os.path.join(home, ".shrc"),
            "BASH_ENV": os.path.join(home, ".bashrc"), "ZDOTDIR": home})
        patch.start()
        self.addCleanup(patch.stop)

    def restore(self):
        self.guard.SHELL_REFUSED[:] = self.refused

    def shell(self, name):
        """A canary shell named `name`: it leaves a file if it runs."""
        path = os.path.join(self.folder, name)
        with open(path, "w") as f:
            f.write('#!/bin/sh\ntouch "%s"\necho /x/mutool\n' % self.canary)
        os.chmod(path, 0o755)
        return path

    def test_a_real_login_shell_is_refused(self):
        with self.assertRaises(self.guard.ShellGuardRefused):
            R._Started(["/bin/sh", "-l", "-c", "command -v mutool"])
        self.assertFalse(issubclass(self.guard.ShellGuardRefused, OSError))
        self.assertEqual(self.guard.SHELL_REFUSED[-1][:3],
                         ["/bin/sh", "-l", "-c"])

    def test_every_login_spelling_is_refused(self):
        """The login spellings the guard knows are refused; a shell without
        a login flag, a tool's own -l and a fake shell are not."""
        for argv in (["/usr/bin/zsh", "-lc", "command -v mutool"],
                     ["/bin/bash", "-l", "-i", "-c", "x"],
                     ["bash", "--login", "-c", "x"],
                     ["zsh", "-il"], ["zsh", "-o", "login", "-c", "x"],
                     ["/bin/sh", "-c", "-l", "x"], ["-zsh"],
                     ["wsl.exe", "-d", "D", "-e", "bash", "-lc", "x"],
                     ["/usr/bin/env", "zsh", "-l"], ["C:\\b\\bash.exe", "-l"],
                     ["/bin/bash5.2", "--login"], ["fish", "-l"]):
            with self.subTest(argv=argv):
                with self.assertRaises(self.guard.ShellGuardRefused):
                    self.guard.check(argv)
                self.assertEqual(self.guard.SHELL_REFUSED[-1], argv)
        for argv in (["/bin/sh", "-c", "exec mutool -l"],
                     ["wsl.exe", "-d", "D", "-e", "sh", "-c", "x"],
                     ["pdftoppm", "-f", "1", "-l", "1", "a.pdf"],
                     ["pdftotext", "-layout", "-enc", "UTF-8", "a.pdf"],
                     ["mutool", "draw", "-l"], ["ssh", "-l", "u"],
                     ["/x/" + self.guard.FAKE_SHELL_MARK + " zsh", "-lc",
                      "x"]):
            with self.subTest(argv=argv):
                self.guard.check(argv)

    def test_an_unmarked_shell_is_refused_and_never_runs(self):
        path = self.shell("a shell")
        with self.assertRaises(self.guard.ShellGuardRefused):
            R._Started([path, "-l", "-c", "command -v mutool"])
        self.assertFalse(os.path.exists(self.canary))

    def test_a_marked_fake_shell_runs(self):
        path = self.shell(self.guard.FAKE_SHELL_MARK + " answers")
        rc, out, _err, how, _stuck = R._Started(
            [path, "-l", "-c", "command -v mutool"]).collect(10)
        self.assertEqual((rc, how, out), (0, None, b"/x/mutool\n"))
        self.assertTrue(os.path.exists(self.canary))

    def test_a_renderer_loaded_again_is_guarded(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "a renderer for the shell guard", os.path.join(CORE,
                                                           "renderer.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        path = self.shell("a shell")
        with self.assertRaises(self.guard.ShellGuardRefused):
            module._Started([path, "-l", "-c", "command -v mutool"])
        self.assertFalse(os.path.exists(self.canary))


class TestTheInPlaceSave(_Processes):
    """H13 (A11): an in-place save whose wrapper's grandchild still appends
    past the timeout. The save answers only once it is done -- the file
    whole, and not written after the answer; a run that is not the save,
    with the same child, gives up within the grace."""

    def target(self):
        path = os.path.join(self.dir, "a document.pdf")
        open(path, "wb").close()
        return path

    def test_the_save_waits_for_its_writer(self):
        path = self.target()
        argv = [sys.executable, "-c", APPENDING, self.dir, path]
        done, value, took = bounded(lambda: R.run_bytes(
            argv, timeout=0.5, until_eof=True), 30)
        self.assertTrue(done)
        size = os.path.getsize(path)
        self.assertTrue(R.timed_out(value[2]), value)
        self.assertGreater(took, 1.5)
        with open(path, "rb") as f:
            self.assertTrue(f.read().endswith(b"END"))
        self.assertEqual(size, 20003)
        time.sleep(0.5)
        self.assertEqual(os.path.getsize(path), size,
                         "the file was written after the answer")

    def test_a_run_that_is_not_the_save(self):
        path = self.target()
        argv = [sys.executable, "-c", APPENDING, self.dir, path]
        with contextlib.redirect_stdout(io.StringIO()):
            done, value, took = bounded(lambda: R.run_bytes(
                argv, timeout=0.5), 30)
        self.assertTrue(done)
        self.assertLess(took, 0.5 + GRACE + SLACK)
        self.assertLess(os.path.getsize(path), 20003)



# A wrapper whose grandchild says SAVED, `after` s in, and ends.
SAYING_LATE = r'''
import os, sys, time
folder, after = sys.argv[1], float(sys.argv[2])
with open(os.path.join(folder, "parent.pid"), "w") as f:
    f.write(str(os.getpid()))
if os.fork() == 0:
    with open(os.path.join(folder, "holder.pid"), "w") as f:
        f.write(str(os.getpid()))
    time.sleep(after)
    sys.stdout.write("SAVED\n")
    sys.stdout.flush()
    sys.stderr.write("warning: late\n")
    os._exit(0)
time.sleep(60)
'''


class TestALateSaveIsBelieved(_Processes):
    """F1 (the review of killable): a save whose writer finishes after the
    timeout has written the marks. Its run read the writer's output to the
    end, so that output comes back beside the TIMED OUT line, and a SAVED
    in it is believed: "not saved" would be a lying message, and the marks
    left pending would be written twice by the next save."""

    def test_the_output_read_to_the_end_comes_back(self):
        argv = [sys.executable, "-c", SAYING_LATE, self.dir, "1.5"]
        rc, out, err = R.run_bytes(argv, timeout=0.5, until_eof=True)
        self.assertEqual((rc, out), (-1, b"SAVED\n"))
        self.assertTrue(R.timed_out(err), err)
        self.assertEqual(err.splitlines()[1:], ["warning: late"])

    def test_not_for_a_run_that_is_not_the_save(self):
        """Its output ends inside the grace, read whole: still a timeout's
        nothing, as every run but the save."""
        argv = [sys.executable, "-c", SAYING_LATE, self.dir, "0.75"]
        with contextlib.redirect_stdout(io.StringIO()) as said:
            rc, out, err = R.run_bytes(argv, timeout=0.5)
        self.assertEqual(said.getvalue(), "", "the test needs its EOF")
        self.assertEqual((rc, out), (-1, b""))
        self.assertEqual(err, R._timeout_said(0.5, argv))

    @unittest.skipUnless(shutil.which("mutool"), "needs mutool")
    def test_the_save_through_a_late_wrapper(self):
        """The real apply_annotations and mutool, through a wrapper whose
        mutool starts after the timeout: the save is answered as made, and
        the file holds the note once."""
        mutool = shutil.which("mutool")
        wrapper = os.path.join(self.dir, "slow mutool.sh")
        with open(wrapper, "w") as f:
            f.write('#!/bin/sh\necho $$ > "%s/parent.pid"\n'
                    '( echo $$ > "%s/holder.pid"; sleep 1.5; exec %s "$@" ) &'
                    '\nwait\n' % (self.dir, self.dir, mutool))
        os.chmod(wrapper, 0o755)
        pdf = os.path.join(self.dir, "a document.pdf")
        shutil.copy2(os.path.join(os.path.dirname(CORE), "tests", "fixtures",
                                  "verify.pdf"), pdf)
        spec = R.ToolSpec("mutool", [wrapper], "native", "mutool 1.23.10")
        late = R.MuPdfBackend({"mutool": spec})
        real = R.run
        R.run = lambda argv, timeout=120, until_eof=False, grace=None: real(
            argv, 0.5, until_eof, grace)
        self.addCleanup(setattr, R, "run", real)
        note = R.PageAnnotation(0, "Text", [(100.0, 100.0, 118.0, 118.0)],
                                "a late note")
        start = time.monotonic()
        written = late.write_annotations(pdf, [note])
        self.assertGreater(time.monotonic() - start, 1.0)
        R.run = real
        clean = R.MuPdfBackend({"mutool": R.ToolSpec(
            "mutool", [mutool], "native", "mutool 1.23.10")})
        notes = [a for a in clean.annotations(pdf)
                 if a.contents == "a late note"]
        self.assertEqual((written, len(notes)), (1, 1))


class TestTheSaveIsTheOneThatWaits(unittest.TestCase):
    """until_eof reaches run_bytes from apply_annotations' in-place write
    and from nothing else: not another script, not a print job's runner
    (which writes the job's copy). The tool is never run here."""

    def setUp(self):
        self.seen = []
        real = R.run_bytes

        def spy(argv, timeout=120, until_eof=False, grace=None):
            self.seen.append(until_eof)
            self.graces.append(grace)
            return 0, b"SAVED\n", ""
        self.graces = []
        R.run_bytes = spy
        self.addCleanup(setattr, R, "run_bytes", real)
        self.backend = R.MuPdfBackend({"mutool": R.ToolSpec(
            "mutool", ["mutool"], "native", "mutool 1.23.10")})
        self.mark = R.PageAnnotation(0, "Text", [(1.0, 1.0, 2.0, 2.0)], "x")

    def test_the_in_place_save(self):
        """... and so does its grace (R2-1 R-C), FLUSH_GRACE long, read
        from the save's own report (_appending)."""
        self.backend.apply_annotations("/nonexistent/a.pdf",
                                       additions=[self.mark])
        self.assertEqual(self.seen, [True])
        self.assertEqual(self.graces, [(R.savenet.FLUSH_GRACE,
                                        R._appending)])

    def test_another_script(self):
        self.backend._run_js("/* not a save */", None)
        self.assertEqual(self.seen, [False])
        self.assertEqual(self.graces, [None])

    def test_a_print_jobs_copy(self):
        class Runner(R.KillableRunner):
            def run(self, argv, timeout=120):
                return 0, b"SAVED\n", ""
        self.backend.apply_annotations("/nonexistent/a.pdf",
                                       additions=[self.mark],
                                       runner=Runner(), w1=False)
        self.assertEqual(self.seen, [])


class TestTheReaders(_Processes):
    """R-READ-END (perf2, item 3): a Viewer's reads are ended at its close()
    and at Sublime's exit -- a run started inside a group's reading() is
    killed by the group's end() and by end_readers(), with no wait, and
    none starts after; a run started outside any, which every writer is, is
    never ended. The Viewer's own wiring is close_probe's (C9-C13) and
    exit_probe's (X10a, X10b)."""

    def setUp(self):
        super().setUp()
        self.addCleanup(setattr, R, "_readers_over", R._readers_over)
        self.starts = []
        R.LAUNCH_OBSERVERS.append(self.launched)
        self.addCleanup(R.LAUNCH_OBSERVERS.remove, self.launched)

    def launched(self, argv, gone):
        if argv[:1] == [sys.executable]:
            self.starts.append(argv)

    def sleeper(self):
        """A tool that writes its pid and sleeps 60 s, no holder."""
        return self.holding("none")

    def run_on_thread(self, group=None, **kwargs):
        """run_bytes of the sleeper on a thread of its own, inside
        `group`'s reading() when one is given: -> (thread, box)."""
        box = {}

        def go():
            if group is None:
                box["value"] = R.run_bytes(self.sleeper(), timeout=60,
                                           **kwargs)
            else:
                with group.reading():
                    box["value"] = R.run_bytes(self.sleeper(), timeout=60,
                                               **kwargs)
        thread = threading.Thread(target=go, daemon=True)
        thread.start()
        return thread, box

    def test_r1_end_kills_a_reader_without_a_wait(self):
        group = R.Readers()
        thread, box = self.run_on_thread(group)
        pid = self.pid("parent.pid")
        self.assertEqual(len(group.live), 1)
        start = time.monotonic()
        group.end()
        self.assertLess(time.monotonic() - start, 0.2, "end() waited")
        thread.join(GRACE + SLACK)
        self.assertFalse(thread.is_alive(), "the reader's run never returned")
        rc, out, err = box["value"]
        self.assertEqual((rc, out), (-1, b""))
        self.assertTrue(err.startswith("STOPPED: "), err)
        self.assertFalse(R.timed_out(err), "a stop is no timeout: %s" % err)
        self.assertFalse(alive(pid))
        self.assertEqual(group.live, set())
        self.assertEqual(R._LIVE_READERS, set())

    def test_r2_a_reader_after_the_end_is_never_started(self):
        group = R.Readers()
        group.end()
        with group.reading():
            rc, out, err = R.run_bytes(self.sleeper(), timeout=60)
        self.assertEqual((rc, out), (-1, b""))
        self.assertTrue(err.startswith("ReadersEnded: "), err)
        self.assertEqual(self.starts, [], "a reader started after the end")
        self.assertFalse(os.path.exists(os.path.join(self.dir,
                                                     "parent.pid")))

    def test_r3_a_writer_is_never_ended(self):
        """Outside any reading(): neither a group's end nor the exit's
        end_readers touches it -- a plain run, or an in-place save."""
        for kwargs in ({}, {"until_eof": True}):
            with self.subTest(**kwargs):
                group = R.Readers()
                thread, box = self.run_on_thread(None, **kwargs)
                pid = self.pid("parent.pid")
                group.end()
                R.end_readers()
                R._readers_over = False
                time.sleep(GRACE)
                self.assertTrue(alive(pid), "a writer was ended")
                self.assertTrue(thread.is_alive())
                os.kill(pid, signal.SIGKILL)
                thread.join(GRACE + SLACK)
                os.unlink(os.path.join(self.dir, "parent.pid"))

    def test_r4_another_groups_reader_runs_on(self):
        """A Viewer's close ends its own reads only: another tab's, or a
        clone's, run on."""
        mine, theirs = R.Readers(), R.Readers()
        thread, box = self.run_on_thread(theirs)
        pid = self.pid("parent.pid")
        mine.end()
        time.sleep(GRACE)
        self.assertTrue(alive(pid), "another group's reader was ended")
        theirs.end()
        thread.join(GRACE + SLACK)
        self.assertFalse(alive(pid))

    def test_r5_the_exit_ends_every_groups_readers(self):
        group = R.Readers()
        thread, box = self.run_on_thread(group)
        pid = self.pid("parent.pid")
        start = time.monotonic()
        R.end_readers()
        self.assertLess(time.monotonic() - start, 0.2, "the exit waited")
        thread.join(GRACE + SLACK)
        self.assertFalse(thread.is_alive())
        self.assertTrue(box["value"][2].startswith("STOPPED: "), box)
        self.assertFalse(alive(pid))
        # And none starts after, in any group.
        os.unlink(os.path.join(self.dir, "parent.pid"))
        del self.starts[:]
        with R.Readers().reading():
            rc, _out, err = R.run_bytes(self.sleeper(), timeout=60)
        self.assertTrue(err.startswith("ReadersEnded: "), err)
        self.assertEqual(self.starts, [])

    def test_r7_a_group_ended_inside_the_start_still_kills_it(self):
        """The close that lands while a reader is inside its Popen --
        allowed to start, not enlisted yet: _enlist finds the group ended
        and kills it at once (the review's late_end_probe). Revert:
        _enlist's `if ended:` -> `if False:` (the run never returns)."""
        group = R.Readers()
        real = subprocess.Popen
        started = []

        class Ending(real):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                started.append(self)
                group.end()             # the close, inside the start

        self.addCleanup(lambda: [run.kill() for run in started
                                 if run.poll() is None])
        R.subprocess.Popen = Ending
        try:
            thread, box = self.run_on_thread(group)
            thread.join(GRACE + SLACK)
        finally:
            R.subprocess.Popen = real
        self.assertFalse(thread.is_alive(), "the reader was never killed")
        self.assertTrue(box["value"][2].startswith("STOPPED: "), box)
        self.assertEqual(len(started), 1)
        self.assertIsNotNone(started[0].poll(), "the tool still runs")
        self.assertEqual(group.live, set())

    def test_r6_a_reader_that_ends_leaves_its_group(self):
        group = R.Readers()
        with group.reading():
            rc, out, _err = R.run_bytes([sys.executable, "-c",
                                         "print('x')"], timeout=30)
        self.assertEqual((rc, out.strip()), (0, b"x"))
        self.assertEqual(group.live, set())
        self.assertEqual(R._LIVE_READERS, set())
        self.assertIsNone(getattr(R._reading, "group", None),
                          "reading() left the thread a reader")


if __name__ == "__main__":
    unittest.main()

"""Probe: what PdfPane does at Sublime's exit (exit cleanup, 2026-11-22).

At a normal exit neither plugin_unloaded nor atexit runs (4215, Windows;
rig 'Scratch at exit', 2026-11-21); with hot_exit 'always' only the
listeners' on_exit runs, with it false every view's on_pre_close and
on_close run first (relay, 2026-11-23). on_exit runs after Sublime has shut
its API down, with stdout and stderr swapped for a StringIO that Sublime
writes to a log file only when something was printed. PdfPaneListener.on_exit
-> pdfpane.at_exit runs three steps: printing.at_exit (a live print job
ended by Job.end_at_exit, the instance lock let go), renderer.close_start_gate
(the start gate, E1: no wsl.exe started suspended after it, one in its window
resumed before it returns) and renderer.release_scratch. These rows hold it,
on print_fixture's fakes; X9-X9c add tests/windows_fakes.py's Windows
stand-ins (the same as test_killable's).

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 exit_probe.py            every row
    cd "$D" && python3 exit_probe.py X4a X7     those rows

Each row runs in a child process of its own (`--row ROW`): the exit is a
one-way step for the modules it stops, so no row inherits another's.

What "the API down" is here: a recorder over every public function of the
harness `sublime` module and every function attribute of every class that
the harness `sublime.py` and `print_fixture.py` define (their Window, View,
Settings, Buffer, Sheet and the rest; dict-based classes also through get,
set, __getitem__, __setitem__, __contains__ and erase; `_Editor` through its
__getattr__). Left out: enum classes (FindFlags' members are values) and the
harness's import hooks, which every import on any thread runs through. It
records the calling thread of every call; on the main thread, where Sublime
runs on_exit, it raises, and on any other thread it calls through, so the
probe never changes what a job's own thread does. Every row holds 0 calls on
the main thread; the rows where the exit cancels the job also hold 0 from
the job's threads. stdout and stderr are one StringIO during on_exit, read
at its return, before any held thread is released.

Each hold is an Event on a wrapper that blocks only on the job's own thread,
so a row's interleaving is caused, never timed -- except X4f's and X9's
releases, which a timer makes 0.2 s after on_exit starts.

Rows (the exit-cleanup design's Round 2, R2.4; X1 is test_wiring's
TestTheExitHook):
  X2   the scratch folder goes; a late scratch use makes nothing
  X3   the print instance lock file goes
  X4a  a running print's tool is killed before on_exit returns
  X4b  the page, held mid-print, says cancelled at on_exit's return
  X4c  a job not yet opened gets no state.js
  X4d  cancelled by the reader, then quit within its _stop: cancelled
  X4e  done claimed, not yet written: the page says done
  X4f  no running state lands over the exit's final one (the state lock)
  X4g1 _clear keeps a state.tmp whenever it keeps state.js; the sweep takes it
  X4g2 the exit's state write, retrying, meets no FileNotFoundError
  X4h  failed claimed, not yet written: the exit writes the thread's words
  X4i  the browser has the page, the job's thread not yet woken: cancelled
  X5r  a step raising RuntimeError: the next steps run, the traceback logged
  X5s  the same with SystemExit
  X5e  a SystemExit inside end_at_exit: the tool dead, the instance lock goes
  X6a  on_exit twice, then the unload steps: quiet, nothing comes back
  X6b  the unload steps, then on_exit
  X7   the job's late marker takes no new instance lock after the exit
  X8d0 Sublime's own dispatch (read from PDFPANE_SUBLIME_PLUGIN, as
  X8d2 boot_probe reads the loader; SKIPPED without it): a normal exit, and
       a step raising SystemExit -- the next package's on_exit still runs
  X9   a wsl.exe start parked between its suspended Popen and its resume:
       on_exit returns only after the resume, silent, the folder gone
  X9b  a wsl.exe start after the exit: SystemExit, nothing made or printed
  X9c  _probe's geometry refused by the gate: the probe ends silently, no
       traceback, no set_timeout
  X10a R-READ-END (perf2, item 3): a Viewer's reader in flight -- a tool
       started inside its group's reading(), as its reading threads start
       theirs -- is killed by on_exit without a wait, and no reader starts
       after it; quiet
  X10b a writer in flight at on_exit (an in-place save's run, started
       outside any reading()) is left running
"""
import __future__
import ast
import enum
import importlib.abc
import importlib.util
import io
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROWS = ["X2", "X3", "X4a", "X4b", "X4c", "X4d", "X4e", "X4f", "X4g1", "X4g2",
        "X4h", "X4i", "X5r", "X5s", "X5e", "X6a", "X6b", "X7", "X8d0",
        "X8d2", "X9", "X9b", "X9c", "X10a", "X10b"]
HOLD = 20       # the longest any hold or wait may take, in seconds


# ============================================================== the parent

def run_rows(rows):
    failed = []
    for row in rows:
        child = subprocess.Popen(
            [sys.executable, os.path.abspath(__file__), "--row", row],
            cwd=HERE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            start_new_session=True)
        try:
            out, _ = child.communicate(timeout=180)
        except subprocess.TimeoutExpired:
            out, _ = b"", None
        finally:
            # Whatever of the row is left (a tool a revert left running):
            # the row's own process group, which only it started.
            try:
                os.killpg(child.pid, 9)
            except OSError:
                pass
        if child.returncode is None:
            out = out + child.communicate()[0] + b"\nTIMEOUT\n"
        text = out.decode("utf-8", "replace")
        print(text, end="" if text.endswith("\n") else "\n")
        if "ROW %s: " % row not in text:
            print("CRASH %s (exit code %s): no row summary" % (row,
                                                              child.returncode))
            failed.append(row)
        elif child.returncode != 0:
            failed.append(row)
    print()
    if failed:
        print("FAILED: " + ", ".join(failed))
        return 1
    print("exit_probe: all checks passed")
    return 0


if __name__ == "__main__" and sys.argv[1:2] != ["--row"]:
    wanted = sys.argv[1:] or ROWS
    unknown = [r for r in wanted if r not in ROWS]
    if unknown:
        print("exit_probe: unknown row(s) %s; rows: %s"
              % (" ".join(unknown), " ".join(ROWS)))
        sys.exit(2)
    sys.exit(run_rows(wanted))


# ============================================================ one row (child)

ROW = sys.argv[2]
from print_fixture import *                     # noqa: E402,F401,F403
import print_fixture                            # noqa: E402
import sublime                                  # noqa: E402
import PdfPane.core.pdfpane as P                # noqa: E402

PRIV = os.path.join(TMP, "private temp")
os.makedirs(PRIV)
tempfile.tempdir = PRIV         # every scratch folder of this row is in here
window = Window()
sublime._windows[:] = [window]


def mutool():
    return sorted(n for n in os.listdir(PRIV)
                  if n.startswith(R.SCRATCH_PREFIX))


def locks():
    return sorted(n for n in os.listdir(FOLDER)
                  if n.startswith(printout.INSTANCE_PREFIX))


def here_is_main():
    return threading.current_thread() is threading.main_thread()


# ------------------------------------------------------------ the recorder

CALLS = []          # (thread name, on the main thread?, what)
DICT_PROTOCOL = ("get", "set", "__getitem__", "__setitem__", "__contains__",
                 "erase")


def fixture_classes():
    for module in (sublime, print_fixture):
        for value in list(vars(module).values()):
            if not isinstance(value, type) \
                    or value.__module__ != module.__name__:
                continue
            if issubclass(value, enum.Enum) or issubclass(
                    value, (importlib.abc.Loader,
                            importlib.abc.MetaPathFinder)):
                continue
            yield value


def recorder(original, what, by_name=False):
    def record(*args, **kwargs):
        name = what
        if by_name:
            if str(args[1]).startswith("__"):
                return original(*args, **kwargs)
            name = "%s(%r)" % (what, args[1])
        here = threading.current_thread()
        CALLS.append((here.name, here_is_main(), name))
        if here_is_main():
            raise RuntimeError("the API is shut down: %s" % name)
        return original(*args, **kwargs)
    return record


def api_down():
    """The recorder in place; -> what api_up() puts back."""
    saved = []
    for name, value in list(vars(sublime).items()):
        if not name.startswith("_") and isinstance(value, types.FunctionType):
            saved.append((sublime, name, value))
            setattr(sublime, name, recorder(value, "sublime." + name))
    for cls in fixture_classes():
        for name, value in list(vars(cls).items()):
            if isinstance(value, types.FunctionType):
                saved.append((cls, name, value))
                setattr(cls, name, recorder(
                    value, "%s.%s" % (cls.__name__, name),
                    by_name=name == "__getattr__"))
        if issubclass(cls, dict):
            for name in DICT_PROTOCOL:
                original = getattr(cls, name, None)
                if name in vars(cls) or original is None:
                    continue
                saved.append((cls, name, None))
                setattr(cls, name, recorder(original, "%s.%s"
                                            % (cls.__name__, name)))
    return saved


def api_up(saved):
    for owner, name, value in reversed(saved):
        if value is None:
            delattr(owner, name)
        else:
            setattr(owner, name, value)


def exit_now():
    """on_exit as Sublime calls it at its exit, the recorder already in
    place: stdout and stderr one StringIO, restored at the return. ->
    (what was printed, what was raised or None, seconds)."""
    out = io.StringIO()
    so, se = sys.stdout, sys.stderr
    sys.stdout = sys.stderr = out
    raised = None
    t0 = time.monotonic()
    try:
        P.PdfPaneListener().on_exit()
    except BaseException as e:          # noqa: B036 -- what escaped
        raised = e
    finally:
        took = time.monotonic() - t0
        sys.stdout, sys.stderr = so, se
    return out.getvalue(), raised, took


def quiet_exit(out, raised, label):
    """X5's own checks on one exit: no main-thread call, nothing printed,
    nothing raised."""
    main = [c[2] for c in CALLS if c[1]]
    check("X5 %s: no API call on the main thread" % label, not main, main)
    check("X5 %s: nothing printed (Sublime deletes its log)" % label,
          out == "", out[-600:])
    check("X5 %s: on_exit raised nothing" % label, raised is None,
          repr(raised))


def thread_silence(label):
    other = [c for c in CALLS if not c[1]]
    check("X5 %s: no API call from the job's threads" % label, not other,
          other)


# --------------------------------------------------------------- helpers

def prime():
    """Every row's start: this generation's scratch folder made, and
    reading places dirtied (what a planted save_places would write)."""
    R.scratch_folder()
    V.places()
    V.remember_page(os.path.join(TMP, "read.pdf"), 7)


def running_job(backend, pages=2):
    view, _viewer = pdf_tab(window, backend=backend, pages=pages)
    html_print(view)
    job = PR._job
    if job is None or job.thread is None:
        raise RuntimeError("no print job started")
    return job


def on_job_thread(job):
    return threading.current_thread() is job.thread


def held(job, real, reached, gate, when=lambda *a, **k: True, after=False):
    """`real`, blocking on the job's own thread (only) when `when(args)`
    holds: before the call, or `after` it (`when` asked then). Once."""
    fired = []

    def hold(args, kwargs):
        if on_job_thread(job) and not fired and when(*args, **kwargs):
            fired.append(1)
            reached.set()
            gate.wait(HOLD)

    def wrapper(*args, **kwargs):
        if not after:
            hold(args, kwargs)
        result = real(*args, **kwargs)
        if after:
            hold(args, kwargs)
        return result
    return wrapper


def sleeper():
    """A FakeBackend whose chunk runs a real tool through the job's runner:
    -> (backend, the runners seen)."""
    runners = []

    def hook(runner, pages):
        runners.append(runner)
        runner.run(["sleep", "30"])
    return FakeBackend(hook=hook), runners


def registered(runners):
    return bool(runners) and bool(runners[0].procs)


def end_job(job, gates=()):
    """The row's end: every hold released, the job's thread ended, any tool
    of it killed."""
    for gate in gates:
        gate.set()
    if job is not None:
        job.cancel()
        job.runner.kill_all(5)
        ended = wait_job(job, HOLD)
        check("teardown: the job's thread ended", ended)


def join(job):
    job.thread.join(HOLD)
    return not job.thread.is_alive()


def folder_names(job):
    try:
        return sorted(os.listdir(job.folder))
    except OSError:
        return None


# ------------------------------------------------------------------ rows

def row_X2():
    prime()
    held_file = R._scratch[1]
    check("X2 setup: a scratch folder", len(mutool()) == 1, mutool())
    saved = api_down()
    out, raised, _ = exit_now()
    api_up(saved)
    check("X2 no pdfpane-mutool-* folder after on_exit", not mutool(),
          mutool())
    check("X2 the renderer is stopped (_exiting)", R._exiting is True)
    check("X2 the held lock file is closed", held_file.closed)
    try:
        R.scratch_folder()
        late = "made"
    except SystemExit:
        late = "SystemExit"
    check("X2 a late scratch use raises SystemExit and makes nothing",
          late == "SystemExit" and not mutool(), (late, mutool()))
    quiet_exit(out, raised, "X2")


def row_X3():
    prime()
    PR.instance_id()
    lock = PR._instance[1]
    check("X3 setup: an instance lock file", len(locks()) == 1, locks())
    saved = api_down()
    out, raised, _ = exit_now()
    api_up(saved)
    check("X3 no pdfpane-instance-*.lock after on_exit", not locks(),
          locks())
    check("X3 no instance held", PR._instance == [None, None], PR._instance)
    check("X3 the old lock file object is closed", lock.closed)
    quiet_exit(out, raised, "X3")


def row_X4a():
    prime()
    backend, runners = sleeper()
    job = running_job(backend)
    halt_reached, halt_gate = threading.Event(), threading.Event()
    job._halt = held(job, job._halt, halt_reached, halt_gate)
    check("X4a setup: opened, its tool registered",
          wait_for(lambda: job.opened and registered(runners), HOLD))
    started = list(runners[0].procs)
    saved = api_down()
    out, raised, _ = exit_now()
    at_return = (job.final, [s.stopped for s in started])
    gone = time.monotonic() + 1.0
    while time.monotonic() < gone and any(s.p.returncode is None
                                          for s in started):
        time.sleep(0.01)
    reaped = [s.p.returncode is not None for s in started]
    check("X4a at return: final cancelled", at_return[0] == "cancelled",
          at_return[0])
    check("X4a at return: every registered run stopped",
          bool(started) and all(at_return[1]), at_return[1])
    check("X4a the sleep is gone within 1 s of the return",
          bool(started) and all(reaped), reaped)
    quiet_exit(out, raised, "X4a")
    halt_gate.set()
    check("X4a the job's thread ended", join(job))
    api_up(saved)
    thread_silence("X4a")
    end_job(job)


def row_X4b():
    prime()
    entered, release = threading.Event(), threading.Event()
    left = []

    def hook(runner, pages):
        entered.set()
        release.wait(HOLD)
        left.append(1)
    job = running_job(FakeBackend(hook=hook))
    check("X4b setup: opened, the chunk in the hook",
          wait_for(lambda: job.opened and entered.is_set(), HOLD))
    saved = api_down()
    out, raised, _ = exit_now()
    state = job_state(job)["state"]
    check("X4b at return: the page says cancelled", state == "cancelled",
          state)
    check("X4b ... while the chunk is still in the hook (the exit wrote it)",
          not left and job.thread.is_alive(), (left, job.thread.is_alive()))
    quiet_exit(out, raised, "X4b")
    release.set()
    check("X4b the job's thread ended", join(job))
    api_up(saved)
    thread_silence("X4b")
    end_job(job)


def row_X4c():
    prime()
    backend = FakeBackend()
    entered, release = threading.Event(), threading.Event()
    real_geometry = backend.geometry

    def geometry(pdf, password=None):
        entered.set()
        release.wait(HOLD)
        return real_geometry(pdf, password)
    backend.geometry = geometry
    job = running_job(backend)
    check("X4c setup: the job held in geometry, before its first state",
          entered.wait(HOLD) and not job.opened
          and folder_names(job) is not None
          and printout.STATE not in folder_names(job), folder_names(job))
    saved = api_down()
    out, raised, _ = exit_now()
    names = folder_names(job) or []
    check("X4c at return: no state.js and no state.tmp in the folder",
          printout.STATE not in names and printout.STATE_TMP not in names,
          names)
    check("X4c at return: final cancelled", job.final == "cancelled",
          job.final)
    quiet_exit(out, raised, "X4c")
    release.set()
    check("X4c the job's thread ended", join(job))
    api_up(saved)
    thread_silence("X4c")
    end_job(job)


def row_X4d():
    prime()
    backend, runners = sleeper()
    job = running_job(backend)
    check("X4d setup: opened, its tool registered",
          wait_for(lambda: job.opened and registered(runners), HOLD))
    reached, gate = threading.Event(), threading.Event()
    real_unlink = printout.unlink_ours
    printout.unlink_ours = held(job, real_unlink, reached, gate)
    job.cancel()                        # the reader's Cancel
    check("X4d setup: the job's thread in its _clear, final cancelled",
          reached.wait(HOLD) and job.final == "cancelled", job.final)
    saved = api_down()
    out, raised, _ = exit_now()
    state = job_state(job)["state"]
    check("X4d at return: the page says cancelled", state == "cancelled",
          state)
    quiet_exit(out, raised, "X4d")
    gate.set()
    check("X4d the job's thread ended", join(job))
    api_up(saved)
    thread_silence("X4d")
    printout.unlink_ours = real_unlink
    end_job(job)


def row_X4e():
    prime()
    job = running_job(FakeBackend(), pages=3)
    reached, gate = threading.Event(), threading.Event()
    job._state = held(job, job._state, reached, gate,
                      when=lambda st, reason="": st == "done")
    check("X4e setup: done claimed, its state not yet written",
          wait_for(reached.is_set, HOLD) and job.final == "done",
          job.final)
    saved = api_down()
    out, raised, _ = exit_now()
    seen = job_state(job)
    check("X4e at return: the page says done, every page listed",
          seen["state"] == "done" and seen["done"] == [1, 2, 3],
          (seen["state"], seen["done"]))
    quiet_exit(out, raised, "X4e")
    gate.set()
    check("X4e the job's thread ended", join(job))
    api_up(saved)
    end_job(job)


def row_X4f():
    prime()
    job = running_job(FakeBackend())
    first, first_gate = threading.Event(), threading.Event()
    second, second_gate = threading.Event(), threading.Event()
    real_state = printout.state

    def running_after_open(done, failed, total, st, reason=""):
        return st == "running" and job.opened
    printout.state = held(job, real_state, first, first_gate,
                          when=running_after_open)
    job._state = held(job, job._state, second, second_gate,
                      when=lambda st, reason="": st == "running"
                      and first.is_set(), after=True)
    check("X4f setup: a running write, after the open, holding the state "
          "lock", wait_for(first.is_set, HOLD) and job.final is None,
          job.final)
    timer = threading.Timer(0.2, first_gate.set)
    saved = api_down()
    timer.start()
    out, raised, took = exit_now()
    second.wait(HOLD)                   # the thread's running write is done
    state = job_state(job)["state"]
    check("X4f on_exit waited for the state lock",
          took >= 0.15, round(took, 3))
    check("X4f state.js once both wrote: cancelled, never running over it",
          state == "cancelled", state)
    quiet_exit(out, raised, "X4f")
    second_gate.set()
    check("X4f the job's thread ended", join(job))
    api_up(saved)
    thread_silence("X4f")
    printout.state = real_state
    end_job(job)


def row_X4g1():
    prime()
    backend, runners = sleeper()
    job = running_job(backend)
    check("X4g1 setup: opened, its tool registered",
          wait_for(lambda: job.opened and registered(runners), HOLD))
    halt_reached, halt_gate = threading.Event(), threading.Event()
    job._halt = held(job, job._halt, halt_reached, halt_gate)
    after_clear = []
    real_clear = job._clear

    def clear(keep):
        real_clear(keep)
        after_clear.append(folder_names(job))
    job._clear = clear
    job.cancel()
    check("X4g1 setup: the job's thread in its _halt",
          halt_reached.wait(HOLD))
    tmp = os.path.join(job.folder, printout.STATE_TMP)
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("pdfpanePrint({})")     # a write under way elsewhere
    halt_gate.set()
    check("X4g1 the job's thread ended", wait_job(job, HOLD))
    kept = after_clear[0] if after_clear else None
    check("X4g1 _clear(keep=(page, state)) kept the state.tmp",
          kept is not None and printout.STATE_TMP in kept, kept)
    # A stray one left by a write the host's death cut short: the folder is
    # still ours to the next sweep, and goes whole.
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("pdfpanePrint({})")
    PR.sweep_now(keep_latest=True, take=False)
    check("X4g1 the next sweep takes a cancelled folder holding a state.tmp",
          not os.path.exists(job.folder), folder_names(job))
    end_job(job)


def row_X4g2():
    prime()
    backend, runners = sleeper()
    job = running_job(backend)
    check("X4g2 setup: opened, its tool registered",
          wait_for(lambda: job.opened and registered(runners), HOLD))
    first_refusal, cleared = threading.Event(), threading.Event()
    real_clear = job._clear

    def clear(keep):
        # The job's thread, woken by the exit's kill, clears only once the
        # exit's state.tmp is written and its first replace refused.
        first_refusal.wait(HOLD)
        try:
            real_clear(keep)
        finally:
            cleared.set()
    job._clear = clear
    real_replace = os.replace
    refused = []

    def replace(src, dst, *a, **k):
        # The browser holds state.js against the exit's write (Windows)
        # until the job's thread has run its _clear -- within the write's
        # 20 tries, whatever happens.
        if here_is_main() and os.path.basename(str(dst)) == printout.STATE \
                and not cleared.is_set() and len(refused) < 18:
            refused.append(1)
            first_refusal.set()
            raise PermissionError(13, "held by the browser", dst)
        return real_replace(src, dst, *a, **k)
    os.replace = replace
    saved = api_down()
    try:
        out, raised, _ = exit_now()
    finally:
        os.replace = real_replace
    state = job_state(job)["state"]
    check("X4g2 setup: the exit's write was refused until the thread's "
          "_clear returned", bool(refused) and cleared.is_set(),
          (len(refused), cleared.is_set()))
    check("X4g2 at return: no FileNotFoundError",
          "FileNotFoundError" not in out, out[-600:])
    check("X4g2 at return: the page says cancelled", state == "cancelled",
          state)
    quiet_exit(out, raised, "X4g2")
    check("X4g2 the job's thread ended", join(job))
    api_up(saved)
    thread_silence("X4g2")
    end_job(job)


WORDS = "the probe's words for a failure"


def row_X4h():
    prime()

    def hook(runner, pages):
        raise R.PrintFailed(WORDS, "the tool's own text")
    job = running_job(FakeBackend(hook=hook))
    reached, gate = threading.Event(), threading.Event()
    job._claim = held(job, job._claim, reached, gate,
                      when=lambda state: state == "failed", after=True)
    with quiet():                       # the job's own console line
        claimed = wait_for(reached.is_set, HOLD)
    check("X4h setup: failed claimed in _stop, its state not yet written",
          claimed and job.final == "failed", job.final)
    before = job_state(job)
    saved = api_down()
    out, raised, _ = exit_now()
    seen = job_state(job)               # before the release: the exit's
    check("X4h setup: before the exit, the page still said running",
          before["state"] == "running", before["state"])
    check("X4h at return: failed, with the thread's words",
          seen["state"] == "failed" and seen["reason"] == WORDS,
          (seen["state"], seen["reason"]))
    quiet_exit(out, raised, "X4h")
    gate.set()
    check("X4h the job's thread ended", join(job))
    api_up(saved)
    end_job(job)


class HeldWake:
    """The job's wake Event, whose wait() holds the job's thread once, the
    first time it waits with state.js written -- in _open, before open_it
    has run."""

    def __init__(self, job, real, reached, gate):
        self.job, self.real = job, real
        self.reached, self.gate = reached, gate
        self.fired = False

    def set(self):
        self.real.set()

    def clear(self):
        self.real.clear()

    def is_set(self):
        return self.real.is_set()

    def wait(self, timeout=None):
        if on_job_thread(self.job) and not self.fired and os.path.exists(
                os.path.join(self.job.folder, printout.STATE)):
            self.fired = True
            self.reached.set()
            self.gate.wait(HOLD)
            return self.real.is_set()
        return self.real.wait(timeout)


def row_X4i():
    prime()
    job = running_job(FakeBackend())
    reached, gate = threading.Event(), threading.Event()
    job.wake = HeldWake(job, job.wake, reached, gate)
    held_in_open = reached.wait(HOLD)       # no drain: open_it not yet run
    sublime.drain()                         # open_it: the browser opens
    check("X4i setup: open_it ran, the job's thread held in _open's wait",
          held_in_open and len(BROWSER.opened) == 1
          and job.final is None, (held_in_open, len(BROWSER.opened)))
    saved = api_down()
    out, raised, _ = exit_now()
    state = job_state(job)["state"]
    check("X4i at return: the page says cancelled", state == "cancelled",
          state)
    quiet_exit(out, raised, "X4i")
    gate.set()
    check("X4i the job's thread ended", join(job))
    api_up(saved)
    thread_silence("X4i")
    end_job(job)


def row_X5e():
    prime()
    backend, runners = sleeper()
    job = running_job(backend)
    halt_reached, halt_gate = threading.Event(), threading.Event()
    job._halt = held(job, job._halt, halt_reached, halt_gate)
    check("X5e setup: opened, its tool registered, an instance lock file",
          wait_for(lambda: job.opened and registered(runners), HOLD)
          and len(locks()) == 1, locks())
    started = list(runners[0].procs)
    real_write = job._write_final

    def write_final():
        if here_is_main():
            raise SystemExit("planted by exit_probe in end_at_exit")
        return real_write()
    job._write_final = write_final
    saved = api_down()
    out, raised, _ = exit_now()
    stopped = [s.stopped for s in started]
    check("X5e a SystemExit inside end_at_exit: on_exit returns",
          raised is None, repr(raised))
    check("X5e ... the instance lock still goes", not locks(), locks())
    check("X5e ... the tool was killed", bool(started) and all(stopped),
          stopped)
    check("X5e ... the scratch folder still goes", not mutool(), mutool())
    check("X5e ... printing's own failure line is in the StringIO",
          "PdfPane: end_at_exit failed:" in out
          and "planted by exit_probe in end_at_exit" in out, out[-400:])
    main = [c[2] for c in CALLS if c[1]]
    check("X5 X5e: no API call on the main thread", not main, main)
    halt_gate.set()
    check("X5e the job's thread ended", join(job))
    api_up(saved)
    end_job(job)


def raising_step(kind):
    def at_exit():
        raise kind("planted by exit_probe")
    return at_exit


def row_X5(label, kind):
    prime()
    PR.at_exit = raising_step(kind)
    saved = api_down()
    out, raised, _ = exit_now()
    api_up(saved)
    check("X5 %s: a raising step 1 (%s): on_exit returns" % (
        label, kind.__name__), raised is None, repr(raised))
    check("X5 %s: ... step 3 still ran, the folder is gone" % label,
          not mutool(), mutool())
    check("X5 %s: ... the traceback is in the StringIO" % label,
          "planted by exit_probe" in out and kind.__name__ in out,
          out[-400:])
    main = [c[2] for c in CALLS if c[1]]
    check("X5 %s: no API call on the main thread" % label, not main, main)


def row_X5r():
    row_X5("X5r", RuntimeError)


def row_X5s():
    row_X5("X5s", SystemExit)


def row_X6(label, unload_first):
    prime()
    backend, runners = sleeper()
    job = running_job(backend)
    check("%s setup: opened, its tool registered" % label,
          wait_for(lambda: job.opened and registered(runners), HOLD))
    halt_reached, halt_gate = threading.Event(), threading.Event()
    job._halt = held(job, job._halt, halt_reached, halt_gate)
    check("%s setup: an instance lock file" % label, len(locks()) == 1,
          locks())
    raised, printed = [], []

    def unload():
        # What boot's plugin_unloaded runs of these two, API up.
        with quiet() as said:
            for step in (PR.plugin_unloaded, R.release_scratch):
                try:
                    step()
                except BaseException as e:      # noqa: B036
                    raised.append(e)
        printed.append(said.getvalue())

    def exits(times):
        saved = api_down()
        for _ in range(times):
            out, escaped, _ = exit_now()
            printed.append(out)
            if escaped is not None:
                raised.append(escaped)
        api_up(saved)

    if unload_first:
        unload()
        check("%s setup: the job's thread in its _halt" % label,
              halt_reached.wait(HOLD))
        exits(1)
    else:
        exits(2)
        check("%s setup: the job's thread in its _halt" % label,
              halt_reached.wait(HOLD))
        unload()
    check("%s none raised" % label, not raised, raised)
    check("%s nothing printed" % label, not "".join(printed),
          "".join(printed)[-600:])
    check("%s no scratch folder and no instance lock came back" % label,
          not mutool() and not locks(), (mutool(), locks()))
    check("%s the cancelled job's folder stays while its thread lives"
          % label, job.thread.is_alive() and os.path.isdir(job.folder)
          and PR._running_folder == os.path.basename(job.folder),
          (job.thread.is_alive(), PR._running_folder))
    main = [c[2] for c in CALLS if c[1]]
    check("X5 %s: no API call on the main thread" % label, not main, main)
    end_job(job, (halt_gate,))


def row_X6a():
    row_X6("X6a", unload_first=False)


def row_X6b():
    row_X6("X6b", unload_first=True)


def row_X7():
    prime()
    job = running_job(FakeBackend())
    reached, gate = threading.Event(), threading.Event()
    real_clear_scratch = printout.clear_scratch
    printout.clear_scratch = held(job, real_clear_scratch, reached, gate)
    check("X7 setup: done claimed, the thread before its _mark(done)",
          wait_for(reached.is_set, HOLD) and job.final == "done", job.final)
    check("X7 setup: one instance lock file", len(locks()) == 1, locks())
    saved = api_down()
    out, raised, _ = exit_now()
    check("X7 at return: no instance lock file", not locks(), locks())
    quiet_exit(out, raised, "X7")
    gate.set()
    check("X7 the job's thread ended", join(job))
    api_up(saved)
    printout.clear_scratch = real_clear_scratch
    check("X7 after the thread ended: still no instance lock file",
          not locks(), (locks(), PR._instance[0]))
    end_job(job)


# ---------------------------------------- X9: the start gate (E1)

def windows_fakes():
    """tests/windows_fakes.py, by path (tests/ is not a package): the same
    fakes test_killable's Windows rows use."""
    path = os.path.join(print_fixture.REPO, "tests", "windows_fakes.py")
    spec = importlib.util.spec_from_file_location("windows_fakes", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


WF = windows_fakes()
WSL = ["wsl.exe", "-e", "mutool"]


def stand_in_windows(**answers):
    """This row's renderer as on Windows (test_killable's _Windows): the
    real _JobApi of this R over fake DLLs, a fake Popen, one call log. The
    fake tool's pipes and exit wait for the row's end. -> (call log, the
    events that end the fake tools)."""
    calls = WF._Calls()
    ends = threading.Event(), threading.Event()
    R._ON_WINDOWS = True
    R._JOBS = WF.job_api(R, calls, **answers)
    R.subprocess = WF.fake_subprocess(
        lambda argv, **kw: WF.FakePopen(calls, argv, eof=ends[0],
                                        exits=ends[1], **kw))
    return calls, ends


def late_start(label):
    """A wsl.exe start on a thread of its own, after the exit: -> (the
    thread ended, what it made or the SystemExit's text, the exceptions
    threading's hook saw, what was printed)."""
    box, hooked = [], []

    def start():
        try:
            box.append(R._Started(list(WSL)))
        except SystemExit as e:
            box.append(str(e))
            raise
    hook = threading.excepthook
    threading.excepthook = lambda args: hooked.append(args.exc_type)
    thread = threading.Thread(target=start, name=label, daemon=True)
    try:
        with quiet() as said:
            thread.start()
            thread.join(HOLD)
    finally:
        threading.excepthook = hook
    return not thread.is_alive(), box, hooked, said.getvalue()


def row_X9():
    prime()
    reached, release = threading.Event(), threading.Event()

    def assign(*args):
        reached.set()
        release.wait(HOLD)
        return 1
    calls, ends = stand_in_windows(AssignProcessToJobObject=assign)
    box = {}

    def start():
        try:
            box["started"] = R._Started(list(WSL))
        except BaseException as e:          # noqa: B036
            box["raised"] = e
    worker = threading.Thread(target=start, name="X9 start", daemon=True)
    worker.start()
    check("X9 setup: a wsl.exe start parked between its suspended Popen "
          "and its resume", reached.wait(HOLD) and calls.names()
          == ["CreateJobObjectW", "Popen", "AssignProcessToJobObject"],
          calls.names())
    timer = threading.Timer(0.2, release.set)
    saved = api_down()
    timer.start()
    out, raised, took = exit_now()
    calls.append(("on_exit returned",))
    names = calls.names()
    check("X9 on_exit returned after the release", took >= 0.15,
          round(took, 3))
    check("X9 ... NtResumeProcess logged before its return",
          "NtResumeProcess" in names and names.index("NtResumeProcess")
          < names.index("on_exit returned"), names)
    worker.join(HOLD)
    started = box.get("started")
    check("X9 the start was resumed in its job",
          started is not None and started.job == WF.JOB, box)
    check("X9 the gate closed, nothing left counted",
          R._gate_closed is True and R._unresumed == 0,
          (R._gate_closed, R._unresumed))
    check("X9 X2's folder is gone", not mutool(), mutool())
    quiet_exit(out, raised, "X9")
    api_up(saved)
    timer.join(HOLD)
    for end in ends:
        end.set()


def row_X9b():
    prime()
    calls, ends = stand_in_windows()
    saved = api_down()
    out, raised, _ = exit_now()
    quiet_exit(out, raised, "X9b")
    ended, box, hooked, said = late_start("X9b late start")
    check("X9b a wsl.exe start after the exit: its thread ends by SystemExit",
          ended and box == ["PdfPane: the process is exiting"]
          and hooked == [SystemExit], (ended, box, hooked))
    check("X9b ... nothing made (the call log is empty)", calls == [],
          calls)
    check("X9b ... nothing printed", said == "", said[-600:])
    main = [c[2] for c in CALLS if c[1]]
    check("X5 X9b: no API call on the main thread", not main, main)
    api_up(saved)
    for end in ends:
        end.set()


class GatedGeometry:
    """A backend whose geometry() is a non-script wsl.exe run (Poppler's
    pdfinfo's shape): through the stand-ins it reaches the start gate
    itself, not _in_scratch. Records its thread and what it raised."""

    def __init__(self):
        self.entered = threading.Event()
        self.threads, self.raised = [], []

    def geometry(self, pdf, password=None):
        self.threads.append(threading.current_thread())
        self.entered.set()
        try:
            return R.run(["wsl.exe", "-e", "pdfinfo", pdf])
        except BaseException as e:          # noqa: B036
            self.raised.append(e)
            raise


def row_X9c():
    prime()
    calls, ends = stand_in_windows()
    saved = api_down()
    out, raised, _ = exit_now()
    quiet_exit(out, raised, "X9c")
    back = GatedGeometry()
    ask = P._Ask(window, None, os.path.join(TMP, "read.pdf"))
    before = len(CALLS)
    with quiet() as said:
        P._probe(ask, back, None)
        entered = back.entered.wait(HOLD)
        for thread in back.threads:
            thread.join(HOLD)
    ended = entered and not any(t.is_alive() for t in back.threads)
    check("X9c setup: the probe's geometry ran on its own thread, ended",
          ended and back.threads
          and back.threads[0] is not threading.main_thread(),
          (entered, back.threads))
    check("X9c ... it met the gate's refusal (nothing made)",
          [str(e) for e in back.raised] == ["PdfPane: the process is exiting"]
          and all(type(e) is SystemExit for e in back.raised)
          and calls == [], (back.raised, calls))
    check("X9c ... the probe ended silently: nothing printed",
          said.getvalue() == "", said.getvalue()[-600:])
    timers = [c for c in CALLS[before:] if "set_timeout" in c[2]]
    check("X9c ... and no set_timeout", not timers, timers)
    main = [c[2] for c in CALLS if c[1]]
    check("X5 X9c: no API call on the main thread", not main, main)
    api_up(saved)
    for end in ends:
        end.set()


# ------------------------------------------- X8: Sublime's own dispatch

DISPATCH = ("add_profiling", "trap_exceptions", "decorate_handler",
            "el_callbacks", "Summary", "on_exit")


def sublime_dispatch(path):
    """Sublime's own exit dispatch, read from its sublime_plugin.py by ast,
    never copied into this repository: {name: object}."""
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read(), path)
    nodes = [n for n in tree.body
             if isinstance(n, (ast.FunctionDef, ast.ClassDef))
             and n.name in DISPATCH]
    missing = set(DISPATCH) - {n.name for n in nodes}
    if missing:
        raise RuntimeError("%s defines no %s" % (path, sorted(missing)))
    space = {"io": io, "os": os, "sys": sys, "time": time,
             "traceback": traceback, "profile": {},
             "all_callbacks": {"on_exit": []},
             "__name__": "sublime_plugin_dispatch"}
    code = compile(ast.Module(body=nodes, type_ignores=[]), path, "exec",
                   flags=__future__.annotations.compiler_flag,
                   dont_inherit=True)
    exec(code, space)
    return space


class Sentinel:
    """Another package's listener, registered after PdfPane's."""
    ran = []

    def on_exit(self):
        Sentinel.ran.append(True)


def sublime_exit(space):
    """Sublime's on_exit over PdfPane's listener and the sentinel, each
    class decorated as load_module decorates it. -> (the log's text or None
    when Sublime deleted it, what escaped or None)."""
    for cls in (P.PdfPaneListener, Sentinel):
        space["decorate_handler"](cls, "on_exit")
    space["all_callbacks"]["on_exit"][:] = [P.PdfPaneListener(), Sentinel()]
    log = os.path.join(TMP, "exit.log")
    open(log, "w").close()              # Sublime makes it before the call
    so, se = sys.stdout, sys.stderr
    escaped = None
    try:
        space["on_exit"](log)
    except BaseException as e:          # noqa: B036
        escaped = e
    finally:
        sys.stdout, sys.stderr = so, se     # Sublime's never puts them back
    if not os.path.exists(log):
        return None, escaped
    with open(log, encoding="utf-8") as f:
        return f.read(), escaped


def row_X8(label, planted):
    path = os.environ.get("PDFPANE_SUBLIME_PLUGIN")
    if not path:
        print("%s SKIPPED (no PDFPANE_SUBLIME_PLUGIN)" % label)
        return
    space = sublime_dispatch(path)
    prime()
    PR.instance_id()
    if planted:
        PR.at_exit = raising_step(SystemExit)
    saved = api_down()
    text, escaped = sublime_exit(space)
    api_up(saved)
    main = [c[2] for c in CALLS if c[1]]
    if not planted:
        check("X8d0 a normal exit: Sublime deleted its log", text is None,
              text)
        check("X8d0 ... the next package's on_exit ran, nothing escaped",
              Sentinel.ran and escaped is None, (Sentinel.ran, escaped))
        check("X8d0 ... no scratch folder and no instance lock left",
              not mutool() and not locks(), (mutool(), locks()))
    else:
        check("X8d2 step 1 raising SystemExit: step 3 ran, the folder gone",
              not mutool(), mutool())
        check("X8d2 ... the next package's on_exit ran, nothing escaped",
              Sentinel.ran and escaped is None,
              (Sentinel.ran, type(escaped).__name__))
        check("X8d2 ... Sublime's log holds the traceback",
              text is not None and "SystemExit" in text
              and "planted by exit_probe" in text, text)
    check("X5 %s: no API call on the main thread" % label, not main, main)


def row_X8d0():
    row_X8("X8d0", planted=False)


def row_X8d2():
    row_X8("X8d2", planted=True)


# ---------------------------------------- X10: the readers (R-READ-END)

SLEEPER = ("import os, sys, time\n"
           "open(sys.argv[1], 'w').write(str(os.getpid()))\n"
           "time.sleep(60)\n")


def sleeping_run(group, name, **kwargs):
    """run_bytes of a 60 s sleeper on a thread of its own -- inside
    `group`'s reading() when one is given -- that writes its pid to
    TMP/<name>: -> (thread, box, the pid file)."""
    pid_file = os.path.join(TMP, name)
    box = {}

    def go():
        argv = [sys.executable, "-c", SLEEPER, pid_file]
        if group is None:
            box["value"] = R.run_bytes(argv, timeout=60, **kwargs)
        else:
            with group.reading():
                box["value"] = R.run_bytes(argv, timeout=60, **kwargs)
    thread = threading.Thread(target=go, daemon=True, name="X10 " + name)
    thread.start()
    return thread, box, pid_file


def pid_of(pid_file):
    if not wait_for(lambda: os.path.exists(pid_file)
                    and open(pid_file).read().strip(), HOLD):
        return None
    return int(open(pid_file).read())


def pid_alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:
        with open("/proc/%d/stat" % pid) as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return True


def row_X10a():
    prime()
    group = R.Readers()             # a Viewer's (Viewer.readers)
    thread, box, pid_file = sleeping_run(group, "reader.pid")
    pid = pid_of(pid_file)
    check("X10a setup: the reader runs, enlisted",
          pid is not None and len(group.live) == 1, (pid, group.live))
    runs = list(group.live)
    saved = api_down()
    out, raised, took = exit_now()
    at_return = [started.stopped for started in runs]
    thread.join(HOLD)
    api_up(saved)
    check("X10a at return: the reader was stopped", at_return == [True],
          at_return)
    check("X10a on_exit waited for no reader (< 1 s)", took < 1.0, took)
    check("X10a the reader's run returned, said as a stop",
          not thread.is_alive() and box.get("value", (0, b"", ""))[2]
          .startswith("STOPPED: "), box)
    gone = time.monotonic() + 1.0
    while time.monotonic() < gone and pid is not None and pid_alive(pid):
        time.sleep(0.01)
    check("X10a the reader's process is gone within 1 s",
          pid is not None and not pid_alive(pid), pid)
    # No reader starts after the exit, in this group or any other.
    late, late_box, late_file = sleeping_run(R.Readers(), "late.pid")
    late.join(HOLD)
    check("X10a a reader after on_exit is refused, nothing started",
          late_box.get("value", (0, b"", ""))[2].startswith("ReadersEnded")
          and not os.path.exists(late_file), late_box)
    quiet_exit(out, raised, "X10a")


def row_X10b():
    prime()
    thread, box, pid_file = sleeping_run(None, "writer.pid", until_eof=True)
    pid = pid_of(pid_file)
    check("X10b setup: the writer runs", pid is not None, pid)
    saved = api_down()
    out, raised, _ = exit_now()
    api_up(saved)
    time.sleep(1.0)
    check("X10b the writer still runs 1 s after on_exit",
          pid is not None and pid_alive(pid) and thread.is_alive(), pid)
    quiet_exit(out, raised, "X10b")
    if pid is not None:
        os.kill(pid, 9)
    thread.join(HOLD)


# ------------------------------------------------------------------ main

try:
    globals()["row_" + ROW]()
except BaseException:                   # noqa: B036
    traceback.print_exc()
    print("CRASH %s" % ROW)
    shutil.rmtree(TMP, ignore_errors=True)
    os._exit(3)
shutil.rmtree(TMP, ignore_errors=True)
print("ROW %s: %s" % (ROW, "FAILED: " + ", ".join(print_fixture.FAILURES)
                      if print_fixture.FAILURES else "all checks passed"))
sys.exit(1 if print_fixture.FAILURES else 0)

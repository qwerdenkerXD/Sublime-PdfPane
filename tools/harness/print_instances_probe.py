"""Probe: two Sublime instances printing into one temp folder.

His main Sublime and the dev rig's portable one share %TEMP%, so a sweep
must never take a print another instance is running or may still be
showing (review round 4, G1). Two REAL processes here: this one is B, and
it starts A as a child running the same fakes (print_fixture.py) on the
same folder. Ownership is by OS locks (printout, "whose folder it is"),
and a lock is the OS's to let go of when a process dies -- which is why A
is killed with SIGKILL, not asked to stop.

  * A finishes two prints and starts a third that stays running (the
    third's start took the first, A's own, as a start does);
  * B prints, and sweeps the way a start does: none of A's folders go;
  * B's own running print, with its `_running_folder` not yet set (as a
    sweep thread that read it before the print began sees it), stays --
    its job lock keeps it;
  * A is killed: B's next sweep takes every folder of A's, running one
    included, and A's instance lock file; B keeps its own newest done one.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 print_instances_probe.py
"""
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time

ROLE = sys.argv[1] if len(sys.argv) > 1 else "B"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from print_fixture import *                     # noqa: F401,F403
import print_fixture

if ROLE == "A":
    SHARED = sys.argv[2]
else:
    SHARED = os.path.join(TMP, "the shared temp folder")
    os.makedirs(SHARED)
PR.print_folder = lambda: SHARED
window = Window()
sublime._windows[:] = [window]


def done_job(pages=2):
    view, viewer = pdf_tab(window, pages=pages)
    html_print(view)
    job = PR._job
    wait_job(job)
    return job


def at(name):
    return os.path.join(SHARED, name)


# ------------------------------------------------------------- A, the child

if ROLE == "A":
    first = done_job()
    second = done_job()
    gate = threading.Event()
    view, viewer = pdf_tab(window, backend=FakeBackend(
        hook=lambda runner, pages: gate.wait(600)), pages=2)
    html_print(view)
    third = PR._job
    wait_for(lambda: third.opened)
    with open(at("A ready.json.tmp"), "w") as f:
        # A's own third print took A's older done one, as a start does.
        json.dump({"done": [second.folder], "taken": first.folder,
                   "running": third.folder,
                   "instance": PR.instance_id(), "tmp": TMP}, f)
    os.rename(at("A ready.json.tmp"), at("A ready.json"))
    parent, deadline = os.getppid(), time.time() + 300
    while os.getppid() == parent and time.time() < deadline:
        sublime.drain()                 # until B kills it -- or B is gone
        time.sleep(0.05)
    sys.exit(0)


# ----------------------------------------------------------------- B, here

child = subprocess.Popen([sys.executable, os.path.abspath(__file__), "A",
                          SHARED], stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT)
end = time.time() + 60
while time.time() < end and not os.path.exists(at("A ready.json")):
    if child.poll() is not None:
        break
    time.sleep(0.05)
try:
    with open(at("A ready.json")) as f:
        a = json.load(f)
    os.unlink(at("A ready.json"))
except OSError:
    a = None
check("A, a second process, keeps its newest done print and runs one more",
      a is not None and not os.path.exists(a["taken"])
      and all(os.path.isdir(p) for p in a["done"] + [a["running"]]), repr(a))
if a is None:
    child.kill()
    print(child.communicate()[0].decode("utf-8", "replace")[-3000:])
    sys.exit(1)
a_folders = a["done"] + [a["running"]]
a_lock = printout.instance_lock_path(SHARED, a["instance"])
check("A's instance lock file is there, and held",
      os.path.isfile(a_lock) and printout.lock_held(a_lock))


def intact():
    return all(os.path.isdir(p) and os.path.isfile(
        os.path.join(p, printout.MARKER)) for p in a_folders)


reset()
mine = done_job()                       # B's print: its start-sweep ran
check("G1 B's print start-sweep takes none of live A's folders, running or "
      "finished", intact(), repr([os.path.isdir(p) for p in a_folders]))
with quiet():
    PR.sweep_now(keep_latest=False)     # what a load sweeps
check("G1 nor does a sweep that keeps nothing of B's own", intact())
check("G1 ... while it takes B's own finished one", not os.path.exists(
    mine.folder))

# The startup race: B's sweep thread read `running` before B's print set
# it. The job lock is what keeps the print.
reset()
gate = threading.Event()
view, viewer = pdf_tab(window, backend=FakeBackend(
    hook=lambda runner, pages: gate.wait(10)), pages=2)
html_print(view)
racing = PR._job
wait_for(lambda: racing.opened)
saved, PR._running_folder = PR._running_folder, None
with quiet():
    PR.sweep_now(keep_latest=False)
PR._running_folder = saved
check("G1 B's own print, unknown to a sweep that read `running` too early, "
      "stays: its job lock", os.path.isdir(racing.folder)
      and "print.html" in os.listdir(racing.folder))
gate.set()
wait_job(racing)

# A dies, hard: the OS lets go of its locks.
child.send_signal(signal.SIGKILL)
child.wait(10)
shutil.rmtree(a["tmp"], ignore_errors=True)        # A's own, left by the kill
check("A is dead, and its locks with it",
      child.returncode == -signal.SIGKILL and not printout.lock_held(a_lock)
      and not printout.lock_held(os.path.join(a["running"],
                                               printout.JOB_LOCK)))
newest = done_job()                     # B's next print: its start-sweep
check("G1 after A died, B's next sweep takes every folder of A's, the "
      "running one too", not any(os.path.exists(p) for p in a_folders),
      repr([p for p in a_folders if os.path.exists(p)]))
check("G1 and A's instance lock file", not os.path.exists(a_lock))
check("G1 and keeps B's own newest done print, and B's lock",
      os.path.isdir(racing.folder) and os.path.isdir(newest.folder)
      and printout.lock_held(printout.instance_lock_path(
          SHARED, PR.instance_id())))

reset()
PR.plugin_unloaded()
check("B unloading lets go of its instance lock file",
      not [n for n in os.listdir(SHARED)
           if n.startswith(printout.INSTANCE_PREFIX)])
shutil.rmtree(TMP, ignore_errors=True)
print()
if FAILURES:
    print("FAILED: " + ", ".join(FAILURES))
    sys.exit(1)
print("print_instances_probe: all checks passed")

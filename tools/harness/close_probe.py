"""Does close() actually end a viewer?

It did not. _ensure_text_worker() tests `self.text_worker is None or not
self.text_worker.is_alive()`, and a worker that close() stopped is exactly a
worker that is not alive -- so it cleared _text_stopped and started another
daemon thread, on a tab that no longer exists, which then indexed the whole
document with real subprocesses for the life of the process.

The reachable way in is PdfPaneFindCommand: it captures the Viewer in the
closure it hands to show_input_panel(), so closing the tab while the find
panel is open and then pressing enter calls start_search() -- and every
search entry point goes through _ensure_text_worker().

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 close_probe.py
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import PdfPane.core.viewer as V
from PdfPane.core.layout import Layout

FAIL = []
SPAWNED = []


def check(label, ok, detail=""):
    print("%-56s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


class Box:
    def __init__(self):
        self.w_pt, self.h_pt = 595.0, 842.0


class FakeView(sublime.ViewPhantoms):  # the buffer's phantoms (harness)
    def line_height(self): return 18.0      # what round 18 measured at
    def __init__(self):
        self._s = sublime._Settings()
        self._st = {}

    def id(self): return 1
    def is_valid(self): return True
    def window(self): return None
    def viewport_position(self): return (0.0, 0.0)
    def em_width(self): return 8.25  # the shield's 11 (Consolas, rig RI-4)
    def viewport_extent(self): return (900.0, 700.0)
    def set_viewport_position(self, p, a): pass
    def text_point(self, r, c): return r * 12
    def set_status(self, k, v): self._st[k] = v
    def erase_status(self, k): self._st.pop(k, None)
    def settings(self): return self._s
    def style(self): return {"background": "#303841"}
    def size(self): return 0
    def set_read_only(self, ro): pass
    def run_command(self, n, a=None): pass


class FakeBackend:
    """Records every stext call, which is what a resurrected worker does."""
    name = "mupdf"
    supports_invert = supports_tint = supports_links = supports_stext = True
    speed_factor = 1.0

    def stext(self, path, pages, form="json", page_count=None,
              password=None):
        SPAWNED.append((form, list(pages)))
        return '{"pages":[%s]}' % ",".join(
            '{"blocks":[{"type":"text","bbox":{"x":0,"y":0,"w":9,"h":9},'
            '"lines":[{"bbox":{"x":0,"y":0,"w":9,"h":9},"text":"alpha"}]}]}'
            for _ in pages)

    def links(self, path, password=None):
        return []


def make():
    v = V.Viewer(FakeView(), "/tmp/x.pdf", FakeBackend())
    v.layout = Layout([Box() for _ in range(12)], chrome=24.0)
    v.layout.set_width(600)
    v.width = 600
    return v


def settle(v, rounds=25):
    for _ in range(rounds):
        with v.text_cond:
            v._text_wake = True
            v.text_cond.notify()
        time.sleep(0.005)
        sublime.drain()


# A tab that has been used, then closed.
v = make()
v.start_search("alpha")
settle(v)
worker = v.text_worker
check("the text worker ran while the tab was open",
      worker is not None and SPAWNED, "%d backend calls" % len(SPAWNED))

v.close()
for _ in range(200):
    if not worker.is_alive():
        break
    with v.text_cond:
        v.text_cond.notify_all()
    time.sleep(0.005)
check("close() stops the text worker", not worker.is_alive())

# What the find panel does when its tab was closed underneath it.
del SPAWNED[:]
v.start_search("beta")
settle(v)
check("a search after close() starts no new thread",
      v.text_worker is worker and not v.text_worker.is_alive(),
      "worker=%r alive=%s" % (v.text_worker, v.text_worker.is_alive()))
check("and no subprocess is spawned for a tab that is gone",
      not SPAWNED, "%d backend calls" % len(SPAWNED))
check("_text_stopped stays set", v._text_stopped)

# Every other door into the worker, and the render worker with it.
del SPAWNED[:]
v.links_state = "absent"
v.start_links()
v.index_state = "absent"
v.start_index()
v.step_search(1)
v.worker = None
v._ensure_worker()
settle(v)
check("start_links, start_index, step_search and the render worker "
      "are final too", not SPAWNED and v.worker is None,
      "%d backend calls" % len(SPAWNED))

# And the guard is the flag, not luck: a fresh viewer still works.
del SPAWNED[:]
v2 = make()
v2.start_search("alpha")
settle(v2)
check("a viewer that was never closed is unaffected",
      v2.text_worker is not None and v2.text_worker.is_alive() and SPAWNED,
      "%d backend calls" % len(SPAWNED))
v2.close()

# The exit sweep's E2: close() stops both workers right after the
# generation bumps, before what takes time -- Find All's lists (a results
# tab's freeze, 0.14-0.26 s per 10k rows), the phantoms' erase and
# save_places -- so a worker done with a job there takes no next one. Seen
# at _lists_closing and at save_places: the flags, and an index asked
# there (a worker still taking jobs spawns stext for it). Revert: the two
# stop blocks back after save_places.
del SPAWNED[:]
v3 = make()
v3.start_search("alpha")
settle(v3)
seen = {}
real_closing = v3._lists_closing
real_save_places = V.save_places


def closing(*args, **kwargs):
    seen["lists"] = (v3._stopped, v3._text_stopped)
    del SPAWNED[:]
    v3.index_state = "absent"
    v3.start_index()
    settle(v3)
    seen["spawned"] = len(SPAWNED)
    return real_closing(*args, **kwargs)


def save_places(*args, **kwargs):
    seen["places"] = (v3._stopped, v3._text_stopped)
    return real_save_places(*args, **kwargs)


v3._lists_closing = closing
V.save_places = save_places
try:
    v3.close()
finally:
    V.save_places = real_save_places
check("E2 both workers stopped at _lists_closing and at save_places",
      seen.get("lists") == (True, True) and seen.get("places") == (True, True),
      repr(seen))
check("E2 an index asked inside close() spawns nothing",
      seen.get("spawned") == 0, repr(seen))

# The exit sweep's E3: an answer posted before close() and run after it --
# a forward search's, whose doc_gen close() moved -- neither answers nor
# asks again (on_stale re-ran the search: a second synctex run for a tab
# that is gone); `dropped` still runs, which takes a held line down.
# Revert: guarded() without its _closed test.
v4 = make()
said = []
v4._post(v4.doc_gen, lambda: said.append("answer"),
         on_stale=lambda: said.append("asked again"))
v4._post(v4.doc_gen, lambda: said.append("answer"),
         dropped=lambda: said.append("dropped"))
v4.close()
sublime.drain()
check("E3 a closed Viewer's queued answers: no answer, no retry, the "
      "held line dropped", said == ["dropped"], repr(said))

# R-READ-END (perf2, item 3): close() ends the Viewer's reads in flight --
# a native mutool.exe is in no job and ran on for seconds after the tab
# (and Sublime) had gone (rig p2-exit-win, 843a078: 4.9-6.9 s). Each of its
# reading paths is one row: the geometry read (C9), the render worker
# (C10) and the text worker's index chunk, links, annotations and outline
# (C11a-d). Each tool is a real 60 s sleeper; close() must kill it with no
# wait, and its run must answer as a stop. C12: a reader after close() is
# never started. C13: a writer in flight -- the in-place save's run, started
# outside any reading() -- is left running. Reverts: the `with
# self.readers.reading():` line of each path; `self.readers.end()` in
# close(); _Started's `_enlist(self)`.
import shutil                                   # noqa: E402
import tempfile                                 # noqa: E402
import threading                                # noqa: E402
from PdfPane.core import renderer as R          # noqa: E402

PIDS = tempfile.mkdtemp(prefix="close probe readers ")
SLEEPER = ("import os, sys, time\n"
           "open(sys.argv[1], 'w').write(str(os.getpid()))\n"
           "time.sleep(60)\n")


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


class SlowBackend(FakeBackend):
    """Every read a real 60 s tool, through run_bytes, as the real
    backends run theirs: what it answered is kept by name."""

    def __init__(self):
        self.answers = {}
        self.pid_files = {}

    def _sleep(self, what):
        pid_file = os.path.join(PIDS, "%s-%d.pid" % (what, id(self)))
        self.pid_files[what] = pid_file
        self.answers[what] = R.run_bytes(
            [sys.executable, "-c", SLEEPER, pid_file], timeout=60)
        return self.answers[what]

    def geometry(self, path, password=None):
        self._sleep("geometry")
        return [Box()]

    def render(self, path, pages, width, invert=False, page_count=None,
               password=None):
        self._sleep("render")
        return {}

    def stext(self, path, pages, form="json", page_count=None,
              password=None):
        self._sleep("index")
        return ""

    def links(self, path, password=None):
        self._sleep("links")
        return []

    def annotations(self, path, password=None):
        self._sleep("annots")
        return {}

    def outline(self, path, password=None):
        self._sleep("outline")
        return None


def slow():
    v = V.Viewer(FakeView(), "/tmp/x.pdf", SlowBackend())
    v.layout = Layout([Box() for _ in range(12)], chrome=24.0)
    v.layout.set_width(600)
    v.width = 600
    return v


def running_pid(v, what, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        pid_file = v.backend.pid_files.get(what)
        if pid_file and os.path.exists(pid_file):
            text = open(pid_file).read().strip()
            if text:
                return int(text)
        time.sleep(0.01)
    return None


def ended_at_close(label, v, what, start):
    """`start()` sets the read going; close() must end it."""
    start()
    pid = running_pid(v, what)
    if pid is None:
        check("%s setup: the %s read runs" % (label, what), False)
        v.close()
        return
    t0 = time.monotonic()
    v.close()
    took = time.monotonic() - t0
    end = time.time() + 5
    while time.time() < end and (what not in v.backend.answers
                                 or pid_alive(pid)):
        time.sleep(0.01)
    answer = v.backend.answers.get(what)
    check("%s close() ends the %s read with no wait" % (label, what),
          took < 1.0 and answer is not None
          and answer[2].startswith("STOPPED: ") and not pid_alive(pid),
          "close %.2f s, answer %r, alive %s" % (took, answer,
                                                 pid_alive(pid)))
    if pid_alive(pid):
        os.kill(pid, 9)


def text_job(v, want):
    def start():
        with v.text_cond:
            setattr(v, want[0], want[1])
            v._text_wake = True
        v._ensure_text_worker()
        with v.text_cond:
            v.text_cond.notify_all()
    return start


def render_job(v):
    def start():
        with v.cond:
            v.wanted = [0]
            v._wake = True
        v._ensure_worker()
        with v.cond:
            v.cond.notify_all()
    return start


try:
    v9 = slow()
    ended_at_close("C9", v9, "geometry", lambda: threading.Thread(
        target=v9._read_geometry, args=({},), daemon=True).start())
    v10 = slow()
    ended_at_close("C10", v10, "render", render_job(v10))
    for label, what, want in (("C11a", "index", ("_index_want", (0, 3))),
                              ("C11b", "links", ("_links_want", True)),
                              ("C11c", "annots", ("_annots_want", True)),
                              ("C11d", "outline", ("_outline_want", True))):
        vt = slow()
        ended_at_close(label, vt, what, text_job(vt, want))

    # C12: after close(), a reader of the Viewer is never started.
    v12 = slow()
    v12.close()
    v12._read_geometry({})
    answer = v12.backend.answers.get("geometry")
    check("C12 a read after close() starts nothing",
          answer is not None and answer[2].startswith("ReadersEnded")
          and not os.path.exists(v12.backend.pid_files["geometry"]),
          repr(answer))

    # C13: a writer in flight at close() runs on.
    v13 = slow()
    writer_file = os.path.join(PIDS, "writer.pid")
    writer_box = {}
    writer = threading.Thread(target=lambda: writer_box.setdefault(
        "value", R.run_bytes([sys.executable, "-c", SLEEPER, writer_file],
                             timeout=60, until_eof=True)), daemon=True)
    writer.start()
    end = time.time() + 20
    while time.time() < end and not (os.path.exists(writer_file)
                                     and open(writer_file).read().strip()):
        time.sleep(0.01)
    writer_pid = int(open(writer_file).read())
    v13.close()
    time.sleep(1.0)
    check("C13 a writer in flight at close() runs on",
          pid_alive(writer_pid) and writer.is_alive(), writer_box)
    os.kill(writer_pid, 9)
    writer.join(10)
finally:
    shutil.rmtree(PIDS, ignore_errors=True)

print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)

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

print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)

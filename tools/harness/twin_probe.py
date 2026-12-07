"""One document, two windows, and how many Viewers that used to make.

find_view() was scoped to a single window on purpose -- the prototype called
*this* window's focus_view() on a view owned by another one, which does
nothing visible -- but nothing then noticed that the same PDF was already
open elsewhere. The arrangement this package exists for is .tex in one
window and the PDF in another, and a forward search from the .tex window
opened a SECOND tab on the same file: a second render worker rasterising the
same pages, a second whole-document text index, a second poll loop.

Now the tab that exists answers, focused through the window that owns it,
with a line in the status bar saying so. It is deliberately not raised --
see _open_pdf for why.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 twin_probe.py
"""
import os
import sys
import threading
import types
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import PdfPane.core.viewer as V
from PdfPane.core.renderer import detect_backend

FIX = os.path.join(os.path.realpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "PdfPane")), "tests",
    "fixtures")
PDF = os.path.join(FIX, "inherited-box.pdf")
OTHER = os.path.join(FIX, "outline.pdf")
FAIL = []
MESSAGES = []


def check(label, ok, detail=""):
    print("%-56s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


class FakeView(sublime.ViewPhantoms):  # the buffer's phantoms (harness)
    _next = [100]

    def line_height(self): return 18.0      # what round 18 measured at
    def __init__(self, window, path=None):
        FakeView._next[0] += 1
        self._id = FakeView._next[0]
        self._w = window
        self._s = sublime._Settings()
        self._st = {}
        self.y = 0.0
        if path:
            self._s.set("pdf_pane_path", path)

    def id(self): return self._id
    # Each view its own buffer, as buffer_views has a fake with no buffer().
    def buffer_id(self): return self._id
    def is_valid(self): return True
    def window(self): return self._w
    # A new tab has no file yet: prepare_view retargets only a tab that
    # names another file than the document.
    def file_name(self): return None
    def settings(self): return self._s
    def viewport_position(self): return (0.0, self.y)
    def em_width(self): return 8.25  # the shield's 11 (Consolas, rig RI-4)
    def viewport_extent(self): return (900.0, 700.0)
    def layout_extent(self): return (900.0, 40000.0)
    def set_viewport_position(self, p, a): self.y = p[1]
    def text_point(self, r, c): return r * 12
    def set_status(self, k, v): self._st[k] = v
    def get_status(self, k): return self._st.get(k, "")
    def erase_status(self, k): self._st.pop(k, None)
    def style(self): return {"background": "#303841"}
    def size(self): return 0
    def set_read_only(self, ro): pass
    def run_command(self, n, a=None): pass
    def set_name(self, n): pass
    def set_scratch(self, v): pass
    def assign_syntax(self, s): pass
    def retarget(self, p): pass
    # Its own sheet: a tab (focus_keeping_selection asks it, 084).
    def sheet(self): return types.SimpleNamespace(id=lambda: self._id)


class FakeWindow:
    _next = [1]

    def __init__(self, name):
        FakeWindow._next[0] += 1
        self._id = FakeWindow._next[0]
        self.name = name
        self._views = []
        self.focused = []
        sublime._windows.append(self)

    def id(self): return self._id
    def views(self, include_transient=False): return list(self._views)
    def focus_view(self, view): self.focused.append(view.id())
    # One group, one sheet selected: the one focused last (focus_keeping_
    # selection asks where a view is and what is selected, 084).
    def num_groups(self): return 1
    def get_view_index(self, view):
        ids = [other.id() for other in self._views]
        return (0, ids.index(view.id())) if view.id() in ids else (-1, -1)
    def selected_sheets_in_group(self, group):
        front = [v for v in self._views
                 if self.focused and v.id() == self.focused[-1]]
        return [front[0].sheet()] if front and group == 0 else []
    # The hidden panel prepare_view reads the reader's scheme from. Its
    # style() has no foreground, so no scheme is written here:
    # scheme_probe.py is where that is tested.
    def find_output_panel(self, name): return None
    def create_output_panel(self, name, unlisted=False): return FakeView(self)
    # The panel takes the window project's scheme keys since box 25, so the
    # reading asks for them; these windows have no project.
    def project_data(self): return None

    def new_file(self, flags=0):
        view = FakeView(self)
        self._views.append(view)
        return view

    def add(self, path):
        view = FakeView(self, path)
        self._views.append(view)
        return view


sublime.status_message = lambda m: MESSAGES.append(m)
V._backend = detect_backend("mupdf")

A = FakeWindow("A -- the PDF")
B = FakeWindow("B -- the .tex")
pdf_tab = A.add(PDF)

# -- find_view ------------------------------------------------------------

check("this window's own tab is found", V.find_view(A, PDF) is pdf_tab)
check("and so is another window's", V.find_view(B, PDF) is pdf_tab)
check("a document open nowhere is not found",
      V.find_view(B, OTHER) is None)

local = B.add(PDF)
check("this window's tab still wins over another's",
      V.find_view(B, PDF) is local)
B._views.remove(local)

# -- _open_pdf ------------------------------------------------------------

del MESSAGES[:]
before = len(B.views())
ready = []
V._open_pdf(B, PDF, False, lambda: ready.append(True))
check("no second tab is opened in the other window",
      len(B.views()) == before, "%d views in B" % len(B.views()))
check("no second Viewer is built", len(V.VIEWERS) == 0,
      "%d viewers" % len(V.VIEWERS))
check("the tab is focused through the window that owns it",
      A.focused == [pdf_tab.id()] and not B.focused,
      "A=%s B=%s" % (A.focused, B.focused))
check("and not raised over the window being typed in",
      not hasattr(A, "raised"))
check("the reader is told where it went",
      any("already open in another window" in m for m in MESSAGES),
      "; ".join(MESSAGES))
check("the caller's on_ready still fires -- forward search depends on it",
      ready == [True])

# The same call from the window that owns the tab is the plain focus it
# always was, with nothing said about it.
del MESSAGES[:]
A.focused = []
V._open_pdf(A, PDF, False, None)
check("no message when the tab is in this very window", not MESSAGES,
      "; ".join(MESSAGES))
check("and it is focused all the same", A.focused == [pdf_tab.id()])

# -- and a document that really is not open anywhere -----------------------

del MESSAGES[:]
threads_before = set(threading.enumerate())
V._open_pdf(B, OTHER, False, None)
for _ in range(80):
    sublime.drain()
    if V.VIEWERS:
        break
    time.sleep(0.02)
sublime.drain()
check("a document open nowhere still opens here", len(B.views()) == 1
      and len(V.VIEWERS) == 1, "%d views in B" % len(B.views()))
check("quietly", not MESSAGES, "; ".join(MESSAGES))
for viewer in list(V.VIEWERS.values()):
    viewer.close()
# The open's own threads (its load's geometry read, in mutool with a script
# in the scratch folder) end before this process does. Left running, the
# read's script can go between the exit cleanup's listing of the folder and
# its look at that entry, and the cleanup then keeps the folder (owner.lock
# and all) as one holding a stranger: 2 entries left in TMPDIR, about 1 run
# in 6 (gate-short, 2026-12-07).
for thread in set(threading.enumerate()) - threads_before:
    thread.join(30)

print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)

"""An encrypted PDF, end to end: unlock, open, render, read its text.

The password is a seam between two things that were built separately: the
backends are stateless about it (a password belongs to a tab, not to a
process) and the prompt happens before a tab exists. So the Viewer holds it
and passes it to every call it makes, and this is the probe that says the
whole chain carries it -- geometry, render and stext -- rather than only the
one probe the prompt itself makes.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 lock_probe.py
"""
import atexit, os, shutil, subprocess, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import PdfPane.core.viewer as V
import PdfPane.core.pdfpane as P
from PdfPane.core.renderer import detect_backend, PasswordRequired

REPO = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "PdfPane"))
SRC = os.path.join(REPO, "tests", "fixtures", "slides.pdf")
FAIL = []
def check(label, ok, detail=""):
    print("%-54s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok: FAIL.append(label)

tmp = tempfile.mkdtemp()
atexit.register(shutil.rmtree, tmp, True)     # nothing left in the temp folder
locked = os.path.join(tmp, "locked.pdf")
subprocess.run(["mutool", "clean", "-E", "aes-128", "-U", "swordfish",
                SRC, locked], capture_output=True)
backend = detect_backend("mupdf")

try:
    backend.geometry(locked)
    check("a locked document refuses to open unasked", False, "no exception")
except PasswordRequired:
    check("a locked document refuses to open unasked", True)

boxes = backend.geometry(locked, password="swordfish")
check("and opens with the password", len(boxes) == 4, "%d pages" % len(boxes))
check("the UI notices it is encrypted", P.looks_encrypted(locked))

class FakeView(sublime.ViewPhantoms):  # the buffer's phantoms (harness)
    def line_height(self): return 18.0      # what round 18 measured at
    def __init__(self): self._s = sublime._Settings(); self._st = {}; self.y = 0.0
    def id(self): return 1
    def is_valid(self): return True
    def window(self): return None
    def viewport_position(self): return (0.0, self.y)
    def em_width(self): return 8.25  # the shield's 11 (Consolas, rig RI-4)
    def viewport_extent(self): return (900.0, 800.0)
    def layout_extent(self): return (900.0, 9000.0)
    def set_viewport_position(self, p, a): self.y = p[1]
    def text_point(self, r, c): return r
    def set_status(self, k, v): self._st[k] = v
    def erase_status(self, k): self._st.pop(k, None)
    def settings(self): return self._s
    def style(self): return {"background": "#303841"}
    def size(self): return 0
    def set_read_only(self, ro): pass
    def run_command(self, n, a=None): pass

# The Viewer holds the password and every later call carries it.
view = FakeView()
v = V.Viewer(view, locked, backend, password="swordfish")
v.start()
for _ in range(60):
    sublime.drain()
    if v.layout: break
    time.sleep(0.05)
check("the tab lays the locked document out", v.layout is not None and v.n_pages() == 4,
      "%s pages" % (v.n_pages() if v.layout else None))
v.width = 600; v.layout.set_width(600)
with v.cond:
    batch = [0]
    v.inflight.update(batch)
rendered = backend.render(locked, [1], 600, page_count=4, password=v.password)
check("and renders a page with it", 1 in rendered and rendered[1][:4] == b"\x89PNG")
raw = backend.stext(locked, [1], "json", page_count=4, password=v.password)
check("and reads its text", bool(raw) and "blocks" in raw)

v2 = V.Viewer(FakeView(), locked, backend)          # no password
v2.start()
for _ in range(40):
    sublime.drain()
    time.sleep(0.02)
check("without one, the tab reports it rather than hanging",
      v2.layout is None, "layout=%s" % (v2.layout is not None))

# The prompt itself, which nothing exercised until an encrypted PDF reached
# the editor and was refused in the console instead of being asked about.
# open_at -> unlock -> a probe off the UI thread -> show_input_panel.
class FakeWindow:
    def __init__(self):
        self.asked = []
        self.opened = []
        self._views = []
    def id(self): return 7
    def views(self, include_transient=False): return list(self._views)
    def active_view(self): return None
    def focus_view(self, v): pass
    def new_file(self, flags=0):
        view = FakeView()
        self._views.append(view)
        return view
    def show_input_panel(self, caption, initial, on_done, on_change, on_cancel):
        self.asked.append((caption, on_done))
        return FakeView()

win = FakeWindow()
sublime._windows.append(win)
opened = []
real_open = V.open_pdf
V.open_pdf = lambda w, p, transient=False, on_ready=None, password=None, \
    add_to_selection=False: \
    opened.append(password)

# The case that shipped broken: discovery has not answered yet, which is true
# for the first second of every session -- and the first PDF of a session is
# exactly when someone opens one.
saved_backend, V._backend = V._backend, None
V._backend_error = None
P.open_at(win, locked)
for _ in range(20):
    sublime.drain(); time.sleep(0.02)
V._backend = saved_backend
sublime.drain()
for _ in range(20):
    sublime.drain(); time.sleep(0.02)
check("a locked document asks before renderer discovery answers",
      len(win.asked) == 1, "%d prompt(s), opened=%r" % (len(win.asked), opened))

if win.asked:
    win.asked[0][1]("wrong")                 # refused, and it says so
    for _ in range(20):
        sublime.drain(); time.sleep(0.02)
    check("a wrong password is refused and asked again",
          len(win.asked) == 2 and win.asked[-1][0].startswith("Wrong"),
          "%r" % ([a[0] for a in win.asked],))
    win.asked[-1][1]("swordfish")
    for _ in range(20):
        sublime.drain(); time.sleep(0.02)
    check("and the right one opens the tab with it",
          opened == ["swordfish"], "%r" % (opened,))

# ----------------------------------------------------------------------
# The same chain, after Sublime has reloaded renderer.py on its own
# ----------------------------------------------------------------------
# What the console showed on 2026-08-26: "the probe failed for another
# reason (locked.pdf is encrypted and needs a password)" -- an
# `except Exception` catching a PasswordRequired, because the class the
# probe was comparing against was the one bound before the reload and the
# backend raises the one bound after. Sublime reloads plugin modules one
# at a time (sublime_plugin.reload_plugin -> importlib.reload), and
# Package Control's upgrade does it to a user who never edits a file.
#
# Everything above passes with or without the fix: nothing here reloaded
# anything, which is the whole reason thirteen green probes did not see
# this. tests/test_renderer.py reproduces the mechanism; this reproduces
# the symptom.
import importlib
import PdfPane.core.renderer
importlib.reload(PdfPane.core.renderer)

del win.asked[:]
del opened[:]
V._backend = backend            # discovery answered; this is about the reload
P.open_at(win, locked)
for _ in range(120):                    # mutool on /mnt/c is not instant
    sublime.drain()
    if win.asked: break
    time.sleep(0.02)
check("it still asks after renderer.py is reloaded under it",
      len(win.asked) == 1, "%d prompt(s), opened=%r" % (len(win.asked), opened))
if win.asked:
    win.asked[-1][1]("swordfish")
    for _ in range(20):
        sublime.drain(); time.sleep(0.02)
    check("and the password still gets through",
          opened == ["swordfish"], "%r" % (opened,))

# ----------------------------------------------------------------------
# The probe's own words and its late line (pwfocus C1: A3-5, A1-6 a)
# ----------------------------------------------------------------------
# A probe failing for another reason says what the tab opens with: without
# a password for the first probe, with the password given for his. And only
# his typed password's answer is his act, so only it may say K-8 late.
import contextlib
import io


class Refusing:
    def geometry(self, path, password=None):
        raise RuntimeError("the probe's planted failure")


real_timeout = P.sublime.set_timeout
for typed in (None, "swordfish"):
    seen = []
    P.sublime.set_timeout = (lambda fn, delay=0, late_line=False, seen=seen:
                             seen.append(late_line))
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        P._check_password(win, locked, Refusing(), typed, lambda pw: None)
        for _ in range(100):
            if seen:
                break
            time.sleep(0.02)
    P.sublime.set_timeout = real_timeout
    said = out.getvalue()
    check("C1: the probe's other-reason line says %s"
          % ("without a password" if typed is None
             else "the password given"),
          ("opening without a password" in said) == (typed is None)
          and ("opening with the password given" in said)
          == (typed is not None), repr(said))
    check("C1: its answer says K-8 late only for his typed password (%s)"
          % ("none typed" if typed is None else "typed"),
          seen == [typed is not None], repr(seen))

# ...and the probe his PdfPane: Open waits on is his act too (review F6):
# unlock's first probe passes the late line, nothing typed.
seen = []
P.sublime.set_timeout = (lambda fn, delay=0, late_line=False, seen=seen:
                         seen.append(late_line))
P._check_password(win, locked, Refusing(), None, lambda pw: None,
                  acted=True)
for _ in range(100):
    if seen:
        break
    time.sleep(0.02)
P.sublime.set_timeout = real_timeout
check("C1: the probe PdfPane: Open waits on says K-8 late (his act)",
      seen == [True], repr(seen))
src = open(os.path.join(os.path.dirname(P.__file__), "pdfpane.py")).read()
check("C1: unlock's probe is marked his act",
      "_check_password(window, path, back, None, proceed, acted=True)" in src)

V.open_pdf = real_open
sublime._windows.remove(win)

print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)

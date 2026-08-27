"""The save guard, which is the one thing here that can destroy a file.

A PdfPane tab reports the PDF as its file name -- that is what makes
${file} bindings work -- so Sublime believes the buffer belongs to that
path, and the buffer is one line per page. A save that lands replaces the
document with a few bytes of whitespace.

Two layers stand in the way and this probe holds both to their contracts:

  1. the refusal, which rewrites `save` and `prompt_save_as` in our tabs.
     It is a blacklist of command NAMES and can only ever cover the routes
     it knows about, so it is the message, not the guarantee;
  2. the rescue net, on_pre_save/on_post_save, which every save route runs
     through whatever started it. That is the guarantee.

The regression that put this file here (2026-08-26, from the editor): the
refusal asked `V.for_view(view)` while the net asked the SETTING, and a
plugin reload empties VIEWERS. For the seconds between a Package Control
upgrade and rebuild_views() finishing -- which waits on renderer discovery
-- every PdfPane tab looked like an ordinary file to the refusal. That is
also the window in which Sublime is restoring a session and a "save all"
is most likely.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 save_probe.py
"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import PdfPane.viewer as V
import PdfPane.pdfpane as P

REPO = os.path.realpath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "PdfPane"))
SRC = os.path.join(REPO, "tests", "fixtures", "slides.pdf")

FAIL = []


def check(label, ok, detail=""):
    print("%-56s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


tmp = tempfile.mkdtemp()
pdf = os.path.join(tmp, "slides.pdf")
shutil.copy(SRC, pdf)
ORIGINAL = open(pdf, "rb").read()


class FakeView:
    _next = 1

    def __init__(self, name=None):
        self._s = sublime._Settings()
        self._name = name
        self.retargeted = name
        self.id_ = FakeView._next
        FakeView._next += 1

    def id(self): return self.id_
    def is_valid(self): return True
    def window(self): return None
    def file_name(self): return self._name

    def retarget(self, name):
        """Sublime's own: "change the file path the buffer will save to"."""
        self._name = name
        self.retargeted = name
    def settings(self): return self._s
    def set_status(self, k, v): pass
    def erase_status(self, k): pass


class FakeWindow:
    def id(self): return 1
    def views(self): return []
    def active_view(self): return self.active

    active = None


listener = P.PdfPaneListener()
window = FakeWindow()

tab = FakeView(pdf)
tab.settings().set("pdf_pane", True)
tab.settings().set("pdf_pane_path", pdf)
window.active = tab

# ----------------------------------------------------------------------
# 1. the refusal, with no Viewer anywhere -- which is what a reload leaves
# ----------------------------------------------------------------------
V.VIEWERS.clear()
check("save is refused on a PdfPane tab with no Viewer",
      listener.on_text_command(tab, "save", {"async": True})
      == ("pdf_pane_refuse_save", {}))
check("and through the window route",
      listener.on_window_command(window, "save", {"async": True})
      == ("pdf_pane_refuse_save_window", {}))
check("Save As too",
      listener.on_text_command(tab, "prompt_save_as", {})
      == ("pdf_pane_refuse_save", {}))
check("and File > Print, which would spool the page numbers",
      listener.on_text_command(tab, "print", {}) is not None)

# save_all is deliberately not intercepted, and the reason changed with
# phase 3: "a scratch view never reports dirty" was true until a tab could
# hold unsaved annotations, and such a tab is not scratch and IS what
# save_all picks up. Wanted, now -- it commits them through on_pre_save
# like every other route. What has not changed is why it is left alone:
# refusing it would refuse someone's actual work because a PDF tab
# happened to be focused.
check("save_all is left alone",
      listener.on_text_command(tab, "save_all", {}) is None)

plain = FakeView(os.path.join(tmp, "notes.txt"))
check("an ordinary tab is left alone",
      listener.on_text_command(plain, "save", {}) is None)

# retarget() is given an abspath; file_name() gives back whatever Sublime
# made of it, and on Windows those differ by case often enough that a plain
# comparison would silently turn the guard off.
odd = FakeView(pdf.upper() if os.name == "nt" else pdf)
odd.settings().set("pdf_pane_path", pdf)
check("a tab whose file name differs only in case is still ours",
      listener.on_text_command(odd, "save", {}) is not None)

# ----------------------------------------------------------------------
# 2. the net, for the routes the refusal does not know about
# ----------------------------------------------------------------------
listener.on_pre_save(tab)
check("the net snapshots the document before a save",
      tab.id() in listener._rescue
      and listener._rescue[tab.id()][1] == ORIGINAL)

# ...and points the tab somewhere else for the length of the write, so the
# document is never opened for writing at all. File > Save is `save` with
# {"async": true} and does not reach on_text_command -- measured in the
# editor, 2026-08-26 -- so this hook is the only one every route runs
# through, and restoring afterwards is second best.
check("and diverts the write off the document",
      tab.id() in listener._diverted
      and tab.retargeted is not None
      and tab.retargeted != pdf
      and os.path.dirname(tab.retargeted) != os.path.dirname(pdf))
decoy = listener._diverted[tab.id()][1]
with open(decoy, "wb") as handle:           # where the save actually lands
    handle.write(b"1\n2\n3\n4\n")
listener.on_post_save(tab)
check("the document is untouched and the tab has its name back",
      open(pdf, "rb").read() == ORIGINAL and tab.retargeted == pdf
      and not os.path.exists(decoy))
check("and the snapshot is not left behind",
      tab.id() not in listener._rescue
      and tab.id() not in listener._diverted)

# And the backstop, for a build where the retarget is ignored and the write
# reaches the document anyway. Whether Sublime resolves the destination
# before or after on_pre_save is not documented; the snapshot costs nothing
# and the answer must not depend on it.
listener.on_pre_save(tab)
tab._name = pdf                             # as though retarget did nothing
with open(pdf, "wb") as handle:             # what a save would have written
    handle.write(b"1\n2\n3\n4\n")
listener.on_post_save(tab)
check("and puts every byte back if the write reached it anyway",
      open(pdf, "rb").read() == ORIGINAL,
      "%d bytes" % os.path.getsize(pdf))
check("and does not hold the snapshot afterwards",
      tab.id() not in listener._rescue)

# A save that never reached the file must not be "restored" over a document
# that has since changed on disk -- the head is checked, not assumed.
listener.on_pre_save(tab)
with open(pdf, "ab") as handle:             # still a PDF, and now different
    handle.write(b"\n% edited elsewhere\n")
changed = open(pdf, "rb").read()
listener.on_post_save(tab)
check("a file that is still a PDF is left exactly as it is",
      open(pdf, "rb").read() == changed)

# Save As renames the buffer first, so the file Sublime just wrote is not
# the file that was snapshotted. Writing the PDF's bytes into it would be
# its own act of destruction.
elsewhere = os.path.join(tmp, "renamed.txt")
listener.on_pre_save(tab)
tab._name = elsewhere
with open(elsewhere, "wb") as handle:
    handle.write(b"1\n2\n3\n4\n")
listener.on_post_save(tab)
check("Save As does not get the PDF's bytes written into it",
      open(elsewhere, "rb").read() == b"1\n2\n3\n4\n")
tab._name = pdf

print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)

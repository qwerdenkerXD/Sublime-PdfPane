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
check("Save As too, and it says so as Save As",
      listener.on_text_command(tab, "prompt_save_as", {})
      == ("pdf_pane_refuse_save", {"as": True}))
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

# ----------------------------------------------------------------------
# 4. a tab with UNSAVED MARKS -- the configuration nothing covered
# ----------------------------------------------------------------------
# Until 2026-08-28 this was unreachable on a stock install: the tab had no
# file name, so _pdf_of answered None and the flush below was dead code
# with no production caller at all. And ctrl+s and ctrl+shift+s ran the
# same command with the same arguments, so Save As -- the one gesture that
# means "do not touch the original" -- appended to the original.


class FakeViewer:
    """Only what the save path asks of a Viewer."""

    def __init__(self):
        self.pending = ["a mark", "another"]
        self.flushed = 0
        self.repaired = 0
        self.wrote_into = None

    def flush_pending(self, into=None):
        # `into` is a Save As. The fake could not take it at first, so the
        # write failed for real and the checks below were measuring the
        # failure path while claiming to measure the success one -- which is
        # how the tab came to follow a copy that was never written.
        self.flushed += 1
        n = len(self.pending)
        self.pending = []
        self.wrote_into = into
        if into:
            with open(into, "wb") as fh:
                fh.write(b"%PDF-1.4\n% a copy\n")
        return n

    def ensure_buffer(self):
        # _repair calls this after the diversion puts the name back: the
        # retarget makes Sublime read the file into the buffer, and that is
        # not reported as a reload.
        self.repaired += 1


class SavingView(FakeView):
    """A FakeView that records the commands run on it."""

    def __init__(self, name=None):
        FakeView.__init__(self, name)
        self.ran = []

    def run_command(self, name, args=None):
        self.ran.append(name)


marked = SavingView(pdf)
marked.settings().set("pdf_pane", True)
marked.settings().set("pdf_pane_path", pdf)
viewer = FakeViewer()
V.VIEWERS[marked.id()] = viewer

MESSAGES = []
sublime.status_message = lambda m: MESSAGES.append(m)

check("with marks pending, a plain save is let through",
      listener.on_text_command(marked, "save", {}) is None)
check("but Save As still is not, marks or no marks",
      listener.on_text_command(marked, "prompt_save_as", {})
      == ("pdf_pane_refuse_save", {"as": True}))

P.PdfPaneRefuseSaveCommand(marked).run(None)
check("ctrl+s over a pending mark starts Sublime's save",
      marked.ran == ["save"], repr(marked.ran))

marked.ran = []
MESSAGES[:] = []
P.PdfPaneRefuseSaveCommand(marked).run(None, **{"as": True})
check("ctrl+shift+s starts nothing at all",
      marked.ran == [], repr(marked.ran))
check("and says how many marks are waiting, and on which key",
      bool(MESSAGES) and "2 unsaved marks" in MESSAGES[-1]
      and "ctrl+s" in MESSAGES[-1], repr(MESSAGES[-1:]))

# The flush itself, reached the way a save reaches it. This is the whole
# of the write path's production wiring: on_pre_save is the only caller of
# flush_pending() anywhere in the package.
before = open(pdf, "rb").read()
listener.on_pre_save(marked)
check("on_pre_save reaches the flush on a named tab",
      viewer.flushed == 1, "flushed %d time(s)" % viewer.flushed)
check("and the document itself is untouched by the flush's fakery",
      open(pdf, "rb").read() == before)
listener.on_post_save(marked)

# Save As, with the rename already done -- which is the order Sublime uses,
# measured 2026-08-28, and the reason a Save As can be told from a Save at
# all. SUBLIME's write must still never land on the file the reader named:
# what it would put there is the page-number buffer. Ours does, and the tab
# follows it -- write_probe holds that end, against a real document.
chosen = os.path.join(tmp, "a copy.pdf")
marked._name = chosen
MESSAGES[:] = []
listener.on_pre_save(marked)
# NOT "check that `chosen` does not exist": Sublime does the writing, so
# nothing here would create it either way and the check would pass with the
# diversion removed. What stops that write is the diversion, so that is
# what is asserted -- it fails when the guard is taken out.
check("Sublime's own write is pointed away from the file you named",
      marked.file_name() not in (chosen, pdf), marked.file_name())
check("and the tab is told what happened, naming both files",
      bool(MESSAGES) and "a copy.pdf" in MESSAGES[-1]
      and "slides.pdf" in MESSAGES[-1], repr(MESSAGES[-1:]))
listener.on_post_save(marked)
check("and afterwards the tab wears the COPY, not the original -- a Save "
      "As moves you onto what you saved",
      marked.file_name() == chosen, marked.file_name())

# AND IF THE COPY CANNOT BE WRITTEN, the tab stays where it was. This is
# what the first version got wrong: it diverted onto the target before the
# write, so _undivert put the reader on a file that was never created. The
# check passed anyway, because the fake could not take the argument and so
# failed the write -- measuring the failure path while reading as the
# success one.
broken = SavingView(pdf)
broken.settings().set("pdf_pane", True)
broken.settings().set("pdf_pane_path", pdf)


class RefusingViewer(FakeViewer):
    def flush_pending(self, into=None):
        raise IOError("no room on device")


V.VIEWERS[broken.id()] = RefusingViewer()
broken._name = os.path.join(tmp, "nowhere.pdf")
MESSAGES[:] = []
listener.on_pre_save(broken)
listener.on_post_save(broken)
check("a failed Save As leaves the tab on the document it was on",
      broken.file_name() == pdf, broken.file_name())
check("and says so, rather than reporting a copy nobody has",
      bool(MESSAGES) and "could not write" in MESSAGES[-1],
      repr(MESSAGES[-1:]))
check("and writes nothing at the path that was named",
      not os.path.exists(os.path.join(tmp, "nowhere.pdf")))

# And the revert-check: with no file name, the whole path goes dead. This
# is what the shipped default used to do to every reader.
nameless = SavingView(None)
nameless.settings().set("pdf_pane", True)
nameless.settings().set("pdf_pane_path", pdf)
starved = FakeViewer()
V.VIEWERS[nameless.id()] = starved
listener.on_pre_save(nameless)
check("a tab with no file name reaches no flush -- the old default",
      starved.flushed == 0)

print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)

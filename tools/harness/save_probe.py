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
import atexit
import os
import types
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import PdfPane.core.viewer as V
import PdfPane.core.pdfpane as P
from PdfPane.core import savenet

REPO = os.path.realpath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "PdfPane"))
SRC = os.path.join(REPO, "tests", "fixtures", "slides.pdf")

FAIL = []


def check(label, ok, detail=""):
    print("%-56s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


tmp = tempfile.mkdtemp()
atexit.register(shutil.rmtree, tmp, True)     # nothing left in the temp folder
pdf = os.path.join(tmp, "slides.pdf")
shutil.copy(SRC, pdf)
ORIGINAL = open(pdf, "rb").read()


class FakeView(sublime.ViewPhantoms):  # the buffer's phantoms (harness)
    _next = 1

    def line_height(self): return 18.0      # what round 18 measured at
    def __init__(self, name=None):
        sublime.made(self)            # open in a window (15g: liveness)
        self._s = sublime._Settings()
        self._name = name
        self.retargeted = name
        self.id_ = FakeView._next
        FakeView._next += 1
        # Sublime's buffer state, which K0 reads (save net v3.10): just
        # saved, so clean; a PdfPane buffer, so read-only.
        self.modified, self.scratch, self.read_only = False, True, True

    def id(self): return self.id_
    def buffer_id(self): return self.id_     # one buffer per fake view
    def is_valid(self): return True
    def window(self): return None
    def file_name(self): return self._name

    def retarget(self, name):
        """Sublime's own: "change the file path the buffer will save to"."""
        self._name = name
        self.retargeted = name
    def settings(self): return self._s
    def set_scratch(self, flag): self.scratch = flag
    def is_scratch(self): return self.scratch
    def is_dirty(self): return self.modified and not self.scratch
    def is_read_only(self): return self.read_only
    def set_read_only(self, flag): self.read_only = flag
    def is_loading(self): return False
    def set_status(self, k, v): pass
    def erase_status(self, k): pass
    # A buffer of no text, which is page lines for one page: what a Save As
    # records as the buffer Sublime writes (C1, step 8b).
    def size(self): return 0
    def substr(self, region): return ""
    def find(self, pattern, start, flags=0): return sublime.Region(-1, -1)
    def line(self, point): return sublime.Region(0, 0)


class FakeWindow:
    def id(self): return 1
    def views(self, include_transient=False): return []
    def active_view(self): return self.active

    active = None


listener = P.PdfPaneListener()
window = FakeWindow()

tab = FakeView(pdf)
tab.ran = []
tab.run_command = lambda name, args=None: tab.ran.append(name)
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
# prompt_save_as is deliberately NOT refused any more: since 2026-08-29 it
# writes an annotated copy through on_pre_save, so refusing it would refuse
# the feature. `save` is still refused, because what it means is "write this
# buffer to that path" and that path is the reader's document.
check("Save As is let through, because it writes a copy now",
      listener.on_text_command(tab, "prompt_save_as", {}) is None)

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
check("the net keeps no snapshot store (C-8: the belt is out; the pre "
      "checks its retarget instead)", not hasattr(listener, "_rescue"))

# ...and points the tab somewhere else for the length of the write, so the
# document is never opened for writing at all. File > Save is `save` with
# {"async": true} and does not reach on_text_command -- measured in the
# editor, 2026-08-26 -- so this hook is the only one every route runs
# through, and restoring afterwards is second best.
check("and diverts the write off the document",
      tab.buffer_id() in V.SAVES
      and tab.retargeted is not None
      and tab.retargeted != pdf
      and os.path.dirname(tab.retargeted) != os.path.dirname(pdf))
decoy = V.SAVES[tab.buffer_id()].decoy
with open(decoy, "wb") as handle:           # where the save actually lands
    handle.write(b"1\n2\n3\n4\n")
listener.on_post_save(tab)
check("the document is untouched and the tab has its name back",
      open(pdf, "rb").read() == ORIGINAL and tab.retargeted == pdf
      and not os.path.exists(decoy))
check("and the save's record is not left behind",
      tab.buffer_id() not in V.SAVES)


# And a build where the retarget does not take (C-8): the pre reads the
# name back after the divert, finds no decoy, and refuses the save before
# anything is flushed -- no belt to put bytes back after, nothing to need it.
real_retarget = tab.retarget
tab.retarget = lambda name: None            # a retarget that does not take
listener.on_pre_save(tab)
gap = V.SAVES.get(tab.buffer_id())
check("a divert that does not take: the save is refused in its pre",
      gap is not None and gap.kind in ("refused", "held"),
      gap and gap.kind)
tab.retarget = real_retarget
listener.on_post_save(tab)
check("and nothing is held for it afterwards",
      tab.buffer_id() not in V.SAVES)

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


# Every copy a FakeViewer wrote into the system temp folder: the ones C-4
# keeps (a Save As that did not land) are this probe's own, removed by
# their recorded names at its exit (the review's R3: an 18-byte
# pdfpane-saveas-*.pdf was left in /tmp).
FAKE_COPIES = []


def _drop_fake_copies():
    for path in FAKE_COPIES:
        try:
            os.unlink(path)
        except OSError:
            pass


atexit.register(_drop_fake_copies)


class FakeViewer:
    """Only what the save path asks of a Viewer."""

    def password_now(self):
        """Item P's state (unverified-design 7), which _not_ready asks: a
        file still open without a password, as every tab here is."""
        return False

    def __init__(self):
        self.pending = ["a mark", "another"]
        # No undo bubble shown: a command in the tab has none to end (8.4).
        self.bubble = None
        # The document and a loaded layout: ctrl+s and on_pre_save judge
        # the tab by them now -- a tab still loading, or showing a file
        # that is gone, is not let near a write (the save net, S3 and S6).
        self.path = pdf
        self.layout = object()
        # And what the file is, as a real Viewer records it when it starts:
        # a Save As with the document still there is never taken for a
        # rename of it (follow_rename).
        self.identity = savenet.identity(os.stat(pdf))
        # Its claim, from the same stat: a loaded Viewer has claimed the
        # file it read (Viewer._claim: version (gen, (mtime_ns, size))),
        # which the save net's cause compares (_failed_cause).
        self.version = (1, V.file_state(pdf))
        # The text index's state, which a Save As resets once its copy went
        # over (C-11).
        self.index_state = "absent"
        # How many times flush_pending ran (a count of the fake's own);
        # `flushed` is the real Viewer's: the last flush's (added or
        # edited, removed), which the save's line reads.
        self.flush_calls = 0
        self.flushed = (0, 0)
        self.repaired = 0
        self.wrote_into = None
        # What the TAB was pointed at while the write happened. Sublime
        # watches the file a view names, so a write under a tab still naming
        # the document makes the watcher reload it a second later and eat
        # whatever the reader pressed. See the ordering check below.
        self.named_during_write = "never called"
        self.view = None
        # The declined-reload rule's state: claimed.
        self.disk = ("claimed", None)
        # Its tool: this system's (a Save As asks what the tab's tool can
        # reach -- the tool map's F1 -- and a real Viewer always has one).
        self.backend = types.SimpleNamespace(tools={}, doc_tool="mutool")

    def busy(self):
        """Viewer.busy(): the find's guard around PdfPane's own edits."""
        import contextlib
        return contextlib.nullcontext()

    def suffix_region(self):
        """No find panel's host line on this tab (C1, step 8b)."""
        return None

    def _relay_if_mine(self):
        """X's end relays a host line a save cleared: none here."""

    @property
    def claim(self):
        """Viewer.claim: the file this tab's document is of."""
        return self.version[1]

    @property
    def claim_gen(self):
        return self.version[0]

    def buffer_is_ours(self):
        """The tab's buffer is its page lines: a Save As of any other is
        refused (C1, step 8b)."""
        return True

    def buffer_was_written(self):
        """Viewer.buffer_was_written: the buffer is the page lines this tab
        last wrote (the save's capture asks it, _capture)."""
        return True

    def write_copy(self, into, sizes=None, whole=None, named=None):
        """A Save As's copy, written into PdfPane's own temp file before
        Sublime writes the target (v3.13), the tab untouched."""
        self.copied_into = into
        FAKE_COPIES.append(into)
        with open(into, "wb") as fh:
            fh.write(b"%PDF-1.4\n% a copy\n")
        # The real one's five: write_pending's four (the run's Flushed,
        # which says whether the copy went whole) and the marks it wrote.
        return len(self.pending), [], 0, V.R.Flushed(), list(self.pending)

    def flush_pending(self, into=None, made=None):
        if self.view is not None:
            self.named_during_write = self.view.file_name()
        # `into` is a Save As. The fake could not take it at first, so the
        # write failed for real and the checks below were measuring the
        # failure path while claiming to measure the success one -- which is
        # how the tab came to follow a copy that was never written.
        self.flush_calls += 1
        n = len(self.pending)
        self.flushed = (n, 0)           # the fake's marks are additions
        self.pending = []
        self.wrote_into = into
        if into:
            # The finished copy over Sublime's write, as the real one does.
            shutil.copyfile(made[0], into)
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
        if name == "pdf_pane_touch" and not self.read_only:
            self.modified = True        # a change Sublime counts (V310-1)


marked = SavingView(pdf)
marked.settings().set("pdf_pane", True)
marked.settings().set("pdf_pane_path", pdf)
viewer = FakeViewer()
V.VIEWERS[marked.id()] = viewer

MESSAGES = []
sublime.status_message = lambda m: MESSAGES.append(m)

check("with marks pending, a plain save is let through",
      listener.on_text_command(marked, "save", {}) is None)
check("and so is Save As, which needs to reach on_pre_save to copy",
      listener.on_text_command(marked, "prompt_save_as", {}) is None)

P.PdfPaneRefuseSaveCommand(marked).run(None)
check("ctrl+s over a pending mark starts Sublime's save",
      marked.ran == ["save"], repr(marked.ran))


# The flush itself, reached the way a save reaches it. This is the whole
# of the write path's production wiring: on_pre_save is the only caller of
# flush_pending() anywhere in the package.
before = open(pdf, "rb").read()
viewer.view = marked
listener.on_pre_save(marked)
# THE ORDERING, and the whole reason it matters: Sublime watches the file a
# view is pointed at, so the marks must not go into the document while this
# tab still names it. They did, and the watcher's reload a second later ate
# the reader's next keystroke -- a Save As that "did nothing", measured in
# the editor 2026-08-29.
check("the write happens with the tab pointed AWAY from the document",
      viewer.named_during_write not in (pdf, "never called"),
      repr(viewer.named_during_write))
check("on_pre_save reaches the flush on a named tab",
      viewer.flush_calls == 1, "flushed %d time(s)" % viewer.flush_calls)
check("and the document itself is untouched by the flush's fakery",
      open(pdf, "rb").read() == before)
listener.on_post_save(marked)

# Save As, with the rename already done -- which is the order Sublime uses,
# measured 2026-08-28, and the reason a Save As can be told from a Save at
# all. Sublime's write DOES land on the file the reader named now, and ours
# goes over it in on_post_save; write_probe holds that end against a real
# document. This used to divert the view off the destination so Sublime's
# write would miss it, and Sublime cannot finish a save whose destination
# moves under it -- measured 2026-08-29, "Unable to save <target>" with an
# empty error string, over a copy that was written and correct.
chosen = os.path.join(tmp, "a copy.pdf")
# The plain save's read-back, landed as Sublime's read would land it: this
# fake's Revert reads nothing, and a Save As while a read-back is in flight
# is refused (C1, step 8b).
V.read_back_done(marked)
marked._name = chosen
MESSAGES[:] = []
listener.on_pre_save(marked)
check("the tab is left where Sublime put it, so the save can finish",
      marked.file_name() == chosen, marked.file_name())
# v3.13: the copy is written here, into a temp file of PdfPane's own, so
# that everything that can fail fails before Sublime writes the target; but
# nothing of ours lands AT the target until Sublime is done with it.
check("the copy is written before Sublime's write, but not at the target",
      getattr(viewer, "copied_into", chosen) != chosen
      and os.path.isfile(viewer.copied_into) and not MESSAGES,
      repr((getattr(viewer, "copied_into", None), MESSAGES[-1:])))
with open(chosen, "w") as fh:
    fh.write("\n\n\n")                 # Sublime's own write of the buffer
listener.on_post_save(marked)
check("the copy is written once Sublime has finished, naming both files",
      bool(MESSAGES) and "a copy.pdf" in MESSAGES[-1]
      and "slides.pdf" in MESSAGES[-1], repr(MESSAGES[-1:]))
check("and afterwards the tab wears the COPY, not the original -- a Save "
      "As moves you onto what you saved",
      marked.file_name() == chosen, marked.file_name())
check("the target holds the copy, and the temp copy is gone",
      open(chosen, "rb").read().startswith(b"%PDF")
      and not os.path.exists(viewer.copied_into))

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
    def write_copy(self, into, sizes=None, whole=None, named=None):
        raise IOError("no room on device")


V.VIEWERS[broken.id()] = RefusingViewer()
broken._name = os.path.join(tmp, "nowhere.pdf")
MESSAGES[:] = []
listener.on_pre_save(broken)
listener.on_post_save(broken)
check("a failed Save As leaves the tab on the document it was on",
      broken.file_name() == pdf, broken.file_name())
# The PDF is the file the tab read (its claim) and is writable, so the
# save net's cause is "other": Rule U keeps "is unchanged" (v10-F1).
check("and says so, rather than reporting a copy nobody has",
      MESSAGES[-1:] == ["PdfPane: could not write the copy nowhere.pdf (no "
                        "room on device) -- nothing was written there, and "
                        "slides.pdf is unchanged"],
      repr(MESSAGES[-1:]))
check("and writes nothing at the path that was named",
      not os.path.exists(os.path.join(tmp, "nowhere.pdf")))
# v3.13: the copy failed before Sublime's write, so the Save As was refused
# (a refused save reads nothing back, and Sublime's state stays the
# PDF's): the tab reads dirty over the marks it still holds at once, with
# no "changed on disk" (box-diag).
check("and the tab reads dirty over the marks it still holds (save net "
      "v3.11 M1; v3.13: refused before Sublime's write, nothing read)",
      broken.is_dirty() and "pdf_pane_touch" in broken.ran
      and "revert" not in broken.ran and broken.read_only, repr(broken.ran))

# And the revert-check: with no file name, the whole path goes dead. This
# is what the shipped default used to do to every reader.
nameless = SavingView(None)
nameless.settings().set("pdf_pane", True)
nameless.settings().set("pdf_pane_path", pdf)
starved = FakeViewer()
V.VIEWERS[nameless.id()] = starved
listener.on_pre_save(nameless)
check("a tab with no file name reaches no flush -- the old default",
      starved.flush_calls == 0)

# ----------------------------------------------------------------------
# 5. a Split View clone its original left behind (design 14.23.17.19 I1)
# ----------------------------------------------------------------------
# Master's interim patch (b372141) checked this here, against its own
# _diverted / _unkeyed path. On the save net's branch the build's 15g
# replaces that path -- the clone is adopted and its save does the keyed
# work through the buffer's record (_Gap) -- so every arm of master's
# section 5 runs in savenet_probe.py instead, against the build's model of
# a hookless close: rows 216 and 217 (the closes, the reload, the clone's
# pre first or alone, the content routes, the controls, the fault path),
# 218 (a BOM PDF, and page lines holding "%PDF" -- X-API since (C) took the
# belt out) and 219 (two clones, a header with no .pdf name, the orphan
# deciding for a writable clone, no room for a decoy, a read-only .txt).

print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)

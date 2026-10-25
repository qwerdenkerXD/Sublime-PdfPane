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

    def line_height(self): return 18.0      # what round 18 measured at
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
        # What the TAB was pointed at while the write happened. Sublime
        # watches the file a view names, so a write under a tab still naming
        # the document makes the watcher reload it a second later and eat
        # whatever the reader pressed. See the ordering check below.
        self.named_during_write = "never called"
        self.view = None

    def flush_pending(self, into=None):
        if self.view is not None:
            self.named_during_write = self.view.file_name()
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
      viewer.flushed == 1, "flushed %d time(s)" % viewer.flushed)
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
marked._name = chosen
MESSAGES[:] = []
listener.on_pre_save(marked)
check("the tab is left where Sublime put it, so the save can finish",
      marked.file_name() == chosen, marked.file_name())
check("and nothing of ours is written before Sublime is done",
      not MESSAGES, repr(MESSAGES[-1:]))
listener.on_post_save(marked)
check("the copy is written once Sublime has finished, naming both files",
      bool(MESSAGES) and "a copy.pdf" in MESSAGES[-1]
      and "slides.pdf" in MESSAGES[-1], repr(MESSAGES[-1:]))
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

# ----------------------------------------------------------------------
# 5. a Split View clone its original left behind (design 14.23.17.19 I1)
# ----------------------------------------------------------------------
# MEASURED on master 7356f85 (v314rig, CLOSE-SELECTED, 3/3 on every arm):
# a clone of a PdfPane tab carries no pdf_pane_* setting, and once the
# original is closed -- plain ctrl+w, or Close Selected Tabs, which fires no
# close hook at all -- a save of the clone wrote its page lines over the
# PDF: 138 B of CRLF newlines. Nothing here asks the refusal: the clone's
# ctrl+s is Sublime's own save, so on_pre_save is all there is.
#
# The model: one buffer, its name and text shared by its views, as
# Sublime's are -- retarget() renames the BUFFER, and naming a file that
# exists reads it into the buffer, which Sublime does without calling it a
# reload (measured 2026-08-26). A save runs every open view's pre, writes
# the text to the buffer's name, then every post. A closed view leaves
# window.views(); whether buffer().views() and its settings still answer
# for it is modelled both ways (R17 measured is_valid() True after ctrl+w).


class Buffer:
    _next = [100]

    def __init__(self, name, text):
        self.name, self.text = name, text
        self.views = []                 # every view made on it, closed too
        self.id = Buffer._next[0]
        Buffer._next[0] += 1

    def save(self, first=None, skip=None, post_if_failed=True):
        """Sublime's save of this buffer: the pres, the write, the posts.
        `first` runs its hooks before the other open views'; `skip`'s
        never come (a hypothetical: every measured save ran them all).
        False if the write failed ("Unable to save")."""
        order = sorted((v for v in self.open_views() if v is not skip),
                       key=lambda v: v is not first)
        for view in order:
            listener.on_pre_save(sublime.fresh(view))
        try:
            with open(self.name, "wb") as handle:
                handle.write(self.text.replace("\n", "\r\n")
                             .encode("utf-8"))
            wrote = True
        except OSError:
            # "Unable to save". A refused save still gets its posts on
            # every route measured (the save net's rig: rc2, rcp, R1);
            # `post_if_failed=False` is the unmeasured case master's
            # five-second timer covers.
            wrote = False
            if not post_if_failed:
                return wrote
        for view in order:
            listener.on_post_save(sublime.fresh(view))
        sublime.drain()
        return wrote

    def open_views(self):
        return [v for v in self.views if v.open]


class PaneView:
    _next = [1000]

    def __init__(self, store, read_only=True):
        self.store = store
        store.views.append(self)
        self.open = True
        self.read_only = read_only
        self._s = sublime._Settings()
        self.id_ = PaneView._next[0]
        PaneView._next[0] += 1

    def clone(self):
        """Split View: a second view on the buffer, carrying no pdf_pane_*
        setting (measured: 14.23.17.3) and read-only like its original."""
        return PaneView(self.store, self.read_only)

    def id(self): return self.id_
    def buffer_id(self): return self.store.id
    def buffer(self): return self
    def views(self):                    # Buffer.views(), closed ones linger
        return [sublime.fresh(v) for v in self.store.views]
    def is_valid(self): return True     # R17: True after a close as well
    def window(self): return WINDOW if self.open else None
    def file_name(self): return self.store.name
    def settings(self): return self._s
    def is_read_only(self): return self.read_only
    def is_dirty(self): return True
    def set_status(self, k, v): pass
    def erase_status(self, k): pass
    def size(self): return len(self.store.text)

    def substr(self, region):
        return self.store.text[region.begin():region.end()]

    def find(self, pattern, start, flags=0):
        import re
        found = re.compile(pattern).search(self.store.text, start)
        return sublime.Region(found.start(), found.end()) if found \
            else sublime.Region(-1, -1)

    def line(self, point):
        text = self.store.text
        begin = text.rfind("\n", 0, point) + 1
        end = text.find("\n", point)
        return sublime.Region(begin, len(text) if end < 0 else end)

    def retarget(self, name):
        if not self.open:
            return                      # a closed view's call acts on nothing
        self.store.name = name
        if os.path.isfile(name):
            with open(name, "rb") as handle:
                self.store.text = handle.read().decode("latin-1")


class PaneWindow:
    def id(self): return 7
    def views(self, include_transient=False):
        return [sublime.fresh(v) for b in BUFFERS for v in b.open_views()]
    def active_view(self): return None


WINDOW = PaneWindow()
BUFFERS = []
sublime._windows[:] = [WINDOW]
V.VIEWERS.clear()                       # section 4's fakes are not Viewers

# Every raise the net prints. A route that raised would still divert a
# save named .pdf -- the fault path -- and pass every check below without
# the route working: so the arms are checked to have taken none.
FAULTS = []
_print_exc = P.traceback.print_exc


def counted_print_exc(*args, **kwargs):
    FAULTS.append(sys.exc_info()[1])
    _print_exc(*args, **kwargs)


P.traceback.print_exc = counted_print_exc


class ClosingViewer:
    """What on_pre_close and the net ask of a Viewer: nothing pending."""

    def __init__(self, view, path):
        self.view, self.path, self.pending = view, path, []
        self._shared_key = ("buffer", view.buffer_id())

    def close(self):
        V.VIEWERS.pop(self.view.id(), None)

    def ensure_buffer(self):
        # A Viewer's repair: one line per page again, in the shared buffer.
        self.view.store.text = PAGES


PAGES = "\n" * 69                       # 69 pages, as the rig's c.pdf


def a_pdf(name="c.pdf", body=None):
    path = os.path.join(tmp, name)
    with open(path, "wb") as handle:
        handle.write(ORIGINAL if body is None else body)
    return path


def keyed_tab(path, text=PAGES):
    store = Buffer(path, text)
    BUFFERS.append(store)
    tab = PaneView(store)
    tab.settings().set("pdf_pane", True)
    tab.settings().set("pdf_pane_path", path)
    V.VIEWERS[tab.id()] = ClosingViewer(tab, path)
    return tab, tab.clone()


def close(view, hooks=True, forget=False):
    """ctrl+w (hooks) or Close Selected Tabs (no hook, the Viewer left
    behind). `forget`: the closed view's settings read empty, as F1 saw
    them by +215 ms, and buffer().views() no longer lists it."""
    if hooks:
        listener.on_pre_close(sublime.fresh(view))
    view.open = False
    if forget:
        view.settings().clear()
        view.store.views.remove(view)


def unchanged(path, body=None):
    return open(path, "rb").read() == (ORIGINAL if body is None else body)


for label, hooks, forget, reload in (
        ("ctrl+w on the original", True, False, False),
        ("Close Selected Tabs (no hook, its Viewer left)", False, False,
         False),
        ("no hook, the closed view's keys read empty", False, True, False),
        ("no hook, then a plugin reload empties VIEWERS", False, False,
         True)):
    pdf = a_pdf()
    tab, clone = keyed_tab(pdf)
    close(tab, hooks, forget)
    if reload:
        V.VIEWERS.clear()
    MESSAGES[:] = []
    clone.store.save()
    check("%s: a save of the clone leaves the PDF" % label, unchanged(pdf),
          "%d bytes" % os.path.getsize(pdf))
    check("  and the status line says so",
          any("leftover view of c.pdf" in m for m in MESSAGES),
          repr(MESSAGES[:1]))
    check("  and the clone names the PDF again", clone.file_name() == pdf,
          clone.file_name())
    # The put-back read the PDF into the buffer (nothing repairs a clone):
    # the buffer now holds its bytes, and a second save must not write
    # them back as text either (the attack's F5).
    clone.store.save()
    check("  and a second save, over the PDF's bytes read back, too",
          unchanged(pdf), "%d bytes" % os.path.getsize(pdf))
    check("  and nothing is left diverted or held",
          not listener._diverted and not listener._rescue)
    V.VIEWERS.clear()

# The work does not depend on the hooks' order: with the original still
# open, the clone's pre coming FIRST (a dragged tab, unmeasured) acts for
# it, and the original's own pre then finds its save diverted already.
pdf = a_pdf()
tab, clone = keyed_tab(pdf)
MESSAGES[:] = []
clone.store.save(first=clone)
check("the clone's pre first, the original open: the PDF is left",
      unchanged(pdf), "%d bytes" % os.path.getsize(pdf))
check("  and both name the PDF again, nothing left diverted",
      tab.file_name() == pdf and not listener._diverted
      and not listener._rescue)
tab.store.save(first=tab)
check("the original's pre first, as measured: the PDF is left",
      unchanged(pdf))
tab.store.save(skip=tab)
check("and if the open original's own pre never came, the clone's acts",
      unchanged(pdf), "%d bytes" % os.path.getsize(pdf))
# Its post never comes either, so the divert is the original's until the
# five-second timer puts the name back, as for any save without a post.
sublime.drain_delayed()
check("  and the timer puts the name back", tab.file_name() == pdf
      and not listener._diverted, tab.file_name())
V.VIEWERS.clear()

# Two clones left behind: the second view's pre comes while the first has
# the buffer on the decoy, and must not divert it a second time -- that
# would put the buffer back on the first decoy, a deleted file, not the PDF.
pdf = a_pdf()
tab, clone = keyed_tab(pdf)
other = clone.clone()
close(tab, hooks=False)
clone.store.save()
check("two clones, no hook: the PDF is left and the buffer names it",
      unchanged(pdf) and clone.file_name() == pdf, clone.file_name())
V.VIEWERS.clear()

# A PDF bigger than the snapshot's limit is diverted all the same: the
# divert needs no snapshot, and over the limit a clone's save is the
# measured loss at its worst.
limit = listener.RESCUE_LIMIT
P.PdfPaneListener.RESCUE_LIMIT = 16
pdf = a_pdf()
tab, clone = keyed_tab(pdf)
close(tab)
clone.store.save()
P.PdfPaneListener.RESCUE_LIMIT = limit
check("over RESCUE_LIMIT, the clone's save still leaves the PDF",
      unchanged(pdf), "%d bytes" % os.path.getsize(pdf))
check("  and names it again", clone.file_name() == pdf)

# Recognised by content, with no PdfPane state at all: the name in any
# case, a header within the first 1024 bytes whatever the name, and a
# deleted PDF, which a save must not bring back as page lines.
BOM = b"\xef\xbb\xbf" + ORIGINAL
for name, body, what in (("C.PDF", None, "a .PDF in capitals"),
                         ("c.bin", BOM, "no .pdf, a BOM before %PDF"),
                         ("gone.pdf", None, "a deleted .pdf")):
    pdf = a_pdf(name, body)
    tab, clone = keyed_tab(pdf)
    close(tab)
    if name == "gone.pdf":
        os.unlink(pdf)
    clone.store.save()
    if name == "gone.pdf":
        check("%s: no page lines brought back" % what,
              not os.path.exists(pdf))
    else:
        check("%s: the PDF is left" % what, unchanged(pdf, body))

# The controls: what is not PdfPane's saves as it always did.
def plain(name, text, read_only, body=None):
    path = a_pdf(name, body) if body is not None else os.path.join(tmp, name)
    store = Buffer(path, text)
    BUFFERS.append(store)
    return PaneView(store, read_only), path


view, path = plain("notes.txt", "my text\n", False)
view.store.save()
check("an ordinary text save is written",
      open(path, "rb").read() == b"my text\r\n")
view, path = plain("raw.pdf", "%PDF-1.4 as text\n", False, ORIGINAL)
view.store.save()
check("a PDF opened as text, writable, saves normally",
      open(path, "rb").read() == b"%PDF-1.4 as text\r\n")
view, path = plain("blank.txt", "\n\n\n", True)
view.store.save()
check("a read-only buffer of blank lines named .txt is written",
      open(path, "rb").read() == b"\r\n\r\n\r\n")

# A Viewer left behind decides alone when the content cannot: another
# package cleared the clone's read-only flag (orphan_of).
pdf = a_pdf()
tab, clone = keyed_tab(pdf)
close(tab, hooks=False)
clone.read_only = False
clone.store.save()
check("no hook, the clone made writable: the orphan Viewer keeps the PDF",
      unchanged(pdf), "%d bytes" % os.path.getsize(pdf))
V.VIEWERS.clear()

# No room for a decoy (a full temp folder), over the limit so no snapshot
# either (the review's R3): the save is pointed where it cannot land. As
# measured, the failed save still gets its post, which puts the name back
# (R5); then, unmeasured, a failed save with no post, where the timer does.
for post in (True, False):
    pdf = a_pdf("noroom.pdf")
    tab, clone = keyed_tab(pdf)
    close(tab)
    real_mkstemp = P.tempfile.mkstemp
    P.tempfile.mkstemp = lambda *args, **kwargs: (_ for _ in ()).throw(
        OSError(28, "No space left on device"))
    P.PdfPaneListener.RESCUE_LIMIT = 1
    MESSAGES[:] = []
    try:
        wrote = clone.store.save(post_if_failed=post)
    finally:
        P.tempfile.mkstemp = real_mkstemp
        P.PdfPaneListener.RESCUE_LIMIT = limit
    how = "with its post" if post else "no post (unmeasured)"
    check("no room for a decoy, %s: the save fails, the PDF is left" % how,
          unchanged(pdf) and wrote is False, "%d bytes, wrote %r"
          % (os.path.getsize(pdf), wrote))
    check("  and the status line says refused",
          any("save was refused" in m for m in MESSAGES), repr(MESSAGES[:1]))
    refusal = getattr(listener, "REFUSAL", None)
    check("  and nothing is made where it was pointed", refusal is not None
          and not os.path.exists(os.path.dirname(refusal)), repr(refusal))
    if post:
        check("  and the post puts the name back, before any timer",
              clone.file_name() == pdf and not listener._diverted,
              clone.file_name())
    sublime.drain_delayed()
    check("  and after the timer the name is back", clone.file_name() == pdf
          and not listener._diverted, clone.file_name())
    listener._rescue.clear()
    V.VIEWERS.clear()


# The belt, for a divert that does not take (the case it exists for), over
# page lines holding the find panel's host line for the query "%PDF"
# within the first 1024 bytes (the review's R1): it must put the PDF back.
import PdfPane.decoys as D
host = " " + D.layout("%PDF").text
pdf = a_pdf("hostline.pdf")
tab, clone = keyed_tab(pdf, "\n" + host + PAGES[2:])
real_divert = listener._divert
listener._divert = lambda view, path: None
try:
    tab.store.save(first=tab)
finally:
    listener._divert = real_divert
check("page lines holding \"%PDF\" over the PDF: the belt puts it back",
      unchanged(pdf), "%d bytes, head %r"
      % (os.path.getsize(pdf), open(pdf, "rb").read(24)))
V.VIEWERS.clear()

check("no arm above took the recognition's fault path", not FAULTS,
      repr(FAULTS[:3]))

# A fault in the recognition refuses a PDF's save and nothing else.
real = getattr(V, "live_keyed", None)


def planted(view):
    raise RuntimeError("planted")


V.live_keyed = planted
view, path = plain("fault.txt", "text\n", False)
view.store.save()
check("a raise in recognition lets a text save go on",
      open(path, "rb").read() == b"text\r\n")
pdf = a_pdf("fault.pdf")
view = PaneView(Buffer(pdf, "anything\n"), False)
BUFFERS.append(view.store)
view.store.save()
check("and refuses a save named after a PDF", unchanged(pdf))
check("  both by the planted raise",
      [str(fault) for fault in FAULTS] == ["planted", "planted"],
      repr(FAULTS))
V.live_keyed = real
del FAULTS[:]

# The belt reads the header as mutool does (a6b728d): a BOM-prefixed PDF
# a diverted save never touched is left alone and not called undone.
pdf = a_pdf("bom.pdf", BOM)
tab, clone = keyed_tab(pdf)
MESSAGES[:] = []
tab.store.save(first=tab)
check("a BOM before %PDF: the belt says nothing was undone",
      unchanged(pdf, BOM) and not any("undone" in m for m in MESSAGES),
      repr(MESSAGES[-1:]))
V.VIEWERS.clear()
P.traceback.print_exc = _print_exc
check("and no fault after the plant", not FAULTS, repr(FAULTS[:3]))

print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)

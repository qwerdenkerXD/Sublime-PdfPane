"""Print: the PDF's pages, the way Sublime prints a buffer.

His decision (2026-10-15): print "the way Sublime does, just with the pages
instead of plain text". Sublime's File > Print is Default's `html_print`: it
writes the buffer as HTML to a temp file and opens it in the browser, whose
dialog does the printer, the range, the copies and the preview. This does
the same with the PDF's PAGES, drawn at print resolution (printout.py
writes the page, renderer.py draws the sheets).

How it is reached. This module defines its own `html_print`. Loading after
Default, it replaces Default's on the menu, the palette, a key and the
console API -- measured on 4213 -- decides whether this is a PDF print, and
hands everything else to the `html_print` that would have run without
PdfPane. An ordinary tab's Print never breaks: every PdfPane line before
the hand-over is guarded, anything unexpected delegates, and the class is
never disabled -- a disabled or raising `html_print` prints nothing on any
tab, with no fallback (measured). It changes only in two refusals: an input
panel, and a `.pdf` tab that is not a PdfPane view.

Its own module so that find stays unchanged by construction: findui.py is
not edited for this, and print reuses find's own family predicate.

ctrl+p is Goto Anything and is never bound or claimed.
"""

import errno
import os
import pathlib
import shutil
import sys
import tempfile
import threading
import time
import traceback
import types
import webbrowser

import sublime_plugin

from . import host as sublime
from . import declined
from . import findui
from . import keys
from . import printout
from . import renderer as R
from . import viewer as V

pkg = __name__.split(".")[0]

# What decide() answers. Anything else -- False and None included --
# delegates: DELEGATE is the fall-through, not a case.
DELEGATE = "delegate"
REFUSE = "refuse"
SAY = "say"
PRINT = "print"

NOT_IN_INPUT_PANEL = ("PdfPane: not while an input panel is open -- close "
                      "it and print again")
NOT_A_PDFPANE_VIEW = ("PdfPane: this tab is not a PdfPane view of %s -- "
                      "print from one (File ▸ Open PDF…)")
NO_DELEGATE = ("PdfPane: Sublime's own Print is not available here -- "
               "nothing was printed")
NOT_A_PDF_TAB = "PdfPane: Print is for a PDF tab -- this is not one"
# A tool's text through declined.reason (B-1): " (text)" or " -- see the
# console"; the traceback is on the console either way.
COULD_NOT_START = "PdfPane: could not start printing%s"

READER_STATE = {
    # The facts are declined's, every line's own (unverified-design 5).
    "loading": declined.LOADING_FACT + " -- print again in a moment",
    "missing": declined.MISSING_FACT + " -- print it when it is back",
    "no renderer": declined.NO_RENDERER_FACT + " -- " + R.SEE_STATUS,
    "not open": declined.NOT_OPEN_FACT + " -- PdfPane: Reload tries again; "
                "print after that",
}
ALREADY = ("PdfPane: already preparing %s for printing (%d of %d) -- "
           "\"PdfPane: Cancel printing\" stops it")
_NEEDS_PDFTOCAIRO = ("PdfPane: printing with Poppler needs pdftocairo (part "
                     "of Poppler)")
NEEDS_PDFTOCAIRO = _NEEDS_PDFTOCAIRO + " -- install it, or mutool"
#: The same, when mutool cannot be the answer: why, from backend_clause
#: (R3-4) ...
NEEDS_PDFTOCAIRO_BECAUSE = _NEEDS_PDFTOCAIRO + " -- install it; %s"
#: ... and when a backend found now can print: reopening is the remedy,
#: not an install (review F6).
NEEDS_PDFTOCAIRO_REOPEN = _NEEDS_PDFTOCAIRO + "; %s"
RANGE_CAPTION = ("Print pages (Enter for all %d -- about %d MB on disk, more "
                 "for photographs):")
NO_SPACE = "PdfPane: not enough space in %s to prepare %s (about %d MB)"
KEPT_CHANGING = ("PdfPane: the PDF kept changing while it was copied -- "
                 "print again when the build is done")
#: MARKS_FAILED and MARKS_WORDS are templates: {save} is this platform's
#: key (keys.name), formatted where they are raised.
MARKS_FAILED = ("PdfPane: could not add your unsaved marks to the print -- "
                "save ({save}) and print again")
NOT_ALLOWED = ("PdfPane: this PDF does not allow printing -- \"PdfPane: "
               "Open in external viewer\" may")
# What the page says for those, after "PdfPane could not prepare these
# pages: " (printout.FAILED_TEXT).
NOT_ALLOWED_WORDS = "this PDF does not allow printing"
MARKS_WORDS = ("your unsaved marks could not be added -- save ({save}) and "
               "print again")
# A Poppler tab's print with marks (R-TOOLSAVE, the review's print
# finding): no save can write them either, so no "save and print again";
# what can is on the console (viewer.view_only_said).
MARKS_VIEW_ONLY = ("PdfPane: could not add your unsaved marks to the print "
                   "-- this tab is drawn by %s (view only), which cannot "
                   "write annotations (see the console)")
MARKS_VIEW_ONLY_WORDS = ("your unsaved marks could not be added -- this tab "
                         "is drawn by %s (view only), which cannot write "
                         "annotations")
# The tab's mutool gone mid-session (R-TOOLSAVE (b)), found before the
# marks' write as a save finds it: the tool and what keeps the marks are on
# the console (viewer.tool_gone_said), never "save (ctrl+s) and print
# again", which the save refuses as "tool gone".
MARKS_TOOL_GONE = ("PdfPane: could not add your unsaved marks to the print "
                   "-- the tab's %s is gone (see the console)")
MARKS_TOOL_GONE_WORDS = ("your unsaved marks could not be added -- the tab's "
                         "%s is gone")
NO_BROWSER = "PdfPane: no browser opened the pages -- see the console"
PROGRESS = "PdfPane: preparing pages for printing -- %d of %d"
PREPARED = "PdfPane: prepared %s for printing in %.1f s"
ALL_IN = "PdfPane: all %d pages are in your browser"
ONE_IN = "PdfPane: the page is in your browser"
CANCELLED = "PdfPane: printing cancelled"
NOTHING_TO_CANCEL = "PdfPane: nothing is being prepared for printing"
FAILED = "PdfPane: printing failed -- %s"
COULD_NOT_PREPARE = "PdfPane: could not prepare the pages for printing%s"

# Free space a job keeps in hand beyond what it writes, and per chunk.
SPARE_BYTES = 64 * 1024 * 1024
# What a job that failed for want of space says, on either backend and on
# either side of wsl.exe; the tool's own words go to the console only.
DISK_FULL = "the disk is full"
UNEXPECTED = "something went wrong -- see the console"
_DISK_FULL_ERRNOS = (errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC))
NO_SCRATCH = ("PdfPane: WSL's /tmp could not take the print's intermediate "
              "pages, so they go to %s, which is slower")
# Room for the pages there, not for the document's copy as well (W-7): the
# pages stay there, and the chain runs on the job folder's copy.
NO_COPY_ROOM = ("PdfPane: WSL's /tmp has room for the print's pages but not "
                "for its copy of %s, so the marks and the print rules run on "
                "the job folder's copy, which is slower")
# How long a cancelled job waits for each of its processes to die.
KILL_WAIT = 5.0


# ------------------------------------------------- which html_print runs

def command_name(cls):
    """A command class's name, as Sublime derives it; None if it raises.

    Called on an instance made without __init__ and without a view, so no
    class's constructor runs here; guarded per class, because the list it
    walks holds every package's commands.
    """
    try:
        return cls.__new__(cls).name()
    except Exception:
        return None


def ours(cls):
    """Is this class PdfPane's own? By module, never by a name prefix: a
    package called PdfPaneTools is somebody else's."""
    m = getattr(cls, "__module__", "") or ""
    return m == pkg or m.startswith(pkg + ".")


def html_prints():
    """Every html_print class registered, in registration order -- the last
    is the one Sublime runs."""
    return [c for c in list(sublime_plugin.text_command_classes)
            if command_name(c) == "html_print"]


def other_html_prints():
    """Every html_print class that is not ours, in registration order."""
    return [c for c in html_prints() if not ours(c)]


def _delegate_exists():
    try:
        return bool(other_html_prints())
    except Exception:
        return False


def find_delegate():
    """The html_print that would run without PdfPane, at call time.

    The last other html_print registered BEFORE ours -- a third package's
    loaded before PdfPane wins over Default, as it would without us -- or
    Default's own class by module when the walk finds none or raises.
    """
    try:
        prints = html_prints()
        mine = [i for i, c in enumerate(prints) if ours(c)]
        before = prints[:mine[0]] if mine else prints
        found = [c for c in before if not ours(c)
                 and issubclass(c, sublime_plugin.TextCommand)]
        if found:
            return found[-1]
    except Exception:
        pass
    try:
        return getattr(sys.modules.get("Default.html_print"),
                       "HtmlPrintCommand", None)
    except Exception:
        return None


def winning_html_print():
    """The html_print class Sublime runs now: the last one registered.
    For Status, which names it and its module."""
    found = html_prints()
    return found[-1] if found else None


def html_print_defined():
    """Whether this module defined PdfPane's html_print at import."""
    return "HtmlPrintCommand" in globals()


# --------------------------------------------------------- the decision

def log_traceback(what):
    print("PdfPane: %s failed:" % what)
    traceback.print_exc()


def quietly(fn, *args):
    """fn(*args), or None after the exception went to the console. Its own
    logging cannot raise out of it either."""
    try:
        return fn(*args)
    except Exception:
        try:
            log_traceback(getattr(fn, "__name__", "printing"))
        except Exception:
            pass
        return None


def window_of(view):
    return (view.window() if view is not None else None) \
        or sublime.active_window()


def is_tab(view):
    # sheet_id(), never sheet(): a widget's sheet() is TextSheet(0), which
    # is truthy (measured on 4213).
    return view is not None and view.sheet_id() != 0


def pdf_tab(view):
    return is_tab(view) and bool(view.settings().get("pdf_pane_path"))


def print_subject(view):
    """The PdfPane tab a Print on `view` means, or None.

    The tab itself; for a Split View clone (which carries no pdf_pane_*
    setting), the PdfPane tab on its buffer; for the find or replace
    field over a PdfPane tab, the tab behind it. Every other panel prints
    itself, as Sublime does.

    The tab BEHIND the field is the window's active_sheet() here, while
    find uses its activation-tracked target (findui.target_of); the two
    can differ after a missed activation. Reconciling them belongs to the
    later find fix.
    """
    if is_tab(view):
        # The one owner lookup (B7): the view itself when it carries the
        # key, else its buffer's live keyed view -- never a view closed
        # without a hook (V.tab_of).
        tab = V.tab_of(view)
        return tab if pdf_tab(tab) else None
    if findui.is_find_family_widget(view):
        window = window_of(view)
        sheet = window.active_sheet() if window is not None else None
        tab = sheet.view() if sheet is not None else None
        return tab if pdf_tab(tab) else None
    return None


def decide(view):
    """(kind, payload) for a Print on `view`."""
    if view.element() == findui.INPUT_PANEL:
        return REFUSE, NOT_IN_INPUT_PANEL
    subject = print_subject(view)
    if subject is not None:
        return PRINT, subject
    if is_tab(view):
        # A .pdf tab that is not a PdfPane view: one it gave up on, auto-open
        # off, a clone whose original closed. Exporting it would print its
        # hex.
        name = view.file_name() or ""
        if name.lower().endswith(".pdf"):
            return SAY, NOT_A_PDFPANE_VIEW % os.path.basename(name)
    return DELEGATE, None


def _tell(window, line):
    if window is not None:
        sublime.window_status_message(window, line)
    else:
        sublime.status_message(line)
    print(line)


def say(view, line):
    """The line in the status bar of the view's window, and the console."""
    _tell(window_of(view), line)


def answered(view):
    """decide() and act() for a Print on `view`; True when that was a PDF
    print or one of its refusals, False when it is not PdfPane's to answer.

    Both commands start here, so html_print and pdf_pane_print agree on
    every view. Every line of it is guarded: decide() raising is "not ours",
    and act() runs through quietly(). DELEGATE is the fall-through, so
    anything decide() did not mean -- None, False, an unknown kind -- is
    not ours either.
    """
    try:
        kind, payload = decide(view)
        claimed = kind in (REFUSE, SAY, PRINT)
    except Exception:
        quietly(log_traceback, "deciding whether this is a PDF print")
        return False
    if claimed:
        quietly(act, view, kind, payload)
    return claimed


def act(view, kind, payload):
    if kind in (REFUSE, SAY):
        return say(view, payload)
    try:
        start_print(payload, window_of(view), view)
    except Exception as e:
        log_traceback("starting a print")
        say(view, COULD_NOT_START % declined.reason(e))


if _delegate_exists():
    class HtmlPrintCommand(sublime_plugin.TextCommand):
        """Sublime's Print, for a PDF tab; everything else is handed on.

        Never is_enabled, is_visible, want_event or input: Sublime asks
        this class, not the delegate, and a disabled html_print prints
        nothing anywhere.
        """

        def run(self, edit, **args):
            # Through quietly, too: answered() raising as a whole is "not
            # ours", and the tab still prints through the delegate.
            if quietly(answered, self.view):
                return None
            delegate = quietly(find_delegate)
            if delegate is None:
                return quietly(say, self.view, NO_DELEGATE)
            # Outside every PdfPane try: its errors are its own.
            return delegate(self.view).run(edit, **args)
else:
    # No html_print to hand on to (none in this plugin host yet): File >
    # Print stays Sublime's, and PdfPane: Print still works. Popped so an
    # in-place reload cannot leave an old class registered.
    globals().pop("HtmlPrintCommand", None)


class PdfPanePrintCommand(sublime_plugin.TextCommand):
    """PdfPane: Print -- the same decision as html_print's, from the
    palette, for a host where PdfPane's html_print is not defined."""

    def run(self, edit):
        if not quietly(answered, self.view):
            quietly(say, self.view, NOT_A_PDF_TAB)


class PdfPaneCancelPrintingCommand(sublime_plugin.WindowCommand):
    """Stop preparing a print. The palette row is always there; the File
    menu's item (menu=true) only while a job runs."""

    def run(self, menu=False):
        job = _job
        if job is None or not job.running():
            return _tell(self.window, NOTHING_TO_CANCEL)
        job.cancel()
        _tell(self.window, CANCELLED)

    def is_visible(self, menu=False):
        if not menu:
            return True
        return _job is not None and _job.running()


# ------------------------------------------------------------- starting

_job = None


def print_folder():
    """Where the job folders go: Sublime's own rule, from html_print --
    the temp folder, or ~/Downloads on Linux when it exists, because
    Flatpak and Snap browsers cannot open files in /tmp."""
    if sys.platform == "linux":
        downloads = os.path.expanduser("~/Downloads")
        if os.path.exists(downloads):
            return downloads
    return tempfile.gettempdir()


def pages(n):
    """"1 page", "70 pages"."""
    return "%d page%s" % (n, "" if n == 1 else "s")


def _document_name(subject):
    return os.path.basename(subject.settings().get("pdf_pane_path")
                            or subject.file_name() or "")


def _pixels(boxes):
    return sum(w * h for _d, w, h in (R.print_scale(b.w_pt, b.h_pt)
                                      for b in boxes))


def start_print(subject, window, invoking=None, pages=None):
    """Print the PdfPane tab `subject`, from `window`. On the UI thread.

    `invoking` is the view Print ran on (a find field, a clone, the tab),
    whose print_using_browser names the browser, as html_print reads it.
    `pages` is what the range prompt chose; None asks it when the document
    is longer than the backend's threshold.
    """
    global _job
    name = _document_name(subject)
    state = V.reader_state(subject)
    if state != "ready":
        return _tell(window, READER_STATE[state] % name
                     if "%s" in READER_STATE[state] else READER_STATE[state])
    job = _job
    if job is not None and job.running():
        return _tell(window, ALREADY % (job.name, job.count(), job.total))
    viewer = V.for_view(subject)
    # It reads the file: asked before the page prompt in the declined state
    # (the declined-reload rule, Call 1), and refused in its other states.
    if not viewer.disk_allows("print") or viewer.read_refused():
        return
    backend = viewer.backend
    if not backend.can_print():
        can = lambda found: found.can_print()       # noqa: E731
        clause = V.backend_clause(viewer, can)
        if not clause:
            return _tell(window, NEEDS_PDFTOCAIRO)
        if clause == V.found_now(viewer, can):
            return _tell(window, NEEDS_PDFTOCAIRO_REOPEN % clause)
        return _tell(window, NEEDS_PDFTOCAIRO_BECAUSE % clause)
    count = viewer.n_pages()
    if pages is None and count > backend.print_threshold:
        return ask_pages(subject, window, invoking, viewer)
    if pages is None:
        pages = list(range(1, count + 1))
    boxes = viewer.layout.boxes
    settings = V.settings()
    _job = Job(name=name, path=viewer.path, password=viewer.password,
               backend=backend, pages=list(pages),
               marks=viewer.marks_for_copy(),
               author=(settings.get("annotation_author") or "").strip(),
               edit_mode=settings.get("annotation_edit", "keep"),
               browser=(invoking or subject).settings().get(
                   "print_using_browser"),
               window=window,
               pixels=_pixels([boxes[p - 1] for p in pages
                               if 0 < p <= len(boxes)]),
               viewer=viewer)
    _job.start()


def ask_pages(subject, window, invoking, viewer, initial="all"):
    """The range prompt, for a document longer than the threshold."""
    count = viewer.n_pages()
    mb = printout.estimate_mb(_pixels(viewer.layout.boxes),
                              viewer.backend.print_ext)

    def done(text):
        pages = printout.parse_pages(text, count)
        if pages is None:
            _tell(window, printout.RANGE_HINT % count)
            # Once this panel has closed, with what they typed.
            sublime.set_timeout(lambda: quietly(
                ask_pages, subject, window, invoking, viewer, text), 0)
            return
        try:
            start_print(subject, window, invoking, pages)
        except Exception as e:
            log_traceback("starting a print")
            _tell(window, COULD_NOT_START % declined.reason(e))

    sublime.show_input_panel(window, RANGE_CAPTION % (count, mb), initial,
                             done, None, None)


# ------------------------------------------------------------------ job

class _Refused(Exception):
    """The job ends with this status line. Before the browser opened its
    folder goes; after, the page ends failed and shows `words`."""

    def __init__(self, line, words=None):
        Exception.__init__(self, line)
        self.words = words or line


class Job:
    """One print, from the copy to the last page. One at a time.

    Everything that waits or deletes runs on the job's own thread; the UI
    thread only starts it, reads its count and cancels it -- except at
    Sublime's exit, where end_at_exit, on the UI thread, kills the job's
    tools without a wait and writes its final state (the job's thread may
    not live to). The final state -- done, cancelled or failed -- is claimed
    once under the runner's lock, and the first claim is what state.js says
    for good.
    """

    def __init__(self, name, path, password, backend, pages, marks, author,
                 edit_mode, browser, window, pixels, viewer=None):
        self.name = name
        # The tab's Viewer, and the version the job started from: _copy
        # compares the file with its claim (v5 0.2, A8).
        self.viewer = viewer
        self.version = viewer.version if viewer is not None else None
        self.path = path
        self.password = password
        self.backend = backend
        self.pages = pages
        self.total = len(pages)
        self.marks = marks
        self.author = author
        self.edit_mode = edit_mode
        self.browser = browser
        self.window = window
        self.pixels = pixels
        self.runner = R.KillableRunner()
        self.final = None
        self.done = []
        self.failed = {}
        self.folder = None
        self.opened = False
        self.wake = threading.Event()
        self.started = time.monotonic()
        self.thread = None
        self.threads = []           # the helpers and the chunk workers
        # The job's own record (printout.marker_text): when it was made,
        # which orders the finished jobs, and its WSL-side folder.
        self.created = _next_stamp()
        self.scratch = None
        self.chain = None           # the PDF the chain runs on (W-7)
        self.copy_fits = False      # WSL's /tmp has room for its copy
        self.lock = None            # the job lock, while it runs
        self.failure_words = ""     # a failed stop's words, as the page says
        self.state_lock = threading.Lock()  # over _state's whole body

    # -- the UI side -------------------------------------------------------

    def start(self):
        self.thread = threading.Thread(target=self._main, daemon=True,
                                       name="PdfPane print")
        self.thread.start()
        self._progress()

    def running(self):
        return self.final is None

    def count(self):
        return len(self.done) + len(self.failed)

    def cancel(self):
        """Stop the job. Sets the flag and claims the final state; the
        job's thread does the killing, the waiting and the deleting."""
        with self.runner.lock:
            self.runner.cancelled = True
            if self.final is None:
                self.final = "cancelled"
        self.wake.set()

    def end_at_exit(self):
        """Sublime's exit, with this job's thread still alive. The thread may
        not live to finish, so its last part is done here, on the UI thread.
        The job is cancelled as cancel() does it, if nothing was claimed yet.
        The tools on its runner are killed without a wait (kill_all(0)),
        because nothing ends them with the host; geometry's mutool runs without
        a runner and runs on, as any tool in flight does. If the browser has
        the page, it is told what was claimed (_write_final): cancelled, done
        (it then prints the finished pages) or failed. Otherwise the page
        would say "Preparing" until the next start's sweep. The folder is the
        next load's to sweep, as a dead instance's. It waits on the runner's
        lock (at most across one tool's start), then on the state lock and
        state.js's retries: about 1 s, about 2 s behind the thread's own."""
        self.cancel()
        self.runner.kill_all(0)
        if self.opened:
            self._write_final()

    def _progress(self):
        if self.final is not None:
            return
        _tell_quiet(self.window, PROGRESS % (self.count(), self.total))
        sublime.set_timeout(self._progress, 1000)

    # -- the job's thread --------------------------------------------------

    def _claim(self, state):
        with self.runner.lock:
            if self.final is None:
                self.final = state
            return self.final == state

    def _main(self):
        try:
            self._run()
        except _Done:
            pass
        except R.PrintCancelled:
            if self.opened:
                self._stop("cancelled")
            else:
                self._abandon()
        except _Refused as e:
            if self.opened:
                # The page is up: it says why, in its failed state.
                self._stop("failed", e.words, line=str(e))
            else:
                self._claim("failed")
                self._abandon()
                _post(self.window, str(e))
        except Exception as e:
            writing = isinstance(e, (R.PrintFailed, OSError))
            if writing:
                words, detail = self._failure_words(e)
                print("PdfPane: printing %s failed: %s" % (self.name, detail))
            else:
                words = UNEXPECTED
                print("PdfPane: could not prepare %s for printing:"
                      % self.name)
                traceback.print_exc()
            if not self.opened:
                self._claim("failed")
                self._abandon()
                _post(self.window, FAILED % words if writing
                      else COULD_NOT_PREPARE % declined.reason(e))
            else:
                self._stop("failed", words)

    def _failure_words(self, e):
        """(what the reader is told, the tool's own text for the console).

        Plain words: the disk is full when the OS said so (ENOSPC), when
        the tool did, or when -- whatever the tool said, a "Write Error" or
        a death by signal -- the free-space check now shows the disk full,
        on whichever side was being written. Otherwise PrintFailed's own
        words, or that the pages could not be written.
        """
        detail = getattr(e, "detail", None) or str(e) or type(e).__name__
        if (getattr(e, "errno", None) in _DISK_FULL_ERRNOS
                or getattr(e, "words", None) == DISK_FULL
                or R._NO_SPACE_RE.search(detail) or self._disk_full()):
            return DISK_FULL, detail
        if isinstance(e, R.PrintFailed):
            return e.words, detail
        return R.PRINT_WRITE, detail

    def _disk_full(self):
        """Does the free-space check show either side full now?"""
        try:
            if shutil.disk_usage(self.folder).free < SPARE_BYTES:
                return True
        except OSError:
            pass
        if self.scratch is not None:
            free = quietly(self.backend.scratch_free, R.KillableRunner(),
                           self.scratch)
            if free is not None and free < SPARE_BYTES:
                return True
        return False

    def _tool_refusal(self, e):
        """The _Refused for a marks write the tab's tool cannot make
        (R-TOOLSAVE), with what can on the console, or None: ViewOnly
        ("tool": Poppler draws only), ToolGone ("tool gone": found by
        check_tool at the job's start, or by a WSL write's run)."""
        cause = getattr(e, "save_cause", None)
        tab = types.SimpleNamespace(path=self.path, backend=self.backend,
                                    pending=self.marks)
        if cause == "tool":
            print(V.view_only_said(tab))
            return _Refused(MARKS_VIEW_ONLY % self.backend.name,
                            MARKS_VIEW_ONLY_WORDS % self.backend.name)
        if cause == "tool gone":
            print(V.tool_gone_said(tab, e.tool, len(self.marks)))
            return _Refused(MARKS_TOOL_GONE % e.tool.name,
                            MARKS_TOOL_GONE_WORDS % e.tool.name)
        return None

    def _check(self):
        if self.runner.cancelled:
            raise R.PrintCancelled("printing was cancelled")

    def _call(self, fn, *args, **kwargs):
        """fn(*args, **kwargs) on a helper thread, so that a cancel is heard
        while it runs: the helper's process is killed from here."""
        box = {}

        def helper():
            try:
                box["value"] = fn(*args, **kwargs)
            except BaseException as e:
                box["error"] = e
            finally:
                self.wake.set()

        thread = threading.Thread(target=helper, daemon=True)
        self.threads.append(thread)
        thread.start()
        while thread.is_alive():
            if self.runner.cancelled:
                self.runner.kill_all(KILL_WAIT)
                thread.join(KILL_WAIT)
                raise R.PrintCancelled("printing was cancelled")
            self.wake.wait(0.1)
            self.wake.clear()
        if "error" in box:
            raise box["error"]
        return box.get("value")

    def _run(self):
        global _running_folder
        # Every finished job's folder but the most recent done one: that
        # print's dialog may still be open (his decision, 2026-10-16).
        sweep_now(keep_latest=True)
        self.folder = tempfile.mkdtemp(prefix=printout.JOB_PREFIX,
                                       dir=print_folder())
        # The job's lock, then the marker: a folder is ours to a sweep only
        # once it has a marker, and by then a sweep in this Sublime or any
        # other sees its job lock held and leaves it alone.
        self.lock = printout.hold_lock(self._at(printout.JOB_LOCK))
        _running_folder = os.path.basename(self.folder)
        self._mark("running")
        size = os.path.getsize(self.path)
        estimate = printout.estimate_mb(self.pixels,
                                        self.backend.print_ext)
        need = size * 2 + estimate * 1024 * 1024 + SPARE_BYTES
        if shutil.disk_usage(self.folder).free < need:
            raise _Refused(NO_SPACE % (os.path.dirname(self.folder),
                                       pages(self.total), estimate))
        if self.marks:
            # The tab's mutool gone mid-session (R-TOOLSAVE (b)), found as a
            # save finds it, before the copy and the page sizes: the sizes'
            # run would fail first, as "could not prepare the pages" (the
            # re-review's R2-1).
            try:
                V.check_tool(self.backend)
            except R.RendererError as e:
                raise self._tool_refusal(e) or e
        self._copy()
        source = self._at(printout.SOURCE)
        # The page, and the browser, as soon as the copy is there: the
        # sizes are the copy's, and neither the marks nor the print rules
        # change one. The rest -- the marks, the print rules over the whole
        # document, the permission -- runs behind the page's progress line
        # (on MuPDF the rules took 14-28 s for 338 pages before the browser
        # opened, measured by the dev rig 2026-10-16). Whatever refuses from
        # here ends the page in its failed state, said on it and in the
        # status bar, and never prints.
        try:
            boxes = self._call(self.backend.geometry, source, self.password)
        except R.DamagedDocument as e:
            # A reading mutool had to repair, or a file without %%EOF, is a
            # recoverable verdict with the boxes it read (EOF 1.4): the tab
            # opened on them, so the print uses them too.
            if not (e.recoverable and e.boxes):
                raise
            boxes = e.boxes
        self._check()
        chosen = [p for p in self.pages if 0 < p <= len(boxes)]
        planned, chunks, workers = self._plan([(p, boxes[p - 1])
                                               for p in chosen])
        sheets = [(p, boxes[p - 1].w_pt, boxes[p - 1].h_pt) for p in chosen]
        stem = os.path.splitext(self.name)[0]
        with open(self._at(printout.PAGE), "w", encoding="utf-8") as f:
            f.write(printout.build(stem, sheets, self.backend.print_ext))
        self._state("running")
        self._open()
        # The chain -- the marks, the print rules, the drawing -- on WSL's
        # side when there is a scratch folder (W-7): its own copy, made by
        # `cp` there through the job's runner, never copied back. Without
        # one, today's chain on the job folder (declared).
        self._scratch(chunks, workers, os.path.getsize(source))
        self.chain = source
        if self.scratch is not None and self.copy_fits:
            self.chain = self._call(self.backend.print_copy, self.runner,
                                    source, self.scratch) or source
        self._check()
        # Where the chain's copy is written whole when mutool will not add
        # to it, as it had to repair it (C-L8): beside it, PdfPane's own
        # throwaway file like the copy -- never the tab's file. The marks
        # and the print rules each try the append first; the first that is
        # refused writes the copy whole there, and the chain goes on from
        # it (no repair now, so whatever comes after appends to it).
        whole = R.beside(self.chain, printout.REWRITTEN)
        if self.marks:
            try:
                done = self._call(V.write_pending, self.backend, self.chain,
                                  self.password, self.marks, self.author,
                                  self.edit_mode, self.runner, False,
                                  full=whole)[3]
            except R.PrintCancelled:
                raise
            except Exception as e:
                refused = self._tool_refusal(e)
                if refused is not None:
                    raise refused
                print("PdfPane: the unsaved marks could not be written "
                      "into the print copy:")
                traceback.print_exc()
                save = keys.name(keys.SAVE)
                raise _Refused(MARKS_FAILED.format(save=save),
                               MARKS_WORDS.format(save=save))
            self.chain = getattr(done, "saved_to", None) or self.chain
            # What no longer fits the file was not added to the copy, and
            # the console says which (review F8 4; master said it too). Not
            # "not in the print": an op a save that cannot tell sent may be
            # in the file, and so on the paper, by that save's own write
            # (the orphan-unsure review's F3).
            lines = V.orphan_lines(V.orphan_causes(done))
            if lines:
                print("PdfPane: %d of your unsaved change(s) were not added "
                      "to the print -- they no longer fit %s:"
                      % (len(lines), self.name))
                for line in lines:
                    print(line)
        self._check()
        prepared = self._call(self.backend.prepare_print, self.runner,
                              self.chain, self.password,
                              full=None if self.chain == whole else whole)
        if not prepared:
            raise _Refused(NOT_ALLOWED, NOT_ALLOWED_WORDS)
        self.chain = prepared
        self._check()
        self._chunks(planned, chunks, workers)
        os.unlink(source)
        if self.chain == self._at(printout.REWRITTEN):
            os.unlink(self.chain)       # the scratch folder's goes with it
        if not self._claim("done"):
            raise R.PrintCancelled("printing was cancelled")
        self._state("done")
        if printout.clear_scratch(self.scratch and self.scratch[1],
                                  os.path.basename(self.folder)):
            self.scratch = None
        # Done is final: the marker says so, and from here the folder is
        # a finished job's -- the next print's sweep keeps it only while it
        # is the newest done one.
        self._mark("done")
        self._release_folder()
        elapsed = time.monotonic() - self.started
        print(PREPARED % (pages(self.total), elapsed))
        _post(self.window, ONE_IN if self.total == 1
              else ALL_IN % self.total)

    def _at(self, name):
        return os.path.join(self.folder, name)

    def _mark(self, state):
        """The marker: this job's own record (printout.marker_text)."""
        with open(self._at(printout.MARKER), "w", encoding="utf-8") as f:
            f.write(printout.marker_text(
                self.created, state, self.scratch and self.scratch[1],
                instance_id(take=False)))   # the start's sweep took it; never
                                            # again after an unload or the exit

    def _plan(self, chosen):
        """(planned, chunks, workers) for [(page, box)]: each page's dpi and
        pixels, the chunks, and how many run at once."""
        workers = min(4, max(1, (os.cpu_count() or 2) // 2))
        planned = []
        for page, box in chosen:
            dpi, w, h = R.print_scale(box.w_pt, box.h_pt)
            planned.append((page, dpi, w * h))
        chunks = R.print_chunks(planned,
                                contiguous=self.backend.name == "poppler")
        return planned, chunks, workers

    def _scratch(self, chunks, workers, copy=0):
        """The intermediates' own folder on WSL's side, when there is one
        (renderer.print_scratch), with room for the chain's copy of the
        document (`copy` bytes, W-7) and the PNMs of every chunk that can be
        in flight at once -- they are deleted chunk by chunk. Recorded in
        the marker before anything is written there, so a sweep can find
        it. Without one they go to the job folder. With room for the pages
        and not the copy, the folder is kept for the pages and the copy is
        skipped (self.copy_fits False; review round 3, R3-6)."""
        self.copy_fits = False
        if self.backend.mode != "wsl" or not chunks:
            return
        scratch = self._call(self.backend.print_scratch, self.runner,
                             os.path.basename(self.folder))
        if scratch is not None:
            need = (min(workers, len(chunks)) * 3
                    * max(px for _d, _p, px in chunks) + SPARE_BYTES)
            if scratch[2] is not None and scratch[2] < need:
                printout.clear_scratch(scratch[1],
                                       os.path.basename(self.folder))
                scratch = None
            else:
                self.copy_fits = scratch[2] is None or scratch[2] >= need + copy
                if not self.copy_fits:
                    print(NO_COPY_ROOM % self.name)
        if scratch is None:
            if self.backend.name == "mupdf":
                print(NO_SCRATCH % self.folder)
            return
        self.scratch = scratch
        self._mark("running")
    def _copy(self):
        """A block copy the cancel can stop, compared before and after: with
        the tab's claim, like with like (the declined-reload rule, v5 0.2,
        A8), so nothing of another file than the one the tab shows is
        printed; and, for a job with no tab's version, with itself."""
        target = self._at(printout.SOURCE)
        for _attempt in range(3):
            before = _stamp(self.path)
            if self.version is not None:
                refused = V.job_refusal(self.viewer, self.version, "printed",
                                        "print", before)
                if refused:
                    raise _Refused(refused)
            with open(self.path, "rb") as src, open(target, "wb") as dst:
                while True:
                    self._check()
                    block = src.read(1024 * 1024)
                    if not block:
                        break
                    dst.write(block)
            after = _stamp(self.path)
            if self.version is not None:
                refused = V.job_refusal(self.viewer, self.version, "printed",
                                        "print", after)
                if refused:
                    raise _Refused(refused)
            if after == before:
                return
        raise _Refused(KEPT_CHANGING)

    def _open(self):
        """The browser, on the UI thread, before the first page exists."""
        # html_print's own URL for its page: pathlib's as_uri.
        url = pathlib.Path(self._at(printout.PAGE)).as_uri()
        answer = {}
        opened = threading.Event()

        def open_it():
            try:
                # A cancel or an unload that came after this was queued has
                # abandoned the folder, or is about to: open nothing. Both
                # run on the UI thread, as this does, so the flag is final.
                if self.runner.cancelled:
                    return
                answer["ok"] = webbrowser.get(
                    using=self.browser).open_new_tab(url)
                if answer["ok"]:
                    # Here, on the UI thread, where the exit runs (measured:
                    # RIG-EX1, 4215 and 4213): a page the
                    # browser has is one the exit must tell.
                    self.opened = True
            except Exception:
                print("PdfPane: the browser did not open %s:" % url)
                traceback.print_exc()
                answer["ok"] = False
            finally:
                opened.set()
                self.wake.set()

        sublime.set_timeout(open_it, 0)
        while True:
            # The flag first, then the open: a cancel that is set when the
            # open has not run means the open will see it and do nothing.
            cancelled = self.runner.cancelled
            if opened.is_set():
                break
            if cancelled:
                raise R.PrintCancelled("printing was cancelled")
            self.wake.wait(0.1)
            self.wake.clear()
        if answer.get("ok"):
            # A cancel after this has a browser showing the page: _stop
            # keeps it, and it says cancelled.
            self.opened = True
        self._check()
        if not answer.get("ok"):
            if "ok" in answer:
                print("PdfPane: no browser opened %s (print_using_browser "
                      "is %r)" % (url, self.browser))
            self.cancel()
            self._stop("cancelled", line=NO_BROWSER)
            raise _Done()

    def _chunks(self, planned, chunks, workers):
        largest = dict((page, px) for page, _d, px in planned)
        # Before a chunk, room for what it writes here: its PNMs too unless
        # they go to WSL's side, whose room _scratch made sure of.
        per_pixel = 1 if self.scratch is not None else 3
        waiting = list(enumerate(chunks))
        running = {}
        while waiting or running:
            self._check()
            while waiting and len(running) < workers:
                key, (dpi, pages, pixels) = waiting[0]
                big = max(largest[p] for p in pages)
                if not R.may_start([b for _t, b, _p in running.values()],
                                   big):
                    break
                need = pixels * per_pixel + SPARE_BYTES
                if shutil.disk_usage(self.folder).free < need:
                    raise R.PrintFailed(
                        DISK_FULL, "not enough space in %s for the next pages"
                        % os.path.dirname(self.folder))
                waiting.pop(0)
                box = {}
                thread = threading.Thread(
                    target=self._chunk, args=(key, dpi, pages, pixels, box),
                    daemon=True)
                running[key] = (thread, big, (pages, box))
                self.threads.append(thread)
                thread.start()
            self.wake.wait(0.25)
            self.wake.clear()
            for key in [k for k, (t, _b, _p) in running.items()
                        if not t.is_alive()]:
                _thread, _big, (pages, box) = running.pop(key)
                if "error" in box:
                    raise box["error"]
                for page in pages:
                    if page in box["reasons"]:
                        self.failed[page] = box["reasons"][page]
                        print("PdfPane: page %d could not be drawn for "
                              "printing: %s" % (page, box["reasons"][page]))
                    else:
                        self.done.append(page)
                self._state("running")

    def _chunk(self, key, dpi, pages, pixels, box):
        try:
            box["reasons"] = self.backend.print_chunk(
                self.runner, self.chain, self.folder, pages,
                dpi, self.password, timeout=R.chunk_timeout(pixels), key=key,
                scratch=self.scratch)
        except BaseException as e:
            box["error"] = e
        finally:
            self.wake.set()

    def _write_final(self):
        """state.js says the claimed final state, a failure with its words:
        _stop's write, and the exit's (the same claim again, never another)."""
        self._state(self.final,
                    self.failure_words if self.final == "failed" else "")

    def _state(self, st, reason=""):
        """state.js, through state.tmp, so the page never reads half of one.
        A running state is not written once the job is final. The whole body
        runs under the job's state lock, so the exit's write and the thread's
        never cross: a running state is never written after a final one, and
        no write meets the other's state.tmp."""
        with self.state_lock:
            if st == "running" and self.final is not None:
                return
            text = printout.state(sorted(self.done), dict(self.failed),
                                  self.total, st, reason)
            tmp = self._at(printout.STATE_TMP)
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(text)
            for attempt in range(20):
                try:
                    os.replace(tmp, self._at(printout.STATE))
                    return
                except PermissionError:
                    # Windows: the browser has state.js open this instant.
                    if attempt == 19:
                        raise
                    time.sleep(0.05)

    def _halt(self):
        """Every process killed and waited for, and every thread of the
        job's that could still write, joined. Then nothing is writing."""
        self.runner.cancel()
        self.runner.kill_all(KILL_WAIT)
        for thread in self.threads:
            if thread is not threading.current_thread():
                thread.join(KILL_WAIT)

    def _stop(self, state, reason="", line=None):
        """Cancelled or failed, after the browser opened: _halt, every file
        but the page and its state gone, and the state written, as whichever
        was claimed first (a cancel that came before a failure is what the
        page says). The exit (end_at_exit) may write that same claim again,
        never another."""
        self._halt()
        self._clear(keep=(printout.PAGE, printout.STATE))
        self.failure_words = reason     # before the claim the exit may read
        self._claim(state)
        try:
            self._write_final()
        except OSError:
            traceback.print_exc()
        if line is not None:
            _post(self.window, line)
        elif self.final == "failed":
            _post(self.window, FAILED % reason)

    def _abandon(self):
        """Before any browser opened: nothing for one to show, so the whole
        folder goes."""
        self._halt()
        self._clear(keep=())

    def _clear(self, keep):
        """Delete our files but `keep`; with nothing kept, the marker and
        the folder too. The job's WSL-side folder goes first. A file that
        will not go -- on Windows, one a tool cancel could not kill still
        holds -- keeps the marker as well (it names the WSL-side folder),
        so the folder stays ours and a later sweep takes what is left."""
        if self.folder is None:
            return
        self._let_go()                  # its lock file is ours to delete
        try:
            names = os.listdir(self.folder)
        except OSError:
            return
        if printout.clear_scratch(self.scratch and self.scratch[1],
                                  os.path.basename(self.folder)):
            self.scratch = None
        elif not keep:
            keep = (printout.MARKER,)
        if keep:
            keep = tuple(keep) + (printout.MARKER,)     # the sweep's, later
            if printout.STATE in keep:
                # A state write may be under way on another thread (the
                # exit's): its state.tmp stays, for the sweep.
                keep += (printout.STATE_TMP,)
        if printout.unlink_ours(self.folder, names, keep) \
                and printout.MARKER not in keep:
            try:
                os.rmdir(self.folder)
            except OSError:
                pass
        self._release_folder()

    def _release_folder(self):
        global _running_folder
        self._let_go()
        if _running_folder == os.path.basename(self.folder):
            _running_folder = None

    def _let_go(self):
        """The job's lock, let go: the job is finished, or about to clear
        its own folder (Windows deletes no file that is held open)."""
        lock, self.lock = self.lock, None
        if lock is not None:
            lock.close()


class _Done(Exception):
    """The job has already said and cleaned up everything."""


def _stamp(path):
    """The file as the claim has it, (mtime_ns, size): a float st_mtime
    against the claim's mtime_ns refused every print (v5 A8)."""
    st = os.stat(path)
    return st.st_mtime_ns, st.st_size


def _post(window, line):
    """A status line from the job's thread, said on the UI thread."""
    sublime.set_timeout(lambda: quietly(_tell, window, line), 0)


def _tell_quiet(window, line):
    """The progress line: the status bar only, never the console."""
    try:
        if window is not None:
            sublime.window_status_message(window, line)
        else:
            sublime.status_message(line)
    except Exception:
        pass


# ------------------------------------------------------------ the sweep

_running_folder = None
_last_stamp = [0]


def _next_stamp():
    """A job's `created`, which orders the finished ones: the wall clock's, and
    never back. It steps back (2.4 s seen under WSL), and a stamp that followed
    would keep the older folder and delete the newest."""
    _last_stamp[0] = max(time.time_ns(), _last_stamp[0] + 1)
    return _last_stamp[0]

# This Sublime instance's id and the open file that holds its lock, for the
# plugin host's whole life (printout, "whose folder it is").
_instance = [None, None]
_instance_guard = threading.Lock()


def instance_id(take=True):
    """This instance's id, its lock taken on first use -- the first print,
    never a load: a session that never prints leaves no file. With `take`
    false, the id if there is one, else None. None also if no lock can be
    had, and then other instances take its finished folders as a dead
    one's -- never a running one, which its job lock keeps."""
    with _instance_guard:
        if _instance[0] is None and take:
            try:
                _instance[:] = printout.hold_instance(print_folder())
            except OSError as e:
                print("PdfPane: printing has no instance lock (%s)" % e)
                return None
        return _instance[0]


def _let_go_of_instance():
    """The instance lock goes, and its file: by the file it holds, never a
    let-go and a second take (printout.let_go_own_lock)."""
    with _instance_guard:
        lock = _instance[1]
        _instance[:] = [None, None]
    if lock is not None:
        printout.let_go_own_lock(lock)


def sweep_now(keep_latest=True, take=True):
    """Delete the finished jobs' folders that are this instance's to
    delete: never a running one's or another live Sublime's; of its own,
    with `keep_latest`, the most recent done one stays; a dead instance's
    all go (printout.sweep_folder).

    `take` false (a load, an unload) judges without taking this instance's
    lock: owning none, it has no folders of its own, and whether another
    instance lives is read off that instance's own lock file, which needs
    no lock of ours."""
    for line in printout.sweep_folder(print_folder(), _running_folder,
                                      keep_latest, instance_id(take)):
        print(line)


def plugin_loaded():
    # A load is a new instance: whatever an earlier one left -- at a start,
    # and on a reload too -- is a dead instance's, and all of it goes. Its
    # own newest finished print is kept all the same (review round 5, R5-1:
    # a print that starts while this sweep still lists). Off the UI thread,
    # and without taking the instance lock: that is the first print's.
    threading.Thread(target=lambda: quietly(sweep_now, True, False),
                     daemon=True, name="PdfPane print sweep").start()


def at_exit():
    """Sublime's exit (pdfpane.at_exit). plugin_unloaded never runs then, and
    no thread of ours outlives the host. No sublime call. It waits only on
    brief locks (the runner's, at most across one tool's start, and the
    instance's) and on state.js: up to about 1 s of retries while the browser
    holds it, about 2 s if the job's own write is retrying first. A job whose
    thread is still alive is ended here (Job.end_at_exit), whatever it has
    claimed: a claim the thread has not yet written is still owed to the
    page. The job's end is guarded with BaseException included, so the
    instance lock goes whatever it did; the let-go is quietly()'s, and
    pdfpane.at_exit's guard takes anything else. The sweep is left to the
    next load, which takes every folder of a dead instance."""
    job = _job
    if job is not None and job.thread is not None and job.thread.is_alive():
        try:
            job.end_at_exit()
        except BaseException:
            log_traceback("end_at_exit")
    quietly(_let_go_of_instance)


def plugin_unloaded():
    job = _job
    if job is not None and job.running():
        job.cancel()
    # A reload or a disable (Sublime's exit runs at_exit instead; no unload
    # comes then): every finished folder but the newest done one. Here, on
    # this thread, so it is done before the next load's own sweep starts. The
    # job just cancelled is still running, so this leaves it to its thread.
    quietly(sweep_now, True, False)
    # And the instance lock: what is left of this instance's is a dead
    # one's from here, for the next load -- this one's or another Sublime's.
    quietly(_let_go_of_instance)

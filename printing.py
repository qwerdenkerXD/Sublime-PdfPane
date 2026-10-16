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

import copy
import json
import os
import pathlib
import shutil
import sys
import tempfile
import threading
import time
import traceback
import webbrowser

import sublime
import sublime_plugin

from . import findui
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

# Sublime's input panel, any package's: PdfPane's password and range
# prompts, the side bar's Rename..., prompt_goto_line (Goto Line... and
# ctrl+g are the Goto overlay instead, goto_anything:input).
INPUT_PANEL = "input:input"

NOT_IN_INPUT_PANEL = ("PdfPane: not while an input panel is open -- close "
                      "it and print again")
NOT_A_PDFPANE_VIEW = ("PdfPane: this tab is not a PdfPane view of %s -- "
                      "print from one (File ▸ Open PDF…)")
NO_DELEGATE = ("PdfPane: Sublime's own Print is not available here -- "
               "nothing was printed")
NOT_A_PDF_TAB = "PdfPane: Print is for a PDF tab -- this is not one"
COULD_NOT_START = ("PdfPane: could not start printing (%s) -- see the "
                   "console")

READER_STATE = {
    "loading": "PdfPane: still loading %s -- print again in a moment",
    "missing": "PdfPane: %s is not there right now -- print it when it is "
               "back",
    "no renderer": "PdfPane: no renderer yet -- see \"PdfPane: "
                   "Self-check\"",
}
ALREADY = ("PdfPane: already preparing %s for printing (%d of %d) -- "
           "\"PdfPane: Cancel printing\" stops it")
NEEDS_PDFTOCAIRO = ("PdfPane: printing with Poppler needs pdftocairo (part "
                    "of Poppler) -- install it, or mutool")
RANGE_CAPTION = "Print pages (Enter for all %d -- up to %d MB on disk):"
NO_SPACE = "PdfPane: not enough space in %s to prepare %s (about %d MB)"
KEPT_CHANGING = ("PdfPane: the PDF kept changing while it was copied -- "
                 "print again when the build is done")
MARKS_FAILED = ("PdfPane: could not add your unsaved marks to the print -- "
                "save (ctrl+s) and print again")
NOT_ALLOWED = ("PdfPane: this PDF does not allow printing -- \"PdfPane: "
               "Open in external viewer\" may")
NO_BROWSER = "PdfPane: no browser opened the pages -- see the console"
PROGRESS = "PdfPane: preparing pages for printing -- %d of %d"
PREPARED = "PdfPane: prepared %s for printing in %.1f s"
ALL_IN = "PdfPane: all %d pages are in your browser"
ONE_IN = "PdfPane: the page is in your browser"
CANCELLED = "PdfPane: printing cancelled"
NOTHING_TO_CANCEL = "PdfPane: nothing is being prepared for printing"
FAILED = "PdfPane: printing failed -- %s"
COULD_NOT_PREPARE = "PdfPane: could not prepare the pages for printing (%s)"

# Free space a job keeps in hand beyond what it writes, and per chunk.
SPARE_BYTES = 64 * 1024 * 1024
# The sweep after a job: an hour, and a minute for the clock.
SWEEP_AFTER = 3660.0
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
    For the self-check, which names it and its module."""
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
        if pdf_tab(view):
            return view
        return next((v for v in view.buffer().views() if pdf_tab(v)), None)
    if findui.is_find_family_widget(view):
        window = window_of(view)
        sheet = window.active_sheet() if window is not None else None
        tab = sheet.view() if sheet is not None else None
        return tab if pdf_tab(tab) else None
    return None


def decide(view):
    """(kind, payload) for a Print on `view`."""
    if view.element() == INPUT_PANEL:
        return REFUSE, NOT_IN_INPUT_PANEL
    subject = print_subject(view)
    if subject is not None:
        return PRINT, subject
    if is_tab(view):
        # A .pdf tab that is not a PdfPane view: the binary tab while
        # PdfPane opens it, one it gave up on, auto-open off, a clone
        # whose original closed. Exporting it would print its hex.
        name = view.file_name() or ""
        if name.lower().endswith(".pdf"):
            return SAY, NOT_A_PDFPANE_VIEW % os.path.basename(name)
    return DELEGATE, None


def _tell(window, line):
    if window is not None:
        window.status_message(line)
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
        say(view, COULD_NOT_START % e)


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
_timers = []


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
    backend = viewer.backend
    if not backend.can_print():
        return _tell(window, NEEDS_PDFTOCAIRO)
    count = viewer.n_pages()
    if pages is None and count > backend.print_threshold:
        return ask_pages(subject, window, invoking, viewer)
    if pages is None:
        pages = list(range(1, count + 1))
    boxes = viewer.layout.boxes
    settings = V.settings()
    _job = Job(name=name, path=viewer.path, password=viewer.password,
               backend=backend, pages=list(pages),
               marks=copy.deepcopy(viewer.pending),
               author=(settings.get("annotation_author") or "").strip(),
               edit_mode=settings.get("annotation_edit", "keep"),
               browser=(invoking or subject).settings().get(
                   "print_using_browser"),
               window=window,
               pixels=_pixels([boxes[p - 1] for p in pages
                               if 0 < p <= len(boxes)]))
    _job.start()


def ask_pages(subject, window, invoking, viewer, initial="all"):
    """The range prompt, for a document longer than the threshold."""
    count = viewer.n_pages()
    mb = printout.estimate_mb(_pixels(viewer.layout.boxes),
                              viewer.backend.print_ext)

    def done(text):
        pages = printout.parse_pages(text, count)
        if pages is None:
            _tell(window, printout.RANGE_HINT)
            # Once this panel has closed, with what they typed.
            sublime.set_timeout(lambda: quietly(
                ask_pages, subject, window, invoking, viewer, text), 0)
            return
        try:
            start_print(subject, window, invoking, pages)
        except Exception as e:
            log_traceback("starting a print")
            _tell(window, COULD_NOT_START % e)

    window.show_input_panel(RANGE_CAPTION % (count, mb), initial, done,
                            None, None)


# ------------------------------------------------------------------ job

class _Refused(Exception):
    """The job ends with this line before any browser opened."""


class Job:
    """One print, from the copy to the last page. One at a time.

    Everything that waits or deletes runs on the job's own thread; the UI
    thread only starts it, reads its count and cancels it. The final state
    -- done, cancelled or failed -- is claimed once under the runner's lock,
    and the first claim is what state.js says for good.
    """

    def __init__(self, name, path, password, backend, pages, marks, author,
                 edit_mode, browser, window, pixels):
        self.name = name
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
        self.started = time.time()
        self.thread = None
        self.threads = []           # the helpers and the chunk workers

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
            self._claim("failed")
            self._abandon()
            _post(self.window, str(e))
        except Exception as e:
            if not self.opened:
                print("PdfPane: could not prepare %s for printing:"
                      % self.name)
                traceback.print_exc()
                self._claim("failed")
                self._abandon()
                _post(self.window, COULD_NOT_PREPARE % e)
            else:
                if not isinstance(e, (R.PrintFailed, OSError)):
                    traceback.print_exc()
                self._stop("failed", str(e))

    def _check(self):
        if self.runner.cancelled:
            raise R.PrintCancelled("printing was cancelled")

    def _call(self, fn, *args):
        """fn(*args) on a helper thread, so that a cancel is heard while it
        runs: the helper's process is killed from here."""
        box = {}

        def helper():
            try:
                box["value"] = fn(*args)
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
        sweep_now()
        self.folder = tempfile.mkdtemp(prefix=printout.JOB_PREFIX,
                                       dir=print_folder())
        _running_folder = os.path.basename(self.folder)
        # The marker FIRST: from here on the folder is recognisably ours.
        with open(self._at(printout.MARKER), "w", encoding="utf-8") as f:
            json.dump({"pdfpane": "print", "created": time.time()}, f)
        size = os.path.getsize(self.path)
        estimate = printout.estimate_mb(self.pixels,
                                        self.backend.print_ext)
        need = size * 2 + estimate * 1024 * 1024 + SPARE_BYTES
        if shutil.disk_usage(self.folder).free < need:
            raise _Refused(NO_SPACE % (os.path.dirname(self.folder),
                                       pages(self.total), estimate))
        self._copy()
        source = self._at(printout.SOURCE)
        if self.marks:
            try:
                self._call(V.write_pending, self.backend, source,
                           self.password, self.marks, self.author,
                           self.edit_mode)
            except R.PrintCancelled:
                raise
            except Exception:
                print("PdfPane: the unsaved marks could not be written "
                      "into the print copy:")
                traceback.print_exc()
                raise _Refused(MARKS_FAILED)
        self._check()
        if not self._call(self.backend.prepare_print, self.runner, source,
                          self.password):
            raise _Refused(NOT_ALLOWED)
        boxes = self._call(self.backend.geometry, source, self.password)
        self._check()
        chosen = [p for p in self.pages if 0 < p <= len(boxes)]
        sheets = [(p, boxes[p - 1].w_pt, boxes[p - 1].h_pt) for p in chosen]
        stem = os.path.splitext(self.name)[0]
        with open(self._at(printout.PAGE), "w", encoding="utf-8") as f:
            f.write(printout.build(stem, sheets, self.backend.print_ext))
        self._state("running")
        self._open()
        self._chunks([(p, boxes[p - 1]) for p in chosen])
        os.unlink(source)
        if not self._claim("done"):
            raise R.PrintCancelled("printing was cancelled")
        self._state("done")
        # Done is final: from here the folder is an old job's like any
        # other, for the sweep an hour on and for the next print's.
        self._release_folder()
        _arm_sweep()
        elapsed = time.time() - self.started
        print(PREPARED % (pages(self.total), elapsed))
        _post(self.window, ONE_IN if self.total == 1
              else ALL_IN % self.total)

    def _at(self, name):
        return os.path.join(self.folder, name)

    def _copy(self):
        """A block copy the cancel can stop, compared before and after."""
        target = self._at(printout.SOURCE)
        for _attempt in range(3):
            before = _stamp(self.path)
            with open(self.path, "rb") as src, open(target, "wb") as dst:
                while True:
                    self._check()
                    block = src.read(1024 * 1024)
                    if not block:
                        break
                    dst.write(block)
            if _stamp(self.path) == before:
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

    def _chunks(self, chosen):
        workers = min(4, max(1, (os.cpu_count() or 2) // 2))
        planned = []
        for page, box in chosen:
            dpi, w, h = R.print_scale(box.w_pt, box.h_pt)
            planned.append((page, dpi, w * h))
        largest = dict((page, px) for page, _d, px in planned)
        chunks = R.print_chunks(planned,
                                contiguous=self.backend.name == "poppler")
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
                need = pixels * 3 + SPARE_BYTES
                if shutil.disk_usage(self.folder).free < need:
                    raise R.PrintFailed(
                        "not enough space in %s for the next pages"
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
                self.runner, self._at(printout.SOURCE), self.folder, pages,
                dpi, self.password, timeout=R.chunk_timeout(pixels), key=key)
        except BaseException as e:
            box["error"] = e
        finally:
            self.wake.set()

    def _state(self, st, reason=""):
        """state.js, through state.tmp, so the page never reads half of
        one. A running state is not written once the job is final."""
        if st == "running" and self.final is not None:
            return
        text = printout.state(sorted(self.done), self.failed, self.total, st,
                              reason)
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
        but the page and its state gone, and the state written. Written
        once, here, as whichever was claimed first -- a cancel that came
        before a failure is what the page says."""
        self._halt()
        self._clear(keep=(printout.PAGE, printout.STATE))
        self._claim(state)
        try:
            self._state(self.final,
                        reason if self.final == "failed" else "")
        except OSError:
            traceback.print_exc()
        if line is not None:
            _post(self.window, line)
        elif self.final == "failed":
            _post(self.window, FAILED % reason)
        _arm_sweep()

    def _abandon(self):
        """Before any browser opened: nothing for one to show, so the whole
        folder goes."""
        self._halt()
        self._clear(keep=())

    def _clear(self, keep):
        """Delete our files but `keep`; with nothing kept, the marker and
        the folder too. A file that will not go -- on Windows, one a tool
        cancel could not kill still holds -- keeps the marker as well, so
        the folder stays ours and a later sweep takes it."""
        if self.folder is None:
            return
        try:
            names = os.listdir(self.folder)
        except OSError:
            return
        stuck = False
        for name in sorted(names, key=lambda n: n == printout.MARKER):
            if name in keep or not printout.is_ours(name):
                continue
            if name == printout.MARKER and (keep or stuck):
                continue                # the sweep's, later
            try:
                os.unlink(os.path.join(self.folder, name))
            except OSError:
                stuck = True
        if not keep and not stuck:
            try:
                os.rmdir(self.folder)
            except OSError:
                pass
        self._release_folder()

    def _release_folder(self):
        global _running_folder
        if _running_folder == os.path.basename(self.folder):
            _running_folder = None


class _Done(Exception):
    """The job has already said and cleaned up everything."""


def _stamp(path):
    st = os.stat(path)
    return st.st_size, st.st_mtime


def _post(window, line):
    """A status line from the job's thread, said on the UI thread."""
    sublime.set_timeout(lambda: quietly(_tell, window, line), 0)


def _tell_quiet(window, line):
    """The progress line: the status bar only, never the console."""
    try:
        if window is not None:
            window.status_message(line)
        else:
            sublime.status_message(line)
    except Exception:
        pass


# ------------------------------------------------------------ the sweep

_running_folder = None


def sweep_now():
    """Delete old job folders, never the running one. Off the UI thread."""
    for line in printout.sweep_folder(print_folder(), time.time(),
                                      _running_folder):
        print(line)


def _arm_sweep():
    timer = threading.Timer(SWEEP_AFTER, lambda: quietly(sweep_now))
    timer.daemon = True
    _timers.append(timer)
    timer.start()


def plugin_loaded():
    threading.Thread(target=lambda: quietly(sweep_now), daemon=True,
                     name="PdfPane print sweep").start()


def plugin_unloaded():
    job = _job
    if job is not None and job.running():
        job.cancel()
    while _timers:
        _timers.pop().cancel()

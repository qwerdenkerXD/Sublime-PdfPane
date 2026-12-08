"""The fake Sublime, the delegate stubs and the fakes print's probes drive.

Not a probe. print_probe.py runs every print check on these;
print_instances_probe.py runs them in two real processes at once, as two
Sublime instances sharing one temp folder. What is modelled on 4213, and
what is unreal, is in print_probe.py's docstring.
"""
import copy
import contextlib
import errno
import importlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import webbrowser

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import sublime
import sublime_plugin

REPO = os.path.realpath(os.path.join(HERE, "PdfPane"))
FIX = os.path.join(REPO, "tests", "fixtures")
FAILURES = []


def check(label, ok, detail=""):
    print("%-66s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAILURES.append(label)


# ------------------------------------------------- the delegate stubs

CALLS = []          # (class, view, args) for every html_print that ran
DELEGATE_RESULT = object()


def html_print_class(module, raises=None, name_raises=False):
    """A class Sublime would call html_print, in `module`, recording."""
    def run(self, edit, **args):
        CALLS.append((type(self), self.view, dict(args)))
        if raises is not None:
            raise raises
        return DELEGATE_RESULT

    body = {"run": run, "__module__": module}
    if name_raises:
        def name(self):
            raise RuntimeError("this name() raises")
        body["name"] = name
    return type("HtmlPrintCommand", (sublime_plugin.TextCommand,), body)


DefaultHtmlPrint = html_print_class("Default.html_print")
default_module = types.ModuleType("Default.html_print")
default_module.HtmlPrintCommand = DefaultHtmlPrint
sys.modules["Default.html_print"] = default_module
sublime_plugin.text_command_classes[:] = [DefaultHtmlPrint]

import PdfPane.core.printing as PR
import PdfPane.core.viewer as V
import PdfPane.core.renderer as R
import PdfPane.core.findui as findui
import PdfPane.core.printout as printout

# Registered as Sublime registers a module's commands, after Default's.
sublime_plugin.text_command_classes.append(PR.HtmlPrintCommand)
sublime_plugin.text_command_classes.append(PR.PdfPanePrintCommand)
REGISTERED = list(sublime_plugin.text_command_classes)

TMP = tempfile.mkdtemp(prefix="pdfpane print probe ")
FOLDER = os.path.join(TMP, "temp folder")
os.makedirs(FOLDER)
PR.print_folder = lambda: FOLDER          # never ~/Downloads from a probe

STATUS = []
sublime.status_message = lambda m: STATUS.append(m)
EDIT = object()


# ------------------------------------------------------------ the fakes

class Settings(dict):
    def get(self, k, d=None): return dict.get(self, k, d)
    def set(self, k, v): self[k] = v


class Sheet:
    def __init__(self, view): self._view = view
    def view(self): return self._view


class TextSheet0:
    """What 4213's view.sheet() answers for a widget: truthy, id 0."""
    def id(self): return 0
    def view(self): return None


class Buffer:
    _next = 1

    def __init__(self):
        self._views = []
        self.id_ = Buffer._next
        Buffer._next += 1

    def id(self): return self.id_
    def views(self, include_transient=False): return list(self._views)


class Window:
    _next = 1

    def __init__(self):
        self.id_ = Window._next
        Window._next += 1
        self.status = []
        self.active = None
        self.panels = []
        self._views = []

    def id(self): return self.id_
    def status_message(self, m): self.status.append(m)

    def views(self, include_transient=False):
        # 4213's shape: the window's open views, no widget (B7's
        # print_subject finds a clone's tab through them, V.tab_of).
        return [v for v in self._views if v.valid and v._sheet_id]

    def active_sheet(self):
        return Sheet(self.active) if self.active is not None else None

    def active_view(self): return self.active

    def show_input_panel(self, caption, initial, on_done, on_change,
                         on_cancel):
        self.panels.append((caption, initial, on_done))
        return View(self, widget=True, element="input:input")


class View:
    _next = 100

    def __init__(self, window, widget=False, element=None, file_name=None,
                 settings=None, buffer=None):
        self.id_ = View._next
        View._next += 1
        self._sheet_id = 0 if widget else self.id_
        self._element = element
        self._file = file_name
        self._window = window
        self._settings = Settings(settings or {})
        self._buffer = buffer if buffer is not None else Buffer()
        self._buffer._views.append(self)
        if hasattr(window, "_views"):
            window._views.append(self)
        self.valid = True

    def id(self): return self.id_
    def sheet_id(self): return self._sheet_id
    def sheet(self): return Sheet(self) if self._sheet_id else TextSheet0()
    def element(self): return self._element
    def file_name(self): return self._file
    def window(self): return self._window
    def settings(self): return self._settings
    def buffer(self): return self._buffer
    def buffer_id(self): return self._buffer.id_
    def is_valid(self): return self.valid

    def clone(self, window=None):
        return View(window or self._window, file_name=self._file,
                    buffer=self._buffer)

    def __repr__(self):
        return "View(%d, %s)" % (self.id_, self._element or self._file)


class FakeViewer:
    def __init__(self, view, path, backend, pages=4, boxes=None):
        self.view = view
        self.path = path
        self.backend = backend
        self.password = None
        self.layout = types.SimpleNamespace(
            boxes=boxes or [R.PageBox(595.276, 841.89)] * pages)
        self.pending = []
        self.invert = False
        self.tint = None
        # The declined-reload rule's half of a Viewer: never declined here,
        # nothing claimed, so nothing compared (print's own rows are in
        # tools/harness/disk_probe.py, D16).
        self.version = (0, None)
        self.claim_by_save = False

    def disk_allows(self, verb, again=True, rerun=None): return True
    # Viewer.marks_for_copy: the print's marks, deep copies of the list.
    def marks_for_copy(self): return copy.deepcopy(self.pending)
    def read_refused(self): return False
    def n_pages(self): return len(self.layout.boxes)


class FakeBackend:
    """Stands in for a renderer: writes stand-in page files, and can be
    told to block, fail or refuse. Anything else it is asked raises."""

    name = "mupdf"
    mode = "native"
    print_ext = "jpg"
    print_threshold = R.MuPdfBackend.print_threshold

    def __init__(self, boxes=None, allow=True, cairo=True, reasons=None,
                 hook=None):
        self.boxes = boxes
        self.allow = allow
        self.cairo = cairo
        self.reasons = reasons or {}
        self.hook = hook
        self.calls = []
        self.lock = threading.Lock()

    def can_print(self): return self.cairo

    def prepare_print(self, runner, pdf, password=None, timeout=120,
                      full=None):
        self.calls.append("prepare_print")
        return pdf if self.allow else None

    def geometry(self, pdf, password=None):
        self.calls.append("geometry")
        return self.boxes

    def print_chunk(self, runner, pdf, out_dir, pages, dpi, password=None,
                    timeout=120, key=0, scratch=None):
        with self.lock:
            self.calls.append(("print_chunk", list(pages)))
        if self.hook is not None:
            self.hook(runner, list(pages))
        for n in pages:
            if n in self.reasons:
                continue
            with open(os.path.join(out_dir, "page-%04d.jpg" % n), "wb") as f:
                f.write(b"\xff\xd8 stand-in \xff\xd9")
        return dict((n, self.reasons[n]) for n in pages if n in self.reasons)

    def __getattr__(self, name):
        # render, render_tinted, text, stext, ...: printing must never ask.
        def refused(*a, **k):
            self.calls.append(name)
            raise R.RendererError("print asked the backend for %s" % name)
        return refused


class Browser:
    """webbrowser's controller, recording; what open_new_tab answers."""

    def __init__(self):
        self.answer = True
        self.raises = None
        self.opened = []
        self.using = []

    def get(self, using=None):
        self.using.append(using)
        return self

    def open_new_tab(self, url):
        # What the job's folder holds at this instant -- recorded even when
        # it is gone, which is the case F3 is about.
        try:
            listing = sorted(os.listdir(PR._job.folder))
        except OSError:
            listing = None
        self.opened.append((url, listing))
        if self.raises is not None:
            raise self.raises
        return self.answer


BROWSER = Browser()
PR.webbrowser = types.SimpleNamespace(get=BROWSER.get, Error=webbrowser.Error)


def pdf_file(name="thesis.pdf", data=b"%PDF-1.7 stand-in\n%%EOF\n"):
    path = os.path.join(TMP, name)
    with open(path, "wb") as f:
        f.write(data)
    return path


def pdf_tab(window, backend=None, pages=4, boxes=None, name="thesis.pdf"):
    path = pdf_file(name)
    view = View(window, file_name=path, settings={"pdf_pane_path": path,
                                                  "pdf_pane": True})
    window.active = view
    viewer = FakeViewer(view, path, backend or FakeBackend(), pages, boxes)
    if viewer.backend.boxes is None:
        viewer.backend.boxes = viewer.layout.boxes
    V.VIEWERS[view.id()] = viewer
    return view, viewer


def reset():
    """Between checks: no job, no timers, no records."""
    job = PR._job
    if job is not None and job.running():
        job.cancel()
        wait_job(job)
    PR._job = None
    del CALLS[:]
    del STATUS[:]
    del BROWSER.opened[:]
    del BROWSER.using[:]
    BROWSER.answer, BROWSER.raises = True, None
    for w in sublime._windows:
        del w.status[:]
        del w.panels[:]
    del sublime._pending[:]
    del sublime._delayed[:]
    V.VIEWERS.clear()
    sublime_plugin.text_command_classes[:] = REGISTERED


def wait_job(job, seconds=20):
    """Drain the UI queue until the job's thread is gone."""
    end = time.time() + seconds
    while time.time() < end:
        sublime.drain()
        if job.thread is not None and not job.thread.is_alive():
            sublime.drain()
            return True
        time.sleep(0.01)
    return False


def wait_for(predicate, seconds=10):
    end = time.time() + seconds
    while time.time() < end:
        sublime.drain()
        if predicate():
            return True
        time.sleep(0.01)
    return False


@contextlib.contextmanager
def quiet():
    """The console, both streams, kept for reading instead of printed."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        yield out


def html_print(view, **args):
    return PR.HtmlPrintCommand(view).run(EDIT, **args)


def job_state(job):
    path = os.path.join(job.folder, printout.STATE)
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return {"state": None, "done": [], "failed": None, "reason": None}
    return json.loads(text[len("pdfpanePrint("):text.rindex(")")])


def delegated_alone(view, args):
    return CALLS == [(DefaultHtmlPrint, view, args)]



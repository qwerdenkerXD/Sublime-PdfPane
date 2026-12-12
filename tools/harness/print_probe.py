"""Probe: Print -- PdfPane's html_print, the html_print it hands on to, and
the print job (docs/PLAN.md, print; checks T7b and T8-T20 of its spec).

The fake Sublime here is modelled on 4213 as the dev rig measured it
(2026-10-15):

  * a widget or a panel has sheet_id() == 0 and a TRUTHY sheet() -- 4213
    returns TextSheet(0) -- so a tab test on sheet() fails here as there;
  * an output panel's is_widget is None, and only element() names it;
  * sublime_plugin.text_command_classes holds a recording stub registered
    as Default's html_print, before PdfPane's, as Default loads first.

Unreal, and said: the browser is a recorder (webbrowser.get is replaced),
the job's folder is a temp dir rather than the temp folder or ~/Downloads,
and the backend is a fake that writes stand-in page files -- except for
T7b, which runs the real mutool through the real job. Every check that
says it was revert-tested names the revert in its spec line.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 print_probe.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import print_fixture
from print_fixture import *                     # noqa: F401,F403

window = Window()
sublime._windows[:] = [window]
check("PdfPane's html_print is defined when Default's is registered",
      "HtmlPrintCommand" in vars(PR))


# ------------------------------------------------------------------- T8

def plain_views(w):
    return [("an ordinary tab", View(w, file_name="/tmp/LICENSE")),
            ("the note panel", View(w, widget=True, element="output:output")),
            ("the console input", View(w, widget=True,
                                       element="console:input")),
            ("a build log", View(w, widget=True, element="exec:output")),
            ("the Goto overlay", View(w, widget=True,
                                      element="goto_anything:input")),
            ("a .tex tab", View(w, file_name="/tmp/thesis.tex"))]


reset()
pdf_tab(window)                 # a PDF tab behind them all, active
for label, view in plain_views(window):
    del CALLS[:]
    returned = html_print(view, extra="kept")
    check("T8 %s reaches the delegate with itself and its arguments"
          % label, delegated_alone(view, {"extra": "kept"})
          and returned is DELEGATE_RESULT, repr(CALLS))
check("T8 and no print job started for any of them", PR._job is None)


# ------------------------------------------------------------------- T9

def outcome(view, args):
    del CALLS[:]
    try:
        returned = html_print(view, **args)
    except Exception as e:
        return "raised %r" % e
    return (returned is DELEGATE_RESULT, list(CALLS))


reset()
tab = View(window, file_name="/tmp/LICENSE")
console = View(window, widget=True, element="console:input")
pdf_tab(window)
alone = {"tab": (True, [(DefaultHtmlPrint, tab, {"a": 1})]),
         "console": (True, [(DefaultHtmlPrint, console, {})])}
stub_functions = sorted(n for n, f in vars(sublime).items()
                        if isinstance(f, types.FunctionType)
                        and not n.startswith("_"))
swept = []
broken = []
for name in stub_functions:
    real = getattr(sublime, name)

    def boom(*a, **k):
        raise RuntimeError("planted fault")

    setattr(sublime, name, boom)
    try:
        with quiet():
            got = {"tab": outcome(tab, {"a": 1}),
                   "console": outcome(console, {})}
    finally:
        setattr(sublime, name, real)
    swept.append(name)
    if got != alone:
        broken.append((name, got))
check("T9 every sublime stub function raising: the delegate-alone outcome",
      not broken and len(swept) > 10, "%d swept; %r" % (len(swept), broken))

callees = [(PR, "decide"), (PR, "print_subject"),
           (findui, "is_find_family_widget"), (PR, "command_name"),
           (PR, "log_traceback"), (PR, "say"), (PR, "answered")]
broken = []
for module, name in callees:
    real = getattr(module, name)

    def boom(*a, **k):
        raise RuntimeError("planted fault")

    setattr(module, name, boom)
    try:
        with quiet():
            got = {"tab": outcome(tab, {"a": 1}),
                   "console": outcome(console, {})}
    finally:
        setattr(module, name, real)
    if got != alone:
        broken.append((name, got))
check("T9 every callee before the hand-over raising: the same outcome",
      not broken, repr(broken))

# decide and its logger raising together: quietly's own logging is guarded.
real_decide, real_log = PR.decide, PR.log_traceback
PR.decide = PR.log_traceback = lambda *a: (_ for _ in ()).throw(
    RuntimeError("planted"))
with quiet():
    got = {"tab": outcome(tab, {"a": 1}), "console": outcome(console, {})}
PR.decide, PR.log_traceback = real_decide, real_log
check("T9 decide and quietly's logger raising together: the same outcome",
      got == alone, repr(got))


class Exploding(list):
    def __iter__(self):
        raise RuntimeError("the registry raises")


# find_delegate's walk raising: Default's class, by module.
sublime_plugin.text_command_classes = Exploding(REGISTERED)
with quiet():
    got = {"tab": outcome(tab, {"a": 1}), "console": outcome(console, {})}
sublime_plugin.text_command_classes = list(REGISTERED)
check("T9 find_delegate's walk raising: Default's class by module", got ==
      alone, repr(got))

# find_delegate raising as a whole cannot find a delegate: it says so and
# nothing escapes.
real = PR.find_delegate
PR.find_delegate = lambda: (_ for _ in ()).throw(RuntimeError("planted"))
del window.status[:]
with quiet():
    got = outcome(tab, {"a": 1})
PR.find_delegate = real
check("T9 find_delegate itself raising: no exception, the plain message",
      got == (False, []) and PR.NO_DELEGATE in window.status, repr(got))


# ------------------------------------------------------------------ T10

reset()
tab = View(window, file_name="/tmp/LICENSE")
real_decide = PR.decide
for answer in ((None, None), (False, None), ("something new", None)):
    PR.decide = lambda view, answer=answer: answer
    del CALLS[:]
    html_print(tab)
    check("T10 decide answering %r still prints the tab" % (answer,),
          delegated_alone(tab, {}), repr(CALLS))
PR.decide = real_decide


# ------------------------------------------------------------------ T11

reset()
view, viewer = pdf_tab(window)
real_start = PR.start_print
PR.start_print = lambda *a: (_ for _ in ()).throw(RuntimeError("boom"))
del window.status[:]
console_out = io.StringIO()
try:
    with contextlib.redirect_stdout(console_out), \
            contextlib.redirect_stderr(console_out):
        html_print(view)
    escaped = None
except Exception as e:
    escaped = e
PR.start_print = real_start
check("T11 a raising start_print: nothing leaves run()", escaped is None,
      repr(escaped))
check("T11 and says could not start printing",
      PR.COULD_NOT_START % " (boom)" in window.status, repr(window.status))
check("T11 with the traceback in the console",
      "Traceback" in console_out.getvalue())
tab = View(window, file_name="/tmp/LICENSE")
del CALLS[:]
html_print(tab)
check("T11 and the next ordinary tab still prints", delegated_alone(tab, {}))


# ------------------------------------------------------------------ T12

reset()
error = webbrowser.Error("could not locate runnable browser")
Raising = html_print_class("Default.html_print", raises=error)
sublime_plugin.text_command_classes[:] = [Raising, PR.HtmlPrintCommand]
tab = View(window, file_name="/tmp/LICENSE")
try:
    html_print(tab)
    raised = None
except Exception as e:
    raised = e
check("T12 the delegate's own error propagates unchanged", raised is error,
      repr(raised))


# ------------------------------------------------------------------ T13

reset()
Third = html_print_class("ThirdParty.printing")
Nameless = html_print_class("Broken.plugin", name_raises=True)
Tools = html_print_class("PdfPaneTools.print")
sublime_plugin.text_command_classes[:] = [DefaultHtmlPrint, Third,
                                          PR.HtmlPrintCommand]
check("T13 a third html_print registered before PdfPane's is the delegate",
      PR.find_delegate() is Third)
sublime_plugin.text_command_classes[:] = [DefaultHtmlPrint, Third, Nameless,
                                          PR.HtmlPrintCommand]
check("T13 a class whose name() raises is skipped", PR.find_delegate()
      is Third)
sublime_plugin.text_command_classes[:] = [DefaultHtmlPrint, Tools,
                                          PR.HtmlPrintCommand]
check("T13 a package named PdfPaneTools is not ours",
      not PR.ours(Tools) and PR.find_delegate() is Tools)
check("T13 and PdfPane's own module is", PR.ours(PR.HtmlPrintCommand))
Later = html_print_class("Later.package")
sublime_plugin.text_command_classes[:] = [DefaultHtmlPrint,
                                          PR.HtmlPrintCommand, Later]
check("T13 one registered AFTER PdfPane's is not what it hands on to",
      PR.find_delegate() is DefaultHtmlPrint)
sublime_plugin.text_command_classes[:] = [PR.HtmlPrintCommand]
check("T13 Default missing from the registry: Default's class by module",
      PR.find_delegate() is DefaultHtmlPrint)
del sys.modules["Default.html_print"]
tab = View(window, file_name="/tmp/LICENSE")
del window.status[:]
try:
    html_print(tab)
    raised = None
except Exception as e:
    raised = e
check("T13 and with no Default at all: the plain message, no exception",
      raised is None and PR.NO_DELEGATE in window.status and not CALLS,
      repr(raised))
sys.modules["Default.html_print"] = default_module

import PdfPane.core.status as SC


def winner_line():
    return [l for l in SC.print_lines() if l.startswith("html_print")][0]


sublime_plugin.text_command_classes[:] = [DefaultHtmlPrint,
                                          PR.HtmlPrintCommand]
before = winner_line()
sublime_plugin.text_command_classes.append(Later)
after = winner_line()
check("T13 Status names the winner: PdfPane's",
      "PdfPane.core.printing" in before, before)
check("T13 and after a later html_print, that one",
      "Later.package" in after, after)
check("T13 Status says PdfPane's html_print is defined",
      any("PdfPane's Print   defined" in l for l in SC.print_lines()))

# Nothing to delegate to at import: no class, and an in-place reload
# removes the old one (Sublime's reload_plugin: importlib.reload).
sublime_plugin.text_command_classes[:] = []
PR = importlib.reload(PR)
check("T13 nothing to hand on to at import: no html_print defined",
      "HtmlPrintCommand" not in vars(PR))
check("T13 and Status says so",
      any("not defined" in l for l in SC.print_lines()))
sublime_plugin.text_command_classes[:] = [DefaultHtmlPrint]
PR = importlib.reload(PR)
check("T13 back with a delegate, it is defined again",
      "HtmlPrintCommand" in vars(PR))
PR.print_folder = lambda: FOLDER
PR.webbrowser = types.SimpleNamespace(get=BROWSER.get, Error=webbrowser.Error)
REGISTERED = [DefaultHtmlPrint, PR.HtmlPrintCommand, PR.PdfPanePrintCommand]
print_fixture.REGISTERED = REGISTERED           # what reset() puts back


# ------------------------------------------------------------------ T14

def decided(view):
    return PR.decide(view)


reset()
view, viewer = pdf_tab(window)
field = View(window, widget=True, element="find:input")
check("T14 find:input over a PDF tab prints the PDF",
      decided(field) == (PR.PRINT, view), repr(decided(field)))
check("T14 so does the replace panel's field",
      decided(View(window, widget=True, element="replace:input:find"))
      == (PR.PRINT, view))
check("T14 and Find in Files' (the whole family)",
      decided(View(window, widget=True, element="find_in_files:input:find"))
      == (PR.PRINT, view))
check("T14 a widget's sheet() is truthy here, as on 4213",
      bool(field.sheet()))
other = View(window, file_name="/tmp/notes.txt")
window.active = other
check("T14 the find field over an ordinary tab prints the field",
      decided(field) == (PR.DELEGATE, None))


# ------------------------------------------------------------------ T15

reset()
view, viewer = pdf_tab(window)
clone = view.clone()
clone._settings = Settings()                # a clone carries no setting
check("T15 a Split View clone in the same window prints the PDF",
      decided(clone) == (PR.PRINT, view))
window2 = Window()
sublime._windows[:] = [window, window2]
far = view.clone(window2)
far._settings = Settings()
check("T15 a clone in another window prints the PDF",
      decided(far) == (PR.PRINT, view))
html_print(far)
job = PR._job
check("T15 with the progress in the INVOKING window",
      job is not None and job.window is window2
      and wait_job(job) and any(s.startswith("PdfPane: preparing pages")
                                for s in window2.status), repr(window2.status))
reset()
view, viewer = pdf_tab(window)
lost = View(None, widget=True, element="find:input")
check("T15 a find widget whose window() is None: active_window()'s tab",
      decided(lost) == (PR.PRINT, view))
del window.status[:]
html_print(lost)
job = PR._job
check("T15 and the progress there too", job is not None
      and job.window is window and wait_job(job)
      and any(s.startswith("PdfPane: preparing pages") for s in window.status))
sublime._windows[:] = [window]

reset()
orphan = View(window, file_name=os.path.join(TMP, "gone.pdf"))
check("T15 a clone whose original closed gets the not-a-view line",
      decided(orphan) == (PR.SAY, PR.NOT_A_PDFPANE_VIEW % "gone.pdf"))
hexed = View(window, file_name=os.path.join(TMP, "Binary.PDF"))
check("T15 a hex .pdf tab (auto-open off, or given up) gets it too",
      decided(hexed) == (PR.SAY, PR.NOT_A_PDFPANE_VIEW % "Binary.PDF"))
del CALLS[:]
html_print(hexed)
check("T15 and the hex view is never exported", not CALLS)


# ------------------------------------------------------------------ T16

reset()
pdf_tab(window)
panel = View(window, widget=True, element="input:input")
del window.status[:]
html_print(panel)
check("T16 an input panel is refused", window.status[-1:]
      == [PR.NOT_IN_INPUT_PANEL], repr(window.status))
check("T16 and the delegate records nothing", not CALLS)
check("T16 and no job starts", PR._job is None)


# ------------------------------------------------------------------ T17

reset()
view, viewer = pdf_tab(window, name="state.pdf")


def both(view):
    """What html_print and pdf_pane_print each say, from a fresh status."""
    out = []
    for command in (PR.HtmlPrintCommand, PR.PdfPanePrintCommand):
        del window.status[:]
        command(view).run(EDIT)
        out.append(list(window.status))
        if PR._job is not None:
            wait_job(PR._job)
            PR._job = None
    return out


rows = []
viewer.layout = None
rows.append(("loading", PR.READER_STATE["loading"] % "state.pdf"))
said = both(view)
check("T17 still loading: its exact line, from both commands",
      said[0][:1] == [rows[-1][1]] and said[1][:1] == [rows[-1][1]],
      repr(said))
V.VIEWERS.clear()
said = both(view)
check("T17 no Viewer yet: still loading", said[0][:1] == [rows[-1][1]]
      and said[0] == said[1], repr(said))
# The save net's row 44 (v3.7.1, K1): once discovery has answered, a keyed
# tab with no Viewer is a kept tab, or a tick before rebuild_views reaches
# it -- "loading" there would never become true.
V._backend = types.SimpleNamespace(name="an answered discovery")
said = both(view)
V._backend = None
check("T17 no Viewer once discovery has answered: not open (save net row "
      "44)", said[0][:1] == [PR.READER_STATE["not open"] % "state.pdf"]
      and said[0] == said[1], repr(said))
os.unlink(viewer.path)
said = both(view)
check("T17 no Viewer and no file: not there right now",
      said[0][:1] == [PR.READER_STATE["missing"] % "state.pdf"]
      and said[0] == said[1], repr(said))
V.VIEWERS[view.id()] = viewer
viewer.layout = types.SimpleNamespace(boxes=[R.PageBox(595.276, 841.89)])
said = both(view)
check("T17 file missing: its exact line",
      said[0][:1] == [PR.READER_STATE["missing"] % "state.pdf"]
      and said[0] == said[1], repr(said))
pdf_file("state.pdf")
viewer.backend = None
said = both(view)
check("T17 no renderer: its exact line",
      said[0][:1] == [PR.READER_STATE["no renderer"]] and said[0] == said[1],
      repr(said))
V.VIEWERS.clear()
real = (V._backend, V._backend_error)
V._backend, V._backend_error = None, "no renderer found"
said = both(view)
V._backend, V._backend_error = real
check("T17 no Viewer because discovery found nothing: no renderer",
      said[0][:1] == [PR.READER_STATE["no renderer"]] and said[0] == said[1],
      repr(said))
reset()
for label, v in (("an input panel", View(window, widget=True,
                                         element="input:input")),
                 ("a hex .pdf tab", View(window,
                                         file_name="/tmp/raw.pdf"))):
    said = both(v)
    check("T17 %s: both commands say the same" % label,
          said[0] == said[1] and said[0], repr(said))
said = both(View(window, file_name="/tmp/LICENSE"))
check("T17 an ordinary tab: pdf_pane_print says it is for a PDF tab",
      said[1] == [PR.NOT_A_PDF_TAB], repr(said))


# ------------------------------------------------------------------ T18

reset()
view, viewer = pdf_tab(window)
viewer.invert = True
viewer.tint = ((220, 220, 220), (30, 30, 30))
html_print(view)
wait_job(PR._job)
backend = viewer.backend
asked = [c for c in backend.calls if isinstance(c, str)]
check("T18 invert and a tint on: no tinted or other render path is asked",
      set(asked) <= {"prepare_print", "geometry"}
      and any(isinstance(c, tuple) for c in backend.calls), repr(asked))


# ------------------------------------------------------------------ T19

RealPopen = subprocess.Popen


class Recorder(RealPopen):
    """Popen, recording which thread kills and waits, and what ran."""
    made = []
    kills = []
    waits = []

    def __init__(self, argv, *a, **k):
        Recorder.made.append((list(argv), self))
        RealPopen.__init__(self, argv, *a, **k)

    def kill(self):
        Recorder.kills.append(threading.current_thread())
        return RealPopen.kill(self)

    def wait(self, timeout=None):
        Recorder.waits.append(threading.current_thread())
        return RealPopen.wait(self, timeout)


R.subprocess.Popen = Recorder
UI = threading.current_thread()

# --- one file: URL, before the first page
reset()
view, viewer = pdf_tab(window, pages=3)
html_print(view)
job = PR._job
wait_job(job)
check("T19 one file: URL handed to the browser",
      len(BROWSER.opened) == 1 and BROWSER.opened[0][0].startswith(
          "file:///"), repr(BROWSER.opened))
check("T19 before the first page, after the page itself",
      BROWSER.opened and "print.html" in BROWSER.opened[0][1]
      and not [n for n in BROWSER.opened[0][1] if n.startswith("page-")],
      repr(BROWSER.opened[:1]))
check("T19 and after the copy (source.pdf was there)",
      BROWSER.opened and "source.pdf" in BROWSER.opened[0][1])
state = job_state(job)
check("T19 the job ends done, every page listed",
      state["state"] == "done" and state["done"] == [1, 2, 3], repr(state))
left = sorted(os.listdir(job.folder))
check("T19 what is left: the page, its state, the images, the marker and "
      "the job's lock file, let go", left == [
          "page-0001.jpg", "page-0002.jpg", "page-0003.jpg",
          "pdfpane-print.json", "pdfpane-print.lock", "print.html",
          "state.js"] and not printout.lock_held(
              os.path.join(job.folder, printout.JOB_LOCK)), repr(left))
check("T19 and the line saying they are in the browser",
      PR.ALL_IN % 3 in window.status, repr(window.status[-2:]))
check("T19 the browser is the invoking view's print_using_browser",
      BROWSER.using == [None])

# --- a False return cancels with its line
reset()
view, viewer = pdf_tab(window, pages=3)
view.settings().set("print_using_browser", "recorder")
BROWSER.answer = False
del window.status[:]
html_print(view)
job = PR._job
wait_job(job)
check("T19 a False open_new_tab: no browser opened, said",
      PR.NO_BROWSER in window.status, repr(window.status))
check("T19 and the job is cancelled, nothing drawn",
      job.final == "cancelled" and job_state(job)["state"] == "cancelled"
      and not [c for c in viewer.backend.calls if isinstance(c, tuple)])
check("T19 with the invoking view's print_using_browser asked",
      BROWSER.using == ["recorder"])
reset()
view, viewer = pdf_tab(window, pages=3)
BROWSER.raises = webbrowser.Error("no such browser")
with quiet() as said:
    html_print(view)
    wait_job(PR._job)
check("T19 a raising one too, with the traceback in the console",
      PR.NO_BROWSER in window.status and "Traceback" in said.getvalue())

# --- progress in another view, re-issued with no page
reset()
gate = threading.Event()
backend = FakeBackend(hook=lambda runner, pages: gate.wait(10))
view, viewer = pdf_tab(window, backend=backend, pages=3)
html_print(view)
job = PR._job
window.active = View(window, file_name="/tmp/notes.txt")    # reading on
wait_for(lambda: job.opened)
del window.status[:]
sublime.drain_delayed()
sublime.drain_delayed()
progress = [s for s in window.status if s == PR.PROGRESS % (0, 3)]
check("T19 the progress line in the invoking window, re-issued each second "
      "with no page", len(progress) >= 2, repr(window.status))
gate.set()
wait_job(job)

# --- cancel kills, waits and deletes off the UI thread
reset()
Recorder.made[:], Recorder.kills[:], Recorder.waits[:] = [], [], []
unlinks = []
real_unlink = os.unlink


def recording_unlink(path, *a, **k):
    unlinks.append((os.path.basename(path), threading.current_thread()))
    return real_unlink(path, *a, **k)


def long_chunk(runner, pages):
    runner.run(["sleep", "30"], timeout=60)


backend = FakeBackend(hook=long_chunk)
view, viewer = pdf_tab(window, backend=backend, pages=3)
html_print(view)
job = PR._job
wait_for(lambda: any(argv[:1] == ["sleep"] for argv, _p in Recorder.made))
os.unlink = recording_unlink
t0 = time.monotonic()
PR.PdfPaneCancelPrintingCommand(window).run()
took = time.monotonic() - t0
check("T19 cancel returns at once on the UI thread", took < 0.2,
      "%.3f s" % took)
check("T19 the status says printing cancelled",
      window.status[-1:] == [PR.CANCELLED])
wait_job(job)
os.unlink = real_unlink
sleeper = [p for argv, p in Recorder.made if argv[:1] == ["sleep"]][0]
check("T19 the process was killed and is gone", sleeper.poll() is not None)
check("T19 killed and waited for off the UI thread",
      Recorder.kills and Recorder.waits
      and UI not in Recorder.kills and UI not in Recorder.waits)
check("T19 the deletes ran off the UI thread",
      unlinks and all(t is not UI for _n, t in unlinks), repr(unlinks))
left = sorted(os.listdir(job.folder))
check("T19 everything gone but the page, its state and the marker",
      left == ["pdfpane-print.json", "print.html", "state.js"], repr(left))
check("T19 the page says cancelled", job_state(job)["state"] == "cancelled")

# --- cancel between a chunk's two processes
reset()
Recorder.made[:] = []
between = threading.Event()
go = threading.Event()
second = []


def two_steps(runner, pages):
    runner.run(["true"], timeout=10)
    between.set()
    go.wait(10)
    try:
        runner.run(["sleep", "31"], timeout=60)
        second.append("ran")
    except R.PrintCancelled:
        second.append("refused")
        raise


backend = FakeBackend(hook=two_steps)
view, viewer = pdf_tab(window, backend=backend, pages=1)
html_print(view)
job = PR._job
wait_for(between.is_set)
job.cancel()
go.set()
wait_job(job)
check("T19 cancel between a chunk's two processes: the second never starts",
      second == ["refused"] and not [a for a, _p in Recorder.made
                                     if a == ["sleep", "31"]], repr(second))
check("T19 and no process of the job is alive",
      all(p.poll() is not None for _a, p in Recorder.made))

# --- cancel after the last chunk, before done
reset()
view, viewer = pdf_tab(window, pages=2)


def cancelling_unlink(path, *a, **k):
    if os.path.basename(path) == "source.pdf" and PR._job is not None:
        PR._job.cancel()                # the reader, at this instant
    return real_unlink(path, *a, **k)


os.unlink = cancelling_unlink
html_print(view)
job = PR._job
wait_job(job)
os.unlink = real_unlink
check("T19 cancel after the last chunk, before done: the state is cancelled",
      job.final == "cancelled" and job_state(job)["state"] == "cancelled",
      "%s / %s" % (job.final, job_state(job)["state"]))

# --- closing a tab does not cancel; plugin_unloaded does
reset()
gate = threading.Event()
backend = FakeBackend(hook=lambda runner, pages: gate.wait(10))
view, viewer = pdf_tab(window, backend=backend, pages=2)
html_print(view)
job = PR._job
wait_for(lambda: job.opened)
view.valid = False
V.VIEWERS.clear()
gate.set()
wait_job(job)
check("T19 closing the tab does not cancel", job.final == "done")
reset()
gate = threading.Event()
backend = FakeBackend(hook=lambda runner, pages: gate.wait(10))
view, viewer = pdf_tab(window, backend=backend, pages=2)
html_print(view)
job = PR._job
wait_for(lambda: job.opened)
PR.plugin_unloaded()
gate.set()
wait_job(job)
check("T19 plugin_unloaded does", job.final == "cancelled"
      and job_state(job)["state"] == "cancelled")

# --- ENOSPC is a job failure with no could-not-be-drawn sheets
reset()


def full_disk(runner, pages):
    if 2 in pages:
        raise OSError(errno.ENOSPC, "No space left on device")


backend = FakeBackend(hook=full_disk,
                      boxes=[R.PageBox(595.276, 841.89)] * 8)
view, viewer = pdf_tab(window, backend=backend, pages=8)
with quiet() as said:
    html_print(view)
    job = PR._job
    wait_job(job)
state = job_state(job)
check("T19 ENOSPC: the job fails, the page saying the disk is full",
      state["state"] == "failed" and state["reason"] == PR.DISK_FULL,
      repr(state))
check("T19 with no could-not-be-drawn sheets", state["failed"] == {})
check("P3 ENOSPC: the status in plain words, the OS's own in the console",
      window.status[-1:] == ["PdfPane: printing failed -- the disk is full"]
      and "No space left on device" in said.getvalue(), repr(window.status))

# --- P3: what a failed write says -- plain words in the status bar (and
# on the page), the tool's own text in the console only.
real_usage = shutil.disk_usage
full = [False]


def usage(path):
    free = 1000 if full[0] else 10 ** 12
    return types.SimpleNamespace(free=free, total=10 ** 12, used=0)


def failing(error, fill=False):
    def hook(runner, pages):
        if fill:
            full[0] = True
        raise error
    return hook


for label, error, fill, words, tool_text in (
        ("a Write Error while the free-space check shows the disk full",
         R.PrintFailed(R.PRINT_WRITE, "libpng error: Write Error"), True,
         PR.DISK_FULL, "libpng error: Write Error"),
        ("a tool killed by a signal, the disk full",
         R.PrintFailed(R.PRINT_WRITE, "killed by signal 11 | libpng error: "
                       "Write Error"), True, PR.DISK_FULL, "signal 11"),
        ("a Write Error with room on the disk",
         R.PrintFailed(R.PRINT_WRITE, "libpng error: Write Error"), False,
         R.PRINT_WRITE, "libpng error: Write Error"),
        ("a page cut short with room on the disk",
         R.PrintFailed(R.PRINT_CUT, "page 2 came back cut short"), False,
         R.PRINT_CUT, "page 2 came back cut short"),
        ("a tool that would not start",
         R.PrintFailed("mutool would not start", "FileNotFoundError: no "
                       "mutool"), False, "mutool would not start",
         "FileNotFoundError"),
        ("an OSError that is not the disk",
         PermissionError(13, "Access is denied"), False, R.PRINT_WRITE,
         "Access is denied")):
    reset()
    full[0] = False
    shutil.disk_usage = usage
    try:
        view, viewer = pdf_tab(window, backend=FakeBackend(
            hook=failing(error, fill)), pages=2)
        with quiet() as said:
            html_print(view)
            job = PR._job
            wait_job(job)
    finally:
        shutil.disk_usage = real_usage
    status = window.status[-1:]
    check("P3 %s: the status says %r" % (label, words),
          status == [PR.FAILED % words] and job_state(job)["reason"] == words,
          repr(status))
    check("P3 %s: the tool's text in the console only" % label,
          tool_text in said.getvalue()
          and not any(tool_text in line for line in window.status))

# ENOSPC before any browser opened (the copy): the same plain words.
reset()
real_copy = PR.Job._copy


def full_copy(self):
    raise OSError(errno.ENOSPC, "No space left on device")


PR.Job._copy = full_copy
try:
    view, viewer = pdf_tab(window, pages=2)
    with quiet() as said:
        html_print(view)
        job = PR._job
        wait_job(job)
finally:
    PR.Job._copy = real_copy
check("P3 the disk full during the copy: plain words, no browser",
      window.status[-1:] == [PR.FAILED % PR.DISK_FULL] and not BROWSER.opened
      and "No space left on device" in said.getvalue()
      and not os.path.exists(job.folder), repr(window.status[-1:]))

# --- the free-space refusals
reset()
real_usage = shutil.disk_usage
shutil.disk_usage = lambda p: types.SimpleNamespace(free=1000, total=1,
                                                    used=0)
view, viewer = pdf_tab(window, pages=2)
html_print(view)
job = PR._job
wait_job(job)
shutil.disk_usage = real_usage
check("T19 not enough space to start: refused before any browser",
      any(s.startswith("PdfPane: not enough space in") for s in
          window.status) and not BROWSER.opened, repr(window.status))
check("T19 and its folder is gone", not os.path.exists(job.folder))
reset()
calls = []


def shrinking(path):
    calls.append(path)
    free = 10 ** 12 if len(calls) == 1 else 1000
    return types.SimpleNamespace(free=free, total=1, used=0)


shutil.disk_usage = shrinking
view, viewer = pdf_tab(window, pages=2)
html_print(view)
job = PR._job
wait_job(job)
shutil.disk_usage = real_usage
check("T19 not enough space for the next chunk: a job failure, the disk "
      "full", job.final == "failed" and job_state(job)["reason"]
      == PR.DISK_FULL and window.status[-1:] == [PR.FAILED % PR.DISK_FULL],
      repr((job.final, window.status[-1:])))

# --- the range prompt above the threshold, not below (MuPDF's: the fake's
# threshold is the real backend's)
AT = FakeBackend.print_threshold
ABOVE = AT + 1
reset()
view, viewer = pdf_tab(window, pages=ABOVE)
del window.panels[:]
html_print(view)
check("T19 above the threshold: the range prompt",
      len(window.panels) == 1 and PR._job is None)
caption, initial, on_done = window.panels[0]
mb = printout.estimate_mb(ABOVE * 2481 * 3508, "jpg")
check("T19 its caption and its prefill",
      caption == PR.RANGE_CAPTION % (ABOVE, mb) and initial == "all", caption)
on_done("2-3, 7")
job = PR._job
check("T19 an answer prints those pages", job is not None
      and job.pages == [2, 3, 7])
wait_job(job)
check("T19 and only those", job_state(job)["done"] == [2, 3, 7])
reset()
view, viewer = pdf_tab(window, pages=ABOVE)
del window.panels[:]
html_print(view)
window.panels[0][2]("7-3")
sublime.drain()
check("T19 a bad range says how one looks and asks again with it",
      printout.RANGE_HINT % ABOVE in window.status and len(window.panels) == 2
      and window.panels[1][1] == "7-3" and PR._job is None)
window.panels[1][2]("all")
check("T19 Enter on all prints all", PR._job is not None
      and PR._job.pages == list(range(1, ABOVE + 1)))
wait_job(PR._job)
reset()
view, viewer = pdf_tab(window, pages=ABOVE)
html_print(view)
window.panels[0][2]("40-60")
sublime.drain()
check("P2 a range outside the document asks again, naming the page count",
      window.status[-1:] == ["PdfPane: pages look like 3, 5-7 or all, from "
                             "1 to %d" % ABOVE] and len(window.panels) == 2
      and "all %d" % ABOVE in window.panels[1][0] and PR._job is None,
      repr((window.status[-1:], window.panels[1:])))
window.panels[1][2]("")
check("P2 and an empty answer prints all", PR._job is not None
      and PR._job.pages == list(range(1, ABOVE + 1)))
wait_job(PR._job)
reset()
view, viewer = pdf_tab(window, pages=AT)
del window.panels[:]
html_print(view)
check("T19 at the threshold: no prompt, the job starts",
      not window.panels and PR._job is not None)
wait_job(PR._job)


def listing(folder):
    """What a folder holds, sorted; None when it is gone."""
    try:
        return sorted(os.listdir(folder))
    except OSError:
        return None


# --- a failed marks write stops the job
#: The two texts as this platform (linux) formats them: keys.name's ctrl+s.
MARKS_FAILED = PR.MARKS_FAILED.format(save="ctrl+s")
MARKS_WORDS = PR.MARKS_WORDS.format(save="ctrl+s")


class NoWrite(FakeBackend):
    def apply_annotations(self, *a, **k):
        raise R.RendererError("the disk said no")


reset()
backend = NoWrite()
view, viewer = pdf_tab(window, backend=backend, pages=2)
viewer.pending = [V.PendingMark("add", R.PageAnnotation(
    0, "Highlight", [(10.0, 10.0, 50.0, 20.0)], ""))]
with quiet():
    html_print(view)
    job = PR._job
    wait_job(job)
check("T19 a failed marks write, the browser already open: the status line, "
      "nothing drawn", window.status[-1:] == [MARKS_FAILED]
      and len(BROWSER.opened) == 1
      and not [c for c in backend.calls if isinstance(c, tuple)],
      repr(window.status[-1:]))
check("T19 ... the page says so and ends failed, never to print",
      job_state(job)["state"] == "failed"
      and job_state(job)["reason"] == MARKS_WORDS, repr(job_state(job)))
check("T19 ... and the folder is a failed job's: the page, its state, the "
      "marker", listing(job.folder) == [
          "pdfpane-print.json", "print.html", "state.js"],
      repr(listing(job.folder)))
check("T19 and the tab's marks are still pending", len(viewer.pending) == 1)

# K4 (xplat-fix part 1, section A): on macOS the same lines name super+s.
reset()
backend = NoWrite()
view, viewer = pdf_tab(window, backend=backend, pages=2)
viewer.pending = [V.PendingMark("add", R.PageAnnotation(
    0, "Highlight", [(10.0, 10.0, 50.0, 20.0)], ""))]
with sublime.on_platform("darwin"), quiet():
    html_print(view)
    job = PR._job
    wait_job(job)
check("K4 (macOS) a failed marks write: the line and the page name super+s",
      window.status[-1:] == [
          "PdfPane: could not add your unsaved marks to the print -- save "
          "(super+s) and print again"]
      and job_state(job)["reason"] == "your unsaved marks could not be "
      "added -- save (super+s) and print again",
      repr((window.status[-1:], job_state(job))))


# --- R2-1 t12: a marks write that timed out stops the job as any failure
# does -- the print keeps master's line (R-C is the in-place save's only).
class TimedOutWrite(FakeBackend):
    def apply_annotations(self, *a, **k):
        raise R.TimedOut("mutool did not report saving the annotations "
                         "(rc=-1) TIMED OUT after 120s: mutool")


reset()
backend = TimedOutWrite()
view, viewer = pdf_tab(window, backend=backend, pages=2)
viewer.pending = [V.PendingMark("add", R.PageAnnotation(
    0, "Highlight", [(10.0, 10.0, 50.0, 20.0)], ""))]
with quiet():
    html_print(view)
    job = PR._job
    wait_job(job)
check("R2-1 t12 a timed-out marks write: master's status line and page, the "
      "marks still pending", window.status[-1:] == [MARKS_FAILED]
      and job_state(job)["reason"] == MARKS_WORDS
      and len(viewer.pending) == 1, repr((window.status[-1:],
                                          job_state(job))))

# --- R-TOOLSAVE (the review's print finding): a Poppler tab's print with a
# mark. Its base apply_annotations refuses (ViewOnly); the line says the tab
# cannot write annotations, never "save (ctrl+s) and print again", which
# ctrl+s refuses as "tool"; the console says what can, with no traceback.
# The reviewer's rv_print_probe. Revert: printing's except without the
# save_cause test (MARKS_FAILED).
class PopplerLike(FakeBackend):
    name = "poppler"
    print_ext = "png"
    supports_annotations = False
    apply_annotations = R.Backend.apply_annotations     # the real base


reset()
backend = PopplerLike()
view, viewer = pdf_tab(window, backend=backend, pages=2)
viewer.pending = [V.PendingMark("add", R.PageAnnotation(
    0, "Highlight", [(10.0, 10.0, 50.0, 20.0)], ""))]
console = io.StringIO()
with contextlib.redirect_stdout(console), \
        contextlib.redirect_stderr(console):
    html_print(view)
    job = PR._job
    wait_job(job)
said = console.getvalue()
# By getattr: on a tree without the fix the row says master's line, red.
VIEW_ONLY = getattr(PR, "MARKS_VIEW_ONLY", "(none) %s")
VIEW_ONLY_WORDS = getattr(PR, "MARKS_VIEW_ONLY_WORDS", "(none) %s")
check("R-TOOLSAVE a Poppler tab's print with a mark: the view-only line, no "
      "ctrl+s", window.status[-1:] == [VIEW_ONLY % "poppler"]
      and not any("ctrl+s" in s for s in window.status[-1:]),
      repr(window.status[-1:]))
check("R-TOOLSAVE ... the page says so, failed; the marks pending",
      job_state(job)["state"] == "failed"
      and job_state(job)["reason"] == VIEW_ONLY_WORDS % "poppler"
      and len(viewer.pending) == 1, repr(job_state(job)))
check("R-TOOLSAVE ... the console says what can, no traceback",
      "is drawn by poppler (view only), which cannot write annotations; "
      in said and "Traceback" not in said, repr(said[-300:]))

# --- R-TOOLSAVE (b) in the print: the tab's native mutool gone mid-session
# (mutool_path pinned to a folder an upgrade removed). The print finds it at
# the job's start, as a save does (viewer.check_tool), before the copy and
# the page sizes -- whose run fails with the tool gone, as the real one
# does (the re-review's R2-1): no write is attempted, the line names the
# gone tool, never "save (ctrl+s) and print again" nor "could not prepare
# the pages"; the console says what keeps the marks. Red on ac6afe5
# (MARKS_FAILED) and on 69ece63 (the sizes' run fails first). Revert: the
# job start's V.check_tool call dropped.
class GoneMutool(FakeBackend):
    supports_annotations = True

    def __init__(self, *a, **k):
        FakeBackend.__init__(self, *a, **k)
        self.tools = {"mutool": R.ToolSpec(
            "mutool", [os.path.join(TMP, "an upgraded folder", "mutool")],
            "native", "mutool 1.28.5", setting="mutool_path")}

    def geometry(self, pdf, password=None):
        self.calls.append("geometry")
        # The real geometry's run of the missing exe (rv2_print_probe).
        raise R.DamagedDocument("FileNotFoundError: [Errno 2] No such file "
                                "or directory: %r" % self.tools[
                                    "mutool"].argv[0])

    def apply_annotations(self, pdf, *a, **k):
        self.calls.append("apply_annotations")
        # What a launch of the missing exe gives (run_raw's "could not be
        # started"), as the write would raise it.
        raise R.RendererError("mutool could not be started: "
                              "FileNotFoundError: %s" % self.tools[
                                  "mutool"].argv[0])


reset()
backend = GoneMutool()
# The pin is set, as the tool was found by it (an empty mutool_path would
# be a pin cleared since: R-TOOLGONE's F4 line).
V.settings().set("mutool_path", backend.tools["mutool"].argv[0])
view, viewer = pdf_tab(window, backend=backend, pages=2)
viewer.pending = [V.PendingMark("add", R.PageAnnotation(
    0, "Highlight", [(10.0, 10.0, 50.0, 20.0)], ""))]
console = io.StringIO()
with contextlib.redirect_stdout(console), \
        contextlib.redirect_stderr(console):
    html_print(view)
    job = PR._job
    wait_job(job)
said = console.getvalue()
TOOL_GONE = getattr(PR, "MARKS_TOOL_GONE", "(none) %s")
TOOL_GONE_WORDS = getattr(PR, "MARKS_TOOL_GONE_WORDS", "(none) %s")
check("R-TOOLSAVE (b) a print whose mutool is gone: the gone line, no ctrl+s, "
      "no write attempted", window.status[-1:] == [TOOL_GONE % "mutool"]
      and not any("ctrl+s" in s for s in window.status[-1:])
      and "apply_annotations" not in backend.calls
      and "geometry" not in backend.calls,
      repr((window.status[-1:], backend.calls)))
check("R-TOOLSAVE (b) ... refused before the copy: no browser, no folder "
      "left; the marks pending",
      not BROWSER.opened and listing(job.folder) is None
      and len(viewer.pending) == 1,
      repr((BROWSER.opened, listing(job.folder), len(viewer.pending))))
check("R-TOOLSAVE (b) ... the console names the tool and what keeps them, "
      "no traceback", ("thesis.pdf's mutool (%s, set in mutool_path) is "
                       "gone -- your mark stays in this tab. Set the new one "
                       "(PdfPane: Choose the tools…), then PdfPane: Reopen "
                       "with the tool now set."
                       % backend.tools["mutool"].argv[0]) in said
      and "Traceback" not in said, repr(said[-300:]))
V.settings().erase("mutool_path")

# --- the file changing during the copy
reset()
view, viewer = pdf_tab(window, pages=2)
stamps = iter(range(100))
real_stamp = PR._stamp
PR._stamp = lambda path: next(stamps)
html_print(view)
job = PR._job
wait_job(job)
PR._stamp = real_stamp
check("T19 the file changing during the copy: three tries, then the line",
      PR.KEPT_CHANGING in window.status and not BROWSER.opened
      and not os.path.exists(job.folder), repr(window.status[-1:]))

# --- a failed page gets its sheet
reset()
backend = FakeBackend(reasons={2: "too many separations"})
view, viewer = pdf_tab(window, backend=backend, pages=3)
with quiet() as said:
    html_print(view)
    job = PR._job
    wait_job(job)
state = job_state(job)
check("T19 a failed page is listed with its reason",
      state["state"] == "done" and state["failed"] == {
          "2": "too many separations"} and state["done"] == [1, 3],
      repr(state))
with open(os.path.join(job.folder, "print.html"), encoding="utf-8") as f:
    page = f.read()
check("T19 its sheet carries its line, and the console the reason",
      'data-missing="page 2 could not be drawn"' in page
      and "too many separations" in said.getvalue())

# --- already preparing
reset()
gate = threading.Event()
backend = FakeBackend(hook=lambda runner, pages: gate.wait(10))
view, viewer = pdf_tab(window, backend=backend, pages=3)
html_print(view)
job = PR._job
wait_for(lambda: job.opened)
html_print(view)
check("T19 Print while a job runs: already preparing, with the count",
      window.status[-1:] == [PR.ALREADY % ("thesis.pdf", 0, 3)],
      repr(window.status[-1:]))
check("T19 and the job is the same one", PR._job is job)
gate.set()
wait_job(job)

# --- the permission refusal opens no browser
reset()
backend = FakeBackend(allow=False)
view, viewer = pdf_tab(window, backend=backend, pages=2)
html_print(view)
job = PR._job
wait_job(job)
check("T19 a no-print document, the browser already open: the status line",
      window.status[-1:] == [PR.NOT_ALLOWED] and len(BROWSER.opened) == 1,
      repr(window.status[-1:]))
check("T19 ... the page says it does not allow printing, and ends failed",
      job_state(job)["state"] == "failed"
      and job_state(job)["reason"] == PR.NOT_ALLOWED_WORDS,
      repr(job_state(job)))
check("T19 ... nothing drawn, and the folder a failed job's",
      not [c for c in backend.calls if isinstance(c, tuple)]
      and listing(job.folder) == [
          "pdfpane-print.json", "print.html", "state.js"],
      repr(listing(job.folder)))

# --- the browser opens before the print rules, however long they take
class SlowRules(FakeBackend):
    def prepare_print(self, runner, pdf, password=None, timeout=120,
                      full=None):
        self.calls.append(("rules begin", len(BROWSER.opened)))
        time.sleep(1.0)
        return FakeBackend.prepare_print(self, runner, pdf, password,
                                         timeout, full)


reset()
backend = SlowRules()
view, viewer = pdf_tab(window, backend=backend, pages=2)
viewer.pending = [V.PendingMark("add", R.PageAnnotation(
    0, "Highlight", [(10.0, 10.0, 50.0, 20.0)], ""))]
written = []
backend.apply_annotations = lambda *a, **k: written.append(
    len(BROWSER.opened)) or R.Flushed()
html_print(view)
job = PR._job
wait_job(job)
check("T19 with a slow print-rules pass the browser opens before it starts",
      ("rules begin", 1) in backend.calls and job.final == "done",
      repr(backend.calls[:3]))
check("T19 and before the unsaved marks are written", written == [1],
      repr(written))
check("T19 and before any page is drawn", BROWSER.opened and not [
    n for n in BROWSER.opened[0][1] if n.startswith("page-")])

# --- Poppler without pdftocairo
reset()
backend = FakeBackend(cairo=False)
view, viewer = pdf_tab(window, backend=backend, pages=2)
html_print(view)
check("T19 Poppler without pdftocairo says so, and starts nothing",
      window.status[-1:] == [PR.NEEDS_PDFTOCAIRO] and PR._job is None)

# --- the memory budget lets a 40 Mpx page run alone
reset()
flight = []
spans = []
flight_lock = threading.Lock()


def timed(runner, pages):
    with flight_lock:
        flight.append(tuple(pages))
        spans.append(("start", tuple(pages), list(flight)))
    time.sleep(0.15)
    with flight_lock:
        flight.remove(tuple(pages))


huge = R.PageBox(14400, 14400)
a4 = R.PageBox(595.276, 841.89)
backend = FakeBackend(hook=timed, boxes=[huge, huge, a4, a4, a4, a4])
view, viewer = pdf_tab(window, backend=backend, boxes=[huge, huge, a4, a4,
                                                       a4, a4])
html_print(view)
job = PR._job
wait_job(job)
together = [s for s in spans if (1,) in s[2] and (2,) in s[2]]
check("T19 two 40 Mpx pages never run at once", not together, repr(spans))
check("T19 and every page still prints (nothing waits forever)",
      job.final == "done" and job_state(job)["done"] == [1, 2, 3, 4, 5, 6],
      repr(job.final))


# ------------------------------------------------------------------ T20

reset()
palette = PR.PdfPaneCancelPrintingCommand(window)
check("T20 Cancel printing is listed in the palette while idle",
      palette.is_visible() is True)
check("T20 and enabled", getattr(palette, "is_enabled", lambda: True)())
del window.status[:]
palette.run()
check("T20 and says so when there is nothing to cancel",
      window.status == [PR.NOTHING_TO_CANCEL])
check("T20 the File menu item is hidden while idle",
      palette.is_visible(menu=True) is False)
gate = threading.Event()
backend = FakeBackend(hook=lambda runner, pages: gate.wait(10))
view, viewer = pdf_tab(window, backend=backend, pages=2)
html_print(view)
job = PR._job
wait_for(lambda: job.opened)
check("T20 and visible during a job", palette.is_visible(menu=True) is True)
gate.set()
wait_job(job)
check("T20 hidden again once it is done",
      palette.is_visible(menu=True) is False)


# ------------------------------------------- the folders left behind (F1-F3)

def done_job(pages=2):
    view, viewer = pdf_tab(window, pages=pages)
    html_print(view)
    job = PR._job
    wait_job(job)
    return job


def sweep_thread_done():
    for thread in threading.enumerate():
        if thread.name == "PdfPane print sweep":
            thread.join(10)


def older_mtime(path):
    then = time.time() - 7200
    os.utime(path, (then, then))


# P1 (his rule, 2026-10-16): no timer and no age. The most recent FINISHED
# print keeps its folder -- its dialog may still be open -- until the next
# print starts (a) or the plugin unloads (b) leaves a newer one; at the next
# plugin load (c) nothing can use them and all go. "Most recent" is the
# job's own record in its marker, never a file's mtime.
reset()
first = done_job()
check("F1 a done job no longer holds the running job's place",
      first.final == "done" and PR._running_folder is None,
      repr(PR._running_folder))
with open(os.path.join(first.folder, printout.MARKER)) as f:
    record = json.load(f)
check("P1 a done job's marker says so, with its stamp",
      record.get("state") == "done" and isinstance(record.get("created"), int))
older_mtime(first.folder)               # an mtime says nothing here
gate = threading.Event()
view, viewer = pdf_tab(window, backend=FakeBackend(
    hook=lambda runner, pages: gate.wait(10)), pages=2)
html_print(view)
second = PR._job
wait_for(lambda: second.opened)
check("P1a print A done, print B starts while A's dialog may be open: A stays",
      os.path.isdir(first.folder))
with quiet():
    PR.sweep_now(keep_latest=False)
check("P1 a running job's folder is never touched, by any sweep",
      os.path.isdir(second.folder)
      and "print.html" in os.listdir(second.folder))
gate.set()
wait_job(second)
reset()
first = done_job()
second = done_job()
check("P1a A and B done: both folders there (A kept when B started)",
      os.path.isdir(first.folder) and os.path.isdir(second.folder))
third = done_job()
check("P1a C starting: A goes, B (the newest done then) stays",
      not os.path.exists(first.folder) and os.path.isdir(second.folder)
      and os.path.isdir(third.folder))

# The wall clock steps back between two prints (2.4 s seen under WSL): the
# newer print is still the newer, and its time is not negative.
reset()
first = done_job()
real_time_ns, real_time = PR.time.time_ns, PR.time.time
PR.time.time_ns = lambda: real_time_ns() - 800000000
PR.time.time = lambda: real_time() - 0.8
try:
    second = done_job()
    third = done_job()
finally:
    PR.time.time_ns, PR.time.time = real_time_ns, real_time
check("P1a the clock back 0.8 s between prints: each stamp after the last",
      first.created < second.created < third.created,
      repr((first.created, second.created, third.created)))
check("P1a and the sweep kept the newer: A goes, B stays",
      not os.path.exists(first.folder) and os.path.isdir(second.folder)
      and os.path.isdir(third.folder))
check("P1a a print's own time does not read the wall clock",
      0 <= PR.time.monotonic() - third.started < 300,
      repr(third.started))

# A cancelled job leaves a folder that is not a print anyone can use: the
# next print's sweep takes it even though it is the newest.
reset()
gate = threading.Event()
view, viewer = pdf_tab(window, backend=FakeBackend(
    hook=lambda runner, pages: gate.wait(10)), pages=2)
html_print(view)
cancelled = PR._job
wait_for(lambda: cancelled.opened)
cancelled.cancel()
gate.set()
wait_job(cancelled)
fourth = done_job()
check("P1 a cancelled job's folder goes at the next print, the done one stays",
      not os.path.exists(cancelled.folder) and os.path.isdir(third.folder))

# (b) the plugin unloading (a reload or a disable; Sublime's exit:
# exit_probe.py).
reset()
fifth = done_job()
check("P1b two done folders, then unload: the older goes",
      os.path.isdir(fourth.folder) and os.path.isdir(fifth.folder))
PR.plugin_unloaded()
check("P1b ... the older goes, the newest done stays",
      not os.path.exists(fourth.folder) and os.path.isdir(fifth.folder))

# (c) the next plugin load: all of them.
PR.plugin_loaded()
sweep_thread_done()
check("P1c the next plugin load takes every finished folder",
      not os.path.exists(fifth.folder)
      and not [n for n in os.listdir(FOLDER)
               if n.startswith(printout.JOB_PREFIX)],
      repr(os.listdir(FOLDER)))


def instance_files():
    return [n for n in os.listdir(FOLDER)
            if n.startswith(printout.INSTANCE_PREFIX)]


# R5-2: the instance lock is the first print's to take, never a load's: a
# session that never prints leaves no file. The load's sweep judges other
# instances by their own lock files, which needs no lock of its own.
check("R5-2 after the unload above, no instance lock file", not
      instance_files(), repr(instance_files()))
PR.plugin_loaded()
sweep_thread_done()
check("R5-2 a load, its sweep done, has created no lock file",
      not instance_files() and PR.instance_id(take=False) is None,
      repr(instance_files()))
PR.plugin_unloaded()
check("R5-2 loading and unloading without printing create no lock file",
      not instance_files() and PR.instance_id(take=False) is None,
      repr(instance_files()))
PR.plugin_loaded()
sweep_thread_done()

# R5a (review round 5): the load's sweep is slowed -- a full %TEMP% -- and
# a print starts and finishes while it still lists. That print's folder is
# this instance's newest finished one, and stays; a dead instance's go.
reset()
for n in ("pdfpane-print-dead1", "pdfpane-print-dead2"):
    folder = os.path.join(FOLDER, n)
    os.makedirs(folder)
    with open(os.path.join(folder, printout.MARKER), "w") as f:
        f.write(printout.marker_text(1, "done", None, "0123456789abcdef"))
real_sweep = printout.sweep_folder
seen = []


def late_sweep(folder, running=None, keep_latest=True, instance=None):
    if threading.current_thread().name != "PdfPane print sweep":
        return real_sweep(folder, running, keep_latest, instance)
    seen.append((running, instance))
    time.sleep(1.5)                     # the print starts, and finishes
    return real_sweep(folder, running, keep_latest, instance)


printout.sweep_folder = late_sweep
try:
    view, viewer = pdf_tab(window, pages=2)
    with quiet():
        PR.plugin_loaded()
        time.sleep(0.05)
        html_print(view)
        racing = PR._job
        wait_job(racing, 30)
        sweep_thread_done()
finally:
    printout.sweep_folder = real_sweep
check("R5a setup: the load's sweep listed with no running job and no "
      "instance of its own", seen == [(None, None)], repr(seen))
check("R5a a print that finished during the load's sweep keeps its folder",
      racing.final == "done" and os.path.isfile(os.path.join(
          racing.folder, "print.html")), racing.final)
check("R5a and the dead instance's folders went",
      not [n for n in os.listdir(FOLDER) if n.startswith(
          "pdfpane-print-dead")], repr(os.listdir(FOLDER)))

# F2: a job abandoned before the browser opened whose source.pdf will not
# go (Windows: a tool still holds it) keeps its marker, so a later sweep
# finds the folder and tries again.
reset()


def held(path, *a, **k):
    if os.path.basename(path) == "source.pdf":
        raise PermissionError(13, "in use", path)
    return real_unlink(path, *a, **k)


# Before the browser opens: the PDF that kept changing while it was copied.
view, viewer = pdf_tab(window, pages=2)
stamps = iter(range(100))
real_stamp = PR._stamp
PR._stamp = lambda path: next(stamps)
os.unlink = held
try:
    html_print(view)
    job = PR._job
    wait_job(job)
finally:
    os.unlink = real_unlink
    PR._stamp = real_stamp
left = sorted(os.listdir(job.folder)) if os.path.isdir(job.folder) else []
check("F2 an abandoned job whose source.pdf will not go keeps its marker",
      left == ["pdfpane-print.json", "source.pdf"], repr(left))
with quiet():
    PR.sweep_now()
check("F2 and the next sweep, the file free again, takes the folder",
      not os.path.exists(job.folder))

# F3: a cancel (or an unload) after the job queued the browser's open and
# before the UI thread ran it: the job is abandoned, and the open, when it
# runs, opens nothing.
reset()
view, viewer = pdf_tab(window, pages=2)
html_print(view)
job = PR._job
end = time.time() + 10                  # no drain: the open stays queued
while time.time() < end and not sublime._pending:
    time.sleep(0.01)
queued = bool(sublime._pending) and not job.opened
job.cancel()                            # first in line on the UI thread
job.thread.join(10)
sublime.drain()                         # then the queued open runs
check("F3 a cancel with the open queued: the open hands the browser nothing",
      queued and not BROWSER.opened and not os.path.exists(job.folder),
      "queued=%r opened=%r" % (queued, BROWSER.opened))


# ------------------------------------------- R10: the WSL-side folder

WSL_TMP = os.path.join(TMP, "wsl side", "tmp")
os.makedirs(WSL_TMP)


class WslBackend(FakeBackend):
    """A MuPDF through wsl.exe: its PNMs go to a folder of the job's own
    under the WSL side's /tmp (here WSL_TMP), its JPEGs to the job folder."""

    mode = "wsl"

    def __init__(self, free=10 ** 12, available=True, **k):
        FakeBackend.__init__(self, **k)
        self.free = free
        self.available = available
        self.scratches = []
        self.seen = []

    def print_scratch(self, runner, name, timeout=30):
        if not self.available:
            return None
        path = os.path.join(WSL_TMP, name)
        os.makedirs(path)
        self.scratches.append(path)
        return (path, path, self.free)

    def scratch_free(self, runner, scratch, timeout=30):
        return self.free

    def print_copy(self, runner, source, scratch, timeout=120):
        return None                     # its cp refused: the job folder's

    def print_chunk(self, runner, pdf, out_dir, pages, dpi, password=None,
                    timeout=120, key=0, scratch=None):
        self.seen.append(scratch)
        if scratch is not None:
            for n in pages:             # what mutool draw leaves there
                with open(os.path.join(scratch[1], "page-%04d.pnm" % n),
                          "w") as f:
                    f.write("x")
        result = FakeBackend.print_chunk(self, runner, pdf, out_dir, pages,
                                         dpi, password, timeout, key, scratch)
        if scratch is not None:
            for n in pages:
                os.unlink(os.path.join(scratch[1], "page-%04d.pnm" % n))
        return result


def marker_of(job):
    with open(os.path.join(job.folder, printout.MARKER)) as f:
        return json.load(f)


reset()
backend = WslBackend(boxes=[R.PageBox(595.276, 841.89)] * 3)
view, viewer = pdf_tab(window, backend=backend, pages=3)
gate = threading.Event()
backend.hook = lambda runner, pages: gate.wait(10)
html_print(view)
job = PR._job
wait_for(lambda: job.opened and backend.seen)
scratch = backend.scratches[0] if backend.scratches else None
check("R10 through wsl.exe the job has a folder of its own on WSL's side",
      scratch is not None and os.path.basename(scratch)
      == os.path.basename(job.folder))
check("R10 named in the marker before anything is written there",
      marker_of(job).get("scratch") == scratch)
gate.set()
wait_job(job)
check("R10 every chunk was handed it",
      backend.seen and all(x is not None and x[1] == scratch
                           for x in backend.seen))
check("R10 done: it is gone, and the marker no longer names it",
      not os.path.exists(scratch) and "scratch" not in marker_of(job)
      and job_state(job)["state"] == "done")

for label, how in (("cancel", "cancel"), ("unload", "unload")):
    reset()
    gate = threading.Event()
    backend = WslBackend(hook=lambda runner, pages: gate.wait(10),
                         boxes=[R.PageBox(595.276, 841.89)] * 2)
    view, viewer = pdf_tab(window, backend=backend, pages=2)
    html_print(view)
    job = PR._job
    wait_for(lambda: job.opened and backend.seen)
    if how == "cancel":
        job.cancel()
    else:
        PR.plugin_unloaded()
    gate.set()
    wait_job(job)
    check("R10 %s: the WSL-side folder is gone too" % label,
          backend.scratches and not os.path.exists(backend.scratches[0]))

# A WSL-side folder that will not go keeps the job's marker (which names
# it), so the next sweep comes back for both.
reset()
gate = threading.Event()
backend = WslBackend(hook=lambda runner, pages: gate.wait(10),
                     boxes=[R.PageBox(595.276, 841.89)] * 2)
view, viewer = pdf_tab(window, backend=backend, pages=2)
html_print(view)
job = PR._job
wait_for(lambda: job.opened and backend.seen)
real_clear = printout.clear_scratch
printout.clear_scratch = lambda path, name: False if path else True
job.cancel()
gate.set()
wait_job(job)
printout.clear_scratch = real_clear
check("R10 a WSL-side folder that will not go: the marker stays, naming it",
      marker_of(job).get("scratch") == backend.scratches[0]
      and os.path.isdir(backend.scratches[0]))
with quiet():
    PR.sweep_now(keep_latest=False)
check("R10 and the next sweep takes both",
      not os.path.exists(backend.scratches[0])
      and not os.path.exists(job.folder))

# W-7 (step 14): through wsl.exe the whole chain runs on the print's own
# WSL-side copy -- the marks' write, the print rules, the drawing -- made in
# the scratch folder through the job's runner and never copied back; the
# marks' write is the job's runner's, without W1's tail rule, so a Cancel
# kills it. Reverts: the chain on the job folder (the marks written there,
# over 9p); write_pending through run() (the Cancel waits it out).


class ChainBackend(WslBackend):
    """WslBackend with the chain's calls recorded: what each was handed."""

    def __init__(self, slow=False, **k):
        WslBackend.__init__(self, **k)
        self.slow = slow
        self.chain = []

    def print_copy(self, runner, source, scratch, timeout=120):
        target = os.path.join(scratch[1], os.path.basename(source))
        shutil.copyfile(source, target)
        self.chain.append(("copy", source, target, runner))
        return target

    def apply_annotations(self, pdf, removals=(), edits=(), additions=(),
                          password=None, author="", claim=False, runner=None,
                          w1=True, full=None):
        self.chain.append(("marks", pdf, runner, w1))
        if self.slow:
            runner.run(["sleep", "30"], timeout=60)
        with open(pdf, "ab") as f:
            f.write(b"% the marks\n")
        return R.Flushed()

    def prepare_print(self, runner, pdf, password=None, timeout=120,
                      full=None):
        self.chain.append(("prepare", pdf))
        return pdf

    def print_chunk(self, runner, pdf, out_dir, pages, dpi, password=None,
                    timeout=120, key=0, scratch=None):
        self.chain.append(("draw", pdf))
        return WslBackend.print_chunk(self, runner, pdf, out_dir, pages, dpi,
                                      password, timeout, key, scratch)


reset()
backend = ChainBackend(boxes=[R.PageBox(595.276, 841.89)] * 2)
view, viewer = pdf_tab(window, backend=backend, pages=2)
viewer.pending = [V.PendingMark("add", R.PageAnnotation(
    0, "Highlight", [(20.0, 20.0, 280.0, 40.0)], "", V.HIGHLIGHT_COLOUR))]
with quiet():
    html_print(view)
    job = PR._job
    wait_job(job, 30)
copied = [c for c in backend.chain if c[0] == "copy"]
chain = copied[0][2] if copied else None
marks = [c for c in backend.chain if c[0] == "marks"]
check("W-7 the chain's own copy made in the scratch folder by the job's "
      "runner", copied and os.path.dirname(chain) == backend.scratches[0]
      and copied[0][3] is job.runner, repr(backend.chain[:1]))
check("W-7 the marks written into it, by the job's runner, without W1",
      marks == [("marks", chain, job.runner, False)], repr(marks))
check("W-7 the print rules and every chunk on it, never the job folder's",
      [c for c in backend.chain if c[0] in ("prepare", "draw")]
      and all(c[1] == chain for c in backend.chain
              if c[0] in ("prepare", "draw")) and job.final == "done",
      repr(backend.chain))

reset()
backend = ChainBackend(slow=True, boxes=[R.PageBox(595.276, 841.89)] * 2)
view, viewer = pdf_tab(window, backend=backend, pages=2)
viewer.pending = [V.PendingMark("add", R.PageAnnotation(
    0, "Highlight", [(20.0, 20.0, 280.0, 40.0)], "", V.HIGHLIGHT_COLOUR))]
with quiet():
    html_print(view)
    job = PR._job
    wait_for(lambda: any(c[0] == "marks" for c in backend.chain), 10)
    time.sleep(0.3)
    began = time.monotonic()
    job.cancel()
    wait_job(job, 20)
    took = time.monotonic() - began
check("W-7 a Cancel during the marks' write kills it: the job ends at once",
      job.final == "cancelled" and took < 10, "final=%s took=%.1f s" % (
          job.final, took))

# R3-6 (L1): room in WSL's /tmp for the pages but not for the document's
# copy as well: the folder is kept for the pages, the copy skipped, and the
# console says so. Revert: the whole folder dropped (the pages over 9p too).
spare = PR.SPARE_BYTES
job.runner = R.KillableRunner()     # the last job's was cancelled
job.backend = ChainBackend(free=spare + 3 * 1000,
                           boxes=[R.PageBox(595.276, 841.89)] * 2)
with quiet() as said:
    job._scratch([(300.0, [1], 1000)], 1, copy=5000)
said = said.getvalue()
check("R3-6 room for the pages, not the copy: the folder kept, the copy "
      "skipped, said", job.scratch is not None and not job.copy_fits
      and "room for the print's pages but not for its copy" in said,
      "scratch=%r fits=%s said=%r" % (job.scratch, job.copy_fits, said))
if job.scratch is not None:
    printout.clear_scratch(job.scratch[1], os.path.basename(job.folder))
    job.scratch = None

# WSL's /tmp not to be had, or without room: the PNMs go to the job folder
# (today's way, slower), said once in the console.
for label, kw in (("not to be had", dict(available=False)),
                  ("without room", dict(free=1000))):
    reset()
    backend = WslBackend(boxes=[R.PageBox(595.276, 841.89)] * 2, **kw)
    view, viewer = pdf_tab(window, backend=backend, pages=2)
    with quiet() as said:
        html_print(view)
        job = PR._job
        wait_job(job)
    check("R10 WSL's /tmp %s: the job folder takes the PNMs, and says so"
          % label, job.final == "done" and backend.seen
          and all(x is None for x in backend.seen)
          and "WSL's /tmp could not take" in said.getvalue()
          and not os.listdir(WSL_TMP), repr(os.listdir(WSL_TMP)))

# Natively nothing changes: no WSL-side folder is asked for.
reset()
view, viewer = pdf_tab(window, pages=2)
html_print(view)
job = PR._job
wait_job(job)
check("R10 natively: no WSL-side folder, no scratch in the marker",
      "scratch" not in marker_of(job) and job.scratch is None)


# --------------------------------------------- pdftocairo beside pdftoppm

bin_dir = os.path.join(TMP, "poppler bin")
os.makedirs(bin_dir)
for name in ("pdftoppm", "pdfinfo", "pdftocairo"):
    with open(os.path.join(bin_dir, name), "w") as f:
        f.write("")
V.settings().set("pdftoppm_path", os.path.join(bin_dir, "pdftoppm"))
overrides = V._tool_overrides()
V.settings().erase("pdftoppm_path")
check("D17 pdftoppm_path brings its pdftocairo sibling with it",
      overrides.get("pdftocairo") == os.path.join(bin_dir, "pdftocairo")
      and "pdftotext" not in overrides, repr(overrides))


# ------------------------------------------------------------------ T7b

R.subprocess.Popen = RealPopen
try:
    mupdf = R.detect_backend("mupdf")
except R.RendererError:
    mupdf = None
check("T7b needs the real mutool", mupdf is not None)
if mupdf is not None:
    reset()
    flags = os.path.join(TMP, "annot-flags copy.pdf")
    shutil.copyfile(os.path.join(FIX, "print", "annot-flags.pdf"), flags)
    with open(flags, "rb") as f:
        tab_bytes = f.read()
    view = View(window, file_name=flags, settings={"pdf_pane_path": flags})
    viewer = FakeViewer(view, flags, mupdf, boxes=mupdf.geometry(flags))
    V.VIEWERS[view.id()] = viewer
    # The marks to remove and to edit must be drawn on screen AND printed:
    # in annot-flags.pdf that is only red (the Print flag). Blue
    # (NoView|Print) is printed but hidden on screen, so it is not a mark
    # (hidden-marks design section 5: a print-only mark can be neither
    # edited nor removed) and the tab never reads it; green is not printed.
    # So T7b removes red, and T7b2 edits it on a fresh copy.
    red = sorted(mupdf.annotations(flags), key=lambda a: a.rects[0][0])[0]
    viewer.pending = [
        V.PendingMark("add", R.PageAnnotation(
            0, "Highlight", [(20.0, 20.0, 280.0, 40.0)], "",
            V.HIGHLIGHT_COLOUR)),
        V.PendingMark("remove", red)]

    def print_kept(view, name):
        """Run the real job for `view`, keeping its source.pdf (the copy
        the marks and the print rules were written into) as TMP/name.
        Returns (the job, that copy's path or None)."""
        kept = []

        def keeping_unlink(path, *a, **k):
            if os.path.basename(path) == "source.pdf":
                shutil.copyfile(path, os.path.join(TMP, name))
                kept.append(path)
            return real_unlink(path, *a, **k)

        os.unlink = keeping_unlink
        try:
            with quiet():
                html_print(view)
                job = PR._job
                wait_job(job, 60)
        finally:
            os.unlink = real_unlink
        return job, (os.path.join(TMP, name) if kept else None)

    job, printed = print_kept(view, "printed copy.pdf")
    check("T7b the real job ran to done", job.final == "done", job.final)
    annots = mupdf.annotations(printed) if printed else []
    kinds = sorted(a.kind for a in annots)
    check("T7b the copy has the highlight", "Highlight" in kinds, repr(kinds))
    check("T7b and no red square",
          not [a for a in annots if a.kind == "Square"
               and a.rects[0][0] < 50], repr([a.rects for a in annots]))
    sys.path.insert(0, os.path.join(REPO, "tests"))
    from test_print_render import colours, image_png
    r, g, b = colours(image_png(os.path.join(job.folder, "page-0001.jpg")))
    from test_renderer import decode_rgb_png
    _w, _h, rows = decode_rgb_png(image_png(os.path.join(
        job.folder, "page-0001.jpg")))
    yellow = sum(1 for row in rows for px in row
                 if px[0] > 180 and px[1] > 180 and px[2] < 90)
    check("T7b the drawn page is yellow at the highlight", yellow > 1000,
          "%d yellow px" % yellow)
    check("T7b and has no red", r == 0, "%d red px" % r)
    with open(flags, "rb") as f:
        check("T7b and the tab's own file is untouched", f.read() == tab_bytes)
    check("T7b and its marks are still pending, unchanged",
          [m.op for m in viewer.pending] == ["add", "remove"])

    # T7b2: the same highlight and an edit of red's note, on a fresh copy:
    # the edit is in the printed copy, the tab's file and its pending list
    # untouched. Revert: the print's write skipping note edits (red).
    reset()
    shutil.copyfile(os.path.join(FIX, "print", "annot-flags.pdf"), flags)
    with open(flags, "rb") as f:
        tab_bytes = f.read()
    view = View(window, file_name=flags, settings={"pdf_pane_path": flags})
    viewer = FakeViewer(view, flags, mupdf, boxes=mupdf.geometry(flags))
    V.VIEWERS[view.id()] = viewer
    red = sorted(mupdf.annotations(flags), key=lambda a: a.rects[0][0])[0]
    viewer.pending = [
        V.PendingMark("add", R.PageAnnotation(
            0, "Highlight", [(20.0, 20.0, 280.0, 40.0)], "",
            V.HIGHLIGHT_COLOUR)),
        V.PendingMark("note", red, "edited for the print")]
    job, printed = print_kept(view, "printed copy, edited.pdf")
    check("T7b2 the real job ran to done", job.final == "done", job.final)
    annots = mupdf.annotations(printed) if printed else []
    check("T7b2 the copy has the edited note",
          any(a.contents.startswith("edited for the print") for a in annots),
          repr([a.contents for a in annots]))
    with open(flags, "rb") as f:
        check("T7b2 and the tab's own file is untouched",
              f.read() == tab_bytes)
    check("T7b2 and its marks are still pending, unchanged",
          [m.op for m in viewer.pending] == ["add", "note"]
          and red.contents != "edited for the print")

    # T7c (review F8 4): a pending edit that no longer fits the file is
    # not on the paper, and the console says so, as master did -- the
    # print's flush orphans it, and its line names it with his text.
    # Revert: the print path ignoring its flush's orphans (silent).
    import copy
    reset()
    shutil.copyfile(os.path.join(FIX, "print", "annot-flags.pdf"), flags)
    view = View(window, file_name=flags, settings={"pdf_pane_path": flags})
    viewer = FakeViewer(view, flags, mupdf, boxes=mupdf.geometry(flags))
    V.VIEWERS[view.id()] = viewer
    # Red: blue (NoView|Print) is no mark (T7b's comment).
    red = sorted(mupdf.annotations(flags), key=lambda a: a.rects[0][0])[0]
    stale = copy.copy(red)
    stale.contents = "what the file said before another program"
    viewer.pending = [V.PendingMark("note", stale, "his print edit")]
    with quiet() as said:
        html_print(view)
        job = PR._job
        wait_job(job, 60)
    said = said.getvalue()
    check("T7c a pending edit that no longer fits: the print runs, and the "
          "console names it with his text",
          job.final == "done" and "1 of your unsaved change(s) were not "
          "added to the print" in said and "not written (changed by another "
          "program): %s on page 1, object %d -- your text: \"his print "
          "edit\"" % (red.kind, red.obj) in said, said[-400:])


if mupdf is not None:
    # EOF (the review's F1 and F4): a file mutool had to repair, or one
    # without %%EOF, opens on the recoverable verdict's boxes -- and prints
    # on them, with no marks; with marks, a repaired file's copy is refused
    # by mutool, and the print goes on without them, saying so with no
    # ctrl+s. Real mutool, the committed tests/fixtures/eof/ files.
    import re as _re

    def eof_tab(name, source, data=None):
        path = os.path.join(TMP, name)
        if data is None:
            shutil.copyfile(source, path)
        else:
            with open(path, "wb") as f:
                f.write(data)
        try:
            boxes = mupdf.geometry(path)
        except R.DamagedDocument as e:
            boxes = e.boxes
        view = View(window, file_name=path,
                    settings={"pdf_pane_path": path, "pdf_pane": True})
        window.active = view
        viewer = FakeViewer(view, path, mupdf, boxes=boxes)
        V.VIEWERS[view.id()] = viewer
        return path, view, viewer

    def printed(view, seconds=180):
        with quiet() as said:
            del window.panels[:]
            html_print(view)
            if PR._job is None and window.panels:
                window.panels[-1][2]("1-3")     # the range prompt (70 pages)
            job = PR._job
            wait_job(job, seconds)
        return job, said.getvalue()

    eof_fix = os.path.join(FIX, "eof")
    # EOF-P1: no marks. Revert: printing._run without its DamagedDocument
    # handler (both fail, "could not prepare the pages ... source.pdf").
    for label, source, pages in (
            ("pdfunite", os.path.join(eof_fix,
                                      "pdfunite-outline+outline.pdf"), 6),
            ("cut30", os.path.join(eof_fix, "outline+mark-cut30.pdf"), 3)):
        reset()
        path, view, viewer = eof_tab("eof %s.pdf" % label, source)
        job, said = printed(view)
        check("EOF-P1 %s (no marks): printed, every page asked for" % label,
              job is not None and job.final == "done"
              and window.status[-1:] == [PR.ALL_IN % pages],
              repr((job and job.final, window.status[-1:])))
    # C-L8: printing a repaired file writes its THROWAWAY copy whole. mutool
    # refuses every incremental save onto a file it had to repair, so the
    # print rules' bake (a link annotation without /F is hidden) and the
    # unsaved marks are written into the copy with a full save instead --
    # and only on that refusal: every other file is appended to as before.
    # Real mutool through the real job; every PDF the job unlinks is kept,
    # and the copy the pages were drawn from is read. Reverts: the fallback
    # removed (the repaired rows fail: "printing failed", or printed without
    # the marks); the fallback always on (EOF-P6, the unrepaired rows, red:
    # the copy is no longer an append of the tab's file).
    FLAGS_JS = os.path.join(TMP, "link flags.js")
    with open(FLAGS_JS, "w", encoding="utf-8") as f:
        f.write('var doc = Document.openDocument(scriptArgs[0]);\n'
                'for (var i = 0; i < doc.countPages(); i++) {\n'
                '\tvar an = doc.findPage(i).get("Annots");\n'
                '\tif (!an || !an.isArray()) continue;\n'
                '\tfor (var k = 0; k < an.length; k++) {\n'
                '\t\tvar a = an.get(k), f = a.get("F");\n'
                '\t\tif (a.get("Subtype").asName() === "Link")\n'
                '\t\t\tprint(f.isNumber() ? f.valueOf() : 0);\n'
                '\t}\n}\n')

    def link_flags(path):
        """Every Link annotation's /F in `path` (0 for none)."""
        run = subprocess.run(["mutool", "run", FLAGS_JS, path],
                             capture_output=True, text=True)
        return [int(word) for word in run.stdout.split()]

    def printed_kept(view, backend):
        """printed(), keeping every PDF the job unlinks: (job, console,
        the copy the pages were drawn from as kept -- None if it was not
        unlinked -- and the base names of the PDFs it unlinked)."""
        drawn, kept = [], {}

        def chunk(runner, pdf, *a, **k):
            drawn.append(str(pdf))
            return type(backend).print_chunk(backend, runner, pdf, *a, **k)

        def keeping(path, *a, **k):
            if str(path).endswith(".pdf") and os.path.isfile(path):
                copy = os.path.join(TMP, "kept %d %s" % (
                    len(kept), os.path.basename(path)))
                shutil.copyfile(path, copy)
                kept[str(path)] = copy
            return real_unlink(path, *a, **k)

        backend.print_chunk = chunk
        os.unlink = keeping
        try:
            job, said = printed(view)
        finally:
            os.unlink = real_unlink
            del backend.print_chunk
        copy = kept.get(drawn[0]) if drawn else None
        return job, said, copy, sorted(os.path.basename(p) for p in kept)

    def pdfs_left(job):
        return [n for n in (listing(job.folder) or []) if n.endswith(".pdf")]

    def scratch_left(job):
        """The job's folder in WSL's /tmp, if it is still there (removed
        here by its exact name, so no probe leaves one)."""
        left = "/tmp/" + os.path.basename(job.folder)
        there = os.path.isdir(left)
        if there:
            shutil.rmtree(left)
        return there

    def a_mark():
        return [V.PendingMark("add", R.PageAnnotation(
            0, "Highlight", [(20.0, 20.0, 280.0, 40.0)], "",
            V.HIGHLIGHT_COLOUR))]

    def read(path):
        with open(path, "rb") as f:
            return f.read()

    # The same MuPDF through a stand-in wsl.exe that runs its argv here,
    # as tests/test_print_render.py's: the chain on its own copy in WSL's
    # /tmp (W-7), the full save written there.
    fake_wsl = os.path.join(TMP, "wsl.exe")
    with open(fake_wsl, "w") as f:
        f.write('#!/bin/sh\n[ "$1" = "-e" ] && shift\nexec "$@"\n')
    os.chmod(fake_wsl, 0o755)
    spec = mupdf.tools["mutool"]
    wsl_mupdf = R.MuPdfBackend({"mutool": R.ToolSpec(
        "mutool", [fake_wsl, "-e"] + list(spec.argv), "wsl", spec.version)})

    hyperref = os.path.join(eof_fix, "pdfunite-hyperref+hyperref.pdf")
    for label, backend, marks in (("in place", mupdf, False),
                                  ("in place", mupdf, True),
                                  ("through wsl.exe", wsl_mupdf, False),
                                  ("through wsl.exe", wsl_mupdf, True)):
        reset()
        path, view, viewer = eof_tab("eof hyperref.pdf", hyperref)
        viewer.backend = backend
        viewer.pending = a_mark() if marks else []
        before = read(path)
        job, said, copy, unlinked = printed_kept(view, backend)
        what = "EOF-P3 a pdfunite merge of hyperref PDFs, %s, %s" % (
            label, "with a mark" if marks else "no marks")
        check(what + ": printed, every page",
              job is not None and job.final == "done"
              and window.status[-1:] == [PR.ALL_IN % 4],
              repr((job and job.final, window.status[-1:], said[-300:])))
        flags = link_flags(copy) if copy else []
        check(what + ": the copy drawn has its 6 links hidden",
              len(flags) == 6 and all(f & 2 for f in flags), repr(flags))
        if marks:
            kinds = [a.kind for a in mupdf.annotations(copy)] if copy else []
            check(what + ": ... and the mark",
                  kinds.count("Highlight") == 1 and "not added to the "
                  "print" not in said, repr((kinds, said[-300:])))
            check(what + ": ... and the mark is still pending",
                  len(viewer.pending) == 1)
        check(what + ": the tab's file byte-identical", read(path) == before)
        check(what + ": no copy left behind",
              job is not None and not pdfs_left(job)
              and not scratch_left(job), repr((unlinked, job and
                                               listing(job.folder))))

    # EOF-P2: a repaired file (outline.pdf, its startxref stale; nothing to
    # bake) with one pending mark: the mark is written whole into the copy
    # and printed; no "not added to the print" line. Master printed without it,
    # the bar saying mutool refused.
    reset()
    with open(os.path.join(FIX, "outline.pdf"), "rb") as f:
        data = f.read()
    found = list(_re.finditer(rb"startxref\s+(\d+)", data))[-1]
    data = (data[:found.start(1)] + b"9" * (found.end(1) - found.start(1))
            + data[found.end(1):])
    path, view, viewer = eof_tab("eof stale.pdf", None, data)
    viewer.pending = a_mark()
    job, said, copy, unlinked = printed_kept(view, mupdf)
    kinds = [a.kind for a in mupdf.annotations(copy)] if copy else []
    check("EOF-P2 a repaired file with a mark: printed with it",
          job is not None and job.final == "done"
          and window.status[-1:] == [PR.ALL_IN % 3]
          and kinds.count("Highlight") == 1,
          repr((job and job.final, window.status[-1:], kinds)))
    check("EOF-P2 ... no 'not added to the print' line, no traceback",
          "not added to the print" not in said and "Traceback" not in said,
          said[-400:])
    check("EOF-P2 ... the tab's file byte-identical, the mark still pending",
          read(path) == data and len(viewer.pending) == 1)

    # EOF-P6: a file mutool reads without a repair, whose annotations need
    # the bake, takes today's path: the copy drawn is source.pdf appended
    # to -- the tab's bytes at its head -- and no other PDF was made.
    for label, name, backend, marks in (
            ("links, in place", "links.pdf", mupdf, False),
            ("annot-flags with a mark, in place", "annot-flags.pdf", mupdf,
             True),
            ("links with a mark, through wsl.exe", "links.pdf", wsl_mupdf,
             True)):
        reset()
        path, view, viewer = eof_tab("eof unrepaired %s" % name,
                                     os.path.join(FIX, "print", name))
        viewer.backend = backend
        viewer.pending = a_mark() if marks else []
        before = read(path)
        job, said, copy, unlinked = printed_kept(view, backend)
        drawn = read(copy) if copy else b""
        check("EOF-P6 unrepaired (%s): printed, the copy appended to, "
              "source.pdf the only PDF made" % label,
              job is not None and job.final == "done"
              and len(drawn) > len(before) and drawn.startswith(before)
              and set(unlinked) == {"source.pdf"},
              repr((job and job.final, len(drawn), len(before), unlinked)))
        check("EOF-P6 ... (%s) the tab's file byte-identical, nothing left"
              % label, read(path) == before and not pdfs_left(job)
              and not scratch_left(job))

    # EOF-P7: a mutool that ends its lines "\r\n", as a Windows mutool.exe
    # does (1.28.5, the dev rig 2026-11-25), natively: a clean file and a
    # repaired one print, their links hidden in the copy drawn. On master
    # every native print failed ("^PRINT 1$" never matched before the
    # "\r"). Revert: _decode without its "\r\n" -> "\n" (both red).
    from test_print_render import crlf_mupdf
    crlf = crlf_mupdf(TMP, R)
    for label, source, pages in (
            ("clean links.pdf", os.path.join(FIX, "print", "links.pdf"), 1),
            ("repaired hyperref merge", hyperref, 4)):
        reset()
        path, view, viewer = eof_tab("eof crlf %s.pdf" % label, source)
        viewer.backend = crlf
        before = read(path)
        job, said, copy, unlinked = printed_kept(view, crlf)
        flags = link_flags(copy) if copy else []
        check("EOF-P7 a CRLF mutool, %s: printed, its links hidden" % label,
              job is not None and job.final == "done"
              and window.status[-1:] == [PR.ONE_IN if pages == 1
                                         else PR.ALL_IN % pages]
              and flags and all(f & 2 for f in flags),
              repr((job and job.final, window.status[-1:], flags,
                    said[-300:])))
        check("EOF-P7 ... (%s) the tab's file byte-identical, nothing left"
              % label, read(path) == before and job is not None
              and not pdfs_left(job))


# ---------------------------------------------------------------- the end

reset()
PR.plugin_unloaded()
shutil.rmtree(TMP, ignore_errors=True)
print()
if FAILURES:
    print("FAILED: " + ", ".join(FAILURES))
    sys.exit(1)
print("print_probe: all checks passed")
